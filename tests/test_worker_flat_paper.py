# SPDX-License-Identifier: AGPL-3.0-only
"""worker/inpaint.flat_paper: a white balloon without a drawn outline that stands on the white gap between two panels, or whose map holds a piece of the
pale ground beside its tail, stays white when its words go: the eraser model never gets its paper, also where two balloons touch or a tail joins them.
Balloons with dots, a colour run or a painting that shines through go to the model as before; a text that stays keeps its pixels. Drawn test pages
with made-up words only, no model.
Usage: <python> tests/test_worker_flat_paper.py"""
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402
from transapp.worker import inpaint as ip  # noqa: E402

cv2.setNumThreads(1)
check = pagekit.Checker()


def say(name, ok, seen=""):
    check(bool(ok), f"{name} ({seen})" if seen != "" else name)


W, H = 700, 900
GAP = (430, 462)   # the white gap between the two panels
FONT = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "BalsamiqSans-Regular.ttf"), 30)
DRAWN = (96, 128, 88)   # what the stand-in for the eraser model paints: a piece of the drawing
PALE = (241, 238, 223)


def ground():
    """Two painted panels (soft colour waves) on a white page."""
    y, x = np.mgrid[:H, :W].astype(np.float32)
    im = np.stack([120 + 40 * np.sin(x / 60) + 25 * np.sin(y / 37), 140 + 35 * np.sin(x / 45 + 1), 110 + 40 * np.cos(y / 50)], axis=2)
    im[GAP[0]:GAP[1]] = 255
    return im.clip(0, 255).astype(np.uint8)


def oval(cx, cy, rx, ry):
    m = np.zeros((H, W), np.uint8)
    cv2.ellipse(m, (cx, cy), (rx, ry), 0, 0, 360, 1, -1)
    return m > 0


def tail(points, wide):
    m = np.zeros((H, W), np.uint8)
    cv2.polylines(m, [np.array(points, np.int32)], False, 1, wide)
    return m > 0


def words(im, cx, cy, lines, soft=0.8):
    """The lines, black with a soft edge, centred. -> (the picture, their box)"""
    p = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(p)
    for i, t in enumerate(lines):
        d.text((cx, cy + (i - (len(lines) - 1) / 2) * 40), t, font=FONT, fill=255, anchor="mm")
    a = cv2.GaussianBlur(np.array(p), (0, 0), soft).astype(np.float32)[..., None] / 255
    ys, xs = np.nonzero(a[..., 0] > 0.02)
    return (im * (1 - a)).round().astype(np.uint8), [int(xs.min()) - 6, int(ys.min()) - 6, int(xs.max()) + 7, int(ys.max()) + 7]


def erase(im, maps, texts, stay=(), more=0, fill=0):
    """`maps`: one per balloon; `texts`: (box, balloon). The text masks are whole boxes, as the reader gives them, `more` px wider than the texts';
    `fill`: no boxes, the text's balloon up to that many px from its edge.
    -> (the page after, white places the model was given, places it was given)"""
    blab, tlab = np.zeros((H, W), np.uint8), np.zeros((H, W), np.int32)
    for i, m in enumerate(maps):
        blab[m] = i + 1
    blocks = []
    for i, (b, bi) in enumerate(texts):
        if fill:
            tlab[cv2.erode(maps[bi].astype(np.uint8), np.ones((2 * fill + 1, 2 * fill + 1), np.uint8)) > 0] = i + 1
        else:
            tlab[b[1] - more:b[3] + more, b[0] - more:b[2] + more] = i + 1
        blocks.append(dict(id=i + 1, bbox=list(b), kind="text", bubble=bi, src="", vertical=False))
    bubbles = []
    for m in maps:
        ys, xs = np.nonzero(m)
        bubbles.append(dict(bbox=[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], score=0.9))
    if len(maps) == 2:
        bubbles[0]["pair"], bubbles[1]["pair"] = 1, 0
    ids = [b["id"] for b in blocks if b["id"] not in stay]
    r = max(2, int(round(0.0035 * H)))
    given = [0, 0]

    def model(img, mask):
        given[0] += int((mask & (img.min(axis=2) > 245)).sum())
        given[1] += int(mask.sum())
        return np.where(mask[..., None], np.array(DRAWN, np.uint8), img)

    lay = dict(w=W, h=H, blocks=blocks, bubbles=bubbles, units=[])
    out, _ = ip.erase_picture(im, lay, tlab, blab, ip.dilate(np.isin(tlab, ids), r), ids, model)
    return out, given[0], given[1]


