# SPDX-License-Identifier: AGPL-3.0-only
"""typeset: letter the translation onto the erased page -> out/<page>.png + out/<page>_fit.json (CPU only).

Sizes are project-wide (the source lettering's normal dialogue size, x the project's `size` option, x a line's own `scale`);
words are never broken; to fit, a line gets a little smaller, then more of the balloon, then a little past its edge with an
outline, and only then smaller than the floor. The direction per line comes from `pick_direction`; horizontal lettering is
letter_h, vertical lettering letter_v (when that module is present)."""
import importlib
import importlib.util
import os
import re

import numpy as np
from PIL import Image, ImageDraw

from .. import langs
from . import agent_letters, fonts, letter_h
from .common import (PUNCT, PictureFault, dilate, emit, job_options, keep_of, load_rgb, pages_of, read_json, save_picture,
                     src_path, trans_text, write_json)

# The writing model sometimes copies the piece's kind from the prompt into its answer ("[캡션] …", "[sfx] …", "[/sfx]"):
# such labels must never show on a lettered page, so they are removed
# anywhere in a line, opening or closing, in [ ] 【 】 〔 〕 < > (and in ( ) or as "sfx:" at the start). Labels of every language.
_OLD_LABELS = ("sfx", "se", "caption", "bubble", "text", "narration", "speech", "onomatopoeia", "캡션", "말풍선", "효과음", "의성어",
               "자막", "내레이션", "나레이션", "해설", "대사")
_ALL_LABELS = sorted(set(langs.all_labels()) | set(_OLD_LABELS), key=lambda s: (-len(s), s))
_LABELS = "(?:" + "|".join(re.escape(x) for x in _ALL_LABELS) + ")"
TAG_RE = re.compile(r"[\[【〔<＜]\s*/?\s*" + _LABELS + r"\s*[\]】〕>＞]\s*:?", re.I)
HEAD_RE = re.compile(r"^\s*(?:[(（]\s*/?\s*" + _LABELS + r"\s*[)）]|" + _LABELS + r"\s*[:：])\s*", re.I)
_DIRS = {"vertical": "v", "horizontal": "h"}
# full-width digits and Latin letters -> half-width (punctuation such as ！ ？ stays full-width)
_HALF = {c: c - 0xFEE0 for c in (*range(0xFF10, 0xFF1A), *range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B))}


def strip_tag(text):
    t = HEAD_RE.sub("", TAG_RE.sub(" ", text or ""))
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def ink_colour(im, tmask):
    """Lettering colour from the paper around the source text: dark letters on light paper, light letters (with a dark
    outline) on dark paper. -> (fill, outline)."""
    if tmask is None or not tmask.any():
        return (0, 0, 0), (255, 255, 255)
    r = max(3, int(0.004 * max(im.shape[:2])))
    ring = dilate(tmask, 2 * r) & ~dilate(tmask, r)
    if ring.sum() < 20:
        ring = ~tmask
    lum = np.median(im[ring].astype(np.float32).mean(axis=1))
    return ((0, 0, 0), (255, 255, 255)) if lum >= 110 else ((255, 255, 255), (0, 0, 0))


HOLLOW_RATIO = 0.3    # outlined lettering: the strokes enclose a fill of at least this x their own area (plain dark text
                      # 0.0-0.22 measured on 2026-11-24 projects, outlined lettering 0.30-0.72; thin hand lettering with
                      # big counters reaches 0.44 and is told apart by HOLLOW_THICK) …
HOLLOW_EDGE = 0.5     # … the strokes cover at most this share of the box's edge (else they are the ground, not an outline;
HOLLOW_EDGE_LIGHT = 0.3   # light strokes: at most this, else they are paper around dark letters: measured 0.46-0.52)
HOLLOW_THICK = 2.0    # … the fill is at most this x as thick as the strokes (90th percentile of the distance to the other
                      # class): a letter body inside an outline, not the wide counter of a thin letter (measured: outlined
                      # 0.16-1.4, thin hand lettering 3.7)
HOLLOW_SAME = 0.6     # … and this share of the fill lies within HOLLOW_DIST (sum over R, G, B) of its median colour
HOLLOW_DIST = 90


def outline_style(im, box):
    """Outlined lettering outside balloons (white letters with a thick dark outline, or dark letters with a light one),
    readable on any art: -> (fill, outline) colours of the source, else None. The dark (lum < 80) or light (lum > 190)
    strokes in the box (+3 px) must enclose a fill (holes of the strokes) of HOLLOW_RATIO x their area and of one colour,
    made of letter-sized pieces (none over 20 % of the box) no thicker than HOLLOW_THICK x the strokes, contrasting with
    the strokes. Plain dark text on paper only encloses its letters' counters. Light strokes around a dark fill count only when the fill differs from the art
    around (else: light letters with dark counters on dark art). Dark strokes win: white letters with a dark outline are
    the common style; a fill closed in by thin dark outlines inside a second, light outline counts from 0.25."""
    import cv2
    H, W = im.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0 - 3), max(0, y0 - 3), min(W, x1 + 3), min(H, y1 + 3)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    c = im[y0:y1, x0:x1].astype(np.int32)
    lum = c.mean(axis=2)
    edge = np.zeros(lum.shape, bool)
    edge[:2], edge[-2:], edge[:, :2], edge[:, -2:] = True, True, True, True
    cands = {}
    for name, line in (("dark", lum < 80), ("light", lum > 190)):
        if line.mean() < 0.04 or line[edge].mean() > (HOLLOW_EDGE if name == "dark" else HOLLOW_EDGE_LIGHT):
            continue
        pad = np.pad((~line).astype(np.uint8), 1, constant_values=1)
        cv2.floodFill(pad, np.zeros((pad.shape[0] + 2, pad.shape[1] + 2), np.uint8), (0, 0), 2)
        inner, outside = pad[1:-1, 1:-1] == 1, pad[1:-1, 1:-1] == 2
        core = cv2.erode(inner.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0   # away from the outline's soft edge
        if core.sum() < 20:
            continue
        px = c[core]
        med = np.median(px, axis=0)
        out = np.median(c[line], axis=0)
        if (np.abs(px - med).sum(axis=1) <= HOLLOW_DIST).mean() < HOLLOW_SAME or abs(med.mean() - out.mean()) < 80:
            continue
        if name == "light" and (outside.sum() < 20 or np.abs(np.median(c[outside], axis=0) - med).sum() <= HOLLOW_DIST):
            continue
        n, _, st, _ = cv2.connectedComponentsWithStats(inner.astype(np.uint8), connectivity=4)
        if n > 1 and st[1:, cv2.CC_STAT_AREA].max() > 0.2 * inner.size:
            continue   # a patch of art closed in by the strokes and the box's edge, not letters
        fth = np.percentile(cv2.distanceTransform(inner.astype(np.uint8), cv2.DIST_L2, 3)[inner], 90)
        sth = np.percentile(cv2.distanceTransform(line.astype(np.uint8), cv2.DIST_L2, 3)[line], 90)
        if fth > HOLLOW_THICK * max(0.5, sth):
            continue   # wide counters of thin plain letters
        cands[name] = (inner.sum() / max(1, line.sum()), tuple(int(v) for v in med), tuple(int(v) for v in out))
    d, li = cands.get("dark"), cands.get("light")
    if d and (d[0] >= HOLLOW_RATIO or (li and li[0] >= HOLLOW_RATIO and d[0] >= 0.25)):
        return d[1:]
    if li and li[0] >= HOLLOW_RATIO:
        return li[1:]
    return None


def ink_tint(src, clean, box):
    """Plain lettering in one clear colour (a green hand-lettered title) on plain ground: -> that colour, else None. Ink =
    the box's pixels that the erasing changed by more than 120 (sum over R, G, B); the ground (the erased box) is plain
    when 85 % of it lies within 40 of its median; the ink is one colour when 60 % of it lies within 90 of its median,
    clearly coloured when its channels differ by 70 or more, and it must differ from the ground by 60 in brightness."""
    H, W = src.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    s, g = src[y0:y1, x0:x1].astype(np.int32), clean[y0:y1, x0:x1].astype(np.int32)
    gm = np.median(g.reshape(-1, 3), axis=0)
    if (np.abs(g - gm).sum(axis=2) <= 40).mean() < 0.85:
        return None
    ink = np.abs(s - g).sum(axis=2) > 120
    if ink.sum() < max(30, 0.02 * ink.size):
        return None
    px = s[ink]
    med = np.median(px, axis=0)
    if (np.abs(px - med).sum(axis=1) <= 90).mean() < 0.6 or med.max() - med.min() < 70 or abs(med.mean() - gm.mean()) < 60:
        return None
    return tuple(int(v) for v in med)


GREY_CORE = 0.3    # the stroke cores of grey lettering = this share of its ink that the erasing changed most (the soft
                   # edge of a thin letter is a blend with the ground: it reads lighter than the letter is)
GREY_SHARE = 0.6   # grey = the cores stand out from the ground by at most this x what black letters would (white ones on
                   # dark ground): the thin strokes of small black or white letters still reach 0.65-0.8 of that …
GREY_GROUND = 40   # … and by at least this (fainter: not told from the ground's noise)


def ink_grey(src, clean, box):
    """Plain grey lettering on plain ground (the small grey lines of a drawn phone screen or a post: a date, "view all
    comments"; they were lettered black, as loud as the lines next to them): -> that grey (r, g, b), else None. Ink =
    the box's pixels that the erasing changed by more than 60 (sum over R, G, B; grey letters differ less from their
    ground than black ones), at least 20 of them; the colour = the median of the stroke cores (GREY_CORE), which must
    be neutral (channels within 40), of one colour (60 % within 90 of the median), GREY_GROUND or more away from the
    ground and no more than GREY_SHARE of the way from the ground to black (on dark ground: to white). Black or white
    letters, however thin, have cores beyond that and stay as they are; so does a piece with a grey and a black row."""
    H, W = src.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    s, g = src[y0:y1, x0:x1].astype(np.int32), clean[y0:y1, x0:x1].astype(np.int32)
    gm = np.median(g.reshape(-1, 3), axis=0)
    if (np.abs(g - gm).sum(axis=2) <= 40).mean() < 0.85:
        return None
    d = np.abs(s - g).sum(axis=2)
    ink = d > 60
    if ink.sum() < 20:
        return None
    core = ink & (d >= np.quantile(d[ink], 1.0 - GREY_CORE))
    px = s[core]
    med = np.median(px, axis=0)
    if (np.abs(px - med).sum(axis=1) <= 90).mean() < 0.6 or med.max() - med.min() > 40:
        return None
    v, gv = float(med.mean()), float(gm.mean())
    away, full = (gv - v, gv) if gv >= 128 else (v - gv, 255.0 - gv)
    if not GREY_GROUND <= away <= GREY_SHARE * full:
        return None
    return tuple(int(c) for c in med)


def frames(im):
    """Panels by their drawn border (for a piece outside balloons that no panel of the layout model holds): a dark
    connected line (R + G + B < 240) whose box is at least 12 % of the page wide and 60 px high and whose four sides are
    drawn along 85 % or more of their length. -> [[x0, y0, x1, y1]] of the border's inner edge."""
    import cv2
    H, W = im.shape[:2]
    dark = (im.astype(np.int32).sum(axis=2) < 240).astype(np.uint8)
    num, lab, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)
    out = []
    for i in range(1, num):
        x, y, w, h, _ = stats[i]
        if w < max(60, 0.12 * W) or h < 60:
            continue
        sub = lab[y:y + h, x:x + w] == i
        m = max(2, int(0.02 * min(w, h)))
        if min(sub[:m].any(axis=0).mean(), sub[-m:].any(axis=0).mean(), sub[:, :m].any(axis=1).mean(),
               sub[:, -m:].any(axis=1).mean()) < 0.85:
            continue
        lim = max(2, min(w, h) // 8)

        def run(v):   # the border's thickness along one line of pixels from the outside in
            nz = np.flatnonzero(~v[:lim])
            return int(nz[0]) if len(nz) else lim
        cols = np.linspace(w * 0.25, w * 0.75, 9).astype(int)
        rows = np.linspace(h * 0.25, h * 0.75, 9).astype(int)
        t = int(np.median([run(sub[:, j]) for j in cols]))
        b = int(np.median([run(sub[::-1, j]) for j in cols]))
        lt = int(np.median([run(sub[r, :]) for r in rows]))
        rt = int(np.median([run(sub[r, ::-1]) for r in rows]))
        out.append([int(x + lt), int(y + t), int(x + w - rt), int(y + h - b)])
    return out


def source_size(blocks, text, lang=langs.DEFAULT_SRC):
    """Rough letter size of the source lettering (px): its boxes' area shared by its letters (em widths of the language)."""
    area = sum((b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1]) for b in blocks)
    return (area / (langs.text_em(text, lang) * 1.25)) ** 0.5


LETTER_CAP = 1.4    # a piece outside balloons is lettered at most this x the source's measured letter height (a capital
                    # is about 0.7 em, a Hangul or kana letter about a whole em)


def letter_height(im, box):
    """The source lettering's letter height in a box (px), measured on the page: the box's minority class after an Otsu
    split (dark letters on light paper or the other way round), its letter-sized blobs (at least 5, none over 60 % of the
    box's height or 50 % of its width): their 75th percentile height (marks such as "," "'" "!" left out). Meant for
    letters that are one blob each (Latin); a kanji or Hangul letter falls apart into several. None when that cannot
    be told."""
    import cv2
    H, W = im.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 10 or y1 - y0 < 10:
        return None
    g = np.ascontiguousarray(im[y0:y1, x0:x1].astype(np.float32).mean(axis=2).astype(np.uint8))
    _t, bw = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ink = bw == 0 if (bw == 0).mean() <= 0.5 else bw == 1
    n, _lab, st, _c = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    h, w = st[1:, cv2.CC_STAT_HEIGHT], st[1:, cv2.CC_STAT_WIDTH]
    ok = (st[1:, cv2.CC_STAT_AREA] >= 10) & (h >= 6) & (h <= 0.6 * (y1 - y0)) & (w <= 0.5 * (x1 - x0))
    if ok.sum() < 5:
        return None
    return float(np.percentile(h[ok], 75))


