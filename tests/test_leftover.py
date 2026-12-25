# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check (MissedText slice 1): what a finished page still holds in the source language's own script, the
out/<page>_left.json it is stored in, and the pieces it must NOT report (a line kept on purpose, a line in another
script, a reader that cannot look at a whole page).

No model and no real page: a stand-in line finder returns the lines a page "has", the ways its answers can be wrong.
Run: python tests/test_leftover.py"""
import json
import os
import sys
import tempfile

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

from transapp import leftover  # noqa: E402

check = Checker()


class Lines:
    """A stand-in reader: the lines the page "holds", as PaddleReader.page_lines gives them (x0, y0, x1, y1, text,
    score). `page_lines` is what source_left needs; a reader without it cannot look at a page at all."""

    def __init__(self, rows):
        self.rows = rows

    def page_lines(self, bgr):
        return self.rows


WHITE = Image.new("RGB", (400, 300), "white")

# ---- what is left is what the source's own script says, read surely and with enough letters
rows = [(10, 10, 100, 40, "거기 누구니?", 0.98),     # Korean on a ko->en page: left
        (10, 100, 100, 130, "Who is there?", 0.99),  # already English: not left
        (200, 10, 300, 40, "쾅쾅", 0.97),            # a sound word: left (it is still Korean)
        (10, 200, 100, 230, "ㅋ", 0.99),             # one letter: below LEFT_LETTERS["ko"] = 2
        (150, 150, 250, 180, "어어", 0.40)]          # read too unsure to claim anything (LEFT_SCORE = 0.9)
got = leftover.check_page(WHITE, Lines(rows), "ko")
check([e["text"] for e in got] == ["거기 누구니?", "쾅쾅"],
      f"only the source-script lines read surely with 2+ letters are left ({[e['text'] for e in got]})")
check(all(set(e) == {"box", "text", "score", "kind"} for e in got) and all(isinstance(e["box"][0], int) for e in got),
      "each answer is a box of whole page pixels, its text, its score and its kind")
check([e["kind"] for e in got] == ["text", "sfx"], f"…a line of words is text, a repeated sound word is sfx ({got})")

# the same page, lettered into English: nothing in Hangul, so nothing is left
clean = leftover.check_page(WHITE, Lines([(10, 10, 100, 40, "Who is there?", 0.99)]), "ko")
check(clean == [], f"a page lettered into the target script is clean ({clean})")

# ---- a line kept on purpose is never a leftover
lay = {"units": [{"id": 1, "kind": "text", "bbox": [10, 10, 100, 40]},
                 {"id": 2, "kind": "sfx", "bbox": [200, 10, 300, 40]}]}
rows2 = [(10, 10, 100, 40, "거기 누구니?", 0.98), (200, 10, 300, 40, "쾅쾅", 0.97)]
# 🔊 on: a sound effect is lettered like any line, so the two lines are told apart by 'keep' alone
sfx_on = {"sfx": True}
check([e["text"] for e in leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {"1": {"keep": True}}}, sfx_on)]
      == ["쾅쾅"], "a line the person kept ('keep') is not reported")
check(leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {"1": {"keep": True}, "2": {"keep": True}}}, sfx_on)
      == [], "both kept: the page has nothing left")
# 🔊 off: a sound effect is kept as drawn by the option alone, with no 'keep' entry at all
check([e["text"] for e in leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {}}, {"sfx": False})]
      == ["거기 누구니?"], "a sound effect kept because 🔊 is off is not reported")
# … and with the option unset, the app's default is 🔊 off, so the sound word is kept and not reported
check([e["text"] for e in leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {}}, {})]
      == ["거기 누구니?"], "with no sfx option the default (off) keeps the sound word")

# a piece kept by the ART GUARD is reported, not excluded: nothing chose it, the erase refused to wipe the art under its
# letters (keep_why "art", jobs.keep_unerased_art). The 쾅쾅 case: 🔊 on, the sound word still drawn.
lay_sfx = {"units": [{"id": 3, "kind": "sfx", "bbox": [200, 10, 300, 40]}]}
rows_sfx = [(200, 10, 300, 40, "쾅쾅", 0.97)]
check(leftover.check_page(WHITE, Lines(rows_sfx), "ko", lay_sfx, {"units": {"3": {"keep": True, "keep_why": "art"}}}, {"sfx": True})
      == [{"box": [200, 10, 300, 40], "text": "쾅쾅", "score": 0.97, "kind": "sfx"}],
      "a sound word kept because the erase refused to wipe the art is reported (the 쾅쾅 case)")
check(leftover.check_page(WHITE, Lines(rows_sfx), "ko", lay_sfx, {"units": {"3": {"keep": True}}}, {"sfx": True}) == [],
      "but one the PERSON kept is not")
check(leftover.check_page(WHITE, Lines(rows_sfx), "ko", lay_sfx, {"units": {}}, {"sfx": False}) == [],
      "nor one kept because 🔊 is off (a deliberate choice)")
# and the box is not in the exclusions at all (so it is not merely re-included by a later rule)
check(leftover.keep_boxes(lay_sfx, {"units": {"3": {"keep": True, "keep_why": "art"}}}) == [],
      "the art guard's keep contributes no exclusion box")
check(leftover.keep_boxes(lay_sfx, {"units": {"3": {"keep": True}}}) == [[200.0, 10.0, 300.0, 40.0]],
      "the person's keep does")

# THE REGRESSION: the letterer hands its trans table keyed by INT (typeset's `tr = {int(k): …}`), while a project's JSON
# file is keyed by STR ("3"). A lookup by one form misses the other, and every kept line is reported as a defect.
check([e["text"] for e in leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {1: {"keep": True}}}, sfx_on)]
      == ["쾅쾅"], "a keep given with an int id (the letterer's own table) is honoured too")
check([e["text"] for e in leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {2: {"keep": True}}}, sfx_on)]
      == ["거기 누구니?"], "and it excludes the right line, not just any")

# a hand frame is excluded as well as the unit's own box (a kept line whose letters were moved)
lay_f = {"units": [{"id": 1, "kind": "text", "bbox": [0, 0, 10, 10]}]}
check(leftover.keep_boxes(lay_f, {"units": {"1": {"keep": True, "box": [10, 10, 100, 40]}}})
      == [[0.0, 0.0, 10.0, 10.0], [10.0, 10.0, 100.0, 40.0]], "a kept line covers its own box and its hand frame")
check(leftover.keep_boxes({"units": [{"id": 1, "bbox": [0, 0, 10, 10]}]}, {"units": {"1": {"tr": "Hello"}}}) == [],
      "an ordinary line covers nothing")

# ---- a reader that cannot look at a whole page says nothing rather than "clean"
class Crop:
    """A crop reader (manga-ocr): it reads a crop, not a page, and has no line finder."""
    def read(self, crops, **kw):
        return ""


check(leftover.check_page(WHITE, Crop(), "ja") == [], "a reader without a line finder answers nothing")

# a reader that raises did not look at the page: the error goes to the caller (typeset.check_left keeps the run going
# and stores no answer), never [] = "looked at, nothing left"
class Broken:
    def page_lines(self, bgr):
        raise RuntimeError("the reader fell over")


def raises(fn, kind):
    try:
        fn()
    except kind:
        return True
    except Exception:
        return False
    return False


check(raises(lambda: leftover.check_page(WHITE, Broken(), "ko"), RuntimeError),
      "a reader that raises: the error goes to the caller, not [] (= clean)")

# ---- a source whose reader reads a CROP at a time (manga-ocr for Japanese): the layout detector finds the boxes, the
# reader reads each crop, and only what still holds kana/kanji counts
class Crops:
    """manga-ocr as the app uses it: a list of crops in, a list of readings out, in order."""
    calls = 0

    def __init__(self, answers):
        self.answers = list(answers)

    def __call__(self, crops, **kw):
        Crops.calls += len(crops)
        return self.answers[:len(crops)]


def finder_of(*boxes):
    return lambda picture: [(list(b), 0.3) for b in boxes]


jp1, jp2 = (10, 10, 100, 40), (200, 100, 300, 140)
got = leftover.check_page(WHITE, Crops(["こんにちは", "ドドーン"]), "ja", finder=finder_of(jp1, jp2))
check([e["text"] for e in got] == ["ドドーン", "こんにちは"] and [e["box"] for e in got] == [list(jp1), list(jp2)],
      f"a Japanese page read by crops: both readings kept, top to bottom ({got})")

# a crop that was lettered into English, and one of a drawn logo, are not Japanese left
got = leftover.check_page(WHITE, Crops(["HELLO", "BANG!!"]), "ja", finder=finder_of(jp1, jp2))
check(got == [], f"Latin lettering on a ja page is not a Japanese leftover ({got})")

# (our own letters never reach the reader: it is shown the page before them, tests/test_left_same.py; so a rest of the
# original with Latin letters in it counts, few or many of them)
real = ["ＴＶを見る", "Tシャツのままで", "ＯＫだよ", "ＨＡＰＰＹ　ＢＩＲＴＨＤＡＹおめでとう", "ＳＴＡＦＦ　ＯＮＬＹ立入禁止", "THE LAST BOAT　最終便"]
got = [e["text"] for e in leftover.check_page(WHITE, Crops(real), "ja", None, None, {"src": "ja", "dst": "en"},
                                              finder=finder_of(*((10, 5 + 45 * i, 100, 35 + 45 * i) for i in range(len(real)))))]
check(got == real, f"a rest with Latin letters in it is reported, few or many ({got})")

# a single kana is below the source's minimum (LEFT_LETTERS['ja'] = 2)
got = leftover.check_page(WHITE, Crops(["あ", "ドーン"]), "ja", finder=finder_of(jp1, jp2))
check([e["text"] for e in got] == ["ドーン"], f"one kana alone is under the minimum, kana+katakana is not ({got})")

# kanji alone counts too (a caption of kanji only)
got = leftover.check_page(WHITE, Crops(["注意"],), "ja", finder=finder_of(jp1))
check([e["text"] for e in got] == ["注意"], f"a kanji-only reading counts ({got})")

# a box kept on purpose is not a leftover. The stand-in "reader" answers per crop, so it must be told which crop is
# which: here it answers the kept line's text for jp1 and the other for jp2 — only the second may be reported.
class CropsByBox:
    """manga-ocr, with its answer tied to the crop's place (what a real crop read does: the crop IS the box)."""
    def __init__(self, by_size):
        self.by_size = by_size
        self.read = []

    def __call__(self, crops, **kw):
        out = []
        for c in crops:      # a crop of jp1 is 90x30; of jp2 is 100x40
            out.append(self.by_size[(c.size[0], c.size[1])])
            self.read.append((c.size[0], c.size[1]))
        return out


