# SPDX-License-Identifier: AGPL-3.0-only
"""jobs._translate_page with a reply whose lines sit on the wrong pieces (each line's copied "start" is another piece's):
asked once more, the better reply kept, lines that only traded places put back, the others never set but asked again in
smaller requests (half a page, then a piece alone) and marked when they stay unsure; a sound effect that reads like speech
becomes a text piece before the erase. A stand-in model object (no server, no GPU). Made-up text only.
Usage: <python> tests/test_translate_shift.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()


class Model:
    """Answers page requests from a list of prepared replies (the last one repeats)."""
    vision = False

    def __init__(self, replies):
        self.replies, self.asked = list(replies), 0

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        r = self.replies[min(self.asked, len(self.replies) - 1)]
        self.asked += 1
        self.schema = schema
        return json.dumps({"lines": r, "names": []}, ensure_ascii=False)


units = [{"id": 1, "kind": "text", "bubble": 0, "src": "さむいけどたのしい"},
         {"id": 2, "kind": "text", "bubble": 1, "src": "あらきれいなはなをもらった"},
         {"id": 3, "kind": "text", "bubble": 2, "src": "いるならもっとあげるよ"}]
good = [{"id": 1, "start": "さむい", "text": "Cold, but it's fun"}, {"id": 2, "start": "あらきれ", "text": "Oh, pretty flowers"},
        {"id": 3, "start": "いるなら", "text": "Need more? Have some"}]
rotated = [{"id": 1, "start": "あらきれ", "text": "Oh, pretty flowers"}, {"id": 2, "start": "いるなら", "text": "Need more? Have some"},
           {"id": 3, "start": "さむい", "text": "Cold, but it's fun"}]
half = [{"id": 1, "start": "さむい", "text": "Cold, but it's fun"}, {"id": 2, "start": "いるなら", "text": "Need more? Have some"},
        {"id": 3, "start": "いるな", "text": "If you need some, take more"}]   # (a whole line: a half one is asked again for that)
opts = {"src": "ja", "dst": "en", "picture": False}
root = tmp_root("translate_shift_")
logs = []
cfg = make_cfg(root, "http://127.0.0.1:9")


def run(replies):
    m = Model(replies)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    res = jobs._translate_page("x", "001", units, {}, "", opts)
    run.schema = m.schema
    return m.asked, [res["units"][str(i)]["tr"] for i in (1, 2, 3)]


asked, trs = run([good])
lines_schema = run.schema["properties"]["lines"]
check(lines_schema.get("minItems") == 3 and lines_schema.get("maxItems") == 3,
      "the page request's schema asks for exactly one line per piece (an empty line list cannot be decoded)")
check(asked == 1 and trs == ["Cold, but it's fun", "Oh, pretty flowers", "Need more? Have some"], f"lines on their pieces: one request ({asked})")
asked, trs = run([rotated, good])
check(asked == 2 and trs[0] == "Cold, but it's fun" and trs[2] == "Need more? Have some" and "wrong piece" in logs[-1],
      f"a rotated reply is asked again and the clean answer kept ({asked}, {trs})")
asked, trs = run([rotated, rotated])
check(asked == 2 and trs == ["Cold, but it's fun", "Oh, pretty flowers", "Need more? Have some"],
      f"rotated twice: the lines that only traded places are put back ({trs})")
asked, trs = run([half, half, good])
check(trs == ["Cold, but it's fun", "Oh, pretty flowers", "Need more? Have some"] and asked == 5,
      f"a misplaced line that is no clean swap is never set: that piece, the one it belongs to and the one before are asked alone ({asked}, {trs})")

# ---- two boxes of two halves each: the model numbered every half, so all later lines stand one or two boxes too late and the
# last two are missing. Made-up lines of the shape seen in a real comic.
from transapp import translate  # noqa: E402
from transapp.translate import PIECES_HEAD  # noqa: E402

BAKE = [("NOBODY SELLS THEM HERE...", "Die verkauft hier keiner..."), ("...SO I BAKE MY OWN ROLLS!", "...also backe ich selbst!"),
        ("FLOUR, SALT, YEAST...", "Mehl, Salz, Hefe..."), ("...AND A PINCH OF SUGAR.", "...und eine Prise Zucker."),
        ("THAT SMELLS GOOD!", "Das riecht aber gut!"), ("MAY I HAVE ONE?", "Darf ich eins haben?"),
        ("TAKE TWO.", "Nimm dir zwei."), ("THANK YOU, GRANDMA.", "Danke, Oma.")]
SAYS = dict(BAKE)
BOXES = [" ".join(a for a, _b in BAKE[n:m]) for n, m in ((0, 2), (2, 4), (4, 5), (5, 6), (6, 7), (7, 8))]
WANT = [" ".join(b for _a, b in BAKE[n:m]).replace("... ...", "... ") for n, m in ((0, 2), (2, 4), (4, 5), (5, 6), (6, 7), (7, 8))]
bake = [{"id": i, "kind": "text", "bubble": i, "src": s} for i, s in enumerate(BOXES, 1)]
de = {"src": "en", "dst": "de", "picture": False}


def said(i, part):
    return {"id": i, "text": part[1], "start": " ".join(part[0].split()[:2])}


slid = [said(i, BAKE[i - 1]) for i in range(1, 7)]
twice = [{**said(1, BAKE[n]), "id": i} for n, i in enumerate((1, 1, 2, 2, 3, 4))]


class Baker:
    """Answers each request right, piece by piece, unless `script` (a list, or a function of the pieces) has an answer."""
    vision = False

    def __init__(self, script=()):
        self.script, self.asked = script, []

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        text = next(p["text"] for p in messages[-1]["content"] if p.get("type") == "text")
        pieces = [json.loads(x) for x in text.split(PIECES_HEAD, 1)[1].splitlines() if x.strip()]
        self.asked.append([p["id"] for p in pieces])
        self.last = text
        r = (self.script(pieces, len(self.asked)) if callable(self.script)
             else self.script[len(self.asked) - 1] if len(self.asked) <= len(self.script) else None)
        if r is None:
            r = []
            for p in pieces:
                parts = [(a, b) for a, b in BAKE if a in p["text"]]
                r.append({"id": p["id"], "text": " ".join(b for _a, b in parts), "start": " ".join(p["text"].split()[:2])})
        return json.dumps({"lines": r, "names": []}, ensure_ascii=False)


def ask(script=(), boxes=bake, **kw):
    m, log = Baker(script), []
    res = Jobs(cfg, m, None, start=False, recover=False, log=log.append)._translate_page(
        "x", "001", [dict(u) for u in boxes], {}, "", de, **kw)["units"]
    m.log = log
    # (how many dots stand between two halves is the polish's business)
    return (m, [res[str(u["id"])]["tr"].replace("......", "...") for u in boxes],
            [res[str(u["id"])].get("faults") or [] for u in boxes])


m, trs, marks = ask()
check(len(m.asked) == 1 and trs == WANT and not any(marks), f"a page whose lines are on their boxes: one request, no mark ({m.asked})")
m, trs, marks = ask([slid, slid])
check(trs == WANT and not any(marks), f"every half numbered, twice: each box has its own whole line, no mark ({trs}, {marks})")
check(m.asked[2:] == [[1, 2, 3], [4, 5, 6]], f"... asked again in two halves of the page, no more ({m.asked})")
m, trs, marks = ask([twice, slid])
check(trs == WANT and not any(marks) and len(m.asked) == 4,
      f"a number twice, then every half numbered: the same request is not sent a third time ({m.asked}, {trs})")
m, trs, marks = ask([twice, twice])
check(trs == WANT and not any(marks), f"a number twice, both times: asked in smaller parts too ({trs}, {marks})")


def halves_again(pieces, n):
    """The page and its halves with every half of a box numbered; a box alone, or its parts, right."""
    if len(pieces) < 3:
        return None
    parts = [(a, b) for p in pieces for a, b in BAKE if a in p["text"]]
    return [said(p["id"], x) for p, x in zip(pieces, parts)]


m, trs, marks = ask(halves_again)
check(trs == WANT and not any(marks), f"the halves of the page slide too: box by box ({trs}, {marks})")
check(all(len(x) <= 2 for x in m.asked[4:]) and len(m.asked) <= 2 + 2 + 6, f"... one small request a box at most ({m.asked})")


def stubborn(pieces, n):
    """Every request, also a box alone and the parts of one, comes back with another box's words."""
    if len(pieces) > 2:
        return halves_again(pieces, n)
    return [said(p["id"], BAKE[7 if BAKE[4][0] in p["text"] else 4]) for p in pieces]


