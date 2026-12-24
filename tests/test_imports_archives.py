# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/download.py: reader archives — .rar / .cbr and .7z / .cb7 through libarchive, .epub by the stdlib — with the
zip path's safety: the index is read from memory with every limit applied as it goes, no name outside the folder, no link,
no nested archive, two entries with one name refused, an encrypted archive refused, and an epub read in its spine order.

The 7z archives are written by libarchive itself (the app must not need a 7z program, and neither must its tests). The two
encrypted .7z files under tests/fixtures/ are the exception: libarchive can only read encryption, never write it, so they
were made once with the system's `7z` program over two made-up 8×8 PNGs —

    7z a -pTEST -mhe=on tests/fixtures/encrypted-header.7z p1.png p2.png
    7z a -pTEST         tests/fixtures/encrypted-data.7z   p1.png p2.png

— and are read here through libarchive only. A real RAR4 is built byte by byte below, because no machine here has a RAR
writer (libarchive's own writers are 7zip, zip, pax, gnutar, ustar, xar, mtree and iso9660; 7z answers E_NOTIMPL for
-tRAR).

Usage: <python> tests/test_imports_archives.py
"""
import io
import os
import shutil
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, tmp_root  # noqa: E402
from transapp import download, pageimport  # noqa: E402

check = Check()
root = tmp_root("archives_")


def _la():
    """libarchive-c, for WRITING the made-up archives here (the app reads them in its decode child only), or None."""
    try:
        import libarchive
        return libarchive
    except Exception:
        return None


def png(color=(30, 60, 90), w=40, h=60):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def fresh(name):
    d = os.path.join(root, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def refused(fn, want, label):
    try:
        fn()
    except ValueError as e:
        check(str(e) == want, f"{label}: {e}")
        return
    except Exception as e:   # a tree without the rule (a missing function or argument) fails its check, not the file
        check(False, f"{label}: {type(e).__name__}: {e}")
        return
    check(False, f"{label}: not refused")


# ---- archives libarchive itself can write
def _packed(files, fmt="7zip", ext="7z"):
    """{relative name: bytes} -> a real archive written by libarchive itself."""
    la = _la()
    from libarchive.entry import ArchiveEntry
    src = fresh("mkarc_" + str(len(os.listdir(root))))
    path = os.path.join(src, "a." + ext)

    class File(ArchiveEntry):
        def __init__(self, name, data):
            super().__init__(pathname=name, filetype=0o100000, size=len(data), perm=0o644)
            self._data = data

        def get_blocks(self):
            yield self._data

    with la.file_writer(path, fmt) as arc:
        arc.add_entries([File(n, b) for n, b in files.items()])
    with open(path, "rb") as f:
        return f.read()


def seven(files):
    return _packed(files)


def _packed_big_first(big, page):
    """A real 7z libarchive wrote whose first entry is a big non-picture file and whose second is the picture."""
    la = _la()
    from libarchive.entry import ArchiveEntry
    src = fresh("mkbig_" + str(len(os.listdir(root))))
    path = os.path.join(src, "a.7z")

    class File(ArchiveEntry):
        def __init__(self, name, data):
            super().__init__(pathname=name, filetype=0o100000, size=len(data), perm=0o644)
            self._data = data

        def get_blocks(self):
            for i in range(0, len(self._data), 65536):
                yield self._data[i:i + 65536]

    with la.file_writer(path, "7zip") as arc:
        arc.add_entries([File("notes.bin", big), File("001.png", page)])
    with open(path, "rb") as f:
        return f.read()


def _rar_header(htype, hflags, payload):
    """A RAR 4 block: CRC16, type, flags, HEAD_SIZE, payload. HEAD_SIZE counts its own 2 CRC bytes and the 5 bytes of
    type / flags / size, so it is 7 + len(payload); the CRC covers everything after itself."""
    size = 7 + len(payload)
    common = struct.pack("<BHH", htype, hflags, size)
    return struct.pack("<H", zlib.crc32(common + payload) & 0xffff) + common + payload


def rar4(files):
    """A real, stored (method 0x30) RAR 4 archive, laid out by the format's own note: the 7-byte marker, the archive
    header, one file header per file with CRC32 over its bytes, and the end block. Nothing here compresses anything."""
    out = bytearray(b"Rar!\x1a\x07\x00")
    out += _rar_header(0x73, 0x0000, b"\x00" * 6)          # MAIN_HEAD, 6 reserved bytes
    for name, data in files.items():
        namefield = name.encode() + b"\x00"
        payload = bytearray()
        payload += struct.pack("<II", len(data), len(data))   # PACK_SIZE, UNP_SIZE
        payload += struct.pack("<B", 0x02)                    # HOST_OS
        payload += struct.pack("<I", zlib.crc32(data) & 0xffffffff)
        payload += struct.pack("<I", 0x50000000)              # FTIME
        payload += struct.pack("<BB", 20, 0x30)               # UNP_VER, METHOD (0x30 = stored)
        payload += struct.pack("<H", len(namefield))
        payload += struct.pack("<I", 0x20)                    # ATTR
        payload += namefield
        out += _rar_header(0x74, 0x0000, bytes(payload)) + data
    out += _rar_header(0x7b, 0x4000, b"")                     # end of archive
    return bytes(out)


def epub(pages, spine=None, encryption=None, text=False, xhtml=False, dtd=False, doctype=None, entities=False):
    """A made-up fixed-layout comic epub. pages = {file name: bytes}; spine = the reading order of those names.
    doctype: the DOCTYPE a page carries (EPUB 3 or EPUB 2); entities: put an HTML entity such as &nbsp; on the page."""
    buf = io.BytesIO()
    order = spine or list(pages)
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   ('<?xml version="1.0"?><!DOCTYPE container [<!ENTITY e "boom">]>' if dtd else '<?xml version="1.0"?>')
                   + '<container><rootfiles><rootfile full-path="OEBPS/content.opf" '
                   'media-type="application/oebps-package+xml"/></rootfiles></container>')
        head = '<?xml version="1.0"?>' + ((doctype + "\n") if doctype else "")
        body = "<p>a&nbsp;b</p>" if entities else ""
        if xhtml:
            items = "".join(f'<item id="p{i}" href="page{i}.xhtml" media-type="application/xhtml+xml"/>'
                            for i in range(len(pages)))
            refs = "".join(f'<itemref idref="p{i}"/>' for i in range(len(pages)))
            for i, (name, blob) in enumerate(pages.items()):
                z.writestr(f"OEBPS/page{i}.xhtml",
                           head + f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}'
                           f'<img src="img/{name}"/></body></html>')
                z.writestr(f"OEBPS/img/{name}", blob)
        else:
            items = "".join(f'<item id="p{i}" href="{n}" media-type="image/png"/>' for i, n in enumerate(pages))
            refs = "".join(f'<itemref idref="p{list(pages).index(k)}"/>' for k in order)
            for name, blob in pages.items():
                z.writestr("OEBPS/" + name, blob)
        z.writestr("OEBPS/content.opf",
                   f'<?xml version="1.0"?><package><manifest>{items}</manifest><spine>{refs}</spine></package>')
        if encryption:
            z.writestr(encryption, "<encryption/>")
        if text:
            # a reflowable text book: its spine is XHTML pages holding words, and no picture is listed in the manifest
            items = '<item id="t0" href="text.xhtml" media-type="application/xhtml+xml"/>'
            z.writestr("OEBPS/content.opf",
                       '<?xml version="1.0"?><package><manifest>' + items
                       + '</manifest><spine><itemref idref="t0"/></spine></package>')
            z.writestr("OEBPS/text.xhtml", '<?xml version="1.0"?><html><body><p>Only words.</p></body></html>')
    return buf.getvalue()


def zipped(files):
    """{name: bytes} -> a real zip (stored), the stdlib's own writer."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for n, blob in files.items():
            z.writestr(n, blob)
    return buf.getvalue()


