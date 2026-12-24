# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ The pages' FIRST erase runs BESIDE the translation (jobs._FirstErase, a card that is not exclusive, with the
artwork lines' planner: hosted) instead of in a stage before it: as many kept-open erase workers as the stage had
processes (`inpaint <project> -`, each page asked as a first erase: "<page>\\tfirst"), and a translated page goes on
(erased again where the translation letters a piece the erase kept, its lines planned, lettered) once its erase is
there too. The erase is the stage's own: the worker takes no keep choice from the page's translation file, which may
be written while it erases. A page a worker fails on, a worker that ends or does not start, a Stop, an erase that
takes too long: the stage after the translation takes the page, as before. A page that has a translation (a run
stopped and continued), an exclusive card, one request slot, the planner off, a project no page of which the model
translates: the stage before the translation, as before. With the stand-ins (tests/fake_worker, tests/fake_llm): no
model, no GPU. (The real erase with `first`: tests/test_worker_erase.py.)
Usage: <python> tests/test_erase_first.py"""
import contextlib
import io
import json
import os
import re
import sys
import threading
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

ART_MARK = "You are the letterer of a translated comic page"
ENV = ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD",
       "FAKE_WORKER_SERVE_FAIL", "FAKE_WORKER_SERVE_FAIL_LATE", "FAKE_WORKER_DIE_PAGE", "FAKE_WORKER_REPORTS")
check = Check()
for k in ENV:
    os.environ.pop(k, None)


def texts_of(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return [c]
    return [p.get("text", "") for p in c or [] if p.get("type") == "text"]


def is_art(messages):
    return any(ART_MARK in t for m in messages for t in texts_of(m))


def good_answer(messages):
    """A planner answer made from the request's own PIECE data: one line across the box (as tests/test_art_plan.py)."""
    text = "\n".join(t for m in messages if m.get("role") == "user" for t in texts_of(m))
    piece = json.loads(re.findall(r"^PIECE (\{.*\})$", text, re.M)[-1])
    x1, y1, x2, y2 = piece["box"]
    guide = re.search(r"on 1 line \(.*?\): about ([\d.]+) x letter height wide", text)
    per = float(guide.group(1)) if guide else 0.6 * len(piece["translation"])
    h = round(min(0.8 * (x2 - x1) / per, 0.6 * (y2 - y1)), 1)
    return json.dumps({"plan": "one line across the box", "face": "sans_bold", "weight": 3, "italic": False,
                       "case": "as_is", "fill": "#000000", "outline": None, "shadow": None, "writing": "horizontal",
                       "lines": [piece["translation"]], "letter_height_px": h, "center": [(x1 + x2) / 2, (y1 + y2) / 2],
                       "angle_deg": 0, "align": "center", "tracking": 0, "bend": 0, "quad": None})


class SlotLLM(FakeLLM):
    """The stand-in model: planner requests get a good answer after `wait` seconds, the others theirs after
    `wait_other`; `peak` = the most requests it answered at the same moment."""

    def __init__(self):
        super().__init__()
        self.art, self.now, self.peak, self.wait, self.wait_other = [], 0, 0, 0.0, 0.0

    def reply_for(self, body):
        msgs = body.get("messages", [])
        art = is_art(msgs)
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
            if art:
                self.art.append(body)
        try:
            time.sleep(self.wait if art else self.wait_other)
            return good_answer(msgs) if art else super().reply_for(body)
        finally:
            with self.lock:
                self.now -= 1


def setup(name, exclusive=False, slots=4, page_slots=4, plan=True):
    root = tmp_root(f"erase_first_{name}_")
    fake = SlotLLM().start()
    fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
    fake.wait, fake.wait_other = 0.05, 0.05
    cfg = make_cfg(root, fake.url, features={"art_plan": plan}, llm={"parallel": slots},
                   gpu={"exclusive": exclusive, "page_slots": page_slots})
    cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")   # the app's shipped fonts (the planner's renderer draws with them)
    gate = Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate), gate)
    jobs.poll = 0.1
    logs = []
    jobs.log = logs.append
    return jobs, fake, logs, root


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def rb(path):
    with open(path, "rb") as f:
        return f.read()


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


OPTS = {"src": "ja", "dst": "en", "sfx": True}


def done(jobs, jid, timeout=180):
    return wait_for(lambda: jobs.read(jid)["state"] in ("done", "failed", "stopped", "error") and jobs.current != jid,
                    timeout) and jobs.read(jid)["state"] == "done"


