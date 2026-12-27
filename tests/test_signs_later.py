# SPDX-License-Identifier: AGPL-3.0-only
"""The second round (transapp/signs_later.py): on your own PC every page is there first, with plain letters, and the signs
get their planned lettering afterwards, page by page. With the stand-in letterer and model, the real planner worker:

  1. The run asks the planner nothing; the project is done with every page; then each page is lettered once more, and only
     once, from the first one on. No step of the history is made.
  2. What a person did meanwhile stays: a sign whose words, place, size or keep mark they changed, or that they drew over,
     is left alone; a change of another line of the page goes through at once and is in the finished page.
  3. Undo and redo keep the signs' letters, for the steps made before the page's turn too.
  4. Stop, Continue, the app closed in the middle, a project that failed: the round goes on where it was, nothing that was
     planned is asked again.
  5. Several projects: a run goes first, then the rounds one after the other.
  6. A page changed while it is lettered is lettered again from what it is; a request in the moment of the change waits.
  7. A system that makes no links, a picture that is being read while it changes (Windows).
  8. A project saved as a file in the middle of the round: opened, the round goes on where it was; what a person changed
     before the save stays.
  9. A sign the app kept as drawn (the eraser left its letters) and a person unticked: lettered, before and after its page's
     turn, also when the page is translated again; one they ticked stays as drawn.
Made-up pages and texts only. Usage: <python with numpy / Pillow / OpenCV> tests/test_signs_later.py"""
import contextlib
import hashlib
import io
import json
import os
import sys
import threading
import time
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from PIL import Image  # noqa: E402

from tests.art_answers import is_art, scripted  # noqa: E402
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import projfile, signs_later  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.history import History  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()


class SignLLM(FakeLLM):
    """The stand-in model. A planner request waits while `closed` is set; `order` = what was asked, in order."""

    def __init__(self):
        super().__init__()
        self.order, self.closed, self.modes, self.broken = [], threading.Event(), [], False

    def reply_for(self, body):
        msgs = body.get("messages", [])
        if not is_art(msgs):
            with self.lock:
                self.order.append("page")
            return super().reply_for(body)
        with self.lock:
            self.order.append("sign")
        t = time.time()
        while self.closed.is_set() and time.time() - t < 60:
            time.sleep(0.02)
        if self.broken:
            raise RuntimeError("the stand-in model is broken")
        return scripted(msgs, self.modes.pop(0) if self.modes else "good")

    def signs(self):
        return self.order.count("sign")


root = tmp_root("signs_later_")
fake = SignLLM().start()
fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
cfg = make_cfg(root, fake.url, features={"art_plan": True})
cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")
gate = Gate(cfg)
llm = Llm(cfg, gate)
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
lettered = []      # [(project, page)] the round's letterings
in_stage = {}      # what a test does while the round letters a page
real_stage = signs_later.SignsLater._stage


def stage(self, jid, page, tr):
    lettered.append((jid, page))
    out = real_stage(self, jid, page, tr)
    if in_stage:
        in_stage.pop("do")()
    return out


signs_later.SignsLater._stage = stage
at_end = {}        # what a test does in a run's last moment
real_run = Jobs._run


def run(self, jid):
    real_run(self, jid)
    if at_end:
        at_end.pop("do")()


Jobs._run = run


def make(**kw):
    j = Jobs(cfg, llm, gate, **{"later": True, **kw})
    j.poll = 0.1
    if j.signs:
        j.signs.POLL = 0.05
    if j.later:
        j.later.CALM = 0.1
    return j


def new(title, n=3):
    return jobs.create(title, [], [(f"{i}.png", page_png(label=f"{title}{i}")) for i in range(1, n + 1)], {"src": "ja", "dst": "en"})


def state(jid, *want, t=60):
    return wait_for(lambda: jobs.read(jid)["state"] in want and jobs.current != jid, t)


def over(jid, t=90):
    return wait_for(lambda: jobs.read(jid)["state"] == "done" and not jobs.signs.pages_left(jobs.read(jid)) and not jobs.signs.works_on(jid), t)


def units(jid, page):
    from transapp.jobs import _read
    return _read(jobs.path(jid, "trans", page + ".json"))["units"]


