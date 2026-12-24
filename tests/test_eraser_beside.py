# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ A page that must be erased again is erased BESIDE the translation (jobs._Eraser, a card that is not exclusive, with
the artwork lines' planner: hosted), by one kept-open erase worker (`inpaint <project> -`, worker/inpaint.serve), and
then goes on like any other page (its lines planned, lettered beside the translation) instead of waiting for the
translation's end. The decisions are the stage's own (a kept unsure sound effect the translation letters; a piece on
the art whose letters the erase left, kept as drawn; at most two erases a page). A page the kept worker fails on, a
worker that ends early, a Stop, an erase that takes too long: the stage after the translation takes the page, as
before. An exclusive card: as before. The planner's spare slot for the translation (art_plan.Planner spare /
all_slots). With the stand-ins (tests/fake_worker, tests/fake_llm): no model, no GPU.
Usage: <python> tests/test_eraser_beside.py"""
import json
import os
import re
import sys
import threading
import time

REPO =os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import art_plan  # noqa: E402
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
    `wait_other`; it counts the planner requests it is answering at the same moment (`peak_art`) and all of them
    (`peak`)."""

    def __init__(self):
        super().__init__()
        self.art, self.now, self.now_art, self.peak, self.peak_art, self.wait, self.wait_other = [], 0, 0, 0, 0, 0.0, 0.0

    def reply_for(self, body):
        msgs = body.get("messages", [])
        art = is_art(msgs)
        with self.lock:
            self.now += 1
            self.now_art += 1 if art else 0
            self.peak, self.peak_art = max(self.peak, self.now), max(self.peak_art, self.now_art)
            if art:
                self.art.append(body)
        try:
            time.sleep(self.wait if art else self.wait_other)
            return good_answer(msgs) if art else super().reply_for(body)
        finally:
            with self.lock:
                self.now -= 1
                self.now_art -= 1 if art else 0


def setup(name, exclusive=False, slots=4):
    root = tmp_root(f"eraser_beside_{name}_")
    fake = SlotLLM().start()
    fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
    cfg = make_cfg(root, fake.url, features={"art_plan": True}, llm={"parallel": slots}, gpu={"exclusive": exclusive})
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


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def done(jobs, jid, timeout=180):
    return wait_for(lambda: jobs.read(jid)["state"] in ("done", "failed", "stopped", "error") and jobs.current != jid,
                    timeout) and jobs.read(jid)["state"] == "done"


def calls(jobs, jid, n=0, cmd=None):
    return [(x["cmd"], x.get("pages")) for x in worker_log(jobs.path(jid))[n:] if "pages" in x and (cmd is None or x["cmd"] == cmd)]


def served(jobs, jid, n=0, cmd="inpaint-"):
    return [x["page"] for x in worker_log(jobs.path(jid))[n:] if x.get("cmd") == cmd]


OK3 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}, "3": {"ink": 0}}}
OK2 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}}}
LEFT3 = {"units": {"1": {"ink": 0}, "2": {"ink": 0}, "3": {"ink": None, "same": 0.8, "fault": "not_erased"}}}


def restage(jobs, jid, root, now, later, low=()):
    """The project translated again from its erased pages: every page's translation and picture taken away; `now` =
    {page: erase report} as the erase stage left them; `later` = {page: [report, …]} the next erases of a page write
    (the stand-in worker, FAKE_WORKER_REPORTS); `low` = pages whose sound effect (piece 3) is an unsure one, kept by the
    erase's defaults. -> the worker log's length before the run."""
    for p in jobs.pages(jid):
        for f in (("trans", p + ".json"), ("out", p + ".png"), ("out", p + "_fit.json"), ("clean", p + ".json")):
            if os.path.exists(jobs.path(jid, *f)):
                os.remove(jobs.path(jid, *f))
        if os.path.exists(jobs.path(jid, "fake_erase_n_" + p)):
            os.remove(jobs.path(jid, "fake_erase_n_" + p))
        lp = jobs.path(jid, "layout", p + ".json")
        lay = rj(lp)
        u3 = next(u for u in lay["units"] if u["id"] == 3)
        if bool(u3.get("low")) != (p in low):
            u3["low"] = p in low
            wj(lp, lay)
    for p, r in now.items():
        wj(jobs.path(jid, "clean", p + ".json"), r)
    rp = os.path.join(root, "reports.json")
    wj(rp, later)
    os.environ["FAKE_WORKER_REPORTS"] = rp
    return len(worker_log(jobs.path(jid)))


