# SPDX-License-Identifier: AGPL-3.0-only
"""Vertical Japanese and Chinese lettering (tategaki): columns right to left, each read top to bottom, fitted into a free
area.

fit(...) / draw(...) as docs/CONTRACT.md 4.2. Layout (all in the area's pixels):
  * a cell is size x size; cells follow each other down a column every `adv` = size + ~4 %; columns are `pitch` = 1.2 x size
    apart; the block of n columns is centred on the area's centroid column;
  * a column may use the vertical run of the area that is free across its whole width (the run through the area's middle
    row, else the longest); a round bubble gives shorter outer columns;
  * tops: level first (every column starts at the same height: the lowest of the columns' own tops); when that does not
    fit, the common top line is raised step by step and a column whose own top is lower starts at its own top (the tops
    follow the bubble's shape only where the bubble forces it); the block is then moved down to sit midway in its slack;
  * columns are balanced: the longest column is made as short as the column count allows (no lone last character);
  * chunks (cjk_break) flow down a column and continue in the next column to the LEFT; a chunk is never broken;
  * sizes from max_size down (step 2 above 40 px, 1 below); at each size, level tops for n = 1, 2, ... then raised tops;
    the first layout that holds every chunk wins;
  * spill (phases): a chunk taller than its column gets a column of its own and reaches past the bottom.
Glyphs are drawn one per cell with raqm's vertical layout (direction "ttb": the font's vertical forms for ー〜…「」、。 etc.);
a glyph whose vertical form the font lacks is rotated (line-like marks, brackets) or moved to the upper right (、。，．) here.
Chinese text goes the same way (cjk_break chunks it one character at a time); its ， 。 ！ ？ and 、 sit in the cell as the
font draws them, and —— (the Chinese dash) is treated as the line-like mark it is.
ASCII: a 1-2 digit run or a "!?"-type pair (also full-width ！？ pairs) is one upright cell side by side (tate-chu-yoko);
any other ASCII is converted to full-width and stacked upright. `align` is ignored: columns are always top-aligned
("left" = narration = top-aligned too).
"""
import functools
import math
import re

import numpy as np

from . import cjk_break, fonts

PITCH = 1.2          # column pitch / size
SPACING = 0.04       # extra advance down a column / size
EM_ASCENT = 0.88     # ideographic em box top above the baseline (Noto CJK, IPAex), / size

LINE_LIKE = set("ー―—–‐-－〜～…‥＝~=—")         # vertical form = taller than wide (—— of a Chinese line too)
BRACKETS = set("（）「」『』【】〔〕〈〉《》［］｛｝＜＞〘〙〖〗：；()[]{}<>:;"
               "“”‘’")                             # vertical form = wider than tall (the curly quotes of both scripts)
PUNCT_UR = set("、。，．")                        # vertical form = in the upper right of the cell
TCY_BANG = set("!?！？")


# ---------------------------------------------------------------- text -> cells
def _fullwidth(c):
    o = ord(c)
    return chr(o + 0xFEE0) if 0x21 <= o <= 0x7E else c


SIDE = "\x01"   # a cell holding a Latin word set sideways (rotated 90 degrees clockwise, as Japanese books do) …
SIDE_REST = "\x02"   # … and the empty cells it reaches over
SIDE_EM = 0.6   # cells a sideways Latin letter takes (its width in em, about)
_FW_HALF = {c: c - 0xFEE0 for c in (*range(0xFF10, 0xFF1A), *range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B))}
_KANJI_DIGITS = str.maketrans("0123456789", "〇一二三四五六七八九")
_YEAR = re.compile(r"(?<![0-9,.])[0-9]{3,4}(?![0-9]|[,.][0-9])")


def side_len(run):
    """How many cells a Latin word set sideways takes."""
    return max(1, math.ceil(len(run) * SIDE_EM))


