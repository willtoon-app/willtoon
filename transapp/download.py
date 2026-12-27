# SPDX-License-Identifier: AGPL-3.0-only
"""Pages from a link or from uploaded files (port of the Manga tab's _download / _extract_zip / _extract_pdf / _big_pictures).

A link is read only when it is a direct picture / .zip / .cbz / .rar / .cbr / .7z / .cb7 / .epub / .pdf. A link to a web page (HTML, or
anything that is not one of those files) is refused: the app does not fetch the pages of reader sites.
Pages are saved as src/001.ext, 002.ext, … in reading order; file names from archives are never used as paths.

Errors are short fixed sentences (web/i18n.js translates them): never a tool's output or a path of this server. More pages than
limits.max_pages are refused with both numbers, never cut silently (check_uploads() does it for uploads before a project is made).
"""
import http.client
import io
import ipaddress
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from . import config, pageformats, pageimport

PAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".avif")
# pictures this server has no reader for: refused by their name with the sentence of a page that is not a picture, whatever
# their bytes are (no HEIC / HEIF, no JPEG XL). Master files (TIFF, PSD / PSB): pageimport.KINDS
NOT_READ_EXT = (".heic", ".heif", ".jxl")


def not_a_picture(label):
    return ValueError(f"{label} is not a picture file")
ZIP_EXT = (".zip", ".cbz")            # the stdlib reader
RAR_EXT = (".rar", ".cbr")            # libarchive
SEVEN_EXT = (".7z", ".cb7")           # libarchive
EPUB_EXT = (".epub",)                 # the stdlib, fixed-layout comics only
# every file kind read besides a page picture (PAGE_EXT): the one list of them. Its copies, compared by the tests:
# the page's (web/newproject.js MG_FILE_KINDS, the file picker's accept in web/index.html). Master files: pageimport.KINDS
UPLOAD_EXT = ZIP_EXT + RAR_EXT + SEVEN_EXT + EPUB_EXT + (".pdf",) + pageimport.MASTER_EXT
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
NO_POPPLER = "PDF files cannot be read on this server (poppler-utils is missing)"
MB = 1024 * 1024
PAGE_MB, UNPACKED_MB, PAGE_MP = 50, 2000, 64   # = transapp/config.py limits.max_page_mb / max_unpacked_mb / max_page_mp


def natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def too_many(n, max_pages):
    return ValueError(f"{n} pages is more than {max_pages}; split the project")


class First:
    """A project that takes only the first `most` pages of its files (options.first: the person was asked, or read it beside
    the price) and leaves the rest out. The rule is here alone: each kind of file asks take() how many of its pages come in,
    with the n pages already there. `of`: every page counted, also those left out (`out`: pages of files that were not even
    sent). Without it (None, every other project) more pages than allowed are refused as ever, never cut."""

    def __init__(self, most, out=0):
        self.most, self.of = int(most), int(out or 0)

    def take(self, n, pages):
        self.of += pages
        return max(0, min(pages, self.most - n))


class _TooBig(Exception):
    """The link's answer is longer than it may be."""


class Refused(ValueError):
    """A link to this computer, a private network or a cloud's metadata service, or not http / https."""


METADATA_HOSTS = {"metadata", "metadata.google.internal", "metadata.goog", "instance-data", "instance-data.ec2.internal"}


def _public(ip):
    """Is this address one of the open internet (not loopback, private, link-local, multicast, unspecified, reserved,
    nor the old IPv6 site-local range fec0::/10, which Python counts as global)?"""
    a = ipaddress.ip_address(ip.split("%", 1)[0])
    if a.version == 6 and (a.ipv4_mapped or a.sixtofour):
        a = a.ipv4_mapped or a.sixtofour
    return a.is_global and not (a.is_multicast or a.is_loopback or a.is_link_local or a.is_private
                                or a.is_unspecified or a.is_reserved or (a.version == 6 and a.is_site_local))


PRIVATE = "the link points to this computer or a private network"
# A link that is a web page (HTML) — or any link that is not one of the file kinds above. The app does not read a reader
# site's pages: that route is left out. Said in the page's own words (web/i18n.js link.notFile).
NOT_A_FILE = "this link is a web page, not a file: save its pages on your device and add them as files, or link straight to a .zip, .cbz, .pdf or picture"


def _public_addresses(host, port):
    """The addresses (getaddrinfo entries) of a host that may be reached. Refused when the host is a metadata name, cannot
    be resolved, or has any address that is not public."""
    host = (host or "").rstrip(".").lower()
    if host in METADATA_HOSTS:
        raise Refused(PRIVATE)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Refused("the link cannot be reached") from None
    if not infos or not all(_public(i[4][0]) for i in infos):
        raise Refused(PRIVATE)
    return infos


def check_link(url):
    """Refuse (Refused) a link that is not http / https or whose host is, or resolves to, an address that is not public:
    a link must not make this server reach itself, its network or a cloud's metadata service."""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        raise Refused("not a web link") from None
    if u.scheme not in ("http", "https") or not u.hostname:
        raise Refused("only http and https links can be read")
    _public_addresses(u.hostname, port)


def check_link_text(url):
    """What check_link can tell without a lookup, for the request that makes a project (a clear refusal at once instead of
    a project that fails when it runs): the scheme; a host that is `localhost` or a metadata name; a host written as an
    address that is not public, in any form the resolver reads as one (IPv6, dotted IPv4, one decimal number, hex or
    octal parts; the host folded first as the resolver folds it, see below). A name is looked up, and each of its
    addresses checked, when the link is read (check_link)."""
    try:
        u = urllib.parse.urlsplit(url)
        u.port
    except ValueError:
        raise Refused("not a web link") from None
    if u.scheme not in ("http", "https") or not u.hostname:
        raise Refused("only http and https links can be read")
    # the host as the resolver folds it: socket.getaddrinfo encodes a text host with Python's IDNA 2003 codec, which
    # applies NFKC (full-width and circled digits and letters), case folding, drops the characters IDNA maps to nothing
    # (soft hyphen, zero-width joiners, variation selectors, the byte order mark) and reads the four dot forms as dots.
    # A host the codec cannot encode cannot be looked up either.
    try:
        host = u.hostname.encode("idna").decode("ascii")
    except UnicodeError:
        raise Refused("the link cannot be reached") from None
    host = host.rstrip(".").lower()
    if host in METADATA_HOSTS or host == "localhost" or host.endswith(".localhost"):
        raise Refused(PRIVATE)
    try:
        ip = str(ipaddress.ip_address(host.split("%", 1)[0]))
    except ValueError:
        try:
            ip = socket.inet_ntoa(socket.inet_aton(host))   # 2130706433, 0x7f.1, 0177.0.0.1
        except (OSError, UnicodeError):
            return   # a name
    if not _public(ip):
        raise Refused(PRIVATE)


def _connect_checked(address, timeout=None, source_address=None, *rest, **kw):
    """socket.create_connection for links: the host is resolved once, every address must be public, and the socket goes
    to one of those checked addresses (a name that answers with another address on a second lookup is never asked again)."""
    host, port = address[0], address[1]
    err = OSError("no address")
    for family, kind, proto, _, addr in _public_addresses(host, port):
        s = socket.socket(family, kind, proto)
        try:
            if isinstance(timeout, (int, float)):
                s.settimeout(timeout)
            s.connect(addr)
            return s
        except OSError as e:
            err = e
            s.close()
    raise err


class _CheckedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect_checked


class _CheckedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect_checked


class _CheckedHTTP(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_CheckedHTTPConnection, req)


class _CheckedHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_CheckedHTTPSConnection, req, context=self._context)


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Every redirect target is checked like the link itself."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_link(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(req, timeout):
    # no proxy from the environment: the connection itself is checked (_connect_checked)
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _CheckedHTTP, _CheckedHTTPS,
                                       _CheckedRedirects).open(req, timeout=timeout)