# ================================================================ a card that is not exclusive, 4 slots, the planner on
jobs, fake, logs, root = setup("shared")
check(jobs.gate.exclusive is False and jobs.llm_slots() == 4, "(the test card is not exclusive; 4 request slots)")
fake.wait, fake.wait_other = 0.05, 0.05
jid = jobs.create("Made-up beside", [], pages_of(6), {"src": "ja", "dst": "en", "sfx": True})
check(done(jobs, jid), "a project with 🔊 on and the planner runs to done")
names = jobs.pages(jid)
P1, P2, P3, P4, P5, P6 = names
check(not [x for x in worker_log(jobs.path(jid)) if x.get("cmd") == "inpaint-" and x.get("mode") != "first"],
      "no page needs a second erase: no page is erased again (the kept workers erased each page once, its first "
      "erase: tests/test_erase_first.py)")
check(not jobs._erase_likely(jid, names), "_erase_likely: no erase report names a piece left on the art: not likely")

# ---- three pages need their erase again: an unsure sound effect the translation letters (page 2), one where the
# second erase leaves another piece (page 3: two erases), and a sound effect on the art whose letters the erase left
# (page 6, the LAST page: kept as drawn; its other artwork line is planned after the erase, so after the translation's
# end). Each is erased beside the translation by ONE worker, then planned and lettered beside it
print("— erased again beside the translation")
n = restage(jobs, jid, root, {P2: OK2, P3: LEFT3, P6: LEFT3},
            {P2: [OK3], P6: [OK2], P3: [{"units": {"1": {"ink": 0}, "2": {"ink": None, "same": 0.9, "fault": "not_erased"}}},
                                        {"units": {"1": {"ink": 0}}}]}, low=(P2,))
check(jobs._erase_likely(jid, names) and jobs._erase_likely(jid, [P2]) and jobs._erase_likely(jid, [P3])
      and not jobs._erase_likely(jid, [P1, P4]),
      "_erase_likely: a piece on the art the erase left, or a kept unsure sound effect with 🔊 on; not a page without")
real_left = jobs_mod.art_text.left


def odd_left(u, opts):   # (a file of a shape nobody expected, somewhere in the guess)
    raise KeyError("made-up")


jobs_mod.art_text.left = odd_left
try:
    guess = jobs._erase_likely(jid, [P2])
except Exception as x:   # noqa: BLE001
    guess = repr(x)
finally:
    jobs_mod.art_text.left = real_left
check(guess is False, f"_erase_likely is only a guess: a fault in it is 'not likely', never the run's failure ({guess})")
fake.wait_other = 0.3  # (each page's translation takes a moment: the erases fall beside the next pages')
fake.art.clear()
logs.clear()
spares = []
RealPlanner = art_plan.Planner


class SpyPlanner(RealPlanner):   # (which spare each planner of the run is made with)
    def __init__(self, *a, **k):
        spares.append(k.get("spare", 0))
        super().__init__(*a, **k)


warmed = []
real_warm = jobs_mod._Eraser.warm


def spy_warm(self):   # (is the erase worker started ahead?)
    warmed.append(1)
    real_warm(self)


art_plan.Planner, jobs_mod._Eraser.warm = SpyPlanner, spy_warm
os.environ["FAKE_WORKER_DELAY"] = "0.4"   # (an erase takes a moment: the last page's is still in work when the
try:                                       # translation ends, and the run must wait for it and for the page's line)
    jobs.resume(jid)
    check(done(jobs, jid), "translated again: done")
finally:
    art_plan.Planner, jobs_mod._Eraser.warm = RealPlanner, real_warm
    os.environ.pop("FAKE_WORKER_DELAY")
check(spares[:1] == [1] and not any(spares[1:]),
      f"the planner beside the translation leaves one slot to it (spare 1); a planner after it takes all ({spares})")
