# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check after the answer (the app on your own PC): 💾 Apply, ↶ ↷, 🔍 and ➕ answer as soon as the page is
lettered, and the check of what may still stand there in the source language follows in the background.

Why: a one-page lettering takes a second or two; the check loads its models first, which takes far longer.

- The lettering worker, told so (TRANSAPP_LEFT_LATER), leaves a note in out/<page>_left.json when the page's answer must
  be found anew (leftover.put_off): "not checked", and the sum of the picture to look at. The note is the whole state: a page
  whose check was cut off (the app closed, crashed) is taken up again when its project is opened (Jobs.detail).
- One thread here, one check at a time: `python -m transapp.worker left <project> <page …>` looks at the noted pages of one
  project (its models load once) and says each answer on stdout. It writes nothing.
- This process stores an answer (`_store`), and only while nobody works on the project and the page's picture is still the
  one looked at (leftover.settle): an answer never lands on another picture.
- It gives way: work on a page ends its check (drop, Jobs._page_job), a run that starts and a stage that needs the
  graphics card end it at once and it goes on later (halt, Jobs._run_one / _gpu_stage / _load_wait). Nothing waits for it.
- It takes the lettering's turn on the card (Jobs._side_turn), CALM seconds after the last lettering.

Only the app's own server makes one (Jobs(later=True)); everywhere else the check runs before the answer."""
import contextlib
import json
import os
import subprocess
import threading
import time

from . import config, leftover

RUN_FREE = ("translating", "lettering")   # the states of a run beside which a check may work (its page stages are over)


class Gone(Exception):
    """The check was called off while it waited for its turn."""


