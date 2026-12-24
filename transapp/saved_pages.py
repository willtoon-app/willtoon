# SPDX-License-Identifier: AGPL-3.0-only
"""↶ ↷ The saved pages of this app's own server (CONTRACT §2.9): each step that letters a page keeps the page as it was
before and as it left it (History.rec_keep / rec_seal, the store of the page history), so that a project file holds every
step's finished page, and an undo here gives exactly that page back. The hosted job does the same round each change
(deploy/pipeline.py _saved); there a change ends with its request, here it may wait for the queue, and the check of what
is left on the page (left_later.py) writes its answer after the request's. So a kept page is sealed:

- at the end of the change, when nothing is owed to the page (a 💾 Apply, ➕, 🤖 lettering, a find and replace);
- at the end of the project's run, when the change waits for it (lines translated again, 🈂, 🔎);
- once more when the check that followed has written its answer (the same step's record, with that answer in it).

What waits is kept in memory only: a stop of the app in between leaves that one step without a saved page (its undo
letters the page again, as every undo did before). Nothing here may fail a change: the change is done, the log says it.
Switched on with the project file (projfile.on); without a Keeper nothing is kept, read or changed.
"""
import contextlib
import functools
import threading

from . import leftover

# the bytes of saved pages a page and a project keep here, on the person's own disk, and a project file brings at most (the
# online service keeps more: history.REC_BYTES; web/projfile_cloud.js CAPS takes the steps nearest to now)
CAPS = (128 * 1024 * 1024, 1024 * 1024 * 1024)


class Keeper:
    def __init__(self, jobs):
        self.jobs = jobs
        self.held = {}      # (project, page) -> (keep, the added box's line id or None)
        self.mu = threading.Lock()
        jobs.box_undo, jobs.keeper, jobs.box_caps = True, self, CAPS

    def _pages(self, jid, pages):
        return [p for p in dict.fromkeys(pages or []) if isinstance(p, str)]

    @contextlib.contextmanager
    def around(self, jid, pages):
        """Round one change of these pages. The caller puts the change's answer into the yielded dict ("out"); an added
        box's line id is read from it ("unit")."""
        done, ended = {}, False
        keeps = self.jobs.rec_keep(jid, self._pages(jid, pages))
        try:
            yield done
            ended = True
        finally:
            if keeps:
                out = done.get("out")
                unit = out.get("unit") if isinstance(out, dict) and isinstance(out.get("unit"), int) else None
                self._end(jid, {p: (k, unit) for p, k in keeps.items()}, forget=not ended)

    def _end(self, jid, keeps, forget=False):
        """Seal what is ready; hold what still waits for the run or for the check that follows."""
        for page, (keep, unit) in keeps.items():
            try:
                if forget:
                    self.jobs.rec_seal(jid, {page: keep}, forget=True)
                    continue
                job = self.jobs.read(jid)
                owed = self.jobs._pending(jid, page, job) or any(
                    isinstance(r, dict) and r.get("page") == page for r in job.get("redo") or [])
                if not owed:
                    self.jobs.rec_seal(jid, {page: keep}, unit=unit)
                if owed or leftover.waits_for(self.jobs.path(jid), page):
                    with self.mu:
                        self.held[(jid, page)] = (keep, unit)
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.jobs.log(f"[transapp] page {page}: the step's saved page was not kept: {e}")

    def _take(self, jid, page=None):
        with self.mu:
            keys = [k for k in self.held if k[0] == jid and page in (None, k[1])]
            return {k[1]: self.held.pop(k) for k in keys}

    def ended(self, jid):
        """The project's run has ended well."""
        self._end(jid, self._take(jid))

    def checked(self, jid, page):
        """The check of what is left on the page has written its answer."""
        self._end(jid, self._take(jid, page))


def kept(pages_of):
    """A method of Jobs that changes pages (its first argument the project's id) keeps their saved pages when the app has
    a Keeper. pages_of(the method's other arguments) -> the pages it names."""
    def deco(fn):
        @functools.wraps(fn)
        def run(self, jid, *a, **k):
            if self.keeper is None:
                return fn(self, jid, *a, **k)
            try:
                pages = pages_of(*a, **k)
            except (TypeError, KeyError, AttributeError):   # (what the change itself refuses with its own words)
                pages = []
            with self.keeper.around(jid, pages) as done:
                done["out"] = out = fn(self, jid, *a, **k)
            return out
        return run
    return deco


def named(pages, *_a, **_k):
    """The pages of a change over many: [{"page": …}, …]."""
    return [p["page"] for p in pages or [] if isinstance(p, dict) and isinstance(p.get("page"), str)]
