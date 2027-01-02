# SPDX-License-Identifier: AGPL-3.0-only
"""A drawn shape that was taken for a balloon is none: words written on a face.

The layout model calls a face of one flat colour with an outline a balloon now and then (0.51 to 0.65 of 1). Its words were then
set in the middle of the face, over the eyes, and the erase took both eyes for letters the reader had missed. A balloon is paper with
its words. What a face has besides them are marks far apart: two eyes side by side, an eye and an ear. (Real pages: of 292 balloons 30 hold any
mark besides their words, specks of old paper all of them.) A heart, a note, three dots, a line of letters the reader missed stand
close together or beside the words, and leave a balloon what it is.

`take_back` runs over a page's layout when the reading is done (worker/detect.py) and again after the finder's merge
(worker/finder.py), which brings words the reader missed and boxes of its own (paper_box). The piece keeps its words' place.

The reader's box of such a piece often goes from the forehead to the mouth, and its letter mask holds eyes and mouth. So the words are
taken by their lines (three letters or more next to one another) where there is one: what stands off them is no letter, whatever box it lies in."""
import numpy as np

from .common import emit

INK = 90            # so far from the shape's colour (sum over R, G, B) a pixel is a mark
LEAST = 0.25        # a mark is at least this many letters long (less: a speck of paper, a dot's rest)
MOST = 60           # more marks than this are a tone or old paper, not a drawing
CROWD = 1000        # more marks than this in the words' own boxes are printed dots, not letters: no look (each is held against each other: 6 s for 6,000)
GROUND = 0.2        # the colour round the words is the shape's ground when it covers this share of it; an outline covers far less
APART = 0.22        # the two marks' middles lie this share of the shape's width apart …
GAP = 0.12          # … with at least so much of it free between them …
GAP_ALIKE, GAP_ANY = 0.6, 1.2   # … and so many times the larger one's own width: two alike (eyes), any two (an eye and an ear)
LEVEL = 0.35        # two alike stand level: their height differs by at most this share of their distance
LEAN = 1.0          # … any two by at most this (a head held askew); letters of two rows the reader missed lie further apart in height than across
MIDDLE = 0.27       # the point between them lies this near (a share of the width) to the shape's middle
ROW = 0.5           # a mark with this share of its height on the words' rows is beside them (♥ words ♥, “words”): no part of a drawing
NEXT = 1.1          # letters of one line stand at most this many letters apart: three such marks are a line, not a drawing …
TALL = 1.6          # … none of them taller (in a column: wider) than this many letters
WIDE = 0.4          # lines that fill less than this share of the reader's box: the box holds more than the words
DOT = (0.6, 1.5)    # a mark that fills this share of its box, no side longer than this x the other, is a dot
BY = 1.0            # what stands this near (in letters) to a line of the words belongs to it: a last short line, a mark, a tail
                    # (along the line: up to two letters off)


def _filled(m):
    import cv2
    n, lab = cv2.connectedComponents((~m).astype(np.uint8), connectivity=4)
    rim = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    return m | ~np.isin(lab, rim)


