# SPDX-License-Identifier: AGPL-3.0-only
"""worker/paper_box: a piece off a balloon in a drawn paper box gets that box as its balloon, when its text looks said or told; a
sign's board, a notice, a menu, a title in several colours, a word on a tin and a sound word stay pieces off a balloon.
Drawn test pictures only (PIL), no model. Usage: <python> tests/test_worker_paper_box.py"""
import copy
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from transapp import translate  # noqa: E402
from transapp.worker import paper_box as pb  # noqa: E402

passed = failed = 0
W, H = 900, 700
SAID = "I THINK WE SHOULD GO HOME NOW BEFORE IT RAINS"


def check(ok, msg):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", msg)


def page():
    """Hatched art in two colours, never plain paper."""
    im = Image.new("RGB", (W, H), (120, 150, 110))
    d = ImageDraw.Draw(im)
    for x in range(-H, W, 9):
        d.line((x, 0, x + H, H), fill=(60, 80, 50), width=3)
    return im, d


def rows(d, box, n=3, ink=(30, 25, 20), slope=0.0, h=14):
    """`n` rows of letter-like blocks in `box`; `slope` = px down per px right."""
    x0, y0, x1, y1 = box
    step = (y1 - y0 - h) / max(1, n - 1)
    for i in range(n):
        for k, x in enumerate(range(x0, x1 - 9, 13)):
            y = y0 + i * step + slope * (x - x0)
            c = ink[k % len(ink)] if isinstance(ink[0], tuple) else ink
            d.rectangle((x, y, x + 8, y + h), outline=c, width=3)   # (an O: real letters leave most of their place to the paper)


def cols(d, box, n=4, w=14):
    x0, y0, x1, y1 = box
    step = (x1 - x0 - w) / max(1, n - 1)
    for i in range(n):
        for y in range(y0 + 4 * i, y1 - 9, 15):   # (the columns do not line up into rows)
            d.rectangle((x0 + i * step, y, x0 + i * step + w, y + 10), fill=(30, 25, 20))


def lay_of(*units, bubbles=()):
    us, bs = [], []
    for i, u in enumerate(units, 1):
        u = dict({"id": i, "blocks": [i], "bubble": None, "kind": "text", "src": SAID, "vertical": False, "low": False, "ground": "art"}, **u)
        us.append(u)
        bs.append({"id": i, "kind": u["kind"], "bbox": list(u["bbox"]), "bubble": u["bubble"], "src": u["src"], "vertical": u["vertical"]})
    return {"w": W, "h": H, "src": "en", "bubbles": [dict(b) for b in bubbles], "blocks": bs, "units": us}


def run(im, lay, src="en", blab=None):
    return pb.take(lay, np.asarray(im), np.zeros((H, W), np.uint8) if blab is None else blab, src)


BOX, TEXT = (200, 200, 520, 320), [222, 222, 500, 300]


def one(src="en", fill=(240, 235, 225), unit=None, draw=None, box=BOX):
    im, d = page()
    d.rectangle(box, fill=fill, outline=(20, 20, 20), width=4)
    (draw or (lambda d: rows(d, TEXT)))(d)
    return run(im, lay_of(dict({"bbox": list(TEXT)}, **(unit or {}))), src)


# ---- taken: the whole change to the layout
im, d = page()
d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, TEXT)
lay = lay_of({"bbox": list(TEXT)}, {"bbox": [600, 500, 800, 560], "src": "A SIGN ON THE WALL OVER THERE"},
             bubbles=[{"bbox": [10, 10, 60, 60], "score": 0.9}])