P = png()
LA = _la() is not None
LA_REASON = "libarchive-c is not installed (RAR / 7z readers)"


def skip(label):
    check(True, f"skipped: {label} — {LA_REASON}")


# ---- .7z / .cb7 and .rar / .cbr: pages in natural name order, as the zip path gives them
if LA:
    d = fresh("seven_ok")
    data = seven({"b/002.png": P, "b/001.png": P, "notes.txt": b"x"})
    check(download.extract_7z(data, d, 0, 5, "pages.cb7", tmp_parent=root) == 2
          and sorted(os.listdir(d)) == ["001.png", "002.png"],
          "a .cb7: its pictures in name order, a text file skipped")
    refused(lambda: download.extract_7z(seven({f"{i}.png": P for i in range(4)}), fresh("seven_many"), 0, 3,
                                        "many.cb7", tmp_parent=root),
            "4 pages is more than 3; split the project", "a .cb7 over max_pages is refused, not cut")
    check(os.listdir(os.path.join(root, "seven_many")) == [], "nothing written for a refused .cb7")
    refused(lambda: download.extract_7z(seven({"inner.zip": P}), fresh("seven_nest"), 0, 5, "nest.cb7",
                                        tmp_parent=root),
            "nest.cb7 holds another archive, not a page picture", "a nested archive is refused")
    # two different paths that share a basename are two pages, not a collision: both are kept, numbered in order
    d = fresh("seven_samebase")
    check(download.extract_7z(seven({"a/001.png": P, "b/001.png": P}), d, 0, 5, "same.cb7", tmp_parent=root) == 2
          and sorted(os.listdir(d)) == ["001.png", "002.png"],
          "two folders' 001.png are two pages, both kept")

    # -- point 2: the limits are applied WHILE the index is read, not after it. A solid 7z's next entry cannot be
    # reached without unpacking the one before it, so a bomb must be stopped at the entry that passes a limit.
    class _CountingEntry(object):
        """One index entry; reading past it bumps the reader's counter, which is how a solid archive would pay."""
        def __init__(self, name, size, counter):
            self.pathname, self.size, self._counter = name, size, counter
            self.issym = self.islnk = self.isdev = self.isblk = self.ischr = self.isdir = False

    class _CountingArc(object):
        def __init__(self, counter):
            self._counter = counter

        def __iter__(self):
            self._counter[0] += 1
            yield _CountingEntry("bomb.png", 10 ** 9, self._counter)   # over the total limit on its own
            self._counter[0] += 1
            yield _CountingEntry("after.png", 10, self._counter)       # never to be asked for

    # (the rules walk libarchive's reader in the decode child; here they walk a made-up reader in this process)
    counter = [0]
    refused(lambda: download.walk_index(_CountingArc(counter), "solid.cb7", 10, 0, (10 ** 9, 3000), 100),
            f"solid.cb7 is too big: its pages unpack to more than {3000 / download.MB:g} MB",
            "a solid archive is stopped at the entry that passes the total limit")
    check(counter[0] == 1, f"the index was stopped after {counter[0]} entry, not walked to its end")

    # -- rework 2: a non-picture entry counts towards the total too. A solid 7z must unpack an entry to step past it, so
    # a huge file that is not a page costs exactly as much as a huge page would.
    class _BigFileEntry(object):
        def __init__(self, name, size, counter):
            self.pathname, self.size, self._counter = name, size, counter
            self.issym = self.islnk = self.isdev = self.isblk = self.ischr = self.isdir = False

    big_counter = [0]

    class _BigArc(object):
        def __iter__(self):
            big_counter[0] += 1
            yield _BigFileEntry("notes.bin", 100 * 1024 * 1024 * 1024, big_counter)   # 100 GB, not a picture
            big_counter[0] += 1
            yield _BigFileEntry("001.png", 10, big_counter)                           # never reached

    total_limit = 3000
    refused(lambda: download.walk_index(_BigArc(), "pad.cb7", 10, 0, (10 ** 9, total_limit), 100),
            f"pad.cb7 is too big: its pages unpack to more than {total_limit / download.MB:g} MB",
            "a huge non-picture entry is refused at that entry, not stepped over")
    check(big_counter[0] == 1, f"the index stopped at the big non-picture entry after {big_counter[0]} entry")

    # the same thing with a real archive libarchive wrote: its first entry is 6 MB of zeros (which 7z squeezes to
    # ~1 KB — a bomb's exact shape) and is not a picture; the picture after it must never be reached
    big = b"\x00" * (6 * 1024 * 1024)
    solid = _packed_big_first(big, P)
    refused(lambda: download._archive_pages(solid, "solidbig.cb7", 10, 0, (10 ** 9, 1024 * 1024), None, root),
            f"solidbig.cb7 is too big: its pages unpack to more than {1024 * 1024 / download.MB:g} MB",
            "a real solid .7z with a huge non-picture first entry is refused at it")

    # -- point 6: an archive's own bytes over max_archive_mb is refused before its index is read: no decode child
    # is even started
    touched = []
    real_popen = pageimport.subprocess.Popen

    def _no_child(*a, **kw):
        touched.append(a)
        raise AssertionError("a decode child was started")

    try:
        pageimport.subprocess.Popen = _no_child
        refused(lambda: download._archive_pages(b"x" * 5000, "big.cb7", 10, 0, None, None, root,
                                                {"archive_bytes": 1000}),
                f"big.cb7 is too big: an archive may have at most {1000 / download.MB:g} MB",
                "an archive over the archive byte cap is refused before its index is read")
    finally:
        pageimport.subprocess.Popen = real_popen
    check(touched == [], "nothing was read from an archive over the byte cap")

    # -- point 2, the entry cap
    refused(lambda: download.walk_index((_CountingEntry(f"{i}.txt", 1, [0]) for i in range(10)), "many.cb7", 10, 0,
                                        download.size_limits(), 3),
            "many.cb7 has too many entries: an archive may have at most 3",
            "an archive over the entry cap is refused while its index is read")

    # -- point 5: a real RAR 4, decoded by libarchive
    d = fresh("rar_real")
    check(download.extract_rar(rar4({"002.png": P, "001.png": P}), d, 0, 5, "real.cbr", tmp_parent=root) == 2
          and sorted(os.listdir(d)) == ["001.png", "002.png"],
          "a real stored RAR 4 is decoded: its pictures in name order")
    im = Image.open(os.path.join(d, "001.png"))
    check(im.size == (40, 60), "the RAR's page is the picture, not a container around it")
    refused(lambda: download.extract_rar(b"not an archive", fresh("rar_bad"), 0, 5, "bad.cbr", tmp_parent=root),
            "bad.cbr cannot be read here; re-pack it as .cbz", "an unreadable .cbr gets the plain sentence")

    # -- point 5: the two encrypted fixtures (made once with 7z, read here through libarchive only)
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "fixtures", "encrypted-header.7z"), "rb") as f:
        enc_header = f.read()
    with open(os.path.join(here, "fixtures", "encrypted-data.7z"), "rb") as f:
        enc_data = f.read()
    refused(lambda: download.extract_7z(enc_header, fresh("enc_hdr"), 0, 5, "locked.cb7", tmp_parent=root),
            "locked.cb7 is password-protected (it is not translated)",
            "a .7z whose header is encrypted is refused")
    refused(lambda: download.extract_7z(enc_data, fresh("enc_data"), 0, 5, "locked2.cb7", tmp_parent=root),
            "locked2.cb7 is password-protected (it is not translated)",
            "a .7z whose pictures are encrypted is refused")
    refused(lambda: download._archive_pages(enc_header, "locked3.cb7", 10, 0, None, None, root),
            "locked3.cb7 is password-protected (it is not translated)",
            "check_uploads refuses a header-encrypted archive before a project is made")
    # a data-encrypted one lists cleanly (7z encrypts the contents, not the names); check_uploads opens every page, so
    # it is refused there too, before a project is made
    refused(lambda: download._archive_pages(enc_data, "locked4.cb7", 10, 0, None, None, root),
            "locked4.cb7 is password-protected (it is not translated)",
            "check_uploads refuses a data-encrypted .7z too: its pages are opened, not only listed")

    # the unpack cap: an entry whose index size is inside the limits but whose blocks are longer is stopped while it
    # unpacks. (libarchive truncates a lying entry to its index size, so the cap is a second line: proven on a reader
    # that hands over more bytes than the index named.)
    class _Liar(object):
        pathname = "a.png"

        def get_blocks(self):
            for _ in range(5):
                yield b"x" * 1000

    total = 3000
    refused(lambda: download.unpack_pages([_Liar()], [("a.png", 2000)], fresh("seven_cap"), total, "cap.cb7"),
            f"cap.cb7 is too big: its pages unpack to more than {total / download.MB:g} MB",
            "a page longer than its index size is stopped while it unpacks")

    total = 1
    refused(lambda: download.extract_7z(seven({"huge.png": P}), fresh("seven_bomb"), 0, 5, "bomb.cb7",
                                        sizes=(50 * 1024 * 1024, total), tmp_parent=root),
            f"bomb.cb7 is too big: its pages unpack to more than {total / download.MB:g} MB",
            "a .cb7 whose pages exceed the total limit in its index is refused before unpacking")

    d = fresh("rar_ok")
    check(download.extract_rar(seven({"a/002.png": P, "a/001.png": P}), d, 0, 5, "pages.cbr", tmp_parent=root) == 2
          and sorted(os.listdir(d)) == ["001.png", "002.png"], "a .cbr: its pictures in name order")