rb = CropsByBox({(98, 38): "こんにちは", (108, 48): "ドドーン"})   # (the crops carry a 4 px margin)
got = leftover.check_page(WHITE, rb, "ja", {"units": [{"id": 1, "kind": "text", "bbox": jp1}]},
                          {"units": {"1": {"keep": True}}}, {"sfx": True}, finder=finder_of(jp1, jp2))
check([e["text"] for e in got] == ["ドドーン"], f"a kept line is not a leftover: only the other text is reported ({got})")
check(rb.read == [(108, 48)], f"and the kept line's crop is never even read ({rb.read})")

# overlapping finds of one text are read once (the finder asks low, so it finds the same text twice)
same = [(10, 10, 100, 40), (12, 12, 102, 42), (8, 8, 96, 38)]
got = leftover.check_page(WHITE, Crops(["こんにちは", "こんにちは", "こんにちは"]), "ja", finder=finder_of(*same))
check(len(got) == 1 and got[0]["text"] == "こんにちは", f"one text found three times is reported once ({got})")

# two texts that do not overlap are both kept
got = leftover.check_page(WHITE, Crops(["こんにちは", "さようなら"]), "ja", finder=finder_of((0, 0, 50, 20), (100, 200, 200, 240)))
check(len(got) == 2, f"two separate texts are both kept ({got})")

