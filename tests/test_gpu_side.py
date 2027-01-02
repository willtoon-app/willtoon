# SPDX-License-Identifier: AGPL-3.0-only
"""The translator model's load and the lettering's page workers on a small graphics card, without a GPU.

On a 12 GB card the managed translator model failed to load (`cudaMalloc failed`, the project stopped) when its load fell
together with a lettering worker's leftover check, which puts manga-ocr and the layout model on the card for a Japanese
source (worker/typeset.check_left). An empty first page is lettered before the first load, so it struck at once.

  1. gpu.Gate's turns alone: a load waits for the page workers on the card, a page worker waits while a load runs, a
     turned-away load claims the next turn, a stopped wait gives up; a card that is not exclusive (hosted) has no turns.
  2. The race in real projects (tests/fake_card.py: a made-up 1000 MiB card, a stand-in llama-server that fails its
     load like llama.cpp when the card is over-full, a stand-in worker whose typeset holds card memory; the timing hook
     starts the load only once a lettering worker is on the card, the worst order, every time):
     the gate as it was: the project fails as on the 12 GB card; with the turns it is done and no page worker was ever on
     the card during a load; a lettering request (💾 Apply) during a load waits for it; hosted (not exclusive, a big
     card): the worker and the load still run together, no new wait.
Usage: <python> tests/test_gpu_side.py"""
import contextlib
import os
import stat
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import fake_card  # noqa: E402
from tests.fake_llm import Check, make_cfg, page_png, tmp_root, wait_for, free_port, REPO  # noqa: E402
from transapp import gpu  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp import llm as llm_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()


class Model:   # the part of llm.Llm the turns read: `loading`
    loading = False


def bg(fn):
    th = threading.Thread(target=fn, daemon=True)
    th.start()
    return th


# ---------------------------------------------------------------- 1. the gate's turns
root = tmp_root("gpuside_")
g = Gate(make_cfg(root, "http://127.0.0.1:9", gpu={"lock_file": ""}))
m = Model()
check(g.exclusive and g.side_busy() is None and g.try_take("llm"), "exclusive, no page worker: the model may load")
g.release("llm")
with g.side(loading=lambda: m.loading):
    check(g.sides == 1 and g.side_busy() == gpu.SIDE_WHY and not g.try_take("llm") and g.holder is None,
          f"a page worker on the card: the load is turned away ({gpu.SIDE_WHY!r}), nothing taken")
check(g.sides == 0 and g.try_take("llm") and g.holder == "llm" and g._claim is None,
      "the page worker ended: the load takes the card, its claim is spent")
g.release("llm")

# a turned-away load claims the next turn: a page worker asking meanwhile goes after the load, not before it
order = []
first_done = threading.Event()


def first():
    with g.side(loading=lambda: m.loading):
        order.append("worker 1 on")
        first_done.wait(5)
        order.append("worker 1 off")   # (still counted: the load cannot have its turn before this line)


bg(first)
check(wait_for(lambda: g.sides == 1, 5), "worker 1 counted")
check(g.side_busy() == gpu.SIDE_WHY, "the load is turned away (claim made)")


def second():
    with g.side(loading=lambda: m.loading):
        order.append("worker 2 on")


th2 = bg(second)
time.sleep(0.4)
check("worker 2 on" not in order, "a page worker asking after the refusal waits (the load's claim)")
first_done.set()


def loader():
    while True:   # as jobs._when_card_free + llm.ensure: loading is set before the gate is asked
        m.loading = True
        if g.try_take("llm"):
            order.append("load")
            time.sleep(0.4)
            order.append("loaded")
            m.loading = False
            return
        m.loading = False
        time.sleep(0.05)


bg(loader).join(10)
th2.join(10)
check(order == ["worker 1 on", "worker 1 off", "load", "loaded", "worker 2 on"],
      f"order: worker 1, the load, then worker 2 ({order})")
g.release("llm")

# a page worker asking while a load runs waits for its end; check() gives up the wait
m.loading = True
t_in, counted, leave = [], [], threading.Event()


def worker_during_load():
    with g.side(loading=lambda: m.loading):
        t_in.append(time.time())
        counted.append(g.sides)
        leave.wait(5)


th = bg(worker_during_load)
time.sleep(0.3)
check(not t_in and g.sides == 0, "while the model loads, a page worker waits (not counted)")
t_end = time.time()
m.loading = False
check(wait_for(lambda: t_in, 5) and t_in[0] >= t_end and counted == [1], "the load ended: the page worker goes on (counted)")
leave.set()
th.join(5)


