# SPDX-License-Identifier: AGPL-3.0-only
"""The check on the finished erase for marks beside the letters (inpaint.marks_beside): a box that cuts the letters at its edge left their
rest, or a dark smear the eraser model made of it, beside the new words. No model is loaded: pictures drawn here, a stand-in paints."""
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402, F401
from pagekit import Checker  # noqa: E402

from transapp.worker import inpaint as ip  # noqa: E402

check = Checker()
FONT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf")
H, W, INK = 300, 520, (20, 18, 24)
yy, xx = np.mgrid[:H, :W]
EVEN = np.zeros((H, W, 3), np.uint8) + np.array([150, 205, 235], np.uint8)
SHADED = np.clip(np.array([110, 200, 120]) + (yy[..., None] - 150) * np.array([0.10, 0.06, 0.10]), 0, 255).astype(np.uint8)


def lettered(pic, text, x, y, size, col=INK, **more):
    """-> (the picture with the words, where their ink is)"""
    im, m = Image.fromarray(pic.copy()), Image.new("L", (W, H))
    ImageDraw.Draw(im).text((x, y), text, font=ImageFont.truetype(FONT, size), fill=tuple(col), **more)
    ImageDraw.Draw(m).text((x, y), text, font=ImageFont.truetype(FONT, size), fill=255, **more)
    return np.array(im), np.array(m) > 40


def round_(on, left=6, top=6, right=6, bottom=6):
    ys, xs = np.nonzero(on)
    return [int(xs.min()) - left, int(ys.min()) - top, int(xs.max()) + 1 + right, int(ys.max()) + 1 + bottom]


def piece(box, text):
    tl = np.zeros((H, W), np.int32)
    tl[box[1]:box[3], box[0]:box[2]] = 1
    return tl, {"id": 1, "bbox": box, "bubble": None, "kind": "text", "vertical": False, "src": text}


def telea(c, k):
    return cv2.inpaint(c, k.astype(np.uint8), 5, cv2.INPAINT_TELEA)


