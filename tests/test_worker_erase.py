# SPDX-License-Identifier: AGPL-3.0-only
"""The erase on made-up pages: the mask is the letters, never the box, and the run says
when ink is left. LaMa is a stub (it greys its mask and records it), TRANSAPP_MODELS points at an empty folder. Checks:
- a caption box's clip does not cut the top line of the balloon just below it;
- a balloon on grainy yellow paper is filled with its paper, not sent to LaMa;
- a top line chained to the outline by light paper grain still goes;
- a burst the balloon map missed: its letters go, its outline and white inside stay, LaMa never touches it;
- a frame line crossing a caption's box stays;
- outlined letters taken for a balloon: their dark outline goes too; on art with no balloon, the outline is not
  taken for paper (no dark fill);
- a kept piece is never touched;
- the erase report (clean/<page>.json) names a piece with ink left (left_ink).
- letters joined to an outline at a point, or left at a balloon's edge off its map, go; the outline stays.
- a caption with no balloon: a face drawn next to it and a number beside it stay; outlined letters joined to a line, letters
  on a band of colour and letters running onto screentone are erased (no flat blot on the tone); the report names a piece
  left as it was; an unsure sound effect the erase kept and the translation letters is named for a second erase.
- a piece whose mask is its whole box over a small balloon and a head beside it: only the balloon's inside is erased;
  letters beside a balloon map that stops short of the outline go, the outline and the art beyond it stay.
- a line written on a small plain box inside the art (a sign cut by the page's edge, a name tag on dark cloth, tilted
  chat bubbles on a drawn phone's screen), with a mask that is the whole box and with a mask of letter shapes: the
  letters go in the box's own colour; the box, its frame and the art around it stay. An erased line above a kept one on
  flat cloth leaves the kept letters whole.
- no balloon, letters chained to a drawing into one "drawn line": dark letters in a light outline touching a lit band
  of the art (blobs darker and lighter than the ground apart), light letters on a red disc (a "line" that thick is
  letters); big letters drawn white in a dark outline on white paper are no small balloons: all go, outline too; nor are
  patches of a coat between fold lines under a sound word (no letter closed in by their paper): the word goes.
- the erase report names a piece half left on art (its ink not measured, `same` low) "not_erased" (letters_left).
- a balloon over the next panel's edge, partly see-through, with a mask that is its text's box: a full stop in a notch
  of its map and letters' lower halves past the map's edge go (off_map_letters); the art seen through it stays.
- the erase report: art seen through a balloon, drawn on where the letters were (not in the letters' colour, not on the
  paper), is no ink left; letters left there are.
- the erase report on a box-shaped mask that kept lines run through (a 4 px frame line, hatching round outlined letters):
  erased well, no fault; half left, its letters still count (letters_left), also letters left over paler lines seen
  through a balloon.
- the erase report on light letters the erase cleaned: LaMa's redrawn lines (none of them a source pixel) are no ink
  left, so a light letter over light art the erase cleaned well has no ink_left; a dark art band the erase never
  touched, left beside the redrawn lines and running on past the piece, is no ink left either; letters still left
  whole, or half left, are.
- a roomy balloon holding one "!" or "?" beside a head under one box mask: the mark goes, the head and hat stay;
  outline_width grows one ring at a time and stops at the first answer, the same answers on random masks.
- outlined letters off balloons on a coloured or grey ground over speed or focus lines, their outline chained to the
  lines (box and glyph masks): the letters go with their outline; the lines outside the box stay; no fault.
- the erase report on a big page with a box-mask sound effect (its letter size = its box's height) takes seconds, not
  minutes, and is the same as measured with page-wide masks (grown_within, report_cut).
- a coat patch closed in by one button under a one-letter sound word (쾅, ド, 펑, ガ, TA): no coat px changed away from
  the box and the word goes whole, the bar lowered only for a reading of marks alone.
- a caption box no balloon map holds, its mask a box over its outline: letters chained to the outline and to each other go,
  the outline, a line drawn from it into the box away from the letters, and the art round it stay; the wedge between a tail
  and the box (outline and art) stays; a tall letter in the narrow end of a small mapped balloon is no wedge.
- a sound effect in white letters with a thick dark outline, and one on dark art (strokes_in, light_letters): the letters
  and their outline go, not only their counters; a burst's points and the light halo of dark letters are neither, nor is the
  paper of a balloon or a caption off the balloon map, nor a panel's light ground.
- a drawn box that was taken for a balloon, its mask wider than the box: its own line and the art past it stay, letters that hang on the
  line go, the paper keeps its tone from side to side; its line is measured without the letters that stand close to it (a letter's foot),
  from a few points if there are no more (a soft line).
- a caption in columns, a block each: a letter's tip past the seam of two column boxes goes, and none of it is taken off the eraser
  model's list unpainted.
- a finder's box over a balloon's line, more letters beside it: the line and the drawing past it stay. A drawn box whose corners letters
  cut off keeps its line too, and a letter that cuts a thin corner off goes whole.
- a caption's last letter of which the mask holds a part goes whole; a drawing beside it, in another ink, stays, and so does everything
  beyond the masks where writing runs in lines.
- a piece whose mask is a whole box over a black balloon or caption (on a frame, over two panels, over a face, in the page's corner, with and
  without a balloon map), and over a white balloon whose outline it reaches past: only the words go, the picture is as it was drawn without them.
Run: python tests/test_worker_erase.py (from the repo, with the worker's Python)"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import inpaint as ip  # noqa: E402
import cv2  # noqa: E402
from transapp.worker.common import dilate  # noqa: E402

check = Checker()
lama_masks = []


class GreyLama:
    def __init__(self, *a, **kw):
        pass

    def __call__(self, img, mask):
        lama_masks.append(mask.copy())
        y = img.copy()
        y[mask] = 128
        return y


ip.Lama = GreyLama


def draw_text(p, xy, text, size=22, fill="black", anchor="lm", stroke=0, stroke_fill="black"):
    """Made-up lettering; -> bool mask of the pixels it changed."""
    from transapp.worker import fonts
    before = np.array(p.im).astype(int)
    p.dr.text(xy, text, font=fonts.font("ja_gothic", size, "en"), fill=fill, anchor=anchor, stroke_width=stroke,
              stroke_fill=stroke_fill)
    return np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0


def bbox_of(m):
    ys, xs = np.nonzero(m)
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def add_block(p, box, mask, bubble, kind="text", src="ABC"):
    """A text block whose text mask is `mask` (or its box) and its piece (box: its balloon's, else the block's). -> unit
    id."""
    bid = len(p.blocks) + 1
    m = mask if mask is not None else np.zeros((p.H, p.W), bool)
    if mask is None:
        m[box[1]:box[3], box[0]:box[2]] = True
    p.tlab[m & (p.tlab == 0)] = bid
    p.blocks.append({"id": bid, "kind": kind, "bbox": box, "score": 0.9, "bubble": bubble, "vertical": False, "src": src})
    uid = len(p.units) + 1
    ubox = bbox_of(p.blab == bubble + 1) if bubble is not None else box
    p.units.append({"id": uid, "blocks": [bid], "bubble": bubble, "kind": kind, "bbox": ubox, "src": src,
                    "vertical": False, "low": False})
    return uid


def add_map(p, region, paper=True):
    """A balloon map region (bool) -> balloon index."""
    i = len(p.bubbles)
    p.blab[region & (p.blab == 0)] = i + 1
    p.bubbles.append({"bbox": bbox_of(region), "score": 0.5, **({"paper": True} if paper else {})})
    return i


def run(p, name, trans, options=None):
    job = pagekit.new_job(name, options or {"src": "en", "dst": "ko", "sfx": False})
    p.write(job, clean=False)
    pagekit.write_trans(job, trans)
    del lama_masks[:]
    ip.inpaint(job, [])
    src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB")).astype(int)
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    return job, src, clean


def dark(im):
    return im.sum(axis=2) < 300


# ---- 1. a caption box (paper map) right above a balloon: the box's clip must not cut the balloon's top line
p = pagekit.Page(600, 420, "en")
p.dr.rectangle([150, 40, 450, 90], outline="black", width=3)                 # caption box
cap = draw_text(p, (170, 65), "LATER THAT DAY")
p.dr.ellipse([60, 96, 540, 330], outline="black", width=3)                   # balloon just below it
top = draw_text(p, (220, 124), "TOP LINE")                                    # its first line, near the caption box
rest = draw_text(p, (190, 170), "AND THE REST") | draw_text(p, (190, 210), "OF THE WORDS")
box_cap = np.zeros((420, 600), bool)
box_cap[43:88, 153:448] = True
yy, xx = np.ogrid[:420, :600]
ell = ((xx - 300) / 237.0) ** 2 + ((yy - 213) / 115.0) ** 2 <= 1
bc = add_map(p, box_cap)
bb = add_map(p, ell & (yy > 126))                                             # the map starts inside the top line
u1 = add_block(p, [160, 50, 445, 120], dilate(cap, 2), bc)                    # the caption's box reaches the top line
u2 = add_block(p, bbox_of(top | rest), dilate(top | rest, 2), bb)
job, src, clean = run(p, "erase_clip", {u1: {"tr": "x"}, u2: {"tr": "x"}})
check(top.sum() > 200 and dark(clean)[top].sum() <= 3, f"caption box above a balloon: the balloon's top line is erased "
      f"({int(dark(clean)[top].sum())} of {int(top.sum())} px left)")
frame = dark(src) & ~dilate(cap | top | rest, 3)
check((dark(clean)[frame]).mean() > 0.99, "caption box above a balloon: frame and outline stay")

# ---- 2. grainy yellow paper (old print): paper fill, no LaMa; letters gone, outline whole
rng = np.random.default_rng(7)
p = pagekit.Page(500, 320, "en")
arr = np.array(p.im)
arr[:] = (250, 236, 200)
grain = rng.random((320, 500)) < 0.004
arr[grain] = (215, 200, 165)                                                  # light specks of the paper
p.im.paste(Image.fromarray(arr))
p.dr.ellipse([60, 40, 440, 280], outline="black", width=3)
let = draw_text(p, (130, 130), "OLD PAPER WORDS") | draw_text(p, (140, 180), "IN TWO LINES")
inside = ((xx[:, :500] - 250) / 186.0) ** 2 + ((yy[:320] - 160) / 116.0) ** 2 <= 1
bi = add_map(p, inside)
u = add_block(p, bbox_of(let), dilate(let, 1), bi)
job, src, clean = run(p, "erase_grain", {u: {"tr": "x"}})
check(not lama_masks, f"grainy paper balloon: paper fill, LaMa not used ({len(lama_masks)} calls)")
check(dark(clean)[let].sum() <= 3, f"grainy paper balloon: letters gone ({int(dark(clean)[let].sum())} px left)")
ring = dark(src) & ~inside
check(ring.sum() > 1000 and dark(clean)[ring].mean() > 0.99, "grainy paper balloon: outline whole")

# ---- 3. a top line chained to the outline by light grain (no hole of the paper): still erased
p = pagekit.Page(500, 320, "en")
p.dr.ellipse([60, 40, 440, 280], outline="black", width=3)
first = draw_text(p, (170, 70), "FIRST LINE")
more = draw_text(p, (150, 140), "SECOND LINE") | draw_text(p, (150, 190), "THIRD LINE")
fb = bbox_of(first)
p.dr.line([(fb[0] + 4, fb[1]), (fb[0] + 4, 40)], fill=(228, 228, 228), width=1)   # a light grey scratch to the outline
bi = add_map(p, inside)
u = add_block(p, bbox_of(more), dilate(more, 1), bi)                          # the reader's mask misses the first line
job, src, clean = run(p, "erase_chain", {u: {"tr": "x"}})
check(first.sum() > 150 and dark(clean)[first].sum() <= 3, f"top line chained to the outline: erased "
      f"({int(dark(clean)[first].sum())} of {int(first.sum())} px left)")
check(dark(clean)[dark(src) & ~inside].mean() > 0.99, "top line chained to the outline: outline whole")

# ---- 3b. the balloon map stops short of the outline; a line's first letter touches the outline: it goes, outline stays
p = pagekit.Page(500, 320, "en")
p.dr.ellipse([60, 40, 440, 280], outline="black", width=3)
edge_l = draw_text(p, (64, 160), "WAVES AT THE EDGE")                        # its "W" drawn against the outline
mid = draw_text(p, (150, 120), "AND A LINE ABOVE")
bi = add_map(p, inside & (xx[:320, :500] > 110))                              # the map misses the balloon's left end
u = add_block(p, bbox_of(edge_l | mid), dilate(edge_l | mid, 1), bi)
job, src, clean = run(p, "erase_edge", {u: {"tr": "x"}})
check(dark(clean)[edge_l].sum() <= 0.03 * edge_l.sum(), f"letters at the balloon's edge, off its map: erased "
      f"({int(dark(clean)[edge_l].sum())} of {int(edge_l.sum())} px left)")
oline = dark(src) & ~inside & ~dilate(edge_l, 2)
check(oline.sum() > 1000 and dark(clean)[oline].mean() > 0.99, "letters at the balloon's edge: the outline stays")

# ---- 3c. joined_letters: letters left after a paper fill, one joined to the outline at a point: they go, the line not
p = pagekit.Page(260, 120, "en")
p.dr.line([(40, 0), (40, 119)], fill="black", width=3)                        # the outline, through the window's edge
wl = draw_text(p, (42, 60), "WIRE", size=26)                                  # its first letter touching the line
src3 = np.array(p.im)
lt = dilate(wl, 1) & (xx[:120, :260] >= 42)                                    # the reader's mask stops at the line
jl = ip.joined_letters(src3, lt, np.ones((120, 260), bool), ip.letter_size(src3, lt), (255, 255, 255))
got = jl[0] if jl is not None else np.zeros((120, 260), bool)
lline = dark(src3.astype(int)) & (xx[:120, :260] <= 42) & ~dilate(wl & (xx[:120, :260] > 42), 3)
check(jl is not None and got[wl & (xx[:120, :260] > 43)].mean() > 0.97 and not got[lline].any(),
      f"joined_letters: the letters, not the outline ({int(got[wl].sum())} of {int(wl.sum())} letter px, "
      f"{int(got[lline].sum())} line px)")

# ---- 3d. still_ink: ink under the mask that touches the map's edge: a letter goes whole, an outline or a frame's strip stays
page = np.full((120, 200, 3), (250, 248, 240), np.uint8)
inb = np.zeros((120, 200), bool)
inb[20:100, 20:180] = True
ink = (30, 25, 20)
page[20:46, 40:60] = (200, 40, 30)                                            # an initial the map's edge cuts
page[82:100, 100:102] = page[82:84, 100:122] = ink                             # a letter standing on the edge
page[20:60, 177:180] = ink                                                    # an outline along the edge ...
for k in range(40):
    page[60 + k, 177 - k // 2:180 - k // 2] = ink                             # ... that swings inwards
page[60:74, 160:174] = ink
page[66:69, 174:178] = ink                                                    # ... with a letter chained to it
got = ip.still_ink(page, inb, inb, (250, 248, 240))
check(got[20:46, 40:60].all() and got[82:100, 100:102].all(),
      f"letters at the map's edge go whole ({int((~got[20:46, 40:60]).sum())} and {int((~got[82:100, 100:102]).sum())} px left)")
check(got[60:74, 160:174].all() and not got[22:56, 178:180].any(),
      f"... a letter chained to an outline goes, the outline stays ({int(got[22:56, 178:180].sum())} px of it taken)")
page = np.full((120, 200, 3), (250, 248, 240), np.uint8)
frame = np.zeros((120, 200), bool)
frame[20:100, 20:23] = True                                                   # a sign's frame, kept ...
page[frame] = ink
page[20:100, 23:32] = (120, 118, 115)                                         # ... and a strip of hatching along it
page[23:43, 60:75] = ink
got = ip.still_ink(page, inb, inb, (250, 248, 240), frame)
check(not got[:, :36].any() and got[23:43, 60:75].all(),
      f"a strip along a kept frame stays, letters go ({int(got[:, :36].sum())} px of the strip taken)")

# ---- 3e. edge_letters on a mask wider than its balloon: the colour beyond is not the paper
cream, beyond = (253, 246, 217), (252, 240, 134)
page = np.full((120, 200, 3), beyond, np.uint8)
page[30:90, 30:170] = cream
page[50:54, 60:66] = (254, 251, 226)                                          # grain of the clean paper
own = np.zeros((120, 200), bool)
own[20:100, 20:180] = True
none = np.zeros((120, 200), bool)
src4 = page.copy()
for x in range(50, 150, 14):
    src4[60:72, x:x + 3] = src4[60:63, x:x + 9] = (20, 20, 20)
out = page.copy()
ip.edge_letters(out, own.astype(np.int32), [{"id": 1}], {1}, own, src4, none, cream)
check((out == page).all(), f"clean paper stays clean under a mask wider than its balloon ({int((out != page).any(axis=2).sum())} px painted)")
page[22:30, :] = (246, 228, 120)                                              # a caption's ground right above the letters
page[30:42, 50:53] = page[30:33, 50:59] = page[30:42, 100:103] = page[30:33, 100:109] = (20, 20, 20)
letters = np.zeros((120, 200), bool)
letters[30:44, 46:114] = True
out = page.copy()
near = np.full((120, 200), False)
near[30:100, 20:180] = True
page[30:46, 40:46] = page[30:46, 115:121] = page[45:48, 40:121] = beyond
out = page.copy()
ip.edge_letters(out, letters.astype(np.int32), [{"id": 1}], {1}, near, page, none, cream)
left = int((out[30:44, 46:114].astype(int).sum(axis=2) < 200).sum())
check(left == 0 and (out[22:29] == page[22:29]).all(), f"letters touching the ground beyond go ({left} px left), it stays")

# ---- 3f. edge_letters: a piece of the outline under the letters' mask is long and thin: it stays, a letter joined to it goes
page = np.full((120, 260, 3), 255, np.uint8)
page[80:84, :] = 20                                                           # a caption's lower line, through the window's edge
for x in (100, 125, 150):
    page[50:72, x:x + 5] = page[50:55, x:x + 18] = 20                         # letters above it ...
page[60:78, 175:180] = page[60:65, 175:193] = page[78:80, 177:179] = 20       # ... and one that hangs on it by a thin joint
page[80:84, 90:92] = page[80:84, 142:144] = 255                               # the line, broken (an old print)
page[81:83, 90:92] = page[81:83, 142:144] = 20
letters = np.zeros((120, 260), bool)
letters[48:84, 88:200] = True
everywhere = np.ones((120, 260), bool)
out = page.copy()
ip.edge_letters(out, letters.astype(np.int32), [{"id": 1}], {1}, everywhere, page, ~everywhere, (255, 255, 255))
check((out[80:84, :170] == page[80:84, :170]).all() and (out[80:84, 200:] == page[80:84, 200:]).all() and (out[48:77, 88:200] > 200).all(),
      f"letters go, a piece of the line under their mask stays ({int((out[80:84, :170] != page[80:84, :170]).any(axis=2).sum())} px of it painted, "
      f"{int((out[48:77, 88:200].max(axis=2) < 200).sum())} px of letters left)")

# ... and what the eraser model painted off the balloon map is the outline it drew again, not a letter; but what stands alone there on
# the clean paper is what it made of a letter
cream = (254, 245, 214)
was = np.full((120, 260, 3), cream, np.uint8)                                 # the source page's letters
for x in range(92, 192, 14):
    was[52:66, x:x + 3] = was[57:60, x:x + 9] = 20
page = np.full((120, 260, 3), cream, np.uint8)
page[80:82, :] = 20                                                           # the outline ...
page[74:82, 96:108] = 20                                                      # ... with a thick knob, letter-sized
for x in range(160, 190, 4):
    page[66:78, x:x + 2] = 20                                                 # a burst's rays, close side by side
page[50:62, 150:153] = page[50:53, 150:160] = 20                              # a letter still there
drawn = page.copy()
page[56:66, 98:114] = (200, 60, 30)                                           # a blot
page[58:60, 124:138] = page[60:61, 134:142] = 90                              # a thin stroke, longer than a letter is wide
again = np.zeros((120, 260), bool)
again[66:, :] = again[55:66, 100:142] = True
marks = np.zeros((120, 260), bool)
marks[48:84, 88:200] = True


def last_step(place):
    out_ = page.copy()
    ip.edge_letters(out_, marks.astype(np.int32), [{"id": 1}], {1}, everywhere, was, ~everywhere, cream, place)
    return out_, (np.abs(out_.astype(int) - cream).sum(axis=2) > 90), (out_ != drawn).any(axis=2)


out, ink, lost = last_step(again)
check(not lost[73:, :150].any() and not lost[66:, 150:].any(),
      f"... an outline the eraser model drew again stays, with its knob, and so do a burst's rays ({int(lost[73:, :150].sum())} and {int(lost[66:, 150:].sum())} px of them painted)")
check(not ink[48:73, 88:150].any() and not ink[48:64, 150:200].any(),
      f"... a blot and a stray stroke of its own on the clean paper go, and a letter that is still there ({int(ink[48:73, 88:118].sum())}, {int(ink[48:73, 118:150].sum())} "
      f"and {int(ink[48:64, 150:200].sum())} px left)")
out, ink, lost = last_step(np.zeros((120, 260), bool))
check(lost[74:80, 98:106].any() and lost[66:78, 160:190].any(), "... which the ink alone does not tell: without the model's place the knob and the rays would go")
out, ink, lost = last_step(again & (np.arange(260) > 90) & (np.arange(260) < 115))
check(not lost[73:, :150].any(), f"... the knob stays also where the model drew only a piece of the outline again ({int(lost[73:, :150].sum())} px of it painted)")
page[68:70, 112:142] = 20                                                     # a long thin line of its own
out, ink, lost = last_step(again)
check(ink[68:70, 112:142].all(), f"... and so does a long thin line it drew, no letter's stroke ({int((~ink[68:70, 112:142]).sum())} of 60 px gone)")

# ---- 3g. letters whose tops stand on their balloon's outline go whole, wherever the balloon map ends; the outline stays as it was
def on_the_line(line, h, s, gap, colour="black", clear=0):
    """A balloon (its map `gap` px short of its outline) with four letters `h` high, `s` px strokes, hanging on its upper line (or `clear`
    px under it). -> (picture, layout, text mask, balloon map, the letters below the line)"""
    p = pagekit.Page(1000, 1400, "ko")
    p.dr.rectangle([300, 300, 700, 420], fill="white", outline="black", width=line)
    y0 = 300 + line
    p.blab[y0 + gap:421 - line - gap, 300 + line + gap:701 - line - gap] = 1
    p.bubbles.append({"bbox": [300, 300, 700, 420], "score": 0.9, "paper": True})
    for x in range(480, 480 + 20 * s, 5 * s):
        p.dr.rectangle([x, y0 + clear, x + s - 1, y0 + h - 1], fill=colour)
        p.dr.rectangle([x, y0 + h // 2, x + 3 * s - 1, y0 + h // 2 + s - 1], fill=colour)
    box = [477, 299, 481 + 20 * s, y0 + h + 3]
    p.tlab[box[1]:box[3], box[0]:box[2]] = 1
    lay = {"w": 1000, "h": 1400, "blocks": [{"id": 1, "bbox": box, "bubble": 0, "kind": "text", "lines": [box]}], "bubbles": p.bubbles,
           "units": [{"id": 1, "blocks": [1], "bubble": 0, "kind": "text", "bbox": box}]}
    return np.array(p.im.convert("RGB")), lay, p.tlab.astype(np.int32), p.blab.astype(np.int32), np.s_[y0 + 1:y0 + h + 2, 470:box[2] + 6]


def rows_on(c, k):
    """in the eraser model's place: each row goes on with what stands left of the hole"""
    y = c.copy()
    for r in np.flatnonzero(k.any(axis=1)):
        for x in np.flatnonzero(k[r]):
            y[r, x] = y[r, x - 1] if x else c[r, x]
    return y


stay, broken, said, n = [], [], [], 0
for line, h, s in ((3, 9, 2), (3, 14, 3), (5, 9, 2), (5, 9, 3), (5, 12, 2), (5, 14, 2), (5, 14, 4), (5, 20, 5)):
    for gap in (0, 1, 2, 4, 6, 8):
        im_, lay_, tl_, bl_, where = on_the_line(line, h, s, gap)
        out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
        n += 1
        left = int((out[where].max(axis=2) < 120).sum())
        if left:
            stay.append((line, h, s, gap, left))
        if (out[300:300 + line, 310:690] > 60).any():
            broken.append((line, h, s, gap))
        fault = ip.measure(lay_, tl_, bl_, lay_["units"], np.zeros(tl_.shape, bool), im_, im_)["1"].get("fault")
        if not fault and s >= 4:   # (asked of the picture as it was: letters that stand there must be named; thin ones that touch the
            said.append((line, h, s, gap))   # mask's edge count as a line there)
check(not stay, f"letters on the outline go whole, {n} scenes (left: {stay[:6]})")
check(not broken, f"... the outline above them stays ({broken[:6]})")
check(not said, f"... and the report names them while they stand there (not named: {said[:6]})")
def words_on_the_line(size, line, up, x, pitch, bite):
    """Two rows of printed words, the first on the balloon's outline; the map leaves out the place `bite` round some of the letters."""
    im = Image.new("RGB", (500, 300), (200, 170, 90))
    d = ImageDraw.Draw(im)
    d.rectangle([60, 60, 440, 240], fill="white", outline="black", width=line)
    f, was = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), size), np.array(im)
    y = 60 + line - f.getbbox("B")[1] - up
    d.text((x, y), "BOARD AGO", font=f, fill="black")
    d.text((x, y + pitch), "KEBAB RUN", font=f, fill="black")
    ink = (np.array(im) != was).any(axis=2)
    ys, xs = np.nonzero(ink)
    box = [int(xs.min()) - 2, int(ys.min()) - 1, int(xs.max()) + 3, int(ys.max()) + 3]
    tl, bl = np.zeros(ink.shape, np.int32), np.zeros(ink.shape, np.int32)
    tl[box[1]:box[3], box[0]:box[2]] = 1
    bl[60 + line:241 - line, 60 + line:441 - line] = 1
    bl[60:bite[2], bite[0]:bite[1]] = 0
    lay = {"w": 500, "h": 300, "blocks": [{"id": 1, "bbox": box, "bubble": 0, "kind": "text", "lines": [box]}],
           "bubbles": [{"bbox": [60, 60, 440, 240], "score": 0.9, "paper": True}],
           "units": [{"id": 1, "blocks": [1], "bubble": 0, "kind": "text", "bbox": box}]}
    ink[:61 + line] = False
    return np.array(im), lay, tl, bl, ink


stay, broken = [], []
for a in ((19, 3, 0, 155, 16, (216, 230, 101)), (16, 4, 1, 167, 14, (196, 214, 90)), (20, 4, 2, 113, 17, (112, 125, 90)),
          (22, 2, 3, 91, 20, (116, 131, 104)), (21, 3, 2, 127, 20, (148, 164, 90)), (21, 3, 0, 93, 20, (141, 154, 77))):
    im_, lay_, tl_, bl_, ink = words_on_the_line(*a)
    out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
    stay += [int((out[ink].max(axis=1) < 120).sum())]
    broken += [int((out[60:60 + a[1], 70:430] > 60).any(axis=2).sum())]
check(not any(stay), f"words whose first row stands on the outline go also where the map leaves out some of their letters ({stay} px left)")
check(not any(broken), f"... and the outline above them stays ({broken} px lost)")
stay, broken, said = [], [], []
for line, h, s in ((3, 12, 3), (3, 9, 2), (5, 9, 2), (5, 12, 3), (5, 14, 2), (5, 20, 5)):
    for gap in (2, 4, 6, 8):
        for clear in (1, 2):
            im_, lay_, tl_, bl_, where = on_the_line(line, h, s, gap, clear=clear)
            out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
            left = int((out[where].max(axis=2) < 120).sum())
            if left:
                stay.append((line, h, s, gap, clear, left))
            if (out[300:300 + line, 310:690] > 60).any():
                broken.append((line, h, s, gap, clear))
            if not ip.measure(lay_, tl_, bl_, lay_["units"], np.zeros(tl_.shape, bool), im_, im_)["1"].get("fault"):
                said.append((line, h, s, gap, clear))
check(not stay and not broken, f"letters 1 or 2 px clear of the outline go whole, too, and it stays (left: {stay[:6]}; broken: {broken[:6]})")
check(not said, f"... and the report names them while they stand there (not named: {said[:6]})")
im_, lay_, tl_, bl_, where = on_the_line(5, 14, 2, 8, clear=2)
asked, place, last = [], [], (ip.edge_letters, ip.line_stubs)
ip.edge_letters, ip.line_stubs = lambda *a: (place.append(a[8]), last[0](*a))[1], lambda *a: (place.append(a[5]), last[1](*a))[1]
out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], lambda c, k: (asked.append(int(k.sum())), rows_on(c, k))[1])
ip.edge_letters, ip.line_stubs = last
check(len(place) == 2 and (place[0] == place[1]).all() and 0 < place[0].sum() <= sum(asked) and not (place[0] & (bl_ > 0)).any(),
      f"... the last steps know the place the model painted off the balloon's map ({[int(x.sum()) for x in place]} px of {asked})")
im_, lay_, tl_, bl_, where = on_the_line(5, 14, 3, 0, (30, 60, 160))
out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
check((np.abs(out[where].astype(int) - 255).sum(axis=2) < 90).all() and (out[300:305, 310:690] < 60).all(), "letters in a colour of their own on a black outline go, too")


def outline_only(draw, box, h=14):
    """What line_letters takes on a balloon whose own outline `draw` makes, under a text mask over the whole `box` with four free letters
    `h` px high. `draw` -> a point in each of the balloon's parts (joined balloons have one map)."""
    import cv2
    p = pagekit.Page(1000, 1400, "ko")
    seeds = draw(p.dr) or [(600, 380)]
    w = h // 5
    for x in range(490, 490 + 4 * (h + 4), h + 4):
        p.dr.rectangle([x, 370, x + w, 370 + h - 1], fill="black")
        p.dr.rectangle([x, 370 + h // 2, x + h * 2 // 3, 370 + h // 2 + w], fill="black")
    im_ = np.array(p.im.convert("RGB"))
    inside = im_.copy()
    for at in seeds:                                                             # its map = its paper ...
        cv2.floodFill(inside, np.zeros((1402, 1002), np.uint8), at, (255, 0, 255))
    inb = (inside == (255, 0, 255)).all(axis=2).astype(np.uint8)
    if len(seeds) > 1:
        inb = cv2.morphologyEx(inb, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))  # ... with the line between its parts ...
    around = cv2.connectedComponents(1 - inb)[1]
    inb = around != around[0, 0]                                                 # ... and the letters that stand in it
    if draw is frame:
        inb[293:297, 640:660] = True                                             # (a map that reaches over the frame in one place)
    tm = np.zeros(inb.shape, bool)
    tm[box[1]:box[3], box[0]:box[2]] = True
    got = ip.line_letters(im_, tm, inb, tm)
    return 0 if got is None else int(got.sum())


def cusp(d):   # two bows meeting in a point that looks into the balloon
    d.polygon([(300, 300), (470, 300), (494, 318), (518, 300), (700, 300), (700, 420), (300, 420)], fill="white", outline="black", width=3)


def rays(d):   # a shout's outline of short strokes
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)
    for x in range(310, 695, 9):
        d.line([(x, 302), (x + 3, 313 + x % 4)], fill="black", width=2)


def knobs(d):   # a caption's frame with small knobs on it
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=4)
    for x in range(330, 700, 40):
        d.ellipse([x - 5, 297, x + 5, 308], fill="black")


def overshoot(d):   # a corner that looks into the balloon, one of its strokes drawn on past it
    d.polygon([(300, 300), (496, 300), (520, 318), (544, 300), (700, 300), (700, 420), (300, 420)], fill="white", outline="black", width=3)
    d.line([(520, 318), (536, 322)], fill="black", width=3)


def tufts(d):   # an outline of tufts, only two of them under the mask
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)
    for x in range(380, 660, 14):
        d.polygon([(x, 301), (x + 6, 301), (x + 5, 320)], fill="black")


def low_knobs(d):   # knobs far lower than the letters are high
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)
    for x in range(330, 700, 48):
        d.ellipse([x - 5, 299, x + 5, 309], fill="black")


def joined(d):   # two balloons that share one map: the line between them
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)
    d.line([(470, 300), (466, 330), (440, 352), (400, 362), (300, 366)], fill="black", width=3, joint="curve")
    return [(600, 380), (330, 330)]


def lettered(d):   # ... with a word on it
    joined(d)
    for x in (468, 488, 508):
        d.rectangle([x, 306, x + 5, 331], fill="black")
        d.rectangle([x, 316, x + 21, 321], fill="black")
    return [(600, 380), (330, 330)]


def frame(d):   # a caption's frame on art, all of it under a mask that is one box
    d.rectangle([640, 410, 760, 470], fill="black")
    d.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)


top, all_ = [470, 296, 570, 390], [297, 296, 690, 410]
for name, draw, box, h in (("a point of the outline", cusp, top, 14), ("an outline of short strokes", rays, top, 14), ("a frame's knobs", knobs, top, 14),
                           ("a stroke of the outline that runs on past its corner", overshoot, [470, 296, 570, 402], 14),
                           ("an outline of tufts", tufts, [500, 296, 530, 402], 14), ("a frame's low knobs beside large letters", low_knobs, [470, 296, 570, 402], 30),
                           ("the line between two joined balloons", joined, all_, 26), ("that line with a word on it", lettered, all_, 26),
                           ("a caption's frame", frame, [290, 290, 711, 431], 26)):
    px = outline_only(draw, box, h)
    check(px == 0, f"{name} under the text mask is no letter ({px} px taken)")

