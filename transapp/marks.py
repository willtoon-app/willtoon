# SPDX-License-Identifier: AGPL-3.0-only
"""Marked lines: the lines a person ticked in "Lines on this page" to have them done again, each with an optional
comment, by one of two doers: the person's own AI agent (through the MCP tools list_marked_lines / reply_to_mark) or
this app's translator ("Redo with this app": the comment goes along as a hint about the wording).

One file per project, <project folder>/marks.json:

    {"v": 1, "rev": 12, "seq": 31,
     "pages": {"003": {"note": "a comment for the whole page (optional)",
                       "lines": {"3": {"state": "waiting", "note": "...", "t": 1796668000, "seq": 7,
                                       "at": [50, 368, 262, 502]},
                                 "2": {"state": "done", "by": "agent", "note": "...", "t": ..., "seq": 9, "at": [...],
                                       "done_t": ..., "done_step": "s0004", "reply": "...", "reply_t": ...,
                                       "was": {"tr": "..."}, "got": {"tr": "..."}, "seen": false}},
                       "ok": [[120, 40, 260, 96]]}}}

`ok` (optional) = the page's leftover spots the person called "Not a miss" (web/missed.js): the boxes the leftover check
found that are meant to stay as they are (a sound effect kept on purpose, a sign). A spot of the check's answer whose box
overlaps one of them (IoU >= 0.5) is not shown or counted again, on any device; a new answer (the page lettered again)
is matched the same way. At most OK_MAX a page, the newest kept. Undo (`left_ok_undo`, the toast's Undo) takes the
boxes overlapping the given one away again, so the spot is shown and counted again.

A mark is `waiting` until its doer changes the line (`done`) or answers without a change (`answered`). A finished mark
stays as a record (the comment and the answer show under the line) until the person removes it or ticks the line again.
Rules of the store:
  * a mark is made and removed only by the person (ops set / clear / remove / ...); the agent may only `reply`;
  * `at` is the line's box when it was ticked: a page read again can number its lines anew, so a mark whose line is
    gone, or whose box no longer overlaps `at` (IoU < 0.5), is dropped when the marks are next read (guard);
  * `was` / `got` are the line's own fields before / after the change, its own lettering (`look`) included:
    "Undo this change" puts `was` back (a look that was not there is removed), and asks first when the line no longer
    equals `got`; the doer's next change of a line leaves `was` as it is, unless the person changed the line in between:
    then `was` is what they made of it; a look larger than LOOK_KEEP is kept only as a fingerprint, so its undo is
    refused (look_not_kept) and the page's own Undo is the way back;
  * marks are not page history: an undo of the change leaves the mark done;
  * a missing or broken file is "no marks", never an error for the page; every write is atomic (temp file + replace)
    under one lock per project.
The comment and the reply are plain text (NFC, control characters removed), shown by the page with textContent only.
"""
import contextlib
import hashlib
import json
import math
import os
import threading
import time
import unicodedata

from . import draw

VERSION = 1
FILE = "marks.json"
STATES = ("waiting", "done", "answered")
DOERS = ("agent", "app")
NOTE_MAX = 500            # a comment (per line, or for the page)
REPLY_MAX = 1000          # the agent's answer
TR_MAX = 2000             # a line's text in was / got (jobs.TR_MAX)
MARKS_MAX = 3000          # per project
FINISHED_MAX = 500        # finished records kept; the oldest go first
FINISHED_AGE = 30 * 86400
OPS_MAX = 600             # in one request (a page tick = one op per line)
IOU_MIN = 0.5
LINE_MAX = 100000
USER_OPS = ("set", "clear", "page_note", "remove", "clear_finished", "seen", "keep", "keep_all", "left_ok", "left_ok_undo")
OK_MAX = 60               # "Not a miss" spots kept a page (the hosted detail carries at most 30 spots a page)
AGENT_OPS = ("reply",)
# what this app answers when its redo changed nothing (the page has the words: mk.app.<code>)
APP_CODES = ("same", "kept", "no_source", "failed")
LINE_KEYS = ("tr", "keep", "scale", "font", "dir", "box", "px", "look")
LOOK_KEEP = 16 * 1024     # one line's own lettering kept whole in was / got (compact JSON, UTF-8); a larger one: its fingerprint

