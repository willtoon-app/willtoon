# SPDX-License-Identifier: AGPL-3.0-only
"""➕ a text box the reader missed (SPEC_AddTextBox, Jobs.addbox): the box becomes a normal line with hand: True, is set in
exactly the box, is read by the reader when no text was typed, is translated with the page's other lines as context when
no translation was typed, erases the letters it covers and nothing else (its block joins the text mask the eraser's mask is
cut from; the page's part round the box is changed, the page is not erased again; no letters: nothing is erased), is one
`addbox` step of the page's history (↶ Undo removes the line and the erased pixels come back), can be ➖ removed
through 💾 edit, and every refusal the contract names really refuses.

The tests check behaviour, not wiring: the lettering is measured against the frame that was asked for, the eraser's mask
is built by the real erase_mask from the files addbox wrote, the erased page is compared pixel by pixel, and each refusal is
asserted to refuse for its own reason. Which pixels are letters is the stand-in worker's plain rule here (dark ones); the
real one is tested in test_worker_boxes.py.

Made-up pages and made-up lines only. Usage: <python> tests/test_jobs_addbox.py"""
import base64
import hashlib
import io
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_addbox_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
jobs = Jobs(cfg, llm, gate)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def until(jid, states, t=90):
    return wait_for(lambda: jobs.read(jid)["state"] in states and jobs.current != jid, t)


