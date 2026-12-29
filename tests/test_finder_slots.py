# SPDX-License-Identifier: AGPL-3.0-only
"""[finder] parallel: the text finder's request slots (transapp/worker/finder.py: slots_of, ctx_of, Server.command,
find_page with a pool, _pass_slots). The server's command line with slots, the finds of a long page in the tiles' order
whatever order the answers come in, never more requests at once than slots, one long page uses the slots, fewer pages
than slots, a server that stops, a page whose picture cannot be read, and a whole stage with 4 slots against the same
stage with 1. Made-up pages, tests/fake_finder_server.py as the server; no model, no graphics card.
Run: python tests/test_finder_slots.py"""
import concurrent.futures
import contextlib
import io
import json
import os
import random
import socket
import stat
import sys
import threading
import time
import types

os.environ["CUDA_VISIBLE_DEVICES"] = ""   # never the graphics card in a test
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker, Page, new_job  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from PIL import Image  # noqa: E402

from tests import fake_finder_server as ffs  # noqa: E402
from tests.fake_llm import scratch_dir  # noqa: E402
from transapp import config  # noqa: E402
from transapp.worker import finder as F  # noqa: E402

check = Checker()
F.RAM_STOP_GB = 0
F.time = types.SimpleNamespace(time=time.time, sleep=lambda s: time.sleep(min(s, 0.05)))   # the retries' waits, short
TMP = scratch_dir("worker", "finder_slots_")

# ---------------------------------------------------------------- the setting and the command line
print("— the setting, the command line")
check(config.DEFAULTS["finder"]["parallel"] == 1, "[finder] parallel is 1 by default")
for v, want in ((None, 1), (0, 1), (1, 1), ("3", 3), (4, 4), (99, 16), (-2, 1), ("x", 1), (2.0, 2)):
    check(F.slots_of({"parallel": v}) == want, f"slots_of({v!r}) = {want}")
check(F.slots_of({}) == 1, "slots_of: no setting = 1")
check(F.ctx_of(["-c", "8192", "-np", "1", "-c", "4096"]) == 4096, "ctx_of: the last -c counts")
check(F.ctx_of(["--ctx-size", "2048"]) == 2048 and F.ctx_of(["-ngl", "99"]) == 8192 and F.ctx_of(["-c", "x"]) == 8192
      and F.ctx_of(["-c"]) == 8192, "ctx_of: --ctx-size, none, not a number, no value")
base = {"port": 8198, "fast_server_bin": "/x/llama-server", "fast_model": "/x/m.gguf", "fast_mmproj": "/x/mm.gguf",
        "fast_args": ["-c", "4096", "--n-cpu-moe", "0"], "stock_server_bin": "/x/llama-server", "stock_model": "/x/s.gguf",
        "stock_mmproj": "/x/mm.gguf", "stock_args": []}
one = F.Server(dict(base), "fast").command()
check(one == F.Server(dict(base, parallel=1), "fast").command() and one.count("-np") == 1 and one[one.index("-np") + 1] == "1",
      "1 slot: the command line as always (no setting = 1)")
four = F.Server(dict(base, parallel=4), "fast").command()
last = lambda argv, flag: [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == flag][-1]   # noqa: E731
check(last(four, "-np") == "4" and last(four, "-c") == "16384", f"4 slots, fast: -np 4 and 4 x its 4096 context ({four[-8:]})")
check(four[:len(one) - 4] == one[:-4] and four[-4:] == ["--host", "127.0.0.1", "--port", "8198"],
      "…added after its own arguments, before the fixed --host / --port")
st = F.Server(dict(base, parallel=2), "stock").command()
check(last(st, "-np") == "2" and last(st, "-c") == "16384", "2 slots, stock: 2 x the base 8192 context")
bad = F.Server(dict(base, parallel=4, fast_args=["--host", "0.0.0.0", "-c", "4096"]), "fast").command()
check(bad.count("--host") == 1 and bad[bad.index("--host") + 1] == "127.0.0.1", "…a --host in the arguments is still dropped")
# finder.more_args: after each model's own arguments, for both models
check(F.Server(dict(base, more_args=[]), "fast").command() == one, "more_args empty: the command line as always")
more = dict(base, fast_args=["-c", "4096", "--n-cpu-moe", "4"], stock_args=["--n-cpu-moe", "30"], more_args=["--n-cpu-moe", "0"])
mf, ms = F.Server(dict(more), "fast").command(), F.Server(dict(more), "stock").command()
moe_of = lambda argv: [argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("--n-cpu-moe", "-ncmoe")]   # noqa: E731
# llama-server ADDS UP --n-cpu-moe (each one pushes N more CPU rules; a later 0 removes none): measured on the L40S
# 2026-12-10, "4" then "0" ran the finder as with 4. So the model's own placement flag must be gone, not outvoted.
check(moe_of(mf) == ["0"] and moe_of(ms) == ["0"],
      f"more_args' --n-cpu-moe REPLACES the model's own (it adds up in llama-server): once, 0, both models "
      f"({moe_of(mf)} / {moe_of(ms)})")
