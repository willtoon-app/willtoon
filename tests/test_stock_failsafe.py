# SPDX-License-Identifier: AGPL-3.0-only
"""T-FAILSAFE: what the finder does when the stock build cannot start, with the message a glibc-2.38 build prints on
Ubuntu 22.04. A stand-in stock binary prints the real loader message and exits 1; no GPU, no models.

This file both PROVES today's behaviour and pins the fail-safe the patch adds:
  1. the flagged page keeps the fast pass's result (not the reader's layout, which would lose the finds);
  2. the project goes on (both pages written, the done line emitted);
  3. one plain log line names the cause, and for a glibc failure it says glibc 2.38 and names [finder] stock_loader;
  4. the reason reaches job.json as finder_stock_failed (+ finder_stock_reason), so a person sees it in the project;
  5. the stock server is not started again for the rest of the project (one start attempt, proven by a counter file);
  6. nothing waits for page_seconds: the stage returns in a couple of seconds.

Usage: <python> tests/test_stock_failsafe.py
"""
import contextlib
import io
import json
import os
import stat
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tests.fake_llm import Check, scratch_dir  # noqa: E402
from pagekit import Page, new_job  # noqa: E402

check = Check()

import transapp.worker.finder as F  # noqa: E402

F.RAM_STOP_GB = 0
F.time = types.SimpleNamespace(time=time.time, sleep=lambda s: time.sleep(min(s, 0.02)))

# The exact text ld.so prints on this PC for the b12994 build (measured with `ldd` / a plain start).
GLIBC_MSG = ("/opt/models/llama.cpp/finder-stock/llama-server: /lib/x86_64-linux-gnu/libc.so.6: version "
             "`GLIBC_2.38' not found (required by /opt/models/llama.cpp/finder-stock/libllama-server-impl.so)")
# a different start failure, to prove the cause is read and not guessed
OTHER_MSG = "error while loading shared libraries: libggml-cuda.so: cannot open shared object file: No such file or directory"

SIZES = {"001": (600, 800), "002": (640, 800)}
BAL = (150, 200, 100, 150)
CAP = [400, 50, 450, 300]
F_BAL = ([128, 115, 172, 285], "あいう", "bubble")
F_CAP = ([402, 52, 448, 298], "かきく", "caption")

TMP = scratch_dir("worker", "failsafe_")


def project(pages=("001", "002")):
    job = new_job("finder", {"src": "ja", "dst": "en"})
    for p in pages:
        W, H = SIZES[p]
        pg = Page(W, H, "ja")
        pg.panels = [[0, 0, W, H]]
        pg.balloon(*BAL)
        pg.caption(CAP)
        pg.write(job, p, clean=False)
    return job


def dying_bin(name, msg, count_file):
    """A stand-in stock binary: writes one line to a counter file each time it is started, prints msg, exits 1."""
    p = os.path.join(TMP, f"{name}.sh")
    with open(p, "w") as f:
        f.write("#!/bin/sh\n")
        f.write('echo started >> "' + count_file + '"\n')
        f.write("echo '" + msg.replace("'", "'\\''") + "' >&2\n")
        f.write("exit 1\n")
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


def starts(count_file):
    if not os.path.isfile(count_file):
        return 0
    with open(count_file) as f:
        return len([ln for ln in f if ln.strip()])


