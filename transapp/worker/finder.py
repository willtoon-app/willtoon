# SPDX-License-Identifier: AGPL-3.0-only
"""🔍 The text finder: python -m transapp.worker finder <project dir> [page ...]   (after detect, before the erase)

A vision model (Qwen4) is asked for every piece of text on the page, with a box, so the text outside balloons (signs,
clothes, screens, sound effects) is found too. Its finds replace the reader's overlapping blocks (qwen_merge.py). With
[finder] reader = "translator" (the default) the app then has the translator model copy the text of the page's pieces
from the numbered page and a close-up of each (jobs.py _read_found, translate.apply_piece_reading); this worker's
reading stays where that gives none.

1. fast pass: the fast model (a pruned Qwen4 with its own llama.cpp build) answers every page;
2. the check (page_flags) against the reader's own blocks of the page: no find while the reader has blocks, a reader text
   block no find covers, or a find whose text matches another block's reading much better than its own -> the page is asked
   again; a find over a big share of the page that touches no block is dropped (a phantom box over the drawing);
3. one load of the full model (stock Qwen4) asks the flagged pages again;
4. the merge, page by page: layout/<page>.json + masks/<page>_text.png rewritten, the layout marked "finder": "fast" |
   "stock" | "app". One model on the card at a time: each server is stopped before the next one starts.

A page the finder cannot answer (no server, the server stopped, no answer, nothing found where the reader found text) keeps
the reader's layout ("finder": "app") and says why in finder/<page>.json ("note", a plain sentence). Missing model files:
every page is read the usual way, with that note.

⏩ The fast pass ahead: python -m transapp.worker finder_ahead <project dir> <page ...>   (BESIDE detect; `ahead`)
The fast pass asks about the page pictures alone, so it needs no reading: on a card that holds the readers, the fast
model and the translator at once ([finder] ahead_readers; jobs._FindAhead) the app starts it with the reading. Each
page's answer is kept in finder/<page>.ahead.json = {"items", "seconds"}; the finder stage (above) then takes a page's
kept answer in step 1 instead of asking, and asks only the pages without one. The same request to the same server
either way (one request stands alone: no prompt cache, fast_args), so the stage's result is the same. The app removes
the kept answers before the pass and after the stage; a page's is removed as the page is merged.

Configuration: the [finder] section of config.toml, given by the app as JSON in TRANSAPP_FINDER (transapp/config.py).
Records: finder/<page>.json = {"used", "note", "flags", "dropped_big", "found", "added", "boxed", "boxed_error", "seconds"} (no page text)."""
import base64
import collections
import concurrent.futures
import io
import json
import math
import os
import re
import signal
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.request

import numpy as np
from PIL import Image

from .common import emit, job_options, load_rgb, pages_of, read_json, save_picture, src_path, write_json

# ---------------------------------------------------------------- the request (as measured: prompt, tiles, size, parser)
PROMPT = ("Find EVERY piece of text in this comic image: speech balloons, captions and narration boxes, signs, text on clothes, "
          "phone or computer screens, background lettering, sound effects (big drawn ones and tiny ones), handwritten notes. "
          "Answer with JSON only, no prose: a list of objects "
          '{"bbox_2d": [x1, y1, x2, y2], "text": "the text exactly as written", "kind": '
          '"bubble|caption|sign|clothing|screen|background|sfx|handwriting|other"}. '
          "bbox_2d is in 0..1000 coordinates of this image (0,0 top left, 1000,1000 bottom right), one object per separate "
          "piece of text (one balloon = one object). If there is no text, answer [].")
SIDE = 1280           # a tile is sent at most this many px on its long side
MAX_TOKENS = 4096
TILE_LAP = 0.12       # a tall page (taller than 1.6 x its width) goes in square tiles of its width, overlapping this much
DEDUPE = 0.7          # a find lying this much inside a higher-scored one (tile overlaps) is the same find
SWAP_MIN = 0.3
UNC_SCORE = 0.5
RAM_STOP_GB = 12      # a finder server is stopped when the free RAM falls under this (the machine must not swap)

BASE_ARGS = ["--jinja", "--no-webui", "-ngl", "99", "--mmproj-offload", "-c", "8192", "-np", "1", "-ub", "2048", "-b", "2048",
             "--reasoning", "off"]