def standing(draw, box, h, free=3, ends=0, oval=False):
    """What line_letters takes of the letters `draw` puts on a balloon's outline -> (their pixels taken, all of them). `free` letters `h` px
    high stand free under the same mask `box`; the balloon's map ends `ends` px short of its outline."""
    import cv2
    p = pagekit.Page(1000, 1400, "ko")
    if oval:
        p.dr.ellipse([300, 330, 500, 390], fill="white", outline="black", width=5)
    else:
        p.dr.rectangle([300, 300, 700, 420], fill="white", outline="black", width=3)
    empty = np.array(p.im.convert("RGB")).astype(int)
    draw(p.dr)
    ink = np.abs(np.array(p.im.convert("RGB")).astype(int) - empty).sum(axis=2) > 90
    x0, y0 = (350, 350) if oval else (500, 380)
    for x in range(x0, x0 + free * (h + 4), h + 4):
        p.dr.rectangle([x, y0, x + h // 5, y0 + h - 1], fill="black")
        p.dr.rectangle([x, y0 + h // 2, x + h * 2 // 3, y0 + h // 2 + h // 5], fill="black")
    im_, inb, tm = np.array(p.im.convert("RGB")), np.zeros(ink.shape, np.uint8), np.zeros(ink.shape, bool)
    if oval:
        cv2.ellipse(inb, (400, 360), (95 - ends, 25), 0, 0, 360, 1, -1)
    else:
        inb[303 + ends:418 - ends, 303 + ends:698 - ends] = 1
    tm[box[1]:box[3], box[0]:box[2]] = True
    got = ip.line_letters(im_, tm, inb > 0, tm)
    return (0 if got is None else int((got & ink).sum())), int(ink.sum())


def initial(d):   # a fat initial with thin arms, a part of it one with the line
    d.rectangle([500, 303, 519, 347], fill="black")
    d.rectangle([520, 311, 545, 315], fill="black")
    d.rectangle([520, 329, 541, 333], fill="black")


def feet(d):      # two feet of one letter, one of them shorter
    d.rectangle([500, 303, 504, 320], fill="black")
    d.rectangle([510, 303, 514, 310], fill="black")


def at_the_end(d):   # a letter in the end of an oval balloon, farther out than its map reaches
    d.rectangle([303, 358, 331, 361], fill="black")
    d.rectangle([327, 350, 331, 369], fill="black")


def small(d):     # small letters beside a dark picture that touches the line, too
    for x in (500, 516, 532):
        d.rectangle([x, 303, x + 1, 313], fill="black")
        d.rectangle([x, 308, x + 7, 309], fill="black")


def beside(d):
    small(d)
    d.rectangle([570, 303, 639, 363], fill="black")


px, _all = standing(initial, [490, 296, 580, 402], 26)
check(px == 0, f"no half of a fat letter that is one with the line ({px} px taken)")
px, of = standing(feet, [490, 296, 580, 412], 26)
check(px == of, f"a letter's shorter foot goes with the longer one ({px} of {of} px)")
px, of = standing(at_the_end, [292, 338, 452, 383], 20, 4, 20, oval=True)
check(px >= 0.95 * of, f"a letter in a closed balloon goes also where the map ends well before the line ({px} of {of} px)")
(px, _all), (of, _) = standing(beside, [490, 296, 650, 402], 11, 4), standing(small, [490, 296, 560, 402], 11, 4)
check(px == of > 0, f"small letters go also beside something large under their mask ({px} of {of} px)")


def word(d):      # a short letter, a mark with a soft brown edge beside it
    d.rectangle([500, 303, 501, 313], fill="black")
    d.rectangle([500, 308, 505, 309], fill="black")
    d.rectangle([507, 303, 508, 307], fill="black")
    d.rectangle([509, 303, 509, 307], fill=(190, 150, 60))


def one_corner(d):   # ... and a corner of the outline outside the mask
    word(d)
    d.polygon([(521, 303), (531, 303), (521, 312)], fill="black")


(px, _all), (alone, of) = standing(one_corner, [490, 296, 516, 402], 11, 1), standing(word, [490, 296, 516, 402], 11, 1)
check(px == alone == of, f"a small soft mark goes with the letter beside it on the line, also near one corner of the outline ({px}, {alone} of {of} px)")



def along(h=26, line=5):
    """A closed balloon with a letter in its left end: a stroke runs along the outline, 2 px off it, joined to it by two short ones."""
    p = pagekit.Page(1000, 1400, "ko")
    p.dr.rounded_rectangle([300, 300, 700, 400], 30, fill="white", outline="black", width=line)
    x, y = 300 + line, 338
    for box in ((x, y, x + 17, y + 2), (x + 2, y, x + 4, y + 13), (x + 15, y, x + 17, y + 13), (x + 9, y + 11, x + 11, y + h - 1), (x, y + h - 3, x + 22, y + h - 1)):
        p.dr.rectangle(box, fill="black")
    p.dr.rectangle([350, y, 352, y + h - 1], fill="black")
    p.dr.rectangle([350, y + 10, 364, y + 12], fill="black")
    p.blab[300 + line:401 - line, 309:690] = 1
    p.blab[y - 4:y + h + 4, 309:319] = 0
    p.bubbles.append({"bbox": [300, 300, 700, 400], "score": 0.9, "paper": True})
    box = [298, y - 4, 370, y + h + 4]
    p.tlab[box[1]:box[3], box[0]:box[2]] = 1
    lay = {"w": 1000, "h": 1400, "blocks": [{"id": 1, "bbox": box, "bubble": 0, "kind": "text", "lines": [box]}], "bubbles": p.bubbles,
           "units": [{"id": 1, "blocks": [1], "bubble": 0, "kind": "text", "bbox": box}]}
    return np.array(p.im.convert("RGB")), lay, p.tlab.astype(np.int32), p.blab.astype(np.int32), np.s_[y - 4:y + h + 4, x:x + 60], np.s_[y - 4:y + h + 4, 300:x]


im_, lay_, tl_, bl_, where, line_ = along()
out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
left = int((out[where].max(axis=2) < 120).sum())
check(left == 0 and (out[line_].max(axis=2) < 120).all(), f"a letter with a stroke along the line leaves no stubs on it ({left} px left), and the line is whole")

# a drawn box that was taken for a balloon has a rule of its own for its line (box_lines): what stands on the line is asked for there too, but the
# rules that clean the line itself after the fill are not
for taken in (False, True):
    im_, lay_, tl_, bl_, where, line_ = along()
    lay_["bubbles"][0]["taken"] = taken
    asked, real = [], {n: getattr(ip, n) for n in ("line_letters", "halved_letters", "line_stubs", "edge_letters")}
    for n, f in real.items():
        setattr(ip, n, lambda *a, _n=n, _f=f: (asked.append(_n if _n != "edge_letters" or a[8] is not None else "edge_letters, as before"), _f(*a))[1])
    try:
        ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
    finally:
        for n, f in real.items():
            setattr(ip, n, f)
    want = ["edge_letters, as before", "halved_letters", "line_letters"] if taken else ["edge_letters", "halved_letters", "line_letters", "line_stubs"]
    check(sorted(asked) == want, f"the rules for letters on an outline are asked for {'a drawn box, not those for the line' if taken else 'a balloon'} ({sorted(asked)})")
# what line_stubs finds is painted wherever its letters lay, also past the edge of the balloon's map
im_, lay_, tl_, bl_, where = on_the_line(5, 14, 3, 0, (30, 60, 160))
named, real = [], ip.line_stubs
_t, off_, rims_, _s, _p = ip.outline_cuts(im_, lay_, tl_, bl_, [1], np.zeros(bl_.shape, bool))
ip.line_stubs = lambda *a: (named.append(off_ & ~rims_ & (bl_ == 0) & a[2]), named[0])[1]
try:
    out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
finally:
    ip.line_stubs = real
check(len(named) == 1 and named[0].sum() > 20 and (out[named[0]].min(axis=1) > 235).all(),
      f"a stub on the line goes also past the edge of the balloon's map ({int((out[named[0]].min(axis=1) <= 235).sum())} of {int(named[0].sum())} px left)")


def ends(drawn=True, again=None, top=305):
    """A balloon's outline under a text mask with the end of an erased letter's stroke on it, and (`drawn`) a point of the line itself that
    no letter went on from; `again`: the place the eraser model painted; `top`: the map's upper edge -> (their pixels taken by line_stubs, of the letter's end, of the point)."""
    p = pagekit.Page(1000, 1400, "ko")
    p.dr.rounded_rectangle([300, 300, 700, 400], 30, fill="white", outline="black", width=5)
    if drawn:
        p.dr.rectangle([440, 305, 443, 309], fill="black")
    p.dr.rectangle([400, 305, 403, 340], fill="black")
    p.dr.rectangle([404, 320, 416, 323], fill="black")
    im_ = np.array(p.im.convert("RGB"))
    out_ = im_.copy()
    out_[309:345, 396:420] = 255   # (the letter was painted over from 4 px below the line on)
    tm, inb = np.zeros(im_.shape[:2], bool), np.zeros(im_.shape[:2], bool)
    tm[298:346, 392:452] = True
    inb[top:396, 330:670] = True
    red = np.zeros(tm.shape, bool)
    if again:
        red[again] = True
    got = ip.line_stubs(out_, im_, tm, inb, np.array([255, 255, 255]), red)
    got = np.zeros(tm.shape, bool) if got is None else got
    return int(got[305:309, 400:404].sum()), int(got[305:310, 440:444].sum())


(stub_, point), (alone, _) = ends(), ends(False)
check(stub_ == alone >= 12 and point == 0, f"the end of an erased letter goes from the line, a point of the line itself beside it stays ({stub_}, {alone} of 16 px; {point} of 20 px taken)")
part, whole = ends(again=np.s_[300:307, :])[0], ends(again=np.s_[300:312, :])[0]
check(part == stub_ and whole == 0, f"... an end the eraser model drew itself is the drawing (a frame's corner, a ray) and stays; one half in its place goes ({whole} and {part} px taken)")


inside, off = ends()[0], ends(top=330)[0]
check(inside >= 12 and off == 0, f"... nor does an end off the balloon's map go, where the picture lies under the mask ({inside} and {off} px taken)")


def pieces(broken):
    """What halved_letters takes of a balloon's upper outline (`broken`: into pieces, as in an old print; its map reaches over it), under a
    text mask with a letter 2 px clear of it that a cut at the outline halves -> (px of the outline, px of the letter, all of the letter's)."""
    p = pagekit.Page(1000, 1400, "ko")
    p.dr.rectangle([300, 300, 700, 420], fill="white", outline="black", width=4)
    if broken:
        for x in range(330, 680, 40):
            p.dr.rectangle([x, 300, x + 2, 303], fill="white")
    p.dr.rectangle([480, 306, 483, 325], fill="black")
    p.dr.rectangle([480, 314, 492, 317], fill="black")
    for x in (510, 540):
        p.dr.rectangle([x, 330, x + 3, 349], fill="black")
        p.dr.rectangle([x, 338, x + 12, 341], fill="black")
    im_ = np.array(p.im.convert("RGB"))
    tm, inb, cut = (np.zeros(im_.shape[:2], bool) for _ in range(3))
    tm[290:352, 380:570], inb[301:417, 304:697], cut[290:310, 370:580] = True, True, True
    got = ip.halved_letters(im_, tm, inb, cut)
    got = np.zeros(tm.shape, bool) if got is None else got
    ink = im_.max(axis=2) < 120
    return int((got & ink)[300:304].sum()), int((got & ink)[306:].sum()), int(ink[306:326, 480:493].sum())


for broken in (False, True):
    line, px, of = pieces(broken)
    check(line == 0 and px == of, f"... of {'a broken' if broken else 'an'} outline nothing goes with them ({line} px of it; {px} of {of} px of the letter)")


def knobbed(free):
    """A caption's frame with small knobs on its inside, letters `free` px under them."""
    p = pagekit.Page(1000, 1400, "ko")
    p.dr.rectangle([300, 300, 700, 400], fill="white", outline="black", width=4)
    for x in range(340, 680, 40):
        p.dr.rectangle([x - 3, 304, x + 3, 307], fill="black")
    drawn = np.array(p.im.convert("RGB")).max(axis=2) < 120
    y = 308 + free
    for x in range(330, 660, 20):
        p.dr.rectangle([x, y, x + 2, y + 13], fill="black")
        p.dr.rectangle([x, y + 6, x + 11, y + 8], fill="black")
    p.blab[309:396, 305:696] = 1
    p.bubbles.append({"bbox": [300, 300, 700, 400], "score": 0.9, "paper": True})
    box = [326, 300, 676, y + 17]
    p.tlab[box[1]:box[3], box[0]:box[2]] = 1
    lay = {"w": 1000, "h": 1400, "blocks": [{"id": 1, "bbox": box, "bubble": 0, "kind": "text", "lines": [box]}], "bubbles": p.bubbles,
           "units": [{"id": 1, "blocks": [1], "bubble": 0, "kind": "text", "bbox": box}]}
    return np.array(p.im.convert("RGB")), lay, p.tlab.astype(np.int32), p.blab.astype(np.int32), drawn, np.s_[y:y + 15, 326:676]


for free in (2, 3, 5):
    im_, lay_, tl_, bl_, drawn, where = knobbed(free)
    out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], rows_on)
    lost, left = int((drawn & (out.max(axis=2) >= 120)).sum()), int((out[where].max(axis=2) < 120).sum())
    check(lost == 0 and left == 0, f"letters {free} px under a frame's knobs go, the frame and its knobs stay ({lost} px of them lost, {left} px of the letters left)")


def dark_model(c, k):
    """in the eraser model's place: whatever it is asked for turns dark"""
    y = c.copy()
    y[k > 0] = 20
    return y


worst = []
for line, h, s_, gap in ((3, 9, 2, 8), (5, 14, 3, 8), (5, 20, 5, 4)):
    im_, lay_, tl_, bl_, where = on_the_line(line, h, s_, gap)
    grain = np.random.default_rng(5).integers(0, 34, im_.shape)   # (a grainy print)
    im_ = np.clip(im_.astype(int) - np.where(bl_[..., None] > 0, grain, 0), 0, 255).astype(np.uint8)
    out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ == 1, 5), [1], dark_model)
    worst.append(int((out[where][2:].max(axis=2) < 120).sum()))
check(max(worst) == 0, f"letters on the line get the balloon's paper, the eraser model is not asked for them (dark px it left there: {worst})")

# ---- 4. a burst on dark art that the balloon map missed: letters go, outline and white inside stay, no LaMa there
p = pagekit.Page(520, 360, "en")
arr = np.array(p.im)
arr[:, :] = (40, 40, 40)
arr[::6, :] = (200, 200, 200)                                                 # striped dark art
p.im.paste(Image.fromarray(arr))
pts = []
for k in range(24):
    a = 2 * np.pi * k / 24
    r = 150 if k % 2 == 0 else 105
    pts.append((260 + r * np.cos(a), 180 + 0.7 * r * np.sin(a)))
p.dr.polygon(pts, fill="white", outline="black")
p.dr.line(pts + [pts[0]], fill="black", width=3)
let = draw_text(p, (260, 165), "WHAM", size=30, anchor="mm") | draw_text(p, (260, 200), "BANG!", size=30, anchor="mm")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 40, lb[1] - 30, lb[2] + 40, lb[3] + 30], None, None)   # the mask is the whole box
bm = Image.new("L", (520, 360), 0)
ImageDraw.Draw(bm).polygon(pts, fill=1)
burst = np.array(bm) > 0
job, src, clean = run(p, "erase_burst", {u: {"tr": "x"}})
check(dark(clean)[let].sum() <= 3, f"burst off the map: letters gone ({int(dark(clean)[let].sum())} px left)")
outline = dark(src) & dilate(burst, 4) & ~burst
check(outline.sum() > 300 and (np.abs(clean - src).sum(axis=2)[outline] == 0).mean() > 0.98,
      f"burst off the map: its outline stays ({int((np.abs(clean - src).sum(axis=2)[outline] > 0).sum())} px changed)")
white = burst & ~dilate(let, 4) & ~dark(src)
check((np.abs(clean - src).sum(axis=2)[white] <= 30).mean() > 0.98, "burst off the map: its white inside stays white")
art = ~dilate(burst, 6)
check((np.abs(clean - src).sum(axis=2)[art] == 0).all(), "burst off the map: the art around it is untouched")

# ---- 4b. an open burst (no closed paper) whose "!" touches its outline at a point: the "!" goes, the outline stays
p = pagekit.Page(520, 300, "en")
let = draw_text(p, (260, 120), "ZAP!", size=40, anchor="mm")
lb = bbox_of(let)
excl = let & (xx[:300, :520] >= lb[2] - 12)                                   # the "!" (the last letters' columns)
eb = bbox_of(excl)
cx = (eb[0] + eb[2]) // 2
p.dr.line([(0, lb[3] + 14), (519, lb[3] + 14)], fill="black", width=3)        # the outline, off the page's edges
p.dr.line([(cx, eb[3] - 1), (cx, lb[3] + 14)], fill="black", width=2)         # a spike up to the "!" (one blob with it)
u = add_block(p, [lb[0] - 8, lb[1] - 8, lb[2] + 8, lb[3] + 6], None, None)    # the mask is the whole box
job, src, clean = run(p, "erase_joined", {u: {"tr": "x"}})
check(dark(clean)[let].sum() <= 0.03 * let.sum(), f"letter joined to an outline: the letters go, the joined one too "
      f"({int(dark(clean)[let].sum())} of {int(let.sum())} px left)")
oline = np.zeros((300, 520), bool)
oline[lb[3] + 12:lb[3] + 17, :] = True
oline &= dark(src) & ~dilate(let, 4)
check(oline.sum() > 1000 and dark(clean)[oline].mean() > 0.99, "letter joined to an outline: the outline stays")

# ---- 5. a frame line crossing a caption's box on plain paper stays; the letters go
p = pagekit.Page(500, 260, "en")
let = draw_text(p, (110, 120), "CAPTION WORDS")
p.dr.line([(60, 150), (460, 150)], fill="black", width=3)                     # a frame line through the box's bottom
lb = bbox_of(let)
u = add_block(p, [lb[0] - 10, lb[1] - 10, lb[2] + 10, 160], None, None)
job, src, clean = run(p, "erase_frame", {u: {"tr": "x"}})
line = np.zeros((260, 500), bool)
line[148:153, 60:461] = True
line &= dark(src)
check(dark(clean)[let].sum() <= 3, f"frame line through a caption: letters gone ({int(dark(clean)[let].sum())} px left)")
check(line.sum() > 800 and dark(clean)[line].mean() > 0.99, f"frame line through a caption: the line stays "
      f"({int((~dark(clean)[line]).sum())} of {int(line.sum())} px lost)")

# ---- 6. outlined letters (white, thick dark outline) on green art, taken for a paper balloon: the outline goes too
p = pagekit.Page(400, 240, "en")
arr = np.array(p.im)
arr[:] = (110, 170, 90)
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (200, 120), "GO GO", size=48, fill="white", anchor="mm", stroke=4, stroke_fill="black")
body = let & (np.array(p.im).sum(axis=2) > 600)
bi = add_map(p, dilate(body, 1))
u = add_block(p, bbox_of(let), dilate(body, 1), bi)                          # the box holds the outline, the mask not
job, src, clean = run(p, "erase_outlined", {u: {"tr": "x"}})
blk = (src.sum(axis=2) < 150) & let
check(blk.sum() > 300 and (clean.sum(axis=2)[blk] < 150).sum() <= 0.02 * blk.sum(),
      f"outlined letters: the dark outline is erased ({int((clean.sum(axis=2)[blk] < 150).sum())} of {int(blk.sum())} px left)")

# ---- 6aa. MissedText slice 4: an outlined caption's erase band must stop at its letters. A box WIDER than the lettering
# (the layout model often gives one) used to band the box's whole length, wiping the drawing beside the caption (the
# page-6 smudge). The drawing here is a separate dark shape to the right of the letters, in the same rows.
p = pagekit.Page(420, 260, "en")
arr = np.array(p.im)
arr[:] = (200, 175, 130)                       # plain art ground: no balloon
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (140, 130), "GO GO", size=44, fill="white", anchor="mm", stroke=4, stroke_fill="black")
body = let & (np.array(p.im).sum(axis=2) > 600)
dr = ImageDraw.Draw(p.im)
art = np.zeros((p.H, p.W), bool)               # a drawn shape beside the caption, clear of its letters
dr.rectangle([300, 100, 400, 170], outline=(20, 20, 20), width=5)
art[100:171, 300:401] = (np.array(p.im).sum(axis=2)[100:171, 300:401] < 250)
u = add_block(p, [80, 90, 420, 180], dilate(body, 1), None)     # the model's box: much wider than the letters
# (the mask is the letters' FILL, as the layout model gives it — the outline being needed for the outlined path)
job, src, clean = run(p, "erase_band_wide", {u: {"tr": "x"}})
left = int((clean.sum(axis=2)[art] < 250).sum())
check(art.sum() > 500 and left >= 0.9 * int(art.sum()),
      f"a box wider than an outlined caption does not wipe the drawing beside it ({left} of {int(art.sum())} px of the "
      f"drawing left)")
# the caption's own letters ARE erased: the paper fill leaves the ground's own colour where their white fill was
left_white = int((clean.sum(axis=2)[body] > 600).sum())
check(left_white <= 0.02 * int(body.sum()),
      f"and the caption's own letters are still erased, as before ({left_white} of {int(body.sum())} px of their white "
      f"fill left)")

# ---- 6b. the same letters on art with no balloon: their dark outline is no "paper" (no black fill over them)
p = pagekit.Page(400, 240, "en")
arr = np.array(p.im)
arr[:] = (200, 170, 120)
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (200, 120), "GO GO", size=48, fill="white", anchor="mm", stroke=4, stroke_fill="black")
body = let & (np.array(p.im).sum(axis=2) > 600)
u = add_block(p, bbox_of(let), dilate(body, 1), None)
job, src, clean = run(p, "erase_outlined_art", {u: {"tr": "x"}})
check((clean.sum(axis=2)[let] < 150).sum() <= 0.02 * let.sum(),
      f"outlined letters on art: no dark blob left ({int((clean.sum(axis=2)[let] < 150).sum())} of {int(let.sum())} px dark)")

# ---- 7. a kept piece beside an erased one is never touched; 8. the erase report names ink left
p = pagekit.Page(600, 300, "en")
p.dr.ellipse([30, 40, 290, 260], outline="black", width=3)
p.dr.ellipse([310, 40, 570, 260], outline="black", width=3)
gone = draw_text(p, (80, 150), "ERASE ME")
keep = draw_text(p, (360, 150), "KEEP ME")
inA = ((xx[:300, :600] - 160) / 128.0) ** 2 + ((yy[:300] - 150) / 108.0) ** 2 <= 1
inB = ((xx[:300, :600] - 440) / 128.0) ** 2 + ((yy[:300] - 150) / 108.0) ** 2 <= 1
ba, bb2 = add_map(p, inA, paper=False), add_map(p, inB, paper=False)
uA = add_block(p, bbox_of(gone), dilate(gone, 1), ba)
uB = add_block(p, bbox_of(keep), dilate(keep, 1), bb2)
job, src, clean = run(p, "erase_kept", {uA: {"tr": "x"}, uB: {"tr": "x", "keep": True}})
check(dark(clean)[gone].sum() <= 3, "kept beside erased: the erased piece is gone")
zone = dilate(keep, 6)
check((np.abs(clean - src).sum(axis=2)[zone] == 0).all(), "kept beside erased: the kept piece is untouched")
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"]
check(str(uA) in rep and rep[str(uA)]["ink"] == 0 and "fault" not in rep[str(uA)] and str(uB) not in rep,
      f"erase report: the erased piece is clean, the kept one not listed ({rep})")
# the same page with the letters left (a clean picture = the source): the report names the fault
lay = json.load(open(os.path.join(job, "layout", "001.json")))
r2 = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src.astype(np.uint8), src.astype(np.uint8))["units"]
check(r2[str(uA)].get("fault") == "ink_left" and r2[str(uA)]["ink"] >= ip.INK_FAULT,
      f"erase report: letters left are named ink_left ({r2[str(uA)]})")

# ---- 9. a caption on plain paper with no balloon, its mask grown past the box: a face drawn just above it (its outline
# touching the mask) and a big red number beside it stay; only the letters go
p = pagekit.Page(600, 320, "en")
let = draw_text(p, (60, 220), "PAY NOW", size=22)
lb = bbox_of(let)
p.dr.ellipse([lb[0] + 10, lb[1] - 150, lb[0] + 130, lb[1] - 4], outline="black", width=3)        # a face
for ex in (lb[0] + 45, lb[0] + 95):
    p.dr.ellipse([ex - 6, lb[1] - 100, ex + 6, lb[1] - 86], fill="black")                    # its eyes
p.dr.arc([lb[0] + 50, lb[1] - 70, lb[0] + 90, lb[1] - 40], 20, 160, fill="black", width=3)    # its mouth
num = draw_text(p, (lb[2] + 6, 220), "738", size=44, fill=(210, 20, 20))                    # a price beside it
u = add_block(p, [lb[0] - 2, lb[1] - 2, lb[2] + 2, lb[3] + 2], dilate(let, 6), None)
job, src, clean = run(p, "erase_face", {u: {"tr": "x"}})
changed = np.abs(clean - src).sum(axis=2) > 30
face = dark(src) & ~dilate(let, 8) & (yy[:320, :600] < lb[1] - 10)
check(dark(clean)[let].sum() <= 0.03 * let.sum(), f"caption beside a face: letters gone ({int(dark(clean)[let].sum())} px left)")
check(face.sum() > 500 and not changed[face].any(), f"caption beside a face: the face is untouched "
      f"({int(changed[face].sum())} of {int(face.sum())} px changed)")
check(num.sum() > 300 and changed[num].mean() < 0.03, f"caption beside a number: the number stays "
      f"({int(changed[num].sum())} of {int(num.sum())} px changed)")

# ---- 10. white letters in a black outline, no balloon, their outline joined to a frame line, the mask the whole box
# (a found piece): erased, outline too; the line away from the letters stays
p = pagekit.Page(560, 260, "en")
p.dr.line([(0, 150), (559, 150)], fill="black", width=3)
let = draw_text(p, (280, 128), "DING DONG", size=48, fill="white", anchor="mm", stroke=4, stroke_fill="black")
lb = bbox_of(let)
u = add_block(p, [lb[0], lb[1], lb[2], lb[3]], None, None)
job, src, clean = run(p, "erase_outl_line", {u: {"tr": "x"}})
blk = dark(src) & let
check(blk.sum() > 500 and dark(clean)[blk].sum() <= 0.03 * blk.sum(), f"outlined letters joined to a line: the outline "
      f"is erased ({int(dark(clean)[blk].sum())} of {int(blk.sum())} px left)")
far = dark(src) & ~dilate(let, 8) & (np.abs(yy[:260, :560] - 150) <= 2)
check(far.sum() > 300 and dark(clean)[far].mean() > 0.99, "outlined letters joined to a line: the line stays")
r3 = ip.erase_report(job, "001", json.load(open(os.path.join(job, "layout", "001.json"))), {"src": "en", "dst": "ko"},
                     src.astype(np.uint8), src.astype(np.uint8))["units"][str(u)]
check(r3.get("fault") in ("not_erased", "ink_left") and r3.get("same", 0) >= ip.SAME_FAULT,
      f"erase report: a piece left as it was is a fault ({r3})")

# ---- 11. dark letters on a coloured band (a sash) over a body of another colour, no balloon: erased (LaMa), not
# kept as a "line" crossing the box
p = pagekit.Page(420, 260, "en")
arr = np.array(p.im)
arr[:] = (100, 170, 200)
arr[100:160, :] = (250, 230, 120)
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (210, 130), "HELP SAVE", size=28, fill=(170, 20, 20), anchor="mm")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 4, lb[1] - 4, lb[2] + 4, lb[3] + 4], dilate(let, 2), None)
job, src, clean = run(p, "erase_sash", {u: {"tr": "x"}})
gone = (np.abs(clean - src).sum(axis=2) > 60)[let].mean()
check(gone > 0.95, f"letters on a band of colour: erased ({gone:.2f} of the letter px changed)")
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
check(rep.get("same", 1) < ip.SAME_FAULT and rep.get("fault") != "not_erased", f"erase report: an erased piece on art "
      f"is no fault ({rep})")

# ---- 12. dark letters with a white halo running from white paper onto screentone, no balloon: the part on the tone is
# LaMa's (a paper fill there leaves the halo as a white blot), the part on paper is filled
p = pagekit.Page(600, 200, "en")
arr = np.array(p.im)
tone = np.zeros((200, 600), bool)
tone[:, 300:] = ((np.arange(200)[:, None] % 3) < 2) & ((np.arange(600)[None, 300:] % 3) < 2)   # 2x2 dots every 3 px
arr[tone] = (60, 60, 60)
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (80, 100), "WORDS ON TONE", size=40, stroke=4, stroke_fill="white")
body = let & dark(np.array(p.im).astype(int))
u = add_block(p, bbox_of(let), dilate(body, 2), None)
job, src, clean = run(p, "erase_tone", {u: {"tr": "x"}})
on_tone = body & (xx[:200, :600] >= 310)
check(on_tone.sum() > 200 and dark(clean)[on_tone].mean() < 0.05, f"letters running onto screentone: erased there "
      f"({int(dark(clean)[on_tone].sum())} of {int(on_tone.sum())} px left)")
white_blot = on_tone & (clean.sum(axis=2) >= 750)
check(white_blot.sum() <= 0.1 * on_tone.sum(), f"letters running onto screentone: no flat white blot on the tone "
      f"({int(white_blot.sum())} of {int(on_tone.sum())} px pure white)")

# ---- 13. an unsure sound effect kept by the erase (no translation yet) that the translation then letters: named by
# unerased, so the page is erased again before it is lettered
p = pagekit.Page(600, 300, "en")
p.dr.ellipse([30, 40, 290, 260], outline="black", width=3)
said = draw_text(p, (80, 150), "HELLO")
bang = draw_text(p, (380, 150), "BANG", size=40)
inA = ((xx[:300, :600] - 160) / 128.0) ** 2 + ((yy[:300] - 150) / 108.0) ** 2 <= 1
uA = add_block(p, bbox_of(said), dilate(said, 1), add_map(p, inA, paper=False))
uS = add_block(p, bbox_of(bang), dilate(bang, 1), None, kind="sfx", src="BANG")
p.units[-1]["low"] = True
job, src, clean = run(p, "erase_unsure", {uA: {"tr": "x"}}, {"src": "en", "dst": "ko", "sfx": True})
check(ip.unerased(job, "001") == [], f"unsure sound effect not translated yet: nothing to erase again ({ip.unerased(job, '001')})")
pagekit.write_trans(job, {uA: {"tr": "x"}, uS: {"tr": "탕", "keep": False}})
check(ip.unerased(job, "001") == [uS], f"unsure sound effect lettered after the erase kept it: named "
      f"({ip.unerased(job, '001')})")
pagekit.write_trans(job, {uA: {"tr": "x"}, uS: {"tr": "탕", "keep": True}})
check(ip.unerased(job, "001") == [], "unsure sound effect kept: nothing to erase again")
# a lettered piece none of whose blocks is in the layout (no box to erase): never named, or the page would be erased
# again at every edit
lp = os.path.join(job, "layout", "001.json")
with open(lp, encoding="utf-8") as fh:
    lay_ = json.load(fh)
lay_["units"].append({"id": 99, "blocks": [999], "kind": "text", "bubble": None, "bbox": [10, 10, 60, 40], "src": "HI"})
with open(lp, "w", encoding="utf-8") as fh:
    json.dump(lay_, fh)
pagekit.write_trans(job, {uA: {"tr": "x"}, uS: {"tr": "탕", "keep": True}, 99: {"tr": "안녕", "keep": False}})
check(ip.unerased(job, "001") == [], f"a piece without known blocks: nothing to erase again ({ip.unerased(job, '001')})")

# ---- 14. a sound effect drawn over art (yellow ground, a face with a hat under it), its mask the whole box: LaMa gets
# the letters' strokes, the face and the hat inside the box stay
p = pagekit.Page(520, 320, "en")
arr = np.array(p.im)
arr[:] = (240, 220, 80)
p.im.paste(Image.fromarray(arr))
p.dr.ellipse([200, 150, 300, 290], fill=(235, 190, 160), outline="black", width=3)            # a face
p.dr.polygon([(190, 165), (310, 165), (285, 120), (215, 120)], fill=(200, 190, 170), outline="black")   # its hat
p.dr.line([(190, 165), (310, 165)], fill="black", width=3)
for ex in (232, 268):
    p.dr.ellipse([ex - 5, 200, ex + 5, 210], fill="black")
let = draw_text(p, (260, 70), "KLONK", size=64, fill=(30, 40, 30), anchor="mm")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 30, lb[1] - 20, lb[2] + 30, 230], None, None, kind="sfx", src="KLONK")
job, src, clean = run(p, "erase_sfx_art", {u: {"tr": "x"}}, {"src": "en", "dst": "ko", "sfx": True})
changed = np.abs(clean - src).sum(axis=2) > 30
art = (yy[:320, :520] >= 118) & ~dilate(let, 6)
check(dark(clean)[let].sum() <= 0.03 * let.sum(), f"sound effect over art: letters gone "
      f"({int(dark(clean)[let].sum())} of {int(let.sum())} px left)")
check(changed[art].mean() < 0.01, f"sound effect over art: the face and the hat in its box stay "
      f"({int(changed[art].sum())} of {int(art.sum())} px changed)")

# ---- 15. a piece off the balloon map whose mask is its whole box, the box spanning a small balloon and the drawing
# beside it (a head with a light hat): only the balloon's inside is erased (its letters, also a first line drawn into
# the outline), the head, the hat and the outline stay
p = pagekit.Page(520, 300, "en")
arr = np.array(p.im)
arr[:] = (240, 190, 170)
p.im.paste(Image.fromarray(arr))
p.dr.ellipse([40, 60, 260, 200], fill="white", outline="black", width=3)                     # the balloon
let = draw_text(p, (90, 120), "WAIT, IS", size=22) | draw_text(p, (80, 155), "THAT SO", size=22)
p.dr.ellipse([270, 150, 350, 260], fill=(235, 190, 160), outline="black", width=3)           # a head
p.dr.polygon([(255, 165), (365, 165), (340, 120), (280, 120)], fill=(245, 240, 225), outline="black")   # its hat
p.dr.line([(255, 165), (365, 165)], fill="black", width=3)
u = add_block(p, [70, 95, 360, 200], None, None)
job, src, clean = run(p, "erase_box_balloon", {u: {"tr": "x"}})
changed = np.abs(clean - src).sum(axis=2) > 30
inside = ((xx[:300, :520] - 150) / 107.0) ** 2 + ((yy[:300] - 130) / 67.0) ** 2 <= 1
check(dark(clean)[let].sum() <= 0.03 * let.sum(), f"box over a balloon and a head: the letters go "
      f"({int(dark(clean)[let].sum())} of {int(let.sum())} px left)")
