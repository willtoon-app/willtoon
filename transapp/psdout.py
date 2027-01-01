# SPDX-License-Identifier: AGPL-3.0-only
"""A project's page as a layered PSD (PSB when a side passes 30 000 px), with PhotoshopAPI 0.9.1.

Picture layers, and — with `text_layers=True` — one live text layer per horizontal balloon (step 3). The layers are
stored BOTTOM TO TOP, which is the order the file holds and the order a layer editor paints:

    original     the source page, as stored
    cleaned      the erased page, as stored
    <line id>    one group per line the page SHOWS — a balloon, a caption / sign or a sound effect — named by that
                 line's own id as the page prints it, holding one picture layer named the same: the finished page's box
                 at that line's place, transparent outside the line's own area. The groups run in the page's reading
                 order, the first line read at the TOP of the layers panel. With `text_layers`, a horizontal balloon's
                 group ALSO holds a LIVE TEXT LAYER named by the same id, BELOW the picture: the picture is visible and
                 the type layer starts hidden, so the file opens looking like the app's own page. `n` is the unit's own
                 id — the number the page prints and `edit_many` takes — not a count of the balloons
    drawing …    the page's 🎨 drawing layers, when the project has any, ON TOP of the lettering in `draw.flatten`'s
                 order (multiply, overlay, frames): the reader's page is the lettered page with the drawings over it

**Editable text layers (`text_layers=True`).** Each horizontal balloon's group gets one Photoshop type layer carrying the
translation, the letterer's own line breaks as hard returns, the size the letterer set, the font's PostScript name, the
box the letters were set in, and the colour the letterer actually painted (read from the lettered page: white letters on
a dark balloon come out white).

**What the file opens as.** The picture layer is visible and the type layer hidden, in that order in the group, so the
file shows the lettering as the app drew it, with no font needed and no reflow. To edit a line, show that balloon's text
layer and hide the picture beside it. PhotoshopAPI 0.9.1's `TextLayer_8bit` takes no pixels, and Photopea shows such a
type layer as nothing at all when it is switched on, so `_text_pixels` gives it the letters of its line's picture, as
Photoshop's own files store a type layer: the words are there at once, and an editor draws them anew when they are edited.

What stays a picture layer, and why:
  * a VERTICAL line (ja vertical): a vertical type layer is the one shape that could not be proven safe here — a
    PhotoshopAPI vertical layer reads back as `Vrtc` with its text and font intact, but there is no Photoshop on this PC,
    and the library's own notes warn that a vertical layer can produce a file Photoshop refuses to open. The picture
    layer stays visible, exactly as step 2 wrote it;
  * a caption or a sound effect outside a balloon: a text box is placed against artwork it cannot see;
  * a line kept as drawn: there is no new text to make editable;

An outlined line is not one of them: the app draws its outline as a raster halo around the glyphs and keeps no outline
field a writer could read, so an outlined horizontal balloon line gets its type layer like any other, carrying the fill
colour only (no stroke effect); the outline itself is in the lettered picture above it.

**Not proven without Photoshop.** Nothing here can be rendered by the editor that defines the format, so the one
question that decides whether these layers are usable — does a type layer **reflow** as the app lettered it when
Photoshop opens the file — cannot be answered here and is not claimed. What is proven is the data: the text, the breaks,
the size, the font name, the box and the colour, checked against the letterer's own files. Expect Photoshop's "some text
layers need to be updated" prompt (this file was not written by Photoshop); whether answering it keeps the lettering is
also unproven.
psd-tools' own accessors do not reach the data: `PSDImage.open` logs "Failed to read engine data" (its tokenizer refuses
the `<<>>` a writer emits for an empty dictionary) and `TypeLayer.engine_dict` then hands back an EMPTY dict, so
`font_names` is `[]` and `text_type` is `None` on every file written here — silently, since nothing raises. The font, size
and orientation are therefore read from the raw `TySh` block (the font from `/FontSet`, the size from `/FontSize`, the
orientation from the `/Ornt` enumerator), which is what this repo's test reader does.

**Every layer name comes back with a trailing NUL** (`'balloon 1\x00'`). It is PhotoshopAPI's, not the format's: the
tag is `luni`, a UTF-16 string whose length field already counts its characters, and psd-tools — which reads Photoshop's
own files — writes that string with no terminator. `psd_tools` shows the record's own 8-bit name clean (`'balloon 1'`)
and only the Unicode name with the NUL. It is left as it is because the library offers no clean way to remove it: the
`name` property is a getter (its setter is in the stub but the binding raises `TypeError`), and the constructor appends
the NUL whatever the argument is, so taking it off would mean patching the finished file's bytes.

**A type layer's rectangle** is the box the letters were set in, placed on the canvas (PhotoshopAPI is given the layer's
size and centre, so the layer carries real bounds). Without that it wrote no bounds at all and every type layer read
back as `(0, 0, 0, 0)`. The text itself is anchored at that box's top-left.

8-bit RGB, the page's size exactly. Nothing is scaled.

**The merged composite.** PhotoshopAPI 0.9.1 writes layer data but leaves the file's merged-image section empty: a
reader that only looks at the composite (psd-tools `composite()`, `convert file.psd[0]`, most thumbnails) sees black.
So after writing, the merged section is rewritten here with the page the READER sees — out.png when the page has no
drawings, `draw.flatten`'s page (out.png with the 🎨 layers over it) when it has them — RLE encoded by psd-tools' own
encoder, which is what Adobe writes. The layer data is not touched.
That is also why `psd_tools` is imported here: not to write the file, but to encode that one section correctly.
"""
import io
import json
import math
import os
import re
import shutil
import sys

import numpy as np
from PIL import Image

from . import line_looks
from . import pageformats
from .download import PAGE_EXT, PAGE_MP   # the files a page's original may be stored as; a page's megapixels

# the two limits the format itself has (Photoshop's own): a PSD side and a PSB side
PSD_MAX = 30000
PSB_MAX = 300000
# what is no character (half a surrogate pair, U+FFFE / U+FFFF): left out of a type layer, as the script export leaves it
# out (script._NOT_A_CHAR); PhotoshopAPI refuses a string that holds one, and one such code point must not fail the page
_NOT_A_CHAR = re.compile("[\ud800-\udfff\ufffe\uffff]")

# A layer name PhotoshopAPI can write: it stores each name as a Pascal string in luni, so it must have no control
# character (a NUL would end the name early for one reader and not another) and fit 254 bytes of UTF-8.
NAME_MAX = 200


def _dict(v):
    """A project JSON value as a dict: a damaged or hand-edited file can hold a string, number, bool or list, which reads
    as nothing recorded."""
    return v if isinstance(v, dict) else {}


def _name_ok(text):
    """Whether `text` is a layer name PhotoshopAPI can write: short printable text, no control character."""
    if not text or len(text.encode("utf-8")) > NAME_MAX:
        return False
    return all(ch.isprintable() and ch not in "\x00" for ch in text)


ORIGINAL = "original"
CLEANED = "cleaned"
DRAWING = "drawing"


class Missing(Exception):
    """A library the export imports is not installed: the download cannot be made on this machine, and telling the
    person to install something is the only useful answer (it is not a 404 — the project is there)."""

    status = 501
    code = "missing_library"

    def __init__(self, module, need):
        self.module = module
        self.need = need
        super().__init__(need)


