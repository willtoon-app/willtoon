# SPDX-License-Identifier: AGPL-3.0-only
"""worker/open_side.py and its place in worker/typeset.py: a white balloon at a panel's edge whose map runs on into the gap between the panels or into
the page's margin gets its new words inside the panel; a closed balloon, one that breaks out of its panel with an outline of its own, one over two
panels, and one whose words stay inside anyway are lettered as ever, to the pixel. Made-up pages, CPU only.
Usage: <python> tests/test_worker_open_side.py"""
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import open_side  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402
from transapp import psdout  # noqa: E402

check = pagekit.Checker()
W, H, GAP = 900, 1240, 450          # the lower panel begins at GAP
LONG = "Could you tell us the way to the old mill by the river, please?"
ENDS = open_side.Page.ends
DRAWN, DRAW = [], ts.letter_h.draw   # the lines as they were lettered


class Jobs:
    """The one project of a test, as psdout asks for it."""
    def __init__(self, job):
        self.job = job

    def path(self, jid, *p):
        return os.path.join(self.job, *p)

    def read(self, jid):
        with open(os.path.join(self.job, "job.json"), encoding="utf-8") as f:
            return json.load(f)


def drawing(d, fit, *a, **k):
    DRAWN.append(list(fit["lines"]))
    return DRAW(d, fit, *a, **k)


ts.letter_h.draw = drawing


def art(p, box, seed=1):
    """A drawing: soft colours with darker strokes, up to its straight edge."""
    x0, y0, x1, y1 = box
    r = np.random.default_rng(seed)
    a = np.array(p.im)
    a[y0:y1, x0:x1] = np.clip(np.array((96, 142, 160)) + r.normal(0, 6, (y1 - y0, x1 - x0, 3)), 0, 255).astype(np.uint8)
    p.im = Image.fromarray(a)
    p.dr = pagekit.ImageDraw.Draw(p.im)
    for i in range(x0 + 10, x1 - 60, 37):
        p.dr.line((i, y0 + 20, i + 50, y1 - 12), fill=(52, 78, 96), width=3)


def page(top=60):
    p = pagekit.Page(W, H, "en")
    art(p, (50, top, 850, 420))
    art(p, (50, GAP, 850, 820), 2)
    art(p, (50, 850, 850, 1190), 3)
    return p


def oval(p, cx, cy, rx, ry, words, line=0, keep=None):
    """A white oval (`line`: with an outline so thick) with the old words `words` in the box given; `keep`: the map only there. -> its number"""
    yy, xx = np.ogrid[:H, :W]
    m = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1
    p.dr.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill="white", outline="black" if line else None, width=line)
    n = p.balloon(cx, cy, rx, ry, words, "over there now", vertical=False, glyphs=True, outline=0)
    if keep is not None:
        p.blab[m & ~keep] = 0
    return n


def new_letters(job, p):
    return (np.abs(np.asarray(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int) - np.asarray(p.erased).astype(int)).sum(axis=2) > 90)


def save(p, name):
    """The page on disk; its erased page has the ovals white again."""
    job = pagekit.new_job(name, {"src": "en", "dst": "en", "size": 1.0, "font": "en_comic"})
    pagekit.six_balloons(W=1000, H=1400, src="en", src_text="once upon a time").write(job, "002")   # (the project's normal size)
    p.write(job)
    a = np.array(p.im)
    a[p.tlab > 0] = 255
    p.erased = Image.fromarray(a)
    p.erased.save(os.path.join(job, "clean", "001.png"))
    return job


def letter(job, units, off=False, keep=None):
    pagekit.write_trans(job, units)
    open_side.Page.ends = (lambda *a: []) if off else ENDS
    if keep is not None:
        os.environ["TRANSAPP_KEEP_SIZES"] = json.dumps(keep)
    try:
        ts.typeset(job, ["001"])
    finally:
        open_side.Page.ends = ENDS
        os.environ.pop("TRANSAPP_KEEP_SIZES", None)
    with open(os.path.join(job, "out", "001.png"), "rb") as f:
        return pagekit.read_fit(job), f.read()


def as_ever(p, name, words, what):
    job = save(p, name)
    was, a = letter(job, words, off=True)
    now, b = letter(job, words)
    check(a == b and was == now, what)
    return now


