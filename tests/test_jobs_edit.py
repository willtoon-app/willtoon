# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.py hand edits and redos with the stand-ins: 💾 edit (tr, keep, scale, font, dir, src, src + retranslate), single-line
redo sends only the marked lines (the page's other lines as context), redo of a page (translate / read), rename, reader,
old "ko" trans key, refusals (bad page, unknown line, wrong-language font, one-direction target, running project).
Made-up pages and lines only. Usage: <python> tests/test_jobs_edit.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_edit_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
jobs = Jobs(cfg, llm, gate)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def state(jid):
    return jobs.read(jid)["state"]


def until(jid, states, t=40):
    """The project's run has ended in one of `states` (all end states here) and has let go of the project: the state is
    written a moment before, and an edit in between is refused as busy."""
    return wait_for(lambda: state(jid) in states and jobs.current != jid, t)


def trans(jid, p):
    with open(jobs.path(jid, "trans", p + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def layout(jid, p):
    with open(jobs.path(jid, "layout", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def refused(f, what, needle=""):
    try:
        f()
        check(False, f"refused: {what}")
    except ValueError as e:
        check(needle in str(e), f"refused: {what} ({str(e)[:80]})")


jk = jobs.create("Made-up project", [], [("1.png", page_png()), ("2.png", page_png()), ("3.png", page_png())],
                 {"src": "ja", "dst": "ko"})
jj = jobs.create("Made-up ja", [], [("1.png", page_png())], {"src": "en", "dst": "ja"})
check(until(jk, ("done",)) and until(jj, ("done",)), "two projects done")

# ---- rename, reader
check(jobs.rename(jk, "  New   name ") == "New name" and jobs.read(jk)["title"] == "New name", "rename trims spaces")
check(jobs.zip_bytes(jk)[1] == "New_name_ko.cbz", ".cbz named after the new title")
refused(lambda: jobs.rename(jk, "   "), "empty name")
try:
    jobs.rename("20990101-000000_nope", "x")
    check(False, "rename of a missing project refused")
except OSError:
    check(True, "rename of a missing project refused (not found)")
check(jobs.set_reader(jk, rtl=False) == {"rtl": False, "strip": False}, "reader: rtl changed")
refused(lambda: jobs.set_reader(jk, strip="yes"), "reader strip not a bool")

# ---- edit: tr, scale, font, dir
n_log = len(worker_log(jobs.path(jk)))
r = jobs.edit(jk, "001", [{"id": 1, "tr": "손으로 고친 줄"}])
t = trans(jk, "001")
check(r == {"queued": 0} and t["1"]["tr"] == "손으로 고친 줄", "edit tr saved")
check(worker_log(jobs.path(jk))[n_log:] == [{"cmd": "typeset", "pages": ["001"], "models": cfg["paths"]["models"]}],
      "edit: the page lettered again at once (typeset of that page only)")
check(state(jk) == "done", "project stays done")
jobs.edit(jk, "001", [{"id": 1, "scale": 1.3}, {"id": 2, "scale": 5}])
t = trans(jk, "001")
check(t["1"]["scale"] == 1.3 and t["2"]["scale"] == 2.0, "scale saved, clamped to 2.0")
jobs.edit(jk, "001", [{"id": 2, "scale": 1}])
check("scale" not in trans(jk, "001")["2"], "scale 1 = automatic (removed)")
refused(lambda: jobs.edit(jk, "001", [{"id": 1, "scale": "big"}]), "scale not a number")
jobs.edit(jk, "001", [{"id": 1, "font": "heavy"}, {"id": 2, "font": "soft"}])
check(trans(jk, "001")["1"]["font"] == "heavy", "font of the target language saved")
jobs.edit(jk, "001", [{"id": 2, "font": "round"}])
check("font" not in trans(jk, "001")["2"], "the project's own font = removed")
refused(lambda: jobs.edit(jk, "001", [{"id": 1, "font": "en_comic"}]), "font of another language", "not a Korean font")
refused(lambda: jobs.edit(jk, "001", [{"id": 1, "dir": "v"}]), "dir on a one-direction target", "one direction only")
jobs.edit(jk, "001", [{"id": 1, "dir": ""}])
check("dir" not in trans(jk, "001")["1"], "dir \"\" accepted on any target (nothing set)")
jobs.edit(jj, "001", [{"id": 1, "dir": "v"}, {"id": 2, "dir": "h"}])
t = trans(jj, "001")
check(t["1"]["dir"] == "v" and t["2"]["dir"] == "h", "ja target: per-line dir saved")
jobs.edit(jj, "001", [{"id": 1, "dir": ""}])
check("dir" not in trans(jj, "001")["1"], "dir \"\" removes it")
refused(lambda: jobs.edit(jj, "001", [{"id": 1, "dir": "x"}]), "dir not v / h")
refused(lambda: jobs.edit(jj, "001", [{"id": 1, "font": "round"}]), "Korean font on a Japanese target", "not a Japanese font")
d = jobs.detail(jj)["pages"][0]["units"]
check(d[1]["dir"] == "h" and d[0]["dir"] is None, "detail shows dir")

# ---- edit: keep -> the page is erased again
os.remove(jobs.path(jk, "out", "002.png"))
os.remove(jobs.path(jk, "out", "002_fit.json"))
n_log = len(worker_log(jobs.path(jk)))
jobs.edit(jk, "002", [{"id": 1, "keep": True}])
cmds = [(l["cmd"], l["pages"]) for l in worker_log(jobs.path(jk))[n_log:]]
check(trans(jk, "002")["1"]["keep"] is True and cmds == [("inpaint", ["002"]), ("typeset", ["002"])],
      "keep changed: that page erased again, then lettered")
check(os.path.isfile(jobs.path(jk, "clean", "002.png")) and gate.holder is None, "clean page back; gate free")

# ---- edit: src corrected (no retranslate), refusals
jobs.edit(jk, "002", [{"id": 2, "src": "  なおした   テキスト "}])
lay = layout(jk, "002")
check(lay["units"][1]["src"] == "なおした テキスト" and lay["units"][1]["src_read"] == "テスト3", "src saved, what the reader read kept")
jobs.edit(jk, "002", [{"id": 2, "src": "もう一度"}])
check(layout(jk, "002")["units"][1]["src_read"] == "テスト3", "src_read kept once (the first reading)")
check(trans(jk, "002")["2"]["src"] == "もう一度" and state(jk) == "done", "trans src follows; nothing queued")
refused(lambda: jobs.edit(jk, "002", [{"id": 2, "src": "  "}]), "empty source text", "source text is empty")
refused(lambda: jobs.edit(jk, "002", [{"id": 99, "tr": "x"}]), "unknown line", "no line 99")
refused(lambda: jobs.edit(jk, "../job", []), "bad page name", "no such page")
refused(lambda: jobs.edit(jk, "009", []), "page not in the project", "no such page")
refused(lambda: jobs.edit(jk, "001", [{"tr": "x"}]), "line without id")

# ---- edit: src + retranslate -> only the marked line is translated
old_tr = trans(jk, "003")["2"]["tr"]
jobs.edit(jk, "003", [{"id": 2, "scale": 1.4}])
n_req = len(fake.page_requests())
r = jobs.edit(jk, "003", [{"id": 2, "src": "ちがう文", "retranslate": True}])
check(r == {"queued": 1}, "retranslate: {queued: 1}")
j = jobs.read(jk)
check({"page": "003", "what": "line"} in j["redo"], "job redo lists the line entry")
check(until(jk, ("done",)), "the run does it, project done")
new = fake.page_requests()[n_req:]
check(len(new) == 1 and [p["id"] for p in FakeLLM.pieces_of(new[0])] == [2], "only the marked line sent")
ctx = new[0]["messages"][1]["content"][-1]["text"]
check("already translated" in ctx and "テスト1テスト2 -> TR1" in ctx, "the page's other lines go along as context")
t = trans(jk, "003")
check(t["2"]["tr"] == "TR2 ちがう文" and t["2"]["tr"] != old_tr and t["2"]["scale"] == 1.4 and "redo" not in t["2"],
      "new translation in, scale kept, mark cleared")
check(t["1"]["tr"].startswith("TR1") and jobs.read(jk)["redo"] == [], "other lines untouched; redo list cleared")
check(os.path.isfile(jobs.path(jk, "out", "003.png")), "page lettered again")
# 🈂 this line (no src change), while another project keeps the queue busy
os.environ["FAKE_WORKER_DELAY"] = "0.4"
jbusy = jobs.create("busy", [], [("1.png", page_png()), ("2.png", page_png())], {})
wait_for(lambda: jobs.current == jbusy, 10)
before = trans(jk, "001")["1"]["tr"]
jobs.edit(jk, "001", [{"id": 1, "retranslate": True}])
u = jobs.detail(jk)["pages"][0]["units"][0]
check(state(jk) == "queued" and u["pending"] is True and u["tr"] == before, "waiting line: pending, old translation kept meanwhile")
n_req = len(fake.page_requests())
os.environ["FAKE_WORKER_DELAY"] = "0"
check(until(jbusy, ("done",)) and until(jk, ("done",)), "both projects done")
mine = [r for r in fake.page_requests()[n_req:] if "already translated" in r["messages"][1]["content"][-1]["text"]]
check(len(mine) == 1 and [p["id"] for p in FakeLLM.pieces_of(mine[0])] == [1], "🈂 this line: only line 1 sent")
check(jobs.detail(jk)["pages"][0]["units"][0]["pending"] is False, "pending cleared")


# ---- a line left waiting (the translator model never answered: none runs) takes a hand text, and waits no more
def put_units(jid, p, fn):
    path = jobs.path(jid, "trans", p + ".json")
    with open(path, encoding="utf-8") as f:
        t = json.load(f)
    fn(t["units"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(t, f, ensure_ascii=False)


def left_waiting(jid, p, keys):
    put_units(jid, p, lambda u: [u[k].update(redo=True, hint="a hint") for k in keys])
    jobs._set(jid, redo=[r for r in jobs.read(jid).get("redo") or [] if r.get("page") != p] + [{"page": p, "what": "line"}])


def pend(jid, p):
    pg = [x for x in jobs.detail(jid)["pages"] if x["name"] == p][0]
    return {str(u["id"]): u["pending"] for u in pg["units"] if u["id"] in (1, 2)}


def line_entry(jid, p):
    return {"page": p, "what": "line"} in (jobs.read(jid).get("redo") or [])


left_waiting(jk, "002", ["1", "2"])
t = trans(jk, "002")
r = jobs.edit(jk, "002", [{"id": 1, "tr": t["1"]["tr"]}, {"id": 2, "tr": t["2"]["tr"]}])
check(pend(jk, "002") == {"1": True, "2": True} and line_entry(jk, "002"),
      "the page sends the waiting lines back unchanged: they keep waiting")
n0 = len(worker_log(jobs.path(jk)))
r = jobs.edit(jk, "002", [{"id": 1, "tr": "HAND ONE"}])
t = trans(jk, "002")
check(r == {"queued": 0} and t["1"]["tr"] == "HAND ONE" and "redo" not in t["1"] and "hint" not in t["1"]
      and pend(jk, "002") == {"1": False, "2": True}, f"a hand text on a waiting line: written, the line waits no more ({r})")
check(line_entry(jk, "002") and ("typeset", ["002"]) in [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jk))[n0:]],
      "another line still waits: the page keeps its entry; the page is lettered with the hand text now")
r = jobs.edit(jk, "002", [{"id": 2, "src": "べつの文", "tr": "HAND TWO"}])
t = trans(jk, "002")
check(r == {"queued": 0} and t["2"]["tr"] == "HAND TWO" and t["2"]["src"] == "べつの文" and "redo" not in t["2"]
      and pend(jk, "002") == {"1": False, "2": False}, "a waiting line re-sourced with its text: no model needed")
check(not line_entry(jk, "002") and state(jk) == "done" and jk not in jobs.queue,
      "no line waits on the page: its entry leaves job redo; the project stays done (no run for nothing)")
left_waiting(jk, "002", ["2"])
r = jobs.edit(jk, "002", [{"id": 2, "tr": "HAND THREE", "retranslate": True}])
check(r == {"queued": 1} and trans(jk, "002")["2"].get("redo") is True, "a new text with retranslate: still sent to the model")
check(until(jk, ("done",)) and pend(jk, "002") == {"1": False, "2": False}, "the model answers it, project done")

# ---- redo a page
n_req = len(fake.page_requests())
jobs.redo(jk, "002", "translate")
check(state(jk) in ("queued", "translating", "lettering", "done"), "redo translate queues the project")
check(until(jk, ("done",)), "redo translate: done")
check(len(fake.page_requests()) - n_req == 1 and os.path.isfile(jobs.path(jk, "out", "002.png")), "one page translated again")
n_log = len(worker_log(jobs.path(jk)))
jobs.redo(jk, "002", "read")
check(not os.path.exists(jobs.path(jk, "layout", "002.json")) or state(jk) != "queued", "redo read drops the reading")
check(until(jk, ("done",)), "redo read: done")
cmds = [(l["cmd"], l["pages"]) for l in worker_log(jobs.path(jk))[n_log:]]
check(("detect", ["002"]) in cmds and ("inpaint", ["002"]) in cmds, "redo read: that page read and erased again")
refused(lambda: jobs.redo(jk, "002", "delete"), "unknown redo kind")
refused(lambda: jobs.redo(jk, "../../x", "translate"), "redo of a bad page")

# ---- the running project refuses edits and redos
os.environ["FAKE_WORKER_DELAY"] = "0.5"
jobs.redo(jk, "001", "read")
check(wait_for(lambda: jobs.current == jk, 10), "project running again")
refused(lambda: jobs.redo(jk, "002", "translate"), "redo while running", "being worked on")
refused(lambda: jobs.edit(jk, "002", [{"id": 1, "tr": "x"}]), "edit while running", "being worked on")
os.environ["FAKE_WORKER_DELAY"] = "0"
check(until(jk, ("done",)), "done again")

# ---- old "ko" key (a folder copied from the Manga tab)
p = jobs.path(jj, "trans", "001.json")
with open(p, encoding="utf-8") as f:
    d = json.load(f)
d["units"]["2"] = {"src": "TEST 3", "ko": "옛 키 줄", "keep": False}
with open(p, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False)
check(jobs.detail(jj)["pages"][0]["units"][1]["tr"] == "옛 키 줄", "detail reads the old key ko")
jobs.edit(jj, "001", [{"id": 2, "tr": "新しい"}])
check(trans(jj, "001")["2"].get("tr") == "新しい" and "ko" not in trans(jj, "001")["2"], "edit writes tr, drops ko")

# ---- ▭ frames (SPEC_FrameEdit): a line's text frame `box`, the page's panel frames `panels`. Made-up page 800 x 1100;
# the stand-in's lines: 1 top left, 2 top right, 3 bottom middle (en -> ja: read left to right)
n_log, n_req = len(worker_log(jobs.path(jj))), len(fake.page_requests())
r = jobs.edit(jj, "001", [{"id": 1, "box": [100.4, 50.6, 300, 200]}])
check(r == {"queued": 0} and trans(jj, "001")["1"]["box"] == [100, 51, 300, 200], "box stored, rounded to whole pixels")
check([(l["cmd"], l["pages"]) for l in worker_log(jobs.path(jj))[n_log:]] == [("typeset", ["001"])], "box: only lettered again")
jobs.edit(jj, "001", [{"id": 2, "box": [700, -20, 900, 5]}])
check(trans(jj, "001")["2"]["box"] == [700, 0, 800, 12], "box clamped to the page, each side at least 12 px")
for bad in ([300, 50, 100, 200], [1, 2, 3], ["1", 2, 30, 40], [900, 0, 1000, 10], [0, 0, float("nan"), 10], [True, 0, 50, 50], "x"):
    refused(lambda: jobs.edit(jj, "001", [{"id": 1, "box": bad}]), f"box {bad!r}", "line 1: box is four numbers inside the page")
check(trans(jj, "001")["1"]["box"] == [100, 51, 300, 200], "a refused box leaves the stored one")
# `px`, the letter size a moved frame keeps (SPEC_EditFeatures §5.1): beside a box; a move keeps it, a resize, the
# automatic frame and another scale drop it
jobs.edit(jj, "001", [{"id": 1, "box": [100, 51, 300, 200], "px": 31}])
check(trans(jj, "001")["1"].get("px") == 31, "px stored beside the box")
jobs.edit(jj, "001", [{"id": 1, "box": [140, 76, 340, 225]}])
check(trans(jj, "001")["1"].get("px") == 31 and trans(jj, "001")["1"]["box"] == [140, 76, 340, 225], "a move (the frame keeps its size) keeps px")
jobs.edit(jj, "001", [{"id": 1, "box": [100, 51, 320, 200]}])
check("px" not in trans(jj, "001")["1"], "a resized frame drops px")
jobs.edit(jj, "001", [{"id": 1, "box": [100, 51, 300, 200], "px": 31.0}])
jobs.edit(jj, "001", [{"id": 1, "scale": 1.3}])
check("px" not in trans(jj, "001")["1"] and trans(jj, "001")["1"]["box"] == [100, 51, 300, 200], "another scale drops px, the frame stays")
jobs.edit(jj, "001", [{"id": 1, "scale": 1, "px": 40}])
check(trans(jj, "001")["1"].get("px") == 40 and "scale" not in trans(jj, "001")["1"], "px given with the scale's change is kept")
for bad in (8, 401, 31.5, "31", True, float("inf"), float("-inf"), float("nan"), 10 ** 400, [30]):
    refused(lambda: jobs.edit(jj, "001", [{"id": 1, "px": bad}]), f"px {bad!r}", "line 1: px is a whole number from 9 to 400 or null")
refused(lambda: jobs.edit(jj, "001", [{"id": 3, "px": 20}]), "px without a box", "line 3: px goes with a box")
check(trans(jj, "001")["1"].get("px") == 40, "a refused px leaves the stored one")
jobs.edit(jj, "001", [{"id": 1, "px": None}])
check("px" not in trans(jj, "001")["1"] and trans(jj, "001")["1"]["box"] == [100, 51, 300, 200], "px null: the automatic size plan again, the frame stays")
d = jobs.detail(jj)["pages"][0]
u = {x["id"]: x for x in d["units"]}
check(u[1]["box"] == [100, 51, 300, 200] and u[1]["area"] == [100, 51, 300, 200] and u[1]["fit"]["mode"] == "user",
      "detail: box and area of a hand frame (letterer mode user)")
jobs.edit(jj, "001", [{"id": 2, "box": None}])
u2 = jobs.detail(jj)["pages"][0]["units"][1]
check("box" not in trans(jj, "001")["2"] and u2["box"] is None, "box null = automatic")
check(u2["area"] == [560, 40, 760, 223] and u2["bbox"] == [560, 40, 760, 223] and u2["fit"]["mode"] == "fit",
      "detail: an automatic line has its area (from the letterer's report); bbox stays")
check(u[3]["area"] is None and u[3]["box"] is None, "detail: a kept line (not lettered) has no area")
check(d["panels"] == [[0, 0, 800, 1100]] and d["panels_user"] is False, "detail: the detector's panels, not the user's")
# panels: a right panel in the top half and a left one the whole height -> the left one is read first: lines 1, 3, 2
order = lambda: [x["id"] for x in layout(jj, "001")["units"]]   # noqa: E731
check(order() == [1, 2, 3], "the stand-in's order before")
n_log = len(worker_log(jobs.path(jj)))
r = jobs.edit(jj, "001", [], panels=[[405, 0, 800, 550], [0, 0, 400.2, 1100]])
lay = layout(jj, "001")
check(r == {"queued": 0} and lay["panels_user"] == [[405, 0, 800, 550], [0, 0, 400, 1100]] and lay["panels"] == [[0, 0, 800, 1100]],
      "panels stored as the user's; the detector's kept")
check(order() == [1, 3, 2], "panels changed: the lines in reading order again")
check(sorted(trans(jj, "001")) == ["1", "2", "3"] and trans(jj, "001")["1"]["box"] == [100, 51, 300, 200], "ids and their edits kept")
check([(l["cmd"], l["pages"]) for l in worker_log(jobs.path(jj))[n_log:]] == [("typeset", ["001"])], "panels: only lettered again")
d = jobs.detail(jj)["pages"][0]
check(d["panels"] == [[405, 0, 800, 550], [0, 0, 400, 1100]] and d["panels_user"] is True and [x["id"] for x in d["units"]] == [1, 3, 2],
      "detail: the user's panels and the new order")
jobs.edit(jj, "001", [{"id": 2, "tr": "二"}])
check(trans(jj, "001")["2"]["tr"] == "二" and order() == [1, 3, 2], "an edit by id after the new order; order kept (panels left out)")
refused(lambda: jobs.edit(jj, "001", [], panels=[[0, 0, 50, 50]] * 61), "61 panels", "units: panels is a list")
refused(lambda: jobs.edit(jj, "001", [], panels="all"), "panels not a list", "units: panels is a list")
refused(lambda: jobs.edit(jj, "001", [], panels=[[0, 0, 50]]), "a panel of three numbers", "units: panels is a list")
refused(lambda: jobs.edit(jj, "001", [{"id": 1, "tr": "x"}], panels=[[50, 0, 0, 50]]), "a reversed panel", "units: panels")
check(trans(jj, "001")["1"]["tr"] != "x" and layout(jj, "001")["panels_user"][0] == [405, 0, 800, 550], "a refused edit changes nothing")
jobs.edit(jj, "001", [], panels=[])
check(layout(jj, "001")["panels_user"] == [] and jobs.detail(jj)["pages"][0]["panels_user"] is True, "panels [] = all removed")
jobs.edit(jj, "001", [], panels=None)
lay = layout(jj, "001")
check("panels_user" not in lay and order() == [1, 2, 3] and jobs.detail(jj)["pages"][0]["panels_user"] is False,
      "panels null = the detector's again, its order back")
jobs.edit(jk, "003", [], panels=[[0, 0, 800, 1100]])
check("panels_user" not in layout(jk, "003"), "the detector's panels sent back unchanged do not become the user's")
check(len(fake.page_requests()) == n_req and state(jj) == "done", "frame edits never asked the translator; project stays done")
# a line translated again keeps its frame; 🔎 read again drops the page's hand frames
jobs.edit(jk, "003", [{"id": 1, "box": [50, 50, 300, 300]}], panels=[[0, 0, 400, 1100], [400, 0, 800, 1100]])
r = jobs.edit(jk, "003", [{"id": 1, "retranslate": True}])
check(r == {"queued": 1} and until(jk, ("done",)) and trans(jk, "003")["1"]["box"] == [50, 50, 300, 300]
      and "panels_user" in layout(jk, "003"), "🈂 this line: the frames stay")
jobs.redo(jk, "003", "read")
check(until(jk, ("done",)), "read again: done")
check("box" not in trans(jk, "003")["1"] and "panels_user" not in layout(jk, "003")
      and jobs.detail(jk)["pages"][2]["panels_user"] is False, "read again: the hand frames are gone")

# a page whose pieces carry the "read twice" mark: a hand edit letters it again and its new report keeps the fault
lay = layout(jj, "001")
for u in lay["units"]:
    if u["id"] in (1, 2):
        u["repeated"] = [3 - u["id"]]
with open(jobs.path(jj, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump(lay, f, ensure_ascii=False)
jobs.edit(jj, "001", [{"id": 2, "tr": "三"}])
with open(jobs.path(jj, "out", "001_fit.json"), encoding="utf-8") as f:
    fit = json.load(f)
check(all("repeated" in (fit[k].get("faults") or []) for k in ("1", "2")) and "repeated" not in (fit.get("3", {}).get("faults") or []),
      "an edit letters the page again: the pieces marked as read twice keep the fault \"repeated\" in the new report")

jobs.shutdown()
fake.stop()
check.done()
