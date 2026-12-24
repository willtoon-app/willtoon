# SPDX-License-Identifier: AGPL-3.0-only
"""A project's pages as a PDF, losslessly, with the right-to-left flag a manga project needs.

The file holds **one page per picture, in the order given**, and the picture's bytes are put into the PDF as they came
wherever that is possible — a PNG's own zlib stream is carried as `/FlateDecode` rather than decoded and re-compressed,
so a 1.6 MB page makes a 1.6 MB PDF page and no pixel is touched on the way (a lossless PDF of a lossless picture).

**What is carried as it is, and what is decoded.** A PNG reaches the PDF untouched only when its one image is exactly
the shape a PDF image XObject can describe: 8 bits a sample, one or three colours (`/DeviceGray` / `/DeviceRGB`), not
interlaced, not palette. For those the IDAT stream is the page's pixel data with the PNG's own row filters still in it,
which is precisely what `/FlateDecode` with `/Predictor 15` means — so the stream goes in byte for byte and the entry is
marked `/Filter /FlateDecode /DecodeParms << /Predictor 15 /Colors n /BitsPerComponent 8 /Columns w >>`. Anything else
(a palette PNG, 16-bit, interlaced, or a greyscale-with-alpha `LA`) is **decoded with Pillow and Flate-compressed** as
8-bit data: the reader needs a picture, and re-encoding it as JPEG would lose what the app spent the whole pipeline
keeping. An RGBA PNG keeps its alpha as a separate `/SMask` (a soft mask in `/DeviceGray`), so a page that has
transparency opens as it looks in the reader rather than over a colour we picked. If the alpha is fully opaque the
`/SMask` is left out (a PDF with a pointless mask is bigger and tells the reader the page is transparent).

**Page size.** One PDF unit is 1/72 inch and the convention for a scanned page is 72 dpi, so the page is
`width × height` points: a pixel is a point. That keeps the numbers exact and the page the picture's own size (a 1200 ×
1800 page is 16.7 × 25 inches but displays at its pixel size in every reader that fits a page to the window), and it is
the one scale that needs no rounding at all. A page may not be larger than 14 400 units a side in a plain PDF viewer;
a taller picture (a webtoon strip) keeps its 1:1 scale and gets `/UserUnit` — see below.

**Tall webtoon strips.** PDF's own limit on a page is 14 400 units a side (the value every viewer honours, and the one
Acrobat documents). A strip taller than that is **not** scaled down and **not** split: the page keeps
`width × height` units at 1:1 and the page dictionary carries `/UserUnit` = the smallest divisor (a power of 10: 10, 100,
1000 …) that brings the long side under the limit. `/UserUnit` is the PDF 1.6 feature that says "one unit here is *n*
times 1/72 inch": a viewer that knows it shows the strip at exactly the page's pixel count in one scrollable page, and a
viewer that ignores it still shows the whole picture (smaller, in the same one page) instead of refusing the file. That is
the only option of the three that neither loses resolution nor cuts a drawing in half; a 800 × 40 000 strip becomes a
800 × 40 000 point page with `/UserUnit 3` (40 000 / 3 = 13 334 units, under 14 400).

**The flags.** `rtl=True` puts `/ViewerPreferences << /Direction /R2L >>` in the catalog — the PDF's own way of saying
"this reads right to left", which a reader uses for its page-turning and two-page layout. `lang` (a BCP 47 tag such as
`ko`, `en` or `ja`) is `/Lang` in the same catalog, and is left out when not given.

**What is not in the file.** No title, author, producer, creator, creation or modification date, no user name, machine
name, path or host — only `/Producer` with the app's own name, and that only because a PDF's info dictionary wants one;
nothing in the file is derived from the machine it was made on. The pictures' own metadata is not copied either (a PNG's
text chunks do not reach the PDF), so a screenshot's EXIF or a comment cannot leak through.

**Refusals.** A page that is not a PNG, or a PNG too damaged to read, raises `ValueError` naming the page's index and the
reason, before anything is written to `f` — a half-written PDF is never left behind, because the whole file is built in
memory and written in one call at the end (`f` is only touched once everything has been checked and compressed).

Usage:
    with open("project.pdf", "wb") as f:
        write_pdf([png_bytes, …], f, rtl=True, lang="ja")
"""
import io
import math
import struct
import zlib

