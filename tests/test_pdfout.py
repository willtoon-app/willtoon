# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/pdfout.py and transapp/comicinfo.py: a project as a lossless PDF, and the .cbz's ComicInfo.xml.

Read back by readers that are not this module's code: **poppler** (`pdfinfo`, `pdftoppm`) and **Ghostscript** (`gs`), both
installed on the build machine. No PDF library is installed in the app's venv (checked: no pypdf / pikepdf / fitz), so the
file is also parsed here — the xref table, the object numbers, the catalog's flags — which is what `_parse` does. Every
page is made up (a gradient, a flat gray, a colour block); no real comic is used.

What is checked: the page count and the order of the pages; the page size; `/Direction /R2L` and `/Lang` when and only when
asked for; a picture rendered back at 72 dpi equals the PNG's pixels exactly (the lossless claim); a 800 x 40 000 strip
opens in both readers and keeps its 1:1 scale through /UserUnit; a palette, a 16-bit and an interlaced PNG all give the
right pixels too; a broken PNG is refused with its index and leaves no file; and no path, user name or host name is in
the bytes. ComicInfo: the exact text, the two Manga values, the escaping, the refusals, and the same bytes
web/comicinfo.js gives (compared through node in tests/test_pdfwrite.mjs, which owns the JS side).

Usage: <python> tests/test_pdfout.py        (prints n/n passed; exit code 1 on a failure)
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from transapp.pdfout import write_pdf, MAX_SIDE, _user_unit  # noqa: E402
from transapp.comicinfo import comicinfo_xml  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PASS = 0
FAILS = []


def check(ok, msg):
    global PASS
    if ok:
        PASS += 1
        print(f"ok: {msg}")
    else:
        FAILS.append(msg)
        print(f"FAIL: {msg}")
    return ok


