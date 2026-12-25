# SPDX-License-Identifier: AGPL-3.0-only
"""A page's drawing (CONTRACT §2.6): edit layers above the lettered page, stored in the project folder.

    draw/<page>.json        {"v": 1, "rev": n, "w": px, "h": px, "frames": [frame shape, …], "parts": ["mul", "top", "frames"]}
    draw/<page>.mul.png     RGBA, blended by multiply (fills that keep the page's lines visible)
    draw/<page>.top.png     RGBA, normal blend (brush paint, erase to paper, cover fills)
    draw/<page>.frames.png  RGBA, the frame shapes drawn (normal blend)

Undo is the page's history (transapp/history.py): it keeps copies of earlier versions (`copy_out`) and puts one back
(`copy_in`) under a new rev. The lettered page (`out/<page>.png`) is never changed. This module only stores the files and flattens a page for export;
the drawing itself (fills, strokes, frame shapes) is done by `mcp/draw_core.mjs`, and `flatten` uses its integer
formulas so both give the same pixels. `rev` only grows (a cleared page keeps its number), so a picture address with
`?v=<rev>` never names two different pictures.
"""
import base64
import binascii
import contextlib
import io
import json
import math
import os
import threading
import zlib

import numpy as np
from PIL import Image
from . import pageformats, picture_gate

PARTS = ("mul", "top", "frames")
MAX_PART_BYTES = 24 * 1024 * 1024    # one layer picture (PNG bytes)
MAX_FRAMES = 200                     # frame shapes on one page
MIN_FRAME_POINTS, MAX_FRAME_POINTS = 3, 24
MIN_FRAME_WIDTH, MAX_FRAME_WIDTH = 1, 60
MAX_COVER_WIDTH = 120
MAX_COORD = 65536
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MODES = ("RGBA", "RGB", "LA", "L", "P", "1")   # 8-bit pictures (the core's PNG reader keeps only the high byte of 16 bits)
KEEP = object()                      # write(): this layer stays as it is


class DrawError(ValueError):
    """A refused drawing: code = bad_draw | too_big | no_page | stale; status = the HTTP status the server answers."""
    status = 400

    def __init__(self, code, msg, status=400):
        super().__init__(msg)
        self.code, self.status = code, status


class Stale(DrawError):
    """base_rev is not the stored rev: the page changed meanwhile (read it again)."""

    def __init__(self, rev):
        super().__init__("stale", f"the drawing changed meanwhile (now rev {rev}): read it again", 409)
        self.rev = rev


# ---------------------------------------------------------------- paths and the per-page lock
class Locks:
    """One lock per key (a project's folder, a page of it): `with locks(key):`. A key is kept only while somebody holds
    its lock or waits for it, so a process that works on many projects keeps no path of the ones it is done with. Two
    that ask for the same key at the same time always get the same lock: it is counted before it is waited for, and goes
    with the last one. make = threading.RLock: the thread that holds a key may take it again."""

    def __init__(self, make=threading.Lock):
        self._make, self._guard, self._held = make, threading.Lock(), {}   # key -> [the lock, how many hold it or wait]

    @contextlib.contextmanager
    def __call__(self, key):
        with self._guard:
            entry = self._held.get(key)
            if entry is None:
                entry = self._held[key] = [self._make(), 0]
            entry[1] += 1
        try:
            with entry[0]:
                yield
        finally:
            with self._guard:
                entry[1] -= 1
                if not entry[1]:
                    del self._held[key]


_locks = Locks()


def _lock(project_dir, page):
    return _locks((os.path.realpath(project_dir), page))


def check_page(page):
    """A page name as a file name part: no folder, no hidden name."""
    if not isinstance(page, str) or not page or page.startswith(".") or any(c in page for c in "/\\\0") \
            or page != os.path.basename(page):
        raise DrawError("no_page", "no such page in this project", 404)
    return page


def _dir(project_dir, prev=False):
    # prev: the folder where an earlier version of this store kept its one-level undo copy (only cleaned up now)
    return os.path.join(project_dir, "draw", "prev") if prev else os.path.join(project_dir, "draw")


