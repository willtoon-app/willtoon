# SPDX-License-Identifier: AGPL-3.0-only
"""Does this page look like a comic? A cheap CPU check, no model, no graphics card.

An order of 2026-11-30: at import, before the GPU work, warn when a project's pages look like a text document
rather than a comic; and, only if the person turns it on, leave the pages with no art or no text out of the reading,
erasing and lettering (a cover stays a cover in the output). Never a refusal: the verdict is a fact for the page to show,
the option is the person's.

A page is one of three kinds, from measures every page can give cheaply (`measure`, one downscaled grey picture):
- **blank**: one colour, with nothing drawn on it (a cover's inside, a scanner's empty back, a project's padding). A
  3000 px webtoon slice that is 99.4 % white with one small balloon on it is not blank: that balloon is a comic's
  balloon, and with `skip_plain` on the slice would be left untranslated.
- **text**: a white or plain ground with many small dark marks set in long, regular lines, and no drawn area — a
  novel's page, an article, a document (a page of type with an illustration strip is not one: the strip is drawn).
- **comic**: anything else: panels, drawn areas, tones, mid-grey or colour regions, balloons with letters set in them.
  A comic page with a lot of text in its balloons is still a comic: its text sits in balloons over drawn art, and its
  drawn area and tone spread give it away.

The project's verdict is `document` when most sampled pages read `text` (the person is warned before the GPU work);
`comic` otherwise. The sample is at most SAMPLE pages spread over the project: the first, the last, and evenly spaced
pages between, so a long project's middle is seen too.

Nothing here reads a page twice: `measure` opens the page once, counts the ink floor's pixels at the page's own size in
bands of rows (the floor must be counted before a JPEG is drafted down, since a draft cannot be undone, and a small word
would not survive the reduction to WORK), then reduces it to WORK for every other measure (a JPEG at a reduced size,
`draft`; other formats decoded whole, then reduced). One page is well under SPEED seconds at 2000 px on a CPU core. In a project's run the pages are not decoded in the server's process at all: the run measures them in the
decode child (`pageimport.measuring`, under its memory and time limits), and only the numbers come back; `READER` is
how. A test or a tool that calls `page_kind` without it measures in its own process, with the same numbers.

A page that cannot be read is `unknown`, never `text`: a damaged page must not make a comic look like a document, and
`skip_plain` must never skip a page whose kind nobody knows (it stays in the project).
"""
import contextvars
import math

# Who measures a page for `page_kind`: None = this process (pageformats.open_page + measure); a project's run sets a
# reader (pageimport.measuring) that has the decode child take the measures: path -> the dict `measure` gives, or
# {"error": "<what failed>"} for a page that could not be read there.
READER = contextvars.ContextVar("looks_reader", default=None)

