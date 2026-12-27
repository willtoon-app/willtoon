# SPDX-License-Identifier: AGPL-3.0-only
"""Master files and pictures that cannot stay as they are (transapp/pageimport.py, through transapp/download.py): TIFF
(several pages, 1-bit Group 4, 16-bit, CMYK with an ICC profile), Photoshop PSD / PSB (the flattened picture: 8 / 16-bit,
CMYK with a profile, Lab; none inside: refused), PDF pages at their own resolution (a scan at its picture's ppi, a drawn
page at 300 dpi, the pixel cap, the CropBox; locked PDFs refused), pictures turned to 8-bit sRGB on white (CMYK and wide
RGB / grey ICC profiles, 16-bit grey, transparency, the EXIF turn) while a plain one is kept byte for byte, HEIC / JPEG XL
refused as not pictures, the page / pixel / byte limits checked before the decode, and the decode process's own memory
and time limits and environment. Every way in: uploads (check_uploads, save_uploads), a zip, a link. Made-up files only
(tests/masterkit.py); no network, no GPU. Usage: <python> tests/test_master_imports.py"""
import io
import math
import os
import shutil
import socket
import subprocess
import sys
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image, ImageCms, ImageDraw  # noqa: E402

from tests import masterkit as mk  # noqa: E402
from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import config, download  # noqa: E402
from transapp.worker import common as wcommon  # noqa: E402

try:
    from transapp import pageimport
except ImportError:   # a tree without the decode process: every check below fails, none crashes
    pageimport = None

check = Check()
root = tmp_root("master_")
MB = 1024 * 1024
POPPLER = bool(shutil.which("pdfinfo") and shutil.which("pdftoppm"))
# the fixed sentences (web/i18n.js maps them by their text)
LOCKED = "{} is locked (a password or copy protection); save it without the protection first"
NO_COMPOSITE = ("{} has no flattened picture inside (Photoshop: save it with Maximize Compatibility on, or save the page "
                "as PNG or TIFF)")
PSD_MODE = "{} is a Photoshop file in a colour mode this server cannot read; save it in RGB, CMYK or Grayscale"
NO_READER = "{}: a Photoshop file cannot be read on this server (it needs psd-tools); save the page as PNG, JPEG or TIFF"
TOO_LARGE = "the pages were too large to decode on this server; send smaller pages"
TOO_SLOW = "decoding the pages took longer than {:g} seconds; send fewer or smaller files at once"


def quiet(_m):
    pass


def fresh(name):
    d = os.path.join(root, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def attempt(fn):
    """("ok", value) | ("refused", its sentence) | ("error", what broke: a tree without this feature)."""
    try:
        return "ok", fn()
    except ValueError as e:
        return "refused", str(e)
    except Exception as e:
        return "error", f"{type(e).__name__}: {e}"


def save(files, tag, mp=64, sizes=None, decode=None, max_pages=300):
    """save_uploads of files = [(name, bytes)] into a fresh project folder -> (outcome, value, its files)."""
    d = fresh(tag)
    kw = {"log": quiet, "sizes": sizes, "mp": mp}
    if decode is not None:
        kw["decode"] = decode
    got = attempt(lambda: download.save_uploads(files, d, 0, max_pages, **kw))
    return got, d, sorted(os.listdir(d))


def counted(files, mp=64, sizes=None, max_pages=300):
    return attempt(lambda: download.check_uploads(files, max_pages, os.path.join(root, "tmp"), sizes, mp))


def opened(path):
    with Image.open(path) as im:
        im.load()
        return im.copy(), im.format


def near(a, b, tol):
    a = a if isinstance(a, tuple) else (a,)
    b = b if isinstance(b, tuple) else (b,)
    return len(a) == len(b) and all(abs(int(x) - int(y)) <= tol for x, y in zip(a, b))


def encoded(im, fmt, **kw):
    b = io.BytesIO()
    im.save(b, fmt, **kw)
    return b.getvalue()


SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))


def through(im, icc, out="RGB"):
    """The oracle: littlecms with the decode's own intent (relative colorimetric, black point compensation)."""
    rgb = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), SRGB, outputMode="RGB",
                                    renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                                    flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)
    return rgb.convert("L") if out == "L" else rgb


CMYK_ICC, WIDE_ICC, GREY_ICC = mk.cmyk_print(), mk.rgb_wide(), mk.grey_linear()
CYAN = (255, 0, 0, 0)
CYAN_RGB = through(Image.new("CMYK", (1, 1), CYAN), CMYK_ICC).getpixel((0, 0))
NAIVE_CYAN = (0, 255, 255)   # Pillow's own CMYK formula


def far(a, b, d=40):
    return max(abs(int(x) - int(y)) for x, y in zip(a, b)) > d


check(far(CYAN_RGB, NAIVE_CYAN), f"(the made-up print profile gives cyan another colour than the plain formula: {CYAN_RGB})")

# ---------------------------------------------------------------- TIFF
pages = [Image.new("RGB", s, c) for s, c in (((300, 400), (200, 30, 40)), ((320, 410), (20, 160, 60)),
                                             ((280, 390), (30, 40, 220)))]
TIF3 = encoded(pages[0], "TIFF", save_all=True, append_images=pages[1:], compression="tiff_lzw")
got, d, names = save([("b.png", encoded(Image.new("RGB", (50, 60), "white"), "PNG")), ("a.tif", TIF3)], "tif3")
ok = got == ("ok", 4) and names == ["001.png", "002.png", "003.png", "004.png"]
if ok:
    ims = [opened(os.path.join(d, n))[0] for n in names[:3]]
    ok = all(i.size == p.size and i.getpixel((5, 5)) == p.getpixel((5, 5)) for i, p in zip(ims, pages))
check(ok, f"a TIFF of 3 pages (LZW): every page in name order, its own size and colours, as PNG ({got}, {names})")
check(counted([("a.tif", TIF3), ("b.png", encoded(Image.new("RGB", (50, 60)), "PNG"))]) == ("ok", 4),
      f"check_uploads counts every TIFF page ({counted([('a.tif', TIF3)])})")
check(counted([("a.tif", TIF3)], max_pages=2) == ("refused", "3 pages is more than 2; split the project"),
      f"a TIFF's pages count against max_pages before anything is decoded ({counted([('a.tif', TIF3)], max_pages=2)})")