ROW_INK = 90      # a pixel the erasing changed by more than this (sum over R, G, B) was ink of the source lettering
ROW_GAP = 0.15    # across the lines, a place with less ink than this x the fullest one lies between two rows (commas and
                  # brackets reach into the gap between tight rows: 0.08 had read two rows of small text as one)
ROW_FILL = 0.5    # letters cover at most this share of their rows; more = the erase took a box, an icon or a patch of art
                  # with it (a chat bubble wiped with its text): such a measure says nothing about the letters
ROW_EM = 1.1      # a row of Hangul, kana or kanji (or of Latin letters with lower case) is about an em / this high …
ROW_EM_CAPS = 1.4   # … a row of Latin capitals and digits about an em / this (a capital is about 0.7 em)
ROW_EM_LOWER = 1.1  # a row of Latin letters with lower case, over its whole ink (source_rows "full": from the ascenders'
#                   tops to the descenders' ends), is about an em / this. Its row in "h" is the x-height band alone (the
#                   ascenders and descenders hold too little ink to be part of the run): about half an em
X_EM = 1.9          # … so the x-height band "h" x this is also about an em. The whole ink depends on the letters in the
#                   row (with ascenders and descenders about 0.9 em, with one of them about 0.7, x-height letters only
#                   half an em), the band does not; letter_size takes the larger of the two
ROW_LEAST = 0.55  # the measured rows take the letter size down to this x the box-based size at most (measured on real
                  # pages: 0.6-1.0 for padded and tilted boxes; less = rows cut apart, no smaller letters)


def source_rows(src, clean, box):
    """The rows of a piece's source lettering, measured on the page (the box-based source_size is far off for the text
    of a drawn phone screen: its box is padded, and for a tilted line it is the line's whole slanted extent). Ink = the
    pixels of the box (+ 2 px) that the erasing changed by more than ROW_INK. The rows are the runs of the ink's
    profile across the lines (ROW_GAP), at the tilt (-40 … 40 degrees, + = falling to the right) that makes the
    profile sharpest (a tilt counts only when it makes the rows 15 % thinner than level); rows under half the usual
    height (a line of dots) are left out. -> {"deg", "h": the median row height, "rows": [(x0, x1, y0, y1)] in page
    pixels, top to bottom, "full": the median row height over each row's whole ink (a row of lower-case letters is
    its x-height band; "full" also takes its ascenders and descenders), "spans": per row where it starts and ends along the lines (the rows of a slightly tilted
    block start under each other there, not at one x), "long" / "high": the block's size along / across its lines},
    or None: no erased page, fewer than 12 ink pixels, or ink that is no lettering (ROW_FILL)."""
    H, W = src.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0 - 2), max(0, y0 - 2), min(W, x1 + 2), min(H, y1 + 2)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    ink = np.abs(src[y0:y1, x0:x1].astype(np.int32) - clean[y0:y1, x0:x1].astype(np.int32)).sum(axis=2) > ROW_INK
    if ink.sum() < 12:
        return None
    ys, xs = np.nonzero(ink)

    def runs_at(deg):   # the rows as (from, to) across the lines, every ink pixel's place across the lines, and how
        a = np.deg2rad(deg)   # sharp the profile is (sum of squares: highest when the rows lie along the tilt)
        v = np.round(ys * np.cos(a) - xs * np.sin(a)).astype(int)
        v0 = int(v.min())
        cnt = np.bincount(v - v0)
        on = np.concatenate([[False], cnt >= max(2, ROW_GAP * cnt.max()), [False]])
        edges = np.flatnonzero(on[1:] != on[:-1])
        runs = [[int(p), int(q)] for p, q in zip(edges[::2], edges[1::2])]
        ink_of = [int(cnt[p:q].sum()) for p, q in runs]
        k = 0
        while len(runs) > 1 and k < len(runs):   # a run with little ink right beside a full one is part of that row (the
            # ascenders and dots over a line of lower-case letters with few tall ones), not a row of its own
            near = min((j for j in (k - 1, k + 1) if 0 <= j < len(runs)),
                       key=lambda j: runs[k][0] - runs[j][1] if j < k else runs[j][0] - runs[k][1])
            gap = runs[k][0] - runs[near][1] if near < k else runs[near][0] - runs[k][1]
            if ink_of[k] < 0.2 * max(ink_of) and gap <= max(2, 0.3 * (runs[near][1] - runs[near][0])):
                runs[near] = [min(runs[near][0], runs[k][0]), max(runs[near][1], runs[k][1])]
                ink_of[near] += ink_of[k]
                del runs[k], ink_of[k]
                k = 0
            else:
                k += 1
        return [(p + v0, q + v0) for p, q in runs], v, float((cnt.astype(np.float64) ** 2).sum()), (cnt, v0)
    level = sum(q - p for p, q in runs_at(0)[0])
    best = max(range(-40, 41), key=lambda d: (runs_at(d)[2], -abs(d)))
    deg = best if sum(q - p for p, q in runs_at(best)[0]) <= 0.85 * level else 0
    runs, v, _sharp, (cnt, v0) = runs_at(deg)
    if not runs:
        return None
    # each row over its whole ink: widened to where the profile is empty, half-way to the next row at most
    wide = []
    for k, (p, q) in enumerate(runs):
        lo = (runs[k - 1][1] + p + 1) // 2 if k else v0
        hi = (q + runs[k + 1][0]) // 2 if k + 1 < len(runs) else v0 + len(cnt)
        a, b = p, q
        while a > lo and cnt[a - 1 - v0] > 0:
            a -= 1
        while b < hi and cnt[b - v0] > 0:
            b += 1
        wide.append(b - a)
    usual = float(np.median([q - p for p, q in runs]))
    a = np.deg2rad(deg)
    along = xs * np.cos(a) + ys * np.sin(a)
    rows, spans, n, room, long, ends, full = [], [], 0, 0.0, 0.0, [], []
    for (p, q), wd in zip(runs, wide):
        if q - p < max(3, 0.5 * usual):
            continue
        full.append(wd)
        m = (v >= p) & (v < q)
        rows.append((int(xs[m].min()) + x0, int(xs[m].max()) + 1 + x0, int(ys[m].min()) + y0, int(ys[m].max()) + 1 + y0, q - p))
        spans.append((float(along[m].min()), float(along[m].max()) + 1.0))
        n += int(m.sum())
        w = spans[-1][1] - spans[-1][0]
        room, long, ends = room + (q - p) * w, max(long, w), ends + [p, q]
    if not rows or n > ROW_FILL * room:
        return None
    return {"deg": deg, "h": float(np.median([r[4] for r in rows])), "full": float(np.median(full)),
            "rows": [r[:4] for r in rows], "spans": spans,
            "long": long, "high": float(max(ends) - min(ends))}   # the block's size along and across its lines


TILTED = 8   # degrees: lettering tilted more than this fills its box far less than level lettering does


def tilt_size(b):
    """A tilted block's lettering (`angle`, 5 … 40 degrees: its box holds the slanted lines and two empty corners):
    -> (length, height) of the lettering itself, worked out from the box and the angle; None for a level block."""
    x0, y0, x1, y1 = b["bbox"]
    w, h = x1 - x0, y1 - y0
    try:
        a = abs(float(b.get("angle") or 0.0))
    except (TypeError, ValueError):
        a = 0.0
    if 5.0 <= a <= 40.0:
        c, s = np.cos(np.deg2rad(a)), np.sin(np.deg2rad(a))
        d = c * c - s * s
        long, high = (w * c - h * s) / d, (h * c - w * s) / d
        if long > 0 and high > 0 and long * high < w * h:
            return float(long), float(high)
    return None


def tilt_area(b):
    """The area of a block's lettering: its box, for a tilted block the lettering's own length x height (tilt_size)."""
    t = tilt_size(b)
    return t[0] * t[1] if t else float((b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1]))


def level_size(blocks, rows):
    """Tilted source lettering (a line on a phone drawn at an angle), which is lettered level: -> (width, height) of
    the room it really took, turned level (from the measured rows when they are tilted more than TILTED, else from
    a single block's `angle`); None for level lettering, whose box is its room. The translation at dialogue size
    "fits" a tilted line's big slanted box easily: whether it fits the lettering's own room is asked of this size."""
    if rows:
        return (rows["long"], rows["high"]) if abs(rows["deg"]) > TILTED else None
    t = tilt_size(blocks[0]) if len(blocks) == 1 else None
    return t if t and abs(float(blocks[0].get("angle") or 0.0)) > TILTED else None


def letter_size(blocks, text, lang, rows=None):
    """The source's letter size as well as it can be measured (px, about an em): the box-based source_size with tilted
    boxes put right (tilt_area), and never more than the measured rows say (source_rows x ROW_EM / ROW_EM_CAPS /
    ROW_EM_LOWER or X_EM, within ROW_LEAST). Used where a wrong size does harm: text drawn in the picture that must stay as small as it is, and
    the `small` fault."""
    box = (sum(tilt_area(b) for b in blocks) / (langs.text_em(text, lang) * 1.25)) ** 0.5
    if not rows:
        return float(box)
    latin = all(ord(c) < 0x2E80 for c in text)
    if latin and any(c.islower() for c in text):
        em = max(rows.get("full", rows["h"]) * ROW_EM_LOWER, rows["h"] * X_EM)
    else:
        em = rows["h"] * (ROW_EM_CAPS if latin else ROW_EM)
    return float(min(box, max(ROW_LEAST * box, em)))


def left_edge(rows, in_balloon):
    """A left-aligned source block (a notification's lines beside its icon, the lines under a post; they were lettered
    centred, each row shifted its own way): -> the x its rows start at (page px), else None. The rows are level (at
    most TILTED degrees), start within edge_tol of each other and end ragged: their right ends differ by a row height
    or more. Two rows are enough outside balloons when their right ends differ by two row heights; in a balloon it
    takes three (two centred rows of hand lettering often start at about the same x)."""
    if not rows or abs(rows["deg"]) > TILTED:
        return None
    rs = rows["rows"]
    if len(rs) < (3 if in_balloon else 2):
        return None
    lefts, rights = [s[0] for s in rows["spans"]], [s[1] for s in rows["spans"]]
    if (max(lefts) - min(lefts) > edge_tol(rows["h"])
            or max(rights) - min(rights) < max(4.0, rows["h"]) * (1 if len(rs) >= 3 else 2)):
        return None
    return float(min(r[0] for r in rs))


def edge_tol(h):
    """Rows of height h that start within this many px of each other share a left edge (0.3 x h, at least 3 px: an
    icon beside the first row, a quote mark, a letter's side bearing)."""
    return max(3.0, 0.3 * h)


def field_start(clean, box, size):
    """One row of text drawn in the picture: does it start at the left end of a drawn field (art such as an icon, a
    border or a finger within two letters left of it, and plain ground without art for two letters to its right)?
    Such a row is left-aligned in its field: the translation starts where it started. A label between its neighbours
    on plain ground (a camera's mode names) has no art beside it and stays centred."""
    H, W = clean.shape[:2]
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    g = int(round(2 * size))
    a0, a1 = max(0, x0 - g), min(W, x1 + g)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return False
    own = np.zeros((y1 - y0, a1 - a0), bool)
    own[:, x0 - a0:x1 - a0] = True
    art = art_near(clean[y0:y1, a0:a1], own, 0)   # nothing on ground that is not plain
    return bool(art[:, :x0 - a0].sum() >= 3 and art[:, x1 - a0:].sum() < 3)


def list_start(u, units, tol):
    """One row of text drawn in the picture: is it a line of a left-aligned list (another piece outside balloons starts
    at the same x, +- tol, right above or below it: no farther than 1.5 x this row's height)?"""
    x0, y0, x1, y1 = u["bbox"]
    for v in units:
        if v is u or v.get("bubble") is not None or v.get("kind") == "sfx":
            continue
        a0, b0, _a1, b1 = v["bbox"]
        if abs(a0 - x0) <= tol and max(b0 - y1, y0 - b1) <= 1.5 * (y1 - y0) and min(b1, y1) - max(b0, y0) < 0.5 * (y1 - y0):
            return True
    return False


def project_norm(job, lang=langs.DEFAULT_SRC):
    """The project's normal dialogue size (px; one consistent size across the project, never too small):
    the median source letter size of all balloon dialogue in the project (units with at least 2 real letters), from every
    page's layout file, so a page lettered alone (redo) gets the same size. None if the project has too few balloons.
    Kept per worker process while no layout file changes (_NORM): a kept-open lettering worker (`serve`) letters one
    page at a time and would read every layout of a 200-page project for each."""
    ldir = os.path.join(job, "layout")
    try:
        sig = tuple(sorted((e.name, e.stat().st_size, e.stat().st_mtime_ns) for e in os.scandir(ldir)
                           if e.name.endswith(".json")))
    except OSError:
        sig = None
    key = (os.path.abspath(job), lang)
    hit = _NORM.get(key)
    if sig is not None and hit is not None and hit[0] == sig:
        return hit[1]
    norm = _project_norm(ldir, lang)
    if sig is not None:
        _NORM[key] = (sig, norm)
    return norm


_NORM = {}   # project_norm per (project, source language): (the layout files' names / sizes / times, the answer)


def _project_norm(ldir, lang):
    sizes = []
    for fn in sorted(os.listdir(ldir)) if os.path.isdir(ldir) else []:
        if not fn.endswith(".json"):
            continue
        lay = read_json(os.path.join(ldir, fn), {}) or {}
        lg = lay.get("src") or lang
        bmap = {b["id"]: b for b in lay.get("blocks", [])}
        for u in lay.get("units", []):
            if u.get("bubble") is None or u.get("kind") == "sfx":
                continue
            bl = [bmap[i] for i in u["blocks"] if i in bmap]
            src = "".join(b.get("src", "") for b in bl)
            if sum(c not in PUNCT for c in src) >= 2:
                sizes.append(source_size(bl, src, lg))
    return float(np.median(sizes)) if len(sizes) >= 5 else None


