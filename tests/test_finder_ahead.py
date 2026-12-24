# SPDX-License-Identifier: AGPL-3.0-only
"""⏩ The text finder's fast pass AHEAD (transapp/worker/finder.py: ahead, ahead_answer, and the stage taking the kept
answers): `finder_ahead <project> <pages>` asks the fast model about the named pages' pictures — no reading is there
yet — one request at a time, in the pages' order, and keeps each answer in finder/<page>.ahead.json; the finder
stage then asks only the pages without a kept answer, and its layouts, text masks and records are the same as when
it asks every page itself. A page without an answer, a broken kept file, no fast model, a server that does not
start, an ended pass: the stage asks, as always. Made-up pages, tests/fake_finder_server.py as the server; no model,
no graphics card. Run: python tests/test_finder_ahead.py"""
import contextlib
import io
import json
import os
import signal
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
from tests import fake_finder_server as ffs  # noqa: E402
from tests.fake_llm import scratch_dir, wait_for  # noqa: E402
from transapp.worker import finder as F  # noqa: E402

check = Checker()
F.RAM_STOP_GB = 0
F.time = types.SimpleNamespace(time=time.time, sleep=lambda s: time.sleep(min(s, 0.05)))   # the retries' waits, short
TMP = scratch_dir("worker", "finder_ahead_")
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
PAGES = sorted(SIZES)
BY_W = {sz[0]: p for p, sz in SIZES.items()}


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def project(name):
    job = new_job("finder_ahead_" + name, {"src": "ja", "dst": "en"})
    for p, (W, H) in SIZES.items():
        pg = Page(W, H, "ja")
        pg.panels = [[0, 0, W, H]]
        pg.balloon(*BAL)
        pg.caption(CAP)
        pg.write(job, p, clean=False)
    return job


def fast_answers(**other):
    """Page 003's fast answer misses the caption (flagged: asked again from the stock model); every answer takes a
    moment. other = {page: answer} instead."""
    a = {p: {"content": ffs.answer((F_BAL,) if p == "003" else (F_BAL, F_CAP, ([300, 600, 500, 650], "さ" + p, "sign")), sz),
             "sleep": 0.05} for p, sz in SIZES.items()}
    a.update(other)
    return a


def conf(name, fast=None, **more):
    """TRANSAPP_FINDER for the next call: a fresh pair of stand-in models. -> {"fast": log path, "stock": log path}."""
    stock = {p: ffs.answer((F_BAL, F_CAP), sz) for p, sz in SIZES.items()}
    c = {"port": free_port(), "page_seconds": 30, "big_share": 0.15}
    logs = {}
    for role, answers in (("fast", fast or fast_answers()), ("stock", stock)):
        logs[role] = os.path.join(TMP, f"{name}_{role}.log")
        sc = {"answers": {"%dx%d" % SIZES[p]: a for p, a in answers.items()}, "log": logs[role]}
        c.update({role + "_server_bin": WRAP, role + "_model": ffs.scenario(os.path.join(TMP, f"{name}_{role}.json"), **sc),
                  role + "_mmproj": MMPROJ, role + "_args": ["-c", "4096"] if role == "fast" else []})
    c.update(more)
    os.environ["TRANSAPP_FINDER"] = json.dumps(c)
    return logs


def call(fn, job, names):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(job, names)
    return [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]


def reqs(path):
    return [json.loads(ln) for ln in open(path, encoding="utf-8")] if os.path.isfile(path) else []


def asked(path):
    """The pages a server was asked about, in the requests' order."""
    return [BY_W[r["w"]] for r in reqs(path)]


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


def kept(job):
    d = os.path.join(job, "finder")
    return sorted(f[:-len(".ahead.json")] for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith(".ahead.json"))


def others(job):
    """What the finder folder holds besides kept answers."""
    d = os.path.join(job, "finder")
    return sorted(f for f in (os.listdir(d) if os.path.isdir(d) else []) if not f.endswith(".ahead.json"))


