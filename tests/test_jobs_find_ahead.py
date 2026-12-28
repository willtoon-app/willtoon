# SPDX-License-Identifier: AGPL-3.0-only
"""⏩ The text finder's fast pass BESIDE the reading, in the project run (jobs._find_ahead, jobs._FindAhead;
[finder] ahead_readers): on a card that is not exclusive the run starts `finder_ahead <project> <pages>` with the
reading stage, reads in at most ahead_readers processes meanwhile, holds the card's gate once from the reading to the
finder stage's end, starts the finder stage only when the pass has ended, and the stage takes the kept answers. A
pass that keeps only some answers, ends early, fails at once or does not start: the stage asks, as always. A Stop or
a failed reading ends the pass and removes what it kept. The setting off, an exclusive card, no fast model, a project
without the finder, pages that are read already: no pass, the stages one after the other, as before. With the
stand-ins (tests/fake_worker, tests/fake_llm): no model, no GPU. (The pass itself and the stage taking its answers:
tests/test_finder_ahead.py.)   Usage: <python> tests/test_jobs_find_ahead.py"""
import json
import os
import sys
import time

REPO =os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import config  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _FindAhead  # noqa: E402
from transapp.llm import Llm  # noqa: E402

ENV = ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD",
       "FAKE_AHEAD_DELAY", "FAKE_AHEAD_HOLD", "FAKE_AHEAD_SKIP", "FAKE_AHEAD_DIE", "FAKE_AHEAD_FAIL", "FAKE_FINDER_ADD")
check = Check()
for k in ENV:
    os.environ.pop(k, None)
os.environ["FAKE_FINDER_ADD"] = "1"   # (the stand-in finder stage adds a found piece, as a merge would)
OPTS = {"src": "ja", "dst": "en"}
END = ("done", "failed", "stopped", "error")


def setup(name, ahead=2, exclusive=False, page_slots=4, models=("fast",)):
    root = tmp_root(f"find_ahead_{name}_")
    fake = FakeLLM().start()
    finder = {} if ahead is None else {"ahead_readers": ahead}
    mdir = os.path.join(root, "finder_models")
    os.makedirs(mdir)
    for role in models:   # stand-in model files (the stand-in worker never opens them)
        for k in ("server_bin", "model", "mmproj"):
            finder[f"{role}_{k}"] = os.path.join(mdir, f"{role}_{k}")
            open(finder[f"{role}_{k}"], "w").close()
    cfg = make_cfg(root, fake.url, finder=finder, gpu={"exclusive": exclusive, "page_slots": page_slots})
    gate = Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate), gate)
    jobs.poll = 0.1
    logs = []
    jobs.log = logs.append
    return jobs, logs, root


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def ended(jobs, jid, timeout=120):
    """-> the state the run ended in (None: it did not end)."""
    ok = wait_for(lambda: jobs.read(jid)["state"] in END and jobs.current != jid, timeout)
    return jobs.read(jid)["state"] if ok else None


def calls(jobs, jid, cmd, n=0):
    return [x["pages"] for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == cmd and "pages" in x]


def marks(jobs, jid, at=None, n=0):
    return [x for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == "finder_ahead+" and at in (None, x.get("at"))]


def order(jobs, jid, n=0):
    """The worker log as a list of short names, in its order."""
    return [x["cmd"] + (":" + x["at"] if x.get("at") else "") for x in worker_log(jobs.path(jid))[n:]]


def kept(jobs, jid):
    d = jobs.path(jid, "finder")
    return sorted(f.split(".")[0] for f in (os.listdir(d) if os.path.isdir(d) else []) if ".ahead.json" in f)


def took(jobs, jid):
    """Per page: did the finder stage find the page's kept answer (the stand-in stage's record)."""
    return {p: rj(jobs.path(jid, "finder", p + ".json")).get("ahead") for p in jobs.pages(jid)
            if os.path.isfile(jobs.path(jid, "finder", p + ".json"))}


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def snapshot(jobs, jid, *subs):
    out = {}
    for sub in subs:
        d = jobs.path(jid, sub)
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, name), "rb") as f:
                out[sub + "/" + name] = f.read()
    return out


def hold_file(root, name):
    p = os.path.join(root, name)
    open(p, "w").close()
    return p


def free(jobs):
    return jobs.gate.holder is None and jobs.readers == {}


