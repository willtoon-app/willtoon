# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check when only the lettering changed (transapp/leftover.py `of`, `holds`; typeset.left_*): the answer from
before is stored again under the next rev and no reader is loaded, and whenever anything of the original could have come
to light, or anything but the lettering changed, the page is looked at again. Real letterings of a made-up page; the
reader is a stand-in that sees a planted piece of source text only while nothing covers it, so a wrongly kept "nothing
left" would show. Run: python tests/test_left_same.py"""
import contextlib
import io
import json
import os
import random
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp import leftover  # noqa: E402
from transapp import line_looks as LL  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402

check = Checker()
MISSED = [600, 470, 760, 500]     # a piece of the source text the reading missed, in the gap between the balloons
loads = []                        # one entry per time the reader was asked for


class Eyes:
    """Stands in for the reader: answers the planted piece while at least 90 % of it shows as it was drawn."""
    page = None                   # the erased page (what the planted piece looks like)
    broken = False

    def page_lines(self, bgr):
        if self.broken:
            raise RuntimeError("the reader fell over")
        x0, y0, x1, y1 = MISSED
        a, b = np.asarray(bgr)[y0:y1, x0:x1, ::-1], self.page[y0:y1, x0:x1]
        dark = b.max(axis=2) < 128
        seen = dark.any() and (a == b).all(axis=2)[dark].mean() >= 0.9
        return [(x0, y0, x1, y1, "여기 남은 글", 0.98)] if seen else []


eyes = Eyes()
ts._left_reader = lambda name, models, beside=None: (loads.append(name), eyes)[1]


def path(*a):
    return os.path.join(job, *a)


def letter(units, note=None):
    """Letter the page with these lines -> (was the reader loaded, the answer, the events of the check)."""
    pagekit.write_trans(job, units)
    n, buf = len(loads), io.StringIO()
    with contextlib.redirect_stdout(buf):
        ts.typeset(job, [])
    evs = [e for e in (json.loads(x) for x in buf.getvalue().splitlines() if x.startswith("{")) if "left" in e]
    return len(loads) > n, leftover.read(job, "001"), evs


def edit_json(p, fn):
    with open(p, encoding="utf-8") as f:
        o = json.load(f)
    fn(o)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False)


def stored():
    with open(leftover.path(job, "001"), encoding="utf-8") as f:
        return json.load(f)


job = pagekit.new_job("left_same", {"src": "ko", "dst": "en", "sfx": True})
page = pagekit.six_balloons(W=1000, H=1400)
page.write(job)
edit_json(path("layout", "001.json"), lambda o: o.update(src="ko"))
clean = Image.open(path("clean", "001.png")).convert("RGB")
d = ImageDraw.Draw(clean)
for i in range(6):                # the planted piece: strokes as letters have them
    x = MISSED[0] + 4 + i * 26
    d.rectangle([x, 474, x + 4, 496], fill=(0, 0, 0))
    d.rectangle([x, 483, x + 16, 487], fill=(0, 0, 0))
d.rectangle([20, 900, 60, 940], fill=(90, 90, 90))   # (something drawn, far from every line)
clean.save(path("clean", "001.png"))
eyes.page = np.asarray(clean)

base = {1: {"tr": "HELLO THERE, FRIEND!"}, 2: {"tr": "FINE, THANKS."}, 3: {"tr": "WHAT A LOVELY DAY."},
        4: {"tr": "OKAY."}, 5: {"tr": "SEE YOU."}, 6: {"tr": "BYE."}}


def lines(**kw):
    out = {k: dict(v) for k, v in base.items()}
    for k, v in kw.items():
        out[int(k[1:])].update(v)
    return out