def lay(jid, p):
    with open(jobs.path(jid, "layout", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def tr(jid, p):
    with open(jobs.path(jid, "trans", p + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def page_detail(jid, p):
    return next(x for x in jobs.detail(jid)["pages"] if x["name"] == p)


def unit_of(jid, p, uid):
    return next((u for u in lay(jid, p)["units"] if u["id"] == uid), None)


def snapshot(jid, work=True):
    """Every file of the project as one hash: what a preview must not change."""
    h = hashlib.sha256()
    for base, dirs, files in os.walk(jobs.path(jid)):
        dirs.sort()
        for name in sorted(x for x in files if not x.endswith(".tmp")):   # (.tmp = a write in flight, not a change)
            fp = os.path.join(base, name)
            if not work and name == "fake_worker.log":
                continue
            if not work and name == "job.json":
                with open(fp, encoding="utf-8") as f:
                    h.update(json.dumps({k: v for k, v in json.load(f).items() if k != "updated"}, sort_keys=True).encode())
                continue
            h.update(os.path.relpath(fp, jobs.path(jid)).encode())
            with open(fp, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def refused(f, what, needle=""):
    try:
        f()
        check(False, f"refused: {what}")
    except ValueError as e:
        check(needle in str(e), f"refused: {what} ({str(e)[:70]})")


def lettered_png():
    """page_png with made-up letters in the lower panel, where the fake reader finds nothing."""
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(page_png())).convert("RGB")
    g = ImageDraw.Draw(im)
    for x in range(100, 380, 50):
        g.rectangle([x, 920, x + 12, 970], fill="black")
        g.rectangle([x, 920, x + 34, 930], fill="black")
    f = io.BytesIO()
    im.save(f, "PNG")
    return f.getvalue()


def pixels(jid, page, folder="clean"):
    import numpy as np
    from PIL import Image
    with Image.open(jobs.path(jid, folder, page + ".png")) as im:
        return np.array(im.convert("RGB")).astype(int)


def calls(jid):
    with open(jobs.path(jid, "fake_worker.log"), encoding="utf-8") as f:
        return [c for c in (json.loads(x)["cmd"] for x in f) if not c.endswith("+")]


jk = jobs.create("Made-up box project", [], [("1.png", lettered_png())], {"src": "ja", "dst": "ko"})
check(until(jk, ("done",)), "the project is done")
jp = jobs.pages(jk)[0]
units0 = len(lay(jk, jp)["units"])
BOX = [60, 890, 420, 1000]   # a band of the lower panel the fake reader never labels, with letters in it

# ---------------------------------------------------------------- a box with both texts: added, lettered, one step
clean0, calls0 = pixels(jk, jp), calls(jk)
res = jobs.addbox(jk, jp, BOX, src="가자!!", tr="ゴゴ!!")
check(res["unit"] == max(u["id"] for u in lay(jk, jp)["units"]) and res["queued"] is False and res["letters"] is True,
      f"the box is added as the page's newest line and needs no model ({res})")
clean1 = pixels(jk, jp)
gone = (clean0 != clean1).any(axis=2)
bx = (slice(BOX[1], BOX[3]), slice(BOX[0], BOX[2]))
check(gone[bx].sum() > 200 and (clean0[bx][gone[bx]] < 128).all() and (clean1[bx] == 255).all(),
      f"the box's letters are gone from the erased page ({int(gone[bx].sum())} px)")
gone[bx] = False
check(not gone.any(), "… and not a pixel outside the box changed")
check(calls(jk)[len(calls0):] == ["box", "typeset"],
      f"… with one look at the box and one lettering: the page is not erased again ({calls(jk)[len(calls0):]})")
check(len(lay(jk, jp)["units"]) == units0 + 1, "one line is added")
u = unit_of(jk, jp, res["unit"])
check(u is not None and u.get("hand") is True and len(u.get("blocks") or []) == 1,
      "the new line is a hand line with a block of its own (so Edit, find and the mask can name it)")
check([round(v) for v in u["bbox"]] == BOX, f"the line's bbox is the box a person drew ({u['bbox']})")
check(u.get("bubble") is None and u.get("kind") == "text", "an added box is no balloon line: it is lettered like a caption")
t = tr(jk, jp)[str(res["unit"])]
check(t["src"] == "가자!!" and t["tr"] == "ゴゴ!!", f"the texts the person typed are the line's ({t})")
check(t.get("box") == BOX, f"the box is the line's frame, so the letterer sets the letters in exactly it ({t.get('box')})")

d = page_detail(jk, jp)
du = next(x for x in d["units"] if x["id"] == res["unit"])
check("no_letters" not in du, "a line whose box held letters is not marked no_letters")
check(du["hand"] is True and du["tr"] == "ゴゴ!!", "the detail marks the line as a hand box (the page needs that to offer ➖)")
check(du["area"] == [BOX[0], BOX[1], BOX[2], BOX[3]] and (du.get("fit") or {}).get("mode") == "user",
      f"the letters are set inside the box, in user mode ({du['area']}, {(du.get('fit') or {}).get('mode')})")

h = jobs.history(jk, jp)
addbox_steps = [s for s in h["steps"] if s["what"] == "addbox"]
check(len(addbox_steps) == 1 and addbox_steps[0]["who"] == "user" and addbox_steps[0]["n"] == 1,
      f"the box is one user step of the page's history ({[(s['what'], s.get('n')) for s in h['steps']]})")

# ---------------------------------------------------------------- it holds letters for the eraser
# The erase mask is cut from masks/<page>_text.png, so a box the reader never found must own labels there or nothing
# inside it is erased (the original letters would stay under the new ones). Built by the real erase_mask.
from transapp.worker import inpaint  # noqa: E402
from transapp.worker.common import job_options  # noqa: E402


def erased_in(box):
    layd = lay(jk, jp)
    mask, ids = inpaint.erase_mask(jobs.path(jk), jp, layd, job_options(jobs.path(jk)))
    x0, y0, x1, y1 = box
    return int(mask[y0:y1, x0:x1].sum()), ids


n_new, ids_new = erased_in(BOX)
check(n_new > 200 and max(b["id"] for b in lay(jk, jp)["blocks"]) in ids_new,
      f"the eraser's mask covers the box's letters: {n_new} px inside it are erased (before the box: none)")

# ---------------------------------------------------------------- ↶ undo removes it, ↷ redo brings it back out
jobs.history_step(jk, jp, "undo")
check(unit_of(jk, jp, res["unit"]) is None and str(res["unit"]) not in tr(jk, jp),
      "↶ Undo of the addbox step removes the line and its text")
check(len(lay(jk, jp)["units"]) == units0, "… and leaves the page's own lines as they were")
n_back, ids_back = erased_in(BOX)
check(n_back == 0 and max(b["id"] for b in lay(jk, jp)["blocks"]) not in ids_back,
      f"… and the box's letters leave the erase mask again ({n_back} px), so the erased pixels come back")
jobs.history_step(jk, jp, "redo")
check(unit_of(jk, jp, res["unit"]) is not None, "↷ Redo brings the added line back")
n_redo, _ids = erased_in(BOX)
check(n_redo == n_new, f"… and its letters' place in the erase mask ({n_redo} of {n_new} px): they do not stand under the new ones")

# ---------------------------------------------------------------- ➖ remove through 💾 edit: one step, not undoable text
before_steps = len(jobs.history(jk, jp)["steps"])
jobs.edit(jk, jp, [{"id": res["unit"], "remove": True}])
check(unit_of(jk, jp, res["unit"]) is None and str(res["unit"]) not in tr(jk, jp),
      "💾 edit with remove: true takes the added box away")
check(not any(b.get("hand") for b in lay(jk, jp)["blocks"]),
      "… its block goes too (nothing of it is left in the layout)")
h2 = jobs.history(jk, jp)
check(len(h2["steps"]) == before_steps + 1 and h2["steps"][-1]["what"] == "edit",
      f"… as one more step of the page's history ({[(s['what']) for s in h2['steps']]})")
n_gone, _ids = erased_in(BOX)
check(n_gone == 0, f"… and its letters leave the erase mask, so the page is erased without them ({n_gone} px)")

# a line a person added comes back on ↶, so removing it is a normal step and not a loss
jobs.history_step(jk, jp, "undo")
check(unit_of(jk, jp, res["unit"]) is not None, "↶ Undo of the removal brings the added box back")
n_unremoved, _ids = erased_in(BOX)
check(n_unremoved == n_new, f"… with its letters in the erase mask ({n_unremoved} of {n_new} px)")
jobs.history_step(jk, jp, "redo")
n_removed, _ids = erased_in(BOX)
check(unit_of(jk, jp, res["unit"]) is None and n_removed == 0, f"↷ Redo of the removal takes both away again ({n_removed} px)")
jobs.history_step(jk, jp, "undo")

# a later change of ANOTHER line, undone: the page's text goes back to the addbox step, and so does its mask
jobs.edit(jk, jp, [{"id": 1, "tr": "ベツノギョウ"}])
jobs.history_step(jk, jp, "undo")
n_later, _ids = erased_in(BOX)
check(unit_of(jk, jp, res["unit"]) is not None and n_later == n_new,
      f"↶ Undo of a later change keeps the added box's letters in the erase mask ({n_later} of {n_new} px)")

# ---------------------------------------------------------------- a request that changed nothing, and a Stop meanwhile
jobs._state_back(jk, {"state": "queued"})   # (it waited in the queue as the look began; ⏹ Stop took it out)
check(jobs.read(jk)["state"] == "stopped", f"a project that was stopped while it waited stays stopped ({jobs.read(jk)['state']})")
jobs._state_back(jk, {"state": "done"})
check(jobs.read(jk)["state"] == "done", "… and any other state is the one it had")

# ---------------------------------------------------------------- the reader's lines are no hand boxes
refused(lambda: jobs.edit(jk, jp, [{"id": 1, "remove": True}]), "removing a line the reader found", "only a text box")
refused(lambda: jobs.edit(jk, jp, [{"id": 1, "remove": "yes"}]), "remove not a boolean", "true or false")

# ---------------------------------------------------------------- a box with no text is read, then translated
calls2 = calls(jk)
res2 = jobs.addbox(jk, jp, [480, 890, 760, 1000])
check(res2["queued"] is True, f"a box with nothing typed is handed to the model ({res2})")
check(until(jk, ("done",)), "the project's run finishes the reading and the translation")
u2 = unit_of(jk, jp, res2["unit"])
t2 = tr(jk, jp)[str(res2["unit"])]
check(bool((u2.get("src") or "").strip()), f"the reader read the box's crop when nothing was typed ({u2.get('src')!r})")
check(bool((t2.get("tr") or "").strip()), f"… and the translator lettered it afterwards ({t2.get('tr')!r})")
d2 = next(x for x in page_detail(jk, jp)["units"] if x["id"] == res2["unit"])
check(d2["area"] == [480, 890, 760, 1000] and d2["tr"] == t2["tr"],
      f"… the finished page holds the line in its box ({d2['area']})")

check("inpaint" not in calls(jk)[len(calls2):], f"… and its run does not erase the page again ({calls(jk)[len(calls2):]})")

# a box with a source typed but no translation: only the translator is asked
res3 = jobs.addbox(jk, jp, [60, 1010, 300, 1080], src="테스트")
check(res3["queued"] is True and tr(jk, jp)[str(res3["unit"])]["src"] == "테스트",
      "a typed source is kept as typed and only the translation is asked for")
check(until(jk, ("done",)) and bool((tr(jk, jp)[str(res3["unit"])].get("tr") or "").strip()),
      f"… and the translation arrives ({tr(jk, jp)[str(res3['unit'])].get('tr')!r})")

# ---------------------------------------------------------------- no letters in the box: nothing is erased
clean4, mask4, calls4 = pixels(jk, jp), open(jobs.path(jk, "masks", jp + "_text.png"), "rb").read(), calls(jk)
res4 = jobs.addbox(jk, jp, [500, 620, 740, 700], src="빈 곳", tr="ナニモナイ")
check(res4["letters"] is False and res4["queued"] is False, f"a box on an empty place says that it holds no letters ({res4})")
_all = [u for q in jobs.detail(jk)["pages"] for u in q["units"]]
check(next(u for u in page_detail(jk, jp)["units"] if u["id"] == res4["unit"]).get("no_letters") is True and
      all(u["hand"] for u in _all if "no_letters" in u), "… and so does its line in the project's answer (no_letters), never a found line")
check((pixels(jk, jp) == clean4).all() and open(jobs.path(jk, "masks", jp + "_text.png"), "rb").read() == mask4,
      "… nothing is erased and no pixel is called a letter")
u4 = next(x for x in page_detail(jk, jp)["units"] if x["id"] == res4["unit"])
check(u4["area"] == [500, 620, 740, 700] and not (u4.get("fit") or {}).get("faults"),
      f"… its text is lettered in the box, with no fault for letters left ({(u4.get('fit') or {}).get('faults')})")
check(calls(jk)[len(calls4):] == ["box", "typeset"], "… the page is lettered, not erased")
_m, ids4 = inpaint.erase_mask(jobs.path(jk), jp, lay(jk, jp), job_options(jobs.path(jk)))
check(unit_of(jk, jp, res4["unit"])["blocks"][0] not in ids4, "… and a later erase of the whole page has nothing to erase for it")
jobs.history_step(jk, jp, "undo")

# ---------------------------------------------------------------- a page without an erased page is erased as a whole
os.remove(jobs.path(jk, "clean", jp + ".png"))
calls5 = calls(jk)
res5 = jobs.addbox(jk, jp, [500, 620, 740, 700], src="빈 곳", tr="ナニモナイ")
check(calls(jk)[len(calls5):] == ["box", "inpaint", "typeset"] and os.path.isfile(jobs.path(jk, "clean", jp + ".png")),
      f"a page that has no erased page gets one ({calls(jk)[len(calls5):]})")
jobs.history_step(jk, jp, "undo")

# ---------------------------------------------------------------- the same box again (a retried call): the same line
# A call can write its line and lose its answer (the client gives up while the page is erased and lettered, or is told
# busy meanwhile); the retry must answer that line, never add a second one over it.
snap = snapshot(jk)
units_now = len(lay(jk, jp)["units"])
again = jobs.addbox(jk, jp, [60, 1010, 300, 1080], src="테스트")
check(again == {"unit": res3["unit"], "queued": False, "existing": True} and snapshot(jk) == snap,
      f"the same box and source again: the line made before, nothing written ({again})")
again2 = jobs.addbox(jk, jp, [480, 890, 760, 1000])
check(again2 == {"unit": res2["unit"], "queued": False, "existing": True} and snapshot(jk) == snap,
      "the same blank box again (the reader read it): the line made before, nothing read or written")
t3 = tr(jk, jp)[str(res3["unit"])]["tr"]
again3 = jobs.addbox(jk, jp, [60, 1010, 300, 1080], src="테스트", tr=t3)
check(again3["unit"] == res3["unit"] and again3.get("existing") is True and len(lay(jk, jp)["units"]) == units_now,
      "the same box with the line's own translation: the same line")
other = jobs.addbox(jk, jp, [60, 1010, 300, 1080], src="테스트", tr="ベツノ")
check(other["unit"] != res3["unit"] and "existing" not in other and len(lay(jk, jp)["units"]) == units_now + 1,
      "the same box with another translation is another line (a person's own choice)")
jobs.history_step(jk, jp, "undo")
check(len(lay(jk, jp)["units"]) == units_now, "… which Undo takes away")
# the retry while the first call still erases and letters the page (outside the page's lock): the line the first made

os.environ["FAKE_WORKER_DELAY"] = "1.5"
first = {}
th = threading.Thread(target=lambda: first.update(jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="재시도", tr="サイド")))
th.start()
check(wait_for(lambda: any(u.get("src") == "재시도" for u in lay(jk, jp)["units"]), 20), "the first call wrote its line")
from transapp.jobs import Busy  # noqa: E402

retry = None
for _ in range(100):   # as a client does: told busy (the first call still holds the page), it tries again
    try:
        retry = jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="재시도", tr="サイド")
        break
    except Busy:
        time.sleep(0.1)
still = th.is_alive()   # the retry was answered while the first call was still at work
th.join(60)
os.environ["FAKE_WORKER_DELAY"] = "0"
mine = [u["id"] for u in lay(jk, jp)["units"] if u.get("src") == "재시도"]
check(len(mine) == 1 and still and (retry or {}).get("existing") is True and retry["unit"] == first.get("unit") == mine[0],
      f"a retry while the first call is still lettering: one line, the retry answers it ({mine}, {retry}, {first}, {still})")
check((retry or {}).get("queued") is True, f"… and says it is not finished yet (queued: follow the project) ({retry})")
jobs.history_step(jk, jp, "undo")

# ---------------------------------------------------------------- "dry": a preview that writes nothing
# The dialog shows what the box will say before the person commits it. The claim is not only that the texts come back —
# it is that NOTHING changed: no block, no unit, no trans line, no mask label, no history step, no erase, no lettering.
jv = jobs.create("Made-up preview project", [], [("1.png", lettered_png())], {"src": "ja", "dst": "ko"})
check(until(jv, ("done",)), "the preview project is done")
pv = jobs.pages(jv)[0]
PVBOX = [60, 890, 420, 1000]

before = snapshot(jv, work=False)   # (that a worker was asked is no change)
steps0 = len(jobs.history(jv, pv)["steps"])
units_before = len(lay(jv, pv)["units"])
blocks_before = len(lay(jv, pv)["blocks"])
asked0 = len(fake.requests)
prev = jobs.addbox(jv, pv, PVBOX, dry=True)
check(set(prev) == {"src", "tr"} and bool(prev["src"]) and bool(prev["tr"]),
      f"a preview returns the texts the box would get, and nothing else ({prev})")
check(len(fake.requests) > asked0, "… reading the crop and translating it, as the real box would")
check(snapshot(jv, work=False) == before,
      "… and it writes NOTHING at all: no layout, no trans, no mask, no clean/out picture, no history file")
check(len(lay(jv, pv)["units"]) == units_before and len(lay(jv, pv)["blocks"]) == blocks_before,
      "… no line and no block is added")
check(len(jobs.history(jv, pv)["steps"]) == steps0, "… and no history step is recorded")
check(not any(u.get("hand") for u in lay(jv, pv)["units"]), "… so the page has no hand box after a preview")

# a typed text is kept as typed and only the missing half is looked up
prev2 = jobs.addbox(jv, pv, PVBOX, src="테스트", dry=True)
check(prev2["src"] == "테스트" and bool(prev2["tr"]), f"only the missing half is looked up ({prev2})")
check(snapshot(jv, work=False) == before, "… still nothing written")
prev3 = jobs.addbox(jv, pv, PVBOX, src="가", tr="나", dry=True)
check(prev3 == {"src": "가", "tr": "나"}, f"two typed texts are returned as typed, with no model call ({prev3})")
asked0, fake.reads_nothing = len(fake.requests), True
prev4 = jobs.addbox(jv, pv, [500, 620, 740, 700], dry=True)
fake.reads_nothing = False
check(prev4 == {"src": "", "tr": "", "letters": False} and len(fake.requests) == asked0 + 1 and snapshot(jv, work=False) == before,
      f"a box in which neither the look nor the reader finds letters: read once, nothing to translate, nothing written ({prev4})")

# a preview refuses what the real box would refuse, so it cannot promise a box that would then fail
refused(lambda: jobs.addbox(jv, pv, [0, 0, 5, 5], src="x", tr="y", dry=True), "a preview of a 5 px box", "at least 8 x 8")
refused(lambda: jobs.addbox(jv, pv, [9000, 9000, 9500, 9500], src="x", tr="y", dry=True), "a preview outside the page",
        "four numbers")
refused(lambda: jobs.addbox(jv, pv, PVBOX, src="x" * 2001, dry=True), "a preview with too long a src", "longer than 2000")
refused(lambda: jobs.addbox(jv, pv, PVBOX, src="x", tr="y", kind="caption", dry=True), "a preview of an unknown kind",
        '"text" or "sfx"')
check(snapshot(jv, work=False) == before, "a refused preview writes nothing either")

# a page whose 🈂 / 🔎 has not brought its lines: both the real call and the preview are refused, so a preview can
# never be translated against lines that are about to be replaced (PageRefused/PageWaiting carry the route's 409)
from transapp.jobs import PageWaiting  # noqa: E402

jw = jobs.create("Made-up waiting project", [], [("1.png", page_png())], {"src": "ja", "dst": "ko"})
check(until(jw, ("done",)), "the waiting project is done")
pw = jobs.pages(jw)[0]
# The state 🈂 Re-translate page leaves: the entry in job["redo"] AND the page's lines gone (a run removes them and
# brings them back). Only the entry is not enough: with the lines still on disk the page counts as finished
# (_model_done), which is what lets a stopped project's finished work be kept.
# `translate` (not `read`): a re-translate keeps the layout and drops the trans file, which is exactly the state a
# waiting page is in, and it is also why addbox can still judge the box and reach the wait check.
jobs._set(jw, redo=[{"page": pw, "what": "translate"}])
os.remove(jobs.path(jw, "trans", pw + ".json"))
for want_dry in (False, True):
    what = "a preview" if want_dry else "the call"
    try:
        jobs.addbox(jw, pw, [60, 890, 420, 1000], src="x", tr="y", dry=want_dry)
        check(False, f"addbox: {what} on a page waiting for its re-translate is refused")
    except PageWaiting as e:
        check(e.code == "page_waiting", f"addbox: {what} refused with page_waiting ({e.code})")
check(not any(u.get("hand") for u in lay(jw, pw)["units"]),
      "… and neither refusal left a line behind")
jobs._set(jw, redo=[])

# the preview is a preview: the real addbox afterwards still works and is its own one step
real = jobs.addbox(jv, pv, PVBOX, src="가자!!", tr="ゴゴ!!")
check(real["queued"] is False and unit_of(jv, pv, real["unit"]) is not None,
      "after previewing, the real box is added as usual")
check(len(jobs.history(jv, pv)["steps"]) == steps0 + 1 and jobs.history(jv, pv)["steps"][-1]["what"] == "addbox",
      "… as exactly one addbox step (the preview left none behind)")

# ---------------------------------------------------------------- refusals (each for its own reason)
refused(lambda: jobs.addbox(jk, jp, [10, 10, 10, 100], src="x", tr="y"), "a box with no width", "at least 8 x 8")
refused(lambda: jobs.addbox(jk, jp, [10, 10, 100, 10], src="x", tr="y"), "a box with no height", "at least 8 x 8")
refused(lambda: jobs.addbox(jk, jp, [0, 0, 5, 100], src="x", tr="y"), "a 5 px slip (not silently widened)", "at least 8 x 8")
ok8 = jobs.addbox(jk, jp, [700, 1010, 708, 1018], src="가", tr="ガ")
check(ok8["unit"] > 0, "a box of exactly 8 x 8 px is accepted (the contract's smallest)")
jobs.edit(jk, jp, [{"id": ok8["unit"], "remove": True}])
refused(lambda: jobs.addbox(jk, jp, [10, 10, 100], src="x", tr="y"), "three numbers", "four numbers")
refused(lambda: jobs.addbox(jk, jp, ["a", 0, 100, 100], src="x", tr="y"), "not numbers", "four numbers")
refused(lambda: jobs.addbox(jk, jp, [10, 10, float("inf"), 100], src="x", tr="y"), "infinite", "four numbers")
refused(lambda: jobs.addbox(jk, jp, [9000, 9000, 9500, 9500], src="x", tr="y"), "outside the page", "four numbers")
refused(lambda: jobs.addbox(jk, jp, [10, 10, 100, 100], src="x" * 2001, tr="y"), "src over 2000", "longer than 2000")
refused(lambda: jobs.addbox(jk, jp, [10, 10, 100, 100], src="x", tr="y" * 2001), "tr over 2000", "longer than 2000")
refused(lambda: jobs.addbox(jk, jp, [10, 10, 100, 100], src="x", tr="y", kind="caption"), "an unknown kind", '"text" or "sfx"')
refused(lambda: jobs.addbox(jk, "999", [10, 10, 100, 100], src="x", tr="y"), "no such page", "no such page")
# a blank source with a translator that takes no pictures is refused BEFORE any write - no
# block, unit, trans line, mask label or clean-page removal (it used to write all of them, then raise)
_vision = jobs.llm.vision
jobs.llm.vision = False
try:
    before26 = snapshot(jk)
    for _ in range(3):
        refused(lambda: jobs.addbox(jk, jp, [10, 10, 100, 100]), "a blank box with no picture reading",
                "type what the box says")
    check(snapshot(jk) == before26, "three refused blank boxes leave every file of the project as it was")
finally:
    jobs.llm.vision = _vision

# with picture reading on, the read of a blank box can end in Stop, a model fault or a child
# fault; and a write after the first one can fail. Each must leave every file of the project as it was (no line without
# a history step, which Undo could not take away) and the error must still reach the caller.
from transapp.jobs import Stopped  # noqa: E402

_crop, _mask, _ask = jobs._read_crop, jobs._box_letters, jobs._worker_ask
steps27 = len(jobs.history(jk, jp)["steps"])
before27 = snapshot(jk, work=False)   # (that a worker was asked, and when, is no change)


def _raise(exc):
    def f(*a, **k):
        raise exc
    return f


for label, patch, exc in (("Stop while reading", "_read_crop", Stopped("stopped")),
                          ("a model fault while reading", "_read_crop", RuntimeError("model fault")),
                          ("a child fault while reading", "_read_crop", OSError("child fault")),
                          ("Stop while its letters are looked for", "_worker_ask", Stopped("stopped")),
                          ("a fault while its letters are looked for", "_worker_ask", RuntimeError("look fault")),
                          ("a failure after the first write (mask)", "_box_letters", OSError("mask fault"))):
    setattr(jobs, patch, _raise(exc))
    try:
        jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="" if patch == "_read_crop" else "가", tr="")
        check(False, f"{label} reaches the caller")
    except type(exc):
        check(True, f"{label} reaches the caller")
    finally:
        jobs._read_crop, jobs._box_letters, jobs._worker_ask = _crop, _mask, _ask
    check(snapshot(jk, work=False) == before27, f"{label} leaves every file of the project as it was")
check(len(jobs.history(jk, jp)["steps"]) == steps27, "no history step from the six failed boxes")
# the worker process itself fails: the same
os.environ["FAKE_WORKER_FAIL"] = "box"
try:
    jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="가", tr="ガ")
    check(False, "a box whose look fails is an error")