blab = np.zeros((H, W), np.uint8)
blab[10:60, 10:60] = 1
before, blab0 = copy.deepcopy(lay), blab.copy()
new, lab, n = run(im, lay, blab=blab)
u = new["units"][0]
check(n == 1 and u["bubble"] == 1 and "ground" not in u, f"a boxed speech gets its box as balloon ({n}, {u})")
check(new["bubbles"][1].get("paper") is True and len(new["bubbles"]) == 2 and new["bubbles"][0] == before["bubbles"][0], "the box is a paper balloon after the page's own")
check(new["bubbles"][1].get("taken") is True and "taken" not in new["bubbles"][0], "... and marked as taken: its letterer may break a long word (worker/typeset.py)")
b = new["bubbles"][1]["bbox"]
check(u["bbox"] == b and all(abs(p - q) <= 8 for p, q in zip(b, BOX)), f"the piece's place is the box's ({b})")
check(new["blocks"][0]["bubble"] == 1 and new["blocks"][1]["bubble"] is None, "its block is the balloon's, the other piece's is not")
check(new["units"][1] == before["units"][1], "a sign elsewhere on the page is not touched")
check(lab[260, 210] == 2 and lab[30, 30] == 1 and lab[500, 700] == 0 and lab[200, 360] == 0, "the balloon map holds the box inside its drawn line")
check(lay == before and (blab == blab0).all(), "the given layout and map are not changed")
check([x["id"] for x in new["units"]] == [1, 2] and [x["id"] for x in new["blocks"]] == [1, 2], "ids and order stay")

# ---- a text box that misses letters near the box's line: the map has them too, so that they are erased with the others
def missed(more=(), rest=lambda d: None):
    im, d = page()
    d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
    for x in (218, 262, 306, 350):
        for y in (222, 258):
            d.rectangle((x, y, x + 24, y + 26), outline=(30, 25, 20), width=5)
    for x, y in ((455, 209), (486, 209), (486, 242), (486, 275)):
        d.rectangle((x, y, x + 25, y + 27), outline=(30, 25, 20), width=5)
    rest(d)
    new, lab, n = run(im, lay_of({"src": "もうかえらなければならない", "bbox": [212, 216, 440, 292]}, *more), "ja")
    return n, int((lab[208:304, 454:512] == 0).sum()), new


n, left, new = missed()
check(n == 1 and left == 0 and new["bubbles"][0]["bbox"][2] >= 514, f"letters in the corner of the box are in its map ({n}, {left} px outside, {new['bubbles']})")
n, _left, new = missed([{"bbox": [480, 204, 514, 308], "src": "ベツノコトバ"}])
check(n == 0 and new["bubbles"] == [], "… and when they are a piece of their own, neither piece gets the box")

# ---- letters that touch the box's line are one dark shape with it: the box closes over them, not over a drawing
im, d = page()
d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, [222, 222, 470, 300])
marks = np.zeros((H, W), np.int32)
for y in (226, 246, 266):                                   # strokes from the last letters to the line
    d.rectangle((492, y, 518, y + 4), fill=(20, 20, 20))
    marks[y - 1:y + 6, 491:520] = 1
d.polygon(((330, 204), (362, 204), (346, 226)), fill=(60, 80, 50))   # a leaf's tip over the box's upper line
d.polygon(((250, 316), (284, 316), (262, 350)), fill=(240, 235, 225))   # the tail
d.line((250, 318, 262, 350, 284, 318), fill=(20, 20, 20), width=4)
unit = lay_of({"src": "もうかえらなければならないとおもうよ", "bbox": [222, 222, 512, 300]})
for letters, want, what in ((marks, True, "with the letter mask"), (None, False, "without it"), (np.zeros_like(marks), False, "with no letters there")):
    new, lab, n = pb.take(unit, np.asarray(im), np.zeros((H, W), np.uint8), "ja", letters)
    got = lab == 1
    check(n == 1 and got[224:272, 494:512].all() == want, f"strokes that touch the line belong to the box {what}: {want}")
    check(not got[206:216, 342:350].any(), f"the tip of a leaf over the line stays outside ({what})")
    check(not got[:, 520:].any() and not got[322:326, 240:246].any() and not got[322:326, 292:].any(), f"nothing past the drawn line ({what})")