class Stop(Exception):
    pass


m.loading = True
try:
    with g.side(loading=lambda: m.loading, check=lambda: (_ for _ in ()).throw(Stop())):
        pass
    check(False, "check() gives up the wait")
except Stop:
    check(g.sides == 0, "check() gives up the wait (nothing counted)")
m.loading = False

# a load that was turned away and never came back (a stopped project) keeps nobody waiting past SIDE_CLAIM
claim_was = gpu.SIDE_CLAIM
gpu.SIDE_CLAIM = 0.3
with g.side():
    g.side_busy()
t0 = time.time()
with g.side():
    waited = time.time() - t0
check(0.15 < waited < 2.0, f"an abandoned claim runs out ({waited:.2f} s for SIDE_CLAIM 0.3)")
gpu.SIDE_CLAIM = claim_was
g._claim = None

# side_wait wakes as soon as the last page worker has ended
def short_worker():
    with g.side():
        time.sleep(0.3)


bg(short_worker)
wait_for(lambda: g.sides == 1, 5)
t0 = time.time()
g.side_wait(5)
check(time.time() - t0 < 2.0 and g.sides == 0, f"side_wait woke when the worker ended ({time.time() - t0:.2f} s)")

# not exclusive (hosted, a card big enough for all): no turns, nothing counted, nothing waits
n = Gate(make_cfg(root, "http://127.0.0.1:9", gpu={"exclusive": False, "lock_file": ""}))
m.loading = True
t0 = time.time()
with n.side(loading=lambda: m.loading):
    check(n.sides == 0 and n.side_busy() is None and n.try_take("llm"),
          "not exclusive: a page worker runs while the model loads, the load is never turned away")
check(time.time() - t0 < 0.2, "not exclusive: no wait at all")
m.loading = False


# ---------------------------------------------------------------- 2. the race in projects
class OldGate(Gate):
    """The gate as it was before the turns (the lettering workers and the load knew nothing of each other)."""
    def side(self, *a, **k):
        return contextlib.nullcontext()

    def side_busy(self):
        return None


def server_script(where):
    p = os.path.join(where, "llama-server-stand-in")
    with open(p, "w") as f:
        f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(REPO, "tests", "fake_card.py")}" server "$@"\n')
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
    model = os.path.join(where, "model.gguf")
    open(model, "w").close()
    return p, model


CARD_ENV = {"FAKE_CARD_MB": "1000", "FAKE_CARD_LOAD_MB": "900", "FAKE_CARD_MODEL_MB": "700", "FAKE_CARD_SIDE_MB": "250",
            "FAKE_CARD_SIDE_S": "1.0", "FAKE_CARD_LOAD": "1.5", "FAKE_CARD_WAIT_SIDE": "3", "FAKE_CARD_EMPTY": "first"}


class OldJobs(Jobs):
    """Jobs as it was: the lettering next to the translation did not hold its first run for the model's first load."""
    def _load_ahead(self):
        return False


def setup(name, gate_cls=Gate, exclusive=True, jobs_cls=Jobs, **env):
    r = tmp_root("gpuside_" + name + "_")
    card = os.path.join(r, "card")
    os.makedirs(card)
    os.environ.update({**CARD_ENV, **env, "FAKE_CARD": card})   # read by the stand-ins when they start
    bin_, model = server_script(r)
    cfg = make_cfg(r, f"http://127.0.0.1:{free_port()}",
                   llm={"mode": "managed", "server_bin": bin_, "model_file": model, "mmproj_file": model, "args": [],
                        "idle_seconds": 0},
                   paths={"worker_module": "tests.fake_card"},
                   gpu={"exclusive": exclusive, "lock_file": ""})
    gate = gate_cls(cfg)
    model_ = llm_mod.Llm(cfg, gate)
    states.clear()
    jobs = jobs_cls(cfg, model_, gate, notify=lambda ev, d: states.append((time.time(), ev, dict(d or {}))))
    jobs.poll = 0.2
    return jobs, model_, card


states = []   # (time, event, data) the projects told


def run_project(jobs):
    jid = jobs.create("side", [], [(f"{i}.png", page_png(label=f"p{i}")) for i in (1, 2, 3)], {"src": "ja", "dst": "en"})
    wait_for(lambda: jobs.read(jid)["state"] in ("done", "failed"), 120, 0.1)
    return jid, jobs.read(jid)


