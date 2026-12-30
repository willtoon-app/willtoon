# SPDX-License-Identifier: AGPL-3.0-only
"""tools/install.py and tools/models.json: the manifest is well-formed and names exactly the places the app reads; the
installer against a tiny made-up manifest served by a local HTTP server on a free port (and one file:// address): --check
downloads nothing, a .part is resumed with an HTTP range, an interrupted download continues, a server without ranges
starts over, a wrong hash is refused and reported, a font out of a zip, a program archive, config.toml completed.
No real model is downloaded; no network beyond 127.0.0.1; no GPU (every run has --skip-needs). Run:
python tests/test_install.py"""
import contextlib
import hashlib
import http.server
import io
import json
import os
import re
import sys
import tarfile
import threading
import tomllib
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker, scratch_dir  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
import install as inst  # noqa: E402

from transapp import config as appcfg  # noqa: E402
from transapp.worker import fonts as wfonts  # noqa: E402

check = Checker()
os.environ["TRANSAPP_INSTALL_RETRY_WAIT"] = "0"
# the toolkit look-up off PATH (find_nvcc) must not see this machine's /usr/local/cuda-*: the tests choose what exists
inst.NVCC_ROOT = ""
os.environ.pop("TRANSAPP_CONFIG", None)

# ---------------------------------------------------------------- 1. the real manifest
with open(os.path.join(REPO, "tools", "models.json"), encoding="utf-8") as f:
    M = json.load(f)
files = M["files"]
# install.select() reads "files" + "optional". The optional ones are the text finder's models: not needed to translate,
# never counted as missing, and with no download source yet (they go in place by hand). Their own rules are below; the
# checks here are about the entries with a source.
optional = M.get("optional", [])
KEYS = ("name", "page", "sha256", "size", "dest", "licence", "needed_for")
check(all(all(e.get(k) not in (None, "") for k in KEYS) for e in files), f"every entry has {', '.join(KEYS)}")
# a shipped-only entry (fonts/ carries it; no source this installer can read) names no url and says why
shipped_only = [e for e in files if not e.get("url")]
check(all(e.get("shipped_only") for e in shipped_only) and all(e.get("url", "").startswith("https://") for e in files if e.get("url")),
      f"every entry has a url, or is shipped-only with the reason ({len(shipped_only)} shipped-only)")
check(all(re.fullmatch(r"[0-9a-f]{64}", e["sha256"]) and isinstance(e["size"], int) and e["size"] > 0 for e in files),
      "every sha256 is 64 hex digits, every size a positive integer")
check(all(e["page"].startswith("https://") for e in files), "every page is https")
# the re-fetch sources. A google/fonts url is pinned to a commit, and a file from an archive names the member
check(all("/google/fonts/" not in e.get("url", "") or re.search(r"/google/fonts/[0-9a-f]{40}/", e["url"])
          for e in files if e.get("url")),
      "every google/fonts url is pinned to a commit, never to main")
check(len([e for e in files if "/google/fonts/" in e.get("url", "")]) >= 6,
      "the newer Google Fonts entries are all still in the list (and pinned)")
arch_fonts = [e for e in files if e["kind"] == "font" and e.get("archive", {}).get("member")]
check(arch_fonts and all(e["archive"].get("type") == "zip" and e["archive"].get("size") and e["archive"]["member"].lower().endswith((".ttf", ".otf"))
                         for e in arch_fonts),
      f"a font out of an archive names type / member / size ({len(arch_fonts)})")
check(any(e["name"] == "lxgw-marker-gothic" and e["archive"]["member"].endswith("fonts/ttf/LXGWMarkerGothic-Regular.ttf")
          for e in files),
      "LXGW Marker Gothic names its ttf member (the zip holds two files of that name; the ttf/ one is the shipped one)")
check({e["name"] for e in shipped_only} == {"resource-han-rounded-cn", "resource-han-rounded-tw", "willtoon-signs"},
      f"the two .7z fonts and the font of the picture signs, which is made here, are the shipped-only entries ({sorted(e['name'] for e in shipped_only)})")
check(len({(e["dest"], e.get("platform")) for e in files}) == len(files), "no dest twice (per platform)")
check(all(e["dest"].split("/", 1)[0] in ("models", "fonts") and ".." not in e["dest"].split("/") for e in files),
      "every dest is under models/ or fonts/")
# each entry carries the date its licence was read; the 2026-11-24 sweep is the base, and an entry added later (the Russian
# recogniser, 2026-11-28) carries its own date — every one must be a real ISO date, none older than the manifest.
check(all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", e.get("licence_read") or "") for e in files),
      "every licence line has the date it was read")
check(all((e.get("licence_read") or "") >= "2026-11-24" for e in files), "no licence date is older than the manifest")
check(all(e.get("kind") in ("model", "font", "program") for e in files), "every entry has a kind")

# every dest is a place the app reads
models = {e["dest"][len("models/"):]: e for e in files if e["kind"] == "model" and not e.get("config_key")}
# the optional entries are the text finder's models (install.select reads them too): their dests are the worker's paths
# (unlike the required models, these DO carry config_key: they are the [finder] paths, not the translator's)
opt_models = {e["dest"][len("models/"):]: e for e in optional if e.get("kind") == "model"}
# what the worker opens under paths.models (transapp/worker: detect.py, ocr.py + paddle_ocr.py, inpaint.py, finder.py)
wanted = {
    "koharu-layout-highres/config.json", "koharu-layout-highres/model.safetensors",
    "manga-ocr-base/config.json", "manga-ocr-base/preprocessor_config.json", "manga-ocr-base/pytorch_model.bin", "manga-ocr-base/special_tokens_map.json", "manga-ocr-base/tokenizer_config.json", "manga-ocr-base/vocab.txt",
    "lama/anime-manga-big-lama.pt",
    "ocr/paddle-det/inference.onnx", "ocr/paddle-det/inference.yml",
    "ocr/paddle-ko/inference.onnx", "ocr/paddle-ko/inference.yml",
    "ocr/paddle-en/inference.onnx", "ocr/paddle-en/inference.yml",
    "ocr/paddle-ru/inference.onnx", "ocr/paddle-ru/inference.yml",
    "ocr/paddle-latin/inference.onnx", "ocr/paddle-latin/inference.yml",
    "ocr/paddle-cyr/inference.onnx", "ocr/paddle-cyr/inference.yml",
    "qwen4/Qwen4-35B-A3B-p152s-00001-of-00002.gguf", "qwen4/Qwen4-35B-A3B-p152s-00002-of-00002.gguf", "qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", "qwen4/mmproj-F16.gguf",
}
check(set(models) | set(opt_models) == wanted,
      f"the model files = exactly what the worker opens (MODEL_FILES, {len(wanted)} files; "
      f"{len(models)} with a source, {len(opt_models)} optional)")
check(not (set(models) & set(opt_models)), "no file is listed both as required and as optional")
# an optional model: the finder's, never needed to translate, and it says why it is optional. A published one (the stock
# pass) has a url; the unpublished fast copy has none (checked further down, with the rest of the real manifest).
check(all(e.get("optional")
          and e.get("config_key", "").startswith("finder.") if e.get("config_key") else True
          for e in optional if e.get("kind") == "model")
      and all(e.get("size", 0) > 0 and re.fullmatch(r"[0-9a-f]{64}", e["sha256"])
              for e in optional if e.get("kind") == "model"),
      f"the finder's {len(opt_models)} models are optional, say why, and carry a size and sha256")
check({e["config_key"] for e in optional if e.get("config_key")} ==
      {"finder.fast_model", "finder.stock_model", "finder.stock_mmproj"},
      "the optional models name the [finder] keys they go to (one projector serves both passes)")
keyed = [e for e in files if e.get("config_key")]
check({e["config_key"] for e in keyed} == {"llm.model_file", "llm.mmproj_file", "llm.server_bin"}
      and all(k.split(".")[1] in appcfg.DEFAULTS["llm"] for k in (e["config_key"] for e in keyed)),
      "the translator's GGUF pair and llama-server go where llm.model_file / mmproj_file / server_bin name them")
check(sorted(e["dest"].rsplit("/", 1)[1] for e in keyed if e["kind"] == "model")
      == sorted(["gemma-4-26B-A4B-it-ultra-uncensored-heretic-Q4_K_S.gguf", "gemma-4-26B-A4B-it-mmproj-BF16.gguf"]),
      "the GGUF pair = the translator model's two files")
font_files = {n for ent in wfonts.FONTS.values() for n in ent[0]}
mf = {e["dest"].rsplit("/", 1)[1] for e in files if e["kind"] == "font"}
check(mf <= font_files, "every font in the manifest is one worker/fonts.py looks up")
shipped = {n for n in os.listdir(os.path.join(REPO, "fonts")) if n.lower().endswith((".ttf", ".otf", ".ttc"))}
check(shipped == mf, f"every font in fonts/ is in the manifest and back ({len(shipped)})")
check(inst.FALLBACK_FONTS["Korean"] in shipped and set(wfonts.SYSTEM_DIRS) <= set(inst.SYSTEM_FONT_DIRS),
      "the Korean full-coverage font is shipped; the installer looks in every system font folder the worker does")
progs = [e for e in files if e["kind"] == "program"]
check(progs and all(e.get("platform") and e.get("archive", {}).get("extract_to", "").startswith("models/") for e in progs),
      "program archives name their platform and unpack under models/")
with open(os.path.join(REPO, "requirements.txt"), encoding="utf-8") as f:
    req = f.read()
req_pins = [ln.strip() for ln in req.splitlines() if ln.strip() and not ln.startswith("#")]
req_want = [p for p in inst.APP_PIP + inst.APP_ONLY_PIP if p.split("==")[0] in
            ("aiohttp", "pillow", "libarchive-c", "psd-tools", "photoshopapi")]
check(req_pins == req_want and ">=" not in req and "gallery-dl" not in req and not hasattr(inst, "LINKS_PIP"),
      f"requirements.txt holds the installer's exact versions, no ranges, and no link reader ({req_pins})")
check(all(e["archive"].get("size") for e in files if e.get("archive", {}).get("member")),
      "a file that is one member of a zip names the zip's size (no size = not fetched)")
total = sum(e["size"] for e in files if e["kind"] == "model")
check(17_000_000_000 < total < 18_000_000_000, f"the model files add up to {total / 1e9:.2f} GB (about 17.5 GB)")

# ---------------------------------------------------------------- 2. a made-up manifest on a local server
T = scratch_dir("install", "inst_")  # gone after a passing run (Checker.done)


def blob(n, seed):
    out, x = bytearray(), seed
    while len(out) < n:
        x = hashlib.sha256(x.to_bytes(8, "big")).digest()
        out += x
        x = int.from_bytes(x[:8], "big")
    return bytes(out[:n])


A, B, C, E, D = blob(300_000, 1), blob(200_000, 2), blob(50_000, 3), blob(250_000, 4), blob(20_000, 5)
G = blob(120_000, 6)     # a made-up "GGUF"
FONT = blob(40_000, 7)
zbuf = io.BytesIO()
with zipfile.ZipFile(zbuf, "w") as z:
    z.writestr("Fake_v1/FakeFont-M.ttf", FONT)
    z.writestr("Fake_v1/OFL.txt", "made-up licence text")
ZIP = zbuf.getvalue()
tbuf = io.BytesIO()
with tarfile.open(fileobj=tbuf, mode="w:gz") as t:
    for name, data, mode in (("llama-b0/llama-server", b"#!/bin/sh\necho fake\n", 0o755), ("llama-b0/libggml.so", b"x" * 99, 0o644)):
        ti = tarfile.TarInfo(name)
        ti.size, ti.mode = len(data), mode
        t.addfile(ti, io.BytesIO(data))
TAR = tbuf.getvalue()
ebuf = io.BytesIO()
with tarfile.open(fileobj=ebuf, mode="w:gz") as t:
    ti = tarfile.TarInfo("../escape.txt")
    ti.size = 3
    t.addfile(ti, io.BytesIO(b"bad"))
