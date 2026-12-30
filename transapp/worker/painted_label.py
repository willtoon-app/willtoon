# SPDX-License-Identifier: AGPL-3.0-only
"""🔒 Letters on a painted label: a tag, a banner, a bottle's label, drawn at a slant or bent, with light and shadow on it. When the text finder
gives such words their whole box, the eraser model got label and all, and painted what lies behind over it: the label was gone, and the new
words stood on bare art. A label is paper: here its letters alone are found, and painted over with the paper right beside them.

The shading is taken off first (each place against the lightest close by), so a label in half shadow is as even as a white one. Then one line
of marks of one size is looked for, straight or bent; followed past a box that lies too low; an icon beside the words (filled with another
colour than the paper) ends it. Sure only when the marks are about as many as the letters read, the ground between them is one even paper,
nothing of the drawing runs through them, no letter is left standing beside them or elsewhere in the box, and the paper is more than an
edge drawn round the letters. Else None: the text is erased as ever.

  letters(im, tm, text, others)   the words of one text mask
"""
import numpy as np

from .common import dilate

FAINT = 0.72        # the darkest of the box is lighter than this share of its paper: too faint to tell
EVEN = 0.8          # paper: lighter than this share of the paper round it ...
EVEN_PART = 0.93    # ... on so much of the ground between and right round the letters
OTHER_FILL = 0.03   # a colour (its shares of red, green and blue) so far from the paper's is not the paper's
OTHER_PART = 0.12   # so much of the ground may be of another colour
ROUGH = 0.09        # ink left between the letters and ink cut off at their edge, in shares of the letters
LEFT = 0.05         # so much ink of smaller marks left in the box, in shares of the letters: words are left there
SMALL = 8           # a box as low as this has no letters one can tell from specks
HUGS = 0.6          # so few of the places a bit off the letters have the paper: it may be only an edge round them ...
FLAT = 14           # ... and is one, when it is of one colour (sum over R, G, B); a painted label has light, shadow and grain
LONGEST = 30        # more letters than this don't stand in one line on a label
WIDEST = 700_000    # a window of more pixels isn't a label
CUTS = (0.5, 8), (0.5, 4), (0.35, 8), (0.35, 4)   # how dark a letter begins (0 ink, 1 paper), how its pixels hang together: letters that touch come apart


