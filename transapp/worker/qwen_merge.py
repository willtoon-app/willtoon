# SPDX-License-Identifier: AGPL-3.0-only
"""The text finder's merge (Qwen-first, overlap 0.3): the finder's pieces become the page's blocks, and an app block stays
only where no piece overlaps it by more than QF of the smaller box. A dropped block's glyph pixels go to the nearest of the
pieces on it; a piece's box fills the text mask where nothing was. The units are rebuilt with the reader's own rules
(detect.build_units + mark_units); a unit made of the same blocks as one of the app's stays as the app wrote it (its marks
come from the reader's later passes), only its number follows the new reading order.

This is the merge measured in the experiments (det/layout_build.py's Qwen-first path, as the experiments' fc_merge.py runs it), kept in
one module so a change of its rules lands in one place. Rules on top (a and b: MERGEFIX 12-07; with no hit the output is
unchanged):
  a  a find no balloon holds > 0.6 of, whose replaced app blocks all sit in ONE balloon and which has >= A_MIN_SHARE of its box
     in it, takes that balloon (kind text, lettered); its box fill is clipped to that balloon's own pixels.
  b  vertical pieces outside balloons (not sfx) stacked in one column, one of them replacing an app block outside balloons, join
     into one block: box = the replaced app blocks + the pieces that replace one, reading = the pieces top to bottom (the
     source's joiner), mask = the replaced blocks' glyph pixels (no box fill while there are any).
  c  a caption's columns are one line: finds beside each other that each hold a part of one caption's reading, and a find
     beside a caption that holds the caption's whole reading (its box one column wide), become one block over all of its
     columns; without it the caption stood on the page twice, or in two halves (caption_groups).
  d  a find the finder put beside its letters goes back to its caption: a caption's short last column came with a box round
     the panel's number next to it, so the number was erased and the column's words lettered over it (strays).
  net  no text is erased that no line covers: a piece's box grows over the letters it took over from a dropped app block
     (the finder's box is often one column of a caption wide, its text the whole caption: all columns were erased, and
     the second reading, which looks at the box, read the one column) (grown).

merge_page(lay, finds, im_np, blab, tlab, opts) -> (layout, text label image, pieces added)
  lay    the page's layout from the reader (detect), as written in layout/<page>.json
  finds  [{"box": [x0, y0, x1, y1] page px, "text": str, "kind": str, "score": float}]
  im_np  the page picture (H x W x 3 uint8); blab the balloon label image or None; tlab the text label image or None
  opts   the project's options (job_options)"""
import difflib
import unicodedata

import numpy as np

QF = 0.3
A_MIN_SHARE = 0.3    # rule a: the least share of the find's box inside the balloon it takes from the app blocks it replaces
B_XOV = 0.7          # rule b: x overlap of two stacked pieces, of the narrower width
B_GAP = (-0.2, 0.5)  # rule b: the vertical gap between them, in narrower widths
C_HELD = 0.5         # rule c: two readings are of one text when the longer one holds this share of the shorter one, in runs
                     # of two or more letters (measured: one caption 0.54 to 1.0, two texts side by side 0 to 0.33)
C_LETTERS = 6        # rule c: ... and the shorter one has at least this many letters (for a find beside the caption)
C_FULL = 0.7         # rule c: finds with fewer letters than this share of the caption's reading have not read all of it
OPEN = 0.15          # rule c, net: this share of a caption's glyph pixels outside the finds' boxes = columns no box covers
WIDER = 1.4          # rule c, net: a piece this much wider than the finder's widest box of it holds several columns: a whole
                     # caption, never one column of the caption beside it (detect._merge_columns' own ratio of two columns)
BOXY = 0.6           # net: a glyph mask that fills this share of its own extent is a box round the letters, not the letters
NEAR = 10            # net: a glyph pixel at most this far (px) outside a box is covered by it: the second reading's close-up
                     # shows as much round the box (translate.PIECE_CROP_MARGIN), and an outlined letter's mask is that wide


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def overlaps(bx, b):
    """The merge's own replace test (QF of the smaller box)."""
    return inter(bx, b) > QF * min(area(b), area(bx))