EVIL = ebuf.getvalue()
SERVED = {"a.bin": A, "b.bin": B, "c.bin": C, "e.bin": E, "g.gguf": G, "font.zip": ZIP, "llama.tar.gz": TAR, "evil.tar.gz": EVIL}
LOG, CUT_DONE = [], set()
SENT, ENDLESS = [0], 48 * 1024 * 1024


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        mode, _, name = self.path.strip("/").partition("/")
        LOG.append((self.path, self.headers.get("Range")))
        data = SERVED.get(name)
        if data is None:
            self.send_error(404)
            return
        rng = self.headers.get("Range")
        if rng and mode != "norange":
            start = int(rng.split("=")[1].split("-")[0])
            if start >= len(data):
                self.send_response(416)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:])
            return
        if mode == "endless":   # a wrong mirror: no length, far more bytes than the list says
            self.send_response(200)
            self.end_headers()
            try:
                while SENT[0] < ENDLESS:
                    self.wfile.write(b"\0" * 65536)
                    SENT[0] += 65536
            except OSError:
                pass
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if mode == "cut" and name not in CUT_DONE:   # the connection drops half-way, once
            CUT_DONE.add(name)
            self.wfile.write(data[: len(data) // 2])
            self.wfile.flush()
            return
        self.wfile.write(data)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}"
FILEDIR = os.path.join(T, "served")
os.makedirs(FILEDIR)
with open(os.path.join(FILEDIR, "d.bin"), "wb") as f:
    f.write(D)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def ent(name, dest, url, data, **kw):
    return {"name": name, "kind": kw.pop("kind", "model"), "dest": dest, "url": url, "page": "https://example.invalid/" + name,
            "size": len(data), "sha256": sha(data), "licence": "made-up", "licence_read": "2026-11-24",
            "needed_for": "the test", **kw}


fake = {"read": "2026-11-24", "files": [
    ent("alpha", "models/alpha/a.bin", URL + "/plain/a.bin", A),
    ent("beta", "models/beta/b.bin", URL + "/norange/b.bin", B),
    {**ent("gamma", "models/gamma/c.bin", URL + "/plain/c.bin", C), "sha256": "0" * 64},   # wrong hash on purpose
    ent("delta", "models/delta/d.bin", "file://" + os.path.join(FILEDIR, "d.bin").replace(os.sep, "/"), D),
    ent("eps", "models/eps/e.bin", URL + "/cut/e.bin", E),
    ent("llm", "models/llm/g.gguf", URL + "/plain/g.gguf", G, config_key="llm.model_file"),
    {**ent("fakefont", "fonts/FakeFont-M.ttf", URL + "/plain/font.zip", FONT, kind="font"),
     "archive": {"type": "zip", "member": "Fake_v1/FakeFont-M.ttf", "size": len(ZIP)}},
    # a font with no re-fetch source (the real .7z entries): shipped-only, never downloaded
    {"name": "shippedfont", "kind": "font", "dest": "fonts/ShippedFont-M.ttf", "page": URL + "/",
     "shipped_only": "comes with the app in fonts/ (no source this installer reads)",
     "size": len(FONT), "sha256": hashlib.sha256(FONT).hexdigest(), "licence": "SIL Open Font License 1.1",
     "licence_read": "2026-11-24", "needed_for": "a made-up shipped-only face"},
    {**ent("llama.cpp", "models/llama.cpp/llama.tar.gz", URL + "/plain/llama.tar.gz", TAR, kind="program"),
     "platform": "test-x64", "config_key": "llm.server_bin",
     "archive": {"type": "tar.gz", "extract_to": "models/llama.cpp/b0", "role": "main"}},
    {**ent("llama.cpp", "models/llama.cpp/other.zip", URL + "/plain/nothing.zip", b"z", kind="program"),
     "platform": "other-x64", "config_key": "llm.server_bin", "archive": {"type": "zip", "extract_to": "models/llama.cpp/b0"}},
    {**ent("evil", "models/llama.cpp/evil.tar.gz", URL + "/plain/evil.tar.gz", EVIL, kind="program"),
     "platform": "evil-x64", "config_key": "llm.server_bin",
     "archive": {"type": "tar.gz", "extract_to": "models/llama.cpp/bad", "role": "main"}},
]}
MAN = os.path.join(T, "fake_models.json")
with open(MAN, "w", encoding="utf-8") as f:
    json.dump(fake, f)
MOD, FON, CFG = os.path.join(T, "models"), os.path.join(T, "fonts"), os.path.join(T, "config.toml")


def run(*args, platform="test-x64"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", MAN, "--dest", MOD, "--fonts", FON, "--config", CFG, "--skip-needs",
                        "--platform", platform, *args])
    return rc, out.getvalue()


def p(*parts):
    return os.path.join(T, *parts)


def read(path):
    with open(path, "rb") as f:
        return f.read()


# --check on nothing: everything missing, no request, no file
rc, out = run("--check")
check(rc == 1 and not LOG and not os.path.exists(MOD) and not os.path.exists(CFG),
      "--check with nothing there: exit 1, no download, nothing written")
check(out.count("missing") >= 9 and "9 missing" in out, "--check lists all 9 files of this platform as missing")
_shipped_rows = [ln for ln in out.splitlines() if "shippedfont" in ln]   # (the note itself holds parentheses)
check(_shipped_rows and "miss" in _shipped_rows[0] and "shipped only: comes with the app in fonts/" in _shipped_rows[0],
      "--check's row for the shipped-only entry says it ships with the app (not a download to fetch)")
check("other-x64" not in out and "nothing.zip" not in out, "another platform's program is not listed")
rc, out = run("--list")
check(rc == 0 and not LOG and "fetch" in out and "page: https://example.invalid/alpha" in out and "made-up" in out,
      "--list: what would be fetched, licence, page; no request")
# a shipped-only entry is listed as "shipped", not "fetch", and its size is not in "to fetch"
_list_shipped = [ln for ln in out.splitlines() if "shippedfont" in ln]
check(_list_shipped and _list_shipped[0].lstrip().startswith("shipped"),
      f"--list: the shipped-only entry is listed as shipped ({_list_shipped[0][:22].strip() if _list_shipped else 'no row'})")
_list_total = [ln for ln in out.splitlines() if "to fetch:" in ln]
_want_fetch = sum(e["size"] for e in fake["files"] if e.get("url") and e.get("platform", "test-x64") == "test-x64")
check(_list_total and inst.human(_want_fetch) in _list_total[0] and "fetch      shippedfont" not in out,
      f"--list: 'to fetch' leaves the shipped-only entry out ({_list_total[0].split(';')[0].strip() if _list_total else '?'}"
      f", every url file = {inst.human(_want_fetch)})")


# a .part from an earlier run is resumed with a range
os.makedirs(p("models", "alpha"))
with open(p("models", "alpha", "a.bin.part"), "wb") as f:
    f.write(A[:100_000])
rc, out = run("--only", "alpha", "--no-config")
check(rc == 0 and read(p("models", "alpha", "a.bin")) == A and not os.path.exists(p("models", "alpha", "a.bin.part")),
      "alpha: resumed from its .part, right bytes, .part gone")
check(LOG == [("/plain/a.bin", "bytes=100000-")], f"alpha: one request with Range bytes=100000- ({LOG})")

# a dropped connection: the same run continues where it stopped
LOG.clear()
rc, out = run("--only", "eps", "--no-config")
check(rc == 0 and read(p("models", "eps", "e.bin")) == E, "eps: complete after the connection dropped half-way")
check(len(LOG) == 2 and LOG[0][1] is None and LOG[1][1] == f"bytes={len(E) // 2}-",
      f"eps: the second request continued at the half ({LOG})")

# a server without ranges: the part starts over (a stale part with wrong bytes is not kept)
os.makedirs(p("models", "beta"))
with open(p("models", "beta", "b.bin.part"), "wb") as f:
    f.write(b"\0" * 50_000)
LOG.clear()
rc, out = run("--only", "beta", "--no-config")
check(rc == 0 and read(p("models", "beta", "b.bin")) == B, "beta: the server ignored the range; the file started over and is right")

# a wrong hash is refused and reported
LOG.clear()
rc, out = run("--only", "gamma", "--no-config")
check(rc == 1 and not os.path.exists(p("models", "gamma", "c.bin")) and not os.path.exists(p("models", "gamma", "c.bin.part")),
      "gamma: wrong hash -> no file, no .part, exit 1")
check("c.bin: wrong hash" in out and re.search(r"\n  wrong hash[^\n]*?\s{2}gamma\s", out) is not None, "gamma: the report says wrong hash")

# everything else in one run: file://, a font out of a zip, the GGUF, llama-server; config.toml made from the example
LOG.clear()
rc, out = run()
check(read(p("models", "delta", "d.bin")) == D, "delta: a file:// address works")
check(read(p("fonts", "FakeFont-M.ttf")) == FONT and not any(n.endswith(".part") for n in os.listdir(p("fonts"))),
      "fakefont: the member came out of the zip, the zip is gone")
# the shipped-only entry is not fetched (no url), is not in the download list, writes nothing, and gets its
# own line saying to copy it from the app's fonts/ folder
check(not os.path.exists(p("fonts", "ShippedFont-M.ttf"))
      and "shippedfont" not in "".join(ln for ln in out.splitlines() if "to download:" in ln)
      and "comes with the app: copy `ShippedFont-M.ttf`" in out,
      "shippedfont: the shipped-only entry is not fetched or counted, and its line says to copy it from fonts/")
srv_bin = p("models", "llama.cpp", "b0", "llama-b0", "llama-server")
check(os.path.isfile(srv_bin) and os.access(srv_bin, os.X_OK) and os.path.isfile(p("models", "llama.cpp", "b0", "installed.json"))
      and not os.path.exists(p("models", "llama.cpp", "llama.tar.gz.part")), "llama.cpp: unpacked, executable, stamped, archive gone")
with open(CFG, "rb") as f:
    cfg = tomllib.load(f)
check(cfg["llm"]["model_file"] == p("models", "llm", "g.gguf") and cfg["llm"]["server_bin"] == srv_bin
      and cfg["llm"]["lib_dir"] == os.path.dirname(srv_bin), "config.toml made: llm.model_file, server_bin, lib_dir")
check(cfg["server"]["port"] == 8190 and cfg["llm"]["mode"] == "managed" and cfg["llm"]["args"] == ["-ngl", "99"],
      "config.toml keeps config.example.toml's other lines")
check(rc == 1 and "gamma" in out and "1 wrong hash" in out, "the run's table still shows gamma's wrong hash and exits 1")

# --check after the install: have / wrong hash; a damaged file is found
with open(p("models", "beta", "b.bin"), "r+b") as f:
    f.write(b"X")
LOG.clear()
rc, out = run("--check")
check(rc == 1 and not LOG, "--check after the install: no request")
rows = {}
for ln in out.splitlines():
    for nm in ("alpha", "beta", "gamma", "delta", "eps", "llm", "fakefont", "llama.cpp"):
        m = re.match(r"  (\S.*?)\s{2,}" + re.escape(nm) + r"\s", ln)
        if m:
            rows[nm] = m.group(1).split(" (")[0]
check(rows.get("alpha") == "have" and rows.get("delta") == "have" and rows.get("llm") == "have" and rows.get("fakefont") == "have"
      and rows.get("llama.cpp") == "configured", f"--check: have for the good files, llama-server as configured ({rows})")
check(rows.get("beta") == "wrong hash" and rows.get("gamma") == "missing", "--check: the damaged file = wrong hash, gamma missing")
check(out.splitlines()[-1].startswith("result: 3 file(s) missing or wrong"), "--check ends with a one-line result")

# config.toml lines set by the user are never changed
os.remove(CFG)
other = p("my_own.gguf")
with open(other, "wb") as f:
    f.write(b"another model of the user's choice")
with open(CFG, "w", encoding="utf-8") as f:
    f.write(f'[llm]\nmodel_file = {json.dumps(other)}\nserver_bin = ""\n')
rc, out = run("--only", "llm", "--only", "program")
with open(CFG, "rb") as f:
    cfg = tomllib.load(f)
check(cfg["llm"]["model_file"] == other and cfg["llm"]["server_bin"] == srv_bin, "a user's own model_file stays; the empty server_bin is filled")
check(re.search(r"configured\s+\(another file than the manifest's \(wrong size\)\)\s+llm", out) is not None,
      "a user's own GGUF is reported as configured, not as an error")

# update_config: a new file for a small card gets the 12 GB arguments; a missing [llm] is added
c2 = p("c2.toml")
changed, new = inst.update_config(c2, {"model_file": "/x/m.gguf"}, True, False)
with open(c2, "rb") as f:
    c = tomllib.load(f)
check(new and c["llm"]["model_file"] == "/x/m.gguf" and c["llm"]["args"] == ["-ngl", "99", "--n-cpu-moe", "17"],
      "a new config.toml for a card under 20 GB: --n-cpu-moe 17 (config.example.toml's 12 GB line)")

# … and so does a config.toml that was there, as long as its args line is still the example's own
_ex = read(os.path.join(REPO, "config.example.toml")).decode("utf-8")
_exline = next(ln for ln in _ex.splitlines() if ln.startswith("args ="))
CS = p("cs.toml")


def small_run(text, *args, mib=12288):
    """An install beside a config.toml with this text, on a card with `mib` (None = no card). -> (the file after it, output)"""
    with open(CS, "w", encoding="utf-8") as fh:
        fh.write(text)
    saved, out = (inst.gpu_info, inst.check_needs), io.StringIO()
    inst.gpu_info = lambda: [("a card", mib, "580.1")] if mib else None
    inst.check_needs = lambda *a: 0
    try:
        with contextlib.redirect_stdout(out):
            inst.main(["--manifest", MAN, "--dest", MOD, "--fonts", FON, "--config", CS, "--platform", "test-x64", "--no-finder",
                       "--only", "llm", "--only", "program", *args])
    finally:
        inst.gpu_info, inst.check_needs = saved
    return read(CS).decode("utf-8"), out.getvalue()