def vtext(text):
    """Text for columns: full-width Latin letters and digits made half-width (so a word is one run,
    set sideways by `cells`), a 3-4 digit number (a year) in kanji numerals, ASCII / curly double quotes as 「」 (『』
    inside a line that already has 「」)."""
    t = str(text or "").translate(_FW_HALF)
    t = _YEAR.sub(lambda m: m.group(0).translate(_KANJI_DIGITS), t)
    o, c = ("『", "』") if "「" in t else ("「", "」")
    t = re.sub(r"[\"“”]([^\"“”\n]*)[\"“”]", lambda m: o + m.group(1) + c, t)
    return t.replace("\"", "").replace("“", "").replace("”", "")


def _sideways(t, i):
    """May the character at i lie on its side with the word it is in: plain ASCII, or a letter with an accent, a Cyrillic or Greek one
    (Zoë, Анна), a curly apostrophe between two of them?"""
    c = t[i]
    return c.isascii() and not c.isspace() or cjk_break.spelled(c) or c == "’" and 0 < i < len(t) - 1 and cjk_break.spelled(t[i - 1]) and cjk_break.spelled(t[i + 1])


def cells(chunk):
    """A chunk -> its cells: one character each, a tate-chu-yoko pair (an ASCII string of 1-2 characters), or a Latin
    word of 3 or more characters set sideways (SIDE + the word, then SIDE_REST cells for the room it takes; never
    stacked letter by letter)."""
    out, i, n = [], 0, len(chunk)
    while i < n:
        c = chunk[i]
        if c in TCY_BANG:
            j = i
            while j < n and chunk[j] in TCY_BANG:
                j += 1
            run = chunk[i:j]
            if len(run) == 2:
                out.append("".join("!" if x in "!！" else "?" for x in run))
            else:
                out.extend(_fullwidth(x) for x in run)
            i = j
            continue
        if _sideways(chunk, i):
            j = i
            while j < n and _sideways(chunk, j) and chunk[j] not in TCY_BANG:
                j += 1
            run = chunk[i:j]
            if run.isdigit() and len(run) <= 2:
                out.append(run)
            elif len(run) >= 3 and any(x.isalnum() for x in run):
                if chunk[j:j + 1] == " ":   # (the space to the next word)
                    run, j = run + " ", j + 1
                out += [SIDE + run] + [SIDE_REST] * (side_len(run) - 1)
            else:
                out.extend(_fullwidth(x) for x in run)
            i = j
            continue
        out.append(c)
        i += 1
    return out


# ---------------------------------------------------------------- area geometry
class _Area:
    def __init__(self, area):
        self.a = np.asarray(area, dtype=bool)
        self.H, self.W = self.a.shape
        ys, xs = np.nonzero(self.a)
        self.empty = not len(ys)
        if not self.empty:
            self.cx = float(xs.mean())
            self.cy = int(round((ys.min() + ys.max()) / 2))
        # prefix sums over columns of the area: a band [xa, xb) is free in row y when its count is xb - xa
        self.cum = np.concatenate([np.zeros((self.H, 1), np.int32), np.cumsum(self.a, axis=1, dtype=np.int32)], axis=1)
        self._runs = {}

    def run(self, xa, xb):
        """(top, bottom) inclusive of the vertical run free across columns [xa, xb), or None."""
        k = (xa, xb)
        if k in self._runs:
            return self._runs[k]
        r = None
        if 0 <= xa < xb <= self.W:
            free = (self.cum[:, xb] - self.cum[:, xa]) == (xb - xa)
            if free.any():
                d = np.diff(np.concatenate([[0], free.astype(np.int8), [0]]))
                starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1
                hit = np.flatnonzero((starts <= self.cy) & (ends >= self.cy))
                j = hit[0] if len(hit) else int(np.argmax(ends - starts))
                r = (int(starts[j]), int(ends[j]))
        self._runs[k] = r
        return r


