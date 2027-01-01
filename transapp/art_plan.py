# SPDX-License-Identifier: AGPL-3.0-only
"""art_plan: the artwork-lettering planner, the app's side.

After a page is translated, every line written on the ARTWORK (a unit with no balloon: a sign, a screen, clothing, a
sound effect) that this app letters is planned by the project's translator model. Speech balloons are not touched: they
keep this app's letterer. The model is shown the line's surface (the worker's picture, worker/art_plan.py: a roomy frame
with pixel rulers and corner marks, the original's measured letter size / colour / angle and a width guide) and answers
a lettering spec (face, weight, colour, outline, lines, letter height, centre, angle, bend, perspective). The worker
draws the spec, checks it (on the picture, visible, reads back as the translation, not on a balloon or on other
lettering, letters near the original's size; one that stands out from the erased page clearly less than the original's letters did from their
own paper first gets an edge in that paper's colour, worker/contrast.py) and shows the model its own lettering beside the original; the model
answers again, up to ROUNDS answers (one review, a second one only while a check still fails and the review changed the
lettering; no review of a first answer the checks rate highest: config.toml [art_plan], plan_line); the round the
checks like best is kept. A kept round that passes its checks becomes the line's `look` (transapp/line_looks, by
"model"), which the letterer draws (worker/agent_letters). A line whose rounds all fail keeps this app's letterer
(never worse than before): that is recorded on the line (`art`), with no error for the person.

Which model answers: the request goes through Jobs.chat with the name NAME ("art_plan"), so the project's translator
does: the loaded translator model (Gemma 4) in this app. A
first run and every redo / re-letter of the page run here the same way, so the project's choice holds for all of them.
Nothing raised by the model call is caught here: an outage of the model reaches the run as a
translation call's would (the project is paused and the person is asked), and so does a Stop. Only a plan that fails its checks,
or a worker that cannot show the line, falls back to this app's letterer.

Cost: up to ROUNDS answers per artwork line, each one chat request with one picture (measured on this PC with Gemma 4,
2026-12-07/08: about 16 - 30 s a request, about 33 s a line in the median of the test pieces). Switch: config.toml
[features] art_plan (default on; off = this app's letterer for every line, as before).

The line's record `art` in trans/<page>.json: {"for": the translation planned, "with": who answered ("local" or the
translator's name) or "rule" (a caption lettered in the project's caption look, no answer asked), "got": "look" | "app", "rounds": answers asked, "s": seconds, "why"?: why this app letters it ("checks": no round passed; "unusable": no answer could be drawn;
"empty": every answer was empty (a model's refusal comes back as ""); "worker": the worker could not show the
line; "size": the page's looks would be too large)}. A line whose `art.for`
is its translation now is not planned again (also when it got "app"); a new text plans it again.
"""
import concurrent.futures
import json
import os
import queue
import subprocess
import threading
import time

from . import art_text, config, line_looks, translate
from . import who as who_mod

NAME = "art_plan"          # the chat request's name (Jobs.chat)
ROUNDS = 3                 # answers per line: the first + at most two reviews of its own lettering
MAX_TOKENS = 2000          # per answer (a spec answer is about 300 - 700 tokens)
FIRST_TEMPERATURE = 0.7    # the scaffold's runs (runs 1 - 3)
REVIEW_TEMPERATURE = 0.3   # a review is a correction, not a new idea
CHILD_WAIT = 300.0         # seconds for one worker answer (the page's pictures, a draw and its read-back)
HAND_KEYS = ("scale", "font", "dir", "box")   # a line's own 🔠 / 🔤 / ↕ / ▭ (jobs.detail): this app letters it as set


class ChildError(Exception):
    """The worker did not answer (ended, timed out, or answered an error)."""


GONE = ("ended", "timeout")   # a ChildError's text when there is no worker any more (else the class name its answer gave)


def on(cfg):
    """The switch: config.toml [features] art_plan (left out = on)."""
    return config.truthy(((cfg or {}).get("features") or {}).get("art_plan", True))