art = ~dilate(inside, 4) & (yy[:300, :520] >= 95) & (yy[:300, :520] < 200) & (xx[:300, :520] < 360)
check(art.sum() > 5000 and changed[art].mean() < 0.01, f"box over a balloon and a head: the drawing beside the balloon "
      f"stays ({int(changed[art].sum())} of {int(art.sum())} px changed)")
oline = dark(src) & dilate(inside, 4) & ~inside & ~dilate(let, 2)
check(oline.sum() > 300 and dark(clean)[oline].mean() > 0.98, "box over a balloon and a head: the outline stays")

# ---- 16. a balloon whose map stops short of its left end, with art against its outline there: the first letters of a
# line, beside the map and off it, go (the reader's mask holds them); the outline and the art stay
p = pagekit.Page(500, 320, "en")
p.dr.ellipse([-80, 100, 75, 260], fill=(120, 60, 30))                                          # hair against the balloon
p.dr.ellipse([60, 40, 440, 280], fill="white", outline="black", width=3)
first = draw_text(p, (72, 150), "WE")                                                  # two letters left of the map
rest = draw_text(p, (112, 150), "LL THEN") | draw_text(p, (110, 190), "PLANS AHEAD")
inside = ((xx[:320, :500] - 250) / 186.0) ** 2 + ((yy[:320] - 160) / 116.0) ** 2 <= 1
bi = add_map(p, inside & (xx[:320, :500] > 108))
u = add_block(p, bbox_of(first | rest), dilate(first | rest, 1), bi)
job, src, clean = run(p, "erase_short_map", {u: {"tr": "x"}})
check(first.sum() > 80 and dark(clean)[first].sum() <= 0.05 * first.sum(), f"letters beside a balloon map that stops "
      f"short: erased ({int(dark(clean)[first].sum())} of {int(first.sum())} px left)")
oline = dark(src) & ~inside & ~dilate(first, 2)
check(oline.sum() > 1000 and dark(clean)[oline].mean() > 0.99, "letters beside a short balloon map: outline and art stay")


# ---- 17 … 19. a line written on a small plain box inside the art (a sign, a name tag, a chat bubble on a drawn phone):
# only the letters go, in the box's own colour; the box, its frame and the art around it stay, and LaMa (which greys what
# it is given here) is never asked. Each with a mask that is the whole box (no letter shapes) and with a mask of letter
# shapes.
def box_checks(name, res, uids, let, ground, colour, frame, art, lama=False):
    """Check a box on an erased page (`res` = run(...)): `let` its letters, `ground` its plain ground away from them,
    `colour` that ground's colour, `frame` its frame (or None), `art` what lies around it."""
    job, src, clean = res
    changed = np.abs(clean - src).sum(axis=2) > 36
    gone = (np.abs(clean - np.asarray(colour)).sum(axis=2) <= 60)[let].mean()
    check(let.sum() > 150 and gone > 0.97, f"{name}: the letters go, in the box's colour ({gone:.3f} of {int(let.sum())} px)")
    check(ground.sum() > 500 and changed[ground].mean() < 0.02, f"{name}: the box's ground stays "
          f"({int(changed[ground].sum())} of {int(ground.sum())} px changed)")
    if frame is not None:
        check(frame.sum() > 100 and changed[frame].mean() < 0.02, f"{name}: its frame stays "
              f"({int(changed[frame].sum())} of {int(frame.sum())} px changed)")
    check(changed[art].mean() < 0.002, f"{name}: the art around it is untouched ({int(changed[art].sum())} px changed)")
    if not lama:
        check(not lama_masks, f"{name}: LaMa is not asked ({len(lama_masks)} calls, {sum(int(m.sum()) for m in lama_masks)} px)")
    rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"]
    check(all("fault" not in rep[str(u)] for u in uids), f"{name}: the erase report names no fault ({rep})")


def textured(p, base, seed):
    """A striped, grainy ground over the whole page (drawn art: nothing an exact paper fill may be used on)."""
    rng = np.random.default_rng(seed)
    arr = np.zeros((p.H, p.W, 3), int) + np.asarray(base)
    arr[::5] -= 20
    arr += rng.integers(-10, 11, arr.shape)
    p.im.paste(Image.fromarray(arr.clip(0, 255).astype(np.uint8)))


# ---- 17. a green sign with a darker frame and dark letters on a textured wall, cut by the page's edge with its last
# letter; the text box is wider than the sign (it holds the wall around it)
for kind in ("box", "letters"):
    p = pagekit.Page(420, 300, "en")
    textured(p, (180, 150, 120), 17)
    p.dr.rectangle([250, 60, 440, 130], fill=(150, 220, 110), outline=(60, 130, 50), width=4)
    let = draw_text(p, (300, 95), "DEPOT 12", size=30, fill=(40, 110, 40))
    inside = np.zeros((300, 420), bool)
    inside[64:127, 254:] = True
    frame = np.zeros((300, 420), bool)
    frame[60:131, 250:] = True
    frame &= ~inside
    art = np.ones((300, 420), bool)
    art[56:135, 246:] = False
    u = add_block(p, [240, 50, 420, 140], None if kind == "box" else dilate(let, 2), None)
    check(let[:, -1].any(), "sign cut by the page's edge: its last letter is cut too (the made-up page)")
    box_checks(f"sign on a wall, mask = {kind}", run(p, "erase_sign", {u: {"tr": "x"}}), [u], let,
               inside & ~dilate(let, 4), (150, 220, 110), frame, art)

# ---- 18. a light name tag with a thin dark frame on dark cloth, its digits written by hand: (a) the reader made it a
# paper box and the text mask covers that whole box; (b) the box's map holds the frame and a rim of cloth round the
# tag, the mask is the tag itself; (c) the paper box of (a) with a mask of letter shapes; (d, e) no paper box at all
# (off the map)
for kind in ("paper box, mask = box", "paper box with a rim of cloth, mask = box", "paper box, mask = letters",
             "off the map, mask = box", "off the map, mask = letters"):
    p = pagekit.Page(460, 300, "en")
    arr = np.zeros((300, 460, 3), np.uint8) + np.array((30, 32, 50), np.uint8)
    arr[:, 300:] = (36, 38, 58)                                                # a fold of the cloth
    p.im.paste(Image.fromarray(arr))
    quad = [(100, 80), (360, 90), (356, 196), (104, 186)]                       # sewn on a little askew
    p.dr.polygon(quad, fill=(200, 198, 190))
    p.dr.line(quad + [quad[0]], fill=(20, 22, 38), width=2)
    let = draw_text(p, (128, 138), "40-917", size=56, fill=(25, 25, 40))
    tm_ = Image.new("L", (460, 300), 0)
    ImageDraw.Draw(tm_).polygon(quad, fill=1)
    tag = np.array(tm_) > 0
    paper_px = np.abs(np.array(p.im).astype(int) - (200, 198, 190)).sum(axis=2) < 30
    frame = dilate(tag, 2) & ~paper_px & ~dilate(let, 3)
    art = ~dilate(tag, 4)
    tb = bbox_of(tag)
    m = np.zeros((300, 460), bool)
    m[tb[1] - 2:tb[3] + 2, tb[0] - 2:tb[2] + 2] = True                         # (a mask larger than its text box)
    if "rim" in kind:
        bi = add_map(p, dilate(tag, 6))
        u = add_block(p, [tb[0] + 4, tb[1] + 6, tb[2] - 4, tb[3] - 6], tag & ~dilate(~tag, 1), bi)
    elif kind.startswith("paper box"):
        bi = add_map(p, tag & ~dilate(~tag, 2))
        u = add_block(p, [tb[0] + 4, tb[1] + 6, tb[2] - 4, tb[3] - 6], dilate(let, 2) if kind.endswith("letters") else m, bi)
    else:
        u = add_block(p, [tb[0] - 6, tb[1] - 6, tb[2] + 6, tb[3] + 6], dilate(let, 2) if kind.endswith("letters") else None,
                      None)
    box_checks(f"name tag on dark cloth, {kind}", run(p, "erase_tag", {u: {"tr": "x"}}), [u], let,
               tag & paper_px & ~dilate(let, 4), (200, 198, 190), frame, art)


# ---- 19. chat bubbles on a drawn phone's flat screen, tilted 13 degrees: two yellow ones read as one piece and a white
# one whose piece also holds a header line on the screen itself; the text boxes hold more of the screen than of the
# bubbles. The header line (on the screen, beside its bubble) goes too: its letters alone, the bubble is none of them
def tilted(size, draw, angle=13):
    """What `draw(ImageDraw)` paints on a transparent layer, turned by `angle` -> RGBA image."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw(ImageDraw.Draw(layer))
    return layer.rotate(-angle, resample=Image.BICUBIC, center=(size[0] // 2, size[1] // 2))


def chat_page(kind):
    from transapp.worker import fonts
    p = pagekit.Page(480, 420, "en")
    arr = np.zeros((420, 480, 3), np.uint8) + np.array((150, 186, 208), np.uint8)
    p.im.paste(Image.fromarray(arr))
    f = fonts.font("ja_gothic", 17, "en")
    bubbles = [((250, 235, 60), [200, 210, 360, 240], "what was that?"), ((250, 235, 60), [190, 246, 350, 276], "call me back"),
               ((253, 253, 253), [110, 110, 290, 140], "see you at nine")]
    head = (120, 84, "Mira K.")                                                   # a header line on the screen
    lets, quads, boxes_ = [], [], []
    for col, bb, text in bubbles:
        boxes_.append(np.array(tilted((480, 420), lambda d: d.rounded_rectangle(bb, radius=4, fill=col + (255,))))[..., 3] > 127)
        quads.append(np.array(tilted((480, 420), lambda d: d.rectangle([bb[0] + 6, bb[1] + 3, bb[2] - 6, bb[3] - 3],
                                                                         fill=(0, 0, 0, 255))))[..., 3] > 127)
        lay_ = tilted((480, 420), lambda d: d.rounded_rectangle(bb, radius=4, fill=col + (255,)))
        p.im.paste(lay_, (0, 0), lay_)
        txt = tilted((480, 420), lambda d: d.text((bb[0] + 12, (bb[1] + bb[3]) // 2), text, font=f, fill=(40, 40, 40, 255),
                                                  anchor="lm"))
        p.im.paste(txt, (0, 0), txt)
        lets.append(np.array(txt)[..., 3] > 60)
    txt = tilted((480, 420), lambda d: d.text(head[:2], head[2], font=f, fill=(50, 70, 90, 255), anchor="lm"))
    p.im.paste(txt, (0, 0), txt)
    hlet = np.array(txt)[..., 3] > 60
    hquad = np.array(tilted((480, 420), lambda d: d.rectangle([head[0] - 3, head[1] - 12, head[0] + 70, head[1] + 12],
                                                              fill=(0, 0, 0, 255))))[..., 3] > 127
    if kind == "box":
        m1, m2 = quads[0] | quads[1], quads[2] | hquad
    else:
        m1, m2 = dilate(lets[0] | lets[1], 2), dilate(lets[2] | hlet, 2)
    u1 = add_block(p, bbox_of(quads[0] | quads[1]), m1, None)
    u2 = add_block(p, bbox_of(quads[2] | hquad), m2, None)
    return p, (u1, u2), lets, boxes_, hlet


for kind in ("box", "letters"):
    p, uids, lets, bxs, hlet = chat_page(kind)
    res = run(p, "erase_chat", {u: {"tr": "x"} for u in uids})
    art = ~dilate(bxs[0] | bxs[1] | bxs[2] | hlet, 6)
    for j, (nm, colour) in enumerate((("yellow chat bubble 1", (250, 235, 60)), ("yellow chat bubble 2", (250, 235, 60)),
                                      ("white chat bubble", (253, 253, 253)))):
        ground = bxs[j] & ~dilate(~bxs[j], 2) & ~dilate(lets[j], 4)
        box_checks(f"{nm} tilted on a screen, mask = {kind}", res, list(uids), lets[j], ground, colour, None, art, lama=True)
    hink = hlet & (np.abs(res[1] - (150, 186, 208)).sum(axis=2) > 90)
    left = (np.abs(res[2] - res[1]).sum(axis=2) <= 24)[hink].mean()
    check(hink.sum() > 100 and left < 0.05, f"header line beside a chat bubble, mask = {kind}: its letters go "
          f"({left:.3f} of {int(hink.sum())} px left as they were)")

# ---- 20. light letters printed on flat dark cloth, two lines: the upper one is erased, the lower one kept (a sound word);
# the erased line's mask is its box and reaches into the tops of the kept letters, which the kept piece's own mask (a
# band over their lower part) does not hold: the upper letters go in the cloth's colour, the kept letters stay whole.
# With the mask as large as the box (the fill of complete_glyphs) and larger than it (letters_on_paper)
for kind, grow in (("mask = its box", 0), ("mask larger than its box", 8)):
    p = pagekit.Page(420, 300, "en")
    arr = np.zeros((300, 420, 3), np.uint8) + np.array((55, 57, 70), np.uint8)
    p.im.paste(Image.fromarray(arr))
    up = draw_text(p, (140, 110), "HOLD", size=44, fill=(205, 196, 182))
    low = draw_text(p, (150, 156), "FAST", size=34, fill=(205, 196, 182))
    ub, lb = bbox_of(up), bbox_of(low)
    band = np.zeros((300, 420), bool)
    band[lb[1] + 10:lb[3] + 2, lb[0] - 2:lb[2] + 2] = True
    uK = add_block(p, [lb[0] - 2, lb[1] - 2, lb[2] + 2, lb[3] + 2], band, None, kind="sfx", src="FAST")
    eb = [ub[0] - 6, ub[1] - 6, ub[2] + 6, lb[1] + 8 - grow]
    m = np.zeros((300, 420), bool)
    m[eb[1] - grow:eb[3] + grow, eb[0] - grow:eb[2] + grow] = True
    uE = add_block(p, eb, m, None)
    job, src, clean = run(p, "erase_above_kept", {uE: {"tr": "x"}})
    gone = (np.abs(clean - (55, 57, 70)).sum(axis=2) <= 60)[up].mean()
    check(up.sum() > 500 and gone > 0.97, f"line above a kept line on cloth, {kind}: its letters go, in the cloth's colour "
          f"({gone:.3f})")
    hurt = (np.abs(clean - src).sum(axis=2) > 0)[low]
    check(low.sum() > 400 and not hurt.any(), f"line above a kept line on cloth, {kind}: the kept letters stay whole, also "
          f"above their own mask ({int(hurt.sum())} px changed)")
    check(not lama_masks, f"line above a kept line on cloth, {kind}: LaMa is not asked ({len(lama_masks)} calls)")

# ---- 21. dark letters in a thin light outline on light grey art (a see-through balloon the map does not hold), a lit
# band of the art running down through the box, the mask the whole box: the outline of the letters on the band touches
# it, so those letters, their outline and the band were one blob through two sides of the region, a "drawn line" cut
# off the mask, and they stayed. Blobs darker and lighter than the ground kept apart, the letters go; the band away
# from them stays
p = pagekit.Page(480, 280, "en")
arr = np.zeros((280, 480, 3), np.uint8) + np.array((191, 194, 192), np.uint8)
p.im.paste(Image.fromarray(arr))
p.dr.rectangle([228, 0, 246, 279], fill=(252, 252, 250))
let = draw_text(p, (240, 100), "FIRST TIME", size=34, anchor="mm", stroke=2, stroke_fill="white") | \
    draw_text(p, (240, 142), "LOOK HERE.", size=34, anchor="mm", stroke=2, stroke_fill="white")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 3, lb[1] - 3, lb[2] + 3, lb[3] + 3], None, None)
job, src, clean = run(p, "erase_halo_band", {u: {"tr": "x"}})
blk = dark(src) & let
check(blk.sum() > 800 and dark(clean)[blk].sum() <= 0.03 * blk.sum(), f"outlined letters touching a lit band: the "
      f"letters go ({int(dark(clean)[blk].sum())} of {int(blk.sum())} px left)")
band = np.zeros((280, 480), bool)
band[:, 230:245] = True
band &= ~dilate(let, 12) & ((yy[:280, :480] < lb[1] - 12) | (yy[:280, :480] > lb[3] + 12))
check(band.sum() > 2000 and (np.abs(clean - src).sum(axis=2)[band] == 0).all(), "outlined letters touching a lit band: "
      "the band away from them stays")

# ---- 22. big letters drawn white in a thick dark outline on white paper (no balloon map), the mask the whole box: the
# letters' white insides, closed by the outline and holding its inner rings, were taken for small balloons and only
# their insides were erased: the outline stayed round the new letters. A "balloon" whose paper is nowhere wider than
# its letters are high is a stroke: the box is erased the other ways, outline too
p = pagekit.Page(560, 260, "en")
let = draw_text(p, (280, 130), "BOB 88", size=84, fill="white", anchor="mm", stroke=5, stroke_fill="black")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 2, lb[1] - 2, lb[2] + 2, lb[3] + 2], None, None)
job, src, clean = run(p, "erase_fill_balloons", {u: {"tr": "x"}})
blk = dark(src) & let
check(blk.sum() > 2000 and dark(clean)[blk].sum() <= 0.03 * blk.sum(), f"big outlined letters on paper of their fill: "
      f"the outline goes too ({int(dark(clean)[blk].sum())} of {int(blk.sum())} px left)")

# ---- 23. light letters on a black panel, two lines, a red disc drawn behind the first line's end and cut by the
# region's corner (no balloon map), a mask of letter shapes: the letters on the disc were one light blob with it, through
# two sides of the region, a "drawn line" cut off the mask, and they stayed. A "line" that thick is no drawn line: its
# part in the mask is erased (LaMa), the rest of the disc stays
p = pagekit.Page(480, 300, "en")
arr = np.zeros((300, 480, 3), np.uint8) + np.array((8, 8, 12), np.uint8)
p.im.paste(Image.fromarray(arr))
p.dr.ellipse([240, -140, 580, 160], fill=(150, 40, 40))
let = draw_text(p, (110, 110), "IT GOT EASIER", size=28, fill=(232, 232, 232)) | \
    draw_text(p, (110, 150), "AND FASTER", size=28, fill=(232, 232, 232))
lb = bbox_of(let)
m = dilate(let, 1)
u = add_block(p, [lb[0] - 2, lb[1] - 2, lb[2] + 2, lb[3] + 2], m, None)
job, src, clean = run(p, "erase_fat_line", {u: {"tr": "x"}})
same = (np.abs(clean - src).sum(axis=2) <= 24)[let]
check(let.sum() > 1500 and same.mean() <= 0.03, f"light letters touching a red disc: all the letters go ({same.mean():.3f} "
      f"of {int(let.sum())} px left as they were)")
yy3, xx3 = np.ogrid[:300, :480]
disc = (((xx3 - 410) / 170.0) ** 2 + ((yy3 - 10) / 150.0) ** 2 <= 0.95) & ~dilate(m, 8)
check(disc.sum() > 5000 and (np.abs(clean - src).sum(axis=2)[disc] == 0).all(), "light letters touching a red disc: "
      "the disc away from them stays")

# ---- 24. the erase report on a piece half left on art: the mask is the whole box over a dark drawing (most of it
# outside the box), the erase redrew the drawing's part and the first line but left the second line as it was. Its ink
# is not measured (the area is art) and one median of the whole mask counts the redrawn drawing as letters, so `same`
# stays under SAME_FAULT: the piece was lettered over with no fault. Its letters taken against their local ground
# (letters_left) are half left: "not_erased". Erased well, the same page has no fault
p = pagekit.Page(520, 300, "en")
p.dr.ellipse([300, 40, 620, 330], fill=(60, 62, 66))
l1 = draw_text(p, (70, 120), "WHAT A DAY", size=30)
l2 = draw_text(p, (70, 165), "IT WAS", size=30)
lb = bbox_of(l1 | l2)
u = add_block(p, [lb[0] - 4, lb[1] - 4, 420, lb[3] + 4], None, None)
job = pagekit.new_job("erase_report_left", {"src": "en", "dst": "ko", "sfx": False})
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"}})
src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB"))
lay = json.load(open(os.path.join(job, "layout", "001.json")))
redrawn = src.copy()
art = (src.astype(int).sum(axis=2) < 300) & ~dilate(l1 | l2, 3)
redrawn[art] = np.clip(src[art].astype(int) + 14, 0, 255).astype(np.uint8)   # LaMa's redraw: near, never the same
redrawn[dilate(l1, 1)] = 255
half = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src, redrawn)["units"][str(u)]
check(half.get("ink") is None and half.get("same", 0) < ip.SAME_FAULT and half.get("left", 0) >= ip.LEFT_FAULT
      and half.get("fault") == "not_erased", f"erase report: a piece half left on art is not_erased ({half})")
redrawn[dilate(l2, 1)] = 255
well = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src, redrawn)["units"][str(u)]
check(well.get("left", 1) < 0.05 and "fault" not in well, f"erase report: the same piece erased well has no fault ({well})")

# ---- 25. a sound word (white letters in a grey edge) drawn across a light coat that darker fold lines cut into small
# patches, each with notches of the lines in it; the mask the whole box, no balloon map. The patches are closed regions
# of the box's commonest colour holding "letters" (the notches, taken in by the closing), so they were taken for small
# balloons: they were filled, the word stayed ("not_erased", then kept as drawn). No patch closes in a letter with its
# own paper: the word goes
p = pagekit.Page(420, 300, "en")
arr = np.zeros((300, 420, 3), np.uint8) + np.array((52, 55, 68), np.uint8)
p.im.paste(Image.fromarray(arr))
coat, fold = (150, 175, 220), (88, 108, 160)
corners = [(112, 84), (308, 88), (304, 224), (116, 221)]
p.dr.polygon(corners, fill=coat)
for a, b in list(zip(corners, corners[1:] + corners[:1])) + [((172, 85), (184, 222)), ((250, 87), (240, 223)),
                                                              ((114, 150), (306, 158))]:
    p.dr.line([a, b], fill=fold, width=3)
for a, b in (((140, 85), (146, 106)), ((280, 88), (274, 110)), ((114, 196), (134, 193)), ((305, 200), (285, 197)),
             ((178, 152), (165, 134)), ((245, 156), (258, 176)), ((210, 222), (214, 202)), ((140, 151), (146, 170)),
             ((210, 86), (206, 104)), ((175, 120), (158, 117)), ((243, 120), (262, 118)), ((182, 190), (164, 192))):
    p.dr.line([a, b], fill=fold, width=3)   # notches of the fold lines into each patch
let = draw_text(p, (210, 150), "TAP", size=50, fill="white", anchor="mm", stroke=3, stroke_fill=(122, 122, 126))
lb = bbox_of(let)
box = [lb[0] - 6, lb[1] - 6, lb[2] + 6, lb[3] + 6]
tm = np.zeros((300, 420), bool)
tm[box[1]:box[3], box[0]:box[2]] = True
check(ip.box_balloons(np.array(p.im), box, tm, np.zeros((300, 420), bool)) is None,
      "sound word across patches of a coat: the patches are no small balloons")
u = add_block(p, box, None, None)
job, src, clean = run(p, "erase_coat_patches", {u: {"tr": "x"}})
fill = let & (src.sum(axis=2) > 700)   # the letters' white (their grey edge is as grey as the LaMa stub's)
gone = (np.abs(clean - src).sum(axis=2) > 60)[fill].mean()
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
check(fill.sum() > 800 and gone > 0.97 and rep.get("fault") != "not_erased", f"sound word across patches of a coat: "
      f"the word goes ({gone:.3f} of {int(fill.sum())} letter px changed; report {rep})")

# ---- 26. a line the whole-page search found (its mask the reader's quad round the line) on art that is no plain paper
# (a soft turn from light to a shadow, two drawn lines): big round letters, white in a grey edge, whose bottoms reach past
# the quad. The strokes past it stayed (LaMa, given the rest of a round letter at the mask's edge, drew a pale oval
# there); they go now, and the drawn lines away from the letters stay. (The stub fills grey: only the white is measured)
p = pagekit.Page(420, 260, "en")
yy, xx = np.mgrid[0:260, 0:420]
t = np.clip((xx + 0.6 * yy - 120) / 300.0, 0, 1)[..., None]
p.im.paste(Image.fromarray(((1 - t) * np.array((236, 238, 242)) + t * np.array((70, 78, 104))).astype(np.uint8)))
ImageDraw.Draw(p.im).line([(10, 250), (150, 190)], fill=(30, 30, 40), width=3)
ImageDraw.Draw(p.im).line([(300, 10), (410, 70)], fill=(30, 30, 40), width=2)
let = draw_text(p, (210, 120), "OGO", size=72, fill="white", anchor="mm", stroke=2, stroke_fill=(122, 122, 126))
lb = bbox_of(let)
quad = np.zeros((260, 420), bool)
quad[lb[1] - 2:lb[3] - 8, lb[0] - 2:lb[2] + 2] = True   # the reader's quad: the letters' bottoms reach 8 px past it
u = add_block(p, [lb[0] - 2, lb[1] - 2, lb[2] + 2, lb[3] - 8], quad, None)
p.blocks[-1]["found"] = True
srcpx = np.array(p.im).astype(int)
job, src, clean = run(p, "erase_found_past", {u: {"tr": "x"}})
past = let & ~dilate(quad, 3) & (srcpx.sum(axis=2) > 700)   # (the erase mask is the quad grown by 2 px)
gone = (np.abs(clean - src).sum(axis=2) > 30)[past].mean()
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
check(past.sum() > 100 and gone > 0.95 and not rep.get("fault"), f"round letters reaching past a found line's quad: "
      f"their strokes past it go ({gone:.3f} of {int(past.sum())} white px changed; report {rep})")
side = ~dilate(let | quad, 16)
check((np.abs(clean - src).sum(axis=2)[side] == 0).all(), "round letters reaching past a found line's quad: the drawn "
      "lines away from the letters stay")


# ---- 27. a paper balloon over a panel's edge, the art seen through part of it; the mask the whole box. The paper-box clip
# keeps the mask on the balloon map, which leaves out some of the piece's own letters; they stayed under the new text.
# (a) the map holds the pale see-through art but has a notch round the line's full stop (black, in a white edge): the
# box's ink on the map is mostly that art, so the letters' colour is the ink that stands out most; the stop goes.
# (b) the map stops at the panel's edge seen through the balloon, through the middle of the second line, with see-through
# lines below it on the balloon's paper: the letters' lower halves (a window round the cut alone halved them at its
# edge) go. The balloon's paper fill takes them as handled (it looks at the mask from before the clip) but paints only
# letters its paper closes in, and these touch the lines: they go to LaMa; the art away from the text stays.
def see_through_balloon(notch):
    p = pagekit.Page(640, 360, "en")
    p.dr.rectangle([440 if notch else 330, 0, 640, 360], fill=(70, 72, 80))                 # the next panel's art
    p.dr.ellipse([60, 50, 600, 310], fill="white", outline="black", width=4)
    yy_, xx_ = np.mgrid[0:360, 0:640]
    ins = ((xx_ - 330) / 266.0) ** 2 + ((yy_ - 180) / 126.0) ** 2 <= 1
    if notch:
        arr = np.array(p.im)
        see = ins & (xx_ >= 440)
        arr[see] = (200, 200, 205)                                                          # seen through the balloon
        for x in range(455, 600, 34):
            arr[see & (np.abs(xx_ - x - (yy_ - 180) * 0.3) < 1.5)] = (176, 176, 182)
        p.im.paste(Image.fromarray(arr))
        let = draw_text(p, (110, 150), "WELL THEN", size=40, stroke=3, stroke_fill="white")
        let |= draw_text(p, (230, 205), "SEE YOU THERE", size=40, stroke=3, stroke_fill="white")
        lb = bbox_of(let)
        stop = np.zeros((360, 640), bool)
        stop[lb[3] - 9:lb[3] - 1, lb[2] + 6:lb[2] + 14] = True
        arr = np.array(p.im)
        arr[dilate(stop, 3)] = 255
        arr[stop] = 0
        p.im.paste(Image.fromarray(arr))
        cut = np.zeros((360, 640), bool)
        cut[lb[3] - 18:, lb[2] - 2:lb[2] + 22] = True
        region = ins & ~cut
        gone_px = stop
    else:
        arr = np.array(p.im)
        for x in range(70, 600, 14):                                                        # lines seen through it
            arr[ins & (yy_ > 200) & (np.abs(xx_ - x - (yy_ - 200) * 0.35) < 2.0)] = (190, 190, 194)
        edge = ins & (np.abs(yy_ - 200) <= 1) & ((xx_ % 24) < 20)                            # the panel's edge, seen through
        arr[edge] = (190, 190, 194)
        p.im.paste(Image.fromarray(arr))
        let = draw_text(p, (130, 140), "WHEN I WAS", size=40)
        low = draw_text(p, (150, 200), "SMALL AND", size=40)
        let |= low
        region = ins & (yy_ < 199)
        gone_px = low & (yy_ > 203)
        lb = bbox_of(let)
    bi = add_map(p, region)
    box = [lb[0] - 4, lb[1] - 4, lb[2] + (26 if notch else 4), lb[3] + 4]
    u = add_block(p, box, None, bi)
    return p, u, let, gone_px, ins, box


for notch in (True, False):
    p, u, let, gone_px, ins, box = see_through_balloon(notch)
    job, src, clean = run(p, "erase_off_map_" + ("notch" if notch else "edge"), {u: {"tr": "x"}})
    left = int(dark(clean)[gone_px].sum())
    name = "the full stop in a notch of the map" if notch else "the lower halves past the map's edge"
    check(gone_px.sum() > 40 and left <= 0.1 * gone_px.sum(), f"see-through balloon, {name}: erased ({left} of "
          f"{int(gone_px.sum())} dark px left)")
    near = np.zeros((360, 640), bool)
    near[box[1] - 6:box[3] + 6, box[0] - 6:box[2] + 6] = True
    stay = ~near & (~ins | (src.sum(axis=2) < 200))
    check((np.abs(clean - src).sum(axis=2)[stay] == 0).all(), f"see-through balloon, {name}: the outline and the art "
          f"away from the text stay")

# ---- 28. the erase report on a paper balloon whose right part shows the art behind it (a pale ground with strokes): the
# erase drew that art on where the letters were (its strokes cross their place: ink in both pictures, so they counted as
# ink left and the piece was named ink_left). Art seen through the balloon is no letter left: no fault. Letters left on
# that same art (their own colour) are still named
p = pagekit.Page(520, 300, "en")
yy, xx = np.mgrid[0:300, 0:520]
p.dr.ellipse([40, 30, 480, 270], fill="white", outline="black", width=4)
ins = ((xx - 260) / 216.0) ** 2 + ((yy - 150) / 116.0) ** 2 <= 1
zone = ins & (xx >= 290)
arr = np.array(p.im)
arr[zone] = (222, 222, 226)
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (90, 125), "SO THAT IS HOW", size=34) | draw_text(p, (90, 175), "IT ALL GOES ON", size=34)
bi = add_map(p, ins)
lb = bbox_of(let)
u = add_block(p, [lb[0] - 4, lb[1] - 4, lb[2] + 4, lb[3] + 4], None, bi)
job = pagekit.new_job("erase_report_see_through", {"src": "en", "dst": "ko", "sfx": False})
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"}})
src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB"))
lay = json.load(open(os.path.join(job, "layout", "001.json")))
redrawn = src.copy()
redrawn[dilate(let, 2) & ~zone] = 255
redrawn[dilate(let, 2) & zone] = (222, 222, 226)
stripes = zone & (np.abs((xx + yy) % 14 - 7) <= 1)                    # the art's strokes, drawn on across the letters
redrawn[stripes & let] = (165, 165, 172)
art = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src, redrawn)["units"][str(u)]
check(int((stripes & let).sum()) >= 3 * ip.INK_FAULT and "fault" not in art, f"erase report: art seen through a balloon, "
      f"drawn on where the letters were, is no ink left ({art})")
far = let & (xx >= 340)
redrawn[far] = src[far]                                                   # letters left on that art
left = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src, redrawn)["units"][str(u)]
check(far.sum() >= 3 * ip.INK_FAULT and left.get("fault") == "ink_left", f"erase report: letters left on art seen "
      f"through a balloon are named ink_left ({left})")

# ---- 29. the erase report on a box-shaped mask that lines kept by the erase run through (case 5's page with a 4 px frame
# line; outlined letters over hatching): erased well, no fault (lines running on past the window round the mask lay half
# in a box wider than it and counted as letters left: "not_erased", so the piece was kept as drawn). Half left, the
# letters still count (letters_left >= LEFT_FAULT; over the hatching, the letters chained to it split off where thin;
# over paler lines, ink of the letters' colour is labelled apart)
def half_back(job, u, let, src, clean, opts):
    """The report on the erased page with the letters' right half put back as in the source."""
    xm = (bbox_of(let)[0] + bbox_of(let)[2]) // 2
    back = dilate(let, 3) & (np.arange(src.shape[1])[None, :] >= xm)
    mixed = clean.copy()
    mixed[back] = src[back]
    lay = json.load(open(os.path.join(job, "layout", "001.json")))
    return ip.erase_report(job, "001", lay, opts, src.astype(np.uint8), mixed.astype(np.uint8))["units"][str(u)]


