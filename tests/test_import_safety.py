# SPDX-License-Identifier: AGPL-3.0-only
"""What the server's own process reads of an uploaded file, and how a decode is held to its limits.

The process that takes uploads (in the hosted job, the one that holds the keys) reads only a file's structure, within
fixed budgets: a zip's entry count from its end record before zipfile reads the directory; a TIFF's directories and an
EXIF block by readers of their own (memory measured with tracemalloc); an epub's XML through expat, with entities and
internal DTD subsets refused in any encoding, the spine cut short and each spine file parsed once. The decode child reads
the pixels: the comic check's measures (also in a project's run, with this process's own measure switched off), and a
page kept as it was; a JPEG page is measured from a reduced decode. The decode's turn: a wait with a deadline (busy), a
stop, a CPU limit, the child ending with its parent; the create route's own threads, its 503 busy and the stop of an
upload whose client went away. A rar / 7z is read once for the check and the save; an entry of unknown size is held to the
page limit. A JPEG's own tag loaders (the dpi from EXIF, an MPO's index) do not run in Pillow's open, and its EXIF loader
(an AVIF's at its open) is held to a budget, measured in children under a memory limit; a page the decode child made that
cannot be moved in gives the page's sentence; the translate step's picture and crops are made only by the decode child
(a call without it is refused), byte for byte the same, and only checked files of its are read;
an epub's XML has one budget, few blank spine files and a Stop; libarchive is only looked up here and loaded in the
child, whose cause stays in the log; the CPU limit counts every processor. Made-up files only.
Usage: <python> tests/test_import_safety.py
"""
import asyncio
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import tracemalloc
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import download, looks, pageimport, picture_gate  # noqa: E402

check = Check()
root = tmp_root("importsafety_")
TREE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MB = 1024 * 1024
RED, GREEN = (255, 0, 0), (0, 255, 0)


def quiet(*_a, **_k):
    pass


def section(title, fn):
    """One group of checks; an error inside it (a tree without the rule) fails that group, not the file."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(False, f"{title}: {type(e).__name__}: {str(e)[:300]}")


def fresh(name):
    d = os.path.join(root, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def refused(fn):
    """The sentence of the ValueError fn raises, or None when it raises none."""
    try:
        fn()
    except ValueError as e:
        return str(e)
    return None


def png(color=(30, 60, 90), w=40, h=60, mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def write(name, data):
    p = os.path.join(root, name)
    with open(p, "wb") as f:
        f.write(data)
    return p


def peak(fn):
    """(fn's result, the most memory Python objects held while it ran, in bytes)."""
    tracemalloc.start()
    try:
        r = fn()
        return r, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


class Children(object):
    """Records every process pageimport starts."""
    def __init__(self):
        self.real, self.started = pageimport.subprocess.Popen, []

    def __enter__(self):
        def popen(*a, **kw):
            p = self.real(*a, **kw)
            self.started.append(p)
            return p
        pageimport.subprocess.Popen = popen
        return self

    def __exit__(self, *exc):
        pageimport.subprocess.Popen = self.real
        return False


class Zips(object):
    """Counts the zipfile.ZipFile objects made while it is on."""
    def __init__(self):
        self.real, self.made = zipfile.ZipFile, 0

    def __enter__(self):
        me = self

        class Counted(self.real):
            def __init__(self, *a, **kw):
                me.made += 1
                super().__init__(*a, **kw)
        zipfile.ZipFile = Counted
        return self

    def __exit__(self, *exc):
        zipfile.ZipFile = self.real
        return False


P = png()


# ---------------------------------------------------------------- a zip's entry count, before zipfile reads it
def zip_of(files, extra=0):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for n, blob in files.items():
            z.writestr(n, blob)
        for i in range(extra):
            z.writestr(f"x/{i:06d}.txt", b"x")
    return buf.getvalue()


def as_zip64(data):
    """The same zip with a zip64 end record and its locator naming the count; the old record says 0xFFFF."""
    at = data.rfind(b"PK\x05\x06")
    _sig, _d, _dcd, n_disk, n_all, size_cd, off_cd, _c = struct.unpack("<4s4H2LH", data[at:at + 22])
    rec64 = struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, n_disk, n_all, size_cd, off_cd)
    loc = struct.pack("<4sLQL", b"PK\x06\x07", 0, at, 1)
    end = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
    return data[:at] + rec64 + loc + end


def lying(data, says):
    """The same zip whose end record gives `says` entries (the directory itself is unchanged)."""
    at = data.rfind(b"PK\x05\x06")
    b = bytearray(data)
    struct.pack_into("<HH", b, at + 8, says, says)
    return bytes(b)


def zip_count():
    cap = download.archive_limits()[1]
    big = zip_of({"001.png": P}, extra=cap)
    up = fresh("zc_up")
    with Zips() as zs:
        got = refused(lambda: download.check_uploads([("a.cbz", big)], 300, up))
    check(got and "too many entries" in got and zs.made == 0,
          f"a .cbz of {cap + 1} entries is refused from its end record, before zipfile reads its directory "
          f"({got}; {zs.made} ZipFile)")
    small = zip_of({"001.png": P}, extra=50)
    for label, data in (("its end record says 10", lying(small, 10)), ("zip64", as_zip64(small))):
        with Zips() as zs:
            got = refused(lambda: download.extract_zip(io.BytesIO(data), fresh("zc_d"), 0, 300, "a.cbz", max_entries=50))
        check(got and "too many entries" in got and zs.made == 0,
              f"51 entries over a cap of 50 ({label}) are refused before zipfile reads the directory ({got}; {zs.made})")
    n = download.extract_zip(io.BytesIO(as_zip64(zip_of({"001.png": P, "002.png": P, "003.png": P}))), fresh("zc_ok"), 0,
                             300, "a.cbz", max_entries=50)
    check(n == 3, f"a zip64 zip under the cap is read as before ({n} pages)")
    ep = epub_of(opf_of(["a"], [("a", "a.xhtml", "application/xhtml+xml"), ("p", "p.png", "image/png")]),
                 {"a.xhtml": XHTML, "p.png": P}, extra=50)
    with Zips() as zs:
        got = refused(lambda: download.extract_epub(io.BytesIO(ep), fresh("zc_e"), 0, 300, "a.epub", max_entries=50))
    check(got and "too many entries" in got and zs.made == 0,
          f"an epub over the entry cap is refused the same way ({got}; {zs.made})")


# ---------------------------------------------------------------- EXIF and TIFF tags: our own readers, small budgets
def exif_blob(n, size, turn=None):
    """A TIFF / EXIF block whose first directory has n UNDEFINED tags that all name one shared area of `size` bytes (and
    the turn, tag 0x0112, when given)."""
    head = [struct.pack("<HHIHH", 0x0112, 3, 1, turn, 0)] if turn else []
    count = len(head) + n
    data_off = 8 + 2 + 12 * count + 4
    body = head + [struct.pack("<HHII", 40000 + i, 7, size, data_off) for i in range(n)]
    return (b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", count) + b"".join(body) + struct.pack("<I", 0)
            + b"\x00" * size)


def tiff_file(n, size):
    """A 1 x 1 grey TIFF whose directory also has n private tags that all name one shared area of `size` bytes."""
    count = 9 + n
    pix = 8 + 2 + 12 * count + 4

    def short(tag, v):
        return struct.pack("<HHIHH", tag, 3, 1, v, 0)

    def long_(tag, v):
        return struct.pack("<HHII", tag, 4, 1, v)
    e = [short(256, 1), short(257, 1), short(258, 8), short(259, 1), short(262, 1), long_(273, pix), short(277, 1),
         short(278, 1), long_(279, 1)]
    e += [struct.pack("<HHII", 40000 + i, 7, size, pix + 2) for i in range(n)]
    return (b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", count) + b"".join(e) + struct.pack("<I", 0)
            + b"\x80\x00" + b"\x00" * size)


