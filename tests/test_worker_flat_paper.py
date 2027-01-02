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


def erase(im, maps, texts, stay=(), more=0, fill=0, paint=None):
    """`maps`: one per balloon; `texts`: (box, balloon). The text masks are whole boxes, as the reader gives them, `more` px wider than the texts';
    `fill`: no boxes, the text's balloon up to that many px from its edge; `paint`: another stand-in for the model.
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
        if paint is not None:
            return paint(img, mask)
        return np.where(mask[..., None], np.array(DRAWN, np.uint8), img)

    lay, told = dict(w=W, h=H, blocks=blocks, bubbles=bubbles, units=[]), set()
    out, _ = ip.erase_picture(im, lay, tlab, blab, ip.dilate(np.isin(tlab, ids), r), ids, model, told=told)
    erase.last = lay, tlab, blab, out, told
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
at = (box[2] + 34, 440)   # (a letter of the line close to the edge)
odd = pic.copy()
cv2.putText(odd, "O", (at[0], at[1] + 12), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (0, 0, 0), 4, cv2.LINE_AA)
out, white, n = erase(odd, [one | arm | wedge], [([box[0], box[1], box[2] + 80, box[3]], 0)])
say("... and a letter close to the edge goes, the balloon white, the drawing beside it as it was", white_lost(out, one) == 0 and np.array_equal(out[~one], pic[~one]), (white_lost(out, one), int((out[~one] != pic[~one]).any(axis=1).sum())))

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

# ---- the reader's box is larger than its balloon: the balloon keeps its shape, the drawing beside its curve and its tail stay as drawn
def carried(img, mask):
    """A stand-in that does what the eraser model does beside a balloon: it goes on with what is round the hole, the balloon's white, too."""
    return cv2.inpaint(np.ascontiguousarray(img), mask.astype(np.uint8), 5, cv2.INPAINT_TELEA)


def kept_shape(name, pic, maps, texts, shape, tails=None):
    """All words gone, the balloon(s) `shape` white, everything else (the `tails`, too) as drawn, to the pixel."""
    out, _w, _n = erase(pic, maps, texts, paint=carried)
    hurt = (out != pic).any(axis=2) & ~shape
    say(f"{name}: the words go, the balloon is white", white_lost(out, shape) == 0, white_lost(out, shape))
    say("... the drawing beside it stays as drawn", not (hurt & ~tails).any() if tails is not None else not hurt.any(), int((hurt & ~tails).sum() if tails is not None else hurt.sum()))
    if tails is not None:
        say("... and so does its tail", not (hurt & tails).any(), int((hurt & tails).sum()))
    return out


def mist():
    """The drawing in very pale colours, hatched with thin lines: a dark one is seen as a drawn line (past_outline) or as
    lost (drawing_lost), this one by neither."""
    im = 230 + ground().astype(np.int32) * 10 // 255
    im[(np.mgrid[:H, :W].sum(axis=0) % 14) < 5] -= 22
    return im.astype(np.uint8)


solo = oval(260, 210, 170, 78)
bolt = np.zeros((H, W), np.uint8)   # a tail like a flash of lightning, beside the balloon and not on its map
cv2.fillPoly(bolt, [np.array([[424, 190], [462, 214], [458, 196], [520, 236], [472, 218], [476, 232], [420, 214]], np.int32)], 1)
bolt = (bolt > 0) & ~solo
pic = mist()
pic[solo | bolt] = 255
pic, box = words(pic, 284, 210, ["A KETTLE SINGS", "TWICE A DAY"])   # (as close to the edge as on a real page: the careful way gives up)
kept_shape("a text box that reaches from the balloon over its tail", pic, [solo], [([box[0], box[1], 508, box[3]], 0)], solo, bolt)
kept_shape("a text box over all four of its sides", pic, [solo], [([80, 122, 508, 298], 0)], solo, bolt)
lay, tlab, blab, out, told = erase.last
lay["units"] = [dict(id=1, blocks=[1], bubble=0, kind="text", bbox=lay["blocks"][0]["bbox"])]
rep = ip.measure(lay, tlab, blab, lay["units"], tlab < 0, pic, out, told)["1"]
say("... and the report takes no drawing that stayed for a letter that did", told == {1} and "fault" not in rep and rep["same"] < 0.05, (told, rep))
kept_shape("a text box whose corners reach a little past its curve", pic, [solo], [([box[0] - 4, 160, box[2] + 4, box[3]], 0)], solo, bolt)