p = pagekit.Page(500, 260, "en")
let = draw_text(p, (110, 120), "CAPTION WORDS")
p.dr.line([(60, 150), (460, 150)], fill="black", width=4)
lb = bbox_of(let)
u = add_block(p, [lb[0] - 10, lb[1] - 10, lb[2] + 10, 160], None, None)
job, src, clean = run(p, "erase_report_line", {u: {"tr": "x"}})
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
check(dark(clean)[let].sum() <= 3 and "fault" not in rep, f"erase report: a 4 px frame line through a caption's box, "
      f"erased well, has no fault ({rep})")
half = half_back(job, u, let, src, clean, {"src": "en", "dst": "ko", "sfx": False})
check(half.get("left", 0) >= ip.LEFT_FAULT, f"erase report: the same caption half left counts its letters ({half})")
p = pagekit.Page(520, 320, "en")
arr = np.array(p.im)
arr[:] = (240, 220, 80)
yy, xx = np.ogrid[:320, :520]
arr[((xx + yy) % 14 < 2) & (yy > 20) & (yy < 300)] = (40, 40, 40)                  # hatching
p.im.paste(Image.fromarray(arr))
let = draw_text(p, (260, 150), "KLONK", size=64, fill="white", anchor="mm", stroke=4, stroke_fill="black")
lb = bbox_of(let)
u = add_block(p, [lb[0] - 30, lb[1] - 20, lb[2] + 30, lb[3] + 20], None, None)
job, src, clean = run(p, "erase_report_hatch", {u: {"tr": "x"}})
rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
check((np.abs(clean - src).sum(axis=2) > 24)[let].mean() > 0.9 and "fault" not in rep, f"erase report: outlined letters "
      f"over hatching, erased well, have no fault ({rep})")
half = half_back(job, u, let, src, clean, {"src": "en", "dst": "ko", "sfx": False})
check(half.get("left", 0) >= ip.LEFT_FAULT and half.get("fault") == "not_erased", f"erase report: the same letters half "
      f"left are not_erased ({half})")
# case 27's page with the letters' lower halves left over the paler lines seen through the balloon (they run on past the
# window): the dark letters are no part of those lines (ink of the letters' colour is labelled apart)
p, u, let, gone_px, ins, box = see_through_balloon(False)
job, src, clean = run(p, "erase_report_see_through_left", {u: {"tr": "x"}})
mixed = clean.copy()
mixed[dilate(gone_px, 2)] = src[dilate(gone_px, 2)]
lay = json.load(open(os.path.join(job, "layout", "001.json")))
half = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko"}, src.astype(np.uint8),
                       mixed.astype(np.uint8))["units"][str(u)]
check(half.get("left", 0) >= ip.LEFT_FAULT and half.get("fault") == "not_erased", f"erase report: letters' lower halves "
      f"left over paler lines seen through a balloon are not_erased ({half})")

# ---- 30. outlined letters (white, a dark outline) off balloons on a coloured or grey ground over speed or focus lines,
# their outline chained to the lines: the letters' bodies are blobs of their own, so the paper fill runs and looks for
# letters past the box (past_box); seeded with every blob the mask touches, letters, outline and lines were one seed,
# taken whole, and every line through the box was paper-filled over its whole length. The letters go with their
# outline; the lines outside the box stay; no fault
for name, ground, art, glyph, lx in (("speed lines, yellow ground", (240, 220, 80), "speed", False, (30, 490)),
                                      ("focus lines, yellow ground", (240, 220, 80), "focus", False, (30, 490)),
                                      ("speed lines, grey ground, a glyph mask", (175, 175, 175), "speed", True,
                                       (30, 490)),
                                      ("short speed lines, yellow ground", (240, 220, 80), "speed", False, (70, 450))):
    p = pagekit.Page(520, 320, "en")
    arr = np.array(p.im)
    arr[:] = ground
    yy, xx = np.ogrid[:320, :520]
    if art == "speed":
        lines = (yy % 14 < 2) & (yy > 20) & (yy < 300) & (xx >= lx[0]) & (xx < lx[1])
    else:   # from a point far below the panel
        lines = ((np.degrees(np.arctan2(yy - 900.0, xx - 260.0)) * 2) % 3 < 0.35) & (yy > 20) & (yy < 300) & \
            (xx >= lx[0]) & (xx < lx[1])
    arr[lines] = (40, 40, 40)
    p.im.paste(Image.fromarray(arr))
    let = draw_text(p, (260, 150), "KLONK", size=64, fill="white", anchor="mm", stroke=4, stroke_fill="black")
    lb = bbox_of(let)
    box = [lb[0] - 30, lb[1] - 20, lb[2] + 30, lb[3] + 20]
    u = add_block(p, box, dilate(let, 2) if glyph else None, None)
    job, src, clean = run(p, "erase_outlined_lines", {u: {"tr": "x"}})
    changed = np.abs(clean - src).sum(axis=2) > 24
    inb = np.zeros((320, 520), bool)
    inb[box[1]:box[3], box[0]:box[2]] = True
    out_art = lines & ~dilate(inb, 3)
    rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
    check(changed[let].mean() > 0.97, f"outlined letters over {name}: the letters and their outline go "
          f"({changed[let].mean():.3f} of their px changed)")
    check("fault" not in rep, f"outlined letters over {name}: no fault (the lines' bits that the outline cuts off, in a "
          f"counter or between two letters, go with the letters; kept, the report took them for letters left) ({rep})")
    check(out_art.sum() > 1500 and not changed[out_art].any(), f"outlined letters over {name}: the lines outside the "
          f"box stay ({int(changed[out_art].sum())} of {int(out_art.sum())} px changed)")

# ---- 31 … 33. the erase report on light letters the erase cleaned well: LaMa's own redrawn lines are no letter left.
# `left_ink` counted any blob of the erased page that is ink in the source too, and with a box-shaped mask over art its
# "letters' colour" can be the art under the box, while its "on paper" way lets LaMa's redrawn art through: a light line
# on a light ground, cleaned well (the clean page differs from the source only inside the erase mask, so a letter left
# keeps its own pixels), was named ink_left. A counted blob now has to be partly as in the source (LEFT_EXACT), and its
# unchanged pixels mostly off source ink that runs on past the piece (LEFT_ART): art the erase never touched.
def report_on(job, u, src, clean):
    """The erase report of one piece on the page `clean` (the report read from a made-up clean picture)."""
    lay = json.load(open(os.path.join(job, "layout", "001.json")))
    return ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko", "sfx": False}, src.astype(np.uint8),
                           clean.astype(np.uint8))["units"][str(u)]


# light letters on a pale block that is no paper (a shirt-like ground); the whole box redrawn with LaMa's dark fold
# lines, no pixel inside it as in the source
p = pagekit.Page(520, 340, "en")
p.dr.rectangle([60, 80, 429, 209], fill=(150, 170, 200))
draw_text(p, (110, 145), "SO", size=40, fill=(238, 244, 250))
draw_text(p, (190, 145), "ME", size=40, fill=(238, 244, 250))
u = add_block(p, [60, 80, 430, 210], None, None)
job = pagekit.new_job("erase_report_redrawn_light", {"src": "en", "dst": "ko", "sfx": False})
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"}})
src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB"))
clean = src.copy()
clean[80:210, 60:430] = (163, 183, 213)          # off the source by 39 (over SAME_DIFF: no pixel left as it was)
for y in (105, 118, 132, 145, 158, 172, 185):          # LaMa's fold lines, drawn where the letters were
    clean[y:y + 3, 70:420] = (60, 80, 110)
rep = report_on(job, u, src, clean)
same_in_mask = (np.abs(clean - src).sum(axis=2) <= ip.SAME_DIFF)[p.tlab == p.units[u - 1]["blocks"][0]].sum()
check(same_in_mask <= 30 and rep.get("ink", 0) < ip.INK_FAULT and rep.get("fault") != "ink_left",
      f"erase report: light letters the erase cleaned, its box redrawn whole by LaMa, are no ink left ({rep}, "
      f"{int(same_in_mask)} px as in the source under the mask)")

# a dark art band crosses the box and runs on off both page sides; a piece of it left as in the source beside the
# letters, the letters' place redrawn. The piece is art the erase never touched, not a letter left
p = pagekit.Page(520, 340, "en")
arr = np.array(p.im)
arr[:] = (150, 170, 200)
p.im.paste(Image.fromarray(arr))
p.dr.rectangle([0, 140, 519, 178], fill=(35, 45, 55))
draw_text(p, (110, 158), "SO", size=40, fill=(238, 244, 250))
draw_text(p, (190, 158), "ME", size=40, fill=(238, 244, 250))
u = add_block(p, [60, 90, 430, 230], None, None)
job = pagekit.new_job("erase_report_band_left", {"src": "en", "dst": "ko", "sfx": False})
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"}})
src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB"))
clean = np.zeros_like(src)
clean[:] = (158, 178, 208)
clean[140:179, 300:360] = src[140:179, 300:360]       # the band left, a piece of it, no letters there
clean[140:179, 80:290] = (70, 88, 112)                # LaMa redrew the band where the letters were
for y in (145, 155, 165):
    clean[y:y + 3, 80:290] = (45, 60, 80)
rep = report_on(job, u, src, clean)
check("fault" not in rep, f"erase report: a dark art band the erase never touched, left beside LaMa's redrawn lines, "
      f"is no ink left ({rep})")

# letters still left: whole, and half (an erase that stopped half way through them) - both still named ink_left
p = pagekit.Page(520, 340, "en")
arr = np.array(p.im)
arr[:] = (150, 170, 200)
p.im.paste(Image.fromarray(arr))
draw_text(p, (110, 145), "SO", size=40, fill=(238, 244, 250))
draw_text(p, (190, 145), "ME", size=40, fill=(238, 244, 250))
u = add_block(p, [60, 80, 430, 210], None, None)
job = pagekit.new_job("erase_report_letters_kept", {"src": "en", "dst": "ko", "sfx": False})
p.write(job, clean=False)
pagekit.write_trans(job, {u: {"tr": "x"}})
src = np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB"))
whole = report_on(job, u, src, src.copy())
check(whole.get("ink", 0) >= ip.INK_FAULT and whole.get("fault") == "ink_left",
      f"erase report: light letters left whole are named ink_left ({whole})")
clean = np.zeros_like(src)
clean[:] = (158, 178, 208)
ink = np.abs(src.astype(np.int32) - np.array([150, 170, 200])).sum(axis=2) > 20
half = np.arange(520)[None, :] < 200
clean[ink & half] = src[ink & half]
halfrep = report_on(job, u, src, clean)
check(halfrep.get("ink", 0) >= ip.INK_FAULT and halfrep.get("fault") == "ink_left",
      f"erase report: light letters left half are named ink_left ({halfrep})")

# The erase report on a big page. A box-mask sound effect's letter size is its box's height, and growing its letters'
# mask by that over the whole page took minutes; the report grows it within the piece's boxes only (grown_within) and
# measures each piece on a cut-out of the page round it (report_cut): the same pixels and the same report, in seconds
import time  # noqa: E402

rng = np.random.default_rng(7)
band, same_px = ip.GROW_BAND, 0
for case in range(120):
    H, W = int(rng.integers(30, 160)), int(rng.integers(30, 160))
    m = rng.random((H, W)) < (0.003 if case % 3 else 0.0)
    if case % 3 == 0:   # a box-shaped mask
        a, b = sorted(int(v) for v in rng.integers(0, H, 2))
        c, d = sorted(int(v) for v in rng.integers(0, W, 2))
        m[a:b + 1, c:d + 1] = True
    r = int(rng.choice([0, 2, 4, 24, 25, 40, 77, 150]))
    y0, x0 = int(rng.integers(-5, H)), int(rng.integers(-5, W))
    win = (y0, y0 + int(rng.integers(0, H)), x0, x0 + int(rng.integers(0, W)))
    ip.GROW_BAND = 0 if case % 4 == 0 else band   # also the fallback that runs the kernel on the cut-out
    ref = np.zeros((H, W), bool)
    sl = (slice(max(0, win[0]), max(0, win[1])), slice(max(0, win[2]), max(0, win[3])))
    ref[sl] = dilate(m, r)[sl]
    same_px += bool((ip.grown_within(m, r, win) == ref).all())
ip.GROW_BAND = band
check(same_px == 120, f"erase report: grown_within gives the pixels of the mask grown over the whole page ({same_px}/120)")