check("4096" in mf and mf[mf.index("4096") - 1] == "-c", "…the model's other arguments stay (-c 4096)")
for own_moe in (["--n-cpu-moe=4"], ["-ncmoe", "4"], ["--cpu-moe"], ["-cmoe", "--n-cpu-moe", "30", "-c", "4096"]):
    mo = F.Server(dict(more, fast_args=own_moe), "fast").command()
    check(moe_of(mo) == ["0"] and not any(a in ("--cpu-moe", "-cmoe") or a.startswith("--n-cpu-moe=") for a in mo),
          f"…every spelling of the model's own placement goes ({own_moe})")
keep = F.Server(dict(more, more_args=["-ub", "512"]), "fast").command()
check(moe_of(keep) == ["4"], "…more_args without a placement flag leaves the model's own (--n-cpu-moe 4 stays)")
eq = F.Server(dict(more, more_args=["--n-cpu-moe=0"]), "fast").command()
check(moe_of(eq) == [] and eq.count("--n-cpu-moe=0") == 1 and "4" not in eq[eq.index("--model"):],
      "…the --n-cpu-moe=0 spelling in more_args replaces it too")
check(mf[-4:] == ["--host", "127.0.0.1", "--port", "8198"] and mf[-6:-4] == ["--n-cpu-moe", "0"],
      "…before the fixed --host / --port")
m4 = F.Server(dict(more, parallel=4, more_args=["--n-cpu-moe", "0", "-c", "2048"]), "fast").command()
check(last(m4, "-c") == "8192" and last(m4, "-np") == "4", "…a -c there is the context one request has: 4 slots = 4 x 2048")
mb = F.Server(dict(more, more_args=["--port", "1", "--host=0.0.0.0", "--n-cpu-moe", "0"]), "fast").command()
check(mb.count("--port") == 1 and not any(a.startswith("--host=") for a in mb) and mb[-1] == "8198",
      "…a --host / --port there is dropped as in the model's own arguments")

# ---------------------------------------------------------------- find_page with a pool: the tiles' order
print("— one long page: its tiles through the pool")
TALL = (500, 3000)
tile_boxes = F.page_tiles(*TALL)
tall = Image.new("RGB", TALL, "white")
for k, (x0, y0, x1, y1) in enumerate(tile_boxes):
    tall.paste((10 * (k + 1), 0, 0), (0, y0, 20, y0 + 4))          # a mark at each tile's top-left corner: its number
state = {"now": 0, "peak": 0, "calls": 0, "fail": None, "order": []}
lock = threading.Lock()


def fake_ask(url, png, timeout):
    """The answer of a tile: one find whose text is the tile's number, after a random wait (answers come back in any order)."""
    k = Image.open(io.BytesIO(png)).convert("RGB").getpixel((0, 0))[0] // 10 - 1
    with lock:
        state["now"] += 1
        state["calls"] += 1
        state["peak"] = max(state["peak"], state["now"])
        state["order"].append(k)
    try:
        time.sleep(random.Random(k * 7 + state["calls"]).uniform(0.0, 0.06))
        if state["fail"] == k:
            return None
        y = 100 + 37 * k                                             # rel-1000 coordinates, different in every tile
        return json.dumps([{"bbox_2d": [100, y, 300, y + 60], "text": f"t{k}", "kind": "sign"},
                           {"bbox_2d": [600, 900 - y, 800, 960 - y], "text": f"u{k}", "kind": "sfx"}])
    finally:
        with lock:
            state["now"] -= 1


def reset(fail=None):
    state.update(now=0, peak=0, calls=0, fail=fail, order=[])


