# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/worker/common.py: load_rgb refuses a page over the pixel limit (limits.max_page_mp, passed to the worker as
TRANSAPP_MAX_PAGE_MP) before it decodes it, with the same plain sentence the upload refuses one with; a page within the
limit loads, and a DecompressionBombError becomes that plain sentence rather than the CUDA / PyTorch text downstream.
Made-up pictures only; no GPU, no network. Run:
python tests/test_worker_common.py"""
import io
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from PIL import Image  # noqa: E402

from transapp.worker import common  # noqa: E402

check = Checker()
T = tempfile.mkdtemp(prefix="worker_common_")


def png(w, h, mode="1"):
    b = io.BytesIO()
    Image.new(mode, (w, h)).save(b, "PNG")
    return b.getvalue()


def written(name, data):
    p = os.path.join(T, name)
    with open(p, "wb") as f:
        f.write(data)
    return p


def refused(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return ""


try:
    # ---- a page huge in pixels and tiny in bytes: refused before it is decoded (the upload's own sentence)
    HUGE = png(30000, 30000)
    check(len(HUGE) < 200_000, f"the made-up huge page is tiny in bytes ({len(HUGE) // 1024} KB for 900 megapixels)")
    p_huge = written("huge.png", HUGE)
    msg = refused(lambda: common.load_rgb(p_huge))
    check(msg == "huge.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)",
          f"load_rgb refuses a page over the pixel limit ({msg})")
    check(common.max_page_mp() == 64, "64 megapixels by default, as the upload's limit")

    # ---- a page within the limit loads as RGB
    p_ok = written("ok.png", png(800, 600, "RGB"))
    im = common.load_rgb(p_ok)
    check(im.mode == "RGB" and im.size == (800, 600), f"a page within the limit loads as RGB ({im.mode}, {im.size})")
    check(common.load_rgb(written("64mp.png", png(8000, 8000))).size == (8000, 8000),
          "a page of exactly 64 megapixels is accepted")
    check(common.load_rgb(written("strip.png", png(800, 80000))).size == (800, 80000),
          "a long strip of 800 x 80,000 (64 MP) is accepted")

    # ---- the limit the server passes is obeyed
    os.environ["TRANSAPP_MAX_PAGE_MP"] = "0.1"
    check(common.max_page_mp() == 0.1, f"the worker reads TRANSAPP_MAX_PAGE_MP ({common.max_page_mp()})")
    msg = refused(lambda: common.load_rgb(p_ok))
    check(msg == "ok.png has too many pixels: a page may have at most 0.1 megapixels (cut a long strip into parts)",
          f"a smaller limit from the config is obeyed ({msg})")
    os.environ["TRANSAPP_MAX_PAGE_MP"] = "not a number"
    check(common.max_page_mp() == 64, "a malformed setting falls back to 64, never to no limit")
    os.environ.pop("TRANSAPP_MAX_PAGE_MP", None)

    # ---- a picture over PIL's own bomb threshold: the same plain sentence, not DecompressionBombError
    BOMB_PX = 9500 * 9500
    check(BOMB_PX > Image.MAX_IMAGE_PIXELS, "the made-up page is over PIL's own decompression-bomb threshold")
    p_bomb = written("bomb.png", png(9500, 9500))
    msg = refused(lambda: common.load_rgb(p_bomb))
    check(msg == "bomb.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)",
          f"a DecompressionBombError becomes the plain sentence ({msg})")

    # ---- an unreadable file is still an error of its own, not a pixel refusal
    p_bad = written("bad.png", b"not a picture at all")
    try:
        common.load_rgb(p_bad)
        msg = "loaded"
    except ValueError as e:
        msg = "plain ValueError"
    except Exception:   # noqa: BLE001
        msg = "other"
    check(msg in ("plain ValueError", "other"), f"a file that is no picture still fails as it did ({msg})")
finally:
    shutil.rmtree(T, ignore_errors=True)

# ---------------------------------------------------------------- save_picture: whole or not at all
_p = os.path.join(T, "pics", "001.png")
common.save_picture(Image.new("RGB", (12, 9), (3, 4, 5)), _p)
check(os.path.isfile(_p) and not os.path.exists(_p + ".tmp") and Image.open(_p).format == "PNG",
      "save_picture writes a whole PNG at its final path, no .tmp")
check(Image.open(_p).size == (12, 9) and Image.open(_p).getpixel((0, 0)) == (3, 4, 5),
      "…the picture is intact (size and first pixel)")
# the format is given explicitly, not read from the temporary name
_p2 = os.path.join(T, "pics", "002.png")
common.save_picture(Image.new("RGB", (6, 5), (9, 9, 9)), _p2, format="PNG")
check(Image.open(_p2).format == "PNG", "…and the format asked for is the one written")
# a save that fails half way leaves the old file untouched and no .tmp
_before = open(_p, "rb").read()


class _HalfSave:
    """Stands in for a picture whose encoder dies after some of the bytes are out."""

    def save(self, fp, **kw):
        fp.write(b"half a page")
        fp.flush()
        raise OSError("made-up: the disk filled up")


# (a save that writes the final path directly would have destroyed _p by now: this is what the helper must prevent)
_saved_through = []
_orig_save = _HalfSave.save

class _WatchingSave(_HalfSave):
    """Reports the path the picture was asked to save to: the helper must hand it a .tmp, never the final path."""

    def save(self, fp, **kw):
        _saved_through.append(getattr(fp, "name", "?"))
        _orig_save(self, fp, **kw)


try:
    common.save_picture(_WatchingSave(), _p)
    check(False, "a save that fails half way raises")
except OSError:
    check(open(_p, "rb").read() == _before, "a save that fails half way leaves the old file untouched")
    check(not os.path.exists(_p + ".tmp"), "…and no .tmp is left behind")
check(_saved_through and all(str(n).endswith(".tmp") for n in _saved_through),
      f"…and the picture was never written straight to its final path ({_saved_through})")
# a folder that cannot be written to: the same, and the old file stays
_ro = os.path.join(T, "readonly")
os.makedirs(_ro)
_ro_p = os.path.join(_ro, "x.png")
common.save_picture(Image.new("RGB", (4, 4), (1, 1, 1)), _ro_p)
_ro_before = open(_ro_p, "rb").read()
os.chmod(_ro, 0o500)   # no writing into it: the os.replace onto the final path fails
try:
    try:
        common.save_picture(Image.new("RGB", (8, 8), (2, 2, 2)), _ro_p)
        _raised = False
    except OSError:
        _raised = True
    check(_raised, "a replace into a read-only folder raises")
finally:
    os.chmod(_ro, 0o700)
check(open(_ro_p, "rb").read() == _ro_before and not os.path.exists(_ro_p + ".tmp"),
      "…and the page that was there is unchanged, with no .tmp")
# write_json is whole too (it is the pattern the helper follows)
_pj = os.path.join(T, "pics", "r.json")
common.write_json(_pj, {"a": 1})
check(common.read_json(_pj) == {"a": 1} and not os.path.exists(_pj + ".tmp"), "write_json writes whole, no .tmp")

# ---------------------------------------------------------------- check_picture: whole, decoded, at the page's size
_good = png(12, 10, "RGB")


def chunked(data, kind, fn):
    """`data` (a PNG) with the payload of its first `kind` chunk made fn(payload), the chunk's checksum made right again
    (so only a decode can tell)."""
    import struct
    import zlib
    i = 8
    while i < len(data):
        n, k = struct.unpack(">I4s", data[i:i + 8])
        if k == kind:
            body = fn(data[i + 8:i + 8 + n])
            return (data[:i] + struct.pack(">I4s", len(body), k) + body
                    + struct.pack(">I", zlib.crc32(k + body) & 0xFFFFFFFF) + data[i + 12 + n:])
        i += 12 + n
    raise AssertionError(kind)


def fault(data, size=(12, 10)):
    p = written("chk.png", data)
    try:
        common.check_picture(p, size)
        return ""
    except common.PictureFault as e:
        return str(e) or "?"


check(fault(_good) == "", "check_picture: a whole PNG at its page's size passes")
check(fault(b"").startswith("does not open whole"), f"…a zero-byte file is refused ({fault(b'')})")
check(fault(_good[:len(_good) // 2]).startswith("does not open whole"), "…a PNG cut in the middle is refused")
check(fault(_good[:-12]).startswith("does not open whole"), "…a PNG without its end chunk is refused")
check(fault(_good, (12, 11)) == "is 12 x 10 pixels, its page 12 x 11", f"…one of another size is refused ({fault(_good, (12, 11))})")
_flip = bytearray(_good)
_flip[_good.index(b"IDAT") + 6] ^= 0xFF   # a changed byte in the picture data, its checksum left as it was
check(fault(bytes(_flip)).startswith("does not open whole"), "…a changed byte (the chunk's checksum no longer agrees) is refused")
_garbled = chunked(_good, b"IDAT", lambda body: b"\x78\x9c" + b"\xff" * (len(body) - 2))
check(fault(_garbled).startswith("does not open whole"),
      f"…picture data that does not decode (its checksum right: only the decode can tell) is refused ({fault(_garbled)})")
_ROW = 12 * 3 + 1   # one row: its filter byte and 12 RGB pixels
_short_rows = chunked(_good, b"IDAT", lambda body: __import__("zlib").compress(b"\x00" * _ROW * 5))
check(fault(_short_rows).startswith("does not open whole"),
      f"…picture data that ends cleanly after 5 of its 10 rows is refused (Pillow's decode alone takes it) ({fault(_short_rows)})")
_bad_filter = chunked(_good, b"IDAT", lambda body: __import__("zlib").compress((b"\x09" + b"\x00" * (_ROW - 1)) * 10))
check(fault(_bad_filter).startswith("does not open whole"), "…a row with no row filter (9) is refused")
_long_rows = chunked(_good, b"IDAT", lambda body: __import__("zlib").compress(b"\x00" * _ROW * 11))
check(fault(_long_rows) == "has picture data past its last row", f"…picture data past its last row is refused ({fault(_long_rows)})")
_laced = chunked(_good, b"IHDR", lambda body: body[:12] + b"\x01")
check(fault(_laced) == "is not a plain PNG picture", f"…an interlaced PNG (the letterer never writes one) is refused ({fault(_laced)})")
check(fault(_good.replace(b"PNG", b"GIF", 1)).startswith("does not open whole"), "…a file that is not a PNG is refused")
check(all("chk.png" not in fault(d) and T not in fault(d) for d in (b"", _good[:40], _garbled)),
      "…and its words name no file or folder")

# save_picture(check_size=…): a picture that does not check out never gets its name; the old one stays, no .tmp
_cp = os.path.join(T, "pics", "out.png")
common.save_picture(Image.new("RGB", (12, 10), (7, 7, 7)), _cp, check_size=(12, 10))
check(Image.open(_cp).size == (12, 10) and not os.path.exists(_cp + ".tmp"), "save_picture(check_size): a whole picture is written")
_cp_before = open(_cp, "rb").read()


class _Writes:
    """Stands in for a picture whose encoder ends without an error but wrote `data`."""

    def __init__(self, data):
        self.data = data

    def save(self, fp, **kw):
        fp.write(self.data)


for _what, _im in (("a cut one", _Writes(_good[:len(_good) // 2])), ("an empty one", _Writes(b"")),
                   ("one that does not decode", _Writes(_garbled)), ("one of another size", Image.new("RGB", (12, 9)))):
    try:
        common.save_picture(_im, _cp, check_size=(12, 10))
        check(False, f"save_picture(check_size) refuses {_what}")
    except common.PictureFault:
        check(open(_cp, "rb").read() == _cp_before and not os.path.exists(_cp + ".tmp"),
              f"save_picture(check_size) refuses {_what}: the picture there stays as it was, no .tmp")
os.remove(_cp)
try:
    common.save_picture(_Writes(_good[:30]), _cp, check_size=(12, 10))
except common.PictureFault:
    pass
check(not os.path.exists(_cp) and not os.path.exists(_cp + ".tmp"), "…and with none there before, none is there after")

# ---------------------------------------------------------------- the letterer writes every lettered page through it
# (worker/typeset.save_lettered: the source page's size; a page with no layout is the shortest real path through it)
import io as _io  # noqa: E402
import json as _json  # noqa: E402
from contextlib import redirect_stdout  # noqa: E402

os.environ.setdefault("TRANSAPP_MODELS", os.path.join(T, "no_models"))
from transapp.worker import typeset as ts  # noqa: E402

_job = os.path.join(T, "job")
for _d in ("src", "clean", "out", "layout", "trans", "masks"):
    os.makedirs(os.path.join(_job, _d), exist_ok=True)
with open(os.path.join(_job, "job.json"), "w", encoding="utf-8") as _f:
    _json.dump({"id": "job", "options": {"src": "ja", "dst": "en"}}, _f)
Image.new("RGB", (40, 30), (255, 255, 255)).save(os.path.join(_job, "src", "001.png"))
Image.new("RGB", (40, 30), (250, 250, 250)).save(os.path.join(_job, "clean", "001.png"))
Image.new("RGB", (40, 30), (255, 255, 255)).save(os.path.join(_job, "src", "002.png"))
Image.new("RGB", (40, 24), (250, 250, 250)).save(os.path.join(_job, "clean", "002.png"))   # (not its source's size)


def letter(*pages):
    buf = _io.StringIO()
    try:
        with redirect_stdout(buf):
            ts.typeset(_job, list(pages))
        return "", buf.getvalue()
    except common.PictureFault as e:
        return str(e), buf.getvalue()


_err, _ = letter("001")
_o1 = os.path.join(_job, "out", "001.png")
check(_err == "" and Image.open(_o1).size == (40, 30), f"the letterer: a page lettered at its source's size is there ({_err})")
_err, _ = letter("002")
_o2 = os.path.join(_job, "out", "002.png")
check(_err == "the lettered picture of page 002 is 40 x 24 pixels, its page 40 x 30" and not os.path.exists(_o2)
      and not os.path.exists(_o2 + ".tmp"),
      f"…a lettered page of another size than its source: a lettering failure, no picture under its name ({_err})")
_real_save = Image.Image.save
try:   # the encoder "succeeds" but the file is cut (a full disk the write did not report, a broken copy)
    Image.Image.save = lambda self, fp, *a, **kw: fp.write(_good[:25])
    _o1_before = open(_o1, "rb").read()
    _err, _ = letter("001")
finally:
    Image.Image.save = _real_save
check(_err.startswith("the lettered picture of page 001 does not open whole") and open(_o1, "rb").read() == _o1_before,
      f"…a lettered picture that does not open whole: a lettering failure; the page's last picture is left as it was ({_err})")
# the kept worker (serve): the page is said failed and the next one goes on, as for any lettering failure
os.remove(_o1)
_buf = _io.StringIO()
with redirect_stdout(_buf):
    ts.serve(_job, _io.StringIO("002\n001\n"))
_evs = [_json.loads(x) for x in _buf.getvalue().splitlines() if x.startswith("{")]
check({"failed": "002", "why": "PictureFault"} in _evs and {"lettered": "001"} in _evs and os.path.isfile(_o1)
      and not os.path.exists(_o2), f"…the kept worker says the page failed and letters the next ({[e for e in _evs if 'failed' in e or 'lettered' in e]})")

shutil.rmtree(T, ignore_errors=True)

check.done()
