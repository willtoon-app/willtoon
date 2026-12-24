# SPDX-License-Identifier: AGPL-3.0-only
"""One project without the web server: the entry point for a cloud GPU function, a batch script or a test (CONTRACT §8).

The unit of state is the project folder `<data>/users/<user>/projects/<id>/` (CONTRACT §2): everything a project needs and
everything it produces is in it, so a caller that keeps projects in an object store copies the folder in, calls one of the
functions below and copies the changed files back (`files()` lists them). Nothing here knows about HTTP, accounts or a
particular cloud; the queue thread of the server is not started, the project runs in the calling thread.

    with Session(cfg, user="u1", on_event=progress) as s:
        jid = s.new(["/in/001.png", "/in/002.png"], {"src": "ja", "dst": "en"}, title="…", jid="job-17")
        job = s.run(jid)                      # -> job.json as a dict; job["state"] is "done", "failed" or "stopped"
        for rel in s.files(jid): upload(os.path.join(s.dir(jid), rel))

Command line (prints JSON lines: progress events, then {"job": …}; exit code 0 = done, 1 = failed / stopped, 2 = refused):

    python -m transapp.headless new  [--id ID] [--title T] [--options JSON] [--run] <page file …>
    python -m transapp.headless run  <id>
    python -m transapp.headless edit <id> <page> <units.json>      # 💾 Apply (CONTRACT §5 edit), then the run it needs
                                                                   # (the file: the units list or {"units", "panels"})
    python -m transapp.headless addbox <id> <page> <box.json>      # ➕ a text box the reader missed (the file:
                                                                   # {"box", "src"?, "tr"?, "kind"?}), then its run
    python -m transapp.headless redo <id> <page> translate|read
    python -m transapp.headless history <id> <page> [undo|redo] [--step ID]   # ↶ ↷ the page's history: read it, or
                                                                   # one step (--step: the step meant; another -> refused)
    python -m transapp.headless files <id> [--since SECONDS]
  common options: --config FILE  --user USER
"""
import argparse
import json
import os
import sys
import time

from . import config
from .gpu import Gate
from .history import HistoryError
from .jobs import _KEEP, STATES_ACTIVE, Jobs
from .llm import Llm
from .worker import fonts as lettering_fonts

SKIP_DIRS = ("dl_tmp",)   # download scratch: never part of a project's state
LAYER_DIRS = ("draw",)    # the pages' drawing layers: a run never writes them, so files() never lists them


