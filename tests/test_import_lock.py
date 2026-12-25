# SPDX-License-Identifier: AGPL-3.0-only
"""The decode's turn (transapp/pageimport.py `_child`: one decode at a time in a process) and the strip cut's
(transapp/strip_cut.py `run`: one cut at a time) when the caller is interrupted: right after the turn was taken, inside the
clean-up of the child's folder, and while it waits for a turn that another caller has. The interrupt arrives, the turn is free
again (or still the other caller's), and the next decode or cut runs. No moment is hit by chance: a trace function throws the
interrupt at the first step that finds the turn taken, the clean-up and the wait throw it themselves. Made-up pages.
Usage: <python> tests/test_import_lock.py"""
import os
import sys
import threading

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, page_png, tmp_root  # noqa: E402
from transapp import pageimport, picture_gate, strip_cut  # noqa: E402

check = Check()
root = tmp_root("importlock_")
page = os.path.join(root, "page.png")
with open(page, "wb") as f:
    f.write(page_png(120, 160))
strip = os.path.join(root, "strip")
os.makedirs(strip)
for n in (1, 2):
    with open(os.path.join(strip, f"{n:03d}.png"), "wb") as f:
        f.write(page_png(120, 480))


def picture(stop=lambda: False):
    """One decode as the translation asks for it (the page as a small JPEG) -> what became of it."""
    try:
        got = pageimport.page_pictures(page, {"jpeg": {"side": 64, "quality": 80}}, os.path.join(root, "work"), 64,
                                       log=lambda *a: None, stop=stop, wait=2.0)
        return "picture" if len(got) == 1 and got[0].startswith(b"\xff\xd8\xff") else "nothing"
    except KeyboardInterrupt:
        return "interrupted"
    except picture_gate.Busy:
        return "busy"


def cut(stop=lambda: False):
    """One strip cut as a project asks for it -> what became of it (its folder is there only after a finished cut)."""
    work = os.path.join(root, "src_cut")
    pageimport.shutil.rmtree(work, ignore_errors=True)
    try:
        got = strip_cut.run(strip, work, {"max_pages": 20, "mp": 64}, seconds=60, stop=stop, log=lambda *a: None)
        return "cut" if isinstance(got.get("ok"), dict) and os.listdir(work) else "nothing"
    except KeyboardInterrupt:
        return "interrupted"


def after_the_taking(mod, code, act):
    turn, at = mod._one, []

    def step(frame, event, arg):
        if event in ("opcode", "line") and not at and turn.locked():
            at.append(f"{event}, line {frame.f_lineno}")
            raise KeyboardInterrupt
        return step

    def call(frame, event, arg):
        if frame.f_code is not code:
            return None
        frame.f_trace_opcodes = True
        return step

    sys._getframe().f_trace_opcodes = True   # (Python 3.12 tells single steps only if a frame asked before settrace)
    sys.settrace(call)
    try:
        return act(), at
    finally:
        sys.settrace(None)


def inside_the_clean_up(mod, code, act):
    real, at = pageimport.shutil.rmtree, []   # (one shutil: strip_cut's _remove calls the same rmtree)

    def rmtree(path, *a, **kw):
        if at or not mod._one.locked():
            return real(path, *a, **kw)
        at.append(os.path.basename(path)[:7])
        raise KeyboardInterrupt

    pageimport.shutil.rmtree = rmtree
    try:
        return act(), at
    finally:
        pageimport.shutil.rmtree = real


def interrupt():
    raise KeyboardInterrupt


def next_one(act, turn):
    """What the next caller gets; it is not left waiting for a turn that stays taken."""
    if turn.locked():
        return "waits for ever"
    return act()


def cut_failing(stop=lambda: False):
    """A cut that ends without a result: only then does it clean its folder up."""
    real = strip_cut.command
    strip_cut.command = lambda *a: [sys.executable, "-I", "-c", "raise SystemExit(5)"]
    try:
        return cut(stop)
    finally:
        strip_cut.command = real


for name, mod, code, act, messy, good in (
        ("decode", pageimport, pageimport._child.__code__, picture, picture, "picture"),
        ("strip cut", strip_cut, strip_cut.run.__code__, cut, cut_failing, "cut")):
    got = act()
    check(got == good, f"a {name} with nothing in its way brings its result ({got})")
    for what, hit, run in (("right after the turn was taken", after_the_taking, act), ("inside the clean-up", inside_the_clean_up, messy)):
        mod._one = threading.Lock()   # (each part its own: a turn left taken in one is not the next one's fault)
        got, at = hit(mod, code, run)
        check(got == "interrupted" and len(at) == 1, f"{name}: an interrupt {what} arrives ({got}; {at})")
        check(not mod._one.locked(), "... the turn is free again")
        got = next_one(act, mod._one)
        check(got == good, f"... and the next {name} of this process runs ({got})")

    mod._one = threading.Lock()
    mod._one.acquire()   # another caller's
    got = act(stop=interrupt)   # (stop() is asked while it waits)
    kept = mod._one.locked()
    if kept:
        mod._one.release()
    check(got == "interrupted" and kept, f"{name}: an interrupt while it waits arrives, and the other caller keeps the turn ({got}, {kept})")
    got = next_one(act, mod._one)
    check(got == good, f"... and once that one is through, the next {name} runs ({got})")
check.done()