def _kept(u, e, opts):
    """The letterer's own rule (worker/common.keep_of): kept as drawn = not lettered at all."""
    if "keep" in e:
        return bool(e["keep"])
    if translate.chosen(u) is not None:
        return translate.chosen(u)
    return art_text.same(u, opts) or art_text.left(u, opts) or (u.get("kind") == "sfx" and not (opts or {}).get("sfx")) or bool(u.get("low"))


def wanted(lay, units, opts):
    """The page's lines to plan -> [(id, the text to letter, the stored translation)]: lines outside balloons, translated,
    lettered by this app (not kept, not waiting for a new translation), without a fresh lettering of their own (an
    agent's, a person's or an earlier plan's, or this app's letterer chosen for the line) and not planned for this very
    translation before."""
    out = []
    for u in (lay or {}).get("units") or []:
        if u.get("bubble") is not None or not u.get("src") or not u.get("bbox") or u.get("hand"):
            continue                             # (➕ a text box a person added has no lettering of the artist's to match)
        e = units.get(str(u.get("id")))
        if not isinstance(e, dict) or e.get("redo"):
            continue
        if any(e.get(k) is not None for k in HAND_KEYS):
            continue                             # a person set this app's size / font / direction / text frame for it
        tr = translate.tr_of(e)
        text = translate.strip_tag(tr).strip()
        if not text or _kept(u, e, opts):
            continue
        if line_looks.state(e) in ("agent", "app_by_agent"):
            continue
        a = e.get("art")
        if isinstance(a, dict) and a.get("for") == tr:
            continue
        out.append((u["id"], text, tr))
    return out


class Child:
    """The worker process (python -m transapp.worker artplan <project>): one request line in, one answer line out."""

    def __init__(self, jobs, jid):
        self.jobs, self.jid = jobs, jid
        self.p = subprocess.Popen(jobs._worker_cmd(jid, "artplan", []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=jobs._worker_env(),
                                  cwd=config.REPO, start_new_session=True)
        self.q = queue.Queue()
        self.th = threading.Thread(target=self._pump, daemon=True)
        self.th.start()

    def _pump(self):
        try:
            for line in self.p.stdout:
                try:
                    ans = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ans, dict) and "re" in ans:
                    self.q.put(ans)
        except (OSError, ValueError):
            pass
        self.q.put(None)

    def ask(self, req):
        """-> the worker's answer (dict). Raises ChildError; a Stop of the project (Jobs._check) while it waits."""
        try:
            self.p.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError):
            raise ChildError("ended") from None
        t0 = time.time()
        while True:
            self.jobs._check(self.jid)
            try:
                ans = self.q.get(timeout=1.0)
            except queue.Empty:
                if time.time() - t0 > CHILD_WAIT:
                    self.close()
                    raise ChildError("timeout") from None
                continue
            if ans is None:
                raise ChildError("ended")
            if ans.get("error"):
                raise ChildError(str(ans["error"]))
            return ans

    def close(self):
        try:
            self.p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(timeout=5)


def answered_by(jobs):
    """Who answers NAME: the translator the chat client names (its `names`,
    `translator`), else "local" (the translator model this app runs: Gemma 4)."""
    llm = getattr(jobs, "llm", None)
    if NAME in tuple(getattr(llm, "names", None) or ()):
        return str(getattr(llm, "translator", None) or "remote")
    return "local"


def rounds_cfg(cfg):
    """config.toml [art_plan] -> (keep_top, stop_on_repeat, short_review); a key left out = its default."""
    a = (cfg or {}).get("art_plan")
    a, d = (a if isinstance(a, dict) else {}), config.DEFAULTS["art_plan"]
    return tuple(config.truthy(a.get(k, d[k])) for k in ("keep_top", "stop_on_repeat", "short_review"))


SAMPLE_LETTERS = 12        # a caption with fewer letters read is a bad sample for the project's caption look (a title, a name)
SAMPLE_SIZE = (0.75, 1.33)   # ... and one whose letters are not about the page's middle caption size


