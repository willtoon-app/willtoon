# SPDX-License-Identifier: AGPL-3.0-only
"""The picture beside a balloon under its text's box (worker/inpaint.py, picture_beside): the gaps between a burst's spikes and the strip
below a light caption stay as drawn, they were painted in the balloon's paper; letters that grow into a balloon's edge still go.
No model is loaded: pictures drawn here, a stand-in paints."""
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
H, W, INK, SMEAR = 300, 520, (12, 10, 14), (190, 120, 60)
YY, XX = np.mgrid[0:H, 0:W]


def drawn(pic, *what):
    """`what`: (the name of an ImageDraw call, its points, its other words) one after the other -> the picture"""
    im = Image.fromarray(np.asarray(pic).astype(np.uint8))
    d = ImageDraw.Draw(im)
    for name, pts, kw in what:
        getattr(d, name)(pts, **kw)
    return np.array(im)


def words(text, x, y, size, col=INK):
    return "text", (x, y), {"text": text, "font": ImageFont.truetype(FONT, size), "fill": col}


def shape(name, pts):
    return drawn(np.zeros((H, W)), (name, pts, {"fill": 255})) > 127


def burst(cx, cy, r0, r1, n):
    a = np.arange(2 * n) * np.pi / n
    r = np.where(np.arange(2 * n) % 2, r0, r1)
    return [(float(cx + q * np.cos(t)), float(cy + 0.8 * q * np.sin(t))) for q, t in zip(r, a)]


def erased(im, box, balloon):
    """The page's own erase of one text under its box (or of several, a list of boxes), in the balloon whose map is `balloon`; the eraser model's stand-in smears."""
    def smear(c, k):
        new = c.copy()
        new[k] = SMEAR
        return new
    boxes = box if isinstance(box, list) else [box]
    tl = np.zeros((H, W), np.int32)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        tl[y0:y1, x0:x1] = i + 1
    ys, xs = np.nonzero(balloon)
    pieces = [{"id": i + 1, "bbox": list(b), "bubble": 0, "kind": "bubble"} for i, b in enumerate(boxes)]
    lay = {"w": W, "h": H, "bubbles": [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}],
           "blocks": [{**p, "vertical": False, "src": "words"} for p in pieces], "units": [{**pieces[0], "blocks": [p["id"] for p in pieces]}]}
    return ip.erase_picture(im, lay, tl, balloon.astype(np.uint8), ip.dilate(tl > 0, 2), [p["id"] for p in pieces], smear)[0]


def off(a, b, where=None, much=60):
    d = np.abs(a.astype(int) - b).sum(axis=2) > much
    return int((d if where is None else d & where).sum())


