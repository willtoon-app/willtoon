# SPDX-License-Identifier: AGPL-3.0-only
"""Letter-size maths (detect._letter_px, typeset.source_size / project_norm / project_size): Japanese equals the Manga tab's
old per-character formula (within 3 %); English and Korean estimates from boxes of lines rendered with a real font are
sensible. Made-up text only. Run:
python tests/test_worker_size.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

from transapp import langs  # noqa: E402
from transapp.worker import detect as dt, fonts, typeset as ts  # noqa: E402

check = Checker()


def old_letter_px(box, src):   # the Manga tab's formula (_letter_px / source_size), copied
    n = sum(0.45 if c in "．.・…、。，,!！?？ー―~〜" else 1.0 for c in src) or 1.0
    return ((box[2] - box[0]) * (box[3] - box[1]) / (n * 1.25)) ** 0.5


# ---- Japanese: same as before (manga-ocr returns full-width forms, no spaces)
box = [100, 100, 160, 520]
for s in ("あいうえおかきく", "なに？！…そんな、バカな。", "ＯＫだよ！ちょっと待ってー", "ドドド", "……！？"):
    new, old = dt._letter_px(box, s, "ja"), old_letter_px(box, s)
    check(abs(new / old - 1) <= 0.03, f"ja _letter_px {s!r}: {new:.2f} vs old {old:.2f} px")
    blk = [{"bbox": box}, {"bbox": [200, 100, 260, 400]}]
    area = 60 * 420 + 60 * 300
    new2 = ts.source_size(blk, s, "ja")
    old2 = (area / (sum(0.45 if c in "．.・…、。，,!！?？ー―~〜" else 1.0 for c in s) * 1.25)) ** 0.5
    check(abs(new2 / old2 - 1) <= 0.03, f"ja source_size {s!r}: {new2:.2f} vs old {old2:.2f} px")


# ---- English / Korean: a line rendered at size S with a real font, box = its ink box (as the layout model draws it)
def ink_box(text, key, lang, S):
    f = fonts.font(key, S, lang)
    return f.getbbox(text, anchor="ls")   # (x0, y0, x1, y1) around the ink, baseline at 0


S = 40
for key in ("en_sans", "en_comic"):
    cap_h = -ink_box("H", key, "en", S)[1]
    for s in ("WHERE ARE YOU GOING?", "Where are you going?"):
        assert len(s) == 20
        x0, y0, x1, y1 = ink_box(s, key, "en", S)
        est = ts.source_size([{"bbox": [x0, y0, x1, y1]}], s, "en")
        ratio = est / (cap_h * 1.4)
        print(f"   en {key} {s!r} at {S} px: box {x1 - x0}x{y1 - y0}, cap height {cap_h}, estimate {est:.1f} px = "
              f"{ratio:.2f} x (cap height x 1.4), {est / S:.2f} x the font size")
        check(0.75 <= ratio <= 1.25, f"en {key} 20-letter line: estimate {est:.1f} px near cap height x 1.4 = {cap_h * 1.4:.1f}")
    # three lines of a balloon (line height 1.2 S): the estimate stays near the font size
    lines = ["WHERE ARE YOU", "GOING SO LATE", "AT NIGHT?"]
    w = max(ink_box(x, key, "en", S)[2] - ink_box(x, key, "en", S)[0] for x in lines)
    h = int(2 * 1.2 * S + cap_h)
    est = ts.source_size([{"bbox": [0, 0, w, h]}], " ".join(lines), "en")
    print(f"   en {key} 3 lines at {S} px: box {w}x{h}, estimate {est:.1f} px = {est / S:.2f} x the font size")
    check(0.8 <= est / S <= 1.3, f"en {key} three-line block: estimate {est:.1f} px for a {S} px font")

for s in ("안녕하세요 반가워요", "정말 그렇게 생각해?"):
    x0, y0, x1, y1 = ink_box(s, "round", "ko", S)
    est = ts.source_size([{"bbox": [x0, y0, x1, y1]}], s, "ko")
    print(f"   ko {s!r} at {S} px: box {x1 - x0}x{y1 - y0}, estimate {est:.1f} px = {est / S:.2f} x the font size")
    check(0.7 <= est / S <= 1.2, f"ko line: estimate {est:.1f} px for a {S} px font")
# the same Japanese-style estimate for a Japanese line written horizontally
s = "ちょっと待ってよ！"
x0, y0, x1, y1 = ink_box(s, "ja_gothic", "ja", S)
est = ts.source_size([{"bbox": [x0, y0, x1, y1]}], s, "ja")
print(f"   ja {s!r} horizontal at {S} px: estimate {est:.1f} px = {est / S:.2f} x the font size")
check(0.7 <= est / S <= 1.2, f"ja horizontal line: estimate {est:.1f} px for a {S} px font")

# ---- the new scripts: the same estimate from a rendered line (accents, Cyrillic, Chinese full-width)
for lang, key, line in (("es", "en_comic", "¿Qué tal, señor? Mañana será otro día."),
                        ("pt", "en_comic", "Você está bem? Ação, coração, não."),
                        ("de", "en_comic", "Grüß dich! Straße, Äpfel, Übung."),
                        ("ru", "ru_comic", "Привет! Как дела? Ёжик в тумане."),
                        ("zh-hans", "zhs_round", "我饿了。你吃了吗？那我们吃饭吧。"),
                        ("zh-hant", "zht_round", "我餓了。你吃了嗎？那我們吃飯吧。")):
    x0, y0, x1, y1 = ink_box(line, key, lang, S)
    est = ts.source_size([{"bbox": [x0, y0, x1, y1]}], line, lang)
    print(f"   {lang} {line!r} at {S} px: box {x1 - x0}x{y1 - y0}, estimate {est:.1f} px = {est / S:.2f} x the font size")
    check(0.6 <= est / S <= 1.3, f"{lang} line: estimate {est:.1f} px for a {S} px font")
# char_em: an accented Latin letter is a Latin letter's width, Cyrillic is a little wider, a Chinese character a square
check(langs.char_em("é", "es") == langs.char_em("e", "es") == 0.5 and langs.char_em("Ñ", "es") == 0.62,
      "accents do not change a letter's advance")
check(0.5 < langs.char_em("Ж", "ru") < 1.0 and langs.char_em("ы", "ru") > langs.char_em("e", "es"),
      f"Cyrillic is a little wider than Latin ({langs.char_em('Ж', 'ru')} / {langs.char_em('ы', 'ru')})")
check(langs.char_em("我", "zh-hans") == 1.0 and langs.char_em("，", "zh-hans") == 0.45 and langs.char_em("我", "zh-hant") == 1.0,
      "Chinese characters are full-width squares, their marks narrow")
check(langs.text_em("我饿了", "zh-hans") == 3.0 and langs.text_em("ab", "es") == 1.0, "text_em sums the widths")

# ---- project_norm reads each layout's own source language; project_size clamps
job = pagekit.new_job("size_norm", {"src": "en", "dst": "ko"})
p = pagekit.six_balloons(src="en", src_text="WHERE ARE YOU GOING?")
p.write(job)
n_en = ts.project_norm(job, "en")
p2 = pagekit.six_balloons(src="ja", src_text="あいうえおかきく")
job2 = pagekit.new_job("size_norm_ja", {"src": "ja", "dst": "ko"})
p2.write(job2)
n_ja = ts.project_norm(job2, "ja")
print(f"   project_norm: en layout {n_en:.1f} px, ja layout {n_ja:.1f} px (80x220 px text boxes)")
check(n_en is not None and n_ja is not None and abs(n_ja - old_letter_px([0, 0, 80, 220], "あいうえおかきく")) < 0.01,
      "project_norm (ja) = the old formula")
want = n_ja * (8 / langs.text_em("WHERE ARE YOU GOING?", "en")) ** 0.5
check(abs(n_en - want) < 0.01, f"project_norm (en) uses English em widths: {n_en:.1f} px = ja x sqrt(8 em / "
      f"{langs.text_em('WHERE ARE YOU GOING?', 'en'):.2f} em)")
check(ts.project_size({}) == 1.0 and ts.project_size({"size": 3}) == 1.6 and ts.project_size({"size": 0.1}) == 0.6
      and ts.project_size({"size": "x"}) == 1.0 and ts.project_size({"size": 1.3}) == 1.3, "project size: default 1.0, clamp 0.6-1.6")

# ---- the source's rows measured on the page (source_rows), the letter size from them (letter_size), a left-aligned block
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

F14 = fonts.font("round", 14, "ko")
ROWS = ("가나다라마바사", "아자차")


def drawn(second_x):
    im = Image.new("RGB", (300, 100), "white")
    d = ImageDraw.Draw(im)
    d.text((20, 20), ROWS[0], font=F14, fill="black", anchor="lt")
    d.text((second_x, 40), ROWS[1], font=F14, fill="black", anchor="lt")
    return np.array(im), np.full((100, 300, 3), 255, np.uint8)


src_im, clean_im = drawn(20)
rows = ts.source_rows(src_im, clean_im, [16, 16, 160, 60])
check(rows is not None and rows["deg"] == 0 and len(rows["rows"]) == 2 and 10 <= rows["h"] <= 16,
      f"source_rows: two level rows of 14 px letters ({rows and (rows['deg'], rows['h'], rows['rows'])})")
check(ts.source_rows(src_im, src_im, [16, 16, 160, 60]) is None, "source_rows: no erased page (nothing changed) = no measure")
edge = ts.left_edge(rows, False)
check(edge is not None and abs(edge - 20) <= 2 and ts.left_edge(rows, True) is None,
      f"left_edge: two rows starting at one x and ending far apart are left-aligned outside balloons (x {edge}); in a balloon it takes three")
w0, w1 = F14.getlength(ROWS[0]), F14.getlength(ROWS[1])
src_c, clean_c = drawn(int(20 + (w0 - w1) / 2))
check(ts.left_edge(ts.source_rows(src_c, clean_c, [16, 16, 160, 60]), False) is None, "left_edge: centred rows are not left-aligned")
blk = [{"bbox": [8, 8, 170, 70]}]   # a padded box, as a reader of whole pages draws it
box_size, real = ts.source_size(blk, "".join(ROWS), "ko"), ts.letter_size(blk, "".join(ROWS), "ko", rows)
check(box_size > 20 and 12 <= real <= 18, f"letter_size: the measured rows put a padded box's size right ({box_size:.1f} -> {real:.1f} px for 14 px letters)")
check(ts.letter_size(blk, "".join(ROWS), "ko", None) == box_size, "letter_size without measured rows = the box-based size")
# Latin letters with lower case: the row found is the x-height band (about half an em); the size comes from the whole ink
for px, lines in ((22, ("Nobody saw the letter", "on the kitchen table.")), (40, ("a quiet, sunny morning",)), (22, ("WE HAVE TO GO NOW", "BEFORE THE SUN IS UP"))):
    f = fonts.font("en_comic" if lines[0].isupper() else "en_comic_light", px, "en")
    im = Image.new("RGB", (int(max(f.getlength(s) for s in lines)) + 80, int(len(lines) * px * 1.25) + 80), "white")
    d = ImageDraw.Draw(im)
    for i, s in enumerate(lines):
        d.text((40, 40 + int(i * px * 1.25)), s, font=f, fill="black")
    a = np.array(im)
    ys, xs = np.nonzero(a.sum(axis=2) < 600)
    bb = [int(xs.min()) - 3, int(ys.min()) - 3, int(xs.max()) + 4, int(ys.max()) + 4]
    r = ts.source_rows(a, np.full_like(a, 255), bb)
    got = ts.letter_size([{"bbox": bb}], " ".join(lines), "en", r)
    check(r is not None and len(r["rows"]) == len(lines) and r["full"] >= r["h"] and 0.8 * px <= got <= 1.05 * px,
          f"letter_size: {len(lines)} line(s) of {'lower-case' if lines[0][1:].islower() else 'capital'} Latin letters at {px} px measure {got:.1f} px "
          f"(row {r and r['h']}, whole ink {r and r['full']})")
# the whole ink depends on the letters in the row, the x-height band does not: lines with ascenders and
# descenders, with only one of them, with x-height letters only, Comic Neue Regular at 22 and 40 px
for kind, lines in (("ascenders and descenders", ("Nobody saw the letter", "on the kitchen table")),
                    ("descenders only", ("you are so", "very poor now", "a green rug")),
                    ("ascenders only", ("he hated cats", "the old shed")),
                    ("x-height letters only", ("no one ever", "uses an oven", "in summer"))):
    for px in (22, 40):
        f = fonts.font("en_comic_light", px, "en")
        im = Image.new("RGB", (int(max(f.getlength(s) for s in lines)) + 80, int(len(lines) * px * 1.25) + 80), "white")
        d = ImageDraw.Draw(im)
        for i, s in enumerate(lines):
            d.text((40, 40 + int(i * px * 1.25)), s, font=f, fill="black")
        a = np.array(im)
        ys, xs = np.nonzero(a.sum(axis=2) < 600)
        bb = [int(xs.min()) - 3, int(ys.min()) - 3, int(xs.max()) + 4, int(ys.max()) + 4]
        r = ts.source_rows(a, np.full_like(a, 255), bb)
        got = ts.letter_size([{"bbox": bb}], " ".join(lines), "en", r)
        check(r is not None and 0.85 * px <= got <= 1.15 * px,
              f"letter_size: Latin lower case with {kind} at {px} px measures {got:.1f} px = {got / px:.2f} x "
              f"(x-height band {r and r['h']}, whole ink {r and r.get('full')})")
layer =Image.new("L", (120, 24), 0)
ImageDraw.Draw(layer).text((60, 12), ROWS[0], font=F14, fill=255, anchor="mm")
layer = layer.rotate(17, expand=True, resample=Image.BICUBIC)
tilted = Image.new("RGB", (200, 120), "white")
tilted.paste((0, 0, 0), (30, 30), layer)
lb = layer.getbbox()
tbox = [30 + lb[0], 30 + lb[1], 30 + lb[2], 30 + lb[3]]
trow = ts.source_rows(np.array(tilted), np.full((120, 200, 3), 255, np.uint8), tbox)
check(trow is not None and 13 <= abs(trow["deg"]) <= 21 and len(trow["rows"]) == 1 and 10 <= trow["h"] <= 17,
      f"source_rows: a line tilted by 17 degrees ({trow and (trow['deg'], trow['h'])}; its box is {tbox[3] - tbox[1]} px high)")
lv = ts.level_size([{"bbox": tbox, "angle": -17.0}], trow)
check(lv is not None and lv[1] < 0.6 * (tbox[3] - tbox[1]) and ts.level_size(blk, rows) is None,
      f"level_size: the tilted line's own room, level ({lv and [round(v) for v in lv]}); level lettering has none")
ts_ = ts.tilt_size({"bbox": [0, 0, 99.7, 42.6], "angle": 17.0})
check(ts_ is not None and abs(ts_[0] - 100) < 1.5 and abs(ts_[1] - 14) < 1.5, f"tilt_size: a 100 x 14 px line at 17 degrees from its box ({ts_})")

# ---- a box that is a loose frame round its words ("letters": where they stand, qwen_merge.letters_box)
loose, tight = {"bbox": [0, 0, 330, 300]}, [20.0, 100.0, 300.0, 180.0]
want = ts.source_size([{"bbox": tight}], "字" * 14, "zh-hant")
check(ts.source_size([dict(loose, letters=tight)], "字" * 14, "zh-hant") == want < 0.6 * ts.source_size([loose], "字" * 14, "zh-hant"), f"source_size: the letters' own place counts ({want:.0f} px)")
check(ts.letter_size([dict(loose, letters=tight)], "字" * 14, "zh-hant") == want, "letter_size: the same")
check(ts.source_size([dict(loose, letters=[-50, -50, 900, 900])], "字" * 14, "zh-hant") == ts.source_size([loose], "字" * 14, "zh-hant") == ts.source_size([dict(loose, letters=None)], "字" * 14, "zh-hant"),
      "source_size: never larger than the box, and without it the box")

check.done()