def new_letters(jid, page):
    return isinstance(units(jid, page)["2"].get("look"), dict)


def picture(jid, page):
    with open(jobs.path(jid, "out", page + ".png"), "rb") as f:
        return f.read()


def edit(jid, page, line, **kw):
    t = time.time()
    jobs.edit(jid, page, [{"id": line, **kw}])
    return time.time() - t


# ---------------------------------------------------------------- 1. every page first, the signs after them
jobs = make()
fake.closed.set()
a = new("A")
check(state(a, "done"), "the project is done with its signs still to come")
check(all(os.path.isfile(jobs.path(a, "out", p + ".png")) and not new_letters(a, p) and "art" not in units(a, p)["2"] for p in ("001", "002", "003")),
      "every page is there, its signs in plain letters")
check(wait_for(lambda: fake.signs() == 1, 20) and "sign" not in fake.order[:-1], f"the planner is asked after the last page ({fake.order})")
d = jobs.detail(a)
check(d["signs"] == {"left": 3, "of": 3, "pages": ["001", "002", "003"]}, f"the project says what is to come ({d.get('signs')})")
check(next(j for j in jobs.list() if j["id"] == a)["signs"] == {"left": 3, "of": 3, "pages": ["001", "002", "003"]}, "… in the list too")
plain = {p: picture(a, p) for p in ("001", "002", "003")}
fake.closed.clear()
check(over(a), "the round comes to its end")
check(all(new_letters(a, p) for p in plain) and all(picture(a, p) != plain[p] for p in plain), "every sign has its planned letters")
check(lettered == [(a, "001"), (a, "002"), (a, "003")], f"each page is lettered once more, from the first on ({lettered})")
check("signs" not in jobs.detail(a) and "signs" not in jobs.read(a) and not os.path.exists(jobs.path(a, "signs")), "nothing of the round is left")
check(all(not jobs.history(a, p)["steps"] for p in plain), "no step in the pages' history")
check(all("art" not in units(a, p)["1"] and "look" not in units(a, p)["1"] for p in plain), "the balloons are not touched")
t = jobs.read(a)["timings"]
check(t.get("signs_n") == 3 and t.get("signs", 0) > 0, f"its time is measured ({t})")

# ---------------------------------------------------------------- 2. what a person did meanwhile stays
fake.closed.set()
b = new("B", 7)
check(state(b, "done"), "B: every page is there")
wait_for(lambda: jobs.signs.now == (b, "001") and jobs.signs.asks, 20)
took = edit(b, "001", 1, tr="HELLO YOU")
check(took < 8, f"a line of the page at work is changed at once ({took:.1f} s)")
edit(b, "002", 2, tr="CLOSED")
edit(b, "003", 2, scale=1.4)
edit(b, "004", 2, keep=True)
edit(b, "005", 2, box=[420, 60, 700, 160])
x0, y0, x1, y1 = next(u for u in jobs.detail(b)["pages"][5]["units"] if u["id"] == 2)["bbox"]
w, h = jobs.detail(b)["pages"][5]["w"], jobs.detail(b)["pages"][5]["h"]


def paint(box):
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    im.paste((255, 0, 0, 255), [int(v) for v in box])
    f = io.BytesIO()
    im.save(f, "PNG")
    return f.getvalue()


jobs.draw_write(b, "006", "user", 0, top=paint([x0 + 5, y0 + 5, x0 + 15, y0 + 15]))
jobs.draw_write(b, "007", "user", 0, top=paint([2, h - 12, 12, h - 2]))
kept = {p: picture(b, p) for p in ("002", "003", "004", "005", "006")}
steps = {p: len(jobs.history(b, p)["steps"]) for p in ("001", "002", "003", "004", "005", "006", "007")}
n = len(lettered)
fake.closed.clear()
check(over(b), "B: the round comes to its end")
u1 = units(b, "001")
check(u1["1"].get("tr") == "HELLO YOU" and new_letters(b, "001"), "the changed line and the sign's new letters are both in the page")
check(all(picture(b, p) == kept[p] for p in kept), "a sign with other words, size, place or keep mark, or drawn over, stays as the person has it")
check(all(not new_letters(b, p) for p in kept), "… and gets no lettering stored")
check(new_letters(b, "007"), "a drawing elsewhere on the page is no hindrance")
check([p for _j, p in lettered[n:]] == ["001", "007"], f"only the pages with something to improve are lettered ({lettered[n:]})")
check({p: len(jobs.history(b, p)["steps"]) for p in steps} == steps, "no step was made, none is lost")