def balloon_of_replaced(bx, blocks, bubbles):
    """Rule a -> balloon index or None."""
    from . import detect
    rep = [b for b in blocks if overlaps(bx, b["bbox"])]
    bs = {b.get("bubble") for b in rep}
    if not rep or len(bs) != 1 or None in bs:
        return None
    bi = bs.pop()
    if bi >= len(bubbles) or detect._inside(bx, bubbles[bi]["bbox"]) < A_MIN_SHARE:
        return None
    return bi


def stacked_groups(added, blocks):
    """Rule b -> lists of added-block dicts (top to bottom), each of 2+ pieces."""
    app_out = [b for b in blocks if b.get("bubble") is None]
    cand = sorted([a for a in added if a["bubble"] is None and a["vertical"] and a["kind"] != "sfx"], key=lambda a: a["bbox"][1])
    used, groups = set(), []
    for a in cand:
        if a["id"] in used:
            continue
        g = [a]
        for c in cand:
            if c["id"] in used or c in g:
                continue
            last, nb = g[-1]["bbox"], c["bbox"]
            w = min(last[2] - last[0], nb[2] - nb[0])
            xo = max(0.0, min(last[2], nb[2]) - max(last[0], nb[0]))
            gap = nb[1] - last[3]
            if w > 0 and xo >= B_XOV * w and B_GAP[0] * w <= gap <= B_GAP[1] * w:
                g.append(c)
        if len(g) > 1 and any(overlaps(x["bbox"], b["bbox"]) for x in g for b in app_out):
            used |= {x["id"] for x in g}
            groups.append(g)
    return groups


