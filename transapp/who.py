# SPDX-License-Identifier: AGPL-3.0-only
"""Who translates a project's pages: this app, the person's own AI agent, or the person.

Every page has a kind: "app" (⚙ this app's models translate and letter it), "agent" (🤖 the person's AI agent translates
and letters every line, through MCP), "me" (✍ the person types every line; 💾 Apply letters it). A Mix project's pages are
"choose" until the person decides them in the page grid. The four start choices (options.who) are presets of it:
"app" = every page ⚙ (today's projects), "agent" = every page 🤖, "me" = every page ✍, "mix" = every page undecided.
job.json `who_pages` = the pages decided apart from the preset ({page name: kind}; the page name = its src/ stem).

The run does what it always did up to the erase, then translates only the ⚙ pages; a 🤖 / ✍ page gets blank lines (a
trans file whose lines say nothing) and is lettered once like any page, so its out picture is the cleared page and its
history has a base: the lines panel, 💾 Apply, the agent's tools, ↶ Undo and the exports work on it as on any page. The
project then rests in the state "awaiting" (not an active state: it never holds the queue) with the counts below, and
turns "done" by itself once every 🤖 / ✍ line is filled (🤖: and lettered).

    job.json "awaiting": {"agent": {"pages", "pages_done", "lines", "filled", "lettered"},
                          "me":    {"pages", "pages_done", "lines", "filled", "lettered"},
                          "choose": undecided pages}            (null / left out: nothing waits)

A line counts when it has source text and is not kept as drawn; "filled" = it has a translation; "lettered" = its page
shows it: the page is lettered and not waiting to be lettered again, and (🤖) the line carries the agent's own lettering
or this app's lettering accepted for it (`look`, the stored lettering; `look_fresh`).

The switches (config.toml [agent]; all on by default): finish_rest ("Finish the rest with this app's model"), style_note
(a per-project note for whoever translates: the agent and this app's translator), letter_when ("page": a 🤖 page is
lettered as soon as all of its lines are in, the person's choice; "end": when every 🤖 line of the project is in).
"""
import os
import time

from . import translate

try:   # the stored lettering: its state() counts a line as lettered once it carries one
    from . import line_looks as _line_looks
except ImportError:
    _line_looks = None

KINDS =("app", "agent", "me")
MODES = ("app", "agent", "me", "mix")
CHOOSE = "choose"
AWAITING = "awaiting"
STYLE_MAX = 2000          # characters of a style note
MAX_CHANGE = 5000         # pages of one who change (a project has at most limits.max_pages)
NOT_NOW = "this project is being worked on right now; ask again when it is done (or ⏹ Stop it first)"
TRANSLATED = ("page {page} is translated by this app already: tick its lines to let your AI agent redo them, or "
              "re-translate it")


# ------------------------------------------------------------ switches and options
def section(cfg):
    s = (cfg or {}).get("agent")
    return s if isinstance(s, dict) else {}


def switch(cfg, key):
    """finish_rest / style_note: on unless config.toml [agent] turns it off (a real false)."""
    return section(cfg).get(key, True) is not False


def letter_when(cfg):
    return "end" if section(cfg).get("letter_when") == "end" else "page"


def features(cfg):
    """What /api/info tells the page (features.who)."""
    return {"modes": list(MODES), "finish_rest": switch(cfg, "finish_rest"), "style_note": switch(cfg, "style_note"),
            "letter_when": letter_when(cfg)}


def check_note(v):
    """A style note as given -> the text kept ("" = none). Control characters other than line breaks and tabs go."""
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValueError(f"style_note: a text of at most {STYLE_MAX} characters")
    v = "".join(c for c in v if c in "\n\t" or (ord(c) >= 32 and ord(c) != 127)).strip()
    if len(v) > STYLE_MAX:
        raise ValueError(f"style_note: at most {STYLE_MAX} characters")
    return v


