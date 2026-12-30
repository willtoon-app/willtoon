# SPDX-License-Identifier: AGPL-3.0-only
"""The text finder stage (transapp/worker/finder.py): the fast pass, the check, the stock pass of the flagged pages, the
fall-back to the reader's layout with a plain note, the big-box drop, the records, and the request / parse / tile / dedupe /
check helpers. The servers are tests/fake_finder_server.py started by finder.Server exactly like llama-server (same command
line, same /health and /v1/chat/completions), answering from a scenario file given as --model. Made-up pages, no model, no
graphics card. Run: python tests/test_worker_finder.py"""
import contextlib
import io
import json
import os
import socket
import stat
import subprocess
import sys
import time
import types

os.environ["CUDA_VISIBLE_DEVICES"] = ""   # never the graphics card in a test
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker, Page, new_job  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests import fake_finder_server as ffs  # noqa: E402
from tests.fake_llm import scratch_dir  # noqa: E402
from transapp.worker import finder as F  # noqa: E402

check = Checker()
F.RAM_STOP_GB = 0                     # the RAM watch would stop a server on a small test machine: not what is tested here
F.time = types.SimpleNamespace(time=time.time, sleep=lambda s: time.sleep(min(s, 0.05)))   # the retries' waits, short

# ---------------------------------------------------------------- made-up project
# page 001 (600 x 800) and 002 (640 x 800): a balloon with a vertical column + a vertical caption outside balloons
BAL = (150, 200, 100, 150)                      # cx, cy, rx, ry -> its text block [126, 113, 174, 287]
CAP = [400, 50, 450, 300]
F_BAL = ([128, 115, 172, 285], "あいう", "bubble")
F_CAP = ([402, 52, 448, 298], "かきく", "caption")
F_SIGN = ([300, 600, 500, 650], "さしす", "sign")          # outside every block: a new block
F_BIG = ([20, 320, 580, 560], "たちつ", "background")      # 28 % of the page, touches no block: the phantom box
SIZES = {"001": (600, 800), "002": (640, 800)}


def project(pages=("001", "002")):
    job = new_job("finder", {"src": "ja", "dst": "en"})
    for p in pages:
        W, H = SIZES[p]
        pg = Page(W, H, "ja")
        pg.panels = [[0, 0, W, H]]
        pg.balloon(*BAL)
        pg.caption(CAP)
        pg.write(job, p, clean=False)
    return job


def key(p):
    return "%dx%d" % SIZES[p]


def ans(p, *finds, wrap="plain"):
    return ffs.answer(finds, SIZES[p], wrap)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


TMP = scratch_dir("worker", "finder_bin_")
WRAP = os.path.join(TMP, "fake-llama-server")
with open(WRAP, "w") as f:
    f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(REPO, "tests", "fake_finder_server.py")}" "$@"\n')
