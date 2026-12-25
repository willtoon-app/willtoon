# SPDX-License-Identifier: AGPL-3.0-only
"""The strip cut (strips.cut_into) in a child process of its own, so a strip that needs a lot of memory or time can only end
that process, never the server that runs every project, the queue and the event stream.

The child (`main`): a hard memory limit on itself first (RLIMIT_AS, where the platform has it), then the cut: it reads the
pictures in <src> and writes the pieces into the new folder <work>; it changes nothing else, so a child that fails, is
killed or runs out of time leaves the project's pictures exactly as they were. Its answer is one JSON line on stdout:
{"ok": <strips.cut_into info>, "peak": {"rss_mb", "vm_mb"}} | {"refused": "<fixed sentence>"} | {"error": "memory"}.

The server side (`run`): starts the child (this interpreter, isolated mode, the app's environment without its secrets),
waits with a time limit, stops it when the project is stopped, removes <work> on any failure and turns the outcome into
one plain sentence. One cut at a time per server process (every user's projects share the machine's memory).
"""
import json
import os
import subprocess
import sys
import threading
import time

MEMORY_MB = 1536      # = config limits.strip_cut_mb: the child's address space. Measured at the caps (3,000 px wide,
#                       64 MP pictures): 972 MB at most (a 2,990 x 21,260 RGBA picture scaled among 3,000-px RGB ones;
#                       about 560 MB for three 3,000 x 21,333 slices, 180 MB for 56 800 x 6,000 ones) -> x 1.5, rounded up
SECONDS = 300         # = config limits.strip_cut_seconds
TOO_LARGE = "the strip was too large to cut into pages; split the project or send it as pages"
TOO_SLOW = "cutting the strip into pages took longer than {:g} seconds; split the project or send it as pages"
FAILED = "the strip could not be cut into pages; split the project or send it as pages"
# how the server starts the child: isolated mode (no PYTHONPATH, no user site, no folder of the caller on the path), the
# app's folder put on the path by hand
BOOT = "import sys; sys.path.insert(0, sys.argv[1]); from transapp.strip_cut import main; sys.exit(main(sys.argv[2:]))"
REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
_one = threading.Lock()


class Stopped(Exception):
    """The project was stopped (or the app shuts down) while its strip was being cut; the child is gone, nothing changed."""


# ---------------------------------------------------------------- the child
def _limit_memory(mb):
    """At most mb MB of address space for this process (where the platform has RLIMIT_AS) -> True when set."""
    try:
        import resource
    except ImportError:
        return False
    n = int(float(mb) * 1024 * 1024)
    try:
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard != resource.RLIM_INFINITY and hard < n:
            n = hard
        resource.setrlimit(resource.RLIMIT_AS, (n, n))
    except (ValueError, OSError):
        return False
    return True


def _peak():
    """This process's peak resident and virtual memory in MB (Linux /proc; elsewhere None)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            st = dict(line.split(":", 1) for line in f if ":" in line)
        return {"rss_mb": round(int(st["VmHWM"].split()[0]) / 1024), "vm_mb": round(int(st["VmPeak"].split()[0]) / 1024)}
    except (OSError, KeyError, ValueError):
        return None


def _say(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main(argv):
    """<src> <work> <params JSON: max_pages, mp, max_width, memory_mb, first> -> exit code (0 cut, 2 refused, 3 out of memory)."""
    src, work, params = argv[0], argv[1], json.loads(argv[2])
    if params.get("memory_mb"):
        _limit_memory(params["memory_mb"])
    try:
        from transapp import strips
        try:
            info = strips.cut_into(src, work, int(params["max_pages"]), float(params["mp"]),
                                   int(params.get("max_width") or 0), first=int(params.get("first") or 0))
        except strips.Refused as e:   # a fixed sentence: too many pieces or pixels, too wide
            _say({"refused": str(e)})
            return 2
    except MemoryError:
        _say({"error": "memory"})
        return 3
    _say({"ok": info, "peak": _peak()})
    return 0


# ---------------------------------------------------------------- the server side
def command(src, work, params):
    return [sys.executable, "-I", "-c", BOOT, REPO, src, work, json.dumps(params)]


def _answer(out):
    """The child's JSON answer: its last line that is a JSON object ({} for none)."""
    for line in reversed((out or "").splitlines()):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            return obj
    return {}


def _remove(work):
    import shutil
    shutil.rmtree(work, ignore_errors=True)


def run(src, work, params, seconds=SECONDS, stop=lambda: False, started=None, log=print, env=None):
    """Cut the strip in <src> into <work> in a child process -> the child's answer {"ok": info, "peak": …}.
    params = {max_pages, mp, max_width, memory_mb, first?: strips.cut_into}; stop() = the project was stopped (checked every half second, also
    while waiting for another cut); started(proc) = the child has started (the caller may terminate it).
    On anything but a finished cut <work> is removed and nothing else is changed; raises Stopped, or ValueError with one
    plain sentence (a fixed refusal of the cut, or TOO_LARGE / TOO_SLOW / FAILED; the child's own output goes to the log).
    An interrupt (SIGINT, in the main thread) gives the turn back too, if this call had it (as pageimport._child)."""
    mine = []   # [True] once the turn is this call's
    try:
        while True:
            # taken and noted in one step of the interpreter (pageimport._child tells why): no interrupt comes between
            mine.extend(filter(None, map(_one.acquire, (True,), (0.5,))))
            if mine:
                break
            if stop():
                raise Stopped()
        if stop():
            raise Stopped()
        from . import config
        p = subprocess.Popen(command(src, work, params), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, cwd=REPO, start_new_session=True,
                             env=env if env is not None else config.child_env(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
                                                                              MKL_NUM_THREADS="1"))
        ok = False
        try:
            if started:
                started(p)
            deadline = time.monotonic() + float(seconds)
            late = stopped = False
            while True:
                try:
                    out, err = p.communicate(timeout=max(0.01, min(0.5, deadline - time.monotonic())))
                    break
                except subprocess.TimeoutExpired:
                    stopped = stop()
                    late = not stopped and time.monotonic() >= deadline
                    if stopped or late:
                        p.kill()
                        out, err = p.communicate()
                        break
            if stopped or stop():
                raise Stopped()
            if late:
                log(f"[transapp] the strip cut ran out of time ({float(seconds):g} s)")
                raise ValueError(TOO_SLOW.format(float(seconds)))
            ans = _answer(out)
            if p.returncode == 0 and isinstance(ans.get("ok"), dict):
                ok = True
                return ans
            if p.returncode == 2 and isinstance(ans.get("refused"), str):
                raise ValueError(ans["refused"])
            log(f"[transapp] the strip cut stopped (code {p.returncode}):\n{(err or '')[-1500:]}")
            if ans.get("error") == "memory" or p.returncode < 0:   # out of memory, or killed (the system's OOM killer)
                raise ValueError(TOO_LARGE)
            raise ValueError(FAILED)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            if not ok:
                _remove(work)
    finally:
        if mine:
            _one.release()