_locks = draw.Locks()


class MarkError(ValueError):
    def __init__(self, code, msg, status=400):
        super().__init__(msg)
        self.code, self.status = code, status


def _lock(project_dir):
    return _locks(os.path.realpath(project_dir))


def path(project_dir):
    return os.path.join(project_dir, FILE)


def check_page(page):
    try:
        return draw.check_page(page)
    except draw.DrawError:
        raise MarkError("no_page", "no such page in this project", 404) from None


def line_key(line):
    """A line id as the store's key ("3"); anything but a whole number from 0 to LINE_MAX is refused."""
    if isinstance(line, bool) or not isinstance(line, (int, str)):
        raise MarkError("bad_input", "line: a whole number")
    try:
        n = int(line)
    except ValueError:
        raise MarkError("bad_input", "line: a whole number") from None
    if not 0 <= n <= LINE_MAX or (isinstance(line, str) and line != str(n)):
        raise MarkError("bad_input", "line: a whole number")
    return str(n)


def clean_text(text, most, what="note"):
    """Plain text as stored: NFC, line ends as one "\\n", every other control character and the direction overrides
    removed, outer blanks cut. Longer than `most` is refused, not cut."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise MarkError("bad_input", f"{what}: text")
    if len(text) > most * 4:
        raise MarkError("too_long", f"{what}: at most {most} characters")
    t = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))
    t = "".join(c for c in t if c == "\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn")
                or c in "‍‌")   # (joiners stay: Korean / emoji sequences need them)
    t = "\n".join(s.rstrip() for s in t.split("\n")).strip()
    if len(t) > most:
        raise MarkError("too_long", f"{what}: at most {most} characters")
    return t


def clean_hint(text):
    """A comment as it goes to this app's translator with a line to translate again (the edit's `hint`): the same
    cleaning as a comment, on one line; "" for nothing. Too long or not text: MarkError."""
    return " ".join(clean_text(text, NOTE_MAX, "hint").split())


def _box(v):
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or abs(x) > 1e7:
            return None
        out.append(int(round(x)))
    return out if out[0] < out[2] and out[1] < out[3] else None


def iou(a, b):
    a, b = _box(a), _box(b)
    if not a or not b:
        return 0.0
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / float((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def line_fields(entry):
    """The fields of one trans unit that an edit can set, as stored (the automatic choices left out): what "Undo this
    change" puts back and compares."""
    e = entry if isinstance(entry, dict) else {}
    out = {"tr": str(e.get("tr", e.get("ko", "")) or "")[:TR_MAX]}
    if isinstance(e.get("keep"), bool):
        out["keep"] = e["keep"]
    s = e.get("scale")
    if isinstance(s, (int, float)) and not isinstance(s, bool) and math.isfinite(s) and s:
        out["scale"] = round(float(s), 2)
    if isinstance(e.get("font"), str) and e["font"]:
        out["font"] = e["font"][:80]
    if e.get("dir") in ("v", "h"):
        out["dir"] = e["dir"]
    b = _box(e.get("box"))
    if b:
        out["box"] = b
        px = e.get("px")
        if isinstance(px, int) and not isinstance(px, bool) and 9 <= px <= 400:
            out["px"] = px
    lk = look_copy(e.get("look"))
    if lk is not None:
        out["look"] = lk
    return out