# ---------------------------------------------------------------- 3. ↶ ↷
jobs.history_step(b, "001", "undo")
u1 = units(b, "001")
check(u1["1"].get("tr") == "HELLO THERE" and new_letters(b, "001"), "undo takes the person's change back, the sign keeps its letters")
jobs.history_step(b, "001", "redo")
u1 = units(b, "001")
check(u1["1"].get("tr") == "HELLO YOU" and new_letters(b, "001"), "redo too")
jobs.signs.back(b, ["002"])   # (what every request on the page ends with)
check("signs" not in jobs.detail(b), "a request on the page of a sign that has other words notes nothing")
jobs.history_step(b, "002", "undo")
check(units(b, "002")["2"].get("tr") == "OPEN ALL NIGHT" and jobs.detail(b)["signs"] == {"left": 1, "of": 1, "pages": ["002"]},
      f"a sign that was changed before its turn, undone after the round: its planned letters are still to come ({jobs.detail(b).get('signs')})")
check(over(b) and new_letters(b, "002"), "… and it gets them")
jobs.history_step(b, "002", "redo")
check(units(b, "002")["2"].get("tr") == "CLOSED" and not new_letters(b, "002") and over(b), "redo: the person's words again, in the letters they had")
n, asked = len(lettered), fake.signs()
jobs.history_step(b, "002", "undo")
check(new_letters(b, "002") and "signs" not in jobs.detail(b) and (len(lettered), fake.signs()) == (n, asked), "undone once more, it has them at once")
jobs.history_step(b, "002", "redo")
for p, what in (("003", "another size"), ("004", "kept as it is"), ("005", "another place"), ("006", "drawn over")):
    if p == "003":   # (a change of another line brings nothing back)
        edit(b, p, 1, tr="ANOTHER")
        check("signs" not in jobs.detail(b), "a request that leaves the sign changed notes nothing")
        jobs.history_step(b, p, "undo")
    jobs.history_step(b, p, "undo")
    check(over(b) and new_letters(b, p), f"… so does one that was {what}")
check("signs" not in jobs.read(b), f"nothing is remembered when nothing is left to remember ({jobs.read(b).get('signs')})")
check(all(len(jobs.history(b, p)["steps"]) == steps[p] for p in ("002", "004", "005", "006")), "no step was made by it")

# ---------------------------------------------------------------- 4. ⏹ ▶, the app closed, an error of the model
fake.closed.set()
c = new("C", 3)
check(state(c, "done"), "C: every page is there")
wait_for(lambda: jobs.signs.asks, 20)
fake.closed.clear()
check(wait_for(lambda: new_letters(c, "001"), 30), "C: the first page has its signs")
fake.closed.set()
wait_for(lambda: jobs.signs.now == (c, "002") and jobs.signs.asks, 20)
t0 = time.time()
jobs.stop(c)
check(jobs.read(c)["state"] == "stopped" and not jobs.signs.works_on(c), "⏹ Stop in the second round: the project is stopped")
check(time.time() - t0 < 6 and jobs.signs.asks, "… soon, although a reply of the model is still under way")
jobs.resume(c)
check(state(c, "done") and wait_for(lambda: jobs.signs.works_on(c), 10) and jobs.signs.asks, "▶ Continue before that reply has come")
jobs.stop(c)
check(jobs.read(c)["state"] == "stopped" and not jobs.signs.works_on(c), "… and ⏹ Stop once more")
at_end["do"] = lambda: jobs.stop(c)
jobs.resume(c)
check(wait_for(lambda: not at_end, 20) and state(c, "stopped", t=10) and len(jobs.read(c)["signs"]["pages"]) == 2 and not jobs.signs.works_on(c),
      "⏹ Stop in a run's last moment: the signs behind it do not begin")