def tags_memory():
    small = Image.new("RGB", (16, 16), (200, 200, 200))
    budget = 8 * MB
    cases = [("png", "PNG", {}), ("webp", "WEBP", {"lossless": True})]
    for ext, fmt, kw in cases:
        for turn, want in ((None, False), (6, True)):
            b = io.BytesIO()
            try:
                small.save(b, fmt, exif=exif_blob(40, MB, turn), **kw)
            except (OSError, KeyError, ValueError):
                check(True, f"skipped: this Pillow cannot write {fmt} with EXIF")
                continue
            p = write(f"tags_{turn}.{ext}", b.getvalue())
            got, used = peak(lambda: pageimport.needs_decode(p))
            check(got[0] is want and used < budget,
                  f"a {fmt} whose EXIF names 40 MB of tag data (turn {turn}): its turn read in {used / MB:.1f} MB "
                  f"(< {budget // MB}), needs the decode child: {got[0]}")
    p = write("tags.tif", tiff_file(40, MB))
    with open(p, "rb") as f:
        got, used = peak(lambda: pageimport.master_pages(f, "a.tif", "tiff", 64))
    check(got == 1 and used < budget,
          f"a TIFF whose directory names 40 MB of tag data: its pages counted in {used / MB:.1f} MB ({got} page)")


# ---------------------------------------------------------------- the epub walk
CONTAINER = ('<?xml version="1.0"?><container><rootfiles><rootfile full-path="OEBPS/content.opf" '
             'media-type="application/oebps-package+xml"/></rootfiles></container>')
XHTML = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body><img src="p.png"/></body></html>'


def epub_of(opf, files, extra=0):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", opf)
        for name, blob in files.items():
            z.writestr("OEBPS/" + name, blob)
        for i in range(extra):
            z.writestr(f"OEBPS/x{i}.txt", "x")
    return buf.getvalue()


def opf_of(spine, manifest, head="", meta=""):
    items = "".join(f'<item id="{i}" href="{h}" media-type="{t}"/>' for i, h, t in manifest)
    refs = "".join(f'<itemref idref="{i}"/>' for i in spine)
    return (f'<?xml version="1.0"?>{head}<package><metadata>{meta}</metadata><manifest>{items}</manifest>'
            f'<spine>{refs}</spine></package>')


class Parses(object):
    """Counts the epub page files parsed (download._epub_pictures)."""
    def __init__(self):
        self.real, self.n = download._epub_pictures, 0

    def __enter__(self):
        def counted(blob):
            self.n += 1
            return self.real(blob)
        download._epub_pictures = counted
        return self

    def __exit__(self, *exc):
        download._epub_pictures = self.real
        return False


def epub_walk():
    up = fresh("ep_up")
    one = [("a", "a.xhtml", "application/xhtml+xml"), ("p", "p.png", "image/png")]
    data = epub_of(opf_of(["a"] * 50, one), {"a.xhtml": XHTML, "p.png": P})
    with Parses() as ps:
        n = download.check_uploads([("a.epub", data)], 300, up)
    check(n == 50 and ps.n == 1, f"a spine that names one page file 50 times parses it once ({n} pages, {ps.n} parses)")
    data = epub_of(opf_of(["a"] * 700, one), {"a.xhtml": XHTML, "p.png": P})
    with Parses() as ps:
        got = refused(lambda: download.check_uploads([("a.epub", data)], 300, up))
    check(got and "more than 300" in got and ps.n == 0,
          f"a spine of 700 items for at most 300 pages is refused before a page file is read ({got}; {ps.n} parses)")
    many = [(f"a{i}", f"a{i}.xhtml", "application/xhtml+xml") for i in range(400)] + [("p", "p.png", "image/png")]
    files = {f"a{i}.xhtml": XHTML for i in range(400)}
    files["p.png"] = P
    data = epub_of(opf_of([f"a{i}" for i in range(400)], many), files)
    with Parses() as ps:
        got = refused(lambda: download.check_uploads([("a.epub", data)], 300, up))
    check(got and "more than 300" in got and ps.n == 301,
          f"400 page files for at most 300 pages: the walk stops at the 301st ({got}; {ps.n} parses)")
    # entities and internal subsets, refused by the parser in any encoding
    ent = '<!DOCTYPE package [<!ENTITY a "' + "x" * 64 + '">]>'
    for enc in ("utf-8", "utf-16"):
        opf = opf_of(["a"], one, head=ent, meta="&a;&a;&a;").replace('<?xml version="1.0"?>',
                                                                     f'<?xml version="1.0" encoding="{enc.upper()}"?>')
        data = epub_of(opf.encode(enc), {"a.xhtml": XHTML, "p.png": P})
        got = refused(lambda: download.check_uploads([("a.epub", data)], 300, up))
        check(got and "declares an entity" in got, f"an epub whose {enc.upper()} package declares an entity is refused ({got})")
    sub = '<!DOCTYPE package [<!ELEMENT package ANY>]>'
    data = epub_of(opf_of(["a"], one, head=sub), {"a.xhtml": XHTML, "p.png": P})
    got = refused(lambda: download.check_uploads([("a.epub", data)], 300, up))
    check(got and "internal subset" in got, f"an epub whose package has an internal DTD subset is refused ({got})")
    page = ('<?xml version="1.0"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
            '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd"><html xmlns="http://www.w3.org/1999/xhtml"><body>'
            '<p>&nbsp;</p><img src="p.png"/></body></html>')
    data = epub_of(opf_of(["a"], one), {"a.xhtml": page, "p.png": P})
    n = download.check_uploads([("a.epub", data)], 300, up)
    check(n == 1, f"a page with the XHTML 1.1 DOCTYPE and an HTML entity is still read ({n} page)")


# ---------------------------------------------------------------- the comic check's measures, in the decode child
def blank_jpeg(w=800, h=1100):
    b = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(b, "JPEG", quality=90)
    return b.getvalue()


def off_here(*_a, **_k):
    raise RuntimeError("this process does not measure pages")


def measures():
    paths = [write("m1.png", page_png()), write("m2.jpg", page_png(fmt="JPEG")), write("m3.jpg", blank_jpeg())]
    here = [looks.page_kind(p) for p in paths]
    work = fresh("m_work")
    real = looks.measure
    with Children() as kids, pageimport.measuring(paths, work, 64):
        looks.measure = off_here
        try:
            there = [looks.page_kind(p) for p in paths]
        finally:
            looks.measure = real
    check([k for k, _m in there] == [k for k, _m in here] == ["comic", "comic", "blank"],
          f"the comic check through the decode child gives the same kinds ({[k for k, _m in there]})")
    check([m for _k, m in there] == [m for _k, m in here], "... and the same measures, number for number")
    check(len(kids.started) == 1, f"three pages are measured in one decode child ({len(kids.started)})")
    check(os.listdir(work) == [], f"the measuring leaves nothing behind ({os.listdir(work)})")


def jpeg_draft():
    """A JPEG page is decoded at the comic check's own working size, not in full; the kind is the same."""
    big = page_png(w=4000, h=5600, fmt="JPEG")
    im = Image.open(io.BytesIO(big))
    looks._grey(im)
    full = Image.open(io.BytesIO(big))
    full.load()
    check(max(im.size) < 4000 and looks.kind_of(looks.measure(Image.open(io.BytesIO(big)))) ==
          looks.kind_of(looks.measure(full)),
          f"a 4000 x 5600 JPEG is measured from a reduced decode ({im.size}), with the full decode's kind")


# ---------------------------------------------------------------- the run: measures and kept pages by the child
ctx = {}


def jobs_here():
    if "jobs" not in ctx:
        from transapp.gpu import Gate
        from transapp.jobs import Jobs
        from transapp.llm import Llm
        fake = FakeLLM().start()
        cfg = make_cfg(os.path.join(root, "run"), fake.url, gpu={"busy_url": fake.url + "/queue"})
        gate = Gate(cfg)
        jobs = Jobs(cfg, Llm(cfg, gate, quiet), gate, quiet)
        jobs.poll = 0.1
        ctx.update(jobs=jobs, fake=fake, cfg=cfg)
    return ctx["jobs"]