def look_copy(look):
    """A line's own lettering (`look` in its trans unit: the agent's, this app's model's or the person's) as a
    mark keeps it in was / got: a copy of the stored record, whatever its form (a JSON object of at most LOOK_KEEP
    bytes), or for a larger one only its fingerprint {"sha", "n"}: enough to see that it changed, not to put it back
    (look_kept). None: the line has no look."""
    if not isinstance(look, dict):
        return None
    if look_kept(look) is False:   # a fingerprint already (a stored was / got read back)
        return {"sha": look["sha"], "n": look["n"]}
    try:
        raw = json.dumps(look, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return None
    b = raw.encode("utf-8")
    if len(b) > LOOK_KEEP:
        return {"sha": hashlib.sha256(b).hexdigest()[:32], "n": len(b)}
    return json.loads(raw)


def look_kept(look):
    """True: a look kept whole (look_copy), False: only its fingerprint, None: no look."""
    if not isinstance(look, dict):
        return None
    return not (set(look) == {"sha", "n"} and isinstance(look.get("sha"), str) and isinstance(look.get("n"), int))


def _fields_ok(v):
    return isinstance(v, dict) and line_fields(v) == v


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v < 1e12


def _clean_mark(m):
    """One stored mark, checked field by field; None = not a mark (left out of the set that is read)."""
    if not isinstance(m, dict) or m.get("state") not in STATES or not _num(m.get("t")):
        return None
    out = {"state": m["state"], "t": m["t"], "seq": int(m["seq"]) if _num(m.get("seq")) else 0}
    try:
        out["note"] = clean_text(m.get("note"), NOTE_MAX)
        if m.get("reply"):
            out["reply"] = clean_text(m["reply"], REPLY_MAX, "reply")
    except MarkError:
        return None
    at = _box(m.get("at"))
    if at:
        out["at"] = at
    if "reply" in out and _num(m.get("reply_t")):
        out["reply_t"] = m["reply_t"]
    if m.get("code") in APP_CODES:
        out["code"] = m["code"]
    if m.get("by") in DOERS:
        out["by"] = m["by"]
    if out["state"] == "waiting":
        if m.get("queued") == "app":
            out["queued"] = "app"
            if _fields_ok(m.get("was")):
                out["was"] = m["was"]
        return out
    if _num(m.get("done_t")):
        out["done_t"] = m["done_t"]
    if isinstance(m.get("done_step"), str) and len(m["done_step"]) <= 16:
        out["done_step"] = m["done_step"]
    for k in ("was", "got"):
        if _fields_ok(m.get(k)):
            out[k] = m[k]
    for k in ("seen", "kept", "undone"):
        if m.get(k) is True:
            out[k] = True
    return out


def empty():
    return {"v": VERSION, "rev": 0, "seq": 0, "pages": {}}


def clean(data):
    """The set as it may be used: anything that is not a well-formed mark is left out (never an error)."""
    out = empty()
    if not isinstance(data, dict) or data.get("v") != VERSION or not isinstance(data.get("pages"), dict):
        return out
    out["rev"] = int(data["rev"]) if _num(data.get("rev")) else 0
    top = int(data["seq"]) if _num(data.get("seq")) else 0
    n = 0
    for page, pd in data["pages"].items():
        try:
            check_page(page)
        except MarkError:
            continue
        if not isinstance(pd, dict):
            continue
        entry = {"lines": {}}
        try:
            note = clean_text(pd.get("note"), NOTE_MAX)
        except MarkError:
            note = ""
        if note:
            entry["note"] = note
        ok = _clean_ok(pd.get("ok"))
        if ok:
            entry["ok"] = ok
        for k, m in (pd.get("lines") or {}).items() if isinstance(pd.get("lines"), dict) else ():
            try:
                k = line_key(k)
            except MarkError:
                continue
            m = _clean_mark(m)
            if m is None or n >= MARKS_MAX:
                continue
            entry["lines"][k] = m
            top = max(top, m["seq"])
            n += 1
        if entry["lines"] or "note" in entry or "ok" in entry:
            out["pages"][page] = entry
    out["seq"] = top
    return out


def _empty_page(pd):
    """A page entry with nothing left in it (no mark, no comment, no "Not a miss" spot) goes."""
    return not pd["lines"] and not pd.get("note") and not pd.get("ok")


def _clean_ok(v):
    """A page's "Not a miss" boxes as they may be used: well-formed boxes only, at most OK_MAX (the newest)."""
    out = [b for b in (_box(x) for x in v) if b] if isinstance(v, list) else []
    return out[-OK_MAX:]


def _read(project_dir):
    try:
        with open(path(project_dir), encoding="utf-8") as f:
            return clean(json.load(f))
    except (OSError, ValueError, RecursionError):
        return empty()


def _write(project_dir, data):
    p = path(project_dir)
    if not data["pages"] and not os.path.exists(p):
        return
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def load(project_dir):
    """The project's marks (a clean copy; no marks = the empty set)."""
    return _read(project_dir)


def count(data, state="waiting"):
    return sum(1 for pd in data["pages"].values() for m in pd["lines"].values() if m["state"] == state)


def _finished_time(m):
    return m.get("done_t") or m.get("reply_t") or m["t"]


def _trim(data, now):
    """Finished records older than FINISHED_AGE, or beyond FINISHED_MAX (the oldest first), go; pages left empty go."""
    fin = [(_finished_time(m), page, k) for page, pd in data["pages"].items() for k, m in pd["lines"].items()
           if m["state"] != "waiting"]
    fin.sort()
    drop = [x for x in fin if now - x[0] > FINISHED_AGE]
    rest = [x for x in fin if now - x[0] <= FINISHED_AGE]
    drop += rest[:max(0, len(rest) - FINISHED_MAX)]
    for _t, page, k in drop:
        data["pages"][page]["lines"].pop(k, None)
    for page in [p for p, pd in data["pages"].items() if _empty_page(pd)]:
        del data["pages"][page]
    return bool(drop)


def _save(project_dir, data, now):
    _trim(data, now)
    data["rev"] += 1
    _write(project_dir, data)
    return data


def _page(data, page, make=False):
    pd = data["pages"].get(page)
    if pd is None and make:
        pd = data["pages"][page] = {"lines": {}}
    return pd


def _mark(data, page, k):
    return ((data["pages"].get(page) or {}).get("lines") or {}).get(k)


def _next_seq(data):
    data["seq"] += 1
    return data["seq"]


def apply(project_dir, ops, who="user", lines=None, now=None):
    """The person's (or, for `reply`, the agent's) changes, all or none. ops: a list of
        {"op": "set", "page", "line", "note"?}      tick a line (a new waiting mark), or change a waiting mark's
                                                     comment; a finished mark becomes a new waiting one ("Tick again")
        {"op": "clear", "page", "line"}             untick (a waiting mark)
        {"op": "page_note", "page", "note"}         the page's comment ("" = none)
        {"op": "remove", "page", "line"}            remove a finished record
        {"op": "clear_finished", "page"?}           remove every finished record (of one page)
        {"op": "seen"}                              the finished marks were looked at (the panel was opened)
        {"op": "keep", "page", "line"}              "Keep" in the review list
        {"op": "keep_all"}                          "Keep all the rest"
        {"op": "left_ok", "page", "box"}            "Not a miss": a leftover spot (its box, page pixels) is not shown
                                                     or counted again (web/missed.js)
        {"op": "left_ok_undo", "page", "box"}       its Undo: the kept boxes overlapping it (IoU >= 0.5) go
        {"op": "reply", "page", "line", "text"}     the agent's answer (who = "agent" only)
    lines(page) -> {line key: {"bbox": [...], ...}} of the page as it is read now, or None when there is no such page
    (set needs it: a mark is made only on a line that exists). -> (the set, whether anything changed)."""
    if not isinstance(ops, list) or not ops or len(ops) > OPS_MAX:
        raise MarkError("bad_input", f"ops: a list of 1 to {OPS_MAX} changes")
    allowed = AGENT_OPS if who == "agent" else USER_OPS
    now = time.time() if now is None else now
    with _lock(project_dir):
        data = _read(project_dir)
        before = json.dumps(data, sort_keys=True)
        known = {}

        def page_lines(page):
            if page not in known:
                known[page] = lines(page) if lines else None
            if known[page] is None:
                raise MarkError("no_page", "no such page in this project", 404)
            return known[page]

        for op in ops:
            if not isinstance(op, dict) or not isinstance(op.get("op"), str):
                raise MarkError("bad_input", "ops: objects with an op")
            name = op["op"]
            if name not in USER_OPS + AGENT_OPS:
                raise MarkError("bad_input", f"unknown op: {name[:40]}")
            if name not in allowed:
                raise MarkError("not_allowed", "marks are made and removed by the person only; an agent answers with reply"
                                if who == "agent" else "reply is the agent's answer", 403)
            page = check_page(op["page"]) if "page" in op else None
            k = line_key(op["line"]) if "line" in op else None
            if name in ("set", "clear", "remove", "keep", "reply") and (page is None or k is None):
                raise MarkError("bad_input", f"{name}: page and line")
            if name == "set":
                box = (page_lines(page).get(k) or {}).get("bbox") if k in page_lines(page) else None
                if k not in page_lines(page):
                    raise MarkError("no_line", f"no line {k} on this page", 404)
                m = _mark(data, page, k)
                note = clean_text(op.get("note"), NOTE_MAX) if "note" in op else None
                if m and m["state"] == "waiting":
                    if note is not None and note != m["note"]:
                        m["note"], m["seq"] = note, _next_seq(data)
                    continue
                if count(data) >= MARKS_MAX:
                    raise MarkError("too_many", f"at most {MARKS_MAX} marked lines in a project", 409)
                new = {"state": "waiting", "note": note or "", "t": now, "seq": _next_seq(data)}
                if _box(box):
                    new["at"] = _box(box)
                _page(data, page, True)["lines"][k] = new
            elif name == "clear":
                m = _mark(data, page, k)
                if m and m["state"] == "waiting":
                    del data["pages"][page]["lines"][k]
            elif name == "page_note":
                if page is None:
                    raise MarkError("bad_input", "page_note: page")
                note = clean_text(op.get("note"), NOTE_MAX)
                if note:
                    page_lines(page)
                    _page(data, page, True)["note"] = note
                elif _page(data, page):
                    data["pages"][page].pop("note", None)
            elif name == "remove":
                m = _mark(data, page, k)
                if m and m["state"] != "waiting":
                    del data["pages"][page]["lines"][k]
            elif name == "clear_finished":
                for p, pd in data["pages"].items():
                    if page is None or p == page:
                        pd["lines"] = {x: m for x, m in pd["lines"].items() if m["state"] == "waiting"}
            elif name in ("seen", "keep_all"):
                for pd in data["pages"].values():
                    for m in pd["lines"].values():
                        if m["state"] != "waiting":
                            m["seen"] = True
                            if name == "keep_all" and m["state"] == "done":
                                m["kept"] = True
            elif name == "left_ok":
                b = _box(op.get("box"))
                if page is None or b is None:
                    raise MarkError("bad_input", "left_ok: page and box (four numbers, x0 < x1, y0 < y1)")
                page_lines(page)
                pd = _page(data, page, True)
                ok = pd.get("ok") or []
                if not any(iou(b, x) >= IOU_MIN for x in ok):
                    pd["ok"] = (ok + [b])[-OK_MAX:]
            elif name == "left_ok_undo":
                b = _box(op.get("box"))
                if page is None or b is None:
                    raise MarkError("bad_input", "left_ok_undo: page and box (four numbers, x0 < x1, y0 < y1)")
                pd = data["pages"].get(page)
                if pd and pd.get("ok"):
                    rest = [x for x in pd["ok"] if iou(b, x) < IOU_MIN]
                    if rest:
                        pd["ok"] = rest
                    else:
                        pd.pop("ok", None)
            elif name == "keep":
                m = _mark(data, page, k)
                if m and m["state"] != "waiting":
                    m["seen"] = m["kept"] = True
            elif name == "reply":
                text = clean_text(op.get("text"), REPLY_MAX, "text")
                if not text:
                    raise MarkError("bad_input", "text: the answer, 1 to 1000 characters")
                m = _mark(data, page, k)
                if not m:
                    raise MarkError("not_found", f"line {k} of page {page} is not marked", 404)
                m.update(reply=text, reply_t=now, seq=_next_seq(data))
                m.pop("code", None)
                if m["state"] == "waiting":
                    m.update(state="answered", by="agent")
                    m.pop("queued", None)
                    m.pop("was", None)
                m.pop("seen", None)
        for page in [p for p, pd in data["pages"].items() if _empty_page(pd)]:
            del data["pages"][page]
        if json.dumps(data, sort_keys=True) == before:
            return data, False
        return _save(project_dir, data, now), True


def guard(project_dir, lines, now=None):
    """The identity guard, run when the marks are read: a mark whose page or line is gone, or whose line's box no
    longer overlaps the box it was ticked at, is dropped; a mark that says "this app is redoing it" on a line that no
    longer waits for the translator is plain waiting again. lines(page) -> {line key: {"bbox", "pending"}} or None.
    -> (the set, whether anything changed)."""
    now = time.time() if now is None else now
    with _lock(project_dir):
        data = _read(project_dir)
        changed = False
        for page in list(data["pages"]):
            cur = lines(page)
            if cur is None:
                del data["pages"][page]
                changed = True
                continue
            pd = data["pages"][page]
            for k in list(pd["lines"]):
                m = pd["lines"][k]
                if k not in cur or ("at" in m and iou(m["at"], cur[k].get("bbox")) < IOU_MIN):
                    del pd["lines"][k]
                    changed = True
                elif m.get("queued") == "app" and not cur[k].get("pending"):
                    m.pop("queued", None)
                    m.pop("was", None)
                    changed = True
            if _empty_page(pd):
                del data["pages"][page]
        if not changed:
            return data, False
        return _save(project_dir, data, now), True


def _as_left(was, got, keep):
    """Does the line (`was`: its fields now, before the doer's next change) still read as the doer left it (`got`)? keep:
    whether it is kept as drawn when nobody chose (a stored choice that says the same is no change). Letters this app
    planned for the line itself (look "by": "model", art_plan.py) are nobody's change."""
    def own(f):
        f = dict(f, keep=f.get("keep", keep))
        if (f.get("look") or {}).get("by") == "model":
            del f["look"]
        return f
    return own(was) == own(got)


def _finish(m, by, now, was, got, step):
    m.update(state="done", by=by, done_t=now)
    for k in ("queued", "seen", "kept", "undone", "code"):
        m.pop(k, None)
    if by == "app":
        m.pop("reply", None)
        m.pop("reply_t", None)
    if step:
        m["done_step"] = step
    if was is not None:
        m["was"] = was
    else:
        m.pop("was", None)
    if got is not None:
        m["got"] = got
    else:
        m.pop("got", None)


def changed(project_dir, page, line_ids, by="agent", before=None, after=None, step=None, now=None, keeps=None):
    """`by` changed these lines of one page: each one that has a waiting (or answered) mark becomes done; a mark that
    is done already gets the newer change. Its first `was` stays (the line before the doer touched it at all) while only
    the doer changed the line; changed by the person since (it reads otherwise than the doer left it, _as_left), its
    `was` is what the person made of it: "Undo this change" goes back to their words, never past them (as on the hosted
    page: web/marks_cloud.js changedSet).
    keeps: {key: whether the line is kept as drawn when nobody chose} (left out: no line is).
    before / after: the page's trans units {key: unit} before and after the change (for `was` / `got`; without `before`
    there is no "Undo this change" for these marks). A line whose fields did not change stays as it is.
    -> the line keys that are done now by this call."""
    check_page(page)
    now = time.time() if now is None else now
    out = []
    with _lock(project_dir):
        data = _read(project_dir)
        pd = _page(data, page)
        if not pd:
            return out
        for line in line_ids:
            try:
                k = line_key(line)
            except MarkError:
                continue
            m = pd["lines"].get(k)
            if not m:
                continue
            was = line_fields(before.get(k)) if isinstance(before, dict) and k in before else None
            got = line_fields(after.get(k)) if isinstance(after, dict) and k in after else None
            if was is not None and got is not None and was == got:
                continue
            if m["state"] == "done" and not m.get("undone") and "was" in m \
                    and (was is None or "got" not in m or _as_left(was, m["got"], bool((keeps or {}).get(k)))):
                was = m["was"]
            elif m["state"] == "waiting" and m.get("queued") == "app" and "was" in m and was is None:
                was = m["was"]
            _finish(m, by, now, was, got, step)
            m["seq"] = _next_seq(data)
            out.append(k)
        if out:
            _save(project_dir, data, now)
    return out


def queue_app(project_dir, page, units, now=None):
    """"Redo with this app" took these waiting marks of one page: each is shown as being redone until the translator
    has answered. units: the page's trans units {key: unit} now (the `was` of each line). -> {key: comment} of the marks
    taken (a line's own comment, else the page's)."""
    check_page(page)
    now = time.time() if now is None else now
    out = {}
    with _lock(project_dir):
        data = _read(project_dir)
        pd = _page(data, page)
        if not pd:
            return out
        for k, m in pd["lines"].items():
            if m["state"] != "waiting" or m.get("queued"):
                continue
            m.update(queued="app", was=line_fields(units.get(k)), seq=_next_seq(data))
            out[k] = m["note"] or pd.get("note", "")
        if out:
            _save(project_dir, data, now)
    return out


def app_result(project_dir, page, results, after=None, step=None, now=None):
    """This app's answer to the marks it took (queue_app). results: {key: "changed" | one of APP_CODES}. A changed line
    is done (by "app"); "same" / "kept" / "no_source" = answered, with that code as the answer (the page has the words:
    this app changes wording only); "failed" = the mark waits again. -> the keys settled."""
    check_page(page)
    now = time.time() if now is None else now
    out = []
    with _lock(project_dir):
        data = _read(project_dir)
        pd = _page(data, page)
        if not pd:
            return out
        for line, res in results.items():
            try:
                k = line_key(line)
            except MarkError:
                continue
            m = pd["lines"].get(k)
            if not m or m["state"] != "waiting" or m.get("queued") != "app":
                continue   # (a line the person sent to the translator themselves keeps its mark as it is)
            if res == "changed":
                got = line_fields(after.get(k)) if isinstance(after, dict) and k in after else None
                _finish(m, "app", now, m.get("was"), got, step)
            elif res in APP_CODES and res != "failed":
                m.update(state="answered", by="app", code=res, reply_t=now)
                for x in ("queued", "was", "seen", "reply"):
                    m.pop(x, None)
            else:
                m.pop("queued", None)
                m.pop("was", None)
            m["seq"] = _next_seq(data)
            out.append(k)
        if out:
            _save(project_dir, data, now)
    return out


def undone(project_dir, page, line, now=None):
    """"Undo this change" put the line back: the mark stays done and says so (no second undo). -> the mark or None."""
    check_page(page)
    k = line_key(line)
    now = time.time() if now is None else now
    with _lock(project_dir):
        data = _read(project_dir)
        m = _mark(data, page, k)
        if not m or m["state"] != "done":
            return None
        m.update(undone=True, seen=True, seq=_next_seq(data))
        m.pop("kept", None)
        _save(project_dir, data, now)
        return m


def drop_page(project_dir, page):
    """The page was deleted: its marks and its comment go. -> whether there were any."""
    with _lock(project_dir):
        data = _read(project_dir)
        if page not in data["pages"]:
            return False
        del data["pages"][page]
        _save(project_dir, data, time.time())
        return True


class Marks:
    """The marks of the projects of one data folder, for jobs.py / server.py: `jobs.marks`.
    path(project_id, *parts) = the project's folder (Jobs.path); exists(project_id) = whether it is a project;
    notify(event, data) = the page's event stream ("marks", {"id", "rev"} after every change)."""

    def __init__(self, path, exists, notify=None):
        self._path, self._exists, self._notify = path, exists, notify
        self._taking, self._taking_lock = {}, threading.Lock()

    @contextlib.contextmanager
    def taking(self, project_id):
        """While "Redo with this app" hands a project's marks to the translator (Jobs.marks_redo): queue_app marks them
        "this app is redoing it" (and tells the page, which reads the marks again at once) a moment before the edit
        marks their lines "redo" in the trans file. A read in that gap must not take them for a redo that was lost
        (the identity guard would make them plain waiting again and the run's answer would settle nothing): every line
        of the project counts as waiting for the translator until the hand-over is through."""
        with self._taking_lock:
            self._taking[project_id] = self._taking.get(project_id, 0) + 1
        try:
            yield
        finally:
            with self._taking_lock:
                n = self._taking.pop(project_id, 0) - 1
                if n > 0:
                    self._taking[project_id] = n

    def dir(self, project_id):
        if not isinstance(project_id, str) or not self._exists(project_id):
            raise MarkError("no_project", "no such project", 404)
        return self._path(project_id)

    def _told(self, project_id, data, did):
        if did and self._notify:
            self._notify("marks", {"id": project_id, "rev": data["rev"]})
        return data

    def units(self, project_id, page):
        """The page's trans units {key: unit} as they are on disk ({} when the page has none)."""
        try:
            with open(os.path.join(self._path(project_id), "trans", check_page(page) + ".json"), encoding="utf-8") as f:
                tr = json.load(f)
        except (OSError, ValueError):
            return {}
        u = tr.get("units") if isinstance(tr, dict) else None
        return {str(k): v for k, v in u.items() if isinstance(v, dict)} if isinstance(u, dict) else {}

    def lines(self, project_id, page):
        """{line key: {"bbox", "pending", "src", "keep"}} of a page that has been read, else None."""
        try:
            with open(os.path.join(self._path(project_id), "layout", check_page(page) + ".json"), encoding="utf-8") as f:
                lay = json.load(f)
        except (OSError, ValueError, MarkError):
            return None
        if not isinstance(lay, dict) or not isinstance(lay.get("units"), list):
            return None
        tr = self.units(project_id, page)
        taking = project_id in self._taking   # (see taking())
        out = {}
        for u in lay["units"]:
            if not isinstance(u, dict):
                continue
            try:
                k = line_key(u.get("id"))
            except MarkError:
                continue
            e = tr.get(k) or {}
            out[k] = {"bbox": u.get("bbox"), "pending": taking or bool(e.get("redo")), "src": u.get("src") or "", "keep": e.get("keep")}
        return out

    def get(self, project_id):
        """The project's marks as the page and the tools read them (the identity guard runs first)."""
        d = self.dir(project_id)
        data, did = guard(d, lambda page: self.lines(project_id, page))
        return self._told(project_id, data, did)

    def apply(self, project_id, ops, who="user"):
        d = self.dir(project_id)
        data, did = apply(d, ops, who, lambda page: self.lines(project_id, page))
        return self._told(project_id, data, did)

    def agent_changed(self, project_id, page, line_ids, before=None, step=None, keeps=None):
        """An agent changed these lines (an edit, a find and replace, a lettering write): their marks are done.
        before = the page's trans units before the change, when the caller has them (they make "Undo this change"
        possible); keeps: see changed(). Never raises: a mark is a note beside the work, not a reason for the work to
        fail."""
        return self._changed(project_id, page, line_ids, "agent", before, step, keeps)

    def _changed(self, project_id, page, line_ids, by, before, step, keeps=None):
        try:
            d = self.dir(project_id)
            if not os.path.isfile(path(d)):
                return []
            done = changed(d, page, line_ids, by, before, self.units(project_id, page), step, keeps=keeps)
            if done:
                self._told(project_id, load(d), True)
            return done
        except (MarkError, OSError, ValueError):
            return []

    def queue_app(self, project_id, page):
        d = self.dir(project_id)
        took = queue_app(d, page, self.units(project_id, page))
        if took:
            self._told(project_id, load(d), True)
        return took

    def app_result(self, project_id, page, results, step=None, after=None):
        """after: the page's trans units with the new lines, when they are not on disk yet (the run settles the marks
        just before it writes them, so no reader sees a line that waits no longer with a mark that still says so)."""
        try:
            d = self.dir(project_id)
            if not os.path.isfile(path(d)):
                return []
            out = app_result(d, page, results, after if isinstance(after, dict) else self.units(project_id, page), step)
            if out:
                self._told(project_id, load(d), True)
            return out
        except (MarkError, OSError, ValueError):
            return []

    def undone(self, project_id, page, line):
        d = self.dir(project_id)
        m = undone(d, page, line)
        if m:
            self._told(project_id, load(d), True)
        return m

    def drop_page(self, project_id, page):
        try:
            d = self.dir(project_id)
            if os.path.isfile(path(d)) and drop_page(d, page):
                self._told(project_id, load(d), True)
        except (MarkError, OSError, ValueError):
            pass