import numpy as np
from PIL import Image

# PDF's own page limit: a page side may not be past this in units, whatever /UserUnit says (14 400 = 200 inches at 72 dpi,
# the value the format documents and every viewer honours). A picture taller or wider than this keeps its 1:1 scale and a
# /UserUnit carries the overflow (see the module docstring).
MAX_SIDE = 14400

# The one thing written that is not the pictures. It names the app, never the machine, the user or a path.
PRODUCER = "Willtoon"


def _png_parts(data):
    """The PNG's chunks as [(type, payload)] and its IHDR fields, or ValueError when it is not a PNG this module trusts.

    Read here rather than through Pillow because the untouched path needs the IDAT stream itself: the chunk walk is the
    only way to know whether the file is a plain 8-bit non-interlaced image (whose IDAT is what a PDF wants) and to take
    it out without decoding anything."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("not bytes")
    b = bytes(data)
    if len(b) < 8 or b[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG (no PNG signature)")
    pos, chunks, ihdr = 8, [], None
    while pos + 8 <= len(b):
        (length,) = struct.unpack(">I", b[pos:pos + 4])
        ctype = b[pos + 4:pos + 8]
        if pos + 12 + length > len(b):
            raise ValueError("a truncated chunk")
        payload = b[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            if length != 13:
                raise ValueError("a bad IHDR")
            w, h, depth, colour, comp, filt, inter = struct.unpack(">IIBBBBB", payload)
            ihdr = {"w": w, "h": h, "depth": depth, "colour": colour, "interlace": inter,
                    "compression": comp, "filter": filt}
        elif ctype == b"IEND":
            chunks.append((ctype, payload))
            pos += 12 + length
            break
        else:
            chunks.append((ctype, payload))
        pos += 12 + length
    if ihdr is None:
        raise ValueError("no IHDR")
    if not any(t == b"IDAT" for t, _ in chunks):
        raise ValueError("no IDAT (no picture data)")
    if ihdr["w"] <= 0 or ihdr["h"] <= 0:
        raise ValueError(f"the picture is {ihdr['w']}x{ihdr['h']} px (a side must be more than 0)")
    if ihdr["compression"] != 0 or ihdr["filter"] != 0:
        raise ValueError("a compression or filter method the PNG format does not define")
    return chunks, ihdr


def _passthrough(chunks, ihdr):
    """The PNG's pixel stream and the PDF image parameters when the file is what /FlateDecode can carry, else None.

    A PDF image XObject with /Predictor 15 takes exactly a PNG's IDAT bytes when the image is 8 bits a sample, one or
    three colours, not interlaced and not palette — the PNG's rows are filtered the way the predictor expects. Anything
    else has to be decoded first (Pillow) and compressed again."""
    if ihdr["depth"] != 8 or ihdr["interlace"] != 0 or ihdr["colour"] not in (0, 2):
        return None
    raw = b"".join(p for t, p in chunks if t == b"IDAT")
    if not raw:
        return None
    # The stream has to be exactly the length the IHDR promises: one filter byte and `colors` bytes a pixel on every
    # row. A PNG whose IHDR lies (a width or height that does not match its own IDAT) would otherwise be copied into the
    # PDF as a page whose stated size and data disagree — a reader shows garbage or refuses the whole file. Such a file
    # falls through to Pillow, which refuses it too, and the page is reported by its index.
    want = (ihdr["w"] * (1 if ihdr["colour"] == 0 else 3) + 1) * ihdr["h"]
    try:
        if len(zlib.decompress(raw)) != want:    # (a stream that will not decompress cannot be passed on either)
            return None
    except zlib.error:
        return None
    return {"data": raw, "colors": 1 if ihdr["colour"] == 0 else 3, "w": ihdr["w"], "h": ihdr["h"],
            "alpha": None}


def _decode(data):
    """The PNG decoded with Pillow -> (the 8-bit RGB or gray samples, the alpha bytes or None, colours, w, h)."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            w, h = im.size
            if w <= 0 or h <= 0:
                raise ValueError("an empty picture")
            if im.mode in ("LA", "La"):
                # A grey picture that has alpha keeps both: converting to L first would throw the alpha away, and the
                # page would come out opaque where it should be see-through. It stays GREY (one channel, not three:
                # the same pixels in a third of the bytes) and the alpha is carried beside it as an /SMask — which is
                # what web/pdfwrite.js does for the same file, so the two make the same bytes.
                alpha = im.getchannel("A").tobytes()
                if min(alpha) == 255:
                    alpha = None
                return im.getchannel("L").tobytes(), alpha, 1, w, h
            keep_alpha = "A" in im.getbands() and im.mode not in ("P", "1")
            if keep_alpha:
                rgba = im.convert("RGBA")
                rgb = rgba.convert("RGB")
                alpha = rgba.getchannel("A").tobytes()
                if min(alpha) == 255:            # (fully opaque: no mask to carry)
                    alpha = None
                return rgb.tobytes(), alpha, 3, w, h
            if im.mode in ("I", "F"):
                # A 16-bit / float grey: bring it into 8 bits the way the browser's canvas does (scale, then clamp), so
                # the two writers agree on the same file. Pillow's I -> L conversion CLAMPS a value above 255 to 255
                # instead of scaling, which would turn a smooth 16-bit page into a white rectangle.
                vals = np.asarray(im, dtype=np.float64)
                mn, mx = float(np.nanmin(vals)), float(np.nanmax(vals))
                if mx > 255.0 or mn < 0.0:
                    vals = (vals - mn) * (255.0 / (mx - mn)) if mx > mn else np.zeros_like(vals)
                gray = Image.fromarray(np.clip(vals, 0, 255).astype(np.uint8), mode="L")
                return gray.tobytes(), None, 1, w, h
            if im.mode in ("L", "I;16"):
                # I;16 is a 16-bit grey that Pillow's own convert("L") truncates to its low byte (259 -> 3), while a
                # reader that scales would show 259/65535 of white. Neither is what the PNG means, so a 16-bit page is
                # brought down by the top byte, which is the usual 16 -> 8 bit reduction and matches the canvas' own.
                if im.mode == "I;16":
                    a16 = np.asarray(im, dtype=np.uint16)
                    gray = Image.fromarray((a16 >> 8).astype(np.uint8), mode="L")
                else:
                    gray = im.convert("L")
                return gray.tobytes(), None, 1, w, h
            # a picture whose three channels are equal is carried as one gray channel, exactly as web/pdfwrite.js does
            # (the same input has to make the same file in both writers: tests/test_pdfwrite.mjs compares them)
            rgb = im.convert("RGB")
            if rgb.getchannel("R").tobytes() == rgb.getchannel("G").tobytes() == rgb.getchannel("B").tobytes():
                return rgb.getchannel("R").tobytes(), None, 1, w, h
            return rgb.tobytes(), None, 3, w, h
    except ValueError:
        raise
    except Exception as e:                        # noqa: BLE001 (Pillow's own errors: an unreadable or cut-off PNG)
        raise ValueError(f"the picture cannot be read ({type(e).__name__})") from None