def args_of(text):
    return tomllib.loads(text)["llm"]["args"]


FITS = ["-ngl", "99", "--n-cpu-moe", "17"]
_said = lambda out: [ln for ln in out.splitlines() if "llm.args" in ln]   # noqa: E731
_done, out = small_run(_ex)
_diff = [a for a, b in zip(_ex.splitlines(), _done.splitlines()) if a != b]
check(args_of(_done) == FITS and len(_said(out)) == 1 and "under 20 GB" in _said(out)[0],
      f"a copied config.example.toml on a 12 GB card: the example's args line gives way, said in one line ({_said(out)})")
check(len(_ex.splitlines()) == len(_done.splitlines())
      and {ln.split(" =")[0] for ln in _diff} <= {"args", "model_file", "mmproj_file", "server_bin", "lib_dir"} and _exline in _diff,
      "…and nothing else but the lines the installer fills")
_again, out = small_run(_done)
check(_again == _done and not _said(out), "…a second run changes and says nothing")
_later, out = small_run(_done.replace(next(ln for ln in _done.splitlines() if ln.startswith("args =")), _exline))
check(_later == _done and len(_said(out)) == 1 and "completed" not in out, "a file whose other lines are right already gets it too")
# A first install, as bootstrap leaves it to `./install.sh --start` (--deps --start): no config.toml yet, and no .venv
# when the installer starts. The installer's own Python has none of the packages; .venv's, made by this run, has all.
_venv = p("first", "venv", "python")
_probed, _started = [], []
_saved = (inst.gpu_info, inst.probe_python, inst.deps_problem, inst.run_deps, inst.VENV_PYTHONS, inst.subprocess.call)


def _made_venv(dry):
    os.makedirs(os.path.dirname(_venv), exist_ok=True)
    with open(_venv, "w", encoding="utf-8") as fh:
        fh.write("")
    return 0


def _probe(py, mods):
    _probed.append(py)
    return {"version": [3, 12, 9], "missing": [] if py == _venv else list(mods), "torch": "2", "torch_cuda": "13.0"}


inst.gpu_info = lambda: [("a card", 12288, "580.1")]
inst.probe_python, inst.deps_problem, inst.run_deps, inst.VENV_PYTHONS = _probe, lambda: None, _made_venv, (_venv, _venv)
out = io.StringIO()
try:
    inst.subprocess.call = lambda cmd, **kw: _started.append(cmd) or 0
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", MAN, "--dest", MOD, "--fonts", FON, "--config", p("first", "config.toml"),
                        "--platform", "test-x64", "--no-finder", "--only", "llm", "--only", "program", "--deps", "--start"])
finally:
    (inst.gpu_info, inst.probe_python, inst.deps_problem, inst.run_deps, inst.VENV_PYTHONS, inst.subprocess.call) = _saved
out = out.getvalue()
check(_probed == [_venv] and "page worker's Python" not in out and "other need" not in out,
      f"a first install (no config.toml yet): only .venv's Python is asked for the packages ({len(_probed)} asked)")
check(rc == 0 and _started == [[_venv, "-m", "transapp"]] and "not starting" not in out,
      f"…and --start (bootstrap's one line) starts the app with it (exit {rc}, {len(_started)} start)")

for _mine in ('args = ["-ngl", "99"]', 'args = ["-ngl", "99"]   # fits on mine', 'args = ["-ngl", "60"]', _exline.replace('"99"', '"98"', 1),
              "# " + _exline):
    _t, out = small_run(_ex.replace(_exline, _mine))
    check(_mine in _t.splitlines() and "n-cpu-moe\", \"17\"]   # set by" not in _t and not _said(out), f"a line the user changed stays: {_mine[:44]}")
for _mib in (24576, None):
    _t, out = small_run(_ex, mib=_mib)
    check(_exline in _t.splitlines() and not _said(out) and "completed" in out, f"a big card, or none that can be read: the line stays ({_mib})")
_t, out = small_run(_ex.replace('model_file = ""', f"model_file = {json.dumps(other)}", 1))
check(_exline in _t.splitlines() and not _said(out), "beside a model file of the user's own the line stays")
_t, out = small_run(_ex, "--no-config")
check(_t == _ex and not _said(out), "--no-config: the file is not touched")
c3 = p("c3.toml")
with open(c3, "w", encoding="utf-8") as f:
    f.write('[server]\nport = 8191\n')
inst.update_config(c3, {"server_bin": "C:\\llama\\llama-server.exe"}, False, False)
with open(c3, "rb") as f:
    c = tomllib.load(f)
check(c["server"]["port"] == 8191 and c["llm"]["server_bin"] == "C:\\llama\\llama-server.exe",
      "no [llm] yet: added; a Windows path survives TOML quoting")

# an archive that writes outside its folder is refused
os.remove(CFG)   # else llama-server counts as configured and nothing is fetched
rc, out = run("--only", "evil", "--no-config", platform="evil-x64")
check(rc == 1 and not os.path.exists(p("models", "escape.txt")) and "unsafe path" in out, "an archive entry with ../ is refused")

# --check hashes llama-server itself (the install recorded its hash), so a damaged or replaced one is not "have"
with open(p("models", "llama.cpp", "b0", "installed.json"), encoding="utf-8") as f:
    _st = json.load(f)
check(_st.get("server_sha256") == inst.sha256_of(srv_bin), "the install records llama-server's own hash in installed.json")


def _llama_row(out):
    for ln in out.splitlines():
        m = re.match(r"  (\S.*?)\s{2,}llama\.cpp\s", ln)
        if m:
            return m.group(1)
    return ""


rc, out = run("--check", "--no-config")
check(_llama_row(out).startswith("have"), f"--check: the untouched llama-server is have ({_llama_row(out)!r})")
_good = read(srv_bin)
with open(srv_bin, "wb") as f:
    f.write(b"NOT THE REAL BINARY")
rc, out = run("--check", "--no-config")
check(_llama_row(out).startswith("wrong hash") and "not the file that was installed" in out,
      f"--check: a replaced llama-server is a wrong hash, with what to do ({_llama_row(out)!r})")
with open(srv_bin, "wb") as f:
    f.write(_good)

# --dry-run downloads nothing; --only with an unknown name says the names
LOG.clear()
os.remove(p("models", "alpha", "a.bin"))
rc, out = run("--dry-run", "--only", "alpha")
check(not LOG and not os.path.exists(p("models", "alpha", "a.bin")) and "[1/1] alpha" in out, "--dry-run: says, does not fetch")
rc, out = run("--only", "nosuch")
check(rc == 2 and "names: alpha" in out, "--only with an unknown name lists the names")

# a server that sends more than the list says is cut off; nothing stays
os.environ["TRANSAPP_INSTALL_ATTEMPTS"] = "1"
over = p("over.bin.part")
ok = inst.download(URL + "/endless/a.bin", over, 100_000, "over")
check(not ok and not os.path.exists(over) and SENT[0] < ENDLESS // 2,
      f"a download longer than the listed size stops there and is deleted ({SENT[0] // 1024} KB left the server of {ENDLESS // 1024})")
del os.environ["TRANSAPP_INSTALL_ATTEMPTS"]

# a zip member longer than the list says: refused before a byte is written; the copy itself never passes the limit
zp, outp = p("limit.zip"), p("limit_member.part")
with open(zp, "wb") as f:
    f.write(ZIP)
try:
    inst.extract_member(zp, "Fake_v1/FakeFont-M.ttf", outp, len(FONT) - 1)
    refused = False
except ValueError as ex:
    refused = "larger than the list says" in str(ex)
check(refused and not os.path.exists(outp), "a zip member larger than its listed size is refused, nothing written")
inst.extract_member(zp, "Fake_v1/FakeFont-M.ttf", outp, len(FONT))
check(read(outp) == FONT, "a member of exactly the listed size comes out whole")

# a member entry whose archive has no size is not fetched at all
nosize = dict(fake, files=[{**ent("nosize", "fonts/NoSize-M.ttf", URL + "/plain/font.zip", FONT, kind="font"),
                            "archive": {"type": "zip", "member": "Fake_v1/FakeFont-M.ttf"}}])
with open(MAN, "w", encoding="utf-8") as f:
    json.dump(nosize, f)
LOG.clear()
rc, out = run("--only", "nosize", "--no-config")
check(rc == 1 and not LOG and not os.path.exists(p("fonts", "NoSize-M.ttf")) and "no size for the archive" in out,
      "a zip without a listed size: no request, no file, the reason in the report")

srv.shutdown()


# with only a shipped-only entry absent, the closing line has nothing to re-run and gives its own line
_only = os.path.join(T, "only_shipped.json")
with open(_only, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "read": "2026-11-24", "files": [dict(
        {k: v for k, v in e.items() if k != "url"}, shipped_only="comes with the app in fonts/")
        for e in fake["files"] if e.get("name") == "shippedfont"]}, f)
_out = io.StringIO()
with contextlib.redirect_stdout(_out):
    rc4 = inst.main(["--manifest", _only, "--dest", os.path.join(T, "o_d"), "--fonts", os.path.join(T, "o_f"),
                     "--config", os.path.join(T, "o_c.toml"), "--skip-needs", "--platform", "test-x64"])
out4 = _out.getvalue()
check(rc4 == 1 and "comes with the app" in out4 and "run the same command again" not in out4,
      "plain run: with only a shipped-only entry absent, no re-run is promised; its own line says to copy it")
check("result: not everything is in place" in out, "plain run: still says not everything is in place, exit 1")

# one entry that downloads fine, one shipped-only entry missing. Every download succeeds, so the closing line must
# not say "run the same command again" (it could not help); the copy line is given and the exit code is still 1.
_mixed = os.path.join(T, "mixed.json")
_fetched = [e for e in fake["files"] if e.get("name") == "delta"][0]   # a file:// download: it really succeeds here
_gone = [e for e in fake["files"] if e.get("name") == "shippedfont"][0]
_gone = dict({k: v for k, v in _gone.items() if k != "url"}, shipped_only="comes with the app in fonts/")
with open(_mixed, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "read": "2026-11-24", "files": [_fetched, _gone]}, f)
_md, _mf = os.path.join(T, "mx_d"), os.path.join(T, "mx_f")
_out = io.StringIO()
with contextlib.redirect_stdout(_out):
    rc5 = inst.main(["--manifest", _mixed, "--dest", _md, "--fonts", _mf, "--config", os.path.join(T, "mx_c.toml"),
                     "--skip-needs", "--platform", "test-x64"])
out5 = _out.getvalue()
check(rc5 == 1 and os.path.isfile(os.path.join(_md, "delta", "d.bin")),
      "the one downloadable entry was fetched (it is there), exit 1 for the absent shipped-only one")
check("comes with the app: copy `ShippedFont-M.ttf`" in out5,
      "the shipped-only file gets its copy line")
check("run the same command again" not in out5,
      "after successful downloads, a missing shipped-only file does not promise a re-run")
check("result: not everything is in place" in out5, "the closing line still says not everything is in place")

# ---------------------------------------------------------------- the 🔍 text finder
# Everything below is made up and served from 127.0.0.1: fake Qwen4 files, fake llama.cpp archives whose "llama-server"
# is a shell script that prints a version. No real download, no GPU, no network beyond the loopback.
# The server above is shut down by the earlier section (the rest of that part needs no network), so this starts its own.
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}"

FM1, FM2, FMM = blob(90_000, 21), blob(70_000, 22), blob(30_000, 23)   # the 3 "stock model files"


def finder_entry(dest, data, **kw):
    """One finder model: served under its own object name, so each entry's bytes and hash are its own."""
    return {**ent("qwen4-finder", dest, kw.pop("url", URL + "/plain/" + dest.rsplit("/", 1)[-1]), data, kind="model"),
            "licence": "apache-2.0 (model card, read 2026-12-07)", "licence_read": "2026-12-07",
            "optional": "the made-up finder models", **kw}


def finder_asset(plat, dest, url_name, data, extract, role="main"):
    return {**ent("llama.cpp-finder", dest, URL + "/plain/" + url_name, data, kind="program"),
            "platform": plat, "optional": "the made-up finder build", "finder_role": "stock",
            "archive": {"type": "tar.gz" if dest.endswith(".tar.gz") else "zip",
                        "extract_to": extract, "role": role}}


