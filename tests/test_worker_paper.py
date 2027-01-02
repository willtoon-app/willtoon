# SPDX-License-Identifier: AGPL-3.0-only
"""detect.paper_region / paper_bubbles: the closed region of plain paper around a text block the layout model gave no balloon
(Korean / English pages). Drawn test pictures only (PIL), no model. Usage: <python> tests/test_worker_paper.py"""
import contextlib
import io
import json
import os
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from transapp import langs  # noqa: E402
from transapp.worker import detect as dt  # noqa: E402

passed = failed = 0


def check(ok, msg):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", msg)


def page(bg=128):
    """A grey 'artwork' page with hatching (never plain paper)."""
    im = Image.new("L", (900, 700), bg)
    d = ImageDraw.Draw(im)
    for x in range(0, 900, 9):
        d.line((x, 0, x - 200, 700), fill=bg - 60, width=2)
    return im, d


def text_lines(d, box, fill=0, lines=4):
    """Fake lettering: rows of small dark blocks inside `box`."""
    x0, y0, x1, y1 = box
    rh = (y1 - y0) / lines
    for r in range(lines):
        y = y0 + r * rh + rh * 0.2
        x = x0 + 3
        while x < x1 - 12:
            d.rectangle((x, y, x + 9, y + rh * 0.55), fill=fill)
            x += 14


def region(im, box):
    return dt.paper_region(np.asarray(im), box)


# ---- a round balloon: the text box's corners poke through the outline
im, d = page()
d.ellipse((100, 100, 400, 300), fill=255, outline=0, width=4)
tb = [135, 125, 365, 275]
text_lines(d, tb)
r = region(im, tb)
check(r is not None, "round balloon found")
if r:
    m, (ox, oy), bb = r
    check(abs(bb[0] - 104) < 8 and abs(bb[2] - 396) < 8 and abs(bb[1] - 104) < 8 and abs(bb[3] - 296) < 8, f"its region = the balloon's inside ({bb})")
    full = np.zeros((700, 900), bool)
    full[oy:oy + m.shape[0], ox:ox + m.shape[1]] = m
    check(not full[98, 250] and not full[200, 98] and full[200, 250] and full[140, 250], "the outline and the artwork are outside, the letters inside")
    check(abs(full.sum() - np.pi * 146 * 96) < 0.08 * np.pi * 146 * 96, "about the ellipse's area (holes of the letters filled)")

# ---- a tight caption box
im, d = page()
d.rectangle((500, 80, 800, 200), fill=255, outline=0, width=3)
tb = [506, 86, 794, 194]
text_lines(d, tb)
r = region(im, tb)
check(r is not None and abs(r[2][0] - 503) < 6 and abs(r[2][3] - 197) < 6, f"tight caption box found ({r and r[2]})")

# ---- white letters in a black box
im, d = page()
d.rectangle((500, 300, 800, 400), fill=0, outline=255, width=3)
tb = [510, 310, 790, 390]
text_lines(d, tb, fill=255, lines=3)
check(region(im, tb) is not None, "dark box with light letters found")

# ---- lettering straight on the artwork / on an open white area: no box
im, d = page()
tb = [100, 400, 380, 520]
text_lines(d, tb)
check(region(im, tb) is None, "text on artwork: no region")
im2 = Image.new("L", (900, 700), 255)
d2 = ImageDraw.Draw(im2)
tb = [300, 300, 600, 400]
text_lines(d2, tb)
check(region(im2, tb) is None, "text on an open white page: no region (it reaches the window's edge)")

# ---- a balloon whose outline has a hairline gap still closes; a wide opening does not
im, d = page()
d.ellipse((100, 100, 400, 300), fill=255, outline=0, width=4)
d.line((250, 98, 252, 104), fill=255, width=2)
im.paste(255, (0, 0, 900, 90))   # open white above the balloon
tb = [150, 140, 350, 260]
text_lines(d, tb)
check(region(im, tb) is not None, "a hairline gap in the outline does not leak")
d.rectangle((200, 85, 300, 110), fill=255)
check(region(im, tb) is None, "a wide opening: no region")

# ---- paper_bubbles: two paragraphs of one caption box share the box; a balloon item is left alone
im, d = page()
d.rectangle((60, 60, 360, 400), fill=255, outline=0, width=3)
a, b = [70, 70, 350, 200], [70, 240, 350, 390]
text_lines(d, a)
text_lines(d, b)
d.ellipse((500, 100, 800, 300), fill=255, outline=0, width=4)
c = [540, 130, 760, 270]
text_lines(d, c)
items = [{"bbox": a, "bubble": None, "cls": "text"}, {"bbox": b, "bubble": None, "cls": "text"},
         {"bbox": c, "bubble": 0, "cls": "text"}, {"bbox": [500, 500, 700, 560], "bubble": None, "cls": "sfx"}]