def _user_unit(w, h):
    """The smallest power of ten that brings both sides of the PAGE under MAX_SIDE; 1 when the page already fits.

    The MediaBox is then written as `pixel size / unit` and `/UserUnit unit` says one unit is that many 1/72 inches, so a
    reader that knows /UserUnit shows the page at the picture's own pixel size (1 px = 1 pt) and a reader that does not
    shows the whole picture smaller, inside the same one page. Dividing the MediaBox (rather than multiplying it) is the
    point: a MediaBox of 40 000 with /UserUnit 10 would ask for a page ten times LARGER than the picture, which is the
    opposite of the limit /UserUnit exists to get around."""
    side = max(w, h)
    if side <= MAX_SIDE:
        return 1
    unit = 1
    while side / (10 ** unit) > MAX_SIDE and unit < 9:
        unit += 1
    return 10 ** unit


def _pdf_string(text):
    """A PDF text string for `text`.

    A string whose characters are all printable ASCII goes in as a literal string (between parentheses) with the three
    characters a literal must escape. Anything else — a `/Lang` a caller passed in another script, say — becomes a
    **UTF-16BE hex string** with its byte-order mark (`<FEFF…>`), which is the form PDF defines for text outside ASCII:
    the file's own bytes stay ASCII, so the object offsets stay right and no reader has to guess an encoding. The
    characters PDF cannot carry at all (C0 except tab, a lone surrogate half) are dropped first; a language tag is BCP 47
    and ASCII anyway, so this only matters for a caller that hands over something that is not one."""
    raw = "".join(ch for ch in str(text) if ch == "\t" or (ord(ch) >= 32 and not 0xD800 <= ord(ch) <= 0xDFFF
                                                           and ord(ch) not in (0xFFFE, 0xFFFF)))
    if all(32 <= ord(ch) < 127 for ch in raw):
        out = []
        for ch in raw:
            if ch in "()\\":
                out.append("\\" + ch)
            else:
                out.append(ch)
        return "(" + "".join(out) + ")"
    hexed = "FEFF" + raw.encode("utf-16-be").hex().upper()
    return "<" + hexed + ">"


