# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ The erase's faster parts give the same pixels as before (measured on real pages): frame_protect on a window
round its box instead of the whole page, paper_near stopping once every pixel has its colour, _span in place of
np.nonzero for a mask's extent. The code as it was before is kept below (_old_*) and compared on made-up pages: framed
caption boxes inside the page, at its edges and past them, art, uneven and thick frames, and random cases.
No model, no GPU. Usage: <python> tests/test_erase_windows.py"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp.worker import inpaint as ip  # noqa: E402

check = Check()
rng = np.random.default_rng(20261210)


# ---- the code before the cost cut (transapp/worker/inpaint.py at 14eda95), comments taken out


def _old_paper_near(sub, pc, paper, kw):
    import cv2
    col = np.zeros(sub.shape, np.float32)
    todo_c = np.ones(sub.shape[:2], bool)
    for k in (kw, 3 * kw, 9 * kw):
        den = cv2.boxFilter(pc.astype(np.float32), -1, (k, k), normalize=True)
        num = cv2.boxFilter(sub.astype(np.float32) * pc[..., None], -1, (k, k), normalize=True)
        ok_c = todo_c & (den > 0.02)
        col[ok_c] = num[ok_c] / den[ok_c][:, None]
        todo_c &= ~ok_c
    col[todo_c] = paper
    return np.clip(np.round(col), 0, 255).astype(np.uint8)


def _old_frame_protect(im, tm, box, r, paper=None, blab=None, bubble=None):
    FRAME_W, FRAME_DARK, FRAME_SIDE, FRAME_CORE = ip.FRAME_W, ip.FRAME_DARK, ip.FRAME_SIDE, ip.FRAME_CORE
    FRAME_THICK, FRAME_EVEN = ip.FRAME_THICK, ip.FRAME_EVEN
    if not ip.FRAME_KEEP:
        return None
    bx0, by0, bx1, by1 = [int(v) for v in box]
    bw, bh = bx1 - bx0, by1 - by0
    if bw < 24 or bh < 24:
        return None
    ys, xs = np.nonzero(tm)
    if not len(ys):
        return None
    ty0, ty1, tx0, tx1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    if (ty1 - ty0) * (tx1 - tx0) < 0.85 * bw * bh or (ty1 - ty0) < 0.9 * bh or (tx1 - tx0) < 0.9 * bw:
        return None
    if float(tm[by0:by1, bx0:bx1].mean()) < 0.90:
        return None
    g = im.mean(axis=2)
    H, W = g.shape
    inner = g[max(0, by0 + 3):max(0, by1 - 3), max(0, bx0 + 3):max(0, bx1 - 3)]
    if inner.size < 100 or (inner > 190).mean() < 0.60:
        return None
    paper_lv = float(paper) if paper is not None else (
        float(np.median(inner[inner >= np.percentile(inner, 75)])) if inner.size else 235.0)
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
        return None
    keep = line & (g < paper_lv - FRAME_CORE)
    if keep.sum() < 30:
        return None
    th = []
    for yy in range(by0, by1):
        col = keep[yy, max(0, bx0 - 6):bx0 + 6]
        if col.any():
            th.append(int(col.sum()))
    if th:
        a = np.array(th)
        if float(np.median(a)) > FRAME_THICK or float(np.percentile(a, 90) - np.percentile(a, 10)) > FRAME_EVEN:
            return None
    return keep


def same(a, b):
    if isinstance(a, tuple) or isinstance(b, tuple):   # (an error: the same kind both times)
        return a == b
    if a is None or b is None:
        return a is None and b is None
    return a.shape == b.shape and a.dtype == b.dtype and np.array_equal(a, b)


def outcome(fn, *a):
    """fn's answer, or ("raised", the error's kind): a box past the page's bottom that passes every test ends in an
    IndexError in the old code too (its thickness loop reads rows below the page); the new code keeps it."""
    try:
        return fn(*a)
    except Exception as e:   # noqa: BLE001
        return ("raised", type(e).__name__)


# ---- made-up pages: a caption box with a drawn frame on paper (letters inside), its glyph mask = the box