m, trs, marks = ask(stubborn)
check(trs[0] in ("", BAKE[0][1]) and trs[1:3] == ["", ""] and marks[0] and marks[1:3] == [["empty"], ["empty"]],
      f"never put right: no box gets another box's words, and each one is marked to be checked ({trs}, {marks})")
check(trs[3:] == WANT[3:] and not any(marks[3:]), f"... and the half of the page that came back right is kept ({trs}, {marks})")
check(len(m.asked) <= 2 + 2 + 2 * 6 + 1, f"... and the asking ends ({len(m.asked)} requests)")
lone = [dict(x) for x in slid]
m, trs, marks = ask(lambda pieces, n: slid if len(pieces) == 6 else None if len(pieces) > 1 or pieces[0]["id"] != 4 else [
    {"id": 4, "text": "Darf ich eins haben?", "start": "Bitte sehr"}])
check(trs == WANT, f"a box's line whose copied letters are nobody's: set ({trs})")

# one box cut in two, the box after it carries the rest: its own line is lost (the old check saw nothing: the copied letters
# come from the middle of a box)
two = [bake[0], bake[2]]
cut = [said(1, BAKE[0]), {**said(1, BAKE[1]), "id": 3}]
m, trs, marks = ask([cut, cut], boxes=two)
check(trs == [WANT[0], WANT[2]] and not any(marks), f"the second half of a box in the next box is never set there ({trs}, {marks})")
m, trs, marks = ask([cut, cut], boxes=two, same_page="MAY I HAVE ONE? -> Darf ich eins haben?")
check(trs == [WANT[0], WANT[2]] and not any(marks), f"... nor when the two lines are redone by hand ({trs}, {marks})")
check("Darf ich eins haben?" in m.last, "... and the page's other lines still go along")