up, low = oval(250, 200, 170, 74), oval(400, 318, 190, 82)
both = up | low
pic = mist()
pic[both] = 255
pic, b1 = words(pic, 270, 190, ["THE RIVER HAS", "TWO NAMES"])
pic, b2 = words(pic, 425, 325, ["AND NOBODY EVER", "TOLD THE FISH"])
first = up & ~low
kept_shape("two joined balloons, each text box over the corner beside its curve", pic, [first, low], [([b1[0] - 26, 118, 424, b1[3]], 0), ([b2[0] - 40, b2[1] - 4, 594, 404], 1)], both)
short = [b2[0] + 34, b2[1], 594, b2[3]]   # (its first letters stand outside the box)
out, _w, _n = erase(pic, [first, low], [([b1[0] - 26, 118, 424, b1[3]], 0), (short, 1)], paint=carried)
say("... a letter that the box leaves out changes nothing in that", np.array_equal(out[~both], pic[~both]), int((out != pic).any(axis=2)[~both].sum()))

# ---- a drawing nearly as light as the balloon's white: it is no paper of the balloon, and the old letters do not show in its colour and pattern
faint = 230 + ground().astype(np.int32) * 10 // 255
faint[(np.mgrid[:H, :W].sum(axis=0) % 14) < 5] -= 4
faint = faint.astype(np.uint8)
faint[solo] = 255
faint, box = words(faint, 284, 210, ["A KETTLE SINGS", "TWICE A DAY"])
kept_shape("a balloon in a drawing nearly as light as itself", faint, [solo], [([80, 122, 508, 298], 0)], solo)

# ---- letters at the balloon's edge and past its map are letters all the same
for name, tone in (("black", (0, 0, 0)), ("red, in a text of black ones", (200, 24, 30))):
    pic = mist()
    pic[solo] = 255
    pic, box = words(pic, 250, 210, ["A KETTLE SINGS", "TWICE A DAY"])
    clean = pic.copy()
    cv2.putText(pic, "N", (416, 222), cv2.FONT_HERSHEY_SIMPLEX, 1.1, tone, 4, cv2.LINE_AA)
    if tone[0]:
        cv2.putText(pic, "NO", (330, 262), cv2.FONT_HERSHEY_SIMPLEX, 0.8, tone, 4, cv2.LINE_AA)
    letter = np.abs(pic.astype(int) - clean).sum(axis=2) > 150
    out, _w, _n = erase(pic, [solo], [([box[0], box[1], 456, box[3] + 14], 0)], paint=carried)
    left = letter & (np.abs(out.astype(int) - pic).sum(axis=2) < 45)
    say(f"a letter across the balloon's edge ({name}): nothing of it stays", (letter & ~solo).sum() > 60 and left.sum() == 0, (int((letter & ~solo).sum()), int(left.sum())))
pic = mist()
pic[solo] = 255
pic, box = words(pic, 260, 210, ["A KETTLE SINGS", "TWICE A DAY"])
part = solo & (np.mgrid[:H, :W][1] < box[2] - 40)
out, _w, _n = erase(pic, [part], [(box, 0)], paint=carried)
say("a map that stops short of the last letters: they go, too", white_lost(out, solo) == 0, white_lost(out, solo))