check(warmed == [1], f"the erase worker is started ahead, once: the erase reports already name such a piece ({warmed})")
c = calls(jobs, jid, n)
tr = {p: rj(jobs.path(jid, "trans", p + ".json"))["units"] for p in names}
fit = {p: rj(jobs.path(jid, "out", p + "_fit.json")) for p in names}
check([x for x in c if x[0] == "inpaint"] == [("inpaint", ["-"])],
      f"one erase worker for the project, started with '-' (stdin); no erase stage after the translation ({c})")
check(served(jobs, jid, n) == [P2, P3, P3, P6], f"it erased page 2, page 3 twice and page 6, in the pages' order "
      f"({served(jobs, jid, n)})")
check([x for x in c if x[0] == "typeset"] == [("typeset", ["-"])],
      "every page is lettered by the kept lettering worker: no lettering stage after the translation")
check(all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in names), "every page has its picture")
check(tr[P2]["3"].get("keep") is False and "3" in fit[P2] and isinstance(tr[P2]["3"].get("art"), dict),
      "page 2: the unsure sound effect is lettered (erased first), and its lettering was planned")
check(tr[P6]["3"].get("keep") is True and tr[P6]["3"].get("keep_why") == "art" and "3" not in fit[P6]
      and "2" in fit[P6] and isinstance(tr[P6]["2"].get("art"), dict),
      "page 6 (the last): the sound effect the erase left is kept as drawn (with its reason); its other artwork line "
      "is planned, after the translation's end, and the page lettered by the kept worker")
check(tr[P3]["3"].get("keep") is True and tr[P3]["2"].get("keep") is True and sorted(fit[P3]) == ["1"],
      f"page 3: the piece the second erase left is kept as drawn too; only the balloon is lettered ({sorted(fit[P3])})")
check(not os.path.isfile(jobs.path(jid, "clean", P3 + ".json")) or "2" not in rj(jobs.path(jid, "clean", P3 + ".json"))["units"],
      "page 3's erase report is the last erase's")
lines = sum(1 for p in names for k in ("2", "3") if isinstance(tr[p][k].get("art"), dict))
check(lines == 9 and len(fake.art) == 18, f"9 artwork lines planned in all (12 less the 3 kept), 2 answers each "
      f"({lines}, {len(fake.art)})")
check(any("3 pages erased again next to the translation (4 erases" in ln for ln in logs),
      f"one log line: 3 pages, 4 erases ({[ln for ln in logs if 'erased again' in ln]})")
check(jobs.gate.holder is None and jobs.read(jid).get("error") in (None, "") and jobs.current is None,
      "the card's gate is free, no error, the queue is free")
check(fake.peak <= 4, f"never more than 4 requests at the model (peak {fake.peak})")

# ---- the kept worker fails on a page: that page is erased by the stage after the translation, the others beside it
print("— a page the kept worker fails on")
os.environ["FAKE_WORKER_SERVE_FAIL"] = "inpaint:" + P3
n = restage(jobs, jid, root, {P3: LEFT3, P4: LEFT3}, {P3: [OK2], P4: [OK2]})
logs.clear()
jobs.resume(jid)
check(done(jobs, jid), "translated again: done")
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
c = calls(jobs, jid, n)
tr = {p: rj(jobs.path(jid, "trans", p + ".json"))["units"] for p in names}
check(served(jobs, jid, n) == [P3, P4], f"the kept worker was given both pages ({served(jobs, jid, n)})")
check([x for x in c if x[0] == "inpaint"] == [("inpaint", ["-"]), ("inpaint", [P3])],
      f"the page it failed on is erased by the stage after the translation ({[x for x in c if x[0] == 'inpaint']})")
check([x for x in c if x[0] == "typeset"] == [("typeset", ["-"]), ("typeset", [P3])],
      "…and lettered by the stage after it; the other pages by the kept lettering worker")
check(tr[P3]["3"].get("keep") is True and tr[P4]["3"].get("keep") is True
      and all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in names),
      "both sound effects are kept as drawn, every page has its picture")
