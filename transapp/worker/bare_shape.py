# SPDX-License-Identifier: AGPL-3.0-only
"""Balloons without a drawn outline: an even area (white, as a rule) laid straight on the picture. Nothing closes them where they touch
something of the same colour: the gap between two panels, the page's margin, the next balloon, a bridge to it. So the page took their words for
words on the drawing: the eraser painted a new picture over the balloon, and the new words got any size and place.

  walls(im, tint)       the straight edges of the panels, and how far each goes on across what lies over it
  shape(im, box, ...)   the balloon's own shape round the words' box, or None: this is no such balloon
  take(lay, ...)        the page with these balloons in its layout, its balloon map and its letter mask
"""
import re

import numpy as np

from .. import art_text
from .see_through import _ball, _grown, _tint

OFF = 12, 36        # this near (sum over R, G, B) to the paper's colour is paper: on a clean picture, on a noisy one
CLEAR = 30          # a clear edge: the drawing right behind it is this far (sum over R, G, B) off the paper's colour, a soft shade is not
WALL = 60           # a panel's edge runs straight for at least this many px …
WALL_SHARE = 0.04   # … and this share of the page's shorter side
LONG = 2.5          # … and this many times as long where the words stand on its paper side: a balloon's own edge is no such line
SURE = 6            # … so long a line is a panel's edge; a shorter one only where the drawing beside it ends with it: a balloon's own flat rim bends away
CORNER = 12         # two edges whose ends are this near (px) make a corner
NECK = 0.55         # a bridge, a tail or a gap between panels is thinner than twice this many letter heights …
THIN = 0.35         # … or than this share of the balloon
SHARED = 0.45       # at most this share of the rim is where the next words' place begins
FILLS = 0.16        # the words' own room is at least this share of the balloon …
KNOWN = 0.9, 0.1    # … or, with this share of the rim a clear edge, a panel's or the page's end, the second share …
ROOMY = 0.9, 0.025  # … or, with this share of it a clear edge and nothing biting into the balloon (SOLID), the second share …
UNEVEN = 0.25       # … but in a shape with dents or arms at least this share
EDGE = 0.25         # at least this share of the rim is a clear edge against the drawing (the rest: where a panel or the page ends) …
OPEN = 0.25, 0.12   # … and at most this share is open (the paper goes on there): on clean paper, on one with a grain like grass, in step between
GAP = 0.25          # words with this share of the rim along the outside of panels stand between the panels
LINED = 0.8         # a dark line along more of the rim is a drawn outline: the other ways find those (detect, paper_box)
ROOM = 0.6, 0.58    # a rim nearer to the letters than this (of their height), and as evenly near or as jagged as they are (SOLID), is their own white edge
LEFT = 0.25         # this share of the paper in the words' box lies past the shape: it is a part of the balloon only
STRAY = 0.03        # at most this share of the balloon is drawn on, letters aside
SOLID = 0.83, 0.93  # the balloon fills this share of its hull, one that is roomy or not white the second share: a face has eyes and a mouth
WHITE = 75          # this near (sum over R, G, B) to white is white
STROKE = 0.3, 0.22  # a letter's strokes are thinner than twice this share of its height: in the words' box (a poor scan fills its loops), beside it
AS_DARK = 0.6, 0.85 # … and it goes this near to as far off the paper's colour as they do, one on a panel's edge the second share
FILLED = 0.4        # lines that take less of a text's box than this (of its height) are not all it has: the box just begins in them
NOTCH = 0.3         # a dark notch in the shape up to twice this wide (of the letters' height) is a letter's stroke
OTHER = 0.5, 4      # two texts that share less than this of the shorter one's letters, and it has so many, are no one text read twice
ROWS = 0.8, 0.7, 1.2   # two pieces are rows of one text: at most this many rows of letters apart, this share of the narrower one under the other, strokes up to so many times as thick (real pages: 1.1; a shout: 1.3)

CRIED = re.compile("[?!\uff1f\uff01]")
ENDED = re.compile("[.!?:;\u2026\u3002\uff0e\uff01\uff1f\uff1a\"\u201d\u00bb\u300d\u300f)\uff09~\u301c]\\s*$")   # (a text that ends like this is none that breaks off)
OWN_ROW = re.compile("\\s*(?:([-\u2013\u2014\u2022\u00b7\u30fb*\u25cf\u25cb\u25a0\u25a1])(?!\\1)|\\(?\\d{1,3}[.)\uff0e\uff09\u3001](?!\\d)|[\u2460-\u2473]|[^\\W\\d][^\\s:\uff1a]*(?: [^\\s:\uff1a]+)?\\s?[:\uff1a](?!\\d)\\s*\\S)")   # (a list's mark or number, or a label: "Art: ...")


def noise(sub, tint, at):
    """How far off its colour `tint` the bare paper of the place `at` goes: the limit for what is paper."""
    far = np.abs(sub - tint).sum(axis=2)[at]
    far = far[far <= 1.5 * OFF[1]]
    return float(np.clip(np.percentile(far, 75) + 8, *OFF)) if far.size else OFF[0]


