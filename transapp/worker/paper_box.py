# SPDX-License-Identifier: AGPL-3.0-only
"""Speech and narration in a drawn paper box that no balloon was found for: the piece gets the box as its balloon.

The layout model misses many drawn boxes (a light box with a drawn line round it, on the art), and the search for such boxes
(detect.paper_bubbles) sees neither the text finder's pieces nor, on Japanese pages, any piece. A piece without its box is
taken for a sign on the art: the planner is asked about it, its letters leave the box, and the erase tears the box's line.

`take` runs over a page's layout after the finder's merge (worker/finder.py). The search alone also finds a sign's
board, a title's field, a label on a tin: so a box counts only when its text looks like something said or told (`says`): one dark ink on
light paper, enough letters, and not written as signs are: a short word in one line, on a Japanese page only kanji, one line without
hiragana, an amount of money, a closing word of signs. Whatever fails one of these stays a piece off a balloon, as before.

Hand-drawn boxes are narrow: letters touch the line and cut the paper, a gap in the line lets the search out, a long tail moves the
middle it measures. A text the search finds no box for gets a second look (`gathered`), which closes small gaps, takes the pieces of a cut
paper together and leaves the tail out, and asks for more in return: a box's straight sides with a drawn line all round, and bare paper of
one colour between the letters (`one_paper`). A box drawn with steps, a line of text in each, is no rectangle: the last look (`stepped`)
finds it by its shape: straight sides from corner to corner, a line along each."""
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
OPENINGS = (0, 1, 2)  # second look: gaps in the drawn line up to twice this wide (px) are closed, the smallest first
CELL_IN = 0.7         # … a piece of the paper belongs to the box when this share of it lies in the text's box (grown a little) …
LEFT = 0.1            # … letters beside a found box, more than this share of the ink in it: it is only a part of the box …
STROKE = 0.12         # … strokes up to this share of the text box's short side lie between two such pieces
BOX_HOLDS = 0.5       # … the box (or one piece of it with all the letters) is at least this share of the reader's text box …
BOX_RECT = 0.9        # … and fills this share of the rectangle round it …
BOX_PAPER = 0.8       # … with this share of it paper or letters …
BOX_LINE = 0.9        # … and has a dark line along this share of its rim …
BOX_LINE_ALL = 0.85   # … or this share when one piece of paper has all the letters in it
BAR, BAR_IN = 0.95, 0.1   # a dark row or column over this share of the box, this share of it in from its rim: a line across it …
BAR_ON = 12           # … that goes on this far (px) past the box: not its lettering
TAIL = 0.3            # what is narrower than this share of the box's short side is its tail
INNER = 0.7           # a box this much smaller inside a found region: the region is the ground round it
PLAIN = 0.1           # … at least this share of it is bare paper between the letters …
STEP_SIDE = 0.012     # last look: corners are what is left when bends up to this share of the outline's length are drawn straight …
STEP_CORNERS = 20     # … at most so many of them …
STEP_FITS = 0.98      # … the shape with straight sides between them and the box share at least this much of both …
STEP_LINE, STEP_DARK = 0.9, 110   # … and a line this much darker than the paper goes along this share of every side
ONE_PAPER, PAPER_NEAR = 0.8, 90   # … and this share of that lies this near (sum over R, G, B) to the paper's colour
ASKED = re.compile("[?\uff1f]")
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
    asked = bool(s) and bool(ASKED.search(u["src"]))      # (a short question is said: no sign, label or number asks)
    if len(s) < (LETTERS_LATIN if latin else LETTERS) and not asked:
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
    return "sign" if not asked and like_sign(s, one_line(ink, len(s)), latin, src) else None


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


