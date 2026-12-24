# SPDX-License-Identifier: AGPL-3.0-only
"""Erased pages kept in memory (transapp/erased.py; Jobs._erased_hold / _erased_back): a change that brings a page back to a
state it was in a moment ago (↶ Undo, ↷ Redo, "keep original" ticked and unticked, a text box removed) gets that state's
erased picture and report back as they were, byte for byte, without the eraser; every other state is erased as before; a
picture that is not this state's (a report that does not name what the state erases, a page that failed) is never kept, a
changed source picture or mask is never answered from memory; the size cap; none where one process runs one project.
Made-up pages and lines, the stand-in worker; no model, no GPU. Usage: <python> tests/test_erased_pages.py"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import erased  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("erased_pages_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for v in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_REPORTS"):
    os.environ.pop(v, None)
P = "001"


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def rb(*parts):
    with open(jobs.path(jid, *parts), "rb") as f:
        return f.read()


def gone():
    """The lines the page's state erases now."""
    lay, tr = rj(jobs.path(jid, "layout", P + ".json")), rj(jobs.path(jid, "trans", P + ".json"))
    kept = erased.state(lay, tr, jobs.read(jid)["options"])[2]
    return [str(u["id"]) for u in lay["units"] if str(u["id"]) not in kept]


shade = [0]


def as_erased():
    """The erased page as a real eraser leaves it for this state: a picture of its own and a report naming its lines (the
    stand-in saves the source picture and no report). -> (picture, report) as bytes."""
    shade[0] += 9
    with Image.open(jobs.path(jid, "clean", P + ".png")) as im:
        size = im.size
    Image.new("RGB", size, (shade[0], 90, 120)).save(jobs.path(jid, "clean", P + ".png"))
    with open(jobs.path(jid, "clean", P + ".json"), "w", encoding="utf-8") as f:
        json.dump({"units": {k: {"ink": shade[0]} for k in gone()}}, f)
    return rb("clean", P + ".png"), rb("clean", P + ".json")


def did(fn):
    """fn() -> the worker commands it cost."""
    n = len(worker_log(jobs.path(jid)))
    fn()
    return [x["cmd"] for x in worker_log(jobs.path(jid))[n:]]


def now():
    return rb("clean", P + ".png"), (rb("clean", P + ".json") if os.path.isfile(jobs.path(jid, "clean", P + ".json")) else b"")


jid = jobs.create("Made-up pages", [], [("1.png", page_png())], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, 60), "a project runs to done")

# ---- keep original: ticked, unticked, ↶, ↷
a = as_erased()
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": True}]))
check(c == ["inpaint", "typeset"], f"a line kept as drawn for the first time: the page is erased again ({c})")
b = as_erased()
check(a != b and "1" not in json.loads(b[1])["units"], "the two states have erased pages of their own")
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": False}]))
check(c == ["typeset"] and now() == a, f"unticked: only lettered, over the very page of before ({c})")
c = did(lambda: jobs.history_step(jid, P, "undo"))
check(c == ["typeset"] and now() == b, f"↶ Undo: the other state's page, only lettered ({c})")
c = did(lambda: jobs.history_step(jid, P, "undo"))
check(c == ["typeset"] and now() == a, f"↶ Undo once more ({c})")
c = did(lambda: jobs.history_step(jid, P, "redo"))
check(c == ["typeset"] and now() == b, f"↷ Redo ({c})")
c = did(lambda: jobs.history_step(jid, P, "undo"))
check(now() == a and jobs.read(jid)["state"] == "done", "back at the start")

# ---- the same as an edit of several pages (here of one)
c = did(lambda: jobs.edit_many(jid, [{"page": P, "units": [{"id": 1, "keep": True}]}], what="edit"))
check(c == ["typeset"] and now() == b, f"an edit of several pages keeps the line as drawn: the page of that state ({c})")
jobs.erased = erased.Pages()
c = did(lambda: jobs.edit_many(jid, [{"page": P, "units": [{"id": 1, "keep": False}]}], what="edit"))
check(c == ["inpaint", "typeset"], f"... with nothing in memory: erased again ({c})")
a = as_erased()
c = did(lambda: jobs.history_step(jid, P, "undo"))
check(c == ["typeset"] and now() == b, f"... and ↶ Undo of it has the page it left ({c})")
c = did(lambda: jobs.history_step(jid, P, "redo"))
check(c == ["typeset"] and now() == a, f"... ↷ Redo too ({c})")

# ---- a text change erases nothing, before and after
c = did(lambda: jobs.edit(jid, P, [{"id": 2, "tr": "A made-up line"}]))
check(c == ["typeset"] and now() == a, f"a text change: lettered only ({c})")

