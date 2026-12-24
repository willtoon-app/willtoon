# SPDX-License-Identifier: AGPL-3.0-only
"""📏 The size line (limits.read_page_mp; the hosted service's 4 MP): a page above it that nothing was made from yet is made
smaller to it before it is read (core Jobs._size_line), by the decode child (pageimport.shrink_pages), in its own format,
file and place; never a refusal; off (0) by default. Checked here: the size arithmetic, the config value, every page
format through the child (modes, alpha, 16-bit, a colour profile, a lossless WebP), pages within the line and pages that
cannot be read left exactly as they were, the parent's checks of the child's answer (a forged name, a link, other bytes,
another size: nothing is moved), Stop, a child that fails (the project still runs, its pages as they came), whole projects
(loose pages and a strip's pieces: the reading, the lettered picture and the page all at the new size; src_orig/ as
uploaded; the line off: every byte as uploaded), pages read before (or with a history) keeping their size, and the hosted
wiring (the GPU job's 4, the page's hint and note, the push order). Made-up pictures only; no model, no GPU.
Usage: <python> tests/test_size_line.py"""
import io
import json
import math
import os
import re
import shutil
import sys

import numpy as np
from PIL import Image, ImageCms, ImageDraw, features

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, FakeLLM, make_cfg, tmp_root, wait_for  # noqa: E402
from transapp import config, jobs as jobs_mod, pageimport  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, Stopped  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("sizeline_")
rng = np.random.default_rng(7)