got, d, names = save([("a.tif", TIF3)], "tif3_many", max_pages=2)
check(got == ("refused", "3 pages is more than 2; split the project") and names == [],
      f"save_uploads refuses it too, nothing written ({got}, {names})")

bits = Image.new("1", (64, 48), 1)
ImageDraw.Draw(bits).rectangle((10, 8, 40, 30), fill=0)
got, d, names = save([("g4.tif", encoded(bits, "TIFF", compression="group4"))], "tif_g4")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im, fmt = opened(os.path.join(d, "001.png"))
    ok = fmt == "PNG" and im.mode in ("1", "L") and im.convert("L").tobytes() == bits.convert("L").tobytes()
check(ok, f"a 1-bit Group 4 TIFF: the same black and white pixels, lossless ({got}, {names})")

grey16 = Image.new("I;16", (16, 16), 32768)
got, d, names = save([("g16.tif", encoded(grey16, "TIFF"))], "tif_16")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im = opened(os.path.join(d, "001.png"))[0]
    ok = im.mode == "L" and im.getpixel((3, 3)) == 128
check(ok, f"a 16-bit grey TIFF: mid grey stays mid grey (128), not white ({got}, {names})")

got, d, names = save([("cmyk.tif", encoded(Image.new("CMYK", (16, 16), CYAN), "TIFF", compression="tiff_lzw",
                                           icc_profile=CMYK_ICC))], "tif_cmyk")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im = opened(os.path.join(d, "001.png"))[0]
    ok = im.mode == "RGB" and near(im.getpixel((3, 3)), CYAN_RGB, 1) and "icc_profile" not in im.info
check(ok, f"a CMYK TIFF with its print profile: converted through the profile to sRGB ({got}, {names})")

two = [Image.new("RGB", (200, 200), "white"), Image.new("RGB", (400, 400), "white")]
TIF_BIG2 = encoded(two[0], "TIFF", save_all=True, append_images=two[1:])
want = "pages.tif (page 2) has too many pixels: a page may have at most 0.1 megapixels (cut a long strip into parts)"
check(counted([("pages.tif", TIF_BIG2)], mp=0.1) == ("refused", want),
      f"a TIFF page over the pixel limit: named by its page, from the headers ({counted([('pages.tif', TIF_BIG2)], mp=0.1)})")
SMALL = (MB, 64 * 1024)
want = f"a.tif is too big: its pages unpack to more than {SMALL[1] / MB:g} MB"
check(counted([("a.tif", TIF3 + b"\0" * (SMALL[1]))], sizes=SMALL) == ("refused", want),
      "a TIFF over the archive limit in bytes: refused unread")

# ---------------------------------------------------------------- Photoshop
W, H = 24, 16


def plane(v):
    return bytes([v]) * (W * H)


ramp = bytes((x * 9) % 256 for _y in range(H) for x in range(W))
rgb_planes = [ramp, plane(70), plane(200)]
want_rgb = Image.merge("RGB", [Image.frombytes("L", (W, H), p) for p in rgb_planes])
got, d, names = save([("page.psd", mk.psd(W, H, rgb_planes, merged=True))], "psd_rgb")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    ok = opened(os.path.join(d, "001.png"))[0].tobytes() == want_rgb.tobytes()
check(ok, f"an RGB PSD: its flattened picture, pixel for pixel ({got}, {names})")

got, d, names = save([("page.psb", mk.psd(W, H, rgb_planes, version=2))], "psb")
ok = got == ("ok", 1) and names == ["001.png"] and opened(os.path.join(d, "001.png"))[0].tobytes() == want_rgb.tobytes()
check(ok, f"a PSB (large document format): read the same way ({got}, {names})")


def plane16(v):
    return v.to_bytes(2, "big") * (W * H)


got, d, names = save([("deep.psd", mk.psd(W, H, [plane16(0x8000), plane16(0x1234), plane16(0xFFFF)], depth=16))],
                     "psd16")
ok = got == ("ok", 1) and names == ["001.png"] and near(opened(os.path.join(d, "001.png"))[0].getpixel((2, 2)),
                                                         (128, 18, 255), 1)
check(ok, f"a 16-bit PSD: scaled to 8 bits ({got}, {names})")

# CMYK in a PSD is stored as 255 - ink
got, d, names = save([("cmyk.psd", mk.psd(W, H, [plane(0), plane(255), plane(255), plane(255)], mode=4,
                                          icc=CMYK_ICC))], "psd_cmyk")
ok = got == ("ok", 1) and names == ["001.png"] and near(opened(os.path.join(d, "001.png"))[0].getpixel((2, 2)),
                                                         CYAN_RGB, 1)
check(ok, f"a CMYK PSD with its print profile: through the profile to sRGB ({got}, {names})")

lab_grey = ImageCms.profileToProfile(Image.merge("LAB", [Image.new("L", (1, 1), 128)] * 3), ImageCms.createProfile("LAB"),
                                     SRGB, outputMode="RGB").getpixel((0, 0))
got, d, names = save([("lab.psd", mk.psd(W, H, [plane(128)] * 3, mode=9))], "psd_lab")
ok = got == ("ok", 1) and names == ["001.png"] and near(opened(os.path.join(d, "001.png"))[0].getpixel((2, 2)),
                                                         lab_grey, 1)
check(ok, f"a Lab PSD: neutral stays neutral grey ({lab_grey}; {got}, {names})")

got, d, names = save([("flat.psd", mk.psd(W, H, rgb_planes, layers=True, merged=False))], "psd_nocomp")
check(got == ("refused", NO_COMPOSITE.format("flat.psd")) and names == [],
      f"a PSD saved without its flattened picture (Maximize Compatibility off): refused, named ({got})")
white = [plane(255)] * 3
got, d, names = save([("blank.psd", mk.psd(W, H, white, layers="drawn"))], "psd_blank_drawn")
check(got == ("refused", NO_COMPOSITE.format("blank.psd")),
      f"no version resource, a blank flattened picture while a layer is drawn: refused as missing ({got})")
got, d, names = save([("blank.psd", mk.psd(W, H, white, layers="drawn", merged=True))], "psd_blank_page")
check(got == ("ok", 1) and names == ["001.png"],
      f"the same with Photoshop's word that the flattened picture is real: a blank page is taken ({got}, {names})")
check(counted([("odd.psd", mk.psd(W, H, rgb_planes, depth=1))]) == ("refused", PSD_MODE.format("odd.psd")),
      f"a Photoshop mode / depth it cannot read: refused from the header ({counted([('odd.psd', mk.psd(W, H, rgb_planes, depth=1))])})")
