# SPDX-License-Identifier: AGPL-3.0-only
"""The translator model: an OpenAI-style chat endpoint.

- `managed`: this app starts llama-server from the [llm] config on demand, stops it after `idle_seconds` without a request,
  on POST /api/llm/stop, and before a vision stage (after its current reply). While it is loaded it holds the GPU gate
  (gpu.py), so it never loads while a vision stage runs.
- `external`: `llm.url` (+ `api_key`) is used as it is; nothing to start or stop.
"""
import atexit
import json
import math
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, translate


def _count(v, default=None, low=1):
    """A whole number of tokens from a server answer or config.toml, or default when the value is not one (missing, a word, a
    list, true / false, infinite, not a number, or below low). Never raises: a bad value must not stop a project."""
    if isinstance(v, bool):
        return default
    if isinstance(v, str):
        try:
            v = float(v.strip())
        except ValueError:
            return default
    if not isinstance(v, (int, float)):
        return default
    if isinstance(v, float) and not math.isfinite(v):
        return default
    n = int(v)
    return n if n >= low else default


class Busy(Exception):
    """The model cannot answer now. wait=True: the graphics card is taken; try again later."""

    def __init__(self, msg, wait=False):
        super().__init__(msg)
        self.wait = wait


# what a person reads when the graphics card was full and no page is the cause (web/i18n.js srv.cardFull)
CARD_FULL = ("the graphics card had too little free memory just now; close other programs that use it and try again, "
             "nothing is lost")


class CardFull(RuntimeError):
    """The managed model found too little free graphics memory while it LOADED, on a card this app's stages take in turn
    (gpu.exclusive): another program held some of it, perhaps for a moment only (jobs._full_again: tried again)."""