def _corners(edges, least):
    """How far each of `edges` (its two ends, how far it could go on past them, the way to the drawing, its count) goes on: all grow at one speed, and
    where one meets another long one, both end: a panel's corner. Two in one line with only paper between them (the balloon covers the whole
    edge of the panel between) join. -> [[past its first end, past its second end]]"""
    far, meet = [[o[2], o[3]] for o in edges], []
    line = [(p, (q - p) / max(1.0, np.hypot(*(q - p))), float(np.hypot(*(q - p)))) for p, q, *_ in edges]
    strong = [i for i, o in enumerate(edges) if o[5] >= LONG * least]

    def past(t, long):   # a place along an edge -> (past which end, how far), CORNER px on its own part count as its end
        return (0, -t) if t < 0 else (1, t - long) if t > long else (0, 0.0) if t <= CORNER else (1, 0.0) if t >= long - CORNER else (None, 0.0)
    for n, i in enumerate(strong):
        p, d, long = line[i]
        for o in strong[n + 1:]:
            a, e, wide = line[o]
            turn = d[0] * e[1] - d[1] * e[0]
            if abs(turn) < 0.35:   # (under 20 degrees: the same edge, or one beside it)
                continue
            c = a - p
            one, two = past((c[0] * e[1] - c[1] * e[0]) / turn, long), past((c[0] * d[1] - c[1] * d[0]) / turn, wide)
            if one[0] is not None or two[0] is not None:
                meet.append((max(one[1], two[1]), i, one, o, two))
    for _, i, one, o, two in sorted(meet, key=lambda m: m[0]):
        if all(k is None or far[j][k] + CORNER >= t for j, (k, t) in ((i, one), (o, two))):
            for j, (k, t) in ((i, one), (o, two)):
                if k is not None:
                    far[j][k] = min(far[j][k], t)
    was, far = far, [[o[2], o[3]] for o in edges]
    for i in range(len(edges)):   # (one that was stopped by an edge which ends before that place goes on; the weak ones: up to the first long one)
        p, d, long = line[i]
        for o in strong:
            a, e, wide = line[o]
            turn = d[0] * e[1] - d[1] * e[0]
            if o != i and abs(turn) >= 0.35:
                c = a - p
                k, t = past((c[0] * e[1] - c[1] * e[0]) / turn, long)
                s = (c[0] * d[1] - c[1] * d[0]) / turn
                if k is not None and -was[o][0] - CORNER <= s <= wide + was[o][1] + CORNER:
                    far[i][k] = min(far[i][k], t)
    joined = [list(f) for f in far]
    for i in strong:
        p, d, long = line[i]
        for o in strong:
            a, e, wide = line[o]
            if o == i or edges[i][4] @ edges[o][4] < 0.999:
                continue
            t, s = sorted(((a - p) @ d, (a + wide * e - p) @ d))
            if t > long and abs((a - p) @ edges[i][4]) <= 4:
                to = t - far[o][0 if d @ e > 0 else 1] - long
                if far[i][1] < to <= edges[i][3]:
                    joined[i][1] = max(joined[i][1], to)
            elif s < 0 and abs((a - p) @ edges[i][4]) <= 4:
                to = -s - far[o][1 if d @ e > 0 else 0]
                if far[i][0] < to <= edges[i][2]:
                    joined[i][0] = max(joined[i][0], to)
    return joined


def walls(im, tint):
    """The straight edges between the drawing and paper of the colour `tint`, each followed over paper past both its ends until it meets the
    drawing, another long edge (a panel's corner) or the page's end: a balloon that covers a panel's edge or corner ends there. -> [(its own two ends, the two ends it goes on to, the
    way from it to the drawing), pairs (x, y) all five, and how many px of such edges lie on its line across the page, 0: a balloon's own rim]."""
    import cv2
    H, W = im.shape[:2]
    paper = (np.abs(im.astype(np.int32) - tint).sum(axis=2) <= OFF[1]).astype(np.uint8)
    # (solid both ways: no letters, no lines)
    art = cv2.morphologyEx(1 - paper, cv2.MORPH_OPEN, _ball(5))
    rim = art & cv2.dilate(1 - cv2.dilate(art, _ball(3)), _ball(4)) & (1 - cv2.erode(art, np.ones((3, 3), np.uint8)))
    least = int(max(WALL, WALL_SHARE * min(H, W)))
    found = cv2.HoughLinesP(rim, 1, np.pi / 360, least // 2, minLineLength=least, maxLineGap=6)
    if found is None:
        return []
    deep = cv2.erode(art, _ball(5)) > 0
    ys, xs = np.nonzero(rim)
    pts = np.stack([xs, ys], axis=1).astype(np.float64)
    out = []
    segs = found.reshape(-1, 4).astype(float)
    for seg in segs[np.argsort(-np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]))]:   # (the longest first)
        a, b = seg[:2], seg[2:]
        if any(abs((a - p) @ n) <= 3 and abs((b - p) @ n) <= 3 and min((a - p) @ (q - p), (b - p) @ (q - p)) >= -8 * np.hypot(*(q - p))
               and max((a - q) @ (q - p), (b - q) @ (q - p)) <= 8 * np.hypot(*(q - p)) for p, q, _, _, n, _ in out):
            continue
        d = (b - a) / max(1.0, np.hypot(*(b - a)))
        off, t = np.abs((pts - a) @ np.array([-d[1], d[0]])), (pts - a) @ d
        own = pts[(off <= 2.5) & (t >= -3) & (t <= np.hypot(*(b - a)) + 3)]
        if len(own) < 0.7 * least:
            continue
        vx, vy, cx, cy = cv2.fitLine(own.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        d, c = np.array([vx, vy], float), np.array([cx, cy], float)
        ends = [c + (t - c @ d) * d for t in ((own @ d).min(), (own @ d).max())]
        n = np.array([-d[1], d[0]])
        q = (ends[0] + np.linspace(0, 1, 60)[:, None] * (ends[1] - ends[0]))[None] + np.array([-7, 7])[:, None, None] * n
        q = np.clip(np.round(q).astype(int), 0, [W - 1, H - 1])
        one, two = art[q[..., 1], q[..., 0]].mean(axis=1)
        far = []
        for p, way in zip(ends, (-d, d)):
            q = np.round(p + np.arange(1, 2 * max(H, W))[:, None] * way).astype(int)
            ok = (q[:, 0] >= 0) & (q[:, 0] < W) & (q[:, 1] >= 0) & (q[:, 1] < H)
            ok[ok] = ~deep[q[ok, 1], q[ok, 0]]
            k = len(ok) if ok.all() else int(ok.argmin())
            far.append(k if k >= 8 else 0)
        n = n if two > one else -n
        on = np.sort(((pts - c) @ d)[np.abs((pts - c) @ n) <= 2.5])
        count = len(on)
        if count < SURE * least:   # (its ends: where nothing of the line follows within CORNER px)
            k, stops = np.searchsorted(on, (ends[0] + ends[1] - 2 * c) @ d / 2), np.flatnonzero(np.diff(on) > CORNER)
            lo, hi = on[max([0, *(stops[stops < k - 1] + 1)])], on[min([count - 1, *stops[stops >= k]])]
            for t in (lo - np.arange(8, 15), hi + np.arange(8, 15)):
                q = np.round(c + t[:, None, None] * d + np.arange(5, 9)[:, None] * n).astype(int).reshape(-1, 2)
                q = q[(q >= 0).all(axis=1) & (q < (W, H)).all(axis=1)]
                if len(q) and art[q[:, 1], q[:, 0]].mean() > 0.5:
                    count = 0
        out.append((*ends, *far, n, count))
    return [(p, q, p - j * d, q + k * d, n, count) for (p, q, _, _, n, count), (j, k), d in
            ((o, f, (o[1] - o[0]) / max(1.0, np.hypot(*(o[1] - o[0])))) for o, f in zip(out, _corners(out, least)))]


def _ends(wall, ink, least):
    """Does the balloon of words with the ink `ink` (Nx2, x and y) end at the panel's edge `wall`? Not if it runs through them. -> 1 the words stand
    on its drawing side, -1 on its paper side, 0 no."""
    a, b, n, count = wall
    long = max(1.0, float(np.hypot(*(b - a))))
    t, off = (ink - a) @ (b - a) / long, (ink - a) @ n
    side = 1 if (off > 0).mean() >= 0.5 else -1
    if ((t > 0) & (t < long) & (side * off < -1)).sum() >= 0.06 * len(ink) or side < 0 and count < LONG * least:
        return 0
    return side


def _within(m, r):
    """see_through._grown for a radius that goes with the letters' height: as fast for tall ones."""
    import cv2
    return cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE) <= r


