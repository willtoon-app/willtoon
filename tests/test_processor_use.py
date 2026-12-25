# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ What a run uses beside the card (measured on real pages), two settings, each off unless set:
- gpu.quiet_threads: the workers' reader threads (onnxruntime) sleep while idle (worker/common.quiet_threads,
  passed to the workers as TRANSAPP_GPU_QUIET_THREADS): the same numbers, less processor;
- gpu.left_readers: the leftover check keeps its reader for the run and looks at a page's bands with several readers
  side by side (worker/typeset._left_reader, PaddleReader.side_by_side / _page_pass): the same lines, in the same
  order, the same cap.
(A third, the planner's lines beyond its request slots, measured as no gain in the hosted container - the card is
its limit - and is not in the app.) No model, no GPU.
Usage: <python> tests/test_processor_use.py"""
import os
import sys
import threading
import time
import types

import numpy as np

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import config  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.worker import common, paddle_ocr, typeset  # noqa: E402

check = Check()
NAMES = ("TRANSAPP_GPU_QUIET_THREADS", "TRANSAPP_GPU_LEFT_READERS")
for k in NAMES:
    os.environ.pop(k, None)

# ================================================================ the settings
print("— the settings")
check(config.DEFAULTS["gpu"]["quiet_threads"] is False and config.DEFAULTS["gpu"]["left_readers"] == 1,
      "both are off unless set")
root0 = tmp_root("processor_use_cfg_")
os.environ.update({"TRANSAPP_GPU_QUIET_THREADS": "true", "TRANSAPP_GPU_LEFT_READERS": "3"})
try:
    got = config.load(os.path.join(root0, "none.toml"), secrets=False)
finally:
    for k in NAMES:
        os.environ.pop(k, None)
check(got["gpu"]["quiet_threads"] is True and got["gpu"]["left_readers"] == 3,
      "each is set by its environment name (the hosted container's way)")


def wenv(**gpu):
    return Jobs._worker_env(types.SimpleNamespace(cfg={"paths": {"models": "/made/up"}, "gpu": gpu}, mp=64.0))


e = wenv(quiet_threads=True, left_readers=4)
check(e["TRANSAPP_GPU_QUIET_THREADS"] == "1" and e["TRANSAPP_GPU_LEFT_READERS"] == "4", "the app passes both to its workers")
os.environ.update({"TRANSAPP_GPU_QUIET_THREADS": "1", "TRANSAPP_GPU_LEFT_READERS": "9"})
try:
    e = wenv()
finally:
    for k in NAMES:
        os.environ.pop(k, None)
check(e["TRANSAPP_GPU_QUIET_THREADS"] == "0" and e["TRANSAPP_GPU_LEFT_READERS"] == "1",
      "…from its own config, whatever the environment it was started in holds")
check([wenv(left_readers=v)["TRANSAPP_GPU_LEFT_READERS"] for v in ("x", 0, -2, 99, None, "3")] == ["1", "1", "1", "16", "1", "3"],
      "left_readers: a bad value = 1, never more than 16")


class Opts:   # an onnxruntime SessionOptions stood in for
    def __init__(self):
        self.entries = []

    def add_session_config_entry(self, k, v):
        self.entries.append((k, v))


def quiet(v):
    if v is None:
        os.environ.pop("TRANSAPP_GPU_QUIET_THREADS", None)
    else:
        os.environ["TRANSAPP_GPU_QUIET_THREADS"] = v
    so = Opts()
    return common.quiet_threads(so), so.entries


on = [quiet(v) for v in ("1", "true", "YES", "on")]
off = [quiet(v) for v in (None, "", "0", "false", "no", "2")]
quiet(None)
check(all(a == (True, [("session.intra_op.allow_spinning", "0")]) for a in on),
      "quiet_threads on: the session's threads are told not to wait actively, nothing else is set")
check(all(a == (False, []) for a in off), "quiet_threads off, unset or unclear: the session options are left as they are")
try:
    import onnxruntime as ort
except ImportError:
    ort = None
if ort is None:
    print("(onnxruntime is not installed here: the two session makers are not called)")
else:
    from transapp.worker import art_plan as worker_plan

    made = []
    real_session = ort.InferenceSession

    def spy_session(path, so, providers=None):
        try:
            made.append(so.get_session_config_entry("session.intra_op.allow_spinning"))
        except Exception:   # noqa: BLE001 - no such entry
            made.append(None)
        return path

    ort.InferenceSession = spy_session
    try:
        for v in ("1", None):
            quiet(v)
            paddle_ocr._session("made-up.onnx", 4)
            worker_plan._cpu_session("made-up.onnx", 4)
    finally:
        ort.InferenceSession = real_session
        quiet(None)
    check(made == ["0", "0", None, None],
          f"both session makers (the page reader's, the planner's read-back) follow the setting ({made})")

# ================================================================ a page's bands side by side
print("— a page's bands, side by side")


def kb(x, y, w, h, pad=2.0):   # a (box, kernel) pair as the line finder gives it
    k = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])
    return np.float32([[x - pad, y - pad], [x + w + pad, y - pad], [x + w + pad, y + h + pad], [x - pad, y + h + pad]]), k


class Band(paddle_ocr.PaddleReader):
    """The line finder and the recogniser stood in for; the pass itself runs. A band's first pixel names it: band b
    holds `per(b)` lines, read as "b<band>-<line>"; `wait(b)` seconds pass in its finder (the bands end out of order)."""
    log, lock = None, None

    def __init__(self, per, wait=lambda b: 0.0, fail=None):
        self.per, self.wait, self.fail, self.inside, self.together = per, wait, fail, 0, 0

    def find_lines(self, bgr, up=None, long_side=None, pad=None):
        b = int(bgr[0, 0, 0])
        with Band.lock:
            self.inside += 1
            self.together = max(self.together, self.inside)
            Band.log.append((b, id(self), threading.current_thread().name))
        try:
            time.sleep(self.wait(b))
            if self.fail == b:
                raise RuntimeError("made-up finder fault")
            return [kb(20.0 + 64 * (i % 20), 10.0 + 30 * (i // 20), 40, 10) for i in range(self.per(b))]
        finally:
            with Band.lock:
                self.inside -= 1

    def cut(self, bgr, box):
        return np.full((10, 40, 3), int(bgr[0, 0, 0]), np.uint8)

    def recognise(self, pics):
        return [(f"b{int(p[0, 0, 0])}-{i}", 0.9) for i, p in enumerate(pics)]


def page_of(bands):
    step = paddle_ocr.PAGE_TILE - paddle_ocr.PAGE_LAP
    page = np.zeros((bands * step + paddle_ocr.PAGE_LAP, 1600, 3), np.uint8)
    for b in range(bands):   # (a band starts at b * step: its first pixel is b)
        page[b * step:(b + 1) * step] = b
    return page


def run(page, per, readers, k=1.0, wait=lambda b: 0.0, fail=None):
    Band.log, Band.lock = [], threading.Lock()
    r = Band(per, wait, fail)
    r.mates = [Band(per, wait, fail) for _ in range(readers - 1)]
    return r._page_pass(page, k), r


def same_rows(a, b):
    if a is None or b is None:
        return a is b
    return len(a) == len(b) and all(x[:7] == y[:7] and np.array_equal(x[7], y[7]) for x, y in zip(a, b))


page = page_of(12)
per = lambda b: 3 + (b * 7) % 5   # noqa: E731
one, r1 = run(page, per, 1)
check(len(one) == sum(per(b) for b in range(12)) and [x[4] for x in one[:4]] == ["b0-0", "b0-1", "b0-2", "b1-0"]
      and len({t[2] for t in Band.log}) == 1, f"one reader: 12 bands one after the other, in this thread ({len(one)} lines)")
step = paddle_ocr.PAGE_TILE - paddle_ocr.PAGE_LAP
first = {int(x[4][1:].split("-")[0]): x for x in one if x[4].endswith("-0")}   # each band's first line
check(len(first) == 12 and all(abs(first[b][1] - (first[0][1] + b * step)) < 0.01
                               and abs(first[b][3] - (first[0][3] + b * step)) < 0.01
                               and abs(float(first[b][7][:, 1].min()) - first[b][1]) < 0.01
                               and first[b][0] == first[0][0] and first[b][2] == first[0][2] for b in range(12)),
      "…every line stands at its band's place on the page (its box and its outline moved down by the band's start)")
slow_first = lambda b: 0.02 * (12 - b)   # noqa: E731 - the first bands take longest: they end last
for n in (2, 4):
    got, r = run(page, per, n, wait=slow_first)
    users = {}
    for b, who, th in Band.log:
        users.setdefault(who, set()).add(th)
    check(same_rows(one, got), f"{n} readers: the same lines in the same order, whichever band ends first")
    check(len(users) == n and max(x.together for x in [r] + r.mates) == 1 and sorted(b for b, _w, _t in Band.log) == list(range(12)),
          f"…every band looked at once, all {n} readers at work, each on one band at a time")
half, _r = run(page, per, 1, k=0.5)
got, _r = run(page, per, 3, k=0.5, wait=slow_first)
half_first = [x for x in half if x[4].endswith("-0")]   # (the page at half size: half as many bands)
check(same_rows(half, got) and not same_rows(one, half) and len(half_first) >= 6
      and all(abs(x[0] - 2 * first[0][0]) < 0.01 and abs(x[1] - 2 * (first[0][1] + j * step)) < 0.01
              and abs(float(x[7][:, 1].min()) - x[1]) < 0.01 for j, x in enumerate(half_first)),
      "a scaled page: the lines are scaled back the same way (a band's place and its lines' boxes, in page pixels)")
got, r = run(page_of(1), per, 3)
alone = len(Band.log) == 1 and all(w == id(r) and "bands" not in t for _b, w, t in Band.log)
check(same_rows(got, run(page_of(1), per, 1)[0]) and alone, "a page of one band: the first reader alone, no thread started")
cap = paddle_ocr.PAGE_LINES // 10 + 1   # in each band: the tenth band passes the cap
many = lambda b: cap   # noqa: E731
ref, _r = run(page_of(19), many, 1)
n_one = len(Band.log)
got, _r = run(page_of(19), many, 3, wait=lambda b: 0.02)
check(ref is None and got is None and n_one == 10 and 10 <= len(Band.log) <= 12,
      f"more found lines than PAGE_LINES: no lines either way; the bands still waiting are not looked at ({len(Band.log)} of 19)")
r = Band(many)
r.mates = [Band(many), Band(many)]
Band.log, Band.lock = [], threading.Lock()
check(r.page_lines(page_of(19)) == [], "…page_lines answers no lines, as with one reader")
for n in (1, 3):
    try:
        run(page, per, n, fail=5)
        check(False, f"{n} reader(s): a finder fault on one band reaches the caller")
    except RuntimeError as err:
        check(str(err) == "made-up finder fault", f"{n} reader(s): a finder fault on one band reaches the caller")

# ---- side_by_side: the further readers are made once
made = []
RealReader = paddle_ocr.PaddleReader


class Made(RealReader):
    broken = False

    def __init__(self, det_dir, rec_dir, joiner=" ", threads=4):
        if Made.broken:
            raise RuntimeError("made-up load fault")
        self.joiner, self._made, self.mates = joiner, (det_dir, rec_dir, threads), []
        made.append((det_dir, rec_dir, joiner, threads))


paddle_ocr.PaddleReader = Made
try:
    first = Made("det", "rec", "", 4)
    made.clear()
    check(first.side_by_side(3) is first and len(first.mates) == 2 and made == [("det", "rec", "", 4)] * 2,
          "side_by_side(3): two further readers of the same models, joiner and threads")
    kept = list(first.mates)
    first.side_by_side(3)
    check(first.mates == kept and len(made) == 2, "…asked again: the same readers, none made")
    first.side_by_side(2)
    check(first.mates == kept[:1], "side_by_side(2): one is let go")
    first.side_by_side(1)
    check(first.mates == [], "side_by_side(1): one band after the other, as before")
    first.side_by_side(99)
    check(len(first.mates) == 15, "never more than 16 readers")
    first.side_by_side(1)
    Made.broken = True
    check(first.side_by_side(4) is first and first.mates == [], "a further reader that cannot be loaded: the ones there are, no fault")
    Made.broken = False
finally:
    paddle_ocr.PaddleReader = RealReader
bare = Band(per)
check(bare.side_by_side(4) is bare and not bare.mates, "a reader not made by PaddleReader's own constructor: left alone")

# ================================================================ the leftover check's reader
print("— the leftover check's reader")
from transapp.worker import ocr  # noqa: E402

loads = []


class Whole:   # a reader that reads a whole page
    def __init__(self):
        self.n = []

    def side_by_side(self, n):
        self.n.append(n)
        return self


class Crops:   # a reader that reads a crop at a time (manga-ocr): no side_by_side
    pass


def fake_load(name, models):
    loads.append((name, models))
    return Crops() if name == "manga-ocr" else Whole()


real_load, ocr.load = ocr.load, fake_load
typeset._LEFT_READERS.clear()
try:
    a = typeset._left_reader("paddle-ko", "/m", "3")
    b = typeset._left_reader("paddle-ko", "/m", "3")
    check(a is b and loads == [("paddle-ko", "/m")] and a.n == [3, 3], "the reader is loaded once a process and kept for the next pages")
    for v in (None, "", "x", "0", "-3", 1):
        typeset._left_reader("paddle-ko", "/m", v)
    check(a.n[2:] == [1] * 6, f"left_readers unset, 1 or unclear: one band after the other ({a.n[2:]})")
    c = typeset._left_reader("paddle-en", "/m", "2")
    d = typeset._left_reader("paddle-ko", "/other", "2")
    check(c is not a and d is not a and len(loads) == 3, "another engine or models folder: its own reader")
    m = typeset._left_reader("manga-ocr", "/m", "4")
    check(isinstance(m, Crops) and typeset._left_reader("manga-ocr", "/m", "4") is m and len(loads) == 4,
          "a reader that reads a crop at a time: kept too, otherwise untouched")
    asked = []

    def spy_reader(name, models, beside=None):
        asked.append(beside)
        raise RuntimeError("made-up: stop here")

    real_reader, typeset._left_reader = typeset._left_reader, spy_reader
    os.environ["TRANSAPP_GPU_LEFT_READERS"] = "5"
    try:
        out = typeset.check_left(root0, "001", {"src": "ko"}, {}, {"src": "ko"}, None, None)
    finally:
        typeset._left_reader = real_reader
        os.environ.pop("TRANSAPP_GPU_LEFT_READERS", None)
    check(asked == ["5"] and out is None, "check_left asks for the reader with the worker's TRANSAPP_GPU_LEFT_READERS; a fault = not checked")
finally:
    ocr.load = real_load
    typeset._LEFT_READERS.clear()

check.done()
