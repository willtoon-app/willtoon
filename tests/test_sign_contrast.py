# SPDX-License-Identifier: AGPL-3.0-only
"""Lettering on a sign stands out as the original's did (worker/contrast.py, asked by worker/art_plan.Piece.check):
- the original's own contrast is measured on the source page: dark letters on light paper and light ones on dark, dense small
  lettering, two rows, a shaded paper, pale letters inside a drawn frame; under their shapes or their whole box, also one
  lying some px too low; nothing is made up for a ground without letters;
- the label's paper went with its letters and the answer has the paper's colour (it was told so): the original's ink on an
  edge in the paper's colour; it has the ink's colour, too near the ground: the same letters with that edge;
- the review shows the changed answer, says so, and the same answer again changes nothing more, whole or as the changed fields;
- a look that stands out, one whose paper is still there, a title as pale as its original, one with its own edge or shadow: as
  the answer has it, spec and pixels;
- an original that can't be measured, a fault in the measure: the answer as it is;
- an edged lettering that does not read back is not used (this app letters the line).
Made-up pages and texts only. Usage: <python with numpy / Pillow / OpenCV> tests/test_sign_contrast.py"""
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests.art_answers import scripted, texts_of  # noqa: E402
from tests.fake_llm import Check  # noqa: E402
from transapp import line_looks  # noqa: E402
from transapp.worker import art_plan as W  # noqa: E402
from transapp.worker import contrast as C  # noqa: E402

check = Check()
PW, PH = 400, 240
INK, PAPER, GLASS = (80, 62, 48), (188, 144, 110), (160, 108, 88)    # a label's letters, its paper, the jar it sticks on
BOX = [110, 100, 290, 140]                                           # the label


def lettered(arr, lines, px, fill, center, face="serif_bold", tracking=0.0, outline=None):
    """`lines` drawn on the picture `arr` -> (the picture, where the letters are)."""
    faces = [face, "sans_bold"]
    for f in faces:
        try:
            spec, _ = line_looks.check_spec({"face": f, "weight": 3, "lines": lines, "letter_height_px": px, "center": center, "fill": C.hexed(fill),
                                             "tracking": tracking, "outline": outline}, arr.shape[1], arr.shape[0], "en", " ".join(lines))
            break
        except line_looks.Refused:
            continue
    layer, at, _ = line_looks.draw({"v": 1, "by": "model", "for": "", "t": 0, "spec": spec}, arr.shape[1], arr.shape[0], "en")
    pic = Image.fromarray(arr).convert("RGBA")
    pic.alpha_composite(layer, (int(at[0]), int(at[1])))
    out = np.array(pic.convert("RGB"))
    return out, np.abs(out.astype(int) - arr.astype(int)).max(axis=2) > 40


def box_of(where, grow=2, down=0):
    ys, xs = np.nonzero(where)
    m = np.zeros(where.shape, bool)
    m[max(0, ys.min() - grow + down):ys.max() + grow + 1 + down, max(0, xs.min() - grow):xs.max() + grow + 1] = True
    return m


def ground(colour, shade=0):
    a = np.full((PH, PW, 3), colour, np.float32)
    if shade:   # the paper darker to the right and painted unevenly
        a -= (np.linspace(0, shade, PW)[None, :, None] + 5 * np.sin(np.arange(PH) / 9.0)[:, None, None])
    return np.clip(a, 0, 255).astype(np.uint8)


def near(a, b, by):
    return a is not None and float(np.abs(np.asarray(a, float) - np.asarray(b, float)).max()) <= by