def spans(card):
    """-> ([(start, end)] of every lettering worker, [(alloc, loaded or oom)] of every load)."""
    ev = fake_card.read_events(card)
    work, load, open_w, open_l = [], [], {}, None
    for e in ev:
        if e["who"] == "typeset":
            if e["ev"] == "start":
                open_w[e["pid"]] = e["t"]
            elif e["pid"] in open_w:
                work.append((open_w.pop(e["pid"]), e["t"]))
        elif e["ev"] == "alloc":
            open_l = e["t"]
        elif e["ev"] in ("loaded", "oom") and open_l is not None:
            load.append((open_l, e["t"]))
            open_l = None
    work += [(t, float("inf")) for t in open_w.values()]
    return work, load


def overlaps(work, load):
    return [(w, l) for w in work for l in load if w[0] < l[1] and l[0] < w[1]]


def finish(jobs, model_):
    jobs.shutdown()
    model_.close()


# 2a. as it was: the race on the small card, as measured (first page empty -> the load fails)
waits, jobs_mod.CARD_FULL_WAITS = jobs_mod.CARD_FULL_WAITS, ()   # (nor was the load tried again: tests/test_card_full.py)
jobs, model_, card = setup("old", OldGate, jobs_cls=OldJobs)
jid, job = run_project(jobs)
work, load = spans(card)
with open(model_.log_path, encoding="utf-8") as f:
    server_log = f.read()
# (the project's error is the plain wording a client reads, jobs._plain_error; the CUDA line is in the server's log)
check(job["state"] == "failed" and job.get("error") == llm_mod.CARD_FULL
      and "cudaMalloc failed: out of memory" in server_log,
      f"before the fix: the project fails at the first load, as on the 12 GB card ({job['state']}: {job.get('error')})")
check(overlaps(work, load), "before the fix: a lettering worker was on the card during the load")
finish(jobs, model_)
jobs_mod.CARD_FULL_WAITS = waits

# 2b. with the turns: the same project is done; no lettering worker was ever on the card during a load
jobs, model_, card = setup("fixed")
jid, job = run_project(jobs)
work, load = spans(card)
check(job["state"] == "done", f"with the turns: the project is done ({job['state']}: {(job.get('error') or '')[:90]})")
check(len(load) >= 1 and all(e["ev"] != "oom" for e in fake_card.read_events(card)), f"the model loaded ({len(load)} load(s), no oom)")
check(len(work) >= 2 and not overlaps(work, load), f"no lettering worker during a load ({len(work)} workers, {len(load)} loads)")
check(any(w[0] > load[0][1] for w in work), "the lettering still runs next to the loaded model (after its load)")
check(not any(d.get("state") == "waiting" for _, ev, d in states if ev == "project"),
      "the empty first page's lettering held for the load: the translation never waited for it")

# 2c. a lettering request (💾 Apply) that comes while the model loads waits for the load's end
model_.stop()
os.environ.update({"FAKE_CARD_WAIT_SIDE": "0", "FAKE_CARD_LOAD": "2.0"})
before = len(fake_card.read_events(card))
up = bg(lambda: jobs._model_up(jid))
check(wait_for(lambda: model_.loading, 10, 0.01), "a load runs")
pages = jobs.pages(jid)
t_ask = time.time()
apply_err = []


def apply_page():   # the 💾 Apply path's lettering (jobs._relayer -> _worker typeset), from a request thread
    try:
        jobs._worker(jid, "typeset", [pages[1]], "lettering")
    except Exception as e:
        apply_err.append(e)


th = bg(apply_page)
up.join(30)
th.join(30)
check(not apply_err, f"the lettering request ran ({apply_err[:1]})")
ev = fake_card.read_events(card)[before:]
t_loaded = next((e["t"] for e in ev if e["who"] == "llm" and e["ev"] == "loaded"), None)
t_start = next((e["t"] for e in ev if e["who"] == "typeset" and e["ev"] == "start"), None)
check(t_loaded and t_start and t_start >= t_loaded > t_ask,
      f"the lettering asked during the load started after it ({(t_start or 0) - (t_loaded or 0):+.2f} s)")
check(model_.running() and not any(e["ev"] == "oom" for e in ev), "the model is loaded, nothing failed")