class LeftLater:
    CALM = 3.0     # seconds after the last lettering before a check starts: several edits in a row start one
    POLL = 0.5     # … between looks while something else is at work
    LIMIT = 900.0  # a check that says nothing for so long hangs (its models load and one page is read in it): it is ended

    def __init__(self, jobs):
        self.jobs = jobs
        self.cv = threading.Condition()   # (never held while jobs.cv is taken)
        self.todo = []       # [(project, page)] waiting
        self.now = None      # (project, [its pages not answered yet]) of the check at work
        self.proc = None     # its process
        self.off = False     # it was called off
        self.at = 0.0        # not before this (time.monotonic)
        self.busy = 0        # stages that hold, or wait for, the graphics card (card())
        self.closed = False
        self.thread = None

    # ------------------------------------------------------------ asked by Jobs
    def add(self, jid, pages, calm=True):
        with self.cv:
            if self.closed:
                return
            if calm and pages:
                self.at = time.monotonic() + self.CALM
            new = [(jid, p) for p in pages if not self._has(jid, p)]
            if not new:
                return
            self.todo += new
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, daemon=True, name="left-later")
                self.thread.start()
            self.cv.notify_all()

    def scan(self, jid, pages=None):
        """The pages of the project (or these) whose note is there join the queue. Never raises."""
        try:
            self.add(jid, [p for p in (self.jobs.pages(jid) if pages is None else pages)
                           if leftover.waits_for(self.jobs.path(jid), p)])
        except (OSError, ValueError):   # (the project is gone)
            pass

    def drop(self, jid, pages=None):
        """Work on these pages (None = the whole project) begins: no check of them any more. The other pages of a check
        that is ended for it stay in the queue."""
        with self.cv:
            hit = lambda j, p: j == jid and (pages is None or p in pages)   # noqa: E731
            self.todo = [(j, p) for j, p in self.todo if not hit(j, p)]
            if self.now and any(hit(self.now[0], p) for p in self.now[1]):
                j, left = self.now
                self.now = (j, [p for p in left if not hit(j, p)])
                self._kill()

    def halt(self):
        """The check at work ends at once; its pages go on later."""
        with self.cv:
            if self.now:
                self._kill()

    @contextlib.contextmanager
    def card(self):
        """A stage that needs the graphics card: no check beside it."""
        with self.cv:
            self.busy += 1
        self.halt()
        try:
            yield
        finally:
            with self.cv:
                self.busy -= 1
                self.cv.notify_all()

    def close(self, timeout=5):
        with self.cv:
            self.closed, self.todo = True, []
            if self.now:
                self._kill()
            self.cv.notify_all()
            t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)

    # ------------------------------------------------------------ the thread
    def _has(self, jid, page):
        return (jid, page) in self.todo or (self.now is not None and not self.off and self.now[0] == jid and page in self.now[1])

    def _kill(self):   # (self.cv is held)
        self.off = True
        p = self.proc
        if p is not None and p.poll() is None:
            p.kill()   # (at once: it writes nothing, so there is nothing to put in order)

    def _may(self, jid):
        """May a check of this project start now?"""
        j = self.jobs
        with j.cv:
            cur = j.current
            if cur == jid or jid in j.page_work:
                return False
        if cur is None:
            return True
        try:
            return j.read(cur).get("state") in RUN_FREE
        except (OSError, ValueError):
            return False

    def _loop(self):
        while True:
            with self.cv:
                while not self.closed and (not self.todo or self.busy or time.monotonic() < self.at):
                    self.cv.wait(max(0.01, min(self.POLL, self.at - time.monotonic())) if self.todo and not self.busy else None)
                if self.closed:
                    return
                order = list(dict.fromkeys(j for j, _ in self.todo))
            jid = next((j for j in order if self._may(j)), None)
            with self.cv:
                pages = [p for j, p in self.todo if j == jid]
                if self.closed:
                    return
                if not pages or self.busy:
                    self.cv.wait(self.POLL)
                    continue
                self.todo = [(j, p) for j, p in self.todo if j != jid]
                self.now, self.off = (jid, pages), False
            try:
                self._check(jid)
            except Exception as e:   # noqa: BLE001 - the thread lives on; the pages stay "not checked"
                self.jobs.log(f"[transapp] leftover check: {type(e).__name__}: {e}")
                self._give_up(jid)
            finally:
                with self.cv:
                    rest, off = self.now[1], self.off
                    self.now, self.proc = None, None
                    if off and rest and not self.closed:   # called off: what was not dropped goes on later
                        self.todo = [(jid, p) for p in rest if (jid, p) not in self.todo] + self.todo
                        self.at = max(self.at, time.monotonic() + self.CALM)

    def _called_off(self):
        if self.off or self.closed:
            raise Gone()

    def _check(self, jid):
        """One worker process over the noted pages of a project; each answer is stored as it comes."""
        jobs, root = self.jobs, self.jobs.path(jid)
        with self.cv:   # (a page lettered by a run, or deleted, since it was noted has no note any more)
            self.now = (jid, [p for p in self.now[1] if leftover.waits_for(root, p)])
            pages = list(self.now[1])
        if not pages:
            return
        err = []
        try:
            with jobs._side_turn(self._called_off):
                with self.cv:
                    self._called_off()
                    p = self.proc = subprocess.Popen(jobs._worker_cmd(jid, "left", pages), stdout=subprocess.PIPE,
                                                     stderr=subprocess.PIPE, text=True, env=jobs._worker_env(),
                                                     cwd=config.REPO, start_new_session=True)
                th = threading.Thread(target=lambda: err.extend(p.stderr.readlines()[-6:]), daemon=True)
                th.start()
                limit = self._limit(p)
                try:
                    for line in p.stdout:
                        limit.cancel()
                        limit = self._limit(p)
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(ev, dict) and isinstance(ev.get("looked"), str):
                            self._store(jid, ev)
                finally:
                    if p.poll() is None and self.off:
                        p.kill()
                    p.wait()
                    limit.cancel()
                th.join(timeout=5)
        except Gone:
            return
        if not self.off:
            if p.returncode != 0:
                jobs.log(f"[transapp] worker left failed (code {p.returncode}):\n" + "".join(err)[-500:])
            self._give_up(jid)   # (none left after a check that went well)

    def _limit(self, p):
        """Ends the process after LIMIT seconds, unless cancelled: its pages then read as never checked (_give_up)."""
        t = threading.Timer(self.LIMIT, p.kill)
        t.daemon = True
        t.start()
        return t

    def _store(self, jid, ev):
        """One page's answer. Under jobs.cv, so no request and no run can begin on the project meanwhile."""
        jobs, page = self.jobs, ev["looked"]
        with jobs.cv:
            # (work on another page of the project ends soon; a run that just took the project calls this check off)
            while (jid in jobs.page_work or jobs.current == jid) and not self.off:
                jobs.cv.wait(self.POLL)
            if self.off or self.now is None or page not in self.now[1]:
                return
            root = jobs.path(jid)
            if not leftover.settle(root, page, ev.get("pic"), ev.get("left"), ev.get("of"), ev.get("under")) and leftover.waits_for(root, page):
                leftover.clear(root, page)   # (the noted picture is gone, as after a lettering that failed: no check is to come)
        if jobs.keeper:
            jobs.keeper.checked(jid, page)   # ↶ ↷ the step's saved page takes the answer in
        with self.cv:
            if not self.off:
                self.now = (jid, [p for p in self.now[1] if p != page])

    def _give_up(self, jid):
        """The pages a check did not answer (its process failed) read as never checked, until they are lettered again."""
        with self.cv:
            pages = [] if self.off else list(self.now[1])
        for p in pages:
            with contextlib.suppress(OSError, ValueError):
                if os.path.isdir(self.jobs.path(jid)):
                    leftover.clear(self.jobs.path(jid), p)
                    if self.jobs.keeper:
                        self.jobs.keeper.checked(jid, p)
        with self.cv:
            if not self.off:
                self.now = (jid, [])