def big_page(W, H, sh):
    """White letters on a dark box (a sound effect whose mask is its box, sh high), a caption in the page's top-left
    corner, a balloon cut by the page's bottom edge, a sign on a dark shape (ground_box). -> page, made-up erase,
    sound effect's unit id."""
    p = pagekit.Page(W, H, "en")
    sb = [W // 8, H // 2, W // 8 + int(3.2 * sh), H // 2 + sh]
    p.dr.rectangle([sb[0], sb[1], sb[2] - 1, sb[3] - 1], fill=(20, 20, 20))
    draw_text(p, ((sb[0] + sb[2]) // 2, (sb[1] + sb[3]) // 2), "BOOM", size=int(0.7 * sh), fill="white", anchor="mm")
    uS = add_block(p, sb, None, None, kind="sfx", src="BOOM")
    cap = draw_text(p, (6, 24), "AT THE TOP", size=28)
    add_block(p, [0, 0] + bbox_of(cap)[2:], dilate(cap, 1), None)
    p.balloon(W // 2, H - 60, 200, 110, src="EDGE", vertical=False, glyphs=True)
    p.dr.ellipse([W - 520, 80, W - 40, 460], fill=(60, 62, 66))
    p.dr.rectangle([W - 430, 220, W - 130, 290], fill=(225, 222, 205))
    draw_text(p, (W - 280, 255), "SHOP", size=44, anchor="mm")
    add_block(p, [W - 410, 228, W - 150, 282], None, None)   # its mask: the box round the letters, inside the sign
    src = np.array(p.im)
    clean = src.copy()
    clean[np.isin(p.tlab, [b["id"] for b in p.blocks if b["kind"] != "sfx"]) & (src.sum(axis=2) < 300)] = 255
    left = np.zeros(src.shape[:2], bool)
    left[sb[1]:sb[3], sb[0]:(sb[0] + sb[2]) // 2] = True
    clean[left] = 20   # the sound effect's left half erased, its right half left as it was
    return p, clean, uS


def big_report(name, p, clean):
    job = pagekit.new_job(name, {"src": "en", "dst": "ko", "sfx": True})
    p.write(job, clean=False)
    pagekit.write_trans(job, {u["id"]: {"tr": "x"} for u in p.units})
    lay = json.load(open(os.path.join(job, "layout", "001.json")))
    src = np.array(p.im)
    t0 = time.perf_counter()
    rep = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko", "sfx": True}, src, clean)["units"]
    return job, lay, src, rep, time.perf_counter() - t0


# the same report as page-wide masks (every piece on the whole page, its letters grown over the whole page)
p, clean, uS = big_page(1400, 1000, 250)
job, lay, src, rep, _ = big_report("erase_report_cut", p, clean)
cut_, grow_ = ip.report_cut, ip.grown_within
ip.report_cut = lambda shape, *a: (0, 0, (slice(0, shape[0]), slice(0, shape[1])))
ip.grown_within = lambda m, r, win: dilate(m, r)
try:
    whole = ip.erase_report(job, "001", lay, {"src": "en", "dst": "ko", "sfx": True}, src, clean)["units"]
finally:
    ip.report_cut, ip.grown_within = cut_, grow_
same_rep = json.dumps(rep, sort_keys=True) == json.dumps(whole, sort_keys=True)
check(len(rep) == len(p.units) and same_rep, "erase report: measured on cut-outs, the same report as on the whole page "
      + (f"({len(rep)} pieces)" if same_rep else f"({rep} / {whole})"))

# a 12 MP page whose sound effect's letter size is its box's height (450 px): grown over the whole page that one mask
# alone took about a minute here; the whole report now takes a few seconds (bound 30 s, for a busy machine)
p, clean, uS = big_page(3000, 4000, 450)
ssz = ip.letter_size(np.array(p.im), p.tlab == p.units[uS - 1]["blocks"][0])
job, lay, src, rep, took = big_report("erase_report_big", p, clean)
check(ssz >= 400 and str(uS) in rep and took < 30,
      f"erase report: a 12 MP page with a box-mask sound effect (letter size {ssz:.0f} px) in {took:.1f} s")

# ---- 34. a roomy balloon holding one mark ("!" / "?") beside a head under one box mask: the balloon's letters go and
# the head stays. box_balloons needs one balloon closing in BALLOON_LETTERS letters; "!" and "?" are two ink blobs each,
# so a roomy balloon holding only one of them answered None and LaMa redrew a strip of the head. It now asks for
# min(2, the piece's marks) when the reading has no letter: one mark is enough, the outline still never taken for a
# balloon (test 25's coat patches), and a one-letter word keeps the full bar (test 36)
for mark in ("!", "?"):
    p = pagekit.Page(520, 300, "en")
    arr = np.array(p.im)
    arr[:] = (240, 190, 170)
    p.im.paste(Image.fromarray(arr))
    p.dr.ellipse([40, 60, 260, 200], fill="white", outline="black", width=3)
    let = draw_text(p, (150, 130), mark, size=48, anchor="mm")
    p.dr.ellipse([275, 150, 355, 260], fill=(235, 190, 160), outline="black", width=3)      # a head
    p.dr.polygon([(260, 165), (370, 165), (345, 120), (285, 120)], fill=(245, 240, 225), outline="black")   # its hat
    p.dr.line([(260, 165), (370, 165)], fill="black", width=3)
    u = add_block(p, [70, 95, 360, 200], None, None)
    p.blocks[-1]["src"] = mark
    p.units[-1]["src"] = mark
    job, src, clean = run(p, "erase_roomy_mark", {u: {"tr": "x", "keep": False}})   # (off a balloon marks alone stay as drawn unless a person says so)
    changed = np.abs(clean - src).sum(axis=2) > 30
    art = np.zeros((300, 520), bool)
    art[120:261, 261:371] = True                     # the hat and the head under the box's right part
    check(dark(clean)[let].sum() <= 0.03 * let.sum() and not changed[art].any(),
          f"a roomy balloon holding only {mark} beside a head: the mark goes and the head and hat stay "
          f"({int(dark(clean)[let].sum())} of {int(let.sum())} letter px left; {int(changed[art].sum())} of "
          f"{int(art.sum())} art px changed)")

# ---- 35. outline_width grows one ring at a time and stops at the first answer: the same answers as growing all
# max(LINE_W, r) rings first (it cost 0.28 s per block at r 36 for an answer the first ring already gave), on random
# masks (the erase suite's own cases above pass with it)
def slow_outline_width(lets, line, r):
    """outline_width as it was: every ring up to max(LINE_W, r) grown before the answer ("a line merely passing": 2)."""
    edge = int((dilate(lets, 1) & ~lets).sum())
    a = [0] + [int((dilate(lets, j) & line).sum()) for j in range(1, max(ip.LINE_W, r) + 1)]
    if not edge or a[1] < 0.5 * edge:
        return 2
    k = 1
    while k < len(a) - 1 and a[k + 1] - a[k] >= 0.5 * a[1]:
        k += 1
    return max(2, k + 1)


rng2 = np.random.default_rng(11)
same_answers = 0
for case in range(60):
    H, W = int(rng2.integers(40, 160)), int(rng2.integers(40, 160))
    lets = np.zeros((H, W), bool)
    yy, xx = np.ogrid[:H, :W]
    for _ in range(int(rng2.integers(1, 5))):
        y, x, rr = int(rng2.integers(10, H - 10)), int(rng2.integers(10, W - 10)), int(rng2.integers(3, 9))
        lets |= (xx - x) ** 2 + (yy - y) ** 2 <= rr * rr
    if case % 3 == 0:   # a 4 px outline closing round the letters: an answer above 2
        lets |= (dilate(lets, 4) & ~dilate(lets, 3))
    r = int(rng2.choice([2, 4, 18, 36]))
    line = dilate(lets, int(rng2.integers(1, max(2, r)))) & ~lets
    line &= rng2.random((H, W)) < float(rng2.choice([0.4, 1.0]))
    same_answers += ip.outline_width(lets, line, r) == slow_outline_width(lets, line, r)
check(same_answers == 60,
      f"outline width: the lazy rings give the same answer as growing every ring ({same_answers}/60)")
# a line merely passing: the first ring answers 2, so the rings past it are never grown (they cost 0.28 s at r 36)
seed = np.zeros((120, 240), bool)
seed[50:70, 50:70] = True                       # one letter blob
ring = dilate(seed, 2) & ~seed
passing = ring & (np.arange(120)[:, None] < 55)   # the line's ink on the first ring's top only: less than half its edge
grew = []
real_dilate = ip.dilate


def counting(im, k):
    grew.append(k)
    return real_dilate(im, k)


ip.dilate = counting
try:
    ans = ip.outline_width(seed, passing, 36)
finally:
    ip.dilate = real_dilate
check(ans == 2 and max(grew) <= 3, f"outline width: a line merely passing answers 2 from its first ring without growing "
      f"the 36 (kernels grown: {sorted(set(grew))})")   # k+1 is grown once more before the ring's growth is judged


# ---- 36. a coat patch closing in one button (a ring with a dot) is no balloon for a one-letter sound word. The bar was
# lowered to the piece's letters and marks for every reading: a short word asks for one, and the patch
# closed in one button's dot answered a balloon. The word was then kept as drawn inside the patch and the coat round it
# was filled: 2431 px of coat changed outside the box, 0.001 of the word's white, "not_erased". The bar is lowered only
# for a reading of marks alone now ("!", "?", "…": each is two ink blobs, so one is still a balloon at 1); a reading with
# any letter or digit asks BALLOON_LETTERS, so this patch is no balloon and the word goes whole with nothing else touched.
check([ip.balloon_need(s) for s in ("쾅", "ド", "펑", "ガ")] == [ip.BALLOON_LETTERS] * 4 and
      [ip.balloon_need(s) for s in ("!", "?", "？", "…")] == [1, 1, 1, 1] and ip.balloon_need("") is None and
      ip.balloon_need("TA") == ip.BALLOON_LETTERS and ip.balloon_need("7") == ip.BALLOON_LETTERS,
      "balloon need: a letter or digit keeps BALLOON_LETTERS, a mark alone asks 1, no mark and no letter asks nothing")


def coat_with_buttons(specs, word):
    """Test 25's coat page with buttons (cx, cy, ring radius, ring width, dot radius) of the fold colour on it and `word`
    drawn across it; -> page, its letter mask and its box (the letters' bbox grown by 10 px)."""
    p = pagekit.Page(420, 300, "ja")
    arr = np.zeros((300, 420, 3), np.uint8) + np.array((52, 55, 68), np.uint8)
    p.im.paste(Image.fromarray(arr))
    coat, fold = (150, 175, 220), (88, 108, 160)
    corners = [(112, 84), (308, 88), (304, 224), (116, 221)]
    p.dr.polygon(corners, fill=coat)
    for a, b in list(zip(corners, corners[1:] + corners[:1])) + [((172, 85), (184, 222)), ((250, 87), (240, 223)),
                                                                 ((114, 150), (306, 158))]:
        p.dr.line([a, b], fill=fold, width=3)
    for a, b in (((140, 85), (146, 106)), ((280, 88), (274, 110)), ((114, 196), (134, 193)), ((305, 200), (285, 197)),
                 ((178, 152), (165, 134)), ((245, 156), (258, 176)), ((210, 222), (214, 202)), ((140, 151), (146, 170)),
                 ((210, 86), (206, 104)), ((175, 120), (158, 117)), ((243, 120), (262, 118)), ((182, 190), (164, 192))):
        p.dr.line([a, b], fill=fold, width=3)   # notches of the fold lines into each patch
    for cx, cy, r, bw, dot in specs:
        p.dr.ellipse([cx - r, cy - r, cx + r, cy + r], outline=fold, width=bw)
        if dot:
            p.dr.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=fold)
    let = draw_text(p, (210, 150), word, size=50, fill="white", anchor="mm", stroke=3, stroke_fill=(122, 122, 126))
    lb = bbox_of(let)
    return p, let, [lb[0] - 10, lb[1] - 10, lb[2] + 10, lb[3] + 10]


buttons = [(270, 168, 10, 3, 3), (230, 170, 7, 3, 3), (224, 182, 12, 2, 3)]   # one patch closes in the first button
p, let, box = coat_with_buttons(buttons, "쾅")
tm = np.zeros((300, 420), bool)
tm[box[1]:box[3], box[0]:box[2]] = True
check(ip.box_balloons(np.array(p.im), box, tm, np.zeros((300, 420), bool), need=1) is not None and
      ip.box_balloons(np.array(p.im), box, tm, np.zeros((300, 420), bool), need=2) is None,
      "a coat patch closing in one button: a balloon at need 1, none at 2 (the fault shape this test pins)")

for word in ("쾅", "ド", "TA", "펑", "ガ"):
    p, let, box = coat_with_buttons(buttons, word)
    coat = np.all(np.array(p.im) == np.array((150, 175, 220)), axis=2)     # the coat's own colour, folds and all
    u = add_block(p, box, None, None)      # the mask is the whole box, as the reader gives it for a sound word
    p.blocks[-1]["src"] = word
    p.units[-1]["src"] = word
    job, src, clean = run(p, "erase_coat_button", {u: {"tr": "x"}}, {"src": "ja", "dst": "ko", "sfx": False})
    changed = np.abs(clean - src).sum(axis=2) > 30
    bx = np.zeros((300, 420), bool)
    bx[box[1]:box[3], box[0]:box[2]] = True
    far = coat & ~dilate(bx, 8)                    # the coat away from the box: the word's own edge reaches 8 px at most
    white = let & (src.sum(axis=2) > 700)
    rep = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
    check(not changed[far].any() and changed[white].mean() > 0.97 and rep.get("fault") is None,
          f"a coat patch with buttons under {word}: no coat px changed away from the box "
          f"({int(changed[far].sum())} of {int(far.sum())}) and the word goes whole "
          f"({changed[white].mean():.3f} of {int(white.sum())} white px changed; report {rep})")

# ---- texts on art near each other: the eraser model gets them in parts of the page that can overlap; each text is filled by
# one part alone, the one it lies whole in (a part that held only a piece of a text filled that piece again: a patch with a
# straight edge across the art)
rng = np.random.RandomState(5)
art = rng.randint(60, 200, (400, 640, 3)).astype(np.uint8)
three = {1: (100, 100, 140, 120), 2: (280, 110, 420, 130), 3: (150, 200, 260, 220)}   # (the third joins the first one's part, which
#                                                                                        then reaches into the second)
tl3 = np.zeros((400, 640), np.int32)
for i, (x0, y0, x1, y1) in three.items():
    tl3[y0:y1, x0:x1] = i
lay3 = {"w": 640, "h": 400, "src": "en", "bubbles": [], "units": [],
        "blocks": [{"id": i, "kind": "text", "bbox": list(b), "src": "x"} for i, b in three.items()]}
parts = []


def numbered(crop, m):
    parts.append((crop.shape[:2], int(m.sum())))
    return np.full_like(crop, len(parts))   # (a colour of its own per part)


m3 = dilate(tl3 > 0, 3)
out3, _ = ip.erase_picture(art, lay3, tl3, np.zeros((400, 640), np.uint8), m3, [1, 2, 3], numbered)
shades = {i: sorted(np.unique(out3[tl3 == i]).tolist()) for i in three}
check(len(parts) == 2 and all(len(v) == 1 for v in shades.values()) and shades[1] == shades[3] != shades[2],
      f"three texts on art in two overlapping parts: each is filled by one part alone ({shades}, {parts})")
check((out3[~m3] == art[~m3]).all(), "... and nothing else of the art is touched")

# ---- ⚡ a page's FIRST erase beside its translation (jobs._FirstErase): with `first` the erase takes
# no keep choice from the page's translation file — it is the erase the stage before the translation wrote (the keep
# defaults), whatever that file holds by then, and its report lists what its mask erased
p = pagekit.Page(600, 300, "en")
p.dr.ellipse([30, 40, 290, 260], outline="black", width=3)
p.dr.ellipse([310, 40, 570, 260], outline="black", width=3)
gone = draw_text(p, (80, 150), "ERASE ME")
keep = draw_text(p, (360, 150), "KEEP ME")
yy2, xx2 = np.ogrid[:300, :600]
inA = ((xx2 - 160) / 128.0) ** 2 + ((yy2 - 150) / 108.0) ** 2 <= 1
inB = ((xx2 - 440) / 128.0) ** 2 + ((yy2 - 150) / 108.0) ** 2 <= 1
ba, bb2 = add_map(p, inA, paper=False), add_map(p, inB, paper=False)
uA = add_block(p, bbox_of(gone), dilate(gone, 1), ba)
uB = add_block(p, bbox_of(keep), dilate(keep, 1), bb2)
job, src, with_tr = run(p, "erase_first", {uA: {"tr": "x"}, uB: {"tr": "x", "keep": True}})


def erased_files(job):
    with open(os.path.join(job, "clean", "001.png"), "rb") as f:
        png = f.read()
    return png, json.load(open(os.path.join(job, "clean", "001.json")))["units"]


png_tr, rep_tr = erased_files(job)
lay = json.load(open(os.path.join(job, "layout", "001.json")))
opts = {"src": "en", "dst": "ko", "sfx": False}
ids_tr, ids_first = ip.erase_mask(job, "001", lay, opts)[1], ip.erase_mask(job, "001", lay, opts, True)[1]
check(ip.keep_choices(job, "001") == {uA: {"tr": "x"}, uB: {"tr": "x", "keep": True}} and ip.keep_choices(job, "001", True) == {},
      "keep_choices: the translation file's lines by piece id; none for a first erase")
ip.inpaint(job, ["001"], first=True)
png_first, rep_first = erased_files(job)
os.remove(os.path.join(job, "trans", "001.json"))
ids_none = ip.erase_mask(job, "001", lay, opts)[1]
ip.inpaint(job, ["001"])
png_stage, rep_stage = erased_files(job)
check(str(uB) not in rep_tr and str(uA) in rep_tr and len(ids_tr) < len(ids_first) and ids_first == ids_none,
      f"(with its translation file the page keeps the piece its line keeps: {sorted(rep_tr)}; a first erase's mask is "
      f"the one of a page without the file)")
check(png_first == png_stage and rep_first == rep_stage and png_first != png_tr,
      "a first erase with the translation file there = the erase of the page without it (the stage before the "
      "translation): the same erased page, byte for byte, and the same report")
check(str(uB) in rep_first and rep_first[str(uB)].get("fault") is None and dark(np.array(Image.open(
    os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int))[keep].sum() <= 3,
    f"…the piece the file keeps is erased and listed in the report, as its mask erased it ({rep_first})")

# ---- a caption box the balloon map missed (only its paper gives it), its text mask a box that reaches over its outline:
# letters that touch the outline, chained to the next ones, are no holes of the paper
def caption(tail):
    p = pagekit.Page(520, 420, "en")
    p.dr.rectangle([0, 0, 520, 420], fill=(120, 170, 110))                        # art in colour round it
    for k in range(0, 520, 26):
        p.dr.line([(k, 0), (k + 60, 420)], fill=(90, 130, 80), width=3)
    p.dr.rectangle([140, 60, 340, 340], fill=(250, 238, 205), outline="black", width=3)
    if tail:
        p.dr.polygon([(339, 236), (404, 252), (339, 250)], fill=(250, 238, 205))
        p.dr.line([(339, 235), (404, 252), (339, 251)], fill="black", width=2)
    drawn = np.zeros((420, 520), bool)
    if not tail:
        before = np.array(p.im).astype(int)
        p.dr.line([(142, 300), (190, 318)], fill="black", width=3)                # a crack drawn into the box, off the text
        drawn = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    lets = [draw_text(p, (175 + 66 * c, 78 + 30 * k), ch, size=28, anchor="mm") for c, col in enumerate(("AKRTEK", "WHERE", "TKEAT")[:1 if tail else 3])
            for k, ch in enumerate(col)]
    let = np.any(lets, axis=0)
    before = np.array(p.im).astype(int)
    p.dr.line([(175, 60), (175, 226)], fill="black", width=2)                     # the first column hangs on the outline
    let |= np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    u = add_block(p, [134, 54, 384 if tail else 346, 262], None, None)            # (the finder's box: letters and outline)
    return p, u, let, drawn


for tail in (False, True):
    p, u, let, drawn = caption(tail)
    job, src, clean = run(p, f"erase_caption_{int(tail)}", {u: {"tr": "x"}})
    inner = np.zeros(let.shape, bool)
    inner[64:337, 144:337] = True
    n = int(dark(clean)[let & inner].sum())
    what = "a caption box with a tail" if tail else "a caption box"
    check(let.sum() > 1000 and n <= 0.01 * let.sum(), f"{what} off the balloon map: letters chained to its outline go "
          f"({n} of {int(let.sum())} px left)")
    e = json.load(open(os.path.join(job, "clean", "001.json")))["units"][str(u)]
    check(e.get("fault") is None and e["left"] < 0.1, f"{what}: its report says clean, the kept outline is no letter left ({e})")
    line = dark(src) & ~inner & ~dilate(let, 3)
    line[:55], line[345:], line[:, :135], line[:, 410 if tail else 345:] = False, False, False, False
    check(line.sum() > 1500 and dark(clean)[line].mean() > 0.985, f"{what}: its outline stays ({dark(clean)[line].mean():.3f})")
    art = ~inner & ~dilate(line | let, 4)
    art[58:343, 138:343] = False
    if tail:
        art[230:258, 338:410] = False
    moved = np.abs(clean - src).sum(axis=2) > 30
    check(not moved[art].any(), f"{what}: the art round it stays, also beside a tail ({int(moved[art].sum())} px changed)")
    if drawn.any():
        check(dark(clean)[drawn].mean() > 0.95, "a line drawn from the outline into the box, off the letters, stays")

# letters of the last row beside the tail's neck leave the box's corner narrower than a tail: it is the box all the same
ins = np.zeros((220, 160), bool)
ins[40:180, 40:110] = True
ins[180:204, 50:60] = True                                                    # the tail
ins[150:180, 74:98] = False                                                   # letters hanging on the outline
h = ip.body_hull(ins, 12)
check(h[152:178, 74:108].all(), f"a caption box's body holds its corner beside the tail ({h[152:178, 74:108].mean():.2f})")
check(not h[184:].any() and not h[:, 113:].any() and not h[:, :37].any(), "... and not the tail nor what lies outside the box")

# a drawn box whose tail begins wide, on art about as dark as its letters, its text mask one rectangle over the outline: the corner between
# the box and the tail was taken for a letter and painted in the box's paper, with the outline
p = pagekit.Page(320, 220, "en")
p.dr.rectangle([0, 0, 320, 220], fill=(75, 95, 65))
shape = [(100, 60), (204, 60), (204, 126), (194, 130), (192, 143), (184, 143), (180, 130), (176, 126), (100, 126)]
p.dr.polygon(shape, fill=(250, 226, 186))
p.dr.line(shape + shape[:1], fill=(60, 42, 40), width=2)
art = np.array(p.im).astype(int)
inside = art.sum(axis=2) > 500
let = np.any([draw_text(p, (114 + 19 * c, 76 + 15 * k), ch, size=15, fill=(60, 42, 40), anchor="mm") for c, col in enumerate(("KA", "TOR", "MIB", "GEN", "RUS"))
              for k, ch in enumerate(col)], axis=0)
rect, off = np.zeros(inside.shape, bool), np.zeros(inside.shape, bool)
rect[68:130, 93:207] = True
res = ip.paper_balloon(np.array(p.im), inside, rect, off, True, rect, taken=True)
fill = off if res is None else res[0]
check(let.sum() > 800 and (fill | ~let)[inside].all(), f"a drawn box with a wide tail: its letters go ({int((let & inside & ~fill).sum())} px left)")
check(not fill[~inside & ~let].any(), f"... and its outline and the art in the corner beside the tail stay ({int(fill[~inside & ~let].sum())} px painted)")

# a balloon of the reader's own that is shaped like a box: a letter at its end, off the balloon's map, whose stroke runs along the outline
# 2 px off it goes whole (the rule for drawn boxes above left that stroke)
p = pagekit.Page(500, 200, "ko")
p.dr.rounded_rectangle([50, 50, 450, 150], 30, fill="white", outline="black", width=5)
let = np.array(p.im.convert("L")) < 128
for box in ((55, 88, 72, 90), (57, 88, 59, 101), (70, 88, 72, 101), (64, 99, 66, 113), (55, 111, 77, 113), (100, 88, 102, 113), (100, 98, 114, 100)):
    p.dr.rectangle(box, fill="black")
let = (np.array(p.im.convert("L")) < 128) & ~let
inside, rect, off = (np.zeros(let.shape, bool) for _ in range(3))
inside[55:146, 59:440], inside[84:118, 59:69], rect[84:118, 48:120] = True, False, True
res = ip.paper_balloon(np.array(p.im.convert("RGB")), inside, rect, off, True, rect)
fill = off if res is None else res[0]
left = int((let & ~fill)[:, 56:].sum())
check(let.sum() > 250 and left == 0, f"a box-shaped balloon the reader found: a letter with a stroke along the line goes ({left} px left)")

# beyond the body: a letter's stub at a small balloon's outline (5 px out) goes with its letter, the wedge at a tail stays
body = np.zeros((120, 120), bool)
body[20:100, 40:75] = True
stub, wedge = np.zeros((120, 120), bool), np.zeros((120, 120), bool)
stub[80:90, 60:80] = True
wedge[30:50, 60:84] = True
w = ip.wedges(stub | wedge, body, 4, body)
check(not (w & stub).any() and w[30:50, 78:84].all() and not (w & body).any(), "a stub 5 px beyond a small balloon's body is no wedge, 9 px is one")
check(not ip.wedges(stub | wedge, body, 12, body).any(), "... on a big balloon the limit grows with it")
wide = body.copy()
wide[25:60, 40:90] = True                                                     # the balloon's map reaches round it: a letter's end
check(not ip.wedges(stub | wedge, body, 4, wide).any(), "a piece 9 px beyond the body but in the balloon's map is lettering, no wedge")

# a tall first letter in the narrow end of a small mapped balloon, its ends on the outline: it goes whole (its outer half was
# taken for the wedge at a tail and stayed as two smudges)
big, let, oval = np.full((360, 560, 3), 255, np.uint8), np.zeros((360, 560), np.uint8), np.zeros((360, 560), np.uint8)
cv2.ellipse(big, (280, 168), (180, 80), 0, 0, 360, (0, 0, 0), 12)
cv2.ellipse(oval, (280, 168), (174, 74), 0, 0, 360, 255, -1)
lines = [(30, 36, 42, 36), (36, 36, 36, 41), (36, 41, 30, 50), (36, 41, 41, 50), (45, 33, 45, 52), (41, 42, 45, 42)]
lines += [ln for q in range(52, 100, 9) for ln in ((q, 36, q, 50), (q, 37, q + 6, 37))]
for ax, ay, bx, by in lines:
    cv2.line(let, (ax * 4, ay * 4), (bx * 4, by * 4), 255, 12)
big[let > 0] = 0
im, let, oval = (cv2.resize(m, (140, 90), interpolation=cv2.INTER_AREA) for m in (big, let, oval))
let, oval, own = (let > 127) & (oval > 127), oval > 127, np.zeros((90, 140), bool)
own[31:54, 28:107] = True
res = ip.paper_balloon(im, oval, dilate(let, 2) & oval, np.zeros((90, 140), bool), True, own)
got = 0 if res is None else (res[0] & let).sum() / let.sum()
check(got >= 0.95, f"a small balloon's first letter with its ends on the outline goes whole ({got:.2f})")

# a burst's points reach in between its letters, with paper on both sides of them too: they are its outline
p = pagekit.Page(620, 460, "en")
p.dr.rectangle([0, 0, 620, 460], fill=(120, 170, 110))
star = [(310 + (260 if k % 2 else 165) * np.cos(np.pi * k / 14), 230 + (190 if k % 2 else 105) * np.sin(np.pi * k / 14)) for k in range(28)]
p.dr.polygon(star, fill="white")
p.dr.line(star + star[:2], fill="black", width=5)
edge = np.abs(np.array(p.im).astype(int)).sum(axis=2) < 150
let = draw_text(p, (310, 205), "RUSTAN", size=52, anchor="mm") | draw_text(p, (300, 262), "MIGA", size=52, anchor="mm")
before = np.array(p.im).astype(int)
p.dr.line([(350, 262), (star[4][0], star[4][1])], fill="black", width=4)          # a letter hangs on one of the points
let |= np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
u = add_block(p, [150, 110, 470, 350], None, None)
job, src, clean = run(p, "erase_burst", {u: {"tr": "x"}})
line = edge & ~dilate(let, 4)
check(line.sum() > 3000 and dark(clean)[line].mean() > 0.985, f"a burst's outline keeps its points ({dark(clean)[line].mean():.3f})")

# ---- a sound effect in white letters: the letters go, not their counters alone
for name, ground, edge in (("in a dark outline", (240, 205, 130), 9), ("on dark art", (22, 26, 40), 5)):
    p = pagekit.Page(560, 300, "en")
    p.dr.rectangle([0, 0, 560, 300], fill=ground)
    p.dr.rectangle([0, 236, 560, 300], fill=(150, 110, 70))                       # a floor under it
    let = draw_text(p, (120, 130), "BOOAD", size=72, stroke=edge) if edge > 5 else np.zeros((300, 560), bool)
    let = let | draw_text(p, (120, 130), "BOOAD", size=72, fill="white", stroke=5, stroke_fill="white")   # letters far
    #                                                                              thicker than their outline
    u = add_block(p, [bbox_of(let)[0] - 6, bbox_of(let)[1] - 6, bbox_of(let)[2] + 6, bbox_of(let)[3] + 6], None, None, kind="sfx",
                  src="BOOAD")
    job, src, clean = run(p, f"erase_light_{edge}", {u: {"tr": "x"}}, {"src": "en", "dst": "ko", "sfx": True})
    white = let & (src.min(axis=2) > 230)
    n = int((clean.min(axis=2) > 230)[white].sum())
    check(white.sum() > 2000 and n <= 0.01 * white.sum(), f"white letters {name}: gone ({n} of {int(white.sum())} px left)")
    lt = ip.light_letters(np.array(p.im), p.tlab == p.blocks[-1]["id"], ip.sfx_strokes(np.array(p.im), p.tlab == p.blocks[-1]["id"]))
    check(lt is not None and lt[let].mean() > 0.97 and not (lt & ~dilate(let, 16)).any(),
          f"white letters {name}: light_letters gives them with their outline")
    check(not (np.abs(clean - src).sum(axis=2) > 30)[~dilate(p.tlab > 0, 8)].any(), f"white letters {name}: the art beyond stays")
# ---- the outline of light letters comes to a point at their sharp ends, farther out than it is thick: the points go with it; what is
# drawn there and only meets the letters stays: a line that runs on from a point, a lace, a tuft at a letter's straight side
def pointed(extra=None):
    """Three light wedges, their outline drawn to its points. -> (light_letters' answer, the points, what `extra` drew)"""
    p = pagekit.Page(560, 320, "en")
    p.dr.rectangle([0, 0, 560, 320], fill=(240, 205, 130))
    at = [(130 + 90 * k, 90) for k in range(3)]
    for x, y in at:      # the outline: the wedge 5 px wider on every side, its sides carried on until they meet
        k = 5 / np.sin(np.arctan2(22, 84))
        p.dr.polygon([(x - 22 - 5 * 1.3, y - 5), (x + 22 + 5 * 1.3, y - 5), (x, y + 84 + k)], fill=(20, 18, 16))
    before = np.array(p.im).astype(int)
    if extra:
        extra(p.dr, [(x, y + 84 + int(k)) for x, y in at])
    drawn = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    for x, y in at:
        p.dr.polygon([(x - 22, y), (x + 22, y), (x, y + 84)], fill="white")
    im_ = np.array(p.im)
    light = im_.min(axis=2) > 230
    tm = np.zeros(light.shape, bool)
    tm[78:206, 92:348] = True
    dark_ = (im_.mean(axis=2) < 100)
    tips = dark_ & ~drawn & ~dilate(light, 7) & tm
    return ip.light_letters(im_, tm, dark_ & tm), tips, drawn & dark_ & ~dilate(light, 9)


def runs_on(d, tips):       # a drawn line that goes on from each point, out of the letters
    for x, y in tips:
        d.line([(x, y - 4), (x + 8, y + 60)], fill=(20, 18, 16), width=3)


def lace(d, tips):          # a thin line from point to point
    d.line([(tips[0][0], tips[0][1] - 2), (tips[1][0], tips[1][1] - 2), (tips[2][0], tips[2][1] - 2)], fill=(20, 18, 16), width=3)


def tuft(d, tips):          # short strokes at the letters' straight upper side
    for x, y in tips:
        d.polygon([(x - 5, 86), (x + 5, 86), (x + 2, 70)], fill=(20, 18, 16))


def aside(d, tips):         # a stroke that goes off sideways from each point
    for x, y in tips:
        d.line([(x, y - 5), (x + 20, y - 14)], fill=(20, 18, 16), width=4)


def dots(d, tips):          # a dot a little beyond each point
    for x, y in tips:
        d.ellipse([x - 3, y + 5, x + 3, y + 11], fill=(20, 18, 16))


got, tips, _ = pointed()
check(tips.sum() > 60 and got is not None and not (tips & ~got).any(), f"the points of an outline go with the letters ({0 if got is None else int((tips & ~got).sum())} of {int(tips.sum())} px left)")
for name, extra in (("a line that runs on from a point", runs_on), ("a lace from point to point", lace), ("tufts at a letter's straight side", tuft),
                    ("a stroke that goes off sideways from a point", aside), ("a dot beyond a point", dots)):
    got, tips, art = pointed(extra)
    n = 0 if got is None else int((got & art).sum())
    check(art.sum() > 60 and got is not None and n <= 0.1 * art.sum(), f"{name} stays ({n} of {int(art.sum())} px taken)")

# dark letters with light specks in them stay sfx_strokes' own
p = pagekit.Page(560, 300, "en")
p.dr.rectangle([0, 0, 560, 300], fill=(240, 205, 130))
let = draw_text(p, (120, 130), "BOOAD", size=72)
bx = bbox_of(let)
tm = np.zeros((300, 560), bool)
tm[bx[1] - 6:bx[3] + 6, bx[0] - 6:bx[2] + 6] = True
st = ip.sfx_strokes(np.array(p.im), tm)
check(st is not None and ip.light_letters(np.array(p.im), tm, st) is None, "dark letters with light counters are no light letters")
# ... nor is the light halo of dark letters on dark art (it was taken for them, and with it the light rims of lines beside them)
p = pagekit.Page(560, 300, "en")
p.dr.rectangle([0, 0, 560, 300], fill=(130, 82, 34))
for y in (86, 176):
    p.dr.line([(96, y), (180, y + (30 if y < 100 else -30))], fill="white", width=14)
    p.dr.line([(96, y), (180, y + (30 if y < 100 else -30))], fill="black", width=5)
let = draw_text(p, (190, 130), "BOOAD", size=44, stroke=6, stroke_fill="white")
bx = bbox_of(let)
tm = np.zeros((300, 560), bool)
tm[bx[1] - 6:bx[3] + 6, bx[0] - 6:bx[2] + 6] = True
st = ip.sfx_strokes(np.array(p.im), tm)
check(st is not None and ip.light_letters(np.array(p.im), tm, st) is None, "the light halo of dark letters is no light lettering")
# ... nor light fields of the drawing, closed in by its lines
p = pagekit.Page(560, 300, "en")
p.dr.rectangle([0, 0, 560, 300], fill=(40, 40, 90))
for x in (60, 200, 340):
    p.dr.rectangle([x, 60, x + 128, 200], fill=(240, 225, 180))
tm = np.zeros((300, 560), bool)
tm[52:208, 52:476] = True
dk = np.zeros((300, 560), bool)
dk[60:200, 190:199] = True
check(ip.light_letters(np.array(p.im), tm, dk) is None, "light fields closed in by drawn lines are no light letters")
# ... nor the paper of a balloon or a caption box off the balloon map whose text is called a sound effect (paper_piece): it was
# taken whole, with its outline
for shape in ("balloon", "caption"):
    for words, w, h in ((("NO WAY", "HERE"), 92, 58), (("STOP!",), 74, 34), (("OH",), 44, 34)):
        p = pagekit.Page(560, 300, "en")
        p.dr.rectangle([0, 0, 560, 300], fill=(60, 90, 70))
        (p.dr.ellipse if shape == "balloon" else p.dr.rectangle)([280 - w, 150 - h, 280 + w, 150 + h], fill="white", outline="black", width=4)
        let = np.any([draw_text(p, (280, 150 + 38 * (k - (len(words) - 1) / 2)), ln, size=30, anchor="mm") for k, ln in enumerate(words)], axis=0)
        bx = bbox_of(let)
        for g in (14, 26):
            tm = np.zeros((300, 560), bool)
            tm[bx[1] - g:bx[3] + g, bx[0] - g:bx[2] + g] = True
            st = ip.sfx_strokes(np.array(p.im), tm)
            got = None if st is None else ip.light_letters(np.array(p.im), tm, st)
            check(got is None, f"a {shape}'s paper with {len(words)} line(s) of dark letters is no light lettering (mask + {g} px)")
    # (a "!" alone: its bar and its dot fill their own hulls, as counters do)
    for size, w, h in ((44, 26, 36), (64, 40, 52)):
        p = pagekit.Page(560, 300, "en")
        p.dr.rectangle([0, 0, 560, 300], fill=(60, 90, 70))
        (p.dr.ellipse if shape == "balloon" else p.dr.rectangle)([280 - w, 150 - h, 280 + w, 150 + h], fill="white", outline="black", width=4)
        bx = bbox_of(draw_text(p, (280, 150), "!", size=size, anchor="mm"))
        for g in (14, 26):
            tm = np.zeros((300, 560), bool)
            tm[bx[1] - g:bx[3] + g, bx[0] - g:bx[2] + g] = True
            st = ip.sfx_strokes(np.array(p.im), tm)
            check(st is not None and ip.light_letters(np.array(p.im), tm, st) is None,
                  f"a {shape}'s paper with nothing but ! in it is no light lettering (size {size}, mask + {g} px)")
# ... while a light letter with two counters goes with its outline: they are of one size (8), or lie across their line
for word in ("8", "B", "88"):
    p = pagekit.Page(560, 300, "en")
    p.dr.rectangle([0, 0, 560, 300], fill=(200, 90, 60))
    let = draw_text(p, (280, 150), word, size=110, fill="white", stroke=9, stroke_fill="black", anchor="mm")
    st = ip.sfx_strokes(np.array(p.im), dilate(let, 3))
    lt = None if st is None else ip.light_letters(np.array(p.im), dilate(let, 3), st)
    check(lt is not None and lt[let].mean() > 0.95, f"light letters with two counters ({word}) go with their outline")
# a drawn line that runs on from light letters (a tile's joint, a door's edge) stays, also the part of it in the mask
p = pagekit.Page(560, 300, "en")
p.dr.rectangle([0, 0, 560, 300], fill=(225, 220, 195))
p.dr.line([(166, 100), (166, 40)], fill=(90, 80, 70), width=2)
p.dr.line([(384, 180), (520, 180)], fill=(20, 20, 20), width=2)
for x in (150, 250, 350):
    p.dr.rounded_rectangle([x, 100, x + 34, 200], 8, fill="white", outline="black", width=5)
tm = np.zeros((300, 560), bool)
tm[70:216, 130:410] = True
line = np.zeros((300, 560), bool)
line[40:88, 165:168] = line[179:182, 397:520] = True
st = ip.sfx_strokes(np.array(p.im), tm)
lt = ip.light_letters(np.array(p.im), tm, st if st is not None else np.array(p.im).sum(axis=2) < 200)
check(lt is not None and lt[108:193, 150:156].all() and not lt[line].any(), "a drawn line that touches light letters stays")
# (the white rim of one dark digit in a black outline is no paper: the digit goes with both outlines)
p = pagekit.Page(560, 300, "en")
p.dr.rectangle([0, 0, 560, 300], fill=(200, 60, 60))
let = draw_text(p, (280, 150), "5", size=90, stroke=13, anchor="mm")
let = let | draw_text(p, (280, 150), "5", size=90, fill="white", stroke=8, stroke_fill="white", anchor="mm")
let = let | draw_text(p, (280, 150), "5", size=90, anchor="mm")
st = ip.sfx_strokes(np.array(p.im), dilate(let, 2))
lt = None if st is None else ip.light_letters(np.array(p.im), dilate(let, 2), st)
check(lt is not None and lt[let].mean() > 0.97, "a dark digit in a white and a black outline goes with both")
# ... nor a panel's light ground that runs on out of the look round the mask: only a bit of it was seen, and that lay in the mask
p = pagekit.Page(560, 420, "en")
p.dr.rectangle([0, 0, 560, 420], fill=(150, 60, 40))
p.dr.rectangle([0, 0, 560, 70], fill=(250, 220, 90))
p.dr.rectangle([150, 118, 410, 232], fill=(250, 220, 90), outline=(20, 20, 30), width=8)
p.dr.rectangle([268, 60, 292, 132], fill=(250, 220, 90))                      # its way out, into the ground round it
for x in (262, 293):
    p.dr.line([(x, 60), (x, 124)], fill=(20, 20, 30), width=10)
p.dr.polygon([(334, 118), (410, 118), (410, 232), (306, 232)], fill=(20, 20, 30))   # (a dark figure in the panel)
let = draw_text(p, (236, 178), "OO", size=88, anchor="mm")                     # (two round spots: paper_piece says nothing of them)
tm = np.zeros((420, 560), bool)
tm[126:226, 158:404] = True
st = ip.sfx_strokes(np.array(p.im), tm)
check(st is not None and ip.light_letters(np.array(p.im), tm, st) is None, "a light ground that runs on beyond the mask is no light lettering")

# ---- a drawn box that was taken for a balloon (worker/paper_box.py), its text mask one rectangle from past its line on the left to
# the middle and letter shapes on the right, as the finder gives them: the line under the rectangle stays, also with the box's own
# paper colour beyond it, and so does the art there. Letters that hang on the line go: alone in a side, two side by side, in a corner
PAPER, INK = (236, 206, 156), (66, 46, 42)


def drawn_box(tilt, step, shade=0, art=0):
    """-> (page, unit, letters, the line, the art). `tilt`: px the box's top and bottom rise over its width; `step`: px its lower right
    part ends higher; `shade`: how much darker its paper is on the right; `art`: a drawing on all four sides of the box."""
    p = pagekit.Page(420, 330, "en")
    p.dr.rectangle([0, 0, 420, 330], fill=PAPER)
    p.dr.rectangle([0, 0, 420, 46], fill=(176, 104, 76))                       # art above and on the right, paper on the left and below
    p.dr.rectangle([318, 0, 420, 330], fill=(96, 130, 84))
    if art:
        p.dr.rectangle([0, 46, 420, 330], fill=(96, 130, 84))
        p.dr.rectangle([0, 200, 420, 330], fill=(190, 130, 80))
        for k in range(12):
            p.dr.line([(8 + 34 * k, 330), (20 + 34 * k, 262)], fill=(50, 80, 50), width=3)
            p.dr.line([(0, 60 + 22 * k), (99, 70 + 22 * k)], fill=(50, 80, 50), width=2)
    for k in range(6):
        p.dr.line([(20 + 60 * k, 0), (44 + 60 * k, 46)], fill=(110, 60, 50), width=3)
    shape = [(100, 60 + tilt), (300, 60), (300, 250 - step), (190, 250 - step + tilt // 2), (190, 250 + tilt // 2), (170, 250), (166, 268),
             (158, 268), (156, 250), (100, 250 + tilt)]
    p.dr.polygon(shape, fill=PAPER)
    if shade:
        a = np.array(p.im).astype(int)
        inner = Image.new("L", (420, 330))
        ImageDraw.Draw(inner).polygon(shape, fill=255)
        a[np.array(inner) > 0] -= (np.clip((np.arange(420) - 100) / 200, 0, 1) * shade).astype(int)[None, :, None].repeat(330, 0)[np.array(inner) > 0]
        p.im.paste(Image.fromarray(a.clip(0, 255).astype(np.uint8)))
    clean = np.array(p.im)
    p.dr.line(shape + shape[:1], fill=INK, width=3)
    line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
    ImageDraw.floodfill(free := Image.fromarray((~line).astype(np.uint8) * 255).copy(), (140, 150), 128)
    inside = np.array(free) == 128
    let = np.any([draw_text(p, (122 + 31 * c, 84 + 30 * k), ch, size=26, fill=INK, anchor="mm") for c, col in enumerate(("KATRE", "TORNE", "MIBAN", "GENT", "RUSE", "AKTE"))
                  for k, ch in enumerate(col)], axis=0)
    before = np.array(p.im).astype(int)
    for a, b in (((286, 114), (299, 110)), ((286, 144), (299, 140)), ((286, 174), (299, 170)),       # letters' ends on the right side's line
                 ((284, 75), (299, 62)), ((176, 62 + tilt // 2), (176, 76)), ((206, 62 + tilt // 2), (206, 76))):
        p.dr.line([a, b], fill=INK, width=3)
    let |= np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    ink = np.abs(np.array(p.im).astype(int) - np.array(PAPER)).sum(axis=2) > 200
    # the box's map as the search gives it: its paper joined up, holes closed, letters that hang on the line cut out of it
    n, lab, st, _ = cv2.connectedComponentsWithStats((inside & ~ink).astype(np.uint8), connectivity=4)
    body = lab == 1 + st[1:, cv2.CC_STAT_AREA].argmax()
    n, lab = cv2.connectedComponents((~body).astype(np.uint8), connectivity=8)
    body |= ~np.isin(lab, np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) & (lab > 0)
    body = body & ~dilate(~inside, 1)
    mask = np.zeros((330, 420), bool)
    mask[52:262, 86:216] = True
    mask |= dilate(let, 2) & inside
    bi = add_map(p, body)
    p.bubbles[bi]["taken"] = True
    u = add_block(p, bbox_of(mask), mask, bi)
    art = ~dilate(inside, 4)
    return p, u, let & inside & ~dilate(line, 2), line & ~dilate(let, 3), art


for tilt, step, shade, art in ((0, 0, 0, 0), (6, 0, 0, 0), (0, 14, 0, 0), (4, 12, 14, 0), (0, 0, 0, 1), (6, 14, 0, 1)):
    p, u, let, line, art = drawn_box(tilt, step, shade, art)
    what = "a drawn box" + (", crooked" if tilt else "") + (", with a step" if step else "") + (", darker on one side" if shade else "")
    what += ", on paper" if (src_px := np.array(p.im)[150, 60].sum()) > 500 else ", in a drawing"
    job, src, clean = run(p, f"erase_taken_{tilt}_{step}_{shade}_{src_px}", {u: {"tr": "x"}})
    n = int((np.abs(clean - src).sum(axis=2) > 90)[line].sum())
    check(line.sum() > 1500 and n <= 0.01 * line.sum(), f"{what}: its own line stays under a mask wider than the box ({n} of {int(line.sum())} px painted)")
    n = int((np.abs(clean - src).sum(axis=2) > 0)[art].sum())
    check(n == 0, f"... and so does the art round it ({n} px changed)")
    n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 200)[let].sum())
    check(let.sum() > 3000 and n <= 0.01 * let.sum(), f"... its letters go, also those that hang on the line ({n} of {int(let.sum())} px left)")
    at = [np.median(clean[90:230, x - 4:x + 4].reshape(-1, 3), axis=0).sum() for x in (110, 150, 200, 250, 290)]
    want = [sum(PAPER) - 3 * int((x - 100) / 200 * shade) for x in (110, 150, 200, 250, 290)]
    check(max(abs(a - b) for a, b in zip(at, want)) <= 24, f"... and its paper keeps its own tone from side to side ({[int(a - b) for a, b in zip(at, want)]})")


def tailed_box(tail, slant, along=False):
    """A narrow drawn box in a drawing, its line running on into a tail of `tail` px that goes `slant` px to the left; two of its letters are one dark shape with each other, its top and its left
    side. `along`: the text's mask runs down the tail too (its lines read as strokes). -> (page, unit, letters, the line off them, the line
    beside them)"""
    p = pagekit.Page(420, 420, "en")
    p.dr.rectangle([0, 0, 420, 420], fill=(214, 140, 92))
    shape = [(150, 40), (240, 40), (243, 240), (196, 240), (182 - slant, 246 + tail), (170 - slant, 244 + tail), (178, 240), (156, 240)]
    p.dr.polygon(shape, fill=PAPER)
    clean = np.array(p.im)
    p.dr.line(shape + shape[:1], fill=INK, width=3)
    line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
    before = np.array(p.im).astype(int)
    for a, b in (((172, 41), (172, 84)), ((160, 58), (190, 54)), ((160, 70), (192, 66)), ((172, 84), (176, 96)), ((152, 96), (194, 94)), ((194, 94), (176, 112))):
        p.dr.line([a, b], fill=INK, width=4)
    for x, y, ch in ((174, 136, "S"), (174, 170, "T"), (174, 204, "Y"), (218, 66, "N"), (218, 100, "K"), (218, 134, "M"), (218, 168, "T"), (218, 202, "E")):
        draw_text(p, (x, y), ch, size=26, fill=INK, anchor="mm")
    let = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    ImageDraw.Draw(body := Image.new("L", (420, 420))).polygon([(150, 40), (240, 40), (243, 240), (156, 240)], fill=255)
    body = (np.array(body) > 0) & ~dilate(line, 1)
    mask = np.zeros((420, 420), bool)
    mask[34:252, 138:206] = True
    mask |= let
    if along:
        mask[244:] |= dilate(line, 2)[244:]
    bi = add_map(p, body)
    p.bubbles[bi]["taken"] = True
    u = add_block(p, bbox_of(mask), mask, bi)
    return p, u, let & ~dilate(line, 1), line & ~dilate(let, 3), line & dilate(let, 3)


for tail, slant, along in ((12, 4, 0), (60, 20, 0), (130, 43, 0), (40, 90, 0), (110, 100, 0), (60, 20, 1), (130, 43, 1), (40, 90, 1)):
    p, u, let, line, beside = tailed_box(tail, slant, along)
    job, src, clean = run(p, f"erase_tailed_{tail}_{slant}_{along}", {u: {"tr": "x"}})
    n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 200)[let].sum())
    check(let.sum() > 1000 and n == 0, f"a narrow drawn box with a tail of {tail} px, {slant} to the left{', the mask down the tail' * along}: the letters on its line go ({n} of {int(let.sum())} px left)")
    n, m = (int((np.abs(clean - src).sum(axis=2) > 90)[x].sum()) for x in (line, beside))
    check(line.sum() > 1000 and n <= 0.01 * line.sum(), f"... its line and the tail's stay ({n} of {int(line.sum())} px painted)")
    check(beside.sum() >= 30 and m <= 0.25 * beside.sum(), f"... also where the letters hung on it ({m} of {int(beside.sum())} px painted)")

# ---- a letter whose foot stands just over a drawn box's line, a soft bridge between them, with other letters close to the line all round (they were
# measured as the line, which looked twice as thick: the foot stayed on it). A letter of
# thin soft strokes, mostly edge, stayed whole: too little of it is in the letters' full colour, and nothing asked whether it stands on the line.
# With `rise` the box's line rises a little under the letter, where a line drawn from outside ends on it: no outside right behind it, so the
# line was taken for part of the letter there (a crack in it)
for soft, rise in ((0, 0), (1, 0), (0, 1)):
    p = pagekit.Page(330, 270, "en")
    p.dr.rectangle([0, 0, 330, 270], fill=PAPER)
    p.dr.line([(152, 212), (152, 270)], fill=INK, width=5 + rise)
    clean = np.array(p.im)
    shape = [(70, 50), (260, 50), (260, 212), *[(177, 212), (174, 209), (131, 209), (128, 212)] * rise, (70, 212)]
    p.dr.line(shape + shape[:2], fill=INK, width=3)
    line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
    before = np.array(p.im).astype(int)
    for k in range(6):                                                          # letters free of the line, 5 px off it
        for x, y in ((78 + 30 * k, 58), (78 + 30 * k, 78 + 26 * (k % 2))):
            p.dr.line([(x, y), (x + 14, y)], fill=INK, width=3)
            p.dr.line([(x + 7, y), (x + 7, y + 14)], fill=INK, width=3)
    for k in range(5):
        for x in (78, 238):
            p.dr.line([(x, 84 + 22 * k), (x + 14, 84 + 22 * k)], fill=INK, width=3)
            p.dr.line([(x + 12 * (x < 100), 84 + 22 * k), (x + 12 * (x < 100), 98 + 22 * k)], fill=INK, width=3)
    for a, b in (((140, 184), (164, 184)), ((163, 184), (163, 204)), ((138, 204), (164, 204))):   # the letter: a bar, a stroke down, its foot
        p.dr.line([a, b], fill=INK, width=2 if soft else 4)
    if soft:
        at = (130, 176, 172, 210)
        p.im.paste(p.im.crop(at).filter(ImageFilter.GaussianBlur(1.0)), at)
        p.dr.rectangle([158, 206, 164, 210 - 3 * rise], fill=(176, 148, 112))              # ... and the soft bridge down to the line
    else:
        p.dr.rectangle([140, 206, 164, 210 - 3 * rise], fill=(176, 148, 112))
    let = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    ImageDraw.Draw(box := Image.new("L", (330, 270))).polygon(shape, fill=255)
    box = (np.array(box) > 0) & ~dilate(line, 1)
    mask = np.zeros((270, 330), bool)
    mask[40:222, 60:270] = True
    bi = add_map(p, box)
    p.bubbles[bi]["taken"] = True
    u = add_block(p, bbox_of(mask), mask, bi)
    job, src, clean = run(p, f"erase_foot_{soft}{rise}", {u: {"tr": "x"}})
    foot = let & box & (np.abs(src - np.array(PAPER)).sum(axis=2) > 200)
    foot[:178], foot[207:] = False, False
    n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 100)[foot].sum())
    m = int((np.abs(clean - src).sum(axis=2) > 90)[line].sum())
    what = f"a letter{' of thin soft strokes' * soft} whose foot stands just over a drawn box's line{', a line from outside ending there' * rise}"
    check(foot.sum() > 100 and n == 0, f"{what}: goes whole ({n} of {int(foot.sum())} px left)")
    check(line.sum() > 1500 and m == 0, f"... and the line stays whole ({m} of {int(line.sum())} px painted)")

# ---- a drawn box's line with soft edges, with a step in it, a letter hanging on the step: only a few points of the line meet clean paper
# (the letters that stand free are not measured), and the line keeps its thickness all the same: with nothing to go by it was painted over
# straight across the step
for step in (3, 4):
    p = pagekit.Page(330, 270, "en")
    p.dr.rectangle([0, 0, 330, 270], fill=PAPER)
    shape = [(70, 50), (260, 50), (260, 212), (200, 212), (196, 212 - step), (120, 212 - step), (116, 212), (70, 212)]
    p.dr.line(shape + shape[:2], fill=tuple(int(a - (a - b) * 0.2) for a, b in zip(PAPER, INK)), width=9)       # (between paper and ink)
    p.dr.line(shape + shape[:2], fill=INK, width=7)
    p.dr.rectangle([60, 120, 66, 126], fill=PAPER)
    p.dr.rectangle([74, 120, 76, 126], fill=PAPER)                                              # (its edge is sharp only here)
    line = np.abs(np.array(p.im).astype(int) - np.array(PAPER)).sum(axis=2) > 200
    before = np.array(p.im).astype(int)
    for y in (70, 104, 138):
        for x in (92, 132, 172, 212):
            p.dr.line([(x, y), (x + 24, y)], fill=INK, width=4)
            p.dr.line([(x + 20, y), (x + 4, y + 24)], fill=INK, width=4)
    p.dr.line([(140, 178), (166, 178)], fill=INK, width=4)                                      # the letter on the step
    p.dr.line([(152, 178), (152, 212 - step)], fill=INK, width=4)
    let = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    ImageDraw.Draw(box := Image.new("L", (330, 270))).polygon(shape, fill=255)
    box = (np.array(box) > 0) & ~dilate(line, 1)
    mask = np.zeros((270, 330), bool)
    mask[40:222, 60:270] = True
    bi = add_map(p, box)
    p.bubbles[bi]["taken"] = True
    u = add_block(p, bbox_of(mask), mask, bi)
    job, src, clean = run(p, f"erase_step_{step}", {u: {"tr": "x"}})
    n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 200)[let & box].sum())
    m = int((np.abs(clean - src).sum(axis=2) > 90)[line].sum())
    check(n == 0 and m == 0, f"a drawn box's soft line with a step of {step} px, a letter on it: the letter goes ({n} px left), the line stays ({m} of {int(line.sum())} px painted)")

# ---- a caption whose columns are a block each, their boxes edge to edge, on old paper that is darker at its ends: a letter's tip that reaches
# past the seam into the next column's box goes with it (its own column did not paint there, the other took it for ink running on: a row
# of dots stayed). With lines of a drawing running into the left column's letters that column is the eraser model's: what stands in the
# margin round the next column's box stays on the model's list (taken off it unpainted, the model drew a smudge round it)
for drawn in (0, 1):
    p = pagekit.Page(300, 330, "en")
    p.dr.rectangle([0, 0, 300, 330], fill=PAPER)
    for y0, y1 in ((0, 76), (246, 330)):
        p.dr.rectangle([0, y0, 300, y1], fill=tuple(v - 17 for v in PAPER))
    cols = []
    for k, x in enumerate((200, 150, 100)[drawn:]):                             # right to left, 50 px each
        before = np.array(p.im).astype(int)
        left = drawn and x == 100
        for y in (104, 150, 196):
            p.dr.line([(x + 10, y), (x + (38 if left else 40), y)], fill=INK, width=5)
            p.dr.line([(x + 38, y), (x + 14, y + 28)], fill=INK, width=5)
        if k:
            p.dr.line([(x + 30, 150), (x + (49 if left else 60), 150 if left else 144)], fill=INK, width=5)   # the tip
        m = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
        if left:
            for y in (104, 150, 196):
                p.dr.line([(0, y), (x + 9, y)], fill=INK, width=5)
        cols.append(m)
        add_block(p, [x, 30, x + 50, 290], dilate(m, 1), None)
    let = np.any(cols, axis=0)
    ids_ = [b["id"] for b in p.blocks]
    p.units[:] = [dict(p.units[0], blocks=ids_, bbox=[100, 30, 250 - 50 * drawn, 290], columns=len(ids_))]
    job, src, clean = run(p, f"erase_seam_{drawn}", {1: {"tr": "x"}})
    n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 300)[let].sum())
    check(let.sum() > 1500 and n == 0 and bool(lama_masks) == bool(drawn),
          f"a caption in columns, a letter's tip at the seam{', the left column on a drawing' * drawn}: all of it goes ({n} of {int(let.sum())} px left)")