# a finder that is not there: nothing (the caller must treat that as never checked); one that raises (the card out of
# memory with several letterers on it): the error goes to the caller, not [] (= clean)
class CardFull(RuntimeError):
    """stands in for torch.OutOfMemoryError (a RuntimeError)"""


def full(p):
    raise CardFull("CUDA out of memory")


check(leftover.check_page(WHITE, Crops(["こんにちは"]), "ja") == [], "no detector: nothing answered")
check(raises(lambda: leftover.check_page(WHITE, Crops(["こんにちは"]), "ja", finder=full), CardFull),
      "a detector that raises: the error goes to the caller, not [] (= clean)")


class BrokenCrops(Crops):
    def __call__(self, crops):
        raise CardFull("CUDA out of memory")


check(raises(lambda: leftover.check_page(WHITE, BrokenCrops(["こんにちは"]), "ja", finder=finder_of((0, 0, 50, 20))),
             CardFull), "a crop reader that raises: the error goes to the caller, not [] (= clean)")

# a detector that finds nothing on a page that IS Japanese must not claim clean: the crop path answers []
check(leftover.check_page(WHITE, Crops([]), "ja", finder=finder_of()) == [], "no boxes found: nothing to report")

# a speck is not read (too small to be lettering)
got = leftover.check_page(WHITE, Crops(["あ"]), "ja", finder=finder_of((10, 10, 12, 11)))
check(got == [], "a 2x1 px find is not read as text")

# ---- each piece's kind (the card says it) and the sound-effect rule
# "bubble": a piece lying mostly inside a speech bubble of the page's layout is a line, whatever it reads like
lay_b = {"units": [], "bubbles": [{"bbox": [190, 0, 320, 50], "score": 0.9}]}
got = leftover.check_page(WHITE, Lines([(200, 10, 300, 40, "쾅쾅", 0.97), (10, 10, 100, 40, "거기 누구니?", 0.98)]), "ko", lay_b, {}, {})
check(sorted((e["text"], e["kind"]) for e in got) == [("거기 누구니?", "text"), ("쾅쾅", "bubble")],
      f"a piece inside a speech bubble is of kind bubble, even a sound word ({got})")
check(leftover._kind([0, 0, 10, 10], "x", "ko", {"bubbles": [{"bbox": ["a", 0, 1, 1]}, "junk", {"bbox": [0, 0]}]}) == "text",
      "a damaged bubble list is no bubble, and no raise")
check(leftover._kind([0, 0, 10, 10], "*knock*", "en") == "sfx", "a starred reading is a sound effect")
check(leftover._kind([0, 0, 10, 10], "こんにちは", "ja", None, "sfx") == "sfx", "the layout model's own sfx class is a sound effect")
check(leftover._kind([0, 0, 10, 10], "こんにちは", "ja", None, "text") == "text"
      and leftover._kind([0, 0, 10, 10], "쾅쾅", "ko", None, "text") == "text",
      "a class the model gave is trusted: its text class is text, even for a reading that looks like a sound")
check(leftover._kind([0, 0, 10, 10], "쾅쾅", "ko") == "sfx" and leftover._kind([0, 0, 10, 10], "누가 있나?", "ko") == "text",
      "a find with no class is judged by its reading (the whole-page reader's lines)")
# a crop reader: the finder's class comes through
def finder_cls(*finds):
    return lambda picture: [(list(b), 0.3, c) for b, c in finds]


