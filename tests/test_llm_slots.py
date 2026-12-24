# SPDX-License-Identifier: AGPL-3.0-only
"""llm.parallel: the translator model's request slots in use (transapp/jobs.py: llm_slots, _each_page, chat's turns, the
waiting state with several askers, the early load on a shared card; transapp/art_plan.py: Planner).
- a project run with 4 slots against the same project with 1: the translation's own requests are the same, word for
  word and in the same order (the chain is untouched), the artwork lines get the same plans, every page is lettered,
  and the model never has more than 4 requests at once;
- pages read by the translator model (the vlm reader) side by side: the same layouts;
- _each_page: every page once, at most `slots` at a time, fewer pages than slots, an error, a Stop;
- the planner: an outage on a line reaches the caller and no line gets a half-made record; the lines left are planned
  by the next call; a Stop in the middle of a run, then the resume;
- "waiting" shown by several requests at once is put back once; the early load only on a card that is not exclusive.
Stand-ins only (tests/fake_llm, tests/fake_worker, the real planner worker on made-up pages): no model, no GPU.
Usage: <python with numpy / Pillow / OpenCV> tests/test_llm_slots.py"""
import json
import os
import re
import sys
import threading
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import art_plan  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, Stopped  # noqa: E402
from transapp.llm import Busy, Llm  # noqa: E402

ART_MARK = "You are the letterer of a translated comic page"
check = Check()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_HOLD"):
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
    """The stand-in model: planner requests get a good answer after `wait` seconds; it counts the requests it is
    answering at the same moment (`peak`)."""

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

    def chain(self):
        """Every request that is not the planner's, in the order it came."""
        return [b for b in self.requests if not is_art(b.get("messages", []))]


def setup(slots, name, art=True):
    root = tmp_root(f"llm_slots_{name}_")
    fake = SlotLLM().start()
    fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
    cfg = make_cfg(root, fake.url, features={"art_plan": art}, llm={"parallel": slots})
    cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")    # the app's shipped fonts (the planner's renderer draws with them)
    gate = Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate), gate)
    jobs.poll = 0.1
    logs = []
    jobs.log = logs.append
    return jobs, fake, logs


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def done(jobs, jid, timeout=180):
    return wait_for(lambda: jobs.read(jid)["state"] in ("done", "failed", "stopped") and jobs.current != jid, timeout) \
        and jobs.read(jid)["state"] == "done"


def art_of(jobs, jid, p):
    return rj(jobs.path(jid, "trans", p + ".json"))["units"]["2"]


jobs1, fake1, logs1 = setup(1, "one")
jobs4, fake4, logs4 = setup(4, "four")

# ---------------------------------------------------------------- the setting
print("— the setting")
check(jobs1.llm_slots() == 1 and jobs4.llm_slots() == 4, "Jobs.llm_slots: llm.parallel (1 and 4)")
check(jobs1._chat_turn() is None and jobs4._chat_turn() is not None and jobs4._chat_turn() is jobs4._chat_turn(),
      "1 slot: no turn-taking at all; 4 slots: one turn-taker")
_llm = jobs4.llm
jobs4.llm = object()
check(jobs4.llm_slots() == 1 and art_plan.slots_of(jobs4) == 1, "a stand-in translator without the setting: 1")
jobs4.llm = _llm
check(art_plan.slots_of(jobs4) == 4 and art_plan.slots_of(object()) == 1, "art_plan.slots_of: the app's slots; 1 without them")

# ---------------------------------------------------------------- _each_page
print("— _each_page")
jq = jobs4.create("each", [], pages_of(1), {"src": "ja", "dst": "en"}, queue=False)
seen = {"now": 0, "peak": 0, "pages": []}
mu = threading.Lock()


def work(p, wait=0.05, bad=None):
    with mu:
        seen["now"] += 1
        seen["peak"] = max(seen["peak"], seen["now"])
        seen["pages"].append(p)
    try:
        time.sleep(wait)
        if p == bad:
            raise KeyError("made-up failure on " + p)
    finally:
        with mu:
            seen["now"] -= 1


def each(jobs, todo, **kw):
    seen.update(now=0, peak=0, pages=[])
    jobs._each_page(jq if jobs is jobs4 else jq1, todo, lambda p: work(p, **kw), "a made-up note")


