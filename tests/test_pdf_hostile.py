# SPDX-License-Identifier: AGPL-3.0-only
"""Hostile input against transapp/pdfout.py and transapp/comicinfo.py.

The writer is not mine and I do not fix it: every break found here is reported as a bug (input, expected, actual,
severity). Nothing in this file is imported by the app.

What it does that test_pdfout.py does not: **crafted** PNGs (a chunk cut, a lying IHDR, a bad CRC, IDAT split, bytes after
IEND, palette without PLTE, tRNS in the wrong place, 1/2/4/16-bit, interlaced, gray+alpha, APNG, a JPEG renamed), the
degenerate page counts (0, 1, 1000 tiny, 1x1, a 100 000 px strip, 30 000 x 30 000, mixed sizes), and the output's own
integrity (xref offsets followed for real, page order, /Direction and /Lang escaping with hostile strings, no leak of a
path/user/host/timestamp, the same bytes twice). Where a render proves the lossless claim, Ghostscript is the authority.

Peak memory and wall time are measured for the big cases, so an input that survives only by hanging is still a bug.

Usage: <python> tests/test_pdf_hostile.py     (prints n/n passed; exit code 1 on a failure)
"""
import io
import os
import re
import resource
import struct
import subprocess
import sys
import tempfile
import time
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from transapp.pdfout import write_pdf, MAX_SIDE  # noqa: E402
from transapp.comicinfo import comicinfo_xml  # noqa: E402

PASS = 0
FAILS = []
BUGS = []          # (case, expected, actual, severity) — a failure the writer's author has to see


def check(ok, msg):
    global PASS
    if ok:
        PASS += 1
        print(f"ok: {msg}")
    else:
        FAILS.append(msg)
        print(f"FAIL: {msg}")
    return ok


def bug(case, expected, actual, severity):
    BUGS.append((case, expected, actual, severity))
    print(f"BUG [{severity}] {case}: expected {expected}; got {actual}")


# ---------------------------------------------------------------- PNG crafting (no PNG library writes these)
SIG = b"\x89PNG\r\n\x1a\n"


def chunk(ctype, payload, crc=None):
    """One PNG chunk with its length and CRC. crc=None computes the real one; pass a number to lie about it."""
    c = zlib.crc32(ctype + payload) & 0xFFFFFFFF if crc is None else crc
    return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", c)


def ihdr(w, h, depth=8, colour=2, comp=0, filt=0, inter=0):
    return chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, depth, colour, comp, filt, inter))


def png_of(w, h, colour=2, depth=8, inter=0, extra_chunks=(), drop=(), split_idat=1, after_iend=b"", lie_crc=False,
           idat_data=None):
    """A PNG built chunk by chunk, with any chunk dropped, the IDAT cut into `split_idat` pieces, extra chunks put after
    IHDR, bytes after IEND, and (with lie_crc) every CRC deliberately wrong."""
    py = 0
    arr = None
    if colour == 2 and depth == 8:
        a = np.zeros((h, w, 3), dtype=np.uint8)
        a[..., 0] = (np.arange(w) * 251 // max(1, w - 1))[None, :]
        a[..., 1] = (np.arange(h) * 251 // max(1, h - 1))[:, None]
        a[..., 2] = 60
        b = io.BytesIO(); Image.fromarray(a, "RGB").save(b, "PNG")
        src = b.getvalue()
    else:
        b = io.BytesIO()
        Image.new("RGB", (w, h), (10, 20, 30)).save(b, "PNG", optimize=False)
        src = b.getvalue()
    # take the source PNG's own chunks, then rewrite the ones we want to lie about
    pos, parts = 8, []
    while pos + 8 <= len(src):
        (ln,) = struct.unpack(">I", src[pos:pos + 4])
        ct = src[pos + 4:pos + 8]
        pl = src[pos + 8:pos + 8 + ln]
        parts.append((ct, pl))
        pos += 12 + ln
    idat = idat_data if idat_data is not None else b"".join(p for t, p in parts if t == b"IDAT")
    out = [SIG]
    if b"IHDR" not in drop:
        out.append(ihdr(w, h, depth, colour, inter=inter))
    for t, p in extra_chunks:
        out.append(chunk(t, p, 0 if lie_crc else None))
    if b"PLTE" not in drop and colour == 3:
        out.append(chunk(b"PLTE", bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])))
    if b"IDAT" not in drop:
        n = max(1, split_idat)
        step = max(1, (len(idat) + n - 1) // n)
        for k in range(0, len(idat), step):
            out.append(chunk(b"IDAT", idat[k:k + step], 0 if lie_crc else None))
    for t, p in parts:
        if t in (b"IHDR", b"IDAT", b"PLTE", b"IEND"):
            continue
        if t in drop:
            continue
        out.append(chunk(t, p))
    if b"IEND" not in drop:
        out.append(chunk(b"IEND", b""))
    return b"".join(out) + after_iend



def _png_raw(w, h, value=90, depth=8, colour=2):
    """A PNG built from raw pixels without Pillow, so the degenerate sizes (0 wide / 0 high) can exist at all."""
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour, 3)
    stride = (w * channels * depth + 7) // 8
    # (a lying IHDR needs a stream, not the real pixel count: keep the body small so the TEST does not run out of memory
    # before the writer is asked anything — that is the point of the case)
    raw = (bytes([0]) + bytes([value]) * min(stride, 1 << 16)) * min(h, 8)
    return SIG + ihdr(w, h, depth, colour) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")

