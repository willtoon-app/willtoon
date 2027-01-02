# SPDX-License-Identifier: AGPL-3.0-only
"""Plain ground that came back smeared (worker/inpaint.py): words on their own even field beside another colour (letters_on_ground), a name
box whose letters touch its frame (drawn_on_paper), a balloon with faint stripes (paper_balloon). No model is loaded: pictures drawn here,
a stand-in paints."""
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
H, W, INK, SMEAR = 300, 520, (20, 18, 24), (190, 120, 60)
NONE = np.zeros((H, W), bool)


def lettered(pic, text, x, y, size, col=INK):
    """-> (the picture with the words, where their ink is)"""
    im, m = Image.fromarray(pic.copy()), Image.new("L", (W, H))
    for p, c in ((im, tuple(col)), (m, 255)):
        ImageDraw.Draw(p).text((x, y), text, font=ImageFont.truetype(FONT, size), fill=c)
    return np.array(im), np.array(m) > 40


def round_(on, m=6):
    ys, xs = np.nonzero(on)
    return [int(xs.min()) - m, int(ys.min()) - m, int(xs.max()) + 1 + m, int(ys.max()) + 1 + m]


def off(a, b, much=60):
    return int((np.abs(a.astype(int) - b).sum(axis=2) > much).sum())


def smear(c, k):
    """A poor painter: whatever it is given comes back in one wrong colour."""
    new = c.copy()
    new[k] = SMEAR
    return new


def erased(im, box, model=smear, balloon=None, more=()):
    """The page's own erase of one text under its box, off a balloon or in the map `balloon`; `more`: the boxes of other texts, off it."""
    tl = np.zeros((H, W), np.int32)
    boxes = [*more, box]
    for i, (x0, y0, x1, y1) in enumerate(boxes, 1):
        part = tl[y0:y1, x0:x1]
        part[part == 0] = i
    bl, bub, kind = np.zeros((H, W), np.uint8), None, "text"
    bubbles = []
    if balloon is not None:
        bl[balloon], bub, kind = 1, 0, "bubble"
        ys, xs = np.nonzero(balloon)
        bubbles = [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}]
    pieces = [{"id": i, "bbox": q, "bubble": None, "kind": "text"} for i, q in enumerate(boxes, 1)]
    pieces[-1].update(bubble=bub, kind=kind)
    lay = {"w": W, "h": H, "bubbles": bubbles, "blocks": [{**p, "vertical": False, "src": "words"} for p in pieces],
           "units": [{**p, "blocks": [p["id"]]} for p in pieces]}
    return ip.erase_picture(im, lay, tl, bl, ip.dilate(tl > 0, 2), [p["id"] for p in pieces], model)[0]


def ground(im, box, avoid=NONE):
    tl = np.zeros((H, W), bool)
    tl[box[1]:box[3], box[0]:box[2]] = True
    return ip.letters_on_ground(im, box, tl, avoid)


# ---- a phone's screen, tilted: words on its coloured bar and on the white field under it, two pieces: the field stays white
screen = np.zeros((H, W, 3), np.uint8) + np.array([120, 124, 130], np.uint8)
cv2.rectangle(screen, (60, 60), (460, 290), (255, 255, 255), -1)
cv2.rectangle(screen, (60, 60), (460, 96), (150, 205, 240), -1)
cv2.rectangle(screen, (60, 60), (460, 290), INK, 3)
cv2.line(screen, (60, 96), (460, 96), INK, 2)
im, bar = lettered(screen, "to: anna", 110, 68, 18)
im, on = lettered(im, "see you", 80, 104, 18)
screen0 = screen.copy()
tilt = cv2.getRotationMatrix2D((260, 150), 10, 1)
screen, im = [cv2.warpAffine(p, tilt, (W, H), borderValue=(120, 124, 130)) for p in (screen, im)]
bar, on = [cv2.warpAffine(p.astype(np.uint8) * 255, tilt, (W, H)) > 90 for p in (bar, on)]
box = round_(on)   # (a level box round tilted words: its corner lies over the bar and its line)
new = erased(im, box, more=[round_(bar)])
check(off(new, screen) == 0, f"words on a white field, the box over the bar's line: white, the line and the bar stand ({off(new, screen)} px)")
check(ground(im, box) is not None, "... by the field's own colour")
check(ground(im, box, ip.dilate(on, 1)) is None, "... not where they are a text that stays")

seen, real = [], ip.letters_on_ground


