# SPDX-License-Identifier: AGPL-3.0-only
"""A balloon with no end of its own on one side: a white one at a panel's edge runs there into the white gap between two panels, or into
the page's margin. Its map goes on over that paper, and the new words were set on the panel's edge, in the gap, or at the page's very end.

  Page(im).ends(inb, spot)   where such a balloon ends: [[x, y, nx, ny]], a place on a straight line and the way into the balloon
  inside(ends, box)          the pixels of the page's part `box` on the balloon's side of all these lines
  past(ends, ink, corner, clear)   does any of the letters `ink` stand on the other side of one, or nearer to it than `clear` px?
"""
import numpy as np

from . import bare_shape
from .see_through import _ball

INK = 120          # this far (sum over R, G, B) off the paper's colour is a letter or a drawing
NEAR = 5           # a drawn outline is no further than this (px) from the map's end
OPEN = 0.04        # a balloon with less of its rim on bare paper than this is closed all round
DEEP = 4           # a map that goes less far (px) past an edge ends there
BARE = 0.5         # this share of the map's end past the edge is bare paper: else a balloon with an outline breaks out of its panel, or it
                   # goes on over the next panel
OVER = 0.2         # at most this share of the old words stood over the edge themselves: the balloon ends where they did
APART = 10         # ... and as far as they go on over it without a gap of more px than this: what follows is the next balloon's
FRAME = 0.05       # the page's margin ends where this share of a row or a column is no paper


def inside(ends, box):
    x0, y0, x1, y1 = box
    yy, xx = np.mgrid[y0:y1, x0:x1]
    ok = np.ones(yy.shape, bool)
    for x, y, nx, ny in ends:
        ok &= (xx - x) * nx + (yy - y) * ny >= 0
    return ok


def past(ends, ink, corner, clear=0):
    if ink is None or not ink.any():
        return False
    ys, xs = np.nonzero(ink)
    return any(((xs + corner[0] - x) * nx + (ys + corner[1] - y) * ny < clear).any() for x, y, nx, ny in ends)


class Page:
    def __init__(self, im):
        self.im, self.kept = im[:, :, :3], {}

    def _lines(self, tint):
        """The panels' edges on paper of this colour, and the page's own margin: the second widest of its four."""
        k = tuple(int(v) // 8 for v in tint)
        if k not in self.kept:
            drawn = np.abs(self.im.astype(np.int32) - tint).sum(axis=2) > bare_shape.OFF[1]
            rows, cols = drawn.mean(axis=1) >= FRAME, drawn.mean(axis=0) >= FRAME
            four = [int(v.argmax()) if v.any() else 0 for v in (rows, rows[::-1], cols, cols[::-1])]
            walls = [w for w in bare_shape.walls(self.im, tint) if w[5]]   # (0: another balloon's rim, no panel's edge)
            self.kept[k] = sorted(walls, key=lambda w: -w[5]), sorted(four)[-2]   # (the surest first)
        return self.kept[k]

    def ends(self, inb, spot):
        """inb = the balloon's map (HxW bool), spot = where its old words stood. A panel's edge counts when the old words stand on the panel's
        side of it (some a little over it: then it is moved out to them) and the map goes on past it over bare paper. Where the map runs to the
        page's end and no such edge is there to see, its words stay as far from it as the page's margin is wide, or as the old ones did when they
        stood nearer."""
        import cv2
        H, W = inb.shape
        ys, xs = np.flatnonzero(inb.any(axis=1)), np.flatnonzero(inb.any(axis=0))
        if not len(ys):
            return []
        x0, y0, x1, y1 = max(0, xs[0] - NEAR - 1), max(0, ys[0] - NEAR - 1), min(W, xs[-1] + NEAR + 2), min(H, ys[-1] + NEAR + 2)
        m, sub, at = inb[y0:y1, x0:x1], self.im[y0:y1, x0:x1].astype(np.int32), spot[y0:y1, x0:x1]
        clear = m & ~at
        if clear.sum() < 50:
            return []
        tint = np.median(sub[clear], axis=0)
        ink = np.abs(sub - tint).sum(axis=2) > INK
        words = np.argwhere(ink & at & m)[:, ::-1] + (x0, y0)
        if len(words) < 20:
            return []
        near = cv2.dilate((ink & ~(at & m)).astype(np.uint8), _ball(NEAR)) > 0
        rim = m & ~(cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0) > 0)
        if (rim & ~near).sum() < OPEN * rim.sum():
            return []
        pts = np.argwhere(m)[:, ::-1] + (x0, y0)

        walls, margin = self._lines(tint)

        def goes_on(off, along, n):   # does the map end on bare paper out there, or at the next panel's edge? (its last px in each step along the edge)
            out = off < -DEEP
            if not out.any() or (off < 0).mean() > 0.5:
                return False
            order = np.argsort(off[out], kind="stable")
            _, first = np.unique(np.round(along[out][order]).astype(int), return_index=True)
            last = pts[out][order][first]
            bare = ~near[last[:, 1] - y0, last[:, 0] - x0]
            for _, _, a, _, way, _ in walls:
                if way @ n < -0.95:
                    bare |= np.abs((last - a) @ way) <= NEAR + 1
            return bare.mean() >= BARE
        got = []
        for _, _, a, b, n, _ in walls:
            long = float(np.hypot(*(b - a)))
            d = (b - a) / max(1.0, long)
            off, along = (pts - a) @ n, (pts - a) @ d
            old = (words - a) @ n
            if any(n @ g[2:] > 0.95 for g in got) or (old < 0).mean() > OVER:
                continue
            over = np.concatenate([[0.0], np.sort(-old[old < 0])])
            over = over[np.append(np.diff(over) > APART, True).argmax()]
            a, off = a - over * n, off + over
            if not goes_on(off, along, n):
                continue
            t = along[off < 0]
            if ((t < -NEAR) | (t > long + NEAR)).mean() > 0.05:   # (the edge ends before the balloon does)
                continue
            got.append((*a, *n))
        for n, far in (((0, 1), 0), ((0, -1), H - 1), ((1, 0), 0), ((-1, 0), W - 1)):
            n = np.array(n, float)
            to, off = far * n.sum(), pts @ n
            least = min(margin, int((words @ n).min() - to))
            if least <= DEEP or any(n @ g[2:] > 0.95 for g in got) or (off <= to + 1).sum() < 20:
                continue
            along = pts @ np.abs(n[::-1])
            if goes_on(off - to - least, along, n) and len(np.unique(along[off <= to + 1])) >= BARE * len(np.unique(along[off < to + least])):
                got.append((*(n * (to + least)), *n))
        return [[round(float(v), 3) for v in g] for g in got]
