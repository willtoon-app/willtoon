# SPDX-License-Identifier: AGPL-3.0-only
"""Pages that need decoding when they come in: master files (TIFF, Photoshop PSD / PSB through psd-tools, the pages of a
PDF at their own resolution) and page pictures that cannot stay as they are (CMYK, 16-bit grey, an ICC profile other than sRGB, transparency,
an EXIF turn). Each becomes an 8-bit sRGB page, upright, on white: a PNG, or for a JPEG source a JPEG at quality 95 without
chroma subsampling. A page picture that needs none of it is kept byte for byte.

Two halves, as in strip_cut.py:
- the server process reads headers only (sizes, page counts, colour modes, profiles), never a page's pixels:
  master_pages(), needs_decode() and the fixed refusals (a kind this server has no reader for, a Photoshop file in a mode or
  depth it cannot read). A TIFF's directories and a page's EXIF turn are read by this module's own bounded reader
  (tiff_pages, exif_turn: a cap on entries and bytes), not by Pillow's, which copies every tag's data; a PNG's chunks
  after its pixels are walked by their headers only (_png_tail);
- the child (`main`; its list of items comes on stdin) decodes: a hard memory limit on itself first (RLIMIT_AS; the
  pdftoppm it starts inherits it), its libraries loaded, then every item's pages into the new folder <work>; it changes
  nothing else. Its answer is one JSON line on stdout:
  {"ok": {"files": [[name, …] per item]}, "peak": {…}} | {"refused": "<fixed sentence>"} | {"error": "memory"}.
  decode() starts it (this interpreter, isolated mode, the app's environment without its secrets, a session of its own),
  waits with a time limit, then moves the pages to the names the caller gave; on any failure nothing of the caller's is
  changed. One decode at a time per server process (every user's uploads share the machine's memory): a request waits
  for its turn at most a set time (then 503 busy), and every wait and every child ends on its caller's Stop. The child
  also has a CPU limit of its own and is ended when the server process ends (PR_SET_PDEATHSIG). The comic check's
  measures are taken by the same child (measure_pages, measuring): only numbers come back.

Colour, as a colour-managed viewer shows it: an embedded ICC profile is converted to sRGB by littlecms (relative
colorimetric with black-point compensation, Photoshop's default); CMYK without a profile by Pillow's plain formula (there is
no press profile to assume, so such pages look brighter than in print); Lab by the D50 Lab profile; 16-bit samples are
scaled to 8 bits; transparency is flattened onto white (paper: the worker has always read pages that way).

A PDF page is rendered at the resolution of the picture that covers most of it when that picture covers at least half the
page (a scan: its own pixels, nothing invented, nothing lost); a page that is mainly drawing and text at VECTOR_DPI; never with
a long side under MIN_LONG (what every page got before) and never over the page pixel limit (the resolution is lowered to
fit). The page as a viewer shows it (its crop box). A locked PDF (a password, or copy protection) is refused.
"""
import contextlib
import json
import math
import os
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

MEMORY_MB = 2048      # = config limits.import_mb: the child's address space (pdftoppm's too, each on its own)
SECONDS = 1800        # = config limits.import_seconds: one decode (all pages of one PDF / TIFF / PSD, or the pictures of one
#                       upload or link that need it); pdftoppm had 1800 s before
VECTOR_DPI = 300      # a PDF page that is not mainly one picture: the print standard for colour and grey pages, and
#                       enough for the text finder (A4: 2,480 x 3,508)
MIN_LONG = 2000       # px: the long side every PDF page had until now; no page comes out smaller
PNG_LEVEL = 3         # zlib level: 4 x faster than Pillow's 6 on a 600-dpi page (1.5 s against 6 s), 10 % bigger
JPEG_QUALITY = 95
MB = 1024 * 1024

# master files: extension -> kind (a page picture is "picture", a PDF "pdf"); PSD and PSB are read by psd-tools
KINDS = {".tif": "tiff", ".tiff": "tiff", ".psd": "psd", ".psb": "psd"}
MASTER_EXT = tuple(KINDS)
# Photoshop (colour mode, bits per channel) pairs psd-tools reads: bitmap (1 bit), indexed (8), and grey, RGB, CMYK,
# multichannel and duotone (their first channel, as grey), Lab at 8, 16 or 32 bits
PSD_MODES = {(0, 1), (2, 8)} | {(m, d) for m in (1, 3, 4, 7, 8, 9) for d in (8, 16, 32)}
PSD_BUDGET = 0.75     # of the child's memory: what psd-tools may plan to allocate for the flattened picture (its own check)
NO_READER = "{label}: {what} cannot be read on this server (it needs {package}); save the page as PNG, JPEG or TIFF"
PSD_MODE = "{label} is a Photoshop file in a colour mode this server cannot read; save it in RGB, CMYK or Grayscale"
NO_COMPOSITE = ("{label} has no flattened picture inside (Photoshop: save it with Maximize Compatibility on, or save the "
                "page as PNG or TIFF)")
DEEP = "{label} has 32-bit samples; save it with 8 or 16 bits per channel"
LOCKED = "{label} is locked (a password or copy protection); save it without the protection first"
TOO_LARGE = "the pages were too large to decode on this server; send smaller pages"
# A PDF whose pages, at the resolutions its own pictures ask for, would write more than the output cap or one page over
# the per-page cap. The projected total is what the early stop judges after its first pages, at the lowest rate of the
# last few written; a file refused there is never rendered whole (a 300-page 600-dpi scan would otherwise render for
# minutes and then stop at the cap with a bare "too large"): the sentence says how much and how to split it.
PDF_OUT_TOO_BIG = ("{label}: its {pages} page(s) come to about {size} when written, over the {limit} this server "
                   "writes for one upload; split the file into parts of about {part} pages (pdfseparate / pdftk, or save "
                   "the pages as pictures and send them in two uploads)")
PDF_PAGE_TOO_BIG = ("{label}: page {page} comes to {size}, over the {limit} this server writes for one page even at "
                    "the lowest resolution it renders at; send that page as a smaller picture")
# The hard cap, reached while rendering: the bytes really written, and a part of the file that will fit (measured bytes a
# page, so the advice is about this file and not about an estimate of it)
PDF_CAP_TOO_BIG = ("{label}: its pages come to more than {limit} when written, so the run stopped at page {page} of "
                   "{pages}; split the file into parts of about {part} pages (pdfseparate / pdftk, or save the pages as "
                   "pictures and send them in two uploads)")
# the early projection: judge after this many pages (or a shorter file's every page), and refuse only when the projected
# total is clearly over the cap -- a file whose first pages are its heaviest ones must not be condemned for them
MIN_JUDGE_PAGES = 5
PROJECT_MARGIN = 1.25
# a page over its own cap is rendered again at a lower dpi rather than refused at once: at most this many lowerings, and
# never below this dpi (below it a page of type would be unreadable, and the person is better told to send it smaller)
PDF_DPI_TRIES = 4
PDF_MIN_DPI = 60.0
TOO_SLOW = "decoding the pages took longer than {:g} seconds; send fewer or smaller files at once"
FAILED = "the pages could not be decoded; send them as PNG or JPEG"
# reader archives (.rar / .cbr, .7z / .cb7): libarchive is C and parses what a stranger sends, so it runs in the child
# only, under the same limits, opened for the one format the file's first bytes name and with no filter: none of
# libarchive's other readers (tar, cpio, ISO 9660, cab, lha, xar, warc, mtree, ar) or filters (gzip, xz, zstd, … and those
# that start a program of their own) ever sees the file. The rules themselves are download.walk_index / unpack_pages.
ARCHIVE_SIGNS = ((b"Rar!\x1a\x07\x01\x00", "rar5"), (b"Rar!\x1a\x07\x00", "rar"), (b"7z\xbc\xaf\x27\x1c", "7zip"))
# a zip's first bytes: a local file header, an empty archive's end record, or a spanning marker. The zip is read by the
# stdlib in this process (download.extract_zip), never by libarchive, whatever the file is called.
ZIP_SIGNS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
# one sentence whatever is missing (the binding or the C library it loads): which one, and why, goes to the server's log
NO_LIBARCHIVE = ("RAR and 7z files cannot be read on this server (its libarchive reader is not available). Send the "
                 "pictures as a .zip, or send them one by one")
UNREADABLE = "{label} cannot be read here; re-pack it as .cbz"
ENCRYPTED = "{label} is password-protected (it is not translated)"
_PAGE = re.compile(r"^\d{4}\.(png|jpe?g|webp|bmp|gif|avif)$")
BOOT = "import sys; sys.path.insert(0, sys.argv[1]); from transapp.pageimport import main; sys.exit(main(sys.argv[2:]))"
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
_NAME = re.compile(r"^\d{3}_\d{4}\.(png|jpg)$")
_one = threading.Lock()


class Refused(ValueError):
    """A fixed sentence the user may read (the child's refusal of a page)."""


class Stopped(Exception):
    """The project was stopped while its pages were being decoded; the child is gone, nothing changed."""


def not_picture(label):
    return f"{label} is not a picture file"   # = download.check_picture's sentence


def too_many_pixels(label, mp):   # = download.too_many_pixels (web/i18n.js maps the one sentence)
    return f"{label} has too many pixels: a page may have at most {mp:g} megapixels (cut a long strip into parts)"


def too_big(label, limit):   # = the archive sentence of download.py
    return f"{label} is too big: its pages unpack to more than {limit / MB:g} MB"


def kind_of(name):
    """The master kind of a file name ("tiff", "psd") or None."""
    return KINDS.get(os.path.splitext(str(name or ""))[1].lower())


def have_psd_tools():
    """Is psd-tools installed (looked up, not imported: the server process never parses a Photoshop file)?"""
    import importlib.util
    try:
        return importlib.util.find_spec("psd_tools") is not None
    except (ImportError, ValueError):
        return False


# ---------------------------------------------------------------- header checks (the server process: no pixel decoded)
def _psd_header(fp, label, mp):
    """Refuses a Photoshop file (PSD, or PSB: version 2) this server cannot read, from its 26-byte header: psd-tools
    missing, a mode / depth it cannot read, too many pixels."""
    head = fp.read(26)
    if len(head) < 26 or head[:4] != b"8BPS":
        raise ValueError(not_picture(label))
    version = struct.unpack(">H", head[4:6])[0]
    channels, h, w, depth, mode = struct.unpack(">HIIHH", head[12:26])
    if version not in (1, 2) or not 1 <= channels <= 56 or not w or not h:
        raise ValueError(not_picture(label))
    if not have_psd_tools():
        raise ValueError(NO_READER.format(label=label, what="a Photoshop file", package="psd-tools"))
    if (mode, depth) not in PSD_MODES:
        raise ValueError(PSD_MODE.format(label=label))
    if w * h > mp * 1000000:
        raise ValueError(too_many_pixels(label, mp))


def _subfile(im):
    """A TIFF directory that is not a page: a reduced-size copy (NewSubfileType bit 0) or a transparency mask (bit 2)."""
    try:
        v = im.tag_v2.get(254, 0)
        v = v[0] if isinstance(v, tuple) else v
        return bool(int(v or 0) & 5)
    except (TypeError, ValueError, AttributeError):
        return False


def tiff_frames(im, label, mp, cap):
    """The directories of an open TIFF that are pages (reduced-size copies and masks skipped), each checked against the
    pixel limit from its directory; at most cap directories are read."""
    from PIL import Image
    pages, k = [], 0
    while k < cap:
        try:
            im.seek(k)
        except EOFError:
            break
        except Image.DecompressionBombError:
            raise ValueError(too_many_pixels(f"{label} (page {len(pages) + 1})", mp)) from None
        except Exception:
            raise ValueError(not_picture(label)) from None
        if not _subfile(im):
            w, h = im.size
            if w * h > mp * 1000000:
                raise ValueError(too_many_pixels(label if k == 0 and not pages else f"{label} (page {len(pages) + 1})", mp))
            pages.append(k)
        k += 1
    if not pages:
        raise ValueError(not_picture(label))
    return pages