def watched(c, k):
    seen.append((c.copy(), k.copy()))
    return smear(c, k)


erased(im, box, watched, more=[round_(bar)])
ip.letters_on_ground = lambda *a: real(*a) if sys._getframe(1).f_code.co_name == "complete_glyphs" else None
given = len(seen)
erased(im, box, watched, more=[round_(bar)])
ip.letters_on_ground = real
check(given and len(seen) == 2 * given and all((p == q).all() for a, b in zip(seen, seen[given:]) for p, q in zip(a, b)),
      "the model is given the same with and without it: nothing beside the words can change")

# ---- two rows on plain paper, a drawing at the second one's start; the first one's box holds the tops of the second row's letters
paper = np.zeros((H, W, 3), np.uint8) + np.array([255, 252, 240], np.uint8)
cv2.circle(paper, (150, 148), 24, (200, 180, 150), -1)
cv2.circle(paper, (150, 148), 24, INK, 2)
im, first = lettered(paper, "see you", 190, 100, 26)
im, second = lettered(im, "hold the lid", 160, 128, 26)
for reach, what in ((5, "the tops of the next row, under this one's mask, stay with the model"), (7, "... and so do its letters in the margin round this one's box")):
    row, box = round_(first), round_(second, 4)
    row[3] = box[1] + 4 + reach
    new = erased(im, box, more=[row])
    left = (second | first) & (np.abs(im.astype(int) - paper).sum(axis=2) > 200) & (np.abs(new.astype(int) - im).sum(axis=2) < 60)
    left[:, :184] = False   # (the drawing and the letters on it)
    check(left.sum() == 0, f"{what} ({left.sum()} px as drawn)")
im, last = lettered(screen0, "a mill", 110, 110, 24)
strokes = np.flatnonzero(last.any(axis=0))
z, go, _ = ground(im, [int(strokes[0]) - 6, 104, int(strokes[-1]) - 1, 146])   # (the box ends in the last letter's stroke)
gone = NONE.copy()
gone[z] = go
check(gone[last].all(), f"a thin last letter that the box cuts goes with its word ({(last & ~gone).sum()} px)")
im, last = lettered(screen0, "a milo", 110, 110, 24)
strokes = np.flatnonzero(last.any(axis=0))
check(ground(im, [int(strokes[0]) - 6, 104, int(strokes[-1]) - 6, 146]) is None, "... a round one cut in two does not: the box is too small for its text, the model gets all of it as before")
tm = np.zeros((H, W), bool)
tm[100:140, 180:280] = True
gone, lg = np.zeros((H, W), bool), (np.s_[80:200, 160:300], np.zeros((120, 140), bool), np.array([255, 255, 255]))
gone[136:170, 180:280] = True
lines = np.full((H, W, 3), 255, np.uint8)
lines[134:150, 200:204] = lines[134:300, 240:244] = 0
cut = ip.cut_letters(lines, lg, tm, gone)
check(cut[134:140, 200:204].all() and not cut[134:136, 236:248].any(), "a letter of the next piece is its own, a drawn line that runs on past both masks is not")

# ---- a white field close round the words, open at one place only: what lies free beside them is the blue round it
board = np.zeros((H, W, 3), np.uint8) + np.array([150, 205, 240], np.uint8)
_, on = lettered(board, "see you soon", 150, 60, 24)
box = round_(on)
cv2.rectangle(board, (box[0] - 1, box[1] - 1), (box[2], box[3]), (255, 255, 255), -1)
cv2.rectangle(board, (box[0] + 50, box[3]), (box[0] + 80, 220), (255, 255, 255), -1)
cv2.rectangle(board, (60, 200), (460, 299), (255, 255, 255), -1)
im, _ = lettered(board, "see you soon", 150, 60, 24)
new = erased(im, box)
check(off(new, board) == 0, f"words on white with blue close round it: the white stays white ({off(new, board)} px)")
faint, _ = lettered(board, "see you soon", 150, 60, 24, col=(219, 219, 219))
new, was = erased(faint, box), ip.box_ground
ip.box_ground = lambda *a: None
check((erased(faint, box) == new).all(), "pale words there, which this way leaves alone: all goes as without it")
ip.box_ground = was

