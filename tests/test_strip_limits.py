# SPDX-License-Identifier: AGPL-3.0-only
"""The bounds of the strip cut (strips.py, strip_cut.py, jobs.py). The cut runs in a child process of its own with a
memory and a time limit and writes only into src_cut/, so a child that fails, runs out of memory or time, or is stopped
leaves src/ exactly as it was; a cut that finished is recorded first, then put in place by renames that a later run
completes. A strip is at most limits.max_strip_width wide (strip: true wider is refused at create with no project left; a
guess takes such pictures as pages); every picture is within the pixel limit, also once scaled to the strip's width
(checked before scaling); a strip picture over the pixel limit is refused at upload by jobs.create and by
POST /api/projects, with no project left; the rows are measured a band at a time.
Made-up pictures only; no model, no GPU. Usage: <python> tests/test_strip_limits.py"""
import asyncio
import io
import json
import os
import shutil
import struct
import sys
import threading
import time
import tracemalloc
import zlib

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, tmp_root, wait_for  # noqa: E402
from transapp import config, strip_cut, strips  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("striplim_")
rng = np.random.default_rng(11)


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def slices(width, n, h, gap=40):
    """n made-up slices width x h: a frame and a few lines on white, a plain gap at the bottom of each (no comic)."""
    out = []
    for i in range(n):
        im = Image.new("RGB", (width, h), "white")
        d = ImageDraw.Draw(im)
        d.rectangle([8, 8, width - 8, h - gap], outline="black", width=5)
        for y in range(30, h - gap - 20, 97):
            d.line([20, y, width - 20, y + 7 * (i + 1)], fill=(40 * i % 255, 90, 160), width=3)
        out.append(im)
    return out


def folder(name, pictures):
    d = os.path.join(root, name, "src")
    os.makedirs(d)
    for i, im in enumerate(pictures, 1):
        im.save(os.path.join(d, f"{i:03d}.png"))
    return d


def snapshot(d):
    return {f: open(os.path.join(d, f), "rb").read() for f in sorted(os.listdir(d))}


