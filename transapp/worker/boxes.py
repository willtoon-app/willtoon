# SPDX-License-Identifier: AGPL-3.0-only
"""➕ An added text box's letters (jobs.addbox): which letters lie in the box a person drew, and the page without them.

`python -m transapp.worker box <project> <page>`: one request line on stdin, one answer line on stdout. NOTHING is written:
the answer holds the letters' mask and the erased part of the page, and the app puts them in place together with the line
itself, so a box that is refused, stopped or fails leaves the page as it was.

Only letters are erased, never the drawing. The box is looked at on the ERASED page (the letters of the page's own lines are
gone there; a page not erased yet: its source, without the places of its lines), by the app's own line finder and line
readers: a found line counts as letters when the finder's certainty, the readers' and the line's own look (two tones,
separate strokes that do not run on into the drawing) say so together (letters_score). Words for the box (typed, or read there
by the translator model) say that it holds letters: then the less sure lines count too, and what the finder misses (small hand
lettering): the ink that stands free beside a found line or in a balloon or on a sign (box_ink). In a box without letters
nothing is erased: its text is written over the picture.

The erase is the page's own (inpaint.erase_picture), on the part of the page round the box: the same steps, the same widths.
It runs on the graphics card only when the card has room beside what is on it, else on the processor: the translator model
stays where it is."""
import base64
import io
import json
import math
import os
import sys

import numpy as np
from PIL import Image

from .common import device, dilate, emit, job_options, load_rgb, models_dir, read_json, src_path

LOOK_ROUND = 0.5     # the box is looked at with this share of its longer side round it (letters are told from a drawing by
LOOK_MIN = 24        # … what lies round them), at least this many px
LOOK_CLOSE = 0.25    # … and once more close up, with this share of its shorter side
LOOK_MAX = 1600      # a bigger picture is looked at scaled down to this long side
LOOK_UPS = ((2.0, 1.0), (4.0,))   # the finder sees it enlarged so many times: letters under about 20 px only the last way,
LOOK_MORE = 1.0      # … where a tuft of grass looks like letters too: what is seen that way counts so much less (letters_score)
LOOK_LINES = 96      # at most this many found lines are read (a drawing full of strokes gives hundreds) …
LOOK_READ = 12       # … so many at a time, the surest first, until so many hold no letters
LINE_IN = 0.5        # a found line is the box's with this share of it inside (a smaller share: the box only touches it) …
LINE_PART = 1.0      # … or, a long line the box holds a part of, with a part at least this many times its height long
REACH = 0.35         # the box's letters may stick out of it by this share of their line's height (a box drawn tight)
INSIDE = 0.8         # a piece of ink with this share of it in the lines' boxes is a letter's; one that goes on outside is drawing
TONES = 4            # a line's main colours: letters, outline, ground, one more
RING = 0.3           # an outline round the letters is thinner than this times their height (a wider one is the ground)
HAIR = 0.02          # a stroke thinner than twice this times the letters' height is no stroke of theirs
GAP = 0.6            # a line's stretch without letters longer than this times its height: its letters touch the drawing there
FREE_FAR = 28.0      # free ink (_free_pieces) differs from its ground by at least this much (LAB, 0…255 a channel) …
FREE_NEAR = 1.0      # … stands at most this many times a found line's height away from it, piece by piece …
FREE_BIG = 1.6       # … and is not bigger than this many times that height
SHEET_IN = 0.5       # a sheet with writing on it (_sheet) takes up this share of the box drawn round it …
SHEET_FULL = 0.85    # … has this share of itself in the box, and fills this share of its own hull
SHEET_BOX = 0.95     # surely a sheet (_surely): a plain box, this much of the smallest rectangle round it …
SHEET_OWN = 0.2      # … whose edge comes nearer to its letters and goes further away by this share of a letter; or …
SHEET_SMALL = 0.6    # … letters of at most this share of its shorter side …
SHEET_LINES = 2.0    # … in lines (their block is this many letters wide and high) …
SHEET_ROOM = 0.5     # … whose edge does so by this share of a letter
PLACES = 12          # so many patches of ground, the biggest, are looked at as places for text
SHEET_PLAIN = 0.9    # a sheet this much of which is one colour is filled with that colour
ERASE_ROUND = 0.6    # the part of the page that is erased anew: the box with this share of its longer side round it …
ERASE_MIN = 64       # … at least this many px
CARD_FREE = 3 << 30  # the eraser model goes to the graphics card with this many bytes free there
CPU_LONG = 640       # … else it runs on the processor, on pictures of at most this long side
SURE = 1.0           # letters_score from which a line is letters (the drawing comes first: 3 of 100 drawings reach it)
SURE_READ = 0.0      # … when there are words for the box (typed, or read there), or beside a sure line of about its size
TAKEN_TONE = 48      # a pixel this far from the page as it came was erased (taken)
NEAR = (-2, 6, 4, -6)  # the reader found words in a box and the look no letters: looked at again with each side so many px further out
SOLID = 0.6          # … and ink there counts as letters only when half its thickest place, in heights of its line, and half the
#                      share of its lines' boxes that it fills are together no more than this (else it is the drawing's ground) …
OUTSIDE = (8, 0.03)  # … and when no more than this share of it lies further than so many px outside the box: letters stand
#                      in the box drawn for them, a drawing runs on past it
NO_LETTERS = set("ー一丨〇口中日目ㅇㅁㅣㅡoil")   # what a reader makes of a plain stroke, circle or frame
FACTS = ("det", "rec", "rec2", "n", "none", "aspect", "contrast", "bgstd", "swvar", "touch", "blobs", "fill")
WEIGHTS = {"det": -0.39, "rec": 0.8, "rec2": 0.92, "n": 6.04, "none": -0.45, "aspect": 0.78, "contrast": 1.52,
           "bgstd": 11.73, "swvar": -0.32, "touch": -1.15, "blobs": 1.34, "fill": 0.87, "bias": -3.24}


