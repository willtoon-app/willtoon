# SPDX-License-Identifier: AGPL-3.0-only
"""How much of a project's work is done (the app on your own PC): one percentage over the whole of it, the signs' second
round (signs_later.py) included, and whether every page can be read already.

- The number is time: seconds worked ÷ (seconds worked + seconds still to come). What is still to come is counted from the
  project's own files (a page without its reading, its erased picture, its lines, its letters; a sign not planned yet),
  each piece at the seconds such a piece takes. Pages not read yet are taken to hold as many lines and signs as the pages
  read so far. The text finder writes its files for all the pages at its end: its pages are counted by the one it names.
- How long a piece takes is measured here: in this project while it runs, and kept for the next ones (pace.json beside the
  settings). PACE is only what a PC starts from. A PC that is slower than usual in what is done already (another program
  is at work beside it) is taken to be so in what is still to come.
- It never goes back: when more is found to do than was thought, it waits until the work has caught up. A piece that takes
  longer than such pieces do counts as nearly done and no more, however long it takes. 100 means that nothing is left; as
  long as anything is, it is 99 at most.
- One count = from the start of the work to its end. It outlives ⏹ Stop, a run that failed and the app being closed
  (job.json `work`: {"s": seconds worked, "usual": the seconds this PC takes for it otherwise, "pct", "n": pages}); work
  asked for after the end is a new count, over that work alone.

Only the app's own server makes one (Jobs(later=True)). Its stages follow one another, so the first kind of work in ORDER
that is left is the one at work."""
import json
import math
import os
import threading
import time

from . import art_plan, config, translate
from . import who as who_mod

ORDER = ("read", "find", "copy", "erase", "translate", "letter", "sign", "again")
# {kind: (seconds until the first piece of a stage is begun: its model is loaded, seconds a piece)}. A piece = a page; of
# "translate" a line (and one more a page), of "sign" a sign. "again" = a page lettered with its signs' new letters.
# From runs of 1 to 9 pages on one PC with a 12 GB card
PACE = {"read": (12.0, 3.0), "find": (30.0, 50.0), "copy": (30.0, 25.0), "erase": (8.0, 1.5), "translate": (17.0, 2.25),
        "letter": (1.0, 2.0), "sign": (10.0, 30.0), "again": (0.0, 4.0)}
# how many pieces of a project it takes until its own seconds weigh as much as the ones known before
TRUST = {"translate": 15.0, "sign": 4.0}
TRUST_PAGES = 3.0
TRUST_SPEED = 15.0         # … and how many seconds of it until its own speed does
PAGE = (8.0, 1.5)          # lines and signs of a page before any is read
LONGEST = 10.0             # a piece counts at most this many times its usual seconds (a PC that slept in between)
NEARLY = 0.95              # … and before it is over at most this share of them
CAPTION = 0.1              # of a sign's seconds: a caption on the page's paper, lettered without an answer (art_plan.Captions)
WORKING = ("reading", "erasing", "translating", "lettering")
ACTIVE = ("queued", "waiting", "downloading") + WORKING

_now = time.monotonic      # (the tests turn it)


def _num(v, low=0.0, high=36000.0):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and low <= v <= high
    return float(v) if ok else None


class _Run:
    """One count, as this process knows it."""

    def __init__(self, saved):
        self.s = _num(saved.get("s"), high=1e8) or 0.0
        self.pct = min(99.0, _num(saved.get("pct")) or 0.0)
        self.n = int(_num(saved.get("n")) or 0)
        self.cur, self.had = None, 0.0       # the kind at work and how much of it was left when it was looked at last
        self.to_come, self.most = 0.0, 0.0   # seconds still to come then, and what its piece counts at most before it is over
        self.readable = False
        self.acc = 0.0                       # seconds worked on its piece
        self.last, self.on = _now(), False
        self.begun = set()                   # kinds whose model is loaded: their first piece is over
        self.took, self.first = {}, {}       # {kind: [seconds, pieces]} without the first piece, {kind: (seconds, pieces)}
        self.thought = _num(saved.get("usual"), high=1e8) or 0.0
        self.real = self.s if self.thought else 0.0   # what the pieces that are over took, and what this PC takes for them otherwise
        self.lines = self.signs = None       # of a page, as found in this project
        self.facts = {}                      # page -> (what its files looked like, what they say)


class _Left:
    """What is still to do: `units` {kind: pieces}, `cur` the kind at work, `next` the size of its next piece."""

    def __init__(self):
        self.units, self.cur, self.next, self.n, self.readable = {}, None, 1.0, 0, False