def run_in_child():
    jobs = jobs_here()
    jpeg = blank_jpeg()
    jid = jobs.create("kept", [], [("001.png", page_png()), ("002.jpg", jpeg), ("003.png", page_png())],
                      {"src": "ko", "dst": "en", "skip_plain": True}, queue=False)
    src = os.path.join(jobs.path(jid, "src"))
    real_measure, real_open = looks.measure, Image.open

    def open_here(fp, *a, **k):   # this process may not open the kept JPEG page itself
        if isinstance(fp, str) and os.path.dirname(os.path.abspath(fp)) == os.path.abspath(src) and \
                fp.lower().endswith(".jpg"):
            raise RuntimeError("this process does not decode the kept page")
        return real_open(fp, *a, **k)
    looks.measure, Image.open = off_here, open_here
    try:
        job = jobs.run_now(jid)
    finally:
        looks.measure, Image.open = real_measure, real_open
    lk = job.get("looks") or {}
    check(job["state"] == "done" and lk.get("skipped") == ["002"] and lk.get("kept") == 1,
          f"with this process's measure switched off, the run's comic check still judges every page (in the decode "
          f"child): {job['state']}, skipped {lk.get('skipped')}, kept {lk.get('kept')}")
    out = jobs.path(jid, "out", "002.png")
    with open(out, "rb") as f:
        head = f.read(8)
    with Image.open(out) as a, Image.open(io.BytesIO(jpeg)) as b:
        same = a.convert("RGB").tobytes() == b.convert("RGB").tobytes() and a.size == b.size
    check(head == b"\x89PNG\r\n\x1a\n" and same,
          "a kept JPEG page is written as PNG by the decode child, its pixels those of the JPEG")


def stop_after_save():
    """An upload whose client went away while its files were saved (pages that needed no decode): no project."""
    jobs = jobs_here()
    os.makedirs(jobs.dir, exist_ok=True)
    before = set(os.listdir(jobs.dir))
    try:
        jobs.create("gone", [], [("001.png", page_png())], {"src": "ko", "dst": "en"}, queue=False,
                    decode=dict(jobs.decode, stop=lambda: True))
        got = "made"
    except pageimport.Stopped:
        got = "stopped"
    left = set(os.listdir(jobs.dir)) - before
    check(got == "stopped" and not left, f"a create whose request stopped before it was queued leaves no project "
                                         f"({got}, {len(left)} left)")


# ---------------------------------------------------------------- the decode's turn, stop, CPU and parent
def noise(name, side=3000):
    import numpy as np
    a = np.random.default_rng(7).integers(0, 256, (side, side, 3), dtype=np.uint8)
    p = os.path.join(root, name)
    Image.fromarray(a, "RGB").save(p, "PNG", compress_level=0)
    return p


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except OSError:
        return False


HELPER = """import os, sys
sys.path.insert(0, sys.argv[1])
from transapp import pageimport
real = pageimport.subprocess.Popen
def popen(*a, **kw):
    p = real(*a, **kw)
    sys.stdout.write(str(p.pid) + "\\n")
    sys.stdout.flush()
    return p
pageimport.subprocess.Popen = popen
items = [{"path": sys.argv[2], "kind": "page", "label": "x", "out": [os.path.join(sys.argv[3], "o" + str(k))]}
         for k in range(12)]
pageimport.decode(items, sys.argv[3], 64, memory_mb=2048, seconds=120, log=lambda *a: None)
"""


def turns():
    rgba = write("rgba.png", png((10, 20, 30, 128), mode="RGBA"))
    work = fresh("t_work")
    item = [{"path": rgba, "kind": "picture", "label": "a.png", "out": [os.path.join(work, "a")]}]
    since = time.time()
    backstop = lambda: time.time() - since > 8   # noqa: E731  (a tree without the deadline must not hang here)
    pageimport._one.acquire()
    try:
        try:
            pageimport.decode(item, work, 64, log=quiet, stop=backstop, wait=0.6)
            got = ("ran",)
        except picture_gate.Busy as e:
            got = ("busy", e.code, e.status, str(e))
        took = time.time() - since
        since = time.time()
        try:
            pageimport.decode(item, work, 64, log=quiet, stop=lambda: True)
            stopped = "ran"
        except pageimport.Stopped:
            stopped = "stopped"
        took2 = time.time() - since
    finally:
        pageimport._one.release()
    check(got[0] == "busy" and got[1:3] == ("busy", 503) and got[3] == picture_gate.BUSY and 0.5 <= took < 3,
          f"a decode that cannot have its turn within its wait is refused busy ({got}, {took:.1f} s)")
    check(stopped == "stopped" and took2 < 2, f"a decode waiting for its turn stops on its stop ({stopped}, {took2:.1f} s)")


def big_noise():
    if "noise" not in ctx:
        ctx["noise"] = noise("noise.png")
    return ctx["noise"]


def cpu_limit():
    big, work = big_noise(), fresh("t_cpu")
    real = pageimport._cpu_seconds
    pageimport._cpu_seconds = lambda _s: 1
    since = time.time()
    try:
        items = [{"path": big, "kind": "page", "label": "x", "out": [os.path.join(work, f"n{k}")]} for k in range(4)]
        got = refused(lambda: pageimport.decode(items, work, 64, memory_mb=2048, seconds=120, log=quiet))
    finally:
        pageimport._cpu_seconds = real
    took = time.time() - since
    check(got == pageimport.TOO_SLOW.format(120.0) and took < 60,
          f"a decode child over its CPU time is ended and named too slow, long before its wall time ({got}, {took:.1f} s)")


def parent_death():
    big = big_noise()
    helper = write("helper.py", HELPER.encode())
    h = subprocess.Popen([sys.executable, "-I", helper, TREE, big, fresh("t_parent")], stdout=subprocess.PIPE, text=True)
    pid = None
    try:
        pid = int(h.stdout.readline().strip())
        time.sleep(1.0)   # the child has its parameters and works on its pages
        before = alive(pid)
        h.kill()
        h.wait()
        since = time.time()
        while alive(pid) and time.time() - since < 3:
            time.sleep(0.05)
        gone = not alive(pid)
        check(before and gone, f"a decode child ends with the process that started it (alive before {before}, gone "
                               f"{time.time() - since:.2f} s after it: {gone})")
    finally:
        if h.poll() is None:
            h.kill()
        if pid and alive(pid):
            os.kill(pid, 9)


# ---------------------------------------------------------------- the create route: its threads, busy, a client gone
def route():
    import aiohttp
    from aiohttp import web
    from transapp import server
    webdir = fresh("web")
    with open(os.path.join(webdir, "index.html"), "w") as f:
        f.write("<!doctype html><title>made-up page</title>")
    os.makedirs(os.path.join(webdir, "static"))
    server.WEB_DIR = webdir
    fake = ctx.get("fake") or FakeLLM().start()
    ctx["fake"] = fake
    rgba = png((10, 20, 30, 128), mode="RGBA")

    def form(name):
        fd = aiohttp.FormData(default_to_multipart=True)
        fd.add_field("title", "")
        fd.add_field("urls", "")
        fd.add_field("options", json.dumps({"src": "ja", "dst": "en"}))
        fd.add_field("pages", rgba, filename=name, content_type="application/octet-stream")
        return fd

    def projects(jobs):
        d = jobs.dir
        return sorted(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x))) if os.path.isdir(d) else []

    async def start(sub):
        cfg = make_cfg(os.path.join(root, sub), fake.url)
        app = server.make_app(cfg)
        runner = web.AppRunner(app)
        await runner.setup()
        port = free_port()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        return runner, app["jobs_for"]("local"), f"http://127.0.0.1:{port}"

    async def busy():
        runner, jobs, base = await start("busy")
        real_wait = picture_gate.WAIT
        picture_gate.WAIT = 1.0
        pageimport._one.acquire()
        held = True
        try:
            since = time.time()
            async with aiohttp.ClientSession() as s:
                try:
                    async with s.post(base + "/api/projects", data=form("a.png"),
                                      timeout=aiohttp.ClientTimeout(total=8)) as r:
                        got = (r.status, (await r.json()).get("code"), r.headers.get("Retry-After"))
                except asyncio.TimeoutError:
                    got = ("no answer",)
            took = time.time() - since
            pageimport._one.release()
            held = False
            await asyncio.sleep(1.5)
            made = projects(jobs)
        finally:
            if held:
                pageimport._one.release()
            picture_gate.WAIT = real_wait
            await runner.cleanup()
        check(got == (503, "busy", "5") and took < 6,
              f"an upload that gets no turn at the decode within the wait is answered 503 busy ({got}, {took:.1f} s)")
        check(made == [], f"... and no project is made ({len(made)})")

    async def pool():
        runner, jobs, base = await start("pool")
        pageimport._one.acquire()
        held = True
        try:
            s = aiohttp.ClientSession()
            posts = [asyncio.ensure_future(s.post(base + "/api/projects", data=form(f"a{i}.png"))) for i in range(16)]
            await asyncio.sleep(2.0)   # every upload is in: each waits for the decode's turn
            since = time.time()
            async with aiohttp.ClientSession() as s2:
                try:
                    async with s2.get(base + "/api/projects", timeout=aiohttp.ClientTimeout(total=4)) as r:
                        listed = r.status
                except asyncio.TimeoutError:
                    listed = "no answer"
            took = time.time() - since
            check(listed == 200 and took < 2,
                  f"while 16 uploads wait for the decode, the other routes answer ({listed}, {took:.2f} s)")
            for p in posts:
                p.cancel()
            await s.close()   # every client goes away
            await asyncio.sleep(2.0)
            pageimport._one.release()
            held = False
            await asyncio.sleep(3.0)
            made = projects(jobs)
            check(made == [], f"uploads whose clients went away before their turn make no project ({len(made)})")
        finally:
            if held:
                pageimport._one.release()
            await runner.cleanup()

    asyncio.run(busy())
    asyncio.run(pool())