@contextlib.contextmanager
def unread(job):
    """The project as it is BEFORE its reading: no layout, no masks (put back afterwards, untouched)."""
    for sub in ("layout", "masks"):
        os.rename(os.path.join(job, sub), os.path.join(job, sub + "_away"))
    try:
        yield
    finally:
        made = [sub for sub in ("layout", "masks") if os.path.exists(os.path.join(job, sub))]
        check(not made, f"the pass ahead wrote no reading file ({made})")
        for sub in ("layout", "masks"):
            if sub not in made:
                os.rename(os.path.join(job, sub + "_away"), os.path.join(job, sub))


# ---------------------------------------------------------------- the stage alone: the reference
print("— the stage alone (the reference)")
ref = project("ref")
lr = conf("ref")
ev_ref = call(F.finder, ref, [])
f_ref = files(ref)
check(asked(lr["fast"]) == PAGES and asked(lr["stock"]) == ["003"],
      "the stage asks the fast model about every page in the pages' order, the full model about the flagged page")
done_ref = next(e for e in ev_ref if e.get("done") == "finder")
check(done_ref.get("fast") == 5 and done_ref.get("stock") == 1 and kept(ref) == [], f"its closing line ({done_ref})")

# ---------------------------------------------------------------- the pass ahead, then the stage
print("— the pass ahead on pages that are not read yet, then the stage")
job = project("all")
la = conf("all_ahead")
with unread(job):
    ev = call(F.ahead, job, PAGES)
check(kept(job) == PAGES and others(job) == [], f"every page's answer is kept, nothing else is written ({kept(job)}, {others(job)})")
check(asked(la["fast"]) == PAGES and max(r["busy"] for r in reqs(la["fast"])) == 1 and reqs(la["stock"]) == [],
      "the fast model was asked about each page once, in the pages' order, one request at a time; the full model not at all")
check([e.get("kept") for e in ev if e.get("kept")] == PAGES and ev[-1] == {"done": "finder_ahead", "pages": 6}
      and ev[0] == {"stage": "loading", "what": "text finder"}
      and [e["page"] for e in ev if e.get("stage") == "finding text"] == [1, 2, 3, 4, 5, 6],
      f"its lines: loading, a page line and a kept line per page, the closing line ({ev[-1]})")
a1 = F.ahead_answer(job, "001")
check(a1 is not None and [it["text"] for it in a1[0]] == ["あいう", "かきく", "さ001"] and a1[1] > 0
      and all(isinstance(v, float) for it in a1[0] for v in it["box"]),
      f"a kept answer reads back as the request's finds and its seconds ({a1 and [it['text'] for it in a1[0]]})")
ls = conf("all_stage")
ev = call(F.finder, job, [])
check(reqs(ls["fast"]) == [], "the stage then asks the fast model about no page (its server is not even started)")
check(not any(e.get("stage") == "loading" and e.get("what") == "text finder" for e in ev)
      and any(e.get("stage") == "loading" and "full model" in str(e.get("what")) for e in ev),
      "…no fast-model loading line; the full model is loaded for the flagged page, as always")
check(asked(ls["stock"]) == ["003"], "…the page the check flags is asked again from the full model, as always")
f_all = files(job)
check(f_all == f_ref, "layouts, text masks and page records are the same as the stage's own asking gives")
check(next(e for e in ev if e.get("done") == "finder") == done_ref, "…and the same closing line")
check(kept(job) == [] and not [f for f in os.listdir(os.path.join(job, "finder")) if f.endswith(".tmp")],
      "the kept answers are gone once their pages are merged")
check(all(json.load(open(os.path.join(job, "finder", p + ".json"), encoding="utf-8"))["seconds"] >= 0.05 for p in PAGES),
      "a page's record keeps the seconds its request took in the pass ahead")

