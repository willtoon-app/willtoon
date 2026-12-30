# SPDX-License-Identifier: AGPL-3.0-only
"""How far a line's letters stand out from the ground they are on: the original's from its own paper, a new lettering's from the erased page.

A sign's paper can go with its letters (a label painted on a bottle: the eraser model got the whole box), and what the erase took then counts
as the letters: a plan was told the paper's colour for theirs, and brown letters stood on brown glass. The rule is the original itself, not a
fixed contrast: a title that is pale in the original stays pale. Only lettering that stands out clearly less than the original's is changed
(`clearer`), by what the original had: an edge in its paper's colour, and its own ink where the letters were given the paper's."""
import numpy as np

from .common import dilate

CLEARLY = 0.7      # under this share of the original's contrast a lettering stands out clearly less (measured on 132 signs: rightly copied
                   # ones, pale ones too, have 0.93 of it and more; the ones nobody could read 0.16 to 0.67)
FAINTER = 20       # ... and by at least this much (lightness, of 255)
STROKE = 0.4       # stood: a stroke is thinner than this share of the text's height
MARK = (0.25, 1.1) # stood: a letter's mark is so high or wide, in heights of the text; less is the paper inside one, more a frame, the paper round it
PAST = 0.3         # stood: so far past the mask, in heights of the text, a letter may reach
ALONG = 0.35       # stood: the marks together are at least so long, in lengths of the text
RIM = 0.7          # stood: round the whole word this share is paper at least (measured: letters 0.72 to 1, the gaps between them 0.38 to 0.7) ...
RIM_MORE = 0.1     # ... and so much more than for the other kind (dark marks, light marks)
EDGE = 0.1         # clearer: how wide the edge is, in letter heights (EDGE_MIN to EDGE_MAX px)
EDGE_MIN, EDGE_MAX = 1.5, 12.0
LUM = np.array([0.299, 0.587, 0.114])


def lum(c):
    """Lightness of a colour or of a picture's pixels, 0 to 255."""
    return np.asarray(c, float)[..., :3] @ LUM


def rgb(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def hexed(c):
    return "#%02x%02x%02x" % tuple(int(np.clip(round(float(v)), 0, 255)) for v in c)


def stood(src, tm):
    """The original letters under the text mask `tm` (their shapes or their whole box, one row or up to three) on the source page `src` -> (their
    contrast to the paper right beside them, their ink, the paper's colour), or None: not to be told. Dark marks and light ones are looked
    for (_marks): in dense lettering the paper between the letters is as thin as they are. What has paper all round the word are the letters."""
    import cv2
    pts = np.argwhere(tm)
    if len(pts) < 30:
        return None
    (_, _), (w, h), _ = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    best = None
    for rows in (1, 2, 3):
        tall = min(w, h) / rows
        if tall < 6:
            break
        pair = [_marks(src, tm, pts, tall, ALONG * max(w, h), dark) for dark in (True, False)]
        for one, other in (pair, pair[::-1]):
            if one is None or one[0] < RIM:
                continue
            more = one[0] - (other[0] if other else 0.5)
            if more >= RIM_MORE and (best is None or one[0] + more > best[0]):
                best = (one[0] + more, one[1], one[2])
    return best and (abs(float(lum(best[1]) - lum(best[2]))), best[1], best[2])


def _marks(src, tm, pts, tall, along, dark):
    """The dark (or light) strokes under the mask that are separate marks of letters about `tall` px high: what a closing (or an opening) of a
    stroke's width takes away, whatever the paper's shading. -> (the share of the rim round the whole word that is paper, their ink, the
    paper's colour right beside them), or None: too few (`along`: how long they are together at least)."""
    import cv2
    k, past, c = int(np.clip(STROKE * tall, 4, 60)) | 1, max(2, int(PAST * tall)), int(0.6 * tall) | 1
    m = max(2 * k + past, c + 4)
    y0, x0 = np.maximum(pts.min(axis=0) - m, 0)
    y1, x1 = pts.max(axis=0) + m + 1
    a, t = src[y0:y1, x0:x1, :3], tm[y0:y1, x0:x1]
    t2, g = dilate(t, past), lum(a).astype(np.float32)
    kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    off = cv2.morphologyEx(g, cv2.MORPH_CLOSE, kern) - g if dark else g - cv2.morphologyEx(g, cv2.MORPH_OPEN, kern)
    free = t.copy()
    for _ in range(2):   # (a frame drawn round pale letters is far stronger than they are: measured again without it)
        if free.sum() < 30:
            return None
        n, lab, st, _ = cv2.connectedComponentsWithStats((off >= max(12.0, 0.5 * float(np.percentile(off[free], 97)))).astype(np.uint8), connectivity=8)
        big = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
        ok = (big >= MARK[0] * tall) & (big <= MARK[1] * tall) & (np.bincount(lab[t2], minlength=n) >= 0.9 * st[:, cv2.CC_STAT_AREA])
        large = big > MARK[1] * tall
        ok[0] = large[0] = False
        if big[ok].sum() >= along:
            break
        free &= ~dilate(large[lab], 2)
    else:
        return None
    marks = ok[lab]
    deep = marks & (off >= np.median(off[marks]))
    beside = dilate(marks, 3) & ~dilate(marks, 1) & (off < 0.25 * np.median(off[deep]))
    if beside.sum() < 12:
        return None
    ink, paper = np.median(a[deep], axis=0), np.median(a[beside], axis=0)
    word = cv2.morphologyEx(cv2.copyMakeBorder(marks.astype(np.uint8), c, c, c, c, cv2.BORDER_CONSTANT), cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (c, c)))[c:-c, c:-c] > 0
    rim = g[dilate(word, 3) & ~dilate(word, 1)]
    return float((np.abs(rim - lum(paper)) < np.abs(rim - lum(ink))).mean()), ink, paper


def stands(spec, layer, at, clean):
    """The contrast of a drawn look (`layer` at `at` on the page) to the erased page `clean` under and right round its letters, or to its own
    edge or shadow where that is more."""
    a = np.asarray(layer.convert("RGBA"))[..., 3] > 96
    x0, y0 = max(0, int(at[0])), max(0, int(at[1]))
    part = clean[y0:int(at[1]) + a.shape[0], x0:int(at[0]) + a.shape[1]]
    a = dilate(a[y0 - int(at[1]):, x0 - int(at[0]):][:part.shape[0], :part.shape[1]], 2)
    fill = float(lum(rgb(spec["fill"])))
    own = [abs(float(lum(rgb(spec[k]["color"]))) - fill) for k in ("outline", "shadow") if spec.get(k)]
    if a.any():
        own.append(float(np.median(np.abs(lum(part[a]) - fill))))
    return max(own, default=0.0)


def least(was, reads):
    """What a lettering must stand out at least, where the original's contrast is `was` and `reads` reads well."""
    was = min(was, reads)
    return min(CLEARLY * was, was - FAINTER)


def clearer(spec, orig, need):
    """What to letter instead of a look that stands out clearly less than the original (`orig`: stood): the same with an edge in the colour of
    the original's paper; where its letters would not stand out from that edge either (they were given the paper's colour), in the original's
    ink. -> the spec fields to change."""
    _, ink, paper = orig
    had = float((spec.get("outline") or {}).get("width_px") or 0.0)
    out = {"outline": {"color": hexed(paper), "width_px": round(max(had, min(EDGE_MAX, max(EDGE_MIN, EDGE * float(spec["letter_height_px"])))), 2)}}
    if abs(float(lum(rgb(spec["fill"])) - lum(paper))) < need:
        out["fill"] = hexed(ink)
    return out