# ---- the finder's text box reaches over a drawn box's line on three sides, and the reader's letters stand beside it: the mask as a whole
# is no rectangle, but under the finder's box it is one: the line and the drawing under it stay (nothing was asked there, and the eraser model
# drew a new, broken line round the box)
p = pagekit.Page(420, 330, "en")
p.dr.rectangle([0, 0, 420, 330], fill=(96, 130, 84))
for k in range(12):
    p.dr.line([(0, 30 + 26 * k), (99, 40 + 26 * k)], fill=(50, 80, 50), width=2)
p.dr.rectangle([100, 60, 300, 250], fill=PAPER)
clean = np.array(p.im)
p.dr.rectangle([100, 60, 300, 250], outline=INK, width=3)
line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
let = np.any([draw_text(p, (126 + 34 * c, 88 + 32 * k), ch, size=26, fill=INK, anchor="mm") for c, col in enumerate(("KAT", "TORNE", "MIBAN", "GENTS", "RUSEN"))
              for k, ch in enumerate(col)], axis=0)
body = np.zeros((330, 420), bool)
body[64:247, 104:297] = True
under = np.zeros((330, 420), bool)
under[53:257, 92:212] = True
add_block(p, [92, 53, 212, 257], under | dilate(let, 2), add_map(p, body, False))
job, src, clean = run(p, "erase_box_beside", {1: {"tr": "x"}})
n, m = (int((np.abs(clean - src).sum(axis=2) > 60)[x].sum()) for x in (line, ~dilate(body, 4)))
check(line.sum() > 2000 and n == 0 and m == 0, f"the finder's box over a balloon's line, more letters beside it: the line and the drawing stay ({n} and {m} px painted)")
n = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 200)[let].sum())
check(let.sum() > 2000 and n == 0, f"... and the letters go ({n} of {int(let.sum())} px left)")

# ---- a narrow drawn box taken for a balloon, letters on its line that cut two opposite corners off its map: what is left fills less of its
# rectangle than a box does, and it lost its rule for its line: the eraser model got the line's surroundings over a whole side, and the line broke
p = pagekit.Page(420, 330, "en")
p.dr.rectangle([0, 0, 420, 330], fill=(214, 140, 92))
p.dr.rectangle([150, 40, 240, 240], fill=PAPER)
clean = np.array(p.im)
p.dr.rectangle([150, 40, 240, 240], outline=INK, width=3)
line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
before = np.array(p.im).astype(int)
for a, b in (((170, 42), (170, 92)), ((158, 58), (184, 54)), ((158, 74), (186, 70)), ((152, 108), (184, 102)),                       # on the top and the left side
             ((206, 186), (238, 184)), ((214, 186), (208, 226))):                                                             # on the right side
    p.dr.line([a, b], fill=INK, width=4)
for x, y, ch in ((174, 140, "S"), (174, 172, "T"), (174, 206, "Y"), (216, 64, "N"), (216, 98, "K"), (216, 132, "M"), (216, 162, "T")):
    draw_text(p, (x, y), ch, size=26, fill=INK, anchor="mm")
let = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
body = np.zeros((330, 420), bool)
body[44:237, 154:237] = True
body[44:110, 154:188] = body[184:237, 204:237] = False                          # (as the search gives it)
mask = np.zeros((330, 420), bool)
mask[34:232, 140:236] = True
bi = add_map(p, body, False)
p.bubbles[bi]["taken"] = True
add_block(p, bbox_of(mask), mask, bi)
job, src, clean = run(p, "erase_box_corners", {1: {"tr": "x"}})
round_it = np.ones((330, 420), bool)
round_it[38:243, 148:243] = False
off_line = line & ~dilate(let, 4)
n, k = (int((np.abs(clean - src).sum(axis=2) > 60)[x].sum()) for x in (off_line, round_it))
m = int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 220)[let & ~dilate(line, 2)].sum())   # (what the stub greyed is gone)
check(off_line.sum() > 1000 and n <= 0.01 * off_line.sum() and k <= 60, f"a drawn box with two corners cut off by letters: its line and the drawing round it stay ({n} and {k} px painted)")
check(let.sum() > 1500 and m <= 0.01 * let.sum(), f"... and the letters go ({m} of {int(let.sum())} px left)")

# ---- a narrow drawn box taken for a balloon, one letter that touches its top and its left side: the corner behind it is under a third as wide as
# long, like the line of a box drawn crooked, and half of the letter stayed on the clean page; this box is drawn crooked, too, so its corner is wider
# than the box's rectangle, and the ends of the letter's bars stayed there. The ground under a step in a box's line, in the paper's colour, is past the
# line, and the line stays: a strip over three letters long, a flat one of a quarter of a letter


def thin_corner(size, outside):
    """A box with letters `size` px high; the first one cuts a strip off its top left corner, or (`outside`: the box's right side, how much
    higher its lower right part ends, from where on) the ground under a step is as light as its paper. -> (page, letters, the line off them)"""
    p = pagekit.Page(420, 420, "en")
    p.dr.rectangle([0, 0, 420, 420], fill=PAPER if outside else (214, 140, 92))
    x1, step, foot = outside or (240, 0, 196)
    top = 150 if outside else 141
    shape = [(top, 40), (x1, 40), (x1, 240 - step), (foot, 240 - step), (foot, 240), (150, 240), (150, 118)]
    p.dr.polygon(shape, fill=PAPER)
    clean = np.array(p.im)
    p.dr.line(shape + shape[:1], fill=INK, width=3)
    line = np.abs(np.array(p.im).astype(int) - clean).sum(axis=2) > 90
    before = np.array(p.im).astype(int)
    if not outside:
        for a, b in (((168, 42), (168, 104)), ((149, 58), (186, 54)), ((150, 82), (188, 78))):
            p.dr.line([a, b], fill=INK, width=4)
    for k in range(0 if outside else 2, 6):
        draw_text(p, (174, 60 + 31 * k), "STYMNK"[k], size=26, fill=INK, anchor="mm")
    for c in range(1, 4 if outside else 2):
        for k in range(5):
            draw_text(p, (174 + 42 * c - 4, 64 + 31 * k), "KENTORAMIBUTSGE"[5 * c + k - 5], size=26, fill=INK, anchor="mm")
    let = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    ImageDraw.Draw(body := Image.new("L", (420, 420))).polygon(shape, fill=255)
    body = (np.array(body) > 0) & ~dilate(line, 1)
    if not outside:
        body[:106, :171] = False                                                # (as the search gives it: cut off by the letter)
    mask = np.zeros((420, 420), bool)
    mask[34:246, top - 8:x1 + 8] = True
    bi = add_map(p, body, False)
    p.bubbles[bi]["taken"] = True
    n = int(1.6 * (x1 - 150) * 200 / 1.25 / size ** 2)                          # (as many letters as make their size, half as wide as high)
    add_block(p, bbox_of(mask), mask, bi, src="N" * n)
    near = np.zeros((420, 420), bool)                                           # (round the corner the line is the eraser model's, as before)
    near[:130, :200] = outside is None
    return p, let & ~dilate(line, 2), line & ~dilate(let, 4) & ~near


for name, step in (("a letter that cuts a thin corner off a drawn box", None), ("a drawn box with a long step in its line", (340, 16, 232)), ("a drawn box with a flat step in its line", (300, 8, 226))):
    p, let, line = thin_corner(30, step)
    off = ip.box_lines(np.array(p.im), {"w": 420, "h": 420, "src": "en", "blocks": p.blocks, "units": p.units, "bubbles": p.bubbles}, p.tlab, p.blab.astype(int), [1], 2)
    n, m = int((off & let).sum()), int((line & ~off).sum())
    check(let.sum() > 1000 and n == 0, f"{name}: the letters go whole ({n} of {int(let.sum())} px taken off the mask)")
    check(line.sum() > 1000 and m == 0, f"... and its line{' away from the corner' if step is None else ''} stays ({m} of {int(line.sum())} px not taken off the mask)")

# ---- old paper is darker on one side: a letter that stands on a drawn box's line gets the paper's colour of its place, as the letters inside the
# box. One colour for the whole box showed the letter's shape
p = pagekit.Page(700, 420, "en")
shade = np.array(PAPER) - np.linspace(0, 24, 700)[None, :, None] * np.ones((420, 1, 3))
p.im.paste(Image.fromarray(shade.round().astype(np.uint8)))
p.dr.rectangle([60, 60, 640, 340], outline=INK, width=4)
line = np.abs(np.array(p.im).astype(int) - shade).sum(axis=2) > 90
before = np.array(p.im).astype(int)
for x in (100, 590):                                                            # (a T on the box's upper line, near either end)
    p.dr.rectangle([x - 2, 62, x + 2, 94], fill=INK)
    p.dr.rectangle([x - 14, 90, x + 14, 94], fill=INK)
on = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
for k in range(3):
    draw_text(p, (110, 150 + 60 * k), "KENTORAMI BUTSUGE"[k:k + 13], size=44, fill=INK)
body = np.zeros((420, 700), bool)
body[66:335, 66:635] = True
bi = add_map(p, body & ~dilate(on, 1), False)
p.bubbles[bi]["taken"] = True
mask = np.zeros((420, 700), bool)
mask[56:344, 56:644] = True
add_block(p, bbox_of(mask), mask, bi, src="TT" + "KENTORAMI BUTSUGE" * 2)
job, src, clean = run(p, "erase_shade", {1: {"tr": "x"}})
on &= ~dilate(line, 3)
d = np.abs(clean - shade).sum(axis=2)[on]
check(on.sum() > 300 and d.max() <= 12, f"a letter on a drawn box's line, the paper darker on one side: the paper's colour of its place (at most {d.max():.0f} off, sum of three; {int(on.sum())} px)")

# ---- a drawn box's tail: where it begins, the box's line can go up round a bit of the ground outside. That is the line, no letter that stands on
# it (a piece of the line was painted away; judged on what is taken for letters: the eraser model draws some of it again). A letter beside it on
# the same line is found as before, also where the line is open and the ground outside and the paper are one
for gap in (False, True):
    p = pagekit.Page(700, 460, "en")
    grain = np.random.default_rng(5).normal(0, 14, (460, 700, 1))               # (an old scan: the ground outside is grainy, some of it close to the paper)
    p.im.paste(Image.fromarray(np.clip(np.array((214, 168, 128)) + grain, 0, 255).astype(np.uint8)))
    round_ = [(60, 60), (640, 60), (640, 340), (272, 340), (270, 322), (250, 325), (246, 340), (226, 354), (220, 374), (196, 398), (204, 362), (190, 340), (60, 340)]
    p.dr.polygon(round_, fill=PAPER)
    p.dr.line(round_ + round_[:2], fill=INK, width=4)
    if gap:
        p.dr.rectangle([420, 336, 428, 345], fill=PAPER)
    before = np.array(p.im).astype(int)
    for g, c in ((1, tuple(v - 40 for v in PAPER)), (0, INK)):                  # (a letter on the line, with its soft edge)
        p.dr.rectangle([500 - g, 316 - g, 503 + g, 337], fill=c)
        p.dr.rectangle([500 - g, 316 - g, 513 + g, 319 + g], fill=c)
    on = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    for k in range(5):
        draw_text(p, (110, 90 + 36 * k), "KENTORAMI BUTSUGE"[k:k + 13], size=24, fill=INK)
    body = np.zeros((460, 700), bool)
    body[64:338, 64:637] = True
    bi = add_map(p, body, False)
    p.bubbles[bi]["taken"] = True
    mask = np.zeros((460, 700), bool)
    mask[56:346, 56:646] = True
    add_block(p, bbox_of(mask), mask, bi, src="L" + "KENTORAMI BUTSUGE" * 4)
    lay = {"w": 700, "h": 460, "src": "en", "blocks": p.blocks, "bubbles": p.bubbles}
    stand = ip.outline_cuts(np.array(p.im), lay, p.tlab.astype(np.int32), p.blab.astype(np.int32), [1], np.zeros(on.shape, bool))[4]
    root = np.zeros((460, 700), bool)
    root[318:338, 243:276] = True
    got, took = int((on & stand)[:336].sum()), int((root & stand).sum())
    check(got >= 0.95 * on[:336].sum() and (gap or took == 0),
          f"a letter on a drawn box's line is found{', a gap in the line' if gap else '; the line round the ground outside, where the tail begins, is none'} ({got} of {int(on[:336].sum())} px{'' if gap else f', {took} px of the line'})")

# ---- the last column of a caption is one letter, and the finder's box stands beside it: the mask holds a part of the letter only, and the
# rest stood on the clean page as a speck. It goes whole. A small drawn frame that a mask brushes is no letter, whatever its size: it is not
# in the letters' ink. Only where text runs in columns: in other writing no such box was seen, and the drawings beside it were at risk
for lang in ("ja", "ko"):
    p = pagekit.Page(360, 330, lang)
    grain = np.random.default_rng(3).normal(0, 10, (330, 360, 1)) + np.array(PAPER)   # (old paper: half of the letter was the eraser model's)
    p.im.paste(Image.fromarray(grain.clip(0, 255).astype(np.uint8)))
    col = np.any([draw_text(p, (240, 60 + 30 * k), ch, size=27, fill=INK, anchor="mm") for k, ch in enumerate("ソノウチハチ")], axis=0)
    one = draw_text(p, (200, 60), "ガ", size=27, fill=INK, anchor="mm")
    before = np.array(p.im).astype(int)
    p.dr.rectangle([226, 236, 250, 256], fill=(150, 170, 200), outline=(20, 60, 150), width=3)
    frame = np.abs(np.array(p.im).astype(int) - before).sum(axis=2) > 0
    x0, y0, x1, y1 = bbox_of(one)
    part = one & (np.arange(330) >= y0 + 12)[:, None]                           # (the mask: its lower part)
    add_block(p, bbox_of(col), dilate(col, 1), None, src="ソノウチハチ")
    add_block(p, [x0 - 2, y0 + 12, x1 + 2, y1 + 12], part, None, src="ガ")
    brush = frame & (np.arange(330) < 240)[:, None]
    p.tlab[brush] = 1
    job, src, clean = run(p, f"erase_half_{lang}", {1: {"tr": "x"}, 2: {"tr": "x"}}, {"src": lang, "dst": "en", "sfx": False})
    left = np.abs(clean - np.array(PAPER)).sum(axis=2) > 100   # (more than the paper's own grain, which the fill has too)
    n, m = int(left[one].sum()), int((np.abs(clean - src).sum(axis=2) > 60)[frame & ~dilate(brush, 6)].sum())   # (what the stub greyed counts as left)
    if lang == "ja":
        check(one.sum() > 150 and part.sum() < 0.7 * one.sum() and n == 0, f"a caption's last letter, its mask holds {int(part.sum())} of {int(one.sum())} px: it goes whole ({n} px left)")
        check(int((np.abs(clean - np.array(PAPER)).sum(axis=2) > 230)[col].sum()) == 0, "... with the caption beside it")
    else:
        check(n > 20, f"a page whose writing runs in lines: nothing is taken beyond the masks ({n} px of a mark stay)")
    check(frame.sum() > 400 and m == 0, f"... and a small drawn frame its mask brushes stays ({m} px of it painted, {lang})")

# ---- paper_grain: a paper fill on an old scan gets the grain and the shade of the paper beside it; white and even paper stays as it was filled


def scan(dev, tone=(228, 200, 158), dark=0, seed=3, size=(360, 520)):
    """Made-up paper: blotches of a few px (std `dev` of a channel) on `tone`, darker by `dark` towards the right. -> uint8"""
    h, w = size
    g = np.random.default_rng(seed).normal(0, 1, (h, w)).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 1.2)
    a = np.array(tone, np.float32) - np.linspace(0, dark, w)[None, :, None] + (g / g.std() * dev)[..., None]
    return np.clip(np.round(a), 0, 255).astype(np.uint8)


def filled(im, box, tone=None, line=None):
    """The page `im` with letters in `box`, and the same page with one even colour over the box (as the paper fills leave it). -> page, erased"""
    x0, y0, x1, y1 = box
    src, out = im.copy(), im.copy()
    tone = np.median(im[y0:y1, x0:x1].reshape(-1, 3), axis=0) if tone is None else tone
    for x in range(x0 + 12, x1 - 20, 30):
        src[y0 + 14:y1 - 14, x:x + 7] = (50, 40, 36)
    out[y0:y1, x0:x1] = np.round(tone).astype(np.uint8)
    if line is not None:
        for p in (src, out):
            cv2.rectangle(p, (x0 - 3, y0 - 3), (x1 + 2, y1 + 2), line, 3)
    return src, out


def grained(src, out, redrawn=None):
    got = out.copy()
    ip.paper_grain(got, src, np.zeros(src.shape[:2], bool) if redrawn is None else redrawn)
    return got


def rough(a):
    """the fine unevenness of a piece of a picture: std of what is left round its mean over 15 px"""
    a = a.astype(np.float32)
    return float((a - cv2.blur(a, (15, 15)))[8:-8, 8:-8].std(axis=(0, 1)).mean())


BOX = (150, 90, 370, 250)
IN = np.s_[BOX[1]:BOX[3], BOX[0]:BOX[2]]
none = np.zeros((360, 520), bool)
for name, paper in (("white", np.full((360, 520, 3), 255, np.uint8)), ("even", np.full((360, 520, 3), (228, 200, 158), np.uint8)), ("nearly even (0.7)", scan(0.7))):
    src, out = filled(paper, BOX)
    check((grained(src, out) == out).all(), f"{name} paper: a fill stays as it was painted")
for dev in (2.5, 5):
    src, out = filled(scan(dev), BOX)
    got = grained(src, out)
    a, b = rough(got[IN]), rough(src[:80])
    check(0.7 * b <= a <= 1.3 * b, f"grainy paper ({dev}): the fill has the paper's grain ({a:.1f}, the paper {b:.1f}, the fill before {rough(out[IN]):.1f})")
    away = none.copy()
    away[BOX[1] - 1:BOX[3] + 1, BOX[0] - 1:BOX[2] + 1] = True
    check((got[~away] == out[~away]).all(), "... nothing is changed outside the fill")
    far = np.abs(got[IN].astype(int) - np.median(got[IN].reshape(-1, 3), axis=0)).max()
    check(far <= 6 * dev, f"... and no piece of a letter or a line comes into it ({far:.0f} from its colour at most)")
    check((grained(src, out) == got).all(), "... the same page gives the same picture")
src, out = filled(scan(3, dark=40), BOX)
got = grained(src, out).astype(int)
left, right = (got[BOX[1]:BOX[3], s].mean() - scan(3, dark=40)[BOX[1]:BOX[3], s].astype(int).mean() for s in (slice(150, 180), slice(340, 370)))
check(abs(left) < 5 and abs(right) < 5, f"paper that darkens to one side: the fill follows it ({left:+.1f} and {right:+.1f} at its two ends; one colour: {(out[IN][:, :30].mean() - scan(3, dark=40)[IN][:, :30].mean()):+.1f})")
src, out = filled(scan(4), BOX)
model = none.copy()
model[BOX[1]:BOX[3], 260:370] = True
soft = np.float32((228, 200, 158)) - np.clip((np.arange(520) - 260) / 3.6, 0, 30)[None, :, None].repeat(360, 0)
for name, dev, paint in (("a soft shade", 4, lambda q: np.copyto(q, np.uint8(soft), where=model[..., None])),
                         ("its own grain", 1.6, lambda q: np.copyto(q, np.roll(scan(1.6), 90, axis=0), where=model[..., None]))):
    src, out = filled(scan(dev), BOX)
    put = out.copy()
    paint(put)
    got = grained(src, put, model)
    check((got[model] == put[model]).all() and (got[~model] != put[~model]).any(), f"what the eraser model painted ({name}) is left alone, the fill beside it gets its grain")
src, out = filled(scan(4), BOX)
put = cv2.line(out.copy(), (262, 200), (368, 150), (90, 70, 60), 2)
got = grained(src, put, model)
line = (put != out).any(axis=2)
check((got[line] == put[line]).all() and rough(got[96:140, 270:360]) >= 0.7 * rough(src[:80]),
      f"a drawing the eraser model goes on with: its line stays, the flat paper it carried on past the fill gets the grain ({rough(got[96:140, 270:360]):.1f})")
src, out = filled(scan(4), BOX)
put = out.copy()
put[model] = np.roll(scan(4, tone=(216, 188, 146)), 90, axis=0)[model]   # (darker than the fill, as on the page where it was seen)
flat_ = none.copy()
flat_[130:180, 260:290] = True   # (its place: the paper's grain, but for one spot in the fill's colour beside the fill)
put[flat_] = out[flat_]
put[190:230, 320:350] = out[190:230, 320:350]   # (a spot away from every fill: the model's own)
got = grained(src, put, model)
away = model & ~cv2.dilate(flat_.astype(np.uint8), np.ones((19, 19), np.uint8)).astype(bool)   # (its edge is found to within 9 px)
same_ = (got == put).all(axis=2)
rim_ = flat_ & ~cv2.erode(flat_.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool) & (np.arange(520) > 262)[None]   # (its border, not the side where the fill is)
check(rough(put[126:184, 256:294]) < 0.6 * rough(src[:80]) <= rough(got[126:184, 256:294]) and same_[away].all() and same_[rim_].mean() < 0.25,
      f"a place the model painted with grain but for a spot where the fill's one colour goes on: the spot gets the grain, the rest and a spot away from the fill are left alone ({rough(put[126:184, 256:294]):.1f} -> {rough(got[126:184, 256:294]):.1f}; {same_[rim_].mean():.0%} of its border as before)")
edge = none.copy()
edge[BOX[1]:BOX[3], 320:370] = True
for what, dev, dark, carried in (("where the paper darkens", 4, 80, True), ("where the paper is nearly the fill's colour", 1.6, 17, True), ("the paper's own shade", 4, 80, False)):
    src, out = filled(scan(dev, dark=dark), BOX)
    put = out.copy()
    put[edge] = np.roll(scan(dev, tone=out[100, 200]) if carried else scan(dev, dark=dark, seed=5), 90, axis=0)[edge]   # (with a grain of its own)
    bare = put.copy()
    cv2.line(put, (326, 205), (364, 220), (90, 70, 60), 2)
    cv2.line(put, (326, 240), (364, 232), tuple(int(v) - 36 for v in out[100, 200]), 1)   # (and a faint one)
    line = (put != bare).any(axis=2)
    got = grained(src, put, edge)
    if carried and dark == 80:
        was, now = (float(np.abs(q[100:190, 326:364].astype(int).mean(axis=(0, 1)) - scan(4, dark=dark)[100:190, 326:364].astype(int).mean(axis=(0, 1))).mean()) for q in (put, got))
        check(was > 8 and now < 3 and (got[line] == put[line]).all(), f"the model goes on in the fill's colour, with a grain of its own, {what}: it gets the paper's shade, the lines in it stay ({was:.1f} -> {now:.1f} a channel from the paper)")
    else:
        check((got[edge] == put[edge]).all() and (got[~edge] != put[~edge]).any(), f"... {what if carried else 'painted in ' + what}: the model's place is left alone")
spot = none.copy()
spot[170:200, 300:330] = True
for dev in (4, 0.7):
    src = scan(dev)
    put = src.copy()
    put[spot] = np.median(src.reshape(-1, 3), axis=0)
    got = grained(src, put, spot)
    if dev == 4:
        check(rough(got[170:200, 300:330]) >= 0.7 * rough(src[:80]) and (got[~spot] == put[~spot]).all(), "a place the eraser model left as one smooth spot on grainy paper gets the grain")
    else:
        check((got == put).all(), "... on nearly even paper it stays as it is")
# a drawn box filled up to its line has no paper of its own left: the paper past the line, if the box's ground was of the same kind
src, out = filled(scan(4), BOX, line=(40, 34, 30))
got = grained(src, out)
a, b = rough(got[IN]), rough(src[:80])
check(0.7 * b <= a <= 1.3 * b, f"a box filled up to its line, the same paper on both sides: it gets the grain ({a:.1f}, the paper {b:.1f})")
plain = scan(4)
plain[IN] = (228, 200, 158)
src, out = filled(plain, BOX, line=(40, 34, 30))
check((grained(src, out) == out).all(), "a box whose own ground is even stays even, whatever lies past its line")
for tone in ((228, 200, 158), (226, 226, 226), (255, 255, 255)):   # a clean page saved as JPEG: it shimmers round the letters
    src, out = filled(np.full((360, 520, 3), tone, np.uint8), BOX)
    for x in range(20, 500, 40):   # (letters that stay, outside the fill)
        src[270:300, x:x + 8] = src[40:70, x:x + 8] = (50, 40, 36)
    src = cv2.imdecode(cv2.imencode(".jpg", src, [cv2.IMWRITE_JPEG_QUALITY, 60])[1], cv2.IMREAD_COLOR)
    put = src.copy()
    put[IN] = np.uint8(tone)
    check((grained(src, put) == put).all(), f"clean paper {tone} saved as JPEG: the shimmer round the letters is no grain, the fill stays as it was painted")
# (a narrow case for each limit)
for box, enough in (((150, 90, 216, 206), True), (BOX, False)):   # a drawing all round, one small rest of paper left beside the letters
    rest_ = np.full((360, 520, 3), (90, 110, 80), np.uint8)
    for z in (np.s_[box[1] - 2:box[3] + 2, box[0] - 2:box[2] + 2], np.s_[100:140, 118:148]):
        rest_[z] = scan(4)[z]
    src, out = filled(rest_, box, tone=(228, 200, 158))
    got = grained(src, out)
    if not enough:
        check((got == out).all(), "only a small rest of paper beside a large fill: it stays as it was filled, no pattern of the same few specks")
        continue
    d = got[box[1] + 6:box[3] - 6, box[0] + 6:box[2] - 6].astype(np.float32).mean(axis=2)
    d -= cv2.blur(d, (15, 15))
    like = np.fft.irfft2(np.abs(np.fft.rfft2(d, (256, 256))) ** 2, (256, 256))
    like = max(float(like[a, b] / like[0, 0]) * d.size / ((d.shape[0] - abs(a)) * (d.shape[1] - b)) for a in range(-50, 51) for b in range(0, 27) if max(abs(a), b) >= 12)
    check(d.std() > 2 and like < 0.24, f"a small rest of paper beside a small fill: its specks do not come in rows (like itself further on: {like:.2f})")
rest_ = np.full((360, 520, 3), (90, 110, 80), np.uint8)
for z in (np.s_[BOX[1] - 12:BOX[3] + 12, BOX[0] - 12:BOX[2] + 12], np.s_[100:140, 106:140]):
    rest_[z] = scan(4)[z]
src, out = filled(rest_, BOX, tone=(228, 200, 158))
check((grained(src, out) == out).all(), "narrow strips of paper round a large fill and one small spot where a piece fits: no pattern of that one spot either")


def box_on(ground, page, tone):
    """a drawn box filled up to its line: its own ground `ground`, the page round it `page`"""
    im = page.copy()
    im[IN] = ground[IN]
    return filled(im, BOX, tone=tone, line=(40, 34, 30))


for tone, what in (((250, 244, 236), "in quite another colour than"), ((214, 186, 144), "a little darker than")):
    src, out = box_on(scan(4, tone=tone), scan(4), tone)
    check((grained(src, out) == out).all(), f"a box {what} the paper past its line gets nothing from there")
src, out = box_on(scan(0.7), scan(4), (228, 200, 158))
check((grained(src, out) == out).all(), "a box whose own ground is nearly even gets no coarse grain from past its line")
dots = scan(4).astype(np.int16)
dots[::5, ::6] -= 20
src, out = box_on(scan(4), np.uint8(np.clip(dots, 0, 255)), (228, 200, 158))
check((grained(src, out) == out).all(), "a dot screen printed past a box's line does not come into the box")
even = np.full((360, 520, 3), (228, 200, 158), np.uint8)
for (src, out), what in ((filled(even, BOX), "a fill on it stays as painted"), (box_on(scan(3), even, (228, 200, 158)), "a filled-up box gets nothing from it")):
    for p in (src, out):   # a drawing with soft edges all round
        for x in range(20, 500, 40):
            for y in (30, 60, 256, 290):
                p[y:y + 24, x:x + 20] = (60, 50, 44)
        soft = cv2.GaussianBlur(p, (0, 0), 1.5)
        keep = np.zeros(p.shape[:2], bool)
        keep[BOX[1] - 4:BOX[3] + 4, BOX[0] - 4:BOX[2] + 4] = True
        p[~keep] = soft[~keep]
    check((grained(src, out) == out).all(), f"even paper with a drawing near by whose edges are soft has no grain: {what}")
spots = scan(3)
at = np.random.default_rng(5).integers((4, 4), (350, 510), size=(260, 2))
for y, x in at:
    spots[y:y + 2, x:x + 2] = np.clip(spots[y:y + 2, x:x + 2].astype(int) - 24, 0, 255)
src, out = filled(spots, BOX, tone=(228, 200, 158))
got = grained(src, out)
far = (np.median(got[IN].reshape(-1, 3), axis=0) - got[IN].astype(int)).max()
check((got != out).any() and far <= 17, f"specks on the paper are not sown over the fill ({far:.0f} darker than it at most; the specks 24)")
fold = scan(2)
fold[:, 330:] = np.clip(fold[:, 330:].astype(int) - 26, 0, 255)
src, out = filled(fold, BOX, tone=(228, 200, 158))
got = grained(src, out).astype(int)
off = (got[BOX[1]:BOX[3], 355:370].mean(axis=(0, 1)) - (228, 200, 158)).mean()
check((got != out).any() and off > -14, f"a fold through the fill (the paper 26 darker past it): its shade does not run into the fill ({off:+.1f} at that end)")
bars = scan(4)
for y in range(0, 360, 24):   # lines all over the page, 24 px apart: no piece of clean paper is larger than 15 px
    if not BOX[1] - 6 < y < BOX[3] + 6:
        bars[y:y + 3] = (40, 34, 30)
for x in list(range(0, BOX[0] - 5, 24)) + list(range(BOX[2] + 6, 520, 24)):
    bars[:, x:x + 3] = (40, 34, 30)
src, out = filled(bars, BOX, tone=(228, 200, 158))
got = grained(src, out)
a, b = rough(got[IN]), rough(scan(4)[:80])
check(0.6 * b <= a <= 1.3 * b, f"only small pieces of clean paper between lines: the grain comes from them ({a:.1f}, the paper {b:.1f})")
lines = np.zeros((360, 520), np.float32)
for x in range(12, 520, 34):
    if not BOX[0] - 30 < x < BOX[2] + 24:
        lines[:, x:x + 5] = 1
lines[:, :] = cv2.GaussianBlur(lines, (0, 0), 2.5)
src, out = box_on(scan(2), np.uint8(np.clip(scan(2) * (1 - 0.7 * lines[..., None]), 0, 255)), (228, 200, 158))
a, b = rough(grained(src, out)[IN]), rough(scan(2)[:80])
check(0.7 * b <= a <= 1.3 * b, f"soft-edged lines past a box's line: the box gets the grain of the paper between them ({a:.2f}, the paper {b:.2f})")
yellow = scan(4, tone=(236, 206, 128))   # (a yellow print all round a fill in the paper's colour)
src, out = filled(yellow, BOX, tone=(228, 200, 158))
check((grained(src, out) == out).all(), "only a print of another tint beside the fill: nothing of it comes into the fill")