asked = fake.signs()
fake.closed.clear()
time.sleep(0.6)
check(fake.signs() == asked and not new_letters(c, "003"), "nothing goes on after it")
edit(c, "001", 1, tr="AFTER THE STOP")
check(jobs.read(c)["state"] == "stopped", "it can be changed while it is stopped")
n = len(lettered)
jobs.resume(c)
check(over(c) and all(new_letters(c, p) for p in ("001", "002", "003")), "▶ Continue goes on with the signs")
check("001" not in [p for _j, p in lettered[n:]], "… and not with the page that has them")

fake.closed.set()
e = new("E", 3)
check(state(e, "done"), "E: every page is there")
wait_for(lambda: jobs.signs.asks, 20)
fake.closed.clear()
wait_for(lambda: new_letters(e, "001"), 30)
fake.closed.set()
wait_for(lambda: jobs.signs.asks, 20)
t0 = time.time()
closing = threading.Thread(target=lambda: jobs.shutdown(20))
closing.start()
time.sleep(0.3)
fake.closed.clear()
closing.join(30)
check(not closing.is_alive() and jobs.signs.thread is not None and not jobs.signs.thread.is_alive(), "the app ends in the middle of the round")
check(jobs.read(e)["state"] == "done" and set(jobs.read(e)["signs"]["pages"]) >= {"003"}, "what is to come is noted")
n = len(lettered)
jobs = make()
check(over(e) and all(new_letters(e, p) for p in ("001", "002", "003")), "started again, the round goes on by itself")
check("001" not in [p for _j, p in lettered[n:]], "… where it was")

fake.closed.set()
f = new("F", 2)
state(f, "done")
wait_for(lambda: jobs.signs.asks, 20)
fake.broken = True
fake.closed.clear()
check(state(f, "failed"), "the model gives an error: the project says so, as after a run")
check(all(os.path.isfile(jobs.path(f, "out", p + ".png")) for p in ("001", "002")) and jobs.read(f)["error"], "… with every page still there")
fake.broken = False
jobs.resume(f)
check(over(f) and new_letters(f, "001") and new_letters(f, "002"), "▶ Continue goes on after an error")

# a line planned before the work was called off is not asked again
fake.closed.set()
fake.modes[:] = []
g = new("G", 1)
state(g, "done")
wait_for(lambda: jobs.signs.asks, 20)
told = {}


def cut():
    told["n"] = fake.signs()
    jobs.signs.halt()


in_stage["do"] = cut
fake.closed.clear()
check(over(g) and new_letters(g, "001"), "called off while the page is lettered: it goes on")
check(fake.signs() == told["n"], "… with what was planned already, the model is asked nothing twice")

# the PC goes out in the moment the page's new files take their places: the page has its turn again and comes out whole
real_put, real_each = signs_later._put, History.each_text
for where in ("after the picture", "before the page's lines"):
    fake.closed.set()
    v = new("V " + where, 1)
    state(v, "done")
    wait_for(lambda: jobs.signs.asks, 20)
    with jobs.hist(v).lock("001"):
        jobs.hist(v).ensure_base("001")
    before, n = picture(v, "001"), len(lettered)

    def put(at, to, *a):
        real_put(at, to, *a)
        signs_later._put = real_put
        raise signs_later.Gone()

    def each(self, page, fn):
        real_each(self, page, fn)
        History.each_text = real_each
        time.sleep(1.1)   # (the clock has gone on by the time the page is done again)
        raise signs_later.Gone()
    if where == "after the picture":
        signs_later._put = put
    else:
        History.each_text = each
    fake.closed.clear()
    check(over(v) and signs_later._put is real_put and History.each_text is real_each, f"cut off {where}: the round goes on")
    check(new_letters(v, "001") and picture(v, "001") != before and len(lettered) - n == 2, "… the page is lettered once more, from the plans it has")
    edit(v, "001", 1, tr="LATER ON")
    check(len(jobs.history(v, "001")["steps"]) == 1, f"… and a change after it is one step ({len(jobs.history(v, '001')['steps'])})")
    jobs.history_step(v, "001", "undo")
    check(new_letters(v, "001") and units(v, "001")["1"].get("tr") == "HELLO THERE", "… its undo keeps the sign's letters")

# letters made for other words that the plan takes off the page go from the kept states too
fake.closed.set()
v = new("W", 1)
state(v, "done")
wait_for(lambda: jobs.signs.asks, 20)
old = {"v": 1, "by": "model", "for": "OTHER WORDS", "t": 5, "default": True}


