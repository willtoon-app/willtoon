# SPDX-License-Identifier: AGPL-3.0-only
"""Whole-picture work in the server process (transapp/picture_gate.py and its users):
- the gate: a second taker waits, they are served in turn, a request that waits too long gets Busy (503 busy over HTTP,
  with Retry-After), a place is given back on an error, `limits.picture_work` sets the number of places; the step that
  holds a decoded page here (the export's flatten) takes a place, the layer check does not, and the page picture and the
  reading step's crops take none (the decode child makes them);
- the .cbz download as a file: the same bytes as the archive built in memory, no file left in the person's folder (nor an
  open one), also when the client goes away half-way;
- the layer check in one streamed pass: its refusals and acceptances on hand-built PNGs (the draw store's own cases are in
  test_draw_store.py), and bounded memory on a bomb;
- the reading step and the page picture (made by the decode child) give the same crops / bytes as with the whole page
  converted first, for every page format and mode.
Made-up pictures only; no network, no GPU. Usage: <python> tests/test_picture_memory.py"""
import asyncio
import base64
import io
import json
import logging
import os
import shutil
import sys
import threading
import time
import tracemalloc
import zipfile
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
import numpy as np  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, tmp_root  # noqa: E402
from transapp import comicinfo, draw, picture_gate, server, translate  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402

check = Check()
root = tmp_root("picmem_")
rng = np.random.default_rng(3)
LINUX = os.path.isdir("/proc/self/fd")


def png_bytes(im, **kw):
    b = io.BytesIO()
    im.save(b, "PNG", **kw)
    return b.getvalue()


def noise(w, h, mode="RGB"):
    n = len(mode)
    a = rng.integers(0, 256, (h, w, n), dtype=np.uint8)
    return Image.fromarray(a[..., 0] if n == 1 else a, mode)