def caption(H=700, W=600, box=(100, 120, 320, 260), frame=3, paper=238, ink=25, art=False, uneven=False, grain=0,
            sides=(1, 1, 1, 1), letters=True):
    im = np.full((H, W, 3), paper, np.uint8)
    if grain:
        im = np.clip(im.astype(np.int16) + rng.integers(-grain, grain + 1, im.shape), 0, 255).astype(np.uint8)
    x0, y0, x1, y1 = box
    cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    t, b, lft, rgt = sides
    for i in range(frame):
        f = frame + (i % 3 if uneven else 0)
        if t and 0 <= y0 + i < H:
            im[y0 + i, cx0:cx1] = ink
        if b and 0 <= y1 - 1 - i < H:
            im[y1 - 1 - i, cx0:cx1] = ink
        if lft and 0 <= x0 + i < W:
            im[cy0:cy1, x0 + i] = ink
        if rgt and 0 <= x1 - 1 - i < W:
            im[cy0:cy1, x1 - 1 - i] = ink
        if uneven and f > frame and lft and 0 <= x0 + f < W:
            im[cy0:cy0 + (cy1 - cy0) // 2, x0 + f] = ink
    if letters:
        for yy in range(cy0 + 20, cy1 - 20, 22):
            for xx in range(cx0 + 20, cx1 - 30, 18):
                im[yy:yy + 12, xx:xx + 3] = ink
                im[yy + 5:yy + 7, xx:xx + 10] = ink
    if art and cy1 > cy0 and cx1 > cx0:
        im[cy0:cy1, cx0:cx1] = rng.integers(0, 256, (cy1 - cy0, cx1 - cx0, 3), np.uint8)
    tm = np.zeros((H, W), bool)
    tm[cy0:cy1, cx0:cx1] = True
    return im, tm


cases = {
    "inside": caption(),
    "thin frame": caption(frame=1),
    "thick frame (art-like)": caption(frame=6),
    "uneven frame": caption(uneven=True),
    "two sides only": caption(sides=(1, 0, 1, 0)),
    "one side only": caption(sides=(1, 0, 0, 0)),
    "art in the box": caption(art=True),
    "paper grain": caption(grain=6),
    "light ink": caption(ink=120),
    "no letters": caption(letters=False),
    "at the top-left corner": caption(box=(0, 0, 220, 140)),
    "4 px from the top": caption(box=(40, 4, 260, 150)),
    "10 px from the left": caption(box=(10, 200, 230, 330)),
    "at the bottom-right corner": caption(box=(380, 560, 600, 700)),
    "3 px from the bottom": caption(box=(200, 500, 420, 697)),
    "past the right edge": caption(box=(450, 100, 640, 240)),
    "past the top edge": caption(box=(100, -10, 300, 120)),
    "the whole page": caption(H=200, W=260, box=(0, 0, 260, 200)),
    "small box (no frame test)": caption(box=(100, 100, 120, 160)),
    "big box": caption(H=1400, W=900, box=(50, 80, 850, 1300)),
}
found = 0
# the box as the reader gives it: the caption's own rectangle (also past the page for the edge cases)
spec = {"at the top-left corner": (0, 0, 220, 140), "4 px from the top": (40, 4, 260, 150),
        "10 px from the left": (10, 200, 230, 330), "at the bottom-right corner": (380, 560, 600, 700),
        "3 px from the bottom": (200, 500, 420, 697), "past the right edge": (450, 100, 640, 240),
        "past the top edge": (100, -10, 300, 120), "the whole page": (0, 0, 260, 200),
        "small box (no frame test)": (100, 100, 120, 160), "big box": (50, 80, 850, 1300)}
for name, (im, tm) in cases.items():
    box = spec.get(name, (100, 120, 320, 260))
    a, b = outcome(_old_frame_protect, im, tm, box, 4), outcome(ip.frame_protect, im, tm, box, 4)
    found += a is not None and not isinstance(a, tuple)
    said = a if isinstance(a, tuple) else "no frame" if a is None else f"frame {int(a.sum())} px"
    check(same(a, b), f"frame_protect, {name}: the same pixels ({said})")
check(found >= 8, f"(the made-up cases find a frame in {found} of {len(cases)}: the frame path is tested, not only the outs)")
for paper in (None, 230.0, 250.0):
    im, tm = caption()
    check(same(_old_frame_protect(im, tm, (100, 120, 320, 260), 4, paper),
               ip.frame_protect(im, tm, (100, 120, 320, 260), 4, paper)), f"frame_protect with paper = {paper}")
im, tm = caption()
check(same(_old_frame_protect(im, tm, (100.6, 120.2, 320.9, 260.4), 4), ip.frame_protect(im, tm, (100.6, 120.2, 320.9, 260.4), 4)),
      "frame_protect, a box in fractions of a pixel")
check(ip.frame_protect(im, np.zeros_like(tm), (100, 120, 320, 260), 4) is None, "frame_protect, an empty mask: no frame")

# random cases: boxes anywhere (also past the edges), frames of 1 - 7 px on 0 - 4 sides, grain, art, ink and paper
n_rand, found_r, raised, bad = 400, 0, 0, []
for i in range(n_rand):
    H, W = int(rng.integers(150, 900)), int(rng.integers(150, 900))
    typical = rng.random() < 0.7   # most: a framed caption inside the page, as on real pages; the rest anything
    bw, bh = int(rng.integers(10, min(W, 500) + 40)), int(rng.integers(10, min(H, 500) + 40))
    if typical:
        bw, bh = min(bw, W - 1), min(bh, H - 1)
        x0, y0 = int(rng.integers(0, W - bw + 1)), int(rng.integers(0, H - bh + 1))
    else:
        x0, y0 = int(rng.integers(-20, W - 10)), int(rng.integers(-20, H - 10))
    box = (x0, y0, x0 + bw, y0 + bh)
    im, tm = caption(H, W, box, frame=int(rng.integers(1, 4 if typical else 8)), paper=int(rng.integers(200, 256)),
                     ink=int(rng.integers(0, 60 if typical else 160)), art=bool(rng.random() < 0.1),
                     uneven=bool(rng.random() < 0.2), grain=int(rng.integers(0, 6 if typical else 12)),
                     sides=tuple(int(v) for v in rng.random(4) < (0.95 if typical else 0.8)),
                     letters=bool(rng.random() < 0.8))
    if rng.random() < 0.15:   # a mask a little off the box
        tm = np.roll(tm, int(rng.integers(-6, 7)), axis=int(rng.integers(0, 2)))
    a, b = outcome(_old_frame_protect, im, tm, box, 4), outcome(ip.frame_protect, im, tm, box, 4)
    found_r += a is not None and not isinstance(a, tuple)
    raised += isinstance(a, tuple)
    if not same(a, b):
        bad.append((i, box, (H, W)))
check(not bad, f"frame_protect, {n_rand} random cases: the same pixels in every one ({bad[:3]})")
check(found_r >= 40, f"(a frame found in {found_r} of the random cases; {raised} raised in the old code as in the new)")

# the time: the old one on a big page against the window
im, tm = caption(H=3000, W=1100, box=(300, 1200, 700, 1500))
t0 = time.perf_counter()
for _ in range(5):
    _old_frame_protect(im, tm, (300, 1200, 700, 1500), 4)
t1 = time.perf_counter()
for _ in range(5):
    ip.frame_protect(im, tm, (300, 1200, 700, 1500), 4)
t2 = time.perf_counter()
check(True, f"(time on a 1100 x 3000 page: before {(t1 - t0) / 5 * 1000:.1f} ms, now {(t2 - t1) / 5 * 1000:.1f} ms a box)")

# ---- paper_near: the same colours with the early stop (dense paper: one window; sparse: wider ones; none: paper)
bad = []
for i in range(150):
    h, w = int(rng.integers(5, 220)), int(rng.integers(5, 220))
    sub = rng.integers(0, 256, (h, w, 3)).astype(np.int32)
    dens = [0.0, 0.001, 0.01, 0.1, 0.6, 1.0][i % 6]
    pc = rng.random((h, w)) < dens
    paper = rng.integers(0, 256, 3).astype(np.float64)
    kw = int(rng.integers(3, 40)) | 1
    if not np.array_equal(_old_paper_near(sub, pc, paper, kw), ip.paper_near(sub, pc, paper, kw)):
        bad.append((i, h, w, dens, kw))
check(not bad, f"paper_near, 150 crops (no / sparse / dense paper): the same colours ({bad[:3]})")

# ---- _span: the min / max of np.nonzero
bad = []
for i in range(300):
    H, W = int(rng.integers(1, 300)), int(rng.integers(1, 300))
    m = rng.random((H, W)) < [0.0, 0.0005, 0.01, 0.5][i % 4]
    if i % 7 == 0:
        m[:] = False
        m[int(rng.integers(0, H)), int(rng.integers(0, W))] = True
    ys, xs = np.nonzero(m)
    sy, sx = ip._span(m)
    if bool(len(ys)) != bool(len(sy)):
        bad.append(("empty", i))
    elif len(ys) and (ys.min(), ys.max(), xs.min(), xs.max()) != (sy.min(), sy.max(), sx.min(), sx.max()):
        bad.append(("extent", i))
check(not bad, f"_span: the same extent as np.nonzero on 300 masks, empty where it is empty ({bad[:3]})")
try:
    ip._span(np.zeros((5, 5), bool))[0].min()
    check(False, "_span of an empty mask: .min() raises (as np.nonzero's did)")
except ValueError:
    check(True, "_span of an empty mask: .min() raises (as np.nonzero's did)")

check.done()