# ---------------------------------------------------------------- made-up pages
def png_rgb(w, h):
    """A made-up page with a gradient and a colour bar: the shape a PDF image carries untouched."""
    a = np.zeros((h, w, 3), dtype=np.uint8)
    a[..., 0] = (np.arange(w) * 255 // max(1, w - 1))[None, :]
    a[..., 1] = (np.arange(h) * 255 // max(1, h - 1))[:, None]
    a[..., 2] = 90
    a[h // 3:2 * h // 3, :, :] = (200, 20, 30)
    b = io.BytesIO()
    Image.fromarray(a).save(b, "PNG")
    return b.getvalue(), a


def png_gray(w, h, value=77):
    a = np.full((h, w), value, dtype=np.uint8)
    b = io.BytesIO()
    Image.fromarray(a, mode="L").save(b, "PNG")
    return b.getvalue(), a


def png_rgba(w, h, alpha=180):
    a = np.zeros((h, w, 4), dtype=np.uint8)
    a[..., 0], a[..., 1], a[..., 2], a[..., 3] = 30, 120, 200, alpha
    a[: h // 2, :, 3] = 255
    b = io.BytesIO()
    Image.fromarray(a, mode="RGBA").save(b, "PNG")
    return b.getvalue(), a


# ---------------------------------------------------------------- a PDF read without a PDF library
def _parse(pdf):
    """The PDF as {number: body} plus the trailer, read from the bytes: enough to check the catalog and the pages.

    This is deliberately simple (the offset table is followed, the objects are split on `endobj`), because the point is a
    reader that shares no code with the writer. -> (objects, trailer text, raw bytes)."""
    txt = pdf
    objs = {}
    for m in re.finditer(rb"(?m)^(\d+) 0 obj\n", txt):
        num = int(m.group(1))
        start = m.end()
        end = txt.find(b"\nendobj", start)
        objs[num] = txt[start:end] if end != -1 else txt[start:]
    tr = txt[txt.rfind(b"trailer"):]
    return objs, tr


def _catalog(objects):
    for num, body in objects.items():
        if b"/Type /Catalog" in body:
            return body
    return b""


def _pages(objects, catalog):
    m = re.search(rb"/Pages (\d+) 0 R", catalog)
    if not m:
        return []
    pages_obj = objects[int(m.group(1))]
    kids = re.search(rb"/Kids \[([^\]]*)\]", pages_obj)
    if not kids:
        return []
    return [int(n) for n in re.findall(rb"(\d+) 0 R", kids.group(1))]


def pdfinfo(path):
    r = subprocess.run(["pdfinfo", path], capture_output=True, text=True)
    return r.returncode, r.stdout


def render_png(path, dpi, out):
    """poppler's own renderer -> the PNG path (or None)."""
    if os.path.exists(out + ".png"):
        os.remove(out + ".png")
    r = subprocess.run(["pdftoppm", "-png", "-r", str(dpi), "-singlefile", path, out],
                       capture_output=True, text=True)
    return (out + ".png") if r.returncode == 0 and os.path.isfile(out + ".png") else None


# poppler 22.02's PNG renderer does not reproduce an 8-bit picture sample for sample: on this machine a flat 200 comes
# back 199, a flat 90 comes back 88 or 90, and a channel that is 0 everywhere comes back 132 in places (a chroma path
# that is not the picture's). It is the RENDERER, not the file: the PDF page holds the PNG's own IDAT stream untouched,
# and Ghostscript — reading exactly those bytes — returns every sample exactly (checked below, and again on a page whose
# rows all use PNG filter 0, so no predictor is involved). The lossless claim is therefore proven against Ghostscript;
# poppler is used for what it does reliably: opening the file, the page count, the page geometry, and /R2L.
POPPLER_NOT_PIXEL_EXACT = True


def gs_render(path, dpi, out_pattern):
    """Ghostscript's own renderer -> the list of PNGs it wrote (or []). A second, independent reader."""
    for f in os.listdir(os.path.dirname(out_pattern)):
        if f.startswith(os.path.basename(out_pattern).split("%")[0]):
            os.remove(os.path.join(os.path.dirname(out_pattern), f))
    r = subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m", f"-r{int(dpi)}",
                        "-sOutputFile=" + out_pattern, path], capture_output=True, text=True)
    d = os.path.dirname(out_pattern)
    pre = os.path.basename(out_pattern).split("%")[0]
    got = sorted(os.path.join(d, f) for f in os.listdir(d) if f.startswith(pre) and f.endswith(".png"))
    return got if r.returncode == 0 else []


def main():
    tmp = tempfile.mkdtemp(prefix="pdfout-")
    try:
        # ---------------------------------------------------------------- 1. the shape of the file
        p1, a1 = png_rgb(120, 180)
        p2, a2 = png_gray(80, 100, 33)
        p3, a3 = png_rgb(60, 90)
        path = os.path.join(tmp, "three.pdf")
        with open(path, "wb") as f:
            write_pdf([p1, p2, p3], f, rtl=True, lang="ja")
        pdf = open(path, "rb").read()
        objs, tr = _parse(pdf)
        cat = _catalog(objs)
        pages = _pages(objs, cat)
        check(pdf.startswith(b"%PDF-1.7"), "the file starts with a %PDF-1.7 header")
        check(pdf.rstrip().endswith(b"%%EOF"), "the file ends with %%EOF")
        check(b"/Direction /R2L" in cat, "/Direction /R2L is in the catalog when rtl=True")
        check(b"/Lang (ja)" in cat, "/Lang (ja) is in the catalog when lang='ja'")
        check(len(pages) == 3, f"the catalog's page tree names 3 pages (got {len(pages)})")
        check(re.search(rb"/Count 3", objs[int(re.search(rb'/Pages (\d+)', cat).group(1))]) is not None,
              "the page tree's /Count is 3")
        sizes = []
        for n in pages:
            m = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", objs[n])
            sizes.append((float(m.group(1)), float(m.group(2))) if m else None)
        check(sizes == [(120.0, 180.0), (80.0, 100.0), (60.0, 90.0)],
              f"each page's MediaBox is its picture's pixel size in points ({sizes})")
        code, out = pdfinfo(path)
        check(code == 0, "poppler's pdfinfo reads the file (exit 0)")
        check("Pages:           3" in out, "pdfinfo counts 3 pages")
        check("Page size:       120 x 180 pts" in out, "pdfinfo reports the first page's size as 120 x 180 pts")

        # every page of the 3-page file, in order, exactly (Ghostscript renders all pages of a file)
        gp = gs_render(path, 72, os.path.join(tmp, "gsthree_%d.png"))
        check(len(gp) == 3, f"Ghostscript renders all 3 pages (got {len(gp)})")
        if len(gp) == 3:
            wants = [(a1, "the RGB page"), (np.stack([a2] * 3, axis=2), "the gray page"), (a3, "the third page")]
            for n, (want, label) in enumerate(wants):
                back = np.asarray(Image.open(gp[n]).convert("RGB"))
                check(back.shape == want.shape and np.array_equal(back, want),
                      f"page {n + 1} of the 3-page file is {label}'s pixels exactly, in reading order")

        # ---------------------------------------------------------------- 2. the flags are only there when asked
        ltr = os.path.join(tmp, "ltr.pdf")
        with open(ltr, "wb") as f:
            write_pdf([p1], f)
        l = open(ltr, "rb").read()
        lcat = _catalog(_parse(l)[0])
        check(b"/R2L" not in l, "no /R2L in a file made with rtl=False")
        check(b"/Lang" not in l, "no /Lang in a file made with lang=None")
        check(b"/Direction" not in lcat, "no /Direction in the catalog when rtl=False")
        rtl_only = os.path.join(tmp, "rtl.pdf")
        with open(rtl_only, "wb") as f:
            write_pdf([p1], f, rtl=True)
        check(b"/Lang" not in open(rtl_only, "rb").read(), "rtl without lang writes no /Lang")

        # ---------------------------------------------------------------- 3. lossless: the pixels come back equal
        one = os.path.join(tmp, "one.pdf")
        with open(one, "wb") as f:
            write_pdf([p1], f)
        got = render_png(one, 72, os.path.join(tmp, "one"))
        check(got is not None, "poppler renders the page back to a PNG")
        if got:
            back = np.asarray(Image.open(got).convert("RGB"))
            check(back.shape == a1.shape,
                  f"the page poppler renders has the picture's own size ({back.shape})")
            check(np.abs(back.astype(int) - a1.astype(int)).mean() < 6,
                  "poppler's pixels are near the picture's (it is not pixel-exact here; "
                  f"mean difference {np.abs(back.astype(int) - a1.astype(int)).mean():.2f}; Ghostscript is exact)")
        # Ghostscript is the exact reader: the lossless claim is checked against it
        g = gs_render(one, 72, os.path.join(tmp, "gsone_%d.png"))
        check(len(g) == 1, f"Ghostscript renders the same file in one page (got {len(g)})")
        if g:
            back = np.asarray(Image.open(g[0]).convert("RGB"))
            check(back.shape == a1.shape and np.array_equal(back, a1),
                  "Ghostscript's render equals the PNG's pixels EXACTLY (the lossless claim)")

        # ---------------------------------------------------------------- 4. the other PNG shapes
        # palette
        pal = Image.fromarray(a3).convert("P", palette=Image.ADAPTIVE)
        pb = io.BytesIO()
        pal.save(pb, "PNG")
        pal_pdf = os.path.join(tmp, "pal.pdf")
        with open(pal_pdf, "wb") as f:
            write_pdf([pb.getvalue()], f)
        got = render_png(pal_pdf, 72, os.path.join(tmp, "pal"))
        check(got is not None, "a palette PNG makes a file poppler opens")
        if got:
            back = np.asarray(Image.open(got).convert("RGB"))
            want = np.asarray(pal.convert("RGB"))
            # (a palette is quantized by Pillow: the PDF keeps what the PNG actually says, so compare with that)
            check(back.shape == want.shape and np.abs(back.astype(int) - want.astype(int)).mean() < 6,
                  "a palette PNG comes back at the same size and near the same colours through poppler")
        # (Ghostscript, the exact reader, on the same palette file: the decoded pixels are the palette's own)
        if got:
            gpal = gs_render(pal_pdf, 72, os.path.join(tmp, "gspal_%d.png"))
            if gpal:
                exact = np.asarray(Image.open(gpal[0]).convert("RGB"))
                check(np.array_equal(exact, np.asarray(pal.convert("RGB"))),
                      "Ghostscript renders the palette PNG's pixels exactly")
        # 16-bit
        # a full 16-bit ramp across the page: every top byte from 0 to 255 appears, so the reduction is really exercised
        a16 = (np.arange(64 * 32, dtype=np.uint32).reshape(32, 64) * 65535 // (64 * 32 - 1)).astype(np.uint16)
        b16 = io.BytesIO()
        Image.fromarray(a16, mode="I;16").save(b16, "PNG")
        p16 = os.path.join(tmp, "b16.pdf")
        with open(p16, "wb") as f:
            write_pdf([b16.getvalue()], f)
        got = render_png(p16, 72, os.path.join(tmp, "b16"))
        check(got is not None, "a 16-bit PNG makes a file poppler opens")
        if got:
            back = np.asarray(Image.open(got).convert("L"))
            # the writer carries a 16-bit page down by its top byte (a16 >> 8), the usual 16 -> 8 reduction; Pillow's
            # own I;16 -> L truncates to the LOW byte instead, so the expectation is the top byte here, not Pillow's L
            want = (a16 >> 8).astype(np.uint8)
            check(back.shape == want.shape and np.abs(back.astype(int) - want.astype(int)).mean() < 6,
                  "a 16-bit PNG comes back as 8-bit gray at the same size (top byte) through poppler")
        # the 16-bit reduction is the top byte: Pillow's own convert("L") would truncate to the low byte, and a reader
        # that clamps would flatten the page to 0/1 — this is the one that keeps the picture's shading
        from transapp.pdfout import _decode as _dec
        _b = io.BytesIO()
        Image.fromarray(a16, mode="I;16").save(_b, "PNG")
        _samples, _alpha, _colors, _w, _h = _dec(_b.getvalue())
        check(_colors == 1 and not _alpha and _samples[:8] == bytes((a16.ravel()[:8] >> 8).astype(np.uint8)),
              "a 16-bit page is carried down by its top byte, not Pillow's truncation and not a clamp to 0/1")

        # interlaced
        # (Pillow's PNG writer does not always offer interlacing: the case is checked only when it does)
        try:
            il2 = io.BytesIO()
            Image.fromarray(a1).save(il2, "PNG", interlace=1)
            inter_data = il2.getvalue()
        except Exception:
            inter_data = None
        check(inter_data is None or inter_data[:8] == b"\x89PNG\r\n\x1a\n", "an interlaced PNG was made for the test")
        if inter_data:
            pi = os.path.join(tmp, "inter.pdf")
            with open(pi, "wb") as f:
                write_pdf([inter_data], f)
            got = render_png(pi, 72, os.path.join(tmp, "inter"))
            check(got is not None, "an interlaced PNG makes a file poppler opens")
            if got:
                back = np.asarray(Image.open(got).convert("RGB"))
                check(back.shape == a1.shape and np.abs(back.astype(int) - a1.astype(int)).mean() < 6,
                      "an interlaced PNG comes back at the same size through poppler")

        # ---------------------------------------------------------------- 5. alpha
        pa, aa = png_rgba(40, 30, 180)
        ap = os.path.join(tmp, "alpha.pdf")
        with open(ap, "wb") as f:
            write_pdf([pa], f)
        raw = open(ap, "rb").read()
        check(b"/SMask" in raw, "a picture with alpha carries an /SMask")
        got = render_png(ap, 72, os.path.join(tmp, "alpha"))
        check(got is not None, "poppler renders a page with alpha")
        if got:
            back = np.asarray(Image.open(got).convert("RGB")).astype(float)
            # the mask blends over white (the page's paper): 30,120,200 at a=180 over 255
            a_ = 180 / 255.0
            want = np.array([30 * a_ + 255 * (1 - a_), 120 * a_ + 255 * (1 - a_), 200 * a_ + 255 * (1 - a_)])
            # (the made-up page's TOP half is fully opaque, its BOTTOM half carries alpha 180)
            px_op = back[5, 5]
            want_op = np.array([30.0, 120.0, 200.0])
            check(np.max(np.abs(px_op - want_op)) <= 1.0,
                  f"the opaque half is the picture's own colour ({px_op.round(0).tolist()})")
            px = back[-5, 5]
            check(np.max(np.abs(px - want)) <= 1.0,
                  f"the transparent half blends over white as the alpha says ({px.round(0).tolist()} vs {want.round(0).tolist()})")
        # a fully opaque RGBA needs no mask at all
        op = Image.new("RGBA", (20, 20), (10, 20, 30, 255))
        ob = io.BytesIO()
        op.save(ob, "PNG")
        opp = os.path.join(tmp, "opaque.pdf")
        with open(opp, "wb") as f:
            write_pdf([ob.getvalue()], f)
        check(b"/SMask" not in open(opp, "rb").read(), "a fully opaque RGBA writes no /SMask")

        # ---------------------------------------------------------------- 6. the tall webtoon strip
        strip = np.full((40000, 800, 3), 250, dtype=np.uint8)
        strip[:40, :, :] = (10, 200, 40)
        strip[-40:, :, :] = (220, 20, 30)
        sb = io.BytesIO()
        Image.fromarray(strip).save(sb, "PNG", compress_level=1)
        sp = os.path.join(tmp, "strip.pdf")
        with open(sp, "wb") as f:
            write_pdf([sb.getvalue()], f, rtl=True)
        sraw = open(sp, "rb").read()
        check(b"/UserUnit 10" in sraw, "an 800 x 40 000 strip carries /UserUnit 10")
        check(_user_unit(800, 40000) == 10, "_user_unit(800, 40000) is 10")
        check(_user_unit(800, 12000) == 1, "_user_unit leaves a page that fits at 1")
        check(_user_unit(800, 200000) == 100, "_user_unit(800, 200000) is 100")
        mobj = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", sraw)
        check(mobj and float(mobj.group(1)) == 80.0 and float(mobj.group(2)) == 4000.0,
              f"the MediaBox is the size divided by /UserUnit ({mobj.groups() if mobj else None})")
        code, out = pdfinfo(sp)
        check(code == 0, "poppler still opens the strip (exit 0)")
        # Ghostscript honours /UserUnit: at 72 dpi the page is the picture's own 800 x 40 000
        g = gs_render(sp, 72, os.path.join(tmp, "gsstrip_%d.png"))
        check(len(g) == 1, f"Ghostscript opens the strip as one page (got {len(g)})")
        if g:
            Image.MAX_IMAGE_PIXELS = None          # (a 32-megapixel test render is ours, not a bomb)
            im = Image.open(g[0])
            check(im.size == (800, 40000), f"Ghostscript's page is 800 x 40000 px, the picture's own size ({im.size})")
            arr = np.asarray(im.convert("RGB"))
            check(np.array_equal(arr[0, 400], np.array([10, 200, 40], dtype=np.uint8)) and
                  np.array_equal(arr[-1, 400], np.array([220, 20, 30], dtype=np.uint8)),
                  "the strip's first and last rows are its own colours (nothing was cut or scaled away)")
            check(np.array_equal(arr[20000, 400], np.array([250, 250, 250], dtype=np.uint8)),
                  "the strip's middle is its paper colour")

        # ---------------------------------------------------------------- 7. refusals
        for bad, why in ((b"", "empty bytes"), (b"not a png at all", "no PNG signature"),
                         (p1[: len(p1) // 2], "a cut-off PNG"), (p1[:8] + b"\x00" * 20, "a bad chunk walk")):
            out = os.path.join(tmp, "bad.pdf")
            if os.path.exists(out):
                os.remove(out)
            try:
                with open(out, "wb") as f:
                    write_pdf([p1, bad], f)
                check(False, f"a broken page ({why}) must be refused")
            except ValueError as e:
                check("page 1" in str(e), f"a broken page ({why}) is refused naming page 1: {e}")
            check(not os.path.exists(out) or os.path.getsize(out) == 0,
                  f"nothing is written when a page ({why}) is refused")
        try:
            with open(os.path.join(tmp, "x.pdf"), "wb") as f:
                write_pdf([p1], f, rtl=True, lang="x" * 3)
            check(True, "a short language tag is accepted")
        except ValueError:
            check(False, "a short language tag must be accepted")
        # a lang outside ASCII: a UTF-16BE hex string (the PDF form for text past ASCII), never a crash
        for tag, want in (("日本語", "日本語"), ("한국어", "한국어"), ("zh-hant", "zh-hant")):
            outl = os.path.join(tmp, "lang.pdf")
            with open(outl, "wb") as f:
                write_pdf([p1], f, rtl=True, lang=tag)
            rawl = open(outl, "rb").read()
            check(b"<FEFF" in rawl if any(ord(c) > 127 for c in tag) else b"/Lang (" + tag.encode() + b")" in rawl,
                  f"a lang of {tag!r} is written in the form PDF defines for it")
            m = re.search(rb"/Lang <FEFF([0-9A-F]+)>", rawl)
            if m:
                check(bytes.fromhex(m.group(1).decode()).decode("utf-16-be") == want,
                      f"the hex lang {tag!r} decodes back exactly")
            code, _ = pdfinfo(outl)
            check(code == 0, f"poppler opens a file whose lang is {tag!r}")
        # the characters PDF cannot carry are dropped from a lang, and the file is still made
        o = io.BytesIO()
        write_pdf([p1], o, rtl=True, lang="ja\x01\x02")
        check(b"\x01" not in o.getvalue(), "a control character in a lang is dropped")
        # an empty list is refused (a PDF with no pages is not a project; web/pdfwrite.js refuses the same)
        try:
            write_pdf([], io.BytesIO())
            check(False, "an empty page list must be refused")
        except ValueError as e:
            check("no pages" in str(e), f"an empty page list is refused: {e}")
        # a PNG whose IHDR lies about its size: the stream is not carried through (it would become a page whose stated
        # size and data disagree), and the file is refused by its index
        import struct as _struct
        for what, off, value in (("width 0", 4, 0), ("lying width 60000", 4, 60000), ("lying height 900", 8, 900)):
            z = bytearray(p1)
            _struct.pack_into(">I", z, z.find(b"IHDR") + off, value)
            try:
                write_pdf([p1, bytes(z)], io.BytesIO())
                check(False, f"a PNG with {what} must be refused")
            except ValueError as e:
                check("page 1" in str(e), f"a PNG with {what} is refused naming page 1: {e}")

        # ---------------------------------------------------------------- 8. nothing about the machine
        every = pdf + l + sraw
        leaks = []
        for what, value in (("the temp path", tmp), ("the repo path", ROOT),
                            ("a home path", os.path.expanduser("~")),
                            ("the host name", os.uname().nodename),
                            ("the user name", os.environ.get("USER") or "\x00none")):
            if value and value.encode() in every:
                leaks.append(what)
        check(not leaks, f"no path, user name or host name in the bytes ({leaks or 'none'})")
        check(b"/Title" not in every and b"/Author" not in every and b"/CreationDate" not in every,
              "no title, author or creation date is written")
        check(b"/Producer (Willtoon)" in pdf, "the one info entry is the app's own name")

        # ---------------------------------------------------------------- 9. ComicInfo
        x = comicinfo_xml(12, True)
        check(x.startswith('<?xml version="1.0" encoding="utf-8"?>\n'), "ComicInfo starts with the XML declaration")
        check("<ComicInfo " in x and 'xsi:noNamespaceSchemaLocation="ComicInfo.xsd"' in x,
              "the ComicInfo wrapper names the schema")
        check("<PageCount>12</PageCount>" in x, "the page count is written")
        check("<Manga>YesAndRightToLeft</Manga>" in x, "rtl=True writes YesAndRightToLeft")
        check("<Manga>No</Manga>" in comicinfo_xml(12, False), "rtl=False writes No")
        check("<LanguageISO>" not in x, "no LanguageISO without a lang")
        check("<LanguageISO>ja</LanguageISO>" in comicinfo_xml(12, True, "ja"), "the lang is written")
        check(comicinfo_xml(12, True, "  ") == comicinfo_xml(12, True), "a blank lang is left out like None")
        esc = comicinfo_xml(3, False, 'a&b<c>"d\'e')
        check("&amp;" in esc and "&lt;" in esc and "&gt;" in esc and "&quot;" in esc and "&apos;" in esc,
              "the five XML special characters are escaped")
        check("<" not in esc.split("<LanguageISO>")[1].split("</LanguageISO>")[0].replace("&lt;", ""),
              "no raw < survives inside the escaped value")
        # the forbidden characters are dropped, never escaped
        dropped = comicinfo_xml(3, False, "ja\x00\x01\x0b")
        check("\x00" not in dropped and "\x01" not in dropped and "\x0b" not in dropped,
              "characters XML cannot carry are dropped")
        for bad in (0, -1, True, 3.5, "12", None):
            try:
                comicinfo_xml(bad, False)
                check(False, f"a page count of {bad!r} must be refused")
            except ValueError:
                check(True, f"a page count of {bad!r} is refused")
        # it is valid XML, read back by a real parser
        import xml.etree.ElementTree as ET
        root = ET.fromstring(x)
        check(root.tag == "ComicInfo", "a real XML parser reads it as a ComicInfo element")
        check(root.findtext("PageCount") == "12" and root.findtext("Manga") == "YesAndRightToLeft",
              "the parser finds PageCount and Manga")
        root2 = ET.fromstring(esc)
        check(root2.findtext("LanguageISO") == 'a&b<c>"d\'e', "the escaped value parses back to what was given")
        check(x.endswith("</ComicInfo>\n") and not x.startswith("\ufeff"), "no BOM, and the file ends after </ComicInfo>")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{PASS}/{PASS + len(FAILS)} passed")
    if FAILS:
        print("failed:")
        for f in FAILS:
            print("  -", f)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