DIR_RATIO = 0.65    # a balloon's columns whose letters are under this x what lines inside it get: lettered in lines
DIR_LOG = None      # a list to collect (page, unit, column size, line size, box w, h) when tuning DIR_RATIO
OTHER_GAIN = 1.15  # at the smallest sizes the other direction is used when its letters come out this much bigger
HYPH_GAIN = 1.15   # a word is broken with a hyphen only when that keeps the letters this much bigger than whole words
BOX_GAIN = 1.25    # … and in a narrow drawn box this much, when the whole words are no small ones
LONG_EM = 40  # a piece with more letters than this (in em) is running text, never a shout
STACK_FACTOR = 0.45  # a short word stacked in a narrow oval may be set down to this x normal (a sound word set small)


def size_plan(ssz, norm, cap, em=0.0):
    """-> (target, floor) for one piece of dialogue. Same size as the project's dialogue unless the source was clearly
    different on purpose: clearly bigger (a shout) stays bigger, clearly smaller (a whisper, an aside) stays a little smaller
    but not below 82 % of normal (pages are shown smaller than they are, so small letters get hard to read). Floor = the
    smallest size used before breaking words / using more of the balloon / overflowing: 78 % of normal for every piece.
    `em` = the source text's length: a long piece that measures bigger (a ragged block of narration: its box is much larger
    than its letters) is not a shout and gets the normal size."""
    rel = ssz / norm
    if rel > 1.3 and em > LONG_EM:
        rel = 1.0
    if rel > 1.3:
        target = ssz * 1.05
    elif rel < 0.7:
        target = max(ssz * 1.05, norm * 0.82)
    else:
        target = norm
    target = int(round(min(target, cap)))
    floor = int(round(norm * (1.0 if rel > 1.3 else 0.78)))   # a shout keeps at least the normal size before anything
    return target, max(9, min(floor, target))                 # else gives way


# px: the smallest letters still readable in each target's script on a page up to READ_W wide. Latin capitals read smaller
# than Hangul, kana and Chinese characters (the strokes of a Chinese character are finer than a Hangul syllable's and
# need the same size); Cyrillic sits between the two. A wider page is shown shrunk, so its floor grows with its width.
READABLE = {"en": 10, "ko": 11, "ja": 11, "es": 10, "pt": 10, "de": 10, "ru": 10, "zh-hans": 11, "zh-hant": 11}
READ_W = 1200


def readable_floor(dst, W, H=None):
    """The smallest letter size (px) still readable for the target's script at this page size."""
    return int(round(READABLE.get(dst, READABLE.get("en", 10)) * max(1.0, W / READ_W)))


def fill_holes(m):
    """A mask with its holes filled (the balloon model's mask can leave holes where dark letters were)."""
    import cv2
    n, lab = cv2.connectedComponents((~m).astype(np.uint8), connectivity=4)
    edge = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return m | ~np.isin(lab, edge)


def balloon_ink(clean, sin):
    """Ink inside a balloon of the erased page (crop `clean`, balloon mask crop `sin`): what is still drawn there after the
    erase (its outline where the mask covers it, the panel frame where the balloon opens into it, art poking in, a kept
    sound effect, leftover letters). Ink = differs from the balloon's paper (its median) by more than 120 (sum over R, G,
    B), blobs of 15 px or more (paper grain left out). -> (label image, stats, blob ids that count) or None (no paper:
    a toned or drawn balloon, where 25 % or more is ink)."""
    import cv2
    if sin.sum() < 50:
        return None
    sub = clean.astype(np.int32)
    paper = np.median(sub[sin], axis=0)
    ink = (np.abs(sub - paper).sum(axis=2) > 120) & sin
    if ink.sum() > 0.25 * sin.sum():
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    ok = st[:, cv2.CC_STAT_AREA] >= 15
    ok[0] = False
    return lab, st, ok


def keep_off_ink(clean, sin, margin):
    """The balloon's free room for letters: its mask less the ink still drawn in it (balloon_ink) and `margin` px around
    that ink, so lines keep clear of an outline inside the mask, the panel frame and art poking in.
    -> the reduced mask crop, or `sin` unchanged when that would leave less than half of it (a busy balloon)."""
    res = balloon_ink(clean, sin)
    if res is None:
        return sin
    lab, st, ok = res
    if not ok.any():
        return sin
    out = sin & ~dilate(ok[lab], margin)
    return out if out.sum() >= 0.5 * sin.sum() else sin


PLAIN = 0.8      # the ground under a piece's spot is plain when this share lies within 40 of its median
ART_DIST = 120   # a pixel differing from the ground by more than this (sum over R, G, B) is art, not the same ground


def art_near(clean, own, margin):
    """Outside balloons: what around a piece's own spot is not its ground (crop `clean` of the erased page, `own` = the
    spot's mask crop): pixels that differ from the ground under the spot (its median) by ART_DIST, + `margin` px. -> mask."""
    if own.sum() < 20:
        return np.zeros(own.shape, bool)
    g = np.median(clean[own].reshape(-1, 3), axis=0)
    if (np.abs(clean[own].astype(np.int32) - g).sum(axis=1) <= 40).mean() < PLAIN:
        return np.zeros(own.shape, bool)   # no plain ground to keep to (a screen tone, art): the old letters' place rules
    art = np.abs(clean.astype(np.int32) - g).sum(axis=2) > ART_DIST
    return dilate(art, margin) & ~own


def plain_spot(clean, own):
    """Is the ground under a piece's own spot plain (crop `clean` of the erased page, `own` = the spot's mask crop)? Only
    then can `same_ground` tell more of that ground from art (art_near's test)."""
    if own.sum() < 20:
        return False
    px = clean[own].reshape(-1, 3).astype(np.int32)
    return bool((np.abs(px - np.median(px, axis=0)).sum(axis=1) <= 40).mean() >= PLAIN)


def from_edge(a, e):
    """A left-aligned piece's room (crop `a`; its lines start at column `e`): per row only the free run that starts at
    the edge (within 3 px). A row whose start is taken (letters already lettered there, art) is no room: its line had
    jumped to the far side of what blocks it."""
    out = np.zeros_like(a)
    e = max(0, int(e))
    for y in range(a.shape[0]):
        row = a[y, e:]
        s = np.flatnonzero(row[:4])
        if not len(s):
            continue
        s = int(s[0])
        stop = np.flatnonzero(~row[s:])
        out[y, e + s:e + s + (int(stop[0]) if len(stop) else len(row) - s)] = True
    return out


def anchor_left(fit, font_key, lang):
    """A left-aligned piece (its room was cut off straight at the edge the source's rows started at): every line of a
    fit in lines starts at the left end of its own rows instead of being centred (the same x for all, but where the
    room's side bulges in)."""
    f = fonts.font(font_key, fit["size"], lang)
    fit["centres"] = [fit["lefts"][k] + f.getlength(line) / 2 for k, line in enumerate(fit["lines"])]


def same_ground(clean, own, room, margin):
    """Outside balloons, more room around a piece on plain ground (a title on a drawn booklet, a caption box): only the
    part of `room` on the same ground as the piece's own spot (art_near) and joined to that spot, so letters stay on
    the prop and never jump its edge onto the paper around it. -> room (crop) | own."""
    import cv2
    art = art_near(clean, own, margin)
    if not art.any():   # no plain ground: unchanged
        return room | own
    a = (room & ~art) | own
    n, lab = cv2.connectedComponents(a.astype(np.uint8), connectivity=4)
    keep = np.unique(lab[own])
    return np.isin(lab, keep[keep > 0]) | own


HAIRLINE = 0.08   # a blob thinner than this x the source letter size (at least 1.5 px) is a drawn hairline, no letter


def ink_left(clean, sin, span, ssz):
    """Source lettering left inside a balloon whose text was replaced: blobs of ink in the erased balloon,
    wholly inside it (not on its edge: outline, art reaching in), within the span of its text boxes (+ half a letter),
    letter-sized (0.3 … 1.6 x the source letter size `ssz`) and as thick as a letter's stroke: a hairline drawn inside
    a paper region (a fold line on cloth, letter-sized but one pixel thin) is no lettering. Thickness = the blob's
    area / its box's diagonal (a lone capital I of 24 px letters: about 3 px; HAIRLINE). -> how many."""
    import cv2
    res = balloon_ink(clean, sin)
    if res is None:
        return 0
    lab, st, ok = res
    rim = sin & dilate(~sin, 2)
    rim[[0, -1], :] |= sin[[0, -1], :]
    rim[:, [0, -1]] |= sin[:, [0, -1]]
    ok = ok.copy()
    ok[np.unique(lab[rim])] = False
    x0, y0, x1, y1 = span
    g = int(0.5 * ssz)
    big = np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    inside = ((st[:, 0] >= x0 - g) & (st[:, 1] >= y0 - g) & (st[:, 0] + st[:, 2] <= x1 + g) & (st[:, 1] + st[:, 3] <= y1 + g))
    thick = st[:, cv2.CC_STAT_AREA] / np.maximum(1.0, np.hypot(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]))
    return int((ok & inside & (big >= 0.3 * ssz) & (big <= 1.6 * ssz) & (thick >= max(1.5, HAIRLINE * ssz))).sum())


def order_fault(u, bmap, src):
    """A vertical-text source (ja): the blocks of one balloon read in the wrong order: a later block lies to the right of an
    earlier one at the same height (columns are read right to left)."""
    if not langs.source(src).vertical_text or u.get("bubble") is None:
        return False
    bl = [bmap[i]["bbox"] for i in u["blocks"] if i in bmap]
    for a, b in zip(bl, bl[1:]):
        ov = min(a[3], b[3]) - max(a[1], b[1])
        if ov > 0.5 * min(a[3] - a[1], b[3] - b[1]) and (b[0] + b[2]) / 2 > a[2]:
            return True
    return False


FAULT_SHARE = 0.02   # this share of a piece's new letter pixels outside its balloon / on ink of the art is a fault


SMALL_OK = 0.95   # lettered at this x the source's own letter size or bigger: not `small`, whatever the project's size


def piece_faults(u, mode, ink, box, inb, clean, bmap, src, ssz, size=None, lsz=None):
    """What went wrong with one lettered piece, for the fit report (`faults`; without it the run said nothing although
    lines had spilled out of their balloons): the fit modes that give way ("over" past the edge, "small", "below" the
    floor), and in a balloon: "outside" (FAULT_SHARE of the new letters outside the balloon), "on_ink" (on the ink still
    drawn in it: outline, frame, art poking in), "ink_left" (source lettering left inside it, ink_left), "order" (its
    blocks out of the reading order, order_fault). `ink` = the pixels the lettering changed in `box`. No "small" for
    a piece lettered `size` px when that is SMALL_OK x the source's own letter size `lsz` or more (a sign or a line
    of a drawn screen, 11 px in the source and lettered at 12, was reported `small` against the project's 23: a
    warning for nothing; the mode stays "small")."""
    out = [mode] if mode in ("over", "small", "below") else []
    if mode == "small" and size and lsz and size >= SMALL_OK * lsz:
        out = []
    if inb is None:
        return out
    rx0, ry0, rx1, ry1 = box
    if ink is not None and ink.sum() >= 20:
        ib = inb[ry0:ry1, rx0:rx1]
        n = ink.sum()
        if (ink & ~ib).sum() > FAULT_SHARE * n and "over" not in out:
            out.append("outside")
        res = balloon_ink(clean[ry0:ry1, rx0:rx1], ib)
        if res is not None:
            lab, _st, ok = res
            if (ink & dilate(ok[lab], 1)).sum() > FAULT_SHARE * n:
                out.append("on_ink")
    ys, xs = np.nonzero(inb)
    if len(ys):
        bx0, by0, bx1, by1 = xs.min(), ys.min(), xs.max() + 1, ys.max() + 1
        bl = [bmap[i]["bbox"] for i in u["blocks"] if i in bmap]
        if bl:
            span = (min(b[0] for b in bl) - bx0, min(b[1] for b in bl) - by0, max(b[2] for b in bl) - bx0,
                    max(b[3] for b in bl) - by0)
            if ink_left(clean[by0:by1, bx0:bx1], inb[by0:by1, bx0:bx1], span, ssz):
                out.append("ink_left")
    if order_fault(u, bmap, src):
        out.append("order")
    return out


def lum(c):
    c = np.asarray(c, np.float32)
    return c[..., 0] * 0.299 + c[..., 1] * 0.587 + c[..., 2] * 0.114


def text_boxes(L, fit, x0, y0, lk, dst):
    """The page rectangles a fit result's lines (or columns) take: -> [(x0, y0, x1, y1)]."""
    s = fit["size"]
    out = []
    if fit.get("cols") is not None:
        adv = fit.get("adv", s)
        for c in fit["cols"]:
            out.append((x0 + c["x"], y0 + c["y"], x0 + c["x"] + s, y0 + c["y"] + len(c["cells"]) * adv))
        return out
    f = fonts.font(lk, s, dst)
    for k, line in enumerate(fit.get("lines") or []):
        w = f.getlength(line)
        cx = fit["centres"][k] if k < len(fit.get("centres") or []) else fit.get("w", 0) / 2
        top = y0 + fit["top"] + k * fit["lh"]
        out.append((x0 + cx - w / 2, top, x0 + cx + w / 2, top + fit["lh"]))
    return out