# ---------------------------------------------------------------- the original's own contrast
want = abs(float(C.lum(INK) - C.lum(PAPER)))
for name, lines, px, ink, paper, shade, face, down in (
        ("dark on light", ["OPEN ALL NIGHT"], 22, INK, PAPER, 0, "serif_bold", 0),
        ("light on dark", ["OPEN ALL NIGHT"], 22, PAPER, INK, 0, "serif_bold", 0),
        ("small and dense, dark", ["MOONLIGHT"], 13, INK, PAPER, 0, "sans_black", 0),
        ("small and dense, light", ["MOONLIGHT"], 13, PAPER, INK, 0, "sans_black", 0),
        ("two rows", ["OPEN ALL NIGHT", "EVERY DAY"], 20, INK, PAPER, 0, "serif_bold", 0),
        ("a shaded paper", ["OPEN ALL NIGHT"], 22, INK, PAPER, 45, "serif_bold", 0),
        ("a box lying 4 px too low", ["OPEN ALL NIGHT"], 20, INK, PAPER, 0, "serif_bold", 4)):
    pic, where = lettered(ground(paper, shade), lines, px, ink, [200, 120], face)
    got = {kind: C.stood(pic, m) for kind, m in (("box", box_of(where, down=down)), ("shapes", C.dilate(where, 3)))}
    ok = all(g is not None and (C.lum(g[1]) < C.lum(g[2])) == (C.lum(ink) < C.lum(paper)) and abs(g[0] - want) <= 0.25 * want + shade / 3
             for g in got.values())
    check(ok, "the original's contrast, %s: %s for %d" % (name, {k: g and round(g[0]) for k, g in got.items()}, want))
pic, where = lettered(ground((222, 232, 170)), ["MOONLIGHT FAIR"], 30, (253, 254, 232), [200, 120], "sans_bold")
cv2.rectangle(pic, (int(np.nonzero(where)[1].min()) - 12, 92), (int(np.nonzero(where)[1].max()) + 12, 148), (120, 60, 40), 3)
got = C.stood(pic, box_of(where, 14))
check(got is not None and got[0] < 45 and C.lum(got[1]) > C.lum(got[2]), "pale letters inside a dark drawn frame: theirs, not the frame's (%s)" % (got and round(got[0])))
check(C.stood(ground(PAPER, 40), box_of(where)) is None, "a ground without letters: not to be told")
rng = np.random.default_rng(3).integers(0, 256, (PH, PW, 3)).astype(np.uint8)
got = C.stood(rng, box_of(where))
check(got is None or got[0] >= 0, "noise: no fault")
check(C.stood(pic, np.zeros((PH, PW), bool)) is None, "no mask: not to be told")