except RuntimeError:
    check(jobs.read(jk)["state"] == "done" and snapshot(jk, work=False) == before27, "a box whose look fails leaves the project as it was, done")
finally:
    os.environ.pop("FAKE_WORKER_FAIL")

# a history that cannot be written (full disk, read-only folder, damaged history) used to be
# logged and swallowed, so addbox answered success with a line Undo could not take away. Now the box fails and is put back.
from transapp import history as _history  # noqa: E402

_rec = _history.History.record
for exc in (OSError("disk full"), ValueError("damaged history")):
    _history.History.record = _raise(exc)
    try:
        jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="가", tr="ガ")
        check(False, f"a history that cannot be written ({exc}) fails the box")
    except type(exc):
        check(True, f"a history that cannot be written ({exc}) fails the box")
    finally:
        _history.History.record = _rec
    check(snapshot(jk, work=False) == before27, f"… and every file of the project is as it was ({exc})")
ok28 = jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="가", tr="ガ")
check(jobs.history(jk, jp)["steps"][-1]["what"] == "addbox", "with a working history the same box is one addbox step")
jobs.history_step(jk, jp, "undo")
check(unit_of(jk, jp, ok28["unit"]) is None, "… which Undo takes away")
check(not any(u.get("hand") and not (u.get("src") or "").strip() for u in lay(jk, jp)["units"]),
      "no hand line with an empty source is left behind")

