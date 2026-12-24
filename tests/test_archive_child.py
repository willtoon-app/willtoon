# SPDX-License-Identifier: AGPL-3.0-only
"""Reader archives (.rar / .cbr, .7z / .cb7) are read by the decode child (transapp/pageimport.py archive()), never in
the server: a crash, a memory bomb or a hang in libarchive ends that child with a plain sentence naming the file, and
the server goes on. The child opens only the format the file's first bytes name (RAR 4, RAR 5, 7z), with no filter;
its pages come in name order; check_uploads opens every page of a rar / 7z / epub as it does a zip's; the server moves
only regular files the child wrote, as many as were asked for. Also: an encrypted zip is called password-protected,
and an epub's XML files have a size cap. Made-up files only; no network, no GPU.

Usage: <python> tests/test_archive_child.py
"""
import gzip
import io
import json
import os
import shutil
import signal
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import download, pageimport  # noqa: E402

check = Check()
root = tmp_root("archchild_")
RED, GREEN = (255, 0, 0), (0, 255, 0)


def png(color=(30, 60, 90), w=40, h=60):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


P = png()


def fresh(name):
    d = os.path.join(root, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def attempt(fn):
    """("ok", result) | ("refused", sentence) | ("error", what) — never raises, so every check runs on any tree."""
    try:
        return ("ok", fn())
    except ValueError as e:
        return ("refused", str(e))
    except Exception as e:   # a tree without the rule (a missing function or argument) fails its check, not the file
        return ("error", f"{type(e).__name__}: {e}")


def _la():
    try:
        import libarchive
        return libarchive
    except Exception:
        return None


LA = _la()


def written(files, fmt):
    """{name: bytes} in this order -> an archive libarchive itself writes (7zip, ustar, mtree)."""
    from libarchive.entry import ArchiveEntry

    class File(ArchiveEntry):
        def __init__(self, name, data):
            super().__init__(pathname=name, filetype=0o100000, size=len(data), perm=0o644)
            self._data = data

        def get_blocks(self):
            yield self._data
    d = fresh("mk_" + str(len(os.listdir(root))))
    path = os.path.join(d, "a.bin")
    with LA.file_writer(path, fmt) as arc:
        arc.add_entries([File(n, b) for n, b in files.items()])
    with open(path, "rb") as f:
        return f.read()


def seven(files):
    return written(files, "7zip")


def _rar_header(htype, hflags, payload):
    size = 7 + len(payload)
    common = struct.pack("<BHH", htype, hflags, size)
    return struct.pack("<H", zlib.crc32(common + payload) & 0xffff) + common + payload


def rar4(files):
    """A stored RAR 4 archive laid out byte by byte (no RAR writer is needed), its files in this order."""
    out = bytearray(b"Rar!\x1a\x07\x00")
    out += _rar_header(0x73, 0x0000, b"\x00" * 6)
    for name, data in files.items():
        namefield = name.encode() + b"\x00"
        payload = struct.pack("<IIBIIBBHI", len(data), len(data), 0x02, zlib.crc32(data) & 0xffffffff, 0x50000000,
                              20, 0x30, len(namefield), 0x20) + namefield
        out += _rar_header(0x74, 0x0000, payload) + data
    out += _rar_header(0x7b, 0x4000, b"")
    return bytes(out)


def epub(pages, container_pad=0):
    """A made-up fixed-layout epub: one picture per spine item, in this order. container_pad: bytes of an XML comment
    put into META-INF/container.xml."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?>' + ("<!--" + "x" * container_pad + "-->" if container_pad else "")
                   + '<container><rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        items = "".join(f'<item id="p{i}" href="{n}" media-type="image/png"/>' for i, n in enumerate(pages))
        refs = "".join(f'<itemref idref="p{i}"/>' for i in range(len(pages)))
        for name, blob in pages.items():
            z.writestr("OEBPS/" + name, blob)
        z.writestr("OEBPS/content.opf",
                   f'<?xml version="1.0"?><package><manifest>{items}</manifest><spine>{refs}</spine></package>')
    return buf.getvalue()


def locked(data):
    """A zip with bit 0 of every entry's general purpose flag set (encrypted, a password asked): what a zip program
    writes for a password, without its cipher (this machine has no zip program; the flag is what is read)."""
    b = bytearray(data)
    for sign, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = b.find(sign)
        while i >= 0:
            b[i + at] |= 1
            i = b.find(sign, i + 4)
    return bytes(b)


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for n, blob in files.items():
            z.writestr(n, blob)
    return buf.getvalue()


def colour(d, name):
    with Image.open(os.path.join(d, name)) as im:
        return im.convert("RGB").getpixel((1, 1))


def leftovers(parent):
    return sorted(x for x in os.listdir(parent) if x.startswith(("arc_", "decode_")))


class Children(object):
    """Records every process pageimport starts (and may do something to it right after it starts)."""
    def __init__(self, after=None):
        self.real, self.after, self.started = pageimport.subprocess.Popen, after, []

    def __enter__(self):
        def popen(*a, **kw):
            p = self.real(*a, **kw)
            self.started.append(p)
            if self.after:
                self.after(p)
            return p
        pageimport.subprocess.Popen = popen
        return self

    def __exit__(self, *exc):
        pageimport.subprocess.Popen = self.real
        return False


if not LA:
    check(True, "skipped: libarchive-c is not installed (the rar / 7z checks need it to write their made-up archives)")
else:
    good7, goodr = seven({"001.png": P, "002.png": P}), rar4({"001.png": P})
    up = os.path.join(root, "up")
    os.makedirs(up, exist_ok=True)

    # ---- libarchive runs in a child, never in this process
    with Children() as kids:
        got = attempt(lambda: download.check_uploads([("a.cb7", good7)], 10, up))
    check(got == ("ok", 2) and len(kids.started) == 1,
          f"check_uploads reads a .cb7 in one decode child ({got}, {len(kids.started)} child(ren))")
    with Children() as kids:
        got = attempt(lambda: download.extract_rar(goodr, fresh("one_child"), 0, 10, "a.cbr", tmp_parent=up))
    check(got == ("ok", 1) and len(kids.started) == 1,
          f"extract_rar reads a .cbr in one decode child ({got}, {len(kids.started)} child(ren))")

    # ---- a child that dies: a plain sentence for that file, nothing written, nothing left, and the server goes on
    for sig in (signal.SIGSEGV, signal.SIGKILL):
        d = fresh(f"crash_{sig.name}")
        with Children(after=lambda p, sig=sig: os.kill(p.pid, sig)) as kids:
            got = attempt(lambda: download.extract_7z(good7, d, 0, 10, "crash.cb7", tmp_parent=up))
        died = bool(kids.started) and kids.started[0].returncode == -sig
        check(got == ("refused", "crash.cb7 cannot be read here; re-pack it as .cbz") and died
              and os.listdir(d) == [] and leftovers(up) == [],
              f"a decode child killed by {sig.name} while it reads a .cb7: a plain sentence for that file, nothing "
              f"written or left over ({got}, returncode {kids.started[0].returncode if kids.started else None})")
    with Children(after=lambda p: os.kill(p.pid, signal.SIGSEGV)):
        got = attempt(lambda: download.check_uploads([("a.png", P), ("crash.cbr", goodr)], 10, up))
    check(got == ("refused", "crash.cbr cannot be read here; re-pack it as .cbz"),
          f"check_uploads with a decode child that crashes: the archive is named ({got})")
    d = fresh("after_crash")
    got = attempt(lambda: download.extract_7z(good7, d, 0, 10, "after.cb7", tmp_parent=up))
    check(got == ("ok", 2) and sorted(os.listdir(d)) == ["001.png", "002.png"],
          f"after the crashes this process reads the next archive as ever ({got})")

    d = fresh("over_memory")
    got = attempt(lambda: download.extract_7z(good7, d, 0, 10, "mem.cb7", tmp_parent=up, decode={"memory_mb": 40}))
    check(got == ("refused", "mem.cb7 cannot be read here; re-pack it as .cbz") and os.listdir(d) == []
          and leftovers(up) == [],
          f"a decode child over its memory limit (40 MB): a plain sentence for that file ({got})")
    d = fresh("over_time")
    got = attempt(lambda: download.extract_7z(good7, d, 0, 10, "slow.cb7", tmp_parent=up, decode={"seconds": 0.05}))
    check(got == ("refused", "decoding the pages took longer than 0.05 seconds; send fewer or smaller files at once")
          and os.listdir(d) == [] and leftovers(up) == [],
          f"a decode child over its time limit: the time sentence, nothing written ({got})")

    # ---- what the server takes from the child: regular files only, as many as asked for (a child that libarchive
    # was made to misbehave in could answer anything)
    target = os.path.join(root, "made_up_server_file.png")
    with open(target, "wb") as f:
        f.write(P)

    def fake_child(answer, link=False):
        code = ("import json, os, sys; w = sys.argv[1]; sys.stdin.read(); "
                + (f"os.symlink({target!r}, os.path.join(w, '0001.png')); " if link else
                   "open(os.path.join(w, '0001.png'), 'wb').write(b'x' * 10); ")
                + f"print(json.dumps({json.dumps(answer)!r} and json.loads({json.dumps(answer)!r})))")
        return lambda work: [sys.executable, "-I", "-c", code, work]

    real_command = pageimport.command
    for label, answer, link in (
            ("a link to another file", {"ok": {"entries": [["001.png", 10]], "files": ["0001.png"]}}, True),
            ("more pages than the project may take",
             {"ok": {"entries": [["001.png", 10], ["002.png", 10]], "files": ["0001.png", "0002.png"]}}, False),
            ("a name outside its folder", {"ok": {"entries": [["001.png", 10]], "files": ["../0001.png"]}}, False),
            ("a page bigger than its entry", {"ok": {"entries": [["001.png", 3]], "files": ["0001.png"]}}, False)):
        out = fresh("fake_out")
        src = os.path.join(root, "fake.cb7")
        with open(src, "wb") as f:
            f.write(good7)
        try:
            pageimport.command = fake_child(answer, link)
            got = attempt(lambda: pageimport.archive(src, "odd.cb7", 1, 0, (10 ** 6, 10 ** 7), 100, 64, fresh("fake_w"),
                                                     out))
        finally:
            pageimport.command = real_command
        check(got == ("refused", "odd.cb7 cannot be read here; re-pack it as .cbz") and os.listdir(out) == [],
              f"a child answer with {label}: refused, nothing taken ({got})")

    # ---- only RAR 4, RAR 5 and 7z reach libarchive, with no filter
    tar = written({"001.png": P}, "ustar")
    for name, data in (("t.cbr", tar), ("t.cb7", gzip.compress(tar)),
                       ("m.cbr", b"#mtree\n./001.png type=file size=10\n")):
        d = fresh("format_" + name)
        got = attempt(lambda: download.extract_rar(data, d, 0, 10, name, tmp_parent=up))
        check(got == ("refused", f"{name} cannot be read here; re-pack it as .cbz") and os.listdir(d) == [],
              f"{name} ({'a tar' if name == 't.cbr' else 'a gzip tar' if name == 't.cb7' else 'an mtree list'}) is not "
              f"read by libarchive's other readers ({got})")
    d = fresh("format_7z_as_cbr")
    got = attempt(lambda: download.extract_rar(good7, d, 0, 10, "real7z.cbr", tmp_parent=up))
    check(got == ("ok", 2), f"a 7z named .cbr is still read (its own first bytes name its format) ({got})")

    # ---- pages in name order, not in the order the archive holds them
    d = fresh("order_7z")
    got = attempt(lambda: download.extract_7z(seven({"b/002.png": png(GREEN), "b/001.png": png(RED)}), d, 0, 10,
                                              "order.cb7", tmp_parent=up))
    check(got == ("ok", 2) and colour(d, "001.png") == RED and colour(d, "002.png") == GREEN,
          f"a .cb7 holding 002 before 001: its pages come in name order ({got})")
    d = fresh("order_rar")
    got = attempt(lambda: download.extract_rar(rar4({"p10.png": png(GREEN), "p9.png": png(RED)}), d, 0, 10,
                                               "order.cbr", tmp_parent=up))
    check(got == ("ok", 2) and colour(d, "001.png") == RED and colour(d, "002.png") == GREEN,
          f"a .cbr holding p10 before p9: natural name order, p9 first ({got})")

    # ---- check_uploads opens every page of a rar / 7z / epub, as it does a zip's
    for name, data in (("junk.cb7", seven({"001.png": P, "002.png": b"junk, not a picture"})),
                       ("junk.cbr", rar4({"001.png": P, "002.png": b"junk, not a picture"}))):
        got = attempt(lambda: download.check_uploads([(name, data)], 10, up))
        check(got == ("refused", f"{name}/002.png is not a picture file"),
              f"check_uploads refuses a damaged page inside {name} before a project is made ({got})")
    got = attempt(lambda: download.check_uploads([("big.cb7", good7)], 10, up, None, 0.001))
    check(got == ("refused", "big.cb7/001.png has too many pixels: a page may have at most 0.001 megapixels "
                             "(cut a long strip into parts)"),
          f"check_uploads refuses a page over the pixel limit inside a .cb7 ({got})")
    check(leftovers(up) == [], f"nothing left over by the checks ({leftovers(up)})")

got = attempt(lambda: download.check_uploads([("junk.epub", epub({"a.png": P, "b.png": b"junk"}))], 10,
                                             os.path.join(root, "up_e")))
check(got == ("refused", "junk.epub/b.png is not a picture file"),
      f"check_uploads refuses a damaged page inside an epub before a project is made ({got})")
got = attempt(lambda: download.check_uploads([("pad.epub", epub({"a.png": P}, container_pad=5 * 1024 * 1024))], 10,
                                             os.path.join(root, "up_e")))
check(got == ("refused", "this epub is not readable (META-INF/container.xml is too big)"),
      f"an epub whose container XML unpacks to 5 MB is refused before it is read ({got})")
got = attempt(lambda: download.check_uploads([("ok.epub", epub({"a.png": P}))], 10, os.path.join(root, "up_e")))
check(got == ("ok", 1), f"a plain epub still passes ({got})")

# ---- an encrypted zip / cbz / epub: its own sentence, not "not a zip file"
lockz = locked(zipped({"001.png": P, "002.png": P}))
got = attempt(lambda: download.check_uploads([("locked.cbz", lockz)], 10, os.path.join(root, "up_z")))
check(got == ("refused", "locked.cbz is password-protected (it is not translated)"),
      f"check_uploads: an encrypted .cbz is called password-protected ({got})")
d = fresh("locked_zip")
got = attempt(lambda: download.save_uploads([("locked.zip", lockz)], d, 0, 10))
check(got == ("refused", "locked.zip is password-protected (it is not translated)") and os.listdir(d) == [],
      f"save_uploads (extract_zip, the link path's reader too): the same sentence, nothing written ({got})")
got = attempt(lambda: download.check_uploads([("locked.epub", locked(epub({"a.png": P})))], 10,
                                             os.path.join(root, "up_z")))
check(got == ("refused", download.EPUB_PROTECTED),
      f"an epub behind a zip password: the epub's protected sentence ({got})")
got = attempt(lambda: download.check_uploads([("plain.cbz", zipped({"001.png": P}))], 10, os.path.join(root, "up_z")))
check(got == ("ok", 1), f"a plain .cbz still passes ({got})")

check.done()
