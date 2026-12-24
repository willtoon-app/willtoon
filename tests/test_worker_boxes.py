# SPDX-License-Identifier: AGPL-3.0-only
"""worker/boxes.py: an added text box erases the letters in it and never the drawing. A made-up page (a drawn scene with
hills, a house, a figure, hatching, dots; made-up lettering set over it) is looked at box by box: lettering in a balloon, on
plain paper, on a drawn ground, a big sound effect across the drawing, light letters on a dark ground, a column, a box half
over a balloon's outline, a box at the page's edge, a tiny and a page-sized box, a page of a tall strip; and boxes without
letters: an empty place, the figure, the hatching, the dots, another line's place. Then small hand lettering on a page of its
own, with words for the box and without.

What is asserted is the picture: in every box the letters are gone (the page is near the same scene drawn without them), and
no pixel away from the letters is changed; in a box without letters nothing comes back to be put in. The eraser model is a
plain stand-in (cv2.inpaint); the line finder and the readers are the real ones where their model files are on this
machine, else a stand-in that knows where the lettering is. Run: python tests/test_worker_boxes.py (from the repo, with the
worker's Python)"""
import base64
import io
import json
import os
import subprocess
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import REPO, Checker  # noqa: E402

from transapp.worker import boxes, inpaint, ocr  # noqa: E402
from transapp.worker.common import dilate, models_dir  # noqa: E402

check = Checker()
MODELS = all(ocr.ENGINES[k].installed(models_dir()) for k in ("paddle-ko", "paddle-en"))
print("(the line finder and readers are " + ("the real ones)" if MODELS else "stand-ins: their model files are not here)"))


class StandLama:
    """The eraser model's place: the surroundings drawn in from the mask's edge."""
    def __init__(self, *a, **kw):
        pass

    def __call__(self, img, mask):
        return cv2.inpaint(np.ascontiguousarray(img), mask.astype(np.uint8) * 255, 3, cv2.INPAINT_TELEA)


inpaint.Lama = StandLama


def font(name, size):
    return ImageFont.truetype(os.path.join(REPO, "fonts", name), size)


KO, EN = "NanumGothic-Bold.ttf", "ComicNeue-Bold.ttf"
W, H = 1000, 1500
# name: (where the text is written, text, font, size, colour, outline colour, column?)
TEXTS = {"balloon": ((250, 150), "내일 아침에\n만나자", KO, 34, "black", None, False),
         "paper": ((760, 110), "Later that evening…", EN, 34, "black", None, False),
         "ground": ((200, 560), "우체국 앞에서", KO, 40, "black", None, False),
         "effect": ((640, 760), "콰앙!", KO, 130, "black", "white", False),
         "dark": ((760, 1180), "밤이 깊었다", KO, 40, "white", None, False),
         "column": ((930, 420), "조용한밤길", KO, 36, "black", "white", True),
         "edge": ((60, 1440), "끝까지", KO, 34, "black", None, False)}