else:
    for label in ("a .cb7: its pictures in name order, a text file skipped",
                  "a .cb7 over max_pages is refused, not cut",
                  "nothing written for a refused .cb7",
                  "a nested archive is refused",
                  "two entries with the same picture name",
                  "a real stored RAR 4 is decoded: its pictures in name order",
                  "an unreadable .cbr gets the plain sentence",
                  "a .7z whose header is encrypted is refused",
                  "a .7z whose pictures are encrypted is refused"):
        skip(label)

# ---- the rules on the entry path, without needing a real archive: unsafe names, links, no pages (walk_index on a
# made-up reader in this process; the decode child gives it libarchive's)
def _walk(entries):
    return download.walk_index(entries, "x.cb7", 10, 0, download.size_limits(), 100)


def _entry(name, kind="file", size=10, link=False):
    e = type("E", (), {})()
    e.pathname, e.size = name, size
    e.issym = e.islnk = link
    e.isdev = e.isblk = e.ischr = False
    e.isdir = kind == "folder"
    return e


for bad, why in (("../evil.png", "an entry names a path outside the project"),
                 ("a/../../evil.png", "an entry names a path outside the project"),
                 ("/abs/evil.png", "an entry names a path outside the project"),
                 ("C:/evil.png", "an entry names a path outside the project"),
                 ("..\\evil.png", "an entry names a path outside the project")):
    refused(lambda bad=bad: _walk([_entry(bad)]), f"x.cb7: {why}", f"the escape {bad!r} is refused")