def part_path(project_dir, page, part, prev=False):
    return os.path.join(_dir(project_dir, prev), f"{check_page(page)}.{part}.png")


def _json_path(project_dir, page, prev=False):
    return os.path.join(_dir(project_dir, prev), check_page(page) + ".json")


def split_name(name):
    """"<page>.<part>.png" (a layer picture's file name) -> (page, part), or None."""
    for part in PARTS:
        suffix = f".{part}.png"
        if isinstance(name, str) and name.endswith(suffix) and len(name) > len(suffix):
            return name[:-len(suffix)], part
    return None


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    _remove(tmp)   # never written in place: a leftover could be a hard link to a file the page history keeps
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _write_json(path, obj):
    _write_atomic(path, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def page_size(project_dir, page):
    """(w, h) of the lettered page `out/<page>.png` (header only), or None when it is not there."""
    try:
        with Image.open(os.path.join(project_dir, "out", check_page(page) + ".png")) as im:
            return im.size
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _empty(rev=0):
    return {"v": 1, "rev": rev, "w": None, "h": None, "frames": [], "parts": []}


def _meta(project_dir, page, prev=False):
    d = _read_json(_json_path(project_dir, page, prev))
    if d is None:
        return None
    parts = [p for p in PARTS if p in (d.get("parts") or [])]
    return {"v": 1, "rev": int(d.get("rev") or 0), "w": d.get("w"), "h": d.get("h"),
            "frames": d.get("frames") if isinstance(d.get("frames"), list) else [], "parts": parts}


def _is_empty(m):
    return not m["parts"] and not m["frames"]


# ---------------------------------------------------------------- checks of what a writer sends
def _q16(v):
    return math.floor(v * 16 + 0.5) / 16   # as the core's Math.round(v * 16) / 16


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < lo or v > hi:
        raise DrawError("bad_draw", f"{what} must be a number from {lo} to {hi}")
    return v


def _int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return None


def _color(c, what):
    s = c.strip().lower() if isinstance(c, str) else ""
    if len(s) == 7 and s[0] == "#" and all(ch in "0123456789abcdef" for ch in s[1:]):
        return s
    if len(s) == 4 and s[0] == "#" and all(ch in "0123456789abcdef" for ch in s[1:]):
        return "#" + "".join(ch * 2 for ch in s[1:])
    raise DrawError("bad_draw", f"{what} must be \"#rrggbb\"")


def _outline(pts, what):
    """3 – 24 corners of a closed outline, rounded to 1/16 px, repeated neighbours dropped (as the core's normFrame)."""
    if not isinstance(pts, list) or not MIN_FRAME_POINTS <= len(pts) <= MAX_FRAME_POINTS:
        raise DrawError("bad_draw", f"{what}: {MIN_FRAME_POINTS} – {MAX_FRAME_POINTS} corners [x, y]")
    out = []
    for p in pts:
        if not isinstance(p, list) or len(p) != 2:
            raise DrawError("bad_draw", f"{what}: each corner is [x, y]")
        x, y = (_q16(_num(v, -MAX_COORD, MAX_COORD, what + " corner")) for v in p)
        if not out or out[-1] != [x, y]:
            out.append([x, y])
    while len(out) > 1 and out[0] == out[-1]:
        out.pop()
    if len(out) < MIN_FRAME_POINTS:
        raise DrawError("bad_draw", f"{what}: at least {MIN_FRAME_POINTS} different corners")
    return [[int(v) if float(v).is_integer() else v for v in p] for p in out]


def check_frames(frames):
    """The frame shape list (spec: id, panel, pts, width, color, cover, cover_width) checked and completed like the core's
    normFrame; ids unique. -> the list to store."""
    if not isinstance(frames, list) or len(frames) > MAX_FRAMES:
        raise DrawError("bad_draw", f"frames: a list of at most {MAX_FRAMES} frame shapes")
    out, ids = [], set()
    for f in frames:
        if not isinstance(f, dict):
            raise DrawError("bad_draw", "frames: each frame shape is an object")
        fid = _int(f.get("id"))
        if fid is None or fid < 0:
            raise DrawError("bad_draw", "frames: id is a whole number >= 0")
        if fid in ids:
            raise DrawError("bad_draw", f"frames: id {fid} is used twice")
        ids.add(fid)
        panel = f.get("panel")
        if panel is not None:
            panel = _int(panel)
            if panel is None or panel < 0:
                raise DrawError("bad_draw", f"frame {fid}: panel is a whole number >= 0 or null")
        pts = _outline(f.get("pts"), f"frame {fid}")
        width = _q16(_num(f.get("width"), MIN_FRAME_WIDTH, MAX_FRAME_WIDTH, f"frame {fid}: width"))
        color = "#000000" if f.get("color") is None else _color(f.get("color"), f"frame {fid}: color")
        cover = None if f.get("cover") is None else _outline(f.get("cover"), f"frame {fid} cover")
        cw = f.get("cover_width")
        cw = min(MAX_COVER_WIDTH, width + 2) if cw is None else _q16(_num(cw, 1, MAX_COVER_WIDTH, f"frame {fid}: cover_width"))
        out.append({"id": fid, "panel": panel, "pts": pts, "width": width, "color": color, "cover": cover,
                    "cover_width": cw})
    return out


def decode_b64(v, what):
    """A layer as sent in JSON: base64 PNG (a "data:image/png;base64," prefix is allowed), None (remove) -> bytes / None."""
    if v is None:
        return None
    if not isinstance(v, str):
        raise DrawError("bad_draw", f"{what}: a base64 PNG or null")
    s = v.split(",", 1)[1] if v.startswith("data:") else v
    if len(s) // 4 * 3 > MAX_PART_BYTES + 3:
        raise DrawError("too_big", f"{what}: at most {MAX_PART_BYTES // (1024 * 1024)} MB", 413)
    try:
        return base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise DrawError("bad_draw", f"{what}: not base64") from None


# bits per pixel of each way Pillow reads a PNG's rows (its PngImagePlugin._MODES), for the row length
_RAW_BITS = {"1": 1, "L;2": 2, "L;4": 4, "L": 8, "I;16B": 16, "RGB": 24, "RGB;16B": 48, "P;1": 1, "P;2": 2, "P;4": 4,
             "P": 8, "LA": 16, "LA;16B": 32, "RGBA": 32, "RGBA;16B": 64}
_IN_STEP = 64 * 1024     # compressed bytes handed to the inflater at a time …
_OUT_STEP = 1024 * 1024  # … and at most this many bytes of rows taken out of it at a time
_FILTERS = bytes(range(5))   # the PNG row filters: none, sub, up, average, Paeth


class _Damaged(Exception):
    pass


def _chunks(data, pos=8):
    """(kind, start of the body, body length) of each chunk from pos on; a cut chunk's body is what is there."""
    while pos + 8 <= len(data):
        n = int.from_bytes(data[pos:pos + 4], "big")
        yield bytes(data[pos + 4:pos + 8]), pos + 8, n
        pos += 12 + n


def _read_rows(data, row, h):
    """Reads the image data as Pillow's own PNG reader does, as a stream (never the whole picture at once): the rows
    come from the first run of IDAT chunks, each row starts with a filter byte 0 – 4, and the stream must hold every
    row. -> (the end of the chunk the last row came from, past): past = the image data — every IDAT chunk up to IEND,
    one stream — unpacks to more than the rows (inflated only one byte past them, so a few kB that would unpack to
    gigabytes cost nothing). Raises _Damaged for what Pillow's reading refuses."""
    need, stride = h * (row + 1), row + 1
    z, got, run, rows_end = zlib.decompressobj(), 0, 0, None   # run: 0 before the image data, 1 in its first run, 2 after
    view = memoryview(data)
    for kind, start, n in _chunks(data):
        if kind == b"IEND":
            break
        if kind != b"IDAT":
            if run == 1:
                if rows_end is None:
                    raise _Damaged()   # the first run of IDAT chunks ends before the last row: Pillow's reading stops there
                run = 2
            continue
        run = run or 1
        if z.eof:
            continue   # after the end of the stream: Pillow and the old check never read it as rows
        body = view[start:min(start + n, len(data))]
        for i in range(0, len(body), _IN_STEP):
            buf = body[i:i + _IN_STEP]
            while buf and not z.eof and got <= need:
                try:
                    out = z.decompress(buf, min(_OUT_STEP, need + 1 - got))
                except zlib.error:
                    if got < need:
                        raise _Damaged() from None
                    return rows_end, False   # broken only after the last row: Pillow has stopped reading by then
                if got < need:
                    filt = out[(-got) % stride:need - got:stride]
                    if filt.translate(None, _FILTERS):
                        raise _Damaged()   # not a row filter: Pillow's decoder refuses the stream
                got += len(out)
                if rows_end is None and got >= need:
                    rows_end = start + n
                if got > need:
                    return rows_end, True
                buf = z.unconsumed_tail
                if not out and buf:
                    raise _Damaged()   # (zlib never leaves input it gave nothing for; never read past it unseen)
            if z.eof or got > need:
                break
    if got < need:
        raise _Damaged()   # the stream holds fewer rows than the picture has (a cut file)
    return rows_end, False


def _skip(f, n):
    if len(f.read(n)) < n:
        raise OSError("Truncated File Read")


def _after_rows(im, f, pos):
    """The chunks after the last row, read as Pillow's own PNG reader reads them once the rows are in (its
    PngImageFile.load_end, for a still picture): a cut chunk, a text chunk over Pillow's limits or a broken chunk
    raises here as it did there."""
    import struct
    png = im.png
    f.seek(pos)
    while True:
        f.read(4)   # the CRC of the chunk before (Pillow does not check it after the image data either)
        try:
            cid, cpos, length = png.read()
        except (struct.error, SyntaxError):
            return
        if cid == b"IEND":
            return
        try:
            png.call(cid, cpos, length)
        except UnicodeDecodeError:
            return
        except EOFError:   # more image data: skipped
            _skip(f, length - 4 if cid == b"fdAT" else length)
        except AttributeError:   # a chunk Pillow has no reader for: skipped
            _skip(f, length)


def check_png(data, size, what, most=MAX_PART_BYTES, modes=MODES):
    """A layer picture: a real 8-bit, non-interlaced, still PNG of exactly the page's size, at most 24 MB (`most`,
    `modes`: another limit and other kinds, for the pictures of an opened project file, projfile.py). Read in one
    pass and never decoded whole: the header (format, mode, size) by Pillow, then the image data as a stream that counts
    the rows and checks each row's filter byte, then the chunks after it as Pillow reads them — so it refuses what a
    full decode refused (a cut or broken stream, a row filter that does not exist, data past the rows) at the cost of
    the compressed bytes and one inflate buffer, not the decoded picture (a quarter of a gigabyte at 64 megapixels)."""
    if not isinstance(data, (bytes, bytearray)) or not data.startswith(PNG_MAGIC):
        raise DrawError("bad_draw", f"{what}: not a PNG picture")
    if len(data) > most:
        raise DrawError("too_big", f"{what}: at most {most // (1024 * 1024)} MB", 413)
    past = False
    try:
        f = io.BytesIO(data)
        with pageformats.open_page(f, pageformats.DRAW_FORMATS) as im:
            if im.format != "PNG" or im.mode not in modes:
                raise DrawError("bad_draw", f"{what}: an 8-bit PNG (RGBA) is needed")
            if tuple(im.size) != tuple(size):
                raise DrawError("bad_draw", f"{what}: must be {size[0]} x {size[1]} like the page, got {im.size[0]} x {im.size[1]}")
            if im.info.get("interlace"):
                raise DrawError("bad_draw", f"{what}: an interlaced PNG is not read here; save it without interlacing")
            if getattr(im.png, "im_n_frames", None) is not None:
                raise DrawError("bad_draw", f"{what}: an animated PNG is not read here; save it as a still picture")
            bits = _RAW_BITS.get(im.png.im_rawmode)
            if bits is None:
                raise DrawError("bad_draw", f"{what}: an 8-bit PNG (RGBA) is needed")
            rows_end, past = _read_rows(data, (im.size[0] * bits + 7) // 8, im.size[1])
            _after_rows(im, f, rows_end)
    except DrawError:
        raise
    except Exception:   # _Damaged, and whatever Pillow's own chunk readers raise (OSError, ValueError, SyntaxError, …)
        raise DrawError("bad_draw", f"{what}: a damaged PNG picture") from None
    if past:
        raise DrawError("bad_draw", f"{what}: the picture data goes on past its rows; save the picture again")


# ---------------------------------------------------------------- the store
def read(project_dir, page):
    """The page's drawing: {"v", "rev", "w", "h", "frames", "parts", "size", "stale_size"}. rev 0 = never drawn;
    `size` = the lettered page's [w, h] (None while it is not lettered); `stale_size` = the stored layers are of another
    size than the lettered page (they are kept; the export leaves that page as it is). (Whether it can be undone is the
    page history's answer: the server adds `undo`.)"""
    with _lock(project_dir, page):
        m = _meta(project_dir, page) or _empty()
    size = page_size(project_dir, page)
    m["size"] = list(size) if size else None
    m["stale_size"] = bool(size and not _is_empty(m) and m["w"] is not None and [m["w"], m["h"]] != list(size))
    return m


def rev(project_dir, page):
    """The project detail's `draw`: the page's rev while it has a drawing, else 0 (no file is opened when draw/ is absent)."""
    if not os.path.isfile(os.path.join(project_dir, "draw", page + ".json")):
        return 0
    m = _meta(project_dir, page)
    return 0 if m is None or _is_empty(m) else m["rev"]


def load(project_dir, page):
    """-> (meta, {part: PNG bytes}) read together under the page's lock, or (None, {}) without a drawing."""
    with _lock(project_dir, page):
        m = _meta(project_dir, page)
        if m is None or _is_empty(m):
            return None, {}
        layers = {}
        for p in m["parts"]:
            try:
                with open(part_path(project_dir, page, p), "rb") as f:
                    layers[p] = f.read()
            except OSError:
                pass
        return m, layers


def covers(project_dir, page, boxes):
    """Which of these places ({name: [x0, y0, x1, y1]}) the page's drawing has something on -> a set of names. A drawing
    that cannot be read covers them all."""
    m, layers = load(project_dir, page)
    if m is None:
        return set()
    out = set()
    try:
        for data in layers.values():
            with Image.open(io.BytesIO(data)) as im:
                ink = im.convert("RGBA").getchannel("A")
                out |= {k for k, b in boxes.items() if ink.crop(tuple(int(v) for v in b)).getbbox()}
    except (OSError, ValueError, Image.DecompressionBombError):
        return set(boxes)
    return out


def _check_base(cur, base_rev):
    b = _int(base_rev)
    if b is None or b < 0:
        raise DrawError("bad_draw", "base_rev: the rev the drawing was read at (a whole number)")
    # 0 also matches an emptied page: "no drawing" is the same state whatever number it carries
    if b != cur["rev"] and not (b == 0 and _is_empty(cur)):
        raise Stale(cur["rev"])


def check_rev(project_dir, page, base_rev):
    """base_rev (None = not given) against the stored rev: Stale when it is not the same state."""
    if base_rev is None:
        return
    with _lock(project_dir, check_page(page)):
        _check_base(_meta(project_dir, page) or _empty(), base_rev)


def _drop_prev(project_dir, page):
    """The one-level undo copy an earlier version of this store kept: gone at the page's next change (the history
    keeps the earlier versions now)."""
    if os.path.isdir(_dir(project_dir, prev=True)):
        _remove(_json_path(project_dir, page, prev=True))
        for p in PARTS:
            _remove(part_path(project_dir, page, p, prev=True))


def _link_or_copy(src, dst):
    """dst becomes a file with src's bytes, put in place at once. A hard link where the disk allows it: the layer
    files are never written in place (always a new file moved over the old name), so a link cannot change later."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    _remove(tmp)
    try:
        os.link(src, tmp)
    except OSError:
        with open(src, "rb") as f:
            data = f.read()
        with open(tmp, "wb") as f:
            f.write(data)
    os.replace(tmp, dst)


def copy_out(project_dir, page, prefix):
    """The page's drawing as it is now (also "no drawing") -> `<prefix>.json` + `<prefix>.<part>.png` (for the page
    history)."""
    check_page(page)
    with _lock(project_dir, page):
        m = _meta(project_dir, page) or _empty()
        parts = []
        for p in PARTS:
            src, dst = part_path(project_dir, page, p), f"{prefix}.{p}.png"
            if p in m["parts"] and os.path.isfile(src):
                _link_or_copy(src, dst)
                parts.append(p)
            else:
                _remove(dst)
        _write_json(prefix + ".json", {"v": 1, "w": m["w"], "h": m["h"], "frames": m["frames"], "parts": parts})


def copy_in(project_dir, page, prefix):
    """Put back a drawing kept by copy_out (prefix None = "no drawing"), under a new, higher rev. -> the rev."""
    check_page(page)
    with _lock(project_dir, page):
        cur = _meta(project_dir, page) or _empty()
        snap = _read_json(prefix + ".json") if prefix else None
        if prefix and not isinstance(snap, dict):   # a kept drawing whose list is gone: nothing is touched
            raise DrawError("no_snapshot", "the kept drawing is missing")
        snap = snap if isinstance(snap, dict) else {}
        parts = []
        for p in PARTS:
            src, dst = (f"{prefix}.{p}.png" if prefix else ""), part_path(project_dir, page, p)
            if p in (snap.get("parts") or []) and os.path.isfile(src):
                _link_or_copy(src, dst)
                parts.append(p)
            else:
                _remove(dst)
        _drop_prev(project_dir, page)
        m = {"v": 1, "rev": cur["rev"] + 1, "w": snap.get("w", cur["w"]), "h": snap.get("h", cur["h"]),
             "frames": snap.get("frames") if isinstance(snap.get("frames"), list) else [], "parts": parts}
        if m["w"] is None:
            m["w"], m["h"] = cur["w"], cur["h"]
        _write_json(_json_path(project_dir, page), m)
        return m["rev"]


def write(project_dir, page, base_rev, frames=KEEP, mul=KEEP, top=KEEP, frames_png=KEEP):
    """Save a new version of the page's drawing. Each layer: PNG bytes, None = remove it, KEEP = unchanged; frames: the
    frame shape list or KEEP. Refused (DrawError) before anything changes: base_rev not the stored rev (Stale), no
    lettered page (no_page), a layer that is not an 8-bit PNG of the page's size (bad_draw) or over 24 MB (too_big), a bad
    frame list (bad_draw), layers of an older page size kept unchanged (bad_draw). (The page history keeps the version
    before: the caller takes its snapshots around this call.) -> {"rev", "parts"}."""
    check_page(page)
    size = page_size(project_dir, page)
    if not size:
        raise DrawError("no_page", "this page has no lettered picture yet", 404)
    new = {"mul": mul, "top": top, "frames": frames_png}
    for p, v in new.items():
        if v is not KEEP and v is not None:
            check_png(v, size, p if p != "frames" else "frames_png")
    fr = KEEP if frames is KEEP else check_frames(frames)
    with _lock(project_dir, page):
        cur = _meta(project_dir, page) or _empty()
        _check_base(cur, base_rev)
        kept = [p for p in cur["parts"] if new[p] is KEEP]
        if kept and [cur["w"], cur["h"]] != list(size):
            raise DrawError("bad_draw", f"the stored layers are {cur['w']} x {cur['h']}, the page is now {size[0]} x {size[1]}: "
                                        "send every layer again or remove it")
        _drop_prev(project_dir, page)
        for p, v in new.items():
            if v is None:
                _remove(part_path(project_dir, page, p))
            elif v is not KEEP:
                _write_atomic(part_path(project_dir, page, p), bytes(v))
        parts = [p for p in PARTS if (new[p] is KEEP and p in cur["parts"]) or (new[p] is not KEEP and new[p] is not None)]
        m = {"v": 1, "rev": cur["rev"] + 1, "w": size[0], "h": size[1],
             "frames": cur["frames"] if fr is KEEP else fr, "parts": parts}
        _write_json(_json_path(project_dir, page), m)
        return {"rev": m["rev"], "parts": parts}


def clear(project_dir, page, base_rev=None):
    """Remove the page's drawing (the page history can bring it back). -> {"rev", "removed"}."""
    check_page(page)
    with _lock(project_dir, page):
        cur = _meta(project_dir, page) or _empty()
        if base_rev is not None:
            _check_base(cur, base_rev)
        if _is_empty(cur):
            return {"rev": cur["rev"], "removed": False}
        _drop_prev(project_dir, page)
        for p in PARTS:
            _remove(part_path(project_dir, page, p))
        m = _empty(cur["rev"] + 1)
        m["w"], m["h"] = cur["w"], cur["h"]
        _write_json(_json_path(project_dir, page), m)
        return {"rev": m["rev"], "removed": True}


# ---------------------------------------------------------------- the flattened page
BAND_PIXELS = 1 << 18   # pixels worked on at once (a band of rows): the float temporaries stay a few MB on any page width


def _paint(canvas, data, what, multiply):
    """One layer onto the canvas (an RGB picture, changed in place), band by band: the layer is decoded once and
    converted to RGBA a band at a time, so beside the canvas only the decoded layer and one band are in memory."""
    w, h = canvas.size
    rows = max(1, BAND_PIXELS // max(1, w))
    with pageformats.open_page(io.BytesIO(data), pageformats.DRAW_FORMATS) as lay:
        if tuple(lay.size) != (w, h):
            raise DrawError("bad_draw", f"{what}: must be {w} x {h} like the page")
        lay.load()
        for y in range(0, h, rows):
            box = (0, y, w, min(h, y + rows))
            part = lay.crop(box)
            b = np.asarray(part if part.mode == "RGBA" else part.convert("RGBA")).astype(np.float64)
            c = np.asarray(canvas.crop(box)).astype(np.float64)
            a = b[..., 3:4]
            if multiply:
                c = np.floor((c * (65025 - 255 * a + b[..., :3] * a) + 32512) / 65025)
            else:
                c = np.floor((b[..., :3] * a + c * (255 - a) + 127) / 255)
            canvas.paste(Image.fromarray(c.astype(np.uint8)), box[:2])


def _flat_canvas(page, mul=None, top=None, frames=None):
    """The flattened page as an RGB picture (the caller closes it); page: the lettered page's PNG bytes or its path.
    Memory: the page and one decoded layer (each 4 bytes a pixel), never all layers at once and no copy of the page."""
    im = Image.open(io.BytesIO(page) if isinstance(page, (bytes, bytearray)) else page)
    try:
        im.load()
        canvas = im if im.mode == "RGB" else im.convert("RGB")
    except BaseException:
        im.close()
        raise
    if canvas is not im:
        im.close()   # the page as stored is not needed once it is RGB
    try:
        for data, what, multiply in ((mul, "mul", True), (top, "top", False), (frames, "frames", False)):
            if data is not None:
                _paint(canvas, data, what, multiply)
    except BaseException:
        canvas.close()
        raise
    canvas.info = {}   # saved as a new RGB picture is (no profile or transparency of the stored page)
    return canvas


def flatten(out_png, mul=None, top=None, frames=None):
    """The page as the reader sees it (PNG bytes, RGB): the lettered page x `mul` (multiply), then `top` over it, then
    `frames` over it. Integer formulas of the core's `composite` (same rounding, so the pixels are equal):
        multiply  c = floor((p * (65025 - 255 a + m a) + 32512) / 65025)
        over      c = floor((s a + c (255 - a) + 127) / 255)
    (the numerators stay far below 2^53, so a float64 quotient floors to the exact integer one; every step's result is a
    whole number 0 – 255, so painting the layers one after the other onto an 8-bit page gives the same pixels as working
    all three on each band). The page's own alpha is ignored. Layers: PNG bytes or None."""
    canvas = _flat_canvas(out_png, mul, top, frames)
    try:
        buf = io.BytesIO()
        canvas.save(buf, "PNG")
    finally:
        canvas.close()
    return buf.getvalue()


def flatten_bands(out_png, mul=None, top=None, frames=None, band=2048):
    """The page as the reader sees it, a band of rows at a time: yields (an (rows, w, 3) uint8 array, how many rows).

    The pixels are `flatten`'s exactly — the same `_flat_canvas` and the same `_paint` formulas on the same page — but the
    flattened page is never made into a PNG: the caller (the layered export's merged section, which RLE-encodes row by row)
    takes the bands and drops each one. That is where the memory goes: `flatten` builds the whole page's PNG bytes after
    the canvas, a second full copy of the page (141 MB on an 800 x 44 000 strip), which this does not."""
    canvas = _flat_canvas(out_png, mul, top, frames)
    try:
        w, h = canvas.size
        for y in range(0, h, band):
            yield np.asarray(canvas.crop((0, y, w, min(h, y + band))), dtype=np.uint8), min(band, h - y)
    finally:
        canvas.close()


JPG_QUALITY = 92
JPG_SIDE = 65500     # the longest side the JPG writer takes: a longer page has no JPG


def page_canvas(path):
    """The lettered page (its path) as an RGB picture, without a drawing; the caller closes it."""
    return _flat_canvas(path)


def save_png(canvas, f):
    canvas.save(f, "PNG")


def save_jpg(canvas, f):
    """The page as a JPG; its colours at the full size (4:4:4), so that coloured letters keep their edges."""
    canvas.save(f, "JPEG", quality=JPG_QUALITY, subsampling=0)


def export_page(project_dir, page, wait=None, into=None, gone=None, save=save_png):
    """The lettered page as it is handed out, flattened when the page has a drawing of its size: its PNG bytes, or —
    with into (a callable that opens the file to write it into, e.g. the .cbz entry) — True once written there, so the
    flattened PNG is never whole in memory. None = no drawing of its size, or a damaged layer file: the caller uses
    out/<page>.png as it is (nothing was written into `into`). The page and its layers are read and flattened holding
    a place at the server's picture gate (`picture_gate`; wait = seconds a request waits for it, else
    picture_gate.Busy; gone = the download's "its client went away", picture_gate.Gone while it waits), so a page
    waiting for its turn holds nothing. An error writing into `into` is raised. save = how the flattened page is written
    (save_png, or save_jpg with a page of at most JPG_SIDE)."""
    with _lock(project_dir, page):
        m = _meta(project_dir, page)
    size = page_size(project_dir, page)
    if m is None or _is_empty(m) or not size or [m["w"], m["h"]] != list(size):
        return None   # no drawing, or layers of an older page size: the page goes out unflattened
    with picture_gate.held(wait, gone):
        m, layers = load(project_dir, page)
        if m is None or not layers or [m["w"], m["h"]] != list(size):
            return None
        try:
            canvas = _flat_canvas(os.path.join(project_dir, "out", page + ".png"),
                                  layers.get("mul"), layers.get("top"), layers.get("frames"))
        except (OSError, ValueError, Image.DecompressionBombError):
            return None   # a damaged layer file: the page goes out as lettered rather than the download failing
        del layers
        try:
            if into is None:
                buf = io.BytesIO()
                save(canvas, buf)
                return buf.getvalue()
            with into() as f:
                save(canvas, f)
            return True
        finally:
            canvas.close()