# ---------------------------------------------------------------- a sound effect box is kept as drawn while 🔊 is off
joff = jobs.create("Made-up sfx off", [], [("1.png", page_png())], {"src": "ja", "dst": "ko", "sfx": False})
check(until(joff, ("done",)), "a project with sound effects off is done")
po = jobs.pages(joff)[0]
rs = jobs.addbox(joff, po, [60, 890, 420, 1000], src="쾅쾅", tr="トクトク", kind="sfx")
us = unit_of(joff, po, rs["unit"])
ds = next(x for x in page_detail(joff, po)["units"] if x["id"] == rs["unit"])
check(us.get("kind") == "sfx" and ds["keep"] is True,
      "an sfx box stays as drawn while the project's 🔊 is off (as a found sound effect does)")
# … and a text box in the same project is lettered
rt = jobs.addbox(joff, po, [480, 890, 760, 1000], src="안녕", tr="こんにちは")
dt = next(x for x in page_detail(joff, po)["units"] if x["id"] == rt["unit"])
check(dt["keep"] is False, "a text box in the same project is lettered (the kind decides, not the box)")

# ---------------------------------------------------------------- a hidden page is no box's page? (the contract is silent)
# The contract does not refuse a box on a hidden page, and the page's own routes (hide / show) allow one: the box is added
# and the page stays hidden, so the reader never shows the new line until the page is shown again. Asserted as it is.
jobs.set_hidden(joff, po, True, "user")
rh = jobs.addbox(joff, po, [60, 1010, 300, 1080], src="숨김", tr="ヒミツ")
check(unit_of(joff, po, rh["unit"]) is not None and page_detail(joff, po)["hidden"] is True,
      "a box on a hidden page is added and the page stays hidden (the contract names no refusal; see the report)")
