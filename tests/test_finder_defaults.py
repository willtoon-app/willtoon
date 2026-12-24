# SPDX-License-Identifier: AGPL-3.0-only
"""🔍 The text finder's default file places (transapp/config.py finder_section / finder_missing / finder_ready) and its
"optional" entries in the installer's list (tools/models.json, tools/install.py): with the files at the default places
under [paths] models the finder is ready with no config edit; a missing file, shard or build = not ready (the usual path);
an absolute path stays as it is; the installer never counts the finder's files as missing. Made-up empty files; no model,
no GPU. Usage: <python> tests/test_finder_defaults.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from transapp import config  # noqa: E402

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


tmp = tempfile.mkdtemp(prefix="finder_defaults_", dir=os.environ.get("TMPDIR") or None)
models = os.path.join(tmp, "models")
os.makedirs(models)
cfg = {"paths": {"models": models}, "finder": dict(config.DEFAULTS["finder"])}

# 1. the defaults are relative names under [paths] models
d = config.DEFAULTS["finder"]
rel = [d[f"{r}_{k}"] for r in ("fast", "stock") for k in ("server_bin", "model", "mmproj", "lib_dir")]
check(all(v and not os.path.isabs(v) for v in rel), "every default finder file / library path is a relative name")
f = config.finder_section(cfg)
check(f["fast_model"] == os.path.join(models, "qwen4", "Qwen4-35B-A3B-p152s-00001-of-00002.gguf")
      and f["stock_server_bin"] == os.path.join(models, "llama.cpp", "finder-stock", "llama-server")
      and f["fast_lib_dir"] == os.path.join(models, "llama.cpp", "finder-fast") and f["fast_loader"] == "",
      "finder_section puts them under [paths] models; an empty loader stays empty")
check(cfg["finder"]["fast_model"] == d["fast_model"], "finder_section does not change the config it reads")
check(not config.finder_ready(f) and len(config.finder_missing(f, "stock")) == 4,
      "no files there: not ready (stock misses server, both shards and the mmproj)")


def touch(rel_path):
    p = os.path.join(models, *rel_path.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "wb").close()
    return p


# 2. the stock pass's files at the default places, but one shard short -> still not ready
touch("llama.cpp/finder-stock/llama-server")
touch("qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf")
touch("qwen4/mmproj-F16.gguf")
f = config.finder_section(cfg)
miss = config.finder_missing(f, "stock")
check(not config.finder_ready(f) and miss == [os.path.join(models, "qwen4", "Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf")],
      "a model in shards with shard 2 missing: not ready, and the missing shard is named")
touch("qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf")
check(config.finder_ready(config.finder_section(cfg)), "every stock file at its default place: ready with no config edit")
check(config.finder_missing(config.finder_section(cfg), "fast") != [], "the fast pass still misses its files (each pass on its own)")
touch("llama.cpp/finder-fast/llama-server")
touch("qwen4/Qwen4-35B-A3B-p152s-00001-of-00002.gguf")
touch("qwen4/Qwen4-35B-A3B-p152s-00002-of-00002.gguf")
check(config.finder_missing(config.finder_section(cfg), "fast") == [], "the fast pass's files at their default places: it can start")

# 3. an absolute path stays; a loader named and absent = not ready; an empty path = missing
other = os.path.join(tmp, "elsewhere.gguf")
open(other, "wb").close()
cfg2 = {"paths": {"models": models}, "finder": dict(d, stock_model=other, fast_loader="lib/ld.so")}
f2 = config.finder_section(cfg2)
check(f2["stock_model"] == other and config.finder_missing(f2, "stock") == [], "an absolute model path is used as it is")
check(config.finder_missing(f2, "fast") == [os.path.join(models, "lib", "ld.so")], "a named loader that is not there makes its pass not ready")
cfg3 = {"paths": {"models": models}, "finder": dict(d, stock_model="", fast_mmproj="")}
check(not config.finder_ready(config.finder_section(cfg3)), "an emptied file line = that pass is not ready")
cfg4 = {"paths": {"models": models}, "finder": dict(d, fast_lib_dir="llama.cpp/finder-fast" + os.pathsep + "/opt/cuda/lib")}
check(config.finder_section(cfg4)["fast_lib_dir"] == os.path.join(models, "llama.cpp", "finder-fast") + os.pathsep + "/opt/cuda/lib",
      "library folders joined with the path separator: each relative one under [paths] models")

# 4. the installer's list: the finder's model files are "optional" entries at the default places, and its llama.cpp builds
# are optional program entries (models/llama.cpp/finder-stock/…). The 3 STOCK models have a download source now (the
# one-click installer fetches them); the trimmed fast copy is not published, so it has none and never will.
with open(os.path.join(REPO, "tools", "models.json"), encoding="utf-8") as fh:
    M = json.load(fh)
opt = M.get("optional", [])
opt_models = [e for e in opt if e.get("kind", "model") == "model"]
dests = {e["dest"] for e in opt_models}
want = {"models/" + d[k] for k in ("fast_model", "fast_mmproj", "stock_model", "stock_mmproj")}
want |= {"models/qwen4/Qwen4-35B-A3B-p152s-00002-of-00002.gguf", "models/qwen4/Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf"}
check(dests == want, f"tools/models.json 'optional' = the finder's model files at their default places ({len(opt_models)})")
check(all(e.get("optional") and len(e.get("sha256", "")) == 64 and e.get("size", 0) > 0 for e in opt_models),
      "each says why it is optional, and has its size and sha256")
check(all(bool(e.get("url")) == ("p152s" not in e["dest"]) for e in opt_models),
      "the 3 stock models have a download source; the unpublished fast copy has none")
check(not {e["dest"] for e in M["files"]} & dests, "none of them is in the required list")
builds = [e for e in opt if e.get("kind") == "program"]
check(builds and all(e.get("optional") and e.get("url") and e.get("platform") for e in builds),
      f"the finder's llama.cpp builds are optional program entries with a source ({len(builds)})")
run = subprocess.run([sys.executable, os.path.join(REPO, "tools", "install.py"), "--check", "--skip-needs", "--quick",
                      "--dest", os.path.join(tmp, "empty_models"), "--fonts", os.path.join(tmp, "empty_fonts"),
                      "--config", os.path.join(tmp, "none.toml"), "--no-config", "--only", "qwen4-finder"], capture_output=True, text=True, timeout=120)
rows = [ln for ln in run.stdout.splitlines() if "qwen4-finder" in ln]
check(run.returncode == 0 and len(rows) == len(opt_models) and all("optional" in r for r in rows),
      f"install.py --check: the finder's absent files are 'optional', not missing (rc {run.returncode})")

shutil.rmtree(tmp)
print(f"\n{'FAILED: ' + str(len(fails)) if fails else 'all passed'}")
sys.exit(1 if fails else 0)