def lay_old(tr):
    tr["units"]["2"]["look"] = dict(old)
    return True


with jobs.hist(v).lock("001"):
    from transapp.jobs import _read, _write
    jobs.hist(v).ensure_base("001")
    at = jobs.path(v, "trans", "001.json")
    tr = _read(at)
    lay_old(tr)
    _write(at, tr)
    jobs.hist(v).each_text("001", lambda snap: lay_old(snap["trans"]))
fake.modes[:] = ["junk"] * 12
fake.closed.clear()
check(over(v), "W: the round comes to its end")
fake.modes[:] = []
check("look" not in units(v, "001")["2"] and units(v, "001")["2"]["art"]["got"] == "app", f"no plan for it: the old letters are off the page ({units(v, '001')['2']})")
edit(v, "001", 1, tr="ONE CHANGE")
check(len(jobs.history(v, "001")["steps"]) == 1, f"a change after it is one step ({len(jobs.history(v, '001')['steps'])})")

# ---------------------------------------------------------------- 5. two projects in line
fake.closed.set()
h1 = new("H", 2)
state(h1, "done")
wait_for(lambda: jobs.signs.asks, 20)
n, at = len(lettered), len(fake.order)
i1 = new("I", 2)
fake.closed.clear()
check(over(h1) and over(i1), "two projects: both come to their end")
rest = fake.order[at:]
last = max(k for k, x in enumerate(rest) if x == "page")
check("sign" not in rest[:last], f"the project that was started goes first ({rest})")
check([j for j, _p in lettered[n:]] == [h1, h1, i1, i1], "then the signs, one project after the other")

# ---------------------------------------------------------------- 6. an edit in the middle of the lettering
fake.closed.set()
k1 = new("K", 1)
state(k1, "done")
wait_for(lambda: jobs.signs.asks, 20)
in_stage["do"] = lambda: edit(k1, "001", 1, tr="IN BETWEEN")
n = len(lettered)
fake.closed.clear()
check(over(k1), "K: the round comes to its end")
u1 = units(k1, "001")
check(u1["1"].get("tr") == "IN BETWEEN" and new_letters(k1, "001") and len(lettered) - n == 2,
      "a page changed while it is lettered is lettered again from what it is")
check(len(jobs.history(k1, "001")["steps"]) == 1, "… the change is one step")

fake.closed.set()
m1 = new("M", 2)
state(m1, "done")
wait_for(lambda: jobs.signs.asks, 20)
real_faults, met = jobs._page_faults, {}


def slow(jid, page):   # the moment of the change, made long
    real_faults(jid, page)
    if jid in jobs.swap and "th" not in met:
        def ask():
            t1 = time.time()
            try:
                edit(m1, "001", 1, tr="RIGHT THEN")
                met["ok"] = time.time() - t1
            except Exception as err:   # noqa: BLE001
                met["err"] = repr(err)
        met["th"] = threading.Thread(target=ask)
        met["th"].start()
        time.sleep(0.8)


jobs._page_faults = slow
fake.closed.clear()
check(over(m1), "M: the round comes to its end")
met["th"].join(20)
jobs._page_faults = real_faults
check(met.get("ok", 0) > 0.5 and "err" not in met, f"a request in the moment of the change waits, it is not refused ({met.get('ok')}, {met.get('err')})")
check(units(m1, "001")["1"].get("tr") == "RIGHT THEN" and new_letters(m1, "001"), "… and both are in the page")

# ---------------------------------------------------------------- a page asked for again, a hidden page, a deleted project
n = len(lettered)
jobs.redo(m1, "001", "translate")
check(wait_for(lambda: not jobs.read(m1)["redo"], 40) and over(m1) and new_letters(m1, "001"), "a page translated again gets its signs in a round of its own")
check(lettered[n:] == [(m1, "001")], f"… only that page ({lettered[n:]})")

fake.closed.set()
q1 = new("Q", 3)
state(q1, "done")
wait_for(lambda: jobs.signs.asks, 20)
real_drop, met = signs_later.SignsLater._drop_page, {}


