# SPDX-License-Identifier: AGPL-3.0-only
"""🖼 The ground a piece off any balloon stands on, for the "Text on the artwork" option (transapp/art_text.py).

"plain" = one flat colour round the piece and between its letters that reaches well beyond it (narration on a white,
black or flat-coloured ground, a credits line, the labels of a flat chart); "art" = anything else (words over a drawn
scene, a sign on a building, a badge on a jacket, a label on a device). Measured on the page picture, with the other
pieces' text and the balloons left out:

- RING round the piece's box (pad = half its short side, 12 - 80 px): its commonest colour (8 levels per channel, then
  the median of that bin) is the ground; `ring` = the share of the ring within NEAR of that colour;
- `inside` = the share of the box (its own letters included) in that colour: letters on a badge, a banner or busy art
  leave little of it;
- `reach` = the share of a WIDE window (pad = the short side or a quarter of the long side, 48 - 240 px) in that colour
  AND joined to the piece (one connected patch): a flat device face or a badge stops near the text, narration's ground
  goes on.

plain = ring >= RING and inside >= INSIDE and reach >= REACH. Calibrated on the letter test set's 24 off-balloon pieces
(checked one by one): every piece judged plain by eye passes with a margin
of >= 0.05 on each measure; every piece on drawn art fails at least one by >= 0.02."""
import numpy as np

NEAR = 32               # per colour channel: how far from the ground colour still counts as that ground
RING, INSIDE, REACH = 0.65, 0.55, 0.55
RING_PAD = (12, 80)     # px: the ring round the box (half the box's short side, within these)
WIDE_PAD = (48, 240)    # px: the wide window (the short side or a quarter of the long side, within these)
MIN_RING_PX = 50        # fewer ground pixels in the ring than this: nothing to tell (no mark)
FAINT = 50              # letters nearer than this to the colour round them (per channel, of 255) hardly show (usual ones: about 200)


def _dominant(px):
    q = (px >> 5).astype(np.int32)
    key = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    k = int(np.bincount(key, minlength=512).argmax())
    return np.median(px[key == k], axis=0)


def measure(im_np, tlab, blab, u):
    """-> {"ring", "inside", "reach"} (0..1) or None (too little ground round the piece to tell)."""
    import cv2
    if not u.get("bbox") or len(u["bbox"]) != 4:
        return None
    H, W = tlab.shape[:2]
    x0, y0, x1, y1 = [int(round(float(v))) for v in u["bbox"]]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    short, long_ = min(x1 - x0, y1 - y0), max(x1 - x0, y1 - y0)
    rp = int(min(RING_PAD[1], max(RING_PAD[0], 0.5 * short)))
    wp = int(min(WIDE_PAD[1], max(WIDE_PAD[0], short, 0.25 * long_)))
    wx0, wy0, wx1, wy1 = max(0, x0 - wp), max(0, y0 - wp), min(W, x1 + wp), min(H, y1 + wp)
    sub = np.asarray(im_np)[wy0:wy1, wx0:wx1, :3].astype(np.int16)
    tl = np.asarray(tlab)[wy0:wy1, wx0:wx1]
    mine = [int(b) for b in u.get("blocks") or []]
    other = (tl > 0) & ~np.isin(tl, mine)
    if blab is not None:
        other |= np.asarray(blab)[wy0:wy1, wx0:wx1] > 0
    bx0, by0, bx1, by1 = x0 - wx0, y0 - wy0, x1 - wx0, y1 - wy0
    box = np.zeros(tl.shape, bool)
    box[by0:by1, bx0:bx1] = True
    close = np.zeros(tl.shape, bool)
    close[max(0, by0 - rp):by1 + rp, max(0, bx0 - rp):bx1 + rp] = True
    ring = close & ~box & ~other
    if int(ring.sum()) < MIN_RING_PX:
        return None
    c = _dominant(sub[ring])
    near = np.abs(sub - c).max(axis=2) <= NEAR
    inb = box & ~other
    out = ~box & ~other
    # 4-connected: a thin dark outline round a flat device face cuts it off (8-connected leaks through its corners)
    _n, lab = cv2.connectedComponents((near | inb).astype(np.uint8), connectivity=4)
    ids = np.unique(lab[box])
    joined = np.isin(lab, ids[ids > 0]) & near & out
    return {"ring": round(float(near[ring].mean()), 3),
            "inside": round(float(near[inb].mean()), 3) if inb.any() else 0.0,
            "reach": round(float(joined.sum()) / max(1, int(out.sum())), 3)}


def ground_of(m):
    """A measure -> "plain" | "art" | None (no measure)."""
    if not m:
        return None
    return "plain" if m["ring"] >= RING and m["inside"] >= INSIDE and m["reach"] >= REACH else "art"


def faint(im_np, u):
    """Do a piece's letters hardly stand out from what they stand on (an artist's signature, nearly white on white)? The colour of
    the box's edge is the ground; the strongest 1 % of the box's pixels stand for the letters. A panel's frame that runs along
    an edge of the box (a signature stands just under it) is left out."""
    H, W = np.asarray(im_np).shape[:2]
    x0, y0, x1, y1 = [int(round(float(v))) for v in u["bbox"]]
    c = np.asarray(im_np)[max(0, y0):max(0, min(H, y1)), max(0, x0):max(0, min(W, x1)), :3].astype(np.int16)
    if c.shape[0] < 3 or c.shape[1] < 3:
        return False
    edge = np.median(np.concatenate([c[0], c[-1], c[:, 0], c[:, -1]]), axis=0)
    d = np.abs(c - edge).max(axis=2)
    for _side in range(4):
        n = 0
        while n < len(d) // 6 and np.median(d[n]) >= FAINT:
            n += 1
        d = np.rot90(d[n:])
    return float(np.percentile(d, 99)) < FAINT


def mark(im_np, units, tlab, blab):
    """Sets `ground` on every unit given that is off a balloon ("plain" / "art"; none when there is too little ground to
    tell), and `faint` where its letters hardly show. The reader (detect) marks all its units; the finder's merge (qwen_merge)
    only the units it made."""
    if im_np is None or tlab is None:
        return
    for u in units:
        if not isinstance(u, dict):
            continue
        u.pop("faint", None)
        if u.get("bubble") is not None:
            u.pop("ground", None)
            continue
        try:
            g = ground_of(measure(im_np, tlab, blab, u))
            if u.get("bbox") and faint(im_np, u):
                u["faint"] = True
        except (ValueError, TypeError, IndexError, OverflowError):   # OverflowError: a non-finite box
            g = None
        if g:
            u["ground"] = g
        else:
            u.pop("ground", None)