found = dt.paper_bubbles(np.asarray(im), items)
check(len(found) == 1 and len(found[0]["texts"]) == 2 and found[0]["mask"].shape == (700, 900), "two paragraphs, one paper box")
check(all(t["bubble"] is None for t in items[:2]) and items[2]["bubble"] == 0, "paper_bubbles does not change the items (detect assigns)")

# ---- a line of lettering the text box missed (above it, next to the outline) belongs to the region too: no bay around it
im, d = page()
d.ellipse((100, 100, 420, 320), fill=255, outline=0, width=4)
text_lines(d, [215, 112, 305, 136], lines=1)   # the missed first line, 8 px under the outline
tb = [140, 150, 380, 290]
text_lines(d, tb)
r = region(im, tb)
check(r is not None, "balloon with a line outside the text box found")
if r:
    m, (ox, oy), bb = r
    full = np.zeros((700, 900), bool)
    full[oy:oy + m.shape[0], ox:ox + m.shape[1]] = m
    check(full[112:136, 215:305].mean() > 0.98, f"the missed line lies inside the region ({full[112:136, 215:305].mean():.2f} of it)")
    check(not full[100, 260] and abs(bb[1] - 104) < 8, "the outline above it stays outside")

# ---- joined balloons (two lobes, a text in each): one balloon per text; the caption box above stays one box
im, d = page()
d.ellipse((100, 80, 400, 280), fill=255, outline=0, width=4)
d.ellipse((240, 240, 560, 460), fill=255, outline=0, width=4)
d.ellipse((104, 84, 396, 276), fill=255)        # the outlines between the two lobes removed: one white shape
d.ellipse((244, 244, 556, 456), fill=255)
a, b = [150, 110, 350, 230], [300, 290, 500, 420]
text_lines(d, a)
text_lines(d, b)
found = dt.paper_bubbles(np.asarray(im), [{"bbox": a, "bubble": None, "cls": "text"}, {"bbox": b, "bubble": None, "cls": "text"}])
check(len(found) == 2 and all(len(f["texts"]) == 1 for f in found), f"joined balloons: two paper balloons ({len(found)})")
if len(found) == 2:
    fa = next(f for f in found if f["texts"][0]["bbox"] == a)
    fb = next(f for f in found if f["texts"][0]["bbox"] == b)
    check(not (fa["mask"] & fb["mask"]).any() and fa["mask"][170, 250] and fb["mask"][355, 400], "the two parts do not overlap; each holds its text")
    check(fa["bbox"][3] < 330 and fb["bbox"][1] > 200, f"each part's box = its lobe ({fa['bbox']}, {fb['bbox']})")

# ---- a balloon the layout model was not sure of (faint_balloons): it counts round a text without one, where the picture shows it
yy, xx = np.mgrid[:700, :900]
paint = np.stack([60 + 0.05 * xx, 80 + 0.08 * yy, 70 + 0.03 * (xx + yy)], 2) + 14 * np.sin(xx / 17.0)[..., None] * np.cos(yy / 23.0)[..., None]
oval = ((xx - 300) / 120) ** 2 + ((yy - 200) / 70) ** 2 <= 1
tail = (abs(xx - 300 - (yy - 260) * 0.3) < 6) & (yy > 250) & (yy < 330)
through = paint.copy()
through[oval | tail] = 0.45 * through[oval | tail] + 0.55 * np.array([170, 230, 170])


def faint(picture, mask, texts, bubbles=(), panels=()):
    ys, xs = np.nonzero(mask)
    bubbles, texts = list(bubbles), [dict(t) for t in texts]
    dt.faint_balloons(np.clip(picture, 0, 255).astype(np.uint8), texts, bubbles,
                      [{"cls": "bubble", "score": 0.34, "bbox": [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)], "mask": mask}], panels)
    return [t["bubble"] for t in texts], len(bubbles)


word = {"bbox": [225, 165, 375, 235], "bubble": None, "cls": "text"}
check(faint(through, oval | tail, [word]) == ([0], 1), "a see-through balloon with its tail round a text without one: its balloon")
check(faint(paint, oval | tail, [word]) == ([None], 0), "the same find where the picture shows no balloon: none")
half = paint.copy()
half[oval & (xx < 300)] += 90
check(faint(half, oval, [word]) == ([None], 0), "an edge along half of it only: none")
check(faint(through, oval | tail, [dict(word, bubble=0)], [{"bbox": [0, 0, 9, 9], "mask": None}]) == ([0], 1), "a text that has its balloon keeps it")
check(faint(through, oval | tail, [dict(word, cls="sfx")]) == ([None], 0), "a sound effect gets none")
check(faint(through, oval | tail, [dict(word, bbox=[225, 165, 520, 235])]) == ([None], 0), "a text that stands out of it: none")
check(faint(through, oval | tail, [dict(word, bbox=[280, 190, 320, 205])]) == ([None], 0), "a balloon far too large for its text: none")
check(faint(through, oval | tail, [word], [{"bbox": [300, 100, 500, 300], "mask": (xx > 330) & (xx < 500) & (abs(yy - 200) < 90)}]) == ([None], 1),
      "one that lies over another balloon: none")