def resolve(o, form, cfg):
    """Jobs.resolve_options' part: options.who (given > settings form.who > "app") and options.style_note (dropped while
    the switch is off). Only what differs from a project of this app's own is returned ({} for who "app" without a
    note), so such a project's options stay as they were before this switch existed; a reader takes a missing who as "app"."""
    who = o.get("who")
    if who is None or who == "":
        who = form.get("who") if form.get("who") in MODES else "app"
    elif who not in MODES:
        raise ValueError("who: app, agent, me or mix")
    note = check_note(o.get("style_note")) if switch(cfg, "style_note") else ""
    out = {} if who == "app" else {"who": who}
    if note:
        out["style_note"] = note
    return out


# ------------------------------------------------------------ the kind of each page
def mode_of(job):
    w = ((job or {}).get("options") or {}).get("who")
    return w if w in MODES else "app"   # a project made before this switch existed: every page is this app's


def kind_of(job, page):
    k = ((job or {}).get("who_pages") or {}).get(page)
    if k in KINDS:
        return k
    m = mode_of(job)
    return CHOOSE if m == "mix" else m


def kinds(job, pages):
    return {p: kind_of(job, p) for p in pages}


def counts(job, pages, change=None):
    """Decided pages per kind (the stored map, with `change` laid over it): {"app", "agent", "me", "choose"}.
    The hosted job checks a who change's clear counts against it."""
    j = dict(job or {})
    if change:
        j["who_pages"] = {**(j.get("who_pages") or {}), **change}
    out = {"app": 0, "agent": 0, "me": 0, CHOOSE: 0}
    for p in pages:
        out[kind_of(j, p)] += 1
    return out


def waits_for_words(job):
    """Can any page of this project wait for its lines (the counts are worth reading)?"""
    return mode_of(job) != "app" or any(k in ("agent", "me") for k in ((job or {}).get("who_pages") or {}).values())


# ------------------------------------------------------------ lines and counts
def look_fresh(e):
    """Does a stored line carry a lettering made for its text now? The `look` record (trans unit "look": {"for": the
    translation it letters, "spec" | "svg" | "default": true, "by"}): fresh while its "for" is the line's text. The
    helper in transapp/line_looks.py (state()) decides when that module is present; otherwise the same rule applies here."""
    if _line_looks is not None:
        return _line_looks.state(e) in ("agent", "app_by_agent")
    look = (e or {}).get("look")
    if not isinstance(look, dict) or look.get("for") != translate.tr_of(e):
        return False
    return bool(look.get("spec") or look.get("svg") or look.get("default") is True)


def line_counts(lay, tr_units, opts, kind, drawn):
    """One page's {"of", "filled", "lettered"}. drawn = its out picture shows the lines in force (lettered, and not
    waiting to be lettered again)."""
    of = filled = lettered = 0
    for u in (lay or {}).get("units") or []:
        if not u.get("src"):
            continue
        e = (tr_units or {}).get(str(u.get("id"))) or {}
        if e.get("keep", translate.keep_default(u, opts)):
            continue
        of += 1
        if not translate.strip_tag(translate.tr_of(e)).strip():
            continue
        filled += 1
        if drawn and (kind != "agent" or look_fresh(e)):
            lettered += 1
    return {"of": of, "filled": filled, "lettered": lettered}


def _read(path):
    import json
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def _letter_waits(job):
    return {r.get("page") for r in (job or {}).get("redo") or [] if isinstance(r, dict)}


def page_lines(jobs, jid, page, job, kind):
    lay = _read(jobs.path(jid, "layout", page + ".json"))
    if lay is None:
        return None   # not read (yet), or a plain page skip_plain kept as it came: nothing to count
    tr = (_read(jobs.path(jid, "trans", page + ".json")) or {}).get("units") or {}
    drawn = os.path.isfile(jobs.path(jid, "out", page + ".png")) and page not in _letter_waits(job)
    return line_counts(lay, tr, job.get("options") or {}, kind, drawn)


def page_fields(job, page, lay, tr_units, drawn):
    """detail()'s additions to one page: "who", and for a 🤖 / ✍ page "lines" {"of", "filled", "lettered"}."""
    k = kind_of(job, page)
    out = {"who": k}
    if k in ("agent", "me") and lay:
        out["lines"] = line_counts(lay, tr_units, job.get("options") or {}, k,
                                   drawn and page not in _letter_waits(job))
    return out