# ---- the same field with a grain, a white balloon close above the words: it is as without this way, no shade, no grain of the field on it
board = np.zeros((H, W, 3), np.uint8) + np.array([150, 205, 240], np.uint8)
_, on = lettered(board, "see you soon", 150, 90, 24)
box = round_(on, 2)
field = NONE.copy()
field[box[1] - 1:box[3] + 1, box[0] - 1:box[2] + 1] = field[box[3]:220, box[0] + 40:box[0] + 90] = field[box[3] + 20:, 60:460] = True
board[field] = (np.array([241, 238, 232]) + np.random.default_rng(3).normal(0, 2.5, (H, W, 1)).round()).astype(np.uint8)[field]
said = NONE.copy()
said[box[1] - 34:box[1] - 5, 132:326] = True
board[ip.dilate(said, 2)] = INK
board[said] = 255
_, word = lettered(board, "GOOD NIGHT", 140, 30, 30)
im, _ = lettered(board, "see you soon", 150, 90, 24)
im, word = lettered(im, "GOOD NIGHT", 140, 30 + box[1] - 8 - round_(word, 0)[3], 30)
took, real = [], ip.letters_on_ground
ip.letters_on_ground = lambda *a: took.append(real(*a)) or took[-1]
new = erased(im, round_(word, 1), balloon=said, more=[box])
ip.letters_on_ground = lambda *a: None
was = erased(im, round_(word, 1), balloon=said, more=[box])
ip.letters_on_ground = real
n, grain = int((new != was).any(axis=2)[said].sum()), float(np.std(new[on].astype(int).sum(axis=1)))
check(any(t is not None for t in took) and (was[said] == 255).all() and n == 0, f"a white balloon close to words on a grainy field: nothing of the field on its paper ({n} px)")
check(np.abs(new[on].astype(int) - [241, 238, 232]).sum(axis=1).max() < 40 and grain > 3, f"... and the field has its colour and its grain where its words were ({grain:.1f})")

# ---- what runs on from a letter is drawing: a streak of light, a line
sky = np.zeros((H, W, 3), np.uint8) + np.array([100, 196, 224], np.uint8)
im, on = lettered(sky, "zoom", 120, 110, 52)
box = round_(on)
check(ground(im, box) is not None, "words alone on an even sky: in its colour")
near, far, long_ = [np.s_[box[1] - a:box[1] - a + 3, b:b + c] for a, b, c in ((3, 200, 3), (14, 200, 3), (3, 220, 24))]
dots, gone = im.copy(), NONE.copy()
for q in (near, far, long_):
    dots[q] = INK
z, go, _ = ground(dots, box)
gone[z] = go
check(gone[near].all() and not gone[far].any() and not gone[long_].any(), "... with a dot right at their mask's edge; one farther off and a longer mark stay")
theirs, gone = NONE.copy(), NONE.copy()
theirs[near] = True
took = ground(dots, box, theirs)
if took:
    gone[took[0]] = took[1]
check(took is not None and not gone[near].any(), "... but a dot there that is of the text beside them stays, and does not stop it")
bar, gone = im.copy(), NONE.copy()
bar[box[1] - 14:box[1] - 1, 180:230] = (130, 214, 240)
bar[near] = INK
took = ground(bar, box)
if took:
    gone[took[0]] = took[1]
check(took is not None and not gone[near].any(), "... and so does a bit of ink on another ground at the box's edge")
pale, _ = lettered(sky, "zoom", 120, 110, 52, col=(134, 230, 255))
check(ground(pale, box) is None, "pale letters, hardly read as ink: not this way, half of each would stay")
streak = im.copy()
cv2.line(streak, (box[0] + 10, 150), (480, 250), (128, 212, 234), 5, cv2.LINE_AA)
streak[on] = im[on]
check(ground(streak, box) is None, "a pale streak behind the letters that runs on: not this way, it would end at them")
line = im.copy()
cv2.line(line, (box[0] + 10, 150), (480, 250), INK, 3, cv2.LINE_AA)
check(ground(line, box) is None, "a drawn line through the letters: not this way")

rim = Image.fromarray(sky.copy())
ImageDraw.Draw(rim).text((120, 60), "BANG", font=ImageFont.truetype(FONT, 120), fill=INK, stroke_width=10, stroke_fill=(255, 255, 255))
rim = np.array(rim)
on = (rim != sky).any(axis=2)
box = round_(on, 0)
check(ip.box_ground(rim, on, box) is not None and ip.letters_on_ground(rim, box, on, NONE) is None,
      f"the white outline of large letters is no ground: it goes with them (its colour {ip.box_ground(rim, on, box)})")
