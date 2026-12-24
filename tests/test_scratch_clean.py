# SPDX-License-Identifier: AGPL-3.0-only
"""The tests' scratch folders: a folder made by tmp_root() / scratch_dir() (tests/fake_llm.py) or pagekit.new_job() goes when
its run passes (Check.done / Checker.done) and stays when the run fails (done() names it in the log) or crashes, or always
with TRANSAPP_KEEP_TMP=1; no test removes its own folder before done(). Each case runs in a child Python with its own made-up scratch root. Usage: <python> tests/test_scratch_clean.py"""
import glob
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
from tests.fake_llm import Check, scratch_dir  # noqa: E402

check = Check()
base = scratch_dir("scratch_clean", "sc_")
HEAD = f"import os, sys\nsys.path.insert(0, {REPO!r})\nsys.path.insert(0, {os.path.join(REPO, 'tests')!r})\n"
SERVER = HEAD + """from tests.fake_llm import Check, tmp_root
d = tmp_root("case_")
open(os.path.join(d, "page.png"), "wb").write(b"x" * 1000)
print("DIR", d, flush=True)
"""
WORKER = HEAD + """import pagekit
d = pagekit.new_job("case", {"src": "ja", "dst": "en"})
print("DIR", d, flush=True)
"""


def run(code, keep=False):
    env = dict(os.environ, TRANSAPP_TEST_TMP=base)
    env.pop("TRANSAPP_KEEP_TMP", None)
    if keep:
        env["TRANSAPP_KEEP_TMP"] = "1"
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    dirs = [ln.split(" ", 1)[1] for ln in p.stdout.splitlines() if ln.startswith("DIR ")]
    return p.returncode, (dirs[0] if dirs else ""), p.stdout + p.stderr


code, d, out = run(SERVER + "c = Check(); c(True, 'fine'); c.done()\n")
check(code == 0 and d.startswith(os.path.join(base, "server")) and not os.path.exists(d),
      f"a passing run removes its tmp_root folder (exit {code}, last line {out.strip().splitlines()[-1:]})")

code, d, out = run(SERVER + "c = Check(); c(True, 'fine'); c(False, 'broken'); c.done()\n")
check(code == 1 and os.path.isfile(os.path.join(d, "page.png")) and f"scratch kept: {d}" in out,
      "a failing run keeps its folder, its files and names it in the log")
check(out.rstrip().endswith("1/2 passed"), "… and the last line is still the count")

code, d, out = run(SERVER + "raise RuntimeError('boom')\n")
check(code == 1 and os.path.isdir(d), "a crashed run (no done()) keeps its folder")

code, d, out = run(SERVER + "c = Check(); c(True, 'fine'); c.done()\n", keep=True)
check(code == 0 and os.path.isdir(d) and f"scratch kept: {d}" in out, "TRANSAPP_KEEP_TMP=1 keeps the folder of a passing run")

code, d, out = run(SERVER + "print('DIR2', tmp_root('two_'), flush=True)\nc = Check(); c(True, 'fine'); c.done()\n")
d2 = next((ln.split(" ", 1)[1] for ln in out.splitlines() if ln.startswith("DIR2 ")), "")
check(code == 0 and d2 and not os.path.exists(d) and not os.path.exists(d2), "a run with two folders removes both")

code, d, out = run(WORKER + "c = pagekit.Checker(); c(True, 'fine'); c.done()\n")
check(code == 0 and d.startswith(os.path.join(base, "worker")) and not os.path.exists(d),
      f"pagekit: a passing run removes its project folder (exit {code}, last line {out.strip().splitlines()[-1:]})")
code, d, out = run(WORKER + "c = pagekit.Checker(); c(False, 'broken'); c.done()\n")
check(code == 1 and os.path.isfile(os.path.join(d, "job.json")) and f"scratch kept: {d}" in out,
      "pagekit: a failing run keeps its project folder")

check(sorted(os.listdir(base)) == ["server", "worker"], f"nothing else is written under the scratch root ({sorted(os.listdir(base))})")
self_removed = []
for f in sorted(glob.glob(os.path.join(REPO, "tests", "test_*.py"))):
    src = open(f, encoding="utf-8").read()
    for name in set(re.findall(r"^\s*(\w+)\s*=\s*(?:tmp_root|scratch_dir)\(", src, re.M)):
        if re.search(r"rmtree\(\s*" + name + r"\s*[,)]", src):
            self_removed.append(f"{os.path.basename(f)}: {name}")
check(not self_removed, f"no test removes its own scratch folder itself (done() keeps it after a failure) {self_removed or ''}")

shutil.rmtree(os.path.join(base, "server"), ignore_errors=True)   # the kept folders of the failing cases above
shutil.rmtree(os.path.join(base, "worker"), ignore_errors=True)
check.done()