# The expert-weight placement flags, which llama-server ADDS UP rather than taking the last value: each `--n-cpu-moe N`
# pushes N more "these layers' experts on the processor" rules (llama.cpp common.h llm_add_n_cpu_ffn_overrides), so a
# later "--n-cpu-moe 0" removes none of an earlier "4". Measured on the L40S 2026-12-10: fast_args' 4 + more_args' 0 ran
# the finder exactly as with 4 (7 made-up pages 147 s, wholly on the card 32 s). So when more_args names one of these,
# it decides the placement: the model's own ones are dropped (value flags with their value, `--flag=N` too).
MOE_VALUE_FLAGS = ("--n-cpu-moe", "-ncmoe")
MOE_BOOL_FLAGS = ("--cpu-moe", "-cmoe")


def _is_moe_flag(a):
    return a in MOE_VALUE_FLAGS or a in MOE_BOOL_FLAGS or a.startswith(tuple(f + "=" for f in MOE_VALUE_FLAGS))


def _without_moe(args):
    """`args` without the expert-placement flags (MOE_VALUE_FLAGS with their value, `--flag=N`, MOE_BOOL_FLAGS)."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        if a in MOE_VALUE_FLAGS:
            i += 2
            continue
        if _is_moe_flag(a):
            i += 1
            continue
        out.append(a)
        i += 1
    return out

NOTE_MISSING = "the text finder's model files are not installed: this page was read the usual way"
NOTE_START = "the text finder could not start: this page was read the usual way"
NOTE_STOPPED = "the text finder stopped before this page: this page was read the usual way"
NOTE_START_SOFT = ("the full text finder could not start: this page kept the fast finder's result")
NOTE_NO_ANSWER = "the text finder gave no answer for this page: this page was read the usual way"
NOTE_EMPTY = "the text finder found no text where the reader found some: this page was read the usual way"

# A start that never became healthy: the server's own log is the only place the cause is written, so `Server.start` keeps
# its tail and `why_start` turns it into one plain sentence. The glibc case is worth its own words: on a PC whose C library
# is older than the build's, ld.so refuses every library and prints "GLIBC_2.38 not found", and the way out is a loader
# ([finder] stock_loader) — neither is guessable from "the model stopped while loading".
GLIBC_NEEDED = re.compile(r"GLIBC_([0-9]+\.[0-9]+)'? not found")
GLIBCXX_NEEDED = re.compile(r"GLIBCXX_([0-9.]+)'? not found")


LOG_MAX_AGE = 12 * 3600   # a finder log untouched this long belongs to no running server (a live one is written to)


def sweep_logs(now=None):
    """Delete this user's finder logs left in the temp folder by a worker that was killed before stop() ran (SIGKILL, a
    crash): files named transapp_finder_*.log, owned by this user, unchanged for LOG_MAX_AGE. -> count."""
    now = time.time() if now is None else now
    d, n = tempfile.gettempdir(), 0
    try:
        names = os.listdir(d)
    except OSError:
        return 0
    for name in names:
        if not (name.startswith("transapp_finder_") and name.endswith(".log")):
            continue
        p = os.path.join(d, name)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or (hasattr(os, "getuid") and st.st_uid != os.getuid()):
                continue
            if now - st.st_mtime >= LOG_MAX_AGE:
                os.remove(p)
                n += 1
        except OSError:
            pass
    return n


def no_paths(text):
    """Every absolute path in `text` -> its last part ("/home/x/models/m.gguf" -> "m.gguf", "C:\\a\\b.gguf" -> "b.gguf"); a web
    address is left alone. The same rule as jobs._plain_error (the worker does not import the app's job code). A run of
    separators counts as one ("//media/x//m.gguf" -> "m.gguf"); a web address's "//" still follows its ":"."""
    def last_part(m):
        return re.split(r"[\\/]+", m.group(0).rstrip("\\/"))[-1]
    return re.sub(r"(?<![\w.:/\\-])(?:[A-Za-z]:)?(?:[\\/]+(?!api(?:[\\/]|$))[^\s\\/:*?\"'<>|]+){2,}[\\/]*", last_part,
                  text or "")


def why_start(log_tail, role):
    """A failed start's log tail + the role -> one plain sentence naming the cause. Never claims glibc unless ld.so said so."""
    tail = log_tail or ""
    m = GLIBC_NEEDED.search(tail) or GLIBCXX_NEEDED.search(tail)
    if m:
        what = "glibc" if GLIBC_NEEDED.search(tail) else "the C++ library"
        ver = m.group(1)
        return (f"the {role} text-finder build needs a newer system C library ({what} {ver}); set [finder] "
                f"{role}_loader, or use the fast pass only")
    # the loader could not find a library the build needs
    miss = re.search(r"error while loading shared libraries: ([^:]+): cannot open shared object file", tail)
    if miss:
        return f"the {role} text-finder build could not load {miss.group(1)} (a library is missing from {role}_lib_dir)"
    # any other last line the binary printed (a bad argument, a corrupt model, …), with every absolute path cut down to its
    # last part: llama-server names the model's full path on a load failure, and this sentence reaches the project
    # (finder_stock_reason, the client's answer, the folder the hosted build seals)
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    if lines:
        return f"the {role} text-finder build stopped while loading: {no_paths(lines[-1])[:200]}"
    return f"the {role} text-finder build stopped while loading"


def tiles(W, H, side, lap=TILE_LAP):
    out = []
    step = max(1, int(side * (1 - lap)))
    ys = list(range(0, max(1, H - side), step)) + [max(0, H - side)] if H > side else [0]
    xs = list(range(0, max(1, W - side), step)) + [max(0, W - side)] if W > side else [0]
    for y in sorted(set(ys)):
        for x in sorted(set(xs)):
            out.append((x, y, min(W, x + side), min(H, y + side)))
    return out


def page_tiles(W, H):
    return tiles(W, H, side=W) if H > W * 1.6 else [(0, 0, W, H)]


def parse(text):
    if not text:
        return []
    t = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    m = re.search(r"\[.*\]", t, flags=re.S)
    if not m:
        return []
    s = m.group(0)
    for cand in (s, re.sub(r",\s*([\]}])", r"\1", s)):
        try:
            v = json.loads(cand)
            return [o for o in v if isinstance(o, dict)]
        except Exception:
            pass
    out = []                 # a cut-off answer: the complete objects
    for om in re.finditer(r"\{[^{}]*\}", s):
        try:
            out.append(json.loads(om.group(0)))
        except Exception:
            pass
    return out


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def dedupe(items, thr=DEDUPE):
    keep = []
    for it in sorted(items, key=lambda t: -t["score"]):
        b = it["box"]
        if any(inter(b, k["box"]) > thr * min(area(b), area(k["box"])) for k in keep):
            continue
        keep.append(it)
    return keep


def ask(url, png, timeout):
    """One request (temperature 0, three tries) -> the answer's text, or None when the server gave none."""
    body = {"model": "qwen", "temperature": 0, "max_tokens": MAX_TOKENS,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": PROMPT},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}]}]}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.load(r)
            msg = d["choices"][0]["message"]
            return msg.get("content") or msg.get("reasoning_content") or ""
        except Exception:
            time.sleep(3 * (attempt + 1))
    return None


def tile_sent(im, box):
    """One tile of the page as it is sent -> (the PNG's bytes, (tw, th) of the tile, (sx, sy) = sent size / tile size)."""
    tile = im.crop(box)
    tw, th = tile.size
    sc = min(1.0, SIDE / max(tw, th))
    sw, sh = max(1, int(tw * sc)), max(1, int(th * sc))
    sent = tile.resize((sw, sh), Image.LANCZOS) if (sw, sh) != (tw, th) else tile
    buf = io.BytesIO()
    sent.save(buf, "PNG")
    return buf.getvalue(), (tw, th), (sw / tw, sh / th)


def find_page(url, im, timeout=900, pool=None):
    """The finds of one page -> ([{"box", "text", "kind", "score"}], seconds), or (None, seconds) when a tile got no answer.
    pool = None: the tiles are asked one after the other. pool = a thread pool ([finder] parallel > 1): the tiles are asked
    through it, side by side with the other pages' tiles; the answers are read in the tiles' order, so the finds come out
    in the same order either way."""
    W, H = im.size
    items = []
    t0 = time.time()
    boxes = page_tiles(W, H)

    def one(box):
        png, size, scale = tile_sent(im, box)
        return ask(url, png, timeout), size, scale

    waiting = [pool.submit(one, b) for b in boxes] if pool is not None else []
    for k, (x0, y0, x1, y1) in enumerate(boxes):
        text, (tw, th), (sx, sy) = waiting[k].result() if waiting else one((x0, y0, x1, y1))
        if text is None:
            for f in waiting[k + 1:]:
                f.cancel()   # the page has no answer: its tiles not yet sent are not sent
            return None, time.time() - t0
        objs = parse(text)
        vals = [v for o in objs for v in (o.get("bbox_2d") or o.get("bbox") or [])[:4] if isinstance(v, (int, float)) and math.isfinite(v)]
        pix = bool(vals) and max(vals) > 1000          # coordinates above 1000: pixels of the image sent
        for o in objs:
            b = o.get("bbox_2d") or o.get("bbox")
            if not (isinstance(b, list) and len(b) >= 4 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in b[:4])):
                continue
            if pix:
                bx = [b[0] / sx, b[1] / sy, b[2] / sx, b[3] / sy]
            else:
                bx = [b[0] / 1000 * tw, b[1] / 1000 * th, b[2] / 1000 * tw, b[3] / 1000 * th]
            bx = [min(bx[0], bx[2]) + x0, min(bx[1], bx[3]) + y0, max(bx[0], bx[2]) + x0, max(bx[1], bx[3]) + y0]
            if bx[2] - bx[0] < 2 or bx[3] - bx[1] < 2:
                continue
            if bx[0] >= W or bx[1] >= H or bx[2] <= 0 or bx[3] <= 0:
                continue   # (pixels of a larger picture than the one sent: nothing of this page, and no lettering could stand there)
            items.append({"box": [round(float(v), 1) for v in bx], "text": str(o.get("text") or ""),
                          "kind": str(o.get("kind") or "other"), "score": 1.0})
    return dedupe(items), time.time() - t0


# ---------------------------------------------------------------- the check
def norm(t):
    return "".join(unicodedata.normalize("NFKC", t or "").split()).lower()


def ned(a, b):
    if not a and not b:
        return 0.0
    if not a or not b:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] / max(len(a), len(b))