# ---------------------------------------------------------------- the letters
def quad_mask(shape, quad):
    import cv2
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillPoly(m, [np.round(np.asarray(quad, np.float32)).astype(np.int32)], 1)
    return m > 0


def look_of(cut):
    """The look of an upright line picture (BGR), split into two tones: (contrast of the two 0…1, spread of the ground 0…1,
    how uneven the strokes' width is, share of the ink in pieces that run on over the picture's edge, number of pieces)."""
    import cv2
    g = cv2.cvtColor(cut, cv2.COLOR_BGR2GRAY)
    k = 48 / max(8, min(g.shape))
    g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
    t, b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    rim = np.concatenate([g[:3].ravel(), g[-3:].ravel(), g[:, :3].ravel(), g[:, -3:].ravel()])
    ink = (b == 0) if np.median(rim) > t else (b > 0)   # (the ground is what the picture's edge mostly shows)
    if ink.sum() < 5 or (~ink).sum() < 5:
        return 0.0, 0.0, 0.0, 0.0, 0
    dt = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)
    ridge = dt[(dt > 0.7) & (dt >= cv2.dilate(dt, np.ones((3, 3), np.uint8)) - 1e-3)]
    _, _, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    st = st[1:][st[1:, 4] >= 12]
    H, W = g.shape
    out = (st[:, 0] <= 0) | (st[:, 1] <= 0) | (st[:, 0] + st[:, 2] >= W) | (st[:, 1] + st[:, 3] >= H)
    return (float(abs(g[ink].mean() - g[~ink].mean()) / 255), float(g[~ink].std() / 255),
            float(ridge.std() / (ridge.mean() + 1e-6)) if len(ridge) else 0.0, float(st[out, 4].sum() / ink.sum()), len(st))


def letters_in(text):
    """How many different letters a reading holds. Marks, digits and repeats count for nothing, nor do NO_LETTERS: a reader
    makes them of any drawing."""
    return len({c.lower() for c in text if c.isalpha()} - NO_LETTERS)


def letters_score(det, fill, reads, size, look):
    """How surely a found line is letters: > 0 more likely letters than drawing (a logistic rule fitted on real pieces, on
    drawings without letters and on letters set over them). `det` / `fill`: the finder's certainty and how full its
    line box is; `reads`: [(text, certainty)] of the readers; `size`: (w, h) of the line picture; `look`: look_of."""
    reads = sorted(reads, key=lambda r: -r[1]) or [("", 0.0)]
    n = max(letters_in(t) * sure for t, sure in reads)   # (each letter is worth its reading's certainty)
    contrast, bgstd, swvar, touch, blobs = look
    f = {"det": det, "rec": reads[0][1], "rec2": reads[-1][1], "n": min(n, 6) / 6, "none": float(n < 0.5),
         "aspect": min(max(size) / max(1, min(size)), 8) / 8, "contrast": contrast, "bgstd": bgstd, "swvar": swvar,
         "touch": touch, "blobs": min(blobs, 20) / 20, "fill": fill}
    return WEIGHTS["bias"] + sum(WEIGHTS[k] * f[k] for k in FACTS)