refused(lambda: _walk([_entry("a.png", link=True)]), "x.cb7 holds a link, not a page picture",
        "a symlink entry is refused")
refused(lambda: _walk([_entry("sub", kind="folder", size=0)]), "x.cb7 holds no page pictures",
        "an archive with no page is refused")
check(_walk([_entry("sub", kind="folder", size=0), _entry("sub/001.png")]) == [("sub/001.png", 10)],
      "a folder entry is skipped, its picture kept")
refused(lambda: _walk([_entry("a/001.png"), _entry("a/001.png")]),
        "x.cb7 holds two entries with the same name (a/001.png)", "the same entry name twice is refused")
refused(lambda: _walk([_entry("a/001.png"), _entry("a\\001.png")]),
        "x.cb7 holds two entries with the same name (a\\001.png)",
        "the same name written with a backslash is a duplicate too")

# ---- the path is picked by the file's bytes, not by its name; the entry cap holds for a zip and an epub too
#
# A regression: a valid zip repacked and saved as .cbr was read as 4 pages before the decode child existed, and the
# child then refused it "cannot be read here" — a zip's PK signature is no reader archive's. The bytes now pick the path:
# a zip behind a reader's name goes the zip path (as before the child), a RAR or 7z behind a .cbz / .zip name goes the
# child's, never zipfile, and bytes that name nothing are refused with the reader's sentence.
def a_kind(name, data):
    """archive_kind's answer, or ("refused", sentence) / ("error", what): a tree without the fix fails its check
    instead of stopping the file."""
    try:
        return download.archive_kind(name, data)
    except ValueError as e:
        return ("refused", str(e))
    except Exception as e:
        return ("error", f"{type(e).__name__}: {e}")