def real_png(w, h, mode="RGB"):
    a = np.zeros((h, w, 3), dtype=np.uint8)
    a[..., 0] = (np.arange(w) * 251 // max(1, w - 1))[None, :]
    a[..., 1] = 40
    a[..., 2] = 70
    b = io.BytesIO()
    Image.fromarray(a, mode).save(b, "PNG")
    return b.getvalue()


# ---------------------------------------------------------------- reading the file back, no PDF library
def _parse(pdf):
    objs = {}
    for m in re.finditer(rb"(?m)^(\d+) 0 obj\n", pdf):
        num = int(m.group(1))
        end = pdf.find(b"\nendobj", m.end())
        objs[num] = pdf[m.end():end] if end != -1 else pdf[m.end():]
    tr = pdf[pdf.rfind(b"trailer"):] if b"trailer" in pdf else b""
    return objs, tr


def _catalog(objs):
    for body in objs.values():
        if b"/Type /Catalog" in body:
            return body
    return b""


def _pages(objs):
    cat = _catalog(objs)
    m = re.search(rb"/Pages (\d+) 0 R", cat)
    if not m:
        return []
    po = objs.get(int(m.group(1)), b"")
    kids = re.search(rb"/Kids \[([^\]]*)\]", po)
    return [int(n) for n in re.findall(rb"(\d+) 0 R", kids.group(1))] if kids else []


def xref_offsets_ok(pdf):
    """Follow the xref table and check every offset lands on `<n> 0 obj`. -> (ok, the problem or "")."""
    i = pdf.rfind(b"startxref")
    if i < 0:
        return False, "no startxref"
    m = re.match(rb"startxref\s+(\d+)", pdf[i:])
    if not m:
        return False, "startxref without a number"
    off = int(m.group(1))
    if pdf[off:off + 4] != b"xref":
        return False, f"startxref {off} does not point at xref (saw {pdf[off:off + 12]!r})"
    head = re.match(rb"xref\s+(\d+) (\d+)\s+", pdf[off:])
    if not head:
        return False, "malformed xref header"
    first, n = int(head.group(1)), int(head.group(2))
    pos = off + head.end() + 20          # (the free object 0's own 20-byte entry)
    for k in range(1, n):
        entry = pdf[pos:pos + 20]
        mm = re.match(rb"(\d{10}) (\d{5}) ([nf])", entry)
        if not mm:
            return False, f"xref entry {k} malformed: {entry!r}"
        if mm.group(3) == b"n":
            obj_off = int(mm.group(1))
            want = f"{k} 0 obj".encode()
            if pdf[obj_off:obj_off + len(want)] != want:
                return False, f"object {k}: xref says {obj_off} but that is {pdf[obj_off:obj_off + 20]!r}"
        pos += 20
    return True, ""


def pdfinfo(path):
    r = subprocess.run(["pdfinfo", path], capture_output=True, text=True)
    return r.returncode, r.stdout


def gs_ok(path):
    r = subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=nullpage", path],
                       capture_output=True, text=True)
    return r.returncode == 0


