# SPDX-License-Identifier: AGPL-3.0-only
"""The page history (transapp/history.py and its hooks in jobs.py, server.py, headless.py) with the stand-ins: who-labels
user / agent / model; the lock during the first pass, while a page waits for the model, on a page never lettered; the
base (nothing below it; a lazy base for a project from before the history); undo -> redo -> undo of a text edit gives the
same files and letters the page again; a frame edit; a keep flag (erased again); a re-read with other line ids undone
(its masks back); a drawing step and text steps interleaved; the redo tail cut by a new step; 30 steps, older ones folded
into the base; the old drawing undo as a narrow alias; the routes (shapes, codes, the who header); the headless calls.
Made-up pages and lines only. Usage: <python> tests/test_history.py"""
import asyncio
import base64
import io
import json
import os
import random
import shutil
import threading
import time
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import draw, headless, history, marks, server  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import PAGE_WAITS, Jobs, PageWaiting, pic_v  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("history_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
events = []
jobs = Jobs(cfg, llm, gate, notify=lambda e, d: events.append((e, d)))
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
HOLD = os.path.join(root, "hold")
os.environ["FAKE_WORKER_HOLD"] = HOLD


def hold(on):
    """While on, every stand-in worker page waits: a running project stays running for as long as the checks
    take, however busy the machine is (no race against a fixed delay)."""
    if on:
        open(HOLD, "w").close()
    elif os.path.exists(HOLD):
        os.remove(HOLD)


def state(jid):
    return jobs.read(jid)["state"]


def until(jid, states, t=60):
    """The project's run has ended in one of `states` (all end states here) and has let go of the project: the run
    writes its end state a moment before it does, and a request in between is still told "running"."""
    return wait_for(lambda: state(jid) in states and jobs.current != jid, t)


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def text(jid, p):
    """The page's layout and trans as they are on disk."""
    return rj(jobs.path(jid, "layout", p + ".json")), rj(jobs.path(jid, "trans", p + ".json"))


def code(fn, *a):
    try:
        fn(*a)
    except history.HistoryError as e:
        return e.code, e.status, e.locked
    return None


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def H(jid, p):
    return jobs.history(jid, p)


def layer(w, h, color):
    buf = io.BytesIO()
    Image.new("RGBA", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


# ---- a page never lettered: no_base
jn = jobs.create("Made-up not run", [], [("1.png", page_png())], {"src": "ja", "dst": "en"}, queue=False)
check(H(jn, "001")["locked"] == "no_base" and code(jobs.history_step, jn, "001", "undo") == ("history_locked", 409, "no_base"),
      "a page never lettered: locked no_base, undo refused history_locked")
check(jobs.detail(jn)["pages"][0]["hist"] == {"undo": False, "redo": False, "locked": "no_base", "n": 0}, "detail hist: no_base")
check(code(jobs.history, jn, "009") == ("no_page", 404, "") and code(jobs.history, jn, "../x") == ("no_page", 404, ""),
      "unknown page / a path: no_page (404)")
jobs.delete(jn)

# ---- the first pass: locked while it runs, then the base
hold(True)
jid = jobs.create("Made-up history", [], [("1.png", page_png()), ("2.png", page_png())], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.current == jid, 60), "first pass running")
check(H(jid, "001")["locked"] == "running" and code(jobs.history_step, jid, "001", "undo") == ("history_locked", 409, "running"),
      "during the first pass: locked running, undo refused")
hold(False)
check(until(jid, ("done",)), "first pass done")
v = H(jid, "001")
check(v == {"page": "001", "cursor": 0, "steps": [], "can_undo": False, "can_redo": False, "locked": ""},
      f"after the first pass: an empty history, unlocked ({v})")
hd = jobs.path(jid, "hist")
check(os.path.isfile(os.path.join(hd, "001.json")) and os.path.isfile(os.path.join(hd, "001", "base.text.json"))
      and os.path.isfile(os.path.join(hd, "001", "base.mask_text.png")) and os.path.isfile(os.path.join(hd, "001", "base.draw.json")),
      "the base: text (with the reader's masks) and drawing snapshots")
check(rj(os.path.join(hd, "001.json"))["base"]["parts"] == ["text", "draw"], "base parts text + draw")
check(code(jobs.history_step, jid, "001", "undo") == ("no_undo", 409, "") and code(jobs.history_step, jid, "001", "redo") == ("no_redo", 409, ""),
      "nothing below the base: no_undo; nothing undone: no_redo")
check(jobs.detail(jid)["pages"][1]["hist"] == {"undo": False, "redo": False, "locked": "", "n": 0}, "detail hist of a fresh page")

# ---- a text edit: undo -> redo -> undo
t0 = text(jid, "001")
r = jobs.edit(jid, "001", [{"id": 1, "tr": "A line by hand"}, {"id": 2, "tr": "Another one"}])
t1 = text(jid, "001")
v = H(jid, "001")
s = v["steps"]
check(r == {"queued": 0} and len(s) == 1 and s[0]["who"] == "user" and s[0]["what"] == "edit" and s[0]["n"] == 2
      and s[0]["undone"] is False and v["can_undo"] and not v["can_redo"] and v["cursor"] == 1, f"edit: one user step, 2 lines ({s})")
n, ne = nlog(jid), len(events)
v = jobs.history_step(jid, "001", "undo")
check(text(jid, "001") == t0 and cmds(jid, n) == [("typeset", ["001"])], "undo: the files as before, the page lettered again (no erase)")
check(v["cursor"] == 0 and v["steps"][0]["undone"] is True and v["can_redo"] and not v["can_undo"], "undo: the step greyed, redo possible")
check(any(e == "project" and d.get("id") == jid for e, d in events[ne:]) and state(jid) == "done", "the page is told; project stays done")
check(jobs.detail(jid)["pages"][0]["hist"] == {"undo": False, "redo": True, "locked": "", "n": 1}, "detail hist after undo")
jobs.history_step(jid, "001", "redo")
check(text(jid, "001") == t1, "redo: the edit back")
jobs.history_step(jid, "001", "undo")
check(text(jid, "001") == t0, "undo again: the same files as before")
time.sleep(1.02 - time.time() % 1)   # (at the start of a second, so that the steps fall into the same one)
vs, t = [], time.time()
for op in ("redo", "undo", "redo", "undo"):
    jobs.history_step(jid, "001", op)
    vs.append(jobs.detail(jid)["pages"][0]["v"])
check(sorted(set(vs)) == vs, f"steps right after each other: every one gives the picture another address ({vs}, {time.time() - t:.2f} s)")
f, off, rnd = os.path.join(root, "a_time"), [], random.Random(7)
open(f, "w").close()
for k in range(5000):   # (the online service gives a picture its version back as its time, at every task: r2sync.pull_project)
    v = pic_v(rnd.randrange(1_600_000_000 * 10 ** 9, 2_100_000_000 * 10 ** 9)) if k % 5 else rnd.randrange(1_600_000_000, 2_100_000_000)
    os.utime(f, (v, v))
    again = pic_v(os.stat(f).st_mtime_ns)
    if again != v or json.dumps(again) != json.dumps(v):
        off.append((v, again))
check(not off, f"5000 versions given back as the picture's time: the same version again, a whole number stays whole ({off[:3]})")

# ---- who labels; the redo tail cut by a new step
step_files = sorted(os.listdir(os.path.join(hd, "001")))
jobs.edit(jid, "001", [{"id": 1, "tr": "An agent's line"}], who="agent")
s = H(jid, "001")["steps"]
check(len(s) == 1 and s[0]["who"] == "agent" and s[0]["id"] == "s0002", f"agent edit: who agent; the undone step went ({s})")
check(not any(f.startswith("s0001.") for f in os.listdir(os.path.join(hd, "001"))) and any(f.startswith("s0001.") for f in step_files),
      "the undone step's files are gone")
jobs.edit(jid, "001", [{"id": 1, "tr": "Said to be the model"}], who="model")
check(H(jid, "001")["steps"][-1]["who"] == "user", "who model from outside: user")
n_steps = len(H(jid, "001")["steps"])
jobs.edit(jid, "001", [{"id": 1, "tr": "Said to be the model"}])
check(len(H(jid, "001")["steps"]) == n_steps, "an edit that changes nothing: no step")

# ---- frames
jobs.edit(jid, "001", [{"id": 2, "box": [100, 100, 300, 300]}])
s = H(jid, "001")["steps"][-1]
check(s["what"] == "frames" and s["n"] == 1, f"a line frame: step frames, n 1 ({s})")
before = text(jid, "001")
jobs.edit(jid, "001", [], panels=[[0, 0, 400, 1100], [400, 0, 800, 1100]])
check(H(jid, "001")["steps"][-1]["what"] == "frames" and "panels_user" in text(jid, "001")[0], "panel frames: step frames")
n = nlog(jid)
jobs.history_step(jid, "001", "undo")
check(text(jid, "001") == before and "panels_user" not in text(jid, "001")[0] and cmds(jid, n) == [("typeset", ["001"])],
      "undo of panel frames: the order and frames back, lettered only")

# ---- a keep flag: erased again
jobs.edit(jid, "002", [{"id": 1, "keep": True}])
n = nlog(jid)
jobs.history_step(jid, "002", "undo")
check(not text(jid, "002")[1]["units"]["1"].get("keep") and cmds(jid, n) == [("inpaint", ["002"]), ("typeset", ["002"])]
      and gate.holder is None, "undo of a keep flag: erased again, then lettered")
n = nlog(jid)
jobs.history_step(jid, "002", "redo")
check(text(jid, "002")[1]["units"]["1"]["keep"] is True and cmds(jid, n) == [("inpaint", ["002"]), ("typeset", ["002"])],
      "redo of it: erased again too")

# ---- the model: lines translated again (locked while they wait), a page translated again
hold(True)
jbusy = jobs.create("busy", [], [("1.png", page_png()), ("2.png", page_png())], {})
check(wait_for(lambda: jobs.current == jbusy, 60), "another project keeps the queue busy")
jobs.edit(jid, "002", [{"id": 2, "tr": "Hand text two"}])   # so that the model's answer differs from what is there
n_steps = len(H(jid, "002")["steps"])
r = jobs.edit(jid, "002", [{"id": 2, "retranslate": True}])
v = H(jid, "002")
check(r == {"queued": 1} and len(v["steps"]) == n_steps and v["locked"] == "waiting", "🈂 a line only: no user step; locked waiting")
check(code(jobs.history_step, jid, "002", "undo") == ("history_locked", 409, "waiting") and H(jid, "001")["locked"] == "",
      "undo refused while it waits; the other page is free")
check(jobs.detail(jid)["pages"][1]["hist"]["locked"] == "waiting", "detail hist: waiting")
hold(False)
check(until(jbusy, ("done",)) and until(jid, ("done",)), "both projects done")
s = H(jid, "002")["steps"]
check(len(s) == n_steps + 1 and s[-1]["who"] == "model" and s[-1]["what"] == "line" and s[-1]["n"] == 1 and H(jid, "002")["locked"] == "",
      f"the model's step: line, n 1 ({s[-1]})")
jobs.edit(jid, "002", [{"id": 2, "src": "なおした文", "retranslate": True}])
check(until(jid, ("done",)), "src + retranslate done")
s = H(jid, "002")["steps"]
check([(x["who"], x["what"]) for x in s[-2:]] == [("user", "edit"), ("model", "line")], "src corrected + retranslate: a user step, then the model's")
tr_hand = text(jid, "001")
hold(True)
jbusy2 = jobs.create("busy 2", [], [("1.png", page_png()), ("2.png", page_png())], {})
check(wait_for(lambda: jobs.current == jbusy2, 60), "the queue busy again")
jobs.redo(jid, "001", "translate")
check(H(jid, "001")["locked"] == "waiting", "a page re-translate waiting in the queue: locked waiting")
hold(False)
check(until(jbusy2, ("done",)) and until(jid, ("done",)), "done again")
s = H(jid, "001")["steps"][-1]
check(s["who"] == "model" and s["what"] == "retranslate" and "n" not in s, f"the page re-translate: a model step ({s})")
jobs.history_step(jid, "001", "undo")
check(text(jid, "001") == tr_hand, "undo of the model's re-translate: the hand lines back")
jobs.history_step(jid, "001", "redo")

# ---- an old project (no history) re-read with other line ids: lazy base, undo puts the older reading back
j2 = jobs.create("Made-up old", [], [("1.png", page_png())], {"src": "ja", "dst": "en"})
check(until(j2, ("done",)), "second project done")
shutil.rmtree(jobs.path(j2, "hist"))
check(H(j2, "001")["locked"] == "" and H(j2, "001")["steps"] == [], "a project from before the history: unlocked, no steps")
lay, tr = text(j2, "001")
for u in lay["units"]:
    u["id"] += 10
tr["units"] = {str(int(k) + 10): v for k, v in tr["units"].items()}
with open(jobs.path(j2, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump(lay, f, ensure_ascii=False)
with open(jobs.path(j2, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump(tr, f, ensure_ascii=False)
w, h = lay["w"], lay["h"]
old_mask = io.BytesIO()
Image.new("I", (w, h), 7).save(old_mask, "PNG")
with open(jobs.path(j2, "masks", "001_text.png"), "wb") as f:
    f.write(old_mask.getvalue())
old = text(j2, "001")
jobs.redo(j2, "001", "read")
check(os.path.isfile(jobs.path(j2, "hist", "001", "base.text.json")), "redo: the base taken before the files went (lazy)")
check(until(j2, ("done",)), "re-read done")
s = H(j2, "001")["steps"]
check(len(s) == 1 and s[0]["who"] == "model" and s[0]["what"] == "reread" and [u["id"] for u in text(j2, "001")[0]["units"]] == [1, 2, 3],
      f"re-read: a model step, the new reading's ids ({s})")
new_mask = open(jobs.path(j2, "masks", "001_text.png"), "rb").read()
n = nlog(j2)
jobs.history_step(j2, "001", "undo")
check(text(j2, "001") == old and [u["id"] for u in jobs.detail(j2)["pages"][0]["units"]] == [11, 12, 13],
      "undo of the re-read: the older reading (ids 11 – 13) back")
check(open(jobs.path(j2, "masks", "001_text.png"), "rb").read() == old_mask.getvalue()
      and cmds(j2, n) == [("inpaint", ["001"]), ("typeset", ["001"])], "… with its masks; erased again and lettered")
check(code(jobs.history_step, j2, "001", "undo") == ("no_undo", 409, ""), "nothing below the base")
jobs.history_step(j2, "001", "redo")
check([u["id"] for u in text(j2, "001")[0]["units"]] == [1, 2, 3] and open(jobs.path(j2, "masks", "001_text.png"), "rb").read() == new_mask,
      "redo: the new reading and its masks again")

# ---- a drawing step and text steps interleaved (the Jobs calls behind the draw routes)
ch2 = jobs.path(j2)
W, Hh = draw.page_size(ch2, "001")
red, blue = layer(W, Hh, (255, 0, 0, 128)), layer(W, Hh, (0, 0, 255, 128))
r1 = jobs.draw_write(j2, "001", "user", 0, [], red, n=4)
jobs.edit(j2, "001", [{"id": 1, "tr": "Text between two drawings"}])
t_mid = text(j2, "001")
r2 = jobs.draw_write(j2, "001", "agent", r1["rev"], draw.KEEP, blue)
s = H(j2, "001")["steps"]
check([(x["who"], x["what"], x.get("n")) for x in s[-3:]] == [("user", "draw", 4), ("user", "edit", 1), ("agent", "draw", None)],
      f"draw, edit, draw: three steps with their labels ({[(x['who'], x['what']) for x in s[-3:]]})")


def mul():
    try:
        with open(draw.part_path(ch2, "001", "mul"), "rb") as f:
            return f.read()
    except OSError:
        return None


n = nlog(j2)
jobs.history_step(j2, "001", "undo")
check(mul() == red and draw.read(ch2, "001")["rev"] == r2["rev"] + 1 and cmds(j2, n) == [], "undo the drawing: the first one back, rev up, no lettering")
jobs.history_step(j2, "001", "undo")
check(mul() == red and text(j2, "001")[1]["units"]["1"]["tr"] != "Text between two drawings", "undo the text: the drawing stays")
jobs.history_step(j2, "001", "undo")
check(mul() is None and draw.rev(ch2, "001") == 0 and draw.read(ch2, "001")["rev"] == r2["rev"] + 2, "undo the first drawing: none, rev still up")
for _ in range(3):
    jobs.history_step(j2, "001", "redo")
check(mul() == blue and text(j2, "001") == t_mid, "three redos: all back")
check(jobs.draw_can_undo(j2, "001"), "the drawing alias can undo (the newest step is a drawing)")
rv = jobs.draw_undo(j2, "001")
check(rv == {"rev": draw.read(ch2, "001")["rev"]} and mul() == red, "the alias undoes the newest drawing step")
check(code(jobs.draw_undo, j2, "001") == ("no_undo", 409, "") and not jobs.draw_can_undo(j2, "001"), "a second alias undo: no_undo (one level)")
jobs.history_step(j2, "001", "redo")
jobs.edit(j2, "001", [{"id": 1, "tr": "Text last"}])
check(code(jobs.draw_undo, j2, "001") == ("no_undo", 409, ""), "the alias with a text step newest: no_undo")
try:
    jobs.draw_undo(j2, "001", 1)
    check(False, "the alias with an old base_rev: stale")
except draw.Stale:
    check(True, "the alias with an old base_rev: stale")
jobs.draw_clear(j2, "001", "user")
check(H(j2, "001")["steps"][-1]["what"] == "draw_clear", "clear: a draw_clear step")
n_steps = len(H(j2, "001")["steps"])
jobs.draw_clear(j2, "001", "user")
check(len(H(j2, "001")["steps"]) == n_steps, "clearing nothing: no step")

# ---- 30 steps: older ones fold into the base
for i in range(1, 33):
    jobs.edit(j2, "001", [{"id": 1, "tr": f"line {i}"}])
v = H(j2, "001")
names = os.listdir(jobs.path(j2, "hist", "001"))
ids = {f.split(".")[0] for f in names}
check(len(v["steps"]) == 30 and v["cursor"] == 30 and v["steps"][-1]["n"] == 1, f"32 more edits: 30 steps kept ({len(v['steps'])})")
check(ids == {"base"} | {x["id"] for x in v["steps"]} and not any(f.endswith(".tmp") for f in names),
      "the folded steps' files are gone (moved into the base)")
for _ in range(30):
    jobs.history_step(j2, "001", "undo")
check(text(j2, "001")[1]["units"]["1"]["tr"] == "line 2" and code(jobs.history_step, j2, "001", "undo") == ("no_undo", 409, ""),
      "30 undos: back at the base = the last folded step (line 2); nothing below it")
check(mul() is None and draw.rev(ch2, "001") == 0, "… and the drawing as at the base (cleared)")
jobs.edit(j2, "001", [{"id": 1, "tr": "after all"}])
v = H(j2, "001")
check(len(v["steps"]) == 1 and v["cursor"] == 1 and len(os.listdir(jobs.path(j2, "hist", "001"))) < 12,
      "a new step after 30 undos: the tail of 30 is gone with its files")

# ---- a 🔎 / 🈂 that did not end (⏹ Stop, a failed run): the page is not locked; ↶ Undo calls it off
j3 = jobs.create("Made-up stopped", [], [("1.png", page_png()), ("2.png", page_png())], {"src": "ja", "dst": "en"})
check(until(j3, ("done",)), "a third project done")
jobs.edit(j3, "001", [{"id": 1, "tr": "My line"}])
mine = text(j3, "001")
hold(True)
jb3 = jobs.create("busy 3", [], [("1.png", page_png()), ("2.png", page_png())], {})
check(wait_for(lambda: jobs.current == jb3, 60), "the queue busy a third time")
jobs.redo(j3, "001", "read")   # waits behind the busy project; its files go at once
check(H(j3, "001")["locked"] == "waiting" and not os.path.isfile(jobs.path(j3, "out", "001.png")),
      "🔎 Re-read page waiting in the queue: locked waiting, the picture gone")
jobs.stop(j3)                  # ⏹ before it ran
hold(False)
check(until(jb3, ("done",)), "the busy project done")
v = H(j3, "001")
check(state(j3) == "stopped" and v["locked"] == "" and v["can_undo"] is True and v.get("pending") == "read" and v["cursor"] == 1,
      f"stopped: the page is not locked; ↶ is offered, pending read ({v['locked']!r}, {v.get('pending')!r})")
d = jobs.detail(j3)["pages"]
check(d[0]["hist"] == {"undo": True, "redo": False, "locked": "", "n": 1, "pending": "read"} and "pending" not in d[1]["hist"],
      "detail hist: undo + pending on that page only")
# 💾 Apply there would write a line file of one line, and ▶ Continue would then skip the model: refused, nothing written
try:
    jobs.edit(j3, "001", [{"id": 1, "tr": "Hand fix"}])
    refused = None
except PageWaiting as e:
    refused = e
check(refused is not None and refused.code == "page_waiting" and str(refused) == PAGE_WAITS
      and not os.path.isfile(jobs.path(j3, "trans", "001.json")) and jobs.read(j3).get("redo") == [{"page": "001", "what": "read"}]
      and len(H(j3, "001")["steps"]) == 1, "💾 Apply on a page whose re-read never ran: refused (page_waiting), nothing written")
n = nlog(j3)
v = jobs.history_step(j3, "001", "undo")
check(v.get("cancelled") == "read" and v["cursor"] == 1 and "pending" not in v
      and [(x["who"], x["what"], x["undone"]) for x in v["steps"]] == [("user", "edit", False)],
      "↶ calls the re-read off: no step moved, no model step made")
check(text(j3, "001") == mine and os.path.isfile(jobs.path(j3, "out", "001.png")) and cmds(j3, n) == [("inpaint", ["001"]), ("typeset", ["001"])]
      and jobs.read(j3).get("redo") == [] and state(j3) == "stopped", "the page as before the re-read: my line, erased and lettered again")
v = jobs.history_step(j3, "001", "undo")
check(v["cursor"] == 0 and "cancelled" not in v and text(j3, "001")[1]["units"]["1"]["tr"] != "My line", "↶ again: now my edit is undone")
jobs.history_step(j3, "001", "redo")
# a 🈂 Re-translate page whose lettering fails after the model's part: failed, not locked; ↶ keeps the model's finished
# lines as its step and undoes that step (↷ brings them back), never throws them away
os.environ["FAKE_WORKER_FAIL"] = "typeset"
jobs.redo(j3, "001", "translate")
check(until(j3, ("failed",)), "the re-translate's run failed (lettering)")
os.environ.pop("FAKE_WORKER_FAIL", None)
model_text = text(j3, "001")
v = H(j3, "001")
k = v["cursor"]
check(v["locked"] == "" and v.get("pending") == "translate" and not os.path.isfile(jobs.path(j3, "out", "001.png"))
      and model_text != mine and v["can_undo"] and not v["can_redo"] and jobs.detail(j3)["pages"][0]["hist"]["redo"] is False,
      "failed: not locked, pending translate, no picture, the model's lines on disk; ↷ not offered")
check(code(jobs.history_step, j3, "001", "redo") == ("no_redo", 409, "") and text(j3, "001") == model_text
      and jobs.read(j3).get("redo") == [{"page": "001", "what": "translate"}], "↷ there: no_redo, nothing changed")
v = jobs.history_step(j3, "001", "undo")
check("cancelled" not in v and v["cursor"] == k and [(x["who"], x["what"], x["undone"]) for x in v["steps"][-2:]]
      == [("user", "edit", False), ("model", "retranslate", True)] and "pending" not in v,
      f"↶ after the failed run: the model's finished lines became its step, and that step is undone ({v['steps'][-2:]})")
check(text(j3, "001") == mine and os.path.isfile(jobs.path(j3, "out", "001.png")) and jobs.read(j3).get("redo") == [],
      "… my line and its picture back, nothing left asked of the model")
v = jobs.history_step(j3, "001", "redo")
check(text(j3, "001") == model_text and v["cursor"] == k + 1 and os.path.isfile(jobs.path(j3, "out", "001.png")),
      "↷ brings the model's lines back, lettered")
jobs.history_step(j3, "001", "undo")
# lines sent to the model, then ⏹: the marks are called off the same way
jobs.edit(j3, "002", [{"id": 1, "tr": "Second page"}])
hold(True)
jb4 = jobs.create("busy 4", [], [("1.png", page_png()), ("2.png", page_png())], {})
check(wait_for(lambda: jobs.current == jb4, 60), "the queue busy a fourth time")
r = jobs.edit(j3, "002", [{"id": 1, "retranslate": True}])
check(r == {"queued": 1} and H(j3, "002")["locked"] == "waiting", "🈂 this line waiting: locked")
jobs.stop(j3)
hold(False)
check(until(jb4, ("done",)), "the fourth busy project done")
v = H(j3, "002")
check(v["locked"] == "" and v.get("pending") == "line" and v["can_undo"], "stopped with a marked line: not locked, pending line")
v = jobs.history_step(j3, "002", "undo")
t2 = text(j3, "002")[1]["units"]
check(v.get("cancelled") == "line" and t2["1"]["tr"] == "Second page" and not any(u.get("redo") for u in t2.values())
      and jobs.read(j3).get("redo") == [] and v["cursor"] == 1, "↶ calls the marked line off: the mark gone, my text kept, no step moved")

# ---- a run cut off after the model's line: the model's work is its own step, never part of the next hand edit
jobs.edit(j3, "002", [{"id": 1, "tr": "Hand one"}])
os.environ["FAKE_WORKER_FAIL"] = "typeset"
jobs.edit(j3, "002", [{"id": 1, "retranslate": True}])   # the run translates line 1, then its lettering fails
check(until(j3, ("failed",)), "the run failed after the model's line")
os.environ.pop("FAKE_WORKER_FAIL", None)
model_line = text(j3, "002")[1]["units"]["1"]["tr"]
v = H(j3, "002")
check(model_line != "Hand one" and v["locked"] == "" and "pending" not in v, "the model's line is in; the page is not locked")
k = len(v["steps"])
jobs.edit(j3, "002", [{"id": 2, "tr": "Hand two"}])
s = H(j3, "002")["steps"]
check(len(s) == k + 2 and [(x["who"], x["what"]) for x in s[-2:]] == [("model", "line"), ("user", "edit")] and s[-1].get("n") == 1,
      f"the hand edit: first the model's step, then mine ({[(x['who'], x['what']) for x in s[-2:]]})")
jobs.history_step(j3, "002", "undo")
t2 = text(j3, "002")[1]["units"]
check(t2["1"]["tr"] == model_line and t2["2"]["tr"] != "Hand two", "↶ my edit: the model's line stays")
jobs.history_step(j3, "002", "undo")
check(text(j3, "002")[1]["units"]["1"]["tr"] == "Hand one", "↶ the model's step: my earlier line back")
jobs.history_step(j3, "002", "redo")
jobs.history_step(j3, "002", "redo")
jobs.resume(j3)
check(until(j3, ("done",)) and len(H(j3, "002")["steps"]) == k + 2 and jobs.read(j3).get("redo") == [],
      "▶ Continue afterwards: done, no second model step")

# ---- lettering that fails outside a run (↶, 💾 Apply): the project does not stay "lettering"
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs.history_step(j3, "002", "undo")
    failed = False
except history.HistoryError:
    failed = False
except Exception:
    failed = True
os.environ.pop("FAKE_WORKER_FAIL", None)
j = jobs.read(j3)
check(failed and j["state"] == "failed" and "page 002" in (j.get("error") or "") and not os.path.isfile(jobs.path(j3, "out", "002.png"))
      and H(j3, "002")["locked"] == "" and H(j3, "001")["locked"] == "",
      f"↶ whose lettering fails: the project says failed with the page, nothing stays locked ({j['state']})")
want = text(j3, "002")
jobs.resume(j3)
check(until(j3, ("done",)) and os.path.isfile(jobs.path(j3, "out", "002.png")) and text(j3, "002") == want,
      "▶ Continue letters that page again from the text in force")
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs.edit(j3, "002", [{"id": 2, "tr": "Fails to letter"}])
    failed = False
except Exception:
    failed = True
os.environ.pop("FAKE_WORKER_FAIL", None)
check(failed and state(j3) == "failed" and H(j3, "002")["locked"] == "" and H(j3, "002")["steps"][-1]["who"] == "user",
      "💾 Apply whose lettering fails: failed, not locked, the step is kept")
jobs.resume(j3)
check(until(j3, ("done",)) and text(j3, "002")[1]["units"]["2"]["tr"] == "Fails to letter" and os.path.isfile(jobs.path(j3, "out", "002.png")),
      "▶ Continue letters the edit")

# ---- one page job at a time, and never beside the project's run
jobs.page_work.add(j3)   # as if another request were lettering a page of this project
check(code(jobs.history_step, j3, "002", "undo") == ("history_locked", 409, "running") and H(j3, "001")["locked"] == "running",
      "a second request while a page is lettered: history_locked running")
try:
    jobs.edit(j3, "001", [{"id": 1, "tr": "Not now"}])
    refused = False
except ValueError as e:
    refused = "being worked on" in str(e)
check(refused and text(j3, "001")[1]["units"]["1"]["tr"] != "Not now", "… and 💾 Apply is told to wait")
try:
    jobs.redo(j3, "001", "translate")
    refused = False
except ValueError as e:
    refused = "being worked on" in str(e)
check(refused and os.path.isfile(jobs.path(j3, "trans", "001.json")) and os.path.isfile(jobs.path(j3, "out", "001.png"))
      and not jobs.read(j3).get("redo"), "… and 🈂 Re-translate page too: the page's files stay under the request's work")
jobs.resume(j3)   # the run is next in the queue: it waits for the page job
check(wait_for(lambda: jobs.current == j3, 60) and state(j3) == "queued", "the project's run waits for the request's page job")
n = nlog(j3)
time.sleep(0.3)
check(nlog(j3) == n, "… nothing of the run started meanwhile")
with jobs.cv:
    jobs.page_work.discard(j3)
    jobs.cv.notify_all()
check(until(j3, ("done",)), "then the run goes on")
jobs.redo(j3, "001", "translate")
check(until(j3, ("done",)) and H(j3, "001")["steps"][-1]["what"] == "retranslate", "the re-translate asked afterwards: the page re-translated")

# ---- the step the caller means (its list's next one to undo / redo): another one is refused and nothing changes
v = H(j3, "001")
top, t_before = v["steps"][v["cursor"] - 1]["id"], text(j3, "001")
check(code(jobs.history_step, j3, "001", "undo", "s9999") == ("no_undo", 409, "") and text(j3, "001") == t_before
      and H(j3, "001")["cursor"] == v["cursor"], "↶ naming another step: no_undo, nothing changed")
v2 = jobs.history_step(j3, "001", "undo", top)
check(v2["cursor"] == v["cursor"] - 1 and v2["steps"][v["cursor"] - 1]["undone"], "↶ naming the newest step: that step undone")
check(code(jobs.history_step, j3, "001", "redo", "s9999") == ("no_redo", 409, "") and H(j3, "001")["cursor"] == v["cursor"] - 1,
      "↷ naming another step: no_redo, nothing changed")
v3 = jobs.history_step(j3, "001", "redo", top)
check(v3["cursor"] == v["cursor"] and text(j3, "001") == t_before, "↷ naming the oldest undone step: it is back")
check(code(jobs.history_step, j3, "001", "redo", top) == ("no_redo", 409, ""), "↷ naming a step that is applied: no_redo")
try:
    jobs.history_step(j3, "001", "undo", "../x")
    bad = False
except history.HistoryError:
    bad = False
except ValueError:
    bad = True
check(bad and H(j3, "001")["cursor"] == v["cursor"], "a step that is not a step id: refused (ValueError)")

# ---- text on disk with no step for it and nothing pending (a store write that stopped half-way): kept as a user step,
# never credited to the model
tp2 = jobs.path(j3, "trans", "002.json")
tr2 = rj(tp2)
before2 = tr2["units"]["1"]["tr"]
tr2["units"]["1"]["tr"] = "Written without a step"
with open(tp2, "w", encoding="utf-8") as f:
    json.dump(tr2, f, ensure_ascii=False)
v = jobs.history_step(j3, "002", "undo")
s = v["steps"]
check([(x["who"], x["what"], x.get("n"), x["undone"]) for x in s[-1:]] == [("user", "edit", 1, True)]
      and text(j3, "002")[1]["units"]["1"]["tr"] == before2, f"↶ over it: it became a user edit step first, then undone ({s[-1]})")
jobs.history_step(j3, "002", "redo")
check(text(j3, "002")[1]["units"]["1"]["tr"] == "Written without a step", "↷: it is back")

# ---- a redo whose saved text is unreadable: no_redo (not no_undo)
jobs.history_step(j3, "002", "undo")
v = H(j3, "002")
sp = jobs.path(j3, "hist", "002", v["steps"][v["cursor"]]["id"] + ".text.json")
with open(sp, "rb") as f:
    keep_snap = f.read()
with open(sp, "w", encoding="utf-8") as f:
    f.write("not json")
check(code(jobs.history_step, j3, "002", "redo") == ("no_redo", 409, "") and H(j3, "002")["cursor"] == v["cursor"],
      "↷ whose saved text is broken: no_redo, the cursor stays")
with open(sp, "wb") as f:
    f.write(keep_snap)
jobs.history_step(j3, "002", "redo")

# ---- a step id that is not one of ours never reaches a file name
ip = jobs.path(j3, "hist", "001.json")
idx = rj(ip)
good = len(idx["steps"])
idx["steps"].append({"id": "../../../x", "who": "user", "what": "edit", "t": 0, "parts": ["text"]})
idx["steps"].append({"id": "s12", "who": "user", "what": "edit", "t": 0, "parts": ["text"]})
with open(ip, "w", encoding="utf-8") as f:
    json.dump(idx, f)
v = H(j3, "001")
check(len(v["steps"]) == good and all(history.STEP_ID.match(x["id"]) for x in v["steps"]), "an index with foreign step ids: those steps are not read")

# ---- a fold stopped after it moved the oldest step's files onto the base's and before the index was saved: the next
# fold of that step keeps the base's files (they hold that step's state now)
fch = os.path.join(root, "fold", "ch")
for d in ("out", "layout", "trans"):
    os.makedirs(os.path.join(fch, d))
with open(os.path.join(fch, "out", "001.png"), "wb") as f:
    f.write(b"x")
with open(os.path.join(fch, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"w": 10, "h": 10, "units": [{"id": 1, "src": "a"}]}, f)


def put_line(t):
    with open(os.path.join(fch, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {"1": {"src": "a", "tr": t}}, "names": {}}, f)


fh = history.History(fch, drawings=False)
put_line("line 0")
fh.ensure_base("001")
for i in range(1, 31):
    put_line(f"line {i}")
    fh.record("001", "user", "edit", ["text"])
fd = os.path.join(fch, "hist", "001")
os.replace(os.path.join(fd, "s0001.text.json"), os.path.join(fd, "base.text.json"))   # the stop: moved, index not saved
put_line("line 31")
fh.record("001", "user", "edit", ["text"])   # folds s0001 again
undos = 0
while True:
    try:
        fh.move("001", True)
        undos += 1
    except history.HistoryError as e:
        last = e.code
        break
with open(os.path.join(fch, "trans", "001.json"), encoding="utf-8") as f:
    bottom = json.load(f)["units"]["1"]["tr"]
check(os.path.isfile(os.path.join(fd, "base.text.json")) and undos == 30 and last == "no_undo" and bottom == "line 1",
      f"a fold run again after a stop keeps the base's text: 30 undos reach line 1 ({undos}, {bottom})")
# a whole fold still drops the base's mask the folded step (a re-read) does not have, and takes the step's own
os.makedirs(os.path.join(fch, "masks"))
for kind, b in (("text", b"base text mask"), ("bubbles", b"base bubbles mask")):
    with open(os.path.join(fch, "masks", f"002_{kind}.png"), "wb") as f:
        f.write(b)
with open(os.path.join(fch, "out", "002.png"), "wb") as f:
    f.write(b"x")
shutil.copyfile(os.path.join(fch, "layout", "001.json"), os.path.join(fch, "layout", "002.json"))
shutil.copyfile(os.path.join(fch, "trans", "001.json"), os.path.join(fch, "trans", "002.json"))
fh.ensure_base("002")
os.remove(os.path.join(fch, "masks", "002_bubbles.png"))
with open(os.path.join(fch, "masks", "002_text.png"), "wb") as f:
    f.write(b"re-read text mask")
for i in range(1, 32):
    with open(os.path.join(fch, "trans", "002.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {"1": {"src": "a", "tr": f"page two {i}"}}, "names": {}}, f)
    fh.record("002", "model" if i == 1 else "user", "reread" if i == 1 else "edit", ["text"], masks=i == 1)
fd2 = os.path.join(fch, "hist", "002")
with open(os.path.join(fd2, "base.mask_text.png"), "rb") as f:
    folded_mask = f.read()
check(sorted(n for n in os.listdir(fd2) if n.startswith("base.")) == ["base.mask_text.png", "base.text.json"]
      and folded_mask == b"re-read text mask", "a whole fold: the step's mask replaces the base's, the base's other mask goes")

# ---- the two kinds of a multi-page edit (find and replace, a name change); an index from before them reads as it did
# `addbox` (➕ a text box a person adds, SPEC_AddTextBox) is a text step like the four before it: it sits with them, so
# the pin below grows by that one name and the other kinds keep their order.
# `letter` (lines' own lettering set or removed, nothing else) comes last.
check(history.WHAT[:8] == ("edit", "frames", "line", "retranslate", "reread", "addbox", "draw", "draw_clear")
      and history.WHAT[8:10] == ("replace", "names") and history.WHAT[10:12] == ("hide", "show")
      and history.WHAT[12:] == ("letter",),
      f"WHAT: the seven kinds as before plus addbox, then replace and names, then hide and show, then letter ({history.WHAT})")
put_line("replaced over the project")
s1 = fh.record("001", "agent", "replace", ["text"], 3)
put_line("a name changed")
s2 = fh.record("001", "user", "names", ["text"], 1)
v = fh.view("001")
check(s1 and s2 and [(x["who"], x["what"], x["n"], x["undone"]) for x in v["steps"][-2:]] == [("agent", "replace", 3, False), ("user", "names", 1, False)],
      f"record takes replace and names with their line counts ({v['steps'][-2:]})")
fh.move("001", True)
with open(os.path.join(fch, "trans", "001.json"), encoding="utf-8") as f:
    check(json.load(f)["units"]["1"]["tr"] == "replaced over the project", "a names step is undone like any text step")
try:
    fh.record("001", "user", "rename", ["text"])
    check(False, "an unknown kind refused")
except ValueError as e:
    check(str(e) == "unknown step: rename", "a kind that is none of them is still refused")
os.makedirs(os.path.join(fch, "hist"), exist_ok=True)
with open(os.path.join(fch, "hist", "003.json"), "w", encoding="utf-8") as f:   # an index as an older build wrote it
    json.dump({"v": 1, "seq": 2, "cursor": 1, "base": {"t": 1.0, "parts": ["text"]},
               "steps": [{"id": "s0001", "who": "user", "what": "edit", "n": 2, "t": 2.0, "parts": ["text"]},
                         {"id": "s0002", "who": "model", "what": "retranslate", "t": 3.0, "parts": ["text"]}]}, f)
check(fh.view("003") == {"page": "003", "cursor": 1, "can_undo": True, "can_redo": True, "locked": "",
                         "steps": [{"id": "s0001", "who": "user", "what": "edit", "t": 2.0, "n": 2, "undone": False},
                                   {"id": "s0002", "who": "model", "what": "retranslate", "t": 3.0, "undone": True}]}
      and fh.summary("003") == {"undo": True, "redo": True, "locked": "", "n": 2}, "an index from before the two kinds reads as it did")

# ---- the drawing store: a leftover temp file is never written in place; a kept drawing that is gone is told
keep, target = os.path.join(root, "atom", "kept.bin"), os.path.join(root, "atom", "layer.bin")
os.makedirs(os.path.dirname(keep), exist_ok=True)
with open(keep, "wb") as f:
    f.write(b"kept by the history")
os.link(keep, target + ".tmp")   # what a stop between "link" and "rename" leaves behind
draw._write_atomic(target, b"a new layer")
check(open(keep, "rb").read() == b"kept by the history" and open(target, "rb").read() == b"a new layer",
      "a leftover .tmp link: the new file is written beside it, the kept one is unchanged")
r0 = draw.rev(jobs.path(j3), "001")
try:
    draw.copy_in(jobs.path(j3), "001", os.path.join(root, "atom", "no_such_snapshot"))
    told = False
except draw.DrawError:
    told = True
check(told and draw.rev(jobs.path(j3), "001") == r0, "a kept drawing whose list is gone: refused, the page's drawing untouched")

jobs.shutdown()


# ---- the routes
async def routes():
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    base = f"http://127.0.0.1:{port}"
    hu = f"{base}/api/projects/{jid}/history/001"
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(hu) as r:
                g = await r.json()
            check(r.status == 200 and set(g) == {"page", "cursor", "steps", "can_undo", "can_redo", "locked"}
                  and all(set(x) <= {"id", "who", "what", "n", "t", "undone"} for x in g["steps"]), f"GET history: the shape ({sorted(g)})")
            async with s.post(f"{base}/api/projects/{jid}/edit", json={"page": "001", "units": [{"id": 1, "tr": "Through the bridge"}]},
                              headers={history.WHO_HEADER: "agent"}) as r:
                check(r.status == 200, "edit with the who header")
            async with s.post(f"{base}/api/projects/{jid}/edit", json={"page": "001", "units": [{"id": 1, "tr": "In the page"}]},
                              headers={history.WHO_HEADER: "model"}) as r:
                pass
            async with s.get(hu) as r:
                g = await r.json()
            check([x["who"] for x in g["steps"][-2:]] == ["agent", "user"], "header agent -> agent; anything else -> user")
            c0 = g["cursor"]
            async with s.post(hu + "/undo", json={}) as r:
                u = await r.json()
            check(r.status == 200 and u["cursor"] == c0 - 1 and u["steps"][-1]["undone"] is True and u["can_redo"], "POST undo -> the history after it")
            async with s.post(hu + "/redo", json={}) as r:
                u = await r.json()
            check(r.status == 200 and u.get("cursor") == c0 and not u["can_redo"], f"POST redo -> the step back ({r.status} {u})")
            async with s.post(hu + "/redo", json={}) as r:
                e = await r.json()
            check(r.status == 409 and e.get("code") == "no_redo" and "error" in e, "nothing to redo: 409 no_redo")
            # {step}: the step the page means
            newest = u["steps"][u["cursor"] - 1]["id"]
            async with s.post(hu + "/undo", json={"step": "s9999"}) as r:
                e = await r.json()
            check(r.status == 409 and e.get("code") == "no_undo", f"POST undo naming another step: 409 no_undo ({r.status} {e})")
            async with s.post(hu + "/undo", json={"step": newest}) as r:
                u2 = await r.json()
            check(r.status == 200 and u2["cursor"] == c0 - 1, "POST undo {step} naming the newest step: undone")
            async with s.post(hu + "/redo", json={"step": newest}) as r:
                u2 = await r.json()
            check(r.status == 200 and u2["cursor"] == c0, "POST redo {step}: back")
            async with s.post(hu + "/undo", json={"step": "../x"}) as r:
                e = await r.json()
            check(r.status == 400 and "error" in e, f"a step that is not a step id: 400 ({r.status})")
            async with s.post(hu + "/jump", json={}) as r:
                check(r.status == 404, "unknown history action: 404")
            async with s.post(hu + "/undo", data="x", headers={"Content-Type": "text/plain"}) as r:
                check(r.status == 415 and (await r.json()).get("code") == "bad_content_type", "a body not as JSON: 415")
            async with s.post(hu + "/undo", json={}, headers={"Origin": "https://elsewhere.example"}) as r:
                check(r.status == 403 and (await r.json()).get("code") == "bad_origin", "another site's undo: 403 bad_origin")
            async with s.get(f"{base}/api/projects/{jid}/history/009") as r:
                e = await r.json()
            check(r.status == 404 and e.get("code") == "no_page", "unknown page: 404 no_page")
            async with s.get(f"{base}/api/projects/{jid}/history/..%2Fjob") as r:
                check(r.status == 404, "a page name with a path: 404")
            async with s.get(f"{base}/api/projects/20990101-000000_none/history/001") as r:
                check(r.status == 404 and "error" in await r.json(), "unknown project: 404")
            J = app["jobs_for"]("local")
            J.page_work.add(jid)   # as while a request letters a page of the project
            async with s.post(f"{base}/api/projects/{jid}/history/002/undo", json={}) as r:
                e = await r.json()
            check(r.status == 409 and e.get("code") == "history_locked" and e.get("locked") == "running", f"locked: 409 history_locked {{locked}} ({e})")
            async with s.get(f"{base}/api/projects/{jid}") as r:
                det = await r.json()
            check(det["pages"][1]["hist"]["locked"] == "running" and set(det["pages"][0]["hist"]) == {"undo", "redo", "locked", "n"},
                  "detail: each page's hist")
            J.page_work.discard(jid)
            # a 🈂 Re-translate page that was asked and never ran (the project is not queued): ↶ calls it off
            jp = os.path.join(J.path(jid), "job.json")
            job = rj(jp)
            job["redo"] = [{"page": "002", "what": "translate"}]
            with open(jp, "w", encoding="utf-8") as f:
                json.dump(job, f)
            os.remove(J.path(jid, "trans", "002.json"))   # (what the re-translate takes away at once)
            async with s.get(f"{base}/api/projects/{jid}/history/002") as r:
                g2 = await r.json()
            check(g2["locked"] == "" and g2["can_undo"] is True and g2.get("pending") == "translate", f"GET history: pending translate, ↶ offered ({g2.get('pending')})")
            async with s.post(f"{base}/api/projects/{jid}/edit", json={"page": "002", "units": [{"id": 1, "tr": "Too early"}]}) as r:
                e = await r.json()
            check(r.status == 409 and e == {"error": PAGE_WAITS, "code": "page_waiting"} and not os.path.isfile(J.path(jid, "trans", "002.json")),
                  f"💾 Apply there: 409 page_waiting, nothing written ({r.status} {e})")
            async with s.post(f"{base}/api/projects/{jid}/history/002/undo", json={}) as r:
                u = await r.json()
            check(r.status == 200 and u.get("cancelled") == "translate" and u["cursor"] == g2["cursor"] and "pending" not in u
                  and rj(jp).get("redo") == [], f"POST undo there: cancelled translate, no step moved ({r.status})")
            # the drawing routes: a step each; the alias
            du = f"{base}/api/projects/{jid}/draw/001"
            async with s.get(du) as r:
                g = await r.json()
            check(g["undo"] is False, "GET draw: undo false (the newest step is a text step)")
            pw, ph = g["size"]
            body = {"base_rev": g["rev"], "mul": base64.b64encode(layer(pw, ph, (0, 255, 0, 90))).decode(), "n": 3}
            async with s.put(du, json=body, headers={history.WHO_HEADER: "agent"}) as r:
                p = await r.json()
            async with s.get(hu) as r:
                st = (await r.json())["steps"][-1]
            check(r.status == 200 and st["who"] == "agent" and st["what"] == "draw" and st["n"] == 3, f"PUT draw: an agent draw step, n 3 ({st})")
            async with s.get(du) as r:
                check((await r.json())["undo"] is True, "GET draw: undo true now")
            async with s.post(du + "/undo", json={}) as r:
                u = await r.json()
            check(r.status == 200 and u == {"rev": p["rev"] + 1}, f"the old undo route: {{rev}} ({u})")
            async with s.post(du + "/undo", json={}) as r:
                check(r.status == 409 and (await r.json()).get("code") == "no_undo", "again: 409 no_undo")
            async with s.post(hu + "/redo", json={}) as r:
                check(r.status == 200, "the history redoes the drawing step")
            async with s.delete(du) as r:
                check(r.status == 200 and (await r.json())["removed"] is True, "DELETE draw")
            async with s.get(hu) as r:
                check((await r.json())["steps"][-1]["what"] == "draw_clear", "DELETE: a draw_clear step")
    finally:
        await runner.cleanup()


asyncio.run(routes())

# ---- headless: the calls the hosted job uses
ses = headless.Session(cfg, user="local", log=lambda *a: None)
try:
    ses.edit(jid, "002", [{"id": 1, "tr": "From a task"}], who="agent")
    v = ses.history(jid, "002")
    check(v["steps"][-1]["who"] == "agent" and v["can_undo"], "Session.edit(who=agent); Session.history reads it")
    v = ses.undo(jid, "002")
    check(v["cursor"] == len(v["steps"]) - 1 and v["can_redo"], "Session.undo")
    v = ses.redo(jid, "002")
    check(v["cursor"] == len(v["steps"]), "Session.redo without what = the history's redo")
    check(ses.history(jid, "002", "undo")["cursor"] == len(v["steps"]) - 1, "Session.history(step=undo)")
    try:
        ses.redo(jid, "002", step_id="s9999")
        told = None
    except history.HistoryError as e:
        told = e.code
    v2 = ses.redo(jid, "002", step_id=v["steps"][-1]["id"])
    check(told == "no_redo" and v2["cursor"] == len(v["steps"]), "Session.redo(step_id): another step refused, the right one redone")
    ses.undo(jid, "002", step_id=v["steps"][-1]["id"])
    check(all("hist" in p for p in ses.detail(jid)["pages"]), "headless detail: hist on every page")
    fl = ses.files(jid)
    check(any(f.startswith("hist/") for f in fl) and not any(f.startswith("hist/") and ".draw." in f for f in fl),
          "files(): hist/ listed, the history's drawing copies not")
    try:
        ses.undo(jid, "009")
        check(False, "Session: unknown page refused")
    except history.HistoryError as e:
        check(e.code == "no_page", "Session: unknown page refused (no_page)")
finally:
    ses.close()

# ---------------------------------------------------------------- the locks of folders nobody works on any more
wait_for(lambda: not any(m._locks._held for m in (history, draw, marks)), 30)
check([len(m._locks._held) for m in (history, draw, marks)] == [0, 0, 0],
      "after all of that no folder of a project stays in memory with its lock (history, drawing, marks)")
inside, most, count, order = 0, 0, 0, []


def turns(folder, page, n):
    global inside, most, count
    for _ in range(n):
        with history.page_lock(folder, page):
            inside += 1
            most = max(most, inside)
            with history.page_lock(os.path.join(folder, "."), page):   # (again by the same thread, the path written another way)
                was = count
                time.sleep(0)   # the others get their turn here
                count = was + 1
            inside -= 1


ts = [threading.Thread(target=turns, args=(root, "001", 300)) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
check((most, count) == (1, 2400), f"eight threads, one page: never two inside, however often the lock came and went ({most}, {count})")
go = threading.Event()


def keeps():
    with history.page_lock(root, "002"):
        order.append("other page")
        go.wait(20)


with history.page_lock(root, "001"):
    late = threading.Thread(target=lambda: (turns(root, "001", 1), order.append("same page")))
    late.start()
    wait_for(lambda: history._locks._held[(os.path.realpath(root), "001")][1] == 2, 10)
    other = threading.Thread(target=keeps)
    other.start()
    wait_for(lambda: order, 10)
    check(order == ["other page"] and late.is_alive(), f"another page does not wait, the same one does {order}")
late.join(10)
check(order == ["other page", "same page"] and list(history._locks._held) == [(os.path.realpath(root), "002")],
      f"it goes on afterwards; only the page still held is kept {order}")
go.set()
other.join(10)
check(not history._locks._held, "and that one goes with its thread")
for m, key in ((draw, (root, "001")), (marks, (root,))):
    try:
        with m._lock(*key):
            raise KeyError("made-up")
    except KeyError:
        pass
    check(not m._locks._held, f"{m.__name__}: an error inside gives the lock back too")

fake.stop()
check.done()