def server_script(version="version: 9000 (made up)", devices="CUDA", note=""):
    """A `llama-server` shell script like the real one in the two ways that matter here:
    - `--version` prints a version line (which proves nothing about the backend, exactly as in the real build);
    - `--list-devices` prints the device lines a GGML_BACKEND_DL build prints once its backend really loaded.
    devices = "CUDA" / "Vulkan" / "" (none). `note` is printed on stderr (a missing-library style failure)."""
    lines = ['#!/bin/sh', 'case "$1" in']
    lines += ['  --version) echo "' + version + '"; exit 0 ;;']
    if devices:
        lines += ['  --list-devices) echo "Available devices:"; '
                  'echo "' + devices + '0: NVIDIA GeForce RTX 2060 (12534 MiB, 12534 MiB free)"; exit 0 ;;']
    else:
        lines += ['  --list-devices) echo "ggml_backend_load_all: no backends loaded" >&2; exit 1 ;;']
    lines += ['esac', 'exit 0']
    body = "\n".join(lines) + "\n"
    if note:
        body = body.replace("#!/bin/sh", '#!/bin/sh\necho "' + note + '" >&2', 1)
    return body.encode()


def server_tar(version="version: 9000 (made up)", devices="CUDA", top="llama-b0",
               libs=("libggml.so",), note=""):
    """A tar.gz shaped like the official asset: a TOP FOLDER (llama-b12994/ on the real ones) holding llama-server and
    its libraries. `top=""` puts them at the archive root."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        pre = (top + "/") if top else ""
        entries = [(pre + "llama-server", server_script(version, devices, note), 0o755)]
        entries += [(pre + n, b"x" * 64, 0o644) for n in libs]
        for name, data, mode in entries:
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), mode
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def bad_server_tar():
    """A build whose llama-server cannot start at all: it must not be written to config."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        body = b'#!/bin/sh\necho "error while loading shared libraries: libggml.so: cannot open" >&2\nexit 127\n'
        for name, data in (("llama-b0/llama-server", body), ("llama-b0/libggml.so", b"x" * 64)):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o755
            t.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def cudart_tar():
    """The cudart asset: more libraries, its own top folder too."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name in ("cudart-12.8/libcudart.so.12", "cudart-12.8/libcublas.so.12",
                     "cudart-12.8/libcublasLt.so.12"):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = 32, 0o644
            t.addfile(ti, io.BytesIO(b"c" * 32))
    return buf.getvalue()


FGOOD = server_tar(libs=("libggml.so", "libggml-cuda.so"))               # a CUDA build, top folder llama-b0/
FVULK = server_tar("version: 8999 (made up)", devices="Vulkan", top="llama-b12994-vk",
                   libs=("libggml.so", "libggml-vulkan.so"))
FBAD = bad_server_tar()
FNODEV = server_tar(devices="", top="llama-b0")                          # starts, but no backend loaded
FWRONG = server_tar(devices="Vulkan", top="llama-b0")                    # a "CUDA" build that only finds Vulkan
FCUDART = cudart_tar()
for _fn, _data in (("Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", FM1),
                   ("Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", FM2), ("mmproj-F16.gguf", FMM)):
    SERVED[_fn] = _data        # each finder model is its own object, so its own hash is checkable
SERVED["fgood.tar.gz"] = FGOOD
SERVED["fbad.tar.gz"] = FBAD
SERVED["fvulk.tar.gz"] = FVULK
SERVED["fcudart.tar.gz"] = FCUDART
SERVED["fnodev.tar.gz"] = FNODEV
SERVED["fwrong.tar.gz"] = FWRONG

_opt = [
    finder_entry("models/qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", FM1, config_key="finder.stock_model"),
    finder_entry("models/qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", FM2),
    finder_entry("models/qwen4/mmproj-F16.gguf", FMM, config_key="finder.stock_mmproj"),
    # the unpublished fast copy: no url, must never be fetched
    {**ent("qwen4-finder", "models/qwen4/Qwen4-35B-A3B-p152s-00001-of-00002.gguf", "", FM1, kind="model"),
     "url": None, "page": "not published", "optional": "the fast pass's trimmed model, not published",
     "config_key": "finder.fast_model"},
    finder_asset("linux-x64", "models/llama.cpp/finder-stock/finder.tar.gz", "fgood.tar.gz", FGOOD,
                 "models/llama.cpp/finder-stock"),
    finder_asset("linux-x64", "models/llama.cpp/finder-stock/cudart.tar.gz", "fcudart.tar.gz", FCUDART,
                 "models/llama.cpp/finder-stock", role="beside"),
    finder_asset("linux-x64", "models/llama.cpp/finder-stock-vulkan/finder-v.tar.gz", "fvulk.tar.gz", FVULK,
                 "models/llama.cpp/finder-stock-vulkan"),
    finder_asset("windows-x64", "models/llama.cpp/finder-stock/finder-win.zip", "fgood.tar.gz", FGOOD,
                 "models/llama.cpp/finder-stock"),
    finder_asset("windows-x64", "models/llama.cpp/finder-stock/finder-bad.zip", "fbad.tar.gz", FBAD,
                 "models/llama.cpp/finder-stock"),
]
FMAN = os.path.join(T, "finder_models.json")
with open(FMAN, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "read": "2026-12-07", "files": [], "optional": _opt}, f)
FMD, FFD, FCFG = os.path.join(T, "fmodels"), os.path.join(T, "ffonts"), os.path.join(T, "fconfig.toml")


def frun(*args, platform="linux-x64"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", FMAN, "--dest", FMD, "--fonts", FFD, "--config", FCFG, "--skip-needs",
                        "--platform", platform, *args])
    return rc, out.getvalue()


def stock_model_files():
    return ("Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf",
            "mmproj-F16.gguf")


# --list names the finder's models and build, and does not count the unpublished fast copy as fetchable
rc, out = frun("--list")
check("qwen4-finder" in out and "llama.cpp-finder" in out, "--list names the finder's files and build")
check("not published" in out, "--list shows the fast copy as not published")
_sha_fetch = [ln for ln in out.splitlines() if "fetch" in ln]
check(all("p152s" not in ln for ln in _sha_fetch), "the unpublished fast copy is never listed as a fetch")

# a run with the finder: the 3 stock models and one build
rc, out = frun("--finder-build", "vulkan")
for fn in stock_model_files():
    check(os.path.isfile(os.path.join(FMD, "qwen4", fn)), f"the finder's model file is installed ({fn})")
check(not os.path.exists(os.path.join(FMD, "qwen4", "Qwen4-35B-A3B-p152s-00001-of-00002.gguf")),
      "the unpublished fast copy is NOT fetched")
# A: the real archives have a top folder (llama-b12994/…), so the build must be flattened into finder-stock/
_vs = os.path.join(FMD, "llama.cpp", "finder-stock", "llama-server")
check(os.path.isfile(_vs) and os.access(_vs, os.X_OK),
      "the archive's top folder is flattened: llama-server is directly in finder-stock/")
check(not os.path.isdir(os.path.join(FMD, "llama.cpp", "finder-stock", "llama-b12994-vk")),
      "…and the archive's own top folder is gone, not left inside")
check(inst.find_server_bin(inst.Ctx(type("A", (), {"config": None, "dest": FMD, "fonts": FFD,
                                                  "platform": "linux-x64"})())) == _vs,
      "find_server_bin (what config's default names) finds it")
check("VULKAN" not in out, "--finder-build vulkan asked for it, so no unmeasured-path warning")
_stamp = json.load(open(os.path.join(FMD, "llama.cpp", "finder-stock", "installed.json"), encoding="utf-8"))
check(_stamp.get("asset") == "fvulk.tar.gz" and _stamp.get("kind") == "vulkan",
      "the stamp names the asset and the backend kind")
check(_stamp.get("backends") == ["vulkan"], "…and the backend libraries actually installed")
# the finder's stamp records llama-server's own hash, and --check
# finds a replaced one
check(_stamp.get("server_sha256") == inst.sha256_of(_vs), "the finder's stamp records its llama-server's own hash")


def _finder_rows(out):
    return [ln for ln in out.splitlines() if "llama.cpp-finder" in ln]


rc, out = frun("--check")
check(any(ln.strip().startswith("have") for ln in _finder_rows(out)) and not any("wrong hash" in ln for ln in _finder_rows(out)),
      f"--check: the intact finder build is have ({[ln.split('  ')[1] if '  ' in ln else ln for ln in _finder_rows(out)][:3]})")
_vgood = read(_vs)
with open(_vs, "wb") as f:
    f.write(b"NOT THE REAL BINARY")
rc, out = frun("--check")
check(any("wrong hash" in ln for ln in _finder_rows(out)) and "not the file that was installed" in out,
      "--check: a replaced finder llama-server is a wrong hash, with what to do")
with open(_vs, "wb") as f:
    f.write(_vgood)
os.chmod(_vs, 0o755)

# the CUDA plan has two archives, main + cudart, each with its own top folder: both must end up flat in finder-stock/
CD = os.path.join(T, "finder_cudart")
out = io.StringIO()
with contextlib.redirect_stdout(out):
    inst.main(["--manifest", FMAN, "--dest", CD, "--fonts", FFD, "--config", os.path.join(T, "cd.toml"),
               "--skip-needs", "--platform", "linux-x64", "--finder-build", "cuda"])
_cdlive = os.path.join(CD, "llama.cpp", "finder-stock")
check(os.path.isfile(os.path.join(_cdlive, "llama-server")), "the CUDA plan's main archive is flattened")
check(all(os.path.isfile(os.path.join(_cdlive, n)) for n in
          ("libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12")),
      "…and the cudart archive's libraries sit BESIDE llama-server, not in a subfolder")
check(not os.path.isdir(os.path.join(_cdlive, "cudart-12.8")),
      "…with no archive top folder left behind")
check(not os.path.isdir(os.path.join(FMD, "llama.cpp", "finder-stock.new")) and
      not os.path.isdir(os.path.join(FMD, "llama.cpp", "finder-stock.old")),
      "the staging folders are gone once the build is in place")
# the build lands where [finder]'s DEFAULT lines already point, so a config needs no finder edit for it
check(inst.finder_config_values(inst.Ctx(type("A", (), {"config": None, "dest": FMD, "fonts": FFD,
                                                        "platform": "linux-x64"})())) == {},
      "a build at the default place needs no config edit")
check(not os.path.isfile(FCFG) or "stock_server_bin" not in open(FCFG, encoding="utf-8").read(),
      "…so the finder writes no config lines when the defaults are right")

# the Vulkan path is the last resort, and its cost is said plainly (measured 2026-12-07: +33 % s/page, and it missed text
# on 1 of 9 practice pages)
_saved_plan = (inst.libc_version, inst.driver_major, inst.cuda_version, inst.finder_toolchain)
try:
    inst.libc_version = lambda: (2, 35)      # too old for the official CUDA build
    inst.driver_major = lambda: 580
    inst.cuda_version = lambda: (0, 0)       # no CUDA toolkit
    inst.finder_toolchain = lambda: [("git", True, ""), ("cmake", True, ""), ("a C++ compiler", True, ""),
                                     ("the CUDA toolkit (nvcc)", False, "")]
    VCFG = os.path.join(T, "vulkwarn.toml")
    _vd = os.path.join(T, "finder_vw")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        inst.main(["--manifest", FMAN, "--dest", _vd, "--fonts", FFD, "--config", VCFG, "--skip-needs",
                   "--platform", "linux-x64"])
    outv = out.getvalue()
    check("Vulkan build: it works, but it is slower and can miss text on some pages" in outv,
          "the Vulkan path says plainly what it costs (measured, not guessed)")
    check("--finder-build source" in outv and "--finder-build cuda" not in outv and "cuda-toolkit-12-8" in outv
          and "12.4 or newer" in outv,
          "…and gives the CUDA toolkit steps (12.4+) and the command that compiles the CUDA build (not the glibc-2.38 asset)")
    # --finder-build cuda on a real host whose C library is too old (the real-download test on 22.04): refused before any
    # download, and a build already in place stays in use (no --platform: the check is for the real host only)
    if inst.platform_key().startswith("linux"):
        _saved_ok = inst.finder_installed_ok
        try:
            for kept_stamp in ({"kind": "cuda", "ref": "b12994"}, None):
                inst.finder_installed_ok = lambda ctx, _s=kept_stamp: _s
                _cd = os.path.join(T, "finder_cuda_old" + ("_kept" if kept_stamp else ""))
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    inst.main(["--manifest", FMAN, "--dest", _cd, "--fonts", FFD, "--config",
                               os.path.join(T, "cudaold.toml"), "--skip-needs", "--finder-build", "cuda"])
                outc = out.getvalue()
                check("needs glibc 2.38 and this system has 2.35, so nothing was downloaded" in outc
                      and "--finder-build source" in outc,
                      "--finder-build cuda on glibc 2.35 is refused before any download, naming the source build")
                check(not os.path.isdir(os.path.join(_cd, "llama.cpp", "finder-stock.new")),
                      "…and nothing was staged")
                if kept_stamp:
                    check("already in place stays in use (b12994, cuda)" in outc and "the finder stays off" not in outc,
                          "…a build already in place is said to stay in use (not 'the finder stays off')")
                else:
                    check("the finder stays off" in outc, "…with no build in place the finder is off, as said")
        finally:
            inst.finder_installed_ok = _saved_ok
finally:
    inst.libc_version, inst.driver_major, inst.cuda_version, inst.finder_toolchain = _saved_plan

# B: switching backends replaces the folder, never merges it (GGML_BACKEND_DL loads every libggml-*.so beside it, so a
# leftover Vulkan backend beside a CUDA one would give two device kinds and the wrong split)
SW = os.path.join(T, "finder_switch")

def _switch(dest, tar_name, build):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", FMAN, "--dest", dest, "--fonts", FFD, "--config",
                        os.path.join(T, "sw.toml"), "--skip-needs", "--platform", "linux-x64",
                        "--finder-build", build])
    return rc, out.getvalue()

# give the CUDA plan its own archive set: cuda = fgood (has libggml.so), vulkan = fvulk (has libggml-vulkan.so)
_cm = os.path.join(T, "switch_models.json")
_models = [e for e in _opt if e.get("kind") == "model"]
with open(_cm, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "read": "2026-12-07", "files": [], "optional": _models + [
        finder_asset("linux-x64", "models/llama.cpp/finder-stock/c.tar.gz", "fgood.tar.gz", FGOOD, "models/llama.cpp/finder-stock"),
        finder_asset("linux-x64", "models/llama.cpp/finder-stock-vulkan/v.tar.gz", "fvulk.tar.gz", FVULK, "models/llama.cpp/finder-stock-vulkan")]}, f)

def _run_switch(build):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        inst.main(["--manifest", _cm, "--dest", SW, "--fonts", FFD, "--config", os.path.join(T, "sw.toml"),
                   "--skip-needs", "--platform", "linux-x64", "--finder-build", build])
    return out.getvalue()

_live = os.path.join(SW, "llama.cpp", "finder-stock")
_run_switch("cuda")
check(inst.finder_backends(_live) == {"cuda"}, "a CUDA install has only the CUDA backend beside it")
_run_switch("vulkan")
check(inst.finder_backends(_live) == {"vulkan"},
      "switching to Vulkan leaves ONLY the Vulkan backend (the CUDA one is not merged in)")
_run_switch("cuda")
check(inst.finder_backends(_live) == {"cuda"},
      "…and switching back to CUDA leaves only the CUDA backend")
check(sorted(os.listdir(_live)).count("llama-server") == 1, "exactly one llama-server after three switches")

# a failed build leaves the working one untouched (staging, then swap)
_before = sorted(os.listdir(_live))
_bad = os.path.join(T, "switch_bad.json")
with open(_bad, "w", encoding="utf-8") as f:
    json.dump({"version": 1, "read": "2026-12-07", "files": [], "optional": _models + [
        finder_asset("linux-x64", "models/llama.cpp/finder-stock/bad.tar.gz", "fbad.tar.gz", FBAD,
                     "models/llama.cpp/finder-stock")]}, f)
out = io.StringIO()
with contextlib.redirect_stdout(out):
    inst.main(["--manifest", _bad, "--dest", SW, "--fonts", FFD, "--config", os.path.join(T, "sw.toml"),
               "--skip-needs", "--platform", "linux-x64", "--finder-build", "cuda"])
check(sorted(os.listdir(_live)) == _before, "a build that fails to start leaves the working finder-stock/ untouched")
check(not os.path.isdir(os.path.join(SW, "llama.cpp", "finder-stock.new")), "…and leaves no staging folder behind")

# D: --version proves nothing with GGML_BACKEND_DL; --list-devices must show a device of the expected kind
_cases = [("fnodev.tar.gz", FNODEV, "no device at all"),
          ("fwrong.tar.gz", FWRONG, "only a Vulkan device for a CUDA plan")]
for url_name, data, label in _cases:
    SERVED[url_name] = data
    case = os.path.join(T, "case_" + url_name.replace(".", "_"))
    cm = os.path.join(T, "cm_" + url_name + ".json")
    with open(cm, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "read": "2026-12-07", "files": [], "optional": _models + [
            finder_asset("linux-x64", "models/llama.cpp/finder-stock/x.tar.gz", url_name, data,
                         "models/llama.cpp/finder-stock")]}, f)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        inst.main(["--manifest", cm, "--dest", case, "--fonts", FFD, "--config", os.path.join(T, "c.toml"),
                   "--skip-needs", "--platform", "linux-x64", "--finder-build", "cuda"])
    o = out.getvalue()
    check("no device" in o or "not cuda" in o, f"a build with {label} is not accepted")
    _live_case = os.path.join(case, "llama.cpp", "finder-stock")
    check(not os.path.isdir(_live_case) or not os.listdir(_live_case),
          f"…and nothing is installed for it ({label})")

# C: a source build copies the CUDA runtime libraries (the toolkit does not put them on the loader's path)
TOOLKIT = os.path.join(T, "fakecuda")
for _rel, _names in (("bin", ["nvcc"]), ("lib64", ["libcudart.so.12.8.90", "libcublas.so.12.8.4.1",
                                                  "libcublasLt.so.12.8.4.1", "libcudart.so.12"])):
    os.makedirs(os.path.join(TOOLKIT, _rel), exist_ok=True)
    for _n in _names:
        _p = os.path.join(TOOLKIT, _rel, _n)
        with open(_p, "wb") as _f:
            _f.write(b"\x7fELF" + _n.encode() * 4)
        os.chmod(_p, 0o755)
_saved_which = inst.shutil.which
inst.shutil.which = lambda n: os.path.join(TOOLKIT, "bin", "nvcc") if n == "nvcc" else _saved_which(n)
try:
    _copied, _dirs = inst.copy_cuda_runtime(os.path.join(T, "libcopy"))
    check(sorted(_copied) == ["libcublas.so.12", "libcublasLt.so.12", "libcudart.so.12"],
          "the source build copies libcudart, libcublas and libcublasLt under their SONAMEs")
    check(sorted(os.listdir(os.path.join(T, "libcopy"))) == ["libcublas.so.12", "libcublasLt.so.12",
                                                            "libcudart.so.12"],
          "…beside llama-server, named as the loader asks for them (not the unversioned linker name)")
    check(_dirs and _dirs[0] == os.path.join(TOOLKIT, "lib64"), "…from the toolkit's lib64 folder")
finally:
    inst.shutil.which = _saved_which

# --no-finder: none of it
NOSH = os.path.join(T, "finder_off")
rc, out = frun("--no-finder", "--dest", NOSH)
check(not os.path.exists(os.path.join(NOSH, "qwen4")) and not os.path.exists(os.path.join(NOSH, "llama.cpp")),
      "--no-finder installs nothing of the finder")
check("--no-finder" in out or "text finder" not in out, "--no-finder says nothing about the finder")

# a low disk: the finder is skipped with one line, and everything else still installs
_saved_free = inst.free_bytes
inst.free_bytes = lambda path: 10_000_000
try:
    LOW = os.path.join(T, "finder_low")
    rc, out = frun("--dest", LOW)
finally:
    inst.free_bytes = _saved_free
check(not os.path.exists(os.path.join(LOW, "qwen4")), "on a low disk the finder's files are skipped")
check("skipped" in out and "usual way" in out, "the skip is said in one plain line")
check("result:" in out, "the run still ends with its normal result line (the finder never fails the run)")

# E: the disk check counts only what is really missing. A re-run with the model files in place must not be skipped just
# because the disk has less free space than the whole set — only the build's room is still needed.
_saved_free = inst.free_bytes
try:
    PRESENT = inst.Ctx(type("A", (), {"config": None, "dest": FMD, "fonts": FFD, "platform": "linux-x64"})())
    check(inst.finder_missing_bytes(PRESENT, inst.finder_model_entries({"optional": _opt})) == 0,
          "with the model files already there, nothing counts as still to fetch")
    inst.free_bytes = lambda path: 10_000_000        # far less than the whole set, but enough for no model at all
    KEEP3 = os.path.join(T, "finder_keep3")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        inst.main(["--manifest", FMAN, "--dest", KEEP3, "--fonts", FFD, "--config", os.path.join(T, "k3.toml"),
                   "--skip-needs", "--platform", "linux-x64", "--finder-build", "vulkan"])
    # first pass installs nothing of the finder (no room for the build either), so give it the models by hand and re-run
    _models_dir = os.path.join(KEEP3, "qwen4")
    os.makedirs(_models_dir, exist_ok=True)
    for _fn, _data in zip(stock_model_files(), (FM1, FM2, FMM)):
        with open(os.path.join(_models_dir, _fn), "wb") as _f:
            _f.write(_data)
    # a build is now in place from the first run? no: the disk was too small. Only the models are there.
    inst.free_bytes = lambda path: inst.FINDER_BUILD_BYTES + 300_000_000   # room for the build, not for 38 GB
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        inst.main(["--manifest", FMAN, "--dest", KEEP3, "--fonts", FFD, "--config", os.path.join(T, "k3.toml"),
                   "--skip-needs", "--platform", "linux-x64", "--finder-build", "vulkan"])
    oute = out.getvalue()
    check("skipped" not in oute, "a re-run with the models present is not skipped for lack of 38 GB")
    check(os.path.isfile(os.path.join(KEEP3, "llama.cpp", "finder-stock", "llama-server")),
          "…it installs the build it still needed")
finally:
    inst.free_bytes = _saved_free

# the start of the run names the whole download: the app's files and the finder's, which are fetched after them
_whole = {"read": "2026-12-07", "files": [ent("alpha", "models/alpha/a.bin", URL + "/plain/a.bin", A)], "optional": _opt}
WMAN = os.path.join(T, "whole_models.json")
with open(WMAN, "w", encoding="utf-8") as f:
    json.dump(_whole, f)
_FIN = len(FM1) + len(FM2) + len(FMM)


def wrun(where, *args, free=10**12):
    """-> (exit code, what it printed); free: a number, or the answers of free_bytes one after the other"""
    rooms = [free] if isinstance(free, int) else list(free)
    saved, out = inst.free_bytes, io.StringIO()
    inst.free_bytes = lambda path: rooms.pop(0) if len(rooms) > 1 else rooms[0]
    try:
        with contextlib.redirect_stdout(out):
            rc = inst.main(["--manifest", WMAN, "--dest", os.path.join(T, where), "--fonts", FFD, "--no-config", "--skip-needs",
                            "--platform", "linux-x64", "--finder-build", "vulkan", *args])
    finally:
        inst.free_bytes = saved
    return rc, out.getvalue()


def _todl(out):
    return [ln for ln in out.splitlines() if ln.startswith("to download:")]


rc, out = wrun("whole1")
check(rc == 0 and _todl(out) == [f"to download: 4 file(s), {inst.human(len(A) + _FIN)} ({inst.human(len(A))} for the app + "
                                 f"{inst.human(_FIN)} for the text finder, its llama.cpp on top); free on that disk: 1000.00 GB"]
      and out.index("to download:") < out.index("[1/1] alpha") and "does not fit" not in out,
      f"the start names the whole download, the app's and the finder's part ({_todl(out)})")
rc, out = wrun("whole1")
check(rc == 0 and not _todl(out) and "does not fit" not in out, f"…files that are there are not counted ({_todl(out)})")
os.remove(os.path.join(T, "whole1", "qwen4", stock_model_files()[1]))
rc, out = wrun("whole1")
check(_todl(out) == [f"to download: 1 file(s), {inst.human(len(FM2))} ({inst.human(len(FM2))} for the text finder); free on that disk: "
                     "1000.00 GB"], f"…only the finder's missing file is ({_todl(out)})")
rc, out = wrun("whole2", "--no-finder")
check(_todl(out) == [f"to download: 1 file(s), {inst.human(len(A))}; free on that disk: 1000.00 GB"]
      and "for the text finder" not in out and "does not fit" not in out,
      f"--no-finder: the app's part alone ({_todl(out)})")
_app_room = len(A) + 200_000_000 + 1000   # the app's files fit, the finder does not
rc, out = wrun("whole3", free=_app_room)
check(rc == 0 and out.index("the text finder does not fit") < out.index("[1/1] alpha") < out.index("skipped: its remaining files")
      and inst.human(len(A) + _FIN + inst.FINDER_BUILD_BYTES) + " are needed" in out and out.count("does not fit") == 1
      and os.path.isfile(os.path.join(T, "whole3", "alpha", "a.bin")) and not os.path.exists(os.path.join(T, "whole3", "qwen4")),
      "only the finder does not fit: said before the first download, everything else is installed")
rc, out = wrun("whole4", free=1_000_000)
check(rc == 2 and "not enough free disk space" in out and "does not fit" not in out and not os.path.exists(os.path.join(T, "whole4")),
      "not even the app's files fit: the run stops, as before")
rc, out = wrun("whole5", "--dry-run", free=_app_room)
check("4 file(s)" in _todl(out)[0] and "does not fit" not in out and not os.path.exists(os.path.join(T, "whole5")),
      "--dry-run names the whole download and refuses nothing")

# a build that does not start is reported and not written to config
BADCFG = os.path.join(T, "badcfg.toml")
out = io.StringIO()
with contextlib.redirect_stdout(out):
    md = os.path.join(T, "finder_bad")
    # force the bad archive: a manifest with only the failing windows-style entry for this platform
    _badman = os.path.join(T, "bad_models.json")
    with open(_badman, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "read": "2026-12-07", "files": [], "optional": [
            finder_entry("models/qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", FM1),
            finder_entry("models/qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf", FM2),
            finder_entry("models/qwen4/mmproj-F16.gguf", FMM),
            finder_asset("linux-x64", "models/llama.cpp/finder-stock/bad.tar.gz", "fbad.tar.gz", FBAD,
                         "models/llama.cpp/finder-stock")]}, f)
    rc = inst.main(["--manifest", _badman, "--dest", md, "--fonts", FFD, "--config", BADCFG, "--skip-needs",
                    "--platform", "linux-x64", "--finder-build", "cuda"])
outb = out.getvalue()
check("does not start" in outb or "stays off" in outb, "a build that does not start is reported")
check(not os.path.isfile(BADCFG) or "finder-stock" not in open(BADCFG, encoding="utf-8").read(),
      "a build that does not start is not written to config.toml")

# the plan: each system picks its path (the probes are made up, never the real machine)
class PC:
    def __init__(self, platform="linux-x64"):
        self.platform = platform


_saved = (inst.libc_version, inst.driver_major, inst.cuda_version, inst.finder_toolchain)
try:
    inst.libc_version = lambda: (2, 39)
    inst.driver_major = lambda: 580
    check(inst.finder_plan(PC(), "auto")[0] == "asset-cuda", "new glibc + new driver: the official CUDA build")
    inst.driver_major = lambda: 550
    check(inst.finder_plan(PC(), "auto")[0] != "asset-cuda", "an old driver is not given the CUDA 12.8 build")
    inst.driver_major = lambda: 580
    inst.libc_version = lambda: (2, 35)
    inst.cuda_version = lambda: (12, 8)
    inst.finder_toolchain = lambda: [("git", True, ""), ("cmake", True, ""), ("a C++ compiler", True, ""),
                                     ("the CUDA toolkit (nvcc)", True, "")]
    check(inst.finder_plan(PC(), "auto")[0] == "source", "old glibc + a CUDA toolkit: a source build here")
    inst.cuda_version = lambda: (11, 8)
    check(inst.finder_plan(PC(), "auto")[0] == "asset-vulkan", "old glibc + an old CUDA: the Vulkan build")
    inst.cuda_version = lambda: (0, 0)
    check(inst.finder_plan(PC(), "auto")[0] == "asset-vulkan", "old glibc + no CUDA toolkit: the Vulkan build")
    check(inst.finder_plan(PC(), "cuda")[0] == "asset-cuda", "--finder-build cuda forces the CUDA asset")
    check(inst.finder_plan(PC(), "vulkan")[0] == "asset-vulkan", "--finder-build vulkan forces the Vulkan asset")
    check(inst.finder_plan(PC(), "source")[0] == "source", "--finder-build source forces a source build")
    check(inst.finder_plan(PC(), "none")[0] == "none", "--finder-build none leaves llama.cpp to the user")
    check(inst.finder_plan(PC("windows-x64"), "auto")[0] == "asset-cuda", "Windows always takes the official zip")
finally:
    inst.libc_version, inst.driver_major, inst.cuda_version, inst.finder_toolchain = _saved

# a source build: fake git and cmake on PATH, a commit match and a mismatch
BIN = os.path.join(T, "fakebin")
os.makedirs(BIN, exist_ok=True)


def fake_tool(name, body):
    p = os.path.join(BIN, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(p, 0o755)
    return p


# git: clone makes the folder, rev-parse prints the pinned commit (or a wrong one, see the file below)
GITHEAD = os.path.join(T, "git_head.txt")
with open(GITHEAD, "w", encoding="utf-8") as f:
    f.write(inst.FINDER_COMMIT)


def fake_git_body():
    return ('#!/bin/sh\ncase "$1" in\n'
            '  clone) mkdir -p "$5"/.git; exit 0 ;;\n'
            '  -C) if [ "$3" = "rev-parse" ]; then cat ' + GITHEAD + '; exit 0; fi ;;\n'
            'esac\nexit 0\n')


fake_tool("git", fake_git_body())
# cmake: configure and build make bin/llama-server (a script printing a version)
# a build that behaves like the real one: bin/llama-server (which answers --version AND --list-devices with a CUDA
# device) plus the libggml-cuda backend, so the staged build can be verified the same way as a downloaded one
_srv = server_script("version: 1234 (built here)", devices="CUDA").decode()
_srv_sh = _srv.replace("'", "'\\''")
fake_tool("cmake", '#!/bin/sh\nif [ "$1" = "--build" ]; then\n'
                   '  d="$2/bin"; mkdir -p "$d"\n'
                   '  printf %s \'' + _srv_sh + '\' > "$d/llama-server"\n'
                   '  chmod +x "$d/llama-server"\n'
                   '  : > "$d/libggml-cuda.so"; : > "$d/libggml.so"\n'
                   'fi\nexit 0\n')
_saved_path = os.environ.get("PATH", "")
os.environ["PATH"] = BIN + os.pathsep + _saved_path
_saved_tc = inst.finder_toolchain
_saved_caps = inst.compute_caps
_saved_cv = inst.cuda_version
try:
    inst.finder_toolchain = lambda: [("git", True, ""), ("cmake", True, ""), ("a C++ compiler", True, ""),
                                     ("the CUDA toolkit (nvcc)", True, "")]
    inst.compute_caps = lambda: []
    inst.cuda_version = lambda: (12, 8)
    SRC = os.path.join(T, "finder_src")
    SCFG = os.path.join(T, "srccfg.toml")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", FMAN, "--dest", SRC, "--fonts", FFD, "--config", SCFG, "--skip-needs",
                        "--platform", "linux-x64", "--finder-build", "source"])
    outs = out.getvalue()
    check(os.path.isfile(os.path.join(SRC, "llama.cpp", "finder-stock", "llama-server")),
          "the source path copies the built llama-server into finder-stock/")
    _ss = json.load(open(os.path.join(SRC, "llama.cpp", "finder-stock", "installed.json"), encoding="utf-8"))
    check(_ss.get("commit") == inst.FINDER_COMMIT and _ss.get("cuda_architectures") == "75;86;89",
          "the source build's stamp names the commit and the fallback architectures")
    check(_ss.get("kind") == "cuda" and _ss.get("cuda_libs") == [],
          "…names the backend kind, and honestly records that this fake toolkit had no CUDA libs to copy")
    check("75;86;89" in outs, "the fallback CUDA architectures are said in the output")

    # C: with a toolkit that has the runtime libraries, they are copied beside llama-server and named in the stamp
    _saved_which2 = inst.shutil.which
    inst.shutil.which = lambda n: os.path.join(TOOLKIT, "bin", "nvcc") if n == "nvcc" else _saved_which2(n)
    try:
        SRC3 = os.path.join(T, "finder_src3")
        with contextlib.redirect_stdout(io.StringIO()):
            inst.main(["--manifest", FMAN, "--dest", SRC3, "--fonts", FFD, "--config", os.path.join(T, "s3.toml"),
                       "--skip-needs", "--platform", "linux-x64", "--finder-build", "source"])
    finally:
        inst.shutil.which = _saved_which2
    _live3 = os.path.join(SRC3, "llama.cpp", "finder-stock")
    check(all(os.path.isfile(os.path.join(_live3, n)) for n in
              ("libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12")),
          "the source build puts the CUDA runtime libraries beside llama-server")
    _s3 = json.load(open(os.path.join(_live3, "installed.json"), encoding="utf-8"))
    check(_s3.get("cuda_libs") == ["libcudart.so.12", "libcublas.so.12", "libcublasLt.so.12"],
          "…and the stamp names them")
    check(_s3.get("cuda_major", 0) > 0, "…and the CUDA major version")
    check(os.path.isfile(os.path.join(SRC, "llama.cpp", "finder-stock", "installed.json")),
          "the source build leaves its stamp in finder-stock/")
    # a tag that moved: the build must be refused
    with open(GITHEAD, "w", encoding="utf-8") as f:
        f.write("0" * 40)
    SRC2 = os.path.join(T, "finder_src2")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = inst.main(["--manifest", FMAN, "--dest", SRC2, "--fonts", FFD, "--config", os.path.join(T, "s2.toml"),
                        "--skip-needs", "--platform", "linux-x64", "--finder-build", "source"])
    out2 = out.getvalue()
    check("now names" in out2 and not os.path.isfile(
        os.path.join(SRC2, "llama.cpp", "finder-stock", "llama-server")),
        "a moved tag is refused: nothing is built or written")
finally:
    with open(GITHEAD, "w", encoding="utf-8") as f:
        f.write(inst.FINDER_COMMIT)
    os.environ["PATH"] = _saved_path
    inst.finder_toolchain, inst.compute_caps, inst.cuda_version = _saved_tc, _saved_caps, _saved_cv

# a re-run keeps a good build (the stamp + a llama-server that starts)
KEEP = os.path.join(T, "finder_keep")
out = io.StringIO()
with contextlib.redirect_stdout(out):
    inst.main(["--manifest", FMAN, "--dest", KEEP, "--fonts", FFD, "--config", os.path.join(T, "k.toml"),
               "--skip-needs", "--platform", "linux-x64", "--finder-build", "vulkan"])
out = io.StringIO()
with contextlib.redirect_stdout(out):
    inst.main(["--manifest", FMAN, "--dest", KEEP, "--fonts", FFD, "--config", os.path.join(T, "k.toml"),
               "--skip-needs", "--platform", "linux-x64"])
check("already there" in out.getvalue(), "a re-run keeps a build that is there and starts")

# Windows: the official zip path (the same made-up tar served under a .zip name is not a zip, so this only checks the
# plan and that the finder's Windows entry is the one chosen)
check("Windows: the official CUDA 12.4 build" in inst.finder_plan(PC("windows-x64"), "auto")[1],
      "the Windows plan says which build it takes")

# config.toml is completed only where the line is empty or names a missing file
ONLY = os.path.join(T, "finder_own.toml")
with open(ONLY, "w", encoding="utf-8") as f:
    f.write('[finder]\nstock_server_bin = "/a/user/chose/this/llama-server"\n')
KEEP2 = os.path.join(T, "finder_keep2")
out = io.StringIO()
with contextlib.redirect_stdout(out):
    inst.main(["--manifest", FMAN, "--dest", KEEP2, "--fonts", FFD, "--config", ONLY, "--skip-needs",
               "--platform", "linux-x64", "--finder-build", "vulkan"])
cfg_only = open(ONLY, encoding="utf-8").read()
check("/a/user/chose/this/llama-server" not in cfg_only, "a config line naming a missing file is completed")
check("finder-stock" in cfg_only, "…and points at the build that was installed")

# the real manifest: the stock entries carry a pinned url and the apache-2.0 licence; the fast ones carry none
REAL = [e for e in optional if e.get("kind") == "model"]
_stock = [e for e in REAL if "UD-Q4_K_XL" in e["dest"] or e["dest"].endswith("mmproj-F16.gguf")]
_fast = [e for e in REAL if "p152s" in e["dest"]]
check(len(_stock) == 3 and all(str(e.get("url", "")).startswith("https://huggingface.co/unsloth/") for e in _stock),
      "the 3 stock finder models have their Hugging Face url")
check(all("85a51187d937d87d799be9a10fa30732ee31432c" in e["url"] for e in _stock),
      "…pinned to the revision, so the file cannot change under it")
check(all(e.get("licence", "").startswith("apache-2.0") and e.get("licence_read") == "2026-12-07" for e in _stock),
      "…and say apache-2.0, read 2026-12-07")
check(all(e["page"] == "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF" for e in _stock), "…with the model's page")
check(len(_fast) == 2 and all(not e.get("url") for e in _fast) and all(e["page"] == "not published" for e in _fast),
      "the 2 fast models stay unpublished: no url, and the page says so without 'yet'")
check(all("yet" not in e["optional"] for e in _fast), "the unpublished wording does not promise a future download")
_builds = [e for e in optional if e.get("kind") == "program" and "finder-stock" in e["dest"] + e["archive"]["extract_to"]]
check(len(_builds) == 5 and all(e.get("platform") and e.get("url") and e["url"].startswith(
          "https://github.com/ggml-org/llama.cpp/releases/download/b12994/") for e in _builds),
      "the finder's llama.cpp assets are the 5 b12994 ones (Linux CUDA + cudart, Linux Vulkan, Windows zip + cudart)")
check(any(e["archive"]["extract_to"].endswith("finder-stock-vulkan") for e in _builds),
      "the Vulkan asset goes into its own folder, so it is not mistaken for the CUDA one")
check(all("finder" in e["needed_for"] for e in _builds), "each build says what it is for")

# the real-download test (12-07): with the translator's llama-server in place but the finder's Vulkan build not chosen,
# the needs check said "llama-server: not installed yet" - the finder's optional builds were counted as the translator's
import inspect as _inspect
_needs_src = _inspect.getsource(inst.check_needs)
check('it.kind == "program" and not it.e.get("optional")' in _needs_src,
      "the translator's llama-server check ignores the finder's optional builds")

# the real-download test (12-07): NVIDIA's apt toolkit lives in /usr/local/cuda-12.x and leaves PATH alone; a PATH-only look
# sent such a machine to the Vulkan build. find_nvcc looks there too, newest version first, PATH still first.
_root = os.path.join(T, "nvcc_root")
for _v in ("cuda-12.4", "cuda-12.8", "cuda-11.8"):
    os.makedirs(os.path.join(_root, _v, "bin"), exist_ok=True)
    _p = os.path.join(_root, _v, "bin", "nvcc")
    open(_p, "w").close()
    os.chmod(_p, 0o755)
_saved_which3, _saved_root = inst.shutil.which, inst.NVCC_ROOT
inst.shutil.which = lambda n: None if n == "nvcc" else _saved_which3(n)
inst.NVCC_ROOT = _root
check(inst.find_nvcc() == os.path.join(_root, "cuda-12.8", "bin", "nvcc"),
      "nvcc off PATH is found in /usr/local/cuda-<x.y>/bin, the newest version")
os.makedirs(os.path.join(_root, "cuda", "bin"), exist_ok=True)
_link = os.path.join(_root, "cuda", "bin", "nvcc")
open(_link, "w").close()
os.chmod(_link, 0o755)
check(inst.find_nvcc() == _link, "…and /usr/local/cuda/bin (the system's chosen toolkit) comes first")
inst.shutil.which = lambda n: "/on/path/nvcc" if n == "nvcc" else _saved_which3(n)
check(inst.find_nvcc() == "/on/path/nvcc", "…but an nvcc on PATH wins")
inst.shutil.which, inst.NVCC_ROOT = _saved_which3, _saved_root
check("CUDACXX" in _inspect.getsource(inst.install_finder_source)
      and "-DCMAKE_CUDA_COMPILER=" in _inspect.getsource(inst.install_finder_source),
      "the source build names that nvcc to cmake")

# the compile took half an hour and more behind one line: it says how long it may take, where the log is, and how far it is
if os.name != "nt":
    import signal
    CBIN, CROOT = os.path.join(T, "compile_bin"), os.path.join(T, "compile")
    os.makedirs(CBIN)
    CCTX = inst.Ctx(type("A", (), {"config": None, "dest": CROOT, "fonts": FFD, "platform": "linux-x64"})())
    CLOG = os.path.join(CROOT, "llama.cpp", "build", "finder-build.log")
    os.makedirs(os.path.dirname(CLOG))
    with open(CLOG, "w", encoding="utf-8") as f:
        f.write("[ 99%] an earlier run\n")

    def program(name, body):
        with open(os.path.join(CBIN, name), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(os.path.join(CBIN, name), 0o755)

    program("git", f"""case "$1" in clone) for d in "$@"; do :; done; mkdir -p "$d/.git";; *) echo {inst.FINDER_COMMIT};; esac\n""")

    def compile_run(end):
        """cmake's build step prints its percents and ends with `end`. -> (what came back, the lines it printed)"""
        program("cmake", f"""[ "$1" = --build ] || exit 0
sleep 0.5
echo "[  7%] Building CXX object a.o"
sleep 0.5
echo "[ 45%] Building CUDA object b.o"
echo "warning: [ 88%] is no percent of cmake's"
sleep 0.5
{end}
""")
        names = ("finder_toolchain", "compute_caps", "find_nvcc", "copy_cuda_runtime", "verify_build", "cuda_major", "FINDER_TELL")
        saved, path, out = {n: getattr(inst, n) for n in names}, os.environ["PATH"], io.StringIO()
        inst.finder_toolchain, inst.compute_caps, inst.find_nvcc = lambda: [], lambda: ["86"], lambda: None
        inst.copy_cuda_runtime, inst.cuda_major = lambda stage: (["a", "b", "c"], "here"), lambda: 12
        inst.verify_build, inst.FINDER_TELL = lambda *a: (True, "made-up build", ""), 0.2
        os.environ["PATH"] = CBIN + os.pathsep + path
        try:
            with contextlib.redirect_stdout(out):
                try:
                    back = inst.install_finder_source(CCTX, False)
                except KeyboardInterrupt:
                    back = "Ctrl-C"
        finally:
            os.environ["PATH"] = path
            for n, v in saved.items():
                setattr(inst, n, v)
        return back, out.getvalue().splitlines()

    _built = os.path.join(CROOT, "llama.cpp", "build", "llama.cpp-" + inst.FINDER_REF, "build", "bin")
    back, lines = compile_run(f'mkdir -p "{_built}"; echo x > "{_built}/llama-server"; exit 0')
    _at = [i for i, ln in enumerate(lines) if "10 to 60 minutes" in ln]
    _said = [ln.strip() for ln in lines if ln.strip().startswith("still compiling:")]
    check(back[0] is True and len(_at) == 1 and lines[_at[0] + 1].strip() == "its log: " + CLOG
          and lines.index("   " + _said[0]) > _at[0] + 1, f"before the compile: 10 to 60 minutes, and where the log is ({back})")
    check(_said[0] == "still compiling: 0 min so far" and "still compiling: 7 %, 0 min so far" in _said
          and _said[-1] == "still compiling: 45 %, 0 min so far"
          and not any("88" in ln or "99" in ln for ln in _said) and "\r" not in "".join(lines) and "\x1b" not in "".join(lines),
          f"during it: plain lines with cmake's own percent of this run ({_said})")
    back, lines = compile_run("echo 'b.o: no room'; exit 3")
    check(back[0] is False and back[1].startswith(f"cmake build failed (exit 3); the log is {CLOG}\n") and "b.o: no room" in back[1],
          "a compile that fails is reported as before, with the log's end")
    _n0 = threading.active_count()
    _sig = signal.signal(signal.SIGINT, signal.default_int_handler)   # (a shell's background job starts with it ignored)
    try:
        back, lines = compile_run("kill -INT $PPID; exec sleep 5")
    finally:
        signal.signal(signal.SIGINT, _sig)
    check(back == "Ctrl-C" and threading.active_count() == _n0, f"Ctrl-C ends it as before, and nothing goes on telling ({back})")
    check(inst.FINDER_TELL == 60, "a line about every minute")