# 2e. the other way round: a load asked while a lettering worker is on the card waits for it ("waiting"), then loads
model_.stop()
os.environ.update({"FAKE_CARD_SIDE_S": "1.5", "FAKE_CARD_LOAD": "1.0"})
before, n_states = len(fake_card.read_events(card)), len(states)
apply_err.clear()
th = bg(apply_page)
check(wait_for(lambda: jobs.gate.sides == 1, 10, 0.01), "a lettering worker is on the card")
up = bg(lambda: jobs._model_up(jid))
up.join(30)
th.join(30)
ev = fake_card.read_events(card)[before:]
t_end = next((e["t"] for e in ev if e["who"] == "typeset" and e["ev"] == "end"), None)
t_alloc = next((e["t"] for e in ev if e["who"] == "llm" and e["ev"] == "alloc"), None)
check(not apply_err and t_end and t_alloc and t_alloc >= t_end,
      f"the load began after the lettering worker had ended ({(t_alloc or 0) - (t_end or 0):+.2f} s)")
waits = [d.get("note") for _, e_, d in states[n_states:] if e_ == "project" and d.get("state") == "waiting"]
check(waits and waits[0] == "waiting: " + gpu.SIDE_WHY, f"meanwhile the project said why ({waits[:1]})")

# 2f. a text box drawn while the model is not loaded: a small box is looked at off the card, so the load its reading waits for
# goes ahead beside the look; a big box's look needs the card, and the load waits for it
hold = os.path.join(root, "box.hold")
os.environ["FAKE_BOX_HOLD"] = hold
for title, box, beside in (("small", [420, 700, 700, 800], True), ("big", [60, 700, 760, 800], False)):
    model_.stop()
    n_states, state0 = len(states), jobs.read(jid)["state"]
    open(hold, "w").close()   # (the look does not end before this file is gone)
    got = {}
    ahead = bg(lambda: jobs.box_ahead(jid, pages[1], box))
    check(wait_for(lambda: jobs.ahead is not None and jobs.ahead.req["box"] == box and jobs.ahead.proc is not None, 10, 0.01), f"a {title} box is looked at, the model not loaded")
    check(jobs.gate.sides == (0 if beside else 1), f"… {'off' if beside else 'on'} the card ({jobs.gate.sides})")
    th = bg(lambda: got.update(jobs.addbox(jid, pages[1], box, dry=True, only="src")))
    if beside:
        th.join(30)
        check("src" in got and os.path.exists(hold), f"… the model loads and reads it while the look goes on ({got})")
        os.remove(hold)
    else:
        time.sleep(1.5)
        check(not got and not model_.running(), "… the model waits for the look")
        os.remove(hold)
        th.join(30)
        check("src" in got, f"… then it loads and reads ({got})")
    ahead.join(30)
    said = [d.get("state") for _, e_, d in states[n_states:] if e_ == "project"]
    check(not said and jobs.read(jid)["state"] == state0, f"… the project never says that it is at work: Add, Apply and Undo stay open ({said})")
os.environ.pop("FAKE_BOX_HOLD")
check(model_.running() and not any(e["ev"] == "oom" for e in ev), "loaded, nothing failed")

# 2g. a preview that waited for the card (another program has it) and then failed: no run writes the project's end, so the state
# from before the wait comes back
model_.stop()
n_states = len(states)


def taken_then_broken():
    if len(states) == n_states:
        raise llm_mod.Busy("made-up: another program has the card", wait=True)
    raise RuntimeError("made-up: the load failed")


model_.ensure = taken_then_broken
try:
    jobs.addbox(jid, pages[1], [420, 700, 700, 801], dry=True, only="src")
    check(False, "a preview whose load fails says so")
except RuntimeError as e:
    said = [d.get("state") for _, e_, d in states[n_states:] if e_ == "project"]
    check("load failed" in str(e) and said == ["waiting", state0] and jobs.read(jid)["state"] == state0, f"a preview that waited and failed: the project is as it was ({said}, {e})")
finally:
    del model_.ensure
finish(jobs, model_)

# 2d. hosted (not exclusive, a card for everything at once): the worker and the load still run together, no new wait
jobs, model_, card = setup("hosted", exclusive=False, FAKE_CARD_MB="48000", FAKE_CARD_WAIT_SIDE="3", FAKE_CARD_LOAD="1.5")
check(jobs._load_wait() is None, "not exclusive: a load never waits for the lettering")
jid, job = run_project(jobs)
work, load = spans(card)
check(job["state"] == "done", f"hosted: the project is done ({job['state']}: {(job.get('error') or '')[:90]})")
check(overlaps(work, load), "hosted: the lettering worker ran during the load, as before (no new wait)")
finish(jobs, model_)

for k in list(CARD_ENV) + ["FAKE_CARD"]:
    os.environ.pop(k, None)
check.done()
