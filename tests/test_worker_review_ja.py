# SPDX-License-Identifier: AGPL-3.0-only
"""The picture side of Japanese-source pages, on made-up pages and boxes only: block order in a vertical balloon and
panel order (detect), a drawn outlined sound effect found as a balloon, a missed column of a balloon and a balloon
outline that a column touches (inpaint), stacked short words, hyphens, held words, lines that stay inside a bowl-shaped
balloon, the inner margin from ink inside a balloon, and the fit report's `faults`. Run:
python tests/test_worker_review_ja.py"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import detect, fonts, inpaint as ip, letter_h, typeset as ts  # noqa: E402
from transapp.worker.common import dilate  # noqa: E402

check = Checker()


class GreyLama:   # stands in for LaMa: paints its mask grey (128), so what it erased can be seen
    def __init__(self, *a, **kw):
        pass

    def __call__(self, img, mask):
        y = img.copy()
        y[mask] = 128
        return y


ip.Lama = GreyLama

# =========================================================================== blocks of one vertical balloon
left = {"id": 6, "bbox": [652, 175, 803, 330], "vertical": False, "bubble": 0, "kind": "text", "score": 0.6, "src": "い"}
right = {"id": 5, "bbox": [882, 177, 1243, 482], "vertical": False, "bubble": 0, "kind": "text", "score": 0.6, "src": "あ"}
check([b["id"] for b in detect._bubble_order([left, right], "ja")] == [5, 6],
      "ja: two multi-column blocks side by side, the left one 1 px higher: read right to left")
top = {"id": 1, "bbox": [100, 100, 300, 200], "vertical": False}
low = {"id": 2, "bbox": [90, 250, 310, 400], "vertical": False}
check([b["id"] for b in detect._bubble_order([low, top], "ja")] == [1, 2], "ja: blocks one above the other: top first")
check([b["id"] for b in detect._bubble_order([left, right], "ko")] == [6, 5], "ko: lines top first as before")
units = detect.build_units([dict(left), dict(right)], [{"bbox": [596, 164, 1250, 504]}], [], 1279, 2000, "ja")
check(units[0]["blocks"] == [5, 6] and units[0]["src"] == "あい", f"build_units, ja balloon: blocks {units[0]['blocks']}")
check(ts.order_fault({"bubble": 0, "blocks": [6, 5]}, {5: right, 6: left}, "ja")
      and not ts.order_fault({"bubble": 0, "blocks": [5, 6]}, {5: right, 6: left}, "ja")
      and not ts.order_fault({"bubble": 0, "blocks": [6, 5]}, {5: right, 6: left}, "en"),
      "fit report check: a vertical-ja balloon read left block first is an 'order' fault")

# =========================================================================== panels by the gutters
P_bottom, P_right, P_mid, P_top = [0, 966, 1242, 1998], [600, 0, 1240, 938], [0, 593, 595, 939], [0, 1, 594, 566]
order = detect._panel_order([P_bottom, P_right, P_mid, P_top], -1, 2000, 1414)
check(order == [P_right, P_top, P_mid, P_bottom], f"rtl page: tall right panel, then the two on the left, then the bottom one {order}")
order = detect._panel_order([P_bottom, P_right, P_mid, P_top], 1, 2000, 1414)
check(order == [P_top, P_mid, P_right, P_bottom], "ltr page: the left column first")
grid = [[0, 0, 500, 400], [510, 0, 1000, 400], [0, 410, 500, 800], [510, 410, 1000, 800]]
check(detect._panel_order(grid, -1, 800, 1000) == [grid[1], grid[0], grid[3], grid[2]], "a plain 2 x 2 grid, rtl: rows, right first")

# =========================================================================== a drawn outlined sound effect taken for a balloon
W, H = 420, 300
im = Image.new("RGB", (W, H), (150, 150, 150))
dr = ImageDraw.Draw(im)
for x in range(0, W, 7):   # some art behind it
    dr.line([(x, 0), (x + 60, H)], fill=(90, 90, 90), width=2)
before = np.array(im.convert("L")).astype(int)
f = fonts.font("ja_gothic", 90, "ja")
dr.text((30, 150), "ドドン", font=f, fill="white", anchor="lm", stroke_width=7, stroke_fill="black")
ink = np.abs(np.array(im.convert("L")).astype(int) - before) > 0
mask = dilate(ink, 3)
ys, xs = np.nonzero(mask)
box = [float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())]
check(detect.is_sfx_shape(np.array(im), mask, box, [box], "ドドン"), f"outlined sound word: a sound effect {detect.sfx_shape(np.array(im), mask, box, [box])}")
check(not detect.is_sfx_shape(np.array(im), mask, box, [box], "ドドンドドンドドンドドン"), "… not with a long reading (a narration box)")
im2 = Image.new("RGB", (W, H), "white")
dr2 = ImageDraw.Draw(im2)
dr2.ellipse([20, 20, 400, 280], outline="black", width=4)
dr2.text((210, 150), "あいう", font=fonts.font("ja_gothic", 60, "ja"), fill="black", anchor="mm")
yy, xx = np.ogrid[:H, :W]
m2 = ((xx - 210) / 190.0) ** 2 + ((yy - 150) / 130.0) ** 2 <= 1
check(not detect.is_sfx_shape(np.array(im2), m2, [20, 20, 400, 280], [[60, 45, 360, 255]], "あいう"),
      "a real balloon whose text box covers most of it: still a balloon")

# =========================================================================== erase: a missed column, an outline kept
job = pagekit.new_job("review_ja_erase", {"src": "ja", "dst": "en", "sfx": False})
p = pagekit.Page(1000, 700, "ja")
# a balloon with two columns of text in two blocks and a one-letter column between them that no block holds
uA = p.balloon(500, 330, 260, 230, text_box=[560, 180, 620, 480], src="あいうえお", vertical=True, glyphs=True)
bid2 = len(p.blocks) + 1
p.blocks.append({"id": bid2, "kind": "text", "bbox": [380, 182, 440, 480], "score": 0.6, "bubble": 0, "vertical": True,
                 "src": "かきくけこ"})
p.units[0]["blocks"].append(bid2)
before = np.array(p.im.convert("L")).astype(int)
p._glyphs([380, 182, 440, 480], "かきくけこ", True)
ink2 = np.abs(np.array(p.im.convert("L")).astype(int) - before) > 0
p.tlab[dilate(ink2, 1) & (p.tlab == 0)] = bid2
before = np.array(p.im.convert("L")).astype(int)
p._glyphs([480, 182, 530, 240], "で", True)            # the missed column
missed = np.abs(np.array(p.im.convert("L")).astype(int) - before) > 0
# a second balloon whose column touches its outline (the erase had cut the outline away there)
p.balloon(150, 560, 120, 110, text_box=[36, 470, 90, 650], src="むにゃ", vertical=True, glyphs=True)
ring = Image.new("L", (1000, 700), 0)
ImageDraw.Draw(ring).ellipse([30, 450, 270, 670], outline=255, width=3)
ring = np.array(ring) > 0
p.write(job, clean=False)
pagekit.write_trans(job, {1: {"tr": "x"}, 2: {"tr": "x"}})
ip.inpaint(job, [])
srcim = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("L"))
clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L"))
check(missed.sum() > 100 and (clean[missed] < 128).sum() == 0,
      f"a one-letter column between the boxes is erased ({int((clean[missed] < 128).sum())} of {int(missed.sum())} px left)")
glyph2 = np.isin(p.tlab, [p.blocks[-1]["id"]])
far = ring & (srcim < 128) & ~dilate(glyph2, 4)
check(far.sum() > 300 and (clean[far] < 128).mean() > 0.995,
      f"the outline a column touches stays ({int((clean[far] >= 128).sum())} of {int(far.sum())} px lost)")

# =========================================================================== line making
check(letter_h.stack_lines("RING!") == ["R", "I", "N", "G!"] and letter_h.stack_lines("SCRUB...") == ["S", "C", "R", "U", "B", "..."]
      and letter_h.stack_lines("HELLO THERE") is None and letter_h.stack_lines("SPLASHED") is None,
      "stack: one short word, a letter per line ('!' beside the last letter, '...' below)")
check(letter_h.hyphenate("SOMETHING?") == ("SOME", "THING?") and letter_h.hyphenate("EVERYWHERE") is not None
      and letter_h.hyphenate("HELLO") is None and letter_h.hyphenate("WAREHOUSE") is None, "hyphenate: only at safe breaks")
tk = [t.replace(letter_h.GLUE, "") for t in letter_h.tokens_of("READING 12 PAGES A DAY", "en")[0]]
check(tk == ["READING", "12 PAGES", "A DAY"], f"held: a number with its unit, an article with its word {tk}")
tk = letter_h.tokens_of("첫날... 이 책장 정리는", "ko")[0]
check("이 책장" in tk, f"held: a Korean determiner with its noun {tk}")
narrow = np.zeros((300, 150), bool)
narrow[20:280, 10:140] = True
r = letter_h.fit("DID YOU LOSE SOMETHING?", narrow, "en_comic", "en", 32, phases=((False, 32),))
rh = letter_h.fit("DID YOU LOSE SOMETHING?", narrow, "en_comic", "en", 32, phases=((False, 32),), hyph=True)
check(r is None and rh and any(x.endswith("SOME-") for x in rh["lines"]), f"hyph: SOME- / THING? fits a narrow room {rh and rh['lines']}")
rs = letter_h.fit("RING!", np.pad(np.ones((200, 40), bool), 5), "en_comic", "en", 40, phases=((False, 14),), stack=True)
check(rs and rs["lines"] == ["R", "I", "N", "G!"] and rs.get("stack"), "stacked fit in a narrow oval")


def inside(fit, area, font_key="en_comic", lang="en"):
    """Every line between its rows' free ends."""
    fnt = fonts.font(font_key, fit["size"], lang)
    lft, rgt = letter_h._row_runs(area, int(round(np.median(np.nonzero(area)[1]))))
    for k, line in enumerate(fit["lines"]):
        y0, y1 = fit["top"] + k * fit["lh"], fit["top"] + (k + 1) * fit["lh"]
        c, w = fit["centres"][k], fnt.getlength(line)
        if (lft[y0:y1] < 0).any() or c - w / 2 < lft[y0:y1].max() - 0.5 or c + w / 2 > rgt[y0:y1].min() + 0.5:
            return False
    return True