# ---------------------------------------------------------------- only some pages kept
print("— a pass that kept only some pages")
job = project("some")
la = conf("some_ahead")
with unread(job):
    ev = call(F.ahead, job, PAGES[:3])
check(kept(job) == PAGES[:3] and asked(la["fast"]) == PAGES[:3] and ev[-1] == {"done": "finder_ahead", "pages": 3},
      "the named pages only")
ls = conf("some_stage")
call(F.finder, job, [])
check(asked(ls["fast"]) == PAGES[3:], f"the stage asks the fast model about the other pages only ({asked(ls['fast'])})")
check(files(job) == f_ref and kept(job) == [], "…the same layouts, masks and records")

job = project("noanswer")
la = conf("noanswer_ahead", fast=fast_answers(**{"002": {"status": 500}}))
with unread(job):
    ev = call(F.ahead, job, PAGES)
check(kept(job) == [p for p in PAGES if p != "002"] and ev[-1] == {"done": "finder_ahead", "pages": 5},
      f"a page the fast model gave no answer for has no kept answer; the pages after it are asked ({kept(job)})")
ls = conf("noanswer_stage")
call(F.finder, job, [])
check(asked(ls["fast"]) == ["002"] and files(job) == f_ref, "the stage asks that page itself: the same result")

# ---------------------------------------------------------------- a kept file that is not one
print("— a kept answer that cannot be used")
job = project("broken")
la = conf("broken_ahead")
with unread(job):
    call(F.ahead, job, PAGES)
good = json.load(open(F.ahead_path(job, "001"), encoding="utf-8"))
bad = {"001": "not json {", "002": json.dumps([1, 2]), "004": json.dumps({"items": "x", "seconds": 1}),
       "005": json.dumps({"items": [{"box": [1, 2, 3], "text": "a", "kind": "sfx"}], "seconds": 1}),
       "006": json.dumps({"items": [{"box": [1, 2, 3, float("nan")], "text": "a", "kind": "sfx"}], "seconds": 1})}
for p, text in bad.items():
    with open(F.ahead_path(job, p), "w", encoding="utf-8") as f:
        f.write(text)
check(all(F.ahead_answer(job, p) is None for p in bad) and F.ahead_answer(job, "003") is not None
      and F.ahead_answer(job, "none") is None,
      "not JSON, not an object, items not a list, a box of 3 numbers, a box with NaN, no file: no answer")
for it, why in (({"box": [1, 2, 3, True], "text": "a", "kind": "k"}, "a bool in the box"),
                ({"box": [1, 2, 3, 4], "text": 5, "kind": "k"}, "a text that is no string"),
                ({"box": [1, 2, 3, 4], "text": "a"}, "no kind"), ("x", "an item that is no object")):
    with open(F.ahead_path(job, "001"), "w", encoding="utf-8") as f:
        json.dump({"items": [it], "seconds": 1}, f)
    check(F.ahead_answer(job, "001") is None, f"…{why}: no answer")
for whole, why in (({"seconds": 1}, "no items at all"), ({"items": None, "seconds": 1}, "items that are null"),
                   ({"items": {"box": [1, 2, 3, 4]}, "seconds": 1}, "items that are an object")):
    with open(F.ahead_path(job, "001"), "w", encoding="utf-8") as f:
        json.dump(whole, f)
    check(F.ahead_answer(job, "001") is None, f"…{why}: no answer")
with open(F.ahead_path(job, "001"), "w", encoding="utf-8") as f:
    json.dump(dict(good, seconds="soon"), f)
check(F.ahead_answer(job, "001") == (good["items"], 0.0), "…seconds that are no number: the answer counts, 0 seconds")
with open(F.ahead_path(job, "001"), "w", encoding="utf-8") as f:
    f.write(bad["001"])
ls = conf("broken_stage")
call(F.finder, job, [])
check(asked(ls["fast"]) == [p for p in PAGES if p != "003"] and files(job) == f_ref and kept(job) == [],
      f"the stage asks every page whose kept file is unusable: the same result, the files gone ({asked(ls['fast'])})")

