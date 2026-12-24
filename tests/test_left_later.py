# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check after the answer (transapp/left_later.py), with the stand-in worker (FAKE_LEFT) and, for the worker's
own part, the real letterer with a made-up reader:

  1. 💾 / ➕-style letterings answer before the check; the detail and the route say `left_pending` / it is stored later,
     several edits in a row give one check, all noted pages of a project share one process.
  2. It gives way: work on its page ends it and its answer is never stored; work on another page does not; a run that
     starts and a model that loads end it at once, it goes on later; a deleted page / project ends it.
  3. What is stored: only an answer about the picture that is there (leftover.settle); a check that fails or cannot look
     leaves "never checked", asked once; so does one that hangs (LIMIT) and a note whose picture is gone or another one;
     a stop of the app leaves the note, taken up when the project is opened.
  4. Without it (Jobs(later=False), the default) nothing changes: the check runs before the answer.
  5. The worker: TRANSAPP_LEFT_LATER notes instead of loading a reader, look_later says the same answer as the check in
     the lettering would have, writes nothing, and the next words-only change keeps that answer.
Made-up pages only. Usage: <python> tests/test_left_later.py"""
import contextlib
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import leftover  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("left_later_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
HOLD = os.path.join(root, "hold")
RUN_HOLD = os.path.join(root, "run_hold")
os.environ.update(FAKE_LEFT="1", FAKE_LEFT_HOLD=HOLD)
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_LEFT_DIE", "FAKE_LEFT_BLIND", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)


def make(**kw):
    j = Jobs(cfg, llm, gate, **kw)
    j.poll = 0.1
    if j.later:
        j.later.CALM, j.later.POLL = 0.4, 0.05
    return j


def hold(on, p=HOLD):
    if on:
        open(p, "w").close()
    elif os.path.exists(p):
        os.remove(p)


def raw(jid, page):
    try:
        with open(leftover.path(jobs.path(jid), page), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return None


def looks(jid, at="start"):
    return [e for e in worker_log(jobs.path(jid)) if e.get("cmd") == "left+" and e["at"] == at]


def page_of(jid, page):
    return next(p for p in jobs.detail(jid)["pages"] if p["name"] == page)


def about_now(jid, page):
    """Is the stored answer about the picture that is there?"""
    o, pic = raw(jid, page) or {}, leftover.file_sum(jobs.path(jid, "out", page + ".png"))
    return not o.get("unchecked") and [e["text"] for e in o.get("left") or []] == [pic[:12]]


def project(title, n=2, **opts):
    jid = jobs.create(title, [], [(f"{i}.png", page_png(label=f"{title}{i}")) for i in range(1, n + 1)],
                      {"src": "ja", "dst": "ko", **opts})
    assert wait_for(lambda: jobs.read(jid)["state"] == "done", 60), "the project did not finish"
    return jid


def free(jid):   # ("done" is written a moment before the run lets go of the project)
    assert wait_for(lambda: jobs.current != jid and jid not in jobs.queue and jid not in jobs.page_work, 60), "still being worked on"


def edit(jid, page, words):
    free(jid)
    jobs.edit(jid, page, [{"id": 1, "tr": words}])


def dead(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "Z"
    except OSError:
        return True


# ---------------------------------------------------------------- 1. the answer first, the check after it
jobs = make(later=True)
a = project("A", 3)
check(about_now(a, "001") and raw(a, "001")["rev"] == 1 and not looks(a), "a run checks its pages itself, as before")
hold(True)
edit(a, "001", "하나")
note = raw(a, "001")
check(note.get("unchecked") is True and note["left"] == [] and note["rev"] == 1
      and note["later"] == leftover.file_sum(jobs.path(a, "out", "001.png")), f"💾 answered with the check still to come ({note})")
check(leftover.read(jobs.path(a), "001") == {"rev": 0, "left": []}, "…until then the page reads as never checked")
d1, d2 = page_of(a, "001"), page_of(a, "002")
check(d1.get("left_pending") is True and d1["left_rev"] == 0 and "left_pending" not in d2, "…the detail says so, for that page only")
edit(a, "001", "둘")
edit(a, "001", "셋")
check(not looks(a), "several edits in a row: no check in between")
check(wait_for(lambda: looks(a), 20), "after the last one a check starts")
hold(False)
check(wait_for(lambda: about_now(a, "001"), 20) and raw(a, "001")["rev"] == 2 and "later" not in raw(a, "001"),
      f"its answer is stored, about the newest picture, under the next rev ({raw(a, '001')})")
check(len(looks(a)) == 1 and "left_pending" not in page_of(a, "001"), "…one check for all three, nothing pending any more")
free(a)
jobs.edit_many(a, [{"page": p, "units": [{"id": 1, "tr": "모두"}]} for p in ("001", "002", "003")])
check(all(jobs.left_pending(a, p) for p in ("001", "002", "003")), "🔍 over three pages: three checks to come")
check(wait_for(lambda: all(about_now(a, p) for p in ("001", "002", "003")), 20) and len(looks(a)) == 2, "…in one process")
jobs.history_step(a, "001", "undo")
check(jobs.left_pending(a, "001"), "↶ answers before its check too")
check(wait_for(lambda: about_now(a, "001"), 20), "…and is checked")

hold(True)
free(a)
n = len(looks(a))
r = jobs.addbox(a, "002", [60, 890, 420, 1000], src="テスト", tr="더한 줄")
check(r.get("queued") is False and jobs.left_pending(a, "002") and len(looks(a)) == n
      and leftover.waits_for(jobs.path(a), "002") == leftover.file_sum(jobs.path(a, "out", "002.png")),
      f"➕ answers with the page lettered and its check still to come ({r})")
hold(False)
check(wait_for(lambda: about_now(a, "002"), 20), "…and is checked")

# ---------------------------------------------------------------- 2. it gives way
hold(True)
edit(a, "001", "넷")
n = len(looks(a))
check(wait_for(lambda: len(looks(a)) > n, 20), "(a check at work)")
pid = looks(a)[-1]["pid"]
edit(a, "002", "다섯")
check(not dead(pid), "💾 on another page of the project: the check goes on")
edit(a, "001", "여섯")
check(wait_for(lambda: dead(pid), 5), "💾 on its own page ends it at once")
check(raw(a, "001").get("later") == leftover.file_sum(jobs.path(a, "out", "001.png")), "…the page waits for a check of its new picture")
hold(False)
check(wait_for(lambda: about_now(a, "001") and about_now(a, "002"), 20), "…which comes, for both pages")

b = project("B", 1)
hold(True)
edit(a, "001", "일곱")
edit(b, "001", "여덟")
check(wait_for(lambda: jobs.later.proc is not None, 20), "(two projects wait, one check at work)")
time.sleep(0.6)
live = [e for j in (a, b) for e in looks(j) if not dead(e["pid"])]
check(len(live) == 1, f"two projects: one check at a time ({len(live)})")

# a translation starts: the check ends at once, and its project goes on after the page stages
os.environ["FAKE_WORKER_HOLD"] = RUN_HOLD
hold(True, RUN_HOLD)
t0 = time.time()
c = jobs.create("C", [], [("1.png", page_png(label="C1"))], {"src": "ja", "dst": "ko"})
check(wait_for(lambda: dead(live[0]["pid"]), 5) and time.time() - t0 < 4, f"▶ of another project ends the check at once ({time.time() - t0:.1f} s)")
hold(False)
check(wait_for(lambda: any(e.get("cmd") == "detect" for e in worker_log(jobs.path(c))), 20), "(it is reading its page)")
n = len(looks(a)) + len(looks(b))
time.sleep(1.2)
check(len(looks(a)) + len(looks(b)) == n and jobs.left_pending(a, "001") and jobs.left_pending(b, "001"),
      "…no check while it reads and erases; both pages still wait")
hold(False, RUN_HOLD)
os.environ.pop("FAKE_WORKER_HOLD")
check(wait_for(lambda: about_now(a, "001") and about_now(b, "001"), 60), "…and are checked later")
check(wait_for(lambda: jobs.read(c)["state"] == "done", 60) and about_now(c, "001") and not looks(c), "the run itself is as before")

# beside which stages of another project's run a check may start (between two stages nobody holds the card)
free(c)
may = {}
for state in ("queued", "waiting", "reading", "erasing", "translating", "lettering"):
    jobs._set(c, state=state)
    with jobs.cv:
        jobs.current = c
    may[state] = jobs.later._may(a)
    own = jobs.later._may(c)
    with jobs.cv:
        jobs.current = None
    if own:
        may["own"] = True
jobs._set(c, state="done")
check(may == {"queued": False, "waiting": False, "reading": False, "erasing": False, "translating": True, "lettering": True},
      f"a check starts beside a run only once its page stages are over, never beside its own project's ({may})")

# the project's own run
hold(True)
edit(a, "001", "아홉")
n = len(looks(a))
check(wait_for(lambda: len(looks(a)) > n, 20), "(a check at work)")
pid = looks(a)[-1]["pid"]
jobs.redo(a, "002", "translate")
check(wait_for(lambda: dead(pid), 5), "a run of its own project ends it")
hold(False)
check(wait_for(lambda: jobs.read(a)["state"] == "done" and about_now(a, "001") and about_now(a, "002"), 60),
      "…the page that run does not letter is checked after it")

# the translator model loads
hold(True)
edit(b, "001", "열")
n = len(looks(b))
check(wait_for(lambda: len(looks(b)) > n, 20), "(a check at work)")
pid = looks(b)[-1]["pid"]


class Managed:
    mode, loading = "managed", False

    def running(self):
        return False


jobs.llm = Managed()
if gate.exclusive:
    check(bool(jobs._load_wait()), "a model that is to load is told to wait a moment")
else:
    jobs._load_wait()
check(wait_for(lambda: dead(pid), 5) and wait_for(lambda: gate.side_busy() is None, 5), "…and the check has left the card for it")
jobs.llm = llm
hold(False)
check(wait_for(lambda: about_now(b, "001"), 30), "…the check comes after the load")

# a stage that holds the card
hold(True)
edit(b, "001", "열하나")
n = len(looks(b))
check(wait_for(lambda: len(looks(b)) > n, 20), "(a check at work)")
pid = looks(b)[-1]["pid"]
with jobs._card("vision:test", poll=0.05):
    check(wait_for(lambda: dead(pid), 5), "a stage that takes the card ends it")
    n = len(looks(b))
    time.sleep(0.9)
    check(len(looks(b)) == n, "…and none starts while it has the card")
hold(False)
check(wait_for(lambda: about_now(b, "001"), 30), "…it goes on afterwards")

# deleted
hold(True)
edit(a, "001", "끝")
edit(a, "003", "끝")
n = len(looks(a))
check(wait_for(lambda: len(looks(a)) > n, 20), "(a check at work)")
free(a)
jobs.delete_page(a, "003")
hold(False)
check(wait_for(lambda: about_now(a, "001"), 20) and not os.path.exists(leftover.path(jobs.path(a), "003")),
      "a deleted page: its answer is not written, the other page's is")
hold(True)
edit(b, "001", "끝")
n = len(looks(b))
check(wait_for(lambda: len(looks(b)) > n, 20), "(a check at work)")
pid = looks(b)[-1]["pid"]
jobs.delete(b)
check(wait_for(lambda: dead(pid), 5), "a deleted project ends its check")
hold(False)
time.sleep(0.5)
check(not os.path.exists(jobs.path(b)), "…and nothing of it comes back")

# ---------------------------------------------------------------- 3. what is stored
P = jobs.path(a)
pic = leftover.file_sum(os.path.join(P, "out", "001.png"))
rev = raw(a, "001")["rev"]
check(not leftover.settle(P, "001", pic, []) and raw(a, "001")["rev"] == rev, "an answer nobody waits for is not stored")
leftover.put_off(P, "001", "0" * 64)
check(not leftover.settle(P, "001", pic, []) and not leftover.settle(P, "001", "0" * 64, []) and not leftover.settle(P, "001", None, []),
      "an answer about another picture than the noted one, or than the one there: not stored")
leftover.put_off(P, "001", pic)
check(leftover.settle(P, "001", pic, []) and leftover.read(P, "001") == {"rev": rev + 1, "left": []}, "the right one: stored, next rev")
leftover.put_off(P, "001", pic)
leftover.clear(P, "001")
check(leftover.waits_for(P, "001") is None and raw(a, "001")["rev"] == rev + 1, "clear() takes the note away, the rev still counts")

for env, what in (("FAKE_LEFT_DIE", "a check that fails"), ("FAKE_LEFT_BLIND", "a check that cannot look")):
    os.environ[env] = "1"
    n = len(looks(a))
    edit(a, "001", what)
    check(wait_for(lambda: len(looks(a)) > n and not jobs.left_pending(a, "001"), 20)
          and raw(a, "001") == {"rev": raw(a, "001")["rev"], "left": [], "unchecked": True}, f"{what}: never checked, not pending")
    time.sleep(0.8)
    check(len(looks(a)) == n + 1, "…and not tried again for the same picture")
    os.environ.pop(env)

# a check that hangs (its process lives and says nothing): ended after LIMIT, and nothing waits behind it for ever
check(jobs.later.LIMIT >= 300, f"a slow PC has time to load the models and read a page ({jobs.later.LIMIT} s)")
hold(True)
free(a)
free(c)
jobs.later.LIMIT = 8.0
n = len(looks(a))
edit(a, "001", "멈춤")
check(wait_for(lambda: len(looks(a)) > n, 20), "(a check at work, which hangs)")
jobs.later.LIMIT = type(jobs.later).LIMIT   # (the next one has the usual time)
pid = looks(a)[-1]["pid"]
edit(c, "001", "뒤에")
check(jobs.left_pending(c, "001") and not looks(c), "…the other project's check waits behind it")
check(wait_for(lambda: dead(pid) and not jobs.left_pending(a, "001"), 20)
      and raw(a, "001") == {"rev": raw(a, "001")["rev"], "left": [], "unchecked": True}, "…it is ended: never checked, not pending")
hold(False)
check(wait_for(lambda: about_now(c, "001"), 20) and len(looks(a)) == n + 1, "…and the other project's page is checked, the hung one not again")

# LIMIT is the time without a word, not the time of a whole check: every answer begins it anew, and none is left running
made, limit = [], jobs.later._limit
jobs.later._limit = lambda p: made.append(limit(p)) or made[-1]
free(a)
jobs.edit_many(a, [{"page": p, "units": [{"id": 1, "tr": "둘 다"}]} for p in ("001", "002")])
check(wait_for(lambda: about_now(a, "001") and about_now(a, "002") and jobs.later.now is None, 20) and len(made) == 3
      and all(t.finished.is_set() for t in made), f"two pages in one check: its time begins anew with each answer ({len(made)})")
jobs.later._limit = limit

# a note whose picture is gone (a lettering that failed after the old one was taken away), or is another one (the worker
# ended between the picture and its note): the page does not wait, and is not looked at over and over
out = os.path.join(P, "out", "001.png")
for what, sums, away in (("is gone", leftover.file_sum(out), True), ("is another one", "0" * 64, False)):
    leftover.put_off(P, "001", sums)
    if away:
        os.replace(out, out + ".away")
    rev, n = raw(a, "001")["rev"], len(looks(a))
    check(jobs.left_pending(a, "001") and wait_for(lambda: not jobs.left_pending(a, "001"), 10), f"a noted picture that {what}: the page does not stay pending")
    time.sleep(0.8)
    check(not jobs.left_pending(a, "001") and len(looks(a)) == n + 1 and raw(a, "001") == {"rev": rev, "left": [], "unchecked": True},
          f"…looked for once, never checked ({len(looks(a)) - n} checks, {raw(a, '001')})")
    if away:
        os.replace(out + ".away", out)

# the app stops during a check, and starts again
hold(True)
edit(a, "001", "다시")
n = len(looks(a))
check(wait_for(lambda: len(looks(a)) > n, 20), "(a check at work)")
pid = looks(a)[-1]["pid"]
t0 = time.time()
jobs.shutdown(5)
check(dead(pid) and time.time() - t0 < 4, f"the app closes: the check ends with it ({time.time() - t0:.1f} s)")
check(leftover.waits_for(P, "001") is not None, "…the page keeps its note")
hold(False)
jobs = make(later=True)
time.sleep(0.8)
check(len(looks(a)) == n + 1, "started again: nothing runs by itself")
check(page_of(a, "001").get("left_pending") is True and wait_for(lambda: about_now(a, "001"), 20), "…the project opened: its check is taken up")
jobs.shutdown(5)

# ---------------------------------------------------------------- 4. without it
jobs = make()
check(jobs.later is None, "Jobs() makes none by default")
n = len(looks(a))
edit(a, "001", "그대로")
check(about_now(a, "001") and len(looks(a)) == n and "left_pending" not in page_of(a, "001"), "…the check runs before the answer")
leftover.put_off(P, "001", leftover.file_sum(os.path.join(P, "out", "001.png")))
check(not jobs.left_pending(a, "001"), "…and a note found there is not said to be pending")
jobs.shutdown(5)

# ---------------------------------------------------------------- 5. the worker's own part (the real letterer)
import numpy as np  # noqa: E402
from tests import pagekit  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402

loads = []


class Reader:
    def page_lines(self, bgr):
        return [(600, 460, 760, 510, "여기 남은 글", 0.98)]


ts._left_reader = lambda name, models, beside=None: (loads.append(name), Reader())[1]
job = pagekit.new_job("left_later", {"src": "ko", "dst": "en", "sfx": True})
page = pagekit.six_balloons(W=1000, H=1400)
page.write(job)
lp = os.path.join(job, "layout", "001.json")
with open(lp, encoding="utf-8") as f:
    lay = json.load(f)
lay["src"] = "ko"
with open(lp, "w", encoding="utf-8") as f:
    json.dump(lay, f, ensure_ascii=False)
LINES = {i: {"tr": t} for i, t in enumerate(("HELLO!", "FINE.", "GOOD.", "OKAY.", "SEE YOU.", "BYE."), 1)}


def said(fn, *a):
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        fn(*a)
    return [json.loads(x) for x in b.getvalue().splitlines() if x.startswith("{")]


def lettered(later, **kw):
    units = {k: dict(v) for k, v in LINES.items()}
    units[1].update(kw)
    pagekit.write_trans(job, units)
    os.environ["TRANSAPP_LEFT_LATER"] = "1" if later else "0"
    n = len(loads)
    evs = [e for e in said(ts.typeset, job, []) if "left" in e]
    with open(leftover.path(job, "001"), encoding="utf-8") as f:
        return len(loads) > n, evs, json.load(f)


load, evs, now = lettered(False)
check(load and len(now["left"]) == 1 and "of" in now, "the check in the lettering (the hosted way): as before")
os.remove(leftover.path(job, "001"))
load, evs, note = lettered(True)
opic = leftover.file_sum(os.path.join(job, "out", "001.png"))
check(not load and evs == [{"left": "later", "page": "001"}] and note == {"rev": 0, "left": [], "unchecked": True, "later": opic},
      f"told so: no reader loaded, a note about the picture ({evs}, {note})")
got = [e for e in said(ts.look_later, job, ["001"]) if "looked" in e]
with open(leftover.path(job, "001"), encoding="utf-8") as f:
    check(json.load(f) == note, "look_later writes nothing")
check(len(got) == 1 and got[0]["pic"] == opic and got[0]["left"] == now["left"] and got[0]["of"] == now["of"],
      "…and says the answer the check in the lettering gave, with what it hangs on")
check(leftover.settle(job, "001", got[0]["pic"], got[0]["left"], got[0]["of"]), "(stored)")
load, evs, kept = lettered(True, tr="HI!")
check(not load and evs[0].get("same") is True and kept["rev"] == 2 and "later" not in kept, f"the next words-only change keeps that answer ({evs})")
os.remove(os.path.join(job, "out", "001.png"))
got = [e for e in said(ts.look_later, job, ["001"]) if "looked" in e]
check(got[0]["left"] is None and got[0]["pic"] is None and got[0].get("why"), f"no picture: cannot look ({got})")
os.environ.pop("TRANSAPP_LEFT_LATER")
check.done()