class _Writer:
    """A PDF file as a list of objects: the body is built in memory, the cross-reference table knows each object's
    offset, and only `finish` writes, so a picture refused at page 40 leaves no half file behind."""

    def __init__(self):
        self.objects = []          # the object bodies, index 1..n (0 is the free object)
        self.count = 0

    def add(self, body):
        self.count += 1
        self.objects.append(body if isinstance(body, bytes) else body.encode("latin-1"))
        return self.count

    def resolved(self, number, generation=0):
        return f"{number} {generation} R"

    def finish(self, f, root):
        """Write the file: header, the body, the cross-reference table, the trailer. `root` = the catalog's object."""
        head = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")    # (the binary comment says "this holds binary data")
        offsets = [0]
        for i, body in enumerate(self.objects, 1):
            offsets.append(len(head))
            head += f"{i} 0 obj\n".encode("latin-1") + body + b"\nendobj\n"
        xref = len(head)
        n = len(self.objects) + 1
        head += f"xref\n0 {n}\n".encode("latin-1")
        head += b"0000000000 65535 f \n"
        for off in offsets[1:]:
            head += f"{off:010d} 00000 n \n".encode("latin-1")
        head += (f"trailer\n<< /Size {n} /Root {root} 0 R /Info {self.info} 0 R >>\n"
                 f"startxref\n{xref}\n%%EOF\n").encode("latin-1")
        f.write(bytes(head))