def spare_cores():
    """How many processor cores have nothing to do now (at least 2)."""
    cores = os.cpu_count() or 4
    try:
        return max(2, min(cores, cores - int(os.getloadavg()[0])))
    except (OSError, AttributeError):   # (no load average on this system)
        return max(2, cores // 2)


def readers(src, mdir):
    """The line readers to ask: the one of the project's source language where it is a line reader, and one of another
    script (letters of any language are letters: a Korean page's English sign). [] = none installed."""
    from . import ocr
    names = []
    for k in (ocr.pick(src, "", mdir), "paddle-en", "paddle-ko"):
        if k.startswith("paddle") and k not in names and ocr.ENGINES[k].installed(mdir):
            names.append(k)
    from .paddle_ocr import PaddleReader
    return [PaddleReader(ocr.engine_dir(mdir, "paddle-det"), ocr.engine_dir(mdir, k), threads=min(4, spare_cores()))
            for k in names[:2]]


def find_letters(im, box, rds, avoid=None, sure=SURE):
    """The letters of `box` (x0, y0, x1, y1 in the pixels of `im`, HxWx3 RGB: the page or a part of it): the found lines that
    belong to the box and are letters by letters_score >= `sure`, [{"quad", "score", "text", "h"}]. avoid: HxW bool, places
    that hold other lines' letters: a found line mostly there is theirs."""
    import cv2
    x0, y0, x1, y1 = box
    H, W = im.shape[:2]
    wide = max(LOOK_MIN, int(LOOK_ROUND * max(x1 - x0, y1 - y0)))
    close = int(LOOK_CLOSE * min(x1 - x0, y1 - y0)) + 8
    seen, found = set(), []
    for g in (wide, close):
        a, b, c, d = max(0, x0 - g), max(0, y0 - g), min(W, x1 + g), min(H, y1 + g)
        if (a, b, c, d) in seen:
            continue
        seen.add((a, b, c, d))
        pic = np.ascontiguousarray(im[b:d, a:c, ::-1])
        k = min(1.0, LOOK_MAX / max(pic.shape[:2]))
        if k < 1:
            pic = cv2.resize(pic, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        sizes = set()
        for more, up in [(i, up) for i, ups in enumerate(LOOK_UPS) for up in ups]:
            size = rds[0].det_plan(pic.shape[1], pic.shape[0], up)
            if size in sizes:   # (a big picture goes in at the finder's own largest size: it has seen that)
                continue
            sizes.add(size)
            for quad, _, det, fill in rds[0].find_lines(pic, up, scores=True):
                e1, e2 = float(np.linalg.norm(quad[0] - quad[1])) / k, float(np.linalg.norm(quad[0] - quad[3])) / k
                h = min(e1, e2)
                if h < 5:
                    continue
                m = quad_mask((d - b, c - a), quad / k)
                tot, part = int(m.sum()), int(m[y0 - b:y1 - b, x0 - a:x1 - a].sum())
                if tot < 20 or part < LINE_IN * tot and part < LINE_PART * h * h:
                    continue
                if avoid is not None and (m & avoid[b:d, a:c]).sum() > 0.3 * tot:
                    continue
                q = quad / k + np.float32([a, b])
                found.append({"quad": q, "h": h, "det": det, "fill": fill, "area": tot, "pic": pic, "at": quad, "more": more,
                              "in": (float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max()))})
    found.sort(key=lambda t: -t["det"])
    out = []
    for more in range(len(LOOK_UPS)):   # (each on its own: what one way sees never takes the other's place)
        out += [t for t in _read_lines([t for t in found if t["more"] == more], rds, sure)
                if not any(_same(t["in"], o["in"]) and o["score"] >= min(SURE, t["score"]) for o in out)]
    return [{k: t[k] for k in ("quad", "h", "score", "text")} for t in sorted(out, key=lambda t: -t["score"])]


def _read_lines(found, rds, sure):
    """find_letters: which of the found lines (the surest first) are letters, once they are read."""
    todo = []
    for t in found:
        if any(_same(t["in"], o["in"]) for o in todo):   # (the same line seen again in another pass)
            continue
        cut = rds[0].cut(t["pic"], t["at"])
        if cut is None or min(cut.shape[:2]) < 5:
            continue
        t["cut"], t["look"] = cut, look_of(cut)
        # what no reading could make letters of is not read
        if letters_score(t["det"], t["fill"], [("abcdef", 1.0), ("abcdef", 1.0)], (cut.shape[1], cut.shape[0]), t["look"]) >= sure:
            todo.append(t)
    out = []
    for n in range(0, min(len(todo), LOOK_LINES), LOOK_READ):
        some, pics = todo[n:n + LOOK_READ], []
        for t in some:
            cut = t["cut"]
            t["first"] = len(pics)
            pics += [cut] if cut.shape[1] >= 1.5 * cut.shape[0] else [cut, np.ascontiguousarray(np.rot90(cut))]
            t["last"] = len(pics)
        said = [r.recognise(pics) for r in rds]
        had = len(out)
        for t in some:
            reads = [max(r[t["first"]:t["last"]], key=lambda z: z[1] * min(4, len(z[0]))) for r in said]
            t["score"] = letters_score(t["det"], t["fill"], reads, (t["cut"].shape[1], t["cut"].shape[0]), t["look"]) - LOOK_MORE * t["more"]
            t["text"] = max(reads, key=lambda r: r[1])[0]
            if t["score"] >= sure:
                out.append(t)
        if len(out) == had:   # (none of these: the less sure ones after them are the drawing's too)
            break
    return out


def sure_lines(lines):
    """The lines that are surely letters, and the half-sure ones of about a sure one's height (a line of the same text)."""
    sure = [ln["h"] for ln in lines if ln["score"] >= SURE]
    return [ln for ln in lines if ln["score"] >= SURE or any(0.6 * h <= ln["h"] <= 1.6 * h for h in sure)]


def _same(p, q):
    """Two upright boxes are the same place: they share most of the smaller … and of the larger one."""
    w, h = min(p[2], q[2]) - max(p[0], q[0]), min(p[3], q[3]) - max(p[1], q[1])
    a, b = (p[2] - p[0]) * (p[3] - p[1]), (q[2] - q[0]) * (q[3] - q[1])
    return w > 0 and h > 0 and w * h >= 0.75 * max(a, b)


def letters_mask(im, box, lines):
    """Where the letters of the box are -> HxW bool: the strokes in its lines' quads (inside the box and a little past it,
    REACH). A line's box also holds what the letters stand on and beside (a balloon's outline, hair, a frame): the pieces of
    each of its colours that end inside the lines' boxes are the letters' (and their holes'), and so is the outline round
    them (_outline); a piece that goes on outside is the drawing's. Where that leaves a long stretch of a line empty (GAP:
    letters that touch the drawing), all but the ground's colour is taken there."""
    import cv2
    H, W = im.shape[:2]
    x0, y0, x1, y1 = box
    near = np.zeros((H, W), bool)   # the box and a little past it, at each line's height
    allq = np.zeros((H, W), bool)
    for ln in lines:
        g = int(math.ceil(REACH * ln["h"]))
        reg = (slice(max(0, y0 - g), y1 + g), slice(max(0, x0 - g), x1 + g))
        q = quad_mask((H, W), ln["quad"])
        near[reg] |= dilate(q, int(RING * ln["h"]) + 2)[reg]
        allq |= dilate(q, max(1, int(round(0.12 * ln["h"]))))
    out = np.zeros((H, W), bool)
    for ln in lines:
        h, q = ln["h"], np.asarray(ln["quad"], np.float32)
        g = int(0.8 * h) + 3
        a, b = max(0, int(q[:, 0].min()) - g), max(0, int(q[:, 1].min()) - g)
        c, d = min(W, int(q[:, 0].max()) + g + 1), min(H, int(q[:, 1].max()) + g + 1)
        part, mine = im[b:d, a:c], quad_mask((d - b, c - a), q - np.float32([a, b]))
        if mine.sum() < 20:
            continue
        lab = _tones(part, mine)
        inside, got, thin = allq[b:d, a:c], np.zeros(mine.shape, bool), np.zeros(mine.shape, bool)
        rim = np.bincount(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]), minlength=TONES)
        ground = int(rim.argmax()) if rim.max() > 0.5 * rim.sum() else -1   # (inside a bigger found line it runs on there)
        for k in range(TONES):
            tone = (lab == k).astype(np.uint8)
            n, cc, st, _ = cv2.connectedComponentsWithStats(tone, connectivity=4)
            if n < 2:
                continue
            share = np.bincount(cc.ravel(), inside.ravel().astype(np.float64), minlength=n) / np.maximum(1, st[:, 4])
            edge = (st[:, 0] <= 0) | (st[:, 1] <= 0) | (st[:, 0] + st[:, 2] >= c - a) | (st[:, 1] + st[:, 3] >= d - b)
            ok = (share >= INSIDE) & ~(edge & ((share < 0.97) | (k == ground)))
            ok[0] = False
            thick = np.zeros(n)
            np.maximum.at(thick, cc.ravel(), cv2.distanceTransform(tone, cv2.DIST_L2, 3).ravel())
            got |= (ok & (thick >= HAIR * h))[cc]
            thin |= (ok & (thick < HAIR * h))[cc]
        if got.any():   # (a hairline beside big letters is the drawing's, one along their strokes is their soft edge)
            thin &= cv2.distanceTransform((~got).astype(np.uint8), cv2.DIST_L2, 3) <= 3
        got = (got | thin) & inside
        got |= _outline(lab, got, h)
        out[b:d, a:c] |= got | _touching(lab, mine, got, q - np.float32([a, b]), h)
    return out & near


