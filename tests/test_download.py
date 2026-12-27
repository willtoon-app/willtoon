# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/download.py: pages from uploads and links, refused with short fixed sentences: more pages
than max_pages is refused with both numbers (zip, PDF, a link), never cut; a broken zip / PDF / picture is named; a dead link
says its HTTP code; no tool output and no path of the server in any message. A local HTTP server plays the links.
Made-up pictures only. Usage: <python> tests/test_download.py"""
import http.server
import io
import os
import shutil
import sys
import threading
import time
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, free_port, tmp_root, zip_of  # noqa: E402
from transapp import download, pageimport  # noqa: E402

check = Check()
root = tmp_root("download_")


def png(w=40, h=60):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "PNG")
    return buf.getvalue()


def pdf(pages):
    buf = io.BytesIO()
    ims = [Image.new("RGB", (60, 90), "white") for _ in range(pages)]
    ims[0].save(buf, "PDF", save_all=True, append_images=ims[1:])
    return buf.getvalue()


def refused(fn, want, label):
    try:
        fn()
    except ValueError as e:
        check(str(e) == want, f"{label}: {e}")
        return
    check(False, f"{label}: not refused")


def fresh(name):
    d = os.path.join(root, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    return d


P = png()
# ---- zip / cbz
d = fresh("zip_ok")
check(download.extract_zip(io.BytesIO(zip_of({"b/002.png": P, "b/001.png": P, "__MACOSX/x.png": P, ".hidden.png": P})), d, 0, 5) == 2
      and sorted(os.listdir(d)) == ["001.png", "002.png"], "a zip: its pictures in name order (dot files, __MACOSX skipped)")
refused(lambda: download.extract_zip(io.BytesIO(zip_of({f"{i}.png": P for i in range(4)})), fresh("zip_many"), 0, 3, "many.zip"),
        "4 pages is more than 3; split the project", "a zip over max_pages is refused, not cut")
check(os.listdir(os.path.join(root, "zip_many")) == [], "nothing written for a refused zip")
refused(lambda: download.extract_zip(io.BytesIO(zip_of({"1.png": P, "2.png": P})), fresh("zip_after"), 2, 3, "more.zip"),
        "4 pages is more than 3; split the project", "the pages already there count")
refused(lambda: download.extract_zip(io.BytesIO(b"not a zip at all"), fresh("zip_bad"), 0, 3, "notazip.zip"),
        "notazip.zip is not a zip file", "not a zip: named")

# ---- PDF (poppler-utils)
if shutil.which("pdfinfo") and shutil.which("pdftoppm"):
    d = fresh("pdf_ok")
    check(download.extract_pdf(pdf(2), d, 0, 5, "two.pdf") == 2 and sorted(os.listdir(d)) == ["001.png", "002.png"], "a PDF of 2 pages")
    refused(lambda: download.extract_pdf(pdf(3), fresh("pdf_many"), 0, 2, "three.pdf"),
            "3 pages is more than 2; split the project", "a PDF over max_pages is refused, not cut")
    refused(lambda: download.extract_pdf(b"%PDF-1.4 garbage", fresh("pdf_bad"), 0, 5, "notapdf.pdf"),
            "notapdf.pdf is not a readable PDF", "a broken PDF: named, no tool output")
    check(download.pdf_page_count(pdf(3), os.path.join(root, "tmp"), "x.pdf") == 3, "pdf_page_count")
    check(not [f for f in os.listdir(os.path.join(root, "tmp"))], "pdf_page_count leaves no temporary file")
else:
    check(True, "poppler-utils not installed: PDF checks skipped")

# ---- check_uploads: before a project is made
tmp = os.path.join(root, "tmp")
check(download.check_uploads([("a.png", P), ("b.zip", zip_of({"1.png": P, "2.png": P})), ("notes.txt", b"x")], 3, tmp) == 3,
      "check_uploads counts loose pictures + zip pictures (other files ignored)")
refused(lambda: download.check_uploads([(f"{i}.png", P) for i in range(4)], 3, tmp), "4 pages is more than 3; split the project",
        "loose pictures over max_pages")
refused(lambda: download.check_uploads([("a.png", P), ("z.cbz", zip_of({f"{i}.png": P for i in range(3)}))], 3, tmp),
        "4 pages is more than 3; split the project", "loose + zip together over max_pages")
refused(lambda: download.check_uploads([("empty.jpg", b"")], 3, tmp), "empty.jpg is not a picture file", "an empty picture")
refused(lambda: download.check_uploads([("text.jpg", b"hello")], 3, tmp), "text.jpg is not a picture file", "a text file named .jpg")
refused(lambda: download.check_uploads([("p.zip", zip_of({"001.png": P, "002.png": b"nope"}))], 3, tmp),
        "p.zip/002.png is not a picture file", "a broken picture inside a zip: zip/name")
refused(lambda: download.check_uploads([("x.zip", b"PK nothing")], 3, tmp), "x.zip is not a zip file", "a broken zip")
if shutil.which("pdfinfo"):
    refused(lambda: download.check_uploads([("a.pdf", pdf(2)), ("b.png", P), ("c.png", P)], 3, tmp),
            "4 pages is more than 3; split the project", "PDF pages count too")
check(download.check_uploads([("weird.webp.txt", b"x")], 3, tmp) == 0, "no page files: 0 (the project says 'no page pictures')")

# ---- save_uploads (jobs.create): a zip over the limit is refused, loose pictures are written (the run counts them)
refused(lambda: download.save_uploads([("m.zip", zip_of({f"{i}.png": P for i in range(4)}))], fresh("save_zip"), 0, 3),
        "4 pages is more than 3; split the project", "save_uploads: a zip over max_pages")
check(download.save_uploads([(f"{i}.png", P) for i in range(4)], fresh("save_loose"), 0, 3) == 4, "save_uploads: loose pictures written")


# ---- links (a local HTTP server)
class Handler(http.server.BaseHTTPRequestHandler):
    FILES = {"/ok.png": P, "/broken.png": b"<html>not a picture</html>", "/many.zip": zip_of({f"{i}.png": P for i in range(4)}),
             "/two.zip": zip_of({"1.png": P, "2.png": P})}

    def do_GET(self):
        if self.path.startswith("/go/"):   # a redirect to the made-up host after /go/
            self.send_response(302)
            self.send_header("Location", "http://" + self.path[4:])
            self.end_headers()
            return
        body = self.FILES.get(self.path)
        if body is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


port = free_port()
srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{port}"
quiet = lambda *a: None   # noqa: E731
# made-up host names, resolved by a stand-in resolver (no network); the test's own server on 127.0.0.1 stands in for the
# internet, so that one address passes the public-address check
FAKE_DNS = {"pages.example": ["127.0.0.1"], "inside.example": ["10.0.0.5"], "router.example": ["192.168.1.1"],
            "loop6.example": ["::1"], "meta.example": ["169.254.169.254"], "meta6.example": ["fd00:ec2::254"],
            "mapped.example": ["::ffff:127.0.0.1"], "group.example": ["224.0.0.1"], "zero.example": ["0.0.0.0"],
            "mixed.example": ["127.0.0.1", "10.1.2.3"], "linklocal6.example": ["fe80::1"], "carrier.example": ["100.100.100.200"]}


def fake_getaddrinfo(host, port, *a, **kw):
    if host.replace(".", "").isdigit():   # an address as the host: itself
        return [(2, 1, 6, "", (host, port))]
    if host not in FAKE_DNS:
        raise OSError("unknown host")
    return [(2, 1, 6, "", (ip, port)) for ip in FAKE_DNS[host]]


real_public, real_resolve = download._public, download.socket.getaddrinfo
download.socket.getaddrinfo = fake_getaddrinfo
download._public = lambda ip: ip == "127.0.0.1" or real_public(ip)
try:
    for host in ("inside.example", "router.example", "loop6.example", "meta.example", "meta6.example", "mapped.example",
                 "group.example", "zero.example", "mixed.example", "linklocal6.example", "carrier.example", "metadata.google.internal"):
        refused(lambda: download.download(f"http://{host}/x.png", fresh("link_" + host.split(".")[0]), os.path.join(root, "dlx"), 0, 3, log=quiet),
                "the link points to this computer or a private network", f"a link to {host} ({FAKE_DNS.get(host)}) is refused")
    for url in ("file:///etc/hostname", "ftp://pages.example/x.zip", "gopher://pages.example/x"):
        refused(lambda: download.download(url, fresh("link_scheme"), os.path.join(root, "dlx"), 0, 3, log=quiet),
                "only http and https links can be read", f"{url.split(':')[0]}: only http and https")
    check(real_public("8.8.8.8") and real_public("2001:4860:4860::8888") and not real_public("127.0.0.2")
          and not real_public("::") and not real_public("ff02::1") and not real_public("172.16.0.1"),
          "public-address check: public v4 / v6 pass; loopback, unspecified, multicast, private do not")
    d = fresh("link_redirect_ok")
    check(download.download(f"{base}/go/pages.example:{port}/ok.png", d, os.path.join(root, "dlr"), 0, 3, log=quiet) == 1,
          "a redirect to an allowed host is followed")
    refused(lambda: download.download(f"{base}/go/inside.example:{port}/ok.png", fresh("link_redirect"), os.path.join(root, "dlr"), 0, 3, log=quiet),
            "the link points to this computer or a private network", "a redirect to a private address is refused")
    refused(lambda: download.download(f"{base}/go/meta.example/latest/meta-data/x.png", fresh("link_redirect_meta"), os.path.join(root, "dlr"), 0, 3, log=quiet),
            "the link points to this computer or a private network", "a redirect to a cloud metadata address is refused")
    d = fresh("link_name_ok")
    check(download.download(f"http://pages.example:{port}/ok.png", d, os.path.join(root, "dln"), 0, 3, log=quiet) == 1,
          "a made-up host that resolves to an allowed address is read")
    d = fresh("link_ok")
    check(download.download(base + "/ok.png", d, os.path.join(root, "dl1"), 0, 3, log=quiet) == 1 and os.listdir(d) == ["001.png"],
          "a direct picture link")
    check(download.download(base + "/two.zip", d, os.path.join(root, "dl2"), 1, 3, log=quiet) == 3, "a zip link after one page")
    refused(lambda: download.download(base + "/nothing-here.zip", fresh("link_404"), os.path.join(root, "dl3"), 0, 3, log=quiet),
            "the link answered with an error (404)", "a dead link: its HTTP code, no exception text")
    refused(lambda: download.download(f"http://127.0.0.1:{free_port()}/x.zip", fresh("link_down"), os.path.join(root, "dl4"), 0, 3, log=quiet),
            "the link cannot be reached", "nothing listening: cannot be reached")
    refused(lambda: download.download(base + "/broken.png", fresh("link_bad"), os.path.join(root, "dl5"), 0, 3, log=quiet),
            "broken.png is not a picture file", "a picture link that is no picture")
    refused(lambda: download.download(base + "/many.zip", fresh("link_many"), os.path.join(root, "dl6"), 0, 3, log=quiet),
            "4 pages is more than 3; split the project", "a zip link over max_pages")
    refused(lambda: download.download(base + "/ok.png", fresh("link_full"), os.path.join(root, "dl7"), 3, 3, log=quiet),
            "4 pages is more than 3; split the project", "a picture link when the project is full")

    # ---- a link to a WEB PAGE is refused, and nothing is started to read it (no reader-page import)
    # The server answers /page.html with an HTML page (the handler has no such file: 404, but the name is not a file
    # kind, so the refusal is decided from the address alone — before any request is made).
    for url in (f"{base}/page.html", f"{base}/project/", f"{base}/gallery?id=7", f"http://pages.example:{port}/ch1"):
        refused(lambda url=url: download.download(url, fresh("link_web"), os.path.join(root, "dlw"), 0, 3, log=quiet),
                download.NOT_A_FILE, f"a web page link is refused ({url.rsplit('/', 1)[-1]})")
    # and no process is started for such a link: a stand-in subprocess records any call
    real_run = download.subprocess.run
    started = []
    download.subprocess.run = lambda cmd, *a, **k: (started.append(cmd), subprocess.CompletedProcess(cmd, 0, "", ""))[1]
    try:
        for url in (f"{base}/page.html", f"http://pages.example:{port}/ch1"):
            try:
                download.download(url, fresh("link_web2"), os.path.join(root, "dlw2"), 0, 3, log=quiet)
            except ValueError:
                pass
    finally:
        download.subprocess.run = real_run
    check(not started, f"a web page link starts no process at all: {started}")
    # the source has no way to start the removed readers: no gallery-dl, no fetch.js, no browser for a link
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "transapp", "download.py"),
               encoding="utf-8").read()
    for gone in ("gallery-dl", "gallery_dl", "fetch.js", "FETCH_JS", "LinkProxy", "_read_with", "playwright", "chromium"):
        check(gone not in src, f"transapp/download.py holds no {gone} (the reader route is gone)")
finally:
    srv.shutdown()
    download._public, download.socket.getaddrinfo = real_public, real_resolve

# check_link_text (no lookup) folds the host as the resolver does (Python's IDNA 2003 codec, which socket.getaddrinfo
# applies to a text host): the characters IDNA maps to nothing (RFC 3454 B.1) do not hide a private address
SHY, ZWSP, ZWNJ, ZWJ, WJ, BOM, VS16, CGJ = "­", "​", "‌", "‍", "⁠", "﻿", "️", "͏"
hidden = [f"1{SHY}27.0.0.1", f"1{ZWSP}27.0.0.1", f"12{ZWNJ}7.0.0.1", f"127{ZWJ}.0.0.1", f"1{WJ}27.0.0.1", f"1{BOM}27.0.0.1",
          f"127.0.0.1{VS16}", f"1{CGJ}27.0.0.1", f"169.254.169{SHY}.254", f"10.0{ZWJ}.0.5", f"local{SHY}host",
          f"loc{ZWSP}alhost", f"meta{SHY}data.google.internal", f"x.local{BOM}host"]
for h in hidden:
    refused(lambda: download.check_link_text(f"http://{h}/x"), download.PRIVATE,
            f"no lookup: {ascii(h)} (the resolver reads {h.encode('idna').decode('ascii')!r}) is refused")
for h in (f"a.{SHY}.b", "x" * 64 + ".example"):   # a label empty after folding, a label too long: the codec refuses them
    refused(lambda: download.check_link_text(f"http://{h}/x"), "the link cannot be reached",
            f"no lookup: {ascii(h)[:20]}… cannot be encoded for the resolver, so cannot be reached")
for url in ("https://example.com/x", "http://8.8.8.8/x", "https://[2001:4860:4860::8888]/x", "https://bücher.example/x",
            "https://네이버.example/x", f"https://exa{SHY}mple.com/x", "https://EXAMPLE.com./x"):
    try:
        download.check_link_text(url)
        check(True, f"no lookup: {ascii(url)} may be tried (a name or a public address)")
    except ValueError as e:
        check(False, f"no lookup: {ascii(url)} may be tried ({e})")

# ---- ⏹ while a linked file is fetched: the fetch ends, nothing of it is kept
asked = []


class Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        """a zip of 6 MB that comes slowly: about 12 s in all"""
        asked.append(time.time())
        self.send_response(200)
        self.send_header("Content-Length", str(6 << 20))
        self.end_headers()
        try:
            for _ in range(96):
                self.wfile.write(b"x" * 65536)
                time.sleep(0.125)
        except OSError:   # its reader is gone
            pass

    def log_message(self, *a):
        pass


slow = http.server.ThreadingHTTPServer(("127.0.0.1", free_port()), Slow)
threading.Thread(target=slow.serve_forever, daemon=True).start()
was_public, download._public = download._public, lambda ip: ip == "127.0.0.1"
d = fresh("stop_fetch")
try:
    download.download(f"http://127.0.0.1:{slow.server_port}/big.zip", d, os.path.join(root, "stop_tmp"), 0, 5, log=lambda *a: None,
                      decode={"stop": lambda: bool(asked) and time.time() > asked[0] + 1})
    how = "read to its end"
except pageimport.Stopped:
    how = "stopped"
except ValueError as e:
    how = f"{e}"
finally:
    download._public = was_public
    slow.shutdown()
took = time.time() - asked[0] if asked else -1
check(how == "stopped" and 0 < took < 4 and os.listdir(d) == [], f"Stop while a linked file is fetched: ended at once, nothing kept ({how}, {took:.1f} s)")

check.done()
