# SPDX-License-Identifier: AGPL-3.0-only
"""Lettering outside balloons in the source's style (typeset, CPU only) on made-up pages: outlined lettering keeps its fill
and outline colours (outline_style), plain one-colour lettering its colour (ink_tint), plain dark captions stay as before;
panels found by their drawn border (frames) hold text the layout model's panels miss; nothing is lettered over letters
already lettered. No model, no real page. Run:
python tests/test_worker_style.py"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

from transapp.worker import fonts, typeset as ts  # noqa: E402

check = Checker()
F = fonts.font("en_comic", 40, "en")


def sample(ground, fill, stroke=0, stroke_fill=None, text="HELLO THERE", size=(420, 90)):
    """A made-up piece of lettering on plain ground -> (RGB array, the text's box)."""
    im = Image.new("RGB", size, ground)
    d = ImageDraw.Draw(im)
    d.text((size[0] // 2, size[1] // 2), text, font=F, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=stroke_fill)
    a = np.array(im)
    ys, xs = np.nonzero(np.abs(a.astype(int) - np.array(ground)).sum(axis=2) > 30)
    return a, [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


# ---- outline_style: the colours of outlined lettering, None for plain lettering
a, box = sample((255, 255, 255), (255, 255, 255), 6, (0, 0, 0))
st = ts.outline_style(a, box)
check(st is not None and min(st[0]) > 200 and max(st[1]) < 60, f"white letters with a thick black outline on white: outlined, white / black ({st})")
a, box = sample((150, 100, 60), (10, 10, 10), 6, (250, 250, 250))
st = ts.outline_style(a, box)
check(st is not None and max(st[0]) < 60 and min(st[1]) > 200, f"black letters with a thick white outline on brown art: outlined, black / white ({st})")
a, box = sample((255, 255, 255), (0, 0, 0))
check(ts.outline_style(a, box) is None, "plain black letters on white paper (a caption): not outlined")
a, box = sample((245, 240, 200), (20, 20, 20))
check(ts.outline_style(a, box) is None, "plain dark letters on a light caption box: not outlined")
a, box = sample((10, 10, 10), (255, 255, 255))
check(ts.outline_style(a, box) is None, "plain white letters on a black band (dark counters, dark ground): not outlined")

# ---- ink_tint: one clear colour on plain ground
src, box = sample((255, 255, 255), (60, 200, 140))
clean = np.full_like(src, 255)
tint = ts.ink_tint(src, clean, box)
check(tint is not None and tint[1] > 150 and tint[0] < 120, f"green lettering on white: its green ({tint})")
src, box = sample((255, 255, 255), (0, 0, 0))
check(ts.ink_tint(src, np.full_like(src, 255), box) is None, "black lettering: no tint")
src, box = sample((255, 255, 255), (60, 200, 140))
rng = np.random.default_rng(1)
busy = rng.integers(0, 256, src.shape, dtype=np.uint8)
check(ts.ink_tint(src, busy, box) is None, "busy ground: no tint")

# ---- ink_grey: grey lettering keeps its grey; black and white lettering are not grey
src, box = sample((255, 255, 255), (150, 150, 150))
g = ts.ink_grey(src, np.full_like(src, 255), box)
check(g is not None and 120 <= g[0] <= 175 and max(g) - min(g) <= 10, f"grey lettering on white: its grey ({g})")
src, box = sample((255, 255, 255), (0, 0, 0))
check(ts.ink_grey(src, np.full_like(src, 255), box) is None, "black lettering on white: not grey")
src, box = sample((20, 20, 20), (255, 255, 255))
check(ts.ink_grey(src, np.full_like(src, 20), box) is None, "white lettering on black: not grey")
src, box = sample((20, 20, 20), (130, 130, 130))
g = ts.ink_grey(src, np.full_like(src, 20), box)
check(g is not None and 100 <= g[0] <= 150, f"grey lettering on black: its grey ({g})")
for ground, ink in (((1, 1, 1), (155, 155, 155)), ((11, 11, 19), (155, 155, 156)), ((0, 0, 0), (160, 160, 160)), ((255, 255, 255), (102, 102, 102)), ((255, 255, 255), (94, 94, 94))):
    src, box = sample(ground, ink)
    g = ts.ink_grey(src, np.full_like(src, ground), box)
    check(g is not None and max(abs(a - b) for a, b in zip(g, ink)) <= 6, f"the greys of a drawn menu or screen stay grey, whatever the ground's last shade: {ink} on {ground} ({g})")
for ground, ink in (((251, 249, 249), (85, 83, 84)), ((255, 255, 255), (80, 80, 80)), ((0, 0, 0), (172, 172, 172))):
    src, box = sample(ground, ink)
    check(ts.ink_grey(src, np.full_like(src, ground), box) is None, f"the thin strokes of small black or white letters are no grey: {ink} on {ground}")
white_ground = np.full((500, 3), 255, np.uint8)
f1, _o1, _b1 = ts.readable((200, 200, 200), (255, 255, 255), white_ground, None, True)
f2, _o2, _b2 = ts.readable((200, 200, 200), (255, 255, 255), white_ground, None)
check(f1[0] == f1[1] == f1[2] and 140 <= f1[0] <= 165 and f2 == (0, 0, 0),
      f"readable: the source's faint grey is lettered as grey as reads well ({f1}), any other faint colour black ({f2})")
f3, _o3, _b3 = ts.readable((120, 120, 120), (255, 255, 255), white_ground, None, True)
check(f3 == (120, 120, 120), "readable: a grey that reads well stays as it is")

# ---- frames: a panel by its drawn border
pg = Image.new("RGB", (800, 1000), "white")
d = ImageDraw.Draw(pg)
d.rectangle((100, 80, 700, 480), outline="black", width=8)
d.ellipse((300, 200, 400, 300), outline="black", width=4)   # art inside: not a panel of its own
fr = ts.frames(np.array(pg))
check(len(fr) == 1 and abs(fr[0][0] - 108) <= 2 and abs(fr[0][1] - 88) <= 2 and abs(fr[0][2] - 693) <= 2 and abs(fr[0][3] - 473) <= 2,
      f"frames: one drawn panel, its border's inner edge ({fr})")
d.line((100, 600, 700, 600), fill="black", width=8)
check(len(ts.frames(np.array(pg))) == 1, "frames: a lone line is no panel")


def new_ink(job):
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    return np.abs(out - clean).sum(axis=2) > 60


# ---- typeset: a panel the layout model missed holds the text (by its drawn border); a long word gets smaller letters
long_word = "SUPERCALIFRAGILISTICEXPIALIDOCIOUS"
for nb in (2, 6):   # 2 balloons: no project size (sized on its own); 6: the project-wide size
    job = pagekit.new_job("style_frame", {"src": "ko", "dst": "en", "font": "en_comic"})
    page = pagekit.Page(800, 1400, "ko")
    page.dr.rectangle((100, 80, 700, 480), outline="black", width=8)
    for i in range(nb):
        page.balloon(200 + 400 * (i % 2), 640 + 260 * (i // 2), 150, 100, src="안녕하세요 반가워요", vertical=False)
    cap = page.caption([560, 120, 680, 170], src="시장에 다녀왔어요", vertical=False)
    page.write(job)
    pagekit.write_trans(job, {**{i: {"tr": "Hello there"} for i in range(1, nb + 1)},
                              cap: {"tr": "WE WALKED ALL THE WAY TO " + long_word}})
    ts.typeset(job, [])
    ink = new_ink(job)
    ys, xs = np.nonzero(ink[:520])
    fit = pagekit.read_fit(job)
    check(len(xs) > 100 and xs.max() < 700 and xs.min() > 100 and ys.min() > 80 and ys.max() < 480,
          f"{nb} balloons, no model panel: the text stays inside the drawn panel (x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()}; "
          f"border 100-700, 80-480; {fit[cap]['size']} px, {fit[cap]['mode']})")

# ---- typeset: outlined source lettering is lettered outlined in its colours; a plain caption stays black
job = pagekit.new_job("style_outline", {"src": "ko", "dst": "en", "font": "en_comic"})
page = pagekit.Page(900, 900, "ko")
page.dr.rectangle((0, 0, 900, 900), fill=(200, 170, 120))          # coloured art
page.dr.rectangle((40, 600, 420, 700), fill=(255, 255, 255))       # a white caption box
page.balloon(250, 400, 150, 100, src="안녕하세요", vertical=False)
page.balloon(650, 400, 150, 100, src="반가워요", vertical=False)
F2 = fonts.font("round", 36, "ko")
page.dr.text((260, 120), "정말 대단해", font=F2, fill="white", anchor="mm", stroke_width=5, stroke_fill="black")
out_u = page.caption([140, 90, 380, 150], src="정말 대단해", vertical=False)
page.dr.text((230, 650), "다음 날 아침", font=F2, fill="black", anchor="mm")
plain_u = page.caption([120, 625, 340, 675], src="다음 날 아침", vertical=False)
page.write(job, clean=False)
cl = page.im.copy()
ImageDraw.Draw(cl).rectangle((140, 90, 380, 150), fill=(200, 170, 120))
ImageDraw.Draw(cl).rectangle((120, 625, 340, 675), fill=(255, 255, 255))
cl.save(os.path.join(job, "clean", "001.png"))
pagekit.write_trans(job, {1: {"tr": "Hello"}, 2: {"tr": "Nice"}, out_u: {"tr": "AMAZING"}, plain_u: {"tr": "NEXT MORNING"}})
ts.typeset(job, [])
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
reg = out[80:160, 100:420]
white = ((reg > 230).all(axis=2)).sum()
black = ((reg < 40).all(axis=2)).sum()
check(white > 150 and black > 150, f"outlined source: white letters with a black outline ({white} white, {black} black px)")
fit = pagekit.read_fit(job)
reg = out[600:700, 40:420]
check(((reg < 40).all(axis=2)).sum() > 150 and ((reg > 230).all(axis=2)).mean() > 0.6, "plain caption on white: black letters as before")

# ---- typeset: nothing is lettered over letters already lettered (two pieces growing into the same gap)
job = pagekit.new_job("style_collide", {"src": "ko", "dst": "en", "font": "en_comic"})
page = pagekit.Page(1000, 1400, "ko")
for i in range(6):   # the project-wide size
    page.balloon(250 + 450 * (i % 2), 500 + 300 * (i // 2), 150, 100, src="안녕하세요 반가워요", vertical=False)
a_u = page.caption([100, 100, 380, 140], src="첫째 줄입니다", vertical=False)
b_u = page.caption([400, 100, 680, 140], src="둘째 줄입니다", vertical=False)
page.write(job)
long_a = "THE FIRST PIECE IS LONG ENOUGH THAT IT HAS TO GROW PAST ITS OWN SPOT"
long_b = "AND THE SECOND PIECE IS ALSO FAR TOO LONG FOR THE ROOM IT WAS GIVEN"
pagekit.write_trans(job, {**{i: {"tr": "Hi there"} for i in range(1, 7)}, a_u: {"tr": long_a}, b_u: {"tr": long_b}})
captured = []
_orig = ts.letter_h.draw


def rec(d, fit, x0, y0, *a, **kw):
    captured.append((fit, x0, y0, kw))
    return _orig(d, fit, x0, y0, *a, **kw)


ts.letter_h.draw = rec
ts.typeset(job, [])
ts.letter_h.draw = _orig
masks = []
for fit, x0, y0, kw in captured:
    im = Image.new("L", (1000, 1400), 0)
    _orig(ImageDraw.Draw(im), fit, x0, y0, "en_comic", "en", 255, 255, 1, **kw)
    masks.append(np.asarray(im) > 0)
fa, fb = pagekit.read_fit(job)[a_u], pagekit.read_fit(job)[b_u]
order = [u["id"] for u in page.units]
ma, mb = masks[order.index(a_u)], masks[order.index(b_u)]
check(ma.sum() > 100 and mb.sum() > 100 and not (ma & mb).any(),
      f"two pieces side by side, both too long for their spot: no letter over another ({int((ma & mb).sum())} shared px; "
      f"{fa['size']} px {fa['mode']} / {fb['size']} px {fb['mode']})")

# ---- x: a Russian line with Cyrillic accents and a Chinese line with full-width marks keep their colour and fit
for lang, key, text in (("ru", "ru_comic", "Привет! Ёжик в тумане."), ("zh-hans", "zhs_round", "我饿了。你吃了吗？"),
                        ("zh-hant", "zht_round", "我餓了。你吃了嗎？")):
    job = pagekit.new_job("style_" + lang, {"src": "ja", "dst": lang, "font": key})
    page = pagekit.Page(1000, 1000, "ja")
    for i in range(6):
        page.balloon(250 + 450 * (i % 2), 400 + 250 * (i // 2), 140, 100, src="あいうえおかきく", vertical=False)
    uid = page.caption([380, 60, 620, 110], src="あいうえおかきく", vertical=False)
    page.write(job)
    pagekit.write_trans(job, {**{i: {"tr": text} for i in range(1, 7)}, uid: {"tr": text}})
    cap = []
    _o = ts.letter_h.draw

    def rec(d, fit, x0, y0, *a, **kw):
        cap.append((fit, x0, y0, kw))
        return _o(d, fit, x0, y0, *a, **kw)

    ts.letter_h.draw = rec
    try:
        ts.typeset(job, [])
    finally:
        ts.letter_h.draw = _o
    f = pagekit.read_fit(job)
    lines = f[1].get("lines")
    whole = (True if not isinstance(lines, list) else "".join(lines).replace(" ", "") == text.replace(" ", ""))
    check(f[1]["size"] >= 12 and whole,
          f"{lang}: the line is lettered, whole ({f[1]['size']} px, {str(lines)[:60]})")
    check(bool(cap), f"{lang}: the line reaches the page")
check.done()
