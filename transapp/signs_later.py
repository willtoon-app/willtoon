# SPDX-License-Identifier: AGPL-3.0-only
"""The second round (the app on your own PC): a run letters every page with this app's plain letters, and the lines written
on the artwork (signs, screens, sound effects: art_plan.py) are planned afterwards, page by page from the first one.

Why: the planning takes about half a minute a line, and nobody can read a page before its last line is planned.

- The run notes what is still to be planned (`note`): job.json `signs` = {"of": pages, "pages": {page: {line: mark}}}, the
  mark = a sum of the line as it was lettered (its words and its place). That note is the whole state: it outlives a Stop,
  a run that fails and a restart. A line that is another one by its turn (edited, moved, kept, lettered by an agent or by
  hand, drawn over) is left as it is; its mark stays in `signs` "past" {page: [mark]}, and when it is the noted one again
  (↶, its old words typed again) it is noted again (`back`).
- The project is finished meanwhile: it is read, edited, exported like any other. One thread here works on one line at a
  time and changes nothing of the project until a page's lines are all planned. Then the page is lettered once, beside the
  project (signs/page/), and its new files take the place of the old ones in one short step (`_hold`): a request on the
  project waits for that step (Jobs._page_job), it is never refused for it. A page that was changed while it was lettered
  is lettered again from what it is now.
- ↶ ↷ No step is made and none is lost: the new letters go into every kept state of the page that shows the same words in
  the same place without a lettering of their own (History.each_text).
- It gives way: a run (of any project) ends the work at once, a stage that needs the graphics card takes it at once; what
  was planned so far is kept (signs/<page>.json) and the rest goes on later.
- ⏹ Stop: the project reads "stopped" and rests; ▶ Continue goes on.

Only the app's own server makes one (Jobs(later=True)); everywhere else a page's lines are planned before it is lettered."""
import contextlib
import copy
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time

from . import art_plan, config, draw
from . import who as who_mod
from .gpu import SIDE_WHY
from .llm import Busy, CardFull

REST = ("done", who_mod.AWAITING)      # the states in which a project's second round works
OUT = (".png", "_fit.json", "_facts.json", "_left.json")   # what a lettering writes: out/<page>…
WAIT_MOST = 3 * 3600                   # a model that cannot be loaded for so long: the round ends with that reason
PAST = 200                             # marks of a page's lines left as they were, at most (the newest)


class Gone(Exception):
    """The work was called off."""


def _sum(*parts):
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8", "replace")).hexdigest()[:16]


def _mark(u, tr):
    """What a noted line hangs on: its place on the page, its source text, its translation."""
    return _sum(u.get("bbox"), u.get("blocks"), u.get("src"), tr)


def _file_mark(path):
    try:
        st = os.stat(path)
        return [st.st_mtime_ns, st.st_size]
    except OSError:
        return None


def _lend(at, to, page):
    """A file or folder of the project for the lettering beside it: a link; where the system makes none (Windows asks for a
    right most accounts do not have) a copy: every page's reading (the letter size hangs on all of them), of the pictures
    this page's."""
    try:
        os.symlink(at, to)
        return
    except OSError:
        pass
    if not os.path.isdir(at):
        shutil.copyfile(at, to)
        return
    os.makedirs(to)
    for f in os.listdir(at):
        if os.path.basename(at) == "layout" or os.path.splitext(f)[0] in (page, page + "_text", page + "_bubbles"):
            with contextlib.suppress(FileNotFoundError):   # (a page deleted this moment)
                shutil.copy2(os.path.join(at, f), os.path.join(to, f))


def _put(at, to, wait=10.0):
    """The new file in the old one's place. Windows refuses that while the old one is being read (the page loads it): a
    moment later it goes."""
    t0 = time.time()
    while True:
        try:
            return os.replace(at, to)
        except PermissionError:
            if time.time() - t0 > wait:
                raise
        time.sleep(0.05)


