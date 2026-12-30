# SPDX-License-Identifier: AGPL-3.0-only
"""One command for everything the local app needs: every model, font and program file in tools/models.json, downloaded into
the places the app reads them, each checked against its SHA-256; then the other needs (Python packages, the NVIDIA driver,
a CUDA build of torch, llama-server, pdftoppm), each missing one with the exact command that fixes it.

    python tools/install.py              download what is missing (resumes a broken download), check, report
    python tools/install.py --check      check only (hash every file), download nothing, change nothing
    python tools/install.py --list       what would be fetched: size, licence, the model's page (no hashing)
    python tools/install.py --deps       also make a Python environment in .venv and install the app's packages into it
    python tools/install.py --only lama  only these names (or kinds: model, font, program); repeatable
    options: --dest <models folder>  --fonts <fonts folder>  --config <config.toml>  --no-config  --quick  --dry-run

Python standard library only, Python 3.10 or newer (with --deps: 3.12, 3.13 or 3.14), Linux and Windows. The places:
`[paths] models` and `[paths] fonts` of config.toml (transapp/config.py; default <repo>/models and <repo>/fonts); the translator's files and llama-server are
written into config.toml's `[llm]` lines when those are empty (a new config.toml is made from config.example.toml).
A download goes to `<file>.part` first and is renamed only after its size and SHA-256 match: an interrupted run continues
where it stopped (HTTP range); a file with the wrong hash is refused and reported. Licences: as their sources state them
(tools/models.json, THIRD_PARTY.md).
"""
import argparse
import hashlib
import http.client
import importlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
MANIFEST = os.path.join(REPO, "tools", "models.json")
UA = "willtoon-installer/1 (python urllib)"
CHUNK = 1 << 20
TIMEOUT = 60
# The Pythons the packages below exist ready-made for: numpy 2.5 begins at 3.12, onnxruntime and torch end at 3.14 (a newer
# Python has no wheel of them, and pip fails). install.sh, bootstrap.sh and the Windows files name the same versions
# (tests/test_install.py). torchvision leaves out 3.14.1.
PY_MIN, PY_MAX, PY_NOT = (3, 12), (3, 14), (3, 14, 1)
PY_WORDS = "Python 3.12, 3.13 or 3.14"
# The Python packages, the same versions as the hosted GPU job (without its two hosted-only
# packages).
TORCH_INDEX = "https://download.pytorch.org/whl/cu130"
TORCH_PIP = ["torch==2.14.1", "torchvision==0.29.1"]
APP_PIP = ["aiohttp==3.14.5", "pillow==12.3.0", "libarchive-c==5.3", "numpy==2.5.2", "transformers==5.20.1",
           "safetensors==0.8.0",
           "rfdetr==1.7.0", "supervision==0.28.0", "onnxruntime==1.32.0", "opencv-python-headless==5.1.0.95",
           "pyyaml==6.0.3", "jaconv==0.5.0", "fugashi==1.5.2", "unidic-lite==1.0.8", "sentencepiece==0.2.2",
           "fonttools==4.68.0", "psd-tools==1.27.0"]
# APP-ONLY: the packages the local app imports but the hosted GPU job does not. The layered PSD / PSB export
# (transapp/psdout.py) runs in the local app's server only — the hosted service has no download route, so its GPU job
# never writes a PSD: PhotoshopAPI writes the file (psd-tools, in APP_PIP for the PSD / PSB uploads, reads it back for the
# merged composite). `--deps` installs it for the app anyway (APP_PIP + APP_ONLY_PIP), so a .psd download works on a normal
# install; the hosted path for the pro exports is still open, and if it ever lands it moves into the hosted job's list.
APP_ONLY_PIP = ["photoshopapi==0.9.1"]
# psd_tools: the decode process of PSD / PSB uploads (pageimport.py) and the PSD export's read-back; photoshopapi: the export
SERVER_MODULES = ["aiohttp", "PIL", "photoshopapi", "psd_tools"]
WORKER_MODULES = ["torch", "torchvision", "rfdetr", "transformers", "safetensors", "onnxruntime", "cv2", "numpy",
                  "supervision", "yaml", "jaconv", "fugashi", "unidic_lite", "sentencepiece", "fontTools", "PIL"]
# The system fonts the worker falls back to for characters a chosen font lacks (transapp/worker/fonts.py FALLBACK): the
# Korean one is shipped in fonts/ (Nanum Gothic, all 11,172 syllables); the others are fonts of the machine, looked up after
# the app's own fonts folder in the same folders as worker/fonts.py SYSTEM_DIRS (Linux, Windows, macOS; those that exist).
# The Spanish / Portuguese / German targets use the same Lato face (a name may print Ā or Ğ, which the comic face lacks).
# A language missing here has no system fallback to look for: the Russian face and both Chinese faces are shipped in fonts/
# (ru_comic, zhs_round, zht_round), and their shipped face is what letters them.
# Every language also has a shipped face after this one (fonts.SHIPPED: ja_antique, en_comic, …), and the Latin targets one
# more after that (fonts.LATIN_EXTRA: ru_comic): the shipped Latin comic face (Comic Neue) lacks Ā Ğ ğ İ, so a line with one
# is lettered whole in Balsamiq Sans; the shipped Japanese one (GenEi Antique) draws all 6,879 characters of JIS X 0208.
FALLBACK_FONTS = {"Korean": "NanumGothic-Bold.ttf", "Japanese": "NotoSansCJK-Bold.ttc", "English": "Lato-Bold.ttf"}
SYSTEM_FONT_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.local/share/fonts"),
                    os.path.expanduser("~/.fonts"), os.path.join(os.environ.get("WINDIR") or "C:\\Windows", "Fonts"),
                    *([os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts")]
                      if os.environ.get("LOCALAPPDATA") else []),
                    "/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts"))


def log(*a):
    print(*a, flush=True)


def human(n):
    for unit, div in (("GB", 1e9), ("MB", 1e6), ("kB", 1e3)):
        if n >= div:
            return f"{n / div:.2f} {unit}" if unit == "GB" else f"{n / div:.1f} {unit}"
    return f"{n} B"


def platform_key():
    m = platform.machine().lower()
    arch = "x64" if m in ("x86_64", "amd64") else "arm64" if m in ("arm64", "aarch64") else m
    osn = "windows" if sys.platform.startswith("win") else "linux" if sys.platform.startswith("linux") else sys.platform
    return f"{osn}-{arch}"


# ------------------------------------------------------------------ config (the places the app reads)
def load_config(path):
    """-> (config dict, the config file's path). transapp.config when this Python has tomllib (3.11+), else the defaults
    plus the TRANSAPP_PATHS_* / TRANSAPP_LLM_* environment variables."""
    try:
        sys.path.insert(0, REPO)
        from transapp import config as appcfg   # noqa: PLC0415 (standard library only)
        cfg = appcfg.load(path, secrets=False)   # the installer needs no token or key
    except ImportError:
        cfg = {"paths": {"models": os.path.join(REPO, "models"), "fonts": os.path.join(REPO, "fonts"), "worker_python": ""},
               "llm": {"mode": "managed", "server_bin": "", "model_file": "", "mmproj_file": "", "lib_dir": ""}}
        for sec, keys in cfg.items():
            for k in keys:
                v = os.environ.get(f"TRANSAPP_{sec}_{k}".upper())
                if v is not None:
                    keys[k] = v
    finally:
        if sys.path and sys.path[0] == REPO:
            sys.path.pop(0)
    return cfg, path or os.environ.get("TRANSAPP_CONFIG") or os.path.join(REPO, "config.toml")


class Ctx:
    def __init__(self, a):
        self.cfg, self.config_path = load_config(a.config)
        p = self.cfg.get("paths") or {}
        self.models = os.path.abspath(a.dest or p.get("models") or os.path.join(REPO, "models"))
        self.fonts = os.path.abspath(a.fonts or p.get("fonts") or os.path.join(REPO, "fonts"))
        self.llm = self.cfg.get("llm") or {}
        self.platform = a.platform or platform_key()

    def path(self, rel):
        """A manifest `dest` -> the real path: models/… under [paths] models, fonts/… under [paths] fonts."""
        head, _, rest = rel.partition("/")
        base = {"models": self.models, "fonts": self.fonts}.get(head)
        if base is None or not rest or ".." in rest.split("/"):
            raise ValueError(f"bad dest in the manifest: {rel}")
        # the finder's staging folders are real paths: an entry's extract_to is pointed at them while it is unpacked there
        # (the published list only ever names finder-stock/ itself, so nothing else may use the finder-stock. prefix)
        if rest.startswith("llama.cpp/finder-stock.") and not rest.startswith(
                ("llama.cpp/finder-stock.new", "llama.cpp/finder-stock.old")):
            raise ValueError(f"bad dest in the manifest: {rel}")
        return os.path.join(base, *rest.split("/"))

    def configured(self, key):
        """The value of a `<section>.<key>` line of config.toml, `llm.<key>` or `finder.<key>` ("" = not set). A relative
        finder path is under [paths] models (transapp/config.py finder_section)."""
        sec, _, k = key.partition(".")
        if sec == "finder":
            v = str((self.cfg.get("finder") or {}).get(k) or "")
            return v if not v or os.path.isabs(v) else os.path.join(self.models, v)
        return str(self.llm.get(k) or "")


# ------------------------------------------------------------------ files
def sha256_of(path, label=""):
    h, size, done, t0 = hashlib.sha256(), os.path.getsize(path), 0, time.time()
    show = size > 200_000_000 and sys.stderr.isatty()
    if size > 200_000_000 and not show:
        log(f"   checking {label} ({human(size)})")
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK * 8)
            if not b:
                break
            h.update(b)
            done += len(b)
            if show and time.time() - t0 > 1:
                t0 = time.time()
                sys.stderr.write(f"\r   checking {label}: {100 * done // size} %   ")
                sys.stderr.flush()
    if show:
        sys.stderr.write("\r" + " " * 70 + "\r")
    return h.hexdigest()


# A program's manifest hash is its ARCHIVE's; the unpacked llama-server has none in the list. So the installer records the
# server's own hash in installed.json when it puts it there, and --check compares the file with that record:
# a truncated or replaced llama-server kept its stamp and passed as "have".
SERVER_SHA_KEY = "server_sha256"


def server_changed(server, stamp):
    """-> a plain note when `server` is not the file the stamp recorded, else "" (also "" for a stamp written before the
    record existed: nothing to compare with)."""
    want = (stamp or {}).get(SERVER_SHA_KEY)
    if not want or sha256_of(server, "llama-server") == want:
        return ""
    return "llama-server is not the file that was installed (damaged or replaced): delete its folder and run the installer again"


def stamp_server_sha(ctx, stamp, where=None):
    server = find_server_bin(ctx, where or FINDER_STOCK_DIR)
    if server:
        stamp[SERVER_SHA_KEY] = sha256_of(server, "llama-server")
    return stamp