rim[:, :150] = np.where(on[:, :150, None], rim[:, :150], 255)   # (white paper beside it, which the outline runs into)
check(ip.box_ground(rim, on, box) is not None and ip.letters_on_ground(rim, box, on, NONE) is None, "... also where it runs into a white page")

# ---- two grounds of one size, a shaded one: no one colour
two = sky.copy()
two[:, 185:] = (240, 220, 150)
im, on = lettered(two, "zoom", 120, 110, 52)
check(ground(im, round_(on)) is None, "half on one colour, half on another: no one ground")
half = NONE.copy()
half[100:180, 145:225] = True
check(ip.box_ground(two, half, [145, 100, 225, 180]) is None and ip.box_ground(sky, half, [145, 100, 225, 180]) is not None, "... and no colour of the box either")
shaded = np.clip(np.array([60, 110, 130]) + np.arange(W)[None, :, None] * np.array([0.45, 0.35, 0.3]) + np.zeros((H, 1, 1)), 0, 255).astype(np.uint8)
im, on = lettered(shaded, "zoom zoom", 90, 110, 52)
check(ground(im, round_(on)) is None, "a shaded ground: no one colour")

# ---- a name box whose letters touch its frame: the model gets them and draws lines on the paper
paper = np.zeros((H, W, 3), np.uint8) + np.array([214, 178, 206], np.uint8)
cv2.rectangle(paper, (100, 100), (420, 180), (255, 255, 255), -1)
cv2.rectangle(paper, (100, 100), (420, 180), INK, 4)
inside = NONE.copy()
inside[103:178, 103:418] = True
im, on = lettered(paper, "MAX WEBER", 130, 112, 50)
todo = ip.dilate(on, 3) & inside
lines = paper.copy()
for x in (180, 300):
    cv2.line(lines, (x, 104), (x + 3, 165), (90, 90, 90), 2, cv2.LINE_AA)
was = off(lines, paper, 60)
new = lines.copy()
px = ip.drawn_on_paper(im, new, todo | inside & (np.abs(lines.astype(int) - paper).sum(axis=2) > 0), inside, np.array([255, 255, 255]))
check(px > 0 and off(new, paper, 60) <= 0.1 * was, f"thin lines the model drew in a name box: paper again ({was} px -> {off(new, paper, 60)})")
stem = im.copy()   # (a stem from the frame into the box, which the fill has taken already: it stands no more)
cv2.line(stem, (400, 103), (400, 150), INK, 3)
new = lines.copy()
ip.drawn_on_paper(stem, new, todo | inside & (np.abs(lines.astype(int) - paper).sum(axis=2) > 0), inside, np.array([255, 255, 255]))
check(off(new, paper, 60) <= 0.1 * was, f"... also where a letter's stem from the frame went with the fill ({off(new, paper, 60)} px)")
aid, drew = paper.copy(), paper.copy()
cv2.line(aid, (181, 104), (181, 116), INK, 4)    # (a small letter that stands on the frame)
cv2.line(drew, (181, 106), (181, 150), INK, 2)   # (the model's line down from it: its upper end lies where the letter was)
given = NONE.copy()
given[103:170, 170:195] = True
n = off(drew, paper)
ip.drawn_on_paper(aid, drew, given & inside, inside, np.array([255, 255, 255]))
check(n > 60 and off(drew, paper) == 0, f"... also the end of a line where a small letter stood on the frame ({n} px -> {off(drew, paper)})")


def lines_on(c, k):
    """... as the eraser model does it: clean, but for a thin line down from the frame."""
    new = cv2.inpaint(c, k.astype(np.uint8), 3, cv2.INPAINT_TELEA)
    ys, xs = np.nonzero(k)
    x = int(np.median(xs))
    thin = NONE[:k.shape[0], :k.shape[1]].copy()
    thin[:, x:x + 2] = True
    new[thin & k] = (40, 40, 40)
    return new


im, aid = lettered(paper, "ma x we", 150, 96, 16)   # (small letters over the large ones: they stand on the frame, which the map holds)
im, on = lettered(im, "MAX W", 140, 104, 62)
framed = NONE.copy()
framed[99:182, 99:422] = True
new = erased(im, round_(on | aid, 2), model=lines_on, balloon=framed)
check(off(new, paper) == 0, f"the whole erase of such a box: no line stays on its paper ({off(new, paper)} px)")
im, on = lettered(paper, "MAX WEBER", 130, 112, 50)
new = paper.copy()
check(ip.drawn_on_paper(im, new, todo, inside, np.array([255, 255, 255])) == 0 and (new == paper).all(), "a clean box: nothing painted")

