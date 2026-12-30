# SPDX-License-Identifier: AGPL-3.0-only
"""worker/painted_label.letters and its place in worker/inpaint.py: of words on a painted label (at a slant, bent, half in shadow) whose text mask is
their whole box the letters alone go; the label, its edge and an icon on it stay. Where that is not sure the page is erased as ever, to the pixel.
Drawn test pictures only, no model (its place: cv2.inpaint).
Usage: <python> tests/test_worker_painted_label.py"""
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402
from transapp.worker import inpaint as ip  # noqa: E402
from transapp.worker import painted_label as pl  # noqa: E402

cv2.setNumThreads(1)
check = pagekit.Checker()
W, H, X, Y = 400, 300, 200, 150
FONTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
GLASS, PAPER, INK, RED = (52, 96, 150), (226, 188, 134), (44, 32, 28), (206, 66, 52)


def h2(font, words):
    b = font.getbbox(words)
    return b[3] - b[1]


def jar(words, angle=0, bend=0.0, size=30, face="ComicNeue-Bold.ttf", dark=0.55, icon=False, strokes=False, high=1.9, drop=0, below=""):
    """A glass jar with a label: `angle` its slant, `bend` how far it is bent, `dark` the light left at its shadow end, `strokes`: a drawing runs over it, `high`:
    its height in letters, `drop`: the words so far down on it, `below`: a row in letters of half the size under them.
    -> (the picture without the words, with them, where they stand, where the label is, where the icon is)"""
    flat = {k: Image.new("L", (W, H), 0) for k in ("label", "edge", "icon", "rim", "words")}
    font = ImageFont.truetype(os.path.join(FONTS, face), size)
    x0, y0, x1, y1 = font.getbbox(words)
    w, h, left = x1 - x0, high * size, 1.5 * size if icon else 0
    at = (X - w / 2 - 0.5 * size - left, Y - h / 2, X + w / 2 + 0.5 * size, Y + h / 2)
    ImageDraw.Draw(flat["label"]).rectangle(at, fill=255)
    ImageDraw.Draw(flat["edge"]).rectangle(at, outline=255, width=3)
    if icon:
        c = (at[0] + 1.05 * size, Y)
        ImageDraw.Draw(flat["icon"]).ellipse((c[0] - 0.5 * size, c[1] - 0.5 * size, c[0] + 0.5 * size, c[1] + 0.5 * size), fill=255)
        ImageDraw.Draw(flat["rim"]).ellipse((c[0] - 0.5 * size, c[1] - 0.5 * size, c[0] + 0.5 * size, c[1] + 0.5 * size), outline=255, width=2)
    ImageDraw.Draw(flat["words"]).text((X - w / 2 - x0, Y - (y0 + y1) / 2 + drop), words, font=font, fill=255)
    if below:
        f2 = ImageFont.truetype(os.path.join(FONTS, face), size // 2)
        ImageDraw.Draw(flat["words"]).text((X - f2.getlength(below) / 2, Y + h2(font, words) / 2 + 0.3 * size + drop), below, font=f2, fill=255, anchor="lt")
    yy, xx = np.mgrid[:H, :W].astype(np.float32)
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    u, v = (xx - X) * c + (yy - Y) * s, (yy - Y) * c - (xx - X) * s
    m = {k: cv2.remap(np.asarray(p, np.float32) / 255, (u + X).astype(np.float32), (v - bend * u * u + Y).astype(np.float32), cv2.INTER_LINEAR)[..., None] for k, p in flat.items()}
    light = np.clip(1 - (1 - dark) * (u / w + 0.5), dark, 1)[..., None]
    a = np.zeros((H, W, 3), np.float32) + np.array(GLASS, np.float32)
    for i in range(-300, W, 46):
        cv2.line(a, (i, 0), (i + 190, H), (34, 62, 104), 3, cv2.LINE_AA)
    for k, col in (("label", np.array(PAPER) * light), ("edge", INK), ("icon", np.array(RED) * light), ("rim", INK)):
        a = a * (1 - m[k]) + np.array(col, np.float32) * m[k]
    if strokes:
        for i in range(0, W, 17):
            cv2.line(a, (i, 50), (i + 55, 260), (90, 70, 60), 2, cv2.LINE_AA)
    a += np.random.default_rng(1).normal(0, 2, a.shape)
    full = a * (1 - m["words"]) + np.array(INK, np.float32) * m["words"]
    return tuple(np.clip(p + 0.5, 0, 255).astype(np.uint8) for p in (a, full)) + (m["words"][..., 0] > 0.1, m["label"][..., 0] > 0.5, m["icon"][..., 0] > 0.5)


def box_of(on, by=3, low=0):
    ys, xs = np.nonzero(on)
    return [int(xs.min()) - by, int(ys.min()) - by + low, int(xs.max()) + 1 + by, int(ys.max()) + 1 + by + low]


def mask_of(b):
    tm = np.zeros((H, W), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    return tm


def erased(im, boxes, read):
    """-> (the page as the app erases it, the faults its report names)"""
    tl, bl = np.zeros((H, W), np.int32), np.zeros((H, W), np.int32)
    for i, b in enumerate(boxes):
        tl[mask_of(b) & (tl == 0)] = i + 1
    blocks = [{"id": i + 1, "bbox": b, "bubble": None, "kind": "text", "lines": [b], "src": t} for i, (b, t) in enumerate(zip(boxes, read))]
    lay = {"w": W, "h": H, "src": "en", "blocks": blocks, "bubbles": [],
           "units": [{"id": b["id"], "blocks": [b["id"]], "bubble": None, "kind": "text", "bbox": b["bbox"]} for b in blocks]}
    out = ip.erase_picture(im, lay, tl, bl, ip.dilate(tl > 0, 2), [b["id"] for b in blocks], lambda c, k: cv2.inpaint(c, k.astype(np.uint8), 5, cv2.INPAINT_TELEA))[0]
    return out, [e.get("fault") for e in ip.measure(lay, tl, bl, lay["units"], np.zeros(tl.shape, bool), im, out).values()]


def as_ever(im, boxes, read):
    was, pl.letters = pl.letters, lambda *a, **k: None
    try:
        return erased(im, boxes, read)[0]
    finally:
        pl.letters = was


def compared(clean, out, on):
    """-> (px of the old letters left, px elsewhere that changed, how far the ground under the letters is off, sum over R, G, B)"""
    off = np.abs(out.astype(int) - clean).sum(axis=2)
    return int((off > 90)[on].sum()), int((off > 45)[~ip.dilate(on, 4)].sum()), float(off[on].mean())


# ---- the letters go, the label stays
CASES = {"at a slant": ("OLD PLUM JAM", dict(angle=-27)), "at a slight slant": ("WARM RAIN", dict(angle=8)), "bent": ("THIN SMOKE", dict(bend=0.0012, angle=-6)),
         "steep": ("LAST SNOW", dict(angle=-48)), "in small letters": ("Aunt Pim's best", dict(angle=-14, face="ComicNeue-Regular.ttf")),
         "with dots over the letters": ("GRÜNER BÄRENTEE", dict(angle=-16, size=26)), "with dots over small letters": ("süße Möhren für dich", dict(angle=9, size=24)),
         "in deep shadow": ("OLD PLUM JAM", dict(angle=12, dark=0.38)), "in Korean": ("할머니의 자두잼", dict(angle=-12, face="NanumGothic-Bold.ttf"))}
for name, (words, how) in CASES.items():
    clean, im, on, label, _ = jar(words, **how)
    out, faults = erased(im, [box_of(on)], [words])
    left, lost, off = compared(clean, out, on)
    check(left <= 0.01 * on.sum() and lost < 30 and off < 25 and faults in ([], [None]),
          f"a label {name}: the letters go, the label stays ({left} px of {int(on.sum())} left, {lost} px of the drawing, ground {off:.0f} off, {faults})")

clean, im, on, label, _ = jar("OLD PLUM JAM", angle=-10)
for low in (6, 10):
    left, lost, off = compared(clean, erased(im, [box_of(on, low=low)], ["OLD PLUM JAM"])[0], on)
    check(left <= 0.01 * on.sum() and lost < 30 and off < 25, f"a box that lies {low} px too low: the tops of the letters go too ({left} px left, {lost} px of the drawing, ground {off:.0f} off)")

clean, im, on, label, icon = jar("WARM RAIN", angle=-12, icon=True)
for name, b in (("the words alone", box_of(on)), ("words and icon", box_of(on | icon))):
    left, lost, off = compared(clean, erased(im, [b], ["WARM RAIN"])[0], on)
    check(left <= 0.01 * on.sum() and lost < 30, f"an icon beside the words, the box round {name}: it stays ({left} px left, {lost} px of the drawing)")

# (a label in even light: the looks at plain paper have the first word only when nothing but the words stands in their box: an icon would go with them)
for name, more in (("an icon", True), ("nothing else", False)):
    clean, im, on, label, icon = jar("WARM RAIN", icon=more, dark=1)
    tm = mask_of(box_of(on | icon))
    one = pl.letters(im, tm, "WARM RAIN")
    says = one is not None and ip.same_paper(im, one, tm, np.zeros(tm.shape, bool), np.median(clean[label & ~icon], axis=0))
    check(one is not None and bool(says) == (not more), f"{name} beside the words on an even label: plain paper {'has' if says else 'has not'} the first word")

# ---- not sure: as ever, to the pixel
clean, im, on, _, _ = jar("OLD PLUM JAM", angle=-20)
b = box_of(on)
check(pl.letters(im, mask_of(b), "OLD PLUM JAM") is not None, "(found, when nothing speaks against it)")
crossed = jar("OLD PLUM JAM", angle=-20, strokes=True)
hangs = jar("OLD PLUM JAM", angle=-20, high=1.1, drop=9)
half = on.copy()
half[:, X:] = False
for name, pic, read, others in (("a drawing runs through them", crossed[1], "OLD PLUM JAM", None), ("letters grown together with the label's edge", hangs[1], "OLD PLUM JAM", None),
                                ("half of them are another text's", im, "OLD PLUM JAM", half), ("far more was read than stands there", im, "OLD PLUM JAM AND A SPOON OF HONEY", None),
                                ("two letters read", im, "OK", None), ("nothing read", im, None, None), ("nothing stands there", clean, "OLD PLUM JAM", None)):
    told = []
    check(pl.letters(pic, mask_of(b), read, others, told) is None and told, f"not sure, {name} ({told[-1] if told else None})")
for words, angle, size, face in (("MILK", -4, 36, "ComicNeue-Bold.ttf"), ("Dry Mint", 25, 34, "RussoOne-Regular.ttf")):
    clean2, two_rows, on2, _, _ = jar(words, angle=angle, size=size, high=2.9, drop=-0.45 * size, face=face, below="since the flood")
    got = pl.letters(two_rows, mask_of(box_of(on2)), words + " since the flood")
    left = int(on2[got[0]][~got[2]].sum()) if got else 0
    check(left <= 0.03 * on2.sum(), f"{words}, a row in small letters under it, all in one box: all of the words or none, never the small row alone ({'none' if got is None else f'{left} px left'})")
for name, pic in (("a drawing runs through them", crossed[1]), ("letters grown together with the label's edge", hangs[1])):
    check(np.array_equal(erased(pic, [b], ["OLD PLUM JAM"])[0], as_ever(pic, [b], ["OLD PLUM JAM"])), f"{name}: erased as ever, to the pixel")

# (more than one line in the box, or a sign the line doesn't take in: all of it goes or none, never a part)
def written(ground, rows, size, face="ComicNeue-Bold.ttf", edge=0, at=(110, 110), slant=0):
    """`rows` = (words, x, y) drawn soft on `ground`, turned by `slant`, with a white edge `edge` px wide -> (picture, where the words stand)"""
    m = {}
    for k, wide in (("edge", 3 * edge), ("words", 0)):
        p = Image.new("L", (3 * W, 3 * H))
        for t, x, y in rows:
            ImageDraw.Draw(p).text((3 * (at[0] + x), 3 * (at[1] + y)), t, font=ImageFont.truetype(os.path.join(FONTS, face), 3 * size), fill=255, stroke_width=wide)
        m[k] = np.asarray(p.rotate(slant, Image.BICUBIC).resize((W, H), Image.LANCZOS), np.float32)[..., None] / 255
    a = ground.astype(np.float32)
    if edge:
        a = a * (1 - m["edge"]) + 255 * m["edge"]
    return (a * (1 - m["words"]) + 16 * m["words"] + 0.5).astype(np.uint8), m["words"][..., 0] > 0.1


white = np.zeros((H, W, 3), np.uint8) + np.array([253, 251, 252], np.uint8)
grass = np.clip(np.array([70, 130, 96]) + np.mgrid[:H, :W][1][..., None] * np.array([0.22, 0.02, -0.08]), 0, 255).astype(np.uint8)
for name, ground, rows, size, read, more in (
        ("two lines, one short", white, (("Oh,", 40, 0), ("wer ist da?", 0, 30)), 26, "Oh, ist da?", {}),
        ("two lines in Japanese", white, (("ようこそ", 0, 0), ("はじめます!", 6, 34)), 26, "ようこそはじめます!", {"face": "LXGWMarkerGothic-Regular.ttf"}),
        ("a shout twice, at a slant", grass, (("Hoppla!", 0, 0), ("Hoppla!", 20, 34)), 26, "Hoppla! Hopp!", {"slant": 45}),
        ("a sign apart from its letters", white, (("@", 0, -1), ("tilomalt", 42, 0)), 22, "@tilomalt", {"face": "ComicNeue-Regular.ttf"})):
    if not os.path.exists(os.path.join(FONTS, more.get("face", "ComicNeue-Bold.ttf"))):
        check(False, f"{name}: the font is not there")
        continue
    pic, on = written(ground, rows, size, **more)
    got = pl.letters(pic, mask_of(box_of(on)), read)
    left = int((on & (pic.mean(axis=2) < 100))[got[0]][~got[2]].sum()) if got else 0
    check(left <= 2, f"{name}: all of the words or none ({'none' if got is None else f'{left} px left'})")

# (the next line's dots reach into this line's box, and its own box begins below their tips: nothing of them stays either)
for size in (22, 26):
    rows = (("Wir singen leise", 0, 0), ("ihr hört ihm lieb zu", 0, int(1.25 * size)))
    pic, on = written(white, rows, size)
    b, top = box_of(on), int(np.flatnonzero(written(white, rows[1:], size)[1].any(axis=1)).min())
    for more in (2, 4):
        tm, other = mask_of([b[0], b[1], b[2], top + more]), mask_of([b[0], top + more, b[2], b[3]])
        got = pl.letters(pic, tm, "Wir singen leise", other)
        left = int((on & tm & (pic.mean(axis=2) < 150))[got[0]][~got[2]].sum()) if got else -1
        check(got is not None and not left, f"{size} px, the next line's dots reach {more} px into the box: nothing of them stays, nor of a letter's tail ({'none' if got is None else f'{left} px left'})")

# (a white edge round the letters of a name is no label: it goes with them, or a blot stays)
lines = np.zeros((H, W, 3), np.uint8) + np.array([172, 230, 190], np.uint8)
for x in range(-200, W, 90):
    cv2.line(lines, (x, 0), (x + 170, H), (120, 200, 160), 2, cv2.LINE_AA)
for size, edge in ((18, 3), (30, 5)):
    pic, on = written(lines, (("Tilda Rosenbaum", 0, 0),), size, edge=edge, at=(60, 130))
    told = []
    check(pl.letters(pic, mask_of(box_of(on, by=2)), "Tilda Rosenbaum", None, told) is None, f"a name of {size} px in a white edge is no label ({told[-1]})")

# ---- what has its own way keeps it
page = np.full((H, W, 3), 255, np.uint8)
pil = Image.fromarray(page)
ImageDraw.Draw(pil).text((70, 120), "Bring the lamp.", font=ImageFont.truetype(os.path.join(FONTS, "ComicNeue-Bold.ttf"), 34), fill=(16, 16, 16))
plain = np.asarray(pil)
b2 = box_of(plain.mean(axis=2) < 200)
check(np.array_equal(erased(plain, [b2], ["Bring the lamp."])[0], as_ever(plain, [b2], ["Bring the lamp."])), "words on white paper: as ever, to the pixel")
seen, was = [], pl.letters
pl.letters = lambda *a, **k: seen.append(1)
try:
    erased(plain, [b2], ["Bring the lamp."])
finally:
    pl.letters = was
check(not seen, "… the label's look isn't even asked there")

# (two lines read as two texts on an even balloon the map doesn't know, their boxes one over the other: the look says yes to the upper one, but its
# paper is even and found: it has its way)
two = ["ihr übt sie für mich,", "jede Reise ist kühn."]
soft = Image.new("L", (3 * W, 3 * H))
ImageDraw.Draw(soft).text((300, 360), "\n".join(two), font=ImageFont.truetype(os.path.join(FONTS, "ComicNeue-Bold.ttf"), 66), fill=255)
soft = np.asarray(soft.resize((W, H), Image.LANCZOS), np.float32)[..., None] / 255
on = soft[..., 0] > 0.1
b3 = box_of(on, by=4)
sheet = np.zeros((H, W, 3), np.uint8) + np.array(GLASS, np.uint8)
cv2.ellipse(sheet, ((b3[0] + b3[2]) // 2, (b3[1] + b3[3]) // 2), (128, 52), 0, 0, 360, (253, 253, 253), -1)
cv2.ellipse(sheet, (b3[2] + 10, b3[3] + 14), (42, 30), 20, 0, 360, (250, 214, 190), -1)
balloon = (sheet * (1 - soft) + 16 * soft + 0.5).astype(np.uint8)
y = int((np.flatnonzero(~on[b3[1] + 8:b3[3] - 8].any(axis=1)) + b3[1] + 8).max())
bs = [[b3[0] - 4, b3[1] - 6, b3[2] + 4, y + 7], [b3[0] - 4, y - 1, b3[2] + 4, b3[3] + 6]]
yes = pl.letters(balloon, mask_of(bs[0]), two[0]) is not None
out, ever = erased(balloon, bs, two)[0], as_ever(balloon, bs, two)
left = int((on & (balloon.mean(axis=2) < 150) & (np.abs(out.astype(int) - balloon).sum(axis=2) < 60)).sum())
check(yes and np.array_equal(out, ever) and not left, f"two lines on an even balloon: as ever, to the pixel ({'the look says yes' if yes else 'not asked'}, {int((out != ever).any(axis=2).sum())} px differ, {left} px left)")

# ---- a look that fails: erased as ever, an event names the error
heard, emit_ = [], ip.emit
ip.emit, pl.letters = (lambda **k: heard.append(k)), (lambda *a, **k: 1 // 0)
try:
    out = erased(im, [b], ["OLD PLUM JAM"])[0]
finally:
    ip.emit, pl.letters = emit_, was
check(heard and all(h == {"label_error": "ZeroDivisionError"} for h in heard) and np.array_equal(out, as_ever(im, [b], ["OLD PLUM JAM"])),
      f"a look that fails: erased as ever, the error is named ({heard[:1]})")
check.done()