os.chmod(WRAP, os.stat(WRAP).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
MMPROJ = os.path.join(TMP, "mmproj.gguf")
open(MMPROJ, "wb").close()


def cfg_of(name, fast=None, stock=None, port=None):
    """A [finder] config: fast / stock = a scenario dict (written as that role's "model" file) or None (not installed)."""
    c = {"port": port or free_port(), "page_seconds": 30, "big_share": 0.15}
    for role, sc in (("fast", fast), ("stock", stock)):
        if sc is None:
            c.update({role + "_server_bin": "", role + "_model": "", role + "_mmproj": ""})
            continue
        sc = dict(sc, log=os.path.join(TMP, f"{name}_{role}.log"))
        c.update({role + "_server_bin": WRAP, role + "_model": ffs.scenario(os.path.join(TMP, f"{name}_{role}.json"), **sc),
                  role + "_mmproj": MMPROJ, role + "_args": []})
    return c


def requests(name, role):
    p = os.path.join(TMP, f"{name}_{role}.log")
    if not os.path.isfile(p):
        return None                      # the server never got a request (or never started)
    with open(p, encoding="utf-8") as f:
        return ["%dx%d" % (r["w"], r["h"]) for r in map(json.loads, f)]


def run(job, cfg, names=()):
    """finder.finder in this process with the config the app passes (TRANSAPP_FINDER) -> the emitted JSON lines."""
    os.environ["TRANSAPP_FINDER"] = json.dumps(cfg)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        F.finder(job, list(names))
    return [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]


def lay(job, p):
    with open(os.path.join(job, "layout", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def rec(job, p):
    with open(os.path.join(job, "finder", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def tmask(job, p):
    return np.asarray(Image.open(os.path.join(job, "masks", p + "_text.png"))).astype(np.int64)


def done_line(ev):
    return next((e for e in ev if e.get("done") == "finder"), {})


def boxes_near(a, b, tol=1.0):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# ---------------------------------------------------------------- helpers: parse, tiles, dedupe, the check
print("— helpers")
plain = '[{"bbox_2d": [1, 2, 3, 4], "text": "a", "kind": "sign"}]'
check(F.parse(plain) == json.loads(plain), "parse: a plain JSON list")
check(F.parse("```json\n" + plain + "\n```") == json.loads(plain), "…inside a ```json fence")
check(F.parse("<think>x [y] z</think>" + plain) == json.loads(plain), "…after a <think> part (its brackets ignored)")
check(F.parse('[{"bbox_2d": [1, 2, 3, 4], "text": "a",},]') == [{"bbox_2d": [1, 2, 3, 4], "text": "a"}], "…with trailing commas")
cut = '[{"bbox_2d": [1, 2, 3, 4], "text": "a"}, {"bbox_2d": [5, 6, 7, 8], "text": "b"}, {"bbox_2d": [9, 9'
check({"bbox_2d": [1, 2, 3, 4], "text": "a"} in F.parse(cut), "a cut-off answer: its first complete object is kept")
cut2 = cut + ', 10]}, {"bbox_2d": [1]'
check(len(F.parse(cut2)) == 3, "…a cut-off answer ending in a ]: its three complete objects")
check(F.parse("") == [] and F.parse(None) == [] and F.parse("no list here") == [], "…empty, None or prose -> []")
check(F.parse('["a", {"text": "b"}, 3]') == [{"text": "b"}], "…only the objects of the list")
# json.loads takes Infinity / NaN; such a box is dropped, the finite one kept, nothing raises
from PIL import Image as _Im  # noqa: E402
_ask = F.ask
F.ask = lambda url, png, timeout: ('[{"bbox_2d": [10, 10, Infinity, 50], "text": "x"}, {"bbox_2d": [-Infinity, 1, 2, 3]},'
                                    ' {"bbox_2d": [NaN, 1, 2, 3]}, {"bbox_2d": [100, 100, 300, 300], "text": "ok"}]')
try:
    _items, _ = F.find_page("http://x", _Im.new("RGB", (600, 800), "white"))
finally:
    F.ask = _ask
check([i["text"] for i in (_items or [])] == ["ok"], "a reply with Infinity / NaN coordinates: those boxes dropped, the finite one kept")
check(F.page_tiles(600, 800) == [(0, 0, 600, 800)], "page_tiles: a page up to 1.6 x its width is one tile")
check(F.page_tiles(500, 1000) == [(0, 0, 500, 500), (0, 440, 500, 940), (0, 500, 500, 1000)],
      "…a taller one: square tiles of its width, 12 % overlap, the last one at the bottom")
d = F.dedupe([{"box": [0, 0, 10, 10], "score": 0.5}, {"box": [1, 1, 9, 9], "score": 0.9}, {"box": [20, 20, 30, 30], "score": 0.1}])
check([x["box"] for x in d] == [[1, 1, 9, 9], [20, 20, 30, 30]], "dedupe: one lying > 0.7 inside a higher-scored find is the same")
d = F.dedupe([{"box": [0, 0, 10, 10], "score": 1.0}, {"box": [5, 0, 15, 10], "score": 1.0}])
check(len(d) == 2, "…a half overlap is two finds")
blk = [{"bbox": [100, 100, 150, 300], "kind": "text", "score": 0.9, "src": "あいうえお"},
       {"bbox": [300, 100, 350, 300], "kind": "text", "score": 0.9, "src": "かきくけこ"},
       {"bbox": [500, 500, 520, 520], "kind": "sfx", "score": 0.3, "src": ""}]
it = lambda b, t="x", k="bubble": {"box": b, "text": t, "kind": k, "score": 1.0}   # noqa: E731
r = F.page_flags([], blk, True, (600, 800))
check(r["flag"] and r["empty"], "page_flags: no find while the reader has blocks -> flagged (empty)")
check(F.page_flags([], [], True, (600, 800))["flag"] is False, "…no find and no block -> not flagged")
r = F.page_flags([it([100, 100, 150, 300], "あいうえお")], blk, True, (600, 800))
check(r["flag"] and r["unc"] == [1], "…a reader text block no find covers -> flagged (unc), the low-score sfx block not counted")
r = F.page_flags([it([100, 100, 150, 300], "あいうえお"), it([300, 100, 350, 300], "かきくけこ")], blk, True, (600, 800))
check(not r["flag"], "…every text block covered with its own reading -> not flagged")
r = F.page_flags([it([100, 100, 150, 300], "かきくけこ"), it([300, 100, 350, 300], "かきくけこ")], blk, True, (600, 800))
check(r["flag"] and r["swap"] and r["swap"][0][0] == [0], "…a find reading another block's text -> flagged (swap)")
r = F.page_flags([it([100, 100, 150, 300], "かきくけこ", "sfx"), it([300, 100, 350, 300], "かきくけこ")], blk, True, (600, 800))
check(not r["swap"], "…but not for a group of sound effects only")
big = it([0, 560, 600, 800], "ん")                      # 30 % of the page, clear of every block
r = F.page_flags([it([100, 100, 150, 300], "あいうえお"), it([300, 100, 350, 300], "かきくけこ"), big], blk, True, (600, 800))
check(r["big"] == [2] and not r["flag"], "…a find over 15 % of the page touching no block: listed as big, not flagged")
check(F.page_flags([big], blk[:2], True, None)["big"] == [], "…without the page size the big rule is skipped")
check(F.page_flags([big], blk[:2], True, (600, 800), big_share=0)["big"] == [], "…big_share 0 = the rule off")
cfg0 = cfg_of("inst", fast={"answers": {}})
check(F.installed(cfg0, "fast") == [] and F.installed(cfg0, "stock") == ["[finder] stock_…"] * 3,
      "installed: [] when the files exist, the missing names otherwise")

# ---------------------------------------------------------------- the stage
print("— all pages answered by the fast model")
job = project()
m_before = {p: tmask(job, p) for p in SIZES}
cfg = cfg_of("allfast", fast={"answers": {key(p): ans(p, F_BAL, F_CAP, F_SIGN) for p in SIZES}},
             stock={"answers": {}})
ev = run(job, cfg)
check(all(lay(job, p).get("finder") == "fast" for p in SIZES), "both pages: layout marked finder = fast")
check(requests("allfast", "stock") is None, "…the stock model was never asked (no flagged page)")
check(sorted(requests("allfast", "fast") or []) == sorted(key(p) for p in SIZES), "…the fast model got one request per page")
r1 = rec(job, "001")
check(r1.get("used") == "fast" and r1.get("found") == 3 and r1.get("dropped_big") == [] and "note" not in r1
      and isinstance(r1.get("seconds"), (int, float)), f"…finder/001.json used / found / dropped_big / seconds, no note ({r1})")
check(not any(isinstance(v, str) and v in ("あいう", "かきく", "さしす") for v in r1.values()), "…no page text in the record")
L = lay(job, "001")
found = [b for b in L["blocks"] if b.get("found")]
check(len(found) == 3 and all(b.get("extra") == "finder" for b in found), "…the 3 finds are the page's blocks now (found, finder)")
check(len(L["blocks"]) == 3, "…the reader's 2 overlapping blocks were replaced, nothing doubled")
sign = next((b for b in found if boxes_near(b["bbox"], F_SIGN[0])), None)
check(sign is not None and sign.get("bubble") is None, "…the sign outside the balloon is a block of its own")
bal = next((b for b in found if boxes_near(b["bbox"], F_BAL[0])), None)
check(bal is not None and bal.get("bubble") == 0, "…the balloon's find is in balloon 0")
m1 = tmask(job, "001")
check(sign is not None and (m1[600:649, 300:499] == sign["id"]).all() and set(np.unique(m1[600:650, 300:500])) <= {0, sign["id"]},
      "…the text mask holds the new block over the sign (its box, as read back from 0..1000)")
check(not np.array_equal(m1, m_before["001"]), "…the text mask was rewritten")
dl = done_line(ev)
check(dl.get("pages") == 2 and dl.get("fast") == 2 and dl.get("stock") == 0 and dl.get("app") == 0, f"…done line ({dl})")
ev2 = run(job, cfg)
check(done_line(ev2).get("pages") == 0, "a second run: the pages the finder has looked at are not asked again")

print("— a flagged page goes to the stock model")
job = project()
cfg = cfg_of("flag", fast={"answers": {key("001"): ans("001", F_BAL, F_CAP), key("002"): ans("002", F_BAL)}},
             stock={"answers": {key("002"): ans("002", F_BAL, F_CAP, F_SIGN)}})
ev = run(job, cfg)
check(lay(job, "001").get("finder") == "fast" and lay(job, "002").get("finder") == "stock",
      "page 001 fast; page 002 (the caption uncovered) stock")
check(requests("flag", "stock") == [key("002")], "…the stock model was asked only the flagged page")
r2 = rec(job, "002")
check(r2.get("used") == "stock" and r2.get("found") == 3 and r2.get("dropped_big") == [], f"…finder/002.json ({r2})")
check(r2.get("seconds", 0) >= rec(job, "001").get("seconds", 0) * 0, "…its seconds count both passes")
dl = done_line(ev)
check(dl.get("fast") == 1 and dl.get("stock") == 1 and dl.get("app") == 0, f"…done line ({dl})")

print("— the fast model does not start -> the stock model reads every page")
job = project()
cfg = cfg_of("fastdown", fast={"die_on_start": True},
             stock={"answers": {key(p): ans(p, F_BAL, F_CAP) for p in SIZES}})
ev = run(job, cfg)
check(all(lay(job, p).get("finder") == "stock" for p in SIZES), "both pages: stock")
check(any("text finder (fast)" in (e.get("warning") or "") and "stopped while loading" in e["warning"] for e in ev),
      "…a warning says why the fast model is not used")
check(sorted(requests("fastdown", "stock") or []) == sorted(key(p) for p in SIZES), "…one stock request per page")

print("— the fast model stops in the middle of the pass")
job = project()
cfg = cfg_of("fastdies", fast={"answers": {key("001"): {"die": True}, key("002"): ans("002", F_BAL, F_CAP)}},
             stock={"answers": {key(p): ans(p, F_BAL, F_CAP) for p in SIZES}})
ev = run(job, cfg)
check(all(lay(job, p).get("finder") == "stock" for p in SIZES), "both pages (the one it died on, the one never asked): stock")
check((requests("fastdies", "fast") or []) == [key("001")], "…the fast model got no request after it stopped")

print("— both models down -> the reader's layout, with a plain note")
job = project()
before = {p: lay(job, p) for p in SIZES}
mb = {p: open(os.path.join(job, "masks", p + "_text.png"), "rb").read() for p in SIZES}
cfg = cfg_of("bothdown", fast={"die_on_start": True}, stock={"die_on_start": True})
ev = run(job, cfg)
for p in SIZES:
    after = lay(job, p)
    check(after.get("finder") == "app" and dict(after, finder=None) == dict(before[p], finder=None),
          f"page {p}: finder = app, the reader's layout otherwise unchanged")
    check(open(os.path.join(job, "masks", p + "_text.png"), "rb").read() == mb[p], f"…page {p}: its text mask untouched")
    r = rec(job, p)
    check(r.get("used") == "app" and r.get("note") == F.NOTE_START, f"…finder/{p}.json: the could-not-start note")
check(sum(1 for e in ev if e.get("page_note") == F.NOTE_START) == 2, "…the note is emitted per page (page_note)")
check(done_line(ev).get("app") == 2, "…done line: 2 app")

print("— the model files are not installed")
job = project()
cfg = cfg_of("missing")
ev = run(job, cfg)
check(all(lay(job, p).get("finder") == "app" and rec(job, p).get("note") == F.NOTE_MISSING for p in SIZES),
      "every page: app, the not-installed note")
check(not any(e.get("stage") == "loading" for e in ev), "…no model is loaded")

print("— the stock files missing, one page flagged")
job = project()
cfg = cfg_of("stockmissing", fast={"answers": {key("001"): ans("001", F_BAL, F_CAP), key("002"): ans("002", F_BAL)}})
ev = run(job, cfg)
check(lay(job, "001").get("finder") == "fast", "page 001 (not flagged): fast")
check(lay(job, "002").get("finder") == "app" and rec(job, "002").get("note") == F.NOTE_MISSING,
      "page 002 (flagged): app, the not-installed note")

print("— empty answers")
job = project()
cfg = cfg_of("empty", fast={"default": ""}, stock={"default": "[]"})
ev = run(job, cfg)
check(all(lay(job, p).get("finder") == "app" and rec(job, p).get("note") == F.NOTE_EMPTY for p in SIZES),
      "nothing found where the reader found text (fast: empty text, stock: []) -> app, the found-nothing note")
check(sorted(requests("empty", "stock") or []) == sorted(key(p) for p in SIZES), "…the empty fast pages were asked again")

print("— no answer from the stock model")
job = project(("001",))
cfg = cfg_of("noanswer", fast={"default": ""}, stock={"default": {"status": 500}})
ev = run(job, cfg)
check(lay(job, "001").get("finder") == "app" and rec(job, "001").get("note") == F.NOTE_NO_ANSWER,
      "a request failing three times -> app, the no-answer note")
check(len(requests("noanswer", "stock") or []) == 3, "…three tries")

print("— the stock model stops during its pass")
job = project()
cfg = cfg_of("stockdies", fast={"default": ""}, stock={"answers": {key("001"): {"die": True}}, "default": "[]"})
ev = run(job, cfg)
check(rec(job, "001").get("note") == F.NOTE_NO_ANSWER, "the page it stopped on: the no-answer note")
check(rec(job, "002").get("note") == F.NOTE_STOPPED, "…the page after it: the stopped-before-this-page note")

print("— the big phantom box is dropped from the fast answer")
job = project(("001",))
cfg = cfg_of("big", fast={"answers": {key("001"): ans("001", F_BAL, F_BIG, F_CAP)}}, stock={"answers": {}})
ev = run(job, cfg)
r = rec(job, "001")
check(lay(job, "001").get("finder") == "fast" and requests("big", "stock") is None, "the page is not flagged for it: fast")
check(r.get("dropped_big") == [1] and r.get("found") == 2, f"…finder/001.json: dropped_big = its index, found = 2 ({r})")
check(not any(boxes_near(b["bbox"], F_BIG[0], 2) for b in lay(job, "001")["blocks"]), "…no block over the drawing")

print("— a tall page in tiles: each tile's boxes in page pixels, a find seen by two tiles kept once")
SIZES["003"] = (500, 1000)
job = new_job("finder", {"src": "ja", "dst": "en"})
pg = Page(500, 1000, "ja")
pg.panels = [[0, 0, 500, 1000]]
pg.caption([200, 450, 260, 490], src="あいう", vertical=False)
pg.caption([200, 900, 260, 950], src="かきく", vertical=False)
pg.write(job, "003", clean=False)
t0 = ffs.answer([([200, 450, 260, 490], "あいう", "caption")], (500, 500))
t1 = ffs.answer([([200, 10, 260, 50], "あいう", "caption")], (500, 500))
t2 = ffs.answer([([200, 400, 260, 450], "かきく", "caption")], (500, 500))
cfg = cfg_of("tall", fast={"answers": {"500x500": [t0, t1, t2]}}, stock={"answers": {}})
ev = run(job, cfg)
L = lay(job, "003")
found = sorted([b["bbox"] for b in L["blocks"] if b.get("found")], key=lambda b: b[1])
check((requests("tall", "fast") or []) == ["500x500"] * 3, "three 500 x 500 tiles sent")
check(len(found) == 2 and boxes_near(found[0], [200, 450, 260, 490]) and boxes_near(found[1], [200, 900, 260, 950]),
      f"…2 blocks at the page positions ({found})")
check(rec(job, "003").get("found") == 2, "…found = 2 after the dedupe")

print("— pixel coordinates (an answer with numbers over 1000) and a fenced answer")
SIZES["004"] = (1200, 1100)
job = new_job("finder", {"src": "ja", "dst": "en"})
pg = Page(1200, 1100, "ja")
pg.panels = [[0, 0, 1200, 1100]]
pg.caption([900, 800, 1150, 860], src="あいうえ", vertical=False)
pg.write(job, "004", clean=False)
pix = json.dumps([{"bbox_2d": [900, 800, 1150, 860], "text": "あいうえ", "kind": "sign"}], ensure_ascii=False)
cfg = cfg_of("pix", fast={"answers": {"1200x1100": "```json\n" + pix + "\n```"}}, stock={"answers": {}})
ev = run(job, cfg)
fb = [b["bbox"] for b in lay(job, "004")["blocks"] if b.get("found")]
check(len(fb) == 1 and boxes_near(fb[0], [900, 800, 1150, 860]), f"…read as pixels of the picture sent ({fb})")

print("— the port is taken by another program")
job = project(("001",))
port = free_port()
other = subprocess.Popen([WRAP, "--model", ffs.scenario(os.path.join(TMP, "other.json")), "--port", str(port)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.05)
    cfg = cfg_of("taken", fast={"answers": {}}, stock={"answers": {}}, port=port)
    ev = run(job, cfg)
    check(any("is taken by another program" in (e.get("warning") or "") for e in ev), "a warning names the taken port")
    check(lay(job, "001").get("finder") == "app" and rec(job, "001").get("note") == F.NOTE_START, "…app, the could-not-start note")
    check(requests("taken", "fast") is None and requests("taken", "stock") is None, "…no request reached our servers")
finally:
    other.terminate()
    other.wait(10)

print("— the servers are stopped after the stage")
job = project(("001",))
cfg = cfg_of("stopped", fast={"answers": {key("001"): ans("001", F_BAL, F_CAP)}}, stock={"answers": {}})
ev = run(job, cfg)
port = cfg["port"]
try:
    socket.create_connection(("127.0.0.1", port), 0.5).close()
    alive = True
except OSError:
    alive = False
check(not alive, "nothing listens on the finder's port after a run")

print("— words in a balloon the drawing shines through, the whole panel taken for it: it gets its own shape")
import cv2  # noqa: E402
from transapp.worker import fonts  # noqa: E402
SIZES["005"] = (600, 800)
art = np.zeros((800, 600, 3), np.uint8) + np.array((198, 202, 208), np.uint8)
for x in range(-800, 600, 60):
    cv2.line(art, (x, 0), (x + 800, 800), (150, 156, 166), 2, cv2.LINE_AA)
veil = np.zeros((800, 600), np.uint8)
cv2.ellipse(veil, (300, 300), (230, 160), 0, 0, 360, 255, -1, cv2.LINE_AA)
veil = veil[..., None] / 255.0 * 0.72
through_job = new_job("finder", {"src": "ja", "dst": "en"})
pg = Page(600, 800, "ja")
pg.im = Image.fromarray((art * (1 - veil) + np.array((246, 255, 246)) * veil + 0.5).astype(np.uint8))
pg.dr, pg.panels = __import__("PIL.ImageDraw").ImageDraw.Draw(pg.im), [[0, 0, 600, 800]]
for i, row in enumerate(("もうかえらなけれ", "ばならないとおもう")):
    pg.dr.text((300, 280 + 40 * i), row, font=fonts.font("ja_gothic", 30, "ja"), fill=(17, 17, 17), anchor="mm")
pg.caption([160, 260, 440, 340], src="もうかえらなければならないとおもう", vertical=False)
pg.blab[2:798, 2:598] = 1
pg.bubbles.append({"bbox": [2, 2, 598, 798], "score": 0.5, "paper": True})
pg.blocks[0]["bubble"] = pg.units[0]["bubble"] = 0
pg.write(through_job, "005", clean=False)
run(through_job, cfg_of("through", fast={"die_on_start": True}, stock={"die_on_start": True}))
L, m = lay(through_job, "005"), np.asarray(Image.open(os.path.join(through_job, "masks", "005_bubbles.png")))
check(rec(through_job, "005").get("through") == 1 and L["units"][0]["bubble"] == L["blocks"][0]["bubble"] == 1 and L["bubbles"][1].get("through") is True,
      f"the piece's balloon is the see-through one, finder/005.json counts it ({L['units']})")
check(boxes_near(L["units"][0]["bbox"], [70, 140, 530, 460], 8) and m[300, 300] == 2 and m[700, 300] == 1, "… its shape on the map on disk, the panel round it stays")

print("— words in a balloon without an outline, straight on the picture: it becomes their balloon")
bare_job = new_job("finder", {"src": "ja", "dst": "en"})
pg = Page(600, 800, "ja")
ball = art.copy()
cv2.ellipse(ball, (450, 300), (200, 120), 0, 0, 360, (255, 255, 255), -1, cv2.LINE_AA)   # (cut by the page's end)
pg.im = Image.fromarray(ball)
pg.dr, pg.panels = __import__("PIL.ImageDraw").ImageDraw.Draw(pg.im), [[0, 0, 600, 800]]
for i, row in enumerate(("もうかえらなけれ", "ばならないとおもう")):
    pg.dr.text((440, 280 + 40 * i), row, font=fonts.font("ja_gothic", 30, "ja"), fill=(17, 17, 17), anchor="mm")
pg.caption([300, 260, 550, 340], src="もうかえらなければならないとおもう", vertical=False)   # (short of the second row's last letter)
pg.write(bare_job, "005", clean=False)
run(bare_job, cfg_of("bare", fast={"die_on_start": True}, stock={"die_on_start": True}))
L, m, tm = (lay(bare_job, "005"), *(np.asarray(Image.open(os.path.join(bare_job, "masks", "005_" + k + ".png"))) for k in ("bubbles", "text")))
check(rec(bare_job, "005").get("bare") == 1 and L["units"][0]["bubble"] == L["blocks"][0]["bubble"] == 0 and L["bubbles"][0].get("bare") is True,
      f"the piece's balloon is the one without an outline, finder/005.json counts it ({L['units']}, {rec(bare_job, '005')})")
check(boxes_near(L["units"][0]["bbox"], [250, 180, 600, 420], 5) and m[300, 440] == 1 and m[150, 300] == 0, "… its shape on the map on disk")
check((tm[300:340, 552:570] > 0).any() and L["blocks"][0]["bbox"][2] > 560, f"… its last letter in the text mask on disk ({L['blocks'][0]['bbox']})")

print("— … the first reader read its one text in two pieces, each got its part of the balloon: with the finder's words it is one balloon again")
from transapp.worker import bare_shape  # noqa: E402
ROWS = ("もうかえらなけれ", "ばならないとおも", "うけれどあめがや", "むまでまってくれ")
pg = Page(600, 800, "ja")
pg.im = Image.fromarray(ball)
pg.dr, pg.panels = __import__("PIL.ImageDraw").ImageDraw.Draw(pg.im), [[0, 0, 600, 800]]
for i, row in enumerate(ROWS):
    pg.dr.text((440, 243 + 38 * i), row, font=fonts.font("ja_gothic", 26, "ja"), fill=(17, 17, 17), anchor="mm")
pg.caption([332, 226, 548, 298], src="".join(ROWS[:2]), vertical=False)
pg.caption([332, 302, 548, 374], src="".join(ROWS[2:]), vertical=False)
one = {"page": "005", "w": 600, "h": 800, "src": "ja", "panels": pg.panels, "bubbles": [], "blocks": pg.blocks, "units": pg.units}
one, pg.blab, pg.tlab, first = bare_shape.take(one, np.array(pg.im), pg.blab, pg.tlab.astype(np.int32))
pg.bubbles, pg.blocks, pg.units = one["bubbles"], one["blocks"], one["units"]
for name, finds in (("one find", [([332, 226, 548, 374], "\n".join(ROWS), "bubble")]),
                    ("a find for each row", [([332, 226 + 38 * i, 548, 260 + 38 * i], row, "bubble") for i, row in enumerate(ROWS)])):
    job = new_job("finder", {"src": "ja", "dst": "en"})
    pg.write(job, "005", clean=False)
    run(job, cfg_of("halves", fast={"answers": {key("005"): ans("005", *finds)}}, stock={"answers": {}}))
    L, m = lay(job, "005"), np.asarray(Image.open(os.path.join(job, "masks", "005_bubbles.png")))
    check(first == 2 and len(L["bubbles"]) == len(L["units"]) == 1 and L["units"][0]["bubble"] == 0 and L["bubbles"][0].get("bare") is True,
          f"{name}: one line, one balloon ({first} before; {L['units']}, {L['bubbles']})")
    check(boxes_near(L["bubbles"][0]["bbox"], [250, 180, 600, 420], 5) and set(np.unique(m)) == {0, 1} and m[250, 440] == m[380, 440] == 1, "… the whole of it, on the map on disk too")
    check(rec(job, "005").get("bare") == 1 and "cut" not in rec(job, "005"), f"… counted once, nothing was cut ({rec(job, '005')})")

print("— speech in a drawn box no balloon was found for: the box becomes its balloon after the merge")
BOX, IN, SAID = [100, 480, 360, 640], [120, 500, 340, 620], "もうかえらなければならないとおもう"


def boxed_project():
    job = new_job("finder", {"src": "ja", "dst": "en"})
    pg = Page(600, 800, "ja")
    for x in range(-800, 600, 9):
        pg.dr.line((x, 0, x + 800, 800), fill=(60, 80, 50), width=3)
    pg.panels = [[0, 0, 600, 800]]
    pg.balloon(*BAL)
    pg.caption([420, 60, 470, 300])
    pg.dr.rectangle(BOX, fill=(240, 235, 225), outline="black", width=4)
    for x in (122, 188, 254, 320):
        for y in range(500, 610, 15):
            pg.dr.rectangle((x, y, x + 14, y + 10), outline="black", width=3)
    pg.caption(IN, src=SAID, vertical=False)
    pg.write(job, "005", clean=False)
    return job


def bmask(job):
    return np.asarray(Image.open(os.path.join(job, "masks", "005_bubbles.png")))


def boxed_ok(job, what):
    L, m = lay(job, "005"), bmask(job)
    u = next((u for u in L["units"] if u["src"] == SAID), {})
    bi = u.get("bubble")
    check(bi == 1 and len(L["bubbles"]) == 2 and L["bubbles"][1].get("paper") is True
          and all(abs(a - b) <= 8 for a, b in zip(L["bubbles"][1]["bbox"], BOX)), f"{what}: the piece is in a paper balloon ({u})")
    check(all(b["bubble"] == 1 for b in L["blocks"] if b["id"] in u.get("blocks", [])), "…its block too")
    check(m[560, 170] == 2 and m[200, 150] == 1 and m[700, 500] == 0, "…and the balloon map on disk holds the box")
    check(sum(x["bubble"] is None for x in L["units"]) == 1, "…the text on the art stays a piece off a balloon")


F_IN, F_ART = (IN, SAID, "caption"), ([420, 60, 470, 300], "あいうえおかきく", "caption")
job = boxed_project()
cfg = cfg_of("boxed", fast={"answers": {key("005"): ans("005", F_BAL, F_IN, F_ART)}}, stock={"answers": {}})
run(job, cfg)
check(lay(job, "005").get("finder") == "fast" and rec(job, "005").get("boxed") == 1, "finder/005.json counts it")
boxed_ok(job, "a page the finder answered")
whole, wmap = lay(job, "005"), bmask(job)
job = boxed_project()
run(job, cfg_of("boxeddown", fast={"die_on_start": True}, stock={"die_on_start": True}))
check(lay(job, "005").get("finder") == "app", "both models down: the reader's layout")
boxed_ok(job, "…also there")
job = boxed_project()
Image.fromarray(wmap).save(os.path.join(job, "masks", "005_bubbles.png"))   # stopped after the map, before the layout
run(job, cfg)
check(lay(job, "005") == whole and np.array_equal(bmask(job), wmap), "a page stopped between its map and its layout comes out the same")
job = boxed_project()
from transapp.worker import paper_box  # noqa: E402
_take, paper_box.take = paper_box.take, lambda *a: 1 // 0
try:
    evs = run(job, cfg)
except ZeroDivisionError as e:
    evs = [{"ended": str(e)}]
finally:
    paper_box.take = _take
L = lay(job, "005")
check(any(e.get("done") == "finder" for e in evs) and L.get("finder") == "fast" and len(L["bubbles"]) == 1 and any(u["src"] == SAID and u["bubble"] is None for u in L["units"]),
      f"the search for drawn boxes fails: the stage goes on and the page is as it was found ({evs[-1:]})")
check(rec(job, "005").get("boxed_error") == "ZeroDivisionError" and "boxed" not in rec(job, "005") and {"boxed_error": "ZeroDivisionError", "name": "005"} in evs, "…its page log and an event name the error")

print("— two joined balloons found as one, a text of columns in each: two balloons, a line in each")


def joined_project():
    job = new_job("finder", {"src": "ja", "dst": "en"})
    pg = Page(600, 800, "ja")
    pg.panels = [[0, 0, 600, 800]]
    pg.write(job, "005", clean=False)
    yy, xx = np.mgrid[0:800, 0:600]
    m = (((xx - 190) / 130) ** 2 + ((yy - 210) / 110) ** 2 <= 1) | (((xx - 370) / 85) ** 2 + ((yy - 380) / 85) ** 2 <= 1)
    m |= (abs((xx - 190) * 170 - (yy - 210) * 180) < 28 * 247) & (xx > 190) & (xx < 370) & (yy > 210) & (yy < 380)
    src = [f for f in os.listdir(os.path.join(job, "src")) if f.startswith("005")][0]
    im = np.full((800, 600, 3), 110, np.uint8)
    im[m] = 250
    for x0, y0, x1, y1 in (JA, JB):
        for x in range(x0, x1, 24):
            for y in range(y0, y1, 24):
                im[y + 3:y + 21, x + 3:x + 21] = 20
    Image.fromarray(im).save(os.path.join(job, "src", src))
    Image.fromarray(m.astype(np.uint8)).save(os.path.join(job, "masks", "005_bubbles.png"))
    L = lay(job, "005")
    L["bubbles"] = [{"bbox": [60, 100, 455, 465], "score": 0.9}]
    with open(os.path.join(job, "layout", "005.json"), "w", encoding="utf-8") as f:
        json.dump(L, f)
    return job


JA, JB = [118, 138, 262, 282], [334, 344, 406, 416]
S1, S2 = "しんぱいしないでマッチはもっているからてをつないで", "えっどこいつの"
job = joined_project()
cfg = cfg_of("joined", fast={"answers": {key("005"): ans("005", (JA, S1, "bubble"), (JB, S2, "bubble"))}}, stock={"answers": {}})
run(job, cfg)
L, m = lay(job, "005"), bmask(job)
check([(u["src"], u["bubble"]) for u in L["units"]] == [(S1, 0), (S2, 1)] and len(L["bubbles"]) == 2, f"two lines, each in its own balloon ({[(u['src'], u['bubble']) for u in L['units']]})")
check(m[210, 190] == 1 and m[380, 370] == 2 and rec(job, "005").get("cut") == 1, "…the map on disk holds both, finder/005.json counts the cut")
job = joined_project()
Image.fromarray(m).save(os.path.join(job, "masks", "005_bubbles.png"))   # stopped after the map, before the layout
run(job, cfg)
check(lay(job, "005") == L and np.array_equal(bmask(job), m), "stopped between its map and its layout: it comes out the same")

for how, fast, stock in (("no answer", {"answers": {}}, {"answers": {}}), ("both models down", {"die_on_start": True}, {"die_on_start": True}),
                         ("a text in one half only", {"answers": {key("005"): ans("005", (JA, S1, "bubble"))}}, {"answers": {}})):
    job = joined_project()
    Image.fromarray(m).save(os.path.join(job, "masks", "005_bubbles.png"))
    run(job, cfg_of("mended" + how[:4].strip(), fast=fast, stock=stock))
    check(len(lay(job, "005")["bubbles"]) == 1 and np.array_equal(bmask(job), np.minimum(m, 1)), f"stopped there, and the next run cuts nothing ({how}): the balloon is whole on the disk again")

job = joined_project()   # one balloon the reader laid two paper halves in, one find over both (qwen_merge.whole_again): nothing else changes on the page
yy, xx = np.mgrid[0:800, 0:600]
halves = np.where(((xx - 190) / 130) ** 2 + ((yy - 210) / 110) ** 2 <= 1, np.where(xx < 190, 2, 3), 0).astype(np.uint8)
Image.fromarray(halves).save(os.path.join(job, "masks", "005_bubbles.png"))
L = lay(job, "005")
L["bubbles"] = [{"bbox": [60, 100, 321, 321], "score": 0.9}, {"bbox": [60, 100, 190, 321], "score": 0.5, "paper": True}, {"bbox": [190, 100, 321, 321], "score": 0.5, "paper": True}]
with open(os.path.join(job, "layout", "005.json"), "w", encoding="utf-8") as f:
    json.dump(L, f)
run(job, cfg_of("halves", fast={"answers": {key("005"): ans("005", (JA, S1, "bubble"))}}, stock={"answers": {}}))
check(np.array_equal(bmask(job), (halves > 0).astype(np.uint8)) and [u["bubble"] for u in lay(job, "005")["units"]] == [0],
      f"two paper halves under one find: the balloon has its place again, on the disk too ({np.unique(bmask(job))}, {[u['bubble'] for u in lay(job, '005')['units']]})")

print("— one find over a balloon and the sound drawn beside it: the balloon keeps its words, the sound its place")
SAY, SAY_READ, DOM = "あしたはきっとはれるからいっしょにいこうね", "あしたはきっとはれるからいつしょにいこうね", "ポムン"
for form, text in (("only the balloon's words", SAY), ("both on one line", SAY + DOM), ("only the sound", DOM)):
    job = joined_project()
    egg = (((xx - 190) / 130) ** 2 + ((yy - 210) / 110) ** 2 <= 1).astype(np.uint8)
    Image.fromarray(egg).save(os.path.join(job, "masks", "005_bubbles.png"))
    im = np.asarray(Image.open(os.path.join(job, "src", "005.png")).convert("RGB")).copy()
    im[(egg == 0) & (im[..., 0] > 200)] = 110   # (the sound stands on the drawing)
    Image.fromarray(im).save(os.path.join(job, "src", "005.png"))
    L = lay(job, "005")
    L["bubbles"] = [{"bbox": [60, 100, 321, 321], "score": 0.9}]
    L["blocks"] = [{"id": 1, "kind": "text", "bbox": JA, "score": 0.9, "bubble": 0, "vertical": True, "src": SAY_READ},
                   {"id": 2, "kind": "sfx", "bbox": JB, "score": 0.9, "bubble": None, "vertical": True, "src": DOM}]
    with open(os.path.join(job, "layout", "005.json"), "w", encoding="utf-8") as f:
        json.dump(L, f)
    run(job, cfg_of("beside" + str(len(text)), fast={"answers": {key("005"): ans("005", ([JA[0], JA[1], JB[2], JB[3]], text, "bubble"))}}, stock={"answers": {}}))
    got = [(u["src"], u["bubble"], u["kind"]) for u in lay(job, "005")["units"]]
    check(sorted(got, key=str) == sorted([(SAY if SAY in text else SAY_READ, 0, "text"), (DOM, None, "sfx")], key=str), f"{form}: two lines ({got})")

print("— the command line: python -m transapp.worker finder <project> [page]")
job = project()
cfg = cfg_of("cli", fast={"answers": {key(p): ans(p, F_BAL, F_CAP) for p in SIZES}}, stock={"answers": {}})
env = dict(os.environ, TRANSAPP_FINDER=json.dumps(cfg))
cp = subprocess.run([sys.executable, "-m", "transapp.worker", "finder", job, "002"], cwd=REPO, env=env,
                    capture_output=True, text=True, timeout=300)
lines = [json.loads(ln) for ln in cp.stdout.splitlines() if ln.strip().startswith("{")]
check(cp.returncode == 0, f"exit 0 ({cp.returncode}; {cp.stderr[-300:]})")
check(any(e.get("done") == "finder" and e.get("pages") == 1 for e in lines) and any("seconds" in e for e in lines),
      "…JSON lines: done (1 page) and seconds")
check(lay(job, "002").get("finder") == "fast" and "finder" not in lay(job, "001"), "…only the page named was looked at")

check.done()