def _iou(a, b):
    i = inter(a, b)
    return i / max(1e-6, area(a) + area(b) - i)


def _centre_in(a, b):
    cx, cy = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
    return b[0] <= cx <= b[2] and b[1] <= cy <= b[3]


def matches(f, r):
    return _iou(f, r) >= 0.2 or _centre_in(f, r) or _centre_in(r, f)


def _sim(a, b):
    return 1 - ned(norm(a), norm(b))


def _join(objs, box, txt, ja):
    key = (lambda o: (-(box(o)[0] + box(o)[2]) / 2, box(o)[1])) if ja else (lambda o: (box(o)[1], box(o)[0]))
    return ("" if ja else " ").join(txt(o) or "" for o in sorted(objs, key=key))


def page_flags(items, blocks, ja, size=None, big_share=0.15, second_look=False):
    """-> {"flag": bool, "empty": bool, "unc": [block idx], "swap": [(item idx list, own, other)], "big": [item idx],
    "lone": bool}. The big items are dropped from the answer, they do not flag the page. lone (only with
    finder.second_look): the reader found no text block on the whole page and the fast model found pieces — on such a
    page its answer is the least steady (lines of the drawing taken for sound effects), so the full model is asked."""
    n = len(items)
    par = list(range(n + len(blocks)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a, f in enumerate(items):
        for b, bl in enumerate(blocks):
            if matches(f["box"], bl["bbox"]):
                par[find(a)] = find(n + b)
    groups = collections.defaultdict(lambda: ([], []))
    for x in range(len(par)):
        g = groups[find(x)]
        (g[0] if x < n else g[1]).append(x if x < n else x - n)
    empty = n == 0 and len(blocks) > 0
    unc = sorted(b for it, bl in groups.values() if not it for b in bl
                 if blocks[b].get("kind") == "text" or (blocks[b].get("score") or 0) >= UNC_SCORE)
    swap = []
    for it, bl in groups.values():
        if not it or not bl or not any(items[i].get("kind") != "sfx" for i in it) \
                or not any(blocks[b].get("kind") == "text" for b in bl):
            continue
        ti = _join([items[i] for i in it], lambda o: o["box"], lambda o: o.get("text", ""), ja)
        tb = _join([blocks[b] for b in bl], lambda o: o["bbox"], lambda o: o.get("src", ""), ja)
        if len(norm(ti)) < 2 or len(norm(tb)) < 2:
            continue
        own = _sim(ti, tb)
        other = max((_sim(ti, blocks[b].get("src") or "") for b in range(len(blocks))
                     if b not in bl and len(norm(blocks[b].get("src") or "")) >= 2), default=0.0)
        if other >= 0.5 and other - own >= SWAP_MIN:
            swap.append((sorted(it), round(own, 2), round(other, 2)))
    big = []
    if size and size[0] and size[1] and big_share > 0:
        lim = big_share * float(size[0]) * float(size[1])
        for i, f in enumerate(items):
            b = f["box"]
            if (b[2] - b[0]) * (b[3] - b[1]) >= lim and not any(matches(b, bl["bbox"]) for bl in blocks):
                big.append(i)
    lone = bool(second_look) and not blocks and n > len(big)
    return {"flag": bool(empty or unc or swap or lone), "empty": empty, "unc": unc, "swap": swap, "big": big, "lone": lone}


# ---------------------------------------------------------------- the servers
def installed(cfg, role):
    """-> the missing files of one role ("fast" / "stock"), [] when it can start (config.finder_missing)."""
    from .. import config
    return config.finder_missing(cfg, role)


def _tail(path, limit=4000):
    """The last `limit` bytes of a log file, or "" — the focus of a failed start."""
    if not path:      # already stopped (the RAM watch) and its log deleted
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - limit))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def free_ram_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    return 99.0