def gathered(gray, box):
    """The drawn box round the text box `box` that the search did not find, or None -> (bool map without the tail, [x0, y0, x1, y1]).
    First from the piece of paper with the most room for the text; when letters lie beside that box (others cut the paper from line to
    line), from all its pieces and the strokes between them. Lettering on open ground has no such pieces but the insides of its letters;
    on a pattern they make no box with straight sides and a line all round."""
    import cv2
    from . import detect
    H, W = gray.shape
    x0, y0, x1, y1 = [int(round(float(v))) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return None
    level = int(np.bincount((gray[y0:y1, x0:x1] >> 4).ravel(), minlength=16).argmax()) * 16 + 8
    if level < LIGHT - 16:
        return None
    e = max(4, int(0.25 * min(w, h)))
    m = e + max(20, int(0.5 * max(w, h)))
    ox, oy = max(0, x0 - m), max(0, y0 - m)
    same = (np.abs(gray[oy:y1 + m, ox:x1 + m].astype(np.int16) - level) <= detect.PAPER_TOL).astype(np.uint8)
    near = (slice(max(0, y0 - e - oy), y1 + e - oy), slice(max(0, x0 - e - ox), x1 + e - ox))
    _n, dark, st, _c = cv2.connectedComponentsWithStats(1 - same, connectivity=8)
    own = (slice(y0 - oy, y1 - oy), slice(x0 - ox, x1 - ox))
    loose = np.bincount(dark[own].ravel(), minlength=dark.max() + 1) == np.bincount(dark.ravel())   # (shapes that lie in the text's box)
    loose[0] = False

    def beside(box):   # letters lie beside `box` (a shape that goes round it is its line)
        ys, xs = np.nonzero(box)
        line = (st[:, 0] <= xs.min()) & (st[:, 1] <= ys.min()) & (st[:, 0] + st[:, 2] > xs.max()) & (st[:, 1] + st[:, 3] > ys.max())
        return ((loose & ~line)[dark] & ~box).sum() > LEFT * ((dark > 0) & box).sum()
    k = max(5, int(STROKE * min(w, h))) | 1
    alone = False   # one piece has all the letters in it: other pieces are the ground round the balloon, not parts of it
    for r in OPENINGS:
        ker = np.ones((2 * r + 1, 2 * r + 1), np.uint8)
        n, lab = cv2.connectedComponents(cv2.erode(same, ker) if r else same, connectivity=4)
        ours = np.bincount(lab[near].ravel(), minlength=n) >= CELL_IN * np.bincount(lab.ravel(), minlength=n)
        ours[0] = False
        px = np.bincount(lab[own].ravel(), minlength=n) * ours
        if not px.any():
            continue
        main = lab == np.argmax(px)
        hull = np.zeros(lab.shape, np.uint8)
        cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(main)[:, ::-1].astype(np.int32)), 1)
        alone = alone or hull.sum() >= BOX_HOLDS * w * h and not beside(hull > 0)
        for cells in (main,) if alone else (main, ours[lab]):
            box = _straight(cv2.dilate(cells.astype(np.uint8), ker) & same, k, dark, w * h, BOX_LINE_ALL if alone else BOX_LINE)
            if box is None or beside(box) or box[0].any() or box[-1].any() or box[:, 0].any() or box[:, -1].any() or _barred(box, dark > 0):
                continue
            out = np.zeros((H, W), bool)
            out[oy:oy + box.shape[0], ox:ox + box.shape[1]] = box
            ys, xs = np.nonzero(out)
            return out, [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]
    return None


def stepped(gray, box):
    """The drawn box with steps round the text box `box`, or None -> as `gathered` gives it. It is the one closed piece of paper with the most
    room for the text. A round balloon, a cloud and paper between drawn things have no straight sides."""
    import cv2
    from . import detect
    H, W = gray.shape
    x0, y0, x1, y1 = [int(round(float(v))) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return None
    level = int(np.bincount((gray[y0:y1, x0:x1] >> 4).ravel(), minlength=16).argmax()) * 16 + 8
    if level < LIGHT - 16:
        return None
    m = 40 + max(w, h)
    ox, oy = max(0, x0 - m), max(0, y0 - m)
    same = (np.abs(gray[oy:y1 + m, ox:x1 + m].astype(np.int16) - level) <= detect.PAPER_TOL).astype(np.uint8)
    n, lab = cv2.connectedComponents(same, connectivity=4)
    px = np.bincount(lab[y0 - oy:y1 - oy, x0 - ox:x1 - ox].ravel(), minlength=n)
    px[0] = 0
    paper = lab == np.argmax(px)
    if not px.any() or paper[0].any() or paper[-1].any() or paper[:, 0].any() or paper[:, -1].any():
        return None
    cs, _h = cv2.findContours(paper.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)
    corners = cv2.approxPolyDP(c, STEP_SIDE * cv2.arcLength(c, True), True)
    reg, flat = np.zeros_like(same), np.zeros_like(same)
    cv2.drawContours(reg, [c], -1, 1, -1)   # (its holes filled: letters)
    cv2.fillPoly(flat, [corners], 1)
    if len(corners) > STEP_CORNERS or not BOX_HOLDS * w * h <= reg.sum() <= detect.PAPER_MAX * w * h \
            or (reg & flat).sum() < STEP_FITS * (reg | flat).sum():
        return None
    # the box is the text's: the text sits near its middle, no letters lie beside it (words across a window's bar), and nothing but letters
    # is drawn in it (a light panel with a figure under its words)
    ys, xs = np.nonzero(reg)
    if abs(x0 + x1 - 2 * ox - xs.min() - xs.max()) > 2 * detect.PAPER_OFF * (xs.max() - xs.min()) \
            or abs(y0 + y1 - 2 * oy - ys.min() - ys.max()) > 2 * detect.PAPER_OFF * (ys.max() - ys.min()):
        return None
    e = max(4, int(0.25 * min(w, h)))
    n, dark = cv2.connectedComponents(1 - same, connectivity=8)
    every = np.bincount(dark.ravel(), minlength=n)

    def within(g):   # the dark shapes that lie wholly in the text's box, g px wider
        own = np.bincount(dark[max(0, y0 - oy - g):y1 - oy + g, max(0, x0 - ox - g):x1 - ox + g].ravel(), minlength=n) == every
        own[0] = False
        return own[dark]
    text = within(e)
    ink = (text & (reg > 0)).sum()
    if (within(0) & (reg == 0)).sum() > LEFT * ink or ((dark > 0) & (reg > 0) & ~text).sum() > LEFT * ink:
        return None
    line = cv2.erode(gray[oy:y1 + m, ox:x1 + m], np.ones((5, 5), np.uint8)) <= level - STEP_DARK
    on = line[c[:, 0, 1], c[:, 0, 0]]
    ends = sorted(int(np.abs(c[:, 0] - p).sum(axis=1).argmin()) for p in corners[:, 0])
    if min(np.roll(on, -a)[:(b - a) % len(on) or 1].mean() for a, b in zip(ends, ends[1:] + ends[:1])) < STEP_LINE or _barred(reg > 0, same == 0):
        return None
    out = np.zeros((H, W), bool)
    out[oy:oy + reg.shape[0], ox:ox + reg.shape[1]] = reg > 0
    ys, xs = np.nonzero(out)
    return out, [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)]