jobs.set_hidden(joff, po, False, "user")

# ---------------------------------------------------------------- the box is drawn: its look starts before Add
jk = jobs.create("Made-up look project", [], [("1.png", lettered_png())], {"src": "ja", "dst": "ko"})
check(until(jk, ("done",)), "the project of the looks is done")
jp, ABOX = jobs.pages(jk)[0], BOX
jobs.addbox(jk, jp, [480, 1010, 760, 1080], src="먼저", tr="サキ")   # (the page has its history from here on)
EMPTY = [500, 620, 740, 700]
snap6, calls6, steps6 = snapshot(jk, work=False), calls(jk), len(jobs.history(jk, jp)["steps"])


def since():
    """The workers asked since `calls6`."""
    return calls(jk)[len(calls6):]


def looks(box):
    """box_ahead in a thread, as the page asks it -> (the thread, its answer's place)."""
    got = {}
    th = threading.Thread(target=lambda: got.update(jobs.box_ahead(jk, jp, box)))
    th.start()
    return th, got


check(jobs.box_ahead(jk, jp, ABOX) == {"letters": True}, "a drawn box is looked at before it is added: it holds letters")
check(snapshot(jk, work=False) == snap6 and len(jobs.history(jk, jp)["steps"]) == steps6 and jobs.read(jk)["state"] == "done",
      "… which writes nothing: no file, no step, the project as it was")
check(jobs.box_ahead(jk, jp, ABOX) == {"letters": True} and since() == ["box"], "… asked again for the same box: one look")
r6 = jobs.addbox(jk, jp, ABOX, src="가자!!", tr="ゴゴ!!")
check(r6["letters"] is True and since() == ["box", "typeset"], f"Add takes that look: the box is not looked at again ({since()})")
check((pixels(jk, jp)[890:1000, 60:420] == 255).all() and jobs.ahead is None, "… its letters are erased, and the look is let go")
jobs.history_step(jk, jp, "undo")

hold = os.path.join(root, "hold_box")
os.environ["FAKE_BOX_HOLD"] = hold
try:
    open(hold, "w").close()
    calls6 = calls(jk)
    th, got = looks(ABOX)
    check(wait_for(lambda: since() == ["box"], 20) and not got, "a look is on its way")
    r6 = {}
    th2 = threading.Thread(target=lambda: r6.update(jobs.addbox(jk, jp, ABOX, src="가자!!", tr="ゴゴ!!")))
    th2.start()
    check(wait_for(lambda: jobs.read(jk)["state"] == "erasing", 20), "Add comes while it runs: the project shows that it works")
    time.sleep(0.4)
    check(not r6 and since() == ["box"], "… and waits for that look")
    os.remove(hold)
    th.join(30)
    th2.join(60)
    check(r6.get("letters") is True and got == {"letters": True} and since() == ["box", "typeset"], f"… then letters the page ({since()})")
    jobs.history_step(jk, jp, "undo")
    open(hold, "w").close()
    calls6 = calls(jk)
    th, got = looks(ABOX)
    wait_for(lambda: since() == ["box"], 20)
    th2, got2 = looks(EMPTY)
    th.join(20)
    check(got == {"letters": None}, f"another box is drawn: the first look is ended, its answer is not known ({got})")
    os.remove(hold)
    th2.join(30)
    check(got2 == {"letters": False}, f"… and the new box is looked at: no letters ({got2})")
finally:
    os.environ.pop("FAKE_BOX_HOLD")
    if os.path.exists(hold):
        os.remove(hold)
calls6 = calls(jk)
r6 = jobs.addbox(jk, jp, [500, 620, 740, 701], src="빈 곳", tr="ナニモナイ")
check(r6["letters"] is False and since() == ["box", "typeset"], "a box drawn anew before Add is looked at itself")
jobs.box_ahead(jk, jp, ABOX)
jobs.history_step(jk, jp, "undo")     # (the page changes after the look)
calls6 = calls(jk)
jobs.addbox(jk, jp, ABOX, src="가자!!", tr="ゴゴ!!")
check(since() == ["box", "typeset"], "a page that changed since is looked at again")
jobs.history_step(jk, jp, "undo")
os.environ["FAKE_WORKER_FAIL"] = "box"
try:
    check(jobs.box_ahead(jk, jp, ABOX) == {"letters": None} and jobs.read(jk)["state"] == "done", "a look ahead that fails disturbs nothing")
finally:
    os.environ.pop("FAKE_WORKER_FAIL")
check(jobs.addbox(jk, jp, ABOX, src="가자!!", tr="ゴゴ!!")["letters"] is True, "… and Add looks at the box itself")
jobs.history_step(jk, jp, "undo")
for bad in ([0, 0, 4, 4], "x", None):
    try:
        jobs.box_ahead(jk, jp, bad)
        check(False, f"a look at no box is refused ({bad})")
    except ValueError as e:
        check("box: four numbers" in str(e), f"a look at no box is refused ({bad})")
jobs.current = "another-project"
try:
    check(jobs.box_ahead(jk, jp, EMPTY) == {"letters": None}, "while a project runs nothing is looked at ahead")
finally:
    jobs.current = None

jr = jobs.create("Made-up run beside a look", [], [("1.png", page_png())], {"src": "ja", "dst": "ko"}, queue=False)
os.environ["FAKE_BOX_HOLD"] = hold
try:
    open(hold, "w").close()
    calls6 = calls(jk)
    th, got = looks(ABOX)
    check(wait_for(lambda: since() == ["box"], 20) and not got, "a look is on its way when a run starts")
    jobs.resume(jr)
    th.join(20)
    check(got == {"letters": None} and os.path.exists(hold), f"… it gives way ({got})")
    check(until(jr, ("done",)), "… and the run ends as ever")
finally:
    os.environ.pop("FAKE_BOX_HOLD")
    os.remove(hold)

