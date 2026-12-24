# SPDX-License-Identifier: AGPL-3.0-only
"""strips.py (scroll strips cut into page-like pieces) and the project option `strip` in jobs.py. Made-up strips: noise
panels with plain gaps, cut into slices at arbitrary rows. No model, no GPU. Usage: <python> tests/test_strips.py"""
import io
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, tmp_root, wait_for  # noqa: E402
from transapp import strips  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("strips_")
rng = np.random.default_rng(7)
W = 600


def make_strip(parts, width=W):
    """parts = [("panel", h) | ("gap", h, grey)] -> (H x W x 3 uint8, [(y0, y1)] of the gaps)."""
    rows, gaps, y = [], [], 0
    for p in parts:
        if p[0] == "panel":
            a = rng.integers(0, 256, (p[1], width, 3), dtype=np.uint8)
            a[:, :6] = 0
            a[:, -6:] = 0
        else:
            a = np.full((p[1], width, 3), p[2], np.uint8)
            gaps.append((y, y + p[1]))
        rows.append(a)
        y += p[1]
    return np.concatenate(rows), gaps


def write_slices(arr, folder, cuts, ext=".png", start=1):
    os.makedirs(folder)
    edges = [0] + list(cuts) + [arr.shape[0]]
    for i in range(len(edges) - 1):
        im = Image.fromarray(arr[edges[i]:edges[i + 1]])
        name = f"{start + i}{ext}"   # 1.png … 10.png: natural order, not text order
        im.save(os.path.join(folder, name), **({"quality": 95} if ext == ".jpg" else {}))
    return len(edges) - 1


def read_pieces(folder):
    names = sorted(os.listdir(folder))
    return names, [np.asarray(Image.open(os.path.join(folder, n)).convert("RGB")) for n in names]


def cut_rows(pieces):
    out, y = [], 0
    for p in pieces[:-1]:
        y += p.shape[0]
        out.append(y)
    return out


# ---- is_strip
check(strips.is_strip([(800, 3000)] * 3, 3.0) and not strips.is_strip([(800, 1100)] * 3, 3.0), "is_strip: tall pictures only")
check(not strips.is_strip([(800, 9000)], 0.0) and not strips.is_strip([], 3.0), "is_strip: ratio 0 = never; no pictures = no")
check(strips.is_strip([(800, 1100), (800, 4000), (800, 5000)], 3.0), "is_strip: the median picture decides")
check(strips.is_strip([(798, 331)] * 19 + [(798, 314)], 3.0), "is_strip: a strip saved as 20 flat slices of one width")
check(strips.is_strip([(690, 1600)] * 8 + [(690, 900)], 3.0), "is_strip: tall phone-screen slices of one width")
check(not strips.is_strip([(1600, 1130)] * 4, 3.0) and not strips.is_strip([(800, 1200), (805, 1210), (800, 1195)], 3.0),
      "is_strip: two-page spreads and printed pages of one width are pages")
check(not strips.is_strip([(798, 331)] * 2, 3.0) and not strips.is_strip([(798, 331), (640, 300), (900, 400)], 3.0)
      and not strips.is_strip([(798, 331)] * 20, 0.0), "is_strip: two pictures, mixed widths or a source without strips: no")

# ---- a strip of panels and gaps, sliced at arbitrary rows (through panels): pieces end in the gaps, nothing is lost
parts = []
for h in (500, 760, 420, 880, 640, 300, 720, 560, 810, 450, 690, 380):
    parts += [("panel", h), ("gap", int(rng.integers(30, 120)), 255)]
strip, gaps = make_strip(parts)
H = strip.shape[0]
src, keep = os.path.join(root, "a", "src"), os.path.join(root, "a", "src_orig")
n_in = write_slices(strip, src, list(range(1000, H, 1000)))
info = strips.recut(src, keep)
names, pieces = read_pieces(src)
check(info["from"] == n_in and info["pieces"] == len(pieces) and info["width"] == W and info["height"] == H and info["forced"] == 0,
      f"recut reports pictures, pieces, width, height, no forced cut ({info})")