# ---------------------------------------------------------------- nothing to keep
print("— nothing kept")
job = project("none")
la = conf("none_names")
with unread(job):
    ev = call(F.ahead, job, [])
check(ev == [{"done": "finder_ahead", "pages": 0}] and reqs(la["fast"]) == [] and not os.path.isdir(os.path.join(job, "finder")),
      "no page named: nothing asked, nothing written (never 'every page')")
la = conf("none_model", fast_model=os.path.join(TMP, "missing.gguf"))
with unread(job):
    ev = call(F.ahead, job, PAGES)
check(ev == [{"done": "finder_ahead", "pages": 0}] and kept(job) == [], "the fast model's files missing: nothing asked")
c = json.loads(os.environ["TRANSAPP_FINDER"])
la = conf("none_start")
c = json.loads(os.environ["TRANSAPP_FINDER"])
c["fast_model"] = ffs.scenario(os.path.join(TMP, "none_start_die.json"), die_on_start=True)
os.environ["TRANSAPP_FINDER"] = json.dumps(c)
with unread(job):
    ev = call(F.ahead, job, PAGES)
check(ev[-1] == {"done": "finder_ahead", "pages": 0} and any("text finder (fast)" in str(e.get("warning")) for e in ev)
      and kept(job) == [], f"a server that does not start: a warning line, nothing kept ({[e for e in ev if e.get('warning')]})")
ls = conf("none_stage")
call(F.finder, job, [])
check(asked(ls["fast"]) == PAGES and files(job) == f_ref, "the stage asks every page then, as always: the same result")

# ---------------------------------------------------------------- the command, and its end by the app
print("— the worker's command")
job = project("cmd")
la = conf("cmd_ahead", fast=fast_answers(**{p: {"content": ffs.answer((F_BAL, F_CAP), SIZES[p]), "sleep": 1.0} for p in PAGES[2:]}))
env = dict(os.environ, PYTHONUNBUFFERED="1")
for sub in ("layout", "masks"):
    os.rename(os.path.join(job, sub), os.path.join(job, sub + "_away"))
p = subprocess.Popen([sys.executable, "-m", "transapp.worker", "finder_ahead", job, *PAGES], cwd=REPO, env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
got = wait_for(lambda: kept(job) == PAGES[:2] and len(reqs(la["fast"])) >= 3, 60)
port = json.loads(os.environ["TRANSAPP_FINDER"])["port"]


def listening():
    s = socket.socket()
    try:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


up = listening()
p.send_signal(signal.SIGTERM)   # as the app ends it (a Stop, an error in the reading)
try:
    rc = p.wait(timeout=30)
except subprocess.TimeoutExpired:
    p.kill()
    rc = None
down = wait_for(lambda: not listening(), 15)
check(bool(got) and up, "`python -m transapp.worker finder_ahead <project> <pages>` keeps the answers as they come")
check(rc == 143 and bool(down), f"ended by the app in the middle of a request: the worker ends and its server with it (code {rc})")
check(kept(job) == PAGES[:2] and not [f for f in os.listdir(os.path.join(job, "finder")) if f.endswith(".tmp")]
      and not os.path.exists(os.path.join(job, "layout")),
      f"…the answers kept before stay whole, nothing half-written, no reading file ({kept(job)})")
for sub in ("layout", "masks"):
    os.rename(os.path.join(job, sub + "_away"), os.path.join(job, sub))
ls = conf("cmd_stage")
call(F.finder, job, [])
check(asked(ls["fast"]) == PAGES[2:] and files(job) == f_ref, "the stage asks the pages it left: the same result")
r = subprocess.run([sys.executable, "-m", "transapp.worker", "finder_ahead"], cwd=REPO, env=env, capture_output=True, text=True)
check(r.returncode == 2, f"the command without a project: bad usage, as every command (code {r.returncode})")

check.done()