want = f"big.psd has too many pixels: a page may have at most {0.0001:g} megapixels (cut a long strip into parts)"
check(counted([("big.psd", mk.psd(W, H, rgb_planes))], mp=0.0001) == ("refused", want),
      "a PSD over the pixel limit: refused from the header")
if pageimport is not None:
    real_have = pageimport.have_psd_tools
    pageimport.have_psd_tools = lambda: False
    try:
        got = counted([("page.psd", mk.psd(W, H, rgb_planes))])
    finally:
        pageimport.have_psd_tools = real_have
else:
    got = ("error", "no pageimport")
check(got == ("refused", NO_READER.format("page.psd")), f"no psd-tools on the server: a plain sentence ({got})")

# ---------------------------------------------------------------- PDF
if POPPLER:
    got, d, names = save([("drawn.pdf", mk.vector_pdf([(595, 842)]))], "pdf_vector")
    ok = got == ("ok", 1) and names == ["001.png"]
    size = opened(os.path.join(d, "001.png"))[0].size if ok else None
    check(ok and size == (math.ceil(595 * 300 / 72), math.ceil(842 * 300 / 72)),
          f"a drawn (vector) A4 page: rendered at 300 dpi, as PNG ({got}, {names}, {size})")

    rng = np.random.default_rng(7)
    scan = Image.fromarray(rng.integers(0, 256, (2400, 1500), dtype=np.uint8), "L")
    got, d, names = save([("scan.pdf", encoded(scan, "PDF", resolution=600))], "pdf_scan")
    ok = got == ("ok", 1) and names == ["001.png"]
    im = opened(os.path.join(d, "001.png"))[0] if ok else None
    check(ok and im.size == (1500, 2400) and im.mode == "L",
          f"a scanned page at 600 ppi: rendered at its own 600 dpi (every scanned pixel), grey stays one channel "
          f"({got}, {names}, {im.size if im else None}, {im.mode if im else None})")

    got, d, names = save([("drawn.pdf", mk.vector_pdf([(595, 842)]))], "pdf_cap", mp=2)
    ok = got == ("ok", 1) and names == ["001.png"]
    size = opened(os.path.join(d, "001.png"))[0].size if ok else (0, 0)
    check(ok and 1.8e6 <= size[0] * size[1] <= 2e6, f"the pixel limit lowers the resolution, never above it ({got}, {size})")

    got, d, names = save([("crop.pdf", mk.vector_pdf([(595, 842)], crop=(0, 0, 300, 400)))], "pdf_crop")
    ok = got == ("ok", 1) and names == ["001.png"]
    size = opened(os.path.join(d, "001.png"))[0].size if ok else None
    check(ok and size == (1500, 2000), f"the CropBox is the page (and the long side at least 2000 px) ({got}, {size})")

    for tag, data in (("owner", mk.encrypted_pdf(b"", b"owner")), ("user", mk.encrypted_pdf(b"user", b"owner"))):
        c = counted([("locked.pdf", data)])
        got, d, names = save([("locked.pdf", data)], "pdf_locked_" + tag)
        check(c == ("refused", LOCKED.format("locked.pdf")) and got == c and names == [],
              f"a locked PDF ({tag} password): refused by check_uploads and save_uploads, nothing written ({c}, {got})")

    small = Image.fromarray(rng.integers(0, 256, (900, 600), dtype=np.uint8), "L")
    noisy = encoded(small, "PDF", resolution=300)
    lim = (MB, len(noisy) + 1)
    got, d, names = save([("noise.pdf", noisy)], "pdf_bytes", sizes=lim)
    # the cap's own sentence now: what was really written, where the run stopped, and a part that fits (it used to be the
    # bare "is too big" the archive gives, which told the person neither where it stopped nor how to split the file)
    check(got[0] == "refused" and got[1].startswith("noise.pdf: its pages come to more than ")
          and "so the run stopped at page 1 of 1" in got[1] and "parts of about " in got[1] and names == [],
          f"PDF pages that add up to more than the archive limit: refused at the cap, saying where and how to split "
          f"({got}, {names})")
else:
    check(True, "poppler-utils not installed: PDF checks skipped")

# ---------------------------------------------------------------- pictures that cannot stay as they are
cmyk_jpg = encoded(Image.new("CMYK", (16, 16), CYAN), "JPEG", quality=100, icc_profile=CMYK_ICC)
got, d, names = save([("c.jpg", cmyk_jpg)], "pic_cmyk")
ok = got == ("ok", 1) and names == ["001.jpg"]
if ok:
    im, fmt = opened(os.path.join(d, "001.jpg"))
    ok = fmt == "JPEG" and im.mode == "RGB" and near(im.getpixel((8, 8)), CYAN_RGB, 4)
check(ok, f"a CMYK JPEG with its profile: an sRGB JPEG through the profile ({got}, {names})")

wide = Image.new("RGB", (16, 16), (30, 200, 60))
want = through(wide, WIDE_ICC).getpixel((0, 0))
got, d, names = save([("w.png", encoded(wide, "PNG", icc_profile=WIDE_ICC))], "pic_wide")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im = opened(os.path.join(d, "001.png"))[0]
    ok = near(im.getpixel((3, 3)), want, 1) and far(want, (30, 200, 60), 5) and "icc_profile" not in im.info
check(ok, f"a wide-gamut RGB picture: its colours through its profile to sRGB ({want}; {got}, {names})")

grey = Image.new("L", (16, 16), 128)
want = through(grey, GREY_ICC, "L").getpixel((0, 0))
got, d, names = save([("g.png", encoded(grey, "PNG", icc_profile=GREY_ICC))], "pic_grey")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im = opened(os.path.join(d, "001.png"))[0]
    ok = im.mode == "L" and near(im.getpixel((3, 3)), want, 1) and want > 160
check(ok, f"a grey picture with a linear grey profile: lighter, as its profile says ({want}; {got}, {names})")

g16 = encoded(Image.new("I;16", (16, 16), 32768), "PNG")
got, d, names = save([("g16.png", g16)], "pic_16")
ok = got == ("ok", 1) and names == ["001.png"]
if ok:
    im = opened(os.path.join(d, "001.png"))[0]
    ok = im.mode == "L" and im.getpixel((3, 3)) == 128