check(names == [f"{i:03d}.png" for i in range(1, len(pieces) + 1)], "pieces are numbered 001.png … (png in, png out)")
check(np.array_equal(np.concatenate(pieces), strip), "the pieces under each other are the strip again, pixel for pixel")
rows = cut_rows(pieces)
check(all(any(g0 < y < g1 for g0, g1 in gaps) for y in rows), f"every cut row lies inside a gap ({rows})")
check(all(p.shape[0] <= strips.MAX_RATIO * W for p in pieces), "no piece taller than 2.2 x the width")
check(all(p.shape[0] >= strips.MIN_RATIO * W for p in pieces[:-1]), "no piece (but the last) shorter than 0.9 x the width")
check(sorted(os.listdir(keep), key=lambda s: int(s.split(".")[0])) == [f"{i}.png" for i in range(1, n_in + 1)],
      "the pictures as they came are kept in src_orig")
check(len(pieces) < n_in + 4 and len(pieces) >= H // int(strips.MAX_RATIO * W), f"a sensible number of pieces ({len(pieces)} from {H} px)")

# ---- slices of every page kind the app takes (here PNG, GIF, BMP and AVIF) are all cut: none is left beside the pieces
# under a piece's number (that page would be listed twice and never read), and lossless slices give PNG pieces
parts = []
for h in (500, 760, 420, 880, 640, 300):
    parts += [("panel", h), ("gap", 80, 255)]
strip_k, _gaps_k = make_strip(parts)
src, keep = os.path.join(root, "k", "src"), os.path.join(root, "k", "src_orig")
os.makedirs(src)
_kinds = [(".png", {}), (".gif", {}), (".bmp", {}), (".avif", {"quality": 100})]
_edges = [0, 1000, 2000, 3000, strip_k.shape[0]]
for _i, (_ext, _kw) in enumerate(_kinds):
    _part = Image.fromarray(strip_k[_edges[_i]:_edges[_i + 1]])
    if _ext == ".gif":
        _part = _part.convert("L").convert("RGB")   # a GIF holds 256 colours: grey keeps it exact
        strip_k[_edges[_i]:_edges[_i + 1]] = np.asarray(_part)
    _part.save(os.path.join(src, f"{_i + 1}{_ext}"), **_kw)
_info_k = strips.recut(src, keep)
_names_k = sorted(os.listdir(src))
check(_info_k["from"] == 4 and all(n.endswith(".png") and n[:3].isdigit() for n in _names_k)
      and len(_names_k) == _info_k["pieces"],
      f"PNG, GIF, BMP and AVIF slices are all cut into PNG pieces, none left beside them ({_info_k}; {_names_k})")
check(sorted(os.listdir(keep)) == ["1.png", "2.gif", "3.bmp", "4.avif"], "…and all four are kept as they came in src_orig")
_rows_k = np.concatenate(read_pieces(src)[1])
check(_rows_k.shape == strip_k.shape and np.array_equal(_rows_k[:3000], strip_k[:3000]),
      "…the pieces are the strip again (the lossless slices pixel for pixel)")

# ---- a balloon across two slices is whole in one piece
parts = [("panel", 700), ("gap", 60, 255), ("panel", 800), ("gap", 60, 255), ("panel", 700), ("gap", 50, 255), ("panel", 500)]
strip2, gaps2 = make_strip(parts)
im = Image.fromarray(strip2)
from PIL import ImageDraw  # noqa: E402
ImageDraw.Draw(im).ellipse([150, 1000, 450, 1300], fill="white", outline="black", width=4)   # inside the second panel
strip2 = np.asarray(im)
src, keep = os.path.join(root, "b", "src"), os.path.join(root, "b", "src_orig")
write_slices(strip2, src, [1150, 2300])   # the first slice edge runs through the balloon
strips.recut(src, keep)
_n, pieces = read_pieces(src)
rows = cut_rows(pieces)
check(not any(1000 <= y <= 1300 for y in rows) and np.array_equal(np.concatenate(pieces), strip2),
      f"the balloon that sat across two slices is inside one piece (cuts {rows})")

# ---- gaps in another flat colour (a black gutter) count; so does the first gap past 2.2 x when none is nearer
parts = [("panel", 600), ("gap", 40, 0), ("panel", 1500), ("gap", 40, 20), ("panel", 700), ("gap", 40, 0), ("panel", 400)]
strip3, gaps3 = make_strip(parts)
src, keep = os.path.join(root, "c", "src"), os.path.join(root, "c", "src_orig")
write_slices(strip3, src, [])   # one very tall picture
info = strips.recut(src, keep)
_n, pieces = read_pieces(src)
rows = cut_rows(pieces)
check(info["forced"] == 0 and all(any(g0 < y < g1 for g0, g1 in gaps3) for y in rows) and np.array_equal(np.concatenate(pieces), strip3),
      f"dark gutters are quiet rows; a tall panel is kept whole up to 3 x the width (cuts {rows})")
check(info["from"] == 1 and len(pieces) >= 2, "one very tall picture becomes several pieces")

# ---- no gap anywhere: forced cuts at the calmest row, pieces still page-like, nothing lost
strip4, _g = make_strip([("panel", 5000)])
strip4 = strip4.copy()
strip4[1100:1101] = 128   # one calm row
src, keep = os.path.join(root, "d", "src"), os.path.join(root, "d", "src_orig")
write_slices(strip4, src, [2000, 4000])
info = strips.recut(src, keep)
_n, pieces = read_pieces(src)
rows = cut_rows(pieces)
check(info["forced"] >= 2 and rows[0] == 1100 and np.array_equal(np.concatenate(pieces), strip4),
      f"no gap: cut at the calmest row, counted as forced ({info['forced']}; cuts {rows})")
check(all(strips.MIN_RATIO * W <= p.shape[0] <= strips.MAX_RATIO * W for p in pieces[:-1]), "forced pieces are between 0.9 and 2.2 x the width")

# ---- a short rest joins the piece before it; a short strip stays one piece
strip5, _g = make_strip([("panel", 700), ("gap", 60, 255), ("panel", 700), ("gap", 60, 255), ("panel", 120)])
src, keep = os.path.join(root, "e", "src"), os.path.join(root, "e", "src_orig")
write_slices(strip5, src, [900])
strips.recut(src, keep)
_n, pieces = read_pieces(src)
check(len(pieces) == 2 and pieces[-1].shape[0] == strip5.shape[0] - pieces[0].shape[0] and np.array_equal(np.concatenate(pieces), strip5),
      f"a rest shorter than 0.35 x the width joins the last piece ({[p.shape[0] for p in pieces]})")
strip6, _g = make_strip([("panel", 500), ("gap", 40, 255), ("panel", 400)])
src, keep = os.path.join(root, "f", "src"), os.path.join(root, "f", "src_orig")
write_slices(strip6, src, [300])
info = strips.recut(src, keep)
_n, pieces = read_pieces(src)
check(info["pieces"] == 1 and np.array_equal(pieces[0], strip6), "a strip no taller than a page stays one piece (two slices joined)")

# ---- JPEG slices give JPEG pieces; a slice of another width is scaled to the strip's width
strip7, gaps7 = make_strip([("gap", 200, 255), ("panel", 600), ("gap", 80, 255), ("panel", 900), ("gap", 80, 255), ("panel", 700), ("gap", 200, 255)])
src, keep = os.path.join(root, "g", "src"), os.path.join(root, "g", "src_orig")
os.makedirs(src)
Image.fromarray(strip7[:1000]).save(os.path.join(src, "01.jpg"), quality=95)
Image.fromarray(strip7[1000:2000]).save(os.path.join(src, "02.jpg"), quality=95)
last = Image.fromarray(strip7[2000:])
last.resize((W * 2, last.height * 2)).save(os.path.join(src, "03.jpg"), quality=95)   # the last slice twice as wide
info = strips.recut(src, keep)
names, pieces = read_pieces(src)
check(all(n.endswith(".jpg") for n in names) and info["width"] == W and info["height"] == strip7.shape[0],
      f"jpg in, jpg out; the wide slice scaled to the strip's width ({info})")
check(all(p.shape[1] == W for p in pieces) and sum(p.shape[0] for p in pieces) == strip7.shape[0], "all pieces have the strip's width and its whole height")
check(all(any(g0 - 3 < y < g1 + 3 for g0, g1 in gaps7) for y in cut_rows(pieces)), "JPEG noise in a white gap still counts as quiet")

# ---- too many pieces: refused, and everything is as it was
src, keep = os.path.join(root, "h", "src"), os.path.join(root, "h", "src_orig")
n_in = write_slices(strip, src, list(range(1000, H, 1000)))
before = {n: open(os.path.join(src, n), "rb").read() for n in os.listdir(src)}
try:
    strips.recut(src, keep, max_pages=3)
    check(False, "more pieces than max_pages is refused")
except ValueError as e:
    check("more than 3 pages" in str(e), f"more pieces than max_pages is refused ({e})")
after = {n: open(os.path.join(src, n), "rb").read() for n in os.listdir(src)}
check(after == before and not os.listdir(keep), "after the refusal the pictures are back, no piece is left")
empty = os.path.join(root, "i", "src")
os.makedirs(empty)
check(strips.recut(empty, os.path.join(root, "i", "src_orig"))["pieces"] == 0, "an empty folder: nothing to do")

# ---- the project option in jobs.py (stand-in worker and model)
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url, limits={"max_pages": 8})
gate = Gate(cfg)
llm = Llm(cfg, gate, lambda e, d: None)
jobs = Jobs(cfg, llm, gate, lambda e, d: None)
jobs.poll = 0.1