# ---------------------------------------------------------------- a rar / 7z read once; an entry of unknown size
def _la():
    try:
        import libarchive
        return libarchive
    except Exception:  # noqa: BLE001
        return None


def seven(files):
    from libarchive.entry import ArchiveEntry
    LA = _la()

    class File(ArchiveEntry):
        def __init__(self, name, data):
            super().__init__(pathname=name, filetype=0o100000, size=len(data), perm=0o644)
            self._data = data

        def get_blocks(self):
            yield self._data
    path = os.path.join(fresh("mk7"), "a.7z")
    with LA.file_writer(path, "7zip") as arc:
        arc.add_entries([File(n, b) for n, b in files.items()])
    with open(path, "rb") as f:
        return f.read()


def colour(path):
    with Image.open(path) as im:
        return im.convert("RGB").getpixel((1, 1))


class Reads(object):
    """Counts the reader archives the decode child is asked to read (pageimport.archive)."""
    def __init__(self):
        self.real, self.n = pageimport.archive, 0

    def __enter__(self):
        def counted(*a, **kw):
            self.n += 1
            return self.real(*a, **kw)
        pageimport.archive = counted
        return self

    def __exit__(self, *exc):
        pageimport.archive = self.real
        return False


def read_once():
    if not _la():
        check(True, "skipped: libarchive-c is not installed (the 7z checks need it to write their made-up archive)")
        return
    data = seven({"001.png": png(RED), "002.png": png(GREEN)})
    up, dest = fresh("ro_up"), fresh("ro_dest")
    uploads = [("a.cb7", data)]
    with Reads() as rd, download.Checked(up) as held:
        n1 = download.check_uploads(uploads, 300, up, checked=held)
        n2 = download.save_uploads(uploads, dest, 0, 300, checked=held)
        folder = held.dir
    got = sorted(os.listdir(dest))
    check(n1 == 2 and n2 == 2 and rd.n == 1 and [colour(os.path.join(dest, x)) for x in got] == [RED, GREEN],
          f"a .cb7 is read once by the decode child for the check and the save ({rd.n} read(s), {got})")
    check(not os.path.exists(folder), "the checked pages' folder is gone after the save")
    jobs = jobs_here()
    with Reads() as rd, download.Checked(up) as held:
        download.check_uploads(uploads, jobs.max_pages, up, jobs.sizes, jobs.mp, jobs.decode, checked=held)
        jid = jobs.create("once", [], uploads, {"src": "ko", "dst": "en"}, queue=False, checked=held)
    src = jobs.path(jid, "src")
    check(rd.n == 1 and len(os.listdir(src)) == 2, f"... and so is a project's create after its check ({rd.n} read(s))")
    with Reads() as rd:
        download.save_uploads(uploads, fresh("ro_dest2"), 0, 300)
    check(rd.n == 1, "a save without a check before it reads the archive itself")


class Entry(object):
    """A reader archive's entry as libarchive-c gives it; size None: its index gives no size."""
    def __init__(self, name, blocks, size):
        self.pathname, self._blocks, self.size = name, blocks, size

    def get_blocks(self):
        for b in self._blocks:
            yield b


def unknown_size():
    arc = [Entry("001.png", [b"a" * 60], None)]
    pages = download.walk_index(arc, "a.cb7", 300, 0, (100, 1000), 10)
    check(pages == [("001.png", None)], f"an entry whose index gives no size is listed as such ({pages})")
    work = fresh("us_work")
    files = download.unpack_pages(arc, pages, work, 1000, "a.cb7", page_bytes=100)
    check(files == ["0001.png"] and os.path.getsize(os.path.join(work, "0001.png")) == 60,
          f"... and unpacked when it stays within the page limit ({files})")
    arc = [Entry("001.png", [b"a" * 80, b"a" * 70], None)]
    got = refused(lambda: download.unpack_pages(arc, [("001.png", None)], fresh("us_work2"), 1000, "a.cb7",
                                                page_bytes=100))
    check(got == download.page_too_big("a.cb7/001.png", 100),
          f"... over it, refused with that page's own sentence as it is unpacked ({got})")


# ---------------------------------------------------------------- a JPEG's own tag loaders, inside Pillow's open
def jpeg_with(segs, exif=None):
    """A 40 x 30 JPEG (JFIF header without a dpi) with APPn segments [(marker, payload)] right after that header."""
    b = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 200, 200)).save(b, "JPEG", quality=90, **({"exif": exif} if exif else {}))
    data = b.getvalue()
    pos = 4 + struct.unpack(">H", data[4:6])[0] if data[2:4] == b"\xff\xe0" else 2
    return b"".join([data[:pos]] + [struct.pack(">BBH", 0xFF, m, len(p) + 2) + p for m, p in segs] + [data[pos:]])


def exif_segments(blob):
    """An EXIF block as APP1 segments, as many as it takes (Pillow joins them back into one block)."""
    step = 65533 - 6
    return [(0xE1, b"Exif\x00\x00" + blob[i:i + step]) for i in range(0, len(blob), step)]


def mpf_segment(n):
    """An APP2 multi-picture (MPF) index of n SHORT entries that all name one area of its own 64 KB segment."""
    room = 65533 - 4
    count = (room - 8) // 2
    tiff = (b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", n)
            + b"".join(struct.pack("<HHII", 40000 + i, 3, count, 8) for i in range(n)) + struct.pack("<I", 0))
    return 0xE2, b"MPF\x00" + tiff + b"\x41" * (room - len(tiff))


def jpeg_tags():
    from transapp import pageformats
    budget = 8 * MB
    files = {"EXIF block (no dpi in its header) names 40 MB of tag data": jpeg_with(exif_segments(exif_blob(40, MB))),
             "multi-picture index names 20 x 64 KB of numbers": jpeg_with([mpf_segment(20)])}
    for what, data in files.items():
        p = write("tags_jpeg.jpg", data)
        for name, fn in (("the page check", lambda: download.check_picture(io.BytesIO(data), "a.jpg", 64)),
                         ("needs_decode", lambda: pageimport.needs_decode(p)),
                         ("open_page (a strip's headers, the job's opens)", lambda: pageformats.open_page(p).close())):
            _, used = peak(fn)
            check(used < budget, f"a JPEG whose {what}: {name} in {used / MB:.1f} MB (< {budget // MB})")
    ex = Image.Exif()
    ex[0x0112] = 6
    p = write("turned.jpg", jpeg_with([], exif=ex.tobytes()))
    with pageformats.open_page(p) as im:
        opened = (im.format, im.mode, im.size)
    work = fresh("jt_work")
    out = pageimport.decode([{"path": p, "kind": "picture", "label": "turned.jpg", "out": [os.path.join(work, "t")]}],
                            work, 64, log=quiet)[0][0]
    with Image.open(out) as im:
        settled = im.size
    check(opened == ("JPEG", "RGB", (40, 30)) and pageimport.needs_decode(p)[0] is True and settled == (30, 40),
          f"an ordinary JPEG with an EXIF turn still opens with its format, mode and size {opened}, needs the decode "
          f"child, and comes out turned {settled}")
    mpo = io.BytesIO()
    Image.new("RGB", (40, 30), RED).save(mpo, "MPO", save_all=True, append_images=[Image.new("RGB", (20, 10), GREEN)])
    with pageformats.open_page(io.BytesIO(mpo.getvalue())) as im:
        got = (im.format, im.size, getattr(im, "n_frames", 1), im.convert("RGB").getpixel((1, 1)))
    check(got[:3] == ("JPEG", (40, 30), 1) and max(abs(a - b) for a, b in zip(got[3], RED)) < 8,
          f"an MPO opens as its first picture, a plain JPEG ({got})")