# ---- + Text box, ↶, ↷, ➖
W, H = Image.open(jobs.path(jid, "clean", P + ".png")).size
r = {}
c = did(lambda: r.update(jobs.addbox(jid, P, [W - 60, H - 40, W - 8, H - 8], src="x", tr="A box")))
check("inpaint" not in c, f"an added box: the page is not erased again ({c})")
uid = r["unit"]
d = as_erased()
c = did(lambda: jobs.history_step(jid, P, "undo"))
check("inpaint" not in c and now() == a, f"↶ Undo of the box: the page of before it, only lettered ({c})")
c = did(lambda: jobs.history_step(jid, P, "redo"))
check("inpaint" not in c and now() == d, f"↷ Redo of the box ({c})")
c = did(lambda: jobs.edit(jid, P, [{"id": uid, "remove": True}]))
check("inpaint" not in c and now() == a, f"➖ removed: the page of before it ({c})")
c = did(lambda: jobs.history_step(jid, P, "undo"))
check("inpaint" not in c and now() == d, f"↶ Undo of ➖ ({c})")
c = did(lambda: jobs.history_step(jid, P, "redo"))

# ---- never another state's picture
with open(jobs.path(jid, "clean", P + ".json"), "w", encoding="utf-8") as f:   # a report that does not name line 2
    json.dump({"units": {k: {} for k in gone() if k != "2"}}, f)
jobs.erased = erased.Pages()
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": True}]))
check(not jobs.erased.held, "an erased page whose report does not name what its state erases is not kept")
as_erased()
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": False}]))
check(c == ["inpaint", "typeset"], f"… and the state is erased anew ({c})")
a = as_erased()
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs.edit(jid, P, [{"id": 1, "keep": True}])
    check(False, "a lettering that fails is told")
except Exception:  # noqa: BLE001 - the worker's own fault
    check(True, "a lettering that fails is told")
os.environ.pop("FAKE_WORKER_FAIL")
n = len(jobs.erased.held)
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": False}]))
check(len(jobs.erased.held) == n and c == ["typeset"] and now() == a, f"a page that failed is not kept; the state before it is ({c})")
as_erased()
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": True}]))
as_erased()
sp = next(os.path.join(jobs.path(jid, "src"), f) for f in os.listdir(jobs.path(jid, "src")))
with Image.open(sp) as im:
    im = im.convert("RGB")
im.putpixel((0, 0), (1, 2, 3))
im.save(sp)
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": False}]))
check(c == ["inpaint", "typeset"], f"another source picture: erased anew ({c})")
as_erased()
jobs.edit(jid, P, [{"id": 1, "keep": True}])
as_erased()
mp = jobs.path(jid, "masks", P + "_text.png")
with Image.open(mp) as im:
    im = im.copy()
im.putpixel((0, 0), 1)
im.save(mp)
c = did(lambda: jobs.edit(jid, P, [{"id": 1, "keep": False}]))
check(c == ["inpaint", "typeset"], f"another text mask: erased anew ({c})")
as_erased()
jobs.erased = erased.Pages()
with Image.open(mp) as im:
    im = im.copy()
im.putpixel((1, 0), 1)
im.save(mp)
os.utime(mp, (time.time() + 5,) * 2)   # (a mask written after the page was erased)
jobs.edit(jid, P, [{"id": 2, "tr": "A line over a mask that changed"}])
check(not jobs.erased.held, "a mask changed after the page was erased: that page is another state's, it is not kept")
os.utime(mp, (time.time() - 5,) * 2)
jobs.edit(jid, P, [{"id": 2, "tr": "A line once more"}])
check(len(jobs.erased.held) == 1, "... the same page with a mask older than it is kept")
os.remove(jobs.path(jid, "clean", P + ".png"))
jobs.edit(jid, P, [{"id": 2, "tr": "Another line"}])
check(rj(jobs.path(jid, "trans", P + ".json"))["units"]["2"]["tr"] == "Another line", "a page without an erased picture: nothing is kept, the change goes through")

# ---- the store alone: the oldest goes first, one too big is not kept, the same one is counted once
s = erased.Pages(limit=100)
s.put("a", b"x" * 40, b"r")
s.put("b", b"x" * 40, b"r")
s.get("a")
s.put("c", b"x" * 40, b"r")
check(s.has("a") and not s.has("b") and s.has("c") and s.size == 82, f"the one not used for longest goes ({list(s.held)}, {s.size})")
s.put("d", b"x" * 101, b"")
check(not s.has("d") and s.size == 82, "a picture above the cap is not kept")
s.put("a", b"y" * 10, b"r")
check(s.get("a") == (b"y" * 10, b"r") and s.size == 52, "the same state again: replaced, counted once")

# ---- a process that runs one project of a shared data folder keeps none
one = Jobs(cfg, Llm(cfg, gate), gate, start=False, recover=False)
check(one.erased is None and one._erased_back(jid, P) is False and one._erased_hold(jid, P) is None, "headless: none kept")

jobs.shutdown()
fake.stop()
check.done()