# ---------------------------------------------------------------- what is read, and when: a typed translation needs no reading
asked6, calls6 = len(fake.requests), calls(jk)
r6 = jobs.addbox(jk, jp, EMPTY, tr="ナニモナイ")
u6 = unit_of(jk, jp, r6["unit"])
check(r6["letters"] is False and r6["queued"] is False and u6["src"] == "" and len(fake.requests) == asked6 and since() == ["box", "typeset"],
      f"a typed translation in a box without letters: nothing is read, no model is asked, the page is lettered ({since()})")
check(tr(jk, jp)[str(r6["unit"])]["tr"] == "ナニモナイ", "… with the typed words")
jobs.history_step(jk, jp, "undo")
_vision = jobs.llm.vision
jobs.llm.vision = False
try:
    r6 = jobs.addbox(jk, jp, EMPTY, tr="ナニモナイ")
    check(r6["letters"] is False, "… also with a translator that takes no pictures")
    jobs.history_step(jk, jp, "undo")
    snap6 = snapshot(jk, work=False)
    os.environ["FAKE_BOX_MAYBE"] = "1"
    refused(lambda: jobs.addbox(jk, jp, ABOX, tr="ゴゴ!!"), "something that could be letters, with that translator", "type what the box says")
    check(snapshot(jk, work=False) == snap6 and jobs.read(jk)["state"] == "done", "… and the page and the project are as they were")
finally:
    jobs.llm.vision = _vision
    os.environ.pop("FAKE_BOX_MAYBE", None)
for title, sees in (("", True), (", with a translator that takes no pictures", False)):
    jobs.llm.vision = sees
    asked6, calls6 = len(fake.requests), calls(jk)
    try:
        r6 = jobs.addbox(jk, jp, ABOX, tr="ゴゴ!!")
    finally:
        jobs.llm.vision = _vision
    u6 = unit_of(jk, jp, r6["unit"])
    check(r6["letters"] is True and r6["queued"] is False and u6["src"] == "" and "no_letters" not in u6 and len(fake.requests) == asked6
          and since() == ["box", "typeset"] and (pixels(jk, jp)[890:1000, 60:420] == 255).all(),
          f"a typed translation over letters{title}: they are erased, no model is asked for the original ({since()}, {len(fake.requests) - asked6})")
    if sees:   # its page translated again: there is nothing to translate the line from, so what was typed stays
        jobs.redo(jk, jp, "translate")
        check(until(jk, ("done",)) and tr(jk, jp).get(str(r6["unit"]), {}).get("tr") == "ゴゴ!!" and len(fake.requests) > asked6,
              f"… which stays when the page is translated again ({tr(jk, jp).get(str(r6['unit']))})")
        jobs.history_step(jk, jp, "undo")
    jobs.history_step(jk, jp, "undo")
check(unit_of(jk, jp, r6["unit"]) is None and jobs.read(jk)["state"] == "done", "… and Undo takes it away")
os.environ["FAKE_BOX_MAYBE"] = "1"   # something that could be letters: they are when there are words for the box
try:
    check(jobs.box_ahead(jk, jp, ABOX) == {"letters": None}, "something that could be letters: the look does not say")
    calls6 = calls(jk)
    r6 = jobs.addbox(jk, jp, ABOX, tr="ゴゴ!!")
    check(r6["letters"] is True and since() == ["typeset"] and (pixels(jk, jp)[890:1000, 60:420] == 255).all(),
          f"… the model reads words there: they are letters, and are erased, with that one look ({since()})")
    jobs.history_step(jk, jp, "undo")
    asked6, calls6 = len(fake.requests), calls(jk)
    r6 = jobs.addbox(jk, jp, ABOX, src="가자!!", tr="ゴゴ!!")
    check(r6["letters"] is True and since() == ["box", "typeset"] and len(fake.requests) == asked6
          and (pixels(jk, jp)[890:1000, 60:420] == 255).all(),
          f"… with the original typed they are letters too, and no model is asked ({since()})")
    jobs.history_step(jk, jp, "undo")
    prev6 = jobs.addbox(jk, jp, ABOX, dry=True)   # (the card: a look, then the preview fills both fields; Add sends them)
    calls6 = calls(jk)
    r6 = jobs.addbox(jk, jp, ABOX, src=prev6["src"], tr=prev6["tr"])
    check(bool(prev6["src"]) and r6["letters"] is True and since() == ["typeset"]
          and (pixels(jk, jp)[890:1000, 60:420] == 255).all(),
          f"… with what the preview read left in the card as well, and the look before it is the one taken ({since()})")
    jobs.history_step(jk, jp, "undo")
    _read, jobs._read_crop = jobs._read_crop, lambda *a: ""
    calls6 = calls(jk)
    r6 = jobs.addbox(jk, jp, ABOX, tr="ゴゴ!!")
    check(r6["letters"] is False and since() == ["box", "typeset"] and not (pixels(jk, jp)[890:1000, 60:420] == 255).all(),
          "… with a blank original in which the model reads nothing, the picture stays")
    jobs._read_crop = _read
    jobs.history_step(jk, jp, "undo")
finally:
    os.environ.pop("FAKE_BOX_MAYBE")
check(jobs.read(jk)["state"] == "done", "the project rests as it was")

# ---------------------------------------------------------------- letters the page's erase has taken already, never read
# (the look sees the erased page and finds nothing to erase; the reader sees the page as it came, and reads them)


def asked_for(n):
    """What the model was asked since the n-th request: "read" (with how many dark pixels its picture shows) or "translate"."""
    from PIL import Image
    out = []
    for body in fake.requests[n:]:
        if ((body.get("response_format") or {}).get("json_schema") or {}).get("name") != "page_read":
            out.append("translate")
            continue
        urls = [p["image_url"]["url"] for m in body["messages"] if isinstance(m["content"], list) for p in m["content"] if p.get("type") == "image_url"]
        with Image.open(io.BytesIO(base64.b64decode(urls[-1].split(",", 1)[1]))) as im:
            out.append(("read", sum(im.convert("L").histogram()[:128])))
    return out


def kinds(asked):
    return [a if isinstance(a, str) else a[0] for a in asked]


def clean_without(box):
    from PIL import Image
    path = jobs.path(jk, "clean", jp + ".png")
    with Image.open(path) as im:
        pic = im.convert("RGB")
    pic.paste((255, 255, 255), tuple(box))
    pic.save(path)


def away(uid):
    """An added line undone wholly (a box whose translation the run wrote is two steps)."""
    while unit_of(jk, jp, uid):
        jobs.history_step(jk, jp, "undo")


with open(jobs.path(jk, "clean", jp + ".png"), "rb") as f:
    clean7 = f.read()