def slots_of(cfg):
    """[finder] parallel: how many requests the finder's server answers at the same time (1 … 16; anything else: 1)."""
    try:
        return max(1, min(16, int(cfg.get("parallel") or 1)))
    except (TypeError, ValueError):
        return 1


def ctx_of(args):
    """The context size a llama-server argument list ends up with: its last -c / --ctx-size (the server takes the last)."""
    ctx = 8192
    for i, a in enumerate(args[:-1]):
        if a in ("-c", "--ctx-size"):
            try:
                ctx = int(args[i + 1])
            except ValueError:
                pass
    return max(1, ctx)


class Server:
    """One finder llama-server (fast or stock) on 127.0.0.1:<port>, stopped on leaving the `with` block."""

    def __init__(self, cfg, role, log_dir=None):
        self.cfg, self.role, self.port = cfg, role, int(cfg.get("port") or 8198)
        self.url = f"http://127.0.0.1:{self.port}"
        # The server's log is a private temp file, never in the project folder (the hosted build seals and uploads that folder):
        # its tail names a failed start's cause (why_start), and stop() deletes it. `log_dir` is kept for callers only.
        self.log_path = None
        self.proc = None
        self._watch = threading.Event()

    def command(self):
        c, r = self.cfg, self.role
        cmd = [c[r + "_server_bin"]]
        if c.get(r + "_loader"):
            cmd = [c[r + "_loader"], "--library-path", c.get(r + "_lib_dir") or os.path.dirname(c[r + "_server_bin"])] + cmd
        # the loopback bind and the port come LAST and a --host / --port in <role>_args is dropped: llama-server takes the
        # last value of a repeated flag, so no free-form list can move the finder off 127.0.0.1
        own, more = [str(a) for a in c.get(r + "_args") or []], [str(a) for a in c.get("more_args") or []]
        if any(_is_moe_flag(a) for a in more):   # the placement flags add up: more_args' replace the model's own
            own = _without_moe(own)
        extra, args = [*own, *more], []
        i = 0
        while i < len(extra):
            a = extra[i]
            if a in ("--host", "--port"):
                i += 2
                continue
            if a.startswith(("--host=", "--port=")):
                i += 1
                continue
            args.append(a)
            i += 1
        n = slots_of(c)
        if n > 1:   # request slots: llama-server shares -c among its slots, so the context is multiplied and every slot
            args += ["-c", str(ctx_of([*BASE_ARGS, *args]) * n), "-np", str(n)]   # keeps what one request has today
        return cmd + ["--model", c[r + "_model"], "--mmproj", c[r + "_mmproj"], *BASE_ARGS, *args,
                      "--host", "127.0.0.1", "--port", str(self.port)]

    def env(self):
        from .. import config
        env = config.child_env()
        lib = self.cfg.get(self.role + "_lib_dir")
        if lib:
            env["LD_LIBRARY_PATH"] = lib + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        env["GGML_OP_OFFLOAD_MIN_BATCH"] = str(int(self.cfg.get(self.role + "_offload_min") or 900))
        return env

    def healthy(self):
        try:
            with urllib.request.urlopen(self.url + "/health", timeout=5) as r:
                return r.status == 200 and json.load(r).get("status") == "ok"
        except Exception:
            return False

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, min_ram_gb=0.0, wait=420):
        """-> None when ready, else a plain reason."""
        if installed(self.cfg, self.role):
            return "model files missing"
        if free_ram_gb() < min_ram_gb:
            return f"not enough free RAM ({free_ram_gb():.0f} GB free, needs {min_ram_gb:.0f} GB)"
        if self.healthy():
            return f"port {self.port} is taken by another program"
        sweep_logs()
        fd, self.log_path = tempfile.mkstemp(prefix=f"transapp_finder_{self.role}_", suffix=".log")
        with os.fdopen(fd, "w") as log:
            self.proc = subprocess.Popen(self.command(), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                         env=self.env(), start_new_session=True)
        threading.Thread(target=self._ram_watch, daemon=True).start()
        t0 = time.time()
        while time.time() - t0 < wait:
            if not self.alive():
                return why_start(_tail(self.log_path), self.role)
            if self.healthy():
                return None
            time.sleep(0.5)
        self.stop()
        return "the model did not start in time"

    def _ram_watch(self):
        while not self._watch.is_set() and self.alive():
            if free_ram_gb() < RAM_STOP_GB:
                self.stop()
                break
            self._watch.wait(2)

    def stop(self):
        self._watch.set()
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                p.terminate()
            try:
                p.wait(timeout=60)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except OSError:
                    p.kill()
                p.wait(timeout=10)
        lp, self.log_path = self.log_path, None
        if lp:
            try:
                os.remove(lp)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.stop()