check(ok, f"a 16-bit grey PNG: an 8-bit page, mid grey stays 128 ({got}, {names})")
p16 = os.path.join(fresh("load16"), "001.png")
with open(p16, "wb") as f:
    f.write(g16)
got = attempt(lambda: wcommon.load_rgb(p16).getpixel((3, 3)))
check(got == ("ok", (128, 128, 128)), f"the worker reads a 16-bit grey page left in a project as mid grey, not white ({got})")

rgba = Image.new("RGBA", (8, 8), (255, 0, 0, 0))
rgba.putpixel((1, 1), (255, 0, 0, 255))
pal = Image.new("P", (8, 8), 0)
pal.putpalette([0, 255, 0, 0, 0, 255] + [0] * 762)
pal.putpixel((1, 1), 1)
got, d, names = save([("a.png", encoded(rgba, "PNG")), ("b.png", encoded(pal, "PNG", transparency=0))], "pic_alpha")
ok = got == ("ok", 2) and names == ["001.png", "002.png"]
if ok:
    a, b = opened(os.path.join(d, "001.png"))[0], opened(os.path.join(d, "002.png"))[0]
    ok = (a.mode == "RGB" and a.getpixel((0, 0)) == (255, 255, 255) and a.getpixel((1, 1)) == (255, 0, 0)
          and b.convert("RGB").getpixel((0, 0)) == (255, 255, 255) and b.convert("RGB").getpixel((1, 1)) == (0, 0, 255)
          and "transparency" not in b.info and b.mode != "RGBA")
check(ok, f"transparent pixels (RGBA, a palette with a transparent colour) on white ({got}, {names})")

ex = Image.Exif()
ex[0x0112] = 6
turned = Image.new("RGB", (40, 30), "white")
turned.putpixel((0, 0), (0, 0, 0))
got, d, names = save([("t.jpg", encoded(turned, "JPEG", quality=95, exif=ex.tobytes()))], "pic_exif")
ok = got == ("ok", 1) and names == ["001.jpg"]
if ok:
    im = opened(os.path.join(d, "001.jpg"))[0]
    ok = im.size == (30, 40) and im.getexif().get(0x0112, 1) == 1
check(ok, f"a phone photo's EXIF turn is applied (upright, no turn left) ({got}, {names})")

plain_png = encoded(Image.new("RGB", (30, 20), (10, 120, 200)), "PNG")
plain_jpg = encoded(Image.new("RGB", (30, 20), (10, 120, 200)), "JPEG", quality=80)
srgb_jpg = encoded(Image.new("RGB", (30, 20), (10, 120, 200)), "JPEG", quality=80, icc_profile=SRGB.tobytes())
got, d, names = save([("1.png", plain_png), ("2.jpg", plain_jpg), ("3.jpg", srgb_jpg)], "pic_plain")
ok = got == ("ok", 3) and names == ["001.png", "002.jpg", "003.jpg"]
if ok:
    ok = [open(os.path.join(d, n), "rb").read() for n in names] == [plain_png, plain_jpg, srgb_jpg]
check(ok, f"(kept as before) plain pictures, an sRGB-tagged JPEG too, stay byte for byte ({got}, {names})")

for name, data in (("photo.heic", b"\0\0\0\x18ftypheic made-up"), ("photo.heif", b"made-up"),
                   ("page.jxl", b"\xff\x0a made-up"), ("renamed.jxl", plain_png)):
    c = counted([(name, data)])
    got, d, names = save([(name, data)], "notpic")
    check(c == ("refused", f"{name} is not a picture file") and got == c and names == [],
          f"{name}: the ordinary not-a-picture sentence, whatever is inside ({c}, {got})")

zipped = io.BytesIO()
with zipfile.ZipFile(zipped, "w") as z:
    z.writestr("p/01.jpg", cmyk_jpg)
    z.writestr("p/02.png", plain_png)
got, d, names = save([("ch.cbz", zipped.getvalue())], "zip_cmyk")
ok = got == ("ok", 2) and names == ["001.jpg", "002.png"]
if ok:
    ok = (opened(os.path.join(d, "001.jpg"))[0].mode == "RGB"
          and open(os.path.join(d, "002.png"), "rb").read() == plain_png)
check(ok, f"a CMYK page inside a zip is converted too; the plain one is kept ({got}, {names})")

# ---------------------------------------------------------------- a link (no network: the fetch is played)
served = {"https://files.example.test/ch/pages.tif": TIF3, "https://files.example.test/ch/c.jpg": cmyk_jpg}
real = (download._fetch_link, download.socket.getaddrinfo, download._open)


def no_network(*_a, **_k):
    raise ValueError("this test plays no network")


download._fetch_link = lambda url, limit=None, too_big="", stop=None: (served[url], "application/octet-stream")
download.socket.getaddrinfo = lambda host, port, *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
download._open = no_network
try:
    dl = os.path.join(root, "dl_tmp")
    kw = {"log": quiet, "mp": 64}
    d = fresh("link_tif")
    got = attempt(lambda: download.download("https://files.example.test/ch/pages.tif", d, dl, 0, 300, **kw))
    check(got == ("ok", 3) and sorted(os.listdir(d)) == ["001.png", "002.png", "003.png"],
          f"a link to a TIFF: its pages ({got}, {sorted(os.listdir(d))})")
    d = fresh("link_cmyk")
    got = attempt(lambda: download.download("https://files.example.test/ch/c.jpg", d, dl, 0, 300, **kw))
    ok = got == ("ok", 1) and sorted(os.listdir(d)) == ["001.jpg"]
    check(ok and opened(os.path.join(d, "001.jpg"))[0].mode == "RGB",
          f"a link to a CMYK JPEG: converted like an upload ({got}, {sorted(os.listdir(d))})")
    d = fresh("link_heic")
    got = attempt(lambda: download.download("https://files.example.test/ch/x.heic", d, dl, 0, 300, **kw))
    check(got == ("refused", "x.heic is not a picture file") and os.listdir(d) == [],
          f"a link to a HEIC picture: the not-a-picture sentence ({got})")
finally:
    download._fetch_link, download.socket.getaddrinfo, download._open = real

