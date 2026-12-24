# SPDX-License-Identifier: AGPL-3.0-only
"""The letterer with lines that have their own lettering (transapp/worker/agent_letters): on a made-up page,
a fresh look is drawn as it says (mode "agent", its colour, its size, its place) and the app's loop leaves that line
alone; a stale look, a look that cannot be drawn and "this app's letterer" are lettered by the app (the first two said
in the report); the faults of an own-lettered line (outside its balloon, over another own-lettered line); every lettered
line carries the source lettering's facts. Made-up lines only. Run: python tests/test_typeset_agent_looks.py"""
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp import line_looks as LL  # noqa: E402
from transapp.worker import agent_letters  # noqa: E402
from transapp.worker import letter_spec as L  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402

check = Checker()


def look(tr, lettering, W=1000, H=1400, dst="en", text=None):
    lk, _ = LL.make(lettering, W, H, dst, text if text is not None else tr, tr, by="agent", now=1)
    return lk


def red_px(im, box):
    a = np.asarray(im.convert("RGB")).astype(int)[box[1]:box[3], box[0]:box[2]]
    return int(((a[..., 0] > 150) & (a[..., 1] < 90) & (a[..., 2] < 90)).sum())


job = pagekit.new_job("agent_looks_en", {"src": "ja", "dst": "en"})
p = pagekit.six_balloons(W=1000, H=1400)
cap = p.caption([620, 1310, 900, 1360], src="あいうえお", vertical=False)
p.write(job)
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="650 640 200 100"><text x="750" y="700" font-size="34" '
       'text-anchor="middle" font-family="comic" fill="#cc0000">OKAY</text></svg>')
svg_ok = L.svg_available()[0]
units = {
    1: {"tr": "HELLO THERE", "look": look("HELLO THERE", {"spec": {"letter_height_px": 28, "lines": ["HELLO", "THERE"],
                                                                   "center": [250, 230], "fill": "#cc0000"}})},
    2: {"tr": "FINE, THANKS.", "look": look("SOMETHING ELSE", {"spec": {"letter_height_px": 28, "lines": ["SOMETHING ELSE"],
                                                                        "center": [750, 230], "fill": "#cc0000"}})},
    3: {"tr": "WHAT A DAY.", "look": look("WHAT A DAY.", "app")},
    4: {"tr": "OKAY", **({"look": look("OKAY", {"svg": SVG})} if svg_ok else {})},
    5: {"tr": "SEE YOU", "look": look("SEE YOU", {"spec": {"letter_height_px": 40, "lines": ["SEE YOU"], "center": [420, 1150],
                                                           "fill": "#cc0000"}})},
    6: {"tr": "BYE", "look": look("BYE", {"spec": {"letter_height_px": 28, "lines": ["BYE"], "center": [250, 230],
                                                   "fill": "#cc0000"}})},
    cap: {"tr": "LATER", "look": {"v": 1, "by": "agent", "for": "LATER", "t": 1, "spec": {"lines": ["LATER"], "face": "comic"}}},
}
pagekit.write_trans(job, units)
ts.typeset(job, [])
fit = pagekit.read_fit(job)
out = Image.open(os.path.join(job, "out", "001.png"))

f1 = fit[1]
check(f1.get("mode") == "agent" and f1.get("by") == "agent" and f1.get("look") == "spec" and f1.get("lines") == 2
      and abs(f1["size"] - 28) <= 2 and f1.get("dir") == "h", "an own-lettered line: mode agent, its size and lines %s" % f1)
check(red_px(out, [80, 40, 420, 420]) > 150, "… drawn in its own colour where it says (red pixels in balloon 1)")
a1 = f1.get("area") or [0, 0, 0, 0]
check(a1[0] < 250 < a1[2] and a1[1] < 230 < a1[3], "… its area holds its centre %s" % a1)
check(all(k in f1 for k in ("src_px", "src_fill", "src_outline", "src_outline_px", "src_angle", "src_dir", "src_stacked"))
      and f1["src_dir"] == "v", "… with the source lettering's facts (a vertical source column) %s"
      % {k: f1.get(k) for k in ("src_px", "src_fill", "src_dir")})