check(faint(through, oval, [word], panels=[[182, 132, 418, 268]]) == ([None], 0), "one that is a panel of the page: none")
check(faint(through, oval, [word], panels=[[0, 0, 900, 700]]) == ([0], 1), "one inside a panel: its balloon")
check(faint(through, oval, [word], [{"bbox": [0, 0, 9, 9], "mask": None}] * 250) == ([None], 250), "no more balloons than the map holds")

# ---- two balloons the layout model found as one (joined_lobes, split_joined)
up, low = ((xx - 300) / 125) ** 2 + ((yy - 200) / 75) ** 2 <= 1, ((xx - 390) / 85) ** 2 + ((yy - 300) / 50) ** 2 <= 1


def lobes(mask, boxes, **more):
    ys, xs = np.nonzero(mask)
    texts = [{"bbox": b, "bubble": 0, "cls": "text"} for b in boxes]
    bubbles = [dict({"cls": "bubble", "score": 0.97, "bbox": [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)], "mask": mask}, **more)]
    dt.split_joined(texts, bubbles)
    return [t["bubble"] for t in texts], bubbles


a, b = [220, 180, 380, 210], [350, 290, 430, 312]
on, two = lobes(up | low, [a, b])
check(on == [0, 1] and len(two) == 2, f"a joined pair with a text in each: two balloons ({on})")
if len(two) == 2:
    check(not (two[0]["mask"] & two[1]["mask"]).any() and ((two[0]["mask"] | two[1]["mask"]) == (up | low)).all(), "the two parts share nothing and are the whole map")
    check(two[0]["mask"][195, 300] and two[1]["mask"][301, 390] and two[0]["bbox"][3] < 285 and two[1]["bbox"][1] > 240, f"each part is its lobe ({two[0]['bbox']}, {two[1]['bbox']})")
    check(two[0]["pair"] == 1 and two[1]["pair"] == 0, "each knows the other half")
check(lobes(up | low, [a])[0] == [0], "one text in a joined pair: one balloon")
check(lobes(up | low, [a, [300, 212, 380, 236]])[0] == [0, 0], "both texts in one lobe: one balloon")
check(lobes(up | low, [a, [340, 236, 420, 312]])[0] == [0, 0], "a text over the neck: one balloon")
check(lobes(up, [a, [260, 225, 340, 250]])[0] == [0, 0], "an oval with two texts: one balloon")
cloud = np.zeros((700, 900), bool)
for i in range(12):
    cloud |= (xx - 300 - 120 * np.cos(i * np.pi / 6)) ** 2 + (yy - 220 - 75 * np.sin(i * np.pi / 6)) ** 2 <= 42 ** 2
cloud |= ((xx - 300) / 125) ** 2 + ((yy - 220) / 80) ** 2 <= 1
check(lobes(cloud, [[230, 160, 370, 185], [230, 250, 370, 275]])[0] == [0, 0], "a cloud with two texts: one balloon")

# ---- …by the letters' size and ink: columns side by side are no line as thick as all of them, a box's empty corner is no text
up, low = ((xx - 260) / 130) ** 2 + ((yy - 220) / 110) ** 2 <= 1, ((xx - 440) / 85) ** 2 + ((yy - 390) / 85) ** 2 <= 1
pair_map = up | low | ((abs((xx - 260) * 170 - (yy - 220) * 180) < 30 * 247) & (xx > 260) & (xx < 440) & (yy > 220) & (yy < 390))


def columns(at, size=24, left_out=()):
    """The pair on paper with columns of letters: at = [(x0, y0, columns, rows)] -> picture, the texts' boxes."""
    im = np.full((700, 900, 3), 120, np.uint8)
    im[pair_map] = 250
    boxes = []
    for x0, y0, n, m in at:
        for i in range(n):
            for j in range(m):
                if (i, j) not in left_out:
                    im[y0 + j * size + 3:y0 + (j + 1) * size - 3, x0 + i * size + 3:x0 + (i + 1) * size - 3] = 20
        boxes.append([x0, y0, x0 + n * size, y0 + m * size])
    return im, boxes


im, two = columns([(190, 150, 6, 6), (404, 354, 3, 3)])
check(dt.joined_lobes(pair_map, two) is None, "columns by their boxes alone: as far apart as the box is wide is asked, no cut")
got = dt.joined_lobes(pair_map, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][0][220, 260] and got[0][1][390, 440], "columns by the letters' size: two balloons")
im, two = columns([(190, 150, 7, 7), (404, 354, 3, 3)], left_out={(6, 6), (6, 5), (5, 6), (6, 4), (4, 6), (5, 5)})
got = dt.joined_lobes(pair_map, two, [24, 24], im)
check(got is not None and got[1] == [0, 1], "a box whose empty corner reaches the neck: two balloons")
im, two = columns([(190, 150, 6, 6), (320, 280, 3, 3)])
check(dt.joined_lobes(pair_map, two, [24, 24], im) is None, "letters on the neck: one balloon")
im, two = columns([(190, 150, 3, 5), (266, 150, 3, 5)])
check(dt.joined_lobes(pair_map, two, [24, 24], im) is None, "two texts in one lobe: one balloon")