def png(arr):
    b = io.BytesIO()
    Image.fromarray(arr).save(b, "PNG")
    return b.getvalue()


def until(jid, states, t=60):
    return wait_for(lambda: jobs.read(jid)["state"] in states, t)


s8, _g = make_strip([("panel", 700), ("gap", 60, 255), ("panel", 800), ("gap", 60, 255), ("panel", 700), ("gap", 50, 255), ("panel", 500)])
ups = [("1.png", png(s8[:1150])), ("2.png", png(s8[1150:2300])), ("3.png", png(s8[2300:]))]
j1 = jobs.create("strip said", [], ups, {"src": "ko", "dst": "en", "strip": True})
job = jobs.read(j1)
check(job["options"]["strip"] is True and job["reader"]["strip"] is True, "strip: true is kept though the slices are not tall")
check(until(j1, ("done", "failed")) and jobs.read(j1)["state"] == "done", f"the strip project runs to done ({jobs.read(j1).get('error')})")
job = jobs.read(j1)
pages = jobs.pages(j1)
check(job.get("strip_cut", {}).get("from") == 3 and job["strip_cut"]["pieces"] == len(pages), f"job.json strip_cut ({job.get('strip_cut')})")
check(sorted(os.listdir(jobs.path(j1, "src_orig"))) == ["001.png", "002.png", "003.png"], "the slices as uploaded are in src_orig/")
_n, pieces = read_pieces(jobs.path(j1, "src"))
check(np.array_equal(np.concatenate(pieces), s8), "the project's pages are the strip, cut at its gaps")
check(all(os.path.isfile(jobs.path(j1, "out", p + ".png")) for p in pages), "every piece is lettered")
jobs.resume(j1)
check(until(j1, ("done",)) and jobs.read(j1)["strip_cut"] == job["strip_cut"] and jobs.pages(j1) == pages, "a second run does not cut again")

