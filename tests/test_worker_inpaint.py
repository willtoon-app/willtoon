# SPDX-License-Identifier: AGPL-3.0-only
"""inpaint on a made-up page whose lettering sits in plain balloons and on plain paper: the paper-fill path only (LaMa is
replaced by a stub that fails the test if it is ever loaded, and TRANSAPP_MODELS points at an empty folder). Checks: the
letters are gone, the balloon outlines stay, a kept line and a sound effect (sfx option off) stay. Run:
python tests/test_worker_inpaint.py (from the repo, with the worker's Python)"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import inpaint as ip  # noqa: E402
from transapp.worker.common import dilate  # noqa: E402

check = Checker()
lama_loaded = []


class NoLama:
    def __init__(self, *a, **kw):
        lama_loaded.append(1)
        raise RuntimeError("LaMa must not be loaded in this test")


ip.Lama = NoLama

for src in ("ja", "ko"):
    job = pagekit.new_job("inpaint_" + src, {"src": src, "dst": "en" if src == "ja" else "ja", "sfx": False})
    p = pagekit.Page(1000, 1400, src)
    vert = src == "ja"
    t_ja, t_ko = "あいうえお", "안녕하세요"
    txt = t_ja if vert else t_ko
    u1 = p.balloon(250, 300, 180, 220, src=txt, vertical=vert, glyphs=True)
    u2 = p.balloon(750, 300, 180, 220, src=txt, vertical=vert, glyphs=True)
    u3 = p.balloon(250, 900, 180, 220, src=txt, vertical=vert, glyphs=True)        # kept by the page
    u4 = p.caption([600, 800, 900, 860], src=txt, vertical=False, glyphs=True)       # caption on plain paper
    u5 = p.caption([600, 1100, 900, 1160], src="ドン", vertical=False, kind="sfx", glyphs=True)   # sound effect, sfx off
    p.write(job, clean=False)
    pagekit.write_trans(job, {u1: {"tr": "x"}, u2: {"tr": "x"}, u3: {"tr": "x", "keep": True}, u4: {"tr": "x"}, u5: {"tr": "x"}})
    ip.inpaint(job, [])
    srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))
    box = {b["id"]: [int(v) for v in b["bbox"]] for b in p.blocks}

    def dark(im, b, m=3):
        x0, y0, x1, y1 = b
        return int((im[max(0, y0 - m):y1 + m, max(0, x0 - m):x1 + m] < 128).sum())

    erased = [1, 2, 4]
    check(all(dark(srcim, box[i]) > 100 for i in box), f"{src}: the made-up page has lettering in every box "
          f"({[dark(srcim, box[i]) for i in sorted(box)]} dark px)")
    check(all(dark(clean, box[i]) == 0 for i in erased), f"{src}: letters gone in the two balloons and the caption "
          f"({[dark(clean, box[i]) for i in erased]} dark px left)")
    check(dark(clean, box[3]) == dark(srcim, box[3]) and dark(clean, box[5]) == dark(srcim, box[5]),
          f"{src}: the kept line and the sound effect stay")
    near = np.zeros(srcim.shape, bool)
    for b in box.values():
        near[max(0, b[1] - 15):b[3] + 15, max(0, b[0] - 15):b[2] + 15] = True
    outline = (srcim < 128) & ~near
    check(outline.sum() > 3000 and (clean[outline] < 128).all(), f"{src}: balloon outlines stay ({int(outline.sum())} px, "
          f"{int((clean[outline] >= 128).sum())} lost)")
    check(int(np.abs(clean.astype(int) - srcim.astype(int))[~near].max()) == 0, f"{src}: nothing changed away from the text")
# ---- a paper box (found by detect.paper_bubbles) whose text is erased: lettering outside the model's text box goes too; in an
# ordinary balloon ink away from the text box stays (it may be a drawing)
job = pagekit.new_job("inpaint_paper", {"src": "en", "dst": "ja", "sfx": False})
p = pagekit.Page(1000, 700, "en")
u1 = p.balloon(250, 350, 200, 220, text_box=[130, 330, 370, 400], src="HELLO THERE", vertical=False, glyphs=True)
u2 = p.balloon(750, 350, 200, 220, text_box=[630, 330, 870, 400], src="HELLO THERE", vertical=False, glyphs=True)
missed = {u1: [200, 210, 300, 240], u2: [700, 210, 800, 240]}   # a first line the text boxes do not cover
for b in missed.values():
    p._glyphs(b, "AB CD", False)
p.bubbles[0]["paper"] = True
p.write(job, clean=False)
pagekit.write_trans(job, {u1: {"tr": "x"}, u2: {"tr": "x"}})
ip.inpaint(job, [])
srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))


def dark2(im, b):
    return int((im[b[1]:b[3], b[0]:b[2]] < 128).sum())


check(dark2(srcim, missed[u1]) > 100 and dark2(clean, missed[u1]) == 0,
      f"paper box: the line outside the text box is erased too ({dark2(srcim, missed[u1])} -> {dark2(clean, missed[u1])} dark px)")
check(dark2(clean, missed[u2]) == dark2(srcim, missed[u2]), "ordinary balloon: ink away from the text box stays")
ring = (srcim < 128) & ~p.balloon_masks[u1] | ((srcim < 128) & (np.abs(np.hypot((np.mgrid[:700, :1000][1] - 250) / 200.0, (np.mgrid[:700, :1000][0] - 350) / 220.0) - 1) < 0.02))
check((clean[ring & (np.mgrid[:700, :1000][1] < 500)] < 128).mean() > 0.99, "paper box: its outline stays")
check(not lama_loaded, "LaMa never loaded (plain paper only)")
check(ip.lama_file().startswith(os.environ["TRANSAPP_MODELS"]), "LaMa file under TRANSAPP_MODELS: " + ip.lama_file())


# ---- small balloons with thick lettering whose layout masks are too small (the model's balloon mask stops short of the
# drawn outline and misses the first letter, the text box is tighter than the letters): the letters must go whole, the
# outline stay, a kept sound effect in a balloon stay; a caption whose box cuts its last line loses that line too, the
# drawing below it stays
def draw_text(p, xy, text, size=30, anchor="lm"):
    """Thick made-up lettering; -> bool mask of its ink."""
    from transapp.worker import fonts
    before = np.array(p.im.convert("L")).astype(int)
    p.dr.text(xy, text, font=fonts.font("ja_gothic", size, "ko"), fill="black", anchor=anchor, stroke_width=1,
              stroke_fill="black")
    return np.abs(np.array(p.im.convert("L")).astype(int) - before) > 0


def bbox_of(m):
    ys, xs = np.nonzero(m)
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def ellipse(W, H, cx, cy, rx, ry):
    yy, xx = np.ogrid[:H, :W]
    return ((xx - cx) / float(rx)) ** 2 + ((yy - cy) / float(ry)) ** 2 <= 1


def small_balloon(p, cx, cy, rx, ry, x_text, text, cut=(8, 6, 0, 5), size=30):
    """A balloon (outline 6 px) with lettering from x_text; the layout masks are made too small (the text box: the
    letters' box less `cut` px on each side). -> (unit id, ink, ring)."""
    u = p.balloon(cx, cy, rx, ry, src=text, vertical=False, outline=6)
    bid, bi = p.blocks[-1]["id"], len(p.bubbles) - 1
    ring_im = Image.new("L", (p.W, p.H), 0)
    from PIL import ImageDraw
    ImageDraw.Draw(ring_im).ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=255, width=6)
    ink = draw_text(p, (x_text, cy), text, size)
    x0, y0, x1, y1 = bbox_of(ink)
    box = [x0 + cut[0], y0 + cut[1], x1 - cut[2], y1 - cut[3]]
    p.tlab[p.tlab == bid] = 0
    p.tlab[box[1]:box[3], box[0]:box[2]] = bid
    p.blocks[-1]["bbox"] = box
    p.blab[p.blab == bi + 1] = 0
    p.blab[ellipse(p.W, p.H, cx + 12, cy + 3, rx - 20, ry - 12)] = bi + 1   # starts ~14 px right of the inside edge
    return u, ink, np.array(ring_im) > 0


