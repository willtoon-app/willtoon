# SPDX-License-Identifier: AGPL-3.0-only
"""Captions on the page's paper (the told text beside or between the panels): lettered by rule, in one look for the project.

The artwork planner (worker/art_plan.py) asks a model how each piece off a balloon is to be lettered. For a caption that was three
styles on one page, some of it on its side and over the next panel, at half a minute each. What a caption needs can be measured:

- `is_caption`: a text piece outside every panel, on the page's own paper colour, one ink, enough letters. A page without
  panels has none (nothing tells its paper from its art); a sign, a title in colours and a sound effect stay with the planner.
  One of which the reader read only a few letters is told by its long lines in the page's caption size (`of_page`).
- `letter`: the project's one look (face, weight, capitals: `style`, taken from one planned caption, transapp/art_plan.Captions),
  the caption's own ink colour, the page's caption size, level lines, no edge; its room is the paper round it (`room`), which
  ends at a panel's edge, at other lettering and at the page's margin. The planner's own checks decide whether it is used
  (art_plan.accept); a text too long for its room at a readable size goes to the planner as before.
- `again`: a caption whose text was changed since its look was made (a hand edit, a replacement, an agent's: no model works for
  those) is lettered by the letterer itself, by the same rule and in the look it had; so is one no answer of the planner's was kept for.
- `plain`: a caption that ends with this app's own letterer after all (a frame drawn by hand, far more words than its room holds) has the
  look's font, the caption's ink and the page's caption size there, not the font of the speech."""
import copy

import numpy as np

from .. import art_text, line_looks
from . import letter_spec as L

LETTERS = 6            # fewer letters read: no caption (a page number, a mark, a word of a drawing)
OUTSIDE = 0.05         # at most this share of the piece's box lies in panels
NEAR = 32              # per colour channel: how far from the page's paper still counts as paper (ground.NEAR)
ON_PAPER, RING = 0.7, 0.6   # this share of the box, and of a ring round it, is paper
ONE_INK, INK_NEAR = 0.6, 120   # this share of the strokes' cores lies this near (sum over R, G, B) to their median: one ink
MIN_PAPER = 1000       # px outside the panels: fewer tell no paper colour
STEP = 2               # px: the room grows by strips this wide
BARE = 0.01            # a number's box with at most this share of anything but its paper holds no number
CLEAR = 0.96           # a strip is free with at least this share of paper (specks of an old scan)
STAINED = 0.75         # … or at least this share, and stains for the rest: old paper that is only darker there, no drawing
STAIN, STAIN_HUE = 0.45, 0.2   # a stain keeps at least this share of each of the paper's channels, about the same of all three
GAP = 4                # px kept to a panel and to other lettering
MARGIN = 0.03          # of the page's width / height: the page's margin
MEASURE = 26.0         # a line is at most this many letter heights wide (about 40 letters: a longer one is hard to follow) …
BLOCK = 16.0           # … and no wider than this where the room is high enough: a few even lines beside the panel, no long flat one
GUIDE = 32.0           # px: the lines are measured at this letter height (a line much longer than MEASURE still fits the letterer's picture)
LATIN = 0.75           # a capital letter beside a full-size character of the original, both set in the same size
LIKELY = (0.4, 1.1)    # a measured letter size is this share of sqrt(box area / letters read); outside it was no letter that was measured
STILL = 0.2            # more than this share of the original's strokes seen on the erased page: its old letters are still there
SAME = (0.75, 1.33)    # a caption within this share of the page's middle caption size gets that size: one size on a page
SMALLER = 0.94         # each try is this much smaller, down to SMALLEST x the size
SMALLEST = 0.8
CHANGED = 0.5          # … a changed text (`again`) down to this: no planner takes it over when it needs smaller letters
FAR = 150              # an ink this near (sum over R, G, B) to its ground would be hard to read: black or white then


