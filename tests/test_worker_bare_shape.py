# SPDX-License-Identifier: AGPL-3.0-only
"""worker/bare_shape.take: words on an even area without a drawn outline, laid straight on the picture, get that area as their balloon, also where a
panel's or the page's edge cuts it, a bridge joins it to the next one or it touches the next one; its erase is its own colour, never the eraser
model's, and the new words stand inside it. No sky, wall, face, gap between panels, outlined balloon or box of a person becomes one. Drawn test
pictures only, no model.
Usage: <python> tests/test_worker_bare_shape.py"""
import copy
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402
from transapp import art_text  # noqa: E402
from transapp.worker import inpaint as ip  # noqa: E402
from transapp.worker import paper_box  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402
try:
    from transapp.worker import bare_shape as bs  # noqa: E402
except ImportError:   # (code without this look: every balloon below stays unfound)
    class bs:   # noqa: N801
        @staticmethod
        def take(lay, _im, blab, tlab, tell=None):
            return lay, blab, tlab, 0

        @staticmethod
        def look(lay, _im, blab, tlab, _name):
            return lay, blab, tlab, 0, None

cv2.setNumThreads(1)
check = pagekit.Checker()
W, H = 760, 560
FONT = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "BalsamiqSans-Regular.ttf"), 25)
ONE = [[(20, 20), (740, 20), (740, 540), (20, 540)]]          # one panel
TWO = [[(20, 20), (372, 20), (372, 540), (20, 540)], [(388, 20), (740, 20), (740, 540), (388, 540)]]
SAID = ("I will wait", "for you here.")
asked = []            # what the eraser model was asked to paint


class StubLama:
    long_side = 1024

    def __init__(self, *_a, **_k):
        pass

    def __call__(self, img, mask):
        asked.append(int(mask.sum()))
        return np.where(mask[..., None], np.uint8(90), img)


ip.Lama = StubLama


def picture():
    """A coloured drawing as big as the page, nowhere near white."""
    y, x = np.mgrid[:H, :W].astype(np.float32)
    a = np.stack([96 + 70 * x / W, 120 + 50 * y / H, 176 - 60 * x / W], axis=2)
    a = np.round(a).astype(np.uint8)
    rng = np.random.default_rng(3)
    for _ in range(46):
        c = tuple(int(v) for v in rng.integers(40, 190, 3))
        p = tuple(int(v) for v in rng.integers(0, W, 2))
        cv2.ellipse(a, p, (int(rng.integers(14, 60)), int(rng.integers(10, 40))), int(rng.integers(0, 180)), 0, 360, c, -1, cv2.LINE_AA)
    for _ in range(26):
        p, q = (tuple(int(v) for v in rng.integers(0, W, 2)) for _ in range(2))
        cv2.line(a, p, q, tuple(int(v) for v in rng.integers(30, 120, 3)), 3, cv2.LINE_AA)
    return a


ART = picture()


def poly(points):
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [np.array(points, np.int32)], 255)
    return m


def oval(c, r, turn=0):
    m = np.zeros((H, W), np.uint8)
    cv2.ellipse(m, c, r, turn, 0, 360, 255, -1, cv2.LINE_AA)
    return m


def bar(p, q, wide):
    m = np.zeros((H, W), np.uint8)
    cv2.line(m, p, q, 255, wide, cv2.LINE_AA)
    return m