def _fill(lens, caps, lmax, spill, tail):
    """Greedy flow of chunk lengths (cells) into columns of capacities caps (each also capped at lmax).
    -> [(first chunk, end chunk) per used column], or None. spill: a chunk longer than its column gets a column alone.
    tail: the cells of each chunk that its space to the next word takes: none at the end of a column."""
    cols, k, cur, start = [], 0, 0, 0
    nc = len(caps)
    for i, L in enumerate(lens):
        if L < 0:   # the translation's own line break: the column ends here
            if cur:
                cols.append((start, i))
                k += 1
            start, cur = i + 1, 0
            continue
        if k >= nc:
            return None
        cap = min(caps[k], lmax)
        if cur + L - tail[i] <= cap:
            cur += L
            continue
        if cur:   # next column
            cols.append((start, i))
            k += 1
            start, cur = i, 0
            if k >= nc:
                return None
            cap = min(caps[k], lmax)
            if L - tail[i] <= cap:
                cur = L
                continue
        if not spill:
            return None
        cols.append((i, i + 1))   # alone, past the bottom
        k += 1
        start, cur = i + 1, 0
    if cur:
        if k >= nc:
            return None
        cols.append((start, len(lens)))
    return cols


def _balanced(lens, caps, spill, tail):
    """The flow whose longest column is shortest (same column count limit). -> (cols, lmax) or None."""
    hi = max(caps + [max(lens)])
    if _fill(lens, caps, hi, spill, tail) is None:
        return None
    bare = [x - t for x, t in zip(lens, tail)]
    lo = max(1, -(-sum(max(0, x) for x in bare) // len(caps)))
    if not spill:
        lo = max(lo, max(bare))
    lo = min(lo, hi)
    while lo < hi:
        mid = (lo + hi) // 2
        if _fill(lens, caps, mid, spill, tail) is not None:
            hi = mid
        else:
            lo = mid + 1
    return _fill(lens, caps, hi, spill, tail), hi


def _layout(geo, lens, size, n, mode, spill, tail):
    """Try n columns at this size. mode "level": common top; "raise": the common top raised until it fits.
    -> (cols flow, xs, starts, runs) or None."""
    adv = size + max(1, int(round(size * SPACING)))
    pitch = int(round(size * PITCH))
    xs, runs = [], []
    for k in range(n):   # k = 0: the rightmost column
        xc = geo.cx + (n - 1) / 2 * pitch - k * pitch
        xa = int(round(xc - size / 2))
        r = geo.run(xa, xa + size)
        if r is None or (not spill and r[1] - r[0] + 1 < size):
            return None
        xs.append(xa)
        runs.append(r)
    tops = [r[0] for r in runs]
    level = max(tops)
    if mode == "level":
        cands = [level]
    else:
        step = max(1, adv // 2)
        cands = list(range(level - step, min(tops) - 1, -step))
        if not cands or cands[-1] != min(tops):
            cands.append(min(tops))
    for T in cands:
        starts = [max(T, t) for t in tops]
        caps = [max(0, (r[1] + 1 - s - size) // adv + 1) if r[1] + 1 - s >= size else 0 for s, r in zip(starts, runs)]
        if not spill and (min(caps) < 1 or sum(caps) < sum(max(0, x - t) for x, t in zip(lens, tail))):
            continue
        got = _balanced(lens, caps, spill, tail)
        if got is None:
            continue
        return got[0], xs, starts, runs, adv, pitch
    return None


def _joined(chunks):
    """The chunks with a space between two words (cjk_break.segments) at the end of the word before it: no column begins with one."""
    out = []
    for c in chunks or ():
        if c == " " and out:
            out[-1] += c
        else:
            out.append(c)
    return out


@functools.lru_cache(maxsize=256)
def _prep(text, font_key, lang):
    """-> ((chunks, their cells, kind), ...): kind "phrase", then (a short line) "word" (between its words) and "char"
    (inside them); a `\\n` of the translation is a chunk "\\n" with no cells (a forced column break)."""
    t = fonts.cover(vtext(text), font_key, lang) if text else ""
    ch = []
    for k, p in enumerate(x for x in t.replace("\r", "\n").split("\n") if x.strip()):
        ch += (["\n"] if k else []) + _joined(cjk_break.chunks(p, lang))
    out = [(tuple(ch), tuple(() if c == "\n" else tuple(cells(c)) for c in ch), "phrase")]
    if "\n" not in t.strip():   # a short line: also broken between its words, then inside them (tried after the phrases)
        for alt, kind in ((cjk_break.word_chunks(t, lang), "word"), (_joined(cjk_break.fine_chunks(t, lang)), "char")):
            if alt and all(tuple(alt) != o[0] for o in out):
                out.append((tuple(alt), tuple(tuple(cells(c)) for c in alt), kind))
    return tuple(out)


def _whole(phrases, lines):
    """Do the columns `lines` end only where a chunk of `phrases` ends (no word broken across columns)?"""
    ends, pos = set(), 0
    for c in phrases:
        if c != "\n":
            pos += len(c.replace(" ", ""))
            ends.add(pos)
    pos = 0
    for ln in lines[:-1]:
        pos += len(ln.replace(" ", ""))
        if pos not in ends:
            return False
    return True


def fit(text, area, font_key, lang, max_size, min_size=9, phases=None, rows=None):
    """Biggest size whose columns hold every chunk inside the free area. -> {"dir": "v", "size", "lines": [columns, the
    first = the rightmost], "cols": [{"x": cell left, "y": first cell top, "cells": [...]}], "adv", "pitch", "spill"}
    in the area's pixels (+ "fine": True when a word is broken across columns), or None. At each size the phrase chunks
    first, then (a short line) the finer ones. rows = a number of columns to try first at each size (a moved line
    keeps its columns: typeset, the `px` key)."""
    sets = _prep(str(text or ""), font_key, lang)
    if not sets[0][0]:
        return None
    geo = _Area(area)
    if geo.empty:
        return None
    ref = next((c for c, _z, kd in sets if kd == "word"), sets[0][0])   # where a column may end without breaking a word
    sets = [(chunks, cellz, [-1 if c == "\n" else len(z) for c, z in zip(chunks, cellz)], kind,
             [len(z) - len(cells(c.rstrip())) if c.endswith(" ") else 0 for c, z in zip(chunks, cellz)]) for chunks, cellz, kind in sets]
    max_size = int(max(min_size, max_size))
    for spill, floor in (phases or ((False, min_size),)):
        floor = int(max(min_size, min(floor, max_size)))
        size = max_size
        while size >= floor:
            pitch = int(round(size * PITCH))
            nmax = max(1, (geo.W - size) // pitch + 1)
            for chunks, cellz, lens, kind, tail in sets:
                for mode in ("level", "raise"):
                    for n in ([rows] if rows and 1 <= rows <= nmax else []) + list(range(1, nmax + 1)):
                        got = _layout(geo, lens, size, n, mode, spill, tail)
                        if got is None:
                            continue
                        flow, xs, starts, runs, adv, pitch = got
                        res = _result(chunks, cellz, flow, xs, starts, runs, size, adv, pitch, spill)
                        if kind == "char" and len(flow) > 1 and not _whole(ref, res["lines"]):
                            res["fine"] = True   # a word broken across columns (the caller may prefer lines)
                        return res
            size -= 2 if size > 40 else 1
    return None


def _result(chunks, cellz, flow, xs, starts, runs, size, adv, pitch, spill):
    m, cellz = len(flow), list(cellz)
    for _a, b in flow:   # (no space at a column's end)
        if chunks[b - 1].endswith(" "):
            cellz[b - 1] = cells(chunks[b - 1].rstrip())
    heights = [sum(len(cellz[i]) for i in range(a, b)) for a, b in flow]
    ends = [starts[k] + (heights[k] - 1) * adv + size for k in range(m)]
    slack = min(runs[k][1] + 1 - ends[k] for k in range(m))
    shift = max(0, slack // 2)
    cols, lines, over = [], [], False
    for k, (a, b) in enumerate(flow):
        cl = [c for i in range(a, b) for c in cellz[i]]
        cols.append({"x": xs[k], "y": starts[k] + shift, "cells": cl})
        lines.append("".join(chunks[a:b]).rstrip(" "))
        over = over or ends[k] + shift > runs[k][1] + 1
    return {"dir": "v", "size": size, "lines": lines, "cols": cols, "adv": adv, "pitch": pitch, "spill": over}


# ---------------------------------------------------------------- glyphs
_vcache = {}


def _vform(fnt_file, ch, lang="ja"):
    """'ok' when the font's vertical layout already gives the vertical form, else 'rotate' / 'shift' / 'centre'. A zh-hant
    target's ， 。 、 belong in the middle of the square (Taiwan's standard): a face that draws them there is 'ok', one
    that draws them in the mainland / Japanese upper right is 'centre' (the letterer draws it centred). Every other
    target keeps the upper-right quarter ('shift') when the face has no vertical form."""
    if ch not in LINE_LIKE and ch not in BRACKETS and ch not in PUNCT_UR:
        return "ok"
    k = (fnt_file, ch, lang if ch in PUNCT_UR else "")
    if k in _vcache:
        return _vcache[k]
    from PIL import Image, ImageDraw, ImageFont
    S = 64
    f = ImageFont.truetype(fnt_file[0], S, index=fnt_file[1])
    im = Image.new("L", (3 * S, 3 * S), 0)
    ImageDraw.Draw(im).text((1.5 * S, S), ch, font=f, fill=255, direction="ttb", anchor="mt")
    a = np.asarray(im) > 96
    ys, xs = np.nonzero(a)
    r = "ok"
    if len(ys):
        w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        if ch in LINE_LIKE:
            r = "ok" if h > w else "rotate"
        elif ch in BRACKETS:
            r = "ok" if w > h else "rotate"
        else:
            centred = abs(xs.mean() - 1.5 * S) <= 0.15 * S and abs(ys.mean() - 1.5 * S) <= 0.15 * S
            if lang == "zh-hant":
                # Taiwan's standard puts ， 。 、 in the middle of the square. A face that already draws them there is the
                # vertical form as it is; one that draws them in the mainland / Japanese upper right is re-drawn centred
                # (the zh-hant mark rule, see _glyph), never moved to the quarter
                r = "ok" if centred else "centre"
            else:
                r = "ok" if (xs.mean() > 1.5 * S and ys.mean() < 1.5 * S) else "shift"
    _vcache[k] = r
    return r


def _mask(fnt, ch, size, sw, rotate):
    """L mask of one glyph laid out horizontally in its em box (+ sw on every side), rotated 90 deg clockwise if asked.
    -> (mask, offset of the em box's top-left inside the mask)."""
    from PIL import Image, ImageDraw
    adv = fnt.getlength(ch)
    pad = sw + 2
    im = Image.new("L", (size + 2 * pad, size + 2 * pad), 0)
    fonts.outline(ImageDraw.Draw(im), (pad + (size - adv) / 2, pad + EM_ASCENT * size), ch, fnt, 255, sw, anchor="ls")
    if rotate:
        im = im.transpose(Image.Transpose.ROTATE_270)
    return im, pad


def _glyph(d, fnt, fnt_file, cell, cx, top, size, colour, sw, lang="ja"):
    """One cell: (cx, top) = the column axis and the cell's top edge on the page."""
    if cell == SIDE_REST:
        return
    if cell.startswith(SIDE):   # a Latin word sideways: laid out in a line, turned 90 degrees clockwise, as long as
        run = cell[1:]          # its cells (shrunk to fit)
        from PIL import Image, ImageDraw
        adv = size + max(1, int(round(size * SPACING)))
        room = side_len(run) * adv - max(1, int(0.12 * size))
        f2 = _font_at(fnt_file, max(4, int(size * 0.9)))
        w = f2.getlength(run)
        if w > room:
            f2 = _font_at(fnt_file, max(4, int(size * 0.9 * room / w)))
            w = f2.getlength(run)
        pad = sw + 2
        im = Image.new("L", (int(math.ceil(w)) + 2 * pad, size + 2 * pad), 0)
        fonts.outline(ImageDraw.Draw(im), (pad, pad + size / 2), run, f2, 255, sw, anchor="lm")
        im = im.transpose(Image.Transpose.ROTATE_270)
        d.bitmap((int(round(cx - im.width / 2)), int(round(top + (room - w) / 2)) - pad), im, fill=colour)
        return
    if cell.isascii():   # tate-chu-yoko: upright, side by side, scaled to the cell width
        w = fnt.getlength(cell)
        f2 = fnt
        if w > 0.92 * size:
            f2 = _font_at(fnt_file, max(4, int(size * 0.92 * size / w)))
        fonts.outline(d, (cx, top + size / 2), cell, f2, colour, sw, anchor="mm")
        return
    vf = _vform(fnt_file, cell, lang)
    if vf == "centre":   # a zh-hant mark: Taiwan's centred place, drawn by us when the face draws it in a corner
        m, pad = _mask(fnt, cell, size, sw, False)
        bb = m.getbbox()
        if bb:   # the ink's box already holds pad: place it by that box, never subtract pad again (the outline and the
            # fill of one mark must land on the same spot, sw included)
            d.bitmap((int(round(cx - (bb[0] + bb[2]) / 2)), int(round(top + size / 2 - (bb[1] + bb[3]) / 2))),
                     m, fill=colour)
        else:
            fonts.outline(d, (cx, top + size / 2), cell, fnt, colour, sw, anchor="mm")
        return
    if vf == "rotate":
        m, pad = _mask(fnt, cell, size, sw, True)
        x = cx - size / 2 - pad
        if cell in LINE_LIKE:   # dashes sit on the font's math axis, not mid-em: centre the ink on the column axis
            bb = m.getbbox()
            if bb:
                x = cx - (bb[0] + bb[2]) / 2
        d.bitmap((int(round(x)), int(round(top)) - pad), m, fill=colour)
        return
    if vf == "shift":   # horizontal glyph (lower left of its em box) -> the cell's upper right quarter
        m, pad = _mask(fnt, cell, size, sw, False)
        bb = m.getbbox()
        if bb:   # the ink's own box centres it in that quarter (a full stop of one face sits lower than another's, and
            # some faces overshoot the em box: the old fixed shift drew ／。 out of the cell in Resource Han Rounded TW)
            x = cx + size / 4 - (bb[0] + bb[2]) / 2
            y = top + size / 4 - (bb[1] + bb[3]) / 2
            d.bitmap((int(round(x)), int(round(y))), m, fill=colour)   # bb holds pad already (N7)
            return
        x, y = cx + 0.05 * size, top - 0.12 * size
        d.bitmap((int(round(x)) - pad, int(round(y)) - pad), m, fill=colour)
        return
    fonts.outline(d, (cx, top), cell, fnt, colour, sw, direction="ttb", anchor="mt")


_extra_fonts = {}


def _font_at(fnt_file, size):
    k = (fnt_file, size)
    if k not in _extra_fonts:
        from PIL import ImageFont
        _extra_fonts[k] = ImageFont.truetype(fnt_file[0], size, index=fnt_file[1])
    return _extra_fonts[k]


def draw(d, fit, x0, y0, font_key, lang, fill, outline, stroke_width, align="center"):
    """Letter a fit() result; (x0, y0) = the area's top-left on the page. Outlines of every glyph are drawn first, then
    every fill, so no outline covers a neighbour's fill. `align` is ignored (columns are top-aligned)."""
    if not fit or not fit.get("cols"):
        return
    size = int(fit["size"])
    adv = fit["adv"]
    fnt = fonts.font(font_key, size, lang)
    ff = fonts.font_file(font_key, lang)
    lent = {}   # cell -> the font that lends this sign and its file
    for cell in {c for col in fit["cols"] for c in col["cells"] if len(c) == 1}:
        k = fonts.lender(cell, font_key, lang)
        if k:
            lent[cell] = fonts.font(k, size, lang), fonts.font_file(k, lang)
    passes = []
    if outline is not None and stroke_width and stroke_width > 0:
        passes.append((outline, int(stroke_width)))
    passes.append((fill, 0))
    for colour, sw in passes:
        for col in fit["cols"]:
            cx = x0 + col["x"] + size / 2
            for i, cell in enumerate(col["cells"]):
                _glyph(d, *lent.get(cell, (fnt, ff)), cell, cx, y0 + col["y"] + i * adv, size, colour, sw, lang)