# ---------------------------------------------------------------- the stage
def config_of():
    from .. import config
    c = dict(config.DEFAULTS["finder"])
    try:
        c.update(json.loads(os.environ.get("TRANSAPP_FINDER") or "{}") or {})
    except ValueError:
        pass
    from .common import models_dir
    return config.finder_section({"paths": {"models": models_dir()}, "finder": c})   # a relative path: under the models folder


def todo_pages(job, names):
    """The pages with a reader's layout that the finder has not looked at yet ("finder" not in the layout)."""
    out = []
    for p in pages_of(job, names):
        lay = read_json(os.path.join(job, "layout", p + ".json"))
        if isinstance(lay, dict) and "finder" not in lay:
            out.append(p)
    return out


def _pass(server, job, pages, label, timeout, results, seconds, slots=1, done=None):
    """Ask every page; a page without an answer is left out of results (the server stopping ends the pass).
    -> the pages asked. slots > 1 ([finder] parallel): that many requests at a time (_pass_slots).
    done(page, items, seconds): called for every page as its answer is there (the pass ahead keeps it)."""
    if slots > 1:
        return _pass_slots(server, job, pages, label, timeout, results, seconds, slots, done)
    asked = set()
    for n, p in enumerate(pages, 1):
        emit(stage=label, page=n, of=len(pages), name=p)
        if not server.alive() or not server.healthy():
            break
        asked.add(p)
        im = load_rgb(src_path(job, p))
        items, sec = find_page(server.url, im, timeout)
        seconds[p] = seconds.get(p, 0.0) + sec
        if items is not None:
            results[p] = items
            if done:
                done(p, items, seconds[p])
    return asked