def box_ink(im, box, lines, words, place, stay):
    """Where the letters of the box are -> HxW bool: the strokes of its found lines (letters_mask) and, with words for the
    box, the ink that stands free on its `place` (place_of) or beside the lines (free_ink). A sheet's ground is no letter, nor
    is its edge, also where a line's box covers the whole of a small sheet."""
    if place is None or place["map"]:
        out = letters_mask(im, box, lines)
    else:
        on = [_on(ln, place["area"]) for ln in lines]
        out = letters_mask(im, box, [ln for ln, yes in zip(lines, on) if yes]) & place["area"] & ~place["ground"] & ~place["edge"]
        out |= letters_mask(im, box, [ln for ln, yes in zip(lines, on) if not yes])
    if words and lines:
        out |= free_ink(im, box, out, lines, stay)
    return out | place["ink"] if words and place else out


def _on(ln, area):
    """Does a found line stand on this place (HxW)?"""
    q = quad_mask(area.shape, ln["quad"])
    return (q & area).sum() >= 0.5 * max(1, q.sum())


def place_of(im, box, lines, balloons, stay):
    """The place for text the box is drawn on: a patch of one ground with free ink on it (_free_pieces) that is a balloon
    (`balloons`: HxW, the map) or a sheet (_sheet: a sign, a caption's box), not the open drawing, a tree, a face in it, nor
    the outline, shadow or glow of a sound effect (_surely). -> {"ink", "ground", "area": the place within its edge (HxW
    bool), "map": a balloon of the map; of a sheet also "edge": the edge's own ink in the area}, or None. `lines`: what the
    finder saw; `stay`: other lines' letters."""
    import cv2
    here = np.zeros(im.shape[:2], bool)
    here[box[1]:box[3], box[0]:box[2]] = True
    lab = cv2.cvtColor(np.ascontiguousarray(im), cv2.COLOR_RGB2LAB)
    tone, best, most = _tones(lab, here), None, 0
    for t in range(TONES):
        near = here & (tone == t)
        if near.sum() < max(20, 0.1 * here.sum()):
            continue
        free, grounds = _free_pieces(lab, here, near, box, stay)
        on, sizes = {}, np.bincount(grounds[here], minlength=int(grounds.max()) + 1)
        for q in free:
            on.setdefault(q[3], []).append(q)
        # (the biggest patches first: the first that is a place is the one. A net or a tiled floor has thousands of small ones)
        for k in sorted(on.keys() - {0}, key=lambda k: -sizes[k])[:PLACES]:
            size = int(sizes[k])   # (the letters' own strokes are a ground too, for the holes in them: a small one)
            if size <= most:
                break
            mine = on[k]
            side = 3 * float(np.median([q[2] for q in mine]))
            mine = [q for q in mine if q[2] <= side]   # (an outline round the letters stands free too)
            ground = grounds == k
            area = _within(ground, here)
            known = bool(np.mean([(balloons[q[0]][q[1]] > 0).mean() for q in mine]) >= 0.5)
            if not known and not (_sheet(ground, area, here, any(_on(ln, area > 0) for ln in lines)) and _surely(ground)):
                continue
            best, most = (mine, {"ground": grounds > 0, "area": area > 0, "map": known}), size
            break
    if best is None:
        return None
    free, place = best
    top, out = max(q[2] for q in free), np.zeros(here.shape, bool)
    size = float(np.median([q[2] for q in free if q[2] >= 0.4 * top]))
    for reg, me, _, _ in _no_dots(free, size, 0):
        out[reg] |= me
    if not place["map"]:
        place["area"], place["edge"], more = _at_edge(place, here, size, stay)
        out |= more
    return dict(place, ink=out)


def _at_edge(place, here, size, stay):
    """A sheet whose letters (`size` px) may touch its edge: the bays they make in its ground are filled. -> (HxW: the place
    within its edge, HxW: the edge's own ink in it, HxW: the letters at the edge, those that end inside the box `here`)."""
    import cv2
    area = cv2.morphologyEx(place["area"].astype(np.uint8), cv2.MORPH_CLOSE, np.ones((int(1.5 * size) | 1,) * 2, np.uint8))
    n, cc, st, _ = cv2.connectedComponentsWithStats((area > 0).astype(np.uint8) & ~place["ground"], connectivity=8)
    deep = cv2.distanceTransform(np.pad(area, 1), cv2.DIST_L2, 3)[1:-1, 1:-1].ravel()
    most, least, inside, kept = np.zeros(n), np.full(n, 1e9), np.zeros(n), np.zeros(n, bool)
    np.maximum.at(most, cc.ravel(), deep)
    np.minimum.at(least, cc.ravel(), deep)
    np.add.at(inside, cc.ravel(), here.ravel())
    kept[np.unique(cc[stay])] = True
    at = least <= 2
    into = at & (most >= max(4, 0.3 * size))   # (it reaches into the sheet: letters, or a bit of the drawing before it)
    more = into & (st[:, 2:4].max(1) <= FREE_BIG * size) & (inside >= INSIDE * st[:, 4]) & ~kept
    into[0] = at[0] = more[0] = False
    return area > 0, (at & ~into)[cc] | (into & ~more)[cc] & (deep.reshape(cc.shape) <= 3), more[cc]


