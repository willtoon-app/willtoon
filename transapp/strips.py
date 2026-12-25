# SPDX-License-Identifier: AGPL-3.0-only
"""Scroll strips (webtoons): a project drawn as one long vertical strip, delivered as one very tall picture or as many slices
cut at arbitrary rows (a balloon can sit across two slices). The page models work on page-shaped pictures, so the strip is
stitched in order and cut again into page-like pieces at quiet rows (the plain gaps between panels), never through lettering
or art where a gap can be found. The pieces become the project's pages (`src/001…`); shown under each other in the reader's
📜 strip mode they are the strip again, pixel for pixel. The pictures as they came are kept in `src_orig/`.

The cut is bounded: every picture within the page pixel limit, also once scaled to the strip's width, the strip at most
MAX_WIDTH wide, and the rows read BAND at a time, so the memory it needs is about one decoded picture plus HARD_RATIO x
width rows. The app runs it in a child process of its own with a memory and a time limit (strip_cut.py): a strip that
still needs too much ends that process, never the server.

No model, no GPU: PIL + numpy only.
"""
import os
import re
import shutil

import numpy as np

from . import download, pageformats

PAGE_EXT = download.PAGE_EXT   # every kind of page a project takes: a slice the cut left out would keep a piece's number
LOSSLESS_EXT = (".png", ".gif", ".bmp")   # slices like these give PNG pieces (a JPEG piece would add loss)
IDEAL_RATIO = 1.5     # a piece is about this many times its width high …
MIN_RATIO = 0.9       # … at least this (where a quiet row allows) …
MAX_RATIO = 2.2       # … and at most this; with no quiet row up to here, up to HARD_RATIO, then the calmest row is taken
HARD_RATIO = 3.0
TAIL_RATIO = 0.35     # a rest shorter than this joins the piece before it
QUIET_STD = 2.5       # a row is quiet when its grey values spread less than this (a flat or evenly shaded gap) …
QUIET_RUN = 6         # … for at least this many rows in a row (px)


SLICE_FLAT = 0.55     # slices of one strip: three or more pictures of one width, the median one flatter than this …
SLICE_TALL = 1.8      # … or taller than this (printed pages are 1.3 to 1.6, a two-page spread about 0.7)
SLICE_MIN = 3

MAX_WIDTH = 3000      # the widest strip that is cut (config limits.max_strip_width): scroll comics are 690 to 1,600 px wide
BAND = 256            # rows read, measured and held at a time while cutting


class Refused(ValueError):
    """A strip the cut does not take, in a fixed sentence a client may read (it names a picture by its file name only)."""


def strip_width(widths):
    """The strip's width: the commonest width of its pictures (a stray wider banner is scaled to it); 0 for none."""
    widths = list(widths)
    return max(set(widths), key=widths.count) if widths else 0


def too_wide(width, max_width):
    """The fixed refusal of a strip wider than limits.max_strip_width."""
    return (f"the strip is {width} px wide: a strip may be at most {max_width} px wide to be cut into pages "
            f"(send the pictures as pages, strip: false)")


def not_cut(named_sizes, mp, max_width=0):
    """Why pictures [(file name, (w, h))] cannot be cut as one strip, from their sizes alone: the fixed sentence of a strip
    wider than max_width (> 0), or of a picture that would have more than mp megapixels once scaled to the strip's width
    (a 16 x 760,000 picture among 800-wide pages would be 800 x 38,000,000); "" when they can."""
    width = strip_width(w for _, (w, _h) in named_sizes)
    if max_width and width > max_width:
        return too_wide(width, max_width)
    for n, (w, h) in named_sizes:
        if width * _scaled_height(w, h, width) > mp * 1000000:
            return (f"{n} is {w} px wide: scaled to the strip's width of {width} px it would have more than {mp:g} "
                    f"megapixels (cut a long strip into parts)")
    return ""