def have_libarchive():
    """Is libarchive-c installed? Looked up, never imported here: libarchive runs in the child only."""
    import importlib.util
    try:
        return importlib.util.find_spec("libarchive") is not None
    except (ImportError, ValueError):
        return False


def libarchive_c_ok():
    """Is libarchive usable HERE -> (True, "ok" | a version) or (False, the reason)?

    Two different things can be missing and they have different fixes: the Python binding (`libarchive-c`) and the C
    library it loads (`libarchive.so.13`: Debian's `libarchive13` / `libarchive13t64`). Importing the module is what
    actually loads the C library, so this imports it: it is called only in the decode child (_archive_main, whose reason
    goes to the server's log) and in the GPU image's own check (in a child of its own),
    never in the server or the job, which look the package up (have_libarchive) and leave the load to the child. The
    reason is for the log and that check, never for the person (it can name the server's own paths). The version comes
    from libarchive's own `archive_version_number`, so the answer names what is really there."""
    import importlib.util
    try:
        if importlib.util.find_spec("libarchive") is None:
            return False, "the libarchive-c package is not installed"
    except (ImportError, ValueError):
        return False, "the libarchive-c package is not installed"
    try:
        import libarchive  # noqa: F401  (the import is the load: libarchive-c opens libarchive.so.13 here)
        from libarchive import ffi
        try:
            n = int(ffi.version_number())     # libarchive's own numbering: 3006000 is 3.6.0 (major x 1e6, minor x 1e2)
            return True, f"{n // 1000000}.{(n // 1000) % 1000}.{(n // 100) % 10}"
        except Exception:                     # the load succeeded, which is what was asked: the version is a bonus
            return True, "ok"
    except OSError as e:     # libarchive.so.13 not found / not loadable
        return False, f"the libarchive C library is not usable ({e})"
    except Exception as e:   # noqa: BLE001  any other load failure is still "not usable", named
        return False, f"the libarchive C library is not usable ({type(e).__name__}: {e})"


def archive_format(head):
    """libarchive's name for the archive format the file's first bytes name (RAR 5, RAR 4, 7z), or None."""
    for sign, name in ARCHIVE_SIGNS:
        if head.startswith(sign):
            return name
    return None


def is_zip(head):
    """Are the file's first bytes a zip's? A zip named .cbr / .rar / .cb7 / .7z (a repack saved under the old name) is then
    read by the zip path, as it was before the decode child existed; no name decides what is read, the bytes do."""
    return any(head.startswith(sign) for sign in ZIP_SIGNS)


# A TIFF directory and an EXIF block are read here by a reader of our own, not by Pillow's: Pillow's copies the data of
# every tag it lists, and one small file can list the same few megabytes thousands of times (gigabytes in the process
# that holds the keys). Ours reads only the entries it needs, a fixed number of bytes each, within the caps below.
TIFF_PREFIXES = (b"MM\x00\x2a", b"II\x2a\x00", b"MM\x2a\x00", b"II\x00\x2a", b"MM\x00\x2b", b"II\x2b\x00")   # = Pillow's
TIFF_TAGS = 4096          # the most entries one TIFF directory may have
TIFF_TAGS_ALL = 100000    # the most entries all the directories of one TIFF may have together
EXIF_BYTES = 64 * 1024    # the part of an EXIF block its turn is read from (IFD0 starts it; a JPEG's whole block fits)
EXIF_TAGS = 1024          # the most IFD0 entries looked at for the turn
EXIF_HEADS = 16           # the most 'Exif\0\0' heads skipped before the block (a PNG chunk may carry one or more)
PNG_TAIL_CHUNKS = 100000  # the most chunks after a PNG's pixel data looked at for a later EXIF block
# entry type -> bytes per value: the integer types a size, a page kind or a turn may be written with
_INT_TYPES = {1: 1, 3: 2, 4: 4, 6: 1, 8: 2, 9: 4, 13: 4, 16: 8, 17: 8, 18: 8}
_INT_FORMS = {(1, False): "B", (2, False): "H", (4, False): "I", (8, False): "Q",
              (1, True): "b", (2, True): "h", (4, True): "i", (8, True): "q"}
_SIGNED = (6, 8, 9, 17)
# Pillow's unit sizes for every type it reads (a type it does not know is skipped, as there)
_UNIT = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}


class _Broken(Exception):
    """A TIFF / EXIF structure that cannot be read (offsets out of the file, cut short, over a cap)."""


def _ifd_header(head):
    """(endian, bigtiff, first directory offset) of a TIFF / EXIF header (Pillow's six prefixes and its BigTIFF rule)."""
    if len(head) < 8 or not head.startswith(TIFF_PREFIXES):
        raise _Broken()
    e = "<" if head[:2] == b"II" else ">"
    big = head[2] == 43
    if big:
        if len(head) < 16:
            raise _Broken()
        return e, True, struct.unpack(e + "Q", head[8:16])[0]
    return e, False, struct.unpack(e + "I", head[4:8])[0]


def _read_at(f, size, off, n):
    """n bytes of f at off, or _Broken when they are not all there (size = the file's length)."""
    if off < 0 or n < 0 or off + n > size:
        raise _Broken()
    f.seek(off)
    b = f.read(n)
    if len(b) != n:
        raise _Broken()
    return b


def _ifd(f, size, e, big, off, want, cap):
    """One directory at off: -> ({tag: first value} for the tags in want whose type is an integer type, next offset,
    entries). Only want's entries are read beyond their 12 (BigTIFF: 20) bytes, and only their first value; a directory
    of more than cap entries is _Broken."""
    count = struct.unpack(e + ("Q" if big else "H"), _read_at(f, size, off, 8 if big else 2))[0]
    if count > cap:
        raise _Broken()
    width, inline = (20, 8) if big else (12, 4)
    start = off + (8 if big else 2)
    table = _read_at(f, size, start, count * width)
    tail = _read_at(f, size, start + count * width, 8 if big else 4)
    nxt = struct.unpack(e + ("Q" if big else "I"), tail)[0]
    found = {}
    for k in range(count):
        entry = table[k * width:(k + 1) * width]
        tag, typ = struct.unpack(e + "HH", entry[:4])
        n = struct.unpack(e + ("Q" if big else "I"), entry[4:12] if big else entry[4:8])[0]
        data = entry[12:20] if big else entry[8:12]
        if typ not in _UNIT or n == 0:   # Pillow skips a type it does not know and an empty value
            continue
        if n * _UNIT[typ] > inline:      # Pillow ends the directory at a value out of the file: so do we
            at = struct.unpack(e + ("Q" if big else "I"), data)[0]
            if at + n * _UNIT[typ] > size:
                # The entry points out of the file: end the directory here, as Pillow does, keeping the tags read so far
                # (a TIFF whose last entry is a stray XMP block still opens). The chain ends with it. Refusing the whole
                # file here turned away TIFFs Pillow opens.
                return found, 0, count
        if tag not in want:
            continue
        if typ not in _INT_TYPES:
            found.pop(tag, None)         # the last entry of a tag is the one Pillow keeps
            continue
        unit = _INT_TYPES[typ]
        raw = data[:unit] if n * unit <= inline else _read_at(f, size, struct.unpack(e + ("Q" if big else "I"), data)[0],
                                                              unit)
        found[tag] = struct.unpack(e + _INT_FORMS[(unit, typ in _SIGNED)], raw)[0]
    return found, nxt, count


def tiff_pages(fp, label, mp, cap=2000):
    """The pages of a TIFF counted from its directories by our own reader (Pillow's rules: the chain of next-directory
    offsets, a loop ends it, reduced-size copies and masks skipped; at most cap directories), each page checked against
    the pixel limit from its directory. Only NewSubfileType, ImageWidth and ImageLength are read, a few bytes each:
    TIFF_TAGS / TIFF_TAGS_ALL cap the entries. Raises ValueError with tiff_frames' fixed sentences; the decode child reads
    the pixels with Pillow and must find the same pages."""
    try:
        fp.seek(0, 2)
        size = fp.tell()
        e, big, nxt = _ifd_header(_read_at(fp, size, 0, min(size, 16)))
        pages, seen, spent = 0, set(), 0
        while nxt and len(seen) < cap:
            if nxt >= 2 ** 63:
                raise _Broken()
            seen.add(nxt)
            tags, after, count = _ifd(fp, size, e, big, nxt, (254, 256, 257), TIFF_TAGS)
            spent += count
            if spent > TIFF_TAGS_ALL:
                raise _Broken()
            w, h = tags.get(256), tags.get(257)
            if w is None or h is None or w <= 0 or h <= 0:
                raise _Broken()
            if not int(tags.get(254, 0)) & 5:
                if w * h > mp * 1000000:
                    raise ValueError(too_many_pixels(label if not pages and len(seen) == 1 else
                                                     f"{label} (page {pages + 1})", mp))
                pages += 1
            nxt = 0 if after in seen else after
    except (_Broken, OSError, struct.error, OverflowError):
        raise ValueError(not_picture(label)) from None
    if not pages:
        raise ValueError(not_picture(label))
    return pages


