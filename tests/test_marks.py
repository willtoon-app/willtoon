# SPDX-License-Identifier: AGPL-3.0-only
"""Marked lines, the store (transapp/marks.py): every op (set / clear / page_note / remove / clear_finished / seen / keep /
keep_all / reply), who may send which, the refusals (wrong types, too long, unknown op, unknown page or line, too many),
all-or-none, the text cleaning, a broken or foreign file, the atomic write, the identity guard (a line gone, a box moved
away, a box that still overlaps), changed() by an agent (waiting -> done, answered -> done keeps the reply, no real change
= no flip, was / got), the app's redo (queue_app, app_result with every code), undone, the trimming of finished records,
a deleted page, and the Marks class (unknown project, notify).
Made-up pages and lines only. Usage: <python> tests/test_marks.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import marks  # noqa: E402

check = Check()
root = tmp_root("marks_")
T0 = 1_796_000_000.0


def project(name, pages):
    """A made-up project folder: pages = {page: {line id: (bbox, translation)}}."""
    d = os.path.join(root, name)
    for sub in ("layout", "trans"):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    for page, lines in pages.items():
        put_page(d, page, lines)
    return d


def put_page(d, page, lines, extra=None):
    lay = {"w": 800, "h": 1100, "units": [{"id": i, "bbox": list(b), "src": f"made-up source {i}"} for i, (b, _t) in lines.items()]}
    tr = {"units": {str(i): {"src": f"made-up source {i}", "tr": t, **((extra or {}).get(i) or {})} for i, (_b, t) in lines.items()}}
    with open(os.path.join(d, "layout", page + ".json"), "w", encoding="utf-8") as f:
        json.dump(lay, f)
    with open(os.path.join(d, "trans", page + ".json"), "w", encoding="utf-8") as f:
        json.dump(tr, f)


def lines_of(d):
    def f(page):
        try:
            with open(os.path.join(d, "layout", page + ".json"), encoding="utf-8") as fh:
                lay = json.load(fh)
            with open(os.path.join(d, "trans", page + ".json"), encoding="utf-8") as fh:
                tr = json.load(fh)["units"]
        except OSError:
            return None
        return {str(u["id"]): {"bbox": u["bbox"], "pending": bool((tr.get(str(u["id"])) or {}).get("redo"))} for u in lay["units"]}
    return f


def units(d, page):
    with open(os.path.join(d, "trans", page + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def err(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except marks.MarkError as e:
        return e.code, e.status
    return None


PAGES = {"001": {1: ((40, 40, 240, 160), "First made-up line"), 2: ((300, 60, 520, 200), "Second made-up line"),
                 3: ((60, 400, 260, 520), "Third made-up line")},
         "002": {1: ((100, 100, 300, 220), "Another made-up line"), 2: ((400, 500, 640, 640), "Last made-up line")}}
d = project("p1", PAGES)
L = lines_of(d)


def ap(ops, who="user", now=T0, dd=None):
    return marks.apply(dd or d, ops, who, lines_of(dd) if dd else L, now)


# ---- nothing yet
check(marks.load(d) == marks.empty() and not os.path.exists(marks.path(d)), "no file = the empty set, nothing written by a read")
s, did = marks.guard(d, L)
check(s == marks.empty() and not did and not os.path.exists(marks.path(d)), "guard on no marks: nothing changes, no file")

# ---- set, the comment, clear
s, did = ap([{"op": "set", "page": "001", "line": 2, "note": "  more casual\r\nplease \x07 "}])
m = s["pages"]["001"]["lines"]["2"]
check(did and m == {"state": "waiting", "note": "more casual\nplease", "t": T0, "seq": 1, "at": [300, 60, 520, 200]} and s["rev"] == 1,
      f"set: a waiting mark with the cleaned comment and the line's box ({m})")
check(marks.load(d) == s and not os.path.exists(marks.path(d) + ".tmp"), "written, read back the same, no temp file left")
s, did = ap([{"op": "set", "page": "001", "line": 2}])
check(not did and s["rev"] == 1 and s["pages"]["001"]["lines"]["2"]["note"] == "more casual\nplease", "set again without a note: nothing changes")
s, did = ap([{"op": "set", "page": "001", "line": "2", "note": "shorter"}], now=T0 + 5)
m = s["pages"]["001"]["lines"]["2"]
check(did and m["note"] == "shorter" and m["t"] == T0 and m["seq"] == 2 and s["rev"] == 2, "a new comment on a waiting mark: the note and seq change, the tick time stays")
s, _ = ap([{"op": "set", "page": "001", "line": 1}, {"op": "set", "page": "002", "line": 2, "note": "Korean 한글 ok"},
           {"op": "page_note", "page": "002", "note": "whole page: politer"}])
check(marks.count(s) == 3 and s["pages"]["002"]["note"] == "whole page: politer" and s["pages"]["002"]["lines"]["2"]["note"] == "Korean 한글 ok"
      and s["pages"]["001"]["lines"]["1"]["note"] == "", "several ops in one request; a page comment; an empty comment is fine")
s, did = ap([{"op": "clear", "page": "001", "line": 1}])
check(did and "1" not in s["pages"]["001"]["lines"] and marks.count(s) == 2, "clear: the waiting mark is gone")
s, did = ap([{"op": "clear", "page": "001", "line": 1}, {"op": "remove", "page": "001", "line": 2}])
check(not did and marks.count(s) == 2, "clear of no mark / remove of a waiting mark: nothing changes")
s, _ = ap([{"op": "page_note", "page": "002", "note": ""}])
check("note" not in s["pages"]["002"], "an empty page comment removes it")

# ---- refusals; all or none
rev = marks.load(d)["rev"]
check(err(ap, [{"op": "set", "page": "001", "line": 9}]) == ("no_line", 404), "set on a line the page does not have: no_line")
check(err(ap, [{"op": "set", "page": "009", "line": 1}]) == ("no_page", 404) and err(ap, [{"op": "set", "page": "../001", "line": 1}]) == ("no_page", 404)
      and err(ap, [{"op": "page_note", "page": "009", "note": "x"}]) == ("no_page", 404), "an unknown page / a path as the page: no_page")
check(err(ap, [{"op": "set", "page": "001", "line": 1, "note": "x" * 501}]) == ("too_long", 400)
      and err(ap, [{"op": "set", "page": "001", "line": 1, "note": 5}]) == ("bad_input", 400), "a comment over 500 characters is refused, not cut; a number as the note is refused")
check(err(ap, [{"op": "set", "page": "001", "line": 1, "note": "y" * 500}]) is None, "500 characters exactly are taken")
ap([{"op": "clear", "page": "001", "line": 1}])
rev = marks.load(d)["rev"]
for bad, why in (([], "no ops"), ("set", "not a list"), ([5], "not an object"), ([{"op": "explode"}], "unknown op"), ([{"page": "001"}], "no op"),
                 ([{"op": "set", "page": "001"}], "set without a line"), ([{"op": "set", "page": "001", "line": True}], "true as the line"),
                 ([{"op": "set", "page": "001", "line": 1.5}], "1.5 as the line"), ([{"op": "set", "page": "001", "line": "01"}], "\"01\" as the line"),
                 ([{"op": "set", "page": "001", "line": -1}], "a negative line"), ([{"op": "clear", "line": 1}], "clear without a page"),
                 ([{"op": "set", "page": "001", "line": 1}] * (marks.OPS_MAX + 1), "too many ops")):
    check(err(ap, bad) == ("bad_input", 400), f"refused bad_input: {why}")
check(err(ap, [{"op": "set", "page": "001", "line": 1}, {"op": "set", "page": "001", "line": 9}]) == ("no_line", 404)
      and "1" not in marks.load(d)["pages"]["001"]["lines"] and marks.load(d)["rev"] == rev, "all or none: a refused request writes nothing, the rev stays")
check(err(ap, [{"op": "reply", "page": "001", "line": 2, "text": "x"}]) == ("not_allowed", 403), "reply from the person: not_allowed")
for name in marks.USER_OPS:
    check(err(ap, [{"op": name, "page": "001", "line": 2, "note": "x"}], "agent") == ("not_allowed", 403), f"an agent may not send {name}")
check(marks.load(d)["rev"] == rev, "none of the refusals wrote")

# ---- the agent's reply
check(err(ap, [{"op": "reply", "page": "001", "line": 3, "text": "made-up answer"}], "agent") == ("not_found", 404), "reply to a line that is not marked: not_found")
check(err(ap, [{"op": "reply", "page": "001", "line": 2, "text": "  "}], "agent") == ("bad_input", 400)
      and err(ap, [{"op": "reply", "page": "001", "line": 2, "text": "z" * 1001}], "agent") == ("too_long", 400), "an empty / too long answer is refused")
s, did = ap([{"op": "reply", "page": "001", "line": 2, "text": "The name is spelled this way on purpose."}], "agent", T0 + 60)
m = s["pages"]["001"]["lines"]["2"]
check(did and m["state"] == "answered" and m["by"] == "agent" and m["reply"] == "The name is spelled this way on purpose." and m["reply_t"] == T0 + 60
      and m["note"] == "shorter" and "seen" not in m, f"reply: waiting -> answered, the comment stays ({m})")
s, _ = ap([{"op": "reply", "page": "001", "line": 2, "text": "A second answer."}], "agent", T0 + 70)
check(s["pages"]["001"]["lines"]["2"]["reply"] == "A second answer." and s["pages"]["001"]["lines"]["2"]["state"] == "answered", "a second reply replaces the text")
check(marks.count(s) == 1 and marks.count(s, "answered") == 1, "counts by state")

# ---- seen, keep, tick again, remove, clear_finished
s, _ = ap([{"op": "seen"}])
check(s["pages"]["001"]["lines"]["2"].get("seen") is True and "seen" not in s["pages"]["002"]["lines"]["2"], "seen: the finished marks only")
s, _ = ap([{"op": "set", "page": "001", "line": 2, "note": "again, warmer"}], now=T0 + 100)
m = s["pages"]["001"]["lines"]["2"]
check(m["state"] == "waiting" and m["note"] == "again, warmer" and "reply" not in m and "seen" not in m and m["t"] == T0 + 100, "Tick again: a new waiting mark, the old answer gone")
ap([{"op": "reply", "page": "001", "line": 2, "text": "Left as it is."}], "agent", T0 + 110)
s, did = ap([{"op": "remove", "page": "001", "line": 2}])
check(did and "001" not in s["pages"], "remove: the finished record is gone, and the page with nothing left")
ap([{"op": "set", "page": "001", "line": 1}, {"op": "set", "page": "001", "line": 3}])
ap([{"op": "reply", "page": "001", "line": 1, "text": "a"}, {"op": "reply", "page": "002", "line": 2, "text": "b"}], "agent")
s, _ = ap([{"op": "clear_finished", "page": "001"}])
check(list(s["pages"]["001"]["lines"]) == ["3"] and "2" in s["pages"]["002"]["lines"], "clear_finished of one page leaves the other page's records")
s, _ = ap([{"op": "clear_finished"}])
check(list(s["pages"]) == ["001"] and marks.count(s) == 1, "clear_finished: every finished record gone, the waiting one stays")

# ---- changed() by an agent: was / got, no real change, answered -> done keeps the reply
ap([{"op": "set", "page": "001", "line": 1, "note": "use the nickname"}, {"op": "set", "page": "001", "line": 2}])
before = units(d, "001")
put_page(d, "001", {1: (PAGES["001"][1][0], "First line, renamed"), 2: PAGES["001"][2], 3: PAGES["001"][3]}, {1: {"scale": 1.25}})
done = marks.changed(d, "001", [1, 2, 7], "agent", before, units(d, "001"), "s0003", T0 + 200)
s = marks.load(d)
m = s["pages"]["001"]["lines"]["1"]
check(done == ["1"] and m["state"] == "done" and m["by"] == "agent" and m["done_t"] == T0 + 200 and m["done_step"] == "s0003"
      and m["was"] == {"tr": "First made-up line"} and m["got"] == {"tr": "First line, renamed", "scale": 1.25} and m["note"] == "use the nickname",
      f"changed: the edited line's mark is done, with was / got and the step ({m})")
check(s["pages"]["001"]["lines"]["2"]["state"] == "waiting", "a line named but not changed stays waiting")
check(marks.changed(d, "001", [3], "agent", None, units(d, "001"), None, T0 + 201) == ["3"] and "was" not in marks.load(d)["pages"]["001"]["lines"]["3"]
      and marks.load(d)["pages"]["001"]["lines"]["3"]["got"] == {"tr": "Third made-up line"}, "without `before`: done, no `was` (no undo for it)")
ap([{"op": "reply", "page": "001", "line": 2, "text": "I will look at the name first."}], "agent", T0 + 210)
before = units(d, "001")
put_page(d, "001", {1: (PAGES["001"][1][0], "First line, renamed"), 2: (PAGES["001"][2][0], "Second line, redone"), 3: PAGES["001"][3]}, {1: {"scale": 1.25}})
marks.changed(d, "001", ["2"], "agent", before, units(d, "001"), "s0004", T0 + 220)
m = marks.load(d)["pages"]["001"]["lines"]["2"]
check(m["state"] == "done" and m["reply"] == "I will look at the name first." and m["was"] == {"tr": "Second made-up line"}, "answered -> done: the reply stays")
before = units(d, "001")
put_page(d, "001", {1: (PAGES["001"][1][0], "First line, third wording"), 2: (PAGES["001"][2][0], "Second line, redone"), 3: PAGES["001"][3]})
marks.changed(d, "001", [1], "agent", before, units(d, "001"), "s0005", T0 + 230)
m = marks.load(d)["pages"]["001"]["lines"]["1"]
check(m["was"] == {"tr": "First made-up line"} and m["got"] == {"tr": "First line, third wording"} and m["done_step"] == "s0005",
      "a second change of a done line: the first `was` stays, `got` and the step are the newer ones")
check(marks.changed(d, "002", [1], "agent") == [] and marks.changed(d, "009", [1], "agent") == [], "changed on a page without marks: nothing")


def was_after(got, now_is, keeps=None, **kw):
    """The agent left line 1 as `got`; it reads `now_is` when the agent changes it to "again". -> the mark's `was`."""
    m0 = {"state": "done", "by": "agent", "note": "", "t": T0, "seq": 1, "at": [1, 1, 9, 9], "done_t": T0,
          "was": {"tr": "at first"}, **({"got": got} if got else {}), **kw}
    dd = os.path.join(d, "between")
    os.makedirs(dd, exist_ok=True)
    marks._save(dd, {"v": 1, "rev": 1, "seq": 1, "pages": {"001": {"lines": {"1": m0}}}}, T0)
    marks.changed(dd, "001", [1], "agent", {"1": now_is} if now_is else None, {"1": {"tr": "again"}}, None, T0 + 9,
                  **({"keeps": keeps} if keeps else {}))
    m1 = marks.load(dd)["pages"]["001"]["lines"]["1"]
    check(m1["got"] == {"tr": "again"} and m1["state"] == "done", "... its `got` is the newer change")
    return m1.get("was")


