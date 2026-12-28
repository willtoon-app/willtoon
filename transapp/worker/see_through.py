# SPDX-License-Identifier: AGPL-3.0-only
"""🔒 Balloons a drawing shines through (a pale tint laid over the picture, no outline as a rule). Their paper is no one colour: the eraser
model got the text's whole box, so the pale face behind the words went with them or came back as scribbles; and the rest of such a page
took the whole panel for the balloon. What helps: the tint makes everything under it paler, so within the balloon's own shape a mark as
dark as the letters is a letter, and everything paler is the drawing.

  shines(im, at)        does a drawing shine through at the place `at`?
  shape(im, box, ...)   the balloon's own shape round the words' box
  balloon(im, tm, ...)  both together: the see-through balloon round the words, or None
  letters(im, tm, ...)  the letters alone of words in such a balloon
  take(lay, im, ...)    such balloons on the page's map, each with its own shape, for the words that stand in them
  plain(clean, lay, ..) the erased page as the letterer measures ink in it: without what shines through
"""
import numpy as np

OFF = 24        # this far (sum over R, G, B) off the tint's colour is a drawing under it, faint as it may be
GRAIN = 8, 3    # more than this off its neighbours, on the average or in the middle: a scan's grain, no tint
WHITE = 250     # paper as white as this is no tint: over a picture darker than itself a see-through white comes out darker
# (each for an even picture, a grainy one (a scan, a coarse JPEG), and where it must be beyond doubt)
RIM = 0.6, 0.6, 0.85        # the step to something paler goes along at least this share of the rim
LINED = 0.45, 0.25, 0.25    # a dark line along more of the rim is a drawn outline (a head's outline or a panel's frame crosses it here and there)
SAME = 0.7      # the balloon the map gives and the see-through one share at least this much of both: the map has it already; less: it is the panel, or a part
ASIDE = 0.08    # words off balloons stand in the middle of theirs: further off than this share of its width or height, the shape is a side of it, or a light
                # part of the drawing, and the new words, set in its middle, would leave the old ones' place (words read on real pages: 0.076 at most)
INK = 0.36      # on the way from the letters' ink (0) to the tint (1): a letter's mark is nearer than this, what shines through is not


def _ball(k):
    import cv2
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))


def _grown(m, k):
    import cv2
    return cv2.dilate(m.astype(np.uint8), _ball(k)) > 0


def _window(at, past, shape):
    ys, xs = np.flatnonzero(at.any(axis=1)), np.flatnonzero(at.any(axis=0))
    return np.s_[max(0, ys[0] - past):min(shape[0], ys[-1] + 1 + past), max(0, xs[0] - past):min(shape[1], xs[-1] + 1 + past)]


def _tint(sub, clear):
    """The most frequent colour among the pixels `clear` (R, G, B)."""
    q = sub[clear] >> 3
    key = (q[:, 0] << 10) | (q[:, 1] << 5) | q[:, 2]
    v, n = np.unique(key, return_counts=True)
    return np.median(sub[clear][key == v[n.argmax()]], axis=0)


def shines(im, at):
    """Does a drawing shine through where words stand (`at`: HxW bool, their box within their balloon)? Beside the letters there lie patches or
    lines of another colour, paler than the letters: not a scan's grain, not a letter's soft edge. -> False, True, or "grainy": yes, on a picture with
    some grain."""
    import cv2
    if at.sum() < 50:
        return False
    z = _window(at, 4, at.shape)
    crop = np.ascontiguousarray(im[z])
    sub = crop.astype(np.int32)
    clear = at[z] & ~_grown(sub.mean(axis=2) < 110, 3)
    if clear.sum() < 50:
        return False
    rough = np.abs(sub - cv2.medianBlur(crop, 3).astype(np.int32)).sum(axis=2)[clear]
    middle = float(np.median(rough))
    if rough.mean() > GRAIN[0] or middle > GRAIN[1]:
        return False
    off = clear & (np.abs(sub - _tint(sub, clear)).sum(axis=2) > OFF)
    if off.sum() < max(40, 0.01 * clear.sum()):
        return False
    st = cv2.connectedComponentsWithStats(off.astype(np.uint8), connectivity=8)[2][1:]
    if not ((st[:, 4] >= 25) & (np.maximum(st[:, 2], st[:, 3]) >= 12)).any():
        return False
    return "grainy" if middle >= 2 or rough.mean() >= 3 else True