def is_strip(sizes, ratio, max_width=0):
    """sizes = [(w, h)] of a project's pictures; True when the median picture is taller than `ratio` x its width, or when
    the pictures are slices of one strip (SLICE_MIN or more of the same width, the median one clearly not page-shaped:
    a strip saved as 20 flat slices, or as tall phone-screen pieces). ratio 0 = never (a source that has no strips).
    max_width > 0: pictures whose strip would be wider than that are pages (no strip is cut that wide)."""
    rs = sorted(h / max(1, w) for w, h in sizes)
    if not rs or ratio <= 0:
        return False
    if max_width and strip_width(w for w, _ in sizes) > max_width:
        return False
    med = rs[len(rs) // 2]
    if med > ratio:
        return True
    ws = [w for w, _ in sizes]
    same_width = len(ws) >= SLICE_MIN and max(ws) <= 1.02 * max(1, min(ws))
    return same_width and (med <= SLICE_FLAT or med >= SLICE_TALL)


def _rows_busy(rgb):
    """How busy each row is: the spread of its grey values (0 = one flat colour). Measured BAND rows at a time, so the
    float copy is never more than a band (each row's value is the same as from the whole picture at once)."""
    out = np.empty(rgb.shape[0], np.float32)
    for y in range(0, rgb.shape[0], BAND):
        g = rgb[y:y + BAND, :, :3].astype(np.float32).mean(axis=2)
        out[y:y + BAND] = g.std(axis=1)
    return out


def find_cut(rgb, width):
    """Where to end the next piece of the strip held in `rgb` (H x W x 3, starting at the last cut): -> (row, forced).
    The middle of the longest quiet run between MIN_RATIO and MAX_RATIO x width (the one nearest IDEAL_RATIO among equals);
    none there: the first quiet run up to HARD_RATIO; none at all: the calmest row between MIN and MAX (forced = True)."""
    return _cut_at(_rows_busy(rgb[:min(rgb.shape[0], int(HARD_RATIO * width))]), width)


def _cut_at(busy, width):
    """find_cut from how busy the next rows are (busy = _rows_busy of at most HARD_RATIO x width rows)."""
    lo, hi, hard = int(MIN_RATIO * width), int(MAX_RATIO * width), int(HARD_RATIO * width)
    busy = busy[:hard]
    quiet = busy < QUIET_STD

    def runs(a, b):
        out, start = [], None
        for y in range(a, min(b, len(quiet))):
            if quiet[y]:
                if start is None:
                    start = y
            elif start is not None:
                out.append((start, y))
                start = None
        if start is not None:
            out.append((start, min(b, len(quiet))))
        return [r for r in out if r[1] - r[0] >= QUIET_RUN]

    ideal = IDEAL_RATIO * width
    rs = runs(lo, hi)
    if rs:
        # a long gap is a real break between panels; among gaps of similar length the one nearest the ideal height
        best = max(rs, key=lambda r: (min(r[1] - r[0], width // 8), -abs((r[0] + r[1]) / 2 - ideal)))
        return (best[0] + best[1]) // 2, False
    rs = runs(hi, hard)
    if rs:
        return (rs[0][0] + rs[0][1]) // 2, False
    a, b = min(lo, len(busy) - 1), min(hi, len(busy))
    if b <= a:
        return len(busy), False
    return a + int(np.argmin(busy[a:b])), True


def picture_names(src_dir):
    """The pictures of a folder that make the strip, in natural name order (1.png before 10.png)."""
    return sorted((f for f in os.listdir(src_dir) if f.lower().endswith(PAGE_EXT)),
                  key=lambda s: [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)])


def _sizes(src_dir, names, mp):
    """[(w, h)] of the pictures from their headers (nothing decoded); a picture that does not open or has more than mp
    megapixels is refused by its name."""
    from PIL import Image
    out = []
    for n in names:
        try:
            with pageformats.open_page(os.path.join(src_dir, n)) as im:   # the formats a page may be in
                w, h = im.size
        except Image.DecompressionBombError:
            raise Refused(download.too_many_pixels(n, mp)) from None
        except Exception:   # the library's own words (and the folder) stay out of the answer
            raise Refused(f"{n} is not a picture file") from None
        if w * h > mp * 1000000:
            raise Refused(download.too_many_pixels(n, mp))
        out.append((w, h))
    return out


def _scaled_height(w, h, width):
    return h if w == width else max(1, round(h * width / w))


def _bands(src_dir, names, sizes, width):
    """The strip's rows as RGB arrays of at most BAND rows, picture after picture. A picture of the strip's width is
    decoded once and converted band by band (pixel for pixel what converting it whole gives); one of another width is
    converted and scaled to the strip's width as a whole first, as before."""
    from PIL import Image
    for n, (w, h) in zip(names, sizes):
        with pageformats.open_page(os.path.join(src_dir, n)) as im:
            if im.size != (w, h):
                raise Refused(f"{n} is not a picture file")
            if w != width:
                rgb = im if im.mode == "RGB" else im.convert("RGB")
                if rgb is not im:
                    im.close()   # the decoded original is not needed beside its RGB copy
                pic = rgb.resize((width, _scaled_height(w, h, width)), Image.LANCZOS)
                rgb.close()
            else:
                im.load()
                pic = im
            try:
                for y in range(0, pic.height, BAND):
                    band = pic.crop((0, y, width, min(pic.height, y + BAND)))
                    if band.mode != "RGB":
                        band = band.convert("RGB")
                    yield np.asarray(band)
            finally:
                pic.close()


class _Rows:
    """The strip's rows not yet given to a piece: pixel bands and how busy each row is, pulled from the pictures only as
    far as they are asked for (at most HARD_RATIO x width rows plus one band)."""

    def __init__(self, bands):
        self.bands, self.parts, self.busy_parts, self.n = bands, [], [], 0

    def _fill(self, n):
        while self.n < n:
            b = next(self.bands, None)
            if b is None:
                raise ValueError("the pictures have fewer rows than their headers say")
            self.parts.append(b)
            self.busy_parts.append(_rows_busy(b))
            self.n += len(b)

    def busy(self, n):
        self._fill(n)
        return np.concatenate(self.busy_parts)[:n] if len(self.busy_parts) > 1 else self.busy_parts[0][:n]

    def take(self, n):
        """The next n rows as one array; they leave the held rows."""
        self._fill(n)
        out, left = [], n
        while left:
            p, b = self.parts[0], self.busy_parts[0]
            if len(p) <= left:
                out.append(p)
                self.parts.pop(0)
                self.busy_parts.pop(0)
                left -= len(p)
            else:
                out.append(p[:left])
                self.parts[0], self.busy_parts[0] = p[left:], b[left:]
                left = 0
        self.n -= n
        return out[0] if len(out) == 1 else np.concatenate(out)


def cut_into(src_dir, work_dir, max_pages=300, mp=download.PAGE_MP, max_width=0, names=None, first=0):
    """Stitch the pictures of `src_dir` (name order) into one strip and cut it into page-like pieces written to the new
    folder `work_dir` as 001.png / .jpg … (png when any picture is a png). Nothing in src_dir is changed.
    -> {"from": pictures, "pieces": n, "width": px, "height": px of the whole strip, "forced": cuts made without a quiet row}.
    Raises Refused before anything is decoded for a picture over mp megapixels (also once scaled to the strip's width) or
    a strip wider than max_width (> 0), and while cutting when the pieces would be more than max_pages. first > 0
    (options.first): only the first pieces are written, the others are left out; then "height" is theirs, and "of" says
    how many pieces the whole strip gives."""
    from PIL import Image
    names = picture_names(src_dir) if names is None else list(names)
    if not names:
        return {"from": 0, "pieces": 0, "width": 0, "height": 0, "forced": 0}
    sizes = _sizes(src_dir, names, mp)
    why = not_cut(list(zip(names, sizes)), mp, max_width)   # before anything is scaled: 1 x 64,000,000 among 800-wide
    if why:                                                 # slices would be 51 gigapixels
        raise Refused(why)
    width = strip_width(w for w, _ in sizes)
    heights = [_scaled_height(w, h, width) for w, h in sizes]
    lossless = any(n.lower().endswith(LOSSLESS_EXT) for n in names)
    os.makedirs(work_dir)
    pieces, forced, out, tall = [], 0, 0, sum(heights)
    need, hard = int(HARD_RATIO * width) + 8, int(HARD_RATIO * width)

    def emit(arr):
        nonlocal out, tall
        k = len(pieces) + 1
        if first and k > first:
            out, tall = out + 1, tall - arr.shape[0]
            return
        if k > max_pages:
            raise Refused(f"the strip gives more than {max_pages} pages; split the project")
        name = f"{k:03d}" + (".png" if lossless else ".jpg")
        im = Image.fromarray(arr)
        if lossless:
            im.save(os.path.join(work_dir, name))
        else:
            im.save(os.path.join(work_dir, name), quality=95, subsampling=0)
        pieces.append(name)

    rows = _Rows(_bands(src_dir, names, sizes, width))
    # `held` and `k` follow the pictures as the cut always took them (whole pictures until HARD_RATIO x width rows are
    # held), so the cuts are where they always were; the pixels themselves are read only as far as a cut needs them
    k, held = 0, 0
    while k < len(names) or held:
        while k < len(names) and held < need:
            held += heights[k]
            k += 1
        if k == len(names) and held <= int(MAX_RATIO * width):   # the end of the strip: what is left is the last piece
            emit(rows.take(held))
            break
        y, f = _cut_at(rows.busy(min(held, hard)), width)
        if k == len(names) and held - y < int(TAIL_RATIO * width):   # a short rest joins this piece
            y, f = held, False
        forced += bool(f)
        emit(rows.take(y))
        held -= y
    return {"from": len(names), "pieces": len(pieces), "width": width, "height": tall, "forced": forced,
            **({"of": len(pieces) + out} if out else {})}


def clear_work(work_dir, keep_dir):
    """Before a cut: the pieces of a cut that was broken off go (work_dir holds nothing else); an empty keep_dir goes.
    A keep_dir that holds pictures while no cut is recorded is left as it is and refused (an earlier version's cut that
    was broken off: nothing is moved or removed)."""
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir)
    if os.path.isdir(keep_dir):
        if os.listdir(keep_dir):
            raise Refused("an earlier cut of this strip was broken off; make the project again from its pictures")
        os.rmdir(keep_dir)


def put_in_place(src_dir, keep_dir, work_dir):
    """The cut's pieces become the pages: src_dir becomes keep_dir as a whole (the pictures as they came), work_dir becomes
    src_dir, and files the cut did not read (another kind of picture) come back to src_dir. Renames only, nothing is
    removed; each step is skipped once done, so a run that stopped half-way is finished by the next call."""
    if not os.path.isdir(work_dir):
        return
    if os.path.isdir(src_dir):
        os.rename(src_dir, keep_dir)
    os.rename(work_dir, src_dir)
    for f in os.listdir(keep_dir):
        if not f.lower().endswith(PAGE_EXT) and not os.path.exists(os.path.join(src_dir, f)):
            os.rename(os.path.join(keep_dir, f), os.path.join(src_dir, f))


def recut(src_dir, keep_dir, max_pages=300, mp=download.PAGE_MP, max_width=0):
    """cut_into + put_in_place in this process (tests, tools; the app runs the cut in a child process: strip_cut.py):
    the pieces are written to src_dir as 001.png / .jpg …, the pictures as they came are in keep_dir. -> cut_into's info.
    Raises Refused (too many pieces, pixels, too wide) with src_dir as it was and keep_dir empty."""
    names = picture_names(src_dir)
    if not names:
        return {"from": 0, "pieces": 0, "width": 0, "height": 0, "forced": 0}
    work = src_dir.rstrip("/\\") + "_cut"
    clear_work(work, keep_dir)
    try:
        info = cut_into(src_dir, work, max_pages, mp, max_width, names)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(keep_dir, exist_ok=True)   # (as it always was after a refusal: there, and empty)
        raise
    put_in_place(src_dir, keep_dir, work)
    return info