# a box's line that begins in the middle of the box: its first half is lost
late = [said(1, BAKE[1])] + [said(i, BAKE[i + 2]) for i in (2, 3)]
some = [bake[0], {**bake[2], "id": 2}, {**bake[3], "id": 3}]
m, trs, marks = ask([late], boxes=some)
check(trs == [WANT[0], WANT[2], WANT[3]] and not any(marks) and len(m.asked) == 2,
      f"a line that left its box's first half out: that box asked again, whole ({m.asked}, {trs}, {marks})")
m, trs, marks = ask(lambda pieces, n: late if len(pieces) == 3 else [said(1, BAKE[1])] if len(pieces) == 1 else [
    said(p["id"], BAKE[1]) for p in pieces], boxes=some)
check(marks == [["shift"], [], []] and trs[1:] == WANT[2:4],
      f"... never whole: marked to be checked ({trs}, {marks})")

# a box that says the same word again and again, its second half in the next box: both halves begin like the box
runs = [{"id": 1, "kind": "text", "bubble": 1, "src": "HURRY! HURRY! HURRY!"}, {**bake[2], "id": 2}, {**bake[3], "id": 3}]
cut = [{"id": 1, "text": "Schnell!", "start": "HURRY!"}, {"id": 2, "text": "Schnell! Schnell!", "start": "HURRY! HURRY!"},
       said(3, BAKE[4])]