bowl = np.zeros((260, 420), bool)   # wide at the top, narrow below (a balloon open into the panel frame)
for y in range(260):
    half = int(200 - 0.0028 * y * y)
    bowl[y, 210 - max(10, half):210 + max(10, half)] = True
texts = ["I TRIED BAKING BREAD AT HOME. IF I ADD MORE FLOUR AND A PINCH OF SALT, IT TASTES COMPLETELY DIFFERENT.",
         "NOW FOR THE BAKEHOUSE OVEN... HA! MUMBLE...", "HEY, WAIT!", "THE RAIN HAS ENDED. IT'S TIME TO GO OUT."]
fits = [letter_h.fit(t, bowl, "en_comic", "en", 40, phases=((False, 20),)) for t in texts]
check(all(fits) and all(inside(x, bowl) for x in fits), "every line lies inside its rows' room (the block re-centred too)")
check(fits[1]["size"] >= 34, f"a block moves up into a bowl's wide part rather than shrinking ({fits[1]['size']} px)")

# =========================================================================== lines, art inside a balloon + the fit report's faults
job = pagekit.new_job("review_ja_fit", {"src": "ja", "dst": "en"})
p = pagekit.six_balloons(W=1000, H=1400)
p.dr.line([(390, 90), (390, 380)], fill="black", width=4)   # a frame line inside balloon 1's mask (right part)
p.dr.ellipse([700, 900, 800, 1000], fill="black")             # art poking into balloon 4's room (a blob drawn in it)
p.write(job)
# balloon 5: source ink left in the erased page (clean = src here): a letter-sized blob inside its text span
cl = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB"))
cl[1110:1140, 240:262] = 0
Image.fromarray(cl).save(os.path.join(job, "clean", "001.png"))
long_text = "THIS IS A VERY LONG LINE THAT CANNOT POSSIBLY FIT INSIDE SUCH A SMALL BALLOON EVEN AT THE SMALLEST SIZE " * 3
pagekit.write_trans(job, {1: {"tr": "HEY THERE, HOW ARE YOU DOING TODAY?"}, 2: {"tr": long_text},
                          3: {"tr": "FINE, THANKS."}, 4: {"tr": "WHAT A LOVELY DAY FOR A WALK IN THE PARK."},
                          5: {"tr": "OKAY."}, 6: {"tr": "SEE YOU."}})
ts.typeset(job, [])
fit = pagekit.read_fit(job)
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L")).astype(int)
was = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L")).astype(int)
new = np.abs(out - was) > 60
near_line = np.zeros(new.shape, bool)
near_line[90:380, 383:398] = True
check(new[:500, :500].sum() > 200 and not (new & near_line).any(),
      f"letters keep clear of a line inside the balloon's mask ({int((new & near_line).sum())} px on it)")
blob = np.zeros(new.shape, bool)
blob[895:1005, 695:805] = True
check(new[700:1200, 500:1000].sum() > 200 and not (new & blob).any(), "letters keep clear of art drawn into the balloon")
check(set(fit[2].get("faults") or []) & {"over", "below", "small"},
      f"a fit that gave way is named in the report ({fit[2].get('mode')}, faults {fit[2].get('faults')})")
check("ink_left" in (fit[5].get("faults") or []) and not any("ink_left" in (fit[k].get("faults") or []) for k in (1, 3, 6)),
      f"source ink left inside a replaced balloon is a fault ({[fit[k].get('faults') for k in sorted(fit)]})")
check(not fit[3].get("faults") and not fit[6].get("faults"), "a clean fit has no faults key")

check.done()