class WorkLeft:
    def __init__(self, jobs):
        self.jobs = jobs
        self.path = os.path.join(jobs.user_dir, "pace.json")
        self.mu = threading.Lock()           # (taken under jobs.edit_lock, never the other way round)
        self.runs = {}                       # project -> _Run
        self.pace, self.page = self._load()

    # ------------------------------------------------------------ this PC's own seconds
    def _load(self):
        from . import jobs as J
        raw = J._read(self.path) or {}
        kinds = raw.get("pace") if isinstance(raw.get("pace"), dict) else {}
        pace = {}
        for k, std in PACE.items():
            v = kinds.get(k)
            v = v if isinstance(v, list) and len(v) == 2 else (None, None)
            start, each = _num(v[0]), _num(v[1], low=0.01)
            pace[k] = (std[0] if start is None else start, std[1] if each is None else each)
        page = raw.get("page") if isinstance(raw.get("page"), list) and len(raw["page"]) == 2 else (None, None)
        got = [_num(x, high=1000.0) for x in page]
        return pace, tuple(std if x is None else x for x, std in zip(got, PAGE))

    def _learn(self, run):
        """A count is over: what its pieces took is what the next project starts from."""
        pace = {}
        for k in ORDER:
            start, each = self.pace[k][0], self._each(run, k, 1.0)
            if k in run.first:
                s, n = run.first[k]
                start = (start + max(0.0, s - n * each)) / 2
            pace[k] = (round(start, 2), max(0.01, round(each, 3)))
        page = tuple(round((old + new) / 2, 2) if new is not None else old for old, new in zip(self.page, (run.lines, run.signs)))
        if (pace, page) == (self.pace, self.page):
            return
        self.pace, self.page = pace, page
        from . import jobs as J
        try:
            J._write(self.path, {"pace": {k: list(v) for k, v in pace.items()}, "page": list(page)})
        except OSError as e:
            self.jobs.log(f"[transapp] the seconds of this PC were not kept: {e}")

    @staticmethod
    def _speed(run):
        """How many times as long as usual this project's pieces take."""
        return min(20.0, max(0.05, (run.real + TRUST_SPEED) / (run.thought + TRUST_SPEED)))

    def _each(self, run, k, speed):
        s, n = run.took.get(k) or (0.0, 0.0)
        t = TRUST.get(k, TRUST_PAGES)
        return (self.pace[k][1] * speed * t + s) / (t + n)

    def _cost(self, run, k, n):
        speed = self._speed(run)
        return n * self._each(run, k, speed) + (0.0 if k in run.begun else self.pace[k][0] * speed)

    # ------------------------------------------------------------ what is left
    def _facts(self, run, jid, page, opts, asks):
        """What the page's reading and lines say, read again only when a file changed -> None (not read yet) or
        {"lines", "signs", "short" (the ids of its probable captions), "copy", "found", "trans", "marked"}."""
        from . import jobs as J
        at = [self.jobs.path(jid, d, page + ".json") for d in ("layout", "trans")]
        seen = [opts, asks]
        for p in at:
            try:
                st = os.stat(p)
                seen.append((st.st_mtime_ns, st.st_size))
            except OSError:
                seen.append(None)
        had = run.facts.get(page)
        if had and had[0] == seen:
            return had[1]
        lay, tr = J._read(at[0]), J._read(at[1])
        out = None
        if lay is not None:
            units = [u for u in lay.get("units") or [] if isinstance(u, dict) and u.get("src")]
            lines = (tr or {}).get("units")
            lines = lines if isinstance(lines, dict) else {}
            signs = [u for u in units if u.get("bubble") is None and u.get("bbox") and not u.get("hand")
                     and not art_plan._kept(u, {}, opts)]
            short = {str(u.get("id")) for u in signs if art_plan.like_caption(lay, u)} if art_plan.captions_of(self.jobs, jid) else set()
            out = {"lines": len(units), "signs": len(signs) - (1.0 - CAPTION) * len(short), "short": short,
                   "copy": bool(lay.get("ocr_pending") or (asks and (translate.found_blocks(lay) or translate.doubt_blocks(lay)))),
                   "found": "finder" in lay, "trans": tr is not None,
                   "marked": sum(1 for e in lines.values() if isinstance(e, dict) and e.get("redo"))}
        run.facts[page] = (seen, out)
        return out

    def _names(self, jid, folder, end):
        try:
            return {f[:-len(end)] for f in os.listdir(self.jobs.path(jid, folder)) if f.endswith(end)}
        except OSError:
            return set()

    def _left(self, run, jid, job):
        from . import jobs as J
        jobs, out = self.jobs, _Left()
        opts = job.get("options") or {}
        shown = jobs.visible_pages(jid, job)
        said = job.get("looks") if isinstance(job.get("looks"), dict) else {}
        plain = set(said.get("skipped") or []) if opts.get("skip_plain") else set()   # (kept as they came: no work)
        pages = [p for p in shown if p not in plain]
        out.n = len(shown)
        lettered, clean = self._names(jid, "out", ".png"), self._names(jid, "clean", ".png")
        out.readable = bool(shown) and all(p in lettered for p in shown)
        asks = bool(getattr(jobs.llm, "vision", False)) and not (getattr(jobs.llm, "mode", "") == "external" and not opts.get("picture", True))
        finder = opts.get("finder") is True and not job.get("finder_missing") and config.truthy((jobs.cfg.get("finder") or {}).get("on", True))
        copies = finder and asks and jobs._finder_reader() == "translator"
        to_find = set(job.get("finder_todo") or [])
        again = J._letter_pages(job)
        noted = (job.get("signs") or {}).get("pages") if isinstance(job.get("signs"), dict) else None
        noted = noted if isinstance(noted, dict) else {}
        planned = self._names(jid, "signs", ".json")
        facts = {p: self._facts(run, jid, p, opts, asks) for p in pages}
        read = [f for f in facts.values() if f]
        if read:
            run.lines, run.signs = (sum(f[k] for f in read) / len(read) for k in ("lines", "signs"))
        lines, signs = (run.lines, run.signs) if read else self.page
        n, sizes = dict.fromkeys(ORDER, 0.0), {}

        def add(kind, k):
            if k > 0:
                n[kind] += k
                sizes.setdefault(kind, k)    # (the first page's: the next piece of a kind that goes page by page)
        turn = None                          # the kind of the second round's page at work
        for p in pages:
            f = facts[p]
            app = who_mod.kind_of(job, p) == "app"
            if f is None:
                add("read", 1)
            if finder and (f is None or (p in to_find and not f["found"])):
                add("find", 1)
            if (copies if f is None or (p in to_find and not f["found"]) else f["copy"] and not f["trans"]):
                add("copy", 1)
            if p not in clean:
                add("erase", 1)
            fresh = f is None or not f["trans"]
            marked = 0 if fresh else f["marked"]
            if app and (fresh or marked):
                add("translate", 1 + (marked if marked else f["lines"] if f else lines))
            if p not in lettered or p in again or marked:
                add("letter", 1)
            if not jobs.signs or not app:
                continue
            if fresh:
                k = f["signs"] if f else signs
                add("sign", k)
                add("again", min(1.0, k))
            elif p in noted:
                here = J._read(jobs.path(jid, "signs", p + ".json")) if p in planned else None
                k = sum(CAPTION if uid in f["short"] else 1.0 for uid in noted[p] if uid not in (here or {}))
                add("sign", k)
                add("again", 1)
                turn = turn or ("sign" if k else "again")
        out.units = {k: v for k, v in n.items() if v > 0}
        out.cur = next((k for k in ORDER if k in out.units), None)
        if out.cur in ("sign", "again") and turn:
            out.cur = turn
        out.next = 1.0 if out.cur == "sign" else sizes.get(out.cur, 1.0)
        at, note = job.get("progress"), str(job.get("note") or "")
        if out.cur == "find" and isinstance(at, dict) and ("finding text" in note or "text finder" in note):
            # (the page it names is at work, the ones before are over; at its second look at some pages the count waits)
            before = max(0.0, (_num(at.get("step")) or 0.0) - 1.0)
            out.units["find"] = min(out.units["find"], max(1.0, (_num(at.get("of")) or 0.0) - before))
        return out

    # ------------------------------------------------------------ the count
    def _at_work(self, jid, state):
        if state in WORKING:
            return True
        s = self.jobs.signs
        now = s.now if s else None
        return bool(now) and now[0] == jid and not s.wait and state in ("done", who_mod.AWAITING)

    def _tick(self, run, on):
        now = _now()
        if run.on:
            run.acc += max(0.0, now - run.last)
        run.last, run.on = now, on

    @staticmethod
    def _share(run):
        whole = run.s + run.to_come
        run.pct = min(99.0, max(run.pct, 100.0 * (run.s + min(run.acc, run.most)) / whole if whole > 0 else 0.0))

    def _look(self, jid, job):
        """The count as the project's files are now (self.mu is held) -> the run."""
        run = self.runs.get(jid)
        if run is None:
            run = self.runs[jid] = _Run(job["work"] if isinstance(job.get("work"), dict) else {})
        left = self._left(run, jid, job)
        state = job.get("state")
        self._tick(run, self._at_work(jid, state))
        if run.cur is not None:
            done = run.had - left.units.get(run.cur, 0.0)
            if done > 1e-6:
                self._over(run, run.cur, done)
            elif left.cur != run.cur:        # (other work came in between)
                run.s += min(run.acc, self._cost(run, run.cur, 1.0))
                run.acc = 0.0
        run.cur, run.had = left.cur, left.units.get(left.cur, 0.0)
        if not run.on and state not in ("waiting", "downloading"):
            run.begun.clear()                # (stopped, in the queue, at rest: its models are loaded anew)
        if left.n > run.n:
            run.pct = 0.0 if run.n else run.pct   # (pages were added: a longer way than the one shown)
        run.n, run.readable = left.n, left.readable
        run.to_come = sum(self._cost(run, k, n) for k, n in left.units.items())
        run.most = NEARLY * self._cost(run, run.cur, min(left.next, run.had)) if run.cur else 0.0
        self._share(run)
        return run

    def _over(self, run, k, n):
        """`n` pieces of the kind are over since the last look: their seconds are worked, and known for the next ones."""
        s = min(run.acc, LONGEST * self._cost(run, k, n))
        run.s += s
        run.acc = 0.0
        run.real += s
        run.thought += n * self.pace[k][1] + (0.0 if k in run.begun else self.pace[k][0])
        if k not in run.begun:
            run.begun.add(k)
            run.first[k] = (s, n)
        else:
            had = run.took.setdefault(k, [0.0, 0.0])
            had[0] += s
            had[1] += n

    def _ended(self, job):
        s = self.jobs.signs
        return job.get("state") == "done" and not (s and s.pages_left(job))

    def note(self, jid, job):
        """The project's file is being written (Jobs._set holds edit_lock): the count goes into it. -> `work` as the page
        gets it, or None. Never raises: a run does not end for its percentage."""
        try:
            with self.mu:
                if self._ended(job):
                    run = self.runs.pop(jid, None)
                    if run is not None and "work" in job:
                        self._learn(run)
                    job.pop("work", None)
                    return {"pct": 100, "readable": True}
                if not isinstance(job.get("work"), dict):
                    if job.get("state") not in ACTIVE:
                        return None
                    job["work"] = {}
                    self.runs.pop(jid, None)
                run = self._look(jid, job)
                job["work"] = {"s": round(run.s, 1), "usual": round(run.thought, 1), "pct": int(run.pct), "n": run.n}
                return {"pct": int(run.pct), "readable": run.readable}
        except Exception as e:   # noqa: BLE001
            self.jobs.log(f"[transapp] {jid}: how much is left could not be counted: {type(e).__name__}: {e}")
            return None

    def public(self, jid, job):
        """The project's `work` as the page gets it when it asks: {"pct": 0 to 100, "readable": every page is lettered}, or
        None (a project that rests and was never counted). While it is at work the pieces are counted by its own events
        (note): `job` may be older than the last of them."""
        try:
            if self._ended(job):
                return {"pct": 100, "readable": True}
            state = job.get("state")
            if not isinstance(job.get("work"), dict):   # (asked for this moment, or never counted)
                return {"pct": 0, "readable": self._left(_Run({}), jid, job).readable} if state in ACTIVE else None
            with self.mu:
                run, on = self.runs.get(jid), self._at_work(jid, state)
                if run is None or not on:
                    run = self._look(jid, job)
                else:
                    self._tick(run, on)
                    self._share(run)
                pct, readable = int(run.pct), run.readable
        except Exception as e:   # noqa: BLE001
            self.jobs.log(f"[transapp] {jid}: how much is left could not be counted: {type(e).__name__}: {e}")
            return None
        if pct > int(_num(job["work"].get("pct")) or 0):
            self._keep(jid, pct)             # (shown inside a long piece: it holds after the app was closed too)
        return {"pct": pct, "readable": readable}

    def _keep(self, jid, pct):
        try:
            with self.jobs.edit_lock:
                job = self.jobs.read(jid)
                if isinstance(job.get("work"), dict):
                    job["work"]["pct"] = max(pct, int(_num(job["work"].get("pct")) or 0))
                    self.jobs._write(jid, job)
        except (OSError, ValueError):
            pass

    def drop(self, jid):
        with self.mu:
            self.runs.pop(jid, None)