m, trs, marks = ask(lambda pieces, n: cut if len(pieces) == 3 else [
    {"id": 1, "text": "Schnell! Schnell! Schnell!", "start": "HURRY!"}] if "HURRY" in pieces[0]["text"] else None, boxes=runs)
check(trs == ["Schnell! Schnell! Schnell!", WANT[2], WANT[3]] and not any(marks),
      f"a box of one word three times, cut in two: whole again ({m.asked}, {trs}, {marks})")

# two boxes in one line, every later line one box too early: the first line holds its neighbour's words
early = [{**said(1, BAKE[4]), "text": BAKE[4][1] + " " + BAKE[5][1]}, said(2, BAKE[6]), said(3, BAKE[7]), said(4, BAKE[7])]
some = [{**bake[2], "id": 1}, {**bake[3], "id": 2}, {**bake[4], "id": 3}, {**bake[5], "id": 4}]
m, trs, marks = ask(lambda pieces, n: early if len(pieces) == 4 else None, boxes=some)
check(trs == WANT[2:6] and not any(marks), f"two boxes joined in one line: each box its own again ({m.asked}, {trs}, {marks})")

# a copy of one short word: 난 is a whole word of the box before, and no letter of its own box
ko = [{"id": 1, "kind": "text", "bubble": 1, "src": "다 봤다고. 난 다 알아."}, {"id": 2, "kind": "text", "bubble": 2, "src": "잘 자."}]
kt = {i: u["src"] for i, u in enumerate(ko, 1)}
check(translate.whose("난", 2, kt) == 1 and translate.whose("다", 2, kt) == 1 and translate.whose("봤", 2, kt) is None
      and translate.whose("잘", 2, kt) == 2 and translate.whose("난", 2, kt, True) is None,
      "a copy of one letter: only a whole word of the box before is that box's, and it is never proof enough to drop a line")
ids, cuts = translate.doubtful({"lines": [{"id": 1, "start": "다 봤다고", "text": "x"}, {"id": 2, "start": "난", "text": "y"}]}, ko)
check(ids == {1, 2}, f"... and both boxes are asked again ({ids}, {cuts})")

# letters that stand in the middle of two boxes (WHO in WHOLE): both are asked again
two = [{"id": 1, "src": "WHAT?! WHO ARE YOU?!"}, {"id": 2, "src": "THE WHOLE TOWN CAME."}]
ids, _cuts = translate.doubtful({"lines": [{"id": 1, "start": "WHAT", "text": "x"}, {"id": 2, "start": "WHO", "text": "y"}]}, two)
check(ids == {1, 2}, f"a copy that fits the middle of two boxes: both ({ids})")

# two boxes with the same letters (a name, and the name as an address): on a page that slid, such a copy proves nothing
cards = [bake[0], {**bake[2], "id": 2}, {"id": 3, "kind": "text", "bubble": 3, "src": "TILDA BECK"},
         {"id": 4, "kind": "text", "bubble": 4, "src": "@tilda.beck"}]
name = {"text": "Tilda Beck", "start": "TILDA BECK"}
moved = [said(1, BAKE[0]), said(2, BAKE[1]), said(3, BAKE[4]), {**name, "id": 4}]
m, trs, marks = ask(lambda pieces, n: moved if len(pieces) == 4 else [
    {"id": p["id"], **(name if p["text"] == "TILDA BECK" else {"text": "@tilda.beck", "start": "@tilda.beck"} if "@" in p["text"]
                       else {k: v for k, v in said(0, BAKE[4]).items() if k != "id"} if p["text"] == BOXES[2]
                       else {"text": SAYS[p["text"]], "start": p["text"]} if p["text"] in SAYS
                       else {"text": WANT[0], "start": "NOBODY"})} for p in pieces], boxes=cards)