class _View:
    """Jobs as the planner asks it (art_plan.plan_line, art_plan.Child), without a word in the project's state: a request
    that waits for the graphics card waits here, and what ends the wait is this round being called off."""

    def __init__(self, later):
        self._later, self._jobs = later, later.jobs

    def __getattr__(self, name):
        return getattr(self._jobs, name)

    def _check(self, jid):
        self._later._called_off()

    def chat(self, jid, messages, max_tokens=2000, schema=None, name="comic_page", temperature=0.3):
        later, jobs, t0 = self._later, self._jobs, time.time()
        turn, full = jobs._chat_turn(), 0   # full: no new try before this moment (the card was full at the last load)
        while True:
            later._called_off()
            if time.time() < full:
                time.sleep(min(jobs.poll, 1.0))
                continue
            side = jobs._load_wait()
            why = side or ""
            if not side:
                if turn is not None and not turn.acquire(timeout=1.0):
                    continue
                try:
                    with later._asking():
                        out = jobs.llm.complete(messages, max_tokens=max_tokens, schema=schema, name=name, temperature=temperature)
                    later._waits("")
                    jobs._full.pop(jid, None)
                    return out
                except Busy as e:
                    if not e.wait:
                        raise RuntimeError(str(e)) from None
                    why = str(e)
                except CardFull:
                    later._called_off()
                    wait = jobs._full_again(jid)
                    if wait is None:
                        raise
                    full, why = time.time() + wait, SIDE_WHY
                except Exception:
                    later._called_off()
                    if not later._was_cut():   # (a stage took the card while it was asked: asked again)
                        raise
                finally:
                    if turn is not None:
                        turn.release()
            if time.time() - t0 > WAIT_MOST:
                raise RuntimeError(why or "the translator model did not answer")
            later._waits(why)
            if side:
                jobs.gate.side_wait(jobs.poll)
            else:
                time.sleep(jobs.poll)


def still(jobs, jid, job):
    """What a project file says of this round (projfile.py): {page: [line]}, the noted lines that are as they were. A line
    a person changed since is not one of them: its turn would leave it as it is."""
    s = job.get("signs")
    if not isinstance(s, dict) or not isinstance(s.get("pages"), dict):
        return {}
    later = jobs.signs or SignsLater(jobs)
    return {p: ids for p in s["pages"] for ids in [sorted(x[0] for x in later._lines(jid, p, job))] if ids}