# ------------------------------------------------------------------ the first lettering looks; a words-only change does not
load, got, evs = letter(lines())
check(load and got["rev"] == 1 and [e["box"] for e in got["left"]] == [MISSED], f"the first lettering: looked at, the piece found ({got}, {evs})")
of = stored().get("of") or {}
check(set(of) == {"v", "base", "asks", "pic"} and of["pic"] == leftover.file_sum(path("out", "001.png"))
      and of["base"] == leftover.file_sum(path("clean", "001.png")), f"…the answer says what it was given for ({sorted(of)})")
pic1 = of.get("pic")
load, got, evs = letter(lines(u1={"tr": "WELL, HELLO!"}))
check(not load and got["rev"] == 2 and [e["box"] for e in got["left"]] == [MISSED],
      f"a line's words changed: no reader loaded, the same pieces under the next rev ({load}, {got})")
check(evs == [{"left": 1, "page": "001", "rev": 2, "same": True}], f"…said so in the worker's line ({evs})")
check(stored()["of"]["pic"] == leftover.file_sum(path("out", "001.png")) != pic1, "…now about the new picture")
for what, kw in (("a smaller letter size", {"u1": {"tr": "WELL, HELLO!", "scale": 0.7}}),
                 ("a bigger one", {"u1": {"tr": "WELL, HELLO!", "scale": 1.4}}),
                 ("another font", {"u1": {"tr": "WELL, HELLO!", "font": "caps"}}),
                 ("the line set into a frame on plain paper", {"u1": {"tr": "WELL, HELLO!", "box": [430, 300, 570, 440]}}),
                 ("the frame moved on", {"u1": {"tr": "WELL, HELLO!", "box": [430, 320, 570, 460]}}),
                 ("a line emptied", {"u1": {"tr": ""}}),
                 ("back to the first text (↶)", {})):
    load, got, _ = letter(lines(**kw))
    check(not load and [e["box"] for e in got["left"]] == [MISSED], f"{what}: no reader loaded ({load}, {got})")
check(got["rev"] == 9 and leftover.file_sum(path("out", "001.png")) == pic1, f"…and every lettering counted ({got['rev']})")
load, got, _ = letter(lines())
check(not load and got["rev"] == 10, "nothing changed at all: the same")

# ------------------------------------------------------------------ letters over a missed piece, and away again
OVER = [590, 455, 770, 515]
load, got, _ = letter(lines(u2={"tr": "IIIIIIIIIIII", "box": OVER}))
check(load, "a frame put over a piece the check found: looked at")
covered = got["left"] == []
if not covered:   # (thin letters may leave most of it to be seen: cover it for sure)
    load, got, _ = letter(lines(u2={"tr": "MMMMMMMM WWWWWWWW MMMMMMMM", "box": OVER}))
    covered = got["left"] == []
check(covered, f"…covered by the letters, so nothing left is the answer ({got})")
load, got, _ = letter(lines(u1={"tr": "HI!"}, u2={"tr": "MMMMMMMM WWWWWWWW MMMMMMMM", "box": OVER}))
load, got, _ = letter(lines(u1={"tr": "HI!"}))
check(load and [e["box"] for e in got["left"]] == [MISSED],
      f"the letters taken away from the piece again: looked at, the piece is back, never a kept “nothing left” ({load}, {got})")

# ------------------------------------------------------------------ anything but the lettering: looked at
load, got, _ = letter(lines())
check(not load, "(lettering only: not looked at)")
load, got, _ = letter(lines(u6={"keep": True}))
check(load, "a line kept as the original: looked at")
load, got, _ = letter(lines())
check(load, "…and lettered again: looked at")
edit_json(path("layout", "001.json"), lambda o: o["units"][0].update(src="다른 글"))
load, got, _ = letter(lines())
check(load, "a corrected source line: looked at")
edit_json(path("layout", "001.json"), lambda o: o.update(panels_user=[[0, 0, 900, 900]]))
check(letter(lines())[0], "the panels changed: looked at")
edit_json(path("job.json"), lambda o: o["options"].update(sfx=False))
check(letter(lines())[0], "“Also translate sound effects” switched: looked at")
check(not letter(lines(u1={"tr": "HI!"}))[0], "(and the next words-only change: not)")
d.rectangle([20, 900, 60, 942], fill=(90, 90, 90))
clean.save(path("clean", "001.png"))
eyes.page = np.asarray(clean)
check(letter(lines())[0], "the page erased again with another result: looked at")
Image.open(path("out", "001.png")).convert("L").convert("RGB").save(path("out", "001.png"), compress_level=1)
check(letter(lines(u1={"tr": "HI!"}))[0], "another file in the lettered picture's place (a stop in the middle): looked at")
os.remove(path("out", "001.png"))
check(letter(lines())[0], "no lettered picture: looked at")