# ------------------------------------------------------------------ at a panel's upper edge: the map runs into the gap
p = page()
u = oval(p, 300, 482, 210, 62, [170, 474, 420, 504])
job = save(p, "open_top")
was, _ = letter(job, {u: {"tr": LONG}}, off=True)
top = np.flatnonzero(new_letters(job, p).any(axis=1))[0]
check(top < GAP, f"(without it the first line stands over the panel's edge: {top} < {GAP})")
now, pic = letter(job, {u: {"tr": LONG}})
top = np.flatnonzero(new_letters(job, p).any(axis=1))[0]
check(top >= GAP, f"the new words stand inside the panel: {top} >= {GAP}")
check(len(now[u].get("ends") or []) == 1 and abs(now[u]["ends"][0][1] - GAP) <= 2 and now[u]["ends"][0][3] > 0.99, f"the report names where the balloon ends: {now[u].get('ends')}")
check(now[u]["size"] >= 0.75 * was[u]["size"], f"… and the letters stay large enough ({was[u]['size']} -> {now[u]['size']})")
_, again = letter(job, {u: {"tr": LONG}}, keep={"001": []})
drawn = [v for v in DRAWN if v]
layer = psdout.text_layer_data(Jobs(job), "x", "001", json.load(open(os.path.join(job, "out", "001_fit.json"), encoding="utf-8")))
check([d["text"].split("\n") for d in layer] == drawn[-1:] and layer[0]["lines_broken"], f"the Photoshop export breaks the line where the letterer broke it: {[len(v) for v in drawn[-1:]]}")
check(pic == again and pagekit.read_fit(job)[u].get("ends") == now[u]["ends"], "lettered again after an edit of another line: the same picture byte for byte, the end still named")
letter(job, {u: {"tr": LONG}}, off=True)
before = letter(job, {u: {"tr": LONG}}, off=True, keep={"001": []})
check(letter(job, {u: {"tr": LONG}}, keep={"001": []}) == before, "a page lettered before this: a line nobody changed stays where it stands")

short = {u: {"tr": "Yes."}}
as_ever(p, "open_short", short, "a short line that stays inside anyway: the picture of ever")

# ------------------------------------------------------------------ the page's margin: no edge to see near the balloon
p = page(top=20)
a = np.array(p.im)
a[:90, 20:880] = 255
p.im = Image.fromarray(a)
p.dr = pagekit.ImageDraw.Draw(p.im)
u = oval(p, 450, 50, 330, 74, [280, 30, 620, 62])
job = save(p, "open_page")
words = {u: {"tr": LONG + " We have been walking since the early morning and nobody could help us."}}
letter(job, words, off=True)
top0, old = np.flatnonzero(new_letters(job, p).any(axis=1))[0], np.flatnonzero((p.tlab > 0).any(axis=1))[0]
now, _ = letter(job, words)
top = np.flatnonzero(new_letters(job, p).any(axis=1))[0]
check(top0 < old, f"(without it the first line stands nearer to the page's end than the old words did: {top0} < {old})")
check(top >= old, f"at the page's end: no nearer to it than the old words ({top} >= {old})")

# ------------------------------------------------------------------ at the side; old words a little over the edge; up to the next panel's edge
p = pagekit.Page(W, H, "en")
art(p, (50, 60, 430, 1190))
art(p, (460, 60, 850, 1190), 2)
u = oval(p, 545, 500, 110, 120, [470, 460, 640, 500])
job = save(p, "open_side")
letter(job, {u: {"tr": "Everybody understands gardening afterwards, naturally"}})
left = np.flatnonzero(new_letters(job, p).any(axis=0))[0]
check(left >= 460, f"at a panel's side edge: the words stay on its side ({left} >= 460)")
side = open_side.Page(np.asarray(p.im))
tight = p.balloon_masks[u].copy()
tight[:, :430] = False
check([round(v[0]) for v in side.ends(tight, p.tlab == 1)] in ([460], [459], [461]), "a map that fills the gap up to the next panel's edge is open there too")

