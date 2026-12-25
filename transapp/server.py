# SPDX-License-Identifier: AGPL-3.0-only
"""The HTTP service (CONTRACT §5): JSON API, Server-Sent Events, optional bearer token, the page (`web/`) when it exists.
The project routes, ★ favorites, ✋ orders, settings and the translator model's routes."""
import asyncio
import base64
import concurrent.futures
import contextvars
import logging
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.parse

from aiohttp import web, web_fileresponse
from aiohttp.http_exceptions import HttpProcessingError

from . import __version__, config, draw, history, langs, leftover, pageimport, picture_gate, projfile, psdout, saved_pages, store
from . import marks as marks_mod, presence as presence_mod   # ☑ marked lines; is the person's agent connected
from . import download as page_files   # (make_app has its own "download" route handler)
from . import letter_write, page_crop   # 🤖 lines lettered by the person's AI agent; parts of a page
from . import script as script_mod
from . import who as who_mod   # 🤖 / ✍ who translates each page
from .gpu import Gate
from .jobs import (PAGE_EXT, Busy, Jobs, LangAsked, NotReady, PageRefused, PageWaiting, TooMany, TooSlow, _plain_error as jobs_plain, _slug,
                   _srcname, pair)
from .llm import Llm
from .worker import fonts as lettering_fonts

NO_CACHE = {"Cache-Control": "no-cache"}
DOWNLOAD_PIECE = 1024 * 1024   # bytes of the .cbz sent at a time
# .cbz builds at once, each in a thread of the downloads' own pool: a build that waits its turn at the picture gate holds
# one of these, never a thread of the shared pool every other route runs its file work in; more downloads wait in this
# pool's line, holding no thread at all
DOWNLOAD_THREADS = 4
# uploads checked and saved at once (check_uploads, then the project's create), each in a thread of the imports' own pool,
# never the shared one: a decode (pageimport: one at a time in this process) may take up to limits.import_seconds, and an
# upload waiting for it must not hold up the other routes. An upload waits for the decode's turn at most
# picture_gate.WAIT seconds (in this pool's line, then at the lock), then 503 busy; one whose client goes away stops
IMPORT_THREADS = 4
WATCH_SECONDS = 0.5   # how often a download whose archive is still being made looks whether its client is still there
KEEPALIVE_SECONDS = 20
WEB_DIR = os.path.join(config.REPO, "web")
# the page's fonts (web/uifonts/) as font/woff2: aiohttp's file responses use its own type table (CONTENT_TYPES, built from
# Python's, which lacks woff2 on some systems: then "application/octet-stream"); older aiohttp used Python's table itself
getattr(web_fileresponse, "CONTENT_TYPES", mimetypes).add_type("font/woff2", ".woff2")
# a page's original as it came (…/file/src/001.webp): Python 3.12's table knows neither, and an agent's picture
# (MCP get_page_picture) says the type this answer has
for _ext in ("webp", "avif"):
    getattr(web_fileresponse, "CONTENT_TYPES", mimetypes).add_type("image/" + _ext, "." + _ext)


# ---------------------------------------------------------------- events
class Hub:
    """In-process event hub: notify(event, data) may be called from any thread; every SSE client has its own small queue.
    A client whose queue is full (slow or gone) is dropped; the queue thread never waits for a client."""

    def __init__(self, size=200):
        self.size = size
        self.loop = None
        self.subs = {}
        self.lock = threading.Lock()

    def subscribe(self):
        sub = {"q": asyncio.Queue(self.size), "dropped": False}
        with self.lock:
            self.subs[id(sub)] = sub
        return sub

    def unsubscribe(self, sub):
        with self.lock:
            self.subs.pop(id(sub), None)

    def _put(self, event, data):
        with self.lock:
            subs = list(self.subs.values())
        for sub in subs:
            if sub["dropped"]:
                continue
            try:
                sub["q"].put_nowait((event, data))
            except asyncio.QueueFull:
                sub["dropped"] = True

    def close(self):
        """The server ends: every open stream ends at once (called on the server's own loop)."""
        with self.lock:
            subs = list(self.subs.values())
        for sub in subs:
            sub["dropped"] = True
            try:
                sub["q"].put_nowait(("", {}))   # (wakes a stream that waits for its next event)
            except asyncio.QueueFull:
                pass

    def notify(self, event, data):
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._put, event, data)
        except RuntimeError:
            pass


# ---------------------------------------------------------------- the app
def request_user(request):
    """The user a request belongs to. One user ("local") until accounts exist."""
    return "local"


log = logging.getLogger("transapp")    # the server's own log (a file error's full text, path and all, goes here)


def _plain(e):
    """An error's text for the answer the page gets: a file error gives its reason only ("File exists", "No such file or
    directory"), never the server's own path (its filename, and the folder names before it: str(OSError) carries both).
    Any other exception keeps its text. The full error goes to the server's log either way."""
    if isinstance(e, OSError) and (e.filename is not None or e.strerror is not None):
        # a system file error: its reason only, never its filename (nor the folder names str(OSError) also carries)
        return (e.strerror or (os.strerror(e.errno) if e.errno else None) or "file error")
    if isinstance(e, RuntimeError):
        # a worker's own words (a graphics-card out-of-memory message, a file error, a traceback tail): the same plain
        # form the stored project error takes, so an answer never carries the CUDA text or a folder of this computer
        return jobs_plain(e)
    return str(e)   # a message an app module wrote itself ("no project …"), which holds no path


def _err(e, status=400):
    if isinstance(e, OSError):
        # the whole error, its path included (repr(OSError) leaves the filename out, so it is given on its own)
        log.warning("%s answered to the page as an error: %s (path: %s)", type(e).__name__, e.strerror or e, e.filename)
        log.debug("the file error in full", exc_info=e)
    return web.json_response({"error": _plain(e)}, status=status)


def _status_of(e):
    return 404 if isinstance(e, FileNotFoundError) else 400


def _who(request):
    """The who-label of a writing request (the page history): header X-Willtoon-Who "agent" (the agent bridge sends it)
    -> "agent", else "user"."""
    return history.who_from(request.headers.get(history.WHO_HEADER))


DOWNLOAD_PATH = re.compile(r"^/api/projects/([^/]+)/download$")
# The kinds of file GET …/download builds, in the order GET /api/info lists them (`exports`; the page's Export box shows a
# group only for a listed kind). download_kind reads its ?what= values from here, so a kind the route starts to serve is
# listed by the same edit. "psd_text" (the same PSD with editable text, ?what=psd&text=1) is its own entry but no ?what=
# of its own: download_kind accepts text=1 only while it is listed. "pages" (pages as pictures) is the .cbz's very
# archive under a .zip name and type (jobs.write_cbz ext), so the hidden-page rule and the flattened drawings are its own;
# "jpg" is the same archive with every page as a JPG (write_cbz jpg).
DOWNLOAD_KINDS = ("cbz", "pages", "jpg", "pdf", "script", "clean", "psd", "psd_text")

# ?what=psd&text=1: the layered file with its EDITABLE TEXT LAYERS (one per horizontal balloon). It is part of the
# ticket's target, so a ticket minted for the text-layer file opens only that one and a ticket minted without it opens
# only the picture-only file.
TEXT_LAYERS = "1"


def download_kind(query):
    """-> (what, format) of the file `GET …/download` serves for this query: the route's own reading, and the only one.
    `what` left out or empty is the .cbz; the script takes a `format` of SCRIPT_FORMATS exactly as written (no
    lower-casing: "CSV" is no format of the route's); the .cbz and the cleaned pages read no format, so theirs is "".
    The layered PSDs read no format either, only an optional `page` (a page name: letters, digits, `_ . -`, at most
    80; anything else is the route's 400). A what / format / page the route does not serve raises ValueError with the
    route's 400 sentence. The route, the ticket's minting (`POST …/download-ticket`) and the ticket's check
    (`_auth_middleware`) all read the query through this, so a ticket is minted for, and used up by, only a download the
    route serves."""
    what = query.get("what") or "cbz"
    if what == projfile.KIND:   # (listed and served only where the switch is on: the route's own look at projfile.on)
        return what, ""
    whats = [k for k in DOWNLOAD_KINDS if k != "psd_text"]   # (psd_text is ?what=psd&text=1, no ?what= of its own)
    if what not in whats:
        raise ValueError(f"what: {', '.join(whats[:-1])} or {whats[-1]}")
    if what == "script":
        fmt = query.get("format") or ""
        if fmt not in script_mod.SCRIPT_FORMATS:
            raise ValueError(f"format: {' or '.join(script_mod.SCRIPT_FORMATS)}")
        return what, fmt
    if what == "psd":
        page = (query.get("page") or "").strip()
        if page and not re.fullmatch(r"[0-9A-Za-z_.-]{1,80}", page):
            raise ValueError("page: a page name")
        text = (query.get("text") or "").strip()
        if text and text != TEXT_LAYERS:
            # one accepted value, so a typo asks for a file the route does not serve rather than quietly returning the
            # picture-only one
            raise ValueError(f"text: {TEXT_LAYERS}")
        if text and "psd_text" not in DOWNLOAD_KINDS:
            raise ValueError("text: this server writes no editable text layers")
    return what, ""


def download_target(path, request):
    """The download address a ticket is minted for and checked against: the path plus only the `what` / `format` /
    `page` that change which file is served (download_kind). Anything else in the query (the ticket itself, a cache
    buster) is not part of it, so one ticket opens exactly one kind of download — a ticket for the .cbz does not open
    the script, and a ticket for one page's PSD does not open another page's.
    ValueError for a what / format / page the route does not serve: that is no target."""
    what, fmt = download_kind(request.query)
    if what == "cbz":
        return path                      # the .cbz keeps the address it always had (CONTRACT: ?ticket=… and nothing else)
    if what == "psd":
        # a layered export: the format is not a choice, but &page= and &text= are — a ticket for one page must not open
        # another, and a ticket for the text-layer file must not open the picture-only one
        page = (request.query.get("page") or "").strip()
        text = (request.query.get("text") or "").strip()
        return (f"{path}?what=psd" + (f"&page={page}" if page else "")
                + (f"&text={TEXT_LAYERS}" if text == TEXT_LAYERS else ""))
    return f"{path}?what={what}&format={fmt}"
