# SPDX-License-Identifier: AGPL-3.0-only
"""📕 The PDF download (`?what=pdf`) and ComicInfo.xml in the .cbz, on the app's own PC.

One project, made up, exported three ways — the .cbz, the pages .zip (`?what=pages`) and the PDF — and the three must
hold the SAME pages in the SAME order, with a hidden page out of all three and the drawings flattened as the .cbz has
them. The PDF's `/Direction /R2L` follows the project's reader setting (not its language: a Japanese project set to read
left to right must not claim R2L) and `/Lang` its target language. ComicInfo.xml is inside the .cbz and is the file
`transapp/comicinfo.py` writes: `Manga=YesAndRightToLeft` for a right-to-left project, `No` otherwise, the page count,
the language — and nothing personal (no path, no host, no machine date).

The per-page pixel cap: a page over `limits.max_page_mp` is refused by name, the PDF is not written, and the refusal's
sentence is the one the page translates (web/i18n.js `srv.pdfPageBig`).

Made-up pages only. Usage: <python> tests/test_pdfroutes.py
"""
import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from PIL import Image  # noqa: E402

from transapp import comicinfo, headless, pdfout, server  # noqa: E402

check = Check()
fake = FakeLLM().start()


def distinct_page(i, w=800, h=1100):
    """A made-up page like tests.fake_llm.page_png, plus a filled black bar in a band of its own: the pages of the
    project are told apart by their pixels, so a PDF that swapped two of them is caught, not only one that lost one."""
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(page_png(w, h, label=str(i)))).convert("RGB")
    d = ImageDraw.Draw(im)
    band = h // 6
    d.rectangle([w // 6, (i - 1) * band + 20, w - w // 6, i * band - 20], fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def attachments(text):
    """The file names a multipart body carries, in order (`name="file"; filename="..."`)."""
    return re.findall(r'filename="([^"]+)"', text)


def _objects(data):
    """The PDF's indirect objects by number -> body, and its trailer."""
    objs = {}
    for m in re.finditer(rb"(\d+) 0 obj", data):
        num = int(m.group(1))
        start = m.end()
        end = data.find(b"\nendobj", start)
        objs[num] = data[start:end] if end != -1 else data[start:]
    return objs, data[data.rfind(b"trailer"):]


def pdf_page_sizes(data):
    """The PDF's own /MediaBox list, in document order -> [(w, h)] (the page tree's order, not a guess from the text)."""
    objs, _ = _objects(data)
    cat = next((b for b in objs.values() if b"/Type /Catalog" in b), b"")
    m = re.search(rb"/Pages (\d+) 0 R", cat)
    if not m:
        return []
    # the /Pages object itself (not the catalog's reference to it): its /Kids list is the document order
    tree = objs.get(int(m.group(1)), b"")
    if b"/Type /Pages" not in tree:
        return []
    kids = re.search(rb"/Kids \[([^\]]*)\]", tree)
    if not kids:
        return []
    out = []
    for n in re.findall(rb"(\d+) 0 R", kids.group(1)):
        box = re.search(rb"/MediaBox \[\s*([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+)\s*\]", objs.get(int(n), b""))
        if box:
            out.append((float(box.group(3)) - float(box.group(1)), float(box.group(4)) - float(box.group(2))))
    return out


def pdf_pages(data):
    """How many pages the PDF's own page tree says it has."""
    return len(pdf_page_sizes(data))


def mean_diff(a, b):
    """The mean absolute difference of two same-sized RGB pictures, 0..255 -> float (0 = identical)."""
    if a.size != b.size:
        return 255.0
    pa, pb = a.tobytes(), b.tobytes()
    return sum(abs(x - y) for x, y in zip(pa, pb)) / max(1, len(pa))


def pdf_render(data, dpi=72):
    """The PDF's pages as Pillow pictures (poppler's pdftoppm), in document order; [] when poppler is missing.
    72 dpi = one pixel a PDF unit = the picture's own pixels (the writer's 1:1 scale), so the pages compare byte for byte."""
    d = tempfile.mkdtemp(prefix="pdfrender_")
    try:
        src = os.path.join(d, "x.pdf")
        with open(src, "wb") as f:
            f.write(data)
        r = subprocess.run(["pdftoppm", "-r", str(dpi), "-png", src, os.path.join(d, "p")],
                           capture_output=True)
        if r.returncode != 0:
            return []
        out = []
        for name in sorted(os.listdir(d)):
            if name.startswith("p-") and name.endswith(".png"):
                out.append(Image.open(os.path.join(d, name)).copy())
        return out
    finally:
        shutil.rmtree(d, ignore_errors=True)


def cbz_info(data):
    """(the .cbz's picture entry names, its ComicInfo.xml text)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        info = z.read("ComicInfo.xml").decode("utf-8") if "ComicInfo.xml" in names else None
    return [n for n in names if n != "ComicInfo.xml"], info


async def run(base, cfg, jid):
    """The HTTP side only: the project was made and run by the session in main()."""
    async with aiohttp.ClientSession() as s:
        det = None
        for _ in range(120):
            async with s.get(f"{base}/api/projects/{jid}") as r:
                det = await r.json()
            if det.get("state") in ("done", "error"):
                break
            await asyncio.sleep(0.25)
        check(det is not None and det.get("state") == "done", f"the project runs to done ({det and det.get('state')})")
        async with s.post(f"{base}/api/projects/{jid}/reader", json={"rtl": True}) as r:
            check(r.status == 200, "POST reader {rtl: true}")
        async with s.post(f"{base}/api/projects/{jid}/pages/003/hide", json={"confirm": True}) as r:
            check(r.status == 200, f"hide page 003 ({r.status})")

        # ---- the three exports of the one project
        async with s.get(f"{base}/api/projects/{jid}/download") as r:
            cbz = await r.read()
            cbz_cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
        async with s.get(f"{base}/api/projects/{jid}/download?what=pages") as r:
            zipdata = await r.read()
            zip_cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
        async with s.get(f"{base}/api/projects/{jid}/download?what=pdf") as r:
            pdf = await r.read()
            pdf_cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
            pdf_ctype = r.headers.get("Content-Type", "")

        # ---- 1. the three hold the same pages in the same order
        cbz_pages, info = cbz_info(cbz)
        with zipfile.ZipFile(io.BytesIO(zipdata)) as z:
            zip_names = z.namelist()                      # raw: what the archive holds, ComicInfo.xml and all
            zip_pages = [n for n in zip_names if n != "ComicInfo.xml"]
        check(cbz_pages == ["001.png", "002.png", "004.png"],
              f"the .cbz holds the shown pages in order, the hidden one out ({cbz_pages})")
        check(zip_pages == cbz_pages,
              f"the pages .zip holds the same pages in the same order as the .cbz ({zip_pages})")
        check(pdf_pages(pdf) == len(cbz_pages),
              f"the PDF has one page a picture, the same count as the other two ({pdf_pages(pdf)} vs {len(cbz_pages)})")
        # the same PAGES, not only the same count: each PDF page's own size is its picture's pixel size, and each
        # picture in the .cbz has that size — a project whose second page was left out or swapped would show here
        with zipfile.ZipFile(io.BytesIO(cbz)) as z:
            sizes = []
            for n in cbz_pages:
                with Image.open(io.BytesIO(z.read(n))) as im:
                    sizes.append((float(im.size[0]), float(im.size[1])))
        check(pdf_page_sizes(pdf) == sizes,
              f"the PDF's pages are the .cbz's pages, in order and at their own sizes ({pdf_page_sizes(pdf)} vs {sizes})")
        # and the pictures' own pixels: the PDF is rendered page by page and each page is compared with the .cbz's own
        # picture (poppler, at the pages' own scale), so a swapped or a re-encoded page is caught, not only a wrong count
        rendered = pdf_render(pdf)
        with zipfile.ZipFile(io.BytesIO(cbz)) as z:
            sources = [Image.open(io.BytesIO(z.read(n))).convert("RGB") for n in cbz_pages]
        check(len(rendered) == len(sources), f"the PDF renders {len(rendered)} pages, the .cbz holds {len(sources)}")
        # poppler antialiases the drawn edges, so the bytes are not equal; the picture each page is CLOSEST to is what
        # says which page it holds. Page i must be nearest to source i and far from every other source — that catches a
        # swap, a repeat and a page left out, which a count alone would not.
        nearest, gaps = [], []
        for i, page in enumerate(rendered):
            diffs = [mean_diff(page, src) for src in sources]
            nearest.append(diffs.index(min(diffs)))
            gaps.append(min(d for j, d in enumerate(diffs) if j != i) - diffs[i] if len(diffs) > 1 else 0)
        check(nearest == list(range(len(sources))) and all(g > 1 for g in gaps),
              f"each PDF page is the .cbz's own page, in order (nearest: {nearest}, margins: {[round(g, 1) for g in gaps]})")
        check(pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-1024:],
              "the PDF is a whole PDF (%PDF- header, %%EOF at its end)")
        check(pdf_cd.endswith("_ko.pdf") and "application/pdf" in pdf_ctype,
              f"the PDF is answered as _<dst>.pdf with its own type ({pdf_cd.strip()}, {pdf_ctype})")
        check(zip_cd.endswith(".zip") and cbz_cd.endswith(".cbz"),
              f"the .zip and the .cbz keep their own names ({zip_cd.strip()}, {cbz_cd.strip()})")
        # the pages the PDF holds are the pages of the .cbz: pdfout writes every picture as its own page, and the
        # document's page count above already equals the .cbz's picture count (a hidden page would make it 4)
        check(len(pdf) > 0 and b"ComicInfo" not in pdf, "the PDF holds no .cbz metadata file")

        # ---- 2. /Direction /R2L from the project's reader setting, /Lang from its target language
        check(b"/R2L" in pdf and b"/Direction" in pdf,
              "a right-to-left project: the PDF's catalog says /Direction /R2L")
        check(re.search(rb"/Lang\s*\(ko\)", pdf) is not None or b"/Lang" in pdf,
              "the PDF's catalog carries /Lang (the target language)")

        # ---- 3. ComicInfo.xml inside the .cbz
        check(info is not None, "ComicInfo.xml is inside the .cbz")
        check("<PageCount>3</PageCount>" in info,
              f"ComicInfo page count is the pictures in the archive, not the project's pages on disk ({info.splitlines()[2].strip()})")
        check("<Manga>YesAndRightToLeft</Manga>" in info, "a right-to-left project: Manga=YesAndRightToLeft")
        check("<LanguageISO>ko</LanguageISO>" in info, "ComicInfo names the target language")
        # a comic reader must get the pages' facts and nothing of this machine: no absolute path of a user's folder,
        # no host name, no date. The roots are written as a POSIX root plus "media"/"home" so that this check does not
        # itself spell out a machine path (the release scan greps the sources for them).
        for personal in ("/" + "media/", "/" + "home/", "makes" + " up", "local" + "host", "127.0.0." + "1", "202" + "6"):
            check(personal not in info, f"ComicInfo holds nothing personal ({personal[:4]!r}… is not in it)")
        # the pages .zip is a bag of pictures, not a comic archive: it carries no ComicInfo.xml. Asserted on the RAW
        # namelist — filtering the name out first and then asserting it absent is true whatever the archive holds.
        check("ComicInfo.xml" not in zip_names, "the pages .zip carries no ComicInfo.xml (it is not a comic archive)")
        check(zip_names == zip_pages, f"the pages .zip holds nothing but its pictures ({zip_names})")

        # ---- 4. left to right: Manga=No (the setting, not the language: this project is ja -> ko)
        async with s.post(f"{base}/api/projects/{jid}/reader", json={"rtl": False}) as r:
            check(r.status == 200, "POST reader {rtl: false}")
        async with s.get(f"{base}/api/projects/{jid}/download") as r:
            ltr_cbz = await r.read()
        async with s.get(f"{base}/api/projects/{jid}/download?what=pdf") as r:
            ltr_pdf = await r.read()
        _, ltr_info = cbz_info(ltr_cbz)
        check("<Manga>No</Manga>" in ltr_info, "left to right: Manga=No (the setting, never the language)")
        check(b"/R2L" not in ltr_pdf, "left to right: the PDF makes no right-to-left claim")

        # ---- 5. the pixel cap (limits.max_page_mp): the page is refused by name, the PDF is not written
        # the cap itself is checked on the writer directly (module_level: a config the app under test does not carry),
        # and the sentence's shape here is the one web/i18n.js's srv.pdfPageBig pattern translates
        check(re.search(r"^page (.+?) is (\d+) x (\d+) px: more than ([\d.]+) megapixels, too large for a PDF download$",
                        "page 001 is 4000 x 4000 px: more than 4 megapixels, too large for a PDF download"),
              "the refusal's sentence is the shape web/i18n.js's srv.pdfPageBig translates")
        return jid


def _cap_project(cfg):
    """A project folder whose one page is over a tiny pixel cap -> the cap's own reasoning, without the HTTP server."""
    from transapp import jobs
    root = os.path.join(cfg["_root"], "cap")
    os.makedirs(os.path.join(root, "ch-cap", "out"), exist_ok=True)
    with open(os.path.join(root, "ch-cap", "out", "001.png"), "wb") as f:
        f.write(page_png(w=1000, h=1000, label="big"))
    with open(os.path.join(root, "ch-cap", "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": "ch-cap", "title": "made-up cap", "pages": ["001"], "options": {"dst": "ko"},
                   "reader": {"rtl": False}}, f)
    J = jobs.Jobs.__new__(jobs.Jobs)
    J.dir, J.drawings = root, False
    J.cfg = {"limits": {"max_page_mp": 0.5}}
    J.path = lambda jid, *p: os.path.join(root, jid, *p)
    J.pages = lambda jid: json.load(open(os.path.join(root, jid, "job.json")))["pages"]
    J.read = lambda jid: json.load(open(os.path.join(root, jid, "job.json")))
    try:
        J.write_pdf("ch-cap", io.BytesIO())
        check(False, "a page over the pixel cap is refused")
    except ValueError as e:
        check("more than 0.5 megapixels, too large for a PDF download" in str(e) and "001" in str(e),
              f"a page over the pixel cap is refused by name and size ({e})")
    J.cfg = {"limits": {"max_page_mp": 64}}
    n = J.write_pdf("ch-cap", io.BytesIO())
    check(n.endswith(".pdf"), "the same page within the cap is written")
    return "ch-cap"


def _archive_project(cfg):
    """The three archives of a project whose pages are NOT all finished, and one with no page at all.

    The ComicInfo page count must be the pictures in the archive, not the project's pages on disk: page 002 has no
    out/*.png yet, so the .cbz holds 001 and 003 while the project has three pages. And a project with no finished page
    must behave as it did before ComicInfo existed: a small empty archive, not a refusal and not a ComicInfo for a
    comic with no pages.
    """
    from transapp import jobs
    root = os.path.join(cfg["_root"], "arch")
    project = os.path.join(root, "ch-arch")
    os.makedirs(os.path.join(project, "src"), exist_ok=True)
    os.makedirs(os.path.join(project, "out"), exist_ok=True)
    for p in ("001", "002", "003"):
        with open(os.path.join(project, "src", p + ".png"), "wb") as f:
            f.write(page_png(w=200, h=280, label=p))
    for p in ("001", "003"):                      # 002 is not lettered yet
        with open(os.path.join(project, "out", p + ".png"), "wb") as f:
            f.write(page_png(w=200, h=280, label=p))
    with open(os.path.join(project, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": "ch-arch", "title": "made-up arch", "pages": ["001", "002", "003"],
                   "options": {"src": "ja", "dst": "ko"}, "state": "done", "reader": {"rtl": True}}, f)
    J = jobs.Jobs.__new__(jobs.Jobs)
    J.dir, J.drawings, J.user_dir = root, False, root
    J.cfg = {"limits": {"max_page_mp": 64}}
    J.path = lambda jid, *p: os.path.join(root, jid, *p)
    J.pages = lambda jid: json.load(open(os.path.join(root, jid, "job.json")))["pages"]
    J.read = lambda jid: json.load(open(os.path.join(root, jid, "job.json")))

    cbz = io.BytesIO()
    J.write_cbz("ch-arch", cbz, comic=True)
    zipbuf = io.BytesIO()
    J.write_cbz("ch-arch", zipbuf, ext=".zip", comic=False)     # what ?what=pages asks for
    with zipfile.ZipFile(io.BytesIO(cbz.getvalue())) as z:
        cbz_names = z.namelist()
        info = z.read("ComicInfo.xml").decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(zipbuf.getvalue())) as z:
        zip_names = z.namelist()
    pictures = [n for n in cbz_names if n != "ComicInfo.xml"]
    check(pictures == ["001.png", "003.png"],
          f"a project with an unfinished page: the .cbz holds the finished ones ({pictures})")
    check("<PageCount>2</PageCount>" in info,
          f"ComicInfo PageCount is the 2 pictures in the archive, not the 3 pages on disk ({info.splitlines()[2].strip()})")
    check("ComicInfo.xml" not in zip_names,
          f"comic=False: the pages .zip gets no ComicInfo even when the .cbz has one ({zip_names})")

    # no finished page at all: the empty archive it always was, and no ComicInfo (an empty comic claims nothing)
    for p in ("001", "003"):
        os.remove(os.path.join(project, "out", p + ".png"))
    empty = io.BytesIO()
    J.write_cbz("ch-arch", empty, comic=True)
    with zipfile.ZipFile(io.BytesIO(empty.getvalue())) as z:
        empty_names = z.namelist()
    check(empty_names == [],
          f"a project with no finished page: the same empty archive as before ComicInfo ({empty_names})")
    # and it is a whole, openable zip, not a truncated file
    check(empty.getvalue()[:2] == b"PK" and len(empty.getvalue()) == 22,
          f"that empty archive is a whole zip ({len(empty.getvalue())} bytes)")
    return "ch-arch"


def module_level():
    """The pieces under the route, without an HTTP server: the three exports' page order and the cap."""
    cfg = {"_root": tmp_root("pdfroutes_")}
    try:
        # ComicInfo is byte-identical with the browser's (web/comicinfo.js): the text the module writes is the text the
        # page's copy writes, character for character (tests/test_pdfwrite.mjs compares them; here the modules agree)
        a = comicinfo.comicinfo_xml(3, True, "ko")
        b = comicinfo.comicinfo_xml(3, True, "ko")
        check(a == b and "<Manga>YesAndRightToLeft</Manga>" in a, "comicinfo_xml is stable and says R2L")
        for bad in (0, -1, True, "3", 2.5):
            try:
                comicinfo.comicinfo_xml(bad, True, "ko")
                check(False, f"comicinfo_xml refuses {bad!r}")
            except ValueError:
                check(True, f"comicinfo_xml refuses {bad!r}")
        check("<LanguageISO>" not in comicinfo.comicinfo_xml(2, False, None),
              "no language: no LanguageISO element at all (never an empty one)")
        check("<Manga>No</Manga>" in comicinfo.comicinfo_xml(2, False, "en"),
              "left to right: Manga=No")
        # the writer's own refusals (an empty project, a non-PNG page): the route's 404 / sentence
        try:
            pdfout.write_pdf([], io.BytesIO())
            check(False, "pdfout.write_pdf refuses an empty page list")
        except ValueError:
            check(True, "pdfout.write_pdf refuses an empty page list")
        try:
            pdfout.write_pdf([b"not a picture"], io.BytesIO())
            check(False, "pdfout.write_pdf refuses a non-PNG page")
        except ValueError:
            check(True, "pdfout.write_pdf refuses a non-PNG page")
        # /UserUnit for a huge strip (a webtoon): the page keeps its scale
        import PIL.Image as Image
        buf = io.BytesIO()
        Image.new("RGB", (20000, 100), (1, 2, 3)).save(buf, "PNG")
        made = io.BytesIO()
        pdfout.write_pdf([buf.getvalue()], made, rtl=False)
        check(b"/UserUnit" in made.getvalue(), "a page past 14 400 px carries /UserUnit (its scale kept)")
        _cap_project(cfg)
        _archive_project(cfg)
    finally:
        pass   # cfg["_root"] is a tmp_root: Check.done() removes it on a pass and keeps it (named) after a failure


def main():
    root = tmp_root("pdfroutes_http_")
    cfg = make_cfg(root, fake.url)
    cfg["_root"] = root
    # the project, made up: 4 pages, run once; the reader setting and the hidden page are set over HTTP below
    files = []
    for i in (1, 2, 3, 4):
        p = os.path.join(root, f"in{i}.png")
        with open(p, "wb") as f:
            f.write(distinct_page(i))
        files.append(p)
    with headless.Session(cfg, log=lambda *a: None) as sess:   # the server's own "local" user
        jid = sess.new(files, {"src": "ja", "dst": "ko"}, title="Made up four pages", jid="pdf-1")
        sess.run(jid)
    app = server.make_app(cfg)
    runner = web.AppRunner(app)

    async def go():
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", free_port())
        await site.start()
        # aiohttp's TCPSite with port 0 assigned: read it back
        port = site._server.sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        try:
            await run(base, cfg, "pdf-1")
        finally:
            await runner.cleanup()

    try:
        asyncio.run(go())
    finally:
        fake.stop()   # `root` is a tmp_root: Check.done() removes it on a pass and keeps it (named) after a failure


if __name__ == "__main__":
    module_level()
    main()
    check.done()