SPEC = {"for": "one", "spec": {"size": 20}, "by": "agent"}
PLAN = {"for": "one", "spec": {"size": 30}, "by": "model"}
for got, now_is, keeps, want, what in (
        ({"tr": "one"}, {"tr": "one"}, None, "at first", "the line as the agent left it: the first `was` stays"),
        ({"tr": "one"}, {"tr": "typed"}, None, {"tr": "typed"}, "the person typed over it: their words"),
        ({"tr": "one"}, {"tr": "one", "scale": 1.5}, None, {"tr": "one", "scale": 1.5}, "the person made it larger: their size"),
        ({"tr": "one"}, {"tr": "one", "keep": True}, None, {"tr": "one", "keep": True}, "the person kept it as drawn"),
        ({"tr": "one"}, {"tr": "one", "keep": False}, None, "at first", "a stored choice that says what holds anyway is no change"),
        ({"tr": "one"}, {"tr": "one", "keep": True}, {"1": True}, "at first", "... also where the line is kept when nobody chose"),
        ({"tr": "one"}, {"tr": "one", "keep": False}, {"1": True}, {"tr": "one", "keep": False}, "... and the other choice is one"),
        ({"tr": "one"}, {"tr": "one", "look": PLAN}, None, "at first", "letters this app planned for it are nobody's change"),
        ({"tr": "one", "look": PLAN}, {"tr": "one"}, None, "at first", "... gone again: neither"),
        ({"tr": "one", "look": SPEC}, {"tr": "one"}, None, {"tr": "one"}, "the agent's lettering taken off by the person is one"),
        ({"tr": "one", "look": SPEC}, {"tr": "typed", "look": PLAN}, None, {"tr": "typed", "look": PLAN}, "their words, with the letters they had"),
        (None, {"tr": "typed"}, None, "at first", "nothing known of what the agent left: the first `was` stays"),
        ({"tr": "one"}, None, None, "at first", "nothing known of the line before: the first `was` stays")):
    w = was_after(got, now_is, keeps)
    check(w == ({"tr": want} if isinstance(want, str) else want), f"changed again, {what} ({w})")