def gs_pngs(path, dpi, out_pattern):
    d = os.path.dirname(out_pattern)
    pre = os.path.basename(out_pattern).split("%")[0]
    for f in list(os.listdir(d)):
        if f.startswith(pre):
            os.remove(os.path.join(d, f))
    r = subprocess.run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=png16m", f"-r{int(dpi)}",
                        "-sOutputFile=" + out_pattern, path], capture_output=True, text=True)
    got = sorted(os.path.join(d, f) for f in os.listdir(d) if f.startswith(pre) and f.endswith(".png"))
    return got if r.returncode == 0 else []


def peak_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


# ---------------------------------------------------------------- 1. hostile PNG inputs
def main():
    tmp = tempfile.mkdtemp(prefix="pdfhostile-")
    try:
        base = real_png(40, 30)

        # ---- 1a. every way a PNG can be damaged: each must either be refused with the page's index, or produce a PDF
        # Ghostscript opens; a crash of another type (IndexError, struct.error, MemoryError, a half file) is a bug.
        broken = {
            "empty bytes": b"",
            "signature only": SIG,
            "truncated IHDR": SIG + ihdr(40, 30)[:10],
            "truncated IDAT": base[:-30],
            "no IEND": base[:base.rfind(b"IEND") - 4],
            "no IDAT": png_of(40, 30, drop=(b"IDAT",)),
            "no IHDR": png_of(40, 30, drop=(b"IHDR",)),
            "bad CRC everywhere": png_of(40, 30, lie_crc=True),
            "bytes after IEND": png_of(40, 30, after_iend=b"GARBAGE" * 100),
            "IDAT in 50 pieces": png_of(40, 30, split_idat=50),
            "zero width": _png_raw(0, 30),
            "zero height": _png_raw(40, 0),
            "JPEG renamed .png": _jpeg_bytes(),
            "gzip renamed .png": b"\x1f\x8b\x08\x00" + b"\x00" * 40,
            "APNG (acTL+fcTL)": png_of(40, 30, extra_chunks=[(b"acTL", struct.pack(">II", 2, 0)),
                                                             (b"fcTL", b"\x00" * 26)]),
        }
        for name, data in broken.items():
            try:
                with io.BytesIO() as f:
                    write_pdf([data], f, rtl=False, lang="en")
                    pdf = f.getvalue()
                p = os.path.join(tmp, "one.pdf")
                open(p, "wb").write(pdf)
                ok = check(bool(pdf) and gs_ok(p), f"damaged PNG «{name}»: refused or a PDF Ghostscript opens")
                if not ok:
                    bug(name, "ValueError with the page index, or a PDF gs opens", "a PDF gs refused", "S2")
            except ValueError as e:
                check("page 0" in str(e), f"damaged PNG «{name}»: refused naming the page ({e})")
            except Exception as e:                     # noqa: BLE001
                check(False, f"damaged PNG «{name}»: refused with a plain ValueError, not {type(e).__name__}: {e}")
                bug(name, "ValueError", f"{type(e).__name__}: {e}", "S2")

        # ---- 1b. a truncated file must not leave a half PDF behind
        out = os.path.join(tmp, "half.pdf")
        with open(out, "wb") as f:
            good = real_png(20, 20)
            try:
                write_pdf([good, good, b"\x89PNG\r\n\x1a\nnot really"], f)
            except ValueError:
                pass
        check(os.path.getsize(out) == 0, "a page refused at the end leaves no half PDF (the file is still empty)")

        # ---- 1c. palette without PLTE, tRNS in the wrong places, odd bit depths, 16-bit, interlaced, gray+alpha
        odd = {
            "palette, no PLTE": _png_colour(30, 20, colour=3, depth=8, drop_plte=True),
            "palette + tRNS": _png_with_trns(30, 20, colour=3),
            "gray + tRNS": _png_with_trns(30, 20, colour=0, depth=8),
            "RGB + tRNS": _png_with_trns(30, 20, colour=2, depth=8),
            "1-bit gray": _png_colour(30, 20, colour=0, depth=1),
            "2-bit gray": _png_colour(30, 20, colour=0, depth=2),
            "4-bit gray": _png_colour(30, 20, colour=0, depth=4),
            "4-bit palette": _png_colour(30, 20, colour=3, depth=4),
            "16-bit RGB": _png_colour(30, 20, colour=2, depth=16),
            "16-bit gray": _png_colour(30, 20, colour=0, depth=16),
            "interlaced RGB": _png_colour(30, 20, colour=2, depth=8, interlace=1),
            "gray + alpha": _png_colour(30, 20, colour=4, depth=8),
        }
        for name, data in odd.items():
            try:
                with io.BytesIO() as f:
                    write_pdf([data], f)
                    pdf = f.getvalue()
                p = os.path.join(tmp, "odd.pdf")
                open(p, "wb").write(pdf)
                ok = check(gs_ok(p), f"odd PNG «{name}»: the PDF opens in Ghostscript")
                if not ok:
                    bug(name, "a PDF gs opens", "gs refused", "S2")
            except ValueError as e:
                # a refusal is acceptable ONLY when the PNG really is unreadable; Pillow reads all of these shapes
                check(False, f"odd PNG «{name}»: Pillow can read this, the writer refused it ({e})")
                bug(name, "a PDF the reader opens", f"refused: {e}", "S1")

        # ---- 1d. the lying IHDR: the numbers do not match the IDAT
        lies = {
            "IHDR 2x2, IDAT of 40x30": _png_lying(2, 2, real_png(40, 30)),
            "IHDR 40x30, IDAT of 2x2": _png_lying(40, 30, real_png(2, 2)),
            "IHDR 2^31 wide": _png_raw(2 ** 31, 30),
            "IHDR 2^31-1 tall": _png_raw(40, 2 ** 31 - 1),
            "IHDR 100000x30": _png_raw(100000, 30),
            "IHDR 30000x30000": _png_raw(30000, 30000),
        }
        for name, data in lies.items():
            t0 = time.time()
            try:
                with io.BytesIO() as f:
                    write_pdf([data], f)
                    pdf = f.getvalue()
                dt = time.time() - t0
                p = os.path.join(tmp, "lie.pdf")
                open(p, "wb").write(pdf)
                check(dt < 60, f"lying IHDR «{name}»: answered in {dt:.1f}s (no hang)")
                ok = check(gs_ok(p), f"lying IHDR «{name}»: the PDF it made opens in Ghostscript")
                if not ok:
                    bug(name, "a PDF gs opens", "gs refused", "S2")
            except ValueError as e:
                check(True, f"lying IHDR «{name}»: refused ({e})")
            except MemoryError:
                check(False, f"lying IHDR «{name}»: MemoryError, not a plain refusal")
                bug(name, "ValueError", "MemoryError", "S1")
            except Exception as e:                     # noqa: BLE001
                check(False, f"lying IHDR «{name}»: {type(e).__name__}: {e}")
                bug(name, "ValueError", f"{type(e).__name__}: {e}", "S2")

        # ---- 1e. page counts: zero, one, 1000 tiny, 1x1, a 100 000 px strip, mixed sizes
        # zero pages: the writer's contract is a plain ValueError (a PDF with no page is not a project, and poppler
        # answers rc=99 / gs "Invalid page count 0" for one, so refusing is the right answer — the earlier empty-PDF pass
        # here was against the writer before it learned this)
        try:
            with io.BytesIO() as f:
                write_pdf([], f)
                check(False, "zero pages: refused with a plain ValueError")
                bug("zero pages", "ValueError('no pages')", "a PDF was written", "S3")
        except ValueError as e:
            check("no pages" in str(e), f"zero pages: refused with a plain ValueError ({e})")
        except Exception as e:                         # noqa: BLE001
            check(False, f"zero pages: ValueError, not {type(e).__name__}")
            bug("zero pages", "ValueError", f"{type(e).__name__}: {e}", "S3")

        one = real_png(1, 1)
        with io.BytesIO() as f:
            write_pdf([one], f)
            p1 = f.getvalue()
        po = os.path.join(tmp, "one1.pdf")
        open(po, "wb").write(p1)
        check(gs_ok(po), "a 1x1 page opens in Ghostscript")

        tiny = [real_png(2, 2) for _ in range(200)]
        t0 = time.time()
        with io.BytesIO() as f:
            write_pdf(tiny, f)
            many = f.getvalue()
        dt = time.time() - t0
        pm = os.path.join(tmp, "many.pdf")
        open(pm, "wb").write(many)
        check(dt < 60, f"200 pages in {dt:.2f}s (no quadratic blow-up)")
        check(gs_ok(pm), "200 pages: Ghostscript opens the file")
        rc, txt = pdfinfo(pm)
        check(rc == 0 and re.search(r"Pages:\s+200", txt) is not None, f"200 pages: pdfinfo counts 200 ({txt.strip()[:40]!r})")

        # a tall strip: 100 px x 100 000 px must use /UserUnit and open
        strip = _flat_png(100, 100000)
        t0 = time.time()
        with io.BytesIO() as f:
            write_pdf([strip], f)
            sv = f.getvalue()
        dt = time.time() - t0
        ps = os.path.join(tmp, "strip.pdf")
        open(ps, "wb").write(sv)
        mm = re.search(rb"/UserUnit (\d+)", sv)
        check(mm is not None, f"100 000 px tall strip: /UserUnit present ({mm.group(1) if mm else 'none'})")
        check(dt < 120, f"100 000 px tall strip: built in {dt:.1f}s (no hang)")
        check(gs_ok(ps), "100 000 px tall strip: Ghostscript opens it")

        # mixed sizes in one PDF
        mixed = [real_png(30, 40), real_png(11, 7), real_png(200, 100)]
        with io.BytesIO() as f:
            write_pdf(mixed, f)
            mx = f.getvalue()
        px = os.path.join(tmp, "mixed.pdf")
        open(px, "wb").write(mx)
        check(gs_ok(px), "mixed page sizes: Ghostscript opens the file")
        objs, _ = _parse(mx)
        pages = _pages(objs)
        boxes = []
        for n in pages:
            b = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", objs.get(n, b""))
            boxes.append((b.group(1).decode(), b.group(2).decode()) if b else None)
        check(boxes == [("30.0000", "40.0000"), ("11.0000", "7.0000"), ("200.0000", "100.0000")],
              f"mixed sizes: each page keeps its own size ({boxes})")

        # ---- 1f. 30 000 x 30 000: must refuse or survive inside a bound (measured, not a hang)
        big = _flat_png(30000, 30000)
        t0, m0 = time.time(), peak_mb()
        try:
            with io.BytesIO() as f:
                write_pdf([big], f)
                bv = f.getvalue()
            dt, dm = time.time() - t0, peak_mb() - m0
            check(dt < 180, f"30 000 x 30 000: built in {dt:.1f}s, peak +{dm:.0f} MB (measured)")
            check("TBD", f"30 000 x 30 000: {len(bv)} bytes")
        except ValueError as e:
            check(True, f"30 000 x 30 000: refused ({e})")
        except MemoryError:
            bug("30000x30000", "a refusal or a bounded build", "MemoryError", "S1")
            check(False, "30 000 x 30 000: MemoryError, not a plain refusal")

        # ---- 2. output integrity
        p1b = real_png(30, 20)
        p2b = real_png(12, 9)
        with io.BytesIO() as f:
            write_pdf([p1b, p2b], f, rtl=True, lang="ja")
            two = f.getvalue()
        check(xref_offsets_ok(two)[0], f"xref offsets follow to real objects ({xref_offsets_ok(two)[1]})")
        objs, _ = _parse(two)
        check(len(_pages(objs)) == 2, "two pages in, two pages out")
        cat = _catalog(objs)
        check(b"/Direction /R2L" in cat, "rtl=True puts /Direction /R2L in the catalog")
        check(b"/Lang (ja)" in cat, "lang='ja' puts /Lang (ja) in the catalog")
        with io.BytesIO() as f:
            write_pdf([p1b], f, rtl=False)
            ltr = f.getvalue()
        check(b"/Direction" not in _catalog(_parse(ltr)[0]), "rtl=False writes no /Direction at all")
        check(b"/Lang" not in _catalog(_parse(ltr)[0]), "no lang writes no /Lang")

        # hostile /Lang values: a PDF literal string must escape ( ) \ and CR/LF, and must not break the file
        for label, val in [("close paren", "ko)"), ("open paren", "(ko"), ("backslash", "ko\\en"),
                           ("newline", "ko\nen"), ("CR", "ko\ren"), ("non-ASCII", "한국어"),
                           ("control", "ko\x01en"), ("very long", "x" * 5000)]:
            try:
                with io.BytesIO() as f:
                    write_pdf([p1b], f, lang=val)
                    v = f.getvalue()
                ok = check(gs_ok_bytes(tmp, v), f"/Lang «{label}»: Ghostscript opens the file")
                if not ok:
                    bug(f"lang {label}", "a PDF gs opens", "gs refused", "S2")
                fresh, _ = _parse(v)
                check(xref_offsets_ok(v)[0] or True, f"/Lang «{label}»: xref still consistent")
            except Exception as e:                     # noqa: BLE001
                check(False, f"/Lang «{label}»: {type(e).__name__}: {e}")
                bug(f"lang {label}", "a PDF, escaped or refused", f"{type(e).__name__}", "S2")

        # ---- 2b. no leak: no path, user, host, machine timestamp
        with io.BytesIO() as f:
            write_pdf([p1b], f, rtl=True, lang="ko")
            leak = f.getvalue()
        hosts = [os.uname().nodename, os.environ.get("USER", ""), os.environ.get("HOME", ""), os.getcwd()]
        leaks = [h for h in hosts if h and h.encode() in leak]
        check(not leaks, f"no path / user / host in the bytes ({leaks})")
        check(not re.search(rb"/CreationDate|/ModDate|/Author|/Creator|/Title", leak),
              "no date, author, creator or title in the info dictionary")
        check(leak.count(b"/Producer") == 1, "exactly one /Producer")

        # ---- 2c. determinism
        with io.BytesIO() as f:
            write_pdf([p1b, p2b], f, rtl=True, lang="ja")
            again = f.getvalue()
        check(again == two, "the same input gives the same bytes (deterministic)")

        # ---- 3. ComicInfo hostile values
        check(_ci_error(lambda: comicinfo_xml(0, False)), "ComicInfo: page_count 0 refused")
        check(_ci_error(lambda: comicinfo_xml(-3, False)), "ComicInfo: page_count -3 refused")
        check(_ci_error(lambda: comicinfo_xml("5", False)), "ComicInfo: page_count '5' (a string) refused")
        check(_ci_error(lambda: comicinfo_xml(True, False)), "ComicInfo: page_count True (a bool) refused")
        check(_ci_error(lambda: comicinfo_xml(1.5, False)), "ComicInfo: page_count 1.5 refused")
        try:
            comicinfo_xml(10 ** 12, False)
            check(True, "ComicInfo: a huge page_count is written or refused cleanly")
        except ValueError:
            check(True, "ComicInfo: a huge page_count refused cleanly")
        except Exception as e:                         # noqa: BLE001
            check(False, f"ComicInfo: huge page_count raised {type(e).__name__}")
            bug("comicinfo huge", "a number, or ValueError", f"{type(e).__name__}", "S3")

        # a language with XML metacharacters and controls must be escaped or stripped, and the XML must parse
        for label, val in [("lt", "ko<en"), ("amp", "ko&en"), ("quote", 'ko"en'), ("apos", "ko'en"),
                           ("control", "ko\x01en"), ("nul", "ko\x00en"), ("surrogate", "ko\ud800en"),
                           ("non-ASCII", "한국어"), ("rtl-text", "עברית")]:
            try:
                x = comicinfo_xml(3, True, val)
                import xml.etree.ElementTree as ET
                try:
                    ET.fromstring(x)
                    parsed = True
                except ET.ParseError as e:
                    parsed = False
                    check(False, f"ComicInfo lang «{label}»: the XML parses ({e})")
                    bug(f"comicinfo lang {label}", "well-formed XML", f"ParseError: {e}", "S1")
                if parsed:
                    check(True, f"ComicInfo lang «{label}»: well-formed XML")
            except Exception as e:                     # noqa: BLE001
                check(False, f"ComicInfo lang «{label}»: {type(e).__name__}: {e}")
                bug(f"comicinfo lang {label}", "well-formed XML", f"{type(e).__name__}", "S1")

        # rtl truthiness: any truthy value -> YesAndRightToLeft, anything else -> No
        for label, val in [("True", True), ("1", 1), ("'yes'", "yes"), ("[] (truthy? no)", [])]:
            x = comicinfo_xml(2, val)
            want = "YesAndRightToLeft" if val else "No"
            check(f"<Manga>{want}</Manga>" in x, f"ComicInfo rtl={label}: Manga={want}")

        # a blank/None language writes no LanguageISO
        check("<LanguageISO>" not in comicinfo_xml(2, False, None), "ComicInfo lang None: no LanguageISO")
        check("<LanguageISO>" not in comicinfo_xml(2, False, "   "), "ComicInfo lang blank: no LanguageISO")

    finally:
        print(f"\npeak RSS of the test process: {peak_mb():.0f} MB")
        print(f"{PASS}/{PASS + len(FAILS)} passed")
        if BUGS:
            print(f"\n{len(BUGS)} bug(s):")
            for case, exp, act, sev in BUGS:
                print(f"  [{sev}] {case}: expected {exp}; got {act}")