# ---------------------------------------------------------------- the signs' round
def label(kept=False, jar=GLASS, ink=INK, paper=PAPER, text="MOON SOAP", px=20, reads=None):
    """A page with a jar and a label with letters; `kept`: the erased page still has the label's paper, else the jar is painted over it."""
    clean = np.full((PH, PW, 3), jar, np.uint8)
    src = clean.copy()
    src[BOX[1]:BOX[3], BOX[0]:BOX[2]] = paper
    if kept:
        clean = src.copy()
    src, where = lettered(src, [text], px, ink, [200, 120])
    pg = W.Page.__new__(W.Page)
    b = box_of(where)
    ys, xs = np.nonzero(b)
    u = {"id": 1, "bubble": None, "bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "blocks": [1], "src": text, "kind": "text"}
    pg.name, pg.W, pg.H, pg.lay = "001", PW, PH, {"w": PW, "h": PH, "blocks": [], "units": [u]}
    pg.src, pg.clean, pg.tlab, pg.blab = src, clean, b.astype(np.int32), np.zeros((PH, PW), np.uint8)
    pg.bmap, pg.units, pg.shipped, pg.caps = {}, {1: u}, True, False
    return pg


def asked(pg, short=False, **say):
    pc = W.Piece(pg, pg.units[1], "SOAP MOON", "en", short=short)
    pc.msgs = pc.first_messages()
    ans = dict(json.loads(scripted(pc.msgs, "good")), **say)
    return pc, ans, pc.check(json.dumps(ans))


def plain(pg, **say):
    """The same answer as it was used before this check."""
    had = W.Piece.clearer
    W.Piece.clearer = lambda *a: {}
    try:
        return asked(pg, **say)[2]
    finally:
        W.Piece.clearer = had


def pixels(spec):
    layer, at, _ = line_looks.draw({"v": 1, "by": "model", "for": "", "t": 0, "spec": spec}, PW, PH, "en")
    return np.array(layer), tuple(at)


def told(r):
    t = "\n".join(texts_of(r["review"][-1]))
    return t, json.loads(t[t.index("Your last answer:\n") + 18:t.index("\n\nWhat our checks found in it:")])


had = dict(W._READERS)
W._READERS["paddle-en"] = None
try:
    # the answer has the paper's colour
    pg = label()
    was = plain(pg, fill=C.hexed(PAPER))
    pc, ans, r = asked(pg, fill=C.hexed(PAPER), outline=None)
    s = r["spec"]
    check(near(C.rgb(s["fill"]), INK, 24) and s["outline"] and near(C.rgb(s["outline"]["color"]), PAPER, 24) and s["outline"]["width_px"] >= C.EDGE_MIN,
          "paper gone, letters in the paper's colour: the original's ink on an edge in the paper's colour (%s on %s)" % (s["fill"], s["outline"]))
    check(all(s[k] == was["spec"][k] for k in s if k not in ("fill", "outline")) and r["accept"], "nothing else of the look changes, and it is used")
    t, shown = told(r)
    check("Colour: your letters stood out" in t and shown["fill"] == s["fill"] and shown["outline"]["color"] == s["outline"]["color"]
          and abs(shown["outline"]["width_px"] / pc.s - s["outline"]["width_px"]) < 0.02, "the review says so and shows the answer as it was lettered")
    again = pc.check(json.dumps(shown))
    check(again["spec"] == s and "clearer" not in again["check"], "the same answer again: the same look, nothing more changed")
    again = pc.check(json.dumps(ans))
    check(again["spec"] == s, "the old colours again: changed again")
    pc, ans, r = asked(pg, True, fill=C.hexed(PAPER), outline=None)
    again = pc.check("{}")
    check(r["spec"] == s and again["spec"] == s, "a review answered with nothing to change keeps the look as it was lettered")

    # the answer has the ink's colour, and the ground is as dark
    pg = label()
    pc, ans, r = asked(pg, fill=C.hexed(INK), outline=None)
    s = r["spec"]
    check(s["fill"] == C.hexed(INK) and s["outline"] and near(C.rgb(s["outline"]["color"]), PAPER, 24) and r["accept"],
          "paper gone, letters in the ink's colour on a ground near it: the same letters with an edge in the paper's colour (%s)" % s["outline"])

    # what stays as it is, to the pixel
    white, pale = (253, 254, 232), (214, 226, 160)
    for name, pg, say in (
            ("the paper is still there", label(kept=True), dict(fill=C.hexed(INK), outline=None)),
            ("the ground is another one, but light", label(jar=(214, 206, 196)), dict(fill=C.hexed(INK), outline=None)),
            ("a title as pale as its original", label(True, ink=white, paper=pale), dict(fill=C.hexed(white), outline=None)),
            ("a little fainter than the original", label(kept=True), dict(fill="#5e4a3c", outline=None)),
            ("letters with an edge of their own", label(), dict(fill=C.hexed(PAPER), outline={"color": "#201810", "width_px": 6})),
            ("letters with a shadow of their own", label(), dict(fill=C.hexed(PAPER), shadow={"color": "#201810", "dx": 5, "dy": 5}))):
        was, r = plain(pg, **say), asked(pg, **say)[2]
        (a, at), (b, bt) = pixels(was["spec"]), pixels(r["spec"])
        check(r["spec"] == was["spec"] and at == bt and np.array_equal(a, b) and r["findings"] == was["findings"] and r["check"] == was["check"],
              "%s: as the answer has it, to the pixel" % name)

    # an original that can't be measured; a fault
    pg = label()
    pg.src = pg.clean.copy()
    r = asked(pg, fill=C.hexed(PAPER), outline=None)[2]
    check(r["spec"]["fill"] == C.hexed(PAPER) and r["spec"]["outline"] is None, "no letters to be found on the source page: the answer as it is")
    had_stood, C.stood = C.stood, lambda *a: 1 / 0
    try:
        r = asked(label(), fill=C.hexed(PAPER), outline=None)[2]
    finally:
        C.stood = had_stood
    check(r["usable"] and r["spec"]["fill"] == C.hexed(PAPER) and r["spec"]["outline"] is None, "a fault in the measure: the answer as it is")

    # the last step: this app's plain letters
    class Reader:
        def __init__(self, text):
            self.text = text

        def read(self, pics, blocks=None):
            return [self.text for _ in pics]
    for text, used in (("SOAP MOON", True), ("SQ", False)):
        W._READERS["paddle-en"] = Reader(text)
        r = asked(label(), fill=C.hexed(PAPER), outline=None)[2]
        check(r["accept"] is used, "edged letters that %s: %s" % (("read back", "used") if used else ("do not read back", "not used, this app letters the line")))
finally:
    W._READERS.clear()
    W._READERS.update(had)

check.done()