class Llm:
    def __init__(self, cfg, gate=None, notify=None):
        c = cfg.get("llm") or {}
        self.cfg = c
        self.mode = c.get("mode") or "managed"
        if self.mode not in ("managed", "external"):
            raise ValueError("llm.mode must be \"managed\" or \"external\"")
        self.model = c.get("model") or ""
        self.vision = bool(c.get("vision", True))
        self.api_key = c.get("api_key") or ""
        self.idle_seconds = int(c.get("idle_seconds") or 0)
        lf = c.get("llama_fields", "auto")
        # llama-server's own request fields: an OpenAI-style service of another make may refuse unknown fields
        self.llama_fields = (self.mode == "managed") if lf in ("auto", "", None) else config.truthy(lf)
        self.gate = gate
        self.notify = notify or (lambda *a: None)
        self.log_path = os.path.join((cfg.get("paths") or {}).get("data") or ".", "logs", "llm_server.log")
        self.lock = threading.RLock()          # start / stop
        self.cv = threading.Condition()        # active replies
        self.active = 0
        self.proc, self.last_used, self.loading = None, 0.0, False
        self.want_ctx = None      # a project's own context (use_ctx; None = llm.ctx)
        self.proc_ctx = None      # the -c the running managed server was started with
        self.closed = False
        if self.mode == "managed":
            self._kill_leftovers()
            atexit.register(self._stop_locked)   # never leave the model holding the graphics card after the app exits
            threading.Thread(target=self._idle_loop, daemon=True).start()

    # ------------------------------------------------------------ where
    @property
    def url(self):
        return (self.cfg.get("url") or "http://127.0.0.1:8197").rstrip("/")

    def endpoint(self):
        u = self.url
        return u + ("/chat/completions" if u.endswith("/v1") else "/v1/chat/completions")

    def _host_port(self):
        p = urllib.parse.urlparse(self.url)
        return p.hostname or "127.0.0.1", p.port or 8197

    # ------------------------------------------------------------ how much a request may hold (jobs._fit)
    def _root(self):
        u = self.url
        return u[:-3] if u.endswith("/v1") else u

    def _call(self, path, body=None, timeout=10):
        """GET (body None) / POST one of llama-server's own routes -> the JSON answer, or None when it does not answer it."""
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self._root() + path, data, headers), timeout=timeout) as r:
                return json.load(r)
        except (OSError, ValueError):   # URLError / HTTPError / a timeout are OSErrors; a body that is no JSON a ValueError
            return None

    def _server_key(self):
        """What a learned context / tokenizer answer belongs to: the managed process (a restart may bring another -c),
        or the external endpoint (for the Llm's life)."""
        if self.mode == "managed":
            # (a server the app reaches as its own without a process object of ours still counts while it runs)
            return getattr(self.proc, "pid", "managed") if self.running() else None
        return "external"

    def context_size(self):
        """The model's context in tokens, as the request guard needs it (never a hard-coded size): llama-server's
        /props (default_generation_settings.n_ctx) when the server runs and answers; else the configured llm.ctx (a managed
        server is started with -c llm.ctx, so that is its context before it runs). None: an external endpoint that does not
        answer /props and has no llm.ctx set in the file (no guard then: its size is not known)."""
        cfg_ctx = self.cfg.get("ctx")
        key = self._server_key()
        if key is not None and self.llama_fields:
            got = getattr(self, "_ctx_seen", None)
            if got is None or got[0] != key:
                props = self._call("/props") or {}
                n = (props.get("default_generation_settings") or {}).get("n_ctx") or props.get("n_ctx")
                got = (key, _count(n))
                self._ctx_seen = got
            if got[1]:
                return got[1]
        if self.mode == "managed":
            return self._ctx()
        return _count(cfg_ctx)

    def _ctx(self):
        """The -c a managed server is started with: the project's own (use_ctx), else llm.ctx (a bad value: 32768)."""
        return self.want_ctx or _count(self.cfg.get("ctx"), 32768)

    def slots(self):
        """llm.parallel: how many requests the managed server answers at the same time (1 … 16; a bad value: 1)."""
        return max(1, min(16, _count(self.cfg.get("parallel"), 1)))

    def use_ctx(self, n):
        """A project's own context for the managed server (the text finder's projects: finder.translator_ctx; None = llm.ctx).
        A running server started with another -c is stopped after its reply, so the next request loads it with this one.
        External endpoints: nothing to do."""
        if self.mode != "managed":
            return
        n = _count(n)
        with self.lock:
            same = n == self.want_ctx
            self.want_ctx = n
        if not same and self.running() and self.proc_ctx != self._ctx():
            self.stop(wait_reply=True)

    def count_tokens(self, text):
        """Tokens of a text as the model reads it: llama-server's /tokenize while the server runs (cached per text; the
        system prompt is the same on every page), else translate.rough_tokens, a bound above the real count."""
        text = text or ""
        key = self._server_key()
        if key is None or not self.llama_fields:
            return translate.rough_tokens(text)
        seen = getattr(self, "_tok_seen", None)
        if seen is None or seen[0] != key:
            seen = self._tok_seen = (key, {}, [True])
        cache, ok = seen[1], seen[2]
        if text in cache:
            return cache[text]
        if ok[0]:
            got = self._call("/tokenize", {"content": text})
            toks = (got or {}).get("tokens")
            if isinstance(toks, list):
                if len(cache) > 256:
                    cache.clear()
                cache[text] = len(toks)
                return len(toks)
            ok[0] = False   # this endpoint does not count: the bound from now on (until the server changes)
        return translate.rough_tokens(text)

    @property
    def picture_tokens(self):
        return _count(self.cfg.get("picture_tokens"), 768)

    @property
    def ctx_margin(self):
        v = self.cfg.get("ctx_margin")
        return _count(v, 2400, low=0)

    def installed(self):
        """managed: llama-server and the model file exist (and the vision projector when vision is on); external: True."""
        if self.mode == "external":
            return True
        need = [self.cfg.get("server_bin"), self.cfg.get("model_file")]
        if self.vision:
            need.append(self.cfg.get("mmproj_file"))
        return all(p and os.path.isfile(p) for p in need)

    # ------------------------------------------------------------ state
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def status(self):
        if self.mode == "external":
            return {"mode": "external", "model": self.model, "loaded": True, "loading": False, "busy": self.active > 0,
                    "idle_left": None, "vision": self.vision, "installed": True}
        run = self.running()
        return {"mode": "managed", "model": self.model, "loaded": run, "loading": bool(self.loading), "busy": self.active > 0,
                "idle_left": (max(0, int(self.idle_seconds - (time.time() - self.last_used))) if run and self.idle_seconds else None),
                "vision": self.vision, "installed": self.installed()}

    def _changed(self):
        try:
            self.notify("llm", self.status())
        except Exception as e:
            print(f"[transapp] llm notify: {e}")

    # ------------------------------------------------------------ managed: start / stop
    def _kill_leftovers(self):
        """A model left running by an earlier run of this app (killed without clean-up) would hold the graphics card: stop it.
        Only our own llama-server binary on our own port is touched."""
        exe = self.cfg.get("server_bin")
        if not exe or not os.path.isdir("/proc"):
            return
        port = str(self._host_port()[1]).encode()
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    args = f.read().split(b"\0")
            except OSError:
                continue
            if args and args[0].decode(errors="ignore") == exe and b"--port" in args and port in args:
                print(f"[transapp] stopping a leftover translator model (pid {pid})")
                try:
                    os.kill(int(pid), signal.SIGTERM)
                except OSError:
                    pass

    def ensure(self):
        """Make sure the model answers; returns the base URL. Raises Busy (wait=True: the card is taken) / RuntimeError."""
        if self.mode == "external":
            return self.url
        with self.lock:
            if self.running():
                self.last_used = time.time()
                return self.url
            if not self.installed():
                raise RuntimeError("the translator model is not installed: set llm.server_bin, llm.model_file"
                                   + (" and llm.mmproj_file" if self.vision else "") + " in config.toml")
            self.loading = True
            try:
                if self.gate and self.gate.external_busy():
                    raise Busy("another program is using the graphics card; the translator model starts when it is done", wait=True)
                if self.gate and not self.gate.try_take("llm"):
                    raise Busy("a picture stage holds the graphics card; the translator model starts when it is done", wait=True)
                self._stop_locked(release=False)
                free = self.gate.free_ram_gb() if self.gate else 99.0
                if self.gate and not self.gate.ram_ok():
                    raise RuntimeError(f"not enough free RAM to load the translator model ({free:.0f} GB free, needs "
                                       f"{self.gate.min_ram_gb:.0f} GB: gpu.min_free_ram_gb)")
            except Exception:
                self.loading = False
                if self.gate:
                    self.gate.release("llm")
                raise
            host, port = self._host_port()
            cmd = [self.cfg["server_bin"], "-m", self.cfg["model_file"]]
            if self.vision and self.cfg.get("mmproj_file"):
                cmd += ["--mmproj", self.cfg["mmproj_file"]]
            # llm.parallel request slots, each with the whole context (llama-server divides -c by -np)
            slots = self.slots()
            cmd += [*[str(a) for a in self.cfg.get("args") or []], "-c", str(self._ctx() * slots), "-np", str(slots),
                    "-fa", "on", "--jinja", "--reasoning", "off", "--host", host, "--port", str(port)]
            # the app's environment without the API token and the model key: llama-server is started without a key
            env = config.child_env()
            if self.cfg.get("lib_dir"):
                env["LD_LIBRARY_PATH"] = self.cfg["lib_dir"] + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            self.last_used = time.time()   # (the idle check must not see a 0 here while loading)
            self._changed()
            try:
                log = open(self.log_path, "w")
                self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                             start_new_session=True)
                self.proc_ctx = self._ctx()
                log.close()
                t0 = time.time()
                while time.time() - t0 < 240:
                    if self.proc.poll() is not None:
                        why = "the translator model stopped while loading: " + self._log_tail()
                        if getattr(self.gate, "exclusive", False) and self._card_was_full():
                            print("[transapp] " + why)   # (llama-server's own line: for the log, not for the person)
                            raise CardFull(CARD_FULL)
                        raise RuntimeError(why)
                    try:
                        with urllib.request.urlopen(self.url + "/health", timeout=2) as r:
                            if json.load(r).get("status") == "ok":
                                break
                    except Exception:
                        pass
                    time.sleep(0.5)
                else:
                    raise RuntimeError("the translator model did not start within 4 minutes: " + self._log_tail())
                self.last_used = time.time()
                print(f"[transapp] translator model loaded in {time.time() - t0:.1f} s")
                return self.url
            except Exception:
                self._stop_locked()
                raise
            finally:
                self.loading = False
                self._changed()

    def _log_tail(self):
        try:
            with open(self.log_path) as f:
                lines = [l.strip() for l in f if l.strip()]
            bad = [l for l in lines if "error" in l.lower() or "out of memory" in l.lower()]
            return (bad or lines or ["(no log)"])[-1][-300:]
        except OSError:
            return "(no log)"

    def _card_was_full(self):
        """Did the load that just ended get no memory on the graphics card (its log)? ("pinned" = the computer's own memory,
        which llama-server can do without.)"""
        try:
            with open(self.log_path, errors="replace") as f:
                return any("out of memory" in l.lower() and "pinned" not in l for l in f)
        except OSError:
            return False

    def _stop_locked(self, release=True):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=10)
        if p:
            print("[transapp] translator model stopped (graphics memory freed)")
        if release and self.gate:
            self.gate.release("llm")

    def stop(self, wait_reply=True):
        """Stop the managed server; first wait for the reply being written (if any). -> True when it was running."""
        if self.mode == "external":
            return False
        while True:
            if wait_reply:
                with self.cv:
                    self.cv.wait_for(lambda: self.active == 0, timeout=1800)
            with self.lock:
                if wait_reply and self.active:   # a reply began between the wait and the lock: wait for it too
                    continue
                was = self.running()
                self._stop_locked()
                break
        if was:
            self._changed()
        return was

    def _idle_loop(self):
        while not self.closed:
            time.sleep(20)
            try:
                if self.running() and not self.loading and self.active == 0 and self.idle_seconds \
                        and time.time() - self.last_used > self.idle_seconds:
                    print(f"[transapp] translator model idle for {self.idle_seconds} s")
                    self.stop(wait_reply=False)
                elif self.proc is not None and self.proc.poll() is not None:
                    with self.lock:
                        self._stop_locked()
                    self._changed()
            except Exception as e:
                print(f"[transapp] llm idle check: {e}")

    # ------------------------------------------------------------ replies
    def begin(self):
        with self.cv:
            self.active += 1
        self.last_used = time.time()

    def end(self):
        with self.cv:
            self.active -= 1
            self.cv.notify_all()
        self.last_used = time.time()

    def request_body(self, messages, max_tokens=2000, schema=None, name="reply", temperature=0.3):
        """The JSON body of one chat request. Managed llama-server: `cache_prompt` on, so the start of the prompt that is
        the same as in the request before (the rules of the language pair, about 2,700 tokens of every page's about
        3,100) is not worked through again: measured on eight pages of one project 20.7 -> 6.9 s a page, the replies
        differing no more than two runs of the same request do. The server works for one user and one project at a
        time, and the hosted runner stops it at every task's end, so nothing is reused between users."""
        body = {"model": self.model, "messages": messages, "stream": False, "max_tokens": int(max_tokens),
                "temperature": float(temperature), "top_p": 0.95}
        if self.llama_fields:
            body["chat_template_kwargs"] = {"enable_thinking": False}
            if self.mode == "managed":
                body["cache_prompt"] = True
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "schema": schema}}
        return body

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        """One non-streamed, JSON-constrained reply (temperature 0.3 unless given, top_p 0.95, thinking off) -> the reply text.
        Loads the managed model first (raises Busy when the card is taken)."""
        with self.lock:   # loaded + counted as active in one step, so a stop() cannot fall between the two
            self.ensure()
            self.begin()
        self._changed()
        try:
            body = self.request_body(messages, max_tokens, schema, name, temperature)
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = "Bearer " + self.api_key
            req = urllib.request.Request(self.endpoint(), json.dumps(body).encode(), headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    out = json.load(r)
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    detail = e.read().decode("utf-8", "replace")[:300]
                except Exception:
                    pass
                raise RuntimeError(f"the translator model answered {e.code}: {detail}") from None
            except urllib.error.URLError as e:
                raise RuntimeError(f"the translator model cannot be reached at {self.url}: {e.reason}") from None
            return ((out.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        finally:
            self.end()
            self._changed()

    def close(self):
        self.closed = True
        if self.mode == "managed":
            self.stop(wait_reply=False)