# a download's reply type per ?what= (the .cbz keeps the one it always had)
_CTYPE = {"cbz": "application/vnd.comicbook+zip", "pages": "application/zip", "jpg": "application/zip",
          "pdf": "application/pdf", "clean": "application/zip",
          "script": "application/octet-stream", "psd": "application/zip", projfile.KIND: projfile.MIME}
# a single page's layered file is answered bare, with its own type (a .psd / .psb is not a zip to a reader)
_PSD_CTYPE = {"psd": "image/vnd.adobe.photoshop", "psb": "image/vnd.adobe.photoshop"}


class _NoScript(Exception):
    """The project is there, but its script cannot be made (more lines than a script holds, a cell no script can carry):
    the download's 400 in the script module's own words, not the 404 of a project that does not exist."""


def _script_file(jobs, jid, fmt):
    """The project's script in one format -> (an open temporary file, its name), as zip_file does: written in the user's
    folder, without a name where the system allows it, and closed (so gone) by the caller. A project that does not
    exist: FileNotFoundError (the route's 404); one whose script cannot be made: _NoScript (400)."""
    detail = jobs.detail(jid)
    job = jobs.read(jid)
    opts = job.get("options") or {}
    stem = _slug(job.get("title") or jid, 60) + "_" + pair(opts)[1]
    try:
        data, name = script_mod.build(script_mod.line_rows(stem, detail, opts), fmt,
                                      title=job.get("title") or jid, name=stem)
    except ValueError as e:      # (the project was read above: this is the script's refusal, not a missing project)
        raise _NoScript(str(e)) from None
    f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="script-", suffix=".tmp")
    try:
        f.write(data)
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return f, name


def _project_file(jobs, jid, wait=None, gone=None):
    """The whole project as one .willtoon file (projfile.write) -> (an open temporary file, its name), as zip_file does."""
    name = _slug(jobs.read(jid).get("title") or jid, 60) + projfile.EXT
    f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="project-", suffix=".tmp")
    try:
        projfile.write(jobs, jid, f, wait=wait, gone=gone)
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return f, name


def _psd_file(jobs, jid, page=None, wait=None, gone=None, text=False):
    """The layered PSDs -> (an open temporary file, its name), as zip_file does: made in the user's folder, without a name
    where the system allows it, and closed (so gone) by the caller. page = one page alone, written bare. text = the
    editable text layers (one per horizontal balloon) in every page written, the one bare page and the zip's entries
    alike."""
    f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="psd-", suffix=".tmp")
    try:
        name = jobs.write_psd(jid, f, one=page, wait=wait, gone=gone, text_layers=text)
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return f, name


def _pdf_file(jobs, jid, wait=None, gone=None):
    """The project's pages as one PDF -> (an open temporary file, its name), as zip_file does: made in the user's folder,
    without a name where the system allows it, and closed (so gone) by the caller."""
    f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="pdf-", suffix=".tmp")
    try:
        name = jobs.write_pdf(jid, f, wait, gone)
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return f, name


def _clean_file(jobs, jid, wait=None, gone=None):
    """The cleaned pages -> (an open temporary file, its name), as zip_file does."""
    f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="clean-", suffix=".tmp")
    try:
        name = jobs.write_cleaned(jid, f, gone, wait)   # wait: the picture gate, as the .cbz flattening's
        f.seek(0)
    except BaseException:
        f.close()
        raise
    return f, name
TICKET_EXP = re.compile(r"[0-9]{1,15}")
PORT_EXP = re.compile(r"[0-9]{1,5}")   # a Host / Origin port: ASCII digits, bounded (no "²", "①" or 4301 digits)