# ---- …and two that do not even touch on the map (a spiky shout beside another balloon): each of the two shapes with a text of its own is a balloon
turn, away = np.arctan2(yy - 430, xx - 520), np.hypot(xx - 520, yy - 430)
star = away <= 62 + 26 * np.abs(((turn * 9 / np.pi) % 2) - 1)
flat = ((xx - 260) / 170) ** 2 + ((yy - 220) / 90) ** 2 <= 1
crumb = (abs(xx - 470) <= 4) & (abs(yy - 340) <= 4)
pair_map = flat | star | crumb
im, two = columns([(160, 190, 8, 2), (484, 418, 3, 1)])
got = dt.joined_lobes(pair_map, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and (got[0][0] & flat).sum() == flat.sum() and (got[0][1] & star).sum() == star.sum(), "two separate shapes, a text in each: two balloons")
if got is not None:
    check(not (got[0][0] & got[0][1]).any() and ((got[0][0] | got[0][1]) == pair_map).all() and got[0][1][340, 470], "they share nothing and are the whole map, a crumb goes with the nearer one")
got = dt.joined_lobes(pair_map, two[::-1], [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][0][430, 520], "the texts the other way round: the first text's shape is the first")
check(lobes(pair_map, two)[0] == [0, 1], "the reader's own texts in two separate shapes: two balloons")
im, one = columns([(160, 160, 8, 2), (160, 232, 8, 2)])
check(dt.joined_lobes(pair_map, one, [24, 24], im) is None, "both texts in one of the shapes: one balloon")
slit = flat & (abs(yy - 220) > 3)
im, one = columns([(160, 160, 8, 2), (160, 226, 8, 2)])
check(dt.joined_lobes(slit, one, [24, 24], im) is None, "a line drawn across a balloon between the lines of one text: one balloon")
im, one = columns([(160, 190, 8, 2), (400, 210, 6, 10)])
check(dt.joined_lobes(pair_map, one, [24, 24], im) is None, "a text that lies on both shapes, or mostly beside them: one balloon")

# ---- …and a chain: three balloons on thin bridges, a tail at the last one (the words of all three stood tiny in the middle one)
def oval(cx, cy, w, h):
    return ((xx - cx) / w) ** 2 + ((yy - cy) / h) ** 2 <= 1


def bar(ax, ay, bx, by, thick):
    n = float(np.hypot(bx - ax, by - ay))
    t = ((xx - ax) * (bx - ax) + (yy - ay) * (by - ay)) / n
    return (abs((xx - ax) * (by - ay) - (yy - ay) * (bx - ax)) / n <= thick / 2) & (t >= 0) & (t <= n)


tops = oval(300, 120, 150, 70), oval(420, 330, 170, 75), oval(300, 560, 140, 70)
chain = tops[0] | tops[1] | tops[2] | bar(330, 170, 390, 280, 18) | bar(400, 390, 340, 510, 18) | bar(400, 590, 560, 660, 14)
pair_map = chain
im, three = columns([(216, 96, 7, 2), (324, 306, 8, 2), (228, 536, 6, 2)])
got = dt.joined_lobes(chain, three, [24, 24, 24], im)
check(got is not None and len(got[0]) == 3 and got[1] == [0, 1, 2], f"a chain of three: three balloons ({got and got[1]})")
if got is not None:
    check(all((m & t).sum() >= 0.99 * t.sum() for m, t in zip(got[0], tops)) and (sum(m.astype(int) for m in got[0]) == chain).all(), "each part is its balloon, together they are the whole map, bridges and tail too")
    check(got[0][2][655, 550], "the tail goes with its balloon")