# ---- more that is said or told
im, d = page()
d.rectangle((200, 236, 520, 282), fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, [222, 252, 500, 270], n=1)
check(run(im, lay_of({"bbox": [222, 250, 500, 268], "src": "PRESIDENT OF THE MOON"}))[2] == 1, "a single line in a narrow box")
check(one(unit={"bbox": [203, 203, 517, 317]})[2] == 1, "a text box that reaches over the drawn line: the line is no lettering")
check(one("ko", unit={"src": "이제 집에 가야 할 것 같아 비가 오기 전에"})[2] == 1, "Korean rows")
JA = {"src": "もうかえらなければならないとおもうよ", "bbox": [222, 222, 500, 300]}
check(one("ja", unit=JA, draw=lambda d: cols(d, TEXT))[2] == 1, "Japanese columns in a box wider than tall, marked as rows")
check(one("ja", unit=dict(JA, vertical=True), draw=lambda d: cols(d, TEXT))[2] == 1, "… and marked as columns")
check(one("ja", unit=JA)[2] == 1, "Japanese rows")
TWO, FIT = [300, 225, 350, 295], (284, 208, 366, 312)          # two short lines, and a box of their size
ONE, FLAT = [218, 247, 424, 271], (206, 236, 436, 282)         # one line, and its box
line = lambda d: rows(d, [222, 252, 420, 266], n=1)
check(one("ja", unit={"src": "ナンダコレハ", "bbox": TWO}, draw=lambda d: cols(d, TWO, n=2), box=FIT)[2] == 1, "two short columns without hiragana")
check(one("ja", unit={"src": "もうやめろ", "bbox": TWO}, draw=lambda d: cols(d, TWO, n=2), box=FIT)[2] == 1, "five letters in two columns")
check(one("ja", unit={"src": "それはむかしのことであった", "bbox": ONE}, draw=line, box=FLAT)[2] == 1, "one line with hiragana: told")
check(one("en", unit={"src": "NOT YOU", "bbox": TWO}, draw=lambda d: rows(d, TWO, n=2), box=FIT)[2] == 1, "six letters in Latin script in two rows")
check(one("ja", unit={"src": "もうやめろ", "bbox": [330, 222, 354, 298]}, draw=lambda d: cols(d, TWO, n=2), box=FIT)[2] == 1, "a text box that holds one of two short columns: the box shows both")
check(one("ja", unit=dict(JA, bbox=[290, 222, 500, 300]), draw=lambda d: cols(d, TEXT))[2] == 1, "a text box that holds only some of the columns")
check(one("ja", unit=dict(JA, bbox=[225, 222, 585, 345]), draw=lambda d: cols(d, TEXT))[2] == 1, "a text box that reaches past the paper")
check(one("ja", unit=JA, draw=lambda d: rows(d, [222, 222, 500, 290], slope=0.12))[2] == 1, "lines at a slope")


# ---- hand-drawn boxes the search does not find: letters that cut the paper from line to line, a long tail, a short question
FULL = [204, 204, 517, 317]                                    # the paper inside the line of BOX


def near(b, want, by=3):
    return len(b) == 4 and all(abs(p - q) <= by for p, q in zip(b, want))


def columns(d, through):
    """Six columns of open letters; those at `through` reach the line above and below as one stroke."""
    for x in range(230, 500, 52):
        for y in range(212, 300, 15):
            d.rectangle((x - 7, y, x + 7, y + 10), outline=(30, 25, 20), width=3)
    for x in through:
        d.line((x, 202, x, 318), fill=(30, 25, 20), width=5)