def drop(self, jid, page, done=None):   # an edit is being lettered when the round looks for its next page
    real_drop(self, jid, page, done)
    if jid == q1 and page == "001" and "th" not in met:
        met["th"] = threading.Thread(target=lambda: met.update(s=edit(q1, "001", 1, tr="JUST NOW")))
        met["th"].start()
        met["seen"] = wait_for(lambda: jobs.read(q1)["state"] == "lettering", 10)


signs_later.SignsLater._drop_page = drop
os.environ["FAKE_WORKER_DELAY"] = "1"
fake.closed.clear()
wait_for(lambda: "s" in met, 40)
os.environ.pop("FAKE_WORKER_DELAY")
check(met.get("seen") and over(q1, 30) and all(new_letters(q1, p) for p in ("001", "002", "003")),
      f"an edit lettered between two pages of the round: the round goes on after it (left: {jobs.signs.pages_left(jobs.read(q1))})")
signs_later.SignsLater._drop_page = real_drop

fake.closed.set()
q2 = new("R", 2)
state(q2, "done")
wait_for(lambda: jobs.signs.asks, 20)
os.environ["FAKE_WORKER_DELAY"] = "4"
th = threading.Thread(target=lambda: edit(q2, "001", 1, tr="JUST NOW"))
th.start()
seen = wait_for(lambda: jobs.read(q2)["state"] == "lettering", 10)
jobs.stop(q2)
seen = seen and jobs.read(q2)["state"] == "lettering"
fake.closed.clear()
th.join(40)
os.environ.pop("FAKE_WORKER_DELAY")
time.sleep(1)
check(seen and jobs.read(q2)["state"] == "stopped" and not jobs.signs.works_on(q2) and not new_letters(q2, "001") and units(q2, "001")["1"]["tr"] == "JUST NOW",
      f"Stop while an edit is being lettered: the edit is there and the round rests ({jobs.read(q2)['state']})")
jobs.resume(q2)
check(over(q2, 40) and all(new_letters(q2, p) for p in ("001", "002")), "… Continue goes on with it")

fake.closed.set()
o1 = new("O", 2)
state(o1, "done")
wait_for(lambda: jobs.signs.asks, 20)
jobs.set_hidden(o1, "002", True)
check({k: v for k, v in jobs.detail(o1)["signs"].items() if k != "pages"} == {"left": 1, "of": 2} and len(jobs.detail(o1)["signs"]["pages"]) == 1, "a hidden page does not count")
fake.closed.clear()
check(wait_for(lambda: not jobs.signs.works_on(o1), 40) and "signs" not in jobs.detail(o1) and not new_letters(o1, "002"), "… and is left alone")
jobs.set_hidden(o1, "002", False)
check(over(o1) and new_letters(o1, "002"), "shown again, it gets its signs")

fake.closed.set()
o2 = new("O2", 3)
state(o2, "done")
wait_for(lambda: jobs.signs.asks, 20)
was = sorted(jobs.read(o2)["signs"]["pages"])
jobs.delete_page(o2, "003")
now = sorted(jobs.read(o2)["signs"]["pages"])
check("003" in was and now == [p for p in was if p != "003"] and jobs.detail(o2)["signs"]["left"] == 2, f"a page deleted meanwhile is not noted any more ({was}, {now})")
fake.closed.clear()
check(over(o2) and "signs" not in jobs.read(o2) and new_letters(o2, "002"), "… and the others get their signs")

fake.closed.set()
q1 = new("Q", 2)
state(q1, "done")
wait_for(lambda: jobs.signs.asks, 20)
threading.Timer(0.5, fake.closed.clear).start()
where = jobs.path(q1)
jobs.delete(q1)
time.sleep(0.5)
check(not os.path.exists(where) and not jobs.signs.works_on(q1), "a project deleted in the middle is gone")

# ---------------------------------------------------------------- saved as a file in the middle, opened again
def saved(jid):
    f = io.BytesIO()
    projfile.write(jobs, jid, f)
    f.seek(0)
    return f


def in_file(f):
    with zipfile.ZipFile(f) as z:
        return json.loads(z.read("project.json")).get("signs")


