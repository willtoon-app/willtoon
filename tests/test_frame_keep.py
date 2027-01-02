# SPDX-License-Identifier: AGPL-3.0-only
"""A caption box's drawn frame is kept: inpaint must not paint over the frame of a box-shaped text mask.

The reader's glyph mask for a caption box is often the box itself (measured on a real page: 10 of 10 caption blocks had a
text mask covering 100 % of their box). Then the erase mask is the whole box grown by r, so the box's drawn frame - which
lies on and just outside its border - sits inside that mask and gets painted in paper colour.
frame_protect() finds that line, the caller takes it out of the erase, and every fill on the way (the plain paper fill, the
balloon fill and its "any ink inside the box" pass) is told to leave it alone.

Made-up pages only, the paper-fill paths only: LaMa is a stub that fails the test if it is ever loaded and TRANSAPP_MODELS
points at an empty folder. Checks: a framed caption keeps its frame while its letters still go; a frameless box returns no
protect mask; the protect mask can only shrink the erase; the switch off is inert; a text block on dark art is not a paper
caption; the caller skips sound effects; LaMa is never needed. A caption read line by line (each line's mask its whole box)
keeps no letters as a "frame"; a box-shaped mask reaching over a balloon's drawn outline is cut there (past_outline), but
not where a letter stands on that outline or crosses it.
Run: python tests/test_frame_keep.py (from the repo, with the worker's Python)
"""
import inspect
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import inpaint as ip  # noqa: E402

check = Checker()
lama_loaded = []


class NoLama:
    def __init__(self, *a, **kw):
        lama_loaded.append(1)
        raise RuntimeError("LaMa must not be loaded in this test")


ip.Lama = NoLama


def frame_dark(im, box, w=3):
    """Dark pixels on the four border strips of `box` - the drawn frame, the thing that must survive."""
    x0, y0, x1, y1 = [int(v) for v in box]
    return int(((im[y0:y0 + w, x0:x1] < 100).sum() + (im[y1 - w:y1, x0:x1] < 100).sum()
                + (im[y0:y1, x0:x0 + w] < 100).sum() + (im[y0:y1, x1 - w:x1] < 100).sum()))


# ---------------------------------------------------------------- 1. a framed caption keeps its frame, loses its letters
# The real page's worst block is a caption inside a balloon (bubble=4, the map covers 93 % of its box), and that is the
# path whose fill paints the frame - so the fixture is a balloon with a drawn caption box inside it.
job = pagekit.new_job("frame_keep", {"src": "ja", "dst": "en", "sfx": False})
p = pagekit.Page(900, 1200, "ja")
u1 = p.balloon(410, 480, 290, 220, src="あいうえお", vertical=True)   # box-shaped text mask inside a balloon
box = [int(v) for v in p.blocks[-1]["bbox"]]
p.dr.rectangle([box[0], box[1], box[2] - 1, box[3] - 1], outline="black", width=3)
p.write(job, clean=False)
pagekit.write_trans(job, {u1: {"tr": "x"}})
srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
n_frame = frame_dark(srcim, box)
check(n_frame > 400, f"the made-up caption has a drawn frame ({n_frame} dark border px)")

ip.inpaint(job, [])
clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))
kept = frame_dark(clean, box)
check(kept >= 0.85 * n_frame, f"the frame survives the erase ({kept} of {n_frame} dark border px)")
inner = clean[box[1] + 10:box[3] - 10, box[0] + 10:box[2] - 10]
check(int((inner < 100).sum()) <= 0.02 * inner.size,
      f"and the letters inside it are still erased ({(inner < 100).sum()} dark px left inside)")

# ---------------------------------------------------------------- 2. frame_protect's own contract
tl = np.array(Image.open(os.path.join(job, "masks", "001_text.png"))).astype(np.int32)
bl = np.array(Image.open(os.path.join(job, "masks", "001_bubbles.png")))
lay = json.load(open(os.path.join(job, "layout", "001.json"), encoding="utf-8"))
bid = lay["blocks"][0]["id"]
im = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB")).astype(np.float32)
tm = tl == bid
keep = ip.frame_protect(im, tm, box, 7, None, bl, lay["blocks"][0].get("bubble"))
check(keep is not None and int(keep.sum()) > 100, f"frame_protect finds the line ({None if keep is None else int(keep.sum())} px)")
if keep is not None:
    grown = ip.dilate(tm, 7)
    before, after = int(grown.sum()), int((grown & ~keep).sum())
    check(after < before, f"the erase mask loses the frame ({before} -> {after} px)")

ip.FRAME_KEEP = False
off = ip.frame_protect(im, tm, box, 7, None, bl, lay["blocks"][0].get("bubble"))
ip.FRAME_KEEP = True
check(off is None, "with the switch off nothing is protected (the previous behaviour is recoverable)")

