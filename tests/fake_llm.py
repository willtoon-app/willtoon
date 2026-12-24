# SPDX-License-Identifier: AGPL-3.0-only
"""A tiny OpenAI-style stand-in server for the tests (127.0.0.1 only), plus the helpers the test scripts share.

POST /v1/chat/completions  a page request -> {"lines": [{"id", "text": "TR<id> <source>"}], "names": [...]}
                           a "page_read" request (vlm reading) -> {"blocks": [{"id", "text": "よみ<id>"}]}
                           a pieces' copying request (no schema) -> {"<n>": "よみ<n>"} (FakeLLM.piece_answers / piece_max)
GET  /health               {"status": "ok"}
GET  /queue                a ComfyUI-style queue: busy while FakeLLM.queue_busy is True (gpu.busy_url tests)
GET  /files/<name>         bytes put into FakeLLM.files (direct-link download tests)
Run alone: python tests/fake_llm.py [port]
"""
import copy
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
TEST_TMP = os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp")
SCRATCH = os.path.join(TEST_TMP, "server")
PIECES_HEAD = "Text pieces of this page:\n"
RETRY_MARK = "These pieces came back empty"
PIECES_MARK = "write down the text inside each listed box EXACTLY AS IT IS WRITTEN"   # translate.PIECE_INSTRUCTIONS