# ---------------------------------------------------------------- the Python the app is installed with
# Ubuntu's python3.12 has venv but no ensurepip (package python3.12-venv): the run downloaded 55 GB and failed at its very end.
# Python 3.11 (numpy has no wheel for it) and 3.15 (onnxruntime) ended the same way. The scripts and the installer ask first,
# and the packages go in before the models, so that whatever else stops pip shows within minutes.
FITS = "sys.exit(not (3, 12) <= sys.version_info[:2] <= (3, 14))"


def src(rel):
    with open(os.path.join(REPO, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read()


check((inst.PY_MIN, inst.PY_MAX) == ((3, 12), (3, 14)) and all(FITS in src(n) for n in
      ("install.sh", "bootstrap.sh", "install.bat", "install.ps1", "bootstrap.ps1")),
      "the four scripts and bootstrap.ps1 ask for the installer's Python versions, 3.12 to 3.14")
check(all(inst.PY_WORDS in src(n) and not re.search(r"3\.11\b|3, 11\b", src(n)) for n in
      ("install.sh", "bootstrap.sh", "install.bat", "install.ps1", "bootstrap.ps1", "README.md", "docs/INSTALL.md")),
      "…and they, README.md and docs/INSTALL.md name those three, never 3.11")
_lists = [re.findall(r"^for c in (python3.*); do$", src(n), re.M) for n in ("install.sh", "bootstrap.sh")]
check(_lists[0] == _lists[1] == [["python3.13 python3.12 python3.14 python3 python"]][0],
      f"bootstrap.sh looks for the same Pythons in the same order as install.sh ({_lists})")
_wlists = [re.findall(r'"(py -3\.\d+|py -3|python)"[,)]', src(n)) for n in ("install.ps1", "bootstrap.ps1")]
check(_wlists[0] == _wlists[1] == ["py -3.13", "py -3.12", "py -3.14", "py -3", "python"]
      and "for %%V in (3.13 3.12 3.14 3) do" in src("install.bat"),
      f"Windows: the three versions by name before \"py -3\", which takes the newest there is ({_wlists[0]})")
check([inst.python_fits(v) for v in ((3, 11, 9), (3, 12, 0), (3, 13, 5), (3, 14, 0), (3, 14, 1), (3, 14, 2), (3, 15, 0))]
      == [False, True, True, True, False, True, False], "python_fits: 3.12 to 3.14, without 3.14.1 (torchvision leaves it out)")

if os.name != "nt":
    import shutil
    import subprocess
    PYT = os.path.join(T, "pythons")
    os.makedirs(PYT)
    SHIM, DID = os.path.join(PYT, "shim.py"), os.path.join(PYT, "did.txt")
    # a made-up Python: this one, which says another version and lacks the modules named; "-m venv" and "-m pip" only write a line
    with open(SHIM, "w", encoding="utf-8") as f:
        f.write("""import os, platform, runpy, shutil, sys
me, ver, lack, did, shim = sys.argv[1:6]
args = sys.argv[6:]
sys.version_info = tuple(int(n) for n in ver.split("."))
platform.python_version = lambda: ver
sys.executable = me
for m in lack.split():
    sys.modules[m] = None


def say(*a):
    with open(did, "a", encoding="utf-8") as f:
        print(os.path.basename(me), ver, *a, *(["AFTER THE MODELS"] if os.path.exists(os.environ["MODELS"]) else []), file=f)


if args[0] == "-c":
    sys.argv = ["-c"]
    exec(args[1], {"__name__": "__main__"})
elif args[:2] == ["-m", "venv"]:
    say(*args[1:3])
    if "ensurepip" in lack:
        sys.exit(1)
    if "--clear" in args:
        shutil.rmtree(args[-1], ignore_errors=True)
    if not os.path.lexists(os.path.join(args[-1], "bin", "python")):   # the old links stay, as the real one leaves them
        os.makedirs(os.path.join(args[-1], "bin"), exist_ok=True)
        p = os.path.join(args[-1], "bin", "python")
        with open(p, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\\nexec "{os.environ["REAL_PYTHON"]}" "{shim}" "{p}" "{ver}" "{lack if "wheels" in lack else ""}" "{did}" "{shim}" "$@"\\n')
        os.chmod(p, 0o755)
elif args[:2] == ["-m", "pip"]:
    if "pip" in lack.split():
        sys.exit("No module named pip")
    if args[2] != "--version":
        say("pip", args[2])
        if "wheels" in lack:
            sys.exit("ERROR: No matching distribution found")
elif args[0] == "-m":
    say(*args)
else:
    sys.argv = args
    runpy.run_path(args[0], run_name="__main__")
""")

    def made_up(path, ver, lack=""):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nexec "{sys.executable}" "{SHIM}" "{path}" "{ver}" "{lack}" "{DID}" "{SHIM}" "$@"\n')
        os.chmod(path, 0o755)

    TOOLS = os.path.join(PYT, "tools")   # nothing else is on the PATH: this machine's own Pythons stay out of it
    os.makedirs(TOOLS)
    for n in ("bash", "dirname"):
        os.symlink(shutil.which(n), os.path.join(TOOLS, n))
    with open(os.path.join(TOOLS, "git"), "w", encoding="utf-8") as f:   # "git clone … <folder>": a clone with a one-line install.sh
        f.write(f"""#!{shutil.which("bash")}
echo "git $1" >> "{DID}"
for d in "$@"; do :; done
{shutil.which("mkdir")} -p "$d/.git" "$d/tools"
: > "$d/tools/install.py"
printf '#!/usr/bin/env bash\\necho "install.sh $*" >> "{DID}"\\n' > "$d/install.sh"
{shutil.which("chmod")} 755 "$d/install.sh"
""")
    os.chmod(os.path.join(TOOLS, "git"), 0o755)
    _n = [0]

    def machine(pythons, venv=None):
        """A made-up machine: {name: (version, what it lacks)} on its PATH, a clone with the real scripts, maybe a .venv."""
        _n[0] += 1
        root = os.path.join(PYT, f"m{_n[0]}")
        app = os.path.join(root, "app")
        os.makedirs(os.path.join(app, "tools"))
        os.makedirs(os.path.join(root, "bin"))
        for name in ("install.sh", "bootstrap.sh", "tools/install.py"):
            shutil.copy(os.path.join(REPO, *name.split("/")), os.path.join(app, *name.split("/")))
        for name, (ver, lack) in pythons.items():
            made_up(os.path.join(root, "bin", name), ver, lack)
        if venv == "gone":   # its Python was taken off the machine
            os.makedirs(os.path.join(app, ".venv", "bin"))
            os.symlink("/nowhere/python3.12", os.path.join(app, ".venv", "bin", "python"))
        elif venv:
            made_up(os.path.join(app, ".venv", "bin", "python"), *venv)
        return root, app

    def go(root, cwd, *cmd, stdin=None):
        """-> (exit code, what it printed, what the made-up programs did, how many downloads it began)"""
        if os.path.exists(DID):
            os.remove(DID)
        before = len(LOG)
        env = {"PATH": os.path.join(root, "bin") + os.pathsep + TOOLS, "HOME": root, "REAL_PYTHON": sys.executable,
               "MODELS": os.path.join(root, "models")}
        r = subprocess.run([os.path.join(TOOLS, "bash") if c == "bash" else c for c in cmd], cwd=cwd, env=env, text=True,
                           input=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        did = []
        if os.path.exists(DID):
            with open(DID, encoding="utf-8") as fh:
                did = fh.read().splitlines()
        return r.returncode, r.stdout, did, len(LOG) - before

    def opts(root):
        return ["--manifest", ONE, "--dest", os.path.join(root, "models"), "--fonts", os.path.join(root, "fonts"), "--no-config",
                "--skip-needs", "--no-finder", "--platform", "test-x64"]

    ONE = os.path.join(PYT, "one_file.json")
    with open(ONE, "w", encoding="utf-8") as f:
        json.dump({"read": "2026-11-24", "files": [ent("alpha", "models/alpha/a.bin", URL + "/plain/a.bin", A)]}, f)
    NOPIP = "ensurepip"
    # install.sh
    root, app = machine({"python3.12": ("3.12.3", NOPIP), "python3": ("3.12.3", NOPIP)})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 1 and "sudo apt install python3.12-venv" in out and "Nothing was downloaded or changed." in out and got == 0
          and not did and not os.path.exists(os.path.join(root, "models")) and not os.path.exists(os.path.join(app, ".venv")),
          f"install.sh, a Python without ensurepip: its exact package is named, nothing downloaded, no .venv ({rc}, {got}, {did})")
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root), "--check")
    check("ensurepip" not in out and "1 missing" in out and got == 0, "…--check makes no .venv, so it only checks the files")
    root, app = machine({"python3.13": ("3.13.2", NOPIP), "python3.12": ("3.12.3", ""), "python3": ("3.10.12", "")})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 0 and got == 1 and did == ["python3.12 3.12.3 venv --clear", "python 3.12.3 pip install", "python 3.12.3 pip install"],
          f"install.sh takes the next Python of its list that is complete, and the packages go in before the models ({rc}, {got}, {did})")
    check(out.index("the app's Python packages") < out.index("[1/1] alpha") < out.index("result: every file is in place"),
          "…its lines come in that order: packages, models, result")
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root), "--check")
    check(rc == 0 and not did and got == 0, f"…and --check afterwards installs nothing ({rc}, {did})")
    root, app = machine({"python3.12": ("3.12.3", "wheels")})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 1 and got == 0 and did == ["python3.12 3.12.3 venv --clear", "python 3.12.3 pip install"]
          and "no model was downloaded" in out and "Try again with: ./install.sh" in out and not os.path.exists(os.path.join(root, "models")),
          f"pip fails: nothing downloaded, nothing more installed, the command to repeat ({rc}, {got}, {did})")
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 1 and got == 0 and did == ["python 3.12.3 pip install"], f"…again: the whole .venv is kept, pip is asked again ({rc}, {did})")
    root, app = machine({"python3.12": ("3.12.3", "")})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root), "--dry-run")
    check(rc == 1 and not did and got == 0 and "-m venv --clear" in out and "-m pip install" in out and not os.path.exists(os.path.join(app, ".venv")),
          f"--dry-run names the commands and does nothing ({rc}, {did}, {got})")
    root, app = machine({"python3": ("3.13.2", "venv ensurepip")})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 1 and "lacks venv and ensurepip" in out and "sudo apt install python3.13-venv" in out and got == 0,
          "install.sh, plain python3 of 3.13 without both: python3.13-venv is named")
    for ver in ("3.10.12", "3.11.9", "3.15.3"):
        root, app = machine({"python3": (ver, "")})
        rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
        check(rc == 1 and inst.PY_WORDS + " is needed" in out and "sudo apt install python3 python3-venv" in out
              and "ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv" in out and got == 0 and not did,
              f"install.sh, only Python {ver}: the three versions and Ubuntu's two ways to them, nothing downloaded")
    root, app = machine({"python3": ("3.15.3", ""), "python3.14": ("3.14.4", "")})
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 0 and did[:1] == ["python3.14 3.14.4 venv --clear"], f"install.sh passes a python3 that is too new ({did})")

    # a .venv that is there already
    root, app = machine({"python3.12": ("3.12.3", NOPIP)}, venv=("3.12.3", ""))
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 0 and got == 1 and did == ["python 3.12.3 pip install"] * 2,
          f"a whole .venv is kept and needs no ensurepip ({rc}, {did})")
    root, app = machine({"python3.12": ("3.12.3", NOPIP)}, venv=("3.12.3", "pip ensurepip"))
    rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
    check(rc == 1 and "sudo apt install python3.12-venv" in out and got == 0 and not did,
          "a half-made .venv (no pip) is not taken for finished: the package is named before the download")
    for what, venv in (("without pip", ("3.12.3", "pip ensurepip")), ("of Python 3.11", ("3.11.9", "")), ("whose Python is gone", "gone")):
        root, app = machine({"python3.13": ("3.13.2", "")}, venv=venv)
        rc, out, did, got = go(root, app, "bash", "install.sh", *opts(root))
        check(rc == 0 and did == ["python3.13 3.13.2 venv --clear", "python 3.13.2 pip install", "python 3.13.2 pip install"],
              f"a .venv {what} is made again ({rc}, {did})")

    # tools/install.py --deps by itself; the disk is looked at before the packages and again after them
    _saved = inst.run_deps, inst.free_bytes, inst.deps_problem
    ran, room = [], []
    inst.deps_problem = lambda: None
    inst.run_deps = lambda dry: ran.append(dry) or 0
    inst.free_bytes = lambda path: room.pop(0)
    try:
        for rooms, want in (([10_000_000], []), ([10**12, 10_000_000], [False])):
            root, app = machine({})
            ran.clear()
            room[:] = rooms
            before, out = len(LOG), io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = inst.main(["--deps", *opts(root)])
            check(rc == 2 and ran == want and len(LOG) == before and "not enough free disk space" in out.getvalue(),
                  f"no room for the models {'after' if want else 'before'} the packages: said before the download ({rc}, {ran})")
    finally:
        inst.run_deps, inst.free_bytes, inst.deps_problem = _saved
    for ver, words in (("3.11.9", "this is Python 3.11.9"), ("3.15.3", "this is Python 3.15.3"), ("3.14.1", "but not 3.14.1")):
        root, app = machine({"python3": (ver, "")})
        rc, out, did, got = go(root, app, os.path.join(root, "bin", "python3"), "tools/install.py", "--deps", *opts(root))
        check(rc == 1 and words in out and inst.PY_WORDS in out and got == 0 and not did,
              f"tools/install.py --deps with Python {ver}: refused before the download")
    root, app = machine({"python3": ("3.11.9", NOPIP)})
    rc, out, did, got = go(root, app, os.path.join(root, "bin", "python3"), "tools/install.py", *opts(root))
    check(rc == 0 and got == 1, "…without --deps the installer asks for none of it")

    # bootstrap.sh: on a machine without a clone (through a pipe, as the README's line runs it), and in a clone
    BOOT = src("bootstrap.sh")
    root, app = machine({"python3": ("3.10.12", ""), "python3.12": ("3.12.16", "")})
    rc, out, did, got = go(root, root, "bash", stdin=BOOT)
    check(rc == 0 and did == ["git clone", "install.sh --start"], f"bootstrap.sh finds python3.12 beside an older python3 ({rc}, {did}, {out[-200:]!r})")
    root, app = machine({"python3": ("3.12.3", NOPIP)})
    rc, out, did, got = go(root, root, "bash", stdin=BOOT)
    check(rc == 1 and "sudo apt install python3.12-venv" in out and "Nothing was changed." in out and not did,
          f"bootstrap.sh, a Python without ensurepip: its exact package, no clone ({rc}, {did})")
    for pythons in ({"python3": ("3.10.12", "")}, {"python3": ("3.15.3", "")}, {}):
        root, app = machine(pythons)
        rc, out, did, got = go(root, root, "bash", stdin=BOOT)
        check(rc == 1 and inst.PY_WORDS in out and "sudo apt install python3 python3-venv" in out
              and "ppa:deadsnakes/ppa && sudo apt install python3.12 python3.12-venv" in out and "Nothing was changed." in out and not did,
              f"bootstrap.sh, {'only Python ' + pythons['python3'][0] if pythons else 'no Python at all'}: the ways to the right one, no clone")
    root, app = machine({"python3.12": ("3.12.3", NOPIP)}, venv=("3.12.3", ""))
    with open(os.path.join(app, "install.sh"), "w", encoding="utf-8") as f:
        f.write(f'#!/usr/bin/env bash\necho "install.sh $*" >> "{DID}"\n')
    rc, out, did, got = go(root, app, "bash", "bootstrap.sh")
    check(rc == 0 and did == ["install.sh --start"], f"bootstrap.sh in a clone with a whole .venv goes on without ensurepip ({rc}, {did})")
    said = [re.search(r"Ubuntu 22\.04: (.*)\"$", src(n), re.M).group(1) for n in ("install.sh", "bootstrap.sh")]
    check(said[0] == said[1], "both scripts name the same way for Ubuntu 22.04")

    # start.sh before the installer has run (or after it was stopped): a plain sentence, no error text of Python's own
    for whole in (False, True):
        root, app = machine({})
        shutil.copy(os.path.join(REPO, "start.sh"), os.path.join(app, "start.sh"))
        with open(os.path.join(root, "bin", "python3"), "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\n[ "$1" = -c ] && {"exit 0" if whole else "{ echo Traceback; exit 1; }"}\necho "python3 $*" >> "{DID}"\n')
        os.chmod(os.path.join(root, "bin", "python3"), 0o755)
        rc, out, did, got = go(root, app, "bash", "start.sh", "--config", "x.toml")
        if whole:
            check(rc == 0 and did == ["python3 -m transapp --config x.toml"], f"start.sh with the app's packages starts the app, options passed on ({rc}, {did})")
        else:
            check(rc == 1 and "run ./install.sh first" in out and "Traceback" not in out and not did,
                  f"start.sh without them names ./install.sh and starts nothing ({rc}, {did}, {out[-200:]!r})")

# start.bat says the same on Windows. Its text alone is checked here, against start.sh's: this needs no Windows
_sh, _bat = src("start.sh"), src("start.bat")
_ask, _run = re.search(r"-c '(import [^']+)'", _sh).group(1), "-m transapp %*"
_say = re.search(r'echo "(.+)"', _sh).group(1).replace("./install.sh", "install.bat").replace("./start.sh", "start.bat")
_at = [_bat.replace("^", "").find(x) for x in (f'-c "{_ask}" >nul 2>nul\nif not "%errorlevel%"=="0" (', _say, "exit /b 1", _run)]
check(-1 not in _at and _at == sorted(_at), f"start.bat asks for the app's packages first, as start.sh does, and without them names install.bat ({_at})")
check(_bat.count(_run) == 1, "start.bat starts the app in one place: a start that ended with an error is not followed by a second one")
for _n in ("start.bat", "install.bat"):
    _bare = [ln for ln in src(_n).splitlines() if re.match(r"\s+echo ", ln) and re.search(r"(?<!\^)[()]", ln)]
    check(not _bare, f"{_n}: inside a block every bracket of a sentence has its ^, or the block would end there ({_bare})")

# ---------------------------------------------------------------- the table of files: a long note does not widen every line


class _Row:
    def __init__(self, state, note, file):
        self.state, self.note, self.name, self.file, self.e = state, note, "alpha", file, {"size": 5}

    def where(self):
        return "models/alpha/" + self.file


_long = "a made-up note about these files, far longer than one line of a terminal is wide, " * 3
_out = io.StringIO()
with contextlib.redirect_stdout(_out):
    _count = inst.table([_Row("have", "", "a.bin"), _Row("optional", _long, "b.bin"), _Row("optional", _long, "c.bin")], "Files")
_lines = _out.getvalue().splitlines()
check(max(len(ln) for ln in _lines if "models/alpha/" in ln) < 80 and _out.getvalue().count(_long) == 1
      and any(ln.startswith("  optional (b.bin and 1 more): ") for ln in _lines) and _count == {"have": 1, "optional": 2},
      f"the table's lines stay short; a note stands once below them, with its files ({_count})")

check.done()