# ---------------------------------------------------------------- 3. a frameless box costs nothing
job2 = pagekit.new_job("frame_keep_noframe", {"src": "ja", "dst": "en", "sfx": False})
p2 = pagekit.Page(900, 1200, "ja")
u2 = p2.balloon(410, 480, 290, 220, src="かきくけこ", vertical=True)   # no drawn frame
box2 = [int(v) for v in p2.blocks[-1]["bbox"]]
p2.write(job2, clean=False)
pagekit.write_trans(job2, {u2: {"tr": "x"}})
tl2 = np.array(Image.open(os.path.join(job2, "masks", "001_text.png"))).astype(np.int32)
bl2 = np.array(Image.open(os.path.join(job2, "masks", "001_bubbles.png")))
im2 = np.array(Image.open(os.path.join(job2, "src", "001.png")).convert("RGB")).astype(np.float32)
keep2 = ip.frame_protect(im2, tl2 == 1, box2, 7, None, bl2, 0)
check(keep2 is None, "a frameless balloon returns no protect mask (the common case costs nothing)")

# ---------------------------------------------------------------- 4. lettering on dark art is not a paper caption
job3 = pagekit.new_job("frame_keep_art", {"src": "ja", "dst": "en", "sfx": False})
p3 = pagekit.Page(900, 1200, "ja")
p3.dr.rectangle([120, 120, 780, 700], fill=(40, 40, 40))          # a dark panel
p3.dr.rectangle([250, 220, 650, 600], fill=(215, 215, 215))       # a light patch on it
p3.dr.rectangle([250, 220, 650, 600], outline="black", width=3)   # with a line round it
u3 = p3.caption([250, 220, 650, 600], src="さしすせそ", vertical=True)   # box-shaped mask, but not a caption box
p3.write(job3, clean=False)
pagekit.write_trans(job3, {u3: {"tr": "x"}})
tl3 = np.array(Image.open(os.path.join(job3, "masks", "001_text.png"))).astype(np.int32)
bl3 = np.array(Image.open(os.path.join(job3, "masks", "001_bubbles.png")))
im3 = np.array(Image.open(os.path.join(job3, "src", "001.png")).convert("RGB")).astype(np.float32)
keep3 = ip.frame_protect(im3, tl3 == 1, [250, 220, 650, 600], 7, None, bl3, None)
check(keep3 is None, "letters on dark art are not treated as a framed paper caption")

# ---------------------------------------------------------------- 5. a sound effect has no frame (the s062 regression)
# An sfx block over a light panel once had 440 px "protected" as frame and its letters came out worse; the caller's guard
# is what skips non-text blocks, so assert the guard is in the code that runs.
check('kind") != "text"' in inspect.getsource(ip.paint_over), "the caller skips non-text blocks (a sound effect has no frame)")

# ---------------------------------------------------------------- 6. the fills are told about the frame
caller = inspect.getsource(ip.paint_over)
check("frame_keep" in caller and "& ~frame_keep" in caller,
      "every fill on the way is masked against the frame (the balloon fill re-adds ink inside the box)")