class BadPage(Exception):
    """The page cannot be written as a layered file at all (a side past the format's own limit, a line whose id cannot
    name a layer): the project and the page exist, so this is not a 404 — the route answers 400 with `code`, as it does
    for the other refusals about the request's own content."""

    status = 400
    code = "too_big"

    def __init__(self, message, code=None):
        if code:
            self.code = code
        super().__init__(message)


def _photoshop_api():
    """The writing library, or `Missing` when it is not installed: the route answers 501 naming what to install."""
    try:
        import photoshopapi
        return photoshopapi
    except Exception:                                    # noqa: BLE001  (any import failure is "not installed")
        raise Missing("photoshopapi", "the layered PSD / PSB export needs the PhotoshopAPI package: run ./install.sh "
                                      "(or python tools/install.py --deps) on the machine running the app") from None


def is_psb(width, height):
    """A PSD holds a side up to 30 000 px; past that the same layers go into a PSB."""
    return width > PSD_MAX or height > PSD_MAX


def suffix(width, height):
    """".psb" or ".psd" for a page of this size."""
    return ".psb" if is_psb(width, height) else ".psd"


def _src_file(jobs, jid, page):
    """The page's stored original. A page is kept as it came (src/001.jpg, .webp, .png, …: CONTRACT §2), so its file is
    looked up by the page's name and never assumed to be a PNG."""
    folder = jobs.path(jid, "src")
    for f in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(f)
        if stem == page and ext.lower() in PAGE_EXT:
            return os.path.join(folder, f)
    raise FileNotFoundError(f"the page {page} has no stored original")


