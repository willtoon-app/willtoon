# SPDX-License-Identifier: AGPL-3.0-only
"""worker/drawn_shape: a face that was taken for a balloon is none (its words stand at their own place, off the balloon map); a balloon
with a heart, a drop, dots or a line the reader missed stays one. Drawn test pictures only (PIL), no model.
Usage: <python> tests/test_worker_drawn_shape.py"""
import copy
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from transapp import leftover  # noqa: E402
from transapp.worker import drawn_shape as ds  # noqa: E402
from transapp.worker import paper_box as pb  # noqa: E402
from transapp.worker import qwen_merge  # noqa: E402

passed = failed = 0
W, H = 700, 640
SKIN, INK = (252, 228, 206), (20, 20, 20)
BOX = (180, 60, 520, 560)          # the shape
WORDS = (230, 150, 470, 184)       # its words


def check(ok, msg):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", msg)


def letters(d, box, ink=INK, step=26):
    x0, y0, x1, y1 = box
    for x in range(x0, x1 - 17, step):
        d.rectangle((x, y0 + 3, x + 18, y1 - 3), outline=ink, width=5)


def shape(draw, ground=SKIN, ink=INK, words=(WORDS,), oval=False):
    """-> (picture, layout, balloon map, letter mask): one shape with words, taken for a balloon; `draw` puts its drawing in."""
    im = Image.new("RGB", (W, H), (150, 180, 200))
    m = Image.new("L", (W, H), 0)
    for d, fill, line in ((ImageDraw.Draw(im), ground, ink), (ImageDraw.Draw(m), 1, 0)):
        d.ellipse(BOX, fill=fill, outline=line, width=5) if oval else d.rounded_rectangle(BOX, 130, fill=fill, outline=line, width=5)
    d = ImageDraw.Draw(im)
    draw(d)
    tl = np.zeros((H, W), np.int32)
    blocks = []
    for i, w in enumerate(words, 1):
        letters(d, w, ink)
        tl[w[1]:w[3], w[0]:w[2]] = i
        blocks.append({"id": i, "kind": "text", "bbox": [float(v) for v in w], "score": 1.0, "bubble": 0, "vertical": False, "src": "WORDS %d" % i})
    lay = {"page": "1", "w": W, "h": H, "src": "en", "panels": [], "blocks": blocks, "bubbles": [{"bbox": [float(v) for v in BOX], "score": 0.6}],
           "units": [{"id": 1, "blocks": [b["id"] for b in blocks], "bubble": 0, "kind": "text", "bbox": [float(v) for v in BOX], "caption": True,
                      "src": " ".join(b["src"] for b in blocks), "vertical": False, "low": False}]}
    return np.array(im), lay, np.array(m).astype(np.uint8), tl


def eyes(r, y=330, dx=75, ink=INK):
    return lambda d: [d.ellipse((350 + s * dx - r, y - r, 350 + s * dx + r, y + r), fill=ink) for s in (-1, 1)]


def big_eyes(d):
    for x in (275, 425):
        d.ellipse((x - 40, 270, x + 40, 370), fill=(255, 255, 255), outline=INK, width=4)
        d.ellipse((x - 20, 295, x + 20, 355), fill=(60, 110, 180))
    d.line((345, 340, 338, 366, 350, 366), fill=INK, width=3)
    d.arc((310, 400, 390, 450), 20, 160, fill=INK, width=5)


def closed(d):
    for x in (275, 425):
        d.arc((x - 32, 300, x + 32, 350), 20, 160, fill=INK, width=5)


def glasses(d):
    for x in (275, 425):
        d.ellipse((x - 50, 290, x + 50, 390), outline=INK, width=5)
        d.ellipse((x - 14, 326, x + 14, 354), fill=INK)
    d.line((325, 340, 375, 340), fill=INK, width=5)


def side(d):      # an eye in front, an ear behind
    d.ellipse((235, 300, 275, 350), fill=INK)
    d.arc((400, 290, 460, 380), 60, 330, fill=INK, width=5)


def askew(d):     # the same, the eye lower than the ear
    d.ellipse((235, 360, 275, 410), fill=INK)
    d.arc((400, 240, 460, 330), 60, 330, fill=INK, width=5)