on, all3 = [], []
bubbles = [{"cls": "bubble", "score": 0.97, "bbox": [150.0, 50.0, 591.0, 662.0], "mask": chain}]
texts = [{"bbox": b, "bubble": 0, "cls": "text"} for b in three]
dt.split_joined(texts, bubbles, im, [24, 24, 24])
check([t["bubble"] for t in texts] == [0, 1, 2] and [b["chain"] for b in bubbles] == [[1, 2], [0, 2], [0, 1]] and [b["pair"] for b in bubbles] == [1, 0, 0], f"each of a chain knows the others ({[b.get('chain') for b in bubbles]})")
got = dt.joined_lobes(chain, three[:2], [24, 24], im)
check(got is not None and got[1] == [0, 1] and (got[0][1] & tops[2]).sum() == tops[2].sum(), "a chain with words in two of its balloons: two parts, the empty one goes with the nearer")
# (… the layout model saw them as one, and one of them badly: its map has bites, its words stood tiny in what was left)
bites = oval(530, 345, 38, 34) | oval(440, 398, 50, 26)
ragged = chain & ~(bites & tops[1])
sheet = np.where(chain[..., None], np.uint8(250), np.uint8(110)) * np.ones(3, np.uint8)
part = dt.filled_up(sheet, ragged & tops[1], ~ragged)
check((part & tops[1]).sum() >= 0.97 * tops[1].sum() and not (part & ~chain).any(), f"a ragged map is filled up to its own paper ({(part & tops[1]).sum() / tops[1].sum():.3f} of the balloon, {(part & ~chain).sum()} px past it)")
words = sheet.copy()
words[334:358, 520:536] = 12   # (a letter in the bite)
part = dt.filled_up(words, ragged & tops[1], ~ragged)
check(part[346, 528] and (part & tops[1]).sum() >= 0.97 * tops[1].sum(), "... with the letters that stand in the bite")
head = sheet.copy()
head[oval(470, 330, 26, 30)] = 12   # (a drawing in the balloon, its map left it out)
part = dt.filled_up(head, ragged & tops[1] & ~oval(470, 330, 28, 32), ~ragged | oval(470, 330, 28, 32))
check(not part[330, 470] and part[346, 528], "... a drawing in the balloon stays out")
part = dt.filled_up(sheet, ragged & tops[1], ~(ragged | oval(530, 345, 38, 34)))
check(not (part & oval(530, 345, 38, 34) & ~ragged).any(), "... never over another balloon's map")
end = chain & tops[1] & (xx < 520)   # (all of the balloon's end is missing: nothing tells it from open white)
part = dt.filled_up(sheet, end, ~chain | tops[1] & ~end)
check(not (part & ~chain).any(), "a map without its balloon's whole end: nothing past the balloon is taken for it")
gutter = sheet.copy()
gutter[(yy > 330) & (yy < 380) & ~chain] = 250   # (the white between two panels runs up to the balloon, which has no outline)
part = dt.filled_up(gutter, chain & (yy > 285) & (yy < 520), ~chain)
check((part & ~chain).sum() < 0.04 * tops[1].sum(), f"a balloon with its bridges on the white between two panels: its map does not run into it ({(part & ~chain).sum()} px)")
check(dt.filled_up(sheet, tops[1], ~chain) is tops[1] and dt.filled_up(None, ragged, ~ragged) is ragged, "a whole map stays as it is")
# (a balloon more on the same chain, and the layout model has only specks of it: the map of the one below ran over the bridge and over its words)
specks = (oval(250, 158, 9, 5) | oval(372, 160, 12, 5) | oval(400, 146, 5, 9) | bar(345, 196, 352, 208, 12)) & chain
seen = (chain & (yy > 262)) | specks
im, three = columns([(216, 96, 7, 2), (324, 306, 8, 2), (228, 536, 6, 2)])
white = np.where(chain[..., None], np.where(im < 60, im, np.uint8(250)), np.uint8(110))
middle = seen & (yy < 450)
loose = dt.filled_up(white, middle, ~seen)
part = dt.filled_up(white, middle, ~seen, three[1:2], three[:1])
x0, y0, x1, y1 = (int(v) for v in three[0])
check((loose & ~seen & tops[0]).sum() > 800, f"(without the other words' place it runs into the third balloon: {(loose & ~seen & tops[0]).sum()} px)")
check(not (part & ~seen)[y0:y1, x0:x1].any() and (part & ~seen & tops[0]).sum() < 40, f"a third balloon on the chain, of which the model has specks only: the map ends halfway to its words ({(part & ~seen & tops[0]).sum()} px in it)")
check((part & tops[1]).sum() >= 0.99 * tops[1].sum(), "... and is whole in its own balloon")
part = dt.filled_up(sheet, ragged & tops[1], ~ragged, three[1:2], [three[0], three[2]])
edge = dt.filled_up(sheet[:420, :594], (ragged & tops[1])[:420, :594], ~ragged[:420, :594], three[1:2], [three[0], three[2]])
check(np.array_equal(edge, part[:420, :594]), "... at the page's edge too")
check((part & tops[1]).sum() >= 0.97 * tops[1].sum(), f"... its own bites are filled all the same ({(part & tops[1]).sum() / tops[1].sum():.3f})")
check(np.array_equal(dt.filled_up(sheet, ragged & tops[1], ~ragged, three[1:2], []), dt.filled_up(sheet, ragged & tops[1], ~ragged)), "... no other words on the page: as before")
# (a bite at the side of a roomy balloon, close beside it a balloon the map has, full of words: the bite is nearer to those, and is filled all the same)
py, px = np.mgrid[:500, :900]
roomy, full_one = ((px - 230) / 200) ** 2 + ((py - 250) / 150) ** 2 <= 1, (px >= 442) & (px < 702) & (py > 150) & (py < 350)
bite = roomy & (px > 340) & (py > 210) & (py < 290)
pair_im = np.repeat(np.where(roomy | full_one, np.uint8(250), np.uint8(110))[..., None], 3, axis=2)
part = dt.filled_up(pair_im, roomy & ~bite, ~((roomy & ~bite) | full_one), [[170, 220, 290, 280]], [[450, 170, 692, 330]])
check(not (bite & ~part).any() and not (part & ~roomy).any(), f"a bite close to the words of a balloon the map has is filled ({int((bite & ~part).sum())} of {int(bite.sum())} px open)")
import tracemalloc  # noqa: E402
py, px = np.mgrid[:1200, :1200]
large = ((px - 600) / 450) ** 2 + ((py - 600) / 450) ** 2 <= 1
part = large & ~((px > 800) & (abs(py - 600) < 90))
words = [[4.0 + 3 * (i % 5), 12.0 * i, 90.0, 12.0 * i + 10] for i in range(90)]
tracemalloc.start()
got = dt.filled_up(np.repeat(np.where(large, np.uint8(250), np.uint8(110))[..., None], 3, axis=2), part, ~part, [[540, 560, 660, 640]], words)
most = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
check((large & ~got).sum() == 0 and most < 6e8, f"a large balloon on a page with 90 other texts: little memory ({most / 1e6:.0f} MB)")
bubbles = [{"cls": "bubble", "score": 0.97, "bbox": [150.0, 150.0, 591.0, 662.0], "mask": seen}]
texts = [{"bbox": b, "bubble": k, "cls": "text"} for b, k in zip(three, (None, 0, 0))]
dt.split_joined(texts, bubbles, white, [24, 24, 24])
check(len(bubbles) == 2 and [t["bubble"] for t in texts] == [None, 0, 1] and not any((b["mask"] & ~seen)[y0:y1, x0:x1].any() or (b["mask"] & ~seen & tops[0]).sum() >= 40 for b in bubbles),
      f"the reader's texts: the two are cut apart, the third keeps its place ({[int((b['mask'] & ~seen & tops[0]).sum()) for b in bubbles]} px)")