got = leftover.check_page(WHITE, Crops(["ドドーン", "こんにちは"]), "ja",
                          finder=finder_cls(((10, 10, 100, 40), "sfx"), ((200, 100, 290, 130), "text")))
check([(e["text"], e["kind"]) for e in got] == [("ドドーン", "sfx"), ("こんにちは", "text")],
      f"read by crops: the layout model's class gives the kind ({got})")
# the sound-effect rule: "Speech bubbles and narration only" keeps its sound effects on purpose -> not reported…
narr = {"sfx": True, "art_text": "narration"}
got = leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {}}, narr)
check([e["text"] for e in got] == ["거기 누구니?"], f"narration only: a sound-effect piece is not counted ({got})")
got = leftover.check_page(WHITE, Crops(["ドドーン", "こんにちは"]), "ja", None, None, {"art_text": "narration"},
                          finder=finder_cls(((10, 10, 100, 40), "sfx"), ((200, 100, 290, 130), "text")))
check([e["text"] for e in got] == ["こんにちは"], f"…read by crops too ({got})")
# …a piece that cannot be told apart from text stays counted, and a sound word in a bubble is a line
got = leftover.check_page(WHITE, Lines([(10, 10, 100, 40, "거기 누구니?", 0.98), (200, 10, 300, 40, "쾅쾅", 0.97)]), "ko",
                          lay_b, {}, {"art_text": "narration"})
check(sorted(e["text"] for e in got) == ["거기 누구니?", "쾅쾅"], f"narration only: text and a sound word in a bubble stay counted ({got})")
# …and with "Also translate sound effects" on, a project that translates everything counts its sound effects
for o in ({"sfx": True, "art_text": "all"}, {"sfx": True}, {"sfx": True, "art_text": "junk"}):
    got = leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {}}, o)
    check([e["text"] for e in got] == ["거기 누구니?", "쾅쾅"], f"translate all, 🔊 on ({o}): the sound effect is counted ({got})")
# 🔊 off (the default) keeps the sound effects as drawn too: sound effects the person chose to keep are never counted,
# under "Translate everything" as well — also one the project's own pass never made a line of (the check's own find)
for o in ({"sfx": False}, {}, {"sfx": False, "art_text": "all"}):
    got = leftover.check_page(WHITE, Lines(rows2), "ko", lay, {"units": {}}, o)
    check([e["text"] for e in got] == ["거기 누구니?"], f"translate all, 🔊 off ({o}): the sound effect is not counted ({got})")
got = leftover.check_page(WHITE, Crops(["ドドーン", "こんにちは"]), "ja", None, None, {"sfx": False},
                          finder=finder_cls(((10, 10, 100, 40), "sfx"), ((200, 100, 290, 130), "text")))
check([e["text"] for e in got] == ["こんにちは"], f"…🔊 off, read by crops: the model's sound effect is not counted ({got})")
# …while text, and a sound word in a speech bubble (a line), stay counted
got = leftover.check_page(WHITE, Lines([(10, 10, 100, 40, "거기 누구니?", 0.98), (200, 10, 300, 40, "쾅쾅", 0.97)]), "ko",
                          lay_b, {}, {"sfx": False})
check(sorted(e["text"] for e in got) == ["거기 누구니?", "쾅쾅"], f"🔊 off: text and a sound word in a bubble stay counted ({got})")
check(leftover.sfx_kept({"art_text": "narration"}) and leftover.sfx_kept({"art_text": "narration", "sfx": True})
      and leftover.sfx_kept({}) and leftover.sfx_kept({"sfx": False}) and not leftover.sfx_kept({"sfx": True})
      and not leftover.sfx_kept({"sfx": True, "art_text": "all"}) and not leftover.sfx_kept(None),
      "sfx_kept: narration-only, or 🔊 off (the default); not with 🔊 on under translate all; nothing assumed without options")

# ---- the file on disk
tmp = tempfile.mkdtemp(prefix="leftover-")
check(leftover.read(tmp, "001") == {"rev": 0, "left": []}, "a page never checked reads rev 0 and nothing left")
check(leftover.count(tmp, "001") == 0, "and counts 0")
check(leftover.next_rev(tmp, "001") == 1, "its first lettering is rev 1")

w = leftover.write(tmp, "001", [{"box": [10, 20, 110, 60], "text": "가자!!", "score": 0.9871}], 3)
said = lambda w: {k: v for k, v in w.items() if k != "v"}   # noqa: E731 (what a reader gets: without the rule's number)
check(w == {"rev": 3, "v": leftover.RULE, "left": [{"box": [10, 20, 110, 60], "text": "가자!!", "score": 0.987}]},
      f"the answer is written as the contract shapes it ({w})")
raw = json.load(open(leftover.path(tmp, "001"), encoding="utf-8"))
check(raw == w, "and the file on disk is exactly that (whole, not half written)")
check(not os.path.exists(leftover.path(tmp, "001") + ".tmp"), "the temporary file is gone after the replace")
check(leftover.read(tmp, "001") == said(w) and leftover.count(tmp, "001") == 1, "it reads back")
# a hand-edited box with a fraction still reads as whole page pixels (what the contract says and a client draws)
with open(leftover.path(tmp, "006"), "w", encoding="utf-8") as f:
    json.dump({"rev": 1, "left": [{"box": [10.4, 20.6, 110.5, 60.5], "text": "가자!!", "score": 1}]}, f)
