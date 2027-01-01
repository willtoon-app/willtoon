# SPDX-License-Identifier: AGPL-3.0-only
"""letter_v: vertical Japanese lettering on made-up areas. Plain script: prints "n/n passed", exit 1 on failure."""
import copy
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from transapp import langs  # noqa: E402
from transapp.worker import cjk_break, fonts, letter_v as lv  # noqa: E402

passed = failed = 0
M = 30   # margin around the area on the test canvas


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


def ellipse(w, h):
    a = np.zeros((h, w), np.uint8)
    cv2.ellipse(a, (w // 2, h // 2), (w // 2 - 1, h // 2 - 1), 0, 0, 360, 1, -1)
    return a.astype(bool)


def render(fit, area, key="ja_gothic", outline=None, sw=0, bg=0, fill=255, lang="ja"):
    H, W = area.shape
    im = Image.new("L", (W + 2 * M, H + 2 * M), bg)
    lv.draw(ImageDraw.Draw(im), fit, M, M, key, lang, fill, outline, sw)
    return np.asarray(im)


def outside(ink, area):
    H, W = area.shape
    big = np.zeros(ink.shape, np.uint8)
    big[M:M + H, M:M + W] = area
    grown = cv2.dilate(big, np.ones((3, 3), np.uint8)) > 0
    return int((ink & ~grown).sum())


AREAS = {"ellipse": ellipse(220, 420), "wide": ellipse(460, 260), "rect": np.ones((200, 300), bool), "circle": ellipse(110, 110)}
TEXTS = {
    "ellipse": "「おーい！！　こっちだよーっ」……え、本当に12時なの!?",
    "wide": "あの日、少年は小さな船に乗って、まだ誰も見たことのない島を目指して旅立った。",
    "rect": "（どうしよう……完全に寝坊した……）　ＡＢＣ商事の面接、10時からなのに！",
    "circle": "えっ!?",
}
JA_KEYS = list(langs.TARGETS["ja"].fonts)

# ---- every area: fits, ink inside, columns right to left, first chunk in the rightmost column, kinsoku
for name, area in AREAS.items():
    text = TEXTS[name]
    f = lv.fit(text, area, "ja_gothic", "ja", 64)
    check(name + " fits", f is not None and f["dir"] == "v" and not f["spill"], f and f["size"])
    if not f:
        continue
    ch = cjk_break.chunks(fonts.cover(lv.vtext(text), "ja_gothic", "ja"))
    check(name + " lines rebuild the chunks", "".join(f["lines"]) == "".join(ch), f["lines"])
    check(name + " kinsoku", cjk_break.kinsoku_ok(f["lines"]), f["lines"])
    check(name + " first line starts with the first chunk", f["lines"][0].startswith(ch[0]), (f["lines"][0], ch[0]))
    xs = [c["x"] for c in f["cols"]]
    check(name + " columns right to left", all(a > b for a, b in zip(xs, xs[1:])), xs)
    ink = render(f, area) > 0
    check(name + " ink drawn", ink.sum() > 50, int(ink.sum()))
    check(name + " ink inside the area (+1 px)", outside(ink, area) == 0, outside(ink, area))
    if len(f["cols"]) > 1:
        first = dict(f, cols=f["cols"][:1])
        rest = dict(f, cols=f["cols"][1:])
        i1, i2 = render(first, area) > 0, render(rest, area) > 0
        x1 = np.nonzero(i1)[1]
        x2 = np.nonzero(i2)[1]
        check(name + " first column's ink right of the others", x1.min() > x2.max(), (x1.min(), x2.max()))
    # a column never holds a lone last character when balancing could avoid it
    lens = [len(c["cells"]) for c in f["cols"]]
    check(name + " balanced columns", len(lens) == 1 or min(lens) >= 2, lens)

# ---- longer text -> smaller; max_size respected
area = AREAS["ellipse"]
f1 = lv.fit("こんにちは", area, "ja_gothic", "ja", 80)
f2 = lv.fit("こんにちは。今日はとってもいい天気だから、みんなで公園に行ってお弁当を食べようよ！", area, "ja_gothic", "ja", 80)
check("longer text smaller", f1 and f2 and f2["size"] < f1["size"], (f1 and f1["size"], f2 and f2["size"]))
f3 = lv.fit("こんにちは", area, "ja_gothic", "ja", 30)
check("max_size respected", f3 and f3["size"] == 30, f3 and f3["size"])
f4 = lv.fit("こんにちは", area, "ja_gothic", "ja", 300)
check("huge max_size capped by the area", f4 and f4["size"] <= 220, f4 and f4["size"])

# ---- every Japanese font key renders, ink inside
for key in JA_KEYS:
    check("font installed " + key, fonts.installed(key))
    f = lv.fit(TEXTS["ellipse"], AREAS["ellipse"], key, "ja", 60)
    if not f:
        check("font fits " + key, False)
        continue
    ink = render(f, AREAS["ellipse"], key) > 0
    check("font renders " + key, ink.sum() > 500, int(ink.sum()))
    check("font ink inside " + key, outside(ink, AREAS["ellipse"]) == 0, outside(ink, AREAS["ellipse"]))


# ---- vertical forms (every font): one cell rendered at 100 px
S = 100
FAT_KEYS = ("ja_shout",)


def cell_ink(cell, key, lang="ja"):
    f = {"dir": "v", "size": S, "adv": S, "pitch": 120, "lines": [cell], "cols": [{"x": 0, "y": 0, "cells": [cell]}]}
    im = Image.new("L", (S + 2 * M, S + 2 * M), 0)
    lv.draw(ImageDraw.Draw(im), f, M, M, key, lang, 255, None, 0)
    a = np.asarray(im) > 96
    ys, xs = np.nonzero(a)
    if not len(ys):
        return None
    return (xs.min() - M, ys.min() - M, xs.max() - M + 1, ys.max() - M + 1, xs.mean() - M, ys.mean() - M, a)


for key in JA_KEYS:
    for ch in "ー〜…‥―—":
        b = cell_ink(ch, key)
        check("%s %r vertical (tall)" % (key, ch), b and (b[3] - b[1]) > 2 * (b[2] - b[0]), b and b[:4])
        check("%s %r on the axis" % (key, ch), b and abs((b[0] + b[2]) / 2 - S / 2) < 0.08 * S, b and b[:4])
    # a very fat display face (Dela Gothic One) draws its vertical brackets almost in the middle of the cell: 6 % leeway
    tol = 0.06 * S if key in FAT_KEYS else 0
    for ch in "「『（【":
        b = cell_ink(ch, key)
        check("%s %r vertical (wide, lower half)" % (key, ch), b and (b[2] - b[0]) > (b[3] - b[1]) and b[5] > S / 2 - tol, b and b[:6])
    for ch in "」』）】":
        b = cell_ink(ch, key)
        check("%s %r vertical (wide, upper half)" % (key, ch), b and (b[2] - b[0]) > (b[3] - b[1]) and b[5] < S / 2 + tol, b and b[:6])
    for ch in "、。":
        b = cell_ink(ch, key)
        check("%s %r upper right" % (key, ch), b and b[4] > S / 2 and b[5] < S / 2, b and b[4:6])
    for ch in "っゃァ":
        b = cell_ink(ch, key)
        check("%s %r small kana inside its cell" % (key, ch), b and b[0] >= 0 and b[2] <= S and b[1] >= 0 and b[3] <= S, b and b[:4])
    for ch in "「ー、っ":
        b = cell_ink(ch, key)
        check("%s %r cell bounds" % (key, ch), b and b[0] >= -1 and b[2] <= S + 1 and b[1] >= -1 and b[3] <= S + 1, b and b[:4])

# — (U+2014): most of the fonts have no vertical form for it -> rotated here; a font that has one (GenEi Antique) draws it
# itself (the "tall, on the axis" checks above hold either way)
for key in JA_KEYS:
    ff = fonts.font_file(key, "ja")
    check("%s — by the font or rotated by us" % key, lv._vform(ff, "—") in ("rotate", "ok"), lv._vform(ff, "—"))
    check("%s ー by the font" % key, lv._vform(ff, "ー") == "ok")
check("ja_gothic — rotated by us", lv._vform(fonts.font_file("ja_gothic", "ja"), "—") == "rotate")

# forced fallbacks (a font without vertical forms): rotate a bracket, move 、 to the upper right
for ch, mode in (("「", "rotate"), ("」", "rotate"), ("、", "shift"), ("。", "shift"), ("ー", "rotate")):
    ff = fonts.font_file("ja_gothic", "ja")
    saved = lv._vcache.get((ff, ch))
    # draw the horizontal glyph through our own fallback path
    lv._vcache[(ff, ch)] = mode
    b = cell_ink(ch, "ja_gothic")
    if saved is None:
        del lv._vcache[(ff, ch)]
    else:
        lv._vcache[(ff, ch)] = saved
    if ch == "「":
        check("fallback rotate 「 wide, lower half", b and (b[2] - b[0]) > (b[3] - b[1]) and b[5] > S / 2, b and b[:6])
    elif ch == "」":
        check("fallback rotate 」 wide, upper half", b and (b[2] - b[0]) > (b[3] - b[1]) and b[5] < S / 2, b and b[:6])
    elif ch == "ー":
        check("fallback rotate ー tall on the axis", b and (b[3] - b[1]) > 2 * (b[2] - b[0]) and abs((b[0] + b[2]) / 2 - S / 2) < 8, b and b[:4])
    else:
        check("fallback shift %r upper right, inside" % ch, b and b[4] > S / 2 and b[5] < S / 2 and b[2] <= S and b[1] >= 0, b and b[:6])

# ---- tate-chu-yoko
check("cells 12時", lv.cells("12時") == ["12", "時"], lv.cells("12時"))
check("cells: a Latin word of 3+ is one sideways cell (+ the cells it takes), never stacked letter by letter",
      lv.cells("ABC商") == [lv.SIDE + "ABC", lv.SIDE_REST, "商"] and lv.cells("Project.1")[0] == lv.SIDE + "Project.1",
      lv.cells("ABC商"))
check("vtext: full-width Latin made one run, a year in kanji numerals, ASCII quotes as brackets",
      lv.vtext("ＵＦＯが来た") == "UFOが来た" and lv.vtext("１９８０年") == "一九八〇年" and lv.vtext("3,000メートル") == "3,000メートル"
      and lv.vtext('"ミミ"・スミス') == "「ミミ」・スミス" and lv.vtext('「彼は"名人"だ」') == "「彼は『名人』だ」",
      (lv.vtext("ＵＦＯが来た"), lv.vtext("１９８０年"), lv.vtext('"ミミ"・スミス')))
fside = lv.fit("ＵＦＯが来たぞ", np.ones((300, 80), bool), "ja_gothic", "ja", 30)
side_ink = render(fside, np.ones((300, 80), bool)) > 0 if fside else None
check("a sideways word is drawn (ink in its cells) and the column fits", fside and side_ink.sum() > 50 and not fside["spill"],
      fside and fside["cols"])
fn = lv.fit("見出し\nひとつめ\nふたつめ", np.ones((300, 300), bool), "ja_gothic", "ja", 30)
check("a \\n of the translation is a column break", fn and fn["lines"] == ["見出し", "ひとつめ", "ふたつめ"], fn and fn["lines"])
check("cells !? pair", lv.cells("なの!?") == ["な", "の", "!?"], lv.cells("なの!?"))
check("cells ！？ full-width pair", lv.cells("え！？") == ["え", "!?"], lv.cells("え！？"))
check("cells !!! stacked", lv.cells("!!!") == ["！", "！", "！"], lv.cells("!!!"))
check("cells OK full-width", lv.cells("OK") == ["Ｏ", "Ｋ"], lv.cells("OK"))
for key in JA_KEYS:
    for pair in ("12", "!?", "!!"):
        b = cell_ink(pair, key)
        if not b:
            check("tcy %s %s ink" % (key, pair), False)
            continue
        a = b[6][M:M + S, M:M + S]
        left, right = a[:, :S // 2].sum(), a[:, S // 2:].sum()
        check("tcy %s %s side by side in one cell" % (key, pair),
              left > 30 and right > 30 and b[0] >= 0 and b[2] <= S and b[1] >= 0 and b[3] <= S and (b[3] - b[1]) < 0.9 * S,
              (b[:4], int(left), int(right)))
f = lv.fit("今日は12時に集合!?", AREAS["ellipse"], "ja_gothic", "ja", 60)
check("fit keeps 12 and !? one cell each", f and any("12" in c["cells"] for c in f["cols"]) and any("!?" in c["cells"] for c in f["cols"]),
      f and [c["cells"] for c in f["cols"]])

# ---- outline: strokes first, then fills (no outline over a neighbour's fill)
area = AREAS["ellipse"]
f = lv.fit(TEXTS["ellipse"], area, "ja_gothic", "ja", 60)
plain = render(f, area, bg=0, fill=255)          # fill on the outline's colour: same anti-aliased edges
lined = render(f, area, outline=0, sw=4, bg=128, fill=255)
check("outline drawn", (lined < 20).sum() > 1000, int((lined < 20).sum()))
check("fills identical under outlines (none covered)", np.array_equal(plain[plain > 0], lined[plain > 0]),
      int((plain[plain > 0] != lined[plain > 0]).sum()))
lined2 = render(f, area, outline=0, sw=4, bg=200, fill=255)   # the paper never shows through or beside any fill
check("outline surrounds the fill", np.array_equal(lined[plain > 0], lined2[plain > 0]),
      int((lined[plain > 0] != lined2[plain > 0]).sum()))

# ---- impossible -> None without spill, a result with spill
narrow = np.ones((40, 20), bool)
DOTS = "…" * 10   # one unbreakable chunk longer than a short line (a short line may break inside its words)
check("impossible -> None", lv.fit(DOTS, narrow, "ja_gothic", "ja", 30) is None)
fs = lv.fit(DOTS, narrow, "ja_gothic", "ja", 30, phases=((False, 9), (True, 9)))
check("spill -> a result past the bottom", fs is not None and fs["spill"] and fs["size"] <= 20, fs and (fs["size"], fs["spill"]))
check("spill keeps the chunk whole in one column", fs and fs["lines"] == [DOTS], fs and fs["lines"])
fk = lv.fit("マシュマロ！", np.ones((130, 130), bool), "ja_gothic", "ja", 60)
check("a short line in a small round room breaks inside its word (マシュ / マロ！) rather than going tiny",
      fk and len(fk["lines"]) == 2 and fk["size"] >= 40, fk and (fk["size"], fk["lines"]))
check("empty area -> None", lv.fit("あ", np.zeros((50, 50), bool), "ja_gothic", "ja", 30) is None)
check("empty text -> None", lv.fit("  ", AREAS["ellipse"], "ja_gothic", "ja", 30) is None)

# ---- Chinese (both scripts): vertical columns, the Chinese marks' kinsoku kept, every character drawn
ZH = {
    "zh-hans": ("我饿了。你吃了吗？那我们一起吃饭吧！", "zhs_round"),
    "zh-hant": ("我餓了。你吃了嗎？那我們一起吃飯吧！", "zht_round"),
}
for lang, (text, key) in ZH.items():
    for name, area in (("ellipse", AREAS["ellipse"]), ("rect", AREAS["rect"])):
        f = lv.fit(text, area, key, lang, 60)
        check(f"{lang} {name} fits", f is not None and f["dir"] == "v" and not f["spill"], f and f["size"])
        if not f:
            continue
        ch = cjk_break.chunks(text, lang)
        check(f"{lang} {name} lines rebuild the chunks", "".join(f["lines"]) == "".join(ch), f["lines"])
        check(f"{lang} {name} kinsoku", cjk_break.kinsoku_ok(f["lines"]), f["lines"])
        check(f"{lang} {name}: no column starts with a closing mark", all(c[0] not in cjk_break.NO_START for c in f["lines"]),
              f["lines"])
        xs = [c["x"] for c in f["cols"]]
        check(f"{lang} {name} columns right to left", all(a > b for a, b in zip(xs, xs[1:])), xs)
        ink = render(f, area, key=key)
        check(f"{lang} {name} ink drawn", (ink > 0).sum() > 50, int((ink > 0).sum()))
        check(f"{lang} {name} ink inside the area", outside(ink > 0, area) == 0, outside(ink > 0, area))
        # every character of the line is in a cell (nothing dropped for a font's sake)
        cells = [c for col in f["cols"] for c in col["cells"]]
        check(f"{lang} {name}: every character is set", sum(len(c) for c in cells if c not in ("\x01", "\x02")) >= len(ch),
              (len(cells), len(ch)))
    f = lv.fit(text, AREAS["ellipse"], key, lang, 60)
    # the full-width marks are drawn upright in the cell (the font's own vertical form or the shift to the upper right)
    for mark in "，。！？":
        b = cell_ink(mark, key)
        check(f"{lang} {mark!r} drawn in its cell", b and b[0] >= -1 and b[2] <= S + 1 and b[1] >= -1 and b[3] <= S + 1, b and b[:4])
    if lang == "zh-hant":
        # #4 / N4: Taiwan's standard puts ， 。 、 in the MIDDLE of the square (vertical as horizontal); the letterer keeps
        # them there for EVERY offered face — a face that draws them in the mainland / Japanese upper right (zh_comic,
        # shared by both scripts) is re-drawn centred by the letterer, never left in the quarter
        for mark in "，。、":
            b = cell_ink(mark, key, "zh-hant")
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            check(b and S / 3 <= cx <= 2 * S / 3 and S / 3 <= cy <= 2 * S / 3,
                  f"zh-hant {key} {{{mark!r}}} centred in its cell (centre {cx:.1f}, {cy:.1f} of {S})")
        # ...and the same in a whole column, not only in a one-cell render
        for key2 in langs.TARGETS["zh-hant"].fonts:
            if not fonts.installed(key2):
                continue
            f2 = lv.fit("我餓了。你吃了嗎？", AREAS["ellipse"], key2, "zh-hant", 60)
            ink = render(f2, AREAS["ellipse"], key=key2, lang="zh-hant") if f2 else None
            check(f2 is not None and ink is not None and (ink > 0).sum() > 50,
                  f"zh-hant {key2}: a column with the centred marks is drawn")
        # a zh-hans line keeps the face's own placement (the mainland place is the upper right, so no re-drawing)
        check(lv._vform(fonts.font_file("zh_comic", "zh-hans"), "。", "zh-hans") in ("ok", "shift"),
              "zh-hans zh_comic: the face's own mark placement, no zh-hant centring")
# a Chinese line breaks where the Japanese tagger would have cut words apart (one character per chunk, kinsoku kept)
zh = "那我们一起吃饭吧"
ch = cjk_break.chunks(zh, "zh-hans")
check(ch == list(zh), f"zh: one character per chunk ({ch})")
check("".join(cjk_break.chunks("明天见，我们走吧！")) == "明天见，我们走吧！"
      and not any(c[0] in cjk_break.NO_START for c in cjk_break.chunks("明天见，我们走吧！")[1:]),
      "zh: kinsoku over ， 。 ！ ？ (a mark never starts a chunk)")

# a name of two Latin words in a column: sideways, a gap between the words, no column begins with the gap
f = lv.fit("Anna Maria", np.ones((400, 60), bool), "ja_gothic", "ja", 40)
check("two Latin words in one column", f and f["lines"] == ["Anna Maria"] and [c for c in f["cols"][0]["cells"] if c != lv.SIDE_REST] == [lv.SIDE + "Anna ", lv.SIDE + "Maria"], f and f["cols"])
f = lv.fit("Anna Maria", np.ones((130, 200), bool), "ja_gothic", "ja", 40)
check("two Latin words in two columns", f and len(f["cols"]) == 2 and all(c["cells"][0].startswith(lv.SIDE) for c in f["cols"]), f and f["cols"])
check("a pair of letters keeps the gap too", lv.cells("Al ") == ["Ａ", "ｌ", " "], lv.cells("Al "))
# ... a name with accents, a curly apostrophe or in Cyrillic letters lies on its side like any other; a face's letters and marks stand as before
for name in ("Zoë", "Élodie", "O’Neil", "Анна", "Jean-René"):
    check(f"{name} sideways", [c for c in lv.cells(name) if c != lv.SIDE_REST] == [lv.SIDE + name], lv.cells(name))
check("two letters, a face, a quote stand upright", lv.cells("Né") == ["Ｎ", "é"] and lv.cells("´Д｀") == list("´Д｀") and lv.cells("’あ") == ["’", "あ"], [lv.cells(t) for t in ("Né", "´Д｀", "’あ")])
# ... and the space behind the last word of a column takes no room: the letters are as large as the words allow
for name, want in (("Mia Ott", ["Mia", "Ott"]), ("Al Bo", ["Al", "Bo"]), ("Élodie Lefèvre", ["Élodie", "Lefèvre"])):
    high = max(len(lv.cells(w)) for w in want)
    f = lv.fit(name, np.ones((high * 42 - 2, 110), bool), "ja_gothic", "ja", 40)
    check(f"{name}: a column a word, letters at full size", f and f["size"] == 40 and f["lines"] == want and not f["spill"] and not f.get("fine") and all(c["cells"] == lv.cells(w) for c, w in zip(f["cols"], want)), f and (f["size"], f["lines"]))

# ---- N7: an outlined mark's ink sits where its fill does. _mask's ink box already holds pad, so a placement that
#      subtracts pad (or - pad) again, by the stroke's width, puts the outline a few px up and left of the fill.
def _mark_centre(cell, key, lang, sw):
    b = cell_ink(cell, key, lang)
    if b is None:
        return None
    f = {"dir": "v", "size": S, "adv": S, "pitch": 120, "lines": [cell], "cols": [{"x": 0, "y": 0, "cells": [cell]}]}
    im = Image.new("L", (S + 2 * M, S + 2 * M), 0)
    lv.draw(ImageDraw.Draw(im), f, M, M, key, lang, 255, None, sw)
    a = np.asarray(im) > 96
    ys, xs = np.nonzero(a)
    return None if not len(ys) else ((xs.min() + xs.max()) / 2 - M, (ys.min() + ys.max()) / 2 - M)


def _fill_outline_agree(cell, key, lang):
    a, b = _mark_centre(cell, key, lang, 0), _mark_centre(cell, key, lang, 4)
    return a and b and abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1, (a, b)


# the faces the re-check measured: zh_comic (centre), zhs_brush (shift), ja_shout (shift), zht_round (ok)
for key, lang in (("zh_comic", "zh-hant"), ("zhs_brush", "zh-hans"), ("ja_shout", "ja"), ("zht_round", "zh-hant")):
    if not fonts.installed(key):
        continue
    for ch in "，。、":
        ok, ab = _fill_outline_agree(ch, key, lang)
        check(ok, f"N7 {key} ({lang}) {{{ch!r}}}: the outline's ink sits where the fill's does (fill {ab[0]}, outline {ab[1]})")
# a "centre" mark lands in the middle of its cell, not the upper right quarter (the aim of N4)
for ch in "，。、":
    c = _mark_centre(ch, "zh_comic", "zh-hant", 0)
    check(c and abs(c[0] - S / 2) <= 1.5 and abs(c[1] - S / 2) <= 1.5,
          f"N7 zh_comic {{{ch!r}}}: centred at the cell's middle ({c} of {S})")

# ---- speed: a 12-column bubble at 40 px
big = ellipse(700, 500)
long_text = ("むかしむかし、ある山のふもとの小さな村に、とても元気な女の子が住んでいました。毎朝ニワトリより早く起きて、"
             "おばあちゃんと一緒に畑へ出かけるのが日課です。ある日、畑の真ん中で光る不思議な石を見つけました")
cjk_break.chunks(long_text)   # tagger loaded and the text tagged outside the timing
lv._prep.cache_clear()
t0 = time.time()
f = lv.fit(long_text, big, "ja_gothic", "ja", 40)
dt = time.time() - t0
check("speed: fits at 40 px in ~12 columns", f and f["size"] == 40 and len(f["cols"]) >= 10, f and (f["size"], len(f["cols"])))
check("speed < 0.5 s", dt < 0.5, round(dt, 3))
t0 = time.time()
r = lv.fit(long_text * 3, ellipse(200, 200), "ja_gothic", "ja", 60)
dt2 = time.time() - t0
check("speed impossible < 1 s", r is None and dt2 < 1.0, round(dt2, 3))
t0 = time.time()
im = Image.new("L", (700 + 2 * M, 500 + 2 * M), 0)
lv.draw(ImageDraw.Draw(im), f, M, M, "ja_gothic", "ja", 255, 0, 3)
dt3 = time.time() - t0
check("draw < 0.5 s", dt3 < 0.5, round(dt3, 3))
print("timing: fit %.3f s, impossible %.3f s, draw %.3f s" % (dt, dt2, dt3))

total = passed + failed
print("%d/%d passed" % (passed, total))
sys.exit(1 if failed else 0)