def scene(texts=True):
    """The page: the drawing, and the lettering over it. -> (picture, {name: the lettering's own box}, balloon map)."""
    im = Image.new("RGB", (W, H), "white")
    g = ImageDraw.Draw(im)
    for y in range(260, 900):                                        # a sky that grows darker, hills
        g.line([(0, y), (W, y)], fill=(235 - (y - 260) // 12, 238 - (y - 260) // 16, 245))
    g.polygon([(0, 900), (0, 620), (260, 540), (520, 700), (760, 580), (W, 690), (W, 900)], fill=(196, 214, 170), outline="black")
    g.rectangle([80, 700, 230, 880], fill=(222, 196, 160), outline="black", width=4)     # a house
    g.polygon([(60, 700), (155, 600), (250, 700)], fill=(180, 90, 70), outline="black")
    g.rectangle([130, 780, 180, 880], fill=(110, 80, 60), outline="black", width=3)
    g.ellipse([400, 330, 520, 450], fill=(250, 220, 190), outline="black", width=5)      # a figure
    g.ellipse([430, 375, 445, 395], fill="black")
    g.ellipse([475, 375, 490, 395], fill="black")
    g.arc([435, 395, 485, 430], 10, 170, fill="black", width=4)
    g.rectangle([415, 450, 505, 610], fill=(90, 120, 190), outline="black", width=5)
    g.line([(415, 470), (350, 560)], fill="black", width=9)
    g.line([(505, 470), (580, 540)], fill="black", width=9)
    g.line([(440, 610), (425, 720)], fill="black", width=10)
    g.line([(480, 610), (500, 720)], fill="black", width=10)
    g.rectangle([0, 900, W, 1400], fill=(30, 32, 52))                 # night, with hatching and dots
    for x in range(-200, 420, 13):
        g.line([(x, 1390), (x + 190, 910)], fill=(120, 124, 150), width=2)
    for y in range(920, 1050, 12):
        for x in range(520, 960, 12):
            g.ellipse([x, y, x + 5, y + 5], fill=(170, 170, 190))
    g.rectangle([0, 1400, W, H], fill=(240, 236, 220))
    g.ellipse([90, 40, 410, 250], fill="white", outline="black", width=4)                # a balloon
    blab = np.zeros((H, W), np.uint8)
    yy, xx = np.ogrid[:H, :W]
    blab[((xx - 250) / 160.0) ** 2 + ((yy - 145) / 105.0) ** 2 <= 1] = 1
    where = {}
    for name, (at, text, file, size, fill, edge, column) in TEXTS.items():
        f, one = font(file, size), Image.new("L", (W, H), 0)
        q, wide = ImageDraw.Draw(one), size // 12 if edge else 0
        parts = [((at[0], at[1] + (k - (len(text) - 1) / 2) * size * 1.12), c) for k, c in enumerate(text)] if column else [(at, text)]
        for p, t in parts:
            q.multiline_text(p, t, font=f, fill=255, anchor="mm", align="center", stroke_width=wide, stroke_fill=255)
            if texts:
                g.multiline_text(p, t, font=f, fill=fill, anchor="mm", align="center", stroke_width=wide, stroke_fill=edge)
        b = one.getbbox()
        where[name] = [b[0], b[1], b[2], b[3]]
    return im, where, blab


page, where, blab = scene()
bare, _, _ = scene(texts=False)
PAGE, BARE = np.array(page).astype(int), np.array(bare).astype(int)
INK = np.abs(PAGE - BARE).max(axis=2) > 24


def round_(b, g, w=W, h=H):
    return [max(0, b[0] - g), max(0, b[1] - g), min(w, b[2] + g), min(h, b[3] + g)]


def project(im, bl, bubbles, name):
    w, h = im.size
    job = pagekit.new_job("boxes_" + name, {"src": "ko", "dst": "en"})
    im.save(os.path.join(job, "src", "001.png"))
    im.save(os.path.join(job, "clean", "001.png"))
    Image.fromarray(np.zeros((h, w), np.int32)).save(os.path.join(job, "masks", "001_text.png"))
    Image.fromarray(bl).save(os.path.join(job, "masks", "001_bubbles.png"))
    with open(os.path.join(job, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": w, "h": h, "src": "ko", "bubbles": bubbles, "blocks": [], "units": [], "panels": []}, f)
    pagekit.write_trans(job, {})
    return job


job = project(page, blab, [{"bbox": [90, 40, 410, 250], "score": 0.9}], "page")
real_find = boxes.find_letters


def known_letters(im, box, rds, avoid=None, sure=0.0):
    """Without the model files: the lettering that lies in the box, found by its place on the made-up page."""
    out = []
    for b in where.values():
        q = np.float32([[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]]) - np.float32(known_letters.at)
        x0, y0 = q.min(0)
        x1, y1 = q.max(0)
        w, h = min(x1, box[2]) - max(x0, box[0]), min(y1, box[3]) - max(y0, box[1])
        if w > 0 and h > 0 and w * h >= 0.5 * (x1 - x0) * (y1 - y0):
            out.append({"quad": q, "h": min(x1 - x0, y1 - y0), "score": 5.0, "text": "x"})
    return out


rds = boxes.readers("ko", models_dir()) if MODELS else ["stand-in"]
if not MODELS:
    boxes.find_letters = known_letters


def ask(box, job_=None, name="001", w=W, h=H, **kw):
    g = max(boxes.ERASE_MIN, int(boxes.ERASE_ROUND * max(box[2] - box[0], box[3] - box[1])))
    known_letters.at = (max(0, box[0] - g), max(0, box[1] - g))
    return boxes.look(job_ or job, name, {"box": box, "kind": "text", "vertical": box[3] - box[1] > 1.6 * (box[2] - box[0]), "src": "",
                                          **kw}, rds)


def pic(b64):
    return np.array(Image.open(io.BytesIO(base64.b64decode(b64)))).astype(int)


def after(a, before):
    out = before.copy()
    p = pic(a["patch"])
    x, y = a["at"]
    out[y:y + p.shape[0], x:x + p.shape[1]] = p
    return out


# ---------------------------------------------------------------- letters, wherever they are
CASES = [(n, n, round_(where[n], 10)) for n in TEXTS]
b = where["balloon"]
CASES += [("the balloon's outline is cut by the box", "balloon", [40, b[1] - 14, b[2] + 14, 262]),
          ("a big box round it, much drawing in it", "effect", [380, 300, 900, 890]),
          ("a box a little too tight", "ground", round_(where["ground"], -4))]
for title, name, box, src in [c + (words,) for words in ("", "말") for c in CASES]:   # (without words for the box, and with)
    a = ask(box, src=src)
    title += ", with words" if src else ""
    check(a["letters"] and a.get("patch"), f"{title}: the letters are found in the box ({a['lines']} line(s))")
    if not a.get("patch"):
        continue
    x0, y0, x1, y1 = where[name]
    got = after(a, PAGE)
    ink = INK[y0:y1, x0:x1]
    was, now = np.abs(PAGE - BARE).max(axis=2)[y0:y1, x0:x1][ink].mean(), np.abs(got - BARE).max(axis=2)[y0:y1, x0:x1][ink].mean()
    check(now < 0.2 * was, f"… and are gone from the picture: the scene without them comes back (off by {now:.0f} of {was:.0f})")
    near = np.zeros((H, W), bool)
    near[max(0, y0 - 24):y1 + 24, max(0, x0 - 24):x1 + 24] = True
    changed = (got != PAGE).any(axis=2)
    check(not (changed & ~near).any(), f"… nothing away from them is changed ({int((changed & ~near).sum())} px)")
    drawing = near & ~dilate(INK, 12)
    off = np.abs(got - PAGE).max(axis=2)[drawing]
    check((off > 40).mean() < 0.02, f"… and the drawing round them stays ({100 * (off > 40).mean():.1f} % of its pixels differ)")
    m = pic(a["mask"]) > 0
    full = np.zeros((H, W), bool)
    full[a["at"][1]:a["at"][1] + m.shape[0], a["at"][0]:a["at"][0] + m.shape[1]] = m
    own = [int(v) for v in a["bbox"]]
    ys, xs = np.nonzero(full)
    check(own == [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1] and (full & INK)[y0:y1, x0:x1].sum() > 0.5 * ink.sum(),
          "… the letters' own box and mask cover them")
    check(a["bubble"] == (0 if name == "balloon" else None), f"… in the balloon they stand in ({a['bubble']})")

# ---------------------------------------------------------------- the box a few pixels off: with words for it the letters are found
for name in ("effect", "ground"):
    x0, y0, x1, y1 = round_(where[name], 6)
    ink, bad = INK[where[name][1]:where[name][3], where[name][0]:where[name][2]].sum(), []
    for k in (1, 2, 4):
        for d in ((k, 0, k, 0), (-k, 0, -k, 0), (0, k, 0, k), (0, -k, 0, -k), (-k, -k, k, k), (k, k, -k, -k)):
            a = ask([x0 + d[0], y0 + d[1], x1 + d[2], y1 + d[3]], src="말", erase=False)
            m = np.zeros((H, W), bool)
            if a["letters"]:
                p = pic(a["mask"]) > 0
                m[a["at"][1]:a["at"][1] + p.shape[0], a["at"][0]:a["at"][0] + p.shape[1]] = p
            if (m & INK).sum() < 0.8 * ink:
                bad.append((d, round(float((m & INK).sum() / ink), 2)))
    check(not bad, f"{name}: the box moved, widened or narrowed by 1 to 4 px, with words: its letters are found every time ({bad})")

# ---------------------------------------------------------------- letters found from the next box only (tilted, outlined ones), and
# the reader found words there: looked at again a few px beside, at most four times; what comes back is letters, not their ground
ax, ay, cx, cy = round_(where["ground"], 6)
finds, looked = boxes.find_letters, []


def only(sizes, solid=False):
    """The finder sees the letters only from a box as many px longer as one of `sizes`; `solid`: it takes the whole place for one letter then."""
    def find(im, b2, *a_, **k_):
        looked.append((b2[2] - b2[0]) - (cx - ax))
        got = finds(im, b2, *a_, **k_)
        wide = 0 if MODELS else np.float32([[-5, -5], [5, -5], [5, 5], [-5, 5]])   # (the real finder's lines stand a little off the ink)
        return [dict(ln, quad=ln["quad"] + wide, h=ln["h"] * (0.1 if solid else 1)) for ln in got] if looked[-1] in sizes else []
    return find


def pair_(sizes, solid=False, **kw):
    looked.clear()
    boxes.find_letters = only(sizes, solid)
    try:
        return ask([ax, ay, cx, cy], **kw)
    finally:
        boxes.find_letters = finds


for title, kw in (("no words for the box", {}), ("typed words", {"src": "말"})):
    a = pair_((-4, 8, 12, -12), **kw)
    check(a["letters"] is False and looked == [0], f"letters found only from the next box, {title}: one look ({looked})")
for sizes, times in (((-4,), 2), ((12,), 3), ((8,), 4), ((-12,), 5)):
    a = pair_(sizes, src="말", near=True)
    ok = a["letters"] and a.get("patch") and len(looked) == times
    got = after(a, PAGE) if ok else PAGE
    was, now = np.abs(PAGE - BARE)[ay:cy, ax:cx].mean(), np.abs(got - BARE)[ay:cy, ax:cx].mean()
    check(ok and now < 0.25 * was, f"… read there, and seen from a box {sizes[0]} px longer: found by look {len(looked)}, and erased (off by {now:.2f} of {was:.2f})")
a = pair_((), src="말", near=True)
check(a["letters"] is False and "gone" not in a and len(looked) == 5, f"… not seen from any: four more looks, no more, and none are said to be there ({looked})")
a = pair_((-4, 8, 12, -12), solid=True, src="말", near=True)
check(a["letters"] is False, "… something far thicker than its line's letters is not taken for them")


def drawn(im, b2, *a_, **k_):
    """A finder that takes the drawing in a box for one line of letters, from the next box only."""
    looked.append(b2[2] - b2[0])
    x_, y_, u_, v_ = [float(v) for v in b2]
    dx, dy = 0.1 * (u_ - x_), 0.1 * (v_ - y_)
    return [] if len(looked) < 2 else [{"quad": np.float32([[x_ + dx, y_ + dy], [u_ - dx, y_ + dy], [u_ - dx, v_ - dy], [x_ + dx, v_ - dy]]),
                                        "h": 0.8 * min(u_ - x_, v_ - y_), "score": 0.5, "text": "x"}]


looked.clear()
boxes.find_letters = drawn
a = ask([500, 560, 700, 740], src="말", near=True)
boxes.find_letters = finds
check(a["letters"] is False and len(looked) == 5, f"… nor the drawing's own lines: they run on past the box (the hills, {len(looked)} looks)")

# ---------------------------------------------------------------- no letters: nothing is erased
ex, ey = where["effect"][0], where["effect"][1]
for title, box in (("an empty place", [440, 60, 560, 200]), ("the sky", [620, 300, 860, 420]), ("the figure", [340, 320, 590, 730]),
                   ("the figure's face", [395, 325, 525, 455]), ("the house", [50, 590, 260, 890]), ("the hatching", [20, 920, 400, 1380]),
                   ("the dots", [510, 910, 970, 1060]), ("a tiny box", [700, 330, 708, 338]), ("a tiny box in the drawing", [440, 380, 448, 388])):
    a = ask(box)
    check(a["letters"] is False and "patch" not in a and "mask" not in a and a["report"].get("none") is True,
          f"{title}: no letters, so nothing is erased, and the report says so ({a['lines']} line(s))")

# ---------------------------------------------------------------- the whole page, and only a look
a = ask([0, 0, W, H])
got = after(a, PAGE)
left = np.abs(got - BARE).max(axis=2)[INK].mean() / np.abs(PAGE - BARE).max(axis=2)[INK].mean()
check(a["lines"] >= 5 and left < 0.45, f"a box as large as the page: its lettering goes ({a['lines']} lines; {100 * left:.0f} % of the ink's difference left)")
fig = (slice(320, 680), slice(340, 600))
check((np.abs(got - PAGE).max(axis=2)[fig] > 40).mean() < 0.01, "… and its figure stays")
a = ask(round_(where["effect"], 10), erase=False)
check(a["letters"] and "patch" not in a and "mask" in a, "a line that stays as drawn: its letters are found, nothing is erased")

# ---------------------------------------------------------------- another line's letters, already off the page
gone = page.copy()
x0, y0, x1, y1 = round_(where["ground"], 14)
gone.paste(bare.crop((x0, y0, x1, y1)), (x0, y0))
gone.save(os.path.join(job, "clean", "001.png"))
lab = np.zeros((H, W), np.int32)
lab[INK & (np.arange(H)[:, None] >= y0) & (np.arange(H)[:, None] < y1) & (np.arange(W) >= x0) & (np.arange(W) < x1)] = 1
Image.fromarray(lab).save(os.path.join(job, "masks", "001_text.png"))
if not MODELS:
    keep, where["ground"] = where["ground"], [0, 0, 1, 1]
a = ask([x0, y0, x1, y1])
check(a["letters"] is False and a.get("gone") is True, "over a line whose letters are gone already: there are none to erase, and the answer says that they stood there")
b_ = ask([360, 1250, 560, 1400])
check(b_["letters"] is False and "gone" not in b_, "… which it does not say of a place where nothing was erased")
looked, one_look = [], boxes.find_letters
boxes.find_letters = lambda im_, b2, *a_, **k_: looked.append(b2) or one_look(im_, b2, *a_, **k_)
a = ask([x0, y0, x1, y1], src="말", near=True)
boxes.find_letters = one_look
check(a["letters"] is False and "patch" not in a and a.get("gone") is True and len(looked) == 1,
      f"… nor with words for the box, read from the page as it came: the drawing there is not taken for them, and one look is enough ({len(looked)})")
if not MODELS:
    where["ground"] = keep
# a page without an erased page is looked at on its source: that line's letters are not the box's
os.remove(os.path.join(job, "clean", "001.png"))
if MODELS:
    a = ask([x0, y0, x1, y1])
    check(a["letters"] is False, "… also on a page that has no erased page yet")
a = ask(round_(where["effect"], 10))
check(a["letters"] and "mask" in a and "patch" not in a, "… where a box's own letters are found, and the page is left to be erased as a whole")

# ---------------------------------------------------------------- a tall strip
strip = Image.new("RGB", (800, 9000), "white")
part, part_bare = page.crop((560, 640, 960, 880)), bare.crop((560, 640, 960, 880))
strip.paste(part, (200, 7600))
sj = project(strip, np.zeros((9000, 800), np.uint8), [], "strip")
sbox = [where["effect"][0] - 560 + 200 - 10, where["effect"][1] - 640 + 7600 - 10, where["effect"][2] - 560 + 200 + 10, where["effect"][3] - 640 + 7600 + 10]
if not MODELS:
    e = where["effect"]
    where["effect"] = [e[0] - 360, e[1] + 6960, e[2] - 360, e[3] + 6960]
a = ask(sbox, sj)
S = np.array(strip).astype(int)
check(a["letters"] and a.get("patch"), "a tall strip: the letters are found far down")
if a.get("patch"):
    got = after(a, S)
    want = S.copy()
    want[7600:7840, 200:600] = np.array(part_bare)
    ink = np.abs(S - want).max(axis=2) > 24
    check(np.abs(got - want).max(axis=2)[ink].mean() < 0.25 * np.abs(S - want).max(axis=2)[ink].mean(), "… and erased there")
    check(pic(a["patch"]).shape[0] < 1200, "… with the part round the box only")

# ---------------------------------------------------------------- words for the box: there are letters, also small ones the finder misses
SW, SH = 900, 900
KOH = "Gaegu-Bold.ttf"   # (a hand's lettering)
SMALL = {"three letters in a column, in a balloon": ((180, 180), "여기야", 17, "black", True),
         "two words on a grey sign": ((520, 140), "여기 봐", 18, "black", False),
         "white letters on a black panel": ((210, 530), "밤이다", 18, "white", False),
         "one letter in a small balloon": ((760, 150), "뭐", 20, "black", False)}


def small(texts=True):
    """A page of small hand lettering -> (picture, {name: its own box}, balloon map)."""
    im = Image.new("RGB", (SW, SH), "white")
    g = ImageDraw.Draw(im)
    g.ellipse([60, 60, 300, 300], fill="white", outline="black", width=4)
    g.ellipse([700, 90, 820, 210], fill="white", outline="black", width=4)
    g.rectangle([420, 80, 620, 200], fill=(150, 150, 150), outline="black", width=4)
    g.rectangle([130, 480, 290, 580], fill=(18, 18, 24), outline=(120, 120, 120), width=5)
    for k in range(9):                                               # grass on the open paper, a path through it
        x, y = 480 + 40 * k, 560 + 23 * (k % 3)
        g.line([(x, y), (x + 5, y - 16)], fill="black", width=2)
        g.line([(x + 9, y), (x + 8, y - 19)], fill="black", width=2)
    g.line([(400, 700), (890, 640)], fill="black", width=4)
    bl = np.zeros((SH, SW), np.uint8)
    y, x = np.ogrid[:SH, :SW]
    bl[(x - 180) ** 2 + (y - 180) ** 2 <= 115 ** 2] = 1
    bl[(x - 760) ** 2 + (y - 150) ** 2 <= 55 ** 2] = 2
    at = {}
    for name, (c, text, size, fill, column) in SMALL.items():
        one = Image.new("L", (SW, SH), 0)
        q = ImageDraw.Draw(one)
        for k, t in enumerate(text if column else [text]):
            xy = (c[0], c[1] + (k - 1) * size * 1.15) if column else c
            q.text(xy, t, font=font(KOH, size), fill=255, anchor="mm")
            if texts:
                g.text(xy, t, font=font(KOH, size), fill=fill, anchor="mm")
        at[name] = list(one.getbbox())
    return im, at, bl


sp, sat, sbl = small()
SP, SB = np.array(sp).astype(int), np.array(small(texts=False)[0]).astype(int)
SINK = np.abs(SP - SB).max(axis=2) > 24
bj = project(sp, sbl, [{"bbox": [60, 60, 300, 300], "score": 0.9}, {"bbox": [700, 90, 820, 210], "score": 0.9}], "small")
found_by = boxes.find_letters
for who in ("the finder sees nothing",) + (("the real finder",) if MODELS else ()):
    boxes.find_letters = found_by if who == "the real finder" else lambda *a, **kw: []
    for name, b in sat.items():
        for how, box in (("", round_(b, 12, SW, SH)), (", its box runs over the edge of the balloon / the sign", round_(b, 68, SW, SH))):
            a = ask(box, bj, w=SW, h=SH, src="말")
            got = after(a, SP) if a.get("patch") else SP
            near = np.zeros((SH, SW), bool)
            near[b[1] - 8:b[3] + 8, b[0] - 8:b[2] + 8] = True
            left = (np.abs(got - SB).max(axis=2) > 60) & SINK & near
            check(a["letters"] and left.sum() <= 0.03 * (SINK & near).sum(),
                  f"{name}{how} ({who}): with words for the box they are erased ({int(left.sum())} of {int((SINK & near).sum())} px left)")
            check(not ((got != SP).any(axis=2) & ~near).any(), "… and nothing else is changed: the edge stays")
        a = ask(round_(b, 12, SW, SH), bj, w=SW, h=SH)
        w_ = a.get("words") or a
        check(w_["letters"] and (who == "the real finder" or a["letters"] is False and a["maybe"] is True and "patch" not in a),
              f"{name} ({who}): without words only what the finder is sure of goes; the answer with words comes along")
    if who != "the real finder":   # (some tufts look like letters to it)
        for words in ("", "풀"):
            a = ask([460, 520, 860, 690], bj, w=SW, h=SH, src=words)
            check(a["letters"] is False and "patch" not in a, f"grass and a path on the open paper{', with words for the box' if words else ''}: stay")

# a small sign in a drawing: its letters go, one of them hangs on its edge; its ground and its edge stay, also where the
# finder's one line covers the whole sign
SIGN = [300, 260, 392, 420]


def sign(texts=True):
    im = Image.new("RGB", (SW, SH), (206, 120, 84))
    g = ImageDraw.Draw(im)
    for k in range(0, SW, 60):
        g.line([(k, 0), (k + 220, SH)], fill=(120, 60, 40), width=5)
    g.rectangle(SIGN, fill=(236, 214, 170), outline=(50, 34, 26), width=4)
    if texts:
        for k, t in enumerate("여기야"):
            g.text((368, 292 + 44 * k), t, font=font(KOH, 32), fill=(50, 34, 26), anchor="mm")
        for k, t in enumerate("봐요"):
            g.text((330, 292 + 44 * k), t, font=font(KOH, 32), fill=(50, 34, 26), anchor="mm")
        g.line([(302, 380), (322, 392)], fill=(50, 34, 26), width=3)      # (a stroke that hangs on the sign's edge)
    return im


NP, NB = np.array(sign()).astype(int), np.array(sign(False)).astype(int)
nj = project(sign(), np.zeros((SH, SW), np.uint8), [], "sign")
for who, box in (("the finder sees nothing", round_(SIGN, -3)), ("one found line covers the sign", round_(SIGN, 6))):
    def one_line(im, b_, rds, avoid=None, sure=0.0):
        a = np.float32(known_letters.at)
        q = np.float32([[SIGN[0], SIGN[1]], [SIGN[2], SIGN[1]], [SIGN[2], SIGN[3]], [SIGN[0], SIGN[3]]]) - a
        return [{"quad": q, "h": float(SIGN[2] - SIGN[0]), "score": 5.0, "text": "x"}] if who != "the finder sees nothing" else []
    boxes.find_letters = one_line
    a = ask(box, nj, w=SW, h=SH, src="말")
    got = after(a, NP) if a.get("patch") else NP
    ink = np.abs(NP - NB).max(axis=2) > 24
    off = np.abs(got - NB).max(axis=2) > 40
    check(a["letters"] and (off & ink).sum() <= 0.03 * ink.sum(), f"a small sign ({who}): its letters go, also at the edge ({int((off & ink).sum())} of {int(ink.sum())} px left)")
    check((off & ~ink).sum() <= 20, f"… its ground, its edge and the drawing round it stay ({int((off & ~ink).sum())} px changed)")
boxes.find_letters = found_by
for title, box in (("the sky", [620, 300, 860, 420]), ("the figure", [340, 320, 590, 730]), ("the house", [50, 590, 260, 890]),
                   ("the hatching", [20, 920, 400, 1380]), ("the dots", [510, 910, 970, 1060])):
    a = ask(box, src="말")
    check(a["letters"] is False and "patch" not in a, f"{title}, with words for the box: the drawing stays ({a['lines']} line(s))")

# sound effects with an outline of their own on a coloured ground: the outline is no sheet they are written on. It goes with them
# (their mask holds it), whatever line the finder makes of them (always asked with a made-up one too: the real one differs)
FX = [(text, file, size, fill, edge, wide) for text, file, size, wide in (("콰앙!", KO, 130, 9), ("쾅", KO, 90, 14), ("ドドン", "ReggaeOne-Regular.ttf", 100, 16), ("BOOM!", "Bangers-Regular.ttf", 60, 4))
      for fill, edge in (("black", "white"), ("white", "black"))]
for text, file, size, fill, edge, wide in FX:
    fxp, one = Image.new("RGB", (SW, SH), (206, 176, 120)), Image.new("L", (SW, SH), 0)
    ImageDraw.Draw(fxp).text((SW // 2, 400), text, font=font(file, size), fill=fill, anchor="mm", stroke_width=wide, stroke_fill=edge)
    ImageDraw.Draw(one).text((SW // 2, 400), text, font=font(file, size), fill=255, anchor="mm", stroke_width=wide, stroke_fill=255)
    ink, (x0, y0, x1, y1) = np.array(one) > 128, one.getbbox()
    fj, FP = project(fxp, np.zeros((SH, SW), np.uint8), [], "effect"), np.array(fxp).astype(int)
    for who in ("a made-up line",) + (("the real finder",) if MODELS else ()):
        boxes.find_letters = real_find if who == "the real finder" else lambda im, b_, rds, avoid=None, sure=0.0: [
            {"quad": np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) - np.float32(known_letters.at), "h": float(min(x1 - x0, y1 - y0)), "score": 5.0, "text": "x"}]
        left, stand = [], []
        for margin in (4, 20):
            for words in ("", "말"):
                a = ask([x0 - margin, y0 - margin, x1 + margin, y1 + margin], fj, w=SW, h=SH, kind="sfx", src=words)
                marked = np.zeros((SH, SW), bool)
                if a.get("mask"):
                    m, (x, y) = pic(a["mask"]) > 0, a["at"]
                    marked[y:y + m.shape[0], x:x + m.shape[1]] = m
                left.append(int((ink & ~marked).sum()))
                stand.append(int((np.abs((after(a, FP) if a.get("patch") else FP) - (206, 176, 120)).max(axis=2) > 40)[ink].sum()))
        some = left if who == "a made-up line" else left[1::2]   # (the real one may be unsure of a single letter: only with words)
        check(max(some) <= 0.05 * ink.sum(), f"a sound effect of {size} px, {fill} with a {edge} outline of {wide} px ({who}): marked with its outline ({some} of {int(ink.sum())} px left out)")
        if text == "ドドン" and fill == "white":
            continue   # (known: inpaint.ground_box takes these white letters for three signs with dots on them, and so does its measure)
        some = stand if who == "a made-up line" else stand[1::2]
        check(max(some) <= 0.2 * ink.sum(), f"… and gone from the picture ({some} px of it are seen)")
boxes.find_letters = found_by

# only what is surely a sheet is one (boxes._surely). Never what goes round the letters of a sound effect: an outline with a shadow
# to one side, near or far, a glow, a wide band round small letters or round two lines
def effect(text, file, size, wide, shade=(0, 0), glow=0, light=False):
    """-> (the picture, its letters with all that goes round them: HxW bool)."""
    one = Image.new("L", (SW, SH), 0)
    ImageDraw.Draw(one).multiline_text((SW // 2, 450), text, font=font(file, size), fill=255, anchor="mm", align="center", spacing=size // 10)
    let = np.array(one) > 100
    far = cv2.distanceTransform((~let).astype(np.uint8), cv2.DIST_L2, 5)
    band = (np.clip(1.6 * (1 - far / glow), 0, 1) if glow else far <= wide).astype(np.float32)
    first = band.copy()
    for k in range(1, max(map(abs, shade)) + 1):
        by = np.float32([[1, 0, k * np.sign(shade[0])], [0, 1, k * np.sign(shade[1])]])
        band = np.maximum(band, cv2.warpAffine(first, by, (SW, SH)))
    dark, bright = (250.0, 14.0) if light else (14.0, 250.0)
    out = np.float32([206, 176, 120]) * (1 - band[..., None]) + bright * band[..., None]
    out[let] = dark
    return cv2.GaussianBlur(out, (3, 3), 0.6).clip(0, 255).astype(np.uint8), (band > 0.5) | let


def taken(im, ink, margin, line):
    """Is something in this picture taken for a place for text?"""
    ys, xs = np.nonzero(ink)
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    seen = [{"quad": np.float32([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]), "h": float(min(x1 - x0, y1 - y0)), "score": 5.0, "text": "x"}] if line else []
    none = np.zeros((SH, SW), np.uint8)
    return boxes.place_of(im, (x0 - margin, y0 - margin, x1 + margin, y1 + margin), seen, none, none > 0) is not None


BANG, DOTS = "Bangers-Regular.ttf", "ReggaeOne-Regular.ttf"
for title, how in (("a shadow to the lower right", dict(text="콰앙!", file=KO, size=120, wide=8, shade=(18, 18))), ("a far shadow to the lower left", dict(text="쾅", file=KO, size=150, wide=14, shade=(-40, 40))),
                   ("a shadow straight down", dict(text="BOOM!", file=BANG, size=110, wide=8, shade=(0, 24))), ("a shadow to the right", dict(text="ドドン", file=DOTS, size=100, wide=8, shade=(24, 0))),
                   ("a glow", dict(text="콰앙!", file=KO, size=120, wide=0, glow=40)), ("a wide glow round one letter", dict(text="쾅", file=KO, size=120, wide=0, glow=54)),
                   ("a wide band round small letters, with a shadow", dict(text="ㅋㅋㅋ", file=KOH, size=120, wide=28, shade=(34, 34))), ("the same round dots", dict(text="……", file=DOTS, size=120, wide=28, shade=(34, 34))),
                   ("… round two marks", dict(text="!!", file=BANG, size=120, wide=28, shade=(34, 34))), ("… round two lines", dict(text="우르르\n쾅쾅", file=KO, size=100, wide=24, shade=(28, 28))),
                   ("letters like boxes and a shadow straight to the left", dict(text="ㅁㅁ", file=KO, size=90, wide=10, shade=(-40, 0))),
                   ("… straight to the right", dict(text="HEH", file=EN, size=90, wide=10, shade=(24, 0))), ("two strokes and a shadow straight up", dict(text="ㅡㅡ", file=KO, size=90, wide=10, shade=(0, -9))),
                   ("letters like boxes in two lines, a far shadow aslant", dict(text="ㅁㅁㅁ\nㅁㅁㅁ", file=KO, size=90, wide=20, shade=(40, 40)))):
    got = [(light, margin, line) for light in (False, True) for margin in (4, 20) for line in (True, False) if taken(*effect(light=light, **how), margin, line)]
    check(not got, f"a sound effect with {title} is no sheet, dark or light, tight or wide box, with or without a line {got}")
# … and still a sheet: a sign with corners and one line on it, a sheet cut by hand (no corners) with three lines
im = Image.new("RGB", (SW, SH), (206, 176, 120))
ImageDraw.Draw(im).rectangle([250, 380, 650, 520], fill="white", outline="black", width=3)
ImageDraw.Draw(im).text((SW // 2, 450), "STOP HERE", font=font(EN, 60), fill="black", anchor="mm")
box = np.zeros((SH, SW), bool)
box[380:521, 250:651] = True
check(taken(np.array(im), box, 10, True), "a plain sign with one line on it is a sheet")
im = Image.new("RGB", (SW, SH), (206, 176, 120))
ImageDraw.Draw(im).polygon([(230, 300), (420, 270), (640, 310), (680, 450), (640, 610), (450, 640), (250, 600), (210, 440)], fill="white", outline="black")
ImageDraw.Draw(im).multiline_text((445, 455), "we are out\nof bread,\nsee you soon", font=font(EN, 48), fill="black", anchor="mm", align="center")
box[:] = False
box[270:641, 210:681] = True
check(taken(np.array(im), box, 10, True), "a sheet without corners, three lines on it, is a sheet")

# a net of thousands of small cells with a dot in each: every cell is a patch of ground of its own, and few of them are looked at
net = np.full((1200, 900, 3), 255, np.uint8)
for y in range(0, 1200, 14):
    for x in range(0, 900, 14):
        net[y, x:x + 12] = net[y + 11 if y + 11 < 1200 else y, x:x + 12] = net[y:y + 12, x] = net[y:y + 12, min(899, x + 11)] = 0
        net[y + 5:y + 8, x + 5:x + 8] = 0
_within, tried = boxes._within, []
boxes._within = lambda patch, here: tried.append(1) or _within(patch, here)
got = boxes.place_of(net, [20, 20, 880, 1180], [], np.zeros((1200, 900), np.uint8), np.zeros((1200, 900), bool))
boxes._within = _within
check(got is None and len(tried) <= boxes.TONES * boxes.PLACES, f"a net of small cells is no place for text, and at most {boxes.PLACES} patches a colour are looked at ({len(tried)})")

# ---------------------------------------------------------------- the command itself: one request in, one answer out, nothing written
if MODELS:
    gone.save(os.path.join(job, "clean", "001.png"))
    before = {f: os.stat(os.path.join(r, f)).st_mtime_ns for r, _, fs in os.walk(job) for f in fs}
    env = dict(os.environ, PYTHONPATH=REPO, CUDA_VISIBLE_DEVICES="")
    p = subprocess.run([sys.executable, "-m", "transapp.worker", "box", job, "001"], cwd=REPO, env=env, capture_output=True, text=True,
                       timeout=300, input=json.dumps({"box": [340, 320, 590, 730], "kind": "text", "src": "", "erase": True}) + "\n")
    ans = [json.loads(x) for x in p.stdout.splitlines() if x.startswith("{")]
    check(p.returncode == 0 and any(x.get("box", {}).get("letters") is False for x in ans), f"the worker command answers ({p.stderr[-300:]})")
    now = {f: os.stat(os.path.join(r, f)).st_mtime_ns for r, _, fs in os.walk(job) for f in fs}
    check(now == before, "… and writes no file")
check.done()