check(isinstance(tr[P3]["2"].get("art"), dict), "the failed page's artwork line is planned before its lettering")
check(any(f"page {P3}: erasing again next to the translation failed (RuntimeError)" in ln for ln in logs),
      "the failure is logged (its kind only)")

# ---- the kept worker ends early: that page and every later one go to the stage after the translation
print("— a kept worker that ends early")
os.environ["FAKE_WORKER_DIE_PAGE"] = "inpaint:" + P2
n = restage(jobs, jid, root, {P2: LEFT3, P4: LEFT3}, {P2: [OK2], P4: [OK2]})
jobs.resume(jid)
check(done(jobs, jid), "translated again: done")
os.environ.pop("FAKE_WORKER_DIE_PAGE")
c = calls(jobs, jid, n)
tr = {p: rj(jobs.path(jid, "trans", p + ".json"))["units"] for p in names}
check([x for x in c if x[0] == "inpaint"] == [("inpaint", ["-"]), ("inpaint", [P2, P4])],
      f"both pages are erased by the stage after the translation ({[x for x in c if x[0] == 'inpaint']})")
check(tr[P2]["3"].get("keep") is True and tr[P4]["3"].get("keep") is True
      and all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in names), "kept as drawn, every page lettered")

# ---- the helper alone: started ahead, a Stop, an erase that takes too long, an error of the hand-over
print("— the helper alone")
os.environ.pop("FAKE_WORKER_REPORTS", None)
got = []
e = jobs_mod._Eraser(jobs, jid, got.append)
e.close()
check(e.proc is None and not e.failed, "nothing to erase: no worker is started")
e = jobs_mod._Eraser(jobs, jid, got.append)
e.warm()
check(wait_for(lambda: e.proc is not None, 20), "warm(): the worker is started before any page")
e.add(P1)
e.close()
check(got == [P1] and not e.failed and e.proc.poll() == 0 and e.out["erases"] == 1,
      f"a page given to it is erased and handed on; the worker ended by itself ({got}, {e.failed})")
got.clear()
e = jobs_mod._Eraser(jobs, jid, got.append)
e.warm()
wait_for(lambda: e.proc is not None, 20)
t0 = time.time()
e.close()
check(e.proc is not None and e.proc.returncode == -9 and time.time() - t0 < 5 and not e.failed and got == [],
      f"started ahead and never given a page: ended at once, by force, not waited for (it may still be loading its "
      f"model; code {e.proc.returncode if e.proc else None}, {round(time.time() - t0, 1)} s)")
# the helper ends on a fault of its own (here: its failure line cannot be logged): no page is lost — the one in work
# and every page that comes after are left to the stage after the translation
real_log, real_hook = jobs.log, threading.excepthook


def bad_log(*a):
    raise RuntimeError("made-up log fault")


def bad_rounds(page):
    raise RuntimeError("made-up erase fault")


got.clear()
e = jobs_mod._Eraser(jobs, jid, got.append)
e._rounds = bad_rounds
jobs.log = bad_log
threading.excepthook = lambda a: None   # (the helper's own fault: not printed into this test's output)
try:
    e.add(P1)
    ended = wait_for(lambda: not e.th.is_alive(), 20)
    e.add(P2)
    e.close()
finally:
    jobs.log, threading.excepthook = real_log, real_hook
check(ended and e.failed == {P1, P2} and got == [],
      f"the helper ended on a fault of its own: the page in work and a page that came after are both left to the "
      f"stage, none is lost ({e.failed}, {got})")
os.environ["FAKE_WORKER_SERVE_FAIL_LATE"] = "inpaint:" + P1
got.clear()
e = jobs_mod._Eraser(jobs, jid, got.append)
e.add(P1)
e.add(P2)
e.close()
os.environ.pop("FAKE_WORKER_SERVE_FAIL_LATE")
check(e.failed == {P1} and got == [P2] and os.path.isfile(jobs.path(jid, "clean", P1 + ".png")),
      f"a page the worker says it failed on is left to the stage, also when an erased picture is there (a fault after "
      f"the picture, before its report); the next page goes on ({e.failed}, {got})")