for through, what in (((360,), "one column in the middle"), ((230, 300, 420, 490), "four columns"), ((230, 282, 334, 386, 438, 490), "every column")):
    new, lab, n = one("ja", unit=dict(JA, bbox=[216, 206, 504, 314]), draw=lambda d: columns(d, through))
    check(n == 1 and near(new["bubbles"][0]["bbox"], FULL), f"the whole box when letters cut its paper from line to line: {what} ({new['bubbles']})")


def tailed(d):
    d.polygon(((300, 316), (340, 316), (420, 560)), fill=(240, 235, 225))
    d.line((300, 318, 420, 560, 340, 318), fill=(20, 20, 20), width=4)
    rows(d, TEXT)


new, lab, n = one(draw=tailed)
check(n == 1 and near(new["bubbles"][0]["bbox"], FULL) and not lab[330:].any(), f"a box with a tail twice as long as itself: the box without its tail ({new['bubbles']})")
SHORT, ASK = (200, 200, 300, 250), [218, 210, 280, 240]
ask = lambda d: d.rectangle((226, 214, 236, 236), outline=(30, 25, 20), width=3) or d.rectangle((252, 214, 262, 236), outline=(30, 25, 20), width=3)
for lang, said in (("en", "EH?"), ("ja", "え？"), ("ko", "뭐?")):
    new, _lab, n = one(lang, unit={"src": said, "bbox": ASK}, draw=ask, box=SHORT)
    check(n == 1 and near(new["bubbles"][0]["bbox"], [204, 204, 297, 247]), f"a short question is said ({said}, {new['bubbles']})")

# ... and the ground beside the box may have its colour: the box ends at its line
im = Image.new("RGB", (W, H), (240, 235, 225))
d = ImageDraw.Draw(im)
d.rectangle(BOX, outline=(20, 20, 20), width=4)
columns(d, (360,))
new, lab, n = run(im, lay_of(dict(JA, bbox=[206, 196, 600, 330])), "ja")
check(n == 1 and near(new["bubbles"][0]["bbox"], FULL) and not lab[:, 525:].any(), f"the ground has the box's colour and the text box reaches into it ({new['bubbles']})")

# ... and a narrow box whose text box is larger than itself on two sides
new, lab, n = one("ja", unit=dict(JA, bbox=[176, 190, 519, 366]), draw=lambda d: columns(d, (360, 490)))
check(n == 1 and near(new["bubbles"][0]["bbox"], FULL), f"the text box reaches past the box's line on two sides ({new['bubbles']})")

# ---- what must stay a piece off a balloon (a sign taken for speech weighs more than a box missed)
def stays(what, *a, why=None, **k):
    """`why`: the reason `says` gives (None: the piece is not looked at, or no box is found)."""
    seen, real = [], pb.says
    pb.says = lambda *x: seen.append(real(*x)) or seen[-1]
    try:
        new, _lab, n = one(*a, **k)
    finally:
        pb.says = real
    check(n == 0 and new["units"][0]["bubble"] is None and new["units"][0]["ground"] == "art" and new["bubbles"] == [] and seen == ([why] if why else []),
          f"stays off a balloon: {what} ({seen})")


stays("a word on a tin", unit={"src": "PAINT"}, why="letters")
stays("seven letters in Latin script in one line", unit={"src": "AMAZING", "bbox": [218, 247, 316, 271]}, draw=lambda d: rows(d, [222, 252, 316, 266], n=1), box=(206, 236, 328, 282), why="sign")
stays("five letters in Latin script in two rows", unit={"src": "NO WAY", "bbox": [300, 225, 350, 295]}, draw=lambda d: rows(d, [300, 225, 350, 295], n=2), box=(284, 208, 366, 312), why="letters")
stays("three letters in Japanese", "ja", unit=dict(JA, src="おまえ"), draw=lambda d: cols(d, TEXT), why="letters")
WORD, TAG = [218, 247, 280, 271], (206, 236, 292, 282)         # a word of four or five letters in one line, and its board
word_in = lambda d: rows(d, [222, 252, 280, 266], n=1)
for word in ("立入禁止", "南町商店街", "三年2組", "桜ヶ丘駅"):
    stays(f"only kanji, in two columns ({word})", "ja", unit={"src": word, "bbox": TWO}, draw=lambda d: cols(d, TWO, n=2), box=FIT, why="sign")