# ---- a white burst without an outline on a night sky: the sky between its spikes stays, the words go
star = burst(260, 150, 30, 46, 12)
body = shape("polygon", star)
night = np.stack([20 + XX // 40, 24 + YY // 30, 46 + XX // 20], axis=2)
bare = drawn(night, ("polygon", star, {"fill": (255, 255, 255)}))
page = drawn(bare, words("!?", 245, 131, 34))
box = (222, 116, 300, 184)
got = erased(page, box, body)
gaps = ip.dilate(body, 6) & ~body
check(off(page, bare) > 100 and gaps.sum() > 400, f"(the scene: words, and sky between the spikes under their box: {off(page, bare)}, {gaps.sum()} px)")
check(off(got, bare, body) <= 5, f"a burst on a night sky: its words are gone ({off(got, bare, body)} px left)")
check(off(got, bare, gaps) <= 25, f"... and the sky between its spikes is as drawn ({off(got, bare, gaps)} px painted over)")

# ---- the same on a ground of two colours in patches: no one colour runs on past the spikes, but none of it is the letters' colour
patches = np.where((((XX // 9) + (YY // 9)) % 2 == 0)[..., None], (226, 140, 30), (150, 70, 10))
bare = drawn(patches, ("polygon", star, {"fill": (255, 255, 255)}))
got = erased(drawn(bare, words("!?", 245, 131, 34)), box, body)
check(off(got, bare, body) <= 5 and off(got, bare, gaps) <= 25, f"a burst on a patterned ground: words gone, the ground between the spikes as drawn ({off(got, bare, body)}, {off(got, bare, gaps)} px)")

# ---- a light caption, and right below it something nearly as light: the strip between the two stays the picture's
ground = np.zeros((H, W, 3), np.uint8) + np.array([178, 92, 46], np.uint8)
card = shape("rectangle", (110, 80, 400, 150))
bare = drawn(ground, ("polygon", [(300, 151), (396, 151), (372, 165), (318, 165)], {"fill": (238, 220, 200)}))
bare[card] = np.where((((XX // 40) + (YY // 24)) % 3 == 0)[card][:, None], (238, 220, 202), (250, 232, 214))   # (its paper is not quite even: the picture shines through a little)
page = drawn(bare, words("RAIN SINCE NOON", 128, 96, 30))
asked, strayed = [], ip.strayed
ip.strayed = lambda *a: asked.append(a) or strayed(*a)
got = erased(page, (106, 76, 404, 160), card)
ip.strayed = strayed
below = (YY > 152) & (YY < 180) & (XX > 104) & (XX < 406) & (np.abs(bare - ground.astype(int)).sum(axis=2) < 30)
check(off(got, bare, card) <= 5, f"a light caption: its words are gone ({off(got, bare, card)} px left)")
check(off(got, bare, below) <= 25, f"... and nothing is added below it ({off(got, bare, below)} px painted)")
under = np.zeros((H, W), bool)
under[76:160, 106:404] = True
took = ip.paper_balloon(page, card, ip.dilate(under, 2), np.zeros((H, W), bool), True, under)
check(took is not None and (took[0] & card).sum() > 500, "(the caption is filled with its own paper)")
check(took is not None and (took[0] & below).sum() <= 25, f"... by a fill that keeps to the caption ({(took[0] & below).sum() if took else '-'} px below it; what strays is only sometimes put right later)")
pic, _out, *rest, left_alone = asked[0]
check(strayed(pic, pic, *rest, left_alone) == {1} and not strayed(pic, pic, *rest),
      "... and the strip left alone still tells that the text's box reaches over the edge (the erase by single letters is asked then, as before)")


# ---- letters that grow into the edge of a balloon, which its map leaves out: they still go
def hung(ground, line, letter, tail=None):
    """A balloon with a letter like an F on its left edge, more letters in its middle -> (page, the page without the letters, map, box)"""
    oval = (130, 60, 390, 240)
    bare = drawn(ground, ("ellipse", oval, {"fill": (255, 255, 255), **({"outline": line, "width": 4} if line else {})}))
    strokes = [("rectangle", (127, 146, 190, 151), {"fill": letter}), ("rectangle", (160, 146, 165, 170), {"fill": letter}), ("rectangle", (178, 146, 183, 164), {"fill": letter})]
    page = drawn(bare, *strokes, words("MOON", 214, 128, 40))
    ink = drawn(np.zeros((H, W)), *[(a, b, {"fill": 255}) for a, b, _ in strokes]) > 127
    balloon = shape("ellipse", (134, 64, 386, 236)) & ~ip.dilate(ink, 3)
    return page, bare, balloon, (136, 122, 340, 182), ink & shape("ellipse", (138, 68, 382, 232))


white, black = np.full((H, W, 3), 250, np.uint8), np.full((H, W, 3), 14, np.uint8)
for what, g, line in (("a drawn outline on a white page", white, (0, 0, 0)), ("no outline, on a black page", black, None)):
    page, bare, balloon, box, ink = hung(g, line, INK)
    got = erased(page, box, balloon)
    check(off(got, bare, ink) <= 12, f"{what}: a letter grown into the edge goes ({off(got, bare, ink)} of {ink.sum()} px left)")
    out = ~shape("ellipse", (125, 55, 395, 245))
    check(off(got, bare, out) <= 5, f"... and the page round the balloon stays ({off(got, bare, out)} px)")

# ---- words that hang in the top edge of a box on a night page: their colour runs on past the box, they are letters all the same
night = np.zeros((H, W, 3), np.uint8) + np.array([24, 26, 50], np.uint8)
for line, y in ((0, 60), (4, 62)):
    bare = drawn(night, ("rounded_rectangle", (120, 70, 380, 230), {"radius": 14, "fill": (255, 255, 255), **({"outline": (0, 0, 0), "width": line} if line else {})}))
    page = drawn(bare, words("bread", 210, y, 34), words("bread", 210, 100, 34))
    ink = (np.abs(page.astype(int) - bare).sum(axis=2) > 100) & (YY > 76)
    balloon = shape("rounded_rectangle", (124, 74, 376, 226)) & ~ip.dilate(ink & (YY < 98), 3)
    got, real = erased(page, (204, y + 4, 300, y + 78), balloon), ip.picture_beside
    ip.picture_beside = lambda sub, bites, *a: bites & False
    was = erased(page, (204, y + 4, 300, y + 78), balloon)
    ip.picture_beside = real
    check(off(got, bare, ink) <= off(was, bare, ink) + 4, f"words hanging in the edge of a box on a night page, a line of {line} px: as few left as without the rule ({off(got, bare, ink)}, {off(was, bare, ink)} of {ink.sum()} px)")

# ---- the rule's own questions, one by one: the balloon's white right of x = 60, the picture or the page left of it
NOTCH = (XX >= 60) & (XX - 60 <= 12 - abs(YY - 150))                        # (as wide as it is deep: a gap between two spikes)
STROKE = (XX >= 60) & (XX < 100) & (abs(YY - 150) <= 2)                     # (an arm of a letter)
NAVY, BRICK, PAGE = (24, 26, 50), (170, 80, 40), (250, 250, 250)


def beside(piece, colour, around, letters, line=0, on_map=False):
    """Is `piece`, of this colour, taken for the picture? `around`: what lies past the balloon; `letters`: the colour of those that stand
    free, or None; `line`: a drawn outline of the piece's colour so wide."""
    sub = np.full((H, W, 3), 255, np.int32)
    sub[XX < 60] = around
    sub[(XX < 60) & (XX >= 60 - line)] = colour
    sub[piece] = colour
    free = (abs(XX - 200) < 4) & (abs(YY - 150) < 14)
    if letters is not None:
        sub[free] = letters
    white = XX >= 60
    got = ip.picture_beside(sub, piece, white if on_map else white & ~piece, white & ~piece, white, free & (letters is not None))
    return bool((got & piece).any())


check(beside(NOTCH, NAVY, NAVY, INK), "a notch whose colour runs on past the balloon: the picture, also where the letters are nearly as dark")
check(not beside(NOTCH, NAVY, NAVY, NAVY), "... but not where it has the letters' own colour: a letter's foot on a night page")
check(not beside(NOTCH, NAVY, NAVY, None), "... nor where no letter stands free to compare it with: it goes as before")
check(beside(NOTCH, BRICK, PAGE, INK, 3), "a notch in another colour than the letters: the picture, also where that colour ends at once")
check(not beside(NOTCH, INK, PAGE, INK, 3), "a notch in the letters' colour that ends at the balloon's line: a letter's foot, it goes")
check(not beside(NOTCH, INK, PAGE, None, 3), "... and where no letter stands free to compare it with")
check(not beside(NOTCH, BRICK, PAGE, None, 3), "... nor is a coloured one the picture then")
check(not beside(NOTCH, INK, PAGE, INK, 8), "... and at a line 8 px thick")
check(not beside(STROKE, NAVY, NAVY, NAVY), "a stroke reaching in from a ground of its own colour: a letter")
check(not beside(STROKE, BRICK, PAGE, INK, 3), "a stroke in another colour than the other letters: a letter")
check(not beside(NOTCH, NAVY, NAVY, INK, on_map=True), "a notch the balloon's map holds: no picture beside it")

# ---- a balloon without an outline right beside a panel's edge, white gutter behind it: the bits of the drawing between the two lie under its
# rows' boxes, next to its map, closed in by white like a letter the map leaves out
OVAL, GUTTER = (130, 40, 390, 260), 383
GROUNDS = {"an orange": np.stack([226 + XX // 60, 150 + YY // 30, 70 + XX // 50], axis=2), "a dark red": np.stack([110 + XX // 60, 34 + YY // 60, 28 + XX // 70], axis=2)}
ROWS = [("MOON", 260, 72, (200, 54, 320, 77)), ("RAIN AND", 260, 112, (160, 97, GUTTER, 117)), ("A LONG DAY", 260, 150, (146, 134, 380, 155)), ("AT HOME", 260, 190, (160, 185, GUTTER, 203))]
whole = shape("ellipse", OVAL) & (XX < GUTTER)
uneven = whole & ~((XX < 260) & ip.dilate(~whole, 5))   # (its map ends at the edge on the right and short of it on the left)
font = {"font": ImageFont.truetype(FONT, 28), "anchor": "mm"}
SPIKE = ("polygon", [(352, 74), (384, 84), (384, 89), (366, 92)])   # (a spike of the balloon up to the gutter: the drawing below it is shut in)
for name, g, spikes in [(n, g, []) for n, g in GROUNDS.items()] + [("a shut-in bit of an orange", GROUNDS["an orange"], [SPIKE])]:
    bare = drawn(g, ("rectangle", (GUTTER, 0, W, H), {"fill": (255, 255, 255)}), ("ellipse", OVAL, {"fill": (255, 255, 255)}), *[(*p, {"fill": (255, 255, 255)}) for p in spikes])
    page = drawn(bare, *[("text", (x, y), {"text": t, "fill": INK, **font}) for t, x, y, _b in ROWS])
    its = uneven | np.logical_or.reduce([shape(*p) & (XX < GUTTER) for p in spikes] + [uneven])
    got = erased(page, [b for *_x, b in ROWS], its)
    tell, ip.drawing_past = ip.drawing_past, lambda *a: None
    plain = erased(page, [b for *_x, b in ROWS], its)   # (the same erase, the drawing not told from a letter)
    ip.drawing_past = tell
    picture = np.abs(bare - g.astype(int)).sum(axis=2) < 30
    under = np.zeros((H, W), bool)
    for *_x, (x0, y0, x1, y1) in ROWS:
        under[y0:y1, x0:x1] = True
    check((picture & under).sum() > 60, f"(the scene: {(picture & under).sum()} px of the drawing under the rows' boxes)")
    other = (got != plain).any(axis=2)
    check(other.any() and (got[other] == page[other]).all(), f"... only px put back as drawn tell it from the erase without that ({other.sum()} px)")
    check(off(got, bare, picture) <= 25, f"{name} ground between a balloon and its panel's edge is as drawn ({off(got, bare, picture)} px painted over)")

# ---- what tells that drawing from a letter the map leaves out (drawing_past), one question at a time: white left of x = 300, the map left of x = 290,
# the text's box up to x = 330
def past(colour, letters=INK, as_far_as=400, touching=False, second=None, onto=0, speck=None):
    """A strip of `colour` from x = 300 to `as_far_as` beside a balloon whose letters are `letters`; `touching`: a stroke in the letters' colour stands on it;
    `second`: fewer letters in a second colour stand free there, too;
    `onto`: the strip begins that many px further left, under the map's rim;
    `speck`: a bit of 3 x 3 px in the letters' colour, from this x on
    -> None, or (px of the strip under the box that stay as drawn, px of the stroke that do)"""
    sub = np.full((H, W, 3), 255, np.int32)
    strip = (XX >= 300) & (XX < as_far_as) & (abs(YY - 150) < 12)
    stroke = (XX >= 306) & (XX < 312) & (abs(YY - 150) < 12) & touching
    free = (abs(XX - 200) < 4) & (abs(YY - 150) < 14)
    sub[strip], sub[stroke] = colour, INK
    if letters is not None:
        sub[free] = letters
    if second is not None:
        also = (abs(XX - 240) < 3) & (abs(YY - 150) < 5)
        sub[also], free = second, free | also
    if speck is not None:
        stroke = (XX >= speck) & (XX < speck + 3) & (abs(YY - 150) < 2)
        sub[stroke] = INK
    if onto:
        rim = (XX >= 290 - onto) & (XX < 300) & (abs(YY - 150) < 12)
        sub[rim], free, strip = colour, free | rim & (XX < 290), strip | rim & (XX >= 290)
    under = XX < 330
    got = ip.drawing_past(sub, strip & under, sub.sum(axis=2) < 600, free & (letters is not None), np.array([255, 255, 255]), under, 14)
    return got if got is None else (int((got & strip & under & ~stroke).sum()), int((got & stroke).sum()))


NEAR_INK = tuple(v + 8 for v in INK)
check(past(BRICK) == (30 * 23, 0), f"a strip in another colour that goes on past the box: the drawing, all of it ({past(BRICK)})")
check(past(BRICK, as_far_as=330) is None, "... one that ends under the box may be a word in a colour of its own: it goes as before")
check(past(BRICK, as_far_as=340) is None, "... also where the box cuts a bit of it off")
check(past(INK) is None and past(NEAR_INK) is None, "ink in the letters' colour, or nearly (an old print's is uneven): a letter, wherever it goes on to")
check(past(INK, letters=(105, 105, 110)) is None, "paler letters of the same ink, thin ones on a soft page: a letter, too")
check((past(BRICK, letters=(105, 105, 110)) or (0, 0))[0] > 27 * 21, "... a drawing in another ink beside such letters is still the drawing (but for its rim)")
check(past(INK, letters=BRICK, second=INK) is None, "a few of the free letters have its colour, most have another: a letter, too")
check(past((120, 170, 220), letters=BRICK, second=INK) == (30 * 23, 0), "free letters in two colours, ink in a third one that goes on past the box: the drawing")
check(past(BRICK, speck=300)[1] == 0 and past(BRICK, speck=300)[0] >= 30 * 23 - 25, f"a small bit in the letters' colour between paper and drawing, a comma or an l: it goes, and nothing else ({past(BRICK, speck=300)})")
check(past(BRICK, speck=314) == (30 * 23 - 9, 9), f"... one within the drawing is the drawing's own ({past(BRICK, speck=314)})")
check(past(BRICK, onto=6) == (40 * 23, 0), f"bits of the drawing under the map's rim are no letters in its colour ({past(BRICK, onto=6)})")
check(past(BRICK, letters=None) is None, "no letter stands free to compare it with: nobody can tell, it goes as before")
check(past(BRICK, touching=True) == (22 * 23, 0), f"a letter that touches the drawing is told from it ({past(BRICK, touching=True)})")

# ---- ... and on the whole page: a letter off the map that touches the drawing beside the balloon goes, and so does a word in a colour of its own there
font = {"font": ImageFont.truetype(FONT, 28), "anchor": "mm"}
g = GROUNDS["an orange"]
bare = drawn(g, ("rectangle", (GUTTER, 0, W, H), {"fill": (255, 255, 255)}), ("ellipse", OVAL, {"fill": (255, 255, 255)}))
for what, colour, bar in (("in the letters' colour on the drawing", INK, (378, 98, 380, 106)), ("in the letters' colour beside it", INK, (366, 99, 371, 114)), ("in a colour of its own beside it", (176, 20, 120), (366, 99, 371, 114))):
    ink = drawn(np.zeros((H, W)), ("rectangle", bar, {"fill": 255})) > 127
    page = drawn(bare, *[("text", (x, y), {"text": t, "fill": INK, **font}) for t, x, y, _b in ROWS], ("rectangle", bar, {"fill": colour}))
    got = erased(page, [b for *_x, b in ROWS], uneven & ~ip.dilate(ink, 2))
    left = int(((np.abs(got.astype(int) - page).sum(axis=2) < 60) & ink).sum())
    check(left <= 3, f"a stroke {what}, which the map leaves out, goes ({left} of {ink.sum()} px left)")

# ---- ... and in a balloon with red rows and a black one, beside a black drawing: a black letter that touches it
RED = (200, 26, 30)
bare = drawn(np.broadcast_to(INK, (H, W, 3)), ("rectangle", (GUTTER, 0, W, H), {"fill": (255, 255, 255)}), ("ellipse", OVAL, {"fill": (255, 255, 255)}))
white = bare.sum(axis=2) > 700
for what, bar in (("a stroke", (364, 101, 381, 105)), ("a foot", (366, 112, 380, 116))):
    ink = (drawn(np.zeros((H, W)), ("rectangle", bar, {"fill": 255})) > 127) & white
    page = drawn(bare, *[("text", (x, y), {"text": t, "fill": INK if k == 2 else RED, **font}) for k, (t, x, y, _b) in enumerate(ROWS)])
    page[ink] = INK
    got = erased(page, [b for *_x, b in ROWS], uneven & ~ip.dilate(ink, 2))
    left = int(((np.abs(got.astype(int) - page).sum(axis=2) < 60) & ink).sum())
    check(left <= 3, f"red rows and a black one: {what} of a black letter that touches a black drawing goes ({left} of {ink.sum()} px left)")

# ---- ... and on a soft page (a scan, a page made smaller), where the rows are paler than a bold letter: its foot on a black drawing
ink = (drawn(np.zeros((H, W)), ("rectangle", (364, 108, 380, 116), {"fill": 255})) > 127) & white
page = drawn(bare, *[("text", (x, y), {"text": t, "fill": INK, **font}) for t, x, y, _b in ROWS])
page[ink] = INK
page = cv2.GaussianBlur(page, (0, 0), 0.8)
got = erased(page, [b for *_x, b in ROWS], uneven & ~ip.dilate(ink, 2))
left = int(((np.abs(got.astype(int) - page).sum(axis=2) < 60) & ink & (page.sum(axis=2) < 450)).sum())
check(left <= 3, f"a soft page: a bold letter's foot that touches a black drawing goes ({left} of {ink.sum()} px left)")

check.done()