zdata = zipped({"a/001.png": P, "a/002.png": P})   # a real zip, 2 pages
check(all(a_kind(n, zdata) == "zip" for n in ("x.cbr", "x.rar", "x.cb7", "x.7z")),
      f"a zip's bytes under any reader archive's name go the zip path "
      f"({[a_kind(n, zdata) for n in ('x.cbr', 'x.rar', 'x.cb7', 'x.7z')]})")
check(a_kind("x.cbz", zdata) == "zip" and a_kind("x.zip", zdata) == "zip" and a_kind("x.epub", zdata) == "epub",
      f"a zip under .cbz / .zip goes the zip path; .epub keeps the epub reader "
      f"({[a_kind(n, zdata) for n in ('x.cbz', 'x.zip', 'x.epub')]})")
def an_answer(fn):
    """fn's answer, or ("refused", sentence) / ("error", what): never raises, so a tree without the fix fails its check
    instead of stopping the file."""
    try:
        return ("ok", fn())
    except ValueError as e:
        return ("refused", str(e))
    except Exception as e:
        return ("error", f"{type(e).__name__}: {e}")


d = fresh("zip_as_cbr")
check(an_answer(lambda: download.save_uploads([("comic.cbr", zdata)], d, 0, 10)) == ("ok", 2)
      and sorted(os.listdir(d)) == ["001.png", "002.png"],
      "save_uploads: a zip named .cbr is read as pages (a regression)")
