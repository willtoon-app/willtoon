# SPDX-License-Identifier: AGPL-3.0-only
"""gpu.page_slots: a stage's pages in several worker processes side by side (Jobs._page_groups, Jobs._workers).
How the pages are dealt out (fewer pages than slots, one page, the text finder's one process), a project run to done
with the same files as with one process, the progress over all processes, a Stop, a process that fails while the
others work, a shutdown. With the stand-ins (tests/fake_worker, tests/fake_llm): no model, no GPU.
Usage: <python> tests/test_page_slots.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _Procs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
fake = FakeLLM().start()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)


def make(slots, name):
    root = tmp_root("page_slots_" + name + "_")
    cfg = make_cfg(root, fake.url, gpu={"page_slots": slots})
    events = []
    gate = Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: events.append((e, d)))
    jobs.poll = 0.1
    return jobs, events


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def by_cmd(jobs, jid, cmd):
    return [l["pages"] for l in worker_log(jobs.path(jid)) if l["cmd"] == cmd]


# ---- how the pages are dealt out
jobs1, _ = make(1, "one")
jobs4, ev4 = make(4, "four")
p9 = [f"{i:03d}" for i in range(1, 10)]
check(jobs1.page_slots() == 1 and jobs4.page_slots() == 4, "gpu.page_slots read (default 1)")
check(jobs1._page_groups("detect", p9) == [p9], "1 slot: one process with every page, in order")
g = jobs4._page_groups("detect", p9)
check(g == [["001", "005", "009"], ["002", "006"], ["003", "007"], ["004", "008"]], f"4 slots, 9 pages: dealt in turn ({g})")
check(jobs4._page_groups("inpaint", p9[:2]) == [["001"], ["002"]], "2 pages, 4 slots: two processes with a page each")
check(jobs4._page_groups("typeset", p9[:1]) == [["001"]], "1 page, 4 slots: one process")
check(jobs4._page_groups("detect", p9[:4]) == [["001"], ["002"], ["003"], ["004"]], "4 pages, 4 slots: a page each")
check(jobs4._page_groups("detect", p9[:5]) == [["001", "005"], ["002"], ["003"], ["004"]], "5 pages, 4 slots")
check(jobs4._page_groups("finder", p9) == [p9], "the text finder: always one process (its slots are in its server)")
check(sorted(sum(g, [])) == p9 and all(g), "every page in exactly one process, no empty process")
for bad, want in (("x", 1), (0, 1), (-3, 1), (None, 1), ("3", 3), (99, 16), (2.0, 2)):
    jobs1.cfg["gpu"]["page_slots"] = bad
    check(jobs1.page_slots() == want, f"gpu.page_slots = {bad!r}: {want}")
jobs1.cfg["gpu"]["page_slots"] = 1

# ---- _Procs: one entry of Jobs.procs for several processes


class P:
    def __init__(self, code):
        self.code, self.ended = code, 0

    def poll(self):
        return self.code

    def terminate(self):
        self.ended += 1
        self.code = -15


grp = _Procs()
grp.procs = [P(0), P(None), P(1)]
check(grp.poll() is None, "poll: None while one of them runs")
grp.terminate()
check([p.ended for p in grp.procs] == [0, 1, 0], "terminate: only the ones still running")
check(grp.poll() == -15, "poll: all ended, a failure code when one failed")
grp.procs = [P(0), P(0)]
check(grp.poll() == 0, "poll: 0 when all ended well")


def state(jobs, jid):
    return jobs.read(jid)["state"]


def until(jobs, jid, states, t=40):
    return wait_for(lambda: state(jobs, jid) in states, t)


# ---- a project run to done with 4 slots: the same files as with 1 slot, the pages dealt over the processes
ja = jobs1.create("one", [], pages_of(6), {"src": "ja", "dst": "ko"})
jb = jobs4.create("four", [], pages_of(6), {"src": "ja", "dst": "ko"})
check(until(jobs1, ja, ("done",)) and until(jobs4, jb, ("done",)), "both projects run to done")
names = jobs4.pages(jb)
check(by_cmd(jobs1, ja, "detect") == [names] and by_cmd(jobs1, ja, "inpaint") == [names],
      "1 slot: one detect and one inpaint process with every page")
for cmd in ("detect", "inpaint"):
    got = by_cmd(jobs4, jb, cmd)
    check(sorted(got) == [["001", "005"], ["002", "006"], ["003"], ["004"]], f"4 slots: four {cmd} processes, pages dealt ({got})")
same = True
for sub, ext in (("layout", ".json"), ("trans", ".json"), ("clean", ".png"), ("out", ".png")):
    for p in names:
        a, b = jobs1.path(ja, sub, p + ext), jobs4.path(jb, sub, p + ext)
        if not (os.path.isfile(a) and os.path.isfile(b)):
            same = False
        elif ext == ".json" and sub == "layout" and json.load(open(a, encoding="utf-8")) != json.load(open(b, encoding="utf-8")):
            same = False
check(same, "every page has its layout, translation, erased and lettered file, the layouts equal to the 1-slot run's")
steps = [d["progress"] for e, d in ev4 if e == "project" and d.get("id") == jb and d.get("state") == "reading"
         and isinstance(d.get("progress"), dict)]
check(steps and all(isinstance(s["step"], int) and 0 <= s["step"] <= 6 and s["of"] == 6 for s in steps),
      f"reading progress: steps within 0 … 6 of 6 over all processes ({steps[:8]})")
check(any(s["step"] == 6 for s in steps), "…and it reaches the last page")
check(set(jobs4.read(jb)["timings"]) >= {"read", "erase", "translate", "total"}, "timings as always")
check(jobs4.procs == {} and jobs4.current is None, "no process entry left after the run")

# ---- fewer pages than slots; one page
jc = jobs4.create("two", [], pages_of(2), {"src": "ja", "dst": "ko"})
jd = jobs4.create("single", [], pages_of(1), {"src": "ja", "dst": "ko"})
check(until(jobs4, jc, ("done",)) and until(jobs4, jd, ("done",)), "2 pages and 1 page with 4 slots: done")
check(sorted(by_cmd(jobs4, jc, "detect")) == [["001"], ["002"]], "2 pages: two processes")
check(by_cmd(jobs4, jd, "detect") == [["001"]] and by_cmd(jobs4, jd, "inpaint") == [["001"]], "1 page: one process")

# ---- a Stop ends every process; the resume finishes the project
os.environ["FAKE_WORKER_DELAY"] = "0.6"
je = jobs4.create("stop", [], pages_of(8), {"src": "ja", "dst": "ko"})
check(wait_for(lambda: state(jobs4, je) == "reading" and isinstance(jobs4.procs.get(je), _Procs), 10), "reading, four processes")
grp = jobs4.procs.get(je)
jobs4.stop(je)
check(until(jobs4, je, ("stopped",), 10), "stop: stopped")
check(grp is not None and wait_for(lambda: grp.poll() is not None, 10), "every process has ended")
check(not all(os.path.isfile(jobs4.path(je, "layout", p + ".json")) for p in jobs4.pages(je)), "…before the last pages")
check(jobs4.current is None and jobs4.gate.holder is None and je not in jobs4.procs, "queue, gate and process table free")
os.environ["FAKE_WORKER_DELAY"] = "0"
jobs4.resume(je)
check(until(jobs4, je, ("done",)), "resume: runs to done")
check(all(os.path.isfile(jobs4.path(je, "out", p + ".png")) for p in jobs4.pages(je)), "every page lettered")

# ---- one process fails while the others work, a fault of working side by side (the card's memory, say): the others
# are ended and the pages not finished go on in ONE process, as without slots; the project ends well
os.environ["FAKE_WORKER_DELAY"] = "0.3"
os.environ["FAKE_WORKER_FAIL_ONCE"] = "detect:010"   # the third page of the second process, the first time only
logs4 = []
jobs4.log = lambda *a, **k: logs4.append(" ".join(str(x) for x in a))
jt = jobs4.create("fail once", [], pages_of(12), {"src": "ja", "dst": "ko"})
check(until(jobs4, jt, ("done",), 40), f"a process failed once: the project is done all the same ({state(jobs4, jt)})")
calls = by_cmd(jobs4, jt, "detect")
check(len(calls) == 5 and sorted(map(len, calls[:4])) == [3, 3, 3, 3], f"four processes, then one more ({calls})")
check("010" in calls[4] and calls[4] == sorted(calls[4]) and "002" not in calls[4] and len(calls[4]) < 12,
      f"the one process got the pages not finished, in order, not the ones surely finished ({calls[4]})")
check(all(os.path.isfile(jobs4.path(jt, "out", p + ".png")) for p in jobs4.pages(jt)), "every page read and lettered")
check(not jobs4.read(jt).get("error"), "no error on the project")
told = [l for l in logs4 if "go on in one process" in l]
check(len(told) == 1 and "process 2 of 4 failed" in told[0] and "failed once on page 010" in told[0],
      f"one log line says which process failed and why ({told[:1]})")
check(told and told[0].index("go on in one process") < told[0].index("failed once on page 010") and
      told[0].index("go on in one process") < 120,
      "…the fallback named first, near the start of the line, the worker's error after it")
os.environ.pop("FAKE_WORKER_FAIL_ONCE")

# ---- a page that fails by itself fails again in the one process: the stage fails with its error, as with one slot;
# the pages finished until then stay; the next run reads only what is missing
os.environ["FAKE_WORKER_FAIL_PAGE"] = "detect:006"   # the second page of the second process
jf = jobs4.create("fail", [], pages_of(8), {"src": "ja", "dst": "ko"})
check(until(jobs4, jf, ("failed",), 30), "a page that always fails: the project has failed")
jo = jobs4.read(jf)
check("failed on page 006" in (jo.get("error") or ""), f"the error is the page's own ({jo.get('error')!r})")
done_pages = [p for p in jobs4.pages(jf) if os.path.isfile(jobs4.path(jf, "layout", p + ".json"))]
check("006" not in done_pages, "the page it failed on was not read")
check(set(done_pages) >= {"001", "002", "003", "004"}, f"the pages finished before the failure stay ({done_pages})")
grp_f = [l for l in by_cmd(jobs4, jf, "detect")]
check(len(grp_f) == 5 and "006" in grp_f[4] and not os.path.isfile(jobs4.path(jf, "clean", "001.png")),
      f"four processes, then one for the pages left; no later stage started ({grp_f})")
check(jf not in jobs4.procs and jobs4.current is None, "no process entry left")
os.environ.pop("FAKE_WORKER_FAIL_PAGE")
os.environ["FAKE_WORKER_DELAY"] = "0"
n_before = len(by_cmd(jobs4, jf, "detect"))
jobs4.resume(jf)
check(until(jobs4, jf, ("done",)), "run again without the fault: done")
again = by_cmd(jobs4, jf, "detect")[n_before:]
check(sorted(sum(again, [])) == sorted(set(jobs4.pages(jf)) - set(done_pages)),
      f"the second run read only the pages still missing ({again})")

# ---- every process fails at its start (a broken install): one error, no hang
os.environ["FAKE_WORKER_FAIL"] = "inpaint"
jg = jobs4.create("fail all", [], pages_of(5), {"src": "ja", "dst": "ko"})
check(until(jobs4, jg, ("failed",), 20), "all processes of a stage fail: the project has failed")
check("fake inpaint failed on purpose" in (jobs4.read(jg).get("error") or ""), "the worker's own error line")
check(len(by_cmd(jobs4, jg, "inpaint")) >= 2 and by_cmd(jobs4, jg, "inpaint")[-1] == jobs4.pages(jg),
      f"…after the one process for all its pages failed the same way ({by_cmd(jobs4, jg, 'inpaint')})")
os.environ.pop("FAKE_WORKER_FAIL")

# ---- shutdown while several processes run
os.environ["FAKE_WORKER_DELAY"] = "0.6"
jh = jobs4.create("shutdown", [], pages_of(8), {"src": "ja", "dst": "ko"})
check(wait_for(lambda: isinstance(jobs4.procs.get(jh), _Procs), 10), "running in four processes")
grp = jobs4.procs.get(jh)
jobs4.shutdown(timeout=15)
check(grp is not None and wait_for(lambda: grp.poll() is not None, 10), "shutdown: every process ended")
os.environ["FAKE_WORKER_DELAY"] = "0"

jobs1.shutdown()
fake.stop()
check.done()