def shape(im, box, doubt=0, own=None, tell=None):
    """The shape of the see-through balloon round the words' `box` (x0, y0, x1, y1) -> HxW bool, or None: no such balloon found. The tint's colour
    round the words, closed over what shines through faintly; its hull (a head under the tint is a bay in it); and all along the hull's rim a
    step from the picture to something paler, without a drawn line: a balloon with an outline is an ordinary one. `own`: the balloon of the map,
    looked at in the same way (on a painted page the tint has no one colour); the one with the clearer rim counts. `doubt`: which of the limits RIM, LINED."""
    import cv2
    H, W = im.shape[:2]
    x0, y0, x1, y1 = [int(v) for v in box]
    w, h = x1 - x0, y1 - y0
    m = int(1.3 * max(w, h)) + 20
    z = np.s_[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)]
    sub = im[z].astype(np.int32)
    inbox = np.zeros(sub.shape[:2], bool)
    inbox[y0 - z[0].start:y1 - z[0].start, x0 - z[1].start:x1 - z[1].start] = True
    dark = sub.mean(axis=2) < 110
    clear = inbox & ~_grown(dark, 3)
    if clear.sum() < 50:
        return None
    tint = _tint(sub, clear)
    if tint.min() >= WHITE:
        return None
    near = np.abs(sub - tint).sum(axis=2) <= OFF
    near |= _grown(dark & _grown(inbox, 6), 3) & _grown(inbox, 8)   # (the letters)
    shut = cv2.morphologyEx(near.astype(np.uint8), cv2.MORPH_CLOSE, _ball(3))
    k = max(3, int(0.04 * min(w, h)) + 3)
    core = cv2.erode(shut, _ball(k))
    n, lab = cv2.connectedComponents(core, connectivity=4)
    on = np.bincount(lab[inbox], minlength=n)
    on[0] = 0
    may = []
    if on.max(initial=0) >= 20:
        may.append(_pale_inside(sub, cv2.dilate((lab == on.argmax()).astype(np.uint8), _ball(k)) & shut, doubt, tell))
    if own is not None and own[z].sum() == own.sum() and (own[z] & inbox).sum() >= 0.6 * inbox.sum():
        may.append(_pale_inside(sub, own[z].astype(np.uint8), doubt, tell))
    may = [m for m in may if m is not None]
    if not may:
        return None
    got = np.zeros((H, W), bool)
    got[z] = max(may, key=lambda m: m[1])[0]
    return got


def _ellipse(pts):
    """The ellipse through the points `pts` (Nx2, 20 or more): fitted anew to those nearest to it, so that a side the ground's edge cut straight does
    not pull it in. -> as cv2.fitEllipse."""
    import cv2
    pts = np.round(pts).astype(np.float32)
    fit = cv2.fitEllipse(pts)
    for _ in range(4):
        (cx, cy), (w, h), turn = fit
        if not np.isfinite([cx, cy, w, h, turn]).all() or min(w, h) <= 1:
            break
        t = np.deg2rad(turn)
        u, v = (pts[:, 0] - cx) * np.cos(t) + (pts[:, 1] - cy) * np.sin(t), (pts[:, 1] - cy) * np.cos(t) - (pts[:, 0] - cx) * np.sin(t)
        off = np.abs(np.hypot(2 * u / w, 2 * v / h) - 1) * min(w, h) / 2
        near = off <= max(2.0, np.percentile(off, 70))
        if near.sum() < 20:
            break
        fit = cv2.fitEllipse(pts[near])
    return fit


