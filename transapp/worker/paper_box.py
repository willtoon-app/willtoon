# SPDX-License-Identifier: AGPL-3.0-only
"""Speech and narration in a drawn paper box that no balloon was found for: the piece gets the box as its balloon.

The layout model misses many drawn boxes (a light box with a drawn line round it, on the art), and the search for such boxes
(detect.paper_bubbles) sees neither the text finder's pieces nor, on Japanese pages, any piece. A piece without its box is
taken for a sign on the art: the planner is asked about it, its letters leave the box, and the erase tears the box's line.

`take` runs over a page's layout after the finder's merge (worker/finder.py). The search alone also finds a sign's
board, a title's field, a label on a tin: so a box counts only when its text looks like something said or told (`says`): one dark ink on
light paper, enough letters, and not written as signs are: a short word in one line, on a Japanese page only kanji, one line without
hiragana, an amount of money, a closing word of signs. Whatever fails one of these stays a piece off a balloon, as before."""
import re

import numpy as np

LETTERS = 4           # at least this many letters read in the piece …
LETTERS_LATIN = 6     # … in Latin or Cyrillic script (a word on a tin or a door is short)
SHORT = 6             # fewer than this many: only in two lines or more (a short word in one line is a sign's) …
SHORT_LATIN = 8       # … in Latin or Cyrillic script
ONE_LINE = 0.55       # the lettering is this many times its letters longer than thick: one line (two lines come to under 0.5)
HOLDS = 0.7           # the box is at least this share of the reader's text box, which often reaches past the paper
LIGHT = 165           # the box's paper (its median, mean of R, G, B) is at least this light …
DARKER = 60           # … and the ink at least this much darker
INK = 200             # a pixel this far from the paper (sum over R, G, B) is ink
ONE_INK, INK_NEAR = 0.6, 120   # this share of the strokes' cores lies this near (sum over R, G, B) to their median: one ink
FILLS = 0.2           # the text's box fills at least this share of the paper box
GROWS = 1.6           # a box looked for again from its own size is at most this many times as large as it was found
BAY = 0.4             # letters fill at least this share of a bay in a box's paper: they cut it, not the drawing
HIRAGANA = re.compile("[\u3041-\u309f]")
KANJI = re.compile("[\u3005\u30f6\u4e00-\u9fff0-9\uff10-\uff19]+")   # (々 and ヶ stand in names of places; numbers go with them)
SIGN = re.compile("[0-9\uff10-\uff19一二三四五六七八九十百千万]円|(禁止|注意|厳禁|募集中|営業中|準備中|休業|定休日|商店街)$|^営業時間")


def _letters(s):
    return "".join(c for c in s or "" if c.isalnum())


def one_line(ink, n):
    """Lettering of `n` letters (its ink, bool) that stands in one line, a row or a column."""
    ys, xs = np.nonzero(ink)
    if not len(xs):
        return True
    a, b = int(np.ptp(xs)) + 1, int(np.ptp(ys)) + 1
    return max(a, b) >= ONE_LINE * n * min(a, b)


def like_sign(s, one, latin, src):
    """A text (its letters `s`; `one`: in one line) is written as signs, labels and menus are."""
    if len(s) < (SHORT_LATIN if latin else SHORT) and (one or src.startswith("zh")):   # (Chinese signs stand in two short lines too)
        return True
    return src == "ja" and bool(KANJI.fullmatch(s) or SIGN.search(s) or one and not HIRAGANA.search(s))


def says(im_np, region, u, src):
    """Why the text in the box `region` (bool, page size) is NOT speech or narration, or None: it is."""
    from .. import langs
    s, latin = _letters(u.get("src")), langs.source(src).joiner == " " and src != "ko"
    if len(s) < (LETTERS_LATIN if latin else LETTERS):
        return "letters"
    H, W = region.shape
    x0, y0, x1, y1 = [int(round(float(v))) for v in u["bbox"]]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return "size"
    if (x1 - x0) * (y1 - y0) < FILLS * region.sum():
        return "empty"
    # the ink of the whole box: the reader's text box is often a line too narrow (the box's own line is not part of the region)
    ys, xs = np.nonzero(region)
    ox, oy, ex, ey = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    px = im_np[oy:ey, ox:ex, :3].astype(np.int32)
    paper = np.median(im_np[region][:, :3].astype(np.int32), axis=0)
    far = np.abs(px - paper).sum(axis=2)
    ink = region[oy:ey, ox:ex] & (far > INK)
    here = np.zeros_like(ink)
    here[max(0, y0 - oy):max(0, y1 - oy), max(0, x0 - ox):max(0, x1 - ox)] = True
    text = ink & here
    if text.sum() < 30:
        return "ink"
    core = px[text & (far >= np.median(far[text]))]
    mid = np.median(core, axis=0)
    if paper.mean() < LIGHT or paper.mean() - mid.mean() < DARKER:
        return "paper"
    if (np.abs(core - mid).sum(axis=1) <= INK_NEAR).mean() < ONE_INK:
        return "ink"
    return "sign" if like_sign(s, one_line(ink, len(s)), latin, src) else None