# ------------------------------------------------------------------ an answer that does not count
edit_json(leftover.path(job, "001"), lambda o: o.pop("of"))
check(letter(lines(u1={"tr": "HI!"}))[0], "an answer from before `of` existed: looked at once")
check(not letter(lines())[0], "…and not the next time")
edit_json(leftover.path(job, "001"), lambda o: o["of"].update(v=leftover.OF_RULE + 1))
check(letter(lines(u1={"tr": "HI!"}))[0], "an answer of another rule: looked at")
edit_json(leftover.path(job, "001"), lambda o: o["left"].append({"box": [1, 2], "text": "x"}))
check(letter(lines())[0], "a damaged piece in the answer: looked at")
leftover.clear(job, "001")
check(letter(lines(u1={"tr": "HI!"}))[0], "a cleared answer (never checked): looked at")
os.remove(leftover.path(job, "001"))
load, got, _ = letter(lines())
check(load and got["rev"] == 1, "never checked: looked at")
eyes.broken = True
edit_json(path("job.json"), lambda o: o["options"].update(sfx=True))
load, got, _ = letter(lines())
check(load and got == {"rev": 0, "left": []}, "a check that fails still clears the answer")
load, got, _ = letter(lines(u1={"tr": "HI!"}))
check(load and got == {"rev": 0, "left": []}, "…and a cleared answer is never taken for one that holds")
eyes.broken = False
check(letter(lines())[0] and leftover.read(job, "001")["rev"] > 1, "…until a check has looked at the page")

# ------------------------------------------------------------------ a line that may read as the source itself
load, got, _ = letter(lines(u4={"tr": "OKAY, 가자!"}))
check(load, "a translation with letters of the source's script: looked at")
check(not letter(lines(u1={"tr": "HI!"}, u4={"tr": "OKAY, 가자!"}))[0], "…another line changed, that one as it was: not")
check(letter(lines(u1={"tr": "HI!"}, u4={"tr": "OKAY, 가자!", "scale": 0.8}))[0], "…its size changed: looked at")
letter(lines(u1={"tr": "HI!"}))
look, _ = LL.make({"spec": {"letter_height_px": 28, "lines": ["HELLO", "THERE"], "center": [250, 230], "fill": "#cc0000"}},
                  1000, 1400, "en", "HELLO THERE", "HELLO THERE", by="agent", now=1)
check(letter(lines(u1={"tr": "HELLO THERE", "look": look}))[0], "a line given its own lettering (it may draw any text): looked at")

# ------------------------------------------------------------------ a faint rest of the original under the letters
src_file = path("src", os.listdir(path("src"))[0])
was_clean, was_src = Image.open(path("clean", "001.png")).convert("RGB"), Image.open(src_file).convert("RGB")
for off, want in ((0, False), (10, True)):
    new_clean, new_src = was_clean.copy(), was_src.copy()
    for x in range(205, 295, 10):
        ImageDraw.Draw(new_src).rectangle([x, 218, x + 3, 242], fill=(0, 0, 0))
        c = was_clean.getpixel((x, 230))
        ImageDraw.Draw(new_clean).rectangle([x, 218, x + 3, 242], fill=tuple(v - off for v in c))
    new_clean.save(path("clean", "001.png"))
    new_src.save(src_file)
    letter(lines())
    letter(lines(u1={"tr": "HELLO!"}))
    load, _, _ = letter(lines())
    check(load == want, f"the original's letters left {off} grey levels off under a line: {'looked at' if want else 'not'} ({load})")