ten = [f"{i:03d}" for i in range(1, 11)]
each(jobs4, ten)
check(sorted(seen["pages"]) == ten and len(seen["pages"]) == 10, "4 slots, 10 pages: every page once")
check(2 <= seen["peak"] <= 4, f"…at most 4 at a time (peak {seen['peak']})")
j = jobs4.read(jq)
check(j["state"] == "reading" and j["progress"] == {"step": 10, "of": 10} and j["note"] == "a made-up note",
      f"…the state, the note and the progress of the last page started ({j['progress']})")
each(jobs4, ten[:2])
check(sorted(seen["pages"]) == ten[:2] and seen["peak"] <= 2, "2 pages, 4 slots: both, two at a time at most")
each(jobs4, ten[:1])
check(seen["pages"] == ten[:1], "1 page, 4 slots: that page")
each(jobs4, [])
check(seen["pages"] == [], "no page: nothing")
try:
    each(jobs4, ten, bad="003")
    check(False, "an error on a page is raised")
except KeyError:
    check(True, "an error on a page is raised")
check(len(seen["pages"]) < 10 and "003" in seen["pages"], f"…and no further page is started after it ({len(seen['pages'])} started)")
jobs4.stop_ids.add(jq)
try:
    each(jobs4, ten)
    check(False, "a Stop is raised")
except Stopped:
    check(True, "a Stop is raised")
check(seen["pages"] == [], "…before any page is started")
jobs4.stop_ids.discard(jq)
jq1 = jobs1.create("each", [], pages_of(1), {"src": "ja", "dst": "en"}, queue=False)
each(jobs1, ten)
check(seen["pages"] == ten and seen["peak"] == 1, "1 slot: one page after the other, in order (as always)")

# ---------------------------------------------------------------- chat: never more requests than slots
print("— chat's turns")
fake4.wait_other = 0.15
n0, fake4.peak = len(fake4.requests), 0
msgs = [{"role": "user", "content": "Block 1: a made-up crop"}]
ths = [threading.Thread(target=lambda: jobs4.chat(jq, msgs, 100, None, "made_up")) for _ in range(10)]
for th in ths:
    th.start()
for th in ths:
    th.join()
check(len(fake4.requests) - n0 == 10 and 2 <= fake4.peak <= 4, f"10 threads ask at once: all answered, 4 at a time at most (peak {fake4.peak})")
fake4.wait_other = 0.0

# ---------------------------------------------------------------- "waiting" shown by several requests
print("— the waiting state")
jobs4._set(jq, state="translating", note="")
jobs4._wait_shown(jq, "waiting: a")
jobs4._wait_shown(jq, "waiting: b")
check(jobs4.read(jq)["state"] == "waiting" and jobs4.read(jq)["note"] == "waiting: a", "two requests wait: waiting, the first one's note")
jobs4._wait_over(jq, True)
check(jobs4.read(jq)["state"] == "waiting", "one of them has its answer: still waiting")
jobs4._wait_over(jq, True)
check(jobs4.read(jq)["state"] == "translating" and jq not in jobs4._waits, "the last has its answer: the state from before")
jobs4.current = jq
jobs4._wait_shown(jq, "waiting: c")
jobs4._wait_over(jq, False)
jobs4.current = None
check(jobs4.read(jq)["state"] == "waiting" and jq not in jobs4._waits, "a request that gave up puts nothing back (the run's end writes the state)")
jobs4._set(jq, state="translating", note="")
jobs4._wait_shown(jq, "waiting: d")
jobs4._wait_over(jq, False)
check(jobs4.read(jq)["state"] == "translating" and jobs4.read(jq)["note"] == "" and jq not in jobs4._waits,
      "... and without a run (a new box's preview) the state from before comes back: nobody else would write it")
jobs4._wait_over(jq, True)
check(jq not in jobs4._waits, "an end without a wait: nothing")


class SlowCard:
    """A managed model that is not loaded: the card is taken twice, then it loads; notes the project's state at the answer."""
    mode, lock = "managed", threading.RLock()

    def __init__(self):
        self.up, self.tries, self.saw = False, 0, None

    def running(self):
        return self.up

    def ensure(self):
        self.tries += 1
        if self.tries <= 2:
            raise Busy("the graphics card is busy", wait=True)
        self.up = True

    def complete(self, *_a, **_k):
        self.ensure()
        self.saw = jobs4.read(jq)["state"]
        return "{}"


