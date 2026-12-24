# SPDX-License-Identifier: AGPL-3.0-only
"""A page is lettered only over an erased page that is its own (Jobs._erase_owed, erased.whole): when the app ended, was
stopped or the disk was full between a change of the lines and the erase after it, the erase report names other lines than
the page erases now, or the erased page is missing; the next lettering of any kind (an edit, one of several pages,
+ Text box, ↶ ↷, the run) erases the page first. A page whose report fits is never erased again for it, nor is an edit that
changes nothing lettered for it. Made-up pages and lines, the stand-in worker; no model, no GPU.
Usage: <python> tests/test_erase_owed.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import erased, history  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import inpaint  # noqa: E402

check = Check()
root = tmp_root("erase_owed_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
jobs.erased = None   # (no erased pages from memory here: every erase is the worker's, and is seen in its log)
for v in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_REPORTS"):
    os.environ.pop(v, None)
P = "001"


class End(BaseException):
    """The app ends here."""


def rj(*parts):
    with open(jobs.path(jid, *parts), encoding="utf-8") as f:
        return json.load(f)


def gone():
    """The lines the page's state erases now."""
    lay, tr = rj("layout", P + ".json"), rj("trans", P + ".json")
    kept = erased.state(lay, tr, jobs.read(jid)["options"])[2]
    return [str(u["id"]) for u in lay["units"] if str(u["id"]) not in kept]


def report(units=None):
    """The erase report as the eraser leaves it for the page as it is now, or one that names `units`."""
    with open(jobs.path(jid, "clean", P + ".json"), "w", encoding="utf-8") as f:
        json.dump({"units": {k: {"ink": 0} for k in gone()} if units is None else units}, f)


def did(fn):
    """fn() -> the worker commands it cost."""
    n = len(worker_log(jobs.path(jid)))
    fn()
    return [x["cmd"] for x in worker_log(jobs.path(jid))[n:]]


def died(fn, name="_erase_again"):
    """fn(), and the app ends where it would call jobs.<name>."""
    was = getattr(jobs, name)

    def end(*a, **k):
        raise End()
    setattr(jobs, name, end)
    try:
        fn()
    except End:
        return True
    finally:
        setattr(jobs, name, was)
    return False


def text(n):
    return lambda: jobs.edit(jid, P, [{"id": 2, "tr": f"A made-up line {n}"}])


jid = jobs.create("Made-up pages", [], [("1.png", page_png())], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, 60), "a project runs to done")
W, H = Image.open(jobs.path(jid, "clean", P + ".png")).size
BOX = [W - 60, H - 40, W - 8, H - 8]

# ---- a page whose report fits: no erase, whatever letters it
report()
check(not jobs._erase_owed(jid, P), "a report that names the lines the page erases: nothing is owed")
c = did(text(1))
check(c == ["typeset"], f"an edit: lettered only ({c})")
c = did(lambda: jobs.edit_many(jid, [{"page": P, "units": [{"id": 2, "tr": "One of several"}]}], what="edit"))
check(c == ["typeset"], f"an edit of several pages: lettered only ({c})")
c = did(lambda: jobs.history_step(jid, P, "undo"))
check(c == ["typeset"], f"↶ Undo: lettered only ({c})")
r = {}
c = did(lambda: r.update(jobs.addbox(jid, P, BOX, src="x", tr="A box")))
check("inpaint" not in c and "typeset" in c, f"+ Text box: its part only ({c})")
check(not jobs._erase_owed(jid, P), "... and the report fits with it")

# ---- the app ends between a change and its erase: every kind of lettering puts the page right first
two = [("an edit", text(2)),
       ("an edit of several pages", lambda: jobs.edit_many(jid, [{"page": P, "units": [{"id": 2, "tr": "Several"}]}], what="edit")),
       ("↶ Undo", lambda: jobs.history_step(jid, P, "undo"))]