class Progress:
    def __init__(self, label, total, start):
        self.label, self.total, self.done, self.start = label, total or 0, start, start
        self.t0 = self.t_last = time.time()
        self.tty = sys.stderr.isatty()
        self.next_pct = 10

    def add(self, n):
        self.done += n
        now = time.time()
        if self.tty and now - self.t_last >= 0.5:
            self.t_last = now
            sys.stderr.write("\r   " + self.line(now) + "   ")
            sys.stderr.flush()
        elif not self.tty and self.total and 100 * self.done // self.total >= self.next_pct:
            self.next_pct = 100 * self.done // self.total // 10 * 10 + 10
            log("   " + self.line(now))

    def line(self, now):
        speed = (self.done - self.start) / max(now - self.t0, 1e-6)
        pct = f"{100 * self.done / self.total:5.1f} %" if self.total else ""
        return f"{self.label}: {pct} {human(self.done)} / {human(self.total)}  {human(speed)}/s"

    def end(self):
        if self.tty:
            sys.stderr.write("\r" + " " * 90 + "\r")
            sys.stderr.flush()


def download(url, part, size, label):
    """url -> `part` (resumed from its current length with an HTTP range; a server that ignores the range sends the whole
    file and the part starts over). -> True once the part has `size` bytes. Network errors are retried."""
    attempts = int(os.environ.get("TRANSAPP_INSTALL_ATTEMPTS") or 6)
    wait = float(os.environ.get("TRANSAPP_INSTALL_RETRY_WAIT") or 2)
    os.makedirs(os.path.dirname(part), exist_ok=True)
    for attempt in range(attempts):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if size and have > size:
            os.remove(part)
            have = 0
        if size and have == size:
            return True
        headers = {"User-Agent": UA}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT) as r:
                if have and (r.getcode() or 200) != 206:   # the whole file came (file:// or no range support)
                    have = 0
                if have:
                    log(f"   {label}: continuing at {human(have)}")
                prog = Progress(label, size, have)
                room = size - have if size else None   # a server that sends more than the list says is cut off there
                with open(part, "ab" if have else "wb") as f:
                    while room is None or room >= 0:
                        b = r.read(CHUNK)
                        if not b:
                            break
                        f.write(b)
                        prog.add(len(b))
                        if room is not None:
                            room -= len(b)
                prog.end()
            got = os.path.getsize(part)
            if not size or got == size:
                return True
            if got > size:
                os.remove(part)
            log(f"   {label}: {human(got)} of {human(size)} arrived; trying again")
        except urllib.error.HTTPError as e:
            if e.code == 416 and have and size and have == size:
                return True
            if e.code == 416:
                os.remove(part)
            elif e.code in (401, 403, 404, 410):
                log(f"   {label}: the server answered {e.code} for {url}")
                return False
            else:
                log(f"   {label}: HTTP {e.code}; trying again ({attempt + 1}/{attempts})")
        except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as e:
            log(f"   {label}: {e.__class__.__name__}: {e}; trying again ({attempt + 1}/{attempts})")
        time.sleep(min(wait * 2 ** attempt, 60))
    return False


def safe_join(root, name):
    p = os.path.abspath(os.path.join(root, name))
    if os.path.commonpath([p, os.path.abspath(root)]) != os.path.abspath(root):
        raise ValueError(f"unsafe path in the archive: {name}")
    return p


def extract_member(zpath, member, out_part, limit=0):
    """One file out of a zip (by its full name, else by its base name) -> out_part. With a limit (the size the list
    gives), a member the zip's directory calls longer is refused before anything is written, and the copy itself stops
    one byte past the limit, so a wrong archive cannot fill the disk before the hash check."""
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        name = member if member in names else next((n for n in names if n.rsplit("/", 1)[-1] == member.rsplit("/", 1)[-1]), None)
        if name is None:
            raise ValueError(f"{member} is not in the archive")
        if limit and z.getinfo(name).file_size > limit:
            raise ValueError(f"{member} is larger than the list says")
        with z.open(name) as src, open(out_part, "wb") as dst:
            left = limit + 1 if limit else None
            while left is None or left > 0:
                b = src.read(CHUNK if left is None else min(CHUNK, left))
                if not b:
                    break
                dst.write(b)
                if left is not None:
                    left -= len(b)


def extract_all(apath, kind, root, flat=False):
    """A whole archive into root (flat = every file's base name directly in root). Paths outside root are refused."""
    os.makedirs(root, exist_ok=True)
    if kind == "zip":
        with zipfile.ZipFile(apath) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                dst = safe_join(root, os.path.basename(info.filename) if flat else info.filename)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(info) as s, open(dst, "wb") as d:
                    shutil.copyfileobj(s, d, CHUNK)
    else:
        with tarfile.open(apath, "r:*") as t:
            for m in t.getmembers():
                if not (m.isfile() or m.issym() or m.isdir()):
                    continue
                name = os.path.basename(m.name) if flat else m.name
                dst = safe_join(root, name)
                if m.isdir():
                    os.makedirs(dst, exist_ok=True)
                elif m.issym():
                    if os.path.isabs(m.linkname) or ".." in m.linkname.split("/"):
                        continue
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    if os.path.lexists(dst):
                        os.remove(dst)
                    os.symlink(m.linkname, dst)
                else:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with t.extractfile(m) as s, open(dst, "wb") as d:
                        shutil.copyfileobj(s, d, CHUNK)
                    os.chmod(dst, 0o755 if m.mode & 0o111 else 0o644)


def find_server(root):
    for d, _dirs, files in os.walk(root):
        for n in ("llama-server", "llama-server.exe"):
            if n in files:
                return os.path.join(d, n)
    return None


# ------------------------------------------------------------------ the items
class Item:
    def __init__(self, e, ctx):
        self.e, self.ctx = e, ctx
        self.name, self.kind = e["name"], e.get("kind", "model")
        self.file = e["dest"].rsplit("/", 1)[-1]
        self.dest = ctx.path(e["dest"])                     # where a download goes
        self.key = e.get("config_key", "")
        conf = ctx.configured(self.key) if self.key else ""
        self.read_path = conf or self.dest                  # where the app reads it now
        self.state, self.note = "?", ""

    def where(self):
        return self.read_path

    def check(self, quick=False):
        e = self.e
        if self.key.startswith("llm.") and str(self.ctx.llm.get("mode") or "managed") == "external":
            self.state, self.note = "not needed", "llm.mode = external"
            return self.state
        if self.kind == "program":
            return self.check_program()
        p = self.read_path
        if not os.path.isfile(p) and p != self.dest and os.path.isfile(self.dest):
            p = self.read_path = self.dest   # config.toml names a file that is gone; the installed one is checked
        if not os.path.isfile(p) and e.get("optional"):
            # 🔍 an optional file (the text finder's models): its absence is no fault; the app reads those pages the usual
            # way. With no url yet it is put in place by hand
            self.state, self.note = "optional", e["optional"]
            return self.state
        if not os.path.isfile(p):
            # a shipped-only entry (no url) is in the same state as a missing download, so --check counts it as missing;
            # the note says where it comes from, so the row and the count line are not read as "fetch me"
            self.state = "missing"
            if not e.get("url"):
                self.note = "shipped only: " + (e.get("shipped_only") or "comes with the app in fonts/")
            return self.state
        if os.path.getsize(p) != e["size"]:
            bad = "wrong size"
        elif quick:
            self.state, self.note = "have", "size only"
            return self.state
        elif sha256_of(p, self.file) != e["sha256"]:
            bad = "wrong hash"
        else:
            self.state = "have"
            return self.state
        if self.key and p != self.dest:   # a file of the user's own choice in config.toml: theirs to pick
            self.state, self.note = "configured", f"another file than the manifest's ({bad})"
        else:
            self.state = "wrong hash"
            self.note = "" if bad == "wrong hash" else bad
        return self.state

    def stamp_path(self):
        return os.path.join(self.ctx.path(self.e["archive"]["extract_to"]), "installed.json")

    def check_program(self):
        if self.e.get("optional"):
            # 🔍 an optional program (the finder's own llama.cpp): its absence is no fault, and the finder's build is
            # chosen and installed after the other files (install_finder), not here
            # every finder build ends up in finder-stock/ (stage + swap), whatever folder its manifest row names; its stamp
            # names the main archive it came from ("asset" = the url's file name), and the CUDA runtime archive beside it
            # belongs to that build (a compiled build has no asset row here; the finder section says it is in place)
            server = find_server_bin(self.ctx)
            fstamp = finder_stamp(self.ctx)
            beside = (self.e.get("archive") or {}).get("role") == "beside"
            asset = (self.e.get("url") or "").rsplit("/", 1)[-1]
            mine = bool(asset) and (fstamp.get("asset") == asset
                                    or (beside and fstamp.get("kind") == "cuda" and bool(fstamp.get("asset"))))
            if server and mine:
                self.state, self.read_path = "have", server
                changed = "" if beside else server_changed(server, fstamp)
                if changed:
                    self.state, self.note = "wrong hash", changed
            else:
                self.state, self.note = "optional", self.e["optional"]
            return self.state
        conf = self.ctx.configured(self.key)
        if conf and os.path.isfile(conf):
            self.state, self.note, self.read_path = "configured", "llm.server_bin in config.toml", conf
            return self.state
        try:
            with open(self.stamp_path(), encoding="utf-8") as f:
                stamp = json.load(f)
        except (OSError, ValueError):
            stamp = {}
        server = find_server(self.ctx.path(self.e["archive"]["extract_to"]))
        if server and stamp.get(self.file) == self.e["sha256"]:
            self.state, self.read_path = "have", server
            changed = server_changed(server, stamp)
            if changed:
                self.state, self.note = "wrong hash", changed
        else:
            self.state = "missing"
        return self.state


def select(manifest, ctx, only):
    items = []
    # "optional": the 🔍 text finder's files (models/qwen4/…): not needed to translate, never counted as missing; no
    # download source yet (put them in place by hand), see config.example.toml [finder]
    for e in manifest["files"] + [dict(o, optional=o.get("optional") or "optional") for o in manifest.get("optional", [])]:
        if e.get("platform") and e["platform"] != ctx.platform:
            continue
        if only and not ({e["name"], e.get("kind", "model")} & set(only)):
            continue
        items.append(Item(e, ctx))
    return items


def table(items, title):
    log(f"\n{title}")
    rows = [("STATE", "NAME", "FILE", "SIZE", "WHERE")]
    for it in items:
        st = it.state + (f" ({it.note})" if it.note and it.state != "optional" else "")
        rows.append((st, it.name, it.file, human(it.e["size"]), it.where()))
    w = [max(len(r[i]) for r in rows) for i in range(4)]
    for r in rows:
        log("  " + "  ".join(r[i].ljust(w[i]) for i in range(4)) + "  " + r[4])
    # an optional file's note is a whole sentence: once below the table, or it makes every line wider than a terminal
    notes = {}
    for it in items:
        if it.note and it.state == "optional":
            notes.setdefault(it.note, []).append(it.file)
    for note, names in notes.items():
        log(f"  optional ({names[0]}{f' and {len(names) - 1} more' if len(names) > 1 else ''}): {note}")
    count = {}
    for it in items:
        count[it.state] = count.get(it.state, 0) + 1
    log("  " + ", ".join(f"{v} {k}" for k, v in sorted(count.items())))
    return count