# ---- where the cut has no business: letters' own shapes, a dark balloon, a drawn outline, dots
none = np.zeros((H, W), bool)
whole = np.zeros((H, W), bool)
whole[122:298, 80:508] = True
pic = mist()
pic[solo] = 255
pic, box = words(pic, 260, 210, ["A KETTLE SINGS", "TWICE A DAY"])
say("past_paper cuts a box over the balloon's edge there, never its paper", (ip.past_paper(pic, whole, solo, 3, none)[0] & ~solo).sum() > 5000 and not (ip.past_paper(pic, whole, solo, 3, none)[0] & solo).any())
say("... a mask of letter shapes: nothing", ip.past_paper(pic, ip.dilate((pic.sum(axis=2) < 200) & solo, 2) | whole & ip.dilate(solo, 9) & ~ip.dilate(solo, 7), solo, 3, none) is None)
night = mist()
night[solo] = 24
night[(pic.sum(axis=2) < 300) & solo] = 250
say("... a dark balloon: nothing", ip.past_paper(night, whole, solo, 3, none) is None)
rings = pic.copy()
rings[np.broadcast_to(dots, (H, W, 3)) & solo[..., None] & (pic.sum(axis=2) > 700)[..., None]] = 150
say("... a balloon with dots: nothing", ip.past_paper(rings, whole, solo, 3, none) is None)