def _by_lines(at, big, own, boxes, edge, area):
    """The words by their lines. `at`: the boxes of all marks, `big`: their lengths, `own`: those in the words' boxes or letter mask,
    `edge` (HxW bool): the letter mask's ink that is one with the shape's outline, `area`: the marks' pixels -> (the marks that are words, for
    each of `boxes` the box of its lines; one without a line of three letters stays)."""
    ids = np.flatnonzero(own)
    if len(ids) < 3:
        return own, list(boxes)
    # (the letters' size: most marks are letters, or, of letters in several parts, one in four is a whole one; the way with more in line)
    got = [(_lines([at[i] for i in ids], size, (a,)), size, a) for size in (float(np.percentile(big[ids], q)) for q in (50, 75)) for a in (0, 1)]
    line, size, a = max(got, key=lambda g: len(g[0]))
    line = [int(ids[k]) for k in line]
    if not line:
        return own, list(boxes)
    if all(area[j] >= DOT[0] * w * h and max(w, h) <= DOT[1] * min(w, h) for j in line for w, h in ((at[j][2] - at[j][0], at[j][3] - at[j][1]),)):
        # (only the dots that end the line, "……": the size is that of the letters before them. With the dots' own size those letters were no
        # words: a dot between two of them and one beside them were two eyes then, and the narrow balloon was a face)
        mid, dot = (float(np.median(v)) for v in ([(at[j][1 - a] + at[j][3 - a]) / 2 for j in line], [big[j] for j in line]))
        over = [big[i] for i in ids if big[i] >= 2 * dot and at[i][1 - a] <= mid <= at[i][3 - a]]
        if over:
            size = float(np.median(over))
            line = sorted(set(line) | {int(ids[k]) for k in _lines([at[i] for i in ids], size, (a,))})

    def off(a, b):
        return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3], 0)
    near = {int(i) for i in ids if any(off(at[i], at[j]) <= BY * size for j in line)}
    go = list(near)
    for j in go:   # (the rest of a line: letters of many parts are no three alike; go grows while it is gone through)
        for i in ids:
            m, n = at[int(i)], at[j]
            if int(i) not in near and max(m[a] - n[a + 2], n[a] - m[a + 2]) <= 2 * size \
                    and 2 * (min(m[3 - a], n[3 - a]) - max(m[1 - a], n[1 - a])) >= m[3 - a] - m[1 - a]:
                near.add(int(i))
                go.append(int(i))
    out, keep = [], np.zeros_like(own)
    keep[list(near)] = True

    def mid_in(m, b):
        return b[0] <= (m[0] + m[2]) / 2 <= b[2] and b[1] <= (m[1] + m[3]) / 2 <= b[3]
    whose = {j: min(range(len(boxes)), key=lambda k: off(at[j], boxes[k])) for j in near}
    for k, b in enumerate(boxes):
        mine = [j for j in near if whose[j] == k or mid_in(at[j], b)]
        if any(j in line for j in mine):
            n = [float(f(at[j][e] for j in mine)) for f, e in ((min, 0), (min, 1), (max, 2), (max, 3))]
            if (n[2] - n[0]) * (n[3] - n[1]) >= WIDE * (b[2] - b[0]) * (b[3] - b[1]):   # (the box is right, but for a letter past its edge)
                n = [min(n[0], b[0] + 0.0), min(n[1], b[1] + 0.0), max(n[2], b[2] + 0.0), max(n[3], b[3] + 0.0)]
            else:   # (a letter that touches the outline is no mark of its own: the line goes on over it, two letters at most)
                e0, e1 = n[a] - 2 * size, n[a + 2] + 2 * size
                x0, y0, x1, y1 = (max(0, int(v)) for v in ((b[0], n[1], b[2], n[3]) if a == 0 else (n[0], b[1], n[2], b[3])))
                there = np.flatnonzero(edge[y0:y1 + 1, x0:x1 + 1].any(axis=a)) + (x0, y0)[a]
                for v in there[::-1]:
                    if max(e0, n[a] - size) <= v < n[a]:
                        n[a] = float(v)
                for v in there:
                    if n[a + 2] < v + 1 <= min(e1, n[a + 2] + size):
                        n[a + 2] = float(v + 1)
            out.append(n)
        else:   # (no line of its own: "No!", taken as the box says)
            out.append(list(b))
            keep[[int(i) for i in ids if mid_in(at[i], b)]] = True
    return keep, out


