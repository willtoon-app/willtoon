# SPDX-License-Identifier: AGPL-3.0-only
"""Configuration: one TOML file (path in $TRANSAPP_CONFIG, else ./config.toml next to the repo, else defaults) plus
environment overrides. Everything that differs between a developer PC and a cloud GPU is here: where the models, the
fonts and the data are, how the translator model is reached, how the GPU is shared, which features are on.

See config.example.toml for every key with its meaning.
"""
import copy
import ipaddress
import os
import re
import sys
import tomllib

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

DEFAULTS = {
    "server": {"host": "127.0.0.1", "port": 8190,
               "token": "",                       # when set, every /api call needs "Authorization: Bearer <token>"
               "token_file": "",                  # a file holding the token (mode 600), instead of writing it here
               "cors_origins": [],                # origins of a page hosted elsewhere that may call this API ("*" = any)
               "hosts": []},                      # more names the API answers to (Host header) besides 127.0.0.1,
                                                  # localhost, [::1] and host:port: needed with "0.0.0.0" or a proxy
    "paths": {"data": os.path.join(REPO, "data"),            # users/<user>/projects/<id>/… (git-ignored)
              "models": os.path.join(REPO, "models"),        # koharu-layout-highres/, manga-ocr-base/, lama/, ocr/
              "fonts": os.path.join(REPO, "fonts"),
              "worker_python": "",                           # runs the worker (torch, rfdetr, cv2); "" = the server's Python
              "worker_module": "transapp.worker"},           # run as `<worker_python> -m <worker_module> <cmd> <dir> [page…]`
    "llm": {"mode": "managed",                    # "managed" = the app starts llama-server; "external" = use `url` as is
            "url": "http://127.0.0.1:8197",       # OpenAI-style endpoint (managed: host/port the app starts it on)
            "api_key": "",
            "api_key_file": "",                   # a file holding the API key (mode 600), instead of writing it here
            "model": "gemma-4-26b",                # the name sent in requests (external endpoints that host several models)
            "server_bin": "",                     # managed: path of llama-server
            "lib_dir": "",                        # managed: LD_LIBRARY_PATH for it
            "model_file": "", "mmproj_file": "",   # managed: the GGUF files
            "args": ["-ngl", "99"], "ctx": 32768,
            "parallel": 1,                        # managed: llama-server's request slots (-np). Each slot has the whole
                                                  # context (-c = ctx x slots), so a bigger number needs more card memory
            "early_load": False,                  # managed, on a card that is not exclusive (gpu.exclusive = false): load
                                                  # the model at a run's start, while the pages are read, not at its
                                                  # first request (the card then holds it next to the page workers and
                                                  # the text finder's models from the start)
            "ctx_margin": 2400,                   # tokens a page request leaves free under the model's context (the guard
                                                  # in jobs._fit trims the optional context, then asks the page in parts)
            "picture_tokens": 768,                # what one page picture costs the request, at most (gemma 4: ≈ 280)
            "idle_seconds": 600,                  # managed: stop the model after this long without a request (0 = never)
            "llama_fields": "auto",               # send llama-server's own request fields (chat_template_kwargs, cache_prompt):
                                                  # "auto" = yes for managed, no for external; true / false to force
            "vision": True},                      # the model takes pictures (page picture for tone; the "vlm" reader)
    "gpu": {"exclusive": True,                    # one model on the card at a time (a 12 GB card): the translator model is
                                                  # stopped before the reading / erasing stages. False = a big card holds all at once
            "lock_file": "",                      # when set, every GPU stage holds an flock on this file (several apps, one card)
            "busy_url": "",                       # when set: a ComfyUI-style /queue URL; GPU stages wait while it lists jobs
            "min_free_ram_gb": 10,
            "page_slots": 1,                      # how many pages a reading / erasing / lettering stage works on at the same
                                                  # time (that many worker processes, each with its models on the card): 1 on
                                                  # a 12 GB card; a big card with free processor cores takes more
            "quiet_threads": False,               # ⚡ true: the workers' reader threads (onnxruntime, on the processor)
                                                  # sleep while they have no work instead of waiting actively for it -
                                                  # the same numbers for fewer processor seconds (7 Korean pages:
                                                  # the reading 130 -> 75, the lettering 103 -> 68; measured 2026-12-11);
                                                  # the Korean reading itself ends about 15 % later (a thread asleep
                                                  # starts later). For a machine whose processor is billed by use or
                                                  # shared with other work
            "left_readers": 1,                    # ⚡ how many readers the leftover check of a lettered page works with
                                                  # (a Korean / English / Russian source: the finished page is read whole
                                                  # on the processor, band by band): more than 1 = that many bands side by
                                                  # side, each by a reader of its own - the same answer, sooner (a long
                                                  # strip is 20 bands), with that many times 4 processor threads busy
                                                  # meanwhile. 1 = one band after the other (the default)
            "letter_workers": 1},                 # ⚡ a card that is not exclusive: how many lettering workers
                                                  # letter the translated pages side by side while the translation runs
                                                  # (1 … 16; 1 = one kept worker, the default). A second one starts only
                                                  # when every started one has a page in hand. Each holds its own
                                                  # leftover-check models: a Japanese source's layout model on the card,
                                                  # about 4.9 GB each (12 GB card, 12-12); a card without that room makes
                                                  # the check fail on some pages (they read as never checked, not clean)
    # 🔍 the text finder (transapp/worker/finder.py): after the layout model, a vision model looks at every page for text
    # outside balloons too (signs, clothes, screens, sound effects); its finds replace the overlapping blocks. A fast model
    # answers every page; a page its answer does not agree with the layout model's blocks is asked again from the full
    # model (one load for all such pages). Each project keeps its own choice (options.finder; default `on`, the settings
    # screen changes it). Missing model files: the project is read the usual way and says so.
    "finder": {"on": True,                        # options.finder's default for a new project
               "port": 8198,                      # where the finder's llama-server listens (127.0.0.1 only)
               "translator_ctx": 16384,           # the managed translator model's context in a project read with the finder
               "big_share": 0.15,                 # a fast-model box over this share of the page touching no block is dropped
               "reader": "translator",            # who writes down the found pieces' text: "translator" = the translator
                                                  # model (the page + a close-up of each piece), "finder" = the
                                                  # finder model's own reading
               "page_seconds": 900,               # one request's time limit
               "parallel": 1,                     # how many requests its server answers at the same time (pages, and the
                                                  # tiles of a long page, side by side): 1 on a 12 GB card; a big card takes
                                                  # more (each slot keeps the context of one request, so more card memory).
                                                  # More than 1 changes the boxes: requests side by side are decoded in
                                                  # one batch, and a page's answer then differs from run to run (whole
                                                  # balloons for the text; measured on real pages) - keep 1
               "ahead_readers": 0,                # ⏩ 1 … 16: the fast model's pass runs BESIDE the reading - it
                                                  # asks about the page pictures, which needs no reading - with at most
                                                  # this many reading processes next to it (the card then holds the
                                                  # readers, the fast model and the translator at once: an L40S takes
                                                  # 2 readers). 0 = off: the reading, then the finder (the default; a
                                                  # card the models share in turn, gpu.exclusive, never does it)
               # its files: a relative path is under [paths] models (finder_section); loader = a dynamic loader to start
               # the server with (a build for a newer C library than the system's), "" = none
               "fast_server_bin": "llama.cpp/finder-fast/llama-server", "fast_lib_dir": "llama.cpp/finder-fast",
               "fast_loader": "",
               "fast_model": "qwen4/Qwen4-35B-A3B-p152s-00001-of-00002.gguf", "fast_mmproj": "qwen4/mmproj-F16.gguf",
               "fast_args": ["--fit", "off", "-ub", "1024", "-b", "1024", "-c", "4096", "-ctxcp", "0", "--cache-ram", "0",
                             "--image-max-tokens", "1600", "--n-cpu-moe", "4", "--spec-type", "draft-mtp",
                             "--spec-draft-n-max", "3", "--spec-draft-n-ubatch", "64"],
               "fast_offload_min": 256,           # GGML_OP_OFFLOAD_MIN_BATCH for it
               "stock_server_bin": "llama.cpp/finder-stock/llama-server", "stock_lib_dir": "llama.cpp/finder-stock",
               "stock_loader": "",
               "stock_model": "qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf", "stock_mmproj": "qwen4/mmproj-F16.gguf",
               "stock_args": ["--n-cpu-moe", "30"],
               "second_look": False,              # true: a page where the reader found no text at all and the fast
                                                  # model found pieces is asked again with the full model (the fast
                                                  # model's answer on a text-less picture is its least steady one)
               "more_args": [],                   # added after fast_args and after stock_args alike (llama-server takes
                                                  # the last value of a repeated flag; the expert-placement flags
                                                  # --n-cpu-moe / --cpu-moe add up instead, so one here REPLACES the
                                                  # model's own: worker/finder.py MOE_VALUE_FLAGS). The two lists above are for a
                                                  # 12 GB card: 4 / 30 layers' expert weights stay on the processor. A
                                                  # card that holds a whole model (the fast one 12 GB, the full one
                                                  # 26 GB) sets ["--n-cpu-moe", "0"] here: several times faster
               "stock_offload_min": 900},
    "features": {"links": True,                   # ⬇ download a project from a link (a file: picture / zip / pdf); off = files only
                 "project_file": True,            # 💾 a project saved as one file and opened again (transapp/projfile.py)
                 "ask_language": True,            # 🈯 ask when the first pages clearly speak another language than the chosen one
                 "koharu": False,                 # ✏ Fix in Koharu button (desktop only)
                 "art_plan": True},               # 🖌 the translator model plans the lettering of text on the artwork
                                                  # (signs, sound effects; transapp/art_plan.py); off = this app's letterer
    # the bottom bar (web/about.js): its "E-mail us" button and "Write to:" line name this address; a copy of the app that
    # others use writes its own here, or "" for none (about_contact: a plain address only, else none)
    "about": {"contact": "contact@willtoon.com"},
    # 🖌 the artwork planner's rounds (transapp/art_plan.plan_line; ⚡ measured on real pages): a line is a first
    # answer and reviews of its own lettering; these say when a review is not asked, or is asked for less
    "art_plan": {"keep_top": True,                # a first answer the checks rate highest - usable as it is, read back
                                                  # in full by a line reader, its letters near the original's size - is
                                                  # kept without a review (measured, 50 such lines: the review answered
                                                  # the same lettering 47 times, an equally rated one 3 times, never a
                                                  # better one). A target without a line reader (Japanese) keeps its
                                                  # review. false = every first answer is reviewed
                 "stop_on_repeat": True,          # a review that answers the same lettering again ends the line's
                                                  # rounds (measured: none of 18 such lines was accepted in the round
                                                  # after). false = a lettering that fails a check is asked a third time
                 "captions": True,              # captions on the page's paper are lettered by rule, in one look for the project
                 "short_review": True},          # true: a review is answered as the fields that change only ({} =
                                                  # nothing changes), laid over the answer before - a review that
                                                  # changes little is a few tokens, not the whole object again. It
                                                  # changes how a review is worded.
    # who translates (transapp/who.py): the person's own AI agent or the person, page by page, next to this app
    "agent": {"finish_rest": True,               # "Finish the rest with this app" for pages an agent left unfinished
              "style_note": True,                # a per-project note for whoever translates (the agent and this app's model)
              "letter_when": "page"},            # page = a 🤖 page is lettered once its lines are in; end = after the last 🤖 line
    "limits": {"max_pages": 500, "max_upload_mb": 600,
               "max_page_mb": 50,          # one page: a loose picture, one inside a zip / cbz (unpacked), one behind a link
               "max_page_mp": 64,          # …and its pixels (megapixels): a huge picture in few bytes is still refused
               "gpu_page_mp": 64,          # a bigger page goes to the layout model scaled down to this (it keeps its size)
               "read_page_mp": 0,          # the size line: a page above this is made smaller to it before it is read
                                           # (in its own format and place; its downloads are then that size); 0 = off,
                                           # the default here; a server may set 4
               "max_unpacked_mb": 2000,    # all pages of one zip / cbz / rar / cbr / 7z / cb7 / epub, unpacked
               "max_archive_mb": 400,      # one rar / cbr / 7z / cb7's own bytes, before its index is read
               "max_entries": 10000,       # entries one rar / cbr / 7z / cb7 may hold (counted as it is read)
               "max_script_mb": 10,        # one script file imported back (.csv / .tsv / .xlsx / .docx / .txt): a script is small
               "max_psd_pages": 500,       # pages in one layered-PSD download: each is made one at a time
               "psd_seconds": 1800,        # …and how long the whole build may take (a client that waits longer is told why);
                                           # measured 1.4 s a 2000 x 3000 page, so the 500-page cap fills in about 12 minutes
               "max_strip_width": 3000,    # the widest scroll strip that is cut into pages (px; strips are 690 – 1,600)
               "strip_cut_mb": 1536,       # the strip cut's own process: at most this much memory (address space, MB) …
               "strip_cut_seconds": 300,   # … and this long
               "import_mb": 2048,          # the decode of PDF pages, TIFF / PSD files and pictures that cannot stay as
               "import_seconds": 1800,     # they are (CMYK, 16-bit, ICC, …): its own process, this much memory / time
               "picture_work": 1},         # whole decoded pages in the server process at once (export flatten; a run's
                                           # crops and page picture are the decode child's); a download that waits 30 s
                                           # for an API client: 503 busy
}