# ---------------------------------------------------------------- the decode process: memory, time, environment
big = Image.new("CMYK", (8000, 6000), (200, 30, 0, 10))   # 48 MP a page, under the 64 MP limit
BIG = encoded(big, "TIFF", save_all=True, append_images=[big, big], compression="tiff_lzw")
del big
got, d, names = save([("big.tif", BIG)], "child_mem", decode={"memory_mb": 384})
left = [f for f in os.listdir(root) if f.startswith(("master_tmp_", "decode_"))]
check(got == ("refused", TOO_LARGE) and names == [] and not left,
      f"pages over the decode's memory: the too-large sentence, nothing written, nothing left ({got}, {names}, {left})")
got, d, names = save([("big.tif", BIG)], "child_time", decode={"seconds": 0.5})
left = [f for f in os.listdir(root) if f.startswith(("master_tmp_", "decode_"))]
check(got == ("refused", TOO_SLOW.format(0.5)) and names == [] and not left,
      f"a decode over its time: stopped with the time sentence, nothing written ({got}, {names}, {left})")
got, d, names = save([("big.tif", BIG)], "child_ok", decode={"memory_mb": 2048})
check(got == ("ok", 3) and names == ["001.png", "002.png", "003.png"],
      f"the same pages within the default 2048 MB: decoded ({got}, {names})")
del BIG

secret = sorted(config.SECRET_ENV)[0]
seen = []
real_popen = subprocess.Popen


def recording(cmd, *a, **kw):
    seen.append((list(cmd), dict(kw.get("env") or {}), kw.get("start_new_session")))
    return real_popen(cmd, *a, **kw)


os.environ[secret] = "made-up-secret"
subprocess.Popen = recording
try:
    got, d, names = save([("c.jpg", cmyk_jpg)], "child_env")
finally:
    subprocess.Popen = real_popen
    os.environ.pop(secret, None)
child = [s for s in seen if "transapp.pageimport" in " ".join(s[0])]
ok = (got == ("ok", 1) and len(child) == 1 and child[0][0][:2] == [sys.executable, "-I"] and child[0][2] is True
      and secret not in child[0][1] and child[0][1].get("OMP_NUM_THREADS") == "1"
      and not any("c.jpg" in part for part in child[0][0]))
check(ok, f"the decode runs in its own process group, isolated (-I), without the app's secrets, one thread, and no "
          f"upload's name on its command line ({got}, {len(child)} decode process(es))")

# one call that settles many pictures with long names: the list goes to the child on stdin (a command-line argument
# may have at most 128 KB on Linux)
dot = encoded(Image.new("RGBA", (4, 4), (0, 0, 0, 0)), "PNG")
many = [(f"{k:03d}_" + "a made-up long page name " * 8 + ".png", dot) for k in range(320)]
got, d, names = save(many, "child_many", max_pages=400)
ok = got == ("ok", 320) and len(names) == 320 and all(n.endswith(".png") for n in names)
if ok:
    im = opened(os.path.join(d, names[-1]))[0]
    ok = im.mode == "RGB" and im.getpixel((0, 0)) == (255, 255, 255)
check(ok, f"320 pictures with long names settled in one decode (a job list over 128 KB) ({got}, {len(names)} files)")

# ---------------------------------------------------------------- the PDF page's resolution among two pictures
# A mixed-raster scan: a fine text layer over a coarse colour ground, BOTH the page's size. `pdfimages -list` gives them
# the same area, so a rule choosing by area alone takes whichever is listed first -- the 150-dpi ground if it comes first,
# and the page is rendered at 171 dpi (the 2000 px floor), throwing the 600-dpi text layer away. The rule takes the
# highest resolution among the pictures covering at least half the page.
from transapp.pageimport import page_dpi  # noqa: E402
_A4 = (595.0, 842.0)
_page_in2 = (_A4[0] / 72) * (_A4[1] / 72)
_ground = ("image", 1240, 1754, 150.0, 150.0)     # page-sized, 150 dpi
_text = ("stencil", 4960, 7016, 600.0, 600.0)     # page-sized, 600 dpi, exactly the same area
check(abs((1240 / 150) * (1754 / 150) - (4960 / 600) * (7016 / 600)) < 1e-9,
      "the two made-up pictures cover exactly the same area (so area alone cannot choose)")
_dpi_ground_first = page_dpi(_A4[0], _A4[1], [_ground, _text], 64)
_dpi_text_first = page_dpi(_A4[0], _A4[1], [_text, _ground], 64)
check(_dpi_ground_first == _dpi_text_first == 600.0,
      f"the higher-resolution picture decides, whichever is listed first ({_dpi_ground_first}, {_dpi_text_first})")
check(page_dpi(_A4[0], _A4[1], [_ground], 64) < 200,
      f"…and a page with only the coarse ground is still rendered at its own low resolution ({page_dpi(_A4[0], _A4[1], [_ground], 64)})")
check(page_dpi(_A4[0], _A4[1], [("image", 100, 100, 600.0, 600.0)], 64) == 300.0,
      "a picture covering under half the page decides nothing (vector resolution)")
# the same thing end to end, through the plan the importer really uses: a made-up PDF written by the test, in both orders
import zlib  # noqa: E402


def _mixed_pdf(path, ground_first):
    """A4, two page-sized images: a 150-dpi RGB ground and a 600-dpi 1-bit layer. `ground_first` swaps their file order,
    which is what decides the order `pdfimages -list` names them in."""
    gw, gh = 1240, 1754
    tw, th = 4960, 7016
    ground = bytes([190, 210, 230]) * (gw * gh)
    stride = (tw + 7) // 8
    text = bytearray()
    for y in range(th):
        text += (b"\x00" * stride) if y % 12 < 3 else (b"\xff" * stride)

    def stream(data, extra):
        d = zlib.compress(bytes(data))
        return (b"<< " + extra + b" /Filter /FlateDecode /Length " + str(len(d)).encode() + b" >>\nstream\n"
                + d + b"\nendstream")

    g = stream(ground, b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                       b"/BitsPerComponent 8" % (gw, gh))
    t = stream(text, b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                      b"/BitsPerComponent 1" % (tw, th))
    img = [g, t] if ground_first else [t, g]
    xo = b"/G 1 0 R /T 2 0 R" if ground_first else b"/T 1 0 R /G 2 0 R"
    content = b"q 595 0 0 842 0 0 cm " + (b"/G Do Q q 595 0 0 842 0 0 cm /T Do Q" if ground_first
                                          else b"/T Do Q q 595 0 0 842 0 0 cm /G Do Q")
    seq = img + [
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Page /Parent 6 0 R /MediaBox [0 0 595 842] /Resources << /XObject << " + xo +
        b" >> >> /Contents 3 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Catalog /Pages 5 0 R >>",
    ]
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(seq, 1):
        offs.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(seq) + 1).encode() + b"\n0000000000 65535 f \n"
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += (b"trailer\n<< /Size " + str(len(seq) + 1).encode() + b" /Root 6 0 R >>\nstartxref\n"
            + str(xref).encode() + b"\n%%EOF\n")
    with open(path, "wb") as f:
        f.write(bytes(out))