check(fit[2].get("mode") != "agent" and "look_stale" in (fit[2].get("faults") or [])
      and red_px(out, [580, 40, 920, 420]) == 0, "a stale look: the app letters the line, the report says look_stale %s" % fit[2])
check(fit[3].get("mode") != "agent" and not any(f.startswith("look_") for f in fit[3].get("faults") or []),
      "\"this app's letterer\": lettered by the app, nothing said %s" % fit[3])
if svg_ok:
    check(fit[4].get("mode") == "agent" and fit[4].get("look") == "svg" and red_px(out, [650, 640, 850, 740]) > 80,
          "an SVG look: drawn on its region, mode agent %s" % fit[4])
    # a label whose box is not the line's bbox: the drawing lands exactly on its own viewBox, its
    # words where the SVG puts them (x 750 middle-anchored, baseline 700), wherever the line's bbox is
    a4 = np.asarray(out.convert("RGB")).astype(int)[540:840, 550:950]
    ys, xs = np.nonzero((a4[..., 0] > 150) & (a4[..., 1] < 90) & (a4[..., 2] < 90))
    bb4 = [int(xs.min()) + 550, int(ys.min()) + 540, int(xs.max()) + 551, int(ys.max()) + 541] if xs.size else None
    with open(os.path.join(job, "layout", "001.json"), encoding="utf-8") as fh:
        u4 = next((u for u in json.load(fh)["units"] if u["id"] == 4), None)
    check(bb4 is not None and 650 <= bb4[0] and bb4[2] <= 850 and 640 <= bb4[1] and bb4[3] <= 740
          and abs((bb4[0] + bb4[2]) / 2 - 750) <= 4 and 660 <= bb4[1] <= 690 and 695 <= bb4[3] <= 712,
          "… exactly where its viewBox and text put it, not at the line's bbox (red ink %s, line bbox %s)"
          % (bb4, u4 and u4.get("bbox")))
else:
    check(fit[4].get("mode") != "agent", "(no SVG rasteriser here: line 4 lettered by the app)")
check(fit[5].get("mode") == "agent" and "outside" in (fit[5].get("faults") or []),
      "letters placed past the balloon's edge: the fault outside %s" % fit[5])
check(fit[6].get("mode") == "agent" and "on_letters" in (fit[6].get("faults") or []),
      "an own-lettered line over another one drawn before it: on_letters %s" % fit[6])
check(fit[cap].get("mode") != "agent" and "look_failed" in (fit[cap].get("faults") or []),
      "a look that cannot be drawn: the app letters the line, the report says look_failed %s" % fit[cap])
check(all("src_px" in v and "src_dir" in v for v in fit.values()), "every lettered line carries the source facts")
check(isinstance(agent_letters.shipped_view(), bool), "shipped_view answers")

# the app's lines keep clear of own-lettered letters: line 3's letters do not touch line 1's (different balloons anyway);
# a second run gives the same report (nothing depends on the last run)
ts.typeset(job, [])
fit2 = pagekit.read_fit(job)
check({k: (v.get("mode"), v.get("size"), v.get("faults")) for k, v in fit2.items()}
      == {k: (v.get("mode"), v.get("size"), v.get("faults")) for k, v in fit.items()}, "a second lettering run: the same report")

# a kept line with a look: nothing is drawn for it
units[1]["keep"] = True
pagekit.write_trans(job, units)
ts.typeset(job, [])
fit3 = pagekit.read_fit(job)
out3 = Image.open(os.path.join(job, "out", "001.png"))
check(1 not in fit3 and red_px(out3, [80, 40, 420, 420]) > 0, "a kept line's look is not drawn (only line 6's letters there)")

# out/<page>_facts.json: the source facts of every line not kept as drawn, lettered or not (a line with no translation yet)
units[1].pop("keep")
units[2] = {"tr": ""}
pagekit.write_trans(job, units)
ts.typeset(job, [])
fit4 = pagekit.read_fit(job)
with open(os.path.join(job, "out", "001_facts.json"), encoding="utf-8") as fh:
    facts = json.load(fh)