# ---------------------------------------------------------------- an EXIF block held to a budget (an AVIF's, at its open)
def exif_dir(entries, nxt=0):
    return struct.pack("<H", len(entries)) + b"".join(entries) + struct.pack("<I", nxt)


TURN6 = struct.pack("<HHIHH", 0x0112, 3, 1, 6, 0)   # Orientation, SHORT, in the entry: 6


def area_block(n, area, turn=False, heads=0):
    """An EXIF block whose first directory holds n UNDEFINED tags that each name (almost) all of one shared value area
    (after a turn-6 entry with turn): what Pillow's reader copies grows with n, the file does not."""
    top = [TURN6] if turn else []
    at = 8 + 2 + 12 * (len(top) + n) + 4
    tags = [struct.pack("<HHII", 40000 + i, 7, area - 8192, at) for i in range(n)]
    return b"Exif\x00\x00" * heads + b"II*\x00" + struct.pack("<I", 8) + exif_dir(top + tags) + b"\x00" * area


def area_block_at(n, area, head):
    """area_block's directory (no turn) behind any of Pillow's TIFF heads, in that head's own byte order."""
    e = "<" if head[:2] == b"II" else ">"
    at = 8 + 2 + 12 * n + 4
    tags = [struct.pack(e + "HHII", 40000 + i, 7, area - 8192, at) for i in range(n)]
    return (head + struct.pack(e + "IH", 8, n) + b"".join(tags) + struct.pack(e + "I", 0)
            + b"\x00" * area)


def sub_area_block(n, area):
    """The same tags in the Exif directory the first one points at (the first holds only that pointer)."""
    sub_at = 8 + 2 + 12 + 4
    at = sub_at + 2 + 12 * n + 4
    tags = [struct.pack("<HHII", 40000 + i, 7, area - 8192, at) for i in range(n)]
    return (b"II*\x00" + struct.pack("<I", 8) + exif_dir([struct.pack("<HHII", 0x8769, 4, 1, sub_at)]) + exif_dir(tags)
            + b"\x00" * area)


def swap_in(data, place, blob):
    k = data.find(place)
    if k < 0 or data.find(place, k + 1) >= 0 or len(blob) > len(place):
        return None
    return data[:k] + blob + b"\x00" * (len(place) - len(blob)) + data[k + len(place):]


def avif_exif(blob, size=(16, 16), turn=None, tiff_at=0):
    """A made-up AVIF whose EXIF item is blob: Pillow writes the item from a placeholder as long, then blob takes its
    place. turn: the file's own turn (irot / imir, which Pillow writes from the placeholder's Orientation tag and then
    drops from the item); tiff_at: the item's own offset of its TIFF header (the 4 bytes before the block). Built with
    Pillow's own EXIF loader: the save loads the placeholder, which is over the budget."""
    def build():
        if turn:
            ex = Image.Exif()
            ex[0x0112] = turn
            ex[40000] = b"\xab" * (len(blob) + 64)
            place = ex.tobytes()
            stored = Image.Exif()
            stored.load(place)
            del stored[0x0112]
            stored = stored.tobytes()[6:]
        else:
            place = stored = b"II*\x00" + struct.pack("<IHI", 8, 0, 0) + b"\xab" * (len(blob) - 14)
        b = io.BytesIO()
        Image.new("RGB", size, (200, 200, 200)).save(b, "AVIF", exif=place, quality=80)
        return stored, b.getvalue()
    stored, data = pillow_own(build)
    k = data.find(stored)
    out = swap_in(data, stored, blob)
    if out is not None and tiff_at:
        if data[k - 4:k] != bytes(4):
            return None
        out = out[:k - 4] + struct.pack(">I", tiff_at) + out[k:]
    assert out is not None, "the made-up AVIF could not be built"
    return out


AVIF_CHILD = """import json, resource, sys, time, warnings
limit = int(sys.argv[4]) << 20
resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
sys.path.insert(0, sys.argv[1])
warnings.simplefilter("ignore")
from transapp import download, pageformats, pageimport


def hwm():
    with open("/proc/self/status") as f:
        return [int(line.split()[1]) >> 10 for line in f if line.startswith("VmHWM:")][0]


def run(path):
    out = {}
    for mode in ("check_picture", "needs_decode", "open_page"):
        t = time.monotonic()
        try:
            if mode == "check_picture":
                with open(path, "rb") as f:
                    download.check_picture(f, "a.avif", 64)
                got = "ok"
            elif mode == "needs_decode":
                got = list(pageimport.needs_decode(path))
            else:
                with pageformats.open_page(path) as im:
                    got = [im.format, list(im.size), pageimport.turn_of(im.info)]
        except BaseException as e:
            got = type(e).__name__ + ": " + str(e)[:80]
        out[mode] = {"got": got, "secs": round(time.monotonic() - t, 2), "mb": hwm()}
    return out


run(sys.argv[3])   # a small AVIF first: what any open takes (the decoder loaded, its first buffers)
print(json.dumps({"base": hwm(), "modes": run(sys.argv[2])}))
"""
AVIF_LIMIT_MB = 1536   # the children's address space: the old reader runs out of it from 200 entries on
AVIF_OVER_MB = 64      # the most an open may add to the child's own base