def smooth(w, h):
    """A made-up page with a gradient, lines and some noise (JPEG-like content)."""
    y, x = np.mgrid[0:h, 0:w]
    a = np.stack([(x * 255 // max(1, w - 1)), (y * 255 // max(1, h - 1)), ((x + y) % 256)], -1).astype(np.uint8)
    a[::17] = 20
    a[:, ::23] = 230
    band = a[h // 3:h // 3 + 60]
    band[...] = rng.integers(0, 256, band.shape, dtype=np.uint8)
    return Image.fromarray(a, "RGB")


def layer(w, h):
    a = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    a[..., 3] = np.where(rng.integers(0, 3, (h, w)) == 0, 0, a[..., 3])
    return png_bytes(Image.fromarray(a, "RGBA"))


def fds_into(d):
    """Open files of this process that are (or were: a file without a name) in folder d itself, the projects' own files
    left out (none is kept open, but a running server may read one at any moment)."""
    if not LINUX:
        return []
    out = []
    d = d.rstrip("/") + "/"
    for n in os.listdir("/proc/self/fd"):
        try:
            t = os.readlink(os.path.join("/proc/self/fd", n))
        except OSError:
            continue
        if t.startswith(d) and "/" not in t[len(d):]:
            out.append(t)
    return out


def waits_for(cond, t=5.0):
    end = time.monotonic() + t
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return cond()


REAL_TIME = time.time


def frozen_clock():
    """The wall clock fixed (the dates of the .cbz entries; the waits here use the monotonic clock)."""
    time.time = lambda: 1_800_000_000.0


def make_project(jobs, jid, pages, drawn=(), top_only=()):
    """A finished made-up project written straight into jobs' folder: pages = {name: PNG bytes}; drawn pages get three
    layers, top_only pages one."""
    ch = jobs.path(jid)
    for d in ("src", "out"):
        os.makedirs(os.path.join(ch, d), exist_ok=True)
    with open(os.path.join(ch, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "title": "Made-up project", "state": "done", "options": {"src": "ja", "dst": "en"}}, f)
    for p, data in pages.items():
        for d in ("src", "out"):
            with open(os.path.join(ch, d, p + ".png"), "wb") as f:
                f.write(data)
        w, h = draw.page_size(ch, p)
        if p in drawn:
            draw.write(ch, p, 0, [], layer(w, h), layer(w, h), layer(w, h))
        elif p in top_only:
            draw.write(ch, p, 0, draw.KEEP, draw.KEEP, layer(w, h), draw.KEEP)
    return ch


def cbz_in_memory(jobs, jid):
    """The archive as the download builds it (whole, in memory): the reference bytes. The pages in the project's order,
    a drawn page flattened, then ComicInfo.xml for a comic archive — the same order and the same entries write_cbz makes,
    so a download that differs from this by one byte is a fault (not a reference that forgot the metadata)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        written = 0
        for p in jobs.pages(jid):
            path = jobs.path(jid, "out", p + ".png")
            flat = draw.export_page(jobs.path(jid), p)
            if flat is not None:
                z.writestr(f"{p}.png", flat)
            else:
                z.write(path, f"{p}.png")
            written += 1
        if written:
            info = comicinfo.comicinfo_xml(written, jobs_mod._reads_rtl(jobs.read(jid)),
                                           jobs_mod.pair(jobs.read(jid).get("options"))[1])
            z.writestr(jobs_mod._cbz_entry("ComicInfo.xml"), info.encode("utf-8"))
    return buf.getvalue()


# ---------------------------------------------------------------- the gate itself
def gate_tests():
    g = picture_gate.Gate(1)
    order = []
    hold = threading.Event()

    def taker(name, wait=None):
        try:
            with g.held(wait):
                order.append(name)
                if name == "A":
                    hold.wait(10)
        except picture_gate.Busy:
            order.append(name + ":busy")

    a = threading.Thread(target=taker, args=("A",))
    a.start()
    check(waits_for(lambda: g.state() == (1, 0)), "the first taker holds the place")
    b = threading.Thread(target=taker, args=("B",))
    b.start()
    check(waits_for(lambda: g.state() == (1, 1)) and order == ["A"], "a second taker waits (no wait limit: a run's step)")
    c = threading.Thread(target=taker, args=("C",))
    c.start()
    check(waits_for(lambda: g.state() == (1, 2)), "a third one waits behind it")
    hold.set()
    for t in (a, b, c):
        t.join(10)
    check(order == ["A", "B", "C"] and g.state() == (0, 0), f"served in turn, all places given back: {order}")

    # a request's wait: Busy after it, the one behind it still served
    order.clear()
    hold.clear()
    a = threading.Thread(target=taker, args=("A",))
    a.start()
    waits_for(lambda: g.state() == (1, 0))
    t0 = time.monotonic()
    try:
        with g.held(0.3):
            check(False, "a request gets no place while one is held")
    except picture_gate.Busy as e:
        took = time.monotonic() - t0
        check(e.code == "busy" and e.status == 503 and str(e) == picture_gate.BUSY and 0.25 <= took < 3,
              f"a request that waits too long: Busy (busy, 503, the plain sentence) after {took:.2f} s")
    check(g.state() == (1, 0), "the request that gave up has left the line")
    b = threading.Thread(target=taker, args=("B", 0.2))   # gives up in the line, before C
    b.start()
    waits_for(lambda: g.state() == (1, 1))
    c = threading.Thread(target=taker, args=("C",))
    c.start()
    b.join(5)
    check(order == ["A", "B:busy"] and waits_for(lambda: g.state() == (1, 1)),
          "a waiter that gives up first in line: the next one stays in line")
    hold.set()
    a.join(5)
    c.join(5)
    check(order == ["A", "B:busy", "C"] and g.state() == (0, 0), "…and gets the place when it is free")
    check(isinstance(picture_gate.Busy(), RuntimeError) and not isinstance(picture_gate.Busy(), (OSError, ValueError)),
          "Busy is not an OSError / ValueError (no caller takes it for a damaged picture)")

    # an error inside: the place comes back
    try:
        with g.held():
            raise ValueError("made-up")
    except ValueError:
        pass
    check(g.state() == (0, 0), "an error inside gives the place back")
    with g.held(0):
        check(g.state() == (1, 0), "…and the next one gets it at once")

    # the freed memory is given back after every step, also after an error
    real_trim, trims = picture_gate._TRIM, []
    picture_gate._TRIM = lambda pad: trims.append(pad) or 1
    try:
        with g.held():
            pass
        try:
            with g.held():
                raise OSError("made-up")
        except OSError:
            pass
        check(trims == [0, 0], f"the freed memory is given back after each step, an error too ({trims})")
        picture_gate._TRIM = lambda pad: 1 / 0
        with g.held():
            pass
        check(g.state() == (0, 0), "a failing give-back is no reason for the step to fail")
    finally:
        picture_gate._TRIM = real_trim
    if sys.platform.startswith("linux"):
        import ctypes.util
        libc = ctypes.util.find_library("c") or ""
        if "musl" not in libc:
            check(real_trim is not None, "on Linux with glibc the C library's malloc_trim is found")

    # more places
    g2 = picture_gate.Gate(2)
    got = []
    ev = threading.Event()

    def two(n):
        with g2.held():
            got.append(n)
            ev.wait(10)
    ts = [threading.Thread(target=two, args=(i,)) for i in range(3)]
    for t in ts:
        t.start()
    check(waits_for(lambda: g2.state() == (2, 1)) and len(got) == 2, "two places: two hold, the third waits")
    ev.set()
    for t in ts:
        t.join(10)
    check(len(got) == 3 and g2.state() == (0, 0), "…all served")

    # limits.picture_work
    picture_gate.configure({"limits": {"picture_work": 3}})
    check(picture_gate.GATE.places == 3, "limits.picture_work = 3: three places")
    for bad in ({"limits": {"picture_work": 0}}, {"limits": {"picture_work": "x"}}, {"limits": {}}, {}, None):
        picture_gate.configure(bad)
        check(picture_gate.GATE.places == 1, f"limits.picture_work {bad!r}: one place")
    picture_gate.configure({"limits": {"picture_work": -4}})
    check(picture_gate.GATE.places == 1, "a negative number: one place")
    from transapp import config
    check(config.DEFAULTS["limits"].get("picture_work") == 1, "the default config: picture_work = 1")


# ---------------------------------------------------------------- the steps that take a place
def child_make(d):
    """Who decodes a page for the translate step, as in a project's run: the decode child."""
    from transapp import pageimport
    return lambda path, ask: pageimport.page_pictures(path, ask, os.path.join(d, "decode"), 64, log=lambda m: None)


def steps_tests():
    d = os.path.join(root, "steps")
    os.makedirs(os.path.join(d, "out"))
    page = os.path.join(d, "out", "001.png")
    with open(page, "wb") as f:
        f.write(png_bytes(smooth(640, 480)))
    lay = layer(640, 480)
    draw.write(d, "001", 0, [], lay, lay, lay)
    blocks = [{"id": 1, "bbox": [10, 10, 200, 120], "src": ""}]
    make = child_make(d)
    g = picture_gate.GATE
    with picture_gate.held():
        t0 = time.monotonic()
        draw.check_png(lay, (640, 480), "mul")
        check(time.monotonic() - t0 < 5, "the layer check runs while the gate is taken (it holds no decoded page)")
        try:
            draw.export_page(d, "001", 0.2)
            check(False, "the export's flatten waits for the gate")
        except picture_gate.Busy:
            check(True, "the export's flatten takes a place: a request's wait ends in Busy (not a page left unflattened)")
        done = {}

        def run_step(name, fn):
            done[name] = fn()
        ts = [threading.Thread(target=run_step, args=("flat", lambda: draw.export_page(d, "001")))]
        for t in ts:
            t.start()
        check(waits_for(lambda: g.state() == (1, 1)) and not done, "a run's flatten waits for the place (no limit)")
        part = translate.picture_part(page, make=make)
        _msgs, ids = translate.read_messages("ja", page, blocks, make=make)
        check(part["type"] == "image_url" and ids == [1] and g.state() == (1, 1),
              "the page picture and the reading step's crops are made by the decode child: they take no place here")
    for t in ts:
        t.join(30)
    check(set(done) == {"flat"} and done["flat"] is not None and g.state() == (0, 0),
          "…and the flatten finishes once it is free")
    # a page the child cannot read: its plain refusal, nothing held here
    bad = os.path.join(d, "bad.png")
    with open(bad, "wb") as f:
        f.write(png_bytes(smooth(64, 48))[:120])
    for name, fn in (("picture_part", lambda: translate.picture_part(bad, make=make)),
                     ("read_messages", lambda: translate.read_messages("ja", bad, blocks, make=make))):
        try:
            fn()
            check(False, f"{name} of a cut picture fails")
        except ValueError:
            check(g.state() == (0, 0), f"{name} of a cut picture: the decode child's plain refusal, no place held")
    with open(draw.part_path(d, "001", "top"), "wb") as f:
        f.write(lay[:300])
    check(draw.export_page(d, "001") is None and g.state() == (0, 0),
          "a damaged layer file: the page goes out unflattened, the place given back")


# ---------------------------------------------------------------- the layer check, streamed
def chunk(kind, body):
    return len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")


def hand_png(w, h, ct, rows, depth=8, idat_split=None, between=b"", after=b"", before=b"", end=True, z=None):
    data = zlib.compress(rows, 6) if z is None else z
    parts = [data] if not idat_split else [data[i:i + idat_split] for i in range(0, len(data), idat_split)]
    body = draw.PNG_MAGIC + chunk(b"IHDR", w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([depth, ct, 0, 0, 0]))
    body += before
    for i, p in enumerate(parts):
        body += chunk(b"IDAT", p)
        if i == 0:
            body += between
    body += after
    return body + (chunk(b"IEND", b"") if end else b"")


def layer_check_tests():
    W, H = 40, 30
    rows = b"".join(bytes([i % 5]) + bytes(rng.integers(0, 256, W * 4, dtype=np.uint8)) for i in range(H))
    rows16 = b"".join(b"\0" + bytes(rng.integers(0, 256, W * 8, dtype=np.uint8)) for _ in range(H))
    text = chunk(b"tEXt", b"Comment\0made-up")

    def verdict(data, size=(W, H)):
        try:
            draw.check_png(data, size, "mul")
            return None
        except draw.DrawError as e:
            return e.code, str(e)

    accepted = [
        ("the rows in one IDAT, every filter type", hand_png(W, H, 6, rows)),
        ("the rows in 1-byte IDAT chunks", hand_png(W, H, 6, rows, idat_split=1)),
        ("the rows in 7-byte IDAT chunks", hand_png(W, H, 6, rows, idat_split=7)),
        ("a text chunk after the rows", hand_png(W, H, 6, rows, after=text)),
        ("a text chunk before the rows", hand_png(W, H, 6, rows, before=text)),
        ("an unknown ancillary chunk after the rows", hand_png(W, H, 6, rows, after=chunk(b"zzZz", b"abc"))),
        ("16-bit RGBA (as before)", hand_png(W, H, 6, rows16, depth=16)),
        ("a stream compressed at level 0", hand_png(W, H, 6, rows, z=zlib.compress(rows, 0))),
    ]
    for label, data in accepted:
        check(verdict(data) is None, f"layer check accepts: {label}")
    for mode in ("RGBA", "RGB", "LA", "L", "P", "1"):
        im = noise(W, H, "RGB").convert(mode) if mode in ("P", "1", "L") else noise(W, H, mode)
        for kw in ({}, {"compress_level": 0}, {"compress_level": 9}, {"optimize": True}):
            check(verdict(png_bytes(im, **kw)) is None, f"layer check accepts a {mode} PNG Pillow wrote {kw}")

    damaged = "a damaged PNG picture"
    bad_filter = bytearray(rows)
    bad_filter[(W * 4 + 1) * 7] = 5
    refused = [
        ("a row filter byte above 4", hand_png(W, H, 6, bytes(bad_filter)), damaged),
        ("one row short", hand_png(W, H, 6, rows[:-(W * 4 + 1)]), damaged),
        ("one byte short", hand_png(W, H, 6, rows[:-1]), damaged),
        ("one byte past the rows", hand_png(W, H, 6, rows + b"\0"), "past its rows"),
        ("a text chunk that splits the rows", hand_png(W, H, 6, rows, idat_split=50, between=text), damaged),
        ("zlib garbage", hand_png(W, H, 6, rows, z=b"\x78\x9c" + bytes(rng.integers(0, 256, 300, dtype=np.uint8))), damaged),
        ("an empty IDAT", hand_png(W, H, 6, rows, z=b""), damaged),
        ("no IDAT", draw.PNG_MAGIC + hand_png(W, H, 6, rows)[8:33] + chunk(b"IEND", b""), damaged),
        ("a cut chunk after the rows", hand_png(W, H, 6, rows, end=False) + (500).to_bytes(4, "big") + b"tEXt" + b"abc",
         damaged),
        ("a zTXt of 2 MB unpacked after the rows",
         hand_png(W, H, 6, rows, after=chunk(b"zTXt", b"k\0\0" + zlib.compress(bytes(2 * 1024 * 1024)))), damaged),
        ("an animated PNG", hand_png(W, H, 6, rows, before=chunk(b"acTL", (1).to_bytes(4, "big") + bytes(4))),
         "an animated PNG is not read here"),
        ("a 16-bit grey PNG", hand_png(W, H, 0, b"".join(b"\0" + bytes(W * 2) for _ in range(H)), depth=16), "8-bit PNG"),
    ]
    for label, data, words in refused:
        v = verdict(data)
        check(v is not None and v[0] == "bad_draw" and words in v[1], f"layer check refuses: {label} ({v})")
    # memory: the check holds the PNG and about a megabyte, never the decoded layer (here 64 MB of stream past its rows,
    # and a 2,000 x 2,000 layer = 16 MB decoded)
    bomb = hand_png(W, H, 6, b"".join(b"\0" + bytes(W * 4) for _ in range(H)) + bytes(64 * 1024 * 1024))
    big = png_bytes(Image.fromarray(np.zeros((2000, 2000, 4), np.uint8), "RGBA"))
    for label, data, size, want in (("a 64 MB bomb", bomb, (W, H), "bad_draw"), ("a 2,000 x 2,000 layer", big, (2000, 2000), None)):
        tracemalloc.start()
        v = verdict(data, size)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        check((v is None if want is None else v[0] == want) and peak < 4 * 1024 * 1024,
              f"layer check of {label}: {v and v[0]}, its own memory at most {peak // 1024} kB (< 4 MB)")


# ---------------------------------------------------------------- the same crops and page picture as before
def old_picture_part(path, side=1024, quality=88):
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((side, side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def old_crops(path, blocks, w=None, h=None):
    with Image.open(path) as im:
        im = im.convert("RGB")
        scale = (im.width / w if w else 1.0, im.height / h if h else 1.0)
        out = []
        for b in blocks:
            c = translate.crop_block(im, b["bbox"], scale)
            if c is not None:
                buf = io.BytesIO()
                c.save(buf, "PNG")
                out.append(buf.getvalue())
    return out


def same_output_tests():
    d = os.path.join(root, "same")
    os.makedirs(d)
    base = smooth(2600, 2000)
    alpha = Image.fromarray(rng.integers(0, 256, (2000, 2600), dtype=np.uint8), "L")
    pages = {"jpeg_rgb.jpg": (base, "JPEG", {"quality": 90}), "jpeg_l.jpg": (base.convert("L"), "JPEG", {}),
             "jpeg_cmyk.jpg": (base.convert("CMYK"), "JPEG", {}), "png_rgb.png": (base, "PNG", {}),
             "png_l.png": (base.convert("L"), "PNG", {}), "png_1.png": (base.convert("1"), "PNG", {}),
             "png_p.png": (base.convert("P"), "PNG", {}), "png_p_trns.png": (base.convert("P"), "PNG", {"transparency": 7}),
             "png_la.png": (Image.merge("LA", (base.convert("L"), alpha)), "PNG", {}),
             "png_rgba.png": (Image.merge("RGBA", (*base.split(), alpha)), "PNG", {}),
             "png_i16.png": (Image.fromarray((np.asarray(base.convert("L"), np.uint16) * 257)), "PNG", {}),
             "webp_rgb.webp": (base, "WEBP", {"quality": 80}),
             "webp_rgba.webp": (Image.merge("RGBA", (*base.split(), alpha)), "WEBP", {"lossless": True}),
             "gif_p.gif": (base.convert("P"), "GIF", {}), "bmp_rgb.bmp": (base, "BMP", {})}
    blocks = [{"id": 1, "bbox": [100, 100, 900, 700], "src": ""}, {"id": 2, "bbox": [1000, 700, 1025, 715], "src": ""},
              {"id": 3, "bbox": [3000, 3000, 3100, 3100], "src": ""}, {"id": 4, "bbox": [0, 0, 2600, 2000], "src": ""}]
    make = child_make(d)
    for name, (im, fmt, kw) in pages.items():
        path = os.path.join(d, name)
        try:
            im.save(path, fmt, **kw)
        except (OSError, KeyError) as e:
            print(f"note: this Pillow cannot write {name} ({e}); skipped")
            continue
        with Image.open(path) as probe:
            mode = probe.mode
        try:
            want = old_picture_part(path)
        except Exception as e:   # noqa: BLE001 - the old way could not read it either: then neither may the new
            try:
                translate.picture_part(path, make=make)
                check(False, f"the page picture of {name} ({mode}): the old way failed ({e}), the new one did not")
            except Exception:   # noqa: BLE001
                check(True, f"the page picture of {name} ({mode}): fails as before")
            continue
        new_part = base64.b64decode(translate.picture_part(path, make=make)["image_url"]["url"].split(",", 1)[1])
        check(new_part == want, f"the page picture of {name} ({mode}): the same JPEG bytes")
        msgs, ids = translate.read_messages("ja", path, blocks, 1300, 1000, make=make)
        crops = [base64.b64decode(p["image_url"]["url"].split(",", 1)[1]) for p in msgs[1]["content"] if p["type"] == "image_url"]
        check(crops == old_crops(path, blocks, 1300, 1000) and ids == [1, 2, 4],
              f"the reading step's crops of {name}: the same PNG bytes ({len(crops)} crops)")


# ---------------------------------------------------------------- the .cbz as a file, and over HTTP
def cbz_file_tests(jobs):
    jid = "20990101-000001_made-up"
    make_project(jobs, jid, {"001": png_bytes(smooth(500, 700)), "002": png_bytes(smooth(500, 700)),
                             "003": png_bytes(smooth(480, 640))}, drawn=("001",), top_only=("003",))
    frozen_clock()
    want = cbz_in_memory(jobs, jid)
    listing = sorted(os.listdir(jobs.user_dir))
    f, name = jobs.zip_file(jid)
    try:
        check(sorted(os.listdir(jobs.user_dir)) == listing, "the .cbz being sent has no name in the person's folder")
        check(f.tell() == 0 and f.read() == want, f"zip_file: the same bytes as the archive built in memory ({len(want)} B)")
    finally:
        f.close()
    with zipfile.ZipFile(io.BytesIO(want)) as z:
        names = z.namelist()
        flat1 = z.read("001.png")
        plain2 = z.read("002.png")
    with open(jobs.path(jid, "out", "002.png"), "rb") as fh:
        out2 = fh.read()
    check(names == ["001.png", "002.png", "003.png", "ComicInfo.xml"] and plain2 == out2 and flat1 != out2,
          "the archive: three pages in order, a drawn page flattened, an undrawn one as lettered, then ComicInfo.xml")
    check(name == "Made-up-project_en.cbz" or name.endswith("_en.cbz"), f"the download's name: {name}")
    check(fds_into(jobs.user_dir) == [] and sorted(os.listdir(jobs.user_dir)) == listing,
          "after closing: no file and no open file in the person's folder")
    data, _ = jobs.zip_bytes(jid)
    check(data == want, "zip_bytes (tests, small callers): the same bytes")
    # the page and its layers are read only once the export holds its place (a page waiting for its turn holds nothing)
    real_load, seen = draw.load, []

    def spy(chd, page):
        seen.append(picture_gate.GATE.state()[0])
        return real_load(chd, page)
    draw.load = spy
    try:
        f, _ = jobs.zip_file(jid)
        f.close()
    finally:
        draw.load = real_load
    check(seen and all(n == 1 for n in seen), f"the layers are read while the export holds its place ({seen})")
    # a damaged layer: nothing is written into its entry, the page goes in as lettered, once
    bad = "20990101-000004_made-up"
    chd = make_project(jobs, bad, {"001": png_bytes(smooth(300, 200)), "002": png_bytes(smooth(300, 200))}, drawn=("001", "002"))
    with open(draw.part_path(chd, "001", "top"), "r+b") as fh:
        fh.truncate(200)
    f, _ = jobs.zip_file(bad)
    with f, zipfile.ZipFile(f) as z:
        names, first, ok = z.namelist(), z.read("001.png"), z.testzip()
    with open(os.path.join(chd, "out", "001.png"), "rb") as fh:
        check(names == ["001.png", "002.png", "ComicInfo.xml"] and first == fh.read() and ok is None,
              "a damaged layer: that page goes in as lettered, once, and the archive is whole")

    class Broken(io.RawIOBase):
        def writable(self):
            return True

        def write(self, b):
            raise OSError(28, "made-up: no space left")
    try:
        draw.export_page(chd, "002", None, into=Broken)
        check(False, "an error writing the flattened page is raised")
    except OSError:
        check(picture_gate.GATE.state() == (0, 0), "an error writing the flattened page is raised (not taken for a "
              "damaged layer), the place given back")
    # an error half-way: nothing left either
    real = draw.export_page
    calls = []

    def fail_second(chd, page, wait=None, into=None, gone=None):
        calls.append(page)
        if len(calls) == 2:
            raise picture_gate.Busy()
        return real(chd, page, wait, into, gone)
    draw.export_page = fail_second
    try:
        jobs.zip_file(jid, 1.0)
        check(False, "a Busy half-way ends the archive")
    except picture_gate.Busy:
        check(fds_into(jobs.user_dir) == [] and sorted(os.listdir(jobs.user_dir)) == listing,
              "a Busy half-way: the half-made file is closed, nothing left")
    finally:
        draw.export_page = real
    return jid, want


class Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.seen = []

    def emit(self, record):
        self.seen.append(record.getMessage())


async def http_tests(cfg):
    errors = Errors()
    logging.getLogger("aiohttp").addHandler(errors)
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    base = f"http://127.0.0.1:{port}"
    jobs = app["jobs_for"]("local")
    try:
        jid, want = await asyncio.to_thread(cbz_file_tests, jobs)
        url = f"{base}/api/projects/{jid}/download"
        async with aiohttp.ClientSession() as s:
            async with s.get(url) as r:
                body = await r.read()
                check(r.status == 200 and body == want and r.headers.get("Content-Type") == "application/vnd.comicbook+zip"
                      and int(r.headers.get("Content-Length", -1)) == len(want)
                      and "filename*=UTF-8''" in r.headers.get("Content-Disposition", ""),
                      "GET …/download: 200, the same .cbz bytes, its type, length and name")
            async with s.get(url, headers={"Origin": "http://other.example"}) as r:
                await r.read()
                check(r.status == 200 and r.headers.get("Access-Control-Allow-Origin") == "http://other.example",
                      "the streamed download carries the CORS header for an allowed origin")
            async with s.get(f"{base}/api/projects/20990101-000009_none/download") as r:
                e = await r.json()
                closed = await asyncio.to_thread(waits_for, lambda: fds_into(jobs.user_dir) == [], 5)
                check(r.status == 404 and "error" in e and closed, "no such project: 404; no file left open by the downloads")
            # the gate taken: the drawn project's download waits WAIT s, then 503 busy; an undrawn one is sent at once
            plain = "20990101-000002_made-up"
            await asyncio.to_thread(make_project, jobs, plain, {"001": png_bytes(smooth(300, 400))})
            old_wait = picture_gate.WAIT
            picture_gate.WAIT = 0.4
            try:
                with picture_gate.held():
                    t0 = time.monotonic()
                    async with s.get(url) as r:
                        e = await r.json()
                        took = time.monotonic() - t0
                        check(r.status == 503 and e == {"error": picture_gate.BUSY, "code": "busy"}
                              and r.headers.get("Retry-After") == "5" and took >= 0.35,
                              f"the gate taken: 503 busy with Retry-After after {took:.2f} s")
                    async with s.get(f"{base}/api/projects/{plain}/download") as r:
                        check(r.status == 200 and len(await r.read()) > 0, "…a project without a drawing is sent at once")
                closed = await asyncio.to_thread(waits_for, lambda: fds_into(jobs.user_dir) == [], 5)
                check(closed, "after the 503 and the download: no open file in the person's folder")
                async with s.get(url) as r:
                    check(r.status == 200 and await r.read() == want, "the gate free again: 200, the same bytes")
                # a download the browser opened (a link, which cannot show a 503's sentence) waits its turn however
                # long it takes; and while more downloads wait than asyncio's shared pool has threads, the other routes
                # still answer at once (the downloads wait in threads of their own)
                taken, release = threading.Event(), threading.Event()

                def hold():
                    with picture_gate.held():
                        taken.set()
                        release.wait(30)

                holder = threading.Thread(target=hold)
                holder.start()
                await asyncio.to_thread(taken.wait, 5)

                async def fetch(u, headers=None):
                    async with s.get(u, headers=headers) as r:
                        return r.status, await r.read()

                n = (os.cpu_count() or 1) + 4 + 2   # more than asyncio's shared pool has threads
                nav = [asyncio.create_task(fetch(url, {"Sec-Fetch-Mode": "navigate"})) for _ in range(n)]
                async with s.post(f"{base}/api/projects/{jid}/download-ticket", json={}) as r:
                    by_ticket = asyncio.create_task(fetch(base + (await r.json())["url"]))
                by_link = asyncio.create_task(fetch(url + "?link=1"))   # the page's own link (WebKit: no Sec-Fetch-Mode)
                await asyncio.sleep(3 * picture_gate.WAIT)
                waiting = not any(t.done() for t in nav) and not by_ticket.done() and not by_link.done()
                t0 = time.monotonic()
                async with s.get(f"{base}/api/projects") as r:
                    listed = r.status == 200 and len((await r.json())["jobs"]) >= 2
                quick = time.monotonic() - t0
                release.set()
                await asyncio.to_thread(holder.join, 10)
                got = await asyncio.gather(*nav, by_ticket, by_link)
                check(waiting and all(g == (200, want) for g in got),
                      f"{n} downloads opened by the browser, one by a ticket and one by the page's ?link=1 wait past the 503's wait, then all 200 with the same bytes")
                check(listed and quick < 2.0,
                      f"…while they wait, the project list answers at once ({quick:.2f} s): they hold no thread of the shared pool")
                closed = await asyncio.to_thread(waits_for, lambda: fds_into(jobs.user_dir) == [], 5)
                check(closed and picture_gate.GATE.state() == (0, 0), "…afterwards no open file, and the gate is free")
                # clients that go away while their downloads wait (aiohttp does not cancel the route): eight links left
                # at a busy gate make nothing — the four in line never start, the four waiting for a place stop
                flats, real_flat = [], draw._flat_canvas

                def counted(*a, **k):
                    flats.append(1)
                    return real_flat(*a, **k)

                taken, release = threading.Event(), threading.Event()
                holder = threading.Thread(target=hold)
                holder.start()
                await asyncio.to_thread(taken.wait, 5)
                draw._flat_canvas = counted
                try:
                    conns = []
                    for _ in range(8):
                        _rd, wr = await asyncio.open_connection("127.0.0.1", port)
                        wr.write(f"GET /api/projects/{jid}/download?link=1 HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                        await wr.drain()
                        conns.append(wr)
                    await asyncio.sleep(1.0)
                    queued = picture_gate.GATE.state()
                    for wr in conns:
                        wr.transport.abort()
                    await asyncio.sleep(3 * server.WATCH_SECONDS + 2 * picture_gate.LOOK)
                    release.set()
                    await asyncio.to_thread(holder.join, 10)
                    idle = await asyncio.to_thread(
                        waits_for, lambda: picture_gate.GATE.state() == (0, 0) and fds_into(jobs.user_dir) == [], 5)
                    await asyncio.sleep(1.0)   # a build that had gone on would flatten now
                finally:
                    draw._flat_canvas = real_flat
                check(queued == (1, server.DOWNLOAD_THREADS) and idle and flats == [],
                      f"eight links left at a busy gate (waiting there: {queued[1]}): nothing flattened ({len(flats)} pages), "
                      "no file open, the gate free")
                async with s.get(url + "?link=1") as r:
                    check(r.status == 200 and await r.read() == want, "…and the next download of the project is whole")
            finally:
                picture_gate.WAIT = old_wait
        # the client goes away half-way through a big archive
        bigid = "20990101-000003_made-up"
        pics = {f"{i:03d}": png_bytes(noise(2500, 2000), compress_level=0) for i in range(1, 4)}
        await asyncio.to_thread(make_project, jobs, bigid, pics)
        listing = sorted(os.listdir(jobs.user_dir))
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(f"GET /api/projects/{bigid}/download HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
        await writer.drain()
        got = b""
        while len(got) < 256 * 1024:
            piece = await reader.read(65536)
            if not piece:
                break
            got += piece
        head = got.split(b"\r\n\r\n", 1)[0].decode("latin-1")
        length = int([ln.split(":", 1)[1] for ln in head.split("\r\n") if ln.lower().startswith("content-length")][0])
        open_mid = len(fds_into(jobs.user_dir))
        writer.transport.abort()
        gone = await asyncio.to_thread(waits_for, lambda: fds_into(jobs.user_dir) == [], 10)
        check(head.startswith("HTTP/1.1 200") and length > 32 * 1024 * 1024 and len(got) < length
              and (open_mid == 1 or not LINUX),
              f"a client that leaves half-way ({len(got) // 1024} kB of {length // 1024} kB, the file open meanwhile)")
        check(gone and sorted(os.listdir(jobs.user_dir)) == listing,
              "…the file is closed and nothing is left in the person's folder")
        check(errors.seen == [], f"…and the server logs no error for it ({errors.seen[:2]})")
        async with aiohttp.ClientSession() as s:
            async with s.get(f"{base}/api/projects/{plain}/download") as r:
                check(r.status == 200, "the server answers as before after the aborted download")
        check(picture_gate.GATE.state() == (0, 0), "the gate is free at the end")
    finally:
        await runner.cleanup()


def main():
    gate_tests()
    steps_tests()
    layer_check_tests()
    same_output_tests()
    fake = FakeLLM().start()
    try:
        cfg = make_cfg(root, fake.url, server={"cors_origins": ["http://other.example"]})
        asyncio.run(http_tests(cfg))
    finally:
        time.time = REAL_TIME
        fake.stop()
        shutil.rmtree(os.path.join(root, "same"), ignore_errors=True)
    check.done()


if __name__ == "__main__":
    main()