class Captions:
    """The captions on a page's paper (worker/caption.py) in ONE look for the project: the planner is asked for one caption, and
    its face, weight and capitals letter them all; ink colour, size and room are each caption's own. The look is kept in job.json
    (`caption_look`: {"dst", "face", "weight", "italic", "upper"}), so the pages of a later run and a page lettered again have the
    same one; another target language asks again. A line with a size, font, direction or frame set by a person, or with a
    lettering of its own, never comes here (wanted)."""

    def __init__(self, jobs, jid):
        self.jobs, self.jid = jobs, jid
        self.lock, self.turn = threading.Lock(), threading.Lock()
        self.pages, self.asked = {}, set()

    def of(self, child, page):
        """The page's captions as the worker finds them -> [{"unit", "letters", "px"}]."""
        with self.lock:
            got = self.pages.get(page)
        if got is None:
            try:
                got = [c for c in child.ask({"op": "captions", "page": page}).get("captions") or [] if isinstance(c, dict)]
            except ChildError as e:              # the page has no captions then: its lines are planned like any other
                self.jobs.log(f"[transapp] {self.jid}: page {page}: its captions could not be looked for ({e}); each line is planned by itself")
                got = []
            with self.lock:
                got = self.pages.setdefault(page, got)   # (lines side by side: the first answer is the page's)
        return got

    def _sample(self, child, page):
        """The caption the look is asked for -> (id, text, stored translation) or None: the page's first one, or the longest when
        the first is a bad sample (too short, or its letters are not the size of the others: a title)."""
        from . import jobs as J
        lay = J._read(self.jobs.path(self.jid, "layout", page + ".json"))
        tr = J._read(self.jobs.path(self.jid, "trans", page + ".json"))
        opts = self.jobs.read(self.jid).get("options") or {}
        lines = {x[0]: x for x in wanted(lay, (tr or {}).get("units") or {}, opts)}
        caps = [c for c in self.of(child, page) if c.get("unit") in lines]
        if not caps:
            return None
        px = sorted(c["px"] for c in caps if c.get("px"))
        mid = px[len(px) // 2] if px else None
        first = caps[0]
        good = first.get("letters", 0) >= SAMPLE_LETTERS and (
            not mid or bool(first.get("px")) and SAMPLE_SIZE[0] <= first["px"] / mid <= SAMPLE_SIZE[1])
        return lines[(first if good else max(caps, key=lambda c: c.get("letters", 0)))["unit"]]

    def look(self, child, page, dst):
        """The project's caption look, asked for when it has none yet -> dict or None (no look was kept for the sample: this
        page's captions are planned one by one, the next page's sample is asked)."""
        with self.turn:        # (the page's other captions wait for the one answer)
            have = self.jobs.read(self.jid).get("caption_look")
            if isinstance(have, dict) and have.get("dst") == dst:
                return have
            if page in self.asked:
                return None
            self.asked.add(page)
            s = self._sample(child, page)
            if s is None:
                return None
            spec = plan_line(self.jobs, self.jid, child, page, *s, dst).get("spec")
            if not isinstance(spec, dict):
                return None
            look = dict(look_of(spec, s[1]), dst=dst)
            self.jobs._set(self.jid, caption_look=look)
            return look


def look_of(spec, text):
    """What the project's captions share, from one planned caption's spec."""
    drawn, plain = "".join("".join(spec.get("lines") or []).split()), "".join(str(text or "").split())
    return {"face": spec.get("face") or "sans_bold", "weight": spec.get("weight") or 2, "italic": bool(spec.get("italic")),
            "upper": bool(drawn) and drawn == drawn.upper() and plain != plain.upper()}


def like_caption(lay, u):
    """Is this piece probably a caption on the page's paper, by its place alone (the worker looks at the picture)? For the
    seconds it will take (work_left.py)."""
    pu = lay.get("panels_user")
    panels = [p.get("bbox") if isinstance(p, dict) else p for p in (pu if isinstance(pu, list) else lay.get("panels") or [])]
    if not panels or u.get("bubble") is not None or u.get("kind") != "text" or sum(c.isalnum() for c in u.get("src") or "") < 6:
        return False
    try:
        x0, y0, x1, y1 = [float(v) for v in u["bbox"]]
        over = sum(max(0.0, min(x1, p[2]) - max(x0, p[0])) * max(0.0, min(y1, p[3]) - max(y0, p[1])) for p in panels)
    except (KeyError, TypeError, ValueError, IndexError):
        return False
    return over <= 0.05 * (x1 - x0) * (y1 - y0)


def captions_of(jobs, jid):
    """The project's Captions, or None: switched off ([art_plan] captions)."""
    a = (getattr(jobs, "cfg", None) or {}).get("art_plan")
    a = a if isinstance(a, dict) else {}
    return Captions(jobs, jid) if config.truthy(a.get("captions", config.DEFAULTS["art_plan"]["captions"])) else None


def plan_line(jobs, jid, child, page, uid, text, tr, dst, captions=None):
    """One line through its rounds -> {"spec"?: the kept spec (page px), "art": the line's record}. The worker judges each
    answer (its "score", "good", "accept", "top"); the model call's own errors (a Stop, an outage) are not caught here.
    An EMPTY reply is a failed round: a model answers "" for a request it
    refused, so the next round asks the same again (no "could not be used" retry: nothing was
    answered); when every round fails so, this app letters the line ("empty").
    When the rounds end ([art_plan], rounds_cfg): a first answer the worker rates "top" is kept without a review
    (keep_top: no review can be rated higher); a good answer is kept after one review of it; a review that answers the
    same lettering again ends the rounds also when a check still fails (stop_on_repeat: the model has said it stays
    with it). short_review is the worker's (its "start" request): reviews are answered as the changed fields only.
    `captions` (Captions): a caption on the page's paper is lettered in the project's one look, without an answer of its own;
    when that lettering does not pass the checks (a text too long for its room) or fails with an error (logged), the line is
    planned like any other."""
    t0, asked, best, why, used, empty = time.time(), 0, None, "", 0, 0
    keep_top, stop_on_repeat, short = rounds_cfg(getattr(jobs, "cfg", None))
    last = None                                  # the spec of the usable answer before this one
    try:
        look = None
        if captions is not None and any(c.get("unit") == uid for c in captions.of(child, page)):
            look = captions.look(child, page, dst)
        st = child.ask(dict({"op": "start", "page": page, "unit": uid, "text": text, "dst": dst},
                            **({"short": True} if short else {})))
        if not st.get("ok"):
            why = "worker"
        else:
            if look:
                try:
                    r = child.ask({"op": "caption", "unit": uid, "look": look})
                except ChildError as e:
                    if str(e) in GONE:
                        raise                    # (no worker to judge an answer: the model is not asked for nothing)
                    jobs.log(f"[transapp] {jid}: page {page}: caption {uid} was not lettered by rule ({e}); it is planned like any other line")
                    r = {}
                if r.get("accept") and isinstance(r.get("spec"), dict):
                    return {"spec": r["spec"], "check": r.get("check"),
                            "art": {"for": tr, "with": "rule", "got": "look", "rounds": 0, "s": round(time.time() - t0, 1)}}
            msgs = st["messages"]
            for t in range(1, ROUNDS + 1):
                temp = FIRST_TEMPERATURE if t == 1 else REVIEW_TEMPERATURE
                r = {}
                for attempt in (1, 2):           # an answer that cannot be drawn is asked once more, with the reason
                    answer = jobs.chat(jid, msgs, MAX_TOKENS, None, NAME, temp)
                    asked += 1
                    if not (answer or "").strip():
                        r = {"usable": False, "empty": True}
                        break
                    r = child.ask({"op": "check", "unit": uid, "answer": answer, "attempt": attempt})
                    if r.get("usable") or attempt == 2 or not r.get("retry"):
                        break
                    msgs = r["retry"]
                if r.get("empty"):
                    empty += 1
                    continue                     # a failed round: the next one asks the same again
                if not r.get("usable"):
                    break                        # nothing to review; the earlier rounds still count
                used += 1
                key = tuple(r.get("score") or ()) + (t,)
                if best is None or key > best[0]:
                    best = (key, r)
                if used == 1 and keep_top and r.get("top"):
                    break                        # no review can be rated higher: kept without one
                if used >= 2 and r.get("good"):   # (a good answer is kept after one review of it)
                    break
                if used >= 2 and stop_on_repeat and last is not None and r.get("spec") == last:
                    break                        # the same lettering again: a further round would ask the same
                last = r.get("spec")
                msgs = r["review"]
    except ChildError:
        why = why or "worker"
    finally:
        try:
            child.ask({"op": "done", "unit": uid})
        except ChildError:
            pass
    art = {"for": tr, "with": answered_by(jobs), "got": "app", "rounds": asked, "s": round(time.time() - t0, 1)}
    kept = {"check": best[1].get("check")} if best is not None else {}   # (the kept round's measures: logs, not stored)
    if best is not None and best[1].get("accept") and isinstance(best[1].get("spec"), dict):
        return {"spec": best[1]["spec"], "art": dict(art, got="look"), **kept}
    art["why"] = why or ("checks" if best is not None else "empty" if empty and empty == asked else "unusable")
    return {"art": art, **kept}


def put(units, lay, results, dst):
    """The plans of one page into its lines (`units` of trans/<page>.json, changed in place). A line whose translation is
    another one by now is left alone. Every kept spec is checked again here as any lettering is (line_looks.make); `t` = the time
    of a kept plan.
    -> how many lines got a lettering."""
    W, H, n = (lay or {}).get("w"), (lay or {}).get("h"), 0
    for k, res in results.items():
        e = units.get(k)
        art = dict(res["art"])
        if not isinstance(e, dict) or translate.tr_of(e) != art["for"]:
            continue
        old = e.get("look")
        if isinstance(old, dict) and old.get("by") == "model" and line_looks.state(e) == "stale":
            e.pop("look")                    # an earlier plan for another text: this one replaces it
        if res.get("spec") is not None:
            try:
                look, _clamps = line_looks.make({"spec": res["spec"]}, W, H, dst,
                                                translate.strip_tag(art["for"]).strip(), art["for"], by="model", now=res.get("t"))
                e["look"] = look
                n += 1
            except (line_looks.Refused, TypeError, ValueError):
                art.update(got="app", why="checks")
        e["art"] = art
    if line_looks.page_bytes(units) > line_looks.PAGE_BYTES:   # (12 lines of 4 KB fit many times; a guard)
        for k, res in results.items():
            e = units.get(k)
            if isinstance(e, dict) and isinstance(e.get("look"), dict) and e["look"].get("by") == "model" \
                    and res.get("spec") is not None:
                e.pop("look")
                e["art"] = dict(e.get("art") or {}, got="app", why="size")
                n -= 1
    return n


def _store(jobs, jid, page, results, dst):
    """The plans of one page into trans/<page>.json (put), under the page's history lock."""
    from . import jobs as J
    tp, lp = jobs.path(jid, "trans", page + ".json"), jobs.path(jid, "layout", page + ".json")
    with jobs.hist(jid).lock(page):
        tr = J._read(tp)
        lay = J._read(lp) or {}
        if not isinstance(tr, dict) or not isinstance(tr.get("units"), dict):
            return 0
        n = put(tr["units"], lay, results, dst)
        J._write(tp, tr)
    return n


def slots_of(jobs):
    """How many lines are planned at the same time: the translator model's request slots (Jobs.llm_slots: llm.parallel);
    1 for a stand-in without them."""
    f = getattr(jobs, "llm_slots", None)
    try:
        return max(1, int(f())) if callable(f) else 1
    except (TypeError, ValueError):
        return 1


class Planner:
    """The artwork lines of several pages, planned side by side on the translator model's request slots (llm.parallel
    > 1). Every line is one task of a pool of `slots` threads; each thread has its own worker process (Child: it holds
    one page's pictures at a time). A page's plans are stored when its last line is done (_store, the lines in the
    page's own order, exactly as plan_pages stores them), then `then(page)` is called from that thread (the page's
    lettering). The lines' answers do not depend on each other, so the plans are the ones plan_pages would make one by
    one; only the order in time changes.

    add(page, then) never waits for the model. close() waits for every line and raises the first error a line met (a
    Stop, an outage: what plan_pages would have raised on that line). abort() is for an error elsewhere: lines not
    started are dropped, and the ones in work end but are NOT stored (a line left without a record is planned by the
    next run; a half-made record would hide it from that run).

    `spare` (⚡ measured on real pages): slots left free until all_slots() — one for the translation running
    beside the planner. The translation is one page after the other, each waiting for the one before, so its request
    must never wait for a slot behind the lines of a page with many of them; the lines are side by side anyway. With
    spare 1 at most slots - 1 lines are in work while the translation runs; all_slots() (the translation is over; also
    close()) gives the planner every slot. The plans are the same: only when a line starts changes."""

    def __init__(self, jobs, jid, slots, state=None, of=0, spare=0):
        self.jobs, self.jid, self.state, self.of = jobs, jid, state, of
        self.slots = max(1, int(slots))
        self.limit = max(1, self.slots - max(0, int(spare)))   # lines in work at the same time, for now
        self.turn, self.busy = threading.Condition(), 0
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.slots, thread_name_prefix="artplan")
        self.local, self.lock = threading.local(), threading.Lock()
        self.children, self.pages, self.errors = [], {}, []
        self.captions = captions_of(jobs, jid)
        self.out = {"lines": 0, "looks": 0, "s": 0.0}
        self.seen, self.stopped, self.ended = 0, False, False
        self.t0 = time.time()

    def _lines(self, page):
        """The page's lines to plan (the same pages and lines as plan_pages takes) and the target language."""
        from . import jobs as J
        job = self.jobs.read(self.jid)
        opts = job.get("options") or {}
        if who_mod.kind_of(job, page) == "agent" or not os.path.isfile(self.jobs.path(self.jid, "clean", page + ".png")):
            return [], ""
        lay = J._read(self.jobs.path(self.jid, "layout", page + ".json"))
        tr = J._read(self.jobs.path(self.jid, "trans", page + ".json"))
        if not lay or not isinstance(tr, dict):
            return [], ""
        return wanted(lay, tr.get("units") or {}, opts), J.pair(opts)[1]

    def add(self, page, then=None):
        """Queue the page's lines -> how many. A page without such lines: `then(page)` at once, from this thread."""
        with self.lock:
            err = self.errors[0] if self.errors else None
        if err is not None:
            raise err
        todo, dst = self._lines(page)
        if not todo:
            self._seen()
            if then is not None:
                then(page)
            return 0
        with self.lock:
            self.pages[page] = {"left": len(todo), "order": [str(uid) for uid, _t, _tr in todo], "results": {},
                                "then": then, "dst": dst}
        for uid, text, trv in todo:
            self.pool.submit(self._line, page, uid, text, trv, dst)
        return len(todo)

    def _seen(self):
        with self.lock:
            self.seen += 1
            n = self.seen
        if self.state:
            self.jobs._set(self.jid, state=self.state, progress={"step": n, "of": max(self.of, n)}, note="")

    def _child(self):
        child = getattr(self.local, "child", None)
        if child is None:
            child = self.local.child = Child(self.jobs, self.jid)
            with self.lock:
                self.children.append(child)
        return child

    def all_slots(self):
        """The translation is over (or there was none beside): every slot plans."""
        with self.turn:
            self.limit = self.slots
            self.turn.notify_all()

    def _line(self, page, uid, text, trv, dst):
        with self.turn:   # at most `limit` lines in work (spare: a slot left to the translation while it runs)
            while self.busy >= self.limit and not self.stopped:
                self.turn.wait(0.5)
            self.busy += 1
        try:
            self._plan(page, uid, text, trv, dst)
        finally:
            with self.turn:
                self.busy -= 1
                self.turn.notify()

    def _plan(self, page, uid, text, trv, dst):
        try:
            if self.stopped or self.errors:
                return
            child = self._child()
            res = plan_line(self.jobs, self.jid, child, page, uid, text, trv, dst, self.captions)
            if res["art"].get("why") == "worker":
                child.close()                    # a worker that failed is not asked again: a fresh one for the next
                self.local.child = None
                with self.lock:
                    if child in self.children:
                        self.children.remove(child)
            with self.lock:
                if self.stopped:
                    return                       # (abort: not stored, see the class text)
                st = self.pages[page]
                st["results"][str(uid)] = res
                st["left"] -= 1
                last = st["left"] == 0
            if last:
                results = {k: st["results"][k] for k in st["order"]}
                kept = _store(self.jobs, self.jid, page, results, st["dst"])
                with self.lock:
                    self.out["lines"] += len(results)
                    self.out["looks"] += kept
                self._seen()
                if st["then"] is not None:
                    st["then"](page)
        except BaseException as e:   # noqa: BLE001 - kept for close(): the run ends with it, as it would in plan_pages
            with self.lock:
                self.errors.append(e)

    def _end(self):
        if self.ended:
            return
        self.ended = True
        self.all_slots()
        self.pool.shutdown(wait=True)
        with self.lock:
            children, self.children = self.children, []
        for c in children:
            c.close()
        self.out["s"] = round(time.time() - self.t0, 1)
        if self.out["lines"]:
            self.jobs.log(f"[transapp] {self.jid}: artwork lettering planned for {self.out['lines']} lines, "
                          f"{self.out['looks']} kept ({self.out['s']} s)")

    def close(self):
        """Wait for every line -> {"lines", "looks", "s"}; raises the first error a line met."""
        self._end()
        if self.errors:
            raise self.errors[0]
        return self.out

    def abort(self):
        """The run is ending with an error of its own: drop what has not started, store nothing more, end the workers.
        Nothing happens after close()."""
        self.stopped = True
        self._end()