_ask = F.ask
F.ask = fake_ask
try:
    check(len(tile_boxes) >= 6, f"the made-up long page has {len(tile_boxes)} tiles")
    reset()
    serial, _ = F.find_page("http://x", tall, 30)
    check(state["peak"] == 1 and state["calls"] == len(tile_boxes) and state["order"] == sorted(state["order"]),
          "no pool: the tiles one after the other, in order")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        same = True
        for _ in range(5):
            reset()
            got, _ = F.find_page("http://x", tall, 30, pool)
            same = same and got == serial
            peak = state["peak"]
        check(same, "a pool of 4: the finds are the same list, in the same order, in 5 runs")
        check(2 <= peak <= 4, f"…asked side by side, never more than 4 at once (peak {peak})")
        reset(fail=1)
        got, _ = F.find_page("http://x", tall, 30, pool)
        check(got is None, "a tile without an answer: the page has no answer")
    # (a pool of its own, counted when it is closed: tiles of the page before may still be on their way, and would count here)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        reset(fail=0)
        got, _ = F.find_page("http://x", tall, 30, pool)
    check(got is None and state["calls"] < len(tile_boxes) + 1, "…also when it is the first tile")
    reset(fail=1)
    got, _ = F.find_page("http://x", tall, 30)
    check(got is None and state["calls"] == 2, "no pool: the page ends at the tile without an answer (as always)")

    # ------------------------------------------------------------ _pass_slots
    print("— the pass with slots")
    job = new_job("finder_slots", {"src": "ja", "dst": "en"})
    names = [f"{i:03d}" for i in range(1, 8)]
    for p in names:
        tall.save(os.path.join(job, "src", p + ".png"))

    class Srv:
        url = "http://x"

        def __init__(self, die_after=None):
            self.checks, self.die_after = 0, die_after

        def alive(self):
            return True

        def healthy(self):
            self.checks += 1
            return self.die_after is None or self.checks <= self.die_after

    def run_pass(slots, pages, srv=None):
        res, sec = {}, {}
        buf = io.StringIO()
        reset()
        with contextlib.redirect_stdout(buf):
            asked = F._pass(srv or Srv(), job, pages, "finding text", 30, res, sec, slots)
        return asked, res, sec, [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]

    a1, r1, s1, e1 = run_pass(1, names)
    check(state["peak"] == 1 and a1 == set(names) and set(r1) == set(names), "1 slot: one request at a time, every page asked")
    a4, r4, s4, e4 = run_pass(4, names)
    check(a4 == set(names) and r4 == r1, "4 slots: every page asked, the same finds per page as with 1 slot")
    check(2 <= state["peak"] <= 4, f"…never more than 4 requests at once (peak {state['peak']})")
    check(set(s4) == set(names) and all(v > 0 for v in s4.values()), "…seconds recorded for every page")
    check([e["page"] for e in e4] == list(range(1, 8)) and all(e["of"] == 7 and e["stage"] == "finding text" for e in e4)
          and sorted(e["name"] for e in e4) == names, f"…pages announced 1 … 7 of 7 as they start ({[e['page'] for e in e4]})")
    a, r, _, e = run_pass(8, names[:1])
    check(a == {"001"} and r["001"] == r1["001"] and 2 <= state["peak"] <= 8,
          f"one long page, 8 slots: its tiles side by side (peak {state['peak']}), the same finds")
    a, r, _, e = run_pass(8, names[:2])
    check(a == set(names[:2]) and all(r[p] == r1[p] for p in names[:2]) and len(e) == 2, "2 pages, 8 slots: both, the same finds")
    a, r, _, e = run_pass(4, [])
    check(a == set() and r == {} and e == [], "no page: nothing asked")
    srv = Srv(die_after=3)
    a, r, _, e = run_pass(2, names, srv)
    check(a == set(names[:3]) or (len(a) == 3 and a < set(names)), f"the server stops: only the pages started before are asked ({sorted(a)})")
    check(set(r) == a and len(e) <= 5, f"…they keep their answers; no further page is started ({len(e)} announced)")
    state_fail = dict(state)
    reset(fail=2)
    res, sec = {}, {}
    with contextlib.redirect_stdout(io.StringIO()):
        state["fail"] = 2
        asked = F._pass(Srv(), job, names[:3], "finding text", 30, res, sec, 4)
    check(asked == set(names[:3]) and res == {}, "pages with a tile left unanswered: asked, but out of the results")
    os.remove(os.path.join(job, "src", "002.png"))
    with open(os.path.join(job, "src", "002.png"), "wb") as f:
        f.write(b"not a picture")
    for slots in (1, 4):
        reset()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                F._pass(Srv(), job, names[:4], "finding text", 30, {}, {}, slots)
            check(False, f"{slots} slot(s): a picture that cannot be read raises")
        except Exception:
            check(True, f"{slots} slot(s): a picture that cannot be read raises")
finally:
    F.ask = _ask

# ---------------------------------------------------------------- the whole stage, 4 slots against 1
print("— the stage with the stand-in server")
WRAP = os.path.join(TMP, "fake-llama-server")
with open(WRAP, "w") as f:
    f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(REPO, "tests", "fake_finder_server.py")}" "$@"\n')