# ---------------------------------------------------------------- 7. a caption read line by line: no letters are kept as a "frame"
def letters(pg, x, y, n, w=30, h=34, step=36):
    """`n` made-up letters of straight strokes from (x, y): their feet and heads stand in a row, as a frame's side does."""
    for i in range(n):
        q = x + i * step
        pg.dr.rectangle([q, y, q + w, y + 4], fill="black")
        pg.dr.rectangle([q + w // 2 - 2, y, q + w // 2 + 2, y + h], fill="black")
        pg.dr.rectangle([q, y + h - 4, q + w, y + h], fill="black")


def line_block(pg, box, bubble):
    """One line as the finder gives it: its whole box is its text mask."""
    bid = len(pg.blocks) + 1
    pg.tlab[box[1]:box[3], box[0]:box[2]] = bid
    pg.blocks.append({"id": bid, "kind": "text", "bbox": list(box), "score": 1.0, "bubble": bubble, "vertical": False, "src": "가나다"})
    return bid


def report(name):
    """The erase report's entry of the page's one line."""
    with open(os.path.join(jobs_of[name], "clean", "001.json"), encoding="utf-8") as f:
        return json.load(f)["units"].get("1")


jobs_of = {}


def erased(name, pg, unit_box, bids, bubble):
    job_ = jobs_of[name] = pagekit.new_job(name, {"src": "ko", "dst": "en", "sfx": False})
    pg.units.append({"id": 1, "blocks": bids, "bubble": bubble, "kind": "text", "bbox": list(unit_box), "src": "가나다", "vertical": False, "low": False})
    pg.write(job_, clean=False)
    pagekit.write_trans(job_, {1: {"tr": "x"}})
    try:
        ip.inpaint(job_, [])
    except RuntimeError as e:   # (LaMa's stub)
        print("   ", e)
        return None, None
    return tuple(np.array(Image.open(os.path.join(job_, k, "001.png")).convert("L")).astype(int) for k in ("src", "clean"))


p7 = pagekit.Page(1000, 1400, "ko")
cap = [60, 60, 560, 200]
p7.dr.rectangle(cap, fill="white", outline="black", width=4)
p7.blab[64:197, 64:557] = 1
p7.bubbles.append({"bbox": cap, "score": 0.9})
letters(p7, 140, 80, 8); letters(p7, 104, 122, 11)
l1 = line_block(p7, [136, 77, 430, 118], 0); l2 = line_block(p7, [100, 119, 500, 160], 0)
s7, c7 = erased("frame_keep_lines", p7, cap, [l1, l2], 0)
left = None if c7 is None else int((c7[70:190, 70:550] < 120).sum())
check(left == 0, f"a caption of two lines, each with its whole box for a mask: no letter is taken for a frame ({left} dark px left)")
check(c7 is not None and frame_dark(c7, cap) >= 0.98 * frame_dark(s7, cap), "... and its drawn frame stays")

# ... nor rows of thin letters that stand so close that they are one run of ink (but not in every column along the side)
p12 = pagekit.Page(1000, 1400, "ko")
p12.dr.rectangle(cap, fill="white", outline="black", width=4)
p12.blab[64:197, 64:557] = 1
p12.bubbles.append({"bbox": cap, "score": 0.9})
for x in range(137, 428, 4):   # (two rows of small thin letters: their upright strokes, 2 px apart)
    p12.dr.rectangle([x, 80, x + 1, 99], fill="black")
    p12.dr.rectangle([x, 141, x + 1, 160], fill="black")
l12 = line_block(p12, [136, 91, 430, 150], 0)
row = ip.frame_protect(np.array(p12.im.convert("RGB")), p12.tlab == l12, p12.blocks[-1]["bbox"], 5, None, p12.blab, 0)
check(row is None, f"rows of thin letters close together are no frame ({0 if row is None else int(row.sum())} px kept)")

# ... and letters that stand 2 px above the frame's line are not part of it
p14 = pagekit.Page(1000, 1400, "ko")
p14.dr.rectangle(cap, fill="white", outline="black", width=3)
for x in range(140, 420, 24):
    p14.dr.rectangle([x, 190, x + 15, 195], fill="black")
l14 = line_block(p14, [62, 62, 558, 198], 0)
kept14 = ip.frame_protect(np.array(p14.im.convert("RGB")), p14.tlab == l14, p14.blocks[-1]["bbox"], 5)
check(kept14 is not None and kept14[198:201, 70:550].mean() > 0.9 and not kept14[186:196, 70:550].any(),
      f"letters 2 px above the drawn frame: the frame is kept, they are not ({0 if kept14 is None else int(kept14[186:196, 70:550].sum())} px of them)")

# ---------------------------------------------------------------- 8. a box-shaped mask over the balloon's outline is cut there
def balloon_page(map_rx, text_box, n, x=None, tone=False):
    pg = pagekit.Page(1000, 1400, "ko")
    pg.dr.rectangle([0, 0, 999, 700], fill=(232, 208, 130))   # a wall behind the balloon, with a pattern
    for y in range(0, 700, 60):
        pg.dr.line([0, y, 999, y], fill=(150, 130, 80), width=2)
    if tone:   # (screentone: small dots, its light ground in pieces between them)
        a = np.array(pg.im.convert("RGB"))
        yy, xx = np.ogrid[:700, :1000]
        a[:700] = np.where((((yy // 2) + (xx // 2)) % 2 == 0)[..., None], 20, 235).astype(np.uint8)
        pg.im.paste(Image.fromarray(a))
    pg.dr.ellipse([100, 100, 500, 300], fill="white", outline="black", width=5)
    yy, xx = np.ogrid[:1400, :1000]
    pg.blab[((xx - 300) / float(map_rx)) ** 2 + ((yy - 200) / 98.0) ** 2 <= 1] = 1
    pg.bubbles.append({"bbox": [100, 100, 500, 300], "score": 0.9})
    letters(pg, text_box[0] + 4 if x is None else x, 182, n)
    return pg, line_block(pg, text_box, 0), ((xx - 300) / 200.0) ** 2 + ((yy - 200) / 100.0) ** 2


p8, b8, r8 = balloon_page(198, [150, 176, 540, 222], 8)
s8, c8 = erased("outline_keep", p8, [100, 100, 500, 300], [b8], 0)
if c8 is None:
    check(False, "a mask past the outline: nothing of it goes to the eraser model")
else:
    check(int((np.abs(c8 - s8)[r8 > 1.0] > 8).sum()) == 0, f"a mask past the outline: nothing outside the balloon is painted ({int((np.abs(c8 - s8)[r8 > 1.0] > 8).sum())} px)")
    line8 = (r8 <= 1.0) & (r8 > 0.955) & (s8 < 60)
    check(float((c8[line8] < 100).mean()) > 0.97, f"... the drawn outline stays whole ({float((c8[line8] < 100).mean()):.3f})")
    check(int((c8[r8 < 0.85] < 120).sum()) == 0, f"... and the letters go ({int((c8[r8 < 0.85] < 120).sum())} dark px left)")

# ... a box over the whole balloon with two letters in it: the outline is most of the ink under the mask, and stays; the erase
# report does not take it for letters left
p10, b10, r10 = balloon_page(198, [94, 94, 506, 306], 2, 264)
s10, c10 = erased("outline_report", p10, [100, 100, 500, 300], [b10], 0)
rep10 = report("outline_report") if c10 is not None else None
check(rep10 and "fault" not in rep10 and int((c10[r10 < 0.85] < 120).sum()) == 0,
      f"a box over the whole balloon: the letters go, and the kept outline is no fault ({rep10})")

# ... a map that stops short of the first letters, though the balloon goes on to its outline: these letters go too, one whose foot
# touches the outline and one that stands apart, and none of it needs the eraser model; the last step (letters still drawn at the
# edge) reads the balloon's paper round the whole mask: round the cut one it would find the outline
for name16, box16, foot16, stop16 in (("outline_short_map", [269, 233, 349, 255], [272, 253], 281),
                                      ("outline_short_map_whole", [262, 217, 364, 271], [275, 250], 291)):
    p16 = pagekit.Page(1000, 1400, "ko")
    p16.dr.ellipse([265, 220, 361, 268], fill="white", outline="black", width=4)
    yy, xx = np.ogrid[:1400, :1000]
    r16 = ((xx - 313) / 48.0) ** 2 + ((yy - 244) / 24.0) ** 2
    p16.blab[((xx - 313) / 44.0) ** 2 + ((yy - 244) / 20.0) ** 2 <= 1] = 1
    p16.bubbles.append({"bbox": [265, 220, 361, 268], "score": 0.9, "paper": True})
    for l16 in ([273, 238, 283, 238], [278, 238, 278, 246], [278, 246, *foot16], [278, 246, 283, 252], [288, 238, 288, 253], [296, 238, 306, 238],
                [301, 238, 301, 253], [312, 238, 312, 253], [312, 246, 322, 246], [330, 238, 330, 253]):
        p16.dr.line(l16, fill="black", width=2)
    p16.blab[236:255, :stop16] = 0   # (from the first letter, or the second, on to the outline)
    b16 = line_block(p16, box16, 0)
    seen16, edge16 = [], ip.edge_letters
    ip.edge_letters = lambda out_, tlab_, *a_: (seen16.append(int((tlab_ > 0).sum())), edge16(out_, tlab_, *a_))[1]
    s16, c16 = erased(name16, p16, [265, 220, 361, 268], [b16], 0)
    ip.edge_letters = edge16
    left16 = None if c16 is None else int((c16[(((xx - 313) / 42.0) ** 2 + ((yy - 244) / 18.0) ** 2) < 1] < 120).sum())
    line16 = (r16 <= 1.0) & (r16 > 0.90) & (s16 < 60) if c16 is not None else None
    check(left16 == 0 and float((c16[line16] < 100).mean()) > 0.95, f"letters past a map that stops short of the outline: they go, the outline stays ({left16} dark px left)")
    check(seen16 == [(box16[2] - box16[0]) * (box16[3] - box16[1])], f"... the last step is given the whole mask ({seen16})")

# ... a small caption with a big coloured initial that stands on the caption's line, so that no paper fill takes it: it is the eraser
# model's, and the line stays (the paper is read beside the mask: the line taken out of it is no paper, and no ink that is left)
p17 = pagekit.Page(1000, 1400, "ko")
p17.dr.rectangle([0, 0, 999, 700], fill=(252, 240, 215))
p17.dr.rectangle([415, 616, 515, 646], fill=(252, 244, 121), outline="black", width=3)
p17.blab[618:645, 417:514] = 1
p17.bubbles.append({"bbox": [415, 616, 515, 646], "score": 0.9, "paper": True})
p17.dr.polygon([(431, 618), (440, 618), (436, 632), (449, 631), (446, 640), (426, 640)], fill=(228, 62, 40), outline=(20, 10, 10), width=2)
for x in range(451, 490, 9):
    p17.dr.rectangle([x, 632, x + 4, 638], fill="black")
b17 = line_block(p17, [411, 610, 511, 650], 0)
job17, model17 = pagekit.new_job("initial", {"src": "ko", "dst": "en", "sfx": False}), []
p17.units.append({"id": 1, "blocks": [b17], "bubble": 0, "kind": "text", "bbox": [415, 616, 515, 646], "src": "가나다", "vertical": False, "low": False})
p17.write(job17, clean=False)
pagekit.write_trans(job17, {1: {"tr": "x"}})
lay17, im17 = json.load(open(os.path.join(job17, "layout", "001.json"), encoding="utf-8")), np.array(p17.im.convert("RGB"))
mask17, ids17 = ip.erase_mask(job17, "001", lay17, {"src": "ko", "dst": "en", "sfx": False})
out17, _ = ip.erase_picture(im17, lay17, p17.tlab.astype(np.int32), p17.blab.astype(np.int32), mask17, ids17,
                            lambda c, k: (model17.append(int(k.sum())), np.where(k[..., None], np.array([0, 200, 0], np.uint8), c))[1])   # (its part: green)
red17 = (np.abs(im17.astype(int) - (228, 62, 40)).sum(axis=2) < 60)
red17[:624] = red17[639:] = False   # (its ends on the line)
line17 = (im17.sum(axis=2) < 60) & ~np.pad(np.ones((25, 95), bool), ((619, 756), (418, 487)))
check(red17.sum() > 60 and (np.abs(out17.astype(int) - im17).sum(axis=2) > 60)[red17].all(), f"a big coloured initial in a small caption goes ({int((np.abs(out17.astype(int) - im17).sum(axis=2) <= 60)[red17].sum())} of {int(red17.sum())} px left)")
green17 = (out17 == (0, 200, 0)).all(axis=2)
check((out17[line17].sum(axis=1) < 200).all() and not green17[616:620].any() and sum(model17) < 470,
      f"... the caption's line stays, and the model gets the initial only ({(out17[line17].sum(axis=1) < 200).mean():.3f}, {model17} px)")

# ... a letter that touches the line above it goes, the line's piece under the mask stays (whether the eraser model is asked or not)
p18 = pagekit.Page(1000, 1400, "ko")
p18.dr.rectangle([300, 300, 700, 420], fill="white", outline="black", width=5)
p18.blab[309:416, 305:696] = 1
p18.bubbles.append({"bbox": [300, 300, 700, 420], "score": 0.9, "paper": True})
for x in (480, 492, 504):
    p18.dr.rectangle([x, 303, x + 2, 316], fill="black")
    p18.dr.rectangle([x, 303 + 6, x + 7, 303 + 8], fill="black")
b18 = line_block(p18, [477, 298, 514, 320], 0)
job18 = pagekit.new_job("line_again", {"src": "ko", "dst": "en", "sfx": False})
p18.units.append({"id": 1, "blocks": [b18], "bubble": 0, "kind": "text", "bbox": [300, 300, 700, 420], "src": "가나다", "vertical": False, "low": False})
p18.write(job18, clean=False)
pagekit.write_trans(job18, {1: {"tr": "x"}})
lay18, im18 = json.load(open(os.path.join(job18, "layout", "001.json"), encoding="utf-8")), np.array(p18.im.convert("RGB"))
mask18, ids18 = ip.erase_mask(job18, "001", lay18, {"src": "ko", "dst": "en", "sfx": False})


def line_again(c, k):
    """an eraser model that goes on with what stands left of the mask, row by row: the line, and the paper under it"""
    y = c.copy()
    for r in range(len(c)):
        for x in np.flatnonzero(k[r]):
            y[r, x] = y[r, x - 1] if x else c[r, x]
    return y


out18, _ = ip.erase_picture(im18, lay18, p18.tlab.astype(np.int32), p18.blab.astype(np.int32), mask18, ids18, line_again)
check((out18[300:305, 470:520] < 60).all(), f"a line that letters touch stays ({int((out18[300:305, 470:520, 0] >= 60).sum())} px of it painted)")
check((out18[306:330, 470:520] > 200).all(), f"... and the letters go ({int((out18[306:330, 470:520, 0] <= 200).sum())} px left)")

# ... an outline of uneven ink (an old scan): the part under the mask is as black as the letters, and is none of them
p15, b15, r15 = balloon_page(198, [150, 140, 540, 222], 8)
a = np.array(p15.im.convert("RGB"))
pale = (r15 <= 1.01) & (r15 > 0.94) & (a.max(axis=2) < 60)
pale[138:225, 330:545] = False
a[pale] = 90
p15.im.paste(Image.fromarray(a))
s15, c15 = erased("outline_uneven", p15, [100, 100, 500, 300], [b15], 0)
line15 = (r15 <= 1.0) & (r15 > 0.955) & (s15 < 60) if c15 is not None else None
check(c15 is not None and float((c15[line15] < 100).mean()) > 0.97 and int((c15[r15 < 0.85] < 120).sum()) == 0,
      f"an outline of uneven ink stays, the letters go ({None if c15 is None else round(float((c15[line15] < 100).mean()), 3)} of it left)")

# ... the same with screentone behind the balloon
p13, b13, r13 = balloon_page(198, [94, 94, 506, 306], 2, 264, tone=True)
s13, c13 = erased("outline_tone", p13, [100, 100, 500, 300], [b13], 0)
rep13 = report("outline_tone") if c13 is not None else None
line13 = (r13 <= 1.0) & (r13 > 0.955) & (s13 < 60) if c13 is not None else None
check(rep13 and "fault" not in rep13 and int((c13[r13 < 0.85] < 120).sum()) == 0 and float((c13[line13] < 100).mean()) > 0.97
      and int((np.abs(c13 - s13)[r13 > 1.02] > 8).sum()) == 0,
      f"screentone behind the balloon: the letters go, outline and tone stay ({rep13})")

# ... a letter that touches the outline, where the balloon's map has a gap: it goes, the outline stays
p11, b11, r11 = balloon_page(198, [94, 94, 506, 306], 2, 264)
p11.dr.line([200, 113, 200, 150], fill="black", width=5)
p11.dr.line([200, 130, 226, 130], fill="black", width=5)
p11.blab[96:153, 196:205] = 0
p11.blab[126:135, 196:230] = 0
s11, c11 = erased("outline_touched", p11, [100, 100, 500, 300], [b11], 0)
left11 = None if c11 is None else int((c11[r11 < 0.90] < 120).sum())
line11 = (r11 <= 1.0) & (r11 > 0.955) & (s11 < 60) if c11 is not None else None
check(left11 == 0 and float((c11[line11] < 100).mean()) > 0.97,
      f"a letter that touches the outline: the letter goes, the outline stays ({left11} dark px left)")

# ... a letter that crosses the outline: the mask is not cut, so that no part of
# the letter stays, and the piece is erased as if nothing were known of the outline
def by_model(pg, bids):
    """The page's piece erased with a stand-in model (its part: green). -> (the page, the erased page, pixels cut from the masks)"""
    pg.units.append({"id": 1, "blocks": bids, "bubble": 0, "kind": "text", "bbox": list(pg.bubbles[0]["bbox"]), "src": "가나다", "vertical": False, "low": False})
    im_, lay_ = np.array(pg.im.convert("RGB")), {"w": pg.im.width, "h": pg.im.height, "blocks": pg.blocks, "units": pg.units, "bubbles": pg.bubbles}
    tl_, bl_ = pg.tlab.astype(np.int32), pg.blab.astype(np.int32)
    off_ = ip.outline_cuts(im_, lay_, tl_, bl_, bids, np.zeros(tl_.shape, bool))[1]
    out_, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(np.isin(tl_, bids), 5), bids,
                               lambda c, k: np.where(k[..., None], np.array([0, 200, 0], np.uint8), c))
    return im_, out_, int(off_.sum())


def stays(im_, out_, x0, y0, x1, y1):
    """Dark pixels of the box that are still there as they were."""
    return int(((im_.max(axis=2) < 100) & (np.abs(out_.astype(int) - im_).sum(axis=2) <= 40))[y0:y1, x0:x1].sum())


p18, b18, r18 = balloon_page(198, [150, 176, 540, 222], 8)
p18.dr.rectangle([486, 190, 522, 195], fill="black")   # (a stroke from inside the balloon to 22 px past its outline)
s18, c18, n18 = by_model(p18, [b18])
check(n18 == 0 and stays(s18, c18, 504, 188, 524, 198) == 0,
      f"a letter that crosses the outline: nothing is cut and the letter goes ({n18} px cut, {stays(s18, c18, 504, 188, 524, 198)} dark px left)")

# ... the same where the balloon's map holds its whole outline, and a coloured ground stands right at the map's edge
p23 = pagekit.Page(1000, 1400, "ko")
p23.dr.rectangle([0, 0, 999, 700], fill=(232, 208, 130))
p23.dr.rectangle([150, 100, 450, 300], fill="white", outline="black", width=2)
p23.blab[100:301, 150:451] = 1
p23.bubbles.append({"bbox": [150, 100, 451, 301], "score": 0.9})
letters(p23, 142, 180, 9)
b23 = line_block(p23, [130, 176, 474, 218], 0)
s23, c23, n23 = by_model(p23, [b23])
left23 = stays(s23, c23, 132, 178, 149, 216) + stays(s23, c23, 452, 178, 472, 216)
check(n23 == 0 and left23 == 0, f"letters that cross an outline the map holds whole, on a coloured ground: nothing is cut and they go ({n23} px cut, {left23} dark px left)")

# ... and a letter that stands on a caption's frame from the inside: no stub of it stays at the frame
p21 = pagekit.Page(1000, 1400, "ko")
p21.dr.rectangle([0, 0, 999, 700], fill=(232, 208, 130))
p21.dr.rectangle([60, 60, 460, 160], fill="white", outline="black", width=4)
p21.blab[64:157, 64:457] = 1
p21.bubbles.append({"bbox": [60, 60, 460, 160], "score": 0.9})
letters(p21, 90, 92, 9)
p21.dr.rectangle([63, 92, 69, 126], fill="black")   # (its upright stroke lies along the frame's left side)
p21.dr.rectangle([63, 107, 86, 111], fill="black")
b21 = line_block(p21, [48, 86, 474, 132], 0)
s21, c21, n21 = by_model(p21, [b21])
check(n21 == 0 and stays(s21, c21, 66, 90, 450, 130) == 0, f"a letter that stands on the frame: nothing is cut and the letter goes ({n21} px cut, {stays(s21, c21, 66, 90, 450, 130)} dark px left)")

# ... one answer for the whole balloon: its second line, whose box leaves the balloon with no letter on the outline, is not cut either
p19, b19, r19 = balloon_page(198, [150, 176, 540, 212], 8)
p19.dr.rectangle([486, 190, 522, 195], fill="black")
letters(p19, 200, 226, 6)
b19b = line_block(p19, [190, 220, 530, 264], 0)
alone19 = ip.past_outline(np.array(p19.im.convert("RGB")), p19.tlab == b19b, p19.blab == 1, 5)
s19, c19, n19 = by_model(p19, [b19, b19b])
check(alone19 is not None and alone19 is not False and n19 == 0, f"a balloon with one such letter: none of its lines is cut ({n19} px cut)")

# ... dark art behind the balloon that begins at its line, with no ink on the line's inner side, is no letter that crosses it: the
# mask is cut as ever, and the outline stays
p20, b20, r20 = balloon_page(198, [150, 176, 540, 222], 8)
a = np.array(p20.im.convert("RGB"))
a[188:206, 470:530][r20[188:206, 470:530] > 1.0] = 0
p20.im.paste(Image.fromarray(a))
s20, c20, n20 = by_model(p20, [b20])
line20 = (r20 <= 1.0) & (r20 > 0.955) & (s20.max(axis=2) < 60)
check(n20 > 0 and float((c20[line20].max(axis=1) < 100).mean()) > 0.97, f"dark art behind the balloon, up to its line: the outline stays ({n20} px cut, {float((c20[line20].max(axis=1) < 100).mean()):.3f} of it left)")

# ... nor is the tip of the outline itself where it turns into the balloon (a cloud's corner)
p22 = pagekit.Page(1000, 1400, "ko")
p22.dr.rectangle([0, 0, 999, 700], fill=(232, 208, 130))
for x in (60, 280):
    p22.dr.ellipse([x, 100, x + 260, 300], fill="black")
for x in (60, 280):
    p22.dr.ellipse([x + 4, 104, x + 256, 296], fill="white")
p22.blab[np.array(p22.im.convert("L")) == 255] = 1
p22.dr.polygon([(290, 146), (309, 146), (302, 168), (297, 168)], fill="black")
p22.bubbles.append({"bbox": [60, 100, 540, 300], "score": 0.9})
letters(p22, 200, 186, 6)
b22 = line_block(p22, [190, 128, 410, 222], 0)
s22, c22, n22 = by_model(p22, [b22])
top22 = (s22.max(axis=2) < 60) & (p22.blab == 0) & (np.mgrid[:1400, :1000][0] < 150)
check(n22 > 0 and float((c22[top22].max(axis=1) < 100).mean()) > 0.97 and stays(s22, c22, 190, 180, 410, 222) == 0,
      f"a cloud's corner, its tip inside the balloon: the outline stays, the letters go ({n22} px cut, {float((c22[top22].max(axis=1) < 100).mean()):.3f} of it left)")

# ... nor is a panel's frame beside the balloon's tail: its soft upper edge, in the letters' grey between two of the tail's lines, is
# parted from its black middle there, but the frame goes on to the mask's edge. A letter across the balloon's edge counts as ever
def tail_page(letter):
    """A balloon whose tail stands on a panel's frame, one box over it and what is round it. `letter`: a stroke across its right edge."""
    pg = pagekit.Page(760, 1700, "ko")
    a = np.full((1700, 760, 3), 255, np.uint8)
    a[856:861] = np.array((224, 29, 0, 0, 66), np.uint8)[:, None, None]
    body = np.zeros((1700, 760), np.uint8)
    cv2.ellipse(body, (420, 640), (250, 150), 0, 0, 360, 1, -1)
    cv2.fillPoly(body, [np.array([(300, 700), (372, 700), (358, 790), (354, 857), (352, 854), (346, 852), (338, 852), (328, 853), (318, 857), (262, 884)], np.int32)], 1)
    a[body > 0] = 255
    cv2.polylines(a, cv2.findContours(body, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], True, (0, 0, 0), 3, cv2.LINE_AA)
    bare = a.copy()
    for x, y, words in ((270, 600, "A KETTLE SINGS"), (196, 646, "TWICE A DAY AND ONCE"), (330, 692, "AT NIGHT")):
        cv2.putText(a, words, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (46, 46, 46), 2, cv2.LINE_AA)
    if letter:
        cv2.line(a, (640, 620), (696, 620), (46, 46, 46), 6, cv2.LINE_AA)
    pg.im.paste(Image.fromarray(a))
    pg.blab[ip.dilate(body == 0, 2) == 0] = 1
    pg.bubbles.append({"bbox": [165, 485, 675, 890], "score": 0.9})
    return pg, line_block(pg, [150, 500, 720, 905], 0), bare


p24, b24, bare24 = tail_page(False)
s24, c24, n24 = by_model(p24, [b24])
hurt24 = int((np.abs(c24.astype(int) - bare24).sum(axis=2) > 90).sum())
check(n24 > 0 and hurt24 == 0, f"a panel's frame beside the balloon's tail is no letter: the mask is cut at the outline, the frame, the tail and the drawing stay, the letters go ({n24} px cut, {hurt24} px not as drawn)")
p25, b25, bare25 = tail_page(True)
s25, c25, n25 = by_model(p25, [b25])
check(n25 == 0 and stays(s25, c25, 676, 612, 706, 628) == 0, f"... with a letter across the balloon's edge as well: nothing is cut and the letter goes ({n25} px cut, {stays(s25, c25, 676, 612, 706, 628)} dark px left)")

# ... at every slant: the soft edge of a line that goes on to the mask's edge is a line's. Not one whose ink ends under the mask, and no
# letter's stroke with the balloon's own outline beside it, with a line ahead of it only, with one that turns off beside it, or with
# the outline that turns off only behind the rows below (there the way ends outside the balloon, too)
zone = np.zeros((240, 240), bool)
zone[20:220, 20:220] = True
odd = []
for deg in range(0, 180, 9):
    c, s = np.cos(np.deg2rad(deg)), np.sin(np.deg2rad(deg))
    y, x = np.mgrid[:240, :240] - 120
    along, aside = x * c + y * s, y * c - x * s
    strip, line = (np.abs(aside - 1.5) <= 0.71) & (np.abs(along) <= 10), (np.abs(aside) <= 2) & zone
    turned = np.where(along > 10, np.abs(aside - along + 10) <= 2.8, line & (along > -12)) & zone
    for name, ink, away, want in (("goes on", line & (along > -12), True, True), ("ends", line & (np.abs(along) <= 22), True, False),
                                  ("ends with it", line & (np.abs(along) <= 11), True, False), ("the outline", line, False, False),
                                  ("ahead only", line & (along > 13), True, False), ("turns off", turned, True, False),
                                  ("goes on, from 20 px on away", line & (along > -12), along > 30, True),
                                  ("the outline, its end away", line & (along > -12), along > 90, False)):
        if ip.straight_on(strip, ink, zone, zone & away) is not want:
            odd.append((deg, name))
check(not odd, f"the soft edge of a line that goes on to the mask's edge, and six that are no line's, at 20 slants (told wrong: {odd[:5]})")

# ... but a balloon's map that stops short of the letters is no outline: the letters past it still go
p9, b9, r9 = balloon_page(150, [130, 176, 470, 222], 9)
s9, c9 = erased("outline_keep_short", p9, [100, 100, 500, 300], [b9], 0)
left9 = None if c9 is None else int((c9[r9 < 0.85] < 120).sum())
check(left9 == 0, f"a map that stops short of the letters: they are erased past it too ({left9} dark px left)")

check(not lama_loaded, f"LaMa was never needed ({len(lama_loaded)} loads)")
check.done()