def calls(jobs, jid, n=0, cmd=None):
    return [(x["cmd"], x.get("pages")) for x in worker_log(jobs.path(jid))[n:] if "pages" in x and (cmd is None or x["cmd"] == cmd)]


def firsts(jobs, jid, n=0):
    """The first erases the kept workers were asked for (their log records)."""
    return [x for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == "inpaint-" and x.get("mode") == "first"]


def agains(jobs, jid, n=0):
    """The pages erased again by the kept worker (a plain page line)."""
    return [x["page"] for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == "inpaint-" and not x.get("mode")]


def stage_pages(jobs, jid, n=0):
    """The pages an erase STAGE was called with (a worker process with page names), in the calls' order."""
    return [sorted(x[1]) for x in calls(jobs, jid, n, "inpaint") if x[1] != ["-"]]


def has(jobs, jid, *f):
    return os.path.isfile(jobs.path(jid, *f))


OK3 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}, "3": {"ink": 0}}}
OK2 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}}}
LEFT3 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}, "3": {"ink": None, "same": 0.8, "fault": "not_erased"}}}


def restage(jobs, jid, root, reports=None, low=()):
    """The project as its reading left it: every page's translation, erased page, erase report and picture taken away,
    so the next run erases each page for the FIRST time and translates it. `reports` = {page: [report, …]} the erases
    of a page write, its first erase first (the stand-in worker, FAKE_WORKER_REPORTS; a page without: no report);
    `low` = pages whose sound effect (piece 3) is an unsure one, kept by the erase's defaults. -> the worker log's
    length before the run."""
    for p in jobs.pages(jid):
        for f in (("trans", p + ".json"), ("out", p + ".png"), ("out", p + "_fit.json"), ("clean", p + ".json"),
                  ("clean", p + ".png"), ("fake_erase_n_" + p,)):
            if os.path.exists(jobs.path(jid, *f)):
                os.remove(jobs.path(jid, *f))
        lp = jobs.path(jid, "layout", p + ".json")
        lay = rj(lp)
        u3 = next(u for u in lay["units"] if u["id"] == 3)
        if bool(u3.get("low")) != (p in low):
            u3["low"] = p in low
            wj(lp, lay)
    rp = os.path.join(root, "reports.json")
    wj(rp, reports or {})
    os.environ["FAKE_WORKER_REPORTS"] = rp
    return len(worker_log(jobs.path(jid)))


made = []   # every kept erase worker of _FirstErase made in this test (to see its process end)
real_init = jobs_mod._EraseProc.__init__


def spy_init(self, *a, **kw):
    real_init(self, *a, **kw)
    made.append(self)


jobs_mod._EraseProc.__init__ = spy_init


def all_ended(ws, timeout=10):
    return wait_for(lambda: all(w.proc is None or w.proc.poll() is not None for w in ws), timeout) is not None


# ================================================================ a card that is not exclusive, 4 slots, the planner on
print("— a new project: its pages are erased beside the translation")
jobs, fake, logs, root = setup("shared")
check(jobs.gate.exclusive is False and jobs.llm_slots() == 4 and jobs.page_slots() == 4,
      "(the test card is not exclusive; 4 request slots, 4 page slots)")
os.environ["FAKE_WORKER_DELAY"] = "0.3"   # (an erase takes a moment: every worker has a page before the first ends)
jid = jobs.create("Made-up first", [], pages_of(6), dict(OPTS))
check(done(jobs, jid), "a new project with the planner runs to done")
os.environ.pop("FAKE_WORKER_DELAY")
names = jobs.pages(jid)
P1, P2, P3, P4, P5, P6 = names
f = firsts(jobs, jid)
check(calls(jobs, jid, 0, "inpaint") == [("inpaint", ["-"])] * 4,
      f"no erase stage: 4 kept erase workers (as many as the stage had processes), no worker called with page names "
      f"({calls(jobs, jid, 0, 'inpaint')})")
check(sorted(x["page"] for x in f) == names and not agains(jobs, jid),
      f"each page is erased once, as a first erase ({[x['page'] for x in f]})")
check(len({x["pid"] for x in f}) == 4, f"the pages are shared out among the 4 workers ({len({x['pid'] for x in f})} took pages)")
check([x["page"] for x in f][:4] == names[:4] or sorted(x["page"] for x in f[:4]) == names[:4],
      "the pages are taken in their order (the first four first)")
check(calls(jobs, jid, 0, "typeset") == [("typeset", ["-"])],
      f"every page is lettered beside the translation, by the kept lettering worker ({calls(jobs, jid, 0, 'typeset')})")