# ------------------------------------------------------------------ installing
def free_bytes(path):
    p = os.path.abspath(path)
    while not os.path.exists(p):
        p = os.path.dirname(p)
    return shutil.disk_usage(p).free


def install_item(it):
    """Download, check and put one missing item in place. -> "have" or a failure state."""
    e = it.e
    arch = e.get("archive")
    label = it.file
    if not e.get("url"):
        # a shipped-only entry: the app carries the file in fonts/ (deploy copies that folder), and no public source
        # serves it in a form this installer reads. Saying so beats a KeyError; get the file back with the app's own copy.
        it.note = e.get("shipped_only") or "comes with the app in fonts/; no download source"
        return "shipped only"
    if it.kind == "program":
        part = it.dest + ".part"
        if not download(e["url"], part, e["size"], label):
            return "failed"
        if sha256_of(part, label) != e["sha256"]:
            os.remove(part)
            it.note = "wrong hash: refused and deleted"
            return "wrong hash"
        root = it.ctx.path(arch["extract_to"])
        if arch.get("role") == "beside":   # DLLs that must sit next to llama-server.exe
            server = find_server(root)
            extract_all(part, arch["type"], os.path.dirname(server) if server else root, flat=True)
        else:
            extract_all(part, arch["type"], root)
        os.remove(part)
        stamp = {}
        try:
            with open(it.stamp_path(), encoding="utf-8") as f:
                stamp = json.load(f)
        except (OSError, ValueError):
            pass
        stamp[it.file] = e["sha256"]
        server = find_server(root)
        if server:   # what --check compares the file with later (the archive's hash says nothing about it)
            stamp[SERVER_SHA_KEY] = sha256_of(server, "llama-server")
        with open(it.stamp_path(), "w", encoding="utf-8") as f:
            json.dump(stamp, f, indent=1)
        return "have"
    os.makedirs(os.path.dirname(it.dest), exist_ok=True)
    part = it.dest + ".part"
    if arch:   # the file is one member of a zip (the zip itself has no published hash: the member is checked)
        if not arch.get("size"):   # no size = no limit on what a mirror could send
            it.note = "the list gives no size for the archive: not fetched"
            return "failed"
        zpart = os.path.join(os.path.dirname(it.dest), e["url"].rsplit("/", 1)[-1] + ".part")
        if not download(e["url"], zpart, arch["size"], e["url"].rsplit("/", 1)[-1]):
            return "failed"
        try:
            extract_member(zpart, arch["member"], part, e["size"])
        except (ValueError, zipfile.BadZipFile) as ex:
            os.remove(zpart)
            it.note = f"archive unusable ({ex}): deleted"
            return "failed"
        os.remove(zpart)
    elif not download(e["url"], part, e["size"], label):
        return "failed"
    if os.path.getsize(part) != e["size"] or sha256_of(part, label) != e["sha256"]:
        os.remove(part)
        it.note = "wrong hash: refused and deleted"
        return "wrong hash"
    os.replace(part, it.dest)
    it.read_path = it.dest
    return "have"


def gpu_info():
    """-> [(name, MiB)] from nvidia-smi, [] without it (a query only)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=30)
        out = []
        for line in r.stdout.strip().splitlines():
            parts = [x.strip() for x in line.split(",")]
            if len(parts) >= 3:
                out.append((parts[0], int(float(parts[1])), parts[2]))
        return out
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def toml_str(s):
    return json.dumps(s, ensure_ascii=False)


def update_config(path, values, small_card, dry):
    """Write llm.<key> = value into config.toml where that line is empty (or names a file that is not there). A missing
    config.toml is made from config.example.toml. small_card: the example's own args line gives way to the one for a card
    under 20 GB. -> the list of changed keys. Lines set by the user are never changed."""
    new = not os.path.isfile(path)
    example = os.path.join(REPO, "config.example.toml")
    example = open(example, encoding="utf-8").read() if os.path.isfile(example) else "[llm]\n"
    if new:
        text = example
    else:
        text = open(path, encoding="utf-8").read()
    lines, sec, changed, seen = text.splitlines(True), "", [], set()
    for i, line in enumerate(lines):
        m = re.match(r"\s*\[([^\]]+)\]", line)
        if m:
            sec = m.group(1).strip()
            continue
        if sec != "llm":
            continue
        m = re.match(r'(\s*)([a-z_]+)(\s*=\s*)"((?:[^"\\]|\\.)*)"(.*)$', line.rstrip("\r\n"))
        if not m or m.group(2) not in values:
            # the whole line, its comment too: somebody who wrote one of their own keeps it
            if small_card and line.startswith('args = ["-ngl", "99"]') and line.rstrip() in map(str.rstrip, example.splitlines()):
                lines[i] = 'args = ["-ngl", "99", "--n-cpu-moe", "17"]   # set by tools/install.py for a card under 20 GB\n'
                changed.append("args")
            continue
        key, old = m.group(2), m.group(4)
        seen.add(key)
        try:
            old_val = json.loads('"' + old + '"')
        except ValueError:
            old_val = old
        if old_val == values[key] or (old_val and os.path.exists(old_val)):
            continue
        lines[i] = f"{m.group(1)}{key}{m.group(3)}{toml_str(values[key])}{m.group(5)}\n"
        changed.append(key)
    missing = [k for k in values if k not in seen]
    if missing:   # no such line: add them at the end of [llm] (or a new [llm] at the end)
        add = "".join(f"{k} = {toml_str(values[k])}\n" for k in missing)
        idx = next((i for i, ln in enumerate(lines) if re.match(r"\s*\[llm\]", ln)), None)
        if idx is None:
            lines.append(("\n" if lines and not lines[-1].endswith("\n") else "") + "\n[llm]\n" + add)
        else:
            j = idx + 1
            while j < len(lines) and not re.match(r"\s*\[", lines[j]):
                j += 1
            lines.insert(j, add)
        changed += missing
    if changed and not dry:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        os.replace(tmp, path)
    return changed, new


# The open-source finder is STOCK ONLY: the trimmed fast copy (p152s) is not published, and the app already sends every
# page to the stock pass when the fast files are missing. So this installs the 3 stock model files (the manifest's
# "optional" models) and ONE llama.cpp build for the stock pass, into models/llama.cpp/finder-stock/.
FINDER_STOCK_DIR = "models/llama.cpp/finder-stock"
FINDER_VULKAN_DIR = "models/llama.cpp/finder-stock-vulkan"
# b12994 is the release the finder was tested with (tools/models.json lists its assets and hashes). A source build is
# pinned to that tag and the commit it named, the same guard the hosted image uses for its builds.
FINDER_REF = "b12994"
FINDER_COMMIT = "c3e91d61a262592ee475a3f8fd4c48253a0e4432"
FINDER_CLONE_URL = "https://github.com/ggml-org/llama.cpp"
FINDER_GLIBC_FOR_CUDA = (2, 38)   # the official CUDA Linux assets are built on ubuntu-24.04
FINDER_CUDA_DRIVER = 570          # CUDA 12.8 needs driver 570 or newer
FINDER_TELL = 60                  # seconds between two lines while it is compiled
FINDER_BUILD_BYTES = 1_200_000_000   # room for the largest build this installer fetches (~800 MB unpacked) or compiles


def libc_version():
    """-> (major, minor) of the C library the app runs against, or (0, 0) when it cannot be told."""
    try:
        v = os.confstr("CS_GNU_LIBC_VERSION") or ""   # "glibc 2.35"
    except (AttributeError, OSError, ValueError):
        v = ""
    m = re.search(r"(\d+)\.(\d+)", v)
    if m:
        return int(m.group(1)), int(m.group(2))
    try:
        m = re.search(r"(\d+)\.(\d+)", platform.libc_ver()[1] or "")
        if m:
            return int(m.group(1)), int(m.group(2))
    except Exception:   # noqa: BLE001 (a probe: any failure means "not known")
        pass
    return 0, 0


def driver_major():
    """-> the NVIDIA driver's major version from nvidia-smi, or 0 when it cannot be read (a query only)."""
    for _name, _mib, drv in (gpu_info() or []):
        m = re.search(r"(\d+)", str(drv or ""))
        if m:
            return int(m.group(1))
    return 0


def compute_caps():
    """-> ["75", "86", …] from nvidia-smi's compute_cap, [] when it cannot be read (a query only)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "--query-gpu=compute_cap", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    caps = []
    for line in (r.stdout or "").splitlines():
        cap = line.strip().replace(",", ".")
        if re.fullmatch(r"\d+\.\d+", cap):
            caps.append(cap.replace(".", ""))
    return sorted(set(caps))


NVCC_ROOT = "/usr/local"   # where NVIDIA's Linux packages install the toolkit (tests point it at a made-up folder)


def find_nvcc():
    """nvcc on PATH, else where NVIDIA's packages put it without touching PATH: /usr/local/cuda/bin, then the newest
    /usr/local/cuda-<major>.<minor>/bin (NVIDIA's apt toolkit on Ubuntu 22.04 installs there and leaves PATH alone, so a
    PATH-only look sends a machine with a working toolkit to the slower Vulkan build). -> the path, or None."""
    exe = shutil.which("nvcc")
    if exe:
        return exe
    if os.name == "nt" or not NVCC_ROOT:
        return None
    cands = [os.path.join(NVCC_ROOT, "cuda", "bin", "nvcc")]
    vers = []
    try:
        for n in os.listdir(NVCC_ROOT):
            m = re.fullmatch(r"cuda-(\d+)\.(\d+)", n)
            if m:
                vers.append(((int(m.group(1)), int(m.group(2))), os.path.join(NVCC_ROOT, n, "bin", "nvcc")))
    except OSError:
        pass
    cands += [p for _v, p in sorted(vers, reverse=True)]
    for p in cands:
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def cuda_version():
    """-> (major, minor) of nvcc's CUDA, or (0, 0) when nvcc is not there."""
    exe = find_nvcc()
    if not exe:
        return 0, 0
    try:
        r = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 0, 0
    m = re.search(r"release (\d+)\.(\d+)", (r.stdout or "") + (r.stderr or ""))
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def finder_toolchain():
    """What a source build needs: [(name, present, the command that installs it)]."""
    cc = bool(shutil.which("c++") or shutil.which("g++") or shutil.which("clang++"))
    return [("git", bool(shutil.which("git")), "sudo apt install git"),
            ("cmake", bool(shutil.which("cmake")), "sudo apt install cmake"),
            ("a C++ compiler", cc, "sudo apt install build-essential"),
            ("the CUDA toolkit (nvcc)", bool(find_nvcc()), "")]