j2 = jobs.create("tall but pages", [], [("1.png", png(s8))], {"src": "ko", "dst": "en", "strip": False})
check(jobs.read(j2)["options"]["strip"] is False and until(j2, ("done",)) and jobs.pages(j2) == ["001"] and "strip_cut" not in jobs.read(j2),
      "strip: false keeps a tall picture as one page")
j3 = jobs.create("tall auto", [], [("1.png", png(s8))], {"src": "ko", "dst": "en"})
check(jobs.read(j3)["options"]["strip"] is True and until(j3, ("done",)) and len(jobs.pages(j3)) >= 2, "left out: a tall Korean picture is a strip and is cut")
j4 = jobs.create("tall ja", [], [("1.png", png(s8))], {"src": "ja", "dst": "ko"})
check(jobs.read(j4)["options"]["strip"] is False and until(j4, ("done",)) and jobs.pages(j4) == ["001"], "left out, Japanese source: never a strip by shape")
big, _g = make_strip([x for _ in range(14) for x in (("panel", 800), ("gap", 60, 255))])
j5 = jobs.create("too long", [], [("1.png", png(big))], {"src": "ko", "dst": "en"})
check(until(j5, ("failed", "done")) and jobs.read(j5)["state"] == "failed" and "more than 8 pages" in jobs.read(j5)["error"],
      f"a strip that gives more pieces than the page limit fails with the reason ({jobs.read(j5).get('error')})")
check(os.listdir(jobs.path(j5, "src")) == ["001.png"], "… and its picture is back in src/")
try:
    jobs.create("bad", [], ups, {"src": "ko", "dst": "en", "strip": "yes"})
    check(False, "strip must be true / false")
except ValueError:
    check(True, "strip must be true / false")

jobs.shutdown()
fake.stop()
check.done()