r6 = leftover.read(tmp, "006")
check(r6["left"][0]["box"] == [10, 21, 110, 60] and all(isinstance(v, int) for v in r6["left"][0]["box"]),
      f"a fractional box reads as whole pixels ({r6['left'][0]['box']})")
check(all(isinstance(v, int) for v in leftover.write(tmp, "007", [{"box": (1.2, 2.7, 3.4, 4.9), "text": "x", "score": 1}], 1)["left"][0]["box"]),
      "and a box given as floats is written as whole pixels")
check(leftover.next_rev(tmp, "001") == 4, "the next lettering is one more")
check(json.load(open(leftover.path(tmp, "001"), encoding="utf-8"))["left"][0]["text"] == "가자!!",
      "the Korean text survives the round trip unescaped")

# the kind is kept on the way out and back; an unknown kind is dropped (the piece stays), and an old answer has none
wk = leftover.write(tmp, "020", [{"box": [0, 0, 5, 5], "text": "쾅쾅", "score": 1, "kind": "sfx"},
                                 {"box": [0, 9, 5, 15], "text": "가자", "score": 1, "kind": "weird"}], 1)
check(wk["left"][0]["kind"] == "sfx" and "kind" not in wk["left"][1], f"write keeps a known kind, drops an unknown one ({wk})")
check(leftover.read(tmp, "020") == said(wk), "and it reads back as written")
with open(leftover.path(tmp, "021"), "w", encoding="utf-8") as f:
    json.dump({"rev": 1, "left": [{"box": [0, 0, 5, 5], "text": "x", "score": 1, "kind": 5}]}, f)
check(leftover.read(tmp, "021")["left"] == [{"box": [0, 0, 5, 5], "text": "x", "score": 1.0}],
      "a hand-edited kind that is no kind is dropped, the piece kept")

# an empty answer is written as empty, not left out: "clean" and "never checked" must not look alike
leftover.write(tmp, "002", [], 1)
check(os.path.isfile(leftover.path(tmp, "002")), "a clean page still gets its file")
check(leftover.read(tmp, "002") == {"rev": 1, "left": []}, "clean: rev set, nothing left")

# ---- a damaged file (a hand edit, a half-written copy) reads as nothing recorded, never reaches a .get() of junk
for junk in ("not json at all", "[1, 2, 3]", "null", '{"rev": "x", "left": 5}'):
    with open(leftover.path(tmp, "003"), "w", encoding="utf-8") as f:
        f.write(junk)
    r = leftover.read(tmp, "003")
    check(r == {"rev": 0, "left": []}, f"a damaged file reads as never checked ({junk[:20]!r} -> {r})")

# a file whose entries are the wrong shape: the bad entries are dropped, the good one kept
with open(leftover.path(tmp, "004"), "w", encoding="utf-8") as f:
    json.dump({"rev": 2, "left": [{"box": [1, 2, 3], "text": "x", "score": 1},          # three numbers
                                  {"box": [1, 2, "a", 4], "text": "y", "score": 1},      # not a number
                                  {"box": [1, 2, 3, 4], "text": 7, "score": 1},          # not a string
                                  {"box": [0, 0, 5, 5], "text": "가자!!", "score": "0.5"},
                                  "not an object"]}, f)
r = leftover.read(tmp, "004")
check([e["text"] for e in r["left"]] == ["가자!!"] and r["rev"] == 2,
      f"a hand-damaged file keeps the entries that are whole and drops the rest ({r})")
check(r["left"][0]["score"] == 0.5, "a score given as a string becomes a number")

# scores are clamped into 0…1 and NaN is not a score
check(leftover._score(5) == 1.0 and leftover._score(-2) == 0.0 and leftover._score(float("nan")) == 0.0,
      "scores are clamped to 0…1, and NaN is 0 not a claim")

# ---- a number a JSON file can hold but an int cannot take (rev: ±infinity, and a float too large to convert)
# `_left.json` is on disk and anything may write it (a hand edit, a script, a crash mid-write). A rev of 1e400 reaches
# read() as float inf, and int(inf) raises OverflowError — which came out of the route as a 500. Every one of these must
# read as the "bad / never checked" value instead, and must NOT raise.
for bad in (float("inf"), float("-inf"), 1e400, -1e400):
    try:
        got = leftover._rev(bad)
    except OverflowError as e:
        got = f"RAISED {e}"
    check(got == 0, f"_rev({bad}) is the bad value 0, not an OverflowError ({got})")

# a JSON file cannot hold inf, but it holds 1e400 (read back as inf) and a 400-digit INTEGER (an int, not a float)
_OVER = os.path.join(tmp, "out", "006_left.json")
os.makedirs(os.path.dirname(_OVER), exist_ok=True)
open(_OVER, "w", encoding="utf-8").write('{"rev": 1e400, "left": [{"box": [0, 0, 5, 5], "text": "x", "score": 1}]}')
try:
    r = leftover.read(tmp, "006")
    check(r == {"rev": 0, "left": [{"box": [0, 0, 5, 5], "text": "x", "score": 1.0}]},
          f"a file with an infinite rev reads as rev 0 with its whole entries (the rev is a stamp, not a checksum) ({r})")