class Session:
    """The app's parts for one user's data folder, without the queue thread and without HTTP. One project at a time per
    Session; several processes may work on different projects of the same data folder. Close it (or use `with`): the
    managed translator model is stopped."""

    def __init__(self, cfg=None, user="local", on_event=None, log=print, llm=None, gate=None):
        """`llm` / `gate` = the translator model runner and the GPU gate of an earlier Session of this process (a warm
        cloud container that serves one task after another, each for another user): the model stays loaded between the
        tasks, and close() leaves it running. Without them this Session makes its own and stops the model at close()."""
        self.cfg = cfg or config.load()
        if (self.cfg.get("paths") or {}).get("fonts"):
            lettering_fonts.set_dir(self.cfg["paths"]["fonts"])
        self.gate = gate or Gate(self.cfg)
        self.own_llm = llm is None
        self.llm = llm or Llm(self.cfg, self.gate, on_event)
        self.jobs = Jobs(self.cfg, self.llm, self.gate, on_event, user=user, start=False, log=log, recover=False)
        self.jobs.drawings = False   # a page's drawing layers are not part of a run: the detail carries no "draw"
        self.jobs.ask_lang = False   # 🈯 nobody is here to answer, but where the caller says so (ask_language)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self.own_llm:
            self.llm.close()

    def settle(self, jid, note="interrupted; continued", state="stopped"):
        """A project whose job.json still says it is being worked on although nothing runs it (its process was killed):
        marked "stopped" (or `state`), so that edit / redo / run take it again. -> True when it was changed. Only call this
        when no other process can be running the project."""
        job = self.jobs.read(jid)
        if job.get("state") in STATES_ACTIVE and self.jobs.current != jid:
            self.jobs._set(jid, state=state, progress=None, note=note)
            return True
        return False

    def hold_back(self, fn):
        """A hold on pages: `fn(jid, pages) -> the pages a
        run must neither translate nor letter yet`; a project with such a
        page rests "awaiting". None = no rule, as in every other use of this app (Jobs._held_back)."""
        self.jobs.hold_back = fn

    def ask_language(self, on=True):
        """🈯 May a run ask for the page language (Jobs.answer_lang)? The project then rests "awaiting" with job.json
        `other_lang` {found, src} until answer_language."""
        self.jobs.ask_lang = bool(on)

    def answer_language(self, jid, src):
        """🈯 The answer, `src` = the language found or the project's own; run(jid) goes on with it. -> job.json."""
        self.jobs.answer_lang(jid, src, queue=False)
        return self.jobs.read(jid)

    def dir(self, jid):
        """The project's folder."""
        return self.jobs.path(jid)

    def new(self, pages, options=None, title="", jid=None):
        """A new project from page files (pictures, .zip / .cbz, .rar / .cbr, .7z / .cb7, .epub, .pdf; used in name
        order) -> its id. Not run yet.
        `pages` = paths, or (file name, bytes) pairs. `options` = CONTRACT §2.1 (missing ones: the user's settings, then
        the languages' defaults). `jid` = an id given by the caller (must be new), else one is made from date and title."""
        uploads = []
        for p in pages:
            if isinstance(p, (tuple, list)):
                uploads.append((p[0], p[1]))
            else:
                with open(p, "rb") as f:
                    uploads.append((os.path.basename(p), f.read()))
        return self.jobs.create(title, [], uploads, options or {}, queue=False, jid=jid)

    def run(self, jid):
        """Every stage the project still needs (also after an interruption: finished pages are kept) -> job.json."""
        return self.jobs.run_now(jid)

    def edit(self, jid, page, units, panels=_KEEP, who="user", skip_same=False):
        """💾 Apply one page's hand edits (same `units` as the HTTP edit route; `panels` as its "panels": left out = kept,
        None = the detector's again, a list = the user's panel frames). The page is lettered again at once; lines marked
        `retranslate` are translated first. `who` = the page history's label of this step: "user" or "agent" (anything
        else is "user"). `skip_same`: an edit that changes nothing of a lettered page letters nothing (Jobs.edit).
        -> job.json."""
        r = self.jobs.edit(jid, page, units, panels, who=who, skip_same=skip_same)
        return self.jobs.run_now(jid) if r.get("queued") else self.jobs.read(jid)

    def edit_many(self, jid, pages, who="user", what="replace", names=None):
        """Changes over many pages at once and / or changes to the project's names list (Jobs.edit_many: the same
        `pages`, `names`, `what` and `who` as the HTTP route `…/edits`). Every changed page is lettered again inside
        this call, however many there are (no queue runs here); a model works only for the lines of an "edit" marked
        `retranslate`. A page whose marked lines the translator does not bring keeps its lines and its picture, and the
        others go on (Jobs.lines_let_go; job.json `lines_failed` names it until the next run); when no page's come, the
        project ends "failed". -> job.json, with one more key that is not in the file: "edits" = that route's answer
        ({pages, lines, skipped, lettering, names, glossary, queued?})."""
        r = self.jobs.edit_many(jid, pages, who=who, what=what, names=names, sync=True)
        if r.get("queued"):
            self.jobs.run_now(jid)
            job = self.jobs.lines_let_go(jid)
        else:
            job = self.jobs.read(jid)
        return {**job, "edits": r}

    def letter(self, jid, pages, who="agent"):
        """🤖 Lines lettered by the user's AI agent (Jobs.letter, the same `pages` as the HTTP route
        `…/letter`: [{"page", "lines": [{"id", "tr"?, "was"?, "lettering"?}]}]). Every changed page is lettered inside
        this call. SVG letterings only with config [agent] letter_svg = true (off when left out), else
        refused "not_available". Refused (letter_write.LetterRefused, a ValueError with .code "bad_arguments" /
        "not_available"; Busy) before anything is written. -> job.json, with one more key that is not in the file:
        "letter" = the route's answer ({pages, lines, skipped, clamped, lettering})."""
        r = self.jobs.letter(jid, pages, who=who, sync=True)
        return {**self.jobs.read(jid), "letter": r}

    def addbox(self, jid, page, box, src=None, tr=None, kind=None, who="user"):
        """➕ A text box the reader missed (Jobs.addbox, CONTRACT §5 `…/pages/{page}/addbox`, without its "dry" preview):
        `box` = [x0, y0, x1, y1] in page pixels; a blank `src` is read from the box's crop and a blank `tr` translated,
        here, in this call (the queue entry Jobs.addbox makes is run at once); then the page is erased again and
        lettered. `who` = the page history's label of its `addbox` step ("user" / "agent"). -> job.json.
        Refused as Jobs.addbox refuses (ValueError for the box / texts / a page not read yet, PageWaiting, PageRefused
        no_page, Busy), before anything is written."""
        r = self.jobs.addbox(jid, page, box, src, tr, kind, who=who)
        return self.jobs.run_now(jid) if r.get("queued") else self.jobs.read(jid)

    def redo(self, jid, page, what=None, step_id=None):
        """🈂 translate a page (or a list of pages) again (`what` = "translate") or 🔎 read it again ("read"), then its
        later stages, in one run.
        Without `what`: ↷ redo one step of the page's history (= history(jid, page, "redo", step_id))."""
        if what is None:
            return self.history(jid, page, "redo", step_id)
        self.jobs.redo(jid, page, what)
        return self.jobs.run_now(jid)

    def undo(self, jid, page, step_id=None):
        """↶ Undo one step of the page's history (= history(jid, page, "undo", step_id))."""
        return self.history(jid, page, "undo", step_id)

    def history(self, jid, page, step=None, step_id=None):
        """↶ ↷ The page's history: step None = read it; "undo" / "redo" = one step (a text step letters the page again
        here, on the CPU; erased again first when it must). `step_id` (optional): the id of the step the caller means;
        when the page's next one to undo / redo is another step: refused (no_undo / no_redo), nothing changed.
        -> {page, cursor, steps, can_undo, can_redo, locked}.
        Refused: transapp.history.HistoryError (code history_locked | no_undo | no_redo | no_page)."""
        if step is None:
            return self.jobs.history(jid, page)
        return self.jobs.history_step(jid, page, step, step_id)

    def set_hidden(self, jid, page, hidden, who="user"):
        """🙈 Hide one page (hidden=True) from the reader, the run and every export, or show it again (Jobs.set_hidden:
        the mark in job.json `hidden`, one "hide" / "show" step of the page's history; nothing is lettered). `who` =
        the step's label ("user" / "agent"). -> {page, hidden, hidden_pages, hist}. Refused: transapp.jobs.PageRefused
        (code no_page | busy)."""
        return self.jobs.set_hidden(jid, page, hidden, who=who)

    def delete_page(self, jid, page):
        """🗑 Delete one page for good (Jobs.delete_page: its picture and every file made from it, inside the project
        folder only; not undoable). -> {page, deleted, pages}. Refused: transapp.jobs.PageRefused (code no_page |
        last_page | outside | busy)."""
        return self.jobs.delete_page(jid, page)

    def set_who(self, jid, pages=None, every=None):
        """🤖 / ✍ Who translates pages (transapp/who.py set_who: `pages` = {page name: "app" | "agent" | "me"}, or
        `every` = one kind for every visible page). Pages that become this app's are translated here, at once; pages
        that become the agent's / the person's get their blank lines. -> job.json, with one more key that is not in the
        file: "who" = set_who's answer ({who_pages, queued, retranslate, marked, skipped}). Refused: ValueError (a page or
        kind, a page this app translated set to agent / me), Busy."""
        from . import who
        r = who.set_who(self.jobs, jid, pages, every)
        job = self.jobs.run_now(jid) if r.get("queued") else self.jobs.read(jid)
        return {**job, "who": r}

    def finish(self, jid):
        """"Finish the rest with this app's model" (who.finish): the 🤖 pages' empty lines are translated by this app
        here, at once; filled lines that wait only for the agent's lettering take this app's lettering. -> job.json +
        "who" = the answer ({…, accepted})."""
        from . import who
        r = who.finish(self.jobs, jid)
        job = self.jobs.run_now(jid) if r.get("queued") else self.jobs.read(jid)
        return {**job, "who": r}

    def style_note(self, jid, text):
        """The project's style note (options.style_note; "" clears it): sent with the names list to the person's AI
        agent and to this app's translator. -> the note kept."""
        from . import who
        return who.set_style_note(self.jobs, jid, text)

    def detail(self, jid):
        """job.json plus every page's lines (what the page shows; CONTRACT §5 project detail)."""
        return self.jobs.detail(jid)

    def files(self, jid, since=0.0):
        """Paths (relative to the project folder, "/" separators) of the project's files changed after `since` (a time in
        seconds; 0 = all), for copying back to a store."""
        root, out = self.dir(jid), []
        for base, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (base == root and d in LAYER_DIRS))
            for n in sorted(names):
                p = os.path.join(base, n)
                if n.endswith(".tmp") or os.path.getmtime(p) <= since:
                    continue
                if ".draw." in n and os.path.relpath(base, root).split(os.sep)[0] == "hist":
                    continue   # the history's copies of the drawing layers stay with them (LAYER_DIRS)
                out.append(os.path.relpath(p, root).replace(os.sep, "/"))
        return out