class SignsLater:
    POLL = 0.5     # seconds between looks while something else is at work

    def __init__(self, jobs):
        self.jobs = jobs
        self.view = _View(self)
        self.cv = threading.Condition()   # (never held while jobs.cv is taken)
        self.todo = []        # projects, in the order they were finished
        self.now = None       # (project, page) at work
        self.off = False      # … called off
        self.child = None     # the planner's worker process (art_plan.Child)
        self.proc = None      # the lettering's
        self.asks = False     # a request to the translator model is under way
        self.cut = False      # … and was ended for a stage that needs the card
        self.wait = ""        # why it waits (as the translator's own waiting says it)
        self.closed = False
        self.thread = None

    # ------------------------------------------------------------ the note
    def note(self, jid, pages, only=None):
        """The run letters these pages now with plain letters: their lines to plan join the project's note (the place of
        art_plan.plan_pages in the run). A page asked for again is noted anew. `only` {page: [line]}: no other line (a
        project opened from its file: `still`, as it was saved)."""
        jobs = self.jobs
        job = jobs.read(jid)
        new = {}
        for p in pages:
            new[p] = {} if who_mod.kind_of(job, p) == "agent" else {
                str(uid): m for uid, m in self._now(jid, p, job).items() if only is None or uid in only[p]}
        with jobs.edit_lock:
            job = jobs.read(jid)
            left, past = self._parts(job)
            for p, lines in new.items():
                was = left.pop(p, None) or {}
                self._pass(past, p, [m for m in was.values() if m not in lines.values()])
                if lines:
                    left[p] = lines
            if not left and not past and "signs" not in job:
                return
            self._put_note(job, left, past)
            jobs._write(jid, job)

    @staticmethod
    def _parts(job):
        """The project's note -> ({page: {line: mark}} still to come, {page: [mark]} left as they were), both to be changed."""
        s = job.get("signs") if isinstance(job.get("signs"), dict) else {}
        return dict(s.get("pages") or {}), {p: list(m) for p, m in (s.get("past") or {}).items()}

    @staticmethod
    def _pass(past, page, marks):
        if marks:
            past[page] = ([m for m in past.get(page, []) if m not in marks] + list(marks))[-PAST:]

    @staticmethod
    def _put_note(job, left, past):
        s = job.get("signs") if isinstance(job.get("signs"), dict) else {}
        if left or past:
            job["signs"] = {"of": max(len(left), int(s.get("of") or 0) if s.get("pages") else 0), "pages": left,
                            **({"past": past} if past else {})}
        else:
            job.pop("signs", None)

    def back(self, jid, pages=None):
        """A request on these pages (None: any) is over: a line that was left as it was, because it was another one at its
        turn, and is the noted one again gets its letters after all. Never raises."""
        with contextlib.suppress(OSError, ValueError):
            jobs = self.jobs
            job, some = jobs.read(jid), False
            for p in [p for p in self._parts(job)[1] if pages is None or p in pages]:
                lines = {str(x[0]): x[3] for x in self._lines(jid, p, job, self._parts(job)[1].get(p) or [])}
                if not lines:
                    continue
                with jobs.edit_lock:
                    job = jobs.read(jid)
                    left, past = self._parts(job)
                    left[p] = {**(left.get(p) or {}), **lines}
                    past[p] = [m for m in past.get(p, []) if m not in lines.values()]
                    if not past[p]:
                        past.pop(p)
                    self._put_note(job, left, past)
                    jobs._write(jid, job)
                some = True
            if some:
                self.scan(jid)
                self._tell(jid)

    def _now(self, jid, page, job):
        """The page's lines a planner would take as the page is now -> {id: mark}."""
        from . import jobs as J
        lay = J._read(self.jobs.path(jid, "layout", page + ".json"))
        tr = J._read(self.jobs.path(jid, "trans", page + ".json"))
        if not lay or not isinstance(tr, dict):
            return {}
        by = {u.get("id"): u for u in lay.get("units") or []}
        return {uid: _mark(by[uid], trv) for uid, _text, trv in art_plan.wanted(lay, tr.get("units") or {}, job.get("options") or {})}

    @staticmethod
    def pages_left(job):
        """The noted pages of a project (not the hidden ones), or []."""
        s = job.get("signs")
        gone = set(job.get("hidden") or [])
        return [p for p in (s.get("pages") or {}) if p not in gone] if isinstance(s, dict) else []

    def public(self, jid, job):
        """The project's `signs` as the page gets it: {"left": pages, "of": pages, "pages": the names of those left,
        "wait"?: why it waits} or None."""
        left = self.pages_left(job)
        if not left:
            return None
        out = {"left": len(left), "of": max(len(left), int(job["signs"].get("of") or 0)), "pages": sorted(left)}
        now = self.now
        if self.wait and now and now[0] == jid:
            out["wait"] = self.wait
        return out

    def _drop_page(self, jid, page, done=None):
        """The page's turn is over. done: the lines that got their plan (None: all of them); the others are left as they are."""
        with self.jobs.edit_lock:
            job = self.jobs.read(jid)
            left, past = self._parts(job)
            if page not in left:
                return
            lines = left.pop(page)
            self._pass(past, page, [m for k, m in lines.items() if done is not None and k not in done])
            self._put_note(job, left, past)
            self.jobs._write(jid, job)

    # ------------------------------------------------------------ asked by Jobs
    def scan(self, jid):
        """The project joins the queue when it has noted pages and rests. Never raises."""
        try:
            job = self.jobs.read(jid)
        except (OSError, ValueError):
            return
        if job.get("state") not in REST or not self.pages_left(job):
            return
        with self.cv:
            if self.closed or jid in self.todo:
                return
            self.todo.append(jid)
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, daemon=True, name="signs-later")
                self.thread.start()
            self.cv.notify_all()

    def hold(self, jid):
        """The project is stopped before its second round begins: ▶ Continue goes on with it. Never raises."""
        with contextlib.suppress(OSError, ValueError):
            job = self.jobs.read(jid)
            if job.get("state") in REST and self.pages_left(job):
                self.jobs._set(jid, state="stopped", progress=None, note="stopped")

    def wake(self):
        """After a start of the app: every project that was in its second round goes on, the one finished first first."""
        for j in sorted(self.jobs.list(), key=lambda j: j.get("finished") or 0):
            if isinstance(j.get("signs"), dict):
                self.scan(j["id"])

    def works_on(self, jid):
        with self.cv:
            return jid in self.todo

    def halt(self, cut=False):
        """The work ends at once (a run begins); it goes on later. The reply under way is given up and nobody waits for
        it; `cut`: it is ended (else the model stays loaded for the run, whose first stage on the card ends it: make_way)."""
        with self.cv:
            if self.now is None:
                return
            self.off = True
            self._end_procs()
            asks = self.asks
        if asks and cut:
            self._cut_reply()

    def make_way(self):
        """A stage outside a run needs the graphics card: a reply under way is not waited for."""
        with self.cv:
            asks = self.asks
            self.cut = self.cut or asks
        if asks:
            self._cut_reply()

    def drop(self, jid, wait=30.0):
        """The project is stopped or deleted: no work on it any more. Waits at most `wait` seconds for what is under way: a
        reply of a model server that is not the app's own cannot be ended, and when it comes nothing of it is written
        (_called_off is asked before every step that writes)."""
        with self.cv:
            self.todo = [j for j in self.todo if j != jid]
            mine = self.now is not None and self.now[0] == jid
        if not mine:
            return
        self.halt(cut=True)
        with self.cv:
            self.cv.wait_for(lambda: self.now is None or self.now[0] != jid, wait)

    def close(self, timeout=5):
        with self.cv:
            self.closed, self.todo = True, []
            self.cv.notify_all()
            t = self.thread
        self.halt(cut=True)
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    # ------------------------------------------------------------ giving way
    def _end_procs(self):   # (self.cv is held)
        for p in (self.child.p if self.child is not None else None, self.proc):
            if p is not None and p.poll() is None:
                p.kill()   # (they write nothing in the project's own folders)

    def _cut_reply(self):
        """The request under way ends with the managed model's process (it is this round's alone: a person's own request
        beside it is waited for)."""
        llm = self.jobs.llm
        if getattr(llm, "mode", "") == "managed" and getattr(llm, "active", 0) <= 1:
            llm.stop(wait_reply=False)

    def _called_off(self):
        if self.off or self.closed:
            raise Gone()

    def _was_cut(self):
        with self.cv:
            was, self.cut = self.cut, False
        return was

    def _waits(self, why):
        if why == self.wait:
            return
        self.wait = why
        if self.now:
            self._tell(self.now[0])

    @contextlib.contextmanager
    def _asking(self):
        with self.cv:
            self.asks, self.cut = True, False
        try:
            yield
        finally:
            with self.cv:
                self.asks = False

    def _tell(self, jid):
        """The page looks at the project again."""
        with contextlib.suppress(OSError, ValueError):
            self.jobs._set(jid)

    # ------------------------------------------------------------ the thread
    def _may(self, jid):
        j = self.jobs
        with j.cv:
            return j.current is None and not j.queue and jid not in j.page_work

    def _loop(self):
        while True:
            with self.cv:
                while not self.closed and not self.todo:
                    self.cv.wait()
                if self.closed:
                    return
                order = list(self.todo)
            jid = next((j for j in order if self._may(j)), None)
            with self.cv:
                if jid is None or jid not in self.todo:
                    self.cv.wait(self.POLL)
                    continue
                self.now, self.off, self.wait = (jid, ""), False, ""
            over = False
            try:
                self._project(jid)
                over = True
            except Gone:
                pass   # (it stays in the queue unless it was dropped)
            except FileNotFoundError:
                over = not os.path.isfile(self.jobs.path(jid, "job.json"))   # (the project is gone)
                if not over:
                    self.jobs.log(f"[transapp] {jid}: a page's files changed under the signs' planning; it is tried again")
            except Exception as e:   # noqa: BLE001 - the thread lives on; ▶ Continue goes on with the round
                over = True
                self._failed(jid, e)
            finally:
                if self.child is not None:
                    self.child.close()
                with self.cv:
                    if over:
                        self.todo = [j for j in self.todo if j != jid]
                    self.now, self.child, self.proc, self.wait = None, None, None, ""
                    self.cv.notify_all()
            if over:
                self.scan(jid)   # (a run that ended meanwhile noted new pages)
            else:
                time.sleep(self.POLL)

    def _failed(self, jid, e):
        """The translator model gave an error that is not the line's: as in a run, the project says it and waits for
        ▶ Continue. Its pages are all there."""
        from . import jobs as J
        self.jobs.log(f"[transapp] {jid}: the signs' planning failed: {e}")
        with contextlib.suppress(OSError, ValueError):
            if self.jobs.read(jid).get("state") in REST:
                self.jobs._set(jid, state="failed", progress=None, error=J._plain_error(e))

    def _project(self, jid):
        jobs = self.jobs
        t0 = time.time()
        while True:
            self._called_off()
            job = jobs.read(jid)
            left = self.pages_left(job) if job.get("state") in REST else []
            page = next((p for p in jobs.pages(jid) if p in left), None)
            if page is None:
                break
            with self.cv:
                self.now = (jid, page)
            t0 = time.time()
            n, done = self._page(jid, page, job)
            self._drop_page(jid, page, done)
            t = dict(jobs.read(jid).get("timings") or {})
            t["signs"] = round(t.get("signs", 0) + time.time() - t0, 1)
            t["signs_n"] = t.get("signs_n", 0) + n
            jobs._set(jid, timings=t)
        if job.get("state") in REST and not self.pages_left(jobs.read(jid)):
            with contextlib.suppress(OSError):
                shutil.rmtree(jobs.path(jid, "signs"))
            jobs._set(jid, finished=time.time())

    # ------------------------------------------------------------ one page
    def _lines(self, jid, page, job, marks=None):
        """The noted lines that are still as noted (marks: those that are one of these), and not drawn over -> [(id, text,
        translation, mark)]."""
        from . import jobs as J
        noted = ((job.get("signs") or {}).get("pages") or {}).get(page) or {}
        lay = J._read(self.jobs.path(jid, "layout", page + ".json"))
        tr = J._read(self.jobs.path(jid, "trans", page + ".json"))
        if not lay or not isinstance(tr, dict) or not os.path.isfile(self.jobs.path(jid, "clean", page + ".png")):
            return []
        by = {u.get("id"): u for u in lay.get("units") or []}
        out = [(uid, text, trv, _mark(by[uid], trv))
               for uid, text, trv in art_plan.wanted(lay, tr.get("units") or {}, job.get("options") or {})]
        out = [x for x in out if (noted.get(str(x[0])) == x[3] if marks is None else x[3] in marks)]
        over = draw.covers(self.jobs.path(jid), page, {x[0]: by[x[0]]["bbox"] for x in out}) if out else set()
        return [x for x in out if x[0] not in over]

    def _page(self, jid, page, job):
        """The page's lines planned, then the page lettered with them. -> (how many lines were planned now, the ids of those
        that have their plan in the page)."""
        from . import jobs as J
        jobs = self.jobs
        _src, dst = J.pair(job.get("options"))
        captions = art_plan.captions_of(self.view, jid)
        kept = jobs.path(jid, "signs", page + ".json")
        plans, n, done = {}, 0, set()
        had = J._read(kept)
        had = had if isinstance(had, dict) else {}
        for uid, text, trv, mark in self._lines(jid, page, job):
            k = str(uid)
            if isinstance(had.get(k), dict) and had[k].get("mark") == mark:
                plans[k] = had[k]          # (planned before the work was called off)
                continue
            self._called_off()
            if self.child is None:
                child = art_plan.Child(self.view, jid)
                with self.cv:
                    self.child = child
            res = art_plan.plan_line(self.view, jid, self.child, page, uid, text, trv, dst, captions)
            self._called_off()             # (a worker that was ended for a run is no answer)
            if res["art"].get("why") == "worker":
                self.child.close()         # a worker that failed is not asked again: a fresh one for the next
                with self.cv:
                    self.child = None
            plans[k] = {"mark": mark, "t": int(time.time()), "art": res["art"], **({"spec": res["spec"]} if "spec" in res else {})}
            n += 1
            os.makedirs(os.path.dirname(kept), exist_ok=True)
            J._write(kept, plans)
            self._tell(jid)
        if plans:
            done = self._letter(jid, page, plans, dst)
        with contextlib.suppress(OSError):
            os.remove(kept)
        return n, done

    def _seen(self, jid, page):
        """The page as its lettering reads it: another one after that = lettered again from what is there."""
        p = self.jobs.path
        return _sum([_file_mark(p(jid, d, page + end)) for d, end in
                     (("layout", ".json"), ("trans", ".json"), ("clean", ".png"), ("masks", "_text.png"), ("masks", "_bubbles.png"),
                      ("out", ".png"), ("draw", ".json"))], self.jobs.read(jid).get("options"))

    def _letter(self, jid, page, plans, dst):
        """The page lettered with its plans, its new files in place of the old ones: the picture first, then the kept states, the
        page's lines last. They are what says that the work is done: cut off before them (a PC that goes out), the page has its
        turn again, from the plans that are kept, and comes out the same. -> the ids of the lines that got their plan."""
        from . import jobs as J
        jobs = self.jobs
        h = jobs.hist(jid)
        while True:
            self._called_off()
            with h.lock(page):
                seen = self._seen(jid, page)
                job = jobs.read(jid)
                lay = J._read(jobs.path(jid, "layout", page + ".json")) or {}
                tr = J._read(jobs.path(jid, "trans", page + ".json"))
            may = {str(x[0]) for x in self._lines(jid, page, job)}
            todo = {k: v for k, v in plans.items() if k in may}
            if not todo or not isinstance(tr, dict):
                return set()
            new = copy.deepcopy(tr)
            looks = art_plan.put(new["units"], lay, todo, dst)
            stage = self._stage(jid, page, new) if looks else None   # (no new letters: the picture stays as it is)
            with self._hold(jid), h.lock(page):
                if self._seen(jid, page) != seen:
                    continue
                if stage:
                    for end in OUT:
                        at = os.path.join(stage, "out", page + end)
                        if os.path.isfile(at):
                            _put(at, jobs.path(jid, "out", page + end))
                    jobs._page_faults(jid, page)
                opts = job.get("options") or {}
                got = {k: {"art": new["units"][k].get("art"), "was": tr["units"][k].get("look"), "look": new["units"][k].get("look")}
                       for k in todo}
                h.each_text(page, lambda snap: self._same_letters(snap, lay, got, opts))
                J._write(jobs.path(jid, "trans", page + ".json"), new)
            if stage:
                shutil.rmtree(stage, ignore_errors=True)
                if jobs.later:
                    jobs.later.scan(jid, [page])
            self._tell(jid)
            return set(todo)

    @staticmethod
    def _same_letters(snap, lay, got, opts):
        """A kept state of the page: its lines with the same words in the same place and no lettering of their own get the
        new letters; one the plan took off the page (made for other words) goes there too. -> was it changed."""
        its, tr = snap.get("layout"), snap.get("trans")
        if not isinstance(its, dict) or not isinstance(tr, dict) or not isinstance(tr.get("units"), dict):
            return False
        here, then = ({str(u.get("id")): u for u in x.get("units") or []} for x in (lay, its))
        n = 0
        for uid, _text, trv in art_plan.wanted(its, tr["units"], opts):
            k = str(uid)
            if k in got and got[k]["art"].get("for") == trv and _mark(then[k], trv) == _mark(here.get(k) or {}, trv):
                e, look = tr["units"][k], got[k]["look"]
                e["art"] = copy.deepcopy(got[k]["art"])
                if look is not None and look != got[k]["was"]:
                    e["look"] = copy.deepcopy(look)
                elif look is None and e.get("look") == got[k]["was"]:
                    e.pop("look", None)
                n += 1
        return n > 0

    def _stage(self, jid, page, tr):
        """The page lettered beside the project, in signs/page/: the project's own files, this page's new lines. -> the folder.
        Raises Gone when it was called off, RuntimeError when the letterer failed."""
        from . import jobs as J
        jobs = self.jobs
        root = os.path.abspath(jobs.path(jid))
        stage = os.path.join(root, "signs", "page")
        shutil.rmtree(stage, ignore_errors=True)
        os.makedirs(os.path.join(stage, "trans"))
        os.makedirs(os.path.join(stage, "out"))
        for name in ("src", "layout", "masks", "clean", "job.json"):
            _lend(os.path.join(root, name), os.path.join(stage, name), page)
        J._write(os.path.join(stage, "trans", page + ".json"), tr)
        for end in OUT:   # (the letterer looks at the last lettering's report and at the leftover answer it had)
            with contextlib.suppress(OSError):
                shutil.copyfile(os.path.join(root, "out", page + end), os.path.join(stage, "out", page + end))
        env = jobs._worker_env()
        if jobs.later:
            env["TRANSAPP_LEFT_LATER"] = "1"
        cmd = [stage if a == jobs.path(jid) else a for a in jobs._worker_cmd(jid, "typeset", [page])]
        with (jobs._side_turn(self._called_off) if not jobs.later else contextlib.nullcontext()):
            with self.cv:
                self._called_off()
                p = self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=env,
                                                 cwd=config.REPO, start_new_session=True)
            try:
                _out, err = p.communicate(timeout=900)
            except subprocess.TimeoutExpired:
                p.kill()
                _out, err = p.communicate()
        with self.cv:
            self.proc = None
        self._called_off()
        if p.returncode != 0:
            jobs.log(f"[transapp] worker typeset failed:\n{(err or '')[-500:]}")
            raise RuntimeError(f"page {page}: lettering stopped (code {p.returncode})")
        return stage

    @contextlib.contextmanager
    def _hold(self, jid):
        """The one short step in which the project's files change. Waits for a request that letters a page and for nothing
        else; requests that come meanwhile wait for its end (Jobs._page_job, Jobs._run_one)."""
        jobs = self.jobs
        with jobs.cv:
            while jid in jobs.page_work or jobs.current == jid:
                self._called_off()
                jobs.cv.wait(self.POLL)
            self._called_off()
            jobs.swap.add(jid)
        try:
            yield
        finally:
            with jobs.cv:
                jobs.swap.discard(jid)
                jobs.cv.notify_all()
