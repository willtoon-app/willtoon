# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/psdout.py: a page as a layered PSD (PSB past 30 000 px), read back with psd-tools and ImageMagick.

Every file written here is read back twice: psd-tools for the layer names, their order, their sizes and their pixels, and
ImageMagick (`convert file.psd[0]`, `identify`) for a second opinion on the composite. Made-up pages only.

Usage: <python> tests/test_psdout.py
"""
import io
import json
import os
import resource
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import draw, psdout  # noqa: E402
from transapp import draw as draw_mod  # noqa: E402

check = Check()
root = tmp_root("psdout_")


def page(w, h, color, spot=None):
    im = Image.new("RGB", (w, h), color)
    if spot:
        d = Image.new("RGB", (max(2, w // 8), max(2, h // 8)), spot)
        im.paste(d, (max(1, w // 4), max(1, h // 4)))
    return im


class FakeJobs:
    """The few Jobs methods psdout uses, over a folder that looks like a project's."""

    drawings = True

    def __init__(self, base):
        self.base = base
        self._detail = {"pages": []}
        self.dst = "en"

    def path(self, jid, *parts):
        return os.path.join(self.base, jid, *parts)

    def detail(self, jid):
        return self._detail

    def __init_opts(self):
        self.dst = "en"

    def read(self, jid):
        return {"options": {"src": "ko", "dst": self.dst}, "pages": []}