d = fresh("zip_as_rar")
check(an_answer(lambda: download.save_uploads([("comic.rar", zdata)], d, 0, 10)) == ("ok", 2)
      and sorted(os.listdir(d)) == ["001.png", "002.png"],
      "save_uploads: a zip named .rar is read as pages too")
check(an_answer(lambda: download.check_uploads([("comic.cbr", zdata)], 10, fresh("zip_as_cbr_chk"))) == ("ok", 2),
      "check_uploads: a zip named .cbr passes the check as pages")
refused(lambda: download.save_uploads([("junk.cbr", b"this is not an archive")], fresh("junk_cbr"), 0, 10),
        "junk.cbr cannot be read here; re-pack it as .cbz", "bytes that name no format under .cbr keep the sentence")
if LA:
    seen = []
    real_read = download._read_archive

    def spy(*a, **kw):
        seen.append(a[1])
        return real_read(*a, **kw)
    try:
        download._read_archive = spy
        d = fresh("rar_as_cbz")
        got = an_answer(lambda: download.save_uploads([("comic.cbz", rar4({"001.png": P, "002.png": P}))], d, 0, 10))
        check(got == ("ok", 2) and seen == ["comic.cbz"],
              f"a RAR named .cbz goes the decode child's path, never zipfile ({got}, {seen})")
    finally:
        download._read_archive = real_read
else:
    skip("a RAR named .cbz goes the decode child's path")

# Older: the entry cap held for rar / 7z but not for a zip. A zip of 20 004 entries was read while the 7z of the same
# count was refused. Every entry counts from the zip's directory now, before one is opened, with the reader archive's own
# count and sentence (web/i18n.js srv.archiveFilled); the epub's zip is held to the same cap.
def many_zip(extra, pages=2):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for i in range(pages):
            z.writestr(f"{i + 1:03d}.png", P)
        for i in range(extra):
            z.writestr(f"note{i}.txt", b"x")
    return buf.getvalue()