fake.closed.set()
s1 = new("S", 4)
state(s1, "done")
wait_for(lambda: jobs.signs.asks, 20)
fake.closed.clear()
wait_for(lambda: new_letters(s1, "001"), 30)
fake.closed.set()
wait_for(lambda: jobs.signs.now == (s1, "002") and jobs.signs.asks, 20)
edit(s1, "003", 2, tr="CLOSED")
at, asked, n = saved(s1), fake.signs(), len(lettered)
check(in_file(at) == {"002": [2], "004": [2]}, f"the file names the signs still to come, without the one a person changed ({in_file(at)})")
jobs.stop(s1)
s2 = projfile.open_project(jobs, at)[0]
check(jobs.read(s2)["state"] == "done" and jobs.detail(s2)["signs"] == {"left": 2, "of": 2, "pages": ["002", "004"]}, f"opened, it says what is to come ({jobs.detail(s2).get('signs')})")
check(jobs.signs.works_on(s2), "… and stands in the line of rounds by itself")
mine = picture(s2, "003")
fake.closed.clear()
check(over(s2) and all(new_letters(s2, p) for p in ("001", "002", "004")), "every other sign has its planned letters")
check(units(s2, "003")["2"]["tr"] == "CLOSED" and not new_letters(s2, "003") and picture(s2, "003") == mine, "the changed one stays as the person has it")
check(lettered[n:] == [(s2, "002"), (s2, "004")], f"nothing that was there is lettered again ({lettered[n:]})")
check(in_file(saved(s2)) is None, "saved after the round: nothing is to come")

fake.closed.set()
s7 = jobs.create("V", [], [("1.png", page_png(label="V1"))], {"src": "ja", "dst": "en", "sfx": True})   # (two signs on the page)
state(s7, "done")
wait_for(lambda: jobs.signs.asks, 20)
two = sorted(jobs.read(s7)["signs"]["pages"]["001"])
edit(s7, "001", 3, tr="CRASH")
at = saved(s7)
jobs.stop(s7)
s8 = projfile.open_project(jobs, at)[0]
now = sorted(jobs.read(s8)["signs"]["pages"]["001"])
check(two == ["2", "3"] and in_file(at) == {"001": [2]} and now == ["2"], f"two signs on a page, one changed by a person: the other one is to come ({two}, {in_file(at)}, {now})")
fake.closed.clear()
check(over(s8) and new_letters(s8, "001") and units(s8, "001")["3"]["tr"] == "CRASH" and not units(s8, "001")["3"].get("look"),
      "… it gets its letters, the changed one stays as the person has it")

fake.closed.set()
s3 = new("T", 2)
state(s3, "done")
wait_for(lambda: jobs.signs.asks, 20)
at = saved(s3)
jobs.stop(s3)
with zipfile.ZipFile(at) as z:
    parts = {i: z.read(i) for i in z.namelist()}
pages = list(json.loads(parts["project.json"])["signs"])
parts["project.json"] = json.dumps({**json.loads(parts["project.json"]), "signs": pages}).encode()
man = next(n for n, b in parts.items() if b'"willtoon"' in b[:200])
m = json.loads(parts[man])
m["files"] = [[e, len(parts[e]), hashlib.sha256(parts[e]).hexdigest()] if e == "project.json" else [e, n, sha] for e, n, sha in m["files"]]
parts[man] = json.dumps(m).encode()
early = io.BytesIO()
with zipfile.ZipFile(early, "w", zipfile.ZIP_STORED) as z:
    for i, b in parts.items():
        z.writestr(i, b)
s6 = projfile.open_project(jobs, early)[0]
check(pages == ["001", "002"] and jobs.read(s6)["state"] == "done" and "signs" not in jobs.read(s6) and not jobs.signs.works_on(s6),
      "a list of pages (an earlier form) is read as no signs, not as a fault")
was, jobs.signs = jobs.signs, None
s4 = projfile.open_project(jobs, at)[0]
check("signs" not in jobs.read(s4) and jobs.read(s4)["state"] == "done", "opened where there is no second round: the page is as it was saved")
jobs.signs = was
real_settle = projfile.settle_state
projfile.settle_state = lambda j, x: j._set(x, state="stopped", note="stopped")
s5 = projfile.open_project(jobs, at)[0]
projfile.settle_state = real_settle
check(not jobs.signs.works_on(s5) and jobs.read(s5)["signs"]["pages"], "a project with something left to do: its signs wait for ▶ Continue")
fake.closed.clear()
jobs.resume(s5)
check(over(s5) and all(new_letters(s5, p) for p in ("001", "002")), "… and come after it")