def heart(x, y, r=16, ink=(220, 60, 90)):
    return lambda d: (d.ellipse((x - r, y - r, x, y), fill=ink), d.ellipse((x, y - r, x + r, y), fill=ink),
                      d.polygon(((x - r, y - r // 2), (x + r, y - r // 2), (x, y + r)), fill=ink))


# ---- faces: no balloon
for what, draw, kw in (("two dots for eyes", eyes(13), {}), ("large eyes, a nose, a mouth", big_eyes, {}), ("closed eyes", closed, {}), ("glasses", glasses, {}),
                       ("a side view: an eye and an ear", side, {}), ("a side view, the head held askew", askew, {}), ("dark skin, white words", eyes(15, ink=(250, 250, 250)), {"ground": (74, 46, 32), "ink": (250, 250, 250)}),
                       ("a white face", eyes(13), {"ground": (255, 255, 255)}), ("words on the chin", eyes(14, 230), {"words": ((230, 440, 470, 474),)})):
    im, lay, bl, tl = shape(draw, **kw)
    before = copy.deepcopy(lay), im.copy(), bl.copy(), tl.copy()
    new, lab, _tl, n = ds.take_back(lay, im, bl, tl)
    u, w = new["units"][0], (kw.get("words") or (WORDS,))[0]
    check(n == 1 and u["bubble"] is None and new["blocks"][0]["bubble"] is None and u["bbox"] == [float(v) for v in w] and not lab.any()
          and "caption" not in u and u.get("ground") == "plain" and new["bubbles"][0].get("drawn") is True, f"a face ({what}) is no balloon, its words stand at their place ({n}, {u})")
    check(lay == before[0] and (im == before[1]).all() and (bl == before[2]).all() and (tl == before[3]).all(), f"… ({what}) nothing it was given is changed")

# ---- balloons with something in them: they stay as they are
W2 = (250, 290, 450, 324)
for what, draw in (("plain", lambda d: None), ("a heart under the words", heart(350, 420)), ("a heart on each side of the words", lambda d: (heart(222, 307)(d), heart(478, 307)(d))),
                   ("a drop beside the words", lambda d: d.ellipse((470, 280, 490, 312), fill=(150, 200, 250), outline=INK, width=3)),
                   ("three dots under the words", lambda d: [d.ellipse((x - 7, 393, x + 7, 407), fill=INK) for x in (315, 350, 385)]),
                   ("a line of letters that was not read", lambda d: letters(d, (230, 350, 470, 384))),
                   ("a short word that was not read", lambda d: letters(d, (310, 350, 390, 384))),
                   ("the end of one row and the start of another far below it, not read", lambda d: (d.rectangle((455, 205, 463, 237), fill=INK), letters(d, (300, 470, 340, 504)))),
                   ("specks of old paper", lambda d: [d.point((230 + 7 * i, 200 + 11 * (i % 9)), fill=INK) for i in range(34)]),
                   ("a small face beside the words' end", lambda d: (d.ellipse((330, 380, 370, 420), outline=INK, width=3), d.point((343, 395), fill=INK), d.point((357, 395), fill=INK)))):
    im, lay, bl, tl = shape(draw, ground=(255, 255, 255), oval=True, words=(W2,))
    new, lab, _tl, n = ds.take_back(lay, im, bl, tl)
    check(n == 0 and new is lay and lab is bl, f"a balloon with {what} stays a balloon")

# ---- words at two places of a face are two pieces, two lines one under the other are one
im, lay, bl, tl = shape(eyes(13, 300), words=(WORDS, (230, 420, 470, 454)))
new, lab, _tl, n = ds.take_back(lay, im, bl, tl)
check(n == 1 and [(u["id"], u["blocks"], u["src"]) for u in new["units"]] == [(1, [1], "WORDS 1"), (2, [2], "WORDS 2")], f"words over and under the eyes: two pieces ({new['units']})")
im, lay, bl, tl = shape(eyes(13, 330), words=(WORDS, (230, 192, 470, 226)))
new, lab, _tl, n = ds.take_back(lay, im, bl, tl)
check(n == 1 and [(u["blocks"], u["src"], u["bbox"]) for u in new["units"]] == [([1, 2], "WORDS 1 WORDS 2", [230.0, 150.0, 470.0, 226.0])], f"two lines: one piece ({new['units']})")

# ---- the reader's box goes from the forehead to the mouth, its letter mask holds the eyes: the words are taken by their lines
def tall(draw, lines, box, ground=SKIN, oval=False, down=False):
    im, lay, bl, tl = shape(draw, ground=ground, oval=oval)
    im = Image.fromarray(im)
    d = ImageDraw.Draw(im)
    d.rectangle((WORDS[0] - 4, WORDS[1] - 4, WORDS[2] + 4, WORDS[3] + 4), fill=ground)
    for x0, y0, x1, y1 in lines:
        if down:
            for y in range(y0, y1 - 17, 26):
                d.rectangle((x0 + 3, y, x1 - 3, y + 18), outline=INK, width=5)
        else:
            letters(d, (x0, y0, x1, y1))
    tl[:] = 0
    tl[box[1]:box[3], box[0]:box[2]] = 1
    lay["blocks"][0].update(bbox=[float(v) for v in box], vertical=down)
    return np.array(im), lay, bl, tl


def about(a, b, by=10):
    return all(abs(x - y) <= by for x, y in zip(a, b))


face = lambda d: (eyes(13, 330)(d), d.arc((310, 400, 390, 450), 20, 160, fill=INK, width=5))      # noqa: E731
for what, lines, down, want in (("one line", (WORDS,), False, (230, 150, 457, 184)), ("two lines, the second short", (WORDS, (300, 192, 370, 226)), False, (230, 150, 457, 226)),
                                ("two columns", ((350, 90, 384, 270), (310, 90, 344, 200)), True, (310, 90, 384, 270))):
    im, lay, bl, tl = tall(face, lines, (222, 86, 478, 452), down=down)
    new, lab, tl2, n = ds.take_back(lay, im, bl, tl)
    b = new["blocks"][0]["bbox"]
    said = tl2 == 1
    check(n == 1 and not lab.any() and about(b, want) and new["units"][0]["bbox"] == b, f"{what}, the box down to the mouth: taken back, the box is the words' ({n}, {b})")
    check(n == 1 and not said[300:].any() and all(said[y0 + 5:y1 - 5, x0 + 5:x1 - 12].all() for x0, y0, x1, y1 in lines), f"… {what}: the letter mask keeps every letter and loses eyes and mouth")
    check((tl == 1).sum() == (452 - 86) * (478 - 222), "… (the mask it was given is not changed)")
im, lay, bl, tl = tall(face, ((183, 250, 420, 284),), (176, 240, 430, 452), oval=True)
new, lab, tl2, n = ds.take_back(lay, im, bl, tl)
check(n == 1 and new["blocks"][0]["bbox"][0] <= 190 and (tl2[255:280, 183:400] == 1).all() and not (tl2[316:] == 1).any(), f"a first letter that touches the outline stays a letter ({n}, {new['blocks'][0]['bbox']})")
for what, lines in (("three lines, the last of two letters", ((250, 200, 450, 234), (250, 242, 450, 276), (320, 284, 372, 318))), ("one short word", ((310, 290, 390, 324),))):
    im, lay, bl, tl = tall(lambda d: None, lines, (240, 180, 460, 440), ground=(255, 255, 255), oval=True)
    new, lab, tl2, n = ds.take_back(lay, im, bl, tl)
    check(n == 0 and new is lay and lab is bl and tl2 is tl, f"a balloon whose box is too large ({what}) stays as it is")

# ---- the box goes round the whole balloon and the map holds its outline: outside the box is outline only, its colour is not the paper's
# (the holes in the letters were marks then: three over each other the words, two far apart eyes; the balloon kept its old text, the new
# one stood tiny on it)
EDGE = (BOX[0] + 3, BOX[1] + 3, BOX[2] - 3, BOX[3] - 3)   # (the map: the paper and two pixels of its outline)


def framed(by, ground, ink, on_face=False):
    """Two lines of letters without holes, but for one of three holes in the first and one of one hole at each end of the second."""
    im, lay, bl, tl = shape(face if on_face else lambda d: None, ground=ground, ink=ink, oval=not on_face)
    im, m = Image.fromarray(im), Image.new("L", (W, H), 0)
    d, box = ImageDraw.Draw(im), [BOX[0] + by, BOX[1] + by, BOX[2] - by, BOX[3] - by]
    if not on_face:
        d.rectangle(WORDS, fill=ground)
        for y, holes in ((230, {4: 3}), (290, {0: 1, 8: 1})):
            for i in range(9):
                x = 218 + 30 * i
                d.rectangle((x, y, x + 21, y + 39), fill=ink) if i in holes else [d.rectangle(r, fill=ink) for r in ((x + 8, y, x + 13, y + 39), (x, y + 16, x + 21, y + 21))]
                for k in range(holes.get(i, 0)):
                    d.rectangle((x + 5, y + 4 + 12 * k, x + 16, y + 11 + 12 * k), fill=ground)
    e = ImageDraw.Draw(m)
    e.rounded_rectangle(BOX, 130, fill=1) if on_face else e.ellipse(EDGE, fill=1)
    tl[:] = 0
    tl[box[1]:box[3], box[0]:box[2]] = 1
    lay["blocks"][0]["bbox"] = [float(v) for v in box]
    return np.array(im), lay, np.array(m).astype(np.uint8), tl


for by in (4, 6, 8):
    for what, ground, ink in (("white, black outline", (255, 255, 255), INK), ("black, white outline", (28, 28, 34), (250, 250, 250)), ("yellow, black outline", (250, 226, 120), INK)):
        im, lay, bl, tl = framed(by, ground, ink)
        new, lab, tl2, n = ds.take_back(lay, im, bl, tl)
        check(n == 0 and new is lay and lab is bl and tl2 is tl, f"a balloon ({what}), its box {by} px inside its outline's edge: it stays one ({n}, {new['blocks'][0]['bbox']})")
    im, lay, bl, tl = framed(by, SKIN, INK, on_face=True)
    new, lab, tl2, n = ds.take_back(lay, im, bl, tl)
    check(n == 1 and not lab.any() and about(new["blocks"][0]["bbox"], (230, 150, 457, 184)), f"... a face, its box {by} px inside its outline's edge: still none, the box is the words' ({n}, {new['blocks'][0]['bbox']})")

# ---- the other balloons keep their numbers; nothing to judge gives back what it was given
im, lay, bl, tl = shape(eyes(13))
bl[600:630, 20:100] = 2
lay["bubbles"].append({"bbox": [20.0, 600.0, 100.0, 630.0], "score": 0.9})
lay["blocks"].append({"id": 2, "kind": "text", "bbox": [30.0, 605.0, 90.0, 625.0], "score": 1.0, "bubble": 1, "vertical": False, "src": "HI"})
lay["units"].append({"id": 2, "blocks": [2], "bubble": 1, "kind": "text", "bbox": [20.0, 600.0, 100.0, 630.0], "src": "HI", "vertical": False, "low": False})
new, lab, _tl, n = ds.take_back(lay, im, bl, tl)
check(n == 1 and set(np.unique(lab)) == {0, 2} and new["units"][1] is lay["units"][1] and new["blocks"][1] is lay["blocks"][1] and "drawn" not in new["bubbles"][1], "the balloon beside the face keeps its number")
check(ds.take_back(new, im, lab, tl)[3] == 0, "… and a second look finds nothing more")
for args in ((lay, None, bl, tl), (lay, im, None, tl), (lay, im, bl, None), (dict(lay, bubbles=[]), im, bl, tl)):
    check(ds.take_back(*args)[3] == 0, "a page without picture, map, mask or balloons is given back")
empty = dict(lay, blocks=[dict(b, bubble=None) for b in lay["blocks"]], units=[])
check(ds.take_back(empty, im, bl, tl)[3] == 0, "a balloon no words were read in is not judged")

# ---- a narrow balloon with one column that ends in dots ("……"), small dots between its letters and beside them: the dots are the longest line of
# marks alike, but the letters over them are words too; a dot between two of them and one beside them are no eyes
def column(reach, dots):
    """-> (picture, map, letter mask, the words' box): letters under each other, a dot between them, one beside each, dots at the end."""
    im, m = Image.new("RGB", (260, 420), (150, 180, 200)), Image.new("L", (260, 420), 0)
    for d, fill, line in ((ImageDraw.Draw(im), (255, 255, 255), INK), (ImageDraw.Draw(m), 1, 0)):
        d.ellipse((90, 20, 170, 400), fill=fill, outline=line, width=3)
    d = ImageDraw.Draw(im)
    for i in range(3):
        y = 90 + 48 * i
        d.rectangle((112, y, 142, y + 30), outline=INK, width=5)
        d.line((112, y + 15, 142, y + 15), fill=INK, width=4)
        d.ellipse((149, y + 12, 156, y + 19), fill=(220, 20, 30))
        if i < 2:
            d.ellipse((123, y + 36, 129, y + 42), fill=INK)
    for i in range(dots):
        d.ellipse((124, 226 + 11 * i, 130, 232 + 11 * i), fill=INK)
    box = [112.0 - reach, 90.0 - reach, 142.0 + reach, 226.0 + 11 * dots + reach]
    words = np.zeros((420, 260), bool)
    words[int(box[1]):int(box[3]), int(box[0]):int(box[2])] = True
    return np.array(im), np.array(m) > 0, words, [box]


for reach in (0, 6, 12, 18):
    for dots in (3, 5, 6):
        im_, m_, words_, box_ = column(reach, dots)
        got = ds.marks(im_, m_, words_, box_)
        check(ds.is_drawing(im_, m_, words_, box_) is None and got is not None and all(b[0] > 142 for b in got[0]),
              f"a column that ends in {dots} dots, dots beside its letters: a balloon, all its letters are words (the box {reach} px round them: {got})")

# ---- a balloon full of printed dots is not looked at (each mark is held against each other one); a look that fails leaves the page as it is
def dotted(step):
    return lambda d: [d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=INK) for y in range(80, 541, step) for x in range(200, 501, step)]


for step, much in ((16, False), (7, True)):
    im, lay, bl, tl = shape(lambda d: (dotted(step)(d), eyes(20, 330)(d)))
    lay["blocks"][0]["bbox"] = [190.0, 70.0, 510.0, 550.0]
    asked, by_lines = [], ds._by_lines
    ds._by_lines = lambda at, big, own, *a: asked.append(int(own.sum())) or by_lines(at, big, own, *a)
    try:
        got = ds.take_back(lay, im, bl, tl)
    finally:
        ds._by_lines = by_lines
    check((not asked) == much and (not much or got[0] is lay and got[3] == 0), f"dots every {step} px in the words' box: {'no look' if much else 'looked at'} ({asked}, {got[3]})")
said, emit, ds.emit = [], ds.emit, lambda **k: said.append(k)
im, lay, bl, tl = shape(eyes(13))
whole = ds.look(lay, im, bl, tl, "001")
is_drawing, ds.is_drawing = ds.is_drawing, lambda *a: 1 // 0
try:
    got = ds.look(lay, im, bl, tl, "001")
finally:
    ds.is_drawing, ds.emit = is_drawing, emit
check(whole[3:] == (1, None) and got[0] is lay and got[1] is bl and got[2] is tl and got[3:] == (0, "ZeroDivisionError") and said == [{"drawn_error": "ZeroDivisionError", "name": "001"}],
      f"a look that fails: the page as it was found, an event names the error ({got[3:]}, {said})")

# ---- the finder's words on a face the reader gave up: they are no balloon's; a stopped run's map is made whole again
f = [{"box": [float(v) for v in WORDS], "text": "RUN RUN", "score": 1.0}]
bare = dict(new, blocks=new["blocks"][1:], units=new["units"][1:])
got, tl2, _n = qwen_merge.merge_page(bare, f, im, lab, np.where(tl == 1, 0, tl), {})
check([b["bubble"] for b in got["blocks"] if b["src"] == "RUN RUN"] == [None], "words found on a face are not given to it")
old = dict(lay, blocks=lay["blocks"][1:], units=lay["units"][1:], bubbles=[dict(b) for b in lay["bubbles"]])
got, tl2, _n = qwen_merge.merge_page(old, f, im, bl, np.where(tl == 1, 0, tl), {})
check([b["bubble"] for b in got["blocks"] if b["src"] == "RUN RUN"] == [0], "(a face the reader had no words for is still a balloon when the finder's words come …")
got2, lab2, _tl, n = ds.take_back(got, im, bl, tl2)
check(n == 1 and [u["bubble"] for u in got2["units"] if u["src"] == "RUN RUN"] == [None], "… and is looked at then)")
back = pb.own_labels(lab2, old)
check((back == 1).any() and (back[bl == 2] == 2).all() and ds.take_back(got, im, back, tl2)[3] == 1, "a run stopped between map and layout: the shape is on the map again and is judged again")
check(pb.own_labels(lab2, got2) is lab2, "a finished page's map stays as it is")
check(leftover._kind([240, 155, 460, 180], "RUN RUN", "en", got2) == "text" and leftover._kind([240, 155, 460, 180], "RUN RUN", "en", got) == "bubble",
      "the check for words left over does not call the face a balloon")

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