def fetch(url, referer=None, timeout=120, limit=None, stop=None):
    """The link's bytes and content type. limit = the most bytes the answer may have: a longer one is refused (_TooBig)
    as soon as its header says so or the limit is passed; it is never read whole into memory. The link and each redirect
    target must be a public http / https address (check_link), else Refused. stop() = the project's Stop, asked between
    the parts of a file with a limit: pageimport.Stopped."""
    check_link(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer or url})
    with _open(req, timeout) as r:
        ctype = r.headers.get("Content-Type", "")
        if limit is None:
            return r.read(), ctype
        try:
            said = int(r.headers.get("Content-Length") or 0)
        except ValueError:
            said = 0
        if said > limit:
            raise _TooBig()
        parts, got = [], 0
        while True:
            if stop and stop():
                raise pageimport.Stopped()
            b = r.read(min(64 * 1024, limit + 1 - got))
            if not b:
                return b"".join(parts), ctype
            got += len(b)
            if got > limit:
                raise _TooBig()
            parts.append(b)


def _fetch_link(url, limit=None, too_big="the link's file is too big", stop=None):
    """fetch() with the link's failure as a fixed sentence (no exception text, which can name this server's paths).
    limit = the most bytes the file may have; a longer one is refused with the sentence too_big."""
    try:
        return fetch(url, limit=limit, stop=stop)
    except _TooBig:
        raise ValueError(too_big) from None
    except Refused:
        raise
    except urllib.error.HTTPError as e:
        raise ValueError(f"the link answered with an error ({e.code})") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ValueError("the link cannot be reached") from None


def _link_name(url, default):
    return os.path.basename(urllib.parse.unquote(urllib.parse.urlparse(url).path)) or default


def too_many_pixels(label, mp):
    """The fixed refusal of a page over the pixel limit (a loose picture, a page of a zip, a picture behind a link)."""
    return f"{label} has too many pixels: a page may have at most {mp:g} megapixels (cut a long strip into parts)"


def check_picture(fp, label, mp=None):
    """Can the picture be opened, and has it few enough pixels? Raises "<label> is not a picture file" (an empty file, a
    text file named .jpg, …), and "<label> has too many pixels: …" for a page over the pixel limit (mp, config
    limits.max_page_mp): the page limit is bytes, and a huge picture in few bytes would have the GPU ask for gigabytes of
    memory. The size is read from the header, before verify, so a decompression bomb is refused as such. Pillow's own
    errors (a ValueError of its decoder too) are never the sentence."""
    from PIL import Image
    mp = PAGE_MP if mp is None else mp
    try:
        with pageformats.open_page(fp) as im:   # the formats a page may be in, before anything is decoded
            w, h = im.size
            over = w * h > mp * 1000000
            if not over:
                im.verify()
    except Image.DecompressionBombError:
        over = True
    except Exception:
        raise ValueError(f"{label} is not a picture file") from None
    if over:
        raise ValueError(too_many_pixels(label, mp))


def page_megapixels(cfg=None):
    """How many megapixels one page may have (config limits.max_page_mp; 64 = 8,000 x 8,000, or 800 x 80,000)."""
    lim = (cfg or {}).get("limits") or {}
    return float(lim.get("max_page_mp") or PAGE_MP)


def size_limits(cfg=None):
    """(bytes one page of an archive may have, bytes all pages of one archive may unpack to) from the config."""
    lim = (cfg or {}).get("limits") or {}
    return (int(float(lim.get("max_page_mb") or PAGE_MB) * MB), int(float(lim.get("max_unpacked_mb") or UNPACKED_MB) * MB))


def page_too_big(label, page_bytes):
    """The fixed refusal of a page over the page limit (a loose picture, a page of a zip, a picture behind a link)."""
    return f"{label} is too big: a page may have at most {page_bytes / MB:g} MB"


def _zip_sizes(z, names, base, sizes=None, max_entries=None):
    """Refuses a page over the page limit and an archive whose pages add up to more than the total limit, from the
    zip's own directory and before a byte is unpacked (a small archive can unpack to a thousand times its size; the
    unpacking itself stops at the size the directory gives). Also refuses more entries than the cap, counted from the
    same directory and with the same count and sentence as a reader archive's (`walk_index`): every entry counts, page
    or not, before one of them is opened."""
    page_bytes, total_bytes = sizes or size_limits()
    max_entries = int(max_entries or archive_limits()[1])
    if len(z.infolist()) > max_entries:
        raise ValueError(f"{base} has too many entries: an archive may have at most {max_entries}")
    total = 0
    for entry in names:
        size = z.getinfo(entry).file_size
        if size > page_bytes:
            raise ValueError(page_too_big(f"{base}/{os.path.basename(entry)}", page_bytes))
        total += size
    if total > total_bytes:
        raise ValueError(f"{base} is too big: its pages unpack to more than {total_bytes / MB:g} MB")


def _copy_limited(src, out, limit):
    """src -> out, at most limit bytes; more than that (a directory that lies) is an unusable archive."""
    left = limit
    while True:
        b = src.read(min(MB, left + 1))
        if not b:
            return
        if len(b) > left:
            raise zipfile.BadZipFile("a member is longer than its directory entry says")
        out.write(b)
        left -= len(b)


def _check_size(src, limit):
    """Read src to the end without holding it, so a member longer than its directory entry says is found before its bytes
    are kept anywhere (the same check _copy_limited makes while it writes)."""
    left = limit
    while True:
        b = src.read(min(MB, left + 1))
        if not b:
            return
        if len(b) > left:
            raise zipfile.BadZipFile("a member is longer than its directory entry says")
        left -= len(b)


_CD_HEAD = 46   # a central directory record's fixed part (zipfile's sizeCentralDir)


def _zip_entries_over(fp, limit):
    """Does the zip in fp list more than limit entries? Read before zipfile.ZipFile(), which builds an object for every
    entry of the directory first (a few hundred bytes each, for entries of a hundred bytes or less): the count of the
    end-of-directory record (the zip64 one when there is one), then the directory itself walked as zipfile walks it
    (it does not trust the count), the fixed part of at most limit + 1 records read. False when the directory cannot be
    found this way (zipfile then gives its own answer)."""
    try:
        end = zipfile._EndRecData(fp)
        if not end:
            return False
        if end[zipfile._ECD_ENTRIES_TOTAL] > limit:
            return True
        size_cd, offset_cd = end[zipfile._ECD_SIZE], end[zipfile._ECD_OFFSET]
        if size_cd < (limit + 1) * _CD_HEAD:   # too short to hold more than limit records
            return False
        concat = end[zipfile._ECD_LOCATION] - size_cd - offset_cd
        starts = [offset_cd + concat]
        if end[zipfile._ECD_SIGNATURE] == zipfile.stringEndArchive64:   # zipfile's rule changed across versions
            starts.insert(0, offset_cd + concat - zipfile.sizeEndCentDir64 - zipfile.sizeEndCentDir64Locator)
        for start in starts:
            if start < 0:
                continue
            fp.seek(start)
            if fp.read(4) != zipfile.stringCentralDir:
                continue
            pos, count = start, 0
            while pos - start < size_cd:
                fp.seek(pos)
                head = fp.read(_CD_HEAD)
                if len(head) < _CD_HEAD or head[:4] != zipfile.stringCentralDir:
                    return False
                count += 1
                if count > limit:
                    return True
                n, m, k = struct.unpack("<3H", head[28:34])
                pos += _CD_HEAD + n + m + k
            return False
    except (OSError, ValueError, struct.error, OverflowError):
        pass
    return False


def _open_zip(fileobj, name, max_entries=None):
    """zipfile.ZipFile(fileobj), refused in a fixed sentence when it is not a zip, or when it lists more entries than the
    cap (max_entries, see archive_limits; the sentence of walk_index), before zipfile reads its directory."""
    cap = int(max_entries or archive_limits()[1])
    if _zip_entries_over(fileobj, cap):
        raise ValueError(f"{name} has too many entries: an archive may have at most {cap}")
    try:
        fileobj.seek(0)
        return zipfile.ZipFile(fileobj)
    except (zipfile.BadZipFile, OSError, ValueError):
        raise ValueError(f"{name} is not a zip file") from None