rng = np.random.default_rng(7)
noise = rng.integers(0, 256, sheet.shape, np.uint8)
check(np.array_equal(dt.filled_up(noise, ragged & tops[1], ~ragged), ragged & tops[1]), "a map without a paper of one colour stays as it is")
wide = oval(300, 200, 125, 75) | oval(400, 310, 90, 52) | bar(430, 340, 560, 470, 16)
pair_map = wide
im, two = columns([(228, 170, 6, 2), (352, 298, 4, 1)])
got = dt.joined_lobes(wide, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][1][460, 550] and got[0][0][200, 250] and got[0][1][320, 420], "a pair joined at a broad neck, a long tail at one: two balloons, the tail with its own")
waist = oval(300, 250, 170, 110) & ~(oval(300, 120, 30, 45) | oval(300, 380, 30, 45))
pair_map = waist
im, two = columns([(190, 190, 9, 2), (190, 262, 9, 2)])
check(dt.joined_lobes(waist, two, [24, 24], im) is None, "a balloon the drawing pokes into from above and below, two texts over its middle: one balloon")


# ---- …a shout with its spikes, grown together with a balloon (neither is a smooth shape for the rule of two ovals)
def star(cx, cy, w, h, n=13, deep=0.22):
    a = np.arctan2((yy - cy) / h, (xx - cx) / w)
    return np.hypot((xx - cx) / w, (yy - cy) / h) <= 1 - deep * (0.5 + 0.5 * np.cos(n * a))


shout = star(230, 130, 110, 80) | oval(340, 290, 170, 105)
pair_map = shout
im, two = columns([(182, 106, 4, 2), (240, 250, 8, 4)])
got = dt.joined_lobes(shout, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][0][130, 230] and got[0][1][300, 340], "a spiky shout grown together with a balloon: two balloons")
alone = star(300, 300, 150, 190, 17)
pair_map = alone
im, two = columns([(228, 190, 6, 3), (228, 330, 6, 3)])
check(dt.joined_lobes(alone, two, [24, 24], im) is None, "one spiky balloon with two paragraphs: one balloon")
# (… whatever its spikes, and a cloud's bows: two of its many notches lie at the gap between the paragraphs in any case)
cut = []
im, two = columns([(228, 210, 6, 2), (228, 340, 6, 2)])
for n in range(7, 22, 2):
    for deep in (0.14, 0.2, 0.28):
        one = star(300, 300, 170, 150, n, deep)
        if dt.joined_lobes(one, two, [24, 24], im) is not None:
            cut.append(("spikes", n, deep))
for n in range(7, 15):
    one = oval(300, 300, 150, 130)
    for a in np.linspace(0, 2 * np.pi, n, endpoint=False):
        one = one | oval(int(300 + 142 * np.cos(a)), int(300 + 122 * np.sin(a)), 42, 42)
    if dt.joined_lobes(one, two, [24, 24], im) is not None:
        cut.append(("bows", n))