def ground_under(L, fit, x0, y0, lk, dst, clean):
    """The erased page's pixels under the letters' lines (+ a quarter letter around): -> N x 3 or None."""
    H, W = clean.shape[:2]
    g = max(2, fit["size"] // 4)
    px = []
    for a, b, c, d in text_boxes(L, fit, x0, y0, lk, dst):
        a, b, c, d = max(0, int(a) - g), max(0, int(b) - g), min(W, int(c) + g), min(H, int(d) + g)
        if c > a and d > b:
            px.append(clean[b:d, a:c].reshape(-1, 3))
    return np.concatenate(px) if px else None


BW = ((0, 0, 0), (255, 255, 255))
CONTRAST = 90     # luminance difference between letters and ground that reads well
BUSY = 0.15       # this share of the ground too close to the letters' colour: an outline is needed


def readable(fill, outline, ground, hollow, grey=False):
    """-> (fill, outline, busy): the letters' colours on this ground. Kept: the source's outlined style (its outline
    makes it readable anywhere) and a colour that contrasts with the ground; else black on light ground, white on dark.
    busy = a share BUSY of the ground is close to the letters' colour (mixed art): draw with a thicker outline.
    grey=True: `fill` is the source's own grey (ink_grey); a grey fainter than reads well stays grey, as dark (on dark
    ground: as light) as reads well: CONTRAST + 10 from the ground, instead of turning black."""
    if ground is None or not len(ground):
        return fill, outline, False
    gl = lum(ground)
    med = float(np.median(gl))
    d = float(lum(fill)) - med
    if grey and not hollow and GREY_GROUND <= abs(d) < CONTRAST + 10 and (med >= CONTRAST + 10 if d < 0 else med <= 245 - CONTRAST):
        v = int(round(med - CONTRAST - 10 if d < 0 else med + CONTRAST + 10))
        fill, outline = (v, v, v), (BW[1] if d < 0 else BW[0])
    elif not hollow and abs(float(lum(fill)) - med) < CONTRAST:
        fill, outline = BW if med >= 128 else BW[::-1]
    elif not hollow and abs(float(lum(outline)) - float(lum(fill))) < CONTRAST:
        outline = BW[1] if float(lum(fill)) < 128 else BW[0]
    busy = not hollow and float((np.abs(gl - float(lum(fill))) < CONTRAST).mean()) > BUSY
    return fill, outline, busy


BLANK = 0.03   # fewer seen pixels than this x letters x size² = nothing readable was drawn
ON_ART = 0.08  # outside balloons: this share of the new letters on art beyond the piece's own spot is a fault


def picture_faults(seen, box, clean, size, text, dst, W, own):
    """Checks of the lettered picture (without them the run said `fit` for an invisible line): "blank" (few or no
    pixels drawn that differ from the page), "below" (letters smaller than readable for the script at this page size),
    outside balloons "on_ink" (letters over the art around the piece's own spot; `own` = that spot's page mask)."""
    out = []
    n = 0 if seen is None else int(seen.sum())
    letters = sum(c.isalnum() for c in text)   # marks only ("……") draw few pixels by design
    if n < max(20, BLANK * min(letters, 40) * size * size):
        out.append("blank")
    if size < readable_floor(dst, W):
        out.append("below")
    if own is not None and n >= 20:
        rx0, ry0, rx1, ry1 = box
        art = art_near(clean[ry0:ry1, rx0:rx1], own[ry0:ry1, rx0:rx1], 0)
        if (seen & art).sum() > ON_ART * n:
            out.append("on_ink")
    return out


def page_faults(lettered, blab, layout_blocks, report, vertical):
    """Checks over a page: "empty" = a balloon whose source text was erased has no new letters in it (a line
    placed by its text box above its balloon; or two balloons merged into one piece), on the piece that held its text;
    "mixed_dir" (vertical targets) = a balloon lettered against the project's direction rule on a page whose other
    balloons follow it."""
    H, W = blab.shape
    page_ink = np.zeros((H, W), bool)
    for _u, _h, _fb, ink, (rx0, ry0) in lettered:
        if ink is not None:
            page_ink[ry0:ry0 + ink.shape[0], rx0:rx0 + ink.shape[1]] |= ink
    bl = {b["id"]: b for b in layout_blocks}
    for u, _h, _fb, _ink, _o in lettered:
        if report[u["id"]].get("mode") == "user":   # the user moved its letters on purpose
            continue
        for b in sorted({bl[i].get("bubble") for i in u["blocks"] if i in bl and bl[i].get("bubble") is not None}):
            m = blab == b + 1
            if m.sum() >= 100 and (page_ink & m).sum() < 10:
                fl = report[u["id"]].setdefault("faults", [])
                if "empty" not in fl:
                    fl.append("empty")
    if vertical:
        dirs = [(u, h, fb) for u, h, fb, _i, _o in lettered if u.get("bubble") is not None and u.get("kind") != "sfx"]
        if any(not fb for _u, _h, fb in dirs):
            for u, _h, fb in dirs:
                if fb:
                    report[u["id"]].setdefault("faults", []).append("mixed_dir")


def project_size(opts):
    """The project's letter size option (x the automatic size), 0.6 … 1.6, default 1.0."""
    try:
        v = float(opts.get("size") or 1.0)
    except (TypeError, ValueError):
        v = 1.0
    return min(1.6, max(0.6, v))


def allowed_dirs(dst):
    T = langs.target(dst)
    if "auto" in T.directions:
        return {"h", "v"}
    return {_DIRS[d] for d in T.directions if d in _DIRS} or {_DIRS.get(T.direction, "h")}


def pick_direction(u, t, opts, dst):
    """-> ("h" | "v", auto). A line's own `dir` > the project's `direction` > auto, within what TARGETS[dst].directions allows.
    Auto: a target lettered vertically by default (ja) letters a box wider than 1.6 x its height horizontally, else
    vertically; any other target horizontally."""
    allowed = allowed_dirs(dst)
    if len(allowed) == 1:
        return next(iter(allowed)), False
    d = (t or {}).get("dir")
    if d in allowed:
        return d, False
    cd = _DIRS.get(opts.get("direction"))
    if cd in allowed:
        return cd, False
    if langs.target(dst).direction == "vertical":
        b = u["bbox"]
        if u.get("bubble") is None and u.get("kind") != "sfx":   # captions, signs: columns only in a tall narrow box
            return ("v" if (b[3] - b[1]) > TALL * (b[2] - b[0]) else "h"), True
        return ("h" if (b[2] - b[0]) > 1.6 * (b[3] - b[1]) else "v"), True
    return "h", True


TALL = 1.2          # a box outside balloons this many times taller than wide is lettered in columns (vertical targets)
MIN_CELLS = 4       # columns must hold at least this many letters (at the project's size, with their spacing): fewer
                    # split words over columns of one to three letters, tiny text in a big balloon
FLAT_CELLS = MIN_CELLS   # (older name)
COL_ASPECT = 1.0    # columns only in a balloon at least this many times taller than wide (a wide flat balloon: lines) …
COL_ASPECT_LTR = 1.2   # … and this many times when the source is written in lines (a Korean webtoon, a western comic):
                       # its balloons are drawn for lines, so only a clearly tall one takes columns
CHAT_FILL = 0.88    # a "balloon" filling this much of its box (a rounded rectangle: an oval fills 0.79) …
CHAT_WIDE = 1.2     # … and this many times wider than high is a chat-app bubble, a caption box or a sign (a board taken
                    # for a balloon): lettered in lines


def balloon_dir(room, sin, size, src_lines=False):
    """The one rule for balloons in a vertical target (one page had mixed directions): columns only in a balloon taller
    than wide (COL_ASPECT; COL_ASPECT_LTR when the source page is written in lines, `src_lines`) whose free room holds
    MIN_CELLS letters per column at the project's size; lines in a wide or flat balloon and in a chat-app bubble (a wide
    rounded rectangle). `room` = the balloon's free room (crop), `sin` = its mask (crop)."""
    ys, xs = np.nonzero(sin)
    if len(ys):
        bw, bh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        if sin.sum() >= CHAT_FILL * bw * bh and bw >= CHAT_WIDE * bh:
            return "h"
        if bh < (COL_ASPECT_LTR if src_lines else COL_ASPECT) * bw:
            return "h"
    col = room.sum(axis=0).max() if room is not None and room.any() else 0
    return "h" if col < MIN_CELLS * size * 1.04 else "v"


def poor_columns(fit):
    """Columns a letterer would not set: words broken across columns (letter_v fell back to breaking inside words) or
    two or more columns that each hold fewer than MIN_CELLS letters."""
    if not fit or fit.get("dir") != "v":
        return False
    cols = fit.get("cols") or []
    return bool(fit.get("fine")) or (len(cols) >= 2 and max(len(c["cells"]) for c in cols) < MIN_CELLS)


def page_panels(lay):
    """The page's panels in force (SPEC_FrameEdit §2): the user's `panels_user` when the layout has it (an empty list =
    the user removed them all), else the detector's `panels`."""
    pu = lay.get("panels_user")
    return pu if isinstance(pu, list) else (lay.get("panels") or [])


def user_box(t, W, H):
    """A line's hand frame (SPEC_FrameEdit §2): the `trans` entry's `box` = [x0, y0, x1, y1] in page pixels -> integers,
    ordered, clamped to the page, each side at least 12 px; None = automatic (absent, null or not four numbers)."""
    b = (t or {}).get("box")
    if not isinstance(b, (list, tuple)) or len(b) != 4:
        return None
    try:
        x0, y0, x1, y1 = [int(round(float(v))) for v in b]
    except (TypeError, ValueError):
        return None
    x0, x1 = sorted((max(0, min(W, x0)), max(0, min(W, x1))))
    y0, y1 = sorted((max(0, min(H, y0)), max(0, min(H, y1))))
    if x1 - x0 < 12:
        x0 = max(0, min(x0, W - 12))
        x1 = min(W, x0 + 12)
    if y1 - y0 < 12:
        y0 = max(0, min(y0, H - 12))
        y1 = min(H, y0 + 12)
    return x0, y0, x1, y1


PX_GROW = 0.30   # a hand frame with `px` may grow about its centre by up to this share (in steps of 4 %) to keep the size


def user_px(t):
    """A hand frame's letter size to keep (SPEC_EditFeatures §5.1): the `trans` entry's `px`, a whole number 9 … 400
    beside a `box`; None = the automatic size plan (absent, null, no number, out of range). Whoever makes a frame out
    of an automatic line's `area` (the page's first drag, the agent's move_line) gives the size the letters had: the
    same text fitted into the area's rectangle instead of the balloon's shape came out smaller or in other lines."""
    v = (t or {}).get("px")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not -1e6 < v < 1e6:
        return None
    v = int(round(v))
    return v if 9 <= v <= 400 else None


def grown(box, share, W, H):
    """`box` grown about its centre by `share` of its width and height, inside the page."""
    x0, y0, x1, y1 = box
    gx, gy = int(round((x1 - x0) * share / 2)), int(round((y1 - y0) * share / 2))
    return max(0, x0 - gx), max(0, y0 - gy), min(W, x1 + gx), min(H, y1 + gy)


USER_OUT = 0.15   # a hand frame of a balloon line with more than this share off its balloon: lettered with an outline


def area_rect(ink, rx0, ry0, size, fallback, W, H):
    """The rectangle a line's letters were set in, for the page's frame editor (SPEC_FrameEdit §4, report `area`): the
    box of the pixels the lettering changed (+ a quarter letter), else `fallback`; each side at least 12 px."""
    if ink is not None and ink.any():
        ys, xs = np.nonzero(ink)
        g = max(2, size // 4)
        x0, y0, x1, y1 = rx0 + xs.min() - g, ry0 + ys.min() - g, rx0 + xs.max() + 1 + g, ry0 + ys.max() + 1 + g
    else:
        x0, y0, x1, y1 = fallback
    return list(user_box({"box": [x0, y0, x1, y1]}, W, H))


def letter_module(direction):
    """-> (module, fell back?). Vertical = transapp.worker.letter_v when it exists, else horizontal."""
    if direction == "v":
        name = __package__ + ".letter_v"
        if importlib.util.find_spec(name) is not None:
            return importlib.import_module(name), False
        return letter_h, True
    return letter_h, False


def _layout_finder(models):
    """The project's own layout detector as a box finder for the leftover check: `finder(picture) -> [(box, score, cls)]`
    over the text / sound-effect finds on a finished page (cls "text" or "sfx", which the piece's kind uses:
    leftover._kind), or None when the model is not installed here (its weights or its
    package missing: then the page is left never checked rather than read by a guess). Loaded once per worker process and
    kept for the other pages of the run.

    A model that is there and does not load (the card out of memory with several letterers on it, damaged weights)
    raises: check_left then says `failed` with the fault's kind, as for a reader. It used to read as not installed too,
    which hid the fault. Nothing is kept then, so the next page tries the load again.

    This is the one GPU call of the check, and it is only made for a source whose reader reads a crop at a time (manga-ocr
    for Japanese): a source the paddle readers can look at whole is read by them on the CPU."""
    layout = _FINDER.get("layout")
    if layout is None:
        try:
            from . import detect

            there = (importlib.util.find_spec("rfdetr") is not None
                     and os.path.isfile(os.path.join(detect.layout_dir(models or None), "model.safetensors")))
        except (ImportError, ValueError):   # (find_spec: a package half there)
            there = False
        if not there:
            return None
        layout = _FINDER["layout"] = detect.load_layout(models)

    def finder(picture):
        from . import detect

        # Found lower than the project's own pass on purpose: this check exists to find what that pass missed, so asking
        # with its thresholds would reproduce its blind spots. Measured on made-up manga pages, the model's own
        # confidence on lettered text sits around 0.26 … 0.33 — just over the project threshold of 0.25, and under it at
        # some sizes. A box found here costs one cheap crop read; one not found is a miss nobody sees. The TEXT decides.
        items = detect.layout_items(layout, picture.convert("RGB"), floor=LEFT_FLOOR)
        return [(it["bbox"], float(it["score"]), it["cls"]) for it in items if it["cls"] in ("text", "sfx")]

    return finder


_FINDER = {}    # the run's layout model, loaded once (check_left)
LEFT_FLOOR = 0.05   # the leftover check's own detector floor (see finder: lower than the project's THRESH on purpose)
_LEFT_READERS = {}   # the leftover check's readers, loaded once per worker process (_left_reader)


def _left_reader(name, models, beside=None):
    """The leftover check's reader for the engine `name`: loaded once per worker process and kept for the other pages
    of the run (the check loaded a new one for every page). `beside` (gpu.left_readers, which the app passes to its
    workers as TRANSAPP_GPU_LEFT_READERS; ⚡ measured on real pages) = how many readers look at a page's
    bands side by side, for a reader that reads a whole page (PaddleReader.side_by_side: the same answer, sooner);
    1, nothing or a bad value = one band after the other, as before. A reader that reads a crop at a time
    (manga-ocr) is not touched by it."""
    key = (name, models)
    reader = _LEFT_READERS.get(key)
    if reader is None:
        from . import ocr

        reader = _LEFT_READERS[key] = ocr.load(name, models)
    try:
        n = max(1, int(beside or 1))
    except (TypeError, ValueError):
        n = 1
    if hasattr(reader, "side_by_side"):
        reader.side_by_side(n)
    return reader


def left_about(job, page, lay, tr_units, opts, base):
    """What the page's leftover answer hangs on besides its lettering (leftover.about; `base` = the picture's file the page
    is lettered on), or None: the check then looks at the page. Never raises."""
    from .. import leftover

    try:
        from . import ocr
        from .. import config as app_config

        src = (lay or {}).get("src") or opts.get("src") or ""
        reader = ocr.pick(src, "", (app_config.load().get("paths") or {}).get("models") or "")
        return leftover.about(base, src, opts.get("dst") or "", str(reader), lay, {"units": tr_units}, opts)
    except Exception:
        return None


def left_before(job, page, of):
    """Before the new picture takes the old one's place: (the lettered page as it was, the pieces of its leftover answer)
    when that answer was given for exactly this page (`of`, left_about) and that picture, else None. Never raises."""
    from .. import leftover

    try:
        pic = os.path.join(job, "out", page + ".png")
        left = leftover.stored_for(job, page, of, pic)
        return None if left is None else (np.array(load_rgb(pic)), left)
    except Exception:
        return None


def left_holds(was, new, clean_np, src_im, lettered, own_looks, tr, src):
    """The pieces of the answer from before (`was`, left_before) when they hold for the page as lettered now
    (leftover.holds), else None: the check looks at the page. `lettered` = this lettering's lines with their ink. A line
    whose text has a letter of the source's own script, or that has its own lettering (🤖 its drawing may hold any text),
    may read as the source itself: it must not have changed. Never raises."""
    from .. import leftover
    from .detect import _own_letters

    if was is None:
        return None
    try:
        unsure = [(ink, at) for u, _h, _p, ink, at in lettered
                  if u["id"] in own_looks or _own_letters(trans_text(tr.get(u["id"]) or {}), src)]
        return was[1] if leftover.holds(was[0], new, clean_np, was[1], unsure, orig=src_im) else None
    except Exception:
        return None


class Unsupported(Exception):
    """The leftover check cannot look at this page (_look)."""


def _look(page, lay, tr_units, opts, picture):
    """The leftover check's look at a lettered page -> (its pieces, did a whole-page reader find them). Raises Unsupported
    with the reader's name when that reader needs the layout model and it is not installed."""
    from .. import config as app_config
    from .. import leftover
    from . import ocr

    models = (app_config.load().get("paths") or {}).get("models") or ""
    src = (lay or {}).get("src") or opts.get("src") or ""
    reader = _left_reader(ocr.pick(src, "", models), models, os.environ.get("TRANSAPP_GPU_LEFT_READERS"))
    finder = None
    if not hasattr(reader, "page_lines"):
        # This reader reads a crop at a time (manga-ocr for a Japanese source, VLM): the page's text boxes come from
        # the project's layout detector instead, and each crop is read with that reader. Without the detector the
        # answer would be a false "nothing left", so a page it cannot look at is left never checked.
        finder = _layout_finder(models)
        if finder is None:
            raise Unsupported(type(reader).__name__)
    return leftover.check_page(picture, reader, src, lay, {"units": tr_units}, opts, finder=finder), finder is None


def look_later(job, names):
    """`left <project> <page …>`: the leftover check of pages lettered before (leftover.put_off; the app runs it after its
    answer, transapp/left_later.py). One line a page: {"looked": page, "pic": the sum of the picture looked at, "left": its
    pieces, or null when it could not be looked at, "of": what the answer hangs on, as check_left stores it}. Writes
    nothing: the app stores the answer, if the page's picture is still that one."""
    from .. import leftover

    opts = job_options(job)
    for page in pages_of(job, names):
        said = {"looked": page, "pic": None, "left": None}
        try:
            pic = os.path.join(job, "out", page + ".png")
            said["pic"] = leftover.file_sum(pic)
            picture = load_rgb(pic)
            lay = read_json(os.path.join(job, "layout", page + ".json")) or {}
            tr = {int(k): v for k, v in ((read_json(os.path.join(job, "trans", page + ".json"), {}) or {}).get("units") or {}).items()}
            clean = os.path.join(job, "clean", page + ".png")
            of = left_about(job, page, lay, tr, opts, clean if os.path.isfile(clean) else src_path(job, page)) if lay else None
            found, whole = _look(page, lay, tr, opts, picture)
            if leftover.file_sum(pic) == said["pic"]:   # (the picture read is the one summed)
                said["left"] = found
                if of and whole:
                    said["of"] = {**of, "pic": said["pic"]}
        except Unsupported as e:
            said["why"] = f"unsupported: {e}"
        except Exception as e:
            said["why"] = f"{type(e).__name__}: {e}"
        emit(**said)


def check_left(job, page, lay, tr_units, opts, picture, of=None, same=None):
    """Write out/<page>_left.json for the page just lettered (MissedText slice 1, docs/CONTRACT.md §A).

    The check is a convenience for the person reading the finished page, never a reason for the lettering to fail: a
    model that is not installed here, a reader or model that raises (the card out of memory with several letterers on
    it, a model that does not load, a damaged layout) or any other fault is said (`unsupported`, or `failed` with the
    fault's kind) and the lettering stands. Called with the picture already saved, so a crash here cannot cost the
    lettering.

    -> the object written, or None when no answer was written. Whenever no answer is written, the answer the page had is
    cleared (leftover.clear: it was about the picture before this lettering), so the page reads as never checked, not
    clean and not with flags of another picture; its rev still counts for the next answer.

    `of` = what the answer hangs on (left_about), stored with a whole-page reader's answer. `same` = the pieces of the answer from before when they
    hold for this lettering too (left_holds; [] = nothing left): stored again under the next rev, no model loaded.
    TRANSAPP_LEFT_LATER (the app on your own PC, for a request's lettering): a page that must be looked at is only noted
    (leftover.put_off) and the check follows the app's answer (transapp/left_later.py, look_later)."""
    from .. import leftover

    written = False
    try:
        src = (lay or {}).get("src") or opts.get("src") or ""
        if leftover.blind(src, opts.get("dst") or ""):
            # the translation is written in the letters the check counts as the source's (en -> es, ru -> uk, ja -> zh):
            # every lettered line would be "left", so the page is not checked (never checked: no spots, no count)
            leftover.clear(job, page)
            emit(left="unsupported", page=page, why="same_script")
            return None
        later = os.environ.get("TRANSAPP_LEFT_LATER") == "1"
        pic = leftover.file_sum(os.path.join(job, "out", page + ".png")) if of or later else None
        of = {**of, "pic": pic} if of and pic else None
        if same is not None and of:
            obj = leftover.write(job, page, same, leftover.next_rev(job, page), of)
            written = True
            emit(left=len(obj["left"]), page=page, rev=obj["rev"], same=True)
            return obj
        if later and pic:
            leftover.put_off(job, page, pic)
            written = True
            emit(left="later", page=page)
            return None
        try:
            found, whole = _look(page, lay, tr_units, opts, picture)
        except Unsupported as e:
            leftover.clear(job, page)   # (no answer is about this picture: never checked)
            emit(left="unsupported", page=page, reader=str(e))
            return None
        rev = leftover.next_rev(job, page)
        # (only a whole-page reader's answer may be kept: the layout detector's boxes change with letters elsewhere on the
        # page, so its "nothing left" says nothing about the next lettering: no `of`, the page is looked at every time)
        obj = leftover.write(job, page, found, rev, of if whole else None)
        written = True
        emit(left=len(obj["left"]), page=page, rev=obj["rev"])
        return obj
    except Exception as e:
        if not written:
            leftover.clear(job, page)
        try:
            emit(left="failed", page=page, why=f"{type(e).__name__}: {e}")
        except Exception:
            pass
        return None


def save_lettered(base, job, page, src_im):
    """The lettered page `base` written as out/<page>.png, and only when it opens and decodes whole at its source page's
    size (src_im, the source as decoded: common.save_picture with check_size). Else nothing new is there under that name
    and PictureFault ends the page as any lettering failure does: a run fails on our side (the hosted job marks the pages
    it left unfinished; their credits come back, ▶ Continue letters them again, charged once), a one-page lettering
    loses the page's picture (Jobs._page_failed), and `serve` says {"failed": page}."""
    try:
        save_picture(base, os.path.join(job, "out", page + ".png"), check_size=(src_im.shape[1], src_im.shape[0]))
    except PictureFault as e:
        raise PictureFault(f"the lettered picture of page {page} {e}") from None


def typeset(job, names):
    import cv2
    opts = job_options(job)
    src, dst = opts["src"], opts["dst"]
    T = langs.target(dst)
    fkey = opts.get("font") if opts.get("font") in T.fonts else langs.default_font(dst)   # the project's font
    caps = bool(opts.get("caps"))
    csz = project_size(opts)
    pages = pages_of(job, names)
    norm = project_norm(job, src)
    os.makedirs(os.path.join(job, "out"), exist_ok=True)
    for n, page in enumerate(pages, 1):
        emit(stage="lettering", page=n, of=len(pages), name=page)
        lay = read_json(os.path.join(job, "layout", page + ".json"))
        clean = os.path.join(job, "clean", page + ".png")
        erased = clean if os.path.isfile(clean) else src_path(job, page)
        base = load_rgb(erased)
        src_im = np.array(load_rgb(src_path(job, page)))
        if not lay:
            save_lettered(base, job, page, src_im)
            # A page with no layout was not lettered at all: whatever the source prints is still on it, so the leftover
            # check runs here too (it is the case where a reader found nothing at all and the page went out as drawn).
            check_left(job, page, {}, {}, opts, base)
            continue
        lsrc = lay.get("src") or src
        W, H = lay["w"], lay["h"]
        tr = {int(k): v for k, v in ((read_json(os.path.join(job, "trans", page + ".json"), {}) or {}).get("units") or {}).items()}
        answer_of = left_about(job, page, lay, tr, opts, erased)   # (before the lettering: `lay` as it is stored)
        tlab = np.array(Image.open(os.path.join(job, "masks", page + "_text.png"))).astype(np.int32)
        blab = np.array(Image.open(os.path.join(job, "masks", page + "_bubbles.png")))
        clean_np = np.array(base)   # the erased page, before any new letters
        draw = ImageDraw.Draw(base)
        bmap = {b["id"]: b for b in lay["blocks"]}
        last = read_json(os.path.join(job, "out", page + "_fit.json"), {}) or {}   # the last lettering's report (`px`)
        report = {}
        drawn = np.zeros((H, W), bool)   # letters already lettered on this page (+ a margin): no later piece goes there
        page_frames = None               # panels by their drawn border, found when first needed
        lettered = []                    # (unit, horizontal?, against the direction rule?, its ink, ink's corner)
        # 🤖 the lines with their own lettering (trans `look`) are drawn first; this loop leaves them alone
        own_looks, look_notes = agent_letters.letter_page(base, src_im, clean_np, lay, tr, opts, dst, fkey, drawn,
                                                          lettered, report, tlab, blab, lsrc,
                                                          (read_json(os.path.join(job, "job.json")) or {}).get("caption_look"))
        for u in lay["units"]:
            t = tr.get(u["id"]) or {}
            text = strip_tag(trans_text(t)).strip()
            if not text or keep_of(u, t, opts) or u["id"] in own_looks:
                continue
            if caps:
                text = text.upper()
            tm = np.isin(tlab, u["blocks"])
            # the line's own font when it is one of the target's, else the project's
            lk = t.get("font") if t.get("font") in T.fonts else fkey
            asked = lk
            lk = fonts.covering(text, lk, dst)   # a font without one of the line's characters: this line in one that has them
            text = fonts.cover(text, lk, dst)
            fill, outline = ink_colour(src_im, tm)
            if u["bubble"] is not None:   # the balloon's own paper decides (leftover strokes don't fool it)
                inb0 = blab == (u["bubble"] + 1)
                paper = inb0 & ~dilate(tm, max(3, int(0.004 * max(W, H))))
                if paper.sum() > 50:
                    lum = np.median(src_im[paper].astype(np.float32).mean(axis=1))
                    fill, outline = ((0, 0, 0), (255, 255, 255)) if lum >= 110 else ((255, 255, 255), (0, 0, 0))
            hollow, grey = None, False
            if u["bubble"] is None:   # outside balloons: what the new letters are drawn on = the erased page where the old letters were
                spot = clean_np[tm] if tm.sum() > 30 else clean_np[int(u["bbox"][1]):int(u["bbox"][3]), int(u["bbox"][0]):int(u["bbox"][2])].reshape(-1, 3)
                if len(spot):
                    lum = np.median(spot.astype(np.float32).mean(axis=1))
                    fill, outline = ((0, 0, 0), (255, 255, 255)) if lum >= 110 else ((255, 255, 255), (0, 0, 0))
                # the source's own style: outlined lettering keeps its fill and outline
                # colours and a thick outline; plain lettering in one clear colour on plain ground keeps its colour
                # (an added box without letters has no such style: what is there is the drawing)
                bare = bool(u.get("hand")) and not tm.any()
                hollow = None if bare else outline_style(src_im, u["bbox"])
                if hollow:
                    fill, outline = hollow
                elif not bare:
                    tint = ink_tint(src_im, clean_np, u["bbox"])
                    if tint:
                        fill = tint
                    else:
                        grey = None   # plain lettering without a clear colour: it may be grey (looked at below)
            # where letters may go besides the piece's own spot: not on another piece's text, not into another balloon
            occ = np.zeros((H, W), bool)
            for v in lay["units"]:
                if v is not u:
                    for i in v["blocks"]:
                        if i in bmap:
                            a0, b0, a1, b1 = [int(q) for q in bmap[i]["bbox"]]
                            occ[max(0, b0 - 4):b1 + 4, max(0, a0 - 4):a1 + 4] = True
            free = blab == 0
            if u["bubble"] is not None:
                free |= blab == (u["bubble"] + 1)
            free &= ~occ & ~drawn
            # text outside balloons stays inside its panel (the smallest one that holds the piece's centre): never over the
            # panel's border, into the gutter or the next panel (a narration column lettered in lines needs a wider box;
            # at a panel's edge that box slides inwards instead of crossing the border). No panel of the layout model
            # holds it: the smallest panel found by its drawn border (`frames`) that holds the piece's whole box.
            pbox = None
            if u["bubble"] is None:
                pcx, pcy = (u["bbox"][0] + u["bbox"][2]) / 2, (u["bbox"][1] + u["bbox"][3]) / 2
                holds = [p for p in page_panels(lay) if p[0] <= pcx <= p[2] and p[1] <= pcy <= p[3]]
                pm = max(3, int(0.008 * max(W, H)))
                if not holds:
                    if page_frames is None:
                        page_frames = frames(src_im)
                    ux0, uy0, ux1, uy1 = u["bbox"]
                    holds = [p for p in page_frames if p[0] - 4 <= ux0 and p[1] - 4 <= uy0 and ux1 <= p[2] + 4 and uy1 <= p[3] + 4]
                    pm = max(2, int(0.004 * max(W, H)))   # a frame is the border's inner edge already
                if holds:
                    p = min(holds, key=lambda p: (p[2] - p[0]) * (p[3] - p[1]))
                    pbox = (int(p[0]) + pm, int(p[1]) + pm, int(p[2]) - pm, int(p[3]) - pm)
                    if pbox[2] - pbox[0] > 40 and pbox[3] - pbox[1] > 40:
                        pan = np.zeros((H, W), bool)
                        pan[pbox[1]:pbox[3], pbox[0]:pbox[2]] = True
                        free &= pan
                    else:
                        pbox = None
            # direction: the line's, the project's, else auto; with auto the other direction is tried when this one fails
            direction, auto = pick_direction(u, t, opts, dst)
            L, dir_fb = letter_module(direction)
            O = None
            if auto:
                O, ofb = letter_module("h" if direction == "v" else "v")
                if ofb or O is L:
                    O = None
            wide = False
            on_ground = False   # a piece outside balloons on plain ground: its room never leaves that ground
            prefer_l, L0, O0 = False, L, None   # balloons under the project's direction rule: their direction down to the small sizes first
            # ---- hand frame (SPEC_FrameEdit §5): a line whose `trans` entry has `box` is set inside exactly that
            # rectangle (no balloon mask, no search for a better place, no keep-off-ink shrinking); direction, font, scale,
            # colour and outline as for any line; report mode "user" ----
            ubox = user_box(t, W, H)
            # ---- the source lettering as measured on the page (not for a hand frame or a sound effect): its rows, its
            # letter size (for text drawn in the picture and the `small` fault), and for a left-aligned block the edge
            # its rows start at (`ledge`: the new lines start there too; only where the lettering is in lines) ----
            ublocks = [bmap[i] for i in u["blocks"] if i in bmap]
            srows = lsz = ledge = None
            lines_only = L is letter_h and O is None and not (auto and T.direction == "vertical")
            if ubox is None and u["kind"] != "sfx" and ublocks:
                tbox = [min(b["bbox"][0] for b in ublocks), min(b["bbox"][1] for b in ublocks),
                        max(b["bbox"][2] for b in ublocks), max(b["bbox"][3] for b in ublocks)]
                srows = source_rows(src_im, clean_np, tbox)
                lsz = letter_size(ublocks, u.get("src") or text, lsrc if u.get("src") else dst, srows)
                if lines_only and not u.get("columns") and not (u["bubble"] is not None and u.get("vertical")):
                    # (in a balloon written in columns the letters beside each other are no rows: with a last column longer than
                    # the first ones they look like left-aligned lines, and the new lines were pushed to its left)
                    ledge = left_edge(srows, u["bubble"] is not None)
            if grey is None:   # small grey lettering outside balloons (the quiet lines of a drawn screen or a post) stays
                # grey; only letters clearly smaller than dialogue: big chalk or pencil lettering reads better in white
                tint = ink_grey(src_im, clean_np, u["bbox"]) if lsz and norm and lsz < 0.7 * norm else None
                grey = bool(tint)
                if tint:
                    fill = tint

            def left_of(a, ax0):   # a left-aligned piece: no room left of the edge its lines start at
                if ledge is not None:
                    a[:, :max(0, int(ledge) - int(ax0))] = False
                return a
            if ubox is not None:
                x0, y0, x1, y1 = ubox
                area = np.ones((y1 - y0, x1 - x0), bool)
                inb, stroke = None, (0 if u["bubble"] is not None else 1)
                if u["bubble"] is not None:   # a balloon line moved out of its balloon (more than USER_OUT of the frame
                    # off the balloon's mask) is lettered like a line outside balloons: with an outline (and the colour
                    # read from what it is drawn on, below), so the part over the drawing stays readable
                    bm = fill_holes(blab == (u["bubble"] + 1))[y0:y1, x0:x1]
                    if 1.0 - bm.mean() > USER_OUT:
                        stroke = 1
            elif u["bubble"] is not None:
                inb = blab == (u["bubble"] + 1)
                x0, y0, x1, y1 = [int(v) for v in u["bbox"]]
                if inb.sum() < 30:
                    inb = np.zeros((H, W), bool)
                    inb[y0:y1, x0:x1] = True
                inb = fill_holes(inb)   # holes of the model's mask where its letters were are room for the new ones
                if (inb & ~drawn).sum() >= 30:   # not over letters already lettered (a piece outside that reached in)
                    inb = inb & ~drawn
                ys, xs = np.nonzero(inb)
                x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
                pad = max(2, int(0.07 * min(x1 - x0, y1 - y0)))
                # an inner margin in every mode: clear of the ink still drawn in the balloon (outline inside the mask,
                # panel frame, art poking in) by a quarter of the normal letter size
                ink_m = max(3, int(0.25 * norm * csz)) if norm else max(3, pad // 2)
                inbc = keep_off_ink(clean_np[y0:y1, x0:x1], inb[y0:y1, x0:x1], ink_m)
                # (the pad is measured from the balloon's edge, the ink margin from the ink: not one on top of the other)
                area = (cv2.erode(inb[y0:y1, x0:x1].astype(np.uint8), np.ones((2 * pad + 1, 2 * pad + 1), np.uint8)) > 0) & inbc
                # more of the balloon (mode loose): a third of the pad and half the ink margin (the full margins had left
                # short words in small round balloons at two thirds of the size the balloon holds)
                p2 = max(1, pad // 3)
                area_l = (cv2.erode(inb[y0:y1, x0:x1].astype(np.uint8), np.ones((2 * p2 + 1, 2 * p2 + 1), np.uint8)) > 0) \
                    & keep_off_ink(clean_np[y0:y1, x0:x1], inb[y0:y1, x0:x1], max(2, ink_m // 2))
                stroke = 0
                if auto and u["kind"] != "sfx" and T.direction == "vertical":   # one rule for the project's balloons
                    direction = balloon_dir(area, inb[y0:y1, x0:x1], norm * csz if norm else max(12, 0.025 * max(W, H)),
                                            not langs.source(lsrc).vertical_text)
                    L, dir_fb = letter_module(direction)
                    O, ofb = letter_module("h" if direction == "v" else "v")
                    if ofb or O is L:
                        O = None
                    prefer_l, L0, O0 = True, L, O
                if ledge is not None:   # a left-aligned block in a paper region (a notification on a drawn screen): the
                    # place of its own rows is room too (such lines run closer to the region's edge than a balloon's
                    # margins allow: the translation had been set far smaller in the narrow middle), on the paper, 1 px
                    # clear of the ink drawn in it; and no line starts left of the block's edge
                    ownr = np.zeros(area.shape, bool)
                    oy0, oy1 = max(0, min(r[2] for r in srows["rows"]) - y0), max(0, max(r[3] for r in srows["rows"]) - y0)
                    ownr[oy0:oy1, max(0, int(ledge) - x0):max(0, max(r[1] for r in srows["rows"]) - x0)] = True
                    ownr &= (cv2.erode(inb[y0:y1, x0:x1].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) \
                        & keep_off_ink(clean_np[y0:y1, x0:x1], inb[y0:y1, x0:x1], 1)
                    # the edge is straight: where the room starts beside the block's own rows (a slanted or rounded
                    # side: its farthest-in start); no usable edge within a letter of the source's = centred as before
                    firsts = [int(np.flatnonzero(r)[0]) for r in left_of(area_l | ownr, x0)[oy0:oy1] if r.any()]
                    if firsts and max(firsts) + x0 - ledge <= max(4.0, lsz):
                        ledge = float(max(firsts) + x0)
                        area, area_l = left_of(area | ownr, x0), left_of(area_l | ownr, x0)
                    else:
                        ledge = None
            else:   # caption / text on artwork: the source text's own box, a little bigger
                bx0, by0, bx1, by1 = u["bbox"]
                gw, gh = (bx1 - bx0) * 0.12 + 4, (by1 - by0) * 0.08 + 4
                if u.get("columns"):   # a merged block of columns is already wide: its own box
                    gw, gh = 4, 4
                elif L is letter_h and by1 - by0 > 1.3 * (bx1 - bx0):
                    # source written in a tall narrow column, lettered horizontally: the box gets wider
                    # (about as wide as the column is tall, at most 45 % of the page), keeping clear of other text. Vertical
                    # lettering keeps the column's own box.
                    want = min(max(bx1 - bx0, (by1 - by0) * 0.9), 0.45 * W)
                    if want > (bx1 - bx0) * 1.3:
                        gw, wide = (want - (bx1 - bx0)) / 2, True
                x0, y0 = int(max(0, bx0 - gw)), int(max(0, by0 - gh))
                x1, y1 = int(min(W, bx1 + gw)), int(min(H, by1 + gh))
                if pbox:   # slide the box back into the panel, then never smaller than the piece's own spot
                    d = x1 - pbox[2]
                    if d > 0:
                        x0, x1 = x0 - d, x1 - d
                    d = pbox[0] - x0
                    if d > 0:
                        x0, x1 = x0 + d, min(x1 + d, pbox[2])
                    y0, y1 = max(y0, pbox[1]), min(y1, pbox[3])
                    x0, y0 = int(max(0, min(x0, bx0))), int(max(0, min(y0, by0)))
                    x1, y1 = int(min(W, max(x1, bx1))), int(min(H, max(y1, by1)))
                if wide:
                    ledge = None
                # its own spot always (where the source lettering was, even past a panel's edge: a shout breaking out of
                # its panel), but not over letters already lettered
                ownm = np.zeros((H, W), bool)
                ownm[max(0, int(by0)):int(by1), max(0, int(bx0)):int(bx1)] = True
                ownm &= ~drawn

                def edge_box(a0, a1):   # a left-aligned piece: its box starts at the edge its lines start at and gets
                    # on its right what it loses on its left (inside the panel)
                    e = int(ledge)
                    if a0 < e < bx1 - 4:
                        a0, a1 = e, int(max(a1, min(pbox[2] if pbox else W, a1 + (e - a0))))
                    return a0, a1

                def spot_room(a0, b0, a1, b1):   # the piece's room in a box: free; past its own spot only onto the same
                    # ground (titles and asides grown over faces, heads and props): not onto art, a box's border or
                    # another colour; its own spot always. -> (room, plain ground with art near?)
                    a, near = free[b0:b1, a0:a1].copy(), None
                    if not wide:   # (a tall column lettered in lines needs the room beside it)
                        near = art_near(clean_np[b0:b1, a0:a1], ownm[b0:b1, a0:a1], max(2, int(0.15 * (norm or 20) * csz)))
                        a &= ~near
                    a |= ownm[b0:b1, a0:a1]
                    if ledge is not None:   # left-aligned: only what is free from the edge on
                        a = from_edge(a, int(ledge) - a0)
                    return a, bool(near is not None and near.any())
                if ledge is not None:
                    x0, x1 = edge_box(x0, x1)
                area, on_ground = spot_room(x0, y0, x1, y1)   # on_ground: more room only on that ground (same_ground)
                stroke = 1
            bw, bh = x1 - x0, y1 - y0
            usrc = u.get("src")
            ssz = source_size([bmap[i] for i in u["blocks"] if i in bmap], usrc or text, lsrc if usrc else dst)
            mode, target = "per-piece", None
            # the line's letter size: x the automatic size; the sizes the fitting starts from and falls back
            # to are scaled, so bigger letters still stay inside (they grow as far as the room allows)
            sc = min(2.0, max(0.6, float(t.get("scale") or 1.0)))

            htext = text.translate(_HALF) if T.wrap == "cjk" else text   # a Japanese line lettered horizontally: 12 and OK
                                                                          # half-width (full-width forms are for columns)

            def F(mod, a, top_size, phases=None, rows=None):
                return mod.fit(htext if mod is letter_h else text, a, lk, dst, top_size, phases=phases, rows=rows)

            def FO(mod, a, top_size, phases=None):   # the other direction as a way out: never columns a letterer would
                r = F(mod, a, top_size, phases)        # not set (poor_columns: split words, columns of a few letters)
                return None if poor_columns(r) else r

            def around(ex, ey, ground=True):   # a bigger box around the current one, minus other text; outside balloons only onto
                # the same ground as the piece's own spot (a title on a drawn booklet stays on the booklet: smaller
                # letters rather than letters over its edge and the art around)
                nx0, ny0, nx1, ny1 = max(0, x0 - ex), max(0, y0 - ey), min(W, x1 + ex), min(H, y1 + ey)
                a = free[ny0:ny1, nx0:nx1].copy()
                if ground and u["bubble"] is None and ubox is None and not wide:
                    a = same_ground(clean_np[ny0:ny1, nx0:nx1], ownm[ny0:ny1, nx0:nx1], a,
                                    max(2, int(0.15 * (norm or 20) * csz)))
                a[y0 - ny0:y1 - ny0, x0 - nx0:x1 - nx0] |= area
                return (nx0, ny0, nx1, ny1), left_of(a, nx0)

            def panel_room():   # text outside balloons in a panel, too long for its box: the panel's free room in the
                # rows around the piece (its height again above and below), then more rows; never farther from the
                # piece than its own size or 5 normal letters (a panel row taken as one wide panel had put a shout at
                # the far side of the next panel)
                if not pbox:
                    return []
                ux0, uy0, ux1, uy1 = u["bbox"]
                g = int(max(ux1 - ux0, uy1 - uy0, 5 * (norm or 20) * csz))
                wx0, wx1 = max(pbox[0], int(ux0 - g)), min(pbox[2], int(ux1 + g))
                ph = uy1 - uy0
                ry0, ry1 = max(pbox[1], int(uy0 - ph)), min(pbox[3], int(uy1 + ph))
                wy0, wy1 = max(pbox[1], int(uy0 - g)), min(pbox[3], int(uy1 + g))
                if wx1 - wx0 < 12 or ry1 - ry0 < 12:
                    return []
                return [((wx0, ry0, wx1, ry1), left_of(free[ry0:ry1, wx0:wx1].copy(), wx0)),
                        ((wx0, wy0, wx1, wy1), left_of(free[wy0:wy1, wx0:wx1].copy(), wx0))]
            ufault = []
            if ubox is not None:   # ---- hand frame: the automatic size plan, lowered until the text fits the rectangle ----
                if u["kind"] == "sfx" or not norm:
                    target, floor = max(12, min(int(ssz * (1.1 if u["kind"] == "sfx" else 1.05)), 110)), 9
                else:
                    target, floor = size_plan(ssz, norm, min(int(0.05 * max(W, H)), 110),
                                              langs.text_em(usrc or text, lsrc if usrc else dst))
                target = max(9, int(round(target * csz * sc)))
                floor = max(9, min(target, int(round(floor * csz * min(sc, 1.0)))))
                low = min(floor, readable_floor(dst, W, H))
                mode = "user"
                fit, px = None, user_px(t)
                if px:   # ---- the size to keep (a moved line): at `px`, in the direction and the number of lines of the
                    # last lettering when that was at `px` too; while it does not fit, the rectangle grows about its
                    # centre (the area of letters set in a balloon's shape is a little tight for the same letters
                    # in a rectangle); only then the size plan below, which lowers the size ----
                    was = last.get(str(u["id"])) or {}
                    was = was if was.get("size") == px else {}
                    mods = [L] + ([O] if O is not None else [])
                    if O is not None and was.get("dir") in ("h", "v") and (was["dir"] == "h") != (L is letter_h):
                        mods = mods[::-1]
                    # whole words first, through the growth of the frame; a hyphen break is the second pass below, so a
                    # line that fits whole in a frame grown by a few per cent keeps its words (the break must not
                    # win over a whole word that only needed growth)
                    for hy in ((False, True) if T.wrap != "cjk" else (False,)):
                        for step in range(int(round(PX_GROW / 0.04)) + 2):
                            gb = grown(ubox, min(PX_GROW, 0.04 * step), W, H)
                            ga = np.ones((gb[3] - gb[1], gb[2] - gb[0]), bool)
                            for M in mods:
                                if hy:
                                    if M is not letter_h:
                                        continue
                                    # a line that only fits with a hyphen break (likelier in German) keeps its size this
                                    # way before the size plan lowers it: the same last step the size plan below uses.
                                    # This is a hand frame (a move), never text drawn in the picture.
                                    fit = letter_h.fit(htext, ga, lk, dst, px, phases=((False, px),), hyph=True,
                                                       rows=was.get("lines"))
                                else:
                                    fit = F(M, ga, px, ((False, px),), was.get("lines"))
                                if fit:
                                    break
                            if fit:
                                L, area, ubox = M, ga, gb
                                x0, y0, x1, y1 = gb
                                bw, bh = x1 - x0, y1 - y0
                                break
                        if fit:
                            break
                if not fit:
                    fit = F(L, area, target, ((False, low),))
                if not fit and O is not None:   # auto direction: the other one in the same rectangle
                    fit = F(O, area, target, ((False, low),))
                    if fit:
                        L = O
                if not fit:   # smaller than readable, still inside
                    fit = F(L, area, low, ((False, 9),))
                if not fit:   # at the smallest size and still too long: words reach past the rectangle
                    fit, ufault = F(L, area, 9, ((True, 9),)), ["over"]
                elif fit["size"] < low:
                    ufault = ["below"]
            elif u["kind"] == "sfx" or not norm:   # sound effects (and projects with too few balloons): sized on their own
                max_size = max(12, min(int(ssz * 1.05), int(0.05 * max(W, H)), int(bh * 0.45), 72))
                if u["kind"] == "sfx":
                    max_size = max(12, min(int(ssz * 1.1), int(bh * 0.6), int(bw * 0.9), 110))
                max_size = max(9, int(round(max_size * csz * sc)))
                fit = F(L, area, max_size)
                if not fit and O is not None:
                    fit = F(O, area, max_size)
                    if fit:
                        L = O
                if not fit:   # in a panel: more of the panel before a word may reach past its border
                    for pb, pa in panel_room():
                        fit = F(L, pa, max_size)
                        if fit:
                            (x0, y0, x1, y1), area = pb, pa
                            break
                if not fit:
                    fit = F(L, area, max_size, ((True, 9),))
            else:
                # project-wide size: aim for the project's normal size; words are never broken,
                # so to fit: a little smaller (down to the floor), then more of the balloon, then a little past its
                # edge (with an outline); only if all of that fails, smaller than the floor
                target, floor = size_plan(ssz, norm, min(int(0.05 * max(W, H)), 110),
                                          langs.text_em(usrc or text, lsrc if usrc else dst))
                if u["bubble"] is None and target > norm and usrc and all(ord(c) < 0x2E80 for c in usrc):
                    # outside balloons, bigger than dialogue, a source in Latin letters (one blob each): not much bigger
                    # than the source's own letters (a block's box measures big when several signs or headlines were
                    # taken as one piece: one headline had been lettered at twice its source size over three props)
                    lh = letter_height(src_im, u["bbox"])
                    if lh:
                        target = max(int(round(norm)), min(target, int(round(LETTER_CAP * lh))))
                        floor = min(floor, target)
                if csz != 1.0:   # the project's letter size: x the automatic target and floor
                    target = max(9, int(round(target * csz)))
                    floor = max(9, min(target, int(round(floor * csz))))
                normc = norm * csz
                floor0, area0 = floor, area

                def plan(tg, fl):   # the sizes to start from, with the line's own scale: -> [(top, lowest)], target, floor
                    # bigger: as big as fits inside (the box, then more of it), but never smaller than auto; if not even
                    # auto fits, the auto way below (a test with 200 % on a long line had spilled far over its balloon
                    # when the floor sizes were scaled up too). Smaller: every size scaled (smaller always fits).
                    out = []
                    if sc > 1.0:
                        out.append((max(tg + 1, int(round(tg * sc))), tg))
                    elif sc < 1.0:
                        tg, fl = max(9, int(round(tg * sc))), max(9, int(round(fl * sc)))
                        fl = min(fl, tg)
                    return out + [(tg, fl)], tg, fl
                tries, target, floor = plan(target, floor)

                def first(within=None):   # at the planned sizes -> (fit, its room, mode); `within` = a mask to stay in
                    # outside balloons the box is a little bigger than the source text's own (room for a longer line), but
                    # lettering that fits its own spot at the full size stays there: a block of narration keeps its place
                    # and its line lengths instead of spreading over the art next to it (and past a panel border)
                    own, box = None, (area if within is None else area & within)
                    if u["bubble"] is None and not wide and not u.get("columns"):
                        own = ownm[y0:y1, x0:x1].copy() if within is None else ownm[y0:y1, x0:x1] & within
                    for top_size, low in tries:
                        f1 = F(L, own, top_size, ((False, top_size),)) if own is not None else None
                        if f1:
                            return f1, own, "fit"
                        f1 = F(L, box, top_size, ((False, low),))
                        if f1:
                            return f1, box, "fit"
                        if u["bubble"] is not None:   # more of the balloon: a thinner margin (outside balloons the box
                            # grows only after smaller letters: shrinking rather than spreading over the art)
                            f1 = F(L, area_l, top_size, ((False, low),))
                            if f1:
                                return f1, area_l, "loose"
                    return None, area, "fit"
                # ---- text that is part of the drawn picture (a phone screen, a post, a camera's mode names, a sign):
                # outside balloons, its letters clearly smaller than the project's dialogue (as measured: `lsz`), and
                # the lifted size does not fit its own box. It keeps about the source's letter size (x 1.05, never under
                # the readable size; not x the project's size option: the drawn field rules) instead of the sizes in
                # between, which had spread it over the drawn interface and its neighbours. A whisper or an aside
                # whose lifted size fits its box keeps the lift. For tilted lettering "its own box" is the room the
                # lettering took, turned level (level_size) with the box's margins, in the middle of the box: the
                # slanted box of a phone's line is so big that the lifted size fitted it, at twice the source's size. ----
                drawn_size = max(readable_floor(dst, W), int(round((lsz or 0) * 1.05)))
                picture = bool(u["bubble"] is None and lsz and lsz < 0.7 * norm and not wide and not u.get("columns")
                               and sum(c not in PUNCT for c in (usrc or text)) >= 2 and drawn_size < floor)
                lvl, tight = (level_size(ublocks, srows) if picture else None), None
                if lvl:
                    cx, cy = (bx0 + bx1) / 2 - x0, (by0 + by1) / 2 - y0
                    hw, hh = lvl[0] * 0.62 + 4, lvl[1] * 0.58 + 4
                    tight = np.zeros(area.shape, bool)
                    tight[max(0, int(cy - hh)):max(0, int(cy + hh) + 1), max(0, int(cx - hw)):max(0, int(cx + hw) + 1)] = True
                fit, area, mode = first(tight)
                if not fit and picture:
                    tries, target, floor = plan(drawn_size, drawn_size)
                    starts = [s[0] for s in srows["spans"]] if srows else [0.0]
                    if (ledge is None and lines_only and not lvl and (not srows or abs(srows["deg"]) <= TILTED)
                            and max(starts) - min(starts) <= edge_tol(lsz)
                            and (list_start(u, lay["units"], edge_tol(lsz)) or field_start(clean_np, u["bbox"], lsz))):
                        # a row (or rows starting at one x) that is a line of a left-aligned list or starts a drawn
                        # field: it starts where the source started (the lines under a post had each been centred on
                        # its own box; left_edge needs ragged rows and so misses one row and two rows of like length).
                        # Level lettering only: a tilted line's box holds art in its corners, no edge to start from
                        ledge = float(min(r[0] for r in srows["rows"]) if srows else u["bbox"][0])
                        x0, x1 = edge_box(x0, x1)
                        area, on_ground = spot_room(x0, y0, x1, y1)
                    floor0, area0 = drawn_size, area
                    fit, area, mode = first()
                    if not fit and ledge is not None and plain_spot(clean_np[y0:y1, x0:x1], ownm[y0:y1, x0:x1]):
                        # a left-aligned line longer than its source: on to the right at the same size, as far as its
                        # own ground is free (never onto art or other text), before smaller letters or a broken word
                        for grow in (1.5, 2.2, 3.0):
                            nx1 = int(min(pbox[2] if pbox else W, x0 + (x1 - x0) * grow))
                            if nx1 <= x1:
                                break
                            room = same_ground(clean_np[y0:y1, x0:nx1], ownm[y0:y1, x0:nx1], free[y0:y1, x0:nx1].copy(),
                                               max(2, int(0.15 * (norm or 20) * csz)))
                            room[:, :x1 - x0] &= area0 | ownm[y0:y1, x0:x1]
                            room = from_edge(room, int(ledge) - x0)
                            fit = F(L, room, tries[0][0], ((False, floor),))
                            if fit:
                                x1, area, mode = nx1, room, "loose"
                                break
                    bw = x1 - x0

                def other_dir():   # auto direction: the other one inside the balloon / box at the normal sizes
                    for top_size, low in tries:
                        ofit, oarea, omode = FO(O, area0, top_size, ((False, low),)), area0, "fit"
                        if not ofit and u["bubble"] is not None:
                            oarea = area_l
                            ofit, omode = FO(O, oarea, top_size, ((False, low),)), "loose"
                        if ofit:
                            return ofit, oarea, omode
                    return None, None, None
                if not fit and O is not None and not prefer_l:
                    # the other direction comes before smaller letters or letters past the edge (a round western balloon is
                    # often too low for columns but takes the same text in lines)
                    ofit, oarea, omode = other_dir()
                    if ofit:
                        L, O, fit, area, mode = O, None, ofit, oarea, omode
                small = max(9 if sc < 1 else 12, int(round(normc * T.small_factor * min(sc, 1.0))))
                # a drawn box no balloon was found for (paper_box): often as narrow as its one or two columns, so the longest word
                # alone sets the size. Its letters go straight to the last step, where a word is broken when that keeps them clearly bigger
                taken = u["bubble"] is not None and L is letter_h and T.wrap != "cjk" \
                    and bool(((lay.get("bubbles") or [])[u["bubble"]:u["bubble"] + 1] or [{}])[0].get("taken"))
                if (not fit and L is letter_h and T.wrap != "cjk" and u["bubble"] is not None and (x1 - x0) < 0.6 * (y1 - y0)
                        and letter_h.stack_lines(text)):
                    # a short word in a tall narrow balloon: stacked one letter per line, down to
                    # STACK_FACTOR (a sound word in a small oval: a letterer sets it smaller), before letters past the edge
                    fit = letter_h.fit(text, area, lk, dst, tries[0][0], stack=True,
                                       phases=((False, max(12, int(round(normc * STACK_FACTOR)))),))
                    if fit:
                        mode = "stack"
                if not fit:   # whole words a little smaller still, inside (down to 70 % of normal; the target language's
                    # small_factor): rather than past the edge
                    if small < floor and not taken:
                        fit = F(L, area, floor - 1, ((False, small),))
                        if u["bubble"] is not None:   # more of the balloon when that keeps the letters bigger
                            fl = F(L, area_l, floor - 1, ((False, small),))
                            if fl and (not fit or fl["size"] > fit["size"]):
                                fit, area = fl, area_l
                        if fit:
                            mode = "small"
                    if not fit and O is not None and prefer_l:   # a balloon under the project's rule: the other
                        ofit, oarea, omode = other_dir()             # direction only now, at the normal sizes
                        if ofit:
                            L, O, fit, area, mode = O, None, ofit, oarea, omode
                    if not fit and O is not None and small < floor:   # the other one at the small sizes, still inside
                        fit = FO(O, area0, floor - 1, ((False, small),))
                        if fit:
                            L, O, area, mode = O, None, area0, "small"
                # smaller still, down to the smallest size readable for the script at this page size (
                # rather than past the balloon's outline / over the art), in a balloon also on all of its own paper
                tiny = max(9, int(round(readable_floor(dst, W) * min(sc, 1.0))))
                if not fit:
                    rooms = [(area, max(tiny, floor if taken else min(small, floor) - 1), 1.0)]
                    if u["bubble"] is not None:   # more of the balloon, then its whole paper: no pad, 1 px clear of the
                        # ink drawn in it; the room that keeps the letters biggest (the tighter one on a tie; the whole
                        # paper, letters close to the outline, only for letters OTHER_GAIN bigger)
                        paper_all = (cv2.erode(inb[y0:y1, x0:x1].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) \
                            & keep_off_ink(clean_np[y0:y1, x0:x1], inb[y0:y1, x0:x1], 1)
                        paper_all = left_of(paper_all, x0)
                        rooms += [(area_l, max(tiny, floor), 1.0), (paper_all, max(tiny, floor), OTHER_GAIN)]
                    best = None   # (fit, module, room); auto direction: the other one only when its letters are clearly
                    for M in (L, O) if O is not None else (L,):   # bigger (OTHER_GAIN), else the project's direction
                        bm = cut = None   # (cut: a drawn box's best with a broken word, over all its rooms)
                        for rm, top, more in rooms:
                            f4 = (F if M is L else FO)(M, rm, top, ((False, tiny),))
                            if M is letter_h and T.wrap != "cjk" and not picture:   # a long word broken with a hyphen,
                                # as a letterer does, when that keeps the letters clearly bigger (HYPH_GAIN; else smaller
                                # and whole); never in text drawn in the picture (a hyphen in a phone's message)
                                hfit = letter_h.fit(text, rm, lk, dst, floor, phases=((False, tiny),), hyph="box" if taken else True)
                                if hfit and taken:
                                    if cut is None or hfit["size"] > max(more * cut[0]["size"], cut[0]["size"]):
                                        cut = (hfit, rm)
                                elif hfit and (not f4 or hfit["size"] >= HYPH_GAIN * f4["size"]):
                                    f4 = hfit
                            if f4 and (bm is None or f4["size"] > max(more * bm[0]["size"], bm[0]["size"])):
                                bm = (f4, rm)
                        if cut and (bm is None or cut[0]["size"] >= (BOX_GAIN if bm[0]["size"] >= small else HYPH_GAIN) * bm[0]["size"]):
                            bm = cut
                        if bm and (best is None or bm[0]["size"] > OTHER_GAIN * best[0]["size"]):
                            best = (bm[0], M, bm[1])
                    if best:
                        fit, M, area = best
                        if M is not L:
                            L, O = M, None
                        mode = "small" if fit["size"] < floor else "fit"
                if not fit and u["bubble"] is None:   # outside balloons, only now: a little more room around the box
                    box2, area2 = around(int(bw * 0.1) + 2, int(bh * 0.1) + 2)
                    fit = F(L, area2, floor, ((False, tiny),))
                    if fit:
                        (x0, y0, x1, y1), area, mode = box2, area2, "loose"
                if not fit and u["bubble"] is not None:   # in a balloon, before letters past its outline: up to two px
                    # under the readable size, inside, in either direction (whole Japanese lines had left small balloons
                    # of a scan whose own lettering is about that size)
                    low2 = max(9, tiny - 2)
                    for M in (L, O) if O is not None else (L,):
                        for rm in (area_l, paper_all):
                            f5 = (F if M is L else FO)(M, rm, tiny, ((False, low2),))
                            if f5 and (not fit or f5["size"] > fit["size"]):
                                fit, area, L5 = f5, rm, M
                    if fit:
                        if L5 is not L:
                            L, O = L5, None
                        mode = "below"
                if not fit:   # a little past the balloon's edge, at the floor size, with an outline so it stays readable
                    def past(ground):
                        out = []
                        for M in (L, O) if O is not None else (L,):   # auto direction: both, the one with less ink outside wins
                            FM = F if M is L else FO
                            box3, area3 = around(int(bw * 0.14) + 2, int(bh * 0.12) + 2, ground)
                            f3 = FM(M, area3, floor, ((False, max(tiny, min(floor, small))),))
                            if not f3:   # a tiny balloon with a long translation: more room around it, down to the readable floor
                                box3, area3 = around(int(bw * 0.35) + 4, int(bh * 0.3) + 4, ground)
                                f3 = FM(M, area3, floor, ((False, tiny),))
                            if f3:
                                out.append((M, f3, box3, area3))
                        return out
                    cands = past(True)
                    if not cands and on_ground:   # outside balloons on plain ground: smaller on that ground first …
                        box3, area3 = around(int(bw * 0.35) + 4, int(bh * 0.3) + 4)
                        fit = F(L, area3, floor, ((False, 9),))
                        if fit:
                            (x0, y0, x1, y1), area, mode = box3, area3, "below"
                        else:   # … and only when not even that holds the line, past it onto the art (outlined)
                            cands, on_ground = past(False), False
                    if len(cands) > 1 and u["bubble"] is not None:
                        def outside(c):
                            tmp = Image.new("RGB", (W, H), (0, 0, 0))
                            c[0].draw(ImageDraw.Draw(tmp), c[1], c[2][0], c[2][1], lk, dst, (255, 255, 255), (255, 255, 255), 0)
                            return int((np.asarray(tmp)[..., 0] > 0)[~inb].sum())
                        cands.sort(key=outside)
                    if cands:
                        if cands[0][0] is not L:
                            L, O = cands[0][0], None
                        fit, (x0, y0, x1, y1), area, stroke, mode = cands[0][1], cands[0][2], cands[0][3], 1, "over"
                        if on_ground:   # more of its own ground (same_ground), not over the art: no fault
                            mode = "loose"
                if not fit:   # last resort: smaller than the floor, inside the balloon; a word longer than any line stays
                    fit = F(L, area, floor, ((False, 9),))             # whole and reaches past …
                    for pb, pa in panel_room() if not fit else []:   # … but in a panel first more of the panel: never
                        fit = F(L, pa, floor, ((False, 9),))           # over its border
                        if fit:
                            (x0, y0, x1, y1), area = pb, pa
                            break
                    if not fit:
                        fit = F(L, area, floor, ((True, 9),))
                    mode = "below"
                if mode == "below" and O is not None:   # auto direction: the other one, if it fits at the floor
                    ofit = FO(O, area0, floor0, ((False, floor0),))
                    if ofit:
                        L, fit, mode, area = O, ofit, "fit", area0
                if prefer_l and L is L0 and O0 is not None and fit and mode in ("fit", "loose", "small"):
                    # the balloon's direction (balloon_dir) is the rule, but not at any price (a wide balloon took three
                    # columns of letters less than half the size lines would get): the other direction when it fits
                    # inside clearly bigger (DIR_RATIO); mixed_dir
                    hf = F(O0, area0, tries[0][0], ((False, tiny),))
                    if DIR_LOG is not None:
                        DIR_LOG.append((page, u["id"], fit["size"], hf["size"] if hf else None, x1 - x0, y1 - y0))
                    # columns that break words or hold only a few letters each (poor_columns): lines, unless those come
                    # out much smaller; never poor columns instead of lines
                    if hf and ((fit["size"] < DIR_RATIO * hf["size"] and not poor_columns(hf))
                               or (poor_columns(fit) and hf["size"] >= DIR_RATIO * fit["size"])):
                        L, fit, area, mode = O0, hf, area0, ("small" if hf["size"] < floor else "fit")
                bw, bh = x1 - x0, y1 - y0
            if not fit:   # nothing fitted: the whole box as one
                # rectangle, then a box twice as big (inside the page), words reaching past their line if they must;
                # always inside the page and named in the report
                x0, y0, x1, y1 = int(x0), int(y0), max(int(x1), int(x0) + 12), max(int(y1), int(y0) + 12)
                cx, cy, hw, hh = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
                for grow in (1.0, 2.0):
                    bx0, by0 = int(max(0, cx - hw * grow)), int(max(0, cy - hh * grow))
                    bx1, by1 = int(min(W, max(bx0 + 12, cx + hw * grow))), int(min(H, max(by0 + 12, cy + hh * grow)))
                    rect = np.ones((by1 - by0, bx1 - bx0), bool)
                    for M in (L, letter_h):
                        fit = F(M, rect, max(readable_floor(dst, W) + 6, target or 0), ((False, 9), (True, 9)))
                        if fit:
                            L, (x0, y0, x1, y1), area = M, (bx0, by0, bx1, by1), rect
                            break
                    if fit:
                        break
                if not fit:
                    L, fit = letter_h, letter_h.fallback(text, x1 - x0, y1 - y0)
                if ubox is None:
                    mode = "none"
                ufault = sorted(set(ufault) | {"over"})
                stroke, ledge = 1, None
            narration = (u.get("columns") or 0) >= 3   # a merged block of columns (synopsis, narration): left-aligned lines
            if ledge is not None and L is letter_h and fit.get("rights") and not fit.get("stack") and not narration:
                anchor_left(fit, lk, dst)   # a left-aligned source block: the lines start at its edge
            size = fit["size"]
            # the colour must be readable on what it is drawn on (white letters on a white caption box, the
            # paper sampled at the slanted box's corners; dark letters on a dark patch): the erased page under
            # the letters decides, unless the source's own outlined style is kept
            ground = ground_under(L, fit, x0, y0, lk, dst, clean_np)
            fill, outline, busy = readable(fill, outline, ground, hollow, grey)
            sw = max(1, size // 12) if stroke else 0
            if mode == "over" or wide or busy:   # letters past the balloon / over artwork / on mixed ground: a thicker outline
                sw = max(2, size // 8)
            if u["kind"] == "sfx":
                sw = max(2, size // 7)
            if hollow:   # outlined lettering: an outline about as thick as the source's
                sw = max(sw, 2, size // 6)
            # what is lettered now (+ a margin) is taken: later pieces keep clear of it (two pieces
            # outside balloons had grown into the same gap and were lettered over each other). The letters = what the
            # drawing changed around the box (letters may reach a little past it).
            gp = 2 * size + sw
            rx0, ry0, rx1, ry1 = max(0, x0 - gp), max(0, y0 - gp), min(W, x1 + gp), min(H, y1 + gp)
            was = np.asarray(base.crop((rx0, ry0, rx1, ry1))).copy() if rx1 > rx0 and ry1 > ry0 else None
            L.draw(draw, fit, x0, y0, lk, dst, fill, outline, sw, align="left" if narration else "center")
            ink, seen = None, None
            if was is not None:
                now = np.asarray(base.crop((rx0, ry0, rx1, ry1))).astype(np.int32)
                ink = (now != was).any(axis=2)
                seen = np.abs(now - was).sum(axis=2) > 60   # changed enough to be seen
                if ink.any():
                    drawn[ry0:ry1, rx0:rx1] |= dilate(ink, max(2, size // 4))
            faults = piece_faults(u, mode, ink, (rx0, ry0, rx1, ry1), inb if u["bubble"] is not None else None, clean_np,
                                  bmap, lsrc, ssz, size, lsz) + ufault
            faults += [f for f in picture_faults(seen, (rx0, ry0, rx1, ry1), clean_np, size, text, dst, W,
                                                 ownm if u["bubble"] is None and ubox is None else None) if f not in faults]
            lettered.append((u, L is letter_h, prefer_l and L is not L0, ink, (rx0, ry0)))
            report.setdefault(u["id"], {"size": size, "lines": len(fit["lines"]), "mode": mode, "dir": fit.get("dir", "h"),
                                        **({"target": target} if target else {}),
                                        **({"scale": sc} if sc != 1.0 else {}),
                                        **({"font": lk} if lk != fkey else {}),
                                        **({"font_fallback": True} if lk != asked else {}),   # `asked` lacks a character
                                        **({"wide": True} if wide else {}),
                                        **({"dir_fallback": True} if dir_fb and L is letter_h else {}),
                                        **({"overflow": True} if mode == "below" or "over" in ufault else {}),   # too long
                                        **({"faults": faults} if faults else {})})   # (in the page's line list)
            # every line: the rectangle its letters were set in (SPEC_FrameEdit §4; a hand frame: exactly that frame)
            report[u["id"]]["area"] = list(ubox) if ubox is not None else area_rect(ink, rx0, ry0, size, (x0, y0, x1, y1), W, H)
        agent_letters.finish_page(report, look_notes, lay, src_im, clean_np, tlab, own_looks)   # 🤖 notes + source facts
        page_faults(lettered, blab, lay["blocks"], report, T.direction == "vertical")
        same = left_holds(left_before(job, page, answer_of), np.asarray(base), clean_np, src_im, lettered, own_looks, tr, lsrc)
        save_lettered(base, job, page, src_im)
        write_json(os.path.join(job, "out", page + "_fit.json"), report)
        write_json(os.path.join(job, "out", page + "_facts.json"),   # 🤖 every line's source facts (lettered or not)
                   agent_letters.page_facts(report, lay, src_im, clean_np, tlab, tr, opts))
        # MissedText §A: what the finished page still holds in the source's script, after the page is on disk; the answer
        # from before when only the lettering changed and it still holds (💾 Apply, ↶ ↷, 🔍: no model loaded then).
        check_left(job, page, lay, tr, opts, base, answer_of, same)
    emit(done="typeset", pages=len(pages))


def serve(job, stream=None):
    """`typeset <project> -`: the pages to letter come on stdin, one name a line, while the translation runs (jobs.
    _Letterer on a card that is not exclusive); each is lettered as it comes, so the process starts once a project: its
    imports and first loads (the leftover check's layout model, kept by _layout_finder; manga-ocr's files, read again
    per page from the disk cache in about 0.1 s) are paid once, not once per batch (hosted: about 9.5 s each time).
    A page lettered is said ({"lettered": page}, after its picture and records are written); a page that fails is said
    ({"failed": page}) and the next one goes on: the app's 🔤 stage at the end letters every page left without its
    picture. A name that is not a page of the project letters nothing. End of input: done."""
    import sys
    import traceback

    stream = sys.stdin if stream is None else stream
    n = 0
    while True:
        line = stream.readline()
        if not line:
            break
        name = line.strip()
        if not name:
            continue
        try:
            typeset(job, [name])
            n += 1
            emit(lettered=name)   # the page is written: jobs._LetterProc (side by side) asks the next one after this
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            emit(failed=name, why=type(e).__name__)   # (the kind only: a message may quote a line of the page)
    emit(served="typeset", pages=n)
