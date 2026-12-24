# SPDX-License-Identifier: AGPL-3.0-only
"""detect.paper_region / paper_bubbles: the closed region of plain paper around a text block the layout model gave no balloon
(Korean / English pages). Drawn test pictures only (PIL), no model. Usage: <python> tests/test_worker_paper.py"""
import contextlib
import io
import json
import os
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from transapp import langs  # noqa: E402
from transapp.worker import detect as dt  # noqa: E402

passed = failed = 0


def check(ok, msg):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL:", msg)


def page(bg=128):
    """A grey 'artwork' page with hatching (never plain paper)."""
    im = Image.new("L", (900, 700), bg)
    d = ImageDraw.Draw(im)
    for x in range(0, 900, 9):
        d.line((x, 0, x - 200, 700), fill=bg - 60, width=2)
    return im, d


def text_lines(d, box, fill=0, lines=4):
    """Fake lettering: rows of small dark blocks inside `box`."""
    x0, y0, x1, y1 = box
    rh = (y1 - y0) / lines
    for r in range(lines):
        y = y0 + r * rh + rh * 0.2
        x = x0 + 3
        while x < x1 - 12:
            d.rectangle((x, y, x + 9, y + rh * 0.55), fill=fill)
            x += 14


def region(im, box):
    return dt.paper_region(np.asarray(im), box)


# ---- a round balloon: the text box's corners poke through the outline
im, d = page()
d.ellipse((100, 100, 400, 300), fill=255, outline=0, width=4)
tb = [135, 125, 365, 275]
text_lines(d, tb)
r = region(im, tb)
check(r is not None, "round balloon found")
if r:
    m, (ox, oy), bb = r
    check(abs(bb[0] - 104) < 8 and abs(bb[2] - 396) < 8 and abs(bb[1] - 104) < 8 and abs(bb[3] - 296) < 8, f"its region = the balloon's inside ({bb})")
    full = np.zeros((700, 900), bool)
    full[oy:oy + m.shape[0], ox:ox + m.shape[1]] = m
    check(not full[98, 250] and not full[200, 98] and full[200, 250] and full[140, 250], "the outline and the artwork are outside, the letters inside")
    check(abs(full.sum() - np.pi * 146 * 96) < 0.08 * np.pi * 146 * 96, "about the ellipse's area (holes of the letters filled)")

# ---- a tight caption box
im, d = page()
d.rectangle((500, 80, 800, 200), fill=255, outline=0, width=3)
tb = [506, 86, 794, 194]
text_lines(d, tb)
r = region(im, tb)
check(r is not None and abs(r[2][0] - 503) < 6 and abs(r[2][3] - 197) < 6, f"tight caption box found ({r and r[2]})")

# ---- white letters in a black box
im, d = page()
d.rectangle((500, 300, 800, 400), fill=0, outline=255, width=3)
tb = [510, 310, 790, 390]
text_lines(d, tb, fill=255, lines=3)
check(region(im, tb) is not None, "dark box with light letters found")

# ---- lettering straight on the artwork / on an open white area: no box
im, d = page()
tb = [100, 400, 380, 520]
text_lines(d, tb)
check(region(im, tb) is None, "text on artwork: no region")
im2 = Image.new("L", (900, 700), 255)
d2 = ImageDraw.Draw(im2)
tb = [300, 300, 600, 400]
text_lines(d2, tb)
check(region(im2, tb) is None, "text on an open white page: no region (it reaches the window's edge)")

# ---- a balloon whose outline has a hairline gap still closes; a wide opening does not
im, d = page()
d.ellipse((100, 100, 400, 300), fill=255, outline=0, width=4)
d.line((250, 98, 252, 104), fill=255, width=2)
im.paste(255, (0, 0, 900, 90))   # open white above the balloon
tb = [150, 140, 350, 260]
text_lines(d, tb)
check(region(im, tb) is not None, "a hairline gap in the outline does not leak")
d.rectangle((200, 85, 300, 110), fill=255)
check(region(im, tb) is None, "a wide opening: no region")

# ---- paper_bubbles: two paragraphs of one caption box share the box; a balloon item is left alone
im, d = page()
d.rectangle((60, 60, 360, 400), fill=255, outline=0, width=3)
a, b = [70, 70, 350, 200], [70, 240, 350, 390]
text_lines(d, a)
text_lines(d, b)
d.ellipse((500, 100, 800, 300), fill=255, outline=0, width=4)
c = [540, 130, 760, 270]
text_lines(d, c)
items = [{"bbox": a, "bubble": None, "cls": "text"}, {"bbox": b, "bubble": None, "cls": "text"},
         {"bbox": c, "bubble": 0, "cls": "text"}, {"bbox": [500, 500, 700, 560], "bubble": None, "cls": "sfx"}]
found = dt.paper_bubbles(np.asarray(im), items)
check(len(found) == 1 and len(found[0]["texts"]) == 2 and found[0]["mask"].shape == (700, 900), "two paragraphs, one paper box")
check(all(t["bubble"] is None for t in items[:2]) and items[2]["bubble"] == 0, "paper_bubbles does not change the items (detect assigns)")