def scene(panels, areas, words, tint=(255, 255, 255), page=(255, 255, 255), art=None, after=None, boxy=0):
    """`areas`: masks laid on the panels in the colour `tint` (they end where the panels end); `words`: (middle, rows); `after`: draws on the picture
    before the words come; `boxy`: the letter mask is the words' box, this much wider at its right. -> pagekit's page with its texts off balloons, the picture without the words, the words' ink"""
    a, inside = np.full((H, W, 3), page, np.uint8), np.zeros((H, W), np.uint8)
    for p in panels:
        inside |= poly(p)
    a[inside > 0] = (ART if art is None else art)[inside > 0]
    for m in areas:
        s = np.minimum(m, inside)[..., None] / 255.0
        a = (a * (1 - s) + np.array(tint) * s + 0.5).astype(np.uint8)
    if after:
        after(a)
    im = Image.fromarray(a)
    boxes = []
    for (x, y), rows in words:
        box = None
        for i, row in enumerate(rows):
            at = x, y + 31 * (i - (len(rows) - 1) / 2)
            ImageDraw.Draw(im).text(at, row, font=FONT, fill=(14, 14, 14), anchor="mm")
            b = FONT.getbbox(row, anchor="mm")
            b = [at[0] + b[0] - 2, at[1] + b[1] - 2, at[0] + b[2] + 2, at[1] + b[3] + 2]
            box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        boxes.append([int(v) for v in box])
    with_words = np.array(im)
    ink = np.abs(with_words.astype(int) - a).sum(axis=2) > 60
    boxes = [[b[0], b[1], b[2] + boxy, b[3]] for b in boxes]
    p = pagekit.Page(W, H, "en")
    p.im = Image.fromarray(with_words)
    p.dr = ImageDraw.Draw(p.im)
    p.panels = [[min(x for x, _ in q), min(y for _, y in q), max(x for x, _ in q), max(y for _, y in q)] for q in panels]
    for b, (_, rows) in zip(boxes, words):
        i = p.caption(b, src=" ".join(rows), vertical=False)
        p.units[-1]["ground"] = "art"
        if boxy:
            continue
        p.tlab[p.tlab == i] = 0
        on = np.zeros(ink.shape, bool)
        on[b[1]:b[3], b[0]:b[2]] = True
        p.tlab[cv2.dilate((ink & on).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = i
    return p, a, ink


def layout(p):
    return {"page": "001", "w": W, "h": H, "src": "en", "panels": p.panels, "bubbles": p.bubbles, "blocks": p.blocks, "units": p.units}


def truth(m, panels=ONE):
    inside = np.zeros((H, W), np.uint8)
    for q in panels:
        inside |= poly(q)
    return np.minimum(m, inside) > 127


def found(name, p, ink, true, least=0.93, spill=0.02):
    """Every text has its balloon, in the shape `true`. -> (layout, map, letter mask)"""
    lay, tell = layout(p), {}
    held, was = copy.deepcopy(lay), (p.blab.copy(), p.tlab.copy())
    new, lab, tl, n = bs.take(lay, np.array(p.im), p.blab, p.tlab, tell)
    check(n == len(true) == len(new["bubbles"]), f"{name}: found ({n} of {len(true)}, {list(tell.values())})")
    check(lay == held and np.array_equal(p.blab, was[0]) and np.array_equal(p.tlab, was[1]), "… what it was given is unchanged")
    for i, t in enumerate(true):
        g = lab == i + 1
        both = (g & t).sum() / max(1, (g | t).sum())
        check(both >= least, f"… balloon {i + 1}: its shape is the drawn one's ({both:.3f} of both)")
        check((g & ~cv2.dilate(t.astype(np.uint8), np.ones((5, 5))).astype(bool)).sum() <= spill * t.sum(), f"… and stays off the drawing ({int((g & ~t).sum())} px past it)")
        check(not (ink & t & ~g).any(), f"… every letter on it ({int((ink & t & ~g).sum())} px off)")
        if n == len(true):
            u, b = new["units"][i], new["bubbles"][i]
            check(b.get("bare") is b.get("paper") is True and u["bubble"] == new["blocks"][i]["bubble"] == i and u["bbox"] == b["bbox"] and "ground" not in u
                  and "caption" not in u, f"… speech in a balloon of its own ({u})")
    return new, lab, tl


def none(name, p, why=None):
    tell = {}
    lay = layout(p)
    got = bs.take(lay, np.array(p.im), p.blab, p.tlab, tell)
    said = [t.get("why") for t in tell.values()]
    check(got[3] == 0 and got[0] is lay and got[1] is p.blab and got[2] is p.tlab, f"{name}: no balloon ({got[3]}, {tell})")
    if why and tell:
        check(all((s or "found") in why for s in said), f"… for its own reason ({said})")


def erased(name, p, a, new, lab, tl, soft=12):
    """The erase fills with the balloon's own colour, asks no model and leaves all else as it was (`soft`: by so much its soft rim may change)."""
    job = pagekit.new_job("bare", {"src": "en", "dst": "ko", "sfx": False})
    p.write(job, clean=False)
    Image.fromarray(lab).save(os.path.join(job, "masks", "001_bubbles.png"))
    Image.fromarray(tl.astype(np.int32), mode="I").save(os.path.join(job, "masks", "001_text.png"))
    with open(os.path.join(job, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump(new, f)
    pagekit.write_trans(job, {u["id"]: {"src": u["src"], "tr": "x"} for u in new["units"]})
    asked.clear()
    ip.inpaint(job, [])
    out = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    off = np.abs(out - a).sum(axis=2)
    check(not asked, f"{name}: the eraser model is not asked ({asked})")
    check((off > soft).sum() == 0, f"… the page is as before the words came ({int((off > soft).sum())} px differ, at most {int(off.max())})")
    with open(os.path.join(job, "clean", "001.json"), encoding="utf-8") as f:
        rep = json.load(f)["units"]
    check(not any(r.get("fault") for r in rep.values()), f"… no fault told ({rep})")
    return job


def lettered(name, job, a, new, lab, lines, dst):
    pagekit.set_options(job, {"src": "en", "dst": dst, "sfx": False})
    pagekit.write_trans(job, {u["id"]: {"src": u["src"], "tr": t} for u, t in zip(new["units"], lines)})
    ts.typeset(job, [])
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    ink, fit = np.abs(out - clean).sum(axis=2) > 60, pagekit.read_fit(job)
    check(ink.sum() > 200 and not (ink & (lab == 0)).any(), f"{name}, {dst}: every new letter inside its balloon ({int(ink.sum())} px, {int((ink & (lab == 0)).sum())} outside)")
    for i, u in enumerate(new["units"]):
        f = fit[u["id"]]
        check((ink & (lab == i + 1)).sum() > 100 and f["size"] >= 16 and not f.get("faults"), f"… at a size to read ({f['size']} px, {f.get('faults')})")


# ---- in the middle of a drawing: found, erased with its own colour, lettered inside
P1 = oval((300, 250), (150, 92))
p, a, ink = scene(ONE, [P1], [((300, 250), SAID)])
new, lab, tl = found("a white balloon without an outline", p, ink, [truth(P1)], 0.96)
job = erased("… its erase", p, a, new, lab, tl)
for dst, line in (("ja", "ここでずっと君を待っているからね。"), ("ko", "여기서 너를 계속 기다리고 있을게."), ("en", "I am going to wait here for you, my friend.")):
    lettered("… its lettering", job, a, new, lab, [line], dst)
again = bs.take(new, np.array(p.im), lab, tl)
check(len(new["bubbles"]) == 1 and again[3] == 0 and again[0] is new, "a second look changes nothing")
back = paper_box.own_labels(lab, layout(p))
again = bs.take(layout(p), np.array(p.im), back, tl)
check(lab.any() and not back.any() and again[0] == new and np.array_equal(again[1], lab) and np.array_equal(again[2], tl), "a run stopped between map and layout: the page comes out the same")

# ---- a page number, an address: they stay as printed (art_text.same), and in a balloon they would be somebody's words
for said, wide in (("6", 40), ("- 14 -", 62), ("tell.me/name", 112)):
    for at, area in (((300, 250), oval((300, 250), (wide, 34))), ((560, 506), poly([(560 - wide, 474), (560 + wide, 474), (560 + wide, 560), (560 - wide, 560)]))):
        p, a, ink = scene(ONE, [area], [(at, (said,))])
        none(f"{said!r} on a white patch", p)
        check(art_text.same(bs.take(layout(p), np.array(p.im), p.blab, p.tlab)[0]["units"][0]), "… and it stays as printed")
p, a, ink = scene(ONE, [oval((300, 250), (62, 34))], [((300, 250), ("Six!",))])
found("… a word on the same patch", p, ink, [truth(oval((300, 250), (62, 34)))], 0.9)
p, a, ink = scene(ONE, [oval((300, 250), (62, 34))], [((300, 250), ("?!",))])
check(art_text.same(layout(p)["units"][0]), "marks alone off a balloon stay as drawn")
new, _lab, _tl = found("… but on the same patch they are said: they get their balloon", p, ink, [truth(oval((300, 250), (62, 34)))], 0.9)
check(not art_text.same(new["units"][0]), "… and are lettered in it")
p, a, ink = scene(ONE, [oval((300, 250), (62, 34))], [((300, 250), ("...",))])
none("… three dots alone are too little to find one by", p, ("no letters",))

# ---- a shop's sign on a coloured board is no speech: it is lettered in the drawing's own way; a shout on the same colour is
for tint in ((250, 226, 128), (236, 120, 110)):
    board = poly([(214, 206), (386, 206), (386, 294), (214, 294)])
    p, a, ink = scene(ONE, [board], [((300, 250), ("BAKERY",))], tint=tint)
    none("a sign on a coloured board", p, ("sign",))
    p, a, ink = scene(ONE, [board], [((300, 250), ("Hurry!",))], tint=tint)
    found("… a shout on it", p, ink, [truth(board)], 0.9)
p, a, ink = scene(ONE, [board], [((300, 250), ("Supper",))])
found("… a name on a white one", p, ink, [truth(board)], 0.9)

# ---- a short word in a roomy one
P6 = oval((300, 250), (170, 110))
p, a, ink = scene(ONE, [P6], [((300, 250), ("Wait here.",))])
new, lab, tl = found("a short word in a roomy balloon", p, ink, [truth(P6)], 0.96)

# ---- in another even colour
p, a, ink = scene(ONE, [P1], [((300, 250), SAID)], tint=(250, 226, 128))
new, lab, tl = found("a yellow one", p, ink, [truth(P1)], 0.96)
erased("… its erase", p, a, new, lab, tl)

# ---- cut by the panel's edge: white on both sides of it, the balloon ends there
P2 = oval((650, 250), (145, 96))
p, a, ink = scene(ONE, [P2], [((620, 250), SAID)])
new, lab, tl = found("cut by the panel's edge", p, ink, [truth(P2)])
check(not (lab[:, 743:] > 0).any(), f"… nothing of the page's margin ({int((lab[:, 743:] > 0).sum())} px)")
job = erased("… its erase", p, a, new, lab, tl)
lettered("… its lettering", job, a, new, lab, ["ここでずっと君を待っているからね。"], "ja")
p, a, ink = scene(ONE, [P2], [((650, 250), SAID)], boxy=34)   # (its box goes past the panel's edge, and the mask is the box)
new, lab, tl = found("… with a mask that is a box over the panel's edge", p, ink, [truth(P2)])
check(not (tl[:, 743:] > 0).any() and new["blocks"][0]["bbox"][2] <= 743, f"… the mask ends with the balloon ({new['blocks'][0]['bbox']})")
erased("… its erase", p, a, new, lab, tl)
P3 = oval((120, 104), (150, 100))
p, a, ink = scene(ONE, [P3], [((130, 105), SAID)])
new, lab, tl = found("in the panel's corner", p, ink, [truth(P3)])
check(not (lab[:17] > 0).any() and not (lab[:, :17] > 0).any(), "… nothing of the page's margin")

# ---- cut by a slanted edge between two panels
SLANT = [[(20, 20), (430, 20), (330, 540), (20, 540)], [(448, 20), (740, 20), (740, 540), (348, 540)]]
P4 = np.minimum(oval((315, 260), (140, 96)), poly(SLANT[0]))
p, a, ink = scene(SLANT, [P4], [((285, 260), SAID)])
new, lab, tl = found("cut by a slanted edge", p, ink, [truth(P4, SLANT)])
erased("… its erase", p, a, new, lab, tl)

# ---- cut by the page's end
P5 = oval((90, 280), (150, 96))
p, a, ink = scene([[(0, 20), (740, 20), (740, 540), (0, 540)]], [P5], [((105, 280), SAID)])
new, lab, tl = found("cut by the page's end", p, ink, [truth(P5, [[(0, 20), (740, 20), (740, 540), (0, 540)]])])
erased("… its erase", p, a, new, lab, tl)

# ---- two joined by a thin bridge; one with a tail; two that touch
A, B = oval((190, 170), (140, 90)), oval((560, 390), (144, 90))
p, a, ink = scene(ONE, [A, B, bar((290, 230), (450, 330), 13)], [((190, 170), SAID), ((560, 390), ("Then hurry,", "it is late."))])
new, lab, tl = found("two joined by a bridge", p, ink, [truth(A), truth(B)])
erased("… their erase", p, a, new, lab, tl)
tail = poly([(300, 310), (330, 310), (390, 440)])
p, a, ink = scene(ONE, [P1, tail], [((300, 250), SAID)])
new, lab, tl = found("with a tail", p, ink, [truth(P1)])
check((lab[400:480] > 0).sum() == 0, "… its tip is no place for words")
A, B = oval((230, 200), (145, 92)), oval((440, 320), (145, 92))
p, a, ink = scene(ONE, [A, B], [((220, 194), SAID), ((452, 328), ("Then hurry,", "it is late."))])
lay, tell = layout(p), {}
new, lab, tl, n = bs.take(lay, np.array(p.im), p.blab, p.tlab, tell)
check(n == 2, f"two that touch: each has its own ({n}, {tell})")
for i, (t, o) in enumerate(((truth(A), truth(B)), (truth(B), truth(A)))):
    g, mine = lab == i + 1, p.tlab == i + 1
    check((g & ~t & ~o).sum() <= 0.03 * t.sum() and (g & t).sum() >= 0.85 * (t & ~o).sum() and (mine & ink & ~g).sum() == 0,
          f"… balloon {i + 1}: its part, with all its letters ({(g & t).sum() / max(1, (t & ~o).sum()):.2f}, {int((mine & ink & ~g).sum())} px of letters off it)")
erased("… their erase", p, a, new, lab, tl)

# ---- where panels meet: the upper panels' edges end at their corners and cut no balloon of the panel below; a panel's own edge that is wholly under
# the balloon runs from the panel on its left to the one on its right
ROWS = [[(20, 20), (300, 20), (250, 230), (20, 230)], [(316, 20), (740, 20), (740, 230), (266, 230)], [(20, 250), (740, 250), (740, 540), (20, 540)]]
P7 = np.minimum(oval((258, 316), (140, 90)), poly(ROWS[2]))
p, a, ink = scene(ROWS, [P7], [((258, 325), SAID)])
new, lab, tl = found("under the corner of two panels", p, ink, [truth(P7, ROWS)])
erased("… its erase", p, a, new, lab, tl)
COLS = [[(x, 20), (y, 20), (y, 540), (x, 540)] for x, y in ((20, 240), (256, 504), (520, 740))]
P8 = np.minimum(oval((380, 66), (190, 92)), poly(COLS[1]))
p, a, ink = scene(COLS, [P8], [((380, 80), SAID)])
new, lab, tl = found("over a panel's whole upper edge", p, ink, [truth(P8, COLS)])
erased("… its erase", p, a, new, lab, tl)

# ---- a flat-bottomed one over the panel's corner: its own straight rim is no panel's edge, it ends where the panel does on both sides
for name, turn in (("upper left", False), ("lower right", True)):
    flat = np.maximum(poly([(0, 0), (215, 0), (215, 132), (0, 132)]), oval((215, 12), (115, 120)))
    flat = flat[::-1, ::-1].copy() if turn else flat
    p, a, ink = scene(ONE, [flat], [((588, 484) if turn else (172, 76), SAID)])
    new, lab, tl = found(f"a flat-bottomed one over the panel's {name} corner", p, ink, [truth(flat)], 0.96, spill=0.002)
    erased("… its erase", p, a, new, lab, tl)

# ---- letters on the panel's edge and past it, the box short of them
p, a, ink = scene(ONE, [P2], [((682, 250), ("Wait for me,", "right here..."))], boxy=-9)
lay = layout(p)
new, lab, tl, n = bs.take(lay, np.array(p.im), p.blab, p.tlab)
check(n == 1 and ink[:, 742:].any() and not (ink & (lab == 0)).any() and not (ink & (tl == 0)).any(),
      f"dots past the panel's edge: the balloon and the letter mask have them ({n}, {int(ink[:, 742:].sum())} px past it, {int((ink & (lab == 0)).sum())}, {int((ink & (tl == 0)).sum())} missing)")
erased("… its erase", p, a, new, lab, tl)

# ---- two texts whose boxes overlap, the masks are the boxes: no letter is left between them
A, B = oval((220, 194), (130, 78)), oval((372, 262), (130, 78))
p, a, ink = scene(ONE, [A, B], [((216, 190), SAID), ((338, 245), ("Then hurry,", "it is late."))], boxy=1)
b, c = (k["bbox"] for k in p.blocks)
check(b[2] > c[0] and b[3] > c[1], f"(the two boxes overlap: {b}, {c})")
new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
check(n == 2 and not (ink & (tl == 0)).any(), f"two texts whose boxes overlap: every letter is in one mask ({n}, {int((ink & (tl == 0)).sum())} px missing)")
erased("… their erase", p, a, new, lab, tl)


def rows_of(words):
    """The ink of each text by itself."""
    return [scene(ONE, [], [w])[2] for w in words]


def split(name, p, words, true):
    """Every text found, each letter in its own text's mask and balloon, all balloons together the drawn shape."""
    tell = {}
    new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab, tell)
    both = ((lab > 0) & true).sum() / max(1, ((lab > 0) | true).sum())
    check(n == len(words) and both >= 0.93, f"{name}: every text has its balloon ({n} of {len(words)}, {both:.3f} of the drawn shape, {list(tell.values())})")
    for i, own in enumerate(rows_of(words)):
        own = own & true
        check(n == len(words) and (own & (tl != i + 1)).sum() <= 0.004 * own.sum() and (own & (lab != i + 1)).sum() <= 0.004 * own.sum(),
              f"… text {i + 1}: its letters are its own ({int((own & (tl != i + 1)).sum())} px in another's mask, {int((own & (lab != i + 1)).sum())} in another's balloon)")
    return new, lab, tl


# ---- three that touch in a row: the middle one has little edge of its own
A, B, C = oval((150, 130), (124, 78)), oval((330, 236), (124, 78)), oval((520, 340), (124, 78))
WORDS = [((140, 122), SAID), ((332, 236), ("Then hurry,", "it is late.")), ((532, 348), ("No, not yet.", "Sit down."))]
p, a, ink = scene(ONE, [A, B, C], WORDS)
new, lab, tl = split("three that touch", p, WORDS, truth(A) | truth(B) | truth(C))
erased("… their erase", p, a, new, lab, tl)

# ---- two texts in one balloon that the panel's upper edge cuts
P9 = oval((330, 96), (190, 150))
WORDS = [((330, 84), ("Here they come,", "all the way from", "the old harbour:")), ((330, 190), ("Captain Orlo!",))]
p, a, ink = scene(ONE, [P9], WORDS)
new, lab, tl = split("two texts in one balloon", p, WORDS, truth(P9))
erased("… its erase", p, a, new, lab, tl)


# ---- rows of ONE text that the finder gave one by one, in a balloon that touches the next one: one line in the whole balloon, the next one keeps its own
UP, LOW = oval((250, 170), (150, 88)), oval((430, 330), (150, 88))
ROW1, ROW2, ROW3 = ((250, 140), ("I will wait",)), ((250, 171), ("for you here",)), ((250, 202), ("until noon.",))
NEXT = (430, 330), ("Then hurry,", "it is late.")


def pieces(words, thick=None, areas=(UP, LOW)):
    """take on these words -> (its four, the page, the picture without the words, [(source, balloon, blocks)]). `thick`: this text's strokes are drawn twice as thick."""
    p, a, _ink = scene(ONE, areas, words)
    if thick is not None:
        im, (x0, y0, x1, y1) = np.array(p.im), p.blocks[thick]["bbox"]
        im[y0:y1, x0:x1] = cv2.erode(im[y0:y1, x0:x1], np.ones((3, 3), np.uint8))
        p.im = Image.fromarray(im)
    lay = layout(p)
    held = copy.deepcopy(lay), p.blab.copy(), p.tlab.copy()
    got = bs.take(lay, np.array(p.im), p.blab, p.tlab)
    check(lay == held[0] and np.array_equal(p.blab, held[1]) and np.array_equal(p.tlab, held[2]), "(what it was given is unchanged)")
    return got, p, a, [(u["src"], u["bubble"], u["blocks"]) for u in got[0]["units"]]


for words, first in (([ROW1, ROW2, ROW3, NEXT], 3), ([ROW1, ROW2, ((250, 202), ("Ann comes.",)), NEXT], 3), ([ROW1, ROW2, NEXT], 2), ([ROW2, NEXT, ROW1], 2)):
    (new, lab, tl, n), p, a, got = pieces(words)
    if first == 2 and words[0] is ROW2:
        want = [("Then hurry, it is late.", 0, [2]), ("I will wait for you here", 1, [3, 1])]
    else:
        want = [(" ".join(" ".join(w[1]) for w in words[:first]), 0, list(range(1, first + 1))), ("Then hurry, it is late.", 1, [first + 1])]
    check(got == want and n == len(new["bubbles"]) == lab.max() == 2, f"{first} rows of one text given one by one: one line in one balloon, the next one its own ({got}, {n})")
    if n == 2:
        k = want.index(next(w for w in want if w[0].startswith("I will")))
        g, t = lab == k + 1, truth(UP) & ~truth(LOW)
        check((g & t).sum() >= 0.93 * t.sum() and new["bubbles"][k]["bbox"] == next(u for u in new["units"] if u["bubble"] == k)["bbox"], f"... all of the balloon is its place ({(g & t).sum() / t.sum():.3f})")
        check(all(new["blocks"][b - 1]["bubble"] == u["bubble"] and (tl == b).any() and set(np.unique(lab[tl == b])) == {u["bubble"] + 1} for u in new["units"] for b in u["blocks"]), "... each row's letters are still its own, on that balloon")
        erased("... their erase", p, a, new, lab, tl)
# the finder's boxes lie too far down: the upper text's reaches over row one of the balloon below, row one's over row two. Each row keeps its letters,
# they are one line in the whole balloon; but the same words read twice (or too few to tell) stand in it once
ABOVE = (250, 170), ("Then hurry,", "it is late.")
for what, one, two, again, want in (("two rows of one text", ("I will wait",), ("for you here",), None, [([2, 3], 0)]),
                                    ("its second row read twice, a little differently", ("I will wait", "for you here"), ("for you here",), "for yuu hene", [([2], 0), ([3], None)]),
                                    ("two words too short to tell", ("Oho!",), ("Aha!",), "Aha", [([2], 0), ([3], None)])):
    p, a, _ink = scene(ONE, (UP, LOW), [ABOVE, ((430, 330 if len(one) > 1 else 315), one), ((430, 346), two)])
    if again:
        p.blocks[2]["src"] = p.units[2]["src"] = again
    b, c = p.blocks[1]["bbox"], p.blocks[2]["bbox"]
    p.blocks[0]["bbox"] = p.units[0]["bbox"] = [180, 138, 460, 326]
    p.blocks[1]["bbox"] = p.units[1]["bbox"] = [min(b[0], c[0]) - 6, b[1] - 2, max(b[2], c[2]) + 6, c[3] + 2]
    p.blocks.insert(0, {"id": 4, "kind": "sfx", "bbox": [620, 60, 740, 110], "score": 0.9, "bubble": None, "vertical": False, "src": "CLAP CLAP"})   # (a sound word, first in the list)
    p.units.append({"id": 4, "blocks": [4], "bubble": None, "kind": "sfx", "bbox": [620, 60, 740, 110], "src": "CLAP CLAP", "vertical": False, "low": False})
    new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
    got = [(u["blocks"], u["bubble"]) for u in new["units"] if not {1, 4} & set(u["blocks"])]
    check(got == want, f"boxes that lie too far down, {what} ({got})")
    if not again and got == want:
        g, t = lab == 1, truth(LOW) & ~truth(UP)
        check((g & t).sum() >= 0.93 * t.sum() and all((tl == k).any() for k in (2, 3)), f"... all of the balloon is its place, each row has its letters ({(g & t).sum() / t.sum():.3f})")
        erased("... their erase", p, a, new, lab, tl)
for what, words, thick in (("the upper one is a whole sentence", [((250, 140), ("I will wait!",)), ROW2, NEXT], None), ("the lower one is lettered much thicker, a shout", [ROW1, ROW2, NEXT], 1),
                           ("far apart", [((250, 128), ("I will wait",)), ((250, 205), ("for you here",)), NEXT], None),
                           ("two rows each", [((250, 140), ("I will wait", "for you here")), ((250, 202), ("until the bell", "rings again")), NEXT], None),
                           ("side by side", [((180, 172), ("I will",)), ((318, 184), ("for you",)), NEXT], None),
                           ("rows of a list with labels", [((250, 140), ("Story: Ann Lee",)), ((250, 171), ("Art: Ben Poe",)), NEXT], None),
                           ("rows of a list with marks", [((250, 140), ("- two eggs",)), ((250, 171), ("- a lemon",)), NEXT], None),
                           ("rows of a list with numbers", [((250, 140), ("1. wash the pan",)), ((250, 171), ("2. dry the pan",)), NEXT], None),
                           ("a title and the line under it", [((250, 140), ("Chapter Three",)), ((250, 171), ("The Long Way",)), NEXT], None)):
    (new, lab, _tl, n), p, a, got = pieces(words, thick)
    check(n == len(new["bubbles"]) == lab.max() and [g[2] for g in got] == [[1], [2], [3]], f"two texts in one balloon, {what}: two lines ({got}, {n})")


check([bs._own_row(a, b, "en") for a, b in (("I think that", "I am late"), ("at half past", "8:30 in the morning"), ("it weighs", "1.5 kilos"), ("come back", "at 8:30 then"), ("\u305d\u308c\u306f", "\u30fb\u30fb\u30fb\u3060\u304b\u3089"), ("I WILL WAIT", "FOR YOU HERE"), ("\ub098\ub294 \uc5ec\uae30\uc11c", "\uae30\ub2e4\ub9b4\uac8c"))] == [False] * 7
      and not bs._own_row("Ich gebe euch eine", "Lektion darin", "de") and all(bs._own_row(a, b, "en") for a, b in (("\uae00: \ud558\ub098", "\uadf8\ub9bc: \ub458"), ("\u2460 egg", "\u2461 lemon"), ("(1) egg", "(2) lemon"), ("Story by Ann", "Art by Ben"))), "what begins a row of its own, and what only looks like it")


def box(p, i, b):
    """Text i's box as the reader gives it, its mask the whole box."""
    p.blocks[i]["bbox"], p.units[i]["bbox"] = list(b), list(b)
    p.tlab[p.tlab == i + 1] = 0
    z = p.tlab[b[1]:b[3], b[0]:b[2]]
    z[z == 0] = i + 1


# ---- the lower text's box holds the upper one's last line: the line goes whole to the text it stands with
p, a, ink = scene(ONE, [P9], WORDS)
b, c = p.blocks[0]["bbox"], p.blocks[1]["bbox"]
box(p, 1, [c[0], b[3] - 44, c[2], c[3]])   # (its middle letters lie deeper in the lower box, whose mask has them)
p.tlab[b[3] - 44:c[3], c[0]:c[2]] = 2
new, lab, tl = split("a line in two boxes", p, WORDS, truth(P9))
erased("… its erase", p, a, new, lab, tl)

# ---- the upper text's box holds the lower one whole: the lower one keeps its only line
p, a, ink = scene(ONE, [P9], WORDS)
box(p, 0, [b[0], b[1], b[2], c[3] + 3])
box(p, 1, c)
p.tlab[c[1]:c[3], c[0]:c[2]] = 2
new, lab, tl = split("a text whose only line another box holds too", p, WORDS, truth(P9))
erased("… its erase", p, a, new, lab, tl)

# ---- one balloon read as four pieces, a line each, every box a little low, so that it begins in the line above: each piece keeps its own line,
# and where the four are rows of one text, they are one text with all four lines
WIDER = oval((380, 280), (230, 108))
for texts in (("My bread is done.", "I will bring you some.", "A slice or two, no more.", "None of it is soggy."), ("When my bread is", "done, I will bring you", "a slice or two, and none", "of it is soggy.")):
    FOUR = [((380, 280 + 31 * (i - 1.5)), (row,)) for i, row in enumerate(texts)]
    p, a, ink = scene(ONE, [WIDER], FOUR)
    for i, (up, down) in enumerate(((10, 29), (13, 36), (6, 46), (3, 34))):
        x0, _, x1, _ = p.blocks[i]["bbox"]
        y = FOUR[i][0][1]
        box(p, i, [x0, int(y - up), x1, int(y + down)])
    if texts[0].endswith("."):
        new, lab, tl = split("four pieces of one balloon", p, FOUR, truth(WIDER))
    else:
        new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
        got, both = new["units"], ((lab == 1) & truth(WIDER)).sum() / ((lab > 0) | truth(WIDER)).sum()
        check(n == 1 and len(got) == 1 and got[0]["src"].split() == " ".join(texts).split() and got[0]["blocks"] == [1, 2, 3, 4] and both >= 0.93
              and not (ink & (lab != 1)).any() and not (ink & (tl == 0)).any(),
              f"four rows of one text: one line in the whole balloon, its letters are all there ({n}, {both:.3f}, {[(u['src'], u['blocks']) for u in got]})")
    erased("… its erase", p, a, new, lab, tl)
LAST = [((380, 250), ("How nice of you to", "be here with us again.")), ((380, 306), ("Ma - ri - an - ne !",))]
p, a, ink = scene(ONE, [WIDER], LAST)
b, c = p.blocks[0]["bbox"], p.blocks[1]["bbox"]
box(p, 0, [b[0], b[1], b[2], c[1] + 25])
box(p, 1, [c[0], c[1] + 6, c[2], c[1] + 38])
split("a last word, its box low, most of it in the box above", p, LAST, truth(WIDER))
UNDER = [((300, 250), SAID), ((300, 352), ("Meanwhile, elsewhere",))]
p, a, ink = scene(ONE, [oval((300, 250), (150, 70))], UNDER)
b, c = p.blocks[0]["bbox"], p.blocks[1]["bbox"]
box(p, 1, [c[0], b[3] - 17, c[2], c[3]])
new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
own = rows_of(UNDER)[0]
check(n == 1 and new["units"][1]["bubble"] is None and not (own & (tl != 1)).any() and not (own & (lab != 1)).any(),
      f"a text under a balloon, its box begins in the last line there: the line stays the balloon's ({n}, {int((own & (tl != 1)).sum())} px)")

# ---- a line's last letters outside every box: they go with their line, though the other text's letters are as near
WORDS = [((330, 96), ("Here they come,", "all the way from there!")), ((330, 142), ("My old Captain Orlo!!!",))]
p, a, ink = scene(ONE, [P9], WORDS)
b, c = p.blocks[0]["bbox"], p.blocks[1]["bbox"]
box(p, 1, [c[0], c[1], c[2] - 46, c[3]])
new, lab, tl = split("letters outside every box", p, WORDS, truth(P9))
erased("… its erase", p, a, new, lab, tl)


# ---- a sound word's wide box over the balloon's lower part takes nothing of it
def claps(a):
    im = Image.fromarray(a)
    for i in range(4):
        ImageDraw.Draw(im).text((60 + 170 * i, 372), "CLAP", font=FONT.font_variant(size=44), fill=(255, 255, 255), stroke_width=4, stroke_fill=(10, 10, 10))
    a[:] = np.array(im)


p, a, ink = scene(ONE, [P1], [((300, 250), SAID)], after=claps)
p.blocks.append({"id": 2, "kind": "sfx", "bbox": [40, 262, 720, 430], "score": 0.9, "bubble": None, "vertical": False, "src": "CLAP CLAP CLAP CLAP"})
p.units.append({"id": 2, "blocks": [2], "bubble": None, "kind": "sfx", "bbox": [40, 262, 720, 430], "src": "CLAP CLAP CLAP CLAP", "vertical": False, "low": False})
new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
g, t = lab == 1, truth(P1)
check(n == 1 and (g & t).sum() >= 0.96 * (g | t).sum() and new["units"][1] == p.units[1], f"a sound word's box over the balloon: the balloon is whole ({n}, {(g & t).sum() / max(1, (g | t).sum()):.3f})")

# ---- a poor scan: letters run together with each other and with the drawing's edge only through its fuzz, and stay letters
CARD = poly([(196, 170), (392, 170), (392, 262), (196, 262)])
TIGHT = [((294, 216), ("What was that?", "Did you hear", "that noise?!"))]


def scan(p):
    a = cv2.GaussianBlur(np.array(p.im), (0, 0), 1.5)
    a = cv2.imdecode(cv2.imencode(".jpg", a[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 38])[1], cv2.IMREAD_COLOR)[:, :, ::-1]
    p.im = Image.fromarray(a.copy())


p, a, ink = scene(ONE, [CARD], TIGHT, tint=(240, 212, 168))
scan(p)
new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
g, t = lab == 1, truth(CARD)
check(n == 1 and (g & t).sum() >= 0.9 * (g | t).sum(), f"a poor scan: the whole balloon ({n}, {(g & t).sum() / max(1, (g | t).sum()):.3f})")
check(n == 1 and (ink & (tl == 0)).sum() <= 0.005 * ink.sum() and (ink & ~g).sum() <= 0.005 * ink.sum(),
      f"… its letters all in it and in the letter mask ({int((ink & (tl == 0)).sum())}, {int((ink & ~g).sum())} of {int(ink.sum())} px missing)")

# ---- a letter's stroke that runs into the drawing's edge is erased with the others
p, a, ink = scene(ONE, [P1], [((300, 250), SAID)])
im = np.array(p.im)
cv2.line(im, (360, 230), (432, 192), (14, 14, 14), 4, cv2.LINE_AA)
stroke = (np.abs(im.astype(int) - np.array(p.im)).sum(axis=2) > 60) & truth(P1)
p.im = Image.fromarray(im)
p.tlab[cv2.dilate(stroke.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0] = 1
b = p.blocks[0]["bbox"]
b[1], b[2] = min(b[1], 190), max(b[2], 434)
p.units[0]["bbox"] = b
new, lab, tl, n = bs.take(layout(p), im, p.blab, p.tlab)
check(n == 1 and (stroke & (tl == 0)).sum() <= 0.12 * stroke.sum(), f"a stroke that runs into the edge is in the letter mask ({n}, {int((stroke & (tl == 0)).sum())} of {int(stroke.sum())} px missing)")


# ---- the drawing's own narrow tips between a burst's spikes, close beside the last letter and paler than it, are none of the balloon's
BURST = oval((300, 250), (150, 92))
for y in (226, 243, 260, 277):
    cv2.fillPoly(BURST, [np.array([(470, y - 5), (374, y - 3), (374, y + 3), (470, y + 5)], np.int32)], 0)
p, a, ink = scene(ONE, [BURST], [((302, 250), ("I will wait", "for you here!"))], art=np.full((H, W, 3), (171, 163, 137), np.uint8), boxy=34)
lay, tell = layout(p), {}
new, lab, tl, n = bs.take(lay, np.array(p.im), p.blab, p.tlab, tell)
tips = truth(P1) & ~truth(BURST) & (np.mgrid[:H, :W][1] < 400)
check(n == 1 and (lab[tips] > 0).sum() <= 0.1 * tips.sum(), f"a burst with narrow spikes: the drawing's tips are not on its balloon ({n}, {int((lab[tips] > 0).sum())} of {int(tips.sum())} px, {tell})")
erased("… its erase", p, a, new, lab, tl, soft=90)

# ---- the bit of the drawing left between two balloons at the panel's edge, white all round it and dark in a corner only, is no letter
A, B = oval((640, 200), (150, 72)), oval((640, 330), (150, 72))
brown = np.full((H, W, 3), (172, 136, 102), np.uint8)
brown[:, 733:] = (50, 30, 30)
p, a, ink = scene(ONE, [A, B], [((650, 224), SAID), ((650, 306), ("Then hurry,", "it is late."))], art=brown)
lay, tell = layout(p), {}
new, lab, tl, n = bs.take(lay, np.array(p.im), p.blab, p.tlab, tell)
bit = ~truth(A) & ~truth(B) & (np.mgrid[:H, :W][1] > 704) & (np.mgrid[:H, :W][1] < 740) & (abs(np.mgrid[:H, :W][0] - 265) < 12)
check(n == 2 and (lab[bit] > 0).sum() <= 0.1 * bit.sum(), f"a bit of the drawing between two balloons: on none of them ({n}, {int((lab[bit] > 0).sum())} of {int(bit.sum())} px, {tell})")
erased("… their erase", p, a, new, lab, tl, soft=90)

# ---- a grainy drawing about half as dark as the letters, in the words' box above the balloon: its grain is no dots of letters
green = np.clip(np.full((H, W, 3), (175, 190, 160)) + np.random.default_rng(8).normal(0, 6, (H, W, 3)), 0, 255).round().astype(np.uint8)
p, a, ink = scene(ONE, [P1], [((300, 200), SAID)], art=green)
b = p.blocks[0]["bbox"] = p.units[0]["bbox"] = [210, 163, 390, 232]
p.tlab[b[1]:b[3], b[0]:b[2]] = 1
new, lab, tl = found("on a grainy drawing, the letters' box over the rim", p, ink, [truth(P1)], 0.96, spill=0.002)
erased("… its erase", p, a, new, lab, tl, soft=90)

# ---- pale curls with dark lines under the balloon's edge, in the words' box: no letters
def curls(a):
    for i in range(5):
        cv2.circle(a, (222 + 40 * i, 316), 26, (226, 204, 160), -1, cv2.LINE_AA)
        for r in (26, 17, 8):
            cv2.circle(a, (222 + 40 * i, 316), r, (70, 48, 30), 2, cv2.LINE_AA)


p, a, ink = scene(ONE, [P1], [((300, 250), SAID)], after=curls)
b = p.blocks[0]["bbox"]
b[3] = 318
p.units[0]["bbox"] = b
p.tlab[b[1]:b[3], b[0]:b[2]] = 1
new, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
hair = np.abs(a.astype(int) - scene(ONE, [P1], [])[1]).sum(axis=2) > 60
hair = cv2.morphologyEx(hair.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0
check(n == 1 and not (ink & (tl == 0)).any() and (hair & (tl > 0)).sum() <= 0.03 * hair.sum(),
      f"curls under the balloon's edge: the letters go, the curls stay ({n}, {int((hair & (tl > 0)).sum())} of {int(hair.sum())} px of them in the mask)")

# ---- the reader's box ends short of the last letters: they go too
p, a, ink = scene(ONE, [P1], [((300, 250), SAID)])
b = p.blocks[0]["bbox"]
b[2] -= 22
p.units[0]["bbox"] = b
p.tlab[:, b[2]:] = 0
new, lab, tl = found("a box short of its last letters", p, ink, [truth(P1)], 0.96)
check(not (ink & (tl == 0)).any() and new["blocks"][0]["bbox"][2] >= b[2] + 12, f"… the letter mask has them ({int((ink & (tl == 0)).sum())} px missing, {new['blocks'][0]['bbox']})")
erased("… its erase", p, a, new, lab, tl)

# ---- a short word in a small one on a dark drawing, its letter mask the box over all of it, a long bridge going out of it: the bridge does not make it
# open paper, and the drawing's dark dabs at its rim are no letters: nothing of it is given to the eraser model
SMALL = oval((300, 250), (104, 40))


def dabs(a, r=(105.5, 41.5)):
    for t in (*range(0, 48, 12), *range(96, 360, 12)):   # (none on the bridge)
        x, y = 300 + r[0] * np.cos(np.radians(t)), 250 + r[1] * np.sin(np.radians(t))
        cv2.circle(a, (int(round(x)), int(round(y))), 1, (14, 14, 14), -1)


p, a, ink = scene(ONE, [SMALL, bar((300, 250), (520, 480), 13)], [((300, 250), ("Wait here!",))], art=(ART * 0.45).astype(np.uint8), after=dabs)
b = p.blocks[0]["bbox"] = p.units[0]["bbox"] = [194, 210, 406, 290]
p.tlab[b[1]:b[3], b[0]:b[2]] = 1
new, lab, tl = found("a small one, its mask the box", p, ink, [truth(SMALL)], 0.9)
job = erased("… its erase", p, a, new, lab, tl, soft=90)
lettered("… its lettering", job, a, new, lab, ["ここで待って！"], "ja")
p, a, ink = scene(ONE, [P1], [((300, 250), SAID)], art=(ART * 0.45).astype(np.uint8), after=lambda a: dabs(a, (151.5, 93.5)))
b = p.blocks[0]["bbox"] = p.units[0]["bbox"] = [140, 212, 384, 288]
p.tlab[b[1]:b[3], b[0]:b[2]] = 1
new, lab, tl = found("the letters' box over one side of the rim", p, ink, [truth(P1)], 0.9)
erased("… its erase", p, a, new, lab, tl, soft=90)
FAR = [[(250, 230), (740, 230), (740, 540), (250, 540)]]
SMALL = oval((330, 262), (104, 44))
p, a, ink = scene(FAR, [SMALL], [((338, 268), ("Wait here!",))], art=(ART * 0.45).astype(np.uint8))
b = p.blocks[0]["bbox"] = p.units[0]["bbox"] = [252, 232, 434, 306]
p.tlab[b[1]:b[3], b[0]:b[2]] = 1
new, lab, tl = found("a small one in a panel's corner, much white page round it", p, ink, [truth(SMALL, FAR)], 0.9)
erased("… its erase", p, a, new, lab, tl, soft=90)

# ---- the same words read twice, two pieces with one box: one of them gets the balloon, and the page's other balloon is found all the same
AWAY = oval((560, 420), (120, 70))
p, a, ink = scene(ONE, [P1, AWAY], [((300, 250), SAID), ((300, 250), SAID), ((560, 420), ("Not yet.",))])
new, lab, tl, n, wrong = bs.look(layout(p), np.array(p.im), p.blab, p.tlab, "001")
on = [u["bubble"] for u in new["units"]]
check(wrong is None and n == 2 and sum(b is None for b in on[:2]) == 1 and on[2] is not None, f"words read twice: one balloon for them, one for the other words ({n} found, {on}, {wrong})")
for name, m in (("the words read twice", P1), ("the other words", AWAY)):
    t = truth(m)
    best = max([0.0] + [float((t & (lab == k)).sum() / (t | (lab == k)).sum()) for k in range(1, int(lab.max()) + 1)])
    check(best > 0.93, f"… {name}: the balloon's own shape ({best:.3f})")

# ---- never: what is no balloon
sky = np.round(np.linspace(0, 1, H)[:, None, None] * np.array([92, 60, 20]) + np.array([150, 190, 232])).astype(np.uint8) + np.zeros((H, W, 3), np.uint8)
cv2.fillPoly(sky, [np.array([(0, 560), (0, 430), (140, 380), (300, 460), (480, 370), (760, 470), (760, 560)], np.int32)], (70, 96, 60))
none("words on a sky that grows paler", scene(ONE, [], [((380, 180), SAID)], art=sky)[0])
soft = ART.astype(np.float32)
s = cv2.GaussianBlur(oval((380, 230), (230, 130)).astype(np.float32) / 255, (0, 0), 34)[..., None]
soft = (soft * (1 - s) + 255 * s).round().astype(np.uint8)
none("words on a soft white glow", scene(ONE, [], [((380, 230), SAID)], art=soft)[0])
wall = np.full((H, W, 3), 255, np.uint8)
wall[400:] = (150, 120, 96)
cv2.rectangle(wall, (560, 150), (690, 400), (120, 80, 60), -1)
none("words on a drawn white wall", scene(ONE, [], [((250, 200), SAID)], art=wall)[0])
GAP = [[(20, 20), (740, 20), (740, 220), (20, 220)], [(20, 310), (740, 310), (740, 540), (20, 540)]]
none("words between two panels", scene(GAP, [], [((380, 265), SAID)])[0])
none("words in the page's margin", scene([[(20, 20), (740, 20), (740, 450), (20, 450)]], [], [((380, 502), SAID)])[0])


def grass(fades):
    """A grainy green oval; `fades`: at its lower right it goes over into the drawing slowly."""
    def on(a):
        grain = cv2.GaussianBlur(np.random.default_rng(8).normal(0, 1, (H, W)).astype(np.float32), (0, 0), 1.4)
        green = np.array([186, 208, 140]) + 4.8 * (grain / grain.std())[..., None]
        past = cv2.distanceTransform((P1 < 128).astype(np.uint8), cv2.DIST_L2, 5)
        y, x = np.mgrid[:H, :W]
        side = (x - 300) / 150 + (y - 250) / 92 > 1.24
        s = np.where(past == 0, 1.0, np.where(side & fades, np.maximum(0, 1 - past / 90), 0.0))[..., None]
        a[:] = np.clip(a * (1 - s) + green * s, 0, 255).astype(np.uint8)
    return on


p, a, ink = scene(ONE, [], [((300, 250), SAID)], after=grass(False))
check(bs.take(layout(p), np.array(p.im), p.blab, p.tlab)[3] == 1, "a grainy area with a clear edge all round is a balloon")
none("a grainy area that goes on into the drawing for a sixth of its rim", scene(ONE, [], [((300, 250), SAID)], after=grass(True))[0], ("open",))


def white_edge(rows, at, size, wide, down=0):
    p, _a, _ink = scene(ONE, [], [((380, 280), rows)])
    p.im = Image.new("RGB", (W, H), (255, 255, 255))
    a = np.full((H, W, 3), 255, np.uint8)
    a[poly(ONE[0]) > 0] = ART[poly(ONE[0]) > 0]
    p.im = Image.fromarray(a)
    f = FONT.font_variant(size=size)
    for i, row in enumerate(rows):
        ImageDraw.Draw(p.im).text((at[0], at[1] + 1.3 * size * i + down), row, font=f, fill=(255, 255, 255), anchor="mm", stroke_width=wide, stroke_fill=(255, 255, 255))
        ImageDraw.Draw(p.im).text((at[0], at[1] + 1.3 * size * i), row, font=f, fill=(12, 12, 12), anchor="mm")
    b = f.getbbox(rows[0], anchor="mm", stroke_width=wide)
    p.blocks[0]["bbox"] = p.units[0]["bbox"] = [int(at[0] + b[0]), int(at[1] + b[1]), int(at[0] + b[2]) + 1, int(at[1] + b[3] + 1.3 * size * (len(rows) - 1)) + 1]
    return p


for rows, size, wide in ((("Mina Lindqvist",), 26, 5), (("STOP IT",), 44, 8), (("wait for", "me here"), 30, 7)):
    none(f"letters with a white edge of their own ({rows[0]})", white_edge(rows, (380, 280), size, wide))
for rows, size, wide, down in ((("Mina Lindqvist",), 26, 6, 2), (("Mina Lindqvist",), 30, 8, 4)):
    none(f"… one that sits {down} px lower than they do ({rows[0]}, {size} px)", white_edge(rows, (380, 280), size, wide, down), "letters with an edge")


def line_round(a):
    cv2.ellipse(a, (300, 250), (150, 92), 0, 0, 360, (12, 12, 12), 4, cv2.LINE_AA)


none("a balloon with a drawn outline (the reader's to find)", scene(ONE, [P1], [((300, 250), SAID)], after=line_round)[0], ("outline",))


def face(a):
    for x in (240, 360):
        cv2.ellipse(a, (x, 212), (26, 14), 0, 0, 360, (40, 30, 30), -1, cv2.LINE_AA)
        cv2.circle(a, (x, 210), 5, (240, 240, 240), -1, cv2.LINE_AA)
    cv2.ellipse(a, (300, 312), (44, 13), 0, 0, 360, (150, 40, 50), -1, cv2.LINE_AA)


p = scene(ONE, [P1], [((300, 262), ("Wait here.",))], tint=(250, 218, 190), after=face)[0]
none("words on a face", p)


def hair(a):
    cv2.polylines(a, [np.array([(150, 175), (440, 170), (440, 385), (340, 385), (340, 270), (150, 270)], np.int32)], True, (150, 105, 90), 3, cv2.LINE_AA)


def boxes(a):
    cv2.rectangle(a, (14, 94), (616, 400), (90, 140, 200), 8)
    cv2.ellipse(a, (690, 330), (90, 190), 0, 0, 360, (120, 120, 130), -1, cv2.LINE_AA)


none("words between the lines of a drawing on white", scene([], [], [((295, 222), ("I will wait here all", "day long for you."))], after=hair)[0], "form")
none("a headline on a poster's own ground", scene([], [], [((330, 46), ("What you can always do when somebody", "follows you all the way to your home"))], page=(243, 250, 255), after=boxes)[0], "page's ground")


def ground(*spans):
    """The drawing in these heights, each with an uneven edge above and below."""
    def draw(a):
        y, x = np.mgrid[:H, :W]
        wave = 7 * np.sin(x / 41.0) + 6 * np.sin(x / 17.0)
        for y0, y1 in spans:
            m = (y >= (y0 + wave if y0 else 0)) & (y < (y1 + wave if y1 < H else H))
            a[m] = ART[m]
    return draw


WIDE = ("A long time ago, on the other side of the hill,", "there was a house in which nobody had lived.")
none("words on the page's own ground over a drawing", scene([], [], [((W // 2, 66), WIDE)], page=(250, 235, 205), after=ground((116, H)))[0], "page's ground")
none("words in the space between two drawings, from one end of the page to the other",
     scene([], [], [((W // 2, 300), WIDE)], after=ground((0, 246), (354, H)))[0], "page's ground")
p = scene(ONE, [P1], [((300, 250), SAID)], tint=(250, 218, 190))[0]
p.bubbles.append({"bbox": [150, 158, 450, 342], "score": 0.6, "drawn": True})
none("words on a shape known as a drawing", p)

p, _a, _ink = scene(ONE, [P1], [((300, 250), SAID)])
for what in ("units", "blocks"):
    q = copy.deepcopy(p.units), copy.deepcopy(p.blocks)
    getattr(p, what)[0]["hand"] = True
    none(f"a person's own box ({what})", p)
    p.units, p.blocks = q
for key, v, name in (("src", " ", "nothing read"), ("kind", "sfx", "a sound word")):
    q = copy.deepcopy(p.units)
    p.units[0][key] = v
    none(name, p)
    p.units = q
lay = layout(p)
check(bs.take(lay, None, p.blab, p.tlab)[3] == bs.take(lay, np.array(p.im), None, p.tlab)[3] == bs.take(lay, np.array(p.im), p.blab, None)[3] == 0,
      "without a picture, a map or a letter mask: nothing")
p.bubbles.append({"bbox": [150, 158, 450, 342], "score": 0.9})
p.blab[truth(P1)] = 1
none("on another piece's balloon", p)

# ---- before the finder's words come in: a balloon found here is let go where one of them takes its text's place, no other balloon is, and the numbers stay right
A, B = oval((190, 170), (140, 90)), oval((560, 390), (144, 90))
p, _a, _ink = scene(ONE, [A, B], [((190, 170), SAID), ((560, 390), ("Then hurry,", "it is late."))])
lay, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
lab, at = np.where(lab > 0, lab + 1, 0).astype(np.uint8), [b["bbox"] for b in lay["blocks"]]
lab[500:530, 100:200], lab[500:530, 300:400] = 1, 4   # (two drawn balloons found as one, before and after them)
lay = dict(lay, bubbles=[{"bbox": [100, 500, 200, 530], "score": 0.9, "pair": 3}, *lay["bubbles"], {"bbox": [300, 500, 400, 530], "score": 0.9, "pair": 0}],
           blocks=[dict(b, bubble=b["bubble"] + 1) for b in lay["blocks"]] + [{"id": 9, "kind": "text", "bbox": [110, 505, 190, 525], "bubble": 0, "src": "No."},
                                                                             {"id": 10, "kind": "text", "bbox": [310, 505, 390, 525], "bubble": 3, "src": "Yes."}],
           units=[dict(u, bubble=u["bubble"] + 1) for u in lay["units"]])
held, was = copy.deepcopy(lay), lab.copy()
again = getattr(bs, "again", lambda lay, _finds, blab: (lay, blab))
new, m = again(lay, [{"box": at[0], "text": "I will wait"}, {"box": [110, 505, 190, 525], "text": "No."}], lab)
check(n == 2 and lay == held and np.array_equal(lab, was) and [b["bubble"] for b in new["blocks"]] == [None, 1, 0, 2] and [u["bubble"] for u in new["units"]] == [None, 1],
      f"the first text's balloon is let go, the others keep theirs ({[b['bubble'] for b in new['blocks']]})")
check(new["units"][0]["bbox"] == at[0] and new["units"][1]["bbox"] == lay["units"][1]["bbox"], f"… its line has its words' box again ({new['units'][0]['bbox']}, {at[0]})")
check([b.get("pair") for b in new["bubbles"]] == [2, None, 0] and new["bubbles"][1].get("bare") is True and not m[was == 2].any() and (m[was == 3] == 2).all()
      and (m[was == 1] == 1).all() and (m[was == 4] == 3).all(), f"… on the map and by their numbers ({new['bubbles']})")
for name, finds in (("no find", []), ("a find without words", [{"box": at[0], "text": " "}]), ("one on another balloon", [{"box": [110, 505, 190, 525], "text": "No."}]),
                    ("one beside its words", [{"box": [40, 400, 160, 440], "text": "Hey!"}])):
    new, m = again(lay, finds, lab)
    check(new is lay and m is lab, f"{name}: nothing is let go")
check(again(lay, [{"box": at[0], "text": "I will wait"}], None)[0] is lay, "without a map: nothing")
odd = dict(lay, blocks=lay["blocks"] + [{"id": 11, "kind": "text", "bbox": [600, 40, 700, 80], "bubble": 9, "src": "Oh."}], bubbles=[dict(lay["bubbles"][0], pair=7), *lay["bubbles"][1:]])
new, m = again(odd, [{"box": at[0], "text": "I will wait"}, {"box": [600, 40, 700, 80], "text": "Oh."}], lab)
check([b["bubble"] for b in new["blocks"]] == [None, 1, 0, 2, 9] and "pair" not in new["bubbles"][0], "a number no balloon stands behind: no fault, it stays as it is")
# … a text the finder has no answer for: the next text's loose frame reaches into its letters' box, but it is not its new reading, so both keep their words
from transapp.worker import qwen_merge as qm  # noqa: E402
C, E = oval((230, 180), (130, 62)), oval((330, 330), (150, 74))
p, _a, _ink = scene(ONE, [C, E], [((230, 180), ("Now then,", "here we are.")), ((330, 330), ("You can go", "to him alone.",))])
lay, lab, tl, n = bs.take(layout(p), np.array(p.im), p.blab, p.tlab)
top, low = (b["bbox"] for b in lay["blocks"])
frame = [top[0] + 10, top[1] + 0.52 * (top[3] - top[1]), low[2] + 30, low[3] + 8]   # (loose: up to the last line of the text above)
new, m = again(lay, [{"box": frame, "text": "You can go to him alone."}], lab)
check(n == 2 and qm.overlaps(frame, top) and [b["bubble"] for b in new["blocks"]] == [0, None] and not qm.overlaps(frame, new["blocks"][0]["bbox"])
      and new["blocks"][0]["bbox"][:3] == top[:3] and new["units"][0]["bbox"] == lay["units"][0]["bbox"] and (m == (lab == 1)).all(),
      f"the next text's loose frame reaches into its box: it keeps its balloon, and a box beside that frame ({new['blocks'][0]}, {[round(v) for v in frame]})")
end, tl2, _n = qm.merge_page(new, [{"box": frame, "text": "You can go to him alone.", "score": 1.0, "kind": "text"}], np.array(p.im), m, tl, {})
check(sorted(b["src"] for b in end["blocks"]) == sorted([lay["blocks"][0]["src"], "You can go to him alone."]), f"… and its words after the merge ({[b['src'] for b in end['blocks']]})")
half = [top[0], top[1], (top[0] + 2 * top[2]) / 3, top[3]]
check([b["bubble"] for b in again(lay, [{"box": half, "text": "Now then,"}], lab)[0]["blocks"]] == [None, 0], "… a find that holds its middle is its new reading")

# ---- a look that fails leaves the page as it was found
from transapp.worker import common  # noqa: E402
p, _a, _ink = scene(ONE, [P1], [((300, 250), SAID)])
lay, im, told = layout(p), np.array(p.im), []
good = bs.look(lay, im, p.blab, p.tlab, "001")
emit, shape = common.emit, getattr(bs, "shape", None)
common.emit, bs.shape = lambda **k: told.append(k), lambda *a, **k: 1 // 0
try:
    got = bs.look(lay, im, p.blab, p.tlab, "001")
finally:
    common.emit, bs.shape = emit, shape
check(good[3:] == (1, None) and got[0] is lay and got[1] is p.blab and got[2] is p.tlab and got[3:] == (0, "ZeroDivisionError")
      and told == [{"bare_error": "ZeroDivisionError", "name": "001"}], f"a look that fails: the page as it was found, an event names the error ({got[3:]}, {told})")
check.done()