except OverflowError as e:
    check(False, f"a file with an infinite rev must not raise ({e})")
open(_OVER, "w", encoding="utf-8").write('{"rev": -1e400, "left": []}')
try:
    check(leftover.read(tmp, "006") == {"rev": 0, "left": []}, "a file with -infinity as its rev reads as never checked")
except OverflowError as e:
    check(False, f"a file with a -infinity rev must not raise ({e})")

# the OTHER numbers in the file go through the same door: a box coordinate or a score that is a 400-digit integer used to
# raise OverflowError out of float(), and a box float too large for int() raised again on the way out
big = "1" + "0" * 400          # a JSON integer: json reads it as an int, and float(huge int) raises OverflowError
open(_OVER, "w", encoding="utf-8").write(
    '{"rev": 1, "left": [{"box": [' + big + ', 0, 5, 5], "text": "a", "score": 1},'
    ' {"box": [1, 2, 3, 4], "text": "b", "score": ' + big + '},'
    ' {"box": [1, 2, 3, 4], "text": "c", "score": 1}]}')
try:
    r = leftover.read(tmp, "006")
    check([e["text"] for e in r["left"]] == ["b", "c"] and r["left"][0]["score"] == 0.0 and r["left"][1]["score"] == 1.0,
          f"a box too large is dropped, an unreadable score becomes 0 (no claim), and nothing raises ({r})")
except OverflowError as e:
    check(False, f"a box or score too large to convert must not raise out of read() ({e})")

# the same number can reach keep_boxes: it reads the layout's own bbox, and a project file is just as editable as the
# answer file. A kept line with an unreadable box must simply not be excluded by a box - never raise, because this runs on
# the lettering path (typeset.check_left), where a raise would cost the page its answer
_biglay = {"units": [{"id": 1, "kind": "text", "bbox": [10 ** 400, 0, 10, 10], "bubble": None, "src": "x"}]}
_bigtr = {"units": {"1": {"keep": True, "src": "x", "tr": "y"}}}
try:
    _boxes = leftover.keep_boxes(_biglay, _bigtr, {})
    check(_boxes == [], f"a kept line whose box holds a number too large for a float is no box, not a raise ({_boxes})")
except OverflowError as e:
    check(False, f"keep_boxes must not raise on a box too large to convert ({e})")

# ---- an answer cleared (its picture went, or its check could not run on the new one): never checked, and its rev
# still counts (a removed file started again at rev 1, the rev the own-PC client had kept for the
# answer before, so it drew that answer's flags on the new picture)
leftover.write(tmp, "005", [{"box": [0, 0, 5, 5], "text": "가자!!", "score": 1}], 1)
leftover.clear(tmp, "005")
check(leftover.read(tmp, "005") == {"rev": 0, "left": []},
      "clearing a page leaves 'never checked', not the answer for a picture that is gone")
check(leftover.summary(tmp, "005") == (0, 0) and leftover.count(tmp, "005") == 0,
      "…the detail's left / left_rev: 0 / 0 (never checked, not clean)")
_marker = leftover._read_json(leftover.path(tmp, "005"))
check(_marker == {"rev": 1, "left": [], "unchecked": True}, f"…on disk: the rev kept, no piece, marked unchecked ({_marker})")
check(leftover.next_rev(tmp, "005") == 2, "…and the page's next answer counts past it: rev 2, never 1 again")
leftover.clear(tmp, "005")
check(leftover._read_json(leftover.path(tmp, "005")) == _marker,
      "clearing again: the same (the rev is not counted twice, not lost)")
leftover.write(tmp, "005", [], leftover.next_rev(tmp, "005"))
check(leftover.read(tmp, "005") == {"rev": 2, "left": []}, "the next answer: written at rev 2 and read as written")
leftover.clear(tmp, "never-existed")   # must not raise
check(not os.path.exists(leftover.path(tmp, "never-existed")), "clearing a page that was never checked writes nothing")
with open(leftover.path(tmp, "006"), "w", encoding="utf-8") as f:
    f.write("{damaged")
leftover.clear(tmp, "006")
check(leftover.read(tmp, "006") == {"rev": 0, "left": []} and leftover.next_rev(tmp, "006") == 1,
      "a damaged file cleared: never checked, the next answer at rev 1 (it held no rev a client could have seen)")
with open(leftover.path(tmp, "006"), "w", encoding="utf-8") as f:
    f.write('{"rev": 7, "left": [{"box": [0, 0, 5, 5], "text": "x", "score": 1}], "unchecked": "yes"}')
check(leftover.read(tmp, "006") == {"rev": 0, "left": []} and leftover.next_rev(tmp, "006") == 8,
      "a hand-edited mark (any true value): never checked, its rev still counted")

# a page named by a caller's string is never a path out of the project
check(leftover.path(tmp, "../x").endswith(os.path.join("out", "../x_left.json")),
      "the path helper only joins (the routes look the page up among the project's pages before calling it)")

# ---- the lettering path (typeset.check_left) when the check cannot look at the page: no answer is written and the
# page's answer from before (about its picture before this lettering) is removed, so it reads as never checked, not
# clean. Seen with three letterers on a 12 GB card, the finder out of card memory on 11 of 21 pages, each stored clean.
import contextlib  # noqa: E402
import io  # noqa: E402