# ---- a loud balloon: the spikes round its edge are drawing, also where the model drew them again
spiky = np.zeros((H, W, 3), np.uint8) + np.array([240, 190, 120], np.uint8)
cv2.ellipse(spiky, (260, 150), (200, 110), 0, 0, 360, (255, 255, 255), -1)
for a in np.linspace(0, 2 * np.pi, 140, endpoint=False):   # (so close that they pass for a line all round)
    p, q = [(int(260 + r * 200 * np.cos(a)), int(150 + r * 110 * np.sin(a))) for r in (1.04, 0.80)]
    cv2.line(spiky, p, q, INK, 2, cv2.LINE_AA)
oval = np.zeros((H, W), np.uint8)
cv2.ellipse(oval, (260, 150), (200, 110), 0, 0, 360, 1, -1)
given = NONE.copy()
given[60:130, 90:200] = True
new = np.roll(spiky, 2, axis=1)   # (drawn again, a little beside)
new[~given] = spiky[~given]
held = new.copy()
px = ip.drawn_on_paper(spiky, new, given & (oval > 0), oval > 0, np.array([255, 255, 255]))
check(px == 0 and (new == held).all(), f"spikes round a balloon's edge, drawn again by the model: they stay ({px} px)")

spine, again = paper.copy(), paper.copy()   # (one drawn line through the box, its lower half under the text's mask)
cv2.line(spine, (350, 102), (350, 178), INK, 2)
cv2.line(again, (351, 102), (351, 178), INK, 3)
again[:140] = spine[:140]
given = NONE.copy()
given[140:178, 300:400] = True
held = again.copy()
px = ip.drawn_on_paper(spine, again, given & inside, inside, np.array([255, 255, 255]))
check(px == 0 and (again == held).all(), f"one drawn line through a box, drawn on by the model: it stays ({px} px)")

# ---- a balloon without a line, a white cloud on the art: what the model drew at its edge stays
cloud = np.zeros((H, W, 3), np.uint8) + np.array([150, 110, 130], np.uint8)
cv2.ellipse(cloud, (260, 150), (200, 110), 0, 0, 360, (255, 255, 255), -1, cv2.LINE_AA)
oval = np.zeros((H, W), np.uint8)
cv2.ellipse(oval, (260, 150), (204, 114), 0, 0, 360, 1, -1)
given = NONE.copy()
given[100:200, 400:480] = True
new = cloud.copy()
cv2.ellipse(new, (478, 150), (40, 60), 0, 0, 360, (150, 110, 130), -1, cv2.LINE_AA)   # (the model's edge lies farther in)
held = new.copy()
px = ip.drawn_on_paper(cloud, new, given & (oval > 0), oval > 0, np.array([255, 255, 255]))
check(px == 0 and (new == held).all(), f"a white cloud without a line: the edge the model drew stays ({px} px)")

# ---- a balloon with faint stripes: they are not letters the reader missed
striped = np.zeros((H, W, 3), np.uint8) + np.array([60, 52, 50], np.uint8)
cv2.ellipse(striped, (260, 150), (220, 130), 0, 0, 360, (176, 176, 176), -1)
for x in range(60, 470, 9):
    for y in range(40, 262, 16):
        if ((x - 260) / 200) ** 2 + ((y - 150) / 115) ** 2 < 1:
            cv2.line(striped, (x, y), (x, y + 9), (140, 140, 140), 2)
cv2.ellipse(striped, (260, 150), (220, 130), 0, 0, 360, INK, 3, cv2.LINE_AA)
oval = np.zeros((H, W), np.uint8)
cv2.ellipse(oval, (260, 150), (217, 127), 0, 0, 360, 1, -1)
im, on = lettered(striped, "over here", 150, 128, 50)
above = NONE.copy()
above[:round_(on)[1] - 8] = True   # (a stripe the erase mask reaches goes)
new = erased(im, round_(on), balloon=oval > 0)
n = off(np.where(above[..., None], new, striped), striped, 30)
check(n == 0, f"faint stripes above the words: they stay ({n} px)")
check(not (new[ip.dilate(on, 4)].astype(int).sum(axis=1) < 300).any(), "... and the words are gone")

check.done()
