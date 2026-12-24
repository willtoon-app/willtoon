# SPDX-License-Identifier: AGPL-3.0-only
"""The SVG lettering's own work folders left by killed processes are swept: no models, no
network, no drawing; made-up folders in this test's own scratch folder only (never the machine's temp folder).

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_letter_spec_sweep.py

What is checked, and why:
  - a process's own folder (letter_spec._own_dir) holds a lock file while the process lives; after a SIGKILL (atexit
    cannot run) the folder stays, and sweep_stale removes it; a live process's folder is kept, also when it is old, and
    removed once that process is killed; a normal end leaves nothing (atexit);
  - a folder without a lock file (made before there was one, or a process killed while taking it) goes by its age: kept
    while it or its cache / data folder changed within the hour, removed after;
  - only this user's plain folders with exactly the own folders' name, directly in the swept folder: a link of that
    name (to a folder outside) is neither followed nor removed, a link inside a removed folder is not followed (what it
    points to stays), a file of that name, other names, another account's folder (geteuid stood in), a lock file that
    is a link, this process's own folder, and folders outside the swept one are left alone;
  - who sweeps: a process before its first own folder (in the temp folder it uses, TMPDIR); the local server at its
    start (server.make_app's on_startup, through sweep_letter_dirs); a missing folder is no error.
"""
import os
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)

from transapp.worker import letter_spec as L  # noqa: E402

passed = failed = 0
TMP = None
OLD = 2 * 3600   # seconds: older than SWEEP_AGE_S


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


# a child process with its own temp folder (TMPDIR): makes its own work folder (letter_spec.work_dir), prints its path,
# then waits ("wait") or ends normally ("end")
HOLDER = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from transapp.worker import letter_spec as L
print(L.work_dir(), flush=True)
if sys.argv[2] == "wait":
    time.sleep(120)
"""

# a child process that starts the local server's app (on_startup runs, the server does not listen) and stops it again
SERVER = r"""
import asyncio, sys
sys.path.insert(0, sys.argv[1])
from aiohttp import web
from tests.fake_llm import make_cfg
from transapp import server
async def main():
    runner = web.AppRunner(server.make_app(make_cfg(sys.argv[2], "http://127.0.0.1:9"), start_jobs=False))
    await runner.setup()
    await runner.cleanup()