def cuda_toolkit_help():
    """The steps for a CUDA toolkit on Ubuntu 22.04: NVIDIA's own repository (22.04's nvidia-cuda-toolkit is too old)."""
    return ("version 12.4 or newer; 22.04's own nvidia-cuda-toolkit is older than llama.cpp b12994 needs.\n"
            "      From NVIDIA's repository (no PATH change needed: the installer finds /usr/local/cuda-x.y):\n"
            "        wget https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2204/x86_64/"
            "cuda-keyring_1.1-1_all.deb\n"
            "        sudo dpkg -i cuda-keyring_1.1-1_all.deb\n"
            "        sudo apt update && sudo apt install cuda-toolkit-12-8")


def finder_plan(ctx, choice):
    """Which llama.cpp a run should get for the finder's stock pass. -> (plan, why), plan in
    "asset-cuda" / "asset-vulkan" / "source" / "none"."""
    if choice == "none":
        return "none", "--finder-build none"
    if ctx.platform.startswith("windows"):
        return "asset-cuda", "Windows: the official CUDA 12.4 build"
    if choice in ("cuda", "asset-cuda"):
        return "asset-cuda", "asked for with --finder-build cuda"
    if choice in ("vulkan", "asset-vulkan"):
        return "asset-vulkan", "asked for with --finder-build vulkan"
    if choice == "source":
        return "source", "asked for with --finder-build source"
    glibc, drv = libc_version(), driver_major()
    if glibc >= FINDER_GLIBC_FOR_CUDA and drv and drv >= FINDER_CUDA_DRIVER:
        return "asset-cuda", f"the official CUDA build fits this system (glibc {glibc[0]}.{glibc[1]}, driver {drv})"
    if cuda_version() >= (12, 4) and all(have for _n, have, _fix in finder_toolchain()):
        return "source", ("this system is too old for the official CUDA build "
                          f"(it needs glibc {FINDER_GLIBC_FOR_CUDA[0]}.{FINDER_GLIBC_FOR_CUDA[1]}), so it is compiled here")
    return "asset-vulkan", ("this system is too old for the official CUDA build "
                            f"(it needs glibc {FINDER_GLIBC_FOR_CUDA[0]}.{FINDER_GLIBC_FOR_CUDA[1]}) and has no CUDA "
                            "toolkit, so the Vulkan build is used")


def finder_build_assets(ctx, manifest, plan):
    """-> (main, beside): the manifest entries for one asset plan ([] when the manifest has none for this platform)."""
    plat = "windows-x64" if ctx.platform.startswith("windows") else "linux-x64"
    vulkan = plan == "asset-vulkan"
    want_dir = FINDER_VULKAN_DIR if vulkan else FINDER_STOCK_DIR
    cands = [e for e in manifest.get("optional", [])
             if e.get("kind") == "program" and e.get("platform") == plat
             and (e.get("archive") or {}).get("extract_to") == want_dir]
    mains = [e for e in cands if (e.get("archive") or {}).get("role") != "beside"]
    beside = [e for e in cands if (e.get("archive") or {}).get("role") == "beside"]
    return mains, beside


def finder_stamp_path(ctx, where=FINDER_STOCK_DIR):
    return os.path.join(ctx.path(where), "installed.json")