with open(os.path.join(job, "layout", "001.json"), encoding="utf-8") as fh:
    lay = json.load(fh)
ids = {str(u["id"]) for u in lay["units"]}
fl = facts.get("lines") or {}
check(facts.get("v") == 1 and set(fl) == ids and 2 not in fit4,
      "facts file: every line (here none is kept), also line 2 that has no translation and so no fit entry %s" % sorted(fl))
check(all(fl[str(u["id"])]["bbox"] == [int(round(v)) for v in u["bbox"]] for u in lay["units"])
      and all("src_px" in v and "src_dir" in v for v in fl.values()), "… each with the line's bbox then and the src_* facts")
check({k: v for k, v in fl["1"].items() if k != "bbox"} == {k: fit4[1][k] for k in agent_letters.FACT_KEYS if k in fit4[1]},
      "… a lettered line's facts are the fit report's")
units[2] = {"tr": "", "keep": True}
pagekit.write_trans(job, units)
ts.typeset(job, [])
with open(os.path.join(job, "out", "001_facts.json"), encoding="utf-8") as fh:
    check("2" not in json.load(fh)["lines"], "a line kept as drawn has no facts")

# a line outside balloons made larger with its own size control: on its own ground it says nothing, once it lies on the
# drawing it says so ("on_ink"), also where that ground is a tone (picture_faults keeps to a plain one only); the same
# letters as the agent set them (no size of the line's own) are not judged by this
job2 = pagekit.new_job("agent_looks_grown", {"src": "ja", "dst": "en"})
p2 = pagekit.six_balloons(W=1000, H=1400)
c2 = p2.caption([400, 1310, 600, 1360], src="あいうえお", vertical=False)
p2.write(job2)
CL = os.path.join(job2, "clean", "001.png")
clean = np.asarray(Image.open(CL).convert("RGB")).copy()


def grown(h, scale, art, tone=False):
    im = clean.copy()
    im[1250:1400, 250:750] = 236                            # plain paper around the caption …
    if tone:
        im[1250:1400:2, 250:750] = 200                      # (or a tone: every other row darker)
    if art:
        im[1250:1400, 250:330] = im[1250:1400, 670:750] = (60, 110, 70)   # … and a drawing on both sides of it
    Image.fromarray(im).save(CL)
    u = {"tr": "LATER ON", "look": look("LATER ON", {"spec": {"letter_height_px": h, "lines": ["LATER ON"], "center": [500, 1335],
                                                              "fill": "#cc0000", "font": "en_comic"}})}
    if scale:
        u["scale"] = scale
    pagekit.write_trans(job2, {c2: u})
    ts.typeset(job2, [])
    r = pagekit.read_fit(job2)[c2]
    return r.get("mode"), "on_ink" in (r.get("faults") or []), r["area"]


m, bad, ar = grown(30, None, True)
check(m == "agent" and not bad and 340 < ar[0] and ar[2] < 660, f"a line beside the drawing, as it was made: no mark ({ar})")
m, bad, ar = grown(39, 1.3, True)
check(m == "agent" and not bad, f"made larger, still beside it: no mark ({ar})")
m, bad, ar = grown(60, 2.0, True)
check(m == "agent" and bad and (ar[0] < 330 or ar[2] > 670), f"made larger, onto the drawing: on_ink ({ar})")
m, bad, ar = grown(60, 2.0, False)
check(m == "agent" and not bad, f"the same size on plain paper: no mark ({ar})")
m, bad, ar = grown(39, 1.3, True, True)
check(m == "agent" and not bad, f"on a tone, made larger, still beside the drawing: no mark ({ar})")
m, bad, ar = grown(60, 2.0, True, True)
check(m == "agent" and bad, f"on a tone, made larger, onto the drawing: on_ink ({ar})")
m, bad, ar = grown(60, None, True, True)
check(m == "agent" and not bad, f"the same letters as the agent set them (no size of the line's own): no mark ({ar})")
m, bad, ar = grown(60, 2.0, False, True)
check(m == "agent" and not bad, f"the same size on nothing but the tone: no mark ({ar})")
check.done()