# ---- a line of lettering the text box missed (above it, next to the outline) belongs to the region too: no bay around it
im, d = page()
d.ellipse((100, 100, 420, 320), fill=255, outline=0, width=4)
text_lines(d, [215, 112, 305, 136], lines=1)   # the missed first line, 8 px under the outline
tb = [140, 150, 380, 290]
text_lines(d, tb)
r = region(im, tb)
check(r is not None, "balloon with a line outside the text box found")
if r:
    m, (ox, oy), bb = r
    full = np.zeros((700, 900), bool)
    full[oy:oy + m.shape[0], ox:ox + m.shape[1]] = m
    check(full[112:136, 215:305].mean() > 0.98, f"the missed line lies inside the region ({full[112:136, 215:305].mean():.2f} of it)")
    check(not full[100, 260] and abs(bb[1] - 104) < 8, "the outline above it stays outside")

# ---- joined balloons (two lobes, a text in each): one balloon per text; the caption box above stays one box
im, d = page()
d.ellipse((100, 80, 400, 280), fill=255, outline=0, width=4)
d.ellipse((240, 240, 560, 460), fill=255, outline=0, width=4)
d.ellipse((104, 84, 396, 276), fill=255)        # the outlines between the two lobes removed: one white shape
d.ellipse((244, 244, 556, 456), fill=255)
a, b = [150, 110, 350, 230], [300, 290, 500, 420]
text_lines(d, a)
text_lines(d, b)
found = dt.paper_bubbles(np.asarray(im), [{"bbox": a, "bubble": None, "cls": "text"}, {"bbox": b, "bubble": None, "cls": "text"}])
check(len(found) == 2 and all(len(f["texts"]) == 1 for f in found), f"joined balloons: two paper balloons ({len(found)})")
if len(found) == 2:
    fa = next(f for f in found if f["texts"][0]["bbox"] == a)
    fb = next(f for f in found if f["texts"][0]["bbox"] == b)
    check(not (fa["mask"] & fb["mask"]).any() and fa["mask"][170, 250] and fb["mask"][355, 400], "the two parts do not overlap; each holds its text")
    check(fa["bbox"][3] < 330 and fb["bbox"][1] > 200, f"each part's box = its lobe ({fa['bbox']}, {fb['bbox']})")

# ---- a small text in the corner of a big white panel is not a box (lettering on open paper inside a frame)
im, d = page()
d.rectangle((50, 50, 650, 650), fill=255, outline=0, width=4)
tb = [80, 80, 300, 180]
text_lines(d, tb)
r = region(im, tb)
found = dt.paper_bubbles(np.asarray(im), [{"bbox": tb, "bubble": None, "cls": "text"}])
check(found == [], f"text in a corner of a big white panel: not a box (region {'found' if r else 'none'})")

# ---- a Japanese project's look at the page language (worker/lang_look.py) counts them all the same; its layout does not
im, d = page()
tb = [90, 90, 330, 250]
d.rectangle((60, 60, 360, 280), fill=255, outline=0, width=4)
text_lines(d, tb)
sign = [500, 480, 740, 560]   # lettering on the art
text_lines(d, sign, fill=255)


class Small:
    joiner = ""

    def read(self, crops, detail=False, blocks=None):
        return [("WHERE ARE YOU GOING", {"kept": [("WHERE ARE YOU GOING", 0.95, None)]}) for _ in crops]


def first_reading(src):
    """detect() on that page with a made-up layout model and readers -> (the look's lines, the page's blocks)."""
    was = dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.lang_look.Look._reader
    with tempfile.TemporaryDirectory() as job:
        os.makedirs(os.path.join(job, "src"))
        im.convert("RGB").save(os.path.join(job, "src", "001.png"))
        with open(os.path.join(job, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"options": {"src": src, "dst": "vi"}}, f)
        dt.load_layout = lambda mdir: None
        dt.layout_items = lambda model, pic: [{"cls": "text", "score": 0.9, "bbox": list(b), "mask": None} for b in (tb, sign)]
        dt.ocr_mod.pick = lambda s, wish, mdir: "manga-ocr"
        dt.ocr_mod.load = lambda engine, mdir: lambda crops, info=None: ["\u3042\u3044\u3046"] * len(crops)
        dt.lang_look.Look._reader = lambda self, key: Small()
        os.environ["TRANSAPP_LANG_LOOK"] = '["001"]'
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                dt.detect(job, [])
        finally:
            os.environ.pop("TRANSAPP_LANG_LOOK")
            dt.load_layout, dt.layout_items, dt.ocr_mod.load, dt.ocr_mod.pick, dt.lang_look.Look._reader = was
        with open(os.path.join(job, "layout", "001.json"), encoding="utf-8") as f:
            lay = json.load(f)
    return [x["lang"] for x in map(json.loads, out.getvalue().splitlines()) if "lang" in x], lay["blocks"]


said, blocks = first_reading("ja")
check(said == [{"page": "001", "said": [["lat", "WHERE ARE YOU GOING"]]}], f"the text in the paper box is looked at, the lettering on the art is not ({said})")
check(len(blocks) == 2 and all(b["bubble"] is None for b in blocks), f"the layout of a Japanese page has the model's balloons only, as before ({[b['bubble'] for b in blocks]})")

# ---- profiles
check(langs.SOURCES["ko"].paper_boxes and langs.SOURCES["en"].paper_boxes and not langs.SOURCES["ja"].paper_boxes,
      "paper boxes for Korean / English pages; Japanese pages keep the layout model's balloons only")

print("%d/%d passed" % (passed, passed + failed))
sys.exit(1 if failed else 0)