from transapp.worker import typeset  # noqa: E402


class FullReader:
    def page_lines(self, bgr):
        raise CardFull("CUDA out of memory")


class NoneLeft:
    def page_lines(self, bgr):
        return []


def letter_check(page, src, reader, finder=None):
    """typeset.check_left with the reader (and for a crop reader the finder) stood in -> (answer, events)."""
    real = typeset._left_reader, typeset._layout_finder
    typeset._left_reader = lambda name, models, beside=None: reader
    typeset._layout_finder = lambda models: finder
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            got = typeset.check_left(tmp, page, {"src": src}, {}, {"src": src, "sfx": True}, WHITE, WHITE)   # (🔊 on: every find counts)
    finally:
        typeset._left_reader, typeset._layout_finder = real
    return got, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip().startswith("{")]


def failed_with(evs, page, kind):
    return any(e.get("left") == "failed" and e.get("page") == page and str(e.get("why", "")).startswith(kind) for e in evs)


old = [{"box": [0, 0, 5, 5], "text": "こんにちは", "score": 1}]
leftover.write(tmp, "007", old, 3)
got, evs = letter_check("007", "ja", Crops(["こんにちは"]), finder=full)
check(got is None and leftover.read(tmp, "007") == {"rev": 0, "left": []} and leftover.next_rev(tmp, "007") == 4,
      "check_left, the finder out of card memory: no answer written, the old one cleared (never checked, its rev kept)")
check(failed_with(evs, "007", "CardFull"), f"…and the fault's kind is said ({evs})")

leftover.write(tmp, "008", old, 2)
got, evs = letter_check("008", "ko", FullReader())
check(got is None and leftover.read(tmp, "008") == {"rev": 0, "left": []} and failed_with(evs, "008", "CardFull"),
      "check_left, a whole-page reader that raises: the same (no answer, the old one cleared, the kind said)")
got, evs = letter_check("008", "ko", NoneLeft())
check(got == {"rev": 3, "v": leftover.RULE, "left": []} and leftover.read(tmp, "008") == {"rev": 3, "left": []},
      f"…the next good check: rev 3, past the cleared rev 2 (not rev 1 again) ({got})")

# a crop reader with no layout detector here: "unsupported", and the old answer cleared too (it was about the picture
# before this lettering; the branch used to return before the clearing)
leftover.write(tmp, "011", old, 3)
got, evs = letter_check("011", "ja", Crops(["こんにちは"]), finder=None)
check(got is None and leftover.read(tmp, "011") == {"rev": 0, "left": []} and leftover.next_rev(tmp, "011") == 4
      and any(e.get("left") == "unsupported" and e.get("page") == "011" for e in evs),
      f"check_left, no layout detector here: unsupported, the old answer cleared, its rev kept ({evs})")

# a pair whose translation is written in the letters the check counts as the source's (en -> es): every lettered line
# would read as left, so the page is not checked — never checked (no spots), the old answer cleared, said why
from transapp import langs as _langs  # noqa: E402

_blind = [(s, d) for s, d in _langs.pairs() if leftover.blind(s, d)]
check(len(_blind) == 80 and ("en", "es") in _blind and ("ru", "uk") in _blind and ("ja", "zh-hans") in _blind
      and ("zh-hant", "ja") in _blind and ("ko", "en") not in _blind and ("ja", "en") not in _blind and ("en", "ko") not in _blind
      and ("en", "ru") not in _blind and not leftover.blind("en", "") and not leftover.blind("xx", "es"),
      f"blind: the 80 pairs written in the source's own counted letters, no other ({len(_blind)})")
leftover.write(tmp, "014", old, 2)
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    _got = typeset.check_left(tmp, "014", {"src": "en"}, {}, {"src": "en", "dst": "es"}, WHITE, WHITE)
_evs = [json.loads(l) for l in _buf.getvalue().splitlines() if l.strip().startswith("{")]
check(_got is None and leftover.read(tmp, "014") == {"rev": 0, "left": []} and leftover.next_rev(tmp, "014") == 3
      and any(e.get("left") == "unsupported" and e.get("why") == "same_script" for e in _evs),
      f"check_left on en -> es: not checked (never checked, old answer cleared, said: same_script) ({_evs})")

# …and an answer stored before the guard (or written by hand) for such a pair reads as never checked at once: read,
# summary (the page's `left` count) and the hosted list (_left_list reads through read) give nothing; another pair reads it
_proj = tempfile.mkdtemp(prefix="leftover-pair-")


def _job_pair(src, dst):
    with open(os.path.join(_proj, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"options": {"src": src, "dst": dst}, "note": "x" * len(dst)}, f)


leftover.write(_proj, "001", old, 3)
check(leftover.read(_proj, "001")["rev"] == 3 and len(leftover.read(_proj, "001")["left"]) == len(old),
      "no job.json: the stored answer reads as written")
_job_pair("en", "es")
check(leftover.read(_proj, "001") == {"rev": 0, "left": []} and leftover.summary(_proj, "001") == (0, 0),
      f"en -> es: a stored answer reads as never checked, its count 0 ({leftover.read(_proj, '001')})")