clean_without([40, 880, 440, 1010])
snap7, asked7, calls6 = snapshot(jk, work=False), len(fake.requests), calls(jk)
check(jobs.box_ahead(jk, jp, ABOX) == {"letters": False, "gone": True}, "letters erased already: the look finds nothing to erase, and says why")
prev7 = jobs.addbox(jk, jp, ABOX, dry=True)
got7 = asked_for(asked7)
check(bool(prev7["src"]) and bool(prev7["tr"]) and "letters" not in prev7, f"… the preview reads and translates them all the same ({prev7})")
check(kinds(got7) == ["read", "translate"] and got7[0][1] > 100, f"… from the page as it came, where they still stand ({got7})")
check(snapshot(jk, work=False) == snap7 and since() == ["box"], f"… with one look and nothing written ({since()})")
pix7 = pixels(jk, jp)
for title, src, tr_, reads in (("blank fields", None, None, True), ("what the preview read", prev7["src"], prev7["tr"], False),
                               ("a typed translation alone", None, "ゴゴ!!", False)):
    asked7 = len(fake.requests)
    r7 = jobs.addbox(jk, jp, ABOX, src=src, tr=tr_)
    check(until(jk, ("done",)), f"letters erased already, {title}: added")
    u7 = unit_of(jk, jp, r7["unit"])
    check(bool(u7["src"]) is bool(src or reads) and bool(tr(jk, jp)[str(r7["unit"])]["tr"]) and kinds(asked_for(asked7)) == (["translate"] if reads else []),
          f"… the line has its texts, and what the preview read there is not read again; asked for: {kinds(asked_for(asked7))}")
    check((pixels(jk, jp) == pix7).all(), "… and nothing more is erased")
    check(r7["letters"] is True and "no_letters" not in u7 and "no_letters" not in next(u for u in page_detail(jk, jp)["units"] if u["id"] == r7["unit"]),
          f"… letters stood there: neither the answer nor the line says that there were none ({r7})")
    away(r7["unit"])
    clean_without([40, 880, 440, 1010])   # (an undo puts the page back as its history knows it)


# letters that still stand there and that the look does not find: with the reader's words it looks once more, also a few px
# beside the box. What it finds then goes; where it finds nothing again, the answer says that nothing was erased
def boxes_asked():
    return since().count("box")


with open(jobs.path(jk, "clean", jp + ".png"), "wb") as f:
    f.write(clean7)
stand7 = pixels(jk, jp)
for env, found7 in (("FAKE_BOX_NEAR", True), ("FAKE_BOX_NONE", False)):
    os.environ[env] = "1"
    try:
        for how in ("blank fields", "what the preview read", "what a preview read after the look", "a translation typed after the reading"):
            title = f"letters the look does not find{', but beside the box' if found7 else ''}, {how}"
            src = tr_ = None
            calls6 = calls(jk)
            if "after the look" in how:   # (a page of an older version asks so)
                check(jobs.box_ahead(jk, jp, ABOX) == {"letters": False}, f"{title}: the look says that there are none, not that they are gone")
            if how != "blank fields":
                prev7 = jobs.addbox(jk, jp, ABOX, dry=True)
                check(bool(prev7["src"] and prev7["tr"]) and "letters" not in prev7, f"{title}: the preview reads them ({prev7})")
                src, tr_ = (None, "TYPED") if "typed" in how else (prev7["src"], prev7["tr"])
                if "after the look" not in how:
                    check(wait_for(lambda: boxes_asked() == 2, 20), f"… the second look begins while the card is read ({since()})")
                    told7 = jobs.box_ahead(jk, jp, ABOX)
                    again7 = jobs.addbox(jk, jp, ABOX, dry=True, only="src")
                    check(told7["letters"] is found7 and again7["src"] == prev7["src"] and boxes_asked() == 2, f"… the same box asked for again: that look's answer, no third one ({told7}, {since()})")
            r7 = jobs.addbox(jk, jp, ABOX, src=src, tr=tr_)
            check(until(jk, ("done",)) and boxes_asked() == 2, f"{title}: added, looked at twice ({since()})")
            u7 = unit_of(jk, jp, r7["unit"])
            gone7 = bool((pixels(jk, jp) != stand7).any())
            check(r7["letters"] is found7 and bool(u7.get("no_letters")) is not found7 and gone7 is found7 and bool(u7["src"]) is ("typed" not in how),
                  f"… {'they are erased' if found7 else 'nothing is erased, and the answer and the line say so'} ({r7}, {u7.get('no_letters')}, {gone7})")
            away(r7["unit"])
            check((pixels(jk, jp) == stand7).all(), "… undone: the page as it was")
        calls6 = calls(jk)
        r7 = jobs.addbox(jk, jp, ABOX, src="TYPED", tr="TYPED TOO")
        check(r7["letters"] is False and boxes_asked() == 1, f"words that were typed and not read there: one look, as ever ({r7}, {since()})")
        away(r7["unit"])
        # only a translation typed, and Add pressed while the box is still being read: nobody waits for that reading
        fake.delay, asked7, calls6, pre7 = 6, len(fake.requests), calls(jk), {}
        th = threading.Thread(target=lambda: pre7.update(jobs.addbox(jk, jp, ABOX, dry=True, only="src")), daemon=True)
        th.start()
        check(wait_for(lambda: kinds(asked_for(asked7)) == ["read"], 10), "(a preview is being read)")
        r7 = jobs.addbox(jk, jp, ABOX, tr="TYPED")
        check(not pre7 and r7["letters"] is False and r7["queued"] is False and boxes_asked() == 1, f"a translation typed while the box is read: Add does not wait for the reading ({r7}, {pre7}, {since()})")
        th.join(30)
        fake.delay = 0
        time.sleep(1.5)
        check(bool(pre7.get("src")) and boxes_asked() == 1, f"… nor does a look begin that nobody needs any more ({pre7}, {since()})")
        away(r7["unit"])
    finally:
        fake.delay = 0
        os.environ.pop(env, None)
clean_without([40, 880, 440, 1010])

fake.reads_nothing = True   # really empty paper
try:
    asked7 = len(fake.requests)
    prev7 = jobs.addbox(jk, jp, ABOX, dry=True)
    check(prev7 == {"src": "", "tr": ""}, f"letters erased already that cannot be read: the preview does not say that there are none ({prev7})")
    asked7 = len(fake.requests)
    prev7 = jobs.addbox(jk, jp, EMPTY, dry=True)
    check(prev7 == {"src": "", "tr": "", "letters": False} and kinds(asked_for(asked7)) == ["read"], f"empty paper: the preview says that there are no letters ({prev7})")
    asked7 = len(fake.requests)
    r7 = jobs.addbox(jk, jp, EMPTY)
    check(r7["letters"] is False and unit_of(jk, jp, r7["unit"]).get("no_letters") is True and kinds(asked_for(asked7)) == [],
          f"… and so do Add and its line; the preview's reading was the only one, and nothing was translated ({r7}, {kinds(asked_for(asked7))})")
    away(r7["unit"])
    os.environ["FAKE_BOX_MAYBE"] = "1"   # (the look does not know, the reader finds nothing: not said as sure)
    with open(jobs.path(jk, "clean", jp + ".png"), "wb") as f:
        f.write(clean7)
    prev7 = jobs.addbox(jk, jp, ABOX, dry=True)
    check(prev7 == {"src": "", "tr": ""}, f"something that could be letters and cannot be read: the preview does not say that there are none ({prev7})")
finally:
    os.environ.pop("FAKE_BOX_MAYBE", None)
    fake.reads_nothing = False
check(jobs.read(jk)["state"] == "done", "the project rests as it was")