def refused(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return ""


def png_1bit(w, h):
    """A black-and-white PNG w x h written chunk by chunk (no picture of that size is ever held in memory)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    z, row, parts = zlib.compressobj(9), b"\0" * (1 + (w + 7) // 8), []
    for y in range(0, h, 4096):
        parts.append(z.compress(row * min(4096, h - y)))
    parts.append(z.flush())
    raw = b"".join(parts)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 1, 0, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


# ---- the width cap and the pixel limits in the cut itself (from the pictures' headers, before anything is decoded)
check(strips.is_strip([(3200, 1000)] * 3, 3.0) and not strips.is_strip([(3200, 1000)] * 3, 3.0, 3000)
      and strips.is_strip([(3000, 1000)] * 3, 3.0, 3000), "is_strip: wider than max_width = pages; at the width itself a strip")
check(strips.strip_width([800, 800, 1600]) == 800 and strips.strip_width([]) == 0, "strip_width: the commonest width")
wide = folder("wide", slices(3200, 3, 500))
before = snapshot(wide)
work = os.path.join(root, "wide", "src_cut")
msg = refused(lambda: strips.cut_into(wide, work, max_width=3000))
check(msg == strips.too_wide(3200, 3000) and "3200 px wide" in msg and not os.path.exists(work) and snapshot(wide) == before,
      f"a strip wider than max_width is refused before anything is written ({msg})")
odd = folder("scaled", slices(800, 3, 400))
Image.new("RGB", (10, 20000), "white").save(os.path.join(odd, "004.png"))   # 0.2 MP; at 800 px wide 1,280 MP
work = os.path.join(root, "scaled", "src_cut")
msg = refused(lambda: strips.cut_into(odd, work, mp=64))
check(msg == "004.png is 10 px wide: scaled to the strip's width of 800 px it would have more than 64 megapixels "
             "(cut a long strip into parts)" and not os.path.exists(work),
      f"a picture that would pass the pixel limit once scaled to the strip's width: refused before it is scaled ({msg})")
os.remove(os.path.join(odd, "004.png"))
slices(400, 1, 1000)[0].save(os.path.join(odd, "004.png"))   # 0.4 MP; at 800 px wide 1.6 MP
msg = refused(lambda: strips.cut_into(odd, work, mp=1))
check(msg.startswith("004.png is 400 px wide: scaled to the strip's width of 800 px it would have more than 1 megapixels")
      and not os.path.exists(work), f"the same with a limit the picture itself keeps (0.4 of 1 MP): refused ({msg})")
check(strips.cut_into(odd, work, mp=2)["pieces"] >= 1 and len(os.listdir(work)) >= 1,
      "the same pictures under a pixel limit the scaled picture fits (1.6 of 2 MP): cut")
shutil.rmtree(work)
needle = png_1bit(16, 760000)   # 12.2 MP in a few kB: within the page limit as it is
NEEDLE = ("003.png is 16 px wide: scaled to the strip's width of 800 px it would have more than 64 megapixels "
          "(cut a long strip into parts)")
thin = folder("needle", slices(800, 2, 4000))
with open(os.path.join(thin, "003.png"), "wb") as f:
    f.write(needle)
work = os.path.join(root, "needle", "src_cut")
msg = refused(lambda: strips.cut_into(thin, work))
check(msg == NEEDLE and not os.path.exists(work) and strips.not_cut([("003.png", (16, 760000)), ("001.png", (800, 4000)),
                                                                     ("002.png", (800, 4000))], 64) == NEEDLE,
      f"two 800-wide pages and a 16 x 760,000 picture (800 x 38,000,000 once scaled): refused from the sizes ({msg})")
big = folder("big", slices(800, 3, 400))
with open(os.path.join(big, "004.png"), "wb") as f:
    f.write(png_1bit(800, 90000))   # 72 MP in a few kB: a file put into the folder by hand
work = os.path.join(root, "big", "src_cut")
msg = refused(lambda: strips.cut_into(big, work))
check(msg == "004.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)"
      and not os.path.exists(work), f"the cut checks every picture against the pixel limit again ({msg})")
with open(os.path.join(big, "005.png"), "wb") as f:
    f.write(b"not a picture")
os.remove(os.path.join(big, "004.png"))
msg = refused(lambda: strips.cut_into(big, work))
check(msg == "005.png is not a picture file", f"a file that does not open: its name only, no library text ({msg})")

# ---- the rows are measured and held a band at a time (numpy's own allocations, as tracemalloc sees them)
W = 600
arr = rng.integers(0, 256, (int(strips.HARD_RATIO * W), W, 3), dtype=np.uint8)
tracemalloc.start()
strips.find_cut(arr, W)
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
check(peak < arr.nbytes, f"find_cut: no float copy of the whole window ({peak // 1024} KB for a {arr.nbytes // 1024} KB window)")
tall = folder("tall", slices(W, 3, 8000))
tracemalloc.start()
info = strips.cut_into(tall, os.path.join(root, "tall", "src_cut"))
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
bound = 2 * (int(strips.HARD_RATIO * W) + 2 * strips.BAND) * W * 3 + strips.BAND * W * 3 * 4 * 2
check(info["pieces"] >= 8 and peak < bound and peak < W * 8000 * 3,
      f"cut_into holds about HARD_RATIO x width rows, never a whole slice as an array ({peak // 1024} KB; a slice is "
      f"{W * 8000 * 3 // 1024} KB)")

# ---- the child process: the same pieces as the cut in this process; isolated, without the app's secrets
same = folder("same", slices(W, 4, 1500))
ref = os.path.join(root, "same_ref")
shutil.copytree(same, os.path.join(ref, "src"))
want = strips.recut(os.path.join(ref, "src"), os.path.join(ref, "src_orig"))
work = os.path.join(root, "same", "src_cut")
ans = strip_cut.run(same, work, {"max_pages": 300, "mp": 64, "max_width": 3000, "memory_mb": strip_cut.MEMORY_MB})
check(ans["ok"] == want and snapshot(work) == snapshot(os.path.join(ref, "src")) and len(snapshot(same)) == 4,
      f"the child cuts into src_cut/ exactly what the cut in this process gives; src/ untouched ({ans['ok']})")
check(not ans.get("peak") or ans["peak"]["rss_mb"] > 0, f"the child reports its peak memory ({ans.get('peak')})")
seen = {}
real_popen = strip_cut.subprocess.Popen
os.environ["TRANSAPP_SERVER_TOKEN"] = "made-up-token"


def fake_popen(cmd, **kw):
    seen.update(cmd=cmd, env=kw.get("env"))
    raise OSError("made-up: no process started")


strip_cut.subprocess.Popen = fake_popen
try:
    refused(lambda: strip_cut.run(same, os.path.join(root, "nope"), {"max_pages": 3, "mp": 64}))
except OSError:
    pass
finally:
    strip_cut.subprocess.Popen = real_popen
    os.environ.pop("TRANSAPP_SERVER_TOKEN", None)
check(seen.get("cmd", [None])[:2] == [sys.executable, "-I"] and "TRANSAPP_SERVER_TOKEN" not in (seen.get("env") or {"x": 1})
      and seen["env"].get("OPENBLAS_NUM_THREADS") == "1", "the child: this interpreter in isolated mode, no API token")
started = []
stop_now = [False]
work = os.path.join(root, "same", "stopped_cut")


def on_start(p):
    started.append(p)
    stop_now[0] = True   # the project is stopped the moment its child has started


try:
    strip_cut.run(same, work, {"max_pages": 300, "mp": 64}, stop=lambda: stop_now[0], started=on_start)
    got = "ran"
except strip_cut.Stopped:
    got = "stopped"
check(got == "stopped" and started and started[0].poll() is not None and not os.path.exists(work),
      "stopped while cutting: the child is ended, its folder removed")
with strip_cut._one:   # another project's cut holds the one slot: this one waits, and can be stopped while it waits
    t0 = time.time()
    started.clear()
    try:
        strip_cut.run(same, work, {"max_pages": 300, "mp": 64}, stop=lambda: time.time() - t0 > 0.6, started=on_start)
        got = "ran"
    except strip_cut.Stopped:
        got = "stopped"
check(got == "stopped" and not started, "one cut at a time; a waiting cut that is stopped starts no child")

# ---- through the project: out of memory, out of time -> one plain sentence, src/ exactly as before
fake = FakeLLM().start()


def jobs_with(**limits):
    cfg = make_cfg(os.path.join(root, "j" + str(len(made_jobs))), fake.url, limits={"max_pages": 300, **limits})
    gate = Gate(cfg)
    j = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: None, log=lambda *a: None)
    j.poll = 0.1
    made_jobs.append(j)
    return j


made_jobs = []
heavy = [png(im) for im in slices(2000, 3, 12000)]   # 24 MP each: decoding one needs about 96 MB
ups = [(f"{i}.png", b) for i, b in enumerate(heavy, 1)]


def failed_cleanly(jobs, jid, sentence, label):
    ok = wait_for(lambda: jobs.read(jid)["state"] in ("failed", "done"), 120)
    job = jobs.read(jid)
    src = jobs.path(jid, "src")
    err = job.get("error", "")
    check(ok and job["state"] == "failed" and err == sentence, f"{label}: the project fails with the plain sentence ({err})")
    check(snapshot(src) == {f"{i:03d}.png": b for i, b in enumerate(heavy, 1)} and not os.path.exists(jobs.path(jid, "src_cut"))
          and not os.path.exists(jobs.path(jid, "src_orig")) and "strip_cut" not in job,
          f"{label}: src/ exactly as uploaded, no src_cut/ or src_orig/ left, no cut recorded")
    check(not any(w in err for w in ("Traceback", "Error", "File \"", root)), f"{label}: no traceback or path in the error")


try:
    import resource  # noqa: F401
    has_limit = True
except ImportError:
    has_limit = False
if has_limit:
    floor = strip_cut.run(same, os.path.join(root, "floor_cut"), {"max_pages": 300, "mp": 64})["peak"]
    shutil.rmtree(os.path.join(root, "floor_cut"))
    jobs = jobs_with(strip_cut_mb=floor["vm_mb"] + 40)   # room for the interpreter and its libraries, not for a 24 MP picture
    jid = jobs.create("oom", [], ups, {"src": "ko", "dst": "en", "strip": True})
    failed_cleanly(jobs, jid, strip_cut.TOO_LARGE, "a child over its memory limit")
else:
    check(True, "no RLIMIT_AS on this platform: the memory limit is not set (the time limit still is)")
jobs = jobs_with(strip_cut_seconds=0.05)
jid = jobs.create("slow", [], ups, {"src": "ko", "dst": "en", "strip": True})
failed_cleanly(jobs, jid, strip_cut.TOO_SLOW.format(0.05), "a child over its time limit")
check(strip_cut.TOO_SLOW.format(0.05) == "cutting the strip into pages took longer than 0.05 seconds; split the project or "
      "send it as pages", "the time sentence")
jobs.strip_seconds = strip_cut.SECONDS
jobs.resume(jid)
check(wait_for(lambda: jobs.read(jid)["state"] in ("failed", "done"), 120) and jobs.read(jid)["state"] == "done"
      and jobs.read(jid)["strip_cut"]["from"] == 3 and len(os.listdir(jobs.path(jid, "src_orig"))) == 3
      and not os.path.exists(jobs.path(jid, "src_cut")), "the same project with time enough: cut and done")

# ---- the width cap through jobs.create: strip: true refused (no project left); a guess takes them as pages
jobs = jobs_with()
wide_ups = [(f"{i}.png", png(im)) for i, im in enumerate(slices(3200, 3, 900), 1)]
before = sorted(os.listdir(jobs.dir))
msg = refused(lambda: jobs.create("too wide", [], wide_ups, {"src": "ko", "dst": "en", "strip": True}))
check(msg == strips.too_wide(3200, 3000) and sorted(os.listdir(jobs.dir)) == before,
      f"strip: true for 3,200-px pictures: refused at create, no project folder left ({msg})")
jid = jobs.create("wide pages", [], wide_ups, {"src": "ko", "dst": "en"})
check(jobs.read(jid)["options"]["strip"] is False and wait_for(lambda: jobs.read(jid)["state"] == "done", 120)
      and jobs.pages(jid) == ["001", "002", "003"] and "strip_cut" not in jobs.read(jid),
      "left out: three flat 3,200-px slices (a strip by shape) are taken as pages, not cut")
ok_ups = [(f"{i}.png", png(im)) for i, im in enumerate(slices(3000, 3, 900), 1)]
jid = jobs.create("at the cap", [], ok_ups, {"src": "ko", "dst": "en"})
check(jobs.read(jid)["options"]["strip"] is True and wait_for(lambda: jobs.read(jid)["state"] == "done", 120)
      and jobs.read(jid)["strip_cut"]["width"] == 3000, "three flat 3,000-px slices: a strip, cut")
jid = jobs.create("wider later", [], ok_ups, {"src": "ko", "dst": "en", "strip": True}, queue=False)
for i, (_n, data) in enumerate(wide_ups, 1):   # pictures that came after the check at create (as from a link)
    with open(jobs.path(jid, "src", f"{i:03d}.png"), "wb") as f:
        f.write(data)
before = snapshot(jobs.path(jid, "src"))
jobs.run_now(jid)
job = jobs.read(jid)
check(job["state"] == "failed" and job["error"] == strips.too_wide(3200, 3000) and snapshot(jobs.path(jid, "src")) == before
      and not os.path.exists(jobs.path(jid, "src_cut")) and not os.path.exists(jobs.path(jid, "src_orig")),
      f"strip: true with pictures wider than the cap that came after create: the cut refuses them itself ({job.get('error')})")

# ---- two 800-wide pages and a 16 x 760,000 picture: strip: true refused at create; the guess takes them as pages
needle_ups = [(f"{i}.png", png(im)) for i, im in enumerate(slices(800, 2, 4000), 1)] + [("3.png", needle)]
check(strips.is_strip([(800, 4000), (800, 4000), (16, 760000)], 3.0), "(the three pictures are a strip by shape alone)")
before = sorted(os.listdir(jobs.dir))
msg = refused(lambda: jobs.create("needle", [], needle_ups, {"src": "ko", "dst": "en", "strip": True}))
check(msg == NEEDLE and sorted(os.listdir(jobs.dir)) == before,
      f"strip: true for them: refused at create with the sentence, no project folder left ({msg})")
jid = jobs.create("needle guessed", [], needle_ups, {"src": "ko", "dst": "en"}, queue=False)
before = snapshot(jobs.path(jid, "src"))
jobs._cut_strip(jid)
job = jobs.read(jid)
check(job["options"]["strip"] is False and job["reader"]["strip"] is False and "strip_cut" not in job
      and snapshot(jobs.path(jid, "src")) == before and not os.path.exists(jobs.path(jid, "src_orig")),
      "left out: the guess takes them as three pages; nothing is cut")
jid = jobs.create("needle later", [], ok_ups[:2], {"src": "ko", "dst": "en", "strip": True}, queue=False)
os.remove(jobs.path(jid, "src", "001.png"))
os.remove(jobs.path(jid, "src", "002.png"))
for i, (_n, data) in enumerate(needle_ups, 1):   # pictures that came after the check at create (as from a link)
    with open(jobs.path(jid, "src", f"{i:03d}.png"), "wb") as f:
        f.write(data)
before = snapshot(jobs.path(jid, "src"))
jobs.run_now(jid)
job = jobs.read(jid)
check(job["state"] == "failed" and job["error"] == NEEDLE and snapshot(jobs.path(jid, "src")) == before
      and not os.path.exists(jobs.path(jid, "src_cut")) and not os.path.exists(jobs.path(jid, "src_orig")),
      f"strip: true when they came after create: the cut in its own process refuses them, src/ as it was ({job.get('error')})")

# ---- the 512-megapixel strip: refused at upload with the pixel sentence, no project left
tall_png = png_1bit(800, 640000)
check(len(tall_png) < 400_000, f"the made-up 800 x 640,000 strip is small on disk ({len(tall_png) // 1024} KB)")
want_mp = "tall.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)"
before = sorted(os.listdir(jobs.dir))
msg = refused(lambda: jobs.create("tall", [], [("tall.png", tall_png)], {"src": "ko", "dst": "en", "strip": True}))
check(msg == "could not read the files: " + want_mp and sorted(os.listdir(jobs.dir)) == before,
      f"jobs.create: refused with the pixel sentence, no project folder left ({msg})")


async def through_http():
    import aiohttp
    from aiohttp import web
    from transapp import server
    cfg = make_cfg(os.path.join(root, "http"), fake.url, limits={"max_pages": 300})
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    projects = os.path.join(config.user_dir(cfg), "projects")
    try:
        async with aiohttp.ClientSession() as s:
            fd = aiohttp.FormData(default_to_multipart=True)
            fd.add_field("title", "tall")
            fd.add_field("urls", "")
            fd.add_field("options", json.dumps({"src": "ko", "dst": "en", "strip": True}))
            fd.add_field("pages", tall_png, filename="tall.png", content_type="application/octet-stream")
            async with s.post(f"http://127.0.0.1:{port}/api/projects", data=fd) as r:
                body = await r.json()
            left = os.listdir(projects)   # (the app makes the folder at its start: a wrong path fails here)
            check(r.status == 400 and body == {"error": want_mp} and left == [],
                  f"POST /api/projects: 400 with the pixel sentence, no project folder ({r.status} {body} {left})")
            fd = aiohttp.FormData(default_to_multipart=True)
            fd.add_field("options", json.dumps({"src": "ko", "dst": "en", "strip": True}))
            for name, data in wide_ups:
                fd.add_field("pages", data, filename=name, content_type="application/octet-stream")
            async with s.post(f"http://127.0.0.1:{port}/api/projects", data=fd) as r:
                body = await r.json()
            left = os.listdir(projects)
            check(r.status == 400 and body == {"error": strips.too_wide(3200, 3000)} and left == [],
                  f"POST /api/projects: strip: true for a too-wide strip: 400, no project folder ({r.status} {body})")
            fd = aiohttp.FormData(default_to_multipart=True)
            fd.add_field("options", json.dumps({"src": "ko", "dst": "en", "strip": True}))
            for name, data in needle_ups:
                fd.add_field("pages", data, filename=name, content_type="application/octet-stream")
            async with s.post(f"http://127.0.0.1:{port}/api/projects", data=fd) as r:
                body = await r.json()
            left = os.listdir(projects)
            check(r.status == 400 and body == {"error": NEEDLE} and left == [],
                  f"POST /api/projects: strip: true for two 800-wide pages and a 16 x 760,000 picture: 400, no project "
                  f"folder ({r.status} {body})")
    finally:
        await runner.cleanup()   # (its clean-up stops the app's project runners)


asyncio.run(through_http())

# ---- a cut broken off by a stop of the app: put right by the next run, never by removing a picture
jobs = jobs_with()
jid = jobs.create("broken off", [], ok_ups, {"src": "ko", "dst": "en"}, queue=False)
os.makedirs(jobs.path(jid, "src_cut"))
with open(jobs.path(jid, "src_cut", "001.png"), "wb") as f:
    f.write(b"half a piece")
jobs.run_now(jid)
job = jobs.read(jid)
check(job["state"] == "done" and job["strip_cut"]["from"] == 3 and not os.path.exists(jobs.path(jid, "src_cut"))
      and sorted(os.listdir(jobs.path(jid, "src_orig"))) == ["001.png", "002.png", "003.png"],
      "a src_cut/ left by a cut that was broken off is removed and the strip cut again")
jid = jobs.create("recorded, not in place", [], ok_ups, {"src": "ko", "dst": "en"}, queue=False)
info = strips.cut_into(jobs.path(jid, "src"), jobs.path(jid, "src_cut"))
jobs._set(jid, strip_cut=info)   # the app stopped right after recording the cut, before the renames
pieces = snapshot(jobs.path(jid, "src_cut"))
jobs.run_now(jid)
check(jobs.read(jid)["state"] == "done" and snapshot(jobs.path(jid, "src")) == pieces
      and snapshot(jobs.path(jid, "src_orig")) == {f"{i:03d}.png": b for i, (_n, b) in enumerate(ok_ups, 1)},
      "a cut recorded but not yet in place is put in place by the next run (pieces in src/, the pictures in src_orig/)")
jid = jobs.create("old leftovers", [], ok_ups, {"src": "ko", "dst": "en"}, queue=False)
os.makedirs(jobs.path(jid, "src_orig"))
with open(jobs.path(jid, "src_orig", "009.png"), "wb") as f:
    f.write(png(Image.new("RGB", (3000, 900), "white")))
before = snapshot(jobs.path(jid, "src"))
jobs.run_now(jid)
check(jobs.read(jid)["state"] == "failed"
      and jobs.read(jid)["error"] == "an earlier cut of this strip was broken off; make the project again from its pictures"
      and snapshot(jobs.path(jid, "src")) == before and os.listdir(jobs.path(jid, "src_orig")) == ["009.png"],
      "pictures in src_orig/ with no cut recorded: nothing is moved or removed, the project says why")
# every kind of page a project takes is part of the cut: a .gif slice is joined with the others and kept in src_orig/,
# and src/ holds only the pieces (no slice left over under a piece's number)
jid = jobs.create("with a gif", [], ok_ups, {"src": "ko", "dst": "en"}, queue=False)
Image.new("RGB", (3000, 900), "white").save(jobs.path(jid, "src", "004.gif"))
jobs.run_now(jid)
job = jobs.read(jid)
check(job["state"] == "done" and job["strip_cut"]["from"] == 4
      and "004.gif" in os.listdir(jobs.path(jid, "src_orig"))
      and all(n.endswith(".png") for n in os.listdir(jobs.path(jid, "src"))),
      "a .gif slice is cut with the others: kept in src_orig/, only pieces in src/")

for j in made_jobs:
    j.shutdown()
# ---- the strip code opens a picture only as one of the page formats: a PostScript file named .png in a strip's
# folder (put there by hand) is "not a picture file", and no decoder is asked to read it
_ps_dir = os.path.join(root, "ps_strip")
os.makedirs(_ps_dir)
with open(os.path.join(_ps_dir, "001.png"), "wb") as f:
    f.write(b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 800 4000\nnewpath 0 0 moveto 800 4000 lineto stroke\nshowpage\n")
try:
    strips._sizes(_ps_dir, ["001.png"], 64)
    check(False, "the strip code refuses a PostScript file named .png")
except strips.Refused as e:
    check(str(e) == "001.png is not a picture file", f"the strip code refuses a PostScript file named .png ({e})")

fake.stop()
check.done()