def cfg_of(name, stock_bin, fast_answers, port):
    """A [finder] config with a stand-in fast model (it answers) and the given stock binary."""
    from tests import fake_finder_server as ffs
    mm = os.path.join(TMP, "mmproj.gguf")
    open(mm, "wb").close()
    fast_sc = ffs.scenario(os.path.join(TMP, f"{name}_fast.json"),
                           log=os.path.join(TMP, f"{name}_fast.log"), **fast_answers)
    wrap = os.path.join(TMP, "fake-llama-server")
    if not os.path.isfile(wrap):
        with open(wrap, "w") as f:
            f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(REPO, "tests", "fake_finder_server.py")}" "$@"\n')
        os.chmod(wrap, os.stat(wrap).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    # the stock "model" files must look installed: an empty file is enough for installed()
    smodel = os.path.join(TMP, f"{name}_stock.gguf")
    open(smodel, "wb").close()
    return {"port": port, "page_seconds": 30, "big_share": 0.15,
            "fast_server_bin": wrap, "fast_lib_dir": "", "fast_loader": "",
            "fast_model": fast_sc, "fast_mmproj": mm, "fast_args": [], "fast_offload_min": 256,
            "stock_server_bin": stock_bin, "stock_lib_dir": "", "stock_loader": "",
            "stock_model": smodel, "stock_mmproj": mm, "stock_args": [], "stock_offload_min": 900}


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run(job, cfg):
    os.environ["TRANSAPP_FINDER"] = json.dumps(cfg)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        F.finder(job, [])
    return [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()]


def lay(job, p):
    with open(os.path.join(job, "layout", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def rec(job, p):
    with open(os.path.join(job, "finder", p + ".json"), encoding="utf-8") as f:
        return json.load(f)


def answer_for(p):
    import tests.fake_finder_server as ffs
    return ffs.answer([F_BAL], SIZES[p])


def case_glibc():
    """The stock build dies with the glibc message. One page is flagged so the stock pass is reached."""
    print("\n— the stock build cannot start: glibc 2.38 not found")
    job = project()
    before = {p: lay(job, p) for p in SIZES}
    cnt = os.path.join(TMP, "glibc_starts.txt")
    if os.path.exists(cnt):
        os.remove(cnt)
    stock = dying_bin("glibc", GLIBC_MSG, cnt)
    # page 002 is flagged: the fast answer covers the balloon but not the caption the reader found
    cfg = cfg_of("glibc", stock, {"answers": {"%dx%d" % SIZES[p]: answer_for(p) for p in SIZES}}, free_port())
    t0 = time.time()
    ev = run(job, cfg)
    took = time.time() - t0

    # the failure is announced once, as its own event, so the app can flag the project
    failed_ev = [e for e in ev if e.get("stock_failed")]
    check(len(failed_ev) == 1, f"one stock_failed event ({len(failed_ev)})")
    # a flagged page that had a fast answer now keeps it: its record says used=fast (no note, because the page was read)
    flagged = {p for p in SIZES if rec(job, p).get("used") == "fast" and lay(job, p).get("finder") == "fast"}
    check(len(flagged) >= 1, f"at least one flagged page kept the fast result ({sorted(flagged)})")
    for p in SIZES:
        r = rec(job, p)
        after = lay(job, p)
        check(after.get("finder") == "fast", f"page {p}: it keeps the FAST pass's result (finder={after.get('finder')})")
        check(r.get("used") == "fast", f"…page {p}: finder/{p}.json says used={r.get('used')!r}")
        check(after.get("w") and after.get("h"), f"…page {p}: the layout is still written")
    check(len([e for e in ev if e.get("done") == "finder"]) == 1, "the project goes on: one done line")
    check(took < 20, f"no wait to page_seconds (30): the stage returned in {took:.1f} s")
    check(starts(cnt) == 1, f"the stock server was started once, not retried (starts={starts(cnt)})")

    warns = [e.get("warning") or "" for e in ev]
    blob = " ".join(warns)
    check("glibc 2.38" in blob, f"a log line names the cause (glibc 2.38): {blob[:120]!r}")
    check("stock_loader" in blob, "…and names [finder] stock_loader as the way out")
    check("GLIBC_2.38" not in blob or "glibc 2.38" in blob, "…in plain words, not only the raw ld.so text")

    # The WORKER never writes job.json — the app does, from the `stock_failed` line above (jobs.py), and
    # tests/test_jobs_finder.py proves that half end to end with a stand-in worker. Here the contract is the line itself:
    # it must carry the flag and a reason the app can store unchanged.
    if failed_ev:
        check(failed_ev[0].get("stock_failed") is True, "the stock_failed line carries the flag")
        check("glibc 2.38" in str(failed_ev[0].get("reason") or ""),
              f"…and the plain reason the app records ({str(failed_ev[0].get('reason'))[:70]!r})")
    else:
        check(False, "a stock_failed line was emitted")


def case_other():
    """A start failure that is NOT about glibc: the cause is reported as it is, not guessed at."""
    print("\n— the stock build cannot start: a missing .so")
    job = project()
    cnt = os.path.join(TMP, "other_starts.txt")
    if os.path.exists(cnt):
        os.remove(cnt)
    stock = dying_bin("other", OTHER_MSG, cnt)
    cfg = cfg_of("other", stock, {"answers": {"%dx%d" % SIZES[p]: answer_for(p) for p in SIZES}}, free_port())
    ev = run(job, cfg)
    warns = " ".join(e.get("warning") or "" for e in ev)
    check("libggml-cuda.so" in warns or "shared libraries" in warns, f"the real cause is quoted: {warns[:120]!r}")
    check("glibc" not in warns.lower(), "…and glibc is NOT claimed when it was not the cause")
    check(starts(cnt) == 1, "…the stock server was started once")
    no_server_logs(job)


def no_server_logs(job):
    """The finder servers' logs never land in the project folder (the hosted build seals and uploads it) and the private temp
    logs are gone once the servers stopped."""
    in_job = [os.path.join(d, f) for d, _, fs in os.walk(job) for f in fs if f.endswith(".log")]
    check(in_job == [], f"no server log in the project folder ({in_job[:2]})")
    import tempfile
    left = [f for f in os.listdir(tempfile.gettempdir()) if f.startswith("transapp_finder_")]
    check(left == [], f"…and no finder temp log left behind ({left[:2]})")


def case_fast_only():
    """The stock build is not installed at all: today's path, which must not change."""
    print("\n— the stock model is not installed (unchanged path)")
    job = project()
    cfg = cfg_of("fastonly", "", {"answers": {"%dx%d" % SIZES[p]: answer_for(p) for p in SIZES}}, free_port())
    cfg["stock_model"] = ""
    ev = run(job, cfg)
    for p in SIZES:
        check(lay(job, p).get("finder") in ("fast", "app"), f"page {p}: finder={lay(job, p).get('finder')!r}")
    check(len([e for e in ev if e.get("done") == "finder"]) == 1, "the project goes on")
    no_server_logs(job)


def main():
    case_glibc()
    case_other()
    case_fast_only()
    print()
    check.done()


if __name__ == "__main__":
    sys.exit(main())