# The widths the measures work at. A page's picture is downscaled to WORK px on its long side: big enough for a line of
# 12 px type at 2000 px to stay a line (6 px here), small enough that a page is a few milliseconds.
WORK = 700
# A pixel is "ink" below this grey level (0 = black, 255 = white). 180 keeps pale pencil and grey screentone out of the
# ink while a light grey lettering on white still counts; a scanned page's paper noise stays far above it.
INK = 180
# A pixel is "paper" above PAPER_REL x the page's own ground: a scan on grey stock or a page of type on a coloured screen
# must read the same as on white, so the ground is the page's most common level (its `top`), not a fixed 255. Between INK
# and that ground is "tone": a drawn grey, a halftone, a photograph.
PAPER = 235                   # (the level for a white page; the ground is used when it is darker)
PAPER_REL = 0.93              # paper = above this share of the page's ground level
# blank: one colour, and nothing drawn on it. BLANK_SHARE and BLANK_SPREAD are the old "almost one colour" rule; BLANK_ONE
# is how little of the page may be *off* its most common level (1 - top). All three are needed: a page 98.5 % white with
# one 1 % balloon on it passes the first two on its own (a 3000 px webtoon slice: 1 - top 0.006), but it is no blank page
# — it is the page `skip_plain` must not leave out. The floor is 0.001: under a small page number's (0.0002–0.0008), and
# over the 0 of a flat page, white or black.
BLANK_SHARE = 0.985
BLANK_SPREAD = 12
BLANK_ONE = 0.001             # the page is one colour: 1 - top < this
# ... and it holds no ink at all. The share alone is a share of the page, so one word on a tall slice falls under it
# while the page is plainly not blank: a 30 px word on an 800 x 3000 slice is 1 - top 0.00078, under the floor, and the
# page is kept only by the ink count. A page with a real mark on it is not blank however little of the page that mark
# is: a strip's slice of one line is a page to translate, not a page to leave out.
BLANK_INK = 16                # ink pixels: at or over this, something is drawn on the page, however small a part of it
# ... and "drawn" is off the ground in EITHER direction, not only darker: a light caption on a black or navy slice and
# pale lettering on white are marks to translate too. The gap is set from the pale end, because that is the tight side:
# after the page is downscaled to WORK a 30 px word on an 800 x 3000 slice is about 7 px, so its edges are averaged and
# a black letter reaches only part-way off the ground (a 12 px word 68 levels at WORK, a 30 px one 128, a solid block
# 255). Measured on the four slices this floor exists for (one word at 30 px, one-colour floor passed, so only this
# count can keep them), counted at WORK where that averaging happens: white on black 77, white on navy 77, grey 200 on
# white 51, yellow (255,255,0) on white 24 -- all over BLANK_INK at a gap of 10, and the yellow is the reason the gap
# is not the 40 the review suggested as an example (it would count 0 there). The count this rule reads is the page's
# own size, not WORK (see `ink_px`), which is why the floor holds for a 12 px word too (73 at 800 x 3000, 14 at WORK).
# A truly blank page counts 0 at this gap, measured on flat white and black, off-white 240, grey 232, and JPEG
# q30-q95: the ground is the page's most common level.
INK_FLOOR_GAP = 10
# text: the ink's share of the page is under TEXT_INK (a page of type is mostly ground) ...
TEXT_INK = 0.22
# ... and at least TEXT_INK_MIN (an empty-looking page with two words is not a document) ...
TEXT_INK_MIN = 0.004
# ... and the ink is set in lines: TEXT_LINES rows of the downscaled page hold ink, and a line's ink runs along the row
# in TEXT_RUN pieces or more on average (a line of type is many letters; a panel's edge is one long run) ...
TEXT_LINES = 6
# ... and the page has no drawn area: a "drawn" row is one that holds a long run of tone or ink (a panel's edge, a
# picture, a filled area), and a page of type has under TEXT_DRAWN of them. A type page's marks are small and scattered.
# The cap is 0.05, not a looser one: a page of type with an illustration strip over 5 % of it (a light-novel page) has
# 0.053 drawn rows — one wide row of picture among its rows of type — and such a page is no document, whatever its rows
# of type. A real page of type measures under 0.002, so the cap is far from it. (`region`, the largest connected tone/ink
# area, is measured and kept for the page, but it does not decide the kind: the page read `text` has region 0.0150, another
# page passing every other text rule has 0.0075, and real type pages reach 0.0046 — so a region cap has to sit in a narrow
# band with no margin, while `drawn` separates this page from real type by 38x.)
TEXT_DRAWN = 0.05
# the run length (in downscaled pixels) that makes a row "drawn" rather than "set": a line of type breaks into letters
# well under this; a panel's border, a picture's edge or a filled area runs beyond it
LONG_RUN = 40
# text is SET — in bands of even pitch. Count the bands of ink along the reading direction (rows for horizontal type, the
# wider direction for vertical type) and how even their pitch is: a page of type gives at least TEXT_BANDS bands, and most
# of the gaps between them (TEXT_EVEN of them) are within TEXT_TOL of the median gap. A comic's panels give a handful of
# bands at any pitch. This is what a page of dense balloons does NOT have: its balloons are big blocks, not lines.
TEXT_BANDS = 12
TEXT_EVEN = 0.8
TEXT_TOL = 0.2
# a page needs at least this many ink pixels to be judged at all (a nearly empty page is blank, not text)
MIN_INK = 40

# The sample: at most this many pages, spread over the project (first, last, evenly between).
SAMPLE = 8
# A project is a document when more than this share of its sampled pages that were judged read `text`.
DOCUMENT = 0.5

COMIC, TEXT, BLANK, UNKNOWN = "comic", "text", "blank", "unknown"