for keep, what in ((True, "a line kept as drawn whose letters are wiped"), (False, "a line lettered whose old letters stand")):
    for name, fn in two:
        text(f"before {name}")()
        jobs.edit(jid, P, [{"id": 1, "keep": not keep}])
        report()
        ok = died(lambda: jobs.edit(jid, P, [{"id": 1, "keep": keep}]))
        check(ok and jobs._erase_owed(jid, P), f"the app ended before the erase: {what}")
        if name == "↶ Undo":   # (↶ of that change would erase the page in any case: a text change lies above it)
            jobs._erase_owed, was = (lambda *a: False), jobs._erase_owed
            text("over it")()
            jobs._erase_owed = was
        c = did(fn)
        check(c == ["inpaint", "typeset"], f"{name}: the page is erased, then lettered ({c})")
        report()
        c = did(text(3))
        check(c == ["typeset"], f"... once: the next edit only letters ({c})")

# ---- a removed box: its place is still wiped; the next box takes its number
uid = r["unit"]
report()
ok = died(lambda: jobs.edit(jid, P, [{"id": uid, "remove": True}]))
check(ok and str(uid) not in gone() and jobs._erase_owed(jid, P), "the app ended before the erase after ➖: owed")
c = did(lambda: r.update(jobs.addbox(jid, P, [20, H - 60, 70, H - 20], src="y", tr="Another box")))
check(r["unit"] == uid, "(the new box has the number of the one that went)")
check(c and c[0] == "inpaint" and c.count("inpaint") == 1 and c[-1] == "typeset",
      f"+ Text box: the page is erased before the look at the box, then the box's part, then lettered ({c})")

# ---- a box without letters had nothing erased: it fits, lettered or kept
report({**{k: {"ink": 0} for k in gone() if k != str(uid)}, str(uid): {"ink": None, "blobs": None, "none": True}})
check(not jobs._erase_owed(jid, P), "a text box without letters: nothing is owed")
tr = rj("trans", P + ".json")
tr["units"][str(uid)]["keep"] = True
with open(jobs.path(jid, "trans", P + ".json"), "w", encoding="utf-8") as f:
    json.dump(tr, f)
check(not jobs._erase_owed(jid, P), "... nor when it is kept as drawn")
report({**{k: {"ink": 0} for k in gone()}, "99": {"ink": None, "none": True}})
check(jobs._erase_owed(jid, P), "... but one that is not on the page any more is another state's")

# ---- no erased page at all: never lettered over the source picture
report()
for name, fn in two[:2] + [("+ Text box, a sound effect that stays", lambda: jobs.addbox(jid, P, [20, 20, 60, 34], src="z", tr="Z", kind="sfx"))]:
    os.remove(jobs.path(jid, "clean", P + ".png"))
    c = did(fn)
    check(c.count("inpaint") == 1 and c[-2:] == ["inpaint", "typeset"], f"{name} on a page without its erased page: erased, then lettered ({c})")
    report()

# ---- a page erased before there was a report: lettered as it is
os.remove(jobs.path(jid, "clean", P + ".json"))
c = did(text(4))
check(c == ["typeset"], f"a page from before the report: lettered only ({c})")

# ---- an edit that changes nothing (a caller that counts letterings): nothing is lettered for an erase that is owed
report({"1": {"ink": 0}, "2": {"ink": 0}, **{k: {"ink": 0} for k in gone()}, "99": {"ink": 0}})
check(jobs._erase_owed(jid, P), "(the page's erase is owed)")
same = {}
now = rj("trans", P + ".json")["units"]["2"]["tr"]
c = did(lambda: same.update(jobs.edit(jid, P, [{"id": 2, "tr": now}], skip_same=True)))
check(c == [] and same.get("same") is True, f"the same text sent again: nothing is lettered ({c}, {same})")
last = lambda: int(jobs.history(jid, P)["steps"][-1]["id"][1:])   # noqa: E731  (the steps' running number: a page keeps 30)
n = last()
c = did(lambda: jobs.edit(jid, P, [{"id": 2, "tr": "A change"}]))
check(c == ["inpaint", "typeset"] and last() == n + 1,
      f"a change: erased, lettered, one step in the history ({c}, {last() - n})")

