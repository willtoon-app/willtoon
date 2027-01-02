# SPDX-License-Identifier: AGPL-3.0-only
"""worker/inpaint.past_paper, drawn_lines: letters that cross a balloon's drawn outline, or stand past it and touch a line of the drawing, go with the
others; the outline, the tail and the lines stay. 209 drawn balloons with speed lines round them, single characters by chance and one text box over all of them:
none may keep more of its letters than LIVE, the eraser's numbers before that rule. No model, about a minute and a half.
Usage: <python> tests/test_worker_across_outline.py"""
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402
from transapp.worker import inpaint as ip  # noqa: E402

cv2.setNumThreads(1)
W = H = 520
FACE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ResourceHanRoundedCN-Bold.ttf")
SIGNS = "山川木火土上下中大小ーー一二三工王口日目田十"
SEEDS = range(1000, 1209)
SPARE = 8   # px: the same letter, drawn by another version of the font library
SEEN = {1051: 16, 1059: 126, 1060: 42, 1148: 22}   # more than before, each looked at: bits of strokes on the outline or in one line with a speed line, nothing to read
LIVE = [   # a balloon: what measured() gave before
    (118, 610, 127), (28, 14056, 118), (0, 128, 0), (34, 6625, 109), (2, 86, 65), (35, 2526, 56), (88, 6339, 190), (233, 688, 347), (0, 69, 0),
    (16, 6163, 41), (0, 180, 45), (0, 0, 0), (40, 6561, 92), (0, 1482, 0), (63, 1368, 139), (9, 4956, 9), (0, 10, 0), (6, 4315, 9),
    (0, 2478, 15), (20, 771, 109), (36, 412, 78), (0, 335, 0), (13, 657, 34), (8, 568, 39), (39, 1765, 59), (0, 96, 0), (236, 12594, 344),
    (0, 115, 0), (21, 8478, 22), (28, 137, 54), (2, 4355, 11), (120, 8, 144), (103, 1702, 154), (0, 12, 0), (3, 3805, 22), (23, 5125, 78),
    (3, 158, 44), (0, 0, 0), (0, 4269, 14), (0, 0, 0), (136, 799, 240), (0, 0, 0), (0, 113, 0), (40, 6865, 60), (30, 3331, 74), (0, 5, 0),
    (109, 6763, 172), (0, 33, 0), (0, 43, 0), (0, 334, 54), (0, 649, 0), (5, 2034, 25), (152, 2222, 188), (2, 7261, 18), (6, 4211, 10),
    (190, 1433, 244), (0, 114, 0), (77, 1537, 147), (375, 4362, 462), (44, 2758, 61), (15, 3156, 36), (0, 127, 0), (281, 337, 375),
    (541, 15603, 638), (196, 15165, 241), (0, 20, 0), (0, 86, 0), (0, 116, 0), (122, 2420, 149), (2, 8232, 2), (136, 510, 190), (2, 1854, 2),
    (0, 4, 0), (231, 2528, 277), (5, 1926, 13), (0, 0, 0), (12, 5456, 24), (0, 811, 13), (135, 7008, 214), (0, 1443, 0), (3, 3643, 3),
    (83, 9153, 139), (0, 49, 0), (607, 11841, 695), (0, 449, 3), (7, 6023, 15), (159, 9557, 215), (148, 20, 148), (0, 72, 0), (3, 14965, 6),
    (6, 1887, 23), (5, 447, 17), (0, 34, 0), (0, 2053, 0), (195, 5038, 256), (3, 496, 27), (102, 96, 149), (0, 110, 0), (0, 25, 0),
    (0, 218, 0), (0, 1, 0), (0, 41, 0), (13, 2274, 24), (0, 9620, 69), (0, 0, 0), (47, 7479, 74), (0, 111, 0), (461, 9441, 559),
    (34, 2396, 35), (64, 441, 73), (0, 500, 73), (358, 6916, 403), (98, 1380, 161), (246, 2864, 342), (46, 13661, 165), (109, 372, 125),
    (10, 1820, 29), (0, 1972, 0), (135, 5602, 191), (0, 0, 0), (1, 5083, 5), (0, 94, 0), (129, 954, 190), (10, 7, 48), (461, 13160, 538),
    (0, 75, 0), (137, 446, 153), (55, 84, 66), (0, 0, 0), (38, 411, 127), (0, 0, 0), (0, 47, 0), (0, 0, 0), (524, 12950, 596),
    (215, 8801, 303), (0, 76, 0), (155, 2506, 186), (13, 4999, 14), (0, 10, 0), (0, 46, 0), (20, 5129, 98), (138, 3232, 255), (36, 135, 70),
    (0, 23, 0), (0, 67, 0), (1, 1457, 47), (0, 21, 0), (0, 44, 0), (4, 2983, 11), (0, 129, 28), (0, 5, 0), (741, 447, 927), (0, 0, 0),
    (6, 5585, 34), (0, 66, 0), (344, 106, 379), (283, 39, 318), (0, 20, 0), (0, 43, 0), (0, 144, 7), (58, 3223, 87), (0, 0, 0),
    (82, 1022, 121), (429, 6922, 516), (8, 2543, 12), (68, 566, 96), (460, 5339, 649), (0, 24, 0), (621, 11653, 758), (0, 40, 0),
    (10, 3495, 37), (6, 6001, 13), (181, 8287, 307), (130, 132, 151), (87, 329, 119), (0, 18, 0), (0, 560, 0), (56, 3621, 119), (19, 4929, 29),
    (0, 207, 0), (2, 2357, 3), (0, 12, 0), (74, 7186, 101), (205, 353, 364), (55, 7668, 104), (619, 9131, 740), (0, 10, 9), (171, 8076, 210),
    (0, 0, 0), (0, 433, 0), (17, 169, 85), (159, 9642, 255), (52, 1683, 130), (0, 128, 0), (101, 2142, 131), (0, 1493, 3), (121, 4669, 142),
    (500, 622, 635), (0, 29, 0), (0, 0, 0), (101, 754, 194), (0, 77, 0), (92, 12674, 101), (0, 58, 0), (0, 10, 0), (4, 1907, 18), (6, 307, 57),
    (0, 0, 0), (0, 23, 18)]