def _panels(lay):
    from .typeset import page_panels
    out = []
    for p in page_panels(lay or {}):
        q = p.get("bbox") if isinstance(p, dict) else p
        try:
            q = [int(round(float(v))) for v in q[:4]]
        except (TypeError, ValueError, OverflowError):
            continue
        if len(q) == 4 and q[2] > q[0] and q[3] > q[1]:
            out.append([max(0, q[0]), max(0, q[1]), q[2], q[3]])
    return out


def paper_of(pg):
    """-> (the page's paper colour, H x W bool: in a panel) or (None, None) on a page without panels. Kept on the page."""
    if not hasattr(pg, "paper"):
        from .ground import _dominant
        inside = np.zeros((pg.H, pg.W), bool)
        ps = _panels(pg.lay)
        for x0, y0, x1, y1 in ps:
            inside[y0:y1, x0:x1] = True
        ok = bool(ps) and int((~inside).sum()) >= MIN_PAPER
        pg.paper = (_dominant(pg.src[~inside][:, :3].astype(np.int16)), inside) if ok else (None, None)
    return pg.paper


def _box(pg, u):
    x0, y0, x1, y1 = [int(round(float(v))) for v in u["bbox"]]
    return max(0, x0), max(0, y0), min(pg.W, x1), min(pg.H, y1)


def _far(px, colour):
    return np.abs(px.astype(np.int32) - np.asarray(colour, np.int32))


def letters(u):
    return sum(c.isalnum() for c in u.get("src") or "")


def is_caption(pg, u):
    return letters(u) >= LETTERS and _told(pg, u)


def _told(pg, u):
    """Text off the balloons and panels, on the page's paper, in one ink."""
    if u.get("bubble") is not None or u.get("kind") != "text" or u.get("hand") or u.get("low") or not u.get("bbox"):
        return False
    paper, inside = paper_of(pg)
    if paper is None:
        return False
    x0, y0, x1, y1 = _box(pg, u)
    if x1 - x0 < 8 or y1 - y0 < 8 or inside[y0:y1, x0:x1].mean() > OUTSIDE:
        return False
    px = pg.src[y0:y1, x0:x1, :3]
    if (_far(px, paper).max(axis=2) <= NEAR).mean() < ON_PAPER:
        return False
    r = int(min(40, max(8, 0.25 * min(x1 - x0, y1 - y0))))
    wx0, wy0, wx1, wy1 = max(0, x0 - r), max(0, y0 - r), min(pg.W, x1 + r), min(pg.H, y1 + r)
    ring = ~inside[wy0:wy1, wx0:wx1]
    ring[y0 - wy0:y1 - wy0, x0 - wx0:x1 - wx0] = False
    if not ring.any() or (_far(pg.src[wy0:wy1, wx0:wx1, :3], paper).max(axis=2) <= NEAR)[ring].mean() < RING:
        return False
    far = _far(px, paper).sum(axis=2)
    ink = far > INK_NEAR
    if ink.sum() < 30:
        return False
    core = px[ink & (far >= np.median(far[ink]))]
    return bool((_far(core, np.median(core, axis=0)).sum(axis=1) <= INK_NEAR).mean() >= ONE_INK)


def _ink(facts, ground):
    """The measured ink colour (hollow letters: their outline's) that can be read on `ground` (the erased pixels) -> "#rrggbb" or None."""
    ground = np.median(ground[:, :, :3].reshape(-1, 3), axis=0)
    for k in ("src_fill", "src_outline"):
        f = str(facts.get(k) or "")
        try:
            rgb = [int(f[i:i + 2], 16) for i in (1, 3, 5)]
        except ValueError:
            continue
        if _far(np.array(rgb), ground).sum() >= FAR:
            return f
    return None