# ---- the run letters a page whose erase is owed
report({**{k: {"ink": 0} for k in gone()}, "99": {"ink": 0}})
os.remove(jobs.path(jid, "out", P + ".png"))
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, 60), "▶ Continue: done")
c = [x["cmd"] for x in worker_log(jobs.path(jid))[n:]]
check(c[:1] == ["inpaint"] and c.count("inpaint") == 1 and "typeset" in c, f"... the page is erased, then lettered ({c})")

# ---- masks that ↶ puts back: the erased page goes before them (two readings can number their lines alike)
report()
h = jobs.hist(jid)
mp = jobs.path(jid, "masks", P + "_text.png")
with Image.open(mp) as f:
    lab = np.array(f)
h.ensure_base(P)
jobs._hist_record(h, P, "user", "edit", ["text"], 1, masks=True)
other = lab.copy()
other[0, :40] = 1
Image.fromarray(other).save(mp)
tr = rj("trans", P + ".json")
tr["units"]["2"]["tr"] = "Another reading"
with open(jobs.path(jid, "trans", P + ".json"), "w", encoding="utf-8") as f:
    json.dump(tr, f)
jobs._hist_record(h, P, "model", "reread", ["text"], masks=True)
report()
real, seen = history._copy, []


def copy(src, dst):
    if dst == mp:
        seen.append(os.path.exists(jobs.path(jid, "clean", P + ".png")))
        raise End()
    return real(src, dst)


history._copy = copy
try:
    h.move(P, True)
except End:
    pass
history._copy = real
check(seen == [False], f"the erased page is gone when the first mask is put back ({seen})")
check(jobs._erase_owed(jid, P), "... so the page's erase is owed, though the report names the same lines")
c = did(text(5))
check(c == ["inpaint", "typeset"], f"... and the next edit erases it ({c})")

# ---- a removed box leaves the layout before its letters leave the mask; a new box clears what an old one left there
report()
jobs.addbox(jid, P, BOX, src="x", tr="A box")
lay = rj("layout", P + ".json")
u = lay["units"][-1]
bid = u["blocks"][0]
with Image.open(mp) as f:
    lab = np.array(f).astype(np.int32)
lab[H - 30:H - 20, W - 50:W - 20] = bid   # (its letters, as a real look names them)
Image.fromarray(lab, mode="I").save(mp)
report()
died(lambda: jobs.edit(jid, P, [{"id": u["id"], "remove": True}]), "_hand_mask_gone")
check(u["id"] not in [x["id"] for x in rj("layout", P + ".json")["units"]], "the app ended before the mask was changed: the box is off the page")
with Image.open(mp) as f:
    check((np.array(f) == bid).any(), "(its label is still in the mask)")
m = np.zeros((10, 20), np.uint8)
m[2:8, 3:17] = 255
import base64  # noqa: E402
import io  # noqa: E402
b = io.BytesIO()
Image.fromarray(m).save(b, "PNG")
jobs._box_letters(jid, P, bid, {"letters": True, "at": [30, 30], "mask": base64.b64encode(b.getvalue()).decode("ascii")})
with Image.open(mp) as f:
    lab = np.array(f)
ys, xs = np.nonzero(lab == bid)
check(len(xs) == 84 and (xs.min(), ys.min(), xs.max(), ys.max()) == (33, 32, 46, 37), f"a new box of that number: its own letters only ({len(xs)})")
jobs._box_letters(jid, P, bid, {"letters": False})
with Image.open(mp) as f:
    check(not (np.array(f) == bid).any(), "... and none of them when it holds no letters")

# ---- a text is never in the layout before its letters are in the mask: + Text box, and ↶ ↷ of a step with one text more
order, real_write, real_letters, real_copy, real_json = [], jobs_mod._write, jobs._box_letters, history._copy, history._write_json


def place(path):
    order.append(os.path.basename(os.path.dirname(path)) if path in (mp, jobs.path(jid, "layout", P + ".json")) else "")