asyncio.run(main())
print("started and stopped", flush=True)
"""


def env_for(tmpdir):
    e = dict(os.environ)
    e["TMPDIR"] = tmpdir
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    return e


def holder(tmpdir, how):
    """-> (the child process, its own folder's path)."""
    p = subprocess.Popen([sys.executable, "-c", HOLDER, ROOT, how], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env_for(tmpdir), cwd=ROOT, text=True)
    line = p.stdout.readline().strip()
    return p, line


def killed(p):
    p.send_signal(signal.SIGKILL)
    p.wait(20)
    p.stdout.close()
    p.stderr.close()


def fresh(name):
    d = os.path.join(TMP, name)
    os.makedirs(d)
    return d


def own_like(base, tail, old=False, subs=("cache", "data"), stamp=None):
    """A folder named as _own_dir names its folders, without a lock file (as one made before the lock)."""
    d = os.path.join(base, L._OWN_PREFIX + tail)
    os.makedirs(d, mode=0o700)
    for s in subs:
        os.makedirs(os.path.join(d, s), mode=0o700)
        with open(os.path.join(d, s, "x"), "w") as f:
            f.write("made-up")
    if old or stamp:
        t = stamp if stamp else time.time() - OLD
        for s in subs:
            os.utime(os.path.join(d, s), (t, t))
        os.utime(d, (t, t))
    return d


def test_killed_and_live():
    base = fresh("t_kill")
    p, d = holder(base, "wait")
    check("lock: the child made its own folder in its temp folder", os.path.dirname(d) == os.path.realpath(base)
          and L._OWN_NAME.match(os.path.basename(d)) is not None, d)
    check("lock: the folder holds the lock file (not its temporary name)",
          os.path.isfile(os.path.join(d, L._OWN_LOCK)) and not os.path.exists(os.path.join(d, L._OWN_LOCK + ".tmp")),
          sorted(os.listdir(d)) if os.path.isdir(d) else d)
    old = time.time() - OLD
    os.utime(d, (old, old))
    n = L.sweep_stale(base)
    check("live: a live process's folder is kept, also when old", n == 0 and os.path.isdir(d), n)
    killed(p)
    check("killed: the folder stays after a SIGKILL (atexit could not run)", os.path.isdir(d))
    n = L.sweep_stale(base)
    check("killed: sweep_stale removes it", n == 1 and not os.path.exists(d), (n, os.listdir(base)))
    check("killed: a second sweep finds nothing", L.sweep_stale(base) == 0)
    # a fresh folder of a killed process (no age needed: its lock is free)
    p, d = holder(base, "wait")
    killed(p)
    check("killed: removed at once, however new", L.sweep_stale(base) == 1 and not os.path.exists(d), os.listdir(base))
    # a normal end leaves nothing
    p, d = holder(base, "end")
    p.wait(20)
    p.stdout.close()
    p.stderr.close()
    check("end: a normal end removes its own folder (atexit)", d and not os.path.exists(d) and os.listdir(base) == [],
          os.listdir(base))


def test_by_age():
    base = fresh("t_age")
    young = own_like(base, "young001")
    old = own_like(base, "old00001", old=True)
    stale_but_used = own_like(base, "used0001", old=True)
    os.utime(os.path.join(stale_but_used, "data"), None)        # it drew something just now
    half = own_like(base, "half0001", old=True)                  # killed while taking its lock: only the temporary name
    with open(os.path.join(half, L._OWN_LOCK + ".tmp"), "w") as f:
        f.write("")
    t = time.time() - OLD
    os.utime(half, (t, t))
    n = L.sweep_stale(base)
    check("age: a folder without a lock unchanged for over an hour is removed", not os.path.exists(old))
    check("age: one killed while taking its lock goes by its age too", not os.path.exists(half))
    check("age: a new folder without a lock is kept (its process may be taking the lock)", os.path.isdir(young))
    check("age: an old folder whose data changed just now is kept", os.path.isdir(stale_but_used))
    check("age: the count", n == 2, n)
    check("age: max_age_s is the limit", L.sweep_stale(base, max_age_s=0) == 2 and os.listdir(base) == [],
          os.listdir(base))


def test_only_own():
    base = fresh("t_only")
    outside = fresh("t_only_outside")
    keep_file = os.path.join(outside, "keep.txt")
    with open(keep_file, "w") as f:
        f.write("made-up, must stay")
    t = time.time() - OLD
    os.utime(outside, (t, t))
    # a link named as an own folder, to a folder outside
    link = os.path.join(base, L._OWN_PREFIX + "link0001")
    os.symlink(outside, link)
    # a removed folder holding a link to the folder outside
    inner = own_like(base, "inner001", old=True)
    os.symlink(outside, os.path.join(inner, "data", "out"))
    os.symlink(keep_file, os.path.join(inner, "cache", "keep"))
    t2 = time.time() - OLD
    for x in (os.path.join(inner, "data"), os.path.join(inner, "cache"), inner):
        os.utime(x, (t2, t2))
    # a file of that name, other names
    afile = os.path.join(base, L._OWN_PREFIX + "file0001")
    with open(afile, "w") as f:
        f.write("made-up")
    others = [own_like(base, x, old=True) for x in ("toolong0001", "short", "UPPER001", "dash-001")]
    others.append(os.path.join(base, "other-prefix-abcdefgh"))
    os.makedirs(others[-1])
    os.utime(others[-1], (t, t))
    # a lock file that is a link
    lk = own_like(base, "lklink01", old=True)
    os.symlink(keep_file, os.path.join(lk, L._OWN_LOCK))
    os.utime(lk, (t, t))
    # a folder outside the swept one, named as an own folder, old
    far = own_like(outside, "farfar01", old=True)
    n = L.sweep_stale(base)
    check("only: the folder holding links is removed", not os.path.lexists(inner), n)
    check("only: what its links pointed to stays", os.path.isfile(keep_file) and os.path.isdir(outside))
    check("only: a link named as an own folder is neither followed nor removed",
          os.path.islink(link) and os.path.isfile(keep_file))
    check("only: a file named as an own folder stays", os.path.isfile(afile))
    check("only: other names stay", all(os.path.isdir(x) for x in others), [x for x in others if not os.path.isdir(x)])
    check("only: a folder whose lock file is a link stays", os.path.isdir(lk))
    check("only: a folder outside the swept folder stays", os.path.isdir(far))
    check("only: the count", n == 1, n)
    # another account's folder: geteuid stood in
    theirs = own_like(base, "theirs01", old=True)
    real = os.geteuid
    os.geteuid = lambda: real() + 1
    try:
        n = L.sweep_stale(base)
    finally:
        os.geteuid = real
    check("only: another account's folder stays", n == 0 and os.path.isdir(theirs), n)
    # this process's own folder stays, with or without a lock file
    saved = dict(L._WORK)
    try:
        L._WORK["own"] = theirs
        check("only: this process's own folder stays", L.sweep_stale(base) == 0 and os.path.isdir(theirs))
    finally:
        L._WORK.clear()
        L._WORK.update(saved)
    os.unlink(link)


def test_who_sweeps():
    base = fresh("t_who")
    p, dead = holder(base, "wait")
    killed(p)
    old = own_like(base, "oldwho01", old=True)
    # a process sweeps its temp folder before its first own folder
    p, mine = holder(base, "wait")
    check("who: a process's first own folder sweeps the killed one's", not os.path.exists(dead), os.listdir(base))
    check("who: and the old one without a lock", not os.path.exists(old), os.listdir(base))
    check("who: its own folder is there", os.path.isdir(mine))
    killed(p)
    # the local server at its start
    dead2 = mine
    old2 = own_like(base, "oldwho02", old=True)
    data = fresh("t_who_server")
    r = subprocess.run([sys.executable, "-c", SERVER, ROOT, data], capture_output=True, text=True, env=env_for(base),
                       cwd=ROOT, timeout=120)
    check("who: the server app started and stopped", r.returncode == 0 and "started and stopped" in r.stdout,
          (r.returncode, r.stderr[-600:]))
    check("who: the server's start swept the killed process's folder", not os.path.exists(dead2), os.listdir(base))
    check("who: and the old one without a lock", not os.path.exists(old2), os.listdir(base))
    check("who: the server made no folder of its own just by starting", os.listdir(base) == [], os.listdir(base))
    check("who: a missing folder is no error", L.sweep_stale(os.path.join(TMP, "missing")) == 0)


def main():
    global TMP
    sys.dont_write_bytecode = True
    if os.name != "posix":
        print("0/0 passed (POSIX only: elsewhere nothing is swept)")
        return 0
    TMP = os.path.realpath(tempfile.mkdtemp(prefix="ls37-sweep-"))
    try:
        for fn in (test_killed_and_live, test_by_age, test_only_own, test_who_sweeps):
            fn()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
    print("%d/%d passed" % (passed, passed + failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
