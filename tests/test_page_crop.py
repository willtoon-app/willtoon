# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/page_crop.py: the query's checks, the rectangle kept on the picture, the scale (down to `max`, up at most
2 ×), the header's numbers, RGBA kept, a large JPEG decoded reduced, and the picture gate's place given back. Made-up
pictures only. Usage: python tests/test_page_crop.py   (prints n/n passed; exit code 1 on a failure)"""
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check  # noqa: E402
from transapp import page_crop, picture_gate  # noqa: E402

check = Check()
tmp = tempfile.mkdtemp(prefix="page_crop_", dir=os.environ.get("TMPDIR"))


def refused(fn, needle):
    try:
        fn()
    except ValueError as e:
        return needle in str(e)
    return False


# ---- the query
check(page_crop.parse("1,2,30,40", None) == ((1.0, 2.0, 30.0, 40.0), 512) and page_crop.parse("1.5,2,30,40", "64")[1] == 64,
      "parse: four numbers; max 512 when left out")
for bad in ("1,2,3", "a,b,c,d", "10,2,5,40", "1,20,30,4", "nan,1,2,3", "1,2,3,4,5", "", "1e9,0,2e9,5"):
    check(refused(lambda b=bad: page_crop.parse(b, None), "crop:"), f"parse refuses crop={bad!r}")
for bad in ("15", "2049", "x", "1.5"):
    check(refused(lambda b=bad: page_crop.parse("0,0,10,10", b), "max:"), f"parse refuses max={bad!r}")

# ---- a PNG: the part, the scale, the header, the pixels
png = os.path.join(tmp, "p.png")
im = Image.new("RGB", (800, 1100), "white")
im.paste((255, 0, 0), (200, 200, 300, 250))
im.save(png)
data, said = page_crop.crop_png(png, "100,150,500,350", "200")
part = Image.open(io.BytesIO(data))
check(said == "100,150,500,350,0.5" and part.size == (200, 100) and part.mode == "RGB", f"PNG: 400 x 200 px to max 200: half size ({said}, {part.size})")
check(part.getpixel((75, 37))[0] > 200 and part.getpixel((75, 37))[1] < 60 and part.getpixel((10, 10)) == (255, 255, 255),
      "… the red square lands where the scale puts it")
data, said = page_crop.crop_png(png, "-50,-40,100.4,99.2", "512")
check(said == "0,0,101,100,2" and Image.open(io.BytesIO(data)).size == (202, 200), f"a rectangle past the edge: cut, rounded outwards, enlarged 2 × at most ({said})")
check(refused(lambda: page_crop.crop_png(png, "900,10,1000,20"), "not on the picture"), "a rectangle off the picture: refused")

# ---- RGBA kept; a JPEG decoded reduced
rgba = os.path.join(tmp, "a.png")
Image.new("RGBA", (100, 100), (0, 0, 255, 128)).save(rgba)
part = Image.open(io.BytesIO(page_crop.crop_png(rgba, "0,0,50,50", "50")[0]))
check(part.mode == "RGBA" and part.getpixel((10, 10))[3] == 128, "an RGBA picture keeps its alpha")
jpg = os.path.join(tmp, "j.jpg")
big = Image.new("RGB", (4000, 3000), "white")
big.paste((0, 0, 0), (2000, 1500, 2400, 1800))
big.save(jpg, quality=90)
data, said = page_crop.crop_png(jpg, "0,0,4000,3000", "400")
part = Image.open(io.BytesIO(data))
check(said == "0,0,4000,3000,0.1" and part.size == (400, 300) and sum(part.getpixel((220, 165))) < 60,
      f"a large JPEG: decoded reduced, the part where it belongs ({said}, {part.size})")

# ---- the gate's place is given back, also after a refusal
check(picture_gate.GATE.state() == (0, 0), f"the gate holds no place afterwards, also after the refusal ({picture_gate.GATE.state()})")
with picture_gate.held(1):
    try:
        page_crop.crop_png(png, "0,0,10,10", wait=0.2)
        busy = False
    except picture_gate.Busy:
        busy = True
check(busy, "while the gate's one place is held, a crop answers Busy after its wait")
check(page_crop.crop_png(png, "0,0,10,10")[1].startswith("0,0,10,10"), "… and works again once it is free")
check.done()