def white_lost(out, shape):
    """Places of the balloon, well inside, that are not its white after the erase (a soft grey rest of a letter counts, too)."""
    return int((np.abs(out.astype(int) - 255).sum(axis=2)[cv2.erode(shape.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0] > 9).sum())


# ---- one balloon over the white gap, pale ground beside its tail on the map
one = oval(300, 440, 190, 105)
arm = tail([(420, 520), (450, 570), (440, 620)], 18)
wedge = np.zeros((H, W), bool)
wedge[330:400, 440:500] = True
wedge &= ~one
pic = ground()
pic[wedge] = PALE
pic[one | arm] = 255
pic, box = words(pic, 300, 440, ["OVER THE HILL", "THE LANTERNS", "WAIT FOR US"])
out, white, _n = erase(pic, [one | arm | wedge], [(box, 0)])
say("a balloon on the white gap between two panels: the eraser model gets none of its white", white == 0, white)
say("... it is all white afterwards, without a grey rest of a letter", white_lost(out, one | arm) == 0, white_lost(out, one | arm))
say("... the pale ground its map holds stays as it was", np.array_equal(out[wedge], pic[wedge]))
off = ~(one | arm)
off[box[1] - 8:box[3] + 8, box[0] - 8:box[2] + 8] = False
say("... and so does the drawing", np.array_equal(out[off], pic[off]))

# ---- its text box reaches over its edge: the paper stays white, only the rest is the model's
wide = [box[0] - 60, box[1] - 4, box[2] + 60, box[3] + 4]
out, white, _n = erase(pic, [one | arm | wedge], [(wide, 0)])
say("a text box over the balloon's edge: white all the same", white_lost(out, one) == 0, white_lost(out, one))
high = [box[0], one.nonzero()[0].min() - 14, box[2], box[3]]
out, white, n = erase(pic, [one | arm | wedge], [(high, 0)])
say("a text box over its upper edge: white all the same", white_lost(out, one) == 0, white_lost(out, one))
say("... and the drawing under that box, where no letter stands, stays as it was: nothing for the model", np.array_equal(out[~one], pic[~one]) and n == 0, (int((out[~one] != pic[~one]).any(axis=1).sum()), n))
at = (box[2] + 34, 440)   # (a letter of the line that stands past the edge, on the drawing)
odd = pic.copy()
cv2.putText(odd, "O", (at[0], at[1] + 12), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 4, cv2.LINE_AA)
out, white, n = erase(odd, [one | arm | wedge], [([box[0], box[1], box[2] + 80, box[3]], 0)])
say("... but a letter past the edge goes, the model paints it as before", n > 200 and out[440 - 14:440 + 14, at[0]:at[0] + 26].min() > 40, (n, int(out[440 - 14:440 + 14, at[0]:at[0] + 26].min())))

# ---- the drawing beside it has the letters' colour: dark stripes that run on out of the text's box are no letters
odd = pic.copy()
bars = ((np.mgrid[:H, :W].sum(axis=0) % 44) < 13) & ~(one | arm | wedge)
bars[GAP[0]:GAP[1]] = False
odd[bars] = 0
wide = [one.nonzero()[1].min() - 12, box[1], one.nonzero()[1].max() + 12, one.nonzero()[0].max() + 12]
out, white, n = erase(odd, [one | arm | wedge], [(wide, 0)])
say("black stripes beside the balloon, under its text's box: they stay as drawn, nothing for the model", np.array_equal(out[bars], odd[bars]) and n == 0, (int((out[bars] != odd[bars]).any(axis=1).sum()), n))
say("... the balloon all white", white_lost(out, one) == 0, white_lost(out, one))

# ---- a row of letters that stand so close that the app takes their lower half for a caption's drawn frame
blank = ground()
blank[wedge] = PALE
blank[one | arm] = 255
low = blank.copy()
for y0 in (400, 446):
    for x0 in range(230, 230 + 10 * 14, 14):   # block letters E, 12 px wide, 2 px apart
        low[y0:y0 + 14, x0:x0 + 3] = 0
        for y1 in (y0, y0 + 5, y0 + 11):
            low[y1:y1 + 3, x0:x0 + 12] = 0


def framed(im, b):
    tm = np.zeros((H, W), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    return ip.frame_protect(im, tm, b, 3) is not None


tight = [228, 404, 370, 457]
say("(the look for a frame takes such rows for one)", framed(low, tight))
out, white, _n = erase(low, [one | arm | wedge], [(tight, 0)])
say("... all their letters go, the balloon is white", white == 0 and white_lost(out, one) == 0, (white, white_lost(out, one)))
line = blank.copy()
cv2.rectangle(line, (151, 381), (448, 498), (0, 0, 0), 3)
line[420:460, 440:460] = 255   # (open on one side: the paper runs on through it)
line, _b = words(line, 300, 440, ["TELL ME", "ONCE MORE"], soft=0.5)
tight = [146, 376, 454, 504]
say("(a drawn frame open on one side is a frame to it, too)", framed(line, tight))
out, _w, _n = erase(line, [one | arm | wedge], [(tight, 0)])
say("... and it stays", (out[381, 160:440] < 90).all() and (out[498, 160:440] < 90).all() and (out[390:490, 151] < 90).all(), [int(v.max()) for v in (out[381, 160:440], out[498, 160:440], out[390:490, 151])])

dash = blank.copy()
for x0 in range(151, 440, 24):
    dash[380:384, x0:x0 + 22] = dash[497:501, x0:x0 + 22] = 0
for y0 in range(381, 490, 24):
    dash[y0:y0 + 22, 151:154] = dash[y0:y0 + 22, 446:449] = 0
dash, _b = words(dash, 300, 440, ["TELL ME", "ONCE MORE"], soft=0.5)
tight = [148, 378, 452, 502]
say("(a frame of dashes 2 px apart is a frame to it as well)", framed(dash, tight))
was = (dash.max(axis=2) < 60)
was[395:487, 165:435] = False
out, _w, _n = erase(dash, [one | arm | wedge], [(tight, 0)])
say("... and it stays", (out[was].max(axis=1) < 90).mean() > 0.95, round(float((out[was].max(axis=1) < 90).mean()), 3))

# ---- a ragged balloon on the drawing, its text mask wider than the text's box: its rim shows the drawing, its paper is found
turn = np.linspace(0, 2 * np.pi, 72, endpoint=False)
far = np.where(np.arange(72) % 2 == 0, 1.0, 0.86)
burst = np.zeros((H, W), np.uint8)
cv2.fillPoly(burst, [np.stack([300 + 180 * far * np.cos(turn), 210 + 75 * far * np.sin(turn)], axis=1).round().astype(np.int32)], 1)
burst = burst > 0
pic = ground()
pic[burst] = 255
pic, box = words(pic, 300, 210, ["WHO TOOK IT ?!"])
hull = np.zeros((H, W), np.uint8)
cv2.ellipse(hull, (300, 210), (176, 72), 0, 0, 360, 1, -1)
out, white, _n = erase(pic, [burst | hull > 0], [(box, 0)], more=22)
say("a ragged balloon, the mask wider than the text's box: the model gets hardly any of its white (only right beside a dip of the drawing)", white < 400, white)
say("... all white afterwards", white_lost(out, burst) == 0, white_lost(out, burst))

# ---- a small balloon wholly under its text's box is no outline of its letters; the light outline of letters on a drawing is no balloon
small = oval(300, 200, 125, 48)
pic = ground()
pic[small] = 255
pic, box = words(pic, 300, 200, ["SO SMALL"])
over = [165, 140, 435, 260]
for name, whose in (("", 0), (", its words filed under no balloon", None)):
    out, white, n = erase(pic, [small], [(over, whose)])
    say(f"a small balloon wholly under its text's box{name}: the model gets none of its white", white == 0, white)
    say("... all white afterwards", white_lost(out, small) == 0, white_lost(out, small))
p = Image.new("L", (W, H), 0)
ImageDraw.Draw(p).text((300, 200), "KRRRASH", font=ImageFont.truetype(FONT.path, 72), fill=255, anchor="mm", stroke_width=7)
q = Image.new("L", (W, H), 0)
ImageDraw.Draw(q).text((300, 200), "KRRRASH", font=ImageFont.truetype(FONT.path, 72), fill=255, anchor="mm")
halo = np.array(p) > 127
pic = ground()
pic[halo] = 255
pic[np.array(q) > 127] = 0
ys, xs = np.nonzero(halo)
got = ip.flat_paper(pic, halo, halo, np.zeros((H, W), bool), 5) if hasattr(ip, "flat_paper") else None
say("the light outline of letters on a drawing is no balloon", got is None, got is not None)

# ---- two balloons that touch, and two that a tail joins
up, low = oval(270, 330, 180, 90), oval(380, 480, 190, 85)
both = up | low
pic = ground()
beside = np.zeros((H, W), bool)
beside[250:385, 400:540] = True
beside &= ~both
pic[beside] = PALE
pic[both] = 255
pic, b1 = words(pic, 250, 315, ["THE RIVER", "HAS TWO NAMES"])
pic, b2 = words(pic, 390, 500, ["AND NOBODY", "TOLD THE FISH"])
first = up & ~(low & (np.mgrid[:H, :W][0] > 410))
out, white, _n = erase(pic, [first | beside, both & ~first], [(b1, 0), (b2, 1)])
say("two balloons that touch: the model gets none of their white", white == 0, white)
say("... both all white afterwards", white_lost(out, both) == 0, white_lost(out, both))

up, low = oval(280, 170, 170, 85), oval(320, 445, 190, 90)
join = tail([(280, 240), (310, 290), (270, 330), (300, 380)], 20)
side = np.zeros((H, W), bool)
side[270:352, 320:420] = True
side &= ~(up | low | join)
pic = ground()
pic[side] = PALE
pic[up | low | join] = 255
pic, b1 = words(pic, 280, 170, ["A KETTLE", "SINGS TWICE"])
pic, b2 = words(pic, 320, 445, ["ONCE FOR TEA", "ONCE FOR RAIN"])
mine = np.mgrid[:H, :W][0] < 270
out, white, _n = erase(pic, [up | join & mine, low | join & ~mine | side], [(b1, 0), (b2, 1)])
say("two balloons a tail joins: the model gets none of their white", white == 0, white)
say("... both and the tail all white afterwards", white_lost(out, up | low | join) == 0, white_lost(out, up | low | join))
say("... the pale ground beside the tail stays", np.array_equal(out[side], pic[side]))

# ---- two joined balloons with a drawn outline, their text masks fill them up to the rim: the clean paper is no ink the fill missed
up, low = oval(300, 170, 120, 95), oval(310, 330, 90, 80)
both = up | low
pic = ground()
pic[ip.dilate(both, 5)] = 0
pic[both] = 255
pic, b1 = words(pic, 300, 165, ["A KETTLE", "SINGS"])
pic, b2 = words(pic, 310, 335, ["TWICE"])
first = np.mgrid[:H, :W][0] < 258
maps = [ip.dilate(both, 3) & first, ip.dilate(both, 3) & ~first]
out, white, n = erase(pic, maps, [(b1, 0), (b2, 1)], fill=6)
say("two joined balloons, the masks fill them up to the drawn outline: the model gets none of their white", white == 0, white)
say("... both all white afterwards", white_lost(out, both) == 0, white_lost(out, both))

# ---- two joined balloons, thin writing (mostly soft edge), and the cut between them runs along the top of a letter of the lower one
up, low = oval(270, 330, 180, 90), oval(330, 480, 190, 85)
both = up | low
side = np.zeros((H, W), bool)
side[500:600, 420:560] = True
side &= ~both
for soft in (0.5, 0.9, 1.3):
    pic = ground()
    pic[side] = PALE
    pic[both] = 255
    pic, b1 = words(pic, 250, 315, ["THE BAKER", "WAKES AT TWO"], soft)
    pic, b2 = words(pic, 330, 480, ["NO BREAD", "BEFORE SUNRISE"], soft)
    ink = (pic.astype(int).sum(axis=2) < 380) & both
    row = b2[1] + int(np.nonzero(ink[b2[1]:b2[3], b2[0]:b2[2]].any(axis=1))[0][0])
    first = np.mgrid[:H, :W][0] <= row
    out, white, _n = erase(pic, [both & first, both & ~first | side], [(b1, 0), (b2, 1)])
    stays = int((ink & (np.abs(out.astype(int) - pic).sum(axis=2) < 30)).sum())
    say(f"thin writing that touches the cut between two joined balloons (edge {soft}): no letter of it stays", stays == 0, stays)

# ---- thin writing in a balloon that runs out into the white gap, a dark streak of the drawing under the corner of its box: the drawing stays
alone = oval(300, 400, 150, 70)
side = np.zeros((H, W), bool)
side[330:400, 420:480] = True
side &= ~alone
for soft in (0.9, 1.3):
    pic = np.zeros((H, W, 3), np.uint8) + np.array((158, 112, 58), np.uint8)
    pic[side] = PALE
    pic[GAP[0]:GAP[1]] = 255
    pic[alone] = 255
    pic, _box = words(pic, 300, 400, ["THE BAKER", "WAKES AT TWO"], soft)
    box = [177, 351, 422, 446]
    pic[354:364, 180:185] = (46, 24, 20)
    out, _w, _n = erase(pic, [alone | side], [(box, 0)])
    lost = int((np.abs(out.astype(int) - pic).sum(axis=2) > 24)[~ip.dilate(alone | side, 2)].sum())
    say(f"thin writing beside a dark streak of the drawing (edge {soft}): the drawing stays", lost == 0, lost)

# ---- a coloured paper, the same way
pic = ground()
pic[wedge] = PALE
pic[one] = (250, 226, 170)
pic[GAP[0]:GAP[1]][:, :120] = (250, 226, 170)
pic, box = words(pic, 300, 440, ["OVER THE HILL", "THE LANTERNS", "WAIT FOR US"])
out, _w, n = erase(pic, [one | wedge], [(box, 0)])
deep = cv2.erode(one.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
say("a coloured paper keeps its colour", int((np.abs(out.astype(int) - (250, 226, 170)).sum(axis=2)[deep] > 9).sum()) == 0 and n == 0, n)

# ---- a text that stays
pic = ground()
pic[wedge] = PALE
pic[one] = 255
pic, b1 = words(pic, 290, 395, ["THE LANTERNS"])
pic, b2 = words(pic, 300, 485, ["STAY LIT"])
out, white, _n = erase(pic, [one | wedge], [(b1, 0), (b2, 0)], stay=(2,))
z = np.s_[b2[1]:b2[3], b2[0]:b2[2]]
say("a text that stays keeps every pixel, the other one goes", np.array_equal(out[z], pic[z]) and out[b1[1]:b1[3], b1[0]:b1[2]].min() >= 246, int(out[b1[1]:b1[3], b1[0]:b1[2]].min()))

# ---- no flat paper: the model as before
y, x = np.mgrid[:H, :W]
dots = ((x % 9 - 4) ** 2 + (y % 9 - 4) ** 2 <= 5)[..., None]
grounds = {
    "dots": np.where(dots, np.uint8(150), np.uint8(255)),
    "a colour run": np.stack([255 - (x - 110).clip(0, 380) * 0.45, 255 - (x - 110).clip(0, 380) * 0.3, 255 - 0 * x], axis=2),
    "a painting that shines through": 0.55 * 255 + 0.45 * np.stack([128 + 110 * np.sin(x / 23.0), 128 + 110 * np.sin(y / 19.0), 128 + 90 * np.sin((x + y) / 31.0)], axis=2),
}
for name, g in grounds.items():
    pic = ground()
    pic[wedge] = PALE
    pic[one] = np.broadcast_to(g, (H, W, 3))[one].astype(np.uint8)
    pic, box = words(pic, 300, 440, ["OVER THE HILL", "THE LANTERNS", "WAIT FOR US"])
    blab = one | wedge
    own = np.zeros((H, W), bool)
    own[box[1] - 4:box[3] + 4, box[0] - 4:box[2] + 4] = True
    got = ip.flat_paper(pic, blab, own, np.zeros((H, W), bool)) if hasattr(ip, "flat_paper") else None
    out, _w, n = erase(pic, [blab], [(box, 0)])
    say(f"a balloon with {name}: no flat paper, the model paints it as before", got is None and n > 2000, (got is not None, n))

# ---- nothing of the map is this balloon's own: no look, no crash
if hasattr(ip, "flat_paper"):
    everything = np.ones((H, W), bool)
    say("a map that belongs to others altogether: no flat paper", ip.flat_paper(pic, one, one, everything) is None)

check.done()