real, was_ex, was_poll = jobs4.llm, jobs4.gate.exclusive, jobs4.poll
jobs4.llm, jobs4.gate.exclusive, jobs4.poll = SlowCard(), True, 0.02
jobs4._set(jq, state="translating", note="")
try:
    jobs4.chat(jq, msgs, 100, None, "made_up")
    check(jobs4.llm.tries >= 3 and jobs4.llm.saw == "translating" and jobs4.read(jq)["state"] == "translating",
          f"the wait for the card is over when the model is loaded, not with its first answer (state then: {jobs4.llm.saw})")
finally:
    jobs4.llm, jobs4.gate.exclusive, jobs4.poll = real, was_ex, was_poll

# ---------------------------------------------------------------- a project: 4 slots against 1
print("— a project of 6 pages, 4 slots against 1")
fake1.requests.clear()
fake4.requests.clear()
fake1.wait = fake4.wait = 0.12
fake1.peak = fake4.peak = 0
ja = jobs1.create("slots one", [], pages_of(6), {"src": "ja", "dst": "en"})
jb = jobs4.create("slots four", [], pages_of(6), {"src": "ja", "dst": "en"})
check(done(jobs1, ja) and done(jobs4, jb), "both projects run to done")
names = jobs4.pages(jb)
c1, c4 = fake1.chain(), fake4.chain()
check(len(c1) == len(c4) and len(c1) >= 6, f"the same number of translation requests ({len(c1)} and {len(c4)})")
check([json.dumps(b, sort_keys=True) for b in c1] == [json.dumps(b, sort_keys=True) for b in c4],
      "…and they are the same requests, word for word, in the same order: the chain is what it was")
same_tr = all(rj(jobs1.path(ja, "trans", p + ".json"))["units"]["1"] == rj(jobs4.path(jb, "trans", p + ".json"))["units"]["1"]
              for p in names)
check(same_tr, "the balloon lines' translations are the same")
check(len(fake1.art) == 12 and len(fake4.art) == 12, f"6 artwork lines, 2 answers each, in both ({len(fake1.art)} / {len(fake4.art)})")
plans_same = True
for p in names:
    a, b = art_of(jobs1, ja, p), art_of(jobs4, jb, p)
    ra, rb = dict(a.get("art") or {}), dict(b.get("art") or {})
    ra.pop("s", None)
    rb.pop("s", None)
    if ra != rb or ra.get("got") != "look" or a.get("look", {}).get("spec") != b.get("look", {}).get("spec") \
            or a.get("look", {}).get("by") != "model" or b.get("look", {}).get("for") != b.get("tr"):
        plans_same = False
check(plans_same, "every artwork line has the same plan and record with 4 slots as with 1 (kept, by the model, 2 rounds)")
check(fake1.peak == 1, f"1 slot: the model had one request at a time (peak {fake1.peak})")
check(2 <= fake4.peak <= 4, f"4 slots: requests side by side, never more than 4 (peak {fake4.peak})")
check(all(os.path.isfile(jobs4.path(jb, "out", p + ".png")) for p in names), "4 slots: every page is lettered")
t1, t4 = jobs1.read(ja)["timings"], jobs4.read(jb)["timings"]
check(set(t4) == set(t1), f"the same timing keys ({sorted(t4)})")
check(any("artwork lettering planned for 6 lines, 6 kept" in ln for ln in logs4), "4 slots: one log line for the 6 lines planned")
check(jobs4.read(jb).get("error") in (None, "") and jobs4.current is None, "no error, the queue is free")

# ---------------------------------------------------------------- pages read by the translator model, side by side
print("— the vlm reading, 4 slots against 1")
# (each answer takes 0.6 s: a page's crops are made by the decode child, one child at a time in the process, about
# 0.1 - 0.2 s a page; with 0.1 s answers a busy machine never had two requests at once)
fake1.wait_other = fake4.wait_other = 0.6
fake1.peak = fake4.peak = 0
jobs1.cfg["features"]["art_plan"] = jobs4.cfg["features"]["art_plan"] = False
jc = jobs1.create("vlm one", [], pages_of(5), {"src": "ja", "dst": "en", "ocr": "vlm"})
jd = jobs4.create("vlm four", [], pages_of(5), {"src": "ja", "dst": "en", "ocr": "vlm"})
check(done(jobs1, jc) and done(jobs4, jd), "both vlm projects run to done")
lay_same = all(rj(jobs1.path(jc, "layout", p + ".json")) == rj(jobs4.path(jd, "layout", p + ".json")) for p in jobs4.pages(jd))
check(lay_same, "the layouts (the read texts) are the same with 4 slots as with 1")
check(fake1.peak == 1 and 2 <= fake4.peak <= 4, f"1 slot: one at a time; 4 slots: side by side, 4 at most (peak {fake4.peak})")
fake1.wait_other = fake4.wait_other = 0.0