small = many_zip(1)                                    # 2 pages + 1 note = 3 entries
check(download.archive_kind("a.zip", small) == "zip", "the cap test's zip is a zip")
check(download.extract_zip(io.BytesIO(many_zip(5)), fresh("cap_at"), 0, 10, "cap.zip", max_entries=7) == 2,
      "a zip of exactly the cap of entries is read (7 = 2 pages + 5 notes)")
refused(lambda: download.extract_zip(io.BytesIO(many_zip(6)), fresh("cap_over"), 0, 10, "over.zip", max_entries=7),
        "over.zip has too many entries: an archive may have at most 7",
        "a zip one entry over the cap is refused before a page is opened")
refused(lambda: download.check_uploads([("over.zip", many_zip(6))], 10, fresh("cap_chk"), None, None,
                                       {"max_entries": 7}),
        "over.zip has too many entries: an archive may have at most 7",
        "check_uploads holds a zip to the cap (the same sentence)")
refused(lambda: download.save_uploads([("over.cbz", many_zip(6))], fresh("cap_save"), 0, 10, decode={"max_entries": 7}),
        "over.cbz has too many entries: an archive may have at most 7",
        "save_uploads holds a .cbz to the cap")
refused(lambda: download.extract_epub(io.BytesIO(many_zip(6)), fresh("cap_epub"), 0, 10, "over.epub", max_entries=7),
        "over.epub has too many entries: an archive may have at most 7",
        "an epub's zip is held to the same cap")
# counted from the directory, before any entry is opened: a zip whose first picture is broken is refused for its
# entries, not for the page, so the page was never tried (the cap is checked first)
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
    z.writestr("001.png", P)                       # a good page: only the entry count can refuse this zip
    for i in range(7):
        z.writestr(f"note{i}.txt", b"x")           # 8 entries, over a cap of 7
refused(lambda: download.extract_zip(io.BytesIO(buf.getvalue()), fresh("cap_first"), 0, 10, "first.zip",
                                    max_entries=7),
        "first.zip has too many entries: an archive may have at most 7",
        "the entry cap is read from the directory before any entry is opened")

# ---- .epub: the spine order, not the name order
d = fresh("epub_spine")
red, green = png((255, 0, 0)), png((0, 255, 0))
data = epub({"a.png": red, "b.png": green}, spine=["b.png", "a.png"])
check(download.extract_epub(io.BytesIO(data), d, 0, 5, "comic.epub") == 2, "an epub gives its pages")
im = Image.open(os.path.join(d, "001.png")).convert("RGB")
check(im.getpixel((5, 5)) == (0, 255, 0), "the epub's pages follow the spine order, not the file names")

d = fresh("epub_xhtml")
check(download.extract_epub(io.BytesIO(epub({"a.png": P}, xhtml=True)), d, 0, 5, "wrapped.epub") == 1
      and os.path.exists(os.path.join(d, "001.png")), "an epub whose spine is XHTML pages with one <img> each")

# point 4: real epubs carry a DOCTYPE, and a page may use an HTML entity
EPUB3 = "<!DOCTYPE html>"
EPUB2 = '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">'
d = fresh("epub_doctype3")
check(download.extract_epub(io.BytesIO(epub({"a.png": P}, xhtml=True, doctype=EPUB3)), d, 0, 5, "v3.epub") == 1,
      "an EPUB 3 page with <!DOCTYPE html> is read")
d = fresh("epub_doctype2")
check(download.extract_epub(io.BytesIO(epub({"a.png": P}, xhtml=True, doctype=EPUB2)), d, 0, 5, "v2.epub") == 1,
      "an EPUB 2 page with the XHTML 1.1 DOCTYPE is read")
d = fresh("epub_nbsp")
check(download.extract_epub(io.BytesIO(epub({"a.png": P}, xhtml=True, doctype=EPUB3, entities=True)),
                            d, 0, 5, "nbsp.epub") == 1,
      "a page using &nbsp; is read (the entity is undefined without the DTD, and must not break the book)")

refused(lambda: download.extract_epub(io.BytesIO(epub({"a.png": P}, dtd=True)), fresh("epub_dtd"), 0, 5,
                                      "dtd.epub"),
        "this epub is not readable (META-INF/container.xml declares an entity)",
        "an entity declaration in the epub's XML is refused")