def _barred(box, dark):
    """A line runs right across the box `box` and on past it: tiles, a window's bars, a shelf. Letters that touch each other and the
    box's line may cut it from side to side too, but they end there."""
    import cv2
    ys, xs = np.nonzero(box)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
    for b, d, p, q, r, t in ((box, dark, y0, y1, x0, x1), (box.T, dark.T, x0, x1, y0, y1)):
        raw, d = d, cv2.dilate(d.astype(np.uint8), np.ones((3, 1), np.uint8)) > 0      # (a line a little aslant)
        m = max(4, int(BAR_IN * (q - p)))
        for y in range(p + m, q - m):
            on = b[y, r:t]
            if on.sum() >= 0.5 * (t - r) and (on & d[y, r:t]).sum() >= BAR * on.sum() \
                    and any(d[y, o].size == BAR_ON and d[y, o].all() and raw[max(0, y - BAR_ON):y + BAR_ON + 1, o].mean() <= 0.6
                            for o in (slice(max(0, r - BAR_ON), r), slice(t, t + BAR_ON))):   # (a line there too, not dark ground)
                return True
    return False


def _straight(cells, k, dark, size, along):
    """The drawn box these pieces of paper make (without its tail; strokes up to `k` px between them closed), or None: no straight
    sides, no line along the share `along` of them (one of the shapes `dark`: a tone's dots are many), too small or too big for a text box of `size` px."""
    import cv2
    from . import detect
    cells = cv2.morphologyEx(np.pad(cells, k), cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))[k:-k, k:-k]
    cs, _h = cv2.findContours(cells, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    reg = np.zeros_like(cells)
    cv2.drawContours(reg, [max(cs, key=cv2.contourArea)], -1, 1, -1)   # (its holes filled: letters)
    ys, xs = np.nonzero(reg)
    t = max(3, int(TAIL * (min(np.ptp(xs), np.ptp(ys)) + 1))) | 1
    body = cv2.morphologyEx(np.pad(reg, t), cv2.MORPH_OPEN, np.ones((t, t), np.uint8))[t:-t, t:-t]
    cs, _h = cv2.findContours(body, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return None
    pts = cv2.convexHull(max(cs, key=cv2.contourArea))
    rw, rh = cv2.minAreaRect(pts)[1]
    hull = np.zeros_like(reg)
    cv2.fillConvexPoly(hull, pts, 1)
    grown = cv2.dilate(hull, np.ones((3, 3), np.uint8))
    rim = (grown > 0) & (hull == 0)
    if not BOX_HOLDS * size <= hull.sum() <= detect.PAPER_MAX * size or hull.sum() < BOX_RECT * (rw + 1) * (rh + 1) \
            or (reg & hull).sum() < BOX_PAPER * hull.sum() or not rim.any():
        return None
    by = np.bincount(dark[cv2.dilate(rim.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0])
    by[0] = 0
    line = cv2.dilate((dark == np.argmax(by)).astype(np.uint8), np.ones((5, 5), np.uint8)) if by.any() else rim * 0
    if line[rim].mean() < along:
        return None
    return (reg & grown) > 0


def one_paper(im_np, mask):
    """The box `mask` (bool, page size) is bare paper of one colour between its letters. A toned wall has dots all over, and a coloured
    ground round a smaller balloon has two colours: lines beside them can look like a box."""
    import cv2
    ys, xs = np.nonzero(mask)
    z = (slice(int(ys.min()), int(ys.max()) + 1), slice(int(xs.min()), int(xs.max()) + 1))
    m, px = mask[z], im_np[z][:, :, :3].astype(np.int32)
    far = np.abs(px - np.median(px[m], axis=0)).sum(axis=2)
    bare = m & (cv2.dilate((m & (far > INK)).astype(np.uint8), np.ones((5, 5), np.uint8)) == 0)
    return bare.sum() >= PLAIN * m.sum() and (far[bare] <= PAPER_NEAR).mean() >= ONE_PAPER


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
    before the layout left such labels, and the page is merged again. The half of a balloon such a run cut in two (qwen_merge.cut_joined)
    goes back to the balloon it touches and whose box it lies in. A balloon such a run took back (worker/drawn_shape.py) has its box on
    the map again: it is looked at once more. The same map comes back when nothing was to mend."""
    bubbles = lay.get("bubbles") or []
    n = len(bubbles)
    if blab is None:
        return None
    if (blab > n).any():
        import cv2
        out = np.where(blab > n, 0, blab).astype(blab.dtype)
        for k in np.unique(blab[blab > n]):
            half = blab == k
            ys, xs = np.nonzero(half)
            beside = blab[(cv2.dilate(half.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & (blab > 0) & (blab <= n)]
            near, much = np.unique(beside, return_counts=True)
            for i in near[np.argsort(-much, kind="stable")]:   # (the one it touches most: the long cut)
                x0, y0, x1, y1 = bubbles[int(i) - 1]["bbox"]
                if ((xs >= x0 - 1) & (xs <= x1 + 1) & (ys >= y0 - 1) & (ys <= y1 + 1)).mean() >= 0.95:
                    out[half] = i
                    break
        blab = out
    seen = np.bincount(blab.ravel(), minlength=n + 1)
    for i, b in enumerate(bubbles[:250]):
        if not seen[i + 1] and not b.get("drawn"):
            x0, y0, x1, y1 = (max(0, int(v)) for v in b["bbox"])
            z = blab[y0:y1, x0:x1]
            if (z == 0).mean() > 0.5 if z.size else False:   # (one that lies under others has no room of its own)
                blab = blab.copy()
                blab[y0:y1, x0:x1][z == 0] = i + 1
    return blab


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
    found = detect.paper_bubbles(gray, texts, HOLDS)
    first = {t["unit"]["id"]: b for b in found for t in b["texts"]}
    for t in texts:
        b = first.get(t["unit"]["id"])
        r = gathered(gray, t["bbox"]) if b is None or len(b["texts"]) == 1 else None
        steps = r is None and b is None
        if steps:
            r = stepped(gray, t["bbox"])
        if r is None or not one_paper(im_np, r[0]):
            continue
        new = {"mask": r[0], "bbox": r[1], "texts": [t], "whole": True, "steps": steps}
        if b is None:
            found.append(new)
        elif r[0].sum() < INNER * b["mask"].sum() and (r[0] & b["mask"]).sum() > 0.9 * r[0].sum():
            b.update(new)   # (a text box that goes round the whole balloon: its line was taken for a letter)
    for b in found:
        if len(b["texts"]) != 1 or len(bubbles) >= 250:   # two pieces in one box: which of them is said is not known
            continue
        u = b["texts"][0]["unit"]
        if says(im_np, b["mask"], u, src):
            continue
        others = [v["bbox"] for v in units if v is not u and v.get("bbox")]
        mask, box = (b["mask"], b["bbox"]) if b.get("whole") else whole(gray, b, others)
        mid = [(min(lay["h"] - 1, max(0, int(o[1] + o[3]) // 2)), min(lay["w"] - 1, max(0, int(o[0] + o[2]) // 2))) for o in others]
        if any(mask[p] for p in mid):                     # another piece stands in it (its own search found no box)
            continue
        if letters is not None and not b.get("steps"):    # (an inner corner of a box with steps is no bay a letter cut)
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