def _within(patch, here):
    """What lies within the edge of a patch of ground -> HxW uint8: its holes and small bays (a letter at its edge) filled."""
    import cv2
    line = max(cv2.findContours(patch.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    full = np.zeros(patch.shape, np.uint8)
    cv2.drawContours(full, [line], -1, 1, -1)
    return cv2.morphologyEx(full, cv2.MORPH_CLOSE, _bay(here))


def _bay(here):
    return np.ones((max(3, int(0.12 * here.sum() ** 0.5)),) * 2, np.uint8)


def _sheet(ground, area, here, line):
    """Is a patch of ground (`area`: _within) a sheet with writing on it, the one the box (`here`) is drawn on? It ends inside
    the picture, has a plain shape (SHEET_FULL of its hull, a thin tail not counted), and the box is drawn round it (SHEET_IN:
    most of the sheet in it, half the box or more is sheet) or lies on it. `line`: the finder saw a line there: then a third
    of the box and a less plain shape will do."""
    import cv2
    if ground[0].any() or ground[-1].any() or ground[:, 0].any() or ground[:, -1].any():
        return False
    share = float((area[here] > 0).mean())
    if share < (0.3 if line else SHEET_IN) or area[here].sum() < SHEET_FULL * area.sum() and share < 0.9:
        return False
    core = cv2.findContours(cv2.morphologyEx(area, cv2.MORPH_OPEN, _bay(here)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]
    edge = max(core, key=cv2.contourArea) if core else None
    return edge is not None and cv2.contourArea(edge) >= (0.7 if line else SHEET_FULL) * cv2.contourArea(cv2.convexHull(edge))


def _surely(ground):
    """Is a patch of ground surely a sheet, not the outline, the shadow or the glow of big letters? Those are the letters made
    thicker and pulled to one side: with the pull taken back (_pulled) their edge keeps one distance from the letters. A
    sheet's edge is its own and does not: that of a plain box (SHEET_BOX, SHEET_OWN), or one round small letters in some lines
    (SHEET_SMALL, SHEET_LINES, SHEET_ROOM). In doubt it is none."""
    import cv2
    ys, xs = np.nonzero(ground)
    patch = np.pad(ground[ys.min():ys.max() + 1, xs.min():xs.max() + 1], 1).astype(np.uint8)
    line = max(cv2.findContours(patch, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    full = np.zeros(patch.shape, np.uint8)
    cv2.drawContours(full, [line], -1, 1, -1)
    cc, st = cv2.connectedComponentsWithStats(full & ~patch, connectivity=8)[1:3]
    on = np.nonzero(st[1:, 4] >= 6)[0] + 1   # (what lies on it: letters, or pieces of them)
    if not on.size:
        return False
    far = cv2.distanceTransform(1 - _pulled(np.isin(cc, on).astype(np.uint8), line), cv2.DIST_L2, 5)
    low, mid, high = np.percentile(far[line[:, 0, 1], line[:, 0, 0]], (10, 50, 90))
    sides = st[on, 2:4].max(1)
    on, sides = on[sides >= 0.4 * sides.max()], sides[sides >= 0.4 * sides.max()]   # (letters, not dots)
    own, (a, b) = (high - low) / float(np.median(sides)), cv2.minAreaRect(line)[1]
    if cv2.contourArea(line) >= SHEET_BOX * a * b and own >= SHEET_OWN and high - low > 0.1 * mid + 1.5:
        return True
    if own < SHEET_ROOM or sides.max() > SHEET_SMALL * min(a, b):
        return False
    ys, xs = np.nonzero(np.isin(cc, on))
    return min(cv2.minAreaRect(np.stack([xs, ys], 1).astype(np.float32))[1]) >= SHEET_LINES * np.median(sides)


def _pulled(letters, line):
    """Letters (HxW 0 / 1) pulled to the side on which the outer line stands further away, by as much -> HxW 0 / 1."""
    import cv2
    (x, y, w, h), (ys, xs) = cv2.boundingRect(line), np.nonzero(letters)
    dx, dy = x + w - 1 - xs.max() - (xs.min() - x), y + h - 1 - ys.max() - (ys.min() - y)
    n, done = int(max(abs(dx), abs(dy))), 0
    while done < n:
        step = min(done + 1, n - done)
        by = np.float32([[1, 0, round(dx * step / n)], [0, 1, round(dy * step / n)]])
        letters = letters | cv2.warpAffine(letters, by, letters.shape[::-1], flags=cv2.INTER_NEAREST)
        done += step
    return letters


def free_ink(im, box, got, lines, stay):
    """The ink that stands free on the found lines' ground (_free_pieces; `got`: the lines' strokes), about a letter's size
    (FREE_BIG) and beside them or beside another such piece (FREE_NEAR) -> HxW bool. The finder misses such letters: small
    ones, a single one at a line's end, a column of three. Never a line that runs through the box."""
    import cv2
    out = np.zeros(im.shape[:2], bool)
    here = out.copy()
    here[box[1]:box[3], box[0]:box[2]] = True
    size, near = max(ln["h"] for ln in lines), out.copy()
    for ln in lines:
        near |= quad_mask(out.shape, ln["quad"])
    near &= ~dilate(got, 2)
    if near.sum() < 20 or not got.any():
        return out
    lab = cv2.cvtColor(np.ascontiguousarray(im), cv2.COLOR_RGB2LAB)
    free = _no_dots([q for q in _free_pieces(lab, here, near, box, stay)[0] if q[2] <= FREE_BIG * size], size, len(lines))
    while free:
        far = cv2.distanceTransform((~(got | out)).astype(np.uint8), cv2.DIST_L2, 5)
        beside = [far[reg][me].min() <= FREE_NEAR * size for reg, me, _, _ in free]
        if not any(beside):
            break
        for (reg, me, _, _), yes in zip(free, beside):
            if yes:
                out[reg] |= me
        free = [q for q, yes in zip(free, beside) if not yes]
    return out


def _free_pieces(lab, here, near, box, stay):
    """The ink that stands free on the ground whose colour `near` shows: pieces that end inside the box (at most a little of
    them outside), with that ground all round, and are no frame. -> ([(their window, their pixels in it, longer side, the
    patch of ground they stand on)], HxW: the patches)."""
    import cv2
    H, W = here.shape
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    dist = np.sqrt(((lab.astype(np.float32) - np.median(lab[near].astype(np.float32), 0)) ** 2).sum(2))
    ink = dist > max(FREE_FAR, 0.45 * float(np.percentile(dist[here], 98)))
    n, cc, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    grounds = cv2.connectedComponents((dist < FREE_FAR).astype(np.uint8), connectivity=4)[1]
    whole = []   # the pieces that end inside the box
    for i in range(1, n):
        x, y, pw, ph, area = [int(v) for v in st[i]]
        if area < 6 or x <= 0 or y <= 0 or x + pw >= W or y + ph >= H or x >= x1 or y >= y1 or x + pw <= x0 or y + ph <= y0:
            continue
        if pw > 0.7 * w and ph > 0.4 * h or ph > 0.7 * h and pw > 0.4 * w:
            continue   # (a frame, a balloon's outline)
        reg = (slice(max(0, y - 3), y + ph + 3), slice(max(0, x - 3), x + pw + 3))
        me = cc[reg] == i
        if (me & here[reg]).sum() >= INSIDE * area and not (me & stay[reg]).any():
            whole.append((i, reg, me, max(pw, ph)))
    ends = np.zeros(n, bool)
    ends[[q[0] for q in whole]] = True
    others = dilate(ends[cc], 1)
    free = []
    for i, reg, me, side in whole:
        ring = dilate(me, 3) & ~dilate(me, 2)
        plain = dist[reg][ring] < FREE_FAR
        if plain.mean() < 0.35 or (plain | others[reg][ring]).mean() < 0.6:
            continue   # (it stands on something else, or runs along the drawing; the next letter may be close)
        on = np.bincount(grounds[reg][ring])
        on[0] = 0
        free.append((reg, me, side, int(on.argmax()) if on.any() else 0))
    return free, grounds


def _no_dots(free, size, more):
    """The dots of a tone are no letters: pieces much smaller than the letters are theirs (ゞ, …, i) only when they are few."""
    small = [q[2] < 0.35 * size for q in free]
    return [q for q, s in zip(free, small) if not s] if sum(small) > 3 * (len(free) - sum(small) + more) + 6 else free


def _tones(part, mine):
    """A line's main colours (TONES) -> HxW int: which one each pixel is nearest to."""
    import cv2
    px = part[mine].astype(np.float32)
    px = px[:: max(1, len(px) // 6000)]
    cv2.setRNGSeed(1)
    _, _, mid = cv2.kmeans(px, min(TONES, len(px)), None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0), 2,
                           cv2.KMEANS_PP_CENTERS)
    f = part.astype(np.float32)
    return np.argmin(np.stack([((f - m) ** 2).sum(2) for m in mid]), 0)


def _outline(lab, got, h):
    """The outline round the letters `got` -> HxW bool: the one colour that lies right round them and gives way to others
    within RING of their height. (Where nothing gives way it is the ground they stand on.)"""
    import cv2
    out = np.zeros(got.shape, bool)
    if not got.any():
        return out
    far = cv2.distanceTransform((~got).astype(np.uint8), cv2.DIST_L2, 5).round().astype(int)
    most = int(RING * h) + 2
    n = np.stack([np.bincount(far[lab == k].clip(0, most + 1), minlength=most + 2) for k in range(TONES)])[:, 1:most + 1]
    share = n / np.maximum(1, n.sum(0))
    k = int(n[:, 1:max(3, int(0.08 * h) + 1)].sum(1).argmax())   # (from 2 px on: the first pixel is the letters' soft edge)
    w = 1
    while w < most and share[k, w] >= 0.5:
        w += 1
    if 3 <= w < most:   # (w = the first distance, less one, where the other colours are the most)
        out = (lab == k) & (far <= w + 1)
        out |= (far >= 1) & (far <= 2)   # the soft edge between the two
    return out


def _touching(lab, mine, got, q, h):
    """The strokes in the long stretches of a line that have no letter piece yet -> HxW bool."""
    long, up = (q[1] - q[0], q[3] - q[0]) if np.linalg.norm(q[1] - q[0]) >= np.linalg.norm(q[3] - q[0]) else (q[3] - q[0], q[1] - q[0])
    size = float(np.linalg.norm(long))
    ys, xs = np.nonzero(mine)
    at = ((np.stack([xs, ys], 1) - q[0]) @ (long / max(1e-6, size))).clip(0, size).astype(int)
    n = int(size) + 1
    has = np.bincount(at, got[ys, xs], minlength=n) >= max(2, 0.06 * h)
    add = np.zeros(mine.shape, bool)
    run, spans = 0, []
    for k in range(n + 1):
        if k < n and not has[k]:
            run += 1
            continue
        if run > GAP * h:
            spans.append((k - run, k))
        run = 0
    if spans:
        ring = lab[~mine]
        ground = int(np.bincount(ring.ravel(), minlength=TONES).argmax()) if ring.size else -1
        take = np.zeros(n, bool)
        for u, v in spans:
            take[u:v] = True
        ok = take[at] & (lab[ys, xs] != ground)
        add[ys[ok], xs[ok]] = True
    return add


# ---------------------------------------------------------------- the erase
def eraser(card=True):
    """The eraser model: on the graphics card when it may be used (`card`) and has room (CARD_FREE) beside what is on it,
    else on the processor (small pictures only, CPU_LONG; as many threads as the processor has to spare)."""
    import torch

    from .inpaint import Lama
    if card and device() == "cuda":
        try:
            if torch.cuda.mem_get_info()[0] >= CARD_FREE:
                return Lama()
        except RuntimeError:   # (a card that cannot be asked, or is full after all)
            pass
    torch.set_num_threads(spare_cores())
    return Lama(dev="cpu", long_side=CPU_LONG)


def erase(im, blab, bubbles, tm, kind, vertical, src, page_size, stay=None, lama=None, card=True, place=None):
    """The letters `tm` of an added box taken off the picture `im` (a part of the erased page) by the page's own eraser.
    `blab` / `bubbles`: the balloon map there and the layout's balloons; `page_size`: the page's (w, h); `stay`: letters that
    stay. `place` (place_of): on a sheet just the letters' strokes are painted over, up to the sheet's edge, with its own colour
    (a toned one by the eraser model): the page's own steps look for the letters' ground themselves, and take a small sheet
    for one of its letters.
    -> (the picture, the balloon the letters lie in or None, the report entry)."""
    from . import inpaint
    ys, xs = np.nonzero(tm)
    tb = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    bi = balloon_of(tm, blab)
    block = {"id": 1, "kind": kind, "bbox": tb, "bubble": bi, "vertical": bool(vertical), "src": src, "found": True, "hand": True}
    unit = {"id": 1, "blocks": [1], "bubble": bi, "kind": kind, "bbox": tb}
    tlab = tm.astype(np.int32)
    if stay is not None:
        tlab[stay & ~tm] = 2
    lay = {"w": page_size[0], "h": page_size[1], "blocks": [block], "bubbles": bubbles, "units": [unit]}
    r = max(2, int(round(0.0035 * max(page_size))))   # inpaint.erase_mask's growth
    cut = (slice(max(0, tb[1] - ERASE_MIN), tb[3] + ERASE_MIN), slice(max(0, tb[0] - ERASE_MIN), tb[2] + ERASE_MIN))
    sheet = place is not None and not place["map"] and (tm & place["area"]).sum() >= 0.9 * tm.sum()
    if sheet:
        gone = (tm | dilate(tm, min(r, 6)) & place["area"]) & (tlab != 2)
        out, sub, there = im.copy(), np.ascontiguousarray(im[cut]), gone[cut]
        rest = (place["area"] & ~gone)[cut]
        paper = place["ground"][cut] & rest
        if paper.sum() >= SHEET_PLAIN * max(1, (rest & ~place["edge"][cut]).sum()) and paper.sum() >= 50:
            pure = paper & ~dilate(~place["ground"][cut], 2)   # (not the soft edge of the ink)
            pure = pure if pure.sum() >= 50 else paper
            wide = max(31, min(tb[2] - tb[0], tb[3] - tb[1])) | 1
            out[gone] = inpaint.paper_near(sub, pure, np.median(sub[pure], 0), wide)[there]
        else:
            out[gone] = (lama or eraser(card))(sub, there)[there]
    else:
        out, _ = inpaint.erase_picture(im, lay, tlab, blab, dilate(tm, r), [1], lama, load=lambda: eraser(card))

    def told(pic):
        return inpaint.measure(lay, tlab, blab, [unit], tlab == 2, im, pic).get("1") or {}
    report = told(out)
    if report.get("fault") == "not_erased" and not sheet:
        # (the page's steps know boxes of text, not strokes: big light letters with an outline of their own are taken for a
        # sign there and stay. The mask holds the letters themselves: what it holds is erased as it is)
        gone, again = dilate(tm, r) & (tlab != 2), im.copy()
        again[gone] = (lama or eraser(card))(np.ascontiguousarray(im[cut]), gone[cut])[gone[cut]]
        then = told(again)
        if then.get("fault") != "not_erased":
            return again, bi, then
    return out, bi, report


def balloon_of(tm, blab):
    """The balloon most of the letters lie in (its place in the layout's list), or None."""
    n = np.bincount(blab[tm].ravel(), minlength=2)
    n[0] = 0
    return int(n.argmax()) - 1 if n.max() >= 0.6 * tm.sum() else None


# ---------------------------------------------------------------- one box
def _png(arr, mode=None):
    f = io.BytesIO()
    Image.fromarray(arr, mode).save(f, "PNG", compress_level=1)
    return base64.b64encode(f.getvalue()).decode("ascii")


def look(job, page, req, rds=None):
    """One box: which letters are in it, and the page's part without them. req = {"box", "kind", "vertical", "src" (the words
    for the box, typed or read there; "" = none known), "erase": false = only look (a line that stays as drawn), "card": false
    = not on the graphics card}. -> {"letters": bool, "lines": n, "at": [x, y], "mask": PNG (white = letters), "bbox": the
    letters' own box, "bubble": n or null, "patch": PNG, "report": {…}}: mask, patch … only with letters, patch and report only
    with "erase"; without letters "report" says so. Asked without words, the answer has "words": the answer with words, where
    that is another one (words say that there are letters); "maybe": true = letters only then. "gone": true, without letters =
    letters stood there on the page as it came, and its erase has taken them already. "near": true in req, with words = the
    reader found them there: where no letters are found and none were taken, the box is looked at again a few px beside (NEAR;
    tilted or outlined letters are found from one box and not from the next)."""
    lay = read_json(os.path.join(job, "layout", page + ".json")) or {}
    clean = os.path.join(job, "clean", page + ".png")
    erased = os.path.isfile(clean)
    im = np.array(load_rgb(clean if erased else src_path(job, page)))
    H, W = im.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in req["box"]]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    none = {"letters": False, "lines": 0, "report": {"ink": None, "blobs": None, "none": True}}
    if x1 - x0 < 5 or y1 - y0 < 5:
        return none
    # all that follows sees only the part of the page round the box (a tall strip has a hundred times its pixels)
    g = max(ERASE_MIN, int(ERASE_ROUND * max(x1 - x0, y1 - y0)))
    a, b, c, d = max(0, x0 - g), max(0, y0 - g), min(W, x1 + g), min(H, y1 + g)
    box = (x0 - a, y0 - b, x1 - a, y1 - b)
    im = im[b:d, a:c].copy()

    def part(name, kind):
        p = os.path.join(job, "masks", page + name)
        with Image.open(p) if os.path.isfile(p) else Image.new("I", (W, H)) as f:
            return np.array(f.crop((a, b, c, d)) if f.size == (W, H) else Image.new("I", (c - a, d - b))).astype(kind)
    tlab, blab = part("_text.png", np.int32), part("_bubbles.png", np.int32)
    opts = job_options(job)
    rds = readers(lay.get("src") or opts.get("src") or "ja", models_dir()) if rds is None else rds
    if not rds:
        return none
    theirs = None if erased else dilate(tlab > 0, 3)   # (the other lines' letters still stand there, with their soft edges)
    some = find_letters(im, box, rds, theirs, SURE_READ)
    stay = (tlab > 0) & _shown(job, page, lay, tlab, opts) if erased else tlab > 0

    place = place_of(im, box, some, blab, stay)

    def ink(lines, words, box=box, place=place):
        tm = box_ink(im, box, lines, words, place, stay)
        return tm if erased else tm & ~theirs

    def answer(tm, lines, place=place):
        if tm.sum() < 20:
            gone = erased and taken(job, page, im[box[1]:box[3], box[0]:box[2]], (x0, y0, x1, y1))
            return {**none, "gone": True} if gone else dict(none)
        ans = {"letters": True, "lines": len(lines), "at": [a, b], "mask": _png(tm.astype(np.uint8) * 255), "bubble": balloon_of(tm, blab)}
        ys, xs = np.nonzero(tm)
        ans["bbox"] = [int(xs.min()) + a, int(ys.min()) + b, int(xs.max()) + 1 + a, int(ys.max()) + 1 + b]
        if req.get("erase", True) and erased:
            out, ans["bubble"], ans["report"] = erase(im, blab, lay.get("bubbles") or [], tm, req.get("kind") or "text",
                                                      req.get("vertical"), req.get("src") or " ".join(ln["text"] for ln in lines),
                                                      (W, H), stay=stay, card=req.get("card", True), place=place)
            ans["patch"] = _png(out)
        return ans
    words = ink(some, True)
    if req.get("src"):
        ans = answer(words, some)
        for k in NEAR if req.get("near") and not (ans["letters"] or ans.get("gone")) else ():
            by = (max(0, box[0] - k), max(0, box[1] - k), min(im.shape[1], box[2] + k), min(im.shape[0], box[3] + k))
            if by[2] - by[0] < 5 or by[3] - by[1] < 5:
                continue
            some = find_letters(im, by, rds, theirs, SURE_READ)
            at = place_of(im, by, some, blab, stay)
            tm = ink(some, True, by, at)
            if tm.sum() >= 20 and strokes(tm, some, box):
                return answer(tm, some, at)
        return ans
    sure = sure_lines(some)
    tm = ink(sure, False)
    ans = answer(tm, sure)
    if (words & ~tm).sum() >= 20:
        ans["words"] = answer(words, some)
        if not ans["letters"]:
            ans["maybe"] = True
    return ans


def strokes(tm, lines, box):
    """Is this ink the strokes of the letters in this box, and not a part of the drawing (SOLID, OUTSIDE)?"""
    import cv2
    x0, y0, x1, y1 = box
    out = tm.copy()
    out[max(0, y0 - OUTSIDE[0]):y1 + OUTSIDE[0], max(0, x0 - OUTSIDE[0]):x1 + OUTSIDE[0]] = False
    if out.sum() > OUTSIDE[1] * tm.sum():
        return False
    q = np.zeros(tm.shape, bool)
    for ln in lines:
        q |= quad_mask(tm.shape, ln["quad"])
    thick = float(cv2.distanceTransform(tm.astype(np.uint8), cv2.DIST_L2, 3).max())
    return thick / max([ln["h"] for ln in lines] or [min(x1 - x0, y1 - y0)]) + 0.5 * (tm & q).sum() / max(1, q.sum()) <= SOLID


def taken(job, page, now, box):
    """Have letters been taken from this box of the page already? `now` (the erased page there) differs from the page as it came."""
    was = np.array(load_rgb(src_path(job, page)).crop(box)).astype(np.int16)
    return was.shape == now.shape and int((np.abs(was - now).max(axis=2) > TAKEN_TONE).sum()) >= 20


def _shown(job, page, lay, tlab, opts):
    """Where the page's kept lines have their letters (they are on the erased page): not to be touched beside the box."""
    from .common import keep_of
    from .inpaint import keep_choices
    tr = keep_choices(job, page)
    return np.isin(tlab, [i for u in lay.get("units") or [] if keep_of(u, tr.get(u["id"]), opts) for i in u["blocks"]])


def serve(job, names, stream=None):
    """`box <project> <page>`: the request on stdin, {"box": the answer} on stdout."""
    os.environ["TRANSAPP_GPU_QUIET_THREADS"] = "1"   # (a short job beside other work: its idle threads sleep)
    req = json.loads((stream or sys.stdin).readline())
    emit(box=look(job, names[0], req))