def of_page(pg):
    """The page's captions in reading order -> [{"unit", "letters", "px": the original's letter size or None, "ink": its colour or
    None}]. Kept on the page."""
    if not hasattr(pg, "captions"):
        from .agent_letters import _facts_of
        out, few = [], []
        for i, u in enumerate(pg.lay.get("units") or []):
            n = letters(u)
            if n and _told(pg, u):
                f = _facts_of(u, pg.bmap, pg.src, pg.clean, pg.tlab)
                x0, y0, x1, y1 = _box(pg, u)
                px, ink = f.get("src_px"), _ink(f, pg.clean[y0:y1, x0:x1])
                ok = px and LIKELY[0] <= px / ((x1 - x0) * (y1 - y0) / n) ** 0.5 <= LIKELY[1]
                if n >= LETTERS:
                    out.append((i, {"unit": u["id"], "letters": n, "px": px if ok else None, "ink": ink}))
                elif px:
                    few.append((i, px, max(x1 - x0, y1 - y0), {"unit": u["id"], "letters": n, "px": None, "ink": ink}))
        mid = _middle([c for _i, c in out])
        out += [(i, c) for i, px, long, c in few if mid and SAME[0] <= px / mid <= SAME[1] and long >= LETTERS * mid]
        pg.captions = [c for _i, c in sorted(out, key=lambda v: v[0])]
    return pg.captions


