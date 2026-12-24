# SPDX-License-Identifier: AGPL-3.0-only
"""The picture formats a page may be in, and the one way to open one.

A page's bytes come from a client (an upload, a zip) or from a link (a picture, an archive), and Pillow reads whatever
format it finds there, not what the name says: a PostScript file named "001.png" reaches Ghostscript, and an ICNS's header
can declare 512 x 512 while its embedded PNG is 13,000 x 13,000. So every open of a page or of a picture a client or a link
gave goes through `open_page`, which gives Pillow the formats below and nothing else. A file outside them is refused before
anything is decoded.

This module imports only Pillow, and only when it is called: the server and the GPU worker both import it, and neither
should pull in the other's dependencies for it.
"""
import struct

# The formats a page may be in: the ones download.PAGE_EXT names. MPO (a camera's multi-picture JPEG) is NOT a name here:
# Pillow has no "MPO" plugin to look up — MPO is a JPEG variant its JPEG plugin detects and reports as "MPO" — and naming it
# raises KeyError on every file the JPEG plugin does not claim. A real MPO opens under "JPEG" below as its first picture
# (see quiet_tags: its multi-picture index is not read, so it comes back as a plain JPEG).
PAGE_FORMATS = ("PNG", "JPEG", "WEBP", "BMP", "GIF", "AVIF")
# a drawing layer the page sends is always a PNG the page itself drew
DRAW_FORMATS = ("PNG",)

# What Pillow's EXIF loader may copy (see quiet_tags): the bytes one directory of an EXIF block has it read, 12 an entry
# plus every value the entry names (a camera's whole block, up to its 64 KB JPEG segment, fits), and the 'Exif\0\0' heads
# before the block (pageimport.exif_turn skips as many).
EXIF_LOAD = 64 * 1024
EXIF_HEADS = 16
# Pillow's four classic TIFF heads, the only ones walked here. Pillow takes two more (its BigTIFF ones, PREFIXES): it reads
# "MM\0+" as a classic big-endian block, unbounded, and an EXIF block in either is no camera's, so it loads nothing.
_TIFF = (b"MM\x00\x2a", b"II\x2a\x00", b"MM\x2a\x00", b"II\x00\x2a")
# Pillow's unit sizes for every type it reads (a type it does not know is skipped, as there)
_UNIT = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}


def _no_dpi(self):
    """(JpegImageFile._read_dpi_from_exif, switched off: see quiet_tags)"""


def _no_mp(self):
    """(JpegImageFile._getmp, switched off: see quiet_tags)"""
    return None