from transapp import pageimport as _pi  # noqa: E402
for _order in (True, False):
    _p = os.path.join(fresh("mixedpdf"), "mixed_%s.pdf" % ("ground" if _order else "text"))
    _mixed_pdf(_p, _order)
    _plan = _pi._pdf_plan(_p, 1, os.path.basename(_p), 64)
    check(_plan == [600.0], f"the importer plans 600 dpi from the real file, {'ground' if _order else 'text'} listed first ({_plan})")

# ---------------------------------------------------------------- the output estimate is measured, not a pixels x bound
# A page of type compresses to a fraction of its pixels, so an up-front "3 bytes a pixel" bound refused files that fit by
# two orders of magnitude: a 600-dpi A4 page writes about 0.5 MB, not 90 MB. Nothing is refused before a render any more;
# the exact accounting in `put` is the hard cap, the per-page cap is checked on each page's REAL bytes, and a file that
# cannot fit is stopped early from what its first pages really wrote.
from transapp.pageimport import pdf_page_too_big, pdf_out_too_big, _pdf_projection  # noqa: E402
import time as _time  # noqa: E402
_MB = 1024 * 1024

# the sentence states the real size: bytes in, and the right unit out (a page of 0.5 MB is "1 MB", a page of 104 MB is
# "104 MB" -- it used to read "0 MB" because megabytes were handed to a byte formatter)
_said = pdf_page_too_big("page.pdf", 104 * _MB, 50 * _MB)
check("comes to 104 MB" in _said,
      f"the per-page sentence states the page's real size in MB ({_said[:60]!r}…)")
_said_small = pdf_page_too_big("page.pdf", 530000, 50 * _MB)
check("comes to 518 KB" in _said_small or "comes to 517 KB" in _said_small,
      f"…and a page under a megabyte reads in KB, not 0 MB ({_said_small[:60]!r}…)")

# the split advice comes from the measured bytes a page, and a part of that size really fits the cap
_said = pdf_out_too_big("scan.pdf", 300, 300 * _MB, 60 * _MB, 0.5, 5)
_part = int("".join(ch for ch in _said.split("parts of about ")[1].split(" pages")[0] if ch.isdigit()))
check(0 < _part < 300 and _part * (_MB) < 60 * _MB,
      f"the refusal names a part size from the measured bytes a page ({_part} pages, {_said[:50]!r}…)")
_said = pdf_out_too_big("scan.pdf", 300, 2100 * _MB, 2000 * _MB, 0.5, 5)
check("2.1 GB" in _said and "split" in _said,
      f"a file projected over the cap says its measured size and how to split ({_said[:70]!r}…)")

# a page of it is 34.8 megapixels at 600 dpi -- the plan is right, and the estimate no longer refuses it
def _page_pdf(path, pages, dpi=600, colour=False, light_after_first=False, colour_first=None):
    """A made-up PDF of A4 pages, each a page-sized picture: 8-bit RGB when `colour`, else a 1-bit grey stencil.
    `light_after_first` makes every page after the first a light 1-bit stencil (a book with a heavy cover).
    `colour_first` = the first N pages are colour and the rest are the light stencil (a manga volume: a colour cover and
    front pages, a grey body); it overrides `light_after_first`."""
    pw, ph = int(595 / 72 * dpi), int(842 / 72 * dpi)
    objs = []
    if colour:
        base = bytearray()
        for x in range(pw):
            base += bytes(((x * 7) % 256, (x * 13) % 256, (x * 29) % 256))
        d = zlib.compress(bytes(base) * ph, 1)
        objs.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                    b"/BitsPerComponent 8 /Filter /FlateDecode /Length " % (pw, ph) + str(len(d)).encode()
                    + b" >>\nstream\n" + d + b"\nendstream")
    lw, lh = 1240, 1754
    stride = (lw + 7) // 8
    light = b"".join((b"\x00" * stride if y % 12 < 3 else b"\xff" * stride) for y in range(lh))
    ld = zlib.compress(light, 1)
    objs.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray "
                b"/BitsPerComponent 1 /Filter /FlateDecode /Length " % (lw, lh) + str(len(ld)).encode()
                + b" >>\nstream\n" + ld + b"\nendstream")
    content = b"q 595 0 0 842 0 0 cm /I Do Q"
    objs.append(b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream")
    # objects so far: colour ? (1 the cover, 2 the light stencil, 3 the content) : (1 the stencil, 2 the content)
    cover_obj, light_obj = (1, 2) if colour else (2, 2)
    first_page = len(objs) + 1
    pn = first_page + pages          # the Pages object right after the pages
    cat = pn + 1
    for k in range(pages):
        if colour_first is not None:
            use = cover_obj if k < colour_first else light_obj
        else:
            use = cover_obj if (colour and (k == 0 or not light_after_first)) else light_obj
        objs.append(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /I %d 0 R >> >> "
                    b"/Contents %d 0 R >>" % (pn, use, 3 if colour else 2))
    objs.append(b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % (first_page + k) for k in range(pages))
                + b"] /Count %d >>" % pages)
    objs.append(b"<< /Type /Catalog /Pages %d 0 R >>" % pn)
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offs.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += (b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root " + str(cat).encode()
            + b" 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n")
    with open(path, "wb") as f:
        f.write(bytes(out))


def _text_pdf(path, pages, lines=40):
    """A made-up PDF of vector-text pages (a novel's shape: real text, so it compresses far below its pixels)."""
    body = (b"BT /F1 12 Tf 60 780 Td 14 TL\n"
            + b"".join(b"(The quick brown fox jumps over the lazy dog near the river bank at dawn today.) '\n"
                       for _ in range(lines)) + b"ET")
    objs = [b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream"]
    first_page = len(objs) + 1        # objects 1 and 2 are the font and the content, then the pages
    pn = first_page + pages           # the Pages object right after them, the Catalog after that
    cat = pn + 1
    for _ in range(pages):
        objs.append(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 1 0 R >> >> "
                    b"/Contents 2 0 R >>" % pn)
    objs.append(b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % (first_page + k) for k in range(pages))
                + b"] /Count %d >>" % pages)
    objs.append(b"<< /Type /Catalog /Pages %d 0 R >>" % pn)
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += str(i).encode() + b" 0 obj\n" + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += (b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root " + str(cat).encode()
            + b" 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n")
    with open(path, "wb") as f:
        f.write(bytes(out))