def letters_of(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").lower() if c.isalnum())


def runs(a, b):
    """The runs of two or more letters the readings `a` and `b` share, in order."""
    return [m for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size >= 2]


def held(a, b):
    """The share of the shorter reading that the longer one holds (runs)."""
    a, b = sorted((letters_of(a), letters_of(b)), key=len)
    return sum(m.size for m in runs(a, b)) / len(a) if a else 0.0


def beside(a, b):
    """Columns of one caption: level over more than half of the shorter one's height, and less than the narrower one's width
    apart (or overlapping)."""
    return min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * min(a[3] - a[1], b[3] - b[1]) \
        and max(a[0] - b[2], b[0] - a[2]) < min(a[2] - a[0], b[2] - b[0])


def around(boxes):
    return [round(float(v), 1) for v in (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                                         max(b[3] for b in boxes))]


def outside(boxes, ys, xs):
    """Which of the pixels no box covers (NEAR)."""
    out = np.ones(len(xs), bool)
    for x0, y0, x1, y1 in boxes:
        out &= (xs < x0 - NEAR) | (xs >= x1 + NEAR) | (ys < y0 - NEAR) | (ys >= y1 + NEAR)
    return out


def strays(added, blocks, tlab):
    """Rule d -> [(the find, the piece it belongs to, True: at its end)], for vertical text off balloons. The find's letters (two
    or more) are exactly the end or the start of a caption's reading; the finds on that caption read it, but without them;
    its box lies off the caption (QF), nearer than its own shorter side, on a place where the app read no text."""
    off = [f for f in added if f["bubble"] is None and f["kind"] != "sfx"]
    out = []
    for f in off:
        t, x = letters_of(f["src"]), f["bbox"]
        x0, y0, x1, y1 = (int(max(0, v)) for v in x)
        if len(t) < 2 or (tlab[y0:y1, x0:x1] > 0).any() or any(overlaps(x, b["bbox"]) for b in blocks):
            continue
        for b in blocks:
            said, y = letters_of(b.get("src")), b["bbox"]
            if b.get("bubble") is not None or b.get("kind") == "sfx" or len(said) < len(t) + C_LETTERS \
                    or max(y[0] - x[2], x[0] - y[2], y[1] - x[3], x[1] - y[3]) >= min(x[2] - x[0], x[3] - x[1]):
                continue
            on = sorted((g for g in off if g is not f and overlaps(g["bbox"], y)), key=lambda g: -(g["bbox"][0] + g["bbox"][2]))
            last = said.endswith(t)
            if not on or not (last or said.startswith(t)):
                continue
            p = on[-1] if last else on[0]   # (right to left)
            has = letters_of(p["src"])
            if held("".join(g["src"] for g in on), said) >= C_HELD and not (has.endswith(t) if last else has.startswith(t)) \
                    and not any(q is p and e == last for _, q, e in out):   # (given twice: once is enough)
                out.append((f, p, last))
                break
    return out


def caption_groups(added, blocks, tlab):
    """Rule c -> [(finds in reading order, the app blocks they replace, the reading)], for vertical text off balloons.
    The finder's box can be one column of a caption wide while its text is the whole caption, or it gives a caption in two
    boxes. So a find belongs to a caption it does not overlap (QF) when it lies beside it and their readings are one text,
    and the finds on the caption have not read all of it (two captions with the same words stay two); finds on one caption
    are one when together they read it once and leave columns of it uncovered."""
    def n(xs):
        return sum(len(letters_of(x.get("src"))) for x in xs)
    caps = [b for b in blocks if b.get("bubble") is None and b.get("kind") != "sfx" and letters_of(b.get("src"))]
    groups = [([f], [b for b in caps if overlaps(f["bbox"], b["bbox"])]) for f in added
              if f["bubble"] is None and f["kind"] != "sfx"]
    joined = []

    def parts_of(b):
        on = [g for g in groups if any(x is b for x in g[1])]
        own = [g for g in on if max(held(f["src"], b["src"]) for f in g[0]) >= C_HELD]
        if sum(n(g[0]) for g in on) < C_FULL * n([b]):
            for g in groups:
                if any(g is x for x in on) or (g[1] and (n(g[0]) * C_FULL < n(g[1]) or n(g[0]) < C_FULL * n(g[1] + [b]))):
                    continue   # (a find that reads only its own caption: too few letters for both, however alike their words are)
                words = " ".join(f["src"] for f in g[0])
                if min(n(g[0]), n([b])) >= C_LETTERS and held(words, b["src"]) >= C_HELD \
                        and beside(around([x["bbox"] for x in g[0] + g[1]]), b["bbox"]):
                    return own + [g]
        if len(on) > 1:
            fs = sorted((f for g in on for f in g[0]), key=lambda f: -(f["bbox"][0] + f["bbox"][2]))
            bx = [f["bbox"] for f in fs]
            level = min(v[3] for v in bx) - max(v[1] for v in bx) > 0.5 * min(v[3] - v[1] for v in bx)
            if level and n(fs) * C_FULL <= n([b]) and held("".join(f["src"] for f in fs), b["src"]) >= C_HELD:
                ys, xs = np.nonzero(tlab == b["id"])
                if len(xs) and outside(bx, ys, xs).mean() >= OPEN:
                    return on
        return None
    todo = list(caps)
    while todo:
        b = todo.pop(0)
        part = parts_of(b)
        if not part:
            continue
        new = ([f for g in part for f in g[0]], [])
        for x in [x for g in part for x in g[1]] + [b]:
            if not any(x is y for y in new[1]):
                new[1].append(x)
        groups[:] = [g for g in groups if not any(g is x for x in part)] + [new]
        joined[:] = [g for g in joined if not any(g is x for x in part)] + [new]
        todo = list(caps)   # (the group reaches further now: a caption the reader has in one block a column)
    out = []
    for fs, bs in joined:
        bs.sort(key=lambda b: -(b["bbox"][0] + b["bbox"][2]))   # right to left
        said = "".join(letters_of(b["src"]) for b in bs)

        def place(f):
            m = runs(letters_of(f["src"]), said)
            return sum((r.b + r.size / 2) * r.size for r in m) / sum(r.size for r in m)
        if all(held(f["src"], said) >= C_HELD for f in fs):
            fs.sort(key=place)   # where the caption's own reading has them
        else:
            fs.sort(key=lambda f: -(f["bbox"][0] + f["bbox"][2]))
        out.append((fs, bs, [x["src"] for x in (fs if n(fs) >= C_FULL * n(bs) else bs)]))
    return out


def grown(box, ys, xs, short, sfx, others):
    """The net -> the box of a piece over the letters it took over (pixels ys, xs), or `box` itself when it covers them:
    when OPEN of the pixels, or most of a letter, lies outside it. `others` = the other pieces' boxes (a pixel in one of them is
    that piece's to cover). A mask that is a box round the letters, and a sound effect's (its outline's glow and specks are
    in it), says nothing about where letters stand: there the box grows only when the finder's reading is `short` (it has
    not read all the app read there)."""
    import cv2
    out = outside([box], ys, xs)
    if not out.any():
        return box
    free = np.ones(len(xs), bool)
    for x0, y0, x1, y1 in others:
        free &= (xs < x0) | (xs >= x1) | (ys < y0) | (ys >= y1)
    out &= free
    oy, ox = ys.min(), xs.min()
    m = np.zeros((ys.max() - oy + 1, xs.max() - ox + 1), np.uint8)
    m[ys - oy, xs - ox] = 1
    if (sfx or m.mean() >= BOXY) and not short:
        return box
    if out.mean() >= OPEN:
        take = free
    else:
        k, lab = cv2.connectedComponents(m, connectivity=8)
        of = lab[ys - oy, xs - ox]
        size = np.bincount(of, minlength=k)
        whole = (np.bincount(of[out], minlength=k) >= 0.5 * size) & (size >= 0.25 * np.median(size[1:]))   # (no specks)
        whole[0] = False
        take = whole[of]
    if not take.any():
        return box
    return around([box, [xs[take].min(), ys[take].min(), xs[take].max() + 1, ys[take].max() + 1]])


def rebuild(lay, blocks, im_np, blab, opts, whole=()):
    """The units of a page from its blocks, by the reader's own rules (letter sizes from block_size). `whole` = the blocks that
    are a caption of several columns."""
    from . import detect
    src = lay["src"]
    W, H = lay["w"], lay["h"]
    bubbles = [{"bbox": b["bbox"]} for b in lay["bubbles"]]
    rtl = opts.get("rtl") if isinstance(opts.get("rtl"), bool) else None
    units = detect.build_units(blocks, bubbles, lay["panels"], W, H, src, rtl,
                               sure_reader=str(lay.get("ocr") or "").startswith("paddle-"), strip=opts.get("strip") is True,
                               whole=whole)
    sizes = {b["id"]: detect.block_size(b, None, src) for b in blocks}
    detect.mark_units(im_np, units, blocks, blab, sizes, sizes, lay["panels"], src)
    return units


def merge_page(lay, finds, im_np, blab, tlab_in, opts, tag="finder"):
    from . import detect
    from .. import langs
    src = lay["src"]
    blocks = [dict(b) for b in lay["blocks"]]
    nxt = max([b["id"] for b in blocks] or [0]) + 1
    added, split_of, pieces = [], {}, []
    abal = {}   # rule a: added block id -> the balloon it took (its box fill stays inside that balloon)
    for f in finds:
        bx = f["box"]
        if not (f.get("text") or "").strip():
            continue
        bub, best = None, 0.0
        for bi, bb in enumerate(lay["bubbles"]):
            s = detect._inside(bx, bb["bbox"])
            if s > 0.6 and s > best:
                best, bub = s, bi
        if bub is None:
            bub = balloon_of_replaced(bx, blocks, lay["bubbles"])
            if bub is not None:
                abal[nxt] = bub
        kind = "sfx" if (f.get("kind") == "sfx" and bub is None) else "text"
        added.append({"id": nxt, "kind": kind, "bbox": [round(v, 1) for v in bx],
                      "score": round(f.get("score", 1.0), 3), "bubble": bub,
                      "vertical": detect.block_vertical(bx, src), "src": f["text"].strip(), "found": True,
                      "extra": tag})
        pieces.append((bx, nxt))
        nxt += 1
    nofill = set()
    joiner = detect._join_sep(src)
    H, W = lay["h"], lay["w"]
    tlab = np.zeros((H, W), np.int32)
    if tlab_in is not None:
        tlab[:] = np.asarray(tlab_in).astype(np.int64)
    tall = langs.source(src).vertical_text
    for f, p, last in (strays(added, blocks, tlab) if tall else ()):   # rule d
        p["src"] = joiner.join([p["src"], f["src"]] if last else [f["src"], p["src"]])
        added[:] = [a for a in added if a is not f]
        pieces[:] = [(bx, pid) for bx, pid in pieces if pid != f["id"]]
    for g in stacked_groups(added, blocks):   # rule b
        j = g[0]
        reps = [b for b in blocks if b.get("bubble") is None and any(overlaps(x["bbox"], b["bbox"]) for x in g)]
        boxes_in = [b["bbox"] for b in reps] + [x["bbox"] for x in g if any(overlaps(x["bbox"], b["bbox"]) for b in reps)]
        j["bbox"] = [round(min(b[0] for b in boxes_in), 1), round(min(b[1] for b in boxes_in), 1),
                     round(max(b[2] for b in boxes_in), 1), round(max(b[3] for b in boxes_in), 1)]
        j["src"] = joiner.join(x["src"] for x in g)
        j["vertical"] = detect.block_vertical(j["bbox"], src)
        j["joined"] = len(g)
        gone = {x["id"] for x in g[1:]}
        added[:] = [a for a in added if a["id"] not in gone]
        pieces[:] = [(bx, j["id"] if pid in gone else pid) for bx, pid in pieces]
        nofill.add(j["id"])
    own = {a["id"]: [a["bbox"]] for a in added}   # the finder's own boxes of each piece (rule c: of all its parts)
    taken = {}   # rule c: app block id -> the caption's piece
    for fs, bs, words in (caption_groups(added, blocks, tlab) if tall else ()):
        j = fs[0]
        gone = {f["id"] for f in fs[1:]}
        own[j["id"]] = [f["bbox"] for f in fs]
        j["bbox"] = around(own[j["id"]] + [b["bbox"] for b in bs])
        j["src"] = joiner.join(words)
        j["vertical"] = detect.block_vertical(j["bbox"], src)
        if gone:
            j["joined"] = len(fs)
            if gone & nofill:
                nofill.add(j["id"])
        added[:] = [a for a in added if a["id"] not in gone]
        pieces[:] = [(bx, j["id"] if pid in gone else pid) for bx, pid in pieces]
        taken.update({b["id"]: j["id"] for b in bs})
    for b in list(blocks):
        ab = area(b["bbox"])
        ov = [taken[b["id"]]] if b["id"] in taken else []
        ov = list(dict.fromkeys(ov + [pid for bx, pid in pieces if inter(bx, b["bbox"]) > QF * min(ab, area(bx))]))
        if ov:
            blocks.remove(b)
            split_of[b["id"]] = ov
    # a dropped block's glyph pixels go to the nearest of the pieces on it, and the piece's box covers them (the net)
    got = {}
    read = {b["id"]: len(letters_of(b.get("src"))) for b in lay["blocks"]}
    for bid, pids in split_of.items():
        ys, xs = np.nonzero(tlab == bid)
        if len(ys):
            d = []
            for pid in pids:
                d.append(np.min([np.hypot(np.maximum(0, np.maximum(x0 - xs, xs - x1)), np.maximum(0, np.maximum(y0 - ys, ys - y1)))
                                 for x0, y0, x1, y1 in own[pid]], axis=0))
            to = np.asarray(pids)[np.argmin(np.stack(d), axis=0)]
            tlab[ys, xs] = to
            for pid in pids:
                got.setdefault(pid, []).append((ys[to == pid], xs[to == pid], [read[bid] / len(pids)]))
    blocks += added
    for a in added:
        if a["bubble"] is not None or a["id"] not in got:
            continue   # (a balloon's line has the balloon for its box)
        ys, xs, n = (np.concatenate(v) for v in zip(*got[a["id"]]))
        if not len(xs):
            continue
        short = len(letters_of(a["src"])) < C_FULL * n.sum()
        box = grown(a["bbox"], ys, xs, short, a["kind"] == "sfx", [b["bbox"] for b in blocks if b is not a])
        if box is not a["bbox"]:
            a["bbox"] = box
            a["vertical"] = detect.block_vertical(box, src)
    ren = {b["id"]: i + 1 for i, b in enumerate(blocks)} if split_of else {b["id"]: b["id"] for b in blocks}
    whole = {ren[a["id"]] for a in added if a["bbox"][2] - a["bbox"][0] > WIDER * max(bx[2] - bx[0] for bx in own[a["id"]])}
    pre_box = [(b["id"], bx) for b in added for bx in own[b["id"]]]
    for b in blocks:
        b["id"] = ren[b["id"]]
        if b.get("inside") is not None:
            b["inside"] = ren.get(b["inside"])
            if b["inside"] is None:
                b.pop("inside")
    units = rebuild(lay, blocks, im_np, blab, opts, whole)
    idmap = {b["id"]: ren.get(b["id"]) for b in lay["blocks"]}
    olds = {}
    for u in lay["units"]:
        ids = [idmap.get(i) for i in u["blocks"]]
        if None not in ids:
            olds[tuple(ids)] = dict(u, blocks=ids)
    new_units = [u for u in units if tuple(u["blocks"]) not in olds]   # (🖼 only these get a ground mark below)
    units = [dict(olds[tuple(u["blocks"])], id=u["id"]) if tuple(u["blocks"]) in olds else u for u in units]
    for pid, bb in pre_box:
        if pid in nofill and (tlab == pid).any():
            continue   # rule b: the joined caption keeps the app's glyph mask of the block(s) it replaced
        x0, y0, x1, y1 = (int(max(0, bb[0])), int(max(0, bb[1])), int(min(W, bb[2])), int(min(H, bb[3])))
        reg = tlab[y0:y1, x0:x1]
        if pid in abal:   # rule a: fill only the balloon's own pixels (bubble label bi + 1; without a mask, its box)
            bi = abal[pid]
            if blab is not None:
                inb = np.asarray(blab)[y0:y1, x0:x1] == bi + 1
            else:
                bb2 = lay["bubbles"][bi]["bbox"]
                yy, xx = np.mgrid[y0:y1, x0:x1]
                inb = (xx >= bb2[0]) & (xx < bb2[2]) & (yy >= bb2[1]) & (yy < bb2[3])
            reg[(reg == 0) & inb] = pid
            continue
        reg[reg == 0] = pid
    if split_of:
        lut = np.zeros(int(max(tlab.max(), max(ren))) + 1, np.int32)
        for o, n in ren.items():
            lut[o] = n
        tlab = lut[tlab]
    # 🖼 the ground under each NEW piece off a balloon (art_text); a carried-over piece keeps the reader's mark as it was
    # (none on a layout read before the mark existed, or where there was too little ground: it is translated)
    from . import ground
    ground.mark(im_np, new_units, tlab, blab)
    return dict(lay, blocks=blocks, units=units), tlab, len(added)