def marks(im, inb, words, boxes):
    """The marks inside the shape `inb` (HxW bool) that are none of its words (`words`: their letter mask, `boxes`: their boxes) and
    not joined to its outline: -> ([(x0, y0, x1, y1) …] on the page, the letters' size, the words' boxes by their lines), or None: no
    words, a tone, old paper."""
    import cv2
    ys, xs = np.nonzero(inb)
    if not len(ys) or not boxes:
        return None
    oy, ox = max(0, int(ys.min()) - 1), max(0, int(xs.min()) - 1)
    z = np.s_[oy:int(ys.max()) + 2, ox:int(xs.max()) + 2]
    sin, said, sub = _filled(np.pad(inb[z], 1))[1:-1, 1:-1], words[z].copy(), im[z].astype(np.int32)
    for x0, y0, x1, y1 in boxes:
        said[max(0, int(y0) - oy):max(0, int(y1) + 1 - oy), max(0, int(x0) - ox):max(0, int(x1) + 1 - ox)] = True
    high = max(4, int(0.5 * min(min(b[2] - b[0], b[3] - b[1]) for b in boxes)))
    ring = sin & ~said & (cv2.dilate(said.astype(np.uint8), np.ones((2 * high + 1, 2 * high + 1), np.uint8)) > 0)
    for on in ((ring, sin) if ring.sum() >= 50 else (sin,)):   # (the ground the words stand on: a map may hold more than one colour)
        px = sub[on] >> 4
        vals, cnt = np.unique((px[:, 0] << 8) | (px[:, 1] << 4) | px[:, 2], return_counts=True)
        v = int(vals[cnt.argmax()])
        near = np.abs(sub - np.array([v >> 8, (v >> 4) & 15, v & 15]) * 16 - 8).sum(axis=2) < 48
        if near[sin].mean() >= GROUND:   # (else the box went round the whole balloon and left only its outline: the holes in the letters
            break                        # were its "marks" then, two of them far apart its "eyes", and the balloon kept its old text)
    paper = np.median(sub[sin & near], axis=0) if (sin & near).any() else np.median(sub[sin], axis=0)
    ink = (np.abs(sub - paper).sum(axis=2) > INK) & sin
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    if n < 2:
        return None
    area, big = st[:, cv2.CC_STAT_AREA], np.maximum(st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT])
    k3 = np.ones((5, 5), np.uint8)
    edge = sin & (cv2.dilate(np.pad(~sin, 1, constant_values=True).astype(np.uint8), k3)[1:-1, 1:-1] > 0)
    own, rim = np.bincount(lab[said], minlength=n) >= 0.25 * area, np.bincount(lab[edge], minlength=n) > 0
    own[0], rim[0] = False, True
    at = [(int(s[0]) + ox, int(s[1]) + oy, int(s[0] + s[2]) + ox, int(s[1] + s[3]) + oy) for s in st]
    out = np.zeros_like(inb)
    out[z] = words[z] & rim[lab] & (lab > 0)
    if (own & ~rim & (area >= 8)).sum() > CROWD:
        return None
    own, boxes = _by_lines(at, big, own & ~rim & (area >= 8), boxes, out, area)
    letters = own & ~rim & (area >= 8)
    if not letters.any():
        letters = own & (area >= 8)
    if not letters.any():
        return None
    size = min(float(np.percentile(big[letters], 75)), max(min(b[2] - b[0], b[3] - b[1]) for b in boxes))
    free = np.flatnonzero(~own & ~rim & (big >= max(4, LEAST * size)) & (area >= max(12, 0.04 * size * size)))
    if len(free) > MOST:
        return None
    return [at[i] for i in free], size, boxes


def _lines(found, size, along=(0, 1)):
    """The marks that stand in a line of letters: three or more next to each other, about one size, level (along x: 0) or one under the
    other (along y: 1)."""
    line = set()
    for a in along:
        b, left = 1 - a, sorted(range(len(found)), key=lambda i: found[i][a])
        for i in left:
            run, end = [i], found[i]
            for j in left:
                m = found[j]
                if j in run or m[a] < end[a]:
                    continue
                over = min(m[b + 2], end[b + 2]) - max(m[b], end[b])
                hi, lo = max(m[b + 2] - m[b], end[b + 2] - end[b]), min(m[b + 2] - m[b], end[b + 2] - end[b])
                if m[a] - end[a + 2] <= NEXT * size and over >= 0.3 * lo and hi <= TALL * size:
                    run.append(j)
                    end = m
            if len(run) >= 3:
                line |= set(run)
    return line


def is_drawing(im, inb, words, boxes):
    """Is the shape `inb` a drawing with words on it, not a balloon: it holds two marks far apart besides them (the module's text).
    -> the words' boxes by their lines, or None."""
    got = marks(im, inb, words, boxes)
    if got is None or len(got[0]) < 2:
        return None
    found, size, boxes = got
    xs = np.flatnonzero(inb.any(axis=0))
    x0, w = int(xs[0]), int(xs[-1]) - int(xs[0]) + 1
    line = _lines(found, size)
    rows = [(b[1], b[3]) for b in boxes]

    def beside(m):
        return any(min(m[3], y1) - max(m[1], y0) >= ROW * (m[3] - m[1]) for y0, y1 in rows)
    free = [m for i, m in enumerate(found) if i not in line and not beside(m)]
    for i, a in enumerate(free):
        for b in free[i + 1:]:
            a_, b_ = (a, b) if a[0] <= b[0] else (b, a)
            (aw, ah), (bw, bh) = ((m[2] - m[0], m[3] - m[1]) for m in (a_, b_))
            dx, dy = (b_[0] + b_[2] - a_[0] - a_[2]) / 2, abs(b_[1] + b_[3] - a_[1] - a_[3]) / 2
            gap = b_[0] - a_[2]
            if dx < APART * w or gap < GAP * w or abs((a_[0] + a_[2] + b_[0] + b_[2]) / 4 - x0 - w / 2) > MIDDLE * w:
                continue
            alike = min(aw, bw) >= 0.6 * max(aw, bw) and min(ah, bh) >= 0.6 * max(ah, bh)
            if alike and dy <= LEVEL * dx and gap >= GAP_ALIKE * max(aw, bw) or dy <= LEAN * dx and gap >= GAP_ANY * max(aw, bw):
                return boxes
    return None