jobs4.cfg["features"]["art_plan"] = True   # (the planner on, for the Stop below)
# ---------------------------------------------------------------- a Stop in the middle of a run, then the resume
print("— a Stop while lines are planned")
fake4.wait = 0.6
n_art = len(fake4.art)
jf = jobs4.create("stop", [], pages_of(6), {"src": "ja", "dst": "en"})
check(wait_for(lambda: len(fake4.art) - n_art >= 2, 60), "the planner is at work")
jobs4.stop(jf)
check(wait_for(lambda: jobs4.read(jf)["state"] == "stopped" and jobs4.current != jf, 30), "stop: stopped")
names = jobs4.pages(jf)
recs = {p: art_of(jobs4, jf, p) for p in names if os.path.isfile(jobs4.path(jf, "trans", p + ".json"))}
check(all(("art" not in r and "look" not in r) or (r.get("art", {}).get("got") == "look" and r["art"].get("rounds") == 2)
          for r in recs.values()), "no line has a half-made record")
check(sum(1 for r in recs.values() if "art" in r) < 6, "…and not every line was planned yet")
fake4.wait = 0.05
jobs4.resume(jf)
check(done(jobs4, jf), "resume: runs to done")
check(all(art_of(jobs4, jf, p).get("art", {}).get("got") == "look" for p in names)
      and all(os.path.isfile(jobs4.path(jf, "out", p + ".png")) for p in names), "…every line planned, every page lettered")

# ---------------------------------------------------------------- the early load
print("— the early load on a shared card")


class Managed:
    """The shape of this app's own model server for _load_early: nothing is started."""
    mode = "managed"

    def __init__(self, up=False, fail=False):
        self.up, self.fail, self.calls, self.lock = up, fail, [], threading.RLock()

    def running(self):
        return self.up

    def use_ctx(self, n):
        self.calls.append(("ctx", n))

    def ensure(self):
        self.calls.append("ensure")
        if self.fail:
            raise RuntimeError("made-up load failure")
        self.up = True


def early(llm, exclusive, finder_on=True, on=True):
    old, old_ex = jobs4.llm, jobs4.gate.exclusive
    jobs4.llm, jobs4.gate.exclusive = llm, exclusive
    jobs4.cfg["llm"]["early_load"] = on
    try:
        jobs4._load_early(jq, finder_on)
        wait_for(lambda: "ensure" in llm.calls, 1.0)
        return list(llm.calls)
    finally:
        jobs4.llm, jobs4.gate.exclusive = old, old_ex
        jobs4.cfg["llm"].pop("early_load", None)


ctx = jobs4._finder_ctx()
check(early(Managed(), False, on=False) == [], "llm.early_load off (the default): nothing, the model loads at its first request")
jobs4.cfg["llm"].pop("early_load", None)
m = Managed()
_old = jobs4.llm, jobs4.gate.exclusive
jobs4.llm, jobs4.gate.exclusive = m, False
jobs4._load_early(jq, True)
jobs4.llm, jobs4.gate.exclusive = _old
check(m.calls == [], "…the same without the setting in the config at all")
check(early(Managed(), False, on="true") == [("ctx", ctx), "ensure"], "the setting as the text \"true\" (an environment override): on")
check(early(Managed(), False) == [("ctx", ctx), "ensure"], "a shared card: the project's context is set, then the model loads")
check(early(Managed(), False, finder_on=False) == [("ctx", None), "ensure"], "…a project without the finder: the plain context")
check(early(Managed(), True) == [], "an exclusive card: nothing (the model stays off it while the pages are read)")
check(early(Managed(up=True), False) == [("ctx", ctx)], "the model runs already: no load")
m = Managed()
m.mode = "external"
check(early(m, False) == [], "an external endpoint: nothing")
n_log = len(logs4)
check(early(Managed(fail=True), False) == [("ctx", ctx), "ensure"] and wait_for(lambda: any(
    "did not load early" in ln for ln in logs4[n_log:]), 5), "a failed early load: one log line, no error")
check(jobs4.read(jq).get("error") in (None, ""), "…the project has no error from it")

for jobs in (jobs1, jobs4):
    jobs.shutdown()
fake1.stop()
fake4.stop()
check.done()