def exif_turn(blob):
    """The value of tag 0x0112 (Orientation) in IFD0 of an EXIF block (with or without its 'Exif\\0\\0' head), or None when
    IFD0 has none or cannot be read. Reads only the first EXIF_BYTES of the block and at most EXIF_TAGS entries: the tag's
    own value, nothing else (Pillow's loader would copy every tag's data first)."""
    if not blob:
        return None
    skip = 0
    while skip < EXIF_HEADS * 6 and blob[skip:skip + 6] == b"Exif\x00\x00":   # Pillow strips a repeated head too
        skip += 6
    b = bytes(blob[skip:skip + EXIF_BYTES])
    import io
    f = io.BytesIO(b)
    try:
        e, big, off = _ifd_header(b[:16])
        if not off:
            return None
        width = 20 if big else 12
        count = struct.unpack(e + ("Q" if big else "H"), _read_at(f, len(b), off, 8 if big else 2))[0]
        start = off + (8 if big else 2)
        count = min(count, EXIF_TAGS, max(0, (len(b) - start) // width))
        value = None
        for k in range(count):   # the last entry of the tag wins, as in Pillow
            entry = b[start + k * width:start + (k + 1) * width]
            tag, typ = struct.unpack(e + "HH", entry[:4])
            if tag != 0x0112:
                continue
            n = struct.unpack(e + ("Q" if big else "I"), entry[4:12] if big else entry[4:8])[0]
            if typ not in _INT_TYPES or n == 0:
                value = None
                continue
            unit = _INT_TYPES[typ]
            data = entry[12:20] if big else entry[8:12]
            raw = data[:unit] if n * unit <= (8 if big else 4) else _read_at(
                f, len(b), struct.unpack(e + ("Q" if big else "I"), data)[0], unit)
            value = struct.unpack(e + _INT_FORMS[(unit, typ in _SIGNED)], raw)[0]
        return value
    except (_Broken, struct.error, OverflowError):
        return None


def _raw_profile(text):
    """The EXIF bytes of a PNG text chunk "Raw profile type exif" (hex after three lines, as Pillow reads it), only as many
    as exif_turn looks at."""
    parts = str(text).split("\n", 3)
    if len(parts) < 4:
        return None
    want = 2 * (EXIF_BYTES + 6)
    digits = "".join(parts[3][:want + want // 8 + 64].split("\n"))[:want]
    try:
        return bytes.fromhex(digits[:len(digits) // 2 * 2])
    except ValueError:
        return None


_XMP_TURN = re.compile(r'tiff:Orientation(="|>)([0-9])')
_XMP_TURN_B = re.compile(rb'tiff:Orientation(="|>)([0-9])')


def turn_of(info, tiff_tag=None):
    """A picture's EXIF turn (1 – 8; 1: none) from what its file gave (Pillow's im.info, after the header or after the
    pixels), in Pillow's order: info["exif"], else a PNG's "Raw profile type exif", else a TIFF directory's own tag
    (tiff_tag); without the tag, XMP's tiff:Orientation."""
    exif = info.get("exif")
    if exif is not None:
        v = exif_turn(exif)
    elif "Raw profile type exif" in info:
        v = exif_turn(_raw_profile(info["Raw profile type exif"]))
    else:
        v = tiff_tag
    if v is None:
        xmp = info.get("XML:com.adobe.xmp")
        m = _XMP_TURN.search(xmp) if isinstance(xmp, str) and xmp else None
        if m is None and not xmp and isinstance(info.get("xmp"), (bytes, bytearray)):
            m = _XMP_TURN_B.search(info["xmp"])
        v = int(m[2]) if m else None
    return v if isinstance(v, int) and 1 <= v <= 8 else 1


def _png_tail(f, animated):
    """What a PNG holds after its first IDAT that Pillow adds to im.info when it reads the pixels: -> (the last eXIf
    chunk's first EXIF_BYTES there or None, unsure). Chunk headers only; unsure: a text chunk that may hold EXIF or XMP,
    or more than PNG_TAIL_CHUNKS chunks (the decode child then reads the turn itself)."""
    f.seek(0, 2)
    size = f.tell()
    pos, pixels, exif = 8, False, None
    for _ in range(PNG_TAIL_CHUNKS):
        if pos + 8 > size:
            return exif, False
        f.seek(pos)
        length, cid = struct.unpack(">I4s", f.read(8))
        if cid == b"IEND":
            return exif, False
        if cid == b"IDAT":
            pixels = True
        elif pixels:
            if cid == b"fcTL" and animated:   # an APNG: Pillow stops at the next frame
                return exif, False
            if cid == b"eXIf":
                exif = b"Exif\x00\x00" + f.read(min(length, EXIF_BYTES + 6 * EXIF_HEADS))
            elif cid in (b"tEXt", b"zTXt", b"iTXt"):
                key = f.read(min(length, 80)).split(b"\x00", 1)[0]
                if key in (b"exif", b"Raw profile type exif", b"XML:com.adobe.xmp"):
                    return exif, True
        pos += 12 + length
    return exif, True


def master_pages(fp, label, kind, mp, cap=2000):
    """How many pages a master file brings (from its headers; nothing is decoded). Raises ValueError with a fixed sentence:
    no reader for it on this server (psd-tools missing), a mode it cannot read, a page over the pixel limit, not a file of
    its kind. cap: the most TIFF directories read (more pages than any project may have); a TIFF's directories are read by
    tiff_pages, not by Pillow."""
    if kind == "psd":
        _psd_header(fp, label, mp)
        return 1
    if kind != "tiff":
        raise ValueError(not_picture(label))
    return tiff_pages(fp, label, mp, cap)


def _srgb(icc):
    """Is an embedded ICC profile an sRGB one (its description names sRGB, in ASCII or UTF-16)? Read from the bytes: no
    colour engine in the server process."""
    return (len(icc) >= 132 and icc[16:20] == b"RGB "
            and (b"sRGB" in icc or "sRGB".encode("utf-16-be") in icc))


def _orientation(im):
    """The EXIF turn of an open picture (turn_of on its im.info; a TIFF page's own directory tag)."""
    tag = None
    tags = getattr(im, "tag_v2", None)
    if tags is not None:
        try:
            v = tags.get(0x0112)
            v = v[0] if isinstance(v, tuple) else v
            tag = int(v) if v is not None else None
        except (TypeError, ValueError):
            tag = None
    return turn_of(im.info, tag)


def needs_decode(fp):
    """Does a page picture (one that passed download.check_picture) need the decode child? -> (need, jpeg source). It does
    when it is not 8-bit grey / RGB / palette / 1-bit, has transparency, an ICC profile other than sRGB, or an EXIF turn.
    Headers only: the turn by turn_of from what the header gave, and for a PNG from the chunk headers after its pixel data
    (_png_tail), where Pillow would have decoded the pixels to find a late EXIF block."""
    from . import pageformats
    with pageformats.open_page(fp) as im:
        jpeg = im.format == "JPEG"
        if im.mode not in ("1", "L", "P", "RGB") or "transparency" in im.info:
            return True, jpeg
        icc = im.info.get("icc_profile")
        if icc and not _srgb(icc):
            return True, jpeg
        info = im.info
        if im.format == "PNG":
            own = None
            try:
                if isinstance(fp, (str, bytes, os.PathLike)):
                    own = open(fp, "rb")
                f = own or fp
                tail, unsure = _png_tail(f, bool(getattr(im, "is_animated", False)))
            except (OSError, struct.error):
                tail, unsure = None, True
            finally:
                if own:
                    own.close()
            if unsure:
                return True, jpeg
            if tail is not None:
                info = dict(info, exif=tail)
        return turn_of(info) in (2, 3, 4, 5, 6, 7, 8), jpeg


# ---------------------------------------------------------------- the child
def _limit_memory(mb):
    """At most mb MB of address space for this process and what it starts (where the platform has RLIMIT_AS)."""
    try:
        import resource
    except ImportError:
        return False
    n = int(float(mb) * 1024 * 1024)
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY and hard < n:
            n = hard
        resource.setrlimit(resource.RLIMIT_AS, (n, n))
    except (ValueError, OSError):
        return False
    return True


def _peak():
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            st = dict(line.split(":", 1) for line in f if ":" in line)
        return {"rss_mb": round(int(st["VmHWM"].split()[0]) / 1024), "vm_mb": round(int(st["VmPeak"].split()[0]) / 1024)}
    except (OSError, KeyError, ValueError):
        return None


def _say(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _srgb_profile():
    from PIL import ImageCms
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


def _manage(im, icc, log):
    """im (no transparency left) through its ICC profile to sRGB -> RGB or L; a profile that does not fit the picture's
    colours, or that littlecms cannot read, is left out (as viewers do)."""
    import io
    from PIL import ImageCms
    try:
        src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        space = str(src.profile.xcolor_space).strip().upper()
    except Exception:
        log("an ICC profile littlecms cannot read: left out")
        return None
    fits = {"RGB": ("RGB",), "GRAY": ("L",), "CMYK": ("CMYK",), "LAB": ("LAB",)}.get(space, ())
    if im.mode not in fits:
        log(f"an ICC profile for {space} on a {im.mode} picture: left out")
        return None
    try:
        out = ImageCms.profileToProfile(im, src, _srgb_profile(), outputMode="RGB",
                                        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
    except ImageCms.PyCMSError:
        log("littlecms could not convert with the ICC profile: left out")
        return None
    out.info.pop("icc_profile", None)   # the sRGB profile littlecms tags its result with: a page is sRGB untagged
    return out.convert("L") if im.mode == "L" else out


# EXIF turn -> the transpose that sets the page upright (ImageOps.exif_transpose's table)
_TURNS = {2: "FLIP_LEFT_RIGHT", 3: "ROTATE_180", 4: "FLIP_TOP_BOTTOM", 5: "TRANSPOSE", 6: "ROTATE_270", 7: "TRANSVERSE",
          8: "ROTATE_90"}


def normalise(im, label, log=lambda m: None):
    """A loaded picture -> an 8-bit sRGB picture ("1", "L", "P" without transparency, or "RGB"), upright, on white."""
    import numpy as np
    from PIL import Image, ImageCms
    icc = im.info.get("icc_profile")
    turn = _orientation(im)
    if turn in _TURNS:   # what ImageOps.exif_transpose does, without its EXIF loader (see exif_turn)
        im = im.transpose(getattr(Image.Transpose, _TURNS[turn]))
    mode = im.mode
    if mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):   # 16-bit grey: scaled to 8 bits (Pillow's own convert clips)
        a = np.asarray(im)
        if a.size and (int(a.min()) < 0 or int(a.max()) > 65535):
            raise Refused(DEEP.format(label=label))
        im = Image.fromarray(((a.astype(np.uint32) * 255 + 32767) // 65535).astype(np.uint8), "L")
        mode = "L"
    elif mode == "F":
        raise Refused(DEEP.format(label=label))
    grey = mode in ("L", "LA", "La", "1")
    if "transparency" in im.info or mode in ("RGBA", "RGBa", "LA", "La", "PA"):   # onto white
        rgba = im.convert("RGBA")
        im = Image.new("RGB", rgba.size, (255, 255, 255))
        im.paste(rgba, mask=rgba.getchannel("A"))
        del rgba
        if grey:
            im = im.convert("L")
        mode = im.mode
    if icc and not _srgb(icc) and mode != "1":
        if mode == "P":
            im = im.convert("RGB")
        out = _manage(im, icc, log)
        if out is not None:
            return out
        mode = im.mode
    if mode == "LAB":
        out = ImageCms.profileToProfile(im, ImageCms.createProfile("LAB"), _srgb_profile(), outputMode="RGB")
        out.info.pop("icc_profile", None)
        return out
    if mode in ("1", "L", "P", "RGB"):
        return im
    return im.convert("RGB")   # CMYK without a profile (Pillow's plain formula), YCbCr, …


def _uniform(im):
    ex = im.getextrema()
    bands = ex if isinstance(ex[0], tuple) else (ex,)
    return all(lo == hi for lo, hi in bands)


def _run_tool(cmd):
    return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True)


def pdf_locked(out, err):
    """Does pdfinfo's answer say the PDF is locked (it asks for a password, or has an Encrypt dictionary)?"""
    return "password" in (err or "").lower() or bool(re.search(r"^Encrypted:\s+yes", out or "", re.M))


def page_dpi(w_pt, h_pt, images, mp, vector=VECTOR_DPI, min_long=MIN_LONG):
    """The resolution a PDF page is rendered at. images = [(type, width px, height px, x ppi, y ppi)] of the page (pdfimages
    -list). Among the pictures covering at least half the page, the one with the HIGHEST resolution (a mixed-raster scan
    is a fine text layer over a coarse colour ground, both the page's size: the fine one is the resolution the page is
    worth); no such picture: vector.
    Then at least min_long px on the long side, and lowered until the page (pdftoppm: ceil(pt x dpi / 72) px a side, one
    more for its rounding) has at most mp megapixels."""
    w_pt, h_pt = max(float(w_pt), 1.0), max(float(h_pt), 1.0)
    page_in2 = (w_pt / 72) * (h_pt / 72)
    # Among the pictures covering at least half the page, take the HIGHEST RESOLUTION, not the first listed and not the
    # largest area: a mixed-raster scan is a 600-dpi one-bit text layer over a 150-dpi colour ground, both the page's
    # size, and `pdfimages -list` gives them the same area. Choosing by area alone then renders the page at whichever
    # comes first -- the 150-dpi ground if it does -- throwing the text layer's resolution away.
    covering = []
    for typ, pw, ph, xp, yp in images:
        if typ not in ("image", "stencil") or xp <= 0 or yp <= 0:
            continue
        area = (pw / xp) * (ph / yp)
        if area >= 0.5 * page_in2:
            covering.append(max(xp, yp))
    dpi = max(covering) if covering else float(vector)
    dpi = max(dpi, min_long * 72 / max(w_pt, h_pt))
    dpi = min(dpi, 72 * math.sqrt(mp * 1000000 / (w_pt * h_pt)))
    dpi = math.floor(dpi * 10000) / 10000
    while dpi > 1 and (math.ceil(w_pt * dpi / 72) + 1) * (math.ceil(h_pt * dpi / 72) + 1) > mp * 1000000:
        dpi = math.floor(dpi * 0.995 * 10000) / 10000
    return dpi


def _pdf_plan(path, pages, label, mp):
    """(page sizes from pdfinfo, the rows of pdfimages -list per page) -> [dpi per page]."""
    r = _run_tool(["pdfinfo", "-f", "1", "-l", str(pages), path])
    if pdf_locked(r.stdout, r.stderr):
        raise Refused(LOCKED.format(label=label))
    sizes = {int(m.group(1)): (float(m.group(2)), float(m.group(3)))
             for m in re.finditer(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+) pts", r.stdout or "", re.M)}
    if r.returncode != 0 or len(sizes) != pages:
        sys.stderr.write(f"pdfinfo ({r.returncode}): {(r.stderr or '')[-300:]}\n")
        raise Refused(f"{label} is not a readable PDF")
    rows = {}
    if shutil.which("pdfimages"):
        ri = _run_tool(["pdfimages", "-list", path])
        for line in (ri.stdout or "").splitlines()[2:]:
            f = line.split()
            try:
                rows.setdefault(int(f[0]), []).append((f[2], int(f[3]), int(f[4]), float(f[12]), float(f[13])))
            except (IndexError, ValueError):
                continue
    else:
        sys.stderr.write("pdfimages is missing: every page at the drawing resolution\n")
    return [page_dpi(sizes[k][0], sizes[k][1], rows.get(k, []), mp) for k in range(1, pages + 1)]


def _pdf_page_sizes(path, pages):
    """[(w_pt, h_pt)] for every page, from pdfinfo -> the list, or [] when it cannot be read (the caller then renders
    without an estimate: a PDF it cannot plan is refused by the render itself)."""
    r = _run_tool(["pdfinfo", "-f", "1", "-l", str(pages), path])
    got = {int(m.group(1)): (float(m.group(2)), float(m.group(3)))
           for m in re.finditer(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+) pts", r.stdout or "", re.M)}
    return [got[k] for k in range(1, pages + 1) if k in got]


def _size_words(n):
    """A byte count as the page reads it: MB under a gigabyte, GB above (a cap of a few hundred MB must not say "0.0 GB").

    Under a megabyte it says KB rather than rounding to "0 MB": these sentences state a measured page's size, and a page of
    0.25 MB must not read as nothing."""
    n = float(n)
    if n >= 1024.0 ** 3:
        return f"{n / (1024.0 ** 3):.1f} GB"
    if n < 1024.0 ** 2:
        return f"{max(1, int(round(n / 1024.0)))} KB"
    return f"{n / (1024.0 ** 2):.0f} MB"


def pdf_out_too_big(label, pages, projected, limit, rate, judged=0):
    """The refusal for a PDF whose pages do not fit the output cap -> the sentence, with how to split it.

    The part size comes from the MEASURED bytes a page: `rate` is the lowest bytes a pixel of the last few pages written,
    and the pages are taken at the average planned pixels, so a part of this many pages of the same file fits. A part of at
    least one page is always named (a file one page over the cap cannot be split, and the sentence says one page)."""
    # a part must really fit, not land on the cap: take it at 90 % of the budget, since the projection prices the rest of
    # the file at the cheapest recent rate and the part's own pages may run heavier than that
    per_page = float(projected) / max(1, int(pages))
    part = max(1, int(0.9 * float(limit) / max(1.0, per_page)))
    return PDF_OUT_TOO_BIG.format(label=label, pages=pages, size=_size_words(projected),
                                  limit=_size_words(limit), part=part)


def pdf_cap_too_big(label, page, pages, written, per_page, limit):
    """The refusal at the hard cap -> the sentence: what was really written, where it stopped, and how many pages fit.

    `written` is the bytes the run really wrote before the page that went over (it is the measured total, not a
    projection); `per_page` is the measured average bytes a page of this file so far, so `limit / per_page` pages of the
    same file fit (at least one, since a single page over the cap cannot be split and the sentence must still read true)."""
    part = max(1, int(float(limit) / max(1.0, float(per_page))))
    return PDF_CAP_TOO_BIG.format(label=label, limit=_size_words(limit), page=page, pages=pages, part=part)


def pdf_page_too_big(label, size_bytes, limit, page=1):
    """The refusal for a PDF page over the per-page cap. `size_bytes` is the page's REAL written size (bytes), which is
    what the sentence states -- not a pixels x a bytes bound, which reads as megabytes and prints "0 MB". `page` is its
    number, so the person knows which page to send smaller."""
    return PDF_PAGE_TOO_BIG.format(label=label, size=_size_words(size_bytes), limit=_size_words(limit), page=page)


def _pdf_projection(written, pixels, pixels_left, window=MIN_JUDGE_PAGES):
    """Project a PDF's whole output from the pages written so far -> (projected bytes, bytes a pixel).

    `written` = the bytes each page really took, `pixels` = each one's pixel count, `pixels_left` = the planned pixels of
    the pages still to come. The rate is the LOWEST bytes a pixel among the last `window` pages written, not the median
    of all of them: a book is refused only when even its cheapest recent pages would not fit, so a volume whose colour
    cover and front pages are followed by 295 grey pages is not priced as colour throughout (the median did exactly that
    with three heavy pages among the first five: a 300-page book that really writes 1.40 GB was refused as "about 3.8
    GB"). The low rate is the honest side to be wrong on -- a book that really is heavy to the end has no cheap recent
    page, so it is still stopped in its first pages, and one that starts heavy and settles down is still not refused for
    the heavy part. `window` is the number of recent pages that decide, so one freak page cannot set the price either."""
    if not written:
        return 0.0, 0.0
    rates = [float(b) / px for b, px in zip(written, pixels) if px]
    if not rates:
        return float(sum(written)), 0.0
    recent = rates[-max(1, int(window)):]
    rate = min(recent)
    return float(sum(written)) + float(pixels_left) * rate, rate


def _pdf_render_page(path, k, dpi, tmp, mp, label):
    """Render one PDF page at `dpi` -> (the PIL page, the ppm path). The caller writes it (through `put`) and removes the
    ppm; rendering and writing are separate so a page over its cap can be rendered again at a lower dpi and written once."""
    import numpy as np
    from PIL import Image
    r = _run_tool(["pdftoppm", "-r", f"{dpi:.4f}", "-cropbox", "-f", str(k), "-l", str(k), path,
                   os.path.join(tmp, "p")])
    got = [f for f in os.listdir(tmp) if f.endswith((".ppm", ".pgm", ".pbm"))]
    if r.returncode != 0 or len(got) != 1:
        if pdf_locked("", r.stderr):
            raise Refused(LOCKED.format(label=label))
        if r.returncode < 0 or "memory" in (r.stderr or "").lower():
            raise MemoryError
        sys.stderr.write(f"pdftoppm ({r.returncode}): {(r.stderr or '')[-300:]}\n")
        raise Refused(f"{label} is not a readable PDF")
    ppm = os.path.join(tmp, got[0])
    with Image.open(ppm, formats=("PPM",)) as im:
        if im.width * im.height > mp * 1000000:
            raise Refused(too_many_pixels(f"{label} (page {k})", mp))
        im.load()
        a = np.asarray(im)
        if im.mode == "RGB" and np.array_equal(a[..., 0], a[..., 1]) and np.array_equal(a[..., 1], a[..., 2]):
            page = Image.fromarray(np.ascontiguousarray(a[..., 0]), "L")   # a grey page stays one channel
        else:
            page = im.copy()
        del a
    return page, ppm


def _pdf_write_page(put, page, k, page_limit, label, tmp, path, dpi, mp):
    """Write one rendered page, lowering its dpi until its REAL bytes fit `page_limit` -> the bytes written.

    A page over the per-page cap is not refused at once: it is rendered again at a lower dpi, and again, until it fits or
    the lowering can go no further (a floor of PDF_MIN_DPI, or a page that will not shrink). Only then is it refused, and
    the sentence gives its number and the size it really wrote. Each re-render REPLACES the page already written, so the
    page is counted once."""
    import numpy as np
    from PIL import Image
    written = put(page, False)
    if not page_limit or written <= page_limit:
        return written
    name = put.last_name
    tries = 0
    while written > page_limit and tries < PDF_DPI_TRIES:
        tries += 1
        # aim at the cap with a margin for the compression's own curve, and never below the floor
        scaled = dpi * max(0.4, min(0.95, (float(page_limit) / max(1.0, float(written))) ** 0.5))
        if scaled <= PDF_MIN_DPI or scaled >= dpi:
            break
        dpi = scaled
        page2, ppm2 = _pdf_render_page(path, k, dpi, tmp, mp, label)
        try:
            written = put(page2, False, replace=name)
        finally:
            os.remove(ppm2)
    if written > page_limit:
        raise Refused(pdf_page_too_big(label, written, page_limit, page=k))
    return written


def _decode_pdf(item, mp, put, out_limit=0, page_limit=0):
    """A PDF's pages, rendered in order and written as this app writes them.

    The exact accounting in `put` is the hard cap: a page that takes the file past `out_limit` is refused there, and
    `page_limit` is checked on each page's REAL bytes. Both are measured, never estimated from a pixels x bytes bound:
    a page of type compresses to a fraction of its pixels, and a bound that refuses it turns away files that fit by two
    orders of magnitude (a 600-dpi A4 page writes about 0.5 MB, not 90 MB).

    A file that cannot fit is still stopped early, from measured numbers: after MIN_JUDGE_PAGES pages (or a shorter file's
    every page) the total is projected from the bytes written so far and the pixels still to come at the LOWEST bytes a
    pixel of the last few pages written, and a projection clearly over the cap (PROJECT_MARGIN) is refused with the
    measured size and how to split. The projection is re-checked as the pages go on, so a file that starts heavy and stays
    heavy stops in its first pages rather than at the cap. The low rate is what keeps a volume with heavy colour front
    pages and a light body from being refused for them: it is priced at its cheapest recent pages, and a book that really
    is heavy throughout has none. A file that is not refused early and still reaches the cap stops there with the bytes
    really written, where it stopped, and a part that fits.
    """
    import numpy as np
    from PIL import Image
    path, label, pages = item["path"], item["label"], int(item["pages"])
    put.measured_cap = True      # the loop's own sentence states the real bytes and how to split (not this one)
    dpis = _pdf_plan(path, pages, label, mp)
    # each page's planned pixels, for the projection: pdftoppm's own rounding, the +1 the plan uses too
    sizes = _pdf_page_sizes(path, pages) or []
    plan_px = []
    for k, dpi in enumerate(dpis):
        w_pt, h_pt = sizes[k] if k < len(sizes) else (595.0, 842.0)
        plan_px.append(max(1, int(math.ceil(max(float(w_pt), 1.0) * dpi / 72.0)) + 1)
                       * max(1, int(math.ceil(max(float(h_pt), 1.0) * dpi / 72.0)) + 1))
    written, pixels = [], []      # each page's real bytes and its pixels, in the order they were rendered
    left = float(sum(plan_px))    # the pixels still to come
    tmp = tempfile.mkdtemp(prefix="render_", dir=os.path.dirname(put.work))
    try:
        for k, dpi in enumerate(dpis, 1):
            page, ppm = _pdf_render_page(path, k, dpi, tmp, mp, label)
            try:
                got_bytes = _pdf_write_page(put, page, k, page_limit, label, tmp, path, dpi, mp)
            finally:
                if os.path.exists(ppm):
                    os.remove(ppm)
            # The whole file's cap (it is the upload's own budget: an existing check hands one in to prove the per-file
            # accounting) is the hard cap the exact bytes decide. The sentence is the cap's own: what was really written,
            # where the run stopped, and a part that fits measured from this file's pages (not a bare "too big").
            if out_limit and sum(written) + got_bytes > out_limit:
                done = written + [got_bytes]
                per_page = float(sum(done)) / len(done)
                raise Refused(pdf_cap_too_big(label, k, pages, sum(done), per_page, out_limit))
            px = plan_px[k - 1]
            written.append(got_bytes)
            pixels.append(px)
            left -= px
            # The early projection: enough pages to judge (or all of a shorter file), and only a CLEARLY over-cap total
            if out_limit and left > 0 and len(written) >= min(MIN_JUDGE_PAGES, pages):
                projected, rate = _pdf_projection(written, pixels, left)
                if projected > out_limit * PROJECT_MARGIN:
                    raise Refused(pdf_out_too_big(label, pages, projected, out_limit, rate, len(written)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _open_checked(path, formats, label, mp):
    from PIL import Image
    from . import pageformats
    try:
        im = pageformats.open_page(path, formats)   # Pillow's open with these formats, a JPEG's tag loaders off
    except Image.DecompressionBombError:
        raise Refused(too_many_pixels(label, mp)) from None
    except Exception:
        raise Refused(not_picture(label)) from None
    if im.width * im.height > mp * 1000000:
        im.close()
        raise Refused(too_many_pixels(label, mp))
    return im


def _load(im, label):
    try:
        im.load()
    except MemoryError:
        raise
    except Exception:
        raise Refused(not_picture(label)) from None


def _decode_psd(item, mp, put, log, budget):
    """A Photoshop PSD / PSB (psd-tools): its flattened picture, the one Photoshop saved with the layers; the layers are not
    composited again here (layer effects, adjustment and text layers would come out other than in Photoshop). psd-tools
    checks what the picture will take against budget before it allocates (and the child's memory limit stands behind)."""
    import warnings
    from psd_tools import PSDImage
    from psd_tools.constants import Resource
    path, label = item["path"], item["label"]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")   # its large-picture warning: the pixel limit is checked here
            psd = PSDImage.open(path, max_alloc_bytes=budget)
            if psd.width * psd.height > mp * 1000000:
                raise Refused(too_many_pixels(label, mp))
            if not psd.has_preview():   # Maximize Compatibility off: no real flattened picture in the file
                raise Refused(NO_COMPOSITE.format(label=label))
            im = psd.topil(apply_icc=False)
            # a file without Photoshop's version resource (which says whether the flattened picture is real): a blank
            # one while a visible layer has content is taken as missing
            drawn = Resource.VERSION_INFO not in psd.image_resources and any(
                lay.is_visible() and lay.bbox[2] > lay.bbox[0] and lay.bbox[3] > lay.bbox[1] for lay in psd.descendants())
            icc = (psd.image_resources.get_data(Resource.ICC_PROFILE)
                   if Resource.ICC_PROFILE in psd.image_resources else None)
    except (Refused, MemoryError):
        raise
    except ValueError as e:
        if "allocation" in str(e).lower():   # over psd-tools' own budget: as out of memory
            raise MemoryError from None
        raise Refused(not_picture(label)) from None
    except Exception:
        raise Refused(not_picture(label)) from None
    if im is None or (drawn and _uniform(im)):
        raise Refused(NO_COMPOSITE.format(label=label))
    if isinstance(icc, (bytes, bytearray)) and icc:
        im.info["icc_profile"] = bytes(icc)
    put(normalise(im, label, log), False)


def _decode_item(i, item, work, mp, log, budget):
    from . import pageformats
    kind, path, label = item["kind"], item["path"], item["label"]
    limit = int(item.get("max_bytes") or 0)
    names, used = [], [0]

    def put(im, jpeg, replace=None):
        """Write one page and return the bytes it really weighs. `replace` = the name of the page this one replaces (a PDF
        page rendered again at a lower dpi): the file is counted once, not twice."""
        name = replace or f"{i:03d}_{len(names) + 1:04d}" + (".jpg" if jpeg and im.mode in ("L", "RGB") else ".png")
        p = os.path.join(work, name)
        im.info.pop("icc_profile", None)   # converted to sRGB, or a profile left out: no page keeps one (PNG would write it)
        if name.endswith(".jpg"):
            im.save(p, "JPEG", quality=JPEG_QUALITY, subsampling=0)
        else:
            im.save(p, "PNG", compress_level=PNG_LEVEL)
        size = os.path.getsize(p)
        if replace:
            used[0] += size - getattr(put, "last", 0)
        else:
            used[0] += size
            names.append(name)
        put.last = size
        put.last_name = name
        if limit and used[0] > limit and not getattr(put, "measured_cap", False):
            raise Refused(too_big(label, limit))
        return size      # the bytes this page really weighs (the PDF render loop projects the rest from these)
    put.work = work

    if kind == "pdf":
        # the item's max_bytes is what all its pages may weigh together (download's total cap; PDF_PAGE_MB for one page
        # of a picture set): the plan is checked against it BEFORE the first render
        _decode_pdf(item, mp, put, out_limit=limit, page_limit=int(item.get("page_bytes") or 0))
    elif kind == "tiff":
        with _open_checked(path, ("TIFF",), label, mp) as im:
            try:
                frames = tiff_frames(im, label, mp, int(item.get("cap") or 2000))
            except Refused:
                raise
            except ValueError as e:   # its fixed sentences
                raise Refused(str(e)) from None
            if item.get("first"):   # (only the first pages were asked for: download.First)
                frames = frames[:int(item["pages"])]
            for n, k in enumerate(frames, 1):
                im.seek(k)
                page_label = label if len(frames) == 1 else f"{label} (page {n})"
                _load(im, page_label)
                put(normalise(im, page_label, log), False)
    elif kind == "psd":
        _decode_psd(item, mp, put, log, budget)
    elif kind in ("picture", "page"):   # "page": always written as PNG (a page picture of the output, out/<page>.png)
        with _open_checked(path, pageformats.PAGE_FORMATS, label, mp) as im:
            jpeg = im.format == "JPEG" and kind == "picture"
            _load(im, label)
            put(normalise(im, label, log), jpeg)
    else:
        raise Refused(not_picture(label))
    return names


def _archive_read(la, download, a, work, mp):
    """The child's reading of one reader archive (a = archive()'s params): its format from its first bytes, the index
    walked with every rule as it is read, the pages in name order unpacked into work as NNNN.ext with the unpack cap,
    each page opened as a zip's page is checked. -> ([[entry name, size]], [file names] or [] when not kept, the pages it
    holds). `room` (download.First): only so many come in, the first by name; the others are counted, not unpacked."""
    path, label = a["path"], a["label"]
    page_bytes, total_bytes = int(a["page_bytes"]), int(a["total_bytes"])
    with open(path, "rb") as f:
        fmt = archive_format(f.read(8))
    if fmt is None:
        raise Refused(UNREADABLE.format(label=label))

    def opened():
        return la.file_reader(path, format_name=fmt, filter_name="none")
    try:
        with opened() as arc:
            pages = download.walk_index(arc, label, int(a["max_pages"]), int(a["n"]), (page_bytes, total_bytes),
                                        int(a["max_entries"]), a.get("room") is not None)
        pages.sort(key=lambda p: download.natural(p[0]))   # name order, as a zip's pages come
        holds = len(pages)
        if a.get("room") is not None:
            pages = pages[:int(a["room"])]
            if int(a["n"]) + len(pages) > int(a["max_pages"]):
                raise download.too_many(int(a["n"]) + len(pages), int(a["max_pages"]))
        with opened() as arc:
            files = download.unpack_pages(arc, pages, work, total_bytes, label, page_bytes) if pages else []
        # an entry the index gave no size: the size it unpacked to (within the page cap, unpack_pages)
        pages = [(name, os.path.getsize(os.path.join(work, f)) if size is None else size)
                 for (name, size), f in zip(pages, files)]
        for (name, _size), f in zip(pages, files):   # every page as a zip's is checked, before any project is made
            with open(os.path.join(work, f), "rb") as fh:
                download.check_picture(fh, f"{label}/{os.path.basename(name)}", mp)
    except ValueError as e:   # the rules' own sentences
        raise Refused(str(e)) from None
    except MemoryError:
        raise
    except Exception as e:   # libarchive's ArchiveError: its words are the only signal libarchive-c gives
        text = str(e).lower()
        if "allocate" in text or "out of memory" in text:
            raise MemoryError() from None
        if "encrypt" in text or "passphrase" in text or "password" in text:
            raise Refused(ENCRYPTED.format(label=label)) from None
        raise Refused(UNREADABLE.format(label=label)) from None
    if not a.get("keep"):
        for f in files:
            os.remove(os.path.join(work, f))
        files = []
    return [[name, int(size)] for name, size in pages], files, holds


def _archive_main(work, params, log):
    """main() for a reader archive (params["archive"], see archive())."""
    try:
        from PIL import Image, PngImagePlugin, JpegImagePlugin  # noqa: F401  (check_picture opens every page)
        from . import download
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    try:
        import libarchive
    except MemoryError:
        _say({"error": "memory"})
        return 3
    except Exception as e:   # the package, or the C library it loads, is missing
        if isinstance(e, OSError) and getattr(e, "errno", None) == 12:   # ENOMEM: it could not be mapped
            _say({"error": "memory"})
            return 3
        # what is really missing (the binding, or the C library it loads: two different fixes) goes to the server's log
        # only ("why"); the person gets the one sentence
        ok, why = libarchive_c_ok()
        _say({"refused": NO_LIBARCHIVE, "why": "libarchive could not be loaded: " + (
            why if not ok else f"{type(e).__name__} (the library was there but could not be opened)")})
        return 2
    try:
        entries, files, holds = _archive_read(libarchive, download, params["archive"], work, float(params["mp"]))
    except Refused as e:
        _say({"refused": str(e)})
        return 2
    except MemoryError:
        _say({"error": "memory"})
        return 3
    _say({"ok": {"entries": entries, "files": files, "holds": holds}, "peak": _peak()})
    return 0


def _measure_main(params, log):
    """main() for the comic check (params["measure"] = [{path}], see measure_pages): each page opened as looks.page_kind
    opens it and measured (looks.measure: a JPEG at a reduced size), or with params["load"] decoded whole and nothing
    more; one page's failure is that page's {"error"}."""
    try:
        import numpy  # noqa: F401
        from PIL import Image, PngImagePlugin, JpegImagePlugin  # noqa: F401
        from . import looks, pageformats
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    mp, out = float(params["mp"]), []
    for it in params["measure"]:
        try:
            with pageformats.open_page(it["path"]) as im:
                if im.width * im.height > mp * 1000000:   # every page was checked at upload; a page changed since is not read
                    raise ValueError(too_many_pixels(os.path.basename(it["path"]), mp))
                if params.get("load"):
                    im.load()
                out.append({"loaded": 1} if params.get("load") else looks.measure(im))
        except MemoryError:
            out.append({"error": "MemoryError: the page is too large to measure under the decode's memory limit"})
        except Exception as e:   # noqa: BLE001  (as looks.page_kind: any reader failure is that page's, "unknown")
            out.append({"error": f"{type(e).__name__}: {e}"[:300]})
    _say({"ok": {"measures": out}, "peak": _peak()})
    return 0


def _pictures_main(work, params, log):
    """main() for the translate step's pictures of one page (params["pictures"], see page_pictures): the page opened as
    the job opened it, held to the megapixels, loaded here; the step's picture (translate.page_jpeg) written as p0000.jpg,
    or each block's crop (translate.crop_png) as c<i>.png (null: a box with nothing inside), or the pieces' copying
    pictures (translate.piece_pictures): the numbered page as p0000.jpg + each piece's close-up as c<i>.jpg (null: an
    empty box)."""
    try:
        from PIL import Image, PngImagePlugin, JpegImagePlugin  # noqa: F401
        from . import pageformats, translate
        if params["pictures"].get("pieces"):
            from PIL import ImageDraw, ImageFont  # noqa: F401  (the numbered page and its labels)
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    ask, mp = params["pictures"], float(params["mp"])
    label = os.path.basename(ask["path"])
    names = []
    try:
        with pageformats.open_page(ask["path"]) as im:
            if im.width * im.height > mp * 1000000:   # every page was checked at upload; a page changed since is not read
                _say({"refused": too_many_pixels(label, mp)})
                return 2
            im.load()
            if ask.get("jpeg"):
                pieces = [translate.page_jpeg(im, int(ask["jpeg"]["side"]), int(ask["jpeg"]["quality"]))]
                names = ["p0000.jpg"]
            elif ask.get("pieces"):
                pieces = translate.piece_pictures(im, ask["pieces"], ask.get("w"), ask.get("h"))
                names = ["p0000.jpg"] + [None if b is None else f"c{i:04d}.jpg" for i, b in enumerate(pieces[1:])]
            else:
                scale = translate.crop_scale(im, ask.get("w"), ask.get("h"))
                pieces = [translate.crop_png(im, bbox, scale) for bbox in ask["crops"]]
                names = [None if b is None else f"c{i:04d}.png" for i, b in enumerate(pieces)]
            for n, b in zip(names, pieces):
                if n is not None:
                    with open(os.path.join(work, n), "xb") as f:
                        f.write(b)
    except MemoryError:
        _say({"error": "memory"})
        return 3
    except Exception as e:   # noqa: BLE001  any reader failure: the page's pictures are not made (the log says why)
        log(f"{label}: {type(e).__name__}: {e}"[:300])
        _say({"error": "unreadable"})
        return 1
    _say({"ok": {"files": names}, "peak": _peak()})
    return 0


def shrink_size(w, h, mp):
    """The size line (limits.read_page_mp): a w x h page made smaller to at most mp megapixels, the same shape -> (w', h'),
    each side scaled by one factor and rounded down (so w' x h' <= mp x 1,000,000), at least 1 px; a page within it keeps
    (w, h)."""
    w, h, cap = int(w), int(h), float(mp) * 1000000
    if w * h <= cap:
        return w, h
    s = math.sqrt(cap / (w * h))
    tw, th = max(1, min(w, int(w * s))), max(1, min(h, int(h * s)))
    if tw * th > cap:   # a side held at 1 px (a hair-thin picture): the other side takes the rest of the line
        if th == 1:
            tw = max(1, min(w, int(cap)))
        else:
            th = max(1, min(h, int(cap // tw)))
    return tw, th


# the size line's pictures: each page written back in its own format (its file keeps its name), as the import writes one
_SHRINK_SAVE = {".png": ("PNG", {"compress_level": PNG_LEVEL}), ".jpg": ("JPEG", {"quality": JPEG_QUALITY, "subsampling": 0}),
                ".jpeg": ("JPEG", {"quality": JPEG_QUALITY, "subsampling": 0}), ".webp": ("WEBP", {"quality": JPEG_QUALITY, "method": 4}),
                ".bmp": ("BMP", {}), ".gif": ("GIF", {}), ".avif": ("AVIF", {"quality": 90})}
# the modes each format is written in here (a picture in another mode is converted first: alpha kept where the format has it)
_SHRINK_MODES = {"PNG": ("L", "LA", "RGB", "RGBA"), "JPEG": ("L", "RGB"), "WEBP": ("RGB", "RGBA"), "BMP": ("L", "RGB", "RGBA"),
                 "GIF": ("L", "RGB"), "AVIF": ("RGB", "RGBA")}


def _webp_lossless(path):
    """Is the WebP at path stored without loss (a VP8L stream near its start)? Its smaller copy is then lossless too."""
    try:
        with open(path, "rb") as f:
            return b"VP8L" in f.read(64)
    except OSError:
        return False


def _shrink_one(path, name, work, to_mp, mp):
    """One page of the size line in the child -> {"keep": [w, h]} (within the line) or {"from": [w, h], "to": [w', h'],
    "file": name} (written into work as `name`, its format the page's own). The page is opened as the job opens it
    (pageformats.open_page), the pixel cap checked before any pixel is decoded; a JPEG is decoded at a reduced size where
    its format allows (draft), then scaled with Lanczos. No EXIF, no colour conversion: the pixels the reading takes, as
    common.load_rgb takes them (16-bit grey to 8 bits the same way); the colour profile, if any, goes along unchanged."""
    from PIL import Image
    from . import pageformats
    ext = os.path.splitext(path)[1].lower()
    fmt, opts = _SHRINK_SAVE[ext]
    with pageformats.open_page(path) as im:
        w, h = im.size
        if w * h > mp * 1000000:   # every page was checked at upload; a page changed since is left to the reading's refusal
            raise ValueError(too_many_pixels(os.path.basename(path), mp))
        tw, th = shrink_size(w, h, to_mp)
        if (tw, th) == (w, h):
            return {"keep": [w, h]}
        icc = im.info.get("icc_profile")
        if fmt == "JPEG" and im.format == "JPEG":
            try:
                im.draft(im.mode if im.mode in ("L", "RGB") else None, (tw, th))   # DCT scaling: at least (tw, th)
            except (ValueError, OSError):
                pass
        im.load()
        pic = im
        if pic.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):   # (as common.load_rgb: Pillow's convert would clip)
            import numpy as np
            a = np.clip(np.asarray(pic), 0, 65535).astype(np.uint32)
            pic = Image.fromarray(((a * 255 + 32767) // 65535).astype(np.uint8), "L")
        elif pic.mode == "1":
            pic = pic.convert("L")
        elif pic.mode in ("P", "PA"):
            pic = pic.convert("RGBA" if pic.mode == "PA" or "transparency" in pic.info else "RGB")
        elif pic.mode not in ("L", "LA", "RGB", "RGBA"):
            pic = pic.convert("RGB")   # CMYK, YCbCr …: as the reading converts them (load_rgb's convert("RGB"))
        allowed = _SHRINK_MODES[fmt]
        if pic.mode not in allowed:
            if pic.mode in ("LA", "RGBA") and not any(m.endswith("A") for m in allowed):   # no alpha in this format:
                bg = Image.new("RGBA", pic.size, (255, 255, 255, 255))                    # on white, as load_rgb does
                pic = Image.alpha_composite(bg, pic.convert("RGBA")).convert("RGB")
            elif pic.mode == "LA":
                pic = pic.convert("RGBA")
            else:
                pic = pic.convert("RGB")
            if pic.mode not in allowed:
                pic = pic.convert(allowed[-1] if pic.mode.endswith("A") else "RGB")
        out = pic.resize((tw, th), Image.Resampling.LANCZOS, reducing_gap=3.0)
    if fmt == "GIF" and out.mode == "RGB":
        out = out.convert("P", palette=Image.Palette.ADAPTIVE, colors=256)
    kw = dict(opts)
    if fmt == "WEBP" and _webp_lossless(path):
        kw = {"lossless": True, "method": 4}
    if icc and fmt in ("PNG", "JPEG", "WEBP", "AVIF"):
        kw["icc_profile"] = icc
    out.save(os.path.join(work, name), fmt, **kw)
    return {"from": [w, h], "to": [tw, th], "file": name}


def _shrink_main(work, params, log):
    """main() for the size line (params["shrink"] = [{path}], see shrink_pages): each page above params["to_mp"]
    megapixels written smaller into work as NNNN.<its own extension>; one page's failure is that page's {"error"} (it
    stays as it is)."""
    try:
        import numpy  # noqa: F401
        from PIL import Image, PngImagePlugin, JpegImagePlugin  # noqa: F401
        from . import pageformats  # noqa: F401
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    to_mp, mp, out = float(params["to_mp"]), float(params["mp"]), []
    for i, it in enumerate(params["shrink"]):
        path = it["path"]
        name = f"{i:04d}{os.path.splitext(path)[1].lower()}"
        try:
            out.append(_shrink_one(path, name, work, to_mp, mp))
        except MemoryError:
            out.append({"error": "MemoryError: the page is too large to make smaller under the decode's memory limit"})
        except Exception as e:   # noqa: BLE001  any reader / writer failure is that page's: it is read as it is
            # (the file's name, not its path: the sentence goes to the log)
            out.append({"error": f"{type(e).__name__}: {e}".replace(path, os.path.basename(path))[:300]})
        finally:
            try:   # a page that failed half-way leaves no file behind (its error says why)
                if out and "file" not in out[-1] and os.path.lexists(os.path.join(work, name)):
                    os.remove(os.path.join(work, name))
            except OSError:
                pass
    _say({"ok": {"pages": out}, "peak": _peak()})
    return 0


def _limit_cpu(seconds):
    """At most `seconds` of CPU time for this process (and, each its own, for what it starts: pdftoppm): the backstop for
    a child whose parent can no longer end it at its time limit."""
    try:
        import resource
        n = max(1, int(math.ceil(float(seconds))))
        _soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        top = n + 5 if hard == resource.RLIM_INFINITY else min(n + 5, hard)
        resource.setrlimit(resource.RLIMIT_CPU, (min(n, top), top))
    except (ImportError, ValueError, OSError):
        return False
    return True


def _die_with_parent(parent):
    """Ended (SIGKILL) when the process that started it ends, on Linux (PR_SET_PDEATHSIG); a child whose parent is already
    gone (or another process than the one that started it) stops at once."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(1, 9)   # PR_SET_PDEATHSIG, SIGKILL
    except (OSError, AttributeError, TypeError):
        pass
    if parent and os.getppid() != int(parent):
        os._exit(4)


def main(argv):
    """<work>; on stdin the params JSON (items [{path, kind, label, pages, max_bytes}], mp, memory_mb; or archive {…}, see
    archive(); or measure [{path}], see measure_pages; or pictures {…}, see page_pictures: not on the command line, which
    has a length limit and is shown to every process; and parent, cpu_seconds from _child) -> exit code (0 decoded,
    2 refused, 3 out of memory)."""
    work, params = argv[0], json.loads(sys.stdin.read())
    _die_with_parent(params.get("parent"))
    if params.get("cpu_seconds"):
        _limit_cpu(params["cpu_seconds"])
    if params.get("memory_mb"):
        _limit_memory(params["memory_mb"])
    log = lambda m: sys.stderr.write(f"{m}\n")   # noqa: E731
    try:
        from . import pageformats
        pageformats.quiet_tags()   # Pillow's own tag loaders stay off or bounded here too (a JPEG's dpi and MPO index, EXIF)
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    if params.get("pictures"):
        return _pictures_main(work, params, log)
    if params.get("shrink"):
        return _shrink_main(work, params, log)
    if params.get("measure"):
        return _measure_main(params, log)
    if params.get("archive"):
        return _archive_main(work, params, log)
    budget = int(float(params.get("memory_mb") or MEMORY_MB) * MB * PSD_BUDGET)
    try:
        # the libraries first, under the limit but before any pixel: a library that cannot load once a page holds the
        # memory would otherwise end as a failed import, not as a page too large
        import numpy  # noqa: F401
        from PIL import Image, ImageCms, ImageOps, PngImagePlugin, JpegImagePlugin, TiffImagePlugin  # noqa: F401
        if any(it.get("kind") == "psd" for it in params["items"]):
            import psd_tools  # noqa: F401
    except (ImportError, OSError, MemoryError):
        log("the decode libraries could not be loaded under the memory limit")
        _say({"error": "memory"})
        return 3
    try:
        files = [_decode_item(i, item, work, float(params["mp"]), log, budget) for i, item in enumerate(params["items"])]
    except Refused as e:
        _say({"refused": str(e)})
        return 2
    except MemoryError:
        _say({"error": "memory"})
        return 3
    _say({"ok": {"files": files}, "peak": _peak()})
    return 0


# ---------------------------------------------------------------- the server side
def command(work):
    return [sys.executable, "-I", "-c", BOOT, REPO, work]


def _answer(out):
    for line in reversed((out or "").splitlines()):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def _files(ans, items):
    """The child's file lists, if they are what was asked for (one list per item, one name per page, plain names)."""
    files = (ans.get("ok") or {}).get("files") if isinstance(ans.get("ok"), dict) else None
    if not isinstance(files, list) or len(files) != len(items):
        return None
    for names, it in zip(files, items):
        if not isinstance(names, list) or len(names) != len(it["out"]):
            return None
        if not all(isinstance(n, str) and _NAME.match(n) for n in names):
            return None
    return files


def _regular(path):
    """Is path a regular file of its own (not a link the child left, not a folder)? What the child wrote is moved only then."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _not_moved(log, e):
    """A file the child wrote that cannot be moved, measured or replaced here (a full disk, a folder gone): the take gives
    None, so the person gets the page's sentence (FAILED, or the archive's UNREADABLE) and not a server error. Pages moved
    before it stay where they are (each one whole: one may have taken its original's own name, so none is taken back)."""
    import errno
    log(f"[transapp] a decoded page could not be moved in ({errno.errorcode.get(e.errno, e.errno)})")
    return None


def decode(items, work_parent, mp, memory_mb=MEMORY_MB, seconds=SECONDS, log=print, stop=lambda: False, env=None,
           wait=None):
    """Decode items in the child -> [[the page's path, …] per item].
    items = [{"path": the file, "kind": "picture" | "page" (a picture always written as PNG) | "tiff" | "psd" | "pdf",
              "label": its name for a sentence,
              "out": [the path each page gets, without its extension (.png / .jpg is added)],
              "replaces": a file the first page takes the place of (removed once it is in), "max_bytes": the most all its
              pages may add up to (0: no limit)}].
    The pages are moved in only when every item is decoded; on anything else nothing is changed. Raises Stopped, or
    ValueError with one plain sentence (a fixed refusal, or TOO_LARGE / TOO_SLOW / FAILED; the child's own output goes to
    the log)."""
    if not items:
        return []
    params = {"mp": float(mp), "memory_mb": memory_mb,
              "items": [{"path": it["path"], "kind": it["kind"], "label": it["label"], "pages": len(it["out"]),
                         "max_bytes": int(it.get("max_bytes") or 0),
                         "page_bytes": int(it.get("page_bytes") or 0),
                         **({"first": 1} if it.get("first") else {})} for it in items]}

    def take(ans, work):
        files = _files(ans, items)
        if files is None or not all(_regular(os.path.join(work, n)) for names in files for n in names):
            return None
        done = []
        try:
            for names, it in zip(files, items):
                paths = []
                for name, stem in zip(names, it["out"]):
                    final = stem + os.path.splitext(name)[1]
                    os.replace(os.path.join(work, name), final)
                    paths.append(final)
                old = it.get("replaces")
                if old and os.path.abspath(old) not in (os.path.abspath(x) for x in paths):
                    try:
                        os.remove(old)
                    except FileNotFoundError:
                        pass
                done.append(paths)
        except OSError as e:
            return _not_moved(log, e)
        return done
    return _child(params, work_parent, seconds, log, stop, env, take, wait=wait)


def archive(path, label, max_pages, n, sizes, max_entries, mp, work_parent, out_dir=None, memory_mb=MEMORY_MB,
            seconds=SECONDS, log=print, stop=lambda: False, env=None, wait=None, first=None):
    """A .rar / .cbr / .7z / .cb7 at path, read in the child -> [(entry name, size, the page's path or None)] in name
    order. The child applies every rule of download.walk_index / unpack_pages as it reads, and opens every page as a zip's
    page is checked (download.check_picture); with out_dir the pages are moved there (NNNN.ext), without it they are only
    checked (check_uploads). sizes = (page bytes, total bytes); n pages are in the project already. Raises Stopped, or
    ValueError with one plain sentence: a fixed refusal, TOO_SLOW, or, for a child that crashed, ran out of memory or
    answered nonsense, UNREADABLE naming the file. The server goes on either way. An entry whose size the index does not
    give (None) is counted as it is unpacked; its size here is then the one it unpacked to. first (a download.First): only
    its pages are read (none: an empty list), and it is told how many the archive holds."""
    page_bytes, total_bytes = int(sizes[0]), int(sizes[1])
    room = None if first is None else max(0, first.most - int(n))
    params = {"mp": float(mp), "memory_mb": memory_mb,
              "archive": {"path": path, "label": label, "max_pages": int(max_pages), "n": int(n),
                          "page_bytes": page_bytes, "total_bytes": total_bytes, "max_entries": int(max_entries),
                          "keep": out_dir is not None, **({} if first is None else {"room": room})}}

    def take(ans, work):
        ok = ans.get("ok") if isinstance(ans.get("ok"), dict) else {}
        entries, files, holds = ok.get("entries"), ok.get("files"), ok.get("holds")
        if not isinstance(entries, list) or not entries and room != 0 or len(entries) > max(0, int(max_pages) - int(n)):
            return None
        if first is not None and (type(holds) is not int or len(entries) != min(room, holds)):
            return None
        if not all(isinstance(e, list) and len(e) == 2 and isinstance(e[0], str) and type(e[1]) is int
                   and 0 <= e[1] <= page_bytes for e in entries):
            return None
        if out_dir is None:
            return [(e[0], e[1], None) for e in entries] if files == [] else None
        if (not isinstance(files, list) or len(files) != len(entries) or len(set(map(str, files))) != len(files)
                or not all(isinstance(f, str) and _PAGE.match(f) for f in files)):
            return None
        total, done = 0, []
        try:
            for f, e in zip(files, entries):
                p = os.path.join(work, f)
                if not _regular(p) or os.path.getsize(p) > e[1]:
                    return None
                total += os.path.getsize(p)
            if total > total_bytes:
                return None
            for f, e in zip(files, entries):
                final = os.path.join(out_dir, f)
                os.replace(os.path.join(work, f), final)
                done.append((e[0], e[1], final))
        except OSError as err:
            return _not_moved(log, err)
        if first is not None:
            first.take(int(n), holds)
        return done
    return _child(params, work_parent, seconds, log, stop, env, take, dead=UNREADABLE.format(label=label), wait=wait)


# ---------------------------------------------------------------- the comic check, measured in the child
MEASURE_PAGES = 16    # pages one measuring child reads before the import lock is given back (a waiting upload goes next)
_MEASURE_KEYS = 64    # the most numbers one page's measures may hold


def _numbers(m):
    """Is m what looks.measure gives: a small dict of plain numbers (no bool, nothing infinite)?"""
    if not isinstance(m, dict) or not m or len(m) > _MEASURE_KEYS:
        return False
    for k, v in m.items():
        if not isinstance(k, str) or len(k) > 40 or isinstance(v, bool) or not isinstance(v, (int, float)):
            return False
        if isinstance(v, float) and not math.isfinite(v):
            return False
    return True


def measure_pages(paths, work_parent, mp, memory_mb=MEMORY_MB, seconds=SECONDS, log=print, stop=lambda: False,
                  env=None, wait=None, load=False):
    """The comic check's measures of page files (looks.measure), taken by the decode child: no page's pixels are decoded
    in this process -> [measures, or {"error": what failed}] per path. load: does each page decode whole? {"loaded": 1}
    instead of its measures (projfile.load_sources). Raises Stopped, or ValueError with one plain
    sentence for a child that ran out of time (TOO_SLOW), of memory (TOO_LARGE) or answered nonsense (FAILED)."""
    paths = [os.path.abspath(p) for p in paths]
    if not paths:
        return []
    params = {"mp": float(mp), "memory_mb": memory_mb, "measure": [{"path": p} for p in paths], "load": bool(load)}

    def take(ans, work):
        got = (ans.get("ok") or {}).get("measures") if isinstance(ans.get("ok"), dict) else None
        if not isinstance(got, list) or len(got) != len(paths):
            return None
        out = []
        for m in got:
            if isinstance(m, dict) and list(m) == ["error"] and isinstance(m["error"], str):
                out.append({"error": m["error"][:300]})
            elif _numbers(m):
                out.append(m)
            else:
                return None
        return out
    return _child(params, work_parent, seconds, log, stop, env, take, wait=wait)


PICTURE_BYTES = 16 * MB    # one picture the child makes for the translate step (a 1024-px JPEG, a 512-px PNG crop: < 1 MB)
PICTURES_BYTES = 256 * MB  # all of one page's pictures together
_MAGIC = {".jpg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n"}


def _piece_boxes(boxes):
    """The pieces' boxes for the child: a list of at most translate.PIECE_MAX boxes of four finite numbers each; anything
    else raises ValueError (a layout is the app's own file, so this is a bug or a tampered file, never a page's fault)."""
    from . import translate
    if not isinstance(boxes, (list, tuple)) or len(boxes) > translate.PIECE_MAX:
        raise ValueError("the pieces' boxes are not a list of at most %d boxes" % translate.PIECE_MAX)
    out = []
    for b in boxes:
        if not isinstance(b, (list, tuple)) or len(b) != 4:
            raise ValueError("a piece's box is not four numbers")
        v = []
        for x in b:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
                raise ValueError("a piece's box is not four finite numbers")
            v.append(float(x))
        out.append(v)
    return out


def _size_of(v):
    """A layout's page width / height for the child: a finite number over 0, or None (the picture's own size)."""
    if v is None or isinstance(v, bool):
        return None
    if not isinstance(v, (int, float)) or not math.isfinite(float(v)) or float(v) <= 0:
        raise ValueError("the page size is not a positive number")
    return float(v)


def page_pictures(path, ask, work_parent, mp, memory_mb=MEMORY_MB, seconds=SECONDS, log=print, stop=lambda: False,
                  env=None, wait=None):
    """The translate step's pictures of one page, made by the decode child, so the page's pixels are never decoded in
    this process: ask = {"jpeg": {"side", "quality"}} (the picture sent with a translation request: translate.page_jpeg)
    or {"crops": [bbox, …], "w", "h"} (the reading step's crops: translate.crop_png per box, the layout a w x h page)
    or {"pieces": [bbox, …], "w", "h"} (the finder's pieces copied by the translator model: translate.piece_pictures, the
    numbered page first, then a close-up per box; at most translate.PIECE_MAX finite boxes, else ValueError)
    -> [the file's bytes] (crops / close-ups: None for a box with nothing inside). This process only reads what the child wrote,
    after checking its names, that each is a regular file, its size and its first bytes (a JPEG's or a PNG's); it never
    opens one with Pillow. Raises Stopped, or ValueError with one plain sentence (a page over the megapixels, TOO_SLOW,
    TOO_LARGE, FAILED; the child's own output goes to the log)."""
    path = os.path.abspath(path)
    if ask.get("jpeg"):
        job = {"path": path, "jpeg": {"side": int(ask["jpeg"]["side"]), "quality": int(ask["jpeg"]["quality"])}}
        want = ["p0000.jpg"]
    elif "pieces" in ask:
        boxes = _piece_boxes(ask["pieces"])
        if not boxes:
            return []
        w, h = _size_of(ask.get("w")), _size_of(ask.get("h"))
        job = {"path": path, "pieces": boxes, "w": w, "h": h}
        want = ["p0000.jpg"] + [f"c{i:04d}.jpg" for i in range(len(boxes))]
    else:
        boxes = [[float(v) for v in bbox[:4]] for bbox in ask["crops"]]
        if not boxes:
            return []
        w, h = ask.get("w"), ask.get("h")
        job = {"path": path, "crops": boxes, "w": float(w) if w else None, "h": float(h) if h else None}
        want = [f"c{i:04d}.png" for i in range(len(boxes))]
    params = {"mp": float(mp), "memory_mb": memory_mb, "pictures": job}

    def take(ans, work):
        got = (ans.get("ok") or {}).get("files") if isinstance(ans.get("ok"), dict) else None
        if not isinstance(got, list) or len(got) != len(want):
            return None
        out, total = [], 0
        for name, n in zip(want, got):
            if n is None and name.startswith("c"):   # a crop box with nothing inside
                out.append(None)
                continue
            p = os.path.join(work, name)
            if n != name or not _regular(p):
                return None
            try:   # never through a link, even one made after the check above
                fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd, "rb") as f:
                    data = f.read(PICTURE_BYTES + 1)
            except OSError:
                return None
            total += len(data)
            if len(data) > PICTURE_BYTES or total > PICTURES_BYTES or not data.startswith(_MAGIC[name[-4:]]):
                return None
            out.append(data)
        return out
    return _child(params, work_parent, seconds, log, stop, env, take, wait=wait)


SHRINK_BYTES = 64 * MB   # one page the size line writes (4 MP: about 12 MB as an uncompressed PNG, 16 MB as a BMP)
# a page's own format, from its first bytes (the size line's files are checked so before they replace a page)
_SHRINK_MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",), ".bmp": (b"BM",),
                 ".gif": (b"GIF87a", b"GIF89a")}


def _shrink_magic(ext, head):
    """Does head (a file's first 16 bytes) start as a file of this extension does?"""
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".avif":
        return head[4:8] == b"ftyp"
    return any(head.startswith(m) for m in _SHRINK_MAGIC.get(ext, ()))


def _dims(v):
    """[w, h]: two whole numbers over 0 (not bool) -> (w, h), else None."""
    if not isinstance(v, list) or len(v) != 2:
        return None
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in v):
        return None
    return int(v[0]), int(v[1])


def shrink_pages(paths, work_parent, to_mp, mp, memory_mb=MEMORY_MB, seconds=SECONDS, log=print, stop=lambda: False,
                 env=None, wait=None):
    """The size line (limits.read_page_mp): each page file above to_mp megapixels made smaller
    to it by the decode child, so no page's pixels are decoded in this process, and put in its own place (the same name
    and format) -> per path: {"from": (w, h), "to": (w', h')} (made smaller), {"keep": (w, h)} (within the line), or
    {"error": what failed} (left as it is: the reading takes it, or refuses it, as ever). This process only moves the
    child's files, after checking each one's name, that it is a regular file, its size, its first bytes (its own format)
    and the sizes the child gave (the line's own, shrink_size); it never opens one with Pillow. A page is replaced by a
    rename (whole or not at all); a run cut off half-way leaves pages made smaller and pages as they were, each whole.
    Raises Stopped, or ValueError with one plain sentence for a child that ran out of time (TOO_SLOW), of memory
    (TOO_LARGE) or answered nonsense (FAILED): nothing more is moved then."""
    paths = [os.path.abspath(p) for p in paths]
    if not paths:
        return []
    for p in paths:
        if os.path.splitext(p)[1].lower() not in _SHRINK_SAVE:
            raise ValueError(f"{os.path.basename(p)}: not a page picture")
    params = {"mp": float(mp), "to_mp": float(to_mp), "memory_mb": memory_mb, "shrink": [{"path": p} for p in paths]}

    def take(ans, work):
        got = (ans.get("ok") or {}).get("pages") if isinstance(ans.get("ok"), dict) else None
        if not isinstance(got, list) or len(got) != len(paths):
            return None
        plan = []
        for i, (path, g) in enumerate(zip(paths, got)):
            if not isinstance(g, dict):
                return None
            if list(g) == ["error"] and isinstance(g["error"], str):
                plan.append({"error": g["error"][:300]})
                continue
            if list(g) == ["keep"] and _dims(g["keep"]):
                plan.append({"keep": _dims(g["keep"])})
                continue
            ext = os.path.splitext(path)[1].lower()
            src, dst = _dims(g.get("from")), _dims(g.get("to"))
            if set(g) != {"from", "to", "file"} or g["file"] != f"{i:04d}{ext}" or not src or not dst \
                    or dst != shrink_size(src[0], src[1], to_mp) or dst == src:
                return None
            f = os.path.join(work, g["file"])
            if not _regular(f):
                return None
            try:   # never through a link, even one made after the check above
                fd = os.open(f, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd, "rb") as fh:
                    head = fh.read(16)
                    size = os.fstat(fh.fileno()).st_size
            except OSError:
                return None
            if size > SHRINK_BYTES or not _shrink_magic(ext, head):
                return None
            plan.append({"from": src, "to": dst, "file": f, "path": path})
        out = []
        for it in plan:
            if "file" in it:
                try:
                    os.replace(it["file"], it["path"])
                except OSError as e:   # (a full disk, a folder gone): this page stays as it was
                    out.append({"error": f"not moved in: {type(e).__name__}"})
                    continue
                out.append({"from": it["from"], "to": it["to"]})
            else:
                out.append(it)
        return out
    return _child(params, work_parent, seconds, log, stop, env, take, wait=wait)


@contextlib.contextmanager
def measuring(paths, work_parent, mp, decode=None, log=print):
    """While open (in this thread), looks.page_kind has the decode child measure the pages (looks.READER): `paths` = the
    pages the check is likely to ask for, in its order; each child run takes the page asked for and the next ones of that
    list not measured yet, MEASURE_PAGES at most, so the import lock is given back between runs and a Stop is seen. A
    page outside the list is measured on its own. A child that fails makes its pages `unknown` (with its sentence), as a
    page that cannot be read: the check informs, it never stops the run. decode = the project's limits and its stop
    (see download._decode)."""
    from . import looks
    d = decode or {}
    order = [os.path.abspath(p) for p in paths]
    done = {}

    def read(path):
        key = os.path.abspath(path)
        if key not in done:
            i = order.index(key) if key in order else -1
            chunk = [p for p in order[i:] if p not in done][:MEASURE_PAGES] if i >= 0 else [key]
            try:
                got = measure_pages(chunk, work_parent, mp, memory_mb=d.get("memory_mb") or MEMORY_MB,
                                    seconds=d.get("seconds") or SECONDS, log=log, stop=d.get("stop") or (lambda: False),
                                    wait=d.get("wait"))
            except ValueError as e:   # the child itself failed: its pages are unknown, with its sentence
                got = [{"error": f"ValueError: {e}"[:300]}] * len(chunk)
            done.update(zip(chunk, got))
        return done[key]
    token = looks.READER.set(read)
    try:
        yield
    finally:
        looks.READER.reset(token)


def _cores():
    """The processors this process may run on: as many threads as a decoder of the child may use (Pillow's AVIF decoder
    starts one a processor, by this same count)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def _cpu_seconds(seconds):
    """The child's CPU limit for a decode of `seconds` (the wall-clock limit its parent keeps): that time on every
    processor it may use, since CPU time counts every thread (an AVIF decodes on all of them). So it never ends a decode
    before its wall-clock limit would; it is the backstop that holds when the parent cannot end it."""
    return max(1, int(math.ceil(float(seconds)))) * _cores()


def _child(params, work_parent, seconds, log, stop, env, take, dead=None, wait=None):
    """Run the child on params in a new folder under work_parent; take(answer, folder) checks its answer and moves its
    files out (None: not what was asked for). dead = the sentence for a child that crashed, ran out of memory or answered
    nonsense (default: TOO_LARGE for memory and a signal, FAILED for the rest). One child at a time in this process (the
    import lock): wait = the most seconds to wait for it (None: as long as it takes), then picture_gate.Busy (503 busy:
    a request); stop() is looked at while waiting and while the child runs. The child gets a CPU limit of its own and
    ends with this process (main). An interrupt (SIGINT, in the main thread) gives the turn back too, if this call had
    it: every later decode of this process would wait for one that stays taken."""
    os.makedirs(work_parent, exist_ok=True)
    since = time.monotonic()
    mine, work = [], None   # mine: [True] once the turn is this call's
    try:
        while True:
            # the turn is taken and noted in one step of the interpreter (extend calls map calls acquire, all of it C): an
            # interrupt comes between two steps, so never after the taking and before the note
            mine.extend(filter(None, map(_one.acquire, (True,), (0.5,))))
            if mine:
                break
            if stop():
                raise Stopped()
            if wait is not None and time.monotonic() - since >= float(wait):
                from . import picture_gate
                raise picture_gate.Busy()
        if stop():
            raise Stopped()
        from . import config
        work = tempfile.mkdtemp(prefix="decode_", dir=work_parent)
        p = subprocess.Popen(command(work), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, cwd=REPO, start_new_session=True,
                             env=env if env is not None else config.child_env(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                                                                              MKL_NUM_THREADS="1"))
        try:
            deadline = time.monotonic() + float(seconds)
            late = stopped = False
            # given once: communicate() keeps feeding it across its timeouts
            send = json.dumps(dict(params, parent=os.getpid(), cpu_seconds=_cpu_seconds(seconds)))
            while True:
                try:
                    out, err = p.communicate(input=send, timeout=max(0.01, min(0.5, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    send = None
                    stopped = stop()
                    late = not stopped and time.monotonic() >= deadline
                    if stopped or late:
                        _kill(p)
                        out, err = p.communicate()
                        break
        finally:
            if p.poll() is None:
                _kill(p)
                p.wait()
        if stopped or stop():
            raise Stopped()
        if late or p.returncode == -signal.SIGXCPU:   # or its own CPU limit (_limit_cpu): that time on every processor
            log(f"[transapp] decoding the pages ran out of time ({float(seconds):g} s"
                f"{'' if late else f', {_cpu_seconds(seconds)} s of CPU'})")
            raise ValueError(TOO_SLOW.format(float(seconds)))
        ans = _answer(out)
        if p.returncode == 2 and isinstance(ans.get("refused"), str):
            if isinstance(ans.get("why"), str):   # the cause behind a fixed sentence: for the log, not the person
                log(f"[transapp] {ans['why'][:500]}")
            raise ValueError(ans["refused"])
        done = take(ans, work) if p.returncode == 0 else None
        if done is None:
            log(f"[transapp] decoding the pages stopped (code {p.returncode}):\n{(err or '')[-1500:]}")
            if dead:
                raise ValueError(dead)
            if ans.get("error") == "memory" or p.returncode < 0:   # out of memory, or killed (the system's OOM killer)
                raise ValueError(TOO_LARGE)
            raise ValueError(FAILED)
        if err and err.strip():
            log(f"[transapp] decoding the pages: {err.strip()[-600:]}")
        return done
    finally:
        try:
            if work:
                shutil.rmtree(work, ignore_errors=True)
        finally:   # (an interrupt inside the clean-up too)
            if mine:
                _one.release()


def _kill(p):
    """The child and the pdftoppm it may be running (its own session): all of them."""
    try:
        os.killpg(p.pid, 9)
    except (OSError, AttributeError):
        p.kill()