class FakeLLM:
    def __init__(self, api_key=""):
        self.requests = []          # every chat request body
        self.headers = []           # their Authorization headers
        self.cut = 0                # the next n page replies are cut off mid-JSON
        self.fenced = False         # wrap replies in ```json fences
        self.delay = 0.0            # seconds before each reply
        self.queue_busy = False
        self.lines = None           # {piece id: text} a page reply uses instead of "TR<id> <source>": a scripted answer
                                    # (a model that splits one piece and hands every later piece the next line, say)
        self.lines_after = None     # the same for the request after the first (a retry that puts the page right)
        self.lines_third = None     # the same for the request after that (a page re-ask, then a line retry)
        self.replies = 0            # page replies since the script was set; a test sets it to 0 with each new script
        self.piece_answers = []     # raw answers the next pieces' copying requests get, in order (then the plain reply)
        self.piece_max = 0          # > 0: a copying request with more pieces is refused as too long for the context
        self.refuse = []            # a request with one of these texts in it is answered with an error (500)
        self.reads_nothing = False  # a "page_read" request is answered with blank texts (nothing legible in the picture)
        self.files = {}
        self.api_key = api_key
        self.lock = threading.Lock()
        self.srv = None

    # ------------------------------------------------------------ replies
    def reply_for(self, body):
        rf = (body.get("response_format") or {}).get("json_schema") or {}
        user = [m for m in body.get("messages", []) if m.get("role") == "user"][-1]
        parts = user["content"] if isinstance(user["content"], list) else [{"type": "text", "text": user["content"]}]
        texts = [p.get("text", "") for p in parts if p.get("type") == "text"]
        if rf.get("name") == "page_read":
            ids = [int(m.group(1)) for t in texts for m in [re.match(r"Block (\d+)[ :]", t)] if m]
            return json.dumps({"blocks": [{"id": i, "text": "" if self.reads_nothing else f"よみ{i}"} for i in ids]}, ensure_ascii=False)
        if self.is_pieces(body):
            with self.lock:
                if self.piece_answers:
                    return self.piece_answers.pop(0)
            nums = self.piece_numbers(body)
            return json.dumps({str(n): f"よみ{n}" for n in nums}, ensure_ascii=False)
        text = next((t for t in texts if PIECES_HEAD in t), "")
        pieces = [json.loads(l) for l in text.split(PIECES_HEAD, 1)[-1].splitlines() if l.strip()] if text else []
        lines = []
        for p in pieces:
            t = f"TR{p['id']} {p['text']}"
            if "LABEL" in p["text"]:
                t = "[캡션] " + t + " [/sfx]"
            if self.lines_third is not None and self.replies >= 2:
                scripted = self.lines_third
            elif self.lines_after is not None and self.replies >= 1:
                scripted = self.lines_after
            else:
                scripted = self.lines
            if scripted is not None:
                t = scripted.get(p["id"], t)
            lines.append({"id": p["id"], "text": t})
        if self.lines is not None or self.lines_after is not None or self.lines_third is not None:
            self.replies += 1   # page replies since the script was set (a test resets it when it changes the script)
        out = json.dumps({"lines": lines, "names": [{"src": "タロウ", "tr": "Taro"}]}, ensure_ascii=False)
        with self.lock:
            if self.cut > 0:
                self.cut -= 1
                return out[: max(10, out.rfind('{"id"', 0, len(out) - 5) - 1)]   # the last line is cut away
        return ("```json\n" + out + "\n```") if self.fenced else out

    # ------------------------------------------------------------ server
    def start(self, port=0):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, raw=None, ctype="application/json"):
                data = raw if raw is not None else json.dumps(obj, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/health":
                    return self._send(200, {"status": "ok"})
                if self.path == "/queue":
                    return self._send(200, {"queue_running": [[1, "x"]] if fake.queue_busy else [], "queue_pending": []})
                if self.path.startswith("/files/"):
                    name = self.path[len("/files/"):]
                    if name in fake.files:
                        return self._send(200, raw=fake.files[name], ctype="application/octet-stream")
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if self.path != "/v1/chat/completions":
                    return self._send(404, {"error": "not found"})
                auth = self.headers.get("Authorization", "")
                with fake.lock:
                    fake.requests.append(body)
                    fake.headers.append(auth)
                if fake.api_key and auth != "Bearer " + fake.api_key:
                    return self._send(401, {"error": "bad key"})
                if fake.delay:
                    time.sleep(fake.delay)
                if any(t in json.dumps(body, ensure_ascii=False) for t in fake.refuse):
                    return self._send(500, {"error": "refused on purpose"})
                if fake.piece_max and fake.is_pieces(body) and len(fake.piece_numbers(body)) > fake.piece_max:
                    return self._send(400, {"error": {"code": 400, "message": "the request exceeds the available context size"}})
                content = fake.reply_for(body)
                return self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})

        self.srv = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self.srv.server_address[1]}"

    def stop(self):
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()

    @staticmethod
    def is_retry(body):
        """The second request for lines that failed the plain checks (translate.RETRY_HEAD)."""
        user = [m for m in body.get("messages", []) if m.get("role") == "user"][-1]
        parts = user["content"] if isinstance(user["content"], list) else [{"type": "text", "text": user["content"]}]
        return any(RETRY_MARK in p.get("text", "") for p in parts if p.get("type") == "text")

    @staticmethod
    def is_pieces(body):
        """A copying request for the text finder's pieces (translate.piece_messages: no schema, the test's instructions)."""
        for m in body.get("messages", []):
            parts = m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content") or ""}]
            if any(PIECES_MARK in (p.get("text") or "") for p in parts if p.get("type") == "text"):
                return True
        return False

    @staticmethod
    def piece_numbers(body):
        """The piece numbers a copying request asks for ("Pieces to read: 1, 2, 3.")."""
        for m in body.get("messages", []):
            parts = m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content") or ""}]
            for p in parts:
                hit = re.search(r"Pieces to read: ([\d, ]+)\.", p.get("text") or "")
                if hit:
                    return [int(x) for x in re.findall(r"\d+", hit.group(1))]
        return []

    def piece_requests(self, since=0):
        return [b for b in self.requests[since:] if self.is_pieces(b)]

    def page_requests(self, retries=False):
        """The page translation requests (the fake's "TR1 <source>" replies fail the line checks, so the app asks each
        page once more: those retry requests are left out unless retries=True). Reading and copying requests are not."""
        return [b for b in self.requests if ((b.get("response_format") or {}).get("json_schema") or {}).get("name") != "page_read"
                and not self.is_pieces(b) and (retries or not self.is_retry(b))]

    def retry_requests(self):
        return [b for b in self.page_requests(retries=True) if self.is_retry(b)]

    @staticmethod
    def pieces_of(body):
        user = [m for m in body["messages"] if m["role"] == "user"][-1]
        text = next(p["text"] for p in user["content"] if p.get("type") == "text" and PIECES_HEAD in p.get("text", ""))
        return [json.loads(l) for l in text.split(PIECES_HEAD, 1)[1].splitlines() if l.strip()]