def _pass_slots(server, job, pages, label, timeout, results, seconds, slots, done=None):
    """_pass with `slots` requests at a time: up to min(slots, pages) pages are worked on side by side and every tile's
    request goes through one pool of `slots` threads, so a project of one long page uses the slots too (its tiles) and the
    server never gets more than `slots` requests at once. The same rules as _pass: a page is announced when it starts
    (pages counted in the order they start), a page without an answer is left out, once the server has stopped no
    further page is started (the pages in work end on their own: their requests fail), and an error on a page (a
    picture that cannot be read) ends the pass and is raised."""
    asked, lock, stop, errors = set(), threading.Lock(), threading.Event(), []
    todo = collections.deque(pages)
    started = [0]
    with concurrent.futures.ThreadPoolExecutor(max_workers=slots) as pool:
        def work():
            while not stop.is_set():
                with lock:
                    if not todo:
                        return
                    p = todo.popleft()
                    started[0] += 1
                    emit(stage=label, page=started[0], of=len(pages), name=p)
                if not server.alive() or not server.healthy():
                    stop.set()
                    return
                with lock:
                    asked.add(p)
                try:
                    items, sec = find_page(server.url, load_rgb(src_path(job, p)), timeout, pool)
                except BaseException as e:   # as in _pass: the stage fails with it (after the pages in work have ended)
                    errors.append(e)
                    stop.set()
                    return
                with lock:
                    seconds[p] = seconds.get(p, 0.0) + sec
                    if items is not None:
                        results[p] = items
                        if done:
                            done(p, items, seconds[p])

        threads = [threading.Thread(target=work, daemon=True) for _ in range(min(slots, len(pages)))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    if errors:
        raise errors[0]
    return asked


def ahead_path(job, page):
    return os.path.join(job, "finder", page + ".ahead.json")


def ahead_answer(job, page):
    """A page's answer kept by the fast pass ahead -> (items, seconds), or None (no file, or not one of ours: the
    stage then asks the page itself)."""
    a = read_json(ahead_path(job, page))
    if not isinstance(a, dict) or not isinstance(a.get("items"), list):
        return None
    items = a["items"]
    for it in items:
        if not (isinstance(it, dict) and isinstance(it.get("box"), list) and len(it["box"]) == 4
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in it["box"])
                and isinstance(it.get("text"), str) and isinstance(it.get("kind"), str)):
            return None
    sec = a.get("seconds")
    return items, float(sec) if isinstance(sec, (int, float)) and not isinstance(sec, bool) and math.isfinite(sec) else 0.0