def finder_stamp(ctx, where=FINDER_STOCK_DIR):
    try:
        with open(finder_stamp_path(ctx, where), encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def find_server_bin(ctx, where=FINDER_STOCK_DIR):
    p = os.path.join(ctx.path(where), "llama-server" + (".exe" if ctx.platform.startswith("windows") else ""))
    return p if os.path.isfile(p) else None


def _server_env(lib_dir):
    env = dict(os.environ)
    if lib_dir:
        env["LD_LIBRARY_PATH"] = lib_dir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
    return env


def server_version(server, lib_dir):
    """`llama-server --version` (60 s). -> (ok, its first line, or the failure's tail). The version string only."""
    try:
        r = subprocess.run([server, "--version"], capture_output=True, text=True, timeout=60, env=_server_env(lib_dir))
    except (OSError, subprocess.SubprocessError) as ex:
        return False, f"{ex.__class__.__name__}: {ex}"
    text = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0:
        return False, text[-800:] or f"exit code {r.returncode}"
    return True, (text.splitlines()[0] if text else "ok")


def server_devices(server, lib_dir):
    """`llama-server --list-devices` (60 s, the build's folder on LD_LIBRARY_PATH). -> (devices, raw text).

    This is the honest check for a GGML_BACKEND_DL build: --version loads no backend at all, so it passes happily with the
    CUDA runtime libraries missing or libvulkan1 absent. --list-devices loads them, and the device names say which backend
    really came up (real output: `Vulkan0: NVIDIA GeForce RTX 2060 (12534 MiB, ...)`)."""
    try:
        r = subprocess.run([server, "--list-devices"], capture_output=True, text=True, timeout=60,
                           env=_server_env(lib_dir))
    except (OSError, subprocess.SubprocessError) as ex:
        return [], f"{ex.__class__.__name__}: {ex}"
    text = ((r.stdout or "") + (r.stderr or "")).strip()
    if r.returncode != 0:
        return [], text[-800:] or f"exit code {r.returncode}"
    devs = []
    for line in text.splitlines():
        # a device line is <API><index>: name - "Vulkan0: NVIDIA GeForce …", "CUDA0: …"; log lines such as
        # "load_backend: loaded CUDA backend" have no index and are not devices
        m = re.match(r"\s*([A-Za-z][A-Za-z]*?)(\d+):\s*(.+)$", line)
        if m and m.group(1).lower() not in ("device", "devices", "available", "load", "loaded"):
            devs.append((m.group(1), line.strip()))
    return devs, text


def verify_build(server, lib_dir, kind):
    """Does this build really come up on the backend we expect? -> (ok, a line for the user, or the reason it cannot).

    kind = "cuda" / "vulkan" / "cpu" (what the plan asked for). A build with no device of that kind is not installed."""
    ok, ver = server_version(server, lib_dir)
    if not ok:
        return False, f"llama-server does not start: {ver}", ""
    devs, raw = server_devices(server, lib_dir)
    want = {"cuda": "cuda", "vulkan": "vulkan", "cpu": "cpu"}.get(kind, "")
    have = [line for api, line in devs if api.lower() == want] if want else []
    names = ", ".join(line.split(":")[0] for _api, line in devs) or "none"
    if not devs:
        fix = {"vulkan": "install the Vulkan loader: sudo apt install libvulkan1",
               "cuda": ("the CUDA runtime libraries are missing from the build's folder, or the driver is older than "
                        "570: update the driver, or run ./install.sh --finder-build cuda again")}.get(
                   kind, "check the driver and the libraries beside llama-server")
        return False, f"llama-server starts but found no device ({names}); {fix}\n      {(raw or '').splitlines()[-1:]}", ""
    if want and not have:
        return False, (f"llama-server came up on {names}, not {kind}: "
                       + {"vulkan": "the Vulkan loader is missing or another backend is beside it (sudo apt install "
                                    "libvulkan1)",
                          "cuda": "the CUDA runtime libraries are missing from the build's folder, or the driver is "
                                  "older than 570"}.get(kind, "check the build")), ""
    return True, f"{ver} — device: {have[0] if have else names}", ""


def stage_dir(ctx):
    """Where a build is assembled before it replaces finder-stock/: finder-stock.new/ (and finder-stock.old/ while it
    swaps). Never anywhere else."""
    return os.path.join(os.path.dirname(ctx.path(FINDER_STOCK_DIR)), "finder-stock.new")


def old_dir(ctx):
    return os.path.join(os.path.dirname(ctx.path(FINDER_STOCK_DIR)), "finder-stock.old")


def _rmtree_quiet(path):
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


def flatten_into(stage, keep_server=False):
    """An official archive unpacks to a TOP FOLDER of its own (llama-b12994/llama-server, and the cudart asset's own
    folder too). Move everything up into `stage`, so the build's libraries sit beside llama-server where the loader and
    the app's LD_LIBRARY_PATH look for them.

    keep_server: this archive carries llama-server itself (the main asset), so its folder is the build's root and
    everything in it is lifted. Without it (the cudart asset), only the deepest single folder is lifted, and a
    llama-server that is already in `stage` is never overwritten.

    Returns the folder that held the build, or None when there is nothing to lift."""
    names = ("llama-server", "llama-server.exe")

    def lift(found):
        for n in os.listdir(found):
            src, dst = os.path.join(found, n), os.path.join(stage, n)
            if os.path.isdir(src):
                shutil.copytree(src, dst, dirs_exist_ok=True)
                _rmtree_quiet(src)
            else:
                os.replace(src, dst)
        for d, dirs, files in list(os.walk(found, topdown=False)):
            if not dirs and not files:
                try:
                    os.rmdir(d)
                except OSError:
                    pass

    if keep_server:
        found = None
        for d, _dirs, files in os.walk(stage):
            if any(n in files for n in names):
                found = d
                break
        if found is None:
            return None
        if os.path.abspath(found) != os.path.abspath(stage):
            lift(found)
        return stage
    # a beside archive (the cudart one): only its own top folder, and only while no llama-server is at the root
    if any(n in os.listdir(stage) for n in names):
        return stage
    tops = [d for d in os.listdir(stage) if os.path.isdir(os.path.join(stage, d))]
    for top in tops:
        found = os.path.join(stage, top)
        if os.path.abspath(found) != os.path.abspath(stage):
            lift(found)
    return stage


def swap_in(ctx, stage):
    """Make `stage` the live finder-stock/, keeping the old one until the new one is in place. -> None or a reason.

    The whole folder is replaced, never merged: these builds use GGML_BACKEND_DL, so llama-server loads every
    libggml-*.so beside it — leaving a CUDA build's backend next to a Vulkan one would give two device kinds and the wrong
    split. Only the finder's own two folders are ever renamed or removed."""
    live, old = ctx.path(FINDER_STOCK_DIR), old_dir(ctx)
    _rmtree_quiet(old)
    if os.path.isdir(live):
        try:
            os.replace(live, old)
        except OSError as ex:
            return f"could not move the old build aside ({ex.__class__.__name__}: {ex})"
    try:
        os.replace(stage, live)
    except OSError as ex:
        if os.path.isdir(old):   # put the old one back: a failed install must leave a working finder
            try:
                os.replace(old, live)
            except OSError:
                pass
        return f"could not put the new build in place ({ex.__class__.__name__}: {ex})"
    _rmtree_quiet(old)
    return None


def finder_backends(where):
    """The backend libraries in a build folder: {"cuda", "vulkan", "cpu", …}. Used to prove a switch left exactly one."""
    out = set()
    try:
        names = os.listdir(where)
    except OSError:
        return out
    for n in names:
        # libggml-cuda.so / libggml-vulkan.so / libggml-cpu.so and their Windows ggml-cuda.dll. The bare libggml.so is
        # the loader itself, not a backend, so it is not counted.
        m = (re.match(r"libggml-([a-z0-9]+)\.(so|dll|dylib)", n, re.I)
             or re.match(r"ggml-([a-z0-9]+)\.dll", n, re.I))
        if m:
            out.add(m.group(1).lower())
    return out


def finder_installed_ok(ctx):
    """-> the stamp of a build that is there AND really comes up on a device (a re-run keeps it), else None."""
    server = find_server_bin(ctx)
    stamp = finder_stamp(ctx)
    if not server or not stamp:
        return None
    ok, _line, _raw = verify_build(server, ctx.path(FINDER_STOCK_DIR), stamp.get("kind", "cpu"))
    return stamp if ok else None


class FinderAsset(Item):
    """A finder asset: downloaded and unpacked into the staging folder, with its stamp there, never touching [llm]."""

    def check_program(self):
        raise AssertionError("FinderAsset is used through install_item, not check_program")

    def stamp_path(self):
        return os.path.join(self.ctx.path((self.e.get("archive") or {}).get("extract_to") or FINDER_STOCK_DIR),
                            "installed.json")


def cuda_runtime_libs():
    """The CUDA runtime libraries a GGML_CUDA build dlopen()s at run time, without their version: the loader asks for
    libcublas.so.12 (the SONAME), never the unversioned linker name libcublas.so."""
    return ("libcudart", "libcublas", "libcublasLt")


def nvcc_lib_dirs():
    """The toolkit's library folders, the two layouts NVIDIA ships. -> [dirs that exist]."""
    nvcc = find_nvcc()
    if not nvcc:
        return []
    base = os.path.dirname(os.path.dirname(os.path.realpath(nvcc)))   # …/cuda-12.8/bin/nvcc -> …/cuda-12.8
    out = []
    for rel in ("lib64", os.path.join("targets", "x86_64-linux", "lib")):
        d = os.path.join(base, rel)
        if os.path.isdir(d):
            out.append(d)
    return out


def cuda_major():
    """The toolkit's CUDA major version (12 for 12.8), or 0."""
    return cuda_version()[0]


def copy_cuda_runtime(stage, log=print):
    """Copy libcudart / libcublas / libcublasLt (the real files, under their soname) into the staged build.

    Why: the build's rpath is $ORIGIN and the app puts only the build's folder on LD_LIBRARY_PATH. NVIDIA's toolkit does
    not register its lib64 with ldconfig, so libggml-cuda.so cannot find them on a normal machine — the finder would fall
    back to the processor (very slow) or come up with no CUDA device at all. -> (copied names, [dirs searched])."""
    dirs = nvcc_lib_dirs()
    major = cuda_major()
    copied = []
    for base in cuda_runtime_libs():
        # the real file is libcublas.so.12.8.4.1 and its SONAME — what the loader asks for — is libcublas.so.12
        stem = f"{base}.so"
        for d in dirs:
            cands = [n for n in (os.listdir(d) if os.path.isdir(d) else [])
                     if n == stem or n.startswith(stem + ".")]
            if not cands:
                continue
            # the SONAME is libcublas.so.12: a file named exactly that is ideal; otherwise the full-version file
            # (libcublas.so.12.8.4.1) is copied under the trimmed name the loader actually looks up
            exact = [n for n in cands if re.fullmatch(re.escape(stem) + r"\.\d+", n)]
            pick = exact[0] if exact else sorted(cands, key=len)[0]
            real = os.path.realpath(os.path.join(d, pick))
            if not os.path.isfile(real):
                continue
            m = re.match(re.escape(stem) + r"(\.\d+)?", pick)
            target = stem + (m.group(1) if m and m.group(1) else (f".{major}" if major else ""))
            os.makedirs(stage, exist_ok=True)
            if not os.path.exists(os.path.join(stage, target)):
                shutil.copy2(real, os.path.join(stage, target))   # the real file, under the soname the loader asks for
            copied.append(target)
            break
    return copied, dirs


def install_finder_asset(ctx, mains, beside, kind, dry):
    """Download the official asset(s) into finder-stock.new/, flatten the archive's top folder, verify the backend, then
    swap it in. -> (ok, a line for the user)."""
    if dry:
        return True, "would fetch " + ", ".join(e["dest"].rsplit("/", 1)[-1] for e in mains + beside)
    stage = stage_dir(ctx)
    _rmtree_quiet(stage)
    os.makedirs(stage, exist_ok=True)
    # the manifest's extract_to is the LIVE folder; while staging, everything unpacks into the staging folder
    for e in mains + beside:
        e2 = dict(e)
        e2["archive"] = dict(e["archive"], extract_to="models/" + os.path.relpath(
            stage, ctx.models).replace(os.sep, "/"))
        e2["dest"] = FINDER_STOCK_DIR.rstrip("/") + "/" + e["dest"].rsplit("/", 1)[-1]
        it = FinderAsset(e2, ctx)
        it.state = "missing"
        log(f"   {it.file}: {human(e['size'])} <- {e['url']}")
        state = install_item(it)
        if state != "have":
            _rmtree_quiet(stage)
            return False, f"{it.file}: {state}{(' (' + it.note + ')') if it.note else ''}"
        # flatten right after each archive: the cudart asset has its own top folder, and its libraries must end up
        # beside llama-server, not inside a subfolder the loader never looks at
        flatten_into(stage, keep_server=(e in mains))
    server = find_server(stage)
    if not server:
        _rmtree_quiet(stage)
        return False, f"the archive had no llama-server (unpacked under {stage})"
    ok, line, _raw = verify_build(server, stage, kind)
    if not ok:
        _rmtree_quiet(stage)
        live = ctx.path(FINDER_STOCK_DIR)
        try:                     # install_item made the live folder for the asset's dest; nothing went live, so drop it
            if os.path.isdir(live) and not os.listdir(live):
                os.rmdir(live)
        except OSError:
            pass
        return False, line
    reason = swap_in(ctx, stage)
    if reason:
        return False, reason
    stamp = {"kind": kind, "asset": mains[0]["url"].rsplit("/", 1)[-1] if mains else "",
             "server": "llama-server", "backends": sorted(finder_backends(ctx.path(FINDER_STOCK_DIR)))}
    stamp_server_sha(ctx, stamp)
    with open(finder_stamp_path(ctx), "w", encoding="utf-8") as f:
        json.dump(stamp, f, indent=1)
    return True, line


def cmake_percent(logf, begin):
    """The last percent cmake wrote into the log after byte `begin` (the log keeps earlier runs), or None."""
    try:
        with open(logf, "rb") as f:
            f.seek(max(begin, os.path.getsize(logf) - CHUNK))
            found = re.findall(rb"^\[ *(\d+)%\]", f.read(), re.M)
    except OSError:
        return None
    return int(found[-1]) if found else None


def install_finder_source(ctx, dry):
    """Clone the pinned tag, build llama-server with CUDA, stage it with the CUDA runtime libraries, verify and swap it in.
    -> (ok, a line for the user)."""
    lack = [(n, fix) for n, have, fix in finder_toolchain() if not have and fix]
    if lack:
        return False, "a source build needs " + "; ".join(f"{n}: {fix}" for n, fix in lack)
    build_root = ctx.path("models/llama.cpp/build")
    src = os.path.join(build_root, "llama.cpp-" + FINDER_REF)
    logf = os.path.join(build_root, "finder-build.log")
    if dry:
        return True, f"would clone {FINDER_REF} into {src} and build llama-server (log {logf})"
    os.makedirs(build_root, exist_ok=True)

    def tell(over, begin, t0):   # beside a long command: a line a minute, so that nobody takes it for stuck
        while not over.wait(FINDER_TELL):
            done = cmake_percent(logf, begin)
            log(f"   still compiling: {'' if done is None else f'{done} %, '}{(time.time() - t0) / 60:.0f} min so far")

    def run(cmd, what, env=None, long=False):
        with open(logf, "a", encoding="utf-8") as f:
            f.write(f"\n$ {' '.join(cmd)}\n")
            f.flush()
            over = threading.Event()
            teller = threading.Thread(target=tell, args=(over, os.path.getsize(logf), time.time()), daemon=True)
            if long:
                teller.start()
            try:
                r = subprocess.run(cmd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=None)
            except (OSError, subprocess.SubprocessError) as ex:
                return False, f"{what}: {ex.__class__.__name__}: {ex}"
            finally:
                over.set()
                if long:
                    teller.join()
        if r.returncode == 0:
            return True, ""
        try:
            with open(logf, encoding="utf-8", errors="replace") as f:
                tail = "".join(f.readlines()[-25:])
        except OSError:
            tail = ""
        return False, f"{what} failed (exit {r.returncode}); the log is {logf}\n{tail}"

    if not os.path.isdir(os.path.join(src, ".git")):
        if os.path.isdir(src):
            shutil.rmtree(src)
        log(f"   git clone --depth 1 --branch {FINDER_REF} (into {src})")
        ok, msg = run(["git", "clone", "--depth", "1", "--branch", FINDER_REF, FINDER_CLONE_URL, src], "git clone")
        if not ok:
            return False, msg
    try:
        head = subprocess.run(["git", "-C", src, "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError) as ex:
        return False, f"git rev-parse: {ex.__class__.__name__}: {ex}"
    if head != FINDER_COMMIT:
        return False, (f"the tag {FINDER_REF} now names {head[:12]}, not {FINDER_COMMIT[:12]}, so it is not built. "
                       "If the new code is wanted, update FINDER_REF and FINDER_COMMIT in tools/install.py.")
    archs = ";".join(compute_caps() or ["75", "86", "89"])
    nvcc = find_nvcc()
    # nvcc may be off PATH (NVIDIA's apt toolkit): name it to cmake and put its folder on PATH for the build's own tools
    benv = dict(os.environ)
    if nvcc:
        benv["PATH"] = os.path.dirname(nvcc) + os.pathsep + benv.get("PATH", "")
        benv["CUDACXX"] = nvcc
    log(f"   cmake configure (CUDA architectures {archs}; nvcc {nvcc})")
    ok, msg = run(["cmake", "-S", src, "-B", os.path.join(src, "build"), "-DCMAKE_BUILD_TYPE=Release",
                   "-DCMAKE_INSTALL_RPATH=$ORIGIN", "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
                   "-DGGML_BACKEND_DL=ON", "-DGGML_NATIVE=OFF", "-DGGML_CPU_ALL_VARIANTS=ON",
                   "-DGGML_CUDA=ON", "-DGGML_CUDA_NCCL=OFF", "-DGGML_CUDA_CCCL_VERSION=",
                   f"-DCMAKE_CUDA_ARCHITECTURES={archs}",
                   "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_TOOLS=ON",
                   "-DLLAMA_BUILD_SERVER=ON", "-DGGML_RPC=ON", "-DLLAMA_CONNECT=ON"]
                  + ([f"-DCMAKE_CUDA_COMPILER={nvcc}"] if nvcc else []), "cmake configure", env=benv)
    if not ok:
        return False, msg
    log("   cmake build --target llama-server: this takes 10 to 60 minutes, with a line about every minute\n"
        f"   its log: {logf}")
    ok, msg = run(["cmake", "--build", os.path.join(src, "build"), "--config", "Release",
                   "-j", str(os.cpu_count() or 4), "--target", "llama-server"], "cmake build", env=benv, long=True)
    if not ok:
        return False, msg
    built = os.path.join(src, "build", "bin")
    if not os.path.isdir(built):
        return False, f"the build made no bin folder ({built}); the log is {logf}"
    stage = stage_dir(ctx)
    _rmtree_quiet(stage)
    os.makedirs(stage, exist_ok=True)
    for n in os.listdir(built):
        s, d = os.path.join(built, n), os.path.join(stage, n)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)
    flatten_into(stage, keep_server=True)
    server = find_server(stage)
    if not server:
        _rmtree_quiet(stage)
        return False, f"the build made no llama-server (staged under {stage}); the log is {logf}"
    # C: the CUDA runtime the build dlopen()s at run time, which the toolkit does not put on the loader's path
    copied, searched = copy_cuda_runtime(stage)
    if len(copied) < 3:
        log(f"   note: copied {len(copied)} of 3 CUDA runtime libraries from {searched or 'no toolkit lib folder'}")
    ok, line, _raw = verify_build(server, stage, "cuda")
    if not ok:
        _rmtree_quiet(stage)
        return False, line
    reason = swap_in(ctx, stage)
    if reason:
        return False, reason
    major = cuda_major()
    stamp = {"kind": "cuda", "source": FINDER_CLONE_URL, "ref": FINDER_REF, "commit": FINDER_COMMIT,
             "cuda_architectures": archs, "cuda_major": major, "cuda_libs": copied, "log": logf,
             "server": "llama-server", "backends": sorted(finder_backends(ctx.path(FINDER_STOCK_DIR)))}
    stamp_server_sha(ctx, stamp)
    with open(finder_stamp_path(ctx), "w", encoding="utf-8") as f:
        json.dump(stamp, f, indent=1)
    return True, f"{line} (built here from {FINDER_REF}, CUDA architectures {archs}; the log is {logf})"


def finder_model_entries(manifest):
    """The manifest's stock finder models: the UD-Q4_K_XL shards and the projector (not the unpublished fast copy)."""
    out = []
    for e in manifest.get("optional", []):
        if e.get("kind") != "model":
            continue
        fn = e["dest"].rsplit("/", 1)[-1]
        if fn.startswith("Qwen4-35B-A3B-UD-Q4_K_XL") or fn == "mmproj-F16.gguf":
            out.append(e)
    return out


def finder_missing_bytes(ctx, models):
    """What a run would really add to the disk: only the files absent or of the wrong size, plus the build. A re-run with
    the model files already there must not be skipped just because the disk has less free space than the whole set."""
    need = 0
    for e in models:
        p = ctx.path(e["dest"])
        try:
            if os.path.getsize(p) == e["size"]:
                continue
        except OSError:
            pass
        need += e["size"]
    return need


def finder_need(ctx, manifest):
    """What the text finder still needs -> (its missing model files, their bytes, the room for its llama.cpp). Only what is
    missing counts against the disk; a build that is already there needs no room at all."""
    models = finder_model_entries(manifest)
    return (sum(1 for e in models if finder_missing_bytes(ctx, [e])), finder_missing_bytes(ctx, models),
            0 if finder_installed_ok(ctx) else FINDER_BUILD_BYTES)


def install_finder(ctx, manifest, a):
    """The finder's model files, then one build for the stock pass. -> True when it can run afterwards."""
    log("\n🔍 text finder (on by default; --no-finder skips it)")
    models = finder_model_entries(manifest)
    need = sum(finder_need(ctx, manifest)[1:])
    free = free_bytes(ctx.models)
    if need + 200_000_000 > free and not a.dry_run:
        log(f"   skipped: its remaining files need {human(need)} and only {human(free)} is free on {ctx.models}.\n"
            "   Everything else is installed; the app reads the pages the usual way (balloons and captions only).\n"
            "   To add it later, free that space and run the same command again.")
        return False
    for e in models:
        it = Item(e, ctx)
        it.check(quick=False)
        if it.state == "have":
            log(f"   ✓ {it.file}")
            continue
        if a.dry_run:
            log(f"   would fetch {it.file} ({human(e['size'])})")
            continue
        log(f"   {it.file}: {human(e['size'])} <- {e['url']}")
        try:
            state = install_item(it)
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as ex:
            state, it.note = "failed", f"{ex.__class__.__name__}: {ex}"
        if state != "have":
            log(f"   ✗ {it.file}: {state}{(' (' + it.note + ')') if it.note else ''}")
            log("   the finder stays off until its model files are in place; the app reads the pages the usual way")
            return False
        log(f"   ✓ {it.file}")
    kept = finder_installed_ok(ctx) if a.finder_build == "auto" else None
    if kept:
        log(f"   ✓ its llama.cpp is already there and comes up on a device "
            f"({kept.get('asset') or kept.get('ref') or 'installed'}); kept")
        return True
    plan, why = finder_plan(ctx, a.finder_build)
    log(f"   llama.cpp for it: {why}")
    if plan == "none":
        log("   leaving llama.cpp to you; the finder stays off until its build is in place")
        return False
    # (only on the real host: --platform is the tests' pretend switch, and this machine's C library says nothing about it)
    glibc = libc_version() if plan == "asset-cuda" and not a.platform and not ctx.platform.startswith("windows") else (0, 0)
    if glibc != (0, 0) and glibc < FINDER_GLIBC_FOR_CUDA:
        # Found by the real-download test (Ubuntu 22.04): the asked-for official CUDA build was fetched (824 MB) only to fail
        # its start on glibc. Say so before any download.
        ok, msg = False, (f"the official CUDA build needs glibc {FINDER_GLIBC_FOR_CUDA[0]}.{FINDER_GLIBC_FOR_CUDA[1]} and this "
                          f"system has {glibc[0]}.{glibc[1]}, so nothing was downloaded; ./install.sh --finder-build source "
                          "compiles the CUDA build on this machine")
    elif plan == "source":
        ok, msg = install_finder_source(ctx, a.dry_run)
    else:
        mains, beside = finder_build_assets(ctx, manifest, plan)
        if not mains:
            log(f"   ✗ tools/models.json has no {plan} build for {ctx.platform}")
            return False
        if plan == "asset-vulkan":
            # Measured 2026-12-07 on a 12 GB card: the Vulkan build runs on 22.04, is +33 % seconds a page against the CUDA
            # build, and on 1 of 9 practice pages found 1 of 7 texts. So it is the LAST automatic choice, and the person is
            # told plainly what it costs and how to get the CUDA build.
            log("   The text finder will use llama.cpp's Vulkan build: it works, but it is slower and can miss text "
                "on some pages.")
            log("   For the CUDA build install the CUDA toolkit: " + cuda_toolkit_help().split("\n", 1)[0].strip())
            for _ln in cuda_toolkit_help().splitlines()[1:]:
                log(_ln)
            # Not --finder-build cuda: on a system this old (glibc < 2.38) the official CUDA asset cannot run; with the
            # toolkit in place the CUDA build is compiled here.
            log("   then run ./install.sh --finder-build source (it compiles the CUDA build on this machine)")
        ok, msg = install_finder_asset(ctx, mains, beside, "vulkan" if plan == "asset-vulkan" else "cuda",
                                       a.dry_run)
    if not ok:
        log(f"   ✗ {msg}")
        kept = None if a.dry_run else finder_installed_ok(ctx)
        if kept:
            # a failed or refused switch leaves the build that was there (stage + swap never touched it)
            log(f"   the llama.cpp build already in place stays in use ({kept.get('asset') or kept.get('ref') or 'installed'}, "
                f"{kept.get('kind', '?')})")
            return True
        log("   the finder stays off; the app reads the pages the usual way")
        return False
    log(f"   ✓ llama-server: {msg}")
    return not a.dry_run


def finder_config_values(ctx):
    """The [finder] lines to write: only where the line is empty or names a file that is not there."""
    server, lib = find_server_bin(ctx), ctx.path(FINDER_STOCK_DIR)
    if not server:
        return {}
    # The installed build is already where [finder]'s DEFAULT lines point (finder-stock/), so a config with the example's
    # lines needs no edit at all — and a config that is not there yet gets those lines from config.example.toml anyway.
    # Only a user's own value that points somewhere absent is completed.
    out = {}
    for k, v in (("stock_server_bin", FINDER_STOCK_DIR + "/llama-server"), ("stock_lib_dir", FINDER_STOCK_DIR)):
        cur = ctx.configured("finder." + k)
        if cur and not os.path.exists(cur):
            out[k] = v
    return out



def update_config_section(path, section, values):
    """Write `<section>.<key> = value` into config.toml where that line is empty (or names a missing file).
    -> the list of changed keys. A line the user set to a file that exists is never touched."""
    if not values:
        return []
    text = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
    if not text:
        example = os.path.join(REPO, "config.example.toml")
        text = open(example, encoding="utf-8").read() if os.path.isfile(example) else f"[{section}]\n"
    lines, sec, changed, seen = text.splitlines(True), "", [], set()
    for i, line in enumerate(lines):
        m = re.match(r"\s*\[([^\]]+)\]", line)
        if m:
            sec = m.group(1).strip()
            continue
        if sec != section:
            continue
        m = re.match(r'(\s*)([a-z_]+)(\s*=\s*)"((?:[^"\\]|\\.)*)"(.*)$', line.rstrip("\r\n"))
        if not m or m.group(2) not in values:
            continue
        key, old = m.group(2), m.group(4)
        seen.add(key)
        try:
            old_val = json.loads('"' + old + '"')
        except ValueError:
            old_val = old
        if old_val == values[key] or (old_val and os.path.exists(old_val)):
            continue
        lines[i] = f"{m.group(1)}{key}{m.group(3)}{toml_str(values[key])}{m.group(5)}\n"
        changed.append(key)
    missing = [k for k in values if k not in seen]
    if missing:
        add = "".join(f"{k} = {toml_str(values[k])}\n" for k in missing)
        idx = next((i for i, ln in enumerate(lines) if re.match(r"\s*\[" + section + r"\]", ln)), None)
        if idx is None:
            lines.append(("\n" if lines and not lines[-1].endswith("\n") else "") + f"\n[{section}]\n" + add)
        else:
            j = idx + 1
            while j < len(lines) and not re.match(r"\s*\[", lines[j]):
                j += 1
            lines.insert(j, add)
        changed += missing
    if changed:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        os.replace(tmp, path)
    return changed


# ------------------------------------------------------------------ the other needs
PROBE = r"""
import importlib.util, json, sys
mods = json.loads(sys.argv[1])
out = {"version": list(sys.version_info[:3]), "missing": [m for m in mods if importlib.util.find_spec(m) is None]}
if "torch" not in out["missing"]:
    try:
        import torch
        out["torch"] = torch.__version__
        out["torch_cuda"] = torch.version.cuda
    except Exception as e:
        out["torch_error"] = str(e)[:200]
print(json.dumps(out))
"""


def probe_python(py, mods):
    try:
        r = subprocess.run([py, "-c", PROBE, json.dumps(mods)], capture_output=True, text=True, timeout=300)
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as e:
        return {"error": f"{e.__class__.__name__}: {e}"}


VENV = os.path.join(REPO, ".venv")
VENV_PYTHONS = (os.path.join(VENV, "bin", "python"), os.path.join(VENV, "Scripts", "python.exe"))


def venv_python():
    for p in VENV_PYTHONS:
        if os.path.isfile(p):
            return p
    return None


def python_fits(v):
    return PY_MIN <= tuple(v[:2]) <= PY_MAX and tuple(v[:3]) != PY_NOT


def venv_whole():
    """Is <repo>/.venv one the packages can go into: its Python runs, is of the right version and has a working pip. (A run
    that broke off while making it, or a Python without ensurepip, leaves a .venv without pip.)"""
    py = venv_python()
    if not py:
        return False
    try:
        v = subprocess.run([py, "-c", "import sys; print(*sys.version_info[:3])"], capture_output=True, text=True, timeout=60)
        return (v.returncode == 0 and python_fits([int(n) for n in v.stdout.split()])
                and subprocess.run([py, "-m", "pip", "--version"], capture_output=True, timeout=120).returncode == 0)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def deps_problem():
    """What would stop --deps, with the command that mends it (None: nothing). Asked before anything is made or downloaded:
    Ubuntu's python3.12 comes without ensurepip."""
    if not python_fits(sys.version_info):
        but = ", but not 3.14.1" if tuple(sys.version_info[:3]) == PY_NOT else ""
        return (f"--deps: this is Python {platform.python_version()}; the app's packages need {PY_WORDS}{but}: "
                "https://www.python.org/downloads/")
    if venv_whole():
        return None
    lack = []
    for m in ("venv", "ensurepip"):
        try:
            importlib.import_module(m)
        except ImportError:
            lack.append(m)
    if not lack:
        return None
    mend = ("install Python from https://www.python.org/downloads/windows/" if sys.platform.startswith("win")
            else "sudo apt install python{}.{}-venv   (Ubuntu, Debian)".format(*sys.version_info[:2]))
    return (f"--deps: Python {platform.python_version()} ({sys.executable}) lacks {' and '.join(lack)}, needed to make the app's "
            f"Python environment (.venv).\n  {mend}\nThen run this again.")


def deps_command(ctx):
    return ("install.bat" if ctx.platform.startswith("windows") else "./install.sh") + "   (or: python tools/install.py --deps)"


def pip_commands(py):
    return [[py, "-m", "pip", "install", "--index-url", TORCH_INDEX, *TORCH_PIP],
            [py, "-m", "pip", "install", *(APP_PIP + APP_ONLY_PIP)]]


def quote(cmd):
    return " ".join(f'"{c}"' if (" " in c or not c) else c for c in cmd)


def check_needs(ctx, items):
    """The other needs, each missing one with its command. -> number of missing required needs."""
    log("\nOther needs")
    bad = 0
    win = ctx.platform.startswith("windows")
    app_py = venv_python() or sys.executable
    worker_py = str((ctx.cfg.get("paths") or {}).get("worker_python") or "") or app_py
    deps_cmd = deps_command(ctx)
    if os.path.abspath(worker_py) == os.path.abspath(app_py):
        pythons = [("the app's Python", app_py, sorted(set(WORKER_MODULES) | set(SERVER_MODULES)))]
    else:   # paths.worker_python names another interpreter for the page worker
        pythons = [("the app's Python", app_py, SERVER_MODULES), ("the page worker's Python", worker_py, WORKER_MODULES)]
    for label, py, mods in pythons:
        r = probe_python(py, mods)
        if "error" in r:
            log(f"  ✗ {label} ({py}) could not be run: {r['error']}")
            bad += 1
            continue
        v = ".".join(map(str, r["version"]))
        if tuple(r["version"][:2]) < PY_MIN:
            log(f"  ✗ {label}: Python {v} ({py}); the app needs {PY_WORDS}: https://www.python.org/downloads/")
            bad += 1
        if r["missing"]:
            log(f"  ✗ {label} ({py}, Python {v}) lacks: {', '.join(r['missing'])}\n      fix: {deps_cmd}")
            bad += 1
        else:
            log(f"  ✓ {label}: Python {v}, every package there ({py})")
        if "torch" in mods and "torch" not in r["missing"]:
            if r.get("torch_cuda"):
                log(f"  ✓ torch {r.get('torch')} is a CUDA build (CUDA {r['torch_cuda']})")
            else:
                log(f"  ✗ torch {r.get('torch', '?')} has no CUDA (the models would run on the processor, very slowly)\n"
                    f"      fix: {quote([py, '-m', 'pip', 'install', '--force-reinstall', '--index-url', TORCH_INDEX, *TORCH_PIP])}")
                bad += 1
    gpus = gpu_info()
    if gpus is None:
        log("  ✗ no NVIDIA driver found (nvidia-smi): the models need an NVIDIA graphics card and its driver\n"
            "      fix: " + ("https://www.nvidia.com/Download/index.aspx" if win else
                             "sudo ubuntu-drivers install   (Ubuntu; else https://www.nvidia.com/Download/index.aspx)"))
        bad += 1
    for name, mib, drv in gpus or []:
        note = "" if mib >= 11500 else "  (the app was tested on a 12 GB card; with less the translator model may not fit)"
        log(f"  ✓ {name}, {mib / 1024:.1f} GB, driver {drv}{note}")
    # the translator's llama-server only: the finder's builds are optional programs too, and one not chosen for this
    # machine (e.g. the Vulkan build beside a CUDA one) must not make the translator look missing
    llama = [it for it in items if it.kind == "program" and not it.e.get("optional")]
    if str(ctx.llm.get("mode") or "managed") == "external":
        log(f"  ✓ translator: llm.mode = external ({ctx.llm.get('url')}): no llama-server needed here")
    elif not llama:
        conf = ctx.configured("llm.server_bin")
        if conf and os.path.isfile(conf):
            log(f"  ✓ llama-server: {conf} (llm.server_bin)")
        else:
            log(f"  ✗ llama-server: no ready-made build for {ctx.platform} in tools/models.json; build llama.cpp "
                "(https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md, CUDA: cmake -B build -DGGML_CUDA=ON && "
                "cmake --build build --config Release --target llama-server) and set llm.server_bin in config.toml")
            bad += 1
    else:
        ok = all(it.state in ("have", "configured") for it in llama)
        log(f"  {'✓' if ok else '✗'} llama-server: {llama[0].read_path if ok else 'not installed yet (run without --check)'}"
            " — the app starts and stops it by itself (llm.mode = managed)")
        bad += 0 if ok else 1
        if llama[0].state == "have" and ctx.platform.startswith("linux") and "vulkan" in llama[0].file:
            log("      (the Linux build is llama.cpp's Vulkan build: it needs the Vulkan loader, e.g. sudo apt install "
                "libvulkan1; the NVIDIA driver brings the rest)")
    for tool in ("pdftoppm", "pdfinfo"):
        if not shutil.which(tool):
            log(f"  – {tool} not found: only needed for .pdf uploads\n      fix: "
                + ("get poppler (https://github.com/oschwartz10612/poppler-windows/releases) and put its bin folder on PATH"
                   if win else "sudo apt install poppler-utils"))
            break
    else:
        log("  ✓ pdftoppm (for .pdf uploads)")
    # optional: without pdfimages every PDF page is rendered at 300 dpi, scans included (never a failure)
    log("  " + ("✓" if shutil.which("pdfimages") else "–") + " pdfimages (for the resolution of scanned PDF pages"
        + ("" if shutil.which("pdfimages") else "; without it every PDF page is rendered at 300 dpi") + ")")
    dirs = [ctx.fonts] + [d for d in SYSTEM_FONT_DIRS if os.path.isdir(d)]
    have = set()
    for d in dirs:
        for _root, _dirs, files in os.walk(d):
            have.update(files)
            have.update(f.lower() for f in files)   # Windows keeps font file names in any case
    lack = [f"{lang}: {f}" for lang, f in FALLBACK_FONTS.items() if f not in have and f.lower() not in have]
    if lack:
        log("  – full-coverage lettering fonts not found (" + "; ".join(lack) + "): a character the chosen font lacks "
            "falls back to the shipped face, which may lack it too\n      fix: "
            + (f"install those fonts (right-click the file → Install) or copy the files into {ctx.fonts}" if win else
               f"sudo apt install fonts-noto-cjk fonts-lato   (or copy the files into {ctx.fonts})")
            + ("\n      (Korean: NanumGothic-Bold.ttf comes with the app in fonts/; get it back with: python tools/install.py"
               " --only nanumgothic)" if "NanumGothic-Bold.ttf" in " ".join(lack) else ""))
    else:
        log("  ✓ full-coverage lettering fonts (" + ", ".join(FALLBACK_FONTS.values()) + ")")
    return bad


def run_deps(dry):
    """Make <repo>/.venv with this Python and install the app's packages into it."""
    problem = deps_problem()
    if problem:
        log(problem)
        return 1
    py = venv_python()
    cmds = []
    if not venv_whole():   # --clear: a half-made one keeps its old links otherwise and never gets its pip
        cmds.append([sys.executable, "-m", "venv", "--clear", VENV])
        py = VENV_PYTHONS[1 if os.name == "nt" else 0]
    cmds += pip_commands(py)
    for c in cmds:
        log("$ " + quote(c))
        if not dry and subprocess.run(c).returncode != 0:
            log("--deps: that command failed; the rest was not run")
            return 1
    return 0


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(prog="install.py", description="Download and check every model and font the app needs.")
    ap.add_argument("--list", action="store_true", help="what would be fetched (sizes, licence, page); no hashing")
    ap.add_argument("--check", action="store_true", help="check every file's hash; download nothing, change nothing")
    ap.add_argument("--only", action="append", default=[], help="only this name or kind (model, font, program); repeatable")
    ap.add_argument("--dest", help="the models folder (default: [paths] models of config.toml)")
    ap.add_argument("--fonts", help="the fonts folder (default: [paths] fonts of config.toml)")
    ap.add_argument("--config", help="config.toml to read and complete (default: $TRANSAPP_CONFIG, else <repo>/config.toml)")
    ap.add_argument("--no-config", action="store_true", help="never write config.toml")
    ap.add_argument("--deps", action="store_true", help="also make .venv and pip-install the app's packages into it")
    ap.add_argument("--quick", action="store_true", help="files already there: check the size only, not the hash")
    ap.add_argument("--dry-run", action="store_true", help="say what would be done, do nothing")
    ap.add_argument("--skip-needs", action="store_true", help="do not check Python packages, driver / graphics card, llama-server, pdftoppm")
    ap.add_argument("--finder", dest="finder", action="store_true", default=None,
                    help="install the 🔍 text finder too (its 3 stock model files and its own llama.cpp build); the default")
    ap.add_argument("--no-finder", dest="finder", action="store_false",
                    help="skip the 🔍 text finder (it is on by default; the pages are read the usual way)")
    ap.add_argument("--finder-build", default="auto", choices=("auto", "cuda", "vulkan", "source", "none"),
                    help="which llama.cpp for the finder: auto (default), cuda, vulkan, source, none")
    ap.add_argument("--start", action="store_true", help="start the app when everything is in place")
    ap.add_argument("--manifest", default=MANIFEST, help=argparse.SUPPRESS)
    ap.add_argument("--platform", help=argparse.SUPPRESS)   # tests: pretend another platform (e.g. windows-x64)
    a = ap.parse_args(argv)
    with open(a.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    ctx = Ctx(a)
    items = select(manifest, ctx, a.only)
    if a.only and not items:
        names = sorted({e["name"] for e in manifest["files"] + manifest.get("optional", [])})
        log(f"nothing matches --only {' '.join(a.only)}; names: {', '.join(names)}; kinds: model, font, program")
        return 2
    log(f"models folder: {ctx.models}\nfonts folder:  {ctx.fonts}\nconfig:        {ctx.config_path}"
        f"{'' if os.path.isfile(ctx.config_path) else ' (not there yet)'}\nplatform:      {ctx.platform}")

    if a.list:
        total = 0
        log("")
        for it in items:
            it.check(quick=True)
            wanted = it.state == "missing" and bool(it.e.get("url"))   # a shipped-only file is not fetched
            total += it.e["size"] if wanted else 0
            state = "fetch" if wanted else ("shipped" if it.state == "missing" else it.state)   # (or "optional")
            log(f"  {state:<11} {it.name:<22} {it.file:<58} {human(it.e['size']):>9}  {it.e['licence']}")
            log(f"  {'':11} for: {it.e['needed_for']}   page: {it.e['page']}")
        others = [e for e in manifest["files"] if e.get("platform") and e["platform"] != ctx.platform]
        if others:
            log(f"\n  ({len(others)} program file(s) for other platforms not listed)")
        log(f"\n  to fetch: {human(total)}; licences as their sources state them, read {manifest.get('read')}: "
            "tools/models.json, THIRD_PARTY.md")
        return 0

    if a.deps and not a.check:
        problem = deps_problem()
        if problem:
            log(f"\n{problem}\nNothing was downloaded or changed.")
            return 1
    for it in items:
        it.check(quick=a.quick)
    if a.check:
        count = table(items, "Models, fonts and programs (checked: size and SHA-256)")
        bad = 0 if a.skip_needs else check_needs(ctx, items)
        missing = sum(v for k, v in count.items() if k not in ("have", "configured", "not needed", "optional"))
        log(f"\nresult: {'everything is in place' if not missing else f'{missing} file(s) missing or wrong'}"
            f"{'' if a.skip_needs else f'; {bad} other need(s) missing'}")
        return 0 if not missing and not bad else 1

    # a shipped-only entry has no url: it is never fetched, so it is not "to download" and not part of the space count
    todo = [it for it in items if it.state == "missing" and it.e.get("url")]
    shipped_only = [it for it in items if it.state == "missing" and not it.e.get("url")]
    need = sum(it.e["size"] + (it.e.get("archive") or {}).get("size", 0) for it in todo)
    # the text finder's files are fetched after the others (install_finder), but they are part of what this run downloads
    f_files, f_bytes, f_build = finder_need(ctx, manifest) if a.finder is not False else (0, 0, 0)
    told = []

    def no_room(free):
        if a.dry_run:
            return False
        if todo and need + 200_000_000 > free:
            log(f"not enough free disk space: {human(need)} needed (with archives). Free some space or use --dest.")
            return True
        if f_bytes + f_build and not told and need + f_bytes + f_build + 200_000_000 > free:
            told.append(1)   # the finder is optional: the rest goes on, and install_finder looks at the disk again
            log(f"the text finder does not fit: with it (its llama.cpp too) {human(need + f_bytes + f_build)} are needed, "
                f"{human(free)} are free.\n   Everything else is installed. Free that space before the finder's turn at the "
                "end, or it may be skipped:\n   the app then reads the pages the usual way (balloons and captions only).")
        return False

    if todo or f_bytes + f_build:
        free, size = free_bytes(ctx.models), sum(it.e["size"] for it in todo)
        if todo or f_files:
            parts = ([f"{human(size)} for the app"] if todo else []) + [
                f"{human(f_bytes)} for the text finder" + (", its llama.cpp on top" if f_build and a.finder_build != "none" else "")]
            log(f"\nto download: {len(todo) + f_files} file(s), {human(size + f_bytes)}"
                f"{' (' + ' + '.join(parts) + ')' if f_files else ''}; free on that disk: {human(free)}")
        if no_room(free):
            return 2
    if a.deps:   # before the models: what stops pip shows within minutes, not after 55 GB
        log("\nthe app's Python packages")
        if run_deps(a.dry_run) != 0:
            log(f"\nresult: the app's Python packages are not in place (see above), so no model was downloaded.\n"
                f"Try again with: {deps_command(ctx)}")
            return 1
        if no_room(free_bytes(ctx.models)):   # the packages may stand on the same disk
            return 2
    for i, it in enumerate(todo, 1):
        log(f"[{i}/{len(todo)}] {it.name}: {it.file} ({human(it.e['size'])}) <- {it.e['url']}")
        if a.dry_run:
            continue
        try:
            it.state = install_item(it)
        except KeyboardInterrupt:
            log("\ninterrupted: run the same command again to continue where it stopped")
            return 130
        except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as ex:
            it.state, it.note = "failed", f"{ex.__class__.__name__}: {ex}"
        if it.state != "have":
            log(f"   ✗ {it.file}: {it.state}{' (' + it.note + ')' if it.note else ''}")
        else:
            log(f"   ✓ {it.file}")
    if any(it.kind == "program" for it in todo) and not a.dry_run:   # stamps of all archives are in: read the paths again
        for it in items:
            if it.kind == "program":
                it.check_program()

    # 🔍 the text finder: its 3 stock model files and one llama.cpp build for the stock pass. On by default; --no-finder
    # skips it. A missing finder never fails the run: everything else is installed and the pages are read the usual way.
    finder_ok = False
    if a.finder is not False and not a.check:
        finder_ok = install_finder(ctx, manifest, a)

    # config.toml: the translator's files and llama-server, where those lines are empty
    if not a.no_config and not a.dry_run and str(ctx.llm.get("mode") or "managed") != "external":
        values = {}
        for it in items:
            if it.key in ("llm.model_file", "llm.mmproj_file") and it.state == "have":
                values[it.key.split(".")[1]] = it.read_path
            if it.kind == "program" and it.state == "have":
                values["server_bin"] = it.read_path
                values["lib_dir"] = os.path.dirname(it.read_path)
        values = {k: v for k, v in values.items() if ctx.configured("llm." + k) != v}
        there = os.path.isfile(ctx.config_path)
        gpus = [] if a.skip_needs else (gpu_info() or [])
        # (the arguments for a small card belong to the translator model installed here, not to one of the user's own)
        small = bool(gpus) and max(m for _n, m, _d in gpus) < 20000 and (
            not there or any(it.key == "llm.model_file" and it.state == "have" for it in items))
        if values or (small and there):
            changed, new = update_config(ctx.config_path, values, small, False)
            keys = [c for c in changed if c != "args"]
            if keys:
                log(f"\n{'made' if new else 'completed'} {ctx.config_path}: {', '.join('llm.' + c for c in keys)}")
            if "args" in changed:
                log(f"{ctx.config_path}: llm.args was the example's own line and is now set for a graphics card under 20 GB "
                    '("--n-cpu-moe", "17": the translator runs partly on the processor)')
            left = [k for k in values if k not in changed]
            if left:
                log(f"\n{ctx.config_path} names other files for {', '.join('llm.' + k for k in left)}; to use the ones "
                    "installed now, set:\n" + "".join(f"  {k} = {toml_str(values[k])}\n" for k in left))
        # 🔍 the finder's own lines: outside the `if values` above, so they are written even when the translator's were
        # already right (a re-run, or a config.toml that only needs the finder's paths)
        if finder_ok:
            fvals = finder_config_values(ctx)
            if fvals:
                had = os.path.isfile(ctx.config_path)
                changed = update_config_section(ctx.config_path, "finder", fvals)
                if changed:
                    log(f"{'completed' if had else 'made'} {ctx.config_path}: "
                        + ", ".join("finder." + c for c in changed))

    count = table(items, "Models, fonts and programs")
    bad = 0 if a.skip_needs else check_needs(ctx, items)
    missing = sum(v for k, v in count.items() if k not in ("have", "configured", "not needed", "optional"))
    for it in items:
        if it.state in ("failed", "missing") and it.e.get("page"):
            log(f"  get it by hand from: {it.e['page']}  ({it.file} -> {it.dest})")
    if shipped_only:
        log("\ncomes with the app: copy " + ", ".join(f"`{it.e['dest'].rsplit('/', 1)[-1]}`"
                                                       for it in shipped_only) + " from the app's fonts/ folder"
            + (" (they are not downloaded)" if any(it.e.get("url") for it in todo) else ""))
    if missing:
        # ask the states *after* the downloads, not the list made before them. "Run again" only helps for a file
        # that has a url and is not in place (a failed / wrong-hash / still-missing one); a shipped-only file it cannot
        # bring, so when that is all that is absent the line says so and nothing more.
        if any(it.e.get("url") and it.state not in ("have", "configured", "not needed", "optional") for it in items):
            log("\nresult: not everything is in place: run the same command again to continue (downloads resume)")
        else:
            log("\nresult: not everything is in place")
        return 1
    log("\nresult: every file is in place" + ("" if not bad else f"; {bad} other need(s) above still missing"))
    start_cmd = "start.bat" if ctx.platform.startswith("windows") else "./start.sh"
    if not finder_ok and a.finder is not False:
        log("the 🔍 text finder is not ready (see its lines above): the app reads the pages the usual way")
    if a.start and not a.dry_run:
        if bad:
            log("not starting: " + start_cmd + " needs every other need above first")
            return 1
        log("starting the app: " + start_cmd + "   (Ctrl+C stops it)")
        py = venv_python() or sys.executable
        try:
            return subprocess.call([py, "-m", "transapp"], cwd=REPO)
        except KeyboardInterrupt:
            log("\nthe app stopped")
            return 0
    log("start the app: " + start_cmd + "  then open http://127.0.0.1:8190/")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