def _islands(main, far, inbox, half):
    """What lies on the paper `main`, piece by piece: connectedComponentsWithStats' four. A letter that runs together with the drawing's edge, or with
    the next letter and that one with the edge, only through a scan's fuzz is a piece of its own: such pieces part where they are not dark.
    The fifth: which pieces cannot be letters, a dark line on something pale that is no paper (hair), a speck of a drawing's grain."""
    import cv2
    n, isle, st, mid = cv2.connectedComponentsWithStats((~main).astype(np.uint8), connectivity=8)
    y, x = np.nonzero(inbox)
    x0, y0, x1, y1 = x.min(), y.min(), x.max() + 1, y.max() + 1
    out = (st[:, 0] < x0) | (st[:, 1] < y0) | (st[:, 0] + st[:, 2] > x1) | (st[:, 1] + st[:, 3] > y1)
    out &= np.bincount(isle[inbox], minlength=n) >= 12
    out[0] = False
    if not out.any():
        return n, isle, st, mid, np.zeros(n, bool)
    dark = far > max(100, 0.7 * half)
    near, which = cv2.distanceTransformWithLabels((~dark).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    was = out[isle] & _grown(inbox, 4)
    fuzz = was & ~dark & (near <= 3.5)
    n, isle, st, mid = cv2.connectedComponentsWithStats((~main & ~fuzz).astype(np.uint8), connectivity=8)
    of = np.zeros(which.max() + 1, np.int32)
    of[which[dark]] = isle[dark]
    isle[fuzz] = of[which[fuzz]]
    parted, ring = np.bincount(isle[was & dark], minlength=n) > 0, (near > 3.5) & (near <= 6.5)
    round_ = [np.bincount(of[which[m]], minlength=n) for m in (ring, ring & (far <= 2 * CLEAR))]
    top = np.zeros(n, np.int32)
    np.maximum.at(top, isle[was], far[was])
    return n, isle, st, mid, parted & ((round_[1] < 0.75 * round_[0]) | (top < 2 * AS_DARK[0] * half))   # (`half`: half as dark as the letters)


def _whole_lines(text_of, letter, st, size, boxes, texts, upright, corner, unlike=()):
    """`text_of` (which of the boxes each piece lies in, the first `texts` are texts', -1: none) with every line of letters in one text whole: only between boxes that overlap (the reader's box of one
    text often begins in the last line of the text above). A line that two boxes have goes to the text whose own lines are nearer,
    or to the one that has no other, when it fills that one's box. A letter outside every box goes with the line it stands in.
    `unlike`: the numbers of the texts that say other words than the first (_other_words)."""
    b = np.array(boxes, float) - np.array([*corner, *corner])
    meet = (np.minimum(b[:, None, 2], b[None, :, 2]) > np.maximum(b[:, None, 0], b[None, :, 0])) & (np.minimum(b[:, None, 3], b[None, :, 3]) > np.maximum(b[:, None, 1], b[None, :, 1]))
    np.fill_diagonal(meet, False)
    meet[texts:] = meet[:, texts:] = False
    at = np.flatnonzero(letter & (text_of < texts) & (st[:, 3 if not upright else 2] >= 0.4 * size))
    if not 0 < len(at) <= 1500:
        return text_of
    text_of = text_of.copy()
    x, y, w, h = (st[at, k].astype(float) for k in ((1, 0, 3, 2) if upright else (0, 1, 2, 3)))
    apart = np.maximum(x[:, None], x[None]) - np.minimum((x + w)[:, None], (x + w)[None])
    over = np.minimum((y + h)[:, None], (y + h)[None]) - np.maximum(y[:, None], y[None])
    same = (apart <= 0.9 * size) & (over >= 0.5 * np.minimum(h[:, None], h[None]))
    for _ in range(4):
        out, its = np.flatnonzero(text_of[at] < 0), np.flatnonzero(text_of[at] >= 0)
        near = np.where(same[np.ix_(out, its)], apart[np.ix_(out, its)], np.inf)
        if not near.size or not np.isfinite(near).any():
            break
        got = np.isfinite(near.min(axis=1))
        text_of[at[out[got]]] = text_of[at[its[near.argmin(axis=1)[got]]]]
    its = text_of[at] >= 0
    at, same, x, y, w, h = at[its], same[np.ix_(its, its)], x[its], y[its], w[its], h[its]
    if not meet.any() or not len(at):
        return text_of
    line, was = np.arange(len(at)), None
    while was is None or (line != was).any():
        was, line = line, np.where(same, line[None], len(at)).min(axis=1)
    mid = st[at, :2] + st[at, 2:4] / 2
    inside = (mid[:, None, 0] >= b[None, :, 0]) & (mid[:, None, 0] <= b[None, :, 2]) & (mid[:, None, 1] >= b[None, :, 1]) & (mid[:, None, 1] <= b[None, :, 3])
    rows = []   # (each line's place, whose it is, whose it could be)
    for k in np.unique(line):
        m = line == k
        most = np.bincount(text_of[at[m]], minlength=len(boxes)).argmax()
        rows.append([m, (x[m].min(), y[m].min(), (x + w)[m].max(), (y + h)[m].max()), most, np.flatnonzero(inside[m].any(axis=0) & (meet[most] | (np.arange(len(boxes)) == most)))])
    own, whose, q = {o for _, _, o, k in rows if len(k) == 1}, [], b[:, [1, 0, 3, 2]] if upright else b

    def high(o, r):   # (how much of the line's height is in the text's box)
        return max(0.0, min(r[3], q[o][3]) - max(r[1], q[o][1]))

    def full(o):      # do the lines there fill the text's box? (one that just begins in a line has its own words elsewhere)
        up = np.zeros(max(1, int(q[o][3] - q[o][1])), bool)
        for _, r, _, k in rows:
            if o in k:
                up[max(0, int(r[1] - q[o][1])):max(0, int(r[3] - q[o][1]))] = True
        return up.mean() >= FILLED

    def twice(o, k):  # (nearly one place: the same words read twice; not where the words are others: one text's box may go over the next text's row)
        if min(o, k) == 0 and max(o, k) in unlike:
            return False
        area = lambda c: max(0.0, c[2] - c[0]) * max(0.0, c[3] - c[1])   # noqa: E731
        return area((*np.maximum(b[o][:2], b[k][:2]), *np.minimum(b[o][2:], b[k][2:]))) > 0.7 * min(area(b[o]), area(b[k]))
    could = {o for o in {int(o) for _, _, _, k in rows for o in k} if full(o)}
    for _, r, most, may in rows:
        bare = [o for o in may if o not in own and o in could]
        if bare and len(may) > 1:
            most = most if most in bare else bare[0]
            may = [most]
        away = [(max(0, q[0] - r[2], r[0] - q[2]) + max(0, q[1] - r[3], r[1] - q[3]), o) for _, q, o, k in rows if len(k) == 1 and o in may] if len(may) > 1 else []
        whose.append(int(min(away)[1] if away else most))
    for o in sorted(could - set(whose)):   # (left without any: it gets the line that lies deepest in its box, when the text that has it keeps another)
        i = max((j for j in range(len(rows)) if o in rows[j][3]), key=lambda j: high(o, rows[j][1]))
        _, up, _, down = rows[i][1]
        beside = [min(r[3], down) - max(r[1], up) >= 0.5 * min(r[3] - r[1], down - up) for _, r, _, _ in rows]   # (its line may be in parts)
        if not twice(o, whose[i]) and any(k == whose[i] and not s for k, s in zip(whose, beside)):
            whose = [o if s and k == whose[i] and o in row[3] else k for k, s, row in zip(whose, beside, rows)]
    for (m, _, _, _), most in zip(rows, whose):
        its = at[m]
        text_of[its[(text_of[its] == most) | meet[text_of[its], most]]] = most
    small = np.flatnonzero(letter & (text_of >= 0) & ~np.isin(np.arange(len(text_of)), at))   # (dots and accents go with the nearest letter)
    if len(small):
        c = lambda i: st[i, :2] + st[i, 2:4] / 2   # noqa: E731
        near = at[np.abs(c(small)[:, None] - c(at)[None]).sum(axis=2).argmin(axis=1)]
        turn = meet[text_of[small], text_of[near]]
        text_of[small[turn]] = text_of[near[turn]]
    return text_of


def _other_words(a, b):
    """Are the texts `a` and `b` surely not the same words read twice? (OTHER)"""
    from .qwen_merge import held, letters_of
    return min(len(letters_of(a)), len(letters_of(b))) >= OTHER[1] and held(a, b) < OTHER[0]


def shape(im, box, others=(), sounds=(), lines=None, held=None, tell=None, upright=False, unlike=()):
    """The shape of the balloon without an outline round the words' `box` (x0, y0, x1, y1), `others`: the other texts' boxes, `sounds`: the
    sound words' -> (HxW bool, its letters HxW bool), or None. `lines`: walls() of the page for a colour, a function; `held` (HxW bool): other balloons;
    `unlike`: which of `others` (from 1 on) say other words than these."""
    import cv2

    def no(why, **more):
        if tell is not None:
            tell.update(more, why=why)

    def dist(m):      # how far from `m`
        return cv2.distanceTransform((~m).astype(np.uint8), cv2.DIST_L2, 5)
    H, W = im.shape[:2]
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(np.ceil(box[2]))), min(H, int(np.ceil(box[3])))
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return no("size")
    m = int(1.5 * max(w, h)) + 80
    z = np.s_[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)]
    oy, ox = z[0].start, z[1].start
    sub = im[z][:, :, :3].astype(np.int32)
    inbox = np.zeros(sub.shape[:2], bool)
    inbox[y0 - oy:y1 - oy, x0 - ox:x1 - ox] = True
    tint = _tint(sub, inbox)
    far = np.abs(sub - tint).sum(axis=2)
    ink = _grown(far > 200, 4)
    off = noise(sub, tint, inbox & ~ink & _grown(far > 200, 12))
    # (next to ink and to the drawing's edge paper is a little off its colour)
    paper = (far <= off) | (far <= 2 * OFF[1]) & ink & _grown(far <= off, 3)
    if (paper & inbox).sum() < 0.35 * inbox.sum():
        return no("no even paper", paper=round(float((paper & inbox).sum() / inbox.sum()), 2))
    held = np.zeros(paper.shape, bool) if held is None else held[z]
    paper &= ~held
    if not (paper & inbox).any():
        return no("held")
    # the paper round the words, and what lies on it like an island: letters are as small as those in the words' box, and as dark
    n, lab = cv2.connectedComponents(paper.astype(np.uint8), connectivity=4)
    on = np.bincount(lab[inbox], minlength=n)
    on[0] = 0
    main = lab == on.argmax()
    ink = far[inbox & (far > 200)]
    if len(ink) < 30:
        return no("no letters")
    half = max(2 * OFF[1], 0.5 * float(np.percentile(ink, 75)))   # half as dark as the letters: where a stroke ends, on a blurred scan too
    n, isle, st, mid, never = _islands(main, far, inbox, half)
    big = np.maximum(st[:, 2], st[:, 3])
    boxes = [(x0, y0, x1, y1), *others, *sounds]

    # how far in each box each piece's middle lies (negative: outside)
    at, b = mid + (ox, oy), np.array(boxes, float)
    depth = np.minimum(np.minimum(at[:, None, 0] - b[:, 0], b[:, 2] - at[:, None, 0]), np.minimum(at[:, None, 1] - b[:, 1], b[:, 3] - at[:, None, 1]))
    own = depth[:, 0] >= 0
    depth[:, 1 + len(others):] = np.minimum(depth[:, 1 + len(others):], 0)   # (a sound word's box is a wide one round drawn letters)
    text_of = np.where(depth.max(axis=1) >= 0, depth.argmax(axis=1), -1)   # (where two texts' boxes overlap: the one it lies deeper in)
    text_of[0] = -1
    dark = np.bincount(isle[far > 200], minlength=n) >= 0.25 * st[:, 4]
    dark[0] = False
    may = own & dark & ~never & (st[:, 4] >= 6) & (st[:, 2] <= w) & (st[:, 3] <= h)
    if not may.any():
        return no("no letters")
    size = float(np.percentile(st[may & (big >= 0.35 * np.percentile(big[may], 90)), 3], 85))
    thick, most, few = np.zeros(n, np.float32), np.zeros(n, np.int32), st[:, 3] <= 3.5 * size
    few[0] = False
    at = np.nonzero(few[isle])
    np.maximum.at(thick, isle[at], cv2.distanceTransform((far > half).astype(np.uint8), cv2.DIST_L2, 5)[at])   # (o: its stroke, not its hole)
    np.maximum.at(most, isle[at], far[at])
    dark &= most >= AS_DARK[0] * np.median(most[may])
    slim = few & dark & (thick <= np.where(text_of == 0, *STROKE) * np.maximum(size, np.minimum(st[:, 3], 3 * size)) + 1)
    letter = slim & (st[:, 3] <= np.where(text_of == 0, 3.5, 1.7) * size)
    letter |= big <= 0.35 * size     # (dots, commas, specks)
    letter[0] = False
    letter &= ~never
    grain = few & (big <= size) & (most <= max(2 * CLEAR, 2 * off))   # (small pale specks on the paper)
    text_of = _whole_lines(text_of, letter, st, size, boxes, 1 + len(others), upright, (ox, oy), unlike)
    text = (letter & (text_of == 0) & (big >= 0.2 * size))[isle]
    if text.sum() < 30:
        return no("no letters")
    region = main | (letter | grain)[isle]
    hull, pts = np.zeros(paper.shape, np.uint8), np.argwhere(text)[:, ::-1]
    cv2.fillConvexPoly(hull, cv2.convexHull(pts.astype(np.int32)), 1)
    hull = hull > 0
    # the panels' own straight edges, none that runs through the words
    cut, gap, at = np.zeros(paper.shape, np.uint8), np.zeros(paper.shape, np.uint8), np.array([ox, oy], float)
    for p, q, a, b, way, count in (lines(tint) if lines else ()):
        side = _ends((a - at, b - at, way, count), pts, max(WALL, WALL_SHARE * min(H, W)))
        if side:
            to = [tuple(int(v) for v in np.round(c - at)) for c in (a, p, q, b)]
            cv2.line(cut, to[0], to[1], 1, 2)
            cv2.line(cut, to[2], to[3], 1, 2)
            if side < 0 and np.hypot(*(q - p)) >= 1.5 * np.ptp(pts @ (q - p)) / np.hypot(*(q - p)):   # (a caption's own edge is about as long as its words)
                cv2.line(gap, to[1], to[2], 1, 2)
    # (what a panel's edge runs through is a piece of the drawing, the bit left between two balloons, unless it is as dark as the words: half of it, and
    # beside their box its darkest too)
    ours = np.median(most[may])
    dim = np.bincount(isle[far >= AS_DARK[0] * ours], minlength=n) < 0.5 * np.bincount(isle[far > 200], minlength=n)
    letter &= (np.bincount(isle[_grown(cut > 0, 3)], minlength=n) == 0) | ~dim & ((text_of == 0) | dark & (most >= AS_DARK[1] * ours))
    region = main | (letter | grain)[isle]
    its = letter & (text_of == 0)
    dots = letter & dark & (most >= AS_DARK[1] * ours) & (big >= 0.1 * size) & (big <= 0.35 * size)
    for _ in range(4):
        beside = letter & ~its & (text_of < 0) & (big >= 0.2 * size) | dots & ~its & (text_of < 0)
        beside &= (np.bincount(isle[_within(its[isle], max(3, int(size)))], minlength=n) >= 0.5 * st[:, 4])
        if not beside.any():
            break
        its |= beside
    # (a letter's stroke that runs into the drawing's edge is a narrow notch in the paper, most of it as dark as the letters: the balloon's, erased with it)
    r = max(2, int(NOTCH * size))
    notch = ~_within(~_within(np.pad(region, r + 1), r), r)[r + 1:-r - 1, r + 1:-r - 1] & ~region & inbox & ~held
    stroke = notch & (far > 200)
    n, lab = cv2.connectedComponents((notch & _grown(stroke, 3)).astype(np.uint8), connectivity=8)
    like = np.bincount(lab[stroke & (far >= AS_DARK[0] * ours)], minlength=n) >= np.maximum(1, 0.5 * np.bincount(lab[stroke], minlength=n))
    notch = (like & (np.bincount(lab[_within(hull, max(2, int(0.5 * size)))], minlength=n) > 0))[lab] & (lab > 0)
    shut = (region | notch) & (cut == 0)
    # without bridges, tails and gaps between panels: first what is thin beside the letters, near the words; then what is thin beside the balloon

    def parts(r, least):   # `shut` where a ball of this radius fits, the pieces with the words
        lab = cv2.connectedComponents((deep > r).astype(np.uint8), connectivity=4)[1]
        on = np.bincount(lab[hull], minlength=lab.max() + 1)
        on[0] = 0
        keep = on >= max(1, least * on.max())
        keep[0] = False
        return _within(keep[lab], r) & shut
    deep = cv2.distanceTransform(np.pad(shut.astype(np.uint8), 1), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1]
    wide = float(deep[hull].max())
    r = max(4, int(NECK * size))
    body = parts(max(r, int(THIN * wide)), 0.1) | parts(r, 0.1) & _within(hull, int(size))
    if not (body & hull).any():
        return no("too thin", size=size)
    # each word's place goes to the nearest words
    near, split, joined, words = dist(hull), held.copy(), body, hull.copy()
    for k in range(1, 1 + len(others)):
        next_ = (letter & (text_of == k))[isle] & ~hull
        if next_.any():
            split |= dist(next_) < near
            one = np.zeros(paper.shape, np.uint8)
            cv2.fillConvexPoly(one, cv2.convexHull(np.argwhere(next_)[:, ::-1].astype(np.int32)), 1)
            words |= one > 0
    body = body & ~split
    own = text | (its & dark)[isle]   # (the words' own place, their dots too, is the balloon's: a word that touches the panel's edge)
    room = np.zeros(paper.shape, np.uint8)
    cv2.fillConvexPoly(room, cv2.convexHull(np.argwhere(own)[:, ::-1].astype(np.int32)), 1)
    body |= _within(room > 0, max(2, int(0.15 * size))) & (region | notch) & ~split

    def filled(m):   # the piece with the words, its holes closed
        n, lab = cv2.connectedComponents(m.astype(np.uint8), connectivity=4)
        on = np.bincount(lab[hull], minlength=n)
        on[0] = 0
        c = max(cv2.findContours((lab == on.argmax()).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
        full = np.zeros(paper.shape, np.uint8)
        cv2.drawContours(full, [c], -1, 1, -1)
        return full > 0, c
    full, c = filled(body)
    # its rim: a clear edge against the drawing, a panel's or the page's edge, or open. Where other words share the paper, the rim of all of it together: a
    # balloon in the middle of a chain has little of its own
    whole, r = filled(joined | body)
    q = r[:, 0]

    def rim(m, k=3.5):
        return dist(m)[q[:, 1], q[:, 0]] <= k
    edge = rim(~region & ~whole & (far >= max(CLEAR, 2.5 * off)), 6)
    between = rim(gap > 0) & edge
    wall = rim(cut > 0) | (q[:, 0] + ox <= 1) | (q[:, 1] + oy <= 1) | (q[:, 0] + ox >= W - 2) | (q[:, 1] + oy >= H - 2)
    wall &= ~edge
    beside = _grown(held, 2)[q[:, 1], q[:, 0]] & ~edge & ~wall
    lum = sub.mean(axis=2).astype(np.float32)
    past = dist(whole)
    past = ((past >= 7) & (past <= 12)).astype(np.float32)
    behind = cv2.boxFilter(lum * past, -1, (27, 27), normalize=False) / np.maximum(1, cv2.boxFilter(past, -1, (27, 27), normalize=False))
    lined = ((cv2.erode(lum, _ball(5)) < 110) & (behind - cv2.erode(lum, _ball(5)) > 60))[q[:, 1], q[:, 0]] & edge
    # (its form: a dent where the next words' place begins is none of the balloon's)
    solid = max(m.sum() / max(1.0, cv2.contourArea(cv2.convexHull(e))) for m, e in ((full, c), (whole, r)))
    off_20, off_85 = np.percentile(dist(text)[c[:, 0, 1], c[:, 0, 0]], (20, 85))
    info = {"size": size, "off": off, "edge": edge.mean(), "wall": wall.mean(), "open": (~edge & ~wall & ~beside).mean(), "beside": beside.mean(), "gap": between.mean(), "lined": lined.sum() / max(1, edge.sum()),
            "solid": solid, "fills": (words & whole).sum() / whole.sum(), "in": (text & full).sum() / text.sum(), "stray": (full & ~region).sum() / full.sum(),
            "room": off_85 / size, "hug": off_20 / max(1.0, off_85), "left": (main & inbox & ~whole).sum() / max(1, (main & inbox).sum())}
    info = {k: round(float(v), 3) for k, v in info.items()}
    if tell is not None:
        tell.update(info)
    if info["in"] < 0.9 or info["left"] > LEFT:
        return no("words outside")
    if q[:, 0].min() + ox <= 1 and q[:, 0].max() + ox >= W - 2 or q[:, 1].min() + oy <= 1 and q[:, 1].max() + oy >= H - 2:   # (from one end of the page to the other)
        return no("page's ground")
    even = info["solid"] >= SOLID[1]
    if info["room"] < ROOM[0] and (info["hug"] > ROOM[1] or not even):
        return no("letters with an edge")
    if info["fills"] < UNEVEN and not even or info["fills"] < (ROOMY[1] if info["edge"] >= ROOMY[0] and even else KNOWN[1] if info["edge"] + info["wall"] >= KNOWN[0] else FILLS):
        return no("no end")
    if info["edge"] < EDGE:
        return no("edge")
    if info["open"] > np.interp(off, (OFF[0], 2 * OFF[0]), OPEN):
        return no("open")
    if info["lined"] > LINED:
        return no("outline")
    if info["gap"] > GAP and info["edge"] < 0.95:
        return no("between panels")
    if info["beside"] > SHARED:
        return no("shared")
    if info["solid"] < SOLID[0] or not even and 765 - float(np.sum(tint)) > WHITE:
        return no("form")
    if info["stray"] > STRAY:
        return no("drawing")
    page = np.zeros((H, W), bool), np.zeros((H, W), bool)
    page[0][z] = full
    page[1][z] = its[isle] & full
    return page


def _sign(im, one, u, src):
    """A shop's board, a plate, a label: a few letters in one line on an area that is not white, neither asked nor shouted (paper_box's rule for drawn boxes).
    It is lettered in the drawing's own way (transapp/art_plan.py), or left as drawn. `one`: shape's two."""
    from .. import langs
    from . import paper_box
    if CRIED.search(u["src"]) or 765 - float(np.median(im[one[0]], axis=0).sum()) <= WHITE:
        return False
    s = paper_box._letters(u["src"])
    return paper_box.like_sign(s, paper_box.one_line(one[1], len(s)), langs.source(src).joiner == " " and src != "ko", src)


def look(lay, im_np, blab, tlab, name):
    """take for the page `name`; when it fails, the page stays as it was found and an event names the error (the app logs it).
    -> take's four, then the error's class name or None."""
    try:
        return (*take(lay, im_np, blab, tlab), None)
    except Exception as e:   # noqa: BLE001 - (take changes nothing of what it is given)
        from .common import emit
        emit(bare_error=e.__class__.__name__, name=name)
        return lay, blab, tlab, 0, e.__class__.__name__


def _beside(box, new):
    """The box of a text of the first reader's, cut back where frames of OTHER texts (boxes `new`) reach into it, or None: one of them is this very text
    (one holds the other's middle). `take` widens a box to all its letters: a loose frame of the next text then covered enough of it for the merge
    to take that text for its new reading, and its own words were gone."""
    from .qwen_merge import area, overlaps
    for x in new:
        if not overlaps(x, box):
            continue
        if any(p[0] <= (q[0] + q[2]) / 2 <= p[2] and p[1] <= (q[1] + q[3]) / 2 <= p[3] for p, q in ((x, box), (box, x))):
            return None
        x0, y0, x1, y1 = box
        box = max(([x[2], y0, x1, y1], [x0, x[3], x1, y1], [x0, y0, x[0], y1], [x0, y0, x1, x[1]]), key=lambda c: area(c) if c[2] > c[0] and c[3] > c[1] else 0)
    return box


def again(lay, finds, blab):
    """Before the finder's words are merged in: a balloon this look gave a text of the first reader's is let go where a find takes that text's place,
    for `take` looks again after the merge, at all the new words together. (The first reader may have read one text in pieces, each with its part of the
    balloon: the whole translation then stood in one part.) A text no find is for keeps its balloon and its words (_beside).
    -> (layout, balloon map), the given ones when there is none."""
    from .qwen_merge import around
    bubbles, new = lay.get("bubbles") or [], [f["box"] for f in finds if (f.get("text") or "").strip()]
    bare = {i for i, b in enumerate(bubbles) if b.get("bare")}
    at = {b["id"]: _beside(b["bbox"], new) if b.get("bubble") in bare else b["bbox"] for b in lay["blocks"]}
    gone = {b["bubble"] for b in lay["blocks"] if at[b["id"]] is None}
    if blab is None or not gone and all(at[b["id"]] is b["bbox"] for b in lay["blocks"]):
        return lay, blab
    at = {b["id"]: at[b["id"]] or b["bbox"] for b in lay["blocks"]}
    to = {i: k for k, i in enumerate(i for i in range(len(bubbles)) if i not in gone)}
    left = [dict(bubbles[i]) for i in to]
    for b in left:   # (balloons found as one name each other by number)
        if "chain" in b:
            b["chain"] = [to[i] for i in b["chain"] if i in to]
        if "pair" in b:
            b["pair"] = to.get(b["pair"])
            if b["pair"] is None:
                b.pop("pair")
    lut = np.zeros(int(max(len(bubbles), np.max(blab))) + 1, np.asarray(blab).dtype)
    for i, k in to.items():
        lut[i + 1] = k + 1

    def on(x):
        if x.get("bubble") not in gone:
            return dict(x, bubble=to.get(x["bubble"], x["bubble"])) if x.get("bubble") is not None else x
        return dict(x, bubble=None, bbox=around([at[i] for i in x["blocks"] if i in at] or [x["bbox"]]) if "blocks" in x else x["bbox"])
    return dict(lay, bubbles=left, blocks=[on(dict(b, bbox=at[b["id"]])) for b in lay["blocks"]], units=[on(u) for u in lay["units"]]), lut[blab]


def _rows(im, its, ball):
    """The letters `its` of the balloon `ball` (HxW bool) -> (their first x, last x, first row, last row: (top, end), how thick a stroke is, the tallest row's height, how many rows), or None."""
    import cv2
    from .qwen_merge import letter_rows
    if its.sum() < 30 or not (ball & ~its).any():
        return None
    ys, xs = np.flatnonzero(its.any(axis=1)), np.flatnonzero(its.any(axis=0))
    z = np.s_[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    far = np.abs(im[z].astype(np.int32) - np.median(im[ball & ~its], axis=0)).sum(axis=2) * its[z]
    if not (far > 200).any():
        return None
    ink = np.pad(far > 0.5 * np.percentile(far[far > 200], 75), 1).astype(np.uint8)
    deep = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
    y, x = np.nonzero(ink)
    rows = letter_rows((x + xs[0] - 1, y + ys[0] - 1))
    return int(xs[0]), int(xs[-1]), rows[0][:2], rows[-1][:2], float(deep[(deep > 0) & (deep >= cv2.dilate(deep, np.ones((3, 3), np.uint8)))].mean()), max(q[1] - q[0] + 1 for q in rows), len(rows)


def _own_row(text, under, src):
    """Do the words `under` begin a row of their own under the row `text`, a list's or a title's: a mark, a label, a capital under small letters? (not in German: any noun has one)"""
    first = next((c for c in under if c.isalpha()), "")
    return bool(OWN_ROW.match(under)) or src != "de" and first.isupper() and any(c.islower() for c in text) and not re.match("\\W*I\\b", under)


def _goes_on(a, b, text, under, src):
    """Does the piece with the rows `b` and the words `under` go on from the one with the rows `a` and the words `text`, one of them a single row? (_rows; ROWS)"""
    return min(a[6], b[6]) == 1 and b[2][0] > a[3][0] and b[2][1] > a[3][1] and b[2][0] - a[3][1] - 1 <= ROWS[0] * max(a[5], b[5]) and max(a[4], b[4]) <= ROWS[2] * min(a[4], b[4]) \
        and min(a[1], b[1]) - max(a[0], b[0]) >= ROWS[1] * min(a[1] - a[0], b[1] - b[0]) and not ENDED.search(text) and not _own_row(text if a[6] == 1 else "", under, src)


def take(lay, im_np, blab, tlab, tell=None):
    """The layout, the balloon map and the letter mask with the balloons without an outline in them. Each gets its words' balloon a number of its own,
    marked "bare" (the others keep theirs), and the mask gets the letters its words' box ended short of; it loses what lay past the balloon.
    Rows of ONE text that the finder gave one by one, each now with its part of one balloon, are one line in all of it (_goes_on).
    Never for a person's own box, for words on a face (worker/drawn_shape.py), where nothing was read, or for a number, an address or a sign
    alone (a page number on a white tab: art_text.same keeps it as printed, but in a balloon it would be somebody's words). Marks alone
    ("?!") do get theirs: in a balloon somebody says them.
    -> (layout, balloon map, letter mask, how many): the given ones when there is none."""
    units, bubbles = lay.get("units") or [], [dict(b) for b in lay.get("bubbles") or []]
    if im_np is None or blab is None or tlab is None:
        return lay, blab, tlab, 0
    im, block = im_np[:, :, :3], {b["id"]: b for b in lay.get("blocks") or []}
    lab, mask, got, kept = np.array(blab), np.array(tlab), {}, {}

    def lines(tint):
        k = tuple(int(v) // 8 for v in tint)
        if k not in kept:
            kept[k] = walls(im, tint)
        return kept[k]

    def others(words, rest):   # which of these texts say other words
        return {n for n, b in enumerate((b for b in rest if b.get("kind") != "sfx"), 1) if _other_words(words, b.get("src"))}

    def give(u, its, one):   # the balloon's place, box and letters
        ball, let = one[0] & (lab == 0), one[1] & (lab == 0)
        ys, xs = np.flatnonzero(ball.any(axis=1)), np.flatnonzero(ball.any(axis=0))
        bubbles[got[u["id"]]] = {"bbox": [float(xs[0]), float(ys[0]), float(xs[-1] + 1), float(ys[-1] + 1)], "score": 0.5, "paper": True, "bare": True}
        lab[ball] = got[u["id"]] + 1
        mask[np.isin(mask, u["blocks"]) & ~ball] = 0
        new = ball & (_grown(let, 2) & (mask == 0) | let & ~np.isin(mask, u["blocks"]))
        if len(its) == 1:
            mask[new] = its[0]["id"]
        else:   # (each letter to the nearest of the boxes)
            y, x = np.nonzero(new)
            far = [np.maximum(np.maximum(b["bbox"][0] - x, x - b["bbox"][2]), 0) + np.maximum(np.maximum(b["bbox"][1] - y, y - b["bbox"][3]), 0) for b in its]
            mask[y, x] = np.array([b["id"] for b in its])[np.argmin(far, axis=0)]
    faces, held = [b["bbox"] for b in bubbles if b.get("drawn")], lab > 0
    for u in units:
        its = [block[i] for i in u.get("blocks") or [] if i in block]
        if u.get("kind") != "text" or u.get("bubble") is not None or u.get("hand") or not its or any(b.get("hand") for b in its) \
                or not (u.get("src") or "").strip() or art_text.same(u) and not art_text.marks(u) or len(bubbles) >= 250:
            continue
        box = [f(b["bbox"][k] for b in its) for k, f in enumerate((min, min, max, max))]
        mid = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        if any(f[0] <= mid[0] <= f[2] and f[1] <= mid[1] <= f[3] for f in faces):
            continue
        said = None if tell is None else tell.setdefault(u["id"], {})
        rest = [b for i, b in block.items() if i not in u["blocks"]]
        one = shape(im, box, [b["bbox"] for b in rest if b.get("kind") != "sfx"], [b["bbox"] for b in rest if b.get("kind") == "sfx"], lines, held, said,
                    any(b.get("vertical") for b in its), others(u["src"], rest))
        if one is None:
            continue
        if _sign(im, one, u, lay.get("src") or ""):
            if said is not None:
                said["why"] = "sign"
            continue
        if (one[0] & (lab == 0)).sum() < 0.5 * one[0].sum():   # (the same words read twice: the balloon is the first piece's)
            continue
        bubbles.append({})
        got[u["id"]] = len(bubbles) - 1
        give(u, its, one)
    if not got:
        return lay, blab, tlab, 0
    from . import detect
    # rows of one text, each with its part of the balloon: from top to bottom, each to the piece it goes on from
    mine = {u["id"]: u for u in units if u["id"] in got}
    rows = {i: None if any(block[k].get("vertical") for k in u["blocks"] if k in block) else _rows(im, np.isin(mask, u["blocks"]) & (lab == got[i] + 1), lab == got[i] + 1) for i, u in mine.items()}
    for i in sorted((i for i in rows if rows[i]), key=lambda i: rows[i][2]):
        for k in sorted((k for k in mine if k != i and rows[k] and _goes_on(rows[k], rows[i], mine[k]["src"], mine[i]["src"], lay.get("src"))), key=lambda k: -rows[k][3][1])[:1]:
            both = mine[k]["blocks"] + mine[i]["blocks"]
            its, rest = [block[b] for b in both if b in block], [b for b in block.values() if b["id"] not in both]
            boxes = [[f(block[b]["bbox"][n] for b in mine[j]["blocks"] if b in block) for n, f in enumerate((min, min, max, max))] for j in (k, i)]
            one = shape(im, [f(b[n] for b in boxes) for n, f in enumerate((min, min, max, max))], [b["bbox"] for b in rest if b.get("kind") != "sfx"],
                        [b["bbox"] for b in rest if b.get("kind") == "sfx"], lines, held)
            if one is None or detect.joined_lobes(one[0], boxes, [float(rows[j][5]) for j in (k, i)], im, detect.LOBE_SOLID_TWO) is not None:
                continue
            lab[(lab == got[i] + 1) | (lab == got[k] + 1)] = 0
            mine[k] = dict(mine[k], blocks=both, src=detect._join_sep(lay.get("src") or "").join((mine[k]["src"], mine[i]["src"])))
            rows[k], bubbles[got.pop(i)] = (*rows[i][:2], rows[k][2], *rows[i][3:5], max(rows[k][5], rows[i][5]), rows[k][6] + rows[i][6]), None
            give(mine[k], its, one)
            del mine[i]
    to = {n: j for j, n in enumerate(n for n, b in enumerate(bubbles) if b is not None)}
    if len(to) < len(bubbles):
        lut = np.zeros(len(bubbles) + 1, lab.dtype)
        for n, j in to.items():
            lut[n + 1] = j + 1
        lab, got, bubbles = lut[lab], {i: to[n] for i, n in got.items()}, [b for b in bubbles if b is not None]
        units = [mine.get(u["id"], u) for u in units if u["id"] in mine or not any(set(u.get("blocks") or ()) & set(m["blocks"]) for m in mine.values())]
    where, boxes, out = {}, {}, []
    for u in units:
        if u["id"] in got:
            u = dict(u, bubble=got[u["id"]], bbox=list(bubbles[got[u["id"]]]["bbox"]))
            u.pop("ground", None)
            u.pop("caption", None)   # (the balloon's own shape decides, as in detect.mark_units)
            if detect.is_box_shape(lab == u["bubble"] + 1, u["bbox"]) and detect._at_edge(u["bbox"], lay.get("panels"), lay["w"], lay["h"]):
                u["caption"] = True
            for i in u["blocks"]:
                where[i] = u["bubble"]
                at = mask == i
                if at.any():
                    ys, xs = np.flatnonzero(at.any(axis=1)), np.flatnonzero(at.any(axis=0))
                    boxes[i] = [float(xs[0]), float(ys[0]), float(xs[-1] + 1), float(ys[-1] + 1)]
        out.append(u)
    return dict(lay, bubbles=bubbles, units=out, blocks=[dict(b, bubble=where[b["id"]], bbox=boxes.get(b["id"], b["bbox"])) if b["id"] in where else b
                                                         for b in lay["blocks"]]), lab, mask, len(got)