# ---- the erase never leaves the balloon: black balloons and boxes that touch black lines, white ones under a box that reaches past them
K = 3   # (drawn three times as large and scaled down: soft edges, as on a real page)
INK = (17, 17, 17)


def scene(art, shapes, reach=-2, size=(560, 420)):
    """`art`(d, k) draws the picture, then each of `shapes` = (kind, box, paper, outline, words, mapped, at) comes on it. Each is a piece whose
    text mask is a box: its balloon's, `reach` px past it. `mapped`: with a balloon map (the paper inside the outline), or none (black on a black
    frame is one region with it). -> the picture, the same without the words, layout, text mask, balloon map"""
    W, H = size
    pics = []
    for words_too in (True, False):
        im = Image.new("RGB", (W * K, H * K), "white")
        d = ImageDraw.Draw(im)
        art(d, lambda *v: [x * K for x in v])
        for kind, (x0, y0, x1, y1), paper, outline, words, mapped, at in shapes:
            q = [x0 * K, y0 * K, x1 * K, y1 * K]
            (d.ellipse if kind == "oval" else d.rectangle)(q, fill=paper, outline=outline, width=4 * K)
            if words_too:
                f = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), 24 * K)
                cx, cy = at or ((x0 + x1) / 2, (y0 + y1) / 2)
                d.multiline_text((cx * K, cy * K), words, font=f, anchor="mm", align="center", spacing=4 * K, fill="white" if sum(paper) < 380 else INK)
        pics.append(np.array(im.resize((W, H), Image.LANCZOS)))
    tl, bl, blocks, bubbles = np.zeros((H, W), np.int32), np.zeros((H, W), np.int32), [], []
    yy, xx = np.mgrid[:H, :W]
    for i, (kind, (x0, y0, x1, y1), paper, outline, words, mapped, at) in enumerate(shapes):
        b = [max(0, x0 - reach), max(0, y0 - reach), min(W, x1 + reach), min(H, y1 + reach)]
        tl[b[1]:b[3], b[0]:b[2]] = i + 1
        if mapped:
            rx, ry = (x1 - x0) / 2 - 5, (y1 - y0) / 2 - 5
            u, v = np.abs(xx - (x0 + x1) / 2) / rx, np.abs(yy - (y0 + y1) / 2) / ry
            bl[(u * u + v * v <= 1) if kind == "oval" else (u <= 1) & (v <= 1)] = len(bubbles) + 1
            bubbles.append({"bbox": [x0, y0, x1, y1], "score": 0.9})
        blocks.append({"id": i + 1, "bbox": b, "bubble": len(bubbles) - 1 if mapped else None, "kind": "text", "lines": [b]})
    lay = {"w": W, "h": H, "blocks": blocks, "bubbles": bubbles,
           "units": [{"id": b["id"], "blocks": [b["id"]], "bubble": b["bubble"], "kind": "text", "bbox": b["bbox"]} for b in blocks]}
    return pics[0], pics[1], lay, tl, bl


def loud(c, k):
    """in the eraser model's place: what it is given shows"""
    y = c.copy()
    y[k] = (230, 60, 60)
    return y


def two_panels(d, k):
    for x0, x1, tone in ((10, 272, (200, 222, 190)), (288, 550, (190, 205, 230))):
        d.rectangle(k(x0, 10, x1, 410), fill=tone, outline=INK, width=5 * K)
        d.rectangle(k(x0 + 5, 290, x1 - 5, 405), fill=(150, 120, 90))
        for a in range(x0 + 20, x1 - 20, 40):
            d.line(k(a, 16, a + 14, 285), fill=(120, 130, 170), width=2 * K)
    for cx, cy in ((85, 262), (470, 262)):   # (two people: a white face in a black line)
        d.ellipse(k(cx - 30, cy - 36, cx + 30, cy + 36), fill="white", outline=INK, width=3 * K)
        d.ellipse(k(cx - 14, cy - 6, cx - 7, cy + 2), fill=INK)
        d.ellipse(k(cx + 7, cy - 6, cx + 14, cy + 2), fill=INK)


def night(d, k):
    d.rectangle(k(10, 10, 550, 410), fill=(24, 28, 52), outline=INK, width=5 * K)
    d.ellipse(k(420, 40, 480, 100), fill=(240, 236, 200))
    for a in range(30, 540, 34):
        d.line(k(a, 300 + a % 7 * 9, a + 20, 404), fill=(52, 60, 96), width=3 * K)


def off(a, b, far=60):
    return int((np.abs(a.astype(int) - b).sum(axis=2) > far).sum())


def erased_boxes(s, model=loud):
    """-> px that are not as on the picture without its words, pieces done again by their letters (None: this code knows no such check), the report, and the
    report on the picture as it was"""
    im_, right, lay_, tl_, bl_ = s
    ids, again = [b["id"] for b in lay_["blocks"]], set()
    more = {"told": again} if hasattr(ip, "letters_only") else {}
    out, _ = ip.erase_picture(im_, lay_, tl_, bl_, ip.dilate(tl_ > 0, 2), ids, model, **more)
    rep = [ip.measure(lay_, tl_, bl_, lay_["units"], np.zeros(tl_.shape, bool), im_, pic, *([again] if more else [])) for pic in (out, im_)]
    return off(out, right), again if more else None, *([{u: e.get("fault") for u, e in x.items() if e.get("fault")} for x in rep]), out


BLACK, WHITE = (12, 12, 12), (255, 255, 255)
for name, art, shapes in (
        ("a black balloon on the panel's frame", two_panels, [("oval", (12, 60, 240, 200), BLACK, INK, "THE LIGHTS\nARE OUT", True, None)]),
        ("... that no balloon map holds", two_panels, [("oval", (12, 60, 240, 200), BLACK, INK, "THE LIGHTS\nARE OUT", False, None)]),
        ("a black box over two panels and the white between them", two_panels, [("box", (170, 40, 400, 150), BLACK, BLACK, "LATER, BY\nTHE HARBOUR", False, None)]),
        ("... with a balloon map", two_panels, [("box", (170, 40, 400, 150), BLACK, BLACK, "LATER, BY\nTHE HARBOUR", True, None)]),
        ("a black balloon over a face", two_panels, [("oval", (30, 110, 250, 250), BLACK, INK, "GO HOME\nNOW", True, None)]),
        ("... that no balloon map holds", two_panels, [("oval", (30, 110, 250, 250), BLACK, INK, "GO HOME\nNOW", False, None)]),
        ("a black balloon over half a face, a white sickle in a black line left of it", two_panels, [("oval", (66, 150, 262, 330), BLACK, INK, "GO HOME\nNOW", True, None)]),
        ("a black box in the page's corner", two_panels, [("box", (380, 330, 560, 420), BLACK, BLACK, "THE END", False, None)]),
        ("a dark balloon in a white line at night", night, [("oval", (60, 80, 330, 230), (20, 22, 40), (245, 245, 245), "WHO IS\nTHERE?", True, None)]),
        ("two black balloons, one over the other", two_panels, [("oval", (300, 30, 500, 140), BLACK, INK, "WAIT!", True, None), ("oval", (330, 125, 540, 235), BLACK, INK, "NO TIME", True, None)])):
    for reach in (-2, 10):
        n, again, fault, before, _ = erased_boxes(scene(art, shapes, reach))
        check(n == 0 and not fault, f"{name}, the mask a box {'over' if reach < 0 else 'reaching past'} it: only the words go ({n} px not as they should be; report {fault or 'without a fault'})")
        check(len(before) == len(shapes), f"... and the report names the words while they stand there ({before})")

face_beside = [("oval", (250, 60, 446, 330), WHITE, INK, "!?", True, None)]   # (a white balloon over a face, its outline touching the frame)
s = scene(two_panels, face_beside, 10)
n, again, fault, _, out = erased_boxes(s)
check(n == 0 and not fault, f"a white balloon under a box that reaches past it: the words go, its outline and the drawing round it stay ({n} px, report {fault or 'without a fault'})")
over = [("oval", (30, 40, 262, 190), WHITE, INK, "I KNOW", True, None), ("oval", (170, 170, 420, 320), WHITE, INK, "SO DO I", True, None)]
n, again, fault, _, out = erased_boxes(scene(two_panels, over, 12))
check(n == 0 and not fault, f"... two of them, one box over a corner of the other ({n} px, report {fault or 'without a fault'})")
if hasattr(ip, "letters_only"):
    s = scene(two_panels, face_beside, 10)
    kept = np.zeros(s[3].shape, bool)
    wild = s[1].copy()
    wild[60:120, 420:470] = (230, 60, 60)   # (an erase that painted beside the balloon)
    check(ip.strayed(s[0], wild, s[2], s[3], s[4], [1]) == {1} and not ip.strayed(s[0], s[1], s[2], s[3], s[4], [1]),
          "the check after an erase names a piece painted over past its balloon, and none that kept inside")
    s = scene(two_panels, [("oval", (12, 60, 240, 200), BLACK, INK, "THE LIGHTS\nARE OUT", True, None)])
    im_, right, lay_, tl_, bl_ = s
    ink = np.abs(im_.astype(int) - right).sum(axis=2) > 60
    b = bbox_of(ink)
    b = [b[0] - 3, b[1] - 3, b[2] + 3, b[3] + 3]
    tl_[:] = 0
    tl_[b[1]:b[3], b[0]:b[2]] = 1
    lay_["blocks"][0]["bbox"] = b
    check(ip.letters_only(im_, lay_, tl_, bl_, [1], kept) == {}, "a box round the words only, in a black balloon: the erase as it always was")
    s = scene(two_panels, [("oval", (12, 60, 240, 200), BLACK, INK, "THE LIGHTS\nARE OUT", True, None)])
    ys, xs = np.nonzero(np.abs(s[0].astype(int) - s[1]).sum(axis=2) > 60)
    s[4][:, :xs.min() - 1] = 0   # (the map stops short: the first letters stand at its edge)
    n, again, fault, _, _ = erased_boxes(s)
    check(n == 0 and not fault, f"letters at the edge of a black balloon's map go, too ({n} px left)")
    s[4][:, :xs.min() + 6] = 0
    n, again, fault, _, _ = erased_boxes(s)
    check(n == 0 and not fault, f"... and letters half past it ({n} px left)")
    # small marks away from the words (the dots of a line's end), and a soft glow round the letters: gone with them, as from any balloon
    for name, words, at, glow in (("three dots far from the words", "NO", (70, 110), None), ("a glow round the letters", "WHO IS\nTHERE", None, (200, 20, 20))):
        for box in ((12, 60, 240, 200), (300, 60, 530, 200)):   # (on the panel's frame; clear of it)
            s = scene(two_panels, [("oval", box, BLACK, INK, words, True, at and (box[0] + at[0], at[1]))])
            ink = np.abs(s[0].astype(int) - s[1]).sum(axis=2) > 60
            if glow:
                far = cv2.GaussianBlur(ink.astype(np.float32), (0, 0), 7)[..., None] * 1.6
                s[0][:] = np.where(ink[..., None], s[0], np.clip(s[0] + far.clip(0, 1) * (np.array(glow) - s[0]), 0, 255)).astype(np.uint8)
            else:
                for x in (150, 158, 166):
                    s[0][146:149, box[0] + x:box[0] + x + 3] = 255
            n, again, fault, _, out = erased_boxes(s)
            check(n == 0 and off(out, s[1], 15) == 0 and not fault, f"a black balloon, {name}: gone, too ({n} px, {off(out, s[1], 15)} faint ones; report {fault or 'without a fault'})")
    # ... and only where it is sure: never a letter left that the erase takes away today
    def open_ground(d, k):
        d.rectangle(k(0, 0, 560, 420), fill=(8, 10, 14))
        d.ellipse(k(330, 200, 540, 400), fill=(30, 90, 170))
    def words_on(s, x, y, words, by=3):
        """white words on the picture itself, under a box round them (`by` px); no balloon"""
        im = Image.fromarray(s[0])
        ImageDraw.Draw(im).text((x, y), words, font=ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), 30), fill="white")
        im = np.array(im)
        b = bbox_of((im != s[0]).any(axis=2))
        b = [b[0] - by, b[1] - by, b[2] + by, b[3] + by]
        tl = np.zeros(s[3].shape, np.int32)
        tl[b[1]:b[3], b[0]:b[2]] = 1
        block = {"id": 1, "bbox": b, "bubble": None, "kind": "text", "lines": [b]}
        return im, dict(s[2], blocks=[block], units=[{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": b}]), tl
    s = scene(open_ground, [])
    im_, lay_, tl_ = words_on(s, 60, 60, "IT GOT MUCH WORSE.")
    check(ip.letters_only(im_, lay_, tl_, s[4], [1], kept) == {} and ip.letters_only(im_, lay_, tl_, s[4], [1], kept, {1}) == {},
          "words on open dark ground, no balloon, a box close round them: the erase as it always was")
    s = scene(two_panels, [("oval", (12, 60, 240, 200), BLACK, (245, 245, 245), "THE LIGHTS\nARE OUT", True, None)])
    got = ip.letters_only(s[0], s[2], s[3], s[4], [1], kept)
    hung = s[0].copy()
    hung[62:92, 122:127] = 255   # (a stroke that hangs on the balloon's white line)
    check(list(got) == [1] and ip.letters_only(hung, s[2], s[3], s[4], [1], kept) == {},
          "a letter that hangs on a black balloon's outline: not sure to have them all, the erase as it always was")
    def one_box(im, b, inb=None):
        """one piece whose text mask is the box `b` on the picture, `inb` its balloon's map"""
        tl, bl = np.zeros(im.shape[:2], np.int32), np.zeros(im.shape[:2], np.int32)
        tl[b[1]:b[3], b[0]:b[2]] = 1
        if inb is not None:
            bl[inb] = 1
        block = {"id": 1, "bbox": list(b), "bubble": None if inb is None else 0, "kind": "text", "lines": [list(b)]}
        lay = {"w": im.shape[1], "h": im.shape[0], "blocks": [block], "bubbles": [] if inb is None else [{"bbox": list(b), "score": 0.9}],
               "units": [{"id": 1, "blocks": [1], "bubble": block["bubble"], "kind": "text", "bbox": list(b)}]}
        return [ip.letters_only(im, lay, tl, bl, [1], np.zeros(tl.shape, bool), again) for again in (None, {1})]
    def write(im, x, y, words, size, fill):
        im = Image.fromarray(im)
        ImageDraw.Draw(im).text((x, y), words, font=ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), size), fill=fill)
        return np.array(im)
    yy, xx = np.mgrid[:420, :560]
    oval = ((xx - 280) / 200) ** 2 + ((yy - 200) / 110) ** 2 <= 1
    paint = np.zeros((420, 560, 3), np.uint8) + np.array([30, 110, 80], np.uint8)
    paint[(xx - 160) ** 2 + (yy - 300) ** 2 < 170 ** 2] = (250, 235, 170)
    def through(share):
        im = paint.copy()
        im[oval] = (share * np.array([225, 250, 225]) + (1 - share) * paint[oval]).astype(np.uint8)
        return write(im, 160, 180, "TOO LITTLE SALT", 30, INK)
    b = [78, 88, 482, 312]
    check(one_box(through(1.0), b, oval)[1] != {} and one_box(through(0.85), b, oval) == [{}, {}],
          "a balloon one sees the painting through: its paper is not one colour, the erase as it always was")
    half = np.zeros((420, 560, 3), np.uint8) + np.array([81, 86, 131], np.uint8)
    half[:, :250] = (40, 70, 110)
    half[230:] = (120, 170, 200)
    for x in range(290, 480, 45):
        half[110 + x % 4 * 20:124 + x % 4 * 20, x:x + 5] = 12   # (rain: marks of a letter's size on the commonest colour)
    half[50:100, 70:240] = 250
    half = write(half, 80, 58, "2 weeks later", 24, INK)
    check(one_box(half, [40, 40, 500, 250]) == [{}, {}], "a box over half a panel with a caption in it: its commonest colour is no balloon, the erase as it always was")
    black = write(np.zeros((420, 560, 3), np.uint8), 60, 60, "EVENT -", 90, "white")
    check(one_box(black, [40, 100, 520, 380]) == [{}, {}], "a box that cuts through its letters on black: the erase as it always was, none is left for a drawing")
    leaves = np.zeros((420, 560, 3), np.uint8) + np.array([53, 118, 119], np.uint8)
    for x in range(120, 420, 30):
        leaves[180 + x % 7 * 8:192 + x % 7 * 8, x:x + 12] = (90, 155, 160)
    check(one_box(leaves, [40, 40, 520, 380]) == [{}, {}], "faint marks on a dark ground are a drawing's, no letters")
    # a small line and under it a word in letters twice as large at the lower edge of the finder's box, in a white balloon that opens into the white between
    # the panels: the ground under the box ended above the word, the second erase took the small line only, and the word stood under the new ones
    # (the report, which measured the same letters, found nothing left)
    def two_sizes(words, big, bold, up=0):
        page = np.zeros((420, 560, 3), np.uint8) + np.array([150, 160, 130], np.uint8)
        page[(xx + yy) % 23 < 3] = (120, 128, 100)
        page[(((xx - 280) / 250) ** 2 + ((yy - 160) / 92) ** 2 <= 1) | (yy < 90)] = 253
        put = Image.fromarray(write(page, 150, 120, "...bottle of", 24, INK))
        ImageDraw.Draw(put).text((110, 146), words, font=ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), big),
                                 fill=INK, stroke_width=bold, stroke_fill=INK)
        put = np.array(put)
        x0, y0, x1, y1 = bbox_of((put != page).any(axis=2))
        b, tl = [x0 + 20, y0 - 19, x1 - 20, y1 - 2], np.zeros(page.shape[:2], np.int32)
        tl[b[1]:b[3], b[0]:b[2]] = tl[y1 - big:y1 + 9, x0 - 6:x1 + 8] = 1
        block = {"id": 1, "bbox": b, "bubble": None, "kind": "text", "lines": [b], "src": "...bottle of " + words}
        return put, page, {"w": 560, "h": 1700, "blocks": [block], "bubbles": [], "units": [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": b}]}, tl, np.zeros(tl.shape, np.int32)
    for words, big, bold in (("MOONLIGHT!", 44, 2), ("MOONLIGHT!", 40, 2), ("OH NO", 60, 3), ("NOOO", 60, 3)):
        n, again, fault, before, _ = erased_boxes(two_sizes(words, big, bold), lambda c, k: np.where(k[..., None], np.uint8(253), c))
        check(n == 0 and not fault and before, f"a small line and {words} in letters twice as large, at the box's edge: both go ({n} px left, report {fault or 'without a fault'}, before {before})")
    # (a dark balloon's white outline is in the letters' colour, too, and drawn by hand it has gaps: its pieces are no larger word)
    ring, turn = np.hypot((xx - 195) / 135, (yy - 155) / 75), np.degrees(np.arctan2((yy - 155) / 75, (xx - 195) / 135))
    for parts, start in ((3, 17), (5, 0), (8, 0)):
        s = scene(night, [("oval", (60, 80, 330, 230), (20, 22, 40), (245, 245, 245), "WHO IS\nTHERE?", True, None)], 10)
        for p in s[:2]:
            p[((turn + start) % (360 / parts) < 9) & (ring > 0.88) & (ring < 1.1) & (p.sum(axis=2) > 200)] = (22, 25, 46)
        n, again, fault, _, _ = erased_boxes(s)
        check(n == 0 and not fault, f"a dark balloon at night, its white outline in {parts} pieces: only the words go ({n} px not as they should be; report {fault or 'without a fault'})")


# ---- letters of an old title stay under the new one, marks the eraser model invents, a see-through balloon painted away
def lettered(im, words, x, y, size, fill=INK, glow=0.0, **more):
    """`words` on the picture with soft edges (drawn three times as large), `glow` = the share of a faint wide one round them -> picture, where they stand"""
    H, W = im.shape[:2]
    m = Image.new("L", (W * 3, H * 3))
    font = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "ComicNeue-Bold.ttf"), size * 3)
    ImageDraw.Draw(m).text((x * 3, y * 3), words, font=font, fill=255, **more)
    a = np.asarray(m.resize((W, H), Image.LANCZOS), np.float32) / 255
    on = a > 0.1
    a = np.maximum(a, glow * cv2.GaussianBlur(on.astype(np.float32), (0, 0), 4))[..., None]
    return (im * (1 - a) + np.array(fill, np.float32) * a + 0.5).astype(np.uint8), on


def boxes_erased(im, boxes, inb=None, read=None, report=False):
    """one piece for each of `boxes`, its text mask the whole box; `inb`: the balloon's map they stand in; `read`: the words the reader read there.
    The eraser model's place: cv2.inpaint. `report`: with the erase report's faults"""
    H, W = im.shape[:2]
    tl, bl = np.zeros((H, W), np.int32), np.zeros((H, W), np.int32)
    for i, b in enumerate(boxes):
        part = tl[b[1]:b[3], b[0]:b[2]]
        part[part == 0] = i + 1
    if inb is not None:
        bl[inb] = 1
    blocks = [{"id": i + 1, "bbox": b, "bubble": None if inb is None else 0, "kind": "text", "lines": [b], **({"src": read[i]} if read else {})} for i, b in enumerate(boxes)]
    lay = {"w": W, "h": H, "src": "en", "blocks": blocks, "bubbles": [] if inb is None else [{"bbox": boxes[0], "score": 0.9}],
           "units": [{"id": b["id"], "blocks": [b["id"]], "bubble": b["bubble"], "kind": "text", "bbox": b["bbox"]} for b in blocks]}
    out = ip.erase_picture(im, lay, tl, bl, ip.dilate(tl > 0, 2), [b["id"] for b in blocks], lambda c, k: cv2.inpaint(c, k.astype(np.uint8), 5, cv2.INPAINT_TELEA))[0]
    if report:
        return out, [[e.get("fault") for e in ip.measure(lay, tl, bl, lay["units"], np.zeros(tl.shape, bool), im, p).values()] for p in (out, im)]
    return out


def round_(m, by=4):
    b = bbox_of(m)
    return [int(b[0]) - by, int(b[1]) - by, int(b[2]) + by, int(b[3]) + by]


yy, xx = np.mgrid[:420, :560]
PATCH, PAPER_ = np.array([236, 230, 210], np.uint8), np.array([250, 246, 238], np.uint8)
art = cv2.resize(np.random.default_rng(3).integers(40, 200, (30, 40, 3)).astype(np.uint8), (560, 420), interpolation=cv2.INTER_CUBIC)
top = round_(lettered(art, "LONGEST NIGHT", 24, 72, 58)[1])
for name, x0, y0 in (("under two letters", 245, 172), ("under its last word", 225, 172)):
    bare = art.copy()   # (a title on a light patch; a stain in the patch under the lower line's end)
    bare[top[1] - 1:206, :top[2] + 9] = PATCH
    bare[y0:201, x0:291] = PATCH - 17
    im, first = lettered(bare, "LONGEST NIGHT", 24, 72, 58)
    im, second = lettered(im, "of the light", 60, 150, 40)
    out = boxes_erased(im, [round_(first), round_(second)])
    left = ((np.abs(im.astype(int) - bare).sum(axis=2) > 200) & (np.abs(out.astype(int) - im).sum(axis=2) < 30)).sum()
    check(left == 0, f"the lower line of a title on the patch that is the first line's ground, a stain {name}: no letter stays ({left} px of the old letters)")

paper = np.zeros((420, 560, 3), np.uint8) + PAPER_
im, on = lettered(paper, "WHERE IS HE", 60, 120, 60, (150, 60, 40), glow=0.12)
b, tm = round_(on), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
got = ip.letters_on_paper(im, b, tm, None)
ghost = None if got is None else int(np.abs(got[1].astype(int) - PAPER_).sum())
check(ghost is not None and ghost < 12, f"letters with a faint glow are filled with the paper's colour, not with their glow's ({ghost} off)")

region = (abs(xx - 250) < 130) & (abs(yy - 200) < 40)
drawn = paper.copy()
drawn[(yy > 214) & (yy < 218)] = (60, 60, 60)      # (a drawn line that runs through where the letters stood ...
drawn[(xx > 299) & (xx < 303)] = (225, 220, 210)   # ... and a pale one)
made = drawn.copy()
cv2.line(made, (180, 175), (215, 190), (40, 40, 40), 4)
cv2.circle(made, (260, 185), 5, (90, 60, 50), -1)
invented = getattr(ip, "invented_ink", lambda out, todo: None)
out = made.copy()
invented(out, region)
check(off(out, drawn) == 0 and (out[~region] == made[~region]).all(), f"marks the eraser model drew on plain paper go, the drawn lines that run on stay ({off(out, drawn)} px)")
made = art.copy()
cv2.line(made, (180, 175), (215, 190), (0, 0, 0), 4)
out = made.copy()
invented(out, region)
check((out == made).all(), "... on a painting nobody can tell: it stays as the model painted it")

oval = ((xx - 280) / 200) ** 2 + ((yy - 200) / 110) ** 2 <= 1
scene_ = np.zeros((420, 560, 3), np.uint8) + np.array([30, 110, 80], np.uint8)
scene_[(xx - 160) ** 2 + (yy - 300) ** 2 < 170 ** 2] = (250, 235, 170)
scene_[(xx - 100) ** 2 + (yy - 110) ** 2 < 70 ** 2] = (60, 30, 90)
for share in (0.6, 0.85):
    bare = scene_.copy()
    bare[oval] = (share * np.array([225, 250, 225]) + (1 - share) * scene_[oval]).astype(np.uint8)
    im, _ = lettered(bare, "TOO LITTLE SALT", 160, 180, 30)
    n = off(boxes_erased(im, [[78, 88, 482, 312]], oval), bare)
    check(n < 300, f"a balloon the painting shows through ({share:.0%} paper), the mask a box over it: the words go, the balloon and the painting stay ({n} px)")

bare = np.zeros((420, 560, 3), np.uint8) + np.array([250, 236, 226], np.uint8)
hair = (xx - 430) ** 2 + (yy - 260) ** 2 < 120 ** 2
bare[hair] = (20, 18, 24)
inb = ((xx - 220) / 177) ** 2 + ((yy - 180) / 87) ** 2 <= 1
bare[((xx - 220) / 182) ** 2 + ((yy - 180) / 92) ** 2 <= 1] = INK
bare[inb] = 255
im, _ = lettered(bare, "he must play guitar", 230, 205, 26, (255, 255, 255), stroke_width=12)
im, on = lettered(im, "he must play guitar", 230, 205, 26)
b, tm = round_(on), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
got = getattr(ip, "single_letters", lambda *a: None)(im, tm, inb, 2)
past = on & ~ip.dilate(inb, 6)
check(got is not None and (got & past).sum() >= 0.95 * past.sum() > 0 and (got & hair & ~ip.dilate(on, 6)).sum() == 0,
      f"letters that run on over the outline and dark hair: they are found, the hair is none of them ({None if got is None else (int((got & past).sum()), int(past.sum()), int((got & hair & ~ip.dilate(on, 6)).sum()))})")

# (a white balloon drawn without an outline: the ends of its lines stand on its edge, or a little past it, on the art)
inb = ((xx - 250) / 150) ** 2 + ((yy - 200) / 80) ** 2 <= 1
for name, tint in (("pale", (214, 208, 190)), ("pink", (205, 170, 150)), ("green", (120, 150, 110))):
    bare = np.clip(np.array(tint) + np.random.default_rng(5).normal(0, 5, (420, 560, 1)), 0, 255).astype(np.uint8)
    bare[inb] = 255
    left = []
    for x in (246, 250, 254, 258, 262):
        im, on = lettered(bare, "here is my", x, 170, 32)
        im, more = lettered(im, "own potion", x - 10, 208, 32)
        out = boxes_erased(im, [round_(on | more, 5)], inb)
        left.append(int((out.astype(int).sum(axis=2) < 260).sum()))
    check(max(left) <= 4, f"a white balloon without an outline on {name} art, the ends of the lines on its edge: no end of a letter stays (px left {left})")
rests, none = getattr(ip, "rests_of_letters", None), np.zeros((420, 560), bool)
im, on = lettered(bare, "own potion", 240, 190, 32)
b, tm = round_(on, 5), none.copy()
tm[b[1]:b[3], b[0]:b[2]] = True
lined, half = im.copy(), bare.copy()
cv2.line(lined, (320, b[3] - 4), (500, b[3] - 4), INK, 3)   # (a drawn line that runs on past the box)
half[:, 340:] = lined[:, 340:]
half[on] = bare[on]
end = bare.copy()
end[:, b[2] - 9:] = im[:, b[2] - 9:]   # (the end of the last letter)
smear = bare.copy()
smear[tm & (xx > b[2] - 9)] = (34, 32, 36)   # (the eraser's own dark smear there, painted, near the ink's colour)
dots, worn, wide = im.copy(), bare.copy(), tm.copy()   # (dots of the drawing under the balloon, a rough mask over them, half of each painted over)
for x in range(200, 300, 16):
    dots[292:300, x:x + 8] = worn[292:300, x:x + 8] = INK
    worn[292:297, x:x + 8] = bare[292:297, x:x + 8]
wide[284:306, 190:310] = True
for name, src, pic, kept, want in (("the end of the last letter", im, end, none, True), ("... of text that is kept", im, end, on, False), ("a line that was not erased", im, im, none, False),
                                   ("a drawn line that runs on past the box", lined, half, none, False), ("a dark smear painted over the end", im, smear, none, False),
                                   ("dots of the drawing beside the balloon", dots, worn, none, False)):
    out = pic.copy()
    px = rests(src, out, wide if src is dots else tm, inb, kept) if rests else -1
    check((px > 0 and off(out, bare) < 0.2 * off(pic, bare)) if want else px == 0 and (out == pic).all(), f"the look at the finished erase for ends of letters: {name}: {'goes' if want else 'nothing painted'} ({px} px)")

# ---- words on a drawing: the letters go, never a face; the end of a line that the box cuts off goes with it
heads = np.zeros((420, 560, 3), np.uint8) + np.array([255, 170, 210], np.uint8)
BROWN = (90, 40, 25)
for cx, cy, rx, ry in ((180, 230, 95, 110), (375, 220, 105, 125)):
    for grow, c in ((0, BROWN), (-6, (255, 255, 255))):
        cv2.ellipse(heads, (cx, cy), (rx + grow, ry + grow), 0, 0, 360, c, -1)
    cv2.ellipse(heads, (cx, cy + 45), (38, 34), 0, 0, 360, BROWN, -1)
    cv2.ellipse(heads, (cx, cy + 45), (33, 29), 0, 0, 360, (230, 100, 110), -1)
    cv2.line(heads, (cx - 30, cy - 60), (cx + 45, cy - 82), BROWN, 3)
im, _ = lettered(heads, "EXTRA", 125, 188, 36, (0, 0, 0))
im, _ = lettered(im, "EXTRA", 318, 170, 42, (0, 0, 0))
two = [[95, 130, 300, 300], [262, 110, 470, 300]]
out, (well, none) = boxes_erased(im, two, read=["EXTRA", "EXTRA"], report=True)
n = off(out, heads)
check(n < 150, f"words on two heads, each under a box as large as the head: the words go, the faces stay ({n} px)")
check(well == [None, None] and all(none), f"... and the report measures them by their letters: no fault, and one where they were left ({well}, {none})")

sky = np.zeros((420, 560, 3), np.uint8) + np.array([255, 170, 210], np.uint8)
cv2.ellipse(sky, (420, 210), (120, 60), 20, 0, 360, BROWN, -1)
cv2.ellipse(sky, (420, 210), (116, 56), 20, 0, 360, (255, 255, 255), -1)
cv2.line(sky, (0, 120), (559, 170), BROWN, 4)
im, wide = lettered(sky, "I LOVE YOU SIR!", 60, 185, 40, (255, 255, 255), stroke_width=15)
im, on = lettered(im, "I LOVE YOU SIR!", 60, 185, 40, (0, 0, 0))
b = round_(on, 14)
out = boxes_erased(im, [b], read=["I LOVE YOU SIR!"])
far = ~ip.dilate(wide, 8)
n, dark = int((np.abs(out.astype(int) - sky).sum(axis=2) > 60)[far].sum()), int((out[on].astype(int).sum(axis=1) < 200).sum())
check(n < 60 and dark <= 0.02 * on.sum(), f"dark words in a light edge over a drawn arm and a line: they go, the drawing round them stays ({n} px of it, {dark} dark px left)")

text_letters = getattr(ip, "text_letters", None)
hair, crowd = (np.zeros((420, 560, 3), np.uint8) + np.array([250, 224, 200], np.uint8) for _ in range(2))
for i, w in enumerate((4, 5, 4, 17, 5)):
    cv2.ellipse(hair, (125 + 64 * i, 200), (22, 30), 10 * i, 100, 330, (25, 18, 16), w, cv2.LINE_AA)
for i in range(4):
    cv2.ellipse(crowd, (135 + 80 * i, 190), (27, 38), 10 * i, 100, 330, (25, 18, 16), 8, cv2.LINE_AA)