check(all(has(jobs, jid, "clean", p + ".png") and has(jobs, jid, "out", p + ".png") for p in names),
      "every page has its erased page and its picture")
t = jobs.read(jid).get("timings") or {}
check(not t.get("erase") and t.get("translate"), f"no erase stage in the run's timings ({t})")
check(any("6 of 6 pages erased next to the translation (4 workers" in ln for ln in logs), "the log says so, once")
check(jobs.gate.holder is None and jobs.read(jid).get("error") in (None, "") and jobs.current is None,
      "the gate is free, no error")
check(fake.peak <= 4 and all_ended(made), f"never more than 4 requests at the model (peak {fake.peak}); every erase worker has ended")
tr0 = {p: {k: (v.get("tr"), v.get("keep")) for k, v in rj(jobs.path(jid, "trans", p + ".json"))["units"].items()} for p in names}
fit0 = {p: rj(jobs.path(jid, "out", p + "_fit.json")) for p in names}
clean0 = {p: rb(jobs.path(jid, "clean", p + ".png")) for p in names}

# ---- the erase is slower than the translation: no page goes on before its erase is there
print("— a translated page waits for its erase")
hold = os.path.join(root, "hold")
open(hold, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold
n = restage(jobs, jid, root)
jobs.resume(jid)
over = wait_for(lambda: all(has(jobs, jid, "trans", p + ".json") for p in names), 60)
time.sleep(1.0)
mid = worker_log(jobs.path(jid))[n:]
check(over and not any(x.get("cmd") in ("typeset", "typeset-") for x in mid)
      and not any(has(jobs, jid, "out", p + ".png") for p in names),
      "the translation is over, every erase still in work: no page is lettered, none has a picture")
check(jobs.gate.holder == "vision:" + jid + ":first" and jobs.read(jid)["state"] == "translating" and jobs.current == jid,
      f"the erase workers hold the card's gate against other vision stages; the run waits for them ({jobs.gate.holder})")
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")
check(done(jobs, jid), "the erases end: done")
check(calls(jobs, jid, n, "inpaint") == [("inpaint", ["-"])] * 4 and sorted(x["page"] for x in firsts(jobs, jid, n)) == names
      and calls(jobs, jid, n, "typeset") == [("typeset", ["-"])]
      and all(has(jobs, jid, "out", p + ".png") for p in names),
      "every page was erased by the kept workers and went on from there: lettered by the kept lettering worker, no stage")
check(all(x["trans"] for x in firsts(jobs, jid, n)),
      "(each of these erases ran with the page's translation file already there: a first erase all the same)")

# ---- the pages D erases again: found from the first erase's report, in the same run
print("— pages erased again, in a run that erases them for the first time")
n = restage(jobs, jid, root, {P2: [OK2, OK3], P6: [LEFT3, OK2],
                              P3: [LEFT3, {"units": {"1": {"ink": 0}, "2": {"ink": None, "same": 0.9, "fault": "not_erased"}}},
                                   {"units": {"1": {"ink": 0}}}]}, low=(P2,))
warmed = []
real_warm = jobs_mod._Eraser.warm


def spy_warm(self):
    warmed.append(1)
    real_warm(self)


jobs_mod._Eraser.warm = spy_warm
logs.clear()
try:
    jobs.resume(jid)
    ok = done(jobs, jid)
finally:
    jobs_mod._Eraser.warm = real_warm
check(ok, "done")
tr = {p: rj(jobs.path(jid, "trans", p + ".json"))["units"] for p in names}
fit = {p: rj(jobs.path(jid, "out", p + "_fit.json")) for p in names}
check(sorted(x["page"] for x in firsts(jobs, jid, n)) == names and stage_pages(jobs, jid, n) == [],
      "every page's first erase ran beside the translation; no erase stage")
check(sorted(agains(jobs, jid, n)) == [P2, P3, P3, P6],
      f"page 2, page 3 twice and page 6 are erased again beside the translation, after their first erase ({agains(jobs, jid, n)})")
check(warmed, "the worker that erases again is started ahead: a first erase's report names such a piece")
check(tr[P2]["3"].get("keep") is False and "3" in fit[P2] and isinstance(tr[P2]["3"].get("art"), dict),
      "page 2: the unsure sound effect the translation letters is erased, planned and lettered")
check(tr[P6]["3"].get("keep") is True and tr[P6]["3"].get("keep_why") == "art" and "3" not in fit[P6],
      "page 6: the sound effect whose letters the first erase left is kept as drawn")
check(tr[P3]["3"].get("keep") is True and tr[P3]["2"].get("keep") is True and sorted(fit[P3]) == ["1"],
      "page 3: both pieces the erases left are kept as drawn")
check(calls(jobs, jid, n, "typeset") == [("typeset", ["-"])] and all(has(jobs, jid, "out", p + ".png") for p in names),
      "every page is lettered beside the translation")
check(any("3 pages erased again next to the translation (4 erases" in ln for ln in logs)
      and any("6 of 6 pages erased next to the translation" in ln for ln in logs), "both helpers say what they did")
check(jobs.gate.holder is None and all_ended(made), "the gate is free, every erase worker has ended")

# ---- a page a kept worker fails on: the stage after the translation erases it, the others go on beside it
print("— a page a kept worker fails on")
os.environ["FAKE_WORKER_SERVE_FAIL"] = "inpaint:" + P3
n = restage(jobs, jid, root)
logs.clear()
jobs.resume(jid)
check(done(jobs, jid), "done")
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
check(sorted(x["page"] for x in firsts(jobs, jid, n)) == names and stage_pages(jobs, jid, n) == [[P3]],
      f"the page it failed on is erased by the stage after the translation, alone ({stage_pages(jobs, jid, n)})")
check(calls(jobs, jid, n, "typeset") == [("typeset", ["-"]), ("typeset", [P3])],
      f"…and lettered by the stage after it; the other pages by the kept lettering worker ({calls(jobs, jid, n, 'typeset')})")
check(sorted(x["page"] for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == "typeset-") == [p for p in names if p != P3],
      "the page without its erase was never handed to the kept lettering worker")
check(all(has(jobs, jid, "out", p + ".png") for p in names) and isinstance(
    rj(jobs.path(jid, "trans", P3 + ".json"))["units"]["2"].get("art"), dict),
    "every page has its picture; the failed page's artwork lines are planned before its lettering")
check(any(f"page {P3}: erasing next to the translation failed (RuntimeError)" in ln for ln in logs)
      and any("5 of 6 pages erased next to the translation" in ln for ln in logs), "the failure is logged (its kind only)")
check((jobs.read(jid).get("timings") or {}).get("erase") is not None, "the stage's seconds are in the run's timings")

# ---- …on a page the translation changes the erase of: the stage after the translation does its rounds, as before
print("— a kept worker fails on a page that is erased again")
os.environ["FAKE_WORKER_SERVE_FAIL"] = "inpaint:" + P2
n = restage(jobs, jid, root, {P2: [OK2, OK3]}, low=(P2,))
jobs.resume(jid)
check(done(jobs, jid), "done")
u = rj(jobs.path(jid, "trans", P2 + ".json"))["units"]["3"]
check(stage_pages(jobs, jid, n) == [[P2], [P2]] and not agains(jobs, jid, n),
      f"an unsure sound effect the translation letters: the stage erases the page, sees the piece its erase kept, and "
      f"erases it again ({stage_pages(jobs, jid, n)})")
check(u.get("keep") is False and isinstance(u.get("art"), dict) and "3" in rj(jobs.path(jid, "out", P2 + "_fit.json"))
      and calls(jobs, jid, n, "typeset") == [("typeset", ["-"]), ("typeset", [P2])],
      "…it is erased, planned and lettered, by the stage after the translation")
os.environ["FAKE_WORKER_SERVE_FAIL"] = "inpaint:" + P6
n = restage(jobs, jid, root, {P6: [LEFT3, OK2]})
jobs.resume(jid)
check(done(jobs, jid), "done")
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
u = rj(jobs.path(jid, "trans", P6 + ".json"))["units"]["3"]
check(stage_pages(jobs, jid, n) == [[P6], [P6]] and not agains(jobs, jid, n),
      f"a piece whose letters the erase left: the stage erases the page, keeps the piece as drawn and erases the page "
      f"again ({stage_pages(jobs, jid, n)})")
check(u.get("keep") is True and u.get("keep_why") == "art" and "3" not in rj(jobs.path(jid, "out", P6 + "_fit.json")),
      "…the piece is kept as drawn, not lettered")

# ---- a fault after the erased picture was written, before its report: the half-made page goes, the stage erases it
print("— a worker that fails after the picture")
os.environ["FAKE_WORKER_SERVE_FAIL_LATE"] = "inpaint:" + P4
n = restage(jobs, jid, root)
jobs.resume(jid)
check(done(jobs, jid), "done")
os.environ.pop("FAKE_WORKER_SERVE_FAIL_LATE")
check(stage_pages(jobs, jid, n) == [[P4]] and calls(jobs, jid, n, "typeset") == [("typeset", ["-"]), ("typeset", [P4])],
      f"the page is erased again from its source by the stage, then lettered ({stage_pages(jobs, jid, n)})")

# ---- a kept worker that ends (a crash): its page goes to the stage; the other workers take the pages left
print("— a kept worker that ends early")
os.environ["FAKE_WORKER_DIE_PAGE"] = "inpaint:" + P2
os.environ["FAKE_WORKER_DELAY"] = "0.2"
n = restage(jobs, jid, root)
jobs.resume(jid)
check(done(jobs, jid), "done")
os.environ.pop("FAKE_WORKER_DIE_PAGE")
os.environ.pop("FAKE_WORKER_DELAY")
f = firsts(jobs, jid, n)
check(sorted(x["page"] for x in f) == names and stage_pages(jobs, jid, n) == [[P2]],
      f"only the page it ended on is erased by the stage: the others took the rest ({stage_pages(jobs, jid, n)})")
dead = next(x["pid"] for x in f if x["page"] == P2)
check([x["page"] for x in f if x["pid"] == dead] == [P2] and len({x["pid"] for x in f}) == 4,
      "the worker that ended took no further page")
check(all(has(jobs, jid, "out", p + ".png") for p in names), "every page has its picture")

# ---- no worker starts: every page is erased by the stage after the translation; nothing is lettered before
print("— no kept worker starts")
real_cmd = jobs._worker_cmd
jobs._worker_cmd = lambda j, cmd, pages: (["/nonexistent/made-up-worker"] if (cmd, list(pages)) == ("inpaint", ["-"])
                                          else real_cmd(j, cmd, pages))
n = restage(jobs, jid, root)
logs.clear()
try:
    jobs.resume(jid)
    ok = done(jobs, jid)
finally:
    jobs._worker_cmd = real_cmd
check(ok, "done")
check(stage_pages(jobs, jid, n) == [sorted(g) for g in (names[0::4], names[1::4], names[2::4], names[3::4])]
      or sorted(p for g in stage_pages(jobs, jid, n) for p in g) == names,
      f"every page is erased by the stage after the translation ({stage_pages(jobs, jid, n)})")
check(not firsts(jobs, jid, n) and not any(x[1] == ["-"] for x in calls(jobs, jid, n, "typeset"))
      and sorted(p for x in calls(jobs, jid, n, "typeset") for p in x[1]) == names
      and all(has(jobs, jid, "out", p + ".png") for p in names),
      "no page was handed on without its erase: all are lettered by the stage after it")
check(any("a worker did not start (FileNotFoundError)" in ln for ln in logs), "said in the log")
check({p: {k: (v.get("tr"), v.get("keep")) for k, v in rj(jobs.path(jid, "trans", p + ".json"))["units"].items()}
       for p in names} == tr0 and {p: rj(jobs.path(jid, "out", p + "_fit.json")) for p in names} == fit0
      and {p: rb(jobs.path(jid, "clean", p + ".png")) for p in names} == clean0,
      "the stage's result is the kept workers' result: the same lines, keeps, lettering reports and erased pages")

# ---- ⏹ Stop while the pages are erased beside the translation; the run continued
print("— a Stop, and the run continued")
open(hold, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold
fake.wait_other = 0.7
n = restage(jobs, jid, root)
del made[:]
jobs.resume(jid)
held = wait_for(lambda: jobs.gate.holder == "vision:" + jid + ":first", 30)
some = wait_for(lambda: sum(has(jobs, jid, "trans", p + ".json") for p in names) >= 2, 60)
jobs.stop(jid)
t0 = time.time()
stopped = wait_for(lambda: jobs.read(jid)["state"] == "stopped" and jobs.current != jid, 30)
took = time.time() - t0
check(held and some and stopped and took < 15, f"a Stop ends the run while its pages are erased ({round(took, 1)} s)")
check(len(made) == 4 and all_ended(made) and jobs.gate.holder is None,
      f"the 4 erase workers are ended, the gate is free ({len(made)} workers)")
check(not any(has(jobs, jid, "clean", p + ".png") or has(jobs, jid, "clean", p + ".png.tmp") for p in names)
      and not any(has(jobs, jid, "out", p + ".png") for p in names), "no erased page, no picture, nothing half-made")
have = [p for p in names if has(jobs, jid, "trans", p + ".json")]
check(0 < len(have) < 6, f"(some pages are translated, not all: {len(have)})")
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")
fake.wait_other = 0.05
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(done(jobs, jid), "continued: done")
st = stage_pages(jobs, jid, n)
check(sorted(p for g in st for p in g) == have and sorted(x["page"] for x in firsts(jobs, jid, n)) == [p for p in names if p not in have],
      f"a page that has its translation is erased by the stage before the translation, with the choices in it, as "
      f"before; the others beside the translation ({st})")
log_n = worker_log(jobs.path(jid))[n:]
i_stage = max(i for i, x in enumerate(log_n) if x.get("cmd") == "inpaint" and x.get("pages") != ["-"])
i_first = min(i for i, x in enumerate(log_n) if x.get("cmd") == "inpaint" and x.get("pages") == ["-"])
check(i_stage < i_first, "…the stage first, then the kept workers")
check(all(has(jobs, jid, "out", p + ".png") for p in names), "every page has its picture")

# ================================================================ which pages: Jobs._erase_beside
print("— which pages")
for p in (P1, P2):
    os.remove(jobs.path(jid, "trans", p + ".json"))
check(jobs._erase_beside(jid, names, [P1, P2, P3]) == [P1, P2],
      "pages without a translation file; one that has it is the stage's (erased with the choices in it)")
check(jobs._erase_beside(jid, names, []) == [], "nothing to erase: none")
job0 = jobs.read(jid)
jobs._set(jid, who_pages={P1: "me", P2: "agent"})
check(jobs._erase_beside(jid, names, [P1, P2]) == [],
      "no page is translated by the model in this run (the two without a translation are a person's and an agent's): "
      "the stage erases them, as before")
jobs._set(jid, who_pages={P1: "me"})
check(jobs._erase_beside(jid, names, [P1, P2]) == [P1, P2],
      "one page is the model's: both are erased beside its translation (a person's page too: its erase is the same)")
jobs._set(jid, who_pages={P1: "me"}, options=dict(job0["options"], who="mix"))
check(jobs._erase_beside(jid, names, [P1, P2]) == [], "a page not decided yet is not translated: none")
jobs._set(jid, who_pages=job0.get("who_pages") or {}, options=job0["options"])
real_ex = jobs.gate.exclusive
jobs.gate.exclusive = True
check(jobs._erase_beside(jid, names, [P1, P2]) == [], "an exclusive card: none")
jobs.gate.exclusive = real_ex

# ================================================================ the helper alone
print("— the helper alone")
os.environ.pop("FAKE_WORKER_REPORTS", None)
main = threading.current_thread()
got, who = [], []


def take(p):
    got.append(p)
    who.append(threading.current_thread())


open(hold, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold
del made[:]
each = []
fe = jobs_mod._FirstErase(jobs, jid, [P1, P2, P3], 2, each=each.append)
check(fe.slots == 2, "as many workers as slots (2 for 3 pages)")
fe.when(P4, take)
check(got == [P4] and who == [main], "a page that is none of its pages goes on at once, in the caller's thread")
check(wait_for(lambda: jobs.gate.holder == "vision:" + jid + ":first", 20), "it holds the card's gate while it erases")
fe.when(P1, take)
fe.when(P3, take)
time.sleep(0.5)
check(got == [P4] and fe.failed == {P1, P2, P3}, "a page whose erase is not there yet waits (and counts as not erased)")
os.remove(hold)
fe.close()
check(sorted(got) == [P1, P3, P4] and all(w is not main and w.name.startswith("erase-first-") for w in who[1:]),
      f"its erase is there: the page goes on, from the worker's helper thread ({got})")
check(sorted(each) == [P1, P2, P3] and fe.failed == set() and jobs.gate.holder is None and all_ended(made) and len(made) == 2,
      "each(page) for every page erased; none failed; the gate is free; both workers ended by themselves")
check(all(w.proc.poll() == 0 for w in made), f"…with code 0 ({[w.proc.poll() for w in made]})")
fe.when(P2, take)
check(got[-1] == P2 and who[-1] is main, "after its erase a page goes on at once, in the caller's thread")
fe.abort()
check(fe.failed == set(), "abort() after close(): nothing")
k = len(made)
e0 = jobs_mod._FirstErase(jobs, jid, [], 4)
e0.close()
e1 = jobs_mod._FirstErase(jobs, jid, [P1], 4)
e1.close()
check(e0.slots == 1 and e0.failed == set() and all(w.proc is None for w in made[k:k + 1]) and e1.slots == 1
      and len(made) == k + 2 and e1.failed == set(),
      "never more workers than pages (one page: one worker); no page: no worker process is started")

os.environ["FAKE_WORKER_SERVE_FAIL"] = "inpaint:" + P2
del got[:]
fe = jobs_mod._FirstErase(jobs, jid, [P1, P2, P3], 1)
fe.when(P2, take)
fe.close()
fe.when(P2, take)
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
check(fe.failed == {P2} and got == [], "a page the worker failed on is never handed on: not when it waited, not later")

# a Stop / the run's own end while the erases are in work
open(hold, "w").close()
del made[:], got[:]
fe = jobs_mod._FirstErase(jobs, jid, [P1, P2, P3], 2)
fe.when(P1, take)
wait_for(lambda: jobs.gate.holder == "vision:" + jid + ":first" and len(made) == 2 and all(w.asked for w in made), 20)
t0 = time.time()
fe.abort()
check(time.time() - t0 < 15 and fe.failed == {P1, P2, P3} and got == [] and all_ended(made) and jobs.gate.holder is None,
      f"abort(): the erases are given up, the workers ended, every page left, the gate free ({round(time.time() - t0, 1)} s)")
# an erase that takes too long
del made[:]
real_limit = jobs_mod._FirstErase.LIMIT
jobs_mod._FirstErase.LIMIT = 1.0
try:
    t0 = time.time()
    fe = jobs_mod._FirstErase(jobs, jid, [P1, P2, P3], 2)
    fe.close()
finally:
    jobs_mod._FirstErase.LIMIT = real_limit
check(fe.failed == {P1, P2, P3} and all_ended(made) and time.time() - t0 < 20,
      f"an erase that takes too long: its worker is ended at the limit, the pages are left to the stage "
      f"({round(time.time() - t0, 1)} s)")
# the card is in use by another vision stage: it waits; a Stop ends the wait
jobs.gate.try_take("vision:other")
del made[:]
fe = jobs_mod._FirstErase(jobs, jid, [P1], 1)
time.sleep(0.5)
check(not made and fe.failed == {P1}, "the card's gate is held by another vision stage: no worker is started yet")
jobs.gate.release("vision:other")
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")
fe.close()
check(fe.failed == set() and len(made) == 1, "the gate is free: the page is erased")


def boom(p):
    raise RuntimeError("made-up hand-on error")


open(hold, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold
fe = jobs_mod._FirstErase(jobs, jid, [P1, P2], 2)
fe.when(P1, boom)
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")
try:
    fe.close()
    raised = None
except RuntimeError as x:
    raised = str(x)
check(raised == "made-up hand-on error" and fe.failed == set(),
      "an error of a page's hand-on from the helper thread (the planner's) is raised by close()")
# the helper's own fault (its failure line cannot be logged): no page is lost
real_log, real_hook = jobs.log, threading.excepthook


def bad_log(*a):
    raise RuntimeError("made-up log fault")


def bad_erase(self, page, over, limit):
    raise RuntimeError("made-up erase fault")


real_erase = jobs_mod._EraseProc.erase
jobs_mod._EraseProc.erase = bad_erase
jobs.log = bad_log
threading.excepthook = lambda a: None   # (the helper's own fault: not printed into this test's output)
del got[:]
try:
    fe = jobs_mod._FirstErase(jobs, jid, [P1, P2, P3], 1)
    fe.when(P1, take)
    fe.when(P3, take)
    ended = wait_for(lambda: not fe.th.is_alive(), 30)
    fe.close()
finally:
    jobs.log, threading.excepthook, jobs_mod._EraseProc.erase = real_log, real_hook, real_erase
check(ended and fe.failed == {P1, P2, P3} and got == [] and jobs.gate.holder is None,
      f"a worker's helper thread ends on a fault of its own (an erase that raises, a failure line that cannot be "
      f"logged): the page in work and the pages nobody took are left to the stage, none is lost or handed on; the "
      f"gate is free ({fe.failed})")
# …and that page has its answer at once, not only when the other workers are done
hold_f = hold + "_fault"
open(hold_f, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold_f


def one_bad(self, page, over, limit):
    if page == P1:
        raise RuntimeError("made-up erase fault")
    return real_erase(self, page, over, limit)


jobs_mod._EraseProc.erase = one_bad
jobs.log = bad_log
threading.excepthook = lambda a: None
try:
    fe = jobs_mod._FirstErase(jobs, jid, [P1, P2], 2)
    at_once = bool(wait_for(lambda: fe.state[P1] is False, 20))
    in_work = fe.th.is_alive() and fe.state[P2] is None
    jobs.log = real_log
    os.remove(hold_f)
    os.environ.pop("FAKE_WORKER_HOLD")
    fe.close()
finally:
    jobs.log, threading.excepthook, jobs_mod._EraseProc.erase = real_log, real_hook, real_erase
    os.environ.pop("FAKE_WORKER_HOLD", None)
check(at_once and in_work and fe.failed == {P1} and jobs.gate.holder is None,
      f"…the page that helper held is marked as not erased at once, while the other worker still erases its page "
      f"({at_once}, {in_work}, {fe.failed})")

# ================================================================ as before: the stage erases before the translation
print("— as before")


def fresh(name, **kw):
    jx, fx, lx, rx = setup(name, **kw)
    jx_id = jx.create("Made-up " + name, [], pages_of(6), dict(OPTS))
    ok = done(jx, jx_id)
    nx = jx.pages(jx_id)
    staged = sorted(p for g in stage_pages(jx, jx_id) for p in g) == nx
    kept = [x for x in worker_log(jx.path(jx_id)) if x.get("cmd") == "inpaint-"] or [x for x in calls(jx, jx_id, 0, "inpaint") if x[1] == ["-"]]
    return jx, jx_id, nx, ok, staged, kept


jx, jx_id, nx, ok, staged, kept = fresh("excl", exclusive=True)
check(ok and staged and not kept, "an exclusive card: the erase stage before the translation, no kept erase worker")
check({p: {k: (v.get("tr"), v.get("keep")) for k, v in rj(jx.path(jx_id, "trans", p + ".json"))["units"].items()}
       for p in nx} == tr0 and {p: rj(jx.path(jx_id, "out", p + "_fit.json")) for p in nx} == fit0
      and {p: rb(jx.path(jx_id, "clean", p + ".png")) for p in nx} == clean0,
      "…and its result is the one of the run that erased beside the translation: the same lines, keeps, lettering "
      "reports and erased pages")
check((jx.read(jx_id).get("timings") or {}).get("erase") is not None, "…with its erase stage in the timings")
_, _, _, ok, staged, kept = fresh("one", slots=1)
check(ok and staged and not kept, "one request slot (no planner): the erase stage, as before")
_, _, _, ok, staged, kept = fresh("noplan", plan=False)
check(ok and staged and not kept, "the artwork lines' plans off (no planner): the erase stage, as before")

# ================================================================ worker/inpaint.serve: a first-erase line
print("— worker/inpaint.serve")
from transapp.worker import inpaint as wi  # noqa: E402

d = os.path.join(root, "serve_job")
for sub in ("src", "clean"):
    os.makedirs(os.path.join(d, sub))
for p in ("001", "002", "003"):
    with open(os.path.join(d, "src", p + ".png"), "wb") as fh:
        fh.write(page_png(200, 200))
seen = []


class StubLama:
    pass


def stub(job, names, lama=None, first=False):
    seen.append((list(names), first))
    open(os.path.join(job, "clean", names[0] + ".png"), "w").close()
    return lama


real_inpaint, real_lama = wi.inpaint, wi.Lama
wi.inpaint, wi.Lama = stub, StubLama
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        wi.serve(d, io.StringIO("001\tfirst\n002\n003\tsecond\n 001 \t first \r\n\tfirst\n"))
finally:
    wi.inpaint, wi.Lama = real_inpaint, real_lama
evs = [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]
check(seen == [(["001"], True), (["002"], False), (["001"], True)],
      f"serve: '<page>\\tfirst' is the page's first erase, a plain line is not; a line without a page name is skipped ({seen})")
check([e for e in evs if "erased" in e or "failed" in e] ==
      [{"erased": "001"}, {"erased": "002"}, {"failed": "003", "why": "ValueError"}, {"erased": "001"}],
      f"serve: a line with a mode it does not know is not erased (failed, its kind only) ({evs})")
check(wi.keep_choices(d, "001", True) == {} and wi.keep_choices(d, "001") == {},
      "keep_choices: none for a first erase, none without a translation file")
os.makedirs(os.path.join(d, "trans"))
wj(os.path.join(d, "trans", "001.json"), {"units": {"2": {"tr": "x", "keep": False}}})
check(wi.keep_choices(d, "001") == {2: {"tr": "x", "keep": False}} and wi.keep_choices(d, "001", True) == {},
      "keep_choices: the translation file's lines by piece id; none for a first erase, whatever the file holds")
check.done()