def _zip_pictures(z, name=None):
    """The page pictures of a zip in name order (dot files and __MACOSX skipped). With the zip's name: one of them
    encrypted (a password) is refused with its own sentence, not as "not a zip file"."""
    pics = sorted((i for i in z.namelist() if i.lower().endswith(PAGE_EXT) and not os.path.basename(i).startswith(".")
                   and "__MACOSX" not in i and not i.endswith("/")), key=natural)
    if name is not None:
        _refuse_locked(z, pics, name)
    return pics


def _refuse_locked(z, entries, name):
    """A zip whose entries are encrypted (general purpose flag bit 0: a password) -> the password-protected sentence."""
    if any(z.getinfo(e).flag_bits & 0x1 for e in entries):
        raise ValueError(LOCKED_ARCHIVE.format(label=name))


def extract_zip(fileobj, dest, n, max_pages=300, name="the zip", sizes=None, mp=None, max_entries=None, first=None):
    """Pictures of a zip / cbz in name order -> dest/NNN.ext. Returns the new count. More than max_pages in all, a page
    over the page size or pixel limit (sizes, see size_limits; mp, see page_megapixels), more entries than the cap
    (max_entries, see archive_limits) or pages that add up to more than the total limit: refused before anything is
    written. first (a First): only its pages come in, the others are not opened."""
    mp = page_megapixels() if mp is None else mp
    with _open_zip(fileobj, name, max_entries) as z:
        names = _zip_pictures(z, name)
        if first:
            names = names[:first.take(n, len(names))]
        if n + len(names) > max_pages:
            raise too_many(n + len(names), max_pages)
        _zip_sizes(z, names, name, sizes, max_entries)
        try:
            for entry in names:   # the header first: a page too big in bytes or pixels is refused before anything is written
                with z.open(entry) as src:
                    _check_size(src, z.getinfo(entry).file_size)   # no more than the directory names
                    src.seek(0)
                    check_picture(src, f"{name}/{os.path.basename(entry)}", mp)
            for entry in names:
                n += 1
                with z.open(entry) as src, open(os.path.join(dest, f"{n:03d}{os.path.splitext(entry)[1].lower()}"), "wb") as out:
                    _copy_limited(src, out, z.getinfo(entry).file_size)
        except (zipfile.BadZipFile, EOFError, zipfile.LargeZipFile):
            raise ValueError(f"{name} is not a zip file") from None
    return n


# ---- reader archives: .cbr / .rar and .cb7 / .7z through libarchive, .epub by the stdlib
#
# The zip path's safety applies to each of them, and in the same order: the entries and their sizes come from the
# archive's own index BEFORE anything is unpacked, so the page count, the per-page size, the total unpacked size and the
# entry count are refused from it; no entry may name a path outside the folder we unpack into, and only regular files are
# taken (no symlink, hard link or device). libarchive reads RAR4, RAR5 and 7z in one API, in Python through libarchive-c,
# and only in the decode child (pageimport.archive): it is C parsing a stranger's file, so a crash, a hang or a memory
# bomb in it ends that child with a plain sentence, never this process. walk_index / unpack_pages below are the rules
# the child applies to libarchive's reader; nothing in this process opens an archive with it.

NO_LIBARCHIVE = pageimport.NO_LIBARCHIVE
LOCKED_ARCHIVE = pageimport.ENCRYPTED   # "{label} is password-protected (it is not translated)": rar / 7z / zip alike
# ---- epub: a zip, the container -> the OPF -> the spine; one picture per spine item
EPUB_CONTAINER = "META-INF/container.xml"
EPUB_ENCRYPT = ("META-INF/encryption.xml", "META-INF/rights.xml")
EPUB_PROTECTED = "this epub is protected (it is not translated; protection is never worked around)"
EPUB_TEXT = "this epub is a text book, not a comic (it has no picture for every page)"
EPUB_XML_BYTES = 4 * 1024 * 1024   # one container / package / page XML file of an epub, unpacked
EPUB_XML_ALL = 16 * 1024 * 1024    # all of an epub's XML files together, unpacked (a comic page's: 1 – 3 KB)
ARCHIVE_MB = 400      # a reader archive's own bytes: over it, refused before its index is read (limits.max_archive_mb)
ENTRIES = 10000       # entries one reader archive may hold before its pictures are counted (limits.max_entries)


def unsafe_entry(name):
    """Why an archive entry may not be unpacked, or None when it may. Not a path check only: a name holding a backslash,
    a drive letter or a NUL byte is refused as well, and so is one that is absolute in either separator style."""
    if not name or "\x00" in name:
        return "an entry has no usable name"
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        return "an entry names a path outside the project"
    if any(part == ".." for part in n.split("/")):
        return "an entry names a path outside the project"
    return None


def entry_kind(entry):
    """"file" / "folder" / "link" / "device" for one libarchive entry. A link or a device is never taken."""
    if getattr(entry, "issym", False) or getattr(entry, "islnk", False):
        return "link"
    if getattr(entry, "isdev", False) or getattr(entry, "isblk", False) or getattr(entry, "ischr", False):
        return "device"
    if getattr(entry, "isdir", False):
        return "folder"
    return "file"


def archive_limits(cfg=None):
    """(the archive's own byte cap, the entry cap) from the config."""
    lim = (cfg or {}).get("limits") or {}
    return (int(float(lim.get("max_archive_mb") or ARCHIVE_MB) * MB), int(lim.get("max_entries") or ENTRIES))


def walk_index(arc, base, max_pages, n, sizes, max_entries, every=False):
    """Walk a reader archive's index (arc: an opened libarchive reader, in the decode child; nothing here opens one) and
    apply every limit AS the index is read, never after: stepping a solid 7z's index decompresses the entry before it, so a
    bomb must be stopped at the entry that passes a limit, not once the whole index has been walked. sizes = (page bytes,
    total bytes). Returns the picture entries [(name, size)] in the index's order; size None for an entry whose index
    gives no size (libarchive-c: not set): such a page is held to the page and total caps as it is unpacked
    (unpack_pages), not passed as 0 bytes and then refused as too big. every: the pages are all counted, not refused by
    their number (a project that takes only the first ones, First: which those are is known once all names are sorted)."""
    page_bytes, total_bytes = sizes
    pages, total, seen, count = [], 0, set(), 0
    for e in arc:
        count += 1
        if count > max_entries:
            raise ValueError(f"{base} has too many entries: an archive may have at most {max_entries}")
        name = getattr(e, "pathname", "") or ""
        kind = entry_kind(e)
        if kind != "file":
            # a folder is skipped (the zip path skips folders too); a link or a device is never taken
            if kind in ("link", "device"):
                raise ValueError(f"{base} holds a link, not a page picture")
            continue
        bad = unsafe_entry(name)
        if bad:
            raise ValueError(f"{base}: {bad}")
        low = name.lower()
        if low.endswith(ZIP_EXT + RAR_EXT + SEVEN_EXT + EPUB_EXT):
            # an archive inside an archive is not a page and is never opened
            raise ValueError(f"{base} holds another archive, not a page picture")
        known = getattr(e, "size", None) is not None
        size = int(getattr(e, "size", 0) or 0)
        # EVERY file entry counts towards the total, page or not: a solid 7z has to unpack an entry to step past it,
        # so a huge file that is not a picture would cost just as much as a huge page (an entry without a size counts
        # here as 0; a page among them counts as it is unpacked)
        total += size
        if total > total_bytes:
            raise ValueError(f"{base} is too big: its pages unpack to more than {total_bytes / MB:g} MB")
        if not (low.endswith(PAGE_EXT) and not os.path.basename(name).startswith(".") and "__MACOSX" not in name):
            continue
        if size > page_bytes:
            raise ValueError(page_too_big(f"{base}/{os.path.basename(name)}", page_bytes))
        # two entries that resolve to the same path would overwrite one another
        key = name.replace("\\", "/")
        if key in seen:
            raise ValueError(f"{base} holds two entries with the same name ({name})")
        seen.add(key)
        pages.append((name, size if known else None))
        if not every and n + len(pages) > max_pages:
            raise too_many(n + len(pages), max_pages)
    if not pages:
        raise ValueError(f"{base} holds no page pictures")
    return pages