check(not cut, f"spiky balloons and clouds of many shapes with two paragraphs: one balloon each (cut: {cut})")
# (… a neck nearly as broad as the smaller balloon, between two deep notches; a small balloon on a large one)
broad = oval(280, 190, 130, 70) | oval(310, 330, 175, 85)
pair_map = broad
im, two = columns([(216, 166, 6, 2), (222, 296, 8, 2)])
got = dt.joined_lobes(broad, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][0][150, 280] and got[0][1][380, 310], "a broad neck between two deep notches: two balloons")
bump = oval(200, 130, 60, 40) | oval(320, 300, 190, 140) | (abs(xx - 200) < 52) & (yy > 130) & (yy < 215)
pair_map = bump
im, two = columns([(168, 116, 3, 1), (210, 248, 9, 4)])
got = dt.joined_lobes(bump, two, [24, 24], im)
check(got is not None and got[1] == [0, 1] and got[0][0][120, 200] and got[0][1][330, 320], "a small balloon on a large one, hardly wider than its neck: two balloons")
dent = oval(300, 300, 200, 140) & ~(oval(84, 300, 24, 30) | oval(516, 300, 24, 30))
pair_map = dent
im, two = columns([(180, 210, 10, 2), (180, 330, 10, 2)])
check(dt.joined_lobes(dent, two, [24, 24], im) is None, "one balloon with a small dent at each side, two paragraphs: one balloon")
# (… the neck is slanted: the cut goes through it, not on through the balloon beside it)
slant = oval(290, 190, 170, 75) | oval(330, 420, 130, 60) | (abs(xx - 395) < 22) & (yy > 220) & (yy < 400)
pair_map = slant
im, two = columns([(206, 166, 7, 2), (246, 398, 7, 2)])
got = dt.joined_lobes(slant, two, [24, 24], im)
check(got is not None and (got[0][0] & oval(290, 190, 168, 73)).sum() >= 0.99 * oval(290, 190, 168, 73).sum() and (got[0][1] & oval(330, 420, 128, 58)).sum() >= 0.99 * oval(330, 420, 128, 58).sum(),
      f"a neck at one side of two balloons: each keeps the whole of its own ({got and [round(float((m & t).sum() / t.sum()), 3) for m, t in zip(got[0], (oval(290, 190, 168, 73), oval(330, 420, 128, 58)))]})")
short = oval(290, 190, 170, 75) | oval(330, 339, 130, 60) | (abs(xx - 330) < 13) & (yy > 220) & (yy < 330)
pair_map = short
im, two = columns([(254, 176, 3, 1), (290, 330, 4, 1)])
got = dt._neck(short, two, [24, 24], im)
own = [round(float((m & t).sum() / t.sum()), 3) for m, t in zip(got[0], (oval(290, 190, 168, 73), oval(330, 339, 128, 58)))] if got else None
check(own is not None and min(own) >= 0.99, f"... cut from notch to notch: through the neck only ({own})")
# (… the finder's boxes reach past the balloons on both sides)
far = [[b[0] - 60, b[1] - 20, b[2] + 160, b[3] + 20] for b in three]
pair_map = chain
im, _b = columns([(216, 96, 7, 2), (324, 306, 8, 2), (228, 536, 6, 2)])
got = dt.joined_lobes(chain, far, [24, 24, 24], im)
check(got is not None and len(got[0]) == 3 and got[1] == [0, 1, 2], "boxes much wider than their words: the letters count")

# ---- a small text in the corner of a big white panel is not a box (lettering on open paper inside a frame)
im, d = page()
d.rectangle((50, 50, 650, 650), fill=255, outline=0, width=4)
tb = [80, 80, 300, 180]
text_lines(d, tb)
r = region(im, tb)
found = dt.paper_bubbles(np.asarray(im), [{"bbox": tb, "bubble": None, "cls": "text"}])
check(found == [], f"text in a corner of a big white panel: not a box (region {'found' if r else 'none'})")

# ---- a Japanese project's look at the page language (worker/lang_look.py) counts them all the same; its layout does not
im, d = page()
tb = [90, 90, 330, 250]
d.rectangle((60, 60, 360, 280), fill=255, outline=0, width=4)
text_lines(d, tb)
sign = [500, 480, 740, 560]   # lettering on the art
text_lines(d, sign, fill=255)


class Small:
    joiner = ""

    def read(self, crops, detail=False, blocks=None):
        return [("WHERE ARE YOU GOING", {"kept": [("WHERE ARE YOU GOING", 0.95, None)]}) for _ in crops]


