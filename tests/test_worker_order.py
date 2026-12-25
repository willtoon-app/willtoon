# SPDX-License-Identifier: AGPL-3.0-only
"""Reading order (rtl / ltr / strip pages), vertical flag per source, block order inside a bubble, _adopt_inner and
_merge_columns (merge only for ja). Made-up boxes only. Run:
python tests/test_worker_order.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

from transapp.worker import detect as dt  # noqa: E402

check = Checker()


def U(name, box):
    return {"name": name, "bbox": box}


def names(units):
    return [u["name"] for u in units]


# ---- a 2x2 panel page, one unit per panel and two side by side in the top-right panel
W, H = 1000, 1400
panels = [[0, 0, 500, 700], [500, 0, 1000, 700], [0, 700, 500, 1400], [500, 700, 1000, 1400]]
units = [U("TL", [100, 200, 300, 400]), U("TRa", [560, 200, 720, 400]), U("TRb", [780, 200, 940, 400]),
         U("BL", [100, 900, 300, 1100]), U("BR", [600, 900, 800, 1100])]
check(names(dt._reading_order(units, panels, H, W, "ja")) == ["TRb", "TRa", "TL", "BR", "BL"],
      "ja (rtl): panels right to left in a row, units right to left inside a panel")
check(names(dt._reading_order(units, panels, H, W, "ko")) == ["TL", "TRa", "TRb", "BL", "BR"], "ko (ltr): left to right")
check(names(dt._reading_order(units, panels, H, W, "en")) == ["TL", "TRa", "TRb", "BL", "BR"], "en (ltr): left to right")
check(names(dt._reading_order(units, [], H, W, "ja")) == ["TRb", "TRa", "TL", "BR", "BL"], "ja without panels: page rows, rtl")
check(names(dt._reading_order(units, [], H, W)) == ["TRb", "TRa", "TL", "BR", "BL"], "default source = ja")
check(names(dt._reading_order(units, panels, H, W, "ko", rtl=True)) == ["TRb", "TRa", "TL", "BR", "BL"],
      "ko pages of a manga edition (project option rtl): right to left")
check(names(dt._reading_order(units, panels, H, W, "ja", rtl=False)) == ["TL", "TRa", "TRb", "BL", "BR"], "ja with rtl off: left to right")

# ---- a webtoon strip (ko / en: strip_ratio 3): top to bottom by centre, a row band left to right; panels ignored
SW, SH = 800, 8000
strip = [U("c", [100, 3000, 400, 3300]), U("a", [300, 200, 700, 500]), U("d2", [450, 5010, 750, 5200]),
         U("d1", [50, 5000, 350, 5230]), U("b", [100, 1500, 500, 1800])]
spanels = [[0, 0, 800, 2600], [0, 2600, 800, 8000]]
check(names(dt._reading_order(strip, spanels, SH, SW, "ko")) == ["a", "b", "c", "d1", "d2"],
      "ko strip page: top to bottom, same row band left to right")
check(names(dt._reading_order(strip, spanels, SH, SW, "en")) == ["a", "b", "c", "d1", "d2"], "en strip page: same")
check(names(dt._reading_order(strip, [], SH, SW, "ja")) != ["a", "b", "c", "d1", "d2"]
      and names(dt._reading_order(strip, [], SH, SW, "ja"))[0] == "a",
      "ja (strip_ratio 0): a tall page is not a strip (page rows of a third of its height)")
piece = [U("l1", [50, 100, 350, 300]), U("l2", [50, 900, 350, 1100]), U("r1", [450, 500, 750, 700])]
ppanels = [[0, 0, 400, 1200], [400, 0, 800, 1200]]
check(names(dt._reading_order(piece, ppanels, 1200, 800, "ko")) == ["l1", "l2", "r1"]
      and names(dt._reading_order(piece, ppanels, 1200, 800, "ko", strip=True)) == ["l1", "r1", "l2"],
      "a page-shaped piece of a strip project (strip=True): top to bottom, not panel by panel")
check(names(dt._reading_order(piece, [], 1200, 800, "ja", strip=True)) == ["l1", "r1", "l2"], "strip=True also for a Japanese project")
short = [U("x", [100, 100, 300, 300]), U("y", [500, 120, 700, 320])]
check(names(dt._reading_order(short, [], 1400, 1000, "ko")) == ["x", "y"], "ko normal page: not a strip")
# small lines on a drawn phone, all in one row band of a strip page: the line right under another comes after it, though
# it begins further left; the piece beside them keeps its place
phone = [U("time", [290, 725, 396, 769]), U("msg", [272, 781, 343, 824]), U("msg2", [358, 788, 407, 820]), U("sound", [20, 668, 260, 828])]
check(names(dt._reading_order(phone, [], 1200, 690, "ko", strip=True)) == ["sound", "time", "msg", "msg2"],
      f"strip band: a line right under another is read after it ({names(dt._reading_order(phone, [], 1200, 690, 'ko', strip=True))})")
check(names(dt._reading_order(phone, [], 1200, 690, "ko", rtl=True, strip=True)) == ["time", "msg2", "msg", "sound"],
      "… also right to left")
rise = [U("w1", [223, 635, 302, 671]), U("w2", [311, 620, 350, 644]), U("w3", [359, 605, 391, 630]), U("w4", [399, 563, 530, 620])]
check(names(dt._reading_order(rise, [], 1200, 690, "ko", strip=True)) == ["w1", "w2", "w3", "w4"],
      "strip band: words side by side along a tilted screen (each a little higher) stay left to right")
lobes = [U("left", [97, 549, 339, 694]), U("right", [300, 463, 676, 671])]
check(names(dt._reading_order(lobes, [], 1200, 690, "ko", strip=True)) == ["left", "right"],
      "strip band: two balloons side by side whose heights overlap stay in the reading direction")
# a panel drawn inside a bigger panel (an inset picture, left of the big panel's middle): its line is read with the big
# panel's pieces, after the balloon above it
inset = [[0, 0, 800, 650], [0, 655, 800, 1280], [40, 1036, 400, 1280]]
pcs = [U("line", [285, 1189, 505, 1230]), U("balloon", [240, 840, 470, 995]), U("top", [580, 70, 670, 145])]
check(names(dt._reading_order(pcs, inset, 1280, 800, "en")) == ["top", "balloon", "line"],
      f"an inset panel is no stop of its own ({names(dt._reading_order(pcs, inset, 1280, 800, 'en'))})")
check(dt._outer_panels(inset) == inset[:2] and dt._outer_panels(panels) == panels
      and len(dt._outer_panels([[0, 0, 500, 700], [4, 3, 498, 702]])) == 2,
      "_outer_panels: an inset is left out; panels side by side and a panel found twice stay")

# ---- vertical flag only where the source prints vertical text
tall = [0, 0, 100, 300]
check(dt.block_vertical(tall, "ja") and not dt.block_vertical(tall, "ko") and not dt.block_vertical(tall, "en"),
      "a tall block is vertical for ja only (ko / en multi-line blocks stay horizontal)")
check(not dt.block_vertical([0, 0, 100, 120], "ja"), "a square ja block is horizontal")


# ---- units from blocks (build_units): order inside a bubble, joined text, merge only for ja
def B(i, box, src, vertical, bubble=None, kind="text", inside=None):
    b = {"id": i, "kind": kind, "bbox": box, "score": 0.9, "bubble": bubble, "vertical": vertical, "src": src}
    if inside:
        b["inside"] = inside
    return b


bub = [{"bbox": [0, 0, 400, 400]}]
ja_bl = [B(1, [50, 50, 100, 300], "いう", True, 0), B(2, [200, 50, 250, 300], "あ", True, 0)]
u = dt.build_units(ja_bl, bub, [], 1000, 1400, "ja")
check(u[0]["blocks"] == [2, 1] and u[0]["src"] == "あいう", "ja bubble: columns right to left, joined without spaces")
ko_bl = [B(1, [50, 200, 350, 260], "THERE", False, 0), B(2, [60, 100, 340, 160], "HELLO", False, 0)]
u = dt.build_units(ko_bl, bub, [], 1000, 1400, "en")
check(u[0]["blocks"] == [2, 1] and u[0]["src"] == "HELLO THERE", "en bubble: lines top to bottom, joined with a space")
cols = [B(1, [800, 100, 860, 500], "あいうえおかきくけこ", True), B(2, [730, 105, 790, 500], "さしすせそたちつてと", True),
        B(3, [660, 100, 720, 495], "なにぬねのはひふへほ", True)]
u = dt.build_units([dict(b) for b in cols], [], [], 1000, 1400, "ja")
check(len(u) == 1 and u[0].get("columns") == 3 and u[0]["blocks"] == [1, 2, 3],
      "ja: three neighbouring caption columns are one piece (read right to left)")
u = dt.build_units([dict(b) for b in cols], [], [], 1000, 1400, "ko")
check(len(u) == 3 and not any(x.get("columns") for x in u), "ko: no column merge (merge_columns off)")
u = dt.build_units([dict(b) for b in cols], [], [], 1000, 1400, "en")
check(len(u) == 3, "en: no column merge")
# the finder gives a caption column by column, each with the whole caption's top and bottom: a short last column's few letters do not fill
# its box, so by the box's area they look twice as large, wider than the column (the caption came as two lines, the second lettered large)
short = cols[:2] + [B(3, [660, 100, 720, 495], "なにぬ", True)]
u = dt.build_units([dict(b) for b in short], [], [], 1000, 1400, "ja")
check(len(u) == 1 and u[0].get("columns") == 3 and u[0]["src"].endswith("なにぬ"), f"ja: a last column of three letters in a box for ten is a column of its caption ({[x['src'] for x in u]})")
u = dt.build_units([dict(b) for b in [cols[0], B(2, [730, 100, 790, 500], "さ", True), B(3, [660, 100, 720, 495], "なにぬねのはひふへほ", True)]], [], [], 1000, 1400, "ja")
check(len(u) == 1 and u[0].get("columns") == 3, f"... also between two full ones, with one letter ({[x['src'] for x in u]})")
u = dt.build_units([dict(b) for b in cols[:2] + [B(3, [660, 100, 720, 380], "な", True)]], [], [], 1000, 1400, "ja")
check(sorted(x.get("columns") or 1 for x in u) == [1, 2], f"... not where its box ends elsewhere: a big letter beside the caption stays its own ({[x['src'] for x in u]})")
u = dt.build_units([dict(b) for b in cols[:2] + [B(3, [645, 100, 725, 500], "なにぬね", True)]], [], [], 1000, 1400, "ja")
check(sorted(x.get("columns") or 1 for x in u) == [1, 2], f"... nor letters that fill a wider column: they are larger ({[x['src'] for x in u]})")
# a box read inside a bigger one outside balloons joins its piece, ko order top to bottom
inn = [B(1, [100, 100, 500, 400], "BIG", False), B(2, [120, 300, 480, 380], "LOWER", False, inside=1),
       B(3, [120, 120, 480, 200], "UPPER", False, inside=1)]
u = dt.build_units(inn, [], [], 1000, 1400, "en")
check(len(u) == 1 and u[0]["blocks"] == [1, 3, 2] and u[0]["src"] == "BIG UPPER LOWER", "en: inner boxes join the big box's piece in order")
u = dt.build_units([B(1, [0, 0, 50, 50], "쾅", False, kind="sfx", )], [], [], 1000, 1400, "ko")
check(u[0]["low"] is False and u[0]["id"] == 1, "ids from 1, low only below 0.35")
u = dt.build_units([B(1, [0, 0, 50, 50], "ic", False), B(2, [0, 100, 50, 150], "OK", False), B(3, [0, 200, 50, 250], "H!", False)], [], [], 1000, 1400, "en")
check([x["low"] for x in u] == [True, False, True], "one or two stray Latin letters = an unsure piece (kept as it is), a short real word is not")
# a lone mark that says nothing, read in a sound-effect box outside balloons (two motion lines read as "="): no reading
# is left, so it is no line; marks that speak stay pieces, outside a balloon and in one
marks = [dict(B(1, [490, 200, 550, 240], "=", False, kind="sfx"), score=0.32, doubt=True), B(2, [100, 300, 160, 340], "…", False),
         B(3, [50, 50, 150, 120], "!?", False, 0), B(4, [600, 500, 660, 560], "♥", False, kind="sfx"),
         dict(B(5, [300, 700, 340, 760], "'", False), doubt=True)]
u = {x["blocks"][0]: x for x in dt.build_units(marks, bub, [], 1000, 1400, "ko", sure_reader=True)}
check(u[1]["src"] == "" and u[1]["low"] and not u[1].get("low_score") and marks[0]["src"] == "" and "doubt" not in marks[0]
      and u[5]["src"] == "" and u[5]["low"] and "doubt" not in marks[4],
      f"a lone '=' or ' outside balloons: its reading is dropped, kept as drawn, not read again ({u[1]}, {marks[0]})")
check(u[2]["src"] == "…" and not u[2]["low"] and u[3]["src"] == "!?" and not u[3]["low"] and u[4]["src"] == "♥" and not u[4]["low"],
      "marks that speak (… outside a balloon, !? in a balloon, a heart) stay pieces")
J = dt.checks.junk_source
check(J("=") and J("'") and J("- -") and J("√") and not J("…") and not J("!?") and not J("♥") and not J("?!?") and not J("――")
      and not J("...") and not J("쾅") and not J("7"), "junk readings: marks that say nothing; marks that speak are lettering")
# unsure pieces (a low score outside a balloon): a real reading by a line-finding reader makes the piece sure
lows = [dict(B(1, [0, 0, 300, 50], "A LONG LINE OF NARRATION", False), score=0.27), dict(B(2, [0, 200, 60, 250], "X 1", False), score=0.27)]
u = dt.build_units([dict(b) for b in lows], [], [], 1000, 1400, "en")
check({x["src"]: x["low"] for x in u} == {"A LONG LINE OF NARRATION": True, "X 1": True}, "low score outside a balloon: unsure (the reader is not asked)")
u = dt.build_units([dict(b) for b in lows], [], [], 1000, 1400, "en", sure_reader=True)
check({x["src"]: x["low"] for x in u} == {"A LONG LINE OF NARRATION": False, "X 1": True},
      "with a line-finding reader: a reading of 6+ letters is lettering, a shorter one stays unsure")

# ---- _adopt_inner (the Manga tab's cases)
T = lambda cls, box, score, parent=None: {"cls": cls, "bbox": box, "score": score, "parent": parent}  # noqa: E731
small, colR, colL, big = T("text", [714, 1397, 804, 2001], .53), T("text", [1132, 1198, 1326, 1991], .47), \
    T("text", [886, 1204, 1082, 2006], .46), T("text", [884, 1200, 1328, 2008], .36)
dt._adopt_inner([small, colR, colL, big])
check(colR["parent"] is big and colL["parent"] is big, "adopt: both title columns become inner boxes of the big box found after them")
check(small["parent"] is None and big["parent"] is None, "adopt: the box beside them and the big box itself stay top boxes")
t1, s1 = T("text", [10, 10, 50, 100], .9), T("sfx", [0, 0, 60, 110], .4)
dt._adopt_inner([t1, s1])
check(t1["parent"] is None, "adopt: a text box inside a bigger sound-effect box is not adopted")
inner, mid, outer = T("text", [20, 20, 40, 80], .9), T("text", [15, 15, 60, 90], .6), T("text", [0, 0, 100, 120], .3)
dt._adopt_inner([inner, mid, outer])
check(mid["parent"] is outer and inner["parent"] is outer, "adopt: the chain points at the top box")
p = T("text", [0, 0, 100, 200], .8)
c = T("text", [10, 10, 50, 190], .5, parent=p)
dt._adopt_inner([p, c])
check(c["parent"] is p and p["parent"] is None, "adopt: big box first (the old case) unchanged")
top, midd = T("text", [0, 0, 100, 200], .2), T("text", [5, 5, 90, 190], .8)
low = T("text", [10, 10, 40, 100], .6, parent=midd)
dt._adopt_inner([midd, low, top])
check(midd["parent"] is top and low["parent"] is top, "adopt: old-way child of a box inside a later big box -> the top box")
a, b = T("text", [0, 0, 100, 200], .8), T("text", [1, 1, 100, 200], .5)
dt._adopt_inner([a, b])
check(b["parent"] is a and a["parent"] is None, "adopt: near-same boxes, no loop")
l, r = T("text", [0, 0, 50, 200], .8), T("text", [50, 0, 100, 200], .5)
dt._adopt_inner([l, r])
check(l["parent"] is None and r["parent"] is None, "adopt: side-by-side boxes stay separate")

# ---- lettering the layout model missed: the whole-page text search (a stand-in line reader)
from PIL import Image  # noqa: E402


class Lines:
    def __init__(self, lines):
        self.lines = lines

    def page_lines(self, bgr):
        return self.lines


page = Image.new("RGB", (800, 1200), "white")
known = [{"bbox": [100, 100, 300, 160]}]
lines = [(110, 105, 290, 130, "안녕하세요", 0.99),                                  # inside a block the layout model found
         (400, 300, 560, 330, "또", 1.0), (390, 328, 570, 362, "비가오네", 0.99),   # two stacked lines: one new block
         (50, 600, 200, 640, "푸하하하", 0.7),                                     # read weakly but long enough: a weak find
         (600, 600, 640, 630, "가", 0.99), (300, 900, 420, 930, "335,370", 1.0), (500, 900, 620, 940, "뭐야", 0.6)]
new = dt.missed_texts(page, known, [{"bbox": [380, 290, 580, 370]}], Lines(lines), "ko")
new.sort(key=lambda t: t["bbox"][1])
check(len(new) == 3 and new[0]["bbox"] == [390, 300, 570, 362] and new[0]["bubble"] == 0 and new[0]["weak"] is False
      and new[0]["found"] and new[0]["mask"] is None, f"missed text: stacked lines outside every block become one block, in its balloon ({new})")
check(len(new) == 3 and new[1]["bbox"] == [50, 600, 200, 640] and new[1]["weak"] is True and new[1]["bubble"] is None
      and new[1]["cls"] == "sfx" and new[2]["bbox"] == [500, 900, 620, 940] and new[2]["weak"] is True and new[2]["cls"] == "text",
      "missed text: weakly read lines with enough letters are weak finds (a repeated sound word = sfx, 뭐야 = text); one letter "
      "and digits are nothing")
check(dt.missed_texts(page, known, [], Lines([(400, 300, 560, 330, "HI", 0.99), (100, 500, 400, 540, "GARDEN GNOMES!", 0.97)]), "en")[0]["bbox"]
      == [100, 500, 400, 540], "missed text (en): four letters or more")


class Broken:
    def page_lines(self, bgr):
        raise RuntimeError("no line finder")


check(dt.missed_texts(page, known, [], Broken(), "ko") == [], "missed text: a failing search adds nothing and stops nothing")


class Angled:   # the paddle reader's page_lines(angles=True): 7-tuples with the line's angle
    def __init__(self, lines):
        self.lines = lines

    def page_lines(self, bgr, angles=False):
        return self.lines if angles else [r[:6] for r in self.lines]


tl = [(100, 300, 300, 340, "같이놀러가자", 0.99, 17.3),     # a slogan on a sash, tilted: found, with its angle
      (100, 500, 300, 540, "텃밭가꾸기", 0.99, -24.1),
      (400, 700, 600, 740, "시장에다녀왔어", 0.97, -3.9),    # slightly tilted lettering: found, level
      (600, 900, 640, 1100, "세로로쓴글자", 0.98, 88.0)]      # a column (upright): level for this rule
got = sorted(dt.missed_texts(page, known, [], Angled(tl), "ko"), key=lambda t: t["bbox"][1])
check([t["bbox"][1] for t in got] == [300, 500, 700, 900] and [t.get("angle") for t in got] == [17.3, -24.1, None, None],
      f"missed text: tilted lines are found too and keep their angle past MISS_TILT ({dt.MISS_TILT}); "
      f"level and upright ones have none ({[(t['bbox'], t.get('angle')) for t in got]})")
check(len(dt.missed_texts(page, known, [], Lines([r[:6] for r in tl]), "ko")) == 4, "missed text: a reader without angles: every line level")

# ---- unsure pieces outside balloons (layout score < 0.35): a sure reader's reading long enough proves lettering
def low_of(text, src):
    b = dict(B(1, [100, 100, 300, 150], text, False), score=0.3)
    return dt.build_units([b], [], [], 800, 1200, src, sure_reader=True)[0]["low"]


check(not low_of("내우산은..", "ko") and not low_of("또 왔네", "ko") and low_of("ㅋㅋㅋㅋ", "ko") and low_of("뭐야", "ko"),
      "ko: 3 Hangul syllables or more read surely = lettering (jamo like ㅋㅋ do not count)")
check(not low_of("GARDENS", "en") and low_of("HELLO", "en") and low_of("12:45", "en"), "en: 6 letters / digits or more, as before")
check(low_of("ただいま", "ja"), "ja: no sure reader rule beyond letters (4 kana stay unsure)")
check(dt.build_units([dict(B(1, [100, 100, 300, 150], "내우산은..", False), score=0.3)], [], [], 800, 1200, "ko")[0]["low"],
      "ko: without a sure reader a low score stays unsure")
wk = dt.build_units([dict(B(1, [50, 600, 200, 640], "푸하하하", False), weak=True, found=True), B(2, [400, 300, 560, 360], "또 비가 오네", False)],
                    [], [], 800, 1200, "ko")
check([bool(x["low"]) for x in sorted(wk, key=lambda x: x["blocks"])] == [True, False] and any(x.get("low_weak") for x in wk),
      "a weak find starts as an unsure piece (kept as it is)")

check.done()