def _apart(u, box, block, sep):
    """The piece `u` of a balloon that is none -> its pieces off balloons: blocks closer than a line of letters stay one (words on the
    forehead and words on the chin are two), their words joined with `sep`."""
    left, out = [i for i in u["blocks"] if i in box], []
    if not left:
        return [dict(u, bubble=None)]
    while left:
        g = [left.pop(0)]
        for i in g:   # (g grows while it is gone through)
            for j in list(left):
                a, b = box[i], box[j]
                far = 0.8 * min(a[2] - a[0], a[3] - a[1], b[2] - b[0], b[3] - b[1])
                if block[j].get("inside") == i or block[i].get("inside") == j \
                        or max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3]) <= far:
                    g.append(j)
                    left.remove(j)
        out.append([i for i in u["blocks"] if i in g])
    new = []
    for g in out:
        v = dict(u, blocks=g, bubble=None, bbox=[f(box[i][k] for i in g) for f, k in ((min, 0), (min, 1), (max, 2), (max, 3))])
        v.pop("caption", None)
        if len(out) > 1:
            v["src"] = sep.join(w for w in (block[i].get("src") for i in g) if w)
            v["vertical"] = all(block[i].get("vertical") for i in g)
        new.append(v)
    return new


def look(lay, im_np, blab, tlab, name):
    """take_back for the page `name`; when it fails, the page stays as it was found and an event names the error (the app logs it).
    -> take_back's four, then the error's class name or None."""
    try:
        return (*take_back(lay, im_np, blab, tlab), None)
    except Exception as e:   # noqa: BLE001 - (take_back changes nothing of what it is given)
        emit(drawn_error=e.__class__.__name__, name=name)
        return lay, blab, tlab, 0, e.__class__.__name__


def take_back(lay, im_np, blab, tlab):
    """The layout and the balloon map with the balloons that are drawings (is_drawing) taken back: the balloon stays in the list, marked
    "drawn" (the other balloons keep their numbers: the map and the layout are two files), off the map and without pieces; its pieces stand
    at their words' place, off balloons, and the letter mask `tlab` (labels) loses the eyes and the mouth it held.
    -> (layout, balloon map, letter mask, how many): the given ones when there is none."""
    bubbles, blocks = lay.get("bubbles") or [], lay.get("blocks") or []
    if not bubbles or blab is None or tlab is None or im_np is None:
        return lay, blab, tlab, 0
    gone, own = set(), {}
    for bi in range(min(len(bubbles), 250)):
        mine = [b for b in blocks if b.get("bubble") == bi]
        inb = blab == bi + 1 if mine else None
        if mine and inb.any():
            got = is_drawing(im_np[:, :, :3], inb, np.isin(tlab, [b["id"] for b in mine]), [b["bbox"] for b in mine])
            if got:
                gone.add(bi)
                own.update({b["id"]: box for b, box in zip(mine, got)})
    if not gone:
        return lay, blab, tlab, 0
    tlab = np.array(tlab)
    for i, (x0, y0, x1, y1) in own.items():
        by = 0.25 * min(x1 - x0, y1 - y0)
        z = np.s_[max(0, int(y0 - by)):int(y1 + by) + 1, max(0, int(x0 - by)):int(x1 + by) + 1]
        kept = tlab[z] == i
        tlab[tlab == i] = 0
        tlab[z][kept] = i
    blocks = [dict(b, bbox=[round(float(v), 1) for v in own[b["id"]]]) if b["id"] in own else b for b in blocks]
    box, block = {b["id"]: b["bbox"] for b in blocks}, {b["id"]: b for b in blocks}
    from . import detect, ground
    units, off, sep = [], [], detect._join_sep(lay.get("src"))
    for u in lay.get("units") or []:
        mine = _apart(u, box, block, sep) if u.get("bubble") in gone else [u]
        off += mine if mine[0] is not u else []
        units += mine
    if len(units) > len(lay.get("units") or []):
        units = [dict(u, id=i) for i, u in enumerate(units, 1)]   # (numbered in reading order, as detect.build_units does)
        off = [u for u in units if u.get("bubble") is None and any(u["blocks"] == v["blocks"] for v in off)]
    lab = np.where(np.isin(blab, [bi + 1 for bi in gone]), 0, blab).astype(np.asarray(blab).dtype)
    ground.mark(im_np, off, tlab, lab)
    return dict(lay, units=units, blocks=[dict(b, bubble=None) if b.get("bubble") in gone else b for b in blocks],
                bubbles=[dict(b, drawn=True) if bi in gone else b for bi, b in enumerate(bubbles)]), lab, tlab, len(gone)