def first_reading(src):
    """detect() on that page with a made-up layout model and readers -> (the look's lines, the page's blocks)."""
    was = dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.lang_look.Look._reader
    with tempfile.TemporaryDirectory() as job:
        os.makedirs(os.path.join(job, "src"))
        im.convert("RGB").save(os.path.join(job, "src", "001.png"))
        with open(os.path.join(job, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"options": {"src": src, "dst": "vi"}}, f)
        dt.load_layout = lambda mdir: None
        dt.layout_items = lambda model, pic, **_: [{"cls": "text", "score": 0.9, "bbox": list(b), "mask": None} for b in (tb, sign)]
        dt.ocr_mod.pick = lambda s, wish, mdir: "manga-ocr"
        dt.ocr_mod.load = lambda engine, mdir: lambda crops, info=None: ["\u3042\u3044\u3046"] * len(crops)
        dt.lang_look.Look._reader = lambda self, key: Small()
        os.environ["TRANSAPP_LANG_LOOK"] = '["001"]'
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                dt.detect(job, [])
        finally:
            os.environ.pop("TRANSAPP_LANG_LOOK")
            dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.lang_look.Look._reader = was
        with open(os.path.join(job, "layout", "001.json"), encoding="utf-8") as f:
            lay = json.load(f)
    return [x["lang"] for x in map(json.loads, out.getvalue().splitlines()) if "lang" in x], lay["blocks"]


said, blocks = first_reading("ja")
check(said == [{"page": "001", "said": [["lat", "WHERE ARE YOU GOING"]]}], f"the text in the paper box is looked at, the lettering on the art is not ({said})")
check(len(blocks) == 2 and all(b["bubble"] is None for b in blocks), f"the layout of a Japanese page has the model's balloons only, as before ({[b['bubble'] for b in blocks]})")

# ---- a balloon with two heavy rows: an inner box between them looks like a balloon of its own; read, it says what smaller boxes say already
def banded(words):
    """detect() on such a page with a made-up layout model and reader; `words`: what is read in the inner box -> the page's layout and balloon map."""
    pic, d = page()
    d.rectangle((60, 60, 420, 360), fill=255, outline=0, width=4)
    d.rectangle((64, 150, 416, 162), fill=0)
    d.rectangle((64, 262, 416, 274), fill=0)
    big, inner, rows = [80, 80, 400, 340], [150, 178, 330, 246], [[160, 176, 320, 204], [160, 220, 320, 248]]
    for r in rows:
        text_lines(d, r, lines=1)
    mask = np.zeros((pic.height, pic.width), bool)
    mask[64:357, 64:417] = True
    saying = {tuple(big): "WE LEAVE", tuple(inner): words, tuple(rows[0]): "TODAY WE WILL", tuple(rows[1]): "COME BACK SOON"}
    texts = [{"cls": "text", "score": 0.9 - 0.1 * k, "bbox": list(b), "mask": None} for k, b in enumerate((big, inner))]
    found = [{"cls": "text", "score": 0.5, "bbox": list(b), "mask": None, "bubble": 0, "parent": None, "vertical": False} for b in rows]
    was = dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.split_columns
    sizes = {}

    def columns_(im_, ts, *_a):   # (the rows the page's own search finds later come in here)
        ts = ts + [dict(t) for t in found]
        sizes["in"] = [tuple(int(v) for v in t["bbox"]) for t in ts]
        return ts
    with tempfile.TemporaryDirectory() as job:
        os.makedirs(os.path.join(job, "src"))
        pic.convert("RGB").save(os.path.join(job, "src", "001.png"))
        with open(os.path.join(job, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"options": {"src": "en", "dst": "vi"}}, f)
        dt.load_layout = lambda mdir: None
        dt.layout_items = lambda model, pic_, **_: [{"cls": "bubble", "score": 0.8, "bbox": [60.0, 60.0, 420.0, 360.0], "mask": mask.copy()}] + [dict(t) for t in texts]
        dt.ocr_mod.pick = lambda s_, wish, mdir: "manga-ocr"
        dt.ocr_mod.load = lambda engine, mdir: lambda crops, info=None: [saying[b] for b in sizes["in"]]
        dt.split_columns = columns_
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                dt.detect(job, [])
        finally:
            dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.split_columns = was
        with open(os.path.join(job, "layout", "001.json"), encoding="utf-8") as f:
            return json.load(f), np.array(Image.open(os.path.join(job, "masks", "001_bubbles.png")))


lay, on = banded("NOT NOW PLEASE")
check(len(lay["bubbles"]) == 2 and on[212, 240] == 2 and on[100, 240] == 1 and "cut" not in lay["bubbles"][1], f"an inner box with words of its own keeps the balloon cut out for it ({len(lay['bubbles'])}, {on[212, 240]})")
lay, on = banded("TODAY WE WILL COME BACK SOON")
check(len(lay["bubbles"]) == 1 and set(np.unique(on[70:350, 70:410])) == {1} and {b["bubble"] for b in lay["blocks"]} == {0}, f"its words are read already: one balloon, whole ({len(lay['bubbles'])}, {np.unique(on)}, {[b['bubble'] for b in lay['blocks']]})")

# ---- profiles
check(langs.SOURCES["ko"].paper_boxes and langs.SOURCES["en"].paper_boxes and not langs.SOURCES["ja"].paper_boxes,
      "paper boxes for Korean / English pages; Japanese pages keep the layout model's balloons only")

print("%d/%d passed" % (passed, passed + failed))
sys.exit(1 if failed else 0)
