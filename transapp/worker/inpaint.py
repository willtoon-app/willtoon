# SPDX-License-Identifier: AGPL-3.0-only
"""inpaint: erase the source lettering -> clean/<page>.png. Plain balloons and plain paper get their own paper colour (exact,
no AI guessing); the rest (text on artwork, screentone, gradients) goes to LaMa (anime-manga-big-lama, TorchScript,
Sanster/IOPaint; MIT per mayocream/lama-manga), loaded only when some text is left after the paper fill."""
import os
import re
import unicodedata

import numpy as np
from PIL import Image

from .. import langs
from . import painted_label, see_through
from .common import (device, dilate, emit, job_options, keep_of, load_rgb, models_dir, pages_of, read_json,
                     save_picture, src_path,
                     trans_text, write_json)


def lama_file(mdir=None):
    return os.path.join(mdir or models_dir(), "lama", "anime-manga-big-lama.pt")


def _span(mask):
    """(ys, xs) in place of np.nonzero(mask) where only their min / max are used (a mask's extent): the rows and the
    columns that hold a pixel — the same min and max (and empty for an empty mask, so .min() raises as before), found
    with one pass over the page instead of a list of every pixel (⚡ measured: about 2 ms a call
    on a page, a thousand calls a project)."""
    rows = np.flatnonzero(mask.any(axis=1))
    if not len(rows):
        return rows, rows
    return rows, np.flatnonzero(mask[rows[0]:rows[-1] + 1].any(axis=0))


def keep_choices(job, page, first=False):
    """The page's lines by piece id, as its translation file has them: where the keep choices are (keep_of). `first`:
    none, whatever the file holds — the page's first erase runs with the keep defaults, as it did when it ran before
    the translation, also when that file is written while the erase runs (beside the translation: jobs._FirstErase).
    The mask and the report of one erase must see the same choices: a report that listed a piece the mask had kept
    would hide it from the erase after the translation (unerased)."""
    if first:
        return {}
    trans = read_json(os.path.join(job, "trans", page + ".json"), {}) or {}
    return {int(k): v for k, v in (trans.get("units") or {}).items()}


def erase_mask(job, page, lay, opts, first=False):
    """Pixels to erase: the glyph masks of the units that get a translation (sound effects only with the `sfx` option),
    slightly grown. `first`: keep_choices."""
    tlab = np.array(Image.open(os.path.join(job, "masks", page + "_text.png"))).astype(np.int32)
    tr = keep_choices(job, page, first)
    # (an added text box without letters has nothing to erase: its box alone would be searched for strokes)
    bare = {b["id"] for b in lay["blocks"] if b.get("hand") and not (tlab == b["id"]).any()}
    ids = []
    for u in lay["units"]:
        if keep_of(u, tr.get(u["id"]), opts):
            continue
        ids += [i for i in u["blocks"] if i not in bare]
    m = np.isin(tlab, ids) if ids else np.zeros(tlab.shape, bool)
    r = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))
    return dilate(m, r), ids


SIDE = 0.4           # box_sides: a row of the box's paper that fills this share of a side belongs to the box, not to its tail
UPRIGHT = 0.15       # box_sides: a box tilted by less than this (rise by run) is measured upright
BOX_FULL = 0.85      # box_body: the shape fills this share of the rectangle round it (letters on the line can cut two corners off it)
CORNER_PAPER = 0.3   # box_lines: at least this share of a corner letters cut off is the box's paper
CORNER_THIN = (0.3, 2.5)   # box_lines: such a corner under a third as wide as long is this wide at least and this long at most, in letters
                     # (measured on 106 drawn boxes: corners 0.4 wide and up to 2.0 long; a crooked box's line 0.2 wide, what lies past
                     # its line 3.0 long and more)
CORNER_ROUND = 0.35   # box_lines: ... and so far round it, in letters, the masks stay as they are
LINE_W = 6   # complete_glyphs: a drawn line (a frame, a balloon's outline) is at most about this thick (px)


def box_ground(im, tm, box):
    """The one even colour a text's box stands on: half of its mask `tm` and most of the mask's rim have it. -> the colour, or None (letter
    shapes, a drawing, two grounds of the same size)."""
    x0, y0, x1, y1 = (max(0, int(v)) for v in box)
    if not tm[y0:y1, x0:x1].size or tm[y0:y1, x0:x1].mean() < BOX_MASK:
        return None
    ys, xs = _span(tm)
    z = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    t, sub = tm[z], im[z]
    col = map_paper(sub, t)
    same = np.abs(sub.astype(np.int32) - col).sum(axis=2) < FLAT_NEAR
    rim = t & dilate(np.pad(~t, 1, constant_values=True), 2)[1:-1, 1:-1]
    return col if same[t].mean() >= 0.5 and same[rim].mean() >= 0.6 else None


def complete_glyphs(im, mask, lay, ids, kept=None, tlab=None, boxes=None, past=None, aside=None):
    """The layout model's glyph masks can miss strokes (a long "ー", a thick "!!"). Where the paper around an erased text
    block is plain, every ink blob in its box that touches the mask is erased too (blobs that don't touch it, such as a
    balloon outline or art lines, stay), and so does the outline of outlined lettering (outlined_ring). Returns the grown
    mask, for blocks outside balloons on plain paper (pixels, paper colour) to fill directly (for those, letters that
    reach past the box, a hand-lettered title whose last line the box cuts, go too: past_box), and the outlines found.
    `kept`: the text mask of blocks that stay (never erased). Outlined lettering off balloons (light letters in a dark
    outline found by outlined_ring; dark ones in a light outline on art, light_on_art) gets no paper fill: its "paper" is
    the art around it; its mask is cut down to the letters and their outline (outlined_letters) and goes to LaMa; so
    does, with `tlab` (the page's text labels), a sound effect over art cut down to its strokes (sfx_strokes). A block
    whose letters stand on a small plain box in the art (`boxes`: {block id: ground_box}) is no outlined lettering, and
    where that box is of another colour than the paper around it, it gets no paper fill either: the box is the
    letters' ground, not a stroke of theirs. A line the whole-page search found, off balloons on ground that is not
    plain, also gets the strokes of its letters past its mask (found_past); with a dict `past` they are put there too
    ({block id: pixels}: LaMa's, whichever way its letters go later). With a set `aside`: the blocks left to letters_on_ground. ->
    (grown mask, fills, outlines, {block id: the only pixels of its mask to erase})."""
    import cv2
    H, W = mask.shape
    r = max(3, int(0.006 * max(lay.get("w") or W, lay.get("h") or H)))
    near = dilate(mask, 2)
    grown = mask.copy()
    rings = np.zeros((H, W), bool)
    fills = []
    outl = {}
    for b in lay["blocks"]:
        if b["id"] not in ids:
            continue
        bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
        # letters on a ground box (a sign with its frame, a tag) are no outlined lettering: read as "a light fill closed
        # in by dark strokes", the sign's ground went to LaMa with its letters
        gb = boxes.get(b["id"]) if boxes else None
        tail = None
        if b.get("bubble") is None and gb is None:
            # outlined lettering on art: thin strokes the glyph mask missed (outlined_band)
            tail = outlined_band(im, mask, b["bbox"], bool(b.get("vertical")))
        # outlined lettering: its outline goes with the letters
        ring = outlined_ring(im, mask, b["bbox"]) if gb is None else None
        if ring is not None:
            ring = ring & ~kept if kept is not None else ring
            grown |= ring
            rings |= ring
        lring = ring
        if b.get("bubble") is None and ring is None and gb is None and light_on_art(im, mask, b["bbox"], r):
            # dark letters in a light outline on art (on paper of the outline's colour, the paper paths below do them)
            lring = outlined_ring(im, mask, b["bbox"], light=True)
            if lring is not None and kept is not None:
                lring &= ~kept
        if b.get("bubble") is None and lring is not None:
            # outlined letters on art: the letters with their outline only (the smallest region for LaMa: a whole box
            # redrew the faces and hats around it), never a paper fill of the box
            tight = outlined_letters(im, mask, lring, b["bbox"], tail)
            if tight is not None:
                outl[b["id"]] = tight & ~kept if kept is not None else tight
                grown |= outl[b["id"]]
                continue
        if tail is not None:
            grown |= tail & ~kept if kept is not None else tail
        if b.get("bubble") is None and ring is not None:
            continue
        x0, y0, x1, y1 = max(0, bx0 - 6), max(0, by0 - 6), min(W, bx1 + 6), min(H, by1 + 6)
        reg = np.zeros((H, W), bool)
        reg[y0:y1, x0:x1] = True
        around = reg & ~dilate(mask, r)
        if tlab is not None and b.get("bubble") is None and b.get("kind") == "sfx":
            # a sound effect drawn over art: LaMa gets the letters' strokes, not its box (a box redrew a face and a hat
            # under it; a paper fill of every blob the box touches would paint them over)
            s = sfx_strokes(im, tlab == b["id"])
            if s is not None:
                lit = light_letters(im, tlab == b["id"], s)   # (what it found were the counters of light letters)
                s = lit if lit is not None else s
                outl[b["id"]] = s & ~kept if kept is not None else s
                grown |= outl[b["id"]]
                continue
        px = im[around].astype(np.int32) if around.sum() >= 50 else None
        med = np.median(px, axis=0) if px is not None else None
        if px is None or np.percentile(np.abs(px - med).sum(axis=1), 75) >= 40:   # not plain paper: leave it to LaMa
            if b.get("bubble") is None and b.get("found") and tlab is not None:
                # ... with the strokes of its letters that reach past a found line's mask
                fp = found_past(im, mask, tlab == b["id"], kept)
                if fp is not None:
                    grown |= fp
                    if past is not None:
                        past[b["id"]] = fp
            continue
        if b.get("bubble") is None and gb is None and tlab is not None and aside is not None:
            # (what lies free beside the masks can be another ground than the letters': a phone's white screen was filled in its header's blue)
            tm = tlab == b["id"]
            own = box_ground(im, tm, b["bbox"])
            if own is not None and np.abs(own - med).sum() > 60 \
                    and letters_on_ground(im, b["bbox"], tm, (tlab > 0) & ~tm if kept is None else (tlab > 0) & ~tm | kept) is not None:
                aside.add(b["id"])
                continue
        if gb is not None and np.abs(gb[3].astype(np.int32) - med).sum() > 60:
            # the letters stand on a small box of another colour than the plain ground around it (a yellow chat bubble
            # on a drawn phone's blue screen: as an "ink blob the mask touches" the whole bubble was painted over in
            # the screen's colour): no paper fill here; step 1b fills the letters with the box's own colour
            continue
        sreg = im[y0:y1, x0:x1].astype(np.int32)
        ink = (np.abs(sreg - med).sum(axis=2) > 90).astype(np.uint8)
        # blobs of one kind each, darker or lighter than the paper: a drawn line is the one or the other, and outlined
        # letters (dark letters in a light outline) are two blobs, so their light outline running into a light wall seen
        # through a see-through balloon does not chain the letters into a "line" (cut away as one, they stayed, half
        # the piece lettered over)
        dk = ink.astype(bool) & (sreg.sum(axis=2) < med.sum())
        nd, labd, std, _ = cv2.connectedComponentsWithStats(dk.astype(np.uint8), connectivity=8)
        _, labl, stl, _ = cv2.connectedComponentsWithStats((ink.astype(bool) & ~dk).astype(np.uint8), connectivity=8)
        lab = np.where(dk, labd, np.where(labl > 0, labl + nd - 1, 0))
        lst = np.concatenate([std, stl[1:]])   # (rows by label of `lab`)
        touch = set(np.unique(lab[near[y0:y1, x0:x1] & (ink > 0)]).tolist()) - {0}
        # a blob running through two or more sides of the box's region is a drawn line (a balloon's outline that a column
        # touches: the erase cut the outline away), not a stroke of the letters
        sides = [set(np.unique(e).tolist()) for e in (lab[0], lab[-1], lab[:, 0], lab[:, -1])]
        lines = {i for i in set(np.unique(lab).tolist()) - {0} if sum(i in s for s in sides) >= 2}
        msub = mask[y0:y1, x0:x1]
        if lines and (np.isin(lab, list(lines)) & msub).sum() >= 0.5 * msub.sum():
            # most of the letters' mask lies on that "line": it is the ground the letters are printed on (a sash, a
            # label, a band of colour), not paper of the colour around: no paper fill, the mask stays LaMa's
            continue
        # ... and a "line" thicker than a drawn line (more than LINE_W, or the ring width r, times its box's width +
        # height) over a part of the mask is letters chained to a drawing of their own kind (light letters on black
        # touching a red shape that the region's corner cuts; a line of letters sitting on a drawn line that crosses the
        # box): cut away as a line, they stayed, lettered over. Its part in the mask stays in it and is LaMa's, not the
        # paper fill's (LaMa redraws the drawing's bit there); the rest of that blob stays as drawn
        merged = None
        fat = [i for i in lines if lst[i, cv2.CC_STAT_AREA] > max(LINE_W, r) * (lst[i, cv2.CC_STAT_WIDTH] +
                                                                              lst[i, cv2.CC_STAT_HEIGHT])]
        if fat and b.get("bubble") is None and tlab is not None:
            # off balloons, a box-shaped mask (no letter shapes) covers art too: there the thick "line" is the drawing
            # round the letters (a burst's outline joined to the dark art it stands on), which stays
            tb = tlab[max(0, by0):max(0, by1), max(0, bx0):max(0, bx1)] == b["id"]
            if not tb.size or tb.sum() >= BOX_MASK * tb.size:
                fat = []
        if fat:
            fm = np.isin(lab, fat) & msub
            if fm.sum() >= max(30, 0.02 * msub.sum()):
                merged = dilate(fm, 1) & msub
        touch -= lines
        sub_ = grown[y0:y1, x0:x1]
        if kept is not None:
            # a blob that touches kept text is the kept piece's letter (a box-shaped mask reaching into the tops of
            # the kept line below it): it stays whole, also where this piece's mask covers it
            theirs = set(np.unique(lab[kept[y0:y1, x0:x1] & (ink > 0)]).tolist()) - {0} - lines
            if theirs:
                touch -= theirs
                sub_ &= ~dilate(np.isin(lab, list(theirs)), 2)
        if touch:
            sub_ |= dilate(np.isin(lab, list(touch)), 2)
        # outlined letters whose outline is a "line" (chained to speed or focus lines): the outline's width (else 2)
        ow = outline_width(np.isin(lab, list(touch)), np.isin(lab, list(lines)), r) if lines and touch else 2
        if lines:
            # the mask is the letters, never the box: a burst's outline or a frame line that the
            # text box (a line's rectangle) covers stays, away from the letters (by `ow`)
            keep_line = dilate(np.isin(lab, list(lines)), 1) & ~dilate(np.isin(lab, list(touch)), ow) if touch else \
                dilate(np.isin(lab, list(lines)), 1)
            if merged is not None:
                keep_line &= ~merged
            if touch and ow > 2:
                # bits of the lines that the outline's ring cuts off all round (in a letter's counter, between two
                # letters) run on past nothing: kept, they stood as specks where the letters were (and the report took
                # them for letters left: ink_left); they go with the letters
                nk, kl = cv2.connectedComponents(keep_line.astype(np.uint8), connectivity=8)
                run_on = np.zeros(nk, bool)
                for e in (kl[0], kl[-1], kl[:, 0], kl[:, -1]):
                    run_on[e] = True
                bits = (kl > 0) & ~run_on[kl]
                keep_line &= ~bits
                sub_ |= bits
            sub_ &= ~keep_line
        if b.get("bubble") is None:
            part = grown & reg
            if merged is not None:
                part[y0:y1, x0:x1] &= ~merged
            more = None
            if touch and ow > 2:
                # outlined letters chained by their outline to speed or focus lines on a coloured or grey ground (their
                # bodies are blobs of their own): seeded with every blob the mask touches, letters, outline and lines
                # were one seed, taken whole, and the lines were paper-filled over their length. Seeded with this
                # box's own letter blobs (`touch`), the lines it keeps (keep_line) left out of its ink and of its
                # answer (grown, it cut a kept line into specks)
                sd, dr = np.zeros((H, W), bool), np.zeros((H, W), bool)
                sd[y0:y1, x0:x1] = np.isin(lab, list(touch))
                dr[y0:y1, x0:x1] = keep_line
                more = past_box(im, med, near, (bx0, by0, bx1, by1), r, bool(b.get("vertical")), kept, sd, dr)
                if more is not None:
                    more &= ~dr
            elif touch:
                more = past_box(im, med, near, (bx0, by0, bx1, by1), r, bool(b.get("vertical")), kept)
            if more is not None:
                grown |= more
                part = part | more
            # the grown mask spilling past the region onto other ink (a number printed beside the caption) is not
            # this caption's: that ink stays (other pieces' boxes keep their own mask)
            wx0, wy0, wx1, wy1 = max(0, x0 - r - 3), max(0, y0 - r - 3), min(W, x1 + r + 3), min(H, y1 + r + 3)
            fr = grown[wy0:wy1, wx0:wx1] & ~reg[wy0:wy1, wx0:wx1]
            if more is not None:
                fr &= ~more[wy0:wy1, wx0:wx1]
            fr &= np.abs(im[wy0:wy1, wx0:wx1].astype(np.int32) - med).sum(axis=2) > 90
            for o in lay["blocks"]:
                if o["id"] in ids and o["id"] != b["id"]:
                    ox0, oy0, ox1, oy1 = [int(v) for v in o["bbox"]]
                    fr[max(0, oy0 - 4 - wy0):max(0, oy1 + 4 - wy0), max(0, ox0 - 4 - wx0):max(0, ox1 + 4 - wx0)] = False
            grown[wy0:wy1, wx0:wx1] &= ~dilate(fr, 1)
            # letters running onto screentone or art: there LaMa's, with their halo (on_tone)
            lsz = max(8, int(letter_size(im, mask & reg)) or 16)
            lets = np.isin(lab, list(touch)) | (more[y0:y1, x0:x1] if more is not None else False)
            tn = on_tone(im[y0:y1, x0:x1].astype(np.int32), med, lets, lsz) if touch else None
            if tn is not None and tn.any():
                part[y0:y1, x0:x1] &= ~tn
                grown[y0:y1, x0:x1] |= tn & ~kept[y0:y1, x0:x1] if kept is not None else tn
            # A paper fill must not paint over ART that lies inside a roomy box: the layout model often gives a box
            # wider than its caption, and the ground round the drawing beside it was filled too, wiping the drawing
            # (MissedText slice 4, the page-6 smudge: measured 1620 of 1620 px of a drawn shape lost). The test is
            # HEIGHT against the caption's own letters — letters of one caption share a height, a drawing does not.
            # Height alone, NOT "anything the mask does not touch": `more` (the strokes past the mask) chains the
            # caption's own second line AND a drawing near it, so excluding it wholesale also dropped the caption's own
            # letters and sent pages that needed no LaMa to it (test_worker_inpaint).
            if touch:
                lh = np.median([lst[i, cv2.CC_STAT_HEIGHT] for i in touch])
                own = set(touch) | set(lines)
                if more is not None:
                    chained = set(np.unique(lab[more[y0:y1, x0:x1] & (ink > 0)]).tolist()) - {0}
                    # ... but `more` chains a drawing near the caption too: what is art-tall is not a stroke of the
                    # caption, whatever past_box said (it groups by distance, not by size)
                    own |= {i for i in chained if lst[i, cv2.CC_STAT_HEIGHT] <= ART_TALL * lh}
                tall = [i for i in set(np.unique(lab).tolist()) - {0} - own
                        if lst[i, cv2.CC_STAT_HEIGHT] > ART_TALL * lh]
                if tall:
                    part[y0:y1, x0:x1] &= ~dilate(np.isin(lab, tall), 1)
            fills.append((part, med.astype(np.uint8)))
    return grown, fills, rings, outl


FOUND_PAST = 0.22   # found_past: a found line's letters reach past its mask by less than this many times its height
FOUND_PAST_MAX = 0.25   # … and all that reaches out is at most this share of the mask (more: the art, not letters)
FOUND_PAST_SAME = 40   # … a piece's own colour: within this (sum over R, G, B) of its median
FOUND_PAST_GROUND = 0.9   # … this share at least of what lies round a stroke is the ground the art around gives


def found_past(im, mask, tm, kept=None):
    """A piece the whole-page line search found (detect.find_missed: its mask `tm` is the reader's quad round the line),
    on art: the quad cuts the round tops and bottoms of big letters (a sound word in white letters with a grey edge), and
    the strokes past it stayed (a stroke as drawn under the new letters; LaMa, given the rest of a round letter at the
    mask's edge, drew a pale oval there). The ink against the ground the art around gives (the erase mask `mask` near the
    piece and a band of FOUND_PAST line heights round it, filled from outside: cv2.inpaint), darker and lighter apart:
    its pieces in the band that touch the mask and end inside the band, also in their own colour (a stroke's end; a
    drawn line, an edge of a coat, a door's frame or hair runs on past it), with the ground all round them (fill and edge
    together; FOUND_PAST_GROUND), grown by 2 px, not `kept` text. None when nothing reaches out, or when that is more
    than FOUND_PAST_MAX of the mask. -> HxW bool or None."""
    import cv2
    pts = np.argwhere(tm)
    if len(pts) < 30:
        return None
    (_, _), (rw, rh), _ = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    g = max(3, int(round(FOUND_PAST * max(4.0, min(rw, rh)))))
    H, W = tm.shape
    y0, y1 = max(0, pts[:, 0].min() - g - 6), min(H, pts[:, 0].max() + g + 7)
    x0, x1 = max(0, pts[:, 1].min() - g - 6), min(W, pts[:, 1].max() + g + 7)
    m = mask[y0:y1, x0:x1] & dilate(tm[y0:y1, x0:x1], 3 * g)   # this piece's part of the erase mask
    if not m.any():
        return None
    reach = dilate(m, g)
    band = reach & ~m
    rim = reach & ~dilate(m, g - 1)   # the band's outer edge
    crop = np.ascontiguousarray(im[y0:y1, x0:x1])
    ground = cv2.inpaint(crop, reach.astype(np.uint8), 5, cv2.INPAINT_TELEA).astype(np.int32)
    c32 = crop.astype(np.int32)
    ink = np.abs(c32 - ground).sum(axis=2) > 90
    if kept is not None:
        ink &= ~kept[y0:y1, x0:x1]
    darker = c32.sum(axis=2) < ground.sum(axis=2)
    add = np.zeros(m.shape, bool)
    for pol in (ink & darker, ink & ~darker):
        n, lab = cv2.connectedComponents((pol & band).astype(np.uint8), connectivity=8)
        ok = np.zeros(n, bool)
        ok[np.unique(lab[dilate(m, 1) & band])] = True
        ok[np.unique(lab[rim])] = False
        ok[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False
        ok[0] = False
        for i in np.nonzero(ok)[0]:
            # ... and whose own colour does not run on to the band's edge either: the filled-in ground copies a drawing
            # it reaches (a door's frame, a coat), so near the mask such a drawing is "ink" that seems to end in the band
            P = lab == i
            same = (np.abs(c32 - np.median(c32[P], axis=0)).sum(axis=2) < FOUND_PAST_SAME) & band
            _, ls = cv2.connectedComponents((same | P).astype(np.uint8), connectivity=8)
            if np.isin(ls[rim], np.unique(ls[P])).any():
                ok[i] = False
        add |= ok[lab]
    # a stroke lies on the art: all round it (its fill and edge together) is the ground the art around gives; a piece of
    # the drawing (a shirt's patch between a coat's lines, a burst, a rail) borders on other drawing there
    # (fill and edge are two pieces: between them the colour passes the ground's)
    near = dilate(add, 2)
    n, lab = cv2.connectedComponents(near.astype(np.uint8), connectivity=8)
    bare = np.abs(c32 - ground).sum(axis=2) < FOUND_PAST_SAME + 5
    side = np.zeros(m.shape, bool)   # the window's edge: the page's (else the band lies inside it)
    side[:3], side[-3:], side[:, :3], side[:, -3:] = True, True, True, True
    for i in range(1, n):
        P = lab == i
        ring = dilate(P, 3) & ~near & band   # (past its soft edge)
        if not ring.any() or bare[ring].mean() < FOUND_PAST_GROUND or (P & side).any():
            add &= ~P
    add = dilate(add, 2) & ~m
    if kept is not None:
        add &= ~kept[y0:y1, x0:x1]
    if not add.any() or add.sum() > FOUND_PAST_MAX * m.sum():
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = add
    return out


BAND_MARGIN = 6    # px the outlined caption's erase band may run past its lettering (outlined_band): LaMa's redraw
                   # needs the art between the letters, not the drawing beside them


def outlined_band(im, mask, box, vertical):
    """Outlined lettering on art (light letters with a dark outline, typeset.outline_style) whose glyph mask misses a
    thin stroke (the long dash ―― under an outlined caption's last letter was left as a white bar: too thin
    for the layout model's mask, and its light body runs into the art's light dots, so no blob can be told apart). Its
    columns (vertical) or lines are bands of the box where the mask has letters; each band is erased over the box's whole
    length (LaMa redraws the art between the letters). -> mask to add (HxW bool) or None."""
    from .typeset import outline_style
    H, W = mask.shape
    bx0, by0, bx1, by1 = [max(0, int(v)) for v in box]
    bx1, by1 = min(W, bx1), min(H, by1)
    if bx1 - bx0 < 8 or by1 - by0 < 8 or outline_style(im, box) is None:
        return None
    sub = mask[by0:by1, bx0:bx1]
    prof = sub.sum(axis=0 if vertical else 1) >= 3   # across the line: where the letters are
    if not prof.any():
        return None
    # The band must reach no further along the line than the letters do (plus a margin for LaMa to redraw the art
    # between them). Taken over the whole box it smudged the drawing beside a caption whose box was wider than its
    # lettering (MissedText slice 4, the page-6 smudge; measured: a tight box wiped 175 px of art past the last letter).
    idx = np.flatnonzero(prof)
    lo, hi = int(idx[0]), int(idx[-1]) + 1
    # A small, ABSOLUTE margin: the point is to stop the band at the lettering, not to grow it. (A share of the run would
    # scale the smudge with the caption: a quarter of a 130 px run alone reached the box's edge.)
    margin = BAND_MARGIN
    lo, hi = max(0, lo - margin), min(len(prof), hi + margin)
    prof = dilate(prof[None, :], 2)[0]
    prof[:lo] = False
    prof[hi:] = False        # never past the letters + margin, though the dilation reached wider
    out = np.zeros((H, W), bool)
    # The profile runs ACROSS the writing (`sub.sum(axis=1)` for horizontal lettering: one entry per ROW) and the band is
    # taken along the writing (every column of those rows): prof[:, None]. Vertical writing is the mirror (sum(axis=0),
    # one entry per column, prof[None, :]).
    if vertical:
        out[by0:by1, bx0:bx1] = prof[None, :]
    else:
        out[by0:by1, bx0:bx1] = prof[:, None]
    return out


def outlined_ring(im, mask, box, light=False):
    """Outlined lettering (light letters with a dark outline or the reverse, typeset.outline_style), also one the reader
    took for a balloon: the glyph mask covers the letters' fill but not their outline, which the erase left as a dark
    blob. The outline = pixels of the outline's colour (within 120) in the box (+10 px) chained (8-connected)
    to the mask (one reaching the edge of that window, joined to a frame or to art that runs on: its part as near to the
    letters as the other outlines), grown by 2 px; only for a dark outline round light letters (with `light`, also a
    light outline round dark letters). -> mask to add (HxW bool) or None."""
    import cv2
    from .typeset import outline_style
    H, W = mask.shape
    st = outline_style(im, box)
    if st is None or (np.mean(st[1][:3]) > np.mean(st[0][:3]) and not light):   # dark letters edged light: the paper
        return None                                                              # paths do them
    x0, y0 = max(0, int(box[0]) - 10), max(0, int(box[1]) - 10)
    x1, y1 = min(W, int(box[2]) + 10), min(H, int(box[3]) + 10)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    line = np.abs(sub - np.asarray(st[1], np.int32)[:3]).sum(axis=2) < 120
    n, lab = cv2.connectedComponents(line.astype(np.uint8), connectivity=8)
    hit = np.zeros(n, bool)
    hit[np.unique(lab[dilate(mask[y0:y1, x0:x1], 1) & line])] = True
    hit[0] = False
    edge = np.zeros(n, bool)
    edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    # an outline joined to art that runs on (a tree's line touching it): only its part as near to the letters as the
    # free outlines reach (their 90th percentile distance from the mask; 4 px without any)
    dist = cv2.distanceTransform((~mask[y0:y1, x0:x1]).astype(np.uint8), cv2.DIST_L2, 3)
    free = (hit & ~edge)[lab]
    d = float(np.percentile(dist[free], 90)) if free.sum() >= 20 else 4.0
    ring = free | ((hit & edge)[lab] & (dist <= d + 0.5))
    if not ring.any():
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(ring, 2)   # with the outline's soft edge
    return out


def lone_mark(bar, dot):
    """Two dark spots (bool maps) are one "!": a bar at least twice as long as wide and, on the bar's own line, a round
    dot about as wide. The two counters of a light letter (8, B, 日, 홍) are of one size, or lie across their line."""
    import cv2
    if bar.sum() < dot.sum():
        bar, dot = dot, bar
    b, d = (np.argwhere(m).astype(np.float32) for m in (bar, dot))
    (bw, bh), (dw, dh) = (sorted(v + 1 for v in cv2.minAreaRect(q)[1]) for q in (b, d))
    if bh < 2 * bw or dh > 1.6 * dw or not 0.5 * bw <= dh <= 2 * bw:
        return False
    mid = b.mean(axis=0)
    line = np.linalg.eigh(np.cov((b - mid).T))[1][:, 1]
    way = d.mean(axis=0) - mid
    along = abs(float(way @ line))
    return along <= bh and float(way @ way) - along ** 2 <= (0.6 * bw) ** 2


def paper_piece(p):
    """A light piece (bool map) that is a balloon's or a caption's paper and no letter: one full round or square field (its
    convex hull, without what is narrower than a tail, nine tenths full; eight with six dark spots in it or more: a letter
    that touches the outline bites into it) with dark letters in it: three spots or more, a "!" alone (lone_mark), or one
    that is no counter (a counter is round or square: it fills its own hull) with paper round it, not a thin rim (the light
    outline of one dark letter)."""
    import cv2
    n, lab, st, _ = cv2.connectedComponentsWithStats(np.pad(~p, 1, constant_values=True).astype(np.uint8), connectivity=8)
    holes = [i for i in range(1, n) if i != lab[0, 0] and st[i, cv2.CC_STAT_AREA] >= 12]
    if not holes:
        return False

    def hull(m):
        out = np.zeros(m.shape, np.uint8)
        cv2.fillConvexPoly(out, cv2.convexHull(np.argwhere(m)[:, ::-1].astype(np.int32)), 1)
        return int(out.sum())
    full = p | (lab != lab[0, 0])[1:-1, 1:-1]
    if len(holes) < 3 and not (len(holes) == 2 and lone_mark(lab == holes[0], lab == holes[1])):
        deep, whole = (cv2.distanceTransform(np.pad(m, 1).astype(np.uint8), cv2.DIST_L2, 3).max() for m in (p, full))
        if deep < 0.35 * whole or all(st[i, cv2.CC_STAT_AREA] >= 0.8 * hull(lab == i) for i in holes):
            return False
    k = max(2, int(BODY * min(full.shape)))
    e = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    body = cv2.morphologyEx(np.pad(full, 2 * k).astype(np.uint8), cv2.MORPH_OPEN, e)
    return bool(body.any()) and body.sum() >= (0.9 if len(holes) < 6 else 0.8) * hull(body) and body.sum() >= 0.7 * full.sum()


def outline_tips(lum, p, body, d, w):
    """The points of the dark outline (`w` px thick) round the light letters `p`: at a sharp end it reaches further out than it is
    thick, beyond `body` (the letters with their outline); `d`: how far a pixel is from the letters. Such a point is a dead end (all
    the dark ink out there, nothing runs on from it), the letter comes to a sharp end there itself, and the point, its far end too, goes on
    where that end points to. A drawn line that meets the letters runs on, or meets them at their side. -> bool map."""
    import cv2
    n, lab, st, mid = cv2.connectedComponentsWithStats(((lum < 150) & ~body).astype(np.uint8), connectivity=8)
    at, r, ok = dilate(body, 1), 3 * w + 4, np.zeros(n, bool)
    for i in range(1, n):
        x, y, bw, bh, area = st[i]
        if max(bw, bh) > 6 * w or area < 2:
            continue
        z = np.s_[y:y + bh, x:x + bw]
        bit = lab[z] == i
        if not (bit & at[z]).any() or (lum[z][bit] < 110).sum() < max(1, 0.2 * area):   # (ground near the limit is no ink)
            continue
        # the letter's end: its pixel nearest to where the bit begins
        k = np.argmin(np.where(bit, d[z], np.inf))
        cy, cx = y + k // bw, x + k % bw
        g = int(d[cy, cx]) + 2
        ya, xa = max(0, cy - g), max(0, cx - g)
        ys, xs = np.nonzero(p[ya:cy + g + 1, xa:cx + g + 1])
        if not len(ys):
            continue
        j = np.argmin((ys + ya - cy) ** 2 + (xs + xa - cx) ** 2)
        ey, ex = ys[j] + ya, xs[j] + xa
        # a sharp end: the letter fills at most a quarter of what lies round it (a straight side fills half)
        ya, xa = max(0, ey - r), max(0, ex - r)
        q = p[ya:ey + r + 1, xa:ex + r + 1]
        gy, gx = np.ogrid[ya - ey:ya - ey + q.shape[0], xa - ex:xa - ex + q.shape[1]]
        disc = gy ** 2 + gx ** 2 <= r ** 2
        q = q & disc
        if q.sum() > 0.25 * disc.sum():
            continue
        ys, xs = np.nonzero(q)
        u, (by, bx) = np.array([-(xs + xa - ex).mean(), -(ys + ya - ey).mean()]), np.nonzero(bit)
        far = np.argmax((by + y - ey) ** 2 + (bx + x - ex) ** 2)
        ok[i] = all(u @ v >= 0.8 * np.hypot(*u) * np.hypot(*v) for v in (mid[i] - (ex, ey), np.array([bx[far] + x - ex, by[far] + y - ey])))
    return ok[lab]


def light_letters(im, tm, dark):
    """A sound effect in light letters with a dark outline, or on dark art, where the look at its style (typeset.outline_style)
    found no outline: sfx_strokes knows dark letters only and took the letters' counters and bits of their outline (`dark`)
    for them: the letters stayed, with their holes filled. Letters = light pieces of one colour, 80 % or more inside the
    mask `tm` (+2 px), letter-sized, with dark ink nearly all round them (LIGHT_RING); together along at least half of the
    mask. Only when what sfx_strokes found lies in and at them, and the ground round it all is of another colour (the
    counters of dark letters are light pieces ringed by dark too: those are the ground). -> the letters with their
    counters and their outline (as thick as it is dark round them, 1.5 x a stroke's half thickness at most), grown by
    2 px; HxW bool or None."""
    import cv2
    pts = np.argwhere(tm)
    if len(pts) < 30:
        return None
    (_, _), (rw, rh), _ = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    short, long_ = max(4.0, min(rw, rh)), max(rw, rh)
    H, W = tm.shape
    y0, y1 = max(0, pts[:, 0].min() - 16), min(H, pts[:, 0].max() + 17)
    x0, x1 = max(0, pts[:, 1].min() - 16), min(W, pts[:, 1].max() + 17)
    t, c = tm[y0:y1, x0:x1], im[y0:y1, x0:x1].astype(np.int32)
    lum = c.mean(axis=2)
    n, lab, st, _ = cv2.connectedComponentsWithStats((lum >= 150).astype(np.uint8), connectivity=4)
    area = st[:, cv2.CC_STAT_AREA]
    big = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    ok = (np.bincount(lab[dilate(t, 2)], minlength=n) >= 0.8 * area) & (area >= 12) & (big <= 1.2 * long_)
    # what runs on past this window lies mostly outside of the mask: a gutter, a panel's ground
    for cut, side in ((y0 > 0, lab[0]), (y1 < H, lab[-1]), (x0 > 0, lab[:, 0]), (x1 < W, lab[:, -1])):
        if cut:
            ok[side] = False
    ok[0] = False
    for i in np.nonzero(ok)[0]:
        x, y, w, h = st[i, :4]
        ya, yb, xa, xb = max(0, y - 4), y + h + 4, max(0, x - 4), x + w + 4
        p = lab[ya:yb, xa:xb] == i
        if area[i] >= 0.2 * t.sum() and paper_piece(p):
            return None   # a balloon's paper with dark letters in it
        ring = dilate(p, 3) & ~dilate(p, 1)
        ok[i] = (lum[ya:yb, xa:xb][ring] < 110).mean() >= LIGHT_RING
    if not ok.any():
        return None
    # of one colour: that of most of their pixels
    med = np.array([np.median(c[lab == i], axis=0) if ok[i] else (0, 0, 0) for i in range(n)])
    order = np.nonzero(ok)[0][np.argsort(-area[ok])]
    fill = med[order[0]]
    ok &= np.abs(med - fill).sum(axis=1) <= 60
    p = ok[lab]
    ys, xs = np.nonzero(p)
    if max(ys.max() - ys.min(), xs.max() - xs.min()) + 1 < 0.5 * long_ or p.sum() < 0.05 * t.sum():
        return None
    half = cv2.distanceTransform(p.astype(np.uint8), cv2.DIST_L2, 3).max()
    if half > 0.25 * short:
        return None   # no strokes: paper closed in by drawn lines
    d = cv2.distanceTransform((~p).astype(np.uint8), cv2.DIST_L2, 3)
    w = 2
    while w < 1.5 * half and (lum[(d > w) & (d <= w + 1)] < 110).mean() >= 0.6:
        w += 1
    # the light halo of dark letters is ringed by dark art and holds dark ink too: light letters hold the colour of their outline
    n, lab = cv2.connectedComponents((~p).astype(np.uint8), connectivity=4)
    ok = np.ones(n, bool)
    ok[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False
    inner = ok[lab] & (d > 1)
    if inner.sum() >= 10 and np.abs(np.median(c[inner], axis=0) - np.median(c[(d > 1) & (d <= 3) & ~ok[lab]], axis=0)).sum() > 75:
        return None
    if w >= 1.5 * half:
        w = min(w, 5)   # the dark round them does not end: dark art, only a rim of it
    body = p | (d <= w + 1) & (lum < 150)
    nh, hl, hs, _ = cv2.connectedComponentsWithStats((~body).astype(np.uint8), connectivity=4)
    hole = np.ones(nh, bool)
    hole[np.unique(np.concatenate([hl[0], hl[-1], hl[:, 0], hl[:, -1]]))] = False
    hole[0] = False
    hole &= hs[:, cv2.CC_STAT_AREA] <= (2 * half) ** 2   # counters
    body |= hole[hl]
    dk = dark[y0:y1, x0:x1] & (lum < 100)
    if (dk & ~dilate(body, 2)).sum() > 0.2 * dk.sum():
        return None   # dark letters beside a few light pieces
    ground = dilate(body, 6) & ~dilate(body, 3)
    if (np.abs(c[ground] - fill).sum(axis=1) < 75).mean() > 0.3:
        return None   # dark letters and their counters
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(body | outline_tips(lum, p, body, d, w) & dilate(t, 2), 2)
    return out


def sfx_strokes(im, tm):
    """A sound effect over art whose text mask is a box (or a tilted quad): its letters' strokes. Strokes = dark ink
    (mean of R, G, B under 100) in blobs lying 80 % or more inside the mask (+2 px; the art's lines, a panel's border, a
    figure run on out of it), no longer than 1.2 x the mask's short side nor 1.6 x the median letter: the big
    letter-shaped ones, and the others on their line; with what they close in inside the mask (a letter's hatching, its
    counters); grown by 3 px within the mask + 3 px. Light letters (no dark ink of their own) are not found here.
    -> HxW bool, or None (no letters told apart from the drawing: the old way, the box's mask, stays)."""
    import cv2
    pts = np.argwhere(tm)
    if len(pts) < 30:
        return None
    (_, _), (rw, rh), ang = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    short = max(4.0, min(rw, rh))
    H, W = tm.shape
    y0, y1 = max(0, pts[:, 0].min() - 12), min(H, pts[:, 0].max() + 13)
    x0, x1 = max(0, pts[:, 1].min() - 12), min(W, pts[:, 1].max() + 13)
    t = tm[y0:y1, x0:x1]
    ink = im[y0:y1, x0:x1].astype(np.int32).mean(axis=2) < 100
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area = st[:, cv2.CC_STAT_AREA]
    inside = np.bincount(lab[dilate(t, 2)], minlength=n)
    big = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    ok = (inside >= 0.8 * area) & (area >= 8) & (big <= 1.2 * short)
    ok[0] = False
    if not ok.any():
        return None
    # the letters themselves: big blobs of a letter's shape (specks of the art's texture, a strip of a panel's border
    # left out)
    sm = np.minimum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    shaped = ok & (sm >= big / 3)
    if not shaped.any():
        return None
    # of one size: a drawing of a letter's proportions (a face, a hat) is far bigger than the median letter
    sz = np.median(big[shaped & (area >= 0.05 * area[shaped].max())])
    ok &= big <= 1.6 * sz
    shaped &= ok
    if not shaped.any():
        return None
    main = shaped & (area >= 0.3 * area[shaped].max())
    # the line of those letters: grown along it (half the box's short side) far more than across it (a sixteenth);
    # smaller blobs (a "!", a dot) count only there, not the eyes of a face or the specks of a coat the box also covers
    along, across = max(3, int(short / 2)), max(2, int(short / 16))
    kern = np.zeros((2 * along + 1, 2 * along + 1), np.uint8)
    cv2.ellipse(kern, (along, along), (along, across), float(ang if rw >= rh else ang + 90), 0, 360, 1, -1)
    inm = dilate(t, 2) & (cv2.dilate(main[lab].astype(np.uint8), kern) > 0)
    near = np.bincount(lab[inm], minlength=n) >= 0.9 * area
    s = (main | (ok & near))[lab]
    # a letter touching a drawn line at a point (an "M" against the hood's line) is one blob with it: split where thin
    # (eroded by 1 px); its parts on the letters' line, letter-sized, are strokes (grown back within the blob)
    for i in np.nonzero(~ok & (inside >= 0.3 * area) & (area >= 8))[0]:
        if i == 0:
            continue
        ys_, xs_ = st[i, cv2.CC_STAT_TOP], st[i, cv2.CC_STAT_LEFT]
        blob = lab[ys_:ys_ + st[i, cv2.CC_STAT_HEIGHT], xs_:xs_ + st[i, cv2.CC_STAT_WIDTH]] == i
        core = cv2.erode(blob.astype(np.uint8), np.ones((3, 3), np.uint8))
        m, cl, cs, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
        cin = np.bincount(cl[inm[ys_:ys_ + blob.shape[0], xs_:xs_ + blob.shape[1]]], minlength=m)
        good = ((cin >= 0.9 * cs[:, cv2.CC_STAT_AREA]) & (cs[:, cv2.CC_STAT_AREA] >= 8)
                & (np.maximum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) <= 1.2 * short))
        good[0] = False
        if good.any():
            s[ys_:ys_ + blob.shape[0], xs_:xs_ + blob.shape[1]] |= dilate(good[cl], 2) & blob
    if s.sum() < 30:
        return None
    nh, hl, hs, _ = cv2.connectedComponentsWithStats((~s).astype(np.uint8), connectivity=4)
    hole = np.ones(nh, bool)
    hole[np.unique(np.concatenate([hl[0], hl[-1], hl[:, 0], hl[:, -1]]))] = False
    hole &= (np.bincount(hl[t], minlength=nh) >= 0.8 * hs[:, cv2.CC_STAT_AREA]) & (hs[:, cv2.CC_STAT_AREA] <= short ** 2)
    hole[0] = False
    out = np.zeros((H, W), bool)
    # with the letters' light halo (a white edge round dark letters: left alone it stayed as a white blot on the art)
    lsz = max(3, int(np.median(sm[main])) // 3)
    halo = dilate(s, lsz) & dilate(t, 3) & (im[y0:y1, x0:x1].astype(np.int32).mean(axis=2) > 190)
    out[y0:y1, x0:x1] = (dilate(s | hole[hl], 3) & dilate(t, 3)) | dilate(halo, 2)
    return out


def light_on_art(im, mask, box, r):
    """Dark letters in a light outline (typeset.outline_style) whose ground around the box (+6 px, off the mask grown by
    `r`) is not of the outline's colour (median more than 60 off it). -> bool"""
    from .typeset import outline_style
    st = outline_style(im, box)
    if st is None or np.mean(st[1][:3]) <= np.mean(st[0][:3]):
        return False
    H, W = mask.shape
    x0, y0 = max(0, int(box[0]) - 6), max(0, int(box[1]) - 6)
    x1, y1 = min(W, int(box[2]) + 6), min(H, int(box[3]) + 6)
    around = ~dilate(mask[y0:y1, x0:x1], r)
    if around.sum() < 50:
        return False
    med = np.median(im[y0:y1, x0:x1][around].astype(np.int32), axis=0)
    return np.abs(med - np.asarray(st[1][:3], np.int32)).sum() > 60


def outlined_letters(im, mask, ring, box, tail=None):
    """Outlined letters on art (light in a dark outline, or dark in a light one): the pixels to erase are the outline
    (`ring`), what it closes in (the
    letters' fill and counters) where the reader's mask covers it, the mask's pixels of the fill colour next to the
    outline (a fill that leaks out where the outline met a drawn line) and, of `tail` (outlined_band), the pixels of the
    letters' two colours; grown by 2 px. Nothing else of the box: the art between and around the letters stays.
    -> HxW bool or None (no colours found, too little)."""
    import cv2
    from .typeset import outline_style
    H, W = mask.shape
    st = outline_style(im, box)
    if st is None:
        return None
    x0, y0 = max(0, int(box[0]) - 10), max(0, int(box[1]) - 10)
    x1, y1 = min(W, int(box[2]) + 10), min(H, int(box[3]) + 10)
    rg, mk = ring[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    sub = im[y0:y1, x0:x1].astype(np.int32)
    n, lab, ss, _ = cv2.connectedComponentsWithStats((~rg).astype(np.uint8), connectivity=4)
    edge = np.zeros(n, bool)
    edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    under = np.bincount(lab[dilate(mk, 2)], minlength=n)
    hole = ~edge & (under >= 0.5 * ss[:, cv2.CC_STAT_AREA])
    hole[0] = False
    fill_c = np.abs(sub - np.asarray(st[0][:3], np.int32)).sum(axis=2) < 90
    line_c = np.abs(sub - np.asarray(st[1][:3], np.int32)).sum(axis=2) < 120
    k = max(3, int(0.08 * min(box[2] - box[0], box[3] - box[1])))
    if hole.any():   # of the outline, only what edges the letters (a line it joins runs on between them and stays)
        rg = rg & dilate(hole[lab], k + 2)
    t = rg | hole[lab] | (mk & fill_c & dilate(rg, k))
    if tail is not None:
        t |= tail[y0:y1, x0:x1] & (fill_c | line_c) & dilate(rg | mk, k)
    if t.sum() < 30:
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(t, 2)
    return out


def outline_width(lets, line, r):
    """Letters (`lets`) whose outline is part of a drawn "line" blob (`line`: outlined letters chained by their outline
    to speed or focus lines): the outline's width = the rings round the letters (1 px each) that the line's ink fills
    for at least half their first ring's length, when that first ring holds half the letters' edge at least (the ink
    closes round them); capped at max(LINE_W, r); plus 1 px (its soft edge). Otherwise 2 (a line merely passing).
    -> px."""
    edge = int((dilate(lets, 1) & ~lets).sum())
    first = int((dilate(lets, 1) & line).sum())
    if not edge or first < 0.5 * edge:
        return 2
    # the rings are grown one at a time, only while the answer depends on them: the same answers, but a block answered
    # 2 (a line merely passing) never pays for r kernels (0.28 s at r 36). The bar is the first ring's length, fixed.
    k, prev = 1, first
    while k < max(LINE_W, r):
        now = int((dilate(lets, k + 1) & line).sum())
        if now - prev < 0.5 * first:
            break
        k, prev = k + 1, now
    return max(2, k + 1)


def past_box(im, med, near, box, r, vertical=False, kept=None, seeds=None, drop=None):
    """Letters of a caption on plain paper that reach past its box: in a margin of about a letter and a half around
    the box, the ink blobs chained to the erased letters (`near`) by gaps of at most 1.5 letters along the line and
    half a letter across it, no bigger than 1.5 letters, of the erased letters' ink colour, not cut by the margin's edge
    (a drawing runs on past it) and not touching kept text. The letter size comes from the erased blobs inside the box
    (a drawing the mask touches is no letter) and is at most the box's short side. Letters that a box cuts are a part
    of the line: more ink past the box than in it is art (faces, a figure under the caption) -> None. `seeds`: the
    pixels of the erased letters' blobs (else every blob `near` touches); `drop`: ink left out (drawn lines kept).
    -> mask to erase, or None."""
    import cv2
    H, W = near.shape
    bx0, by0, bx1, by1 = box
    cap_sz = max(4, min(bx1 - bx0, by1 - by0))
    mg = max(2 * r, int(0.2 * min(bx1 - bx0, by1 - by0)))
    for _ in range(2):   # the margin: at least 1.5 letters beyond the box (the letter size is known after a first pass)
        x0, y0, x1, y1 = max(0, bx0 - mg), max(0, by0 - mg), min(W, bx1 + mg), min(H, by1 + mg)
        ink = (np.abs(im[y0:y1, x0:x1].astype(np.int32) - med).sum(axis=2) > 90).astype(np.uint8)
        if drop is not None:
            ink[drop[y0:y1, x0:x1]] = 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        sm = (near if seeds is None else seeds)[y0:y1, x0:x1] & (ink > 0)
        seed = np.zeros(n, bool)
        seed[np.unique(lab[sm])] = True
        seed[0] = False
        if not seed.any():
            return None
        # letter size from the erased blobs that lie mostly in the box (specks of paper grain left out); with `seeds`,
        # from those blobs alone (an outline that the mask covers can chain them to bits of drawn lines into one blob
        # as wide as the box: line pieces past the box were then "letters" of that size and colour)
        inbox = np.zeros(lab.shape, bool)
        inbox[by0 - y0:by1 - y0, bx0 - x0:bx1 - x0] = True
        area = st[:, cv2.CC_STAT_AREA]
        seed_in = seed & (np.bincount(lab[inbox], minlength=n) >= 0.6 * area)
        sl, ss, sin = lab, st, seed_in
        if seeds is not None:
            _, sl, ss, _ = cv2.connectedComponentsWithStats(sm.astype(np.uint8), connectivity=8)
            sin = np.bincount(sl[inbox], minlength=len(ss)) >= 0.6 * ss[:, cv2.CC_STAT_AREA]
            sin[0] = False
        sa = ss[:, cv2.CC_STAT_AREA]
        sig = sin & (sa >= max(20, 0.05 * sa[sin].max())) if sin.any() else sin
        if not sig.any():
            return None
        hs, ws = ss[sig, cv2.CC_STAT_HEIGHT], ss[sig, cv2.CC_STAT_WIDTH]
        size = min(cap_sz, max(np.median(hs), np.median(ws)))
        if mg >= int(1.5 * size):
            break
        mg = int(1.5 * size)
    bad = np.zeros(n, bool)   # cut by the margin's edge (not the page's): runs on into the drawing
    if x0 > 0:
        bad[np.unique(lab[:, 0])] = True
    if y0 > 0:
        bad[np.unique(lab[0, :])] = True
    if x1 < W:
        bad[np.unique(lab[:, -1])] = True
    if y1 < H:
        bad[np.unique(lab[-1, :])] = True
    if kept is not None:
        bad[np.unique(lab[kept[y0:y1, x0:x1]])] = True
    bad[0] = False
    small = (st[:, cv2.CC_STAT_HEIGHT] <= 1.5 * size) & (st[:, cv2.CC_STAT_WIDTH] <= 1.5 * size)
    # of the letters' ink colour (a red price or a face's features beside a black caption are not its letters)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    lc = np.median(sub[sig[sl] & (ink > 0)], axis=0)
    same = np.bincount(lab[(ink > 0) & (np.abs(sub - lc).sum(axis=2) < 120)], minlength=n) >= 0.5 * st[:, cv2.CC_STAT_AREA]
    cand = small & ~bad & same
    cand[0] = False
    along, across = max(r, int(1.5 * size)), max(r // 2, int(0.5 * size))
    gx, gy = (across, along) if vertical else (along, across)
    k = np.ones((2 * gy + 1, 2 * gx + 1), np.uint8)
    # blobs the mask grazes from outside the box are letters only as any other candidate (a big red price next to it)
    acc = (seed_in | (seed & cand)) & ~bad
    for _ in range(20):
        reach = cv2.dilate(acc[lab].astype(np.uint8), k) > 0
        new = np.zeros(n, bool)
        new[np.unique(lab[reach & (ink > 0)])] = True
        new &= cand & ~acc
        if not new.any():
            break
        acc |= new
    got = acc[lab] & (ink > 0)
    if (got & ~inbox).sum() > (got & inbox).sum():
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(acc[lab], 2)
    return out


OFF_MAP_INSIDE = 0.9   # off_map_letters: a blob lies this share at least inside the piece's own text mask (+ 2 px)


def off_map_letters(im, tm, cut, inb, kept=None, grow=3):
    """Text in a paper box is erased inside the box's map only (its frame stays); a balloon over a panel's edge, partly
    see-through, has a map with a notch where the art runs along it, and the last letter or the full stop of a line over
    that part fell out of the mask with the notch: kept as drawn, the reader saw the source's stop beside the
    translation. The letters' colour = the median of the ink that stands out most from the balloon's paper (three
    quarters of the 98th percentile, and more than 90) in the part of the piece's text mask `tm` on the map `inb`; in
    the part the clip cut (`cut`), blobs of that colour (within 60) that touch it and lie OFF_MAP_INSIDE inside `tm`
    (+ 2 px), in a window round `tm` and `cut`, are letters (a frame or art running on lies outside it), grown by
    `grow` px (their edge; the erase mask's own growth), not `kept` text. -> HxW bool or None."""
    import cv2
    H, W = tm.shape
    on = tm & inb
    paper_px = im[inb & ~dilate(tm, 2)]
    if on.sum() < 30 or len(paper_px) < 50:
        return None
    paper = np.median(paper_px, axis=0)
    px = im[on].astype(np.int32)
    d = np.abs(px - paper).sum(axis=1)
    # (the letters stand out most: art seen through the balloon's other half is ink too, but a paler one)
    ink = px[(d > 90) & (d >= 0.75 * np.percentile(d, 98))]
    if len(ink) < 20:
        return None
    col = np.median(ink, axis=0)
    # the window holds the whole text mask (a letter the cut halves reaches past the cut's own box)
    ys, xs = _span(cut | tm)
    x0, y0, x1, y1 = max(0, xs.min() - 8), max(0, ys.min() - 8), min(W, xs.max() + 9), min(H, ys.max() + 9)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    like = np.abs(sub - col).sum(axis=2) < 60
    if kept is not None:
        like &= ~kept[y0:y1, x0:x1]
    n, lab, st, _ = cv2.connectedComponentsWithStats(like.astype(np.uint8), connectivity=8)
    inside = np.bincount(lab[dilate(tm[y0:y1, x0:x1], 2)], minlength=n)
    ok = (inside >= OFF_MAP_INSIDE * st[:, cv2.CC_STAT_AREA]) & (np.bincount(lab[cut[y0:y1, x0:x1]], minlength=n) > 0)
    ok[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False
    ok[0] = False
    if not ok.any():
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(ok[lab], max(3, grow))
    if kept is not None:
        out &= ~kept
    return out


def missed_letters(im, inb, mask, span, kept):
    """A balloon whose text is all erased: lettering the reader missed between or beside its text boxes (a one-kana column of
    a vertical balloon) goes too, also when the balloon is not closed plain paper (open into the panel frame,
    old yellowed paper). Ink = differs from the balloon's paper (median around the erased text) by more than 90; a blob
    counts when it lies mostly (80 %) inside `span` (the box around the balloon's text boxes, + half a letter), wholly
    inside the balloon (not joined to its outline or to art reaching in), no bigger than 1.6 x the erased letters, and does
    not touch kept text. Screentone (many blobs that touch no erased letter) -> nothing. -> mask to erase (HxW bool)."""
    import cv2
    H, W = inb.shape
    sx0, sy0, sx1, sy1 = span
    lim = int(0.25 * max(sx1 - sx0, sy1 - sy0)) + 8   # a working window around the span (letter size unknown yet)
    x0, y0, x1, y1 = max(0, sx0 - lim), max(0, sy0 - lim), min(W, sx1 + lim), min(H, sy1 + lim)
    sin = inb[y0:y1, x0:x1]
    # the balloon model's mask can have holes where dark letters are: filled, so a letter is not "at the mask's edge"
    nh, hl = cv2.connectedComponents((~sin).astype(np.uint8), connectivity=4)
    edge_lab = np.unique(np.concatenate([hl[0], hl[-1], hl[:, 0], hl[:, -1]]))
    sin = sin | ~np.isin(hl, edge_lab)
    er = mask[y0:y1, x0:x1]
    paper_px = sin & ~dilate(er, 6)
    if paper_px.sum() < 50:
        return np.zeros((H, W), bool)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    ink = (np.abs(sub - np.median(sub[paper_px], axis=0)).sum(axis=2) > 90) & sin
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return np.zeros((H, W), bool)
    hit = np.zeros(n, bool)
    hit[np.unique(lab[er & ink])] = True
    hit[0] = False
    sig = hit & (st[:, cv2.CC_STAT_AREA] >= 12)
    if not sig.any():
        return np.zeros((H, W), bool)
    cap = 1.6 * max(np.median(st[sig, cv2.CC_STAT_WIDTH]), np.median(st[sig, cv2.CC_STAT_HEIGHT]))
    rim = sin & dilate(~sin, 2)   # the balloon mask's edge: a blob touching it is the outline or art reaching in
    rim[[0, -1], :] |= sin[[0, -1], :]
    rim[:, [0, -1]] |= sin[:, [0, -1]]
    bad = np.zeros(n, bool)
    bad[np.unique(lab[rim])] = True
    if kept is not None:
        bad[np.unique(lab[kept[y0:y1, x0:x1]])] = True
    g = int(0.5 * cap)
    sp = np.zeros(sin.shape, bool)
    sp[max(0, sy0 - y0 - g):max(0, sy1 - y0 + g), max(0, sx0 - x0 - g):max(0, sx1 - x0 + g)] = True
    in_sp = np.bincount(lab[sp], minlength=n)
    area = st[:, cv2.CC_STAT_AREA]
    cand = (~bad & ~hit & (in_sp >= 0.8 * area) & (st[:, cv2.CC_STAT_WIDTH] <= cap) & (st[:, cv2.CC_STAT_HEIGHT] <= cap))
    cand[0] = False
    if cand.sum() > 40:   # screentone or a pattern, not a missed line
        return np.zeros((H, W), bool)
    # letters the erase mask only grazes go whole (a column partly outside its text box left a grey smear)
    cand |= hit & ~bad & (st[:, cv2.CC_STAT_WIDTH] <= cap) & (st[:, cv2.CC_STAT_HEIGHT] <= cap)
    cand[0] = False
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(cand[lab], 2) & sin
    return out


def paper_balloon(im, inb, erase, kept, whole, own, others=None, foreign=None, taken=False, bare=False, spared=None):
    """A balloon's lettering on plain paper, also where the layout masks are too small (letters reaching past the text
    box, a balloon mask that stops short of the drawn outline, thick letters drawn into the outline). The paper colour =
    the commonest colour inside the balloon mask; the balloon's real inside = the paper-coloured region joined to the
    mask and closed by the drawn outline (it may reach past the mask); letters = ink blobs that paper encloses which
    touch the erase mask (or, with `whole` = every block of the balloon erased, lie mostly near its erased text boxes
    `own`), never one touching kept text (`kept`); `others` (the other balloons' maps) and `foreign` (other pieces' text
    boxes) are never claimed. `taken`: a drawn box the paper-box search found (worker/paper_box.py): its body is a box (box_body) that
    reaches up to its sides also where letters hang on them close together. `bare`: a balloon without a drawn outline (worker/bare_shape.py): no
    line closes it, its map is its shape (its paper goes on over a bridge or a panel's edge), and it may end at the page's end. Guards (-> None, LaMa as before): too little paper colour, a paper region
    open to the page (no closed outline), the mask not inside it (gradient, drawing), very many tiny blobs
    (screentone), paper that is not plain. -> (pixels to paint, paper colour, pixels handled here, (rows, columns,
    colours to paint there: the nearby paper's mean)) or None."""
    import cv2
    H, W = inb.shape
    ys, xs = _span(inb)
    bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    m = max(16, int(0.5 * max(bw, bh)))
    x0, y0, x1, y1 = max(0, xs.min() - m), max(0, ys.min() - m), min(W, xs.max() + 1 + m), min(H, ys.max() + 1 + m)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    sin = inb[y0:y1, x0:x1]
    # the commonest colour (16 levels per channel), then the median of its pixels
    px = sub[sin]
    q = px >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    paper = np.median(px[key == vals[cnt.argmax()]], axis=0)
    diff = np.abs(sub - paper).sum(axis=2)
    pap = diff < 60
    if pap[sin].mean() < 0.4:   # little plain paper in the balloon: toned or drawn
        return None
    # paper regions (4-connected: they cannot slip through a thin diagonal outline) lying mostly in the mask; another
    # balloon's map cuts them (two balloons joined by a neck are each closed, not "open to the page")
    sep = pap & ~others[y0:y1, x0:x1] if others is not None else pap
    if bare:
        sep = sep & sin
    n, lab = cv2.connectedComponents(sep.astype(np.uint8), connectivity=4)
    border = np.zeros(lab.shape, bool)
    border[[0, -1], :] = True
    border[:, [0, -1]] = True
    area = np.bincount(lab.ravel(), minlength=n)
    ov = np.bincount(lab[sin], minlength=n)
    sel = [i for i in range(1, n) if ov[i] >= 20 and ov[i] >= 0.3 * area[i]]
    if not sel or not bare and np.isin(sel, np.unique(lab[border])).any():   # open to the page: no closed outline
        return None
    P = np.isin(lab, sel)
    if P[sin].sum() < 0.5 * pap[sin].sum():
        return None
    # holes of the paper = the ink blobs it encloses (letters, drawings inside the balloon)
    nh, hl, st, _ = cv2.connectedComponentsWithStats((~P).astype(np.uint8), connectivity=8)
    hole = np.ones(nh, bool)
    hole[0] = False
    hole[np.unique(hl[border])] = False
    inside = P | hole[hl]
    # the paper fills only part of the balloon: gradient, drawing (the map's own edge left out: a caption box's map holds
    # its frame: such yellow boxes went to LaMa, which striped them)
    # and the letters that paper grain chains to the frame (no holes then) left out: within the paper's convex hull
    sin_e = cv2.erode(sin.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
    if sin_e.sum() < 0.3 * sin.sum():
        sin_e = sin
    hull0 = np.zeros(sin.shape, np.uint8)
    cv2.fillConvexPoly(hull0, cv2.convexHull(np.argwhere(P)[:, ::-1].astype(np.int32)), 1)
    if (sin_e & ~inside).sum() > 0.12 * sin_e.sum() and (sin_e & ~inside & (hull0 == 0)).sum() > 0.05 * sin_e.sum():
        return None
    size = st[:, cv2.CC_STAT_AREA]
    # very many tiny blobs: screentone (a dot every few px); the grain of old yellowed paper gives a few dozen in a
    # balloon, so it is a density, not a count
    if (hole & (size <= 6)).sum() > max(25, 0.006 * sin.sum()):
        return None
    pc = P & ~dilate(~P, 2)
    if pc.sum() < 30 or np.percentile(diff[pc], 90) >= 40:
        return None
    er = erase[y0:y1, x0:x1]
    kp_sub = kept[y0:y1, x0:x1]
    near = dilate(own[y0:y1, x0:x1], 8)   # around this balloon's erased text boxes
    kp = np.zeros(nh, bool)
    kp[np.unique(hl[kp_sub])] = True
    touch = np.zeros(nh, bool)
    touch[np.unique(hl[er])] = True
    in_near = np.bincount(hl[near], minlength=nh)
    least = PALE * float(np.percentile(diff[er & near & (diff > 90)], 90)) if (er & near & (diff > 90)).any() else 0.0

    def strong(lab, n):   # (off the mask, what is much fainter than the letters is no letter: the fine stripes of a see-through balloon)
        top = np.zeros(n)
        np.maximum.at(top, lab.ravel(), diff.ravel())
        return (top >= least) | (np.bincount(lab[er], minlength=n) >= 0.5 * np.bincount(lab.ravel(), minlength=n))
    letter = hole & ~kp & (touch | (whole & (in_near >= 0.5 * size))) & strong(hl, nh)
    # letters drawn into the outline are not holes: their parts inside the convex hull of the balloon's paper go
    # (a part of the hull holding the page's paper outside the balloon, beside a tail or a dent, is no letter)
    pts = np.argwhere(P)[:, ::-1].astype(np.int32)
    hull = np.zeros(sin.shape, np.uint8)
    cv2.fillConvexPoly(hull, cv2.convexHull(pts), 1)
    # erase-mask pixels near this balloon's text and inside it or its outline: paper, letters or outline, not LaMa's
    # (another text's mask beside the balloon stays LaMa's)
    claim = (inside | dilate(hull > 0, 3)) & near
    if others is not None:   # never a neighbour balloon's letters (they were left unerased)
        claim &= ~others[y0:y1, x0:x1]
    if foreign is not None:
        claim &= ~foreign[y0:y1, x0:x1]
    hull =cv2.erode(hull, np.ones((3, 3), np.uint8)) > 0
    cut = hull & ~inside
    bites = np.zeros(sin.shape, bool)
    line = None   # a drawn box's line
    if cut.any():
        outer = np.isin(lab, np.unique(lab[border & pap]))   # the page's paper outside the balloon
        # a bite lies mostly under this balloon's own erase mask (a tail's neck, a dent of a cloud's outline, another
        # text nearby: away from it) and is mostly of the letters' ink colour (not white cloud, not art in colour)
        er_own = er & dilate(own[y0:y1, x0:x1], 4)
        lk = er_own & (diff > 90)
        # and reaches well into the balloon (a hand-drawn outline wobbling into the hull makes thin slivers only)
        depth = cv2.distanceTransform(hull.astype(np.uint8), cv2.DIST_L2, 3)
        if lk.sum() >= 10:
            inkc = np.abs(sub - np.median(sub[lk], axis=0)).sum(axis=2) < 100

            def bitten(cut):
                nc, cl = cv2.connectedComponents(cut.astype(np.uint8), connectivity=8)
                csz = np.bincount(cl.ravel(), minlength=nc)
                c_kept = np.zeros(nc, bool)
                c_kept[np.unique(cl[kp_sub])] = True
                c_depth = np.zeros(nc, np.float32)
                np.maximum.at(c_depth, cl.ravel(), depth.ravel())
                ok = (~c_kept & (np.bincount(cl[er_own], minlength=nc) >= 0.4 * csz)
                      & (np.bincount(cl[near], minlength=nc) >= 0.7 * csz) & (np.bincount(cl[inkc], minlength=nc) >= 0.5 * csz)
                      & (np.bincount(cl[outer], minlength=nc) <= 0.02 * csz) & (c_depth >= 5))
                ok[0] = False
                return ok[cl]
            bites = bitten(cut)
            if taken:   # ... and in the box's own map, which has no tail: a letter on its line is one dark shape with the tail's lines
                bites |= bitten(cut & sin)
                # the line itself stays, as thick as it is where it meets clean paper, measured from what lies outside the box
                # (letters that stand free are no part of it: near the line they made it look twice as thick, and a letter's foot stayed)
                dark = (diff > 90) & inkc
                n_o, lo = cv2.connectedComponents(cv2.morphologyEx((~P & ~dark).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), connectivity=4)
                out = opened(np.isin(lo, np.unique(lo[~dilate(sin, 2)])) & (lo > 0), LINE_W, op=3)   # (also behind a drawn line that ends on it)
                dist = cv2.distanceTransform((~out).astype(np.uint8), cv2.DIST_L2, 3)
                edge_px = dark & dilate(P, 1) & ~hole[hl] & ~dilate(bites, 3) & (dist <= 0.15 * min(bw, bh))
                if bites.any() and edge_px.sum() >= 4:   # (on a soft line few points are left, 4 to 17 of them on 5 boxes of 75, and they are right)
                    line = dist <= float(np.median(dist[edge_px])) + 1
        if bites.any():
            # not the wedge between a tail and the balloon (a text mask that is a whole box reaches over the outline there: the
            # outline and the art behind it were painted in the balloon's paper)
            k = max(4, int(BODY * min(bw, bh)))
            body = box_body(inside, min(bw, bh)) if taken else None
            if body is not None:   # what reaches as deep into the box itself (its outline and the art beside it don't)
                body = body | box_sides(inside, body) & hull
                nc, cl = cv2.connectedComponents((bites & body).astype(np.uint8), connectivity=8)
                deep = np.zeros(nc, np.float32)
                np.maximum.at(deep, cl.ravel(), cv2.distanceTransform(body.astype(np.uint8), cv2.DIST_L2, 3).ravel())
                deep[0] = 0
                bites = (deep >= 5)[cl]
            else:
                body = body_hull(inside | bites & (diff > 90) & inkc, k)
                if body is not None:
                    bites &= ~wedges(bites, body, k, sin)
            picture = picture_beside(sub, bites, sin, inside, hull, letter[hl] & (diff > 90))
            bites &= ~picture
            if spared is not None:
                spared[y0:y1, x0:x1] |= picture
        if bites.any():
            # the hull's chord cuts inside the curved outline: the letter's stub between chord and outline goes too, up
            # to the outline's own thickness (its distance from the page's paper, measured where it meets the
            # balloon's paper); only where that thickness is steady all round (an outline drawn on art: skipped)
            dist = cv2.distanceTransform((~outer).astype(np.uint8), cv2.DIST_L2, 3)
            ring_ink = (diff > 90) & ~inside & ~outer
            edge_px = ring_ink & dilate(P, 1) & ~dilate(bites, 3)
            if edge_px.sum() >= 20:
                t = float(np.median(dist[edge_px]))
                if 1 <= t <= 0.15 * min(bw, bh) and np.percentile(dist[edge_px], 90) <= 1.6 * t + 1:
                    zone = ring_ink & inkc & (dist > t + 1.5) & near & dilate(hull, int(2 * t) + 2)
                    nz, zl = cv2.connectedComponents((zone | bites).astype(np.uint8), connectivity=8)
                    hit = np.zeros(nz, bool)
                    hit[np.unique(zl[bites])] = True
                    hit[0] = False
                    bites |= hit[zl] & zone
        if line is not None:
            bites &= ~line
    keep_px = dilate((hole & ~letter)[hl], 1)
    fill = ((dilate(letter[hl] | bites, 2) & (inside | bites)) | (er & inside & near)) & ~keep_px
    if whole:
        # paper grain (light specks) can chain a letter to the outline, so it is no hole of the paper and stayed (seen:
        # a whole top line left): with the balloon's text all erased, every blob of dark ink (> 90 off the paper)
        # wholly inside the balloon (not touching its edge: outline, art reaching in), of a letter's height or less,
        # not touching kept text, is lettering
        region = (inside | sin) & hull   # within the paper's convex hull: a balloon map spilling onto art adds nothing
        n2, l2, s2, _ = cv2.connectedComponentsWithStats(((diff > 90) & region).astype(np.uint8), connectivity=8)
        edge2 = region & dilate(~region, 1)
        edge2 |= border & region
        bad2 = np.zeros(n2, bool)
        bad2[np.unique(l2[edge2 | kp_sub])] = True
        # the letter size: the larger of the letters found as holes of the paper and the erase mask's ink (holes alone
        # can be the few loose letters of a script whose words are joined)
        la = size * letter
        lsel = letter & (la >= max(6, 0.05 * la.max())) if letter.any() else letter
        ssz = max(float(np.median(np.maximum(st[lsel, cv2.CC_STAT_WIDTH], st[lsel, cv2.CC_STAT_HEIGHT])))
                  if lsel.any() else 0, letter_size(im[y0:y1, x0:x1], er & near & region))
        small2 = (np.minimum(s2[:, cv2.CC_STAT_WIDTH], s2[:, cv2.CC_STAT_HEIGHT]) <= 1.6 * ssz) if ssz else np.zeros(n2, bool)
        ok2 = ~bad2 & small2
        ok2 &= strong(l2, n2)
        ok2[0] = False
        if ok2.any():
            fill |= dilate(ok2[l2], 2) & region & ~dilate(kp_sub, 2)
    col = paper_near(sub, pc, paper, max(15, int(0.3 * min(bw, bh))) | 1)
    out_fill = np.zeros(inb.shape, bool)
    out_fill[y0:y1, x0:x1] = fill
    out_claim = np.zeros(inb.shape, bool)
    out_claim[y0:y1, x0:x1] = claim
    return out_fill, paper.astype(np.uint8), out_claim, (slice(y0, y1), slice(x0, x1), col)


PALE = 0.3           # paper_balloon: a blob mostly off the erase mask is a letter from this part of the letters' own strength on
FLAT_NEAR = 40       # flat_paper: the paper's own pixels: within this (sum over R, G, B) of its commonest colour
FLAT_MOST = 0.6      # flat_paper: at least this part of the balloon's map is such paper ...
FLAT_DEEP = 0.15     # ... at least this part of it lies 3 px and more from all that stands in it (no fine dots) ...
FLAT_EVEN = 25       # ... nine tenths of that within this of the colour (no colour run) ...
THIN_ON = 0.65     # ... and a letter past it that only the full ink of thin writing finds has so much of it round it (measured: letters 0.77 to 1, the drawing 0.55)
FLAT_SPOTS = 0.03    # ... and what stands in it off the texts' mask, or solid in another colour than the letters, covers at most this part of it (no pattern)
FLAT_ROOM = 0.2      # a balloon wholly under its text's box: this part of its paper lies farther from the letters than an outline is wide, or it is their outline


def flat_paper(im, inb, text, away, wide=0):
    """The flat paper of a balloon that is not one colour round its letters: one without a drawn outline whose white runs on into a white gutter
    (open to the page: no paper_balloon either), or whose map took in a piece of light ground beside a tail or between two joined balloons. The eraser
    model got its whole text box then and guessed: drawing stood inside the balloon. The paper = what has the map's commonest colour, joined, on the map and under this balloon's
    own erase mask `text` (a map can stop short of the balloon), with all it closes in (the letters). `away`: never claimed (other balloons, other texts, what
    stays). A pattern, a colour run, a ground that shines through: None, the eraser model as ever.
    `wide`: it may be the light outline of its letters, no balloon: so many px from them FLAT_ROOM of it must be paper still.
    -> (that paper with all in it, its colour, what stands in it (the letters), what of `text` lies past it and holds no letter: the drawing
    round the balloon, it stays) or None."""
    import cv2
    H, W = inb.shape
    area = (inb | text) & ~away
    if (area & inb).sum() < 50:
        return None
    ys, xs = _span(area)
    z = np.s_[max(0, ys.min() - 3):min(H, ys.max() + 4), max(0, xs.min() - 3):min(W, xs.max() + 4)]
    sub, sin, sa, sm = im[z].astype(np.int32), inb[z], area[z], text[z]
    px = sub[sin]
    q = px >> 4
    vals, cnt = np.unique((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], return_counts=True)
    v = int(vals[cnt.argmax()])
    paper = np.median(px[((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]) == v], axis=0)
    diff = np.abs(sub - paper).sum(axis=2)
    pap = (diff < FLAT_NEAR) & sa
    if pap[sin].mean() < FLAT_MOST:
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(pap.astype(np.uint8), connectivity=4)
    big = 1 + int(st[1:, cv2.CC_STAT_AREA].argmax())
    P = lab == big
    if P.sum() < 0.8 * pap.sum():   # (the insides of letters are few)
        return None
    # what it closes in: everything that does not reach the area's edge
    pad = cv2.copyMakeBorder((~P).astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=1)
    _n, hl = cv2.connectedComponents(pad, connectivity=8)
    inside = (hl != hl[0, 0])[1:-1, 1:-1] | P
    things, size = inside & ~P, inside.sum()
    deep, clear = P & ~dilate(things, 3), inside & ~dilate(sm, 3)   # (away from what stands in it; off the texts' mask)
    if deep.sum() < max(50, FLAT_DEEP * size) or np.percentile(diff[deep], 90) >= FLAT_EVEN or (clear & things).sum() > FLAT_SPOTS * clear.sum() \
            or wide and (P & ~dilate(things, wide)).sum() < FLAT_ROOM * size:
        return None
    pen, past = sub[things & sm & (diff > 90)], sm & ~inside & ~away[z]
    stays = np.zeros(past.shape, bool)
    if len(pen):
        off = np.abs(sub - np.median(pen, axis=0)).sum(axis=2) >= 90   # (another colour than the letters')
        if cv2.morphologyEx((things & off & (diff > 90)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)).sum() > FLAT_SPOTS * size:
            return None
        # a letter past the paper lies wholly under the box, or it reaches into the paper (it crosses the edge); what has its colour and runs on out of the box is the drawing
        # (thin writing is mostly soft edge, a grey: the full ink of its strokes, the quarter farthest from the paper, is the letters' colour as well. What only that
        # finds must stand on paper: a dark streak of the drawing under the box has the same colour, and with it the whole rim of the box went white)
        far = diff[things & sm & (diff > 90)]
        core = np.median(pen[far >= np.percentile(far, 75)], axis=0)
        shut = cv2.morphologyEx(np.pad(inside, 8).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))[8:-8, 8:-8] > 0
        letters = np.zeros(past.shape, bool)
        for full, dark in enumerate((~off & ~inside, (~off | (np.abs(sub - core).sum(axis=2) < 90)) & ~inside)):
            n, lab, st, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8), connectivity=8)
            letter = (st[:, cv2.CC_STAT_AREA] >= 8) & ((np.bincount(lab[dark & ~sm], minlength=n) < 3) | (np.bincount(lab[dark & shut], minlength=n) >= 8))
            if full and letter.any():   # (the ring 2 to 3 px round each; its first px is the letter's soft edge)
                ring = cv2.dilate(lab.astype(np.float32), np.ones((7, 7), np.uint8)).astype(np.int32) * ~dilate(dark, 1)
                letter &= np.bincount(ring[diff < 90], minlength=n) >= THIN_ON * np.bincount(ring.ravel(), minlength=n)
            letter[0] = False
            letters |= letter[lab]
        n, lab = cv2.connectedComponents(past.astype(np.uint8), connectivity=8)
        stays = past & (np.bincount(lab[past & letters], minlength=n) == 0)[lab]
    out, ink, rest = np.zeros((3,) + inb.shape, bool)
    out[z], ink[z], rest[z] = inside & ~away[z], things, stays
    return out, paper, ink, rest


def paper_near(sub, pc, paper, kw):
    """The colour to paint at each pixel of a crop `sub`: the mean of the plain paper nearby (`pc`: its pixels; follows a
    soft shading of the balloon; flat paper gives its own colour) in a window of `kw` px; deep inside a thick letter a
    wider window (3 x, 9 x), else `paper`. -> colours (the crop's shape, uint8)."""
    import cv2
    col = np.zeros(sub.shape, np.float32)
    todo_c = np.ones(sub.shape[:2], bool)
    pcf = pc.astype(np.float32)
    wsub = sub.astype(np.float32) * pc[..., None]
    for k in (kw, 3 * kw, 9 * kw):
        if not todo_c.any():
            break   # ⚡ every pixel has its colour (most balloons after the first window): the wider ones change nothing
        den = cv2.boxFilter(pcf, -1, (k, k), normalize=True)
        num = cv2.boxFilter(wsub, -1, (k, k), normalize=True)
        ok_c = todo_c & (den > 0.02)
        col[ok_c] = num[ok_c] / den[ok_c][:, None]
        todo_c &= ~ok_c
    col[todo_c] = paper
    return np.clip(np.round(col), 0, 255).astype(np.uint8)


BOX_SOLID = 0.85   # a ground box fills at least this share of its convex hull (measured: signs, tags and chat bubbles
                   # with a small tail 0.92 … 0.96; the outline round a word of outlined letters, which follows their
                   # shapes, 0.5)


def ground_box(im, box, tm, avoid, kept=None):
    """A line written on a small plain box inside the art (a sign on a wall, a name tag, a chat bubble on a drawn phone's
    screen: the erase painted such a box away in the colour of what is around it): the box and its letters. The ground =
    one of the three commonest colours under the piece's text mask `tm` (a tilted line's box holds more of the screen
    than of its bubble; the mask does not); the box = a region of that colour (4-connected, off the balloon maps `avoid`)
    under the mask that is closed (it may run off the page, a sign the page's edge cuts with its last letter, but not
    off the window around the piece: a wall, the page's paper), at most 3 x the piece's box, flat (90 % of it within
    40 of the ground), solid (BOX_SOLID), at least 1.5 x what it encloses and thicker than it (an outline is thinner
    than the letters it hugs, a letter than its counter); a text box spanning two such boxes gets both. Together they
    hold most (70 %) of the ground under the mask and 40 % of the mask; of the colours tried, the largest boxes win.
    Letters = what a box encloses (ink of any colour) that the mask (+3 px) touches and that touches no `kept` text,
    with their soft edge, within the box. -> (letters to paint, the boxes with what they enclose (both HxW bool), (rows,
    columns, colours to paint there: the box's own ground nearby), ground colour) or None."""
    import cv2
    H, W = tm.shape
    bx0, by0, bx1, by1 = [int(v) for v in box]
    bx0, by0, bx1, by1 = max(0, bx0), max(0, by0), min(W, bx1), min(H, by1)
    if bx1 - bx0 < 8 or by1 - by0 < 8 or tm.sum() < 30:
        return None
    ys, xs = _span(tm)
    ex0, ey0, ex1, ey1 = min(bx0, xs.min()), min(by0, ys.min()), max(bx1, xs.max() + 1), max(by1, ys.max() + 1)
    m = max(16, int(0.5 * max(ex1 - ex0, ey1 - ey0)))
    x0, y0, x1, y1 = max(0, ex0 - m), max(0, ey0 - m), min(W, ex1 + m), min(H, ey1 + m)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    t = tm[y0:y1, x0:x1]
    t3 = dilate(t, 3)
    ref = max((bx1 - bx0) * (by1 - by0), int(t.sum()))
    # the window's sides inside the page: a region reaching one runs on (no box); the page's own edge closes a box and a
    # letter it cuts (a strip's pages are cut through signs and their last letters)
    away = np.zeros(t.shape, bool)
    away[0, :] |= y0 > 0
    away[-1, :] |= y1 < H
    away[:, 0] |= x0 > 0
    away[:, -1] |= x1 < W
    edge = np.zeros(t.shape, bool)   # the window's sides that are the page's edge
    edge[[0, -1], :] = True
    edge[:, [0, -1]] = True
    edge &= ~away
    px = sub[t]
    q = px >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    best = None
    for i in np.argsort(-cnt)[:3]:
        if cnt[i] < 0.1 * len(px):
            break
        ground = np.median(px[key == vals[i]], axis=0)
        diff = np.abs(sub - ground).sum(axis=2)
        n, lab = cv2.connectedComponents(((diff < 60) & ~avoid[y0:y1, x0:x1]).astype(np.uint8), connectivity=4)
        area = np.bincount(lab.ravel(), minlength=n)
        ov = np.bincount(lab[t], minlength=n)
        ov[0] = 0
        cand = (ov >= max(20, 0.1 * ov.sum())) & (area <= 3 * ref)
        cand[np.unique(lab[away])] = False
        cand[0] = False
        reg = np.zeros(t.shape, bool)
        fill = np.zeros(t.shape, bool)
        core = np.zeros(t.shape, bool)
        held = 0
        for c in np.nonzero(cand)[0]:
            P = lab == c
            nh, hl = cv2.connectedComponents((~P).astype(np.uint8), connectivity=8)
            hole = np.ones(nh, bool)
            hole[np.unique(hl[away])] = False
            cut = np.unique(hl[edge])   # at the page's edge: a letter it cuts, not the art beside the box
            hole[cut[np.bincount(hl.ravel(), minlength=nh)[cut] > 0.2 * area[c]]] = False
            hole[0] = False
            R = P | hole[hl]
            pc = P & ~dilate(~P, 2)
            hull = np.zeros(t.shape, np.uint8)
            cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(R)[:, ::-1].astype(np.int32)), 1)
            if (P.sum() < 1.5 * (R & ~P).sum() or R.sum() < BOX_SOLID * hull.sum() or pc.sum() < 30
                    or np.percentile(diff[pc], 90) >= 40):
                continue
            # under a mask of letter shapes the commonest colour can be the letters' ink: a letter round its counter is
            # thinner than what it encloses, a box's ground is not
            if cv2.distanceTransform(P.astype(np.uint8), cv2.DIST_L2, 3).max() < \
                    cv2.distanceTransform((R & ~P).astype(np.uint8), cv2.DIST_L2, 3).max():
                continue
            let = np.zeros(nh, bool)
            let[np.unique(hl[t3])] = True
            let &= hole
            if kept is not None:
                let[np.unique(hl[kept[y0:y1, x0:x1]])] = False
            L = let[hl]
            if (L & (diff > 90)).sum() < 6:   # it holds no letters: a patch of flat drawing under the mask
                continue
            reg |= R
            # with their soft edge (3 px: nearer, a faint ghost of the letters stayed on white paper); the colour is
            # taken from the ground 4 px or more away from them (nearer, it is greyed by that soft edge), where there
            # is such ground
            fill |= dilate(L, 3) & R
            far = P & ~dilate(~P, 4)
            core |= far if far.sum() >= 30 else pc
            held += ov[c]
        if held < 0.7 * ov.sum() or (reg & t).sum() < 0.4 * t.sum():
            continue
        if best is None or reg.sum() > best[1].sum():   # (the box that holds the letters, not a letter and its counter)
            best = (fill, reg, core, ground)
    if best is None:
        return None
    fill, reg, core, ground = best
    ys, xs = _span(reg)
    kw = max(15, int(0.3 * min(xs.max() - xs.min() + 1, ys.max() - ys.min() + 1))) | 1
    out_fill = np.zeros((H, W), bool)
    out_fill[y0:y1, x0:x1] = fill
    out_reg = np.zeros((H, W), bool)
    out_reg[y0:y1, x0:x1] = reg
    return out_fill, out_reg, (slice(y0, y1), slice(x0, x1), paper_near(sub, core, ground, kw)), ground.astype(np.uint8)


def loose_ink(im, tm, avoid):
    """Letters of a piece beside its ground box that letters_on_paper did not take (two words of a chat's header: too
    few to tell a letter's size): the ink blobs (more than 90 off the median colour under the mask `tm`, + 2 px) lying
    90 % under the mask (+ 2 px: a drawn line the mask crosses runs on past it and stays) that touch no `avoid` (the
    box with its frame, kept text), grown by 3 px. -> HxW bool, LaMa's."""
    import cv2
    H, W = tm.shape
    ys, xs = _span(tm)
    y0, y1, x0, x1 = max(0, ys.min() - 8), min(H, ys.max() + 9), max(0, xs.min() - 8), min(W, xs.max() + 9)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    t2 = dilate(tm[y0:y1, x0:x1], 2)
    av = avoid[y0:y1, x0:x1]
    ink = np.abs(sub - np.median(sub[t2 & ~av], axis=0)).sum(axis=2) > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    ok = np.bincount(lab[t2], minlength=n) >= 0.9 * st[:, cv2.CC_STAT_AREA]
    ok[np.unique(lab[av])] = False
    ok[0] = False
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = dilate(ok[lab], 3) & ~av
    return out


def found_balloon(im, box, avoid):
    """A piece with no balloon in the balloon map (a burst, a caption box the reader did not find: the
    erase took the burst's outline and its white inside with the letters): the closed region of plain paper around its
    letters. In a window around the box: the paper = the commonest colour in the box; the regions of that colour
    (4-connected) lying mostly (60 %) in the box, not touching the window's edge (open page paper, a caption on the
    page: -> None) nor `avoid` (other balloons), with their holes (the letters). -> HxW bool map, or None when that
    covers less than a third of the box."""
    import cv2
    H, W = avoid.shape
    bx0, by0, bx1, by1 = [int(v) for v in box]
    bx0, by0, bx1, by1 = max(0, bx0), max(0, by0), min(W, bx1), min(H, by1)
    if bx1 - bx0 < 8 or by1 - by0 < 8:
        return None
    m = max(16, int(0.5 * max(bx1 - bx0, by1 - by0)))
    x0, y0, x1, y1 = max(0, bx0 - m), max(0, by0 - m), min(W, bx1 + m), min(H, by1 + m)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    inbox = np.zeros(sub.shape[:2], bool)
    inbox[by0 - y0:by1 - y0, bx0 - x0:bx1 - x0] = True
    px = sub[inbox]
    q = px >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    paper = np.median(px[key == vals[cnt.argmax()]], axis=0)
    pap = (np.abs(sub - paper).sum(axis=2) < 60) & ~avoid[y0:y1, x0:x1]
    n, lab = cv2.connectedComponents(pap.astype(np.uint8), connectivity=4)
    area = np.bincount(lab.ravel(), minlength=n)
    ov = np.bincount(lab[inbox], minlength=n)
    edge = np.zeros(n, bool)
    edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    sel = (ov >= 0.6 * area) & (area >= 0.02 * inbox.sum()) & ~edge
    sel[0] = False
    if not sel.any():
        return None
    P = sel[lab]
    nh, hl = cv2.connectedComponents((~P).astype(np.uint8), connectivity=8)
    hole = np.ones(nh, bool)
    hole[np.unique(np.concatenate([hl[0], hl[-1], hl[:, 0], hl[:, -1]]))] = False
    hole[0] = False
    reg = P | hole[hl]
    # a balloon's paper is most of it and reaches well away from its letters; the dark outline of outlined letters
    # encloses them too, but hugs them: no paper
    hug = (P & dilate(reg & ~P, 5)).sum()
    if (reg & inbox).sum() < inbox.sum() / 3 or P.sum() < 1.5 * (reg & ~P).sum() or hug > 0.6 * P.sum():
        return None
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = reg
    return out


ART_TALL = 1.5      # ink this many times the caption's own letter height, inside its box, is art and not a stroke of
                    # the caption (a paper fill leaves it): the page-6 smudge, MissedText slice 4
HALF_MARKED = 0.05  # half_letters: the piece's text mask holds at least this share of the letter's ink
HALF_INK = 90        # … and its colour is at most this far (sum of the three) from the ink of the piece's own letters (they lie at 4 to 48, a drawn frame at 258)
PLAIN_ROUND = 0.97   # invented_ink: this share of what lies round a region is one even colour
INVENTED = 8     # invented_ink: a mark of at least so many px
GHOST = 12       # letters_on_paper: the paper beside the letters' soft edge differs from the ring round them by this much (sum over R, G, B)
ON_BOX = 0.9     # paint_over: a piece with this share of its text mask on another piece's ground box is written on it
BOX_MASK = 0.6   # a glyph mask covering this share of its text box is the box itself (no letter shapes)
STROKE_PAPER = 0.8   # box_balloons: a "balloon" whose paper is nowhere wider than this times its letters' height is a stroke
BALLOON_LETTERS = 3   # box_balloons: at least one balloon closes in this many letters with its own paper (or marks)


_BALLOON_MARKS = frozenset(".．。…‥・·!！?？~〜～ー―—–♥♡❤♪♫♬★☆")   # marks that speak (checks.stray_marks): lettering


def balloon_need(text):
    """The fewest letters one balloon must close in for a reading: None for a reading with no letter and no mark (a box
    that is not a box of text: no lower bar to give), BALLOON_LETTERS as soon as it has a letter or a digit — a word,
    however short, is closed in by a balloon's own paper, and a coat patch closed in by one button is no balloon for it
    (a patch holding a button's single dot once passed for one under a one-letter sound word: the word stayed
    untranslated and the coat round it was repainted) — and for a reading of marks alone ("!", "?", "…", "!!") one a
    mark, at most 2: a roomy balloon holding a single one is still a balloon. The blobs are not this bar's business: a
    patch holding only a button's dot stays no balloon because `box_balloons`' own gate asks two ink blobs of the
    region, which one button's dot does not give.
    -> 1 or 2, BALLOON_LETTERS, or None."""
    chars = [c for c in (text or "") if c.isalnum() or c in _BALLOON_MARKS]
    if not chars:
        return None
    if any(c.isalnum() for c in chars):
        return BALLOON_LETTERS
    return min(2, len(chars))


def box_balloons(im, box, tm, avoid, kept=None, need=None):
    """A piece off the balloon map whose glyph mask is its whole box, the box spanning small balloons and the drawing
    between them (two touching balloons read as one piece: the box took a head under them). The balloons' insides =
    the closed regions of the box's paper colour (4-connected) that the box overlaps, do not reach the window's edge
    (open page paper), are not much larger than the box, hold no `kept` text and enclose letters (two or more ink
    holes); with their holes and the letters drawn into or against their outline (see below). One of them at least
    closes in `need` letters or more (BALLOON_LETTERS when not given: a roomy balloon holding only "!" or "?", two
    ink blobs, is a balloon too) with its own paper (holes of the paper, not notches its closing takes in):
    patches of a flat coat, a ceiling or a book between drawn lines are closed regions of one colour too, with notches
    of their lines and a stroke or two inside, and a sound word drawn across them (white letters in a grey edge) is no
    hole of any. Taken for balloons, they were filled and the word itself stayed: kept as drawn, never lettered.
    -> HxW bool map (the parts of the mask that may go), or None (a mask of letter shapes, no such balloon)."""
    import cv2
    H, W = avoid.shape
    bx0, by0, bx1, by1 = [int(v) for v in box]
    bx0, by0, bx1, by1 = max(0, bx0), max(0, by0), min(W, bx1), min(H, by1)
    if bx1 - bx0 < 8 or by1 - by0 < 8 or tm[by0:by1, bx0:bx1].sum() < BOX_MASK * (bx1 - bx0) * (by1 - by0):
        return None
    m = max(16, int(0.5 * max(bx1 - bx0, by1 - by0)))
    x0, y0, x1, y1 = max(0, bx0 - m), max(0, by0 - m), min(W, bx1 + m), min(H, by1 + m)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    inbox = np.zeros(sub.shape[:2], bool)
    inbox[by0 - y0:by1 - y0, bx0 - x0:bx1 - x0] = True
    px = sub[inbox]
    q = px >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    paper = np.median(px[key == vals[cnt.argmax()]], axis=0)
    pap = (np.abs(sub - paper).sum(axis=2) < 60) & ~avoid[y0:y1, x0:x1]
    n, lab = cv2.connectedComponents(pap.astype(np.uint8), connectivity=4)
    area = np.bincount(lab.ravel(), minlength=n)
    ov = np.bincount(lab[inbox], minlength=n)
    edge = np.zeros(n, bool)
    edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    k = max(5, int(0.25 * min(bx1 - bx0, by1 - by0))) | 1
    near = np.bincount(lab[dilate(inbox, k)], minlength=n)   # (a strip of paper above a line the box cuts)
    cand = np.nonzero((ov >= 0.02 * inbox.sum()) & (area <= 3 * inbox.sum()) & ~edge)[0]
    more = np.nonzero((near > 0) & (area >= 10) & (area <= 3 * inbox.sum()) & ~edge)[0]
    ink = np.abs(sub - paper).sum(axis=2) > 90
    reg = np.zeros(sub.shape[:2], bool)
    cand = cand[cand != 0]
    # holes of all those regions together: a line of letters can split a balloon's paper in two (the strip above it)
    nh, hl = cv2.connectedComponents((~np.isin(lab, np.union1d(cand, more[more != 0]))).astype(np.uint8),
                                     connectivity=8)
    hole = np.ones(nh, bool)
    hole[np.unique(np.concatenate([hl[0], hl[-1], hl[:, 0], hl[:, -1]]))] = False
    hole[0] = False
    hts = []
    stroke = False
    closed_most = 0   # the most letters one balloon closes in with its own paper
    ell = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    for c in cand:
        P = lab == c
        mine = np.zeros(nh, bool)
        mine[np.unique(hl[dilate(P, 1) & ~P])] = True
        # letters drawn into the outline or chained to it are no holes: a closing takes them in (the outline, open on
        # its far side, stays)
        enc = (hole & mine)[hl]
        filled = P | enc | (cv2.morphologyEx(P.astype(np.uint8), cv2.MORPH_CLOSE, ell) > 0)
        if kept is not None and (filled & kept[y0:y1, x0:x1]).any():
            continue   # a balloon holding text that stays (a shout kept as drawn) is not this piece's
        nl, ll, sl, _ = cv2.connectedComponentsWithStats((filled & ~P & ink).astype(np.uint8), connectivity=8)
        if nl - 1 >= 2:   # letters inside: a balloon, not a patch of light drawing (a hat, a face)
            closed = (np.bincount(ll[enc], minlength=nl) >= 0.9 * sl[:, cv2.CC_STAT_AREA]) & \
                (sl[:, cv2.CC_STAT_HEIGHT] >= 4)
            closed[0] = False
            closed_most = max(closed_most, int(closed.sum()))
            # ... unless its paper is a stroke: nowhere wider than STROKE_PAPER times what it holds is high. A balloon's
            # paper is wider than its letters are high somewhere (its margins, the space between words); a big outlined
            # letter's light fill on paper of the fill's colour (or a dark outline round light letters, of the box's
            # commonest colour) is a stroke round the letter's inner outline (or the letters). Taken for balloons, only
            # those strokes went: the outline or the letters stayed, half the word left under the new letters. Such a
            # piece is none of this path's (its box goes the other ways: LaMa)
            hh = [int(h) for h in sl[1:, cv2.CC_STAT_HEIGHT] if h >= 4]
            if hh and 2 * cv2.distanceTransform(P.astype(np.uint8), cv2.DIST_L2, 5).max() < \
                    STROKE_PAPER * np.median(hh):
                stroke = True
            reg |= filled
            hts += hh
    if not reg.any() or stroke or closed_most < (BALLOON_LETTERS if need is None else need):
        return None
    lh = max(5, int(np.median(hts))) if hts else k   # the letters' height
    # letter-sized ink blobs on the paper's rim (a line close under the outline, its letters split off the paper)
    nb, lb, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    on = np.zeros(nb, bool)
    on[np.unique(lb[dilate(reg, 1) & ink])] = True
    on[0] = False
    on &= (st[:, 2] <= 2 * lh) & (st[:, 3] <= 2 * lh)
    on[np.unique(np.concatenate([lb[0], lb[-1], lb[:, 0], lb[:, -1]]))] = False
    reg |= dilate(on[lb], 1)
    # letters drawn into the outline (a line right under it: neither holes nor blobs of their own): on each row, a gap
    # of at most four letter heights between the balloon's paper on both sides, with paper between the letters (a notch
    # of drawing between two spikes of a burst holds none)
    pap_s = np.abs(sub - paper).sum(axis=2) < 60
    for yy in np.nonzero(reg.any(axis=1))[0]:
        xs = np.nonzero(reg[yy])[0]
        gaps = np.nonzero((np.diff(xs) > 1) & (np.diff(xs) <= max(4 * lh, 3 * k)))[0]
        for i in gaps:
            if pap_s[yy, xs[i] + 1:xs[i + 1]].mean() >= 0.25:
                reg[yy, xs[i]:xs[i + 1]] = True
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = reg
    return out


def letters_on_paper(im, box, tm, kept):
    """A piece with no balloon whose letters sit on plain paper that is not closed within reach (a burst open to the
    gutter, a caption on the page whose mask covers its box): the letters alone. In the box (+ a third of its short side:
    letters the box cuts): paper = its commonest colour; letters = blobs of ink (> 90 off it) touching the piece's text
    mask `tm`, not touching the window's edge (an outline, the frame, art running on; a letter joined to such a line at a
    thin point is split off it) nor kept text, at most 1.6 x the
    median blob size; the paper just around them (1 … 3 px) must be plain (90 % within 40). Blobs touching kept text
    are the kept piece's letters: never erased, not counted as ground, tone or ink left. -> (letters grown by 2 px,
    paper colour, the ink under `tm` that is neither letters nor edge-touching lines, grown by 2 px: still LaMa's) or
    None."""
    import cv2
    H, W = tm.shape
    g = max(4, int(0.3 * min(box[2] - box[0], box[3] - box[1])))
    x0, y0 = max(0, int(box[0]) - g), max(0, int(box[1]) - g)
    x1, y1 = min(W, int(box[2]) + g), min(H, int(box[3]) + g)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    sub = im[y0:y1, x0:x1].astype(np.int32)
    q = sub.reshape(-1, 3) >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    paper = np.median(sub.reshape(-1, 3)[key == vals[cnt.argmax()]], axis=0)
    if (np.abs(sub - paper).sum(axis=2) < 60).mean() < 0.5:   # no paper the letters sit on (outlined letters, art)
        return None
    ink = np.abs(sub - paper).sum(axis=2) > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    hit = np.zeros(n, bool)
    hit[np.unique(lab[tm[y0:y1, x0:x1] & ink])] = True
    hit[0] = False
    edge = np.zeros(n, bool)
    edge[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = True
    ok = hit & ~edge
    kp = np.zeros(n, bool)
    if kept is not None:
        kp[np.unique(lab[kept[y0:y1, x0:x1]])] = True
        kp[0] = False
        ok &= ~kp
    area = st[:, cv2.CC_STAT_AREA]
    big = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    sig = ok & (area >= max(6, 0.05 * area[ok].max())) if ok.any() else ok
    cap = 1.6 * np.median(big[sig]) if sig.any() else 0.6 * max(box[2] - box[0], box[3] - box[1])
    ok &= (big <= cap) & sig.any()
    # letters that touch the outline at a point (a burst's spike against the "!": the word stayed) are one
    # blob with it: a blob reaching the window's edge is split where it is thin (eroded by 1 px); its parts that lie
    # within the piece's box, away from the window's edge and letter-sized, are letters (grown back within the blob)
    joined = np.zeros(sub.shape[:2], bool)
    split = np.zeros(sub.shape[:2], bool)
    ib = np.zeros(sub.shape[:2], bool)
    ib[max(0, int(box[1]) - y0 - 2):int(box[3]) - y0 + 2, max(0, int(box[0]) - x0 - 2):int(box[2]) - x0 + 2] = True
    for i in np.nonzero(hit & edge & ~kp)[0]:
        blob = lab == i
        core = cv2.erode(blob.astype(np.uint8), np.ones((3, 3), np.uint8))
        m, cl, cs, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
        cedge = np.zeros(m, bool)
        cedge[np.unique(np.concatenate([cl[0], cl[-1], cl[:, 0], cl[:, -1]]))] = True
        inb_ = np.bincount(cl[ib], minlength=m)
        good = (~cedge & (inb_ >= 0.9 * cs[:, cv2.CC_STAT_AREA]) & (cs[:, cv2.CC_STAT_AREA] >= 6)
                & (np.maximum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) + 2 <= cap))
        good[0] = False
        if good.any():
            split |= dilate(good[cl], 2) & blob
            joined |= blob
    if not ok.any() and not split.any():
        return None
    let = ok[lab] | split
    # the letters found must be most of the ink under the piece's mask: outlined letters (the "ink" is their outline,
    # joined to a frame or to art) or letters on screentone (the dots chain them to the window's edge) leave most of
    # it, and filling the few found would leave the rest unerased (it is LaMa's then, the whole mask)
    tink = tm[y0:y1, x0:x1] & ink
    if (let & tink).sum() < 0.7 * tink.sum():
        return None
    # a kept piece's letters under this piece's mask (a box-shaped mask reaching into the kept line below it) are
    # neither this piece's ground nor ink to hand to LaMa: with them counted the plain cloth around the letters was
    # "not paper", the whole box went to LaMa, and LaMa drew the kept letters' colour on into the hole
    theirs = dilate(kp[lab], 2)
    # and the ground under the rest of the mask must be that paper too: letters running from white paper onto
    # screentone keep their outlines on the tone (one blob with its dots), which a fill of the found ones left
    gr = dilate(tm[y0:y1, x0:x1], 2) & ~dilate(let, 2) & ~theirs
    if gr.sum() >= 50 and (np.abs(sub[gr] - paper).sum(axis=1) < 40).mean() < 0.85:
        return None
    ring = dilate(let, 3) & ~dilate(let, 1) & ~(joined & ~split)   # the outline they touch is no paper
    if ring.sum() < 30 or np.percentile(np.abs(sub[ring] - paper).sum(axis=1), 90) >= 40:
        return None
    rest = hit & ~ok & ~edge & ~kp
    # the letters' soft edge or glow (a faint ghost was left): paper-off pixels (> 24) close to them, not
    # near any other ink (art, the rest of the lettering stays LaMa's)
    halo = dilate(let, 6) & (np.abs(sub - paper).sum(axis=2) > 24) & ~dilate(ink & ~let, 2)
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = (dilate(let, 2) | dilate(halo, 1)) & ~(joined & ~split)
    left = np.zeros((H, W), bool)
    left[y0:y1, x0:x1] = dilate(rest[lab], 2)
    gnd = sub.copy()
    gnd[theirs] = paper   # (the kept piece's letters beside the mask are no tone either)
    left[y0:y1, x0:x1] |= on_tone(gnd, paper, tm[y0:y1, x0:x1] | let, max(8, int(cap / 1.6)) if cap else 16)
    col = np.median(sub[ring], axis=0)
    # (a wide soft edge tints the ring: filled with that tint the letters stood on the paper as a ghost of themselves. The even
    # paper a little farther off is the colour then)
    far = dilate(let, 9) & ~dilate(let, 4) & ~dilate(ink, 3) & ~theirs
    if far.sum() >= 50:
        past = np.median(sub[far], axis=0)
        if np.abs(past - col).sum() >= GHOST and np.percentile(np.abs(sub[far] - past).sum(axis=1), 90) < GHOST:
            col = past
    return out, col.astype(np.uint8), left


GROUND_FAR = 0.25    # letters_on_ground: so far from the letters, in their size, a ground still lies round them, their outline does not


def letters_on_ground(im, box, tm, avoid):
    """A piece whose box stands on one even colour (box_ground) beside other grounds or drawn lines, so that none of the ways above reads
    its paper: the letters that stand free on that ground, in its colour; all else under the mask `tm` stays as drawn (the eraser model got
    the whole box). None where a letter hangs on the drawing, or on what must stay (`avoid`).
    -> (rows, columns), pixels to paint there, their colours; or None."""
    import cv2
    col = box_ground(im, tm, box)
    if col is None:
        return None
    ys, xs = _span(tm)
    m = 8 + min(ys[-1] - ys[0], xs[-1] - xs[0]) // 2
    z = np.s_[max(0, ys[0] - m):ys[-1] + m + 1, max(0, xs[0] - m):xs[-1] + m + 1]
    t, sub = tm[z], im[z].astype(np.int32)
    off = np.abs(sub - col).sum(axis=2)
    ink = off > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    size, inside, side = np.bincount(lab.ravel(), minlength=n), np.bincount(lab[t], minlength=n), st[:, 2:4].max(axis=1)
    let = inside >= 0.7 * size
    let[0] = False
    if let.any():   # (and a dot right at the mask's edge, of an i, of a reading aid: the mask is grown for the erase, over it too; not a neighbour's. So does a
        # thin last letter, an l, which the box cuts in two; a wide one cut in two: more of the text can lie past the box)
        much = np.percentile(side[let], 75)
        dot = (np.bincount(lab[dilate(t, 3)], minlength=n) >= 0.7 * size) & (side <= np.where((inside >= 0.3 * size) & (st[:, 2:4].min(axis=1) <= 0.4 * much), 1.2, 0.25) * much) \
            & (np.bincount(lab[dilate(avoid[z], 3)], minlength=n) == 0)
        for i in np.flatnonzero(dot & ~let):
            let[i] = i > 0 and np.median(off[dilate(lab == i, 2) & ~ink]) < FLAT_NEAR   # (on the letters' ground, no bit of a line on another)
        # (as large as a letter, cut by the mask's rim, on their ground and no other piece's: the box is too small for its text, that letter stood there alone)
        half = ~let & (side <= 1.2 * much) & (side > 0.25 * much) & (inside > 0) & (np.bincount(lab[dilate(avoid[z], 3)], minlength=n) == 0)
        half[np.unique(np.concatenate([[0], lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False
        if any(np.median(off[dilate(lab == i, 2) & ~ink]) < FLAT_NEAR for i in np.flatnonzero(half)):
            return None
    for e in (lab[0], lab[-1], lab[:, 0], lab[:, -1]):
        let[e] = False
    let[0] = False
    mine = let[lab]
    # (pale letters: only their strongest part is ink here, the rest of each stayed on the painted ground)
    if mine.sum() < 30 or np.median(off[mine]) < 120:
        return None
    hull = np.zeros(t.shape, np.uint8)
    cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(mine)[:, ::-1].astype(np.int32)), 1)
    rest = ink & ~mine
    if (rest & (hull > 0) & t).sum() > 0.05 * mine.sum() or (dilate(mine, 3) & avoid[z]).any():
        return None
    # (what stays only reaches in from the mask's edge, a frame's line: deeper in it is a letter that hangs on the drawing)
    depth = cv2.distanceTransform(np.pad(t, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
    if (depth[rest & t] > 0.2 * min(ys[-1] - ys[0] + 1, xs[-1] - xs[0] + 1)).any():
        return None
    # (the light outline of dark letters is as even, but ends close by them: it stayed, a blot of their shape. A ground runs on round them)
    st = cv2.connectedComponentsWithStats(mine.astype(np.uint8), connectivity=8)[2]
    n, lab = cv2.connectedComponents((off < FLAT_NEAR).astype(np.uint8), connectivity=4)
    by = np.bincount(lab[dilate(mine, 3) & ~mine], minlength=n)
    by[0] = 0
    much, d = np.percentile(st[1:, 2:4].max(axis=1), 75), cv2.distanceTransform((~mine).astype(np.uint8), cv2.DIST_L2, 3)
    past = (d > GROUND_FAR * much) & (d <= GROUND_FAR * much + max(2, 0.1 * much))
    if (past & (lab == by.argmax())).sum() < 0.5 * past.sum():
        return None
    # (something faint that runs on from a letter, a streak of light, is drawing: it would end at the letters)
    n, lab = cv2.connectedComponents((off > FLAT_NEAR).astype(np.uint8), connectivity=8)
    on = np.zeros(n, bool)
    on[np.unique(lab[mine])] = True
    if (on[lab] & (lab > 0) & ~dilate(mine, 6)).sum() > 0.05 * mine.sum():
        return None
    go = (dilate(mine, 2) | dilate(mine, 5) & (off > GHOST)) & ~dilate(rest, 1)
    ring = dilate(go, 3) & ~go & ~dilate(rest, 2)
    if ring.sum() < 50 or (off[ring] < FLAT_NEAR).mean() < EVEN_PAPER:
        return None
    clean = (off < FLAT_NEAR) & ~dilate(ink, 3) & ~avoid[z]
    return z, go, paper_near(sub, clean, col, 31)


def line_ends(im, paper, letters, box, avoid):
    """The end or the start of a line that the finder's box cuts off (the last word of one line, the last letter of the next stood on
    beside the new text). `letters`: what letters_on_paper took, on the paper colour `paper`. Marks past the box `box` go with them
    when they go on a line of theirs: as high as its letters and level with one, no more than a space away, in their ink, with strokes
    as thin (an eye beside words on a white face, a heart after them stay), with the paper all round, no `avoid` (other texts,
    balloons); with their dots and accents. More of them than half of what is in the box: that is no cut line, nothing.
    -> HxW bool (grown by 2 px) or None."""
    import cv2
    H, W = letters.shape
    x0, y0, x1, y1 = [int(v) for v in box]
    g = int(np.clip(1.5 * min(x1 - x0, y1 - y0), 24, 400))
    z = np.s_[max(0, y0 - g):min(H, y1 + g), max(0, x0 - g):min(W, x1 + g)]
    sub = im[z].astype(np.int32)
    off = np.abs(sub - np.asarray(paper, np.int32)).sum(axis=2)
    ink = off > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area, wide, high = st[:, cv2.CC_STAT_AREA], st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]
    own = np.bincount(lab[letters[z]], minlength=n) >= 0.8 * area
    own[0] = False
    if own.sum() < 3:
        return None
    main = own & (area >= 0.3 * np.median(area[own]))
    size, core = float(np.median(high[main])), main[lab] & (off > 200)
    if size < 8 or not core.any():
        return None
    col = np.median(sub[core], axis=0)
    deep = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)

    def thick(i):
        x, y, w, h = st[i, :4]
        return float(deep[y:y + h, x:x + w][lab[y:y + h, x:x + w] == i].max())

    most = 1.5 * max(thick(i) for i in np.flatnonzero(main)) + 0.5
    bad = np.zeros(n, bool)
    bad[np.unique(lab[avoid[z]])] = True
    for e in (lab[0], lab[-1], lab[:, 0], lab[:, -1]):
        bad[np.unique(e)] = True
    cand = []
    for i in np.flatnonzero(~own & ~bad & (high >= 0.6 * size) & (high <= 1.5 * size) & (wide <= 4 * size) & (wide >= 0.1 * size)):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 5):y + h + 5, max(0, x - 5):x + w + 5]
        c = lab[win] == i
        d, ring = off[win][c], dilate(c, 3) & ~c & ~dilate(own[lab[win]], 1)
        if thick(i) <= most and np.abs(np.median(sub[win][c][d >= np.percentile(d, 60)], axis=0) - col).sum() <= 110 and ink[win][ring].sum() <= 0.35 * ring.sum():
            cand.append(i)
    got, line = [], list(np.flatnonzero(main))
    for _ in range(40):
        new = [i for i in cand if i not in got and any(
            min(st[i, 1] + high[i], st[j, 1] + high[j]) - max(st[i, 1], st[j, 1]) >= 0.6 * min(high[i], high[j])
            and max(st[i, 0], st[j, 0]) - min(st[i, 0] + wide[i], st[j, 0] + wide[j]) <= 1.1 * size for j in line)]
        if not new:
            break
        got += new
        line += new
    if not got or area[got].sum() > 0.5 * area[own].sum():
        return None
    for i in np.flatnonzero(~own & ~bad & (high < 0.6 * size) & (wide < size)):   # (their dots and accents)
        if any(st[j, 0] - 0.2 * size <= st[i, 0] + wide[i] / 2 <= st[j, 0] + wide[j] + 0.4 * size and st[j, 1] - 0.5 * size <= st[i, 1] + high[i] / 2 <= st[j, 1] + high[j] + 0.2 * size for j in got):
            got = got + [i]
    out = np.zeros((H, W), bool)
    out[z] = dilate(np.isin(lab, got), 2) & ~avoid[z]
    return out


HALF_REST = 4   # (rests_of_letters: so many px of a letter's core that still stand)


def half_letters(im, going, tm, box, n, avoid):
    """Letters of a piece off balloons that its text mask `tm` marks and the erase (`going`: every pixel it changes) would take
    a part of only: a caption's last column of one letter, which the finder's box stands beside. The rest of it stood on the
    clean page as a speck. Only a blob in the ink of the piece's letters that stands alone on plain paper, no larger than they
    are (`n` of them in its `box`), and not on `avoid` (kept text, other pieces' boxes, balloons). -> (those letters, grown by 2 px, the
    paper's colour) or None."""
    import cv2
    ys, xs = _span(tm)
    if not len(ys):
        return None
    size = max(8.0, ((box[2] - box[0]) * (box[3] - box[1]) / (max(1, n) * 1.25)) ** 0.5, letter_size(im, tm) or 0)
    g, (H, W) = int(2 * size), tm.shape
    y0, y1, x0, x1 = max(0, ys.min() - g), min(H, ys.max() + 1 + g), max(0, xs.min() - g), min(W, xs.max() + 1 + g)
    z = np.s_[y0:y1, x0:x1]
    sub, go, own = im[z].astype(np.int32), going[z], tm[z]
    q = sub.reshape(-1, 3) >> 4
    vals, cnt = np.unique((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], return_inverse=True, return_counts=True)[1:]
    paper = np.median(sub.reshape(-1, 3)[vals == cnt.argmax()], axis=0)
    off = np.abs(sub - paper).sum(axis=2)
    num, lab, st, _ = cv2.connectedComponentsWithStats((off > 90).astype(np.uint8), connectivity=8)
    area = st[:, cv2.CC_STAT_AREA]
    taken, marked = (np.bincount(lab[m], minlength=num) for m in (go, own))
    ok = (taken > 0) & (taken < area) & (marked >= HALF_MARKED * area) & (area >= 12) \
        & (np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= 1.6 * size)
    ok[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1], lab[avoid[z]]]))] = False
    ok[0] = False
    out, cols = np.zeros((H, W), bool), []
    ink = np.median(sub[own & (off > 90)], axis=0) if ok.any() else None
    for i in np.nonzero(ok)[0]:
        blob = lab == i
        if np.abs(np.median(sub[blob], axis=0) - ink).sum() > HALF_INK:   # (a drawing beside the letters)
            continue
        ring = dilate(blob, 5) & ~dilate(blob, 2) & ~(dilate(off > 90, 2) & ~dilate(blob, 2))
        if ring.sum() < 0.6 * (dilate(blob, 5) & ~dilate(blob, 2)).sum() or np.percentile(np.abs(sub[ring] - np.median(sub[ring], axis=0)).sum(axis=1), 90) >= 60:
            continue
        out[z] |= dilate(blob, 2)
        cols.append(sub[ring])
    return (out & ~avoid, np.median(np.concatenate(cols), axis=0).astype(np.uint8)) if cols else None


def rests_of_letters(im, out, tm, inb, kept):
    """The check on the finished erase `out`, for a piece in a balloon: letters of which the larger part went and a bit still stands. On a
    white balloon drawn without an outline the art beside it is ink as well, so the end of a line's last letter there counted as the
    drawing and stood beside the new words. A mark in the ink of the piece's strongest strokes (its core: the art is paler), wholly
    under its text mask `tm`, a fifth of it or more on the balloon, no larger than the letters that went whole, half of it or more gone. The rest goes too, with its soft edge: on the
    balloon's map `inb` in the paper's colour, past it in the colours past it. Painted on `out`. -> how many px."""
    import cv2
    H, W = tm.shape
    ys, xs = _span(tm)
    if not len(ys) or not (tm & inb).any():
        return 0
    z = np.s_[max(0, ys.min() - 8):min(H, ys.max() + 9), max(0, xs.min() - 8):min(W, xs.max() + 9)]
    sub, on, t = im[z].astype(np.int32), inb[z], tm[z]
    paper = map_paper(im, inb)
    diff = np.abs(sub - paper).sum(axis=2)
    ink = t & on & (diff > 90)
    if ink.sum() < 12:
        return 0
    strong = float(np.percentile(diff[ink], 98))
    col = np.median(sub[ink & (diff >= 0.75 * strong)], axis=0)
    core = (diff > max(90, 0.5 * strong)) & (np.abs(sub - col).sum(axis=2) <= max(90, 0.4 * strong))
    stands = core & (out[z] == im[z]).all(axis=2)   # (never painted; a dark smear of the eraser's own over a letter is no rest of it)
    if not stands.any():
        return 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(core.astype(np.uint8), connectivity=8)
    area, long = st[:, cv2.CC_STAT_AREA], np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    left, under, no, there = (np.bincount(lab[m], minlength=n) for m in (stands, dilate(t, 2), kept[z], on))
    ok = (area >= 12) & (under >= 0.9 * area)
    ok[0] = False
    whole = ok & (left == 0)
    half = ok & (left >= HALF_REST) & (left <= 0.5 * area) & (no == 0) & (there >= 0.2 * area)   # (wholly beside the balloon: the drawing's)
    if not half.any() or whole.sum() < 3:
        return 0
    half &= long <= 1.3 * np.percentile(long[whole], 90)
    if not half.any():
        return 0
    rest = dilate(half[lab] & stands, 2)
    # (... and what was painted right beside it, past the map or as a smear on the paper: it was painted from the black of that rest)
    smear = ~on | (np.abs(out[z].astype(np.int32) - paper).sum(axis=2) > 12)
    rest |= dilate(rest, max(4, int(0.4 * np.median(long[whole])))) & smear & (out[z] != im[z]).any(axis=2)
    rest &= ~kept[z]
    pic = out[z].copy()
    if (rest & ~on).any():   # (the art's colours only, not the paper's: the balloon keeps its edge)
        art = cv2.inpaint(pic, (dilate(rest, 1) | on).astype(np.uint8), 3, cv2.INPAINT_TELEA)
        pic[rest & ~on] = art[rest & ~on]
    pic[rest & on] = np.clip(np.round(paper), 0, 255).astype(np.uint8)
    out[z] = pic
    return int(rest.sum())


def invented_ink(out, todo):
    """The check on the eraser model: marks it drew by itself (strokes, an arrow, a line, from what it saw farther off) where letters
    stood on plain paper. A region of `todo` (what it painted) with one even colour all round it can hold nothing but that paper; of
    the ink in it only what runs on past it (a drawn line the letters crossed, also a pale one) is the picture's. Painted on `out`:
    the paper beside it over each other mark with its soft edge. The rest stays as the model painted it."""
    import cv2
    H, W = todo.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(todo.astype(np.uint8), connectivity=8)
    for i in range(1, n):
        x, y, w, h = st[i, :4]
        z = np.s_[max(0, y - 12):min(H, y + h + 12), max(0, x - 12):min(W, x + w + 12)]
        c, sub = lab[z] == i, out[z].astype(np.int32)
        ring = dilate(c, 8) & ~dilate(todo[z], 2)
        if ring.sum() < 50:
            continue
        paper = np.median(sub[ring], axis=0)
        off = np.abs(sub - paper).sum(axis=2)
        if not (off[c] > 90).any() or (off[ring] < 40).mean() < PLAIN_ROUND:
            continue
        # (a mark with all that is paler and joined to it, down to the paper's own unevenness)
        soft = min(60.0, max(24.0, 1.5 * float(np.percentile(off[ring], 95))))
        m, il = cv2.connectedComponents((off > soft).astype(np.uint8), connectivity=8)
        mark = np.bincount(il[c & (off > 90)], minlength=m) >= INVENTED
        mark[0] = False
        mark[np.unique(il[~c])] = False
        if mark.any():
            go = dilate(mark[il], 3) & c
            clean = (off < 40) & ~dilate(todo[z], 2)
            out[z][go] = paper_near(sub, clean, paper, max(15, int(0.3 * min(w, h))) | 1)[go]


def drawn_on_paper(im, out, todo, inb, med):
    """The same check inside a balloon or a drawn box on plain paper `med` (its map `inb`). Letters that touch its line are the model's
    (still_ink), and it drew thin lines on from them. Where the source `im` shows the bare paper, paper is; and so it is farther in than a
    drawn line is thick, but for what goes on there into what was never painted (a drawing). Painted on `out`; only inside a
    drawn line, not where a drawn stroke reaches in. -> how many px."""
    import cv2
    ys, xs = _span(inb)
    if not len(ys):
        return 0
    z = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    b, t, sub = inb[z], (todo & inb)[z], out[z].astype(np.int32)
    off = np.abs(sub - med).sum(axis=2)
    ink = (off > 60) & b
    if (ink & t).sum() < INVENTED:
        return 0
    was = np.abs(im[z].astype(np.int32) - med).sum(axis=2)
    bare = was < FLAT_NEAR
    # (a balloon that only ends where the art begins has no line to go by: paper cut steps into the edge the model had drawn)
    w = np.s_[max(0, ys[0] - 4):ys[-1] + 5, max(0, xs[0] - 4):xs[-1] + 5]
    edge = inb[w] & dilate(~np.pad(inb[w], 1), 1)[1:-1, 1:-1]
    line = dilate(np.abs(im[w].astype(np.int32) - med).sum(axis=2) > 400, 4)
    if line[edge].mean() < 0.9:
        return 0
    k = 2 * LINE_W + 1
    deep = cv2.erode(np.pad(b, 1).astype(np.uint8), np.ones((k, k), np.uint8))[1:-1, 1:-1] > 0
    # (a stroke that reaches in from the edge, a spike of a loud balloon, a line of the drawing: what the model drew is theirs)
    stands = (was > 60) & b & ~t & (out[z] == im[z]).all(axis=2)   # (not a letter's stem the fill took)
    n, lab = cv2.connectedComponents(stands.astype(np.uint8), connectivity=8)
    if len(np.intersect1d(lab[deep], lab[b & ~deep])) > 1:   # (one of them is 0, the paper)
        return 0
    n, lab = cv2.connectedComponents((ink & deep).astype(np.uint8), connectivity=8)
    drawn = np.zeros(n, bool)
    drawn[np.unique(lab[ink & deep & ~t])] = True
    mark = ink & t & (bare | deep & ~drawn[lab])
    if mark.sum() < INVENTED:
        return 0
    go = dilate(mark, 2) & t & (bare | deep) & ~dilate(drawn[lab] & (lab > 0), 1)
    # (and the crumbs left of it by the line that hang on nothing drawn)
    n, lab = cv2.connectedComponents((ink & ~go).astype(np.uint8), connectivity=8)
    crumb = np.bincount(lab[~t], minlength=n) == 0
    crumb[0] = False
    go |= dilate(crumb[lab], 1) & t
    clean = b & ~t & (off < FLAT_NEAR)
    out[z][go] = paper_near(sub, clean, med, max(15, int(0.3 * min(b.shape))) | 1)[go]
    return int(go.sum())


MARK_STRONG = 110    # marks_beside: a mark at least so far off the ground (fainter ones: pieces of pale lines the letters crossed)
MARK_LONG = 6        # ... no longer than so many letters


def marks_beside(im, out, tlab, b, kept):
    """The check on the finished erase `out`, for one piece `b`: marks beside its letters. The finder's box often cuts the letters at
    its edge (a line's last letter, the top of a heading): their rest stood there, or the eraser model drew it on as a dark smear,
    beside the new words. A mark alone on even ground, where letters of this piece went, no larger than they are: new, or the rest of
    a letter of which a fifth or more went (a third, where most of the mark stood there). What stood there before and is no such letter's,
    or has others like it farther off (rain, grass), and what goes on into the picture (a drawn line), stays; so does everything on uneven
    ground. Painted on `out`: the ground beside it. -> how many px."""
    import cv2
    x0, y0, x1, y1 = (int(v) for v in b["bbox"])
    m = 24 + int(0.5 * max(x1 - x0, y1 - y0))
    oy, ox = max(0, y0 - m), max(0, x0 - m)
    z = np.s_[oy:max(0, y1 + m), ox:max(0, x1 + m)]
    tm = tlab[z] == b["id"]
    n_px, chars = int(tm.sum()), sum(not ch.isspace() for ch in b.get("src") or "")
    if n_px < 20 or not chars:
        return 0
    st = cv2.connectedComponentsWithStats((tm & (np.abs(im[z].astype(np.int32) - out[z]).sum(axis=2) > 120)).astype(np.uint8), connectivity=8)[2][1:]
    if not len(st):
        return 0
    # (a letter's side: the piece's short side, or less where it holds several lines; and no more than the strokes that went say: a box may
    # be far larger than its one word, and a drawn frame round that would pass for a letter)
    long = np.repeat(np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]), st[:, cv2.CC_STAT_AREA])
    size = float(max(6.0, min(*cv2.minAreaRect(np.argwhere(tm)[:, ::-1].astype(np.float32))[1], 1.35 * np.sqrt(n_px / chars), 1.7 * np.median(long))))
    ys, xs = _span(tm)
    g, (H, W) = int(1.5 * size) + 20, tlab.shape
    y0, y1, x0, x1 = max(0, oy + int(ys[0]) - g), min(H, oy + int(ys[-1]) + g + 1), max(0, ox + int(xs[0]) - g), min(W, ox + int(xs[-1]) + g + 1)
    z = np.s_[y0:y1, x0:x1]
    t, no, pic = tlab[z] == b["id"], kept[z], np.ascontiguousarray(out[z])
    s, c = im[z].astype(np.int32), pic.astype(np.int32)
    # the ground now: the median of what lies round each pixel, three letters wide
    f = min(1.0, 16.0 / size)
    small = cv2.resize(pic, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else pic
    small = cv2.medianBlur(np.ascontiguousarray(small), max(5, int(3 * size * f) | 1))
    ground = cv2.resize(small, (t.shape[1], t.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.int32)
    changed, off, was = np.abs(s - c).sum(axis=2), np.abs(c - ground).sum(axis=2), np.abs(s - ground).sum(axis=2)
    went = (was > 120) & (changed > 60)   # (ink of the picture that is gone)
    sel = went & t
    if sel.sum() < 12:
        return 0
    n, lab, st, _ = cv2.connectedComponentsWithStats((off > 45).astype(np.uint8), connectivity=8)
    side = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    mark = (np.bincount(lab[off > 75], minlength=n) >= 5) & (side <= MARK_LONG * size)   # (specks stay: a thin line's dashes look the same)
    mark &= np.bincount(lab[dilate(t, max(3, int(0.5 * size)))], minlength=n) > 0
    mark[0] = False
    # (what stood there before: the rests in real pages are no longer than a letter; an underline or a frame is, or goes round the words)
    for i in np.flatnonzero(mark & (np.bincount(lab[changed == 0], minlength=n) > 0.4 * st[:, cv2.CC_STAT_AREA])):
        x, y, w, h = st[i, :4]
        mark[i] = side[i] <= 1.5 * size and sel[y:y + h, x:x + w].sum() <= 0.5 * sel.sum()
    if not mark.any():
        return 0
    # (a drop, a blade of grass, a stroke of rain that the box cut, or that the eraser drew again, has others like it farther off)
    like = _marks_like(s, c, ground, was, (changed == 0) & ~dilate(t, 3) & (tlab[z] == 0), 2 * size)
    for i in np.flatnonzero(mark):
        mark[i] = like(lab == i) < 2
    if not mark.any():
        return 0
    # the picture's letters of this piece's colour, each with its parts: those of which a fifth or more went (not one that reaches past
    # the piece by most of a letter: speed lines through the words)
    ink, top = s[sel], float(np.percentile(was[sel], 98))
    tone = np.median(ink[was[sel] >= 0.7 * top], axis=0)
    if (np.abs(ink - tone).sum(axis=1) < 150).mean() < 0.5:   # (dark strokes of a drawing under paler letters: the colour most of it has)
        tint = (ink // 32) @ np.array([64, 8, 1])
        tone = np.median(ink[tint == np.bincount(tint).argmax()], axis=0)
    near = np.abs(s - tone).sum(axis=2) < 150
    k, sl = cv2.connectedComponents(dilate(near, max(1, round(0.06 * size))).astype(np.uint8), connectivity=8)
    share = np.bincount(sl[near & went], minlength=k) / np.maximum(1, np.bincount(sl[near], minlength=k))
    gone = share >= 0.2
    gone[sl[near & ~dilate(t, max(6, int(0.8 * size)))]] = False
    gone[0] = False
    own, strict = dilate(gone[sl], 3), dilate((gone & (share >= 0.35))[sl] & near, 2)
    while True:   # (the ground round a mark is read without the other marks; one of them found to be the picture's: once more)
        before, go = mark.copy(), np.zeros(t.shape, bool)
        for i in np.flatnonzero(before):
            x, y, w, h = st[i, :4]
            q = np.s_[max(0, y - 16):y + h + 16, max(0, x - 16):x + w + 16]
            one = lab[q] == i
            area = _mark_area(one, dilate(before[lab[q]] & ~one, 2), c[q], changed[q] == 0, went[q], own[q], strict[q])
            if area is None or (area & no[q]).any():
                mark[i] = False
            else:
                go[q] |= area
        if (mark == before).all():
            break
    if not go.any():
        return 0
    clean = (off < 30) & ~dilate(go, 2)
    for i in np.flatnonzero(mark):
        x, y, w, h = st[i, :4]
        q = np.s_[max(0, y - 16):y + h + 16, max(0, x - 16):x + w + 16]
        at = go[q] & dilate(lab[q] == i, 16)
        if clean[q].any():
            out[z][q][at] = paper_near(c[q], clean[q], np.median(c[q][clean[q]], axis=0), 31)[at]
    return int(go.sum())


def _marks_like(s, now, ground, was, free, most):
    """-> a count for one mark of the page `now`: how many marks of the picture `s` are like it: its colour, on the same ground,
    half to five times its pixels, no longer than `most`, and nearly all of them `free` (never painted, off the piece, no letters of another)."""
    import cv2
    n, lab, st, _ = cv2.connectedComponentsWithStats((was > 75).astype(np.uint8), connectivity=8)
    px = st[:, cv2.CC_STAT_AREA]
    ok = (np.bincount(lab[free], minlength=n) >= 0.9 * px) & (np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= most)
    ok[0] = False
    col, on = (np.stack([np.bincount(lab.ravel(), v[..., i].ravel(), n) for i in range(3)], axis=1)[ok] / px[ok, None] for v in (s, ground))
    px = px[ok]

    def like(one):
        a = one.sum()
        return int(((px >= 0.5 * a) & (px <= 5 * a) & (np.abs(col - now[one].mean(axis=0)).sum(axis=1) < 150)
                    & (np.abs(on - ground[one].mean(axis=0)).sum(axis=1) < 60)).sum())
    return like


def _mark_area(one, others, c, stood, went, own, strict):
    """marks_beside's question to a single mark `one` (in its window): its pixels with the soft edge, or None where it is the
    picture's. `stood`: never painted; `own` / `strict`: the letters that went, with a wide and a narrow edge."""
    import cv2
    wide = dilate(one, 2)
    ring = dilate(one, 6) & ~wide & ~others
    if ring.sum() < 12 or not (wide & went).any():
        return None
    d = np.abs(c - np.median(c[ring], axis=0)).sum(axis=2)
    if np.percentile(d[one], 90) < MARK_STRONG or (d[ring] < 45).mean() < 0.93:
        return None
    old, size = one & stood, one.sum()   # (a smear of the eraser's keeps a wide edge; what mostly stood there has the letters' own colour)
    if (old & ~(own if old.sum() <= 0.4 * size else strict)).sum() > max(3, 0.05 * size):
        return None
    # with all that is paler and joined to it: where that goes on into what was never painted, it is a line of the picture
    _, pl = cv2.connectedComponents((d > max(18.0, 2 * float(np.percentile(d[ring], 75)))).astype(np.uint8), connectivity=8)
    whole = np.isin(pl, np.unique(pl[one & (pl > 0)])) & (pl > 0)
    if (whole & stood & ~own).sum() > max(4, 0.08 * size):
        return None
    return wide | dilate(whole, 1)


def on_tone(sub, paper, let, lsz):
    """Letters on plain paper that run onto screentone or art: the letter-sized squares (`lsz`) whose ground, up to
    half a letter around the letters `let`, is more than 15 % off the paper colour -> the letters there, grown by 4 px
    (their light halo with them). Those are LaMa's: a paper fill there left the halo as a flat blot on the tone."""
    gnd = dilate(let, max(8, lsz // 2)) & ~dilate(let, 2)
    offp = (np.abs(sub - paper).sum(axis=2) >= 40) & gnd
    toned = np.zeros(let.shape, bool)
    for ty in range(0, let.shape[0], lsz):
        for tx in range(0, let.shape[1], lsz):
            g = gnd[ty:ty + lsz, tx:tx + lsz].sum()
            if g >= 20 and offp[ty:ty + lsz, tx:tx + lsz].sum() > 0.15 * g:
                toned[ty:ty + lsz, tx:tx + lsz] = let[ty:ty + lsz, tx:tx + lsz]
    return dilate(toned, 4)


def still_ink(out, inb, mask, filled=None, line=None):
    """After a paper fill: the ink still drawn under the erase mask inside a balloon map (letters the fill did not take:
    chained to each other or to the outline by the grain of an old scan), as blobs wholly inside the map (one touching
    its edge is the outline or the frame) or touching its edge along less than LOOSE of their length, and any such ink under the
    mask 4 px or more inside the map. `filled`: the paper colour the balloon was filled with. `line`: the outline's pixels kept
    where the mask was cut at it (past_outline): no ink here and the map's edge, and what runs along it is a frame's or art.
    -> pixels to hand back to LaMa (grown by 2 px, within the map)."""
    import cv2
    if not (mask & inb).any():
        return np.zeros(inb.shape, bool)
    ys, xs = _span(inb)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    sin, msk = inb[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    ln = np.zeros(sin.shape, bool) if line is None else line[y0:y1, x0:x1] & sin
    c = out[y0:y1, x0:x1].astype(np.int32)
    off = sin & ~msk
    paper = np.median(c[off] if off.sum() >= 50 else c[sin], axis=0)
    framed = filled is not None and np.abs(paper - np.asarray(filled, np.int32)).sum() > 90
    if framed or line is not None:
        # off a mask that is the whole box, the map holds only its rim (a tag's frame, the cloth around it): not the
        # paper; against that colour the tag's clean ground was the "ink still drawn" and went to LaMa
        paper = np.asarray(filled, np.int32)
        framed = line is None
    ink = (np.abs(c - paper).sum(axis=2) > 90) & sin & ~ln
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    ok = np.zeros(n, bool)
    ok[np.unique(lab[msk & ink])] = True
    rim = sin & dilate(~sin, 2)
    rim[[0, -1], :] |= sin[[0, -1], :]
    rim[:, [0, -1]] |= sin[:, [0, -1]]
    ok[np.unique(lab[rim])] = False
    # ... and the letters that touch the edge: whole, never a part of one (not where the map's rim is a frame: see below)
    edge = dilate(np.pad(~sin | ln, 1, constant_values=True), 1)[1:-1, 1:-1] & ink
    deep = cv2.erode(np.pad(sin, 1).astype(np.uint8), np.ones((9, 9), np.uint8))[1:-1, 1:-1] > 0   # (off the box's edge too)
    area, w, h = st[:, cv2.CC_STAT_AREA], st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]
    touch, size = np.bincount(lab[edge], minlength=n), np.maximum(w, h)
    brief = touch < LOOSE * size
    # a letter the edge cuts: compact and in good part away from the edge (letters chained to an outline are not)
    brief |= (touch < 0.95 * size) & (area >= 0.45 * w * h) & (np.bincount(lab[ink & deep], minlength=n) >= 0.3 * area)
    if not framed:
        ok |= brief & (np.bincount(lab[msk & ink], minlength=n) >= 0.9 * area)
    along = np.zeros(n, bool)
    if line is not None:
        ok &= brief
        along = touch >= size
    ok[0] = False
    # and, of a blob that reaches the edge (letters chained into a line that touches it), the ink under the mask away
    # from the edge (not where the map's rim is a frame and the cloth beyond it: they reach as deep, and stay)
    res = np.zeros(inb.shape, bool)
    res[y0:y1, x0:x1] = dilate(ok[lab] | (ink & deep & msk & ~along[lab] & (not framed)), 2) & sin
    return res


def joined_letters(out, letters, allow, ssz, own_paper, redrawn=None):
    """After a paper fill: letters still drawn under the reader's text mask (`letters`, not grown) at a balloon's edge,
    joined to its outline (the first letters of lines were left where the balloon map stops short of the outline).
    Paper = `own_paper`, the colour the balloon was filled with, where the erased picture around the mask is about that;
    ink = more than 90 off it and off what lies around the mask (on a mask wider than its balloon that is the colour beyond:
    taken for the paper, it left spots of itself on clean paper); an ink blob the mask touches that
    lies 90 % under it (+2 px), away from the window's edge and letter-sized goes whole; any other is split where it is
    thin (eroded by 1 px) and its parts lying 90 % under the mask (+2 px), away from the window's edge,
    at most 1.6 letters (`ssz`) high and wide, are letters (grown back by 2 px within the blob), within `allow`. A long thin
    part (over 1.6 letters long, under a third of one thick) is a piece of the outline, not a letter, and so is ink that lies mostly in
    `redrawn` (what the eraser model painted off the balloon map: there it puts the outline back). But a blot or a short stroke
    that stands alone on the balloon's clean paper is what the model made of a letter: it is judged like one.
    -> (pixels, paper colour) or None."""
    import cv2
    if letters.sum() < 20 or not ssz:
        return None
    ys, xs = _span(letters)
    H, W = letters.shape
    g = int(ssz) + 4
    y0, y1, x0, x1 = max(0, ys.min() - g), min(H, ys.max() + 1 + g), max(0, xs.min() - g), min(W, xs.max() + 1 + g)
    c = out[y0:y1, x0:x1].astype(np.int32)
    lt = letters[y0:y1, x0:x1]
    ring = dilate(lt, 4) & ~dilate(lt, 1)
    if ring.sum() < 30:
        return None
    paper, about = np.asarray(own_paper, np.int32), np.median(c[ring], axis=0)
    if np.abs(about - paper).sum() > 90:
        # what lies around the mask is not the balloon's paper: a mask that is the whole box of a small paper box (a
        # light name tag sewn on dark cloth) has the cloth around it, and the tag's own ground, erased and clean,
        # was the one "letter" under the mask: the tag was painted over in the cloth's colour
        return None
    clean = np.abs(c - paper).sum(axis=2) <= 90
    ink = ~clean & (np.abs(c - about).sum(axis=2) > 90)
    n, lab = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    hit = np.unique(lab[lt & ink])
    near = dilate(lt, 2)
    res = np.zeros(lt.shape, bool)
    line = None if redrawn is None else redrawn[y0:y1, x0:x1]
    edge = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])).tolist())
    for i in hit[hit > 0]:
        blob = lab == i
        yb, xb = np.nonzero(blob)
        bh, bw = yb.max() - yb.min() + 1, xb.max() - xb.min() + 1
        if line is not None and line[yb, xb].mean() > 0.5:
            thick = 2 * cv2.distanceTransform(np.pad(blob, 1).astype(np.uint8), cv2.DIST_L2, 3).max()
            if i in edge or clean[dilate(blob, 3) & ~dilate(blob, 1)].mean() < 0.85 or max(bh, bw) > 2.5 * ssz and thick < ssz / 3:
                continue
        # letter-sized: the short side about a letter (ssz is the letters' short side), the long one a few letters
        if (i not in edge and (blob & near).sum() >= 0.5 * len(yb)
                and min(bh, bw) <= 1.6 * ssz and max(bh, bw) <= 4 * ssz):
            res |= blob   # a loose letter (or a thin one's piece) under the mask: whole
            continue
        core = cv2.erode(blob.astype(np.uint8), np.ones((3, 3), np.uint8))
        m, cl, cs, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
        if m <= 1:
            continue
        ok = ((np.bincount(cl[near], minlength=m) >= 0.9 * cs[:, cv2.CC_STAT_AREA]) & (cs[:, cv2.CC_STAT_AREA] >= 6)
              & (np.minimum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) + 2 <= 1.6 * ssz)
              & (np.maximum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) + 2 <= 4 * ssz))
        ok &= ((np.minimum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) + 2 >= ssz / 3)
               | (np.maximum(cs[:, cv2.CC_STAT_WIDTH], cs[:, cv2.CC_STAT_HEIGHT]) + 2 <= 1.6 * ssz))
        if line is not None:
            ok &= np.bincount(cl[line], minlength=m) <= 0.5 * cs[:, cv2.CC_STAT_AREA]
        ok[np.unique(np.concatenate([cl[0], cl[-1], cl[:, 0], cl[:, -1]]))] = False
        ok[0] = False
        if ok.any():
            res |= dilate(ok[cl], 2) & blob
    res &= allow[y0:y1, x0:x1]
    if not res.any():
        return None
    full = np.zeros((H, W), bool)
    full[y0:y1, x0:x1] = dilate(res, 1) & ~(ink & ~res)
    return full, np.clip(np.round(paper), 0, 255).astype(np.uint8)


def opened(a, k, op=2, shape=2):
    """A map opened (cv2.MORPH_OPEN = 2; or closed, MORPH_CLOSE = 3) with a disc (cv2.MORPH_ELLIPSE = 2; or a square,
    MORPH_RECT = 0) of radius `k`; its edge runs on past the crop."""
    import cv2
    e = cv2.getStructuringElement(shape, (2 * k + 1, 2 * k + 1))
    return cv2.morphologyEx(np.pad(a.astype(np.uint8), 2 * k, mode="edge"), op, e)[2 * k:-2 * k, 2 * k:-2 * k] > 0


def body_hull(inside, k):
    """The convex hull of a balloon's body: its inside without what is narrower than 2 k (a tail). A hull with the tail in it
    holds the outline and the art between the tail and the balloon. A body that fills nine tenths of the rectangle round it is
    a caption box: all its paper within that rectangle is body too (letters beside the tail's neck leave a corner narrower
    than 2 k). -> bool map (the crop's shape) or None."""
    import cv2
    pts = np.argwhere(opened(inside, k) | opened(inside, k, shape=0))[:, ::-1].astype(np.int32)   # (the square: a box's corners)
    if not len(pts):
        return None
    hull, pts = np.zeros(inside.shape, np.uint8), cv2.convexHull(pts)
    rect = cv2.minAreaRect(pts)
    if cv2.contourArea(pts) >= 0.9 * rect[1][0] * rect[1][1]:
        cv2.fillConvexPoly(hull, np.round(cv2.boxPoints(rect)).astype(np.int32), 1)
        more = np.argwhere((hull > 0) & opened(inside, max(1, k // 3)))[:, ::-1].astype(np.int32)
        pts = cv2.convexHull(np.concatenate([pts[:, 0], more]))
        hull[:] = 0
    cv2.fillConvexPoly(hull, pts, 1)
    return hull > 0


def box_body(inside, short):
    """A drawn box's body_hull without its tail, however wide that begins (`short`: the balloon's short side): its paper alone shows a
    box's shape, and the art in the corner beside the tail can be as dark as its letters. -> bool map, or None: this is no box."""
    import cv2
    for part in (0.3, 0.2):
        body = body_hull(inside, max(4, int(part * short)))
        if body is None or (inside & body).sum() < 0.9 * inside.sum():
            continue
        w, h = cv2.minAreaRect(np.argwhere(body)[:, ::-1].astype(np.float32))[1]
        if body.sum() >= BOX_FULL * (w + 1) * (h + 1):
            return body
    return None


def box_sides(inside, body):
    """The rectangle of a drawn box (`body`: its shape, box_body) with each side where the box's paper `inside` ends: the last row of
    it that fills SIDE of the side. A letter on the line cuts the shape short there, a wide tail makes it too long. -> bool map."""
    import cv2
    pts = np.argwhere(body)[:, ::-1].astype(np.float32)
    p = cv2.boxPoints(cv2.minAreaRect(pts))
    if min(abs(p[1] - p[0])) < UPRIGHT * max(abs(p[1] - p[0])):   # (a step in one side tips the smallest rectangle over)
        (x0, y0), (x1, y1) = pts.min(axis=0), pts.max(axis=0)
        p = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], np.float32)
    axes, size = [], []
    for q in (p[1], p[3]):
        size.append(max(1.0, float(np.hypot(*(q - p[0])))))
        axes.append((q - p[0]) / size[-1])
    pts = np.argwhere(inside)[:, ::-1] - p[0]
    at = [pts @ e for e in axes]
    ends = []
    for i in (0, 1):
        on = (at[1 - i] >= -1) & (at[1 - i] <= size[1 - i] + 1)
        row = np.floor(at[i][on]).astype(int)
        n = np.bincount(row - row.min()) if len(row) else np.zeros(1, int)
        full = np.flatnonzero(n >= SIDE * size[1 - i])
        ends.append((full[0] + row.min(), full[-1] + row.min() + 1) if len(full) else (0, size[i]))
    corners = [p[0] + axes[0] * u + axes[1] * v for u, v in ((ends[0][0], ends[1][0]), (ends[0][1], ends[1][0]),
                                                             (ends[0][1], ends[1][1]), (ends[0][0], ends[1][1]))]
    out = np.zeros(inside.shape, np.uint8)
    cv2.fillConvexPoly(out, np.round(corners).astype(np.int32), 1)
    return out > 0


def box_lines(im, lay, tlab, blab, ids, r):
    """What the text masks (grown by `r`) of the drawn boxes that were taken for balloons (worker/paper_box.py, `taken`) cover of the
    boxes' own lines and of the art past them. The finder's mask of such a piece is often one rectangle, wider than the box: the line under
    it got the paper's colour with the letters. The map of a taken box ends at its line, so its letters lie in the map or, where they
    touch the line, in a bay they cut into it (closed straight across) or in a corner they cut off (there the box's paper shows between
    them; a long thin rest along a side is the line of a box that is drawn crooked, or the ground past it: CORNER_THIN). -> bool map of
    the picture's size, or None: nothing."""
    import cv2
    off, H, W = None, *tlab.shape
    for i, b in enumerate(lay.get("bubbles") or []):
        mine = [k["id"] for k in lay["blocks"] if k.get("bubble") == i and k["id"] in ids] if b.get("taken") else []
        inb = blab == i + 1 if mine else None
        if not mine or inb.sum() < 100:
            continue
        ys, xs = _span(inb)
        m = r + LINE_W + 4
        (y0, y1), (x0, x1) = ((max(0, v.min() - m), v.max() + 1 + m) for v in _span(inb | np.isin(tlab, mine)))   # (the mask can run down a tail)
        z = np.s_[y0:y1, x0:x1]
        inside, short = inb[z], min(np.ptp(ys), np.ptp(xs)) + 1
        body = box_body(inside, short)
        if body is None:
            continue
        rect = box_sides(inside, body)
        k = max(4, int(0.25 * short))
        full = opened(np.pad(inside, 2 * k), k, op=3, shape=0)[2 * k:-2 * k, 2 * k:-2 * k]
        # (a bay may be a stroke's slit, 1 px wide, but reaches 3 px or more in from the box's edge: the line's own waves do not)
        n, lab = cv2.connectedComponents((full & ~inside).astype(np.uint8), connectivity=8)
        deep = np.zeros(n, bool)
        deep[np.unique(lab[~dilate(~full, 2)])] = True
        deep[0] = False
        bays = deep[lab] & ~dilate(~rect, 1)
        rest = opened(rect & ~full, 2, shape=0)   # (strips of a pixel or two along the sides join what lies apart)
        paper = np.median(im[z][inside].astype(np.int32), axis=0)
        light = np.abs(im[z].astype(np.int32) - paper).sum(axis=2) <= 90
        n, lab = cv2.connectedComponents(rest.astype(np.uint8), connectivity=4)
        size = max(((k["bbox"][2] - k["bbox"][0]) * (k["bbox"][3] - k["bbox"][1]) / (1.25 * langs.text_em(k.get("src") or "", lay.get("src") or langs.DEFAULT_SRC))) ** 0.5
                   for k in lay["blocks"] if k["id"] in mine)   # (the letters' height, as detect._letter_px)
        thin = np.zeros(rest.shape, bool)
        for j in range(1, n):
            one = lab == j
            w, h = (v + 1 for v in sorted(cv2.minAreaRect(np.argwhere(one)[:, ::-1].astype(np.float32))[1]))
            line = w < h / 3 and not (w >= CORNER_THIN[0] * size and h <= CORNER_THIN[1] * size)
            if line or light[one].mean() < CORNER_PAPER:
                rest[one] = False
            elif w < h / 3:
                thin |= one
        text = inside | bays | (dilate(rest, 2) & ~dilate(~rect, 3))
        if thin.any():   # (the box is drawn crooked, its corner wider than the rectangle: nothing is cut round it, or the strokes' ends stay)
            text |= dilate(thin, max(2, int(CORNER_ROUND * size)))
        near = np.isin(tlab[z], mine)
        cut = dilate(near, r) & ~text & ~dilate((tlab[z] > 0) & ~near, r)
        off = np.zeros((H, W), bool) if off is None else off
        off[z] |= cut
    return off


def wedges(bites, body, k, inb):
    """The pieces of `bites` beyond a balloon's body (body_hull) that reach further out than `k` (6 px at least: a letter's stub
    at the outline of a small balloon reaches 5) and don't lie mostly in the balloon's map `inb` (a tall letter cuts a small
    balloon's narrow end off the body: its outer half is no wedge). -> bool map."""
    import cv2
    n, lab = cv2.connectedComponents((bites & ~dilate(body, 2)).astype(np.uint8), connectivity=8)
    far = np.zeros(n, np.float32)
    np.maximum.at(far, lab.ravel(), cv2.distanceTransform((~body).astype(np.uint8), cv2.DIST_L2, 3).ravel())
    far[0] = 0
    lettering = np.bincount(lab[inb], minlength=n) >= 0.5 * np.bincount(lab.ravel(), minlength=n)
    return (~lettering & (far > max(6, k)))[lab]


BESIDE_ON = 0.65     # picture_beside: a piece with less than this part of it on the balloon's map may be the picture beside it ...
BESIDE_NOTCH = 2.8   # ... if it reaches into the balloon at most this many times its own half width (measured: notches up to 2.4, strokes from 3.3) ...
BESIDE_RUNS = 0.6    # ... and this part of what lies 4 to 12 px past the balloon has its colour still (an outline is thinner than that) ...
BESIDE_INK = 25      # ... and it and its strongest part are so far (sum over R, G, B) from the free letters' (measured: letters 0 to 9, the picture from 33)


def picture_beside(sub, bites, inb, inside, hull, free):
    """The pieces of `bites` that are the picture beside a balloon, not letters drawn into its outline: the gaps between a burst's
    spikes, the strip between a caption and something as light as its paper below it. Under a text's box that reaches over the edge they pass for letters: dark, and
    within the paper's convex `hull`. Such a piece lies off the balloon's map `inb`; it is a notch, as wide as it is deep, where a letter's strokes reach far into
    the balloon (`inside`) for their width; and it has another colour than the letters that stand free in the paper (`free`), or its colour runs on past the balloon,
    where a letter ends at the line. A piece that has, all of it or its strongest part, the letters' own colour is a letter all the same, also on a night page as dark as they are (and where
    no letter stands free nobody can tell: it goes as before). -> bool map."""
    import cv2
    n, lab, st, _ = cv2.connectedComponentsWithStats(bites.astype(np.uint8), connectivity=8)
    on = np.bincount(lab[inb], minlength=n) / np.maximum(1, st[:, cv2.CC_STAT_AREA])
    out = np.zeros(bites.shape, bool)
    if free.sum() < 10:
        return out
    paper = np.median(sub[inside], axis=0)

    def core(px):   # the colour of the quarter of them farthest from the paper: thin letters are mostly soft edge
        far = np.abs(px - paper).sum(axis=1)
        return np.median(px[far >= np.percentile(far, 75)], axis=0)
    pen, ink = np.median(sub[free], axis=0), core(sub[free])
    for i in range(1, n):
        if on[i] >= BESIDE_ON:
            continue
        x, y, w, h = (int(v) for v in st[i, :4])
        z = np.s_[max(0, y - 14):y + h + 14, max(0, x - 14):x + w + 14]
        m = lab[z] == i
        deep = cv2.distanceTransform((inside[z] | m).astype(np.uint8), cv2.DIST_L2, 3)[m].max()
        if deep > BESIDE_NOTCH * cv2.distanceTransform(np.pad(m, 1).astype(np.uint8), cv2.DIST_L2, 3).max():
            continue
        own = np.median(sub[z][m], axis=0)
        if min(np.abs(own - pen).sum(), np.abs(core(sub[z][m]) - ink).sum()) < BESIDE_INK:
            continue
        past = dilate(m, 12) & ~dilate(hull[z], 4)
        if np.abs(own - pen).sum() >= 100 or past.any() and (np.abs(sub[z] - own).sum(axis=2)[past] < 100).mean() >= BESIDE_RUNS:
            out[z] |= m
    return out


PAST_INK = 60    # drawing_past: ink so far (sum over R, G, B) from the free letters' colour may be the drawing (measured on 251 pages: letters 0 to 25, on old prints; the drawing from 51) ...
PAST_BOX = 0.5   # ... and is it if its colour goes on past the text's box for more than this part of its size (the drawing: from 0.58)


def drawing_past(sub, part, dark, free, paper, under, least):
    """Is the ink (`dark`) in `part`, beside a balloon's map under its text's box, the drawing there and no letter the map leaves out? The letters that stand `free` on the
    map have another colour (PAST_INK), and its own goes on past the box (`under`: what the boxes and the maps hold) for more than
    PAST_BOX of its size there. A word in a colour of its own ends under its box. Where no letter stands free nobody can tell: a letter, as before.
    -> None, or what stays as drawn, a bool map: the part, and the drawing as far as it is of one colour and joined to it; without the ink nearer to the
    letters' colour, in bits of `least` px and more, or of 4 and more that lie between paper and drawing and end under the box: a letter that touches the drawing."""
    import cv2
    piece = part & dark
    if free.sum() < 10 or not piece.any():
        return None

    def core(px):   # (as in picture_beside: thin letters are mostly soft edge)
        far = np.abs(px - paper).sum(axis=1)
        return np.median(px[far >= np.percentile(far, 75)], axis=0)
    own, its, inks = np.median(sub[piece], axis=0), core(sub[piece]), [core(sub[free])]
    n, lab, st, _ = cv2.connectedComponentsWithStats((dark | free).astype(np.uint8), connectivity=8)
    whole = st[:, cv2.CC_STAT_AREA] >= 2 * least
    whole[np.unique(lab[dark & ~free])] = whole[0] = False   # (what goes on past the map's rim is the drawing, no letter)
    for i in np.flatnonzero(whole):   # (every colour they have: a black word among red ones)
        x, y, w, h = st[i, :4]
        c = core(sub[y:y + h, x:x + w][lab[y:y + h, x:x + w] == i])
        if min(np.abs(c - k).sum() for k in inks) >= PAST_INK:
            inks.append(c)

    def off(c):   # (thin letters on a soft page are paler than a bold one in the same ink: on the way from the paper to its colour)
        way = its - paper
        return np.abs(c - paper - way * np.clip((c - paper) @ way / max(1.0, way @ way), 0, 1)).sum()
    if min(np.abs(own - np.median(sub[free], axis=0)).sum(), *(off(c) for c in inks)) < PAST_INK:
        return None
    to_own, to_ink = np.abs(sub - own).sum(axis=2), np.min([np.abs(sub - c).sum(axis=2) for c in inks], axis=0)
    _n, lab = cv2.connectedComponents((to_own < np.minimum(100, to_ink)).astype(np.uint8), connectivity=8)
    of = np.unique(lab[piece])
    art = np.isin(lab, of[of > 0])
    if (art & ~under).sum() <= PAST_BOX * piece.sum():
        return None
    _n, lab, st, _ = cv2.connectedComponentsWithStats((to_ink < to_own).astype(np.uint8), connectivity=8)
    big = st[:, cv2.CC_STAT_AREA] >= least
    small = np.unique(lab[part & dilate(np.abs(sub - paper).sum(axis=2) < 90, 1)])   # (a comma, an l; a dark line in the drawing goes on)
    big[small[(st[small, cv2.CC_STAT_AREA] >= 4) & ~np.isin(small, lab[~under])]] = True
    big[0] = False
    return (part | art) & ~dilate(big[lab], 1)


def paper_inside(im, box, tm, avoid):
    """The inside of the balloon that only its paper gives (found_balloon) round a piece's letters `tm`, with the letters that
    hang on its outline, without the outline and the tail. -> HxW bool, or None (no such balloon, or half of the letters lie
    outside of it)."""
    inb = found_balloon(im, box, avoid)
    if inb is None or (inb & tm).sum() < 0.5 * tm.sum():
        return None
    ys, xs = _span(inb)
    k = max(4, int(BODY * min(np.ptp(ys) + 1, np.ptp(xs) + 1)))
    y0, y1, x0, x1 = max(0, ys.min() - 2), ys.max() + 3, max(0, xs.min() - 2), xs.max() + 3
    body = body_hull(opened(inb[y0:y1, x0:x1], k, 3), k)
    if body is None:
        return None
    out = np.zeros(inb.shape, bool)
    out[y0:y1, x0:x1] = ~dilate(~body, 2)
    return out


def strokes_in(im, inb, letters, avoid, paper):
    """A paper-filled balloon that only its paper gave (found_balloon): letters chained to its outline (they touch it, or
    the grain of an old print joins them to it) are no holes of its paper `inb` and stayed. Ink on the source picture as
    thin as the strokes of the letters inside, with the balloon's paper on both sides of it, is such a letter; the outline
    has the page or the art behind it. Letters the text mask `letters` holds or cuts, never on `avoid`.
    -> (pixels to paint, (rows, columns, colours to paint there)) or None."""
    import cv2
    ys, xs = _span(letters)
    if not len(ys):
        return None
    H, W = inb.shape
    m = 40
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + 1 + m), max(0, xs.min() - m), min(W, xs.max() + 1 + m)
    ins, lt = inb[y0:y1, x0:x1].copy(), letters[y0:y1, x0:x1]
    diff = np.abs(im[y0:y1, x0:x1].astype(np.int32) - np.asarray(paper, np.int32)).sum(axis=2)
    # the strokes' half thickness: of the letters inside (a text mask that is a whole box says nothing of its letters)
    ink = ins & (diff > 90)
    if ink.sum() < 20:   # every letter hangs on the outline: the ink within the paper's hull
        yi, xi = _span(ins)
        k = max(4, int(BODY * min(np.ptp(yi) + 1, np.ptp(xi) + 1))) if len(yi) else 4
        body = body_hull(opened(ins, k, cv2.MORPH_CLOSE), k)
        if body is None:
            return None
        ink = body & lt & (diff > 90)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n <= 1:
        return None
    dt = cv2.distanceTransform((lab > 0).astype(np.uint8), cv2.DIST_L2, 3)
    top = np.zeros(n)
    np.maximum.at(top, lab.ravel(), dt.ravel())
    order = np.argsort(top[1:]) + 1
    area = np.cumsum(st[order, cv2.CC_STAT_AREA])
    R = int(np.ceil(top[order[np.searchsorted(area, area[-1] / 2)]])) + 1
    if 6 * R > min(ys.max() - ys.min(), xs.max() - xs.min()) + 1:
        return None   # no letters: a drawing inside

    allow = dilate(lt, 5 * R) & ~avoid[y0:y1, x0:x1]
    for _ in range(6):   # (a letter chained to the next one: the first gone, the paper reaches the second)
        # the balloon's body: the convex hull of its paper, letter-wide bays closed, without the tail (narrower than a letter):
        # the outline round a tail's neck has paper on both sides too, and beyond the hull nothing is this balloon's
        body = body_hull(opened(ins, 3 * R, cv2.MORPH_CLOSE), 3 * R)
        if body is None:
            return None
        on = body & allow
        # paper closed off between a letter and the outline
        n, lab, st, _ = cv2.connectedComponentsWithStats(((diff < 60) & ~ins).astype(np.uint8), connectivity=4)
        ok = np.bincount(lab[on], minlength=n) >= 0.9 * st[:, cv2.CC_STAT_AREA]
        ok[0] = False
        new = ok[lab]
        thin = ~(ins | new) & ~opened(~(ins | new), R) & on
        n, lab, st, _ = cv2.connectedComponentsWithStats((thin & (diff > 90)).astype(np.uint8), connectivity=8)
        ok = (st[:, cv2.CC_STAT_AREA] >= 2 * R) & (np.bincount(lab[lt], minlength=n) >= 0.2 * st[:, cv2.CC_STAT_AREA])
        ok[0] = False
        new |= dilate(ok[lab], 1) & thin
        # what no longer hangs on the outline: the rest of a letter, with the paper it closed in
        n, lab = cv2.connectedComponents(np.pad((~(ins | new)).astype(np.uint8), 1, constant_values=1), connectivity=8)
        new |= (lab != lab[0, 0])[1:-1, 1:-1] & on
        if not (new & ~ins).any():
            break
        ins |= new
    was = inb[y0:y1, x0:x1]
    # only what joins the balloon's own paper (specks of the paper's colour in the art behind the outline do not)
    n, lab = cv2.connectedComponents(ins.astype(np.uint8), connectivity=8)
    ok = np.zeros(n, bool)
    ok[np.unique(lab[was & ins])] = True
    ok[0] = False
    ins = ok[lab]
    # nor the outline's own corners: bits no longer than a stroke is thick
    n, lab, st, _ = cv2.connectedComponentsWithStats((ins & ~was).astype(np.uint8), connectivity=8)
    ok = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) >= 2 * R
    ok[0] = False
    got = ok[lab]
    ins = was | got
    # A letter leaves the outline it touched behind it. Where the page or the art shows behind what would go, that was the
    # outline itself (a burst's points, a drawing reaching in): this is no balloon for this rule.
    c, seen = im[y0:y1, x0:x1].astype(np.int32), ins & lt & (diff > 90)
    if not seen.any():
        return None
    like = np.abs(c - np.median(c[seen], axis=0)).sum(axis=2) < 150
    front = dilate(got, 3) & ~dilate(got, 1) & ~(was | ins)
    n, lab, st, _ = cv2.connectedComponentsWithStats((front & ~like).astype(np.uint8), connectivity=8)
    gap = st[1:, cv2.CC_STAT_AREA]
    if (gap >= 6 * R).any() or gap.sum() >= max(3 * R, 0.35 * front.sum()):
        return None
    # a letter inside that the mask cuts goes whole
    n, lab, st, _ = cv2.connectedComponentsWithStats((ins & (diff > 90)).astype(np.uint8), connectivity=8)
    ok = ((np.bincount(lab[lt], minlength=n) >= 0.2 * st[:, cv2.CC_STAT_AREA])
          & (np.bincount(lab[allow], minlength=n) == st[:, cv2.CC_STAT_AREA])
          & (np.bincount(lab[lt], minlength=n) < st[:, cv2.CC_STAT_AREA]))
    ok[0] = False
    got |= dilate(ok[lab], 1) & ins & allow
    if not got.any():
        return None
    full = np.zeros((H, W), bool)
    full[y0:y1, x0:x1] = got
    pap = ins & (diff < 60)
    sub = im[y0:y1, x0:x1].astype(np.int32)
    return full, (slice(y0, y1), slice(x0, x1), paper_near(sub, pap & ~dilate(~pap, 2), paper, max(15, 6 * R) | 1))


def edge_letters(out, tlab, mine, ids, own, src, avoid, paper, redrawn=None):
    """A paper-filled balloon: its erased blocks' letters still drawn at its edge (joined_letters) are painted with its
    `paper` (the colour it was filled with; in place on `out`), never over `avoid` (kept text, other balloons, other
    pieces' boxes). `redrawn`: what the eraser model painted off the balloon map."""
    bids = [b["id"] for b in mine if b["id"] in ids]
    if not bids:
        return
    letters = np.isin(tlab, bids) & own
    allow, ssz = dilate(own, 2) & ~avoid, letter_size(src, letters)
    for _ in range(3):   # letters touching each other: one painted away, the next stands alone
        jl = joined_letters(out, letters, allow, ssz, paper, redrawn)
        if jl is None or (np.abs(out[jl[0]].astype(np.int32) - jl[1]).sum(axis=1) <= 90).all():
            return
        out[jl[0]] = jl[1]


LIGHT_RING = 0.7   # light_letters: at least this much of what lies round a light letter is dark
BODY = 0.1         # a balloon's tail is narrower than twice this part of the balloon's short side (body_hull)
INK_FAULT = 20# px of source ink left in a piece's area of the erased page that make the fault "ink_left"


def letter_size(src, letters):
    """The source letters' size: the median of the shorter side of the ink blobs under the piece's text mask (`letters`),
    ink = differs from the paper just around the mask by more than 120 (sum over R, G, B); capped by the short side of
    the mask's own parts. -> px or 0."""
    import cv2
    if letters.sum() < 20:
        return 0
    ys, xs = _span(letters)
    H, W = letters.shape
    y0, y1, x0, x1 = max(0, ys.min() - 4), min(H, ys.max() + 5), max(0, xs.min() - 4), min(W, xs.max() + 5)
    s = src[y0:y1, x0:x1].astype(np.int32)
    lt = letters[y0:y1, x0:x1]
    ring = dilate(lt, 3) & ~lt
    paper = np.median(s[ring if ring.sum() >= 20 else lt], axis=0)
    ink = (np.abs(s - paper).sum(axis=2) > 120) & lt
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area = st[1:, cv2.CC_STAT_AREA]
    # the short side: letters joined into a word still give a letter's height
    big = np.minimum(st[1:, cv2.CC_STAT_WIDTH], st[1:, cv2.CC_STAT_HEIGHT])
    big = big[area >= max(6, 0.05 * area.max())] if len(area) else big   # paper grain left out
    # the text mask's own parts (a line's box, or a letter's grown mask): their short side is about a line high or less;
    # it caps the ink's estimate where the "ink" is a dark box round light letters
    nm, _lm, sm, _ = cv2.connectedComponentsWithStats(lt.astype(np.uint8), connectivity=8)
    side = np.minimum(sm[1:, cv2.CC_STAT_WIDTH], sm[1:, cv2.CC_STAT_HEIGHT])[sm[1:, cv2.CC_STAT_AREA] >= 20]
    est = [float(np.median(v)) for v in (big, side) if len(v)]
    return min(est) if est else 0


LEFT_INK_NEAR = 150   # left_ink: a blob within this (sum over R, G, B) of the letters' colour is letters left
LEFT_EXACT = 0.1      # left_ink: at least this share of a blob's pixels still as in the source (a redrawn blob is no letter)
LEFT_ART = 0.5        # left_ink: at most this share of a blob's unchanged pixels in source ink that runs on past the area


def left_ink(clean, src, area, kept, ssz=0, tm=None):
    """Ink left after the erase in one piece's area (old letters stayed under the new ones and nothing said
    so). Paper = the median of the erased page in the area; ink = differs from it by more than 120 (sum over R, G, B) and
    was ink in the source too (a smear of the fill is not counted here), blobs of 6 px or more, none touching kept text
    or the area's edge (a balloon's outline, the frame, art reaching in), and with `ssz` (the source letter size) no
    bigger than 1.6 letters. With the piece's text mask `tm`, a blob also has the letters' colour (within LEFT_INK_NEAR
    of the source ink under `tm` that stands out most from the paper, darker and lighter apart: fill and edge) or lies
    half at least where the erased page round it (a median over two letters, at least LEFT_WIN) is that paper (within
    60): in a balloon over a panel's edge the art seen through its other half, which LaMa rightly drew on where the
    letters were, is ink in both pictures but no letter left (it gave a false ink_left). A counted blob also has to be
    partly still as in the source (at least LEFT_EXACT of it within SAME_DIFF: a light letter was erased, not left; the
    erase only changes pixels under the text mask, so a letter left keeps its own), and at most LEFT_ART of those
    unchanged pixels may lie in source ink that runs on to the area's edge (a fold line, a band, a wheel: art the erase
    never touched, not letters; letters stay inside their area). -> (px, blobs), or None when the area is not paper
    (more than 25 % ink after the erase: art, screentone)."""
    import cv2
    if area.sum() < 50:
        return None
    ys, xs = _span(area)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    a = area[y0:y1, x0:x1]
    c = clean[y0:y1, x0:x1].astype(np.int32)
    s = src[y0:y1, x0:x1].astype(np.int32)
    paper = np.median(c[a], axis=0)
    ink = (np.abs(c - paper).sum(axis=2) > 120) & a
    if ink.sum() > 0.25 * a.sum():
        return None
    ink &= np.abs(s - paper).sum(axis=2) > 120
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    ok = st[:, cv2.CC_STAT_AREA] >= 6
    ok[0] = False
    cols = []   # the letters' colours (darker and lighter than the paper)
    if tm is not None and ok.any():
        tp = s[tm[y0:y1, x0:x1]]
        d = np.abs(tp - paper).sum(axis=1)
        for side in (tp.sum(axis=1) < paper.sum(), tp.sum(axis=1) >= paper.sum()):
            dd = d[side]
            if (dd > 90).sum() >= 20:
                cols.append(np.median(tp[side][(dd > 90) & (dd >= 0.75 * np.percentile(dd[dd > 90], 98))], axis=0))
    if cols:
        k = min(101, int(max(LEFT_WIN, 2 * ssz)) | 1)
        loc = cv2.medianBlur(np.ascontiguousarray(clean[y0:y1, x0:x1], dtype=np.uint8), k).astype(np.int32)
        on_paper = np.bincount(lab[np.abs(loc - paper).sum(axis=2) < 60], minlength=n) >= 0.5 * st[:, cv2.CC_STAT_AREA]
        for i in np.nonzero(ok & ~on_paper)[0]:
            bx, by, bw, bh = st[i, :4]
            med = np.median(c[by:by + bh, bx:bx + bw][lab[by:by + bh, bx:bx + bw] == i], axis=0)
            if min(np.abs(med - x).sum() for x in cols) >= LEFT_INK_NEAR:
                ok[i] = False
    if kept is not None:
        ok[np.unique(lab[kept[y0:y1, x0:x1]])] = False
    rim = a & dilate(~a, 2)
    rim[[0, -1], :] |= a[[0, -1], :]
    rim[:, [0, -1]] |= a[:, [0, -1]]
    ok[np.unique(lab[rim])] = False
    if ssz:   # letter-sized only (a drawing inside the area is no letter)
        ok &= np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= 1.6 * ssz
    if ok.any():
        # a blob LaMa drew whole is no letter left: some of it must still be as in the source
        exact = np.abs(c - s).sum(axis=2) <= SAME_DIFF
        same = np.bincount(lab[exact], minlength=n) / np.maximum(1, st[:, cv2.CC_STAT_AREA])
        # a letter left keeps its own pixels; art the erase never touched (the source's ink running on past the area: a
        # fold line, a band, a wheel at the mask's edge) is no letter, however like one its colour is
        sink = (np.abs(s - paper).sum(axis=2) > 120) & a
        sn, sl, _, _ = cv2.connectedComponentsWithStats(sink.astype(np.uint8), connectivity=8)
        run = np.zeros(sn, bool)
        run[np.unique(sl[rim])] = True
        run[0] = True
        art = np.bincount(lab[run[sl] & exact], minlength=n) / np.maximum(1, np.bincount(lab[exact], minlength=n))
        ok &= (same >= LEFT_EXACT) & (art < LEFT_ART)
    return int(st[ok, cv2.CC_STAT_AREA].sum()), int(ok.sum())


SAME_DIFF = 24     # a letter pixel within this of the source (sum over R, G, B) was not erased
GROUND_OFF = 36   # a ground nearly as dark as the letters: as far as this from their colour (three channels together) the two are told apart (off_ground)
PAST_LEAST = 8       # erase_picture: fewer changed px past a balloon's paper are no damage anyone sees
SAME_FAULT = 0.75  # share of a piece's letter pixels left as in the source that makes the fault "not_erased"


def same_letters(src, clean, tm):
    """The share of a piece's letter pixels that the erase left as they were in the source. Letter pixels = those under
    its text mask `tm` more than 90 off the ground there (the median of the erased picture under the mask: the paper or
    the art the letters stood on; for a piece left whole, its paper), less thin lines touching the mask's edge (a
    balloon's outline or a frame crossing a box-shaped mask stays, rightly). -> 0 … 1, or None (fewer than 20 letter
    pixels)."""
    import cv2
    if tm.sum() < 20:
        return None
    ys, xs = _span(tm)
    H, W = tm.shape
    y0, y1, x0, x1 = max(0, ys.min() - 1), min(H, ys.max() + 2), max(0, xs.min() - 1), min(W, xs.max() + 2)
    t = tm[y0:y1, x0:x1]
    s = src[y0:y1, x0:x1].astype(np.int32)
    c = clean[y0:y1, x0:x1].astype(np.int32)
    let = (np.abs(s - np.median(c[t], axis=0)).sum(axis=2) > 90) & t
    n, lab, st, _ = cv2.connectedComponentsWithStats(let.astype(np.uint8), connectivity=8)
    rim = t & dilate(~t, 1)
    edge = np.zeros(n, bool)
    edge[np.unique(lab[rim])] = True
    # a line crossing the mask is thin (its area at most 3 px times its box's width + height); letters are not
    thin = st[:, cv2.CC_STAT_AREA] <= 3 * (st[:, cv2.CC_STAT_WIDTH] + st[:, cv2.CC_STAT_HEIGHT])
    let &= ~(edge & thin)[lab]
    if let.sum() < 20:
        return None
    return round(float((np.abs(c[let] - s[let]).sum(axis=1) <= SAME_DIFF).mean()), 3)


LEFT_WIN = 15      # letters_left: the window (px) of the local ground
LEFT_FAULT = 0.3   # share of a piece's letters (letters_left) left as in the source that makes the fault "not_erased"


def letters_left(src, clean, tm):
    """The share of a piece's letter pixels that the erase left as they were in the source, letters taken against their
    local ground: more than 90 (sum over R, G, B) off the median of the erased picture in a LEFT_WIN window round them,
    in blobs lying at least half inside the text mask `tm` (art and outlines run through the mask; letters lie in it).
    One median of the whole mask (same_letters) counts the art under a box-shaped mask as letters: a piece erased well
    whose box also holds a dark drawing scored as high as one half left, so that share faults only from SAME_FAULT on
    and a piece half left passed. Against the local ground, a drawing left whole is its own ground and letters left
    are not. Ink that runs on past the window (2 x LEFT_WIN round the mask) is art, not letters: only its parts that
    stay off the window's edge once split where thin count. -> 0 … 1, or None (fewer than 20 letter pixels)."""
    import cv2
    if tm.sum() < 20:
        return None
    ys, xs = _span(tm)
    H, W = tm.shape
    m = 2 * LEFT_WIN
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + 1 + m), max(0, xs.min() - m), min(W, xs.max() + 1 + m)
    t = tm[y0:y1, x0:x1]
    s = src[y0:y1, x0:x1].astype(np.int32)
    c8 = np.ascontiguousarray(clean[y0:y1, x0:x1], dtype=np.uint8)
    loc = cv2.medianBlur(c8, LEFT_WIN).astype(np.int32)
    dif = np.abs(s - loc).sum(axis=2)
    ink = dif > 90
    # the letters' colours: the ink under the mask that stands out most, darker and lighter than its ground apart (as
    # left_ink takes them); ink of those colours and other ink are labelled apart (letters touching paler lines seen
    # through a balloon are no part of those lines)
    near = np.zeros(ink.shape, bool)
    for dk in (s.sum(axis=2) < loc.sum(axis=2), s.sum(axis=2) >= loc.sum(axis=2)):
        sel = ink & t & dk
        if sel.sum() >= 20:
            dd = dif[sel]
            near |= np.abs(s - np.median(s[sel][dd >= 0.75 * np.percentile(dd, 98)], axis=0)).sum(axis=2) < LEFT_INK_NEAR
    # a blob that reaches the window's edge (2 x LEFT_WIN past the mask's box; the page's edge is no such edge) runs on
    # past it: a frame line, hatching or speed lines kept through a box-shaped mask (half in a box wider than the window,
    # it passed the share), counted as letters left, faulted a piece erased well and so kept it as drawn. Split where
    # thin (eroded by 1 px, as joined_letters does), its parts that stay off that edge and lie half in the mask are
    # letters chained to it (grown back by 1 px within it); the rest is not counted
    side = np.zeros(ink.shape, bool)
    side[0, :] |= y0 > 0
    side[-1, :] |= y1 < H
    side[:, 0] |= x0 > 0
    side[:, -1] |= x1 < W
    let = np.zeros(ink.shape, bool)
    for one in (ink & near, ink & ~near):
        n, lab, st, _ = cv2.connectedComponentsWithStats(one.astype(np.uint8), connectivity=8)
        ok = np.bincount(lab[t], minlength=n) >= 0.5 * st[:, cv2.CC_STAT_AREA]
        ok[0] = False
        run = np.zeros(n, bool)
        run[np.unique(lab[side])] = True
        run &= ok
        let |= (ok & ~run)[lab]
        if run.any():
            rb = run[lab]
            m, cl, cs, _ = cv2.connectedComponentsWithStats(cv2.erode(rb.astype(np.uint8), np.ones((3, 3), np.uint8)),
                                                            connectivity=8)
            part = (np.bincount(cl[t], minlength=m) >= 0.5 * cs[:, cv2.CC_STAT_AREA]) & (cs[:, cv2.CC_STAT_AREA] >= 6)
            part[np.unique(cl[side])] = False
            part[0] = False
            let |= dilate(part[cl], 1) & rb
    let &= t
    if let.sum() < 20:
        return None
    return round(float((np.abs(c8.astype(np.int32)[let] - s[let]).sum(axis=1) <= SAME_DIFF).mean()), 3)


def erase_report(job, page, lay, opts, src, clean, first=False, strays=()):
    """The page's erase report (clean/<page>.json): per erased piece the ink left in its area (left_ink): in its balloon
    (the balloon map within the piece's box), else in its text boxes within a letter of its text mask; and the share of
    its letter pixels left as in the source (same_letters, also on art and screentone, where the ink is not measured).
    A piece off the balloon map written on a small plain box in the art (ground_box) is measured inside that box; and the
    share of its letters, taken against their local ground, left as in the source (letters_left).
    {"units": {id: {"ink": px or null, "blobs": n or null, "same": share, "left": share, "fault": "ink_left",
    "not_erased" (same >= SAME_FAULT, or left >= LEFT_FAULT) or "not_measured" (neither ink nor same), else absent;
    "none": true for an added text box without letters; "through": true for a line whose letters nobody could tell from the
    drawing that shines through its balloon (not_sure_through)}}}.
    `first`: keep_choices (the very choices the erase's mask was made with); `strays`: measure."""
    tlab = np.array(Image.open(os.path.join(job, "masks", page + "_text.png"))).astype(np.int32)
    bp = os.path.join(job, "masks", page + "_bubbles.png")
    blab = np.array(Image.open(bp)) if os.path.exists(bp) else np.zeros(tlab.shape, np.uint8)
    tr = keep_choices(job, page, first)
    gone = [u for u in lay["units"] if not keep_of(u, tr.get(u["id"]), opts)]
    ids = [i for u in gone for i in u["blocks"]]
    return {"units": measure(lay, tlab, blab, gone, (tlab > 0) & ~np.isin(tlab, ids), src, clean, strays)}


def no_letters(u, blocks, ext):
    """A text box a person added in which no letters were found (worker/boxes.py: its block has no pixel in the text mask,
    whose labels' extents are `ext`): nothing of it was erased, nothing is to be measured, and nothing is wrong."""
    return bool(u.get("hand")) and all((blocks.get(i) or {}).get("hand") and not (0 < i < ext.shape[1] and ext[1, i] >= 0)
                                       for i in u["blocks"])


def measure(lay, tlab, blab, gone, kept, src, clean, strays=()):
    """erase_report's measures of the erased pieces `gone` on one picture (a page, or a part of one: worker/boxes.py), all
    arrays of its size. A hand box without letters says {"none": true}. `strays`: the pieces erased by their letters only
    after the check (erase_picture's `told`). -> {unit id: its entry}."""
    ids = [i for u in gone for i in u["blocks"]]
    alone = letters_only(src, lay, tlab, blab, ids, kept)   # (a piece erased by its letters alone is measured by them)
    if strays:
        alone.update(letters_only(src, lay, tlab, blab, ids, kept, set(strays)))
    words = words_on_art(src, lay, tlab, blab, ids, kept)
    unsure = not_sure_through(src, lay, tlab, blab, ids, {**words, **alone})
    if words:
        lay, tlab = by_letters(lay, tlab, words)
    if alone:
        tlab, blocks = np.where(np.isin(tlab, list(alone)), 0, tlab), {}
        for i, (z, letters, _go, _col, _size) in alone.items():
            tlab[z][letters] = i
            ys, xs = _span(letters)
            blocks[i] = [int(xs.min()) + z[1].start, int(ys.min()) + z[0].start, int(xs.max()) + z[1].start + 1, int(ys.max()) + z[0].start + 1]
        lay = dict(lay, blocks=[dict(b, bbox=blocks[b["id"]]) if b["id"] in blocks else b for b in lay["blocks"]])
    bmap = {b["id"]: b for b in lay["blocks"]}
    H, W = tlab.shape
    r = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # erase_mask's growth
    for i in sorted(set(strays) & set(ids) - set(alone)):   # (what the erase left as drawn past a balloon's paper is no letter left)
        if i in bmap and bmap[i].get("bubble") is not None and not lay["bubbles"][bmap[i]["bubble"]].get("taken"):
            tm, inb = tlab == i, blab == bmap[i]["bubble"] + 1
            past = past_paper(src, tm, inb, r, (blab > 0) & ~inb | (tlab > 0) & ~tm | kept, (tlab > 0) & ~tm & ~kept,
                              np.abs(clean.astype(np.int16) - src).sum(axis=2) > SAME_DIFF) if inb.sum() >= 100 else None
            tlab = tlab if past is None else np.where(tm & past[0], 0, tlab)
    rep = {}
    # (a balloon's outline under a box-shaped mask was left on purpose: no letter left)
    tlab, _off, rims, _short, _stand = outline_cuts(src, lay, tlab, blab, [i for u in gone for i in u["blocks"]], kept)
    kept = kept | rims
    # Each piece is measured on a cut-out of the page round it (report_cut): masks of the whole page per piece cost
    # seconds on a big page. The text masks' extents and the balloon maps' sizes, once for the page:
    ext, bcount = label_extents(tlab), np.bincount(blab.ravel())
    for u in gone:
        boxes = [[int(v) for v in bmap[i]["bbox"]] for i in u["blocks"] if i in bmap]
        if not boxes:
            continue
        if no_letters(u, bmap, ext):
            rep[str(u["id"])] = {"ink": None, "blobs": None, "none": True}
            continue
        x0, y0 = max(0, min(b[0] for b in boxes) - 4), max(0, min(b[1] for b in boxes) - 4)
        x1, y1 = min(W, max(b[2] for b in boxes) + 4), min(H, max(b[3] for b in boxes) + 4)
        # the rows / columns the boxes' area covers (numpy's slice rules, as the page-wide masks had them)
        spans = [(span(max(0, b[1] - 4), b[3] + 4, H), span(max(0, b[0] - 4), b[2] + 4, W)) for b in boxes]
        bi = u.get("bubble")
        ubox = None
        if bi is not None:
            ux0, uy0, ux1, uy1 = [int(v) for v in u["bbox"]]
            ubox = (span(max(0, min(uy0, y0) - 2), max(uy1, y1) + 2, H),
                    span(max(0, min(ux0, x0) - 2), max(ux1, x1) + 2, W))
        cy0, cx0, cut = report_cut(tlab.shape, (y0, y1, x0, x1), spans, ubox, ext, u["blocks"])
        tl, sc, cl, kp = tlab[cut], src[cut], clean[cut], kept[cut]
        letm = np.isin(tl, u["blocks"])   # where the piece's letters are looked for (same_letters)
        ssz = letter_size(sc, letm)
        inb = blab[cut] == bi + 1 if bi is not None else None
        if inb is not None and (int(bcount[bi + 1]) if 0 <= bi + 1 < len(bcount) else 0) >= 100:
            area = inb.copy()
            box = np.zeros(area.shape, bool)
            box[ubox[0][0] - cy0:ubox[0][1] - cy0, ubox[1][0] - cx0:ubox[1][1] - cx0] = True
            res = left_ink(cl, sc, area & box, kp, ssz, letm)
        else:
            area = np.zeros(tl.shape, bool)
            for (ra, rb), (ca, cb) in spans:
                area[ra - cy0:rb - cy0, ca - cx0:cb - cx0] = True
            # off balloons: only near the piece's own letters (a drawing elsewhere in the box is not lettering)
            # (grown within the boxes' window only: the same pixels as growing the whole page)
            wy0, wy1 = min(s[0][0] for s in spans), max(s[0][1] for s in spans)
            wx0, wx1 = min(s[1][0] for s in spans), max(s[1][1] for s in spans)
            area &= grown_within(letm, max(4, int(ssz)), (wy0 - cy0, wy1 - cy0, wx0 - cx0, wx1 - cx0))
            # a piece written on a small plain box in the art (ground_box): the box is its paper, and both measures
            # look inside it only (under a text box wider than its sign, the wall around the sign made the ink "not
            # measured" and, unchanged as it must be, the piece "not_erased")
            onmap = blab[cut] > 0
            for i in u["blocks"]:
                if i not in bmap:
                    continue
                bx = [int(v) for v in bmap[i]["bbox"]]
                gb = ground_box(sc, [bx[0] - cx0, bx[1] - cy0, bx[2] - cx0, bx[3] - cy0], tl == i, onmap, kp)
                if gb is not None:
                    (ra, rb), (ca, cb) = span(max(0, bx[1] - 4), bx[3] + 4, H), span(max(0, bx[0] - 4), bx[2] + 4, W)
                    own = np.zeros(tl.shape, bool)
                    own[ra - cy0:rb - cy0, ca - cx0:cb - cx0] = True
                    area &= ~(own & ~gb[1])
                    letm &= ~((tl == i) & ~gb[1])
                    continue
                # ... and a line in a balloon that only its paper gives (erase_picture, 1b): its outline, under a mask that is a
                # box, stays on purpose
                if u.get("kind") == "sfx" or (tl == i).sum() < BOX_MASK * max(1, (bx[2] - bx[0]) * (bx[3] - bx[1])):
                    continue
                g = max(16, (max(bx[2] - bx[0], bx[3] - bx[1]) + 1) // 2) + 2   # (as far round it as found_balloon looks)
                gy, gx = max(0, bx[1] - g), max(0, bx[0] - g)
                win = slice(gy, max(gy, bx[3] + g)), slice(gx, max(gx, bx[2] + g))
                pin = paper_inside(src[win], [bx[0] - gx, bx[1] - gy, bx[2] - gx, bx[3] - gy], tlab[win] == i, blab[win] > 0)
                if pin is not None:
                    rim = np.zeros((H, W), bool)
                    rim[win] = (tlab[win] == i) & ~pin
                    letm &= ~rim[cut]
            res = left_ink(cl, sc, area, kp, ssz, letm)
        if any(i in words for i in u["blocks"]):   # (the ink beside words on a drawing is the drawing, left on purpose: their own pixels tell)
            res = None
        e = {"ink": None if res is None else res[0], "blobs": None if res is None else res[1]}
        if res is not None and res[0] >= INK_FAULT:
            e["fault"] = "ink_left"
        # on art or screentone the ink left cannot be told from the drawing; the letters' own pixels can: the share of
        # them still as they were in the source (an erase changes the letters; a piece left whole stays)
        same = same_letters(sc, cl, letm & ~kp)
        if same is not None:
            e["same"] = same
            if same >= SAME_FAULT and "fault" not in e:
                e["fault"] = "not_erased"
        elif res is None:   # neither measure: a lettered piece whose erase nobody checked
            e["fault"] = "not_measured"
        # letters left against their local ground (letters_left): a piece half left (a rule that took its letters for a
        # drawn line, outlined letters' fills taken for balloons, letters off a paper box's map clipped with its frame)
        # was lettered over with no fault: on art its ink is not measured and `same` stayed under SAME_FAULT; in a
        # balloon the ink was looked for on the map only
        left = letters_left(sc, cl, letm & ~kp)
        if left is not None:
            e["left"] = left
            if left >= LEFT_FAULT and e.get("fault") in (None, "not_measured"):
                e["fault"] = "not_erased"
        if any(i in unsure for i in u["blocks"]):   # (it stays as drawn, whole: jobs.keep_unerased_art)
            e["through"] = True
        rep[str(u["id"])] = e
    return rep


def span(a, b, n):
    """The rows (start, stop) that the slice a:b takes of n (numpy's rules), stop >= start."""
    s, e, _ = slice(a, b).indices(n)
    return s, max(s, e)


def label_extents(tlab):
    """Each text-mask label's extent: first row, last row, first column, last column (the last row -1 for a label with
    no pixel). -> 4 x (largest label + 1) int64."""
    ys, xs = np.nonzero(tlab > 0)
    lb = tlab[ys, xs]
    n = int(lb.max()) + 1 if len(lb) else 1
    ext = np.full((4, n), -1, np.int64)
    ext[0], ext[2] = tlab.shape
    np.minimum.at(ext[0], lb, ys)
    np.maximum.at(ext[1], lb, ys)
    np.minimum.at(ext[2], lb, xs)
    np.maximum.at(ext[3], lb, xs)
    return ext


def report_cut(shape, win, spans, ubox, ext, blocks):
    """erase_report: the cut-out of the page one piece is measured on, the same measures as on the whole page. It holds
    the piece's boxes (`win`, `spans`), its balloon's box (`ubox`) and its blocks' text masks (`ext`), grown past the
    window every measure takes round them: letter_size 5 px, same_letters 2, letters_left 2 x LEFT_WIN, ground_box
    half the piece's extent (at least 16). Each measure then finds the same window, cut by the page's edge where the
    page has one (ground_box takes a window ending at the array's side for the page's edge). A block id under 1 (the
    page's no-text label) gets the whole page. -> (first row, first column, (row slice, column slice))."""
    H, W = shape
    ky0, ky1, kx0, kx1 = win
    for (ra, rb), (ca, cb) in spans + ([ubox] if ubox else []):
        if rb > ra and cb > ca:
            ky0, ky1, kx0, kx1 = min(ky0, ra), max(ky1, rb), min(kx0, ca), max(kx1, cb)
    for i in blocks:
        if i < 1:
            return 0, 0, (slice(0, H), slice(0, W))
        if i < ext.shape[1] and ext[1, i] >= 0:
            ky0, ky1 = min(ky0, int(ext[0, i])), max(ky1, int(ext[1, i]) + 1)
            kx0, kx1 = min(kx0, int(ext[2, i])), max(kx1, int(ext[3, i]) + 1)
    m = max(2 * LEFT_WIN, 16, (max(ky1 - ky0, kx1 - kx0) + 1) // 2) + 8
    cy0, cy1, cx0, cx1 = max(0, ky0 - m), min(H, ky1 + m), max(0, kx0 - m), min(W, kx1 + m)
    return cy0, cx0, (slice(cy0, cy1), slice(cx0, cx1))


GROW_PLAIN = 24   # grown_within: up to this radius the window is grown with the kernel itself
GROW_BAND = 200_000_000   # grown_within: above this many look-ups (band pixels x kernel rows) the kernel is run instead


FRAME_KEEP = os.environ.get("WT_FRAME_KEEP", "1") == "1"   # T-FRAME: keep a framed box's frame line (see frame_protect)
FRAME_W = 5          # frame_protect: how thick the frame line of a box may be (px)
FRAME_DARK = 110     # frame_protect: a frame line is at least this much darker than the box's paper
FRAME_SIDE = 0.20    # frame_protect: a frame runs along the box sides; scattered blobs do not (measured: real 0.22-0.66, art 0.01-0.10)
OUTLINE_MET = 0.9    # past_outline: the part of the way out of the balloon's map that must lie on a drawn line
OUTLINE_TONE = 0.35  # past_outline: ... in ink at least this strong against the paper, the letters' being 1 (measured: all of 144 outlines)
OUTLINE_OPEN = 0.10  # past_outline: ... and at most this part of what lies behind it may be reached from the map round the line
#                      (measured: 41 outlines 0-0.04, one with a gap 0.37; letters past a short map 0.20-0.42)
OUTLINE_GAP = (100, 0.28, 0.3)   # past_outline: letters between the map and the line: at least so many px, and the parts of it that are
#                      paper and strong ink (measured: letters 0.34-0.41 and 0.36-0.56, art 0.17-0.22 paper or 0.22-0.25 ink)
OUTLINE_TURN = 0.4   # past_outline: the outline turns into the balloon where less of what is round it (18 px) lies outside
LINE_HOLLOW = 0.1    # line_letters: so much of a find on a drawn box's line is ground from outside: the line itself, drawn round it (128 finds on
# saved pages: 0.22 the one place that was the line, 0 every letter)
LINE_LETTER = 4      # line_letters: a letter on the line sticks out of it at least so far (px); less is the line's own unevenness
OUTLINE_LETTER = 8   # past_outline: letters that stick out of the line: so many px of their ink (more on a large page), and the mask is
#                      not cut
LOOSE = 0.45         # still_ink: (measured: letters 0-0.38 of their length, tips of outlines and art 0.46 and more)
FRAME_FULL = 0.85    # frame_protect: ... with ink at this part at least of the steps along it
FRAME_RUN = 0.5      # frame_protect: a frame has one unbroken stroke along at least this part of the box's long side
FRAME_CORE = 150     # frame_protect: keep only pixels this much darker than the box's paper (the line's dark core)
FRAME_THICK = 3.5    # frame_protect: a drawn frame line is at most this thick on a vertical side (art is thicker)
FRAME_EVEN = 5.0     # frame_protect: ... and its thickness varies at most this much along the side (a drawn line is even)


def frame_protect(im, tm, box, r, paper=None, blab=None, bubble=None):
    """The pixels of a box-shaped glyph mask that are its drawn FRAME, not its lettering.

    The reader's glyph mask for a caption box is often the box itself (measured on the real page bj_en 007: 10 of 10 blocks
    have a text mask covering 100 % of their box). Then the erase mask is the whole box, grown by `r`, and the box's drawn
    frame line - which lies on or just outside the box border - is inside it. The paper fill paints the frame in paper
    colour: the frame is eaten.

    A frame is: dark pixels on a band along the box border, standing on the box's light paper, and running ALONG the sides.
    That last test is what separates a drawn frame from art: measured over the practice set, blocks whose "border" was a
    hat's edge or a garment's contour have 1-10 % of each side covered, while real frames have 22-66 %.

    Each pixel is kept only where it is FRAME_CORE darker than the box's paper (`paper`, or the light mode of the box
    interior), so the anti-aliased inner edge - whose source is already near paper - is filled again rather than
    protected as a dark line. That was the cost of the first version: a fixed 1 px erode kept the line's inner
    edge dark (real page 007: 13,603 px moved further from the source).

    Returns None when the box has no such frame - most boxes - so it costs nothing on them.
    """
    import cv2
    if not FRAME_KEEP:
        return None
    bx0, by0, bx1, by1 = [int(v) for v in box]
    bw, bh = bx1 - bx0, by1 - by0
    if bw < 24 or bh < 24:
        return None
    ys, xs = _span(tm)
    if not len(ys):
        return None
    ty0, ty1, tx0, tx1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if (ty1 - ty0) * (tx1 - tx0) < 0.85 * bw * bh or (ty1 - ty0) < 0.9 * bh or (tx1 - tx0) < 0.9 * bw:
        return None   # a letter-shaped mask: no frame inside it
    # ... and it must be FILLED, not merely span the box. A sign's mask that traces a word covers its extent but fills
    # only part of it; measured on test page 20261129-171810 011 (a white sign on art) that is 73 %, and taking it for a
    # caption let the fix protect 372 px of the drawing (3,517 px moved further from the source).
    if float(tm[by0:by1, bx0:bx1].mean()) < 0.90:
        return None
    # ⚡ everything below looks at most FRAME_W + 2, 12 or 6 px past the box (measured: the whole
    # page's grey and strip masks for every block were about 60 ms a block). So it works on a window round the box, the
    # box moved into it and H / W the window's size: every clamp below gives the same pixels as on the page. A box
    # reaching past the page's edge keeps the whole page (offset 0: the code exactly as it was).
    PH, PW = im.shape[:2]
    if 0 <= bx0 and 0 <= by0 and bx1 <= PW and by1 <= PH:
        M = max(FRAME_W + 2, min(12, bw // 6), 6, 4) + 1
        wy0, wy1, wx0, wx1 = max(0, by0 - M), min(PH, by1 + M), max(0, bx0 - M), min(PW, bx1 + M)
    else:
        wy0, wy1, wx0, wx1 = 0, PH, 0, PW
    bx0, by0, bx1, by1 = bx0 - wx0, by0 - wy0, bx1 - wx0, by1 - wy0
    g = im[wy0:wy1, wx0:wx1].mean(axis=2)
    H, W = g.shape
    inner = g[max(0, by0 + 3):max(0, by1 - 3), max(0, bx0 + 3):max(0, bx1 - 3)]
    # NOTE: a guard "no protect mask inside a balloon" was tried and REMOVED - a caption box IS inside its own balloon map
    # (on real page 007 the block that needs protecting most, block 4, is bubble=4 with the balloon map covering 93 % of its
    # box), so that guard switched off exactly the case the fix exists for. The art case is separated by the paper and
    # thickness tests above instead.
    # A paper caption box is MOSTLY paper: the letters cover a little of it. Requiring only "half above 190" let through
    # boxes on art - on s065 the block whose "border" was a hat's shading had 30 % of its interior below the dark test
    # (s062: 46 %), so its mid-grey counted as frame and got protected. A caption box is >= 60 % paper.
    if inner.size < 100 or (inner > 190).mean() < 0.60:
        return None   # too much ink or art inside: lettering over art, not a paper caption box
    # The box's paper level. NOT the median of the >190 pixels: on s065 that gave 255 for a box whose paper is ~233, so
    # the dark test (`g < paper_lv - FRAME_DARK`) fired at 145 and called ordinary mid-grey a "frame" - it protected 3,255
    # px of a hat's shading. The paper is the LIGHT MODE of the interior, so take the median of the interior above its own
    # 75th percentile, which lands on the paper and not on the bright tail of a shaded box.
    paper_lv = float(paper) if paper is not None else (
        float(np.median(inner[inner >= np.percentile(inner, 75)])) if inner.size else 235.0)
    # the frame line, searched on a band round the box border: the line lies on it or just outside it
    k = FRAME_W + 2
    m = max(FRAME_W + 1, min(12, bw // 6))
    strips = np.zeros(g.shape, bool)
    strips[max(0, by0 - m):min(H, by0 + k), max(0, bx0 - m):min(W, bx1 + m)] = True
    strips[max(0, by1 - k):min(H, by1 + m), max(0, bx0 - m):min(W, bx1 + m)] = True
    strips[max(0, by0 - k):min(H, by1 + k), max(0, bx0 - m):min(W, bx0 + k)] = True
    strips[max(0, by0 - k):min(H, by1 + k), max(0, bx1 - k):min(W, bx1 + m)] = True
    line = strips & (g < paper_lv - FRAME_DARK)
    if line.sum() < 0.15 * strips.sum():
        return None
    # ... and a LINE: one stroke along at least half of the box's long side (with it, the ones along a short side). A caption
    # read line by line has a mask per line, each its whole box: the letters of the line itself and of the lines above and
    # below stand in the strips and cover as much of the sides as a frame does, but letter by letter, and they were kept
    # (gaps of up to 2 px are closed along the stroke only: letters just above the line are not part of it; and letters of a
    # row that stand that close are one run too, but with ink in some of the columns along it only)
    runs = np.zeros(line.shape, bool)
    for flat, side, need in ((True, bw, FRAME_RUN if bw >= bh else 0.8), (False, bh, 0.8 if bw >= bh else FRAME_RUN)):
        own = np.zeros(line.shape, bool)   # (its own two strips: over the corners it is joined to what stands by the others)
        for a, b in ((by0 - m, by0 + k), (by1 - k, by1 + m)) if flat else ((bx0 - m, bx0 + k), (bx1 - k, bx1 + m)):
            own[(slice(max(0, a), max(0, b)), slice(None)) if flat else (slice(None), slice(max(0, a), max(0, b)))] = True
        own &= line
        _n, lb, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(own.astype(np.uint8), np.ones((1, 3) if flat else (3, 1), np.uint8)), connectivity=8)
        size = st[:, cv2.CC_STAT_WIDTH if flat else cv2.CC_STAT_HEIGHT]
        ok = [i for i in range(1, _n) if size[i] >= need * side and (own & (lb == i)).any(axis=0 if flat else 1).sum() >= FRAME_FULL * (size[i] - 2)]
        if not ok and flat == (bw >= bh):
            return None
        runs |= own & np.isin(lb, ok)
    line = runs
    # ... and it must RUN ALONG the sides: a frame covers much of at least two sides, art covers a corner or a patch.
    # STRICT coverage: a frame runs along the side CLOSE to the box border, not anywhere in a 12 px band. Measured with a
    # loose `.any()` over the whole band, art blobs scored 0.37-0.53 and the hat's edge on s065 passed as a "frame"; with
    # the line required within 4 px of the border and running along it, a real frame still passes and art does not.
    near = 4
    cov = []
    for sl in (line[max(0, by0 - near):by0 + near, bx0:bx1].any(axis=0) if by0 - near >= 0 else np.zeros(0, bool),
               line[by1 - near:by1 + near, bx0:bx1].any(axis=0),
               line[by0:by1, max(0, bx0 - near):bx0 + near].any(axis=1) if bx0 - near >= 0 else np.zeros(0, bool),
               line[by0:by1, bx1 - near:bx1 + near].any(axis=1)):
        cov.append(float(sl.mean()) if sl.size else 0.0)
    if float(np.mean(cov)) < FRAME_SIDE:
        return None
    if int(sum(c > 0.15 for c in cov)) < 2:
        return None   # a line on one side only is a shadow or a panel border, not this box's frame
    # Keep only the line's DARK CORE: `FRAME_CORE` is much larger than FRAME_DARK, so the anti-aliased pixels whose source
    # is already near paper (the ones the first version's fixed 1 px erode kept dark) fail this test and are filled again.
    # A per-pixel local paper was tried first - a blur, then a grey opening - and both were worse: the blur averaged the
    # line's own dark pixels in (4,740 px "protected" on one caption), and the opening washed out a 3 px line so that the
    # caption's frame was missed entirely. The box's own paper is the right reference for a caption box, which is what this
    # path handles.
    keep = line & (g < paper_lv - FRAME_CORE)
    if keep.sum() < 30:
        return None
    # A DRAWN frame line is thin and even; art beside a text box is thick or ragged. Measured: real frames 3-4 px thick,
    # the cost cases 5-6 px. Take the median thickness of the kept line on the two vertical sides.
    th = []
    for yy in range(by0, by1):
        col = keep[yy, max(0, bx0 - 6):bx0 + 6]
        if col.any():
            th.append(int(col.sum()))
    # ... and it is EVEN. Measured on the real page the true frames are 2-3 px thick with a spread of 1-4; the art blocks
    # that cost smear/spill are 4-6 px with a spread of 6. A drawn line has one width along its side; a shading edge does not.
    if th:
        a = np.array(th)
        if float(np.median(a)) > FRAME_THICK or float(np.percentile(a, 90) - np.percentile(a, 10)) > FRAME_EVEN:
            return None
    if (H, W) == (PH, PW):
        return keep
    full = np.zeros((PH, PW), bool)   # (the window back on the page)
    full[wy0:wy1, wx0:wx1] = keep
    return full


def line_reach(im, inb, paper, own=None):
    """How far a balloon's drawn line reaches in from its map's edge and out from it (px), measured along the whole edge: at
    each step the line is there where half of the edge or more is dark (inwards) or in the line's own colour (outwards).
    What is under a text mask and sticks out farther is a letter that touches the line or crosses it. (Where the map holds the
    whole line, the ground behind the balloon stands at its edge: one colour as far as is looked, and not the letters' `own`,
    is no line.)"""
    import cv2
    ys, xs = _span(inb)
    m = LINE_W + 6
    y0, y1, x0, x1 = max(0, ys.min() - m), ys.max() + 1 + m, max(0, xs.min() - m), xs.max() + 1 + m
    b, sub = inb[y0:y1, x0:x1], im[y0:y1, x0:x1].astype(np.int32)
    dark = paper.sum() - sub.sum(axis=2) > 90
    din = cv2.distanceTransform(np.pad(b, 1, mode="edge").astype(np.uint8), cv2.DIST_C, 3)[1:-1, 1:-1]
    dout = cv2.distanceTransform((~b).astype(np.uint8), cv2.DIST_C, 3)
    half = lambda what, at: at.any() and what[at].mean() >= 0.5   # noqa: E731
    deep = 0
    while deep < LINE_W and half(dark, din == deep + 1):
        deep += 1
    near = (dout >= 1) & (dout <= 2) & dark
    out = 0
    if near.any():
        col = np.median(sub[near], axis=0)
        same = np.abs(sub - col).sum(axis=2) <= 90
        while out < LINE_W + 3 and half(same, dout == out + 1):
            out += 1
        if out == LINE_W + 3 and own is not None and np.abs(col - own).sum() > 90:
            out = 0
    return deep, out


def map_paper(im, inb):
    """A balloon's paper: the median of its map's commonest colour."""
    px = im[inb]
    q = px.astype(np.int32) >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    return np.median(px[key == vals[cnt.argmax()]], axis=0)


def stroke_window(ink):
    """The window that finds a drawn line's mass beside letters of these strokes: a little wider than they are (a drawn point of the
    outline is mass to near its tip)."""
    import cv2
    return 2 * int(np.clip(3 * cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 5)[ink].mean(), 2, LINE_W)) + 1


def line_mass(off, b, k):
    """A balloon's drawn outline with what lies behind it, in a window of the page: `off` its pixels off the paper's colour, `b` the
    balloon's map, `k` stroke_window. -> (the pixels its paper reaches, the map with its bites closed and 3 * LINE_W px of rim, the
    mass that runs on to the window's edge: what is thinner than `k` is no part of it)."""
    import cv2
    _n, lab = cv2.connectedComponents((~dilate(off, 1)).astype(np.uint8), connectivity=4)
    q = 3 * LINE_W
    whole = cv2.morphologyEx(np.pad(b, q, mode="edge").astype(np.uint8), cv2.MORPH_CLOSE, np.ones((q + 1, q + 1), np.uint8))
    # (also paper closed in by a letter where the map has a hole round it)
    n, share = int(lab.max()) + 1, lab[whole[q:-q, q:-q] > 0]
    go = np.union1d(np.unique(lab[b]), np.flatnonzero(np.bincount(share, minlength=n) >= 0.8 * np.bincount(lab.ravel(), minlength=n)))
    reach = np.isin(lab, go[go > 0])
    for _i in range(2 * LINE_W):
        reach |= dilate(reach, 1) & ~off
    mass = cv2.morphologyEx(np.pad(~reach, k, mode="edge").astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))[k:-k, k:-k] > 0
    # (it runs on to the window's edge: a fat letter, or one with its counter closed, is none)
    _n, lab = cv2.connectedComponents(mass.astype(np.uint8), connectivity=8)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    mass = np.isin(lab, edge[edge > 0])
    return reach, whole, mass


def line_stubs(out, im, tm, inb, paper, redrawn):
    """What erased letters left on their balloon's drawn outline: short ends of their strokes on the line, on the finished picture
    `out`. Such an end sticks out of the line, and in the source `im` its ink went on into the letters under the pieces' text mask
    `tm` that were painted over. It lies on the balloon's side: on its map `inb` (which stops a little short of the line) with the
    bays its letters cut closed. Off that it is the drawing, and so is what lies for the most part in `redrawn` (what the eraser model
    painted off the balloon map: a frame's corner, a burst's rays). -> those ends with their soft edge on the `paper` (HxW bool), or None."""
    import cv2
    ys, xs = _span(tm)
    if not len(ys):
        return None
    m = 3 * LINE_W
    z = np.s_[max(0, ys.min() - m):ys.max() + 1 + m, max(0, xs.min() - m):xs.max() + 1 + m]
    t, b = tm[z], inb[z]
    was, off = (np.abs(x[z].astype(np.int32) - paper).sum(axis=2) > 90 for x in (im, out))
    gone = was & ~off & t   # the letters' ink that was painted over
    if not (dilate(gone, 1) & off).any() or not b.any():
        return None
    reach, _whole, mass = line_mass(off, b, stroke_window(gone))
    if not mass.any():
        return None
    dist = cv2.distanceTransform((~mass).astype(np.uint8), cv2.DIST_L2, 5)
    _n, lab = cv2.connectedComponents(off.astype(np.uint8), connectivity=8)
    hit = np.unique(lab[mass & off])
    joined = np.isin(lab, hit[hit > 0])
    rim = joined & dilate(reach, 2) & (dist <= LINE_W + 3)
    n, lab, st, _ = cv2.connectedComponentsWithStats((joined & (dist > (float(np.median(dist[rim])) if rim.any() else 0.0) + 0.5)).astype(np.uint8), connectivity=8)
    top = np.zeros(n)
    np.maximum.at(top, lab.ravel(), dist.ravel())
    size = np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    ok = (top <= LINE_W + 3) & (np.bincount(lab[dilate(t, 2)], minlength=n) >= 0.9 * size)
    ok &= np.bincount(lab[dilate(gone, 1)], minlength=n) >= np.maximum(2, 0.2 * size)
    ok &= np.bincount(lab[redrawn[z]], minlength=n) <= 0.6 * size
    side = dilate(opened(b, max(4, int(letter_size(im, tm))), cv2.MORPH_CLOSE, cv2.MORPH_RECT), 4)
    ok &= np.bincount(lab[side], minlength=n) >= 0.8 * size
    ok[0] = False
    if not ok.any():
        return None
    got, res = ok[lab], np.zeros(tm.shape, bool)
    res[z] = got | dilate(got, 1) & ~joined
    return res


def line_letters(im, tm, inb, txt, box=False):
    """A piece's letters that stand on its balloon's drawn outline (a letter's top or foot touches the line): ink that sticks out
    of the line into the balloon. The line and what lies behind it are one mass that the balloon's paper does not reach (as in
    past_outline); what is too thin for that mass and hangs on it, farther out than the line is uneven, under the piece's text
    mask `tm` and in its letters' colour, is a letter (`txt`: every piece's mask). Not where the outline itself turns into the
    balloon (a cloud's corner), and not ink that runs on past the mask (art, a tail's line). `box`: a drawn box; where its tail
    begins its line can go round a bit of the ground outside (LINE_HOLLOW), that is no letter either.
    -> those letters down to the line, with their soft edge on the paper (HxW bool), or None."""
    import cv2
    ys, xs = _span(tm & inb)
    if not len(ys) or inb.sum() < 100:
        return None
    H, W = tm.shape
    ssz = letter_size(im, tm & inb)
    m = 3 * LINE_W
    ys, xs = _span(tm)
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + 1 + m), max(0, xs.min() - m), min(W, xs.max() + 1 + m)
    t, b, sub = dilate(tm[y0:y1, x0:x1], 2), inb[y0:y1, x0:x1], im[y0:y1, x0:x1].astype(np.int32)
    paper = map_paper(im, inb)
    off = np.abs(sub - paper).sum(axis=2) > 90
    own = t & b & off
    if not own.any():
        return None
    reach, whole, mass = line_mass(off, b, stroke_window(own))
    q = 3 * LINE_W
    if not mass.any():
        return None
    out = cv2.distanceTransform((~mass).astype(np.uint8), cv2.DIST_L2, 5)
    n, lab, st, _ = cv2.connectedComponentsWithStats(off.astype(np.uint8), connectivity=8)
    hit = np.unique(lab[mass & off])
    joined = np.isin(lab, hit[hit > 0])
    # (no larger than the piece's free letters: a frame under the mask counts as a letter there)
    free = (np.bincount(lab[t & b], minlength=n) >= 0.9 * st[:, cv2.CC_STAT_AREA]) & ~np.isin(np.arange(n), hit)
    free[0] = False
    if free.any():
        free &= st[:, cv2.CC_STAT_AREA] >= max(6, 0.05 * st[free, cv2.CC_STAT_AREA].max())
    if free.sum() >= 3:
        ssz = min(ssz, float(np.percentile(np.minimum(st[free, cv2.CC_STAT_WIDTH], st[free, cv2.CC_STAT_HEIGHT]), 90)))
    rim = joined & dilate(reach, 2) & (out <= LINE_W + 3)   # its side towards the paper
    thick = float(np.median(out[rim])) if rim.any() else 0.0
    far = joined & (out > thick + 0.5)
    n, lab, st, _ = cv2.connectedComponentsWithStats(far.astype(np.uint8), connectivity=8)
    if n < 2:
        return None
    size = np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    top = np.zeros(n)
    np.maximum.at(top, lab.ravel(), out.ravel())
    ok = np.bincount(lab[t], minlength=n) >= 0.9 * size
    need, inked = max(LINE_LETTER, 0.55 * ssz), np.ones(n)
    # (no dot; and not what lies off the balloon: ink well past its closed map)
    ok &= st[:, cv2.CC_STAT_AREA] >= 0.1 * ssz ** 2
    # (nor a drawn line with what touches it, a caption's frame or the line between two joined balloons: many letters high and
    # wide, or next to nothing of its box)
    wide, high = st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]
    ok &= (np.minimum(wide, high) <= 3 * ssz) & (st[:, cv2.CC_STAT_AREA] >= 0.08 * wide * high)
    past = ~dilate(whole[q:-q, q:-q] > 0, 2 * LINE_W)
    side = np.ones(past.shape, bool)
    side[1:-1, 1:-1] = False
    if (reach & past & side).any():   # (the outline is open there; a closed one holds the letters, wherever its map ends)
        ok &= np.bincount(lab[past], minlength=n) <= 0.1 * size
    # (nor a part of a fat letter that stands on the line and is one with it: such a letter goes or stays whole)
    fat = mass & (cv2.distanceTransform(whole, cv2.DIST_L2, 5)[q:-q, q:-q] > 2 * LINE_W)
    ok[np.unique(lab[dilate(fat, 2)])] = False
    turn = (cv2.distanceTransform(whole, cv2.DIST_C, 3) == 1) & (cv2.boxFilter(1 - whole.astype(np.float32), -1, (2 * q + 1,) * 2) < OUTLINE_TURN)
    turns = np.bincount(lab[dilate(turn, LINE_W)[q:-q, q:-q]], minlength=n) >= 0.3 * size
    # the letters' colour: their fullest pixels; a thin letter is mostly soft edge, a blend of that colour and the paper
    letters = t & b & far
    if letters.any():
        d = np.abs(sub - paper).sum(axis=2)
        own = np.median(sub[letters & (d >= np.percentile(d[letters], 70))], axis=0) - paper
        part = ((sub - paper) @ own) / max(1.0, float(own @ own))
        ink = (part > 0.15) & (np.abs(sub - paper - part[..., None] * own).sum(axis=2) <= 90)
        full = np.zeros(n)
        np.maximum.at(full, lab.ravel(), np.where(ink, part, 0).ravel())
        inked = np.bincount(lab[ink], minlength=n) / size   # (a small mark's soft edge is much of it)
        ok &= (inked >= 0.6) & (full >= 0.5)
        # (a turn drawn in the line's colour is the line; letters in a colour of their own cannot be)
        line = mass & off & dilate(reach, LINE_W)
        if line.any():
            of = np.median(sub[line & (d >= np.percentile(d[line], 70))], axis=0) - paper
            # (another colour, not only a paler one: what is left of it beside the letters' own direction)
            if np.abs(of - own * max(0.0, float(of @ own)) / max(1.0, float(own @ own))).sum() > 90:
                turns[:], need = False, LINE_LETTER / 2
    ok &= ~turns
    ok[0] = False
    low = ok & (top >= thick + 0.7 * need)
    ok &= (top >= thick + need) & (inked >= 0.8)
    if not ok.any():
        return None
    # (what stands close beside such a letter, a little lower or softer, belongs to it)
    ok |= low & (np.bincount(lab[dilate(ok[lab], max(2, int(ssz / 3)))], minlength=n) > 0)
    # a ragged outline (rays, tufts, a drawn rim): beside such a piece others stick out that are no letters (one is a corner)
    others = far & ~dilate(txt[y0:y1, x0:x1], 2)
    share = np.bincount(lab[others], minlength=n)
    others &= ((share >= 0.5 * size) & (share >= 0.1 * ssz ** 2))[lab]
    m = 4 * LINE_W
    for i in np.flatnonzero(ok):
        x, y, w, h = st[i, :4]
        near = np.s_[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
        near = np.bincount(lab[near][others[near]], minlength=n)
        ok[i] = near.sum() <= 0.5 * size[i] or (near > 0).sum() < 2
    # ... and under a long mask they are many, and nearly all of them slim
    slim = ok & (np.minimum(wide, high) <= 0.6 * ssz)
    if slim.sum() >= max(4, 0.7 * ok.sum()):
        ok &= ~slim
    if box:   # (under a letter the line goes on: the ground outside does not come into it. An open line: no answer, a letter)
        d = np.abs(sub - paper).sum(axis=2)
        for i in np.flatnonzero(ok):
            one = lab == i
            clear = d < 0.5 * np.median(d[one & (d >= np.percentile(d[one], 70))])
            k, ground = cv2.connectedComponents(clear.astype(np.uint8), connectivity=4)
            home = np.bincount(ground[b & clear], minlength=k)
            # (20 px: not a pale speck in the line itself, a letter's foot can stand on one)
            outside = (np.bincount(ground[mass & clear], minlength=k) >= 20) & (home < 0.1 * max(1, home.sum()))
            outside[0] = False
            ok[i] = outside[ground[one]].mean() < LINE_HOLLOW
    if not ok.any():
        return None
    got = ok[lab]
    res = np.zeros((H, W), bool)
    res[y0:y1, x0:x1] = got | dilate(got, 1) & ~joined
    return res


def halved_letters(im, tm, inb, cut):
    """A piece's letters that stand just clear of its balloon's drawn outline and that the cut there (`cut`: past_outline) would halve:
    ink that hangs together, apart from the line, under the piece's text mask `tm`, at least half of it on the balloon's map `inb`.
    A long thin bit is none (a broken outline). -> those letters with their soft edge on the paper (HxW bool), or None."""
    import cv2
    ys, xs = _span(tm)
    if not len(ys) or not (cut & tm & inb).any():
        return None
    z = np.s_[max(0, ys.min() - 4):ys.max() + 5, max(0, xs.min() - 4):xs.max() + 5]
    off = np.abs(im[z].astype(np.int32) - map_paper(im, inb)).sum(axis=2) > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats(off.astype(np.uint8), connectivity=8)
    size, ssz = st[:, cv2.CC_STAT_AREA], letter_size(im, tm & inb & ~cut)   # (pieces of a broken outline are no letters)
    thin, long = (f(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) for f in (np.minimum, np.maximum))
    ok = (np.bincount(lab[dilate(tm[z], 2)], minlength=n) >= 0.9 * size) & (np.bincount(lab[inb[z]], minlength=n) >= 0.5 * size)
    ok &= (np.bincount(lab[cut[z]], minlength=n) > 0) & (size >= max(12, 0.1 * ssz ** 2)) & (long <= 3 * ssz)
    ok &= (thin >= ssz / 3) | (long <= 1.6 * ssz)
    ok[np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))] = False
    ok[0] = False
    if not ok.any():
        return None
    res = np.zeros(tm.shape, bool)
    res[z] = ok[lab] | dilate(ok[lab], 1) & ~off
    return res


def straight_on(piece, line, t, away):
    """Is `piece` the soft edge of a drawn line that leaves the text mask `t`? A thin straight strip, the `line` runs beside it, and
    from one of its ends goes on straight ahead to the mask's edge, most of that way `away` from the balloon: a letter ends under the
    mask, and the balloon's own outline, a black ground or a tone beside its stroke is no such line, nor are the strokes of letters
    one under the other on that outline, where it turns off behind the last of them. HxW bools."""
    import cv2
    ys, xs = np.nonzero(piece)
    vx, vy, x, y = (float(v) for v in cv2.fitLine(np.stack([xs, ys], axis=1).astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel())
    along, aside = (xs - x) * vx + (ys - y) * vy, (ys - y) * vx - (xs - x) * vy
    if np.ptp(along) < 2 * LINE_W or np.abs(aside).max() > 1.5 or dilate(line & ~piece, 2)[piece].mean() < 0.8:
        return False
    H, W = t.shape
    for way, start in ((1, along.max()), (-1, -along.min())):
        shift, bare, off = 0, 0, 0   # (px the line lies beside the strip's own direction; steps without ink; steps away from the balloon)
        for k in range(1, H + W):
            at = [(int(round(y + way * (start + k) * vy + (shift + j) * vx)), int(round(x + way * (start + k) * vx - (shift + j) * vy))) for j in (0, 1, -1)]
            if not (0 <= at[0][0] < H and 0 <= at[0][1] < W) or not t[at[0]]:
                if k > LINE_W and 2 * off > k:
                    return True
                break
            on = [j for j, (v, u) in zip((0, 1, -1), at) if 0 <= v < H and 0 <= u < W and line[v, u] and abs(shift + j) <= 2 + k // 12]
            shift, bare, off = shift + (on[0] if on else 0), bare + (not on), off + bool(away[at[0]])
            if bare > 2 + k // 12:
                break
    return False


def past_outline(im, tm, inb, r, box=None):
    """The part of a piece's text mask `tm` (grown by `r`) that lies past its balloon's drawn outline. A line the finder
    found has its whole box for a mask, and a box can reach over the balloon's outline (a tail's line read as a letter, a
    text wider than it is): the outline and the art behind it got the paper's colour. Only a mask that is a box, and only
    where the balloon's map `inb` ends at a drawn line all along the way the mask leaves it (`box`: the piece's own box; the
    reader's letters beside it are no box, but the finder's box under them is one): a map that stops short of
    letters has paper and a letter here and there on that way, and stays. -> (that part, the outline's own pixels under the
    mask: the map often holds its inner edge, the outline's ink past the map, the letters between the two), HxW bools of the
    picture's size; None: nothing to cut; False: a letter stands on the outline (line_reach), nothing may be cut."""
    import cv2
    ys, xs = _span(tm)
    if not len(ys):
        return None
    part = tm[max(0, int(box[1])):int(box[3]), max(0, int(box[0])):int(box[2])] if box is not None else tm[:0]
    if max(float(tm[ys.min():ys.max() + 1, xs.min():xs.max() + 1].mean()), float(part.mean()) if part.size else 0.0) < 0.90:
        return None
    H, W = tm.shape
    m = r + LINE_W + 4
    y0, y1, x0, x1 = max(0, ys.min() - m), min(H, ys.max() + 1 + m), max(0, xs.min() - m), min(W, xs.max() + 1 + m)
    t, b, sub = tm[y0:y1, x0:x1], inb[y0:y1, x0:x1], im[y0:y1, x0:x1].astype(np.int32)
    off = dilate(t, r) & ~b
    if not (off & t).any():
        return None
    paper = map_paper(im, inb)
    dark = (np.abs(sub - paper).sum(axis=2) > 90) & (paper.sum() - sub.sum(axis=2) > 90)
    way = t & ~b & dilate(b, 1)   # the pixels where the mask leaves the map
    if way.sum() < 6:
        return None
    met = way & dilate(dark, 2)
    if met.sum() < OUTLINE_MET * way.sum():
        return None
    # ... drawn in ink: a line of the art seen through the balloon, where its map stops short, is much paler than the letters
    con = np.where(dark, paper.sum() - sub.sum(axis=2), 0).astype(np.float32)
    ink_in = t & b & dark
    ink = con[ink_in]
    full = float(np.percentile(ink, 90)) if ink.size else 0.0
    if (cv2.dilate(con, np.ones((9, 9), np.uint8))[met] >= OUTLINE_TONE * full).mean() < 0.95:
        return None
    # ... and only when the balloon ends there: thick letters across the end of a map that stops short are a dark line too,
    # but round them the balloon's paper goes on, and what lies behind them is reached from the map (gaps of up to 2 px in a
    # drawn line do not count)
    behind = dilate(t, r + 4) & ~dilate(b, LINE_W + 2)
    _n, lab = cv2.connectedComponents((~dilate(dark, 1)).astype(np.uint8), connectivity=4)
    go = np.unique(lab[b & (lab > 0)])
    if not behind.any() or np.isin(lab, go[go > 0])[behind].mean() > OUTLINE_OPEN:
        return None
    # the line: the dark ink joined to where the mask meets it, as far from the ground behind it as the line is thick, with
    # its soft edge. Ink that goes on from there into the balloon is a letter that touches the outline, and goes
    # (all that is not reached from the map is one mass: where it is thicker than a letter's stroke it is the outline with
    # what lies behind it, tone, black or colour. The light pixels in the narrow gaps between letters are reached too)
    reach = np.isin(lab, go[go > 0])
    for _i in range(2 * LINE_W):
        reach |= dilate(reach, 1) & ~dark
    far = cv2.morphologyEx((~reach).astype(np.uint8), cv2.MORPH_OPEN, np.ones((2 * LINE_W + 1,) * 2, np.uint8)) > 0
    _n, lab = cv2.connectedComponents(dark.astype(np.uint8), connectivity=8)
    hit = np.unique(lab[dilate(met, 2) & dark])
    joined = np.isin(lab, hit[hit > 0])
    ink = joined & dilate(~b, LINE_W - 1) & dilate(b, LINE_W + 3)
    deep = cv2.distanceTransform((~far).astype(np.uint8), cv2.DIST_L2, 5)
    side = ink & dilate(reach, 2)   # its side towards the balloon
    deep = deep > min(LINE_W + 3, float(np.median(deep[side])) + 1.5 if side.any() else LINE_W + 3)
    more = joined & deep & ~b   # (ink of such a letter past the map: not cut)
    more &= dilate(more & dilate(reach, 2), 3)
    # (what sticks out of the line as it is drawn round the whole balloon is a letter that touches it or crosses it: the mask is
    # not cut then, or the part of the letter that is joined to the line would stay. Past the map a letter ends under the mask
    # and has ink on both sides of the line; the art runs on, or stands behind the balloon only)
    din, dout = (cv2.distanceTransform(np.pad(x, 1, mode="edge").astype(np.uint8), cv2.DIST_C, 3)[1:-1, 1:-1] for x in (b, ~b))
    own = np.median(sub[ink_in], axis=0) if ink_in.any() else None   # (the letters' colour)
    deep_in, reach_out = line_reach(im, inb, paper, own)
    # (where the outline itself turns into the balloon, a cloud's corner or a head before it, its own ink reaches in: no letter.
    # Letters cut out of the map at its edge are closed first)
    k = 3 * LINE_W
    whole = cv2.morphologyEx(np.pad(b, k, mode="edge").astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k + 1, k + 1), np.uint8))
    inner = cv2.distanceTransform(whole, cv2.DIST_C, 3)
    turn = (inner == 1) & (cv2.boxFilter(1 - whole.astype(np.float32), -1, (2 * k + 1,) * 2) < OUTLINE_TURN)
    inner, turn = inner[k:-k, k:-k], dilate(turn, deep_in + LINE_W)[k:-k, k:-k]
    stub = ink & ~deep & t & b & (din > deep_in + 1)
    least = max(OUTLINE_LETTER, r * r // 2)   # (less ink than that is no letter on a page of this size)
    if stub.sum() >= least:   # (up to 3 px, or a long thin stretch: the line itself is uneven, on an old print)
        n, lab, st, _ = cv2.connectedComponentsWithStats(stub.astype(np.uint8), connectivity=8)
        size = st[:, [cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT]]
        text = (size.min(axis=1) >= 4) & (size.max(axis=1) <= 2 * LINE_W)   # (a stroke's end)
        text[np.unique(lab[stub & (din > deep_in + 3)])] = True
        text &= (size.max(axis=1) <= 2 * LINE_W) | (st[:, cv2.CC_STAT_AREA] >= 2.5 * size.max(axis=1))
        text[np.unique(lab[stub & turn])] = text[0] = False
        if st[text, cv2.CC_STAT_AREA].sum() >= least:
            return False
    stick = t & ~b & joined & (dout > reach_out + 1) & (con > 0.5 * full)
    if stick.any() and own is not None:
        stick &= np.abs(sub - own).sum(axis=2) <= 90
        n, lab, st, _ = cv2.connectedComponentsWithStats(stick.astype(np.uint8), connectivity=8)
        ends, far = np.zeros(n, bool), np.zeros(n, bool)   # (those with ink joined to the line on its other side too)
        ends[np.unique(lab[stick & dilate(t & joined & (inner > deep_in + 1) & ~turn, deep_in + reach_out + 6)])] = True
        far[np.unique(lab[stick & (dout > reach_out + 3)])] = True
        ends[np.unique(lab[stick & dilate(~t, 1)])] = ends[0] = False
        ends &= far
        line = con > 0.5 * full   # (its core, too: it can be darker than the letters' colour, soft edges and all)
        line &= cv2.morphologyEx(line.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2 * LINE_W + 1,) * 2, np.uint8)) == 0
        for i in np.flatnonzero(ends):   # (a panel's frame beside a balloon's tail)
            ends[i] = not straight_on(lab == i, line, t, dout > reach_out + LINE_W)
        if st[ends, cv2.CC_STAT_AREA].sum() >= least:
            return False
    off &= ~dilate(more, 2) | ink & ~deep
    ink &= ~deep
    line = dilate(ink, 1) & b & dilate(t, r)
    # letters between the map and the line: what is left of the mask there, as big as a letter, on the balloon's paper and in the
    # letters' ink (a corner of the line that points into the balloon is all ink, the art behind it is paler or has no paper)
    gap = dilate(t, r) & ~b & ~(off | ink)
    n, lab, st, _ = cv2.connectedComponentsWithStats(gap.astype(np.uint8), connectivity=8)
    size = np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    light, strong = (np.bincount(lab[m], minlength=n) / size for m in (np.abs(sub - paper).sum(axis=2) <= 90, con > 0.5 * full))
    ok = (size >= OUTLINE_GAP[0]) & (light >= OUTLINE_GAP[1]) & (strong >= OUTLINE_GAP[2])
    ok[0] = False
    res = np.zeros((4, H, W), bool)
    res[:, y0:y1, x0:x1] = off, line, ink & ~b, ok[lab]
    return tuple(res)


def outline_cuts(im, lay, tlab, blab, ids, kept):
    """past_outline for the pieces `ids` that are erased, for the erase and for its report alike: what is no letter to the
    one is none to the other. A piece's own letters past the map (off_map_letters) stay its text, and so do the other
    pieces' masks. -> (the text masks without the pixels cut, those pixels, the outlines' own pixels, the letters between a
    map and its outline, and the letters that stand on an outline (line_letters) or just clear of it (halved_letters))."""
    rm = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # erase_mask's growth
    out, off, rims, short, stand = tlab, *(np.zeros(tlab.shape, bool) for _ in range(4))
    found, held = [], set()
    for b in lay["blocks"]:
        if b["id"] not in ids or b.get("bubble") is None or b["bubble"] in held:
            continue
        inb = blab == b["bubble"] + 1
        res = past_outline(im, tlab == b["id"], inb, rm, b["bbox"]) if inb.sum() >= 100 else None
        if res is False:
            held.add(b["bubble"])   # (one answer for the whole balloon: erased as if nothing of it were known)
        elif res is not None:
            res = np.stack(res)
            ys, xs = _span(res.any(axis=0))
            win = np.s_[:, ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(ys) else np.s_[:, :0, :0]
            found.append((b, win, res[win].copy()))   # (the window only: a large page can have a hundred such lines)
    for b, win, part in found:
        if b["bubble"] in held:
            continue
        cut, line, ring, gap = res = np.zeros((4, *tlab.shape), bool)
        res[win] = part
        tm, inb = tlab == b["id"], blab == b["bubble"] + 1
        others = dilate(np.isin(out, [i for i in ids if i != b["id"]]), rm)
        cut &= ~others
        got = off_map_letters(im, tm, cut, inb, kept | line | ring, rm)   # (under a box over the whole balloon its ring is no letter)
        if got is not None:
            cut &= ~got
        rims |= line & ~kept
        off |= cut | line
        short |= gap & (blab == 0) & ~(others | kept)
        out = np.where(tm & (cut | line), 0, out)
    lines = box_lines(im, lay, tlab, blab, ids, rm)
    if lines is not None:
        out, off, short = np.where(lines, 0, out), off | lines, short & ~lines
    for b in lay["blocks"]:   # (a drawn box too: box_lines has its line, and what stands on that line is a letter there as well)
        if b["id"] in ids and b.get("kind") == "text" and b.get("bubble") is not None:
            tm, inb = tlab == b["id"], blab == b["bubble"] + 1
            for got in (line_letters(im, tm, inb, tlab > 0, bool(lay["bubbles"][b["bubble"]].get("taken"))), halved_letters(im, tm, inb, off)):
                if got is not None:
                    stand |= got & ~kept
    if lines is not None:
        stand &= ~lines
    if stand.any():
        off, rims = off & ~stand, rims & ~stand
        out = np.where(stand & np.isin(tlab, ids), tlab, out)
    return out, off, rims, short, stand


def grown_within(mask, r, win):
    """dilate(mask, r) inside the window `win` (y0, y1, x0, x1), zero outside it: the same pixels, without growing the
    whole page. A box-mask sound effect's letter size is its box's height, and an elliptic kernel that big run over a
    whole page cost minutes. Only the mask's pixels within r of the window reach it, so the work stays on the window and
    that part of the mask. Past GROW_PLAIN the kernel is not run: a pixel is in when its distance to the mask is under
    the nearest offset the kernel leaves out, out when over the farthest offset it holds (cv2's ellipse rows end at
    round(sqrt(r * r - dy * dy)), so the two lie within half a pixel of r), and the few in between are looked up in
    the kernel's rows one by one. -> HxW bool."""
    import cv2
    H, W = mask.shape
    out = np.zeros((H, W), bool)
    y0, y1, x0, x1 = max(0, int(win[0])), min(H, int(win[1])), max(0, int(win[2])), min(W, int(win[3]))
    if y1 <= y0 or x1 <= x0:
        return out
    if r <= 0:
        out[y0:y1, x0:x1] = mask[y0:y1, x0:x1]
        return out
    # the part of the mask that can reach the window: the window grown by r, cut to the mask's own extent there
    gy0, gy1, gx0, gx1 = max(0, y0 - r), min(H, y1 + r), max(0, x0 - r), min(W, x1 + r)
    g = mask[gy0:gy1, gx0:gx1]
    rows, cols = np.flatnonzero(g.any(axis=1)), np.flatnonzero(g.any(axis=0))
    if not len(rows):
        return out
    cy0, cy1 = min(y0, gy0 + rows[0]), max(y1, gy0 + rows[-1] + 1)
    cx0, cx1 = min(x0, gx0 + cols[0]), max(x1, gx0 + cols[-1] + 1)
    m = mask[cy0:cy1, cx0:cx1]
    oy, ox = y0 - cy0, x0 - cx0
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    if r <= GROW_PLAIN:
        out[y0:y1, x0:x1] = (cv2.dilate(m.astype(np.uint8), k) > 0)[oy:oy + y1 - y0, ox:ox + x1 - x0]
        return out
    half = k.sum(axis=1).astype(np.int64) // 2   # each kernel row: dx from -half to +half (rows are centred)
    dys = np.arange(-r, r + 1, dtype=np.int64)
    held = half * half + dys * dys
    # offsets left out: past a row's end, or above / below the kernel
    left = min(int(((half + 1) ** 2 + dys * dys).min()), (r + 1) * (r + 1))
    d = cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[oy:oy + y1 - y0,
                                                                                        ox:ox + x1 - x0]
    lo, hi = np.sqrt(left) - 0.01, np.sqrt(int(held.max())) + 0.01   # 0.01: room for the float distance
    res = d < lo
    py, px = np.nonzero((d >= lo) & (d <= hi))
    if len(py):
        if len(py) * len(dys) > GROW_BAND:   # a long band: run the kernel on the cut-out instead
            res = (cv2.dilate(m.astype(np.uint8), k) > 0)[oy:oy + y1 - y0, ox:ox + x1 - x0]
        else:
            cs = np.zeros((m.shape[0], m.shape[1] + 1), np.int32)
            np.cumsum(m, axis=1, out=cs[:, 1:])
            py, px = py + oy, px + ox
            hit = np.zeros(len(py), bool)
            for dy, h in zip(dys, half):
                yy = py + dy
                ok = (yy >= 0) & (yy < m.shape[0]) & ~hit
                if not ok.any():
                    continue
                yy, xx = yy[ok], px[ok]
                a, b = np.clip(xx - h, 0, m.shape[1]), np.clip(xx + h + 1, 0, m.shape[1])
                hit[np.flatnonzero(ok)[cs[yy, b] - cs[yy, a] > 0]] = True
            res[py[hit] - oy, px[hit] - ox] = True
    out[y0:y1, x0:x1] = res
    return out


def unerased(job, page, opts=None):
    """Pieces the page now letters that its erase kept (the erase ran with the keep defaults, before the translation
    decided to letter an unsure piece, such as a sound effect with 🔊 on): their source lettering is still in
    clean/<page>.png, so the page must be erased again before it is lettered. -> sorted unit ids ([] when the page was
    not erased yet or nothing is missing)."""
    rp = os.path.join(job, "clean", page + ".json")
    lay = read_json(os.path.join(job, "layout", page + ".json"))
    if not lay or not os.path.isfile(rp):
        return []
    opts = opts or job_options(job)
    done = set(((read_json(rp, {}) or {}).get("units") or {}).keys())
    trans = read_json(os.path.join(job, "trans", page + ".json"), {}) or {}
    tr = {int(k): v for k, v in (trans.get("units") or {}).items()}
    known = {b.get("id") for b in lay.get("blocks") or []}
    # (a piece none of whose blocks is in the layout has no box: the erase report skips it, so it would be listed here
    # at every edit and the page erased again each time)
    return sorted(u["id"] for u in lay["units"]
                  if u["id"] in tr and not keep_of(u, tr[u["id"]], opts) and (trans_text(tr[u["id"]]) or "").strip()
                  and str(u["id"]) not in done and any(i in known for i in u.get("blocks") or []))


class Lama:
    long_side = 1024   # a bigger picture is given to the model scaled down to this long side

    def __init__(self, path=None, dev=None, long_side=None):
        """`dev`: "cpu" = off the graphics card (an added text box's small part: worker/boxes.py); None = the card when
        there is one."""
        import torch
        self.torch = torch
        self.dev = dev or device()
        self.long_side = long_side or self.long_side
        self.model = torch.jit.load(path or lama_file(), map_location=self.dev).eval()

    def __call__(self, img, mask):
        """img HxWx3 uint8, mask HxW bool -> HxWx3 uint8 (whole crop)."""
        torch = self.torch
        h, w = mask.shape
        scale = min(1.0, float(self.long_side) / max(h, w))
        if scale < 1.0:
            sw, sh = max(8, int(w * scale)), max(8, int(h * scale))
            im_s = np.array(Image.fromarray(img).resize((sw, sh), Image.LANCZOS))
            mk_s = np.array(Image.fromarray(mask.astype(np.uint8) * 255).resize((sw, sh), Image.NEAREST)) > 127
        else:
            im_s, mk_s = img, mask
        ph, pw = (-im_s.shape[0]) % 8, (-im_s.shape[1]) % 8
        im_p = np.pad(im_s, ((0, ph), (0, pw), (0, 0)), mode="reflect")
        mk_p = np.pad(mk_s, ((0, ph), (0, pw)), mode="reflect")
        x = torch.from_numpy(im_p).permute(2, 0, 1)[None].float().div(255).to(self.dev)
        m = torch.from_numpy(mk_p.astype(np.float32))[None, None].to(self.dev)
        with torch.no_grad():
            y = self.model(x, m)
        y = (y[0].permute(1, 2, 0).clamp(0, 1).mul(255).round().byte().cpu().numpy())[:im_s.shape[0], :im_s.shape[1]]
        if scale < 1.0:
            y = np.array(Image.fromarray(y).resize((w, h), Image.LANCZOS))
        return y


GRAIN = 1.2          # paper_grain: paper whose fine unevenness (std of a channel round its local mean) is less is even: a fill stays as painted
GRAIN_OFF = 9        # paper_grain: ... measured this far (px) off every line and letter: the shimmer a JPEG has round them is no grain
GRAIN_CELLS = (24, 16, 10)   # paper_grain: the side (px) of the pieces of clean paper the grain is taken from
GRAIN_NEAR = 90      # paper_grain: paper beside a fill: within this (sum over R, G, B) of the fill's colour
GRAIN_EVEN = 8       # own_paper: even paper: nine tenths of it within this (sum over R, G, B) of its colour (white balloons 0 to 3, old scans 12 to 25)
GRAIN_PAST = 24      # own_paper: paper past a balloon's map this much farther (sum over R, G, B) off its colour than the paper on it is not the balloon's
GRAIN_TINT = 20      # paper_grain: ... and no print of another tint (their colours differ by less than this (sum) once the brightness is taken off)
GRAIN_SAME = 36      # paper_grain: paper past a drawn box's line is the box's paper too: their colours differ by less than this (sum) ...
GRAIN_LIKE = 1.2     # ... and its grain is at most this many times what the box's own ground had between the letters (more: a dot screen)
GRAIN_FEW = 0.1      # paper_grain: ... and the pieces cover at least this part of the fill's size of it: the same few over and over are a pattern, no grain
GRAIN_LEFT = 0.6     # paper_grain: a place of the eraser model with less than this part of the grain beside it is a smooth patch too
GRAIN_PALE = 12      # paper_grain: ... and so is what it painted in a fill's colour where the paper's own lies this far (sum) from it


def apart(a, b):
    """How far two pictures (uint8), or a picture and one colour, lie apart at each pixel: the sum over R, G, B, 255 at most."""
    import cv2
    r, g, b = cv2.split(cv2.absdiff(a, b if isinstance(b, np.ndarray) else tuple(float(round(v)) for v in b) + (0.0,)))
    return cv2.add(cv2.add(r, g), b)


def places(mask, margin):
    """The places of a page's mask (uint8, 0 / 1), found on a quarter of its size: what lies within some 6 px is one place. ->
    for each: its crop of the page, `margin(its longer side)` px round it, and its own pixels there (uint8, 0 / 1)."""
    import cv2
    h, w = mask.shape
    low = cv2.resize(cv2.copyMakeBorder(mask * 255, 0, -h % 4, 0, -w % 4, cv2.BORDER_CONSTANT, value=0), None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(cv2.min(low, 1), np.ones((3, 3), np.uint8)), connectivity=8)
    for i in range(1, n):
        x, y, a, b = (int(v) for v in st[i, :4])
        g = margin(4 * max(a, b)) // 4
        y0, y1, x0, x1 = max(0, y - g), y + b + g, max(0, x - g), x + a + g
        one = cv2.resize(cv2.inRange(lab[y0:y1, x0:x1], i, i), None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
        z = np.s_[4 * y0:min(h, 4 * y1), 4 * x0:min(w, 4 * x1)]
        yield z, cv2.min(mask[z], one[:z[0].stop - z[0].start, :z[1].stop - z[1].start])


def smooth_ground(sub, pc):
    """The ground's colour at every pixel of a crop `sub`, from its clean paper `pc` (uint8, 1 = paper) alone: 8 px means, and
    where there is no paper the means of ever wider surroundings. -> uint8, the crop's shape."""
    import cv2
    h, w = pc.shape
    small = lambda a: cv2.boxFilter(a, cv2.CV_16U, (8, 8), anchor=(0, 0), normalize=False, borderType=cv2.BORDER_CONSTANT)[::8, ::8].astype(np.float32) / 64
    steps = [np.dstack([small(cv2.copyTo(sub, pc)), small(pc)])]
    while min(steps[-1].shape[:2]) > 1:
        a = steps[-1]
        steps.append(cv2.resize(a, ((a.shape[1] + 1) // 2, (a.shape[0] + 1) // 2), interpolation=cv2.INTER_AREA))
    col = np.zeros(steps[-1].shape[:2] + (3,), np.float32) + np.float32(cv2.mean(sub, pc)[:3])
    for a in reversed(steps):
        col = cv2.resize(col, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_LINEAR).reshape(a.shape[:2] + (3,))
        k = np.minimum(1.0, a[..., 3:] / 0.25)   # (a mean of a few pixels counts less)
        col = col * (1 - k) + k * a[..., :3] / np.maximum(a[..., 3:], 1e-6)
    col = np.clip(np.round(cv2.blur(col, (3, 3))), 0, 255).astype(np.uint8).reshape(col.shape)
    return cv2.resize(col, None, fx=8, fy=8, interpolation=cv2.INTER_LINEAR)[:h, :w]


def fine(sub, pc):
    """The fine unevenness of a crop's clean paper `pc` (uint8, 1 = paper): what is left of it round its mean over 15 px. ->
    (that, int16, 0 off `pc`; its std, the mean of the three channels)."""
    import cv2
    num = cv2.boxFilter(cv2.copyTo(sub, pc), cv2.CV_16U, (15, 15), normalize=False)   # (225 px x 255 at most)
    den = cv2.max(cv2.boxFilter(pc, cv2.CV_16U, (15, 15), normalize=False), 1)
    rest = cv2.subtract(sub, cv2.divide(num, cv2.merge([den, den, den]), dtype=cv2.CV_8U), mask=pc, dtype=cv2.CV_16S)
    return rest, float(cv2.meanStdDev(rest, mask=pc)[1].mean())


def smooth_places(out, im, redrawn):
    """What the eraser model left smooth on grainy paper in its places `redrawn`, with far less grain than the source's paper
    round them: a whole place in one colour (no line, no drawing in it), or the part of one where it went on with a fill
    beside it, in the fill's colour; with a grain of its own too where the paper is darker there (or lighter) than the fill:
    beside the fill's own new shade it stood as a pale spot. -> bool, the page's shape."""
    import cv2
    got = np.zeros(redrawn.shape, bool)
    for z, one in places(redrawn.astype(np.uint8), lambda size: 24):
        sub, pic = im[z], out[z]
        hue = cv2.mean(pic, one)[:3]
        kept = (pic == sub).all(axis=2)
        paper = (apart(sub, hue) < GRAIN_NEAR) & ~redrawn[z] & kept
        paper = cv2.erode(paper.astype(np.uint8), np.ones((7, 7), np.uint8))   # (3 px off every line and letter)
        if cv2.countNonZero(paper) < 200:
            continue
        rest, dev = fine(pic, one)
        least = GRAIN_LEFT * fine(sub, paper)[1]
        if dev < least and cv2.minMaxLoc(apart(pic, hue), mask=one)[1] < GRAIN_SAME:
            got[z] |= one > 0
            continue
        fill = (~(kept | redrawn[z])).astype(np.uint8)
        if not fill.any():
            continue
        nine = lambda a: cv2.boxFilter(a, cv2.CV_32F, (9, 9), normalize=False)   # (its unevenness over 9 px)
        still = one & (nine(np.square(rest, dtype=np.float32).mean(axis=2)) < least * least * nine(one))
        mean = np.clip(nine(cv2.copyTo(pic, one)) / np.maximum(nine(one), 1)[:, :, None], 0, 255).astype(np.uint8)
        a, b = smooth_ground(pic, fill), smooth_ground(sub, paper)
        near = apart(mean, a)
        line = cv2.dilate((apart(pic, a) >= GRAIN_NEAR).astype(np.uint8), np.ones((9, 9), np.uint8))
        pale = one & ~line & (cv2.add(near, near) < apart(mean, b)) & (apart(a, b) >= GRAIN_PALE)
        for parts, rim in ((still, 13), (pale, 9)):   # (with a rim: the 9 px reached past it. No line is that near)
            n, lab = cv2.connectedComponents(cv2.morphologyEx(parts, cv2.MORPH_OPEN, np.ones((9, 9), np.uint8)))
            for i in range(1, n):
                part = cv2.inRange(lab, i, i) & 1
                wide = cv2.dilate(part, np.ones((rim, rim), np.uint8))
                by = wide & fill
                if not by.any() or parts is still and cv2.minMaxLoc(apart(pic, cv2.mean(pic, by)[:3]), mask=part)[1] >= GRAIN_SAME:
                    continue   # (smooth, but not all of it in the fill's colour: a soft shade is the model's own)
                got[z] |= (wide & one) > 0
    return got


def cut_letters(im, lg, tm, gone):
    """What lies round a piece's letters stays as drawn (letters_on_ground's answer `lg`, its mask `tm`), but for the letters of other pieces
    that go as well (`gone`: all that is erased): the tops of the next line, which reach in under the mask, stood there alone. A drawn line runs
    on past the masks. -> a map of them, and of what is the others' beside the mask."""
    import cv2
    z, go, col = lg
    out = gone & ~tm
    ink = (np.abs(im[z].astype(np.int32) - col).sum(axis=2) > 90) & ~go
    n, lab = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    size, under = np.bincount(lab.ravel(), minlength=n), np.bincount(lab[(gone | tm)[z]], minlength=n)
    cut = (under >= 0.7 * size) & (np.bincount(lab[out[z]], minlength=n) > 0) & (np.bincount(lab[tm[z]], minlength=n) > 0)
    cut[0] = False
    if cut.any():
        out[z] |= dilate(cut[lab], 2)
    return out


def own_paper(pc, sub, on, mine):
    """paper_grain's clean paper `pc` (uint8) of a crop `sub` for the fill `mine` on the balloons `on` (their maps): without what
    lies past them, if the balloon's own paper is even and that is of another colour. (A balloon without a drawn outline beside
    a very pale drawing: the drawing's colour and pattern came into the letters' places and along the balloon's edge.)"""
    import cv2
    if cv2.countNonZero(cv2.copyTo(mine, on)) < 0.9 * cv2.countNonZero(mine):
        return pc
    here, past = cv2.copyTo(pc, on), cv2.copyTo(pc, 1 - on)
    if cv2.countNonZero(here) < 200 or not cv2.countNonZero(past):
        return pc
    # (by the tenth of each that is farthest off the balloon's colour: a white gutter can be joined to it as well)
    tone = np.median(sub[here > 0], axis=0)
    far = [np.percentile(np.abs(sub[a > 0] - tone).sum(axis=1), 90) for a in (here, past)]
    return here if far[0] <= GRAIN_EVEN and far[1] >= far[0] + GRAIN_PAST else pc


def paper_grain(out, im, redrawn, theirs=None, blab=None):
    """What the paper fills painted on the erased picture `out` (of the eraser model's places `redrawn` only the smooth ones)
    gets the grain of the paper beside it, and its shade where the paper darkens: one even colour stood as a smooth patch on an
    old scan. The grain is the source's own (`im`): pieces of clean paper near the fill, taken and turned over by a fixed seed
    (the same page gives the same picture). A drawn box filled up to its line has no paper left, or a small rest: it gets the
    grain of the same paper past the line, if its own ground showed such a grain between the letters. White and even paper has
    none: nothing is changed there. `theirs`: fills that have their grain, no part of one beside them. `blab`: the balloon maps (own_paper).
    `out` is changed in place."""
    import cv2
    flat = cv2.inRange(cv2.absdiff(out, im), (0, 0, 0), (0, 0, 0)) ^ 255
    redrawn = redrawn & ~smooth_places(out, im, redrawn)
    if theirs is not None:
        redrawn |= theirs
    flat[redrawn] = 0
    if not flat.any():
        return
    flat &= 1
    grow = lambda a, r: cv2.dilate(a, np.ones((2 * r + 1, 2 * r + 1), np.uint8))
    for z, mine in places(flat, lambda size: 32 + min(32, size // 4)):
        fz, sub = flat[z], im[z]
        hue = cv2.mean(out[z], mine)[:3]
        off = (apart(sub, hue) >= GRAIN_NEAR).astype(np.uint8)
        # clean paper: near the fill's colour, 3 px off every line, letter and drawing, outside the fills; first what is joined to
        # this one, then any (past the line of a drawn box)
        line = grow(off, 3)
        clean = (line | grow(fz | redrawn[z], 1)) ^ 1
        _, cl = cv2.connectedComponents((clean | grow(mine, 4)) & (grow(off & (fz ^ 1), 3) ^ 1), connectivity=4)
        near = np.zeros(int(cl.max()) + 1, np.uint8)
        near[cl[mine > 0]] = 1
        near[0] = 0
        on = np.isin(blab[z], [n for n in np.unique(blab[z][mine > 0]) if n]).astype(np.uint8) if blab is not None else None
        for pc, own in ((clean & near[cl], True), (clean, False)):
            pc = pc if on is None else own_paper(pc, sub, on, mine)
            if cv2.countNonZero(pc) < 200:
                continue
            far = np.subtract(cv2.mean(sub, pc)[:3], hue)
            if np.abs(far - far.mean()).sum() >= GRAIN_TINT or not own and np.abs(far).sum() >= GRAIN_SAME:
                continue
            rest, dev = fine(sub, pc)
            bare = pc & (grow(off, GRAIN_OFF) ^ 1)
            if cv2.countNonZero(bare) < 50 or cv2.meanStdDev(rest, mask=bare)[1].mean() < GRAIN:
                continue
            if not own:
                ground = mine & (line ^ 1)
                if cv2.countNonZero(ground) < 60 or dev > GRAIN_LIKE * fine(sub, ground)[1]:
                    continue
            for c in GRAIN_CELLS:   # (the top left corners of the pieces that hold clean paper only)
                piece = np.ones((c, c), np.uint8)
                at = cv2.erode(pc, piece, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT, borderValue=0)
                if cv2.countNonZero(cv2.dilate(at, piece, anchor=(c - 1, c - 1))) >= max(200, GRAIN_FEW * cv2.countNonZero(mine)):
                    break
            else:
                continue
            at = np.flatnonzero(at)
            most = int(np.ceil(3 * dev))
            rest = np.clip(rest, -most, most)   # (no speck twice)
            x0, y0, bw, bh = cv2.boundingRect(mine)
            m, pic = mine[y0:y0 + bh, x0:x0 + bw], out[z][y0:y0 + bh, x0:x0 + bw]
            if own:
                shade = smooth_ground(sub, pc)[y0:y0 + bh, x0:x0 + bw]
                cv2.copyTo(shade, m * (apart(shade, pic) < 60), pic)   # (past a fold the paper has another shade: the fill's own colour)
            grain = np.zeros((bh, bw, 3), np.int16)
            cells = np.add.reduceat(np.add.reduceat(m, np.arange(0, bh, c), axis=0, dtype=np.int32), np.arange(0, bw, c), axis=1)
            cy, cx = np.nonzero(cells)
            dice = np.random.default_rng(0)
            # (turned over by chance: out of a small rest of paper the same specks came in rows)
            at, turn = at[dice.integers(len(at), size=len(cy))], dice.choice((-1, 1), (len(cy), 2))
            for a, b, p, (v, u) in zip((cy * c).tolist(), (cx * c).tolist(), at.tolist(), turn.tolist()):
                sy, sx = divmod(p, pc.shape[1])
                to = grain[a:a + c, b:b + c]
                to[:] = rest[sy:sy + c, sx:sx + c][::v, ::u][:to.shape[0], :to.shape[1]]
            cv2.add(pic, grain, dst=pic, mask=m, dtype=cv2.CV_8U)
            break


DARK_PAPER = 110     # letters_only: a balloon whose paper is darker than this (mean of R, G, B) is a dark one
BOX_FILLED = 0.9     # letters_only: a text mask that fills this share of its box is the box itself, not the letters
BOX_WIDE = 1.0       # letters_only: ... and a box over a balloon, not one round the words, reaches past them by more than this many letters (without
                     # a balloon map: on every side)
GROUND_SHARE = 0.55  # plain_ground: the commonest colour's share of the box (an oval fills 0.78 of the box round it)
EVEN_PAPER = 0.9     # boxed_letters: this share of the balloon off its letters is as good as one colour (else paper seen through, a painting)
LETTER_DIFF = 150    # boxed_letters: letters differ from their paper by more than this (sum of R, G, B); a drawing's tones by less
FAR_MARKS = 60       # boxed_letters: more marks than this far from the words are a print, not dots
GLOW = 30            # boxed_letters: so far off the paper (sum of R, G, B) a letter's glow still shows
STRAY_LEAST = 150    # strayed: so many px painted over off its balloon (the outline, the drawing round it) ...
STRAY_SHARE = 0.004  # ... on a large balloon this share of it, are no soft edge of a letter: the erase left the balloon
DRAWN_THICK = 11     # drawing_lost: thicker than this (px) it is no line and no stroke of a letter
DRAWN_LOST = 0.3     # drawing_lost: this share of the box past its balloon was such drawing and is gone


def plain_ground(im, box, r):
    """The balloon or caption box under a text box with no balloon map (a black balloon that touches a black frame is one region
    with it, so none was found): in the box, the largest field of its commonest colour with all that lies in it, without what
    is as thin as a drawn line (a frame, the outline of a face beside it: they would close the drawing in). -> HxW bool or None."""
    import cv2
    H, W = im.shape[:2]
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(box[2])), min(H, int(box[3]))
    if x1 - x0 < 16 or y1 - y0 < 16:
        return None
    sub = im[y0:y1, x0:x1]
    same = np.abs(sub.astype(np.int32) - map_paper(sub, np.ones(sub.shape[:2], bool))).sum(axis=2) < 60
    if same.mean() < GROUND_SHARE:
        return None
    k = LINE_W + r
    core = cv2.morphologyEx(np.pad(same, k, mode="edge").astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))[k:-k, k:-k]
    n, lab, st, _ = cv2.connectedComponentsWithStats(core, connectivity=4)
    if n < 2:
        return None
    i = 1 + int(st[1:, cv2.CC_STAT_AREA].argmax())
    _n, hl = cv2.connectedComponents(np.pad(lab != i, 1, constant_values=True).astype(np.uint8), connectivity=4)
    out = np.zeros((H, W), bool)
    out[y0:y1, x0:x1] = (hl != hl[0, 0])[1:-1, 1:-1]
    return out if out[y0:y1, x0:x1].mean() >= GROUND_SHARE else None


def balloon_under(im, b, tlab, blab, r):
    """The balloon under a piece whose text mask is its whole box: its balloon map, else the plain ground there (plain_ground).
    -> HxW bool, or None: the mask is no box, or there is no such ground (letters on a drawing)."""
    x0, y0, x1, y1 = [max(0, int(v)) for v in b["bbox"]]
    part = tlab[y0:y1, x0:x1]
    mine, free = int((part == b["id"]).sum()), int(((part == 0) | (part == b["id"])).sum())   # (a neighbour's box over a corner of it does not count)
    if mine < 0.5 * part.size or mine < BOX_FILLED * free or not mine:
        return None
    inb = blab == b["bubble"] + 1 if b.get("bubble") is not None else None
    if inb is not None and inb.any():
        return inb if inb.sum() >= 100 else None
    return plain_ground(im, b["bbox"], r) if b.get("kind") == "text" else None


def letters_cut(im, tm, paper, col, least):
    """Does the box `tm` cut through a letter: a mark of the letters' colour `col`, partly under it and partly off it, with the
    balloon's paper all round it, not larger than half the box?"""
    import cv2
    H, W = tm.shape
    ys, xs = _span(tm)
    half = 0.5 * min(ys.max() - ys.min() + 1, xs.max() - xs.min() + 1)
    m = int(np.clip(half, 8, 120))
    z = np.s_[max(0, ys.min() - m):min(H, ys.max() + m + 1), max(0, xs.min() - m):min(W, xs.max() + m + 1)]
    sub, t = im[z].astype(np.int32), tm[z]
    diff = np.abs(sub - paper).sum(axis=2)
    n, lab, st, _ = cv2.connectedComponentsWithStats((diff > 90).astype(np.uint8), connectivity=8)
    area, under = st[:, cv2.CC_STAT_AREA], np.bincount(lab[t], minlength=n)
    cut = (area >= least) & (under >= 0.2 * area) & (under < 0.9 * area) & (np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= half)
    cut[0] = False
    for i in np.flatnonzero(cut):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 6):y + h + 6, max(0, x - 6):x + w + 6]
        c = lab[win] == i
        if (diff[win][dilate(c, 5) & ~dilate(c, 1)] < 60).mean() >= 0.8 and np.abs(np.median(sub[win][c], axis=0) - col).sum() <= 120:
            return True
    return False


def larger_word(sub, lab, st, some, letters, size, col, diff):
    """Is there a word in larger letters among the marks `some` (true per label of `lab`, their boxes `st`), beside the `letters` of `size`: a mark
    over 3 times as large, in their colour `col`, the paper all round it (`diff`: off it), written with strokes no thinner than theirs and
    thin for its height? (Heavy letters that touch are one mark. What goes round the letters is the balloon's outline. Farther out than a drawn
    line is thick it must still be paper: a white face in a black line, half behind a black balloon, was painted black.)"""
    import cv2
    thin = None
    for i in np.flatnonzero(some & (np.maximum(st[:, 2], st[:, 3]) > 3 * size)):
        x, y, w, h = [int(v) for v in st[i, :4]]
        far = LINE_W + 4
        win = np.s_[max(0, y - far - 1):y + h + far + 1, max(0, x - far - 1):x + w + far + 1]
        c = lab[win] == i
        like = np.minimum(st[:, 2], st[:, 3]) <= 1.5 * min(max(w, h), 2 * min(w, h))   # (they stand close: the next letter is no ground, a panel is)
        like[0] = False
        ring = dilate(c, far) & ~dilate(c, 1) & ~dilate(like[lab[win]] & ~c, 1)
        if np.abs(np.median(sub[win][c], axis=0) - col).sum() > 120 or not ring.any() or (diff[win][ring] < 60).mean() < 0.85 \
                or letters[y:y + h, x:x + w].sum() > 0.5 * letters.sum():
            continue
        if thin is None:
            thin = float(cv2.distanceTransform(letters.astype(np.uint8), cv2.DIST_L2, 3).max())
        if 0.8 * thin <= cv2.distanceTransform(np.pad(c, 1).astype(np.uint8), cv2.DIST_L2, 3).max() <= 0.2 * min(max(w, h), 2 * min(w, h)):
            return True
    return False


def boxed_letters(im, tm, inb, r, kept=None):
    """A piece's letters where its text mask `tm` is a whole box over its balloon, read off the picture: ink on the balloon's
    paper, dark or light, wholly inside the balloon's map `inb` (its edge is the outline or the art behind it), and at its edge or
    past it what is of the letters' colour and size, under the mask and with the balloon's paper all round it. Nothing that touches
    `kept` text. -> (window, in it: the letters, what is painted for them (their soft edge up to `r` px), its colours (the paper
    beside them), and the letters' size), or None: no plain paper, no letters, or not sure to have them all."""
    import cv2
    H, W = tm.shape
    ys, xs = _span(tm | inb)
    y0, y1, x0, x1 = max(0, ys.min() - 8), min(H, ys.max() + 9), max(0, xs.min() - 8), min(W, xs.max() + 9)
    sub, sin, t = im[y0:y1, x0:x1].astype(np.int32), inb[y0:y1, x0:x1], tm[y0:y1, x0:x1]
    paper = map_paper(im, inb)
    diff = np.abs(sub - paper).sum(axis=2)
    if (diff[sin] < 60).mean() < 0.5:
        return None
    # (the map can have holes at the letters)
    nh, hl = cv2.connectedComponents(np.pad(~sin, 1, constant_values=True).astype(np.uint8), connectivity=4)
    full = (hl != hl[0, 0])[1:-1, 1:-1]
    rim = full & dilate(np.pad(~full, 1, constant_values=True), 2)[1:-1, 1:-1]   # (the picture's edge ends a map too)
    ink = diff > 90
    n, lab, st, _ = cv2.connectedComponentsWithStats((ink & full).astype(np.uint8), connectivity=8)
    area = st[:, cv2.CC_STAT_AREA]
    ok = (np.bincount(lab[dilate(t, 2)], minlength=n) >= 0.9 * area) & (area >= 3)
    ok[np.unique(lab[rim])] = ok[0] = False
    if kept is not None:
        ok[np.unique(lab[kept[y0:y1, x0:x1]])] = False
    wide, high = st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]
    ok &= ~((wide > 0.6 * sin.any(axis=0).sum()) & (high > 0.6 * sin.any(axis=1).sum()) & (area < 0.25 * wide * high))   # (a second line inside the outline)
    edge = dilate(rim, LINE_W)
    ok &= ~((np.bincount(lab[edge], minlength=n) >= area) & (np.maximum(wide, high) >= 4 * np.minimum(wide, high)))   # (a bit of the outline)
    if area[ok].sum() < 12:
        return None
    low = np.minimum(wide, high)
    big = ok & (area >= max(6, 0.05 * area[ok].max()))
    size = float(np.median(low[big]))   # (the letters' height)
    # (far from the words: specks of an outline's soft edge, bits of a print; a mark in the words' own colour clear of the outline is
    # one of them, the dots of a "... ." at the end of a line, a colon; so is one at the outline that goes on such a row)
    far = np.setdiff1d(np.flatnonzero(ok), lab[dilate(big[lab], max(3, int(2 * size)))])
    ok[far] = False
    if 0 < len(far) <= FAR_MARKS:
        strong = np.percentile(diff[big[lab]], 98)
        hue = np.median(sub[big[lab] & (diff >= 0.75 * strong)], axis=0) - paper
        at_line, row = np.isin(far, lab[edge]), []
        for last in (False, True):
            by = dilate(np.isin(lab, row), max(3, int(2 * size))) if last and row else None
            for i in far[at_line == last] if by is not None or not last else ():
                x, y, w, h = st[i, :4]
                c = lab[y:y + h, x:x + w] == i
                v = sub[y:y + h, x:x + w][c][diff[y:y + h, x:x + w][c].argmax()] - paper
                if np.abs(v).sum() >= 0.4 * strong and v @ hue >= 0.9 * np.sqrt((v @ v) * (hue @ hue)) \
                        and (by is None or (by[y:y + h, x:x + w] & c).any()):
                    ok[i] = True
                    row.append(i)
    letters = ok[lab]
    col = np.median(sub[letters & (diff >= 0.75 * np.percentile(diff[letters], 98))], axis=0)
    even = diff[full & ~dilate(letters, r + 1) & (diff < 90)]
    if np.abs(col - paper).sum() < LETTER_DIFF or not even.size or (even < 40).mean() < EVEN_PAPER:
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area = st[:, cv2.CC_STAT_AREA]
    under = np.bincount(lab[dilate(t, 2)], minlength=n)
    past = (under >= 0.9 * area) & (np.bincount(lab[~full | rim], minlength=n) > 0) & (area >= 6) & ~np.isin(np.arange(n), lab[letters])
    past &= np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= 2 * size
    past[0] = False
    for i in np.flatnonzero(past):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 6):y + h + 6, max(0, x - 6):x + w + 6]
        c = lab[win] == i
        round_it = dilate(c, 5) & ~dilate(c, 1)
        if (diff[win][round_it] < 60).mean() >= 0.8 and np.abs(np.median(sub[win][c], axis=0) - col).sum() <= 120 \
                and (kept is None or not (c & kept[y0:y1, x0:x1][win]).any()):
            letters |= lab == i
    # (sure only if no letter is left: ink that stands into the balloon past the edge of its outline, or within a letter's width of
    # the words (a letter that hangs on the outline), or a mark on the balloon's paper under the box: right beside the words, or a
    # little farther in their colour; a bit of the drawing the balloon and a line close in lies farther off)
    least = max(6, 0.1 * float(np.median(area[np.unique(lab[letters])])))
    rest = ink & t & ~letters & (kept[y0:y1, x0:x1] == 0 if kept is not None else True)
    deep = full & ~dilate(np.pad(~full, 1, constant_values=True), 4)[1:-1, 1:-1]
    m, left, sl, _ = cv2.connectedComponentsWithStats((rest & (deep | dilate(letters, int(size)))).astype(np.uint8), connectivity=8)
    if (sl[1:, cv2.CC_STAT_AREA] >= max(6, least / 2)).any():
        return None
    # (the map can leave out a letter on the outline: a gap with the balloon on two opposite sides, no more than a letter wide; on light paper:
    # beside a dark balloon such a gap shows the drawing, as light as its letters)
    k, body = max(9, int(size)) | 1, np.pad(full, 1).astype(np.uint8)
    gap = (cv2.morphologyEx(body, cv2.MORPH_CLOSE, np.ones((1, k), np.uint8)) | cv2.morphologyEx(body, cv2.MORPH_CLOSE, np.ones((k, 1), np.uint8))) > 0
    gap = (gap & ~dilate(~gap, 4))[1:-1, 1:-1] & ~full
    if paper.mean() > DARK_PAPER and (rest & gap & (np.abs(sub - col).sum(axis=2) <= 120)).sum() >= max(6, least / 2):
        return None
    if letters_cut(im, tm, paper, col, least):
        return None
    # (... nor a word in larger letters, on a part of the balloon the ground under the box does not hold: it stayed under the new words)
    whole = (under >= 0.9 * area) & (area >= least)
    whole[np.unique(lab[letters])] = whole[0] = False
    if kept is not None:
        whole[np.unique(lab[kept[y0:y1, x0:x1]])] = False
    whole &= np.bincount(lab[dilate(rim, LINE_W + 4)], minlength=n) < 0.98 * area   # (all of it along the map's edge: a dark balloon's white outline, or a piece of it)
    if larger_word(sub, lab, st, whole, letters, size, col, diff):
        return None
    some = (under >= 0.5 * area) & (area >= least) & (np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]) <= 3 * size)
    some[np.unique(lab[letters])] = some[0] = False
    for cut, side in ((y0 > 0, lab[0]), (y1 < H, lab[-1]), (x0 > 0, lab[:, 0]), (x1 < W, lab[:, -1])):
        if cut:   # (the drawing, going on past the window)
            some[np.unique(side)] = False
    beside, by = (np.isin(np.arange(n), lab[dilate(letters, int(k * size))]) for k in (2, 4))
    for i in np.flatnonzero(some & by):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 6):y + h + 6, max(0, x - 6):x + w + 6]
        c = lab[win] == i
        if (c & rest[win]).any() and (diff[win][dilate(c, 5) & ~dilate(c, 1)] < 60).mean() >= 0.6 \
                and (beside[i] or np.abs(np.median(sub[win][c], axis=0) - col).sum() <= 120):
            return None
    # what is painted: the letters with their soft edge, on the balloon only (a letter past its map: with its own edge)
    go = dilate(letters, r) & full & ~rim | dilate(letters, 1) & (diff < 90) | letters
    if kept is not None:
        go &= ~kept[y0:y1, x0:x1]
    clean = full & (diff < 60) & ~dilate(ink, 2)
    if clean.sum() < 50:
        return None
    wide = max(15, int(0.3 * min(sin.any(axis=0).sum(), sin.any(axis=1).sum()))) | 1
    col = paper_near(sub, clean, paper, wide)
    # (... and what fades from them into the paper, a soft glow, off the outline: its paper is the balloon's own beyond the glow,
    # so that no tint of it comes back with the paint; then its faint rim goes, too)
    near = dilate(letters, max(r, int(2 * size)))
    for low in (GLOW, GLOW // 3):
        soft = (np.abs(sub - col).sum(axis=2) > low) & deep & near
        _n, sl = cv2.connectedComponents((soft | letters).astype(np.uint8), connectivity=8)
        soft &= np.isin(sl, np.unique(sl[letters]))
        if kept is not None:
            soft &= ~kept[y0:y1, x0:x1]
        if (soft & ~go).sum() < 0.1 * letters.sum():   # (no glow: noise, a JPEG's edge)
            break
        for past in (int(1.5 * size), int(0.5 * size), 3):
            bare = clean & ~dilate(soft, max(3, past))
            if bare.sum() >= 200:
                col = paper_near(sub, bare, np.median(sub[bare], axis=0), wide)
                break
        go |= soft
    return (slice(y0, y1), slice(x0, x1)), letters, go, col, size


def letters_only(im, lay, tlab, blab, ids, kept, strays=None):
    """🔒 The careful way for a piece whose text mask is its whole box over a balloon (the finder's box; on a flat picture the
    balloon's own rectangle): its letters alone, each with the paper beside it (boxed_letters); nothing of it is filled as a
    balloon or given to the eraser model, so the erase cannot leave the letters. For the pieces `strays` (their erase reached the
    outline or the drawing: strayed); without it, for the pieces in a dark balloon: the black of a frame, of an outline, of a
    night sky is that balloon's paper too, so where it ends is never certain, and what such a line closes in (a whole panel, a
    face) was filled as a letter of the balloon. A box round the words only does not reach that far: as before. So does a piece without
    a balloon map whose box is not past its words on every side (words on open ground), and one whose letters are not all found.
    -> {block id: boxed_letters}."""
    got, r = {}, max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # (erase_mask's growth)
    for b in lay["blocks"]:
        if b["id"] not in ids or strays is not None and b["id"] not in strays:
            continue
        inb = balloon_under(im, b, tlab, blab, r)
        if inb is None or strays is None and map_paper(im, inb).mean() > DARK_PAPER:
            continue
        one = boxed_letters(im, tlab == b["id"], inb, r, kept)
        if one is None:
            continue
        (rows, cols), letters, size = one[0], one[1], one[4]
        ys, xs = _span(letters)
        x0, y0, x1, y1 = b["bbox"]
        free = (xs.min() + cols.start - x0, ys.min() + rows.start - y0, x1 - 1 - xs.max() - cols.start, y1 - 1 - ys.max() - rows.start)
        mapped = b.get("bubble") is not None and (blab == b["bubble"] + 1).any()
        if min(free) <= BOX_WIDE * size if not mapped else strays is None and max(free) <= BOX_WIDE * size:
            continue
        got[b["id"]] = one
    return got


LINE_PAST = 1.45   # (letters_on_lines: a letter's square holds this much more strokes than one line that runs through it)


def _beside(a, b, size, reach=0.8):
    """Do two marks (x, y, width, height) stand side by side on one line, or one over the other in a column, no more than a letter apart
    (`reach` times their `size`)?"""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    dx, dy = max(ax, bx) - min(ax + aw, bx + bw), max(ay, by) - min(ay + ah, by + bh)   # (the gap; under 0: as far as they share)
    return -dy >= 0.5 * min(ah, bh) and dx <= reach * size or -dx >= 0.5 * min(aw, bw) and dy <= reach * size


def _level(a, b, room, step, upright):
    """Does the place `a` stand on the line of the letter `b` (x, y, width, height), in its column when the words are written `upright`:
    mostly within it, not much higher than a character of the size `step` and what a line drawn through it adds, no more than `room` away?"""
    (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
    dx, dy = max(ax, bx) - min(ax + aw, bx + bw), max(ay, by) - min(ay + ah, by + bh)
    if upright:
        return aw <= 2.7 * step and -dx >= 0.5 * min(aw, bw) and dy <= room
    return ah <= 2.7 * step and -dy >= 0.5 * min(ah, bh) and dx <= room


def marks_above(text):
    """How many marks can stand above the letters of `text`: the dots of i and j, two for each accent (a reader takes an umlaut's for one)."""
    return sum(2 if any(unicodedata.combining(m) == 230 for m in unicodedata.normalize("NFD", c)) else c in "ij" for c in unicodedata.normalize("NFC", text or ""))


def dots_first(text):
    """How many dots stand before the first letter of a line or a sentence of `text` ("...and", "“......and"): at least three for each such place."""
    runs = re.findall(r"(?:^|\s)[^\w\s.…]*((?:…|\.\s?)+)", text or "")
    return sum(max(3, 3 * r.count("…") + r.count(".")) for r in runs if "…" in r or r.count(".") > 1)


def small_marks(sub, t, letters, boxes, size, col, text, told=None, own=None):
    """The small marks that belong to the `letters` text_letters found (`boxes`: x, y, width, height of each; their size and ink `col`)
    -> HxW bool. A dot within a letter's own box (left on a hand, the eraser model drew a stroke out of it), and where the `text` read
    has signs, the ones on its line: between two letters (a colon: counted as a drawing under the words, a caption on plain paper was
    taken letter by letter), or right behind the last (a full stop). And the dots and accents right above small letters (of a few px
    each they stayed on the page, all of a caption's), when the text read has as many, and the dots of ... before a line's first letter:
    these are added to `told` (HxW bool), too. So are apostrophes, quotes and the voicing marks of kana, which stand higher than a small
    letter beside them (or at its foot, „), and the dots below one, as many as were read. `t` may hold the places of the texts beside
    this one, `own` is its own."""
    import cv2
    lum, got = sub.mean(axis=2), np.zeros(letters.shape, bool)
    signs, asks = any(not c.isalnum() and not c.isspace() for c in text or ""), any(c in "?!？！" for c in text or "")
    rows, cols = [np.flatnonzero((t if own is None else own).any(axis=k)) for k in (1, 0)]
    upright = np.ptp(rows) > 1.5 * np.ptp(cols) and any(ord(c) > 0x2E80 for c in text or "")
    a, b = (1, 0) if upright else (0, 1)   # (along the line, across it)
    lo, hi, room = boxes[:, :2], boxes[:, :2] + boxes[:, 2:4], 1 + 0.1 * size
    above, early, most = np.zeros(letters.shape, bool), np.zeros(letters.shape, bool), 0 if upright else marks_above(text)
    dots = re.search(r"…|\.\s?\.", text or "") is not None
    row, first = 0.8 if dots else 0.5, 0 if upright else dots_first(text)
    parts = [unicodedata.combining(m) for m in unicodedata.normalize("NFD", text or "")]
    below, voiced = 0 if upright else parts.count(202) + parts.count(220), 2 * parts.count(8)   # (ị, ạ, ş; だ, ぱ)
    quotes = 0 if upright else sum(2 if c in "\"“”„‟" else c in "'’‘‚`´" for c in text or "")
    under, beside = np.zeros(letters.shape, bool), np.zeros(letters.shape, bool)
    links = cv2.connectedComponentsWithStats(letters.astype(np.uint8), connectivity=8)[2][1:, :4] if dots else []   # (a dot of ... that is among the letters already)
    links = [(v[:2], v[:2] + v[2:]) for v in links if v[2:].max() <= 0.4 * size]
    for dark in (100, 150):   # (a dot joined to its letter by their soft edges is a mark of its own among the darker ones only)
        n, lab, st, _ = cv2.connectedComponentsWithStats((lum < dark).astype(np.uint8), connectivity=8)
        area, big = np.maximum(st[:, cv2.CC_STAT_AREA], 1), np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
        ok = (np.bincount(lab[letters | got], minlength=n) == 0) & (np.bincount(lab[dilate(t, 2)], minlength=n) >= 0.95 * area) & (big <= (0.7 if quotes else 0.5) * size)
        ok[0] = False
        tail, rest = [], []
        for i in sorted(np.flatnonzero(ok), key=lambda i: st[i, a]):   # (along the line: the second dot of ... stands behind the first)
            p, q = st[i, :2], st[i, :2] + st[i, 2:4]
            ok[i] = False
            at = np.s_[p[1]:q[1], p[0]:q[0]]
            c = lab[at] == i
            if np.abs(sub[at][c][np.argmin(lum[at][c])] - col).sum() > 110:
                continue
            if big[i] > 0.5 * size:   # (an apostrophe beside small letters is longer than their dots)
                rest.append((i, p, q))
                continue
            if ((lo - room <= p) & (q <= hi + room)).all(axis=1).any():
                ok[i] = True
            elif signs:
                line = (lo[:, b] - 0.2 * size <= p[b]) & (q[b] <= hi[:, b] + 0.3 * size)
                before, behind = p[a] - hi[line, a], lo[line, a] - q[a]
                before, behind = before[before >= -1], behind[behind >= -1]
                ok[i] = len(before) and before.min() <= (0.9 if len(behind) and behind.min() <= 0.9 * size else 0.4) * size
                gap = p[1] - hi[:, 1]   # (under its own ? or !, none beside it as low)
                ok[i] |= asks and ((lo[:, 0] - room <= p[0]) & (q[0] <= hi[:, 0] + room) & (gap >= 0) & (gap <= 0.4 * size)).any()
                ok[i] |= any(0 <= p[a] - e[a] <= row * size and abs(p[b] - f[b]) <= 0.15 * size for f, e in tail + links)
            if ok[i]:
                tail.append((p, q))
            elif most and ((lo[:, 0] - 0.25 * size <= p[0]) & (q[0] <= hi[:, 0] + 0.25 * size) & (np.abs(lo[:, 1] - q[1] - 0.2 * size) <= 0.3 * size)).any():
                above[at] |= c
            elif below and ((lo[:, 0] - room <= p[0]) & (q[0] <= hi[:, 0] + room) & (p[1] >= hi[:, 1] - 1) & (p[1] - hi[:, 1] <= 0.3 * size)).any():
                under[at] |= c
            else:
                rest.append((i, p, q))
        ahead = []
        for i, p, q in reversed(rest if first else []):   # (... before the first letter of a line: from it back, dot by dot, on the letters' foot)
            foot = (np.abs(hi[:, 1] - q[1]) <= 0.2 * size) & (lo[:, 0] >= q[0] - 1) & (lo[:, 0] - q[0] <= 0.9 * size)
            if (q - p).max() <= min(0.4 * size, 2 * (q - p).min()) and (foot.any() or any(0 <= f[0] - q[0] <= row * size and abs(p[1] - f[1]) <= 0.15 * size for f, _ in tail + links + ahead)):
                ahead.append((p, q))
                ok[i] = len(ahead) <= first
                early |= ok[i] & (lab == i)
        for i, p, q in rest if quotes or voiced else []:
            w, h = q - p
            if ok[i] or h < 0.15 * size or w > 1.2 * h + 1:
                continue
            on_left, on_right = p[0] - hi[:, 0], lo[:, 0] - q[0]   # (how far from the letter on its left, on its right)
            near = np.maximum(on_left, on_right)
            near = bool(quotes and h >= w) & (near >= -0.25 * size) & (near <= 0.6 * size)
            high, foot = (q[1] <= hi[:, 1] - 0.4 * size) & (p[1] >= lo[:, 1] - 0.8 * size), (p[1] >= hi[:, 1] - 0.4 * size) & (q[1] <= hi[:, 1] + 0.4 * size)
            if (near & (high | foot & any(c in "„‚" for c in text)) | (voiced > 0) & high & (on_left >= -0.6 * size) & (on_left <= 0.3 * size)).any() \
                    or quotes and h >= w and any(-1 <= f[0] - q[0] <= 0.9 * size and 0.3 * size <= e[1] - q[1] and e[1] - p[1] <= 1.7 * size for f, e in ahead):
                beside[lab == i] = True
        got |= ok[lab]
    if cv2.connectedComponents(above.astype(np.uint8), connectivity=8)[0] - 1 > 1.25 * most + 2:   # (many more of them than were read: rain, hatching)
        above[:] = False
    if beside.any():
        for x, y, w, h in cv2.connectedComponentsWithStats((letters | got).astype(np.uint8), connectivity=8)[2][1:, :4] if quotes else []:   # (those that went already: a tear beside the words is none)
            high = (y + h <= hi[:, 1] - 0.4 * size) & (y >= lo[:, 1] - 0.8 * size) & (x + w >= lo[:, 0] - 0.6 * size) & (x <= hi[:, 0] + 0.6 * size)
            accent = (lo[:, 0] - 1 <= x) & (x + w <= hi[:, 0] + 1) & (y + h <= lo[:, 1] + 0.1 * size)
            quotes -= bool(0.2 * size <= h <= 0.7 * size and h >= 1.3 * w and high.any() and not (230 in parts and accent.any()))
        n, lab, st, _ = cv2.connectedComponentsWithStats((beside & ~above).astype(np.uint8), connectivity=8)
        still = max(0, quotes) + voiced   # (the largest of them, as many as are missing; many more: rain, hatching)
        beside = np.isin(lab, 1 + np.argsort(-st[1:, cv2.CC_STAT_AREA], kind="stable")[:still if n - 1 <= 2 * still + 1 else 0])
    if cv2.connectedComponents(under.astype(np.uint8), connectivity=8)[0] - 1 > below + 1:
        under[:] = False
    if told is not None:
        told |= above | early | under | beside
    return got | above | under | beside


def letters_missed(sub, t, letters, size, col):
    """Is what text_letters found not all of the letters? (window `sub`, the text's box in it `t`, the `letters` found, their size and
    ink `col`.) So when more than a twelfth of their ink again lies under the box in marks of the same ink, faint ones too (a name in
    thin writing, a caption of which half was found: the rest stayed on the page), or when they close in something lighter than what
    lies round them: the outline of light letters."""
    import cv2
    lum, ink = sub.mean(axis=2), int(letters.sum())
    H, W = letters.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(((lum < 150) & ~dilate(letters, 2)).astype(np.uint8), connectivity=8)
    area, big = np.maximum(st[:, cv2.CC_STAT_AREA], 1), np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    ok = (np.bincount(lab[dilate(t, 2)], minlength=n) >= 0.95 * area) & (area >= 6) & (big >= 0.3 * size) & (big <= 4 * size)
    ok[0], left = False, 0
    near = dilate(letters, 2)
    off = ~dilate(letters, max(6, int(0.4 * size)))
    ground = np.median(sub[off], axis=0) if off.any() else np.full(3, 1000)   # (a dark wall seen through an O, or between two outlines)
    for i in np.flatnonzero(ok):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 5):y + h + 5, max(0, x - 5):x + w + 5]
        c = lab[win] == i
        ring = dilate(c, 4) & ~dilate(c, 2) & ~near[win]
        if ring.sum() < 6:
            continue
        g, v = np.median(sub[win][ring], axis=0), lum[win][c]
        d, way = np.median(sub[win][c][v <= np.percentile(v, 40)], axis=0) - g, col - g
        a = float((d * way).sum() / max(1.0, (way * way).sum()))   # (how far from its ground to the letters' ink; what is off that way is another ink)
        if a >= 0.35 and np.abs(d - a * way).sum() <= 45 and np.abs(np.median(sub[win][c], axis=0) - ground).sum() > 45:
            left += area[i]
    if left > ink / 12:
        return True
    n, lab, st, _ = cv2.connectedComponentsWithStats((~letters).astype(np.uint8), connectivity=4)
    inner, light = ~near, 0
    for i in range(1, n):
        x, y, w, h = st[i, :4]
        if x == 0 or y == 0 or x + w == W or y + h == H or st[i, cv2.CC_STAT_AREA] < 12:
            continue
        m = 8 + int(size / 3)
        win = np.s_[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
        c = lab[win] == i
        deep, out = c & inner[win], inner[win] & ~c & dilate(letters[win], 5) & dilate(c, m)
        deep = deep if deep.sum() >= 6 else c
        if out.sum() >= 6 and (np.median(sub[win][deep], axis=0) - np.median(sub[win][out], axis=0)).sum() > 90:
            light += int(c.sum())
    return light > ink / 12


def letters_on_lines(rest, letters, boxes, size, step, upright):
    """Letters that touch a line of the drawing as black as they are: one mark with it, so text_letters cannot take them one by one,
    and they stood on the page beside the new text. `rest`: the ink of the letters' colour left under the text's box. -> its places
    beside the `letters` found (`boxes`: x, y, width, height of each; their `size`; `step`: that of a whole character) that hold more
    strokes than a line that runs past (a balloon's outline, a lock of hair in their ink) and stand on a line of theirs; the drawn line
    goes with them there, and the eraser model draws it again. None: more of them than half of what was found."""
    import cv2
    k = max(3, int(round(size)))
    half = cv2.distanceTransform(letters.astype(np.uint8), cv2.DIST_L2, 3)
    core = max(2.0, 1.4 * float(np.percentile(half[letters], 95)))
    deep = cv2.distanceTransform(rest.astype(np.uint8), cv2.DIST_L2, 3) > core
    thin = rest & ~dilate(deep, int(core) + 1)   # (a black sleeve is no letter)

    def strokes(a):   # (how long the strokes are in a letter's square, whatever their width: both their edges; a line that runs through it: 2 k)
        rim = a & ~(cv2.erode(a.astype(np.uint8), np.uint8([[0, 1, 0], [1, 1, 1], [0, 1, 0]])) > 0)
        return cv2.boxFilter(rim.astype(np.float32), -1, (k, k), normalize=False, borderType=cv2.BORDER_CONSTANT)

    much = max(0.5 * float(np.median(strokes(letters)[letters])), LINE_PAST * k * min(2.0, 2 * float(np.percentile(half[letters], 95)) - 1))
    seen = cv2.dilate(((strokes(thin) >= much) & dilate(thin, 1)).astype(np.uint8), np.ones((k // 2 * 2 + 1,) * 2, np.uint8)) > 0
    cand = thin & seen
    n, lab, st, _ = cv2.connectedComponentsWithStats(dilate(cand, max(1, k // 6)).astype(np.uint8), connectivity=8)
    line, got = [np.array(q[:4]) for q in boxes], np.zeros(letters.shape, bool)
    left = [i for i in range(1, n)]
    for _ in range(12):   # (one beside the other)
        new = [i for i in left if any(_level(st[i, :4], q, 1.3 * size, step, upright) for q in line)]
        if not new:
            break
        got |= cand & np.isin(lab, new)
        line, left = line + [st[i, :4] for i in new], [i for i in left if i not in new]
    return None if got.sum() > 0.5 * letters.sum() else got if got.sum() >= 0.01 * letters.sum() else np.zeros(letters.shape, bool)


SLIM_LETTERS = "lI1!¡iíìîïjtfrJ|"   # text_letters: letters that can be one upright stroke in some hand
STROKES_DENSE = 1.3   # text_letters: ink of a mark over what one stroke of its width and length has (dense Chinese 1.37 to 1.6; strands of hair 1.17 at most)


def text_letters(im, tm, text, beside=None, told=None):
    """🔒 Words written on a drawing whose text mask `tm` is their whole box: the letters alone. (One box over two heads went to
    the eraser model whole, and both heads were painted away.) Dark letters, from the marks sfx_strokes finds: of one ink (a
    drawing's lines have another, or run on), letters that touch each other, and the ones on their line that the box cuts. Sure
    only when they are as many as the letters read (`text`), as thin as strokes, light all round and all there are (letters_missed); where
    they are the holes of light letters, or a drawing, they are not. -> (window, in it: the letters, what goes with them: their soft edge and their light
    halo), or None: not sure."""
    import cv2
    read = [c for c in text or "" if c.isalnum() or c in "!?¡¿！？"]
    s = sfx_strokes(im, tm) if len(read) >= 2 else None
    if s is None or light_letters(im, tm, s) is not None:
        return None
    H, W = tm.shape
    ys, xs = _span(tm)
    m = max(12, int(0.5 * min(np.ptp(ys), np.ptp(xs))))
    z = np.s_[max(0, ys.min() - m):min(H, ys.max() + m + 1), max(0, xs.min() - m):min(W, xs.max() + m + 1)]
    t, sub = tm[z], im[z].astype(np.int32)
    lum = sub.mean(axis=2)
    n, lab, st, _ = cv2.connectedComponentsWithStats((lum < 100).astype(np.uint8), connectivity=8)
    area, big, low = st[:, cv2.CC_STAT_AREA], np.maximum(st[:, 2], st[:, 3]), np.minimum(st[:, 2], st[:, 3])
    inside = np.bincount(lab[dilate(t, 2)], minlength=n) / np.maximum(area, 1)
    ok = (np.bincount(lab[s[z]], minlength=n) >= 0.7 * area) & (inside >= 0.9) & (area >= 8)
    ok[0] = False
    shaped = ok & (low >= big / 3)
    if not shaped.any():
        return None
    main = shaped & (area >= 0.3 * area[shaped].max())
    size = float(np.median(big[main]))

    def ink_of(i):   # (its darkest part: the rest of a small letter is soft edge)
        x, y, w, h = st[i, :4]
        c = lab[y:y + h, x:x + w] == i
        v = lum[y:y + h, x:x + w][c]
        return np.median(sub[y:y + h, x:x + w][c][v <= np.percentile(v, 40)], axis=0)

    def light_round(i, others=None):   # (`others`: the letters; what of the ring lies on another one says nothing about the ground)
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 5):y + h + 5, max(0, x - 5):x + w + 5]
        c = lab[win] == i
        ring = dilate(c, 4) & ~dilate(c, 2)
        bare = ring & ~dilate(others[win] & ~c, 2) if others is not None else ring
        return (lum[win][bare if bare.sum() >= 0.3 * ring.sum() else ring] > 130).mean() >= 0.75

    col = np.median([ink_of(i) for i in np.flatnonzero(main)], axis=0)
    others = []   # (as large as letters, light all round, in another ink: place, ink)
    for i in np.flatnonzero(ok):
        ink = ink_of(i)
        if np.abs(ink - col).sum() > 110 or big[i] > 1.15 * size and low[i] <= big[i] / 5:
            ok[i] = False
            if np.abs(ink - col).sum() > 110 and 0.5 * size <= big[i] <= 1.6 * size and low[i] > big[i] / 5 and inside[i] >= 0.98 and light_round(i):
                others.append((st[i, :4].copy(), ink))

    def apart(i):   # (the ground round it, other letters left out, is not the letters' ink)
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 5):y + h + 5, max(0, x - 5):x + w + 5]
        c = lab[win] == i
        ring = dilate(c, 4) & ~dilate(c, 2) & ~dilate((ok | flat)[lab[win]] & ~c, 2)
        return not ring.any() or (np.abs(sub[win][ring] - col).sum(axis=1) > 110).mean() >= 0.75

    def runs_on(i):   # (a piece of a balloon's outline or a lock of hair, cut out where the line is a little lighter: past it the same ink goes on)
        x, y, w, h = st[i, :4]
        r = int(size)
        win = np.s_[max(0, y - r):y + h + r, max(0, x - r):x + w + r]
        c = lab[win] == i
        k = np.bincount(lab0[win][c]).argmax()
        if not k or inside0[k] >= 0.9 and min(st0[k, 2], st0[k, 3]) <= 1.6 * step:   # (a word whose letters touch)
            return False
        rest = (lab0[win] == k) & ~dilate(c, 2) & ~dilate(ok[lab[win]], 2)
        if rest.sum() < max(8, 0.15 * c.sum()):
            return False
        off = np.percentile(np.abs(sub[win][rest] - col).sum(axis=1), 30)
        deep = cv2.distanceTransform((lab0[win] == k).astype(np.uint8), cv2.DIST_L2, 3)   # (a dark coat a letter touches is broad)
        return off <= 60 or off <= 90 and np.percentile(deep[rest], 90) <= 1.5 * deep[c].max()

    # (a letter that lies on a dark part of the drawing, or touches it, is one mark with it: now that the ink is known, only what is
    # as dark as the letters counts, then once more only what is just as dark. Letters that touch each other, letters the box cuts,
    # the next word: on the line of the others)
    asia = any(ord(c) > 0x2E80 for c in read)
    slim = 0 if asia else sum(c in SLIM_LETTERS for c in read)
    step = max(size, 0.9 * float(big[main].max()))   # (a syllable is written in several marks, each smaller than the letter)
    _, lab0, st0, _ = cv2.connectedComponentsWithStats(((np.abs(sub - col).sum(axis=2) <= 150) & (lum < 130)).astype(np.uint8), connectivity=8)
    inside0 = np.bincount(lab0[dilate(t, 2)], minlength=len(st0)) / np.maximum(st0[:, cv2.CC_STAT_AREA], 1)
    for near in (75, 40):
        own, as_ink = ok[lab], (np.abs(sub - col).sum(axis=2) <= near) & (lum < 100)
        n, lab, st, _ = cv2.connectedComponentsWithStats((own | as_ink).astype(np.uint8), connectivity=8)
        area, big, low = st[:, cv2.CC_STAT_AREA], np.maximum(st[:, 2], st[:, 3]), np.minimum(st[:, 2], st[:, 3])
        inside, ok = np.bincount(lab[dilate(t, 2)], minlength=n) / np.maximum(area, 1), np.bincount(lab[own], minlength=n) >= 0.5 * area
        ok[0] = False
        whole = inside >= 0.98
        flat = whole & asia & (big >= 4 * low) & (big >= 0.4 * size) & (big <= 1.25 * step)   # (the top of 言, 一, a thin ㅡ or ㅣ)
        if slim:   # (an l of 2 x 21 px stayed on the page, one of a word that went; not more of them than were read: rain, hatching)
            bar = whole & ~ok & (st[:, 3] >= 4 * st[:, 2]) & (big >= 0.7 * size) & (big <= 1.25 * step) & (area >= 8)
            bar[[i for i in np.flatnonzero(bar) if not light_round(i) or np.abs(ink_of(i) - col).sum() > 110]] = False
            flat |= bar & (bar.sum() <= slim)
        if asia:   # (the ㅣ of 네 is as long as the syllable, the marks `size` comes from are its parts: as long as another letter's stroke)
            full = whole & (area >= 8) & (st[:, 3] > 1.25 * step) & (st[:, 3] <= 2 * step)
            long = full & (low >= 0.12 * size)
            for i in np.flatnonzero(full & (low < 0.12 * size) & (big >= 4 * low)):
                flat[i] = any(abs(int(st[i, 3]) - int(st[j, 3])) <= 0.1 * st[i, 3] and abs(int(st[i, 1]) - int(st[j, 1])) <= 0.1 * st[i, 3] for j in np.flatnonzero(long))
        more = np.flatnonzero(~ok & (inside >= 0.2) & (area >= 8) & (low <= 1.4 * size) & (flat | (low >= 0.12 * size)) & (big >= np.where(whole, 0.3, 0.5) * size) & (big <= 4 * size))
        more = [i for i in more if i and (big[i] <= 1.6 * size or whole[i]) and np.abs(ink_of(i) - col).sum() <= 110 and (light_round(i) or inside[i] >= 0.9 and apart(i)) and not runs_on(i)]
        for _ in range(12):
            new = [i for i in more if not ok[i] and any(_beside(st[i, :4], st[j, :4], size, 1.6 * step / size if whole[i] else 0.8) for j in np.flatnonzero(ok & (big >= 0.5 * size)))]
            if not new:
                break
            ok[new] = True
        if near == 75:
            black = as_ink
    tall = np.flatnonzero(ok & (big >= 0.55 * size))
    # (one word of them in red or blue: it would stay on the page)
    row = [q for q in others if any(_beside(q[0], st[j, :4], size, 1.6 * step / size) for j in tall)]
    row += [q for q in others if not any(q is p for p in row) and any(_beside(q[0], p[0], size) for p in row)]
    if row:
        hue = np.median([q[1] for q in row], axis=0)
        if sum(np.abs(q[1] - hue).sum() <= 60 for q in row) >= max(2, 0.08 * len(tall)):
            return None
    # (as many as were read, or a letter in five stands on a line of the drawing and stays: more letters left beside the new text would
    # be worse than what the model makes of the box. One syllable or character is written in several marks; letters that touch are one)
    parts = 5 if asia else 1.7
    if len(tall) > parts * len(read) + 2 or np.maximum(1, np.round(big[tall] / (0.8 * size))).sum() < 0.8 * len(read):
        return None
    # (light letters in a dark outline that runs on into a line: the outline inside their D and O was taken for letters. What closes such
    # a ring in is the light letter: a stroke, with the same ink beyond it. The paper round dark letters is wider somewhere, and beyond
    # the light outline of dark ones lies the drawing)
    _, light, lst, _ = cv2.connectedComponentsWithStats((lum >= 100).astype(np.uint8), connectivity=4)
    wide, rings, strokes = cv2.distanceTransform((lum >= 100).astype(np.uint8), cv2.DIST_L2, 5), 0, {}
    for i in tall:
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2]
        c = lab[win] == i
        round_it = [k for k in np.unique(light[win][dilate(c, 1) & ~c]) if k]
        for k in round_it:
            if k not in strokes:
                x, y, w, h = lst[k, :4]
                at = np.s_[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2]
                p = light[at] == k
                past = dilate(p, 2) & (lum[at] < 100) & ~ok[lab[at]]
                strokes[k] = (2 * wide[at][p].max(), past.any() and np.abs(np.median(sub[at][past], axis=0) - col).sum() <= 60)
        most, same = max((strokes[k] for k in round_it), default=(1e9, False))
        rings += bool(same) and most < STROKE_PAPER * st[i, 3]
    if rings >= 0.5 * len(tall):
        return None
    letters = ok[lab]
    # (a drawing's lines, locks of hair or a chin: one of them far wider than most, 2.7 times and more where it was seen. Words: 1.9 at most)
    deep = cv2.distanceTransform(letters.astype(np.uint8), cv2.DIST_L2, 3)
    thick = np.array([deep[lab == i].max() for i in tall])
    # (dense letters stand in each other's ring: that is no dark ground. Letters of several strokes each only, Chinese ones above all: a
    # strand of hair among others is one stroke)
    dense = np.median(area[tall] / (2 * thick * big[tall])) >= STROKES_DENSE
    if thick.max() > 2.3 * np.median(thick) or deep.max() > 0.22 * size or np.mean([light_round(i, letters if dense else None) for i in tall if not flat[i]] or [0]) < 0.8 \
            or letters_missed(sub, t, letters, size, col):
        return None
    hidden = letters_on_lines(black & dilate(t, 2) & ~dilate(letters, 2), letters, st[tall, :4], size, step, asia and np.ptp(ys) > 1.5 * np.ptp(xs))
    if hidden is None:
        return None
    # (`beside`: the places of the other texts that go, too: where two lines' boxes lie over each other the map has one of them, and the
    # dots of the lower line's letters lay in the upper one's)
    letters |= small_marks(sub, t if beside is None else t | beside[z], letters, st[tall, :4], size, col, text, None if told is None else told[z], t)
    # (... or a crowd of small marks beside a few large ones: more than three dots, accents or small strokes a letter)
    marks = cv2.connectedComponentsWithStats(letters.astype(np.uint8), connectivity=8)[2][1:, cv2.CC_STAT_AREA]
    if (marks >= 8).sum() - len(tall) > 3 * len(tall) + 3:
        return None
    # (a letter with a light outline goes with the outline and its soft edge: left standing, the eraser model drew scribbles out of it.
    # One without, no pixel more: each is one of the drawing)
    r, go = max(3, int(np.median(low[tall])) // 3), dilate(letters | hidden, 3)
    lined = np.zeros(letters.shape, bool)
    for i in tall:
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - r - 8):y + h + r + 8, max(0, x - r - 8):x + w + r + 8]
        c = lab[win] == i
        rim = dilate(c, 2) & ~dilate(c, 1) & ~dilate(letters[win] & ~c, 1)
        ground = dilate(c, r + 6) & ~dilate(c, r + 3) & ~dilate(letters[win], r)
        if rim.sum() >= 6 and ground.sum() >= 6 and (np.median(sub[win][rim], axis=0) - np.median(sub[win][ground], axis=0)).sum() > 30:
            lined[win] |= c
    if lined.any():
        lined |= letters & ~np.isin(lab, tall) & dilate(lined, int(0.6 * size))   # (their dots and accents)
        go |= dilate(dilate(lined, r) & (lum > 190), 1)
        go |= dilate(go, 2) & dilate(lined, r + 5)
    return z, letters | hidden, go


def is_box(tm):
    """Is the text mask `tm` its text's whole box, no letter shapes (a turned box too)?"""
    import cv2
    pts = np.argwhere(tm)
    if len(pts) < 30:
        return False
    (_, _), (w, h), _ = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    return len(pts) >= BOX_MASK * (w + 1) * (h + 1)


def seen_through(im, b, tm, own, others=None, strict=False):
    """-> (the see-through balloon round the text `b` or None, its letters or None: see_through.balloon, .letters; `strict`: no letters asked).
    When that look fails, (None, None): the text is erased as ever, and an event names the error (the app logs it)."""
    try:
        ball = see_through.balloon(im, tm, own, strict)
        return ball, None if ball is None or strict else see_through.letters(im, tm, b.get("src"), ball, others)
    except Exception as e:   # noqa: BLE001 - (it changes nothing of what it is given)
        emit(through_error=e.__class__.__name__)
        return None, None


def on_label(im, b, tm, others):
    """The letters alone of the text `b` on a painted label (painted_label.letters), or None: not sure. When that look fails, None: the text is
    erased as ever, and an event names the error (the app logs it)."""
    try:
        return painted_label.letters(im, tm, b.get("src"), others)
    except Exception as e:   # noqa: BLE001 - (it changes nothing of what it is given)
        emit(label_error=e.__class__.__name__)
        return None


def same_paper(im, one, tm, beside, colour):
    """Is `colour`, what a look at plain paper took for the ground, the paper of the label `one` (on_label), that paper one even colour, and do only
    the words stand in their box `tm` (`beside`: the other texts' boxes)? On a label those looks took a shade between its paper and the ink, or one
    colour for light and shadow, and left a dull patch; an icon beside the words went with them."""
    z, on, go, paint = one
    under = paint[go].astype(np.int32)
    mid = np.median(under, axis=0)
    more = dilate(tm[z], 3) & ~dilate(go, 1) & ~beside[z] & (np.abs(im[z].astype(np.int32) - mid).sum(axis=2) > 60)
    return (np.abs(mid - np.asarray(colour, np.float32)[:3]).sum() <= 40 and (np.abs(under - mid).sum(axis=1) > 40).mean() < 0.01
            and more.sum() <= 0.1 * on.sum())   # (a balloon's round edge comes into the corners of the box)


def words_on_art(im, lay, tlab, blab, ids, kept):
    """The texts whose text mask is their whole box and which stand on a drawing, not on paper of any kind (those are erased by their
    paper: ground_box, found_balloon, letters_on_paper, complete_glyphs), with their letters alone (text_letters). Off balloons, and in a
    balloon the drawing shines through (see_through: the eraser model got the whole box, and the pale face behind the words was gone or
    scribbles). A paper that does not hold all the letters is not theirs: the ones beside it stayed on the page under the new words.
    Words on a painted label (on_label) come with the label's own paper for the places they leave.
    -> {block id: text_letters, on a label with the window without them}."""
    got = {}
    for b in lay["blocks"]:
        if b["id"] not in ids or b.get("kind") != "text":
            continue
        tm, own = tlab == b["id"], balloon_of(b, blab)
        if not is_box(tm):
            continue
        ball, one = seen_through(im, b, tm, own, (tlab > 0) & ~tm)
        if one is not None and not (one[1] & kept[one[0]]).any():
            got[b["id"]] = one
            continue
        if own is not None and ball is None:
            continue
        dots = np.zeros(tm.shape, bool)
        one = text_letters(im, tm, b.get("src"), (tlab > 0) & ~kept & ~tm, dots)
        if one is None and own is None:
            one = on_label(im, b, tm, (tlab > 0) & ~tm)
        if one is None or (one[1] & kept[one[0]]).any():
            continue
        # (nothing but the letters and their ground there, be it old paper: nothing to lose. The dots above them count as something: a name over a
        # few lines of a drawing would go by its whole box for them. A label's light and shadow count too: one colour over it is a flat patch)
        off, beside = 90 if len(one) == 3 else 40, np.zeros(tm.shape, bool)
        if len(one) > 3:
            for q in lay["blocks"]:
                if q["id"] != b["id"] and q.get("kind") == "text":
                    x0, y0, x1, y1 = [max(0, int(v)) for v in q["bbox"]]
                    beside[y0:y1, x0:x1] = True

        def bare(at):
            under = im[one[0]][at[one[0]] & (~dilate(one[2], 1) | dilate(dots[one[0]], 2))].astype(np.int32)
            return not len(under) or (np.abs(under - np.median(under, axis=0)).sum(axis=1) > off).sum() < max(40, 0.01 * len(under))

        def holds(at):   # (all the letters, but for their soft edge; or others too, which these letters lack: as before then)
            if (one[1] & ~at[one[0]]).sum() <= 0.01 * one[1].sum():
                return True
            col, more = np.median(im[one[0]][one[1]], axis=0), at.copy()
            more[one[0]] &= ~one[2]
            return (np.abs(im[more].astype(np.int32) - col).sum(axis=1) <= 110).sum() > 0.05 * one[1].sum()

        if own is None:
            if bare(tm):
                continue
            inb = found_balloon(im, b["bbox"], blab > 0)
            if inb is not None and (inb & tm).sum() >= 0.5 * tm.sum() and bare(inb & tm) and holds(inb):
                continue
            paper = ground_box(im, b["bbox"], tm, blab > 0, kept)
            if paper is not None and holds(paper[0]) and (len(one) == 3 or same_paper(im, one, tm, beside, paper[3])):
                continue
            paper = letters_on_paper(im, b["bbox"], tm, kept)
            if paper is not None and holds(paper[0]) and (len(one) == 3 or same_paper(im, one, tm, beside, paper[1])):
                continue
        got[b["id"]] = one
    return got


def on_even_ground(im, out, z, go):
    """The letters `go` (text_letters, in the window `z`) painted on `out` in the colour of the ground right round them, place by place,
    where that is one even colour or shades off softly (the eraser model drew a blush of its own on a white face, a shape beside an
    arm). -> what is left for the model: the places by a drawn line, or an edge, that runs on under the letters."""
    import cv2
    sub, pic, left = im[z].astype(np.float32), out[z], go.copy()
    n, lab, st, _ = cv2.connectedComponentsWithStats(go.astype(np.uint8), connectivity=8)
    deep = cv2.distanceTransform(cv2.copyMakeBorder(go.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT), cv2.DIST_L2, 3)[1:-1, 1:-1]
    for i in range(1, n):
        x, y, w, h = st[i, :4]
        r = int(deep[lab == i].max()) + 3   # (so far in from both sides the middle of a stroke is covered)
        m = 2 * r + 6
        win = np.s_[max(0, y - m):y + h + m, max(0, x - m):x + w + m]
        c = lab[win] == i
        ring = dilate(c, 5) & ~go[win]

        def mean_of(at, sigma):   # (the colour round each place, of the pixels `at` alone)
            k = cv2.GaussianBlur(at.astype(np.float32), (0, 0), sigma)
            return cv2.GaussianBlur(sub[win] * at[..., None].astype(np.float32), (0, 0), sigma) / np.maximum(k, 1e-6)[..., None], k

        uneven = ring & (np.abs(sub[win] - mean_of(ring, r)[0]).sum(axis=2) > 40)
        col, k = mean_of(ring & ~dilate(uneven, 2), r / 1.5)
        fill = c & ~dilate(uneven, r) & (k > 1e-3)
        pic[win][fill] = np.clip(col[fill] + 0.5, 0, 255).astype(np.uint8)
        left[win] &= ~fill
    return left


def balloon_of(b, blab):
    """The block's balloon on the map (HxW bool), or None: it has none there."""
    own = blab == b["bubble"] + 1 if b.get("bubble") is not None else None
    return own if own is not None and own.any() else None


def not_sure_through(im, lay, tlab, blab, ids, words):
    """The texts in a balloon the drawing shines through whose letters nobody is sure of (not in `words`, words_on_art's): the eraser model gets
    the whole box, and half of the drawing comes back as scribbles. -> [block ids] (their lines stay as drawn: Jobs.keep_unerased_art)."""
    got = []
    for b in lay["blocks"]:
        if b["id"] not in ids or b["id"] in words or b.get("kind") != "text" or b.get("hand"):   # (a person's own box: their word)
            continue
        tm = tlab == b["id"]
        if is_box(tm) and (im[tm].astype(np.int32).mean(axis=1) < 110).sum() >= 30 and seen_through(im, b, tm, balloon_of(b, blab), strict=True)[0] is not None:
            got.append(b["id"])
    return got


def by_letters(lay, tlab, words):
    """The layout and the text map with the pieces `words` (words_on_art) as their letters, no more as their boxes."""
    tlab, box = np.where(np.isin(tlab, list(words)), 0, tlab), {}
    for i, (z, letters, _go, *_label) in words.items():
        letters = dilate(letters, 2)   # (with a little of their ground, as a text mask has it)
        tlab[z][letters & (tlab[z] == 0)] = i
        ys, xs = _span(letters)
        box[i] = [int(xs.min()) + z[1].start, int(ys.min()) + z[0].start, int(xs.max()) + z[1].start + 1, int(ys.max()) + z[0].start + 1]
    return dict(lay, blocks=[dict(b, bbox=box[b["id"]]) if b["id"] in box else b for b in lay["blocks"]]), tlab


def strayed(im, out, lay, tlab, blab, ids, spared=None):
    """The check after an erase: the pieces whose text mask is a whole box over a balloon (balloon_under) and whose erase painted
    over more off that balloon (its outline, the drawing round it) than a letter's soft edge: STRAY_LEAST. `spared`: what paint_over
    took for such drawing and left alone (picture_beside): it counts as well, the text mask is a box there all the same.
    -> their ids (a set)."""
    import cv2
    r = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # erase_mask's growth
    boxed, inside = {}, blab > 0
    for b in lay["blocks"]:
        inb = balloon_under(im, b, tlab, blab, r) if b["id"] in ids else None
        if inb is not None:
            boxed[b["id"]] = inb
            inside |= inb
    if not boxed:
        return set()
    changed = np.abs(out.astype(np.int16) - im).sum(axis=2) > SAME_DIFF
    if spared is not None:
        changed |= spared
    changed &= ~dilate(inside, 1) & ~dilate((tlab > 0) & ~np.isin(tlab, list(boxed)), 2 * r)
    n, lab = cv2.connectedComponents(changed.astype(np.uint8), connectivity=8)
    if n < 2:
        return set()
    size, bad = np.bincount(lab.ravel(), minlength=n), set()
    for i, inb in boxed.items():
        near = np.unique(lab[dilate(inb | (tlab == i), r + LINE_W)])
        if size[near[near > 0]].sum() >= max(STRAY_LEAST, STRAY_SHARE * inb.sum()):
            bad.add(i)
    return bad


def drawing_lost(im, out, tm, inb, off):
    """Did the erase wipe the drawing beside a balloon: of the box `off` its map (a part of the text mask `tm`, grown) a good share
    was solid, neither the balloon's paper nor as thin as a line or a letter, and is painted over. (Where a map stops short of
    its letters, letters and outline went: that is the erase's work.) Or the balloon itself, one the painting shows through: as
    large a share of its own paper is another colour now."""
    import cv2
    if off.sum() < STRAY_LEAST:
        return False
    paper = map_paper(im, inb)
    was, now = (np.abs(p[inb].astype(np.int32) - paper).sum(axis=1) for p in (im, out))
    if ((was < 60) & (now > 90)).sum() >= DRAWN_LOST * inb.sum():
        return True
    ys, xs = _span(off)
    z = np.s_[max(0, ys.min() - DRAWN_THICK):ys.max() + DRAWN_THICK + 1, max(0, xs.min() - DRAWN_THICK):xs.max() + DRAWN_THICK + 1]
    far = np.abs(im[z].astype(np.int32) - paper).sum(axis=2) > 90
    solid = cv2.morphologyEx(far.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (DRAWN_THICK,) * 2)) > 0
    gone = np.abs(out[z].astype(np.int16) - im[z]).sum(axis=2) > SAME_DIFF
    return (solid & gone & off[z]).sum() >= max(STRAY_LEAST, DRAWN_LOST * off.sum())


def single_letters(im, tm, inb, r):
    """The letters under a box `tm` over the edge of its balloon `inb`, one by one, where the balloon's paper is uneven (a painting
    seen through it) or letters run on over its outline and the drawing beside it: marks in the ink of the strongest ones inside. A
    letter past the map has a light edge of the balloon's paper round it (lettering over a drawing has one, or nobody could read
    it) and is no larger than twice those inside; one joined to the outline goes with its part past it. -> HxW bool: the letters with their soft edge; with the whole balloon under the
    box, where ink like theirs is left in it that is none of them; None: no letters."""
    import cv2
    H, W = tm.shape
    ys, xs = _span(tm | inb)
    y0, y1, x0, x1 = max(0, ys.min() - 8), min(H, ys.max() + 9), max(0, xs.min() - 8), min(W, xs.max() + 9)
    sub, sin, t = im[y0:y1, x0:x1].astype(np.int32), inb[y0:y1, x0:x1], tm[y0:y1, x0:x1]
    paper = map_paper(im, inb)
    diff = np.abs(sub - paper).sum(axis=2)
    ink = t & sin & (diff > 90)
    if ink.sum() < 12:
        return None
    strong = float(np.percentile(diff[ink], 98))
    col = np.median(sub[ink & (diff >= 0.75 * strong)], axis=0)
    ink = (diff > max(90, 0.5 * strong)) & (np.abs(sub - col).sum(axis=2) <= max(120, 0.5 * strong))   # (a letter's core: its light edge parts it from a dark drawing)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area, big = st[:, cv2.CC_STAT_AREA], np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    under, out = np.bincount(lab[dilate(t, 2)], minlength=n), np.bincount(lab[~sin], minlength=n)
    ok = (under >= 0.9 * area) & (area >= 3)
    ok[0] = False
    inside = ok & (out == 0)
    if area[inside].sum() < 12:
        return None
    size = 2 * float(np.percentile(big[inside & (area >= 0.05 * area[inside].max())], 90))
    for i in np.flatnonzero(ok & (out > 0)):
        x, y, w, h = st[i, :4]
        win = np.s_[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4]
        c = lab[win] == i
        inside[i] = big[i] <= size and (diff[win][dilate(c, 3) & ~dilate(c, 1)] < 0.5 * strong).mean() >= 0.6
    letters = inside[lab]
    deep = sin & ~dilate(~sin, 4)
    # a letter that crosses the outline is one mark with it: what of it stands past the outline (as thick as it is inked round the
    # map), letter-sized, under the box and light all round, goes too. A drawn line there runs on past the box and stays
    cross = np.zeros(n, bool)
    cross[np.unique(lab[ink & t & deep])] = True
    cross &= ~inside
    cross[0] = False
    if cross.any():
        w = 0
        while w < 7 and ink[dilate(sin, w + 1) & ~dilate(sin, w)].mean() >= 0.5:
            w += 1
        m, pl, ps, _ = cv2.connectedComponentsWithStats((cross[lab] & ~dilate(sin, w)).astype(np.uint8), connectivity=8)
        held, free = np.bincount(pl[dilate(t, 2)], minlength=m), ~dilate(sin, w + 1)
        for j in range(1, m):
            x, y, bw, bh, a = ps[j]
            if a < 3 or max(bw, bh) > size or held[j] < 0.9 * a:
                continue
            win = np.s_[max(0, y - 4):y + bh + 4, max(0, x - 4):x + bw + 4]
            c = pl[win] == j
            rim = dilate(c, 3) & ~dilate(c, 1) & free[win]
            if rim.any() and (diff[win][rim] < 0.5 * strong).mean() >= 0.6:
                letters[win] |= c
    got = np.zeros((H, W), bool)
    got[y0:y1, x0:x1] = dilate(letters, 3)
    if (ink & t & deep & ~letters).sum() >= max(6, 0.02 * letters.sum()):
        got |= inb
    return got


def edges_back(lay, tlab, ids, words):
    """The text map without the `words` (text_letters of each: they went by their letters). Where two boxes lie over each other the map has one of the two texts:
    an edge of a text that is erased by its box, a strip of its own box, is given back to it (the dots of its letters stood in the box of the
    line above and stayed on the page). An edge, no more: what lies behind the words is the drawing."""
    out, gone = np.where(np.isin(tlab, list(words)), 0, tlab), np.zeros(tlab.shape, bool)
    for z, _letters, go, *_label in words.values():
        gone[z] |= go
    for b in lay["blocks"]:
        if b["id"] in words or b["id"] not in ids or b.get("kind") != "text":
            continue
        x0, y0, x1, y1 = [max(0, int(round(v))) for v in b["bbox"]]
        own, at = tlab == b["id"], np.s_[y0:y1, x0:x1]
        near = [i for i in np.unique(tlab[at]) if i in words]
        if not near or not is_box(own):
            continue
        for i in near:
            strip = tlab[at] == i
            if strip.sum() <= 0.35 * min(own.sum(), (tlab == i).sum()):
                out[at][strip & ~gone[at]] = b["id"]   # (a letter's foot in it would be taken for a line that runs into the box)
    return out


def drawn_lines(mark, dark, shape, paper, t, clear):
    """What of the marks `mark` past a balloon `shape` with the flat `paper` is a drawn line, though a letter may touch it: the
    balloon's own outline (as wide as most of the way round it is inked; ink between its paper and the outside) and straight lines
    that run on out of the text's box `t`, up to where they are as wide as a letter that crosses them. `dark`: all ink there, the
    outline can be blacker than the letters; `clear`: what is nobody else's. -> (the outline's band, its soft edges, the lines, the
    room inside the outline), HxW bools."""
    import cv2
    H, W = mark.shape
    whole = closed(shape, 4 * LINE_W)
    gap = closed(whole, 12 * LINE_W) & ~whole
    n, lab, st, _ = cv2.connectedComponentsWithStats(gap.astype(np.uint8), connectivity=8)
    # (a hole that a letter left in the map: ink and paper; between two curves or beside a tail lies the outside)
    gap = 10 * np.bincount(lab[gap & ~dark & ~paper], minlength=n) < st[:, cv2.CC_STAT_AREA]
    gap[0] = False
    whole = (whole | gap[lab]).astype(np.uint8)
    far, deep = (cv2.distanceTransform(q, cv2.DIST_L2, 5) for q in (1 - whole, whole))

    def inked(dist):
        """How many px from the map's edge most of the way round it is ink; 0: it is not, or that goes on (a dark ground, no line)."""
        wide = 0
        for d in range(1, 2 * LINE_W + 1):
            way = (dist > d - 1) & (dist <= d) & clear
            if way.any() and dark[way].mean() >= 0.5:
                wide = d
            elif d > 3 and wide < d - 2:
                return wide
        return 0

    def line():
        band = (far > 0) & (far <= out + 1) | (deep > 0) & (deep <= within + 1 if within else deep < 0)
        return band, band & ((far > out) | (deep > within))
    band, soft, room = np.zeros((3, H, W), bool)
    out = inked(far)
    if out:
        within = inked(deep)   # (the map often holds the outline's inner half)
        band, soft = line()
    # (ink no thicker than that line between the balloon's own paper and what lies outside: the line where it leaves the map's edge, at the tail
    # or drawn by hand; the second look: beside a drawing as dark as ink)
    rest = np.zeros((H, W), bool)
    for wall in (dark | mark, mark):
        n, lab = cv2.connectedComponents((~wall).astype(np.uint8), connectivity=4)
        own = np.bincount(lab[paper], minlength=n) > 0.5 * np.bincount(lab.ravel(), minlength=n)
        outer = ~own & (np.bincount(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]), minlength=n) > 0)   # (not a letter's hole)
        outer &= np.bincount(lab[far > out + 1], minlength=n) > 0
        own[0] = outer[0] = False
        on = own & (np.bincount(lab[deep > LINE_W], minlength=n) > 0)
        own, outer = own[lab], outer[lab]
        if out and wall is not mark:   # (a large hole that letters tore in the map: its edge runs through them, and the balloon's own paper goes on past it)
            hole = on[lab] & (far > out + 1)
            bit = cv2.connectedComponents(hole.astype(np.uint8), connectivity=4)[1]
            hole &= ~np.isin(bit, np.concatenate([bit[0], bit[-1], bit[:, 0], bit[:, -1]]))
            if hole.any():
                whole = closed((whole > 0) | (dilate(hole, within) if within else hole), 4 * LINE_W).astype(np.uint8)
                far, deep = (cv2.distanceTransform(q, cv2.DIST_L2, 5) for q in (1 - whole, whole))
                band, soft = line()
        wide = cv2.distanceTransform((~outer).astype(np.uint8), cv2.DIST_L2, 5)[dilate(own, 1) & ~own] if outer.any() else np.zeros(0)
        wide = wide[wide <= 2 * LINE_W]
        if len(wide):
            wide = out + within if out else int(np.median(wide)) + 1   # (the middle: where letters cross it, it seems wider)
            band |= wall & dilate(own, wide) & dilate(outer, wide)
            rest |= outer
    if band.any():
        room = (deep > 0) & ~dilate(band | rest, 1)
    lines = np.zeros((H, W), bool)
    left = mark & ~band
    n, lab, st, _ = cv2.connectedComponentsWithStats((left & ~t & dilate(t, 8 * LINE_W)).astype(np.uint8), connectivity=8)
    grown, strips = dilate(t, 1), []
    edge = np.unique(lab[grown & (lab > 0)])
    for i in edge:
        ys, xs = np.nonzero(lab == i)
        if len(xs) < LINE_W:
            continue
        vx, vy, x, y = (float(v) for v in cv2.fitLine(np.stack([xs, ys], axis=1).astype(np.float32), cv2.DIST_L2, 0, 0.01, 0.01).ravel())
        along, aside = (xs - x) * vx + (ys - y) * vy, (ys - y) * vx - (xs - x) * vy
        half = float(np.abs(aside).max())
        if np.ptp(along) < max(LINE_W, 2 * half) or half > 2 * LINE_W:   # (a bundle of lines side by side is one as well)
            continue
        near = grown[ys, xs]
        if np.ptp(along[near]) > 0.5 * np.ptp(along):   # (it lies along the box's edge: a letter's stroke the box has cut through)
            continue
        way = -1 if along[near].mean() < along.mean() else 1   # (towards the box)
        a, bare, rows = float(along[near].mean()), 0, []
        for q in range(-LINE_W, H + W):
            c = [(int(round(y + (a + way * q) * vy + j * vx)), int(round(x + (a + way * q) * vx - j * vy))) for j in range(-int(half) - 5, int(half) + 6)]
            c = [(v, u) if 0 <= v < H and 0 <= u < W and left[v, u] else None for v, u in c]
            bare = 0 if any(c[5:-5]) else bare + 1
            if bare > 1:   # (what comes after a gap is another mark)
                break
            rows.append(c)
        strips.append(rows)
    count = np.zeros((H, W), int)   # (how many lines a px belongs to)
    for rows in strips:
        for v in {v for c in rows for v in c[4:-4] if v is not None}:
            count[v] += 1
    for rows in strips:
        for c in rows:
            on = [v for v in c[4:-4] if v is not None]
            if sum(count[v] == 0 for v in c if v is not None) <= 2:   # (else a letter's stroke across the line: those px are the letter's)
                for v in on:
                    lines[v] = True
    if lines.any():   # (bits between two lines side by side)
        n, lab = cv2.connectedComponents((left & ~lines).astype(np.uint8), connectivity=8)
        along = np.bincount(lab[left & ~lines & ~dilate(lines, 3)], minlength=n) == 0
        along[0] = False
        lines |= along[lab] & dilate(lines, 3)
    return band, soft, lines, room


def closed(shape, k):
    """A balloon's `shape` with what comes in over its edge no wider than about 2 * `k` px filled."""
    import cv2
    near = cv2.distanceTransform(1 - np.pad(shape, k + 1).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE) < k
    return (cv2.distanceTransform(near.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE) >= k)[k + 1:-k - 1, k + 1:-k - 1] | shape


def off_ground(mark, sub, tones, far):
    """The letters' px `mark` (by their colours `tones`) of a crop `sub` without a ground that is nearly as dark as they are, one mark
    with them and seen `far` from the text: where the two can be told apart (a night page), each px goes to the colour it is nearer to,
    a letter's or that of the ground close by. -> HxW bool."""
    import cv2
    lab = cv2.connectedComponents(mark.astype(np.uint8), connectivity=8)[1]
    ground = mark & np.isin(lab, np.unique(lab[mark & far]))
    if not ground.any():
        return mark
    ink = np.min([np.abs(sub - c).sum(axis=2) for c in tones], axis=0)
    core = cv2.erode((ground & (ink >= GROUND_OFF)).astype(np.uint8), np.ones((2 * LINE_W + 1,) * 2, np.uint8)) > 0
    if not core.any():
        return mark
    near = cv2.distanceTransformWithLabels((~core).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)[1]
    hue = np.zeros((near.max() + 1, 3), np.int32)
    hue[near[core]] = cv2.blur(sub.astype(np.float32), (5, 5))[core]
    return mark & ~(ground & (np.abs(sub - hue[near]).sum(axis=2) < ink))


def grown_in(mark, shape, under, pale, like, wide=(2, 4)):
    """Letters that grow into a ground as dark as they are, past the edge of a balloon `shape` without a drawn outline: one mark with
    that ground. What of `mark` reaches into the balloon is a letter if it comes in no wider than a line, or is still broad near its
    end; a corner of the ground between two curves, or beside a tail, runs to a point. `under`: most of it lies there; `pale`: the
    balloon's paper, round it, beside all that is in the letters' colour (`like`); `wide`: how far the balloon's edge is closed over
    what comes in (LINE_W). -> HxW bool."""
    import cv2
    got = np.zeros(mark.shape, bool)
    for k in (q * LINE_W for q in wide):
        body = closed(shape, k)
        door, bare = cv2.dilate((mark & ~body).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0, body & ~dilate(mark | like, 1)
        n, lab, st, _ = cv2.connectedComponentsWithStats((mark & body).astype(np.uint8), connectivity=8)
        for i in np.flatnonzero(np.bincount(lab[mark & body & door], minlength=n)[1:]) + 1:
            x, y, w, h, size = st[i]
            q = np.s_[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4]
            one = lab[q] == i
            mouth, ring = one & door[q], dilate(one, 3) & bare[q]   # (not the ink of the letter beside it)
            way = cv2.distanceTransform((~mouth).astype(np.uint8), cv2.DIST_L2, 5)
            far = way[one].max()
            tip = (one & (way > 0.6 * far) & (way <= 0.9 * far)).sum() / (0.3 * far + 1e-6)   # (its mean width there)
            into, deep = (cv2.connectedComponentsWithStats(a.astype(np.uint8), connectivity=8)[2][1:, cv2.CC_STAT_AREA].max(initial=0) for a in (mouth, one & (way > 0) & (way <= 2)))
            into = into if deep / 2 > 0.4 * into else deep / 2   # (the widest of its strokes: a corner has one; behind the soft row along the edge, which joins strokes side by side)
            even = tip >= 0.75 * (one & (way > 0.4 * far) & (way <= 0.7 * far)).sum() / (0.3 * far + 1e-6)   # (a stroke that stands on its foot, or on the bar of a T: no narrower there than in its middle)
            if far >= 4 and (tip >= 0.4 * into or into <= LINE_W or even) and 2 * (one & under[q]).sum() > size and ring.any() and pale[q][ring].mean() > 0.7:
                got[q] |= one
    for _ in range(2 * got.any()):   # (its legs down to the balloon's edge, and the bits of paper they cut off)
        near = dilate(got, 2 * LINE_W)
        lab = cv2.connectedComponents((pale & ~shape).astype(np.uint8), connectivity=4)[1]
        bits = (lab > 0) & ~np.isin(lab, np.unique(lab[~near]))
        lab = cv2.connectedComponents((mark & under & (got | near & closed(shape | got | bits, 2 * LINE_W))).astype(np.uint8), connectivity=8)[1]
        got |= (lab > 0) & np.isin(lab, np.unique(lab[got]))
    return got


def stands_alone(sub, t, past, took):
    """What stands by itself on even ground past a balloon (`past`: neither its paper nor a drawn line), wholly under the text's box `t`, and
    the first erase `took`: a letter in a colour that no other has, for all anyone can tell. -> HxW bool of a crop `sub`."""
    import cv2
    if not (t & past & took).any():
        return np.zeros(t.shape, bool)
    near = cv2.distanceTransformWithLabels((~past).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)[1]
    hue = np.zeros((near.max() + 1, 3), np.uint8)
    hue[near[past]] = sub[past]
    off = np.abs(sub - cv2.medianBlur(hue[near], 6 * LINE_W + 1).astype(np.int32)).sum(axis=2)   # (the ground: no stroke is as wide as half of that)
    n, lab, st, _ = cv2.connectedComponentsWithStats(((off > 90) & past).astype(np.uint8), connectivity=8)
    size, ring = st[:, cv2.CC_STAT_AREA], np.where(past & ~dilate(lab > 0, 1), cv2.dilate(lab.astype(np.float32), np.ones((9, 9), np.uint8)).astype(np.int32), 0)
    alone = (size >= 12) & (np.bincount(lab[~t], minlength=n) == 0) & (2 * np.bincount(lab[took], minlength=n) > size)
    alone &= np.bincount(ring[off <= 45], minlength=n) > 0.85 * np.bincount(ring.ravel(), minlength=n)
    alone[0] = False
    got = alone[lab]
    for i in np.flatnonzero(alone):   # (what it has on the outline, and on the other side of it)
        x, y, w, h, area = st[i]
        if (past & ~t & (np.abs(sub - np.median(sub[lab == i], axis=0)).sum(axis=2) < 90)).sum() > area:   # (the page has more of that round the box)
            got[lab == i] = False
            continue
        q = np.s_[max(0, y - 8 * LINE_W):y + h + 8 * LINE_W, max(0, x - 8 * LINE_W):x + w + 8 * LINE_W]
        one = np.abs(sub[q] - np.median(sub[q][lab[q] == i], axis=0)).sum(axis=2) < 90
        one = cv2.connectedComponents(one.astype(np.uint8), connectivity=8)[1]
        one = (one > 0) & np.isin(one, np.unique(one[lab[q] == i]))
        if (one & ~t[q]).sum() < 3:
            got[q] |= one
    return got


def past_paper(im, tm, inb, r, away, texts=None, took=None):
    """The part of a piece's box `tm` (grown by `r`) that lies past its balloon's flat light paper, where that ends at the drawing
    without a drawn outline: the eraser model got it as if it were text and carried the balloon's white on into it, over the
    drawing beside the balloon's curve and over its tail. The letters stay in the mask: what the paper closes in, and a mark in
    the letters' colour that reaches into the paper or lies past it wholly under the box; of the other `texts` what reaches out
    of their boxes by less than `r`. `away`: other balloons and texts, what stays. `took`: what an erase has changed: a mark that
    only touches the balloon from outside, a letter or a line of the drawing, is a letter if that took most of it. -> (that part,
    the letters past the paper with their soft edge), HxW bools, or None: the mask is no box (nor its lines' boxes), the paper is
    not flat or not light, no letters to know their colour by."""
    import cv2
    text = dilate(tm, r) & ~away
    if not (text & ~inb).any():
        return None
    ys, xs = _span(tm)
    solid = tm[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8)
    if cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((2 * LINE_W + 1,) * 2, np.uint8)).sum() < 0.9 * solid.sum():   # (a stroke of a letter is thinner)
        return None
    # (a letter the box left out, in the colour of those under it, is no pattern in the paper)
    ys, xs = _span(inb)
    z = np.s_[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    sub = im[z].astype(np.int32)
    pen = sub[inb[z] & tm[z] & (np.abs(sub - map_paper(im, inb)).sum(axis=2) > LETTER_DIFF)]
    if len(pen) < 12:
        return None
    own = text.copy()
    own[z] |= dilate(inb[z] & (np.abs(sub - np.median(pen, axis=0)).sum(axis=2) < 90), 3) & inb[z]
    got = flat_paper(im, inb, own, away)
    if got is None or got[1].mean() <= DARK_PAPER:
        return None
    H, W = tm.shape
    ys, xs = _span(text | inb)
    m = r + 8 * LINE_W + 4   # (the way on which drawn_lines looks at what runs on out of the box)
    z = np.s_[max(0, ys.min() - m):min(H, ys.max() + m + 1), max(0, xs.min() - m):min(W, xs.max() + m + 1)]
    sub, inside, ink, t = im[z].astype(np.int32), got[0][z], got[2][z], text[z]
    diff = np.abs(sub - got[1]).sum(axis=2)
    core = diff >= 0.85 * cv2.dilate(np.where(ink, diff, 0).astype(np.float32), np.ones((7, 7), np.uint8))   # (a stroke's middle, not its soft edge)
    pen, mark, tones = sub[ink & t & core & (diff > LETTER_DIFF)], np.zeros(t.shape, bool), []
    least = max(12, len(pen) // 20)
    if len(pen) < least:
        return None
    while len(pen) >= least:   # (each colour of the letters)
        tone = np.median(pen, axis=0)
        near = np.abs(pen - tone).sum(axis=1) < 90
        if not near.any():   # (the middle between two colours is neither)
            tone, near = pen[0], np.abs(pen - pen[0]).sum(axis=1) < 90
        mark |= np.abs(sub - tone).sum(axis=2) < 90
        tones.append(tone)
        pen = pen[~near]
    if took is not None:   # (letters in a colour of their own that all touch the outline: the map holds them, no paper closes them in)
        held = inb[z] & ~dilate(~inb[z], LINE_W) & t & took[z] & ~inside & (diff > LETTER_DIFF)
        pen = sub[held & (diff >= 0.85 * cv2.dilate(np.where(held, diff, 0).astype(np.float32), np.ones((7, 7), np.uint8)))]
        while len(pen) >= 12:
            tone = np.median(pen, axis=0)
            near = np.abs(pen - tone).sum(axis=1) < 90
            if not near.any():
                tone, near = pen[0], np.abs(pen - pen[0]).sum(axis=1) < 90
            same = np.abs(sub - tone).sum(axis=2) < 90
            if near.sum() >= 12 and min(np.abs(tone - c).sum() for c in tones) >= 90 and 4 * (same & ~t & ~away[z]).sum() < (same & t).sum():   # (else the drawing's)
                mark |= same
                tones.append(tone)
            pen = pen[~near]
    afar = cv2.dilate(t.astype(np.uint8), np.ones((16 * LINE_W + 1,) * 2, np.uint8)) == 0   # (so far no letter of this text goes)
    whole, mark = mark, off_ground(mark, sub, tones, afar)
    split = dilate(whole & ~mark, 1)
    # (a word in a colour of its own, all of it cut by the balloon's edge: flat, wholly under the box, in the balloon's closed shape)
    body = closed(inside | inb[z], 2 * LINE_W)
    into = inb[z] | body & ~dilate(~body, 3)
    more = into & t & ~inside & ~mark & core & (diff > LETTER_DIFF)
    n, lab, st, _ = cv2.connectedComponentsWithStats(more.astype(np.uint8), connectivity=8)
    for i in np.flatnonzero(st[1:, cv2.CC_STAT_AREA] >= 12) + 1:
        x, y, w, h, size = st[i]
        q = np.s_[max(0, y - 8 * LINE_W):y + h + 8 * LINE_W, max(0, x - 8 * LINE_W):x + w + 8 * LINE_W]
        bit = lab[q] == i
        same = np.abs(sub[q] - np.median(sub[q][bit], axis=0)).sum(axis=2) < 90
        if 5 * (same & bit).sum() < 4 * size:
            continue
        one = cv2.connectedComponents(same.astype(np.uint8), connectivity=8)[1]
        one = np.isin(one, np.unique(one[same & bit]))
        if (one & ~t[q]).sum() < 3:
            mark[q] |= one
    # (small ones of these are half soft edge: by their strokes' middle, if enough of one colour, which the page round the box has not, has paper round it)
    more = into & t & ~inside & ~mark & (diff > LETTER_DIFF)
    more &= diff >= 0.85 * cv2.dilate(np.where(more, diff, 0).astype(np.float32), np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(more.astype(np.uint8), connectivity=8)
    small = []
    for i in np.flatnonzero(st[1:, cv2.CC_STAT_AREA] >= 12) + 1:
        x, y, w, h, size = st[i]
        q = np.s_[max(0, y - 8 * LINE_W):y + h + 8 * LINE_W, max(0, x - 8 * LINE_W):x + w + 8 * LINE_W]
        bit = lab[q] == i
        tone = np.median(sub[q][bit], axis=0)
        same = np.abs(sub[q] - tone).sum(axis=2) < 90
        one = cv2.connectedComponents(same.astype(np.uint8), connectivity=8)[1]
        one = np.isin(one, np.unique(one[same & bit]))
        if 5 * (same & bit).sum() >= 4 * size and (one & ~t[q]).sum() < 3:
            ring = dilate(one, 3) & ~dilate(same, 1)
            clean = min(w, h) >= LINE_W and 10 * (ring & (diff[q] <= 60)).sum() > 9 * ring.sum()   # (a thin line is the drawing's)
            small.append((tone, q, one, size * clean))
    for tone, q, one, _ in small:
        same = np.abs(sub - tone).sum(axis=2) < 90
        if sum(size for c, _, _, size in small if np.abs(tone - c).sum() < 90) >= 2 * LINE_W ** 2 and 4 * (same & ~t & ~away[z]).sum() < (same & t).sum():
            mark[q] |= one
    like = mark.copy()
    mark &= ~inside & ~away[z]
    # (a letter that touches the balloon's outline or a line of the drawing is one mark with it: judged without them)
    dark = diff > max(LETTER_DIFF, 0.5 * float(np.median(diff[ink & t & core])))
    band, soft, lines, room = drawn_lines(mark, dark, inside | inb[z], inside, t, ~away[z])
    ink_at = np.min([np.abs(sub - c).sum(axis=2) for c in tones], axis=0)
    line, over = sub[band & dark & (ink_at >= 90)], np.zeros(t.shape, bool)
    if 2 * len(line) > (band & dark).sum():   # (an outline of another colour than the letters, and its soft edge has not theirs: what has is a letter across it)
        line = np.median(line, axis=0)
        edge = [line + k / 8 * (got[1] - line) for k in range(9)]
        if min(np.abs(c - e).sum() for c in tones for e in edge) >= 90:
            over = band & (np.min([np.abs(sub - e).sum(axis=2) for e in edge], axis=0) > ink_at)
            band &= ~over
    drawn = band & dark | lines
    freed = dilate(mark & drawn, 1)
    mark &= ~drawn
    n, lab, st, _ = cv2.connectedComponentsWithStats(mark.astype(np.uint8), connectivity=8)
    shut = cv2.morphologyEx(np.pad(inside, 8).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    shut = cv2.erode(shut, np.ones((7, 7), np.uint8))[8:-8, 8:-8] > 0   # (3 px and more into it: the drawing's lines end at the edge)
    size, out = st[:, cv2.CC_STAT_AREA], np.bincount(lab[mark & ~t], minlength=n)
    # (a map and a box that are both too small: most of the letter is in the box, it ends close by, paper round it)
    ends = (2 * out < size) & (np.bincount(lab[mark & ~dilate(t, max(r, LINE_W))], minlength=n) == 0)
    ring = np.where(dilate(mark, 1), 0, cv2.dilate(lab.astype(np.float32), np.ones((7, 7), np.uint8)).astype(np.int32))
    paper_round = np.bincount(ring[diff <= 60], minlength=n) > 0.7 * np.bincount(ring.ravel(), minlength=n)
    ends &= paper_round
    letter = (size >= 8) & ((out < 3) | ends | (np.bincount(lab[mark & shut], minlength=n) >= 8))
    within = np.bincount(lab[mark & room], minlength=n) >= 4
    within &= np.bincount(ring[room & (diff <= 60)], minlength=n) > 0.7 * np.bincount(ring[room], minlength=n)   # (in the corner between balloon and tail: the drawing)
    letter = within | letter & ((np.bincount(lab[mark & freed], minlength=n) == 0) | (np.bincount(lab[mark & ~dilate(drawn, 2)], minlength=n) >= 4))   # (else an edge of that line)
    letter[0] = False
    # (a mark wholly past the map that hardly stands out from the drawing round it: a dark grain of that)
    m, near = cv2.connectedComponents(dilate(mark, 3).astype(np.uint8), connectivity=8)   # (marks side by side: one ring round them)
    group = np.zeros(n, int)
    group[lab[mark]] = near[mark]
    ring = np.where(dilate(mark, 1) | dilate(inside, 2) | dilate(drawn, 1), 0, near)
    tone = [np.stack([np.bincount(a.ravel(), sub[..., c].ravel(), k) for c in range(3)]) / np.maximum(1, np.bincount(a.ravel(), minlength=k))
            for a, k in ((lab, n), (ring, m))]
    bare = np.bincount(ring.ravel(), minlength=m)[group] == 0   # (no drawing round it to tell by: a letter)
    letter &= (np.abs(tone[0] - tone[1][:, group]).sum(axis=0) > LETTER_DIFF) | bare | within | ends | (np.bincount(lab[mark & into], minlength=n) >= 8)
    if took is not None:
        well, gone = (np.bincount(lab[mark & into & a], minlength=n) for a in (into, took[z]))
        within &= (size >= LINE_W ** 2) | (np.bincount(lab[mark & split], minlength=n) == 0)   # (a speck of a ground as dark as the letters)
        letter &= (2 * np.bincount(lab[mark & took[z]], minlength=n) > np.bincount(lab[mark & ~over], minlength=n)) | within | (4 * well > size) & (2 * gone > well) | paper_round & (4 * well > 3 * size) & (4 * gone > size)   # (never half a letter)
    alone = np.bincount(lab[mark & afar], minlength=n) == 0
    letter &= alone | (2 * out < size)   # (a page as dark as the letters, one mark with them: grown_in)
    found, grown = letter[lab], np.zeros(t.shape, bool)
    if (mark & ~found & ~t).any():
        grown = grown_in(mark & ~found, inside | inb[z], t if took is None else t & took[z], diff <= 60, like)
        found |= grown | (alone & (out < 3) & (np.bincount(lab[grown], minlength=n) > 0))[lab]   # (never half a letter)
    clear = found
    if took is not None:   # (so small that only specks of them have their full colour: by all that lies between that and the paper's)
        ways = [c - got[1] for c in tones]
        parts = [np.clip((sub - got[1]) @ v / max(1, v @ v), 0, 1)[..., None] for v in ways]
        tint = np.min([np.abs(sub - got[1] - p * v).sum(axis=2) for p, v in zip(parts, ways)], axis=0) < 45
        tint &= (diff > LETTER_DIFF / 2) & ~dilate(drawn, 1) & ~away[z]
        for entire in (True, False):   # (one that touches nothing outside the balloon; what of the others stands on its paper)
            k, bits, st, _ = cv2.connectedComponentsWithStats((tint if entire else tint & into).astype(np.uint8), connectivity=8)
            on = st[:, cv2.CC_STAT_AREA]
            full, gone, past = (np.bincount(bits[a], minlength=k) for a in (mark, took[z], ~t))
            small = (on >= 12) & (full >= 3) & (2 * full < on) & (2 * gone > on) & (past == 0)
            if entire:
                small &= 4 * np.bincount(bits[into], minlength=k) > 3 * on
            else:
                ring = np.where(dilate(bits > 0, 1), 0, cv2.dilate(bits.astype(np.float32), np.ones((7, 7), np.uint8)).astype(np.int32))
                small &= np.bincount(ring[diff <= 60], minlength=k) > 0.7 * np.bincount(ring.ravel(), minlength=k)
            small[0] = False
            found = found | small[bits]
    rest = (out < 3) & ~letter & (np.bincount(lab[mark & freed], minlength=n) > 0)
    rest[0] = False
    taken = size if took is None else np.bincount(lab[mark & took[z]], minlength=n)
    firm = 2 * taken > size
    lead = found & firm[lab]
    while rest.any():   # (what a letter has on the other side of the outline; a bar along it: several bits)
        on, near = (np.bincount(lab[mark & dilate(a & freed, 2 * LINE_W)], minlength=n) > 0 for a in (lead, found))
        more = rest & (on | near & ((size < LINE_W ** 2) | (4 * taken > size)))   # (at a spur of the outline that the erase left a line of the drawing may end)
        if not more.any():
            break
        found |= more[lab]
        lead |= (more & (on | firm))[lab]
        rest &= ~more
    n, held = cv2.connectedComponents(ink.astype(np.uint8), connectivity=8)
    strong = np.bincount(held[ink & (diff > LETTER_DIFF)], minlength=n) >= 3   # (paler: grains of the drawing between grains of the paper)
    strong[0] = False
    off = t & ~(inside & (inb[z] | dilate(found, r + LINE_W))) & ~dilate(strong[held] | found, r)   # (the paper beside a letter holds its faint shadow)
    if texts is not None and (like & texts[z]).any():
        close = dilate(texts[z], r)
        over = like & ~texts[z] & (t | close)   # (a row between the two can be on another balloon's map)
        n, lab = cv2.connectedComponents(over.astype(np.uint8), connectivity=8)
        end = np.bincount(lab[dilate(like & texts[z], 1) & over], minlength=n) > 0
        end &= np.bincount(lab[over & ~close], minlength=n) == 0   # (a line of the drawing goes on)
        end[0] = False
        off &= ~(dilate(end[lab], r) | dilate(like & texts[z], 2))
    n, lab = cv2.connectedComponents((~inb[z]).astype(np.uint8), connectivity=4)
    edge = np.zeros(n, bool)
    edge[np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])] = True
    edge[0] = False
    beyond = edge[lab]   # (not the holes that letters leave in the map)
    n, lab = cv2.connectedComponents(off.astype(np.uint8), connectivity=8)
    past = np.bincount(lab[off & dilate(beyond, 2)], minlength=n) > 0   # (a spot in the middle of the balloon is a bit of a letter)
    off &= past[lab]
    seen, under = diff > 60, dilate(tm, r)[z]
    n, lab, st, _ = cv2.connectedComponentsWithStats((seen & off).astype(np.uint8), connectivity=8)
    half = (st[:, cv2.CC_STAT_AREA] < 5 * LINE_W) & (np.bincount(lab[off & (diff > LETTER_DIFF)], minlength=n) > 0)
    half &= np.bincount(lab[(dilate(seen & under & ~off, 1) | inb[z]) & off], minlength=n) > 0   # (the last px of a mark whose rest is erased, or a dot on the map)
    half &= np.bincount(lab[dilate(seen & ~under, 1) & off], minlength=n) == 0   # (the drawing goes on past the box)
    half[0] = False
    off &= ~(dilate(half[lab], 2) & (half[lab] | ~seen))
    off |= drawn & t & ~inside & ~(soft & dilate(found, 1))
    off |= mark & t & ~found & ~body & dilate(grown, r + 1)   # (the ground a letter grew into)
    if took is not None:
        lone = stands_alone(sub, t & ~away[z], ~(inb[z] | inside | drawn | dilate(clear, 2)), took[z])
        found |= lone
        off &= ~dilate(lone, 2) | drawn & ~lone
    cut, letters = np.zeros((2, H, W), bool)
    cut[z], letters[z] = off, dilate(found, 2) & t & ~off & (diff > GRAIN_EVEN)   # (clean paper needs no eraser)
    return (cut, letters) if cut.any() else None


def left_again(im, first, out, t, inb):
    """What a second erase `out` of a balloon's text leaves of the letters that the `first` one took: marks that stand free on the
    balloon's paper (`inb`: its map) under the text's box `t`, with that paper round them after it too (not painted over as a
    whole); the cut of the box at the paper's end must not bring one back.
    -> HxW bool: to be taken from the first erase, or None."""
    import cv2
    ys, xs = _span(t & inb)
    if not len(ys):
        return None
    m = 8 * LINE_W
    z = np.s_[max(0, ys.min() - m):ys.max() + m + 1, max(0, xs.min() - m):xs.max() + m + 1]
    sub, on = im[z].astype(np.int32), closed(inb[z], 2 * LINE_W)
    gone, still = np.abs(sub - first[z]).sum(axis=2) > SAME_DIFF, np.abs(sub - out[z]).sum(axis=2) <= SAME_DIFF
    paper = map_paper(im, inb)
    diff, rest = np.abs(sub - paper).sum(axis=2), np.abs(out[z] - paper).sum(axis=2)
    n, lab, st, _ = cv2.connectedComponentsWithStats((diff > LETTER_DIFF / 2).astype(np.uint8), connectivity=8)
    size = st[:, cv2.CC_STAT_AREA]
    took, left, past, well, full = (np.bincount(lab[a], minlength=n) for a in (gone, gone & still, ~t[z], on, diff > LETTER_DIFF))
    ring = np.where(dilate(lab > 0, 1), 0, cv2.dilate(lab.astype(np.float32), np.ones((5, 5), np.uint8)).astype(np.int32))
    free = (past == 0) & (2 * well > size) & (full >= 8) & (4 * took > 3 * size) & (4 * left > size)
    free &= np.bincount(ring[np.maximum(diff, rest) <= 60], minlength=n) > 0.7 * np.bincount(ring.ravel(), minlength=n)
    free[0] = False
    if not free.any():
        return None
    back = np.zeros(inb.shape, bool)
    back[z] = dilate(free[lab], 2) & ~(lab > 0) & gone | free[lab]   # (with its soft edge)
    return back


def erase_picture(im, lay, tlab, blab, mask, ids, lama=None, load=None, told=None):
    """The erase of one picture (paint_over), so that it never leaves the balloons: pieces in a dark balloon by their letters
    alone (letters_only), and a check afterwards (strayed): a piece whose erase reached past its balloon is done again that way.
    What was painted so is no more a text of the picture to the steps after it. Words on a drawing: their letters, never their box
    (words_on_art). One whose letters are not all sure and whose box took the drawing beside its balloon with it (drawing_lost): its
    letters one by one, and the check again (single_letters); on flat light paper its box goes no farther than the paper
    (past_paper). Last, what the letters left beside them on even ground (marks_beside). `told`: a set that gets the ids of the
    pieces done again (for the report: measure)."""
    if not mask.any():
        return im.copy(), lama
    kept, every = (tlab > 0) & ~np.isin(tlab, ids), (tlab, [b for b in lay["blocks"] if b["id"] in ids])
    r = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # erase_mask's growth
    # (`src`: the picture with the words on a drawing painted where their ground is even; `theirs`: what the eraser model gets of them)
    words, src, theirs = words_on_art(im, lay, tlab, blab, ids, kept), im, np.zeros(tlab.shape, bool)
    paper = blab   # (the balloons as paint_over sees them: without the places it gets, whose paper would wipe the drawing that shines through)
    if words:
        src = im.copy()
        for z, _letters, go, *label in words.values():
            if label:
                at = go & ~kept[z]
                src[z][at] = label[0][at]
            else:
                theirs[z] |= on_even_ground(im, src, z, go & ~kept[z])
        paper_grain(src, im, np.zeros(tlab.shape, bool), blab=blab)
        tlab = edges_back(lay, tlab, ids, words)
        lay, ids = dict(lay, blocks=[b for b in lay["blocks"] if b["id"] not in words]), [i for i in ids if i not in words]
        mask = mask & dilate(np.isin(tlab, ids), r) | theirs
        paper = np.where(theirs, 0, blab).astype(blab.dtype)

    def rest(done):
        """The picture with the pieces `done` painted, and what is left to erase on it."""
        if not done:
            return src, lay, tlab, mask, ids
        pic, left = src.copy(), [i for i in ids if i not in done]
        for z, _letters, go, col, _size in done.values():
            pic[z][go] = col[go]
        paper_grain(pic, src, np.zeros(tlab.shape, bool), blab=blab)
        return (pic, dict(lay, blocks=[b for b in lay["blocks"] if b["id"] not in done]), np.where(np.isin(tlab, list(done)), 0, tlab),
                mask & (dilate(np.isin(tlab, left), r) | theirs), left)

    done = letters_only(im, lay, tlab, blab, ids, kept)
    pic, lay2, tlab2, mask2, left = rest(done)
    spared, beside = np.zeros((2, *tlab.shape), bool)
    out, lama = paint_over(pic, lay2, tlab2, paper, mask2, left, lama, load, theirs, spared, beside)
    drawn = {i for i, b in enumerate(lay.get("bubbles") or []) if b.get("taken")}   # (a drawn box: its line is box_lines')
    bad = strayed(pic, out, lay2, np.where(theirs & (tlab2 == 0), np.iinfo(np.int32).max, tlab2), blab, left, spared)
    if bad:
        more = letters_only(im, lay, tlab, blab, ids, kept, bad)
        if more:
            pic, lay2, tlab2, mask2, left = rest({**done, **more})
            out, lama = paint_over(pic, lay2, tlab2, paper, mask2, left, lama, load, theirs, beside=beside)
            if told is not None:
                told |= set(more)
        cuts, drawing, sure = np.zeros((3, *tlab.shape), bool)
        first, hurt = out, np.abs(out.astype(np.int16) - pic).sum(axis=2) > SAME_DIFF
        for b in lay2["blocks"]:
            inb = blab == b["bubble"] + 1 if b["id"] in bad and b.get("bubble") is not None else None
            if inb is None or inb.sum() < 100:
                continue
            tm = tlab2 == b["id"]
            off = dilate(tm, r) & ~dilate(np.isin(tlab2, [i for i in ids if i != b["id"]]) | kept, r)
            stay = single_letters(im, tm, inb, r) if drawing_lost(im, out, tm, inb, off & (blab == 0) & ~dilate(inb, 1)) else None
            past = None if b["bubble"] in drawn else past_paper(im, tm, inb, r, (blab > 0) & ~inb | (tlab2 > 0) & ~tm | kept, (tlab2 > 0) & ~tm & ~kept, hurt)
            if past is not None and (past[0] & hurt).sum() < PAST_LEAST:
                past = None   # (as drawn already: outline_cuts has cut the box at a drawn outline)
            if stay is not None:
                cuts |= off & ~stay
            if past is not None:
                cuts |= past[0]
                drawing |= past[0]
                sure |= past[1]
            if told is not None and not (stay is None and past is None):
                told.add(b["id"])
        if cuts.any():
            out, lama = paint_over(pic, lay2, np.where(cuts, 0, tlab2), paper, mask2 & ~(cuts & ~theirs), left, lama, load, theirs | sure & ~cuts, beside=beside)
            drawing &= ~theirs
            out[drawing] = pic[drawing]   # (paint_over takes a bit of a balloon's edge for a letter on a line)
    # (less than the check asks for, a blurred bit of a balloon's edge: put back as drawn, no second erase)
    for b in lay2["blocks"]:
        if b["id"] not in left or b["id"] in bad or b.get("bubble") is None or b["bubble"] in drawn:
            continue
        x0, y0, x1, y1 = b["bbox"]   # (the line's surroundings, not the whole page: a long strip has a hundred such lines)
        z = np.s_[max(0, int(y0) - 4 * r):max(0, int(y1) + 4 * r), max(0, int(x0) - 4 * r):max(0, int(x1) + 4 * r)]
        changed = np.abs(out[z].astype(np.int16) - pic[z]).sum(axis=2) > SAME_DIFF
        if (changed & (tlab2[z] == b["id"]) & (blab[z] != b["bubble"] + 1)).sum() < PAST_LEAST:
            continue
        tm, inb = tlab2 == b["id"], blab == b["bubble"] + 1
        took = np.zeros(tlab.shape, bool)
        took[z] = changed
        past = past_paper(im, tm, inb, r, (blab > 0) & ~inb | (tlab2 > 0) & ~tm | kept | theirs, (tlab2 > 0) & ~tm & ~kept, took) if inb.sum() >= 100 else None
        if past is not None and (past[0][z] & changed).sum() >= PAST_LEAST:
            out[past[0]] = pic[past[0]]
            if told is not None:
                told.add(b["id"])
    if bad and cuts.any():
        for b in lay2["blocks"]:
            if b["id"] in bad and b.get("bubble") is not None:
                back = left_again(pic, first, out, dilate(tlab2 == b["id"], r) & ~kept, blab == b["bubble"] + 1)
                if back is not None:
                    out[back] = first[back]
    for b in lay2["blocks"]:
        if b["id"] in left and b.get("kind") == "text" and b.get("bubble") is not None:
            x0, y0, x1, y1 = b["bbox"]   # (the line's surroundings, not the whole page: a long strip has a hundred such lines)
            g = 24 + int(0.5 * max(x1 - x0, y1 - y0))
            z = np.s_[max(0, int(y0) - g):max(0, int(y1) + g), max(0, int(x0) - g):max(0, int(x1) + g)]
            rests_of_letters(im[z], out[z], tlab2[z] == b["id"], blab[z] == b["bubble"] + 1, kept[z])
    for b in every[1]:
        marks_beside(im, out, every[0], b, kept)
    beside &= ~theirs   # (the drawing between a balloon's spikes that paint_over took for a letter off its map: back last, every check above goes by what was painted)
    out[beside] = pic[beside]
    return out, lama


def paint_over(im, lay, tlab, blab, mask, ids, lama=None, load=None, sure=None, spared=None, beside=None):
    """The erase itself, on one picture: a page (inpaint) or a part of one (boxes.erase), by the same steps. `im` HxWx3
    uint8, `tlab` / `blab` the text and balloon label maps and `mask` / `ids` what is to go (erase_mask), all of the
    picture's size; `lay` its pieces in the picture's own pixels, its `w` / `h` the PAGE's size (the widths of outlines and
    rings are measured by the page's, also on a part of it). `load`: makes the eraser model when it is needed (Lama).
    `sure`: letters of no text on `tlab` that go whatever stands round them (words_on_art), HxW bool.
    `spared`: HxW bool, gets what was left alone as the picture beside a balloon (picture_beside). `beside`: HxW bool, gets the drawing
    beside a balloon that was painted over like a letter its map leaves out (drawing_past).
    -> (the erased picture, the eraser model: None when it was not needed)."""
    import cv2
    def box_map(blocks):
        m = np.zeros(mask.shape, bool)
        for b in blocks:
            bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
            m[max(0, by0 - 4):by1 + 4, max(0, bx0 - 4):bx1 + 4] = True
        return m
    # boxes of the erased text blocks (to catch strokes the glyph mask missed, e.g. a long "ー")
    boxm = box_map([b for b in lay["blocks"] if b["id"] in ids])
    out = im.copy()
    plain_fill = []   # (pixels, paper colour) of captions on plain paper
    if mask.any():
        kept = (tlab > 0) & ~np.isin(tlab, ids)   # text that stays (a sound effect left untranslated)
        # a box-shaped mask reaching over its balloon's outline is cut there
        rm = max(2, int(round(0.0035 * max(lay["w"], lay["h"]))))   # erase_mask's growth
        whole_tlab = tlab
        lines = box_lines(im, lay, tlab, blab, ids, rm)
        tlab, off, rims, short, stand = outline_cuts(im, lay, tlab, blab, ids, kept)
        mask = mask & ~off
        # pieces off the balloon map written on a small plain box inside the art (a sign, a tag, a chat bubble on a
        # drawn phone): the box is their ground and stays; only their letters go, in the box's colour (ground_box)
        gboxes = {}
        for b in lay["blocks"]:
            if b["id"] in ids and not (b.get("bubble") is not None and (blab == b["bubble"] + 1).any()):
                gb = ground_box(im, b["bbox"], tlab == b["id"], blab > 0, kept)
                if gb is not None:
                    gboxes[b["id"]] = gb
        past, aside = {}, set()   # found lines' strokes past their masks (complete_glyphs: found_past): LaMa's in the end; letters_on_ground's pieces
        mask, plain_fill, rings, outl = complete_glyphs(im, mask, lay, ids, kept, tlab, gboxes, past, aside)
        for bid, tight in outl.items():
            # lettering on art: the reader's box-like mask gives way to the letters (and their outline)
            others = dilate(np.isin(tlab, [i for i in ids if i != bid]), rm)
            mask &= ~(dilate(tlab == bid, rm) & ~others & ~tight)
        # a piece off the balloon map whose mask is its whole box over small balloons and the drawing between them:
        # erased inside those balloons only (their letters), never the drawing around them (box_balloons)
        inner_of = {}
        for b in lay["blocks"]:
            if b["id"] not in ids or b["id"] in outl or \
                    (b.get("bubble") is not None and (blab == b["bubble"] + 1).any()):
                continue
            tm = tlab == b["id"]
            # a roomy balloon holding one mark ("!", "?"): its reading says how many letters it closes in at least;
            # a reading with a letter keeps the full bar (balloon_need)
            inner = box_balloons(im, b["bbox"], tm, blab > 0, kept, balloon_need(b.get("src")))
            if inner is None or (tm & ~dilate(inner, 2)).sum() < 0.2 * tm.sum():
                continue   # (a box lying in one balloon, a burst round its letters: the paths below)
            bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
            g = max(4, (by1 - by0) // 3)   # (a box can cut the tops of a line's letters)
            breg = np.zeros(mask.shape, bool)
            breg[max(0, by0 - g):by1 + g, max(0, bx0 - g):bx1 + g] = True
            inner &= breg   # (the box's part of the balloons: a box-shaped mask can have holes at the letters)
            inner_of[b["id"]] = inner
            cut = dilate(tm, rm) & ~dilate(inner, 2) & ~dilate(np.isin(tlab, [i for i in ids if i != b["id"]]), rm)
            mask &= ~cut
            mask |= inner & ~kept
            for part, _ in plain_fill:
                part &= ~cut
        # a balloon whose text is all erased: lettering the reader missed inside it goes too (missed_letters)
        for bi in sorted({b["bubble"] for b in lay["blocks"] if b.get("bubble") is not None}):
            mine = [b for b in lay["blocks"] if b.get("bubble") == bi]
            inb = blab == bi + 1
            if inb.sum() < 100 or not all(b["id"] in ids for b in mine):
                continue
            span = (int(min(b["bbox"][0] for b in mine)), int(min(b["bbox"][1] for b in mine)),
                    int(max(b["bbox"][2] for b in mine)) + 1, int(max(b["bbox"][3] for b in mine)) + 1)
            mask |= missed_letters(im, inb, mask, span, kept)
        erase = mask.copy()   # before the paper-box clip below: letters may reach past such a box's mask
        # what every fill keeps out of: a balloon's outline under a box-shaped mask (past_outline), a caption's drawn frame
        frame_keep = rims.copy()   # (frame_protect)
        past_line = rims | off & (blab == 0)   # (complete_glyphs grows letters: not over the outline, nor back onto the art past it)
        mask &= ~past_line
        erase &= ~past_line
        # the pieces' own letters the map leaves out: those up to a kept outline (outline_cuts; with such a letter on it the
        # outline is one drawn line to complete_glyphs, which takes both off the mask), and more below (off_map_letters)
        back = short.copy()
        erase |= back
        # text in a paper box (detect.paper_bubbles): erased inside the box only, so its frame stays
        paper = {i for i, b in enumerate(lay.get("bubbles") or []) if b.get("paper")}
        # a paper box whose text is all erased: every ink blob inside it is lettering, also outside the model's text
        # boxes (they can miss a first line or cut the last letters of a line)
        whole = {i for i in paper if all(b["id"] in ids for b in lay["blocks"] if b.get("bubble") == i)}
        # (one without a drawn outline ends where its colour ends and has all its letters on its map: worker/bare_shape.py)
        bare = {i for i, b in enumerate(lay.get("bubbles") or []) if b.get("bare")}
        for b in lay["blocks"]:
            if b["id"] in ids and b.get("bubble") in paper:
                bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
                bx0, by0, bx1, by1 = max(0, bx0 - 12), max(0, by0 - 12), bx1 + 12, by1 + 12
                # off every balloon map (the frame); a neighbour balloon's pixels stay in the mask: they are its
                # own letters
                cut = mask[by0:by1, bx0:bx1] & ~(blab[by0:by1, bx0:bx1] > 0)
                mask[by0:by1, bx0:bx1] &= blab[by0:by1, bx0:bx1] > 0
                if cut.any() and b["bubble"] not in bare:
                    full = np.zeros(mask.shape, bool)
                    full[by0:by1, bx0:bx1] = cut
                    got = off_map_letters(im, tlab == b["id"], full, blab == b["bubble"] + 1, kept, rm)
                    if got is not None:
                        back |= got
        mask |= back
        # a caption box whose glyph mask is the box itself: its drawn frame lies inside that mask and would be
        # painted in paper colour. Take the frame out of the erase (it can only shrink the mask).
        framed = np.zeros(mask.shape, bool)
        if FRAME_KEEP:
            for b in lay["blocks"]:
                if b["id"] not in ids or b.get("kind") != "text":
                    continue   # a sound effect has no frame (s062: protecting one made its letters worse)
                keep = frame_protect(im, tlab == b["id"], b["bbox"], rm, None, blab, b.get("bubble"))
                if keep is not None:
                    framed |= keep & mask
                    mask &= ~keep
                    erase &= ~keep      # `erase` is what paper_balloon fills from - without this the balloon fill
                                        # paints the frame even though the erase mask no longer has it (traced:
                                        # frame_keep 2328, still in mask 0, still in erase 2328)
                    frame_keep |= keep   # the balloon fill re-adds ink inside the box (its `extra`); it must not
                    for part, _ in plain_fill:
                        part &= ~keep
        # (a letter that stands on a kept line is no drawn line to complete_glyphs)
        mask |= stand
        erase |= stand
        mask |= rings   # an outlined text taken for a paper box: its outline is no frame
        # ... nor is its light fill a balloon's paper: such a "balloon" (its map within the text's box) goes to LaMa
        # whole, letters and outline
        outlined = set()
        for b in lay["blocks"]:
            if b["id"] in ids and b.get("bubble") is not None:
                bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
                inb = blab == b["bubble"] + 1
                near_box = inb[max(0, by0 - 10):by1 + 10, max(0, bx0 - 10):bx1 + 10].sum()
                if rings[max(0, by0):by1, max(0, bx0):bx1].any() and near_box >= 0.8 * inb.sum():
                    from .typeset import outline_style
                    st = outline_style(im, b["bbox"])   # the map is the letters' fill (not a caption box's paper)
                    if st is not None and np.abs(np.median(im[inb], axis=0) - np.asarray(st[0][:3])).sum() < 60:
                        outlined.add(b["bubble"])
        todo = mask.copy()
        edge_pass = []   # paper-filled balloons: their edge letters are looked for once LaMa is done (step 3)
        for part, med in plain_fill:   # captions / shouts on plain paper outside balloons: exact paper colour
            out[part & todo] = med
            todo &= ~part
        # 1) Plain bubbles: fill with the bubble's own paper colour (clean and exact, no AI guessing)
        ring_r = max(3, int(0.006 * max(lay["w"], lay["h"])))
        taken = {i for i, b in enumerate(lay.get("bubbles") or []) if b.get("taken")}
        for bi in range(1, int(blab.max()) + 1):
            inb = blab == bi
            part = todo & inb
            if not part.any():
                continue
            mine = [b for b in lay["blocks"] if b.get("bubble") == bi - 1]
            own = np.zeros(mask.shape, bool)   # the boxes of this balloon's erased text
            for b in mine:
                if b["id"] in ids:
                    bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
                    own[max(0, by0 - 4):by1 + 4, max(0, bx0 - 4):bx1 + 4] = True
            # a neighbour's pixels (its balloon map, other pieces' text boxes): never claimed by this balloon
            others, foreign = (blab > 0) & ~inb, (boxm & ~own) | frame_keep

            def flat_here(wide=0):
                """flat_paper of this balloon: what goes on its map, whoever's text it is, and of its own texts beside it; a neighbour's stays the neighbour's."""
                text = (mask | framed) & (inb | dilate(np.isin(tlab, [b["id"] for b in mine if b["id"] in ids]), ring_r))
                got = flat_paper(im, inb, text, others | foreign & ~text | kept | frame_keep & ~framed, wide)
                if got is not None and (got[2] & framed).any():
                    # a "frame" this paper closes in is a row of letters that stand close (the lower half of a word stayed): separate strokes, most of them thicker both
                    # ways than a line; one long stroke, or thin dashes: a frame perhaps, the old way
                    n, lab, st, _ = cv2.connectedComponentsWithStats(got[2].astype(np.uint8), connectivity=8)
                    long = max([max(b["bbox"][2] - b["bbox"][0], b["bbox"][3] - b["bbox"][1]) for b in mine if b["id"] in ids] or [0])
                    st = st[np.unique(lab[got[2] & framed])]
                    if st[:, 2:4].max() >= FRAME_RUN * long or st[st[:, 2:4].min(axis=1) > FRAME_W, 4].sum() < 0.5 * st[:, 4].sum():
                        return None
                return got
            flat = flat_here(ring_r) if bi - 1 in outlined else None
            if (bi - 1) in outlined and flat is None:
                # outlined letters on flat art (one colour all round them): that colour; else LaMa
                ys_, xs_ = np.nonzero(inb)
                win = np.zeros(mask.shape, bool)
                win[max(0, ys_.min() - 14):ys_.max() + 15, max(0, xs_.min() - 14):xs_.max() + 15] = True
                M = dilate(todo & win, 2) & ~kept
                around = dilate(M, 5) & ~dilate(M, 2)
                px = im[around].astype(np.int32)
                if len(px) >= 50:
                    med = np.median(px, axis=0)
                    if np.percentile(np.abs(px - med).sum(axis=1), 75) < 40:   # art touching it: a quarter
                        out[M] = med.astype(np.uint8)
                        todo &= ~M
                continue
            all_out = bool(mine) and all(b["id"] in ids for b in mine)
            free = ~dilate(mask, ring_r)
            around = inb & free
            spread = None
            if around.sum() >= 50:
                px = im[around].astype(np.int32)
                med = np.median(px, axis=0)
                spread = np.percentile(np.abs(px - med).sum(axis=1), 90)
                if spread < 40 and around.sum() < 0.25 * inb.sum():
                    # a mask that is the whole box (no letter shapes) leaves of a small paper box only its rim: the
                    # frame of a name tag and the dark cloth it is sewn on, not its paper (the light tag was painted
                    # over in the cloth's colour). A rim of another colour than the map's commonest one is no
                    # paper: the paper is looked for inside the map (paper_balloon below)
                    q = im[inb].astype(np.int32) >> 4
                    vals, cnt = np.unique((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], return_counts=True)
                    v = int(vals[cnt.argmax()])
                    if np.abs(np.array([v >> 8, (v >> 4) & 15, v & 15]) * 16 + 8 - med).sum() >= 60:
                        spread = None
            if spread is None or spread >= 40:
                # a half of a joined balloon that its text's box fills leaves only its soft or ragged rim to see the paper by: the halves
                # together, without that rim, show it, if most of this one has that colour, too (the whole box went to the eraser model, with the balloon's edge)
                from .qwen_merge import other_halves
                bubbles = lay.get("bubbles") or []
                rest = other_halves(bubbles, bi - 1) if bi <= len(bubbles) else []
                px = im[(cv2.erode(np.isin(blab, [j + 1 for j in rest] + [bi]).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0) & free].astype(np.int32) if rest else ()
                if len(px) >= 50:
                    tone = np.median(px, axis=0)
                    wide = np.percentile(np.abs(px - tone).sum(axis=1), 90)
                    if wide < 40 and (np.abs(im[inb].astype(np.int32) - tone).sum(axis=1) < 40).mean() >= 0.5:
                        med, spread = tone, wide
            if spread is not None and spread < 40 and bi - 1 in taken \
                    and paper_balloon(im, inb, erase, kept, all_out, own, others, foreign, True) is not None:
                spread = None   # (an old scan's paper is darker on one side: one colour shows as a patch on a large drawn box)
            plain, res = spread is not None and spread < 40 and flat is None, None
            if plain and bi - 1 not in taken and (framed & inb).any():
                flat = flat_here()
                if flat is not None and (flat[2] & framed).any():
                    plain = False   # (its letters taken for a frame go with the others)
                else:
                    flat = None
            if not plain:
                if flat is None:
                    res = paper_balloon(im, inb, erase, kept, all_out, own, others, foreign, bi - 1 in taken, bi - 1 in bare, spared)
                    flat = flat_here() if bi - 1 not in taken else None
                if flat is not None and (res is None or (flat[2] & framed).any()):   # (only that paper is this balloon's: the rest of its map and of the mask as ever)
                    (inb, med, ink, rest), plain, res = flat, True, None
                    row = framed & inb   # (letters taken for a frame)
                    mask, frame_keep, foreign = mask | row, frame_keep & ~row, foreign & ~row | rest
                    part = (todo | row) & inb & dilate(ink, rm)   # (the paper itself keeps its own pixels)
                    todo &= ~(inb | rest)
            if plain:   # nearly uniform paper (white, grey or coloured)
                # also any ink left inside the erased text's box (well inside the balloon, so its outline stays)
                ys_, xs_ = np.nonzero(inb)
                k = max(3, int(0.04 * min(xs_.max() - xs_.min() + 1, ys_.max() - ys_.min() + 1)))
                inner = cv2.erode(inb.astype(np.uint8), np.ones((2 * k + 1, 2 * k + 1), np.uint8)) > 0
                ink = np.abs(im.astype(np.int32) - med).sum(axis=2) > 90
                extra = dilate(inner & boxm & ink, 2) & inner & ~frame_keep
                if (bi - 1) in whole:
                    # every ink blob that lies wholly inside the box (letters, also right next to the outline); a blob
                    # that reaches the box's edge is a drawn line or the frame and stays whole, not cut
                    by0, by1, bx0, bx1 = ys_.min(), ys_.max() + 1, xs_.min(), xs_.max() + 1
                    sub_in = inb[by0:by1, bx0:bx1]
                    n_c, lab_c = cv2.connectedComponents((ink[by0:by1, bx0:bx1] & sub_in).astype(np.uint8), connectivity=8)
                    rim = sub_in & dilate(~sub_in, 2)
                    rim[[0, -1], :] |= sub_in[[0, -1], :]
                    rim[:, [0, -1]] |= sub_in[:, [0, -1]]
                    gone = np.ones(n_c, bool)
                    gone[0] = False
                    gone[np.unique(lab_c[rim])] = False
                    letters = np.zeros(inb.shape, bool)
                    letters[by0:by1, bx0:bx1] = gone[lab_c]
                    extra |= dilate(letters, 2) & inb
                part = (part | extra) & ~frame_keep
                out[part] = med.astype(np.uint8)
                back &= ~part
                todo &= ~part
                # letters reaching past the balloon mask or drawn into the outline (a first letter the mask misses):
                # the same paper colour, only where the balloon is closed plain paper
                res = paper_balloon(im, inb, erase, kept, (bi - 1) in whole, own, others, foreign, bi - 1 in taken, bi - 1 in bare, spared)
                if res is not None and np.abs(res[1].astype(np.int32) - med).sum() < 30:
                    out[res[0] & ~part & ~frame_keep] = med.astype(np.uint8)
                    back &= ~res[0]
                    todo &= ~(res[0] | res[2])
                todo |= still_ink(out, inb, mask, med) & ~kept   # letters the fill missed: LaMa's after all
                edge_pass.append((mine, own, kept | others | foreign, med, inb, None))
            else:
                # the ring around the text is not plain (or too small): letters larger than their masks pollute it.
                # Plain closed paper after all -> paper fill; else (screentone, gradient, art) LaMa below
                if res is not None:
                    ry, rx, col = res[3]
                    reg = out[ry, rx]
                    f = res[0][ry, rx]
                    reg[f] = col[f]
                    back &= ~res[0]
                    todo &= ~(res[0] | res[2] | (inb & dilate(own, 8) & ~foreign))
                    if flat is not None and np.abs(flat[1] - res[1]).sum() < 30:   # (a mask wider than the texts' boxes: the balloon's white beside them)
                        rest = flat[0] & todo & inb
                        out[rest & dilate(flat[2], rm)] = res[1]
                        back &= ~rest
                        todo &= ~rest
                    was_cut = ((tlab != whole_tlab) & np.isin(whole_tlab, [b["id"] for b in mine])).any()
                    todo |= still_ink(out, inb, mask, res[1], rims if was_cut else None) & ~(kept | past_line)
                    edge_pass.append((mine, own, kept | others | foreign, res[1], inb, res[3] if bi - 1 in taken else None))
        # 1a) a balloon's erased letters that its map leaves out (a map stopping short of the drawn outline: the
        # paper-box clip above took them off the mask, the first letters of a line stayed beside the new text): the
        # reader's own glyph pixels next to the map and off every map, with their 1 px rim of light pixels (not the
        # outline's dark ink), get the balloon's paper colour
        gl = max(6, int(0.015 * max(lay["w"], lay["h"])))
        for bi in sorted({b["bubble"] for b in lay["blocks"] if b["id"] in ids and b.get("bubble") is not None}):
            inb = blab == bi + 1
            if inb.sum() < 100:
                continue
            g = np.isin(tlab, [b["id"] for b in lay["blocks"] if b["id"] in ids and b.get("bubble") == bi])
            g &= (blab == 0) & ~kept
            near_b = dilate(inb, gl)
            if g.sum() < 6:
                continue
            base = inb & ~mask
            pap = np.median(out[base] if base.sum() >= 50 else out[inb], axis=0)
            o32 = out.astype(np.int32)
            # ink: off the paper and darker than it (a cream page beside a yellow caption is no ink)
            dark = (np.abs(o32 - pap).sum(axis=2) > 90) & (pap.sum() - o32.sum(axis=2) > 90)
            if not (g & dark).any():
                continue
            # only where the glyph mask is letter-shaped (mostly ink, letter-sized): a box-like mask spilling past
            # the map lies on the outline and the page around it, which stay
            ng, lg, sg, _ = cv2.connectedComponentsWithStats(g.astype(np.uint8), connectivity=8)
            dk = np.bincount(lg[g & dark], minlength=ng)
            wd, ht = sg[:, cv2.CC_STAT_WIDTH], sg[:, cv2.CC_STAT_HEIGHT]
            ok = (dk >= 0.5 * sg[:, cv2.CC_STAT_AREA]) & (np.maximum(wd, ht) <= 4 * gl) \
                & (np.minimum(wd, ht) >= max(4, gl // 3))   # (a thin sliver along the map's edge: the outline)
            # wholly next to the map (a letter reaching away from it, a drop cap, is not halved)
            ok &= np.bincount(lg[g & ~near_b], minlength=ng) == 0
            ok[0] = False
            # ... and with the balloon's own paper all round it: the light pixels around it are 4-connected to the
            # map (a drawn outline under the mask has another balloon's paper or the page on its far side)
            nr, lr = cv2.connectedComponents((~dark).astype(np.uint8), connectivity=4)
            own_p = np.zeros(nr, bool)
            own_p[np.unique(lr[inb & ~dark])] = True
            own_p[0] = False
            for i in np.nonzero(ok)[0]:
                x, y, w, h = sg[i, :4]
                ya, yb, xa, xb = max(0, y - 4), y + h + 4, max(0, x - 4), x + w + 4
                c = lg[ya:yb, xa:xb] == i
                ring = dilate(c, 2) & ~c & ~dark[ya:yb, xa:xb]
                if ring.sum() and (~own_p[lr[ya:yb, xa:xb][ring]]).sum() > 0.1 * ring.sum():
                    ok[i] = False
                    continue
                # its ink is a letter the mask holds, not part of a larger drawn shape the mask halves (a drop cap)
                dw = dark[ya:yb, xa:xb]
                nd, ld = cv2.connectedComponents(dw.astype(np.uint8), connectivity=8)
                blob = np.isin(ld, np.unique(ld[c & dw])) & (ld > 0)
                if (blob & ~dilate(c, 1)).sum() > 0.6 * (blob & c).sum():
                    ok[i] = False
                    continue
                # (the drawing between the balloon's spikes, or between the balloon and a panel's edge, looks the same: it goes white here as
                # well, the checks after the erase go by what was painted over; `beside` has it, to be put back)
                if beside is None:
                    continue
                ys, xs = _span(inb)
                far = np.s_[max(0, min(y - 4 * gl, ys.min())):max(y + h + 4 * gl, ys.max() + 1), max(0, min(x - 4 * gl, xs.min())):max(x + w + 4 * gl, xs.max() + 1)]
                near = np.zeros(mask.shape, bool)
                near[max(0, y - 4 * gl):y + h + 4 * gl, max(0, x - 4 * gl):x + w + 4 * gl] = True
                sub = im[far].astype(np.int32)
                free = np.isin(tlab[far], [b["id"] for b in lay["blocks"] if b["id"] in ids and b.get("bubble") == bi]) & inb[far] & (np.abs(sub - pap).sum(axis=2) > 90)
                art = drawing_past(sub, lg[far] == i, dark[far], free, pap, (tlab[far] > 0) | (blab[far] > 0) | ~near[far], 2 * gl)
                if art is not None:
                    # (past the box the mask grew along it)
                    beside[far] |= art & (lg[far] == i) | dilate(art, rm) & (tlab[far] == 0) & (blab[far] == 0) & near[far]
            if not ok.any():
                continue
            g = ok[lg]
            go = dilate(g & dark, 1) & (g | ~dark) & (blab == 0) & ~kept
            out[go] = pap.astype(np.uint8)
            todo &= ~go
        # 1b) a piece with no balloon on the map (a burst, a caption box the reader missed): the closed plain paper
        # around its letters is its balloon; only the letters go (paper fill), its outline and the art around stay
        onmap = blab > 0
        boxed = np.zeros(mask.shape, bool)   # the ground boxes whose letters were filled (ground_box), + 2 px
        even, grained = [], None   # (the pieces letters_on_ground takes: painted once the model is done; where that was)
        rest_of = {}   # (what letters_on_paper leaves of a piece to LaMa: its window and the map there)
        line_of = {i: u["blocks"] for u in lay.get("units") or [] for i in u["blocks"]}
        bare = ~np.isin(tlab, list(ids))   # (no letter of an erased piece)

        def cut_off(b, tm, paper, letters, inside=None):   # the end of a line past the box goes in the paper's colour (line_ends)
            x0, y0, x1, y1 = b["bbox"]
            if tm.sum() < BOX_MASK * (x1 - x0) * (y1 - y0):
                return
            ends = line_ends(im, paper, letters, b["bbox"], (tlab > 0) & ~tm | onmap)
            if ends is not None:
                ends &= inside if inside is not None else True
                out[ends] = np.clip(np.round(paper), 0, 255).astype(np.uint8)
                todo[ends] = False
        for b in lay["blocks"]:
            if b["id"] not in ids or (b.get("bubble") is not None and (blab == b["bubble"] + 1).any()):
                continue
            if b["id"] in outl:   # outlined lettering on art: its letters and outline are LaMa's (complete_glyphs)
                continue
            bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
            own = np.zeros(mask.shape, bool)
            own[max(0, by0 - 4):by1 + 4, max(0, bx0 - 4):bx1 + 4] = True
            tm = tlab == b["id"]
            for part, med in plain_fill:   # (a caption on plain paper, filled above)
                if (part & tm).sum() >= 0.5 * tm.sum() > 0:
                    cut_off(b, tm, med, part)
            if not (todo & own).any():
                continue
            foreign = boxm & ~own
            mine = (own | dilate(tm, ring_r + 2)) & ~foreign   # the piece's whole erase mask, not a neighbour's
            # the columns of one caption are no strangers to each other: a letter's tip past the seam of two column boxes was
            # painted by neither (its own column kept out of the other's box, the other took it for ink running on)
            beside = [x for x in lay["blocks"] if x["id"] in ids and x["id"] in line_of.get(b["id"], ()) and x is not b]
            if beside:
                foreign &= ~box_map(beside)
            done = mine & (tm | bare)   # (not the letters of another piece in the margin round the box: those are that piece's to take)
            if b["id"] in inner_of:
                # its balloons' insides (box_balloons), not the box: their paper colour over the letters (a closed
                # balloon of its own, so a neighbour's text box reaching into it does not hold it back)
                inb = inner_of[b["id"]] & ~kept & ~onmap
                med = np.median(im[inb], axis=0)
                pap = np.abs(im[inb].astype(np.int32) - med).sum(axis=1) < 60
                if pap.any():
                    med = np.median(im[inb][pap], axis=0)
                out[inb] = med.astype(np.uint8)
                todo &= ~(done | mine & inb)
                continue
            inb = found_balloon(im, b["bbox"], onmap)
            res = None
            if inb is not None and (inb & tm).sum() >= 0.5 * tm.sum():
                res = paper_balloon(im, inb, erase, kept, True, own, onmap, foreign, spared=spared)
            if res is not None:
                # nothing is painted away from the piece's own erase mask (its letters, their outline, a small
                # ring): a white body or a light floor taken for the piece's paper holds faces and drawings
                res = (res[0] & dilate(erase & mine, ring_r),) + tuple(res[1:])
                ry, rx, col = res[3]
                reg = out[ry, rx]
                f = res[0][ry, rx]
                reg[f] = col[f]
                todo &= ~(res[0] | res[2] | done)
                todo |= still_ink(out, inb, mask) & ~kept
                more = strokes_in(im, inb, tm & own, kept | onmap | foreign, res[1])
                if more is not None:
                    ry, rx, col = more[1]
                    reg = out[ry, rx]
                    reg[more[0][ry, rx]] = col[more[0][ry, rx]]
                    todo &= ~more[0]
                cut_off(b, tm, res[1], res[0], inb)
                continue
            gb = gboxes.get(b["id"])
            if gb is not None:
                # a line on a small plain box in the art (a green sign cut by the page's edge, a tilted chat bubble
                # whose text box holds more of the screen than of the bubble: no balloon was found for them, the
                # mask went to LaMa or the bubble went as a "letter" on the screen's colour, and the box was
                # gone): its letters get the box's own ground colour; the rest of the piece's mask (the box, its
                # frame, the art around it) stays as drawn
                ry, rx, col = gb[2]
                reg = out[ry, rx]
                f = (gb[0] & ~kept & ~foreign)[ry, rx]
                reg[f] = col[f]
                boxed |= dilate(gb[1], 2)
                cut_off(b, tm, gb[3], gb[0], gb[1])
                # letters of the piece beside its box (a chat's header lines read as one block with its first
                # bubble): the letters alone, painted where they sit on plain ground (the box is none of them),
                # else LaMa's (loose_ink); nothing else of the mask goes to LaMa (a text box wider than its sign
                # had the sign's frame redrawn)
                tm = tm & ~dilate(gb[1], 3)
                lp = letters_on_paper(im, b["bbox"], tm, kept | boxed) if tm.sum() >= 30 else None
                todo &= ~done
                if lp is not None:
                    out[lp[0] & ~foreign & ~lp[2] & ~boxed] = lp[1]
                    todo |= lp[2] & ~foreign
                elif tm.sum() >= 30:
                    todo |= loose_ink(im, tm, kept | boxed) & ~foreign
                continue
            # no closed paper: the letters alone, if on plain paper
            lp = letters_on_paper(im, b["bbox"], tm, kept) if b["id"] not in aside else None
            if lp is not None:   # its part on tone or art (lp[2]) is LaMa's: a paper fill there leaves a flat blot
                out[lp[0] & ~foreign & ~lp[2]] = lp[1]
                rest = lp[2] & ~foreign
                todo |= rest
                if rest.any():
                    ys, xs = _span(rest)
                    z = np.s_[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
                    rest_of[b["id"]] = z, rest[z].copy()   # (a map of the whole page for each caption would be gigabytes on a long strip)
                todo &= ~((lp[0] | done) & ~lp[2])
                cut_off(b, tm, lp[1], lp[0] | lp[2])
                continue
            lg = letters_on_ground(im, b["bbox"], tm, kept | onmap | foreign & ~tm)
            if lg is not None:   # (painted after the model, which gets the page as ever: with one line less to do it drew letters into the next)
                gone = np.isin(whole_tlab, list(ids))
                done &= ~cut_letters(im, lg, tm, gone if sure is None else gone | sure)
                ys, xs = _span(done)
                z = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
                even.append((z, done[z].copy(), lg))
        upright = bool(lay.get("src")) and langs.source(lay["src"]).vertical_text   # (a column of one letter is square: not marked `vertical`)
        going = None
        for b in lay["blocks"]:   # letters of upright writing off balloons that would go by halves
            if b["id"] in ids and b.get("kind") == "text" and (upright or b.get("vertical")) and b["id"] not in outl and b["id"] not in inner_of \
                    and b["id"] not in gboxes and not (b.get("bubble") is not None and (blab == b["bubble"] + 1).any()):
                mates = line_of.get(b["id"], (b["id"],))
                if going is None:
                    going = todo | (out != im).any(axis=2)
                half = half_letters(im, going, tlab == b["id"], b["bbox"], sum(c.isalnum() for c in b.get("src") or ""),
                                    kept | onmap | box_map([x for x in lay["blocks"] if x["id"] in ids and x["id"] not in mates]))
                if half is not None:
                    out[half[0]] = half[1]
                    todo &= ~half[0]
                    going |= half[0]
        # a found line's strokes past its mask (found_past) are LaMa's, also where its letters went as letters on
        # paper above (they lie past the box it paints in: they stayed)
        for bid, fp in past.items():
            if bid not in inner_of:
                todo |= fp
        # ... and so are a paper box's own letters its map left out (off_map_letters) that no fill painted: the
        # balloon's paper fill takes them as handled (it looks at the mask from before the clip) but paints only
        # letters its paper closes in, and over art seen through the balloon they touch the drawing
        todo |= back & (out == im).all(axis=2)
        # a ground box stays as drawn: a neighbour's mask over its corner (the time printed beside a chat bubble) is
        # not LaMa's there. A piece written on that box itself is no such neighbour (the next line of a title on a light
        # patch: the lower half of its letters stood under the new ones)
        if boxed.any():
            on, px = np.bincount(tlab[boxed], minlength=int(tlab.max()) + 1), np.bincount(tlab.ravel())
            for b in lay["blocks"]:
                if b["id"] not in ids or b["id"] in gboxes or b["id"] >= len(px) or on[b["id"]] < max(1, ON_BOX * px[b["id"]]):
                    continue
                tm = tlab == b["id"]
                if (tm & boxed).sum() >= max(1, ON_BOX * tm.sum()):   # (a piece before it may have taken its part of the box)
                    boxed &= ~dilate(tm, rm)
                    if b["id"] in rest_of:
                        z, rest = rest_of[b["id"]]
                        boxed[z] &= ~rest
        todo &= ~boxed
        if sure is not None:   # (a text beside them done by its paper: it takes its surroundings for handled, and the feet of these letters stayed)
            todo |= sure & (out == im).all(axis=2)
        # a kept piece (a logo, an untranslated sound effect, a piece the page keeps) is never touched
        todo &= ~kept
        out[kept] = im[kept]
        # the letters that stand on a kept line: the balloon's paper (LaMa painted scraps of them, from the line and what
        # was left of the letters beside it)
        for _mine, own, avoid, med, _inb, near in edge_pass:
            part = stand & own & ~(avoid | past_line)
            out[part] = np.clip(np.round(med), 0, 255).astype(np.uint8)
            if near is not None:   # a drawn box on an old scan: its paper's colour at that place, as the rest of it (one colour shows the letters' shape)
                ry, rx, col = near
                f = part[ry, rx]
                out[ry, rx][f] = col[f]
            todo &= ~part
        # 2) The rest (text on artwork, screentone, gradients): LaMa per region with context around it
        if todo.any():
            lama = lama or (load or Lama)()
            num, lab, stats, _ = cv2.connectedComponentsWithStats(todo.astype(np.uint8), 8)
            # merge near regions into crops: [x0, y0, x1, y1, the regions it was made for]
            crops = []
            for i in range(1, num):
                x, y, w, h = stats[i, :4]
                m = int(max(48, 0.5 * max(w, h)))
                c = [max(0, x - m), max(0, y - m), min(mask.shape[1], x + w + m), min(mask.shape[0], y + h + m)]
                for cc in crops:
                    if c[0] < cc[2] and cc[0] < c[2] and c[1] < cc[3] and cc[1] < c[3]:
                        cc[:] = [min(c[0], cc[0]), min(c[1], cc[1]), max(c[2], cc[2]), max(c[3], cc[3]), cc[4] + [i]]
                        break
                else:
                    crops.append(c + [[i]])
            for x0, y0, x1, y1, own in crops:
                y = lama(out[y0:y1, x0:x1].copy(), todo[y0:y1, x0:x1])
                # only its own regions, which lie whole in it: two crops can overlap, and a part of another's region, cut
                # by this crop's edge and filled from what this crop shows of it, was a patch with a straight edge
                mk = np.isin(lab[y0:y1, x0:x1], own)
                reg = out[y0:y1, x0:x1]
                reg[mk] = y[mk]
            invented_ink(out, todo)
            for _mine, _own, _avoid, med, inb, _near in edge_pass:
                drawn_on_paper(im, out, todo, inb, med)
            if even:   # words on one even ground: that colour where the letters were, all else of the piece as drawn
                # (with a grain of their own: as one place with a balloon's fill beside them they gave its white paper their ground's shade)
                pic, grained = im.copy(), np.zeros(mask.shape, bool)
                for z, own, (q, go, col) in even:
                    own &= todo[z]
                    out[z][own] = im[z][own]
                    todo[z][own] = False
                    pic[q][go] = col[go]
                    grained[q] |= go
                paper_grain(pic, im, np.zeros(mask.shape, bool))
                out[grained] = pic[grained]
        # 3) letters still drawn at the edge of a paper-filled balloon, on the finished picture (the fills above
        # took the rest, so they stand alone now)
        redrawn = todo & (blab == 0)
        for mine, own, avoid, med, inb, _near in edge_pass:   # (the paper is read round the mask: a mask cut at the outline has the outline there)
            box = any(b.get("bubble") in taken for b in mine)   # (a drawn box: its line is box_lines')
            no = avoid if lines is None else avoid | lines
            edge_letters(out, whole_tlab, mine, ids, own, im, no | past_line, med, None if box else redrawn)
            part = None if box else line_stubs(out, im, np.isin(whole_tlab, [b["id"] for b in mine if b["id"] in ids]) & own, inb, med, redrawn)
            if part is not None:
                out[part & ~(no & ~rims)] = np.clip(np.round(med), 0, 255).astype(np.uint8)   # (rims: the soft edge kept with the line)
        out[kept] = im[kept]
        paper_grain(out, im, todo, theirs=grained, blab=blab)
    return out, lama


def inpaint(job, names, lama=None, first=False):
    """Erase the named pages (all without names). `lama`: the eraser model already loaded (serve: one process erases
    page after page); else it is loaded when the first page needs it. `first`: the pages' first erase, with the keep
    defaults whatever their translation files hold (keep_choices). -> the model as it is now (None: not needed)."""
    opts = job_options(job)
    pages = pages_of(job, names)
    for n, page in enumerate(pages, 1):
        emit(stage="erasing", page=n, of=len(pages), name=page)
        lay = read_json(os.path.join(job, "layout", page + ".json"))
        im = np.array(load_rgb(src_path(job, page)))
        if not lay:
            continue
        mask, ids = erase_mask(job, page, lay, opts, first)
        out, strays = im.copy(), set()
        if mask.any():
            tlab = np.array(Image.open(os.path.join(job, "masks", page + "_text.png"))).astype(np.int32)
            blab = np.array(Image.open(os.path.join(job, "masks", page + "_bubbles.png")))
            out, lama = erase_picture(im, lay, tlab, blab, mask, ids, lama, told=strays)
        os.makedirs(os.path.join(job, "clean"), exist_ok=True)
        # the report first: an erased page is never there without the report that says what was erased on it
        write_json(os.path.join(job, "clean", page + ".json"), erase_report(job, page, lay, opts, im, out, first, strays))
        save_picture(Image.fromarray(out), os.path.join(job, "clean", page + ".png"))
    emit(done="inpaint", pages=len(pages))
    return lama


def serve(job, stream=None):
    """`inpaint <project> -`: the pages to erase come on stdin, one name a line, while the translation runs (jobs.
    _Eraser on a card that is not exclusive): a page the translation changed the keep choices of is erased again as it
    comes, by ONE process for the project, so its start and the eraser model's load are paid once, not once per page
    (⚡ measured on real pages). The model is loaded at the start: the app starts this process when it expects
    such a page, so the first one does not wait for the load. Each page is erased exactly as `inpaint <project>
    <page>` erases it, and answered with {"erased": page}, or {"failed": page, "why": kind} (also for a name that is
    not a page of the project, or a page without a reading): the app then erases that page after the translation, in
    the stage of its own, as before. End of input: done.

    A line "<page>\tfirst" is the page's FIRST erase (⚡ jobs._FirstErase runs the first erases beside the
    translation too, in as many of these processes as the stage had): erased with the keep defaults, as the stage
    before the translation erased it, whatever the page's translation file holds by now (keep_choices)."""
    import sys
    import traceback

    stream = sys.stdin if stream is None else stream
    lama, n = None, 0
    try:
        emit(stage="loading", what="eraser model")
        lama = Lama()
    except Exception:   # (a page that needs the model fails below, and is said)
        traceback.print_exc(file=sys.stderr)
    emit(ready="inpaint")
    while True:
        line = stream.readline()
        if not line:
            break
        name, _, mode = line.rstrip("\r\n").partition("\t")
        name, mode = name.strip(), mode.strip()
        if not name:
            continue
        try:
            if mode not in ("", "first"):
                raise ValueError(mode)
            if name not in pages_of(job, [name]):
                raise FileNotFoundError(name)
            for f in (name + ".png", name + ".json"):   # never an old erased page taken for the new one
                try:
                    os.remove(os.path.join(job, "clean", f))
                except OSError:
                    pass
            lama = inpaint(job, [name], lama, first=mode == "first")
            if not os.path.isfile(os.path.join(job, "clean", name + ".png")):
                raise FileNotFoundError(name)
            n += 1
            emit(erased=name)
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            emit(failed=name, why=type(e).__name__)   # (the kind only: a message may name a file of the page)
    emit(served="inpaint", pages=n)