w = was_after({"tr": "one"}, {"tr": "one"}, undone=True)
check(w == {"tr": "one"}, f"changed again after \"Undo this change\": the line as it was then ({w})")
s, _ = ap([{"op": "reply", "page": "001", "line": 1, "text": "Done: the nickname is used now."}], "agent")
check(s["pages"]["001"]["lines"]["1"]["state"] == "done" and s["pages"]["001"]["lines"]["1"]["reply"].startswith("Done:"), "a reply on a done mark: attached, still done")

# ---- keep, keep_all, undone
s, _ = ap([{"op": "keep", "page": "001", "line": 1}])
check(s["pages"]["001"]["lines"]["1"].get("kept") is True and s["pages"]["001"]["lines"]["1"].get("seen") is True and "kept" not in s["pages"]["001"]["lines"]["2"], "keep: that record only")
s, _ = ap([{"op": "keep_all"}])
check(all(m.get("kept") and m.get("seen") for m in s["pages"]["001"]["lines"].values()), "keep_all: every done record")
m = marks.undone(d, "001", 2, T0 + 300)
check(m and m.get("undone") is True and m["state"] == "done" and "kept" not in m, "undone: the mark stays done and says so")
check(marks.undone(d, "001", 9) is None and marks.undone(d, "002", 1) is None, "undone on no mark: None")