# ---------------------------------------------------------------- "keep original": the person's choice and the signs to come
reports = os.path.join(root, "reports.json")
with open(reports, "w", encoding="utf-8") as f:   # (every erase leaves the sign's letters)
    json.dump({"001": [{"units": {"2": {"fault": "not_erased"}}}] * 20}, f)
os.environ["FAKE_WORKER_REPORTS"] = reports
k1 = new("K", 1)
check(state(k1, "done") and over(k1) and units(k1, "001")["2"]["keep"] is True and not new_letters(k1, "001"),
      "a sign whose letters the eraser left stays as drawn")
edit(k1, "001", 2, keep=False)
check(over(k1) and units(k1, "001")["2"]["keep"] is False, "unticked by a person: lettered")
fake.closed.set()
jobs.redo(k1, "001", "translate")
check(state(k1, "done") and units(k1, "001")["2"]["keep"] is False and jobs.detail(k1).get("signs") == {"left": 1, "of": 1, "pages": ["001"]},
      f"the page translated again: still lettered, its planned letters are to come ({units(k1, '001')['2']}, {jobs.detail(k1).get('signs')})")
fake.closed.clear()
check(over(k1) and units(k1, "001")["2"]["keep"] is False and new_letters(k1, "001"), "... and they come")
edit(k1, "001", 2, keep=True)
jobs.redo(k1, "001", "translate")
check(state(k1, "done") and over(k1) and units(k1, "001")["2"]["keep"] is True and not new_letters(k1, "001"),
      "ticked by a person: as drawn, after a new translation too, and no planned letters come")
os.environ.pop("FAKE_WORKER_REPORTS")

# ---------------------------------------------------------------- a system without links; a picture that is being read
real_link, real_replace, busy = os.symlink, os.replace, []


def no_link(*_a, **_k):
    raise OSError(1314, "A required privilege is not held by the client")


def being_read(at, to):
    if to.endswith(os.path.join("out", "001.png")) and len(busy) < 3 and os.path.basename(os.path.dirname(os.path.dirname(at))) == "page":
        busy.append(to)
        raise PermissionError(13, "The process cannot access the file because it is being used by another process")
    return real_replace(at, to)


os.symlink, os.replace = no_link, being_read
try:
    s1 = new("S", 2)
    check(state(s1, "done") and over(s1) and all(new_letters(s1, p) for p in ("001", "002")), "without links (Windows) the signs get their letters too")
    check(len(busy) == 3, "… and a picture that is being read is changed a moment later")
    check(not os.path.exists(jobs.path(s1, "signs")), "… nothing of it is left")
finally:
    os.symlink, os.replace = real_link, real_replace

# ---------------------------------------------------------------- the card is given up at once; a switch off; headless
class Lone:   # the managed model, with this round's request alone
    mode, active, ended = "managed", 1, 0

    def stop(self, wait_reply=True):
        self.ended += not wait_reply


was, jobs.llm = jobs.llm, Lone()
jobs.signs.make_way()
check(jobs.llm.ended == 0, "a stage on the card: nothing is ended while nothing is asked")
with jobs.signs._asking():
    jobs.signs.make_way()
    check(jobs.llm.ended == 1 and jobs.signs._was_cut(), "… a reply under way is not waited for")
    jobs.llm.active = 2
    jobs.signs.make_way()
    check(jobs.llm.ended == 1, "… unless somebody else's request is under way too")
jobs.llm = was
jobs.shutdown(10)

cfg["features"]["art_plan"] = False
jobs = make()
check(jobs.signs is None, "the switch [features] art_plan off: no second round")
jobs.shutdown(10)
cfg["features"]["art_plan"] = True
jobs = make(later=False)
fake.order[:] = []
r1 = new("R", 2)
check(state(r1, "done") and all(new_letters(r1, p) for p in ("001", "002")) and "signs" not in jobs.read(r1),
      "without the app's own server the signs are planned before a page is lettered, as ever")
jobs.shutdown(10)
with contextlib.suppress(Exception):
    fake.stop()
check.done()