refused(lambda: download.extract_epub(io.BytesIO(epub({"a.png": P}, xhtml=True,
                                                      doctype='<!DOCTYPE html [<!ELEMENT html ANY>]>')),
                                      fresh("epub_subset"), 0, 5, "subset.epub"),
        "this epub is not readable (a page declares a DTD with an internal subset)",
        "a DOCTYPE with an internal subset is refused")

refused(lambda: download.extract_epub(io.BytesIO(epub({"a.png": P}, encryption="META-INF/encryption.xml")),
                                      fresh("epub_enc"), 0, 5, "locked.epub"),
        "this epub is protected (it is not translated; protection is never worked around)", "a protected epub is refused")
refused(lambda: download.extract_epub(io.BytesIO(epub({"a.png": P}, encryption="META-INF/rights.xml")),
                                      fresh("epub_rights"), 0, 5, "locked2.epub"),
        "this epub is protected (it is not translated; protection is never worked around)",
        "an epub with a rights file is refused too")
refused(lambda: download.extract_epub(io.BytesIO(epub({"a.png": P}, text=True)), fresh("epub_text"), 0, 5,
                                      "book.epub"),
        "this epub is a text book, not a comic (it has no picture for every page)", "a text epub is refused")
refused(lambda: download.extract_epub(io.BytesIO(b"not an epub"), fresh("epub_bad"), 0, 5, "bad.epub"),
        "bad.epub is not a zip file", "a broken epub is named")
refused(lambda: download.extract_epub(io.BytesIO(epub({f"{i}.png": P for i in range(4)})), fresh("epub_many"), 0, 3,
                                      "many.epub"),
        "4 pages is more than 3; split the project", "an epub over max_pages is refused")

# ---- the package missing: a plain sentence, never a traceback; the cause goes to the log only
real_have = pageimport.have_libarchive
said_log = []
try:
    pageimport.have_libarchive = lambda: False
    refused(lambda: download.extract_rar(b"x", fresh("no_la"), 0, 5, "a.cbr", tmp_parent=root, log=said_log.append),
            download.NO_LIBARCHIVE, "no libarchive-c installed: a plain sentence")
    refused(lambda: download.extract_7z(b"x", fresh("no_la2"), 0, 5, "a.cb7", tmp_parent=root, log=said_log.append),
            download.NO_LIBARCHIVE, "no libarchive-c installed: a plain sentence (7z)")
finally:
    pageimport.have_libarchive = real_have
check(len(said_log) == 2 and all("package is not installed" in m for m in said_log),
      f"...and which part is missing is in the server's log ({said_log[:1]})")
check("{" not in download.NO_LIBARCHIVE and "/" not in download.NO_LIBARCHIVE,
      "the person's sentence has no place for a cause (the C library's, with the server's paths, stays in the log)")

# ---- uploads count every kind before a project is made
if LA:
    tmp = fresh("tmp_up")
    up = [("a.png", P), ("b.cb7", seven({"1.png": P})), ("c.cbr", rar4({"2.png": P})),
          ("d.epub", epub({"3.png": P})), ("notes.txt", b"x")]
    check(download.check_uploads(up, 50, tmp) == 4, "check_uploads counts a picture, a .cb7, a .cbr and an .epub")
    refused(lambda: download.check_uploads([("a.png", P), ("c.cbr", rar4({"1.png": P, "2.png": P, "3.png": P}))],
                                          3, tmp),
            "4 pages is more than 3; split the project", "a loose picture + a .cbr over max_pages together")

    d = fresh("save_all")
    check(download.save_uploads([("b.cb7", seven({"1.png": P})), ("c.cbr", rar4({"2.png": P})),
                                 ("d.epub", epub({"3.png": P}))], d, 0, 50) == 3
          and sorted(os.listdir(d)) == ["001.png", "002.png", "003.png"],
          "save_uploads writes a .cb7, a .cbr and an .epub as 001, 002, 003")

check.done()
