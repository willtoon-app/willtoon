# SPDX-License-Identifier: AGPL-3.0-only
"""python -m transapp.worker <detect|finder|inpaint|box|typeset|left> <project dir> [page ...]   (docs/CONTRACT.md §4)

  detect   layout + OCR -> layout/<page>.json, masks/<page>_text.png, masks/<page>_bubbles.png   (GPU when present)
  finder   the text finder (a vision model) on the read pages -> layout/<page>.json, masks/<page>_text.png,
           finder/<page>.json                                                             (GPU; config TRANSAPP_FINDER)
  finder_ahead  the finder's fast pass alone on the named pages, beside detect -> finder/<page>.ahead.json, which
           the finder stage takes instead of asking (GPU; [finder] ahead_readers; worker/finder.py `ahead`)
  inpaint  erase the source lettering -> clean/<page>.png                                       (GPU when present)
           (page "-": the page names come on stdin, one a line, each erased as it comes; inpaint.serve)
  box      an added text box's letters and the page's part without them: one request on stdin, one answer on stdout,
           nothing is written (GPU when it has room; worker/boxes.py, jobs.addbox)
  typeset  letter the translation -> out/<page>.png, out/<page>_fit.json                         (CPU)
           (page "-": the page names come on stdin, one a line, each lettered as it comes; typeset.serve)
  left     the leftover check of pages lettered before, after the app's answer: one line a page, writes nothing
           (typeset.look_later, driven by transapp/left_later.py)                       (GPU when present)
  artplan  the artwork-lettering planner's pictures and checks: requests on stdin, answers on stdout (CPU;
           worker/art_plan.py, driven by transapp/art_plan.py)

stdout = JSON lines: {"stage": ...}, {"done": cmd, "pages": n}, {"seconds": s}, {"error": "..."} (exit 1). Bad usage: exit 2.
Environment: TRANSAPP_MODELS (models folder, default <repo>/models), TRANSAPP_FONTS (optional)."""
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
os.environ.setdefault("TQDM_DISABLE", "1")

COMMANDS = ("detect", "finder", "finder_ahead", "inpaint", "box", "typeset", "left", "artplan")


def run(cmd, job, names):
    if cmd == "artplan":
        from .art_plan import serve
        serve(job)
        return
    if cmd == "box":
        from .boxes import serve
        serve(job, names)
        return
    if cmd == "detect":
        from .detect import detect as fn
    elif cmd == "finder":
        from .finder import finder as fn
    elif cmd == "finder_ahead":   # the finder's fast pass alone, beside the reading (finder.ahead)
        from .finder import ahead as fn
    elif cmd == "inpaint" and names == ["-"]:   # inpaint <project> -: page names on stdin, each erased as it comes
        from .inpaint import serve                # (inpaint.serve)
        serve(job)
        return
    elif cmd == "inpaint":
        from .inpaint import inpaint as fn
    elif cmd == "left":
        from .typeset import look_later as fn
    elif names == ["-"]:   # typeset <project> -: page names on stdin, each lettered as it comes (typeset.serve)
        from .typeset import serve
        serve(job)
        return
    else:
        from .typeset import typeset as fn
    fn(job, names)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2 or argv[0] not in COMMANDS:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, job, names = argv[0], os.path.abspath(argv[1]), argv[2:]
    # The app stops a project (Stop, a time limit) with SIGTERM. Python's default action ends the process without running
    # `finally` / `with` exits, so a running finder server (its own session, so it outlives the worker) and its private temp
    # log would stay behind. As SystemExit the stack unwinds: Server.stop() ends llama-server and deletes the log.
    # SIGKILL cannot be caught: finder.sweep_logs() removes such a log at a later start.
    import signal
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        except (ValueError, OSError):   # not the main thread (a test calling main()): leave the default
            pass
    from .common import emit
    if not os.path.isdir(job):
        emit(error=f"no project folder: {job}")
        return 1
    t0 = time.time()
    try:
        run(cmd, job, names)
        emit(seconds=round(time.time() - t0, 1))
    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit(error=f"{type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