def ahead(job, names):
    """⏩ The fast pass alone, beside the reading (module text): the named pages asked in their order, as the stage's
    step 1 asks them, each answer kept as it comes. Nothing else is written: no layout, no mask, no page record. No
    fast model, a server that does not start, a page without an answer: no kept answer, and the stage asks."""
    cfg = config_of()
    pages = pages_of(job, names) if names else []
    kept = [0]
    if pages and not installed(cfg, "fast"):
        log_dir = os.path.join(job, "finder")
        os.makedirs(log_dir, exist_ok=True)

        def keep(p, items, sec):
            write_json(ahead_path(job, p), {"items": items, "seconds": round(sec, 3)})
            kept[0] += 1
            emit(kept=p)

        emit(stage="loading", what="text finder")
        with Server(cfg, "fast", log_dir) as s:
            why = s.start(float(os.environ.get("TRANSAPP_FINDER_MIN_RAM_GB") or 0))
            if why is None:
                _pass(s, job, pages, "finding text", int(cfg.get("page_seconds") or 900), {}, {}, slots_of(cfg), keep)
            else:
                emit(warning=f"text finder (fast): {why}")
    emit(done="finder_ahead", pages=kept[0])


def finder(job, names):
    cfg = config_of()
    opts = job_options(job)
    pages = todo_pages(job, names)
    if not pages:
        emit(done="finder", pages=0)
        return
    log_dir = os.path.join(job, "finder")
    lays = {p: read_json(os.path.join(job, "layout", p + ".json")) for p in pages}
    timeout = int(cfg.get("page_seconds") or 900)
    big_share = float(cfg.get("big_share") if cfg.get("big_share") is not None else 0.15)
    min_ram = float(os.environ.get("TRANSAPP_FINDER_MIN_RAM_GB") or 0)
    fast, stock, seconds, notes, used = {}, {}, {}, {}, {}
    if installed(cfg, "fast") and installed(cfg, "stock"):
        notes = {p: NOTE_MISSING for p in pages}
    else:
        if not installed(cfg, "fast"):
            for p in pages:   # ⏩ the answers the fast pass ahead kept (beside the reading): those pages are not asked
                a = ahead_answer(job, p)
                if a is not None:
                    fast[p], seconds[p] = a
            rest = [p for p in pages if p not in fast]
            if rest:
                emit(stage="loading", what="text finder")
                with Server(cfg, "fast", log_dir) as s:
                    why = s.start(min_ram)
                    if why is None:
                        _pass(s, job, rest, "finding text", timeout, fast, seconds, slots_of(cfg))
                    else:
                        emit(warning=f"text finder (fast): {why}")
        flags = {}
        for p in pages:
            if p in fast:
                lay = lays[p]
                flags[p] = page_flags(fast[p], lay.get("blocks") or [], lay.get("src") == "ja",
                                      (lay.get("w"), lay.get("h")), big_share, cfg.get("second_look") is True)
        again = [p for p in pages if p not in fast or flags[p]["flag"]]
        asked = set()
        if again and installed(cfg, "stock"):
            for p in again:
                notes[p] = NOTE_MISSING
        elif again:
            emit(stage="loading", what="text finder (full model)")
            with Server(cfg, "stock", log_dir) as s:
                why = s.start(min_ram)
                if why is None:
                    asked = _pass(s, job, again, "finding text again", timeout, stock, seconds, slots_of(cfg))
                else:
                    # the stock build could not start: the flagged pages keep the FAST pass's result (that answer is real
                    # and already merged for the pages around them), the cause told to the app once in plain words, and
                    # the server is not retried — `with Server` has already stopped it and nothing starts it again.
                    emit(warning=f"text finder (full model): {why}")
                    emit(stock_failed=True, reason=why)
                    for p in again:
                        notes[p] = NOTE_START_SOFT if p in fast else NOTE_START
        stock_dead = any(n == NOTE_START_SOFT for n in notes.values())
        for p in pages:
            if p in again:
                if p in stock:
                    used[p] = ("stock", stock[p], [])
                elif stock_dead and p in fast:
                    # the stock build never started: keep the fast pass's answer for this page rather than the reader's
                    # layout — the fast model did answer it, and its neighbours are merged from the same answer.
                    drop = set(flags[p]["big"]) if p in flags else set()
                    used[p] = ("fast", [it for i, it in enumerate(fast[p]) if i not in drop], sorted(drop))
                elif p not in notes:
                    notes[p] = NOTE_NO_ANSWER if p in asked else NOTE_STOPPED
            else:
                drop = set(flags[p]["big"])
                used[p] = ("fast", [it for i, it in enumerate(fast[p]) if i not in drop], sorted(drop))
        for p in pages:
            if p in used and not used[p][1] and (lays[p].get("blocks") or []):
                del used[p]
                notes[p] = NOTE_EMPTY
    # the merge, page by page (layout and text mask written whole; the layout last, it marks the page done)
    from . import bare_shape, drawn_shape, paper_box, see_through
    for n, p in enumerate(pages, 1):
        emit(stage="placing found text", page=n, of=len(pages), name=p)
        lay = lays[p]
        im_np = np.asarray(load_rgb(src_path(job, p)))
        bp = os.path.join(job, "masks", p + "_bubbles.png")
        held = np.asarray(Image.open(bp)) if os.path.isfile(bp) else None
        blab = paper_box.own_labels(held, lay)
        mended = blab is not held   # (a stopped run's labels: they go off the disk too, though this run cuts and boxes nothing)
        rec, cut = {"seconds": round(seconds.get(p, 0.0), 2)}, 0
        tp = os.path.join(job, "masks", p + "_text.png")
        tl = np.asarray(Image.open(tp)) if os.path.isfile(tp) else None
        if p in used:
            src, items, drop = used[p]
            from .qwen_merge import cut_joined, joined_rows, merge_page, on_rows, one_each, part_finds, parted_outside, sound_beside, whole_again
            lay, blab = bare_shape.again(lay, items, blab)   # (its balloons are looked for anew below, with the finder's words)
            was = len(lay.get("bubbles") or [])
            blab = whole_again(lay, items, blab)
            mended = blab is not held
            items = joined_rows(lay, parted_outside(lay, sound_beside(lay, items, im_np, blab), im_np, blab), im_np, blab)
            items = part_finds(lay, on_rows(lay, one_each(lay, items, im_np, blab), im_np, blab), im_np, blab)
            lay, blab = cut_joined(lay, items, im_np, blab)
            cut = len(lay.get("bubbles") or []) - was
            new, tl, added = merge_page(lay, items, im_np, blab, tl, opts)
            new["finder"] = src
            save_picture(Image.fromarray(tl, mode="I"), tp)
            rec.update(used=src, found=len(items), added=added, dropped_big=drop)
        else:
            new = dict(lay, finder="app")
            rec.update(used="app", note=notes.get(p, NOTE_NO_ANSWER))
            emit(page_note=rec["note"], name=p)
        try:
            new, blab, boxed = paper_box.take(new, im_np, blab, lay["src"], tl)   # speech in a drawn box no balloon was found for
        except Exception as e:   # noqa: BLE001 - the page stays as it was found (take changes nothing of what it is given)
            boxed, rec["boxed_error"] = 0, e.__class__.__name__
            emit(boxed_error=rec["boxed_error"], name=p)   # (the app logs it)
        new, blab, tl, drawn, wrong = drawn_shape.look(new, im_np, blab, tl, p)   # words on a face: the face is no balloon
        new, blab, seen, amiss = see_through.look(new, im_np, blab, tl, p)   # a balloon the drawing shines through: its own shape, not the panel's
        new, blab, tl, bare, missed = bare_shape.look(new, im_np, blab, tl, p)   # a balloon without an outline, straight on the picture
        if seen:
            rec["through"] = seen
        if amiss:
            rec["through_error"] = amiss
        if missed:
            rec["bare_error"] = missed
        if wrong:
            rec["drawn_error"] = wrong
        if cut:
            rec["cut"] = cut
        if boxed:
            rec["boxed"] = boxed
        if drawn:
            rec["drawn"] = drawn
        if bare:
            rec["bare"] = bare
        if drawn or bare:
            save_picture(Image.fromarray(tl.astype(np.int32), mode="I"), tp)
        if boxed or cut or drawn or mended or seen or bare:
            save_picture(Image.fromarray(blab), bp)   # (before the layout: a page stopped here is merged again, own_labels)
        write_json(os.path.join(log_dir, p + ".json"), rec)
        write_json(os.path.join(job, "layout", p + ".json"), new)
        try:   # the page is done: its answer kept by the pass ahead has served
            os.remove(ahead_path(job, p))
        except OSError:
            pass
    emit(done="finder", pages=len(pages), fast=sum(1 for v in used.values() if v[0] == "fast"),
         stock=sum(1 for v in used.values() if v[0] == "stock"), app=len(pages) - len(used))