check(trs == [WANT[0], WANT[2], "Tilda Beck", "@tilda.beck"] and not any(marks),
      f"a name in the box of the address with the same letters: put right ({m.asked}, {trs}, {marks})")

# a line asked again for another fault comes back with a neighbour's words: the first answer stays
m, trs, marks = ask(lambda pieces, n: [{**said(p["id"], (BAKE[4], BAKE[5])[k]), **({"text": "MAY I HAVE ONE?"} if k else {})}
                                       for k, p in enumerate(pieces)] if n == 1 else [said(pieces[0]["id"], BAKE[7])],
                    boxes=[bake[2], bake[3], bake[5]][:2])
check(trs[1] != BAKE[7][1], f"a line asked again is not taken with another piece's words ({trs})")
m, trs, marks = ask(lambda pieces, n: [{**said(p["id"], (BAKE[4], BAKE[5], BAKE[7])[k]), **({"text": "MAY I HAVE ONE?"} if k == 1 else {})}
                                       for k, p in enumerate(pieces)] if n == 1 else [said(pieces[0]["id"], BAKE[7])],
                    boxes=[bake[2], bake[3], bake[5]])
check(trs[1] != BAKE[7][1] and trs[2] == WANT[5], f"... also when that piece was not in the second request ({trs})")

# whose words are the copied letters?
tx = {1: BOXES[0], 2: BOXES[1], 3: "WH4T IS THIS", 4: "WHAT IS THE TIME", 5: "……", 6: "雨だ……傘がないのに", 7: "うん", 8: "I CAN'T WAIT", 9: "SOME DAY"}
for start, i, want, what in (
        ("NOBODY SELLS", 1, 1, "its own first letters"), ("SO I BAKE", 2, 1, "the middle of the box before"),
        ("SO I BAKE", 1, 1, "the middle of its own box"), ("FLOUR, SALT", 1, 2, "the box after"),
        ("……", 5, 5, "a box of dots"), ("", 1, None, "no copy"), ("Hier keiner", 1, None, "nobody's letters"),
        ("SO I BAKE", 8, 1, "the middle of a box, though another one begins with the same two letters"),
        ("SOMEDAY WE", 8, 9, "the box it begins like, no other holds it"),
        ("...AND", 8, 2, "a short word of another box, by chance like two letters of its own"),
        ("傘がない", 7, 6, "the middle of a Japanese box"), ("うん", 7, 7, "a box of two letters"), ("a", 7, None, "one letter")):
    check(translate.whose(start, i, tx) == want, f"whose: {what} ({translate.whose(start, i, tx)})")
d = {"lines": [{"id": 3, "text": "Was ist das", "start": "WHAT IS THIS"}]}
translate.own_only(d, [{"id": 3, "src": tx[3]}], [{"id": k, "src": v} for k, v in tx.items()])
check(d["lines"][0]["text"] == "Was ist das", "a copy with a misread letter put right is the box's own, though another box begins like it")
u6 = {"id": 6, "src": tx[6], "kind": "text"}
ids, cuts = translate.doubtful({"lines": [{"id": 6, "start": "雨だ", "text": "x"}, {"id": 7, "start": "傘がない", "text": "y"}]},
                               [u6, {"id": 7, "src": tx[7]}])
check(ids == {6, 7} and [p["src"] for p in translate.cut_up(u6, cuts.get(6))] == ["雨だ……", "傘がないのに"],
      f"the place where the model cut a box in two ({ids}, {cuts})")
check([p["src"] for p in translate.cut_up({"id": 1, "src": BOXES[0]}, {translate.cut_place("SO I BAKE", BOXES[0])})]
      == [BAKE[0][0], BAKE[1][0]], "... with the dots that belong to the second half")