hold = os.path.join(root, "hold")
open(hold, "w").close()
os.environ["FAKE_WORKER_HOLD"] = hold
got.clear()
e = jobs_mod._Eraser(jobs, jid, got.append)
e.add(P1)
e.add(P2)
check(wait_for(lambda: jobs.gate.holder == "vision:" + jid + ":again", 20), "an erase holds the card's gate")
jobs.stop_ids.add(jid)   # ⏹ Stop
t0 = time.time()
e.abort()
jobs.stop_ids.discard(jid)
check(time.time() - t0 < 15 and e.failed == {P1, P2} and got == [] and e.proc.poll() is not None,
      f"a Stop: the erase is given up at once, the worker ended, both pages left ({round(time.time() - t0, 1)} s, {e.failed})")
check(jobs.gate.holder is None, "…and the gate is free")
e = jobs_mod._Eraser(jobs, jid, got.append)
e.LIMIT = 1.0
t0 = time.time()
e.add(P1)
e.add(P2)
e.close()
check(e.failed == {P1, P2} and got == [] and e.proc.poll() is not None,
      "an erase that takes too long: the worker is ended, that page and the next are left to the stage")
check(time.time() - t0 < 20, f"…ended at the limit, by force (it may still be writing the page the stage erases next), "
      f"not at the run's end ({round(time.time() - t0, 1)} s)")
os.remove(hold)
os.environ.pop("FAKE_WORKER_HOLD")


def boom(p):
    raise RuntimeError("made-up hand-over error")


e = jobs_mod._Eraser(jobs, jid, boom)
e.add(P1)
try:
    e.close()
    raised = None
except RuntimeError as x:
    raised = str(x)
check(raised == "made-up hand-over error", "an error of the hand-over (the planner's) is raised by close()")
e.abort()
check(True, "abort() after close(): nothing")

# ---- the planner's spare slot: at most 3 lines in work while the translation runs, 4 after it
print("— the planner's spare slot")


def unplan():
    for p in names:
        tp = jobs.path(jid, "trans", p + ".json")
        t = rj(tp)
        for u in t["units"].values():
            u.pop("art", None)
            u.pop("look", None)
            u["keep"] = False
        wj(tp, t)


unplan()
fake.wait, fake.peak_art = 1.2, 0   # (longer than a worker takes for its questions about a line, also on a busy computer: they overlap at the model)
fake.art.clear()
pl = art_plan.Planner(jobs, jid, 4, spare=1)
check(pl.limit == 3 and pl.slots == 4, "spare 1 of 4 slots: 3 lines at a time")
for p in names:
    pl.add(p)
check(wait_for(lambda: len(fake.art) >= 6, 60) and fake.peak_art == 3, f"12 lines queued: 3 at the model, not 4 (peak {fake.peak_art})")
pl.all_slots()
out = pl.close()
check(out["lines"] == 12 and fake.peak_art == 4, f"all_slots(): the fourth slot plans too; every line planned (peak {fake.peak_art})")
unplan()
fake.peak_art = 0
out = art_plan.plan_pages(jobs, jid, names)
check(out["lines"] == 12 and fake.peak_art == 4, f"plan_pages (no translation beside): 4 at a time, as before (peak {fake.peak_art})")
check(art_plan.Planner(jobs, jid, 2, spare=1).limit == 1 and art_plan.Planner(jobs, jid, 1, spare=1).limit == 1,
      "2 slots: one line at a time beside the translation; never less than one")
fake.wait = 0.05
jobs.shutdown()
fake.stop()

# ================================================================ an exclusive card: as before
print("— an exclusive card")
jx, fx, lx, rootx = setup("excl", exclusive=True)
jx_id = jx.create("Made-up exclusive", [], pages_of(3), {"src": "ja", "dst": "en", "sfx": True})
check(done(jx, jx_id), "exclusive card: the project runs to done")
nx = jx.pages(jx_id)
n = restage(jx, jx_id, rootx, {nx[1]: LEFT3}, {nx[1]: [OK2]})
jx.resume(jx_id)
check(done(jx, jx_id), "translated again: done")
c = calls(jx, jx_id, n)
check(("inpaint", ["-"]) not in c and [x for x in c if x[0] == "inpaint"] == [("inpaint", [nx[1]])],
      f"no kept erase worker: the page is erased by the stage after the translation ({[x for x in c if x[0] == 'inpaint']})")