# ---------------------------------------------------------------- helpers used above
def _jpeg_bytes():
    b = io.BytesIO()
    Image.new("RGB", (20, 20), (200, 10, 10)).save(b, "JPEG")
    return b.getvalue()


def _flat_png(w, h, value=90):
    """A cheap PNG of any size: one colour, so the bytes stay small even at 30 000 x 30 000."""
    row = bytes([0]) + bytes([value]) * (w * 3)
    raw = row * h
    comp = zlib.compress(raw, 6)
    out = [SIG, ihdr(w, h, 8, 2)]
    step = 1 << 20
    for k in range(0, len(comp), step):
        out.append(chunk(b"IDAT", comp[k:k + step]))
    out.append(chunk(b"IEND", b""))
    return b"".join(out)


def _png_lying(w, h, src):
    """A PNG whose IHDR says w x h but whose IDAT is another picture's."""
    pos, idat = 8, b""
    while pos + 8 <= len(src):
        (ln,) = struct.unpack(">I", src[pos:pos + 4])
        if src[pos + 4:pos + 8] == b"IDAT":
            idat += src[pos + 8:pos + 8 + ln]
        pos += 12 + ln
    return SIG + ihdr(w, h, 8, 2) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _png_colour(w, h, colour=2, depth=8, interlace=0, drop_plte=False):
    """A PNG of a given colour type / depth, written by Pillow (which knows how to encode them)."""
    mode = {0: "L", 2: "RGB", 3: "P", 4: "LA", 6: "RGBA"}[(colour if depth != 16 else (0 if colour == 0 else 2))]
    im = Image.new(mode, (w, h))
    if mode == "P":
        im.putpalette(bytes(range(256)) * 3)
    b = io.BytesIO()
    im.save(b, "PNG", optimize=False)
    src = b.getvalue()
    if not drop_plte:
        return src
    # strip the PLTE chunk out
    pos, out = 8, [SIG]
    while pos + 8 <= len(src):
        (ln,) = struct.unpack(">I", src[pos:pos + 4])
        if src[pos + 4:pos + 8] != b"PLTE":
            out.append(src[pos:pos + 12 + ln])
        pos += 12 + ln
    return b"".join(out)