def unpack_pages(arc, pages, work, total_bytes, name, page_bytes=None):
    """The pages walk_index picked ([(entry name, size)] in the order they are to have) out of arc (an opened libarchive
    reader, in the decode child) -> their files in work, "NNNN.ext" by that order. Each entry is capped at the size its
    own index entry names, all of them at total_bytes; an entry whose index gives no size (None) at page_bytes, the
    limit of one page (over it: that page's own sentence)."""
    rank = {p: k for k, (p, _size) in enumerate(pages, 1)}
    limits = dict(pages)
    got, written = {}, 0
    for e in arc:
        p = getattr(e, "pathname", "") or ""
        if p not in rank or p in got:
            continue
        out = f"{rank[p]:04d}{os.path.splitext(p)[1].lower()}"
        unknown = limits[p] is None
        left = (page_bytes if page_bytes is not None else total_bytes) if unknown else limits[p]
        with open(os.path.join(work, out), "wb") as w:
            for block in e.get_blocks():
                if len(block) > left and unknown and page_bytes is not None:
                    raise ValueError(page_too_big(f"{name}/{os.path.basename(p)}", page_bytes))
                if len(block) > left:   # an entry longer than its index says: a bomb, not an archive
                    raise ValueError(f"{name} is too big: its pages unpack to more than {total_bytes / MB:g} MB")
                left -= len(block)
                written += len(block)
                if written > total_bytes:
                    raise ValueError(f"{name} is too big: its pages unpack to more than {total_bytes / MB:g} MB")
                w.write(block)
        got[p] = out
    if set(got) != set(rank):
        raise ValueError(f"{name} cannot be read here; re-pack it as .cbz")
    return [got[p] for p, _size in pages]


def archive_kind(base, data, decode=None):
    """What reads one upload whose name is an archive's: "zip" (the stdlib, in this process), "rar" / "7z" (the decode
    child) or "epub" (the stdlib's epub reader), or None for a name that is no archive's. The NAME picks the path and the
    first bytes may move it within the archive paths: a zip repacked and saved under the old .cbr / .rar name was read
    before the decode child existed, so it goes the zip path again, and a RAR or 7z wearing a .cbz / .zip name goes the
    child's, never zipfile. Bytes that name no format at all under a reader's name are refused with the reader's own
    sentence; under a .zip / .cbz name the zip reader names the file ("is not a zip file"), as it always did."""
    low = base.lower()
    if low.endswith(EPUB_EXT):
        return "epub"
    if low.endswith(ZIP_EXT + RAR_EXT + SEVEN_EXT):
        head = bytes(data[:8])
        if pageimport.is_zip(head):
            if not low.endswith(ZIP_EXT):   # a zip behind a reader's name keeps that name's own byte cap
                archive_bytes = int((decode or {}).get("archive_bytes") or archive_limits()[0])
                if len(data) > archive_bytes:
                    raise ValueError(f"{base} is too big: an archive may have at most {archive_bytes / MB:g} MB")
            return "zip"
        fmt = pageimport.archive_format(head)
        if fmt:
            return "rar" if fmt.startswith("rar") else "7z"
        if low.endswith(ZIP_EXT):
            return "zip"
        raise ValueError(pageimport.UNREADABLE.format(label=base))
    return None


def entry_cap(decode=None):
    """The most entries one archive may hold: limits.max_entries (the project's decode limits when given)."""
    return int((decode or {}).get("max_entries") or archive_limits()[1])


def _read_archive(data, name, max_pages, n, sizes, mp, tmp_parent, out_dir, decode=None, log=None, first=None):
    """A .rar / .cbr / .7z / .cb7 given as bytes, read by the decode child (pageimport.archive) -> [(entry name, size,
    the page's file in out_dir or None)] in name order. The archive's own bytes over the cap are refused before anything
    else; libarchive is never loaded in this process (the package is looked up; the child loads it). decode: the project's
    limits (see _decode; also "archive_bytes",
    "max_entries" from limits.max_archive_mb / max_entries)."""
    d = decode or {}
    caps = archive_limits()
    archive_bytes, max_entries = int(d.get("archive_bytes") or caps[0]), int(d.get("max_entries") or caps[1])
    if len(data) > archive_bytes:
        raise ValueError(f"{name} is too big: an archive may have at most {archive_bytes / MB:g} MB")
    if not pageimport.have_libarchive():
        # looked up only: loading the library is the child's (it says so, with the cause in the log, when the C library
        # itself is what is missing)
        (log or _stderr)("[transapp] libarchive could not be loaded: the libarchive-c package is not installed")
        raise ValueError(NO_LIBARCHIVE)
    mp = page_megapixels() if mp is None else mp
    parent = tmp_parent or tempfile.gettempdir()
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="arc_in_", dir=parent) as td:
        path = os.path.join(td, "in.arc")
        with open(path, "wb") as f:
            f.write(data)
        return pageimport.archive(path, name, max_pages, n, sizes or size_limits(), max_entries, mp, td, out_dir,
                                  memory_mb=d.get("memory_mb") or pageimport.MEMORY_MB,
                                  seconds=d.get("seconds") or pageimport.SECONDS, log=log or _stderr,
                                  stop=d.get("stop") or (lambda: False), wait=d.get("wait"), first=first)