def erased(im, box, text, model=telea, kept=None):
    """The page's own erase of one text off a balloon under a box."""
    tl, b = piece(box, text)
    if kept is not None:
        tl[kept & (tl == 0)] = 2
    lay = {"w": W, "h": H, "bubbles": [], "blocks": [b], "units": [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": box}]}
    return ip.erase_picture(im, lay, tl, np.zeros((H, W), np.uint8), ip.dilate(tl == 1, 2), [1], model)[0]


def off(a, b, much=60):
    return int((np.abs(a.astype(int) - b).sum(axis=2) > much).sum())


look = getattr(ip, "marks_beside", lambda *a: -1)
NONE = np.zeros((H, W), bool)

def smearing(c, k):
    """... as the eraser model does it: what is dark at the hole's edge runs on into it."""
    new = telea(c, k)
    edge = ip.dilate(k, 3) & ~k & (c.astype(int).sum(axis=2) < 200)
    new[ip.dilate(edge, 9) & k] = (70, 80, 78)
    return new


# ---- the page's erase: a box that cuts the last letter, a drawing under the first ones (on one ground alone the words go by their paper)
drawn = EVEN.copy()
cv2.rectangle(drawn, (0, 0), (300, H), (235, 190, 150), -1)
cv2.circle(drawn, (210, 140), 60, (120, 150, 90), -1, cv2.LINE_AA)
cv2.circle(drawn, (210, 140), 60, INK, 3, cv2.LINE_AA)
im, on = lettered(drawn, "SALT MINE", 120, 110, 52)
beside = xx > 340
for name, model in (("a plain eraser", telea), ("one that smears", smearing)):
    box = round_(on, right=-16)
    past = int((on & ~ip.dilate(piece(box, "")[0] == 1, 2)).sum())
    n = off(np.where(beside[..., None], erased(im, box, "SALT MINE", model), drawn), drawn)
    check(past > 60 and n == 0, f"{name}, a box that cuts the last letter: nothing of it stays ({n} px left, {past} px of ink lie past the box)")
    n = off(np.where(beside[..., None], erased(im, round_(on), "SALT MINE", model), drawn), drawn)
    check(n == 0, f"{name}, a box round all of it: clean as before ({n} px)")
for name, bare in (("even", EVEN), ("softly shaded", SHADED)):
    im, on = lettered(bare, "SALT MINE", 120, 110, 52)
    check(off(erased(im, round_(on), "SALT MINE"), bare) == 0, f"{name} ground, a box round all of it: clean as before")


# ---- the look itself: what goes
def seen(im, out, box, text, kept=NONE):
    tl, b = piece(box, text)
    new = out.copy()
    return look(im, new, tl, b, kept), new


im, on = lettered(SHADED, "SALT MINE", 120, 110, 52)
box = round_(on)
smear = SHADED.copy()
cv2.ellipse(smear, (box[2] - 30, 135), (14, 7), 20, 0, 360, (60, 70, 62), -1, cv2.LINE_AA)
px, new = seen(im, smear, box, "SALT MINE")
check(px > 0 and off(new, SHADED, 30) == 0, f"a dark smear the eraser drew where a letter stood: it goes, the shading runs on ({px} px)")
held = SHADED.copy()
dash, both = lettered(SHADED, "- SALT -", 120, 110, 52)
first = both & (xx < 145)
held[first] = dash[first]
px, new = seen(dash, held, round_(both), "- SALT -")
check(px == 0 and (new == held).all(), "a dash that stands whole, no part of it erased: not this check's")
half = SHADED.copy()
part = on & (xx > box[2] - 22) & (yy < 135)
half[part] = im[part]
px, new = seen(im, half, box, "SALT MINE")
check(px > 0 and off(new, SHADED, 30) <= 6, f"the upper half of the last letter still stands: it goes ({px} px)")
px, new = seen(im, half, box, "SALT MINE", kept=ip.dilate(part, 2))
check(px == 0 and (new == half).all(), "... but not where it is a text that stays")
px, new = seen(im, half, box, "")
check(px == 0 and (new == half).all(), "... nor where nobody read a word")
px, new = seen(im, half, [W + 40, 10, W + 90, 40], "SALT MINE")
check(px == 0 and (new == half).all(), "... nor for a piece outside the page")

# ---- what stays: the drawing
line = lettered(SHADED, "SALT MINE", 120, 110, 52)[0]
crossed, crossed_out = im.copy(), SHADED.copy()
for p in (crossed, crossed_out):
    cv2.line(p, (box[2] - 40, 150), (box[2] + 60, 120), INK, 3, cv2.LINE_AA)
px, new = seen(crossed, crossed_out, box, "SALT MINE")
check(px == 0 and (new == crossed_out).all(), f"a drawn line that runs through the last letter and on: it stays ({px} px)")
speed, speed_out = im.copy(), SHADED.copy()
for y in range(box[1] + 8, box[3], 14):
    cv2.line(speed, (box[0] - 45, y), (box[2] + 45, y), INK, 2)
    cv2.line(speed_out, (box[0] - 45, y), (box[0] - 2, y), INK, 2)
    cv2.line(speed_out, (box[2] + 1, y), (box[2] + 45, y), INK, 2)
px, new = seen(speed, speed_out, box, "SALT MINE")
check(px == 0 and (new == speed_out).all(), f"speed lines through the words, short ends of them past the box: they stay ({px} px)")
pale, pale_out = im.copy(), SHADED.copy()
tint = np.array([70, 150, 80], np.uint8).tolist()
cv2.line(pale_out, (box[2] - 40, 150), (box[2] + 60, 120), tint, 2, cv2.LINE_AA)
pale = np.where(on[..., None], im, pale_out)
broken = pale_out.copy()
broken[:, box[2] - 8:box[2] - 5] = SHADED[:, box[2] - 8:box[2] - 5]   # (the eraser left a small gap in it)
px, new = seen(pale, broken, box, "SALT MINE")
check(px == 0 and (new == broken).all(), f"a pale line the letters crossed, drawn on by the eraser with a gap: its pieces stay ({px} px)")
figure, figure_out = im.copy(), SHADED.copy()
for p in (figure, figure_out):
    cv2.circle(p, (box[2] + 12, 120), 17, (250, 215, 60), -1, cv2.LINE_AA)
    cv2.circle(p, (box[2] + 12, 120), 17, INK, 2, cv2.LINE_AA)
    cv2.circle(p, (box[2] + 7, 116), 2, INK, -1)
px, new = seen(figure, figure_out, box, "SALT MINE")
check(px == 0 and (new == figure_out).all(), f"a small drawn figure that touches the last letter, with the letters' black round it: it stays ({px} px)")
alone, alone_out = im.copy(), SHADED.copy()
for p in (alone, alone_out):
    cv2.ellipse(p, (box[2] + 14, 130), (4, 9), 15, 0, 360, INK, -1, cv2.LINE_AA)
px, new = seen(alone, alone_out, box, "SALT MINE")
check(px == 0 and (new == alone_out).all(), f"a black drop drawn beside the words: it stays ({px} px)")
# (the box cuts marks of the drawing at its edge: the eraser takes the part inside, the rest is the drawing's still)
drops = [(box[2] + 1, 127), (box[2] + 28, 104), (box[2] + 34, 150), (box[2] + 52, 126)]


def cut_drops(pic, where, edge=box[2]):
    """-> (the picture with the drops, the page after the erase of the box: what of them lies past it)"""
    a, b = pic.copy(), SHADED.copy()
    for at in where:
        cv2.ellipse(a, at, (5, 10), 15, 0, 360, INK, -1, cv2.LINE_AA)
        cv2.ellipse(b, at, (5, 10), 15, 0, 360, INK, -1, cv2.LINE_AA)
    b[:, :edge] = SHADED[:, :edge]
    return a, b


wet, wet_out = cut_drops(im, drops)
px, new = seen(wet, wet_out, box, "SALT MINE")
check(px == 0 and (new == wet_out).all(), f"one of several drops in the letters' own black, cut by the box: others like it stand near, it stays ({px} px)")
wet, wet_out = cut_drops(im, drops[:1])
px, new = seen(wet, wet_out, box, "SALT MINE")
check(px > 0 and off(new, SHADED, 30) <= 6, f"... the same one alone, a third of it gone, is as good as a letter's rest: it goes ({px} px)")
wet, wet_out = cut_drops(im, drops[1:])
again = wet_out.copy()
cv2.ellipse(again, (box[2] - 30, 135), (5, 10), 15, 0, 360, (40, 48, 42), -1, cv2.LINE_AA)
px, new = seen(wet, again, box, "SALT MINE")
check(px == 0 and (new == again).all(), f"a drop that the eraser drew again behind the words, others like it beside them: it stays ({px} px)")
wide = round_(on, right=20)
wet, wet_out = cut_drops(im, [(wide[2] + 2, 127)], wide[2])
px, new = seen(wet, wet_out, wide, "SALT MINE")
check(px == 0 and (new == wet_out).all(), f"... one alone of which the box took a quarter: it stays ({px} px)")
hill = xx > box[2] + 16
wet, wet_out = cut_drops(im, drops)
for p in (wet, wet_out):
    p[hill] = np.where((np.abs(p.astype(int) - SHADED).sum(axis=2) > 60)[..., None], p, np.array([235, 170, 190], np.uint8))[hill]
px, new = seen(wet, wet_out, box, "SALT MINE")
check(px > 0 and (new == wet_out)[hill].all(), f"... with other dark spots, but on another ground: it goes, they stay ({px} px)")
faint, blades = lettered(SHADED, "SALT MINE", 120, 110, 52, (186, 146, 104))[0], SHADED.copy()
for p in (faint, blades):
    for x in range(box[0] + 30, box[2] - 20, 60):
        cv2.line(p, (x, box[3] + 9), (x + 5, box[3] - 9), INK, 3, cv2.LINE_AA)
blades[box[1]:box[3], box[0]:box[2]] = SHADED[box[1]:box[3], box[0]:box[2]]
px, new = seen(faint, blades, box, "SALT MINE")
check(px == 0 and (new == blades).all(), f"black blades of grass under paler letters, cut by the box: no letter has their colour, they stay ({px} px)")
rough = np.clip(SHADED + np.random.default_rng(7).normal(0, 26, (H // 4, W // 4, 1)).repeat(4, 0).repeat(4, 1), 0, 255).astype(np.uint8)
rough_im, rough_out = np.where(on[..., None], im, rough), np.where((np.abs(smear.astype(int) - SHADED).sum(axis=2) > 0)[..., None], smear, rough)
px, new = seen(rough_im, rough_out, box, "SALT MINE")
check(px == 0 and (new == rough_out).all(), f"uneven ground: nobody can tell a smear from the drawing, all stays ({px} px)")


def spot(on_, at, col, axes=(9, 5)):
    p = on_.copy()
    cv2.ellipse(p, at, axes, 0, 0, 360, tuple(int(v) for v in col), -1, cv2.LINE_AA)
    return p


DARK, last = (60, 70, 62), (box[2] - 22, 127)   # (in the last letter)
px, new = seen(im, spot(SHADED, last, DARK), box, "SALT MINE")
check(px > 0 and off(new, SHADED, 30) == 0, f"(a small smear on the last letter goes: {px} px)")
p = spot(SHADED, last, SHADED[127, last[0]].astype(int) - 32)
px, new = seen(im, p, box, "SALT MINE")
check(px == 0 and (new == p).all(), f"... a faint one is as good as a pale line of the drawing: it stays ({px} px)")
ys, xs = np.nonzero(ip.dilate(on, 6))
gap = (int(np.flatnonzero(~ip.dilate(on, 6)[130, 200:300])[0]) + 204, 130)
p = spot(SHADED, gap, DARK, (3, 3))
px, new = seen(im, p, box, "SALT MINE")
check(not on[gap[1] - 6:gap[1] + 7, gap[0] - 6:gap[0] + 7].any() and px == 0 and (new == p).all(), f"... one where no letter stood: not this check's ({px} px)")
p = spot(SHADED, last, DARK)
for dx, dy in ((-14, 0), (14, 0), (-6, -10), (6, -10), (-6, 10), (6, 10)):
    cv2.circle(p, (last[0] + dx, last[1] + dy), 1, tuple(int(v) for v in SHADED[127, last[0]].astype(int) - 20), -1)
px, new = seen(im, p, box, "SALT MINE")
check(px == 0 and (new == p).all(), f"... one among paler dots, a broken line of the drawing: it stays ({px} px)")
island = ((xx - last[0]) / 20) ** 2 + ((yy - last[1]) / 16) ** 2 < 1
p = np.where(island[..., None], spot(SHADED, last, DARK), np.clip(SHADED + 18 * (((xx // 3 + yy // 3) % 2)[..., None] * 2 - 1), 0, 255).astype(np.uint8))
px, new = seen(np.where(on[..., None], im, np.where(island[..., None], SHADED, p)), p, box, "SALT MINE")
check(px > 0 and (new == p)[~island].all() and off(np.where(island[..., None], new, SHADED), SHADED, 30) == 0, f"... one with a drawn pattern near round it: it goes, the pattern stays ({px} px)")
fine = SHADED.copy()
for x in range(box[0] + 10, box[2] - 10, 16):
    fine[last[1]:last[1] + 2, x:x + 2] = DARK
px, new = seen(im, fine, box, "SALT MINE")
check(px == 0 and (new == fine).all(), f"... specks, a thin drawn line the eraser left in dashes: they stay ({px} px)")
tip_im, p = (spot(q, (box[2] + 40, 127), INK, a) for q, a in ((im, (9, 7)), (SHADED, (6, 5))))
p[(np.abs(p.astype(int) - SHADED).sum(axis=2) > 0)] += 1
px, new = seen(tip_im, p, box, "SALT MINE")
check(px == 0 and (new == p).all(), f"... a drawn thing the eraser took a little of, a letter's width away from the words: it stays ({px} px)")
small_im, small_on = lettered(SHADED, "SALT MINE", 120, 110, 24)
small = round_(small_on, left=40, right=40)
p = SHADED.copy()
for q, col in ((small_im, INK), (p, [v + 2 for v in INK])):
    cv2.line(q, (small[0] + 4, 124), (small[2] - 5, 124), tuple(col), 3)
px, new = seen(small_im, p, small, "SALT MINE")
check(px == 0 and (new == p).all(), f"a drawn line under all the letters, all of it painted anew by the eraser: it stays ({px} px)")
drop = spot(SHADED, (box[2] + 6, 127), INK, (5, 9))
for near, goes in ((-14, True), (-11, False)):
    drop_im, p = spot(im, (box[2] + 6, 127), INK, (5, 9)), spot(drop, (box[2] + near, 127), DARK, (7, 5))
    px, new = seen(drop_im, p, box, "SALT MINE")
    check(px > 0 and off(new, drop, 30) == 0 if goes else px == 0 and (new == p).all(),
          f"... one {8 if goes else 5} px beside a drawn black drop: {'it goes, the drop stays whole' if goes else 'nobody can tell, both stay'} ({px} px)")
for more in ("", ", a dark drawing near it"):
    line_im = SHADED.copy()
    cv2.line(line_im, (box[2] - 60, 127), (box[2] + 70, 127), tuple(int(v) for v in SHADED[127, last[0]].astype(int) - 12), 2)
    if more:
        cv2.rectangle(line_im, (box[2] - 60, 141), (box[2] + 70, 200), INK, -1)
    p = spot(line_im, last, DARK)
    px, new = seen(np.where(on[..., None], im, line_im), p, box, "SALT MINE")
    check(px == 0 and (new == p).all(), f"... one on a pale drawn line that goes on beside the words{more}: no hole in the line ({px} px)")
frame_im, p = lettered(SHADED, "NO", 220, 110, 52)[0], SHADED.copy()
for q in (frame_im, p):
    cv2.rectangle(q, (150, 50), (380, 230), INK, 4)
px, new = seen(frame_im, p, [146, 46, 385, 235], "NO")
check(px == 0 and (new == p).all(), f"a drawn frame round one short word, all of it in the box: it stays ({px} px)")
for what, text, size, shape in (("an underline, a letter's foot on it", "SALT", 60, [(118, 166), (270, 166)]),
                                ("a close frame round one large letter that touches it", "S", 120, [(112, 92), (196, 92), (196, 222), (112, 222), (112, 92)])):
    under, on_ = lettered(SHADED, text, 120, 110 if size == 60 else 90, size)
    p = SHADED.copy()
    for q in (under, p):
        cv2.polylines(q, [np.array(shape)], False, INK, 4)
    joint = [(150, 140, 156, 166), (150, 90, 156, 120)][size == 120]
    under[joint[1]:joint[3], joint[0]:joint[2]] = INK
    px, new = seen(under, p, [106, 86, 290 if size == 60 else 202, 176 if size == 60 else 228], text)
    check(px == 0 and (new == p).all(), f"{what}: it stays ({px} px)")
under, p = lettered(SHADED, "NO", 220, 110, 52)[0], SHADED.copy()
for q in (under, p):
    cv2.line(q, (205, 162), (325, 162), INK, 4)
under[140:162, 226:231] = INK
px, new = seen(under, p, [146, 46, 385, 235], "NO")
check(px == 0 and (new == p).all(), f"a line under a short word that touches it, the box far larger than both: it stays ({px} px)")
px, new = seen(im, SHADED, box, "SALT MINE")
check(px == 0 and (new == SHADED).all(), "a clean erase: nothing painted")
px, new = seen(im, im, box, "SALT MINE")
check(px == 0 and (new == im).all(), "nothing was erased: nothing painted")

check.done()