def avif_children():
    from PIL import features
    if not features.check("avif"):
        check(True, "skipped: this Pillow reads no AVIF")
        return
    small = write("ax_small.avif", avif_exif(area_block(2, 16384)))
    plain = (["ok", [False, False], ["AVIF", [16, 16], 1]], 2)
    files = [(f"{n} entries over one 8 MB area", avif_exif(area_block(n, 8 * MB)), plain) for n in (25, 50, 100, 200, 400)]
    files += [("its own turn (irot) and 100 entries over one 8 MB area",
               avif_exif(area_block(100, 8 * MB), (16, 24), turn=6), (["ok", [True, False], ["AVIF", [16, 24], 6]], 2)),
              ("its own turn (irot) and an Exif directory of 200 entries over one 8 MB area",
               avif_exif(sub_area_block(200, 8 * MB), (16, 24), turn=6), (["ok", [True, False], ["AVIF", [16, 24], 6]], 2)),
              ("200 000 'Exif' heads before a small block", avif_exif(area_block(2, 16384, heads=200000),
                                                                      tiff_at=6 * 200000), (plain[0], 1))]
    # every head Pillow's TIFF reader takes, its BigTIFF ones too. libavif wants the item's offset field to name the first
    # standard TIFF head in the item, so a block behind any other head carries one at its very end, where Pillow never looks.
    from PIL import TiffImagePlugin
    tail = b"MM\x00\x2a" + struct.pack(">I", 8)
    for h in TiffImagePlugin.PREFIXES:
        blob = area_block_at(200, 8 * MB, h)
        extra = h not in (b"II\x2a\x00", b"MM\x00\x2a")
        files.append((f"200 entries over one 8 MB area behind the head {h!r}",
                      avif_exif(blob + tail, tiff_at=len(blob)) if extra else avif_exif(blob), plain))
    paths = {}
    for k, (what, data, (want, secs)) in enumerate(files):
        p = paths[what] = write(f"ax_{k}.avif", data)
        r = subprocess.run([sys.executable, "-I", "-c", AVIF_CHILD, TREE, p, small, str(AVIF_LIMIT_MB)],
                           capture_output=True, text=True, timeout=300)
        try:
            got = json.loads(r.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            check(False, f"an AVIF whose EXIF item holds {what}: the child gave no answer ({r.stderr[-200:]})")
            continue
        modes = got["modes"]
        seen = [modes[m]["got"] for m in ("check_picture", "needs_decode", "open_page")]
        over = max(modes[m]["mb"] for m in modes) - got["base"]
        slow = max(modes[m]["secs"] for m in modes)
        check(seen == want and over <= AVIF_OVER_MB and slow < secs,
              f"an AVIF whose EXIF item holds {what}: the page check, needs_decode and open_page open it as "
              f"{seen[2]} (turn kept) within {AVIF_OVER_MB} MB of the child's base ({over} MB over "
              f"{got['base']} MB) in {slow} s (< {secs})")
    work = fresh("ax_work")
    for what in ("400 entries over one 8 MB area",
                 "its own turn (irot) and an Exif directory of 200 entries over one 8 MB area"):
        said = refused(lambda: pageimport.decode([{"path": paths[what], "kind": "picture", "label": "a.avif",
                                                   "out": [os.path.join(work, "t")]}], work, 64, log=quiet))
        out = [os.path.join(work, n) for n in os.listdir(work) if n.startswith("t.")]
        size = None
        if said is None and out:
            with Image.open(out[0]) as im:
                size = im.size
            os.remove(out[0])
        want = (24, 16) if "irot" in what else (16, 16)
        check(said is None and size == want,
              f"an AVIF whose EXIF item holds {what}: the decode child settles it ({said or size}; want {want})")


def pillow_own(fn):
    """fn() with Pillow's own EXIF loader (the budget, once it is in place, off for this one call)."""
    from transapp import pageformats
    if "load" not in getattr(pageformats, "_real", {}):   # not held to a budget (yet): Pillow's own is the one in place
        return fn()
    held = Image.Exif.load, Image.Exif._get_ifd_dict
    Image.Exif.load, Image.Exif._get_ifd_dict = pageformats._real["load"], pageformats._real["ifd"]
    try:
        return fn()
    finally:
        Image.Exif.load, Image.Exif._get_ifd_dict = held


def exif_of(data):
    e = Image.Exif()
    e.load(data)
    return e


def exif_budget():
    from transapp import pageformats
    pageformats.quiet_tags()
    ex = Image.Exif()
    ex[0x0112] = 6
    ex[0x010F] = "Maker"
    ex[0x0110] = "Model x"
    ex[0x8769] = {0x9003: "2020:01:01 00:00:00", 0x829A: 1.5, 0xA005: {1: "R98"}}
    ex[0x8825] = {1: "N", 2: (1.0, 2.0, 3.0)}
    camera = ex.tobytes()

    def seen(e):
        return dict(e), e.get_ifd(0x8769), e.get_ifd(0x8825), e.tobytes()
    want = pillow_own(lambda: seen(exif_of(camera)))
    check(seen(exif_of(camera)) == want and want[0].get(0x0112) == 6 and want[1].get(0x9003),
          "a camera's EXIF block (sub-directories too) loads as Pillow's own reader loads it")
    pic = Image.new("RGB", (40, 30), (90, 120, 150))
    for fmt in ("JPEG", "PNG", "WEBP"):
        b = io.BytesIO()
        pic.save(b, fmt, exif=camera)

        def opened(b=b):
            with Image.open(io.BytesIO(b.getvalue())) as im:
                return seen(im.getexif())
        check(opened() == pillow_own(opened), f"a {fmt} with that block: getexif gives what Pillow's own reader gives")
    turned = io.BytesIO()
    pic.save(turned, "JPEG", exif=camera)
    work = fresh("eb_work")
    p = write("eb_turned.jpg", turned.getvalue())
    out = pageimport.decode([{"path": p, "kind": "picture", "label": "t.jpg", "out": [os.path.join(work, "t")]}],
                            work, 64, log=quiet)[0][0]
    with Image.open(out) as im:
        check(im.size == (30, 40), f"…and a JPEG of it still comes out of the decode child turned ({im.size})")
    for what, data in (("a turn first", area_block(4, MB, turn=True)), ("no turn", area_block(4, MB))):
        e, used = peak(lambda: exif_of(data))
        want = {0x0112: 6} if "first" in what else {}
        check(dict(e) == want and used < 3 * len(data),
              f"a block whose directory names more than the budget ({what}): nothing but its turn is loaded {dict(e)}, "
              f"{used / MB:.1f} MB for a {len(data) / MB:.0f} MB block")
    tiny = b"II*\x00" + struct.pack("<I", 8) + exif_dir([TURN6])
    got = [dict(exif_of(b"Exif\x00\x00" * k + tiny)) for k in (0, 1, pageformats.EXIF_HEADS, pageformats.EXIF_HEADS + 1)]
    check(got == [{0x0112: 6}] * 3 + [{}],
          f"a block after up to {pageformats.EXIF_HEADS} 'Exif' heads loads, after more nothing does ({got})")
    sub = sub_area_block(4, MB)
    e = exif_of(sub)
    e[0x0112] = 1   # what an AVIF's open does when its own turn differs from the block's
    check(e.get_ifd(0x8769) == {} and len(e.tobytes()) < 200,
          f"an Exif directory over the budget, pointed at from a small first one: left out ({len(e.tobytes())} bytes)")
    from PIL import features
    if features.check("avif"):
        said = refused(lambda: download.check_picture(io.BytesIO(avif_exif(area_block(2, 16384, heads=4))), "a.avif", 64))
        check(said == "a.avif is not a picture file",
              f"an AVIF its decoder refuses (heads before the block, the item not saying so): the page's sentence, not "
              f"the decoder's ({said})")


FAKE_ARCHIVE = """import json, os, sys
with open(os.path.join(sys.argv[1], "0001.png"), "wb") as f:
    f.write(b"\\x89PNG\\r\\n\\x1a\\n" + b"0" * 60)
print(json.dumps({"ok": {"entries": [["a.png", 68]], "files": ["0001.png"]}}))
"""


def not_moved():
    work = fresh("nm_work")
    page = write("nm_page.png", png())
    gone = os.path.join(work, "gone", "001")   # its folder is not there (a project removed meanwhile)
    logged = []
    said = refused(lambda: pageimport.decode([{"path": page, "kind": "page", "label": "nm.png", "out": [gone],
                                               "replaces": page}], work, 64, log=logged.append))
    check(said == pageimport.FAILED and os.path.exists(page) and any("could not be moved" in m for m in logged),
          f"a decoded page that cannot be moved in: the page's sentence ({said}), its original kept")
    real = pageimport.command
    pageimport.command = lambda w: [sys.executable, "-I", "-c", FAKE_ARCHIVE, w]
    try:
        logged = []
        said = refused(lambda: pageimport.archive(write("nm.cbr", b"Rar!\x1a\x07\x01\x00" + bytes(64)), "nm.cbr", 300, 0,
                                                  (10 * MB, 100 * MB), 100, 64, work,
                                                  out_dir=os.path.join(work, "gone"), log=logged.append))
    finally:
        pageimport.command = real
    check(said == pageimport.UNREADABLE.format(label="nm.cbr") and any("could not be moved" in m for m in logged),
          f"an archive's page that cannot be moved in: the archive's sentence ({said})")


# ---------------------------------------------------------------- the translate step's pictures, by the decode child
def step_pages():
    rgb = write("sp_rgb.jpg", page_png(fmt="JPEG"))
    with Image.open(io.BytesIO(page_png())) as im:
        pal = im.convert("P", palette=Image.Palette.ADAPTIVE, colors=16)
        rgba = im.convert("RGBA")
    rgba.putalpha(Image.linear_gradient("L").resize(rgba.size))
    b1, b2 = io.BytesIO(), io.BytesIO()
    pal.save(b1, "PNG")
    rgba.save(b2, "PNG")
    return {"an RGB JPEG": rgb, "a palette PNG": write("sp_pal.png", b1.getvalue()),
            "an RGBA PNG": write("sp_rgba.png", b2.getvalue())}


STEP_BLOCKS = [{"id": 1, "bbox": [10, 10, 300, 200]}, {"id": 2, "bbox": [5000, 5000, 5100, 5100]},
               {"id": 3, "bbox": [40, 400, 60, 420]}]

FAKE_CHILD = """import json, os, sys
work, kind = sys.argv[1], sys.argv[2]
jpeg = b"\\xff\\xd8\\xff\\xe0" + b"0" * 60
name = "x.jpg" if kind == "name" else "p0000.jpg"
if kind == "link":
    with open(os.path.join(work, "real.jpg"), "wb") as f:
        f.write(jpeg)
    os.symlink(os.path.join(work, "real.jpg"), os.path.join(work, name))
else:
    with open(os.path.join(work, name), "wb") as f:
        f.write(b"\\x89PNG\\r\\n\\x1a\\n" + b"0" * 60 if kind == "png" else jpeg)
print(json.dumps({"ok": {"files": [name]}}))
"""


def step_pictures():
    import base64
    from transapp import pageformats, translate
    work = fresh("sp_work")

    def make(q, ask):
        return pageimport.page_pictures(q, ask, work, 64, log=quiet)

    def sent(parts):
        return [base64.b64decode(x["image_url"]["url"].split(",", 1)[1]) for x in parts if x["type"] == "image_url"]
    for what, p in step_pages().items():
        with pageformats.open_page(p) as im:   # the same functions, here, for the comparison only
            im.load()
            jpeg = translate.page_jpeg(im, 1024, 88)   # (an RGB page is made smaller in place: opened again below)
        with pageformats.open_page(p) as im:
            im.load()
            scale = translate.crop_scale(im, 800, 1100)
            crops = [translate.crop_png(im, b["bbox"], scale) for b in STEP_BLOCKS]
        there = sent([translate.picture_part(p, make=make)])
        mt, it = translate.read_messages("ja", p, STEP_BLOCKS, 800, 1100, make=make)
        check(there == [jpeg] and sent(mt[1]["content"]) == [c for c in crops if c is not None] and it == [1, 3],
              f"{what}: the step's picture and its crops made by the decode child are byte for byte the ones the same "
              f"functions make from the page (crops sent {it}; a box with nothing inside left out)")
    calls = []
    for name, fn in (("picture_part", lambda: translate.picture_part(p)),
                     ("read_messages", lambda: translate.read_messages("ja", p, STEP_BLOCKS)),
                     ("page_messages", lambda: translate.page_messages([], "ja", "ko", {}, picture_path=p))):
        try:
            fn()
            calls.append(f"{name}: made")
        except TypeError:
            calls.append(f"{name}: refused")
    check(all(c.endswith("refused") for c in calls),
          f"a step's picture is never made in this process: without make the call is refused {calls}")
    said = []
    shown = translate.page_messages([], "ja", "ko", {}, picture_path=p, log=said.append,
                                    make=lambda q, ask: pageimport.page_pictures(q, ask, work, 0.0001, log=quiet))
    check(len(shown[1]["content"]) == 1 and len(said) == 1,
          f"a page the child refuses (its plain sentence) is left out of the request, logged ({said})")
    try:
        translate.page_messages([], "ja", "ko", {}, picture_path=p, make=lambda q, ask: pageimport.page_pictures(
            q, ask, work, 64, log=quiet, stop=lambda: True))
        got = "sent"
    except pageimport.Stopped:
        got = "stopped"
    check(got == "stopped", f"a Stop while the child makes the picture goes on to the run ({got})")
    real = pageimport.command
    outcomes = {}
    for kind in ("good", "link", "png", "name"):
        pageimport.command = lambda w, k=kind: [sys.executable, "-I", "-c", FAKE_CHILD, w, k]
        try:
            got = pageimport.page_pictures(step_pages()["an RGB JPEG"], {"jpeg": {"side": 64, "quality": 80}}, work,
                                           64, log=quiet)
            outcomes[kind] = "taken" if got and got[0].startswith(b"\xff\xd8\xff") else repr(got)[:60]
        except ValueError as e:
            outcomes[kind] = str(e)
        finally:
            pageimport.command = real
    check(outcomes["good"] == "taken" and all(outcomes[k] == pageimport.FAILED for k in ("link", "png", "name")),
          f"what the child leaves is read only as a regular file of the asked name that starts as its type says "
          f"(a link, a PNG named .jpg, another name: refused) {outcomes}")
    try:
        pageimport.page_pictures(step_pages()["an RGB JPEG"], {"jpeg": {"side": 64, "quality": 80}}, work, 64,
                                 log=quiet, stop=lambda: True)
        got = "made"
    except pageimport.Stopped:
        got = "stopped"
    check(got == "stopped", f"the step's pictures stop on the project's stop ({got})")


class Sent(Exception):
    pass


def step_in_run():
    """A project's run: the page's picture and the reading step's crops come from the decode child, as this process may
    not open the project's pages at all here."""
    from transapp import jobs as jobs_mod, translate
    jobs = jobs_here()
    jid = jobs.create("pics", [], [("001.jpg", page_png(fmt="JPEG"))], {"src": "ja", "dst": "en"}, queue=False)
    src = os.path.abspath(jobs.path(jid, "src"))
    os.makedirs(jobs.path(jid, "layout"), exist_ok=True)
    with open(jobs.path(jid, "layout", "001.json"), "w") as f:
        json.dump({"w": 800, "h": 1100, "blocks": STEP_BLOCKS, "units": []}, f)
    sent, real_chat, real_open = [], jobs.chat, Image.open

    def chat(_jid, msgs, *a, **k):
        sent.append(msgs)
        raise Sent()

    def open_here(fp, *a, **k):
        if isinstance(fp, str) and os.path.dirname(os.path.abspath(fp)) == src:
            raise RuntimeError("this process does not open the project's pages")
        return real_open(fp, *a, **k)
    units = [{"id": 1, "src": "こんにちは", "bbox": [10, 10, 300, 200]}]
    jobs.chat, Image.open = chat, open_here
    try:
        for step in (lambda: jobs._read_page(jid, "001", "ja"),
                     lambda: jobs._translate_page(jid, "001", units, {}, "", {"src": "ja", "dst": "en"})):
            try:
                step()
            except Sent:
                pass
    finally:
        jobs.chat, Image.open = real_chat, real_open
    kinds = [[c["image_url"]["url"][:15] for c in m[1]["content"] if c.get("type") == "image_url"] for m in sent]
    check(kinds == [["data:image/png;"] * 2, ["data:image/jpeg"]],
          f"the run's reading crops and page picture are sent although this process cannot open the page ({kinds})")
    jobs.stop_ids.add(jid)
    try:
        translate.page_messages(units, "ja", "en", {}, picture_path=os.path.join(src, os.listdir(src)[0]),
                                log=quiet, make=jobs._pictures(jid))
        got = "sent"
    except jobs_mod.Stopped:
        got = "stopped"
    finally:
        jobs.stop_ids.discard(jid)
    check(got == "stopped", f"a Stop while the page's picture is made ends the step, not just the picture ({got})")


# ---------------------------------------------------------------- an epub's XML: one budget, few blank pages, a Stop
def epub_budget():
    up = fresh("eb_up")
    pad = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body>' + "<p>x</p>" * 75000 + \
          '<img src="p.png"/></body></html>'   # 600 KB a page file
    man = [(f"a{i}", f"a{i}.xhtml", "application/xhtml+xml") for i in range(4)] + [("p", "p.png", "image/png")]
    files = {f"a{i}.xhtml": pad for i in range(4)}
    files["p.png"] = P
    data = epub_of(opf_of([f"a{i}" for i in range(4)], man), files)
    real = download.EPUB_XML_ALL
    download.EPUB_XML_ALL = 2 * MB
    try:
        with Parses() as ps:
            got = refused(lambda: download.check_uploads([("a.epub", data)], 300, up))
    finally:
        download.EPUB_XML_ALL = real
    check(got == "this epub is not readable (its XML files come to more than 2 MB)" and ps.n == 3,
          f"all of an epub's XML files have one budget: four 600 KB page files over 2 MB are refused at the fourth, "
          f"before it is parsed ({got}; {ps.n} parses)")
    check(download.check_uploads([("a.epub", data)], 300, up) == 4 and download.EPUB_XML_ALL == 16 * MB,
          "... and read within the app's own 16 MB")
    blank = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body><p>x</p></body></html>'

    def book(blanks, pictures):
        man = ([(f"t{i}", f"t{i}.xhtml", "application/xhtml+xml") for i in range(blanks)]
               + [(f"a{i}", f"a{i}.xhtml", "application/xhtml+xml") for i in range(pictures)] + [("p", "p.png", "image/png")])
        fs = {f"t{i}.xhtml": blank for i in range(blanks)}
        fs.update({f"a{i}.xhtml": XHTML for i in range(pictures)})
        fs["p.png"] = P
        return epub_of(opf_of([f"t{i}" for i in range(blanks)] + [f"a{i}" for i in range(pictures)], man), fs)
    with Parses() as ps:
        got = refused(lambda: download.check_uploads([("a.epub", book(40, 1))], 300, up))
    check(got == download.EPUB_TEXT and ps.n == download.EPUB_SPINE[1] + 1,
          f"an epub whose spine has 40 files without a picture is a text book at the 17th ({got}; {ps.n} parses)")
    n = download.check_uploads([("a.epub", book(download.EPUB_SPINE[1], 3))], 300, up)
    check(n == 3, f"... while 16 such files (a cover, a contents page, …) before its pages are read as before ({n})")
    data = book(0, 10)
    with Parses() as ps:
        try:
            download.check_uploads([("a.epub", data)], 300, up, decode={"stop": lambda: ps.n >= 3})
            got = "read"
        except pageimport.Stopped:
            got = "stopped"
    check(got == "stopped" and ps.n == 3, f"the epub walk stops on the request's stop ({got} after {ps.n} parses)")
    dest = fresh("eb_dest")
    try:
        download.save_uploads([("a.epub", data)], dest, 0, 300, decode={"stop": lambda: True})
        got = "saved"
    except pageimport.Stopped:
        got = "stopped"
    check(got == "stopped" and not os.listdir(dest), f"... and so does its save, before a page is written ({got})")


# ---------------------------------------------------------------- libarchive: looked up here, loaded in the child
LOAD_HERE = """import json, sys
sys.path.insert(0, sys.argv[1])
from transapp import download
said = None
try:
    download._read_archive(b"Rar!\\x1a\\x07\\x01\\x00" + b"\\x00" * 64, "x.cbr", 300, 0, None, None, sys.argv[2], None,
                           log=lambda m: None)
except ValueError as e:
    said = str(e)
with open("/proc/self/maps") as f:
    here = any("libarchive.so" in line for line in f)
print(json.dumps({"here": here, "module": "libarchive" in sys.modules, "said": said}))
"""


def libarchive_load():
    if not _la():
        check(True, "skipped: libarchive-c is not installed")
        return
    from transapp import config
    work = fresh("la_work")
    out = subprocess.run([sys.executable, "-I", "-c", LOAD_HERE, TREE, work], capture_output=True, text=True, timeout=120)
    got = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else {"err": out.stderr[-300:]}
    check(got.get("here") is False and got.get("module") is False
          and got.get("said") == pageimport.UNREADABLE.format(label="x.cbr"),
          f"a .cbr goes to the decode child without libarchive loaded in the process that took it ({got})")
    logged = []
    rar = write("la.cbr", b"Rar!\x1a\x07\x01\x00" + b"\x00" * 64)
    env = config.child_env(LIBARCHIVE=os.path.join(work, "gone", "libarchive.so.13"), OMP_NUM_THREADS="1")
    said = refused(lambda: pageimport.archive(rar, "la.cbr", 300, 0, (10 * MB, 100 * MB), 100, 64, work,
                                              log=logged.append, env=env))
    check(said == pageimport.NO_LIBARCHIVE and "{" not in said and "/" not in said
          and any("libarchive could not be loaded" in m and "not usable" in m for m in logged),
          f"the C library missing in the child: the person's sentence names no cause and no path ({said}); the cause "
          f"goes to the log ({[m[:80] for m in logged]})")
    logged = []
    real = pageimport.have_libarchive
    pageimport.have_libarchive = lambda: False
    try:
        said = refused(lambda: download._read_archive(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 64, "x.cbr", 300, 0, None, None,
                                                      work, None, log=logged.append))
    finally:
        pageimport.have_libarchive = real
    check(said == pageimport.NO_LIBARCHIVE and any("package is not installed" in m for m in logged),
          f"the package missing: the same sentence, its cause in the log ({said})")


def cpu_cores():
    n = len(os.sched_getaffinity(0))
    check(pageimport._cpu_seconds(10) == 10 * n and pageimport._cpu_seconds(0.2) == n,
          f"the child's CPU limit is its time limit on each of the {n} processors it may use "
          f"({pageimport._cpu_seconds(10)} s for 10 s)")


section("the zip entry count", zip_count)
section("EXIF / TIFF tags", tags_memory)
section("the epub walk", epub_walk)
section("the comic check's measures", measures)
section("a JPEG page's measures", jpeg_draft)
section("the run", run_in_child)
section("a create stopped after its save", stop_after_save)
section("the decode's turn", turns)
section("the decode's CPU time", cpu_limit)
section("the decode child and its parent", parent_death)
section("the create route", route)
section("a reader archive read once", read_once)
section("an entry of unknown size", unknown_size)

# ---- a TIFF whose last entry points out of the file still opens, as Pillow opens it. The directory ends at that entry (the
# tags read so far stand) instead of the whole file being refused: a trailing XMP block with a bad offset turned away a
# TIFF that Pillow decodes, and a file that came in before this reader was the server's own is refused for one stray tag.
import struct as _struct  # noqa: E402
from PIL import TiffImagePlugin as _Tiff  # noqa: E402
from transapp import pageimport as _pi  # noqa: E402
_info = _Tiff.ImageFileDirectory_v2()
_info[700] = b"<x:xmpmeta>" + b"a" * 189
_info.tagtype[700] = 1
_b = io.BytesIO()
Image.new("RGB", (64, 64), (200, 120, 40)).save(_b, "TIFF", tiffinfo=_info)
_data = bytearray(_b.getvalue())
assert _data[:2] == b"II"
_off = _struct.unpack("<I", _data[4:8])[0]
_count = _struct.unpack("<H", _data[_off:_off + 2])[0]
for _k in range(_count):
    _e = _off + 2 + 12 * _k
    _tag = _struct.unpack("<H", _data[_e:_e + 2])[0]
    if _tag == 700:
        _data[_e + 8:_e + 12] = _struct.pack("<I", len(_data) + 4096)   # its value offset, past the end of the file
with Image.open(io.BytesIO(bytes(_data))) as _p:
    _p.load()
    check(_p.size == (64, 64), f"Pillow itself opens a TIFF whose last entry points out of the file ({_p.size})")
with Image.open(io.BytesIO(bytes(_data))) as _p:
    _frames = len(_pi.tiff_frames(_p, "x.tif", 64, 2000))
check(_frames == 1, f"the child finds its one frame ({_frames})")
try:
    _server = _pi.master_pages(io.BytesIO(bytes(_data)), "x.tif", "tiff", 64)
except ValueError as _e:
    _server = f"refused: {_e}"
check(_server == _frames == 1,
      f"the server's own reader counts the same one page, rather than refusing the file ({_server})")
section("a JPEG's own tag loaders", jpeg_tags)
section("an AVIF's EXIF item, in children under a memory limit", avif_children)
section("Pillow's EXIF loader held to a budget", exif_budget)
section("a decoded page that cannot be moved in", not_moved)
section("the translate step's pictures", step_pictures)
section("the translate step's pictures in a run", step_in_run)
section("an epub's XML budget and stop", epub_budget)
section("where libarchive is loaded", libarchive_load)
section("the decode's CPU limit and the processors", cpu_cores)
if "jobs" in ctx:
    ctx["jobs"].shutdown(5)
if "fake" in ctx:
    ctx["fake"].stop()
check.done()