p = page()
u = oval(p, 300, 482, 210, 62, [170, 440, 420, 470])
job, old = save(p, "open_over"), np.flatnonzero((p.tlab > 0).any(axis=1))[0]
letter(job, {u: {"tr": LONG}})
top = np.flatnonzero(new_letters(job, p).any(axis=1))[0]
check(GAP - 6 <= old < GAP <= top + 6 and top >= old, f"old words that stood a little over the edge: the new ones go no further ({top} >= {old})")

# ------------------------------------------------------------------ as ever: closed, breaking out with an outline, over two panels, on a page with no margin
p = page()
u = oval(p, 300, 620, 200, 80, [170, 600, 420, 634])
now = as_ever(p, "closed", {u: {"tr": LONG}}, "a balloon inside its panel: the picture of ever")
check("ends" not in now[u], "… and nothing about an end in its report")
p = page()
u = oval(p, 300, 470, 210, 62, [170, 470, 420, 500], line=4, keep=np.ones((H, W), bool))
check(open_side.Page(np.asarray(p.im)).ends(p.balloon_masks[u], p.tlab == 1) == [], "a balloon with an outline of its own breaks out of its panel: it is closed")
as_ever(p, "outlined", {u: {"tr": LONG}}, "… the picture of ever")
p = page()
u = oval(p, 300, 440, 210, 90, [170, 470, 420, 500])
check(open_side.Page(np.asarray(p.im)).ends(p.balloon_masks[u], p.tlab == 1) == [], "a balloon over two panels and the gap between them: no end at the gap")
as_ever(p, "two_panels", {u: {"tr": LONG}}, "… the picture of ever")
p = page()   # (the next balloon's words in the mask of this one, over the edge but not at it)
u = oval(p, 300, 482, 210, 62, [170, 474, 420, 504])
p.dr.rectangle((300, 424, 312, 428), fill="black")
p.tlab[422:431, 298:315] = 1
got = open_side.Page(np.asarray(p.im)).ends(p.balloon_masks[u], p.tlab == 1)
check(len(got) == 1 and abs(got[0][1] - GAP) <= 2, f"words beyond the edge that are not this balloon's do not move it ({got})")
p = page()   # (three joined balloons: the lowest one's straight rim is no panel's edge for the one that lies over it)
p.dr.polygon([(120, 640), (560, 676), (560, 760), (120, 760)], fill="white")
u = oval(p, 330, 630, 160, 46, [220, 610, 440, 640])
check(open_side.Page(np.asarray(p.im)).ends(p.balloon_masks[u], p.tlab == 1) == [], "a joined balloon's rim is no panel's edge")
p = pagekit.Page(W, H, "en")
art(p, (0, 0, W, H))
u = oval(p, 300, 40, 210, 76, [170, 30, 420, 64])
check(open_side.Page(np.asarray(p.im)).ends(p.balloon_masks[u], p.tlab == 1) == [], "a page drawn up to its end has no margin to keep to")

# ------------------------------------------------------------------ too little room inside: rather over the edge than unreadable
p = page()
u = oval(p, 300, 466, 210, 48, [170, 462, 420, 488])
job = save(p, "too_small")
was, a = letter(job, {u: {"tr": LONG + " " + LONG}}, off=True)
now, b = letter(job, {u: {"tr": LONG + " " + LONG}})
check(a == b or now[u]["size"] >= ts.side_least(was[u]["size"], ts.readable_floor("en", W)), f"letters too small inside: as it was ({was[u]['size']} -> {now[u]['size']})")

# ------------------------------------------------------------------ the parts
m = open_side.inside([[0, 10, 0, 1]], (5, 5, 9, 20))
check(m.shape == (15, 4) and not m[:5].any() and m[5:].all(), "inside: the pixels on the balloon's side of the line")
ink = np.zeros((4, 4), bool)
ink[2, 1] = True
check(open_side.past([[0, 10, 0, 1]], ink, (0, 7)) and not open_side.past([[0, 10, 0, 1]], ink, (0, 8)) and open_side.past([[0, 10, 0, 1]], ink, (0, 8), 3)
      and not open_side.past([[0, 10, 0, 1]], None, (0, 0)) and not open_side.past([], ink, (0, 0)), "past: over the line, on it, nearer than asked, no letters, no line")
check(open_side.Page(np.asarray(p.im)).ends(np.zeros((H, W), bool), p.tlab == 1) == [], "no map: no end")

check.done()