def _walk(data, base, e, off):
    """What Pillow's directory reader (ImageFileDirectory_v2.load) copies for the directory at off of the EXIF block that
    starts at data[base:]: -> (bytes: 12 for each entry it reads and each value it reads, the last Orientation entry's 12
    bytes when its value is in the entry, else None). Walked as Pillow walks: a value out of the block ends the directory
    (what is there is read first)."""
    size = len(data) - base
    if off + 2 > size:
        return 0, None
    count = struct.unpack_from(e + "H", data, base + off)[0]
    count = min(count, max(0, (size - off - 2) // 12))   # an entry cut short ends the directory, as there
    spent, turn = 0, None
    for k in range(count):
        at = base + off + 2 + 12 * k
        tag, typ, n = struct.unpack_from(e + "HHI", data, at)
        spent += 12
        unit = _UNIT.get(typ)
        if unit is None or n == 0:   # skipped by Pillow, unread
            continue
        if n * unit > 4:
            where = struct.unpack_from(e + "I", data, at + 8)[0]
            spent += max(0, min(n * unit, size - where))
            if where + n * unit > size:
                break
            if tag == 0x0112:
                turn = None
        elif tag == 0x0112:
            turn = bytes(data[at:at + 12])
    return spent, turn


def _exif_load(self, data):
    """Image.Exif.load held to EXIF_LOAD and EXIF_HEADS (see quiet_tags)."""
    load = _real["load"]
    if not isinstance(data, (bytes, bytearray)) or data == self._loaded_exif:
        return load(self, data)
    skip = 0
    while data.startswith(b"Exif\x00\x00", skip):
        if skip == 6 * EXIF_HEADS:   # more heads than exif_turn skips: nothing is loaded
            load(self, b"")
            self._loaded_exif = data
            return
        skip += 6
    body = bytes(data[skip:])
    if not body:
        return load(self, body)
    if body[:4] not in _TIFF or len(body) < 8:
        # not a classic TIFF head, or cut before its first directory: nothing is loaded (Pillow would raise on most such
        # heads, and read "MM\0+" whole)
        load(self, b"")
        self._loaded_exif = data
        return
    e = "<" if body[:2] == b"II" else ">"
    spent, turn = _walk(body, 0, e, struct.unpack_from(e + "I", body, 4)[0])
    if spent <= EXIF_LOAD:
        load(self, body)
    else:   # over the budget: its orientation only, as Pillow reads it from that one entry
        load(self, body[:4] + struct.pack(e + "IH", 8, 1 if turn else 0) + (turn or b"") + bytes(4))
    self._loaded_exif = data


def _exif_ifd(self, offset, group=None):
    """Image.Exif._get_ifd_dict (a directory the block points at: the Exif, GPS or interop one, the next one) held to
    EXIF_LOAD: a directory over it is not read (see quiet_tags)."""
    fp, head = getattr(self, "fp", None), getattr(self, "head", b"")
    if hasattr(fp, "getvalue"):
        if head[:4] not in _TIFF:   # a head not walked here (see _TIFF): its directories are not read
            return None
        if isinstance(offset, int):
            e = "<" if head[:2] == b"II" else ">"
            if offset < 0 or _walk(fp.getvalue(), 0, e, offset)[0] > EXIF_LOAD:
                return None
    return _real["ifd"](self, offset, group)


_quiet = []
_real = {}


def quiet_tags():
    """Pillow runs tag loaders of its own inside Image.open, before a caller can look. A JPEG's: the dpi from the EXIF
    block when the JFIF header gives none (getexif over every APP1 Exif segment joined, so the block is as long as the
    file), and a camera's multi-picture (MPF) index (every entry unpacked). An AVIF's: its whole EXIF item, to read the
    orientation (Image.Exif.load), and the directories it points at when the item's orientation is not the file's own
    turn (tobytes). Many entries pointing at one value area make any of them take gigabytes from a small page, and every
    'Exif\\0\\0' head before a block costs a copy of the block, so a block of heads alone takes minutes. The app uses
    neither the dpi nor an MPO's other pictures nor any tag but the turn (read by pageimport.exif_turn, within its own
    budget), so in every process that opens a page through open_page, and in the decode child (pageimport.main), for good:
    the JPEG's two loaders are switched off (no "dpi" in im.info; an MPO opens as its first picture), and Pillow's EXIF
    loader, whatever the format, reads a directory only within EXIF_LOAD and a block after at most EXIF_HEADS heads. A
    block over that gives Pillow its Orientation entry alone (or nothing), so the turn an AVIF opens with is the one
    Pillow gives it; a directory over it, pointed at from the block, is left out."""
    if _quiet:
        return
    from PIL import Image, JpegImagePlugin
    JpegImagePlugin.JpegImageFile._read_dpi_from_exif = _no_dpi
    JpegImagePlugin.JpegImageFile._getmp = _no_mp
    _real.update(load=Image.Exif.load, ifd=Image.Exif._get_ifd_dict)
    Image.Exif.load = _exif_load
    Image.Exif._get_ifd_dict = _exif_ifd
    _quiet.append(True)


def open_page(fp, formats=None):
    """`PIL.Image.open(fp)` (a path, a file object or a BytesIO) for a page or a picture a client or a link gave: Pillow
    sees only `formats` (PAGE_FORMATS by default), so a format outside the list is refused instead of being handed to a
    decoder — and nothing is decoded before the format is known; Pillow's own tag loaders are switched off or held to a
    small budget (quiet_tags). Raises PIL.UnidentifiedImageError for a file outside the list (the same exception an
    unreadable file gave before), so a caller's existing sentence for that stands."""
    from PIL import Image
    quiet_tags()
    return Image.open(fp, formats=PAGE_FORMATS if formats is None else formats)