check(translate.doubtful({"lines": good}, units) == (set(), {}), "a clean reply: nothing in doubt")
# the letters beside a line are its own translation's, not a copy: by chance they open another box (So … / SORRY). The lines are right.
talk = [{"id": n, "kind": "text", "bubble": n, "src": s} for n, s in enumerate(("THAT'S HOW IT IS HERE.", "SORRY I'M LATE!", "WHERE IS THE KEY?"), 1)]
right = [("So ist das hier.", "So ist"), ("Tut mir leid, ich bin spät!", "Tut mir"), ("Wo ist der Schlüssel?", "Wo ist")]
m, trs, marks = ask(lambda pieces, n: [{"id": p["id"], "text": right[k][0], "start": right[k][1]} for p in pieces
                                       for k in range(3) if p["text"] == talk[k]["src"]], boxes=talk)
check(trs == [a for a, _b in right] and not any(marks) and len(m.asked) <= 2,
      f"letters of the translation in place of a copy: no line is thrown away or marked ({m.asked}, {trs}, {marks})")
m, trs, marks = ask([[said(1, BAKE[0]), said(2, BAKE[1]), said(3, BAKE[4]), {**said(4, BAKE[5]), "text": 214}]] * 2, boxes=[
    bake[0], {**bake[2], "id": 2}, {**bake[2], "id": 3}, {**bake[3], "id": 4}])
check(trs == [WANT[0], WANT[2], WANT[2], WANT[3]], f"a line that is a bare number in the answer stops nothing ({trs}, {marks})")

# ---- a shout read as a sound effect becomes a text piece before the erase (jobs._run calls translate.speech_units)
lay = {"units": [{"id": 1, "kind": "sfx", "src": "はやくあけろ！"}, {"id": 2, "kind": "sfx", "src": "ドンドン！"}]}
check(translate.speech_units(lay, "ja") == 1 and lay["units"][0]["kind"] == "text" and lay["units"][1]["kind"] == "sfx",
      "speech_units: speech found as a sound effect is a text piece; a sound word stays")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "transapp", "jobs.py"), encoding="utf-8").read()
run = src[src.index("    def _run(self, jid):"):]   # the run itself (other methods erase a page again after a change)
check(run.index("translate.speech_units") < run.index('self._gpu_stage(jid, "inpaint"'), "speech_units runs before the erase")

# ---- one caption read twice on a page: marked in the layout, a fault in the page's lettering report
from transapp import jobs as jobs_mod  # noqa: E402
rl = {"units": [{"id": 1, "src": "THE CITY SLEPT WHILE THE RIVER ROSE"}, {"id": 2, "src": "WHO GOES THERE?"},
                {"id": 3, "src": "LOGO THE CITY SLEPT WHILE THE RIVER ROSE ALL NIGHT"}]}
check(jobs_mod.mark_repeated(rl) == 2 and rl["units"][0]["repeated"] == [3] and rl["units"][2]["repeated"] == [1]
      and "repeated" not in rl["units"][1], "mark_repeated: two pieces holding the same words point at each other")
check(jobs_mod.mark_repeated(rl) == 0, "mark_repeated: nothing changes the second time")
lp, fp = os.path.join(root, "rl.json"), os.path.join(root, "rl_fit.json")
json.dump(rl, open(lp, "w"))
json.dump({"1": {"mode": "fit"}, "2": {"mode": "fit"}, "3": {"mode": "fit", "faults": ["ink_left"]}}, open(fp, "w"))
jobs_mod.add_repeated_faults(lp, fp)
jobs_mod.add_repeated_faults(lp, fp)
fit = json.load(open(fp))
check(fit["1"].get("faults") == ["repeated"] and "faults" not in fit["2"] and fit["3"]["faults"] == ["ink_left", "repeated"],
      f"add_repeated_faults: the fit report names the repeated pieces once ({fit})")
check(src.index("mark_repeated(lay)") < src.index('self._gpu_stage(jid, "inpaint"') and "add_repeated_faults(" in src,
      "jobs: repeated pieces marked before the erase and written into the reports after the lettering")

check.done()