def sample(n, k=SAMPLE):
    """The page numbers (0-based) a project of n pages is judged on: at most k, the first and the last and the rest evenly
    between. n <= k: every page. The same pages every time (no randomness: a run's verdict must not change between runs)."""
    n = int(n)
    if n <= 0:
        return []
    if n <= k:
        return list(range(n))
    if k <= 1:
        return [0]
    # k places from 0 to n-1, rounded; the first and the last are always in
    return sorted({int(round(i * (n - 1) / (k - 1))) for i in range(k)})


def _grey(im):
    """The page as an 8-bit grey array at most WORK px on its long side. An alpha channel is flattened onto white (paper:
    what the reader and the worker see), a palette or a mode Pillow can convert is; 16-bit samples are scaled down. A
    JPEG not yet decoded is decoded at a reduced size (its own DCT scaling, `draft`: at least the WORK size, grey), so a
    big scan never comes into memory whole; the same numbers in the decode child and here."""
    from PIL import Image
    import numpy as np
    w, h = im.size
    if getattr(im, "format", None) == "JPEG" and max(w, h) > WORK:
        f = WORK / float(max(w, h))
        im.draft("L", (max(1, int(w * f)), max(1, int(h * f))))   # (no effect on a picture already decoded)
    g = _grey_image(im)
    w, h = g.size
    if max(w, h) > WORK:
        f = WORK / float(max(w, h))
        g = g.resize((max(1, int(round(w * f))), max(1, int(round(h * f)))), Image.BILINEAR)
    return np.asarray(g, dtype=np.uint8)


def _grey_image(im):
    """The page as a PIL grey picture, before any downscale: an alpha channel flattened onto white, 16-bit samples scaled,
    a palette converted. Shared by `_grey` (which then reduces it) and the ink floor (which counts on it at its own size)."""
    from PIL import Image
    import numpy as np
    if im.mode in ("I", "I;16", "I;16B", "I;16L", "F"):
        # 16-bit grey: PIL's convert("L") clips at 255, so scale by the sample's own maximum instead
        a = np.asarray(im, dtype=np.float32)
        top = float(a.max()) or 1.0
        a = (a * (255.0 / top)).clip(0, 255).astype(np.uint8)
        return Image.fromarray(a, "L")
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg.convert("L")
    if im.mode == "P":
        return im.convert("RGB").convert("L")
    return im.convert("L")