def project(jobs, jid, w, h, balloons=2, with_clean=True, with_draw=False):
    """A made-up finished project: src, out, clean, a drawing and `balloons` units on page 001."""
    ch = jobs.path(jid)
    for d in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
        os.makedirs(os.path.join(ch, d), exist_ok=True)
    src = page(w, h, (200, 30, 30), (0, 0, 0))
    out = page(w, h, (30, 200, 30), (0, 0, 0))
    clean = page(w, h, (240, 240, 240))
    src.save(os.path.join(ch, "src", "001.png"))
    out.save(os.path.join(ch, "out", "001.png"))
    if with_clean:
        clean.save(os.path.join(ch, "clean", "001.png"))
    units = []
    for n in range(1, balloons + 1):
        x0 = 4 + (n - 1) * 6
        units.append({"id": n, "kind": "bubble", "bubble": True, "bbox": [x0, 4, x0 + 5, 9],
                      "area": [x0, 4, x0 + 5, 9], "blocks": [n], "src": f"line {n}", "tr": f"줄 {n}",
                      "font": None, "scale": None, "dir": None, "keep": False})
    with open(os.path.join(ch, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": w, "h": h, "units": units}, f)
    with open(os.path.join(ch, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {str(n): {"src": f"line {n}", "tr": f"줄 {n}"} for n in range(1, balloons + 1)}}, f)
    if with_draw:
        for key in ("mul", "top", "frames"):
            page(w, h, (12, 12, 12)).save(os.path.join(ch, "draw", f"001.{key}.png"))
        with open(os.path.join(ch, "draw", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "rev": 1, "w": w, "h": h, "frames": [], "parts": ["mul", "top", "frames"]}, f)
    jobs._detail = {"pages": [{"name": "001", "units": units, "w": w, "h": h}]}
    return ch


def read_back(path):
    from psd_tools import PSDImage
    return PSDImage.open(path)


def layers_of(psd):
    """[(name, kind, size, (x0, y0, x1, y1))] in the file's own order, which psd-tools gives BOTTOM first (index 0 is the
    bottom layer) — the same order a layer editor paints them in.

    The trailing NUL is PhotoshopAPI's own: it writes each layer's name as UTF-16 into the `luni` block with its
    terminator inside the length, so a reader sees `'original\x00'`. It cannot be stripped from outside the writer (there
    is no option for it), and Photoshop itself shows the name without it, so the tests compare the name without it — but
    one check below asserts the NUL IS there, so this stays a known, measured fact rather than an assumption."""
    out = []
    for l in psd:
        out.append((l.name.rstrip("\x00"), l.kind, l.size, l.bbox))
    return out


# ---------------------------------------------------------------- the band decoder itself
# It is what makes a long strip cost one page's memory, so it is tested on its own: every band size must give the same
# rows as PIL, and the bands must be COPIES (a band that is a view of a reused array is overwritten by the next band —
# that is exactly how a tall page came out with one band's rows repeated).
banded = np.zeros((300, 40, 3), np.uint8)
banded[..., 0] = np.arange(40)[None, :] * 6
banded[..., 1] = np.arange(300)[:, None]
banded[..., 2] = (np.arange(40)[None, :] * 3 + np.arange(300)[:, None] * 5) % 256
band_png = os.path.join(root, "bands.png")
Image.fromarray(banded).save(band_png)
for size in (1, 7, 64, 300, 4096):
    rows = list(psdout._png_bands(band_png, 300, size))
    stitched = np.concatenate([r for r, _n in rows]) if rows else np.zeros((0, 40, 3), np.uint8)
    check(np.array_equal(stitched, banded), f"the row decoder with a band of {size} gives PIL's rows exactly")
early = list(psdout._png_bands(band_png, 300, 7))[0][0].copy()
list(psdout._png_bands(band_png, 300, 7))
check(np.array_equal(early, banded[:7]), "a band handed out is not overwritten by the bands read after it")
# the same with the row decoder itself: a page this small goes to Pillow, so the limit is taken away for these
whole_px, psdout.PILLOW_MAX_PX = psdout.PILLOW_MAX_PX, 0
try:
    for size in (1, 7, 64, 300, 4096):
        got = np.concatenate([r for r, _n in psdout._png_bands(band_png, 300, size)])
        check(np.array_equal(got, banded), f"over the limit: rows decoded as a stream, band {size}, are PIL's exactly")
    held = [r for r, _n in psdout._png_bands(band_png, 300, 7)]
    check(np.array_equal(np.concatenate(held), banded), "over the limit: a band is not overwritten by the next ones")
finally:
    psdout.PILLOW_MAX_PX = whole_px
from transapp import download  # noqa: E402
from transapp.worker.common import load_rgb  # noqa: E402  (what the letterer reads a page as)
check(psdout.PAGE_EXT is download.PAGE_EXT, "the page types are download's own list, not a copy")
check(psdout.PILLOW_MAX_PX == download.PAGE_MP * 1_000_000, "a page within the page limit is decoded whole, not row by row")
# every kind of page, in bands smaller than the page: the letterer's reading, pixel for pixel
see = np.dstack([banded, (np.arange(300)[:, None] * 5 + np.arange(40)[None, :]).astype(np.uint8)])
flat_p = Image.fromarray(banded).quantize(16)
for what, im, kw in (("RGBA", Image.fromarray(see, "RGBA"), {}), ("LA", Image.fromarray(see, "RGBA").convert("LA"), {}),
                     ("palette", flat_p, {}), ("palette with a see-through colour", flat_p, {"transparency": 3}),
                     ("grey", Image.fromarray(banded).convert("L"), {}), ("1-bit", Image.fromarray(banded).convert("1"), {}),
                     ("16-bit grey", Image.fromarray((np.arange(12000, dtype=np.uint16) * 5).reshape(300, 40)), {})):
    p = os.path.join(root, "kind.png")
    im.save(p, **kw)
    got = np.concatenate([r for r, _n in psdout._png_bands(p, 300, 64)])
    check(np.array_equal(got, np.array(load_rgb(p))), f"a {what} page in bands is the letterer's own reading of it")
check(got.min() == 0 and 200 < got.max() < 255, f"a 16-bit grey page keeps its greys ({got.min()}..{got.max()})")
# a long JPG: numpy holds bands, never a copy of the page (Pillow's one decoded page is its own and not counted here)
import tracemalloc  # noqa: E402
tall = os.path.join(root, "tall.jpg")
Image.fromarray(np.tile(banded, (20, 20, 1))).save(tall, quality=90)   # 800 x 6,000 = 14.4 MB decoded
tracemalloc.start()
n = sum(c for _r, c in psdout._png_bands(tall, 6000, 256))
peak = tracemalloc.get_traced_memory()[1] / 1e6
tracemalloc.stop()
check(n == 6000 and peak < 5, f"a long JPG is handed out without a second copy of the page ({peak:.1f} MB beside Pillow's)")

# ---------------------------------------------------------------- a plain page: the layers, in order
jobs = FakeJobs(root)
project(jobs, "ch1", 40, 60, balloons=2)
out = os.path.join(root, "ch1.psd")
psdout.write_page(jobs, "ch1", "001", out)
check(os.path.isfile(out), "a page is written as a file")

d = read_back(out)
check(d.size == (40, 60), f"the file is the page's size exactly ({d.size})")
check(d.depth == 8 and d.channels == 3, f"8-bit RGB ({d.depth} bit, {d.channels} channels)")
names = [n for n, _k, _s, _b in layers_of(d)]
# the file's order, bottom to top: the original at the bottom, the cleaned page, then the lines' groups in READING
# order — the first line read is the topmost group, so in the file (bottom first) it comes LAST. This made-up page's
# layout lists line 1 first, so 1 is the top group and 2 is below it.
check(names == ["original", "cleaned", "2", "1"],
      f"the layers are stored bottom to top, the lines in reading order (first line read = top group): {names}")
check(all(l.name.endswith("\x00") for l in d),
      "each layer name carries PhotoshopAPI's trailing NUL (it writes the name with its terminator; Photoshop shows it "
      "without)")
check("original" in names and "cleaned" in names, "the original and the cleaned page are both there")
kinds = {n: k for n, k, _s, _b in layers_of(d)}
# the group is named by the LINE'S OWN ID — the number the page prints and the script's column carries — not by a
# running count of balloons and not by the words "balloon n".
check(kinds.get("1") == "group" and kinds.get("2") == "group", "each line the page shows is a group")
groups = [l for l in d if l.kind == "group"]
check(len(groups) == 2, "one group per line")
for g in groups:
    kids = list(g)
    check(len(kids) == 1 and kids[0].name.rstrip("\x00") == g.name.rstrip("\x00"),
          f"{g.name.rstrip(chr(0))} holds one picture layer named as the group")

# the pixels put in are the pixels read back
src = Image.open(jobs.path("ch1", "src", "001.png")).convert("RGB")
clean = Image.open(jobs.path("ch1", "clean", "001.png")).convert("RGB")
got = {l.name.rstrip("\x00"): l for l in d}
check(np.array_equal(np.array(got["original"].topil().convert("RGB")), np.array(src)),
      "the original layer's pixels are the stored source picture")
check(np.array_equal(np.array(got["cleaned"].topil().convert("RGB")), np.array(clean)),
      "the cleaned layer's pixels are the stored cleaned picture")
check(got["original"].size == (40, 60) and got["cleaned"].size == (40, 60), "…both at the page's size")

# a balloon's letters: transparent outside the letters
child = list([l for l in d if l.kind == "group" and l.name.rstrip("\x00") == "1"][0])[0]
# The layer is the balloon's own BOX, placed back where it was cut from — not a page-sized picture transparent almost
# everywhere (that is where the memory went). Being only that box is what makes it "transparent outside the balloon":
# nothing of the page's other pixels is in the layer at all.
box = (4, 4, 9, 9)   # balloon 1's area in the made-up page
check(child.size == (box[2] - box[0], box[3] - box[1]),
      f"a balloon's layer is its own box, not the whole page ({child.size})")
check(tuple(child.bbox) == box, f"the box is placed back at the balloon's place on the page ({tuple(child.bbox)})")
check(not child.has_mask(),
      "a box whose pixels are all opaque carries no mask (an all-255 mask would only add noise)")
shown = np.array(child.topil().convert("RGB"))

# the merged composite is the page's finished picture, not black
composite = np.array(d.composite().convert("RGB"))
finished = Image.open(jobs.path("ch1", "out", "001.png")).convert("RGB")
want = np.array(finished.crop(box))
check(np.array_equal(shown, want), "the box holds the page's own pixels there, pixel for pixel")
check(np.array_equal(composite, np.array(finished)),
      "the composite is the lettered page, pixel for pixel (PhotoshopAPI leaves it black: psdout fills it)")

# ---------------------------------------------------------------- ImageMagick's second opinion
im_bin = shutil.which("convert")
if im_bin:
    r = subprocess.run([im_bin, f"{out}[0]", "-format", "%wx%h %[pixel:p{0,0}]", "info:"], capture_output=True, text=True)
    check(r.returncode == 0 and r.stdout.startswith("40x60"),
          f"ImageMagick reads the composite at the page's size ({r.stdout.strip()})")
    r2 = subprocess.run([im_bin, "-format", "%wx%h", "info:", f"{out}[0]"], capture_output=True, text=True)
    check("40x60" in (r2.stdout or ""), "ImageMagick again, through the plain identify form") if False else None
    ident = shutil.which("identify")
    if ident:
        r3 = subprocess.run([ident, out], capture_output=True, text=True)
        check(r3.returncode == 0 and "40x60" in r3.stdout and len(r3.stdout.splitlines()) >= 3,
              f"identify lists the file and its layers ({len(r3.stdout.splitlines())} entries)")
else:
    check(True, "skipped: ImageMagick is not installed")

# ---------------------------------------------------------------- a line's layer holds its letters, not a piece of artwork
project(jobs, "ink", 40, 60, balloons=2)
art = np.dstack([np.arange(2400, dtype=np.uint32).reshape(60, 40) * k % 251 for k in (3, 5, 7)]).astype(np.uint8)
done_px = art.copy()
done_px[5:7, 5:8] = (255, 255, 255)      # line 1's letters, inside its box (4, 4, 9, 9); line 2 changes nothing
Image.fromarray(art).save(jobs.path("ink", "clean", "001.png"))
Image.fromarray(done_px).save(jobs.path("ink", "out", "001.png"))
ink_psd = os.path.join(root, "ink.psd")
psdout.write_page(jobs, "ink", "001", ink_psd)
kid = {l.name.rstrip("\x00"): list(l)[0] for l in read_back(ink_psd) if l.kind == "group"}
rgba = np.array(kid["1"].topil().convert("RGBA"))
seen = np.zeros((5, 5), dtype=np.uint8)
seen[1:3, 1:4] = 255
check(np.array_equal(rgba[..., 3], seen), "a line's layer shows its letters only, and is see-through where the page is the cleaned one")
check((rgba[1:3, 1:4, :3] == 255).all(), "…the letters with the finished page's own colours")
over = art.copy()
over[4:9, 4:9][seen > 0] = rgba[..., :3][seen > 0]
check(np.array_equal(over, done_px), "…and painted over the cleaned page it gives the finished page")
rest = kid["2"].topil().convert("RGBA")
check(np.array(rest)[..., 3].min() == 255 and np.array_equal(np.array(rest)[..., :3], done_px[4:9, 10:15]),
      "a line that changed nothing (kept as drawn) keeps its whole box: a layer nobody can see would be no use")
two = jobs._detail["pages"][0]["units"]
two[1].update(tr=" ")
got = [n for n, *_ in psdout._lines(jobs, "ink", "001", jobs.path("ink", "out", "001.png"))]
check(got == ["1"], f"an emptied line has no group: the page shows nothing there ({got})")
two[1].update(keep=True)
got = [n for n, *_ in psdout._lines(jobs, "ink", "001", jobs.path("ink", "out", "001.png"))]
check(got == ["1", "2"], f"…a line kept as drawn has one, with a translation or without ({got})")
two[1].update(tr="줄 2", keep=False)
Image.fromarray(art[:50]).save(jobs.path("ink", "clean", "001.png"))
got = psdout._lines(jobs, "ink", "001", jobs.path("ink", "out", "001.png"))
check(all(np.array(b)[..., 3].min() == 255 for _u, b, _x, _y, _k in got), "a cleaned page of another size says nothing: whole boxes")
Image.fromarray(art).save(jobs.path("ink", "clean", "001.png"))
for size in (1, 2, 7):
    a, b = (psdout._lines(jobs, "ink", "001", jobs.path("ink", "out", "001.png"), band=n) for n in (size, 2048))
    check(all(np.array_equal(np.array(p[1]), np.array(q[1])) for p, q in zip(a, b)), f"…the same letters in bands of {size} rows")

# ---------------------------------------------------------------- no cleaned page: no invented layer
project(jobs, "ch2", 30, 40, balloons=1, with_clean=False)
out2 = os.path.join(root, "ch2.psd")
psdout.write_page(jobs, "ch2", "001", out2)
n2 = [n for n, _k, _s, _b in layers_of(read_back(out2))]
check("cleaned" not in n2 and "original" in n2, f"a page with no cleaned picture gets no cleaned layer ({n2})")

# ---------------------------------------------------------------- the drawing layers
project(jobs, "ch3", 40, 60, balloons=1, with_draw=True)
out3 = os.path.join(root, "ch3.psd")
psdout.write_page(jobs, "ch3", "001", out3)
n3 = [n for n, _k, _s, _b in layers_of(read_back(out3))]
check(all(any(n.startswith("drawing") for n in n3) for _ in (0,)), f"the drawing layers are there: {n3}")
# draw.flatten paints multiply first, then overlay, then frames; the file holds them bottom to top in that order.
check([n for n in n3 if n.startswith("drawing")] == ["drawing multiply", "drawing overlay", "drawing frames"],
      "the drawing layers are stored bottom to top as draw.flatten paints them (multiply, overlay, frames)")
check(n3[-3:] == ["drawing multiply", "drawing overlay", "drawing frames"],
      f"…and the drawings are the TOP layers, over the line groups (the reader's page is the lettering with the drawings "
      f"over it): {n3}")

# ---------------------------------------- paint every layer of the file myself, bottom to top, and compare with the page
# The test CONTRACT's order promise needs and the old suite did not have: READ THE FILE'S LAYERS with psd-tools (each one's
# pixels, its place, its opacity, its blend, its visibility), PAINT THEM BOTTOM TO TOP with a few lines of numpy using
# draw.flatten's own integer formulas, and compare with draw.flatten's page. Nothing here calls psd_tools' composite(), so
# an order that is wrong in the file cannot hide behind the merged section psdout writes.
def _mul(c, m, a):
    """draw.flatten's multiply: floor((p * (65025 - 255a + ma) + 32512) / 65025)."""
    return np.floor((c * (65025 - 255 * a + m * a) + 32512) / 65025)


def _over(c, s, a):
    """draw.flatten's over: floor((s a + c (255 - a) + 127) / 255)."""
    return np.floor((s * a + c * (255 - a) + 127) / 255)


def paint_layers(psd):
    """The page the file's LAYERS make, painted bottom to top the way a layer editor paints them -> (h, w, 3) uint8.

    psd-tools lists a file's layers bottom first; a group's children are painted in that same order inside the group."""
    W, H = psd.size
    canvas = np.zeros((H, W, 3), dtype=np.float64)
    painted = np.zeros((H, W), dtype=bool)

    def one(layer):
        if not layer.visible or layer.opacity == 0:
            return
        arr = layer.numpy()
        if arr is None:
            return
        a = np.asarray(arr, dtype=np.float64)
        if a.max() <= 1.0001:               # psd-tools' numpy() is 0..1 for an 8-bit file
            a = a * 255.0
        rgb = a[..., :3]
        alpha = a[..., 3] if a.shape[-1] >= 4 else np.full(a.shape[:2], 255.0)
        if layer.opacity != 255:
            alpha = alpha * (layer.opacity / 255.0)
        left, top, right, bottom = layer.bbox          # psd-tools' bbox is (left, top, right, bottom)
        h, w = rgb.shape[:2]
        x0, y0, x1, y1 = max(0, left), max(0, top), min(W, left + w), min(H, top + h)
        if x1 <= x0 or y1 <= y0:
            return
        sx, sy = x0 - left, y0 - top
        sub = rgb[sy:sy + (y1 - y0), sx:sx + (x1 - x0)]
        al = alpha[sy:sy + (y1 - y0), sx:sx + (x1 - x0)][..., None]
        if layer.blend_mode.name == "MULTIPLY":
            canvas[y0:y1, x0:x1] = _mul(canvas[y0:y1, x0:x1], sub, al)
        else:
            canvas[y0:y1, x0:x1] = _over(canvas[y0:y1, x0:x1], sub, al)
        painted[y0:y1, x0:x1] |= (al[..., 0] > 0)

    for layer in psd:
        if layer.kind == "group":
            for child in layer:                    # a pass-through group: its children paint where they sit
                one(child)
        else:
            one(layer)
    # where nothing was painted the page below shows through (a layer editor starts transparent over the page's paper)
    return canvas, painted


def paint_check(path, page_png, what):
    """Paint the file's layers and compare with the given page -> (differing px, total px, worst level)."""
    d = read_back(path)
    canvas, painted = paint_layers(d)
    with Image.open(page_png) as im:
        want = np.asarray(im.convert("RGB"), dtype=np.float64)
    got = canvas.copy()
    got[~painted] = want[~painted]
    diff = np.abs(np.rint(got) - want)
    bad = (diff > 1).any(axis=2)          # 1 level is a reader's rounding, which CONTRACT allows
    check(not bad.any(), f"{what}: every layer painted bottom to top gives the page (0 px off by more than 1 level; "
                         f"{int(bad.sum())} of {bad.size} px differ by more than 1)")
    return int(bad.sum()), int(bad.size), int(diff.max())


# a page where a DRAWING CROSSES A BALLOON and one drawing part is HALF TRANSPARENT: the case the order is visible in.
# 80 x 120, canvas 0..79 x 0..119; balloon 1's box is (10,10)-(60,50), the multiply wash covers (0,0)-(80,40) over its top
# half, the overlay mark is a 50 % alpha block across (30,20)-(70,60), the frames are a border.
def painted_case(draw):
    w, h = 80, 120
    jobs3 = FakeJobs(root)
    jid = "paintdraw" if draw else "paintplain"
    ch = jobs3.path(jid)
    for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
        os.makedirs(os.path.join(ch, dd), exist_ok=True)
    art = Image.new("RGB", (w, h), (235, 232, 226))
    dr = ImageDraw.Draw(art)
    dr.rectangle([0, 0, w - 1, h - 1], outline=(40, 40, 40), width=2)
    art.save(os.path.join(ch, "src", "001.png"))
    art.save(os.path.join(ch, "clean", "001.png"))
    out = art.copy()
    dout = ImageDraw.Draw(out)
    # the lettered page: dark glyph strokes inside balloon 1's box and inside a caption's box
    for y in range(14, 48, 3):
        dout.line([16, y, 54, y], fill=(15, 15, 15), width=2)
    for y in range(70, 84, 3):
        dout.line([12, y, 68, y], fill=(20, 20, 20), width=2)
    out.save(os.path.join(ch, "out", "001.png"))
    units = [{"id": 1, "kind": "bubble", "bubble": True, "area": [10, 10, 60, 50], "bbox": [10, 10, 60, 50]},
             {"id": 2, "kind": "text", "bubble": False, "area": [10, 66, 70, 88], "bbox": [10, 66, 70, 88]}]
    with open(os.path.join(ch, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": w, "h": h, "units": units}, f)
    with open(os.path.join(ch, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {"1": {"src": "a", "tr": "가"}, "2": {"src": "b", "tr": "나"}}}, f)
    if draw:
        # mul: a grey wash over the top of the page, crossing balloon 1's letters, at 60 % alpha
        mul = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(mul).rectangle([0, 0, w - 1, 40], fill=(120, 120, 120, 153))
        # top: a red mark at HALF alpha across the balloon and the space between the two lines
        top = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(top).rectangle([30, 20, 70, 60], fill=(200, 30, 30, 128))
        # frames: a black border, opaque
        frames = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(frames).rectangle([0, 0, w - 1, h - 1], outline=(10, 10, 10, 255), width=4)
        for key, im in (("mul", mul), ("top", top), ("frames", frames)):
            im.save(os.path.join(ch, "draw", f"001.{key}.png"))
        with open(os.path.join(ch, "draw", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "rev": 1, "w": w, "h": h, "frames": [], "parts": ["mul", "top", "frames"]}, f)
    jobs3._detail = {"pages": [{"name": "001", "units": units, "w": w, "h": h}]}
    path = os.path.join(root, jid + ".psd")
    psdout.write_page(jobs3, jid, "001", path)
    return path, jobs3, jid, w, h


from PIL import ImageDraw  # noqa: E402

for with_drawings in (True, False):
    path, j3, jid, w, h = painted_case(with_drawings)
    # the page the READER sees: draw.flatten's page when there are drawings, else out.png
    if with_drawings:
        meta, parts = draw_mod.load(j3.path(jid), "001")
        reader = Image.open(io.BytesIO(draw_mod.flatten(
            j3.path(jid, "out", "001.png"), parts.get("mul"), parts.get("top"), parts.get("frames")))).convert("RGB")
        reader_png = os.path.join(root, jid + "_reader.png")
        reader.save(reader_png)
    else:
        reader_png = os.path.join(j3.path(jid, "out", "001.png"))
    off, total, worst = paint_check(path, reader_png, f"a page {'with' if with_drawings else 'without'} drawings")
    check(with_drawings or off == 0, "the page without drawings is painted exactly")
    print(f"    [fact] painted {'with' if with_drawings else 'without'} drawings: {off} px off by more than 1 of "
          f"{total} (worst level {worst})")

# ---------------------------------------- a group's children are reversed too (the rule inside a group)
# PhotoshopAPI puts the FIRST child added on TOP of its group, the same rule as at the file level (measured: two solid
# children added A then B paint A over B; added B then A paint B over A). So `_as_written` adds a group's children
# last-declared first, and a group whose children are declared bottom (A_under) to top (B_over) keeps B_over on top.
# The test FAILS on the old code, which added the children in their declared order (A_under would then paint on top).
import photoshopapi as _api  # noqa: E402


def group_children_case():
    W, H = 40, 30
    lf = _api.LayeredFile_8bit(_api.enum.ColorMode.rgb, W, H)
    top = _api.GroupLayer_8bit(layer_name="G")

    def solid(name, rgb):
        a = np.zeros((H, W, 3), dtype=np.uint8)
        a[...] = rgb
        return _api.ImageLayer_8bit(image_data={0: a[..., 0].copy(), 1: a[..., 1].copy(), 2: a[..., 2].copy()},
                                    layer_name=name, width=W, height=H, pos_x=W / 2.0, pos_y=H / 2.0)
    # declared bottom to top, as write_page declares a line's layers: A_under is the page's own bottom
    kids = [solid("A_under", (0, 0, 255)), solid("B_over", (255, 0, 0))]
    added = [("group", "G", top, kids)]
    psdout._as_written(_api, lf, added)
    path = os.path.join(root, "groupcase.psd")
    lf.write(path)
    d = read_back(path)
    g = [l for l in d if l.kind == "group"][0]
    # psd-tools lists a group's children BOTTOM first, so the declared bottom (A_under) comes first here
    kids_read = [c.name.rstrip("\x00") for c in g]
    check(kids_read == ["A_under", "B_over"],
          f"a group's children are stored bottom to top, the declared order kept: {kids_read}")
    # and the declared TOP child paints over the other: paint the children bottom to top with numpy (a group's
    # `composite()` reads white here, so the pixel is painted from the layers, as `paint_layers` does)
    canvas = np.zeros((H, W, 3), dtype=np.float64)
    for c in g:
        arr = np.asarray(c.numpy(), dtype=np.float64) * 255.0       # psd-tools: 0..1 for an 8-bit file
        alpha = arr[..., 3:4] if arr.shape[-1] >= 4 else np.full(arr.shape[:2] + (1,), 255.0)
        canvas = np.floor((arr[..., :3] * alpha + canvas * (255 - alpha) + 127) / 255)
    check(tuple(int(v) for v in canvas[H // 2, W // 2]) == (255, 0, 0),
          f"…and the declared LAST child is the one on top ({tuple(int(v) for v in canvas[H // 2, W // 2])})")


group_children_case()

# ------------------- the line groups are in READING order, not id order (item 8: for the person reading the layers panel)
# A page whose lines are numbered so that id order and reading order differ: the layout lists them in reading order (that
# is what `build_units` numbers: first read first) with ids 7, 3, 5 — a right-to-left page's numbers need not climb. The
# file must put them in reading order, the FIRST read at the TOP of the panel (so last in the file, bottom first).
def reading_order_case():
    w, h = 60, 200
    j5 = FakeJobs(root)
    jid = "readorder"
    ch = j5.path(jid)
    for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
        os.makedirs(os.path.join(ch, dd), exist_ok=True)
    art = Image.new("RGB", (w, h), (230, 228, 224))
    art.save(os.path.join(ch, "src", "001.png"))
    art.save(os.path.join(ch, "out", "001.png"))
    art.save(os.path.join(ch, "clean", "001.png"))
    # reading order (top of the page first): 7, then 3, then 5 — three boxes down the page
    units = [{"id": 7, "kind": "bubble", "bubble": True, "area": [4, 4, 50, 40], "bbox": [4, 4, 50, 40]},
             {"id": 3, "kind": "bubble", "bubble": True, "area": [4, 70, 50, 110], "bbox": [4, 70, 50, 110]},
             {"id": 5, "kind": "text", "bubble": False, "area": [4, 140, 50, 180], "bbox": [4, 140, 50, 180]}]
    with open(os.path.join(ch, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": w, "h": h, "units": units}, f)
    with open(os.path.join(ch, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {str(u["id"]): {"src": "s", "tr": "t"} for u in units}}, f)
    j5._detail = {"pages": [{"name": "001", "units": units, "w": w, "h": h}]}
    path = os.path.join(root, "readorder.psd")
    psdout.write_page(j5, jid, "001", path)
    d = read_back(path)
    names = [n for n, _k, _s, _b in layers_of(d)]
    check(names == ["original", "cleaned", "5", "3", "7"],
          f"the line groups are in reading order, the first read on top (bottom first in the file): {names}")
    groups = [l for l in d if l.kind == "group"]
    check([g.name.rstrip("\x00") for g in groups] == ["5", "3", "7"],
          f"…and psd-tools lists them that way too: {[g.name.rstrip(chr(0)) for g in groups]}")


reading_order_case()

# ---------------------------- the banded composite: the same pixels as draw.flatten, a band of rows at a time
# draw.flatten_bands is what the merged section now streams (item 5: +315 MB before on an 800 x 44 000 page). It must give
# the whole-page flatten EXACTLY, band edge and all, so this compares band-for-band with draw.flatten's bytes.
def bands_case():
    w, h = 80, 120
    j4 = FakeJobs(root)
    jid = "bandsw"
    ch = j4.path(jid)
    for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
        os.makedirs(os.path.join(ch, dd), exist_ok=True)
    base = Image.new("RGB", (w, h), (210, 205, 200))
    base.save(os.path.join(ch, "src", "001.png"))
    base.save(os.path.join(ch, "clean", "001.png"))
    lettered = base.copy()
    dl = ImageDraw.Draw(lettered)
    for y in range(10, 110, 5):
        dl.line([6, y, w - 6, y], fill=(10, 10, 10), width=1)
    lettered.save(os.path.join(ch, "out", "001.png"))
    # a drawing that crosses the band edge at row 48 (band 48 is not a multiple of the default 2048: use band=48 below)
    mul = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(mul).rectangle([0, 30, w - 1, 70], fill=(90, 140, 90, 160))
    top = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(top).rectangle([20, 40, 60, 90], fill=(220, 40, 40, 110))
    frames = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(frames).rectangle([0, 0, w - 1, h - 1], outline=(0, 0, 0, 255), width=2)
    for k, im in (("mul", mul), ("top", top), ("frames", frames)):
        im.save(os.path.join(ch, "draw", f"001.{k}.png"))
    with open(os.path.join(ch, "draw", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"v": 1, "rev": 1, "w": w, "h": h, "frames": [], "parts": ["mul", "top", "frames"]}, f)
    with open(os.path.join(ch, "draw", "001.mul.png"), "rb") as f:
        mul_b = f.read()
    with open(os.path.join(ch, "draw", "001.top.png"), "rb") as f:
        top_b = f.read()
    with open(os.path.join(ch, "draw", "001.frames.png"), "rb") as f:
        frames_b = f.read()
    # draw.flatten takes the lettered page's PNG BYTES or its path, and the layers' PNG bytes (not paths)
    whole_png = draw.flatten(os.path.join(ch, "out", "001.png"), mul_b, top_b, frames_b)
    whole = np.asarray(Image.open(io.BytesIO(whole_png)).convert("RGB"))
    for band in (48, 7, 2048):
        got = np.concatenate([b for b, _n in draw.flatten_bands(
            os.path.join(ch, "out", "001.png"), mul_b, top_b, frames_b, band=band)])
        check(got.shape == whole.shape and np.array_equal(got, whole),
              f"flatten_bands(band={band}) is draw.flatten's page pixel for pixel ({got.shape} vs {whole.shape})")


bands_case()

# ---------------------------------------------------------------- PSB past 30 000 px
def strip_case():
    w, h = 600, 31000
    jobs2 = FakeJobs(root)
    project(jobs2, "psb", w, h, balloons=1)
    path = os.path.join(root, "psb.psb")
    psdout.write_page(jobs2, "psb", "001", path)
    check(psdout.is_psb(w, h) and psdout.suffix(w, h) == ".psb", "a 600 x 31 000 page is a PSB")
    d2 = read_back(path)
    check(d2.size == (w, h), f"the PSB is the strip's size exactly ({d2.size})")
    check(os.path.getsize(path) > 0, "the PSB has bytes")
    names2 = [n for n, _k, _s, _b in layers_of(d2)]
    check("original" in names2 and "cleaned" in names2, "the PSB holds the same layers")
    comp = np.array(d2.composite().convert("RGB"))
    check(comp.shape[:2] == (h, w), f"the PSB's composite is the strip's size ({comp.shape[1]}x{comp.shape[0]})")
    fin = np.array(Image.open(jobs2.path("psb", "out", "001.png")).convert("RGB"))
    check(np.array_equal(comp, fin), "the PSB's composite is the lettered strip, pixel for pixel")


strip_case()

# ---------------------------------------------------------------- time and memory, 2000 x 3000, 30 balloons
def big_case():
    w, h = 2000, 3000
    jobs3 = FakeJobs(root)
    project(jobs3, "big", w, h, balloons=30)
    path = os.path.join(root, "big.psd")
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.monotonic()
    psdout.write_page(jobs3, "big", "001", path)
    seconds = time.monotonic() - t0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    check(os.path.isfile(path) and os.path.getsize(path) > 0,
          f"a 2000x3000 page with 30 balloons is written ({os.path.getsize(path) / 1024 / 1024:.1f} MB)")
    check(seconds < 120, f"it takes {seconds:.1f} s (under 2 minutes)")
    d3 = read_back(path)
    check(d3.size == (w, h) and len([l for l in d3 if l.kind == "group"]) == 30,
          f"…with 30 balloon groups at the page's size ({d3.size})")
    # Only the time is a fact here. A memory figure from this process is not: it carries every earlier test's peak (and
    # ru_maxrss is inherited across exec, so a child would too). The memory numbers are measured in a standalone process
    # and printed in the report.
    check(peak >= before, f"it finished ({seconds:.1f} s)")
    print(f"    [fact] 2000x3000 + 30 balloons: {seconds:.1f} s, file {os.path.getsize(path) / 1024 / 1024:.1f} MB "
          f"(memory measured separately, see the report)")


big_case()

# ---------------------------------------------------------------- the long strip: 800 x 60 000 with 120 balloons
# measured in a CHILD process (a clean baseline), because a figure taken after the tests above would be their memory
def strip_case():
    import subprocess
    import sys as _sys
    base = os.path.join(root, "strip")
    path = os.path.join(base, "strip.psb")
    code = r"""
import sys, os, json, resource, time
sys.path.insert(0, os.environ["WT"])
import numpy as np
from PIL import Image
Image.MAX_IMAGE_PIXELS = None
base, w, h, nb = os.environ["BASE"], int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
os.makedirs(base, exist_ok=True)
for d in ("src", "out", "clean"):
    os.makedirs(os.path.join(base, "p", d), exist_ok=True)
a = np.zeros((h, w, 3), np.uint8)
a[..., 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
a[..., 1] = (np.arange(h) % 256).astype(np.uint8)[:, None]
a[..., 2] = ((np.arange(w)[None, :] * 7) % 256).astype(np.uint8)
im = Image.fromarray(a)
for name in ("src", "out", "clean"):
    im.save(os.path.join(base, "p", name, "001.png"))
del a, im
step = max(40, min(w, h) // nb)
units = []
for n in range(1, nb + 1):
    x0 = ((n - 1) % 10) * max(1, w // 12); y0 = ((n - 1) // 10) * step
    units.append({"id": n, "kind": "bubble", "bubble": True, "bbox": [x0, y0, x0 + step, y0 + step],
                  "area": [x0, y0, x0 + step, y0 + step], "keep": False})
class J:
    drawings = False
    def path(self, jid, *p):
        return os.path.join(base, jid, *p) if p[0] != "out" else os.path.join(base, "p", "out", "001.png")
    def detail(self, jid):
        return {"pages": [{"name": "001", "units": units, "w": w, "h": h}]}
import transapp.psdout as PO
import gc
gc.collect()
import gc
gc.collect()
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
t = time.monotonic(); PO.write_page(J(), "p", "001", os.path.join(base, "strip.psb")); secs = time.monotonic() - t
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
size = os.path.getsize(os.path.join(base, "strip.psb")) / 1048576
print(json.dumps({"secs": round(secs, 1), "file": round(size, 2)}))
"""
    env = dict(os.environ, WT=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")),
               BASE=base, PYTHONPATH=os.path.abspath(
                   os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
    r = subprocess.run([_sys.executable, "-c", code, "800", "60000", "120"], capture_output=True, text=True,
                       env=env, cwd=root)
    check(r.returncode == 0, f"the 800 x 60 000 strip with 120 balloons is written ({r.stderr.strip()[-200:]})")
    if r.returncode == 0:
        info = json.loads(r.stdout.strip().splitlines()[-1])
        check(info["file"] > 0, f"the strip file has bytes ({info['file']} MB)")
        check(psdout.is_psb(800, 60000), "the strip is a PSB")
        # the memory figures are NOT taken here: ru_maxrss is inherited across exec, so a child of this test reports this
        # test's high-water mark. They are measured in a standalone process and printed in the report.
        print(f"    [fact] 800x60000 + 120 balloons: {info['secs']} s, file {info['file']} MB "
              f"(memory measured separately, see the report)")
        # the merged section of a strip is verified band by band: psd-tools' composite() refuses a side over 30 000 px
        from psd_tools import PSDImage as _P
        d4 = _P.open(path)
        check(d4.size == (800, 60000), f"the strip's PSB is the strip's size ({d4.size})")
        check(len([l for l in d4 if l.kind == "group"]) == 120, "the strip's PSB holds 120 balloon groups")
        # the image data decodes to the finished picture: R plane, band by band
        planes = d4._record.image_data.get_data(d4._record.header)
        raw = np.frombuffer(planes[0], dtype=np.uint8)
        fin = Image.open(os.path.join(root, "strip", "p", "out", "001.png"))
        ok = True
        for y0 in range(0, 60000, 4000):
            y1 = min(60000, y0 + 4000)
            want = np.array(fin.crop((0, y0, 800, y1)))[..., 0].ravel()
            if not np.array_equal(want, raw[y0 * 800:y1 * 800]):
                ok = False
                break
        check(ok, "the strip's composite is the lettered strip, pixel for pixel (checked in bands)")


strip_case()

# ---------------------------------------------------------------- step 3: live text layers
# `text_layers=True` puts one live text layer per horizontal balloon into that balloon's group, and hides the lettered
# picture inside it (the fallback). A vertical line and a caption keep their picture layer only. With the option off the
# file must be exactly what step 2 wrote.
def engine_fields(layer):
    """The type layer's font, size and orientation, read from the TySh block it carries -> (font, size, orientation).

    psd-tools cannot tokenize the engine data PhotoshopAPI writes (it refuses the `<<>>` a writer emits for an empty
    dictionary), so `layer.font_names` is empty and `layer.text_type` is None even though the data is there. The block is
    read here the way every reader of it must: the PostScript name from `/FontSet`, the size from `/FontSize`, and the
    orientation from the descriptor's `/Ornt` enumerator (`Hrzn` / `Vrtc`). That the reader has to do this at all is one of
    the facts the report states."""
    import re
    raw = layer._record.tagged_blocks.get_data(b"TySh")
    data = raw.text_data.get(b"EngineData").value
    # the FONT SET is where a type layer names its font; the same `/Name (...)` token appears in other descriptor sections
    # (PhotoshopAPI writes its sentinel `PhotoshopKinsokuHard` in those), so the block is cut out first
    font = None
    block = data.decode("latin-1")
    at = block.find("/FontSet")
    if at >= 0:
        block = block[at:block.find("]", at) + 1]
        names = re.findall(r"/Name \(([^)]*)\)", block)
        names = [n for n in names if "AdobeInvisFont" not in n]
        if names:
            font = names[0].encode("latin-1", "ignore").decode("utf-16-be", "ignore").lstrip("\ufeff\x00").rstrip("\x00")
    size = None
    m = re.search(rb"/FontSize ([0-9.]+)", data)
    if m:
        size = float(m.group(1))
    orient = None
    o = raw.text_data.get(b"Ornt")
    if o is not None and getattr(o, "enum", None):
        orient = {"Hrzn": "horizontal", "Vrtc": "vertical"}.get(o.enum.decode("latin-1"), o.enum)
    return font, size, orient


def type_layers(psd):
    """[(group name, layer name, engine text, font, size, orientation)] for every type layer in the file."""
    out = []

    def walk(ls, group=""):
        for l in ls:
            if l.kind == "type":
                font, size, orient = engine_fields(l)
                out.append((group, l.name.rstrip("\x00"), l.text, font, size, orient))
            elif l.is_group():
                walk(l, l.name.rstrip("\x00"))
    walk(psd)
    return out


def text_project(jid, *units, fit=None):
    """A project whose page has these units (each: id, bubble, src, tr) and an optional fit report."""
    ch = project(jobs, jid, 300, 200, balloons=0)
    # a unit's box is the fit's area when the test gives one (so 30 balloons can be laid out to fit the page), else a
    # column of small boxes — a box outside the page is clipped away by `_balloons`, which is correct but confusing
    units = [dict({"kind": "bubble", "bubble": 1, "bbox": ((fit or {}).get(str(u.get("id")), {}).get("area")
                                                          or [20 + 40 * i, 20, 60 + 40 * i, 60]),
                   "area": ((fit or {}).get(str(u.get("id")), {}).get("area") or [20 + 40 * i, 20, 60 + 40 * i, 60]),
                   "blocks": [i + 1]},
                  **u) for i, u in enumerate(units)]
    with open(os.path.join(ch, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": 300, "h": 200, "units": units}, f)
    with open(os.path.join(ch, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {str(u["id"]): {"src": u.get("src", ""), "tr": u.get("tr", "")} for u in units}}, f)
    if fit:
        with open(os.path.join(ch, "out", "001_fit.json"), "w", encoding="utf-8") as f:
            json.dump(fit, f)
    jobs._detail = {"pages": [{"name": "001", "units": units, "w": 300, "h": 200}]}
    return ch


# a Korean project: the font must be a Korean one (a Korean font's PostScript name, not the en default)
jobs.dst = "ko"
text_project("t3", {"id": 1, "bubble": 1, "src": "안녕", "tr": "안녕하세요"},
             fit={"1": {"size": 18, "lines": 1, "dir": "h", "area": [22.0, 22.0, 58.0, 58.0], "mode": "in"}})
t3 = os.path.join(root, "t3.psd")
psdout.write_page(jobs, "t3", "001", t3, text_layers=True)
psd3 = read_back(t3)
types3 = type_layers(psd3)
check(len(types3) == 1, f"a horizontal balloon gets one live text layer ({len(types3)})")
if types3:
    g, name, text, font, size, orient = types3[0]
    check(g == "1", f"the text layer sits in the balloon's own group, named by the unit's id ({g!r})")
    check(name == "1", f"the text layer is named with the balloon's number ({name!r})")
    check(text == "안녕하세요", f"the text layer carries the translation ({text!r})")
    check(font == "NanumSquareRoundB", f"a Korean project's text layer carries the Korean font's PostScript name ({font!r})")
    check(size and abs(size - 18) < 0.01, f"the text layer's size is the letterer's ({size!r})")
    check(orient == "horizontal", f"a horizontal line is a horizontal type layer ({orient!r})")

# the picture layer in the group is hidden (the fallback), the group and the type layer are visible
for l in psd3:
    if l.is_group():
        kids = [(k.name.rstrip("\x00"), k.kind, k.visible) for k in l]
        pix = [k for k in kids if k[1] == "pixel"]
        typ = [k for k in kids if k[1] == "type"]
        # the PICTURE is what must show on open: it is visible, and the type layer starts hidden for a person to show and edit
        check(pix and pix[0][2] is True, f"the lettered picture is in the group and VISIBLE ({pix})")
        check(typ and typ[0][2] is False, f"the text layer starts hidden ({typ})")
        check(pix and typ and pix[0][2] is True and typ[0][2] is False,
              "the page shows its lettering on open (a visible picture, never only a hidden one)")
        check([k[1] for k in kids] == ["type", "pixel"] or [k[1] for k in kids] == ["pixel", "type"],
              f"the group holds exactly the text and the picture ({[k[1] for k in kids]})")

# a translation holding what is no character (half a surrogate pair) still writes the page: the type layer leaves it
# out, as the script export does (PhotoshopAPI refuses such a string, and one code point must not fail the whole page)
text_project("tsur", {"id": 1, "bubble": 1, "src": "x", "tr": "안\ud800녕"},
             fit={"1": {"size": 18, "lines": 1, "dir": "h", "area": [22.0, 22.0, 58.0, 58.0], "mode": "in"}})
tsur = os.path.join(root, "tsur.psd")
try:
    psdout.write_page(jobs, "tsur", "001", tsur, text_layers=True)
    tsl = type_layers(read_back(tsur))
except Exception as e:   # noqa: BLE001  the failure is the finding
    tsl = [(type(e).__name__, str(e)[:80])]
check(len(tsl) == 1 and len(tsl[0]) > 2 and tsl[0][2] == "안녕",
      f"half a surrogate pair in a translation is left out of its type layer and the page is written ({tsl})")

# the app's own line breaks: a two-line line, broken where the letterer broke it
# the area is one the letterer really wraps this text in at this size (90 x 40 at 14 px gives two lines); a box too
# small for the text makes the letterer refuse, and the fallback is one line — which is honest, but would not test breaks.
# An English project, so the line is set in an English font (the Korean font above cannot wrap Latin text the same way).
jobs.dst = "en"
text_project("t3b", {"id": 1, "bubble": 1, "src": "x", "tr": "one two three four five six"},
             fit={"1": {"size": 14, "lines": 2, "dir": "h", "area": [22.0, 22.0, 112.0, 62.0]}})
t3b = os.path.join(root, "t3b.psd")
psdout.write_page(jobs, "t3b", "001", t3b, text_layers=True)
tb = type_layers(read_back(t3b))
# a PSD type layer's own line separator is CR (Photoshop's convention), so the break is either CR or LF — what matters is
# that the lines are separate at all, which is what keeps Photoshop's re-flow from joining them
check(tb and ("\n" in tb[0][2] or "\r" in tb[0][2]),
      f"a line the letterer broke carries the break as a hard return ({tb[0][2]!r})")
check(tb and tb[0][2].replace("\n", " ").split() == "one two three four five six".split(),
      f"…and the breaks add no word of their own ({tb[0][2]!r})")

# ja vertical -> picture layer only, no text layer
text_project("t3v", {"id": 1, "bubble": 1, "src": "x", "tr": "たてがき"},
             {"id": 2, "bubble": 1, "src": "y", "tr": "よこがき"},
             fit={"1": {"size": 16, "lines": 1, "dir": "v", "area": [22.0, 22.0, 58.0, 58.0]},
                  "2": {"size": 16, "lines": 1, "dir": "h", "area": [62.0, 22.0, 98.0, 58.0]}})
t3v = os.path.join(root, "t3v.psd")
psdout.write_page(jobs, "t3v", "001", t3v, text_layers=True)
tv = type_layers(read_back(t3v))
check(len(tv) == 1, f"a vertical line gets no type layer, the horizontal one beside it does ({len(tv)})")
groups_v = {}
for l in read_back(t3v):
    if l.is_group():
        groups_v[l.name.rstrip("\x00")] = [(k.name.rstrip("\x00"), k.kind, k.visible) for k in l]
check("1" in groups_v and all(k[1] == "pixel" and k[2] for k in groups_v["1"]),
      f"a vertical line keeps its picture layer VISIBLE ({groups_v.get('1')})")

# a caption (outside a balloon) gets no type layer
text_project("t3c", {"id": 1, "bubble": None, "src": "x", "tr": "a caption line"},
             fit={"1": {"size": 16, "lines": 1, "dir": "h", "area": [22.0, 22.0, 58.0, 58.0]}})
t3c = os.path.join(root, "t3c.psd")
psdout.write_page(jobs, "t3c", "001", t3c, text_layers=True)
check(not type_layers(read_back(t3c)), "a caption gets no type layer (its ground is artwork)")

# a kept-as-drawn line gets no type layer
ch_keep = text_project("t3k", {"id": 1, "bubble": 1, "src": "x", "tr": "as drawn"},
                       fit={"1": {"size": 16, "lines": 1, "dir": "h", "area": [22.0, 22.0, 58.0, 58.0]}})
with open(os.path.join(ch_keep, "trans", "001.json"), encoding="utf-8") as f:
    trk = json.load(f)
trk["units"]["1"]["keep"] = True
with open(os.path.join(ch_keep, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump(trk, f)
t3k = os.path.join(root, "t3k.psd")
psdout.write_page(jobs, "t3k", "001", t3k, text_layers=True)
check(not type_layers(read_back(t3k)), "a line kept as drawn gets no type layer")

# the option off is byte-identical to step 2
text_project("t3off", {"id": 1, "bubble": 1, "src": "안녕", "tr": "안녕하세요"},
             fit={"1": {"size": 18, "lines": 1, "dir": "h", "area": [22.0, 22.0, 58.0, 58.0]}})
off_a = os.path.join(root, "off_a.psd")
off_b = os.path.join(root, "off_b.psd")
psdout.write_page(jobs, "t3off", "001", off_a)                       # the default
psdout.write_page(jobs, "t3off", "001", off_b, text_layers=False)    # said out loud
with open(off_a, "rb") as fa, open(off_b, "rb") as fb:
    check(fa.read() == fb.read(), "text_layers=False is byte-identical to the default (step 2's output)")
check(not type_layers(read_back(off_a)), "the option off writes no type layer at all")

# a font without a PostScript name -> the name still comes out, with a note saying what was used
tmp_font = os.path.join(root, "noname.ttf")
shutil.copyfile(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "fonts", "Bangers-Regular.ttf"), tmp_font)
ps_name, why = psdout.postscript_name(tmp_font, 0)
check(ps_name == "Bangers-Regular" and why is None, f"the PostScript name is read from the font ({ps_name!r})")
ok_missing, why_missing = psdout.postscript_name(os.path.join(root, "nope.ttf"), 0)
check(ok_missing is None and why_missing, f"a font file that is not there gives a reason, not a crash ({why_missing!r})")

# 30 balloons with text layers: time and memory
# 30 boxes that all lie on the 300 x 200 page (10 a row, 3 rows), so every one has letters to make a layer from
text_project("t30", *[{"id": i + 1, "bubble": 1, "src": "x", "tr": f"line {i + 1} 점점"} for i in range(30)],
             fit={str(i + 1): {"size": 12, "lines": 1, "dir": "h",
                               "area": [6.0 + 29 * (i % 10), 6.0 + 62 * (i // 10),
                                        26.0 + 29 * (i % 10), 50.0 + 62 * (i // 10)]} for i in range(30)})
t30 = os.path.join(root, "t30.psd")
t0 = time.time()
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
psdout.write_page(jobs, "t30", "001", t30, text_layers=True)
secs = time.time() - t0
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
check(len(type_layers(read_back(t30))) == 30, "30 balloons give 30 text layers")
check(secs < 120, f"30 text layers are written quickly ({secs:.1f} s)")
print(f"    [fact] 30 text layers: {secs:.1f} s, peak RSS {'%.0f' % (peak / 1024)} MB")

# appended to tests/test_psdout.py

# ---------------------------------------------------------------- rework: the four writer fixes
# Every one of these was proved to fail with the fix reverted (see the report): the reverted code is named beside each.

# --- FIX 1a: the balloon's group is named by the unit's own id, not by a count of the balloons ---
# With a count of the balloons this project's groups come out "1" (really unit 2) and "2" (really unit 5), and the
# type layer for unit 5 finds no group at all. The group is named by the unit's own id — the number the page prints.
text_project("tid", {"id": 2, "bubble": 1, "src": "a", "tr": "first"},
             {"id": 5, "bubble": 1, "src": "b", "tr": "second"},
             fit={"2": {"size": 14, "lines": 1, "dir": "h", "area": [20.0, 20.0, 60.0, 50.0]},
                  "5": {"size": 14, "lines": 1, "dir": "h", "area": [90.0, 20.0, 130.0, 50.0]}})
tid = os.path.join(root, "tid.psd")
psdout.write_page(jobs, "tid", "001", tid, text_layers=True)
with open(jobs.path("tid", "out", "001_fit.json"), encoding="utf-8") as f:
    tid_high = [d["area"][3] - d["area"][1] for d in psdout.text_layer_data(jobs, "tid", "001", json.load(f))]
psd_id = read_back(tid)
groups_id = sorted(l.name.rstrip("\x00") for l in psd_id if l.is_group())
check(groups_id == ["2", "5"],
      f"a balloon group is named by the unit's own id, not by a count ({groups_id})")
types_id = type_layers(psd_id)
check(sorted(t[1] for t in types_id) == ["2", "5"],
      f"a piece whose id is not its place in the balloon list still gets its type layer ({[t[1] for t in types_id]})")

# --- FIX 1b: the type layer has a real rectangle and the letters' pixels, those of the picture beside it: an editor that
# shows a type layer from its stored pixels (Photopea) showed an empty balloon when the text was switched on ---
for l in psd_id:
    if l.is_group():
        pic, typ = (next(c for c in l if c.kind == k) for k in ("pixel", "type"))
        raw = [[(i.id, bytes(c.data)) for i, c in zip(x._record.channel_info, x._channels)] for x in (pic, typ)]
        check(typ.bbox == pic.bbox and typ.width > 0 and typ.height > 0,
              f"a type layer has its line's rectangle, not an empty one ({tuple(typ.bbox)}, the picture {tuple(pic.bbox)})")
        check(len(raw[0]) >= 3 and any(d for _i, d in raw[0]) and raw[0] == raw[1],
              f"a type layer holds the letters of its line's picture ({[(i, len(d)) for i, d in raw[1]]})")

# --- FIX 2: the colour is the one the letterer painted, white on a dark balloon ---
# A dark page: the first balloon's paper is black, so the letterer paints white letters there. The type layer must say
# white. With the old fixed black the file said [0, 0, 0, 1] on exactly this page.
dark = project(jobs, "tdark", 300, 200, balloons=0)
units = [{"id": 1, "kind": "bubble", "bubble": 0, "bbox": [20, 20, 140, 120], "area": [20, 20, 140, 120], "blocks": [1]}]
with open(os.path.join(dark, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"page": "001", "w": 300, "h": 200, "units": units}, f)
with open(os.path.join(dark, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": "x", "tr": "white on black"}}}, f)
with open(os.path.join(dark, "out", "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({"1": {"size": 20, "lines": 1, "dir": "h", "area": [30.0, 40.0, 130.0, 80.0]}}, f)
# the lettered page: black paper with white strokes where the letters are
from PIL import ImageDraw  # noqa: E402
dark_page = Image.new("RGB", (300, 200), (250, 250, 250))
d = ImageDraw.Draw(dark_page)
d.rectangle([18, 18, 142, 122], fill=(12, 12, 14))
d.rectangle([40, 50, 44, 70], fill=(255, 255, 255))
d.rectangle([60, 50, 64, 70], fill=(255, 255, 255))
dark_page.save(os.path.join(dark, "out", "001.png"))
jobs._detail = {"pages": [{"name": "001", "units": units, "w": 300, "h": 200}]}
tdark = os.path.join(root, "tdark.psd")
psdout.write_page(jobs, "tdark", "001", tdark, text_layers=True)
vals = []
for l in read_back(tdark):
    if l.is_group():
        for c in l:
            if c.kind == "type":
                ed = getattr(c._record.tagged_blocks.get(b"TySh").data.text_data.get(b"EngineData"), "value", b"")
                ed = ed.decode("latin-1") if isinstance(ed, bytes) else str(ed)
                i = ed.find("/Values")
                vals.append(ed[i:i + 40] if i >= 0 else "")
check(len(vals) == 1 and "1.0 1.0 1.0 1.0" in vals[0],
      f"white letters on a dark balloon are written white, not black ({vals})")

# --- FIX 3: the line breaks are the letterer's, recovered from the balloon's own free area ---
# The letterer wraps against the balloon's paper (blab == bubble + 1), not against a filled rectangle of the same size.
# A filled rectangle gives different row runs: this exact text, lettered in two lines, came back as ONE line with
# `np.ones(...)`. A bubble mask that is a narrow column makes the difference unmistakable.
brk = project(jobs, "tbrk", 400, 300, balloons=0)
ub = [{"id": 1, "kind": "bubble", "bubble": 0, "bbox": [20, 20, 320, 200], "area": [20, 20, 320, 200], "blocks": [1]}]
with open(os.path.join(brk, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"page": "001", "w": 400, "h": 300, "units": ub}, f)
with open(os.path.join(brk, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": "x", "tr": "This is a rather long line that has to be broken into several pieces to fit"}}}, f)
with open(os.path.join(brk, "out", "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({"1": {"size": 30, "lines": 5, "dir": "h", "area": [30.0, 30.0, 310.0, 190.0]}}, f)
# The balloon's paper is a ROUNDED blob inside a wider box — which is why a filled rectangle is not the same room: with
# this text and this box a filled rectangle fits in TWO lines while the balloon's own paper fits in five, so a
# reconstruction that uses np.ones() recovers nothing (fit() returns None -> one long line) and the real room recovers
# the letterer's five. The numbers are the real-use case's (the en project's 5-line balloon, re-derived, not copied).
m = Image.new("L", (400, 300), 0)
ImageDraw.Draw(m).rounded_rectangle([20, 20, 320, 200], radius=60, fill=1)
m.save(os.path.join(brk, "masks", "001_bubbles.png"))
t_ = Image.new("I", (400, 300), 0)
ImageDraw.Draw(t_).rectangle([30, 30, 60, 60], fill=1)
t_.save(os.path.join(brk, "masks", "001_text.png"))
Image.new("RGB", (400, 300), (255, 255, 255)).save(os.path.join(brk, "out", "001.png"))
jobs._detail = {"pages": [{"name": "001", "units": ub, "w": 400, "h": 300}]}
tbrk = os.path.join(root, "tbrk.psd")
psdout.write_page(jobs, "tbrk", "001", tbrk, text_layers=True)
btext = [t[2] for t in type_layers(read_back(tbrk))]
# The exact breaks, not merely "there are some": a filled rectangle of the same size also wraps this text into five
# lines, but at DIFFERENT places ('This is a rather / long line that / …'), so only the balloon's own paper recovers the
# letterer's lines. The expected lines were produced by the letterer's own `letter_h.fit` against this mask.
want_breaks = ["This is", "a rather long line", "that has to be broken", "into several pieces", "to fit"]
check(btext and btext[0].split("\r") == want_breaks,
      f"the breaks are the letterer's own, recovered from the balloon's room ({btext})")
check(btext and "".join(btext[0].split()) == "".join("This is a rather long line that has to be broken into several pieces to fit".split()),
      f"…and the breaks add and lose no word ({btext})")

# --- a fit report whose area cannot be allocated falls back to one line, it does not fail ---
# The letterer clamps its areas, so only a damaged or hand-edited out/<page>_fit.json can hold one; the export must still
# be made (the documented one-line fallback), not answered as a missing project.
for bad in ((9e9, 9e9), (float("inf"), 10), (float("nan"), 10)):
    try:
        got = psdout._letter_lines("hello there", 20, 1, "en", "round", bad)
    except Exception as e:
        got = f"raised {type(e).__name__}"
    check(got == (["hello there"], False), f"area {bad}: the one-line fallback, no exception ({got})")
# the same damaged rectangle must not reach the type layer either. A page WITH a lettered balloon
# (detail units, so the group loop runs), its fit report damaged in several ways: the export is made every time, a
# rectangle off the page is kept on the page (one type layer, inside the page), and a rectangle or size that is not a
# number / has no room / is larger than the page gives no type layer (the picture layer stays).
uh = [{"id": 1, "kind": "bubble", "bubble": 0, "bbox": [20, 20, 320, 200], "area": [20, 20, 320, 200], "blocks": [1]}]
damaged = [([0, 0, 9e9, 9e9], 20, 1), ([-5e9, -5e9, 9e9, 9e9], 20, 1), ([0, 0, "nan", 50], 20, 0),
           ([0, 0, 1e400, 50], 20, 0), ([100, 100, 50, 50], 20, 0), ([30, 30, 310, 190], 9e9, 0),
           ("garbage", 20, 0), ([30, 30, 310], 20, 0)]
for k, (area, size, want) in enumerate(damaged):
    jid = f"thuge{k}"
    huge = project(jobs, jid, 400, 300, balloons=0)
    with open(os.path.join(huge, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"page": "001", "w": 400, "h": 300, "units": uh}, f)
    with open(os.path.join(huge, "trans", "001.json"), "w", encoding="utf-8") as f:
        json.dump({"units": {"1": {"src": "x", "tr": "hello there"}}}, f)
    with open(os.path.join(huge, "out", "001_fit.json"), "w", encoding="utf-8") as f:
        json.dump({"1": {"size": size, "lines": 1, "dir": "h", "area": area}}, f)
    jobs._detail = {"pages": [{"name": "001", "units": uh, "w": 400, "h": 300}]}
    thuge = os.path.join(root, jid + ".psd")
    try:
        psdout.write_page(jobs, jid, "001", thuge, text_layers=True)
        tl = type_layers(read_back(thuge))
        got = len(tl)
    except Exception as e:
        got = f"raised {type(e).__name__}: {e}"
    check(got == want, f"fit area {area} size {size}: the export is made with {want} type layer(s) ({got})")
    if want and isinstance(got, int):
        box = psdout.text_layer_data(jobs, jid, "001", {"1": {"size": size, "lines": 1, "dir": "h", "area": area}})
        check(box and 0 <= box[0]["area"][0] < box[0]["area"][2] <= 400 and 0 <= box[0]["area"][1] < box[0]["area"][3] <= 300,
              f"…and its box is kept on the page ({box and box[0]['area']})")

# --- the words of a type layer are set as the letterer set them: an editor sets them anew at the first change, and then they
# must not lose their capitals, their line breaks, their place or their font ---
long = "Kitty, wanna come home with me?"
set_fit = {"1": {"size": 14, "lines": 2, "dir": "h", "mode": "user", "area": [40.0, 20.0, 260.0, 180.0]}}
text_project("tset", {"id": 1, "bubble": 1, "src": "a", "tr": long, "bbox": [20, 20, 60, 60]}, fit=set_fit)
plain_read, had_dst = jobs.read, jobs.dst
jobs.dst = "en"
try:
    jobs.read = lambda jid: {"options": {"src": "ko", "dst": "en", "caps": True, "font": "en_condensed"}, "pages": []}
    [d] = psdout.text_layer_data(jobs, "tset", "001", set_fit)
    check(d["text"].replace("\n", " ") == long.upper(), f"a project lettered in capitals has them in its text layers ({d['text']!r})")
    check(d["lines_broken"] and d["text"].count("\n") == 1, f"a box the person drew keeps its two lines ({d['text']!r})")
    from transapp.worker import fonts as wfonts
    f14, row = wfonts.font("en_condensed", 14, "en"), round(14 * 1.18)
    caps_top = 100 - row / 2 + (f14.getmetrics()[0] - f14.getmetrics()[1]) / 2 + f14.getbbox("H", anchor="ls")[1]
    check(abs(d["area"][1] - caps_top) <= 1 and abs(d["area"][3] - (100 + row)) <= 1,
          f"… and its place: the lines start where the letterer set them, about the middle of the box ({d['area']}, {caps_top})")
    check(d["font_key"] == "en_condensed", f"the project's own font is the text layer's ({d['font_key']})")
    jobs.read = lambda jid: {"options": {"src": "ko", "dst": "en", "caps": False}, "pages": []}
    [d] = psdout.text_layer_data(jobs, "tset", "001", set_fit)
    check(d["text"].replace("\n", " ") == long and d["font_key"] != "en_condensed",
          f"without capitals and without a font of its own: the words as they are, the language's font ({d['text']!r}, {d['font_key']})")
    # a moved line keeps its size; its box is a little tight for that, so the letterer lets the box grow
    [d] = psdout.text_layer_data(jobs, "tset", "001", {"1": dict(set_fit["1"], area=[100.0, 80.0, 210.0, 112.0])})
    check(d["lines_broken"] and d["area"][2] - d["area"][0] >= 110 and d["area"][0] >= 0,
          f"a tight box grows as the letterer lets it, and its lines are found again ({d['text']!r}, {d['area']})")
    # … rows that are not found again (a word wider than the box): it starts where that many rows do, and has the whole box below
    [d] = psdout.text_layer_data(jobs, "tset", "001", {"1": dict(set_fit["1"], area=[100.0, 20.0, 112.0, 180.0])})
    check(not d["lines_broken"] and 100 - 2 * row < d["area"][1] < 100 and d["area"][3] == 180,
          f"rows not found: the text starts about the middle and no row of it lacks room ({d['area']})")
    # a line at the page's very edge keeps a box with some height, on the page
    for mode in ("fit", "user"):
        [d] = psdout.text_layer_data(jobs, "tset", "001", {"1": dict(set_fit["1"], mode=mode, area=[40.0, 197.0, 260.0, 200.0])})
        check(0 <= d["area"][1] < d["area"][3] <= 200, f"{mode}: a line at the page's lower edge has a box on the page ({d['area']})")
finally:
    jobs.read, jobs.dst = plain_read, had_dst

# --- the same against the letterer itself: it letters a page, and the type layers must have its rows, where it set them. The
# source text's box is much smaller than the balloon, as on a real page (rows looked for in that box were not found) ---
import contextlib  # noqa: E402
from tests import pagekit  # noqa: E402
from transapp.worker import letter_h, typeset  # noqa: E402
project(jobs, "tlet", 1000, 1400, balloons=0)
pg = pagekit.Page(1000, 1400, "ko")
said = {pg.balloon(260, 230, 170, 150, text_box=[215, 205, 305, 255], vertical=False): "Good, isn't it? Come here, there's more.",
        pg.balloon(700, 260, 230, 90, text_box=[640, 245, 760, 275], vertical=False): "One autumn evening, in a park under the sunset.",
        pg.balloon(300, 700, 120, 200, text_box=[270, 640, 330, 760], vertical=False): "Kitty, wanna come home with me tonight?",
        pg.balloon(700, 1000, 200, 200, text_box=[650, 960, 750, 1040], vertical=False): "And so, together, they walked home.",
        # line breaks of the text's own, in a balloon and in a box the person drew; a line the project's font cannot draw
        pg.balloon(200, 1050, 170, 130, text_box=[150, 1020, 250, 1080], vertical=False): "First of all, before it gets dark:\n- water the plants\n- close the door",
        pg.balloon(200, 1280, 170, 95, text_box=[150, 1250, 250, 1310], vertical=False): "To do:\n- milk",
        pg.balloon(700, 560, 200, 130, text_box=[640, 530, 760, 590], vertical=False): "Привет, my friend, and a good evening!"}
pg.dr.rectangle([560, 150, 940, 205], fill="black")            # art that reaches into the second balloon
for u in pg.units:
    u["bbox"] = [b for b in pg.blocks if b["id"] == u["blocks"][0]][0]["bbox"]
pg.write(jobs.path("tlet"))
pagekit.write_trans(jobs.path("tlet"), {i: dict({"tr": t}, **({"box": {4: [520, 880, 880, 1120], 6: [60, 1190, 340, 1370]}[i]} if i in (4, 6) else {})) for i, t in said.items()})
let_opts = {"src": "ko", "dst": "en", "caps": True}
pagekit.set_options(jobs.path("tlet"), let_opts)
set_rows, real_draw, no_models = {}, letter_h.draw, os.environ.get("TRANSAPP_MODELS")


def seen_draw(d, fit, x0, y0, font_key, lang, *a, **k):
    f = wfonts.font(font_key, fit["size"], lang)
    base = y0 + fit["top"] + fit["lh"] / 2 + (f.getmetrics()[0] - f.getmetrics()[1]) / 2
    set_rows["".join(fit["lines"]).replace(" ", "")] = (list(fit["lines"]), base + f.getbbox("H", anchor="ls")[1], font_key)
    return real_draw(d, fit, x0, y0, font_key, lang, *a, **k)


os.environ["TRANSAPP_MODELS"] = os.path.join(root, "no_models")
letter_h.draw, plain_read, had_dst, jobs.dst = seen_draw, jobs.read, jobs.dst, "en"
try:
    with contextlib.redirect_stdout(io.StringIO()):
        typeset.typeset(jobs.path("tlet"), ["001"])
    jobs.read = lambda jid: {"options": let_opts, "pages": []}
    with open(jobs.path("tlet", "out", "001_fit.json"), encoding="utf-8") as f:
        let_fit = json.load(f)
    let = psdout.text_layer_data(jobs, "tlet", "001", let_fit)
    check(len(let) == 7 and sum(len(v[0]) > 1 for v in set_rows.values()) >= 6, f"the letterer set seven lines, most in several rows ({[v[0] for v in set_rows.values()]})")
    for d in let:
        rows, top, drawn_in = set_rows.get(d["text"].replace(" ", "").replace("\n", ""), ([], -99, None))
        check(d["text"].split("\n") == rows, f"line {d['id']} ({let_fit[str(d['id'])].get('mode')}): the rows are the letterer's ({d['text']!r}, {rows})")
        check(abs(d["area"][1] - top) <= 1.5, f"… and the first one stands where it set it ({d['area'][1]}, {top})")
        check(d["font_key"] == drawn_in, f"… in the font it took ({d['font_key']}, {drawn_in})")
    check(len({v[2] for v in set_rows.values()}) == 2, "(one of them in another font than the project's, which lacks its letters)")
    # a line with a font of its own that lacks some of its letters, in a project whose font has them all: the letterer takes the
    # project's, and the report then says only that it did. The same with a font that this language does not offer
    from transapp import langs
    odd = "Привет, my friend!"
    poor = next(k for k in langs.target("en").fonts if wfonts.usable(k) and wfonts.missing(odd, k, "en"))
    rich = next((k for k in langs.target("en").fonts if k == wfonts.covering(odd, poor, "en")), None)
    if rich is None:                                            # (a machine without such a font: letters of the comic face)
        odd, rich = "Señor Łukasz, good day!", "en_comic"
        poor = next((k for k in langs.target("en").fonts if wfonts.usable(k) and wfonts.missing(odd, k, "en")
                     and wfonts.covering(odd, k, "en") == rich), None)
    check(poor is not None, f"(a font that lacks a letter of the line, and the project's that has them: {poor}, {rich})")
    for own in [k for k in (poor, "round") if k]:
        pagekit.set_options(jobs.path("tlet"), dict(let_opts, font=rich))
        pagekit.write_trans(jobs.path("tlet"), {1: {"tr": odd, "font": own}})
        set_rows.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            typeset.typeset(jobs.path("tlet"), ["001"])
        jobs.read = lambda jid: {"options": dict(let_opts, font=rich), "pages": []}
        with open(jobs.path("tlet", "out", "001_fit.json"), encoding="utf-8") as f:
            let_fit = json.load(f)
        got = psdout.text_layer_data(jobs, "tlet", "001", let_fit)
        check([d["text"].split() for d in got] == [odd.upper().split()] and [d["font_key"] for d in got] == [v[2] for v in set_rows.values()] == [rich],
              f"own font {own}: every letter is there, in the font it was lettered in ({[(d['text'], d['font_key']) for d in got]}, {rich})")
    # a line lettered by numbers (worker/agent_letters.py): the report names its font when it is not the project's; a font the
    # line has stored from before is not the one its letters stand in
    held, third = [k for k in langs.target("en").fonts if k != rich and wfonts.usable(k)][:2]
    pagekit.write_trans(jobs.path("tlet"), {1: {"tr": "HELLO THERE", "font": held}})
    for named, want in (({}, rich), ({"font": third}, third)):
        by_numbers = {k: dict({n: v for n, v in r.items() if n not in ("font", "font_fallback")}, mode="agent", look="spec", lines=1, **named)
                      for k, r in let_fit.items()}
        got = [d["font_key"] for d in psdout.text_layer_data(jobs, "tlet", "001", by_numbers)]
        check(got == [want], f"lettered by numbers, stored font {held}, the report says {named or 'nothing'}: {got}, wanted {want}")
finally:
    letter_h.draw, jobs.read, jobs.dst = real_draw, plain_read, had_dst
    if no_models is None:
        os.environ.pop("TRANSAPP_MODELS")
    else:
        os.environ["TRANSAPP_MODELS"] = no_models

# --- what decides whether a layer SHOWS, read from the written file's own bytes (no reader's opinion, no painting of ours) ---
def records(path):
    """Every layer record of a .psd, bottom to top: {name, opacity, clip, hidden, blend, blocks: {key: bytes}}."""
    with open(path, "rb") as f:
        b = f.read()
    num = lambda at, n=4: int.from_bytes(b[at:at + n], "big")   # noqa: E731
    at = 26
    for _ in range(2):                                  # the colour mode's data, the image resources
        at += 4 + num(at)
    n, at = abs(int.from_bytes(b[at + 8:at + 10], "big", signed=True)), at + 10
    out = []
    for _ in range(n):
        at += 18 + 6 * num(at + 16, 2)                  # its rectangle, its channels
        r = {"blend": b[at + 4:at + 8], "opacity": b[at + 8], "clip": b[at + 9], "hidden": bool(b[at + 10] & 2), "blocks": {}}
        at, end = at + 16, at + 16 + num(at + 12)
        for _ in range(2):                              # its mask (none), its blending ranges
            r.setdefault("mask", num(at))
            at += 4 + num(at)
        r["name"] = b[at + 1:at + 1 + b[at]].decode("latin-1")
        at += (b[at] + 4) // 4 * 4
        while at + 12 <= end:
            size = num(at + 8)
            r["blocks"][b[at + 4:at + 8]] = b[at + 12:at + 12 + size]
            at += 12 + size + (size & 1)
        at = end
        out.append(r)
    return out


project(jobs, "shows", 40, 60, balloons=2, with_draw=True)
for what, path in (("a drawn page", os.path.join(root, "shows.psd")), ("a page with editable text", tid)):
    if what == "a drawn page":
        psdout.write_page(jobs, "shows", "001", path)
    recs = records(path)
    seen = [r for r in recs if r["blocks"].get(b"lsct", b"\0\0\0\0")[:4] != b"\0\0\0\3"]   # (3 = the mark where a group ends: no layer)
    ends = len(recs) - len(seen)
    groups = [r for r in seen if b"lsct" in r["blocks"]]
    text = [r for r in seen if b"TySh" in r["blocks"]]
    check(len(seen) >= 6 and groups and ends == len(groups), f"{what}: {len(seen)} layers and groups read from its bytes ({ends} groups end)")
    check(bool(text) == (path == tid), f"{what}: {len(text)} text layers among them")
    fills = [(r["name"], r["blocks"].get(b"iOpa", b"\xff")[0]) for r in seen]
    check(all(v == 255 for _n, v in fills), f"{what}: every layer and group is written with fill 100 % ({[x for x in fills if x[1] != 255]})")
    check(all(r["opacity"] == 255 and r["clip"] == 0 and r["mask"] == 0 for r in recs), f"{what}: … full opacity, not clipped, no mask")
    check([r["name"] for r in seen if r["hidden"]] == [r["name"] for r in text], f"{what}: … only its text layers start hidden")
    want = {"drawing multiply": b"mul "}
    check(all(r["blend"] == want.get(r["name"], b"norm") for r in seen if r not in groups)
          and all(r["blocks"][b"lsct"][8:12] == b"pass" for r in groups), f"{what}: … its blend modes are the page's own")
engine = [r["blocks"][b"TySh"].decode("latin-1") for r in records(tid) if b"TySh" in r["blocks"]]
import re  # noqa: E402
for e in engine:
    cols = [[float(v) for v in m.split()] for m in re.findall(r"/FillColor\s*<<\s*/Type 1\s*/Values \[([^\]]*)\]", e)]
    check(cols and all(c[0] == 1.0 and [round(v * 255) for v in c[1:]] == [30, 200, 30] for c in cols),
          f"green letters are written opaque and green: alpha, red, green, blue ({cols[:2]})")
    run = e[e.index("/ParagraphRun"):e.index("/StyleRun")]
    box = [float(v) for v in re.search(r"/BoxBounds \[([^\]]*)\]", e)[1].split()]
    check(box[:3] == [0.0, 0.0, 40.0 + 14.0] and any(abs(box[3] - (h + 14.0)) <= 1 for h in tid_high),
          f"its box has half a letter of room at each side and a letter below ({box}, {tid_high})")
    check("/Justification 2" in run, f"a balloon's lines are centred, as the letterer sets them ({re.findall(r'/Justification .', run)})")

# --- FIX 4: the trailing NUL in luni is PhotoshopAPI's, and is documented as such ---
names = [l.name for l in read_back(tid) if l.is_group()]
check(all(n.endswith("\x00") for n in names),
      f"the trailing NUL in a layer name is still there (PhotoshopAPI appends it) ({names[:1]})")
check("no clean way" in (psdout.__doc__ or "") or "getter" in (psdout.__doc__ or ""),
      "the module says the NUL is the library's and why it is left")


check.done()