def _import(path, label, cap, pages, page_mb=50, seconds=600):
    """Import one PDF through the real child -> (the page files, the total bytes) or the refusal's sentence."""
    out = fresh("pdfout_" + label.replace(".", "_"))
    try:
        got = _pi.decode([{"path": path, "kind": "pdf", "label": label, "max_bytes": cap,
                           "page_bytes": page_mb * _MB,
                           "out": [os.path.join(out, "%03d" % k) for k in range(1, pages + 1)]}],
                         os.path.dirname(path), 64, seconds=seconds)
        files = [f for f in sorted(os.listdir(out))]
        return files, sum(os.path.getsize(os.path.join(out, f)) for f in files)
    except ValueError as e:
        return None, str(e)


# --- a 600-dpi A4 page imports, both orders of the mixed-raster page (the plan says 600 dpi; the page writes well under
# the 50 MB per-page cap, so refusing it turned away a file that fits)
for _order in (True, False):
    _d = fresh("mixed600_%s" % ("ground" if _order else "text"))
    _p = os.path.join(_d, "mixed.pdf")
    _mixed_pdf(_p, _order)
    _files, _got = _import(_p, "mixed_%s.pdf" % ("ground" if _order else "text"), 2000 * _MB, 1)
    check(_files and len(_files) == 1 and _got < 50 * _MB,
          f"the mixed-raster 600-dpi page imports, {'ground' if _order else 'text'} listed first "
          f"({len(_files or [])} page, {_got / _MB if _files else _got})")

# --- a plain one-page 600-dpi A4 page imports (its pixels are 34.8 MP, under the 64 MP pixel cap)
_d = fresh("plain600")
_p = os.path.join(_d, "plain600.pdf")
_page_pdf(_p, 1, 600, colour=True)
_files, _got = _import(_p, "plain600.pdf", 2000 * _MB, 1)
check(_files == ["001.png"] and _got < 50 * _MB,
      f"a one-page 600-dpi A4 page imports ({_got / _MB if _files else _got})")

# --- the per-page cap: a page over it is rendered again at a lower dpi until its real PNG fits, not refused at once
_d = fresh("perpage")
_p = os.path.join(_d, "big.pdf")
_page_pdf(_p, 1, 600, colour=True)
_files_full, _full = _import(_p, "big.pdf", 2000 * _MB, 1, page_mb=50)
_kb = f"{_full / 1024:.0f} KB" if isinstance(_full, int) else _full
check(_files_full and isinstance(_full, int) and _full > 300000,
      f"at 600 dpi the page writes {_kb}, more than a low per-page cap allows")
# a cap well under the natural page: the page is lowered until it fits, and it is still one page at a real resolution
_files, _got = _import(_p, "big.pdf", 2000 * _MB, 1, page_mb=0.25)
check(_files == ["001.png"] and isinstance(_got, int) and _got <= 0.25 * _MB + 1,
      f"a page over its cap is rendered again at a lower dpi and fits it ({_files}, "
      f"{(f'{_got / 1024:.0f} KB' if isinstance(_got, int) else _got)})")
# the lowered page is a real picture, not a sliver: `_import` returns the names, and the previous import's files stay
# under root, so read back the one that import left
_low = None
for _cand_dir in sorted(os.listdir(root)):
    if _cand_dir.startswith("pdfout_big_"):
        _f = os.path.join(root, _cand_dir, "001.png")
        if os.path.isfile(_f):
            _low = _f
check(_low is not None, "the lowered page was written")
if _low:
    with Image.open(_low) as _im:
        check(_im.width >= 300 and _im.height >= 400,
              f"…and it is still a readable page, not a sliver ({_im.width}x{_im.height})")
# a page that cannot fit even at the floor is refused, naming the page and its real size
_files_tiny, _said_tiny = _import(_p, "big.pdf", 2000 * _MB, 1, page_mb=0.005)
_said_tiny = _said_tiny if isinstance(_said_tiny, str) else ""
check(_files_tiny is None and "page 1" in _said_tiny and "comes to" in _said_tiny,
      f"a page that cannot fit even lowered is refused, naming the page and its real size ({_said_tiny[:80]!r}…)")

# --- a 300-page vector-text PDF imports: it writes 129 MB, not the 6.6 GB a pixels x bound estimate said
_d = fresh("novel")
_p = os.path.join(_d, "novel.pdf")
_text_pdf(_p, 300)
_files, _got = _import(_p, "novel.pdf", 2000 * _MB, 300, seconds=900)
_per = f"{_got / 300 / 1024:.0f} KB" if _files else _got
check(_files and len(_files) == 300 and _got < 400 * _MB,
      f"a 300-page vector-text PDF imports, at about {_per} a page "
      f"({len(_files or [])} pages, {(_got / _MB) if _files else _got} MB)")

# --- a big scan is refused EARLY, from the pages written, with a part size that then imports
_d = fresh("bigscan")
_p = os.path.join(_d, "scan.pdf")
_page_pdf(_p, 300, 600, colour=True)
_t0 = _time.time()
_files, _said = _import(_p, "scan.pdf", 60 * _MB, 300)
_took = _time.time() - _t0
check(_files is None and "split" in _said and "MB" in _said,
      f"a 300-page 600-dpi scan is refused with how to split ({(_said or '')[:80]!r}…)")
check(_took < 60, f"…and refused early, on its first pages, not after the whole run ({_took:.1f} s)")
_part = int("".join(ch for ch in _said.split("parts of about ")[1].split(" pages")[0] if ch.isdigit())) if "parts of about " in _said else 0
check(_part > 0, f"…and the part size is a positive count of pages ({_part})")

