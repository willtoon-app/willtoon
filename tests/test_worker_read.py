# SPDX-License-Identifier: AGPL-3.0-only
"""The reading side: tilted and coloured lettering found by the whole-page search, lines of another text left out of a
block's reading, repeated source words, a piece cut at a drawn rule, mixed title levels, caption boxes, logos, the order
inside a panel and the source-script check of a finished page. Made-up boxes and drawn shapes only. Run:
python tests/test_worker_read.py"""
import os
import random
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

from transapp.worker import detect as dt  # noqa: E402

check = Checker()


def poly(x0, y0, x1, y1, ang=0.0):
    """A line's turned box: the box (x0, y0, x1, y1) turned by `ang` degrees about its centre (tl, tr, br, bl)."""
    cx, cy, a = (x0 + x1) / 2, (y0 + y1) / 2, np.radians(ang)
    pts = np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) - [cx, cy]
    rot = np.float32([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    return pts @ rot + np.float32([cx, cy])


class Polys:   # the paddle reader's page_lines(angles=True, polys=True)
    def __init__(self, lines):
        self.lines = lines

    def page_lines(self, bgr, angles=False, polys=False):
        out = []
        for text, score, box, ang in self.lines:
            p = poly(*box, ang)
            out.append((float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max()), text, score, ang, p))
        return out if polys else [r[:7] for r in out] if angles else [r[:6] for r in out]


# ---- the whole-page search: a tilted note of three lines is one block; its mask is the turned lines, not their box
page = Image.new("RGB", (800, 1200), "white")
note = [("화분에물주기로", 0.97, (300, 300, 520, 336), -16.0), ("우유사오기잊지마", 0.95, (310, 350, 540, 386), -17.0),
        ("내일까지", 0.99, (320, 400, 440, 436), -15.0)]
got = dt.missed_texts(page, [], [], Polys(note), "ko")
check(len(got) == 1 and got[0].get("angle") == -16.0 and got[0]["cls"] == "text",
      f"a tilted handwritten note: one block with its angle ({[(t['bbox'], t.get('angle')) for t in got]})")
if got:
    b = [int(v) for v in got[0]["bbox"]]
    share = got[0]["mask"][b[1]:b[3], b[0]:b[2]].mean()
    check(got[0]["mask"] is not None and share < 0.75,
          f"its erase mask is the lines' own turned boxes, not the whole upright box ({share:.2f} of the box)")
# lines of clearly different letter size, or of another colour, are separate texts (a bill's label and its legend)
sizes = [("도서목록표", 0.99, (400, 600, 500, 622), 0.0), ("작은글", 0.98, (405, 626, 440, 638), 0.0)]
check(len(dt.missed_texts(page, [], [], Polys(sizes), "ko")) == 2, "a label and its tiny legend under it: two blocks")
col = Image.new("RGB", (800, 1200), (40, 70, 50))   # a dark board: a yellow line above a white line
d = ImageDraw.Draw(col)
for x in range(205, 495, 24):   # letter-like strokes on the board
    d.rectangle([x, 206, x + 10, 234], fill=(250, 200, 40))
    d.rectangle([x, 256, x + 10, 284], fill=(250, 250, 250))
two = [("여름방학일기", 0.98, (200, 200, 500, 240), 0.0), ("동네도서관", 0.98, (200, 250, 500, 290), 0.0)]
check(len(dt.missed_texts(col, [], [], Polys(two), "ko")) == 2, "a yellow title line and a white issuer line: two blocks")
check(dt.sound_word("푸하하하", "ko") and dt.sound_word("똑똑", "ko") and not dt.sound_word("거기 누구니?", "ko")
      and not dt.sound_word("뭐야", "ko") and dt.sound_word("KLONK!", "en") and not dt.sound_word("YOU SAW--?", "en"),
      "sound words: repeated syllables / one short word with '!' (dialogue is text)")
en = Polys([("POW!", 0.95, (100, 100, 180, 140), 0.0), ("ic", 0.95, (300, 100, 330, 120), 0.0)])
got = dt.missed_texts(page, [], [], en, "en")
check([t["cls"] for t in got] == ["sfx"], f"en: a three-letter shout with '!' counts, a stray 'ic' does not ({got})")

# ---- a text region read only in part is kept whole: a tilted note whose first line is read and whose other two lines the
# recogniser could not read (weak, garbled) -> the read stub is "partial" (kept as drawn, never translated in fragments).
# The lines of a paragraph turned by -16 degrees: left-aligned, 50 px apart along the paragraph's own vertical
L1, L2, L3 = (298, 301, 378, 337), (309, 324, 569, 360), (325, 390, 455, 426)
stub = [("고마워", 0.99, L1, -16.0), ("가uo", 0.30, L2, -16.0), ("나k", 0.25, L3, -16.0)]
got = dt.missed_texts(page, [], [], Polys(stub), "ko")
check(len(got) == 1 and got[0].get("partial") and got[0]["cls"] == "text",
      f"a tilted note read only in part: its read stub is marked partial ({[(t['bbox'], t.get('partial')) for t in got]})")
bl = [{"id": 1, "kind": "text", "bbox": got[0]["bbox"] if got else [300, 290, 380, 346], "score": 0.5, "bubble": None,
       "vertical": False, "src": "고마워", "found": True, "partial": True}]
u = dt.build_units(bl, [], [], 800, 1200, "ko")
check(u[0]["low"] and u[0].get("keep_why") == "partial", f"build_units: a partial piece starts as kept, keep_why partial ({u[0]})")
whole = [("고마워", 0.99, L1, -16.0), ("내일도와줄게", 0.97, L2, -16.0), ("잊지마", 0.98, L3, -17.0)]
got = dt.missed_texts(page, [], [], Polys(whole), "ko")
check(len(got) == 1 and not got[0].get("partial"), "the same note read whole: one block, not partial")
level = [("고마워요", 0.99, (300, 300, 400, 336), 0.0), ("가uo", 0.30, (300, 350, 560, 386), 0.0)]
got = dt.missed_texts(page, [], [], Polys(level), "ko")
check(len(got) == 1 and not got[0].get("partial"),
      "level lettering next to an unread line (often a drawing) stays a piece to translate")
eye = [("고마워", 0.99, (300, 300, 380, 336), -16.0), ("o", 0.40, (330, 345, 362, 377), 0.0)]
got = dt.missed_texts(page, [], [], Polys(eye), "ko")
check(len(got) == 1 and not got[0].get("partial"), "one letter-sized unread blob next to a tilted line (an eye) is no lettering")
apart = [("다음에", 0.99, (300, 300, 380, 336), -14.0), ("또봐", 0.98, (392, 278, 460, 314), -14.0)]
got = dt.missed_texts(page, [], [], Polys(apart), "ko")
check(len(got) == 1, f"two words of one tilted line found apart: one block ({[t['bbox'] for t in got]})")


def grid_regions(cols, rows):
    """Found texts in a grid: 60 x 20 px boxes, 20 px apart sideways (one region per row), 40 px apart downwards; plus
    an unread long line just above the first row."""
    found, groups = [], []
    for r in range(rows):
        for c in range(cols):
            x, y = 80 * c, 50 + 60 * r
            found.append({"bubble": None, "angle": -16.0, "cls": "text"})
            groups.append([{"box": [x, y, x + 60, y + 20], "poly": None, "lh": 20.0, "ang": -16.0, "ink": None}])
    unread = [{"box": [0, 20, 80 * cols, 40], "poly": None, "lh": 20.0, "ang": 0.0, "ink": None}]
    return found, groups, unread


def counted(name, fn, *a):
    """fn(*a) with the calls of detect.<name> counted: the work it did, the same on an idle and on a busy machine (a wall
    time is not). -> (fn's result, the count)."""
    real, n = getattr(dt, name), [0]

    def counting(*x, **kw):
        n[0] += 1
        return real(*x, **kw)
    setattr(dt, name, counting)
    try:
        return fn(*a), n[0]
    finally:
        setattr(dt, name, real)


# the work of the region rule: one _box_gap per pair of regions it compares (each pair once, no rescan after a merge),
# plus the unread line against each region; over the cap none at all
found, groups, unread = grid_regions(17, 17)   # 289 texts, under the cap
_, gaps = counted("_box_gap", dt._mark_partial, np.zeros((1300, 1400, 3), np.uint8), found, groups, unread, [])
pairs = 289 * 288 // 2
check(gaps <= pairs + 2 * 289 and all(t.get("partial") for t in found[:17]) and not any(t.get("partial") for t in found[17:]),
      f"text regions: 289 texts sorted into rows with {gaps} box distances (each pair at most once: {pairs}); "
      "only the row beside the unread line is read in part")
found, groups, unread = grid_regions(20, 20)   # 400 texts: over the cap
_, gaps = counted("_box_gap", dt._mark_partial, np.zeros((1300, 1700, 3), np.uint8), found, groups, unread, [])
check(gaps == 0 and not any(t.get("partial") for t in found),
      f"text regions: a page of 400 found texts is no note: nothing marked, at once ({gaps} box distances)")
# a dense page: 1,800 short level lines in a grid (under the line cap) are sorted with work in step with the lines (far
# pairs are never compared: one_text turns both lines of every pair it compares, so the _turned calls count the pairs) and,
# being more separate texts than a comic page has, add nothing; 280 such lines stay 280 blocks; with a second line right
# under each, every pair is one block; over the line cap: no search
dense = [("가나다라", 0.97, (20 + 70 * c, 20 + 60 * r, 70 + 70 * c, 40 + 60 * r), 0.0) for r in range(30) for c in range(60)]
big = Image.new("RGB", (4300, 1900), "white")
got, turns = counted("_turned", dt.missed_texts, big, [], [], Polys(dense), "ko")
check(got == [] and turns <= 20 * 1800,
      f"dense page: 1,800 lines apart are sorted with {turns} line turns (all pairs: {1800 * 1799}) and add nothing (no comic page)")
few = [r for r in dense if r[2][0] < 20 + 70 * 20 and r[2][1] < 20 + 60 * 14]
got, turns = counted("_turned", dt.missed_texts, big, [], [], Polys(few), "ko")
check(len(got) == 280 and turns <= 20 * 280,
      f"dense page: 280 lines apart stay 280 blocks ({len(got)}) with {turns} line turns (all pairs: {280 * 279})")
pairs = [("가나다라", 0.97, (20 + 70 * c, 20 + 60 * r, 70 + 70 * c, 40 + 60 * r), 0.0) for r in range(4) for c in range(10)] \
    + [("마바사아", 0.97, (20 + 70 * c, 42 + 60 * r, 70 + 70 * c, 62 + 60 * r), 0.0) for r in range(4) for c in range(10)]
got = dt.missed_texts(big, [], [], Polys(pairs), "ko")
check(len(got) == 40, f"dense page: a line right under another is the same text, its neighbours are not ({len(got)} blocks of 80 lines)")
over = dense + [("가나다라", 0.97, (20 + 70 * c, 1830, 70 + 70 * c, 1850), 0.0) for c in range(dt.MISS_LINES - 1800 + 1)]
got, turns = counted("_turned", dt.missed_texts, big, [], [], Polys(over), "ko")
check(got == [] and turns == 0, f"dense page: more lines than the cap: the whole-page search is skipped at once ({turns} line turns)")
check(dt.sound_word("ぎいっ", "ja") and dt.sound_word("ドンドン！", "ja") and not dt.sound_word("先生だ", "ja")
      and not dt.sound_word("ッ", "ja"), "ja sound words: short, kana only")
sb = [{"id": 1, "kind": "sfx", "bbox": [100, 100, 160, 300], "score": 0.32, "bubble": None, "vertical": True, "src": "ぎいっ"},
      {"id": 2, "kind": "text", "bbox": [400, 100, 460, 300], "score": 0.32, "bubble": None, "vertical": True, "src": "時計"}]
u = {x["blocks"][0]: x for x in dt.build_units(sb, [], [], 800, 1200, "ja")}
check(not u[1]["low"] and u[2]["low"],
      "a sound-effect box read as a sound word is no unsure piece (erased with sound effects on); a weak text box stays unsure")
# a phrase in asterisks outside balloons (an English webtoon's typed sound effect) is a sound effect, whatever its box was
# called; in a balloon, or a long phrase, or more than one pair of asterisks, it stays a line
check(dt.starred("*knock*") and dt.starred(" *slurp slurp* ") and dt.starred("*creak*!") and dt.starred("＊똑똑＊")
      and not dt.starred("**") and not dt.starred("* *") and not dt.starred("*42*") and not dt.starred("knock")
      and not dt.starred("*one* and *two*") and not dt.starred("*he never came back home that night*")
      and dt.starred("creak*") and dt.starred("*slurp slurp") and not dt.starred("as he said it*")
      and not dt.starred("d*rn it.") and not dt.starred("*") and not dt.starred("a*b"),
      "starred: one short phrase in asterisks (one asterisk lost by the reader: up to two words)")
check(not dt.starred("*older brother") and not dt.starred("*about $10") and dt.starred("*sigh") and dt.starred("*Slurp slurp")
      and dt.starred("older brother*") and dt.starred("*older brother*"),
      "starred: two different words after an opening asterisk alone are a footnote, a line; one word or one word twice is a sound")
st = [{"id": 1, "kind": "text", "bbox": [100, 100, 300, 140], "score": 0.9, "bubble": None, "vertical": False, "src": "*knock*"},
      {"id": 2, "kind": "text", "bbox": [100, 400, 300, 440], "score": 0.3, "bubble": None, "vertical": False, "src": "*creak*"},
      {"id": 3, "kind": "text", "bbox": [100, 700, 300, 740], "score": 0.9, "bubble": 0, "vertical": False, "src": "*sigh*"},
      {"id": 4, "kind": "text", "bbox": [500, 100, 700, 140], "score": 0.9, "bubble": None, "vertical": False, "src": "Knock it off."}]
bub = [{"bbox": [80, 680, 320, 760]}]
u = {x["blocks"][0]: x for x in dt.build_units(st, bub, [], 800, 1200, "en")}
check(u[1]["kind"] == "sfx" and not u[1]["low"] and u[2]["kind"] == "sfx" and not u[2]["low"]
      and u[3]["kind"] == "text" and u[4]["kind"] == "text",
      f"a starred phrase outside balloons is a sound effect (sure, also at a weak score); in a balloon or plain it stays a line "
      f"({[(k, v['kind'], v['low']) for k, v in sorted(u.items())]})")

# ---- a block's reading leaves out the lines of another text in its crop's margin (a title over a caption)
title = {"bbox": [100, 100, 700, 300], "bubble": None, "parent": None}
caption = {"bbox": [300, 320, 700, 420], "bubble": None, "parent": None}
d_ = {"kept": [("SUMMER!", 0.99, poly(100, 120, 700, 290) - [70, 60]),
               ("THE TOWN OPENED", 0.98, poly(300, 322, 700, 348) - [70, 60])]}
s, d2 = dt.own_lines(title, "SUMMER! THE TOWN OPENED", d_, (70, 60), [title, caption], [])
check(s == "SUMMER!" and len(d2["kept"]) == 1, f"own_lines: the caption's line in the title's crop goes ({s!r})")
lone = {"bbox": [100, 100, 400, 200], "bubble": None, "parent": None}
d_ = {"kept": [("FIRST LINE", 0.98, poly(105, 60, 395, 92) - [80, 40]), ("SECOND LINE", 0.98, poly(105, 100, 395, 132) - [80, 40])]}
s, _d = dt.own_lines(lone, "FIRST LINE SECOND LINE", d_, (80, 40), [lone], [])
check(s == "FIRST LINE SECOND LINE", "own_lines: a first line the box missed (same size, no other block) stays")

# ---- the same source words never in two blocks: the big box over a caption and two balloons goes
texts = [{"bbox": [0, 0, 300, 100]}, {"bbox": [0, 0, 140, 100]}, {"bbox": [150, 0, 300, 100]}, {"bbox": [500, 0, 600, 50]}]
srcs = ["GOOD MORNING CAPTAIN MOLLY THIS IS A SURPRISE", "GOOD MORNING", "CAPTAIN MOLLY THIS IS A SURPRISE", "GOOD MORNING"]
kt, ks = dt.drop_repeats(texts, srcs)
check(ks == srcs[1:], f"drop_repeats: the big box is dropped, the balloons and a far 'GOOD MORNING' stay ({ks})")
kt, ks = dt.drop_repeats([{"bbox": [0, 0, 800, 200]}, {"bbox": [10, 150, 250, 300]}],
                         ["THE TOWN GARDEN WITH ITS OWN WATERING PLAN AND TOMATOES AT THE START OF THE YEAR " * 3,
                          "ON TOMATOES AND THE PLAN"])
check(len(ks) == 2, "drop_repeats: a balloon under a long caption box stays (only smaller boxes cover a block)")
lay = {"units": [{"id": 1, "src": "WE'VE BEEN PLANTING NEW TOMATOES"}, {"id": 2, "src": "THE GARDEN DAY"},
                 {"id": 3, "src": "PLANTING NEW TOMATOES AND MORE"}]}
check([x[:2] for x in dt.repeated_sources(lay)] == [(1, 3)], f"repeated_sources check: {dt.repeated_sources(lay)}")
lay = {"units": [{"id": 1, "src": "A STRANGER IN TOWN PLANTED ARRAYS OF TREES AND WATCHED THE ARRIVALS AT THE RIVER EDGE"},
                 {"id": 2, "src": "STRANGE PLANTS ARRIVED"}]}
check(dt.repeated_sources(lay) == [], "repeated_sources: a short line whose letter pairs sit in a long caption is no repeat")


def plain_repeats(us):
    """repeated_sources said pair by pair."""
    out = []
    for i, a in enumerate(us):
        for b in us[i + 1:]:
            s, o = (a, b) if sum(dt._pairs(a["src"]).values()) <= sum(dt._pairs(b["src"]).values()) else (b, a)
            ps, po, ws, wo = dt._pairs(s["src"]), dt._pairs(o["src"]), dt._words(s["src"]), dt._words(o["src"])
            n = sum(ps.values())
            if n >= dt.REPEAT_MIN:
                share = sum(min(c, po[k]) for k, c in ps.items()) / n
                if share >= dt.REPEAT_COVER and (not ws or sum(w in wo for w in ws) >= dt.REPEAT_WORDS * len(ws)):
                    out.append((a["id"], b["id"], round(share, 2)))
    return out


rnd, bad, found = random.Random(429), 0, 0
for _ in range(60):
    us = [{"id": i, "src": " ".join(rnd.choice("the cat sat on a mat WHERE did it go home now 12".split()) for _ in range(rnd.randrange(0, 9)))} for i in range(12)]
    got = dt.repeated_sources({"units": us})
    bad, found = bad + (got != plain_repeats([u for u in us if u["src"].strip()])), found + len(got)
check(not bad and found > 20, f"repeated_sources: the same pairs as asked one by one ({found} pairs on 60 pages, {bad} pages differ)")
t0 = time.perf_counter()
dt.repeated_sources({"units": [{"id": i, "src": f"Hey you {i} there, hey you {i} there, where to go"} for i in range(500)]})
check(time.perf_counter() - t0 < 10, f"repeated_sources: a page of 500 lines ({time.perf_counter() - t0:.1f} s)")

# ---- a second reading that copied a touching piece's words (settle_repeats): the copy is cut, the original stays
lay = {"blocks": [{"id": 1, "src": "WE CAN'T LET THE GEESE GET AWAY! OH--", "src_ocr": "WE CAN'T LET THE GESSEGETWAY"},
                  {"id": 2, "src": "WE CAN'T LET THE GEESE GET AWAY! OH--", "src_ocr": "BOK"},
                  {"id": 3, "src": "WHO TOLD YOU? ALL RIGHT, COME IN!", "src_ocr": "ALRIGT COME IN"},
                  {"id": 4, "src": "THE DOOR IS OPEN. WHO TOLD YOU?"}],
       "units": [{"id": 1, "blocks": [1], "bbox": [10, 10, 200, 80], "src": "WE CAN'T LET THE GEESE GET AWAY! OH--"},
                 {"id": 2, "blocks": [2], "bbox": [20, 60, 260, 120], "src": "WE CAN'T LET THE GEESE GET AWAY! OH--"},
                 {"id": 3, "blocks": [3], "bbox": [400, 300, 520, 360], "src": "WHO TOLD YOU? ALL RIGHT, COME IN!"},
                 {"id": 4, "blocks": [4], "bbox": [380, 200, 560, 290], "src": "THE DOOR IS OPEN. WHO TOLD YOU?"}]}
dt.settle_repeats(lay, "en")
u = {x["id"]: x for x in lay["units"]}
check(u[1]["src"].startswith("WE CAN'T") and not u[1].get("low"),
      f"settle_repeats: the piece whose own OCR read the words keeps them ({u[1]['src']!r})")
check(u[2]["src"] == "" and u[2]["low"] and u[2].get("keep_why") == "repeated",
      f"settle_repeats: a sound effect's box read again as the balloon next to it is kept as drawn ({u[2]})")
check(u[3]["src"] == "ALL RIGHT, COME IN!" and u[4]["src"] == "THE DOOR IS OPEN. WHO TOLD YOU?",
      f"settle_repeats: a neighbour's whole sentence at the start of a second reading is cut ({u[3]['src']!r})")
lay = {"blocks": [{"id": 1, "src": "SEED FAIR BOOKLET", "src_ocr": "SFDFAR"}, {"id": 2, "src": "GET THE SEED FAIR BOOKLET!"}],
       "units": [{"id": 1, "blocks": [1], "bbox": [300, 600, 380, 640], "src": "SEED FAIR BOOKLET"},
                 {"id": 2, "blocks": [2], "bbox": [100, 100, 400, 250], "src": "GET THE SEED FAIR BOOKLET!"}]}
check(dt.settle_repeats(lay, "en") == 0, "settle_repeats: a prop's title far from the balloon that names it is no copy")

# ---- a caption's paper region takes in its block's whole width (a drop cap / first word left outside it was not erased)
H_, W_ = 200, 400
pm = np.zeros((H_, W_), bool)
pm[50:80, 140:300] = True
bubs = [{"bbox": [140.0, 50.0, 300.0, 80.0], "mask": pm, "paper": True}]
dt.grow_paper([{"bbox": [100.0, 40.0, 298.0, 90.0], "bubble": 0}], bubs, H_, W_)
check(bubs[0]["bbox"] == [100.0, 50.0, 300.0, 80.0] and bubs[0]["mask"][60, 105] and not bubs[0]["mask"][45, 120],
      f"grow_paper: the region reaches the first word, not the frame above it ({bubs[0]['bbox']})")

# ---- a found block whose crop holds lines of several texts (headlines on props at other angles) is kept
mixed = {"kept": [("EVENING POST", 0.97, poly(0, 0, 200, 24, -15.0)), ("FAIR OPENS", 0.98, poly(0, 40, 160, 64, -14.0)),
                  ("BRIDGE DONE", 0.6, poly(220, 10, 420, 40, 10.0))]}
check(dt._mixed_lines(mixed) and not dt._mixed_lines({"kept": mixed["kept"][:2]}),
      "found block: lines 25 degrees apart are two texts; two lines of one headline are one")
tail = {"kept": [("어디 갔지?", 1.0, poly(0, 0, 120, 40, 14.0)), ("~", 0.8, poly(125, 30, 140, 45, 35.0))]}
check(not dt._mixed_lines(tail), "found block: a lone '~' drawn at its own angle after a tilted line is no second text")


# ---- a block over two joined balloons is cut at the divider (a stand-in line finder gives the kernels)
class Kernels:   # page boxes; the line finder answers in the block's crop pixels
    def __init__(self, kern, off):
        self.kern, self.off = kern, off

    def find_lines(self, bgr, up=None):
        return [(poly(*k) - self.off, poly(*k) - self.off) for k in self.kern]


jo = Image.new("RGB", (400, 200), "white")
d = ImageDraw.Draw(jo)
d.line([(200, 10), (200, 190)], fill="black", width=2)              # the divider between the two balloons
kern = [(30, 30, 180, 40), (30, 60, 170, 70), (30, 90, 160, 100), (220, 30, 380, 40), (230, 60, 370, 70), (240, 90, 360, 100)]
for k in kern:
    d.rectangle(k, fill="black")
bub = [{"bbox": [0, 0, 400, 200], "mask": np.ones((200, 400), bool), "score": 0.6}]
t = {"cls": "text", "bbox": [20, 20, 390, 110], "mask": None, "bubble": 0, "parent": None, "score": 0.4}
out = dt.split_at_rules(jo, [t], bub, Kernels(kern, [20, 20]), depth=1)
check(len(out) == 2 and len(bub) == 2 and {o["bubble"] for o in out} == {0, 1}
      and max(o["bbox"][2] for o in out if o["bubble"] == 0) <= 201 and min(o["bbox"][0] for o in out if o["bubble"] == 1) >= 199,
      f"a block across a divider: two blocks, each with its own half of the balloon ({[(o['bbox'], o['bubble']) for o in out]})")
plain = Image.new("RGB", (400, 200), "white")
d = ImageDraw.Draw(plain)
for k in kern:
    d.rectangle(k, fill="black")
bub = [{"bbox": [0, 0, 400, 200], "mask": np.ones((200, 400), bool), "score": 0.6}]
t = {"cls": "text", "bbox": [20, 20, 390, 110], "mask": None, "bubble": 0, "parent": None, "score": 0.4}
check(len(dt.split_at_rules(plain, [t], bub, Kernels(kern, [20, 20]), depth=1)) == 1 and len(bub) == 1,
      "two columns of one text with plain paper between them: not cut")
night = Image.new("RGB", (400, 200), "black")   # white lines on a black ground: the ground is no rule
d = ImageDraw.Draw(night)
for k in kern:
    d.rectangle(k, fill="white")
t = {"cls": "text", "bbox": [20, 20, 390, 110], "mask": None, "bubble": None, "parent": None, "score": 0.4}
check(len(dt.split_at_rules(night, [t], [], Kernels(kern, [20, 20]), depth=1)) == 1, "light lines on a dark ground: not cut")
cap = Image.new("RGB", (400, 300), "white")   # a caption box's bottom border between the caption and a balloon's lines
d = ImageDraw.Draw(cap)
d.line([(10, 100), (390, 100)], fill="black", width=2)
k2 = [(40, 40, 300, 52), (40, 70, 260, 82), (40, 130, 330, 142), (40, 160, 300, 172)]
for k in k2:
    d.rectangle(k, fill="black")
t = {"cls": "text", "bbox": [30, 30, 340, 180], "mask": None, "bubble": None, "parent": None, "score": 0.3}
out = dt.split_at_rules(cap, [t], [], Kernels(k2, [30, 30]), depth=1)
check(len(out) == 2 and sorted(o["bbox"][3] <= 101 for o in out) == [False, True], "a box's border between two texts: cut across")

# ---- a big box over two balloons side by side: its inner boxes become pieces of their own, the balloon is shared out
g = np.full((200, 400), 255, np.uint8)
big = {"cls": "text", "bbox": [20, 20, 380, 120], "bubble": 0, "parent": None, "mask": None}
left = {"cls": "text", "bbox": [20, 20, 190, 120], "bubble": 0, "parent": big, "mask": None}
right = {"cls": "text", "bbox": [200, 20, 380, 120], "bubble": 0, "parent": big, "mask": None}
bub = [{"bbox": [0, 0, 400, 200], "mask": np.ones((200, 400), bool), "score": 0.5}]
out = dt.detach_inner(g, [big, left, right], bub)
check(len(out) == 2 and big not in out and left["bubble"] != right["bubble"] and left["parent"] is None
      and bub[left["bubble"]]["mask"][100, 50] and not bub[left["bubble"]]["mask"][100, 350],
      f"detach_inner: side-by-side inner boxes, each with its half of the balloon ({[(t['bbox'], t['bubble']) for t in out]})")
top = {"cls": "text", "bbox": [20, 20, 380, 60], "bubble": 0, "parent": None, "mask": None}
l1 = {"cls": "text", "bbox": [20, 20, 380, 38], "bubble": 0, "parent": top, "mask": None}
l2 = {"cls": "text", "bbox": [20, 42, 380, 60], "bubble": 0, "parent": top, "mask": None}
check(len(dt.detach_inner(g, [top, l1, l2], [{"bbox": [0, 0, 400, 200], "mask": np.ones((200, 400), bool)}])) == 3,
      "detach_inner: inner boxes stacked as lines of one text stay with their big box")

# ---- an inner box between two dark rows looks like a balloon of its own; when its words turn out to be the big box's, the place goes back
def banded():
    """A white balloon with two dark bars, a big box over all of it, an inner one between the bars; a balloon beside it -> (grey page, texts, bubbles)."""
    g = np.full((300, 700), 120, np.uint8)
    g[20:280, 20:380] = 255
    g[110:122, 20:380] = g[190:202, 20:380] = 0
    g[140:172, 150:250:12] = g[141:172, 151:250:12] = 0
    m, far = np.zeros(g.shape, bool), np.zeros(g.shape, bool)
    m[20:280, 20:370], far[20:280, 420:680] = True, True   # (the layout model's map ends a little short of the paper)
    big = {"cls": "text", "bbox": [40, 40, 360, 260], "bubble": 0, "parent": None, "mask": None}
    inner = {"cls": "text", "bbox": [140, 136, 260, 176], "bubble": 0, "parent": big, "mask": None}
    other = {"cls": "text", "bbox": [440, 100, 660, 180], "bubble": 1, "parent": None, "mask": None}
    return g, [big, inner, other], [{"bbox": [20, 20, 380, 280], "mask": m, "score": 0.6}, {"bbox": [420, 20, 680, 280], "mask": far, "score": 0.6}]


g, texts, bub = banded()
was, far = bub[0]["mask"].copy(), bub[1]["mask"].copy()
big, inner, other = texts
texts = dt.detach_inner(g, texts, bub)
check(len(bub) == 3 and inner["bubble"] == 2 and bub[2].get("paper") and not bub[0]["mask"][150, 200] and big in texts, f"(the inner box was cut out: {[t['bubble'] for t in texts]})")
held = [b["mask"].copy() for b in bub]
dt.give_back(texts, bub)
check(len(bub) == 3 and inner["bubble"] == 2 and all(np.array_equal(b["mask"], k) for b, k in zip(bub, held)), "give_back: with its text still there the balloon stays cut out")
last = {"cls": "text", "bbox": [500, 200, 600, 230], "bubble": 3, "parent": None, "mask": None}
bub.append({"bbox": [500, 200, 600, 230], "mask": None, "score": 0.5})
small = np.zeros(was.shape, bool)
small[140:170, 160:240] = True
bub[2]["mask"] = held[2] & ~small
bub.append({"bbox": [160, 140, 240, 170], "mask": small.copy(), "score": 0.5, "paper": True, "cut": (2, small.copy())})   # (one cut out of the cut-out one)
deep = {"cls": "text", "bbox": [160, 140, 240, 170], "bubble": 4, "parent": None, "mask": None}
texts = [big, other, last, deep]
dt.give_back(texts, bub)
check(len(bub) == 4 and np.array_equal(bub[0]["mask"], was & ~small) and np.array_equal(bub[3]["mask"], small) and np.array_equal(bub[1]["mask"], far)
      and [t["bubble"] for t in texts] == [0, 1, 2, 3] and bub[3]["cut"][0] == 0,
      f"give_back: its text was the big box's: its place goes back, the other texts keep theirs, also one cut out of it ({[t['bubble'] for t in texts]}, {len(bub)})")
dt.give_back([big, other, last], bub)
check(len(bub) == 3 and np.array_equal(bub[0]["mask"], was), f"give_back: that one empty too: the balloon is whole again ({len(bub)})")

# ---- title levels in one paper region are pieces of their own; real balloons stay one piece
board = np.zeros((400, 600, 3), np.uint8)
blocks = [{"id": 1, "bbox": [100, 50, 500, 110], "bubble": 0, "src": "여름 독서 교실 안내"},
          {"id": 2, "bbox": [200, 130, 400, 160], "bubble": 0, "src": "동네도서관"},
          {"id": 3, "bbox": [100, 250, 300, 290], "bubble": 1, "src": "큰 글씨"}, {"id": 4, "bbox": [100, 300, 300, 320], "bubble": 1, "src": "작은"}]
bubs = [{"bbox": [50, 30, 550, 200], "paper": True}, {"bbox": [50, 230, 350, 340]}]
dt.unmix_paper(board, blocks, bubs, {1: 60.0, 2: 28.0, 3: 40.0, 4: 18.0})
check([b["bubble"] for b in blocks] == [None, None, 1, 1], "unmix_paper: a big title and a small issuer line on one board come apart")
blocks = [{"id": 1, "bbox": [60, 64, 234, 123], "bubble": 0, "src": "WHERE DID THE"}, {"id": 2, "bbox": [62, 96, 241, 123], "bubble": 0, "src": "KITTEN GO?..."}]
dt.unmix_paper(board, blocks, [{"bbox": [43, 25, 258, 138], "paper": True}], {1: 52.0, 2: 24.0})
check([b["bubble"] for b in blocks] == [0, 0],
      "unmix_paper: a second line in a box inside the big box (whose size came out double) stays in the balloon with it")

# ---- light letters in a thick black outline on grass: the outline is no balloon
grass = Image.new("RGB", (300, 200), (90, 160, 80))
d = ImageDraw.Draw(grass)
d.rectangle([100, 80, 200, 120], fill="black")          # the outline, hugging the letters
for x in range(106, 196, 16):
    d.rectangle([x, 86, x + 8, 114], fill="white")
got = dt.paper_bubbles(np.asarray(grass.convert("L")), [{"bbox": [101, 81, 199, 119], "bubble": None, "cls": "text"}])
check(got == [], f"paper_bubbles: an outlined word on art gets no balloon ({[g['bbox'] for g in got]})")
box = Image.new("RGB", (300, 200), (90, 160, 80))
d = ImageDraw.Draw(box)
d.rectangle([60, 50, 240, 150], fill=(20, 20, 20))      # a black caption box, wider than its text
for x in range(106, 196, 16):
    d.rectangle([x, 86, x + 8, 114], fill="white")
got = dt.paper_bubbles(np.asarray(box.convert("L")), [{"bbox": [101, 81, 199, 119], "bubble": None, "cls": "text"}])
check(len(got) == 1, "paper_bubbles: a black caption box around white text still is a box")

# ---- caption boxes and logos
m = np.zeros((300, 400), bool)
m[20:120, 20:220] = True                                    # a rectangle
yy, xx = np.mgrid[0:300, 0:400]
m2 = ((xx - 300) / 80.0) ** 2 + ((yy - 200) / 60.0) ** 2 <= 1   # an ellipse
check(dt.is_box_shape(m, [20, 20, 220, 120]) and not dt.is_box_shape(m2, [220, 140, 380, 260]), "is_box_shape: a box yes, a balloon no")
art = np.full((600, 800, 3), 255, np.uint8)
art[20:200, 50:750] = (20, 20, 20)                          # a white logo on black
art[60:160, 100:700] = (250, 250, 250)
blab = np.zeros((600, 800), np.uint8)
blab[300:400, 100:400] = 1                                  # a box against the panel's left side
blab[300:400, 500:700] = 2                                  # a box in the middle of the panel (a chat bubble on a phone)
units = [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": [50, 20, 750, 200], "src": "SUMMER!"},
         {"id": 2, "blocks": [2], "bubble": 0, "kind": "text", "bbox": [100, 300, 400, 400], "src": "THE TOWN OPENED ITS NEW PARK"},
         {"id": 3, "blocks": [3], "bubble": None, "kind": "text", "bbox": [100, 450, 700, 480], "src": "A PLAIN DARK CAPTION LINE"},
         {"id": 4, "blocks": [4], "bubble": 1, "kind": "text", "bbox": [500, 300, 700, 400], "src": "WHERE DID IT GO"}]
blocks = [{"id": i, "kind": "text"} for i in (1, 2, 3, 4)]
dt.mark_units(art, units, blocks, blab, {1: 100.0, 2: 22.0, 3: 24.0, 4: 22.0}, panels=[[95, 250, 790, 590]])
check(units[0].get("keep_why") == "logo" and units[0]["low"] and not units[2].get("keep_why"),
      "a big white logo on black starts as kept (keep_why logo); a plain caption does not")
title = [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": [50, 20, 750, 200], "src": "우리마을텃밭일기 함께보기"},
         {"id": 3, "blocks": [3], "bubble": None, "kind": "text", "bbox": [100, 450, 700, 480], "src": "A PLAIN DARK CAPTION LINE"}]
dt.mark_units(art, title, blocks, blab, {1: 100.0, 2: 22.0, 3: 24.0, 4: 22.0}, panels=[[95, 250, 790, 590]])
slogan = [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": [50, 20, 750, 200], "src": "PLEASE RECYCLE YOUR BOTTLES"},
          {"id": 3, "blocks": [3], "bubble": None, "kind": "text", "bbox": [100, 450, 700, 480], "src": "A PLAIN DARK CAPTION LINE"}]
dt.mark_units(art, slogan, blocks, blab, {1: 100.0, 2: 22.0, 3: 24.0, 4: 22.0}, panels=[[95, 250, 790, 590]])
check(not title[0].get("keep_why") and not title[0].get("low") and not slogan[0].get("keep_why"),
      "a big drawn title of many letters or a slogan of several words is a line to translate, not a logo")
check(units[1].get("caption") is True and not units[3].get("caption"),
      "a rectangular box against a panel's side is a caption; one inside the picture is not")

# ---- order inside a panel: a caption wholly above a balloon comes first, side by side by the reading direction
U = lambda n, b: {"name": n, "bbox": b}  # noqa: E731
p = [U("balloon", [340, 45, 510, 92]), U("caption", [410, 20, 550, 43]), U("right", [520, 40, 610, 100])]
check([u["name"] for u in dt._order_in_panel(p, 1)] == ["caption", "balloon", "right"], "a caption above a balloon is read first")
check([u["name"] for u in dt._order_in_panel([U("a", [0, 0, 100, 100]), U("b", [200, 10, 300, 110])], -1)] == ["b", "a"],
      "rtl: side by side right first")
pans = [[0, 0, 500, 500], [0, 520, 500, 1000]]
us = [U("low", [100, 600, 300, 700]), U("gutter", [100, 498, 400, 528]), U("top", [100, 100, 300, 200])]
check([u["name"] for u in dt._reading_order(us, pans, 1000, 500, "en")] == ["top", "gutter", "low"],
      "a caption in a gutter joins the panel it overlaps most (not numbered last)")


# ---- source left on a finished page (a stand-in line finder)
class Left:
    def page_lines(self, bgr):
        return [(10, 10, 100, 40, "거기 누구니?", 0.98), (10, 100, 100, 130, "Who is there?", 0.99), (200, 10, 300, 40, "쾅쾅", 0.97),
                (10, 200, 100, 230, "ㅋ", 0.99)]


left = dt.source_left(Image.new("RGB", (400, 300), "white"), Left(), "ko", keep_boxes=[[190, 0, 310, 50]])
check([x[4] for x in left] == ["거기 누구니?"], f"source_left: Korean left on a ko->en page, kept sound effects aside ({left})")
check(dt.source_left(Image.new("RGB", (10, 10)), object(), "ja") == [], "source_left: no line finder, nothing to say")


# ---- a balloon's second line found in a box of its own inside the big box (the balloon = the big box's paper region)
def inner_pair(inner_src, balloon=True):
    """A big box read as the balloon's first line, a small box over its second line: -> (texts, srcs, bubbles)."""
    big = {"cls": "text", "bbox": [60.0, 64.0, 234.0, 123.0], "bubble": 0 if balloon else None, "parent": None}
    small = {"cls": "text", "bbox": [62.0, 96.0, 241.0, 123.0], "bubble": None, "parent": big}
    return [big, small], ["WHERE DID THE", inner_src], [{"bbox": [43.0, 25.0, 258.0, 138.0], "paper": True}] if balloon else []


texts, srcs, bubbles = inner_pair("KITTEN GO?...")
got, gsrc = dt.settle_inner(texts, srcs, bubbles)
check(len(got) == 2 and got[1]["bubble"] == 0 and got[1]["parent"] is None,
      f"a second line the big box's reading lacks joins the big box's balloon ({[(t['bubble'], t['parent'] is None) for t in got]})")
bl = [{"id": i, "kind": "text", "bbox": t["bbox"], "score": 0.3, "bubble": t["bubble"], "vertical": False, "src": s}
      for i, (t, s) in enumerate(zip(got, gsrc), 1)]
u = dt.build_units(bl, bubbles, [], 800, 1200, "en")
check(len(u) == 1 and u[0]["src"] == "WHERE DID THE KITTEN GO?...", f"… and the balloon is one piece with both lines in order ({[x['src'] for x in u]})")
texts, srcs, bubbles = inner_pair("DID THE")
got, gsrc = dt.settle_inner(texts, srcs, bubbles)
check(len(got) == 1 and gsrc == ["WHERE DID THE"], f"a small box whose text the big box already read is dropped ({gsrc})")
for first, second in (("WHAT ARE YOU DOING HERE", "TELL ME NOW"), ("I told you not to open that door", "Run!"),
                      ("The meeting starts at nine tomorrow", "Do not be late"), ("WE HAVE TO LEAVE BEFORE SUNRISE", "OR THEY WILL FIND US"),
                      ("오늘은 정말 날씨가 좋네요", "내일 다시 올게요"), ("今日はいい天気ですね", "明日また来ます")):
    check(not dt.holds_text(first, second), f"holds_text: a second line of other words is not held ({first!r} + {second!r})")
for first, second in (("WHERE DID THE", "did the"), ("WHERE DID THE", "D1D THE"), ("WHERE DID THE", "THE"), ("WHERE DID THE", "..."),
                      ("오늘은 정말 날씨가 좋네요", "정말 널씨가 좋네요"), ("今日はいい天気ですね", "いい大気ですね!")):
    check(dt.holds_text(first, second), f"holds_text: the same text read again is held, also with a letter read wrong ({first!r} + {second!r})")
texts, srcs, bubbles = inner_pair("OR THEY WILL FIND US")
texts, srcs = dt.settle_inner(texts, ["WE HAVE TO LEAVE BEFORE SUNRISE", "OR THEY WILL FIND US"], bubbles)
check(len(texts) == 2 and texts[1]["bubble"] == 0, "an English second line that shares its letters, not its words, with the first joins the balloon")
texts, srcs, bubbles = inner_pair("KITTEN GO?...")
bubbles.append({"bbox": [300.0, 25.0, 500.0, 138.0], "paper": True})
texts[1]["bubble"] = 1
got, gsrc = dt.settle_inner(texts, srcs, bubbles)
check(len(got) == 2 and got[1]["bubble"] == 1 and got[1]["parent"] is texts[0], "a small box in another balloon than its big box stays there")
texts, srcs, bubbles = inner_pair("KITTEN GO?...", balloon=False)
got, gsrc = dt.settle_inner(texts, srcs, bubbles)
check(len(got) == 2 and got[1]["bubble"] is None and got[1]["parent"] is texts[0],
      "outside balloons a small box with its own text stays the big box's inner box")
# a short last line whose word also stands in line 1: kept when the big box read line 1 only, dropped when both
texts, srcs, bubbles = inner_pair("IT")
got, gsrc = dt.settle_inner(texts, ["IF YOU WANT IT THAT BADLY THEN TAKE", "IT"], bubbles)
check(len(got) == 2 and gsrc[1] == "IT" and got[1]["bubble"] == 0,
      f"settle_inner: a short last line ('IT') the big box did not read stays, in the big box's balloon ({gsrc})")
texts, srcs, bubbles = inner_pair("IT")
got, gsrc = dt.settle_inner(texts, ["IF YOU WANT IT THAT BADLY THEN TAKE IT", "IT"], bubbles)
check(len(got) == 1, f"settle_inner: a short last line the big box read too is dropped ({gsrc})")


# ---- a drawn sound word found as text (drawn_sound): one big hollow word without marks, beside a figure
WORD = (100, 500, 260, 610)


def hollow_page(n, box=WORD, ang=-18.0, solid=False, framed=False, night=False):
    """A page with a figure and, in `box`, n letters in a row turned by `ang` degrees: each letter two bodies, a bar over
    a ring, drawn as black outlines on the white ground (solid: filled black; framed: small solid letters inside a
    frame line, a sign or a label; night: fat white letters on a black panel). -> the page as an HxWx3 array."""
    pg = Image.new("RGB", (800, 1200), "white")
    dr = ImageDraw.Draw(pg)
    dr.ellipse([300, 380, 520, 900], fill=(60, 70, 110))      # the figure the sound belongs to
    dr.ellipse([360, 290, 460, 400], fill=(235, 200, 170))
    w, h = box[2] - box[0], box[3] - box[1]
    paper = 10 if night else 255
    word = Image.new("L", (w, h), paper)
    wd = ImageDraw.Draw(word)
    s = min(0.8 * w / n, 0.62 * h) * (0.5 if framed else 1.0)   # the letter size
    x, y = (w - n * s) / 2, (h - s) / 2
    for i in range(n):
        cx = x + i * s
        if night:
            wd.rectangle([cx + 0.02 * s, y - 0.2 * s, cx + 0.98 * s, y + 0.4 * s], fill=255)
            wd.ellipse([cx + 0.02 * s, y + 0.45 * s, cx + 0.98 * s, y + 1.2 * s], fill=255)
            continue
        fill = 0 if solid or framed else 255
        wd.rectangle([cx + 0.1 * s, y, cx + 0.9 * s, y + 0.3 * s], outline=0, width=3, fill=fill)
        wd.ellipse([cx + 0.15 * s, y + 0.4 * s, cx + 0.85 * s, y + s], outline=0, width=3, fill=fill)
    if framed:
        wd.rectangle([3, 3, w - 4, h - 4], outline=0, width=3)
    else:
        word = word.rotate(ang, resample=Image.BICUBIC, fillcolor=paper)
    pg.paste(word, box[:2])
    return np.asarray(pg)


def sound_piece(arr, text, lang="ko", box=WORD, score=0.5, talk="오늘은 비가 올까요"):
    """The piece of a block the whole-page search found in `box` with the reading `text`, on a page whose one balloon
    says `talk` (None = a page without balloon text), after build_units and mark_units."""
    bl = [{"id": 2, "kind": "text", "bbox": list(box), "score": score, "bubble": None, "vertical": False, "src": text, "found": True}]
    if talk:
        bl.insert(0, {"id": 1, "kind": "text", "bbox": [300, 80, 560, 112], "score": 0.9, "bubble": 0, "vertical": False, "src": talk})
    us = dt.build_units(bl, [{"bbox": [280, 60, 580, 132]}], [], 800, 1200, lang, sure_reader=True)
    dt.mark_units(arr, us, bl, None, {1: 26.0, 2: 80.0}, panels=[], src=lang)
    return next(x for x in us if x["blocks"] == [2])


two = hollow_page(2)
fill, parts, stroke, cover, dark = dt.hollow_letters(np.asarray(Image.fromarray(two).convert("L")), WORD)
check(fill >= dt.HOLLOW_FILL and parts == 4 and stroke <= 6 and cover < dt.HOLLOW_BOX and dark < dt.HOLLOW_INK,
      f"hollow_letters: two outlined letters = four closed bodies inside thin strokes ({fill:.2f}, {parts}, {stroke:.1f}, {cover:.2f}, {dark:.2f})")
check(dt.hollow_letters(np.asarray(Image.fromarray(hollow_page(2, solid=True)).convert("L")), WORD)[0] < 0.1,
      "hollow_letters: solid letters close in nothing")
check(sound_piece(two, "철컥")["kind"] == "sfx" and sound_piece(two, "철컥", talk=None)["kind"] == "sfx",
      "ko: a big hollow tilted word of two different syllables beside a figure is a sound effect (also on a page without balloons)")
check(sound_piece(hollow_page(3), "ガタン", "ja", talk="きょうはあめがふるかな")["kind"] == "sfx"
      and sound_piece(hollow_page(3), "先生だ", "ja", talk="きょうはあめがふるかな")["kind"] == "text",
      "ja: the same in kana is a sound effect; a word with kanji is a line")
wide = (60, 500, 360, 600)
check(sound_piece(hollow_page(5, wide, ang=-8.0), "CLACK", "en", wide, talk="WILL IT RAIN TODAY")["kind"] == "sfx",
      "en: a big hollow word is a sound effect")
check(sound_piece(hollow_page(5, wide, ang=-8.0), "CLACK", "en", wide, talk="THE DOOR WENT CLACK, AGAIN!")["kind"] == "text"
      and sound_piece(two, "철컥", talk="문이 철컥, 하고 닫혔다")["kind"] == "text"
      and sound_piece(hollow_page(5, wide, ang=-8.0), "CLACK", "en", wide, talk="THE CLACKING STOPPED")["kind"] == "sfx",
      "a big hollow word that the page's balloons say too is a word, a line to translate")
p = sound_piece(two, "철컥", score=0.3)
check(p["kind"] == "sfx" and not p["low"] and "low_score" not in p,
      f"a drawn sound word with a low score is a sound effect, not an unsure piece ({p})")
check(sound_piece(hollow_page(4, wide, ang=-8.0), "철컥 철컥", box=wide)["kind"] == "sfx",
      "ko: a hollow sound of repeated syllables in two words too")
shout = hollow_page(6, (100, 500, 400, 610), ang=-8.0)
check(sound_piece(shout, "거기 서라 이놈아!", box=(100, 500, 400, 610))["kind"] == "text"
      and sound_piece(two, "야!")["kind"] == "text" and sound_piece(two, "뭐야?")["kind"] == "text"
      and sound_piece(two, "으음…")["kind"] == "text",
      "a big shouted sentence drawn the same way, a one-word shout or question: lines to translate")
check(sound_piece(shout, "철컥", box=(100, 500, 400, 610))["kind"] == "text",
      "hollow lettering of which only two letters were read (more closed bodies than the reading accounts for): a line")
check(sound_piece(hollow_page(2, solid=True, ang=0.0), "출구")["kind"] == "text"
      and sound_piece(hollow_page(2, framed=True), "출구")["kind"] == "text",
      "a sign: big solid letters, or letters in a frame line, stay text")
night = hollow_page(2, night=True, ang=0.0)
nfill, _n, _s, _c, ndark = dt.hollow_letters(np.asarray(Image.fromarray(night).convert("L")), WORD)
check(nfill >= dt.HOLLOW_FILL and ndark > dt.HOLLOW_INK and sound_piece(night, "나중")["kind"] == "text",
      f"a big white word on a black panel (bodies closed in by the ground, not by outlines) stays text ({nfill:.2f}, {ndark:.2f})")
small = (100, 500, 150, 535)
check(sound_piece(hollow_page(2, small), "사진", box=small)["kind"] == "text"
      and sound_piece(hollow_page(2, small), "사진", box=small, talk=None)["kind"] == "text",
      "a hollow word of dialogue size (an interface word, a label) stays text")


# ---------------------------------------------------------------- the rework: the six new sources' sound words and sure readings
# a sound word is ONE ALL-CAPS word (or a known bare sound), never a lower-case call; a Han sound word is one of the
# characters sound effects are written with, not any one to three characters
for t, s in (("BUM", "es"), ("PAF", "pt"), ("БАХ", "ru"), ("WUMMS", "de"), ("¡ZAS!", "es"), ("БАМ!", "ru"),
             ("砰！", "zh-hans"), ("轟隆", "zh-hant"), ("啪！", "zh-hans"),
             # a sound written as a two-character word is matched whole, not character by character
             ("撲通！", "zh-hant"), ("啪嗒", "zh-hans"), ("哐啷！", "zh-hant"), ("噗哧", "zh-hans"), ("咕嚕", "zh-hant"),
             ("砰然", "zh-hans"), ("哗啦", "zh-hans")):
    check(dt.sound_word(t, s), f"sound_word ({s}): {t!r} is a sound word")
for t, s in (("¡Espera!", "es"), ("¡Mamá!", "es"), ("¡Cuidado!", "es"), ("Pedro!", "es"), ("Komm!", "de"), ("Hilfe!", "de"),
             ("Mama!", "de"), ("Achtung!", "de"), ("Стой!", "ru"), ("Эй!", "ru"), ("Мама!", "ru"), ("Давай!", "ru"),
             ("Иван!", "ru"), ("Socorro!", "pt"), ("Mãe!", "pt"), ("什麼？", "zh-hant"), ("不要！", "zh-hans"),
             ("好。", "zh-hans"), ("救命！", "zh-hant"), ("媽！", "zh-hant"), ("走吧", "zh-hans"),
             # a laugh or a call at someone is dialogue even alone with its mark
             ("哈？", "zh-hant"), ("嘿！", "zh-hans"), ("哈", "zh-hans"), ("呵", "zh-hant"), ("嘻！", "zh-hans")):
    check(not dt.sound_word(t, s), f"sound_word ({s}): {t!r} is dialogue, not a sound effect")
check(dt.sound_word("BUM", "en") is False, "sound_word: English keeps its own rule (a bare BUM is no sound word there)")
# a sure reader's short Chinese caption proves lettering (3 Han characters are a whole word)
check(dt.sure_lettering("三天後", "zh-hant") and dt.sure_lettering("第二天早上", "zh-hans"),
      "sure_lettering: a 3-5 character Chinese caption is lettering")
check(not dt.sure_lettering("走吧", "zh-hans") and not dt.sure_lettering("好。", "zh-hant"),
      "sure_lettering: 1-2 Han characters do not prove lettering (a mark, a speck)")
check(dt.sure_lettering("Дорога", "ru") and dt.sure_lettering("El camino", "es") and not dt.sure_lettering("Ao dia", "pt"),
      "sure_lettering: the other scripts keep their letter count")
check.done()
check.done()