def summary(jobs, jid, job=None):
    """The project's waiting counts (job.json "awaiting"), or None when nothing waits."""
    job = job if job is not None else jobs.read(jid)
    if not waits_for_words(job):
        return None
    zero = {"pages": 0, "pages_done": 0, "lines": 0, "filled": 0, "lettered": 0}
    out = {"agent": dict(zero), "me": dict(zero), CHOOSE: 0}
    for p in jobs.visible_pages(jid, job):
        k = kind_of(job, p)
        if k == "app":
            continue
        c = page_lines(jobs, jid, p, job, "agent" if k == CHOOSE else k)
        if c is None:
            continue
        if k == CHOOSE:
            out[CHOOSE] += 1
            continue
        b = out[k]
        b["pages"] += 1
        b["lines"] += c["of"]
        b["filled"] += c["filled"]
        b["lettered"] += c["lettered"]
        if c["filled"] == c["of"] and c["lettered"] == c["of"] and \
                os.path.isfile(jobs.path(jid, "out", p + ".png")) and p not in _letter_waits(job):
            b["pages_done"] += 1
    waiting = out[CHOOSE] or any(out[k]["pages_done"] < out[k]["pages"] for k in ("agent", "me"))
    return out if waiting else None


def note_code(aw):
    """The waiting line's code for the page (and the hosted status): "await_choose" while Mix pages are undecided
    (it wins), else "await_agent" / "await_me" for whoever still owes lines ("await_both" when both do), "" = nothing."""
    if not aw:
        return ""
    if aw.get(CHOOSE):
        return "await_choose"
    owe = [k for k in ("agent", "me") if (aw.get(k) or {}).get("pages_done", 0) < (aw.get(k) or {}).get("pages", 0)]
    return {("agent",): "await_agent", ("me",): "await_me", ("agent", "me"): "await_both"}.get(tuple(owe), "")


def end_state(jobs, jid):
    """The run's last write: {"state": "awaiting" | "done"} + "awaiting": the counts (None when nothing waits any more;
    left out of a project that never had any, so a project of this app's own keeps its job.json as before)."""
    job = {**jobs.read(jid), "redo": []}   # (the same write empties the run's redo list)
    aw = summary(jobs, jid, job)
    out = {"state": AWAITING if aw else "done"}
    if aw or "awaiting" in job:
        out["awaiting"] = aw
    return out


def rest_fields(jobs, jid, before, redo=None):
    """The state a request leaves the project in after it lettered pages (💾 Apply, ↶ ↷, a change over many pages):
    "queued" while it waits in the queue, a stopped / failed one keeps that state, else "awaiting" (with its counts) or
    "done". redo = job["redo"] as the same write leaves it (the pages just lettered no longer wait for it)."""
    if jid in jobs.queue:
        return {"state": "queued"}
    if before in ("failed", "stopped"):
        return {"state": before}
    job = jobs.read(jid)
    if job.get("other_lang"):   # 🈯 (its question on the page language is still open)
        return {"state": AWAITING}
    if redo is not None:
        job = {**job, "redo": redo}
    aw = summary(jobs, jid, job)
    out = {"state": AWAITING if aw else "done"}
    if aw or "awaiting" in job:
        out["awaiting"] = aw
    return out


def update(jobs, jid):
    """After a change of lines outside a run (💾 Apply, a change over many pages, ➕ a box, ↶ ↷, a page hidden or
    deleted, the agent's hand-in): the counts again, and "awaiting" <-> "done". A project the run has (or that waits in
    the queue), or one stopped / failed, is left alone: its run's end, or ▶ Continue, decides."""
    try:
        job = jobs.read(jid)
    except FileNotFoundError:
        return None
    state = job.get("state")
    if state not in (AWAITING, "done") or jid in jobs.queue or jobs.current == jid or job.get("other_lang"):
        return job
    if state == "done" and not waits_for_words(job) and not job.get("awaiting"):
        return job   # (every project of this app's own: nothing to read)
    aw = summary(jobs, jid, job)
    new = AWAITING if aw else "done"
    if new == state and job.get("awaiting") == aw:
        return job
    more = {"finished": time.time()} if new == "done" and state != "done" else {}
    return jobs._set(jid, state=new, awaiting=aw, **more)