def write_pdf(pages, f, rtl=False, lang=None):
    """Write `pages` (a list of PNG bytes, in reading order) to the binary file `f` as a lossless PDF -> f.

    rtl: this is a manga project read right to left -> /Direction /R2L in the catalog.
    lang: a BCP 47 tag (`ko`, `en`, `ja`, `zh-hant` …) -> /Lang; left out when None.
    ValueError, naming the page's index, for a page that is not a PNG or cannot be read: nothing is written then.
    The page size is the picture's pixel size in PDF units (1 px = 1 pt = 1/72 in); a side past 14 400 keeps its scale
    and the page carries /UserUnit (a 40 000 px strip gets 3: 13 334 units).
    """
    if not hasattr(f, "write"):
        raise TypeError("f: an open binary file")
    if not pages:
        # (a PDF with no pages is not a valid project, and web/pdfwrite.js refuses the same thing: no pages to write)
        raise ValueError("no pages")
    images = []
    for i, data in enumerate(pages):
        try:
            chunks, ihdr = _png_parts(data)
            got = _passthrough(chunks, ihdr)
            if got is None:
                samples, alpha, colors, w, h = _decode(data)
                got = {"data": zlib.compress(samples, 6), "colors": colors, "w": w, "h": h, "alpha": alpha,
                       "flate": True}
        except ValueError as e:
            raise ValueError(f"page {i}: {e}") from None
        if got["w"] > MAX_SIDE * 9 or got["h"] > MAX_SIDE * 9:
            raise ValueError(f"page {i}: the picture is {got['w']}x{got['h']} px, larger than a PDF page can hold "
                             f"(at most {MAX_SIDE * 9} px a side, with /UserUnit 1 000 000)")
        images.append(got)

    doc = _Writer()
    cat_num = doc.add(b"")                     # (filled in at the end, once the pages object exists)
    pages_num = doc.add(b"")
    page_nums = []
    for got in images:
        w, h = got["w"], got["h"]
        # The alpha first, when there is one: the image's own dictionary must carry the /SMask reference, so the object
        # number has to exist before the image is written (a mask added afterwards is a mask no reader looks at).
        smask = None
        if got.get("alpha"):
            alpha = zlib.compress(got["alpha"], 6)
            smask = doc.add((f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceGray "
                             f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(alpha)} >>\nstream\n").encode("latin-1")
                            + alpha + b"\nendstream")
        mask_s = f" /SMask {smask} 0 R" if smask else ""
        # the image XObject: the PNG's own IDAT as /FlateDecode with the PNG predictor, or Pillow's bytes Flate-compressed
        params = (f" /DecodeParms << /Predictor 15 /Colors {got['colors']} /BitsPerComponent 8 /Columns {w} >>"
                  if not got.get("flate") else "")
        body = (f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace "
                f"{'/DeviceGray' if got['colors'] == 1 else '/DeviceRGB'} /BitsPerComponent 8 /Filter /FlateDecode"
                f"{params}{mask_s} /Length {len(got['data'])} >>\nstream\n").encode("latin-1")
        body += got["data"] + b"\nendstream"
        img_num = doc.add(body)
        unit = _user_unit(w, h)
        wpt = float(w) / unit
        hpt = float(h) / unit
        extra = f" /UserUnit {unit}" if unit > 1 else ""
        draw = f"q\n{wpt:.4f} 0 0 {hpt:.4f} 0 0 cm\n/Im{img_num} Do\nQ\n".encode("latin-1")
        content_num = doc.add((f"<< /Length {len(draw)} >>\nstream\n").encode("latin-1") + draw + b"endstream")
        res = f"<< /XObject << /Im{img_num} {img_num} 0 R >> >>"
        page = (f"<< /Type /Page /Parent {pages_num} 0 R /MediaBox [0 0 {wpt:.4f} {hpt:.4f}]{extra} "
                f"/Resources {res} /Contents {content_num} 0 R >>").encode("latin-1")
        page_nums.append(doc.add(page))

    kids = " ".join(f"{n} 0 R" for n in page_nums)
    doc.objects[pages_num - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_nums)} >>".encode("latin-1")
    prefs = " /ViewerPreferences << /Direction /R2L >>" if rtl else ""
    lang_s = f" /Lang {_pdf_string(lang)}" if lang else ""
    doc.objects[cat_num - 1] = (f"<< /Type /Catalog /Pages {pages_num} 0 R{prefs}{lang_s} >>"
                                f"".encode("latin-1"))
    doc.info = doc.add(f"<< /Producer {_pdf_string(PRODUCER)} >>")
    doc.finish(f, cat_num)
    return f