def whole(gray, b, others):
    """A found box as far as its drawn line -> (bool map, [x0, y0, x1, y1]). The search starts from the reader's text box, and letters
    outside that (a column it missed, near the line) are bays of the paper: they would stay on the erased page and the new text would
    make way for them. So the box is looked for again from its own size, where they lie inside, as long as it grows; never over the
    text boxes `others`."""
    from . import detect
    mask, box = b["mask"], b["bbox"]
    for _ in range(3):
        r = detect.paper_region(gray, box, [], HOLDS)
        if r is None:
            break
        big, (x, y) = np.zeros_like(mask), r[1]
        big[y:y + r[0].shape[0], x:x + r[0].shape[1]] = r[0]
        if not 1.01 * mask.sum() < big.sum() <= GROWS * mask.sum() or (big & mask).sum() < 0.97 * mask.sum() \
                or any(big[max(0, int(o[1])):int(o[3]), max(0, int(o[0])):int(o[2])].any() for o in others):
            break
        mask, box = big, [float(v) for v in r[2]]
    return mask, box


def lettered(mask, letters, size):
    """The box `mask` with its own letters that touch its drawn line. Such a letter is one dark shape with the line, so it cuts a bay
    into the paper: it would stay on the erased page, and the new text would make way for it. A bay up to about a letter (`size`, px)
    wide is closed straight across when letters (`letters`, the page's letter mask) fill it; the corner at the box's tail and a drawing
    that reaches into the box are not."""
    import cv2
    k = max(3, int(size)) | 1
    ys, xs = np.nonzero(mask)
    y0, x0 = max(0, int(ys.min()) - 1), max(0, int(xs.min()) - 1)
    z = (slice(y0, int(ys.max()) + 2), slice(x0, int(xs.max()) + 2))
    m = mask[z]
    shut = cv2.morphologyEx(np.pad(m.astype(np.uint8), k), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))[k:-k, k:-k] > 0
    bay = shut & ~m
    n, lab = cv2.connectedComponents(cv2.morphologyEx(bay.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)), connectivity=4)
    if n < 2:
        return mask
    ours = np.bincount(lab[letters[z]], minlength=n) >= BAY * np.bincount(lab.ravel(), minlength=n)
    ours[0] = False
    out = mask.copy()
    out[z] |= bay & (cv2.dilate(ours[lab].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0)
    return out


def own_labels(blab, lay):
    """The balloon map without labels no balloon of the layout stands behind: a run stopped after the map was written and
    before the layout left such labels, and the page is merged again."""
    n = len(lay.get("bubbles") or [])
    return blab if blab is None or not (blab > n).any() else np.where(blab > n, 0, blab).astype(blab.dtype)


def take(lay, im_np, blab, src, letters=None):
    """-> (layout, balloon label image, pieces that got their box): the given ones when there is none. `letters`: the page's letter mask
    (labels), for letters that touch a box's line."""
    from . import detect
    units, blocks = lay.get("units") or [], {b["id"]: b for b in lay.get("blocks") or []}
    off = [u for u in units if u.get("bubble") is None and u.get("kind") == "text" and u.get("bbox") and not u.get("low")
           and not u.get("hand") and (u.get("src") or "").strip()]
    if not off or im_np is None or blab is None:
        return lay, blab, 0
    import cv2
    gray = cv2.cvtColor(np.ascontiguousarray(im_np[:, :, :3]), cv2.COLOR_RGB2GRAY)
    texts = [{"bbox": u["bbox"], "bubble": None, "cls": "text", "unit": u} for u in off]
    bubbles, lab, got = [dict(b) for b in lay.get("bubbles") or []], np.array(blab), {}
    for b in detect.paper_bubbles(gray, texts, HOLDS):
        if len(b["texts"]) != 1 or len(bubbles) >= 250:   # two pieces in one box: which of them is said is not known
            continue
        u = b["texts"][0]["unit"]
        if says(im_np, b["mask"], u, src):
            continue
        others = [v["bbox"] for v in units if v is not u and v.get("bbox")]
        mask, box = whole(gray, b, others)
        mid = [(min(lay["h"] - 1, max(0, int(o[1] + o[3]) // 2)), min(lay["w"] - 1, max(0, int(o[0] + o[2]) // 2))) for o in others]
        if any(mask[p] for p in mid):                     # another piece stands in it (its own search found no box)
            continue
        if letters is not None:
            x0, y0, x1, y1 = box
            n = max(1, len(_letters(u.get("src"))))
            mask = lettered(mask, letters > 0, min(((x1 - x0) * (y1 - y0) / n) ** 0.5, 0.3 * min(x1 - x0, y1 - y0)))
            ys, xs = np.nonzero(mask)
            box = [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]
        new = mask & (lab == 0)
        if new.sum() < 0.9 * mask.sum():                  # it reaches over a balloon that is there already
            continue
        bubbles.append({"bbox": [round(float(v), 1) for v in box], "score": 0.5, "paper": True, "taken": True})
        lab[new] = len(bubbles)
        got[u["id"]] = len(bubbles) - 1
    if not got:
        return lay, blab, 0
    out = []
    for u in units:
        if u.get("id") in got:
            bi = got[u["id"]]
            u = dict(u, bubble=bi, bbox=list(bubbles[bi]["bbox"]))
            u.pop("ground", None)
            if detect.is_box_shape(lab == bi + 1, u["bbox"]) and detect._at_edge(u["bbox"], lay.get("panels"), lay["w"], lay["h"]):
                u["caption"] = True   # a narration box, as detect.mark_units marks the others: not sent as speech
            for i in u["blocks"]:
                blocks[i] = dict(blocks[i], bubble=bi)
        out.append(u)
    return dict(lay, bubbles=bubbles, blocks=[blocks[b["id"]] for b in lay["blocks"]], units=out), lab, len(got)
