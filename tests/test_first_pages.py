# SPDX-License-Identifier: AGPL-3.0-only
"""A project that takes only the first pages of its files (options.first, download.First): every kind of file gives the same
first pages in the order the whole file would have given them, the rest is counted and stays out, and the project's own
record says so (job.json `first` {n, of}). The number held for the task (limits.max_pages) stays a wall: what comes in past
it is refused as ever. Without the option nothing changes: a file of more pages is refused, never cut.
Made-up pictures only; no model, no GPU. Usage: <python> tests/test_first_pages.py"""
import io
import json
import os
import shutil
import sys
import zipfile

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, tmp_root  # noqa: E402
from transapp import download, strips  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("first_")
W, H = 40, 60


def colour(i):   # page i's own colour: which pages came in can be read off them
    return (i * 9 % 256, 40, 200 - i * 5 % 200)


def png(i):
    b = io.BytesIO()
    Image.new("RGB", (W, H), colour(i)).save(b, "PNG")
    return b.getvalue()


def pages(n, start=1):
    return {f"p{i}.png": png(i) for i in range(start, start + n)}   # (p2 before p10: name order is by number)


def zipped(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in sorted(files, reverse=True):   # (written backwards: the order is the names', not the file's)
            z.writestr(n, files[n])
    return b.getvalue()


def seven(files):
    import libarchive
    from libarchive.entry import ArchiveEntry
    path = os.path.join(root, "made.7z")

    class File(ArchiveEntry):
        def __init__(self, name, data):
            super().__init__(pathname=name, filetype=0o100000, size=len(data), perm=0o644)
            self._data = data

        def get_blocks(self):
            yield self._data

    with libarchive.file_writer(path, "7zip") as arc:
        arc.add_entries([File(n, files[n]) for n in sorted(files, reverse=True)])
    with open(path, "rb") as f:
        return f.read()


def epub(files, blank=()):
    """A fixed-layout epub: one XHTML page per picture; blank: spine places (from 0) that show no picture (a contents page)."""
    b, names = io.BytesIO(), list(files)
    order = []
    for i, n in enumerate(names):
        if len(order) in blank:
            order.append(None)
        order.append(n)
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container><rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        for i, n in enumerate(order):
            z.writestr(f"OEBPS/page{i}.xhtml", '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body>'
                       + (f'<img src="img/{n}"/>' if n else "<p>Contents</p>") + "</body></html>")
        for n in names:
            z.writestr(f"OEBPS/img/{n}", files[n])
        items = "".join(f'<item id="p{i}" href="page{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(len(order)))
        refs = "".join(f'<itemref idref="p{i}"/>' for i in range(len(order)))
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0"?><package><manifest>{items}</manifest><spine>{refs}</spine></package>')
    return b.getvalue()


def many(n, fmt):
    ims = [Image.new("RGB", (W * 4, H * 4), colour(i)) for i in range(1, n + 1)]
    b = io.BytesIO()
    ims[0].save(b, fmt, save_all=True, append_images=ims[1:])
    return b.getvalue()


def fresh(name):
    d = os.path.join(root, name, "src")
    shutil.rmtree(os.path.dirname(d), ignore_errors=True)
    os.makedirs(d)
    return d


def near(a, b):
    return all(abs(x - y) <= 6 for x, y in zip(a, b))


def came(d):
    """The page numbers that came in, read off their colours, in the order of the project's pages."""
    out = []
    for f in sorted(os.listdir(d), key=download.natural):
        with Image.open(os.path.join(d, f)) as im:
            c = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
        out.append(next((i for i in range(1, 60) if near(c, colour(i))), 0))
    return out


def refused(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return ""


# ---- each kind of file: the first 5 of 12, what the whole file would have given first
kinds = {"zip": ("a.cbz", zipped(pages(12))), "epub": ("a.epub", epub(pages(12))), "pdf": ("a.pdf", many(12, "PDF")),
         "tiff": ("a.tif", many(12, "TIFF"))}
try:
    kinds["7z"] = ("a.cb7", seven(pages(12)))
except Exception as e:   # no libarchive here
    check(True, f"no libarchive-c: the .7z part is skipped ({type(e).__name__})")
for kind, up in kinds.items():
    d = fresh("whole_" + kind)
    whole = download.save_uploads([up], d, 0, 12)
    check(whole == 12 and came(d) == list(range(1, 13)), f"{kind}: all 12 pages without the option ({came(d)})")
    msg = refused(lambda: download.save_uploads([up], fresh("no_" + kind), 0, 5))
    check(msg.startswith("12 pages is more than 5") or msg.startswith("6 pages is more than 5"),
          f"{kind}: more pages than allowed without the option: refused as ever ({msg})")
    d, first = fresh("first_" + kind), download.First(5)
    n = download.save_uploads([up], d, 0, 5, first=first)
    check(n == 5 and came(d) == [1, 2, 3, 4, 5] and first.of == 12, f"{kind}: the first 5 of 12 come in ({n} of {first.of}: {came(d)})")
    d, first = fresh("fits_" + kind), download.First(20)
    n = download.save_uploads([up], d, 0, 20, first=first)
    check(n == 12 and first.of == 12, f"{kind}: fewer pages than the number: all of them, nothing is left out")
    msg = refused(lambda: download.save_uploads([up], fresh("held_" + kind), 0, 3, first=download.First(5)))
    check(msg.endswith(" pages is more than 3; split the project"), f"{kind}: the pages held for the task stay the limit ({msg})")
    # a file whose every page is left out: only counted
    d, first = fresh("after_" + kind), download.First(2)
    n = download.save_uploads([("0.png", png(30)), ("00.png", png(31)), up], d, 0, 5, first=first)
    check(n == 2 and sorted(came(d)) == [30, 31] and first.of == 14, f"{kind}: after a full project it is only counted ({n} of {first.of})")

# ---- several files: name order, the number runs on from one to the next; the pages of files that were not sent count too
d, first = fresh("mixed"), download.First(7, 100)
ups = [("c.png", png(25)), ("b.pdf", many(4, "PDF")), ("a.zip", zipped(pages(5, 11)))]
n = download.save_uploads(ups, d, 0, 7, first=first)
check(n == 7 and came(d) == [11, 12, 13, 14, 15, 1, 2] and first.of == 110, f"a zip, a PDF and a picture: 7 of 110 ({came(d)}, {first.of})")
d, first = fresh("loose"), download.First(3)
n = download.save_uploads([(f"{i}.png", png(i)) for i in (10, 2, 1, 3, 20)], d, 0, 3, first=first)
check(n == 3 and came(d) == [1, 2, 3] and first.of == 5, f"loose pictures: the first 3 by name ({came(d)})")
blob = epub(pages(6), blank=(0, 3))
d, first = fresh("epub_blank"), download.First(4)
n = download.save_uploads([("a.epub", blob)], d, 0, 4, first=first)
check(n == 4 and came(d) == [1, 2, 3, 4] and first.of == 6, f"an epub's contents pages are no pages of the count ({came(d)}, {first.of})")

# ---- the strip: only the first pieces are written, all of them are counted
def strip(n, w=200, h=300):
    im = Image.new("RGB", (w, n * h), "white")
    g = ImageDraw.Draw(im)
    for i in range(n):
        g.rectangle([10, i * h + 20, w - 10, i * h + h - 20], fill=colour(i + 1))
    return im


tall = strip(12)
b = io.BytesIO()
tall.save(b, "PNG")
TALL = b.getvalue()
src = fresh("strip")
with open(os.path.join(src, "001.png"), "wb") as f:
    f.write(TALL)
whole = strips.cut_into(src, os.path.join(root, "strip", "all"))
part = strips.cut_into(src, os.path.join(root, "strip", "some"), max_pages=4, first=4)
one = {k: open(os.path.join(root, "strip", "all", k), "rb").read() for k in ("001.png", "002.png", "003.png", "004.png")}
two = {k: open(os.path.join(root, "strip", "some", k), "rb").read() for k in sorted(os.listdir(os.path.join(root, "strip", "some")))}
check(whole["pieces"] > 4 and "of" not in whole and part["pieces"] == 4 and part["of"] == whole["pieces"] and one == two,
      f"a strip of {whole['pieces']} pieces: the first 4 are the same as in the whole cut, all are counted ({part})")
check(refused(lambda: strips.cut_into(src, os.path.join(root, "strip", "no"), max_pages=4)).startswith("the strip gives more than 4 pages"),
      "without the number: refused as ever")
check(refused(lambda: strips.cut_into(src, os.path.join(root, "strip", "held"), max_pages=3, first=4)).startswith("the strip gives more than 3 pages"),
      "the pages held for the task stay the limit of the cut too")

# ---- the option, and what the project says of itself
fake = FakeLLM().start()
cfg = make_cfg(os.path.join(root, "app"), fake.url, limits={"max_pages": 5})
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: None, log=lambda *a: None)
for bad in (0, -1, 1.5, True, "5", 5001, [5]):
    check(refused(lambda: jobs.resolve_options({"src": "ja", "dst": "en", "first": bad})) == "first: a whole number of pages from 1", f"first {bad!r}: refused")
for o in ({"first_out": 3}, {"first": 5, "first_out": -1}, {"first": 5, "first_out": True}, {"first": 5, "first_out": 100000}):
    check(refused(lambda: jobs.resolve_options({"src": "ja", "dst": "en", **o})) == "first_out: a whole number of pages, with first only", f"{o}: refused")
plain = jobs.resolve_options({"src": "ja", "dst": "en"})
check("first" not in plain and "first_out" not in plain, "a project without it has no such option (its record is as before)")
o = {"src": "ja", "dst": "en", "first": 5}
jid = jobs.create("zip", [], [kinds["zip"]], o, queue=False)
j = jobs.read(jid)
check(j.get("first") == {"n": 5, "of": 12} and j["options"]["first"] == 5 and len(jobs.pages(jid)) == 5, f"the project: the first 5 of 12 ({j.get('first')})")
check(jobs.detail(jid).get("first") == {"n": 5, "of": 12}, "… and the page is told")
jid = jobs.create("sent", [], [("a.zip", zipped(pages(5)))], {**o, "first_out": 7}, queue=False)
check(jobs.read(jid).get("first") == {"n": 5, "of": 12}, "pages left out before the sending are counted with them")
jid = jobs.create("all", [], [("a.zip", zipped(pages(4)))], o, queue=False)
check("first" not in jobs.read(jid), "nothing left out: nothing to say")
check(refused(lambda: jobs.create("no", [], [kinds["zip"]], {"src": "ja", "dst": "en"}, queue=False)) ==
      "could not read the files: 12 pages is more than 5; split the project", "without the option: refused as ever")
jid = jobs.create("strip", [], [("a.png", TALL)], {"src": "ko", "dst": "en", "strip": True, "first": 5}, queue=False)
check("first" not in jobs.read(jid), "a strip: nothing is known before the cut")
jobs._cut_strip(jid)
j = jobs.read(jid)
check(j.get("first") == {"n": 5, "of": whole["pieces"], "files": [1, 1]} and len(jobs.pages(jid)) == 5 and j["strip_cut"]["pieces"] == 5 and "of" not in j["strip_cut"],
      f"after the cut: the first 5 of {whole['pieces']} ({j.get('first')}, {json.dumps(j['strip_cut'])})")
check(sum(Image.open(jobs.path(jid, "src", n)).size[1] for n in os.listdir(jobs.path(jid, "src"))) == j["strip_cut"]["height"],
      "the cut's record has the height of the pieces that are there")
# slices of a strip, some of them not sent: the pages left out are counted as the cut makes them, the same when it is cut anew
b = io.BytesIO()
strip(3).save(b, "PNG")
for n, out in ((1, 2), (2, 4)):
    jid = jobs.create("slices", [], [(f"{i:02d}.png", b.getvalue()) for i in range(n)],
                      {"src": "ko", "dst": "en", "strip": True, "first": 5, "first_out": out}, queue=False)
    check(jobs.read(jid)["first"] == {"n": n, "of": n + out}, f"{n} of {n + out} slices")
    seen = []
    for _ in range(2):
        jobs._cut_strip(jid)
        j = jobs.read(jid)
        seen.append(j["first"])
        shutil.rmtree(jobs.path(jid, "src"))
        os.rename(jobs.path(jid, "src_orig"), jobs.path(jid, "src"))
        jobs._set(jid, strip_cut=None)
    got, all_ = seen[0]["n"], 3 * (n + out)
    check(seen[0] == seen[1] and got == min(5, 3 * n) and seen[0]["of"] == all_, f"… cut into pages: {got} of {seen[0]['of']}, again after a second cut ({seen})")

fake.stop()
check.done()
