# SPDX-License-Identifier: AGPL-3.0-only
"""letter_write: lines lettered by the user's AI agent — `Jobs.letter`, and the page's own edits of such lines.

`letter(jobs, jid, pages, …)` is the write behind `POST /api/projects/{id}/letter`, MCP `letter_lines` and the hosted
`letter` task field. Body: `pages` = [{"page", "lines": [{"id", "tr"?, "was"?, "lettering"?}]}]:
  - `tr`        a new translation set in the same step (1 … 2000 characters; optional);
  - `was`       the line's translation as the caller saw it (another text now = the line is skipped, never overwritten);
  - `lettering` {"spec": {…}} | {"svg": "<svg …>"} (transapp/line_looks) | "app" (this app's letterer, chosen for this
                line) | null (the line's own lettering removed: this app letters it). Left out: only `tr` changes.
In this order (as Jobs.edit_many): everything is checked first, and one bad lettering refuses the whole call with nothing
written (LetterRefused: code "bad_arguments", or "not_available" for an SVG where none can be drawn) -> per page, under its
history lock, the lines written and ONE history step ("letter" when only looks changed, else "edit") -> job["redo"] gets
{"page", "what": "letter"} -> the pages lettered (up to SYNC_PAGES inside the call, more by the project's run).
Skipped lines ([{"page", "line", "why"}]): kept, changed, same, page_waiting, page_hidden. A line waiting to be
translated again (☑ / 🈂 this line, the translator model not done) is lettered all the same and waits no more.
-> {"pages": [{"page", "lines", "step"}], "lines", "skipped", "clamped": [{"page", "line", "notes"}], "lettering"}.

`edit_look(…)`: the rules for a line's look when the page's 💾 Apply (Jobs._edit) changes the line (DESIGN_37 §4).
"""
import json
import math

from . import langs, line_looks, translate

LETTER_KEYS = ("id", "tr", "was", "lettering")
_ABSENT = object()


class LetterRefused(ValueError):
    """A lettering call refused before anything was written: `code` = "bad_arguments" | "not_available"."""

    def __init__(self, msg, code="bad_arguments"):
        super().__init__(msg)
        self.code = code