class DownloadTickets:
    """One-time tickets for a project's downloads (`?ticket=` on `GET /api/projects/{id}/download` only), so no access
    token ever rides in an address. A ticket is "<id>.<expiry ms>.<MAC>": the MAC (HMAC-SHA256 under a key made at each
    server start) binds it to that project's download target (download_target: the path, and what / format for the
    script and the cleaned pages) and its expiry. It lives `ttl` seconds and opens one
    download: used ids are kept in memory until their expiry passes (at most `max_used`; when full, tickets are refused).
    `clock` (seconds, monotonic) can be replaced by a test."""

    def __init__(self, ttl=60, max_used=10000, clock=time.monotonic):
        self.ttl, self.max_used, self.clock = ttl, max_used, clock
        self._key = secrets.token_bytes(32)
        self._used = {}   # ticket id -> expiry (ms)
        self._lock = threading.Lock()

    def _mac(self, tid, exp, path):
        d = hmac.new(self._key, f"{tid}.{exp}.{path}".encode("utf-8", "surrogatepass"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(d).rstrip(b"=").decode()

    def mint(self, path):
        """-> a ticket for `path` (the decoded download path, e.g. "/api/projects/<id>/download")."""
        tid, exp = secrets.token_urlsafe(16), int((self.clock() + self.ttl) * 1000)
        return f"{tid}.{exp}.{self._mac(tid, exp, path)}"

    def use(self, ticket, path):
        """True once for a ticket made for `path` that has not run out; False otherwise (also on its second use)."""
        parts = str(ticket or "").split(".")
        if len(parts) != 3 or not TICKET_EXP.fullmatch(parts[1]):   # ASCII digits, bounded (no "²", no 4301 digits)
            return False
        tid, exp, mac = parts[0], int(parts[1]), parts[2]
        if not hmac.compare_digest(mac.encode("utf-8", "surrogatepass"), self._mac(tid, exp, path).encode()):
            return False
        now = int(self.clock() * 1000)
        with self._lock:
            for k in [k for k, e in self._used.items() if e <= now]:
                del self._used[k]
            if exp <= now or tid in self._used or len(self._used) >= self.max_used:
                return False
            self._used[tid] = exp
        return True


SERVER_ERROR = "the server could not do this; its log has the details"
_STREAMED = "streamed"     # set on a request whose reply is already being streamed (the events route), so the fallback
#                            middleware never writes a second answer into it


def _close_built(build):
    """A download's build whose request went away before it was done: the file it made is closed (it has no name, so it
    is gone); nothing to do when the build failed or never ran."""
    if not build.cancelled() and build.exception() is None:
        build.result()[0].close()


def _seen(fut):
    """Marks a finished future's outcome as looked at (asyncio would otherwise log an error left in a future nobody
    waits for any more, e.g. picture_gate.Gone of a download whose client went away)."""
    if not fut.cancelled():
        fut.exception()


def _client_gone(request):
    """True once the client of a request closed its connection (aiohttp drops the transport then)."""
    t = request.transport
    return t is None or t.is_closing()


class ApiError(Exception):
    """A refusal with a code: answered by the guard middleware as {"error": message, "code": code} with `status`."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status, self.code = status, code


async def _json(request, empty=None):
    """The request's JSON body (any JSON value; the handler checks its shape). It must be sent as
    `Content-Type: application/json`, else ApiError 415 `bad_content_type`: a page of another site can send only
    urlencoded, multipart or text/plain without the browser asking this server first. `empty` (e.g. {}): returned for a
    request with no body and no other content type (a program's stop / resume / delete). Not JSON: ValueError."""
    has_type = "Content-Type" in request.headers
    if empty is not None and not request.can_read_body and (not has_type or request.content_type == "application/json"):
        return empty
    if request.content_type != "application/json" or not has_type:
        raise ApiError(415, "bad_content_type", "send JSON (Content-Type: application/json)")
    try:
        return await request.json()
    except (ValueError, LookupError, RecursionError):   # not JSON, an unknown charset, nested too deeply
        raise ValueError("send a JSON body") from None


def sweep_letter_dirs():
    """🤖 At the server's start: the SVG lettering's work folders that killed processes of this user left in the temp
    folder (letter_spec.sweep_stale: only its own folder names, only ended processes' or, without a lock file, unchanged
    for 1 h; no link followed). Never raises: a sweep that fails leaves them for the next start. -> the number removed."""
    try:
        from .worker import letter_spec
        n = letter_spec.sweep_stale()
    except Exception:   # (an import or file-system failure must not stop the server)
        log.warning("sweeping old lettering work folders failed", exc_info=True)
        return 0
    if n:
        log.info("removed %d lettering work folder(s) left by ended processes", n)
    return n


# No page of any site shows this app in a frame of its own, where a click meant for that page would press the app's
# buttons (as web/_headers says it for the hosted site; X-Frame-Options for browsers that do not know the other).
NO_FRAME = {"Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY"}


async def _no_frame(request, response):
    """On every answer just before it goes out (on_response_prepare): files, streams, refusals and errors too."""
    for k, v in NO_FRAME.items():
        response.headers.setdefault(k, v)


def make_app(cfg, llm=None, gate=None, hub=None, start_jobs=True):
    hub = hub or Hub()
    gate = gate or Gate(cfg)
    llm = llm or Llm(cfg, gate, hub.notify)
    stores, jobs_by_user = {}, {}
    tickets = DownloadTickets()
    builds = concurrent.futures.ThreadPoolExecutor(DOWNLOAD_THREADS, thread_name_prefix="cbz")   # (threads made on use)
    imports = concurrent.futures.ThreadPoolExecutor(IMPORT_THREADS, thread_name_prefix="import")
    closing = threading.Event()   # set when the app shuts down: an upload's decode, or its wait for one, ends
    app = web.Application(client_max_size=int(float((cfg.get("limits") or {}).get("max_upload_mb") or 600) * 1024 * 1024),
                          middlewares=[_cors_middleware(cfg), _guard_middleware(cfg), _auth_middleware(cfg, tickets)])
    app.on_response_prepare.append(_no_frame)
    app["tickets"] = tickets
    if (cfg.get("paths") or {}).get("fonts"):
        lettering_fonts.set_dir(cfg["paths"]["fonts"])   # the pickers offer what the worker will find
    app["cfg"], app["hub"], app["llm"], app["gate"] = cfg, hub, llm, gate

    def store_for(u):
        if u not in stores:
            stores[u] = store.Store(cfg, u)
        return stores[u]

    def jobs_for(u):
        if u not in jobs_by_user:
            projfile.sweep(config.user_dir(cfg, u))
            jobs_by_user[u] = Jobs(cfg, llm, gate, hub.notify, user=u, settings=store_for(u).settings.get, start=False,
                                   later=True)
            if projfile.on(cfg):   # ↶ ↷ each step keeps its finished page, for the project file and an exact undo
                saved_pages.Keeper(jobs_by_user[u])
            if start_jobs:
                jobs_by_user[u].start()
        return jobs_by_user[u]

    def user_store(request):
        return store_for(request_user(request))

    def user_jobs(request):
        return jobs_for(request_user(request))

    app["jobs_for"], app["store_for"] = jobs_for, store_for

    async def on_startup(app):
        hub.loop = asyncio.get_running_loop()
        jobs_for("local")   # projects left half-done by a restart start again at once (not at the first request)
        await asyncio.to_thread(sweep_letter_dirs)   # 🤖 work folders a killed process left in the temp folder

    async def on_shutdown(app):   # before the server waits for the requests under way: an open page's event stream never
        closing.set()             # ends by itself, and held the app's quit for two minutes
        hub.close()

    async def on_cleanup(app):
        closing.set()
        for j in jobs_by_user.values():
            await asyncio.to_thread(j.shutdown, 5)
        builds.shutdown(wait=False, cancel_futures=True)
        imports.shutdown(wait=False, cancel_futures=True)
        hub.loop = None

    app.on_startup.append(on_startup)
    app.on_shutdown.append(on_shutdown)
    app.on_cleanup.append(on_cleanup)
    r = app.router

    # ------------------------------------------------------------ info
    def installed():
        models = (cfg.get("paths") or {}).get("models") or ""
        ex = lambda *p: os.path.exists(os.path.join(models, *p))   # noqa: E731
        ocr = {}
        for s in langs.SOURCES.values():
            for e in s.ocr:
                if e == "manga-ocr":
                    ocr[e] = ex("manga-ocr-base", "pytorch_model.bin")
                elif e == "vlm":
                    ocr[e] = llm.vision
                else:   # a PaddleOCR reader: its own files + the shared line finder (worker/ocr.py)
                    ocr[e] = ex("ocr", e, "inference.onnx") and ex("ocr", e, "inference.yml") \
                        and ex("ocr", "paddle-det", "inference.onnx")
        return {"layout": ex("koharu-layout-highres", "model.safetensors"), "lama": ex("lama", "anime-manga-big-lama.pt"),
                "ocr": ocr, "llm": llm.installed(),
                # 🔍 the text finder's model files (config.toml [finder]); without them its option reads the usual way
                "finder": config.finder_ready(config.finder_section(cfg))}

    async def info(request):
        folder = install_folder(cfg, request)
        return web.json_response({"version": __version__, "installed": await asyncio.to_thread(installed), **langs.describe(),
                                  # 🤖 the folder this app is installed in (⚙ Settings → Agent connection fills it into
                                  # the agent's lines); only to this machine or behind the access key (install_folder)
                                  **({"folder": folder} if folder else {}),
                                  # edits: this server has the multi-page edit (POST …/edits: find and replace, names)
                                  "features": {**(cfg.get("features") or {}), "edits": True,
                                               # 🤖 / ✍ who translates: the start choices and the switches
                                               "who": who_mod.features(cfg),
                                               # 🤖 the agent's own lettering, its SVG kind, ➕ text boxes
                                               "letter": True, "addbox": True, "addbox_look": True,
                                               "letter_svg": letter_write.svg_switch(cfg, local=True),
                                               # the bottom bar's address (web/about.js; config.toml [about] contact)
                                               "about": {"contact": config.about_contact(cfg)}},
                                  "limits": dict(cfg.get("limits") or {}),
                                  # exports: the kinds of file …/download builds here (DOWNLOAD_KINDS), for the Export box
                                  "exports": list(DOWNLOAD_KINDS) + ([projfile.KIND] if projfile.on(cfg) else []),
                                  "models": {"default": {"label": llm.model, "default": True}}}, headers=NO_CACHE)

    # ------------------------------------------------------------ projects
    async def imported(request, jobs, title, urls, uploads, options):
        """A create with uploads: check_uploads, then jobs.create, in the imports' own threads (IMPORT_THREADS), never the
        shared pool. The decode child's limits are the project's, with the request's own stop (its client went away, or
        the app shuts down) and wait (picture_gate.WAIT: in this pool's line, then at the decode's lock; then
        picture_gate.Busy). What check_uploads read of a rar / 7z (download.Checked) is what the create saves. -> the
        project's id, or None when the client went away first (a create not started yet never runs)."""
        tmp = os.path.join((cfg.get("paths") or {}).get("data") or config.REPO, "tmp")
        left = threading.Event()
        queued = time.monotonic()
        decode = dict(getattr(jobs, "decode", None) or {}, stop=lambda: left.is_set() or closing.is_set(),
                      wait=picture_gate.WAIT)

        def run():
            if time.monotonic() - queued > picture_gate.WAIT:   # its turn for a thread came too late: nothing done yet
                raise picture_gate.Busy()
            with page_files.Checked(tmp) as held:
                page_files.check_uploads(uploads, jobs.max_pages, tmp, jobs.sizes, jobs.mp, decode, checked=held)
                return jobs.create(title, urls, uploads, options, decode=decode, checked=held)

        work = imports.submit(contextvars.copy_context().run, run)
        made = asyncio.wrap_future(work)
        made.add_done_callback(_seen)
        try:
            while not made.done():
                await asyncio.wait({made}, timeout=WATCH_SECONDS)
                if not made.done() and _client_gone(request):
                    left.set()        # a running check or save stops at its next look (pageimport: within 0.5 s)
                    work.cancel()     # still in line: it never runs
                    return None
            try:
                return made.result()
            except pageimport.Stopped:
                return None
        except asyncio.CancelledError:
            left.set()
            raise

    async def projects(request):
        jobs = user_jobs(request)
        return web.json_response({"jobs": await asyncio.to_thread(jobs.list), "current": jobs.current,
                                  "queue": list(jobs.queue)}, headers=NO_CACHE)

    async def create(request):
        """multipart: "urls" (one link per line), "title", "options" (JSON), files "pages"; or a JSON body {urls, title, options}.
        Nothing else (415): the page sends multipart, programs either; a multipart form of another site is stopped by the
        guard middleware's Origin check."""
        urls, title, options, uploads = [], "", {}, []
        try:
            if request.content_type.startswith("multipart/"):
                reader = await request.multipart()
                async for part in reader:
                    if part.name == "urls":
                        urls = (await part.text()).splitlines()
                    elif part.name == "title":
                        title = await part.text()
                    elif part.name == "options":
                        options = json.loads(await part.text() or "{}")
                    elif part.name == "pages" and part.filename:
                        uploads.append((os.path.basename(part.filename), bytes(await part.read(decode=False))))
            else:
                body = await _json(request)
                if not isinstance(body, dict):
                    raise ValueError("send an object")
                u = body.get("urls", "")
                urls = u if isinstance(u, list) else str(u).splitlines()
                title, options = body.get("title", ""), body.get("options") or {}
            if not isinstance(options, dict):
                raise ValueError("options: a JSON object")
            jobs = user_jobs(request)
            if uploads:   # refused before a project is made: too many pages, a broken zip / PDF / picture (by its name)
                jid = await imported(request, jobs, title, urls, uploads, options)
                if jid is None:
                    return web.Response(status=204)   # its client went away: nothing was made (nobody is there to read it)
            else:
                jid = await asyncio.to_thread(jobs.create, title, urls, uploads, options)
        except web.HTTPException:
            raise
        except picture_gate.Busy as e:   # no turn at the decode within picture_gate.WAIT: nothing was made
            return web.json_response({"error": str(e), "code": e.code}, status=e.status, headers={"Retry-After": "5"})
        except (ValueError, OSError, KeyError, TypeError) as e:
            return _err(e)
        except LookupError:        # a part in an unknown charset
            return _err("a form field in an unknown charset")
        except RecursionError:     # options nested too deeply
            return _err("options: a JSON object")
        return web.json_response({"id": jid})

    async def project_open(request):
        """A project file (.willtoon) as the request's body, application/octet-stream -> {"id", "notes"}: a new project
        beside the others (projfile.open_project), whole or not at all. The body goes to a temporary file in pieces (never
        whole in memory; its length held to projfile.limits); a client that goes away leaves nothing behind."""
        if not projfile.on(cfg):
            raise web.HTTPNotFound()
        if request.content_type != "application/octet-stream":
            raise web.HTTPUnsupportedMediaType(reason="send the file as application/octet-stream")
        jobs = user_jobs(request)
        most = projfile.limits(cfg)["bytes"] + projfile.MANIFEST_MAX
        left, f = threading.Event(), None
        try:
            if (request.content_length or 0) > most:
                raise projfile.refuse("too_big", mb=most / 1024 ** 2)
            os.makedirs(jobs.user_dir, exist_ok=True)
            f = tempfile.TemporaryFile(dir=jobs.user_dir, prefix="project-", suffix=".tmp")
            n = 0
            while True:
                piece = await request.content.read(DOWNLOAD_PIECE)
                if not piece:
                    break
                n += len(piece)
                if n > most:
                    raise projfile.refuse("too_big", mb=most / 1024 ** 2)
                await asyncio.to_thread(f.write, piece)
            if request.content_length is not None and n != request.content_length:
                raise projfile.refuse("damaged")
            work = imports.submit(contextvars.copy_context().run, projfile.open_project, jobs, f,
                                  lambda: left.is_set() or closing.is_set())
            work.add_done_callback(lambda _w, f=f: f.close())   # (the thread may outlive this request)
            f = None
            made = asyncio.wrap_future(work)
            made.add_done_callback(_seen)
            while not made.done():
                await asyncio.wait({made}, timeout=WATCH_SECONDS)
                if not made.done() and _client_gone(request):
                    left.set()
                    work.cancel()
                    return web.Response(status=204)
            jid, notes = made.result()
        except pageimport.Stopped:
            return web.Response(status=204)
        except asyncio.CancelledError:
            left.set()
            raise
        except projfile.Refused as e:
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except picture_gate.Busy as e:
            return web.json_response({"error": str(e), "code": e.code}, status=e.status, headers={"Retry-After": "5"})
        except OSError as e:
            say = projfile.os_refusal(e)
            if say is None:
                return _err(e)
            return web.json_response({"error": str(say), "code": say.code}, status=say.status)
        finally:
            if f is not None:
                f.close()
        return web.json_response({"id": jid, "notes": notes})

    async def detail(request):
        try:
            return web.json_response(await asyncio.to_thread(user_jobs(request).detail, request.match_info["id"]),
                                     headers=NO_CACHE)
        except (ValueError, OSError) as e:
            return _err(e, 404)

    async def file(request):
        kind = request.match_info["kind"]
        if kind not in ("src", "out", "clean", "draw"):
            raise web.HTTPNotFound()
        jobs = user_jobs(request)
        try:
            d = jobs.path(request.match_info["id"], kind)
        except ValueError:
            raise web.HTTPNotFound()
        name = os.path.basename(request.match_info["name"])
        if not name or name.startswith("."):
            raise web.HTTPNotFound()
        stem = os.path.splitext(name)[0]
        if kind == "draw":   # a page's layer picture "<page>.<mul|top|frames>.png" (its address carries ?v=<rev>)
            pp = draw.split_name(name)
            if not pp or pp[0] not in await asyncio.to_thread(jobs.pages, request.match_info["id"]):
                raise web.HTTPNotFound()
            path = os.path.join(d, name)
        elif kind == "src":
            path = os.path.join(d, name)
            if not (os.path.isfile(path) and name.lower().endswith(PAGE_EXT)):
                path = os.path.join(d, _srcname(d, stem))
        else:
            path = os.path.join(d, stem + ".png")
        if not os.path.isfile(path):
            raise web.HTTPNotFound()
        if kind != "draw" and ("crop" in request.query or "max" in request.query):   # 🤖 a part of it (page_crop)
            try:
                png, said = await asyncio.to_thread(page_crop.crop_png, path, request.query.get("crop", ""),
                                                    request.query.get("max"))
            except picture_gate.Busy as e:
                return web.json_response({"error": str(e), "code": "busy"}, status=503)
            except ValueError as e:
                return _err(e, 400)
            return web.Response(body=png, content_type="image/png", headers={**NO_CACHE, page_crop.HEADER: said})
        return web.FileResponse(path, headers=NO_CACHE)

    async def action(request):
        jid, act = request.match_info["id"], request.match_info["action"]
        jobs = user_jobs(request)
        try:
            body = await _json(request, {})
        except ValueError:
            return _err("send a JSON body")
        if not isinstance(body, dict):
            return _err("send a JSON object")
        try:
            if act == "stop":
                await asyncio.to_thread(jobs.stop, jid)
            elif act == "resume":
                await asyncio.to_thread(jobs.go_on, jid, body.get("src"))   # (src: 🈯 the answer on the page language)
            elif act == "delete":
                await asyncio.to_thread(jobs.delete, jid)
                user_store(request).favorites.drop(jid)
            elif act == "edit":
                # ▭ "panels": absent = kept, null = the detector's again, a list = the user's panel frames
                more = {"panels": body["panels"]} if "panels" in body else {}
                return web.json_response(await asyncio.to_thread(jobs.edit, jid, str(body["page"]), body.get("units") or [],
                                                                 who=_who(request), **more))
            elif act == "edits":
                # text changes over many pages and / or the names list: {what?, pages?, names?} (Jobs.edit_many)
                if any(k not in ("what", "pages", "names") for k in body):
                    raise ValueError("send only what, pages and names")
                return web.json_response(await asyncio.to_thread(
                    jobs.edit_many, jid, body.get("pages"), who=_who(request), what=body.get("what", "replace"),
                    names=body.get("names")))
            elif act == "letter":
                # 🤖 lines lettered by the person's AI agent: {pages: [{page, lines: [{id, tr?, was?, lettering?}]}]}
                # (Jobs.letter; SVG letterings unless config [agent] letter_svg = false)
                if any(k != "pages" for k in body):
                    raise ValueError("send only pages")
                return web.json_response(await asyncio.to_thread(
                    jobs.letter, jid, body.get("pages"), who=_who(request),
                    svg_ok=letter_write.svg_switch(getattr(jobs, "cfg", None), local=True)))
            elif act == "redo":
                if "pages" in body and ("page" in body or not isinstance(body["pages"], list)):
                    raise ValueError("send page (one page) or pages (a list)")
                await asyncio.to_thread(jobs.redo, jid, body["pages"] if "pages" in body else str(body["page"]),
                                        body.get("what", "translate"))
            elif act == "rename":
                return web.json_response({"title": await asyncio.to_thread(jobs.rename, jid, body.get("title", ""))})
            elif act == "links":
                return web.json_response({"urls": await asyncio.to_thread(jobs.set_links, jid, body.get("urls") or [])})
            elif act == "reader":
                return web.json_response({"reader": await asyncio.to_thread(jobs.set_reader, jid, body.get("rtl"),
                                                                            body.get("strip"))})
            elif act in who_mod.ROUTES:   # 🤖 / ✍ who translates which page, Finish the rest, the style note
                try:
                    return web.json_response(await asyncio.to_thread(who_mod.handle, jobs, jid, act, body))
                except Busy as e:   # the project is being worked on right now: 409, as the page routes say
                    return web.json_response({"error": str(e), "code": "busy"}, status=409)
            else:
                raise web.HTTPNotFound()
        except web.HTTPException:
            raise
        except PageWaiting as e:   # 💾 Apply on a page whose 🈂 / 🔎 has not run: 409 page_waiting
            return web.json_response({"error": str(e), "code": e.code}, status=409)
        except LangAsked as e:   # 🈯 a question on the page language is open, or answered already: 409
            return web.json_response({"error": str(e), "code": e.code}, status=409)
        except letter_write.LetterRefused as e:   # 🤖 a lettering the contract refuses: nothing was written
            return web.json_response({"error": str(e), "code": e.code}, status=400)
        except Busy as e:
            if act != "letter":
                return _err(e, _status_of(e))
            return web.json_response({"error": str(e), "code": "busy"}, status=409)
        except (ValueError, KeyError, OSError, RuntimeError, TypeError) as e:
            return _err(e if not isinstance(e, KeyError) else f"missing: {e}", _status_of(e))
        return web.json_response({"ok": True})

    async def download(request):
        """The .cbz, written to a temporary file first (zip_file) and sent from it in pieces: the archive is never whole
        in memory, and the file is closed — so gone — when the answer ends, also when the client goes away half-way. The
        build runs in the downloads' own threads (DOWNLOAD_THREADS), so its wait at the picture gate never holds up the
        other routes. A download the browser opened (a link: Sec-Fetch-Mode navigate, the page's own `?link=1` — WebKit
        sends no Sec-Fetch-Mode for a download link — or a ticket) waits its turn at the gate however long it takes, as
        the person cannot be shown an answer to a link; any other client gets 503 busy when a drawn page finds no place
        within picture_gate.WAIT seconds. A client that goes away before its archive is made (aiohttp does not cancel the
        route then) is seen within WATCH_SECONDS: a build still in line is not started, a running one stops before its
        next page or while it waits for a place (picture_gate.Gone)."""
        browser = (request.headers.get("Sec-Fetch-Mode") == "navigate" or "ticket" in request.query
                   or "link" in request.query)
        left = threading.Event()   # set once the client went away: the build stops at its next look
        try:
            what, fmt = download_kind(request.query)   # (the tickets read the query the same way)
        except ValueError as e:
            raise web.HTTPBadRequest(reason=str(e)) from None
        if what == projfile.KIND and not projfile.on(cfg):
            raise web.HTTPBadRequest(reason="this server saves no project files")
        jobs = user_jobs(request)
        jid = request.match_info["id"]
        as_png = []   # what=jpg: the pages no JPG can hold, in the archive as PNG (said in X-Willtoon-Png)
        if what == projfile.KIND:   # 💾 the whole project, to go on with later
            build = builds.submit(contextvars.copy_context().run, _project_file, jobs, jid, None, left.is_set)
        elif what == "script":   # 📄 the script: a table of every line, in one of the five formats
            build = builds.submit(contextvars.copy_context().run, _script_file, jobs, jid, fmt)
        elif what == "psd":   # 📚 the lettered pages as layered PSDs (one page bare with &page=)
            page = (request.query.get("page") or "").strip()   # (a name download_kind has checked)
            text = (request.query.get("text") or "").strip() == TEXT_LAYERS   # (the value download_kind accepts)
            build = builds.submit(contextvars.copy_context().run, _psd_file, jobs, jid, page or None,
                                  None if browser else picture_gate.WAIT, left.is_set, text)
        elif what == "pdf":   # 📕 the same pages as one lossless PDF (a webtoon strip keeps its scale through /UserUnit)
            build = builds.submit(contextvars.copy_context().run, _pdf_file, jobs, jid,
                                  None if browser else picture_gate.WAIT, left.is_set)
        elif what == "clean":   # 🧼 the cleaned pages and their text masks
            build = builds.submit(contextvars.copy_context().run, _clean_file, jobs, jid, None if browser
                                  else picture_gate.WAIT, left.is_set)
        elif what == "jpg":     # the same pages as JPG pictures in a .zip
            build = builds.submit(contextvars.copy_context().run, jobs.zip_file, jid,
                                  None if browser else picture_gate.WAIT, left.is_set, "_jpg.zip", False, as_png)
        else:                   # the .cbz, or the same pages as a plain .zip
            # comic = is this a comic archive? Only the .cbz gets ComicInfo.xml: the pages .zip is a bag of pictures,
            # not a comic a reader opens (jobs.write_cbz's `comic`)
            build = builds.submit(contextvars.copy_context().run, jobs.zip_file, jid,
                                  None if browser else picture_gate.WAIT, left.is_set,
                                  ".zip" if what == "pages" else ".cbz", what != "pages")
        made = asyncio.wrap_future(build)
        made.add_done_callback(_seen)   # (an outcome nobody waits for any more is not reported as never retrieved)
        try:
            while not made.done():
                await asyncio.wait({made}, timeout=WATCH_SECONDS)
                if not made.done() and _client_gone(request):
                    left.set()
                    build.cancel()   # still in line: it never runs
                    build.add_done_callback(_close_built)
                    return web.Response(status=204)   # (nobody is there to read it)
            f, name = made.result()
        except asyncio.CancelledError:
            left.set()
            build.add_done_callback(_close_built)   # the build goes on in its thread: its file is closed once it is made
            raise
        except picture_gate.Busy as e:
            return web.json_response({"error": str(e), "code": e.code}, status=e.status, headers={"Retry-After": "5"})
        except _NoScript as e:
            return _err(e, 400)   # the project is there; its script cannot be made (e.g. more lines than a script holds)
        except projfile.Refused as e:      # the project is being translated, no room on the disk, a damaged page
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except (NotReady, TooSlow) as e:   # no lettered page yet (409) / the build ran too long (504)
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except TooMany as e:               # more pages than one layered-PSD download takes: 400, as other counts are
            return web.json_response({"error": str(e), "code": e.code}, status=400)
        except psdout.Missing as e:        # a library the export imports is not installed: 501, naming what to install
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except psdout.BadPage as e:        # the project and page are there; this page cannot be written (400, its code)
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except (ValueError, FileNotFoundError, NotADirectoryError) as e:
            return _err(e, 404)   # no such project (any other file error, e.g. a full disk: the guard's 500)
        try:
            # a single page is a .psd or a .psb (the file's own extension says which), and is answered as that picture
            single = what == "psd" and (request.query.get("page") or "").strip()
            ctype = (_PSD_CTYPE.get(os.path.splitext(name)[1].lower().lstrip("."), _PSD_CTYPE["psd"])
                     if single else _CTYPE.get(what, "application/vnd.comicbook+zip"))
            resp = web.StreamResponse(headers={   # (a streamed reply sends the CORS headers itself, as the events do)
                "Content-Type": ctype,
                "Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(name)}",
                **({"X-Willtoon-Png": ",".join(urllib.parse.quote(p, safe="") for p in as_png[:100])} if as_png else {}),
                **request.get("cors", {})})
            resp.content_length = os.fstat(f.fileno()).st_size
            request[_STREAMED] = True   # from here the reply is under way: an error must not be answered a second time
            try:
                await resp.prepare(request)   # (the client may have gone just as its archive was made)
                while True:
                    piece = await asyncio.to_thread(f.read, DOWNLOAD_PIECE)
                    if not piece:
                        break
                    await resp.write(piece)
                await resp.write_eof()
            except (ConnectionResetError, ConnectionError):
                pass   # the client went away half-way (as the events stream): nothing to answer, the file goes below
            return resp
        finally:
            f.close()

    async def download_ticket(request):
        """POST: -> {url, expires}: the project's download address with a one-time ticket (DownloadTickets), for the page's
        download link (a link cannot send the Authorization header)."""
        jid = request.match_info["id"]
        try:
            await asyncio.to_thread(user_jobs(request).read, jid)
        except (ValueError, OSError):
            raise web.HTTPNotFound(reason="no such project") from None
        path = f"/api/projects/{jid}/download"
        try:
            target = download_target(path, request)   # (what / format: what the ticket is bound to)
        except ValueError as e:   # a download the route does not serve: no ticket is made for it
            raise web.HTTPBadRequest(reason=str(e)) from None
        q = urllib.parse.urlsplit(target).query
        url = f"/api/projects/{urllib.parse.quote(jid, safe='')}/download?ticket={tickets.mint(target)}"
        if q:   # the caller asked for a script or the cleaned pages: keep that in the address it gets back
            url += "&" + q
        return web.json_response({"url": url, "expires": tickets.ttl}, headers=NO_CACHE)

    async def _part_limited(part, cap):
        """A multipart part's bytes, read in chunks, refused the moment it passes `cap` (nothing more is read)."""
        buf = bytearray()
        while True:
            chunk = await part.read_chunk(64 * 1024)
            if not chunk:
                return bytes(buf)
            buf += chunk
            if len(buf) > cap:
                raise ApiError(413, "too_big", f"the script is too big: at most {cap / (1024 * 1024):g} MB")

    async def script_import(request):
        """POST a script back in (multipart, one file) -> {"pages": [...], "lines", "skipped", "ignored", "lettering"}.

        Only the translation column is ever written: a row's page and balloon find its line, and the write goes through the
        same per-page history step as the page's own edits (one undo step per page, lettered again, no AI step). A row whose
        original differs from the stored one, whose line changed since the export (its check value), or whose page /
        balloon is not in the project, is reported and not written; a row with no text is named in `ignored`.
        Nothing is written when the file itself is refused: a script that cannot be read — a damaged or encrypted
        .xlsx / .docx among them — is 400 `bad_script` with the script's own sentence. The project is looked up first, so
        no file is read for a project that does not exist (404)."""
        try:
            fmt = (request.query.get("format") or "").lower()
            if fmt not in script_mod.SCRIPT_FORMATS:
                raise ApiError(400, "bad_format", f"format: {' or '.join(script_mod.SCRIPT_FORMATS)}")
            if not request.content_type.startswith("multipart/"):
                raise ApiError(415, "bad_content_type", "send the script as a multipart file")
            jobs = user_jobs(request)
            jid = request.match_info["id"]
            await asyncio.to_thread(jobs.read, jid)   # FileNotFoundError (no such project) -> 404, before the file is read
            lim = cfg.get("limits") or {}
            script_mb = float(lim.get("max_script_mb") or 10) * 1024 * 1024   # a script is small
            blob, label = b"", fmt
            reader = await request.multipart()
            async for part in reader:
                if part.name == "script" and part.filename:
                    label = os.path.basename(part.filename)   # the file's own name, for the refusal sentences
                    blob = await _part_limited(part, script_mb)
            if not blob:
                raise ApiError(400, "no_file", "send the script as a file, in the part named script")
            # a .xlsx / .docx is a zip: the module caps its unpacked total at 5x the script's own cap (script.UNPACK_FACTOR),
            # not at the page upload's limits (a script is small, and a page limit here would let a bomb through). The bare
            # cap is passed: multiplying it by 5 here as well is what made the documented total wrong by 5x.
            rows = await asyncio.to_thread(script_mod.read, blob, fmt, label, script_mb, script_mb)
            answer = await asyncio.to_thread(jobs.script_rows, jid, rows, _who(request))
            return web.json_response(answer)
        except ApiError:
            raise
        except web.HTTPRequestEntityTooLarge:
            raise ApiError(413, "too_big", "the script is too big to send") from None
        except ValueError as e:
            raise ApiError(400, "bad_script", str(e)) from None
        except OSError as e:
            return _err(e, _status_of(e))

    # ------------------------------------------------------------ 🎨 a page's drawing (edit layers above the page)
    def _draw_err(e):
        return web.json_response({"error": str(e), "code": e.code}, status=e.status)

    async def _draw_page(request):
        """-> (project folder, page) of a draw route; the project must exist (404) and have the page (404 no_page)."""
        jobs, jid, page = user_jobs(request), request.match_info["id"], request.match_info["page"]
        try:
            await asyncio.to_thread(jobs.read, jid)
        except (ValueError, OSError):
            raise web.HTTPNotFound(reason="no such project") from None
        if page not in await asyncio.to_thread(jobs.pages, jid):
            raise draw.DrawError("no_page", "no such page in this project", 404)
        return jobs.path(jid), page

    def _draw_answer(request, m):
        base = f"/api/projects/{urllib.parse.quote(request.match_info['id'])}/file/draw/"
        m["layers"] = {p: (base + urllib.parse.quote(f"{request.match_info['page']}.{p}.png") + f"?v={m['rev']}"
                           if p in m["parts"] else None) for p in draw.PARTS}
        return m

    def _draw_read(jobs, jid, d, page):
        m = draw.read(d, page)
        m["undo"] = jobs.draw_can_undo(jid, page)   # the narrow undo alias below would undo something now
        return m

    async def draw_get(request):
        try:
            d, page = await _draw_page(request)
            m = await asyncio.to_thread(_draw_read, user_jobs(request), request.match_info["id"], d, page)
            return web.json_response(_draw_answer(request, m), headers=NO_CACHE)
        except draw.DrawError as e:
            return _draw_err(e)
        except OSError as e:   # a file the drawing needs: its reason only, never the server's path
            return _err(e, _status_of(e))

    async def draw_put(request):
        """{base_rev, frames?, mul?, top?, frames_png?, n?}: pictures as base64 PNG, null = remove, left out = unchanged;
        n = the strokes in this save (the history step's count; optional). One step of the page's history."""
        try:
            d, page = await _draw_page(request)
            try:
                b = await _json(request)   # another content type: 415 bad_content_type
            except draw.DrawError:
                raise
            except ValueError:
                raise draw.DrawError("bad_draw", "send a JSON body") from None
            except web.HTTPRequestEntityTooLarge:   # the whole body over limits.max_upload_mb
                raise draw.DrawError("too_big", "the drawing is too big to send", 413) from None
            if not isinstance(b, dict):
                raise draw.DrawError("bad_draw", "send a JSON object")
            if "base_rev" not in b:
                raise draw.DrawError("bad_draw", "base_rev: the rev the drawing was read at (a whole number)")
            pics = {k: draw.decode_b64(b[k], k) if k in b else draw.KEEP for k in ("mul", "top", "frames_png")}
            n = b.get("n") if isinstance(b.get("n"), int) and not isinstance(b.get("n"), bool) and b["n"] >= 0 else None
            res = await asyncio.to_thread(user_jobs(request).draw_write, request.match_info["id"], page, _who(request),
                                          b["base_rev"], b["frames"] if "frames" in b else draw.KEEP,
                                          pics["mul"], pics["top"], pics["frames_png"], n)
            return web.json_response(res)
        except draw.DrawError as e:
            return _draw_err(e)
        except OSError as e:   # a file the drawing needs: its reason only, never the server's path
            return _err(e, _status_of(e))

    def _base_rev(request, body=None):
        v = (body or {}).get("base_rev") if isinstance(body, dict) else None
        if v is None and "base_rev" in request.query:
            try:
                v = int(request.query["base_rev"])
            except ValueError:
                raise draw.DrawError("bad_draw", "base_rev: a whole number") from None
        return v

    async def draw_delete(request):
        try:
            d, page = await _draw_page(request)
            return web.json_response(await asyncio.to_thread(user_jobs(request).draw_clear, request.match_info["id"], page,
                                                             _who(request), _base_rev(request)))
        except draw.DrawError as e:
            return _draw_err(e)
        except history.HistoryError as e:   # the old undo is a narrow alias of the page history: its 409s and their codes
            return web.json_response(e.answer(), status=e.status)
        except OSError as e:   # a file the drawing needs: its reason only, never the server's path
            return _err(e, _status_of(e))

    async def draw_undo(request):
        """The old drawing undo, now a narrow alias of the page history's undo: only when the page's newest step is a
        drawing step (else 409 no_undo). -> {rev}."""
        try:
            d, page = await _draw_page(request)
            try:
                body = await _json(request, empty={})   # the body is optional: {base_rev?}
            except draw.DrawError:
                raise
            except ValueError:
                raise draw.DrawError("bad_draw", "send a JSON body") from None
            return web.json_response(await asyncio.to_thread(user_jobs(request).draw_undo, request.match_info["id"], page,
                                                             _base_rev(request, body)))
        except draw.DrawError as e:
            return _draw_err(e)
        except history.HistoryError as e:   # the old undo is a narrow alias of the page history: its 409s and their codes
            return web.json_response(e.answer(), status=e.status)
        except OSError as e:   # a file the drawing needs: its reason only, never the server's path
            return _err(e, _status_of(e))

    # ------------------------------------------------------------ ↶ ↷ a page's history (transapp/history.py)
    async def _hist_call(request, fn, *a):
        jid, page = request.match_info["id"], request.match_info["page"]
        jobs = user_jobs(request)
        try:
            await asyncio.to_thread(jobs.read, jid)
        except (ValueError, OSError):
            return _err("no such project", 404)
        try:
            return web.json_response(await asyncio.to_thread(fn, jid, page, *a), headers=NO_CACHE)
        except history.HistoryError as e:
            return web.json_response(e.answer(), status=e.status)
        except (ValueError, OSError, RuntimeError) as e:   # e.g. a stage that failed while lettering the page again
            return _err(e, _status_of(e))

    async def hist_get(request):
        return await _hist_call(request, user_jobs(request).history)

    async def hist_step(request):
        """POST …/history/{page}/undo | redo, body {} (or none) or {step}: the id of the step the page means (its list's
        next one to undo / redo); when the page's own next step is another one: 409 no_undo / no_redo, nothing changed.
        A step that is not a step id: 400."""
        op = request.match_info["op"]
        if op not in ("undo", "redo"):
            raise web.HTTPNotFound()
        try:
            body = await _json(request, {})
        except ValueError:
            return _err("send a JSON body")
        if not isinstance(body, dict):
            return _err("send a JSON object")
        return await _hist_call(request, user_jobs(request).history_move, op, body.get("step"))

    # ------------------------------------------------------------ ☑ marked lines (transapp/marks.py; web/marks.js)
    async def _marks_call(request, fn, *a, body=True):
        """One marks route: the project must exist (404 no_project); the body, when the route has one, a JSON object.
        fn(jobs, project id, body) runs in a thread. Refusals are {error, code}: marks.MarkError with its own status,
        409 busy / page_waiting, 400 bad_input."""
        jobs, jid = user_jobs(request), request.match_info["id"]
        data = {}
        if body:
            try:
                data = await _json(request, {})
            except ValueError:
                return web.json_response({"error": "send a JSON body", "code": "bad_input"}, status=400)
            if not isinstance(data, dict):
                return web.json_response({"error": "send a JSON object", "code": "bad_input"}, status=400)
        try:
            await asyncio.to_thread(jobs.read, jid)
        except (ValueError, OSError):
            return web.json_response({"error": "no such project", "code": "no_project"}, status=404)
        try:
            return web.json_response(await asyncio.to_thread(fn, jobs, jid, data, *a), headers=NO_CACHE)
        except marks_mod.MarkError as e:
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except Busy as e:
            return web.json_response({"error": str(e), "code": "busy"}, status=409)
        except PageWaiting as e:
            return web.json_response({"error": str(e), "code": e.code}, status=409)
        except (ValueError, KeyError, TypeError) as e:
            return web.json_response({"error": str(e) if not isinstance(e, KeyError) else f"missing: {e}", "code": "bad_input"},
                                     status=400)
        except (OSError, RuntimeError) as e:
            return _err(e, _status_of(e))

    async def marks_get(request):
        """GET /api/projects/{id}/marks -> the project's marked lines {v, rev, seq, pages: {page: {note?, lines: {line:
        mark}}}} (marks.py; marks whose line is gone are dropped as it is read)."""
        return await _marks_call(request, lambda jobs, jid, _b: jobs.marks.get(jid), body=False)

    async def marks_post(request):
        """POST /api/projects/{id}/marks {ops: [...]} -> the set after the changes (all or none). The person's page
        may tick, comment, keep and remove (marks.USER_OPS); a request of the agent bridge may only answer a mark
        ({op: "reply", page, line, text}): 403 not_allowed otherwise."""
        return await _marks_call(request, lambda jobs, jid, b: jobs.marks.apply(jid, b.get("ops"), _who(request)))

    async def marks_redo(request):
        """POST /api/projects/{id}/marks/redo {pages?} -> {queued, answered, skipped}: "Redo with this app"
        (Jobs.marks_redo). The page's own button only: 403 not_allowed for a request of the agent bridge."""
        def run(jobs, jid, b):
            if _who(request) == "agent":
                raise marks_mod.MarkError("not_allowed", "only the person's page starts this app's redo", 403)
            return jobs.marks_redo(jid, b.get("pages"))
        return await _marks_call(request, run)

    async def marks_undo(request):
        """POST /api/projects/{id}/marks/undo {page, line, force?} -> {ok, page, line}: "Undo this change" of one
        finished mark (Jobs.mark_undo). The page's own button only (403 not_allowed for the agent bridge)."""
        def run(jobs, jid, b):
            if _who(request) == "agent":
                raise marks_mod.MarkError("not_allowed", "only the person's page undoes a marked line's change", 403)
            return jobs.mark_undo(jid, b.get("page"), b.get("line"), force=b.get("force") is True)
        return await _marks_call(request, run)

    # ------------------------------------------------------------ is the person's AI agent connected (presence.py)
    presences = {}

    def presence_for(u):
        if u not in presences:
            presences[u] = presence_mod.Presence(os.path.join(store_for(u).dir, "agent_seen.json"), hub.notify)
        return presences[u]

    @web.middleware
    async def agent_seen(request, handler):
        # every request the agent bridge sends carries its who-header; it runs after the token check (added last)
        if request.path.startswith("/api/") and _who(request) == "agent":
            presence_for(request_user(request)).seen()
        return await handler(request)

    app.middlewares.append(agent_seen)

    async def agent_presence(request):
        """GET /api/agent/presence -> {seen, last_seen}: whether an agent bridge ever asked this server, and when last
        (ms since 1970; 0 = never)."""
        return web.json_response(presence_for(request_user(request)).get(), headers=NO_CACHE)

    # ------------------------------------------------------------ 🙈 hide / show a page, 🗑 delete a page for good
    async def page_left(request):
        """GET …/pages/{page}/left -> {"rev": int, "left": [{"box": [x0, y0, x1, y1], "text": str, "score": 0..1}]}:
        what the finished page still holds in the project's source script (MissedText slice 1, docs/CONTRACT.md §A).
        A page never checked answers rev 0 with an empty list, and `pending: true` while its check is still to come
        (left_later.py): asked again a little later, it has the answer. Refused as {error, code}: 404 no_project / no_page."""
        jid, page = request.match_info["id"], request.match_info["page"]
        jobs = user_jobs(request)
        try:
            await asyncio.to_thread(jobs.read, jid)
        except (ValueError, OSError):
            return web.json_response({"error": "no such project", "code": "no_project"}, status=404)
        if page not in await asyncio.to_thread(jobs.pages, jid):
            return web.json_response({"error": "no such page in this project", "code": "no_page"}, status=404)

        def answer():   # (`pending` first: an answer stored between the two reads is then asked for once more, not missed)
            wait = jobs.left_pending(jid, page)
            return {**leftover.read(jobs.path(jid), page), **({"pending": True} if wait else {})}

        return web.json_response(await asyncio.to_thread(answer))

    async def page_action(request):
        """POST …/pages/{page}/hide | show (body {} or none) -> {page, hidden, hidden_pages, hist}: one step of the
        page's history (its undo route takes it back); a page that already has the mark: 200, no step.
        POST …/pages/{page}/delete, body {"confirm": true} -> {page, deleted: true, pages: the pages left}: not undoable.
        POST …/pages/{page}/addbox, body {"box": [x0,y0,x1,y1], "src"?, "tr"?, "kind"?, "dry"?} -> {unit, queued} (or
        {src, tr} with "dry": true, which writes nothing): ➕ a text box the reader missed (Jobs.addbox,
        SPEC_AddTextBox); refused 400 as the box / text rules say, 409 page_waiting / busy. "only": "src" beside "dry": the
        reading alone, its translation is not asked for. With "look": true (and only box,
        kind) -> {letters}: the box is drawn, not added: whether letters lie in it (Jobs.box_ahead).
        Refused as {error, code}: 404 no_project / no_page, 400 confirm / last_page / outside, 409 busy. The page is only
        looked up among the project's pages (Jobs._known_page); the request's string is never a path."""
        op = request.match_info["op"]
        if op not in ("hide", "show", "delete", "addbox"):
            raise web.HTTPNotFound()
        jid, page = request.match_info["id"], request.match_info["page"]
        jobs = user_jobs(request)
        try:
            await asyncio.to_thread(jobs.read, jid)
        except (ValueError, OSError):
            return web.json_response({"error": "no such project", "code": "no_project"}, status=404)
        try:
            body = await _json(request, {})
        except ValueError:
            return _err("send a JSON body")
        if not isinstance(body, dict):
            return _err("send a JSON object")
        try:
            if op == "delete":
                if body.get("confirm") is not True:
                    return web.json_response({"error": "deleting a page cannot be undone: send confirm true",
                                              "code": "confirm"}, status=400)
                return web.json_response(await asyncio.to_thread(jobs.delete_page, jid, page))
            if op == "addbox":   # ➕ a text box the reader missed (SPEC_AddTextBox)
                if "box" not in body:
                    raise ValueError("box: four numbers inside the page (x0 < x1, y0 < y1)")
                dry = body.get("dry", False)
                if not isinstance(dry, bool):
                    raise ValueError("dry: true (preview only, nothing written) or false")
                if "only" in body and (body["only"] != "src" or not dry):
                    raise ValueError('only: "src", with dry: true (the reading alone)')
                if body.get("look", False) is not False:
                    if body["look"] is not True or set(body) - {"box", "kind", "look"}:
                        raise ValueError("look: true, with only box and kind (nothing is added), or false")
                    return web.json_response(await asyncio.to_thread(jobs.box_ahead, jid, page, body["box"], body.get("kind")))
                return web.json_response(await asyncio.to_thread(
                    jobs.addbox, jid, page, body["box"], body.get("src"), body.get("tr"), body.get("kind"),
                    who=_who(request), dry=dry, only=body.get("only")))
            if "box" in body or "src" in body or "tr" in body or "kind" in body:
                raise ValueError("send only confirm (delete a page) — addbox takes box, src, tr and kind")
            return web.json_response(await asyncio.to_thread(jobs.set_hidden, jid, page, op == "hide", _who(request)))
        except PageRefused as e:
            return web.json_response({"error": str(e), "code": e.code}, status=e.status)
        except PageWaiting as e:   # (addbox) the page's 🈂 / 🔎 has not brought its lines: 409 with its code
            return web.json_response({"error": str(e), "code": e.code}, status=409)
        except Busy as e:          # (addbox) the project is being worked on right now: 409, as the other routes say
            return web.json_response({"error": str(e), "code": "busy"}, status=409)
        except ValueError as e:    # (addbox) a box or a text the contract refuses: 400 with the plain sentence
            return _err(e, 400)
        except FileNotFoundError:   # the project went away meanwhile
            return web.json_response({"error": "no such project", "code": "no_project"}, status=404)

    # ------------------------------------------------------------ ★ / ✋ / settings
    async def _body(request):
        b = await _json(request)
        if not isinstance(b, dict):
            raise ValueError("send a JSON object")
        store.check_kind(b.get("kind"))
        return b

    async def fav_get(request):
        return web.json_response(user_store(request).favorites.all(), headers=NO_CACHE)

    async def fav_set(request):
        try:
            b = await _body(request)
            on = b.get("on", True)
            if not isinstance(on, bool):   # the string "false" must not star a project
                raise ValueError("on: true (star it) or false (take the star off)")
            return web.json_response(user_store(request).favorites.set(b.get("id"), on))
        except ValueError as e:
            return _err(e)

    async def fav_order(request):
        try:
            b = await _body(request)
            return web.json_response(user_store(request).favorites.reorder(b.get("ids")))
        except ValueError as e:
            return _err(e)

    async def orders_get(request):
        return web.json_response(user_store(request).orders.all(), headers=NO_CACHE)

    async def orders_set(request):
        try:
            b = await _body(request)
            return web.json_response(user_store(request).orders.set(b.get("ids")))
        except ValueError as e:
            return _err(e)

    async def settings_get(request):
        return web.json_response(user_store(request).settings.get(), headers=NO_CACHE)

    async def settings_put(request):
        try:
            b = await _json(request)
        except ValueError:
            return _err("send a JSON body")
        try:
            return web.json_response(user_store(request).settings.put(b))
        except ValueError as e:
            return _err(e)

    # ------------------------------------------------------------ translator model
    async def llm_get(request):
        # mode "external" = a translator reached by URL: nothing to stop here (the page hides 🧹 then)
        return web.json_response({**llm.status(), "mode": getattr(llm, "mode", "managed")}, headers=NO_CACHE)

    async def llm_stop(request):
        return web.json_response({"stopped": await asyncio.to_thread(llm.stop, True)})

    # ------------------------------------------------------------ events
    async def events(request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                           "X-Accel-Buffering": "no", **request.get("cors", {})})
        await resp.prepare(request)
        request[_STREAMED] = True   # from here the reply is under way: an error must not be answered a second time
        sub = hub.subscribe()
        try:
            await resp.write(b": connected\n\n")
            while not sub["dropped"]:
                try:
                    event, data = await asyncio.wait_for(sub["q"].get(), KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    await resp.write(b": keep-alive\n\n")
                    continue
                if not event:   # the server ends (Hub.close)
                    break
                await resp.write(f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode())
        except (ConnectionResetError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            hub.unsubscribe(sub)
        return resp

    r.add_get("/api/info", info)
    r.add_get("/api/projects", projects)
    r.add_post("/api/projects", create)
    r.add_post("/api/projects/open", project_open)
    r.add_get("/api/projects/{id}", detail)
    r.add_get("/api/projects/{id}/file/{kind}/{name}", file)
    r.add_get("/api/projects/{id}/download", download)
    r.add_post("/api/projects/{id}/script", script_import)
    r.add_get("/api/projects/{id}/draw/{page}", draw_get)
    r.add_put("/api/projects/{id}/draw/{page}", draw_put)
    r.add_delete("/api/projects/{id}/draw/{page}", draw_delete)
    r.add_post("/api/projects/{id}/draw/{page}/undo", draw_undo)
    r.add_get("/api/projects/{id}/history/{page}", hist_get)
    r.add_post("/api/projects/{id}/history/{page}/{op}", hist_step)
    r.add_get("/api/projects/{id}/pages/{page}/left", page_left)
    r.add_post("/api/projects/{id}/pages/{page}/{op}", page_action)
    r.add_post("/api/projects/{id}/download-ticket", download_ticket)   # (before the {action} route, which would take it)
    r.add_get("/api/projects/{id}/marks", marks_get)
    r.add_post("/api/projects/{id}/marks", marks_post)   # (before the {action} route, which would take it)
    r.add_post("/api/projects/{id}/marks/redo", marks_redo)
    r.add_post("/api/projects/{id}/marks/undo", marks_undo)
    # 🤖 / ✍ who translates, Finish the rest, the style note: named before the {action} route (same handler)
    r.add_post("/api/projects/{id}/{action:who|finish|style_note}", action)
    r.add_post("/api/projects/{id}/{action:letter}", action)   # 🤖 the agent's own lettering: the same way
    r.add_post("/api/projects/{id}/{action}", action)
    r.add_get("/api/agent/presence", agent_presence)
    r.add_get("/api/favorites", fav_get)
    r.add_post("/api/favorites", fav_set)
    r.add_post("/api/favorites/order", fav_order)
    r.add_get("/api/orders", orders_get)
    r.add_post("/api/orders", orders_set)
    r.add_get("/api/settings", settings_get)
    r.add_put("/api/settings", settings_put)
    r.add_get("/api/llm", llm_get)
    r.add_post("/api/llm/stop", llm_stop)
    r.add_get("/api/events", events)

    # ------------------------------------------------------------ the shipped fonts (the page's @font-face rules)
    async def font_file(request):
        name = os.path.basename(request.match_info["name"])
        if name not in {f["file"] for f in lettering_fonts.faces()}:
            raise web.HTTPNotFound()
        # the type is said here: the library's own guess for a font file was application/octet-stream
        kind = {".ttf": "font/ttf", ".otf": "font/otf", ".ttc": "font/collection", ".woff2": "font/woff2",
                ".woff": "font/woff"}.get(os.path.splitext(name)[1].lower(), "application/octet-stream")
        return web.FileResponse(os.path.join(lettering_fonts.APP_FONTS, name),
                                headers={"Cache-Control": "public, max-age=604800", "Content-Type": kind})

    r.add_get("/fonts/{name}", font_file)

    # ------------------------------------------------------------ the page
    if os.path.isdir(WEB_DIR):
        async def index(request):
            p = os.path.join(WEB_DIR, "index.html")
            if not os.path.isfile(p):
                raise web.HTTPNotFound()
            return web.FileResponse(p, headers=NO_CACHE)
        r.add_get("/", index)
        static = os.path.join(WEB_DIR, "static")
        r.add_static("/static/", static if os.path.isdir(static) else WEB_DIR)
    return app


# a proxy in front of the app (on this machine too) names the real caller in one of these: then the peer's address says
# nothing about who asks
PROXY_HEADERS = ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP", "X-Client-IP", "CF-Connecting-IP")


def install_folder(cfg, request):
    """The folder this app is installed in (config.REPO), for GET /api/info `folder`: ⚙ Settings → Agent connection
    (web/who.js) fills it into the agent's ready sentence and the per-app lines, so nobody types /path/to/. A file path
    of this machine, so it is told only to this machine or behind the access key:
    - `server.token` set: the auth middleware has already refused every /api call without it, so the caller holds the
      key: told;
    - no token: only when the connection's peer is a loopback address (127.0.0.0/8, ::1, an IPv4-mapped one) AND the
      request carries no proxy header (PROXY_HEADERS: a proxy on this machine would make every caller look local).
      A listener on 0.0.0.0 or a LAN name (server.hosts) therefore never tells it to another machine.
    -> the folder, or None (the field is left out)."""
    if str((cfg.get("server") or {}).get("token") or ""):
        return config.REPO
    if any(h in request.headers for h in PROXY_HEADERS):
        return None
    peer = request.transport.get_extra_info("peername") if request.transport else None
    host = peer[0] if isinstance(peer, tuple) and peer else None
    try:
        ip = ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return None   # (no address: a Unix socket or a test transport; not known to be this machine)
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return config.REPO if ip.is_loopback else None


def _cors_middleware(cfg):
    """`server.cors_origins`: a page hosted on another origin may call this service (its `<meta name="transapp-api">`
    names it). Answers the browser's preflight itself (no token needed for it) and adds the headers to every reply."""
    allowed = {str(o).rstrip("/") for o in (cfg.get("server") or {}).get("cors_origins") or []}

    @web.middleware
    async def cors(request, handler):
        origin = request.headers.get("Origin", "")
        if not origin or not ("*" in allowed or origin.rstrip("/") in allowed):
            return await handler(request)
        hdrs = {"Access-Control-Allow-Origin": origin, "Vary": "Origin",
                "Access-Control-Expose-Headers": "Content-Disposition, X-Willtoon-Png"}
        if request.method == "OPTIONS" and request.headers.get("Access-Control-Request-Method"):
            return web.Response(status=204, headers={
                **hdrs, "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": request.headers.get("Access-Control-Request-Headers") or "Authorization, Content-Type",
                "Access-Control-Max-Age": "600"})
        request["cors"] = hdrs   # a streamed reply (events) sends its headers itself, before this middleware sees it
        try:
            resp = await handler(request)
        except web.HTTPException as e:
            e.headers.update(hdrs)
            raise
        if not resp.prepared:
            resp.headers.update(hdrs)
        return resp

    return cors


def _split_host(value, default_port):
    """"name[:port]" / "[v6]:port" -> (lower-case name, port) or (None, None) when malformed."""
    v = str(value or "").strip().lower()
    if v.startswith("["):
        end = v.find("]")
        if end < 0:
            return None, None
        name, rest = v[1:end], v[end + 1:]
    else:
        name, sep, port = v.partition(":")
        rest = ":" + port if sep else ""
    if not name:
        return None, None
    if not rest:
        return name, default_port
    if rest[:1] != ":" or not PORT_EXP.fullmatch(rest[1:]):
        return None, None
    return name, int(rest[1:])


def _guard_middleware(cfg):
    """Only the app's own page and the programs of this machine reach the API (`/api/*`, the event stream included).
    - Host: 127.0.0.1, localhost or [::1] with the port the server listens on, the configured host:port, or a name in
      `server.hosts`; else 421 `bad_host`. Without it a site whose name its owner points at 127.0.0.1 (DNS rebinding)
      would be same-origin with the API and could read and change every project.
    - Origin: a request that changes something (not GET / HEAD / OPTIONS) and carries an Origin must come from this
      server's own origin (a host as above, http or https) or from `server.cors_origins`; one the browser marks
      `Sec-Fetch-Site: cross-site` only from `server.cors_origins`; else 403 `bad_origin`. This stops a form or a script
      on any other site the user visits from making, stopping or deleting projects. Browsers always send Origin on such
      requests; a request without one comes from a program (the agent bridge, curl, the tests) and passes.
    The page and its static files hold no data and are served under any Host. Also answers `ApiError` (`_json`)."""
    s = cfg.get("server") or {}
    allowed = {str(o).rstrip("/") for o in s.get("cors_origins") or []}
    listed = {_split_host(h, None) for h in s.get("hosts") or []}   # (name, port or None = any port)
    own_name, own_port = str(s.get("host") or "").strip().lower(), int(s.get("port") or 0)
    local = {"127.0.0.1", "localhost", "::1"}

    def host_ok(value, default_port, request):
        name, port = _split_host(value, default_port)
        if name is None:
            return False
        if (name, None) in listed or (name, port) in listed:
            return True   # a name the user listed (without a port: any port)
        ports = {own_port}
        sock = request.transport.get_extra_info("sockname") if request.transport else None
        if isinstance(sock, tuple) and len(sock) >= 2:
            ports.add(int(sock[1]))   # the port really listened on (the configured one may be 0 = any free port)
        return port in ports and (name in local or name == own_name)

    def origin_ok(origin, request):
        try:
            u = urllib.parse.urlsplit(origin)
        except ValueError:   # e.g. "http://[::1" (a broken IPv6 address)
            return False
        return u.scheme in ("http", "https") and not u.path.strip("/") and \
            host_ok(u.netloc, 443 if u.scheme == "https" else 80, request)

    def refuse(status, code, message):
        return web.json_response({"error": message, "code": code}, status=status)

    @web.middleware
    async def guard(request, handler):
        if not request.path.startswith("/api"):
            return await handler(request)
        if not host_ok(request.headers.get("Host", ""), 80, request):
            return refuse(421, "bad_host", "this address is not one of this app's: add its name to server.hosts in config.toml")
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            in_cors = origin is not None and ("*" in allowed or origin.rstrip("/") in allowed)
            cross = request.headers.get("Sec-Fetch-Site", "").strip().lower() == "cross-site"
            if (origin is not None and not in_cors and not origin_ok(origin, request)) or (cross and not in_cors):
                return refuse(403, "bad_origin", "requests from another site are refused: add it to server.cors_origins in config.toml")
        try:
            return await handler(request)
        except ApiError as e:
            return refuse(e.status, e.code, str(e))
        except (web.HTTPException, asyncio.CancelledError):
            raise     # aiohttp's own answers (404 / 405 / 413 …) and a cancelled request keep their way out
        except OSError as e:
            # a client that closed the connection (ConnectionResetError, BrokenPipeError): the reply is gone, so there is
            # no second answer to write — and a streamed reply already prepared must not be answered again
            if request.get(_STREAMED) or isinstance(e, (ConnectionResetError, BrokenPipeError, asyncio.CancelledError)):
                raise
            log.exception("an unexpected file error on %s %s", request.method, request.path)
            return refuse(500, "server_error", SERVER_ERROR)
        except Exception:     # noqa: BLE001 - the whole point: an unexpected error answers JSON, never bare HTML
            if request.get(_STREAMED):
                raise     # the stream's own headers are out already: answering here would write a second reply
            log.exception("an unexpected error on %s %s", request.method, request.path)
            return refuse(500, "server_error", SERVER_ERROR)

    return guard


def _auth_middleware(cfg, tickets=None):
    """With `server.token` set, every /api call needs "Authorization: Bearer <token>"; no route takes the token from the
    address. The one exception: `GET /api/projects/{id}/download?ticket=…` with a one-time ticket of `tickets`
    (`POST …/download-ticket`, header-authenticated)."""
    token = str((cfg.get("server") or {}).get("token") or "")
    upload_mb = f"{float((cfg.get('limits') or {}).get('max_upload_mb') or 600):g}"   # as make_app's client_max_size

    @web.middleware
    async def auth(request, handler):
        if token and request.path.startswith("/api"):
            got = ""
            h = request.headers.get("Authorization", "")
            if h.startswith("Bearer "):
                got = h[7:].strip()
            # the target is worked out first, by the route's own reading (download_kind), and a what / format the route
            # does not serve is NOT a target: such a request gets the 401 and its ticket is not used up, so a ticket is
            # only ever used up by a download the route serves
            target = ""
            if not got and tickets is not None and request.method == "GET" and "ticket" in request.query \
                    and DOWNLOAD_PATH.match(request.path) is not None:
                try:
                    target = download_target(request.path, request)
                except ValueError:
                    target = ""
            ticket_ok = bool(target) and tickets.use(request.query["ticket"], target)
            # (bytes that never fail to encode: a header byte that is not UTF-8 gets 401, not 500)
            if not ticket_ok and not hmac.compare_digest(got.encode("utf-8", "surrogatepass"), token.encode("utf-8", "surrogatepass")):
                return web.json_response({"error": "a valid token is needed (Authorization: Bearer <token>)"}, status=401)
        if not request.path.startswith("/api"):
            return await handler(request)
        try:
            return await handler(request)
        except web.HTTPException as e:   # every /api error is {"error": …} (CONTRACT §5), also 404 / 405 / 413
            if e.status < 400:
                raise
            if e.status == 413:   # a fixed sentence with the limit (web/i18n.js translates it), not aiohttp's own words;
                # client_max_size holds for each part of a multipart upload, i.e. per file
                return web.json_response({"error": f"a file is too big: at most {upload_mb} MB per file"}, status=413)
            return web.json_response({"error": e.reason or "error"}, status=e.status)
        except HttpProcessingError:   # a malformed part of the body, e.g. a control character in a file name
            return web.json_response({"error": "a malformed request: a part's headers could not be read"}, status=400)
        except RecursionError:   # JSON nested too deeply, read by a route itself
            return web.json_response({"error": "the JSON is nested too deeply"}, status=400)

    return auth


def run(cfg):
    s = cfg.get("server") or {}
    app = make_app(cfg)
    print(f"[transapp] http://{s.get('host', '127.0.0.1')}:{s.get('port', 8190)}/")
    web.run_app(app, host=s.get("host", "127.0.0.1"), port=int(s.get("port", 8190)), print=None)