was_clean.save(path("clean", "001.png"))
was_src.save(src_file)
letter(lines())
check(not letter(lines(u1={"tr": "HI!"}))[0], "(the page as it was: not looked at)")

# ------------------------------------------------------------------ holds() on its own: where the old letters were
H, W = 300, 400
paper = np.full((H, W, 3), 250, np.uint8)


def with_ink(ground, x, y, w=60, h=20, colour=0):
    a = ground.copy()
    a[y:y + h:4, x:x + w] = colour
    return a


grain = np.clip(paper.astype(int) + np.random.default_rng(1).integers(-9, 10, paper.shape), 0, 255).astype(np.uint8)
check(leftover.holds(with_ink(grain, 50, 50), with_ink(grain, 200, 50), grain, []), "old letters on grainy paper: holds")
art = grain.copy()
art[45:80:7, 40:120] = 60
check(not leftover.holds(with_ink(art, 50, 50), with_ink(art, 200, 50), art, []), "old letters on a drawing: does not")
check(leftover.holds(with_ink(art, 200, 50), with_ink(art, 200, 150), art, []), "…on plain paper beside it: holds")
check(leftover.holds(art, with_ink(art, 50, 50), art, []), "new letters over a drawing cover, they show nothing: holds")
faint = grain.copy()
faint[58:62, 60:75] = 205           # a small faint stroke under the old letters
check(not leftover.holds(with_ink(faint, 50, 50), with_ink(faint, 200, 50), faint, []), "a small faint mark under them: does not")
for what, colour, size in (("one small dark letter under a long line", 40, 4), ("a wide pale smudge", 226, 16)):
    spot = paper.copy()
    spot[52:52 + size, 60:60 + 2 * size] = colour
    check(not leftover.holds(with_ink(spot, 50, 50, w=300), with_ink(spot, 50, 150, w=300), spot, []), f"{what}: does not")
half = paper.copy()
half[:, 80:] = 200                  # two plain grounds meet under the line
check(not leftover.holds(with_ink(half, 50, 50), with_ink(half, 200, 150), half, []), "two grounds meet under them: does not")


def strokes(ground, xs, y=52, w=4, h=16, off=None):
    """Upright strokes, as letters have them: black, or `off` grey levels darker than the ground."""
    a = ground.astype(int)
    for x in xs:
        a[y:y + h, x:x + w] = 0 if off is None else a[y:y + h, x:x + w] - off
    return np.clip(a, 0, 255).astype(np.uint8)


under = range(54, 106, 10)
for name, ground in (("clean", paper), ("grainy", grain)):
    a, b = with_ink(ground, 50, 50), with_ink(ground, 200, 150)
    check(leftover.holds(a, b, ground, [], orig=strokes(ground, under)), f"{name} paper, the original's letters gone from under them: holds")
    for off in (4, 6, 10, 16):   # (4 on grainy paper: only the colours tell, not the distance from the ground)
        rest = strokes(ground, under, off=off)
        check(not leftover.holds(with_ink(rest, 50, 50), with_ink(rest, 200, 150), rest, [], orig=strokes(ground, under)),
              f"{name} paper, those letters still there {off} grey levels off: does not")