check(rj(jx.path(jx_id, "trans", nx[1] + ".json"))["units"]["3"].get("keep") is True
      and all(os.path.isfile(jx.path(jx_id, "out", p + ".png")) for p in nx), "kept as drawn, every page lettered")
jx.shutdown()
fx.stop()
os.environ.pop("FAKE_WORKER_REPORTS", None)

# ================================================================ worker/inpaint.serve (the real worker's stdin mode)
print("— worker/inpaint.serve")
import contextlib  # noqa: E402
import io  # noqa: E402

from transapp.worker import inpaint as wi  # noqa: E402
from transapp.worker import __main__ as wm  # noqa: E402

d = os.path.join(rootx, "serve_job")
for sub in ("src", "clean"):
    os.makedirs(os.path.join(d, sub))
for p in ("001", "002", "003"):
    with open(os.path.join(d, "src", p + ".png"), "wb") as f:
        f.write(page_png(200, 200))
for f in ("001.png", "001.json", "002.png", "002.json"):   # an earlier erase's files
    open(os.path.join(d, "clean", f), "w").close()
seen, loads, gone, firsts = [], [], [], []


class StubLama:
    def __init__(self):
        loads.append(1)


def stub(job, names, lama=None, first=False):
    seen.append((list(names), lama))
    firsts.append(first)
    gone.append(not os.path.exists(os.path.join(job, "clean", names[0] + ".png"))
                and not os.path.exists(os.path.join(job, "clean", names[0] + ".json")))
    if names == ["002"]:
        raise ValueError("a file of the page must not be named")
    if names == ["003"]:
        return lama   # (a page without a reading: no erased page is written)
    open(os.path.join(job, "clean", names[0] + ".png"), "w").close()
    return lama


real_inpaint, real_lama = wi.inpaint, wi.Lama
wi.inpaint, wi.Lama = stub, StubLama
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        wi.serve(d, io.StringIO("001\n\n  \n002\n../x\n003\n001\n"))
finally:
    wi.inpaint, wi.Lama = real_inpaint, real_lama
evs = [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]
check([s[0] for s in seen] == [["001"], ["002"], ["003"], ["001"]], f"serve: each page alone, in order; blank lines and a "
      f"name that is no page of the project are not erased ({[s[0] for s in seen]})")
check(len(loads) == 1 and all(isinstance(s[1], StubLama) for s in seen) and len({id(s[1]) for s in seen}) == 1,
      "serve: the eraser model is loaded once, at the start, and every page gets it")
check(all(gone), "serve: the old erased page and its report are gone before a page is erased again")
check(firsts == [False] * 4, "serve: a plain page line is no first erase (the keep choices as they are now)")
check(evs[0] == {"stage": "loading", "what": "eraser model"} and evs[1] == {"ready": "inpaint"}, f"serve: loading, then ready ({evs[:2]})")
check([e for e in evs if "erased" in e or "failed" in e] ==
      [{"erased": "001"}, {"failed": "002", "why": "ValueError"}, {"failed": "../x", "why": "FileNotFoundError"},
       {"failed": "003", "why": "FileNotFoundError"}, {"erased": "001"}],
      f"serve: each page answered — erased, or failed with its kind only ({evs})")
check(not any("must not be named" in json.dumps(e) for e in evs), "serve: the fault's message is not passed on")
check(evs[-1] == {"served": "inpaint", "pages": 2}, f"serve: the end line counts the erases done ({evs[-1]})")
called = []
real_serve = wi.serve
wi.serve = lambda job: called.append(job)
try:
    wm.run("inpaint", d, ["-"])
finally:
    wi.serve = real_serve
check(called == [d], "the worker's command line: `inpaint <dir> -` is the stdin mode, not a page called '-'")
import inspect  # noqa: E402

check(list(inspect.signature(real_inpaint).parameters) == ["job", "names", "lama", "first"]
      and inspect.signature(real_inpaint).parameters["lama"].default is None
      and inspect.signature(real_inpaint).parameters["first"].default is False,
      "inpaint(job, names, lama=None, first=False): the stage's call is what it was")
check.done()