# ---------------------------------------------------------------- helpers for the test scripts
class Check:
    def __init__(self):
        self.passed, self.failed = 0, []

    def __call__(self, ok, msg):
        if ok:
            self.passed += 1
            print("ok:", msg)
        else:
            self.failed.append(msg)
            print("FAIL:", msg)
        return ok

    def done(self):
        n = self.passed + len(self.failed)
        for f in self.failed:
            print("  failed:", f)
        finish_scratch(not self.failed)
        print(f"{self.passed}/{n} passed")
        sys.exit(1 if self.failed else 0)


_made = []  # this run's scratch folders (scratch_dir / tmp_root)


def scratch_dir(sub, prefix):
    """A fresh folder under $TRANSAPP_TEST_TMP/<sub> for this run. Check.done() (and pagekit's Checker.done()) removes it
    when the run passed; a failing or crashed run keeps it for its log, and TRANSAPP_KEEP_TMP=1 keeps it always."""
    base = os.path.join(TEST_TMP, sub)
    os.makedirs(base, exist_ok=True)
    d = tempfile.mkdtemp(prefix=prefix, dir=base)
    _made.append(d)
    return d


def tmp_root(prefix):
    return scratch_dir("server", prefix)


def finish_scratch(passed):
    """End of a run: remove its scratch folders when it passed, else name them in the log."""
    keep = not passed or os.environ.get("TRANSAPP_KEEP_TMP") == "1"
    for d in _made:
        if keep:
            print("scratch kept:", d)
        else:
            shutil.rmtree(d, ignore_errors=True)
    _made.clear()


def make_cfg(root, llm_url, **sections):
    """A config for the tests: data under root, the stand-in worker, the stand-in model (external mode)."""
    from transapp import config
    cfg = copy.deepcopy(config.DEFAULTS)
    cfg["paths"].update({"data": os.path.join(root, "data"), "models": os.path.join(root, "models"),
                         "fonts": os.path.join(root, "fonts"), "worker_python": sys.executable,
                         "worker_module": "tests.fake_worker"})
    cfg["llm"].update({"mode": "external", "url": llm_url, "model": "fake-model", "vision": True,
                       "llama_fields": True})   # the stand-in plays a llama-server reached by URL
    cfg["gpu"].update({"lock_file": os.path.join(root, "gpu.lock"), "busy_url": "", "min_free_ram_gb": 0})
    cfg["server"].update({"host": "127.0.0.1", "port": 0, "token": ""})
    # 🖌 the artwork-lettering planner asks the model for every line outside balloons: off in the stand-in
    # projects, so their requests and worker calls stay as they were; tests/test_art_plan.py switches it on
    cfg["features"]["art_plan"] = False
    for sec, vals in sections.items():
        cfg[sec].update(vals)
    return cfg


def page_png(w=800, h=1100, label="page", fmt="PNG"):
    """A made-up page: frames and empty bubbles (no real comic material)."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([10, 10, w - 10, h // 2 - 5], outline="black", width=4)
    d.rectangle([10, h // 2 + 5, w - 10, h - 10], outline="black", width=4)
    d.ellipse([40, 40, 40 + w // 3, 40 + h // 4], outline="black", width=3, fill="white")
    d.text((60, 80), label, fill="black")
    buf = io.BytesIO()
    im.save(buf, fmt)
    return buf.getvalue()


def zip_of(files):
    """{name: bytes} -> zip bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return buf.getvalue()


def wait_for(fn, timeout=30.0, step=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            v = fn()
            if v:
                return v
        except Exception:
            pass
        time.sleep(step)
    return None


def free_port():
    import socket
    while True:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        p = s.getsockname()[1]
        s.close()
        if p not in (8188, 8097, 8190, 8197):
            return p


def worker_log(project_dir):
    try:
        with open(os.path.join(project_dir, "fake_worker.log"), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


if __name__ == "__main__":
    f = FakeLLM().start(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    print("fake model at", f.url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        f.stop()