check(leftover.next_rev(_proj, "001") == 4, "…its rev still counts (the next answer is rev 4)")
_job_pair("ja", "zh-hans")
check(leftover.read(_proj, "001") == {"rev": 0, "left": []}, "ja -> zh-hans: the same")
_job_pair("en", "ko")
check(leftover.read(_proj, "001")["rev"] == 3 and len(leftover.read(_proj, "001")["left"]) == len(old),
      "en -> ko (the check can tell them apart): the answer reads as written again (job.json read anew when it changes)")
with open(os.path.join(_proj, "job.json"), "w", encoding="utf-8") as f:
    f.write("{not json")
check(leftover.read(_proj, "001")["rev"] == 3, "a damaged job.json: no pair known, the answer reads as written")

got, evs = letter_check("009", "ko", NoneLeft())
check(got == {"rev": 1, "v": leftover.RULE, "left": []} and leftover.read(tmp, "009") == {"rev": 1, "left": []},
      f"check_left, a page looked at with nothing left: stored as checked and clean, as before ({got})")
leftover.write(tmp, "010", old, 4)
got, evs = letter_check("010", "ja", Crops(["こんにちは"]), finder=finder_of((0, 0, 50, 20)))
check(got is not None and got["rev"] == 5 and len(got["left"]) == 1 and os.path.exists(leftover.path(tmp, "010")),
      f"check_left, a page looked at: its answer written with the next revision, as before ({got})")

# ---- with the REAL typeset._layout_finder (the checks above stand it in): the layout model there
# but its LOAD raising (a second letterer loading it with the card full) is a fault the check says (`failed`, its kind)
# and the page's old answer is cleared. It read as "not installed" and kept the old answer.
import importlib  # noqa: E402
import importlib.util  # noqa: E402

from transapp import config as app_config_mod  # noqa: E402
from transapp.worker import detect  # noqa: E402

mdir = os.path.join(tmp, "models")
os.makedirs(detect.layout_dir(mdir), exist_ok=True)
if importlib.util.find_spec("rfdetr") is None:   # (its package stood in where it is not installed: the load is stood in)
    os.makedirs(os.path.join(tmp, "stubpkg", "rfdetr"), exist_ok=True)
    open(os.path.join(tmp, "stubpkg", "rfdetr", "__init__.py"), "w").close()
    sys.path.insert(0, os.path.join(tmp, "stubpkg"))
    importlib.invalidate_caches()
loads = []


def load_oom(mdir=None):
    loads.append(mdir)
    raise CardFull("CUDA out of memory (the layout model's load)")


def load_ok(mdir=None):
    loads.append(mdir)
    return "a layout model"


def found(layout, picture, floor=0.0):
    return [{"bbox": [0, 0, 50, 20], "score": 0.3, "cls": "text"}, {"bbox": [60, 0, 90, 20], "score": 0.9, "cls": "panel"}]


def real_finder_check(page, load):
    """typeset.check_left with only the reader, the config's models folder and the model's load stood in."""
    real = typeset._left_reader, app_config_mod.load, detect.load_layout, detect.layout_items
    typeset._left_reader = lambda name, models, beside=None: Crops(["こんにちは"])
    app_config_mod.load = lambda *a, **k: {"paths": {"models": mdir}}
    detect.load_layout, detect.layout_items = load, found
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            got = typeset.check_left(tmp, page, {"src": "ja"}, {}, {"src": "ja"}, WHITE, WHITE)
    finally:
        typeset._left_reader, app_config_mod.load, detect.load_layout, detect.layout_items = real
    return got, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip().startswith("{")]


typeset._FINDER.clear()
leftover.write(tmp, "012", old, 3)
got, evs = real_finder_check("012", load_oom)
check(got is None and not loads and leftover.read(tmp, "012") == {"rev": 0, "left": []}
      and any(e.get("left") == "unsupported" and e.get("page") == "012" for e in evs),
      f"real finder, the model's file not there: not installed (no load tried), unsupported, the old answer cleared ({evs})")

open(os.path.join(detect.layout_dir(mdir), "model.safetensors"), "wb").close()
leftover.write(tmp, "013", old, 3)
got, evs = real_finder_check("013", load_oom)
check(got is None and loads == [mdir] and leftover.read(tmp, "013") == {"rev": 0, "left": []},
      f"real finder, the model there and its load out of card memory: no answer, the old one cleared ({loads})")
check(failed_with(evs, "013", "CardFull") and not any(e.get("left") == "unsupported" for e in evs if e.get("page") == "013"),
      f"…said as failed with the fault's kind, not as 'not installed' ({evs})")
check("layout" not in typeset._FINDER, "…and nothing kept: the next page loads it again")
got, evs = real_finder_check("013", load_ok)
check(got is not None and got["rev"] == 4 and [e["text"] for e in got["left"]] == ["こんにちは"] and len(loads) == 2,
      f"…the next page whose load works: checked through the real finder, at rev 4 past the cleared 3 ({got})")
got, evs = real_finder_check("013", load_oom)
check(got is not None and got["rev"] == 5 and len(loads) == 2, "…and the loaded model kept for the pages after it")
typeset._FINDER.clear()

check.done()