job = pagekit.new_job("inpaint_small", {"src": "ko", "dst": "en", "sfx": False})
p = pagekit.Page(720, 540, "ko")
uA, inkA, ringA = small_balloon(p, 170, 100, 100, 46, 82, "저는 토리")       # first letter outside the balloon mask
uB, inkB, ringB = small_balloon(p, 520, 100, 100, 46, 424, "꼬마예요!")     # first letter drawn into the outline
uC, inkC, ringC = small_balloon(p, 170, 300, 120, 56, 62, "안녕하")         # plus a kept sound effect inside
uE, inkE, ringE = small_balloon(p, 180, 470, 84, 34, 112, "가나다", cut=(8, 12, 0, 12), size=40)  # no plain ring left
inkS = draw_text(p, (200, 300), "ドン")
bidS, biC = len(p.blocks) + 1, p.units[uC - 1]["bubble"]
boxS = bbox_of(inkS)
p.tlab[boxS[1]:boxS[3], boxS[0]:boxS[2]] = bidS
p.blocks.append({"id": bidS, "kind": "sfx", "bbox": boxS, "score": 0.9, "bubble": biC, "vertical": False, "src": "ドン"})
p.units.append({"id": len(p.units) + 1, "blocks": [bidS], "bubble": biC, "kind": "sfx", "bbox": boxS, "src": "ドン",
                "vertical": False, "low": False})