# ------------------------------------------------------------ the run: blank lines for 🤖 / ✍ pages
def blank_trans(lay):
    """A trans file whose lines say nothing: the page's pieces with their source text and no translation. A person's choice
    for a piece stays (translate.chosen); one the reader keeps as drawn on purpose (keep_why) stays kept, as a translation
    keeps it; every other keep is the default."""
    units = {}
    for u in (lay or {}).get("units") or []:
        if not u.get("src"):
            continue
        e = {"src": u.get("src", ""), "tr": ""}
        if translate.chosen(u) is not None or u.get("keep_why"):
            e["keep"] = translate.chosen(u) is not False
        units[str(u["id"])] = e
    return {"units": units, "names": {}}


def prepare(jobs, jid, pages, write):
    """The run, after the erase: a 🤖 / ✍ page without a trans file gets blank lines (`write` = jobs' atomic writer).
    -> the pages prepared now."""
    done = []
    for p in pages:
        tp = jobs.path(jid, "trans", p + ".json")
        if os.path.isfile(tp):
            continue
        lay = _read(jobs.path(jid, "layout", p + ".json"))
        if lay is None:
            continue
        write(tp, blank_trans(lay))
        done.append(p)
    return done


# ------------------------------------------------------------ changes: the grid, "Finish the rest", the style note
def _check_change(jobs, jid, pages, every):
    known = jobs.pages(jid)
    if (pages is None) == (every is None):
        raise ValueError("give pages ({page: app, agent or me}) or every (app, agent or me)")
    if every is not None:
        if every not in KINDS:
            raise ValueError("every: app, agent or me")
        return {p: every for p in jobs.visible_pages(jid)}
    if not isinstance(pages, dict) or not pages:
        raise ValueError("pages: an object of page -> app, agent or me")
    if len(pages) > MAX_CHANGE:
        raise ValueError(f"pages: at most {MAX_CHANGE}")
    have = set(known)
    out = {}
    for p, k in pages.items():
        if not isinstance(p, str) or p not in have:
            raise ValueError("no such page in this project")
        if k not in KINDS:
            raise ValueError("a page's who: app, agent or me")
        out[p] = k
    return out


def _filled_units(lay, tr_units, opts):
    """(filled ids, empty ids) of a page's lines that count (source text, not kept)."""
    filled, empty = [], []
    for u in (lay or {}).get("units") or []:
        if not u.get("src"):
            continue
        k = str(u.get("id"))
        e = (tr_units or {}).get(k) or {}
        if e.get("keep", translate.keep_default(u, opts)):
            continue
        (filled if translate.strip_tag(translate.tr_of(e)).strip() else empty).append(k)
    return filled, empty


