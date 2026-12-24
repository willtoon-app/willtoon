# SPDX-License-Identifier: AGPL-3.0-only
"""page_crop: a part of a page picture, scaled down, as PNG — what the review pictures of the agent's lettering are made
of (mcp/review_core.mjs): `GET /api/projects/{id}/file/{kind}/{name}?crop=x0,y0,x1,y1&max=N`.

The rectangle is in the picture's own pixels and is kept on the picture (cut at its edges; at least 1 px each way); the
part is scaled so that its longer side is at most `max` (16 … 2048; 512 when left out), and never enlarged past 2 ×.
The answer says what it is in the header X-Willtoon-Crop: "x0,y0,x1,y1,scale" (the rectangle used, the scale applied),
so the caller places marks exactly. The page is decoded holding a place at the server's picture gate (picture_gate),
as every whole-picture step in the server process does; a JPEG is decoded already reduced where that is enough.
"""
import io

from . import pageformats, picture_gate

MAX_SIDE = (16, 2048)
DEFAULT_SIDE = 512
MAX_ENLARGE = 2.0
HEADER = "X-Willtoon-Crop"


def parse(crop, max_side):
    """The query's `crop` ("x0,y0,x1,y1", numbers) and `max` -> ((x0, y0, x1, y1) floats, max side int).
    ValueError with a sentence when either is malformed."""
    try:
        r = [float(v) for v in str(crop).split(",")]
    except ValueError:
        raise ValueError("crop: four numbers x0,y0,x1,y1 in the picture's pixels") from None
    if len(r) != 4 or not all(v == v and abs(v) < 1e7 for v in r) or not (r[0] < r[2] and r[1] < r[3]):
        raise ValueError("crop: four numbers x0,y0,x1,y1 in the picture's pixels (x0 < x1, y0 < y1)")
    if max_side in (None, ""):
        side = DEFAULT_SIDE
    else:
        try:
            side = int(str(max_side))
        except ValueError:
            raise ValueError("max: a whole number of pixels from %d to %d" % MAX_SIDE) from None
        if not MAX_SIDE[0] <= side <= MAX_SIDE[1]:
            raise ValueError("max: a whole number of pixels from %d to %d" % MAX_SIDE)
    return tuple(r), side


def crop_png(path, crop, max_side=None, wait=picture_gate.WAIT):
    """-> (PNG bytes, the header value "x0,y0,x1,y1,scale"). ValueError for a malformed query or a rectangle off the
    picture; picture_gate.Busy when no place frees up within `wait` seconds."""
    rect, side = parse(crop, max_side)
    with picture_gate.held(wait):
        try:
            with pageformats.open_page(path) as im:
                W, H = im.size
                x0, y0 = max(0, int(rect[0])), max(0, int(rect[1]))
                x1, y1 = min(W, int(-(-rect[2] // 1))), min(H, int(-(-rect[3] // 1)))
                if x1 - x0 < 1 or y1 - y0 < 1:
                    raise ValueError("crop: the rectangle is not on the picture (%d x %d px)" % (W, H))
                scale = min(MAX_ENLARGE, side / float(max(x1 - x0, y1 - y0)))
                if im.format == "JPEG" and scale < 0.5:
                    k = 1
                    while k < 8 and scale * k * 2 <= 1:
                        k *= 2
                    im.draft("RGB", (max(1, W // k), max(1, H // k)))   # decoded at 1/k of its size
                    f = im.size[0] / float(W)
                    part = im.convert("RGB").crop((int(x0 * f), int(y0 * f), max(int(x0 * f) + 1, int(x1 * f)),
                                                   max(int(y0 * f) + 1, int(y1 * f))))
                else:
                    part = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").crop((x0, y0, x1, y1))
                out_w = max(1, int(round((x1 - x0) * scale)))
                out_h = max(1, int(round((y1 - y0) * scale)))
                from PIL import Image
                if part.size != (out_w, out_h):
                    part = part.resize((out_w, out_h), Image.LANCZOS if scale < 1 else Image.BICUBIC)
                buf = io.BytesIO()
                part.save(buf, "PNG")
                part.close()
        finally:
            picture_gate.give_back()
    return buf.getvalue(), "%d,%d,%d,%d,%.6g" % (x0, y0, x1, y1, scale)