def _middle(captions):
    got = sorted(c["px"] for c in captions if c.get("px"))
    return got[len(got) // 2] if got else None


def size_of(pg, own):
    """The original's letter size a caption is lettered by: the page's middle caption size when its own is near that."""
    mid = _middle(of_page(pg))
    return mid if mid and (not own or SAME[0] <= own / mid <= SAME[1]) else own


def _free(pg, paper):
    """-> (H x W bool: the erased page's bare paper, that or a stain in it). Kept on the page: every caption's room asks for it."""
    if getattr(pg, "free", None) is None or pg.free[0] is not pg.clean:
        free = _far(pg.clean[:, :, :3], paper).max(axis=2) <= NEAR + 8
        part = pg.clean[:, :, :3] / np.maximum(np.asarray(paper, np.float32), 1)
        low, high = part.min(axis=2), part.max(axis=2)
        pg.free = pg.clean, free, free | (low >= STAIN) & (high <= 1.1) & (high - low <= STAIN_HUE)
    return pg.free[1:]


def empty_numbers(pg):
    """The boxes of the page's numbers that hold bare paper on the erased page (as Piece.others has them): a number that was also read as
    the beginning of a caption is erased with it, and the caption's words have it; its box may also have stood beside it."""
    if getattr(pg, "gone", None) is None or pg.gone[0] is not pg.clean:
        out = []
        for v in pg.units.values():
            if v.get("bbox") and art_text.number(v):
                x0, y0, x1, y1 = _box(pg, v)
                px = pg.clean[y0:max(y0, y1), x0:max(x0, x1), :3].reshape(-1, 3)
                if len(px) and (_far(px, np.median(px, axis=0)).max(axis=1) > NEAR).mean() <= BARE:
                    out.append([int(round(c)) for c in v["bbox"]])
        pg.gone = pg.clean, out
    return pg.gone[1]


def rooms(pc):
    """The rooms a caption is tried in, one after another -> [(room, the boxes of other lettering it is judged by)]: the free paper round
    it (`room`); the same with the place of a number that is not there any more; where a printed number at its side ends that paper, what
    is free below and above the number; and beside a piece whose box overlaps its own (columns the reader took in twice), its own side of
    the middle between them."""
    pg, gone = pc.pg, empty_numbers(pc.pg)
    box, first = _box(pg, pc.u), room(pc)
    others, numbers, ids = [b for b in pc.others if b not in gone], [], {}
    for v in pg.units.values():
        b = [int(round(c)) for c in v.get("bbox") or ()]
        if v["id"] != pc.u["id"]:
            ids.setdefault(tuple(b), v["id"])
        if b in others and art_text.number(v) and b[1] < box[3] and b[3] > box[1] and b[0] <= first[2] + 2 * GAP and b[2] >= first[0] - 2 * GAP:
            numbers.append(b)
    out = [(first, others)] + ([(room(pc, None, others), others)] if gone else [])
    for b in numbers:
        for part in ((box[0], b[3] + GAP, box[2], box[3]), (box[0], box[1], box[2], b[1] - GAP)):
            if 3 * (part[3] - part[1]) >= box[3] - box[1]:
                out.append((room(pc, part, others), others))
    mine, theirs = list(box), []
    for b in others:
        over = [min(b[i + 2], box[i + 2]) - max(b[i], box[i]) for i in (0, 1)]
        if min(over) > 0 and b not in numbers:
            i, b = int(over[1] < over[0]), list(b)
            mid = max(b[i], box[i]) + over[i] // 2
            if (b[i] + b[i + 2], ids.get(tuple(b), 0)) > (box[i] + box[i + 2], pc.u["id"]):   # (one place read twice: by the line's number)
                mine[i + 2], b[i] = min(mine[i + 2], mid), mid
            else:
                mine[i], b[i + 2] = max(mine[i], mid), mid
        theirs.append(b)
    if theirs != others and all(2 * (mine[i + 2] - mine[i]) >= box[i + 2] - box[i] for i in (0, 1)):
        out.append((room(pc, mine, theirs), theirs))
    return [r for i, r in enumerate(out) if r not in out[:i]]


def room(pc, part=None, others=None):
    """The free paper round a caption -> [x0, y0, x1, y1] (page px): its own box (or this `part` of it), grown sideways and then up and
    down over paper, up to a panel, other lettering, a balloon and the page's margin. The paper between
    it and another piece off the balloons is halved (across their wider gap): each is lettered without knowing the other's new
    letters. A printed number, address or sign (art_text.same) stays as it is, so it only keeps its own place. `others`: the boxes nothing is
    lettered in, when they are not simply those of the page's other pieces."""
    pg = pc.pg
    paper, inside = paper_of(pg)
    x0, y0, x1, y1 = part or _box(pg, pc.u)
    free, stain = _free(pg, paper)
    shut = inside | (pg.blab > 0)
    for bx0, by0, bx1, by1 in pc.others if others is None else others:
        shut[max(0, by0):max(0, by1), max(0, bx0):max(0, bx1)] = True
    mx, my = int(MARGIN * pg.W), int(MARGIN * pg.H)
    lim = [min(mx, x0), min(my, y0), max(pg.W - mx, x1), max(pg.H - my, y1)]

    for v in pg.units.values():
        if v["id"] == pc.u["id"] or v.get("bubble") is not None or not v.get("bbox") or art_text.same(v):
            continue
        ox0, oy0, ox1, oy1 = _box(pg, v)
        gap, side = max((x0 - ox1, 0), (y0 - oy1, 1), (ox0 - x1, 2), (oy0 - y1, 3))
        if side == 0:
            lim[0] = max(lim[0], min(x0, x0 - gap // 2))
        elif side == 1:
            lim[1] = max(lim[1], min(y0, y0 - gap // 2))
        elif side == 2:
            lim[2] = min(lim[2], max(x1, x1 + gap // 2))
        else:
            lim[3] = min(lim[3], max(y1, y1 + gap // 2))

    def ok(a0, b0, a1, b1):
        z = np.s_[max(0, b0):b1, max(0, a0):a1]
        if not shut[z].size or shut[z].any():
            return False
        got = free[z].mean()
        return bool(got >= CLEAR or got >= STAINED and stain[z].mean() >= CLEAR)
    for sides in ((0, 2), (1, 3)):
        going = set(sides)
        while going:
            for s in list(going):
                if s == 0:
                    go = x0 - STEP >= lim[0] and ok(x0 - STEP - GAP, y0, x0, y1)
                    x0 -= STEP * go
                elif s == 2:
                    go = x1 + STEP <= lim[2] and ok(x1, y0, x1 + STEP + GAP, y1)
                    x1 += STEP * go
                elif s == 1:
                    go = y0 - STEP >= lim[1] and ok(x0, y0 - STEP - GAP, x1, y0)
                    y0 -= STEP * go
                else:
                    go = y1 + STEP <= lim[3] and ok(x0, y1, x1, y1 + STEP + GAP)
                    y1 += STEP * go
                if not go:
                    going.discard(s)
    return [int(v) for v in (x0, y0, x1, y1)]


def _whole(pc, box, size, others):
    """The piece as the planner's checks look at it, with all of `box` in the picture (the planner's own picture of a narrow column
    ends a little beside the column) and the letter size that is believed."""
    pg, out = pc.pg, copy.copy(pc)
    b = _box(pg, pc.u)
    cx0, cy0 = (max(0, int(min(box[i], b[i])) - 2 * GAP) for i in (0, 1))
    cx1, cy1 = (min(n, int(max(box[i], b[i])) + 2 * GAP) for i, n in ((2, pg.W), (3, pg.H)))
    s = pc.s
    out.f = dict(pc.f, crop=[cx0, cy0, cx1, cy1], crop_size=[cx1 - cx0, cy1 - cy0], size=[int((cx1 - cx0) * s), int((cy1 - cy0) * s)],
                 box=[round((float(v) - o) * s, 1) for v, o in zip(pc.u["bbox"], (cx0, cy0, cx0, cy0))])
    out.clean_c = pg.clean[cy0:cy1, cx0:cx1].copy()
    out.facts = dict(pc.facts, src_px=size)
    out.others = others
    return out


def ink_of(pc):
    """The caption's own ink colour as measured (white on a dark page stays white), else that of the page's first caption with one,
    else black or white."""
    x0, y0, x1, y1 = _box(pc.pg, pc.u)
    return _ink(pc.facts, pc.pg.clean[y0:y1, x0:x1]) or _any_ink(pc.pg, pc.u)


def _any_ink(pg, u):
    x0, y0, x1, y1 = _box(pg, u)
    ground = pg.clean[y0:y1, x0:x1]
    other = next((c["ink"] for c in of_page(pg) if c["ink"]), None)
    return _ink({"src_fill": other}, ground) or ("#000000" if np.median(ground[:, :, :3]) > 127 else "#ffffff")


def _words(pc, text):
    """The pieces a line may be broken between, and what joins them (the letterer's own rules: letter_h.tokens_of)."""
    from . import letter_h
    toks, joiner = letter_h.tokens_of(" ".join(str(text).split()), pc.dst)
    out = []
    for t in toks:
        if t[:1] in (letter_h.GLUE, letter_h.SOFT) and out:
            out[-1] += t[1:]
        elif t.strip():
            out.append(t)
        elif out:   # (the space between two words of a name in a Japanese or Chinese line)
            out[-1] += t
    return out, joiner


def even_lines(words, n, joiner, width):
    """`words` in exactly n lines as equally long as they can be (the least sum of squared line lengths; `width`: a text's length),
    as a letterer breaks a caption: no line of one short word between long ones. None with fewer words than lines."""
    if not 1 <= n <= len(words):
        return None
    gap, at = width(joiner) if joiner else 0.0, [0.0]
    for w in words:
        at.append(at[-1] + width(w) + gap)
    best, cut = [0.0] + [float("inf")] * len(words), []
    for k in range(1, n + 1):          # best[j]: the first j words in k lines; cut[k - 1][j]: where the last of them begins
        got, frm = [float("inf")] * (len(words) + 1), [0] * (len(words) + 1)
        for j in range(k, len(words) - (n - k) + 1):
            got[j], frm[j] = min((best[i] + (at[j] - at[i] - gap) ** 2, i) for i in range(k - 1, j))
        best = got
        cut.append(frm)
    out, j = [], len(words)
    for frm in reversed(cut):
        out.insert(0, joiner.join(words[frm[j]:j]).rstrip())
        j = frm[j]
    return out


def letter(pc, style, had=None):
    """One caption lettered in the project's look -> the same answer as Piece.check gives for a model's answer ("usable",
    "spec", "check", "accept") or {"usable": False, "why"}. `had` (again): what the caption had before its text was changed,
    {"spec": its lettering or None, "by": the line's own size, "frame": a text frame drawn by hand or None, "of": the line as
    found, `pc.u` standing where it was moved to}: its colour, font, direction and edge stay, its letters are as high as before
    or as the page's captions, whichever is more."""
    from .art_plan import EDGE_MIN, EDGE_SHARE, accept, good
    px = size_of(pc.pg, next((c["px"] for c in of_page(pc.pg) if c["unit"] == pc.u["id"]), None))
    was, frame = ((had or {}).get(k) or None for k in ("spec", "frame"))
    if not px and was:
        px = was["letter_height_px"] / (LATIN if L.script_of(pc.text) in ("latin", "cyrillic", "greek") else 1.0)
    if not px:
        return {"usable": False, "why": "no size"}
    bx0, by0, bx1, by1 = _box(pc.pg, (had or {}).get("of") or pc.u)
    old, now = (_far(a[by0:by1, bx0:bx1, :3], paper_of(pc.pg)[0]).sum(axis=2) > INK_NEAR for a in (pc.pg.src, pc.pg.clean))
    if old.any() and now[old].mean() > STILL:
        return {"usable": False, "why": "not erased"}
    bx0, by0, bx1, by1 = _box(pc.pg, pc.u)
    flat = was["writing"] != "vertical" if was else not (pc.vertical and pc.can_vertical)
    upper = bool(style.get("upper")) or pc.caps
    words, joiner = _words(pc, pc.text.upper() if upper else pc.text)
    if not words:
        return {"usable": False, "why": "no text"}
    size = px
    if L.script_of(pc.text) in ("latin", "cyrillic", "greek"):
        px *= LATIN
    if had:
        px = max(px * had["by"], was["letter_height_px"] if was else 0.0)
    base = {"face": style.get("face") or "sans_bold", "weight": style.get("weight") or 2, "italic": bool(style.get("italic")),
            "fill": ink_of(pc), "outline": None, "shadow": None, "writing": "horizontal" if flat else "vertical",
            "align": "center", "angle_deg": 0.0, "bend": 0.0, "quad": None, "tracking": 0.0}
    if was:
        base.update({k: was[k] for k in ("font", "fill") if was.get(k)})
    if style.get("font"):
        base["font"] = style["font"]
    sizes = {}
    try:
        path, index = L._font_path_and_flags(dict(base, shipped_only=pc.pg.shipped), "".join(words), pc.dst)[:2]
        width = L._truetype(path, int(GUIDE), index).getlength
    except Exception:   # noqa: BLE001 - no such font: the letters are counted
        width = len

    def block(n):
        if n not in sizes:
            lines = even_lines(words, n, joiner, width)
            got = None
            if lines:
                try:
                    _im, log = L.render_spec(dict(base, lines=lines, letter_height_px=GUIDE, center=[4.0, 4.0]), (8, 8),
                                             lang=pc.dst, shipped_only=pc.pg.shipped)
                    got = log.get("text_size_px")
                except Exception:
                    got = None
            sizes[n] = (lines, float(got[0]) / GUIDE, float(got[1]) / GUIDE) if got else None
        return sizes[n]

    def fitted(place, h):
        """Its letters `h` px high in this room, or None: they do not fit there."""
        (x0, y0, x1, y1), others = place
        m = 0.0 if frame else max(float(EDGE_MIN), EDGE_SHARE * h)
        rw, rh = x1 - x0 - 2 * m, y1 - y0 - 2 * m
        lines = range(1, min(len(words), line_looks.MAX_LINES) + 1)
        for n, wide in [(n, BLOCK) for n in lines if flat] + [(n, MEASURE) for n in lines]:
            across, along = (min(rw, wide * h), rh) if flat else (rw, min(rh, wide * h))
            s = block(n)
            if s is None or s[1] * h > across or s[2] * h > along:
                continue
            w2, h2 = s[1] * h / 2.0, s[2] * h / 2.0
            cx = min(max((bx0 + bx1) / 2.0, x0 + m + w2), x1 - m - w2)
            cy = min(max((by0 + by1) / 2.0, y0 + m + h2), y1 - m - h2)
            edge = line_looks.sized(dict(was, quad=None), h / was["letter_height_px"], pc.pg.W, pc.pg.H)[0] if was else {}
            raw = dict(base, lines=s[0], letter_height_px=round(h, 2), center=[round(cx, 1), round(cy, 1)],
                       outline=edge.get("outline"), shadow=edge.get("shadow"))
            try:
                spec, _clamps = line_looks.check_spec(raw, pc.pg.W, pc.pg.H, pc.dst, pc.text)
                layer, at, log = line_looks.draw({"v": 1, "by": "model", "for": "", "t": 0, "spec": spec}, pc.pg.W, pc.pg.H,
                                                 pc.dst, shipped_only=pc.pg.shipped)
            except Exception as e:   # noqa: BLE001 - the planner takes the line then
                return {"usable": False, "why": e.__class__.__name__}
            if layer is None:
                return {"usable": False, "why": "nothing drawn"}
            _comp, chk = _whole(pc, (x0, y0, x1, y1), size, others).measure(spec, layer, at, log)
            return {"usable": True, "spec": spec, "check": chk, "accept": accept(chk), "room": [x0, y0, x1, y1]}
        return None

    places, k, first = [(frame, pc.others)] if frame else rooms(pc), 1.0, None
    while k >= (CHANGED if had else SMALLEST):      # (every room at this size before smaller letters in the first one)
        for place in places:
            got = fitted(place, px * k)
            if got and got["usable"] and (good(got["check"]) if was else got["accept"]):
                return got
            first = first or got
        if first and (len(places) == 1 or k * SMALLER < SMALLEST):
            break
        k *= SMALLER
    return first or {"usable": False, "why": "no room"}


def again(pg, u, e, text, dst, project=None):
    """A caption whose translation is another one than its lettering was made for (`e`: its trans entry), in the look it had, or one no
    answer of the planner's was kept for -> the record of a lettering for the text it has now (line_looks), or None: no such line, or no
    room for it even in small letters (this app's letterer takes it then: `plain`).

    The look: the lettering the planner kept for the earlier text, which stays beside the line; without one (it was dropped with
    the text) the project's caption look (`project`: job.json `caption_look`). A size, font or frame of the line's own is
    taken over when it belongs to that lettering (letter_write.new_text); a line that got one on this app's plain letters,
    or has a direction of its own, keeps those, and a lettering of an agent's or a person's is never taken up here. Its place:
    the free paper round it; round the place it was moved to; or the text frame drawn for it.
    Nothing is asked of a model and nothing is stored: the same line gives the same letters each time."""
    from .art_plan import EDGE_MIN, EDGE_SHARE, Piece, good
    from .typeset import strip_tag
    look, tr, art = e.get("look"), line_looks.tr_of(e), e.get("art")
    kind = line_looks.kind(look)
    was = look["spec"] if kind == "spec" and look.get("by") == "model" else None
    if e.get("dir") or kind is not None and (was is None or look.get("for") == tr):
        return None
    if any(e.get(k) is not None for k in ("scale", "font", "box")) and not (was and look.get("for") == ""):
        return None
    project = project if isinstance(project, dict) and project.get("dst") == dst else {}
    if was is None and (not project or not isinstance(art, dict) or art.get("got") != "app" and (art.get("got") != "look" or art.get("for") == tr)):
        return None
    if all(c["unit"] != u["id"] for c in of_page(pg)):
        return None
    style, frame, at = dict(project), None, None
    if was:
        drawn = "".join("".join(was["lines"]).split())
        plain = "".join((strip_tag(look.get("for")) or text).split())
        style.update({k: was.get(k) for k in ("face", "weight", "italic")}, upper=drawn == drawn.upper() and plain != plain.upper())
    if e.get("font"):
        style["font"] = e["font"]
    if e.get("box"):
        frame = at = [int(v) for v in e["box"]]
    elif was and any(look.get("off") or ()):       # (moved by hand: from the place its letters had there)
        layer, (x, y), _log = line_looks.draw(look, pg.W, pg.H, dst, shipped_only=pg.shipped)
        ink = layer.getchannel("A").getbbox() if layer is not None else None
        edge = int(max(float(EDGE_MIN), EDGE_SHARE * was["letter_height_px"])) + 1      # (as `letter` keeps it free)
        at = [v + d for v, d in zip(ink, (x - edge, y - edge, x + edge, y + edge))] if ink else None
    pc = Piece(pg, u, text, dst)
    pc.col = None                                  # (no reading back: the letterer's process loads no reader for it)
    if at:
        pc.u = dict(u, bbox=at)
    r = letter(pc, style, {"spec": was, "by": float(e.get("scale") or 1.0), "frame": frame, "of": u})
    if not r.get("usable") or not (good(r["check"]) if was else r["accept"]):
        return None
    return {"v": line_looks.V, "by": "model", "for": tr, "t": (look or {}).get("t") or 0, "spec": r["spec"]}


def plain(pg, tr, dst, project, done=()):
    """The page's captions this app's letterer letters itself (their words changed too much for their room, a size or a text frame somebody gave
    them on its letters; `done`: the lines lettered already), as the project's caption look has them -> {unit id: {"font": its key,
    "fill": (r, g, b), "upper", "px": the font size that gives the page's caption size or None, "panels": H x W bool: no letters
    there}}. One with a font of its own keeps it, and one an agent's or a person's lettering stands beside is left to them. None where the
    look's font is not one of the language's fonts (this app's letterer has only those)."""
    from .. import langs
    from .common import dilate
    if not isinstance(project, dict) or project.get("dst") != dst:
        return {}
    out = {}
    try:
        units = pg.lay.get("units") or []
        left = {u["id"] for u in units if u["id"] not in done and line_looks.tr_of(tr.get(u["id"]) or {})
                and (line_looks.kind(tr[u["id"]].get("look")) is None or tr[u["id"]]["look"].get("by") == "model") and _told(pg, u)}
        shut = dilate(paper_of(pg)[1], GAP) if left else None
        for c in (c for c in (of_page(pg) if left else ()) if c["unit"] in left):
            text = str(line_looks.tr_of(tr[c["unit"]]))
            path, index, key = L._font_path_and_flags({k: project.get(k) for k in ("face", "weight", "italic")} | {"shipped_only": pg.shipped}, text, dst)[:3]
            if key not in langs.TARGETS[dst].fonts:
                continue
            high, px = L._ink_height(path, index, 200, L._probe_char(text)), size_of(pg, c["px"])
            px = px and px * (LATIN if L.script_of(text) in ("latin", "cyrillic", "greek") else 1.0)
            ink = c["ink"] or _any_ink(pg, pg.units[c["unit"]])
            out[c["unit"]] = {"font": key, "fill": tuple(int(ink[i:i + 2], 16) for i in (1, 3, 5)), "upper": bool(project.get("upper")),
                              "px": int(round(px * 200 / high)) if px and high else None, "panels": shut}
    except Exception:   # noqa: BLE001 - the project's font then, as any line
        return {}
    return out