jobs_mod._write = lambda path, *a, **k: (place(path), real_write(path, *a, **k))[1]
jobs._box_letters = lambda *a: (order.append("masks"), real_letters(*a))[1]
jobs.addbox(jid, P, BOX, src="x", tr="A box")
jobs_mod._write = real_write
del jobs._box_letters
check([x for x in order if x][:2] == ["masks", "layout"], f"+ Text box: its letters are in the mask before the box is in the layout ({order})")
h.ensure_base(P)
lay = rj("layout", P + ".json")
bid = max(b["id"] for b in lay["blocks"]) + 1
lay["blocks"].append(dict(lay["blocks"][-1], id=bid))
lay["units"].append(dict(lay["units"][-1], id=max(x["id"] for x in lay["units"]) + 1, blocks=[bid]))
with open(jobs.path(jid, "layout", P + ".json"), "w", encoding="utf-8") as f:
    json.dump(lay, f)
with Image.open(mp) as f:
    lab = np.array(f).astype(np.int32)
lab[60:66, 60:80] = bid
Image.fromarray(lab, mode="I").save(mp)
jobs._hist_record(h, P, "user", "addbox", ["text"], 1, masks=True)
history._copy = lambda src, dst: (place(dst), real_copy(src, dst))[1]
history._write_json = lambda path, *a, **k: (place(path), real_json(path, *a, **k))[1]
for back, want, what in ((True, ["layout", "masks"], "↶ takes a text away: the lines first, then the mask"),
                         (False, ["masks", "layout"], "↷ brings it back: the mask first, then the lines")):
    del order[:]
    h.move(P, back)
    check([x for x in order if x] == want, f"{what} ({[x for x in order if x]})")
    with Image.open(mp) as f:
        check((np.array(f) == bid).any() != back and (bid in [b["id"] for b in rj("layout", P + ".json")["blocks"]]) != back, "... and both are there")
history._copy, history._write_json = real_copy, real_json

# ---- the app ended before + Text box's own step was written: the next step keeps the mask with the lines, so ↶ brings both
with Image.open(mp) as f:
    lab = np.array(f).astype(np.int32)
lay = rj("layout", P + ".json")
bid = max(b["id"] for b in lay["blocks"]) + 1
lay["blocks"].append(dict(lay["blocks"][-1], id=bid))
lay["units"].append(dict(lay["units"][-1], id=max(x["id"] for x in lay["units"]) + 1, blocks=[bid]))
with open(jobs.path(jid, "layout", P + ".json"), "w", encoding="utf-8") as f:
    json.dump(lay, f)
lab[80:86, 60:80] = bid
Image.fromarray(lab, mode="I").save(mp)
for t in ("one step", "and one more"):   # (an edit's step: its caller knows of no change of the mask)
    tr = rj("trans", P + ".json")
    tr["units"]["2"]["tr"] = t
    with open(jobs.path(jid, "trans", P + ".json"), "w", encoding="utf-8") as f:
        json.dump(tr, f)
    jobs._hist_record(h, P, "user", "edit", ["text"], 1)
two_steps = [os.path.isfile(h.snap(P, s["id"], "mask_text.png")) for s in h.index(P)["steps"][-2:]]
check(two_steps == [True, False], f"the first step after it keeps the mask, the next one needs none ({two_steps})")
h.move(P, True)
with Image.open(mp) as f:
    check((np.array(f) == bid).any() and bid in [b["id"] for b in rj("layout", P + ".json")["blocks"]], "↶: the box is there, and its letters are in the mask")

# ---- a page read again: its files go in an order that leaves no page behind which passes for an erased one
def page_files():
    out = {}
    for d in ("clean", "layout", "trans", "out"):
        for f in (P + ".json", P + ".png", P + "_fit.json"):
            if os.path.isfile(jobs.path(jid, d, f)):
                with open(jobs.path(jid, d, f), "rb") as fh:
                    out[d + "/" + f] = fh.read()
    return out


