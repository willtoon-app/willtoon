# SPDX-License-Identifier: AGPL-3.0-only
"""CLI and imports: `python -m transapp.worker typeset <dir>` emits JSON events and writes out/*.png + _fit.json; bad usage
exits 2 (nothing on stdout); a missing folder exits 1 with an error event. GPU paths (detect, OCR, LaMa) are import-checked
only: no model is loaded. Run:
python tests/test_worker_cli.py"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

check = Checker()
PY = sys.executable
ENV = dict(os.environ, PYTHONPATH=pagekit.REPO, TRANSAPP_MODELS=os.path.join(pagekit.SCRATCH, "no_models"))


def worker(*args):
    r = subprocess.run([PY, "-m", "transapp.worker", *args], capture_output=True, text=True, env=ENV, timeout=600)
    return r.returncode, r.stdout, r.stderr


# ---- typeset through the CLI, two pages, one of them named
job = pagekit.new_job("cli", {"src": "ja", "dst": "en", "font": "en_sans"})
for name in ("001", "002"):
    p = pagekit.six_balloons()
    p.write(job, name)
    pagekit.write_trans(job, {i: {"tr": "Hello there!"} for i in range(1, 7)}, name)
code, out, err = worker("typeset", job)
ev = [json.loads(x) for x in out.splitlines() if x.strip()]
check(code == 0, f"typeset exits 0 (stderr: {err.strip()[-200:]!r})")
check([e for e in ev if e.get("stage") == "lettering"] == [{"stage": "lettering", "page": 1, "of": 2, "name": "001"},
                                                           {"stage": "lettering", "page": 2, "of": 2, "name": "002"}],
      "lettering events per page")
check({"done": "typeset", "pages": 2} in ev and "seconds" in ev[-1], f"done + seconds events ({ev[-2:]})")
check(all(os.path.getsize(os.path.join(job, "out", n + ".png")) > 1000 for n in ("001", "002")), "out/001.png and out/002.png written")
fit = pagekit.read_fit(job, "001")
check(len(fit) == 6 and all(v["dir"] == "h" and v["size"] > 9 for v in fit.values()), f"out/001_fit.json: 6 lines {fit[1]}")
code, out, _ = worker("typeset", job, "002")
ev = [json.loads(x) for x in out.splitlines() if x.strip()]
check(code == 0 and {"done": "typeset", "pages": 1} in ev, "a named page only")

# ---- bad usage / errors
code, out, err = worker("translate", job)
check(code == 2 and out == "" and "typeset" in err, "unknown command: exit 2, usage on stderr, nothing on stdout")
code, out, _ = worker("typeset")
check(code == 2 and out == "", "no project folder given: exit 2")
code, out, _ = worker("typeset", os.path.join(pagekit.SCRATCH, "missing_project"))
check(code == 1 and "error" in json.loads(out.splitlines()[-1]), "missing project folder: exit 1 with an error event")
os.remove(os.path.join(job, "masks", "001_text.png"))
code, out, err = worker("typeset", job, "001")
check(code == 1 and json.loads(out.splitlines()[-1]).get("error", "").startswith("FileNotFoundError"),
      "a stage failure: exit 1, error event, traceback on stderr")

# ---- GPU paths: import only
from transapp import langs  # noqa: E402
from transapp.worker import detect, inpaint, ocr  # noqa: E402
check(callable(detect.detect) and callable(detect.load_layout) and callable(inpaint.inpaint) and callable(inpaint.Lama),
      "detect / inpaint modules import, functions exist")
check(set(ocr.ENGINES) == {"manga-ocr", "paddle-ko", "paddle-en", "paddle-ru", "paddle-latin", "paddle-cyr", "vlm"},
      "OCR engines as CONTRACT §4.1")
empty = os.path.join(pagekit.SCRATCH, "no_models")
check(ocr.installed(empty) == {"manga-ocr": False, "paddle-ko": False, "paddle-en": False, "paddle-ru": False,
                               "paddle-latin": False, "paddle-cyr": False, "vlm": True},
      "empty models folder: only vlm")
check(ocr.pick("ja", "", empty) == "vlm" and ocr.pick("ko", "paddle-ko", empty) == "vlm" and ocr.pick("en", "", empty) == "vlm",
      "pick: falls back to the first installed of SOURCES[src].ocr (vlm)")
# the six new sources: the four Latin ones and both Chinese read by paddle-en, Russian by paddle-ru, and every one of them
# falls to vlm while its recogniser is not installed
check(all(ocr.pick(c, "", empty) == "vlm" for c in ("es", "pt", "de", "ru", "zh-hans", "zh-hant")),
      "pick: a new source with no recogniser installed falls to vlm")
for c in ("es", "pt", "de", "zh-hans", "zh-hant"):
    check(langs.SOURCES[c].ocr[0] == "paddle-en", f"{c}: its first engine is paddle-en")
check(langs.SOURCES["ru"].ocr == ("paddle-ru", "vlm"), "ru: paddle-ru first, then vlm")
fake = os.path.join(pagekit.SCRATCH, "fake_models")
os.makedirs(os.path.join(fake, "manga-ocr-base"), exist_ok=True)
with open(os.path.join(fake, "manga-ocr-base", "config.json"), "w") as f:
    f.write("{}")
check(ocr.pick("ja", "", fake) == "manga-ocr" and ocr.pick("ja", "vlm", fake) == "vlm" and ocr.pick("ko", "manga-ocr", fake) == "manga-ocr"
      and ocr.pick("ko", "", fake) == "vlm", "pick: wanted if installed, else the source's order")
try:
    ocr.load("paddle-ko", empty)
    check(False, "paddle-ko without its files: load raises")
except ocr.ModelMissing as e:
    check("ocr/paddle-ko" in str(e), f"paddle-ko without its files: ModelMissing naming the folder ({e})")
check(ocr.load("vlm", empty)(["a", "b"], [{}, {}]) == ["", ""], "vlm reads '' per crop")
check(callable(ocr.MangaOCR) and ocr.engine_dir(empty, "paddle-en").endswith("ocr/paddle-en"), "MangaOCR class present; engine folder")

check.done()