# ---- the app's redo
d2 = project("p2", PAGES)
ap([{"op": "set", "page": "001", "line": 1, "note": "more formal"}, {"op": "set", "page": "001", "line": 2}, {"op": "set", "page": "001", "line": 3, "note": "bigger letters"},
    {"op": "page_note", "page": "001", "note": "all lines: a child speaks"}, {"op": "set", "page": "002", "line": 1}], dd=d2)
took = marks.queue_app(d2, "001", units(d2, "001"), T0 + 10)
s = marks.load(d2)
check(took == {"1": "more formal", "2": "all lines: a child speaks", "3": "bigger letters"}, f"queue_app: each line's comment, else the page's ({took})")
check(all(m.get("queued") == "app" and m["state"] == "waiting" and "was" in m for m in s["pages"]["001"]["lines"].values())
      and "queued" not in s["pages"]["002"]["lines"]["1"], "the marks taken say so and keep the line as it was; another page's mark does not")
put_page(d2, "001", {1: (PAGES["001"][1][0], "First line, formal"), 2: PAGES["001"][2], 3: PAGES["001"][3]})
out = marks.app_result(d2, "001", {"1": "changed", "2": "same", "3": "kept", "8": "changed"}, units(d2, "001"), "s0002", T0 + 20)
s = marks.load(d2)["pages"]["001"]["lines"]
check(sorted(out) == ["1", "2", "3"] and s["1"]["state"] == "done" and s["1"]["by"] == "app" and s["1"]["was"] == {"tr": "First made-up line"}
      and s["1"]["got"] == {"tr": "First line, formal"} and "queued" not in s["1"], f"app_result changed: done by the app with was / got ({s['1']})")