def _merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


SECRETS = (("server", "token"), ("llm", "api_key"))   # each may also come from <key>_file or the environment
# the keys of the secrets and of their files: an empty environment variable for one of them counts as unset (Docker
# Compose and systemd give an empty value for a variable left blank), so a configured file is still used
SECRET_KEYS = {(sec, k) for sec, key in SECRETS for k in (key, key + "_file")}
# the same as environment variables: never given to a process the app starts (none of them needs the token or the key)
SECRET_ENV = {f"TRANSAPP_{sec}_{k}".upper() for sec, k in SECRET_KEYS}
_warned = set()


def child_env(**extra):
    """The environment for a process the app starts (the GPU worker, the model server, the link readers, the PDF tools):
    the app's own without the API token, the model server's key and the variables naming their files; then extra."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in SECRET_ENV}
    env.update(extra)
    return env


def _loopback(host):
    """Does the server address reach this computer only (127.x, ::1, localhost)?"""
    host = str(host or "").strip("[]")
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _start_warnings(cfg):
    """Warnings for the server log at start: an API others can reach without a token."""
    host = (cfg.get("server") or {}).get("host")
    if not _loopback(host) and not (cfg.get("server") or {}).get("token"):
        _warn(f"server.host is {host} (reachable from other computers) and no server.token is set: anyone who can reach "
              f"the port can use the API")


def _warn(msg):
    """A warning for the server log, once per process."""
    if msg not in _warned:
        _warned.add(msg)
        print(f"[transapp] warning: {msg}", file=sys.stderr, flush=True)


def others_can_read(path):
    """Can other users read or change this file (any group / other mode bit)? Not checked on Windows."""
    if os.name == "nt":
        return False
    try:
        return bool(os.stat(path).st_mode & 0o077)
    except OSError:
        return False


def _secrets(cfg, path, from_env):
    """server.token and llm.api_key: the environment (TRANSAPP_SERVER_TOKEN, TRANSAPP_LLM_API_KEY) first, else the file
    named by <key>_file (relative to the config file's folder; a warning when it is not mode 600), else the plain value in
    the config file (still works, with a warning). A named file that cannot be read or is empty stops the start."""
    base = os.path.dirname(os.path.abspath(path))
    for sec, key in SECRETS:
        part, name = cfg[sec], f"{sec}.{key}"
        if (sec, key) in from_env:
            continue
        fname = str(part.get(key + "_file") or "")
        if fname:
            fpath = os.path.join(base, os.path.expanduser(fname))
            try:
                with open(fpath, encoding="utf-8") as f:
                    value = f.read().strip()
            except (OSError, UnicodeError):
                raise ValueError(f"{name}_file cannot be read: {fpath}") from None
            if not value:
                raise ValueError(f"{name}_file is empty: {fpath}")
            if others_can_read(fpath):
                _warn(f"{name}_file can be read by other users: chmod 600 {fpath}")
            if part.get(key):
                _warn(f"{name} and {name}_file are both set: the file is used")
            part[key] = value
        elif part.get(key):
            _warn(f"{name} is written as plain text in {os.path.basename(path)}: better in the environment variable "
                  f"TRANSAPP_{sec.upper()}_{key.upper()} or in a file named by {name}_file (mode 600)")
            if others_can_read(path):
                _warn(f"{os.path.basename(path)} holds {name} and can be read by other users: chmod 600 {path}")


def load(path=None, secrets=True):
    """-> the config as nested dicts. Order: DEFAULTS < the TOML file < TRANSAPP_<SECTION>_<KEY> environment variables;
    then server.token / llm.api_key from their files (_secrets; secrets=False leaves them as they are, for tools that do
    not need them)."""
    path = path or os.environ.get("TRANSAPP_CONFIG") or os.path.join(REPO, "config.toml")
    cfg = copy.deepcopy(DEFAULTS)   # never the shared defaults themselves: the overrides below write into the result
    if os.path.isfile(path):
        with open(path, "rb") as f:
            cfg = _merge(cfg, tomllib.load(f))
    from_env = set()
    for sec, keys in cfg.items():
        for k, v in list(keys.items()):
            env = os.environ.get(f"TRANSAPP_{sec}_{k}".upper())
            if not env or not env.strip():   # an empty or blank variable counts as unset (an unset ${VAR} in Compose,
                # an empty Environment= line)
                continue
            from_env.add((sec, k))
            if isinstance(v, bool):
                keys[k] = truthy(env)
            elif isinstance(v, int):
                keys[k] = int(env)
            elif isinstance(v, float):
                keys[k] = float(env)
            elif isinstance(v, list):
                keys[k] = env.split()
            else:
                keys[k] = env
    for k in ("data", "models", "fonts"):
        cfg["paths"][k] = os.path.abspath(os.path.expanduser(cfg["paths"][k]))
    if not str(cfg["server"].get("host") or "").strip():
        # an empty host would listen on every interface: say so instead of guessing
        raise ValueError("server.host is empty: write 127.0.0.1 (this computer only) or 0.0.0.0 (every interface)")
    if secrets:
        _secrets(cfg, path, from_env)
        _start_warnings(cfg)
    return cfg


def gpu_page_mp(cfg=None):
    """limits.gpu_page_mp: the most megapixels a page is given to the layout model with (a bigger one is scaled down for
    the model, its finds scaled back to the page; the page itself keeps its size). A malformed or non-positive value gives
    the default."""
    dflt = float(DEFAULTS["limits"]["gpu_page_mp"])
    try:
        v = float(((cfg or {}).get("limits") or {}).get("gpu_page_mp") or dflt)
    except (TypeError, ValueError):
        return dflt
    return v if v > 0 else dflt


# a plain e-mail address, the letters a mailto: link can hold as they are (no ?, &, #, spaces or quotes)
ABOUT_CONTACT_RE = re.compile(r"[A-Za-z0-9._+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


def about_contact(cfg=None):
    """about.contact: the address the bottom bar's "E-mail us" names (GET /api/info features.about.contact), or "" when it
    is empty or not a plain address (then the bar names none)."""
    v = ((cfg or {}).get("about") or {}).get("contact")
    v = v.strip() if isinstance(v, str) else ""
    return v if len(v) <= 254 and ABOUT_CONTACT_RE.fullmatch(v) else ""


def read_page_mp(cfg=None):
    """limits.read_page_mp: the size line in megapixels (a page above it is made smaller to it before it is read: Jobs
    ._size_line), or 0 = off (the default; a malformed, non-positive or non-finite value is off too)."""
    try:
        v = float(((cfg or {}).get("limits") or {}).get("read_page_mp") or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if v > 0 and v != float("inf") else 0.0


def truthy(v):
    """A config / environment value as a bool ("1", "true", "yes", "on" in any case; a real bool as it is)."""
    return v if isinstance(v, bool) else str(v).strip().lower() in ("1", "true", "yes", "on")


FINDER_FILES = ("server_bin", "loader", "model", "mmproj")


def finder_section(cfg):
    """The [finder] section with its paths resolved: a relative file or library folder is under [paths] models (the
    defaults: models/qwen4/…, models/llama.cpp/finder-fast|finder-stock/…); an absolute one stays as it is."""
    f = dict(cfg.get("finder") or {})
    models = os.path.abspath(os.path.expanduser((cfg.get("paths") or {}).get("models") or os.path.join(REPO, "models")))
    under = lambda v: v if not v or os.path.isabs(os.path.expanduser(v)) else os.path.join(models, v)   # noqa: E731
    for role in ("fast", "stock"):
        for k in FINDER_FILES:
            f[f"{role}_{k}"] = under(str(f.get(f"{role}_{k}") or ""))
        f[role + "_lib_dir"] = os.pathsep.join(under(p) for p in str(f.get(role + "_lib_dir") or "").split(os.pathsep) if p)
    return f


def finder_missing(fcfg, role):
    """The text finder's missing files for one of its passes ("fast" / "stock"): [] when that pass can start. A model in
    shards (…-00001-of-00003.gguf) needs every shard next to the first. fcfg = finder_section(cfg) (absolute paths)."""
    need = [fcfg.get(role + "_server_bin"), fcfg.get(role + "_model"), fcfg.get(role + "_mmproj")]
    if fcfg.get(role + "_loader"):
        need.append(fcfg.get(role + "_loader"))
    m = re.search(r"-00001-of-(\d{5})\.gguf$", str(fcfg.get(role + "_model") or ""))
    if m:
        need += [fcfg[role + "_model"][:m.start()] + f"-{i:05d}-of-{m.group(1)}.gguf" for i in range(2, int(m.group(1)) + 1)]
    return [p or f"[finder] {role}_…" for p in need if not (p and os.path.isfile(p))]


def finder_ready(fcfg):
    """Can the text finder run on this machine: the files of at least one of its two passes are there."""
    return not finder_missing(fcfg, "fast") or not finder_missing(fcfg, "stock")


def user_dir(cfg, user="local"):
    """The folder of one user's projects, stars, order and settings. One user ("local") until accounts exist."""
    if not user.replace("-", "").replace("_", "").isalnum():
        raise ValueError("bad user id")
    return os.path.join(cfg["paths"]["data"], "users", user)