for i in range(20):
    x, y = 122 + 80 * (i % 4) + 14 * (i // 4 % 2), 172 + 13 * (i // 8)
    cv2.line(crowd, (x, y), (x + 5, y + 2), (25, 18, 16), 3, cv2.LINE_AA)
for name, pic, words, text in (("locks of hair, one of them wide", (hair, hair.mean(axis=2) < 200), "HELLO", "hair"),
                               ("a few long lines and a crowd of short ones", (crowd, crowd.mean(axis=2) < 200), "OHIO", "hair"),
                               ("light words in a dark edge", lettered(lettered(art, "GOOD BYE", 90, 170, 54, (0, 0, 0), stroke_width=12)[0], "GOOD BYE", 90, 170, 54, (255, 255, 255)), "GOOD BYE", "light"),
                               ("light words in a thin grey edge on a blue shirt", lettered(lettered(np.zeros((420, 560, 3), np.uint8) + np.array([140, 170, 225], np.uint8), "GOOD BYE", 90, 170, 54, (70, 74, 84), stroke_width=9)[0], "GOOD BYE", 90, 170, 54, (245, 245, 245)), "GOOD BYE", "light"),
                               ("words of which every second one is thin and faint", lettered(lettered(np.zeros((420, 560, 3), np.uint8) + np.uint8(250), "MAIL TO", 60, 170, 40, (20, 20, 20))[0], "MY HOUSE", 240, 170, 40, (112, 112, 112)), "MAIL TO", "left"),
                               ("a drawing without the words that were read", (heads, None), "SEVENTEEN LETTERS HERE", "none")):
    tm = np.zeros((420, 560), bool)
    b = [56, round_(pic[1])[1], round_(pic[1])[2], round_(pic[1])[3]] if text == "left" else round_(pic[1]) if pic[1] is not None else two[0]
    tm[b[1]:b[3], b[0]:b[2]] = True
    got = text_letters(pic[0], tm, words) if text_letters else 0
    check(got is None, f"{name}: not sure, so the erase stays as it was")

ground = np.zeros((420, 560, 3), np.uint8) + np.array([250, 214, 190], np.uint8)
cv2.line(ground, (150, 20), (170, 400), (120, 80, 60), 2)
im, on = lettered(ground, "SIZE: 172 cm. 163 cm.", 60, 180, 40, (16, 16, 16))
b, tm = round_(on), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
got = text_letters(im, tm, "SIZE: 172 cm. 163 cm.") if text_letters else None
left = on[got[0]] & (im[got[0]].mean(axis=2) < 100) & ~got[2] if got else on
check(got is not None and not left.any(), f"a colon and full stops go with the letters they stand between ({int(left.sum())} px left)")
im[196:200, 482:486] = 16   # (a dot of the drawing, off the letters)
tm[b[1]:b[3], b[0]:500] = True
got = text_letters(im, tm, "SIZE: 172 cm. 163 cm.") if text_letters else None
check(got is not None and not got[1][196 - got[0][0].start, 482 - got[0][1].start], "... a dot farther off is the drawing's")
# (small print: the dots of i, j and the umlauts are a few px each, no letters by their size; they stayed on the page, all of them. The reader takes ü for û)
dotted = "ihr übt sie für mich,\njede Reise ist kühn."
for read, size in ((dotted, 20), (dotted.replace("ü", "û"), 22), (dotted, 26)):
    im, on = lettered(ground, dotted, 200, 180, size, (16, 16, 16))
    b, tm = round_(on), np.zeros((420, 560), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    got = text_letters(im, tm, read) if text_letters else None
    left = on[got[0]] & (im[got[0]].mean(axis=2) < 150) & ~got[2] if got else on
    check(got is not None and not left.any(), f"small letters ({size}) on a drawing go with their dots and accents ({int(left.sum())} px left)")
# (a name in a white edge, a panel's frame above it and thin lines of the drawing behind: with its dots found, too, nothing but letters stood in its box, so the whole box went)
sheet = np.zeros((420, 560, 3), np.uint8) + np.array([222, 203, 186], np.uint8)
for x, c in ((130, (199, 76, 110)), (245, (170, 200, 90)), (330, (150, 90, 170)), (420, (199, 76, 110))):
    cv2.line(sheet, (x, 100), (x + 90, 300), c, 2, cv2.LINE_AA)
b = round_(lettered(sheet, "eine Idee in Lila", 200, 180, 22)[1], 1)
sheet[b[1] - 11:b[1] - 5] = 16
im, on = lettered(lettered(sheet, "eine Idee in Lila", 200, 180, 22, (255, 255, 255), stroke_width=3)[0], "eine Idee in Lila", 200, 180, 22, (16, 16, 16))
moved = np.abs(boxes_erased(im, [b], read=["eine Idee in Lila"]).astype(int) - im).sum(axis=2)
n, left = int(((moved > 60) & ~ip.dilate(on, 8)).sum()), int((on & (im.mean(axis=2) < 150) & (moved < 60)).sum())
check(n == 0 and left == 0, f"a name in a white edge over thin lines: it goes whole, by its letters, the lines stay ({n} px of them changed, {left} px of the name left)")
# (the two lines read as two texts, on a white balloon without an outline that has no place on the map, a hand beside it. Where their boxes lie
# over each other the map has the upper one: the dots of the lower one's letters were neither's. And a line done by its paper took the other's
# letters beside it for done: their feet stayed)
lines = dotted.split("\n")
for size, rx, ry, read, name in ((26, 224, 87, lines, "both by their letters"), (26, 224, 87, [lines[0], "je"], "the lower one, read wrong, by its box"), (22, 128, 52, lines, "the upper one by its paper")):
    sheet = np.zeros((420, 560, 3), np.uint8) + np.array([120, 84, 60], np.uint8)
    b = round_(lettered(sheet, dotted, 200, 180, size)[1])
    cv2.ellipse(sheet, ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2), (rx, ry), 0, 0, 360, (253, 253, 253), -1)
    cv2.ellipse(sheet, (b[2] + 10, b[3] + 14), (42, 30), 20, 0, 360, (250, 214, 190), -1)
    im, on = lettered(sheet, dotted, 200, 180, size, (16, 16, 16))
    y = int((np.flatnonzero(~on[b[1] + 8:b[3] - 8].any(axis=1)) + b[1] + 8).max())
    out = boxes_erased(im, [[b[0] - 4, b[1] - 6, b[2] + 4, y + 7], [b[0] - 4, y - 1, b[2] + 4, b[3] + 6]], read=read)
    left = on & (im.mean(axis=2) < 150) & (np.abs(out.astype(int) - im).sum(axis=2) < 60)
    check(not left.any(), f"two lines whose boxes lie over each other, {name}: no dot and no foot of a letter stays ({int(left.sum())} px left)")
said = "...our third comes\nfrom the far land\n...and he calls..."   # (they stayed beside the new words, too: a sign had to stand behind a letter)
for size in (20, 26):
    im, on = lettered(ground, said, 200, 180, size, (16, 16, 16))
    b, tm = round_(on), np.zeros((420, 560), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    got = text_letters(im, tm, said) if text_letters else None
    left = on[got[0]] & (im[got[0]].mean(axis=2) < 150) & ~got[2] if got else on
    check(got is not None and not left.any(), f"the dots of ... before a line's first letter and behind its last go with it ({size}: {int(left.sum())} px left)")
im[b[3] - 11:b[3] - 9, b[0] - 15:b[0] - 13] = 16   # (a dot of the drawing on that line, farther off)
tm[b[1]:b[3], b[0] - 20:b[2]] = True
got = text_letters(im, tm, said) if text_letters else None
check(got is not None and not got[1][:, :max(0, b[0] - 12 - got[0][1].start)].any(), "... a dot farther before them is the drawing's")
words = "wer sucht am Morgen\nden lohnt es mit Ruhm"   # (one i; a row of small marks of the drawing over the lower line)
im, on = lettered(ground, words, 200, 180, 22, (16, 16, 16), spacing=8)
b, tm = round_(on), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
alone, rows = text_letters(im, tm, words) if text_letters else None, np.flatnonzero(~on[b[1] + 8:b[3] - 8].any(axis=1)) + b[1] + 8
y, dots = int(rows.max()) - 2, np.zeros((420, 560), bool)
for x in range(b[0] + 6, b[2] - 6, 8):
    dots[y:y + 2, x:x + 2] = True
im[dots] = 16
got = text_letters(im, tm, words) if text_letters else None
check(alone is not None and got is not None and (got[1] & dots[got[0]]).sum() <= 4, "... a row of marks over letters that have none is the drawing's (but one within the g)")
# (apostrophes and quotes stand higher than a small letter, or longer than its dot; of "......" three dots went)
for said in ("It's Tom's shop,\nso it isn't Ann's", "\u201cCome over here\nright now\u201d he said", "\u201c...and then he\nran back home\u201d", "......and then he\nran back home", "\u2026\u2026and then he\nran back home"):
    for size in (20, 26):
        im, on = lettered(ground, said, 200, 180, size, (16, 16, 16))
        b, tm = round_(on), np.zeros((420, 560), bool)
        tm[b[1]:b[3], b[0]:b[2]] = True
        got = text_letters(im, tm, said) if text_letters else None
        left = on[got[0]] & (im[got[0]].mean(axis=2) < 150) & ~got[2] if got else on
        check(got is not None and not left.any(), f"apostrophes, quotes and all the dots before a line go with the letters ({said[:9]!r}, {size}: {int(left.sum())} px left)")
said = "It's Tom's shop,\nso it isn't here"   # (all of them are among the letters already: small strokes of the drawing as high beside the last letter are no more of them)
im, on = lettered(ground, said, 200, 180, 26, (16, 16, 16))
b, tm, strokes = round_(on), np.zeros((420, 560), bool), np.zeros((420, 560), bool)
low = on[(b[1] + b[3]) // 2 + 6:]
x = int(np.flatnonzero(low.any(axis=0)).max())
y = (b[1] + b[3]) // 2 + 6 + int(np.flatnonzero(low[:, x - 5:x + 1].any(axis=1)).min()) - 5
for i in range(2):
    strokes[y:y + 3, x + 6 + 4 * i:x + 8 + 4 * i] = True
im[strokes] = 16
tm[b[1]:b[3], b[0]:max(b[2], x + 16)] = True
got = text_letters(im, tm, said) if text_letters else None
check(got is not None and not (got[1] & strokes[got[0]]).any(), "... small strokes beside the words, as high as an apostrophe, are the drawing's")

for name, ground, edge in (("in a white outline on a dark wall", np.array([70, 60, 90], np.uint8), 21), ("in a thin white outline on a hand", np.array([253, 208, 187], np.uint8), 6),
                           ("without one on a white face", np.array([253, 253, 253], np.uint8), 0)):
    bare = np.zeros((420, 560, 3), np.uint8) + ground
    im = lettered(bare, "COME HOME", 90, 170, 54, (255, 255, 255), stroke_width=edge)[0] if edge else bare   # (three times as large: 7 and 2 px)
    im, on = lettered(im, "COME HOME", 90, 170, 54, (12, 12, 12))
    b, tm = round_(on, 14), np.zeros((420, 560), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    got = text_letters(im, tm, "COME HOME") if text_letters else None
    rest = (np.abs(im.astype(int) - bare).sum(axis=2) > 24)[got[0]] & ~got[2] if got else on
    wide = got is None or not edge and (got[2] & ~ip.dilate(got[1], 4)).any()
    check(not rest.any() and not wide, f"words {name}: all of them goes, soft edge and all, and nothing more ({int(rest.sum())} px left)")

burst = np.zeros((420, 560, 3), np.uint8) + np.array([255, 170, 210], np.uint8)
cv2.ellipse(burst, (280, 200), (250, 110), 0, 0, 360, (255, 255, 255), -1)
for k in range(150):
    c, d = np.cos(k * np.pi / 75), np.sin(k * np.pi / 75)
    cv2.line(burst, (int(280 + 232 * c), int(200 + 94 * d)), (int(280 + 258 * c), int(200 + 116 * d)), (0, 0, 0), 2)
im, one = lettered(burst, "AND THERE ARE MANY OF", 74, 165, 32, (0, 0, 0))
im, other = lettered(im, "THEM RUNNING BEHIND ME", 74, 205, 32, (0, 0, 0))
b = round_(one | other)
cut = [b[0], b[1], int(np.nonzero(one.any(axis=0))[0].max()) - 34, b[3]]
out = boxes_erased(im, [cut], read=["AND THERE ARE MANY THEM RUNNING BEHIND"])
n = off(out, burst)
check(n < 60, f"a box that ends before the last word of two lines in a jagged balloon: the whole lines go, the jags stay ({n} px)")
im2, apart = lettered(im, "X", 454, 185, 32, (0, 0, 0))
line_ends = getattr(ip, "line_ends", None)
ends = line_ends(im2, np.array([255, 255, 255]), ip.dilate((one | other) & (np.arange(560) < cut[2]), 2), cut, ip.dilate(apart, 2)) if line_ends else None
check(ends is not None and not (ends & apart).any(), "... another piece's letters beside them stay")

# (letters that touch a drawn line, or lie on a dark part of the drawing, are one mark with it: they stood on the page beside the new text)
skin = np.zeros((420, 560, 3), np.uint8) + np.array([236, 206, 170], np.uint8)
line_, coat = skin.copy(), skin.copy()
cv2.line(line_, (150, 100), (190, 330), (74, 52, 44), 4, cv2.LINE_AA)
cv2.ellipse(coat, (210, 250), (26, 90), 0, 0, 360, (74, 52, 44), -1, cv2.LINE_AA)
for words, face in (("WAIT FOR ME OVER HERE", "ComicNeue-Bold.ttf"), ("그날은 하루 종일 비가 왔다", "NanumGothic-Bold.ttf")):
    pil = Image.new("L", (560, 420), 0)
    ImageDraw.Draw(pil).text((40, 180), words, font=ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", face), 34), fill=255)
    a = np.asarray(pil, np.float32)[..., None] / 255
    on, b, tm = a[..., 0] > 0.5, round_(a[..., 0] > 0.5), np.zeros((420, 560), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    for name, ground in (("a drawn line runs through", line_), ("lie on a dark coat in part", coat)):
        im = (ground * (1 - a) + np.array([10, 10, 12]) * a + 0.5).astype(np.uint8)
        got = text_letters(im, tm, words) if text_letters else None
        left = int((on[got[0]] & ~got[2]).sum()) if got else 0
        check(text_letters and left <= 0.02 * on.sum(), f"words that {name} ({face[:5]}): every letter goes, or not sure ({'not sure' if got is None else left} px left of {int(on.sum())})")

# (... but a line of the drawing in the very ink of the words, a balloon's outline or a lock of hair beside them, is none of them)
def in_one_ink(words, face, size, draw, room, ink=(96, 52, 32)):
    pil, art = Image.new("L", (560, 420), 0), np.zeros((420, 560), np.uint8)
    ImageDraw.Draw(pil).multiline_text((120, 150), words, font=ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", face), size), fill=255, align="center", spacing=6)
    on = np.asarray(pil) > 127
    b = round_(on)
    draw(art, b)
    a = np.maximum(np.asarray(pil), art).astype(np.float32)[..., None] / 255
    im, tm = (255 * (1 - a) + np.array(ink) * a + 0.5).astype(np.uint8), np.zeros((420, 560), bool)
    tm[max(0, b[1] - room):b[3] + room, max(0, b[0] - room):b[2] + room] = True
    got, go = text_letters(im, tm, words.replace("\n", " ")) if text_letters else None, np.zeros((420, 560), bool)
    if got:
        go[got[0]] = got[2]
    return got is not None, int((on & ~go).sum()), int((go & (art > 127) & ~ip.dilate(on, 5)).sum()), int(on.sum())


def outline(art, b):
    cv2.ellipse(art, ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2), (int(0.6 * (b[2] - b[0])) + 20, int(0.6 * (b[3] - b[1])) + 20), 0, 0, 360, 255, 4, cv2.LINE_AA)


def hair(art, b):
    for k in range(4):
        cv2.polylines(art, [np.int32([(b[2] + 20 + 16 * k + 14 * np.sin(q / 14 + k), b[1] - 60 + 3 * q) for q in range(70)])], False, 255, 4, cv2.LINE_AA)


for name, draw, room in (("the outline of a balloon round them", outline, 20), ("a lock of hair beside them", hair, 40)):
    sure, left, took, ink = in_one_ink("여기서 뭐\n하는 거야?", "NanumGothic-Bold.ttf", 40, draw, room)
    check(sure and left <= 0.02 * ink and took <= 20, f"words in the ink of the drawing: {name} stays, they go ({sure}, {left} px of {ink} left, {took} px of the drawing taken)")
sure, left, took, ink = in_one_ink("そんなこと\n言ってない！", "GenEiAntiqueNv6-M.ttf", 34, lambda art, b: None, 6)
check(sure and left <= 0.005 * ink, f"the flat top of a character goes with it ({sure}, {left} px of {ink} left)")

def paler(art, b):   # (the outline of a balloon a little lighter than the letters, but for a few places: each lies there like a letter's stroke)
    at, ax = ((b[0] + b[2]) // 2, (b[1] + b[3]) // 2), (int(0.6 * (b[2] - b[0])) + 20, int(0.6 * (b[3] - b[1])) + 20)
    cv2.ellipse(art, at, ax, 0, 0, 360, 228, 5, cv2.LINE_AA)
    for q in range(10, 360, 40):
        cv2.ellipse(art, at, ax, 0, q, q + 9, 255, 5, cv2.LINE_AA)

sure, left, took, ink = in_one_ink("여기서 뭐\n하는 거야?", "NanumGothic-Bold.ttf", 40, paler, 30)
check(sure and left <= 0.02 * ink and took <= 20, f"the outline round them is a little lighter in places: it stays whole ({sure}, {left} px of {ink} left, {took} px of it taken)")
sure, left, took, ink = in_one_ink("여기 있기\n싫다니까", "NanumGothic-Regular.ttf", 34, lambda art, b: None, 20)
check(sure and left <= 0.005 * ink, f"a thin upright stroke of a syllable goes with it ({sure}, {left} px of {ink} left)")

# (a see-through balloon: letters on a face that shines through it. Dense letters stand in each other's ring, and that counted as dark ground: not
# sure, nothing erased, the old words stayed on the page. A strand of hair among others is one stroke: nothing changes for it)
through = np.zeros((420, 560, 3), np.uint8) + np.array([232, 240, 232], np.uint8)
cv2.ellipse(through, (250, 215), (69, 50), 0, 180, 360, (168, 176, 168), -1, cv2.LINE_AA)
cv2.ellipse(through, (250, 250), (70, 85), 0, 0, 360, (150, 158, 150), 3, cv2.LINE_AA)
for x in (225, 275):
    cv2.circle(through, (x, 255), 7, (150, 158, 150), -1, cv2.LINE_AA)
    cv2.line(through, (x - 200, 100), (x + 200, 330), (150, 158, 150), 2, cv2.LINE_AA)
for name, rows, face, down in (("two columns and a half of Chinese", ("你全身都濕透", "了！快進來，", "別感冒了。"), "ResourceHanRoundedTW-Bold.ttf", True),
                               ("two close lines of Chinese", ("你全身都湿透了！", "快进来，别感冒了。"), "ResourceHanRoundedCN-Bold.ttf", False)):
    pil = Image.new("L", (560, 420), 0)
    font = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", face), 32)
    for i, row in enumerate(rows):
        for k, c in enumerate(row if down else [row]):
            ImageDraw.Draw(pil).text((290 - 32 * i, 120 + 32 * k) if down else (130, 180 + 35 * i), c, font=font, fill=255)
    a = np.asarray(pil, np.float32)[..., None] / 255
    im, on = (through * (1 - a) + 17 * a + 0.5).astype(np.uint8), a[..., 0] > 0.1
    out, (well, _none) = boxes_erased(im, [round_(on)], read=["".join(rows)], report=True)
    dark, n = int((out[on].mean(axis=1) < 100).sum()), int((np.abs(out.astype(int) - through).sum(axis=2) > 60)[~ip.dilate(on, 4)].sum())
    check(dark <= 0.01 * on.sum() and n < 40 and well == [None], f"{name} over a face that shines through a balloon: the letters go, the face stays ({dark} dark px of {int(on.sum())} left, {n} px of the face, {well})")
# (a balloon tinted over a panel, with a face half under it: worker/see_through.py. The plain l of "still" was taken for a drawn line and stayed; the box
# went to the eraser model whole, and the pale face was gone; the balloon's paper was laid over eyes a letter touches; the app's map often gives
# the whole panel as the balloon, or none)
try:
    from transapp.worker import see_through
except ImportError:
    see_through = None


def panel(tint=(244, 255, 244), share=0.6, face=(300, 300), ground=(104, 128, 158), at=(270, 200), axes=(225, 125)):
    """-> (the panel with the balloon, no words yet; the balloon's map)"""
    a = np.zeros((420, 560, 3), np.uint8) + np.array(ground, np.uint8)
    for x in range(-200, 560, 70):
        cv2.line(a, (x, 0), (x + 200, 419), tuple(int(c * 0.75) for c in ground), 2, cv2.LINE_AA)
    cv2.ellipse(a, face, (88, 104), 0, 0, 360, (62, 44, 40), -1, cv2.LINE_AA)   # (hair, the face, eyes, a mouth)
    cv2.ellipse(a, (face[0], face[1] + 14), (68, 84), 0, 0, 360, (250, 222, 198), -1, cv2.LINE_AA)
    for x in (-26, 26):
        cv2.ellipse(a, (face[0] + x, face[1] - 14), (9, 13), 0, 0, 360, (30, 26, 30), -1, cv2.LINE_AA)
    cv2.ellipse(a, (face[0], face[1] + 40), (16, 7), 0, 0, 180, (150, 60, 60), 3, cv2.LINE_AA)
    m = np.zeros((420, 560), np.uint8)
    cv2.ellipse(m, at, axes, 0, 0, 360, 255, -1, cv2.LINE_AA)
    m = m[..., None].astype(np.float32) / 255 * share
    return (a * (1 - m) + np.array(tint, np.float32) * m + 0.5).astype(np.uint8), m[..., 0] > 0.5 * share


def said(ground, rows, face, size, x, y, down=False, fill=17, cut=0):
    """`rows` of words on `ground` -> picture, where the letters stand, the box round them (`cut`: so much too narrow at its left side)"""
    pil = Image.new("L", (560, 420), 0)
    font = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", face), size)
    for i, row in enumerate(rows):
        for k, c in enumerate(row if down else [row]):
            ImageDraw.Draw(pil).text((x - int(1.3 * size) * i, y + int(1.05 * size) * k) if down else (x, y + int(1.12 * size) * i), c, font=font, fill=255)
    a = np.asarray(pil, np.float32)[..., None] / 255
    b = round_(a[..., 0] > 0.1)
    return (ground * (1 - a) + fill * a + 0.5).astype(np.uint8), a[..., 0] > 0.1, [b[0] + cut, b[1], b[2], b[3]]


def left_and_lost(im, on, b, ground, inb, read):
    out, (well, _none) = boxes_erased(im, [b], inb=inb, read=[read], report=True)
    return int((out.mean(axis=2) < 110)[on & (ground.mean(axis=2) > 130)].sum()), int((np.abs(out.astype(int) - ground).sum(axis=2) > 60)[~ip.dilate(on, 4)].sum()), well


def box_mask(b):
    tm = np.zeros((420, 560), bool)
    tm[b[1]:b[3], b[0]:b[2]] = True
    return tm


tinted, own = panel()
whole = np.zeros((420, 560), bool)
whole[6:414, 6:554] = True
LINES = {"English, thin": (("All is still. I will", "tell Lily alone."), "BalsamiqSans-Regular.ttf", 30, 135, 185, False),
         "Spanish, thin": (("¡Espera! No entres", "solo. Voy contigo..."), "ComicNeue-Regular.ttf", 32, 135, 180, False),
         "Korean": (("혼자 들어가지 마.", "네, 나도 갈게..."), "NanumGothic-Regular.ttf", 32, 150, 180, False),
         "one line of Chinese": (("出去。今晚我不想见你。",), "LXGWMarkerGothic-Regular.ttf", 32, 95, 215, False),
         "columns of Japanese": (("誰かが灯", "台のドア", "を開けた"), "GenEiAntiqueNv6-M.ttf", 32, 310, 120, True)}
for name, (rows, face, size, x, y, down) in LINES.items():
    im, on, b = said(tinted, rows, face, size, x, y, down)
    for where, inb in (("no balloon known", None), ("in its balloon", own), ("the whole panel taken for its balloon", whole)):
        dark, n, well = left_and_lost(im, on, b, tinted, inb, " ".join(rows))
        check(dark <= 0.003 * on.sum() and n < 40 and well == [None],
              f"{name} in a see-through balloon, {where}: every letter goes, the face under it stays ({dark} px of {int(on.sum())} left, {n} px of the drawing, {well})")
im, on, b = said(tinted, ("Wait. Don't go in", "alone!"), "ComicNeue-Bold.ttf", 32, 135, 180, cut=7)
dark, n, well = left_and_lost(im, on, b, tinted, None, "Wait. Don't go in alone!")
check(dark <= 0.003 * on.sum() and n < 40, f"a wide W that the text's box cuts goes with its word ({dark} px left, {n} px of the drawing)")

# (which balloon is one: an outline, white paper, a scan's grain, a small coloured word in a framed box are none)
im, on, b = said(tinted, ("All is still. I will", "tell Lily alone."), "ComicNeue-Bold.ttf", 30, 135, 185)
tinted_ball = getattr(see_through, "balloon", lambda *_a: box_mask(b))
got = tinted_ball(im, box_mask(b), whole)
check(got is not None and (got & own).sum() >= 0.85 * (got | own).sum(), "the see-through balloon's own shape is found in the panel")
plain, inb = panel(tint=(255, 255, 255), share=1.0)
cv2.ellipse(plain, (270, 200), (225, 125), 0, 0, 360, (20, 20, 20), 4, cv2.LINE_AA)
im, on, b = said(plain, ("All is still. I will", "tell Lily alone."), "ComicNeue-Bold.ttf", 30, 135, 185)
check(tinted_ball(im, box_mask(b), inb) is None and tinted_ball(im, box_mask(b), whole) is None, "an ordinary white balloon with an outline is not see-through")
rough = np.clip(im.astype(int) - 24 + np.random.default_rng(5).normal(0, 9, im.shape), 0, 255).astype(np.uint8)
check(tinted_ball(rough, box_mask(b), inb) is None, "... nor is it on a grainy scan")
lined, inb = panel()
cv2.ellipse(lined, (270, 200), (225, 125), 0, 0, 360, (20, 20, 20), 5, cv2.LINE_AA)
im, on, b = said(lined, ("All is still. I will", "tell Lily alone."), "ComicNeue-Bold.ttf", 30, 135, 185)
check(tinted_ball(im, box_mask(b), inb) is None, "a tinted one with a drawn outline goes the ordinary way")
sheet_ = np.zeros((420, 560, 3), np.uint8) + np.array([228, 238, 250], np.uint8)
cv2.rectangle(sheet_, (60, 130), (500, 270), (43, 87, 151), 12)
cv2.rectangle(sheet_, (67, 137), (493, 263), (255, 255, 255), -1)
im, on, b = said(sheet_, ("Call this number", "at any time:"), "ComicNeue-Bold.ttf", 34, 90, 155)
cv2.putText(im, "1366", (330, 232), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (240, 190, 40), 4, cv2.LINE_AA)
b[2] = 440
check(tinted_ball(im, box_mask(b)) is None and not ip.not_sure_through(im, {"blocks": [{"id": 1, "kind": "text", "bbox": b, "src": "Call this number at any time: 1366"}]},
                                                                             box_mask(b).astype(np.int32), np.zeros((420, 560), np.int32), [1], {}),
      "a white box with a coloured number in it is not see-through, its line is lettered")

# (not sure of the letters: the line stays as drawn, whole; a person's own box is their word)
im, on, b = said(tinted, ("All is still. I will", "tell Lily alone."), "ComicNeue-Bold.ttf", 30, 135, 185)
for name, more, want in (("read in part", {}, True), ("a person's own box", {"hand": True}, None)):
    tl = box_mask(b).astype(np.int32)
    lay = {"w": 560, "h": 420, "src": "en", "bubbles": [{"bbox": [45, 75, 495, 325], "score": 0.9}],
           "blocks": [{"id": 1, "bbox": b, "bubble": 0, "kind": "text", "lines": [b], "src": "All", **more}],
           "units": [{"id": 1, "blocks": [1], "bubble": 0, "kind": "text", "bbox": b}]}
    e = ip.measure(lay, tl, own.astype(np.int32), lay["units"], np.zeros(tl.shape, bool), im, tinted)["1"]
    check(e.get("through") is want and e.get("fault") != "not_erased", f"words in a see-through balloon, {name}: {'the report says so' if want else 'nothing said'}, no fault that is none ({e})")
# (a look that fails: the page is erased as ever, an event names the error)
heard, emit_, was = [], ip.emit, getattr(see_through, "balloon", None)
if see_through:
    ip.emit, see_through.balloon = (lambda **k: heard.append(k)), (lambda *a, **k: 1 // 0)
try:
    out = boxes_erased(im, [b], inb=own, read=["All is still. I will tell Lily alone."])
finally:
    ip.emit = emit_
    if see_through:
        see_through.balloon = was
check(heard and all(h == {"through_error": "ZeroDivisionError"} for h in heard) and int((out.mean(axis=2) < 110)[on].sum()) <= 0.1 * on.sum(),
      f"the look for see-through balloons fails: the words are erased all the same, the error is named ({heard[:1]})")
# (... and what is no paler drawing: a word in grey beside the black ones, which would stay)
grey, on = lettered(skin, "NEVER SAY", 40, 180, 34, (16, 16, 16))
grey, more = lettered(grey, "NO MORE", round_(on)[2] + 8, 180, 34, (135, 128, 120))
b, tm = round_(on | more), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
check(text_letters and text_letters(grey, tm, "NEVER SAY") is None, "one word of them in grey: not sure, as before")
strands = np.zeros((420, 560, 3), np.uint8) + np.array([250, 224, 200], np.uint8)
for i in range(24):
    x, y = 120 + 15 * (i % 8), 110 + 37 * (i // 8)
    cv2.ellipse(strands, (x + 14, y + 15), (12, 16), 0, 100, 260, (20, 16, 16), 3, cv2.LINE_AA)
b, tm = round_(strands.mean(axis=2) < 200), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
check(text_letters and text_letters(strands, tm, "你全身都濕透了！快進來，別感冒了。") is None, "strands of hair as close as that: not sure, as before")

two_inks, on = lettered(skin, "NEVER SAY", 40, 180, 34, (16, 16, 16))
two_inks, red = lettered(two_inks, "NO", round_(on)[2] + 8, 180, 34, (200, 30, 40))
b, tm = round_(on | red), np.zeros((420, 560), bool)
tm[b[1]:b[3], b[0]:b[2]] = True
check(text_letters and text_letters(two_inks, tm, "NEVER SAY NO") is None, "one word of them in red: not sure (it stayed on the page)")

face = np.zeros((420, 560, 3), np.uint8) + np.uint8(255)
im, on = lettered(face, "COME WITH ME", 60, 180, 40, (16, 16, 16))
eye = np.zeros((420, 560), np.uint8)
b = round_(on)
cv2.ellipse(eye, (b[2] + 22, (b[1] + b[3]) // 2), (11, 15), 0, 0, 360, 1, -1)
im[eye > 0] = 16
cv2.circle(im, (b[2] + 25, (b[1] + b[3]) // 2 - 5), 3, (255, 255, 255), -1)
ends = line_ends(im, np.array([255, 255, 255]), ip.dilate(on, 2), b, np.zeros((420, 560), bool)) if line_ends else None
check(line_ends and (ends is None or not (ends & (eye > 0)).any()), "an eye beside words on a white face is no cut end of their line")

# a balloon cut in two halves (detect: "pair"): the box of the larger text fills its half, whose soft rim shows no paper; the other half does.
# No outline, and a white tail to the page's edge: the paper lies open. (Two real pages: the whole box went to the eraser model.)
yy, xx = np.mgrid[:420, :560]
art = np.stack([90 + 60 * np.sin(xx / 23) + yy / 9, 70 + 40 * np.cos(yy / 17), 120 + 50 * np.sin((xx + yy) / 31)], axis=2)
for tone, name in (((255, 255, 255), "white"), ((250, 236, 180), "yellow")):
    small, large = (np.zeros((420, 560), np.uint8) for _ in "ab")
    cv2.ellipse(small, (210, 90), (92, 52), 0, 0, 360, 255, -1, cv2.LINE_AA)
    cv2.ellipse(large, (290, 215), (150, 88), 0, 0, 360, 255, -1, cv2.LINE_AA)
    tail = np.zeros((420, 560), np.uint8)
    cv2.line(tail, (400, 240), (559, 330), 255, 14, cv2.LINE_AA)
    soft = np.maximum(np.maximum(small, large), tail)[..., None] / 255.0
    page = np.clip(art * (1 - soft) + np.array(tone) * soft, 0, 255).astype(np.uint8)
    bl = np.where(large > 127, 2, np.where(small > 127, 1, 0)).astype(np.uint8)
    pic, on1 = lettered(page, "WELL...", 160, 74, 30)
    boxes = [round_(on1, 3), [128, 122, 452, 308]]
    for i, words in enumerate(("NOW IT IS TIME", "TO SHOW THEM", "WHAT WE ARE")):
        pic, _on = lettered(pic, words, 172, 156 + 44 * i, 34)
    tl = np.zeros((420, 560), np.int32)
    for i, b in enumerate(boxes):
        tl[b[1]:b[3], b[0]:b[2]] = i + 1
    lay = {"w": 560, "h": 420, "src": "en", "units": [], "panels": [],
           "bubbles": [{"bbox": [118, 38, 303, 143], "score": 0.9, "pair": 1}, {"bbox": [140, 127, 441, 304], "score": 0.9, "pair": 0}],
           "blocks": [{"id": i + 1, "kind": "text", "bbox": b, "bubble": i, "src": "a", "vertical": False} for i, b in enumerate(boxes)]}
    out = ip.erase_picture(pic, lay, tl, bl, ip.dilate(tl > 0, 2), [1, 2], lambda c, k: np.zeros_like(c))[0]
    inside = ip.dilate(bl != 2, 3) == 0
    off = np.abs(out.astype(int) - np.array(tone)).sum(axis=2) > 40
    check((off & inside).sum() == 0, f"a half of a joined {name} balloon that its text fills: its paper, seen in the other half, fills it ({int((off & inside).sum())} px of {int(inside.sum())} not)")
two = [dict(b) for b in lay["bubbles"]]
grey = np.where((bl == 1)[..., None], np.uint8(120), pic)
out = ip.erase_picture(grey, dict(lay, bubbles=two), tl, bl, ip.dilate(tl > 0, 2), [1, 2], lambda c, k: np.zeros_like(c))[0]
check((np.abs(out[bl == 2].astype(int) - 120).sum(axis=1) < 30).mean() < 0.02, "... but not the paper of a half of another colour")

check.done()