# ---- the same box over a balloon with a drawn outline: the outline and what is round it stay as well
lined = mist()
lined[ip.dilate(solo, 4)] = 0
lined[solo] = 255
lined, box = words(lined, 256, 210, ["A KETTLE SINGS", "TWICE A DAY"])
kept_shape("a balloon with a drawn outline", lined, [solo], [([80, 122, 508, 298], 0)], solo)
# (a bold letter across that outline is one mark with it, and the outline runs on past the box: the letter goes all the same)
pic = lined.copy()
cv2.putText(pic, "B", (240, 306), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 0, 0), 9, cv2.LINE_AA)
letter = np.abs(pic.astype(int) - lined).sum(axis=2) > 150
out, _w, _n = erase(pic, [solo], [([90, 130, 440, 318], 0)], paint=carried)
left = letter & (np.abs(out.astype(int) - pic).sum(axis=2) < 45)
say("... a letter across that outline goes, too", (letter & ~solo).sum() > 200 and left.sum() <= letter.sum() // 12, (int(letter.sum()), int((letter & ~solo).sum()), int(left.sum())))

# ---- a balloon on an old scan: its paper is no even one, it gets the grain of the same paper round it, with a pale print among that as well
speck = cv2.GaussianBlur(np.random.default_rng(3).normal(0, 1, (H, W, 3)).astype(np.float32), (0, 0), 0.9)
speck = speck / speck.std() * 5
scan = np.full((H, W, 3), (233, 199, 153), np.float32)
scan[(np.mgrid[:H, :W].sum(axis=0) % 160) < 50] -= 16   # (the pale print: 48 off the paper)
scan[ip.dilate(solo, 3)] = (64, 50, 44)
scan[solo] = (233, 199, 153)
scan = (scan + speck).round().clip(0, 255).astype(np.uint8)
scan, box = words(scan, 270, 210, ["A KETTLE SINGS", "TWICE A DAY"])
out, _w, _n = erase(scan, [solo], [([118, 122, 508, 298], 0)], paint=carried)
fine = [(a.astype(np.float32) - cv2.GaussianBlur(a.astype(np.float32), (0, 0), 4))[ip.dilate(~solo, 12) == 0].std() for a in (out, np.full((H, W, 3), (233, 199, 153), np.float32) + speck)]
say("a balloon on an old scan keeps its paper's grain where the words were", fine[0] > 0.6 * fine[1], [round(float(v), 2) for v in fine])

# ---- dark grains of the drawing in the letters' colour are no letters, and nothing is cut out of the middle of the balloon
ink = np.array((92, 72, 62))
pic = np.full((H, W, 3), (128, 136, 104), np.uint8)
pic[np.isin(np.mgrid[:H, :W][0] % 17, (0, 1, 2, 3)) & np.isin(np.mgrid[:H, :W][1] % 23, (0, 1, 2, 3))] = (104, 92, 76)   # (the grains, close to the letters' brown)
pic[solo] = (236, 204, 160)
brown = words(np.full((H, W, 3), 255, np.uint8), 260, 210, ["A KETTLE SINGS", "TWICE A DAY"])[0][..., :1].astype(np.float32) / 255
pic = (pic * brown + ink * (1 - brown)).round().astype(np.uint8)
left = whole & ~ip.dilate(solo, 2) & ~ip.past_paper(pic, whole, solo, 3, none)[0]
say("dark grains of a drawing beside the balloon, in the letters' colour: its edge is cut there all the same", not left.any(), int(left.sum()))
pic[120:160, 82:118] = (226, 222, 214)
pic[126:150, 90:96] = pic[126:132, 90:110] = ink
cut = ip.past_paper(pic, whole, solo, 3, none)[0][126:150, 90:110]
say("... a letter that stands out from the drawing is one, and stays in the mask", not cut[:, :6].any() and not cut[:6].any(), int(cut.sum()))
# (letters with a pale rim run over the balloon's edge onto a dark drawing)
pic = np.full((H, W, 3), (236, 178, 150), np.uint8)
pic[(np.mgrid[:H, :W][1] + np.mgrid[:H, :W][0] // 2) % 90 < 46] = (24, 26, 30)
pic[solo] = 250
black = words(np.full((H, W, 3), 255, np.uint8), 340, 256, ["TWICE A DAY"])[0][..., :1]
pic[ip.dilate(black[..., 0] < 200, 2)] = 250
pic = (pic * (black.astype(np.float32) / 255)).round().astype(np.uint8)
ys, xs = np.nonzero(black[..., 0] < 250)
box = np.zeros((H, W), bool)
box[ys.min() - 5:ys.max() + 6, xs.min() - 5:xs.max() + 6] = True
cut = ip.past_paper(pic, box, solo, 3, none)[0]
n, lab = cv2.connectedComponents(cut.astype(np.uint8), connectivity=8)
lone = [j for j in range(1, n) if not ip.dilate(~solo, 2)[lab == j].any()]
say("letters across the edge: each piece that is cut lies on the drawing, none in the middle of the balloon", (cut & ~solo).sum() > 500 and not lone, (int((cut & ~solo).sum()), len(lone)))

# ---- a black stroke in a narrow gap of the balloon, with nothing but paper round it, is a letter's: it goes
y, x = np.nonzero(solo[200:204])
x0 = int(x.min())
gap = np.zeros((H, W), bool)
gap[200:203, x0 - 2:x0 + 60] = True
pic = np.full((H, W, 3), (196, 214, 236), np.uint8)
pic[solo & ~gap] = 250
black = words(np.full((H, W, 3), 255, np.uint8), 260, 240, ["A KETTLE SINGS", "TWICE A DAY"])[0][..., :1].astype(np.float32) / 255
pic = (pic * black).round().astype(np.uint8)
pic[200:203, x0 + 40:x0 + 54] = 0
box = none.copy()
box[122:298, x0 - 10:508] = True
cut = ip.past_paper(pic, box, solo & ~gap, 3, none)[0]
say("a black stroke in a narrow gap of the balloon, only paper round it: none of it stays", cut is not None and not cut[200:203, x0 + 40:x0 + 54].any() and cut.sum() > 500,
    None if cut is None else (int(cut[200:203, x0 + 40:x0 + 54].sum()), int(cut.sum())))

# ---- two texts on one balloon, the lower one's letters reach 2 px out of its box: the upper one's cut leaves them in the mask
pic = np.full((H, W, 3), (196, 214, 236), np.uint8)
pic[solo] = 250
black = words(np.full((H, W, 3), 255, np.uint8), 260, 190, ["A KETTLE SINGS"])[0][..., :1].astype(np.float32) / 255
lower = words(np.full((H, W, 3), 255, np.uint8), 260, 256, ["TEN"])[0][..., :1].astype(np.float32) / 255
pic = (pic * black * lower).round().astype(np.uint8)
ys, xs = np.nonzero(lower[..., 0] < 0.5)
two = none.copy()
two[ys.min() + 2:300, 80:508] = True
one = none.copy()
one[122:ys.min() + 1, 80:508] = True
held = solo & ~ip.dilate(lower[..., 0] < 0.5, 1)   # (a balloon's map can have holes where letters stand)
tops = ip.dilate(one, 3) & ~two & ~ip.dilate(~solo, 6) & (lower[..., 0] < 0.8)
for name, more in (("one balloon", {}), ("... and with the other text named", dict(texts=two))):
    cut = ip.past_paper(pic, one, held, 3, two, **more)[0]
    say(f"the tops of the next text's letters past its box stay in the mask ({name})", cut is not None and tops.sum() > 5 and not (cut & tops).any() and (cut & ~solo).sum() > 500,
        (int(tops.sum()), None if cut is None else (int((cut & tops).sum()), int((cut & ~solo).sum()))))
# (the rows between such a letter's top and its box are on another balloon's map: two balloons joined one above the other)
row, low = none.copy(), two.copy()
row[ys.min() + 1:ys.min() + 3, 80:508] = True
low[:ys.min() + 3] = False
cut = ip.past_paper(pic, one, held & (np.mgrid[:H, :W][0] <= ys.min()), 3, low | row, texts=low)[0]
tops &= ~row
say("... also where another balloon's map lies between them", cut is not None and tops.sum() > 5 and not (cut & tops).any() and (cut & ~solo).sum() > 500,
    (int(tops.sum()), None if cut is None else (int((cut & tops).sum()), int((cut & ~solo).sum()))))
# (that text stands past the balloon, on the drawing: no hole of the map, only `texts` tells)
pic = np.full((H, W, 3), (196, 214, 236), np.uint8)
pic[solo] = 250
sign = np.zeros((H, W), bool)
sign[140:176, 84:87] = sign[170:176, 78:96] = True
pic = (pic * black).round().astype(np.uint8)
pic[sign] = 0
box = none.copy()
box[142:182, 70:100] = True
one = none.copy()
one[60:140, 60:508] = one[60:240, 104:508] = True
cut = ip.past_paper(pic, one, solo, 3, box, texts=box)[0]
tops = sign & ~box
say("... and those of a text on the drawing beside the balloon", cut is not None and not (cut & tops).any() and (cut & ~solo).sum() > 500,
    (int(tops.sum()), None if cut is None else (int((cut & tops).sum()), int((cut & ~solo).sum()))))

# ---- a small dot where the maps of two joined balloons meet: no half of it stays, wherever the seam runs
yy, xx = np.mgrid[:H, :W]
one = none.copy()
one[122:270, 80:508] = True
for big in (3, 4, 6):
    spot = np.zeros((H, W), np.float32)
    spot[240:240 + big, 330:330 + big] = 1
    spot = np.minimum(1, cv2.GaussianBlur(spot, (3, 3), 0) * 1.2)[..., None]
    pic = np.full((H, W, 3), (196, 214, 236), np.uint8)
    pic[solo] = 250
    pic = (pic * black * (1 - spot)).round().astype(np.uint8)
    spot, left = spot[..., 0] > 0.2, []
    for at in range(568, 582):
        second = solo & (xx + yy > at)
        cut = ip.past_paper(pic, one, solo & ~second, 3, second)[0]
        left.append(-1 if cut is None or (cut & ~solo).sum() < 500 else int((cut & spot).sum()))
    say(f"a dot of {big} px on the seam between two balloons' maps: nothing of it stays", spot.sum() > 12 and not any(left), (int(spot.sum()), left))

check.done()