check(s["2"]["state"] == "answered" and s["2"]["by"] == "app" and s["2"]["code"] == "same" and "reply" not in s["2"] and "was" not in s["2"]
      and s["3"]["code"] == "kept", "app_result same / kept: answered, with the code as the answer")
ap([{"op": "set", "page": "001", "line": 2, "note": "try again"}], dd=d2)
marks.queue_app(d2, "001", units(d2, "001"), T0 + 25)
marks.app_result(d2, "001", {"2": "failed"}, now=T0 + 26)
m = marks.load(d2)["pages"]["001"]["lines"]["2"]
check(m["state"] == "waiting" and "queued" not in m and "was" not in m and m["note"] == "try again", "app_result failed: the mark waits again")
s, _ = ap([{"op": "reply", "page": "001", "line": 3, "text": "The size is fine for this frame."}], "agent", dd=d2)
check("code" not in s["pages"]["001"]["lines"]["3"] and s["pages"]["001"]["lines"]["3"]["reply"].startswith("The size"), "an agent's reply replaces the app's code")

# ---- the identity guard
d3 = project("p3", PAGES)
ap([{"op": "set", "page": "001", "line": 1}, {"op": "set", "page": "001", "line": 2}, {"op": "set", "page": "001", "line": 3}, {"op": "set", "page": "002", "line": 1},
    {"op": "page_note", "page": "002", "note": "made-up page note"}], dd=d3)
marks.queue_app(d3, "001", {"3": {"tr": "Third made-up line"}})
# the page is read again: line 1 moved a little (still the same balloon), line 2 is another balloon now, line 3 is gone
put_page(d3, "001", {1: ((50, 46, 250, 170), "First made-up line"), 2: ((60, 700, 260, 820), "A different balloon")})
s, did = marks.guard(d3, lines_of(d3))
check(did and list(s["pages"]["001"]["lines"]) == ["1"], f"guard: a moved-but-overlapping box keeps its mark; another box under the same id and a missing line lose theirs ({list(s['pages']['001']['lines'])})")
os.remove(os.path.join(d3, "layout", "002.json"))
s, did = marks.guard(d3, lines_of(d3))
check(did and "002" not in s["pages"], "guard: a page that is gone loses its marks and its comment")
ap([{"op": "set", "page": "001", "line": 2}], dd=d3)
marks.queue_app(d3, "001", {"2": {"tr": "A different balloon"}})
s, did = marks.guard(d3, lines_of(d3))
check(did and "queued" not in s["pages"]["001"]["lines"]["2"], "guard: 'this app is redoing it' on a line that does not wait for the translator is cleared")
put_page(d3, "001", {1: ((50, 46, 250, 170), "First made-up line"), 2: ((60, 700, 260, 820), "A different balloon")}, {2: {"redo": True}})
marks.queue_app(d3, "001", {"2": {"tr": "A different balloon"}})
s, did = marks.guard(d3, lines_of(d3))
check(s["pages"]["001"]["lines"]["2"].get("queued") == "app" and "queued" not in s["pages"]["001"]["lines"]["1"],
      "guard: a line that still waits for the translator keeps it (a line taken with it that does not wait is plain waiting again)")