uS = p.units[-1]["id"]
# a caption on plain paper whose box holds only its first line; a drawing (a frame) under it
ink1 = draw_text(p, (430, 255), "가나다라")
ink2 = draw_text(p, (430, 289), "마바사")
uD = p.caption([0, 0, 1, 1], src="가나다라 마바사", vertical=False)
lineD = bbox_of(ink1)                                                 # the text mask: the first line only
boxD = [lineD[0] - 20, lineD[1] - 20, lineD[2] + 20, lineD[3] + 4]    # the block's box ends above the second line
p.tlab[p.tlab == p.blocks[-1]["id"]] = 0
p.tlab[lineD[1]:lineD[3], lineD[0]:lineD[2]] = p.blocks[-1]["id"]
p.blocks[-1]["bbox"] = boxD
p.dr.rectangle([425, 345, 650, 420], outline="black", width=3)
frame = np.zeros((p.H, p.W), bool)
frame[345:421, 425:651] = True
frame &= np.array(p.im.convert("L")) < 128
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"} for u in (uA, uB, uC, uD, uE, uS)})
ip.inpaint(job, [])
srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))
for name, ink, ring in (("mask misses the first letter", inkA, ringA), ("letter drawn into the outline", inkB, ringB),
                        ("balloon with a kept sound effect", inkC, ringC), ("letters filling it", inkE, ringE)):
    letters = ink & ~dilate(ring, 5)   # a letter drawn into the outline may leave a stub of a few px on it
    check(letters.sum() > 400 and (clean[letters] < 128).sum() <= 3, f"small balloon, {name}: letters gone "
          f"({int(letters.sum())} px, {int((clean[letters] < 128).sum())} left)")
    check((clean[ring & (srcim < 128)] < 128).mean() > 0.995, f"small balloon, {name}: outline whole "
          f"({int((clean[ring & (srcim < 128)] >= 128).sum())} of {int((ring & (srcim < 128)).sum())} px lost)")