os.chmod(WRAP, os.stat(WRAP).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
MMPROJ = os.path.join(TMP, "mmproj.gguf")
open(MMPROJ, "wb").close()
BAL = (150, 200, 100, 150)
CAP = [400, 50, 450, 300]
F_BAL = ([128, 115, 172, 285], "あいう", "bubble")
F_CAP = ([402, 52, 448, 298], "かきく", "caption")
SIZES = {f"{i:03d}": (600 + 8 * i, 800) for i in range(1, 7)}       # six pages, each of its own size


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def project():
    job = new_job("finder_slots_stage", {"src": "ja", "dst": "en"})
    for p, (W, H) in SIZES.items():
        pg = Page(W, H, "ja")
        pg.panels = [[0, 0, W, H]]
        pg.balloon(*BAL)
        pg.caption(CAP)
        pg.write(job, p, clean=False)
    return job


def stage(name, parallel):
    """The stage on a fresh project. Page 003's fast answer misses the caption (flagged: asked again from the stock model),
    every answer takes 0.15 s. -> (the project, the emitted lines, the requests' log lines per role, the fast command line)."""
    job = project()
    fast = {p: {"content": ffs.answer((F_BAL,) if p == "003" else (F_BAL, F_CAP, ([300, 600, 500, 650], "さ" + p, "sign")), sz),
                "sleep": 0.15} for p, sz in SIZES.items()}
    stock = {p: ffs.answer((F_BAL, F_CAP), sz) for p, sz in SIZES.items()}
    c = {"port": free_port(), "page_seconds": 30, "big_share": 0.15}
    if parallel is not None:
        c["parallel"] = parallel
    logs = {}
    for role, answers in (("fast", fast), ("stock", stock)):
        logs[role] = os.path.join(TMP, f"{name}_{role}.log")
        sc = {"answers": {"%dx%d" % SIZES[p]: a for p, a in answers.items()}, "log": logs[role],
              "argv": os.path.join(TMP, f"{name}_{role}.argv")}
        c.update({role + "_server_bin": WRAP, role + "_model": ffs.scenario(os.path.join(TMP, f"{name}_{role}.json"), **sc),
                  role + "_mmproj": MMPROJ, role + "_args": ["-c", "4096"] if role == "fast" else []})
    os.environ["TRANSAPP_FINDER"] = json.dumps(c)
    buf = io.StringIO()
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        F.finder(job, [])
    took = time.time() - t0
    reqs = {}
    for role, lp in logs.items():
        reqs[role] = [json.loads(ln) for ln in open(lp, encoding="utf-8")] if os.path.isfile(lp) else []
    with open(os.path.join(TMP, f"{name}_fast.argv"), encoding="utf-8") as f:
        argv = json.load(f)
    return job, [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()], reqs, argv, took


def files(job):
    out = {}
    for p in SIZES:
        with open(os.path.join(job, "layout", p + ".json"), encoding="utf-8") as f:
            out[p] = json.load(f)
        with open(os.path.join(job, "finder", p + ".json"), encoding="utf-8") as f:
            r = json.load(f)
        r.pop("seconds", None)
        out[p + " record"] = r
        with open(os.path.join(job, "masks", p + "_text.png"), "rb") as f:
            out[p + " mask"] = f.read()
    return out


job1, ev1, rq1, argv1, took1 = stage("s1", None)
job4, ev4, rq4, argv4, took4 = stage("s4", 4)
check(last(argv1, "-np") == "1" and last(argv1, "-c") == "4096", "no setting: the server started with 1 slot, its own context")
check(last(argv4, "-np") == "4" and last(argv4, "-c") == "16384", "parallel 4: the server started with -np 4 and 4 x the context")
check(max(r["busy"] for r in rq1["fast"]) == 1, "1 slot: the server answered one request at a time")
peak4 = max(r["busy"] for r in rq4["fast"])
check(2 <= peak4 <= 4, f"4 slots: requests side by side, never more than 4 (peak {peak4})")
check(len(rq1["fast"]) == 6 and len(rq4["fast"]) == 6 and len(rq1["stock"]) == 1 and len(rq4["stock"]) == 1,
      "both: one fast request per page, one stock request for the flagged page")
f1, f4 = files(job1), files(job4)
check(f1 == f4, "layouts, text masks and records are the same with 4 slots as with 1")
check(f4["003"]["finder"] == "stock" and all(f4[p]["finder"] == "fast" for p in SIZES if p != "003"),
      "…5 pages from the fast model, the flagged one from the stock model")
d1 = next(e for e in ev1 if e.get("done") == "finder")
d4 = next(e for e in ev4 if e.get("done") == "finder")
check(d1 == d4 and d4.get("fast") == 5 and d4.get("stock") == 1, f"the same closing line ({d4})")

# ---------------------------------------------------------------- finder.second_look
print("— second look: pieces on a page where the reader found no text")
sfx = it_ = {"box": [300, 600, 500, 650], "text": "ど", "kind": "sfx"}
blk1 = [{"bbox": [100, 100, 150, 300], "kind": "text", "src": "あいう", "score": 0.9}]
check(F.page_flags([sfx], [], True, (600, 800))["flag"] is False, "off (the default): pieces on a text-less page do not flag it")
r = F.page_flags([sfx], [], True, (600, 800), second_look=True)
check(r["flag"] is True and r["lone"] is True, "on: they do")
check(F.page_flags([], [], True, (600, 800), second_look=True)["flag"] is False, "on: no piece on a text-less page, no flag")
r = F.page_flags([sfx], blk1, True, (600, 800), second_look=True)
check(r["lone"] is False, "on: a page where the reader found text is not this case")
bigone = {"box": [0, 0, 600, 800], "text": "ど", "kind": "sfx"}
check(F.page_flags([bigone], [], True, (600, 800), second_look=True)["flag"] is False,
      "on: a page whose only piece is dropped as too big is not asked again")


def lone_stage(name, second_look):
    """Two pages: 001 with a balloon and a caption, 002 without any text. The fast model finds a sound effect on 002,
    the full model finds nothing there. -> (the layouts' finder marks, pieces added on 002, requests per role)."""
    job = new_job("finder_lone_" + name, {"src": "ja", "dst": "en"})
    sizes = {"001": (640, 800), "002": (656, 800)}
    for p, (W_, H_) in sizes.items():
        pg = Page(W_, H_, "ja")
        pg.panels = [[0, 0, W_, H_]]
        if p == "001":
            pg.balloon(*BAL)
            pg.caption(CAP)
        pg.write(job, p, clean=False)
    fast = {"001": ffs.answer((F_BAL, F_CAP), sizes["001"]),
            "002": ffs.answer((([300, 600, 500, 650], "ど", "sfx"),), sizes["002"])}
    stock = {"002": ffs.answer((), sizes["002"])}
    c = {"port": free_port(), "page_seconds": 30, "big_share": 0.15, "second_look": second_look}
    logs = {}
    for role, answers in (("fast", fast), ("stock", stock)):
        logs[role] = os.path.join(TMP, f"lone_{name}_{role}.log")
        sc = {"answers": {"%dx%d" % sizes[p]: a for p, a in answers.items()}, "log": logs[role],
              "argv": os.path.join(TMP, f"lone_{name}_{role}.argv")}
        c.update({role + "_server_bin": WRAP, role + "_model": ffs.scenario(os.path.join(TMP, f"lone_{name}_{role}.json"), **sc),
                  role + "_mmproj": MMPROJ, role + "_args": ["-c", "4096"] if role == "fast" else []})
    os.environ["TRANSAPP_FINDER"] = json.dumps(c)
    with contextlib.redirect_stdout(io.StringIO()):
        F.finder(job, [])
    recs = {}
    for p in sizes:
        with open(os.path.join(job, "finder", p + ".json"), encoding="utf-8") as f:
            recs[p] = json.load(f)
    n = {role: (sum(1 for _ in open(lp, encoding="utf-8")) if os.path.isfile(lp) else 0) for role, lp in logs.items()}
    return recs, n


recs0, n0 = lone_stage("off", False)
check(n0 == {"fast": 2, "stock": 0} and recs0["002"]["used"] == "fast" and recs0["002"]["added"] == 1,
      f"off: the fast model's piece on the text-less page is taken as it is ({n0}, {recs0['002']})")
recs1, n1 = lone_stage("on", True)
check(n1 == {"fast": 2, "stock": 1} and recs1["002"]["used"] == "stock" and recs1["002"]["found"] == 0 and recs1["002"]["added"] == 0,
      f"on: the full model is asked for that page, and its answer (nothing) is the page's ({n1}, {recs1['002']})")
check(recs1["001"] == dict(recs0["001"], seconds=recs1["001"]["seconds"]) and recs1["001"]["used"] == "fast",
      "on: the page with text is as without the setting")
n4 = [e["page"] for e in ev4 if e.get("stage") == "finding text"]
check(n4 == [1, 2, 3, 4, 5, 6], f"4 slots: pages announced 1 … 6 ({n4})")
check(took4 < took1, f"4 slots took less time than 1 ({took4:.2f} s against {took1:.2f} s)")

check.done()