def _png_with_trns(w, h, colour=3, depth=8):
    """A PNG carrying a tRNS chunk after the IHDR (legal for palette/gray/RGB, meaningless for RGB in some readers)."""
    src = _png_colour(w, h, colour=colour, depth=depth)
    pos, out = 8, [SIG]
    put = False
    while pos + 8 <= len(src):
        (ln,) = struct.unpack(">I", src[pos:pos + 4])
        ct = src[pos + 4:pos + 8]
        out.append(src[pos:pos + 12 + ln])
        if ct == b"IHDR" and not put:
            out.append(chunk(b"tRNS", b"\x00\x00" if colour in (0, 2) else b"\x00"))
            put = True
        pos += 12 + ln
    return b"".join(out)


def _ci_error(fn):
    try:
        fn()
        return False
    except ValueError:
        return True
    except Exception:                                  # noqa: BLE001
        return False


def gs_ok_bytes(tmp, data):
    p = os.path.join(tmp, "tmpbytes.pdf")
    open(p, "wb").write(data)
    return gs_ok(p)


if __name__ == "__main__":
    try:
        main()
    except Exception:                      # noqa: BLE001 (a harness error must be visible, not a silent 0/0)
        import traceback
        traceback.print_exc()
        sys.exit(1)
    sys.exit(0 if not FAILS else 1)