def _pale_inside(sub, reg, doubt, tell=None):
    """-> (the balloon the region `reg` belongs to: its hull, or the ellipse through it; how much of its rim is a step to something paler), or None:
    its rim is not that of a see-through one."""
    import cv2
    c = max(cv2.findContours(reg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    hull = cv2.convexHull(c)
    if len(hull) < 5:
        return None
    # (points on the hull, every 4 px, each with the way out)
    pts = []
    for (px, py), (qx, qy) in zip(hull[:, 0], np.roll(hull[:, 0], -1, axis=0)):
        d = max(1, int(np.hypot(qx - px, qy - py) / 4))
        pts += [(px + (qx - px) * t / d, py + (qy - py) * t / d, qy - py, px - qx) for t in range(d)]
    p = np.array(pts, float)
    out = p[:, 2:] / np.maximum(np.hypot(p[:, 2], p[:, 3]), 1e-6)[:, None]
    out *= np.sign(((p[:, :2] - p[:, :2].mean(axis=0)) * out).sum(axis=1))[:, None]

    def at(r):
        q = np.round(p[:, :2] + r * out).astype(int)
        ok = (q[:, 0] >= 0) & (q[:, 0] < sub.shape[1]) & (q[:, 1] >= 0) & (q[:, 1] < sub.shape[0])
        q = np.clip(q, 0, [sub.shape[1] - 1, sub.shape[0] - 1])
        return sub[q[:, 1], q[:, 0]].astype(float), ok
    (a, ok1), (b, ok2) = at(-6), at(6)
    rim = ok1 & ok2 & (np.abs(a - b).sum(axis=1) >= 18) & (a.mean(axis=1) > b.mean(axis=1))
    along = {r: at(r)[0].mean(axis=1) for r in (*range(-5, 11), 14)}   # (a line up to 6 px wide, one up to 12)
    line = (np.min([along[r] for r in range(-5, 6)], axis=0) < np.minimum(a.mean(axis=1), b.mean(axis=1)) - 30) \
        | (np.min([along[r] for r in range(11)], axis=0) < np.minimum(a.mean(axis=1), along[14]) - 30)
    filled = np.zeros(sub.shape[:2], np.uint8)
    cv2.drawContours(filled, [c], -1, 1, -1)
    solid = filled.sum() / max(1.0, cv2.contourArea(hull))
    if tell is not None:
        tell.update(solid=round(float(solid), 2), rim=round(float(rim.mean()), 2), line=round(float(line.mean()), 2))
    if solid < 0.7 or rim.mean() < RIM[doubt] or line.mean() > LINED[doubt]:
        return None
    one = np.zeros(sub.shape[:2], np.uint8)
    cv2.fillConvexPoly(one, hull, 1)
    fit = _ellipse(p[rim][:, :2]) if rim.sum() >= 20 else ((0, 0), (0, 0), 0)
    if np.isfinite([*fit[0], *fit[1], fit[2]]).all() and 0 < min(fit[1]) and max(fit[1]) <= 2 * max(sub.shape[:2]):
        # (a balloon is round: where a head's edge cut the hull short, the ellipse through its rim goes on)
        e = np.zeros(sub.shape[:2], np.uint8)
        cv2.ellipse(e, fit, 1, -1)
        q = np.round(p[rim][:, :2]).astype(int)
        q = q[(q[:, 0] >= 0) & (q[:, 0] < e.shape[1]) & (q[:, 1] >= 0) & (q[:, 1] < e.shape[0])]
        off = np.maximum(cv2.distanceTransform(e, cv2.DIST_L2, 3), cv2.distanceTransform(1 - e, cv2.DIST_L2, 3))[q[:, 1], q[:, 0]]
        if (one & e).sum() >= 0.9 * one.sum() and e.sum() <= 1.35 * one.sum() and np.percentile(off, 75) <= max(5, 0.05 * min(np.ptp(q, axis=0))):
            one = e
    return one > 0, float(rim.mean())


def balloon(im, tm, own=None, strict=False, tell=None):
    """The see-through balloon round the words whose box is `tm` (HxW bool): its shape, or None: none, or nothing shines through it beside the words
    (their box can reach past a plain balloon over the drawing). `own`: the balloon the map gives them, often the whole panel. `strict`: only one
    that is beyond doubt, with all of the box in it."""
    through = shines(im, tm if own is None else tm & own)
    if not through:
        return None
    ys, xs = np.flatnonzero(tm.any(axis=1)), np.flatnonzero(tm.any(axis=0))
    ball = shape(im, (xs[0], ys[0], xs[-1] + 1, ys[-1] + 1), 2 if strict else int(through == "grainy"), own, tell)
    if ball is None or strict and (tm & ball).sum() < 0.9 * tm.sum():
        return None
    z, inner = _window(tm, 8, tm.shape), np.zeros(tm.shape, bool)
    inner[z] = tm[z] & ~_grown(~ball[z], 4)
    if not shines(im, inner):
        return None
    return ball


def letters(im, tm, read, ball, others=None, tell=None):
    """Words in the see-through balloon `ball`, `tm` their box in the text map (HxW bool), `read` the words, `others`: other texts' boxes ->
    (window, in it: the letters, what goes with them: their soft edge), or None: not sure of them. Every mark there as dark as the letters is
    one, whatever its form: an l, a full stop, the dot of a question mark."""
    import cv2
    def no(why):
        if tell is not None:
            tell["why"] = why
    ys, xs = np.flatnonzero(tm.any(axis=1)), np.flatnonzero(tm.any(axis=0))
    z = _window(tm, max(12, int(0.5 * min(np.ptp(ys), np.ptp(xs)))), tm.shape)
    sub, t, ball = im[z].astype(np.int32), tm[z], ball[z]
    lum, at = sub.mean(axis=2), t & ball
    dark = lum < 110
    if (dark & at).sum() < 30:
        return no("nothing dark")
    clear = at & ~_grown(dark, 3)
    if clear.sum() < 30:
        return no("no ground")
    col = np.median(sub[at & (lum <= np.percentile(lum[dark & at], 30))], axis=0)
    way = _tint(sub, clear) - col
    far = ((sub - col) * way).sum(axis=2) / max(1.0, float((way * way).sum()))
    ink = (far < INK) & (np.abs(sub - col).sum(axis=2) <= 260)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    area = np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    in_ball, in_box = np.bincount(lab[ball], minlength=n) / area, np.bincount(lab[_grown(t, 2)], minlength=n) / area
    free = (in_ball >= 0.97) & (np.bincount(lab[others[z]], minlength=n) < 0.2 * area if others is not None else True)
    ok = free & (in_box >= 0.2)
    ok[0] = free[0] = False
    big = np.maximum(st[:, 2], st[:, 3])
    if not ok.any():
        return no("no mark")
    # (the box ends short of a full stop, of the dot of a "!")
    size = float(np.median(big[ok & (big >= 0.4 * big[ok].max())]))
    for _ in range(3):
        beside = free & ~ok & (big <= 1.2 * size) & (np.bincount(lab[_grown(ok[lab], max(3, int(0.35 * size)))], minlength=n) >= 0.5 * area)
        if not beside.any():
            break
        ok |= beside
    ok &= ~((np.bincount(lab[_grown(~ball, 3)], minlength=n) > 0) & (big <= 0.4 * size))   # (specks of the picture where the shape goes a little past the rim)
    let, big = ok[lab], big[ok]
    # (a letter that stands out over the rim, or a line of the picture as dark as they are: not sure)
    if (ink & t & ~_grown(let, 2)).sum() > 0.03 * let.sum():
        return no("ink beside them")
    # (as thin as strokes, and about as many as were read)
    size = float(np.median(big[big >= 0.4 * big.max()]))
    count = [c for c in read or "" if c.isalnum() or c in "!?¡¿！？"]
    asia = any(ord(c) > 0x2E80 for c in count)
    tall = big[big >= 0.55 * size]
    if len(count) < 2 or len(tall) > (6 if asia else 2) * len(count) + 2 or np.maximum(1, np.round(tall / (0.8 * size))).sum() < 0.5 * len(count):
        return no("%d marks for %d letters" % (len(tall), len(count)))
    if cv2.distanceTransform(let.astype(np.uint8), cv2.DIST_L2, 3).max() > 0.3 * size:
        return no("too thick")
    return z, let, _grown(let, 3)


def look(lay, im_np, blab, tlab, name):
    """take for the page `name`; when it fails, the page stays as it was found and an event names the error (the app logs it).
    -> take's three, then the error's class name or None."""
    try:
        return (*take(lay, im_np, blab, tlab), None)
    except Exception as e:   # noqa: BLE001 - (take changes nothing of what it is given)
        from .common import emit
        emit(through_error=e.__class__.__name__, name=name)
        return lay, blab, 0, e.__class__.__name__


def take(lay, im_np, blab, tlab):
    """The layout and the balloon map with the see-through balloons in them: words in such a balloon stood off balloons or in the whole panel, so
    the new ones began outside its edge or stood beside its middle. Each gets the balloon's own shape (a new balloon, marked "through"; the
    others keep their numbers); a balloon the map has in about that shape gets the mark and what is missing of it. Only where its letters are told
    from the drawing for sure, or the balloon is beyond doubt; never for a person's own box, nor where another piece stands in it, nor for words off
    balloons that do not stand in the shape's middle (ASIDE).
    -> (layout, balloon map, how many): the given ones when there is none."""
    units, bubbles = lay.get("units") or [], [dict(b) for b in lay.get("bubbles") or []]
    if im_np is None or blab is None or tlab is None:
        return lay, blab, 0
    lab, got, block, marked = np.array(blab), {}, {b["id"]: b for b in lay.get("blocks") or []}, {}
    much = np.bincount(lab.ravel(), minlength=256)
    hand = {i for i, b in block.items() if b.get("hand")}
    for u in units:
        if u.get("kind") != "text" or not u.get("bbox") or u.get("hand") or hand & set(u["blocks"]) or not (u.get("src") or "").strip():
            continue
        at = [block[i]["bbox"] for i in u["blocks"] if i in block]
        if not at or len(bubbles) >= 250 or u.get("bubble") is not None and bubbles[u["bubble"]].get("through"):
            continue
        x0, y0, x1, y1 = (int(f(b[k] for b in at)) for k, f in enumerate((min, min, max, max)))
        m = int(1.5 * max(x1 - x0, y1 - y0)) + 60   # (more than `shape` looks at: a balloon that goes on past that is seen to)
        x0, y0 = max(0, x0 - m), max(0, y0 - m)
        z = np.s_[y0:y1 + m, x0:x1 + m]
        im, txt, bi = im_np[z][:, :, :3], tlab[z], u.get("bubble")
        tm = np.isin(txt, u["blocks"])
        if tm.sum() < 50:
            continue
        own = blab[z] == bi + 1 if bi is not None else None
        if own is not None and not (own & tm).any():
            own = None
        ball = balloon(im, tm, own)
        if ball is None:
            continue
        if letters(im, tm, u.get("src"), ball, (txt > 0) & ~tm) is None and balloon(im, tm, own, strict=True) is None:
            continue
        if own is None and any(abs(a[0] + a[-1] - b[0] - b[-1]) > 2 * ASIDE * (b[-1] - b[0] + 1) for a, b in
                               ((np.flatnonzero(tm.any(axis=k)), np.flatnonzero(ball.any(axis=k))) for k in (0, 1))):
            continue
        mid = [(int(b["bbox"][1] + b["bbox"][3]) // 2 - y0, int(b["bbox"][0] + b["bbox"][2]) // 2 - x0) for i, b in block.items() if i not in u["blocks"]]
        if any(0 <= y < ball.shape[0] and 0 <= x < ball.shape[1] and ball[y, x] for y, x in mid):   # (another piece stands in it: whose balloon it is, is not known, and its letters are ink to keep clear of)
            continue
        both = 0 if own is None else (own & ball).sum()
        if both and both >= SAME * (much[bi + 1] + ball.sum() - both):
            lab[z][ball & (lab[z] == 0)] = bi + 1   # (the reader's shape has a bite where a head shines through: the words stood beside the middle)
            ys, xs = np.flatnonzero(ball.any(axis=1)), np.flatnonzero(ball.any(axis=0))
            b = bubbles[bi]["bbox"]
            b = [float(min(b[0], x0 + xs[0])), float(min(b[1], y0 + ys[0])), float(max(b[2], x0 + xs[-1] + 1)), float(max(b[3], y0 + ys[-1] + 1))]
            bubbles[bi].update(bbox=b, through=True)
            marked[bi] = b
            continue
        new = ball & ((lab[z] == 0) | (lab[z] == bi + 1 if bi is not None else False))
        if new.sum() < 0.9 * ball.sum():   # (it reaches over a balloon that is there already)
            continue
        ys, xs = np.flatnonzero(new.any(axis=1)), np.flatnonzero(new.any(axis=0))
        bubbles.append({"bbox": [float(x0 + xs[0]), float(y0 + ys[0]), float(x0 + xs[-1] + 1), float(y0 + ys[-1] + 1)], "score": 0.5, "paper": True, "through": True})
        lab[z][new] = len(bubbles)
        got[u["id"]] = len(bubbles) - 1
    if not got and not marked:
        return lay, blab, 0
    from . import detect
    where, out = {}, []
    for u in units:
        if u["id"] in got:
            u = dict(u, bubble=got[u["id"]], bbox=list(bubbles[got[u["id"]]]["bbox"]))
            u.pop("ground", None)
            u.pop("caption", None)   # (the panel's box had made a narration of it: the balloon's own shape decides, as in detect.mark_units)
            if detect.is_box_shape(lab == u["bubble"] + 1, u["bbox"]) and detect._at_edge(u["bbox"], lay.get("panels"), lay["w"], lay["h"]):
                u["caption"] = True
            where.update({i: u["bubble"] for i in u["blocks"]})
        elif u.get("bubble") in marked and u.get("bbox") and not u.get("hand"):
            u = dict(u, bbox=list(marked[u["bubble"]]))
        out.append(u)
    return dict(lay, bubbles=bubbles, units=out,
                blocks=[dict(b, bubble=where[b["id"]]) if b["id"] in where else b for b in lay["blocks"]]), lab, len(got) + len(marked)


def plain(clean, lay, blab):
    """The erased page `clean` with the see-through balloons of the map in their own tint alone: the words stand on what shines through, as the
    old ones did, so it is neither ink to keep clear of nor letters that were left. The same picture when there is none."""
    out = clean
    for i, b in enumerate(lay.get("bubbles") or []):
        if b.get("through"):
            x0, y0, x1, y1 = (max(0, int(v)) for v in b["bbox"])
            z = np.s_[y0:y1 + 1, x0:x1 + 1]
            at = blab[z] == i + 1
            if at.any():
                out = np.array(out) if out is clean else out
                out[z][at] = _tint(clean[z].astype(np.int32), at)
    return out
