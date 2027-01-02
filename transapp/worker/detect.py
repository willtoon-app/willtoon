# SPDX-License-Identifier: AGPL-3.0-only
"""detect: find the text (layout model), read it (OCR engine of the source language) -> layout/<page>.json + masks.

Layout model: koharu-layout-highres, RF-DETR Seg 2XL (Apache-2.0, Mayo Takanashi): text / onomatopoeia / bubble / panel boxes
and masks. Every rule below records a fix from a real page."""
import math
import os

import numpy as np
from PIL import Image

from .. import checks, langs
from . import bare_shape, drawn_shape, ground, lang_look, see_through
from . import ocr as ocr_mod
from .common import (PUNCT, device, emit, gpu_page_mp, job_options, load_rgb, models_dir, pages_of, read_json, save_picture,
                     src_path, write_json)

CLASSES = {0: "text", 1: "sfx", 2: "bubble", 3: "panel"}
THRESH = {"text": 0.25, "sfx": 0.3, "bubble": 0.5, "panel": 0.4}   # the model card's recommended thresholds


def layout_dir(mdir=None):
    return os.path.join(mdir or models_dir(), "koharu-layout-highres")


def load_layout(mdir=None):
    import logging
    from rfdetr import RFDETRSeg2XLarge
    from safetensors.torch import load_file
    ldir = layout_dir(mdir)
    cfg = read_json(os.path.join(ldir, "config.json"), {})
    logging.getLogger("rf-detr").setLevel(logging.ERROR)
    m = RFDETRSeg2XLarge(pretrain_weights=None, num_classes=4, resolution=int(cfg.get("resolution", 1920)),
                         device=device())
    net = m.model.model
    net.load_state_dict(load_file(os.path.join(ldir, "model.safetensors")), strict=True)
    net.eval()
    m.model.num_select = int(cfg.get("num_select", 160))
    try:
        m.model.postprocess.num_select = m.model.num_select
    except Exception:
        pass
    m.model.postprocess = KeptMasks(m.model.postprocess, m.model.num_select)
    return m


class KeptMasks:
    """RF-DETR's post-process with each mask left as the model made it: its logits at the model's own resolution, kept
    here (`logits`, with the `scores`) rather than handed to supervision (which takes yes / no masks only). The package's
    own post-process scaled all num_select masks (160) to the page's full size at once on the graphics card, 5 bytes x 160
    for each page pixel: a 16 MP page asked for 10 GB and ran out on a 12 GB card. `take` gives the masks of the finds
    predict kept, and `page_mask` scales them one at a time, the same way."""

    def __init__(self, post, num_select):
        self.post, self.num_select = post, num_select
        self.logits = self.scores = None

    def __call__(self, outputs, target_sizes):
        import torch
        masks = outputs.get("pred_masks")
        res = self.post({k: v for k, v in outputs.items() if k != "pred_masks"}, target_sizes=target_sizes)
        self.logits = self.scores = None
        if masks is not None:   # the same top num_select queries the post-process picked (its boxes, scores, labels)
            logits = outputs["pred_logits"]
            top = torch.topk(logits.sigmoid().view(logits.shape[0], -1), self.num_select, dim=1)[1] // logits.shape[2]
            self.logits = [masks[i][top[i]] for i in range(len(res))]
            self.scores = [r["scores"] for r in res]
        return res

    def take(self, threshold, n):
        """The mask logits (n x h x w, numpy) of the `n` finds predict kept from the one page just looked at: those scoring
        over `threshold`, in their order (predict's own rule); None when none are stored. They are let go of here."""
        logits, scores, self.logits, self.scores = self.logits, self.scores, None, None
        if logits is None:
            return None
        lg = logits[0][scores[0] > threshold]
        if len(lg) != n:
            raise RuntimeError(f"the layout model's masks do not match its finds ({len(lg)} for {n})")
        return lg.float().cpu().numpy()


def page_mask(m, W, H):
    """One find's mask at the page's size (H x W, bool). From the model's logits (float, its own resolution): scaled as
    RF-DETR scales them (bilinear, corners not aligned, > 0), on the graphics card when there is one, 5 bytes a page pixel
    for this one mask (64 MP: 320 MB). A yes / no mask of another size (a stand-in model) is scaled to the page's size."""
    m = np.asarray(m)
    if m.dtype == bool:
        if m.shape == (H, W):
            return m
        return np.asarray(Image.fromarray(m).resize((W, H), Image.NEAREST), dtype=bool)
    import torch
    import torch.nn.functional as F
    t = torch.from_numpy(np.ascontiguousarray(m, dtype=np.float32))[None, None].to(device())
    with torch.no_grad():
        out = F.interpolate(t, size=(H, W), mode="bilinear", align_corners=False)[0, 0] > 0.0
    return out.cpu().numpy()


def layout_size(W, H, mp=None):
    """(w, h) the layout model is given a W x H page at: the page's own size up to `mp` megapixels (limits.gpu_page_mp),
    else the page scaled down to that many, its sides in the same ratio."""
    lim = gpu_page_mp() if mp is None else float(mp)
    if W * H <= lim * 1e6:
        return W, H
    k = math.sqrt(lim * 1e6 / (W * H))
    return max(1, int(W * k)), max(1, int(H * k))


def layout_items(layout, im, mp=None, floor=None, faint=None):
    """The layout model's finds on a page: [{"cls", "score", "bbox", "mask"}], boxes and masks in the page's own pixels;
    a find under its class's threshold or under 3 px a side is left out. A page over `mp` megapixels (limits.gpu_page_mp)
    goes to the model scaled down to that size (layout_size): the model looks at 1920 x 1920 whatever it is given, but
    the picture it is given goes to the graphics card first, 12 bytes a pixel; the boxes are scaled back. The masks come
    at the page's full size either way (page_mask). A page within the size reaches the model as it is. `faint`: a list that
    gets the balloons the model is less sure of (FAINT to its threshold), with their masks (faint_balloons looks at them)."""
    import torch
    W, H = im.size
    w, h = layout_size(W, H, mp)
    work = im if (w, h) == (W, H) else im.resize((w, h), Image.LANCZOS)
    sx, sy = W / w, H / h
    # `floor`: the lowest class threshold to ask the model for, instead of the least of THRESH. The leftover check
    # (MissedText §A) asks lower on purpose: it exists to find what the project's own pass did not, so reusing that pass's
    # thresholds would hide exactly the misses it is looking for. What is found is then judged by its TEXT, not its score.
    thr = min(THRESH.values()) if floor is None else float(floor)
    with torch.no_grad():
        det = layout.predict(work, threshold=thr)
    masks = det.mask if getattr(det, "mask", None) is not None else None
    post = getattr(getattr(layout, "model", None), "postprocess", None)
    if masks is None and isinstance(post, KeptMasks):
        masks = post.take(thr, len(det))
    items = []
    for i in range(len(det)):
        cls = CLASSES.get(int(det.class_id[i]), "?")
        score = float(det.confidence[i])
        weak = faint is not None and cls == "bubble" and FAINT <= score < THRESH[cls] and masks is not None
        if cls == "?" or score < (THRESH[cls] if floor is None else min(THRESH[cls], float(floor))) and not weak:
            continue
        box = [float(v) for v in det.xyxy[i]]
        if work is not im:
            box = [box[0] * sx, box[1] * sy, box[2] * sx, box[3] * sy]
        box = [max(0.0, box[0]), max(0.0, box[1]), min(float(W), box[2]), min(float(H), box[3])]
        if box[2] - box[0] < 3 or box[3] - box[1] < 3:
            continue
        (faint if weak else items).append({"cls": cls, "score": score, "bbox": box, "mask": None if masks is None else page_mask(masks[i], W, H)})
    return items