check(not leftover.holds(with_ink(paper, 50, 50), with_ink(paper, 200, 150), paper, [], orig=paper[:-1]), "a source picture of another size: does not")
for what, xs, y, w, h, want in (("a word 12 px left of them, in their row", (76, 96, 116), 50, 12, 20, False),
                                ("…right of them", (222, 242, 262), 50, 12, 20, False),
                                ("…its nearest letter 50 px away, large letters", (30, 70), 40, 30, 40, False),
                                ("…two rows further down", (76, 96, 116), 120, 12, 20, True),
                                ("…far away in their row", (290, 310, 330), 50, 12, 20, True),
                                ("one mark alone beside them", (126,), 50, 12, 20, True),
                                ("specks beside them", (90, 100, 110, 120, 130), 55, 2, 3, True),
                                ("a large black shape beside them", (20,), 30, 110, 60, True)):
    row = strokes(paper, xs, y=y, w=w, h=h)
    got = leftover.holds(with_ink(row, 150, 50), with_ink(row, 150, 200), row, [], orig=row)
    check(got == want, f"{what}: {'holds' if want else 'does not'} ({got})")
find = [{"box": [200, 45, 260, 75]}]
check(not leftover.holds(with_ink(paper, 50, 50), with_ink(paper, 200, 50), paper, find), "a piece where the new letters go: does not")
check(leftover.holds(with_ink(paper, 50, 50), with_ink(paper, 50, 100), paper, find), "a piece elsewhere: holds")
check(not leftover.holds(paper, paper[:-1], paper, []), "another page size: does not")
check(leftover.holds(paper, paper, paper, find), "the same picture: holds")
check(leftover.about(path("no such file"), "ko", "en", "r", {}, {}, {}) is None
      and leftover.stored_for(job, "001", None, path("out", "001.png")) is None, "no erased picture: nothing is said to hold")

# ------------------------------------------------------------------ made-up edits in a row: a kept answer = a fresh look
rng = random.Random(7)
letter(lines())
kept = looked = wrong = 0
WORDS = ("HI!", "WELL, HELLO!", "WHAT ARE YOU DOING HERE?", "MMMMMMMM WWWWWWWW MMMMMMMM", "NO.", "LET US GO NOW, FRIEND.")
now = lines()
for step in range(40):
    k = rng.randint(1, 6)
    what = rng.choice(("words", "scale", "box", "box", "auto"))
    if what == "words":
        now[k]["tr"] = rng.choice(WORDS)
    elif what == "scale":
        now[k]["scale"] = rng.choice((0.7, 1.0, 1.3))
    elif what == "box":
        x, y = rng.randint(420, 720), rng.randint(400, 500)   # (round the planted piece: over it, beside it, away)
        now[k]["box"] = [x, y, x + rng.randint(80, 240), y + rng.randint(30, 90)]
    else:
        now[k].pop("box", None)
    load, got, _ = letter(now)
    fresh = eyes.page_lines(np.asarray(Image.open(path("out", "001.png")).convert("RGB"))[:, :, ::-1])
    looked, kept = looked + load, kept + (not load)
    wrong += [list(f[:4]) for f in fresh] != [e["box"] for e in got["left"]]
check(wrong == 0 and kept >= 8 and looked >= 8, f"40 edits in a row: {kept} answers kept, {looked} looked at, {wrong} not what a fresh look says")


# ------------------------------------------------------------------ a reader of single crops (a Japanese source): never kept
class Crops:
    def __init__(self):
        self.asked = 0

    def __call__(self, crop):
        return ""


ts._left_reader = lambda name, models, beside=None: (loads.append(name), Crops())[1]
ts._layout_finder = lambda models: lambda picture: []
load, got, _ = letter(lines(u1={"tr": "ONE."}))
check(load and got["rev"] > 0 and got["left"] == [] and "of" not in stored(),
      f"boxes from the layout model: the answer is stored without what it was given for ({load}, {got}, {sorted(stored())})")
for tr in ("TWO.", "ONE."):
    rev = got["rev"]
    load, got, _ = letter(lines(u1={"tr": tr}))
    check(load and got["rev"] == rev + 1, f"…so a line's words changed: looked at again ({load}, {got})")
check.done()
