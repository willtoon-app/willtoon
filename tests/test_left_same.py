# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check looks at the erased page, before our own letters (transapp/leftover.py; typeset.check_left): no reader
can take our letters for the source's, what they cover is left out, and what was found serves every later lettering of the
same erased page without loading a reader. Real letterings of a made-up page; the readers are stand-ins: one sees a planted
piece of source text wherever it shows, one takes every letter it is shown for the source's.
Run: python tests/test_left_same.py"""
import contextlib
import io
import json
import os
import random
import shutil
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
    """Stands in for the reader: answers the planted piece when it shows on the picture it is given."""
    page = None                   # the erased page (what the planted piece looks like)
    broken = False
    given = None                  # the picture it was shown last

    def page_lines(self, bgr):
        if self.broken:
            raise RuntimeError("the reader fell over")
        self.given = np.asarray(bgr)[:, :, ::-1].copy()
        x0, y0, x1, y1 = MISSED
        a, b = self.given[y0:y1, x0:x1], self.page[y0:y1, x0:x1]
        dark = b.max(axis=2) < 128
        seen = dark.any() and (a == b).all(axis=2)[dark].mean() >= 0.9
        return [(x0, y0, x1, y1, "여기 남은 글", 0.98)] if seen else []


eyes = Eyes()
ts._left_reader = lambda name, models, beside=None: (loads.append(name), eyes)[1]


def path(*a):
    return os.path.join(job, *a)


def letter(units):
    """Letter the page with these lines -> (was the reader loaded, the answer, the events of the check)."""
    pagekit.write_trans(job, units)
    n, buf = len(loads), io.StringIO()
    with contextlib.redirect_stdout(buf):
        ts.typeset(job, [])
    evs = [e for e in (json.loads(x) for x in buf.getvalue().splitlines() if x.startswith("{")) if "left" in e]
    return len(loads) > n, leftover.read(job, "001"), evs


def boxes(got):
    return [e["box"] for e in got["left"]]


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
for where in ("src", "clean"):
    clean = Image.open(path(where, "001.png")).convert("RGB")
    d = ImageDraw.Draw(clean)
    for i in range(6):            # the planted piece: strokes as letters have them
        x = MISSED[0] + 4 + i * 26
        d.rectangle([x, 474, x + 4, 496], fill=(0, 0, 0))
        d.rectangle([x, 483, x + 16, 487], fill=(0, 0, 0))
    d.rectangle([20, 900, 60, 940], fill=(90, 90, 90))   # (something drawn, far from every line)
    clean.save(path(where, "001.png"))
eyes.page = np.asarray(clean)

base = {1: {"tr": "HELLO THERE, FRIEND!"}, 2: {"tr": "FINE, THANKS."}, 3: {"tr": "WHAT A LOVELY DAY."},
        4: {"tr": "OKAY."}, 5: {"tr": "SEE YOU."}, 6: {"tr": "BYE."}}


def lines(**kw):
    out = {k: dict(v) for k, v in base.items()}
    for k, v in kw.items():
        out[int(k[1:])].update(v)
    return out


# ------------------------------------------------------------------ the first lettering looks, at the erased page
load, got, evs = letter(lines())
check(load and got["rev"] == 1 and boxes(got) == [MISSED], f"the first lettering: looked at, the piece found ({got}, {evs})")
check(eyes.given.shape == eyes.page.shape and (eyes.given == eyes.page).all(), "…the reader was shown the page before our letters")
of = stored().get("of") or {}
check(set(of) == {"base", "asks", "pic"} and stored()["v"] == leftover.RULE and of["pic"] == leftover.file_sum(path("out", "001.png"))
      and of["base"] == leftover.file_sum(path("clean", "001.png")), f"…the answer says what it was given for ({sorted(of)})")
check(set(got) == {"rev", "left"}, f"…and an answer never carries it ({sorted(got)})")
pic1 = of.get("pic")

# ------------------------------------------------------------------ the next letterings of the same erased page do not
load, got, evs = letter(lines(u1={"tr": "WELL, HELLO!"}))
check(not load and got["rev"] == 2 and boxes(got) == [MISSED],
      f"a line's words changed: no reader loaded, the same pieces under the next rev ({load}, {got})")
check(evs == [{"left": 1, "page": "001", "rev": 2, "same": True}], f"…said so in the worker's line ({evs})")
check(stored()["of"]["pic"] == leftover.file_sum(path("out", "001.png")) != pic1, "…now about the new picture")
look, _ = LL.make({"spec": {"letter_height_px": 28, "lines": ["HELLO", "THERE"], "center": [250, 230], "fill": "#cc0000"}},
                  1000, 1400, "en", "HELLO THERE", "HELLO THERE", by="agent", now=1)
for what, kw in (("a smaller letter size", {"u1": {"tr": "WELL, HELLO!", "scale": 0.7}}),
                 ("a bigger one", {"u1": {"tr": "WELL, HELLO!", "scale": 1.4}}),
                 ("another font", {"u1": {"tr": "WELL, HELLO!", "font": "caps"}}),
                 ("the line set into a frame", {"u1": {"tr": "WELL, HELLO!", "box": [430, 300, 570, 440]}}),
                 ("the frame moved on", {"u1": {"tr": "WELL, HELLO!", "box": [430, 320, 570, 460]}}),
                 ("a line with its own lettering", {"u1": {"tr": "HELLO THERE", "look": look}}),
                 ("a line emptied", {"u1": {"tr": ""}}),
                 ("back to the first text (↶)", {})):
    load, got, _ = letter(lines(**kw))
    check(not load and boxes(got) == [MISSED], f"{what}: no reader loaded ({load}, {got})")
check(got["rev"] == 10 and leftover.file_sum(path("out", "001.png")) == pic1, f"…and every lettering counted ({got['rev']})")
load, got, _ = letter(lines())
check(not load and got["rev"] == 11, "nothing changed at all: the same")
Image.open(path("out", "001.png")).convert("L").convert("RGB").save(path("out", "001.png"), compress_level=1)
load, got, _ = letter(lines())
check(not load and boxes(got) == [MISSED], "another file in the lettered picture's place (a stop in the middle): what was found on the erased page still counts")
os.remove(path("out", "001.png"))
load, got, _ = letter(lines())
check(not load and boxes(got) == [MISSED], "no lettered picture: the same")

# ------------------------------------------------------------------ a page lettered beside its project (signs put in later)
home, job = job, job + "_beside"
shutil.copytree(home, job)
load, got, _ = letter(lines(u3={"tr": "A NEW SIGN", "scale": 1.2}))
check(not load and boxes(got) == [MISSED], f"the project's files in another folder, one line lettered anew: no reader loaded ({load}, {got})")
shutil.rmtree(job)
job = home

# ------------------------------------------------------------------ letters over the piece, and away again
COVER, _ = LL.make({"spec": {"letter_height_px": 44, "lines": ["MMMMMMM"], "center": [680, 485], "fill": "#cc0000",
                            "outline": {"color": "#ffffff", "width_px": 14}}}, 1000, 1400, "en", "MMMMMMM", "MMMMMMM", by="agent", now=1)
load, got, _ = letter(lines(u2={"tr": "MMMMMMM", "look": COVER}))
check(not load and got["left"] == [] and [e["box"] for e in stored()["under"]] == [MISSED],
      f"our letters and their outline cover the piece: nothing left to see, still known as covered ({load}, {got}, {stored().get('under')})")
load, got, _ = letter(lines(u1={"tr": "HI!"}, u2={"tr": "MMMMMMM", "look": COVER}))
check(not load and got["left"] == [] and len(stored()["under"]) == 1, "…another line changed: the same")
load, got, _ = letter(lines(u1={"tr": "HI!"}))
check(not load and boxes(got) == [MISSED] and stored()["under"] == [],
      f"the letters taken away again: the piece is back, no reader loaded ({load}, {got})")
load, got, _ = letter(lines(u2={"tr": "I I I I I I", "box": [590, 455, 770, 515]}))
check(not load and boxes(got) == [MISSED], f"plain letters over it, the original's between them: still named ({got})")

# ------------------------------------------------------------------ anything but the lettering: looked at
load, got, _ = letter(lines(u6={"keep": True}))
check(load, "a line kept as the original: looked at")
check(letter(lines())[0], "…and lettered again: looked at")
edit_json(path("layout", "001.json"), lambda o: o["units"][0].update(src="다른 글"))
check(letter(lines())[0], "a corrected source line: looked at")
edit_json(path("layout", "001.json"), lambda o: o["units"].append(dict(o["units"][0], id=9, bbox=[610, 560, 700, 590], bubble=None)))
check(letter(lines())[0], "an added box: looked at")
edit_json(path("layout", "001.json"), lambda o: o["units"].pop())
letter(lines())
edit_json(path("job.json"), lambda o: o["options"].update(sfx=False))
check(letter(lines())[0], "“Also translate sound effects” switched: looked at")
check(not letter(lines(u1={"tr": "HI!"}))[0], "(and the next words-only change: not)")
d.rectangle([20, 900, 60, 942], fill=(90, 90, 90))
clean.save(path("clean", "001.png"))
eyes.page = np.asarray(clean)
check(letter(lines())[0], "the page erased again with another result: looked at")

# ------------------------------------------------------------------ an answer that does not count
edit_json(leftover.path(job, "001"), lambda o: o.pop("of"))
check(letter(lines(u1={"tr": "HI!"}))[0], "an answer from before `of` existed: looked at once")
check(not letter(lines())[0], "…and not the next time")
for what, how in (("another rule (one about the finished page)", lambda o: o.update(v=leftover.RULE - 1)), ("no rule", lambda o: o.pop("v")),
                  ("a rule that is no number", lambda o: o.update(v="3"))):
    edit_json(leftover.path(job, "001"), how)
    check(boxes(leftover.read(job, "001")) == [MISSED], f"an answer of {what}, a source read as a whole page: it still reads")
    check(letter(lines(u1={"tr": "HI!"}))[0] and not letter(lines())[0], "…the next lettering looks at the page, once")
edit_json(leftover.path(job, "001"), lambda o: o.pop("under"))
check(letter(lines())[0], "an answer that does not say what is covered: looked at")
for key in ("left", "under"):
    edit_json(leftover.path(job, "001"), lambda o: o[key].append({"box": [1, 2], "text": "x"}))
    check(letter(lines())[0], f"a damaged piece in `{key}`: looked at")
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
check(load and got == {"rev": 0, "left": []}, "…and a cleared answer is never taken for one that counts")
eyes.broken = False
check(letter(lines())[0] and leftover.read(job, "001")["rev"] > 1, "…until a check has looked at the page")
check(leftover.about(path("no such file"), "ko", "en", "r", {}, {}, {}) is None and leftover.found_before(job, "001", None) is None,
      "no erased picture: nothing counts")

# ------------------------------------------------------------------ a translation that still holds the source's letters
load, got, _ = letter(lines(u4={"tr": "OKAY, 가자!"}))
words = [e for e in got["left"] if e["box"] != MISSED]
check(not load and boxes(got).count(MISSED) == 1 and [e["text"] for e in words] == ["OKAY, 가자!"] and words[0]["kind"] == "bubble",
      f"a word left in the translation: named by the line's text, no reader asked ({load}, {got})")
with open(path("out", "001_fit.json"), encoding="utf-8") as f:
    area = json.load(f)["4"]["area"]
check(words[0]["box"] == [int(round(v)) for v in area], f"…where its letters stand ({words[0]['box']}, {area})")
load, got, _ = letter(lines(u1={"tr": "HI!"}, u4={"tr": "OKAY, 가자!"}))
check(not load and len(got["left"]) == 2, f"…another line changed: named once, not twice ({got})")
load, got, _ = letter(lines(u4={"tr": "다른 말이다"}))
check(not load and len(got["left"]) == 2, f"the source's own language as the translation: named ({got})")
load, got, _ = letter(lines(u4={"tr": "다른 말이다", "keep": True}))
check(boxes(got) == [MISSED], f"…a kept line is not lettered: not named ({got})")
letter(lines())
load, got, _ = letter(lines(u1={"tr": "HI!"}))
check(not load and boxes(got) == [MISSED], f"…put right: gone ({got})")
EN = {"src": "en", "dst": "ko", "sfx": True}
one = {"units": [{"id": 1, "kind": "text", "bbox": [0, 0, 50, 50], "src": "I work for NASA now, okay?"}]}
for tr, want in (("이제 NASA에서 일해, 알겠지?", 0), ("I work for NASA now, okay?", 1), ("", 0)):
    got = leftover.untranslated(one, {"units": {"1": {"tr": tr}}}, EN, "en")
    check(len(got) == want, f"English to Korean, {tr or 'an empty line'!r}: {want} named ({got})")

# ------------------------------------------------------------------ uncovered() on its own
paper = np.full((300, 400, 3), 250, np.uint8)
grain = np.clip(paper.astype(int) + np.random.default_rng(1).integers(-9, 10, paper.shape), 0, 255).astype(np.uint8)
BOX = [50, 50, 170, 80]
piece = [{"box": BOX, "text": "여기", "score": 1.0}]


def with_ink(ground, x, y, w=120, h=30, step=8, thick=3, colour=0):
    a = ground.copy()
    for i in range(x, x + w - thick, step):
        a[y:y + h, i:i + thick] = colour
    return a


for name, ground in (("clean", paper), ("grainy", grain)):
    was = with_ink(ground, 50, 50)
    white = was.copy()
    white[40:90, 40:180] = 255
    for what, now, show in (("nothing over it", was, True), ("our letters elsewhere", with_ink(was, 200, 200), True),
                            ("our letters beside it", with_ink(was, 180, 50), True),
                            ("a few thin strokes across it", with_ink(was, 50, 50, step=30, thick=2, colour=(200, 0, 0)), True),
                            ("half of it under our paper", np.where(np.arange(400)[None, :, None] < 110, white, was), True),
                            ("all of it under our paper", white, False), ("…with our letters on it", with_ink(white, 60, 52, w=90, step=11), False)):
        a, b = leftover.uncovered(piece, was, now.astype(np.uint8))
        check((a, b) == ((piece, []) if show else ([], piece)), f"{name} paper, {what}: {'shows' if show else 'covered'} ({len(a)}, {len(b)})")
faint = with_ink(paper, 50, 50, colour=215)
check(leftover.uncovered(piece, faint, faint)[0] == piece, "a pale piece with nothing over it shows")
check(leftover.uncovered(piece, faint, white)[1] == piece, "…under our paper it does not")
check(leftover.uncovered(piece, paper, paper[:-1])[0] == piece, "pictures of two sizes: everything stays named")
check(leftover.uncovered([{"box": [390, 290, 900, 900], "text": "x"}], paper, paper)[0] != [], "a box past the page's edge: no fault")


# … the measure itself, said once more in full: what is cut to the page, measured once or not at all answers as this does
def in_full(a, b, box):
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    was, now = a[y0:y1, x0:x1].astype(np.int16), b[y0:y1, x0:x1].astype(np.int16)
    if not was.size:
        return None
    off = np.abs(was - np.median(was.reshape(-1, 3), axis=0)).max(axis=2)
    ink = off >= max(leftover.COVER_STEP, float(np.percentile(off, 99)) / 2)
    ink = ink if ink.any() else np.ones_like(ink)
    return float((np.abs(was - now).max(axis=2) > leftover.COVER_STEP)[ink].mean())


dice = np.random.default_rng(5)
was, n, seen = with_ink(grain, 50, 50), 0, set()
now = with_ink(was, 90, 40, w=200, h=60, step=11, colour=(200, 0, 0))
now[120:210, 240:340] = (200, 0, 0)
for k in range(60):
    some = []
    for _ in range(10):
        x, y, w, h = dice.integers(-60, 400), dice.integers(-60, 300), dice.integers(0, 90), dice.integers(0, 90)
        some.append([float(x) + 0.7, int(y), int(x + w), int(y + h) if k % 9 else 10 ** 6])
    some.append([250 + k, 130, 280 + k, 170])      # (wholly in the new patch)
    want, got = [in_full(was, now, b) for b in some], leftover._shares(was, now, some + some[:2])
    n += got != want + want[:2]
    seen |= {None if v is None else 0 if v == 0 else 1 if v == 1 else 0.5 for v in want}
check(n == 0 and seen == {None, 0, 0.5, 1}, f"660 boxes in, over and outside the page: each share as measured in full ({n} rows differ, {seen})")

# ------------------------------------------------------------------ a hand-made answer (a project file) cannot make it measure for minutes
letter(lines())
real, asked, W, H = leftover._changed, [], 1000, 1400


def counted(a, b, box):           # (counts the page's pixels each box takes; measures nothing)
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    asked.append(a[y0:y1, x0:x1, 0].size)
    return 0.0


def made(boxes):
    """The page's own answer with these boxes in it, as a project file can bring it."""
    row = [{"box": b, "text": "여기", "score": 1.0, "kind": "text"} for b in boxes]
    edit_json(leftover.path(job, "001"), lambda o: o.update(left=row[:len(row) // 2], under=row[len(row) // 2:]))


good = stored()
for what, bs, most in (("5,000 and 5,000 equal ones, each far bigger than the page", [[-10 ** 6, -10 ** 6, 10 ** 6, 10 ** 6]] * 10000, 1),
                       ("10,000 of the page's size, no two alike before they are cut to it", [[0, 0, W + i, H + 2 * i] for i in range(10000)], 1),
                       ("10,000 of nearly the page's size, no two alike", [[i % 100, i // 100, W, H] for i in range(10000)], 0)):
    made(bs)
    asked.clear()
    leftover._changed = counted
    load, got, evs = letter(lines(u1={"tr": "HI!"}))
    leftover._changed = real
    check(sum(asked) <= most * W * H and not load, f"an answer with {what}: {sum(asked) / (W * H):.1f} times the page measured, at most {most}")
    check(got["left"] == [] if not most else len(got["left"]) == 10000, f"…{'never checked' if not most else 'its pieces as they stand'} ({len(got['left'])}, {evs})")
    if not most and not got["left"]:
        check(got["rev"] == 0 and evs[0]["left"] == "failed" and "TooMuch" in evs[0]["why"], f"…said so in the worker's line ({evs})")
        load, got, _ = letter(lines(u1={"tr": "HI!"}))
        check(load and boxes(got) == [MISSED], f"…its next lettering looks at the page: the right piece again ({load}, {got})")
    leftover._write_json(leftover.path(job, "001"), good)
    letter(lines())
halves, leftover_median = [], np.median
np.median = lambda *a, **k: (halves.append(1), leftover_median(*a, **k))[1]
a, b = leftover.uncovered(piece * 50, was, was)
np.median = leftover_median
check(len(a) == 50 and not b and not halves, f"nothing changed under a box: it is not measured ({len(a)}, {len(halves)})")

# ------------------------------------------------------------------ made-up edits in a row: a kept answer = a fresh look
rng = random.Random(7)
wrong = shown = 0
WORDS = ("HI!", "WELL, HELLO!", "WHAT ARE YOU DOING HERE?", "MMMMMMMM WWWWWWWW MMMMMMMM", "NO.", "LET US GO NOW, 친구.")
now = lines()
letter(now)
for step in range(30):
    k = rng.randint(1, 6)
    what = rng.choice(("words", "scale", "box", "cover", "auto"))
    if what == "words":
        now[k]["tr"] = rng.choice(WORDS)
    elif what == "scale":
        now[k]["scale"] = rng.choice((0.7, 1.0, 1.3))
    elif what == "box":
        x, y = rng.randint(420, 720), rng.randint(400, 500)   # (round the planted piece: over it, beside it, away)
        now[k]["box"] = [x, y, x + rng.randint(80, 240), y + rng.randint(30, 90)]
    elif what == "cover":
        now[2] = {"tr": "MMMMMMM", "look": COVER}
    else:
        now[k] = {"tr": now[k]["tr"]}
    load, got, _ = letter(now)
    n = stored()
    os.remove(leftover.path(job, "001"))
    load2, fresh, _ = letter(now)
    wrong += load or not load2 or fresh["left"] != got["left"] or stored()["under"] != n["under"]
    shown += MISSED in boxes(got)
check(wrong == 0 and 0 < shown < 30, f"30 edits in a row: none looked at again, {wrong} not what a fresh look says (the piece showed {shown} times)")


# ------------------------------------------------------------------ a Japanese source: a reader that takes every letter for its own
class Crops:
    """Stands in for a reader of single crops: whatever letters it is shown, it answers kana."""
    def __call__(self, crops):
        return ["それでもあなたの" for _ in crops]


def finder(picture):
    """Every group of dark strokes on the picture, as boxes."""
    import cv2

    a = np.asarray(picture.convert("L"))
    a = (a < 60).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(a)
    small = np.zeros_like(a)
    for x, y, w, h, _px in st[1:]:
        if w < 60 and h < 60:      # (not a balloon's outline)
            small[y:y + h, x:x + w] = 1
    n, _, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(small, np.ones((25, 25), np.uint8)))
    return [([int(x), int(y), int(x + w), int(y + h)], 0.5, "text") for x, y, w, h, _px in st[1:]]


ts._left_reader = lambda name, models, beside=None: (loads.append(name), Crops())[1]
ts._layout_finder = lambda models: finder
FULL = {"ko": "이제 정말 집에 가야 해요.", "en": "I REALLY HAVE TO GO HOME."}
for dst in ("ko", "en"):
    edit_json(path("job.json"), lambda o: o["options"].update(src="ja", dst=dst, font=None))
    edit_json(path("layout", "001.json"), lambda o: o.update(src="ja"))
    said = {i: {"tr": FULL[dst]} for i in range(1, 7)}
    load, got, _ = letter(said)
    a = Image.open(path("out", "001.png"))
    check(len(finder(a)) >= 6, f"(ja → {dst}: that finder does find our letters on the finished page: {len(finder(a))})")
    check(load and len(got["left"]) == 1 and abs(got["left"][0]["box"][0] - MISSED[0]) < 30,
          f"ja → {dst}: only the piece of the original is named, none of our six lines ({got})")
    load, got, _ = letter({**said, 1: {"tr": FULL[dst][:5]}})
    check(not load and len(got["left"]) == 1, f"ja → {dst}: a line's words changed: no model loaded ({load}, {got})")

# ------------------------------------------------------------------ … its answers from the days of the finished page: not checked
good = leftover.read(job, "001")
OLD = {"rev": 40, "left": [{"box": [100, 100, 300, 160], "text": "それでもあなたの", "score": 1.0, "kind": "bubble"}, *good["left"]]}
NONE = {"rev": 0, "left": []}
for what, extra in (("as the first versions wrote it", {}), ("with what it was given for (the rule in there)", {"of": {"v": 2, "base": "x", "asks": "x", "pic": "x"}}),
                    ("of rule 2", {"v": 2}), ("with a rule that is no number", {"v": None})):
    leftover._write_json(leftover.path(job, "001"), {**OLD, **extra})
    check(leftover.read(job, "001") == NONE and leftover.summary(job, "001") == (0, 0) and leftover.count(job, "001") == 0
          and leftover.waits_for(job, "001") is None, f"an old answer {what}: never checked, no spot, no count, and no check asked for")
before = open(leftover.path(job, "001"), "rb").read()
leftover.read(job, "001")
check(open(leftover.path(job, "001"), "rb").read() == before, "…reading it changes nothing on disk")
load, got, _ = letter(said)
check(load and got["rev"] == 41 and got["left"] == good["left"], f"…the page lettered again: looked at, the real piece alone, the next rev ({load}, {got})")
ts.check_left(job, "001", {}, {}, {"src": "ja", "dst": "en"}, Image.open(path("out", "001.png")), Image.open(path("clean", "001.png")).convert("RGB"))
check("of" not in stored() and stored()["v"] == leftover.RULE and leftover.read(job, "001")["rev"] == 42 and leftover.read(job, "001")["left"],
      f"a page without any reading (missed whole): its answer has no `of`, but the rule, so its pieces are named ({leftover.read(job, '001')})")
edit_json(path("job.json"), lambda o: o["options"].update(src="ko"))
leftover._write_json(leftover.path(job, "001"), OLD)
check(leftover.read(job, "001") == OLD, "the same file in a project from Korean (read as a whole page): as it stands")
edit_json(path("job.json"), lambda o: o["options"].update(src="ja"))
letter(said)

# ------------------------------------------------------------------ a finder that answers empty balloons too
with open(path("layout", "001.json"), encoding="utf-8") as f:
    spots = [u["bbox"] for u in json.load(f)["units"]]
source, erased = (Image.open(path(w, "001.png")).convert("RGB") for w in ("src", "clean"))
was, now = np.asarray(source).copy(), np.asarray(erased)
for x0, y0, x1, y1 in spots:      # (the original's lines, as strokes; the page kit draws none)
    for x in range(int(x0), int(x1) - 6, 14):
        was[int(y0):int(y1), x:x + 5] = 0
Image.fromarray(was).save(path("src", "001.png"))
some = finder
ts._layout_finder = lambda models: lambda picture: some(picture) + [([int(v) for v in b], 0.06, "text") for b in spots]
leftover.clear(job, "001")
load, got, _ = letter(said)
check(load and len(got["left"]) == 1 and abs(got["left"][0]["box"][0] - MISSED[0]) < 30 and stored()["under"] == [],
      f"balloons the lines were cleared from, the reader reads words into them: only the piece that stands is named ({got})")
x0, y0, x1, y1 = (int(v) for v in spots[0])   # the last strokes of the first line left standing: the emptied balloon's surer box does not take them along
rest = now.copy()
rest[y0:y1, x1 - (x1 - x0) // 5:x1] = was[y0:y1, x1 - (x1 - x0) // 5:x1]
ts._layout_finder = lambda models: lambda picture: [([int(v) for v in spots[0]], 0.12, "text"), ([x1 - (x1 - x0) // 5, y0, x1, y1], 0.09, "text")]
got = ts._look({"src": "ja", "units": []}, {}, {"src": "ja", "dst": "en", "sfx": True}, Image.fromarray(rest), Image.fromarray(was))
check([e["box"] for e in got] == [[x1 - (x1 - x0) // 5, y0, x1, y1]], f"a rest in an emptied balloon that the finder answers too, and more surely: named ({got})")
half = now.copy()                 # the eraser left the lower half of the first line and two fifths of the second
(x0, y0, x1, y1), (a0, b0, a1, b1) = ([int(v) for v in b] for b in spots[:2])
half[(y0 + y1) // 2:y1, x0:x1] = was[(y0 + y1) // 2:y1, x0:x1]
half[b0:b1, a0:a0 + (a1 - a0) * 2 // 5] = was[b0:b1, a0:a0 + (a1 - a0) * 2 // 5]
pieces = [{"box": [int(v) for v in b], "text": "x", "score": 1.0} for b in spots]
check(leftover.standing(pieces, was, half) == pieces[:2], "half a line, two fifths of a line that stand: still pieces; the cleared ones are none")
check(leftover.standing(pieces, was, now) == [] and leftover.standing(pieces, was, was) == pieces, "all cleared: none; nothing cleared: all")
check(leftover.standing(pieces, was[:-1], now) == pieces, "two sizes: nothing can be compared, every piece stays")
check.done()