def _ink_px(im):
    """-> (ink pixels off the page's own ground in either direction, that ground), counted at the page's OWN size (see
    INK_FLOOR_GAP). Bands of rows at a time, so a tall page is never held whole; the ground is taken from the whole page
    first (a small histogram pass) and the count then follows it, which keeps a pale word and a dark one both counted.
    Must run before `_grey`: that drafts a big JPEG down, and a draft is destructive."""
    import numpy as np
    g = _grey_image(im)
    w, h = g.size
    hist = np.zeros(256, dtype=np.float64)
    band = max(1, (4 * 1024 * 1024) // max(1, w))       # ~4 MB a band
    for y0 in range(0, h, band):
        a = np.asarray(g.crop((0, y0, w, min(h, y0 + band))), dtype=np.uint8)
        hist += np.bincount(a.ravel(), minlength=256)
    ground = int(hist.argmax()) if hist.sum() else 255   # the page's own paper level: its most common grey
    n = 0
    for y0 in range(0, h, band):
        a = np.asarray(g.crop((0, y0, w, min(h, y0 + band))), dtype=np.uint8)
        n += int((np.abs(a.astype(np.int16) - ground) > INK_FLOOR_GAP).sum())
    return n, ground


def _rows(a, ground=255):
    """Per-row measures of a grey array: ink share, the number of ink runs, and the longest run of anything that is not
    paper (ink or tone: a panel's border, a picture's edge). All three in one pass over the rows. `ground` = the page's
    own paper level (its most common grey), so a scan on grey stock measures as one on white."""
    import numpy as np
    paper = min(PAPER, int(round(ground * PAPER_REL)))
    ink = a < INK
    solid = a < paper            # ink or tone: everything that is not ground
    rows = a.shape[0]
    ink_share = ink.sum(axis=1).astype(np.float32) / max(1, a.shape[1])
    # runs of solid pixels per row, and the longest one: a diff along the row, then the run lengths between the changes
    diff = np.diff(solid.astype(np.int8), axis=1, prepend=0, append=0)
    starts = np.where(diff == 1)
    ends = np.where(diff == -1)
    runs = np.zeros(rows, dtype=np.int32)             # how many solid runs the row has
    longest = np.zeros(rows, dtype=np.int32)          # its longest solid run
    ink_runs = np.zeros(rows, dtype=np.int32)         # how many ink runs the row has (a line of type: many)
    if len(starts[0]):
        np.add.at(runs, starts[0], 1)
        lengths = ends[1] - starts[1]
        order = np.argsort(-lengths, kind="stable")
        seen = np.zeros(rows, dtype=bool)
        for i in order:                               # the longest run per row (rows with one run are common)
            r = starts[0][i]
            if not seen[r]:
                seen[r] = True
                longest[r] = lengths[i]
            if seen.all():
                break
    idiff = np.diff(ink.astype(np.int8), axis=1, prepend=0, append=0)
    np.add.at(ink_runs, np.where(idiff == 1)[0], 1)
    return ink_share, runs, ink_runs, longest


def measure(im):
    """The measures of one opened page picture, as a dict of plain numbers (a test and the page may read them):
    `share_ink` / `share_paper` / `share_tone` over the downscaled page; `spread` (p99 - p1 of the grey levels, 0-255);
    `lines` (rows of the downscaled page that hold ink); `runs_per_line` (ink runs per such row: many for type, a few for
    a panel's edge); `drawn` (share of rows holding a long run of non-paper: a picture or a panel's border);
    `region` (the largest connected non-paper area's share of the page); `top` (the most common grey level's share);
    `bands` (runs of inked rows or columns, the more numerous direction) and `pitch` (the share of their gaps at an even
    pitch: 1 = a page set on a grid)."""
    import numpy as np
    # The ink floor is counted FIRST, while the page still has its own pixels: `_grey` drafts a big JPEG down (Pillow's
    # DCT scaling), and a draft is destructive -- after it the image object can never be read at its own size again, and a
    # 12 px word would be gone. The ground comes from the same pass.
    ink_px, ground = _ink_px(im)
    a = _grey(im)
    if a.size == 0:
        return {"w": 0, "h": 0, "share_ink": 0.0, "share_paper": 1.0, "share_tone": 0.0, "spread": 0,
                "lines": 0, "runs_per_line": 0.0, "drawn": 0.0, "region": 0.0, "top": 1.0, "ink_px": int(ink_px)}
    hist = np.bincount(a.ravel(), minlength=256).astype(np.float64) / a.size
    ink_share, runs, ink_runs, longest = _rows(a, ground)
    # a percentile from the histogram: the level at which the cumulative share reaches p
    cum = np.cumsum(hist)
    lo = int(np.searchsorted(cum, 0.01))
    hi = int(np.searchsorted(cum, 0.99))
    inked = ink_share > 0.01            # a row with no ink is no line of type
    lines = int(inked.sum())
    runs_per_line = float(ink_runs[inked].mean()) if lines else 0.0
    drawn = float((longest >= LONG_RUN).mean())
    paper_at = min(PAPER, int(round(ground * PAPER_REL)))
    ink = a < INK
    tone = (a >= INK) & (a < paper_at)
    paper = a >= paper_at
    bands, pitch = _bands(ink)
    return {"w": int(a.shape[1]), "h": int(a.shape[0]),
            "share_ink": float(ink.mean()), "share_paper": float(paper.mean()), "share_tone": float(tone.mean()),
            "spread": int(hi - lo), "lines": lines, "runs_per_line": round(runs_per_line, 2), "drawn": round(drawn, 4),
            "bands": bands, "pitch": round(pitch, 3), "ground": ground,
            "region": round(_largest_region(a, paper_at), 4), "top": float(hist.max()),
            # Anything drawn off the page's OWN ground, whichever side of it: a dark page's ground is not ink (a flat black
            # page is blank, not a comic), and a light word on a black or navy slice, or pale lettering on white, is as
            # much a mark as dark ink is. Counted on the page at its OWN size, in bands, not on the WORK array: a short
            # word's strokes are a pixel or two wide, and the downscale that averages them away is exactly what lost the
            # mark (a 12 px "No" on an 800 x 3000 slice: 73 ink pixels at its own size, 14 at WORK -- under the floor).
            # `share_ink`/`ink_px` are what the blank rule reads; a flat page of any level has 0.
            "ink_px": int(ink_px)}


def _bands(ink, axis=None):
    """The ink's bands along one direction and how even their pitch is: the number of runs of inked rows (horizontal
    type) or columns (vertical type), and the share of the gaps between them within TEXT_TOL of their median (1 = a page
    set on an even grid; low = panels, balloons, a picture at any pitch). `axis` left out: the direction that gives more
    bands (a page of vertical Japanese type has more columns than rows, a page of horizontal type more rows). The
    direction chosen is the one whose pitch is the more even of those with TEXT_BANDS bands or more — a line of English
    type is 36 even rows but ~60 uneven columns (the gaps between its letters), so the more numerous direction alone would
    pick the letters. With no direction that full, the one with more bands. A page with fewer than 2 bands is (n, 0.0)."""
    import numpy as np
    def one(ax):
        on = ink.mean(axis=ax) > 0.01
        d = np.diff(on.astype(np.int8), prepend=0, append=0)
        n = int((d == 1).sum())
        if n < 2:
            return n, 0.0
        g = np.diff(np.where(d == 1)[0]).astype(np.float64)
        med = float(np.median(g))
        return n, float((np.abs(g - med) <= med * TEXT_TOL).mean()) if med else 0.0
    if axis is not None:
        return one(axis)
    r, c = one(1), one(0)
    full = [x for x in (r, c) if x[0] >= TEXT_BANDS]
    if full:
        return max(full, key=lambda x: x[1])
    return r if r[0] >= c[0] else c


def _largest_region(a, paper_at=PAPER, max_side=160):
    """The largest connected non-paper area, as a share of the page: drawn art and panel fills are one region, a line of
    type's letters are many small ones. Measured on a grid (at most max_side cells on the long side): fine enough that the
    gaps between letters and between lines of type still separate them (at a coarser grid a page of type's lines merge
    into one block, which would read as a drawn area), coarse enough that a page costs at most ~25 000 cells."""
    import numpy as np
    h, w = a.shape
    f = max(1, int(math.ceil(max(h, w) / float(max_side))))
    hh, ww = (h + f - 1) // f, (w + f - 1) // f
    pad = np.full((hh * f, ww * f), 255, dtype=np.uint8)
    pad[:h, :w] = a
    # a cell is non-paper when at least a third of its pixels are: a thin panel border still marks its cell, while the
    # faint fringe of a letter between two cells does not join two lines of type into one region
    solid = ((pad < paper_at).reshape(hh, f, ww, f).mean(axis=(1, 3)) >= 0.34)
    seen = np.zeros_like(solid, dtype=bool)
    best = 0
    ys, xs = np.nonzero(solid)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        stack = [(y0, x0)]
        seen[y0, x0] = True
        size = 0
        while stack:
            y, x = stack.pop()
            size += 1
            for yy, xx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= yy < hh and 0 <= xx < ww and solid[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        best = max(best, size)
    return best / float(hh * ww) if hh and ww else 0.0


def kind_of(m):
    """The kind of a page from its measures: `blank`, `text` or `comic` (the constants above)."""
    if not m or m.get("w", 0) == 0:
        return BLANK if m else UNKNOWN
    # a page is blank when it is one colour AND holds no ink: `1 - top` is a share of the page, and one word on a tall
    # slice is under it while the page carries a word that must be translated (the ink floor is the ink pixels, not a share)
    if (m["top"] >= BLANK_SHARE and m["spread"] <= BLANK_SPREAD and 1.0 - m["top"] < BLANK_ONE
            and m.get("ink_px", 0) < BLANK_INK):
        return BLANK
    # a page of type: mostly ground, a real amount of ink, set in an even grid of bands (lines or columns), and no drawn
    # area. The bands are what separates it from a comic page that happens to be mostly white: a comic's balloons and
    # panels are a few big blocks at any pitch, not a dozen bands at one even pitch.
    if (m["share_paper"] >= 1.0 - TEXT_INK and m["share_ink"] >= TEXT_INK_MIN and m["ink_px"] >= MIN_INK
            and m["bands"] >= TEXT_BANDS and m["pitch"] >= TEXT_EVEN and m["drawn"] < TEXT_DRAWN):
        return TEXT
    return COMIC


def page_kind(path):
    """One page file -> (kind, measures). A page that cannot be opened is `unknown` with its error: never `text`, so a
    damaged page can neither turn a project into a document nor be skipped as a plain page. The measures come from
    READER when a run set one (the decode child), else from this process."""
    try:
        reader = READER.get()
        if reader is not None:
            m = reader(path)
        else:
            from . import pageformats
            with pageformats.open_page(path) as im:
                m = measure(im)
    except Exception as e:                                            # noqa: BLE001  (any reader failure is "unknown")
        # A run that was stopped is not a verdict on the page: the reader (the decode child) raises its own Stopped, and
        # storing that as `unknown` would make the project's check look answered for good. Re-raised, the run stops and
        # the record is never written as a verdict.
        from .pageimport import Stopped as _ChildStopped
        if isinstance(e, _ChildStopped):
            raise
        return UNKNOWN, {"error": f"{type(e).__name__}: {e}"[:300]}
    if "error" in m:   # the child could not read it: as above, never `text`
        return UNKNOWN, {"error": str(m["error"])[:300]}
    return kind_of(m), m


def every(paths, check=None):
    """{index: (kind, measures)} for every page, for the option: all pages, not just the sample. `check` is called before
    each page (a run's Stop must not wait for the whole project). One page's failure is recorded, not raised."""
    out = {}
    for i, p in enumerate(paths):
        if check:
            check()
        out[i] = page_kind(p)
    return out


def check(paths, sample_pages=None, check=None):
    """A project's verdict from a sample of its pages. `paths` = the page files in reading order. Returns
    {"verdict": "comic" | "document", "pages": {"<n>": kind}, "sampled": [<n>, …], "measures": {"<n>": {...}},
     "n": <project's pages>} — n is 1-based in `pages` / `measures` / `sampled`, as the project's own pages are named.

    A project with no readable page is `unknown` (never `document`). `check` is called before each page, as in `every`."""
    paths = list(paths)
    idx = list(range(len(paths))) if sample_pages is None else [i for i in sample_pages if 0 <= i < len(paths)]
    if sample_pages is None:
        idx = sample(len(paths))
    pages, measures = {}, {}
    for i in idx:
        if check:
            check()
        kind, m = page_kind(paths[i])
        pages[str(i + 1)] = kind
        measures[str(i + 1)] = m
    judged = [k for k in pages.values() if k != UNKNOWN]
    if not judged:
        verdict = UNKNOWN if paths else UNKNOWN
    else:
        verdict = "document" if (sum(1 for k in judged if k == TEXT) / len(judged)) > DOCUMENT else "comic"
    return {"verdict": verdict, "pages": pages, "sampled": [i + 1 for i in idx], "measures": measures, "n": len(paths)}


def plain_pages(kinds, strip=False):
    """The page numbers `skip_plain` leaves out, from {1-based page: kind} -> [page number, …].

    A `blank` page is always left out: it has nothing to translate, whatever the project is.

    A `text` page is left out only when the project is a document. In a project of a scroll strip — the pages were cut from
    one long webtoon picture (`strip`), or the project's other pages read `comic` — a page of even lines is a narration
    slice, part of the story, and leaving it out would keep it in the source language (a webtoon's slice of centred
    narration reads exactly like a page of type: same white ground, same even bands, no art). So a project that is
    anything but a document keeps every `text` page in. A page nobody could judge (`unknown`) stays in too: the person
    asked to skip plain pages, not to guess.

    The rule is about the PROJECT, not one page, because that is the only place the fact lives: one page cannot tell a
    novel's page from a strip's narration slice (measured: both are white ground, even bands, no drawn area — the slices
    and a real page of type give the same measures). What differs is the company the page keeps."""
    pages = sorted(int(n) for n, k in (kinds or {}).items())
    out = [n for n in pages if kinds[str(n)] == BLANK]
    texts = [n for n in pages if kinds[str(n)] == TEXT]
    if not texts:
        return out
    # a blank page says nothing about a project's kind (a scanner's empty back, a cover's inside): only the pages with
    # something on them count, and a project of text pages with blank ones between them is still a document
    typed = [kinds[str(n)] for n in pages if kinds[str(n)] in (TEXT, COMIC)]
    text_share = (sum(1 for k in typed if k == TEXT) / len(typed)) if typed else 0.0
    # the same threshold the project's own verdict uses (`DOCUMENT`): a project that is mostly pages of type is a document
    # and its text pages are what the person asked to skip; in any other company a page of even lines is narration
    document = text_share > DOCUMENT
    if document and not strip:
        out += texts
    return sorted(out)