def set_who(jobs, jid, pages=None, every=None, write=None):
    """Decide who translates pages: `pages` = {page: "app" | "agent" | "me"} (only the pages that change), or `every` =
    one kind for every visible page (the grid's All buttons; pages this app has translated are skipped then).
    - A page set to 🤖 / ✍ that has no lines yet gets blank lines in the run (one is queued); 🤖 <-> ✍ only relabels.
    - A page set to ⚙ that holds blank or partly filled lines: nothing filled -> 🈂 the page is translated again (the
      model's "retranslate" step: ↶ gives the blank page back); some lines filled -> its empty lines are marked for the
      model (one "line" step); the filled lines stay. A page with no lines yet (undecided) is translated by the run.
    - Refused: an unknown page or kind; a page this app has translated already set to 🤖 / ✍ (the ☑ ticks redo its
      lines); the project being worked on right now (Busy / NOT_NOW).
    -> {"who_pages", "queued", "retranslate": [pages], "marked": {page: lines}, "skipped": [pages]}"""
    change = _check_change(jobs, jid, pages, every)
    write = write or _write_json
    h = jobs.hist(jid)
    with jobs._page_job(jid):
        job = jobs.read(jid)
        queued = jid in jobs.queue
        if job.get("state") in _active() and not queued:
            raise _busy()
        opts = job.get("options") or {}
        stored = {p: k for p, k in (job.get("who_pages") or {}).items() if k in KINDS}
        known = set(jobs.pages(jid))
        stored = {p: k for p, k in stored.items() if p in known}   # (a page cut or deleted since: dropped)
        retranslate, marked, skipped, run = [], {}, [], False
        plan = []   # (page, kind, what): what = "" (relabel) | "blank" | "page" | "lines" | "none"
        for p, k in change.items():
            old = kind_of(job, p)
            tr = _read(jobs.path(jid, "trans", p + ".json"))
            if k in ("agent", "me"):
                if old == "app" and tr is not None:
                    if every is not None:
                        skipped.append(p)
                        continue
                    raise ValueError(TRANSLATED.format(page=p))
                plan.append((p, k, "blank" if tr is None else ""))
                continue
            if old == "app" or tr is None:
                plan.append((p, k, "none" if old == "app" else "page"))
                continue
            lay = _read(jobs.path(jid, "layout", p + ".json"))
            filled, empty = _filled_units(lay, tr.get("units") or {}, opts)
            plan.append((p, k, "lines" if filled and empty else ("" if filled else "page")))
        for p, k, _w in plan:
            stored[p] = k
        jobs._set(jid, who_pages=stored)
        for p, k, w in plan:
            if w == "blank":
                run = True
            elif w == "page":
                if _read(jobs.path(jid, "trans", p + ".json")) is None:
                    run = True          # (undecided until now: the run translates it)
                    continue
                with h.lock(p):
                    jobs._redo(jid, p, "translate", h, start=False)   # drops the blank lines; the run starts below, once
                retranslate.append(p)
                run = True
            elif w == "lines":
                with h.lock(p):
                    jobs._hist_base(h, p)
                    jobs._hist_catch_up(h, jid, p, jobs.read(jid))
                    tp = jobs.path(jid, "trans", p + ".json")
                    tr = _read(tp) or {"units": {}, "names": {}}
                    lay = _read(jobs.path(jid, "layout", p + ".json"))
                    _f, empty = _filled_units(lay, tr.get("units") or {}, opts)
                    srcs = {str(u.get("id")): u.get("src", "") for u in (lay or {}).get("units") or []}
                    tr.setdefault("units", {})
                    for key in empty:
                        tr["units"].setdefault(key, {"src": srcs.get(key, ""), "tr": ""})["redo"] = True
                    write(tp, tr)
                if empty:
                    marked[p] = len(empty)
                    run = True
        if run and jid not in jobs.queue:
            jobs.resume(jid)
    update(jobs, jid)
    # queued = a run takes the change (the worker may have picked the project up already: then it is no longer in the queue)
    return {"who_pages": jobs.read(jid).get("who_pages") or {}, "queued": bool(run) or jid in jobs.queue,
            "retranslate": retranslate, "marked": marked, "skipped": skipped}


def finish_plan(jobs, jid, job=None):
    """What "Finish the rest" would do: {"translate": {page: empty lines}, "accept": {page: [line ids]}} over the 🤖
    pages that still wait. accept = filled lines that wait only for the agent's lettering."""
    job = job if job is not None else jobs.read(jid)
    opts = job.get("options") or {}
    out = {"translate": {}, "accept": {}}
    for p in jobs.visible_pages(jid, job):
        if kind_of(job, p) != "agent":
            continue
        lay = _read(jobs.path(jid, "layout", p + ".json"))
        if lay is None:
            continue
        tr = (_read(jobs.path(jid, "trans", p + ".json")) or {}).get("units") or {}
        filled, empty = _filled_units(lay, tr, opts)
        if empty:
            out["translate"][p] = len(empty)
        lacking = [k for k in filled if not look_fresh(tr.get(k))]
        if lacking:
            out["accept"][p] = lacking
    return out