# ================================================================ the setting
print("— the setting")
check(config.DEFAULTS["finder"]["ahead_readers"] == 0, "[finder] ahead_readers is 0 by default: the stages one after the other")
jobs, logs, root = setup("set")
for v, want in ((None, 0), (0, 0), (2, 2), ("3", 3), (1, 1), (99, 16), (-1, 0), ("x", 0), (2.0, 2), (True, 1), (False, 0)):
    jobs.cfg["finder"]["ahead_readers"] = v
    check(jobs._ahead_readers() == want, f"ahead_readers {v!r} = {want}")
six = [f"{i:02d}" for i in range(1, 7)]
check([len(g) for g in jobs._page_groups("detect", six)] == [2, 2, 1, 1]
      and jobs._page_groups("detect", six, 2) == [["01", "03", "05"], ["02", "04", "06"]]
      and jobs._page_groups("detect", six, 1) == [six] and len(jobs._page_groups("detect", six, 9)) == 4
      and jobs._page_groups("detect", six[:1], 2) == [six[:1]] and jobs._page_groups("finder", six, 2) == [six]
      and len(jobs._page_groups("inpaint", six)) == 4,
      "the reading's processes: gpu.page_slots as always; with a pass beside, never more than ahead_readers")

# ================================================================ the pass beside the reading
print("— the pass runs beside the reading")
jobs, logs, root = setup("on")
hold = hold_file(root, "hold")
os.environ["FAKE_WORKER_HOLD"] = hold          # the reading waits at its first pages
jid = jobs.create("Made-up ahead", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
over = wait_for(lambda: marks(jobs, jid, "end"), 60)
check(bool(over) and calls(jobs, jid, "finder_ahead") == [P], "the run starts one pass for the pages the finder will take")
check(kept(jobs, jid) == P, f"the pass keeps every page's answer while no page is read yet ({kept(jobs, jid)})")
check([m["laid"] for m in marks(jobs, jid)] == [[], []], "…it needed no reading: none was there at its start or its end")
check(all(m["env"] for m in marks(jobs, jid)), "…its worker has the finder's settings (TRANSAPP_FINDER), as the stage's has")
wait_for(lambda: len(calls(jobs, jid, "detect")) >= 2, 60)   # (the pass can be over before both have written their start)
check(sorted(calls(jobs, jid, "detect")) == [P[0::2], P[1::2]],
      f"the reading runs in ahead_readers = 2 processes meanwhile (gpu.page_slots is 4) ({calls(jobs, jid, 'detect')})")
check(jobs.gate.holder == "vision:" + jid and jobs.readers == {jid: 2} and calls(jobs, jid, "finder") == [],
      "the run holds the card's gate; the finder stage has not started")
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")
check(ended(jobs, jid) == "done", "the project runs to done")
o = order(jobs, jid)
check(calls(jobs, jid, "finder") == [P] and o.index("finder") > max(i for i, c in enumerate(o) if c == "detect")
      and o.index("finder") > o.index("finder_ahead+:end"),
      "the finder stage runs once, for every page, after the reading and after the pass's end")
check(took(jobs, jid) == {p: True for p in P}, f"the stage found every page's kept answer ({took(jobs, jid)})")
check(kept(jobs, jid) == [] and free(jobs), "no kept answer is left; the gate is free")
procs_on = (sorted(calls(jobs, jid, "inpaint")), calls(jobs, jid, "typeset"))   # (compared with the run without a pass)
check(len(procs_on[0]) == 4 and sorted(p for g in procs_on[0] for p in g) == P and procs_on[1],
      f"the erasing keeps gpu.page_slots = 4 processes: the reading's 2 are its own ({procs_on})")
t = jobs.read(jid).get("timings") or {}
check(t.get("read", 0) > 0 and "finder" in t and not jobs.read(jid).get("finder_todo"),
      f"the run's timings name the reading and the finder; the finder's page list is cleared ({t})")
check(not [x for x in logs if "beside the reading" in x], f"no log line about the pass: nothing went wrong ({logs})")
snap_on = snapshot(jobs, jid, "layout", "masks")

print("— the finder stage waits for the pass")
jobs, logs, root = setup("wait")
hold = hold_file(root, "hold_ahead")
os.environ["FAKE_AHEAD_HOLD"] = hold           # the pass waits at its first page
jid = jobs.create("Made-up wait", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
shown = wait_for(lambda: jobs.read(jid).get("note") == "finding text" and jobs.read(jid), 60)
check(bool(shown) and all(os.path.isfile(jobs.path(jid, "layout", p + ".json")) for p in P),
      "the reading is done and the pass still asks: the run waits for it")
check(shown and shown["state"] == "reading" and shown.get("progress") == {"step": 0, "of": 6},
      f"…the project shows the pass's progress ({shown and shown.get('progress')})")
check(calls(jobs, jid, "finder") == [] and jobs.gate.holder == "vision:" + jid,
      "the finder stage has not started; the gate stays held between the reading and the stage")
os.remove(hold)
os.environ.pop("FAKE_AHEAD_HOLD")
check(ended(jobs, jid) == "done" and took(jobs, jid) == {p: True for p in P} and free(jobs),
      "the pass ends, the stage takes its answers, the project is done")
m = marks(jobs, jid, "end")
check(len(m) == 1 and m[0]["laid"] == P, "(the reading was there at the pass's end: the two ran side by side)")

# ================================================================ a pass that does not keep every answer
print("— a pass that keeps only some answers, ends early, fails, does not start")
for env, val, want, said in (("FAKE_AHEAD_SKIP", "003", lambda p: p != "003", "kept 5 of 6 pages' answers (code 0)"),
                             ("FAKE_AHEAD_DIE", "004", lambda p: p < "004", "kept 3 of 6 pages' answers (code 3)"),
                             ("FAKE_AHEAD_FAIL", "1", lambda p: False, "kept 0 of 6 pages' answers (code 1)")):
    jobs, logs, root = setup(env.lower())
    os.environ[env] = val
    jid = jobs.create("Made-up some", [], pages_of(6), dict(OPTS))
    state = ended(jobs, jid)
    os.environ.pop(env)
    P = jobs.pages(jid)
    check(state == "done" and took(jobs, jid) == {p: want(p) for p in P},
          f"{env}: done; the stage took the kept answers and asked the other pages itself ({took(jobs, jid)})")
    check(calls(jobs, jid, "finder") == [P] and kept(jobs, jid) == [] and free(jobs)
          and len([x for x in logs if said in x and "the finder stage asks the others" in x]) == 1,
          f"…one finder stage for every page, nothing left, one plain log line ({[x for x in logs if 'beside' in x]})")
    check(snapshot(jobs, jid, "layout", "masks") == snap_on, "…the reading's and the finder's files are the same")

jobs, logs, root = setup("nostart")
real_cmd = jobs._worker_cmd
jobs._worker_cmd = lambda jid, cmd, pages: (["/nonexistent/python-of-the-test"] if cmd == "finder_ahead"
                                            else real_cmd(jid, cmd, pages))
jid = jobs.create("Made-up nostart", [], pages_of(6), dict(OPTS))
state = ended(jobs, jid)
P = jobs.pages(jid)
check(state == "done" and took(jobs, jid) == {p: False for p in P} and calls(jobs, jid, "finder_ahead") == [],
      "a pass that does not start: the finder stage asks every page, the project is done")
check(len([x for x in logs if "did not start (FileNotFoundError)" in x]) == 1 and free(jobs)
      and snapshot(jobs, jid, "layout", "masks") == snap_on, f"…one log line, the same files ({[x for x in logs if 'beside' in x]})")

# ================================================================ the run ends while the pass works
print("— a Stop, a failed reading")
jobs, logs, root = setup("stop")
h1, h2 = hold_file(root, "hold"), hold_file(root, "hold_ahead")
os.environ["FAKE_WORKER_HOLD"], os.environ["FAKE_AHEAD_HOLD"] = h1, h2
jid = jobs.create("Made-up stop", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
m = wait_for(lambda: marks(jobs, jid, "start") and len(calls(jobs, jid, "detect")) == 2 and marks(jobs, jid, "start"), 60)
pid = m[0]["pid"] if m else 0
check(bool(m) and alive(pid), "the pass and the reading both work")
jobs.stop(jid)
state = ended(jobs, jid)
check(state == "stopped" and bool(wait_for(lambda: not alive(pid), 20)), f"a Stop: the run stops and the pass's worker is ended ({state})")
check(free(jobs) and kept(jobs, jid) == [], "…the gate is free, no kept answer is left")
os.remove(h1)
os.remove(h2)
os.environ.pop("FAKE_WORKER_HOLD")
os.environ.pop("FAKE_AHEAD_HOLD")
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead", n) == [P] and took(jobs, jid) == {p: True for p in P},
      "the run continued: a new pass for the pages, the stage takes its answers, done")

jobs, logs, root = setup("stopkept")
h1 = hold_file(root, "hold")
os.environ["FAKE_WORKER_HOLD"] = h1
jid = jobs.create("Made-up stop kept", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
had = wait_for(lambda: marks(jobs, jid, "end") and kept(jobs, jid) == P, 60)
jobs.stop(jid)
state = ended(jobs, jid)
check(bool(had) and state == "stopped" and kept(jobs, jid) == [] and free(jobs),
      "a Stop after the pass has kept its answers: they are removed with the run (a later run never takes them)")
os.remove(h1)
os.environ.pop("FAKE_WORKER_HOLD")
os.environ["FAKE_AHEAD_FAIL"] = "1"
jobs.resume(jid)
state = ended(jobs, jid)
os.environ.pop("FAKE_AHEAD_FAIL")
check(state == "done" and took(jobs, jid) == {p: False for p in P}, "…the run continued with a pass that keeps nothing: every page asked by the stage")

jobs, logs, root = setup("stopwait")
h2 = hold_file(root, "hold_ahead")
os.environ["FAKE_AHEAD_HOLD"] = h2
jid = jobs.create("Made-up stop wait", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
waits = wait_for(lambda: jobs.read(jid).get("note") == "finding text" and marks(jobs, jid, "start"), 60)
pid = waits[0]["pid"] if waits else 0
t0 = time.time()
jobs.stop(jid)
state = ended(jobs, jid, 30)
check(bool(waits) and state == "stopped" and time.time() - t0 < 15 and bool(wait_for(lambda: not alive(pid), 20)),
      f"a Stop while the run waits for the pass (the reading is done): stopped at once, the pass's worker ended ({state})")
check(free(jobs) and kept(jobs, jid) == [] and calls(jobs, jid, "finder") == [], "…the gate free, nothing kept, no finder stage")
os.remove(h2)
os.environ.pop("FAKE_AHEAD_HOLD")

# the worker's own end stops its model server, and that may take 60 s + 10 s (worker/finder.py Server.stop): a worker
# killed before that can no longer end a server that hangs, so it is given longer than that - and killed only then
check(_FindAhead.END_S >= 75, f"the pass's worker has longer to end than its own server stop may take (60 s + 10 s) "
      f"before it is killed ({_FindAhead.END_S:g} s)")
jobs, logs, root = setup("deaf")
h3 = hold_file(root, "hold_ahead")
os.environ["FAKE_AHEAD_HOLD"], os.environ["FAKE_AHEAD_DEAF"] = h3, "1"
end_s, _FindAhead.END_S = _FindAhead.END_S, 3.0
jid = jobs.create("Made-up deaf", [], pages_of(6), dict(OPTS))
waits = wait_for(lambda: jobs.read(jid).get("note") == "finding text" and marks(jobs, jid, "start"), 60)
pid = waits[0]["pid"] if waits else 0
t0 = time.time()
jobs.stop(jid)
time.sleep(1.5)
there = alive(pid) and jobs.current == jid
state = ended(jobs, jid, 30)
took_s = time.time() - t0
_FindAhead.END_S = end_s
check(bool(waits) and there and state == "stopped" and 3.0 <= took_s < 15 and not alive(pid),
      f"a pass's worker that does not end when told: left its time (there after 1.5 s of 3), then killed, and the run "
      f"ends stopped ({state}, {took_s:.1f} s)")
check(free(jobs) and kept(jobs, jid) == [], "…the gate free, nothing kept")
os.remove(h3)
os.environ.pop("FAKE_AHEAD_HOLD")
os.environ.pop("FAKE_AHEAD_DEAF")

jobs, logs, root = setup("readfail")
h2 = hold_file(root, "hold_ahead")
os.environ["FAKE_AHEAD_HOLD"], os.environ["FAKE_WORKER_FAIL"] = h2, "detect"
jid = jobs.create("Made-up read fail", [], pages_of(6), dict(OPTS))
state = ended(jobs, jid)
m = marks(jobs, jid, "start")
check(state in ("failed", "error") and len(m) == 1 and bool(wait_for(lambda: not alive(m[0]["pid"]), 20)),
      f"the reading fails: the run fails as always and the pass's worker is ended ({state})")
check(free(jobs) and kept(jobs, jid) == [] and marks(jobs, jid, "end") == [], "…the gate is free, nothing kept")
os.remove(h2)
os.environ.pop("FAKE_AHEAD_HOLD")
os.environ.pop("FAKE_WORKER_FAIL")

jobs, logs, root = setup("stagefail")
os.environ["FAKE_WORKER_FAIL"] = "finder"
jid = jobs.create("Made-up stage fail", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
state = ended(jobs, jid)
os.environ.pop("FAKE_WORKER_FAIL")
check(state in ("failed", "error") and len(marks(jobs, jid, "end")) == 1 and kept(jobs, jid) == [] and free(jobs),
      f"the finder stage fails after a pass that kept every answer: they are removed, the gate is free ({state})")
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead", n) == [] and calls(jobs, jid, "detect", n) == []
      and calls(jobs, jid, "finder", n) == [P] and took(jobs, jid) == {p: False for p in P},
      "the run continued: the pages are read already, so no pass - the finder stage asks, as always")

print("— a run cut short: the pass asks only the pages the finder still owes")
jobs, logs, root = setup("owed")
os.environ["FAKE_WORKER_FAIL_PAGE"] = "finder:004"
jid = jobs.create("Made-up owed", [], pages_of(6), dict(OPTS))
P = jobs.pages(jid)
state = ended(jobs, jid)
os.environ.pop("FAKE_WORKER_FAIL_PAGE")
found = [p for p in P if "finder" in rj(jobs.path(jid, "layout", p + ".json"))]
check(state in ("failed", "error") and found == P[:3], f"(the finder stage failed at page 04: pages 01 - 03 have its result) ({state}, {found})")
for p in P[4:]:   # …and pages 05, 06 are not read (as when the run was cut in the reading)
    os.remove(jobs.path(jid, "layout", p + ".json"))
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead", n) == [P[3:]],
      f"the run continued: the pass asks the page read but not found and the pages not read, never a page the finder "
      f"has done ({calls(jobs, jid, 'finder_ahead', n)})")
check(sorted(calls(jobs, jid, "detect", n)) == [[P[4]], [P[5]]] and calls(jobs, jid, "finder", n) == [P[3:]]
      and all(took(jobs, jid)[p] for p in P[3:]) and kept(jobs, jid) == [] and free(jobs),
      "…the pages not read are read beside it, the finder stage takes the three kept answers")

# ================================================================ as before
print("— as before: no pass")
jobs, logs, root = setup("off", ahead=None)
jid = jobs.create("Made-up off", [], pages_of(6), dict(OPTS), queue=False)
P = jobs.pages(jid)
os.makedirs(jobs.path(jid, "finder"), exist_ok=True)
for name in (P[0] + ".ahead.json", P[1] + ".ahead.json.tmp"):   # what a run that was killed may leave
    with open(jobs.path(jid, "finder", name), "w", encoding="utf-8") as f:
        json.dump({"items": [], "seconds": 1}, f)
jobs.resume(jid)
check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead") == [] and marks(jobs, jid) == [],
      "the setting off (the default): no pass")
check(len(calls(jobs, jid, "detect")) == 4 and calls(jobs, jid, "finder") == [P] and took(jobs, jid) == {p: False for p in P},
      "…the reading in gpu.page_slots = 4 processes, then the finder stage, which asks every page")
check(kept(jobs, jid) == [], "…a kept answer an earlier, killed run left was removed before the reading (never taken)")
check(snapshot(jobs, jid, "layout", "masks") == snap_on, "the reading's and the finder's files with the pass = without it")
check((sorted(calls(jobs, jid, "inpaint")), calls(jobs, jid, "typeset")) == procs_on,
      "the erasing's and the lettering's worker calls with the pass = without it")

for name, kw, opts, finder_runs, why in (
        ("exclusive", {"exclusive": True}, OPTS, True, "an exclusive card (one model at a time)"),
        ("stockonly", {"models": ("stock",)}, OPTS, True, "the fast model is not installed (only the full one)"),
        ("nofinder", {}, dict(OPTS, finder=False), False, "a project without the text finder"),
        ("nomodels", {"models": ()}, OPTS, False, "no finder model installed")):
    jobs, logs, root = setup(name, **kw)
    jid = jobs.create("Made-up " + name, [], pages_of(6), dict(opts))
    P = jobs.pages(jid)
    check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead") == [] and len(calls(jobs, jid, "detect")) == 4
          and calls(jobs, jid, "finder") == ([P] if finder_runs else []) and free(jobs),
          f"{why}, ahead_readers 2: no pass, the reading in 4 processes, the finder stage as always")

jobs, logs, root = setup("one")
jid = jobs.create("Made-up one page", [], pages_of(1), dict(OPTS))
P = jobs.pages(jid)
check(ended(jobs, jid) == "done" and calls(jobs, jid, "finder_ahead") == [P] and calls(jobs, jid, "detect") == [P]
      and took(jobs, jid) == {P[0]: True} and free(jobs), "a one-page project: the pass and one reading process")

for k in ENV:
    os.environ.pop(k, None)
check.done()