def _as_rgb(im):
    """A decoded page as RGB, what is transparent in it on white: the letterer's own reading of a page
    (worker/common.load_rgb), so the `original` layer is the picture the page was made from."""
    if im.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        # 16-bit grey (a page of a project made before the import decoded such pages): scaled to 8 bits; Pillow's own
        # convert clips every value over 255 to white
        a = np.clip(np.asarray(im), 0, 65535).astype(np.uint32)
        im = Image.fromarray(((a * 255 + 32767) // 65535).astype(np.uint8), "L")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        im = Image.alpha_composite(Image.new("RGBA", im.size, (255, 255, 255, 255)), im)
    return im.convert("RGB")


def _rgb(page):
    """A page picture as the three 8-bit channels PhotoshopAPI takes: {0: R, 1: G, 2: B}, each (height, width).

    The channels are **views** of one array, not three fresh copies: for a 800 x 60 000 strip three copies would be another
    137 MB, and PhotoshopAPI makes its own contiguous copy of each channel anyway. A picture that is not RGB is converted
    once here (and the caller frees the original)."""
    a = np.asarray(page if page.mode == "RGB" else page.convert("RGB"), dtype=np.uint8)
    return {0: a[..., 0], 1: a[..., 1], 2: a[..., 2]}


def _alpha(page):
    """A picture's alpha, as the 8-bit mask channel a PSD layer takes (255 = shown)."""
    if page.mode != "RGBA":
        page = page.convert("RGBA")
    return np.ascontiguousarray(np.asarray(page, dtype=np.uint8)[..., 3])


def _channels_from_png(path, height, band=2048, into=None):
    """A page's three channel arrays for PhotoshopAPI, filled a band at a time through `_png_bands`.

    This is the difference between a long strip costing one page's memory and costing several: PIL decodes a 800 x 60 000
    page to a 137 MB buffer, and numpy's conversion adds a second copy of it before PhotoshopAPI makes a third. Reading the
    PNG in bands and filling three arrays directly keeps one page's worth (and the band decoder's own 30 MB or so)."""
    with pageformats.open_page(path) as im:
        width, page_h = im.size
    if page_h != height:
        raise ValueError(f"the page is {page_h} rows and the file says {height}")
    planes = [p if (p is not None and p.shape == (height, width)) else np.empty((height, width), dtype=np.uint8)
              for p in (into or (None, None, None))]
    y = 0
    for rows, count in _png_bands(path, height, band):
        for c in range(3):
            planes[c][y:y + count] = rows[..., c]
        y += count
        del rows
    if y != height:
        raise ValueError(f"the page is {y} rows and the file says {height}")
    return {0: planes[0], 1: planes[1], 2: planes[2]}


def _merged_section(path, page_path, band=2048):
    """Rewrite the file's merged-image section with the page's finished picture, so a composite reader sees the page.

    PhotoshopAPI leaves that section black; the layer data it wrote is left exactly as it is. The page is read a band at a
    time (see `_png_bands`), so a long page is never held whole."""
    return _merged_write(path, _png_bands(page_path, _height_of(path), band))


def _psd_tools():
    """psd-tools, or `Missing` naming it: it reads the written file back to rewrite its composite."""
    try:
        from psd_tools import PSDImage
        from psd_tools.constants import Compression
        return PSDImage, Compression
    except Exception:                                    # noqa: BLE001  (any import failure is "not installed")
        raise Missing("psd_tools", "the layered PSD / PSB export needs the psd-tools package: run ./install.sh "
                                   "(or python tools/install.py --deps) on the machine running the app") from None


def _height_of(path):
    """The canvas height the written PSD/PSB declares."""
    PSDImage, _c = _psd_tools()
    with open(path, "rb") as f:
        return PSDImage.open(f).height


def _text_pixels(rec):
    """Give every type layer of the read file `rec` the rectangle and the pixels of the picture above it in its group: the
    same line, the same letters (`write_page` puts the two in that order). A file without type layers stays as it is."""
    info = rec.layer_and_mask_information.layer_info
    recs, data = info.layer_records, info.channel_image_data
    for i, r in enumerate(recs):
        if b"TySh" in r.tagged_blocks and not r.channel_info:
            up = recs[i + 1]
            r.top, r.left, r.bottom, r.right = up.top, up.left, up.bottom, up.right
            r.channel_info, data[i] = up.channel_info, data[i + 1]


def _merged_write(path, bands):
    """Replace the merged-image section of the PSD/PSB at `path` with the RGB bands `bands` yields, RLE-encoded.

    The encoded rows are STREAMED to three temporary files beside the output, so a long strip's RLE body is never held in
    memory; the row-count table is small and is kept. The parts are then written in one pass, because the merged section
    holds R's rows, then G's, then B's, and joining them into one bytes object would copy every byte again. RLE is row-wise
    for an 8-bit RGB file, so bands are independent in their *body*; only the row-count table at the front covers the whole
    image, and it is written once at the end."""
    PSDImage, Compression = _psd_tools()
    with open(path, "rb") as f:
        psd = PSDImage.open(f)
        rec = psd._record
        _text_pixels(rec)
        w, h = rec.header.width, rec.header.height
        sizes = [[], [], []]
        written_rows = 0
        body_paths = [path + f".rle{c}" for c in range(3)]
        try:
            fhs = [open(bp, "wb") for bp in body_paths]
            try:
                for rgb_band, count in bands:
                    rows = _rle_rows(rgb_band, count)
                    for c in range(3):
                        fhs[c].write(rows[c][0])
                        sizes[c].extend(rows[c][1])
                    written_rows += count
                    del rgb_band, rows
            finally:
                for fh in fhs:
                    fh.close()
            if written_rows != h:
                raise ValueError(f"the page is {written_rows} rows and the file is {h}")
            rec.image_data.compression = Compression.RLE
            rec.image_data.data = b""
            tmp = path + ".tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(rec.header.tobytes())
                    f.write(rec.color_mode_data.tobytes())
                    f.write(rec.image_resources.tobytes(encoding="macroman"))
                    f.write(rec.layer_and_mask_information.tobytes(encoding="macroman", version=rec.header.version))
                    f.write(_u16(rec.image_data.compression.value))
                    f.write(_rle_table(sizes[0] + sizes[1] + sizes[2], rec.header.version))
                    for bp in body_paths:
                        with open(bp, "rb") as rf:
                            shutil.copyfileobj(rf, f, 1 << 20)
                os.replace(tmp, path)
            except BaseException:
                try:
                    os.remove(tmp)      # (a half-written .tmp must not be left beside the file)
                except OSError:
                    pass
                raise
        finally:
            for bp in body_paths:
                try:
                    os.remove(bp)
                except OSError:
                    pass


# A page up to this many PIXELS is decoded by Pillow in one go: its C decoder is 60x faster than the row decoder below (a
# 2000 x 3000 page: 0.08 s against 3 s a pass). Past it (a strip: 800 x 60 000 is 48 MP, 144 MB of RGB) the row decoder is
# used, so a long page costs one band rather than all its pixels — the strip case is exactly why it exists. The bound is a
# memory choice, not a time one: 18 MP is 54 MB of RGB, and a project's pages are 1.5 – 8 MP.
# up to the page limit a page is decoded whole (192 MB at most, about a second); the row decoder below, in Python, needs
# minutes for a long strip and is left for a page over it (limits.max_page_mp raised by hand)
PILLOW_MAX_PX = PAGE_MP * 1_000_000


def _png_bands(path, height, band):
    """(a band of rows as a (rows, width, 3) uint8 array, how many rows) in order, for an 8-bit RGB PNG.

    A page up to PILLOW_MAX_PX is decoded by Pillow in one go; each band is turned to RGB as it is handed out, so the
    decoded page is the only whole copy. A longer page is decoded as a
    stream — the IHDR for the size, then the IDAT bytes through one zlib object — so only one band's rows are ever held.
    A file that is not plain 8-bit RGB is handed to Pillow whole in either case: such a page is small in practice.

    The stream branch undoes the PNG filters with numpy where they are a running sum (Up is a vector add of the row above,
    Sub a cumulative sum along the row) and with a Python loop only for the two that need the byte being written a step
    earlier (Average and Paeth). The decompressed bytes sit in one bytearray walked with an OFFSET; re-slicing a band-sized
    buffer after every row copied the whole buffer per row, which was half the old cost."""
    with pageformats.open_page(path) as probe:
        width, page_h = probe.size
        fmt, mode = probe.format, probe.mode
    if page_h != height:
        raise ValueError(f"the page is {page_h} rows and the file says {height}")
    if width * height <= PILLOW_MAX_PX or fmt != "PNG" or mode != "RGB":
        with pageformats.open_page(path) as im:
            for y in range(0, height, band):
                rows = min(band, height - y)
                yield np.asarray(_as_rgb(im.crop((0, y, width, y + rows))), dtype=np.uint8), rows
        return

    import struct
    import zlib

    with open(path, "rb") as f:
        head = f.read(33)
        if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
            raise ValueError("the page is not a PNG")
        w, h, depth, ctype, _comp, _filt, interlace = struct.unpack(">IIBBBBB", head[16:29])
        if (depth, ctype, interlace) != (8, 2, 0) or h != height:
            with Image.open(path) as im:
                a = np.asarray(im.convert("RGB"), dtype=np.uint8)
            for y in range(0, h, band):
                yield a[y:y + band], min(band, h - y)
            return
        idat = bytearray()
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            ln = struct.unpack(">I", hdr[:4])[0]
            typ = hdr[4:8]
            body = f.read(ln)
            f.read(4)                      # the chunk's CRC
            if typ == b"IDAT":
                idat += body
            elif typ == b"IEND":
                break

    row_bytes = w * 3
    dec = zlib.decompressobj()
    src = bytes(idat)     # the compressed stream is small even for a long strip; the DECOMPRESSED bytes are the cost
    idat = None
    rows = bytearray()
    have = 0
    prev = None              # the row above the next one, as a uint8 array (a copy: the band's rows are handed out)
    y = 0
    while y < h:
        need = row_bytes + 1
        want = row_bytes * min(band, h - y) + need
        while have < need:
            more = dec.decompress(src, want - have)
            src = dec.unconsumed_tail      # the standard idiom: what this call did not take is fed next time
            rows += more
            have += len(more)
            if not more and not src and have < need:
                raise ValueError("the page's PNG ends before its last row")
        count = min(band, h - y, have // need)
        out = np.empty((count, w, 3), dtype=np.uint8)
        pos = 0
        for k in range(count):
            row = out[k].reshape(-1)          # our own buffer: the unfiltered bytes land straight in the band
            row[:] = np.frombuffer(rows, dtype=np.uint8, count=row_bytes, offset=pos + 1)
            _unfilter_np(rows[pos], row, prev, 3)
            prev = row.copy()
            pos += need
        del rows[:pos]
        have -= pos
        y += count
        yield out, count


def _unfilter_np(ftype, row, prev, bpp):
    """Undo one PNG row filter in place, with numpy where the filter is a running sum (0 none, 1 sub, 2 up, 3 average,
    4 paeth) — `row` is a uint8 array of the row, `prev` the row above already undone (or None)."""
    n = row.size
    if ftype == 0:
        return
    if ftype == 1:                                        # Sub: a cumulative sum per byte lane
        lanes = row.reshape(-1, bpp).astype(np.uint32)
        np.cumsum(lanes, axis=0, out=lanes)
        np.bitwise_and(lanes, 0xFF, out=lanes)
        row[:] = lanes.astype(np.uint8).reshape(-1)
        return
    if ftype == 2:                                        # Up: the row above, added
        if prev is not None:
            row += prev
        return
    if ftype == 3:
        for i in range(n):
            left = row[i - bpp] if i >= bpp else 0
            up = prev[i] if prev is not None else 0
            row[i] = (int(row[i]) + ((int(left) + int(up)) >> 1)) & 0xFF
    elif ftype == 4:
        for i in range(n):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i] if prev is not None else 0
            c = prev[i - bpp] if (prev is not None and i >= bpp) else 0
            p = int(a) + int(b) - int(c)
            pa, pb, pc = abs(p - int(a)), abs(p - int(b)), abs(p - int(c))
            pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
            row[i] = (int(row[i]) + int(pred)) & 0xFF
    else:
        raise ValueError(f"the page's PNG has an unknown row filter ({ftype})")


def _rle_rows(rgb, rows):
    """Each channel's rows as their PackBits bodies: [(one bytearray of every row, [each row's length]), …] per channel.

    psd-tools ships a COMPILED PackBits encoder (`psd_tools.compression._rle`, a Cython build): it encodes a row in about a
    hundredth of the time the pure-Python `rle.encode` takes (0.5 s against 38 s for a 800 x 60 000 strip's three
    channels), and the bytes are the same codec. The pure-Python module is the fallback when the compiled one is missing
    (a source install without a C compiler); the file it makes is the same, only slower."""
    try:
        from psd_tools.compression import _rle as fast
        encode = fast.encode
    except Exception:                                      # noqa: BLE001  (a build without the compiled module)
        from psd_tools.compression import rle
        encode = rle.encode
    a = np.asarray(rgb, dtype=np.uint8)
    out = []
    for c in range(3):
        plane = np.ascontiguousarray(a[..., c])   # a view of the band, contiguous (no third of the band copied)
        body = bytearray()
        sizes = []
        for y in range(rows):
            enc = encode(memoryview(plane[y]))     # the row's own bytes, no copy first
            body += enc
            sizes.append(len(enc))
        out.append((body, sizes))
        del plane
    return out


def _u16(value):
    """A 16-bit big-endian field (the compression word)."""
    return value.to_bytes(2, "big")


def _rle_table(sizes, version):
    """The whole-image row-count table: BIG-endian, as the format has it.

    The PSD table holds a 16-bit count a row and the PSB one 32 bits, so a PSD row whose RLE body is over 65 535 bytes
    cannot be written. It is checked **before** the array is built: `array` raises OverflowError of its own for a value
    that does not fit, which would reach the person as an unexplained 500 instead of this sentence."""
    import array
    if version == 1 and any(c > 0xFFFF for c in sizes):
        raise BadPage("a row of this page does not fit the PSD row table (over 65 535 bytes of RLE); save it as a PSB",
                      code="too_big")
    counts = array.array(("H", "I")[version - 1], sizes)
    if sys.byteorder == "little":
        counts.byteswap()
    return counts.tobytes()


def _rle_section(sizes, body, version):
    """A merged-image section's body bytes, table included (kept for the tests, which compare against psd-tools)."""
    return _rle_table(sizes, version) + bytes(body)


# The page's 🎨 drawing parts, BOTTOM TO TOP, as draw.flatten paints them: `mul` first (multiplied onto the page), then
# `top` over it, then `frames` over that.
DRAW_PARTS = (("mul", "multiply", "multiply"), ("top", "overlay", "normal"), ("frames", "frames", "normal"))


def _draw_layers(jobs, jid, page, width, height):
    """The page's 🎨 drawing layers as (name, RGBA picture, x, y, blend) bottom to top. A project without drawings gives
    none, and a drawing of another page size is left out — exactly as the .cbz download leaves such a page unflattened.

    Each part keeps its own ALPHA (it is transparent where nothing was drawn) and the blend draw.flatten gives it, so a
    layer editor painting the layers sees the page the reader sees. The pictures are RGBA as stored; the alpha is written
    as the layer's transparency channel by `_add`."""
    from . import draw as draw_mod
    if not getattr(jobs, "drawings", False):
        return []
    try:
        meta, parts = draw_mod.load(jobs.path(jid), page)
    except Exception:
        return []
    if not meta or not parts or [meta.get("w"), meta.get("h")] != [width, height]:
        return []
    out = []
    for key, label, blend in DRAW_PARTS:
        if key in parts:
            with Image.open(io.BytesIO(parts[key])) as im:
                im.load()
                out.append((f"{DRAWING} {label}", im if im.mode == "RGBA" else im.convert("RGBA"), 0, 0, blend))
    return out


def _draw_flat(jobs, jid, page, width, height, out_path):
    """`draw.flatten_bands`' source when the page has drawings of its size, else None: the page the READER sees (out.png
    with the 🎨 layers over it), yielded a band of rows at a time so the composite is never held whole — which is what
    `draw.flatten` costs, because it builds the flattened page's PNG bytes after the canvas (a second full page)."""
    from . import draw as draw_mod
    if not getattr(jobs, "drawings", False):
        return None
    try:
        meta, parts = draw_mod.load(jobs.path(jid), page)
    except Exception:                                    # noqa: BLE001  (a damaged layer file: the page as lettered)
        return None
    if not meta or not parts or [meta.get("w"), meta.get("h")] != [width, height]:
        return None
    return draw_mod.flatten_bands(out_path, parts.get("mul"), parts.get("top"), parts.get("frames"))


def _changed(boxes, dest, clean_path, size, band):
    """{line id: which pixels of its box the lettering changed (the finished page against the cleaned one)}; {} without a
    cleaned page of the same size. Read a band at a time, as the boxes are."""
    if not os.path.isfile(clean_path):
        return {}
    with Image.open(clean_path) as fin:
        if fin.size != size:
            return {}
    ink = {b[0]: np.zeros(dest[b[0]].shape[:2], dtype=bool) for b in boxes}
    y = 0
    for rgb_band, count in _png_bands(clean_path, size[1], band):
        for uid, x0, y0, x1, y1, _kind in boxes:
            lo, hi = max(y0, y), min(y1, y + count)
            if hi > lo:
                ink[uid][lo - y0:hi - y0] = (dest[uid][lo - y0:hi - y0] != rgb_band[lo - y:hi - y, x0:x1]).any(axis=2)
        y += count
        del rgb_band
    return ink


def _line_picture(rgb, ink):
    """A line's box as an RGBA picture, transparent where the lettering changed nothing: moving the layer moves the
    letters, not a rectangle of artwork, and painted over the cleaned page it gives the finished one. A box where nothing
    changed (a line kept as drawn), or without a cleaned page, stays whole."""
    im = Image.fromarray(rgb, "RGB").convert("RGBA")
    if ink is not None and ink.any():
        im.putalpha(Image.fromarray(np.where(ink, 255, 0).astype(np.uint8), "L"))
    return im


def _lines(jobs, jid, page, out_path, band=2048):
    """[(the line's own id, the finished page's box at the line's place as an RGBA picture, x, y, kind)] for every line the
    page SHOWS, in the page's READING order — a balloon, a caption / sign, or a sound effect.

    The id is the number the page prints and the script's `balloon` column carries (the unit's id), not a running count:
    `script.py` writes exactly that number, so the group is named as the person reads it. A caption or a sound is
    lettered on the page too, so it gets a group as well (`_balloons` used to give one only to lines with `bubble`, which
    left every caption and sound in no layer at all).

    The layer is the finished page's box at the line's place (see-through where the lettering changed nothing:
    `_line_picture`), not a page-sized picture transparent almost everywhere: that
    keeps a page with many lines small in memory and in the file. The boxes are cut **straight from the stored file, a band
    at a time**, so a long strip is never held whole just to read its lines' boxes. A line with no area is skipped, and so
    is an emptied one (no text, not kept as drawn): the page shows nothing there."""
    detail_page = None
    for p in jobs.detail(jid)["pages"]:
        if p.get("name") == page:
            detail_page = p
            break
    if detail_page is None or not os.path.isfile(out_path):
        return []
    with Image.open(out_path) as fin:
        width, height = fin.size
    boxes = []
    for u in detail_page.get("units") or []:
        uid = u.get("id")
        if uid is None:
            continue
        name = str(uid)
        if not _name_ok(name):
            # a line whose number is not short printable text (an over-long id, or one holding a NUL): PhotoshopAPI writes
            # the name as UTF-16 into luni and either raises or writes a name cut at the NUL, so it is refused here, with
            # the writer's own sentence (the route answers it as 400, not 404)
            raise BadPage(f"the page's line {name[:40]!r} cannot name a Photoshop layer: a layer name is text without "
                          f"control characters and at most {NAME_MAX} bytes long", code="bad_line")
        if isinstance(u.get("tr"), str) and not u["tr"].strip() and not u.get("keep"):
            continue
        area = u.get("area") or u.get("bbox")
        if not area:
            continue
        try:
            x0, y0, x1, y1 = (int(round(float(v))) for v in area)
        except (TypeError, ValueError, OverflowError):
            continue                                  # a damaged rectangle (detail() gives none; a layout's bbox might)
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(width, x1), min(height, y1)
        if x1 <= x0 or y1 <= y0:
            continue
        kind = "sfx" if u.get("kind") == "sfx" else ("balloon" if u.get("bubble") else "text")
        boxes.append((str(uid), x0, y0, x1, y1, kind))
    if not boxes:
        return []
    # one pass over the rows, keeping only what falls inside a box
    dest = {b[0]: np.empty((b[4] - b[2], b[3] - b[1], 3), dtype=np.uint8) for b in boxes}
    y = 0
    for rgb_band, count in _png_bands(out_path, height, band):
        for uid, x0, y0, x1, y1, _kind in boxes:
            lo, hi = max(y0, y), min(y1, y + count)
            if hi > lo:
                dest[uid][lo - y0:hi - y0] = rgb_band[lo - y:hi - y, x0:x1]
        y += count
        del rgb_band
    # in the page's READING order — the order the layout holds its units in (`build_units` numbers them so), never id
    # order: ids are numbers the page prints, and on a page read right to left or bottom up they do not run in order
    ink = _changed(boxes, dest, jobs.path(jid, "clean", page + ".png"), (width, height), band)
    return [(uid, _line_picture(dest[uid], ink.get(uid)), x0, y0, kind)
            for uid, x0, y0, x1, y1, kind in boxes]


def _page_layer(api, name, path, width, height, planes):
    """A whole-page layer, its channels read in bands into the shared arrays: PhotoshopAPI makes its own copy, so the arrays
    are refilled for the next page instead of a second set being allocated (a strip's three channels are 137 MB — a second
    set would be another 137 MB for nothing).

    pos_x / pos_y are the layer's CENTRE on the canvas (PhotoshopAPI: `center_x = 0` is perfectly centred), so a
    whole-page layer must be centred at width / 2, height / 2 — leaving them out put the layer's centre on the canvas
    corner and moved the page's bottom-right quarter into the top-left (the whole page off by half a page, up and left)."""
    got = _channels_from_png(path, height, into=planes)
    planes[0], planes[1], planes[2] = got[0], got[1], got[2]
    return api.ImageLayer_8bit(image_data={0: planes[0], 1: planes[1], 2: planes[2]},
                               layer_name=name, width=int(width), height=int(height),
                               pos_x=float(width) / 2.0, pos_y=float(height) / 2.0)


# ---------------------------------------------------------------- step 3: live text layers
def postscript_name(path, face=0):
    """The font's PostScript name (name ID 6), the name a PSD type layer must carry for Photoshop to find the font.

    `path` is the font file, `face` its index in a collection. -> (name, None) or (None, the reason it has none), so the
    caller can fall back to the family name and say so rather than writing a layer with no font at all."""
    try:
        from fontTools.ttLib import TTFont
    except Exception:
        return None, "fontTools is not installed"
    try:
        f = TTFont(path, fontNumber=int(face or 0), lazy=True)
    except Exception as e:
        return None, f"the font file cannot be read ({type(e).__name__})"
    try:
        name = f["name"]
        for want in (6, 4, 1):        # the PostScript name, then the full name, then the family
            for rec in name.names:
                if rec.nameID == want:
                    v = rec.toUnicode()
                    if v and want == 6:
                        return v, None
                    if v:
                        return None, f"the font has no PostScript name (its name ID {want} is {v!r})"
    except Exception as e:
        return None, f"the font's name table cannot be read ({type(e).__name__})"
    finally:
        try:
            f.close()
        except Exception:
            pass
    return None, "the font has no PostScript name"


def _ink_of(jobs, jid, page, u, r):
    """The colour the LETTERER actually painted this piece's letters, read from the project's own finished picture.

    `out/<page>_fit.json` records the size, the lines and the area but not the fill, and the fill is decided per piece
    against the artwork: `typeset` takes the balloon's own paper's brightness and paints dark letters on light paper or
    white letters (with a dark outline) on dark paper, and outside a balloon it keeps the source's own tint. So the one
    honest source is the lettered page itself: the pixels inside the piece's own area that are furthest from that area's
    paper colour are the letters, and their median is the fill.

    -> {"colour": [r, g, b, 1.0], "colour_source": "the lettered page"} or {"colour": [0,0,0,1.0],
    "colour_source": "black (the lettered page could not be read)"} — black is the letterer's own choice on light paper,
    so the fallback is never a contradiction, and the caller can say which one it got."""
    black = {"colour": [0.0, 0.0, 0.0, 1.0], "colour_source": "black (the lettered page could not be read)"}
    try:
        with Image.open(jobs.path(jid, "out", page + ".png")) as im:
            x0, y0, x1, y1 = [int(round(v)) for v in (r.get("area") or u.get("area") or u.get("bbox"))]
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(im.width, x1), min(im.height, y1)
            if x1 <= x0 or y1 <= y0:
                return black
            crop = np.asarray(im.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.int16).reshape(-1, 3)
    except Exception:
        return black
    if not len(crop):
        return black
    # the paper is what most of the crop is; the letters are what is furthest from it
    paper = np.median(crop, axis=0)
    far = np.abs(crop - paper).sum(axis=1)
    ink = crop[far >= np.percentile(far, 99.0)]
    if not len(ink):
        return black
    rgb = np.median(ink, axis=0)
    return {"colour": [round(float(v) / 255.0, 6) for v in rgb] + [1.0],
            "colour_source": "the lettered page"}


def text_layer_data(jobs, jid, page, fit=None):
    """The horizontal balloons of a page as the data a type layer needs -> [{...}] in the page's order.

    Everything comes from what the letterer itself produced: the translation (`trans/<page>.json`), the size it set the
    line at and the rectangle its letters were set in (`out/<page>_fit.json`), the font key, and the balloon's box. The
    line breaks are the letterer's own, so Photoshop shows the line the app lettered rather than re-flowing it.

    Only `bubble` units get a type layer: a caption or a sound effect outside a balloon is set against artwork, where a
    text box cannot know what is behind it. A vertical line is left out too — a vertical type layer is the one shape a
    round trip could not prove safe here (see the report), so it keeps its picture layer."""
    fit = _dict(fit)
    with open(jobs.path(jid, "layout", page + ".json"), encoding="utf-8") as f:
        lay = _dict(json.load(f))
    try:
        with open(jobs.path(jid, "trans", page + ".json"), encoding="utf-8") as f:
            tr = _dict(_dict(json.load(f)).get("units"))
    except (OSError, ValueError):
        tr = {}
    try:
        opts = (jobs.read(jid) or {}).get("options") or {}
    except (AttributeError, OSError):
        opts = {}
    dst = opts.get("dst") or "en"
    try:
        from . import langs as langs_mod
        from .worker import fonts as fonts_mod
    except Exception:
        fonts_mod, langs_mod = None, None
    default_font, offered = None, ()
    if langs_mod is not None:
        try:
            own, offered = opts.get("font"), langs_mod.target(dst).fonts
            default_font = own if own in offered else langs_mod.default_font(dst)   # (the project's, else the language's)
        except Exception:
            default_font = None
    out, held = [], {}                                # (held: the page's masks and cleaned picture, read once)
    for u in lay.get("units") or []:
        if u.get("bubble") is None:
            continue                                  # captions / sfx: never a text box (see above)
        t = tr.get(str(u.get("id"))) or {}
        if t.get("keep"):
            continue                                  # kept as drawn: there is no new text to make editable
        text = (t.get("tr") or "").strip()
        try:
            from .worker import typeset
            text = typeset.strip_tag(text).strip()    # (a tag the translator left in is never lettered)
        except Exception:
            pass
        if not text:
            continue
        if opts.get("caps"):
            text = text.upper()                       # (the letterer does: else the words change as soon as they are edited)
        r = fit.get(str(u.get("id"))) or fit.get(u.get("id")) or {}
        if not isinstance(r, dict):
            continue                                  # a damaged fit entry (not an object): the picture layer stays
        if (r.get("dir") or "h") != "h":
            continue                                  # vertical: picture layer only
        try:
            size = float(r.get("size") or 0) or None
            area = r.get("area") or u.get("area") or u.get("bbox")
            x0, y0, x1, y1 = [float(v) for v in area] if area else (0.0, 0.0, 0.0, 0.0)
        except (TypeError, ValueError):
            continue                                  # a damaged fit report: the picture layer stays
        # a fit report from a damaged or hand-edited out/<page>_fit.json can name any rectangle or size: the box is kept
        # on the page (the letterer's own areas always are), and one that is not a number, has no room or a size larger
        # than the page is treated as nothing recorded
        pw, ph = float(lay.get("w") or 0), float(lay.get("h") or 0)
        if pw > 0 and ph > 0 and all(map(math.isfinite, (x0, y0, x1, y1))):
            x0, x1 = min(max(x0, 0.0), pw), min(max(x1, 0.0), pw)
            y0, y1 = min(max(y0, 0.0), ph), min(max(y1, 0.0), ph)
        if (not area or size is None or not all(map(math.isfinite, (x0, y0, x1, y1, size)))
                or x1 <= x0 or y1 <= y0 or size <= 0 or (pw > 0 and ph > 0 and size > max(pw, ph))):
            continue                                  # the letterer recorded nothing to place a box by
        fk = line_looks.letters_font(t.get("font") or u.get("font"), r, offered) or default_font
        try:
            text = fonts_mod.cover(text, fk, dst).strip() or text   # (look-alikes for what the font lacks, as lettered)
        except Exception:
            pass
        ps, why = None, "fontTools is not installed"
        face = 0
        if fonts_mod is not None and fk:
            try:
                path, face = fonts_mod.font_file(fk, dst)
                ps, why = postscript_name(path, face)
            except Exception as e:
                ps, why = None, f"the font file cannot be found ({type(e).__name__})"
        w, h = x1 - x0, y1 - y0
        lines, broke = [text], False
        if r.get("mode") != "user":
            # the letterer fits inside the whole balloon, while `area` is the tighter rectangle its letters ended up in:
            # the breaks come from the room the fit ran against, and that rectangle's width says whether they are its own
            for free in _rooms(jobs, jid, page, u, u.get("bbox") or (x0, y0, x1, y1), size, held, r.get("ends")):
                got, ok = _letter_lines(text, size, r.get("lines") or 1, dst, fk, (w, h), free)
                if ok and not broke:
                    lines, broke = got, True
                if ok and _as_wide(fonts_mod, fk, dst, size, got, r):
                    lines = got
                    break
            if r.get("area"):                         # (its letters, and a quarter letter around them: typeset.area_rect)
                y0 = _first_row(fonts_mod, fk, dst, size, lines[0], y0, ink=y0 + max(2, int(size) // 4))
                y1 = max(y1, min(ph or math.inf, y0 + len(lines) * round(size * 1.18)))
        else:
            # a box the person drew or moved: the letterer fits in that rectangle, grown a little at a time while the kept
            # size needs it (typeset PX_GROW), and sets the lines in its MIDDLE; a type layer starts at the top of its box
            for k in range(9):
                share = min(0.30, 0.04 * k)
                lines, broke = _letter_lines(text, size, r.get("lines") or 1, dst, fk, (w * (1 + share), h * (1 + share)))
                if broke:
                    break
            else:                                     # (not found again, a word wider than its box: the number of rows it had)
                share = 0.0
            rows = len(lines) if broke else r["lines"] if type(r.get("lines")) is int and 0 < r["lines"] < 1000 else 1
            cx, cy, half = (x0 + x1) / 2, (y0 + y1) / 2, rows * round(size * 1.18) / 2
            x0, x1 = max(0.0, cx - w * (1 + share) / 2), min(pw or math.inf, cx + w * (1 + share) / 2)
            # (rows not found: an editor breaks them itself, and hides one past the box: the drawn box's own end stays)
            y0, y1 = max(0.0, cy - half), min(ph or math.inf, cy + half if broke else max(y1, cy + half))
            y0 = _first_row(fonts_mod, fk, dst, size, lines[0], y0, middle=cy - half + round(size * 1.18) / 2)
        out.append({"id": u.get("id"), "text": "\n".join(lines), "lines_broken": broke,
                    "area": [x0, max(0.0, min(y0, y1 - 1.0)), x1, y1], "size": size,
                    "font_key": fk, "font": ps, "font_note": None if ps else (why or "no PostScript name"),
                    "align": "left" if r.get("align") == "left" else "center",
                    **_ink_of(jobs, jid, page, u, r)})
    return out


def _rooms(jobs, jid, page, u, box, size, held, ends=None):
    """The rooms the letterer may have fitted this piece in, the likeliest first (bool crops; [None] = nothing to read, the
    caller's plain rectangle).

    `typeset` fits a balloon's line in the balloon's WHOLE paper less an inner margin and a margin around the ink still
    drawn in it, then in the same with thinner margins (mode "loose"). The source text's own box, which is far smaller in
    most balloons, comes last: the paper in it without the other pieces' text (two pieces in one balloon).
    `ends` = where the letterer ended a balloon that is open on one side (worker/open_side.py)."""
    def picture(folder, name):
        if name not in held:
            try:
                im = Image.open(jobs.path(jid, folder, page + name))
                im.load()                             # (kept as it is and cut per balloon: a long strip is 33 million px)
                held[name] = im
            except Exception:
                held[name] = None
        return held[name]

    out = []
    try:
        blab = picture("masks", "_bubbles.png")
        if blab is None:
            return [None]
        paper = np.asarray(blab) == (int(u.get("bubble")) + 1)
        if ends:
            from .worker import open_side
            cut = paper & open_side.inside(ends, (0, 0, paper.shape[1], paper.shape[0]))
            paper = cut if cut.any() else paper
        ys, xs = np.flatnonzero(paper.any(axis=1)), np.flatnonzero(paper.any(axis=0))
        if len(ys):
            import cv2
            from .worker import typeset
            x0, x1, y0, y1 = int(xs[0]), int(xs[-1]) + 1, int(ys[0]), int(ys[-1]) + 1
            clean = picture("clean", ".png")
            if clean is not None:
                clean = np.asarray(clean.crop((x0, y0, x1, y1)).convert("RGB")) if clean.size == blab.size else None
            m = typeset.fill_holes(paper[y0:y1, x0:x1])
            pad, ink = max(2, int(0.07 * min(x1 - x0, y1 - y0))), max(3, int(0.25 * size))
            for p, near in ((pad, ink), (max(1, pad // 3), max(2, ink // 2))):
                a = cv2.erode(m.astype(np.uint8), np.ones((2 * p + 1, 2 * p + 1), np.uint8)) > 0
                if clean is not None:
                    a &= typeset.keep_off_ink(clean, m, near)
                if a.any():
                    out.append(a)
    except Exception:
        pass                                          # a damaged mask or number: what is left below
    try:
        tlab = picture("masks", "_text.png")
        if tlab is not None:
            with open(jobs.path(jid, "layout", page + ".json"), encoding="utf-8") as f:
                lay = _dict(json.load(f))
            x0, y0, x1, y1 = [max(0, int(round(v))) for v in box]
            cut = (x0, y0, min(x1, blab.width), min(y1, blab.height))
            a, letters = np.asarray(blab.crop(cut)) == (int(u.get("bubble")) + 1), np.asarray(tlab.crop(cut))
            for v in lay.get("units") or []:
                if v.get("id") != u.get("id"):        # (by id: this is a second read of the layout file)
                    for i in v.get("blocks") or []:
                        a = a & (letters != int(i))   # another piece's letters: never lettered over
            if a.any():
                out.append(a)
    except Exception:
        pass
    return out or [None]


def _as_wide(fonts_mod, fk, dst, size, lines, r):
    """Are these the lines that were lettered? The report holds their number and, in `area`, how wide the widest one was."""
    try:
        f = fonts_mod.font(fk, int(round(size)), dst)
        want = float(r["area"][2]) - float(r["area"][0]) - 2 * max(2, int(size) // 4)
        return len(lines) == int(r["lines"]) and abs(max(f.getlength(x) for x in lines) - want) <= max(4, 0.2 * size)
    except Exception:
        return False


def _first_row(fonts_mod, fk, dst, size, line, y, ink=None, middle=None):
    """Where a type box must begin for its first row to stand where the letterer set it -> y (the given one if the font
    says nothing). An editor puts the first row's capitals at the top of the box; the letterer sets a row by its `middle`
    (letter_h.draw), and in the report the top of its letters (`ink`) is known."""
    try:
        f = fonts_mod.font(fk, int(round(size)), dst)
        up, down = f.getmetrics()
        base = ink - f.getbbox(line, anchor="ls")[1] if ink is not None else middle + (up - down) / 2
        return max(0.0, float(base + f.getbbox("H", anchor="ls")[1]))
    except Exception:
        return y


def _letter_lines(text, size, count, dst, font_key, area_size, free=None):
    """The letterer's own line breaks, recovered rather than guessed.

    `typeset` saves the NUMBER of lines it set a balloon in (`out/<page>_fit.json`), not the strings. The fit is
    deterministic — the same text, font, size, area and a wanted line count give the same breaks — so asking the same
    module for the same fit returns exactly the lines that were lettered.

    The AREA matters as much as the text: `fit` wraps against the free pixels of the piece's own room (the balloon's
    paper), and a filled rectangle of the same size gives different row runs — a five-line
    line came back as one long line that way. `free` is that room (`_rooms`); without it, and when the
    reconstruction does not reproduce the text exactly (a lettering from an older run, a missing module), the text is
    left as one line and the caller records that rather than printing breaks at a guess.

    -> (lines, True) or ([text], False)."""
    if free is None:
        # a fit report from a damaged or hand-edited out/<page>_fit.json can name any rectangle: an area too big to
        # allocate (or not a number) is not a reason to fail the export, it is the case the one-line fallback is for
        try:
            free = np.ones((max(2, int(area_size[1])), max(2, int(area_size[0]))), bool)
        except (ValueError, TypeError, OverflowError, MemoryError):
            return [text], False
    for area in ([free] if free is not None else []):
        try:
            from .worker import letter_h
            fit = letter_h.fit(text, area, font_key or "round", dst, int(round(size)),
                               phases=((False, int(round(size))),), rows=max(1, int(count)))
        except Exception:
            fit = None
        # (without white space: a line break of the text's own is one of the letterer's too)
        if fit and fit.get("lines") and "".join("".join(fit["lines"]).split()) == "".join(text.split()):
            return list(fit["lines"]), True
    return [text], False


def add_text_layer(api, group, data, scale=1.0):
    """One live text layer in `group`, from `text_layer_data`'s item -> the layer.

    `scale` is points per pixel: a PSD carries no resolution of its own here, so the app's pixel size is written as the
    point size and a reader that assumes 72 dpi shows it at the size it was lettered. `area` is the rectangle the letters
    were set in; the box is that rectangle and the text is anchored at its top-left, which is how the letterer placed it.

    The layer also gets its own width, height and centre, so it carries a real rectangle on the canvas. PhotoshopAPI
    writes no layer bounds when they are left out, and every type layer then reads back as (0, 0, 0, 0) — a reader that
    places layers by their rectangle showed no text at all. Its pixels come at the end, from the picture beside it
    (`_text_pixels`)."""
    x0, y0, x1, y1 = data["area"]
    w = max(1.0, (x1 - x0) * scale)
    h = max(1.0, (y1 - y0) * scale)
    r, g, b, a = data.get("colour") or [0.0, 0.0, 0.0, 1.0]
    # width / height / pos_x / pos_y give the layer a real RECTANGLE. Without them PhotoshopAPI writes no layer bounds
    # at all and the type layer's rectangle is (0, 0, 0, 0): a reader that places layers by their rectangle showed no
    # text, and the file looked as if the piece had no extent. pos_x / pos_y is the layer's CENTRE, so it lands on the
    # box the letters were set in. The text still starts at the box's top-left (position_x / position_y).
    # The type BOX has a little more room than the letters, at both sides and below: an editor that draws them a hair wider
    # would break a line anew, and Photoshop hides a line that does not fit into its box. The words stay where they are.
    room, left = float(data["size"]) * scale / 2, data.get("align") == "left"
    layer = api.TextLayer_8bit(layer_name=str(data["id"]), text=_NOT_A_CHAR.sub("", str(data["text"])),
                               font=data.get("font") or "ArialMT", font_size=float(data["size"]) * scale,
                               fill_color=[a, r, g, b],   # (a type layer's colour has its alpha FIRST)
                               position_x=float(x0) * scale - (0 if left else room), position_y=float(y0) * scale,
                               box_width=w + (room if left else 2 * room), box_height=h + 2 * room,
                               width=max(1, int(round(w))), height=max(1, int(round(h))),
                               pos_x=int(round(float(x0) * scale + w / 2)),
                               pos_y=int(round(float(y0) * scale + h / 2)))
    if not left:                                   # (PhotoshopAPI sets every line to the left; the letterer centres them)
        for i in range(layer.paragraph_run_count):
            layer.set_paragraph_run_justification(i, api.enum.Justification.Center)
    return layer


def write_page(jobs, jid, page, path, text_layers=False):
    """Write one page of a project as a layered PSD/PSB at `path` -> the path.

    `text_layers=True` adds, to each horizontal balloon's group, one **live text layer** BELOW the lettered picture (the
    design: the picture shows, the person hides it to edit). The **picture stays visible and the type layer starts
    hidden**, so the file opens showing the lettering as the app drew it. A vertical line and a caption keep their picture
    layer only. With the option False the file is exactly what step 2 wrote, byte for byte.

    The project is read through `jobs` (its stored src / clean / out pictures, its drawing layers and its lines), so the
    file holds exactly what the page holds. A page with no cleaned picture is written with the original and whatever else
    it has — the layers that exist are the layers it gets; no layer is invented.

    **The stack is the page's own, bottom to top**: original (the bottom), cleaned, one group per lettered line (named
    by the line's own id, holding the finished page's box at that line's place, the groups in reading order with the first
    line read at the top of the panel), then the 🎨 drawing layers ON TOP of the lettering in `draw.flatten`'s order — the
    reader's page is the lettered page with the drawings over it. Inside a line's group, with `text_layers`, the **live
    text layer is BELOW the lettered picture**: the picture is what shows, and the person hides it to edit the text.
    PhotoshopAPI 0.9.1 puts the first layer added on TOP, so they are handed over in reverse (`_as_written`); adding them
    bottom first and trusting the writer is what left the file upside down.

    **The composite is the page the reader sees**: `draw.flatten`'s page when the page has drawings (out.png plus the 🎨
    layers), else out.png itself — either streamed a band of rows at a time, so a drawn page is never flattened whole.

    **Memory**: every layer is built from its stored picture and handed straight to PhotoshopAPI; the lines' boxes are cut
    from the stored page a band at a time and the composite is streamed band by band, so the page is never held whole. What
    is held is PhotoshopAPI's own: three channel planes of the page and the layer data it builds from them (144 MB of planes
    for an 800 x 60 000 strip), which is the library's cost and not this module's."""
    api = _photoshop_api()
    src_path = _src_file(jobs, jid, page)
    clean_path = jobs.path(jid, "clean", page + ".png")
    out_path = jobs.path(jid, "out", page + ".png")
    with pageformats.open_page(src_path) as fin:
        width, height = fin.size
    if width > PSB_MAX or height > PSB_MAX:
        raise BadPage(f"the page is {width}x{height}: a layered Photoshop file holds at most {PSB_MAX} px a side")

    lettered = os.path.isfile(out_path)   # (the layers that exist are what a never-lettered page gets)

    lf = api.LayeredFile_8bit(api.enum.ColorMode.rgb, int(width), int(height))
    added = []          # (kind, the layer object) in the order added, to be re-ordered bottom to top before writing
    planes = [None, None, None]

    def add_image(name, image, x, y, blend="normal", alpha=None):
        """A picture layer at its place (x, y = its top-left on the canvas), with `blend` and, when the picture has real
        transparency, its alpha as the layer's transparency channel."""
        lw, lh = image.size
        data = _rgb(image)
        if alpha is None and image.mode in ("RGBA", "LA", "PA"):
            a = _alpha(image)
            if not (a == 255).all():                  # fully opaque: no channel to add
                alpha = a
        if alpha is not None:
            data[-1] = alpha                          # channel -1 = TRANSPARENCY_MASK, what PSD calls alpha
        kw = {}
        if blend != "normal":
            kw["blend_mode"] = getattr(api.enum.BlendMode, blend)
        layer = api.ImageLayer_8bit(image_data=data, layer_name=name, width=int(lw), height=int(lh),
                                    pos_x=float(x) + lw / 2.0, pos_y=float(y) + lh / 2.0, **kw)
        added.append(("image", name, layer))
        return layer

    # BOTTOM TO TOP, the page's own order and the order a layer editor paints: the stored original, the cleaned page, the
    # lines' groups, and the 🎨 drawings ON TOP of them — because `draw.flatten(out, mul, top, frames)` paints the
    # lettered page first and the drawings over it. `added` is built in this order (bottom first) and handed to the file
    # reversed by `_as_written`, since PhotoshopAPI puts the first layer added on TOP.
    added.append(("image", ORIGINAL, _page_layer(api, ORIGINAL, src_path, width, height, planes)))
    if os.path.isfile(clean_path):
        added.append(("image", CLEANED, _page_layer(api, CLEANED, clean_path, width, height, planes)))

    # one group per line the page shows, named by the line's own id, holding the finished page's box at its place. The
    # groups are added in REVERSE reading order: the panel's top is the file's LAST entry, so the first line the reader
    # reads is the topmost group.
    live_by_id = {}
    if text_layers:
        fit = {}
        try:
            with open(jobs.path(jid, "out", page + "_fit.json"), encoding="utf-8") as f:
                fit = _dict(json.load(f))
        except (OSError, ValueError):
            fit = {}
        live_by_id = {d["id"]: d for d in text_layer_data(jobs, jid, page, fit)}

    lines = reversed(_lines(jobs, jid, page, out_path))
    for uid, box, x, y, kind in lines:
        group = api.GroupLayer_8bit(layer_name=uid)
        child = add_image(uid, box, x, y)      # (NOT added to the file itself: it lives inside the group)
        added[-1] = ("child", uid, added[-1][2])
        live = live_by_id.get(int(uid) if str(uid).isdigit() else uid) if text_layers else None
        kids = [child]
        if live is not None:
            # The design: the lettered PICTURE visible on top, the LIVE TEXT layer below it, so the person hides the
            # picture to edit the line. PhotoshopAPI puts the first child added on TOP, so the text is added first and
            # the picture after it; `_as_written` reverses a group's children like the file's layers, so the list is
            # declared bottom first — text, then picture — and the reversal puts the picture on top.
            child.is_visible = True
            tl = add_text_layer(api, group, live)
            tl.is_visible = False               # hidden until the person shows it
            kids = [tl, child]
            del tl
        added.append(("group", uid, group, kids))

    for name, image, x, y, blend in _draw_layers(jobs, jid, page, width, height):
        add_image(name, image, x, y, blend)

    _as_written(api, lf, added)
    lf.write(path)
    del lf, added

    # the composite reader sees the page the READER sees: draw.flatten's page when the page has drawings (out.png plus the
    # 🎨 layers), else out.png exactly. Either is read a band at a time by the merged writer, so the page is never held
    # whole — and a drawn page is never flattened whole either.
    bands = _draw_flat(jobs, jid, page, width, height, out_path) if lettered else None
    if bands is not None:
        _merged_write(path, bands)
    elif lettered:
        _merged_section(path, out_path)
    else:   # a page never lettered: its layers are all it has, so they are its composite
        _merged_write(path, _blank_bands(width, height))
    return path


def _blank_bands(width, height, band=2048):
    """White bands the size of the page, for a page that was never lettered (its composite is blank paper)."""
    for y in range(0, height, band):
        yield np.full((min(band, height - y), width, 3), 255, dtype=np.uint8), min(band, height - y)


def _as_written(api, lf, added):
    """Add the layers so that the file holds them bottom to top.

    PhotoshopAPI 0.9.1 puts the FIRST layer added on TOP of the ones added after it (measured: A added before B, then
    ImageMagick painting the file's layers in order shows A over B, and psd-tools lists B first as the bottom). So the
    stack is written by adding the layers in REVERSE: the top of the page first (the last of the 🎨 drawing layers), the
    bottom of the page last (the original picture). `added` is built bottom to top — the order the page is made of — and
    is walked from its end here.

    A group takes its own place in the stack like a pixel layer, and its children go into it with `add_layer` — **also in
    reverse**: the same rule holds inside a group (measured: two solid children added A then B paint A over B), so a
    group's children are added last-declared first, i.e. its `children` list is walked from its end.

    Every layer and group gets its `fill` here: PhotoshopAPI 0.9.1 starts it at 0 (Photoshop's "Fill: 0%"), and such a
    layer is in the panel but shows nothing. Of all it starts a layer with, that is the only value that hides it."""
    for item in reversed(added):
        kind, _name, layer = item[0], item[1], item[2]
        if kind == "child":
            continue                       # a group's child joins through its group
        if kind == "group":
            kids = item[3]
            for child in reversed(kids):
                child.fill = 1.0
                layer.add_layer(lf, child)
        layer.fill = 1.0
        lf.add_layer(layer)