def finish(jobs, jid, write=None):
    """"Finish the rest with this app's model" (the person's button; config.toml [agent] finish_rest): every 🤖 page that still
    waits is finished by this app. Per line: an empty line is translated by this app's model (its page becomes ⚙:
    set_who, so a page with nothing filled is translated whole and one partly filled has its empty lines marked); a
    filled line that waits only for the agent's lettering gets this app's lettering, accepted by the person (the
    writer Jobs.letter with "lettering": "app", who "user": its look {"default": true}, by "user"; one step per page).
    A page whose lines were all filled stays 🤖. ✍ pages are not touched.
    -> set_who's answer + "accepted": {page: lines}."""
    if not switch(jobs.cfg, "finish_rest"):
        raise ValueError("\"Finish the rest\" is switched off in this app's settings (config.toml [agent] finish_rest)")
    job = jobs.read(jid)
    if jobs.current == jid or jid in jobs.page_work or (job.get("state") in _active() and jid not in jobs.queue):
        raise _busy()   # (before anything is lettered: the whole button is refused, not half of it)
    plan = finish_plan(jobs, jid, job)
    accepted = {}
    letter = getattr(jobs, "letter", None)   # the lettering writer: skipped when this core has none
    # (a page that becomes ⚙ below is lettered by this app's run anyway: only the pages that stay 🤖 accept)
    accept = {p: ids for p, ids in plan["accept"].items() if p not in plan["translate"]}
    if accept and callable(letter):
        tr_of = translate.tr_of
        body = []
        for p, ids in accept.items():
            units = (_read(jobs.path(jid, "trans", p + ".json")) or {}).get("units") or {}
            lines = [{"id": int(k) if k.isdigit() else k, "tr": tr_of(units.get(k)), "was": tr_of(units.get(k)),
                      "lettering": "app"} for k in ids]
            body.append({"page": p, "lines": lines})
            accepted[p] = len(ids)
        letter(jid, body, who="user")
    if plan["translate"]:
        res = set_who(jobs, jid, pages={p: "app" for p in plan["translate"]}, write=write)
    else:
        update(jobs, jid)
        res = {"who_pages": jobs.read(jid).get("who_pages") or {}, "queued": jid in jobs.queue, "retranslate": [],
               "marked": {}, "skipped": []}
    res["accepted"] = accepted
    return res


def set_style_note(jobs, jid, text):
    """The project's style note (options.style_note; "" = none): sent to the person's AI agent with the names list and
    to this app's translator with every request. Taken in every state (it changes no picture); a translation asked
    later uses it. -> the note kept."""
    if not switch(jobs.cfg, "style_note"):
        raise ValueError("the style note is switched off in this app's settings (config.toml [agent] style_note)")
    note = check_note(text)
    with jobs.edit_lock:
        job = jobs.read(jid)
        opts = dict(job.get("options") or {})
        opts["style_note"] = note
        job["options"] = opts
        job["updated"] = time.time()
        jobs._write(jid, job)
    jobs._set(jid)   # (the event stream tells the page)
    return note


# ------------------------------------------------------------ the routes (server.py: POST /api/projects/{id}/<action>)
ROUTES = ("who", "finish", "style_note")


def handle(jobs, jid, act, body):
    """POST /api/projects/{id}/who {"pages": {page: kind}} | {"every": kind}; …/finish {}; …/style_note {"style_note"}.
    -> the answer. Refusals raise: ValueError (400), jobs.Busy (409 busy), FileNotFoundError (404)."""
    jobs.read(jid)   # the project exists (raises otherwise)
    if act == "who":
        if any(k not in ("pages", "every") for k in body):
            raise ValueError("send pages ({page: app, agent or me}) or every (app, agent or me)")
        return set_who(jobs, jid, body.get("pages"), body.get("every"))
    if act == "finish":
        if body:
            raise ValueError("send an empty object")
        return finish(jobs, jid)
    if act == "style_note":
        if any(k != "style_note" for k in body) or "style_note" not in body:
            raise ValueError(f"send style_note: a text of at most {STYLE_MAX} characters (\"\" clears it)")
        return {"style_note": set_style_note(jobs, jid, body["style_note"])}
    raise ValueError("unknown action")


def _busy():
    from .jobs import Busy   # late: jobs imports this module
    return Busy(NOT_NOW)


def _active():
    from .jobs import STATES_ACTIVE   # late: jobs imports this module
    return STATES_ACTIVE


def _write_json(path, obj):
    from .jobs import _write   # late: jobs imports this module
    _write(path, obj)