check(inkS.sum() > 200 and (clean[inkS & (srcim < 128)] < 128).all(), "small balloon: the kept sound effect stays")
check(ink2.sum() > 300 and (clean[ink2] >= 128).all(), f"caption: the line below its box is erased too "
      f"({int((clean[ink2] < 128).sum())} of {int(ink2.sum())} px left)")
check((ink1.sum() > 300 and (clean[ink1] >= 128).all()), "caption: its first line is erased")
check(frame.sum() > 500 and (clean[frame] < 128).all(), "caption: the drawing under it stays")
check(not lama_loaded, "small balloons and caption: LaMa never loaded (plain paper only)")

# ---- a screentone balloon with the same too-small masks still goes to LaMa (a stub that greys its mask)
lama_masks = []


class GreyLama:
    def __init__(self, *a, **kw):
        pass

    def __call__(self, img, mask):
        lama_masks.append(int(mask.sum()))
        y = img.copy()
        y[mask] = 128
        return y


ip.Lama = GreyLama
job = pagekit.new_job("inpaint_tone", {"src": "ko", "dst": "en", "sfx": False})
p = pagekit.Page(420, 260, "ko")
cx, cy, rx, ry = 210, 130, 160, 80
inside = ellipse(p.W, p.H, cx, cy, rx - 8, ry - 8)
arr = np.array(p.im)
dots = np.zeros(inside.shape, bool)
for dy in (0, 1):
    for dx in (0, 1):
        dots[dy::5, dx::5] = True   # 2 x 2 px dots every 5 px
arr[dots & inside] = 0
p.im.paste(Image.fromarray(arr))
uT, inkT, ringT = small_balloon(p, cx, cy, rx, ry, 110, "안녕하세요")
p.write(job, clean=False)
pagekit.write_trans(job, {uT: {"tr": "x"}})
ip.inpaint(job, [])
clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))
srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
bT = bbox_of(inkT)
far = inside & ~dilate(inkT, 12)
far[bT[1] - 12:bT[3] + 12, :] = False
check(bool(lama_masks) and (clean == 128).sum() > 200, f"screentone balloon: erased by LaMa ({lama_masks} px)")
check(far.sum() > 1000 and (clean[far] == srcim[far]).all(), "screentone balloon: its tone away from the text untouched")

# ------------------------------------------------------------ a mask grown in its own window (common.dilate): the same pixels as over the whole picture,
# and one text on a long strip costs its own window, not the strip
import cv2  # noqa: E402

whole, asked = cv2.dilate, []
rng, wrong = np.random.default_rng(265), 0
for n in range(600):
    m = np.zeros(rng.integers(1, 70, 2), bool)
    if n % 4 == 1:
        m[:] = True
    elif n % 4 > 1:   # (n % 4 == 0: nothing set)
        part = m[rng.integers(0, m.shape[0]):, rng.integers(0, m.shape[1]):][:rng.integers(1, 30), :rng.integers(1, 30)]
        part[:] = rng.random(part.shape) > rng.random()
    if n % 8 > 5:
        m = m.astype(np.int32) * 300   # (labels, not true and false: 300 counts as 44, 256 would be nothing)
    r, was = int(rng.integers(1, 40)), m.copy()
    want = whole(m.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
    got = dilate(m, r)
    wrong += got.dtype != bool or got.shape != m.shape or not np.array_equal(got, want) or not np.array_equal(m, was)
check(wrong == 0, f"a mask grown in its own window: the same pixels as over the whole picture, 600 masks ({wrong} other)")
long = np.zeros((15000, 800), bool)
long[7000:7120, 200:560] = True
cv2.dilate = lambda p, k: asked.append(p.shape) or whole(p, k)
try:
    got = dilate(long, 52)
finally:
    cv2.dilate = whole
check(asked == [(120 + 104, 360 + 104)] and got.sum() > long.sum(), f"... one text on a strip of 800 x 15000 costs its own window ({asked})")
check(dilate(long, 0) is long, "... grown by nothing: the mask itself, as before")

check.done()
