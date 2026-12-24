# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ gpu.letter_workers: the lettering next to the translation with SEVERAL kept workers side by side (jobs._Letterer on a
card that is not exclusive, _LetterProc). The setting (default 1 = one kept worker, as before; 1 … 16);
the dealing rule with stand-in workers (a new worker only while every started one has a page in hand, never more than
the setting, a free worker takes the next page, a worker that ended is not replaced, no worker left = runs of their own);
then real processes that never answer (a page over the limit is logged by name; the end stays under close()'s wait, a
worker ignoring SIGTERM included); then the whole chain with the stand-ins of tests/test_letterer_keep.py
(tests/fake_worker, tests/fake_llm): every page lettered once, by more than one process, told at its end too;
a page failing or a worker ending; an exclusive card ignores the setting. No model, no GPU.
Usage: <python> tests/test_letterer_side.py"""
import contextlib
import os
import signal
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import config  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD",
          "FAKE_WORKER_SERVE_FAIL", "FAKE_WORKER_DIE_PAGE", "TRANSAPP_GPU_LETTER_WORKERS"):
    os.environ.pop(k, None)

# ---- the setting: default 1 (one kept worker, as before); 1 … 16; a bad value: 1
check(config.DEFAULTS["gpu"]["letter_workers"] == 1, "gpu.letter_workers defaults to 1 (off: one kept worker)")
# the variable reaches the setting through the config (TRANSAPP_<SECTION>_<KEY>)
os.environ["TRANSAPP_GPU_LETTER_WORKERS"] = "2"
try:
    _cfg = config.load(os.path.join(tmp_root("letter_side_cfg_"), "none.toml"), secrets=False)
finally:
    os.environ.pop("TRANSAPP_GPU_LETTER_WORKERS", None)
check(_cfg["gpu"]["letter_workers"] == 2 and Jobs.letter_workers(type("C", (), {"cfg": _cfg})()) == 2, "TRANSAPP_GPU_LETTER_WORKERS=2 reaches gpu.letter_workers (2) through the config")


class CfgOnly:
    letter_workers = Jobs.letter_workers

    def __init__(self, v):
        self.cfg = {"gpu": {"letter_workers": v}}


for v, want in ((None, 1), (0, 1), (-2, 1), ("x", 1), ([], 1), (1, 1), (3, 3), ("4", 4), (16, 16), (99, 16)):
    check(CfgOnly(v).letter_workers() == want, f"letter_workers {v!r} -> {want} ({CfgOnly(v).letter_workers()})")
check(Jobs.letter_workers(type("C", (), {"cfg": {}})()) == 1, "no [gpu] section: 1")


# ---- the dealing rule, with stand-in workers (no process): each page waits for its own release
class Stub:
    """A kept worker as _Letterer sees it: erase(page) letters the page (blocks until the test releases it)."""
    made, dead = [], set()

    def __init__(self, jobs, jid):
        self.broken, self.pages, self.ended, self.proc = False, [], False, None
        Stub.made.append(self)

    def erase(self, page, over, limit):
        self.pages.append(page)
        GO.setdefault(page, threading.Event()).wait(10)
        if page in Stub.dead:
            self.broken = True
            return False
        return True

    def end(self, stopped):
        self.ended = True

    def kill(self):
        self.broken = True

    def stop(self):
        self.broken = True


GO = {}


class StubGate:
    exclusive = False


class StubJobs:
    def __init__(self, n):
        self.gate, self.n, self.stop_ids, self.logs, self.runs = StubGate(), n, set(), [], []

    def letter_workers(self):
        return self.n

    def _load_ahead(self):
        return False

    def log(self, s):
        self.logs.append(s)

    def notify(self, e, d):
        pass

    def _side_turn(self):
        return contextlib.nullcontext()

    def _worker_cmd(self, jid, cmd, pages):   # a run of its own (no kept worker left): recorded, does nothing
        self.runs.append(list(pages))
        return [sys.executable, "-c", "pass"]

    def _worker_env(self):
        return dict(os.environ)


def taken(page):
    return any(page in w.pages for w in Stub.made)


real_proc = jobs_mod._LetterProc
jobs_mod._LetterProc = Stub
try:
    sj = StubJobs(3)
    L = jobs_mod._Letterer(sj, "p1")
    check(L.keep and L.slots == 3, "a card that is not exclusive, letter_workers 3: three slots")
    L.add("001")
    check(wait_for(lambda: taken("001"), 5) and len(Stub.made) == 1, "the first page: one worker")
    L.add("002")
    check(wait_for(lambda: taken("002"), 5) and len(Stub.made) == 2,
          f"a page while the only worker has one in hand: a second worker ({len(Stub.made)})")
    GO.setdefault("001", threading.Event()).set()
    check(wait_for(lambda: L.side_idle == 1, 5), "the first worker is free again")
    L.add("003")
    check(wait_for(lambda: taken("003"), 5) and len(Stub.made) == 2 and "003" in Stub.made[0].pages,
          "a page while a worker is free: that worker takes it, no new worker")
    L.add("004")
    L.add("005")
    check(wait_for(lambda: taken("004"), 5) and len(Stub.made) == 3, "every worker busy: a third (the setting's last)")
    time.sleep(0.3)
    check(len(Stub.made) == 3 and not taken("005"), "never more than the setting: the fifth page waits")
    for p in ("002", "003", "004", "005"):
        GO.setdefault(p, threading.Event()).set()
    L.close()
    check(sorted(p for w in Stub.made for p in w.pages) == ["001", "002", "003", "004", "005"] and L.side_done == 5,
          f"every page lettered once ({[w.pages for w in Stub.made]}, {L.side_done})")
    check(all(w.ended for w in Stub.made) and not sj.runs, "each worker ended at the close; no run of its own")
    check(any("5 pages lettered next to the translation (3 of 3 workers)" in s for s in sj.logs), f"one log line ({sj.logs})")

    # a worker that ends (a crash on its page) is not replaced; the others take what is left
    Stub.made, GO = [], {}
    Stub.dead = {"x1"}
    sj = StubJobs(2)
    L = jobs_mod._Letterer(sj, "p2")
    L.add("x1")
    check(wait_for(lambda: taken("x1"), 5), "(x1 taken)")
    L.add("x2")
    check(wait_for(lambda: taken("x2"), 5) and len(Stub.made) == 2, "(x2 to a second worker)")
    GO["x1"].set()   # the first worker ends on it
    check(wait_for(lambda: L.side_live == 1, 5), "the first worker ended")
    L.add("x3")
    L.add("x4")
    time.sleep(0.3)
    check(len(Stub.made) == 2, "…it is not replaced (two started, the setting's two)")
    for p in ("x2", "x3", "x4"):
        GO.setdefault(p, threading.Event()).set()
    L.close()
    check(Stub.made[1].pages == ["x2", "x3", "x4"] and not sj.runs and L.side_done == 3,
          f"the other worker took the rest ({Stub.made[1].pages}, runs {sj.runs})")

    # no worker left: the pages still waiting and every later one go to runs of their own, as with one kept worker
    Stub.made, GO = [], {}
    Stub.dead = {"y1", "y2"}
    sj = StubJobs(2)
    L = jobs_mod._Letterer(sj, "p3")
    L.add("y1")
    check(wait_for(lambda: taken("y1"), 5), "(y1 taken)")
    L.add("y2")
    check(wait_for(lambda: taken("y2"), 5) and len(Stub.made) == 2, "(y2 to a second worker)")
    L.add("y3")
    check(wait_for(lambda: L.side == ["y3"], 5), "(y3 waits for a worker)")
    GO["y1"].set()
    GO["y2"].set()
    check(wait_for(lambda: L.broken and L.side_live == 0, 5), "both workers started ended: broken")
    check(wait_for(lambda: sj.runs == [["y3"]], 5), f"…the page that waited goes to a run of its own ({sj.runs})")
    L.add("y4")
    check(wait_for(lambda: sj.runs == [["y3"], ["y4"]], 5), f"…and the next page too ({sj.runs})")
    L.close()
    check(len(Stub.made) == 2 and not L.side, "…and no new kept worker")

    # a Stop: the pages waiting are dropped, nothing goes to a run of its own
    Stub.made, GO = [], {}
    Stub.dead = {"z1"}
    sj = StubJobs(2)
    L = jobs_mod._Letterer(sj, "p4")
    L.add("z1")
    check(wait_for(lambda: taken("z1"), 5), "(z1 taken)")
    L.add("z2")
    check(wait_for(lambda: taken("z2"), 5), "(z2 taken)")
    Stub.dead = {"z1", "z2"}
    L.add("z3")
    check(wait_for(lambda: L.side == ["z3"], 5), "(z3 waits for a worker)")
    sj.stop_ids.add("p4")
    GO["z1"].set()
    GO["z2"].set()
    check(wait_for(lambda: L.side_live == 0, 5), "(both ended)")
    L.close()
    check(not sj.runs, f"a Stop: no run of its own for the pages left ({sj.runs})")
finally:
    jobs_mod._LetterProc = real_proc
    Stub.dead = set()

# ---- real worker processes that never answer: a page over the limit is named in the log;
# the end of the lettering stays under close()'s wait, a worker that ignores SIGTERM included
Letterer = jobs_mod._Letterer
budget = all(hasattr(Letterer, k) for k in ("END_WAIT", "END_KILL", "END_JOIN", "CLOSE_WAIT"))
check(budget and Letterer.END_WAIT + Letterer.END_KILL + Letterer.END_JOIN < Letterer.CLOSE_WAIT,
      "the end's budget (END_WAIT + END_KILL + END_JOIN) is under close()'s CLOSE_WAIT, however many workers"
      + (f" ({Letterer.END_WAIT:g} + {Letterer.END_KILL:g} + {Letterer.END_JOIN:g} < {Letterer.CLOSE_WAIT:g} s)"
         if budget else " (no such budget)"))
HANG = "import sys, time\nsys.stdin.readline()\ntime.sleep(60)\n"
DEAF = "import signal, sys, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nsys.stdin.readline()\ntime.sleep(60)\n"


class ProcJobs(StubJobs):
    """StubJobs whose kept workers are real processes running `code` (they read their first page and never answer)."""

    def __init__(self, n, code, root):
        super().__init__(n)
        self.code, self.root = code, root

    def _worker_cmd(self, jid, cmd, pages):
        if pages == ["-"]:
            return [sys.executable, "-c", self.code]
        return super()._worker_cmd(jid, cmd, pages)

    def path(self, jid, *parts):
        return os.path.join(self.root, jid, *parts)


side_root = tmp_root("letter_side_procs_")
for page, pic in (("h1", False), ("h2", True)):
    pj = ProcJobs(2, HANG, side_root)
    if pic:   # (the worker wrote the page's picture before it was ended)
        os.makedirs(pj.path("q", "out"), exist_ok=True)
        open(pj.path("q", "out", page + ".png"), "wb").close()
    L = Letterer(pj, "q")
    L.LIMIT = 1.0
    L.add(page)
    check(wait_for(lambda: any(f"page {page}:" in s for s in pj.logs), 10), f"a page over the limit is logged ({pj.logs})")
    line = next((s for s in pj.logs if f"page {page}:" in s), "")
    want = ("after the page's picture was written (its records may be missing)" if pic
            else "(lettered after the translation)")
    check("lettering next to the translation took over 1 s; its worker was ended" in line and want in line,
          f"…naming the page, and whether its picture was there ({line})")
    L.close()
    check(all(w.proc.poll() is not None for w in L.side_procs), "…its worker ended")

if budget:   # (without the budget the end waits its old 590 s: not run then, the check above has failed already)
    pj = ProcJobs(2, DEAF, side_root)
    L = Letterer(pj, "r")
    L.END_WAIT, L.END_KILL, L.END_JOIN = 2.0, 1.0, 3.0
    L.add("d1")
    check(wait_for(lambda: L.side_procs and L.side_procs[0].asked == 1, 10), "(a worker that ignores SIGTERM has a page)")
    t0 = time.time()
    L.close()
    took = time.time() - t0
    procs = [w.proc for w in L.side_procs]
    check(not L.th.is_alive() and took < L.END_WAIT + L.END_KILL + L.END_JOIN + 1,
          f"the end stays in its budget with a worker that ignores SIGTERM: close() returned in {took:.1f} s, its thread over")
    check(procs and all(p.poll() == -signal.SIGKILL for p in procs),
          f"…that worker killed after its END_KILL (SIGTERM ignored: -9) ({[p.returncode for p in procs]})")

# ---- the whole chain (tests/fake_worker in `typeset <project> -`, answers {"lettered": page})
fake = FakeLLM().start()


def make(name, exclusive, n):
    root = tmp_root("letterer_side_" + name + "_")
    cfg = make_cfg(root, fake.url, gpu={"exclusive": exclusive, "letter_workers": n})
    events, logs = [], []
    gate = Gate(cfg)

    def on(e, d):   # (each event with whether the page it names had its picture then: a start has none, an end has it)
        pic = None
        if e == "project" and d.get("lettered") and d.get("id"):
            pic = os.path.isfile(jobs.path(d["id"], "out", str(d["lettered"]) + ".png"))
        events.append((e, d, pic))

    jobs = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, on)
    jobs.poll = 0.1
    jobs.log = lambda s: logs.append(s)
    return jobs, events, logs


def run(jobs, name, n=6):
    jid = jobs.create(name, [], [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)],
                      {"src": "ja", "dst": "ko"})
    ok = wait_for(lambda: jobs.read(jid)["state"] in ("done", "error"), 90)
    return jid, ok and jobs.read(jid)["state"] == "done"


def typeset_calls(jobs, jid):
    return [l["pages"] for l in worker_log(jobs.path(jid)) if l.get("cmd") == "typeset"]


def served(jobs, jid):
    return [(l["page"], l.get("pid")) for l in worker_log(jobs.path(jid)) if l.get("cmd") == "typeset-"]


def all_out(jobs, jid):
    return all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in jobs.pages(jid))


js, evs, lgs = make("three", False, 3)
os.environ["FAKE_WORKER_DELAY"] = "0.3"   # (a page takes a while, so the next ones come while it is lettered)
ja, ok = run(js, "three")
names = js.pages(ja)
calls, sv = typeset_calls(js, ja), served(js, ja)
check(ok and all_out(js, ja), "letter_workers 3: the project is done, every page lettered")
check(sorted(p for p, _ in sv) == names, f"…each page lettered once, by a kept worker ({sv})")
kept = [c for c in calls if c == ["-"]]
check(2 <= len(kept) <= 3 and len(kept) == len(calls), f"…by 2 or 3 kept workers, no run of its own ({calls})")
check(len({pid for _, pid in sv}) == len(kept), f"…each a process of its own ({sorted({pid for _, pid in sv})})")
told = [(d.get("lettered"), pic) for e, d, pic in evs if e == "project" and d.get("id") == ja and d.get("lettered")]
# (the stand-in worker says its stage line after the page is written, the real one at the page's start: twice here
# means the end is told too, its `lettered` answer)
check(sorted(p for p, _ in told) == sorted(names + names),
      f"each lettered page is told twice while translating: its stage line and its end ({told})")
check(all([q for q in told if q[0] == p][-1] == (p, True) for p in names),
      "…the last time with its picture written (the hosted push goes on it)")
check(any(f"{len(names)} pages lettered next to the translation ({len(kept)} of 3 workers)" in s for s in lgs),
      f"one log line: pages, workers ({[s for s in lgs if 'next to the translation' in s]})")

# a page one kept worker fails on: the others go on; the 🔤 stage after the translation letters it
os.environ["FAKE_WORKER_SERVE_FAIL"] = "typeset:003"
jb, ok = run(js, "fail1")
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
calls = typeset_calls(js, jb)
check(ok and all_out(js, jb), "a page failing in a kept worker: the project is done, every page lettered")
check(["003"] in calls and all(c == ["-"] for c in calls if c != ["003"]),
      f"…that page lettered after the translation in a run of its own ({calls})")
check(any("page 003" in s and "lettering next to the translation failed (RuntimeError)" in s for s in lgs),
      "…one log line with the page and the fault's kind")

# a kept worker ends (a crash at a page): the others letter the rest; the page it died on is lettered after
os.environ["FAKE_WORKER_DIE_PAGE"] = "typeset:003"
jc, ok = run(js, "die")
os.environ.pop("FAKE_WORKER_DIE_PAGE")
calls = typeset_calls(js, jc)
check(ok and all_out(js, jc), f"a kept worker crashing: the project is done, every page lettered ({calls})")
check(len([c for c in calls if c == ["-"]]) <= 3, "…never more kept workers than the setting")

# an exclusive card: the setting is not used (a worker per run, page names on the command line)
jx, _e, _l = make("excl", True, 3)
jd, ok = run(jx, "excl")
calls = typeset_calls(jx, jd)
check(ok and all_out(jx, jd) and calls and ["-"] not in calls, f"exclusive card: workers per run, as before ({calls})")
os.environ["FAKE_WORKER_DELAY"] = "0"

js.shutdown()
jx.shutdown()
fake.stop()
check.done()
