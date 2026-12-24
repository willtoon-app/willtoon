# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/pageformats.py and the opens it guards: a page is read only as the picture formats the app takes (PNG, JPEG — an
MPO is a JPEG —, WEBP, BMP, GIF, AVIF), whatever its name says, and a file outside them is refused before any decoder sees
it. Covers every way a page comes in — loose, in a zip, a direct link, a reader page — and the worker's own reading, a
drawing layer (PNG only), and the upload pre-check's pixel limit. Made-up files only; no network, no GPU."""
import io
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from PIL import Image  # noqa: E402

from transapp import download, pageformats  # noqa: E402
from transapp.worker import common as wcommon  # noqa: E402

check = Checker()
T = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "page_formats")
shutil.rmtree(T, ignore_errors=True)
os.makedirs(T)


def pic(fmt="PNG", w=64, h=48, color=(40, 80, 120)):
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, fmt)
    return b.getvalue()


def zip_of(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return b.getvalue()


# the files the app must refuse: made up, each one a format Pillow would otherwise decode (or hand to Ghostscript)
EPS = (b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 100\n"
       b"newpath 0 0 moveto 100 100 lineto stroke\nshowpage\n")
ICO = pic("PNG")
_b = io.BytesIO()
Image.new("RGBA", (16, 16), (1, 2, 3, 255)).save(_b, "ICO")
ICO = _b.getvalue()
_b = io.BytesIO()
Image.new("RGB", (512, 512), (0, 0, 0)).save(_b, "ICNS")
ICNS = _b.getvalue()
# an IPTC file: a JPEG-shaped container with an IPTC block, not one of the page formats
_b = io.BytesIO()
Image.new("RGB", (40, 30), (7, 7, 7)).save(_b, "JPEG")
IPTC = b"\x1c\x02\x05\x00\x03abc" + _b.getvalue()   # an IPTC record ahead of a JPEG, named .png
BAD = {"eps.png": EPS, "icon.png": ICO, "mac.icns.png": ICNS, "press.iptc.png": IPTC}

# ---- the list itself
check(pageformats.PAGE_FORMATS == ("PNG", "JPEG", "WEBP", "BMP", "GIF", "AVIF"),
      f"one allow-list, and no MPO in it (Pillow has no MPO plugin to look up) ({pageformats.PAGE_FORMATS})")
check(pageformats.DRAW_FORMATS == ("PNG",), f"a drawing layer is a PNG only ({pageformats.DRAW_FORMATS})")

# ---- every accepted format opens through the helper
for fmt in ("PNG", "JPEG", "WEBP", "BMP", "GIF", "AVIF"):
    try:
        with pageformats.open_page(io.BytesIO(pic(fmt))) as im:
            check(im.size == (64, 48), f"open_page takes a {fmt} ({im.format} {im.size})")
    except Exception as e:   # noqa: BLE001 - a format that cannot be read is the finding
        check(False, f"open_page takes a {fmt}: {type(e).__name__} ({e})")

# ---- an MPO (a camera's multi-picture JPEG) opens under the JPEG entry, as its first picture (its multi-picture index
# is not read: pageformats.quiet_tags)
_frames = [Image.new("RGB", (40, 30), (200, 10, 10)), Image.new("RGB", (40, 30), (10, 200, 10))]
_b = io.BytesIO()
_frames[0].save(_b, "MPO", save_all=True, append_images=_frames[1:])
MPO = _b.getvalue()
try:
    with pageformats.open_page(io.BytesIO(MPO)) as im:
        check(im.format == "JPEG" and im.size == (40, 30) and getattr(im, "n_frames", 1) == 1,
              f"an MPO opens under the JPEG entry as its first picture ({im.format} {im.size})")
except Exception as e:   # noqa: BLE001
    check(False, f"an MPO opens: {type(e).__name__} ({e})")

# ---- every refused format is refused by the helper, cleanly and before anything is decoded
for name, data in BAD.items():
    try:
        pageformats.open_page(io.BytesIO(data))
        check(False, f"open_page refuses {name}")
    except Image.UnidentifiedImageError:
        check(True, f"open_page refuses {name} (the exception a caller already catches)")
    except Exception as e:   # noqa: BLE001 - the wrong exception is a finding
        check(False, f"open_page refuses {name}: {type(e).__name__}, not UnidentifiedImageError ({e})")
# …and a drawing layer that is not a PNG is refused (draw.check_png is the route's own check: magic bytes first, then
# the format-gated open; the DRAW_FORMATS list is the second line of that defence)
from transapp import draw  # noqa: E402

for _name, _data in (("a JPEG", pic("JPEG")), ("an EPS", EPS), ("an ICO", ICO)):
    try:
        draw.check_png(_data, (64, 48), "a layer")
        check(False, f"a drawing layer that is {_name} is refused")
    except draw.DrawError as e:
        check("not a PNG" in str(e) or "PNG" in str(e), f"a drawing layer that is {_name} is refused ({str(e)[:50]})")
check(draw.check_png(pic("PNG", 64, 48), (64, 48), "a layer") is not False, "a PNG drawing layer is taken")

# ---- check_picture (the upload, zip and link ways in): a refused file gives the plain sentence, no Pillow text
for name, data in BAD.items():
    try:
        download.check_picture(io.BytesIO(data), name, 64)
        check(False, f"check_picture refuses {name}")
    except ValueError as e:
        check(str(e) == f"{name} is not a picture file", f"check_picture refuses {name} plainly ({str(e)[:50]})")
for fmt in ("PNG", "JPEG", "WEBP", "BMP", "GIF", "AVIF"):
    try:
        download.check_picture(io.BytesIO(pic(fmt)), f"p.{fmt.lower()}", 64)
        check(True, f"check_picture takes a {fmt}")
    except ValueError as e:
        check(False, f"check_picture takes a {fmt}: {e}")

# ---- the worker's own reading (load_rgb): a refused file never reaches a decoder, so Ghostscript never starts
class _Trap:
    """Stands in for subprocess.Popen: a decoder run for a refused page would show up here."""

    def __init__(self):
        self.calls = []

    def __call__(self, *a, **k):
        self.calls.append(a[0] if a else k)
        raise AssertionError("a process was started for a file that is not a picture")


_real_popen = wcommon.subprocess.Popen if hasattr(wcommon, "subprocess") else None
import subprocess  # noqa: E402

_trap = _Trap()
_saved = subprocess.Popen
subprocess.Popen = _trap
try:
    for name, data in BAD.items():
        p = os.path.join(T, name)
        with open(p, "wb") as f:
            f.write(data)
        try:
            wcommon.load_rgb(p)
            check(False, f"load_rgb refuses {name}")
        except ValueError as e:
            check(str(e) == f"{name} is not a picture file", f"load_rgb refuses {name} plainly ({str(e)[:50]})")
    check(not _trap.calls, f"no decoder process was started for a refused page ({len(_trap.calls)})")
finally:
    subprocess.Popen = _saved
# a real page still loads, and a big one is still refused by the pixel limit
_p = os.path.join(T, "good.png")
with open(_p, "wb") as f:
    f.write(pic("PNG", 80, 60))
_im = wcommon.load_rgb(_p)
check(_im.mode == "RGB" and _im.size == (80, 60), f"load_rgb still reads a real page ({_im.mode} {_im.size})")

# ---- a zip holding a refused file is refused the same way
try:
    download.check_uploads([("pages.zip", zip_of({"001.png": pic("PNG", 80, 60), "002.png": EPS}))], 300, T, None, 64)
    check(False, "a zip holding a refused file is refused")
except ValueError as e:
    check(str(e) == "pages.zip/002.png is not a picture file", f"a zip holding a refused file is refused plainly ({str(e)[:50]})")
# …and a zip of good pages is taken
check(download.check_uploads([("pages.zip", zip_of({"001.png": pic("PNG"), "002.jpg": pic("JPEG")}))], 300, T, None, 64) == 2,
      "a zip of good pages is taken")

# ---- the upload pre-check obeys the configured pixel limit, higher and lower than the 64 default
_good = pic("PNG", 80, 60)   # 0.0048 MP
for mp, want in ((64, True), (65, True), (0.001, False)):
    try:
        n = download.check_uploads([("p.png", _good)], 300, T, None, mp)
        check(want, f"the pre-check with mp={mp} takes the page ({n})")
    except ValueError as e:
        check(not want, f"the pre-check with mp={mp} refuses it ({str(e)[:50]})")

# ---- the server's upload pre-check passes the project's own limit (the call site, not the default)
import inspect  # noqa: E402

from transapp import server  # noqa: E402

_src = inspect.getsource(server.make_app)
check("jobs.sizes, jobs.mp" in _src, "the create route's pre-check passes jobs.mp, not the 64 default")

shutil.rmtree(T, ignore_errors=True)
check.done()