for word in ("とんかつ", "うなぎのや"):
    stays(f"a short word in one line ({word})", "ja", unit={"src": word, "bbox": WORD}, draw=word_in, box=TAG, why="sign")
for word in ("コインランドリー", "ホテル中央パレス"):
    stays(f"one line without hiragana ({word})", "ja", unit={"src": word, "bbox": ONE}, draw=line, box=FLAT, why="sign")
for word in ("ラーメン五百円ギョーザ三百円", "カレーライス500円です", "ゴミすて禁止", "テナント募集中", "営業時間は十時から"):
    stays(f"an amount of money or a sign's word, in columns ({word})", "ja", unit=dict(JA, src=word), draw=lambda d: cols(d, TEXT), why="sign")
stays("four letters in one line, Korean", "ko", unit={"src": "출입금지", "bbox": WORD}, draw=word_in, box=TAG, why="sign")
stays("five letters in two lines, Chinese", "zh-hans", unit={"src": "请勿入内啊", "bbox": TWO}, draw=lambda d: cols(d, TWO, n=2), box=FIT, why="sign")
# ... and a balloon with a wavy line in the corner of a panel, paper of its colour all round it: the balloon, not the corner
for dip in (0, 60, 110):
    im = Image.new("RGB", (W, H), (240, 235, 225))
    d = ImageDraw.Draw(im)
    d.line((186, 700, 186, 184, 900, 184), fill=(20, 20, 20), width=4)
    d.polygon(((186, 350), (300, 340), (350, 372), (430, 334), (520, 368), (566, 300), (548, 184), (900, 184), (900, 700), (186, 700)), fill=(120, 150, 110), outline=(20, 20, 20))
    d.line(((200, 200), (300, 200), (306, 209), (300 + dip, 209), (306 + dip, 200), (520, 200), (520, 320), (200, 320), (200, 200)), fill=(20, 20, 20), width=4)
    rows(d, (222, 226, 500, 300))
    new, lab, n = run(im, lay_of(dict(JA, bbox=[190, 170, 530, 350])), "ja")
    check(n == 1 and near(new["bubbles"][0]["bbox"], FULL, 6) and not lab[330:].any(), f"a balloon in a panel's corner, {dip} px of its line lower: the balloon alone ({new['bubbles']})")

stays("a sign whose letters cut its board from edge to edge", "ja", unit=dict(JA, src="営業時間は十時から", bbox=[216, 206, 504, 314]), draw=lambda d: columns(d, (360,)), why="sign")
stays("a short word that asks nothing", unit={"src": "EH", "bbox": ASK}, draw=ask, box=SHORT, why="letters")
stays("a title in several colours", draw=lambda d: rows(d, TEXT, ink=((190, 30, 30), (30, 60, 190), (20, 120, 40))), why="ink")
stays("dark paper", fill=(150, 140, 120), why="paper")
stays("light letters on a dark board", fill=(40, 40, 60), draw=lambda d: rows(d, TEXT, ink=(240, 240, 240)), why="paper")
stays("yellow letters as light as their paper", fill=(200, 200, 250), draw=lambda d: rows(d, TEXT, ink=(250, 250, 100)), why="paper")
stays("a text that fills little of its box", unit={"bbox": [295, 236, 425, 285]}, draw=lambda d: rows(d, [298, 240, 422, 281], n=2), why="empty")
stays("pale letters on light paper", draw=lambda d: rows(d, TEXT, ink=(200, 195, 185)), why="ink")
stays("a sound effect", unit={"kind": "sfx"})
stays("an unsure piece", unit={"low": True})
stays("a text box a person added", unit={"hand": True})
stays("nothing read in it", unit={"src": ""})
im, d = page()
rows(d, TEXT)
check(run(im, lay_of({"bbox": list(TEXT)}))[2] == 0, "stays off a balloon: letters on the art itself")


