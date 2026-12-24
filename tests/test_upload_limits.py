# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/download.py: the size limits of archive pages. A zip / cbz packs up to about 1000 : 1, so a page over the page
limit and an archive whose pages unpack to more than the total limit are refused from the zip's own directory, before a
byte is written or read into memory; the copy itself never passes the size the directory gives. Made-up data only; no
network, no GPU."""
import io
import os
import shutil
import struct
import sys
import tracemalloc
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from PIL import Image  # noqa: E402

from transapp import config as appcfg  # noqa: E402
from transapp import download  # noqa: E402

check = Checker()
MB = 1024 * 1024
T = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "upload_limits")
shutil.rmtree(T, ignore_errors=True)
os.makedirs(T)


def png(w=4, h=4):
    b = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(b, "PNG")
    return b.getvalue()


def zip_of(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return b.getvalue()


def fresh(name):
    d = os.path.join(T, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


def refused(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return ""


TINY = png()
BOMB = zip_of({"001.png": TINY + b"\0" * (64 * MB)})   # a real picture's start, then 64 MiB of zeros: about 65 KB packed
check(len(BOMB) < 100_000, f"the made-up archive is small ({len(BOMB)} bytes for a 64 MiB page)")

# ---- the limits come from the config; the defaults are the documented ones
check(download.size_limits({}) == (50 * MB, 2000 * MB) and download.size_limits(appcfg.DEFAULTS) == (50 * MB, 2000 * MB),
      "limits.max_page_mb 50 and limits.max_unpacked_mb 2000 by default")
check(download.size_limits({"limits": {"max_page_mb": 10, "max_unpacked_mb": 300}}) == (10 * MB, 300 * MB), "the config's limits are used")

# ---- a page over the page limit: refused by every entry point before a byte is written or unpacked
SIZES = (10 * MB, 300 * MB)
want = "bomb.cbz/001.png is too big: a page may have at most 10 MB"
d = fresh("extract")
msg = refused(lambda: download.extract_zip(io.BytesIO(BOMB), d, 0, 300, "bomb.cbz", SIZES))
check(msg == want and os.listdir(d) == [], f"extract_zip refuses the 1000 : 1 page, nothing written ({msg})")
d = fresh("save")
msg = refused(lambda: download.save_uploads([("bomb.cbz", BOMB)], d, 0, 300, sizes=SIZES))
check(msg == want and os.listdir(d) == [], "save_uploads (the hosted job's and the local app's way in) refuses it, nothing written")
tracemalloc.start()
msg = refused(lambda: download.check_uploads([("bomb.cbz", BOMB)], 300, T, SIZES))
peak = tracemalloc.get_traced_memory()[1]
tracemalloc.stop()
check(msg == want and peak < 8 * MB, f"check_uploads refuses it without unpacking the page into memory (peak {peak // 1024} KB)")
d = fresh("default")
msg = refused(lambda: download.save_uploads([("bomb.cbz", BOMB)], d, 0, 300))
check(msg == "bomb.cbz/001.png is too big: a page may have at most 50 MB" and os.listdir(d) == [], "without a config the default limit holds")

# ---- many pages under the page limit that add up to too much
MANY = zip_of({f"{i:03d}.png": TINY + b"\0" * (4 * MB) for i in range(6)})   # 6 pages of 4 MiB: 24 MiB unpacked
d = fresh("total")
msg = refused(lambda: download.extract_zip(io.BytesIO(MANY), d, 0, 300, "many.zip", (10 * MB, 20 * MB)))
check(msg == "many.zip is too big: its pages unpack to more than 20 MB" and os.listdir(d) == [],
      f"pages that unpack to more than the total limit: refused, nothing written ({msg})")
msg = refused(lambda: download.check_uploads([("many.zip", MANY)], 300, T, (10 * MB, 20 * MB)))
check(msg == "many.zip is too big: its pages unpack to more than 20 MB", "check_uploads says the same")
d = fresh("fits")
n = download.extract_zip(io.BytesIO(MANY), d, 0, 300, "many.zip", (10 * MB, 30 * MB))
check(n == 6 and sorted(os.listdir(d)) == [f"{i:03d}.png" for i in range(1, 7)]
      and all(os.path.getsize(os.path.join(d, f)) == len(TINY) + 4 * MB for f in os.listdir(d)), "the same archive within the limits unpacks whole")
check(download.check_uploads([("many.zip", MANY)], 300, T, (10 * MB, 30 * MB)) == 6, "and check_uploads counts its 6 pages")

# ---- a loose picture over the page limit: refused like the same page in a zip (it was taken: the real-comic test)
BIG = TINY + b"\0" * (11 * MB)   # opens as a picture; 11 MiB
msg = refused(lambda: download.check_uploads([("a.png", TINY), ("big.png", BIG)], 300, T, SIZES))
check(msg == "big.png is too big: a page may have at most 10 MB", f"check_uploads refuses a loose page over the page limit ({msg})")
check(refused(lambda: download.check_uploads([("big.zip", zip_of({"big.png": BIG}))], 300, T, SIZES))
      == "big.zip/big.png is too big: a page may have at most 10 MB", "the same page in a zip: the same sentence, with the zip's name")
d = fresh("loose")
msg = refused(lambda: download.save_uploads([("a.png", TINY), ("big.png", BIG)], d, 0, 300, sizes=SIZES))
check(msg == "big.png is too big: a page may have at most 10 MB" and os.listdir(d) == [],
      f"save_uploads refuses it before any page is written ({msg}; {os.listdir(d)})")
check(download.check_uploads([("big.png", BIG)], 300, T, (12 * MB, 300 * MB)) == 1
      and download.save_uploads([("big.png", BIG)], d, 0, 300, sizes=(12 * MB, 300 * MB)) == 1,
      "under a bigger page limit the same loose picture is taken")

# ---- a picture huge in pixels and tiny in bytes: the byte limit alone lets it in, so the pixel limit refuses it
# (a 30,000 x 30,000 1-bit page is about 107 KB, and the reading stage would ask the GPU for hundreds of GiB)
def mp_png(w, h):
    b = io.BytesIO()
    Image.new("1", (w, h)).save(b, "PNG")
    return b.getvalue()


HUGE = mp_png(30000, 30000)
check(len(HUGE) < 200_000, f"the made-up huge page is tiny in bytes ({len(HUGE) // 1024} KB for 900 megapixels)")
want_mp = "huge.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)"
d = fresh("mp_loose")
msg = refused(lambda: download.save_uploads([("a.png", TINY), ("huge.png", HUGE)], d, 0, 300))
check(msg == want_mp and os.listdir(d) == [], f"save_uploads refuses a page over the pixel limit, nothing written ({msg})")
msg = refused(lambda: download.check_uploads([("huge.png", HUGE)], 300, T, SIZES))
check(msg == want_mp, f"check_uploads (the hosted job's way in) refuses it too ({msg})")
d = fresh("mp_zip")
msg = refused(lambda: download.extract_zip(io.BytesIO(zip_of({"huge.png": HUGE})), d, 0, 300, "strip.cbz", SIZES))
check(msg == "strip.cbz/huge.png has too many pixels: a page may have at most 64 megapixels (cut a long strip into parts)"
      and os.listdir(d) == [], f"a page of a zip over the pixel limit: refused, nothing written ({msg})")
# 64 megapixels exactly is a page (8,000 x 8,000), and so is the long strip of 800 x 80,000
MX = mp_png(8000, 8000)
check(len(MX) < 200_000, f"the made-up 64 MP page is tiny too ({len(MX) // 1024} KB)")
check(download.check_picture(io.BytesIO(MX), "ok.png") is None, "a page of exactly 64 megapixels is accepted")
check(download.check_picture(io.BytesIO(mp_png(800, 80000)), "strip.png") is None,
      "a long strip of 800 x 80,000 (64 MP) is accepted")
d = fresh("mp_ok")
check(download.save_uploads([("ok.png", MX)], d, 0, 300) == 1 and os.listdir(d) == ["001.png"],
      "a page within the pixel limit is written")
# a config with a smaller limit is obeyed, on every way in
SMALL = (10 * MB, 300 * MB)
want_small = "ok.png has too many pixels: a page may have at most 10 megapixels (cut a long strip into parts)"
check(download.page_megapixels({"limits": {"max_page_mp": 10}}) == 10, "the config's max_page_mp is read")
d = fresh("mp_small")
msg = refused(lambda: download.save_uploads([("ok.png", MX)], d, 0, 300, sizes=SMALL, mp=10))
check(msg == want_small and os.listdir(d) == [], f"save_uploads obeys a smaller max_page_mp ({msg})")
msg = refused(lambda: download.extract_zip(io.BytesIO(zip_of({"ok.png": MX})), d, 0, 300, "small.cbz", SMALL, 10))
check(msg == "small.cbz/ok.png has too many pixels: a page may have at most 10 megapixels (cut a long strip into parts)"
      and os.listdir(d) == [], f"extract_zip obeys it too ({msg})")
msg = refused(lambda: download.check_uploads([("ok.png", MX)], 300, T, SMALL, 10))
check(msg == want_small, f"check_uploads obeys it too ({msg})")
# the pixel limit and the byte limit are separate: a page over the bytes is still refused with the byte sentence
TOO_MANY_BYTES = TINY + b"\0" * (11 * MB)
msg = refused(lambda: download.save_uploads([("big.png", TOO_MANY_BYTES)], fresh("mp_bytes"), 0, 300, sizes=SIZES))
check(msg == "big.png is too big: a page may have at most 10 MB", f"the byte sentence still names bytes ({msg})")

# ---- only pictures count: a huge member that is no page is neither unpacked nor a reason to refuse
OTHER = zip_of({"001.png": TINY, "notes.txt": b"\0" * (64 * MB)})
d = fresh("other")
check(download.extract_zip(io.BytesIO(OTHER), d, 0, 300, "other.zip", SIZES) == 1 and os.listdir(d) == ["001.png"],
      "a big member that is not a picture is not unpacked")

# ---- a directory that lies about a member's size: the copy stops at the size it names
raw = bytearray(zip_of({"001.png": TINY + b"\0" * (2 * MB)}))
cd = raw.rfind(b"PK\x01\x02")   # the central directory entry: uncompressed size at offset 24
struct.pack_into("<I", raw, cd + 24, len(TINY) + 1000)
d = fresh("lies")
msg = refused(lambda: download.extract_zip(io.BytesIO(bytes(raw)), d, 0, 300, "lies.zip", SIZES))
left = [os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)]
check(msg == "lies.zip is not a zip file" and all(s <= len(TINY) + 1000 for s in left),
      f"a member longer than its directory entry: refused, at most the named size written ({msg}; {left})")


# ---- a linked file is read only up to the size its kind may have (never whole into memory)
class Answer:   # what urlopen gives: a body handed out in pieces, with or without an honest length header
    def __init__(self, size, said=None):
        self.left, self.read_bytes, self.headers = size, 0, {"Content-Type": "image/png"}
        if said is not None:
            self.headers["Content-Length"] = str(said)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        n = self.left if n is None or n < 0 else min(n, self.left)
        self.left -= n
        self.read_bytes += n
        return b"\0" * n


real_open, real_resolve = download._open, download.socket.getaddrinfo
try:
    ans = Answer(3 * MB, said=3 * MB)
    download._open = lambda req, timeout=0: ans
    # the made-up host resolves to a public address (no network: nothing is sent)
    download.socket.getaddrinfo = lambda host, port, *a, **kw: [(2, 1, 6, "", ("8.8.8.8", port))]
    data, ctype = download.fetch("https://files.example.test/a.png", limit=4 * MB)
    check(len(data) == 3 * MB and ctype == "image/png", "a linked file under its limit is read whole")
    ans = Answer(900 * MB, said=900 * MB)
    try:
        download.fetch("https://files.example.test/a.png", limit=4 * MB)
        msg = "read"
    except download._TooBig:
        msg = "refused"
    check(msg == "refused" and ans.read_bytes == 0, f"a linked file whose header names too many bytes: refused unread ({msg}, {ans.read_bytes})")
    ans = Answer(900 * MB)   # no length header (or a lying one): the read itself stops just past the limit
    try:
        download.fetch("https://files.example.test/a.png", limit=4 * MB)
        msg = "read"
    except download._TooBig:
        msg = "refused"
    check(msg == "refused" and ans.read_bytes <= 4 * MB + 1, f"a linked file with no length header: the read stops at the limit ({msg}, {ans.read_bytes} bytes read)")
    ans = Answer(900 * MB)
    d = os.path.join(T, "linked")
    os.makedirs(d, exist_ok=True)
    try:
        download.download("https://files.example.test/big.png", d, os.path.join(T, "linked_tmp"), 0, sizes=(2 * MB, 8 * MB))
        msg = "taken"
    except ValueError as e:
        msg = str(e)
    check(msg == "big.png is too big: a page may have at most 2 MB" and os.listdir(d) == [] and ans.read_bytes <= 2 * MB + 1,
          f"a linked picture over the page limit: refused with the page sentence, nothing stored ({msg})")
    ans = Answer(900 * MB)
    try:
        download.download("https://files.example.test/big.zip", d, os.path.join(T, "linked_tmp"), 0, sizes=(2 * MB, 8 * MB))
        msg = "taken"
    except ValueError as e:
        msg = str(e)
    check(msg == "big.zip is too big: its pages unpack to more than 8 MB" and ans.read_bytes <= 8 * MB + 1,
          f"a linked archive over the project limit: refused, the read stopped at the limit ({msg})")
finally:
    download._open, download.socket.getaddrinfo = real_open, real_resolve

shutil.rmtree(T, ignore_errors=True)
check.done()