report()
Image.new("RGB", (W, H), (250, 250, 250)).save(jobs.path(jid, "clean", P + ".png"))
whole_page, real_remove, bad, stops = page_files(), os.remove, [], 0
assert {"clean/001.png", "clean/001.json", "layout/001.json", "trans/001.json"} <= set(whole_page), sorted(whole_page)
for k in range(1, 20):
    for name, data in whole_page.items():
        with open(jobs.path(jid, *name.split("/")), "wb") as fh:
            fh.write(data)
    left = [k]

    def ends(path, *a, **kw):
        if str(path).startswith(jobs.path(jid)) and os.path.exists(path):
            left[0] -= 1
            if left[0] == 0:
                raise End()
        return real_remove(path, *a, **kw)
    os.remove = ends
    try:
        jobs._redo(jid, P, "read", h, start=False)
        done = True
    except End:
        done = False
    finally:
        os.remove = real_remove
    if done:
        break
    stops += 1
    now = set(page_files())
    if "clean/001.png" in now and not {"clean/001.json", "layout/001.json", "trans/001.json"} <= now:
        bad.append((k, "a picture of another reading", sorted(now)))
    if "trans/001.json" in now and "layout/001.json" not in now:
        bad.append((k, "lines without their reading", sorted(now)))
check(stops >= 4 and not bad, f"the app ends at each of the {stops} files that go for Read again: no erased picture without all that belongs to it ({bad[:3]})")
for name, data in whole_page.items():
    with open(jobs.path(jid, *name.split("/")), "wb") as fh:
        fh.write(data)


def held(path, *a, **kw):
    if str(path) == jobs.path(jid, "clean", P + ".png"):
        raise PermissionError(13, "held by another program")
    return real_remove(path, *a, **kw)


os.remove = held
try:
    jobs._erased_gone(jid, P)
finally:
    os.remove = real_remove
check(os.path.isfile(jobs.path(jid, "clean", P + ".json")), "an erased picture that cannot be removed keeps its report")
jobs._erased_gone(jid, P)
check(not any(n.startswith("clean/") for n in page_files()), "... else both go")
for name, data in whole_page.items():
    with open(jobs.path(jid, *name.split("/")), "wb") as fh:
        fh.write(data)

# ---- an erased page kept in memory comes back report first too
class Kept:
    def get(self, k):
        return b"a picture", b"{}"


jobs.erased, order, real_write = Kept(), [], erased.write
erased.write = lambda path, data: order.append(os.path.basename(path))
try:
    back = jobs._erased_back(jid, P)
finally:
    jobs.erased, erased.write = None, real_write
check(back is True and order == [P + ".json", P + ".png"], f"a kept erased page: its report is written before its picture ({order})")

# ---- the eraser writes the report before the picture: an erased page always has its report
d = os.path.join(root, "worker")
for sub in ("src", "layout", "masks", "trans"):
    os.makedirs(os.path.join(d, sub))
Image.new("RGB", (120, 90), (250, 250, 250)).save(os.path.join(d, "src", P + ".png"))
Image.fromarray(np.zeros((90, 120), np.int32), mode="I").save(os.path.join(d, "masks", P + "_text.png"))
Image.fromarray(np.zeros((90, 120), np.uint8)).save(os.path.join(d, "masks", P + "_bubbles.png"))
for name, obj in (("layout/001.json", {"w": 120, "h": 90, "src": "ja", "blocks": [], "units": [], "bubbles": []}),
                  ("trans/001.json", {"units": {}}), ("job.json", {"options": {"src": "ja", "dst": "en"}})):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        json.dump(obj, f)
real_save = inpaint.save_picture


def full(*a, **k):
    raise OSError(28, "No space left on device")


inpaint.save_picture = full
try:
    inpaint.inpaint(d, [P])
    check(False, "a full disk is told")
except OSError:
    check(True, "a full disk is told")
inpaint.save_picture = real_save
have = sorted(os.listdir(os.path.join(d, "clean")))
check(have == [P + ".json"], f"the erased page could not be written: its report is there, no page without one ({have})")
inpaint.inpaint(d, [P])
check(sorted(os.listdir(os.path.join(d, "clean"))) == [P + ".json", P + ".png"], "... and written again: both")

jobs.shutdown()
fake.stop()
check.done()