def plan_pages(jobs, jid, pages, state=None):
    """Plan the artwork lines of these pages (see the module text) -> {"lines": planned, "looks": kept, "s": seconds}.
    Pages a person's AI agent translates (🤖) are left to it; a page not erased yet is left for its next lettering.
    `state`: the project's state to show while a page is planned (None: leave it as it is).
    With several request slots (llm.parallel > 1) the lines are planned side by side (Planner)."""
    from . import jobs as J
    out = {"lines": 0, "looks": 0, "s": 0.0}
    if not pages or not on(getattr(jobs, "cfg", None)):
        return out
    slots = slots_of(jobs)
    if slots > 1:
        planner = Planner(jobs, jid, slots, state=state, of=len(pages))
        try:
            for p in pages:
                planner.add(p)
            return planner.close()
        finally:
            planner.abort()
    job = jobs.read(jid)
    opts = job.get("options") or {}
    _src, dst = J.pair(opts)
    child = None
    captions = captions_of(jobs, jid)
    t0 = time.time()
    try:
        for i, p in enumerate(pages, 1):
            if who_mod.kind_of(job, p) == "agent" or not os.path.isfile(jobs.path(jid, "clean", p + ".png")):
                continue
            lay = J._read(jobs.path(jid, "layout", p + ".json"))
            tr = J._read(jobs.path(jid, "trans", p + ".json"))
            if not lay or not isinstance(tr, dict):
                continue
            todo = wanted(lay, tr.get("units") or {}, opts)
            if not todo:
                continue
            if state:
                jobs._set(jid, state=state, progress={"step": i, "of": len(pages)}, note="")
            results = {}
            for uid, text, trv in todo:
                if child is None:
                    child = Child(jobs, jid)
                res = plan_line(jobs, jid, child, p, uid, text, trv, dst, captions)
                results[str(uid)] = res
                if res["art"].get("why") == "worker" and child is not None:
                    child.close()                # a worker that failed is not asked again: a fresh one for the next
                    child = None
            out["lines"] += len(results)
            out["looks"] += _store(jobs, jid, p, results, dst)
    finally:
        if child is not None:
            child.close()
    out["s"] = round(time.time() - t0, 1)
    if out["lines"]:
        jobs.log(f"[transapp] {jid}: artwork lettering planned for {out['lines']} lines, {out['looks']} kept "
                 f"({out['s']} s)")
    return out