def balloon(seed):
    """-> (the page, the same page without letters, the balloon's map, the text's box, the balloon's box, its outline with 2 px on both sides)."""
    g = np.random.default_rng(seed)
    page = Image.new("RGB", (W * 2, H * 2), (int(g.integers(225, 256)),) * 3)
    d = ImageDraw.Draw(page)
    cx, cy = 260, 260
    rx, ry, line = int(g.integers(80, 130)), int(g.integers(90, 150)), int(g.integers(2, 5))
    for a in np.sort(g.uniform(0, 2 * np.pi, int(g.integers(10, 60)))):   # speed lines away from the balloon, some start at its edge
        s, e = float(g.uniform(1.0, 1.15)), float(g.uniform(1.4, 3))
        d.line([(2 * (cx + rx * k * np.cos(a)), 2 * (cy + ry * k * np.sin(a))) for k in (s, e)], fill=(int(g.integers(0, 70)),) * 3, width=int(g.integers(1, 10)))
    oval = [2 * (cx - rx), 2 * (cy - ry), 2 * (cx + rx), 2 * (cy + ry)]
    d.ellipse(oval, fill="white", outline="black", width=2 * line)
    body = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(body).ellipse(oval, fill=255)
    rim = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(rim).ellipse(oval, outline=255, width=2 * line)
    bare = page.copy()
    pen, size = (int(g.integers(0, 60)),) * 3, int(g.integers(20, 44))
    font = ImageFont.truetype(FACE, size * 2)
    rows, xs, ys = int(g.integers(1, 4)), [], []
    for q in range(rows):   # columns of letters, some long enough to cross the outline below or above
        x, m = cx + (q - (rows - 1) / 2) * size * 1.25 - size / 2, int(g.integers(2, 6))
        extra = float(g.uniform(-.2, .9)) * size if g.random() < .6 else -size
        y = cy + ry + extra - m * size if g.random() < .5 else cy - ry - extra
        for c in g.choice(list(SIGNS), m):
            d.text((2 * x, 2 * y), str(c), font=font, fill=pen)
            xs += [x, x + size]
            ys += [y + size * .15, y + size * 1.25]
            y += size
    box = [max(0, int(min(xs)) - int(g.integers(0, 40))), max(0, int(min(ys)) - int(g.integers(0, 40))),
           min(W, int(max(xs)) + int(g.integers(0, 40))), min(H, int(max(ys)) + int(g.integers(0, 40)))]
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    inb = cv2.erode((np.array(body.resize((W, H))) > 128).astype(np.uint8), np.ones((2 * (line // 2) + 1,) * 2, np.uint8))
    return page, bare, inb, box, [cx - rx, cy - ry, cx + rx, cy + ry], ip.dilate(np.array(rim.resize((W, H), Image.LANCZOS)) > 40, 2)


def erased(page, inb, box, ball):
    tm = np.zeros((H, W), bool)
    tm[box[1]:box[3], box[0]:box[2]] = True
    lay = dict(w=W, h=H, blocks=[dict(id=1, bbox=box, kind="text", bubble=0, src="", vertical=True)], bubbles=[dict(bbox=ball, score=.9)], units=[])
    return ip.erase_picture(page, lay, tm.astype(np.int32), inb, ip.dilate(tm, 3), [1],
                            lambda c, m: cv2.inpaint(np.ascontiguousarray(c), m.astype(np.uint8), 5, cv2.INPAINT_TELEA), told=set())[0]


def off(a, b):
    return np.abs(a.astype(np.int32) - b).sum(axis=2)


def measured(seed):
    """-> (px of the letters that stand there as before, away from the outline: where a stroke lay on it, it may stay a little thicker; px of the drawing
    that are no longer as drawn; the first number with those on the outline)."""
    page, bare, inb, box, ball, rim = balloon(seed)
    out, letters = erased(page, inb, box, ball), off(page, bare) > 150
    stay = letters & (off(out, page) < 60)
    return int((stay & ~rim).sum()), int(((off(out, bare) > 60) & ~letters).sum()), int(stay.sum())


INSIDE = [(2 * x, 2 * y) for x, y in ((266, 350), (265, 360), (240, 431), (308, 360), (316, 340))]   # the tail's white


def beside(what):
    """A balloon whose tail lies under the text's box, or ("ring") a small round lamp there that touches its outline from outside. -> (px of the
    drawing that are not as drawn, px of the letters left, the page, the erased page); "ring": -> how many of its px past_paper takes for a letter
    when an erase has left them as drawn, and when it has taken them ("ring at a spur": the outline runs on into the paper there); "drawn by hand": a speech box on a dark drawing, its line wobbles -> how many
    px of its line past_paper takes for letters, and of the letters for the drawing."""
    page = Image.new("RGB", (W * 2, H * 2), "white" if what == "tail on white" else (236, 214, 120))
    d = ImageDraw.Draw(page)
    oval, ink = [2 * 150, 2 * 130, 2 * 370, 2 * 380], (24, 20, 16)
    body = Image.new("L", (W * 2, H * 2), 0)
    b = ImageDraw.Draw(body)
    if "ring" not in what:   # (its left side meets the outline in a corner)
        tail = [(2 * 262, 2 * 365), (2 * 236, 2 * 440), (2 * 312, 2 * 360)]
        d.polygon(tail, fill="white")
        d.line(tail, fill=ink, width=6, joint="curve")
    if what == "ring at a spur":   # (the balloon stands before it)
        d.ellipse([2 * 297, 2 * 361, 2 * 323, 2 * 387], fill=(250, 240, 180), outline=ink, width=6)
    d.ellipse(oval, fill="white", outline=ink, width=6)
    b.ellipse(oval, fill=255)
    if "ring" not in what:
        d.polygon(INSIDE, fill="white")
    if what in ("tail", "tail on white"):
        b.polygon(INSIDE, fill=255)
    if what == "ring":   # (a small round lamp)
        d.ellipse([2 * 302, 2 * 368, 2 * 328, 2 * 394], fill=(250, 240, 180), outline=ink, width=6)
    elif "ring" in what:
        d.line([2 * 312, 2 * 366, 2 * 284, 2 * 367], fill=ink, width=5)
    bare = page.copy()
    font = ImageFont.truetype(FACE, 60)
    for k, c in enumerate("山田木"):
        d.text((2 * 245, 2 * (255 + 32 * k)), c, font=font, fill=ink)
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    inb = cv2.erode((np.array(body.resize((W, H))) > 128).astype(np.uint8), np.ones((3, 3), np.uint8))
    if "ring" in what:
        tm, lamp, none = np.zeros((3, H, W), bool)
        tm[250:412, 225:345] = True
        lamp[374:398, 300:331] = off(page, np.array([255, 255, 255]))[374:398, 300:331] > 400
        return tuple(int((ip.past_paper(page, tm, inb > 0, 3, none, None, took)[1] & lamp).sum()) for took in (none, ~none))
    if what == "drawn by hand":
        g, ink, sides = np.random.default_rng(7), (24, 20, 16), []
        for (x0, y0), (x1, y1) in (((180, 170), (340, 170)), ((340, 170), (340, 400)), ((340, 400), (180, 400)), ((180, 400), (180, 170))):
            sides += [(2 * (x0 + (x1 - x0) * k / 8 + g.integers(-4, 5)), 2 * (y0 + (y1 - y0) * k / 8 + g.integers(-4, 5))) for k in range(8)]
        page, body = Image.new("RGB", (W * 2, H * 2), (84, 104, 62)), Image.new("L", (W * 2, H * 2), 0)
        d = ImageDraw.Draw(page)
        d.polygon(sides, fill="white")
        d.line(sides + sides[:2], fill=ink, width=8, joint="curve")
        ImageDraw.Draw(body).polygon(sides, fill=255)
        bare = page.copy()
        for k, c in enumerate("山田木"):
            ImageDraw.Draw(page).text((2 * 245, 2 * (255 + 32 * k)), c, font=ImageFont.truetype(FACE, 60), fill=ink)
        page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
        inb = (np.array(body.resize((W, H))) > 128).astype(np.uint8)
        line, inb = ip.dilate(inb > 0, 3) & ~(cv2.erode(inb, np.ones((7, 7), np.uint8)) > 0), np.zeros((H, W), np.uint8)
        inb[165:406, 175:346] = 1   # (the map's edge is straight and takes the line in)
        tm, none = np.zeros((2, H, W), bool)
        tm[162:408, 172:348] = True
        (back, found), letters = ip.past_paper(page, tm, inb > 0, 3, none, None, ~none), off(page, bare) > 150
        return int((found & line & (off(page, np.array([255, 255, 255])) > 400)).sum()), int((back & letters).sum())
    out, letters = erased(page, inb, [225, 250, 345, 412], [150, 130, 370, 380]), off(page, bare) > 150
    dark = off(bare, np.array([255, 255, 255])) > 400
    return int((dark & ~ip.dilate(letters, 3) & (off(out, bare) > 60)).sum()), int((letters & ~ip.dilate(dark, 2) & (off(out, page) < 60)).sum()), page, out


BESIDE = ("tail", "tail on white", "tail not on the map")
GROWN = {   # the ground, the letters' ink, the line round the balloon
    "black on a black page": ((14, 14, 14), (12, 10, 14), 0), "red on a night page": ((24, 26, 60), (140, 24, 34), 0),
    "heavy, over a thin outline": ((255, 255, 255), (12, 10, 14), 4), "a black page's corner between two curves": ((14, 14, 14), (12, 10, 14), 0),
    "two strokes to the edge, on a black page": ((14, 14, 14), (12, 10, 14), 0), "a night page that grows lighter": ((16, 20, 40), (12, 10, 14), 6)}


def grown(what):
    """Letters that end in the ground past the balloon's edge, which its map leaves out; or (the last) none of them does, and a corner of the black
    page lies under the text's box. -> (px of the letters left inside the balloon, all of them, px of the ground and the outline not as drawn)."""
    ground, ink, line = GROWN[what]
    corner, night, chars = "corner" in what, "lighter" in what, "コココ" if "two strokes" in what else "山田木"
    page, body = Image.new("RGB", (W * 2, H * 2), ground), Image.new("L", (W * 2, H * 2), 0)
    if night:
        page = Image.fromarray((np.array(page) + np.linspace(0, 1, W * 2)[None, :, None] * (18, 16, 36)).round().astype(np.uint8))
    ovals = ([300, 260, 530, 760], [510, 260, 740, 760]) if corner else ([300, 260, 740, 760],)
    for o in ovals:
        ImageDraw.Draw(page).ellipse(o, fill="white", outline=(0, 0, 0) if line else None, width=max(1, line))
        ImageDraw.Draw(body).ellipse(o, fill=255)
    bare = page.copy()
    look = dict(font=ImageFont.truetype(FACE, 60), fill=ink, stroke_width=4 if line == 4 else 1, stroke_fill=ink)
    for x, y in ((200, 215),) if corner else ((318, 262),) if night else ((205, 278), (245, 287), (285, 278)):
        for k, c in enumerate(chars):
            ImageDraw.Draw(page).text((2 * x, 2 * (y + 32 * k)), c, **look)
    page, bare = (np.array(q.resize((W, H), Image.LANCZOS)) for q in (page, bare))
    body = np.array(body.resize((W, H))) > 128
    letters = off(page, bare) > (60 if night else 150)
    inb = (cv2.erode(body.astype(np.uint8), np.ones((2 * line // 2 + 1,) * 2, np.uint8)) > 0) & ~(ip.dilate(letters, 2) & ip.dilate(~body, 24))
    out = erased(page, inb.astype(np.uint8), [190, 205, 300, 372] if corner else [310, 242, 372, 374] if night else [200, 272, 330, 388], [150, 130, 370, 380])
    within = cv2.erode(body.astype(np.uint8), np.ones((2 * line + 3,) * 2, np.uint8)) > 0
    stay, hurt = letters & within & (off(out, page) < 60), ~within & ~ip.dilate(letters, 3) & (off(out, bare) > 60)
    return int(stay.sum()), int((letters & within).sum()), int(hurt.sum())


def soft_row():
    """A black page, a balloon's straight lower edge, one soft row of px along it: on that row stands a letter's stroke, or one on a wide foot, or a
    corner of the page runs up from it to a point. -> (px of the stroke that grown_in finds, all of them, the same of the one on its foot, px of the
    corner it takes for a letter)."""
    shape, got = np.zeros((160, 260), bool), []
    shape[20:101, 20:240] = True
    for what in ("stroke", "foot", "corner"):
        mark = ~shape
        mark[100, 90:160] = True
        for y in range(80, 100):
            half = 11 if what == "stroke" else (4 if y < 95 else 16) if what == "foot" else (y - 78) * 1.5
            mark[y, int(125 - half):int(126 + half)] = True
        found = ip.grown_in(mark, shape, np.ones_like(shape), shape & ~mark, mark)
        got += [int((found & shape)[:100].sum()), int((mark & shape)[:100].sum())]
    return got[:5]


def coloured(what):
    """A balloon with a thin black outline, signs across its left edge: one of them in a colour that no other has ("one"), all of them in another
    colour than the outline ("all"), or those on it red, the others blue ("edge": only what of them stands on the balloon's paper counts). -> (px left of
    the signs at that edge, all of them, px of the page and the outline not as drawn)."""
    page = Image.new("RGB", (W * 2, H * 2), (128, 128, 132) if what == "edge" else (255, 255, 255))
    body, font = Image.new("L", (W * 2, H * 2), 0), ImageFont.truetype(FACE, 60)
    d, shape = ImageDraw.Draw(page), [300, 260, 740, 760]
    d.rounded_rectangle(shape, 40, fill="white", outline=(0, 0, 0), width=2 if what == "edge" else 5)
    ImageDraw.Draw(body).rounded_rectangle(shape, 40, fill=255)
    bare = page.copy()
    for k, row in enumerate(("田土下", "田土下", "山土下")):
        x = 123 if what == "one" and k == 1 else dict(one=140, all=136, edge=142)[what]
        for j, c in enumerate(row):
            ink = (150, 20, 30) if what == "edge" and j == 0 else (30, 40, 130) if what != "one" else (210, 30, 40) if (j, k) == (0, 1) else (12, 10, 14)
            d.text((2 * (x + 34 * j), 2 * (200 + 34 * k)), c, font=font, fill=ink)
    page, bare = (np.array(q.resize((W, H), Image.LANCZOS)) for q in (page, bare))
    inb = cv2.erode((np.array(body.resize((W, H))) > 128).astype(np.uint8), np.ones((5, 5), np.uint8))
    letters = off(page, bare) > 150
    out, edge = erased(page, inb, [112, 196, 240, 308], [150, 130, 370, 380]), letters & (abs(np.arange(W) - 165) < 12 if what == "edge" else np.arange(W) < 156)
    return int((edge & (off(out, page) < 60)).sum()), int(edge.sum()), int((~ip.dilate(letters, 3) & (off(out, bare) > 60)).sum())


def in_spikes():
    """Letters 12 px high in the spikes of a white balloon without an outline, so thin that only specks of them have their full colour. -> (px left of
    what stands on the balloon, all of it, px of the drawing not as drawn)."""
    page, body = Image.new("RGB", (W * 2, H * 2), (190, 110, 60)), Image.new("L", (W * 2, H * 2), 0)
    spikes = [(600 + (30 if k % 2 else 0), 300 + 40 * k) for k in range(11)]
    for p, c in ((page, "white"), (body, 255)):
        ImageDraw.Draw(p).polygon([(300, 300)] + spikes + [(300, 700)], fill=c)
    bare, font = page.copy(), ImageFont.truetype(FACE, 24)
    for x, row in ((280, "つい二日"), (300, "朝日小三")):
        for k, c in enumerate(row):
            ImageDraw.Draw(page).text((2 * x, 2 * (200 + 20 * k)), c, font=font, fill=(20, 18, 22))
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    body, letters = np.array(body.resize((W, H))) > 128, off(page, bare) > 150
    inb = (cv2.erode(body.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & ~(ip.dilate(letters, 2) & ip.dilate(~body, 6))
    out = erased(page, inb.astype(np.uint8), [276, 196, 320, 284], [145, 145, 330, 355])
    return int((letters & body & (off(out, page) < 60)).sum()), int((letters & body).sum()), int((~body & ~ip.dilate(letters, 3) & (off(out, bare) > 60)).sum())


def dotted(ground=(210, 212, 214), wide=24):
    """A page with brown dots all over, a balloon whose map is too wide at the left and holds some of them, the text's box over them: no letter is
    brown, the dots are the page's. -> (px left of the letters, all of them, px of the page not as drawn)."""
    page, body = Image.new("RGB", (W * 2, H * 2), ground), Image.new("L", (W * 2, H * 2), 0)
    d, font, shape = ImageDraw.Draw(page), ImageFont.truetype(FACE, 52), [300, 260, 740, 760]
    for x in range(20, W * 2, 60):
        for y in range(20 + x // 2 % 30, H * 2, 60):
            d.ellipse([x, y, x + wide, y + wide], fill=(96, 52, 26))
    d.rounded_rectangle(shape, 60, fill="white", outline=(0, 0, 0), width=4)
    for q in (shape, [230, 400, 500, 640]):
        ImageDraw.Draw(body).rounded_rectangle(q, 60 if q is shape else 20, fill=255)
    bare = page.copy()
    for k, row in enumerate(("つい二日", "朝日小三", "田土下山", "二日朝日")):
        d.text((340, 380 + 62 * k), row, font=font, fill=(20, 18, 22))
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    inb, letters = cv2.erode((np.array(body.resize((W, H))) > 128).astype(np.uint8), np.ones((3, 3), np.uint8)), off(page, bare) > 150
    out = erased(page, inb, [120, 186, 290, 320], [115, 130, 370, 380])
    return int((letters & (off(out, page) < 60)).sum()), int(letters.sum()), int((~ip.dilate(letters, 3) & (off(out, bare) > 60)).sum())


def half_taken(what):
    """Signs that end on a balloon's edge, of which the first erase took only a part: small red ones on a thick outline, the other letters black ("word"),
    one black sign on a balloon without an outline ("sign"); or, no letter at all, one short brown stroke of the drawing at that place ("line").
    -> (px of the signs or the stroke that past_paper cuts out of the text's box, all of them on the balloon)."""
    sign, pale = what == "sign", (225, 238, 250)
    page, body = Image.new("RGB", (W * 2, H * 2), (190, 110, 60) if sign else (255, 255, 255)), Image.new("L", (W * 2, H * 2), 0)
    d, shape = ImageDraw.Draw(page), [300, 260, 740, 760]
    if sign:
        d.ellipse(shape, fill=pale)
        ImageDraw.Draw(body).ellipse(shape, fill=255)
    else:
        d.rounded_rectangle(shape, 40, fill=pale, outline=(12, 10, 14), width=12)
        ImageDraw.Draw(body).rounded_rectangle(shape, 40, fill=255)
    d.text((500, 524 if sign else 424), "日田二日", font=ImageFont.truetype(FACE, 48 if sign else 28), fill=(12, 10, 14))
    bare = page.copy()
    if what == "line":
        d.line([700, 488, 712, 474, 728, 470], fill=(120, 60, 30), width=5)
    elif sign:
        d.text((672, 584), "朝", font=ImageFont.truetype(FACE, 48), fill=(12, 10, 14))
    else:
        for k, c in enumerate("田土下山"):   # (they touch each other)
            d.text((638 + 24 * k, 464), c, font=ImageFont.truetype(FACE, 28), stroke_width=1, fill=(210, 30, 40), stroke_fill=(210, 30, 40))
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    body, marks = np.array(body.resize((W, H))) > 128, off(page, bare) > 150
    inb = cv2.erode(body.astype(np.uint8), np.ones((3 if sign else 13,) * 2, np.uint8)) > 0
    tm, none = np.zeros((2, H, W), bool)
    tm[(256 if sign else 206):(326 if sign else 254), 246:376] = True
    y, x = np.mgrid[:H, :W]
    took = (off(page, np.array(pale)) > 60) & inb & (y < 309 if sign else x < 346)
    got = ip.past_paper(page, tm, inb & ~ip.dilate(marks, 4), 3, none, None, took)
    marks &= inb
    return int((got[0] & marks & ~got[1]).sum()) if got else 0, int(marks.sum())


def second_look():
    """Bold signs 1 px beside a balloon's thick outline, all of them gone after the first erase; the second one, with the box cut at the outline, takes
    the first of each row for a part of that and leaves it. -> (px of those two on the page in the end, all of them, px of the outline not as drawn)."""
    page, body = Image.new("RGB", (W * 2, H * 2), (255, 255, 255)), Image.new("L", (W * 2, H * 2), 0)
    shape = [300, 260, 740, 760]
    ImageDraw.Draw(page).rectangle(shape, fill="white", outline=(12, 10, 14), width=16)
    ImageDraw.Draw(body).rectangle(shape, fill=255)
    bare, font = page.copy(), ImageFont.truetype(FACE, 40)
    for k, row in enumerate(("日田二日", "田日土下")):
        ImageDraw.Draw(page).text((318, 460 + 52 * k), row, font=font, stroke_width=2, stroke_fill=(12, 10, 14), fill=(12, 10, 14))
    page, bare = (np.array(p.resize((W, H), Image.LANCZOS)) for p in (page, bare))
    inb = cv2.erode((np.array(body.resize((W, H))) > 128).astype(np.uint8), np.ones((23, 23), np.uint8))
    letters, looks, whole = off(page, bare) > 150, [], ip.paint_over
    first = letters & (np.arange(W) < 178)

    def paint_over(*a, **k):
        out, lama = whole(*a, **k)
        looks.append(1)
        if len(looks) == 2:
            out = out.copy()
            out[first] = page[first]
        return out, lama
    ip.paint_over = paint_over
    try:
        out = erased(page, inb, [138, 222, 262, 292], [150, 130, 370, 380])
    finally:
        ip.paint_over = whole
    return int((first & (off(out, page) < 60)).sum()), int(first.sum()) * (len(looks) == 2), int((~ip.dilate(letters, 3) & (off(out, bare) > 60)).sum())


def painted_whole():
    """A dark sign on a balloon's paper that the first erase took. The second leaves it on the paper, or paints the whole balloon in a colour close to
    the sign's. -> (px of it taken back from the first erase there, all of it, px here)."""
    page = np.full((160, 200, 3), 235, np.uint8)
    inb, t, sign = np.zeros((3, 160, 200), bool)
    inb[20:140, 20:180] = t[50:110, 60:140] = sign[60:100, 95:103] = True
    page[sign] = (60, 66, 62)
    first, out = np.full_like(page, 235), np.full_like(page, 235)
    out[inb] = (64, 70, 66)
    some, none = ip.left_again(page, first, page, t, inb), ip.left_again(page, first, out, t, inb)
    return 0 if some is None else int((some & sign).sum()), int(sign.sum()), 0 if none is None else int(none.sum())


def strokes():
    """A cloud balloon on a night sky that grows light below, its outline open at the top; where two bumps meet there, a short stroke of the pen nearly
    as dark as the letters. -> px past the balloon that past_paper takes for letters when an erase has left the sky as drawn."""
    light = np.clip((np.arange(H * 2) - 380) / 160, 0, 1)[:, None, None]
    sky = (np.array((34, 32, 52)) * (1 - light) + np.array((190, 170, 205)) * light) * np.ones((1, W * 2, 1))
    page, body = Image.fromarray(sky.astype(np.uint8)), Image.new("L", (W * 2, H * 2), 0)
    d, turn = ImageDraw.Draw(page), np.arange(33) * 2 * np.pi / 33 + 0.1
    bumps = [(520 + 220 * np.cos(a), 530 + 230 * np.sin(a)) for a in turn]
    for a in turn + np.pi / 33:
        x, y = 520 + 232 * np.cos(a), 530 + 242 * np.sin(a)
        if y < 400:
            d.line([x, y, x + 32 * np.cos(a), y + 32 * np.sin(a)], fill=(20, 18, 28), width=6)
    for x, y in bumps:
        if y > 400:
            d.ellipse([x - 29, y - 29, x + 29, y + 29], fill=(12, 10, 14))
    for v, fill in ((d, "white"), (ImageDraw.Draw(body), 255)):
        v.ellipse([300, 300, 740, 760], fill=fill)
        for x, y in bumps:
            v.ellipse([x - 24, y - 24, x + 24, y + 24], fill=fill)
    for k, c in enumerate("山田木"):
        d.text((2 * 245, 2 * (172 + 32 * k)), c, font=ImageFont.truetype(FACE, 60), fill=(12, 10, 14))
    body = np.array(body.resize((W, H))) > 128
    tm, none = np.zeros((2, H, W), bool)
    tm[124:276, 215:320] = True
    got = ip.past_paper(np.array(page.resize((W, H), Image.LANCZOS)), tm, cv2.erode(body.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, 3, none, None, none)
    return int((got[1] & ~body).sum())


def torn():
    """A row of letters tore a hole in the balloon's map, down to its outline, so the map's edge runs through them.
    -> (px of the letters taken for the outline, px of the outline that are not)"""
    y, x = np.mgrid[:240, :320]
    body = np.hypot((x - 160) / 120, (y - 120) / 90) <= 1
    line, letters = body & ip.dilate(~body, 2), np.zeros(body.shape, bool)
    for k in range(4):   # (four boxes with a bar)
        letters[158:188, 92 + 36 * k:120 + 36 * k] = True
        letters[163:171, 97 + 36 * k:115 + 36 * k] = letters[176:183, 97 + 36 * k:115 + 36 * k] = False
    shape = body & ~line & ~((y > 154) & (abs(x - 160) < 72))
    band = ip.drawn_lines(letters, letters | line, shape, shape, ip.dilate(letters, 3), np.ones(body.shape, bool))[0]
    return int((band & letters & ~ip.dilate(~body, 8)).sum()), int((line & ~band & ~ip.dilate(letters, 3)).sum())


if __name__ == "__main__":
    check = pagekit.Checker()
    seen = [measured(s) for s in SEEDS]
    worse = [(s, was[0], now[0]) for s, now, was in zip(SEEDS, seen, LIVE) if now[0] > max(was[0], SEEN.get(s, 0)) + SPARE]
    check(len(LIVE) == len(seen) and not worse, f"no balloon keeps more of its letters than before (seed, before, now: {worse})")
    (left, hurt, both), (left0, hurt0, both0) = ([sum(v[i] for v in a) for i in range(3)] for a in (seen, LIVE))
    check(left <= 0.65 * left0, f"... all of them together keep two thirds of that at most ({left} px, before {left0})")
    check(both <= 0.78 * both0, f"... also with what lies on the outline ({both} px, before {both0})")
    check(hurt <= 0.45 * hurt0, f"... and the outlines and the lines round them stay ({hurt} px not as drawn, before {hurt0})")
    for what in BESIDE:   # (the corner between balloon and tail has the balloon's paper on one side only)
        hurt, left, *_pages = beside(what)
        check(hurt <= 5 and left == 0, f"{what}: its outline stays whole when the words go ({hurt} px not as drawn, {left} px of the letters left)")
    line, letters = beside("drawn by hand")
    check(line == 0 and letters == 0, f"a line drawn by hand round the words, on a drawing as dark as ink, is no letter ({line} px), they are ({letters})")
    kept, taken = beside("ring")
    check(kept == 0 and taken > 100, f"a mark that only touches the outline from outside is a letter if the first erase took it, else the drawing ({kept}, {taken})")
    kept, taken = beside("ring at a spur")
    check(kept == 0 and taken > 50, f"... also where the balloon's own outline runs on into the paper beside it ({kept}, {taken})")
    sky = strokes()
    check(sky == 0, f"strokes of the pen on a night sky, between the bumps of a cloud balloon, are no letters if the erase left them ({sky} px)")
    inner, line = torn()
    check(inner == 0 and line == 0, f"a hole that a row of letters tore in the balloon's map: its edge through them is no outline ({inner} px), the drawn one is ({line} px missed)")
    stroke, every, foot, whole, corner = soft_row()
    check(stroke == every and corner == 0, f"a soft row along a balloon's straight edge: the letter that stands on it is found ({stroke} of {every} px), a corner of the page is none ({corner} px)")
    check(foot == whole, f"... and a stroke on a wide foot is a letter, too ({foot} of {whole} px)")
    for what, name in (("one", "a sign in a colour that no other has, over the outline"), ("all", "signs in another colour than the outline, across it"),
                       ("edge", "signs in a colour of their own, all of them on the outline")):
        left, letters, hurt = coloured(what)
        check(left <= letters // 20 and hurt <= 30, f"{name}: they go ({left} of {letters} px left), the page stays ({hurt} px not as drawn)")
    for what in GROWN:
        left, letters, hurt = grown(what)
        check(left <= letters // 100 and hurt <= 12, f"{what}: the letters go ({left} of {letters} px left), the page stays ({hurt} px not as drawn)")
    left, letters, hurt = in_spikes()
    check(left <= letters // 12 and hurt <= 12, f"small, thin letters in a balloon's spikes: they go ({left} of {letters} px left), the page stays ({hurt} px not as drawn)")
    for name, more in (("a dotted page", ()), ("a white page with small dots", ((255, 255, 255), 12))):
        left, letters, hurt = dotted(*more)
        check(left <= letters // 100 and hurt <= 60, f"{name}, its dots under the box: the letters go ({left} of {letters} px left), the dots stay ({hurt} px not as drawn)")
    for what, name in (("word", "small signs in a colour of their own on a thick outline"), ("sign", "a sign at the edge of which the first erase took less than half")):
        out, every = half_taken(what)
        check(every > 200 and out <= every // 20, f"{name}: it stays in the text's box ({out} of {every} px cut out)")
    out, every = half_taken("line")
    check(out == every > 30, f"... and one short stroke of the drawing there is no letter ({out} of {every} px cut out)")
    left, every, hurt = second_look()
    check(every > 300 and left == 0 and hurt <= 12, f"what the first erase took beside a thick outline does not come back ({left} of {every} px), the outline stays ({hurt} px not as drawn)")
    some, sign, none = painted_whole()
    check(some == sign and none == 0, f"... a letter left on the balloon's paper comes from the first erase ({some} of {sign} px), not one in a balloon painted over as a whole ({none} px)")
    check.done()