def _shape(pages, many_pages, many_units, tr_max):
    """`pages` checked for shape and limits (nothing read from the project) -> [{"page", "lines": [(id as text, tr or
    None, was or None, lettering or _ABSENT)]}]. LetterRefused when it is malformed."""
    bad = "pages: a list of at most %d objects with page and lines" % many_pages
    if not isinstance(pages, list) or not pages or len(pages) > many_pages:
        raise LetterRefused(bad)
    try:
        n = len(json.dumps(pages, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError):
        raise LetterRefused("pages: plain JSON values only") from None
    if n > line_looks.CALL_BYTES:
        raise LetterRefused("the call is %d bytes, more than the %d allowed: send fewer lines at a time"
                            % (n, line_looks.CALL_BYTES))
    out, seen = [], set()
    for item in pages:
        if not isinstance(item, dict) or set(item) != {"page", "lines"} or not isinstance(item["page"], str):
            raise LetterRefused(bad)
        if item["page"] in seen:
            raise LetterRefused("pages: each page once")
        seen.add(item["page"])
        lines = item["lines"]
        if not isinstance(lines, list) or not 1 <= len(lines) <= many_units:
            raise LetterRefused("lines: a list of 1 to %d lines" % many_units)
        got, ids = [], set()
        for u in lines:
            if not isinstance(u, dict) or isinstance(u.get("id"), (bool, float)):
                raise LetterRefused("lines: objects with an id")
            try:
                k = str(int(u["id"]))
            except (KeyError, TypeError, ValueError):
                raise LetterRefused("lines: objects with an id") from None
            if any(x not in LETTER_KEYS for x in u):
                raise LetterRefused("lines: only id, tr, was and lettering")
            if k in ids:
                raise LetterRefused("lines: each line once")
            ids.add(k)
            was = u.get("was")
            if not (was is None or isinstance(was, str)):
                raise LetterRefused("line %s: was is the translation as you saw it (text) or left out" % k)
            new = u.get("tr")
            if new is not None:
                if not isinstance(new, str) or not new.strip():
                    raise LetterRefused("line %s: tr is the new translation (text, not blank) or left out" % k)
                if len(new) > tr_max:
                    raise LetterRefused("line %s: the text is longer than %d characters" % (k, tr_max))
                try:
                    new.encode("utf-8")
                except UnicodeEncodeError:
                    raise LetterRefused("line %s: the text holds a broken character" % k) from None
            lettering = u["lettering"] if "lettering" in u else _ABSENT
            if new is None and lettering is _ABSENT:
                raise LetterRefused("line %s: give lettering (and / or tr)" % k)
            got.append((k, new, was, lettering))
        out.append({"page": item["page"], "lines": got})
    return out


def letter(jobs, jid, pages, who="agent", sync=None, svg_ok=None):
    """See the module text. `svg_ok`: True / False = SVG letterings taken or refused (not_available); None = the
    switch with its strict default (svg_switch(cfg, local=False): off unless [agent] letter_svg = true)."""
    from . import jobs as J
    who = who if who in line_looks.WHO else "agent"
    jobs.read(jid)                                        # the project exists (raises otherwise)
    plan = _shape(pages, J.MANY_PAGES, J.MANY_UNITS, J.TR_MAX)
    known = set(jobs.pages(jid))
    if any(item["page"] not in known for item in plan):
        raise LetterRefused("no such page in this project")
    if svg_ok is None:
        svg_ok = svg_switch(getattr(jobs, "cfg", None), local=False)
    h = jobs.hist(jid)
    with jobs._page_job(jid):
        job = jobs.read(jid)
        opts = job.get("options") or {}
        _src, dst = J.pair(opts)
        hides = J._hidden_of(job)
        waits, made = set(), {}
        # ---- 1. every lettering checked against the line it letters, before anything is written
        for item in plan:
            page = item["page"]
            if page in hides:
                continue
            pend = jobs._pending(jid, page, job, {})
            tr = J._read(jobs.path(jid, "trans", page + ".json"))
            if (pend and not jobs._model_done(jid, page, pend)) or jobs._step_waits(h, page) or not isinstance(tr, dict):
                waits.add(page)
                continue
            lay = J._read(jobs.path(jid, "layout", page + ".json")) or {}
            W, H = lay.get("w"), lay.get("h")
            lunits = {str(u.get("id")): u for u in lay.get("units") or []}
            units = tr.get("units") or {}
            budget = {k: e["look"] for k, e in units.items() if isinstance(e, dict) and isinstance(e.get("look"), dict)}
            after = dict(units)   # (the page's lines with their new texts)
            for k, new, was, lettering in item["lines"]:
                if k not in lunits:
                    raise LetterRefused("page %s: no line %s" % (page, k))
                e = units.get(k) if isinstance(units.get(k), dict) else {}
                stored_raw = translate.tr_of(e)
                if _skip_why(e, lunits[k], opts, was, stored_raw):
                    continue
                new = _new_text(new, stored_raw)
                if new is not None:
                    after[k] = {**e, "tr": new}
                if lettering is _ABSENT:
                    if new is not None:
                        budget.pop(k, None)
                    continue
                if lettering is None:
                    made[(page, k)] = None
                    budget.pop(k, None)
                    continue
                text_raw = new if new is not None else stored_raw
                text = translate.strip_tag(text_raw).strip()
                if not text:
                    raise LetterRefused("page %s, line %s: the line has no translation to letter (give tr)" % (page, k))
                if not W or not H:
                    raise LetterRefused("page %s: the page has not been read yet" % page)
                try:
                    look, clamps = line_looks.make(lettering, W, H, dst, text, text_raw, by=who, svg_ok=svg_ok)
                except line_looks.Refused as ex:
                    raise LetterRefused("page %s, line %s: %s" % (page, k, ex), ex.code) from None
                made[(page, k)] = (look, clamps)
                budget[k] = look
            try:
                J._page_holds(lay, {"units": after}, lay, tr)
            except ValueError as ex:
                raise LetterRefused("page %s, %s" % (page, ex)) from None
            used = sum(line_looks.size_of(v) for v in budget.values())
            if used > line_looks.PAGE_BYTES:
                raise LetterRefused("page %s: its lines' own letterings would take %d bytes, more than the %d a page may "
                                    "hold: use specs, or simpler drawings" % (page, used, line_looks.PAGE_BYTES))
        # ---- 2. per page: the lines written, one history step
        done_pages, skipped, clamped = [], [], []
        try:
            for item in plan:
                page = item["page"]
                if page in waits or page in hides:
                    why = "page_hidden" if page in hides else "page_waiting"
                    skipped += [{"page": page, "line": int(k), "why": why} for k, _n, _w, _l in item["lines"]]
                    continue
                n, step, skip, ids = _letter_page(jobs, h, jid, page, item["lines"], made, who, opts)
                skipped += skip
                if n:
                    done_pages.append({"page": page, "lines": n, "step": step})
                    for k in ids:
                        m = made.get((page, str(k)))   # ((look, clamps), or None for a removed look)
                        if m and m[1]:
                            clamped.append({"page": page, "line": k, "notes": m[1]})
        finally:
            changed = [d["page"] for d in done_pages]
            if changed:
                redo = [r for r in jobs.read(jid).get("redo") or []
                        if not (isinstance(r, dict) and r.get("what") == "letter" and r.get("page") in changed)]
                redo = jobs._line_redo_done(jid, changed, {"redo": redo})["redo"]   # (pages whose waiting lines are in)
                jobs._set(jid, redo=redo + [{"page": p, "what": "letter"} for p in changed])
        lettering = "none"
        if changed:
            held = job.get("state") in ("stopped", "failed")
            if sync is True or held or (sync is None and len(changed) <= J.SYNC_PAGES):
                jobs._letter_now(jid, changed, h)
                lettering = "done"
            else:
                jobs.resume(jid)
                lettering = "queued"
    return {"pages": done_pages, "lines": sum(p["lines"] for p in done_pages), "skipped": skipped, "clamped": clamped,
            "lettering": lettering}


def _skip_why(e, lunit, opts, was, stored_raw):
    # (a line waiting to be translated again is lettered all the same: the agent's lettering answers it, and the line
    # waits for the translator model no more, _letter_page)
    if e.get("keep", translate.keep_default(lunit, opts)):
        return "kept"
    if was is not None and was != translate.strip_tag(stored_raw):
        return "changed"
    return ""


def _same_look(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    return {k: v for k, v in a.items() if k != "t"} == {k: v for k, v in b.items() if k != "t"}


def _letter_page(jobs, h, jid, page, lines, made, who, opts):
    """One page of a lettering call -> (lines changed, the step's id or None, the skipped lines, the changed ids). An
    agent's changed lines that are ☑ marked are done (Jobs._marks_agent, under the page's lock, with the
    page's trans units before the call for "Undo this change"), as Jobs.edit and Jobs.edit_many do it."""
    from . import jobs as J
    lp, tp = jobs.path(jid, "layout", page + ".json"), jobs.path(jid, "trans", page + ".json")
    with h.lock(page):
        jobs._hist_base(h, page)
        jobs._hist_catch_up(h, jid, page, jobs.read(jid))
        before = h.text_state(page)
        lunits = {str(u.get("id")): u for u in (J._read(lp) or {}).get("units", [])}
        tr = J._read(tp) or {"units": {}, "names": {}}
        tr.setdefault("units", {})
        n, skipped, ids = 0, [], []
        for k, new, was, lettering in lines:
            e = tr["units"].get(k)
            if not isinstance(e, dict):
                e = {"src": lunits[k].get("src", ""), "tr": ""}
            stored_raw = translate.tr_of(e)
            why = _skip_why(e, lunits[k], opts, was, stored_raw)
            new = _new_text(new, stored_raw)
            m = made.get((page, k), _ABSENT)
            text_raw = new if new is not None else stored_raw
            if not why and m not in (_ABSENT, None) and m[0].get("for") != text_raw:
                why = "changed"                                  # (cannot happen inside one page job; kept as a guard)
            if not why:
                hit = False
                if new is not None:
                    new_text(e)
                    e["tr"] = new
                    e.pop("ko", None)
                    e.pop("faults", None)                        # (as a hand edit: the model's marks were about its answer)
                    hit = True
                    if m is _ABSENT and (e.get("look") or {}).get("by") != "model":   # (one this app planned: new_text)
                        e.pop("look", None)                      # a new text without a lettering: the old look is dropped
                if m is None:
                    if "look" in e:
                        e.pop("look")
                        hit = True
                elif m is not _ABSENT and not _same_look(e.get("look"), m[0]):
                    e["look"] = m[0]
                    if line_looks.kind(m[0]) == "spec":
                        e.pop("scale", None)                     # its numbers say the size: 100 % = as it was made
                    hit = True
                if hit:
                    if e.pop("redo", None):                      # a waiting line: lettered now, it waits no more
                        e.pop("hint", None)
                    tr["units"][k] = e
                    n += 1
                    ids.append(int(k))
                    continue
                why = "same"
            skipped.append({"page": page, "line": int(k), "why": why})
        step = None
        if n:
            J._write(tp, tr)
            what = J._edit_kind(before, h.text_state(page)) or ("letter", n)
            step = jobs._hist_record(h, page, who, what[0], ["text"], what[1])
            if who == "agent":   # ☑ the marked lines among those the agent changed are done (never raises)
                jobs._marks_agent(jid, page, ids, (before.get("trans") or {}).get("units") or {})
        return n, (step or {}).get("id"), skipped, ids


def svg_switch(cfg, local):
    """Whether SVG letterings are taken: config [agent] letter_svg — a real true = on, a real false = off, left out =
    `local` (the local app's own route: on; the hosted job's door, headless Session.letter: off). On only where this
    machine can draw them (letter_spec.svg_available)."""
    s = (cfg or {}).get("agent")
    v = s.get("letter_svg") if isinstance(s, dict) else None
    if v is not True and (v is False or not local):
        return False
    try:
        from .worker import letter_spec
        return bool(letter_spec.svg_available()[0])
    except Exception:  # noqa: BLE001 - no drawing library: no SVG
        return False


def _new_text(new, stored_raw):
    """A sent `tr` that is the stored line as the project detail shows it (tags left out) is no new text."""
    if new is None or new == stored_raw or new == translate.strip_tag(stored_raw):
        return None
    return new


# ---------------------------------------------------------------- the project detail's part (Jobs.detail)
def detail_parts(lay, facts_file):
    """What the project detail adds to each line for the agent's lettering -> a function (layout unit, trans
    entry) -> {"lettering": "agent" | "app_by_agent" | "stale", "look": line_looks.public (no SVG text), "facts": the
    source lettering's facts (out/<page>_facts.json, when written for this very line: same bbox), "balloon": [x0, y0, x1,
    y1] of the line's balloon}, each key only when there is something to say."""
    bubbles = (lay or {}).get("bubbles") or []
    lines = facts_file.get("lines") if isinstance(facts_file, dict) else None
    lines = lines if isinstance(lines, dict) else {}

    def parts(u, e):
        out = {}
        st = line_looks.state(e)
        if st:
            out["lettering"] = st
            out["look"] = line_looks.public(e)
        f = lines.get(str(u.get("id")))
        bbox = u.get("bbox")
        if isinstance(f, dict) and isinstance(bbox, list) and len(bbox) == 4 \
                and f.get("bbox") == [int(round(v)) for v in bbox]:
            out["facts"] = {k: v for k, v in f.items() if k != "bbox"}
        b = u.get("bubble")
        if isinstance(b, int) and not isinstance(b, bool) and 0 <= b < len(bubbles) and isinstance(bubbles[b], dict):
            bb = bubbles[b].get("bbox")
            if isinstance(bb, list) and len(bb) == 4:
                out["balloon"] = [int(round(v)) for v in bb]
        return out
    return parts


# ---------------------------------------------------------------- 💾 Apply (Jobs._edit) and a line's look
def new_text(e, u=None):
    """The text of the line `e` (its trans entry) is about to change (`u`: with these fields beside it): a lettering this app
    planned for the text it has stays beside the line, out of date, and a caption is lettered in it (worker/caption.again).
    When the line has a size, a font or a text frame of its own then, these belong to that lettering: its `for` is emptied to
    say so, for a line can also have got them later, on this app's plain letters, and then it keeps those."""
    look = e.get("look")
    if line_looks.kind(look) == "spec" and look.get("by") == "model" and look.get("for") in ("", translate.tr_of(e)) \
            and any((u or {}).get(k, e.get(k)) not in (None, "", 0) for k in ("scale", "font", "box")):
        e["look"] = dict(look, **{"for": ""})


def edit_look(e, u, W, H, dst, last_area, who="user", proj_font=None, made=None):
    """The page's 💾 Apply of one line `u` (its fields as Jobs._edit takes them) and the line's stored look, in `e` (its
    trans entry, changed in place) — called BEFORE _edit applies the other fields. DESIGN_37 §4:
      - `look` in u: null = the look removed (this app letters the line); "app" = this app's letterer chosen for the
        line; {"spec"} = a lettering of the line's (new) translation, checked as letter() checks it (an SVG lettering
        only through the letter call); {"restore": the look as the detail gave it} = ☑ the hosted "Undo this
        change" puts a spec / "this app's letterer" look back exactly, its by, t and off kept (line_looks.restore);
      - a new `tr` without `look`: the look is dropped (it was made for the old text), but one this app planned stays beside
        the line, with a new size or font in it, out of date (new_text); the same text sent back (as the page shows it, tags
        left out) keeps it;
      - `keep` true: dropped; `scale` / `font` changed: a spec stays and changes only in that (_restyle), an SVG is
        dropped; `dir` changed: both are dropped (that asks for this app's lettering); "this app's letterer" stays; the
        same values sent back change nothing (but a font named that a spec does not stand in is a change); a new spec
        starts at 100 %: an older `scale` of the line goes;
      - `box`: the line's own frame sent back unchanged changes nothing; a frame of the same size as where the letters
        are (`last_area`: the fit report's area) moves an own lettering by the drag (its `off`) and is not stored as a
        frame; another box drops the look (the frame is kept).
    `made` = the lettering such a caption was drawn in last (its report): its size, font and place go on from there, as those
    of a stored look; in a frame of its own it is lettered anew.
    -> (the fields of u to apply as usual: u, or a copy without `look`, or without `box` / `px` when the drag moved the
        look, or with the `scale` the lettering could take; dropped: 1 when a look was dropped by the rule, else 0).
    Raises LetterRefused for a bad `look`."""
    look = e.get("look")
    k = line_looks.kind(look)
    stored_raw = translate.tr_of(e)
    fresh = k is not None and look.get("for") == stored_raw
    ours = k is None or look.get("by") == "model"
    if not (ours and not fresh and "look" not in u and line_looks.kind(made) == "spec" and made.get("for") == stored_raw):
        made = None
    if made:                               # (checked as any lettering that comes in: a report can come from a project file)
        try:
            made = line_looks.restore({"by": "model", "t": made.get("t"), "spec": made["spec"]}, W, H, dst,
                                      translate.strip_tag(stored_raw).strip(), stored_raw)
            look, k, fresh = made, "spec", True
        except (line_looks.Refused, TypeError, ValueError):
            made = None
    if "look" in u:
        rest = {x: v for x, v in u.items() if x != "look"}
        val = u["look"]
        if val is None:
            e.pop("look", None)
            return rest, 0
        text_raw = str(u["tr"]) if "tr" in u and u["tr"] is not None else stored_raw
        text = translate.strip_tag(text_raw).strip()
        if not text:
            raise LetterRefused("the line has no translation to letter")
        try:
            if isinstance(val, dict) and set(val) == {"restore"}:   # ☑ hosted "Undo this change": the look as it was
                e["look"] = line_looks.restore(val["restore"], W, H, dst, text, text_raw)
                return rest, 0
            new, _cl = line_looks.make(val, W, H, dst, text, text_raw, by=who, svg_ok=False)
        except line_looks.Refused as ex:
            extra = " (an SVG lettering goes through the letter call)" if ex.code == "not_available" else ""
            raise LetterRefused(str(ex) + extra, ex.code) from None
        e["look"] = new
        if line_looks.kind(new) == "spec":
            e.pop("scale", None)           # (as in _letter_page; a `scale` sent beside it is stored by _edit)
        return rest, 0
    if k is None:
        return u, 0
    own, asked = k in ("spec", "svg"), u
    new = {f for f in ("scale", "font", "dir") if own and f in u
           and _norm_field(f, u[f], proj_font) != _norm_field(f, e.get(f), proj_font)}
    if k == "spec" and u.get("font") and u["font"] != look["spec"].get("font"):
        new.add("font")                    # asked for by name, and the lettering stands in another one
    if "tr" in u:
        sent = str(u["tr"] or "")
        if sent != stored_raw:
            if fresh and sent == translate.strip_tag(stored_raw):   # the page's own copy: _edit stores it so
                e["look"] = dict(look, **{"for": sent})
                look = e["look"]
            elif fresh and k == "spec" and look.get("by") == "model" and "dir" not in new:
                had = "look" in e
                kept = _restyle(look, e, u, new, W, H, dst, proj_font) if new else None
                if new or not had or "box" in u and u["box"] != e.get("box"):   # (else the one it has: every text
                    e["look"] = kept[0] if kept else dict(look)               # starts from the same lettering)
                new_text(e, u)
                return u, int(had)
            else:
                e.pop("look", None)
                return u, 1
    if not fresh:
        if new and look.get("by") == "model" or "box" in u and u["box"] != e.get("box") and look.get("by") == "model":
            e.pop("look")                  # (this app's plain letters, as they are seen, get what is chosen for them)
        return u, 0
    if u.get("keep") is True and not e.get("keep"):
        e.pop("look", None)
        return u, 1
    framed = made and (u["box"] if "box" in u else e.get("box")) is not None
    if new:
        kept = _restyle(look, e, u, new, W, H, dst, proj_font) if k == "spec" and "dir" not in new else None
        if kept is None:
            e.pop("look", None)
            return u, 1
        e["look"], u = kept
        look = e["look"]
        if framed:
            e["look"] = dict(look, **{"for": ""})               # (out of date: lettered anew, in its frame)
    if own and "box" in u and u["box"] is not None:
        try:
            b = [float(v) for v in u["box"]]
        except (TypeError, ValueError):
            return u, 0                                        # (_edit refuses it with its own sentence)
        if len(b) != 4:
            return u, 0
        old = e.get("box")
        if isinstance(old, (list, tuple)) and len(old) == 4 and all(abs(p - q) <= 0.5 for p, q in zip(b, old)):
            return u, 0
        a = last_area if isinstance(last_area, (list, tuple)) and len(last_area) == 4 else None
        if a is not None and abs((b[2] - b[0]) - (a[2] - a[0])) <= 1 and abs((b[3] - b[1]) - (a[3] - a[1])) <= 1:
            if new or not made or b != [float(v) for v in a]:
                e["look"] = line_looks.shifted(look, b[0] - a[0], b[1] - a[1])
            return {x: v for x, v in u.items() if x not in ("box", "px")}, 0
        if made:
            e["look"] = dict(look, **{"for": ""})
            return u, 0
        e.pop("look", None)
        return asked, 1                                        # (this app letters the line: at the size asked for)
    return u, 0


def _restyle(look, e, u, new, W, H, dst, proj_font):
    """A spec look with the line's new size or font (`new`: which of the two) and nothing else changed: its lengths x the
    new size / the size before (100 % = as it was made), the font as it is, without a bold of its own. -> (the look, u
    with the `scale` really reached: less where a length or a corner has no room), or None: it cannot be kept."""
    spec = dict(look["spec"])
    if "font" in new:
        spec.update(font=str(u["font"] or "") or proj_font or langs.default_font(dst), weight=2)
    if "scale" in new:
        was, want = (_norm_field("scale", v) or 1.0 for v in (e.get("scale"), u["scale"]))
        got = line_looks.sized(spec, want / was, W, H)[1] * was
        if abs(got - want) > 1e-6:         # whole per cents, on the side that has room
            want = (math.floor if want > was else math.ceil)(round(got * 100, 4)) / 100
            u = dict(u, scale=want)
        spec = line_looks.sized(spec, want / was, W, H)[0]
    try:
        spec, clamps = line_looks.check_spec(spec, W, H, dst, translate.strip_tag(look["for"]).strip())
    except line_looks.Refused:             # (a font key this project's language does not have: _edit refuses it itself)
        return None
    return None if clamps else (dict(look, spec=spec), u)


def _norm_field(f, v, proj_font=None):
    """A line's scale / font / dir as _edit stores it (the automatic choice = None)."""
    if f == "scale":
        try:
            s = float(v or 0)
        except (TypeError, ValueError, OverflowError):
            return None
        if s != s:
            return None
        return None if not s or abs(s - 1) <= 0.01 else round(min(2.0, max(0.6, s)), 2)
    s = str(v or "")
    if f == "font" and s == (proj_font or ""):
        return None
    return s or None