def _iou(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _inside(box, outer):
    """Share of `box`'s area that lies inside `outer`."""
    x0, y0, x1, y1 = max(box[0], outer[0]), max(box[1], outer[1]), min(box[2], outer[2]), min(box[3], outer[3])
    inter = max(0, x1 - x0) * max(0, y1 - y0)
    a = (box[2] - box[0]) * (box[3] - box[1])
    return inter / a if a > 0 else 0.0


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


PAPER_TOL = 44        # how far a pixel may be from the paper's grey level and still be paper
PAPER_MAX = 6.0       # a paper box is at most this many times the area of the text in it
PAPER_OFF = 0.25      # the text sits near the middle of its box: centre offset at most this share of the box
PAPER_SOLID = 0.8     # the region fills at least this share of its convex hull (a balloon, a box; not a leak)
PAPER_FILLS = 0.8     # the region is at least this share of the text box it was found from (a caller may ask for less)
FAINT = 0.3           # faint_balloons: the least score of a balloon the layout model is not sure of (THRESH: 0.5)
FAINT_STEP = 40       # ... and the least step of colour (sum over R, G, B) at its edge
FAINT_EDGE = 0.85     # ... along this share of the edge
LOBE_NECK = 0.7       # joined_lobes: the neck is at most this share of the narrower balloon's width along it
LOBE_SOLID = 0.93     # joined_lobes: a map that fills this share of its hull is one balloon
LOBE_SOLID_TWO, LOBE_TWO = 0.985, ((0.4, 0.9, 0), (0.3, 1.1, 0.75))   # ... the fullest map that is still looked at twice (a small balloon on a large one: 0.98 on a real page), and the ways where the finder itself wrote two paragraphs, or its rows part at one gap (qwen_merge.part_finds)
LOBE_APART = 1.3      # ... the two texts stand this many letters apart (the lines of one text: under one)
LOBE_OVER = 0.02      # ... at most this share of a text's ink lies past the cut
PART_HELD = 0.95      # _shapes: this share of a text's place on the map is in its own shape
HOLE = 0.05           # filled_up: a hole this large in a map (share of it) is no letter
BITE = 0.03           # filled_up: a part of a cut map lacks this much of its own paper, measured on it, at least: a ragged map
BRIDGE = 1.2          # _shapes: what is thinner than so many letters (the smallest text's) holds no words: a bridge between two balloons, a tail
BROAD = 2.0           # ... then this, for a broad bridge (each balloon is still there without its edge: it holds a line of words and room round it)
LOBE_LOOSE = ((1.0, 0.8, 0), (0.4, 0.5, 0))   # ... second look, spikes and tails off: (texts so many times LOBE_APART apart, neck at most this share of the narrower one's width, notches so many letters deep)
LOBE_DEEP = ((0.6, 0.9, 0.75), (0.9, 1.25, 0.5))   # ... or a broad neck between two deep notches (a small balloon on a large one is hardly wider than its neck: texts well apart), also in a map as full as LOBE_SOLID_TWO (of 340 balloons with two texts on ordinary pages 4 have a pair of notches between them, 3 are two balloons, the fourth: 1.16 wide, 0.57 deep)
LOBE_FINDS, FINDS_FULL = ((0.33, 0.95, 0.45), (0.7, 1.0, 0.5), (0.2, 0.6, 1.4)), (0.87, 0.02, 0.97)   # ... third look, where the finder gave the words on the two sides one by one (qwen_merge.cut_joined): nearer texts and flatter notches will do (a neck as broad as the balloon only between texts well apart, texts close together only at a narrow neck between deep notches: two bites between the lines of one text are neither), when each side is as full as this and so much fuller than the whole, which is no fuller than the last
LOBE_LIKE = (5, 0.7, 0.76, 1.2)   # ... but not across ONE shout or cloud: so many other notches this deep (share of the pair's shallower one), the neck this share of the wider part's width, the deeper one at most so many times the deepest other
CHAIN = (8, 16)       # _neck, chain: looked for among so many texts at most, by so many of the deepest notches (each cut asks for the next one)
OUT_AGAIN = 0.3       # _more_notches: between two notches the outline comes out again by so much of the notch's depth (three balloons on real pages: 0.4 to 1.2; one bite: 0, its rough edge 0.2)
LOBE_MORE = 0.03      # ... each of the two fills so much more of its own than the pair, and 0.9 at least
PAPER_JOINED = 0.9    # a region with several texts that fills less of its hull than this = joined balloons: one per text


def _solidity(mask):
    """Share of its convex hull a shape fills (1 = convex)."""
    import cv2
    cs, _h = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return 0.0
    c = max(cs, key=cv2.contourArea)
    hull = cv2.contourArea(cv2.convexHull(c))
    return float(mask.sum()) / hull if hull > 0 else 0.0


def paper_region(gray, box, others=(), fills=PAPER_FILLS):
    """The closed region of plain paper a text box sits in (a balloon, a caption box): -> (mask of a window, (x, y) of the
    window on the page, [x0, y0, x1, y1] of the region on the page) or None. `gray` = the page as uint8 HxW. The paper level
    is the commonest grey of the text box (light or dark). The region grows from the paper between the letters (not from the
    box itself: its corners poke through a round balloon's outline), after an opening that cuts narrow leaks and tails; the
    letters' own strokes are filled in. None when the region reaches the window's edge (open: artwork background, page
    margin), is not a solid shape, or does not hold most of the text box."""
    import cv2
    H, W = gray.shape
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return None
    m = int(1.2 * max(w, h)) + 40
    wx0, wy0, wx1, wy1 = max(0, x0 - m), max(0, y0 - m), min(W, x1 + m), min(H, y1 + m)
    paper = int(np.bincount((gray[y0:y1, x0:x1] >> 4).ravel(), minlength=16).argmax()) * 16 + 8
    same = (np.abs(gray[wy0:wy1, wx0:wx1].astype(np.int16) - paper) <= PAPER_TOL).astype(np.uint8)
    bx0, by0, bx1, by1 = x0 - wx0, y0 - wy0, x1 - wx0, y1 - wy0
    # the letters' strokes count as paper for the opening (else the paper between tight lines vanishes): every dark blob
    # that lies wholly inside the text box; a blob that crosses the box's edge (a balloon outline, a frame) stays
    filled = same.copy()
    # (the same for the other text boxes `others` in the window: two paragraphs of one caption box)
    wh, ww = filled.shape
    for ob in (box, *others):
        # a little wider than the text box: the layout model's box often cuts through the first or last letters, and a
        # letter left dark next to the outline would become a bay of the region (and then not be erased)
        e = max(6, int(0.15 * min(ob[2] - ob[0], ob[3] - ob[1])))
        ax0, ay0 = max(0, int(round(ob[0])) - e - wx0), max(0, int(round(ob[1])) - e - wy0)
        ax1, ay1 = min(ww, int(round(ob[2])) + e - wx0), min(wh, int(round(ob[3])) + e - wy0)
        if ax1 - ax0 < 4 or ay1 - ay0 < 4:
            continue
        sub = filled[ay0:ay1, ax0:ax1]
        n_ink, ink = cv2.connectedComponents((sub == 0).astype(np.uint8), connectivity=8)
        if n_ink > 1:
            edge = set(np.unique(np.concatenate([ink[0], ink[-1], ink[:, 0], ink[:, -1]])).tolist())
            inner = np.array([i != 0 and i not in edge for i in range(n_ink)])
            sub[inner[ink]] = 1
    k = max(2, int(0.04 * min(w, h)))
    ker = np.ones((2 * k + 1, 2 * k + 1), np.uint8)

    def grow():
        core = cv2.erode(filled, ker)
        _n, lab = cv2.connectedComponents(core, connectivity=4)
        seed = lab[(by0 + by1) // 2, (bx0 + bx1) // 2]
        if seed == 0:
            return None
        reg = cv2.dilate((lab == seed).astype(np.uint8), ker) & filled
        if reg[0].any() or reg[-1].any() or reg[:, 0].any() or reg[:, -1].any():
            return None
        cs, _h = cv2.findContours(reg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        c = max(cs, key=cv2.contourArea)
        reg = np.zeros_like(reg)
        cv2.drawContours(reg, [c], -1, 1, -1)   # one solid shape: holes (letters, specks) filled
        return reg, c

    got = grow()
    if got is None:
        return None
    # lettering the model's text box missed altogether (a first line above it, the end of a long line): such letters next to
    # the outline are bays of the region so far. Every small dark blob inside the region's convex hull is lettering too
    # (the outline and the frame are big and reach outside the hull); then the region is grown once more
    hull_m = np.zeros_like(filled)
    cv2.fillConvexPoly(hull_m, cv2.convexHull(got[1]), 1)
    n_ink, ink, stats, _c = cv2.connectedComponentsWithStats(((filled == 0) & (hull_m > 0)).astype(np.uint8), connectivity=8)
    n_all, ink_all = cv2.connectedComponents((filled == 0).astype(np.uint8), connectivity=8)
    whole_px = np.bincount(ink_all.ravel(), minlength=n_all)
    more = False
    for i in range(1, n_ink):
        bw, bh, a = stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT], stats[i, cv2.CC_STAT_AREA]
        if max(bw, bh) > min(w, h):
            continue
        part = ink == i
        full = ink_all[part][0]   # the whole blob this piece belongs to: at least 90 % of it inside the hull
        if a < 0.9 * whole_px[full]:
            continue
        filled[ink_all == full] = 1
        more = True
    if more:
        got = grow() or got
    reg, c = got
    area = int(reg.sum())
    hull = cv2.contourArea(cv2.convexHull(c))
    if area < fills * w * h or hull <= 0 or area < PAPER_SOLID * hull:
        return None
    if reg[by0:by1, bx0:bx1].mean() < 0.6:
        return None
    ys, xs = np.nonzero(reg)
    return reg > 0, (wx0, wy0), [int(xs.min()) + wx0, int(ys.min()) + wy0, int(xs.max()) + 1 + wx0, int(ys.max()) + 1 + wy0]


def paper_bubbles(gray, texts, fills=PAPER_FILLS):
    """Paper boxes for the text items without a balloon (`texts`: dicts with "bbox", "bubble", "cls"). Items in the same
    region share it. -> [{"bbox", "mask" (page-size bool), "texts": [item, …]}]; a region much bigger than its text, or
    with its text far from its middle (lettering on an open white background), is not a box."""
    H, W = gray.shape
    found = []
    for t in texts:
        if t.get("bubble") is not None or t.get("cls", "text") != "text":
            continue
        r = paper_region(gray, t["bbox"], [o["bbox"] for o in texts if o is not t], fills)
        if r is None:
            continue
        # light letters in a thick black outline on art: the "paper" is the outline,
        # which hugs the letters; a balloon or box is wider than its text
        x0, y0, x1, y1 = [int(v) for v in t["bbox"]]
        if x1 > x0 and y1 > y0:
            level = int(np.bincount((gray[y0:y1, x0:x1] >> 4).ravel(), minlength=16).argmax()) * 16 + 8
            if level < 48 and r[0].sum() < 1.5 * (x1 - x0) * (y1 - y0):
                continue
        for f in found:
            if _iou(f["bbox"], r[2]) > 0.8:
                f["texts"].append(t)
                break
        else:
            found.append({"bbox": r[2], "sub": r[0], "off": r[1], "texts": [t]})
    # joined balloons (two or more lobes, each with its own text) are one region: not a convex shape. Each text gets the
    # part of the region nearest to its box, as a balloon of its own. A caption box with two paragraphs (convex) stays one.
    parts = []
    for f in found:
        if len(f["texts"]) > 1 and _solidity(f["sub"]) < PAPER_JOINED:
            sh, sw = f["sub"].shape
            ox, oy = f["off"]
            yy, xx = np.mgrid[oy:oy + sh, ox:ox + sw]
            dist = []
            for t in f["texts"]:
                bx0, by0, bx1, by1 = t["bbox"]
                dx = np.maximum(np.maximum(bx0 - xx, xx - bx1), 0)
                dy = np.maximum(np.maximum(by0 - yy, yy - by1), 0)
                dist.append(np.hypot(dx, dy))
            near = np.argmin(np.stack(dist), axis=0)
            for i, t in enumerate(f["texts"]):
                sub = f["sub"] & (near == i)
                ys, xs = np.nonzero(sub)
                if len(xs):
                    parts.append({"bbox": [int(xs.min()) + ox, int(ys.min()) + oy, int(xs.max()) + 1 + ox, int(ys.max()) + 1 + oy],
                                  "sub": sub, "off": f["off"], "texts": [t]})
        else:
            parts.append(f)
    out = []
    for f in parts:
        bs = [t["bbox"] for t in f["texts"]]
        ub = [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]
        rb = f["bbox"]
        rw, rh = rb[2] - rb[0], rb[3] - rb[1]
        if f["sub"].sum() > PAPER_MAX * sum(_area(b) for b in bs):
            continue
        if abs((ub[0] + ub[2]) / 2 - (rb[0] + rb[2]) / 2) > PAPER_OFF * rw or abs((ub[1] + ub[3]) / 2 - (rb[1] + rb[3]) / 2) > PAPER_OFF * rh:
            continue
        full = np.zeros((H, W), bool)
        ox, oy = f["off"]
        full[oy:oy + f["sub"].shape[0], ox:ox + f["sub"].shape[1]] = f["sub"]
        out.append({"bbox": [float(v) for v in rb], "mask": full, "texts": f["texts"]})
    return out


def _panel_order(panels, sign, page_h, page_w=0):
    """Panels in reading order by cuts through the gutters (a tall panel beside two stacked ones put the
    bottom panel, whose top lay in the same third of the page, before the middle one): a cut across the whole group
    (no panel crosses it, panels may overlap by 3 % of the page) splits it into rows, read top to bottom; else a cut
    from top to bottom splits it into columns, read in the page's direction (`sign` -1 = right to left); each part
    again. A group no cut splits: by rows of a third of the page as before."""
    tol_y, tol_x = 0.03 * page_h, 0.03 * (page_w or page_h)

    def split(ps, lo, hi, tol):
        ps = sorted(ps, key=lambda p: p[lo])
        groups, end = [[ps[0]]], ps[0][hi]
        for p in ps[1:]:
            if p[lo] >= end - tol:
                groups.append([p])
            else:
                groups[-1].append(p)
            end = max(end, p[hi])
        return groups

    def order(ps):
        if len(ps) <= 1:
            return list(ps)
        rows = split(ps, 1, 3, tol_y)
        if len(rows) > 1:
            return [p for g in rows for p in order(g)]
        cols = split(ps, 0, 2, tol_x)
        if len(cols) > 1:
            if sign < 0:
                cols = cols[::-1]
            return [p for g in cols for p in order(g)]
        return sorted(ps, key=lambda b: (round(b[1] / max(1.0, page_h * 0.33)), sign * (b[0] + b[2]) / 2))
    return order(list(panels))


def _reading_order(units, panels, page_h, page_w=0, src=langs.DEFAULT_SRC, rtl=None, strip=False):
    """The reading order: the project's (`rtl` True / False, options "rtl"), else the source language's. Normal pages: panels top-to-bottom in rows, inside a row right-to-left when the source
    reads right to left (SOURCES[src].page_rtl), else left-to-right; inside a panel (and among the pieces outside every
    panel, joined to the panel it overlaps most) a clearly higher piece first, pieces side by side in the same direction
    (_order_in_panel). A page
    taller than strip_ratio x
    its width (a webtoon strip; 0 = never) has no panel rows: units top to bottom by their vertical centre, units in the same
    row band (centres closer than 10 % of the page width) by the reading direction, a piece right under another of the
    band after it (_order_in_band). `strip` = the project is a scroll strip (options "strip"; its pictures were cut into
    page-like pieces): every piece is read that way, whatever its shape.
    A panel drawn inside another panel (an inset picture) is no stop of its own: its pieces are read with the big
    panel's, by their place (_outer_panels; the inset lay left of the big panel's middle, so its line was numbered
    before the balloon above it)."""
    S = langs.source(src)
    sign = -1 if (S.page_rtl if rtl is None else rtl) else 1

    if strip or (S.strip_ratio and page_w and page_h > S.strip_ratio * page_w):
        band = max(1.0, 0.1 * page_w)
        rows = []
        for u in sorted(units, key=lambda u: (u["bbox"][1] + u["bbox"][3]) / 2):
            cy = (u["bbox"][1] + u["bbox"][3]) / 2
            if rows and cy - rows[-1][0] < band:
                rows[-1][1].append(u)
            else:
                rows.append((cy, [u]))
        out = []
        for _cy, row in rows:
            out += _order_in_band(row, sign)
        return out

    pan = _panel_order(_outer_panels(panels), sign, page_h, page_w)

    def panel_of(u):
        b = u["bbox"]
        c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        for i, p in enumerate(pan):
            if p[0] <= c[0] <= p[2] and p[1] <= c[1] <= p[3]:
                return i
        # a caption on a panel's border or in a gutter:
        # the panel it overlaps most, else the nearest one
        if pan:
            def gap(p):
                return np.hypot(max(p[0] - c[0], 0, c[0] - p[2]), max(p[1] - c[1], 0, c[1] - p[3]))
            ov = [max(0.0, min(b[2], p[2]) - max(b[0], p[0])) * max(0.0, min(b[3], p[3]) - max(b[1], p[1])) for p in pan]
            return int(np.argmax(ov)) if max(ov) > 0 else int(np.argmin([gap(p) for p in pan]))
        return 0
    out = []
    for i in sorted({panel_of(u) for u in units}):   # panel by panel
        out += _order_in_panel([u for u in units if panel_of(u) == i], sign)
    return out


def _order_in_band(units, sign):
    """The pieces of one row band of a strip page: in the reading direction (`sign` -1 = right to left), but a piece that
    lies right under another one of the band comes after it (a band is taller than small lettering: of two lines on a
    drawn phone the lower one, which began further left, was numbered before the line above it). Right under = the
    upper piece ends where the lower begins (they overlap by a fifth of the lower height at most) and they overlap
    sideways by half the narrower one's width; pieces side by side, also a row rising along a tilted screen, keep the
    reading direction."""
    def under(a, b):   # does b lie right under a?
        h = min(a[3] - a[1], b[3] - b[1])
        w = min(a[2] - a[0], b[2] - b[0])
        return a[1] < b[1] and a[3] - b[1] <= 0.2 * h and min(a[2], b[2]) - max(a[0], b[0]) >= 0.5 * w
    rest, out = sorted(units, key=lambda u: sign * (u["bbox"][0] + u["bbox"][2]) / 2), []
    while rest:
        pick = next((u for u in rest if not any(v is not u and under(v["bbox"], u["bbox"]) for v in rest)), rest[0])
        out.append(pick)
        rest.remove(pick)
    return out


INSET_PANEL = 0.85    # a panel that lies this much inside a bigger panel is an inset picture of it


def _outer_panels(panels):
    """The panels without those drawn inside a bigger one (INSET_PANEL of their area in it): the stops of the reading
    order. Two panels of about the same place and size (the same panel found twice) are no inset of each other."""
    return [p for p in panels
            if not any(q is not p and _area(q) > 1.5 * _area(p) and _inside(p, q) >= INSET_PANEL for q in panels)]


def _order_in_panel(units, sign):
    """The pieces of one panel in reading order (a caption at the top of a panel was numbered after the
    balloon beside it, because both fell in the same third of the panel and the balloon lay further left): a piece whose
    top lies higher than another's by half the smaller height or more comes first; pieces side by side follow the
    reading direction (`sign` -1 = right to left). Each step takes the piece no other remaining piece comes before (on a
    tie or a loop: the highest)."""
    def cx(u):
        return sign * (u["bbox"][0] + u["bbox"][2]) / 2

    def above(a, b):   # a starts higher by half the smaller height or more (the parents' "ta-da" balloon,
        ha, hb = a[3] - a[1], b[3] - b[1]   # high on the right, was read after the child's lower one on the left)
        return b[1] - a[1] >= 0.5 * min(ha, hb)

    def first(a, b):   # does a come before b?
        if above(a["bbox"], b["bbox"]):
            return True
        if above(b["bbox"], a["bbox"]):
            return False
        return cx(a) < cx(b)
    rest, out = list(units), []
    while rest:
        free = [u for u in rest if not any(v is not u and first(v, u) for v in rest)]
        pick = min(free or rest, key=lambda u: (u["bbox"][1], cx(u)))
        out.append(pick)
        rest.remove(pick)
    return out


def _own_letters(text, src):
    """How many letters of the SOURCE language's own script a reading holds (the profile's script, not a code test): Hangul
    for Korean, kana + Han for Japanese, Han for either Chinese, Latin for any Latin-script source (en, es, pt, de),
    Cyrillic for Russian. A pair of Latin words ("El", "ir") counts as two, so a short Spanish lettering is not mistaken for
    a speck; a Latin look-alike inside a Cyrillic line does not count for Russian."""
    c = checks.counts(text)
    script = langs.target(src).script
    return {"hangul": c["hangul"], "kana": c["kana"] + c["han"], "han": c["han"], "latin": c["latin"],
            "cyrillic": c["cyrillic"]}.get(script, 0)


def _line_heights(detail, paddle_ocr):
    """The line heights of one reading: a block read from a turned crop (a vertical Chinese column) is measured across its
    reading direction, which the reader recorded as the box's short side; every other block by its box's height."""
    tuned = (detail or {}).get("turned") or []
    out = []
    for i, k in enumerate((detail or {}).get("kept") or []):
        if k[2] is None:
            continue
        out.append(tuned[i][0] if i < len(tuned) and tuned[i] is not None else paddle_ocr._height(k[2]))
    return out


def _box_line_height(detail, boxes, paddle_ocr):
    """The median line height of the grown boxes, measured across the reading direction when the crop was turned."""
    hs = sorted(b[3] - b[1] for b in boxes)
    if (detail or {}).get("turned"):
        hs = sorted(min(b[2] - b[0], b[3] - b[1]) for b in boxes)
    return hs[len(hs) // 2]


def block_vertical(bbox, src):
    """A vertical column: taller than 1.3 x its width, and only where the source language prints vertical text (a Korean /
    English block of several lines can be taller than wide and is still horizontal)."""
    return bool(langs.source(src).vertical_text) and (bbox[3] - bbox[1]) > 1.3 * (bbox[2] - bbox[0])


# The column split measures a block's ink in shares of its CHARACTER SIZE (`_char_size`), so it holds at any letter size.
# Measured on made-up Traditional Chinese balloons at 24 / 34 / 48 px (ResourceHanRounded TW Bold), in character sizes:
#   * a column's band is 0.94-1.06 wide; two characters of a line set side by side are 2 and more; the marks that stand
#     on their own across horizontal lines (？ ！ ，) are 0.2-0.55; the gaps inside one character (哈's 口 | 合, 川's
#     strokes) leave the joined band under 1.3;
#   * what tells a balloon of columns from horizontal lines whose letters happen to line up (letter spacing, a comma at
#     the same place in two lines) is which gap is the wider one. Between columns (the gutter) against the gap between
#     the character rows (the leading): columns 0.2-1.0 em apart are 1.38-7.4 x the leading, the gutters of horizontal
#     lines spaced 0-0.2 em at a 1.35 line pitch 0.6-0.83 x (0.92 at 0.3 em).
COLUMN_ROW = 0.5      # an ink row counts as a character row from this height on (not the dot of ？ / ！, a 。 or a 一)
COLUMN_NARROW = 0.65  # a band narrower than this is a mark standing on its own (？ ！ ， across horizontal lines)
COLUMN_ONE = 1.3      # pieces of ink are joined while the joined band is still one character wide
COLUMN_TOUCH = 0.12   # a gap narrower than this is letters set close together, never a gutter
COLUMN_MIN = 0.2      # the split cuts only at gutters at least this wide ...
COLUMN_SURE = 1.3     # ... and at least this many times the leading between the block's character rows


def block_columns(im, bbox, src, reader=None):
    """The column boxes of a block that is a group of short vertical columns — a whole balloon of them boxed as one block
    (你好嗎 | 我很好 | 謝謝你 is 134 x 113; 快走 | 別回頭 | 我們 | 沒時間 is 179 x 113). The reader makes one wide line of
    them, so the block is decided from its INK (`_column_ink`), and it is cut only where the ink is SURE (`_column_verdict`):

      * every band one character wide (a band of two or more is the characters of a line set side by side);
      * every band at least two character rows tall (a horizontal line's bands are one row tall; the dot of a ？ is no row);
      * no mark standing on its own (a ？ / ！ / ， band across lines is horizontal lines' punctuation: a column holds its
        marks inside it);
      * every gutter at least `COLUMN_MIN` wide and `COLUMN_SURE` x the leading between the block's character rows (the
        letters of horizontal lines, even spaced apart, stand closer than the lines).

    Anything less is left whole, as before the split existed; `column_bands` tells the caller when that was a near miss.
    Only where the source's profile prints vertical text and the reader cannot read the block itself (a Paddle engine;
    manga-ocr reads Japanese columns whole and is never asked). Nothing here runs the line finder: the ink decides alone, so
    a page of ten balloons costs no whole-page search at all. -> the columns (left to right) or None."""
    if not langs.source(src).vertical_text or not hasattr(reader, "page_lines"):
        return None
    m = _column_ink(im, bbox)
    if not m or _column_verdict(m) != "split":
        return None
    x0, y0 = m["x0"], m["y0"]
    # the columns come back left to right; the block's own order (right to left for a vertical page) is the caller's
    return [(x0 + b["a"], y0 + b["top"], x0 + b["b"], y0 + b["bottom"]) for b in m["bands"]]


def _runs(mask):
    """The runs of True in a 1-D mask -> [(start, end)], end exclusive."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _char_size(ink):
    """A block's character size: the height of its tall pieces of ink (the 85th percentile of its connected pieces), so a
    radical, a dot or a mark does not pull it down, and columns whose characters do not stand at the same heights do not
    stretch it (a median run of ink rows across the whole block grows to the block's height when they do not line up)."""
    import cv2

    n, _lab, st, _cen = cv2.connectedComponentsWithStats(ink, connectivity=8)
    hs = sorted(int(st[k, cv2.CC_STAT_HEIGHT]) for k in range(1, n) if st[k, cv2.CC_STAT_AREA] >= 4)
    return hs[int(0.85 * (len(hs) - 1))] if hs else 0


def _column_ink(im, bbox):
    """The ink measures of one block for the column split: its character size; the bands of ink across it (pieces of ink
    joined while the band stays one character wide, or where they nearly touch), each with its ink's top / bottom and its
    character rows; the gutters between the bands; and the leading — the widest gap between two character rows of the
    whole block (in a balloon of columns, the gap between the characters of a column; in horizontal lines, between lines).
    -> a dict, or None for a block too small or too empty to measure."""
    x0, y0, x1, y1 = [int(round(v)) for v in bbox]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(im.width, x1), min(im.height, y1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    ink = (np.asarray(im.convert("L"))[y0:y1, x0:x1] < 160).astype(np.uint8)
    if ink.sum() < 20:
        return None
    size = _char_size(ink)
    if size < 6:                      # strokes only (一二三): nothing to measure a character by
        return None
    pieces = _runs(ink.sum(axis=0) > max(1, int(0.01 * (y1 - y0))))
    if not pieces:                    # thin ink (a hairline, dust): no column above the mark, so nothing to measure
        return None
    spans = [list(pieces[0])]
    for a, b in pieces[1:]:
        if a - spans[-1][1] < COLUMN_TOUCH * size or b - spans[-1][0] <= COLUMN_ONE * size:
            spans[-1][1] = b          # one character's own parts (哈's 口 | 合), or letters set close together
        else:
            spans.append([a, b])
    bands = []
    for a, b in spans:
        rows = _runs(ink[:, a:b].sum(axis=1) > 0)
        # a run of rows this tall is a character row (two touching characters count two); a dot or a stroke is none
        n = sum(max(1, int(round((q - p) / size))) for p, q in rows if q - p >= COLUMN_ROW * size)
        bands.append({"a": a, "b": b, "top": rows[0][0], "bottom": rows[-1][1], "rows": n})
    rr = _runs(ink.sum(axis=1) > 0)
    tall = COLUMN_ROW * size
    lead = max([q[0] - p[1] for p, q in zip(rr, rr[1:]) if p[1] - p[0] >= tall and q[1] - q[0] >= tall] or [0])
    return {"x0": x0, "y0": y0, "size": size, "bands": bands, "lead": lead,
            "gutters": [c["a"] - p["b"] for p, c in zip(bands, bands[1:])]}


def _column_verdict(m):
    """What a block's ink measures (`_column_ink`) say: "split" when it is SURELY a balloon of columns (the rules in
    `block_columns`), "near" when it shows two or more character-tall column bands but not surely (a column one character
    short, gutters wider than the leading but not `COLUMN_SURE` x), else None (one band, horizontal lines)."""
    bands, size, lead = m["bands"], m["size"], m["lead"]
    if len(bands) < 2 or any(b["b"] - b["a"] < COLUMN_NARROW * size for b in bands):
        return None                   # one band, or a mark standing on its own: horizontal lines' punctuation
    cols = [b for b in bands if b["b"] - b["a"] <= COLUMN_ONE * size and b["rows"] >= 2]
    gap = min(m["gutters"])
    if len(cols) == len(bands) and gap >= COLUMN_MIN * size and gap >= COLUMN_SURE * lead:
        return "split"
    if len(cols) >= 2 and gap >= lead:
        return "near"
    return None


def column_bands(im, bbox, src):
    """How many character-tall COLUMN bands this block's ink shows, whatever `block_columns` decided -> the number, or 0.

    Counted only when the ink says columns surely or nearly (`_column_verdict`): bands one character wide and two
    character rows tall, no mark standing on its own, and gutters at least as wide as the leading between the rows. A
    block of horizontal lines gives 0: its letters, even spaced 0.2 em apart, stand closer than its lines (0.6-0.83 x the
    leading measured), and a ？ / ！ / ， standing alone across its lines is a mark, not a column.

    For the caller's safety net. A block the split leaves whole whose ink still shows two or more columns (a column one
    character short, gutters only about as wide as the leading) is read as one wrong wide line that scores well and is
    marked SURE (快走 | 別回頭 | 我們 | 沒時間 read "我快" at 0.935; 哈哈 | 你們 read "你哈" at 0.995). Such a block must not
    be sure, so the caller has the translator model read it again."""
    if not langs.source(src).vertical_text:
        return 0
    m = _column_ink(im, bbox)
    if not m or not _column_verdict(m):
        return 0
    one = COLUMN_ONE * m["size"]
    return sum(1 for b in m["bands"] if b["b"] - b["a"] <= one and b["rows"] >= 2)


def split_columns(im, texts, src, engine, reader):
    """A block that is a whole balloon of short columns (its own box not taller than wide, so `block_vertical` says no)
    becomes one block per column, read turned and in the page's reading order, instead of the one wide line the reader
    makes of them ("我你"). Only for a reader that cannot read columns itself: manga-ocr reads Japanese columns whole, and
    the base never split them. The safety net: a block the split leaves whole whose ink still shows two or more column
    bands gets `column_gap` (the caller's doubt), so it is never lettered from one wrong wide line and marked sure.
    -> the texts, the split ones replaced by their columns"""
    if not (langs.source(src).vertical_text and engine.startswith("paddle-")):
        return texts
    out = []
    for t in texts:
        cols = None if t["vertical"] else block_columns(im, t["bbox"], src, reader)
        if not cols:
            if not t["vertical"] and column_bands(im, t["bbox"], src) >= 2:
                t["column_gap"] = True
            out.append(t)
            continue
        for c in cols:
            u = dict(t, bbox=[float(v) for v in c], vertical=True)
            u.pop("parent", None)
            out.append(u)
    return out


def _block_order_key(b):
    """Blocks inside one bubble / piece: vertical columns right to left then top; horizontal lines top to bottom then left."""
    if b["vertical"]:
        return (-(b["bbox"][0] + b["bbox"][2]) / 2, b["bbox"][1])
    return (b["bbox"][1], b["bbox"][0])


SFX_COVER = 0.75   # a "balloon" whose text boxes cover this share of its box …
SFX_PAPER = 0.4    # … and whose biggest piece of light paper is under this share of its mask is a drawn sound effect
                   # (2026-11-24 projects: the outlined sound effect 0.26, 120 real balloons 0.71 or more)


def sfx_shape(im, mask, bbox, text_boxes):
    """Is a found balloon really a hand-drawn outlined sound effect (ちゅるるっ in white letters with a dark
    outline was found as a balloon, so it was erased into a blank white shape although 🔊 was off)? A balloon is one
    piece of paper with letters on it; outlined lettering is light letter bodies, each closed in by its own outline. ->
    (share of the balloon's box covered by the box around its text blocks, share of the mask (bool HxW) held by its
    biggest 4-connected piece of light pixels (grey > 200)); a sound effect when cover >= SFX_COVER and paper < SFX_PAPER."""
    import cv2
    if not text_boxes:
        return 0.0, 1.0
    x0, y0, x1, y1 = bbox
    t = [min(b[0] for b in text_boxes), min(b[1] for b in text_boxes), max(b[2] for b in text_boxes), max(b[3] for b in text_boxes)]
    iw, ih = min(x1, t[2]) - max(x0, t[0]), min(y1, t[3]) - max(y0, t[1])
    cov = max(0.0, iw) * max(0.0, ih) / max(1.0, (x1 - x0) * (y1 - y0))
    X0, Y0, X1, Y1 = int(x0), int(y0), int(x1) + 1, int(y1) + 1
    m = mask[Y0:Y1, X0:X1]
    if m.sum() < 50:
        return cov, 1.0
    sub = np.asarray(im)[Y0:Y1, X0:X1].astype(np.int32)
    px = sub[m]
    q = px >> 4
    key = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    paper = np.median(px[key == vals[cnt.argmax()]], axis=0)   # the commonest colour (a yellow caption box too)
    light = (np.abs(sub - paper).sum(axis=2) < 60) & m
    n, lab, st, _ = cv2.connectedComponentsWithStats(light.astype(np.uint8), connectivity=4)
    big = st[1:, cv2.CC_STAT_AREA].max() if n > 1 else 0
    return cov, float(big) / float(m.sum())


SFX_LETTERS = 8   # … and whose reading is this short (a sound word; a narration box of an old scan can be as broken up)


def is_sfx_shape(im, mask, bbox, text_boxes, text):
    """sfx_shape's rule, for a balloon whose text has at most SFX_LETTERS real letters."""
    if sum(c not in PUNCT for c in text or "") > SFX_LETTERS:
        return False
    cov, paper = sfx_shape(im, mask, bbox, text_boxes)
    return cov >= SFX_COVER and paper < SFX_PAPER


def _bubble_order(bl, src):
    """The blocks of one balloon in reading order. A source printed in vertical columns (ja): blocks side by side (their
    heights overlap by half the lower one) are read right to left, blocks one above the other top first; this holds
    also for a block of several columns, which is wider than tall and so not marked vertical (the left
    block of a balloon started 1 px higher and was read first). Other sources: _block_order_key."""
    if not langs.source(src).vertical_text or len(bl) < 2:
        return sorted(bl, key=_block_order_key)
    rows = []   # bands of blocks side by side, top to bottom
    for b in sorted(bl, key=lambda b: b["bbox"][1]):
        y0, y1 = b["bbox"][1], b["bbox"][3]
        for r in rows:
            ov = min(y1, r["y1"]) - max(y0, r["y0"])
            if ov >= 0.5 * min(y1 - y0, r["y1"] - r["y0"]):
                r["b"].append(b)
                r["y0"], r["y1"] = min(r["y0"], y0), max(r["y1"], y1)
                break
        else:
            rows.append({"y0": y0, "y1": y1, "b": [b]})
    out = []
    for r in rows:
        out += sorted(r["b"], key=lambda b: -(b["bbox"][0] + b["bbox"][2]) / 2)
    return out


def _adopt_inner(texts):
    """A big box found AFTER the boxes inside it (a title in two columns on a project's first page was
    lettered twice). The boxes are taken from the most to the least sure, and a box gets the big box it sits in as its parent
    only when that big box came first. Here the big box around the whole title scored lowest, so it came last: it overlapped
    each column by less than the 0.5 needed to count as the same box, got no children and became a piece of its own, while the
    two columns were joined into a second piece (_merge_columns) -> the same title twice. Now a box without a parent that lies
    (> 85 %) inside a bigger box of the same kind gets the smallest such box as its parent (or that box's own parent, so a
    piece has one top box), the same as when the big box comes first; after reading, an inner box whose text the big box
    already holds is dropped, otherwise it joins the big box's piece (see detect)."""
    for k in texts:   # pass 1: the smallest bigger box around it
        if k.get("parent") is not None:
            continue
        outer = [t for t in texts if t is not k and t["cls"] == k["cls"] and _area(t["bbox"]) > _area(k["bbox"])
                 and _inside(k["bbox"], t["bbox"]) > 0.85]
        if outer:
            k["parent"] = min(outer, key=lambda t: _area(t["bbox"]))
    # pass 2: every box points at the top box of its chain (a piece is built around a top box only; a box whose parent had
    # a parent of its own became a piece alone); a loop is cut
    for k in texts:
        if k.get("parent") is None:
            continue
        par, seen = k["parent"], {id(k)}
        while par.get("parent") is not None and id(par["parent"]) not in seen:
            seen.add(id(par))
            par = par["parent"]
        k["parent"] = None if par is k else par
    return texts


def _letter_px(box, src, lang=langs.DEFAULT_SRC):
    """Rough letter size of one block (px), as typeset.source_size: the box's area shared by its letters (em widths of the
    source language, langs.text_em)."""
    n = langs.text_em(src, lang)
    return ((box[2] - box[0]) * (box[3] - box[1]) / (n * 1.25)) ** 0.5


def _merge_columns(units, bid, panels, lang=langs.DEFAULT_SRC, whole=(), cuts=()):
    """A caption written in several vertical columns (a synopsis, a narration box) is found as one block per
    column, so each column was translated and lettered alone (fragments, narrow boxes). Neighbouring vertical caption columns
    outside balloons become one piece: same panel, tops level (within one column width), about the same column width and
    letter size, and the gap between them under one column width. Columns are read right to left; the piece is lettered
    horizontally over the whole block (see typeset). `whole` = blocks known to hold a caption of several columns: by their
    own width the caption beside them would look like the next column. `cuts` = lists of blocks known to be the columns of one
    caption: one piece, whatever their widths, and what stands beside them with a gap between is another caption.
    The size of the letters comes from the box's area, so it holds only for a box its letters fill. The finder can give a
    caption column by column, each with the whole caption's top and bottom: three letters of a short last column in a box for
    twelve look twice as large, wider than their own column. There the widths decide, if both ends of the boxes are level."""
    def panel_of(b):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        for i, p in enumerate(panels):
            if p[0] <= cx <= p[2] and p[1] <= cy <= p[3]:
                return i
        return -1
    one = {i: k for k, c in enumerate(cuts) for i in c}
    cols = [u for u in units if u["kind"] == "text" and u["bubble"] is None and len(u["blocks"]) == 1 and bid[u["blocks"][0]]["vertical"]
            and (u["blocks"][0] not in whole or u["blocks"][0] in one)]
    other = [u for u in units if u not in cols]
    cols.sort(key=lambda u: -(u["bbox"][0] + u["bbox"][2]) / 2)   # right to left
    groups = []
    for u in cols:
        b = u["bbox"]
        w = b[2] - b[0]
        lp = _letter_px(b, bid[u["blocks"][0]]["src"], lang)
        k = one.get(u["blocks"][0], -1)
        mine = [g for g in groups if one.get(g[-1]["blocks"][0]) == k]
        if mine:
            mine[0].append(u)
            continue
        for g in groups:
            last = g[-1]["bbox"]   # the group's leftmost column so far
            lw = last[2] - last[0]
            llp = _letter_px(last, bid[g[-1]["blocks"][0]]["src"], lang)
            gap = last[0] - b[2]
            big, width = max((lp, w), (llp, lw))
            alike = big / max(1.0, min(lp, llp)) < 1.6 or (big > width and abs(b[3] - last[3]) <= max(w, lw))
            wide = 0.15 * min(w, lw) if k >= 0 or g[-1]["blocks"][0] in one else 0.95 * (w + lw) / 2   # (qwen_merge.F_EDGE)
            if (panel_of(b) == panel_of(last) and -0.2 * min(w, lw) <= gap < wide
                    and abs(b[1] - last[1]) <= max(w, lw) and max(w, lw) / max(1.0, min(w, lw)) < 1.4
                    and alike):
                g.append(u)
                break
        else:
            groups.append([u])
    merged = []
    for g in groups:
        if len(g) == 1:
            merged.append(g[0])
            continue
        bb = [min(x["bbox"][0] for x in g), min(x["bbox"][1] for x in g), max(x["bbox"][2] for x in g), max(x["bbox"][3] for x in g)]
        merged.append({"blocks": [x["blocks"][0] for x in g], "bubble": None, "kind": "text", "bbox": [round(v, 1) for v in bb],
                       "columns": len(g)})
    return other + merged


def _join_sep(lang):
    """How the readings of a piece's blocks are joined: the source language's own joiner (a space for Korean and
    English, nothing for Japanese)."""
    return langs.source(lang).joiner


MISS_SCORE = 0.9      # a line found outside every text block counts when the recogniser is this sure of it …
MISS_WEAK = 0.55      # … down to this it is a weak find (needs the translator model's second reading)
MISS_LETTERS = {"ko": 2, "en": 4, "ja": 3, "es": 4, "pt": 4, "de": 4, "ru": 3, "zh-hans": 3,
                "zh-hant": 3, "fr": 4, "id": 4, "it": 4, "pl": 4, "uk": 3,
                "vi": 3}   # … and its text holds at least this many letters of the source language (vi: short syllables)
MISS_SHOUT = 3        # … (English: a word this short counts when it ends in ! or ?: POW!, BAM!)
MISS_TILT = 5.0       # a group tilted more than this (degrees) keeps its angle ("angle" of the block). Tilted lettering is
                      # found too (seen 2026-11-24: dialogue at 12-22 degrees and a handwritten note were left
                      # in Korean); its erase mask is the lines' own turned boxes, not their upright box (art around them stays)
MISS_SIZE = 1.4       # lines of one text: letter heights within this ratio (a label and its tiny legend are two texts) …
MISS_TONE = 200       # … ink colours closer than this (|dR| + |dG| + |dB|: a yellow and a white title line are two texts) …
MISS_TURN = 15.0      # … and directions within this many degrees
MISS_ROW = 1.0        # words of one line found apart: side by side (in the lines' own direction) closer than this x the
                      # letter height
MISS_NEAR = 1.5       # a text region: found texts and unread lines closer than this x the letter height, in inks closer
                      # than twice MISS_TONE (hand lettering on a shaded sheet: its lines' inks differ by up to 250) …
MISS_PART = 0.6       # … whose read lines hold less than this share of the lettering there is read only in part: each of
                      # its texts is kept as drawn ("partial"), never erased or lettered as fragments (a handwritten note of
                      # four tilted lines was read as three short stubs: the stubs were translated over half-erased remnants)
MISS_LONG = 2.0       # an unread line counts as lettering when it is at least this many letter heights long (a single
                      # blob the line finder takes for a letter is often a bit of drawing: an eye, a button)
MISS_REGIONS = 300    # a page with more found texts outside balloons than this (missed_texts: more separate texts than
                      # this: nothing is added, the page is no comic page) …
MISS_LINES = 2000     # … or more found and unread lines than this is not checked for regions read in part; a page
                      # on which the line finder finds more lines than this is not searched at all (missed_texts)
MISS_REACH = 0.2      # two lines can be one text only when their upright boxes are closer than the joining distance
                      # plus this share of both boxes' diagonals (the room a tilted line's box has around the line)


def _turned(poly, box, ang):
    """A line's box in a frame turned by -ang degrees (the lines of a tilted text set level): (x0, y0, x1, y1)."""
    p = np.asarray(poly, np.float64) if poly is not None else \
        np.float64([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]])
    a = np.radians(ang)
    q = p @ np.float64([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    return float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())


def _box_gap(a, b):
    """The distance between two upright boxes (0 when they touch or overlap)."""
    return float(np.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3])))


def _poly_area(poly, box):
    if poly is None:
        return _area(box)
    p = np.asarray(poly, np.float64)
    x, y = p[:, 0], p[:, 1]
    return float(abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2.0)


def _read_order(items):
    """The lines of one text in reading order: in the text's own direction (turned level by the lines' median angle),
    rows top to bottom (a line overlapping a row by half the smaller height is in it), left to right inside a row."""
    a = float(np.median([it["ang"] for it in items]))
    tb = [(_turned(it["poly"], it["box"], a), it) for it in items]
    rows = []
    for b, it in sorted(tb, key=lambda x: (x[0][1] + x[0][3]) / 2):
        for r in rows:
            if min(b[3], r["y1"]) - max(b[1], r["y0"]) >= 0.5 * min(b[3] - b[1], r["y1"] - r["y0"]):
                r["items"].append((b, it))
                r["y0"], r["y1"] = min(r["y0"], b[1]), max(r["y1"], b[3])
                break
        else:
            rows.append({"y0": b[1], "y1": b[3], "items": [(b, it)]})
    rows.sort(key=lambda r: (r["y0"] + r["y1"]) / 2)
    return [it for r in rows for _b, it in sorted(r["items"], key=lambda x: x[0][0])]


def _line_height(box, poly=None):
    """A found line's letter height: the short side of its own turned box (the upright box of a tilted line is much taller
    than its letters), else the upright box's height (its width for a column)."""
    if poly is not None:
        p = np.asarray(poly, np.float64)
        return float(min(np.linalg.norm(p[0] - p[1]), np.linalg.norm(p[0] - p[3])))
    return float(min(box[3] - box[1], box[2] - box[0]))


def ink_colour(arr, box, poly=None):
    """The colour of the lettering in a box (HxWx3 uint8 page): the pixels far (> 100) from the box's commonest colour,
    inside the line's own turned box when given; their median, or None when there are too few. Outlined lettering on art:
    the letters' fill (the outline is dark like most art)."""
    import cv2
    H, W = arr.shape[:2]
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(np.ceil(box[2]))), min(H, int(np.ceil(box[3])))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    sub = arr[y0:y1, x0:x1].reshape(-1, 3).astype(np.int32)
    keep = np.ones(len(sub), bool)
    if poly is not None:
        m = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.fillPoly(m, [np.round(np.asarray(poly, np.float32) - np.float32([x0, y0])).astype(np.int32)], 1)
        keep = m.ravel() > 0
    q = sub >> 5
    key = (q[:, 0] << 6) | (q[:, 1] << 3) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    bg = np.median(sub[key == vals[cnt.argmax()]], axis=0)
    ink = sub[keep & (np.abs(sub - bg).sum(axis=1) > 100)]
    if len(ink) < 10:
        return None
    return np.median(ink, axis=0)


def sound_word(text, src, tilted=False):
    """Does a reading look like a sound effect rather than words (for lettering the layout model missed, which has no class
    of its own)? ko: Hangul of at most two different syllables, repeated (까하하하, 쾅쾅, 툭툭); en: one word in capitals
    of at most 6 letters ending in "!" or drawn tilted (POW!, CRAK!, a slanted WHAM read as "WHAML"). Anything else is
    text (a line of dialogue: 누가 있나?, 뭐야)."""
    t = "".join(c for c in text or "" if not c.isspace())
    if src == "ko":
        syl = [c for c in t if 0xAC00 <= ord(c) <= 0xD7A3]
        repeated = len(syl) > len(set(syl))
        return repeated and len(set(syl)) <= 2 and len(syl) >= 0.6 * sum(c.isalnum() for c in t)
    if src == "en":
        w = (text or "").split()
        return (len(w) == 1 and (t.endswith("!") or tilted) and 2 <= sum(c.isalpha() for c in t) <= 6
                and not any(c.islower() for c in t))
    if src == "ja":   # kana only, short (ばたん, ゴゴゴ, ぴちゃぴちゃ): no kanji, no sentence
        kana = sum(0x3041 <= ord(c) <= 0x3096 or 0x30A1 <= ord(c) <= 0x30FC for c in t)
        return 2 <= kana <= SOUND_KANA and all(0x3041 <= ord(c) <= 0x30FC or c in PUNCT or c in "〜～" for c in t)
    script = langs.target(src).script
    if script in ("latin", "cyrillic"):
        # ONE word, ALL CAPITALS (a sound effect is lettered big and loud:
        # WUMMS!, БАМ!, ¡ZAS!), its letters in the source's script, and a mark or a tilt. A lower-case word (¡Espera!, Komm!,
        # Иван!) is dialogue and never a sound effect, and everyday shouts are in SAID_WORDS.
        w = (text or "").split()
        letters = [c for c in t if c.isalpha()]
        script_ok = all((0x0400 <= ord(c) <= 0x052F) if script == "cyrillic" else (ord(c) < 0x0400 or ord(c) > 0x052F)
                        for c in letters)
        word = "".join(letters)
        if not (len(w) == 1 and script_ok and word.isupper()
                and word.casefold() not in SAID_WORDS.get(script, ())
                and 2 <= len(letters) <= SOUND_LETTERS.get(src, 8)):
            return False
        # a mark or a tilt says it aloud; a bare all-caps word (BUM, PAF, БАХ) is a sound word too when it is one of the
        # sounds this source actually writes (SOUND_WORDS), so a line typed without its mark is not lost as dialogue
        return bool(t.endswith("!") or t.endswith("！") or tilted or word.casefold() in SOUND_WORDS.get(script, ()))
    if script == "han":
        # a Han sound word is one the sounds of the language are written with (砰 嘭 咚 轟 啪 嘩 咻 …), whole: one character
        # (砰！) or a sound written as a word (撲通, 啪嗒, 嘩啦). 走吧 ("let's go") and 什麼? ("what?") are dialogue, and so
        # are the bare calls 哈 ("ha") and 嘿 ("hey") — a laugh or a shout at someone, with a mark after it or not
        chars = [c for c in t if 0x3400 <= ord(c) <= 0x9FFF]
        if not (1 <= len(chars) <= 3) or any(c not in _HAN_SOUND_CHARS for c in chars) \
                or not all(0x3400 <= ord(c) <= 0x9FFF or c in PUNCT or c in "！？…" for c in t):
            return False
        word = "".join(chars)
        if word in ("哈", "嘿", "呵", "嘻"):
            return False                    # a laugh / a call, not a knock or a boom
        return word in HAN_SOUNDS or word in _HAN_SOUND_WORDS or all(c in HAN_SOUNDS for c in chars)
    return False


SOUND_KANA = 10   # sound_word: a Japanese sound word has at most this many kana

# sound_word: one-word lines that are dialogue, not a sound effect — a call or an answer (ru Да! = Yes!, de Ja!, es ¡Sí!).
# A sound word is not an everyday word of the language; a repeating one (ДА-ДА!) is still a shout and is caught by length.
SAID_WORDS = {
    "latin": frozenset("si sí no ja nein danke bitte hola gracias adiós olá obrigado obrigada não sim hi hey go stop "
                       "come wait help yes yeah run look omg wow espera mamá papá cuidado socorro mãe pai komm hilfe "
                       "mama papa achtung du wo was wer wie hier weg "
                       # French, Italian, Polish, Indonesian, Vietnamese (one syllable: a Vietnamese word of two is two words)
                       "oui non merci attends aide arrête salut maman viens cours regarde vite pardon quoi hein allez "
                       "allons zut mince bravo "
                       "grazie aspetta aiuto basta ciao mamma papà vieni corri guarda presto scusa cosa dai forza "
                       "tak nie dzięki czekaj pomocy stój cześć mamo tato chodź uciekaj patrz szybko przepraszam co hej "
                       "uwaga brawo "
                       "ya tidak enggak gak tunggu tolong awas hei halo ibu ayah ayo lari lihat cepat maaf apa "
                       "vâng không dạ chờ đợi cứu dừng chào mẹ bố ba má đi chạy nhìn nhanh gì này ơi ê hả trời".split()),
    "cyrillic": frozenset("да нет привет спасибо пока стоп беги иди жди ну как что кто где эй мама папа давай стой "
                          "иван "
                          # Ukrainian
                          "так ні дякую привіт бувай стій біжи йди чекай як що хто де гей мамо тато допоможіть "
                          "обережно".split()),
}

# Bare sound words (no mark at all) a source's comics actually letter: the same all-caps shape, known to be a sound.
SOUND_WORDS = {
    "latin": frozenset("bum paf bam bang boom crash wham pow zap thud thump thwack crack smack slap clang clank "
                       "rumble whoosh swoosh splash clash ding klick klack wumms bums päng peng platsch "
                       "crac craque bummm "
                       "boum pan vlan clac tchac splatch sbam sbang gulp trzask łup bach puk stuk brzdęk dor duar "
                       "gedebuk bùm rầm bốp đoàng cạch ầm bịch".split()),
    "cyrillic": frozenset("бах бам бум бац хлоп хруст треск грохот шлёп топ бух бумм трах гуп трісь тук".split()),
}

# Han characters sound effects are written with (a boom, a crash, a slap, a creak, laughter): 砰 嘭 咚 轟 轰 啪 嘩 哗 咻 嗖
# 哈 呵 嘿 … A Han sound word is built of these, so 走吧 ("let's go") and 什麼? ("what?") never pass.
# The characters a Han sound effect is written with (one-character sounds: 砰！ 咚！ 轟！) …
HAN_SOUNDS = frozenset(
    "砰 嘭 咚 嗵 轟 轰 隆 啪 嘩 哗 啦 唰 咻 嗖 呼 颼 飕 嗡 喀 咔 嚓 吱 嘎 咯 咕 滴 答 叮 鏘 锵 鏗 铿 噹 当 當 哐 怦 嘶 嗤 噗 "
    "咪 喵 汪 嗚 呜 嗷 嚎 嘿 哈 呵 嘻".split())
# … and the sounds written as a two- or three-character word (matched whole, not character by character)
_HAN_SOUND_WORDS = frozenset(
    "啪嚓 啪噠 啪嗒 咻咻 嗡鳴 咕嚕 咕噜 叮噹 叮当 哐啷 咕咚 撲通 扑通 怦怦 咚噹 砰然 嘶嘶 噗哧 汪汪 嗷嗚 呵呵 嘻嘻 哈哈 "
    "轟隆 轰隆 哗啦 嘩啦".split())
_HAN_SOUND_CHARS = HAN_SOUNDS | frozenset("".join(_HAN_SOUND_WORDS))


def starred(text):
    """Is a reading one short phrase wrapped in asterisks (*knock*, *knock knock*, ＊똑똑＊)? English webtoons type their
    sound effects and small actions this way on the art, often next to the drawn original. At most STAR_WORDS words, a
    closing ! ? . … allowed after it. The reader often loses one of the thin asterisks (creak*, *slurp slurp): a reading
    with an asterisk at one end only counts up to HALF_STAR_WORDS words, and with the opening one alone only one word or one
    word said again (*slurp slurp; "*older brother" is a footnote, a line). An asterisk inside (a censored d*rn) is no sound effect."""
    t = (text or "").strip().rstrip("!?.…！？。")
    a, b = t[:1] in STARS and len(t) > 1, t[-1:] in STARS and len(t) > 1
    inner = t[1 if a else 0:len(t) - 1 if b else len(t)].strip()
    if not (a or b) or not inner or any(c in STARS for c in inner) or not any(c.isalpha() for c in inner):
        return False
    words = inner.split()
    if a and b:
        return len(words) <= STAR_WORDS
    # one asterisk left. At the end (creak*) the reader lost the opening one; at the start alone it may be a footnote
    # ("*older brother", "*about $10": a line to translate): a sound then is one word, or one word said again
    return len(words) <= HALF_STAR_WORDS and (b or len({w.casefold() for w in words}) == 1)


STARS = ("*", "＊")
STAR_WORDS = 5        # starred: a longer phrase in asterisks is a line (a thought, a stressed sentence), not a sound effect
HALF_STAR_WORDS = 2   # starred with one asterisk left: a longer phrase may be a line with a footnote mark ("as he said*")


def missed_texts(im, texts, bubbles, reader, src):
    """Lettering the layout model did not find (webtoons: outlined text straight on the art, a line next to a character,
    a label on a coloured bar, a tilted shout or a handwritten note): the OCR's line finder looks at the whole page; a
    line outside every found text block that the recogniser reads in the source's script becomes a text block,
    neighbouring lines of the same letter size, colour and direction one block (one_text). -> new text items (cls "text",
    or "sfx" for a sound word (sound_word); score 0.5; mask = the lines' own turned boxes when the reader gives them, else
    None: the box is erased; "angle" when the lines are tilted more than MISS_TILT degrees; "partial" when the text region
    it belongs to was read only in part, _mark_partial)."""
    import cv2
    W, H = im.size
    arr = np.asarray(im.convert("RGB"))
    bgr = np.ascontiguousarray(arr[:, :, ::-1])
    try:
        try:
            lines = reader.page_lines(bgr, angles=True, polys=True)
        except TypeError:
            try:
                lines = reader.page_lines(bgr, angles=True)
            except TypeError:   # a reader without line angles: every line counts as level
                lines = reader.page_lines(bgr)
    except Exception as e:   # the search is an extra: a failure here never stops the page
        import sys
        print(f"[detect] whole-page text search skipped: {e}", file=sys.stderr, flush=True)
        return []
    if len(lines) > MISS_LINES:   # no comic page: the search would cost more than it can find
        import sys
        print(f"[detect] whole-page text search skipped: {len(lines)} lines found", file=sys.stderr, flush=True)
        return []
    need = MISS_LETTERS.get(src, 3)

    def letters(text):
        return _own_letters(text, src)

    good, unread = [], []
    for x0, y0, x1, y1, text, score, *rest in lines:
        ang = float(rest[0]) if rest else 0.0
        poly = rest[1] if len(rest) > 1 else None
        box = [max(0.0, x0), max(0.0, y0), min(float(W), x1), min(float(H), y1)]
        if box[2] - box[0] < 8 or box[3] - box[1] < 8:
            continue
        if any(_inside(box, t["bbox"]) > 0.3 or _inside(t["bbox"], box) > 0.5 for t in texts):
            continue   # (part of) a block the layout model found
        it = {"box": box, "n": letters(text), "score": score, "text": text, "ang": ang, "poly": poly,
              "lh": _line_height(box, poly)}
        if not it["n"]:
            continue   # (a bit of drawing read as a digit or a sign: no lettering of the source)
        if score < MISS_WEAK:   # the line finder sees lettering the recogniser cannot read
            unread.append(it)
            continue
        it["ink"] = ink_colour(arr, box, poly)
        good.append(it)

    def same_text(a, b):
        if max(a["lh"], b["lh"]) > MISS_SIZE * max(1.0, min(a["lh"], b["lh"])):
            return False
        if a["ink"] is not None and b["ink"] is not None and np.abs(a["ink"] - b["ink"]).sum() > MISS_TONE:
            return False
        da = abs(a["ang"] - b["ang"])
        return min(da, 180.0 - da) <= MISS_TURN

    def one_text(a, b):
        """Two lines of one text: alike (same_text) and, in their own direction (a tilted note's lines turned level),
        stacked closely and overlapping sideways, or side by side in one row (words of a line found apart)."""
        if not same_text(a, b):
            return False
        ang = (a["ang"] + b["ang"]) / 2.0
        p, q = _turned(a["poly"], a["box"], ang), _turned(b["poly"], b["box"], ang)
        lh = min(a["lh"], b["lh"])
        up, low = (p, q) if p[1] <= q[1] else (q, p)
        if low[1] - up[3] < 0.7 * lh and min(p[2], q[2]) - max(p[0], q[0]) > 0.3 * min(p[2] - p[0], q[2] - q[0]):
            return True
        # (level words are joined by the line finder itself, PaddleReader.page_lines; a level label and its amount in
        # a table stay two texts)
        return (abs(ang) > MISS_TILT and min(p[3], q[3]) - max(p[1], q[1]) >= 0.5 * min(p[3] - p[1], q[3] - q[1])
                and max(p[0], q[0]) - min(p[2], q[2]) < MISS_ROW * lh)

    # neighbouring lines of one text (one_text), chained; each text's lines in reading order (_read_order). Only lines
    # whose upright boxes lie near each other are compared (one array step per line picks them: on a page of very many
    # lines the far pairs cost next to nothing)
    group_of = list(range(len(good)))

    def root(i):
        while group_of[i] != i:
            group_of[i] = group_of[group_of[i]]
            i = group_of[i]
        return i
    if len(good) > 1:
        bx = np.float64([it["box"] for it in good])
        lhs = np.float64([it["lh"] for it in good])
        reach = MISS_REACH * np.hypot(bx[:, 2] - bx[:, 0], bx[:, 3] - bx[:, 1])
        join = max(0.7, MISS_ROW)   # one_text: stacked closer than 0.7, side by side closer than MISS_ROW letter heights
        for i in range(len(good) - 1):
            dx = np.maximum(0.0, np.maximum(bx[i, 0] - bx[i + 1:, 2], bx[i + 1:, 0] - bx[i, 2]))
            dy = np.maximum(0.0, np.maximum(bx[i, 1] - bx[i + 1:, 3], bx[i + 1:, 1] - bx[i, 3]))
            near = np.hypot(dx, dy) < join * np.minimum(lhs[i], lhs[i + 1:]) + reach[i] + reach[i + 1:]
            for j in np.nonzero(near)[0]:
                j = int(j) + i + 1
                if root(i) != root(j) and one_text(good[i], good[j]):
                    group_of[root(j)] = root(i)
    groups = {}
    for i, it in enumerate(good):
        groups.setdefault(root(i), []).append(it)
    if len(groups) > MISS_REGIONS:   # no comic page (each found text carries a page-sized mask): nothing is added
        import sys
        print(f"[detect] whole-page text search skipped: {len(groups)} separate texts found", file=sys.stderr, flush=True)
        return []
    groups = [_read_order(g) for g in groups.values()]
    # a group counts when it holds enough letters of the source language (an English shout of MISS_SHOUT letters with
    # "!" or "?" too); one read only weakly (outlined, tilted or hand lettering) is marked "weak": kept as it is unless
    # the translator model's second reading finds lettering there (a bit of drawing read as letters is never lettered)
    out, used = [], []
    for g in sorted(groups, key=lambda g: -sum(_area(it["box"]) for it in g)):
        n, worst = sum(it["n"] for it in g), min(it["score"] for it in g)
        text = " ".join(it["text"] for it in g)
        if n < need and not (src == "en" and n >= MISS_SHOUT and text.rstrip()[-1:] in "!?"):
            unread += g   # a stub too short to count: lettering not read
            continue
        box = [min(it["box"][0] for it in g), min(it["box"][1] for it in g), max(it["box"][2] for it in g),
               max(it["box"][3] for it in g)]
        if any(_inside(box, t["bbox"]) > 0.7 for t in out):
            continue   # the same lines grouped twice
        mask = None
        if all(it["poly"] is not None for it in g):
            mask = np.zeros((H, W), np.uint8)
            for it in g:
                cv2.fillPoly(mask, [np.round(np.asarray(it["poly"], np.float32)).astype(np.int32)], 1)
            mask = mask > 0
        # a lone "<" in front of a level line is an icon drawn before it (a chat window's back arrow: it
        # was erased and a ">" was added to the translation): the block starts after it
        t0 = text.strip()
        if len(g) == 1 and t0[:1] in "<〈＜" and not any(c in t0 for c in ">〉＞") and abs(g[0]["ang"]) < MISS_TILT:
            cut = box[0] + (box[2] - box[0]) / max(1, len(t0))
            box = [cut, box[1], box[2], box[3]]
            if mask is not None:
                mask[:, :int(cut)] = False
        a = float(np.median([it["ang"] for it in g]))
        t = {"cls": "sfx" if sound_word(text, src, MISS_TILT < abs(a) < 80.0) else "text", "score": 0.5, "bbox": box,
             "mask": mask, "bubble": None, "parent": None, "found": True, "weak": worst < MISS_SCORE}
        if MISS_TILT < abs(a) < 45.0:
            t["angle"] = round(a, 1)
        best = 0.0
        for bi, b in enumerate(bubbles):
            s = _inside(box, b["bbox"])
            if s > 0.6 and s > best:
                best, t["bubble"] = s, bi
        if t["bubble"] is not None:
            t["cls"] = "text"   # in a balloon: dialogue (the model card's rule for the layout model's own boxes)
        out.append(t)
        used.append(g)
    _mark_partial(arr, out, used, unread, bubbles)
    return out


MIX_HEIGHT = 2.5      # _mixed_lines: a found block whose read lines differ this much in height …
MIX_TURN = 20.0       # … or in direction (degrees) holds several texts the line finder joined


def _mixed_lines(detail):
    """Does the crop reading of a found block (PaddleReader.read detail) hold lines of several texts: heights that differ
    MIX_HEIGHT times, or directions MIX_TURN degrees apart? (Headlines on several papers drawn at different angles on a
    desk were found as one block and lettered as one line across all three papers.) Such a block is kept as drawn."""
    from . import paddle_ocr
    # (lines of two letters or more: a lone "~" or "!" drawn at its own angle next to a tilted line is part of it)
    kept = [k for k in (detail or {}).get("kept") or [] if k[2] is not None and sum(c.isalnum() for c in k[0]) >= 2]
    if len(kept) < 2:
        return False
    hs = [paddle_ocr._height(k[2]) for k in kept]
    angs = [paddle_ocr.line_angle(k[2]) for k in kept
            if paddle_ocr._width(k[2]) >= 1.5 * paddle_ocr._height(k[2])]   # (a short box has no direction)
    turn = max(angs) - min(angs) if len(angs) >= 2 else 0.0
    return max(hs) > MIX_HEIGHT * max(1.0, min(hs)) or MIX_TURN < turn < 180.0 - MIX_TURN


def _mark_partial(arr, found, groups, unread, bubbles):
    """A text region read only in part is kept whole, never in fragments. A region = the found texts outside balloons
    (`found`, their lines `groups`) and the lines the recogniser could not read (`unread`: weak readings with a letter of
    the source's script, stubs too short to count) that lie near one another (MISS_NEAR letter heights) in about the same ink. When the read lines
    hold less than MISS_PART of the region's line area and a found text in it is tilted, each found text in it is marked
    "partial" (a text piece, kept as drawn: see build_units). An unread line counts only when it is MISS_LONG letter
    heights long (not one blob of art) and lies outside every balloon (a balloon's text is the layout model's)."""
    regions = [{"t": [t], "read": sum(_poly_area(it["poly"], it["box"]) for it in g), "unread": 0.0, "items": list(g)}
               for t, g in zip(found, groups) if t.get("bubble") is None]
    if not regions or not unread:
        return
    if len(regions) > MISS_REGIONS or sum(len(r["items"]) for r in regions) + len(unread) > MISS_LINES:
        return   # a page of hundreds of texts or lines is no note on a sheet: the rule stays out (and its cost small)

    def ink(it):
        if "ink" not in it:
            it["ink"] = ink_colour(arr, it["box"], it["poly"])
        return it["ink"]

    def near(a, b, lh):
        if _box_gap(a["box"], b["box"]) >= MISS_NEAR * lh:
            return False
        ia, ib = ink(a), ink(b)
        return ia is None or ib is None or np.abs(ia - ib).sum() <= 2 * MISS_TONE

    def measure(r):   # a region's letter height (median of its lines) and box, kept with it
        r["lh"] = float(np.median([it["lh"] for it in r["items"]]))
        r["box"] = [min(it["box"][0] for it in r["items"]), min(it["box"][1] for it in r["items"]),
                    max(it["box"][2] for it in r["items"]), max(it["box"][3] for it in r["items"])]

    def lh_of(r):
        return r["lh"]

    def join(r0, r):
        r0["t"] += r["t"]
        r0["read"] += r["read"]
        r0["unread"] += r["unread"]
        r0["items"] += r["items"]
        measure(r0)
        regions[:] = [x for x in regions if x is not r]   # (by identity: a region holds numpy arrays, no == on dicts)

    for r in regions:
        measure(r)
    # found texts next to each other in the same ink: one region (the lines of one note read as stubs). Each pair of the
    # first regions is compared once (a union-find: no rescan after a merge), with the letter height of each first region
    lhs = [r["lh"] for r in regions]
    boxes = [r["box"] for r in regions]
    top = list(range(len(regions)))

    def root(i):
        while top[i] != i:
            top[i] = top[top[i]]
            i = top[i]
        return i
    for i in range(len(regions)):
        for j in range(i + 1, len(regions)):
            lh = min(lhs[i], lhs[j])
            if root(i) == root(j) or _box_gap(boxes[i], boxes[j]) >= MISS_NEAR * lh:
                continue
            if any(near(p, q, lh) for p in regions[i]["items"] for q in regions[j]["items"]):
                a, b = root(i), root(j)
                top[max(a, b)] = min(a, b)
    first = list(regions)
    for j in range(len(first)):   # in index order, each into its group's lowest member
        if root(j) != j:
            join(first[root(j)], first[j])
    for u in unread:
        x0, y0, x1, y1 = _turned(u["poly"], u["box"], u["ang"])
        if any(_inside(u["box"], b["bbox"]) > 0.6 for b in bubbles):
            continue
        hit = []
        for r in regions:
            lh = lh_of(r)
            if max(x1 - x0, y1 - y0) >= MISS_LONG * lh and min(x1 - x0, y1 - y0) >= 0.5 * lh \
                    and _box_gap(u["box"], r["box"]) < MISS_NEAR * lh and any(near(u, it, lh) for it in r["items"]):
                hit.append(r)
        if not hit:
            continue
        for r in hit[1:]:   # the unread line joins the regions it touches
            join(hit[0], r)
        hit[0]["unread"] += _poly_area(u["poly"], u["box"])
    for r in regions:
        # only a region with tilted lettering (a note, a sign, a prop drawn at an angle: the line finder breaks such
        # lines up); next to level lettering the "unread line" was a drawing more often than a missed line (a small
        # balloon on an old scan, beside a drawn machine)
        if not any(t.get("angle") is not None for t in r["t"]):
            continue
        if r["unread"] and r["read"] < MISS_PART * (r["read"] + r["unread"]):
            for t in r["t"]:
                t["partial"], t["cls"] = True, "text"


DETACH_SMALL = 0.7    # an inner box's own closed balloon holds at most this share of its big box: another balloon


def faint_balloons(arr, texts, bubbles, faint, panels=()):
    """A balloon the layout model was not sure of (`faint`: layout_items) that stands round a text without one: a see-through
    balloon on a painting, without an outline, had 0.34 and its neighbour 0.51. Without a map it was painted away with its words,
    and they were lettered on the painting. It counts where the picture shows it: its ground is another one than what lies right
    outside it, nearly all along its edge; it is a balloon's shape (its tail apart), clear of the other balloons, and no
    larger round its text than a paper box is (PAPER_MAX). One that is a panel of the page (`panels`) is none: a panel filled by
    the letters on a building passed all of it. `arr` HxWx3 uint8. Adds to `bubbles`, sets the texts' "bubble"."""
    import cv2
    H, W = arr.shape[:2]
    for b in sorted(faint, key=lambda b: -b["score"]):
        if len(bubbles) >= 250 or any(_iou(b["bbox"], p) > 0.7 for p in panels):   # (250: what the balloon map holds)
            continue
        m = np.asarray(b["mask"], bool)
        x0, y0, x1, y1 = int(b["bbox"][0]), int(b["bbox"][1]), int(b["bbox"][2]) + 1, int(b["bbox"][3]) + 1
        z = np.s_[max(0, y0 - 12):min(H, y1 + 12), max(0, x0 - 12):min(W, x1 + 12)]
        w = m[z]
        if w.sum() < 400 or w.sum() < 0.98 * m.sum():
            continue
        shut = cv2.morphologyEx(w.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))   # (letters cut out of the map)
        mine = []
        for t in texts:
            tx0, ty0, tx1, ty1 = [int(v) for v in t["bbox"]]
            on = shut[max(0, ty0 - z[0].start):max(0, ty1 - z[0].start), max(0, tx0 - z[1].start):max(0, tx1 - z[1].start)]
            if t.get("bubble") is None and t.get("cls", "text") == "text" and on.sum() >= 0.9 * _area(t["bbox"]):
                mine.append(t)
        if not mine or w.sum() > PAPER_MAX * sum(_area(t["bbox"]) for t in mine):
            continue
        if any(k.get("mask") is not None and (np.asarray(k["mask"], bool)[z] & w).sum() > 0.02 * w.sum() for k in bubbles):
            continue
        r = max(3, int(0.12 * min(x1 - x0, y1 - y0)))
        body = cv2.morphologyEx(shut, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
        if body.sum() < 0.6 * w.sum() or _solidity(body) < PAPER_JOINED:
            continue
        # the picture's step at its edge: the mean colour 2 to 6 px inside against the one 2 to 6 px outside, at each place of the edge
        k3, k13 = np.ones((5, 5), np.uint8), np.ones((13, 13), np.uint8)
        inner = body & ~(cv2.erode(body.astype(np.uint8), k13) > 0) & (cv2.erode(body.astype(np.uint8), k3) > 0)
        outer = (cv2.dilate(shut, k13) > 0) & ~(cv2.dilate(shut, k3) > 0)
        px = arr[z].astype(np.float32)
        mean = []
        for part in (inner, outer):
            n = cv2.boxFilter(part.astype(np.float32), -1, (13, 13), normalize=False, borderType=cv2.BORDER_CONSTANT)
            mean.append((cv2.boxFilter(px * part[..., None], -1, (13, 13), normalize=False, borderType=cv2.BORDER_CONSTANT) / np.maximum(n, 1)[..., None], n >= 8))
        rim = body & ~(cv2.erode(body.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0) & mean[0][1] & mean[1][1]
        if rim.sum() < 40 or (np.abs(mean[0][0] - mean[1][0]).sum(axis=2)[rim] >= FAINT_STEP).mean() < FAINT_EDGE:
            continue
        bubbles.append({"cls": "bubble", "score": b["score"], "bbox": b["bbox"], "mask": m})
        for t in mine:
            t["bubble"] = len(bubbles) - 1
            t.pop("partial", None)


def _ink_in(im, full, box, at):
    """The letters' own points (x, y) in a text box: what is not the ground's colour, clear of the shape's edge `full` (its map, holes
    filled, cut at `at` = (x, y) of the picture). A box is often wider than its words: a corner of it says nothing."""
    import cv2
    ox, oy = at
    x0, y0, x1, y1 = max(0, -ox, int(box[0]) - ox), max(0, -oy, int(box[1]) - oy), int(box[2]) + 1 - ox, int(box[3]) + 1 - oy
    on = cv2.erode(full, np.ones((7, 7), np.uint8))[y0:max(y0, y1), x0:max(x0, x1)] > 0
    px = im[y0 + oy:y0 + oy + on.shape[0], x0 + ox:x0 + ox + on.shape[1], :3].astype(np.int32)
    on = on[:px.shape[0], :px.shape[1]]
    if on.sum() < 50:
        return None
    q = px[on] >> 4
    keys, cnt = np.unique((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], return_counts=True)
    k = int(keys[cnt.argmax()])
    ground = np.median(px[on][((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]) == k], axis=0)
    yy, xx = np.nonzero(on & (np.abs(px - ground).sum(axis=2) > 90))
    return None if len(yy) < 20 else (xx + x0 + ox, yy + y0 + oy)


def _bodies(m, r):
    """The map `m` (uint8) without all that is thinner than 2 r (a bridge between two balloons, a tail): what is left of its shapes. (By a distance
    map, as _grown: a disc of a large balloon's size run over the picture takes a minute.)"""
    import cv2
    return m if r < 1 else (cv2.distanceTransform(np.pad(m, 1), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)[1:-1, 1:-1] > r).astype(np.uint8)


def _grown(m, r):
    """The map `m` (uint8) and all that lies within r of it."""
    import cv2
    return m if r < 1 or not m.any() else (cv2.distanceTransform((m == 0).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE) <= r).astype(np.uint8)


def _shapes(mask, boxes, sizes=None, im=None):
    """Balloons that hang together by thin bridges only, or do not touch at all, on the map the layout model gave as one (a chain of three; a
    spiky shout beside another balloon): two or more of its shapes, after all that is thinner than a line of letters (BRIDGE) is taken
    away (then BROAD), hold texts (`boxes`), each text lies in one of them (PART_HELD), the shape is larger than its texts, and the texts are farther apart
    than the lines of one text (a balloon that something drawn across it cuts in two stays one).
    -> as joined_lobes: (their maps, for each box the number of its map), or None."""
    import cv2
    ys, xs = np.nonzero(mask)
    x0, y0 = int(xs.min()) - 1, int(ys.min()) - 1
    m = np.pad(mask[y0 + 1:ys.max() + 1, x0 + 1:xs.max() + 1], 1).astype(np.uint8)
    known = [s for s in sizes or [] if s]

    def held(near, n):   # (which shape each text lies in, and with how much of it; None: a text beside the map)
        got = []
        for b in boxes:
            at = np.s_[max(0, int(b[1]) - y0):max(0, int(b[3]) + 1 - y0), max(0, int(b[0]) - x0):max(0, int(b[2]) + 1 - x0)]
            c = np.bincount(near[at][m[at] > 0], minlength=n)
            if c.sum() < 0.5 * max(1.0, (b[2] - b[0]) * (b[3] - b[1])):
                return None
            got.append((int(c.argmax()), float(c.max() / c.sum())))
        return got
    for r in dict.fromkeys(int(thick * min(known) / 2 + 0.5) if known else 0 for thick in (0, BRIDGE, BROAD)):
        n, lab, _st, _c = cv2.connectedComponentsWithStats(_bodies(m, r), connectivity=8)
        if n < 3:
            continue

        def nearest(keep):   # (each place goes with the nearest of the shapes `keep`: its place in that list)
            num = np.full(n, -1)
            num[keep] = np.arange(len(keep))
            at = num[lab]
            _d, by = cv2.distanceTransformWithLabels((at < 0).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_CCOMP)
            of = np.zeros(int(by.max()) + 1, int)
            of[by[at >= 0]] = at[at >= 0]
            return of[by]
        first = held(lab if r == 0 else nearest(np.arange(1, n)) + 1, n)
        if first is None:
            continue
        keep = list(dict.fromkeys(k for k, _s in first))
        if len(keep) < 2:
            continue
        near = nearest(keep)
        side = held(near, len(keep))
        if side is None or min(s for _k, s in side) < PART_HELD or len({k for k, _s in side}) < len(keep):
            continue
        side = [k for k, _s in side]
        ink = [None if im is None else _ink_in(im, m, b, (x0, y0)) for b in boxes]
        ink = [b if p is None else [float(p[0].min()), float(p[1].min()), float(p[0].max()), float(p[1].max())] for p, b in zip(ink, boxes)]
        line = max(min([b[2] - b[0], b[3] - b[1]] + ([LOBE_APART * s] if s else [])) for b, s in zip(boxes, sizes or [None] * len(boxes)))
        if any(((near == k) & (m > 0)).sum() < sum((b[2] - b[0]) * (b[3] - b[1]) for b, s in zip(ink, side) if s == k) for k in range(len(keep))):
            continue
        if min(np.hypot(max(0.0, a[0] - b[2], b[0] - a[2]), max(0.0, a[1] - b[3], b[1] - a[3]))
               for a, s in zip(ink, side) for b, t in zip(ink, side) if s != t) < line:
            continue
        maps = []
        for k in range(len(keep)):
            p = np.zeros(mask.shape, bool)
            p[y0 + 1:ys.max() + 1, x0 + 1:xs.max() + 1] = ((near == k) & (m > 0))[1:-1, 1:-1]
            maps.append(p)
        return maps, side
    return None


def joined_lobes(mask, boxes, sizes=None, im=None, solid=LOBE_SOLID, more=()):
    """Balloons grown together that the layout model found as one: _shapes (joined by thin bridges, or not at all), else _neck (two, joined
    broadly; when a tail spoils their shapes, looked at without it); each part with two texts or more is looked at again.
    `sizes`: the texts' letter sizes (px), `im`: the picture, `more`: ways beside the usual ones (LOBE_FINDS). -> (the maps, for each box the number
    of its map), or None."""
    if len(boxes) < 2 or mask.sum() < 400:
        return None
    got = _shapes(mask, boxes, sizes, im) or _neck(mask, boxes, sizes, im)
    known = [s for s in sizes or [] if s]
    if got is None and known:
        import cv2
        r = int(BRIDGE * min(known) / 2 + 0.5)
        ys, xs = np.nonzero(mask)
        z = np.s_[max(0, ys.min() - 2 * r - 2):ys.max() + 2 * r + 3, max(0, xs.min() - 2 * r - 2):xs.max() + 2 * r + 3]
        whole = np.zeros(mask.shape, bool)   # (the shapes at their full size, without what is thin)
        whole[z] = _grown(_bodies(mask[z].astype(np.uint8), r), r) > 0
        whole &= mask
        got = _neck(whole, boxes, sizes, im) if 400 <= whole.sum() < mask.sum() else None
        if got is not None:   # (the tail goes with the nearer one)
            off = [cv2.distanceTransform((~p[z]).astype(np.uint8), cv2.DIST_L2, 5) for p in got[0]]
            first = off[0] <= off[1]
            maps = [np.zeros(mask.shape, bool) for _ in off]
            maps[0][z], maps[1][z] = mask[z] & first, mask[z] & ~first
            got = maps, got[1]
    got = got or _neck(mask, boxes, sizes, im, True, solid, more=more)
    if got is None and 2 < len(boxes) <= CHAIN[0]:
        got = _neck(mask, boxes, sizes, im, chain=True) or _neck(mask, boxes, sizes, im, True, solid, True, more)
    if got is None:
        return None
    maps, side = list(got[0]), list(got[1])
    for k in range(len(maps)):   # (a chain: one of the parts may be two again)
        mine = [i for i, s in enumerate(side) if s == k]
        two = joined_lobes(maps[k], [boxes[i] for i in mine], [sizes[i] for i in mine] if sizes else None, im, solid, more) if len(mine) > 1 else None
        if two is not None:
            new = [k] + list(range(len(maps), len(maps) + len(two[0]) - 1))
            maps[k] = two[0][0]
            maps += two[0][1:]
            for i, s in zip(mine, two[1]):
                side[i] = new[s]
    return maps, side


ON_OTHER = 0.2      # filled_up: words with less of their box than this on free ground stand in another balloon the map has


def filled_up(im, part, free, own=(), rest=()):
    """The map of one of the balloons joined_lobes cut (`part`, HxW bool), with the bites in it filled: the layout model saw two balloons as one, and one
    of them badly (its words stood tiny in what was left). Its own paper only, joined to it, letters in it included, on places no other balloon
    has (`free`): within the hull of its body (no tail, no bridge: the white between two panels lies beside those), when that is a good
    piece of it (BITE), then what ends a little past it (the bite may have taken the balloon's end). `own`: the boxes of the words in it, `rest`:
    those of words that are not in the balloon that was cut: never past halfway to them (one more balloon on the same bridge that the layout
    model did not see, or saw a few specks of: its paper is as white, and the map ran over its words), unless they stand in a balloon the map has."""
    import cv2
    if im is None:
        return part
    ys, xs = np.nonzero(part)
    past = max(2, int(0.1 * min(np.ptp(ys), np.ptp(xs))))
    z = np.s_[max(0, ys.min() - past):ys.max() + past + 1, max(0, xs.min() - past):xs.max() + past + 1]
    m, sub = part[z], im[z][:, :, :3].astype(np.int32)
    q = sub[m] >> 4
    keys, cnt = np.unique((q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2], return_counts=True)
    k = int(keys[cnt.argmax()])
    near = np.abs(sub - (np.array([k >> 8, (k >> 4) & 15, k & 15]) * 16 + 8)).sum(axis=2) < 60
    body = _bodies(_grown(np.pad(m, 3 * past + 1).astype(np.uint8), 3 * past), 3 * past)   # (its bites closed, then tails and bridges taken off)
    body = _grown(_bodies(body, past), past)[3 * past + 1:-3 * past - 1, 3 * past + 1:-3 * past - 1]
    if near[m].mean() < 0.6 or not body.any():   # (no one paper: a painting seen through it)
        return part
    hull = np.zeros(m.shape, np.uint8)
    cv2.fillConvexPoly(hull, cv2.convexHull(np.argwhere(body > 0)[:, ::-1].astype(np.int32)), 1)
    can = free[z] | m

    def off(b):   # (words that stand on another balloon's own place on the map: that place is not free, and a bite beside it is ours)
        at = free[max(0, int(b[1])):int(b[3]) + 1, max(0, int(b[0])):int(b[2]) + 1]
        return at.size > 0 and at.mean() > ON_OTHER
    rest = [b for b in rest if off(b)]
    if len(own) and len(rest):
        y, x = (np.arange(s.start, s.start + n, dtype=np.float32) for s, n in zip(z, m.shape))   # (the window ends where the page does)

        def far(boxes):   # (box by box: all at once took gigabytes for a large balloon on a page with many texts)
            out = np.full(m.shape, np.inf, np.float32)
            for b in boxes:
                np.minimum(out, (np.maximum(np.maximum(b[1] - y, y - b[3]), 0) ** 2)[:, None] + np.maximum(np.maximum(b[0] - x, x - b[2]), 0) ** 2, out=out)
            return out
        can &= m | (far(own) <= far(rest))

    def grown(room):   # (the paper joined to the map in there, with what it closes in)
        _n, lab = cv2.connectedComponents(((near & (room > 0) & can) | m).astype(np.uint8), connectivity=4)
        got = lab == int(np.bincount(lab[m])[1:].argmax()) + 1
        k, out, st, _c = cv2.connectedComponentsWithStats(np.pad(~(got | m), 1, constant_values=True).astype(np.uint8), connectivity=8)
        letter = st[:, cv2.CC_STAT_AREA] <= HOLE * m.sum()   # (a larger hole is a drawing in the balloon: the map leaves it out on purpose)
        letter[0] = True
        letter[out[0, 0]] = False
        return letter[out][1:-1, 1:-1] & can
    full = grown(hull)
    if (full & ~m).sum() < BITE * m.sum():
        return part
    room = _grown(hull, past)
    n, lab = cv2.connectedComponents((grown(room) & ~full).astype(np.uint8), connectivity=8)
    ends = np.ones(n, bool)
    ends[np.unique(lab[cv2.erode(room, np.ones((3, 3), np.uint8), borderValue=0) == 0])] = ends[0] = False
    got = part.copy()
    got[z] = full | ends[lab]
    return got


def _more_notches(c, d):
    """The other notches beside the deepest one between two corners of an outline's hull (`c`: the outline's points, `d`: one of its convexityDefects),
    which are not reported: a chain of three has two on each side. Between it and the deepest one the outline comes out again, by the balloon in
    the middle; along one round bite (a head in front of the balloon) it does not, and that is one notch (OUT_AGAIN). -> [(the point, how deep it is)]."""
    import cv2
    s, e, f = (int(v) for v in d[:3])
    p, out = c.reshape(-1, 2).astype(float), []

    def over(way):
        """How far each point of the way lies off the straight line between its ends (+ and - are its two sides)."""
        a, q = way[-1] - way[0], way - way[0]
        return (a[0] * q[:, 1] - a[1] * q[:, 0]) / max(1.0, float(np.hypot(*a)))
    along = p[e] - p[s]
    deep = np.sign(over(p[[s, f, e]])[1])
    inward = np.array([-along[1], along[0]]) / max(1.0, float(np.hypot(*along)))
    inward *= np.sign((p[f] - p[s]) @ inward) * 4 * float(np.ptp(p, axis=0).max())
    for i, j in ((s, f), (f, e)):
        way = p[np.arange(i, j + 1 + (len(p) if j < i else 0)) % len(p)]
        q = np.round(np.vstack([way, way[-1] + inward, way[0] + inward])).astype(np.int32).reshape(-1, 1, 2)   # (closed far inside: only what faces outwards counts)
        try:
            more = cv2.convexityDefects(q, cv2.convexHull(q, returnPoints=False)) if len(way) > 8 else None
        except cv2.error:   # (it crosses itself)
            continue
        for k, depth in [(int(m[2]), m[3] / 256) for m in (more.reshape(-1, 4) if more is not None else ()) if m[2] < len(way)]:
            if (-deep * over(way[k:] if j == f else way[:k + 1])).max() >= OUT_AGAIN * depth:
                out.append((way[k], depth))
    return out


def _neck(mask, boxes, sizes=None, im=None, loose=False, solid=LOBE_SOLID, chain=False, more=()):
    """Two balloons grown together that the layout model found as one: its map `mask` has a neck between two notches of its outline,
    each side is a balloon's shape of its own with texts of its own (`boxes`), no text stands on the neck, and the texts are farther
    apart than the lines of one text. (Two speakers' or two moments' words became one piece, and one of the balloons stayed empty.)
    `sizes`: the texts' letter sizes (px; without them a box's short side: right for one line, far too much for columns side by side),
    `im`: the picture, to go by the letters instead of the boxes' corners. `loose`: a shout's spikes and a tail do not count for a balloon's shape
    (_bodies); then the texts are clearly apart, or the neck is narrow (LOBE_LOOSE), or it lies between two deep notches (LOBE_DEEP).
    `chain`: a side with two texts or more need not be a balloon's shape when it has such a neck itself (three set aslant, one below the other:
    two of them together are hollow, and no cut was ever made); and every notch counts, not the deepest on each side only. `more`: ways that `loose`
    takes beside its own where each side is fuller than the whole (LOBE_FINDS).
    -> (the maps of the two, for each box 0 or 1), or None."""
    import cv2
    known = [s for s in sizes or [] if s]
    if loose and not known:
        return None
    ys, xs = np.nonzero(mask)
    if len(boxes) < 2 or len(ys) < 400:
        return None
    x0, y0 = int(xs.min()) - 1, int(ys.min()) - 1
    m = np.pad(mask[y0 + 1:ys.max() + 1, x0 + 1:xs.max() + 1], 1).astype(np.uint8)
    c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    full = np.zeros(m.shape, np.uint8)
    cv2.drawContours(full, [c], -1, 1, -1)
    whole = _solidity(full)
    if whole >= (LOBE_SOLID_TWO if loose else solid) or len(c) < 8:
        return None
    try:
        notches = cv2.convexityDefects(c, cv2.convexHull(c, returnPoints=False))
    except cv2.error:   # (an outline that crosses itself)
        return None
    notches, least = notches.reshape(-1, 4) if notches is not None else (), min([0.05 * min(m.shape)] + ([0.5 * min(known)] if loose else []))
    at = [(c[int(d[2])].reshape(-1).astype(float), d[3] / 256) for d in notches if d[3] / 256 >= least]
    if chain:
        at = sorted(at + [n for d in notches if d[3] / 256 >= least for n in _more_notches(c, d) if n[1] >= least], key=lambda n: -n[1])[:CHAIN[1]]
    line = max(min([b[2] - b[0], b[3] - b[1]] + ([LOBE_APART * s] if s else [])) for b, s in zip(boxes, sizes or [None] * len(boxes)))
    pts = [None if im is None else _ink_in(im, full, b, (x0, y0)) for b in boxes]
    pts = [(np.array([q[0], q[2], q[0], q[2]]), np.array([q[1], q[1], q[3], q[3]])) if p is None else p for p, q in zip(pts, boxes)]

    def chained(parts, full_by):
        """Is each of the two parts a balloon's shape, or one that a neck of its own parts again between its texts?"""
        for p, k in zip(parts, big):
            if _solidity(p) < full_by:
                mine = [i for i, (x, y) in enumerate(pts) if np.mean(lab[np.clip((y - y0).astype(int), 0, lab.shape[0] - 1), np.clip((x - x0).astype(int), 0, lab.shape[1] - 1)] == k) > 0.5]
                if len(mine) < 2:
                    return False
                part = np.zeros(mask.shape, bool)
                part[ys, xs] = (lab == k)[ys - y0, xs - x0]
                if _neck(part, [boxes[i] for i in mine], [sizes[i] for i in mine] if sizes else None, im, loose, solid, len(mine) > 2, more) is None:
                    return False
        return True
    best = None
    ways = LOBE_TWO if solid != LOBE_SOLID else LOBE_LOOSE + LOBE_DEEP if whole < LOBE_SOLID else LOBE_DEEP
    more = more if whole < FINDS_FULL[2] else ()
    for i, (a, deep) in enumerate(at):
        for b, deep2 in at[i + 1:]:
            neck = float(np.hypot(*(b - a)))
            if neck < 4 or best is not None and neck >= best[0]:
                continue
            u = (b - a) / neck
            far = [u[0] * (y - y0 - a[1]) - u[1] * (x - x0 - a[0]) for x, y in pts]   # (the letters' way off the cut, + on one side)
            side = [int(np.median(f) > 0) for f in far]
            far = [np.sort(f if k else -f) for f, k in zip(far, side)]
            near = [float(f[int(LOBE_OVER * len(f))]) for f in far]
            if min(near) <= 0 or len(set(side)) < 2:
                continue
            gap = sum(min(v for v, k in zip(near, side) if k == s) for s in (0, 1)) / line
            if gap < (min(w[0] for w in (*ways, *more)) if loose else 1):
                continue
            cut = full.copy()
            cv2.line(cut, tuple(int(v) for v in a), tuple(int(v) for v in b), 0, 2)
            n, lab, st, _ = cv2.connectedComponentsWithStats(cut, connectivity=4)
            big = [k for k in range(1, n) if st[k, cv2.CC_STAT_AREA] >= (0.03 if loose else 0.15) * full.sum()]
            if len(big) != 2:
                continue
            wide, bodies = [], [lab == k for k in big]
            if loose:
                r = int(BRIDGE * min(known) / 2 + 0.5)
                bodies = [_grown(_bodies(p.astype(np.uint8), r), r) > 0 for p in bodies]
                if not all(p.any() for p in bodies):
                    continue
            for p in bodies:
                yy, xx = np.nonzero(p)
                t = xx * u[0] + yy * u[1]
                wide.append(float(t.max() - t.min()))
            if loose:
                many, like, across, stands = LOBE_LIKE
                alike = [d for p, d in at if p is not a and p is not b and d >= like * min(deep, deep2)]
                if len(alike) >= many and neck >= across * max(wide) and max(deep, deep2) <= stands * max(alike):
                    continue   # (two of the many notches all round one balloon: two paragraphs in a shout)
                fits = [gap >= g and neck <= w * min(wide) and min(deep, deep2) >= d * min(known) for g, w, d in (*ways, *more)]
                full_by = 0.9 if any(fits[:len(ways)]) else max(FINDS_FULL[0], whole + FINDS_FULL[1])
                if not any(fits) or min(_solidity(p) for p in bodies) < full_by and not (chain and chained(bodies, full_by)):
                    continue
            elif neck > LOBE_NECK * min(wide) or min(_solidity(p) for p in bodies) < max(0.9, whole + LOBE_MORE) and not (chain and chained(bodies, max(0.9, whole + LOBE_MORE))):
                continue
            on = [np.bincount(lab[np.clip((y - y0).astype(int), 0, lab.shape[0] - 1), np.clip((x - x0).astype(int), 0, lab.shape[1] - 1)], minlength=n)[big] for x, y in pts]
            held = [int(v.argmax()) for v in on]
            if len({(s, k) for s, k in zip(side, held)}) != 2 or len(set(held)) != 2:
                continue
            best = (neck, lab == big[held[side.index(0)]], lab == big[held[side.index(1)]], side)
    if best is None:
        return None
    _n, one, two, side = best
    off = [cv2.distanceTransform((~p).astype(np.uint8), cv2.DIST_L2, 5) for p in (one, two)]   # (the cut goes through the neck only, not on through what lies beyond)
    near = (off[1] < off[0])[ys - y0, xs - x0]
    maps = []
    for k in (0, 1):
        p = np.zeros(mask.shape, bool)
        p[ys[near == bool(k)], xs[near == bool(k)]] = True
        maps.append(p)
    return maps, side


def joined_with(nums, i):
    """What a balloon's entry says of those it was found as one with (`nums`: all their numbers): "pair", the number of the other one; in a chain of three
    and more "chain" too, all the others' ("pair" stays one number: what reads a stored page knows it so)."""
    rest = [n for n in nums if n != i]
    return {"pair": rest[0], **({"chain": rest} if len(rest) > 1 else {})}


def split_joined(texts, bubbles, im=None, sizes=None):
    """joined_lobes for each balloon the layout model found with two texts or more: each other lobe is a balloon of its own. `sizes`: the
    texts' letter sizes. (The finder's words come later: qwen_merge.cut_joined.)"""
    for bi in range(len(bubbles)):
        mine = [t for t in texts if t.get("bubble") == bi and t.get("parent") is None]
        if len(mine) < 2 or bubbles[bi].get("mask") is None or len(bubbles) >= 250:
            continue
        got = joined_lobes(np.asarray(bubbles[bi]["mask"], bool), [t["bbox"] for t in mine],
                           sizes and [next(s for s, x in zip(sizes, texts) if x is t) for t in mine], im)
        if got is None:
            continue
        if len(bubbles) + len(got[0]) > 251:
            continue
        nums = [bi] + list(range(len(bubbles), len(bubbles) + len(got[0]) - 1))
        free = ~np.any([b["mask"] for b in bubbles if b.get("mask") is not None], axis=0)
        bubbles.extend(dict(bubbles[bi]) for _ in nums[1:])
        rest = [t["bbox"] for t in texts if t.get("bubble") != bi and t.get("parent") is None and t.get("cls") != "sfx"]
        for k, i in enumerate(nums):
            part = filled_up(im, got[0][k], free, [t["bbox"] for t, g in zip(mine, got[1]) if g == k], rest)
            free &= ~part
            ys, xs = np.nonzero(part)
            bubbles[i].update(mask=part, bbox=[float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)],
                              **joined_with(nums, i))   # (for qwen_merge: one find over both)
        for t in texts:   # (a box inside a bigger one goes with it)
            if t.get("bubble") == bi:
                own = next((x for x in mine if x is t or x is t.get("parent")), None)
                if own is not None:
                    t["bubble"] = nums[got[1][next(i for i, x in enumerate(mine) if x is own)]]


def detach_inner(gray, texts, bubbles):
    """Horizontal-script pages (ko / en): a box the layout model found inside a bigger box is its own piece when it sits
    in a closed balloon of its own (paper_region) that holds clearly less than the big box (the big box ran
    over two joined balloons, so the inner boxes, one per balloon, were dropped as "already read" and two speakers became
    one piece, one balloon left empty). The inner box gets that balloon (a new paper bubble, cut out of the big box's
    balloon) and is marked "detached" (own_lines: the big box's reading leaves its lines out); a big box whose area such
    boxes cover (85 %) is dropped. -> texts."""
    H, W = gray.shape
    gone = set()
    for t in texts:
        p = t.get("parent")
        if p is None or t["cls"] != "text":
            continue
        r = paper_region(gray, t["bbox"])
        if r is None:
            continue
        sub, (ox, oy), rb = r
        if _inside(p["bbox"], rb) > DETACH_SMALL or _inside(t["bbox"], rb) < 0.8:
            continue
        m = np.zeros((H, W), bool)
        m[oy:oy + sub.shape[0], ox:ox + sub.shape[1]] = sub
        pb, cut = p.get("bubble"), {}
        if pb is not None and bubbles[pb].get("mask") is not None:
            whole = np.asarray(bubbles[pb]["mask"], bool)
            bubbles[pb]["mask"], cut = whole & ~m, {"cut": (pb, whole & m)}   # (for give_back)
        bubbles.append({"cls": "bubble", "score": 0.5, "bbox": [float(v) for v in rb], "mask": m, "paper": True, **cut})
        t["bubble"], t["parent"], t["detached"] = len(bubbles) - 1, None, True
        gone.add(id(p))
    # inner boxes side by side (their heights overlap, their widths do not): in a horizontal script two texts, never
    # one; the big box's balloon is shared out, each pixel to the nearest of them
    for p in texts:
        kids = [k for k in texts if k.get("parent") is p and k["cls"] == "text"]
        if len(kids) < 2:
            continue
        kids.sort(key=lambda k: k["bbox"][0])
        side = all(min(a["bbox"][3], b["bbox"][3]) - max(a["bbox"][1], b["bbox"][1])
                   >= 0.6 * min(a["bbox"][3] - a["bbox"][1], b["bbox"][3] - b["bbox"][1])
                   and min(a["bbox"][2], b["bbox"][2]) - max(a["bbox"][0], b["bbox"][0])
                   <= 0.1 * min(a["bbox"][2] - a["bbox"][0], b["bbox"][2] - b["bbox"][0])
                   for a, b in zip(kids, kids[1:]))
        if not side:
            continue
        pb = p.get("bubble")
        if pb is not None and bubbles[pb].get("mask") is not None and all(k.get("bubble") == pb for k in kids):
            bm = np.asarray(bubbles[pb]["mask"], bool)
            ys, xs = np.nonzero(bm)
            near = np.argmin(np.stack([np.maximum(np.maximum(k["bbox"][0] - xs, xs - k["bbox"][2]), 0) for k in kids]), axis=0)
            for i, k in enumerate(kids):
                m = np.zeros((H, W), bool)
                m[ys[near == i], xs[near == i]] = True
                if not m.any():
                    continue
                yy, xx = ys[near == i], xs[near == i]
                bubbles.append({"cls": "bubble", "score": 0.5, "mask": m, "paper": True,
                                "bbox": [float(xx.min()), float(yy.min()), float(xx.max() + 1), float(yy.max() + 1)]})
                k["bubble"] = len(bubbles) - 1
            bubbles[pb]["mask"] = np.zeros((H, W), bool)
        for k in kids:
            k["parent"], k["detached"] = None, True
        gone.add(id(p))
    out = []
    for t in texts:
        if id(t) in gone:
            inner = [k for k in texts if k.get("detached") and _inside(k["bbox"], t["bbox"]) > 0.85]
            pw = max(1.0, t["bbox"][2] - t["bbox"][0])
            cover = np.zeros(int(pw) + 1, bool)   # the share of the big box's width the detached boxes take
            for k in inner:
                cover[max(0, int(k["bbox"][0] - t["bbox"][0])):max(0, int(k["bbox"][2] - t["bbox"][0])) + 1] = True
            if cover.mean() >= 0.85:
                for k in texts:   # its other inner boxes: pieces of their own
                    if k.get("parent") is t:
                        k["parent"] = None
                continue
        out.append(t)
    return out


def give_back(texts, bubbles):
    """Once the boxes are read and the doubles are gone: a balloon that detach_inner cut out of another one ("cut") and that holds no
    text now was none (its box read words of the others over again; the rows above and below had closed the "region"). Its place goes back
    to the balloon it was cut from, or the finder's rows fall into it and one sentence is cut up. Changes `texts` and `bubbles`."""
    for i in reversed(range(len(bubbles))):
        if "cut" not in bubbles[i] or any(t.get("bubble") == i for t in texts):
            continue
        to, part = bubbles[i]["cut"]
        bubbles[to]["mask"] = np.asarray(bubbles[to]["mask"], bool) | part & bubbles[i]["mask"]   # (what was cut out of it in turn stays with that one)
        del bubbles[i]
        for t in texts:
            if t.get("bubble") is not None and t["bubble"] > i:
                t["bubble"] -= 1
        for b in bubbles[i:]:   # (one cut out of this one is now cut out of the balloon it was in)
            if "cut" in b:
                k, its = b["cut"]
                b["cut"] = (to if k == i else k - (k > i), its)


RULE_SEEN = 0.6       # split_at_rules trusts the line finder's gaps only where its lines hold this share of the block's ink
                      # (on rough 1946 lettering it often finds a few words of a balloon: the "gaps" are then missed words;
                      # measured: plain balloons there 0.2-0.36, the joined balloons 0.85)


def _seen(kern, gray):
    """The share of a block's ink (gray = the block's crop) inside its line kernels grown to their letters; 0 for light
    letters on a dark ground (most of the block "ink": the ground would pass for one huge rule)."""
    ink = gray < float(np.percentile(gray, 90)) - 70
    if not ink.any() or ink.mean() > 0.45 or float(np.median(gray)) < 110:
        return 0.0
    kh = sorted(min(k[2] - k[0], k[3] - k[1]) for k in kern)[len(kern) // 2]
    ov = 0.75 * kh
    m = np.zeros_like(ink)
    for k in kern:
        m[max(0, int(k[1] - ov)):int(k[3] + ov) + 1, max(0, int(k[0] - ov)):int(k[2] + ov) + 1] = True
    return float((ink & m).sum()) / float(ink.sum())


RULE_SPAN = 0.5     # a gap between a block's lines holds a drawn rule (a balloon's outline, a divider, a frame or box line)
                      # when ONE connected stroke of ink runs inside the gap along this share of the lines beside it: a
                      # letter (also one the line finder missed in such a gap) is one line high, a balloon's outline crosses
                      # the gap only above and below the text
RULE_DOTS = 0.4       # … or the dots of a dotted outline cover this share of it (measured 2026-11-24 on test
                      # scans: a dotted divider 0.49, the gaps of plain balloons under 0.3, where the ink is letters)


def _find_cut(kern, gray, box=None):
    """A drawn rule between the lines of one block: kern = the line kernels' boxes, gray = a crop of the page around the
    block, both in the crop's pixels; box = the block's box in them (default: the whole crop). -> ("v", x) / ("h", y)
    (crop pixels) or None. A cut needs a gap no kernel crosses, lines on both sides and one ink stroke along RULE_SPAN of
    the gap beside the lines (see split_at_rules)."""
    import cv2
    h, w = gray.shape
    bx0, by0, bx1, by1 = box or (0, 0, w, h)
    paper = float(np.percentile(gray[int(by0):int(by1), int(bx0):int(bx1)], 90))
    ink = (gray < paper - 70).astype(np.uint8)
    _n, lab = cv2.connectedComponents(ink, connectivity=8)
    # a kernel is the middle of its letters: they reach about 0.75 of its height past it on each side (the line finder's
    # unclip), so that much of each gap is left out of the test
    kh = sorted(min(k[2] - k[0], k[3] - k[1]) for k in kern)[len(kern) // 2]
    over = 0.75 * kh

    area = np.bincount(lab.ravel())
    dot = max(4.0, 0.6 * kh * kh)   # a dot of a dotted outline

    def span(band, axis):
        """The share of the band's length (rows for axis 1, columns for axis 0) one stroke covers, or the dots of a
        dotted line together (each dot also covers its neighbour row / column: the gaps between dots)."""
        if not band.size:
            return 0.0
        best, dots = 0.0, np.zeros(band.shape[1 - axis], bool)
        for c in np.unique(band[band > 0]):
            on = (band == c).any(axis=axis)
            if area[c] <= dot:
                dots |= on | np.roll(on, 1) | np.roll(on, -1) | np.roll(on, 2) | np.roll(on, -2)
            else:
                best = max(best, float(on.mean()))
        # a dotted line wanders in and out of the gap: its dots count from RULE_DOTS on (in the gaps of plain balloons the
        # ink is letters, which are no dots)
        return max(best, float(dots.mean()) * RULE_SPAN / RULE_DOTS)

    def gaps(lo, hi, size):
        cover = np.zeros(size + 1, bool)
        for k in kern:
            cover[max(0, int(k[lo])):min(size, int(np.ceil(k[hi]))) + 1] = True
        out, start = [], None
        first, last = max(0, int(min(k[lo] for k in kern))), min(size, int(max(k[hi] for k in kern)))
        for i in range(first, last + 1):
            if not cover[i] and start is None:
                start = i
            elif cover[i] and start is not None:
                out.append((start, i))
                start = None
        return out

    best = None
    for axis, lo, hi, size in (("v", 0, 2, w), ("h", 1, 3, h)):
        for g0, g1 in gaps(lo, hi, size):
            a = [k for k in kern if k[hi] <= g0 + 1]
            b = [k for k in kern if k[lo] >= g1 - 1]
            if not a or not b or len(a) + len(b) < 3:
                continue
            i0, i1 = int(np.ceil(g0 + over)), int(g1 - over)
            if i1 <= i0:
                continue
            if axis == "v":
                y0 = int(max(0, min(k[1] for k in a + b) - over))
                y1 = int(min(h, max(k[3] for k in a + b) + over))
                share = span(lab[y0:y1, i0:i1], 1)
            else:
                x0 = int(max(0, min(k[0] for k in a + b) - over))
                x1 = int(min(w, max(k[2] for k in a + b) + over))
                share = span(lab[i0:i1, x0:x1], 0) if x1 - x0 > 4 else 0.0
            if share >= RULE_SPAN and (best is None or share > best[0]):
                best = (share, axis, (g0 + g1) / 2)
    return (best[1], best[2]) if best else None


def split_at_rules(im, texts, bubbles, reader, depth=2):
    """A piece never spans two balloons or a drawn frame line (the layout model found two joined balloons,
    the second speaker's and the first's, as one balloon with one text box: the speakers were mixed and one balloon was
    left empty). The line finder looks at each text block; where a gap between its lines that no line crosses holds a
    drawn rule (ink along RULE_INK of it: an outline, a divider, a box's border), the block is cut there into two
    blocks, and its balloon too when both parts lie in it. Blocks in a parent / child pair are left alone. -> texts."""
    import cv2
    arr = np.asarray(im.convert("RGB"))
    gray_page = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    H, W = gray_page.shape
    out = []
    todo = [(t, 0) for t in texts]
    while todo:
        t, d = todo.pop(0)
        x0, y0, x1, y1 = [int(round(v)) for v in t["bbox"]]
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
        if d >= depth or t["cls"] != "text" or t.get("found") or x1 - x0 < 40 or y1 - y0 < 24:
            out.append(t)
            continue
        try:
            lines = reader.find_lines(np.ascontiguousarray(arr[y0:y1, x0:x1, ::-1]))
        except Exception:
            lines = []
        kern = [tuple(float(v) for v in _aabb4(k)) for _b, k in lines]
        cut = None
        if len(kern) >= 3 and _seen(kern, gray_page[y0:y1, x0:x1]) >= RULE_SEEN:
            kh = sorted(min(k[2] - k[0], k[3] - k[1]) for k in kern)[len(kern) // 2]
            e = int(4 * kh) + 6
            ex0, ey0, ex1, ey1 = max(0, x0 - e), max(0, y0 - e), min(W, x1 + e), min(H, y1 + e)
            dx, dy = x0 - ex0, y0 - ey0
            cut = _find_cut([(k[0] + dx, k[1] + dy, k[2] + dx, k[3] + dy) for k in kern], gray_page[ey0:ey1, ex0:ex1],
                            (dx, dy, dx + x1 - x0, dy + y1 - y0))
            if cut is not None:
                cut = (cut[0], cut[1] - (dx if cut[0] == "v" else dy))
        if cut is None:
            out.append(t)
            continue
        axis, c = cut
        parts = []
        for side in (0, 1):
            if axis == "v":
                ks = [k for k in kern if (k[2] <= c) == (side == 0)]
            else:
                ks = [k for k in kern if (k[3] <= c) == (side == 0)]
            lh = sorted(min(k[2] - k[0], k[3] - k[1]) for k in ks)[len(ks) // 2]
            g = 0.5 * lh
            bb = [max(x0, x0 + min(k[0] for k in ks) - g), max(y0, y0 + min(k[1] for k in ks) - g),
                  min(x1, x0 + max(k[2] for k in ks) + g), min(y1, y0 + max(k[3] for k in ks) + g)]
            if axis == "v":
                bb = [max(bb[0], x0 + c) if side else bb[0], bb[1], min(bb[2], x0 + c) if not side else bb[2], bb[3]]
            else:
                bb = [bb[0], max(bb[1], y0 + c) if side else bb[1], bb[2], min(bb[3], y0 + c) if not side else bb[3]]
            n = dict(t, bbox=[float(v) for v in bb], split=True)
            if t.get("mask") is not None:
                mk = np.zeros((H, W), bool)
                ix0, iy0, ix1, iy1 = int(bb[0]), int(bb[1]), int(np.ceil(bb[2])), int(np.ceil(bb[3]))
                mk[iy0:iy1, ix0:ix1] = np.asarray(t["mask"], bool)[iy0:iy1, ix0:ix1]
                n["mask"] = mk
            parts.append(n)
        bi = t.get("bubble")
        if bi is not None and all(_inside(p["bbox"], bubbles[bi]["bbox"]) > 0.6 for p in parts):
            b = bubbles[bi]
            bm = np.asarray(b["mask"], bool).copy() if b.get("mask") is not None else None
            if bm is None:
                bm = np.zeros((H, W), bool)
                bx0, by0, bx1, by1 = [int(v) for v in b["bbox"]]
                bm[by0:by1, bx0:bx1] = True
            line = np.zeros((H, W), bool)
            if axis == "v":
                line[:, :int(round(x0 + c))] = True
            else:
                line[:int(round(y0 + c)), :] = True
            halves = []
            for m in (bm & line, bm & ~line):
                ys, xs = np.nonzero(m)
                halves.append((m, [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)] if len(xs) else b["bbox"]))
            b["mask"], b["bbox"] = halves[0]
            bubbles.append(dict(b, mask=halves[1][0], bbox=halves[1][1], split=True))
            parts[1]["bubble"] = len(bubbles) - 1
            for o in out + [x for x, _d in todo]:   # other text of that balloon on the far side of the rule
                if o.get("bubble") == bi:
                    oc = (o["bbox"][0] + o["bbox"][2]) / 2 - x0 if axis == "v" else (o["bbox"][1] + o["bbox"][3]) / 2 - y0
                    if oc > c:
                        o["bubble"] = len(bubbles) - 1
        for o in out + [x for x, _d in todo]:   # boxes inside the cut block: inside the part their middle lies in
            if o.get("parent") is t:
                oc = (o["bbox"][0] + o["bbox"][2]) / 2 - x0 if axis == "v" else (o["bbox"][1] + o["bbox"][3]) / 2 - y0
                o["parent"] = parts[1] if oc > c else parts[0]
        todo = [(p, d + 1) for p in parts] + todo
    return out


def _aabb4(pts):
    p = np.asarray(pts, np.float64)
    return p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()


DOUBT_SMALL = 20      # a page whose blocks' text lines (the line finder's box, lower quartile of the blocks' medians) are
                      # lower than this many px has small lettering (measured: the 1946 scan 13-19 on most pages, the
                      # modern comic and the webtoons 25 and more)


REPEAT_COVER = 0.7  # a block whose reading's letter pairs are this much in the readings of the blocks it overlaps …
REPEAT_MIN = 4        # … and that has at least this many letter pairs, reads text that other blocks already hold (two
                      # separate balloons with the same shout do not overlap: both stay)


def _pairs(s):
    """The multiset of neighbouring letter pairs of a reading (inside words; case and marks ignored)."""
    from collections import Counter
    out = Counter()
    for w in (s or "").upper().split():
        w = "".join(c for c in w if c.isalnum())
        out.update(w[i:i + 2] for i in range(len(w) - 1))
    return out


def _touch(a, b):
    """Do two boxes overlap?"""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def drop_repeats(texts, srcs):
    """Two blocks of a page never hold the same source words (a found block over a title and the caption
    under it read the caption a second time; a big box across a caption and two balloons read all three again).
    From the biggest box down: a block whose reading is mostly (REPEAT_COVER of its letter pairs) in the readings of the
    blocks its box overlaps is dropped; the smaller boxes that hold the text stay. -> (texts, srcs) without them."""
    from collections import Counter
    order = sorted(range(len(texts)), key=lambda i: -_area(texts[i]["bbox"]))
    alive = set(range(len(texts)))
    for i in order:
        mine = _pairs(srcs[i])
        n = sum(mine.values())
        if n < REPEAT_MIN:
            continue
        pool = Counter()   # only smaller boxes count: a balloon is never dropped for a big caption box over its top
        for j in alive:
            if j != i and _touch(texts[i]["bbox"], texts[j]["bbox"]) and _area(texts[j]["bbox"]) <= _area(texts[i]["bbox"]):
                pool.update(_pairs(srcs[j]))
        if pool and sum(min(c, pool[k]) for k, c in mine.items()) >= REPEAT_COVER * n:
            alive.discard(i)
    keep = [i for i in range(len(texts)) if i in alive]
    return [texts[i] for i in keep], [srcs[i] for i in keep]


def repeated_sources(lay, cover=REPEAT_COVER):
    """Check for a finished reading (the run's checks): pairs of pieces of one page whose source texts share most of
    their words (`cover` of the shorter one's letter pairs, and REPEAT_WORDS of its words: the letter pairs of a short
    line are almost all somewhere in a long caption). -> [(unit id, unit id, share)]."""
    us = [u for u in (lay or {}).get("units") or [] if (u.get("src") or "").strip()]
    pairs, words = [_pairs(u["src"]) for u in us], [_words(u["src"]) for u in us]   # (each piece's once: a page of many
    many, has = [sum(p.values()) for p in pairs], [set(w) for w in words]           # pieces has a lot of pairs of them)
    out = []
    for i in range(len(us)):
        for j in range(i + 1, len(us)):
            short, other = (i, j) if many[i] <= many[j] else (j, i)
            n = many[short]
            if n >= REPEAT_MIN:
                there, ws = pairs[other], words[short]
                share = sum(min(c, there.get(k, 0)) for k, c in pairs[short].items()) / n
                if share >= cover and (not ws or sum(w in has[other] for w in ws) >= REPEAT_WORDS * len(ws)):
                    out.append((us[i]["id"], us[j]["id"], round(share, 2)))
    return out


def _words(s):
    """The words of a reading, upper case, letters and digits only (empty words dropped)."""
    out = []
    for w in (s or "").upper().split():
        w = "".join(c for c in w if c.isalnum())
        if w:
            out.append(w)
    return out


REPEAT_WORDS = 0.5    # repeated_sources: a repeat also shares this share of the shorter reading's words
REPEAT_OWN = 0.5      # settle_repeats: a second reading is a copy when its OCR reading held less than this share of the
                      # words it shares with the other piece …
REPEAT_GAP = 0.5      # … and its box is this close to the other's (x the lower box's height)


def settle_repeats(lay, src):
    """Once the reading is final (after the translator model's second reading, before the erase): two pieces of a page
    that hold the same words (repeated_sources) where one is a copy. The copy is a piece whose second reading took its
    words from a neighbour (the model saw the crop's margin: a sound effect's box was read as the thought balloon next to
    it, so the thought was erased and lettered twice, over the art): the words it shares with the other piece were not in
    its own OCR reading (`src_ocr`, under REPEAT_OWN of them). Those words are cut from the start and the end of the
    copy's reading; a copy left without text is kept as drawn (low, keep_why "repeated"). A piece read once by the OCR
    is never a copy (two balloons may say the same). -> number of pieces changed."""
    blocks = {int(b["id"]): b for b in (lay or {}).get("blocks") or []}
    units = {u["id"]: u for u in (lay or {}).get("units") or []}
    sep = langs.source(src).joiner
    if sep != " ":   # (word by word: sources written with spaces; a Japanese second reading has no words to compare)
        return 0

    def own_share(u, shared):
        """The share of the shared words in the piece's own OCR reading (1.0 for a piece not read again)."""
        bl = [blocks.get(int(i)) or {} for i in u.get("blocks") or []]
        if not any("src_ocr" in b for b in bl):
            return 1.0
        mine = set(_words(" ".join(b.get("src_ocr", b.get("src") or "") for b in bl)))
        return sum(w in mine for w in shared) / max(1, len(shared))

    def near(a, b):
        """The two pieces' boxes touch (within REPEAT_GAP of the lower one's height): the second reading's crop held the
        other's lettering (a booklet's title read again far from the balloon that names it is no copy)."""
        ha = min(a["bbox"][3] - a["bbox"][1], b["bbox"][3] - b["bbox"][1])
        return _box_gap(a["bbox"], b["bbox"]) <= REPEAT_GAP * max(1.0, ha)

    def trim(u, theirs, sentence):
        return _trim_copied(u, theirs, blocks, sentence, src)

    n = 0
    for a, b, _share in repeated_sources(lay):
        ua, ub = units.get(a), units.get(b)
        if ua is None or ub is None:
            continue
        shared = sorted(set(_words(ua.get("src"))) & set(_words(ub.get("src"))))
        if not shared:
            continue
        sa, sb = own_share(ua, shared), own_share(ub, shared)
        if min(sa, sb) >= REPEAT_OWN or sa == sb or not near(ua, ub):
            continue
        copy, other = (ua, ub) if sa < sb else (ub, ua)
        n += trim(copy, set(_words(other.get("src"))), False)
    # a second reading that starts or ends with a whole sentence of a touching piece, not in its own OCR reading (the
    # second reading of a small balloon began with the last sentence of the balloon right above it)
    for u in units.values():
        if not any("src_ocr" in (blocks.get(int(i)) or {}) for i in u.get("blocks") or []) or u.get("keep_why"):
            continue
        for o in units.values():
            if o is not u and (o.get("src") or "").strip() and near(u, o) and trim(u, set(_words(o.get("src"))), True):
                n += 1
                break
    return n


def _trim_copied(copy, theirs, blocks, sentence, src=None):
    """settle_repeats: cut from the start and the end of piece `copy`'s reading the words that are in `theirs` (another
    piece's words) and not in its own OCR reading; `sentence` = only a whole sentence (the cut part ends in . ! ? at the
    start, the part before it does at the end) and never all of it. Its blocks' and its own "src" change; a piece left
    without text is kept as drawn (low, keep_why "repeated"). `src` = the project's source language, so a leftover short
    word is judged by that language's own (`Ja!` is a word in German, a speck in English). -> True when it changed."""
    ids = [int(i) for i in copy.get("blocks") or [] if int(i) in blocks]
    if not ids:
        return False
    ocr = set(_words(" ".join(blocks[i].get("src_ocr", blocks[i].get("src") or "") for i in ids)))

    def dup(tok):
        w = _words(tok)
        return bool(w) and all(x in theirs and x not in ocr for x in w)

    def stop(tok):
        return tok.rstrip("-—.…'\"”’)").endswith(("!", "?", ".")) or tok.endswith(("!", "?", ".", "--"))
    first, last = blocks[ids[0]], blocks[ids[-1]]
    head = (first.get("src") or "").split()
    k = 0
    while k < len(head) and dup(head[k]):
        k += 1
    if sentence:
        while k and not stop(head[k - 1]):
            k -= 1
        if k == len(head):
            k = 0
    head = head[k:]
    tail = head if last is first else (last.get("src") or "").split()
    j = len(tail)
    while j and dup(tail[j - 1]):
        j -= 1
    if sentence:
        while j < len(tail) and j and not stop(tail[j - 1]):
            j += 1
        if j == 0:
            j = len(tail)
    if k == 0 and j == len(tail):
        return False
    tail = tail[:j]
    if last is first:
        first["src"] = " ".join(tail)
    else:
        first["src"], last["src"] = " ".join(head), " ".join(tail)
    copy["src"] = " ".join(x for x in ((blocks[i].get("src") or "") for i in ids) if x).strip()
    if not copy["src"] or checks.junk_source(copy["src"], src):
        copy["low"], copy["keep_why"] = True, "repeated"
    return True


def _sound_key(text):
    """A reading's letters and digits in lower case, cut to their shortest repeating run ("bang bang!" -> "bang"): the
    same sound drawn twice may repeat its syllable a different number of times."""
    k = "".join(c for c in (text or "") if c.isalnum()).casefold()
    for n in range(1, len(k) // 2 + 1):
        if len(k) % n == 0 and k[:n] * (len(k) // n) == k:
            return k[:n]
    return k


SAME_SIZE = 0.5   # same_sounds: a piece is the page's sound drawn again only with letters at least this share of the
                  # sound's (a shout lettered bigger than the dialogue beside a drawn sound more than twice its size
                  # stays a line; the dialogue itself is held back by SOUND_BIG)


def _unit_letters(u, src):
    """A piece's letter size (px, _letter_px: its box shared by its letters), or None without a box or a reading."""
    b, t = u.get("bbox"), (u.get("src") or "").strip()
    if not t or not b or len(b) != 4 or b[2] <= b[0] or b[3] <= b[1]:
        return None
    return float(_letter_px(b, t, src))


def same_sounds(lay, src):
    """One sound, one kind on a page: a piece outside balloons found as text whose reading is the reading of a sound
    effect outside balloons on the same page (_sound_key) becomes a sound effect too (the same two-syllable sound drawn
    twice: the layout model boxed one as a sound effect, kept as drawn while 🔊 is off; the whole-page search found the
    other as text, erased and lettered it, so the page showed it both ways). Not a piece in a balloon (a balloon says what
    it says), one that reads like speech (checks.speech_like: such a sound effect turns into text before this, so the
    two agree), one read as speech from a sound effect (was_sfx), one kept on purpose (keep_why), a single letter, or a
    reading longer than one sound word (more than SOUND_LETTERS letters once its repeats are cut): a sign's name on a
    plate under the sign, kept as drawn, stays a line to letter, and so does a line that only shares a word with the
    sound.
    The reading alone cannot tell a short line from the sound it repeats ("RUN!" said under a drawn RUN, "No, no, no..."
    beside a drawn NO, ああ beside a drawn あ; checks.speech_like knows only some languages and cuts no single word), so
    the lettering decides too (_letter_px, measured as mark_units measures the page's dialogue): the piece's letters are
    drawn, not lettered — at least SOUND_BIG x the page's dialogue letters (with no balloon text, SOUND_WIDE of the
    page's width) — and about the sound's size (at least SAME_SIZE x the letters of a sound of that reading). A line
    like the dialogue, or a shout in letters much smaller than the drawn sound, stays a line, also on a page without
    balloon text. Called with the final marks, once the reading is final and before the erase. -> number of pieces
    changed."""
    units = (lay or {}).get("units") or []
    sounds = {}   # reading (_sound_key) -> the letter sizes of the page's sound effects outside balloons with it
    for u in units:
        if u.get("kind") == "sfx" and u.get("bubble") is None:
            key, size = _sound_key(u.get("src")), _unit_letters(u, src)
            if key:
                sounds.setdefault(key, []).extend([size] if size else [])
    body = sorted(_letter_px(b["bbox"], b["src"], src) for b in (lay or {}).get("blocks") or []
                  if b.get("bubble") is not None and b.get("bbox") and (b.get("src") or "").strip())
    body = body[len(body) // 2] if body else 0.0   # the page's dialogue letters (mark_units)
    n = 0
    for u in units:
        if u.get("kind") != "text" or u.get("bubble") is not None or u.get("was_sfx") or u.get("keep_why") \
                or u.get("columns"):
            continue
        t = u.get("src") or ""
        key = _sound_key(t)
        if sum(c.isalnum() for c in t) < 2 or len(key) > SOUND_LETTERS.get(src, 8) or checks.speech_like(t, src):
            continue
        size = _unit_letters(u, src) if key in sounds else None
        # no balloon text on the page: a drawn sound's floor is SOUND_WIDE of the page's width (as drawn_sound), not 0
        floor = SOUND_BIG * body if body else SOUND_WIDE * float((lay or {}).get("w") or 0)
        if size and size >= floor and any(size >= SAME_SIZE * s for s in sounds[key]):
            u["kind"] = "sfx"
            if u.pop("low_score", None) and not u.get("low_weak"):
                u["low"] = False   # a sound effect, not an unsure piece (as mark_units)
            n += 1
    return n


LEFT_SCORE = 0.9      # source_left: a line counts when it is read this surely …
LEFT_LETTERS = {"ko": 2, "en": 4, "ja": 2, "es": 3, "pt": 3, "de": 3, "ru": 2, "zh-hans": 2,
                "zh-hant": 2, "fr": 3, "id": 3, "it": 3, "pl": 3, "uk": 2,
                "vi": 3}   # … with at least this many letters of the source's own script


def source_left(picture, reader, src, keep_boxes=()):
    """What a page still holds in the source's script (the leftover check, transapp/leftover.py): the whole-page line
    finder of the source's reader (PaddleReader.page_lines) on `picture` (PIL: the page as it is before the new letters);
    every line read surely (LEFT_SCORE) with
    LEFT_LETTERS letters of the source's own script, outside the boxes of pieces kept on purpose (`keep_boxes`: sound
    effects while 🔊 is off, logos, pieces the user kept) -> [(x0, y0, x1, y1, text, score)]. Empty for a reader without
    a line finder (manga-ocr: Japanese sources). Cost: one page_lines pass."""
    if not hasattr(reader, "page_lines"):
        return []
    need = LEFT_LETTERS.get(src, 3)
    bgr = np.ascontiguousarray(np.asarray(picture.convert("RGB"))[:, :, ::-1])
    out = []
    for x0, y0, x1, y1, text, score in reader.page_lines(bgr):
        n = _own_letters(text, src)
        if score < LEFT_SCORE or n < need:
            continue
        if any(_inside((x0, y0, x1, y1), k) > 0.5 for k in keep_boxes):
            continue
        out.append((round(x0), round(y0), round(x1), round(y1), text, round(float(score), 3)))
    return out


OWN_OVERLAP = 0.5     # a line read in a block's crop is the block's own when this share of it lies in the block's box …
OWN_OTHER = 0.5       # … a line in the crop's margin that lies this much inside another text block is that block's …
OWN_SIZE = 1.5        # … and so is one of a clearly different letter size (a title's crop and the caption under it)


def own_lines(t, s, d, off, texts, bubbles, joiner=" "):
    """The reading of block `t` without the lines that belong to other text: (text, detail) as PaddleReader.read gives
    them (`d["kept"]` = [(line, score, turned box in crop pixels or None)]; `off` = the crop's (x, y) on the page). A line
    that lies mostly outside the block's box is dropped when it lies in another text block (not the block's own big box
    or inner box), is of a clearly different letter size than the block's own lines, or lies outside the block's balloon.
    Unchanged when nothing is dropped."""
    from . import paddle_ocr
    kept = (d or {}).get("kept") or []
    if len(kept) < 2:
        return s, d
    ox, oy = off
    tb = t["bbox"]
    rows = []
    for k in kept:
        if k[2] is None:
            return s, d
        b = paddle_ocr._aabb(k[2])
        b = (b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy)
        rows.append((k, b, _inside(b, tb) >= OWN_OVERLAP, paddle_ocr._height(k[2])))
    own_h = sorted(r[3] for r in rows if r[2]) or sorted(r[3] for r in rows)
    ref = own_h[len(own_h) // 2]
    near = [o for o in texts if o is not t and o.get("parent") is not t and t.get("parent") is not o]
    bub = bubbles[t["bubble"]]["bbox"] if t.get("bubble") is not None and t["bubble"] < len(bubbles) else None
    keep = []
    for k, b, inside, h in rows:
        if any(o.get("detached") and _inside(b, o["bbox"]) >= OWN_OTHER for o in near):
            continue   # a balloon of its own inside this block's box (detach_inner)
        mine = _inside(b, tb)
        if any(_area(o["bbox"]) < _area(tb) and _inside(b, o["bbox"]) >= max(OWN_OTHER, mine - 0.05) for o in near):
            continue   # as much inside another, smaller block (a caption box over the first lines of a balloon)
        if not inside:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if any(_inside(b, o["bbox"]) >= OWN_OTHER for o in near):
                continue
            if max(h, ref) > OWN_SIZE * max(1.0, min(h, ref)):
                continue
            if bub is not None and not (bub[0] <= cx <= bub[2] and bub[1] <= cy <= bub[3]):
                continue
        keep.append(k)
    if len(keep) == len(kept) or not keep:
        return s, d
    # a turned block's per-line measures travel beside `kept`: drop the ones whose line was dropped, or a measure is paired
    # with the wrong line ("turned" is the reader's list, in the same order as the lines it read)
    out = dict(d, kept=keep)
    turned = d.get("turned")
    if turned and len(turned) == len(kept):
        by_id = {id(k): t for k, t in zip(kept, turned)}
        out["turned"] = [by_id[id(k)] for k in keep]
    elif turned:
        out.pop("turned", None)   # lengths that do not match: the measures cannot be trusted, so they are not used
    return joiner.join(k[0] for k in keep).strip(), out


holds_text = checks.holds_text   # (also used by the server after the second reading: translate.apply_reread)


def settle_inner(texts, srcs, bubbles):
    """The boxes found inside a bigger box (their "parent"), once both are read -> (texts, srcs) without the doubles.
    A box in the same balloon as its big box, or outside balloons like it, is dropped when the big box's reading
    already holds its text. A box in another balloon than its big box stays as it is (a big box across a caption and
    two balloons swallowed the balloons' own boxes, so two speakers became one piece).
    A box without a balloon that lies in its big box's paper region (the region was found for the big box only) is in
    the same balloon: dropped when the big box's reading has its text (a caption's last sentence was read and lettered
    a second time inside the caption), else it becomes a block of that balloon like any other (a balloon's second line
    in a box of its own, while the big box was read as the first line only: the two lines were two pieces, and the
    second was lettered tiny beside the first)."""
    ok = []
    for t, s in zip(texts, srcs):
        par = t.get("parent")
        paper = (par is not None and t.get("bubble") is None and par.get("bubble") is not None
                 and par["bubble"] < len(bubbles) and bubbles[par["bubble"]].get("paper")
                 and _inside(t["bbox"], bubbles[par["bubble"]]["bbox"]) > 0.85)
        if par is not None and (par.get("bubble") == t.get("bubble") or paper):
            ps = srcs[next(i for i, x in enumerate(texts) if x is par)]
            # a short reading is compared with the start or the end of the big one, as its box lies
            if holds_text(ps, s, checks.held_where(t.get("bbox"), par.get("bbox"), bool(par.get("vertical")))):
                continue   # the big box's reading already has it
            if paper:
                t["bubble"], t["parent"] = par["bubble"], None
        ok.append((t, s))
    return [x[0] for x in ok], [x[1] for x in ok]


def mark_reread(texts, srcs, src):
    """A source whose marks the installed recogniser loses (langs.Source.reread): its blocks are marked doubtful, so
    reading stage 3 has the translator model read each again from its crop with the OCR's reading as a hint. "all"
    (Vietnamese tones: paddle-en read 41 % of them on our own bubble pages, the model 99 %): every block the OCR read (a
    text, or lines it measured). "caps" (Polish: in capitals paddle-latin kept 60 % of the marks, the model all): the
    blocks read in capitals (two or more letters, none lower case). The OCR still gave the lines' places, sizes and
    masks. A block doubtful for this reason alone gets "reread_only": its doubt says nothing about the reading itself,
    so mark_units' logo rule (a doubtful reading outside balloons hints at a drawn logo) leaves it out. -> number of
    blocks marked."""
    mode = langs.source(src).reread
    if mode not in ("all", "caps"):
        return 0
    n = 0
    for t, s in zip(texts, srcs):
        s = s or ""
        if mode == "all":
            hit = bool(s.strip() or t.get("lh"))
        else:
            letters = [c for c in s if c.isalpha()]
            hit = len(letters) >= 2 and not any(c.islower() for c in letters)
        if hit:
            if not t.get("doubt"):
                t["reread_only"] = True
            t["doubt"] = True
            n += 1
    return n


def detect(job, names):
    opts = job_options(job)
    src = opts["src"]
    mdir = models_dir()
    engine = ocr_mod.pick(src, opts.get("ocr") or "", mdir)
    pending = engine == "vlm"   # no local reading: every src stays empty, the server reads the blocks (CONTRACT §2.2)
    pages = pages_of(job, names)
    emit(stage="loading", what="layout + OCR models")
    layout = load_layout(mdir)
    reader = ocr_mod.load(engine, mdir)
    if hasattr(reader, "set_joiner"):   # the PROJECT source's joiner, not the engine's own language's
        reader.set_joiner(langs.source(src).joiner)
    look = lang_look.Look(src, engine, mdir)   # do the first pages speak the project's language? (asked for by the app)
    for n, page in enumerate(pages, 1):
        emit(stage="reading", page=n, of=len(pages), name=page)
        im = load_rgb(src_path(job, page))
        W, H = im.size
        faint = []
        items = layout_items(layout, im, faint=faint)
        panels = [it["bbox"] for it in items if it["cls"] == "panel"]
        bubbles = [it for it in items if it["cls"] == "bubble"]
        texts = [it for it in items if it["cls"] in ("text", "sfx")]
        # Bubbles: drop duplicates
        bubbles.sort(key=lambda b: -b["score"])
        keep = []
        for b in bubbles:
            if all(_iou(b["bbox"], k["bbox"]) < 0.6 for k in keep):
                keep.append(b)
        bubbles = keep
        # Text: a short line inside a bubble called "sfx" is dialogue (model card); drop doubles (text vs sfx, nested)
        for t in texts:
            t["bubble"] = None
            best = 0.0
            for bi, b in enumerate(bubbles):
                s = _inside(t["bbox"], b["bbox"])
                if s > 0.6 and s > best:
                    best, t["bubble"] = s, bi
            if t["cls"] == "sfx" and t["bubble"] is not None:
                t["cls"] = "text"
        texts.sort(key=lambda t: (t["cls"] != "text", -t["score"]))
        keep = []
        for t in texts:
            if any(_iou(t["bbox"], k["bbox"]) > 0.5 for k in keep):
                continue
            # a box inside a bigger one (a line in two columns of very different sizes; the big box was read
            # as its huge last word only and the inner column was dropped): kept for now, read too, and dropped after reading
            # only if the big box's reading already holds its text (see below); otherwise it joins the big box's piece
            par = next((k for k in keep if _inside(t["bbox"], k["bbox"]) > 0.85), None)
            if par is not None and t["cls"] != par["cls"]:
                continue
            t["parent"] = par
            keep.append(t)
        texts = _adopt_inner(keep)
        if engine.startswith("paddle-") and hasattr(reader, "page_lines"):
            texts += missed_texts(im, texts, bubbles, reader, src)
        if langs.source(src).paper_boxes:   # balloons / caption boxes the layout model missed: closed regions of paper
            for pb in paper_bubbles(np.asarray(im.convert("L")), texts):
                bubbles.append({"cls": "bubble", "score": 0.5, "bbox": pb["bbox"], "mask": pb["mask"], "paper": True})
                for t in pb["texts"]:
                    t["bubble"] = len(bubbles) - 1
                    t.pop("partial", None)   # in a balloon of its own (a small one the layout model missed): speech,
                                             # not a sheet read in part (the art next to the balloon was the "unread" ink)
            # a line the whole-page search found inside such a region is that balloon's (a balloon's one-word last line
            # with "!" was taken for a sound effect outside balloons and kept, so the balloon's sentence lost its end)
            paper = [i for i, b in enumerate(bubbles) if b.get("paper")]
            for t in texts:
                if t.get("found") and t.get("bubble") is None and paper:
                    i = max(paper, key=lambda i: _inside(t["bbox"], bubbles[i]["bbox"]))
                    if _inside(t["bbox"], bubbles[i]["bbox"]) > 0.6:
                        t["bubble"], t["cls"] = i, "text"
                        t.pop("partial", None)
        if faint:
            faint_balloons(np.asarray(im), texts, bubbles, faint, panels)
        if not langs.source(src).vertical_text:
            texts = detach_inner(np.asarray(im.convert("L")), texts, bubbles)
        if engine.startswith("paddle-") and hasattr(reader, "find_lines"):
            texts = split_at_rules(im, texts, bubbles, reader)
        for t in texts:
            t["vertical"] = block_vertical(t["bbox"], src)
        # a block that is a whole balloon of short columns: one block per column (only where the ink is sure), and the
        # safety net for a near miss (`column_gap` -> doubt below)
        texts = split_columns(im, texts, src, engine, reader)
        # OCR (crops with a small margin)
        crops = []
        for t in texts:
            x0, y0, x1, y1 = t["bbox"]
            m = 0.06 * max(x1 - x0, y1 - y0) + 2
            crops.append(im.crop((int(max(0, x0 - m)), int(max(0, y0 - m)), int(min(W, x1 + m)), int(min(H, y1 + m)))))
        bl_info = [{"kind": t["cls"], "bbox": t["bbox"], "vertical": t["vertical"]} for t in texts]
        det = None
        if crops and engine.startswith("paddle-") and hasattr(reader, "read"):
            # a line-finding reader knows how sure it is: a doubtful block (weak scores, stacked lines read as one, lines
            # missed, one or two stray letters) is marked "doubt" and read again by the translator model, which sees the
            # crop and this reading (a 670-px scan of hand lettering: "THLKBENK" for "I'LL KEEP THIS PUNK FROM--")
            import cv2

            from . import paddle_ocr
            det = reader.read(crops, detail=True, blocks=bl_info)   # a vertical Chinese block is turned and read as a line
            srcs = []
            for ti, (t, (s, d)) in enumerate(zip(texts, det)):
                x0, y0, x1, y1 = t["bbox"]
                m = 0.06 * max(x1 - x0, y1 - y0) + 2
                ox, oy = int(max(0, x0 - m)), int(max(0, y0 - m))
                # lines read in the crop's margin that belong to another text (a title's crop took the
                # caption under it, so the caption was read and lettered twice and the title's erase reached into it)
                s, d = own_lines(t, s, d, (ox, oy), texts, bubbles, reader.joiner)
                srcs.append(s)
                t["doubt"] = bool(paddle_ocr.doubtful(d, t["bbox"][2] - t["bbox"][0], t["bbox"][3] - t["bbox"][1], src)
                                  or checks.junk_source(s, src) or t.get("weak") or t.get("column_gap"))
                # a turned block's lines are measured across its reading direction (the box's short side): its height as the
                # caller holds it is the whole column, which would make the letter size the length of the column
                hs = sorted(_line_heights(d, paddle_ocr))
                if hs:
                    t["lh"], t["lh_max"] = hs[len(hs) // 2], hs[-1]
                if t.get("found") and t.get("bubble") is None and _mixed_lines(d):
                    t["partial"], t["cls"] = True, "text"
                # the lines that were read reach past the layout model's box or its mask (a first letter left standing
                # after the erase: "ㅈ I'M BEOMI"): the block grows to its lines, so all of the lettering is erased
                polys = [np.asarray(k[2], np.float32) + np.float32([ox, oy]) for k in (d or {}).get("kept") or [] if k[2] is not None]
                lb = [paddle_ocr._aabb(p) for p in polys]
                if lb and len("".join(s.split())) >= 2:
                    lb = [(max(0, int(b[0])), max(0, int(b[1])), min(W, int(b[2] + 1)), min(H, int(b[3] + 1))) for b in lb]
                    if t.get("mask") is not None:
                        mk = np.array(t["mask"], dtype=np.uint8)   # a copy: the model's masks are views of one array
                        # each line's own turned box (a tilted line's upright box would take the art around it)
                        cv2.fillPoly(mk, [np.round(p).astype(np.int32) for p in polys], 1)
                        t["mask"] = mk > 0
                    # the box itself grows only for a real miss (more than a quarter of a line's height on one side): the
                    # line boxes are a little bigger than the letters, and the letter size is measured from the box
                    lh = _box_line_height(d, lb, paddle_ocr)
                    u = [min(b[0] for b in lb), min(b[1] for b in lb), max(b[2] for b in lb), max(b[3] for b in lb)]
                    if max(x0 - u[0], y0 - u[1], u[2] - x1, u[3] - y1) > 0.25 * lh:
                        t["bbox"] = [float(min(x0, u[0])), float(min(y0, u[1])), float(max(x1, u[2])), float(max(y1, u[3]))]
        else:
            srcs = list(reader(crops, bl_info)) if crops else []
        said = look.page(page, texts, crops, det, None if langs.source(src).paper_boxes else
                         lambda: [t for b in paper_bubbles(np.asarray(im.convert("L")), texts) for t in b["texts"]])
        if said:
            emit(lang=said)
        if not pending:
            texts, srcs = settle_inner(texts, srcs, bubbles)
            texts, srcs = drop_repeats(texts, srcs)
            give_back(texts, bubbles)
        for t in texts:   # the big box itself dropped (a box in a box in a box) or in another balloon: a piece of its own
            par = t.get("parent")
            if par is not None and (not any(x is par for x in texts) or par["bubble"] != t["bubble"]):
                t["parent"] = None
        # small lettering (on a 1946 scan with lines about 14 px high the recogniser garbled a third of the
        # balloons, many of them with good scores, so they were never read again): every block of such a page is doubtful
        hs = sorted(t["lh"] for t in texts if t.get("lh"))
        if not pending and hs and hs[len(hs) // 4] < DOUBT_SMALL:   # (lower quartile: shouts and stray big reads aside)
            for t, s in zip(texts, srcs):
                if (s or "").strip() or t.get("lh"):
                    t["doubt"] = True
        if not pending:
            mark_reread(texts, srcs, src)
        # a big box around a whole multi-column text block (narration): the OCR reads one line at a time, so its reading of the
        # big box is invented text while the inner boxes hold the real lines -> the big box is
        # still erased, but its own reading is not used when it is long (>= 15 letters) or an inner box holds a long line (>= 12)
        if not pending:
            for i, t in enumerate(texts):
                kids = [srcs[j] for j, x in enumerate(texts) if x.get("parent") is t]
                if kids and (sum(c not in PUNCT for c in srcs[i]) >= 15 or any(sum(c not in PUNCT for c in k) >= 12 for k in kids)):
                    srcs[i] = ""
                    t["doubt"] = False   # left empty on purpose: nothing to read again
        split_joined(texts, bubbles, np.asarray(im), [block_size({"bbox": t["bbox"], "src": s}, t.get("lh"), src) for t, s in zip(texts, srcs)])
        grow_paper(texts, bubbles, H, W)
        # Masks: glyph mask per text block (label image, 0 = none), bubble masks (label image)
        tlab = np.zeros((H, W), np.uint16)
        blab = np.zeros((H, W), np.uint8)
        for bi, b in enumerate(bubbles[:250]):
            if b["mask"] is not None:
                blab[(b["mask"]) & (blab == 0)] = bi + 1
            else:
                x0, y0, x1, y1 = map(int, b["bbox"])
                blab[y0:y1, x0:x1][blab[y0:y1, x0:x1] == 0] = bi + 1
        blocks = []
        for ti, (t, s) in enumerate(zip(texts, srcs)):
            mk = t["mask"]
            x0, y0, x1, y1 = map(int, t["bbox"])
            if mk is None or mk[y0:y1, x0:x1].sum() < 4:
                mk = np.zeros((H, W), bool)
                mk[y0:y1, x0:x1] = True
            tlab[mk & (tlab == 0)] = ti + 1
            blocks.append({"id": ti + 1, "kind": t["cls"], "bbox": [round(v, 1) for v in t["bbox"]],
                           "score": round(t["score"], 3), "bubble": t["bubble"], "vertical": bool(t["vertical"]),
                           "src": "" if pending else s})
            if t.get("doubt") and not pending:
                blocks[-1]["doubt"] = True
            if t.get("found"):       # from the whole-page text search, not the layout model
                blocks[-1]["found"] = True
                if t.get("weak"):
                    blocks[-1]["weak"] = True
                if t.get("partial"):   # part of a text region read only in part: kept as drawn (build_units)
                    blocks[-1]["partial"] = True
            if t.get("parent") is not None:   # the id of the big box it sits in
                blocks[-1]["inside"] = next(i for i, x in enumerate(texts) if x is t["parent"]) + 1
            if t.get("angle") is not None:    # tilted lettering (degrees, + = falling to the right): for the lettering
                blocks[-1]["angle"] = t["angle"]
        # a "balloon" that is really a drawn, outlined sound effect (is_sfx_shape): its text is a sound effect
        # outside balloons, so it stays as drawn while 🔊 is off
        im_np = np.asarray(im)
        for bi, b in enumerate(bubbles[:250]):
            mine = [x for x in blocks if x["bubble"] == bi]
            if mine and is_sfx_shape(im_np, blab == bi + 1, b["bbox"], [x["bbox"] for x in mine], "".join(x["src"] for x in mine)):
                for x in mine:
                    x["bubble"], x["kind"] = None, "sfx"
        sizes = {b["id"]: block_size(b, t.get("lh"), src) for b, t in zip(blocks, texts)}
        unmix_paper(im_np, blocks, bubbles, sizes)
        units = build_units(blocks, bubbles, panels, W, H, src, opts.get("rtl") if isinstance(opts.get("rtl"), bool) else None,
                            sure_reader=engine.startswith("paddle-"), strip=opts.get("strip") is True)
        mark_units(im_np, units, blocks, blab, sizes, {b["id"]: t.get("lh_max") or sizes[b["id"]] for b, t in zip(blocks, texts)},
                   panels, src, reread_only={b["id"] for b, t in zip(blocks, texts) if t.get("reread_only")})
        ground.mark(im_np, units, tlab, blab)   # 🖼 plain ground / drawn art under each piece off a balloon (art_text)
        lay = {
            "page": page, "w": W, "h": H, "src": src, "ocr": engine, "ocr_pending": pending,
            "panels": [[round(v, 1) for v in p] for p in panels],
            "bubbles": [{"bbox": [round(v, 1) for v in b["bbox"]], "score": round(b["score"], 3),
                         **({"paper": True} if b.get("paper") else {}), **{k: b[k] for k in ("pair", "chain") if k in b}} for b in bubbles],
            "blocks": blocks, "units": units}
        lay, blab, tlab, _n, _wrong = drawn_shape.look(lay, im_np, blab, tlab, page)   # a face with words on it, taken for a balloon
        lay, blab, _n, _wrong = see_through.look(lay, im_np, blab, tlab, page)   # a balloon the drawing shines through, taken for the whole panel
        lay, blab, tlab, _n, _wrong = bare_shape.look(lay, im_np, blab, tlab, page)   # a balloon without an outline, straight on the picture
        os.makedirs(os.path.join(job, "masks"), exist_ok=True)
        save_picture(Image.fromarray(tlab.astype(np.int32), mode="I"), os.path.join(job, "masks", page + "_text.png"))
        save_picture(Image.fromarray(blab), os.path.join(job, "masks", page + "_bubbles.png"))
        write_json(os.path.join(job, "layout", page + ".json"), lay)
    emit(done="detect", pages=len(pages))


def grow_paper(texts, bubbles, H, W):
    """A paper region (a caption box found by paper_region) holds all of its blocks' boxes, sideways: the region grows
    from the paper between the letters, so a drop cap or a first word in another colour at its edge stayed outside it,
    and the erase and the lettering, which keep to the region, left the first word standing in front of the new line. Only
    inside the region's own height (the box's top and bottom often lie on the caption's frame). Changes `bubbles`."""
    for t in texts:
        bi = t.get("bubble")
        if bi is None or bi >= len(bubbles) or not bubbles[bi].get("paper") or bubbles[bi].get("mask") is None:
            continue
        b = bubbles[bi]
        bb = b["bbox"]
        x0, x1 = int(round(t["bbox"][0])), int(round(t["bbox"][2]))
        y0, y1 = int(round(max(t["bbox"][1], bb[1]))), int(round(min(t["bbox"][3], bb[3])))
        if y1 <= y0 or (x0 >= bb[0] and x1 <= bb[2]):
            continue
        m = np.asarray(b["mask"], bool).copy()
        m[max(0, y0):min(H, y1), max(0, x0):min(W, x1)] = True
        b["mask"] = m
        b["bbox"] = [float(min(bb[0], x0)), float(bb[1]), float(max(bb[2], x1)), float(bb[3])]


MIX_SIZE = 1.5        # blocks in one paper region whose letter sizes differ this much are separate pieces (the levels of a title)
LOGO_SIZE = 3.0       # a piece outside balloons with letters this many times the page's usual size …
LOGO_WORDS = 2        # … of at most this many words …
LOGO_LETTERS = 10     # … and letters, drawn in colour, light on dark or outlined, is a logo (a longer drawn title or a
                      # slogan is a line to translate: the reader wants to know what it says)
BOX_FILL = 0.85       # a balloon that fills this share of its box …
BOX_SIDE = 0.7        # … and runs along three of its sides for this share of their length …
BOX_SIDE_MIN = 0.35   # … and along the fourth for this much is a rectangular box (a caption), not a speech balloon


def block_size(b, lh, src):
    """A block's letter size (px): the reader's median line height when known, else the box shared by its letters
    (_letter_px), else the box's short side."""
    if lh:
        return float(lh)
    if (b.get("src") or "").strip():
        try:
            return float(_letter_px(b["bbox"], b["src"], src))
        except (ZeroDivisionError, ValueError):
            pass
    x0, y0, x1, y1 = b["bbox"]
    return float(min(x1 - x0, y1 - y0))


def unmix_paper(arr, blocks, bubbles, sizes):
    """Blocks of clearly different letter size or colour in one paper region (detect.paper_bubbles: a blackboard with a
    title, its series line and its issuer: four title lines became one run-on piece and the levels
    were lost) are pieces of their own, each lettered in its own box. Real balloons (the layout model's) stay one piece:
    one speaker; so does a paper region one of whose boxes lies inside another (two lines of one balloon)."""
    by = {}
    for b in blocks:
        if b["bubble"] is not None and b["bubble"] < len(bubbles) and bubbles[b["bubble"]].get("paper"):
            by.setdefault(b["bubble"], []).append(b)
    for bl in by.values():
        if len(bl) < 2:
            continue
        # a box inside another one of the region is no level of a title: a balloon's second line in a box of its own,
        # while the big box spans both lines and was read as the first only (settle_inner made it a block of the
        # balloon; the big box's letter size, taken from its two-line height, came out double, so the two lines were
        # split into two pieces outside the balloon again and lettered over each other)
        if any(a is not c and _inside(a["bbox"], c["bbox"]) > 0.85 for a in bl for c in bl):
            continue
        sz = [sizes.get(b["id"]) or 1.0 for b in bl]
        mixed = max(sz) > MIX_SIZE * max(1.0, min(sz))
        if not mixed:
            inks = [ink_colour(arr, b["bbox"]) for b in bl]
            inks = [c for c in inks if c is not None]
            mixed = len(inks) >= 2 and max(np.abs(a - c).sum() for a in inks for c in inks) > MISS_TONE
        if mixed:
            for b in bl:
                b["bubble"] = None


def decorated(arr, box):
    """Is the lettering in a box drawn rather than typed: light on a dark ground, in colour, or light letters with a dark
    outline? (A plain dark caption on light paper is not.)"""
    H, W = arr.shape[:2]
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(np.ceil(box[2]))), min(H, int(np.ceil(box[3])))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return False
    sub = arr[y0:y1, x0:x1].reshape(-1, 3).astype(np.int32)
    q = sub >> 5
    key = (q[:, 0] << 6) | (q[:, 1] << 3) | q[:, 2]
    vals, cnt = np.unique(key, return_counts=True)
    bg = np.median(sub[key == vals[cnt.argmax()]], axis=0)
    if bg.mean() < 110:
        return True
    ink = sub[np.abs(sub - bg).sum(axis=1) > 100]
    if len(ink) < 20:
        return False
    sat = (ink.max(axis=1) - ink.min(axis=1)) > 80
    light = ink.mean(axis=1) > 170
    return bool(sat.mean() > 0.3 or light.mean() > 0.25)


SOUND_BIG = 1.5       # a drawn sound word (drawn_sound): its letters are at least this many times the page's dialogue
                      # letters (measured on six webtoon projects: the missed sound words 2.0 - 2.2; the median one-word
                      # sign, label or interface word 1.15, but a quarter of them over 1.6: size alone decides nothing) …
SOUND_WIDE = 0.07     # … on a page without balloon text: this share of the page's width (dialogue letters: 0.024 - 0.061
                      # of the width for 9 in 10 balloon blocks; the missed sound words 0.10 - 0.11) …
SOUND_LETTERS = {"ko": 4, "ja": 6, "en": 8, "es": 9, "pt": 9, "de": 10, "ru": 8, "zh-hans": 4,
                 "zh-hant": 4, "fr": 9, "id": 8, "it": 9, "pl": 10, "uk": 8,
                 "vi": 6}   # … it is one word of at most this many letters, with no mark at all …
HOLLOW_DARK = 110     # … drawn hollow (hollow_letters): outlines darker than this grey level …
HOLLOW_FILL = 0.6     # … that close in letter bodies of at least this many times the outlines' own area (the missed
                      # sound words 0.82 - 1.02; of 153 other text pieces outside balloons three in four under 0.21 and
                      # 5 at 0.6 or more: solid letters close in only their counters) …
HOLLOW_STROKE = 0.12  # … and are thin: at most this share of the letter size wide (the missed sound words 0.04; a
                      # figure's hair or a sign's board in the box is no outline) …
HOLLOW_INK = 0.35     # … and a small part of the box (the missed sound words 0.09 - 0.10; white letters on a black
                      # panel, 0.55, are "bodies" closed in by the ground itself) …
HOLLOW_BOX = 0.45     # … (bodies over more than this share of the box: the outline of a balloon or a frame around small
                      # text, 0.56 and more; the missed sound words 0.07 - 0.11) …
HOLLOW_PARTS = 5      # … with at most this many closed bodies per letter read (a hollow Hangul syllable has one per
                      # jamo: the missed sound words 2 - 3.5; more: the reading holds only part of the lettering, as two
                      # syllables read of a hollow thought of three lines: 7.5)


def hollow_letters(gray, box):
    """Hollow (outlined) lettering in a box of the page (`gray` = the page as uint8 HxW): dark outlines that close in the
    letters' bodies, through which the ground shows (the hand-drawn sound words of many webtoons; a typed line's solid
    letters close in only their counters). -> (area of the closed bodies / area of the outlines, number of bodies of
    letter-part size (at least a quarter as long as the longest), the outlines' width in px, share of the box the bodies
    cover, share of the box that is dark); all 0 without dark strokes. A body = a piece of not-dark pixels (4-connected)
    that does not reach the box's edge."""
    import cv2
    H, W = gray.shape
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(np.ceil(box[2]))), min(H, int(np.ceil(box[3])))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return 0.0, 0, 0.0, 0.0, 0.0
    ink = gray[y0:y1, x0:x1] < HOLLOW_DARK
    n_ink = int(ink.sum())
    dark = n_ink / float(ink.size)
    if n_ink < 20 or n_ink == ink.size:
        return 0.0, 0, 0.0, 0.0, dark
    dist = cv2.distanceTransform(ink.astype(np.uint8), cv2.DIST_L2, 3)
    stroke = 2.0 * float(np.percentile(dist[ink], 90))
    # the ground: all that is not ink and reaches the box's edge (a rim of 2 px joins it into one piece)
    pad = np.pad((~ink).astype(np.uint8), 2, constant_values=1)
    n, lab, st, _c = cv2.connectedComponentsWithStats(pad, connectivity=4)
    ground = int(lab[0, 0])
    ids = [i for i in range(1, n) if i != ground]
    if not ids:
        return 0.0, 0, stroke, 0.0, dark
    area = st[ids, cv2.CC_STAT_AREA].astype(np.float64)
    side = np.maximum(st[ids, cv2.CC_STAT_WIDTH], st[ids, cv2.CC_STAT_HEIGHT])
    parts = int((side >= 0.25 * side.max()).sum())
    return float(area.sum()) / n_ink, parts, stroke, float(area.sum()) / float(ink.size), dark


def drawn_sound(gray, box, text, src, body=0.0, said=()):
    """Is a piece outside balloons a drawn sound word, whatever class it was found with (three footstep sounds of two
    different syllables, drawn hollow and tilted beside a figure, twice as big as the dialogue: the layout model missed
    them, the whole-page search found them, and sound_word knows a Korean sound only by its repeated syllable, so
    they were erased and lettered in a plain font with 🔊 off)? All of:
    - the reading is one word of the source's own letters (ja: kana), at most SOUND_LETTERS of them, with no mark at all
      (a shout or a thought drawn the same way ends in "!", "?", "…" or "~" or has several words: a line to translate)
      and not a word the page's balloons use too (`said`: their words, bare and in lower case; a name or a "STOP"
      shouted in hollow letters is a word), or a Korean sound of repeated syllables (sound_word);
    - its letters (_letter_px: the box shared by the letters read) are SOUND_BIG x the page's dialogue letters (`body`,
      px; 0 = no balloon text on the page: SOUND_WIDE of the page's width);
    - the lettering is hollow (hollow_letters: thin dark outlines on a lighter ground, HOLLOW_FILL, HOLLOW_STROKE,
      HOLLOW_INK; not a balloon's or frame's outline, HOLLOW_BOX): a sign's, a label's or an interface word's letters are
      solid; and the reading accounts for the lettering there (HOLLOW_PARTS).
    Hollow letters whose outline is light on a dark ground, and sound words drawn solid, are not seen by this rule: they
    stay what the layout model or sound_word made them."""
    words = (text or "").split()
    t = "".join(words)
    c = checks.counts(t)
    if src == "ja":   # kana only (ゴゴゴ, ばたん, ドーン): a word with kanji is a word
        n = c["kana"] + t.count("ー")
        low = 2
    else:
        n = _own_letters(text, src)
        low = 2 if src in ("en", "es", "pt", "de", "fr", "id", "it", "pl") else 1   # (vi: a one-letter syllable is a word)
    word = len(words) == 1 and n == len(t) and low <= n <= SOUND_LETTERS.get(src, 6) and t.casefold() not in said
    if not (word or (src == "ko" and n and sound_word(text, src))):
        return False
    size = _letter_px(box, t, src)
    if size < (SOUND_BIG * body if body else SOUND_WIDE * gray.shape[1]):
        return False
    fill, parts, stroke, cover, dark = hollow_letters(gray, box)
    return (fill >= HOLLOW_FILL and dark <= HOLLOW_INK and cover <= HOLLOW_BOX and stroke <= max(3.0, HOLLOW_STROKE * size)
            and parts <= HOLLOW_PARTS * n)


def is_box_shape(mask, bbox):
    """A rectangular box without a tail (a caption box), not a speech balloon: the region fills BOX_FILL of its box and
    runs along its four sides: three for BOX_SIDE of their length, the fourth at least BOX_SIDE_MIN (a decorated initial
    may cut into one side). A round balloon touches its box's sides in one point each; a tail pushes the box away from
    one side (measured 2026-11-24: 1946 narration boxes 0.42-0.99 per side, chat bubbles with a tail 0.07-0.11 on one
    side, round balloons under 0.7 on at least two sides)."""
    H, W = mask.shape
    x0, y0, x1, y1 = max(0, int(bbox[0])), max(0, int(bbox[1])), min(W, int(np.ceil(bbox[2]))), min(H, int(np.ceil(bbox[3])))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return False
    sub = mask[y0:y1, x0:x1]
    if sub.mean() < BOX_FILL:
        return False
    sides = sorted((float(sub[:3].any(axis=0).mean()), float(sub[-3:].any(axis=0).mean()),
                    float(sub[:, :3].any(axis=1).mean()), float(sub[:, -3:].any(axis=1).mean())), reverse=True)
    return sides[2] >= BOX_SIDE and sides[3] >= BOX_SIDE_MIN


def _at_edge(box, panels, W, H):
    """Does a box lie against a panel's side or the page's edge (within 2 % of the page width)? Narration boxes are set
    there; chat bubbles on a drawn phone are just as rectangular but sit inside the picture."""
    tol = 0.02 * W
    frames = list(panels or []) + [[0, 0, W, H]]
    for p in frames:
        inside = box[0] >= p[0] - tol and box[1] >= p[1] - tol and box[2] <= p[2] + tol and box[3] <= p[3] + tol
        if inside and min(abs(box[0] - p[0]), abs(box[1] - p[1]), abs(p[2] - box[2]), abs(p[3] - box[3])) <= tol:
            return True
    return False


def mark_units(arr, units, blocks, blab, sizes, biggest=None, panels=None, src=None, reread_only=()):
    """Marks after the pieces are built. "caption": the piece's balloon is a rectangular box (is_box_shape) set against a
    panel's side or the page's edge (_at_edge: 15 of 16 yellow narration boxes were sent as speech). A drawn sound
    word found as text (`src` = the source language; drawn_sound: one big hollow word without marks) becomes kind
    "sfx": kept as drawn while 🔊 is off, translated as a sound effect when it is on. A logo
    or drawn title (series and story logos were erased and set again as a plain line, destroying the art): a
    piece outside balloons whose letters are LOGO_SIZE x the page's usual size (the other blocks' lower quartile), of at
    most LOGO_WORDS words and LOGO_LETTERS letters and decorated(), starts as "keep as drawn" (low, keep_why "logo");
    the user can still switch it to translate. A longer drawn title or slogan is translated like any line."""
    bid = {b["id"]: b for b in blocks}
    H, W = arr.shape[:2]
    for u in units:
        if u.get("bubble") is not None and blab is not None:
            if is_box_shape(blab == u["bubble"] + 1, u["bbox"]) and _at_edge(u["bbox"], panels, W, H):
                u["caption"] = True
    if src:
        # the page's dialogue letters: the median over its balloon blocks, measured like the piece itself (_letter_px:
        # from box and reading, the same for a block of the layout model and one of the whole-page search)
        body = sorted(_letter_px(b["bbox"], b["src"], src) for b in blocks
                      if b.get("bubble") is not None and b.get("bbox") and (b.get("src") or "").strip())
        body = body[len(body) // 2] if body else 0.0
        said = {"".join(c for c in w if c not in PUNCT).casefold() for b in blocks if b.get("bubble") is not None
                for w in (b.get("src") or "").split()} - {""}
        gray = None
        for u in units:
            # (before the logo rule: a sound word three times the dialogue size is no logo. A piece read only in part
            # stays what it is; a weak find stays unsure until the second reading confirms its lettering)
            if u.get("bubble") is not None or u.get("kind") != "text" or u.get("columns") or u.get("keep_why") \
                    or not (u.get("src") or "").strip():
                continue
            if gray is None:
                gray = np.asarray(Image.fromarray(np.ascontiguousarray(arr[:, :, :3])).convert("L"))
            if drawn_sound(gray, u["bbox"], u["src"], src, body, said):
                u["kind"] = "sfx"
                if u.pop("low_score", None) and not u.get("low_weak"):
                    u["low"] = False   # a sound effect, not an unsure piece (as build_units for the model's own)
    for u in units:
        if u.get("bubble") is not None or u.get("kind") != "text" or u.get("columns") or u.get("keep_why") \
                or any(bid.get(i, {}).get("weak") for i in u["blocks"]):   # a weak find is unsure anyway
            continue
        others = sorted(sizes[i] for i in sizes if i not in u["blocks"] and bid.get(i) and bid[i]["kind"] == "text")
        if not others:
            continue
        mine = max((biggest or sizes).get(i) or 0.0 for i in u["blocks"])   # (a logo's big letters, not stray small reads)
        # a drawn logo is often not read at all (the recogniser finds small stray words in it: a doubtful reading): such
        # a short box has letters of at least a third of its short side. A block doubtful only because its source has
        # every block (or every block in capitals) read again (`reread_only`, mark_reread) is no such hint
        b = u["bbox"]
        if any(bid.get(i, {}).get("doubt") and i not in reread_only for i in u["blocks"]):
            mine = max(mine, min(b[2] - b[0], b[3] - b[1]) / 3.0)
        body = others[len(others) // 4]   # (lower quartile: a line box over two stacked lines reads too tall)
        words, letters = len((u.get("src") or "").split()), checks.letters(u.get("src"))
        if mine >= LOGO_SIZE * body and words <= LOGO_WORDS and letters <= LOGO_LETTERS and decorated(arr, u["bbox"]):
            u["low"] = True
            u["keep_why"] = "logo"


LOW_SCORE = 0.35      # a piece the layout model scores lower is unsure: off balloons (build_units), in one the finder saw no words in (qwen_merge)
SURE_LETTERS = 6      # a line finder + reader that read at least this many letters / digits: the piece is lettering …
SURE_HANGUL = 3       # … in Korean this many Hangul syllables (a syllable is a whole written word-part: "내간식은" = 4)
SURE_HAN = 3          # … in Chinese this many Han characters (a character is a whole word: 三天後 = "three days later")


def sure_lettering(text, src):
    """Is a reading of a sure reader long enough to prove lettering? Korean: SURE_HANGUL Hangul syllables; Chinese (either
    script): SURE_HAN Han characters — a short caption such as 三天後 ("three days later") is 3 characters and a whole
    sentence, while the same 3 Latin letters prove nothing; other languages: SURE_LETTERS letters / digits."""
    if src == "ko":
        return sum(0xAC00 <= ord(c) <= 0xD7A3 for c in text or "") >= SURE_HANGUL
    if langs.target(src).script == "han":
        return sum(0x3400 <= ord(c) <= 0x9FFF for c in text or "") >= SURE_HAN
    return sum(c.isalnum() for c in text or "") >= SURE_LETTERS


def build_units(blocks, bubbles, panels, W, H, src, rtl=None, sure_reader=False, strip=False, whole=(), cuts=()):
    """Units = what gets one translation: a bubble with its text blocks, or one text block outside bubbles (with the boxes
    read inside it), numbered in the source language's reading order. `bubbles` = dicts with "bbox". `sure_reader` = the
    OCR engine finds text lines before it reads them (the PaddleOCR engines), so a real reading is proof of lettering:
    such a piece is not "unsure" whatever the layout model's score (it scores western lettering on artwork low). `whole`,
    `cuts`: see _merge_columns."""
    S = langs.source(src)
    sep = _join_sep(src)
    units = []
    by_bubble = {}
    for b in blocks:
        if b["bubble"] is not None:
            by_bubble.setdefault(b["bubble"], []).append(b)
        elif not b.get("inside"):
            units.append({"blocks": [b["id"]], "bubble": None, "kind": b["kind"], "bbox": b["bbox"]})
    for b in blocks:   # a box read inside a bigger one outside balloons: part of the big box's piece, in reading order
        if b["bubble"] is None and b.get("inside"):
            u = next((x for x in units if b["inside"] in x["blocks"]), None)
            if u is None:
                units.append({"blocks": [b["id"]], "bubble": None, "kind": b["kind"], "bbox": b["bbox"]})
                continue
            u["blocks"].append(b["id"])
            bl = [x for x in blocks if x["id"] in u["blocks"]]
            vert = all(x["vertical"] for x in bl) or any(x["vertical"] for x in bl if x["id"] == b["inside"])
            bl.sort(key=lambda x: _block_order_key(dict(x, vertical=vert)))
            u["blocks"] = [x["id"] for x in bl]
            u["bbox"] = [min(x["bbox"][0] for x in bl), min(x["bbox"][1] for x in bl), max(x["bbox"][2] for x in bl), max(x["bbox"][3] for x in bl)]
    if S.merge_columns:
        units = _merge_columns(units, {b["id"]: b for b in blocks}, panels, src, whole, cuts)
    for bi, bl in by_bubble.items():
        bl[:] = _bubble_order(bl, src)
        units.append({"blocks": [b["id"] for b in bl], "bubble": bi, "kind": "text",
                      "bbox": [round(v, 1) for v in bubbles[bi]["bbox"]]})
    units = _reading_order(units, panels, H, W, src, rtl, strip)
    bid = {b["id"]: b for b in blocks}
    for ui, u in enumerate(units, 1):
        u["id"] = ui
        u["src"] = sep.join(x for x in (bid[i]["src"] for i in u["blocks"]) if x)
        u["vertical"] = all(bid[i]["vertical"] for i in u["blocks"])
        # a lone mark outside balloons that says nothing (checks.stray_marks: two motion lines beside a head were read
        # as "=" and became a sound-effect line in the lines list) is a bit of drawing: its reading is dropped, here and
        # in its blocks, and nothing is read again there, so the piece is no line (not listed, not sent to the
        # translator) and starts as "keep original" like a drawn mark nothing was read in. Marks that speak ("…", "!?",
        # "♥") stay pieces, in a balloon or not
        stray = u["bubble"] is None and checks.stray_marks(u["src"])
        if stray:
            u["src"] = ""
            for i in u["blocks"]:
                bid[i]["src"] = ""
                bid[i].pop("doubt", None)
        # a phrase in asterisks outside balloons (starred: *knock*) is a sound effect, whatever the layout model called its
        # box: kept as drawn while 🔊 is off (a real English webtoon project: 21 of 29 such pieces were found as "text",
        # erased and translated with 🔊 off)
        if u["bubble"] is None and u["kind"] != "sfx" and starred(u["src"]):
            u["kind"] = "sfx"
        # unsure: outside a bubble and barely above the threshold (a clock face, a pattern): starts as "keep original"
        u["low"] = u["bubble"] is None and max(bid[i]["score"] for i in u["blocks"]) < LOW_SCORE
        if u["low"] and sure_reader and sure_lettering(u["src"], src):
            u["low"] = False
        # the layout model's own sound-effect box (it has its own threshold, THRESH["sfx"]) read as a sound word is a
        # sound effect, not an unsure piece: with 🔊 on it is erased and lettered like the others (a creak at score 0.32
        # was translated, but never erased: the erase, which comes first, took it for an unsure piece to keep)
        if u["low"] and u["kind"] == "sfx" and (sound_word(u["src"], src) or starred(u["src"])):
            u["low"] = False
        if u["low"]:   # unsure for the layout model's score alone: a second reading that finds a real line may lift it
            u["low_score"] = True
        if stray or checks.junk_source(u["src"], src):   # one or two stray Latin letters (a speck, a bit of drawing), a
            u["low"] = True                           # stray mark: no lettering
            if stray:
                u.pop("low_score", None)   # (nothing is read there: no second reading can lift it)
        if any(bid[i].get("weak") for i in u["blocks"]):   # a weak find of the whole-page search: unsure until the
            u["low"] = u["low_weak"] = True                # translator model's second reading sees lettering there
        if any(bid[i].get("partial") for i in u["blocks"]):
            # a text region read only in part (missed_texts): kept whole as drawn, not erased or lettered in fragments;
            # keep_why "partial" lets the page say "not read" (the user can still switch it to translate)
            u["low"], u["keep_why"] = True, "partial"
            u.pop("low_weak", None)
    return units