s, did = marks.guard(d3, lines_of(d3))
check(not did, "guard: nothing left to change, nothing written")
check(marks.iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0 and marks.iou([0, 0, 10, 10], [10, 0, 20, 10]) == 0.0 and abs(marks.iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9
      and marks.iou([0, 0, 10, 10], None) == 0.0 and marks.iou([0, 0, 10, 10], [3, 3, 3, 9]) == 0.0, "iou: same, apart, half over, no box, an empty box")

# ---- a broken or foreign file
d4 = project("p4", PAGES)
for body, why in (("{ not json", "broken JSON"), ("[1, 2]", "a list"), ('{"v": 2, "pages": {}}', "another version"), ("[" * 5000, "a deep nest")):
    with open(marks.path(d4), "w", encoding="utf-8") as f:
        f.write(body)
    check(marks.load(d4) == marks.empty(), f"{why}: read as no marks")
with open(marks.path(d4), "w", encoding="utf-8") as f:
    json.dump({"v": 1, "rev": 4, "seq": 2, "pages": {
        "001": {"note": 7, "lines": {"1": {"state": "waiting", "note": "kept", "t": T0, "seq": 3, "at": [1, 2, 3, 4], "junk": "x", "queued": "robot"},
                                     "2": {"state": "exploded", "t": T0}, "x": {"state": "waiting", "t": T0}, "3": {"state": "waiting"},
                                     "4": {"state": "done", "t": T0, "note": "n" * 501}, "5": "text",
                                     "6": {"state": "done", "t": T0, "was": {"tr": "a", "evil": 1}, "got": {"tr": "b", "scale": 1.5}, "seen": "yes", "kept": True}}},
        "../etc": {"lines": {"1": {"state": "waiting", "t": T0}}}, "002": "text", "003": {"lines": []}}}, f)
s = marks.load(d4)
check(s["rev"] == 4 and s["seq"] == 3 and list(s["pages"]) == ["001"] and sorted(s["pages"]["001"]["lines"]) == ["1", "6"] and "note" not in s["pages"]["001"],
      f"a file with bad entries: the well-formed marks are read, the rest left out ({s['pages']})")
check(s["pages"]["001"]["lines"]["1"] == {"state": "waiting", "note": "kept", "t": T0, "seq": 3, "at": [1, 2, 3, 4]}
      and s["pages"]["001"]["lines"]["6"] == {"state": "done", "t": T0, "seq": 0, "note": "", "got": {"tr": "b", "scale": 1.5}, "kept": True},
      "unknown fields, a wrong `queued`, a `was` with a foreign key and a non-boolean `seen` are dropped")
s, did = ap([{"op": "set", "page": "002", "line": 1}], dd=d4)
check(did and s["rev"] == 5 and s["pages"]["002"]["lines"]["1"]["seq"] == 4 and json.load(open(marks.path(d4), encoding="utf-8"))["rev"] == 5,
      "the next write goes on from the file's rev and seq and writes the cleaned set")

# ---- limits and trimming
d5 = project("p5", {"001": {i: ((i * 10, 0, i * 10 + 8, 8), f"made-up {i}") for i in range(1, 9)}})
old_max, old_fin = marks.MARKS_MAX, marks.FINISHED_MAX
marks.MARKS_MAX, marks.FINISHED_MAX = 5, 2
try:
    ap([{"op": "set", "page": "001", "line": i} for i in range(1, 6)], dd=d5)
    check(err(ap, [{"op": "set", "page": "001", "line": 6}], dd=d5) == ("too_many", 409), "more waiting marks than the limit: too_many")
    for i in range(1, 5):
        ap([{"op": "reply", "page": "001", "line": i, "text": f"answer {i}"}], "agent", T0 + i, dd=d5)
    s = marks.load(d5)["pages"]["001"]["lines"]
    check(sorted(s) == ["3", "4", "5"] and s["5"]["state"] == "waiting", f"finished records beyond the limit: the oldest go, a waiting mark never ({sorted(s)})")
    s, _ = ap([{"op": "set", "page": "001", "line": 7}], now=T0 + marks.FINISHED_AGE + 100, dd=d5)
    check(sorted(s["pages"]["001"]["lines"]) == ["5", "7"], "finished records older than 30 days go at the next write")
finally:
    marks.MARKS_MAX, marks.FINISHED_MAX = old_max, old_fin

# ---- a deleted page
check(marks.drop_page(d2, "001") and "001" not in marks.load(d2)["pages"] and "002" in marks.load(d2)["pages"] and not marks.drop_page(d2, "001"),
      "drop_page: that page's marks go, once")

# ---- line_fields
check(marks.line_fields({"tr": "a", "keep": False, "scale": 1.249, "font": "made", "dir": "v", "box": [1, 2, 30, 40.4], "px": 22, "redo": True, "faults": ["x"]})
      == {"tr": "a", "keep": False, "scale": 1.25, "font": "made", "dir": "v", "box": [1, 2, 30, 40], "px": 22}, "line_fields: the fields an edit sets, nothing else")
check(marks.line_fields({"ko": "old key", "scale": 0, "font": "", "dir": "x", "px": 22, "keep": "yes"}) == {"tr": "old key"} and marks.line_fields(None) == {"tr": ""},
      "line_fields: the older key, automatic choices left out, px only with a box")

# ---- the Marks class
events = []
M = marks.Marks(lambda pid, *p: os.path.join(root, pid, *p), lambda pid: pid in ("p1", "p2", "p3", "p6") and os.path.isdir(os.path.join(root, pid)),
                lambda e, x: events.append((e, x)))
project("p6", PAGES)
check(err(M.get, "nope") == ("no_project", 404) and err(M.apply, "nope", [{"op": "seen"}]) == ("no_project", 404) and err(M.get, None) == ("no_project", 404),
      "an unknown project: no_project")
check(M.agent_changed("nope", "001", [1]) == [] and M.app_result("nope", "001", {"1": "same"}) == [] and M.drop_page("nope", "001") is None,
      "the hooks never raise for an unknown project")
s = M.apply("p6", [{"op": "set", "page": "001", "line": 1, "note": "made-up wish"}])
check(events == [("marks", {"id": "p6", "rev": 1})] and M.get("p6") == s and len(events) == 1, "apply tells the page (marks, id, rev); a read that changes nothing does not")
M.apply("p6", [{"op": "set", "page": "001", "line": 1, "note": "made-up wish"}])
check(len(events) == 1, "an apply that changes nothing tells nobody")
before = M.units("p6", "001")
put_page(os.path.join(root, "p6"), "001", {1: (PAGES["001"][1][0], "First line by the agent"), 2: PAGES["001"][2], 3: PAGES["001"][3]})
check(M.agent_changed("p6", "001", [1], before, "s0001") == ["1"] and events[-1] == ("marks", {"id": "p6", "rev": 2})
      and M.get("p6")["pages"]["001"]["lines"]["1"]["was"] == {"tr": "First made-up line"}, "Marks.agent_changed: done, was from `before`, the page is told")
check(M.undone("p6", "001", 1)["undone"] is True and events[-1][1]["rev"] == 3, "Marks.undone tells the page")
M.apply("p6", [{"op": "set", "page": "001", "line": 2}])
check(M.queue_app("p6", "001") == {"2": ""} and M.app_result("p6", "001", {"2": "same"}) == ["2"]
      and M.get("p6")["pages"]["001"]["lines"]["2"]["code"] == "same", "Marks.queue_app / app_result")
ln = M.lines("p6", "001")
check(ln["1"]["bbox"] == [40, 40, 240, 160] and ln["1"]["pending"] is False and M.lines("p6", "009") is None and M.lines("p6", "../x") is None,
      "Marks.lines: the page's lines with their boxes; None for no such page")
n = len(events)
M.drop_page("p6", "001")
check(len(events) == n + 1 and M.get("p6")["pages"] == {}, "Marks.drop_page tells the page")

# ---- "Not a miss" (left_ok): a leftover spot kept as its box in the page's `ok`, never counted as a mark
dk = project("pok", PAGES)
s, did = ap([{"op": "left_ok", "page": "001", "box": [120, 40, 300, 96]}], dd=dk)
check(did and s["pages"]["001"] == {"lines": {}, "ok": [[120, 40, 300, 96]]} and s["rev"] == 1 and marks.count(s) == 0,
      f"left_ok: the spot's box kept in the page's ok, no mark counted ({s['pages']})")
check(marks.load(dk) == s, "…written, and a page with only ok is kept on the way back (not an empty page)")
s, did = ap([{"op": "left_ok", "page": "001", "box": [122, 42, 302, 98]}], dd=dk)
check(not did and s["pages"]["001"]["ok"] == [[120, 40, 300, 96]], "the same spot again (IoU over 0.5): nothing changes")
s, did = ap([{"op": "left_ok", "page": "001", "box": [140.4, 400, 280, 452]}, {"op": "set", "page": "001", "line": 1}], dd=dk)
check(did and s["pages"]["001"]["ok"] == [[120, 40, 300, 96], [140, 400, 280, 452]] and marks.count(s) == 1,
      f"another spot is added beside the first (whole pixels), and ticks live beside it ({s['pages']['001']})")
s, did = ap([{"op": "clear", "page": "001", "line": 1}], dd=dk)
check("001" in s["pages"] and len(s["pages"]["001"]["ok"]) == 2, "untick the page's last mark: the page stays for its ok spots")
for bad in (None, [1, 2, 3], [5, 5, 1, 9], [0, 0, "a", 4], "0,0,5,5"):
    check(err(ap, [{"op": "left_ok", "page": "001", "box": bad}], dd=dk) == ("bad_input", 400), f"left_ok with a bad box {bad!r}: bad_input")
check(err(ap, [{"op": "left_ok", "box": [0, 0, 5, 5]}], dd=dk) == ("bad_input", 400), "left_ok without a page: bad_input")
check(err(ap, [{"op": "left_ok", "page": "009", "box": [0, 0, 5, 5]}], dd=dk) == ("no_page", 404), "left_ok on no such page: no_page")
check(err(ap, [{"op": "left_ok", "page": "001", "box": [0, 0, 5, 5]}], "agent", dd=dk) == ("not_allowed", 403),
      "an agent cannot say Not a miss (the person's op)")
s, _ = ap([{"op": "left_ok", "page": "002", "box": [i * 10, 0, i * 10 + 5, 5]} for i in range(marks.OK_MAX + 5)], dd=dk)
check(len(s["pages"]["002"]["ok"]) == marks.OK_MAX and s["pages"]["002"]["ok"][0] == [50, 0, 55, 5],
      f"at most OK_MAX spots a page, the newest kept ({len(s['pages']['002']['ok'])})")
c = marks.clean({"v": marks.VERSION, "rev": 3, "pages": {"003": {"lines": {}, "ok": [[0, 0, 5, 5], "junk", [1, 2], [9, 9, 1, 1]]},
                                                         "004": {"lines": {}, "ok": "junk"}}})
check(c["pages"] == {"003": {"lines": {}, "ok": [[0, 0, 5, 5]]}}, f"clean keeps the well-formed ok boxes, and drops a page with none ({c['pages']})")
s, did = marks.guard(dk, lines_of(dk))
check("001" in s["pages"] and s["pages"]["001"]["ok"] and "002" in s["pages"], "guard keeps the pages that hold only ok spots")
# ---- its Undo (left_ok_undo, the toast's Undo): the kept boxes overlapping it go, so the spot is counted again
s, did = ap([{"op": "left_ok_undo", "page": "001", "box": [121, 41, 301, 97]}], dd=dk)
check(did and s["pages"]["001"]["ok"] == [[140, 400, 280, 452]], f"left_ok_undo takes the overlapping box away, the other stays ({s['pages']['001']})")
s, did = ap([{"op": "left_ok_undo", "page": "001", "box": [120, 40, 300, 96]}], dd=dk)
check(not did, "the same Undo again: nothing changes")
s, did = ap([{"op": "left_ok_undo", "page": "003", "box": [0, 0, 5, 5]}], dd=dk)
check(not did, "Undo on a page with no kept spot: nothing changes, nothing refused")
s, did = ap([{"op": "left_ok_undo", "page": "001", "box": [140, 400, 280, 452]}], dd=dk)
check(did and "001" not in s["pages"], f"the page's last kept spot undone (no mark, no comment): the page entry goes ({sorted(s['pages'])})")
check(err(ap, [{"op": "left_ok_undo", "page": "001", "box": [5, 5, 1, 9]}], dd=dk) == ("bad_input", 400), "left_ok_undo with a bad box: bad_input")
check(err(ap, [{"op": "left_ok_undo", "box": [0, 0, 5, 5]}], dd=dk) == ("bad_input", 400), "left_ok_undo without a page: bad_input")
check(err(ap, [{"op": "left_ok_undo", "page": "002", "box": [50, 0, 55, 5]}], "agent", dd=dk) == ("not_allowed", 403),
      "an agent cannot undo a Not a miss either (the person's op)")

check.done()