def letters(im, tm, text, others=None, told=None):
    """The letters alone of the words `text`, whose text mask `tm` is their whole box, on a painted label of the picture `im`.
    `others`: the text masks of the other words (HxW bool). `told`: a list that gets what each try measured, or why not.
    -> (window, in it: the letters, what goes with them, the picture without them), or None: not sure."""
    import cv2
    told = [] if told is None else told
    read = [c for c in text or "" if c.isalnum()]
    signs = [c for c in text or "" if not c.isspace()]
    pts = np.argwhere(tm)
    if not 3 <= len(read) <= LONGEST or len(pts) < 30:
        told.append("few")
        return None
    (_, _), (w, h), _ = cv2.minAreaRect(pts[:, ::-1].astype(np.float32))
    asia = any(ord(c) > 0x2E80 for c in read)
    best = None
    for rows in (1, 2):
        tall = min(w, h) / rows
        if tall < SMALL:
            break
        k = int(np.clip(0.4 * tall, 4, 60)) | 1
        m = 3 * k + int(tall)
        y0, x0 = np.maximum(pts.min(axis=0) - m, 0)
        y1, x1 = np.minimum(pts.max(axis=0) + m + 1, tm.shape)
        z = np.s_[y0:y1, x0:x1]
        if (y1 - y0) * (x1 - x0) > WIDEST:
            told.append("wide")
            continue
        a, t = im[z].astype(np.float32), tm[z]
        ground = cv2.morphologyEx(a, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        ground = np.maximum(cv2.GaussianBlur(ground, (0, 0), k / 4), 8)
        share = np.minimum(a / ground, 1).mean(axis=2)          # (the shading taken off: 1 = paper)
        deep = float(np.percentile(share[t], 4))
        if deep > FAINT:
            told.append(f"faint {deep:.2f}")
            continue
        hue = a / np.maximum(a.sum(axis=2, keepdims=True), 1)
        for cut, conn in CUTS:
            n, lab, st, _ = cv2.connectedComponentsWithStats((share < deep + cut * (1 - deep)).astype(np.uint8), connectivity=conn)
            big, pitch = np.maximum(st[:, 2], st[:, 3]), max(w, h) / len(read)
            part = np.bincount(lab[dilate(t, max(1, int(0.15 * tall)))], minlength=n) / np.maximum(st[:, 4], 1)
            can = (part >= 0.6) & (st[:, 4] >= 5) & (big >= 0.5 * pitch) & (big <= min(2.5 * pitch, 1.3 * tall))
            can[0] = False
            sizes, tried = big[can].astype(float), []
            if not len(sizes):
                told.append(f"[{rows} {cut} {conn}] no marks")
            for s in sorted(set(sizes), key=lambda s: -((sizes >= 0.75 * s) & (sizes <= 1.33 * s)).sum()):
                if len(tried) == 2:
                    break
                size = float(np.median(sizes[(sizes >= 0.75 * s) & (sizes <= 1.33 * s)]))
                if any(0.8 < size / q < 1.25 for q in tried):
                    continue
                tried.append(size)
                ids = np.flatnonzero(can & (big >= 0.6 * size) & (big <= 1.6 * size))
                got, why = _line(a, hue, share, t, deep, lab, st, ids, size, (len(read), len(signs), asia), max(w, h),
                                 None if others is None else others[z])
                told.append(f"[{rows} {cut} {conn}] {why}")
                if got is not None and (best is None or got[0] < best[0]):
                    best = (got[0], (z,) + got[1:])
                    if got[0] <= 0.02:
                        return best[1]
    return best[1] if best else None


def _line(a, hue, share, t, deep, lab, st, ids, size, many_read, wide, others):
    """The line of letters through the marks `ids` of the map `lab` (`st` its boxes), which are about `size` high. `a`: the window as floats, `hue`
    its colours without their lightness, `share` its lightness against the paper round each place, `deep` the ink's; `t`: the box in it, `wide`
    its long side; `many_read`: the letters read, the same with their signs, is it a script of whole squares.
    -> ((how rough, letters, what goes with them, the window without them), its measures) or (None, why not)."""
    import cv2
    least, most, asia = many_read
    n, area, big = len(st), st[:, 4], np.maximum(st[:, 2], st[:, 3])
    if len(ids) < 2:
        return None, "one mark"
    half = share < (1 + deep) / 2
    yy, xx = np.mgrid[:t.shape[0], :t.shape[1]]
    flat = lab.ravel()

    def span(v, by, m):
        lo, hi = np.full(m, np.inf), np.full(m, -np.inf)
        np.minimum.at(lo, by, v)
        np.maximum.at(hi, by, v)
        return lo, hi

    # the line they stand on, straight or bent; marks off it go, marks on it past the box come (the box may lie too low or cut a letter off)
    for turn in range(9):
        at = np.isin(lab, ids)
        p = np.argwhere(at)[:, ::-1].astype(float)
        o = p.mean(axis=0)
        v = np.linalg.svd(p - o, full_matrices=False)[2][0]
        u = v if (v[0] if abs(v[0]) >= abs(v[1]) else v[1]) > 0 else -v
        s, d = (p - o) @ u, (p - o) @ np.array([-u[1], u[0]])
        fit = np.polyfit(s, d, 2 if np.ptp(s) >= 5 * size else 1)
        al = (xx - o[0]) * u[0] + (yy - o[1]) * u[1]
        ac = (yy - o[1]) * u[0] - (xx - o[0]) * u[1] - np.polyval(fit, al)
        inside = np.bincount(flat, weights=(np.abs(ac) <= 0.72 * size + 0.5).ravel(), minlength=n) / np.maximum(area, 1)
        lo, hi = span(al.ravel(), flat, n)
        keep = inside[ids] >= 0.85
        if turn < 3 and not keep.all() and keep.sum() >= 2:
            ids = ids[keep]
            continue
        new = (inside >= 0.95) & (area >= 5) & (np.maximum(lo[ids].min() - hi, lo - hi[ids].max()) <= 1.3 * size)
        new &= (np.maximum(hi - lo, big) >= 0.5 * size) & (hi - lo <= 1.2 * size * most)
        new[0] = False
        new[ids] = False
        if not new.any():
            break
        ids = np.concatenate([ids, np.flatnonzero(new)])
    ids = ids[inside[ids] >= 0.85]
    if len(ids) < 2:
        return None, "no line"
    # how tall they stand on it: the strip
    c0, c1 = np.percentile(ac[np.isin(lab, ids)], (2, 98))
    ac, tall = ac - (c0 + c1) / 2, c1 - c0 + 1
    if not 0.7 * size <= tall <= 1.7 * size:
        return None, f"tall {tall:.0f} of {size:.0f}"
    core, strip = np.abs(ac) <= tall / 2, np.abs(ac) <= tall / 2 + max(1, 0.12 * tall)
    free = core & (share > EVEN) & (al >= lo[ids].min()) & (al <= hi[ids].max())
    if free.sum() < 10:
        return None, "no paper"
    paper = np.median(hue[free], axis=0)

    def filling(at):          # the colour inside a mark's own outline
        hull = np.zeros(t.shape, np.uint8)
        cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(at)[:, ::-1].astype(np.int32)), 1)
        q = (hull > 0) & ~half
        return np.median(hue[q], axis=0) if q.sum() >= 4 else None

    def odd(c, beside):          # an icon: filled with another colour than the paper; the shading only drifts from letter to letter
        beside = [b for b in beside if b is not None and np.abs(b - paper).max() <= OTHER_FILL][:2]
        return c is not None and np.abs(c - paper).max() > OTHER_FILL and (not beside or np.abs(c - np.mean(beside, axis=0)).max() > OTHER_FILL)

    marks = []
    for i in ids[np.argsort(lo[ids])]:
        if marks and lo[i] < marks[-1][1] - 0.5:
            marks[-1] = (marks[-1][0], max(marks[-1][1], hi[i]), marks[-1][2] + [i])
        else:
            marks.append((lo[i], hi[i], [i]))
    marks = [q + (filling(np.isin(lab, q[2])),) for q in marks]
    icons, wall = 0, [-np.inf, np.inf]
    for back in (0, 1):
        while len(marks) > 1:
            row = marks[::-1] if back else marks
            if not odd(row[0][3], [q[3] for q in row[1:]]):
                break
            icon = marks.pop(-1 if back else 0)
            wall[back], icons = icon[0] if back else icon[1], icons + 1
    s0, s1 = marks[0][0], max(q[1] for q in marks)
    # letters past the ends, also one that touches the label's edge: taken as far as the strip goes; a line of the drawing ends it
    m, cl, cs, _ = cv2.connectedComponentsWithStats((half & strip).astype(np.uint8), connectivity=8)
    _, whole, ws, _ = cv2.connectedComponentsWithStats(half.astype(np.uint8), connectivity=8)
    wbig = np.maximum(ws[:, 2], ws[:, 3])
    wbig[0] = 0
    p0, p1 = span(al.ravel(), cl.ravel(), m)
    q0, q1 = span(ac.ravel(), cl.ravel(), m)
    real = cs[:, 4] >= 4
    real[0] = False
    rim, broken = tall / 2 + 0.06 * tall, False

    def letters_in(s0, s1):          # (which pieces are letters, and for how many they stand: some run together)
        used = np.flatnonzero(real & (p0 >= s0 - 1) & (p1 <= s1 + 1) & (np.maximum(p1 - p0, q1 - q0) >= 0.4 * size))
        return used, sum(max(1, round((p1[i] - p0[i]) / (tall * (1 if asia else 0.75)))) for i in used)

    for back in (0, 1):
        for _ in range(most):
            hit = real & ((p1 > s1 + 0.5) & (p1 <= wall[1] + 0.5) & (p0 - s1 <= 1.1 * size) if back else (p0 < s0 - 0.5) & (p0 >= wall[0] - 0.5) & (s0 - p1 <= 1.1 * size))
            if not hit.any():
                break
            j = np.flatnonzero(hit)[np.argmin((p0 - s1 if back else s0 - p1)[hit])]
            at = cl == j
            edge = p1[j] - p0[j] < 0.35 * size and (wbig[np.unique(whole[at])] > 1.8 * size).any() or q0[j] < -rim and q1[j] > rim
            broken |= bool(edge and (p0[j] - s1 if back else s0 - p1[j]) < 0.3 * size)
            if edge or odd(filling(at), [q[3] for q in (marks[::-1] if back else marks)]):
                break
            if p1[j] - p0[j] > 1.5 * size:
                return None, "a letter hangs on the drawing"
            if letters_in(s0, s1)[1] >= most:          # (all are there: what comes now is a crumb of the drawing, or an icon's pieces were counted)
                if q1[j] - q0[j] >= 0.6 * tall:
                    return None, "more marks than letters"
                break
            s0, s1 = min(s0, p0[j]), max(s1, p1[j])
    ext = (al >= s0 - 1) & (al <= s1 + 1)
    used, many = letters_in(s0, s1)
    long_ = (s1 - s0) / tall / most
    head = f"size {size:.0f} tall {tall:.0f} {many}/{least}-{most} long {long_:.2f} box {(s1 - s0) / wide:.2f} icons {icons}"
    if not 0.7 * least <= many <= (5 if asia else 1.4) * most + 1 or not 0.35 <= long_ <= 1.5 or (s1 - s0) < 0.55 * wide:
        return None, head
    if broken and many < least:
        return None, head + ", perhaps a letter on the border"
    letters = half & core & ext
    letters |= half & strip & ext & dilate(letters, 1)
    ink = letters.sum()
    if letters[dilate(t, max(2, int(0.25 * tall)))].sum() < 0.6 * ink:
        return None, head + ", off the box"
    if others is not None and (letters & others).sum() > 0.02 * ink:
        return None, head + ", another text's"
    took = np.zeros(m, bool)
    took[used] = True
    over = (half & core & ext & ~took[cl]).sum() / ink                      # (crumbs between the letters: drawing)
    cutoff = (half & dilate(letters, 1) & ~letters).sum() / ink             # (ink that goes on past the strip)
    bare = strip & ext & ~dilate(letters, 1)
    if bare.sum() < 0.2 * ink:
        return None, head + ", no bare paper"
    clean = float((share[bare] > EVEN).mean())
    other = float((np.abs(hue[bare] - paper).max(axis=1) > OTHER_FILL).mean())
    thick = cv2.distanceTransform(letters.astype(np.uint8), cv2.DIST_L2, 3).max()
    tones = np.ptp([np.median(share[lab == i]) for i in ids])
    head += f" over {over:.2f} cut {cutoff:.2f} paper {clean:.2f} other {other:.2f} thick {thick:.1f} tones {tones:.2f}"
    if over + cutoff > ROUGH or clean < EVEN_PART or other > OTHER_PART or thick > 0.2 * tall + 1 or tones > 0.35:
        return None, head
    # a letter left standing beside them (the line bends more than was followed): better none than half
    near = cv2.dilate((letters & ((al <= s0 + size) | (al >= s1 - size))).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(0.8 * size) + 1,) * 2)) > 0
    for i in np.flatnonzero((area >= 0.35 * ink / max(1, many)) & (big >= 0.5 * size) & (big <= 1.7 * size)):
        at = lab == i
        if i and letters[at].mean() < 0.85 and near[at].mean() > 0.5 and not odd(filling(at), [q[3] for q in (marks if al[at].mean() < (s0 + s1) / 2 else marks[::-1])]):
            q = dilate(at, 2) & ~half
            if q.any() and (np.abs(hue[q] - paper).max(axis=1) <= OTHER_FILL).mean() > 0.8 and (share[q] > EVEN).mean() > 0.6:
                return None, head + ", one left beside"
    e0, e1 = span(al.ravel(), whole.ravel(), len(ws))
    f0, f1 = span(ac.ravel(), whole.ravel(), len(ws))

    def part_in(at):          # (of each mark: how much of it is there)
        return np.bincount(whole.ravel(), weights=at.ravel(), minlength=len(ws)) / np.maximum(ws[:, 4], 1)

    # the tail of a letter that hangs out of the strip
    letters |= ((part_in(letters) >= 0.6) & (wbig > 0) & (f1 - f0 <= 2.2 * tall))[whole]
    # dots and accents over or under them, past the strip: small marks close by, or in the box, with nothing but the label's paper round them
    dot = (wbig > 0) & (wbig <= 0.45 * size) & (e0 >= s0 - 1) & (e1 <= s1 + 1) & ((f0 < -tall / 2) | (f1 > tall / 2))
    dot &= (f0 >= -0.95 * tall) & (f1 <= 0.95 * tall) | (part_in(t) >= 0.6)
    mine = dilate(letters, max(2, int(0.35 * size)))
    for i in np.flatnonzero(dot):
        x, y, w, h = ws[i, :4]
        c = np.s_[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4]
        at = whole[c] == i
        if others is not None and others[c][at].mean() > 0.5 and not (mine[c] & at).any():
            continue
        q = dilate(at, 3) & ~dilate(half[c], 1)
        if q.any() and (share[c][q] > EVEN).mean() > 0.8 and (np.abs(hue[c][q] - paper).max(axis=1) <= 2 * OTHER_FILL).mean() > 0.8:
            letters[c] |= at
    go = dilate(letters, 1)
    go |= dilate(go, 1) & (share < 0.93)
    # words of the box that this line doesn't take in (a second line, a sign that stands apart): better none than a part
    _, rest, rs, _ = cv2.connectedComponentsWithStats((half & ~go).astype(np.uint8), connectivity=8)
    big = np.maximum(rs[:, 2], rs[:, 3])
    left = 0
    for i in np.flatnonzero((big >= 0.35 * tall) & (big <= 4 * tall) & (rs[:, 4] >= 4)):
        x, y, w, h = rs[i, :4]
        c = np.s_[max(0, y - 4):y + h + 4, max(0, x - 4):x + w + 4]
        at = rest[c] == i
        if not i or t[c][at].mean() < (0.6 if big[i] <= 1.8 * tall else 0.9) or others is not None and others[c][at].mean() > 0.5 or np.ptp(ac[c][at]) < 0.5 * min(tall, big[i]):
            continue          # (off the box, another text's, or a flat stroke along the line: drawing)
        q = dilate(at, 3) & ~dilate(half[c], 1)
        if q.any() and ((share[c][q] > EVEN) & (np.abs(hue[c][q] - paper).max(axis=1) <= 2 * OTHER_FILL)).mean() >= 0.8 and not odd(filling(rest == i), []):
            left += rs[i, 4]
            if big[i] >= 0.7 * tall or left > LEFT * ink:   # (small ones too: an ornament taken for a letter makes the line taller than its letters; and big ones: the line can be the small row under them)
                return None, head + ", words left in the box"
    # the tips of other words' letters that reach into this box: theirs doesn't have them
    if others is not None:
        theirs = (part_in(others) >= 0.3) & (wbig > 0) & (wbig <= 1.8 * size)
        go |= dilate(theirs[whole] & t & ~others, 1) & t & ~others & (share < 0.93)
    # the paint: the bare paper right beside, from further off only where there is none
    free = (share > EVEN) & ~go & (np.abs(ac) <= 0.9 * tall) & (al >= s0 - tall) & (al <= s1 + tall) & (np.abs(hue - paper).max(axis=2) <= 2 * OTHER_FILL)
    paint, have = np.repeat(np.median(a[bare], axis=0)[None, None], t.shape[0], 0).repeat(t.shape[1], 1).astype(np.float32), np.zeros(t.shape, bool)
    for sig in (0.25 * tall, 0.6 * tall, 1.2 * tall):
        wgt = cv2.GaussianBlur(free.astype(np.float32), (0, 0), sig)
        now = (wgt > 0.05) & ~have
        paint[now] = (cv2.GaussianBlur(a * free[..., None], (0, 0), sig) / np.maximum(wgt, 1e-6)[..., None])[now]
        have |= now
    go |= dilate(go, 2) & (a.sum(axis=2) - paint.sum(axis=2) > 9) & (True if others is None else ~others)   # (the light ring a JPEG has round them)
    # an edge drawn round the letters ends at one distance from them, and is of one colour
    dist = cv2.distanceTransform((~letters).astype(np.uint8), cv2.DIST_L2, 5)
    off = np.abs(a - paint).sum(axis=2) <= 45
    hugs = float(off[np.abs(dist - max(4, 0.6 * tall)) <= 0.7].mean())
    by = a[(dist > 2) & (dist <= max(3, 0.25 * tall)) & bare]
    flat = float(np.percentile(np.abs(by - np.median(by, axis=0)).sum(axis=1), 75)) if len(by) else 0
    head += f" beyond {hugs:.2f} flat {flat:.0f}"
    if hugs < HUGS and flat <= FLAT:
        return None, head + ", an edge round the letters"
    return (over + cutoff, letters, go, np.clip(paint + 0.5, 0, 255).astype(np.uint8)), "YES " + head