# --- a cover page much heavier than the rest does not refuse a book that fits. The rate is the LOWEST bytes a pixel of
# the last few pages written, so a photographic cover cannot set the rate for the whole book: neither would the mean nor
# the median (a median with most of the first pages light is already the light rate; the low rate is what holds when
# several of the first pages are heavy).
_d = fresh("cover")
_p = os.path.join(_d, "book.pdf")
_page_pdf(_p, 60, 600, colour=True, light_after_first=True)
# measure the book's real total first, with a cap it certainly fits under
_files_all, _total_all = _import(_p, "book.pdf", 2000 * _MB, 60)
check(_files_all and _total_all > 0, f"the cover book really writes {_total_all / _MB:.1f} MB")
# then import it with a cap just over its real total: a projection that let the one heavy cover set the rate would refuse
_cap = int(_total_all * 1.05) + 1024 * 1024
_files, _got = _import(_p, "book.pdf", _cap, 60)
check(_files and len(_files) == 60,
      f"a colour cover heavier than the rest does not refuse a book that fits ({len(_files or [])} pages, "
      f"{(_got / _MB if _files else _got)} MB under a {_cap / _MB:.1f} MB cap)")

# --- a file that reaches the cap, not the projection, says what was written, WHERE it stopped and how to split.
# A cap 10 % under the book's real total is case B: the projection stays under the refusal line (it is less
# than 1.25 x the cap), so the run goes on to the cap, and the cap's own sentence has to answer for it.
_d = fresh("capstop")
_p = os.path.join(_d, "book.pdf")
_page_pdf(_p, 40, 300, colour=True)
_files_all, _total_all = _import(_p, "book.pdf", 2000 * _MB, 40)
check(_files_all and len(_files_all) == 40, f"the 40-page book really writes {_total_all / _MB:.1f} MB")
_cap = int(_total_all * 0.90) if _files_all else 0
_files, _said = _import(_p, "book.pdf", _cap, 40)
_said = _said if isinstance(_said, str) else ""
check(_files is None and "come to more than" in _said and "so the run stopped at page " in _said
      and "parts of about " in _said,
      f"a file 10 % over the cap is refused at the cap with where it stopped and a part that fits ({_said[:110]!r}…)")
# the page it names is a page of this file (a run stops at a page that is really there), and the part is a real count
_stopped = int("".join(ch for ch in _said.split("stopped at page ")[1].split(" of ")[0] if ch.isdigit())) if "stopped at page " in _said else 0
_part = int("".join(ch for ch in _said.split("parts of about ")[1].split(" pages")[0] if ch.isdigit())) if "parts of about " in _said else 0
check(1 <= _stopped <= 40 and _part >= 1,
      f"…it names a real page of the file ({_stopped} of 40) and a part of at least one page ({_part})")

# the projection's own arithmetic: one heavy page among light ones must not set the rate. The rate is the LOWEST of the
# last few pages, so a heavy page can never set it -- the check is that the projection prices the rest of the book at the
# light pages' rate, whatever the heavy one cost.
_light, _heavy = 2_000_000, 30_000_000
_written = [_heavy] + [_light] * 4
_pixels = [9_000_000] * 5
_proj, _rate = _pdf_projection(_written, _pixels, 95 * 9_000_000)
check(_rate == _light / 9_000_000,
      f"the projection takes the lowest rate of the last pages, not a heavy page's ({_rate:.6f} bytes a pixel)")
check(_proj == sum(_written) + 95 * 9_000_000 * (_light / 9_000_000),
      f"…and prices every page still to come at it ({_proj / _MB:.1f} MB for the 100-page book)")

# --- a manga volume's shape -- 3 colour pages among the first 5, then 297 grey ones. The median rate of the first
# five is a colour page's, so the rest of the book was priced as colour and a book that really writes 1.40 GB was refused
# at page 5 as "about 3.8 GB". The low rate prices it at the grey pages it really is made of. The per-page numbers are the
# review's p179: 13.15 MB a colour page, 4.58 MB a grey one, 300 A4 pages at 300 ppi.
_c_pg, _g_pg, _px_pg = 13.15 * _MB, 4.58 * _MB, 8_700_000
_pages = 300
_written = [_c_pg, _c_pg, _c_pg, _g_pg, _g_pg]
_pixels = [_px_pg] * 5
_left = (_pages - 5) * _px_pg
_real = 3 * _c_pg + (_pages - 3) * _g_pg
_proj, _rate = _pdf_projection(_written, _pixels, _left)
check(_real / _MB > 1300 and _proj / _MB < 1500,
      f"3 colour pages among the first 5 no longer price a 1.4 GB book as colour ({_proj / _MB:.0f} MB projected "
      f"for {_real / _MB:.0f} MB really written)")
check(_proj <= _real * 1.01,
      f"…its projection is the book's real size, not an over-estimate ({_proj / _MB:.0f} MB against {_real / _MB:.0f} MB)")
# the same five pages at the old rule, to state what was wrong: the median of the five rates is the colour one
_rates = sorted(b / q for b, q in zip(_written, _pixels))
_mid = len(_rates) // 2
_med = _rates[_mid] if len(_rates) % 2 else (_rates[_mid - 1] + _rates[_mid]) / 2.0
_old = sum(_written) + _left * _med
check(_old > 2000 * _MB * 1.25 and _proj < 2000 * _MB * 1.25,
      f"…while the median rate refuses it ('about {_old / _MB / 1000:.1f} GB' — 3.8 GB) and the low rate "
      f"lets a 2000 MB cap through ({_proj / _MB:.0f} MB)")

# an all-colour book is still stopped at page 5: every recent page is heavy, so the low rate is a colour page's
_proj_all, _rate_all = _pdf_projection([_c_pg] * 5, [_px_pg] * 5, (_pages - 5) * _px_pg)
check(_proj_all > 2000 * _MB * 1.25,
      f"an all-colour book is still refused at page 5 ({_proj_all / _MB:.0f} MB, over the 2500 MB refusal line)")

# a book of blank pages first and colour after is still stopped early: the blank pages write almost nothing, so the low
# rate is near zero and the projection stays low -- what stops it is the exact cap, which counts the real bytes. The five
# blank pages' mark must not already refuse it (it would be a false refusal of a book whose colour part is small).
_blank_pg = 1200.0
_proj_blank, _rate_blank = _pdf_projection([_blank_pg] * 5, [_px_pg] * 5, 25 * _px_pg)
check(_proj_blank < 1 * _MB,
      f"a book of blank pages first projects to nothing from them ({_proj_blank / 1024:.0f} KB), so the exact cap decides "
      f"when the colour pages begin")

check.done()