class Checked:
    """What check_uploads already read of the uploads, for save_uploads to use instead of reading them again: the pages
    of each rar / 7z, unpacked and checked by the decode child in a folder of its own here (save_uploads moves them in).
    Known by the upload's name and its very bytes object (the same list goes to both). A context manager: its folder,
    with what nobody took, goes at the end."""

    def __init__(self, parent):
        os.makedirs(parent, exist_ok=True)
        self.dir = tempfile.mkdtemp(prefix="checked_", dir=parent)
        self._pages = {}

    def folder(self):
        return tempfile.mkdtemp(prefix="arc_", dir=self.dir)

    def put(self, name, data, pages):
        self._pages[(name, id(data))] = (data, pages)

    def take(self, name, data):
        """The checked pages [(entry name, size, file)] of this upload, once (None: not checked here)."""
        got = self._pages.pop((name, id(data)), None)
        return got[1] if got is not None and got[0] is data else None

    def close(self):
        self._pages.clear()
        shutil.rmtree(self.dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _extract_archive(data, dest, n, max_pages, name, sizes, mp, tmp_parent, ext, decode=None, log=None, checked=None,
                     first=None):
    """A .rar / .cbr / .7z / .cb7 of page pictures -> dest/NNN.ext, in name order. The decode child reads it with every
    limit applied as it goes and checks every page; only then are the pages moved in. checked (a Checked): the pages
    check_uploads already had the child read, moved in without reading the archive again."""
    page_bytes = (sizes or size_limits())[0]
    parent = tmp_parent or os.path.dirname(os.path.abspath(dest))
    with tempfile.TemporaryDirectory(prefix="arc_", dir=parent) as td:
        pages = checked.take(name, data) if checked is not None else None
        if pages is None:
            pages = _read_archive(data, name, max_pages, n, sizes, mp, parent, td, decode, log, first)
        elif first:
            pages = pages[:first.take(n, len(pages))]
        if n + len(pages) > max_pages:   # (checked with the pages before it in the upload order, this is name order)
            raise too_many(n + len(pages), max_pages)
        for entry, _size, path in pages:
            if os.path.getsize(path) > page_bytes:
                raise ValueError(page_too_big(f"{name}/{os.path.basename(entry)}", page_bytes))
        for entry, _size, path in pages:
            n += 1
            shutil.move(path, os.path.join(dest, f"{n:03d}{os.path.splitext(entry)[1].lower()}"))
    return n


def extract_rar(data, dest, n, max_pages=300, name="the archive", sizes=None, mp=None, tmp_parent=None, decode=None,
                log=None, checked=None, first=None):
    """A .cbr / .rar of page pictures -> dest/NNN.ext, through libarchive in the decode child, with the zip path's
    safety."""
    return _extract_archive(data, dest, n, max_pages, name, sizes, mp, tmp_parent, ".rar", decode, log, checked, first)


def extract_7z(data, dest, n, max_pages=300, name="the archive", sizes=None, mp=None, tmp_parent=None, decode=None,
               log=None, checked=None, first=None):
    """A .cb7 / .7z of page pictures -> dest/NNN.ext, through libarchive in the decode child, with the zip path's
    safety."""
    return _extract_archive(data, dest, n, max_pages, name, sizes, mp, tmp_parent, ".7z", decode, log, checked, first)


class _Unsafe(ValueError):
    """An epub XML file that declares an entity or a DTD with an internal subset (its fixed sentence)."""


def _expat_tree(blob, what, only=None):
    """blob parsed by expat into an ElementTree element: elements and their attributes only (the text is not kept: the
    picture references are attributes), names as ElementTree writes them ({namespace}name). With only (local element
    names, lower case): no tree, just [(local name, attributes)] of those elements in document order (a page's picture
    references, without holding every element of the page). The refusals are expat's own handlers, so they hold whatever
    the file's encoding (a byte search does not see a UTF-16 `<!ENTITY`): a DOCTYPE with an internal subset, and any
    entity declaration, parsed or not. Raises _Unsafe, or pyexpat.ExpatError."""
    import pyexpat
    import xml.etree.ElementTree as ET
    p = pyexpat.ParserCreate(namespace_separator="}")
    subset, names = [], {}

    def name(n):   # one string per distinct name (expat hands a new one for every element)
        v = names.get(n)
        if v is None:
            v = names[n] = "{" + n if "}" in n else n
        return v

    def doctype(_name, _sysid, _pubid, has_internal_subset):
        if has_internal_subset:
            subset.append(True)

    def doctype_end():
        # refused at its end, so an entity declared inside it is named as such (nothing in a subset is expanded before
        # its entities are declared, and the first declaration is refused)
        if subset:
            raise _Unsafe(f"this epub is not readable ({what} declares a DTD with an internal subset)")

    def entity(*_args):
        raise _Unsafe(f"this epub is not readable ({what} declares an entity)")

    p.StartDoctypeDeclHandler = doctype
    p.EndDoctypeDeclHandler = doctype_end
    p.EntityDeclHandler = entity
    p.UnparsedEntityDeclHandler = entity
    if only is None:
        tree = ET.TreeBuilder()
        p.StartElementHandler = lambda tag, attrs: tree.start(name(tag), {name(k): v for k, v in attrs.items()})
        p.EndElementHandler = lambda tag: tree.end(name(tag))
        p.Parse(blob, True)
        return tree.close()
    found = []

    def start(tag, attrs):
        local = tag.rsplit("}", 1)[-1].lower()
        if local in only:
            found.append((local, {name(k): v for k, v in attrs.items()}))
    p.StartElementHandler = start
    p.Parse(blob, True)
    return found


def _epub_xml(blob, what, only=None):
    """Parse one of the epub's small XML files (_expat_tree: elements and attributes).

    A real epub page carries a DOCTYPE (EPUB 3: `<!DOCTYPE html>`, EPUB 2: the XHTML 1.1 one), so a DOCTYPE is allowed —
    but only without an internal subset, and no entity may be declared: expat's own handlers refuse both, in any encoding.
    Expat fetches no external DTD, so an external one is inert; without an internal subset there is nothing for it to
    expand either. An HTML entity such as `&nbsp;` is undefined once no DTD supplies it, and it must not make the book
    unreadable: the second parse replaces the named entities with a space first, which is enough to find the picture
    references. only: see _expat_tree."""
    import pyexpat
    try:
        return _expat_tree(blob, what, only)
    except pyexpat.ExpatError:
        pass
    try:
        # no DTD here, so a named entity (HTML's &nbsp; and its like) is not defined: put a space where one appears
        relaxed = re.sub(rb"&[A-Za-z][A-Za-z0-9]{1,30};", b" ", blob)
        return _expat_tree(relaxed, what, only)
    except pyexpat.ExpatError:
        raise ValueError(f"this epub is not readable ({what} is broken)") from None


def _epub_read(z, entry, what, spent=None):
    """One of the epub's small XML files, read in this process: at most EPUB_XML_BYTES by its directory entry (a zip
    squeezes a gigabyte of one letter into a megabyte; a real container, package or page is a few kilobytes), and, with
    spent (a one-number list: what this epub's XML files took so far), at most EPUB_XML_ALL for all of them together,
    counted before the file is unpacked (zipfile unpacks no more than the size its entry gives)."""
    size = z.getinfo(entry).file_size
    if size > EPUB_XML_BYTES:
        raise ValueError(f"this epub is not readable ({what} is too big)")
    if spent is not None:
        if spent[0] + size > EPUB_XML_ALL:
            raise ValueError(f"this epub is not readable (its XML files come to more than {EPUB_XML_ALL // MB} MB)")
        spent[0] += size
    return z.read(entry)


def _epub_paths(z, names):
    """The container entry the epub names, or None when it is not there."""
    low = {n.lower(): n for n in names}
    return low.get(EPUB_CONTAINER.lower())


EPUB_SPINE = (2, 16)   # a spine may name at most 2 x the pages left + 16 items (a cover, a contents page, …)


def _go_on(stop):
    """Raises pageimport.Stopped once stop() is true (the request's client went away, the project's Stop)."""
    if stop is not None and stop():
        raise pageimport.Stopped()


def _epub_entries(z, name, max_pages=None, n=0, stop=None, first=None):
    """The picture entries of a fixed-layout comic epub, in the OPF's spine order (not name order). A protection file, a
    reflowable text epub or a broken structure raises a plain sentence. Nothing is written. With max_pages (n pages in the
    project already): a spine far longer than the pages left (EPUB_SPINE) is refused before any page is read, and the walk
    stops at the first picture over the limit (the count named is then the pictures found plus the spine items not yet
    read: one picture each at most). Each spine file is read and parsed once, however often the spine names it; all the
    XML files read come to EPUB_XML_ALL at most, and more spine files without a picture than the EPUB_SPINE[1] a spine
    may hold anyway (a cover, a contents page) make it a text book at once. stop: looked at before each spine file.
    first (a First): the walk ends at the last page it takes; the rest of the spine is counted as one page an item."""
    names = z.namelist()
    spent = [0]   # the bytes of XML read so far (_epub_read)
    for protect in EPUB_ENCRYPT:   # the protection this format uses names the files it protects
        if any(x.lower() == protect.lower() for x in names):
            raise ValueError(EPUB_PROTECTED)
    if any(z.getinfo(x).flag_bits & 0x1 for x in names):   # entries behind a zip password: protected too
        raise ValueError(EPUB_PROTECTED)
    container = _epub_paths(z, names)
    if not container:
        raise ValueError(f"{name} is not an epub")
    root = _epub_xml(_epub_read(z, container, EPUB_CONTAINER, spent), EPUB_CONTAINER)
    opf_path = None
    for el in root.iter():
        if el.tag.endswith("rootfile"):
            opf_path = el.get("full-path")
            break
    if not opf_path or opf_path not in names:
        raise ValueError(f"{name} is not an epub")
    opf = _epub_xml(_epub_read(z, opf_path, "the package", spent), "the package")
    base_dir = os.path.dirname(opf_path)
    manifest, spine = {}, []
    for el in opf.iter():
        tag = el.tag.split("}")[-1]
        if tag == "item" and el.get("id"):
            manifest[el.get("id")] = (el.get("href") or "", el.get("media-type") or "")
        elif tag == "itemref" and el.get("idref"):
            spine.append(el.get("idref"))
    if not spine:
        raise ValueError(f"{name} is not an epub")
    left = None if max_pages is None else max(0, int(max_pages) - int(n))
    room = first.take(n, len(spine)) if first else None   # (at most the spine; what is no page comes off below)
    if first is None and left is not None and len(spine) > EPUB_SPINE[0] * left + EPUB_SPINE[1]:
        raise too_many(int(n) + len(spine), int(max_pages))
    names_set = set(names)
    pages, read = [], {}   # read: spine file -> the picture it shows (None: none), each file parsed once
    blank = 0              # spine files read that show no picture
    for k, idref in enumerate(spine):
        _go_on(stop)
        if room is not None and len(pages) >= room:   # (at 0 the first item: a file that is all left out)
            first.of -= k - len(pages)
            return pages
        href, mtype = manifest.get(idref, ("", ""))
        if not href:
            raise ValueError(f"{name} is not an epub")
        ref = urllib.parse.unquote(href)
        full = os.path.normpath(os.path.join(base_dir, ref)).replace(os.sep, "/")
        if full not in names_set:
            raise ValueError(f"{name} is not an epub")
        if full.lower().endswith(PAGE_EXT):
            pic = full   # a spine item that is a picture itself
        elif mtype and "xhtml" not in mtype and "xml" not in mtype:
            continue   # a style sheet or a font in the spine: no page
        elif full in read:
            pic = read[full]
        else:
            pic = None
            for img in _epub_pictures(_epub_read(z, full, "a page", spent)):
                pic = _epub_resolve(base_dir, full, img, names_set)
                if pic:
                    break
            read[full] = pic
            if pic is None:
                blank += 1
                if blank > EPUB_SPINE[1]:   # a comic's spine has a few such pages; a text book has nothing else
                    raise ValueError(EPUB_TEXT)
        if pic:
            pages.append(pic)
            if left is not None and len(pages) > left:
                raise too_many(int(n) + len(pages) + len(spine) - k - 1, int(max_pages))
    if not pages:
        raise ValueError(EPUB_TEXT)
    if first:
        first.of -= len(spine) - len(pages)
    return pages


def extract_epub(fileobj, dest, n, max_pages=300, name="the epub", sizes=None, mp=None, max_entries=None, stop=None,
                 first=None):
    """A fixed-layout comic epub -> dest/NNN.ext, in the OPF's spine order (not name order). A reflowable text epub, a
    protected one, or one with a broken / unusual structure is refused with a plain sentence; more entries than the cap
    (max_entries, see archive_limits) is refused from the zip's directory, before one is opened. stop: the request's (or
    the project's), looked at between files: pageimport.Stopped."""
    with _open_zip(fileobj, name, max_entries) as z:
        pages = _epub_checked(z, name, n, max_pages, sizes, mp, max_entries, stop, first)
        try:
            for entry in pages:
                _go_on(stop)
                n += 1
                with open(os.path.join(dest, f"{n:03d}{os.path.splitext(entry)[1].lower()}"), "wb") as out:
                    out.write(z.read(entry))
        except (zipfile.BadZipFile, EOFError):
            raise ValueError(f"{name} is not an epub") from None
    return n


def _epub_checked(z, name, n, max_pages, sizes, mp, max_entries=None, stop=None, first=None):
    """An epub's page entries in spine order, every one checked as a zip's page is before anything is written: the
    entry cap, the count, each page's bytes, all of them together, then each page opened (check_picture). stop: see
    extract_epub."""
    mp = page_megapixels() if mp is None else mp
    page_bytes, total_bytes = sizes or size_limits()
    max_entries = int(max_entries or archive_limits()[1])
    if len(z.infolist()) > max_entries:
        raise ValueError(f"{name} has too many entries: an archive may have at most {max_entries}")
    pages = _epub_entries(z, name, max_pages, n, stop, first)
    if n + len(pages) > max_pages:
        raise too_many(n + len(pages), max_pages)
    total = 0
    for entry in pages:
        size = z.getinfo(entry).file_size
        if size > page_bytes:
            raise ValueError(page_too_big(f"{name}/{os.path.basename(entry)}", page_bytes))
        total += size
    if total > total_bytes:
        raise ValueError(f"{name} is too big: its pages unpack to more than {total_bytes / MB:g} MB")
    try:
        for entry in pages:   # the header first: a page too big in bytes or pixels is refused before anything is written
            _go_on(stop)
            check_picture(io.BytesIO(z.read(entry)), f"{name}/{os.path.basename(entry)}", mp)
    except (zipfile.BadZipFile, EOFError):
        raise ValueError(f"{name} is not an epub") from None
    return pages


def _epub_pictures(blob):
    """The picture references of one XHTML spine item, in order: <img src>, <image xlink:href> / <image href> (an SVG
    wrapper), and an <object data>. Only those elements are kept while the page is parsed."""
    refs = []
    for tag, attrs in _epub_xml(blob, "a page", only=("img", "image", "object")):
        if tag == "img":
            refs.append(attrs.get("src"))
        elif tag == "image":
            refs.append(attrs.get("href") or attrs.get("{http://www.w3.org/1999/xlink}href"))
        elif tag == "object":
            refs.append(attrs.get("data"))
    return [r for r in refs if r]


def _epub_resolve(base_dir, page_path, ref, names):
    """A page's picture reference -> the zip entry it names, or None (an external URL is never followed)."""
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", ref):
        return None
    ref = urllib.parse.unquote(ref.split("#", 1)[0])
    if not ref:
        return None
    page_dir = os.path.dirname(page_path)
    cand = os.path.normpath(os.path.join(page_dir, ref)).replace(os.sep, "/")
    if cand in names:
        return cand
    cand2 = os.path.normpath(os.path.join(base_dir, ref)).replace(os.sep, "/") if base_dir else cand
    return cand2 if cand2 in names else None


def _archive_pages(data, base, max_pages, n, sizes, mp, tmp_parent=None, decode=None, log=None, checked=None):
    """The page entries [(name, size)] of a rar / 7z in name order, judged by the decode child with the rules extract_rar /
    extract_7z apply, every page opened as a zip's page is (check_picture): check_uploads judges an upload before the
    project is made. Nothing kept, unless checked (a Checked) is given: then the pages the child unpacked are kept there
    for save_uploads, so the archive is read once."""
    out_dir = checked.folder() if checked is not None else None
    pages = _read_archive(data, base, max_pages, n, sizes, mp, tmp_parent, out_dir, decode, log)
    if checked is not None:
        checked.put(base, data, pages)
    return [(e, s) for e, s, _ in pages]


def _epub_pages(data, base, max_pages, n, sizes, mp=None, max_entries=None, stop=None):
    """How many pages an epub holds, judged without writing anything: the same walk and the same checks of every page
    extract_epub makes (stop: see there)."""
    with _open_zip(io.BytesIO(data), base, max_entries) as z:
        return len(_epub_checked(z, base, n, max_pages, sizes, mp, max_entries, stop))


def _pdf_pages(path, name):
    """The page count of a PDF file (pdfinfo, poppler-utils). A locked PDF (it asks for a password, or carries copy
    protection, which pdftoppm would not keep) is refused."""
    if not (shutil.which("pdfinfo") and shutil.which("pdftoppm")):
        raise ValueError(NO_POPPLER)
    r = subprocess.run(["pdfinfo", path], capture_output=True, text=True, timeout=120, env=config.child_env())
    if pageimport.pdf_locked(r.stdout, r.stderr):
        raise ValueError(pageimport.LOCKED.format(label=name))
    m = re.search(r"^Pages:\s+(\d+)", r.stdout or "", re.M)
    if r.returncode != 0 or not m or int(m.group(1)) < 1:
        raise ValueError(f"{name} is not a readable PDF")
    return int(m.group(1))


def pdf_page_count(data, tmp_dir, name="the PDF"):
    """The page count of a PDF given as bytes (written to a temporary file under tmp_dir, on the data drive)."""
    os.makedirs(tmp_dir, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pdf_check_", dir=tmp_dir) as td:
        pdf = os.path.join(td, "in.pdf")
        with open(pdf, "wb") as f:
            f.write(data)
        return _pdf_pages(pdf, name)


def _stderr(m):
    print(m, file=sys.stderr, flush=True)


def _decode(items, work_parent, mp, decode=None, log=None):
    """pageimport.decode with the project's limits (decode = {"memory_mb", "seconds", "stop", "wait"}: config
    limits.import_mb / import_seconds, the module's own when not given; stop = the project's Stop or a request whose
    client went away; wait = the most seconds a request waits for the import lock, then picture_gate.Busy). The tools'
    own words go to the server log only, through the caller's log when it has one (the hosted job filters what its log
    may hold)."""
    d = decode or {}
    return pageimport.decode(items, work_parent, mp, memory_mb=d.get("memory_mb") or pageimport.MEMORY_MB,
                             seconds=d.get("seconds") or pageimport.SECONDS, log=log or _stderr,
                             stop=d.get("stop") or (lambda: False), wait=d.get("wait"))


def extract_pdf(data, dest, n, max_pages=300, name="the PDF", log=None, sizes=None, mp=None, decode=None, first=None):
    """A PDF -> its pages as dest/NNN.png, each at its own resolution (pageimport.page_dpi: a scan at its pictures' ppi, a
    drawn page at 300 dpi; at most mp megapixels, see page_megapixels), rendered and written by the decode child
    (pageimport). Too many pages, a locked PDF, pages that add up to more than the archive limit (sizes, see size_limits):
    refused, nothing written."""
    if not (shutil.which("pdftoppm") and shutil.which("pdfinfo")):
        raise ValueError(NO_POPPLER)
    mp = page_megapixels() if mp is None else mp
    page_bytes, total_bytes = sizes or size_limits()
    # unpacked next to the project's pages (the data drive), not in the system temp folder
    with tempfile.TemporaryDirectory(prefix="pdf_tmp_", dir=os.path.dirname(os.path.abspath(dest))) as td:
        pdf = os.path.join(td, "in.pdf")
        with open(pdf, "wb") as f:
            f.write(data)
        pages = _pdf_pages(pdf, name)
        if first:
            pages = first.take(n, pages)
            if not pages:
                return n
        if n + pages > max_pages:
            raise too_many(n + pages, max_pages)
        _decode([{"path": pdf, "kind": "pdf", "label": name, "max_bytes": total_bytes, "page_bytes": page_bytes,
                  "out": [os.path.join(dest, f"{n + k:03d}") for k in range(1, pages + 1)]}], td, mp, decode, log)
    return n + pages


def extract_master(data, dest, n, max_pages=300, name="the file", kind="tiff", log=None, sizes=None, mp=None,
                   decode=None, first=None):
    """A master file (pageimport.KINDS): every page of a TIFF, the flattened picture of a Photoshop PSD -> dest/NNN.png,
    decoded by the child (pageimport). Counted and checked from its headers first: too many pages, a page over the pixel
    limit, a Photoshop colour mode this server cannot read (or no psd-tools): refused, nothing written. The file may have
    the bytes of an archive (sizes[1]: one layered page is big), and so may all its pages together."""
    mp = page_megapixels() if mp is None else mp
    total_bytes = (sizes or size_limits())[1]
    if len(data) > total_bytes:
        raise ValueError(pageimport.too_big(name, total_bytes))
    pages = pageimport.master_pages(io.BytesIO(data), name, kind, mp)
    if first:
        pages = first.take(n, pages)
        if not pages:
            return n
    if n + pages > max_pages:
        raise too_many(n + pages, max_pages)
    with tempfile.TemporaryDirectory(prefix="master_tmp_", dir=os.path.dirname(os.path.abspath(dest))) as td:
        path = os.path.join(td, "in" + (".tif" if kind == "tiff" else ".psd"))
        with open(path, "wb") as f:
            f.write(data)
        _decode([{"path": path, "kind": kind, "label": name, "max_bytes": total_bytes, "first": bool(first),
                  "out": [os.path.join(dest, f"{n + k:03d}") for k in range(1, pages + 1)]}], td, mp, decode, log)
    return n + pages


def settle(paths, labels=None, mp=None, decode=None, log=None):
    """Page pictures already written (a project's src, a link's scratch folder) that cannot stay as they are
    (pageimport.needs_decode: CMYK, 16-bit grey, an ICC profile other than sRGB, transparency, an EXIF turn) -> decoded by
    the child, each in its own place (its name with .png, or .jpg for a JPEG). Returns the paths, the new ones for those;
    on a refusal nothing is changed. labels = {path: the name a sentence gives}."""
    paths = list(paths)
    mp = page_megapixels() if mp is None else mp
    todo = []
    for i, p in enumerate(paths):
        try:
            need = pageimport.needs_decode(p)[0]
        except Exception:   # checked before it was written; the worker refuses what it cannot read
            need = False
        if need:
            todo.append(i)
    if not todo:
        return paths
    def stem(p, i):   # its own name unless another file has it with .png / .jpg (a link's folder: a.jpg next to a.png)
        s = os.path.splitext(p)[0]
        taken = [s + e for e in (".png", ".jpg") if os.path.abspath(s + e) != os.path.abspath(p) and os.path.exists(s + e)]
        return f"{s}_{i}" if taken else s
    items = [{"path": paths[i], "kind": "picture", "label": (labels or {}).get(paths[i]) or os.path.basename(paths[i]),
              "out": [stem(paths[i], i)], "replaces": paths[i]} for i in todo]
    done = _decode(items, os.path.dirname(os.path.dirname(os.path.abspath(paths[todo[0]]))), mp, decode, log)
    for i, new in zip(todo, done):
        paths[i] = new[0]
    return paths


def check_uploads(uploads, max_pages=300, tmp_dir=None, sizes=None, mp=None, decode=None, log=None, checked=None):
    """Before a project is made from uploads = [(file name, bytes)]: every zip / cbz is a zip, every PDF readable, all pages
    together at most max_pages, no page (loose or inside a zip) over the page size or pixel limit (sizes, see size_limits;
    mp, see page_megapixels) and no zip unpacking to more than the total limit, every picture (loose or inside a zip) opens.
    Raises ValueError with a fixed sentence that names the file; returns the page count. A master file (TIFF, PSD / PSB)
    is counted and checked from its headers (pageimport.master_pages), with the byte limit of an archive; a locked PDF is
    refused. A rar / 7z is read by the decode child (decode = the project's limits, see _read_archive) and an epub here,
    every page of either opened as a zip's is; with checked (a Checked), the rar / 7z pages the child unpacked are kept
    there for save_uploads (one reading, not two). Other files are ignored (as in save_uploads)."""
    page_bytes, total_bytes = sizes or size_limits()
    mp = page_megapixels() if mp is None else mp
    total, loose, zips, archives = 0, [], [], []
    for name, data in uploads:
        base = os.path.basename(name or "")
        low = base.lower()
        kind = archive_kind(base, data, decode)   # the name picks the path, the bytes may move it (never a rar / 7z to zip)
        if kind == "zip":
            z = _open_zip(io.BytesIO(data), base, entry_cap(decode))
            try:
                names = _zip_pictures(z, base)
            except ValueError:
                z.close()
                raise
            total += len(names)
            zips.append((base, z, names))
        elif kind in ("rar", "7z"):
            # read by the decode child with the rules extract_rar / extract_7z apply and every page opened, nothing
            # kept: a refused archive (or a damaged page in it) is refused before the project is made
            total += len(_archive_pages(data, base, max_pages, total, sizes, mp, tmp_dir, decode, log, checked))
        elif low.endswith(EPUB_EXT):
            total += _epub_pages(data, base, max_pages, total, sizes, mp, entry_cap(decode), (decode or {}).get("stop"))
        elif low.endswith(".pdf"):
            total += pdf_page_count(data, tmp_dir or tempfile.gettempdir(), base)
        elif pageimport.kind_of(low):
            if len(data) > total_bytes:
                raise ValueError(pageimport.too_big(base, total_bytes))
            total += pageimport.master_pages(io.BytesIO(data), base, pageimport.kind_of(low), mp)
        elif low.endswith(NOT_READ_EXT):
            raise not_a_picture(base)
        elif low.endswith(PAGE_EXT):
            total += 1
            loose.append((base, data))
    try:
        if total > max_pages:   # the count first: cheap, and the most likely refusal
            raise too_many(total, max_pages)
        for base, z, names in zips:   # sizes next: from the directories, before any page is unpacked into memory
            _zip_sizes(z, names, base, sizes, entry_cap(decode))
        for base, data in loose:   # a loose page has the limit of a page in a zip or behind a link
            if len(data) > page_bytes:
                raise ValueError(page_too_big(base, page_bytes))
            check_picture(io.BytesIO(data), base, mp)
        for base, z, names in zips:
            for entry in names:
                label = f"{base}/{os.path.basename(entry)}"
                try:
                    blob = z.read(entry)
                except (zipfile.BadZipFile, EOFError, OSError, RuntimeError):
                    raise ValueError(f"{base} is not a zip file") from None
                check_picture(io.BytesIO(blob), label, mp)
    finally:
        for _, z, _ in zips:
            z.close()
    return total


def save_uploads(uploads, dest, n, max_pages=300, log=None, sizes=None, mp=None, decode=None, checked=None, first=None):
    """uploads = [(file name, bytes)] in name order: pictures, .zip / .cbz, .rar / .cbr, .7z / .cb7, .epub, .pdf, master
    files (TIFF, PSD / PSB); anything else is ignored. Any of them that brings the count over max_pages is refused (nothing
    is cut); loose pictures are counted by the project's run. A loose picture over the page size or pixel limit, a master
    file over the archive limit or that cannot be read here (sizes, mp: see size_limits / page_megapixels) is refused before
    anything is written. PDF pages and master files are decoded by the child (pageimport; decode = its limits, see
    _decode), and so are the pictures that cannot stay as they are (settle) once all are in. checked: what check_uploads
    kept (a Checked): a rar / 7z it read is not read again. first (a First): only the first pages come in, in this same
    order; what comes in is held to max_pages as ever."""
    page_bytes, total_bytes = sizes or size_limits()
    mp = page_megapixels() if mp is None else mp
    for name, data in uploads:
        base = os.path.basename(name or "")
        low = base.lower()
        if low.endswith(NOT_READ_EXT):
            raise not_a_picture(base)
        if low.endswith(PAGE_EXT):
            if len(data) > page_bytes:
                raise ValueError(page_too_big(base, page_bytes))
            check_picture(io.BytesIO(data), base, mp)   # opens it, and refuses too many pixels, before anything is written
        elif pageimport.kind_of(low):
            if len(data) > total_bytes:
                raise ValueError(pageimport.too_big(base, total_bytes))
            pageimport.master_pages(io.BytesIO(data), base, pageimport.kind_of(low), mp)
    before, labels = set(os.listdir(dest)), {}
    for name, data in sorted(uploads, key=lambda u: natural(u[0])):
        base = os.path.basename(name or "")
        low = base.lower()
        kind = archive_kind(base, data, decode)
        if kind == "zip":
            n = extract_zip(io.BytesIO(data), dest, n, max_pages, base, sizes, mp, entry_cap(decode), first)
        elif kind == "rar":
            n = extract_rar(data, dest, n, max_pages, base, sizes, mp, os.path.dirname(os.path.abspath(dest)), decode, log,
                            checked, first)
        elif kind == "7z":
            n = extract_7z(data, dest, n, max_pages, base, sizes, mp, os.path.dirname(os.path.abspath(dest)), decode, log,
                           checked, first)
        elif kind == "epub":
            n = extract_epub(io.BytesIO(data), dest, n, max_pages, base, sizes, mp, entry_cap(decode),
                             (decode or {}).get("stop"), first)
        elif low.endswith(".pdf"):
            n = extract_pdf(data, dest, n, max_pages, base, log, sizes, mp, decode, first)
        elif pageimport.kind_of(low):
            n = extract_master(data, dest, n, max_pages, base, pageimport.kind_of(low), log, sizes, mp, decode, first)
        elif low.endswith(PAGE_EXT):
            if first and not first.take(n, 1):
                continue
            n += 1
            path = os.path.join(dest, f"{n:03d}{os.path.splitext(low)[1]}")
            with open(path, "wb") as f:
                f.write(data)
            labels[path] = base
    # the pictures of this call that cannot stay as they are (loose ones and the pages of a zip; decoded pages pass as
    # they are)
    new = sorted((os.path.join(dest, f) for f in set(os.listdir(dest)) - before if f.lower().endswith(PAGE_EXT)),
                 key=natural)
    settle(new, labels, mp, decode, log)
    return n


def _pictures(d):
    return sorted((os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith(PAGE_EXT)), key=natural)


def _settle_new(dest, before, labels, mp, decode, log):
    """settle() for the pictures a link just put into dest (the names not in before); on a refusal they are removed
    again, so the project is as it was."""
    new = sorted((os.path.join(dest, f) for f in set(os.listdir(dest)) - before if f.lower().endswith(PAGE_EXT)),
                 key=natural)
    try:
        settle(new, labels, mp, decode, log)
    except BaseException:
        for p in new:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
        raise


def download(url, dest, tmp, n, max_pages=300, log=print, sizes=None, mp=None, decode=None):
    """Pages of one link -> dest/NNN.ext after the n pages already there. tmp = a scratch folder (emptied and removed).
    The link must be a file (a picture or one of UPLOAD_EXT): a web page is refused (NOT_A_FILE), never read. A link
    that gives more pages than max_pages (with the n already there) is refused, never cut; so is a link to this computer
    or a private network (check_link), before it is read, and so is every request it makes on its own (a redirect):
    through _connect_checked. PDF pages, master files (TIFF, PSD / PSB) and pictures that cannot stay as they are go
    through the decode child (pageimport; decode = its limits, see _decode)."""
    check_link(url)
    low = urllib.parse.urlparse(url).path.lower()
    # a linked file is read only up to the size its kind may have: one page for a picture, all pages for an archive
    page_bytes, total_bytes = sizes or size_limits()
    mp = page_megapixels() if mp is None else mp
    stop = (decode or {}).get("stop")
    if low.endswith(NOT_READ_EXT):
        raise not_a_picture(_link_name(url, "the picture"))
    if low.endswith(PAGE_EXT):
        name = _link_name(url, "the picture")
        data, _ = _fetch_link(url, page_bytes, page_too_big(name, page_bytes), stop)
        check_picture(io.BytesIO(data), name, mp)
        if n + 1 > max_pages:
            raise too_many(n + 1, max_pages)
        before = set(os.listdir(dest))
        path = os.path.join(dest, f"{n + 1:03d}{os.path.splitext(low)[1]}")
        with open(path, "wb") as f:
            f.write(data)
        _settle_new(dest, before, {path: name}, mp, decode, log)
        return n + 1
    if low.endswith(ZIP_EXT + RAR_EXT + SEVEN_EXT + EPUB_EXT):
        name = _link_name(url, "the archive")
        data, _ = _fetch_link(url, total_bytes, f"{name} is too big: its pages unpack to more than {total_bytes / MB:g} MB",
                              stop)
        before = set(os.listdir(dest))
        kind = archive_kind(name, data, decode)
        if kind == "zip":
            n = extract_zip(io.BytesIO(data), dest, n, max_pages, name, sizes, mp, entry_cap(decode))
        elif kind == "rar":
            n = extract_rar(data, dest, n, max_pages, name, sizes, mp, os.path.dirname(os.path.abspath(dest)), decode, log)
        elif kind == "7z":
            n = extract_7z(data, dest, n, max_pages, name, sizes, mp, os.path.dirname(os.path.abspath(dest)), decode, log)
        else:
            n = extract_epub(io.BytesIO(data), dest, n, max_pages, name, sizes, mp, entry_cap(decode),
                             (decode or {}).get("stop"))
        _settle_new(dest, before, None, mp, decode, log)
        return n
    if low.endswith(".pdf"):
        name = _link_name(url, "the PDF")
        data, _ = _fetch_link(url, total_bytes, f"{name} is too big: its pages unpack to more than {total_bytes / MB:g} MB",
                              stop)
        return extract_pdf(data, dest, n, max_pages, name, log, sizes, mp, decode)
    if pageimport.kind_of(low):
        name = _link_name(url, "the file")
        data, _ = _fetch_link(url, total_bytes, pageimport.too_big(name, total_bytes), stop)
        return extract_master(data, dest, n, max_pages, name, pageimport.kind_of(low), log, sizes, mp, decode)
    # nothing above took it: it is not a file, so it is a web page — and this app does not read a reader site's pages
    raise ValueError(NOT_A_FILE)