def summary(job):
    """The part of job.json a caller reports back."""
    return {k: job.get(k) for k in ("id", "title", "state", "error", "note", "options", "reader", "timings", "glossary")}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m transapp.headless", description="Run one project without the web server.")
    ap.add_argument("--config", default=None)
    ap.add_argument("--user", default="local")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("new")
    a.add_argument("--id", default=None)
    a.add_argument("--title", default="")
    a.add_argument("--options", default="{}")
    a.add_argument("--run", action="store_true")
    a.add_argument("pages", nargs="+")
    a = sub.add_parser("run")
    a.add_argument("id")
    a = sub.add_parser("edit")
    a.add_argument("id")
    a.add_argument("page")
    a.add_argument("units")
    a = sub.add_parser("addbox")
    a.add_argument("id")
    a.add_argument("page")
    a.add_argument("box")
    a = sub.add_parser("redo")
    a.add_argument("id")
    a.add_argument("page")
    a.add_argument("what", choices=("translate", "read"))
    a = sub.add_parser("history")
    a.add_argument("id")
    a.add_argument("page")
    a.add_argument("step", nargs="?", choices=("undo", "redo"))
    a.add_argument("--step", dest="step_id", default=None)
    a = sub.add_parser("files")
    a.add_argument("id")
    a.add_argument("--since", type=float, default=0.0)
    args = ap.parse_args(argv)

    def say(obj):
        print(json.dumps(obj, ensure_ascii=False), flush=True)

    def log(*a):
        print(*a, file=sys.stderr, flush=True)

    t0 = time.time()
    try:
        with Session(config.load(args.config), args.user, on_event=lambda ev, data: say({"event": ev, **(data or {})}), log=log) as s:
            if args.cmd == "files":
                say({"files": s.files(args.id, args.since)})
                return 0
            if args.cmd == "history":
                try:
                    say({"history": s.history(args.id, args.page, args.step, args.step_id)})
                except HistoryError as e:
                    say(e.answer())
                    return 2
                return 0
            if args.cmd == "new":
                jid = s.new(args.pages, json.loads(args.options), args.title, args.id)
                job = s.run(jid) if args.run else s.jobs.read(jid)
            elif args.cmd == "run":
                job = s.run(args.id)
            elif args.cmd == "edit":
                with open(args.units, encoding="utf-8") as f:
                    body = json.load(f)
                # the file: the units list, or the edit body {"units": […], "panels": …} (▭ panel frames)
                if isinstance(body, dict):
                    job = s.edit(args.id, args.page, body.get("units") or [], body["panels"] if "panels" in body else _KEEP)
                else:
                    job = s.edit(args.id, args.page, body)
            elif args.cmd == "addbox":
                with open(args.box, encoding="utf-8") as f:
                    body = json.load(f)
                if not isinstance(body, dict):
                    raise ValueError('the box file: {"box": [x0, y0, x1, y1], "src"?, "tr"?, "kind"?}')
                job = s.addbox(args.id, args.page, body.get("box"), body.get("src"), body.get("tr"), body.get("kind"))
            else:
                job = s.redo(args.id, args.page, args.what)
            say({"job": summary(job), "seconds": round(time.time() - t0, 1)})
            # (🤖 / ✍ "awaiting": the run ended well and the agent's / person's pages wait for their lines)
            return 0 if job.get("state") in ("done", "queued", "awaiting") else 1
    except (ValueError, FileNotFoundError) as e:
        say({"error": str(e)})
        return 2


if __name__ == "__main__":
    sys.exit(main())