def toned(d):
    for y in range(206, 316, 6):
        for x in range(206 + (y // 6 % 2) * 3, 516, 6):
            d.rectangle((x, y, x + 1, y + 1), fill=(20, 20, 20))
    columns(d, (360,))


def balloon_inside(d):
    d.rectangle((204, 204, 516, 316), fill=(240, 180, 150))
    for y in range(204, 316, 4):
        for x in range(204 + (y // 4 % 2) * 2, 516, 4):
            d.rectangle((x, y, x + 1, y + 1), fill=(250, 225, 200))
    d.rectangle((250, 215, 430, 290), fill=(240, 235, 225), outline=(20, 20, 20), width=3)
    for x in range(280, 420, 26):
        d.rectangle((x, 235, x + 12, 270), outline=(30, 25, 20), width=3)
    d.line((340, 202, 340, 318), fill=(20, 20, 20), width=4)


def tiled(at, step=48, line=2):
    """Speech on a tiled wall (a window's bars, a paper door), no box round it: columns of open letters, some of them on the lines."""
    im = Image.new("RGB", (W, H), (120, 150, 110))
    d = ImageDraw.Draw(im)
    d.rectangle((150, 150, 640, 540), fill=(240, 235, 225), outline=(20, 20, 20), width=4)
    for x in range(150 + step, 640, step):
        d.line((x, 150, x, 540), fill=(20, 20, 20), width=line)
    for y in range(150 + step, 540, step):
        d.line((150, y, 640, y), fill=(20, 20, 20), width=line)
    for x in at:
        for y in range(212, 340, 18):
            d.rectangle((x - 7, y, x + 7, y + 12), outline=(30, 25, 20), width=3)
    return im


for at, cut in (((276, 306), 0), ((276, 306), 2), ((262, 284, 306), 0), ((262, 284, 306), 2)):
    box = [min(at) - 9 + cut, 210 + cut, max(at) + 9 - cut, 334 - cut]
    new, _lab, n = run(tiled(at), lay_of(dict(JA, bbox=box)), "ja")
    check(n == 0, f"speech on a tiled wall, {len(at)} columns, the text box {cut} px tight: no tile is its box ({new['bubbles']})")

# ... and a long box with short words at one end of it: the whole box or none, never a piece that ends where the search did
for end in (330, 373, 420, 500):
    im, d = page()
    d.rectangle((100, 200, end, 300), fill=(240, 235, 225), outline=(20, 20, 20), width=3)
    for i, k in enumerate((3, 2, 6)):
        rows(d, (117, 218 + 24 * i, 117 + 13 * k, 232 + 24 * i), n=1)
    new, _lab, n = run(im, lay_of({"bbox": [115, 216, 192, 283], "src": "WHO IS THERE?"}))
    check(n == 0 or near(new["bubbles"][0]["bbox"], [102, 202, end - 1, 299], 4), f"a box {end - 100} px long, its words at the left end: whole or not at all ({new['bubbles']})")

stays("letters on a wall with a tone's dots", "ja", unit=dict(JA, bbox=[216, 206, 504, 314]), draw=toned)
stays("a smaller balloon on a coloured ground between lines", unit={"bbox": [216, 206, 504, 314]}, draw=balloon_inside)
im = Image.new("RGB", (W, H), (240, 235, 225))
rows(ImageDraw.Draw(im), TEXT)
check(run(im, lay_of({"bbox": list(TEXT)}))[2] == 0, "stays off a balloon: letters on open light ground, no line round them")
im, d = page()
d.rectangle((150, 150, 700, 460), fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, [310, 285, 520, 325], n=2)
check(run(im, lay_of({"bbox": [310, 285, 520, 325]}))[2] == 0, "stays off a balloon: a small text in a big light field")
im, d = page()
d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, [215, 215, 350, 300])
rows(d, [370, 215, 505, 300])
check(run(im, lay_of({"bbox": [215, 215, 350, 300]}, {"bbox": [370, 215, 505, 300]}))[2] == 0, "two pieces in one box: neither is taken")
im, d = page()
d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, TEXT)
taken = np.zeros((H, W), np.uint8)
taken[190:330, 190:300] = 1
check(run(im, lay_of({"bbox": list(TEXT)}, bubbles=[{"bbox": [190, 190, 300, 330], "score": 0.9}]), blab=taken)[2] == 0, "a box a balloon lies over is not taken again")

# ---- a map left by a run that was stopped between its two files: labels without a balloon in the layout are none
stale = np.zeros((H, W), np.uint8)
stale[:, :] = 7
lay1 = lay_of({"bbox": list(TEXT)}, bubbles=[{"bbox": [10, 10, 60, 60], "score": 0.9}])
stale[10:60, 10:60] = 1
clean = pb.own_labels(stale, lay1)
check(set(np.unique(clean)) == {0, 1} and (clean[10:60, 10:60] == 1).all() and clean.dtype == np.uint8 and stale.max() == 7,
      f"labels no balloon stands behind are cleared, the others stay ({np.unique(clean)})")
_two = np.zeros((300, 300), np.uint8)   # the cut half (3) lies along its balloon (2); another one (1) touches it at a corner, its box round both
_two[20:120, 20:280], _two[120:260, 60:200], _two[180:190, 200:290] = 2, 3, 1
check(pb.own_labels(_two, {"bubbles": [{"bbox": [55, 115, 290, 262]}, {"bbox": [20, 20, 280, 260]}]})[200, 100] == 2, "a cut half that touches two balloons goes back to the one it lies along")
check(pb.own_labels(clean, lay1) is clean and pb.own_labels(None, lay1) is None, "nothing to clear: the same map comes back")
half = clean.copy()
half[35:60, 10:60] = 2
check(np.array_equal(pb.own_labels(half, lay1), clean), "the half of a balloon such a run cut in two goes back to it")
half[60:90, 10:60] = 2
check(np.array_equal(np.unique(pb.own_labels(half, lay1)), [0, 1]) and not pb.own_labels(half, lay1)[35:90].any(), "a box that only touches a balloon does not")

# ---- a narration box at a panel's side is told to the translator as a caption, one inside the picture as speech
im, d = page()
d.rectangle(BOX, fill=(240, 235, 225), outline=(20, 20, 20), width=4)
rows(d, TEXT)
for panels, cap, what in (([[196, 100, 800, 650]], True, "at a panel's side: a caption"), ([[20, 20, 880, 680]], False, "inside the picture: speech")):
    u = run(im, dict(lay_of({"bbox": list(TEXT)}), panels=panels))[0]["units"][0]
    check(u["bubble"] == 0 and (u.get("caption") is True) == cap and translate.piece_kind(u) == ("caption" if cap else "bubble"), f"a box {what}")

# ---- a box drawn with steps, a line of text in each
STEPS = ((290, 200), (400, 196), (384, 246), (352, 246), (362, 282), (520, 288), (498, 372), (236, 366), (250, 292), (206, 292), (196, 238), (282, 232))
SAYS = {"bbox": [214, 210, 494, 354], "src": "MEN, WOMEN... AND EVERYTHING IN BETWEEN."}


def said(d):
    rows(d, (304, 210, 372, 224), n=1)
    rows(d, (214, 252, 340, 266), n=1)
    rows(d, (262, 304, 494, 354), n=2)


def drawn_box(points, gap=False, line=True, fill=(240, 235, 225)):
    im, d = page()
    if not line:
        d.rectangle((0, 0, W, H), fill=(120, 150, 110))
    d.polygon(points, fill=fill)
    if line:
        d.line(points + points[:1], fill=(20, 20, 20), width=4)
    if gap:
        d.rectangle((400, 364, 470, H), fill=fill)
    said(d)
    return im


new, lab, n = run(drawn_box(STEPS), lay_of(SAYS))
check(n == 1 and near(new["bubbles"][0]["bbox"], [199, 199, 517, 369], 5), f"a box with steps is the piece's box ({new['bubbles']})")
got = lab == 1
check(got[215, 295] and got[285, 215] and got[340, 480] and got[360, 250], "... with each of its steps")
check(not got[215, 220:270].any() and not got[215:270, 410:].any() and not got[310:, 200:232].any(), "... and nothing beside them")
check(got[250:290, 330:348].all(), "... up to the line at an inner corner")
CLOUD = [(358 + (150 + 16 * np.cos(11 * a)) * np.cos(a), 284 + (95 + 14 * np.cos(11 * a)) * np.sin(a)) for a in np.linspace(0, 2 * np.pi, 200, endpoint=False)]
for what, im in (("its line is open and the paper runs out", drawn_box(STEPS, gap=True)), ("a light patch without a line", drawn_box(STEPS, line=False)),
                 ("a cloud", drawn_box(tuple(CLOUD))), ("a dark board", drawn_box(STEPS, fill=(120, 110, 100)))):
    x = pb.stepped(np.asarray(im.convert("L")), SAYS["bbox"])
    check(x is None, f"no box with steps: {what} ({x and x[1]})")


def light(shape, words, more=()):
    im, d = page()
    d.rectangle((0, 0, W, H), fill=(120, 150, 110))
    d.rectangle(shape, fill=(250, 250, 250), outline=(20, 20, 20), width=4)
    for kind, xy in more:
        getattr(d, kind)(xy, fill=(20, 20, 20), width=4) if kind == "line" else getattr(d, kind)(xy, outline=(20, 20, 20), width=4)
    rows(d, words, n=3)
    return im


FIGURE = (("ellipse", (330, 292, 370, 332)), ("line", (350, 332, 350, 385)), ("line", (350, 350, 320, 372)), ("line", (350, 350, 380, 372)),
          ("line", (350, 385, 325, 412)), ("line", (350, 385, 375, 412)))
for what, shape, words, more in (("a light panel with a figure under its words", (200, 200, 500, 420), (260, 210, 432, 280), FIGURE),
                                 ("a light panel, its words at the top", (200, 200, 500, 420), (240, 206, 460, 270), ()),
                                 ("words across a window's bar", (200, 200, 440, 380), (230, 250, 402, 328), (("line", (320, 200, 320, 380)),))):
    x = pb.stepped(np.asarray(light(shape, words, more).convert("L")), list(words))
    check(x is None, f"no box: {what} ({x and x[1]})")
x = pb.stepped(np.asarray(light((200, 200, 440, 330), (230, 225, 402, 303)).convert("L")), [230, 225, 402, 303])
check(x is not None and near(x[1], [204, 204, 437, 327], 5), f"(the same box with its words in the middle is one: {x and x[1]})")

# ---- nothing to do: the same objects come back
im, d = page()
lay0 = lay_of({"bbox": [10, 10, 60, 40], "kind": "sfx"})
z = np.zeros((H, W), np.uint8)
r = run(im, lay0, blab=z)
check(r[0] is lay0 and r[1] is z and r[2] == 0, "a page without such a piece: untouched")
r = pb.take(lay0, None, None, "en")
check(r[0] is lay0 and r[1] is None and r[2] == 0 and pb.take(lay_of({"bbox": list(TEXT)}), np.asarray(im), None, "en")[2] == 0, "no picture or no balloon map: untouched")

print("%d/%d passed" % (passed, passed + failed))
sys.exit(1 if failed else 0)
