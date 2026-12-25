# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.letter (lines lettered by the person's AI agent, transapp/letter_write) with the stand-ins: a spec and a
new text written in one step per page (what "edit"; "letter" when only the lettering changed), the stored look (by, for,
the checked spec), the answer (pages, lines, skipped, clamped, lettering), the pages lettered by one worker run; skipped
lines (kept, changed, same, waiting, page hidden); lettering null / "app"; a new text without a lettering drops the look;
one bad lettering refuses the whole call with nothing written (bad_arguments; SVG with the switch off: not_available);
the shape refusals; the page budget; ↶ Undo of a lettering step; the marked-lines seam; the page's 💾 Apply and
a line's look (DESIGN_37 §4: new text, same text, a new size or font kept in the lettering by numbers and 100 % = as it
was made, dir, keep, frames: unchanged, a drag of the same size moves the look, another frame drops it; a look set or
removed through Apply); the SVG switch; headless Session.letter;
the route …/letter (answer, 400 with its code, nothing written). Made-up pages and lines only.
Usage: <python> tests/test_jobs_letter.py"""
import asyncio
import io
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import headless, history, langs, letter_write, line_looks, server  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _edit_kind  # noqa: E402
from transapp.letter_write import LetterRefused  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import letter_spec  # noqa: E402

check = Check()
root = tmp_root("jobs_letter_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def trans(jid, p):
    return rj(jobs.path(jid, "trans", p + ".json"))["units"]


def put_trans(jid, p, units):
    path = jobs.path(jid, "trans", p + ".json")
    t = rj(path)
    t["units"] = units
    with open(path, "w", encoding="utf-8") as f:
        json.dump(t, f, ensure_ascii=False)


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def steps(jid, p):
    return [(s["who"], s["what"], s.get("n")) for s in jobs.history(jid, p)["steps"]]


def snapshot(jid):
    out = {"job": jobs.read(jid), "log": nlog(jid)}
    for d in ("trans", "layout", "hist"):
        base = jobs.path(jid, d)
        for n in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            if n.endswith(".json"):
                with open(os.path.join(base, n), "rb") as f:
                    out[d + "/" + n] = f.read()
    return out


def refused(jid, case, needle, pages, code="bad_arguments", **kw):
    before = snapshot(jid)
    try:
        jobs.letter(jid, pages, **kw)
        check(False, f"refused: {case}")
    except LetterRefused as e:
        check(needle in str(e) and e.code == code and snapshot(jid) == before,
              f"refused ({e.code}), nothing written: {case} ({str(e)[:100]})")


def spec(lines, center, h=30, **more):
    return {"spec": {"letter_height_px": h, "lines": lines, "center": center, **more}}


def line(i, **kw):
    return {"id": i, **kw}


PNG = page_png()   # 800 x 1100: line 1 in a balloon at the left, line 2 at the top right, line 3 a sound effect (kept)
jid = jobs.create("Made-up letters", [], [(f"{i}.png", PNG) for i in range(1, 4)], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, 90), "a made-up project of 3 pages done")
T1 = trans(jid, "001")["1"]["tr"]

# ---- the history knows the step; the step kind of a lettering-only change
check("letter" in history.WHAT, "history: 'letter' is a step kind")
_b = {"layout": {"units": [{"id": 1}]}, "trans": {"units": {"1": {"tr": "A"}}}}
_a = {"layout": {"units": [{"id": 1}]}, "trans": {"units": {"1": {"tr": "A", "look": {"v": 1}}}}}
_c = {"layout": {"units": [{"id": 1}]}, "trans": {"units": {"1": {"tr": "B", "look": {"v": 1}}}}}
check(_edit_kind(_b, _a) == ("letter", 1) and _edit_kind(_b, _c) == ("edit", 1) and _edit_kind(_a, _a) is None,
      "_edit_kind: only a look changed = letter, a text too = edit, nothing = None")

# ---- a spec and a new text on two pages: files, one step per page, one worker run, the answer
n = nlog(jid)
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, tr="HELLO THERE", lettering=spec(["HELLO", "THERE"], [140, 220])),
                                                line(2, tr="FINE THANKS", lettering=spec(["FINE THANKS"], [660, 130],
                                                                                         fill="#cc0000"))]},
                      {"page": "002", "lines": [line(1, was=T1, lettering=spec([T1], [140, 220], h=2000))]}])
u1, u2 = trans(jid, "001")["1"], trans(jid, "001")["2"]
check(r["pages"] == [{"page": "001", "lines": 2, "step": "s0001"}, {"page": "002", "lines": 1, "step": "s0001"}]
      and r["lines"] == 3 and r["skipped"] == [] and r["lettering"] == "done",
      f"the answer: pages with lines and step ids, lines, nothing skipped, lettered ({r})")
check(len(r["clamped"]) == 1 and r["clamped"][0]["page"] == "002" and r["clamped"][0]["line"] == 1
      and any("letter_height" in s for s in r["clamped"][0]["notes"]),
      f"clamped: the 2000 px letter height named with its line ({r['clamped']})")
check(u1["tr"] == "HELLO THERE" and u1["look"]["by"] == "agent" and u1["look"]["for"] == "HELLO THERE"
      and u1["look"]["spec"]["lines"] == ["HELLO", "THERE"] and u1["look"]["spec"]["letter_height_px"] == 30
      and u2["look"]["spec"]["fill"] == "#cc0000" and line_looks.state(u1) == "agent",
      "the line file: the new text and its look (by agent, for = the text, the checked spec)")
check(cmds(jid, n) == [("typeset", ["001", "002"])], f"one worker run letters both pages ({cmds(jid, n)})")
check(steps(jid, "001") == [("agent", "edit", 2)] and steps(jid, "002") == [("agent", "letter", 1)],
      f"one step per page: edit when a text changed, letter when only the lettering did ({steps(jid, '001')}, "
      f"{steps(jid, '002')})")
check(jobs.read(jid)["redo"] == [] and jobs.read(jid)["state"] == "done", "no letter entry left; the project stays done")

# ---- the same lettering again: skipped "same"; a look-only change: a letter step
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["HELLO", "THERE"], [140, 220]))]}])
check(r["lines"] == 0 and r["skipped"] == [{"page": "001", "line": 1, "why": "same"}] and r["lettering"] == "none",
      f"the same lettering again: skipped same, nothing lettered ({r})")
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, tr="hello there", lettering=spec(["HELLO", "THERE"], [150, 230]))]}])
check(r["lines"] == 1 and steps(jid, "001")[-1] == ("agent", "edit", 1), "a new text (other case) and a move: an edit step")
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["HELLO", "THERE"], [160, 240]))]}])
check(r["lines"] == 1 and steps(jid, "001")[-1] == ("agent", "letter", 1) and trans(jid, "001")["1"]["look"]["spec"]["center"]
      == [160, 240], "only the lettering moved: a letter step, the new centre stored")

# ---- skipped: kept, changed (was); a waiting line is taken; "app"; null; a text without a lettering drops the look
t = trans(jid, "002")
t["2"]["redo"] = True       # waiting to be translated again, and the translator model never answered (none runs)
t["2"]["hint"] = "shorter"
put_trans(jid, "002", t)
jobs._set(jid, redo=(jobs.read(jid).get("redo") or []) + [{"page": "002", "what": "line"}])
r = jobs.letter(jid, [{"page": "002", "lines": [line(3, lettering=spec(["BANG"], [400, 1000])),
                                                line(1, was="an older text", lettering="app"),
                                                line(2, tr="NOT NOW")]}])
w2 = trans(jid, "002")["2"]
check(r["skipped"] == [{"page": "002", "line": 3, "why": "kept"}, {"page": "002", "line": 1, "why": "changed"}]
      and r["lines"] == 1 and w2["tr"] == "NOT NOW" and "redo" not in w2 and "hint" not in w2,
      f"skipped: kept, changed; the waiting line is written and waits no more ({r['skipped']}, {w2})")
check(not any(x.get("page") == "002" for x in jobs.read(jid).get("redo") or [])
      and jobs.detail(jid)["pages"][1]["units"][1]["pending"] is False,
      "the page's last waiting line answered: the page no longer waits for the model (job redo, detail pending)")
t["2"].pop("redo")
t["2"].pop("hint")
put_trans(jid, "002", t)
r = jobs.letter(jid, [{"page": "002", "lines": [line(1, lettering="app"), line(2, tr="A NEW SECOND LINE")]}])
u = trans(jid, "002")
check(r["lines"] == 2 and u["1"]["look"].get("default") is True and line_looks.state(u["1"]) == "app_by_agent"
      and u["2"]["tr"] == "A NEW SECOND LINE" and "look" not in u["2"],
      "\"app\": this app's letterer chosen (a default look); a text alone: written, no look")
r = jobs.letter(jid, [{"page": "001", "lines": [line(2, tr="SOMETHING ELSE")]}])
check(r["lines"] == 1 and "look" not in trans(jid, "001")["2"], "a new text without a lettering drops the old look")
r = jobs.letter(jid, [{"page": "002", "lines": [line(1, lettering=None)]}])
check(r["lines"] == 1 and "look" not in trans(jid, "002")["1"] and steps(jid, "002")[-1] == ("agent", "letter", 1),
      "lettering null removes the look (a letter step)")

# ---- a hidden page is skipped
jobs.set_hidden(jid, "003", True, "user")
r = jobs.letter(jid, [{"page": "003", "lines": [line(1, tr="HIDDEN")]}])
check(r["skipped"] == [{"page": "003", "line": 1, "why": "page_hidden"}] and r["lines"] == 0, "a hidden page is skipped")
jobs.set_hidden(jid, "003", False, "user")

# ---- refusals: one bad lettering refuses everything, nothing written
good = {"page": "001", "lines": [line(1, tr="ALL NEW", lettering=spec(["ALL NEW"], [140, 220]))]}
refused(jid, "a lettering whose lines are another text", "does not write the line's translation",
        [good, {"page": "002", "lines": [line(1, lettering=spec(["OTHER WORDS"], [140, 220]))]}])
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="40 40 200 100"><text x="140" y="100" font-size="30" '
       'font-family="comic">ALL NEW</text></svg>')
refused(jid, "an SVG with the switch off (left out: off)", "", [good, {"page": "002", "lines": [line(1, tr="ALL NEW",
                                                                                                    lettering={"svg": SVG})]}],
        code="not_available")
refused(jid, "an unknown spec key", "", [{"page": "001", "lines": [line(1, lettering={"spec": {"lines": ["X"],
                                                                                              "center": [9, 9], "zz": 1}})]}])
refused(jid, "an unknown page", "no such page", [{"page": "009", "lines": [line(1, tr="X")]}])
refused(jid, "an unknown line", "no line 7", [{"page": "001", "lines": [line(7, tr="X")]}])
refused(jid, "a line key not in the contract", "only id, tr, was and lettering",
        [{"page": "001", "lines": [line(1, tr="X", box=[1, 2, 3, 4])]}])
refused(jid, "a line twice", "each line once", [{"page": "001", "lines": [line(1, tr="X"), line("1", tr="Y")]}])
refused(jid, "neither tr nor lettering", "give lettering", [{"page": "001", "lines": [line(1, was="X")]}])
refused(jid, "a page twice", "each page once", [{"page": "001", "lines": [line(1, tr="X")]},
                                                {"page": "001", "lines": [line(2, tr="Y")]}])
refused(jid, "not a list", "pages:", {"page": "001"})
refused(jid, "a blank text", "not blank", [{"page": "001", "lines": [line(1, tr="  ")]}])
refused(jid, "a call over the byte limit", "bytes",
        [{"page": "001", "lines": [line(1, tr="Y", was="Z" * (line_looks.CALL_BYTES + 10))]}])
_pb = line_looks.PAGE_BYTES
line_looks.PAGE_BYTES = 300
refused(jid, "a page over its lettering budget", "more than the 300", [good])
line_looks.PAGE_BYTES = _pb

# ---- SVG with the switch on: stored, sanitised, region
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, tr="ALL NEW", lettering={"svg": SVG})]}], svg_ok=True)
u = trans(jid, "001")["1"]
check(r["lines"] == 1 and line_looks.kind(u["look"]) == "svg" and u["look"]["region"] == [40, 40, 240, 140]
      and "<svg" in u["look"]["svg"], "an SVG lettering with the switch on: stored with its region")

# ---- ↶ Undo of a lettering step brings the look before it back
before_look = trans(jid, "001")["1"]["look"]
r = jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [200, 300]))]}])
jobs.history_step(jid, "001", "undo", r["pages"][0]["step"])
check(trans(jid, "001")["1"]["look"] == before_look, "↶ Undo of a letter step: the look before is back")
jobs.history_step(jid, "001", "redo")
check(trans(jid, "001")["1"]["look"]["spec"]["center"] == [200, 300], "↷ Redo: the new look again")

# ---- the marked-lines seam (Jobs._marks_agent -> marks.agent_changed), only for the agent, only lines
# really changed (the store's own filter compares the lines' fields, `look` included)
calls = []
real_marks = jobs.marks


class FakeMarks:
    def units(self, project_id, page):
        return real_marks.units(project_id, page)

    def agent_changed(self, project_id, page, line_ids, before=None, step=None, keeps=None):
        calls.append((project_id, page, list(line_ids), sorted((before or {}).keys())))
        return list(line_ids)


jobs.marks = FakeMarks()
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [210, 310])),
                                            line(2, tr="SOMETHING ELSE")]}])
check(calls == [(jid, "001", ["1"], ["1", "2", "3"])],
      f"marks: the agent's really changed lines (as text ids) with the page before ({calls})")
calls.clear()
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [220, 320]))]}], who="user")
check(calls == [], "marks: a person's lettering does not touch them")
jobs.marks = real_marks

# the real store: a ☑ marked line the agent letters is done; "Undo this change" puts the look before back
real_marks.apply(jid, [{"op": "set", "page": "001", "line": 1, "note": "made-up wish"}])
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [230, 330]))]}])
mk = real_marks.get(jid)["pages"]["001"]["lines"]["1"]
check(mk["state"] == "done" and mk.get("by") == "agent" and (mk.get("was") or {}).get("look", {}).get("spec", {}).get("center") == [220, 320]
      and (mk.get("got") or {}).get("look", {}).get("spec", {}).get("center") == [230, 330],
      f"marks (real store): the marked line the agent lettered is done, with the look before and after ({mk.get('state')}, {mk.get('by')})")
jobs.mark_undo(jid, "001", 1)
check(trans(jid, "001")["1"]["look"]["spec"]["center"] == [220, 320]
      and real_marks.get(jid)["pages"]["001"]["lines"]["1"].get("undone"),
      "marks (real store): Undo this change puts the line's look before back, the mark says undone")

# ---- the page's 💾 Apply and a line's look (DESIGN_37 §4)
def own(page="001", k="1"):
    return trans(jid, page)[k].get("look")


def reset(text="ALL NEW"):
    jobs.letter(jid, [{"page": "001", "lines": [line(1, tr=text, lettering=spec([text], [140, 220]))]}])
    return own()


lk = reset()
r = jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW"}, {"id": 2, "tr": trans(jid, "001")["2"]["tr"]}])
check(own() == lk and "looks_dropped" not in r, "Apply with the same text sent back keeps the look")
r = jobs.edit(jid, "001", [{"id": 1, "tr": "A HAND-WRITTEN LINE"}])
check(own() is None and r.get("looks_dropped") == 1, f"Apply with a new text drops the look ({r})")
lk = reset()
r = jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW", "scale": 1, "font": "", "dir": ""}])
check(own() == lk, "Apply with the automatic scale / font / dir sent back keeps it")


# a new letter size or font stays in a lettering by numbers: only that changes, and 100 % is the lettering as it was made
def field(name, page="001", k="1"):
    return trans(jid, page)[k].get(name)


def drawn():
    with open(jobs.path(jid, "trans", "001.json"), "rb") as f:
        return f.read()


rich = {"outline": {"color": "#ffffff", "width_px": 4}, "shadow": {"color": "#000000", "dx": 2, "dy": -3}, "angle_deg": 10}
jobs.letter(jid, [{"page": "001", "lines": [line(1, tr="ALL NEW", lettering=spec(["ALL NEW"], [140, 220], **rich))]}])
lk = own()
r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.4}])
sp = own()["spec"]
check("looks_dropped" not in r and field("scale") == 1.4 and [sp["letter_height_px"], sp["outline"]["width_px"], sp["shadow"]["dx"],
      sp["shadow"]["dy"]] == [42, 5.6, 2.8, -4.2],
      f"Apply with another letter size keeps the lettering: height, outline and shadow x 1.4 ({r}, {sp})")
check({k: v for k, v in sp.items() if k not in ("letter_height_px", "outline", "shadow")}
      == {k: v for k, v in lk["spec"].items() if k not in ("letter_height_px", "outline", "shadow")}
      and {k: v for k, v in own().items() if k != "spec"} == {k: v for k, v in lk.items() if k != "spec"},
      "… everything else of it as it was: lines, middle, turn, colours, by, t")
at14 = own()
r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.4, "font": "", "dir": ""}])
check(own() == at14 and field("scale") == 1.4, "… the same size sent back changes nothing")
jobs.edit(jid, "001", [{"id": 1, "scale": 0.85}])
check(own()["spec"]["letter_height_px"] == 25.5, f"… 140 % to 85 %: x 0.85 of the lettering as it was made ({own()['spec']['letter_height_px']})")
jobs.edit(jid, "001", [{"id": 1, "scale": 0}])
check(own() == lk and field("scale") is None, "… and back at 100 %: the very same lettering")
before = drawn()
for s in (1.05, 1.1, 1.15, 1.2, 1.35, 1.6, 2.0, 1.85, 1.3, 0.95, 0.7, 0.6, 0.65, 1):
    jobs.edit(jid, "001", [{"id": 1, "scale": s}])
check(drawn() == before, "… after fourteen sizes up and down and back at 100 %: the line file byte for byte")

# ↶ Undo and Redo of a new size: the picture before, the size field with it
jobs.edit(jid, "001", [{"id": 1, "scale": 1.4}])
check(own() == at14, "a new size again")
jobs.history_step(jid, "001", "undo")
check(own() == lk and field("scale") is None, "Undo of a new size: the lettering and the size as before")
jobs.history_step(jid, "001", "redo")
check(own() == at14 and field("scale") == 1.4, "Redo: both again")
jobs.edit(jid, "001", [{"id": 1, "scale": 0}])

# the ends: a length at the end of its range, a corner at the page's edge -> the size really reached is the one stored
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [140, 220], h=8))]}])
r = jobs.edit(jid, "001", [{"id": 1, "scale": 0.6}])
check("looks_dropped" not in r and own()["spec"]["letter_height_px"] == 6 and field("scale") == 0.75,
      f"8 px letters at 60 %: 6 px is the smallest, 75 % is stored ({own()['spec']['letter_height_px']}, {field('scale')})")
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [140, 220],
                                                                  outline={"color": "#ffffff", "width_px": 32}))]}])
check(field("scale") is None, "a new lettering by numbers starts at 100 %: the older size of the line is gone")
jobs.edit(jid, "001", [{"id": 1, "scale": 2}])
check(own()["spec"]["outline"]["width_px"] == 40 and own()["spec"]["letter_height_px"] == 37.5 and field("scale") == 1.25,
      f"an outline at its widest holds the letters back too: they keep their shape ({own()['spec']}, {field('scale')})")
quad = [[20, 100], [260, 110], [255, 180], [25, 170]]
for c in ([0, 0], [800, 1100]):
    jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], c, quad=quad))]}])
    r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.1}])
    check("looks_dropped" not in r and own() is not None and own()["spec"]["center"] == c and field("scale") == 1.1,
          f"four corners with an unused center at {c}: the lettering grows and stays ({own() and own()['spec']['center']}, {field('scale')})")
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [140, 140], quad=quad))]}])
lkq = own()
jobs.edit(jid, "001", [{"id": 1, "scale": 2}])
q = own()["spec"]["quad"]
check(1.1 <= field("scale") <= 1.17 and all(0 <= x <= 800 and 0 <= y <= 1100 for x, y in q)
      and abs((q[1][0] - q[0][0]) / 240 - field("scale")) < 0.01,
      f"letters set into four corners grow with them, up to the page's edge ({field('scale')}, {q})")
jobs.edit(jid, "001", [{"id": 1, "scale": 1}])
check(own() == lkq, "… and back at 100 % the four corners are the old ones")
r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.5, "box": [30, 80, 400, 300]}])
check(own() is None and r.get("looks_dropped") == 1 and field("scale") == 1.5 and field("box") == [30, 80, 400, 300],
      f"a size past that end beside a text box of another size: this app letters the line, at the size asked for ({field('scale')})")
jobs.edit(jid, "001", [{"id": 1, "scale": 0, "box": None}])

# another font: only the font; the project's own font by its name too; one the language does not have is refused
lk = reset()
r = jobs.edit(jid, "001", [{"id": 1, "font": "en_shout"}])
sp = own()["spec"]
check("looks_dropped" not in r and field("font") == "en_shout" and sp["font"] == "en_shout"
      and {k: v for k, v in sp.items() if k not in ("font", "weight")}
      == {k: v for k, v in lk["spec"].items() if k not in ("font", "weight")},
      f"Apply with another font keeps the lettering and changes only the font ({r}, {sp})")
base_font = (jobs.read(jid).get("options") or {}).get("font") or langs.default_font("en")
jobs.edit(jid, "001", [{"id": 1, "font": ""}])
check(own()["spec"]["font"] == base_font and field("font") is None, f"… \"\" = the project's font ({own()['spec'].get('font')})")
reset()
r = jobs.edit(jid, "001", [{"id": 1, "font": base_font}])
check(own()["spec"].get("font") == base_font and field("font") is None and "looks_dropped" not in r,
      "the project's font asked for by its name, on a lettering that stands in another one: it changes")
jobs.edit(jid, "001", [{"id": 1, "font": "en_shout"}])
jobs.letter(jid, [{"page": "001", "lines": [line(1, lettering=spec(["ALL NEW"], [140, 220], font="en_comic"))]}])
check(field("font") == "en_shout" and own()["spec"]["font"] == "en_comic", "(the agent letters the line in another font than its field)")
jobs.edit(jid, "001", [{"id": 1, "font": "en_shout"}])
check(own()["spec"]["font"] == "en_shout", "… the field's font chosen again: it changes")
before = drawn()
try:
    jobs.edit(jid, "001", [{"id": 1, "font": "ja_antique"}])
    check(False, "a font of another language is refused")
except ValueError as e:
    check(drawn() == before, f"a font of another language is refused, nothing written ({e})")
jobs.edit(jid, "001", [{"id": 1, "font": ""}])

# size, font and a drag of the same size in one Apply; a new text beside a new size; a direction; an SVG lettering
lk = reset()
area = rj(jobs.path(jid, "out", "001_fit.json"))["1"]["area"]
r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.2, "font": "en_shout", "px": 30,
                            "box": [area[0] + 10, area[1] + 5, area[2] + 10, area[3] + 5]}])
check(own()["spec"]["letter_height_px"] == 36 and own()["spec"]["font"] == "en_shout" and own().get("off") == [10, 5]
      and field("box") is None and "looks_dropped" not in r, f"a new size, a font and a drag in one Apply: all three ({own()})")
r = jobs.edit(jid, "001", [{"id": 1, "tr": "OTHER WORDS", "scale": 1.3}])
check(own() is None and r.get("looks_dropped") == 1 and field("scale") == 1.3, "a new text beside a new size drops it, as before")
jobs.edit(jid, "001", [{"id": 1, "scale": 1.6}])
check(own() is None and field("scale") == 1.6, "a line without a lettering of its own takes a new size as before")
jobs.edit(jid, "001", [{"id": 1, "font": "", "scale": 0}])
if letter_spec.svg_available()[0]:
    for what, u in (("size", {"scale": 1.4}), ("font", {"font": "en_shout"})):
        jobs.letter(jid, [{"page": "001", "lines": [line(1, tr="ALL NEW", lettering={"svg": SVG})]}], svg_ok=True)
        r = jobs.edit(jid, "001", [{"id": 1, **u}])
        check(own() is None and r.get("looks_dropped") == 1, f"an SVG lettering is dropped by a new {what}, as before")
        jobs.edit(jid, "001", [{"id": 1, "font": "", "scale": 0}])

# ☑ hosted "Undo this change" after a new size: the record with its size comes back exactly, not made larger twice
lk = reset()
jobs.edit(jid, "001", [{"id": 1, "scale": 1.3}])
was = own()
rec = {k: was[k] for k in ("by", "t", "spec")}
jobs.edit(jid, "001", [{"id": 1, "tr": "A HAND-WRITTEN LINE", "scale": 0}])
jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW", "scale": 1.3, "font": "", "dir": "", "look": {"restore": rec}}])
check(own() == was and field("scale") == 1.3, "{restore} with its size: the lettering as it was at 130 %")
jobs.edit(jid, "001", [{"id": 1, "scale": 0}])
check(own()["spec"] == lk["spec"], "… and its 100 % is still the lettering as it was made")
reset()
jobs.edit(jid, "001", [{"id": 1, "look": "app"}], who="agent")
r = jobs.edit(jid, "001", [{"id": 1, "scale": 1.3}])
check(own().get("default") is True and "looks_dropped" not in r, "…\"this app's letterer\" stays with a size change")
reset()
r = jobs.edit(jid, "001", [{"id": 1, "keep": True}])
check(own() is None and r.get("looks_dropped") == 1, "keep as drawn drops the look")
jobs.edit(jid, "001", [{"id": 1, "keep": False}])
lk = reset()
area = rj(jobs.path(jid, "out", "001_fit.json"))["1"]["area"]
moved = [area[0] + 10, area[1] + 5, area[2] + 10, area[3] + 5]
r = jobs.edit(jid, "001", [{"id": 1, "box": moved, "px": 30}])
check(own().get("off") == [10, 5] and "box" not in trans(jid, "001")["1"] and own()["spec"] == lk["spec"],
      f"a drag of the same size moves the look (off), no frame stored ({own().get('off')}, area {area})")
r = jobs.edit(jid, "001", [{"id": 1, "box": [area[0], area[1], area[2] + 80, area[3] + 40]}])
check(own() is None and trans(jid, "001")["1"].get("box") == [area[0], area[1], area[2] + 80, area[3] + 40]
      and r.get("looks_dropped") == 1, "another frame drops the look, the frame is kept")
lk = reset()
box = trans(jid, "001")["1"]["box"]
r = jobs.edit(jid, "001", [{"id": 1, "box": box}])
check(own() == lk and "looks_dropped" not in r, "the line's own frame sent back unchanged keeps the look")
jobs.edit(jid, "001", [{"id": 1, "box": None}])
r = jobs.edit(jid, "001", [{"id": 1, "look": None}])
check(own() is None, "Apply with look null removes it")
jobs.edit(jid, "001", [{"id": 1, "look": spec(["ALL NEW"], [300, 300])}])
check(own()["by"] == "user" and own()["spec"]["center"] == [300, 300] and steps(jid, "001")[-1][:2] == ("user", "letter"),
      "Apply with a spec look: stored, by user, a letter step")
try:
    jobs.edit(jid, "001", [{"id": 1, "look": {"svg": SVG}}])
    check(False, "Apply refuses an SVG look")
except LetterRefused as e:
    check(e.code == "not_available" and "letter call" in str(e), f"Apply refuses an SVG look ({e})")
try:
    jobs.edit(jid, "001", [{"id": 1, "look": spec(["WRONG WORDS"], [300, 300])}])
    check(False, "Apply refuses a look of another text")
except LetterRefused as e:
    check(e.code == "bad_arguments", "Apply refuses a look of another text, as letter does")

# ---- ☑ the hosted "Undo this change": {restore: the look as the detail gave it} puts it back exactly
lk = reset()
area = rj(jobs.path(jid, "out", "001_fit.json"))["1"]["area"]
jobs.edit(jid, "001", [{"id": 1, "box": [area[0] + 10, area[1] + 5, area[2] + 10, area[3] + 5], "px": 30}])
was = own()
pub = json.loads(json.dumps({u["id"]: u for u in jobs.detail(jid)["pages"][0]["units"]}[1]["look"]))
rec = {k: pub[k] for k in ("by", "t", "off", "spec") if k in pub}
jobs.edit(jid, "001", [{"id": 1, "tr": "A HAND-WRITTEN LINE"}])
gone = own()
jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW", "look": {"restore": rec}}])
check(gone is None and was.get("off") == [10, 5] and was["by"] == "agent" and own() == was,
      f"Apply with {{restore}}: the look the detail gave comes back exactly, by agent and its move kept, after the user's own edit ({own()})")
jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW", "look": {"restore": dict(rec, t=12345, by="model")}}], who="user")
check(own()["t"] == 12345 and own()["by"] == "model" and own()["for"] == "ALL NEW",
      "… its time and maker are the record's, not this edit's")
jobs.edit(jid, "001", [{"id": 1, "look": {"restore": {"by": "agent", "t": 99, "default": True}}}])
check(own() == {"v": 1, "by": "agent", "for": "ALL NEW", "t": 99, "default": True}, "… this app's letterer put back as it was")
before = own()
for bad, why in ((dict(rec, spec=dict(rec["spec"], letter_height_px=900)), "a spec the check would clamp"),
                 (dict(rec, spec=dict(rec["spec"], lines=["WRONG WORDS"])), "a spec of another text"),
                 (dict(rec, by="robot"), "an unknown maker"), ({"svg": SVG, "by": "agent", "t": 1}, "an SVG look")):
    try:
        jobs.edit(jid, "001", [{"id": 1, "tr": "ALL NEW", "look": {"restore": bad}}])
        check(False, f"Apply refuses a restore of {why}")
    except LetterRefused as e:
        check(e.code == "bad_arguments" and own() == before, f"Apply refuses a restore of {why}, nothing written ({e})")
jobs.edit(jid, "001", [{"id": 1, "box": None}])
reset()   # (the detail's part below reads line 1 with the agent's own lettering)

# ---- the project detail's part: lettering, look (no SVG text), facts (same bbox only), balloon
lay1 = rj(jobs.path(jid, "layout", "001.json"))
b1, b2 = lay1["units"][0]["bbox"], lay1["units"][1]["bbox"]
with open(jobs.path(jid, "out", "001_facts.json"), "w", encoding="utf-8") as f:
    json.dump({"v": 1, "lines": {"1": {"bbox": [int(round(v)) for v in b1], "src_px": 31, "src_dir": "v"},
                                 "2": {"bbox": [1, 2, 3, 4], "src_px": 9}}}, f)
jobs.letter(jid, [{"page": "001", "lines": [line(2, tr="ALL NEW", lettering={"svg": SVG})]}], svg_ok=True)
du = {u["id"]: u for u in jobs.detail(jid)["pages"][0]["units"]}
check(du[1]["lettering"] == "agent" and du[1]["look"]["spec"]["center"] and du[1]["facts"] == {"src_px": 31, "src_dir": "v"}
      and du[1]["balloon"] == [30, 30, 250, 436],
      f"detail: lettering, the look, the facts of this very line, its balloon ({ {k: du[1].get(k) for k in ('lettering', 'facts', 'balloon')} })")
check(du[2]["lettering"] == "agent" and "svg" not in du[2]["look"] and du[2]["look"]["svg_bytes"] > 0
      and "facts" not in du[2] and "balloon" not in du[2],
      "detail: an SVG look gives its size only; facts of another bbox are not given; no balloon outside balloons")
check("lettering" not in du[3] and "look" not in du[3], "detail: a line without a look has neither key")
os.remove(jobs.path(jid, "out", "001_facts.json"))

# ---- the SVG switch
_sv = letter_write.svg_switch
on = bool(letter_spec.svg_available()[0])
check(_sv({}, local=True) == on and _sv({}, local=False) is False and _sv({"agent": {"letter_svg": True}}, local=False) == on
      and _sv({"agent": {"letter_svg": False}}, local=True) is False and _sv({"agent": {"letter_svg": "yes"}}, local=False) is False,
      "svg_switch: left out = local on / hosted off; a real true on; false off; a string is no true")

# ---- headless Session.letter: lettered in the call, the answer under "letter", SVG off unless switched on
s = headless.Session(cfg) if hasattr(headless, "Session") else None
if s is not None:
    s.jobs = jobs
    out = s.letter(jid, [{"page": "002", "lines": [line(2, lettering=spec(["A NEW SECOND LINE"], [660, 130]))]}])
    check(out["letter"]["lettering"] == "done" and out["letter"]["lines"] == 1 and out["id"] == jid,
          "headless Session.letter: job.json plus the answer, lettered in the call")
    try:
        s.letter(jid, [{"page": "002", "lines": [line(2, tr="ALL NEW", lettering={"svg": SVG})]}])
        check(False, "headless: SVG refused with the switch left out")
    except LetterRefused as e:
        check(e.code == "not_available", "headless: SVG refused (not_available) with the switch left out")
else:
    check(False, "headless.Session exists")


# ---- the route …/letter
async def route():
    rcfg = make_cfg(tmp_root("jobs_letter_route_"), fake.url)
    app = server.make_app(rcfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    rj_ = app["jobs_for"]("local")
    rj_.poll = 0.1
    base = f"http://127.0.0.1:{port}"
    try:
        pid = rj_.create("Made-up route", [], [("1.png", PNG)], {"src": "ja", "dst": "en"})
        wait_for(lambda: rj_.read(pid)["state"] == "done" and rj_.current != pid, 90)
        async with aiohttp.ClientSession() as cs:
            url = f"{base}/api/projects/{pid}/letter"
            body = {"pages": [{"page": "001", "lines": [line(1, tr="ROUTE TEXT", lettering=spec(["ROUTE TEXT"], [140, 220]))]}]}
            async with cs.post(url, json=body, headers={history.WHO_HEADER: "agent"}) as resp:
                a = await resp.json()
                check(resp.status == 200 and a["lines"] == 1 and a["lettering"] == "done", f"route: 200 and the answer ({a})")
            look = rj(rj_.path(pid, "trans", "001.json"))["units"]["1"]["look"]
            check(look["by"] == "agent", "route: the agent header makes by agent")
            bad = {"pages": [{"page": "001", "lines": [line(1, lettering=spec(["OTHER"], [140, 220]))]}]}
            async with cs.post(url, json=bad) as resp:
                a = await resp.json()
                check(resp.status == 400 and a.get("code") == "bad_arguments" and "does not write" in a["error"],
                      f"route: a refused lettering is 400 with its code ({resp.status}, {a})")
            async with cs.post(url, json={"pages": [], "sync": True}) as resp:
                check(resp.status == 400, "route: only pages is taken")
            # a part of a page picture (transapp/page_crop.py), what the review pictures are made of
            furl = f"{base}/api/projects/{pid}/file"
            async with cs.get(f"{furl}/out/001.png?crop=100,200,300,300&max=100") as resp:
                body = await resp.read()
                pic = Image.open(io.BytesIO(body))
                check(resp.status == 200 and resp.content_type == "image/png" and pic.size == (100, 50)
                      and resp.headers.get("X-Willtoon-Crop") == "100,200,300,300,0.5",
                      f"file route ?crop=&max=: the part, scaled, said in the header ({resp.status}, {pic.size}, {resp.headers.get('X-Willtoon-Crop')})")
            async with cs.get(f"{furl}/src/001?crop=700,1000,900,1300") as resp:
                body = await resp.read()
                check(resp.status == 200 and resp.headers.get("X-Willtoon-Crop") == "700,1000,800,1100,2"
                      and Image.open(io.BytesIO(body)).size == (200, 200), "… the original by its stem; a rectangle cut at the edges, enlarged at most 2 ×")
            async with cs.get(f"{furl}/out/001.png?crop=1,2,3") as resp:
                a = await resp.json()
                check(resp.status == 400 and "crop" in a["error"], f"… a malformed crop: 400 with the sentence ({a})")
            async with cs.get(f"{furl}/out/001.png?crop=0,0,10,10&max=9999") as resp:
                check(resp.status == 400, "… max past 2048: 400")
            async with cs.get(f"{furl}/out/001.png?crop=5000,5000,6000,6000") as resp:
                check(resp.status == 400, "… a rectangle off the picture: 400")
            async with cs.get(f"{furl}/out/001.png") as resp:
                check(resp.status == 200 and "X-Willtoon-Crop" not in resp.headers and Image.open(io.BytesIO(await resp.read())).size == (800, 1100),
                      "… without crop: the whole file as before")
    finally:
        await runner.cleanup()


asyncio.run(route())
fake.stop()
check.done()