# ---------------------------------------------------------------- the box is read beside the look at it, not after it
os.environ["FAKE_BOX_HOLD"] = hold
FRESH = [60, 886, 420, 1004]
snap8, got8 = snapshot(jk, work=False), {}
try:
    open(hold, "w").close()   # (the look does not end before this file is gone)
    asked8, calls6 = len(fake.requests), calls(jk)
    p8 = jobs.addbox(jk, jp, FRESH, dry=True, only="src")
    check(bool(p8["src"]) and p8["tr"] == "" and kinds(asked_for(asked8)) == ["read"] and os.path.exists(hold),
          f"the reading alone: there while the look is still on its way, no translation is asked for ({p8}, {kinds(asked_for(asked8))})")
    asked8 = len(fake.requests)
    q8 = jobs.addbox(jk, jp, FRESH, src=p8["src"], dry=True)
    check(q8["src"] == p8["src"] and bool(q8["tr"]) and kinds(asked_for(asked8)) == ["translate"] and wait_for(lambda: since() == ["box"], 20),
          f"… then its translation, one request more: together what one preview asks ({q8})")
    check(snapshot(jk, work=False) == snap8 and jobs.read(jk)["state"] == "done", "… and nothing is written")
    os.remove(hold)
    check(jobs.box_ahead(jk, jp, FRESH) == {"letters": True} and since() == ["box"], "… the look goes on for Add")
    open(hold, "w").close()
    OTHER = [60, 885, 420, 1005]
    asked8, calls6 = len(fake.requests), calls(jk)
    th = threading.Thread(target=lambda: got8.update(jobs.addbox(jk, jp, OTHER)))
    th.start()
    check(wait_for(lambda: kinds(asked_for(asked8)) == ["read"] and since() == ["box"], 20) and not got8, "Add with both fields blank: read while its look is still on its way")
    os.remove(hold)
    th.join(30)
    check(bool(got8) and until(jk, ("done",)) and got8["letters"] is True and kinds(asked_for(asked8)) == ["read", "translate"] and bool(unit_of(jk, jp, got8["unit"])["src"]),
          f"… then the line has both, for the same two requests ({got8}, {kinds(asked_for(asked8))})")
    while jobs.history(jk, jp)["steps"][-1].get("undone") is not True and unit_of(jk, jp, got8["unit"]):
        jobs.history_step(jk, jp, "undo")
finally:
    os.environ.pop("FAKE_BOX_HOLD")
    if os.path.exists(hold):
        os.remove(hold)


def no_answer(*a):
    raise RuntimeError("made-up fault of the model")


snap8, _read = snapshot(jk, work=False), jobs._read_crop
jobs._read_crop = no_answer
try:
    jobs.addbox(jk, jp, [60, 880, 420, 1006])
    check(False, "a reading that fails is said")
except RuntimeError as e:
    check("made-up fault" in str(e) and snapshot(jk, work=False) == snap8 and jobs.read(jk)["state"] == "done", f"a reading that fails: said, the page and the project as they were ({e})")
finally:
    jobs._read_crop = _read
os.environ["FAKE_WORKER_FAIL"] = "box"
try:
    asked8 = len(fake.requests)
    jobs.addbox(jk, jp, [60, 880, 420, 1007])
    check(False, "a look that fails is said")
except RuntimeError as e:
    check(kinds(asked_for(asked8)) == ["read"] and snapshot(jk, work=False) == snap8 and jobs.read(jk)["state"] == "done",
          f"a look that fails beside the reading: said, the page and the project as they were ({str(e)[:60]})")
finally:
    os.environ.pop("FAKE_WORKER_FAIL")


# ---------------------------------------------------------------- the preview has read the box: the Add of exactly this box takes that
def read_n(at):
    return kinds(asked_for(at)).count("read")


def taken_back():
    for _ in range(3):   # (its words, the box)
        if any(u.get("hand") and u["bbox"][0] == 60 and u["bbox"][3] >= 1008 for u in _layout(jk, jp)["units"]):
            jobs.history_step(jk, jp, "undo")
            until(jk, ("done",))


def _layout(jid, page):
    with open(jobs.path(jid, "layout", page + ".json"), encoding="utf-8") as f:
        return json.load(f)


BOX9 = [60, 880, 420, 1008]
at = len(fake.requests)
pre9 = jobs.addbox(jk, jp, BOX9, dry=True, only="src")
got9 = jobs.addbox(jk, jp, BOX9)
check(until(jk, ("done",)) and pre9["src"] and unit_of(jk, jp, got9["unit"])["src"] == pre9["src"] and read_n(at) == 1, f"the preview's reading is the added line's: the model reads the box once ({kinds(asked_for(at))})")
taken_back()
at = len(fake.requests)
again = jobs.addbox(jk, jp, BOX9, dry=True, only="src")
check(again["src"] == pre9["src"] != "" and read_n(at) == 1, f"after an Add and its Undo the box is read anew: the look it was kept with is used up ({again}, {pre9}, {kinds(asked_for(at))})")

fake.delay = 0.8
at, pre9 = len(fake.requests), {}
th = threading.Thread(target=lambda: pre9.update(jobs.addbox(jk, jp, [60, 880, 420, 1009], dry=True, only="src")), daemon=True)
th.start()
check(wait_for(lambda: read_n(at) == 1, 10) and not pre9, "(a preview is being read)")
got9 = jobs.addbox(jk, jp, [60, 880, 420, 1009])
th.join(30)
fake.delay = 0
check(until(jk, ("done",)) and read_n(at) == 1 and unit_of(jk, jp, got9["unit"])["src"] == pre9["src"] != "", f"Add while the preview still reads: that reading is waited for, not asked for twice ({kinds(asked_for(at))})")
taken_back()

jobs._read_crop = no_answer
try:
    jobs.addbox(jk, jp, [60, 880, 420, 1010], dry=True, only="src")
    check(False, "a preview whose reading fails says so")
except RuntimeError:
    pass
finally:
    jobs._read_crop = _read
at = len(fake.requests)
got9 = jobs.addbox(jk, jp, [60, 880, 420, 1010])
check(until(jk, ("done",)) and read_n(at) == 1 and unit_of(jk, jp, got9["unit"])["src"] != "", "a preview's reading that failed is not taken: Add reads the box itself")
taken_back()

at = len(fake.requests)
jobs.addbox(jk, jp, [60, 880, 420, 1011], dry=True, only="src")
got9 = jobs.addbox(jk, jp, [60, 880, 420, 1012])
check(until(jk, ("done",)) and read_n(at) == 2, "another box than the preview's is read itself")
taken_back()


# ---------------------------------------------------------------- where the look works: a small box's stays off the card while the
# model that reads it is still to load there; every other one may use the card
def card_of(box, **k):
    return jobs._box_ask(box, "text", "", True, **k)["card"]


SMALL, BIG = [10, 10, 300, 200], [10, 10, 301, 200]
check(card_of(SMALL, reads=True) and card_of(SMALL), "a model reached by its address: the look may use the card")
jobs._load_ahead = lambda: True
cards = os.environ.get("CUDA_VISIBLE_DEVICES")
os.environ["CUDA_VISIBLE_DEVICES"] = "0"   # (the stand-in worker says what it is given; it uses no card)
try:
    check(card_of(SMALL, reads=True) is False and card_of(BIG, reads=True) and card_of(SMALL), "the model is still to load: off the card, when the box is read and small")
    calls6 = len(calls(jk))
    jobs.box_ahead(jk, jp, [60, 880, 340, 1000])
    with open(jobs.path(jk, "fake_worker.log"), encoding="utf-8") as f:
        said = [json.loads(x) for x in f if '"box+"' in x][-1]
    check(said["card"] is False and said["sees"] == "", f"… its worker does not see the card ({said})")
finally:
    del jobs._load_ahead
    if cards is None:
        del os.environ["CUDA_VISIBLE_DEVICES"]
    else:
        os.environ["CUDA_VISIBLE_DEVICES"] = cards

jobs.shutdown()
fake.stop()
check.done()