def page(w, h, mode="RGB", seed=0):
    """A made-up page w x h: frames, a balloon and a few strokes on white (no comic material)."""
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([6, 6, w - 6, h // 2 - 3], outline="black", width=4)
    d.rectangle([6, h // 2 + 3, w - 6, h - 6], outline="black", width=4)
    d.ellipse([w // 8, h // 10, w // 2, h // 4], outline="black", width=3)
    for i in range(12):
        y = int(h * 0.55 + i * h * 0.03)
        d.line([20, y, w - 20, y + 9 * ((i + seed) % 5)], fill=(30 * i % 255, 80, 150), width=2)
    if mode == "RGB":
        return im
    if mode == "RGBA":
        im = im.convert("RGBA")
        a = np.asarray(im).copy()
        a[: h // 6, :, 3] = 0   # a transparent band at the top
        return Image.fromarray(a, "RGBA")
    if mode == "I;16":
        g = (np.asarray(im.convert("L")).astype(np.uint32) * 257).astype(np.uint16)
        return Image.fromarray(g, "I;16")
    return im.convert(mode)


def saved(im, fmt, **kw):
    b = io.BytesIO()
    im.save(b, fmt, **kw)
    return b.getvalue()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def size_of(path):
    with Image.open(path) as im:
        return im.size


# ---- the size arithmetic
check(pageimport.shrink_size(3000, 4500, 4) == (1632, 2449), "13.5 MP 3000 x 4500 -> 1632 x 2449")
check(pageimport.shrink_size(6000, 9000, 4) in ((1632, 2449), (1633, 2449)), f"54 MP 6000 x 9000 -> {pageimport.shrink_size(6000, 9000, 4)}")
check(pageimport.shrink_size(2000, 2000, 4) == (2000, 2000) and pageimport.shrink_size(1000, 1000, 4) == (1000, 1000),
      "a page at or within the line keeps its size (4.0 MP exactly is within)")
bad = []
for _ in range(3000):
    w, h = int(rng.integers(1, 20000)), int(rng.integers(1, 20000))
    mp = float(rng.choice([0.25, 1, 4, 8.5]))
    tw, th = pageimport.shrink_size(w, h, mp)
    if w * h <= mp * 1e6:
        ok = (tw, th) == (w, h)
    else:
        # (each side rounded down from the same factor: the shape off by less than one pixel on either side)
        ok = tw * th <= mp * 1e6 and 1 <= tw <= w and 1 <= th <= h and abs(tw * h - th * w) <= max(w, h)
    if not ok:
        bad.append((w, h, mp, tw, th))
check(not bad, f"3,000 random sizes: within the line, the same shape, never larger ({bad[:3]})")
check(pageimport.shrink_size(100000, 1, 0.01) == (10000, 1), "a 1-px-high line: at least 1 px each side")

# ---- the config value: off by default, the hosted 4 through the environment
check(config.DEFAULTS["limits"]["read_page_mp"] == 0 and config.read_page_mp(config.DEFAULTS) == 0,
      "limits.read_page_mp: 0 (off) by default")
for v, want in ((4, 4.0), ("4", 4.0), (2.5, 2.5), (-1, 0.0), ("x", 0.0), (None, 0.0), (float("nan"), 0.0),
                (float("inf"), 0.0)):
    got = config.read_page_mp({"limits": {"read_page_mp": v}})
    check(got == want, f"read_page_mp {v!r} -> {got}")
saved_env = dict(os.environ)
try:
    os.environ["TRANSAPP_LIMITS_READ_PAGE_MP"] = "4"
    c = config.load(os.path.join(root, "no-such-config.toml"), secrets=False)
    check(config.read_page_mp(c) == 4.0, "TRANSAPP_LIMITS_READ_PAGE_MP=4 (the hosted GPU job's) -> 4 MP")
finally:
    os.environ.clear()
    os.environ.update(saved_env)

# ---- every page format through the child: 1200 x 1600 (1.92 MP) at a 0.5 MP line -> 612 x 816
LINE = 0.5
W0, H0 = 1200, 1600
WANT = pageimport.shrink_size(W0, H0, LINE)
srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
cases = [
    ("rgb.png", saved(page(W0, H0), "PNG"), "PNG", ("RGB",)),
    ("rgba.png", saved(page(W0, H0, "RGBA"), "PNG"), "PNG", ("RGBA",)),
    ("grey16.png", saved(page(W0, H0, "I;16"), "PNG"), "PNG", ("L",)),
    ("pal.png", saved(page(W0, H0, "P"), "PNG"), "PNG", ("RGB",)),
    ("bw.png", saved(page(W0, H0, "1"), "PNG"), "PNG", ("L",)),
    ("icc.png", saved(page(W0, H0), "PNG", icc_profile=srgb), "PNG", ("RGB",)),
    ("rgb.jpg", saved(page(W0, H0), "JPEG", quality=92), "JPEG", ("RGB",)),
    ("grey.jpeg", saved(page(W0, H0, "L"), "JPEG", quality=92), "JPEG", ("L",)),
    ("cmyk.jpg", saved(page(W0, H0, "CMYK"), "JPEG", quality=92), "JPEG", ("RGB",)),
    ("icc.jpg", saved(page(W0, H0), "JPEG", quality=92, icc_profile=srgb), "JPEG", ("RGB",)),
    ("lossy.webp", saved(page(W0, H0), "WEBP", quality=90), "WEBP", ("RGB", "RGBA")),
    ("lossless.webp", saved(page(W0, H0, "RGBA"), "WEBP", lossless=True), "WEBP", ("RGBA",)),
    ("rgb.bmp", saved(page(W0, H0), "BMP"), "BMP", ("RGB",)),
    ("pal.gif", saved(page(W0, H0, "P"), "GIF"), "GIF", ("P", "L")),
]
if features.check("avif"):
    cases.append(("rgb.avif", saved(page(W0, H0), "AVIF", quality=80), "AVIF", ("RGB",)))
else:
    print("(no AVIF in this Pillow: the AVIF page is not checked)")
fmt_dir = os.path.join(root, "formats")
paths = []
for name, data, _, _ in cases:
    write(os.path.join(fmt_dir, name), data)
    paths.append(os.path.join(fmt_dir, name))
small = os.path.join(fmt_dir, "small.png")
write(small, saved(page(500, 700), "PNG"))                     # 0.35 MP: within the line
empty = os.path.join(fmt_dir, "standin.png")
write(empty, b"")                                               # a lazy pull's empty stand-in
broken = os.path.join(fmt_dir, "broken.png")
write(broken, saved(page(W0, H0), "PNG")[:5000])                # its header says 1200 x 1600; its pixels are cut off
huge = os.path.join(fmt_dir, "huge.png")
write(huge, saved(Image.new("L", (3000, 3000), 255), "PNG"))    # 9 MP, over a 4 MP pixel cap given below
before = {p: read(p) for p in paths + [small, empty, broken, huge]}
logs = []
got = pageimport.shrink_pages(paths + [small, empty, broken], os.path.join(root, "work"), LINE, 64, log=logs.append)
check(len(got) == len(paths) + 3, f"one answer per page ({len(got)})")
for (name, _, fmt, modes), p, g in zip(cases, paths, got):
    with Image.open(p) as im:
        ok = (g == {"from": (W0, H0), "to": WANT} and im.size == WANT and im.format == fmt and im.mode in modes)
        icc = im.info.get("icc_profile")
        lossless = fmt == "WEBP" and b"VP8L" in read(p)[:64]
        px = np.asarray(im.convert("RGB")).astype(np.int16)
    check(ok, f"{name}: made smaller in its own format and file, {g}, {fmt}, mode {modes}")
    if name.startswith("icc"):
        check(icc == srgb, f"{name}: its colour profile kept")
    if name == "lossless.webp":
        check(lossless, "a lossless WebP stays lossless")
    if name == "rgba.png":
        with Image.open(p) as im:
            alpha = np.asarray(im)[:, :, 3]
        check(alpha[:WANT[1] // 8].max() == 0 and alpha[WANT[1] // 2:].min() == 255, "rgba.png: its transparent band kept")
    # the same picture, smaller: the frame's black line is still there, the white still white
    check(px.min() < 60 and px.max() > 230, f"{name}: still a page (dark lines on white)")
check(got[len(paths)] == {"keep": (500, 700)} and read(small) == before[small], "a page within the line: untouched, keep")
check("error" in got[len(paths) + 1] and read(empty) == b"" and fmt_dir not in got[len(paths) + 1]["error"],
      f"an empty stand-in: an error naming the file, not its folder, left as it is ({got[len(paths) + 1]})")
check("error" in got[len(paths) + 2] and read(broken) == before[broken],
      f"a page whose pixels are cut off: an error, left byte for byte ({got[len(paths) + 2]})")
check(sorted(os.listdir(fmt_dir)) == sorted(os.path.basename(p) for p in before) and not os.listdir(os.path.join(root, "work")),
      "nothing else in the page folder, the child's folder removed")
again = pageimport.shrink_pages(paths, os.path.join(root, "work"), LINE, 64)
check(all(list(g) == ["keep"] for g in again), "a second pass: every page within the line now (keep)")
g2 = pageimport.shrink_pages([huge], os.path.join(root, "work"), LINE, 4)
check("error" in g2[0] and read(huge) == before[huge], f"a page over the pixel cap: an error, left as it is ({g2[0]})")
try:
    pageimport.shrink_pages([os.path.join(fmt_dir, "x.tif")], os.path.join(root, "work"), LINE, 64)
    check(False, "a .tif path: refused")
except ValueError as e:
    check("not a page picture" in str(e), f"a path that is no page picture: refused before any child ({e})")
try:
    pageimport.shrink_pages([paths[0]], os.path.join(root, "work"), LINE, 64, stop=lambda: True)
    check(False, "a stopped size line: Stopped")
except pageimport.Stopped:
    check(True, "stopped before it starts: Stopped, nothing moved")

# ---- the parent's checks: a forged answer moves nothing (ValueError FAILED, every page as it was)
forge_dir = os.path.join(root, "forge")
pages = [os.path.join(forge_dir, "a.png"), os.path.join(forge_dir, "b.jpg")]
for p_ in pages:
    write(p_, saved(page(W0, H0), "PNG" if p_.endswith(".png") else "JPEG"))
orig = {p_: read(p_) for p_ in pages}
real_child = pageimport._child


def forged(make):
    """pageimport._child replaced: the answer and the files the child would have left, from make(work)."""
    def child(params, work_parent, seconds, log, stop, env, take, dead=None, wait=None):
        work = os.path.join(work_parent, "forged")
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        ans = make(work)
        done = take(ans, work)
        if done is None:
            raise ValueError(pageimport.FAILED)
        return done
    return child


def good_png(work, name="0000.png"):
    write(os.path.join(work, name), saved(page(*WANT), "PNG"))


def good_jpg(work, name="0001.jpg"):
    write(os.path.join(work, name), saved(page(*WANT), "JPEG"))


def ok_pair(work):
    good_png(work)
    good_jpg(work)
    return {"ok": {"pages": [{"from": [W0, H0], "to": list(WANT), "file": "0000.png"},
                             {"from": [W0, H0], "to": list(WANT), "file": "0001.jpg"}]}}


def link_instead(work):
    a = ok_pair(work)
    os.remove(os.path.join(work, "0001.jpg"))
    os.symlink(pages[1], os.path.join(work, "0001.jpg"))
    return a


def other_bytes(work):
    a = ok_pair(work)
    write(os.path.join(work, "0001.jpg"), saved(page(*WANT), "PNG"))   # a PNG named .jpg
    return a


def bad_name(work):
    a = ok_pair(work)
    os.rename(os.path.join(work, "0001.jpg"), os.path.join(work, "../../b.jpg.x"))
    a["ok"]["pages"][1]["file"] = "../../b.jpg.x"
    return a


def other_size(work):
    a = ok_pair(work)
    a["ok"]["pages"][1]["to"] = [WANT[0] + 1, WANT[1]]
    return a


def too_few(work):
    a = ok_pair(work)
    a["ok"]["pages"].pop()
    return a


def extra_key(work):
    a = ok_pair(work)
    a["ok"]["pages"][1]["path"] = "/etc/passwd"
    return a


def bool_size(work):
    a = ok_pair(work)
    a["ok"]["pages"][0]["from"] = [True, H0]
    return a


def too_big(work):
    a = ok_pair(work)
    with open(os.path.join(work, "0000.png"), "ab") as f:
        f.truncate(pageimport.SHRINK_BYTES + 1)
    return a


try:
    for label, make in (("a link where a file should be", link_instead), ("a PNG's bytes under a .jpg name", other_bytes),
                        ("a name outside the child's folder", bad_name), ("a size that is not the line's", other_size),
                        ("one answer short", too_few), ("a key too many", extra_key), ("true as a size", bool_size),
                        ("a file over the size cap", too_big)):
        pageimport._child = forged(make)
        try:
            pageimport.shrink_pages(pages, os.path.join(root, "work"), LINE, 64)
            res = "moved"
        except ValueError as e:
            res = str(e)
        check(res == pageimport.FAILED and all(read(p_) == orig[p_] for p_ in pages),
              f"forged ({label}): FAILED, both pages byte for byte as they were")
    pageimport._child = forged(ok_pair)
    res = pageimport.shrink_pages(pages, os.path.join(root, "work"), LINE, 64)
    check(res == [{"from": (W0, H0), "to": WANT}] * 2 and all(size_of(p_) == WANT for p_ in pages),
          "the same answer with nothing forged: both pages moved in")
finally:
    pageimport._child = real_child

# ---- through a project: the reading, the lettered picture and the page at the new size; the line off: as uploaded
fake = FakeLLM().start()
made = []


def jobs_with(log=None, **limits):
    cfg = make_cfg(os.path.join(root, "j" + str(len(made))), fake.url, limits={"max_pages": 300, **limits})
    gate = Gate(cfg)
    j = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: None,
             log=(log.append if log is not None else (lambda *a: None)))
    j.poll = 0.1
    made.append(j)
    return j


def finished(jobs, jid, sec=180):
    wait_for(lambda: jobs.read(jid)["state"] in ("done", "failed", "stopped"), sec)
    return jobs.read(jid)


ups = [("001.png", saved(page(1100, 1500, seed=1), "PNG")), ("002.jpg", saved(page(1300, 1800, seed=2), "JPEG")),
       ("003.png", saved(page(500, 700, seed=3), "PNG")), ("004.webp", saved(page(1000, 1400, seed=4), "WEBP"))]
log1 = []
jobs = jobs_with(log1, read_page_mp=LINE)
jid = jobs.create("size line on", [], ups, {"src": "ko", "dst": "en", "strip": False})
job = finished(jobs, jid)
check(job["state"] == "done", f"a project with the line at {LINE} MP: done ({job['state']} {job.get('error', '')})")
src = jobs.path(jid, "src")
want_sizes = {"001": pageimport.shrink_size(1100, 1500, LINE), "002": pageimport.shrink_size(1300, 1800, LINE),
              "003": (500, 700), "004": pageimport.shrink_size(1000, 1400, LINE)}
for f in sorted(os.listdir(src)):
    p = os.path.splitext(f)[0]
    lay = json.loads(read(jobs.path(jid, "layout", p + ".json")))
    out = size_of(jobs.path(jid, "out", p + ".png"))
    check(size_of(os.path.join(src, f)) == want_sizes[p] and (lay["w"], lay["h"]) == want_sizes[p] and out == want_sizes[p],
          f"page {f}: the page, its reading and its lettered picture all {want_sizes[p]} ({size_of(os.path.join(src, f))}, "
          f"{(lay['w'], lay['h'])}, {out})")
check(sorted(os.listdir(src)) == ["001.png", "002.jpg", "003.png", "004.webp"], "each page keeps its file name and format")
check(read(os.path.join(src, "003.png")) == ups[2][1], "the page within the line: byte for byte as uploaded")
check((job.get("timings") or {}).get("size", -1) >= 0, f"the run's timings name the size line ({job.get('timings')})")
said = [m for m in log1 if "made smaller" in str(m)]
check(len(said) == 1 and "3 page(s) above 0.5 MP" in said[0] and "001 1100x1500 -> " in said[0],
      f"the log says which pages were made smaller ({said[:1]})")
check(not any(re.search(r"Traceback|could not be made smaller", str(m)) for m in log1), "no failure in the log")

# pages read before keep their size, whatever the line says now; a page with a history too
jobs.read_mp = 0.05
check(jobs._size_line(jid, jobs.pages(jid)) == 0 and size_of(os.path.join(src, "003.png")) == (500, 700),
      "a lower line later: every page read before keeps its size")
write(os.path.join(src, "009.png"), saved(page(900, 1200), "PNG"))
os.makedirs(jobs.path(jid, "hist", "009"))
check(jobs._size_line(jid, ["009"]) == 0 and size_of(os.path.join(src, "009.png")) == (900, 1200),
      "a page with a history folder keeps its size")
os.rmdir(jobs.path(jid, "hist", "009"))
write(jobs.path(jid, "draw", "009.json"), b"{}")
check(jobs._size_line(jid, ["009"]) == 0 and size_of(os.path.join(src, "009.png")) == (900, 1200),
      "a page with a drawing keeps its size")
os.remove(jobs.path(jid, "draw", "009.json"))
check(jobs._size_line(jid, ["009"]) == 1 and size_of(os.path.join(src, "009.png")) == pageimport.shrink_size(900, 1200, 0.05),
      "the same page with nothing made from it: made smaller")
write(os.path.join(src, "010.png"), b"")
check(jobs._size_line(jid, ["010"]) == 0 and read(os.path.join(src, "010.png")) == b"",
      "an empty stand-in: never sent, left as it is")
write(os.path.join(src, "011.png"), saved(page(900, 1200), "PNG"))
jobs.stop_ids.add(jid)
try:
    jobs._size_line(jid, ["011"])
    res = "ran"
except Stopped:
    res = "stopped"
jobs.stop_ids.discard(jid)
check(res == "stopped" and size_of(os.path.join(src, "011.png")) == (900, 1200), "⏹ Stop: the size line ends, the page as it was")
real_shrink = pageimport.shrink_pages
log1.clear()
try:
    def slow(*a, **k):
        raise ValueError(pageimport.TOO_SLOW.format(1.0))
    pageimport.shrink_pages = slow
    check(jobs._size_line(jid, ["011"]) == 0 and size_of(os.path.join(src, "011.png")) == (900, 1200)
          and any("011 could not be made smaller and is read as it is" in str(m) for m in log1),
          "a child out of time: the page is read as it is, said in the log, nothing raised")
finally:
    pageimport.shrink_pages = real_shrink

# a failing child never fails the project
log2 = []
jobs2 = jobs_with(log2, read_page_mp=LINE)
try:
    def boom(*a, **k):
        raise ValueError(pageimport.TOO_LARGE)
    pageimport.shrink_pages = boom
    jid2 = jobs2.create("size line fails", [], ups[:2], {"src": "ko", "dst": "en", "strip": False})
    job2 = finished(jobs2, jid2)
finally:
    pageimport.shrink_pages = real_shrink
check(job2["state"] == "done" and read(jobs2.path(jid2, "src", "001.png")) == ups[0][1]
      and json.loads(read(jobs2.path(jid2, "layout", "001.json")))["w"] == 1100,
      f"the child failing: the project still done, its pages read as they came ({job2['state']})")

# the line off (the default, the app on your own PC): every byte as uploaded
jobs3 = jobs_with()
jid3 = jobs3.create("size line off", [], ups, {"src": "ko", "dst": "en", "strip": False})
job3 = finished(jobs3, jid3)
check(job3["state"] == "done" and all(read(jobs3.path(jid3, "src", n)) == b for n, b in ups)
      and "size" not in (job3.get("timings") or {}),
      "the line off: every page byte for byte as uploaded, no size step")

# a strip: the cut first (from the originals), then each piece above the line made smaller; src_orig/ as uploaded
strip = Image.new("RGB", (900, 9000), "white")
d = ImageDraw.Draw(strip)
for y in range(0, 9000, 1500):
    d.rectangle([20, y + 30, 880, y + 1300], outline="black", width=5)
    d.ellipse([100, y + 100, 500, y + 400], outline="black", width=3)
strip_ups = [("001.png", saved(strip, "PNG"))]
jobs4 = jobs_with(read_page_mp=LINE)
jid4 = jobs4.create("strip", [], strip_ups, {"src": "ko", "dst": "en", "strip": True})
job4 = finished(jobs4, jid4, 240)
pieces = sorted(os.listdir(jobs4.path(jid4, "src")))
sizes = [size_of(jobs4.path(jid4, "src", f)) for f in pieces]
lays = [json.loads(read(jobs4.path(jid4, "layout", os.path.splitext(f)[0] + ".json"))) for f in pieces]
check(job4["state"] == "done" and len(pieces) > 1 and all(w * h <= LINE * 1e6 for w, h in sizes)
      and [(x["w"], x["h"]) for x in lays] == sizes,
      f"a strip cut into {len(pieces)} pieces, each within the line, each read at its own size ({sizes[:4]})")
orig_dir = jobs4.path(jid4, "src_orig")
check(os.path.isdir(orig_dir) and [read(os.path.join(orig_dir, f)) for f in sorted(os.listdir(orig_dir))] == [strip_ups[0][1]],
      "the strip's original in src_orig/: byte for byte as uploaded")

fake.stop()


check.done()
