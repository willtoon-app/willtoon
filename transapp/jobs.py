# SPDX-License-Identifier: AGPL-3.0-only
"""The project queue: projects run one after another through download, reading, erasing, translating and lettering.

A project (= job) is a folder <data>/users/<user>/projects/<id>/ (CONTRACT §2). Stages (ordered so that the finished pages
can be seen while the rest is still being worked on):
⬇ download -> 🔎 read (worker `detect`, GPU) -> 🧽 erase (worker `inpaint`, GPU; needs only what was read and the keep
choices, not the translation) -> 🔎 reading stage 2 (pages whose OCR engine is "vlm": the translator model copies the text of
each block) -> 🈂 translate page by page (translator model) with 🔤 lettering (worker `typeset`, CPU) of each page as soon as
its translation is in, so the finished pages appear one by one. Only two model switches per project (picture models ->
translator model). The vision stages run as short separate processes so the graphics card is free again after each stage.
GPU hand-over (gpu.py): a vision stage starts only after the managed translator model has stopped (after its reply) and
while no other program uses the card; the translator model does not load while a vision stage runs.
"""
import base64
import contextlib
import copy
import io
import json
import math
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import urllib.parse
import zipfile

from . import (checks, comicinfo, config, download, langs, line_looks, looks, pageformats, pageimport, picture_gate, pdfout, psdout,
               store, strip_cut, strips, translate)
from . import gpu as gpu_mod
from . import llm as llm_mod
from . import art_text, draw, erased, history, letter_write, namecap, saved_pages
from . import page_lang   # 🈯 do the pages speak the project's language?
from . import marks as marks_mod   # ☑ marked lines: the lines a person ticked to be done again (by their agent, or by this app)
from . import leftover   # 🔎 what the finished page still holds in the source's script (MissedText slice 1)
from . import left_later   # 🔎 … and its check after the answer, on your own PC
from . import art_plan   # 🖌 the artwork lines' own lettering, planned by the project's translator model
from . import signs_later   # 🖌 … once every page is there, on your own PC
from . import work_left   # how much of a project's work is done, on your own PC
from . import names as names_mod   # (many locals here are called "names")
from . import tinybox as translate_tinybox   # T-TINYBOX: a 1-character piece must not carry a sentence tail
from . import script as script_mod   # the script import's check value (script.line_check)
from . import who as who_mod   # 🤖 / ✍ who translates each page; "who" is a common argument name here
from . import translator_choice

STATES_ACTIVE = ("queued", "downloading", "waiting", "reading", "erasing", "translating", "lettering")
PAGE_EXT = download.PAGE_EXT
MAX_LINKS = 20
LINKS_OFF = "links are switched off: add the pages as files"
NOT_NOW = "this project is being worked on right now; ask again when it is done (or ⏹ Stop it first)"
MAX_PANELS = 60       # panel frames a user may give one page (SPEC_FrameEdit §2)
ADD_MIN = 8           # a text box a person adds (SPEC_AddTextBox): its smallest side in page pixels
ADD_KINDS = ("text", "sfx")   # … and what it holds: a line, or a sound effect (kept as drawn while 🔊 is off)
BOX_SMALL = 290       # … its longest side up to which the processor erases in it at full size (worker/boxes: CPU_LONG)
MIN_SIDE = 12         # a frame's smallest side in page pixels
_KEEP = object()      # Jobs.edit(panels=…) left out: the page's panels stay as they are
TR_MAX = 2000         # letters of one translated line set by hand (edit, edit_many)
SYNC_PAGES = 12       # a multi-page edit letters up to this many pages inside the request; more join the queue
MANY_PAGES = 500      # pages of one multi-page edit
MANY_UNITS = 500      # lines of one of its pages
MANY_WHAT = ("replace", "names", "edit")   # what a multi-page edit is (its history steps' `what`; "edit": each page's own kind)
LINES_FAIL_ROW = 2     # marked lines of many pages: after so many pages in a row without an answer the rest is not asked
MANY_TEXT = ("id", "tr", "was")    # a line of a text change …
# … and of an "edit": what the one-page edit takes (Jobs._edit_read), with `was` beside it
MANY_FIELDS = MANY_TEXT + ("keep", "scale", "font", "dir", "src", "retranslate", "hint", "box", "px", "look", "remove")


def frame_box(v, w, h):
    """A hand frame (SPEC_FrameEdit §2: a line's text frame or a panel frame) -> [x0, y0, x1, y1] in page pixels: integers,
    clamped to the page, each side at least MIN_SIDE px (the letterer reads it the same way: worker/typeset.user_box).
    None when it is not four numbers with x0 < x1 and y0 < y1 that overlap the page (w x h)."""
    if not isinstance(v, (list, tuple)) or len(v) != 4 or not w or not h:
        return None
    # math.isfinite of a 400-digit int raises OverflowError, and this guard exists to refuse such a value, not to crash
    try:
        if any(isinstance(a, bool) or not isinstance(a, (int, float)) or not math.isfinite(a) for a in v):
            return None
    except (OverflowError, ValueError):
        return None
    x0, y0, x1, y1 = v
    if not (x0 < x1 and y0 < y1) or x1 <= 0 or y1 <= 0 or x0 >= w or y0 >= h:
        return None
    x0, x1 = (int(round(max(0, min(w, a)))) for a in (x0, x1))
    y0, y1 = (int(round(max(0, min(h, a)))) for a in (y0, y1))
    if x1 - x0 < MIN_SIDE:
        x0 = max(0, min(x0, int(w) - MIN_SIDE))
        x1 = min(int(w), x0 + MIN_SIDE)
    if y1 - y0 < MIN_SIDE:
        y0 = max(0, min(y0, int(h) - MIN_SIDE))
        y1 = min(int(h), y0 + MIN_SIDE)
    return [x0, y0, x1, y1]


def pic_v(ns):
    """The version of a page's finished picture, which its address carries: the file's time (`ns`) in seconds, to the
    thousandth, as two steps can end within one second. Rounded, never cut: a picture that is given this time back
    (os.utime) has the same version again. A whole number stays one."""
    ms = round(ns / 1e6)
    return ms / 1000 if ms % 1000 else ms // 1000


def page_panels(lay):
    """The page's panels in force: the user's `panels_user` when present (an empty list = the user removed them all),
    else the detector's `panels` (never overwritten)."""
    pu = (lay or {}).get("panels_user")
    return pu if isinstance(pu, list) else ((lay or {}).get("panels") or [])


def reading_order(lay, opts):
    """The page's lines in reading order again with the panels in force, by the detector's own code (worker/detect.py
    `_reading_order`, as build_units calls it; the module needs numpy + Pillow, no model is loaded). Only the order of
    the list changes: line ids never change (every stored edit is keyed by id). Not redone: the detector's merging of
    columns per panel (it would change which blocks make a line, and so the ids)."""
    from .worker import detect
    rtl = opts.get("rtl") if isinstance(opts.get("rtl"), bool) else None
    return detect._reading_order(list(lay.get("units") or []), page_panels(lay), lay.get("h") or 0, lay.get("w") or 0,
                                 pair(opts)[0], rtl, opts.get("strip") is True)


class Stopped(Exception):
    pass


class OtherLanguage(Exception):
    """🈯 The first pages speak another language than the project's: the run ends here and the project asks (Jobs._run_one).
    found = that language, or "" = the project asked before and has no answer yet."""

    def __init__(self, found=""):
        super().__init__(found)
        self.found = found


class LangAsked(ValueError):
    """A request that does not fit the question on the page language: code other_lang (it waits for its answer),
    lang_answered (it was answered another way) or no_question."""

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def lang_question(job):
    """🈯 The open question on the page language, {"found", "src"}, or None."""
    q = (job or {}).get("other_lang")
    return q if isinstance(q, dict) and q.get("found") in langs.SOURCES and q.get("src") in langs.SOURCES else None


class Busy(ValueError):
    """The project is being worked on right now (its run, or another request's erase / lettering of a page)."""


class PageWaiting(ValueError):
    """💾 Apply on a page whose 🈂 Re-translate / 🔎 Re-read was asked and has not run: its lines are gone until the run
    brings them (a line file written now would make the run skip the page). code = the route's refusal code."""
    code = "page_waiting"


PAGE_WAITS = "this page waits for its re-translate or re-read: continue the project, or undo to call it off"
# the page context guard (Jobs._split_page): a page whose text does not fit the translator model even asked in four parts
PAGE_TOO_LONG = ("page {page}: its text is too long for the translator model even asked in four parts (about {tokens} "
                 "tokens for one part, room for {limit} of the model's {n_ctx}): give the model a larger context (llm.ctx in "
                 "config.toml) or cut the page in two, then continue the project")


def _room(plan):
    """The guard's limit in a log line: what one request may use of the model's context (the rest is llm.ctx_margin)."""
    return f"room for {plan['limit']} of the model's {plan['n_ctx']}"


class TooMany(ValueError):
    """A layered-PSD download of more pages than `limits.max_psd_pages`: the route answers 400 with this code and its
    sentence, as a page-count refusal elsewhere does."""
    code = "too_many"

    def __init__(self, n, max):
        super().__init__(f"{n} pages is more than {max} in one layered-PSD download; "
                         f"export a few pages at a time (limits.max_psd_pages)")
        self.n, self.max = n, max


class TooSlow(RuntimeError):
    """A layered-PSD download that ran longer than `limits.psd_seconds`: the route answers 504 with its sentence. The
    archive made so far is thrown away — a half project would look complete."""
    code = "too_slow"
    status = 504

    def __init__(self, seconds):
        super().__init__(f"this export took longer than {seconds / 60:g} minutes and was stopped; "
                         f"export fewer pages at a time (limits.psd_seconds)")
        self.seconds = seconds


class NotReady(ValueError):
    """A download of something that is not there yet — the layered PSDs of a project with no lettered page: the route
    answers 409 with this code and its sentence. (A ValueError, so a caller that treats "not now" like any other refusal
    does the right thing.)"""
    code = "not_ready"
    status = 409
    sentence = "this project has no lettered page yet: letter a page, then export its layered PSDs"


class PageRefused(ValueError):
    """A refused page action (hide / show / delete): code = no_page | last_page | outside | busy; status = the HTTP
    status the route answers with the code and this sentence."""

    def __init__(self, code, msg, status=400):
        super().__init__(msg)
        self.code, self.status = code, status


LAST_PAGE = "a project keeps at least one page; delete the project instead"
# 📏 the size line (Jobs._size_line): pages a decode child makes smaller in one go (⏹ Stop and the progress go by these),
# and the run's note meanwhile (the page shows it as note.shrinking)
SIZE_LINE_BATCH = 8
SIZE_LINE_NOTE = "making large pages smaller"
# what a page owns besides its source picture and its history folder hist/<page>/ (Jobs.delete_page): (the folder in
# the project, what follows the page's name in the file's name)
PAGE_FILES = ((("layout",), ".json"), (("masks",), "_text.png"), (("masks",), "_bubbles.png"), (("trans",), ".json"),
              (("clean",), ".png"), (("clean",), ".json"), (("out",), ".png"), (("out",), "_fit.json"),
              (("out",), "_left.json"), (("out",), "_facts.json"),   # (… every line's source facts)
              (("hist",), ".json"), (("signs",), ".json")) \
    + tuple((d, rest) for d in (("draw",), ("draw", "prev"))            # 🎨 the drawing, and an old undo copy of it
            for rest in [".json"] + [f".{part}.png" for part in draw.PARTS])
# Folder handles (Linux, macOS): delete_page opens each folder level by level from the project folder without following a
# link and removes by name inside the folder it opened, so a folder swapped for a link between a look and the removal
# never leads out. Elsewhere (Windows) the folders are checked by path, a link left alone.
_AT_FD = (hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY") and os.open in os.supports_dir_fd
          and os.unlink in os.supports_dir_fd and os.stat in os.supports_dir_fd and os.listdir in os.supports_fd
          and shutil.rmtree.avoids_symlink_attacks)


def _edit_kind(before, after):
    """(what, n) of a hand edit from the page's text before and after it (history.text_state: marks for the model left
    out): "frames" when only line frames / panel frames changed (n = line frames), "letter" when only lines' own
    lettering (`look`) changed (n = those lines), else "edit" (n = lines changed); None when nothing changed."""
    def units(s):
        return {str(u.get("id")): u for u in (s.get("layout") or {}).get("units") or [] if isinstance(u, dict)}

    def lines(s):
        return (s.get("trans") or {}).get("units") or {}

    lb, la, tb, ta = units(before), units(after), lines(before), lines(after)
    n = n_box = n_look = 0
    other = False
    for k in set(lb) | set(la) | set(tb) | set(ta):
        eb, ea = tb.get(k) or {}, ta.get(k) or {}
        if eb == ea and lb.get(k) == la.get(k):
            continue
        n += 1
        if lb.get(k) == la.get(k) and {x: v for x, v in eb.items() if x != "look"} == \
                {x: v for x, v in ea.items() if x != "look"}:
            n_look += 1
        if eb.get("box") != ea.get("box"):
            n_box += 1
        rest = lambda e: {x: v for x, v in e.items() if x not in ("box", "px")}   # (`px` goes with the frame: a move)
        if lb.get(k) != la.get(k) or rest(eb) != rest(ea):
            other = True
    panels = (before.get("layout") or {}).get("panels_user") != (after.get("layout") or {}).get("panels_user")
    if not n and not panels:
        return None
    if n and n_look == n and not panels:
        return ("letter", n)
    if any(str(u.get("id")) not in lb for u in (after.get("layout") or {}).get("units") or [] if isinstance(u, dict)) \
            or any(str(u.get("id")) not in la for u in (before.get("layout") or {}).get("units") or [] if isinstance(u, dict)):
        return ("edit", n)   # units came or went (➕ a box, ➖ one removed): never "frames", which says frames moved
    return ("edit", n) if other else ("frames", n_box)


def _page_holds(lay, tr, lay0, tr0):
    """A person's edit of a page (`lay`, `tr`: its layout and lines after it, `lay0`, `tr0` before) that would leave more
    letters than a page may hold (checks.PAGE_LETTERS): refused before anything is written (ValueError), with the letters the
    line that grew can have. So a project that was saved as a file can always be opened again."""
    for new, old in (({str(u.get("id")): u for u in lay.get("units") or []}, {str(u.get("id")): u for u in lay0.get("units") or []}),
                     (tr.get("units") or {}, tr0.get("units") or {})):
        for key in checks.TEXTS:
            if checks.page_letters(new.values(), key) <= checks.PAGE_LETTERS:
                continue
            for k, r in new.items():
                if isinstance(r, dict) and len(r.get(key) or "") > len((old.get(k) or {}).get(key) or ""):
                    room = checks.PAGE_LETTERS - checks.page_letters(new.values(), key, r)
                    raise ValueError(f"line {k}: the text is longer than {max(0, room)} characters")


def _lines_changed(lay0, tr0, lay, tr, opts):
    """The lines (ids as text) that say something else after an edit (lay, tr: the page's layout and trans files' content)
    than the stored ones (lay0, tr0): every field of the line and of its piece. No difference: a line without a trans
    entry against its empty one, the older key "ko", a keep choice written down that is the default, a tag the letterer
    leaves out (translate.strip_tag: the line as the detail gives it, sent back) and the translator's fault marks, which
    go with the text they are about."""
    was, now = tr0.get("units") or {}, tr.get("units") or {}

    def line(e, u):
        e = e if isinstance(e, dict) else {}
        out = {k: v for k, v in e.items() if k not in ("ko", "faults")}
        out.setdefault("src", u.get("src", ""))
        out["tr"] = translate.strip_tag(translate.tr_of(e))
        out["keep"] = bool(e.get("keep", translate.keep_default(u, opts)))
        return out

    def pieces(la):   # (`keep`, the note of a person's choice, counts by what the line does: in line())
        return {str(u.get("id")): {k: v for k, v in u.items() if k != "keep"}
                for u in la.get("units") or [] if isinstance(u, dict)}

    a, b = pieces(lay0), pieces(lay)
    return {k for k in a.keys() | b.keys()
            if k not in a or k not in b or a[k] != b[k] or line(was.get(k), a[k]) != line(now.get(k), b[k])}


def _lines_edited(lay0, tr0, lay, tr, opts):
    """_lines_changed for the letterer (the page's other lines keep their size); None where an edit does not go by lines: the
    page's panel frames changed."""
    if lay0.get("panels_user") != lay.get("panels_user"):
        return None
    return sorted(_lines_changed(lay0, tr0, lay, tr, opts))


def _line_was(u, e, opts):
    """A line as it was (u: its piece, e: its trans entry) as the fields of the hand edit that puts it back: the text as
    stored (an old project's key "ko" too), nothing chosen = the default, its frame with the letter size that goes with
    it, its own lettering (line_looks.sent)."""
    out = {"tr": translate.tr_of(e), "keep": bool(e.get("keep", translate.keep_default(u, opts))), "scale": e.get("scale") or 0,
           "font": e.get("font") or "", "dir": e.get("dir") or "", "box": e.get("box") or None, "look": line_looks.sent(e)}
    if out["box"] and e.get("px"):
        out["px"] = e["px"]
    return out


def _line_meant(back, unit, u, opts):
    """Does `unit` (what a sender says of a line) mean the line as it was (`back`: _line_was)? Its text as the project
    detail gives it (translate.strip_tag: its line breaks count, a label tag does not); a letter size only when the sender
    names one (a sender may leave it out: `back` has it)."""
    if not isinstance(unit.get("tr"), str):
        return False
    said = {**_line_was(u, {k: v for k, v in unit.items() if k != "look"}, opts), "look": unit.get("look") or None}
    as_read = lambda x: {**{k: v for k, v in x.items() if k != "px"}, "tr": translate.strip_tag(x["tr"])}   # noqa: E731
    return as_read(said) == as_read(back) and unit.get("px") in (None, back.get("px"))


class _AsBefore(dict):
    """The line "Undo this change" writes (Jobs.line_back, mark_undo): the edit's fields, and beside them `faults`, the marks
    the translate step had put on that line (TRANS_FAULTS), from `entry`, its trans entry in the page's own history. They
    are about those words for that source (`src`), so they come back with them, but not to a source corrected since. For
    this app's own callers only: what a request sends is a plain dict and says nothing of marks."""

    def __init__(self, unit, entry):
        super().__init__(unit)
        self.src, self.faults = entry.get("src"), [f for f in entry.get("faults") or [] if isinstance(f, str)]


def _says_same(lay0, tr0, lay, tr, opts):
    """Does a page's text after an edit say what the stored one says, so that its lettered picture would be the same? The
    page's frames, the order of its pieces and every line (_lines_changed) are compared."""
    return lay0 == lay and not _lines_changed(lay0, tr0, lay, tr, opts)


def _many_shape(pages, what="replace"):
    """The `pages` part of a multi-page edit, checked for shape and limits (nothing is read from the project):
    -> [{"page": name, "units": [{"id": the line's id as text, "tr"?, "was"?, …}], "panels"?}]; ValueError when it is
    malformed. None or an empty list = no pages. `what` "edit": a line may carry every field of the one-page edit
    (MANY_FIELDS) and a page its panel frames; their values are checked by the one-page edit's own code (_edit_read)."""
    if pages is None:
        return []
    full = what == "edit"
    bad = f"pages: a list of at most {MANY_PAGES} objects with page and units"
    if not isinstance(pages, list) or len(pages) > MANY_PAGES:
        raise ValueError(bad)
    out, seen = [], set()
    for item in pages:
        if not isinstance(item, dict) or set(item) - ({"panels"} if full else set()) != {"page", "units"} \
                or not isinstance(item["page"], str):
            raise ValueError(bad)
        if item["page"] in seen:
            raise ValueError("pages: each page once")
        seen.add(item["page"])
        units = item["units"]
        if not isinstance(units, list) or not (0 if "panels" in item else 1) <= len(units) <= MANY_UNITS:
            raise ValueError(f"units: a list of 1 to {MANY_UNITS} lines")
        lines, ids = [], set()
        for u in units:
            if not isinstance(u, dict) or isinstance(u.get("id"), (bool, float)):
                raise ValueError("units: objects with an id")
            try:
                k = str(int(u["id"]))
            except (KeyError, TypeError, ValueError):
                raise ValueError("units: objects with an id") from None
            was = u.get("was")   # (null = left out)
            if any(x not in (MANY_FIELDS if full else MANY_TEXT) for x in u) or not (was is None or isinstance(was, str)):
                raise ValueError("units: a field a line does not have" if full else "units: only id, tr and was")
            if k in ids:
                raise ValueError("units: each line once")
            ids.add(k)
            new, text = u.get("tr"), set(u) <= set(MANY_TEXT)   # (a text change; else a line with fields of the edit)
            # ("replace" / "names": never blank; an "edit" may empty a line, as the one-page edit does)
            if not isinstance(new, str) and (text or new is not None) or text and not full and not new.strip():
                raise ValueError(f"line {k}: the text is empty")
            if new is not None and len(new) > TR_MAX:
                raise ValueError(f"line {k}: the text is longer than {TR_MAX} characters")
            try:
                json.dumps({x: v for x, v in u.items() if x != "was"}, ensure_ascii=False).encode("utf-8")
            except (UnicodeEncodeError, TypeError, ValueError):   # half a character (a lone surrogate): it could not be
                raise ValueError(f"line {k}: the text holds a broken character") from None   # written to the line file
            lines.append({**{x: v for x, v in u.items() if x != "was"}, "id": k, **({} if was is None else {"was": was})})
        out.append({"page": item["page"], "units": lines, **({"panels": item["panels"]} if "panels" in item else {})})
    return out


def _letter_pages(job):
    """The pages whose lines a multi-page edit changed and that are not lettered again yet (job["redo"] entries
    {"page", "what": "letter"}: no model work, only the 🔤 stage)."""
    return {r["page"] for r in (job or {}).get("redo") or []
            if isinstance(r, dict) and r.get("what") == "letter" and isinstance(r.get("page"), str)}


def _hidden_of(job):
    """The pages the person hid (job.json `hidden`, CONTRACT §2): a set of names; anything else in the list is ignored."""
    h = (job or {}).get("hidden")
    return {p for p in h if isinstance(p, str)} if isinstance(h, list) else set()


def _fit_area(f, w, h):
    """Where the letters were set (out/<page>_fit.json `area`), as every reader of detail() may trust it: four finite
    numbers with room, kept on the page. The letterer's own areas always are; a damaged or hand-edited fit report gives
    None (nothing recorded), so no reader — the PSD's picture and text layers, the page — meets it. -> [x0, y0, x1, y1] or None."""
    a = f.get("area") if isinstance(f, dict) else None
    if not isinstance(a, (list, tuple)) or len(a) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in a)
    except (TypeError, ValueError):
        return None
    if not all(map(math.isfinite, (x0, y0, x1, y1))):
        return None
    if isinstance(w, (int, float)) and isinstance(h, (int, float)) and w > 0 and h > 0:
        c = (min(max(x0, 0.0), w), min(max(y0, 0.0), h), min(max(x1, 0.0), w), min(max(y1, 0.0), h))
        if c != (x0, y0, x1, y1):
            x0, y0, x1, y1 = c
            a = [x0, y0, x1, y1]
    if x1 <= x0 or y1 <= y0:
        return None
    return list(a)


FIT_SIZES = ("size", "target", "auto", "most")   # (the letter sizes in a line's report, in px)


def _fit_shown(f):
    """A line's report (out/<page>_fit.json) as detail() gives it: without what only the letterer reads, its letter sizes as every
    reader may count with them. The letterer's own always are; a project file made by hand may hold any number there (5e-324,
    a million): brought to the nearest end of 1 to 10,000 px. What is no size at all is left out (not told)."""
    if not isinstance(f, dict):
        return f
    out = {k: v for k, v in f.items() if k not in ("made", "as")}
    for k in FIT_SIZES:
        v = out.pop(k, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            out[k] = min(max(v, 1), 10000)
    return out


def _natural(s):
    return download.natural(s)


def _slug(s, n=40):
    s = re.sub(r"[^\w\-]+", "_", s).strip("._-")   # letters (any script), digits, _ and - only (= a valid job id)
    return s[:n] or "project"


PSD_COPY_PIECE = 1024 * 1024   # bytes of one layered file copied into its zip entry at a time


def _missing_pages(pages):
    """MISSING.txt for the .zip of layered files: the pages that were left out, and why, in plain words."""
    listed = "\n".join(f"  {p}" for p in pages)
    return ("These pages are not in this zip: they have no cleaned picture yet, so they were never processed — a layered\n"
            "file of them would hold their original page with nothing erased.\n\n"
            f"{len(pages)} page(s):\n{listed}\n").encode("utf-8")


def _quiet_remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _reads_rtl(job):
    """Does this project read right to left? The reader's own setting (job["reader"]["rtl"], what web/projects.js
    reads as MG.rtl), never a guess from the language: a Japanese project can be set to read left to right."""
    reader = job.get("reader") if isinstance(job, dict) else None
    return bool(reader.get("rtl")) if isinstance(reader, dict) else False


def _cbz_entry(name):
    """A .cbz entry as ZipFile.writestr makes one (stored, dated now, rw-------), for a page written straight into it."""
    zi = zipfile.ZipInfo(name, date_time=time.localtime(time.time())[:6])
    zi.compress_type = zipfile.ZIP_STORED
    zi.external_attr = 0o600 << 16
    return zi


def _read(path):
    """A project's JSON file (job, layout, trans, fit, report …) as a dict, or None when it is missing, unreadable or not a
    JSON object: every one of them is an object, and a damaged or hand-edited file that holds a string, a number, a bool or a
    list must read as "nothing recorded" rather than reach the .get() of every reader."""
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def _write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _looks_event(said):
    """The project's `looks` as the live event carries it: the verdict, whether skip_plain judged it and which pages were
    left out — the few facts the page needs to warn while the project runs. The per-page measures stay in job.json (a
    project judged for skip_plain has one per page: too much for an event sent at every stage)."""
    if not isinstance(said, dict) or not said:
        return None
    return {"verdict": said.get("verdict"), "skip": bool(said.get("skip")),
            "skipped": list(said.get("skipped") or []), "n": said.get("n")}


def _looks_ready(prev, n, skip):
    """Whether a project's recorded `looks` already answers for this run: it was judged on the same number of pages with
    the same skip_plain setting. (A page count changes when pictures are added or a strip is cut; the option when the
    person turns it on or off: either way the verdict is stale and must be taken again.)"""
    return bool(isinstance(prev, dict) and prev.get("n") == n and prev.get("skip") == skip
                and not prev.get("error"))


def _looks_without(lk, k, page):
    """The comic check's record (`looks`, judged on the project's pages as they were) without the page at 1-based place
    `k` named `page` (Jobs.delete_page): its per-place entries (`pages`, `measures`, `sampled`) dropped and the later
    ones moved down one place, `n` one less, the page out of `skipped` / `left_out` (and of `kept`'s count). The kinds
    of the other pages and the verdict stay: they were judged on those pages, which have not changed — and the record
    still answering for the project keeps a page the person had translated anyway from being judged plain again."""
    out = dict(lk)

    def moved(d):
        r = {}
        for i, v in (d or {}).items():
            if str(i).isdigit() and int(i) != k:
                r[str(int(i) - (int(i) > k))] = v
        return r

    for key in ("pages", "measures"):
        if isinstance(lk.get(key), dict):
            out[key] = moved(lk[key])
    if isinstance(lk.get("sampled"), list):
        out["sampled"] = [i - (i > k) for i in lk["sampled"] if isinstance(i, int) and i != k]
    out["n"] = lk["n"] - 1
    skipped = lk.get("skipped") if isinstance(lk.get("skipped"), list) else []
    out["skipped"] = [q for q in skipped if q != page]
    if isinstance(lk.get("left_out"), list):
        out["left_out"] = [x for x in lk["left_out"] if not (isinstance(x, dict) and x.get("page") == page)]
    if page in skipped and isinstance(lk.get("kept"), int) and lk["kept"] > 0:
        out["kept"] = lk["kept"] - 1
    return out


def _srcname(src_dir, page):
    try:
        for f in os.listdir(src_dir):
            if os.path.splitext(f)[0] == page and f.lower().endswith(PAGE_EXT):
                return f
    except OSError:
        pass
    return page + ".png"


def pair(opts):
    """(src, dst) of a project; an older project folder has only "lang" (its target)."""
    opts = opts or {}
    src = opts.get("src") or "ja"
    dst = opts.get("dst") or opts.get("lang") or "ko"
    return src, dst


def _hold_verbatim(result, units):
    """A model's translation with the addresses, @handles and #tags held exactly as the source prints them
    (checks.keep_verbatim): a page's address is printed once and means nothing to translate, so a model that "localises" one
    (a changed letter, a changed top-level domain, a full-width copy of half of it) has corrupted something the reader types
    by hand. Only the model's lines are touched — a kept line ("keep original") is left as drawn, and a line a person wrote
    never comes through here (the edit path writes its own text). Applied to the reply before the page's checks run, so a
    fault list describes the line that is stored. -> the same result, its lines fixed in place."""
    if not isinstance(result, dict):
        return result, 0
    fixed = 0
    for u in units or []:
        k = str(u.get("id"))
        e = (result.get("units") or {}).get(k)
        if not isinstance(e, dict) or e.get("keep"):
            continue
        tr = translate.tr_of(e)
        if not tr:
            continue
        held = checks.keep_verbatim(u.get("src") or "", tr)
        if held != tr:
            e["tr"] = held
            e.pop("ko", None)   # an older project keeps its line under "ko": the held line is the line now
            fixed += 1
    return result, fixed


REPEAT_STACK = 1.5    # mark_repeated, pieces outside balloons: one right above the other, at most this many times the
                      # smaller one's height apart (measured on the page it was made for: 0.5 and 1.07) …
REPEAT_SIDE = 0.5     # … overlapping sideways by at least this share of the narrower one's width


def _boxes_touch(a, b, stack=0.0):
    """Two boxes [x0, y0, x1, y1] overlap or lie within a tenth of the smaller one's height of each other (a box that is
    missing or malformed counts as touching: the pair stays marked as before). With `stack`: also when one lies above
    the other, no more than `stack` x the smaller one's height apart, and they overlap sideways by REPEAT_SIDE of the
    narrower one's width."""
    try:
        gx = max(a[0], b[0]) - min(a[2], b[2])
        gy = max(a[1], b[1]) - min(a[3], b[3])
        h = min(a[3] - a[1], b[3] - b[1])
        w = min(a[2] - a[0], b[2] - b[0])
    except (TypeError, IndexError):
        return True
    if max(gx, gy, 0) < 0.1 * max(1, h):
        return True
    return bool(stack) and gy <= stack * max(1, h) and -gx >= REPEAT_SIDE * max(1, w)


def mark_repeated(lay):
    """Pieces of one page whose source texts share most of their words (worker detect.repeated_sources: one caption read
    twice, its words lettered twice): each gets "repeated" = the other piece ids. Only pieces whose boxes overlap or
    touch: a reading read twice sits in one place, while the same words drawn twice (a sound, a title) sit apart.
    Two pieces outside balloons also count when one lies right under the other, up to REPEAT_STACK of the smaller one's
    height away (a shop's big sign, kept as drawn, and its name again on two small awnings 8 and 17 px under the sign's
    box, 16 px high: both were lettered next to the kept sign and the page said nothing). Not two balloons one above
    the other with the same shout (a balloon says what it says), and not two sound effects (a sound drawn twice).
    -> number of pieces whose mark changed."""
    from .worker import detect   # late: the reader's own rule (it loads no model)
    rep = {}
    us = {u.get("id"): u for u in (lay or {}).get("units") or []}
    box = {i: u.get("bbox") for i, u in us.items()}

    def stacked(a, b):   # may the pair count as one above the other?
        ua, ub = us.get(a) or {}, us.get(b) or {}
        return (ua.get("bubble") is None and ub.get("bubble") is None
                and not (ua.get("kind") == "sfx" and ub.get("kind") == "sfx"))
    for a, b, _share in detect.repeated_sources(lay):
        if not _boxes_touch(box.get(a), box.get(b), REPEAT_STACK if stacked(a, b) else 0.0):
            continue
        rep.setdefault(a, []).append(b)
        rep.setdefault(b, []).append(a)
    n = 0
    for u in (lay or {}).get("units") or []:
        new = sorted(rep.get(u.get("id"), []))
        if new != (u.get("repeated") or []):
            n += 1
            if new:
                u["repeated"] = new
            else:
                u.pop("repeated", None)
    return n


def add_repeated_faults(layout_path, fit_path):
    """The lettered page's report (out/<page>_fit.json) gets the fault "repeated" for each piece marked so in the layout."""
    lay, fit = _read(layout_path), _read(fit_path)
    if not lay or not isinstance(fit, dict):
        return
    changed = False
    for u in lay.get("units") or []:
        e = fit.get(str(u.get("id")))
        if u.get("repeated") and isinstance(e, dict) and "repeated" not in (e.get("faults") or []):
            e.setdefault("faults", []).append("repeated")
            changed = True
    if changed:
        _write(fit_path, fit)


# the faults the trans file owns: only these are cleared from the fit report when it stops naming them (the letterer's and
# the erase's faults are theirs to report)
TRANS_FAULTS = ("shift", "clock", "dropped", "joined", "untranslated", "reading", "foreign_script")
LETTERED_FAULTS = ("dropped", "reading", "foreign_script")   # ... and those about a line that is lettered: gone when it is kept as drawn


def mark_readings(units, got, opts):
    """The lines of a page just translated whose two readings differ much (checks.doubtful_reading), or whose copy left words out
    that the finder's gave back (put_back), get the fault "reading" on their trans entry: "Check" in the lines list. Not a line
    kept as drawn, a sound effect, or one whose source a person corrected (src_read). A piece the OCR read, or read again
    because the OCR was unsure (src_ocr), has no second reading to compare: the OCR's was known to be bad. One kind of line gets it
    although it stays as drawn, a sound too: its text is marks alone where the finder read a word (translate.unread_words; detail() shows it)."""
    for u in units:
        e = (got.get("units") or {}).get(str(u["id"]))
        if not isinstance(e, dict):
            continue
        if e.get("keep", translate.keep_default(u, opts)):
            look = translate.unread_words(u)
        else:
            look = u.get("kind") != "sfx" and "src_read" not in u and (u.get("put_back") or checks.doubtful_reading(u.get("src"), u.get("src_finder")))
        if not look:
            continue
        e["faults"] = [f for f in (e.get("faults") or []) if f != "reading"] + ["reading"]


def add_trans_faults(trans_path, fit_path):
    """The lettered page's report (out/<page>_fit.json) gets the faults the translate step wrote on the lines in
    trans/<page>.json (the line-shift mark), which is what the lines list and the MCP `get_page_lines` read from the fit
    report. Cleared when the trans file no longer marks the line (a hand edit, a redo), so a stale mark does not stay."""
    tr, fit = _read(trans_path), _read(fit_path)
    if not isinstance(fit, dict):
        return
    said = {}
    for k, e in ((tr or {}).get("units") or {}).items():
        if isinstance(e, dict) and e.get("faults"):
            said[str(k)] = [f for f in e["faults"] if isinstance(f, str) and f]
    changed = False
    for k, e in fit.items():
        if not isinstance(e, dict):
            continue
        marks = [f for f in (e.get("faults") or []) if isinstance(f, str)]
        want = [f for f in said.get(str(k), []) if f not in marks]
        dropped = [f for f in TRANS_FAULTS if f in marks and f not in said.get(str(k), [])]
        if want or dropped:
            marks = [f for f in marks if f not in dropped] + want
            if marks:
                e["faults"] = marks
            else:
                e.pop("faults", None)
            changed = True
    if changed:
        _write(fit_path, fit)


ERASE_FAULTS = ("not_erased", "not_measured")   # the erase report's faults the page is told of ("ink_left": the letterer's)


def add_erase_faults(report_path, fit_path, unerased=()):
    """The lettered page's report (out/<page>_fit.json) gets, per piece it letters, the erase report's fault
    (clean/<page>.json: "not_erased" = most of its source letters left as they were, "not_measured" = the erase could
    not tell), and "not_erased" for a piece lettered although the erase kept it (`unerased`: inpaint.unerased)."""
    rep, fit = _read(report_path), _read(fit_path)
    if not isinstance(fit, dict):
        return
    units = (rep.get("units") if isinstance(rep, dict) else None) or {}
    kept = {str(x) for x in unerased}
    changed = False
    for k, e in fit.items():
        if not isinstance(e, dict):
            continue
        r = units.get(k) if isinstance(units, dict) else None
        want = [r["fault"]] if isinstance(r, dict) and r.get("fault") in ERASE_FAULTS else []
        if k in kept and "not_erased" not in want:
            want.append("not_erased")
        for f in want:
            if f not in (e.get("faults") or []):
                e.setdefault("faults", []).append(f)
                changed = True
    if changed:
        _write(fit_path, fit)


def keep_unerased_art(report_path, layout_path, trans_path):
    """A piece outside balloons (a sound effect or lettering drawn over the art) whose source letters the erase left on
    the page (its report's fault "not_erased": the eraser refused to wipe the drawing under them) is kept as drawn: its
    trans entry gets keep true, so it is not lettered over its own letters (a translated sound word on a white patch half
    over the original one). A piece in a balloon is lettered as before (with the fault). So is kept, in a balloon or not, a
    line in a balloon the drawing shines through whose letters nobody was sure of (the report's `through`): old letters
    and a face half gone under the new line would be the page; it stays as drawn, whole. One sound drawn twice is one
    decision: a twin of a piece kept so (the same reading, worker detect._sound_key, of two letters or more, also outside
    balloons) is kept as drawn too, even if its own letters went: the page showed the same sound word once lettered and
    once in the source. A twin is a sound effect too (the reader's same_sounds has run: a real twin is one by now) and
    its key no longer than a sound word (SOUND_LETTERS): a dialogue line that only shares a short reading with the kept
    sound ("No, no, no..." beside a drawn NO) is lettered, not kept. A piece a person unticked is never
    kept here: it stays lettered in every later run of the page (translate.chosen; in a project from before the choice
    was kept on the piece: a line kept here once and lettered now). -> the ids kept now."""
    rep, lay, tr = _read(report_path), _read(layout_path), _read(trans_path)
    if not (isinstance(rep, dict) and isinstance(lay, dict) and isinstance(tr, dict)):
        return []
    faults = {k: v.get("fault") for k, v in (rep.get("units") or {}).items() if isinstance(v, dict)}
    through = {k for k, v in (rep.get("units") or {}).items() if isinstance(v, dict) and v.get("through")}
    units = tr.get("units") or {}
    kept = []

    def letterable(u):   # outside balloons (or in one the drawing shines through), lettered now (not kept, with a translation), and nobody chose that
        e = units.get(str(u.get("id")))
        if translate.chosen(u) is False or isinstance(e, dict) and e.get("keep_why") == "art" and e.get("keep") is False:
            return False
        return (u.get("bubble") is None or str(u.get("id")) in through) and isinstance(e, dict) and not e.get("keep") and (translate.tr_of(e) or "").strip()
    for u in lay.get("units") or []:
        if letterable(u) and (faults.get(str(u.get("id"))) == "not_erased" or str(u.get("id")) in through):
            units[str(u.get("id"))]["keep"] = True
            # Say WHY it was kept: the erase refused to wipe the drawing under its letters. Without a reason the piece
            # looks like an ordinary "keep original" (the person's own choice) and nothing tells them why a sound effect
            # with 🔊 on is still drawn (MissedText slice 4, the 쾅쾅 case). The leftover check then flags the letters that
            # are still there, which is the visible trail the plan asks for.
            units[str(u.get("id"))]["keep_why"] = "art"
            kept.append(u.get("id"))
    if kept:
        from .worker import detect   # late: the reader's own rule (it loads no model)

        limit = detect.SOUND_LETTERS.get((lay or {}).get("src") or "", 8)

        def key(u):
            t = u.get("src") or ""
            k = detect._sound_key(t) if sum(c.isalnum() for c in t) >= 2 else ""
            return k if u.get("kind") == "sfx" and len(k) <= limit else ""   # sfx: never a line (same_sounds has run)
        keys = {key(u) for u in lay.get("units") or [] if u.get("id") in kept} - {""}
        for u in lay.get("units") or []:
            if keys and letterable(u) and key(u) in keys:
                units[str(u.get("id"))]["keep"] = True
                kept.append(u.get("id"))
    if kept:
        _write(trans_path, tr)
    return kept


# The translator model's load found the graphics card full (llm.CardFull): the seconds to wait before it is tried again.
# As many tries as there are numbers; then the project fails and says so.
CARD_FULL_WAITS = (20, 40)


def _card_memory(text):
    """Is this an out-of-memory error of the graphics card (CUDA's / PyTorch's text)?"""
    return "out of memory" in text.lower() and any(w in text for w in ("CUDA", "cuda", "PyTorch", "torch", "GPU", "device"))


def _page_too_big(text):
    """Is the page itself the cause of this out-of-memory error? Only when PyTorch's numbers say so: what the worker
    held and what it asked for are together more than the whole card."""
    def gib(*patterns):
        for p in patterns:
            m = re.search(p.replace("SIZE", r"(\d+(?:\.\d+)?) (bytes|[KMG]iB)"), text)
            if m:
                return float(m.group(1)) / {"bytes": 2 ** 30, "KiB": 2 ** 20, "MiB": 2 ** 10, "GiB": 1}[m.group(2)]
        return 0.0
    asked, card = gib("Tried to allocate SIZE"), gib("total capacity of SIZE", "SIZE total capacity")
    held = gib("this process has SIZE memory in use", "SIZE reserved in total")
    if not 0 < held <= card:   # (Windows has no number for one program, PyTorch then writes 2 ** 34 GiB: PyTorch's own two)
        held = gib("SIZE is allocated by PyTorch") + gib("SIZE is reserved by PyTorch but unallocated")
    return bool(asked and card) and held + asked > card


def _plain_error(e):
    """A project's error as a client may read it: a short plain message for an out-of-memory error of the graphics card
    (the CUDA / PyTorch text is for the server log), and for anything else the text with every absolute path cut down to
    its last part, so no folder of this computer is named in an answer (GET /api/projects/{id}, the MCP bridge)."""
    text = str(e)
    if _card_memory(text):
        return "a page was too large for the graphics card's memory"
    if not text:
        return "the project failed"
    # a worker sends its error as "<ExceptionType>: <message>" (worker/__main__.py): a file error's reason only, without the
    # errno and the Python exception name (both are the log's business, not a client's)
    m = re.match(r"^[A-Za-z_]*(?:Error|Exception|Exit|Interrupt): (?:\[Errno -?\d+\] )?(.*)$", text, re.S)
    if m and ("Errno" in text or "FileNotFound" in text or "Permission" in text or "OSError" in text):
        text = m.group(1)   # then the path rule below still applies to what is left

    def last_part(m):
        return re.split(r"[\\/]+", m.group(0).rstrip("\\/"))[-1]

    # an absolute path -> its last part ("/home/x/projects/007/003.png" -> "003.png", "C:\\a\\b.png" -> "b.png"),
    # but never a web address (the "//" after its scheme) and never an API route ("/api/…", the client's own path);
    # a run of separators counts as one ("//home/x//003.png" -> "003.png")
    text = re.sub(r"(?<![\w.:/\\-])(?:[A-Za-z]:)?(?:[\\/]+(?!api(?:[\\/]|$))[^\s\\/:*?\"<>|]+){2,}[\\/]*",
                  last_part, text)
    return text[:600]


class Jobs:
    def __init__(self, cfg, llm, gate, notify=None, user="local", settings=None, start=True, log=print, recover=True,
                 later=False):
        self.cfg = cfg
        self.user = user
        self.user_dir = config.user_dir(cfg, user)
        self.dir = os.path.join(self.user_dir, "projects")
        # legacy stored data (before 12-08): a library made before the rename keeps its folders in `chapters/`. They are
        # read and worked on where they are (path / list below), never moved or written to by the app; new projects
        # go to `projects/`. A copy into `projects/` leaves the old folder until the person removes it.
        self.legacy_dir = os.path.join(self.user_dir, "chapters")
        os.makedirs(self.dir, exist_ok=True)
        self.llm, self.gate = llm, gate
        self.notify = notify or (lambda *a: None)
        self.settings = settings or store.Settings(os.path.join(self.user_dir, "settings.json")).get
        self.log = log
        self.max_pages = int((cfg.get("limits") or {}).get("max_pages") or 500)
        self.sizes = download.size_limits(cfg)   # one page of an archive, all pages of one archive (bytes)
        self.mp = download.page_megapixels(cfg)   # …and how many pixels one page may have
        self.read_mp = config.read_page_mp(cfg)   # 📏 the size line: a page above it is made smaller before it is read
        lim = cfg.get("limits") or {}
        self.strip_width = int(lim.get("max_strip_width") or strips.MAX_WIDTH)   # the widest strip that is cut
        self.strip_mb = float(lim.get("strip_cut_mb") or strip_cut.MEMORY_MB)       # the cut's child: memory …
        self.strip_seconds = float(lim.get("strip_cut_seconds") or strip_cut.SECONDS)   # … and time
        # the decode child of master files, reader archives (rar / 7z) and pictures that cannot stay as they are
        # (pageimport): memory and time; and a reader archive's own byte and entry caps (limits.max_archive_mb /
        # max_entries)
        arc_bytes, arc_entries = download.archive_limits(cfg)
        self.decode = {"memory_mb": float(lim.get("import_mb") or pageimport.MEMORY_MB),
                       "seconds": float(lim.get("import_seconds") or pageimport.SECONDS),
                       "archive_bytes": arc_bytes, "max_entries": arc_entries}
        picture_gate.configure(cfg)   # limits.picture_work: whole pages in this process's memory at once (all users)
        self.poll = 3.0             # seconds between checks while waiting for the graphics card
        self.cv = threading.Condition()
        self.queue = []                # job ids waiting
        self.current = None
        self.stop_ids = set()
        self.ask_lang = config.truthy((cfg.get("features") or {}).get("ask_language", True))   # 🈯 (headless: off)
        self.lang_look = {}            # job id -> the look at its first pages while they are read (_lang_start)
        self.page_work = set()         # projects with a page being erased / lettered by a request (outside a run)
        self.hold_signs = set()        # projects whose second round was stopped while a request was at work on them (stop, _page_job)
        self.swap = set()              # projects whose page gets its signs' new letters this moment (signs_later._hold)
        self.procs = {}                # job id -> its running worker process
        self.ahead = None              # ➕ the look at a box that is drawn and not added yet (_BoxAhead, box_ahead)
        # erased pages of a moment ago (transapp/erased.py), for ↶ ↷ and "keep original"; none where several processes share
        # one data folder (headless.py), each running one project
        self.erased = erased.Pages() if recover else None
        self.readers = {}              # job id -> the most reading processes while the finder's pass runs beside (_find_ahead)
        self._waits, self._wait_mu = {}, threading.Lock()   # job id -> [requests waiting for the card, the state before]
        self._full = {}                # job id -> the translator model's loads in a row that found the card full (_full_again)
        self._turns = None             # (slots, a semaphore of that many): the requests' turns with llm.parallel > 1
        self.edit_lock = threading.Lock()
        self.marks = marks_mod.Marks(self.path, self._is_project, self.notify)   # ☑ marked lines (transapp/marks.py)
        # 🔎 the leftover check follows the answer of a request that letters pages (the app on your own PC); None = it runs
        # before the answer (headless)
        self.later = left_later.LeftLater(self) if later else None
        # 🖌 the app on your own PC: the signs are planned after every page is there (signs_later.py); None = before a page
        # is lettered (headless)
        self.signs = signs_later.SignsLater(self) if later and art_plan.on(cfg) else None
        self.work = work_left.WorkLeft(self) if later else None   # one percentage over all of a project's work (the same app)
        self.closed = False
        self.thread = None
        # projects left half-done by a restart: queue them again (not where several processes share one data folder, each
        # running one project: headless.py; another process's running project is not ours to queue)
        for j in self.list() if recover else ():
            if j.get("state") in STATES_ACTIVE:
                self._set(j["id"], state="queued", note="continued after a restart")
                self.queue.append(j["id"])
        if start:
            self.start()
            if self.signs and recover:
                self.signs.wake()

    def start(self):
        if not self.thread:
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def shutdown(self, timeout=10):
        """Stop taking projects (the one running finishes its stage); for tests and a clean exit."""
        with self.cv:
            self.closed = True
            cur = self.current
            if cur:
                self.stop_ids.add(cur)
            self.cv.notify_all()
        p = self.procs.get(cur) if cur else None
        if p and p.poll() is None:
            p.terminate()
        if self.ahead:
            self.ahead.end()
        if self.signs:
            self.signs.close(timeout)
        if self.later:
            self.later.close(timeout)
        if self.thread:
            self.thread.join(timeout)

    # ------------------------------------------------------------ job files
    def path(self, jid, *p):
        # at most 200 bytes of UTF-8: \w takes Hangul, kana and Han, three bytes each, and a file name may have 255 bytes.
        # A longer id is no project of ours, so a read answers the usual "no project" 404 and nothing touches the disk (a
        # 300-character id would otherwise be a file name too long, and the OS error names the absolute path)
        if (not isinstance(jid, str) or not re.fullmatch(r"[\w.\-]+", jid) or not jid.strip(".")
                or len(jid.encode("utf-8")) > 200):
            raise ValueError("bad job id")
        base = self.dir
        if not os.path.isdir(os.path.join(base, jid)) and os.path.isdir(os.path.join(self.legacy_dir, jid)):
            base = self.legacy_dir   # legacy stored data (before 12-08); `projects/` wins when both hold the id
        return os.path.join(base, jid, *p)

    def read(self, jid):
        try:
            f = open(self.path(jid, "job.json"), encoding="utf-8")
        except ValueError:   # an id no project of ours can have: no project, as an unknown one (never the code's words)
            raise FileNotFoundError(f"no project {jid}") from None
        except (FileNotFoundError, NotADirectoryError):   # the answer names the project, not the folder it would be in
            raise FileNotFoundError(f"no project {jid}") from None
        with f:
            try:
                job = json.load(f)
            except ValueError:
                job = None
        # a damaged or hand-edited job.json (not JSON, or JSON that is not an object) is a project the list does not show
        # either (list() skips it): no project, never a .get() on a string
        if not isinstance(job, dict):
            raise FileNotFoundError(f"no project {jid}")
        return job

    def _write(self, jid, job):
        _write(self.path(jid, "job.json"), job)

    def _drop_tmp(self, jid):
        """Leftover `<path>.tmp` files of the worker's picture and JSON writes, in the folders it writes them in: a run
        killed in the middle of a write leaves one, and with atomic writes that is all it leaves (the final path holds the
        page as it was, or nothing). Removed at the start of a run, so a project never carries the litter. A *.tmp another
        run is writing right now is not this run's to remove — but only one run works on a project at a time (the gate)."""
        removed = 0
        for sub in ("clean", "out", "masks", "layout", "trans"):
            d = self.path(jid, sub)
            try:
                names = os.listdir(d)
            except OSError:
                continue   # a folder this project does not have yet
            for name in names:
                if name.endswith(".tmp"):
                    try:
                        os.remove(os.path.join(d, name))
                        removed += 1
                    except OSError:
                        pass   # gone already, or not ours to remove
        if removed:
            self.log(f"[transapp] {jid}: {removed} leftover temporary file(s) of an interrupted write removed")
        return removed

    def _set(self, jid, **kw):
        with self.edit_lock:
            job = self.read(jid)
            job.update(kw)
            job["updated"] = time.time()
            work = self.work.note(jid, job) if self.work else None
            self._write(jid, job)
        self.notify("project", {"id": jid, "state": job.get("state"), "progress": job.get("progress"),
                                "note": job.get("note", ""), "error": job.get("error", ""),
                                "looks": _looks_event(job.get("looks")),
                                **({"awaiting": job["awaiting"]} if "awaiting" in job else {}),   # 🤖 / ✍ counts
                                **({"other_lang": job["other_lang"]} if "other_lang" in job else {}),   # 🈯 the question
                                **self._signs_public(jid, job), **({"work": work} if work else {})})
        return job

    def _work_public(self, jid, job):
        """{"work": how much is done and whether every page can be read} or {} (work_left.WorkLeft.public)."""
        w = self.work.public(jid, job) if self.work else None
        return {"work": w} if w else {}

    def _signs_public(self, jid, job):
        """🖌 {"signs": what the second round still has to do} or {} (signs_later.SignsLater.public)."""
        s = self.signs.public(jid, job) if self.signs else None
        return {"signs": s} if s else {}

    def pages(self, jid):
        """Every page of the project: the stems of its src/ pictures, in natural order (hidden pages too: the page
        routes, the history and the membership checks find them here)."""
        src = self.path(jid, "src")
        if not os.path.isdir(src):
            return []
        return sorted((os.path.splitext(f)[0] for f in os.listdir(src) if f.lower().endswith(PAGE_EXT)), key=_natural)

    def visible_pages(self, jid, job=None):
        """pages() without the ones the person hid (job.json `hidden`): what the run, every export and every reading
        list use."""
        hidden = _hidden_of(job if job is not None else self.read(jid))
        return [p for p in self.pages(jid) if p not in hidden]

    def list(self):
        out = []
        ids = set(os.listdir(self.dir))
        if os.path.isdir(self.legacy_dir):
            ids.update(os.listdir(self.legacy_dir))   # legacy stored data (before 12-08); a duplicate id is read from `projects/`
        for d in sorted(ids, reverse=True):
            try:
                j = _read(self.path(d, "job.json"))
            except ValueError:   # a folder name that is no project id
                continue
            if not isinstance(j, dict) or "id" not in j:
                continue
            pages = self.pages(d)
            hidden = _hidden_of(j)
            shown = [p for p in pages if p not in hidden]
            j["n_pages"] = len(shown)   # a hidden page is not the project's to read, translate or count as unfinished
            j["n_hidden"] = len(pages) - len(shown)
            od = self.path(d, "out")
            outs = {f[:-4] for f in os.listdir(od) if f.endswith(".png")} if os.path.isdir(od) else set()
            j["n_done"] = sum(1 for p in shown if p in outs)
            if self.work or "work" in j:
                said = self._work_public(d, j)
                j.pop("work", None)
                j.update(said)
            if j.pop("signs", None):
                j.update(self._signs_public(d, _read(self.path(d, "job.json")) or {}))
            out.append(j)
        return out

    # 🎨 the pages' drawings (draw/, transapp/draw.py) belong to the local app: a caller that runs projects for a store
    # without them (headless.Session) switches this off, and then nothing here opens draw/
    drawings = True

    def detail(self, jid):
        job = self.read(jid)
        opts = job.get("options") or {}
        letter = _letter_pages(job)
        hidden = _hidden_of(job)
        pages = []
        for p in self.pages(jid):
            lay = _read(self.path(jid, "layout", p + ".json")) or {}
            tr = (_read(self.path(jid, "trans", p + ".json")) or {}).get("units") or {}
            fit = _read(self.path(jid, "out", p + "_fit.json")) or {}
            looks = letter_write.detail_parts(lay, _read(self.path(jid, "out", p + "_facts.json")))   # 🤖 the agent's lettering
            units = []
            for u in lay.get("units", []):
                e = tr.get(str(u["id"])) or {}
                f = fit.get(str(u["id"]))
                if f is None and "reading" in (e.get("faults") or []) and translate.words_as_drawn(u, opts):
                    f = {"faults": ["reading"]}   # (not lettered, so the report has no entry for it: a word nobody read must not be missed)
                units.append({"id": u["id"], "kind": u.get("kind"), "bbox": u.get("bbox"), "bubble": u.get("bubble") is not None,
                              "box": e.get("box"),                  # ▭ the hand text frame (None = automatic)
                              **({"px": e["px"]} if e.get("box") and e.get("px") else {}),   # the letter size a frame only moved keeps
                              "area": _fit_area(f, lay.get("w"), lay.get("h")),   # where the letters were set last
                              "src": u.get("src", ""), "tr": translate.strip_tag(translate.tr_of(e)), "low": bool(u.get("low")),
                              "keep": bool(e.get("keep", translate.keep_default(u, opts))),
                              # why it is drawn (None = the person's own choice)
                              "keep_why": e.get("keep_why") if translate.chosen(u) is None else None,
                              "art": art_text.left(u, opts),        # 🖼 text on the artwork the project leaves as drawn
                              "fit": _fit_shown(f),
                              "scale": e.get("scale"),              # 🔠 letter size (None = automatic)
                              "font": e.get("font"),                # 🔤 font (None = the project's)
                              "dir": e.get("dir"),                  # ↕ direction (None = the project's)
                              "pending": bool(e.get("redo")),       # waiting to be translated again
                              "hand": bool(u.get("hand")),          # ➕ a text box a person added (removable, SPEC_AddTextBox)
                              **({"no_letters": True} if u.get("no_letters") else {}),   # … and no letters were found in it
                              # its original is a stray letter of the drawing: 🈂 never asks for it (translate.asked)
                              **({"stray": True} if (u.get("src") or "").strip() and not translate.asked(u, opts.get("src")) else {}),
                              "src_read": u.get("src_read"),        # the reader's text before a hand correction
                              **looks(u, e)})                       # 🤖 lettering, look?, facts?, balloon?
            outp = self.path(jid, "out", p + ".png")
            left_n, left_rev = leftover.summary(self.path(jid), p)
            pages.append({"name": p, "src": _srcname(self.path(jid, "src"), p), "w": lay.get("w"), "h": lay.get("h"),
                          "done": os.path.isfile(outp),
                          "v": pic_v(os.stat(outp).st_mtime_ns) if os.path.isfile(outp) else 0,
                          "panels": page_panels(lay),                                 # ▭ the panel frames in force
                          "panels_user": isinstance(lay.get("panels_user"), list),    # … the user's (else the detector's)
                          "units": units,
                          # 🔎 what the finished page still holds in the source's script: the count, and the lettering
                          # revision it was measured at (left_rev 0 = never checked, which is not "clean")
                          "left": left_n, "left_rev": left_rev,
                          # … its check is still to come (left_later.py): the client asks …/left until it is in
                          **({"left_pending": True} if self.left_pending(jid, p) else {}),
                          "hidden": p in hidden})                                     # 🙈 out of the reader and exports
            if who_mod.waits_for_words(job):   # 🤖 / ✍ who translates the page; its lines' counts
                pages[-1].update(who_mod.page_fields(job, p, lay, tr, os.path.isfile(outp)))
            if p in letter:     # 🔤 its lines changed (edit_many) and the picture still shows the text before
                pages[-1]["relettering"] = True
            if self.drawings:   # 🎨 the page's drawing rev (0 = none): the viewer overlays its layers
                pages[-1]["draw"] = draw.rev(self.path(jid), p)
            # ↶ ↷ the page's history: {undo, redo, locked, n} (one small file)
            locked = self.hist_locked(jid, p, job, tr)
            pages[-1]["hist"] = self.hist(jid).summary(p, locked)
            pend = "" if locked else self._pending(jid, p, job, tr)
            if pend and self.hist(jid).index(p) is not None:   # a stopped 🈂 / 🔎: ↶ Undo calls it off (history_step)
                pages[-1]["hist"].update(undo=True, pending=pend)
                if self._model_done(jid, p, pend):   # … or undoes the model's finished part: nothing to redo above it
                    pages[-1]["hist"]["redo"] = False
        said = {**self._signs_public(jid, job), **self._work_public(jid, job)}   # 🖌, and the percentage
        for k in ("signs", "work"):
            job.pop(k, None)
        job.update(said)
        job["pages"] = pages
        job["hidden_pages"] = sum(1 for p in pages if p["hidden"])
        return job

    def left_pending(self, jid, page):
        """Is the page's leftover check still to come (left_later.py)? One that nobody has in work, as after a restart of
        the app, is taken up again."""
        if self.later is None or not leftover.waits_for(self.path(jid), page):
            return False
        self.later.add(jid, [page], calm=False)
        return True

    # ------------------------------------------------------------ ↶ ↷ the page history (transapp/history.py)
    def hist(self, jid):
        return history.History(self.path(jid), drawings=self.drawings, names=self.box_names, caps=self.box_caps)

    def hist_locked(self, jid, page, job=None, tr_units=None):
        """Why the page's history cannot step now: "running" (the project is being worked on), "waiting" (the page waits
        for the translator model: a page redo in the queue, or a line marked to be translated again), "no_base" (the
        page has never been lettered), else ""."""
        job = job if job is not None else self.read(jid)
        state = job.get("state")
        if self.current == jid or jid in self.page_work \
                or (state in STATES_ACTIVE and state != "queued" and jid not in self.queue):
            return "running"
        # waiting only while the project is in the queue: after a ⏹ Stop or a failed run nothing is coming, and ↶ Undo
        # takes the page back to what it was (history_step)
        if jid in self.queue and self._pending(jid, page, job, tr_units):
            return "waiting"
        h = self.hist(jid)
        if h.index(page) is None and not h.lettered(page):
            return "no_base"
        return ""

    def _pending(self, jid, page, job, tr_units=None):
        """What the translator model still owes this page: "read" / "translate" (🔎 Re-read page / 🈂 Re-translate page
        was asked and has not ended well), "line" (lines marked to be translated again), else ""."""
        for r in job.get("redo") or []:
            if isinstance(r, dict) and r.get("page") == page and r.get("what") in ("read", "translate"):
                return r["what"]
        if tr_units is None:
            tr_units = (_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}
        return "line" if any(isinstance(v, dict) and v.get("redo") for v in tr_units.values()) else ""

    @contextlib.contextmanager
    def _page_job(self, jid, pages=None):
        """One request at a time erases / letters a project's page outside its run, and never while the run has the
        project: the run waits for a request that got in first (_run_one), a second request is told to wait.
        `pages` = the only pages it touches (None: any): their leftover checks end, and the pages it leaves with a check
        still to come are checked after it (left_later.py)."""
        with self.cv:
            while jid in self.swap:   # (its signs' new letters: a moment)
                self.cv.wait(1)
            if self.current == jid or jid in self.page_work:
                raise Busy(NOT_NOW)
            self.page_work.add(jid)
        try:
            if self.later:
                self.later.drop(jid, pages)
            yield
        finally:
            with self.cv:
                self.page_work.discard(jid)
                held = jid in self.hold_signs
                self.hold_signs.discard(jid)
                self.cv.notify_all()
            if self.later:
                self.later.scan(jid, pages)
            if self.signs:
                if held:
                    self.signs.hold(jid)   # (⏹ Stop was pressed meanwhile: the round rests, ▶ Continue goes on with it)
                self.signs.back(jid, pages)   # (🖌 a sign that is again what it was when it was to be planned)
                self.signs.scan(jid)   # (… and a round that looked for its next page while this one was lettered goes on)

    @staticmethod
    def _step_waits(h, page):
        """Does the page wait at a step of its history (History.waits), not lettered yet? A finished page read or translated
        again in the online service that waits for its quote, on a person's own computer when it came with a project file.
        Nothing is laid over it, as over a page whose 🈂 / 🔎 has not run: ▶ Continue letters it, ↶ gives the finished page
        back. (Lettered since, by a run that did not come to its end: the next change takes that in first.)"""
        return h.waits(page) and not h.lettered(page)

    def _page_failed(self, jid, page, e):
        """A page's erase / lettering outside a run failed. The project must not stay "lettering" (nothing would end
        that state), and the page's picture no longer shows its text: the picture goes, the project says why, and
        ▶ Continue letters the page again."""
        for f in (page + ".png", page + "_fit.json"):
            try:
                os.remove(self.path(jid, "out", f))
            except OSError:
                pass
        if jid in self.queue:
            self._set(jid, state="queued", progress=None, note="")
        else:
            # the worker's own words are for the log: a page's stored error is what a client reads (the CUDA text for an
            # out-of-memory error, and no path of this computer)
            self._set(jid, state="failed", progress=None, note="", error=f"page {page}: {_plain_error(e)}")

    def _hist_page(self, jid, page):
        self.read(jid)   # the project exists (raises otherwise)
        history.check_page(page)
        if page not in self.pages(jid):
            raise history.HistoryError("no_page", "no such page in this project", 404)
        return self.hist(jid)

    def history(self, jid, page):
        """↶ ↷ The page's history: {page, cursor, steps: [{id, who, what, n?, t, undone}], can_undo, can_redo, locked}."""
        h = self._hist_page(jid, page)
        return self._hist_view(h, jid, page)

    def _hist_view(self, h, jid, page, job=None):
        """history()'s answer. A page whose 🈂 / 🔎 was stopped or failed (nothing queued) can be undone although no
        step was made: `pending` names what ↶ Undo would call off."""
        job = job if job is not None else self.read(jid)
        locked = self.hist_locked(jid, page, job)
        v = h.view(page, locked)
        pend = "" if locked else self._pending(jid, page, job)
        if pend and h.index(page) is not None:
            v["can_undo"], v["pending"] = True, pend
            if self._model_done(jid, page, pend):   # its finished work is the newest state: nothing to redo over it
                v["can_redo"] = False
        if self.box_undo:   # ↶ ↷ the steps that move letting nothing (`free`), and the groups (`g`): _hist_free
            # (a page a stopped store write left otherwise: as its saved pages put it back first, hist_plan's "mend"; text
            # on disk no step holds and no saved page to put it back: hist_plan letters the page for any step, a hide /
            # show one too)
            mend = self._hist_mend(h, page, {}, standin=self.box_standin) if not locked and not pend else None
            self._hist_free(h, page, v, free=not locked and not pend and (mend is not None or not self._unrecorded(h, page)),
                            files=mend["want"] if mend else None)
        return v

    # ------------------------------------------------------------ ↶ ↷ a step's saved page (history.py box_* / rec_*)
    box_undo = False   # switched on by the caller (headless.Session.keep_box_undo; saved_pages.Keeper on your own PC);
    # off: nothing of it is kept or read
    keeper = None      # saved_pages.Keeper: the app on your own PC keeps each step's saved page (None: the caller does)
    # (the caller's, for the next ➕ addbox: page -> (n, taken): the page's n marks of boxes that used one of its
    # places, and taken(unit id, frame) -> True when a box with that id and frame is one of them;
    # headless.Session.keep_box_undo. None: the next free id, as the local app gives it)
    box_used = None
    # (the caller's, for history()'s `free` mark: path -> True when the empty file there stands in for one with content
    # that the caller did not fetch; headless.Session.keep_box_undo. None: every file hashed)
    box_standin = None
    # (the caller's: the project's key for the names of the saved pages' blobs, history.History `names`;
    # headless.Session.keep_box_undo. None: a blob is named by its content's sha256)
    box_names = None
    # (the caller's: the bytes of saved pages a page and a project keep, history.History `caps`; saved_pages.Keeper)
    box_caps = None
    BOX_ID_TOP = 10 ** 9   # an added box's id stays below this (a line's number: at most 9 digits, as edits send it)
    FREE_WHAT = ("hide", "show")   # steps whose ↶ / ↷ letters nothing (the page's mark only): free, with no record

    def _box_fresh(self, page, uid, bbox):
        """➕ The id a new added box takes: `uid` (the next free one), or the first after it that box_used does not name
        (a box ↶ took away, added again with the same frame, would have its id and so its mark and place: it takes one
        of its own). The page's n marks name at most n ids for one frame, so one of uid … uid + n is free: at most n + 1
        tries, however many marks the page has. None found below BOX_ID_TOP (never, but for a caller that names more ids
        than it has marks) is a refusal before anything is written (ValueError: the page
        says the box was not added and nothing changed), never a crash. -> the id."""
        used = self.box_used
        if not callable(used):
            return uid
        n, taken = used(page)
        for cand in range(uid, min(uid + max(0, int(n)) + 1, self.BOX_ID_TOP)):
            if not taken(cand, bbox):
                return cand
        raise ValueError("box: no line number left for another text box on this page")

    def _hist_free(self, h, page, v, free=True, files=None):
        """history()'s `free` marks (box_undo): the page's next step to undo and the next to redo, when moving it letters
        nothing - a hide / show step, or a step whose saved page puts the page back (box_ready; an empty file taken as
        the one named only where box_standin names it a stand-in; `files`: the page's files as its saved pages put them
        back first, _hist_mend) - and each step's group `g` (a change over many pages that moves as one: group_of)."""
        idx = h.index(page) or {"steps": []}
        for s, e in zip(idx["steps"], v["steps"]):
            if isinstance(s.get("g"), str):
                e["g"] = s["g"]
        for back, i in ((True, v["cursor"] - 1), (False, v["cursor"])) if free else ():
            if 0 <= i < len(v["steps"]) and (v["steps"][i].get("what") in self.FREE_WHAT
                                              or h.box_ready(page, back, standin=self.box_standin, files=files)):
                v["steps"][i]["free"] = True

    def rec_keep(self, jid, pages):
        """Before a change of these pages (an edit, a change over many pages, lines lettered, a page translated or read
        again, ➕): each lettered page the model owes nothing, kept as it is (History.rec_keep), so that the step the
        change makes gets its saved page (rec_seal). -> {page: keep} (a page left out keeps nothing; never raises: the
        change itself refuses what it refuses)."""
        out = {}
        if not self.box_undo:
            return out
        for page in pages or []:
            try:
                page = self._known_page(jid, page)
                h = self.hist(jid)
                if not h.lettered(page) or self._pending(jid, page, self.read(jid)):
                    continue
                k = h.rec_keep(page)
                if k is not None:
                    out[page] = k
            except Exception:   # noqa: BLE001
                continue
        return out

    def rec_seal(self, jid, keeps, group=False, unit=None, forget=False):
        """After the change and its lettering (or its run's end): the record of the step each kept page got
        (History.rec_seal: only when the history agrees with the files and the model owes the page nothing; a page that
        now waits for its quote has one too, History.waits). `group`
        (a change over many pages): the new steps of two or more pages become one group, which ↶ / ↷ move as one
        (history_box). `unit` = an added box's line id. `forget` (the change failed or was refused) and a page still
        owed a lettering (its "letter" entry): no record, the blobs the keep wrote go. A record that cannot be written is
        told in the log; the change stays (its undo is then the one that letters the page, free too). -> {page: the step's id}
        of the records written."""
        out, made = {}, {}
        if not keeps:
            return out
        h = self.hist(jid)
        for page, keep in keeps.items():
            try:
                with h.lock(page):
                    job = self.read(jid)
                    owed = any(isinstance(r, dict) and r.get("page") == page for r in job.get("redo") or [])
                    if not forget and not owed and not self._pending(jid, page, job) and (h.lettered(page) or h.waits(page)):
                        sid = h.rec_seal(page, keep, unit)
                    else:
                        sid = h.rec_forget(page, keep)
                    if sid:
                        out[page] = sid
                    idx = h.index(page) or {"steps": [], "cursor": 0}
                    if idx["steps"] and idx["cursor"] == len(idx["steps"]) and int(idx["steps"][-1]["id"][1:]) > keep["seq"]:
                        made[page] = idx["steps"][-1]["id"]   # (the page's step of this change: one group below)
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.log(f"[transapp] page {page}: the step's saved page was not kept: {e}")
        if group and len(made) >= 2:
            try:
                h.group_mark(made, "g" + os.urandom(6).hex())
            except (OSError, ValueError) as e:
                self.log(f"[transapp] the pages' steps were not made one: {e}")
        if out:   # the project's saved pages within their bound (the oldest steps' go first, these last)
            try:
                h.rec_cap_all(self.pages(jid), fresh=set(out.items()))
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.log(f"[transapp] the project's saved pages were not bounded: {e}")
        return out

    def box_keep(self, jid, page):
        """Before ➕ addbox: the page kept as it is (rec_keep). -> {"page", "keeps"} or None (none kept)."""
        k = self.rec_keep(jid, [page])
        return {"page": next(iter(k)), "keeps": k} if k else None

    def box_seal(self, jid, keep, unit):
        """After ➕ addbox (its lettering done, or its run ended): the record of the box's step (rec_seal with the box's
        line id). -> the step's id, or None."""
        return self.rec_seal(jid, keep["keeps"], unit=unit).get(keep["page"])

    def hist_plan(self, jid, page, op, step=None, refuse=False):
        """What ↶ (op "undo") / ↷ ("redo") of the page would do, from the project's own history and files (strict: every
        file hashed): {"pages": the pages that move (the page, or every page of a whole group: group_of), "letter": those
        among them that are lettered again (no saved page puts them back; a page the model owes work, or whose text on
        disk no step holds and no saved page puts back: _unrecorded, _hist_mend), "mend": those among them that are put
        back first as their history has them, from their saved pages (a store write that stopped half-way: _hist_mend,
        nothing lettered), "boxes": the pages whose step added a text box}. A move is free whatever the plan says: `letter`
        is the service's own cost, never a price. None: box_undo is off, or the history refuses
        (locked, nothing to move, `step` = another step than the next one) - with `refuse`, that refusal is raised
        instead (HistoryError history_locked / no_undo / no_redo / no_page, as history_step would refuse it: nothing is
        changed)."""
        if not self.box_undo or op not in ("undo", "redo"):
            return None
        back = op == "undo"
        try:
            h = self._hist_page(jid, page)
            job = self.read(jid)
            locked = self.hist_locked(jid, page, job)
            if locked:
                raise history.HistoryError("history_locked", f"this page's history is locked ({locked})", locked=locked)
            if step is not None:
                h.expect(page, back, step)
            if h.waits(page):   # (lettered since, by a run that did not come to its end: _hist_after_run)
                h.wait_take(page)
            # a page the model owes work: lettered again, the page alone. A page a store write that stopped
            # half-way left otherwise than its history has it (its text on disk no step holds, its picture gone): put
            # back from its saved pages first, free (_hist_mend; "mend"); when none proves the state in force, its text
            # is a stray one that history_box sets aside before the step moves, lettering the page, the page alone
            if self._pending(jid, page, job):
                return {"pages": [page], "letter": [page], "mend": [], "boxes": []}
            mend = {}
            stray = self._hist_mend(h, page, mend) is None and self._unrecorded(h, page)
            pages = [page] if stray else h.group_of(page, back, self.pages(jid))
            if any(self.hist_locked(jid, p, job) or self._pending(jid, p, job)
                   or (self._hist_mend(h, p, mend) is None and self._unrecorded(h, p)) for p in pages[1:]):
                pages = [page]
            letter, boxes = [], []
            for p in pages:
                idx = h.index(p)
                if not idx or (back and idx["cursor"] == 0) or (not back and idx["cursor"] >= len(idx["steps"])):
                    raise history.HistoryError("no_undo" if back else "no_redo", "nothing to move on this page")
                s = idx["steps"][idx["cursor"] - 1 if back else idx["cursor"]]
                r = mend.get(p)
                if s.get("what") == "addbox":
                    boxes.append(p)
                if (p == page and stray) or (s.get("what") not in self.FREE_WHAT
                                             and h.box_ready(p, back, files=r["want"] if r else None) is None):
                    letter.append(p)
            return {"pages": pages, "letter": letter, "mend": [p for p in pages if mend.get(p) and mend[p]["put"]],
                    "boxes": boxes}
        except history.HistoryError:
            if refuse:
                raise
            return None
        except (OSError, ValueError):
            return None

    @staticmethod
    def _unrecorded(h, page):
        """Is the page's text on disk other than the text in force, with no step for it (what _hist_catch_up makes a
        step before a step moves under it)? -> bool."""
        st = h.text_state(page)
        if st["layout"] is None or st["trans"] is None:
            return False
        snap = h.text_in_force(page)
        return snap is not None and snap != st

    def _hist_mend(self, h, page, memo, standin=None):
        """A page that a store write which stopped half-way left otherwise than its history has it - its text on disk no
        step holds (_unrecorded), or its lettered picture gone - and the saved pages that put it back (History.box_repair:
        the state in force, nothing erased or lettered, no step). `memo` = {page: answer}: asked once a page. `standin`:
        box_repair's (the blobs not fetched yet). -> False: neither (nothing to mend); None: no saved page proves the
        state in force; else box_repair's answer ({"want", "put", "need"})."""
        if page not in memo:
            stray = self._unrecorded(h, page) or (h.index(page) is not None and not h.lettered(page))
            memo[page] = h.box_repair(page, standin=standin) if stray else False
        return memo[page]

    def hist_mend_need(self, jid, page, op):
        """Before hist_plan, while the saved pages' blobs are not fetched (box_standin names them): the blobs that putting
        back the pages of the move (the page, or its whole group: group_of) as their history has them would need
        (_hist_mend). -> [hist/<page>/… paths relative to the project folder] ([] when none needs it)."""
        if not self.box_undo or op not in ("undo", "redo"):
            return []
        try:
            h = self._hist_page(jid, page)
            out, memo = [], {}
            for p in h.group_of(page, op == "undo", self.pages(jid)):
                r = self._hist_mend(h, p, memo, standin=self.box_standin)
                out += [f"hist/{p}/{n}" for n in (r["need"] if r else [])]
            return out
        except (history.HistoryError, OSError, ValueError):
            return []


    def box_ready(self, jid, page, op, step=None):
        """Would ↶ (op "undo") / ↷ ("redo") of the page letter nothing (hist_plan: every page it moves put back from
        its saved page, or a hide / show step)? -> bool."""
        plan = self.hist_plan(jid, page, op, step)
        return plan is not None and not plan["letter"]

    def history_box(self, jid, page, op, step=None, letter=()):
        """↶ / ↷ one step as hist_plan says: every page it moves (the page, or its whole group) - its "mend" pages first
        put back as their history has them (History.box_repair), those with a saved page put back from it, nothing
        erased or lettered (History.box_move), the others as history_step moves them (a hide / show step: its mark; else
        lettered again, which gives the step its saved page: _own_letter; such a page's text on disk that no step holds
        set aside first: _hist_stray). `letter` = the pages the caller's plan letters again: a plan that would letter any
        other page is refused before anything moves (no_undo / no_redo), as is one that cannot be made. Refused
        (HistoryError) as history_step refuses. -> history()."""
        if op not in ("undo", "redo"):
            raise ValueError("op: undo or redo")
        if step is not None and not (isinstance(step, str) and history.STEP_ID.match(step)):
            raise ValueError("step: the id of a step of the page's history, such as s0003")
        h = self._hist_page(jid, page)
        locked = self.hist_locked(jid, page)
        if locked:
            raise history.HistoryError("history_locked", f"this page's history is locked ({locked})", locked=locked)
        plan = self.hist_plan(jid, page, op, step)
        if plan is None:
            if step is not None:
                h.expect(page, op == "undo", step)
            raise history.HistoryError("no_undo" if op == "undo" else "no_redo", "nothing to move on this page")
        if not set(plan["letter"]) <= set(letter or ()):
            raise history.HistoryError("no_undo" if op == "undo" else "no_redo",
                                       "this step's saved page is not there, or the page changed since")
        back, letter = op == "undo", plan["letter"]
        # the pages put back from their saved page first, then those lettered again (a lettering that fails leaves the
        # others moved: each page's history and files stay one with the other). A page in "mend" is first put back as
        # its history has it from its saved pages (a store write that stopped half-way: History.box_repair, nothing
        # lettered); a page to letter whose text on disk no step holds sets that text aside (_hist_stray)
        for p in [p for p in plan["pages"] if p not in letter] + [p for p in plan["pages"] if p in letter]:
            idx = h.index(p) or {"steps": [], "cursor": 0}
            i = idx["cursor"] - 1 if back else idx["cursor"]
            # (a page the model owes work may have no step to move: history_step calls that work off)
            s = idx["steps"][i] if 0 <= i < len(idx["steps"]) else {"id": None}
            step_after, keep = False, None
            try:
                with self._page_job(jid, [p]), h.lock(p):
                    # (a page the model owes work: history_step's own way - lettered, never mended)
                    pend = self._pending(jid, p, self.read(jid))
                    if pend and p not in letter:
                        raise history.HistoryError("no_undo" if back else "no_redo", "the model owes this page work")
                    if p in plan["mend"]:
                        if h.box_repair(p, apply=True) is None:   # (its blobs not whole now: nothing written)
                            raise history.HistoryError("no_undo" if back else "no_redo",
                                                       "this page's saved pages are not there, or the page changed since")
                    elif p in letter and not pend and self._unrecorded(h, p):
                        self._hist_stray(jid, h, p, back, s["id"])
                        self._own_letter(h, p, s["id"], back, None)
                        continue
                    if p in letter or s.get("what") in self.FREE_WHAT:
                        step_after = True   # (history_step takes the project's page hold itself)
                        keep = self._own_keep(h, p) if p in letter and not pend else None
                    else:
                        h.box_move(p, back, standin=self.box_standin)
                        self._set(jid)   # the page is told (event stream) as after an edit
            except Busy:
                raise history.HistoryError("history_locked", "this page's history is locked (running)",
                                           locked="running") from None
            if step_after:
                cur = (h.index(p) or {}).get("cursor")
                self.history_step(jid, p, op, s["id"])
                if p in letter:   # (called off: no step moved, the text in force was lettered)
                    moved = (h.index(p) or {}).get("cursor") != cur
                    self._own_letter(h, p, s["id"] if moved else None, back, keep)
        return self._hist_view(h, jid, page)

    def line_back(self, jid, page, unit):
        """☑ "Undo this change" of one line: before which of the page's own steps did the line have what `unit` says of it
        (_line_was, as the page reads a line)? The newest such step that changed the line, is not itself such an undo and
        whose change the line still shows: one that was changed again since is not taken back this way, but for changes an
        agent made (its words, then its letter size: one finished mark on the page, whose "before" is the line before the
        first of them; web/marks_cloud.js changedSet): the way back leads through the agent's own changes only, and ends at
        a person's that one of them wrote over. `unit` only says which change is meant: the edit to make carries the
        history's own values, so nothing a sender writes is ever lettered. -> {"step": its id, "unit": that edit's line},
        or None (the page's history does not hold these values, the line is not on the page now or reads otherwise by now,
        the page's history is locked)."""
        try:
            h = self._hist_page(jid, page)
            if self.hist_locked(jid, page) or self._pending(jid, page, self.read(jid)):
                return None
        except history.HistoryError:
            return None
        k = str(unit.get("id"))

        def line(st):
            u = next((u for u in ((st or {}).get("layout") or {}).get("units") or [] if isinstance(u, dict) and str(u.get("id")) == k), None)
            return None if u is None else (u, ((st.get("trans") or {}).get("units") or {}).get(k) or {})

        opts = self.read(jid).get("options") or {}
        here = line(h.text_state(page))
        if here is None:
            return None
        steps = h.texts(page)   # [(step or None, its text)] up to the cursor, the base first
        at = _line_was(*here, opts)   # the line as it is; then as it was before each of the agent's changes that led there
        for i in range(len(steps) - 1, 0, -1):
            s, now, was = steps[i][0], line(steps[i][1]), line(steps[i - 1][1])
            if now is None or was is None or now == was or s.get("back") or _line_was(*now, opts) != at:
                continue
            back = _line_was(*was, opts)
            if back["look"] is False or not _line_meant(back, unit, was[0], opts):   # (False: SVG, it cannot be sent back)
                if s.get("who") == "agent":
                    at = back
                continue
            if back["look"] is None and (not here[1].get("look") or (was[1].get("look") or {}).get("by") == "model"):
                del back["look"]   # (no own lettering then or now: nothing to say of one; a caption's: letter_write.new_text)
            return {"step": s["id"], "unit": _AsBefore({"id": int(k), **back}, was[1])}
        return None

    def line_back_done(self, jid, page, sid):
        """... after it was made and lettered: the new step says which one it took back (so it is never taken back this way
        itself)."""
        self.hist(jid).step_back(page, sid)

    def _own_keep(self, h, page):
        """Before a ↶ / ↷ that letters the page: its files as they are (History.rec_keep), or None (never raises)."""
        try:
            return h.rec_keep(page) if h.lettered(page) or h.waits(page) else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _own_letter(self, h, page, sid, back, keep):
        """After it: the step's saved page, so its next move letters nothing (History.rec_moved; `sid` None: no step
        moved). A saved page that cannot be written is told in the log; the move stays."""
        try:
            h.rec_moved(page, sid, back, keep)
        except (OSError, ValueError, LookupError, TypeError) as e:
            self.log(f"[transapp] page {page}: the step's saved page was not kept: {e}")

    def _hist_stray(self, jid, h, page, back, sid):
        """↶ / ↷ (lettered again) of a page whose text on disk no step holds and no saved page puts back (a store
        write that stopped half-way, with no record of the state in force): that text is set aside - the text in force
        back (History.restore, no step: the change that never got its step is not made one) - then the step the caller
        means moves, and the page is lettered once (erased again first when what it erases differs from the text set
        aside). Under the project's and the page's lock (history_box). Refused as history_step refuses."""
        h.expect(page, back, sid)
        stray = h.text_state(page)
        put = h.restore(page)["text"]
        res = h.move(page, back)
        if res.get("hide") is not None:   # 🙈 a hide / show step: its mark; the text in force is what is lettered
            self._write_hidden(jid, page, res["hide"])
        text = res["text"] or put
        self._relayer(jid, page, self.read(jid),
                      {"before": stray, "after": text["after"], "masks": put["masks"] or text["masks"]})

    def history_move(self, jid, page, op, step=None):
        """↶ / ↷ as the page's buttons ask for it here: with saved pages (saved_pages.Keeper) the step that has them puts
        them back exactly (history_box; a step without letters the page again, which costs nothing on your own PC), else
        history_step."""
        if self.keeper is None or op not in ("undo", "redo"):
            return self.history_step(jid, page, op, step)
        if step is not None and not (isinstance(step, str) and history.STEP_ID.match(step)):
            return self.history_step(jid, page, op, step)   # (its own refusal)
        plan = self.hist_plan(jid, page, op, step)
        h = self.hist(jid)
        was = [h.lettered(p) for p in (plan["pages"] if plan else [page])]
        if plan is None or plan["letter"] == [page] == plan["pages"]:   # nothing saved: as without a Keeper
            out = self.history_step(jid, page, op, step)
        else:
            out = self.history_box(jid, page, op, step, letter=plan["letter"])
        if [h.lettered(p) for p in (plan["pages"] if plan else [page])] != was and self.read(jid).get("state") not in STATES_ACTIVE:
            # (to or from a page that waited in the online service when its project was saved: only ▶ Continue letters that one)
            from . import projfile
            projfile.settle_state(self, jid)
        return out

    def _model_done(self, jid, page, pend):
        """Did the model finish its part of a 🈂 / 🔎 that is still pending (its lines are on disk; the lettering failed
        or the run was stopped after it)? Lines marked for the model are never done (the run clears every mark at once)."""
        return pend in ("read", "translate") and isinstance(_read(self.path(jid, "trans", page + ".json")), dict) \
            and isinstance(_read(self.path(jid, "layout", page + ".json")), dict)

    def history_step(self, jid, page, op, step=None):
        """↶ Undo (op "undo") or ↷ redo (op "redo") one step of the page's history. A text step puts the page's lines
        back and letters the page again (CPU; erased again first when the found text or the kept lines differ from what
        was there); a drawing step puts the drawing back under a new rev. A page whose 🈂 Re-translate / 🔎 Re-read (or
        lines sent to the model) did not end — the project was stopped or failed, nothing is queued: what the model
        finished (its lines are on disk, only the lettering failed or the run stopped after them) first becomes the
        model's step, and the step moves over it as over any other (↷ brings it back); what it did not finish is called
        off by ↶ Undo: the page gets back the text in force and is lettered again, no step moves (the answer says
        `cancelled`); ↷ redo there calls it off as well. `step` (optional): the id of the step the caller means (the
        one its list shows as the next to undo / redo), checked against the history as it is when the request comes in:
        another one -> no_undo / no_redo, nothing changed. Refused (HistoryError): locked (history_locked), nothing to
        undo / redo (no_undo / no_redo), no such page (no_page). -> history() after it."""
        if op not in ("undo", "redo"):
            raise ValueError("op: undo or redo")
        if step is not None and not (isinstance(step, str) and history.STEP_ID.match(step)):
            raise ValueError("step: the id of a step of the page's history, such as s0003")
        h = self._hist_page(jid, page)
        locked = self.hist_locked(jid, page)
        if locked:
            raise history.HistoryError("history_locked", f"this page's history is locked ({locked})", locked=locked)
        cancelled = ""
        try:
            with self._page_job(jid, [page]), h.lock(page):
                job = self.read(jid)
                if step is not None:
                    h.expect(page, op == "undo", step)
                self._erased_hold(jid, page)
                pend = self._pending(jid, page, job) if h.index(page) is not None else ""
                if self._model_done(jid, page, pend):
                    if op == "redo":   # nothing undone lies above the model's finished work (it is the newest state)
                        raise history.HistoryError("no_redo", "nothing to redo on this page")
                    # the model's finished work becomes its step, undone below like any other step (work that came out
                    # the same as the text in force makes no step: then the 🈂 / 🔎 is called off as below)
                    if self._hist_catch_up(h, jid, page, job):
                        job = self.read(jid)
                        self._set(jid, redo=[r for r in job.get("redo") or [] if not (isinstance(r, dict) and r.get("page") == page)])
                        job, pend = self.read(jid), ""
                if pend and op == "undo":
                    res, cancelled = h.restore(page), pend
                else:
                    if not pend:
                        self._hist_catch_up(h, jid, page, job)
                        job = self.read(jid)
                    res = h.move(page, op == "undo")
                if pend:   # what was asked of the model for this page is off (the text put back holds no mark)
                    self._set(jid, redo=[r for r in job.get("redo") or [] if not (isinstance(r, dict) and r.get("page") == page)])
                    job = self.read(jid)
                if res.get("hide") is not None:   # 🙈 a hide / show step: the page's mark goes back (no lettering)
                    self._write_hidden(jid, page, res["hide"])
                elif res["text"] is not None:
                    self._relayer(jid, page, job, res["text"])
                else:
                    self._set(jid)   # the page is told (event stream) as after an edit
        except Busy:
            raise history.HistoryError("history_locked", "this page's history is locked (running)", locked="running") from None
        v = self._hist_view(h, jid, page)
        if cancelled:
            v["cancelled"] = cancelled
        return v

    def _hist_catch_up(self, h, jid, page, job):
        """Text on disk that differs from the snapshot in force with no step for it becomes a step now, before another
        change is laid over it or a step moves under it. When model work was pending for the page (a 🈂 / 🔎 in
        job["redo"], lines sent to the model: a run cut off after the model's part) it is the model's step, and the page
        no longer counts as asked of the model. With nothing pending (a store write that stopped half-way, a hand edit
        whose step was not kept) it is a "user" step: nothing is lost and no change is credited to the model.
        -> the step made, or None."""
        if h.waits(page):   # (a page that waited for its quote: what it is now is that step's own, no other one)
            h.wait_take(page)
            return None
        st = h.text_state(page)
        if h.index(page) is None or st["layout"] is None or st["trans"] is None:
            return None
        # (a "letter" entry is no model work: text it left without a step is a hand change, below)
        mine = [r for r in job.get("redo") or [] if isinstance(r, dict) and r.get("page") == page and r.get("what") != "letter"]
        marked = self._pending(jid, page, {}) == "line"
        if mine or marked:
            what = {"read": "reread", "translate": "retranslate"}.get(mine[0].get("what") if mine else None, "line")
            step = self._hist_record(h, page, "model", what, ["text"], masks=what == "reread")
            if step and mine and not marked:
                self._set(jid, redo=[r for r in job.get("redo") or [] if r not in mine])
            return step
        kind = _edit_kind(h.text_in_force(page) or {}, st) or ("edit", None)   # (record() leaves out a text that is the same)
        return self._hist_record(h, page, "user", kind[0], ["text"], kind[1])

    def _relayer(self, jid, page, job, text):
        """After a text part came back: erase the page again when what is erased differs (another reading of the page,
        a line's keep flag), then letter it (as 💾 Apply does)."""
        opts = job.get("options") or {}
        was, now = (erased.state(t.get("layout"), t.get("trans"), opts) for t in (text["before"], text["after"]))
        again = text["masks"] or was != now or self._erase_owed(jid, page)
        before = job.get("state")
        try:
            if again:
                self._erase_again(jid, [page])
            self._worker(jid, "typeset", [page], "lettering", later=True)
        except Exception as e:
            self._page_failed(jid, page, e)
            raise
        self._page_faults(jid, page)
        more = self._lettered(jid, [page])   # (🤖 / ✍ an awaiting project stays awaiting: who.rest_fields)
        self._set(jid, **who_mod.rest_fields(self, jid, before, more.get("redo")), progress=None, note="", **more)

    def _lettered(self, jid, pages):
        """Pages lettered just now by a request: their "letter" entries (edit_many) leave job["redo"].
        -> {"redo": the list without them} for _set, or {} when none named them."""
        redo = self.read(jid).get("redo") or []
        left = [r for r in redo if not (isinstance(r, dict) and r.get("what") == "letter" and r.get("page") in pages)]
        return {"redo": left} if len(left) != len(redo) else {}

    def _line_redo_done(self, jid, pages, more=None):
        """Lines waiting to be translated again were given their text by hand (💾 Apply, the agent's letter_lines): the
        pages among `pages` with no such line left lose their "line" entry in job["redo"]. `more` = _lettered's answer
        (its list is the starting point when it has one). -> `more` with "redo" when the list changed."""
        more = dict(more or {})
        redo = more["redo"] if "redo" in more else (self.read(jid).get("redo") or [])
        done = {p for p in pages if self._pending(jid, p, {}) != "line"}   # ({}: the lines on disk only)
        left = [r for r in redo if not (isinstance(r, dict) and r.get("what") == "line" and r.get("page") in done)]
        if len(left) != len(redo):
            more["redo"] = left
        return more

    # ------------------------------------------------------------ 🧽 a page's erase against what it letters
    def _unerased(self, jid, page):
        """Pieces the page letters now that its erase kept (inpaint.unerased: the erase runs before the translation,
        which may letter an unsure piece, such as a sound effect with 🔊 on): their source letters are still on the
        erased page. [] for a page without an erase report (not erased yet, or erased before the report existed)."""
        from .worker import inpaint   # late: numpy + Pillow, no model is loaded
        try:
            return inpaint.unerased(self.path(jid), page)
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.log(f"[transapp] page {page}: the erase report could not be read: {e}")
            return []

    def _erase_owed(self, jid, page):
        """Before a page is lettered: must it be erased first? It has no erased page (the letterer would set its lines
        over the source picture), or its erased page is another state's: its report names other lines than the page
        erases now (erased.whole). A piece the translation letters although the erase kept it, one kept as drawn that was
        erased, and whatever the app's end, a Stop or a full disk left between a change of the lines and the erase after
        it: the files say it, not the run's memory. Lettered as it is, old letters would stand under the new ones, or a
        line kept as drawn would stay wiped. False for a page not read yet, or erased before the report existed. An
        erase for this is no change of the page: no step."""
        try:
            rep, lay = _read(self.path(jid, "clean", page + ".json")), _read(self.path(jid, "layout", page + ".json"))
            if not lay:
                return False
            if not os.path.isfile(self.path(jid, "clean", page + ".png")):
                return True
            if not isinstance((rep or {}).get("units"), dict):
                return False
            return not erased.whole(lay, _read(self.path(jid, "trans", page + ".json")), self.read(jid).get("options") or {}, rep)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            self.log(f"[transapp] page {page}: the erase report could not be read: {e}")
            return False

    def _erased_key(self, jid, page):
        """-> (the digest of the page's state as its erase depends on it, its layout, its lines, the options), the digest
        None when the page is not read yet or a file of it cannot be read."""
        lay, tr = _read(self.path(jid, "layout", page + ".json")), _read(self.path(jid, "trans", page + ".json"))
        opts = self.read(jid).get("options") or {}
        return erased.key(lay, tr, opts, self._erased_from(jid, page)) if lay else None, lay, tr, opts

    def _erased_from(self, jid, page):
        """The pictures a page is erased from: its source and its two masks."""
        return [self.path(jid, "src", _srcname(self.path(jid, "src"), page)),
                self.path(jid, "masks", page + "_text.png"), self.path(jid, "masks", page + "_bubbles.png")]

    def _erased_hold(self, jid, page):
        """Before a change: the page's erased picture is kept in memory, so the state it leaves now can come back without
        the eraser (↶ ↷, a line kept as drawn and lettered again, a box removed). Only a finished page whose erase report
        names what this state erases, and which is no older than what it was erased from (a mask written after it: its
        erase is still owed). Never fails a change."""
        if self.erased is None or not os.path.isfile(self.path(jid, "out", page + ".png")):
            return
        try:
            k, lay, tr, opts = self._erased_key(jid, page)
            if k is None or self.erased.has(k):
                return
            made = os.path.getmtime(self.path(jid, "clean", page + ".png"))
            if any(os.path.getmtime(f) > made for f in self._erased_from(jid, page)):
                return
            with open(self.path(jid, "clean", page + ".json"), "rb") as f:
                report = f.read()
            if erased.whole(lay, tr, opts, json.loads(report)):
                with open(self.path(jid, "clean", page + ".png"), "rb") as f:
                    self.erased.put(k, f.read(), report)
        except FileNotFoundError:   # (not erased yet, or erased before the report existed)
            pass
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.log(f"[transapp] page {page}: its erased picture was not kept: {_plain_error(e)}")

    def _erased_back(self, jid, page):
        """The page's erased picture for the state it is in now, from memory. -> False: it must be erased."""
        if self.erased is None:
            return False
        try:
            k = self._erased_key(jid, page)[0]
            held = self.erased.get(k) if k else None
            if held is None:
                return False
            # (the report first, as the eraser does: a picture without one passes for a page from before the reports)
            erased.write(self.path(jid, "clean", page + ".json"), held[1])
            erased.write(self.path(jid, "clean", page + ".png"), held[0])
            return True
        except (OSError, ValueError, TypeError, AttributeError) as e:
            self.log(f"[transapp] page {page}: its kept erased picture could not be used: {_plain_error(e)}")
            return False

    def _erased_gone(self, jid, page):
        """The page's erased picture goes, then its report: a picture without a report passes for a page from before the
        reports, which cannot be compared (_erase_owed). A picture that cannot be removed keeps its report."""
        for f in (page + ".png", page + ".json"):
            try:
                os.remove(self.path(jid, "clean", f))
            except FileNotFoundError:
                pass
            except OSError:
                return

    def _erase_again(self, jid, pages):
        """Erase pages again from their source (the GPU stage), with the keep choices as they are now; the old erased
        page and its report go first. A page whose erased picture for this very state is still in memory gets that one."""
        for p in pages:
            self._erased_gone(jid, p)
        pages = [p for p in pages if not self._erased_back(jid, p)]
        if pages:
            self._gpu_stage(jid, "inpaint", pages, "erasing")

    def _keep_unerased(self, jid, page):
        """Before the run letters a page: pieces outside balloons whose letters the erase left are kept as drawn
        (keep_unerased_art). -> the ids kept now (the page must then be erased again, so the piece shows as drawn and
        not half wiped)."""
        try:
            kept = keep_unerased_art(self.path(jid, "clean", page + ".json"), self.path(jid, "layout", page + ".json"),
                                     self.path(jid, "trans", page + ".json"))
        except (OSError, ValueError, TypeError) as e:
            self.log(f"[transapp] page {page}: kept pieces not checked: {e}")
            return []
        if kept:
            self.log(f"[transapp] page {page}: kept as drawn (not erased, outside balloons or in a see-through one): {kept}")
        return kept

    def _erase_likely(self, jid, pages):
        """Before the translation: will one of these pages probably be erased again once it is translated? Its erase
        report already shows a piece outside balloons whose letters the erase left, or a line the drawing shines through
        (kept as drawn as soon as it has a translation: keep_unerased_art), or the erase kept an unsure sound effect with 🔊 on (lettered when the model
        writes it in the target language: inpaint.unerased); not for a piece a person chose for, which stays as it was
        erased. Only a guess, and only to start the erase worker ahead
        (_Eraser.warm): what is erased again is decided after each page's translation, as before."""
        try:
            opts = self.read(jid).get("options") or {}
            for p in pages:
                rep, lay = _read(self.path(jid, "clean", p + ".json")), _read(self.path(jid, "layout", p + ".json"))
                if not (isinstance(rep, dict) and isinstance(lay, dict)):
                    continue
                done = rep.get("units") if isinstance(rep.get("units"), dict) else {}
                for u in lay.get("units") or []:
                    if not isinstance(u, dict) or not u.get("src") or translate.chosen(u) is not None:
                        continue
                    r = done.get(str(u.get("id")))
                    if isinstance(r, dict) and (u.get("bubble") is None and r.get("fault") == "not_erased" or r.get("through")):
                        return True
                    if r is None and u.get("kind") == "sfx" and u.get("low") and opts.get("sfx") \
                            and not u.get("keep_why") and not art_text.left(u, opts):
                        return True
        except Exception:   # only a guess: a file of a shape nobody expected is "not likely", never the run's failure
            return False
        return False

    def _erase_beside(self, jid, pages, todo):
        """⚡ The pages of `todo` (not erased yet) whose FIRST erase runs beside the translation (_FirstErase) instead
        of in the stage before it (measured on real pages). Asked only when the translation gets a planner
        (the caller's `plans`). On a card that is not exclusive (the translator model is on it next to the
        page workers anyway), in a run where the model translates a page (else there is nothing to run beside), and
        only for a page without a translation file: its erase takes the keep defaults, as the stage before the
        translation did. A page that has one (a run stopped and continued, a line marked again) is erased with the
        choices in it, in the stage, as before. -> those pages, in their order ([]: the stage erases all of them)."""
        if getattr(self.gate, "exclusive", True):
            return []
        have = {p for p in pages if os.path.isfile(self.path(jid, "trans", p + ".json"))}
        kinds = who_mod.kinds(self.read(jid), pages)
        if not any(p not in have and kinds[p] not in ("agent", "me", who_mod.CHOOSE) for p in pages):
            return []
        return [p for p in todo if p not in have]

    def _page_faults(self, jid, page):
        """The lettered page's report gets the faults found outside the letterer: a caption read twice, a line the
        translate step marked (a shifted line, a lost clock), and what the erase left (its report's faults, a lettered
        piece it kept)."""
        fit = self.path(jid, "out", page + "_fit.json")
        add_repeated_faults(self.path(jid, "layout", page + ".json"), fit)
        add_trans_faults(self.path(jid, "trans", page + ".json"), fit)
        if os.path.isfile(fit):
            add_erase_faults(self.path(jid, "clean", page + ".json"), fit, self._unerased(jid, page))

    def draw_write(self, jid, page, who, base_rev, frames=draw.KEEP, mul=draw.KEEP, top=draw.KEEP, frames_png=draw.KEEP,
                   n=None):
        """🎨 Save a drawing (draw.write) as one step of the page's history (part "draw")."""
        h = self.hist(jid)
        with h.lock(page):
            self._draw_over(h, page)
            h.ensure_base(page)
            res = draw.write(self.path(jid), page, base_rev, frames, mul, top, frames_png)
            self._hist_record(h, page, who, "draw", ["draw"], n)
            return res

    def _draw_over(self, h, page):
        """A drawing is about to change: a page that waits at its step (_step_waits) is refused, as any without its picture."""
        if self._step_waits(h, page):
            raise draw.DrawError("no_page", "this page has no lettered picture yet", 404)
        if h.waits(page):
            h.wait_take(page)

    def draw_clear(self, jid, page, who, base_rev=None):
        """🎨 Remove the page's drawing (draw.clear); a step of the history when there was one."""
        h = self.hist(jid)
        with h.lock(page):
            self._draw_over(h, page)
            h.ensure_base(page)
            res = draw.clear(self.path(jid), page, base_rev)
            if res.get("removed"):
                self._hist_record(h, page, who, "draw_clear", ["draw"])
            return res

    def draw_undo(self, jid, page, base_rev=None):
        """The old drawing undo, kept as a narrow alias: undoes the newest step of the page's history when it is a
        drawing step (else no_undo). -> {"rev"}."""
        h = self._hist_page(jid, page)
        with h.lock(page):
            draw.check_rev(self.path(jid), page, base_rev)
            locked = self.hist_locked(jid, page)
            if locked:
                raise history.HistoryError("history_locked", f"this page's history is locked ({locked})", locked=locked)
            res = h.undo_drawing(page)
            self._set(jid)
            return {"rev": res["draw"]}

    def draw_can_undo(self, jid, page):
        """GET draw's `undo`: the alias above would undo something now."""
        return self.hist(jid).drawing_undo(page) and not self.hist_locked(jid, page)

    def _hist_record(self, h, page, who, what, parts, n=None, masks=False, strict=False):
        """A step; a history that cannot be written is told in the log and never undoes the change it follows.
        strict = the caller puts its change back when the step cannot be kept (➕ addbox): the error is raised
        instead, so a line never stays without the step Undo would take it away by."""
        try:
            return h.record(page, who, what, parts, n, masks)
        except (OSError, ValueError) as e:
            self.log(f"[transapp] page {page}: the history step was not kept: {e}")
            if strict:
                raise
            return None

    def _hist_wait(self, h, page, asked):
        """The run's end, under box_undo. A finished page read / translated again (`asked`: "read" / "translate", else "")
        that is held back until a person confirms the quote for its text boxes (_held_back) is not lettered, and its files
        went when the redo began: the change is a step all the same, so ↶ gives the finished page back (its saved page:
        rec_keep / rec_seal around the redo). A page of such a step that this run lettered or read once more: the same
        step takes it in. -> is that all there is to note of the page?"""
        if not self.box_undo:
            return False
        if h.waits(page):
            h.wait_take(page)
            return True
        what = {"read": "reread", "translate": "retranslate"}.get(asked)
        if not what or h.lettered(page) or h.text_in_force(page) is None:
            return False
        h.record(page, "model", what, ["text"], masks=what == "reread", wait=True)
        return True

    def _hist_after_run(self, jid, pages, redo_what, marked, held=()):
        """The run's end: a page lettered for the first time gets its base; a page the model worked on again (a page
        re-translate / re-read, lines translated again) gets a "model" step. `held`: the pages the run held back."""
        h = self.hist(jid)
        for p in pages:
            try:
                if self._hist_wait(h, p, redo_what.get(p) if p in held else ""):
                    continue
                if not h.lettered(p):
                    continue
                idx = h.index(p)
                # no history yet, or one begun by a hide / show before the page was ever lettered: its base now
                if idx is None or ("text" not in idx["base"]["parts"] and not any("text" in s["parts"] for s in idx["steps"])):
                    h.ensure_base(p)
                    continue
                w = redo_what.get(p) or ("line" if p in marked else None)
                if not w:
                    continue
                what = {"read": "reread", "translate": "retranslate"}.get(w, "line")
                h.record(p, "model", what, ["text"], marked.get(p) if what == "line" else None, masks=what == "reread")
            except (OSError, ValueError) as e:
                self.log(f"[transapp] page {p}: the history was not kept: {e}")

    # ------------------------------------------------------------ create
    def resolve_options(self, options):
        """options (CONTRACT §2.1) with the defaults filled in: given > settings.json > langs.py. A font / direction /
        size / honorifics / OCR engine that is given but not valid for the pair is refused (ValueError); a stored setting that
        is not valid falls back to the langs.py default."""
        o = options if isinstance(options, dict) else {}
        s = self.settings()
        form = s.get("form") or {}
        src = o.get("src") or form.get("src") or langs.DEFAULT_SRC
        dst = o.get("dst") or form.get("dst") or langs.DEFAULT_DST
        if not langs.valid_pair(src, dst):
            raise ValueError(f"unknown language pair: {src} -> {dst} (a source of {', '.join(langs.SRC_LANGS)} "
                             f"and a different target of {', '.join(langs.LANGS)})")
        t, sp = langs.TARGETS[dst], langs.SOURCES[src]
        ts = (s.get("targets") or {}).get(dst) or {}
        ss = (s.get("sources") or {}).get(src) or {}
        dn = langs.NAMES[dst]
        font = o.get("font")
        if font:
            if font not in t.fonts:
                raise ValueError(f"font {font} is not a {dn} font (one of {', '.join(t.fonts)})")
        else:
            font = ts.get("font") if ts.get("font") in t.fonts else langs.default_font(dst)
        direction = o.get("direction")
        if direction:
            if direction not in t.directions:
                raise ValueError(f"{dn} is lettered {' / '.join(t.directions)} only")
        else:
            direction = ts.get("direction") if ts.get("direction") in t.directions else store.default_direction(dst)
        size = o.get("size")
        if size is not None and size != "":
            try:
                size = float(size)
            except (TypeError, ValueError, OverflowError):   # OverflowError: a 400-digit JSON integer is no float
                raise ValueError("size: a number from 0.6 to 1.6") from None
            if not store.SIZE_RANGE[0] <= size <= store.SIZE_RANGE[1]:
                raise ValueError("size: a number from 0.6 to 1.6")
        else:
            size = ts.get("size", t.size_factor)
        hon = o.get("honorifics")
        if hon:
            if hon not in langs.HONORIFIC_VALUES:
                raise ValueError(f"honorifics: one of {', '.join(langs.HONORIFIC_VALUES)}")
            # "drop" is a no-op where the target has no honorifics option: a project into ja / ko / zh that carries
            # the default "drop", as the settings give every target, is taken again. Only "keep" is refused there.
            if not t.honorifics and hon != "drop":
                raise ValueError(f"honorifics: {dn} has no honorific suffixes of this kind to keep")
        else:
            hon = ts.get("honorifics") if ts.get("honorifics") in langs.HONORIFIC_VALUES and t.honorifics else "drop"
        ocr = o.get("ocr") or ""
        if ocr and ocr not in sp.ocr:
            raise ValueError(f"OCR engine {ocr} does not read {langs.NAMES[src]} (one of {', '.join(sp.ocr)})")
        if not ocr:
            ocr = ss.get("ocr") if ss.get("ocr") in sp.ocr else ""
        if ocr == "vlm" and not self.llm.vision:
            raise ValueError("the vlm reader needs a translator model that takes pictures (llm.vision = true)")
        model = o.get("model") or form.get("model") or ""
        rtl = o.get("rtl")
        if rtl is not None and not isinstance(rtl, bool):
            raise ValueError("rtl: true (pages read right to left) or false")
        if rtl is None:
            rtl = ss.get("rtl") if isinstance(ss.get("rtl"), bool) else sp.page_rtl
        strip = o.get("strip")   # the pictures are one scroll strip (webtoon): true / false; None = decided from their shape
        if strip is not None and not isinstance(strip, bool):
            raise ValueError("strip: true (one long strip), false (separate pages) or left out (decided from the pictures)")
        # caps / sfx / picture take real booleans only, as rtl does: a client that sends "false" as a string (a shell
        # form, a tool call) would turn a bare bool("false") into True — sfx true re-letters sound effects the person
        # asked to keep, picture true sends page pictures to an external translator. Left out or null (as rtl reads it) =
        # the saved setting when it is a boolean, then the default: an agent that fills every option with null must not
        # send page pictures to the external translator for a person who turned that off.
        def onoff(key, saved, default, bad):
            v = o.get(key)
            if v is None:
                return saved if isinstance(saved, bool) else default
            if not isinstance(v, bool):
                raise ValueError(bad)
            return v
        caps = onoff("caps", ts.get("caps"), t.caps, "caps: true (letters in capitals) or false")
        sfx = onoff("sfx", form.get("sfx"), False, "sfx: true (letter the sound effects too) or false")
        picture = onoff("picture", form.get("picture"), True, "picture: true (send page pictures to the translator) or false")
        # 👀 skip_plain: leave the pages with no art or no text out of the reading (a cover, a blank page, a page of
        # prose). Off unless the person turns it on: a professional's file must not lose a page by default
        skip_plain = onoff("skip_plain", form.get("skip_plain"), False,
                           "skip_plain: true (leave blank and text-only pages out of the reading) or false")
        # 🔍 finder: a vision model also finds the text outside balloons (signs, clothes, sound effects); slower. On unless
        # the person turns it off
        finder = onoff("finder", form.get("finder"), True,
                       "finder: true (find text outside balloons too: signs, clothes, sound effects) or false")
        # first: the project takes only the first N pages of its files (download.First), the rest stays out; first_out: the
        # pages of files that were not even sent. The online service's start asks for it; left out = refused as ever
        first, out = o.get("first"), o.get("first_out")
        if first is not None and (type(first) is not int or not 1 <= first <= 5000):
            raise ValueError("first: a whole number of pages from 1")
        if out is not None and (first is None or type(out) is not int or not 0 <= out <= 99999):
            raise ValueError("first_out: a whole number of pages, with first only")
        # 🖼 text on the artwork (transapp/art_text.py): "all" (translate everything) or "narration" (speech bubbles and
        # narration only). Given = checked (anything else refused); left out or null = the saved setting, then "all"
        at = o.get("art_text")
        at = art_text.check(at) if at is not None else (form.get("art_text") if form.get("art_text") in art_text.MODES
                                                        else art_text.DEFAULT)
        return {"src": src, "dst": dst, "rtl": rtl, "strip": strip, "font": font, "direction": direction, "size": round(float(size), 2),
                "caps": caps, "honorifics": hon, "sfx": sfx, "picture": picture, "skip_plain": skip_plain,
                "finder": finder, "art_text": at, "model": model if model in store.MODEL_KEYS else "", "ocr": ocr,
                **({"first": first, **({"first_out": out} if out else {})} if first else {}),
                **who_mod.resolve(o, form, self.cfg),   # 🤖 / ✍ who + the style note (only when not this app's alone)
                **translator_choice.resolve(o, form, self.cfg)}

    def check_links(self, urls):
        if isinstance(urls, str):
            urls = urls.split()
        out = []
        for u in urls or []:
            u = str(u).strip()
            if not u:
                continue
            if not re.match(r"https?://\S+$", u) or len(u) > 4000:
                raise ValueError(f"not a web link: {u[:200]}")
            if u not in out:
                out.append(u)
        if len(out) > MAX_LINKS:
            raise ValueError(f"at most {MAX_LINKS} links")
        if out and not (self.cfg.get("features") or {}).get("links", True):
            raise ValueError(LINKS_OFF)
        return out

    def create(self, title, urls, uploads, options, queue=True, jid=None, decode=None, checked=None):
        """uploads = [(file name, bytes)]. Returns the job id; the job runs in the background (queue=False: the project is
        only made, state "queued"; run_now() or resume() starts it). jid = an id given from outside (a cloud front end
        that numbers the jobs itself); it must be new. decode: the decode child's limits for this create (a request's:
        its Stop and its wait for the import lock; default self.decode); checked: what download.check_uploads kept of
        these uploads (download.Checked), so an archive it read is not read again."""
        py = (self.cfg.get("paths") or {}).get("worker_python") or sys.executable
        if not os.path.isfile(py):
            raise ValueError(f"the page worker's interpreter is missing ({py}: paths.worker_python)")
        urls = self.check_links(urls)
        for u in urls:
            # a link written as an address of this computer or a private network: refused now, with the sentence the
            # job would fail with later (a name is looked up, and refused if need be, when the project reads it)
            download.check_link_text(u)
        uploads = list(uploads or [])
        if not urls and not uploads:
            raise ValueError("give a link or some page pictures")
        opts = self.resolve_options(options)
        # a typed name is refused past the cap (namecap.py: the same rule as the page); no name typed: the link (site + path,
        # %-codes decoded so titles in any script are readable) or the first file's name, cut to the cap at a word boundary
        title = namecap.check(title)
        if not title:
            if urls:
                pu = urllib.parse.urlparse(urls[0])
                title = urllib.parse.unquote(pu.netloc + pu.path)
            else:
                # an archive's own name; loose pictures are called 001, page_3, IMG_2041 …: the pair and the time instead
                # (four projects named "001" in one list)
                arch = [os.path.splitext(os.path.basename(u[0] or "")) for u in uploads]
                arch = [" ".join(b.split()) for b, e in arch
                        if e.lower() in download.ZIP_EXT + download.RAR_EXT + download.SEVEN_EXT
                        + download.EPUB_EXT + (".pdf",) and b.strip()]
                if arch:
                    title = arch[0]
            title = namecap.cut(title)
            if not title:
                title = f"{opts['src'].upper()}→{opts['dst'].upper()} {time.strftime('%m-%d %H:%M')}"
        # the project folder is reserved with one atomic mkdir: a check-then-make let two creates of the same title in the
        # same second pass the check together, and the loser's makedirs raised FileExistsError with the server's own path
        os.makedirs(self.dir, exist_ok=True)
        if jid is not None:
            try:
                os.mkdir(self.path(jid))   # path() refuses a bad id
            except FileExistsError:
                raise ValueError(f"a project {jid} exists already") from None
            except ValueError:   # a bad id, or one over the length a project's folder may have: a sentence, not the code's
                raise ValueError("a project id is letters, digits, \"_\", \"-\" and \".\", at most 200 bytes") from None
        else:
            base = time.strftime("%Y%m%d-%H%M%S") + "_" + _slug(title, 30)
            jid, made, k = base, False, 1
            while not made:
                try:
                    os.mkdir(self.path(jid))   # the reservation itself: no second create can take this id
                    made = True
                except FileExistsError:
                    k += 1
                    if k > 1000:
                        raise ValueError("too many projects share a title in this second: try another title") from None
                    jid = f"{base}-{k}"
        os.makedirs(self.path(jid, "src"))
        src = opts["src"]
        job = {"id": jid, "title": title, "urls": urls, **({"links_read": []} if urls else {}),
               "uploads": [os.path.basename(u[0] or "") for u in uploads],
               "options": opts, "reader": {"rtl": opts["rtl"], "strip": False},
               "state": "queued", "progress": None, "note": "", "error": "", "created": time.time(), "updated": time.time(),
               "run_started": 0.0, "finished": 0.0, "timings": {}, "glossary": {}, "redo": []}
        self._write(jid, job)
        if uploads:
            first = download.First(opts["first"], opts.get("first_out")) if opts.get("first") else None
            try:
                n = download.save_uploads(uploads, self.path(jid, "src"), 0, self.max_pages, log=self.log,
                                          sizes=self.sizes, mp=self.mp, decode=decode or self.decode, checked=checked,
                                          first=first)
            except (pageimport.Stopped, picture_gate.Busy):   # the request's client went away, or no turn came: no project
                shutil.rmtree(self.path(jid), ignore_errors=True)
                raise
            except (ValueError, OSError, zipfile.BadZipFile) as e:
                shutil.rmtree(self.path(jid), ignore_errors=True)
                # a file error gives its reason only: its text carries the server's own path (as server._plain does)
                reason = (e.strerror or str(e)) if isinstance(e, OSError) and e.strerror else str(e)
                raise ValueError(f"could not read the files: {reason}") from None
            if not n and not urls:
                shutil.rmtree(self.path(jid), ignore_errors=True)
                raise ValueError("no page pictures in those files (pictures, .zip / .cbz, .rar / .cbr, .7z / .cb7, "
                                   ".epub, .pdf, .tif / .tiff or .psd / .psb)")
            if first and first.of > n:   # what the project says of itself afterwards: the first n of so many pages
                self._set(jid, first={"n": n, "of": first.of})
            try:
                if not urls:   # (with links beside the pictures: once all pages are there, _run)
                    self._decide_strip(jid)
            except ValueError:   # strip: true for pictures the cut would refuse by their sizes: no project left
                shutil.rmtree(self.path(jid), ignore_errors=True)
                raise
            stop = (decode or {}).get("stop")
            if stop is not None and stop():   # the request's client went away while its files were saved: no project
                shutil.rmtree(self.path(jid), ignore_errors=True)
                raise pageimport.Stopped()
        if queue:
            with self.cv:
                self.queue.append(jid)
                self.cv.notify_all()
        self.notify("project", {"id": jid, "state": "queued", "progress": None, "note": "", "error": ""})
        return jid

    def _decide_strip(self, jid):
        """Is the project one scroll strip (webtoon)? The project's option `strip` when it was given, else: the source's
        strip_ratio > 0 and the median picture taller than it x its width. Decided once the pictures are there; written
        to options.strip (the worker's reading order) and reader.strip (the reader's default; the user may change that).
        Pictures the cut would refuse by their sizes (a strip wider than limits.max_strip_width, a picture over the pixel
        limit once scaled to the strip's width: strips.not_cut): a guess takes them as pages; strip: true for them is
        refused (ValueError, the fixed sentence) before anything is cut. Only the pictures' headers are read."""
        job = self.read(jid)
        opts = dict(job.get("options") or {})
        strip = opts.get("strip")
        if strip is not False:
            named = []
            for p in self.pages(jid):
                name = _srcname(self.path(jid, "src"), p)
                try:
                    with pageformats.open_page(self.path(jid, "src", name)) as im:   # headers only
                        named.append((name, im.size))
                except Exception:
                    pass
            why = strips.not_cut(named, self.mp, self.strip_width)
            if strip is True and why:
                raise ValueError(why)
        if not isinstance(strip, bool):
            if not named:
                return
            strip = not why and strips.is_strip([s for _, s in named], langs.source(pair(opts)[0]).strip_ratio)
        opts["strip"] = strip
        reader = dict(job.get("reader") or {})
        reader["strip"] = strip
        self._set(jid, options=opts, reader=reader)

    def _cut_strip(self, jid):
        """A strip project's pictures (one very tall picture, or slices cut at arbitrary rows) become page-like pieces cut
        at the quiet rows between panels (strips.recut): the page models need page shapes, and a balloon that sat across
        two slices is whole again. Once per project (job["strip_cut"]); the pictures as they came stay in src_orig/.
        The cut runs in a child process with a memory and a time limit (strip_cut.py): it writes its pieces into src_cut/
        and changes nothing else, so a child that fails, is killed or runs out of time leaves src/ as it was (src_cut/ is
        removed) and the project fails with one plain sentence. Once it has finished, job["strip_cut"] is written first,
        then the pieces are put in place by renames (strips.put_in_place), which the next run finishes if the app
        stopped in between."""
        job = self.read(jid)
        opts = job.get("options") or {}
        if not opts.get("strip"):
            return
        src, keep, work = self.path(jid, "src"), self.path(jid, "src_orig"), self.path(jid, "src_cut")
        if not job.get("strip_cut"):
            strips.clear_work(work, keep)
            self._set(jid, state="reading", progress=None, note="cutting the strip into pages")
            params = {"max_pages": self.max_pages, "mp": self.mp, "max_width": self.strip_width, "memory_mb": self.strip_mb,
                      **({"first": opts["first"]} if opts.get("first") else {})}

            def started(p):
                self.procs[jid] = p   # stop() and shutdown() end it as they end the GPU worker

            try:
                ans = strip_cut.run(src, work, params, self.strip_seconds, stop=lambda: jid in self.stop_ids or self.closed,
                                    started=started, log=self.log)
            except strip_cut.Stopped:
                raise Stopped() from None
            finally:
                self.procs.pop(jid, None)
            # what the project says of itself (`first`: n of so many pages) in the pieces' count, no part of the cut's record:
            # pictures left out before the cut stand for as many pieces as those that came in gave (`files`: the count
            # before the cut, for a cut made anew)
            cut, was = dict(ans["ok"]), job.get("first") or {}
            of, files = cut.pop("of", cut["pieces"]), was.get("files") or ([was["n"], was["of"]] if was else [1, 1])
            of = round(of * files[1] / files[0])
            self._set(jid, strip_cut=cut, **({"first": {"n": cut["pieces"], "of": of, "files": files}} if of > cut["pieces"] else {}))
        strips.put_in_place(src, keep, work)

    # ------------------------------------------------------------ worker loop
    def _loop(self):
        while True:
            with self.cv:
                while not self.queue and not self.closed:
                    self.cv.wait()
                if self.closed:
                    return
                jid = self.queue.pop(0)
                self.current = jid
            self._run_one(jid)

    def run_now(self, jid):
        """Run one project in the calling thread until it is done, failed or stopped (no queue thread: headless.py).
        -> its job.json."""
        self.read(jid)
        with self.cv:
            if self.current:
                raise ValueError("another project is being worked on in this process")
            if jid in self.queue:
                self.queue.remove(jid)
            self.current = jid
        self._run_one(jid)
        return self.read(jid)

    def _run_one(self, jid):
        """One project through its missing stages; its end state goes into job.json (self.current is set by the caller)."""
        with self.cv:   # a request that got in first (a page lettered again after an edit or ↶) ends before the run starts
            while (jid in self.page_work or jid in self.swap) and not self.closed:
                self.cv.wait(1)
        if self.signs:   # the run comes first; the signs still to plan wait for its end
            self.signs.halt()
        if self.ahead:   # (a look at a box that is drawn and not added gives way: the card and the processor are the run's)
            self.ahead.end()
        if self.later:   # the run comes first: a check on the card ends at once, this project's are the run's own now
            self.later.drop(jid)
            self.later.halt()
        self._full.pop(jid, None)   # (a run has its own tries: _full_again)
        try:
            self._set(jid, run_started=time.time(), **({"lines_failed": []} if self.read(jid).get("lines_failed") else {}))
            # (⏳ Now shows how long this run takes)
            self._run(jid)
        except OtherLanguage as e:   # 🈯 nothing more is done until the person answers (answer_lang)
            q = {"other_lang": {"found": e.found, "src": pair(self.read(jid).get("options"))[0]}} if e.found else {}
            self._set(jid, state=who_mod.AWAITING, progress=None, note="", error="", **q)
        except Stopped:
            if not self.closed:   # the app is shutting down: the project stays active, the next start queues it again
                try:
                    self._set(jid, state="stopped", progress=None, note="stopped")
                except Exception:
                    pass
        except Exception as e:
            self.log(f"[transapp] project {jid} failed: {e}")   # the server log keeps the whole text
            try:
                self._set(jid, state="failed", progress=None, error=_plain_error(e))
            except Exception:
                pass
        finally:
            with self.cv:
                self.current = None
                late = jid in self.stop_ids and not self.closed
                self.stop_ids.discard(jid)
                self.lang_look.pop(jid, None)
            if self.later:
                self.later.scan(jid)   # (pages the run did not letter, whose check it cut off)
            if self.signs:
                if late:   # (⏹ came when the run had nothing left to stop: it holds for the signs behind it)
                    self.signs.hold(jid)
                self.signs.scan(jid)

    def lines_let_go(self, jid):
        """After a run that brought some pages' marked lines and not others' (job.json `lines_failed`, the run then
        "failed"): the lines that did not come wait no more - they keep the text they had, and ☑ their marks wait again -
        and the project rests as after a run that brought all. For a caller whose answer is one call (headless.edit_many:
        nobody presses ▶ Continue for the rest there); on the person's own computer the run stays failed
        with its error, and ▶ Continue asks for those lines again. `lines_failed` stays until the next run, so the answer
        can name the pages. Any other project is left as it is. -> its job.json."""
        job = self.read(jid)
        pages = [p for p in job.get("lines_failed") or [] if isinstance(p, str)]
        if job.get("state") != "failed" or not pages:
            return job
        h = self.hist(jid)
        for page in pages:
            with h.lock(page):
                tp = self.path(jid, "trans", page + ".json")
                tr = _read(tp)
                if not isinstance(tr, dict):
                    continue
                gone = [k for k, e in (tr.get("units") or {}).items() if isinstance(e, dict) and e.get("redo")]
                for k in gone:
                    tr["units"][k].pop("redo", None)
                    tr["units"][k].pop("hint", None)
                if gone:
                    self.marks.app_result(jid, page, dict.fromkeys(gone, "failed"))
                    _write(tp, tr)
        redo = [r for r in self.read(jid).get("redo") or []
                if not (isinstance(r, dict) and r.get("page") in pages and r.get("what") == "line")]
        return self._set(jid, **self._held_end(jid, who_mod.end_state(self, jid)), error="", progress=None, note="",
                         finished=time.time(), redo=redo)

    def _check(self, jid):
        if jid in self.stop_ids:
            raise Stopped()
        found = (self.lang_look.get(jid) or {}).get("found")
        if found:
            raise OtherLanguage(found)

    def _ends(self, jid):
        """Do the worker processes of this run end now: a Stop, or the pages speak another language?"""
        return jid in self.stop_ids or bool((self.lang_look.get(jid) or {}).get("found"))

    # ------------------------------------------------------------ 🈯 the question on the page language (page_lang.py)
    def _lang_start(self, jid, job, pages, todo):
        """Before a project's first reading: which of its first pages are looked at (worker/lang_look.py). None once it
        was asked, for a page read again, and once a page went beyond the reading: what was made stays. Nor after a
        reading that was cut off while it looked (lang_off, _worker): the look may have been what was too much."""
        self.lang_look.pop(jid, None)
        if not self.ask_lang or job.get("lang_answer") or job.get("lang_off") or job.get("redo") \
                or any(os.path.lexists(self.path(jid, d, p + end)) for p in pages for d, end in (("clean", ".png"), ("trans", ".json"))):
            return
        first = [p for p in pages[:page_lang.FIRST] if p in todo]
        if first:
            src, dst = pair(job.get("options"))
            self.lang_look[jid] = {"pages": first, "src": src, "dst": dst, "said": {}, "found": "", "over": False}

    def _lang_said(self, jid, said):
        """One page's line of the look. The answer is given once, when enough of the pages have spoken."""
        k = self.lang_look.get(jid)
        if not k or k["over"] or said.get("page") not in k["pages"]:
            return
        if said.get("own") or said.get("off"):
            k["over"] = True   # a balloon in the project's own letters: nothing to ask
            if said.get("off"):
                self.log(f"[transapp] {jid}: the look at the page language ended ({str(said['off'])[:60]}); not asked")
            return
        k["said"][said["page"]] = [(s[0], s[1]) for s in said.get("said") or [] if isinstance(s, list) and len(s) == 2]
        spoke = [p for p in k["pages"] if k["said"].get(p)]
        if len(spoke) >= page_lang.PAGES or len(k["said"]) == len(k["pages"]):
            k["over"] = True
            k["found"] = page_lang.verdict(k["src"], k["dst"], [s for p in spoke for s in k["said"][p]])

    def answer_lang(self, jid, src, queue=True):
        """🈯 The person's answer (or their agent's): the project goes on with the language that was found (what was read in
        the wrong one is read again; everything else stays) or with the one it has. Asked once: `lang_answer` keeps it.
        The same answer again (pressed twice, a second tab) changes nothing. -> the project's language."""
        with self.cv:
            job = self.read(jid)
            q = lang_question(job)
            if not q:
                if isinstance(src, str) and job.get("lang_answer") == src:
                    return src
                raise LangAsked(*(("lang_answered", "the question on the page language was answered already") if job.get("lang_answer")
                                  else ("no_question", "src: this project does not ask for its page language")))
            if src not in (q["found"], q["src"]):
                raise ValueError(f"src: {q['found']} (change to it) or {q['src']} (keep it)")
            opts = dict(job.get("options") or {})
            reader = dict(job.get("reader") or {})
            if src != q["src"]:
                was = self.resolve_options({**opts, "rtl": None})["rtl"]
                new = self.resolve_options({**opts, "src": src, "ocr": "", "rtl": None if opts.get("rtl") == was else opts.get("rtl")})
                if reader.get("rtl") == opts.get("rtl"):   # (the reader's own switch, unless a person turned it)
                    reader["rtl"] = new["rtl"]
                opts.update({k: new[k] for k in ("src", "rtl", "ocr")})
                self._lang_unread(jid)
            self._set(jid, options=opts, reader=reader, other_lang=None, lang_answer=src, note="", error="",
                      state="queued" if queue else "stopped")
            if queue and jid not in self.queue:
                self.queue.append(jid)
                self.cv.notify_all()
        return src

    def _lang_unread(self, jid):
        """What was read in the wrong language goes: the reading and the masks of every page that is only read. A page a
        person has worked on meanwhile (erased, or with lines) stays as it is."""
        for p in self.pages(jid):
            if any(os.path.lexists(self.path(jid, d, p + end)) for d, end in (("clean", ".png"), ("trans", ".json"))):
                continue
            for d, end in (("masks", "_text.png"), ("masks", "_bubbles.png"), ("layout", ".json")):
                try:
                    os.remove(self.path(jid, d, p + end))
                except FileNotFoundError:
                    pass

    def _never_worked_on(self, jid, page):
        """Is nothing made from this page yet (no file of PAGE_FILES: its reading, masks, clean / out pictures, drawing …;
        no history folder)? Only such a page may change its size: every other one has boxes, pictures or steps at it."""
        root = self.path(jid)
        if os.path.lexists(os.path.join(root, "hist", page)):
            return False
        return not any(os.path.lexists(os.path.join(root, *parts, page + rest)) for parts, rest in PAGE_FILES)

    def _size_line(self, jid, pages):
        """📏 The size line (limits.read_page_mp, self.read_mp): each page above it that nothing
        was made from yet (_never_worked_on: a page read before keeps its size, its boxes, drawing and history are at it)
        is made smaller to it, the same shape, in its own format, file and place, by the decode child
        (pageimport.shrink_pages: no page is decoded in this process; only the
        pictures' headers are read here, as _decide_strip does). Never refuses a page and never fails the project: a
        page the child cannot make smaller is read as it is, under the reading's own limits (said in the log). A few
        pages a child (SIZE_LINE_BATCH), so ⏹ Stop and the progress follow it. -> the number of pages made smaller."""
        line = self.read_mp * 1000000
        big = []
        for p in pages:
            name = _srcname(self.path(jid, "src"), p)
            if not name.lower().endswith(PAGE_EXT) or not self._never_worked_on(jid, p):
                continue
            path = self.path(jid, "src", name)
            try:
                with pageformats.open_page(path) as im:   # headers only
                    w, h = im.size
            except Exception:   # noqa: BLE001  (a page the reading cannot open either: its refusal is the reading's)
                continue
            if line < w * h <= self.mp * 1000000:   # (a page over the pixel cap is the reading's to refuse, as ever)
                big.append((p, path, w, h))
        if not big:
            return 0
        d, made, left = self._decode_of(jid), [], []
        for i in range(0, len(big), SIZE_LINE_BATCH):
            self._check(jid)
            part = big[i:i + SIZE_LINE_BATCH]
            self._set(jid, state="reading", progress={"step": i + 1, "of": len(big)}, note=SIZE_LINE_NOTE)
            try:
                got = pageimport.shrink_pages([path for _, path, _, _ in part], self.path(jid), self.read_mp, self.mp,
                                              memory_mb=d["memory_mb"], seconds=d["seconds"], log=self.log, stop=d["stop"])
            except pageimport.Stopped:
                raise Stopped() from None
            except Exception as e:   # noqa: BLE001  out of time / memory, an answer that made no sense: read as they are
                left += [(p, f"{type(e).__name__}: {e}") for p, _, _, _ in part]
                continue
            for (p, _, w, h), g in zip(part, got):
                if "to" in g:
                    made.append(f"{p} {w}x{h} -> {g['to'][0]}x{g['to'][1]}")
                elif "error" in g:
                    left.append((p, g["error"]))
        self._set(jid, progress=None, note="")
        if made:
            self.log(f"[transapp] project {jid}: {len(made)} page(s) above {self.read_mp:g} MP made smaller: "
                     + ", ".join(made[:20]) + (" …" if len(made) > 20 else ""))
        for p, why in left[:20]:
            self.log(f"[transapp] project {jid}: page {p} could not be made smaller and is read as it is: {why[:200]}")
        return len(made)

    def _looks(self, jid, pages):
        """👀 Does this project look like a comic? (`transapp/looks.py`: a CPU check, no model, no graphcard.)

        Runs once, before the reading. A sample of at most looks.SAMPLE pages writes the project's verdict into job.json's
        `looks`: {"verdict": "comic" | "document" | "unknown", "pages": {"<n>": "comic" | "text" | "blank" | "unknown"},
        "sampled": [<n>, …], "n": <pages>}. `document` is a fact for the page to warn about before the GPU work; nothing is
        refused and the run goes on.

        With options.skip_plain on, EVERY page is judged (not a sample) and the ones judged blank or text are returned, so
        the run leaves them out of the reading, erasing and lettering; they are kept exactly as they came (see
        `_keep_page_as_it_was`) and named in job.json's `looks.skipped`. A page nobody could judge is never returned: the
        person asked to skip plain pages, not to guess. Every other setting, and every failure of the check itself (a
        damaged page, a reader that is missing), leaves the run as it was: this stage can only inform, never stop.

        Called once per run: a project whose `looks` is already there is not judged again unless the pages or the option
        changed (the recorded `n` and `skip` say what it was judged on)."""
        job = self.read(jid)
        opts = job.get("options") or {}
        skip = bool(opts.get("skip_plain"))
        prev = job.get("looks")
        if _looks_ready(prev, len(pages), skip):
            out = self._ask_again(jid, list(prev.get("skipped") or []) if skip else [])
            # a page the person asked to redo is no longer left out: the RECORD has to say so too, or the page would show
            # a page as skipped that this run translated (the verdict and the kinds themselves still stand: they were
            # judged on this project and have not changed)
            if skip and out != list(prev.get("skipped") or []):
                said = dict(prev or {})
                said["skipped"] = out
                said["left_out"] = [x for x in (prev.get("left_out") or []) if x.get("page") in out]
                self._set(jid, looks=said)
            return out
        src = self.path(jid, "src")
        paths = [os.path.join(src, _srcname(src, p)) for p in pages]
        try:
            if skip:
                judged = looks.every(paths, check=lambda: self._check(jid))
                res = {"pages": {str(i + 1): k for i, (k, _m) in judged.items()},
                       "sampled": list(range(1, len(pages) + 1)), "n": len(pages),
                       "measures": {str(i + 1): m for i, (_k, m) in judged.items()}}
                kinds = res["pages"]
                # the project's own context goes in: a strip (its pages were cut from one long picture) keeps its
                # narration slices, and so does any project that is not mostly pages of type
                plain = [pages[n - 1] for n in looks.plain_pages(kinds, strip=bool(opts.get("strip")))]
            else:
                res = looks.check(paths, check=lambda: self._check(jid))
                kinds = res.get("pages") or {}
                plain = []
        except Stopped:
            # a Stop is the person's own ask, not the check failing: it must not become the project's verdict, or the
            # next start would take the stored answer and never check again
            raise
        except Exception as e:   # noqa: BLE001  the check is advice: it must never fail a project
            self.log(f"[transapp] project {jid}: the comic check did not run: {type(e).__name__}: {e}")
            self._set(jid, looks={"verdict": looks.UNKNOWN, "pages": {}, "sampled": [], "n": len(pages),
                                  "skipped": [], "skip": skip, "error": f"{type(e).__name__}: {e}"[:300]})
            return []
        # "document" is only about text pages among the sampled ones; with skip_plain on every page is judged, so the
        # verdict is the same rule over all of them (a project that is mostly a document, not a comic)
        judged = [k for k in kinds.values() if k != looks.UNKNOWN]
        verdict = (looks.UNKNOWN if not judged else
                   ("document" if sum(1 for k in judged if k == looks.TEXT) / len(judged) > looks.DOCUMENT else "comic"))
        # the person's own asks win first: a page being redone is translated, however plain it looks
        plain = self._ask_again(jid, plain)
        # what was left out, with WHY, so a page can say it ("page 3 of type, skipped") and offer to translate it: the
        # page itself is a later job, the data is here
        left_out = [{"page": p, "kind": kinds.get(str(pages.index(p) + 1))} for p in plain]
        said = {"verdict": verdict, "pages": kinds, "sampled": res.get("sampled") or [], "n": len(pages),
                "skipped": plain, "left_out": left_out, "strip": bool(opts.get("strip")), "skip": skip}
        if res.get("measures"):
            said["measures"] = res["measures"]
        self._set(jid, looks=said)
        if plain:
            self.log(f"[transapp] project {jid}: {len(plain)} plain page(s) left out of the reading (skip_plain)")
        return plain

    def _ask_again(self, jid, plain):
        """The pages of `plain` that must still be left out, after the person's own asks: a page with a 🈂 / 🔎 waiting in
        job["redo"] is translated however plain it looks. So the redo of a left-out page does what the person asked
        instead of leaving it out again (the same page, the same option, and nothing else would ever change its mind: a
        `text` page in a document project is plain by every measure the check has). The record in job.json's `looks` is
        kept as it was judged — the page's kind is the true fact; only the outcome of this run differs."""
        if not plain:
            return plain
        want = {r.get("page") for r in (self.read(jid).get("redo") or [])
                if isinstance(r, dict) and r.get("what") in ("read", "translate")}
        return [p for p in plain if p not in want]

    def _looks_needs(self, jid, pages):
        """Whether this run has to judge any page at all: the recorded verdict is for another page count or the other
        skip_plain setting, or there is none yet. `_looks` returns early on the same predicate, so a run that does not need
        the check waits at the picture gate for nothing."""
        job = self.read(jid)
        return not _looks_ready(job.get("looks"), len(pages), bool((job.get("options") or {}).get("skip_plain")))

    def _keep_page_as_it_was(self, jid, page):
        """The output of a page `skip_plain` left out: the page exactly as it came in, written as out/<page>.png (the page
        picture other stages and the export read), so a cover stays a cover. Nothing is read, erased or lettered on it; a
        page whose source is a JPEG becomes a PNG here, as every page picture does, and the picture itself is not changed.
        A page with no source picture is left out of the output (there is nothing to show). A PNG is copied byte for
        byte; any other picture is decoded and written as PNG by the decode child (pageimport, kind "page"), never in this
        process."""
        src = self.path(jid, "src")
        name = _srcname(src, page)
        s = os.path.join(src, name)
        if not os.path.isfile(s):
            return False
        out = self.path(jid, "out", page + ".png")
        try:
            os.makedirs(os.path.dirname(out), exist_ok=True)   # a project whose pages are all plain never made out/
            if name.lower().endswith(".png"):
                # a PNG source is the output byte for byte: no re-encode, no colour change
                with open(s, "rb") as f, open(out + ".tmp", "wb") as w:
                    shutil.copyfileobj(f, w)
                os.replace(out + ".tmp", out)
            else:
                d = self._decode_of(jid)
                pageimport.decode([{"path": s, "kind": "page", "label": page, "out": [out[:-len(".png")]]}],
                                  self.path(jid), self.mp, memory_mb=d["memory_mb"], seconds=d["seconds"], log=self.log,
                                  stop=d["stop"])
            return True
        except pageimport.Stopped:
            raise Stopped() from None
        except Exception as e:   # noqa: BLE001  a page that cannot be copied is reported, never fatal
            self.log(f"[transapp] project {jid}: page {page} was left as it was, but could not be written: "
                     f"{type(e).__name__}: {e}")
            return False

    def _run(self, jid):
        job = self.read(jid)
        if lang_question(job):   # 🈯 (an edit, a page asked for again: the question comes first)
            raise OtherLanguage()
        t = job.get("timings") or {}
        src, dst = pair(job.get("options"))
        # ↶ what the model does again in this run (page redos, lines marked): each becomes a "model" step at the end.
        # Only the two page kinds are named here (a marked line is found below, in `marked`); any other kind of entry,
        # such as "letter", is no model work and must never become a model step
        redo_what = {r["page"]: r["what"] for r in job.get("redo") or []
                     if isinstance(r, dict) and isinstance(r.get("page"), str) and r.get("what") in ("read", "translate")}
        # 🔤 pages whose lines a multi-page edit changed (edit_many: find and replace, a name change): only lettered again
        letter = _letter_pages(job)
        marked = {}
        # ⬇ download
        # links_read: which of its links are read, as long as not all are; None: nothing to read once it has a page (also
        # a project from before this list)
        done, urls = job.get("links_read"), job.get("urls") or []
        if done is not None or (urls and not self.pages(jid)):
            self._drop_half_link(jid)
            done = list(done or []) if self.pages(jid) else []
            if set(urls) - set(done) and not (self.cfg.get("features") or {}).get("links", True):
                raise ValueError(LINKS_OFF)
            self._set(jid, state="downloading", progress=None, error="", note="")
            t0 = time.time()
            try:
                for i, u in enumerate(urls, 1):
                    if u in done:
                        continue
                    self._check(jid)
                    self._set(jid, progress={"step": i, "of": len(urls)}, note=u, link_from=self._last_number(jid))
                    self._download(jid, u, src)
                    done.append(u)
                    self._set(jid, links_read=done, link_from=None)   # after ⏹ or a restart, ▶ Continue goes on with the next link
            except Stopped:
                self._drop_half_link(jid)
                raise
            except Exception:   # a link that cannot be read: said once; ▶ Continue goes on with the next one
                self._set(jid, link_from=None, **({"links_read": done + [u]} if self.pages(jid) else {}))
                raise
            t["download"] = round(time.time() - t0, 1)
            self._set(jid, timings=t)   # saved after each stage, so a restart keeps the earlier times
            self._decide_strip(jid)
            self._set(jid, links_read=None)
        self._cut_strip(jid)
        pages = self.pages(jid)
        if not pages:
            raise ValueError("no comic pages found at that link. The site may only show its pages inside a protected "
                             "reader; save the pages as pictures (or a zip) and drop them in instead.")
        if len(pages) > self.max_pages:
            raise ValueError(f"{len(pages)} pages is more than {self.max_pages}; split the project")
        # a page file is written whole or not at all (worker common.save_picture), so the resume's existence checks below
        # stay; a crash in the middle of a write leaves only a *.tmp, which is litter: drop it before the stages decide
        self._drop_tmp(jid)
        # 📏 the size line (limits.read_page_mp): the pages above it that nothing was made from
        # yet become that size here, after the strip cut (a piece is a page) and before anything looks at their pixels
        # (the comic check, the reading, the finder's pass beside it), so every box, picture and download of the page is
        # at that size from the start (a hidden page is left as it is: no stage works on it). Never refuses a page; off
        # (0) on your own PC
        if self.read_mp > 0:
            t0 = time.time()
            hid = _hidden_of(self.read(jid))
            if self._size_line(jid, [p for p in pages if p not in hid]):
                t["size"] = round(t.get("size", 0) + time.time() - t0, 1)
                self._set(jid, timings=t)
        # 👀 does this look like a comic? Before the GPU work, from a sample of the pages (CPU, no model): a project that
        # reads like a text document is recorded as such in job.json (`looks`) so the page can warn — it never stops the
        # run, and no page is refused. With options.skip_plain on, every page is judged and the plain ones (blank / text)
        # are left out of every stage below and written into the output as they came in.
        t0 = time.time()
        if self._looks_needs(jid, pages):
            # measured by the decode child (pageimport.measuring: its memory, time and CPU limits, a few pages a run, the
            # project's Stop): no page is decoded in this process
            with pageimport.measuring(self._looks_paths(jid, pages), self.path(jid), self.mp, self._decode_of(jid),
                                      self.log):
                plain = self._looks(jid, pages)
        else:
            plain = self._looks(jid, pages)   # judged already this project: job.json's `looks` (no page is opened)
        t["looks"] = round(t.get("looks", 0) + time.time() - t0, 1)
        self._set(jid, timings=t)
        if plain:
            pages = [p for p in pages if p not in plain]
        # 🙈 the pages the person hid: no stage works on them and none gets an out picture (the comic check above still
        # counts every page, so its record stays the project's; a hide never rewrites it). A hide is refused while the
        # project runs, so the list read here holds for the whole run
        hidden = _hidden_of(self.read(jid))
        if hidden:
            pages = [p for p in pages if p not in hidden]
            plain = [p for p in plain if p not in hidden]
        # 🔎 read: layout + OCR for the pages not read yet
        todo = [p for p in pages if not os.path.isfile(self.path(jid, "layout", p + ".json"))]
        finder_on = self._finder_on(jid)
        if finder_on and not config.finder_ready(config.finder_section(self.cfg)):
            # 🔍 asked for, but this machine has not the finder's model files: said once in job.json and the log; the
            # pages are read the usual way (the same as with the finder off)
            finder_on = False
            if not self.read(jid).get("finder_missing"):
                self._set(jid, finder_missing=True)
                self.log(f"[transapp] {jid}: the text finder's model files are not installed (config.toml [finder]); "
                         "the pages are read the usual way")
        if todo and finder_on:   # 🔍 the pages read now are the text finder's (kept in job.json: a restart keeps them)
            self._set(jid, finder_todo=sorted(set(self.read(jid).get("finder_todo") or []) | set(todo)))
        # ⏩ finder.ahead_readers: the finder's fast pass BESIDE the reading (_find_ahead). The run then holds the card's
        # gate once, from the reading to the finder stage's end (`held`), and the pass is ended with it whatever happens.
        # Its kept answers live inside one run: whatever an earlier run left (it was killed) goes first, setting or not
        self._ahead_sweep(jid)
        with contextlib.ExitStack() as held:
            ahead = None
            if todo:
                self._lang_start(jid, job, pages, todo)   # 🈯 their language, looked at while they are read
                self._load_early(jid, finder_on)   # ⏩ a shared card: the translator model loads while the pages are read
                t0 = time.time()
                if finder_on:
                    ahead = self._find_ahead(jid, pages, held)
                self._gpu_stage(jid, "detect", todo, "reading", held=ahead is not None)
                t["read"] = round(t.get("read", 0) + time.time() - t0, 1)
                self._set(jid, timings=t)
            # 🔍 the text finder (options.finder): a vision model looks for every piece of text on the pages just read,
            # also outside balloons; its finds replace the overlapping blocks (worker finder.py). Only the pages read in
            # this run (or in the run a restart cut short): a page read earlier, or one a person has edited since, is
            # never changed
            if finder_on:
                ft = set(self.read(jid).get("finder_todo") or [])
                todo = [p for p in pages if p in ft and "finder" not in (_read(self.path(jid, "layout", p + ".json")) or {"finder": 0})]
                if todo:
                    t0 = time.time()
                    if ahead is not None:
                        ahead.wait()   # its kept answers are the stage's first step; the stage asks the pages it left
                    self._gpu_stage(jid, "finder", todo, "reading", held=ahead is not None)
                    t["finder"] = round(t.get("finder", 0) + time.time() - t0, 1)
                    self._set(jid, timings=t)
        use_ctx = getattr(self.llm, "use_ctx", None)   # the translator's context for this project (a stand-in has none)
        if use_ctx:
            use_ctx(self._finder_ctx() if finder_on else None)
        # 🔍 the finder's pieces copied by the translator model ([finder] reader = "translator", the default since the
        # as-is copying test of 12-07: the finder model finds the pieces, the translator model writes down their text).
        # The same pages as the finder (finder_todo, kept until this is done, so a restart finishes it); a page read
        # earlier or edited since is never changed. Without pictures for the translator model (no vision, or an external
        # translator in a project that sends no page pictures) the finder model's own reading stays
        if finder_on:
            if self._finder_reader() == "translator":
                todo = [p for p in pages if p in ft and translate.found_blocks(_read(self.path(jid, "layout", p + ".json")))]
                if todo and self.llm.vision and not (self.llm.mode == "external" and
                                                     not (self.read(jid).get("options") or {}).get("picture", True)):
                    t0 = time.time()
                    self._each_page(jid, todo, lambda p: self._read_found(jid, p, src),
                                    "found text, with the translator model")
                    t["read"] = round(t.get("read", 0) + time.time() - t0, 1)
                    self._set(jid, timings=t)
            with self.edit_lock:
                j = self.read(jid)
                if j.pop("finder_todo", None) is not None:
                    self._write(jid, j)
        # 🔎 reading stage 2: pages read by the "vlm" engine have empty texts; the translator model copies them
        todo = [p for p in pages if (_read(self.path(jid, "layout", p + ".json")) or {}).get("ocr_pending")]
        if todo:
            if not self.llm.vision:
                raise ValueError("these pages need the vlm reader, but the translator model takes no pictures "
                                 "(llm.vision = false): install an OCR engine for this language or use a vision model")
            # an external translator is someone else's endpoint: with the project's page pictures off, it must not get
            # the crops this stage sends it (the project's own reader would have to be installed instead)
            if self.llm.mode == "external" and not (self.read(jid).get("options") or {}).get("picture", True):
                raise ValueError("these pages need the translator model to read them, which sends it a picture of each "
                                 "text block, and this project does not allow page pictures: install the reader for this "
                                 "language (python tools/install.py) or turn on \"Show the translator each page picture\"")
            t0 = time.time()
            self._each_page(jid, todo, lambda p: self._read_page(jid, p, src), "with the translator model")
            t["read"] = round(t.get("read", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        # 🔎 reading stage 3: text blocks the OCR was unsure of (worker "doubt": weak scores, stacked lines read as one,
        # stray letters) are read again by the translator model, which gets the crop and the OCR's reading. Only with a
        # model that takes pictures and while the project lets it see the pages (options.picture); else the OCR text stays
        if self.llm.vision and (self.read(jid).get("options") or {}).get("picture", True):
            todo = [p for p in pages if translate.doubt_blocks(_read(self.path(jid, "layout", p + ".json")))]
            if todo:
                t0 = time.time()
                self._each_page(jid, todo, lambda p: self._read_page(jid, p, src, doubt=True),
                                "unsure text again, with the translator model")
                t["read"] = round(t.get("read", 0) + time.time() - t0, 1)
                self._set(jid, timings=t)
        # 🧽 erase, once the reading is final: it needs the found text and the keep choices (the defaults until the user
        # edits a page), not the translation. After the second reading on purpose: a piece that turned out to be a bit of
        # drawing is then left alone, and one found late is erased (the translator model leaves the card for this stage
        # and is loaded again for the translation: one more load, only in projects that needed a second reading)
        todo = [p for p in pages if not os.path.isfile(self.path(jid, "clean", p + ".png"))]
        from .worker import detect as _detect   # late: the reader's own rule (it loads no model)
        for p in todo:   # the reading is final: last marks on the pieces before the erase
            lp = self.path(jid, "layout", p + ".json")
            lay = _read(lp)
            # a shout read as a sound effect ("open up!") is speech: erased and translated like a bubble; a second reading
            # that copied a touching piece's words loses them (a copy left without text is kept as drawn: keep_why
            # "repeated"); a piece found as text that reads like one of the page's sound effects is that sound drawn
            # again (one kind for both); pieces of one page that still hold the same words (one caption read twice) are
            # marked for the page's report
            if lay and (checks.fit_page(lay.get("units") or []) + checks.fit_page(lay.get("blocks") or []) + checks.fit_page(lay.get("reader_saw") or []) +
                        translate.speech_units(lay, src) + _detect.settle_repeats(lay, src) +
                        _detect.same_sounds(lay, src) + mark_repeated(lay)):
                _write(lp, lay)
        # ⚡ where the translation gets a planner on a card that is not exclusive, the pages' first erase
        # runs beside the translation (_FirstErase, started with it below), not in a stage of its own before it: the
        # erase needs nothing of the translation, and the translation nothing of the erase; a page goes on to its
        # lettering once it has both. `beside` = those pages; `owed` = the ones of them still to erase
        plans = self.llm_slots() > 1 and art_plan.on(self.cfg) and not self.signs   # the translation gets a planner
        # (art_plan.Planner)
        beside = self._erase_beside(jid, pages, todo) if plans else []
        owed = set(beside)
        todo = [p for p in todo if p not in owed]
        if todo:
            t0 = time.time()
            self._gpu_stage(jid, "inpaint", todo, "erasing")
            t["erase"] = round(t.get("erase", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        # 🤖 / ✍ (transapp/who.py): a page the person's AI agent or the person translates gets blank lines here
        # and no model translates it; a Mix page not decided yet is neither translated nor lettered
        kinds = who_mod.kinds(self.read(jid), pages)
        who_mod.prepare(self, jid, [p for p in pages if kinds[p] in ("agent", "me")], _write)
        undecided = {p for p in pages if kinds[p] == who_mod.CHOOSE}
        held = self._held_back(jid, pages)
        undecided |= held
        # ✎ / 🈂 single lines marked in 💾 Apply (source text corrected by hand, or 🈂 this line): only
        # those lines are translated (the page's other lines as context), then the page is lettered again (below)
        for p in pages:
            n = sum(1 for v in ((_read(self.path(jid, "trans", p + ".json")) or {}).get("units") or {}).values()
                    if isinstance(v, dict) and v.get("redo"))
            if n and p not in held:
                marked[p] = n
        # A page whose lines do not come (its request failed) does not stop the others: it keeps its lines and its picture,
        # the others are lettered, and the run ends with that page's error after them (below; the page's lines stay marked).
        # When none comes, or the translator is out (an error with `ends_run`), the run ends here
        todo = [p for p in pages if p in marked]
        unbrought = {}   # {page: the error} of the pages whose marked lines did not come
        if todo:
            t0 = time.time()
            in_a_row = 0
            for n, p in enumerate(todo, 1):
                self._check(jid)
                if in_a_row >= LINES_FAIL_ROW:   # (two pages one after the other: the rest is not asked for nothing)
                    unbrought[p] = unbrought[todo[n - 2]]
                    continue
                self._set(jid, state="translating", progress={"step": n, "of": len(todo)}, note="lines marked again")
                try:
                    self._translate_lines(jid, p)
                except Stopped:
                    raise
                except Exception as e:
                    if len(todo) == 1 or getattr(e, "ends_run", False):
                        raise
                    self.log(f"[transapp] page {p}: its lines were not translated again: {e}")
                    unbrought[p] = e
                    in_a_row += 1
                    continue
                in_a_row = 0
                letter.discard(p)   # (translated again: lettered as such a page, its artwork lines planned too)
                try:
                    os.remove(self.path(jid, "out", p + ".png"))
                except OSError:
                    pass
            if unbrought and len(unbrought) == len(todo):
                raise unbrought[todo[-1]]
            for p in unbrought:
                marked.pop(p)
            t["translate"] = round(t.get("translate", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        # 🈂 translate page by page; each translated page is lettered at once on the CPU next to it (the translator model
        # stays loaded), so the finished pages show up one by one instead of all at the end
        todo = [p for p in pages if p not in undecided and not os.path.isfile(self.path(jid, "trans", p + ".json"))]
        rekept = set()   # pages where a piece on the art was kept as drawn after the translation, not erased again
        # beside it (erased again below)
        if todo:
            t0 = time.time()
            letterer = _Letterer(self, jid)
            # 🖌 with several request slots (llm.parallel > 1) the artwork lines are planned on the other slots while
            # the next pages are translated (art_plan.Planner): the translation's own chain — the page before, the
            # names so far — stays one page after the other, so its text is what it is with one slot. One slot is left
            # to it while it runs (spare: its request never waits behind a page's many lines), all of them after it
            planner = art_plan.Planner(self, jid, self.llm_slots(), spare=1) if plans else None

            def go_on(p):   # a translated page whose erase is what it letters: its artwork lines planned, then lettered
                if planner is not None:
                    planner.add(p, then=letterer.add)   # (lettered when its last line is planned)
                    return
                if self.signs:
                    self.signs.note(jid, [p])   # 🖌 its artwork lines get their lettering once every page is there
                else:
                    art_plan.plan_pages(self, jid, [p])   # 🖌 its artwork lines' lettering first (a page left out
                    # here is planned before the lettering below)
                letterer.add(p)

            # ⚡ a card that is not exclusive, with a planner: a page that must be erased again is erased
            # beside the translation (_Eraser: the same steps as the stage below), then goes on like any other page —
            # it does not wait for the translation's end with its erase, its lines' plans and a lettering stage
            eraser = _Eraser(self, jid, go_on) if planner is not None and not getattr(self.gate, "exclusive", True) else None
            if eraser is not None and self._erase_likely(jid, todo):
                eraser.warm()   # (its worker and model are ready when the first such page is translated)

            def translated(p):   # a page whose erase kept a piece the translation letters, or left the letters of a
                # piece on the art (kept as drawn now), is erased again first: beside the translation (eraser), else
                # it waits for its erase (below)
                if self._erase_owed(jid, p):
                    if eraser is not None:
                        eraser.add(p)
                    return
                if self._keep_unerased(jid, p):
                    if eraser is not None:
                        eraser.add(p)
                    else:
                        rekept.add(p)
                    return
                go_on(p)

            def erased(p):   # a first erase beside the translation is over: its report may show a page to erase again
                if eraser is not None and self._erase_likely(jid, [p]):
                    eraser.warm()

            first = None   # ⚡ the first erases beside the translation (`beside`: then there is a planner and an eraser)

            def both(p):   # a translated page: on (translated) once its first erase is there too
                if first is not None:
                    first.when(p, translated)
                else:
                    translated(p)
            try:
                if beside:
                    first = _FirstErase(self, jid, beside, self.page_slots(), each=erased)
                self._translate(jid, todo, on_page=both)
                if planner is not None:
                    planner.all_slots()   # the translation is over: its slot plans too
                if first is not None:
                    first.close()     # every first erase is over, its page handed on (or left for the stage below)
                if eraser is not None:
                    eraser.close()    # every page it took is erased and handed on (or left for the stage below)
                if planner is not None:
                    planner.close()   # every line planned (a line's own error ends the run here, as it did in its page)
            finally:
                if first is not None:
                    first.abort()
                    owed = first.failed
                if eraser is not None:
                    eraser.abort()
                    rekept |= eraser.failed
                if planner is not None:
                    planner.abort()
                letterer.close()
            t["translate"] = round(t.get("translate", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        # ⚡ a first erase still owed (it failed beside the translation, its worker did not start, or no translation
        # ran after all): the stage erases the page, and its failure there is the run's, as before. With the choices
        # as they are by now, like every erase after the translation; a file a worker left half-way goes first
        todo = [p for p in pages if p in owed]
        if todo:
            t0 = time.time()
            self._erase_again(jid, todo)
            t["erase"] = round(t.get("erase", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        # 🧽 the erase ran before the translation, with the keep defaults: a piece the translation then decided to letter
        # (an unsure sound effect the model wrote in the target language, with 🔊 on) still has its source letters on
        # the erased page. Such pages are erased again now, with the translation's choices, before they are lettered
        # (one more stage only in projects that have such a piece)
        # A piece outside balloons whose letters the erase left (it refused to wipe the art under a big sound effect) is
        # kept as drawn, and its page erased again so it shows whole, not half wiped; when that erase leaves another
        # such piece, once more (keeps only grow: at most two rounds, and a last erase when the second one kept a piece
        # too, so that no kept piece is shown half wiped)
        # (a page that is only lettered again for a multi-page edit, `letter`, has its picture and keeps its keep flags:
        # that edit changed none, and a flag set here would be a change of the page's lines with no step for it)
        todo = [p for p in pages if p not in undecided and (p in letter or not os.path.isfile(self.path(jid, "out", p + ".png")))]
        again = [p for p in todo if p in rekept or self._erase_owed(jid, p) or (p not in letter and self._keep_unerased(jid, p))]
        for _n in range(3):
            if not again:
                break
            t0 = time.time()
            self._erase_again(jid, again)
            t["erase"] = round(t.get("erase", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
            again = [p for p in again if p not in letter and self._keep_unerased(jid, p)] if _n < 2 else []
        # 🔤 letter what is still missing (pages translated before a restart, a page whose quick lettering failed, a page
        # erased again just now, a page whose lines a multi-page edit changed)
        if todo:
            t0 = time.time()
            # 🖌 artwork lines not planned yet (a page erased again, a line translated again, a page of an earlier run):
            # the project's translator model plans their lettering first (a line planned for its text is skipped).
            # Not for a page only lettered again for a multi-page text edit (`letter`): no model works for an edit, so a
            # line whose text a person changed there is lettered by this app (as a 💾 Apply of one page does)
            if self.signs:
                self.signs.note(jid, [p for p in todo if p not in letter])
            else:
                art_plan.plan_pages(self, jid, [p for p in todo if p not in letter], state="lettering")
            self._worker(jid, "typeset", todo, "lettering", edited={p: None for p in todo if p in letter or p in marked})
            t["letter"] = round(t.get("letter", 0) + time.time() - t0, 1)
            self._set(jid, timings=t)
        for p in pages:
            self._page_faults(jid, p)
        self._hist_after_run(jid, pages, redo_what, marked, held)
        # 👀 the pages skip_plain left out: written into the output as they came in (the reading, the erase and the
        # lettering never saw them), so the project's export holds every page and a cover stays a cover
        kept = 0
        for p in plain:
            if self._keep_page_as_it_was(jid, p):
                kept += 1
        if plain:
            looks_info = dict(self.read(jid).get("looks") or {})
            # `kept` = how many of them were written back as they came (a page that could not be copied is left out of
            # the reading but not marked as kept). For the operator and the tests; no page reads it.
            looks_info["kept"] = kept
            self._set(jid, looks=looks_info)
        t["total"] = round(sum(v for k, v in t.items() if k != "total"), 1)
        if unbrought:   # everything else is done: the pages whose marked lines did not come wait for the next run
            self._set(jid, timings=t, redo=[{"page": p, "what": "line"} for p in unbrought], lines_failed=list(unbrought))
            p, e = next(iter(unbrought.items()))
            raise RuntimeError(f"page {p}: {_plain_error(e)}") from e
        # 🤖 / ✍ a project whose pages still wait for their lines rests "awaiting" (with its counts) instead of "done"
        self._set(jid, **self._held_end(jid, who_mod.end_state(self, jid)), progress=None, timings=t, note="",
                  finished=time.time(), redo=[])
        if self.keeper:
            self.keeper.ended(jid)

    # ------------------------------------------------------------ pages a run holds back
    hold_back = None   # (jid, pages) -> the pages to hold back; set only through headless.Session.hold_back

    def _held_back(self, jid, pages):
        """The pages this run neither translates nor letters although they are read and cleared, as hold_back
        says. -> a set of page names; empty wherever no rule is set (the local app,
        every test without one): the run is then exactly as before."""
        fn = self.hold_back
        if fn is None:
            return set()
        return {p for p in fn(jid, list(pages)) or () if p in pages}

    def _held_end(self, jid, end):
        """The run's end state (who.end_state's fields) with the pages held back: a project one of whose shown pages
        is held rests "awaiting" (job.json `held` = how many), whatever else it waits for; `held` goes when none is.
        Without a rule: `end` as it is."""
        if self.hold_back is None:
            return end
        job = self.read(jid)
        n = len(self._held_back(jid, self.visible_pages(jid, job)))
        if n:
            return {**end, "state": who_mod.AWAITING, "held": n}
        return {**end, "held": None} if "held" in job else end

    # ------------------------------------------------------------ the decode child's limits for a project's run
    def _decode_of(self, jid):
        """self.decode with the project's Stop (and the app's shutdown): a decode, or its wait for the import lock, ends
        then; a run's decode waits for its turn as long as it takes (no "busy": nobody is waiting on an answer)."""
        return dict(self.decode, stop=lambda: jid in self.stop_ids or self.closed)

    def _pictures(self, jid):
        """The translate step's page pictures (translate.picture_part / read_messages `make`): the picture sent with a
        translation request and the reading step's crops are made by the decode child (pageimport.page_pictures) under
        the project's limits and its Stop, so no page's pixels are decoded in this process; it reads only the child's
        JPEG / PNG bytes."""
        d = self._decode_of(jid)

        def make(path, ask):
            try:
                return pageimport.page_pictures(path, ask, self.path(jid), self.mp, memory_mb=d["memory_mb"],
                                                seconds=d["seconds"], log=self.log, stop=d["stop"])
            except pageimport.Stopped:
                raise Stopped() from None
        return make

    def _looks_paths(self, jid, pages):
        """The page files the comic check will ask for, in its order (pageimport.measuring reads them a few at a time
        ahead): every page with skip_plain on, else looks.sample's."""
        src = self.path(jid, "src")
        paths = [os.path.join(src, _srcname(src, p)) for p in pages]
        if (self.read(jid).get("options") or {}).get("skip_plain"):
            return paths
        return [paths[i] for i in looks.sample(len(paths))] if paths else []

    # ------------------------------------------------------------ download
    def _last_number(self, jid):
        """The highest number a page's picture has: a new page is named after it. Not the count: a page deleted
        meanwhile leaves a gap, and the count would name a page that is there."""
        return max([int(m.group()) for m in (re.match(r"[0-9]+", p) for p in self.pages(jid)) if m] or [0])

    def _drop_half_link(self, jid):
        """The pages of a link that was not read to its end (⏹, or the app was killed) go: ▶ Continue reads it anew.
        link_from in job.json: the last page's number before that link."""
        at = self.read(jid).get("link_from")
        if at is None:
            return
        for f in os.listdir(self.path(jid, "src")):
            m = re.match(r"[0-9]+", f)
            if m and int(m.group()) > at:
                os.remove(self.path(jid, "src", f))
        self._set(jid, link_from=None)

    def _download(self, jid, url, src):
        n = self._last_number(jid)
        most = self.max_pages + n - len(self.pages(jid))   # (max_pages counts pages, not numbers)
        try:
            download.download(url, self.path(jid, "src"), self.path(jid, "dl_tmp"), n, most, log=self.log,
                              sizes=self.sizes, mp=self.mp, decode=self._decode_of(jid))
        except pageimport.Stopped:   # ⏹ while a link is read: "stopped", not "failed"
            raise Stopped() from None

    # ------------------------------------------------------------ worker (GPU stages)
    def _worker_cmd(self, jid, cmd, pages):
        p = self.cfg.get("paths") or {}
        return [p.get("worker_python") or sys.executable, "-m", p.get("worker_module") or "transapp.worker", cmd,
                self.path(jid), *pages]

    def _worker_env(self):
        p = self.cfg.get("paths") or {}
        # the app's environment without the API token and the model key (the worker needs neither)
        env = config.child_env(PYTHONUNBUFFERED="1", TQDM_DISABLE="1", HF_HUB_OFFLINE="1",
                               TRANSAPP_MODELS=p.get("models") or "", TRANSAPP_MAX_PAGE_MP=f"{self.mp:g}",
                               TRANSAPP_GPU_PAGE_MP=f"{config.gpu_page_mp(self.cfg):g}")
        if p.get("fonts"):
            env["TRANSAPP_FONTS"] = p["fonts"]
        # ⚡ the workers' processor use (measured on real pages), from this app's config whatever the
        # environment holds: gpu.quiet_threads (worker/common.quiet_threads), gpu.left_readers (typeset._left_reader)
        g = self.cfg.get("gpu") or {}
        env["TRANSAPP_LEFT_LATER"] = "0"   # (_worker: "1" for a request's lettering, left_later.py)
        env["TRANSAPP_GPU_QUIET_THREADS"] = "1" if config.truthy(g.get("quiet_threads")) else "0"
        try:
            env["TRANSAPP_GPU_LEFT_READERS"] = str(max(1, min(16, int(g.get("left_readers") or 1))))
        except (TypeError, ValueError):
            env["TRANSAPP_GPU_LEFT_READERS"] = "1"
        return env

    def _gpu_stage(self, jid, cmd, pages, state, held=False):
        if held:   # the run holds the card's gate already (_find_ahead; never on an exclusive card)
            self._worker(jid, cmd, pages, state)
            return
        if self.signs:
            self.signs.make_way()
        told = [False]

        def waiting(reason):
            if not told[0]:
                self._set(jid, state="waiting", progress=None, note="waiting: " + reason)
                told[0] = True

        if getattr(self.gate, "exclusive", True):
            self.llm.stop(wait_reply=True)   # the translator model leaves the card (its reply is finished first)
        with self._card("vision:" + jid, check=lambda: self._check(jid), on_wait=waiting,
                        make_room=lambda: self.llm.stop(wait_reply=True), poll=self.poll):
            self._worker(jid, cmd, pages, state)

    def llm_slots(self):
        """llm.parallel: how many requests the translator model answers at the same time (Llm.slots); 1 for a stand-in
        without the setting."""
        f = getattr(self.llm, "slots", None)
        try:
            return max(1, min(16, int(f()))) if callable(f) else 1
        except (TypeError, ValueError):
            return 1

    def _each_page(self, jid, todo, fn, note, state="reading"):
        """fn(page) for the pages of a stage whose work is requests to the translator model (the reading of found
        pieces, of vlm pages, of unsure text): one page after the other, or — llm.parallel > 1 — as many side by side
        as the model has request slots (and the project has pages). Each page's work is its own (its own layout file,
        no word of another page), so the result is the same; the progress counts the pages started. An error on a
        page (a Stop too) lets the pages in work end, starts no further one, and is raised."""
        slots = min(self.llm_slots(), len(todo))
        if slots <= 1:
            for n, p in enumerate(todo, 1):
                self._check(jid)
                self._set(jid, state=state, progress={"step": n, "of": len(todo)}, note=note)
                fn(p)
            return
        lock, errors, pages = threading.Lock(), [], iter(list(enumerate(todo, 1)))

        def work():
            while True:
                with lock:
                    if errors:
                        return
                    n, p = next(pages, (0, None))
                    if p is None:
                        return
                    try:
                        self._check(jid)
                        self._set(jid, state=state, progress={"step": n, "of": len(todo)}, note=note)
                    except BaseException as e:   # noqa: BLE001 - a Stop: raised below, from the run's own thread
                        errors.append(e)
                        return
                try:
                    fn(p)
                except BaseException as e:   # noqa: BLE001
                    with lock:
                        errors.append(e)
                    return

        threads = [threading.Thread(target=work, daemon=True, name=f"pages-{i}") for i in range(slots)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        if errors:
            raise errors[0]

    def _load_early(self, jid, finder_on):
        """⏩ llm.early_load: a card that is not exclusive (gpu.exclusive = false) holds this app's translator model
        next to the page workers anyway, so its load need not wait for the first request: it starts now, in the
        background, while the pages are read (the project's context first, as the run sets it later, so it loads once).
        Nothing happens without the setting (the default), on an exclusive card (the model stays off it during the
        picture stages), with an external endpoint, or when the model runs already. An early load that fails is no
        error here: the first request loads it again and says why."""
        if not config.truthy((self.cfg.get("llm") or {}).get("early_load", False)):
            return
        if getattr(self.gate, "exclusive", True) or getattr(self.llm, "mode", "") != "managed":
            return
        use_ctx = getattr(self.llm, "use_ctx", None)
        try:
            if use_ctx:
                use_ctx(self._finder_ctx() if finder_on else None)
            if self.llm.running():
                return
        except Exception:   # noqa: BLE001
            return

        def load():
            try:
                with self.llm.lock:
                    self.llm.ensure()
            except Exception as e:   # noqa: BLE001
                self.log(f"[transapp] {jid}: the translator model did not load early ({type(e).__name__}); "
                         "it loads when it is first asked")

        threading.Thread(target=load, daemon=True, name="llm-early").start()

    def _finder_on(self, jid):
        """🔍 Does this project's run use the text finder? Its own option (options.finder; a project made before the
        option existed has none: off) and the machine's switch (finder.on in config.toml)."""
        return (self.read(jid).get("options") or {}).get("finder") is True and \
            config.truthy((self.cfg.get("finder") or {}).get("on", True))

    def _finder_ctx(self):
        """The translator model's context in a project read with the text finder (finder.translator_ctx)."""
        v = (self.cfg.get("finder") or {}).get("translator_ctx")
        return int(v) if v else None

    def _finder_env(self, env):
        """The finder worker's own settings: its servers and models (paths only: no key is in this section)."""
        env["TRANSAPP_FINDER"] = json.dumps(config.finder_section(self.cfg))   # paths resolved under [paths] models
        env["TRANSAPP_FINDER_MIN_RAM_GB"] = f"{getattr(self.gate, 'min_ram_gb', 0) or 0:g}"
        return env

    def _ahead_readers(self):
        """finder.ahead_readers: 0 = the finder after the reading (the default); 1 … 16 = its fast pass beside the
        reading, with at most this many reading processes next to it. A bad value: 0."""
        try:
            n = int((self.cfg.get("finder") or {}).get("ahead_readers") or 0)
        except (TypeError, ValueError):
            n = 0
        return max(0, min(16, n))

    def _ahead_sweep(self, jid):
        """The answers a pass ahead kept (finder/<page>.ahead.json, and a half-written one): they live from the pass
        to the finder stage's end of ONE run, so none is ever taken for a later run's."""
        d = self.path(jid, "finder")
        try:
            names = os.listdir(d)
        except OSError:
            return
        for name in names:
            if name.endswith((".ahead.json", ".ahead.json.tmp")):
                try:
                    os.remove(os.path.join(d, name))
                except OSError:
                    pass

    def _find_ahead(self, jid, pages, held):
        """⏩ The text finder's fast pass beside the reading (finder.ahead_readers; _FindAhead; ⚡ measured on real
        pages). -> the started pass, or None = the stages one after the other, as always: the setting is off, the
        card is exclusive (one model at a time), the fast model is not installed, or no page is the finder's.
        With a pass, `held` (the run's ExitStack) holds the card's gate from here to the finder stage's end - the pass
        outlives the reading stage, and nothing else may come onto the card beside it - ends the pass on every way
        out, and removes its kept answers; the reading runs in at most finder.ahead_readers processes meanwhile (the
        card holds them, the fast model and the translator at once)."""
        n = self._ahead_readers()
        if not n or getattr(self.gate, "exclusive", True):
            return None
        if config.finder_missing(config.finder_section(self.cfg), "fast"):
            return None
        ft = set(self.read(jid).get("finder_todo") or [])
        ask = [p for p in pages if p in ft and "finder" not in (_read(self.path(jid, "layout", p + ".json")) or {})]
        if not ask:
            return None
        told = [False]

        def waiting(reason):
            if not told[0]:
                self._set(jid, state="waiting", progress=None, note="waiting: " + reason)
                told[0] = True

        held.callback(self._ahead_sweep, jid)
        held.enter_context(self._card("vision:" + jid, check=lambda: self._check(jid), on_wait=waiting,
                                          make_room=lambda: self.llm.stop(wait_reply=True), poll=self.poll))
        held.callback(self.readers.pop, jid, None)
        self.readers[jid] = n
        ahead = _FindAhead(self, jid, ask)
        held.callback(ahead.abort)
        return ahead

    def _worker(self, jid, cmd, pages, state, later=False, edited=None):
        """One stage's worker process over these pages, until it has ended. `later` = a request letters them: their
        leftover check follows its answer where the app does that (left_later.py). `edited` = {page: the lines changed, None =
        not known} of those lettered again after an edit (a request's: all): the other lines keep their letter size
        (typeset.kept_sizes)."""
        self._set(jid, state=state, progress={"step": 0, "of": len(pages)}, note="")
        env = self._worker_env()
        if cmd == "typeset":
            env["TRANSAPP_KEEP_SIZES"] = json.dumps({**({p: None for p in pages} if later else {}), **(edited or {})})
        later = later and self.later is not None
        if later:
            env["TRANSAPP_LEFT_LATER"] = "1"
        if cmd == "finder":
            self._finder_env(env)
        if cmd == "detect" and jid in self.lang_look:
            env["TRANSAPP_LANG_LOOK"] = json.dumps(self.lang_look[jid]["pages"])
        groups = self._page_groups(cmd, pages, self.readers.get(jid) if cmd == "detect" else None)
        err, last_error = [], None
        # 🔤 a lettering worker takes its turn against the translator model's load (exclusive card; _side_turn), from its
        # start until it has ended (its graphics memory is free only then); without the check it does not use the card
        with (self._side_turn(lambda: self._check(jid)) if cmd == "typeset" and not later else contextlib.nullcontext()):
            if len(groups) > 1:   # gpu.page_slots: the stage's pages in several worker processes side by side
                pages = self._workers(jid, cmd, groups, env, pages)
                if not pages:
                    return
                # one of them failed. Several at once may be more than the card or the memory holds, so the pages
                # left get ONE process, as without slots (below): only what fails there too is the stage's failure
                self._set(jid, progress={"step": 0, "of": len(pages)}, note="")
            p = subprocess.Popen(self._worker_cmd(jid, cmd, pages), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, env=env, cwd=config.REPO, start_new_session=True)
            th = threading.Thread(target=lambda: err.extend(p.stderr.readlines()), daemon=True)
            last_error = self._worker_read(jid, p, th, pages)
        th.join(timeout=5)
        self._check(jid)
        if p.returncode != 0:
            tail = "".join(err[-6:])[-500:]
            self.log(f"[transapp] worker {cmd} failed:\n{tail}")
            if p.returncode < 0 and cmd == "detect" and not self.lang_look.get(jid, {"over": True})["over"]:
                self._set(jid, lang_off=True)   # (killed, by the memory's guard perhaps: ▶ Continue reads without the look)
            raise RuntimeError(last_error or f"{cmd} stopped (code {p.returncode})")

    def page_slots(self):
        """gpu.page_slots: how many pages a stage works on at the same time (1 … 16; a bad value: 1). 1 = one page after
        the other, as on a small card."""
        try:
            n = int((self.cfg.get("gpu") or {}).get("page_slots") or 1)
        except (TypeError, ValueError):
            n = 1
        return max(1, min(16, n))

    def letter_workers(self):
        """gpu.letter_workers: how many kept lettering workers letter beside the translation on a card that is not
        exclusive (_Letterer; 1 … 16; a bad value: 1). 1 = one, as before."""
        try:
            n = int((self.cfg.get("gpu") or {}).get("letter_workers") or 1)
        except (TypeError, ValueError):
            n = 1
        return max(1, min(16, n))

    def _page_groups(self, cmd, pages, most=None):
        """The pages of one reading / erasing / lettering stage, dealt out to its worker processes: as many as
        gpu.page_slots, never more than there are pages (2 pages and 4 slots: 2 processes with a page each; 1 page: one
        process, as without slots). Dealt in turn (page 1, 5, 9 … to the first of four), so the pages finish about in
        their order. The text finder is always one process: its slots are inside its one model server
        (finder.parallel). `most`: never more processes than this (the reading while the finder's fast pass runs
        beside it: _find_ahead)."""
        k = 1 if cmd == "finder" else min(self.page_slots(), len(pages))
        if most:
            k = min(k, max(1, int(most)))
        if k <= 1:
            return [list(pages)]
        return [list(pages[i::k]) for i in range(k)]

    def _worker_event(self, jid, ev, of, step=None):
        """One event line of a worker process into the project's state. `step`: the progress step to show for a page
        line (several processes: the pages started over all of them); None = the line's own. -> its error text, or
        None."""
        if "page" in ev:
            self._set(jid, progress={"step": ev["page"] if step is None else step, "of": ev.get("of", of) if step is None else of},
                      note=ev.get("stage", ""))
        elif ev.get("stage") == "loading":
            self._set(jid, note="loading " + str(ev.get("what", "models")))
        if isinstance(ev.get("lang"), dict):
            self._lang_said(jid, ev["lang"])
        if ev.get("stock_failed"):   # T-FAILSAFE: the stock text-finder build could not start; the pages kept the
            # fast finder's result and the project goes on. Recorded on the project so a person sees it without
            # reading the worker's stream, and never cleared by a later page line.
            # the worker already cuts paths (finder.no_paths); _plain_error again here, so no worker text names a
            # folder of this computer in the client's answer or the sealed folder
            reason = str(ev.get("reason") or "")
            self._set(jid, finder_stock_failed=True, finder_stock_reason=_plain_error(self._worker_words(reason)) if reason else "")
        if ev.get("through_error"):   # (worker/inpaint.py, seen_through; with the page's name worker/see_through.py, look: an error's class name)
            self.log(f"[transapp] {jid}: " + (f"page {ev['name']}: " if ev.get("name") else "") + "the look for balloons a drawing shines through "
                     f"ended with {ev['through_error']}; " + ("the page stays as it was found" if ev.get("name") else "the text is erased as in any other balloon"))
        if ev.get("label_error"):   # (worker/inpaint.py, on_label: an error's class name)
            self.log(f"[transapp] {jid}: the look for words on a painted label ended with {ev['label_error']}; the text is erased as anywhere else")
        if ev.get("boxed_error"):   # (worker/finder.py: an error's class name)
            self.log(f"[transapp] {jid}: page {ev.get('name')}: the search for drawn boxes ended with {ev['boxed_error']}; "
                     "the page stays as it was found")
        if ev.get("drawn_error"):   # (worker/drawn_shape.py, the same)
            self.log(f"[transapp] {jid}: page {ev.get('name')}: the look for faces taken for balloons ended with {ev['drawn_error']}; "
                     "the page stays as it was found")
        if ev.get("bare_error"):   # (worker/bare_shape.py, the same)
            self.log(f"[transapp] {jid}: page {ev.get('name')}: the look for balloons without an outline ended with {ev['bare_error']}; "
                     "the page stays as it was found")
        return self._worker_words(str(ev["error"])) if ev.get("error") else None

    def _worker_words(self, text):
        """A page worker's error text. On a card this app's stages take in turn (gpu.exclusive), out of memory is the
        page's fault only when the numbers say so (_page_too_big); else another program held some of the card, and the
        person reads that (llm.CARD_FULL; the worker's own text is in the log). Not exclusive: as it came."""
        if getattr(self.gate, "exclusive", False) and _card_memory(text) and not _page_too_big(text):
            return llm_mod.CARD_FULL
        return text

    def _worker_ask(self, jid, cmd, page, req, state):
        """A worker command that is asked one thing about a page (one JSON line on its stdin) and answers one ({cmd: the
        answer} on its stdout; worker/boxes.py). -> the answer; RuntimeError when it fails or gives none."""
        self._set(jid, state=state, progress={"step": 0, "of": 1}, note="")
        got = {}
        with self._ask_turn(req, lambda: self._check(jid)):   # (it may use what is free on the card: as a lettering worker)
            p, th, err = self._ask_start(jid, cmd, page, req)
            last_error = self._worker_read(jid, p, th, [page], got.update)
        th.join(timeout=5)
        self._check(jid)
        if p.returncode != 0 or not isinstance(got.get(cmd), dict):
            tail = "".join(err[-6:])[-500:]
            self.log(f"[transapp] worker {cmd} failed:\n{tail}")
            raise RuntimeError(last_error or f"{cmd} stopped (code {p.returncode})")
        return got[cmd]

    def _ask_start(self, jid, cmd, page, req):
        """The process of a worker command that is asked one thing, its question given. -> (it, the thread that will read
        its stderr, not started yet, and the list that thread fills)."""
        env = self._worker_env()
        if req.get("card") is False:   # (it does not see the card at all)
            env["CUDA_VISIBLE_DEVICES"] = ""
        p = subprocess.Popen(self._worker_cmd(jid, cmd, [page]), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=env, cwd=config.REPO,
                             start_new_session=True)
        try:
            p.stdin.write(json.dumps(req) + "\n")
            p.stdin.close()
        except OSError:   # (it has ended already: its code says so)
            pass
        err = []
        return p, threading.Thread(target=lambda: err.extend(p.stderr.readlines()), daemon=True), err

    def _worker_read(self, jid, p, th, pages, take=None):
        """A started worker's event lines, until it has ended (_worker). `take`: is given every line too (_worker_ask).
        -> its last error line, or None."""
        self.procs[jid] = p
        th.start()
        last_error = None
        try:
            for line in p.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                last_error = self._worker_event(jid, ev, len(pages)) or last_error
                if take:
                    take(ev)
                if self._ends(jid):
                    p.terminate()
            p.wait()
        finally:
            if self.procs.get(jid) is p:
                del self.procs[jid]
        return last_error

    def _workers(self, jid, cmd, groups, env, pages):
        """One stage's pages in several worker processes at the same time (gpu.page_slots; _page_groups dealt the pages).
        Each process is the same worker as always, with its own share of the pages; their event lines come to this thread
        one by one, so the project's state is written as with one process. The progress counts the pages started over all
        of them. A Stop ends all of them. -> [] when every process ended well. A process that fails ends the others at
        once, and the pages not finished by then come back, in the stage's order (the page each ended process was at,
        and the ones after it): _worker gives them one process, as without slots."""
        of = len(pages)
        lines = queue.Queue()
        group = _Procs()
        try:
            for g in groups:
                group.procs.append(subprocess.Popen(self._worker_cmd(jid, cmd, g), stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE, text=True, env=env, cwd=config.REPO,
                                                    start_new_session=True))
        except Exception:
            group.terminate()   # a process that could not start: the ones started are not left behind
            raise
        errs = [[] for _ in group.procs]

        def pump(i, p):
            try:
                for line in p.stdout:
                    lines.put((i, line))
            except (OSError, ValueError):
                pass
            p.wait()
            lines.put((i, None))

        threads = [threading.Thread(target=lambda e=e, p=p: e.extend(p.stderr.readlines()), daemon=True)
                   for e, p in zip(errs, group.procs)]
        threads += [threading.Thread(target=pump, args=(i, p), daemon=True) for i, p in enumerate(group.procs)]
        self.procs[jid] = group
        for th in threads:
            th.start()
        started, last, left, failed = [0] * len(groups), [None] * len(groups), len(groups), None
        try:
            while left:
                try:
                    i, line = lines.get(timeout=1.0)
                except queue.Empty:
                    if jid in self.stop_ids:
                        group.terminate()
                    continue
                if line is None:
                    left -= 1
                    if group.procs[i].returncode != 0 and failed is None:
                        failed = i
                        group.terminate()   # the stage has failed: the others do not work on
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                step = None
                if "page" in ev:
                    if isinstance(ev["page"], int) and not isinstance(ev["page"], bool) and ev.get("stage"):
                        started[i] = max(started[i], min(ev["page"], len(groups[i])))
                    step = sum(started)
                last[i] = self._worker_event(jid, ev, of, step) or last[i]
                if self._ends(jid):
                    group.terminate()
        finally:
            group.terminate()   # (nothing to end after a clean run: every process has ended)
            if self.procs.get(jid) is group:
                del self.procs[jid]
        for th in threads:
            th.join(timeout=5)
        self._check(jid)
        if failed is None:
            return []
        rest = {p for i, g in enumerate(groups) if group.procs[i].returncode != 0 for p in g[max(started[i] - 1, 0):]}
        tail = "".join(errs[failed][-6:])[-500:]
        # what happens next first, the worker's own error after it (a CUDA out-of-memory text alone is 300 characters)
        self.log(f"[transapp] worker {cmd}: process {failed + 1} of {len(groups)} failed, "
                 f"{len(rest)} of {of} pages go on in one process "
                 f"({last[failed] or 'code ' + str(group.procs[failed].returncode)}):\n{tail}")
        return [p for p in pages if p in rest]

    @contextlib.contextmanager
    def _card(self, who, **kw):
        """The graphics card for a page stage (gpu.Gate.hold); a check after the answer gives it up at once (left_later.py)."""
        with (self.later.card() if self.later else contextlib.nullcontext()), self.gate.hold(who, **kw):
            yield

    def _side_turn(self, check=None):
        """🔤 A lettering worker's turn on the graphics card against the translator model's load (gpu.Gate.side). Its
        leftover check may put manga-ocr and the layout model on the card (worker/typeset.check_left, a Japanese source);
        on an exclusive card it never starts while the model loads, and a load waits until it has ended (_load_wait):
        on a 12 GB card a load that fell together with it failed (cudaMalloc), and the project stopped. Once the model is
        loaded the two share the card as before. Not exclusive: no wait. check() may raise to give up."""
        side = getattr(self.gate, "side", None)
        if side is None:
            return contextlib.nullcontext()
        return side(loading=lambda: bool(getattr(self.llm, "loading", False)), check=check)

    def _load_ahead(self):
        """Exclusive card, managed model not started: its load is still to come (the translation's next page). The
        lettering next to the translation holds its first run until then (_Letterer). Started (loading or loaded), an
        external endpoint, or a card that is not exclusive: False."""
        return bool(getattr(self.gate, "exclusive", False) and getattr(self.llm, "mode", "") == "managed"
                    and not self.llm.running())

    def _load_wait(self):
        """The waiting reason when the translator model is not loaded and may not load now (lettering workers on an
        exclusive card: gpu.Gate.side_busy), else None. Loaded, or an external endpoint: None (nothing loads here)."""
        busy = getattr(self.gate, "side_busy", None)
        if busy is None or getattr(self.llm, "mode", "") != "managed" or self.llm.running():
            return None
        if self.later:
            self.later.halt()   # (a check after the answer gives way: the load does not wait for its end)
        return busy()

    # ------------------------------------------------------------ translator model
    def chat(self, jid, messages, max_tokens=2000, schema=None, name="comic_page", temperature=0.3):
        """One non-streamed, JSON-constrained reply; waits while the graphics card is taken (state "waiting").
        With several request slots (llm.parallel > 1) several threads ask at once (the artwork lines' planner, the
        reading of several pages, next to the translation): never more of them at a time than the model has slots."""
        def ask():
            return self.llm.complete(messages, max_tokens=max_tokens, schema=schema, name=name, temperature=temperature)
        if self._load_ahead():   # not loaded yet: the wait for the card and the load come first, so the project stops
            self._model_up(jid)  # saying "waiting" when the model is up, not minutes later with its first answer
        turn = self._chat_turn()
        if turn is None:
            return self._when_card_free(jid, ask)

        def ask_in_turn():
            while not turn.acquire(timeout=1.0):
                self._check(jid)   # (a Stop ends the wait for a free slot)
            try:
                return ask()
            finally:
                turn.release()
        return self._when_card_free(jid, ask_in_turn)

    def _chat_turn(self):
        """The requests' turn-taker for llm.parallel > 1 (a semaphore of that many); None with one slot: one thread asks."""
        n = self.llm_slots()
        if n <= 1:
            return None
        with self._wait_mu:
            if self._turns is None or self._turns[0] != n:
                self._turns = (n, threading.BoundedSemaphore(n))
            return self._turns[1]

    def _model_up(self, jid):
        """The translator model loaded (managed), waiting while the graphics card is taken, as chat() waits: the guard counts
        a page's tokens with the server's own tokenizer and reads its real context."""
        def up():
            with self.llm.lock:
                self.llm.ensure()
        self._when_card_free(jid, up)

    def _when_card_free(self, jid, fn):
        """fn() -> its result; while it raises llm.Busy(wait=True) the project shows "waiting" and fn is tried again (3 h at
        most). A load that must wait for lettering workers (_load_wait) waits the same way, and is tried again as soon
        as the last of them has ended. A load that found the card full (llm.CardFull) is tried again after a little
        while, twice at most (_full_again)."""
        t0, told, ok = time.time(), False, False
        try:
            while True:
                self._check(jid)
                side = None
                try:
                    side = self._load_wait()
                    if side:
                        raise llm_mod.Busy(side, wait=True)
                    out = fn()
                    ok = True
                    self._full.pop(jid, None)
                    return out
                except llm_mod.CardFull:
                    wait = self._full_again(jid)
                    if wait is None:
                        raise
                    if not told:
                        self._wait_shown(jid, "waiting: " + gpu_mod.SIDE_WHY)
                        told = True
                    until = time.time() + wait
                    while time.time() < until:
                        self._check(jid)   # (a Stop ends the wait)
                        time.sleep(min(self.poll, 1.0))
                except llm_mod.Busy as e:
                    if not e.wait or time.time() - t0 > 3 * 3600:
                        raise RuntimeError(str(e)) from None
                    if not told:
                        self._wait_shown(jid, "waiting: " + str(e))
                        told = True
                    if side:
                        self.gate.side_wait(self.poll)
                    else:
                        time.sleep(self.poll)
        finally:
            if told:
                self._wait_over(jid, ok)

    def _full_again(self, jid):
        """The translator model's load found the graphics card full. -> the seconds to wait before the next try, or None:
        no more tries. The count is one for the whole run, until a load goes well: a project of many pages that goes on
        without the model's answers does not wait again at each of them."""
        with self._wait_mu:
            n = self._full.get(jid, 0)
            if n < len(CARD_FULL_WAITS):
                self._full[jid] = n + 1
                return CARD_FULL_WAITS[n]
            if self.current != jid:   # (a request outside a run: the next one has its own tries)
                self._full.pop(jid, None)
            return None

    def _wait_shown(self, jid, note):
        """The project shows "waiting" while a request waits for the card. Several requests may wait at once
        (llm.parallel): the state from before the first of them is kept, and put back when the last has ended."""
        with self._wait_mu:
            w = self._waits.get(jid)
            if w is None:
                self._waits[jid] = [1, self.read(jid).get("state")]
                self._set(jid, state="waiting", note=note)
            else:
                w[0] += 1

    def _wait_over(self, jid, ok):
        """A waiting request has its answer (ok) or gave up (a Stop, an error: the run's own end writes the state then,
        as always). The last of them puts the state back when it got its answer, and when no run has the project (a box's
        preview: nobody else would, and the project would say "waiting" for good)."""
        with self._wait_mu:
            w = self._waits.get(jid)
            if w is None:
                return
            w[0] -= 1
            if w[0] > 0:
                return
            prev = self._waits.pop(jid)[1]
            if (ok or self.current != jid) and prev and self.read(jid).get("state") == "waiting":
                self._set(jid, state=prev, note="")

    def _read_page(self, jid, page, src, doubt=False):
        """vlm reading of one page: one request with a crop per block; fills blocks[].src and the units' src.
        doubt=True: only the blocks whose OCR reading the worker marked doubtful, each with that reading as a hint; the
        model's text replaces it (translate.apply_reread)."""
        lp = self.path(jid, "layout", page + ".json")
        lay = _read(lp) or {}
        # the finder's pieces the translator model copied already (finder_read) are not read again here
        blocks = translate.doubt_blocks(lay) if doubt else [b for b in lay.get("blocks") or [] if b.get("bbox") and
                                                             not (lay.get("finder_read") and b.get("found"))]
        texts = {}
        if blocks:
            path = os.path.join(self.path(jid, "src"), _srcname(self.path(jid, "src"), page))
            msgs, ids = translate.read_messages(src, path, blocks, lay.get("w"), lay.get("h"), hints=doubt,
                                                make=self._pictures(jid))
            if ids:
                def got(d):
                    return len([x for x in (d or {}).get("blocks") or [] if isinstance(x, dict)])
                data = translate.parse_reply(self.chat(jid, msgs, translate.read_room(len(ids)), translate.READ_SCHEMA,
                                                       "page_read"), key="blocks")
                if data is None or got(data) < len(ids):
                    again = translate.parse_reply(self.chat(jid, msgs, 6000, translate.READ_SCHEMA, "page_read"), key="blocks")
                    if again is not None and got(again) >= got(data):
                        data = again
                for x in (data or {}).get("blocks") or []:
                    if isinstance(x, dict):
                        try:
                            if int(x.get("id", -1)) in ids:
                                texts[int(x["id"])] = str(x.get("text") or "")
                        except (TypeError, ValueError):
                            pass
        if doubt:
            n = translate.apply_reread(lay, texts, src)
            self.log(f"[transapp] {jid} page {page}: {len(blocks)} unsure text blocks read again, {n} changed")
        else:
            translate.apply_reading(lay, texts, src)
        _write(lp, lay)

    def _finder_reader(self):
        """[finder] reader: "translator" (default) = the translator model copies the text of the pieces the finder found;
        "finder" = the finder model's own reading stays (the way before 12-07)."""
        v = str((self.cfg.get("finder") or {}).get("reader") or "translator").strip().lower()
        return "finder" if v == "finder" else "translator"

    def _read_found(self, jid, page, src):
        """The translator model copies the text of one page's pieces, with the request of the as-is copying test
        (translate.piece_messages): every unit of the page in one request, the numbered page and a close-up per
        piece made by the decode child; the finder's reading is not shown. A request the model refuses as too long for
        its context is asked again in halves. Only units holding a piece the finder found take the copy
        (translate.apply_piece_reading). A failure leaves the finder's text; a Stop still stops the project."""
        lp = self.path(jid, "layout", page + ".json")
        lay = _read(lp) or {}
        units = translate.piece_units(lay)
        texts = {}
        if units and translate.found_blocks(lay):
            path = os.path.join(self.path(jid, "src"), _srcname(self.path(jid, "src"), page))
            try:
                pics = self._pictures(jid)(path, {"pieces": [translate.piece_box(u) for _, u in units],
                                                  "w": lay.get("w"), "h": lay.get("h")})
            except Stopped:
                raise
            except Exception as e:   # noqa: BLE001 - the finder's reading is a full answer: the project goes on with it
                self.log(f"[transapp] {jid} page {page}: the found pieces' pictures were not made ({type(e).__name__}); "
                         "the finder's reading stays")
                pics = []
            if pics:
                crops = {n: c for (n, _), c in zip(units, pics[1:]) if c is not None}
                queue = [[n for n, _ in units if n in crops]]
                while queue:
                    nums = queue.pop(0)
                    if not nums:
                        continue
                    try:
                        texts.update(self._read_pieces(jid, page, src, pics[0], crops, dict(units), nums))
                    except Stopped:
                        raise
                    except Exception as e:   # noqa: BLE001
                        if len(nums) > 1 and translate.too_long_for_context(e):
                            h = (len(nums) + 1) // 2
                            queue[0:0] = [nums[:h], nums[h:]]
                            continue
                        self.log(f"[transapp] {jid} page {page}: copying {len(nums)} found pieces failed "
                                 f"({type(e).__name__}); the finder's reading stays")
        n = translate.apply_piece_reading(lay, texts, src)
        self.log(f"[transapp] {jid} page {page}: {len(units)} pieces asked, {len(texts)} copied by the translator model, "
                 f"{n} changed")
        _write(lp, lay)

    def _read_pieces(self, jid, page, src, page_jpg, crops, units, nums):
        """One copying request for the pieces `nums` ({n: unit}) + at most one more -> {n: text}. Temperature 0, no response schema.
        An answer without any piece in it, but with an end: the whole request again with the test's retry line. Else only the
        pieces still missing are asked again. After an answer that broke off (the model wrote a drawn sound on without end) these are
        the lines only, the one it broke off in at the end: the sounds keep the finder's text, and without a line there is no second
        request. The answer's room: translate.piece_room (another program's model may think first: PIECE_TOKENS)."""
        def ask(m, ns):
            room = translate.piece_room([units[n] for n in ns]) if getattr(self.llm, "mode", "") == "managed" else translate.PIECE_TOKENS
            return self.chat(jid, m, room, None, "page_pieces", temperature=0)
        msgs = translate.piece_messages(src, page_jpg, crops, nums)
        answer = ask(msgs, nums)
        got, why = translate.parse_pieces(answer, nums)
        if why is None:
            return got
        again = [n for n in nums if n not in got]
        if why == translate.BROKE_OFF:
            again = [n for n in again[1:] + again[:1] if units[n].get("kind") != "sfx"]
        more = {}
        try:
            if again:
                more, _why = translate.parse_pieces(ask(translate.piece_messages(src, page_jpg, crops, again) if got or why == translate.BROKE_OFF
                                                        else translate.piece_retry(msgs, answer, why, nums), again), again)
        except Stopped:
            raise
        except Exception as e:   # noqa: BLE001 - the first answer's pieces still count
            why += f"; the second request failed ({type(e).__name__})"
        self.log(f"[transapp] {jid} page {page}: {len(got)} of {len(nums)} found pieces copied at first ({why}), "
                 f"{len(again)} asked again, {len(more)} came")
        return {**more, **got}

    def _translate(self, jid, pages, on_page=None):
        job = self.read(jid)
        opts = job["options"]
        layer = job.get("names")   # 📛 the names a person set or took off (transapp/names.py); None in an older project
        glossary = names_mod.merge_model(job.get("glossary"), None, layer)
        prev = ""
        allp = self.visible_pages(jid, job)   # (a hidden page — a credit, an ad — is no context for the story)
        earlier = []   # (source, line) of the pages before: a names entry they mostly render otherwise is not stored
        # the page before the first one to translate gives context
        i0 = allp.index(pages[0]) if pages and pages[0] in allp else 0
        if i0 > 0:
            prev = self._page_text(jid, allp[i0 - 1])
        for q in allp[:i0]:
            lay_q = _read(self.path(jid, "layout", q + ".json")) or {}
            tr_q = (_read(self.path(jid, "trans", q + ".json")) or {}).get("units") or {}
            earlier += [(u["src"], translate.tr_of(tr_q.get(str(u["id"])))) for u in lay_q.get("units", []) if u.get("src")]
        for n, p in enumerate(pages, 1):
            self._check(jid)
            self._set(jid, state="translating", progress={"step": n, "of": len(pages)}, note="")
            lay = _read(self.path(jid, "layout", p + ".json")) or {}
            units = [u for u in lay.get("units", []) if u.get("src")]   # all pieces (a kept one can be switched on later)
            typed = self._typed_only(jid, p, lay, opts)   # (first of all: the page's room is theirs, before the new lines)
            result = {"units": typed, "names": {}}
            if units:
                result = self._translate_page(jid, p, units, glossary, prev, opts, earlier=earlier, layer=layer)
                result["units"] = {**typed, **result["units"], **typed}   # (typed: first in the room, and never replaced)
                checks.fit_page(result["units"].values())
                # a piece the reader keeps as drawn on purpose (keep_why: a logo, a text read only in part, a copy of a
                # touching piece) stays kept although the translation may letter an unsure sound effect; unless a person
                # chose for it (translate.collect has their choice)
                for u in units:
                    e = result["units"].get(str(u["id"]))
                    if u.get("keep_why") and translate.chosen(u) is None and isinstance(e, dict):
                        e["keep"] = True
                mark_readings(units, result, opts)
            _write(self.path(jid, "trans", p + ".json"), result)
            prev = "\n".join(f"{u['src']} -> {translate.tr_of(result['units'].get(str(u['id'])))}" for u in units)
            earlier += [(u["src"], translate.tr_of(result["units"].get(str(u["id"])))) for u in units]
            # the glossary as job.json has it now (not this run's own copy: a person may have set a name or taken one
            # off while the page was translated) + this page's names from the model, which never change a person's
            # entry: so a name set during the run holds from the next page on
            with self.edit_lock:
                j = self.read(jid)
                layer = j.get("names")
                glossary = names_mod.merge_model(j.get("glossary"), result.get("names"), layer)
                j["glossary"] = glossary
                self._write(jid, j)
            if on_page:
                on_page(p)

    def _typed_only(self, jid, page, lay, opts):
        """The lines of a page that have a translation a person typed and no original text to translate (translate.asked: a text
        box added with its translation alone, a line the reader read nothing in, or a stray letter): a new translation of the page
        has nothing to translate there, so what was typed stays. -> {line id: its entry, from the page's text in force}."""
        ids = {str(u.get("id")) for u in lay.get("units") or [] if not translate.asked(u, opts.get("src"))}
        if not ids:
            return {}
        was = ((self.hist(jid).text_in_force(page) or {}).get("trans") or {}).get("units") or {}
        return {k: v for k, v in was.items() if k in ids and isinstance(v, dict) and translate.tr_of(v)}

    def _translate_lines(self, jid, page):
        """Translate again only the lines of one page marked "redo" (their source text may be corrected by hand); the other
        lines of the page, with their translation, go along as context. Keeps each line's keep / scale / font / dir; clears
        "redo"."""
        job = self.read(jid)
        opts = job["options"]
        glossary = dict(job.get("glossary") or {})
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        tp = self.path(jid, "trans", page + ".json")
        tr = _read(tp) or {"units": {}, "names": {}}
        tr.setdefault("units", {})
        marked = {k for k, v in tr["units"].items() if (v or {}).get("redo")}
        units = [u for u in lay.get("units", []) if str(u["id"]) in marked and u.get("src")]
        # The person's keep, not the layout piece's default: the unit handed to the page translator carries the keep the
        # trans file stores, so a line the person kept as drawn stays unlettered through its redo and a line they unticked
        # is lettered and checked. `mark_dropped` reads the same stored value.
        for u in units:
            e = tr["units"].get(str(u["id"])) or {}
            if "keep" in e:
                u["keep"] = bool(e["keep"])
        others = [u for u in lay.get("units", []) if str(u["id"]) not in marked and u.get("src")]
        ctx = "\n".join(f"{u['src']} -> {translate.strip_tag(translate.tr_of(tr['units'].get(str(u['id']))))}" for u in others)
        # ☑ a marked line redone "with this app" carries the person's comment (the edit's `hint`): it goes to the
        # translator beside the piece, with the translation so far (translate.WISH_HEAD), and never into the layout file
        for u in units:
            e = tr["units"].get(str(u["id"])) or {}
            if e.get("hint"):
                u["wish"] = {"now": translate.strip_tag(translate.tr_of(e)), "note": str(e["hint"])}
        answers = {k: "no_source" for k in marked}   # ☑ what became of each marked line (marks.app_result)
        if units:
            res = self._translate_page(jid, page, units, glossary, "", opts, same_page=ctx, layer=job.get("names"))
            for u in units:
                k = str(u["id"])
                new = translate.tr_of(res["units"].get(k))
                e = tr["units"].setdefault(k, {"src": u["src"], "tr": ""})
                e["src"] = u["src"]
                answers[k] = "same"
                if len(new) > min(checks.LINE_MOST, checks.PAGE_LETTERS - checks.page_letters(tr["units"].values(), "tr", e)):
                    new = ""   # (more than the page may hold: no answer)
                if not new:
                    # an empty answer keeps the old line (editable in the lines list) - and its marks: nothing new was
                    # said, so nothing about the old answer's faults has changed
                    continue
                if translate.strip_tag(new) != translate.strip_tag(translate.tr_of(e)):
                    answers[k] = "changed"
                    letter_write.new_text(e)
                e["tr"] = new
                e.pop("ko", None)
                # a line redone (by hand or by the model) carries a fresh answer: no stale fault mark from the last one,
                # except the ones this answer earns (a line still short of a sentence, a line that may be another piece's)
                # and the one about its source, which is as it was (a corrected source took it off: _edit)
                read = [f for f in (e.pop("faults", None) or []) if f == "reading"]
                fresh = [f for f in ((res["units"].get(k) or {}).get("faults") or []) if f in ("dropped", "shift", "foreign_script")] + read
                if fresh:
                    e["faults"] = fresh
        for k in marked:
            tr["units"].get(k, {}).pop("redo", None)
            tr["units"].get(k, {}).pop("hint", None)
        self.marks.app_result(jid, page, answers, after=tr["units"])   # (only the marks this app took are settled)
        _write(tp, tr)

    def _retry_page(self, jid, page, ask, res, src, dst, opts, names, prev, pic, locked, earlier, what, hon="drop"):
        """Ask a whole page again after a fault of the page (a line shifted onto its neighbour's piece, a clock that lost
        its digits) and take the answer only when it is a page no worse than the one in hand:

          - the page fault is gone (`checks.shift_faults` / `checks.clock_faults` on the new answer finds none), or at
            least there are fewer of them than in the first answer;
          - no line was lost: as many non-empty lines as before;
          - the page's total of hard faults does not grow.

        Returns True when the answer was taken. A page that fails the test keeps its first answer and its mark, so the
        person sees it and can fix it by hand; at most one extra request is spent either way. `what` is the log's name for
        the fault ("a shifted line", "a lost clock")."""
        def page_defects(lines):
            pairs = [(u["src"], t) for u, t in zip(ask, lines)]
            return checks.shift_faults(pairs) + checks.clock_faults(pairs, src)
        plan = self._fit(jid, page, ask, src, dst, opts, names, prev, "", pic, locked, retry=True)
        if not plan["fits"]:   # an optional re-ask: the first answer and its mark stay (nothing lost)
            self.log(f"[transapp] page {page}: {what}, not asked again: about {plan['tokens']} tokens, {_room(plan)}")
            return False
        msgs = translate.page_messages(ask, src, dst, opts, plan["glossary"], plan["prev"], "", pic, log=self.log,
                                       retry=True, keep=locked, make=self._pictures(jid))
        back = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(ask), translate.schema_for(len(ask)),
                                               "comic_page", temperature=0.6))
        rep, miss = translate.id_faults(back, ask)
        if translate.doubtful(back, ask, lost=rep + miss)[0]:
            self.log(f"[transapp] page {page}: {what}, the page asked again, its lines not on their own pieces")
            return False
        whole = translate.collect(back, ask, opts, earlier)
        whole, _held = _hold_verbatim(whole or {}, ask)
        was = [translate.tr_of(res["units"][str(u["id"])]) for u in ask]
        now = [translate.tr_of((whole or {}).get("units", {}).get(str(u["id"]))) for u in ask]
        def faults_of(lines):
            # "dropped" is not counted here: a page re-ask is for the page's own shift / clock, and a line still short of a
            # sentence is the line retry's business (a re-ask that put a shifted line right must not be turned down over
            # one more such line).
            return sum(len([f for f in checks.hard(checks.line_faults(u["src"], t, src, dst, hon, glossary=names,
                                                                      locked=locked,
                                                                      bubble=translate.piece_kind(u) == "bubble",
                                                                      sfx=u.get("kind") == "sfx"))
                            if f != "dropped"])
                       for u, t in zip(ask, lines))
        # taken when the page fault is gone (or at least fewer of them), no line was lost, and the page's hard faults did
        # not grow. Fewer page faults counts: a page that lost one clock of two may keep the other, which is still better
        # than the answer in hand.
        ok = (any(now) and sum(1 for t in now if t) >= sum(1 for t in was if t)
              and len(page_defects(now)) <= len(page_defects(was)) and faults_of(now) <= faults_of(was)
              and (not page_defects(now) or len(page_defects(now)) < len(page_defects(was))))
        if ok:
            res["units"].update(whole["units"])
            res["names"].update({a: b for a, b in (whole.get("names") or {}).items() if a not in res["names"]})
            self.log(f"[transapp] page {page}: {what}, the page asked again and put right")
        else:
            self.log(f"[transapp] page {page}: {what}, the page asked again, not better")
        return ok

    def _ask_sentences(self, jid, page, short, src, dst, opts, glossary, prev, ctx, pic, locked, earlier):
        """Lines that still hold letters their language does not use after the line retry, asked a last time sentence by
        sentence (translate.by_sentence): a word the model leaves standing in a long line it translates in a short one. A
        piece of one sentence would be the same question again: not asked. -> ({id: whole line}, {source: reading})."""
        cut = list(translate.by_sentence(short, {u["id"] for u in short}, src)[1].values())
        short = [u for u in short if cut.count(u["id"]) > 1]
        if not short:
            return {}, {}
        pieces, whose = translate.by_sentence(short, {u["id"] for u in short}, src)
        got, said = {}, {}
        for part, plan in self._fit_parts(jid, page, pieces, src, dst, opts, glossary, prev, ctx, pic, locked):
            msgs = translate.page_messages(part, src, dst, opts, plan["glossary"], plan["prev"], plan["same_page"], pic,
                                           log=self.log, retry=True, keep=locked, make=self._pictures(jid))
            back = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(part),
                                                   translate.schema_for(len(part)), "comic_page", temperature=0.6))
            translate.realign(back, part)
            translate.own_only(back, part, None)
            one, _held = _hold_verbatim(translate.collect(back, part, opts, earlier) or {}, part)
            got.update(one.get("units") or {})
            said.update({a: b for a, b in (one.get("names") or {}).items() if a not in said})
        return translate.joined(got, whose, dst, pieces), said

    def _ask_apart(self, jid, page, ask, doubt, cuts, lines, src, dst, opts, glossary, prev, same_page, pic, locked):
        """The pieces of a page whose line is not surely their own (translate.doubtful: `doubt`, `cuts`), asked again in
        smaller requests, where the model has fewer numbers to mix up: a half of the page that holds more than two of them
        as one request, then every piece still in doubt alone (one the model cut in two: as its parts, put together
        again). The page's other lines go along as context. lines = {id: the line in hand}.

        -> (answers, names, unsure): answers = {id: line} for the pieces whose own line came back; the ids that got none,
        or one whose copied letters say nothing, are in unsure (the caller marks them for the person to check). A page
        whose lines are on their pieces never comes here."""
        doubt, cuts = set(doubt), {k: set(v) for k, v in (cuts or {}).items()}
        n0, got, names, asked = len(doubt), {}, [], 0
        texts = {u["id"]: u["src"] for u in ask}

        def request(pieces, retry):
            nonlocal asked
            here = {u["id"] for u in pieces}
            ctx = "\n".join(f"{u['src']} -> {translate.strip_tag(str(lines[u['id']]['text']))}" for u in ask
                            if u["id"] not in doubt and u["id"] not in here and (lines.get(u["id"]) or {}).get("text"))
            if same_page:
                ctx = same_page + ("\n" + ctx if ctx else "")
            plan = self._fit(jid, page, pieces, src, dst, opts, glossary, prev, ctx, pic, locked, retry=retry)
            if not plan["fits"]:
                self.log(f"[transapp] page {page}: {len(pieces)} piece(s) not asked again: about {plan['tokens']} tokens, "
                         f"{_room(plan)}")
                return None
            asked += 1
            msgs = translate.page_messages(pieces, src, dst, opts, plan["glossary"], plan["prev"], plan["same_page"], pic,
                                           log=self.log, retry=retry, keep=locked, make=self._pictures(jid))
            back = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(pieces),
                                                   translate.schema_for(len(pieces)), "comic_page"))
            names.extend(x for x in (back or {}).get("names") or [] if isinstance(x, dict))
            return back

        def line_of(back, i):
            return next((x for x in (back or {}).get("lines") or [] if isinstance(x, dict) and str(x.get("id")) == str(i)
                         and str(x.get("text") or "").strip()), None)

        for part in translate.halves(ask, ask):
            if len(part) < len(ask) and len([u for u in part if u["id"] in doubt]) > 2:
                back = request(part, False)
                rep, miss = translate.id_faults(back, part)
                left, more = translate.doubtful(back, part, ask, rep + miss)
                for i, at in more.items():
                    cuts.setdefault(i, set()).update(at)
                for u in part:
                    x = line_of(back, u["id"])
                    if x and u["id"] in doubt and u["id"] not in left:
                        got[u["id"]] = lines[u["id"]] = x
                        doubt.discard(u["id"])

        def by_parts(u):
            """The piece asked as its parts in one request -> its whole line, or None."""
            parts = translate.cut_up(u, cuts.get(u["id"]))
            if not parts:
                return None
            back = request(parts, True)
            # (judged against the whole page: its other pieces under numbers no part has)
            far = parts + [{"id": 10 ** 6 + n, "src": x["src"]} for n, x in enumerate(ask) if x["id"] != u["id"]]
            each = [translate.own_line(back, far, p["id"]) for p in parts]
            if not all(each) or translate.id_faults(back, parts)[0]:
                return None
            return {"id": u["id"], "text": translate.put_together([str(x["text"]) for x in each], dst),
                    "start": each[0].get("start") or ""}

        unsure = set()
        for u in [u for u in ask if u["id"] in doubt]:
            i, x, sure = u["id"], by_parts(u), True
            if x is None:
                back = request([u], True)
                translate.own_only(back, [u], ask)
                x = line_of(back, i)
                start = str((x or {}).get("start") or "").strip()
                late = translate.begun_late(start, u["src"])
                sure = x is not None and (not start or (translate.whose(start, i, texts) == i and not late))
                if late and i not in cuts:   # (its second half only, also when asked alone: its parts, then)
                    cuts[i] = {late}
                    whole = by_parts(u)
                    x, sure = (whole, True) if whole else (x, False)
            if x is not None:
                got[i] = lines[i] = x
                doubt.discard(i)
            if not sure:
                unsure.add(i)
        self.log(f"[transapp] page {page}: {n0} line(s) not surely on their own piece, asked again in {asked} smaller "
                 f"request(s); {len(unsure)} to check")
        return got, names, unsure

    # ------------------------------------------------------------ the page context guard
    def _fit(self, jid, page, ask, src, dst, opts, glossary, prev, same_page, pic, locked, retry=False):
        """Will this request fit the model's context? -> translate.fit_context's plan (+ "n_ctx"): the glossary / page
        before / other lines to send with it, or "fits": False when even without the optional context it would come within
        llm.ctx_margin of the context (the caller asks the pieces in parts, or leaves an optional re-ask out). The context is
        read from the server (llama-server /props), else llm.ctx; tokens are counted by the server's tokenizer, else
        bounded from above (translate.rough_tokens). An endpoint whose context is not known is not guarded."""
        llm = self.llm
        def plan_now():
            # (a model object without the guard's calls — a stand-in — is not guarded)
            n_ctx = llm.context_size() if hasattr(llm, "context_size") else None
            if not n_ctx:
                return {"fits": True, "glossary": glossary, "prev": prev, "same_page": same_page, "trimmed": [],
                        "tokens": None, "limit": None, "n_ctx": None}
            p = translate.fit_context(ask, src, dst, opts, glossary, prev, same_page, n_ctx, picture=bool(pic),
                                      retry=retry, keep=locked, count=llm.count_tokens,
                                      picture_tokens=llm.picture_tokens, margin=llm.ctx_margin)
            p["n_ctx"] = n_ctx
            return p
        plan = plan_now()
        if ((not plan["fits"] or plan["trimmed"]) and getattr(llm, "mode", "") == "managed"
                and not llm.running()):
            # counted by the bound (the model was not loaded): load it and count again with its own tokenizer, before a
            # page is cut for a bound's sake (the model loads for this page's request anyway)
            self._model_up(jid)
            plan = plan_now()
        if plan["fits"] and plan["trimmed"]:
            what = {"same_page": "the page's other lines", "prev": "the page before",
                    "glossary": "the glossary entries not on the page"}
            self.log(f"[transapp] page {page}: about {plan['tokens']} tokens with all its context, {_room(plan)}: "
                     f"sent without {', '.join(what[t] for t in plan['trimmed'])}")
        return plan

    def _fit_parts(self, jid, page, items, src, dst, opts, glossary, prev, same_page, pic, locked, depth=0):
        """The line retry's requests under the guard: -> [(lines, plan)], the lines in as few parts as fit (one; else
        halves, else quarters, reading order), each with the context it can carry. A quarter that still does not fit is
        left out (logged): a retry is optional, its lines keep their first answer."""
        plan = self._fit(jid, page, items, src, dst, opts, glossary, prev, same_page, pic, locked, retry=True)
        if plan["fits"]:
            return [(items, plan)]
        first, second = translate.halves(items, items)
        if depth >= 2 or not second:
            self.log(f"[transapp] page {page}: {len(items)} line(s) not asked again: about {plan['tokens']} tokens, "
                     f"{_room(plan)}")
            return []
        return (self._fit_parts(jid, page, first, src, dst, opts, glossary, prev, same_page, pic, locked, depth + 1)
                + self._fit_parts(jid, page, second, src, dst, opts, glossary, prev, same_page, pic, locked, depth + 1))

    def _split_page(self, jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, depth, redo, plan):
        """A page too long for one request even without its optional context: its units in two parts in reading order
        (translate.halves), each translated as a page of its own with the same picture (each with its own re-asks and line
        retries), merged back in order, ids kept. The second part gets the first part's lines as the page's other lines
        (context only). At most quarters: a quarter still too long fails the page with a plain message, never a silent
        loss of its lines."""
        first, second = translate.halves(units, ask)
        if depth >= 2 or not second:
            raise RuntimeError(PAGE_TOO_LONG.format(page=page, tokens=plan["tokens"], limit=plan["limit"], n_ctx=plan["n_ctx"]))
        self.log(f"[transapp] page {page}: about {plan['tokens']} tokens even without its optional context, "
                 f"{_room(plan)}: asked in two parts ({len(ask)} pieces)")
        a = self._translate_page(jid, page, first, glossary, prev, opts, same_page, earlier, layer, _depth=depth + 1,
                                 redo=redo)
        ctx = same_page if redo else "\n".join(
            f"{u['src']} -> {translate.strip_tag(translate.tr_of(a['units'].get(str(u['id']))))}" for u in first
            if u.get("src"))
        b = self._translate_page(jid, page, second, glossary, prev, opts, ctx, earlier, layer, _depth=depth + 1, redo=redo)
        res = {"units": {}, "names": dict(a.get("names") or {})}
        for u in units:
            k = str(u["id"])
            got = a["units"].get(k) if k in a["units"] else b["units"].get(k)
            if got is not None:
                res["units"][k] = got
        res["names"].update({x: y for x, y in (b.get("names") or {}).items() if x not in res["names"]})
        return res

    def _translate_page(self, jid, page, units, glossary, prev, opts, same_page="", earlier=None, layer=None, _depth=0,
                        redo=None):
        """layer = job.json's `names` (None in an older project): the names a person set go first in the glossary sent
        and are not held to the model's sanity rule; the model's own names never replace them in the checks here.
        redo: the lines redone by hand (their page's other lines in same_page are answers, not this request's own) —
        by default a same_page given; kept apart from same_page, which the context guard may leave out (_fit), and set
        for each part of a page asked in parts (_split_page, _depth)."""
        if redo is None:
            redo = bool(same_page)
        src, dst = pair(opts)
        locked = names_mod.set_keys(layer)
        pic = None
        if opts.get("picture", True) and self.llm.vision:
            pic = os.path.join(self.path(jid, "src"), _srcname(self.path(jid, "src"), page))
        if translate.BREAKS:
            units = translate.held(translate.with_breaks(
                units, (_read(self.path(jid, "layout", page + ".json")) or {}).get("blocks"), src))
        # stray letters read from the drawing ("ic") are not sent: the model would put the next line into their id
        # (nor a piece without text: the second reading found a bit of drawing there)
        ask = [u for u in units if translate.asked(u, opts.get("src"))]
        if not ask:
            return translate.collect({"lines": [], "names": []}, units, opts)
        plan = self._fit(jid, page, ask, src, dst, opts, glossary, prev, same_page, pic, locked)
        if not plan["fits"]:
            return self._split_page(jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, _depth, redo,
                                    plan)
        msgs = translate.page_messages(ask, src, dst, opts, plan["glossary"], plan["prev"], plan["same_page"], pic,
                                       log=self.log, keep=locked, make=self._pictures(jid))
        # a cut or broken reply is asked again once with the most room, and whatever lines can be read are kept (a missing
        # line stays empty, editable in the lines list)
        schema = translate.schema_for(len(ask))   # exactly one line per piece
        data = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(ask), schema, "comic_page"))
        if data is None or len(data.get("lines") or []) < len(ask):
            again = translate.parse_reply(self.chat(jid, msgs, 6000, schema, "comic_page"))
            if again is not None and len(again.get("lines") or []) >= len((data or {}).get("lines") or []):
                data = again
        # two lines under one id and a piece with none: the model split one piece's translation in two and gave the last
        # piece no line. The count is right (the schema holds only the count, not distinct ids), so the count re-ask cannot
        # see it, and `collect` would keep just the later half of the split piece, silently. Asked once more like the count
        # re-ask; the try with fewer id faults is kept, and whatever remains is repaired by collect (repair_ids).
        rep, miss = translate.id_faults(data, ask)
        # a reply short of lines is the count re-ask's case above (it has just run): asking a second time for it would be
        # two extra requests for one fault. Only a reply with the right COUNT can reach the id repair as a new fault.
        short = len((data or {}).get("lines") or []) < len(ask)
        twice = (rep or miss) and not redo and not short
        if twice:
            again = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(ask), schema, "comic_page"))
            if again is not None and len(again.get("lines") or []) >= len(ask):
                arep, amiss = translate.id_faults(again, ask)
                if len(arep) + len(amiss) < len(rep) + len(miss):
                    data, rep, miss = again, arep, amiss
            self.log(f"[transapp] page {page}: repeated id(s) {rep} / missing {miss}, asked again; "
                     f"{len(rep) + len(miss)} id fault(s) left")
        if rep or miss:
            fixed = translate.repair_ids(data, ask, opts)
            if fixed:
                self.log(f"[transapp] page {page}: {fixed} line(s) joined back onto their own piece")
        # a line whose copied start opens another piece's text, or comes from the middle of one: the model gave that id a
        # neighbour's line. Asked once more; the reply with fewer misplaced lines is kept, and lines that only traded places
        # are put back on their own pieces. A page asked again a moment ago for its ids is not asked the same a third time.
        wrong = translate.astray(data, ask)
        if wrong:
            once_more = not twice or wrong == translate.spilled((data or {}).get("lines"), ask)
            if once_more:
                again = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(ask), schema, "comic_page"))
                if (again is not None and len(again.get("lines") or []) >= len(ask)
                        and len(translate.astray(again, ask)) < len(wrong)):
                    data = again
                    rep, miss = translate.id_faults(data, ask)
            moved = translate.realign(data, ask)
            self.log(f"[transapp] page {page}: {len(wrong)} line(s) on the wrong piece{', asked again' if once_more else ''}; "
                     f"{len(translate.astray(data, ask))} left, {moved} put back")
        # What is left then is never set as it stands: a line with another piece's words, a piece whose number came twice or
        # not at all. Those pieces are asked again in smaller requests (_ask_apart); one that stays unsure is marked. (A reply
        # short of lines lost them at its end: the line retry below asks for them.)
        unsure = set()
        doubt, cuts = translate.doubtful(data, ask, lost=() if short else rep + miss)
        if doubt:
            own = {u["id"]: x for u in ask for x in [translate.own_line(data, ask, u["id"])] if x}
            got, more, unsure = self._ask_apart(jid, page, ask, doubt, cuts, dict(own), src, dst, opts, plan["glossary"],
                                                plan["prev"], plan["same_page"], pic, locked)
            # (no own answer even alone: the line in hand when its letters are the piece's own, else none)
            keep = [x for x in data["lines"] if isinstance(x, dict) and str(x.get("id")).isdigit() and int(x["id"]) not in doubt]
            data = {**data, "lines": keep + [got.get(i) or own[i] for i in sorted(doubt) if i in got or i in own],
                    "names": more + (data.get("names") or []),
                    "_repaired": [i for i in data.get("_repaired") or [] if i in own and i not in got]}
            unsure -= set(data["_repaired"])   # (its two halves put together: marked "joined" below)
        res = translate.collect(data, units, opts, earlier)
        # a line the id repair joined back onto its piece: the piece reads whole now, but the reply was ill-formed, so the
        # mark says so on the line (a person can look) — a piece the repair could not fill stays "" and the line retry below
        # refills it, as before
        for _i in (data or {}).get("_repaired") or []:
            _e = res["units"].get(str(_i))
            if isinstance(_e, dict):
                _e["faults"] = [f for f in (_e.get("faults") or []) if f != "joined"] + ["joined"]
        # an address, an @handle, a #tag: the model's copy of it is put back to the source's before anything reads the
        # line, so the checks judge (and the file stores) the line as it will be lettered
        res, _held = _hold_verbatim(res, units)
        if _held:
            self.log(f"[transapp] page {page}: {_held} line(s) had an address or a tag changed, the source's put back")
        # lines that failed the plain checks (empty, the source came back, the wrong language, a label) or left out a
        # glossary name the piece prints: asked once more, alone, with the page's good lines as context and a little more
        # freedom; a better answer replaces the line
        hon = opts.get("honorifics") or "drop"
        names = names_mod.merge_model(glossary, res["names"], layer)

        def hard(u, e):
            return checks.hard(checks.line_faults(u["src"], translate.tr_of(e), src, dst, hon, glossary=names,
                                                  locked=locked, bubble=translate.piece_kind(u) == "bubble",
                                                  sfx=u.get("kind") == "sfx"))
        def mark_shift():
            """The page's lines that hold a neighbour's translation (a model that split one numbered piece hands every
            later piece the next line; the count is unchanged, so nothing else notices). A page-wide fault, so the marked
            units are asked again even when kept as drawn; the mark is the line's "faults" in the trans file, which the
            lines list shows. -> the set of their ids."""
            here = {ask[i]["id"] for i in checks.shift_faults(
                [(u["src"], translate.tr_of(res["units"][str(u["id"])])) for i, u in enumerate(ask)])} if not redo else set()
            for u in ask:
                e = res["units"][str(u["id"])]
                marks = [f for f in (e.get("faults") or []) if f not in ("shift", "empty")]
                if u["id"] in here or u["id"] in unsure:   # (in doubt, and no line of its own to be had: nothing is set)
                    e["faults"] = marks + ["shift" if translate.tr_of(e) else "empty"]
                elif marks:
                    e["faults"] = marks
                else:
                    e.pop("faults", None)
            return here
        # a page of the lines redone by hand is no page to read a shift from: its neighbours are context, not answers (only
        # a line still in doubt is marked there)
        shifted = mark_shift()
        # a clock whose own line lost its digits is a fault of the page in the same way (the model wrote the time as words)
        def mark_clock():
            here = set()
            pairs = [(u["src"], translate.tr_of(res["units"][str(u["id"])])) for u in ask]
            for i in checks.clock_faults(pairs, src):
                here.add(ask[i]["id"])
            for u in ask:
                e = res["units"][str(u["id"])]
                marks = [f for f in (e.get("faults") or []) if f != "clock"]
                if u["id"] in here:
                    e["faults"] = marks + ["clock"]
                elif marks:
                    e["faults"] = marks
                else:
                    e.pop("faults", None)
            return here
        clocked = mark_clock() if not redo else set()

        def mark_dropped():
            """The line the drop check still calls short when the page is as it will be stored (the page re-ask and the
            line retry have run): its trans entry gets "faults": ["dropped"], so the lines list and the lettered page's
            report can show it and a person can fix it by hand. A line whose page is shifted carries the shift mark and
            no drop mark (the short line there is another piece's). Cleared from every other line."""
            here = set()
            if not shifted:   # a page whose lines moved: the shift mark is the fault, and the short piece is its sign
                for u in ask:   # (also a line redone by hand, same_page: its source and its line are its own, no context)
                    e = res["units"][str(u["id"])]
                    # only a line that is LETTERED can lose a sentence: one kept as drawn (its own letters) is never
                    # printed, so a short "translation" of it is nothing a person needs to fix
                    if e.get("keep", translate.keep_default(u, opts)):
                        continue
                    t_text = translate.tr_of(e)
                    # the piece's kind, as the retry reads it: a narration box inside a found balloon is a caption
                    if checks.dropped(u["src"], t_text, src, dst, bubble=translate.piece_kind(u) == "bubble",
                                      sfx=u.get("kind") == "sfx"):
                        here.add(u["id"])
            for u in ask:
                e = res["units"][str(u["id"])]
                # a line kept as drawn is never lettered: this check says nothing about it, so its marks are left as they
                # are (neither a drop mark added nor an older one cleared here)
                if e.get("keep", translate.keep_default(u, opts)):
                    continue
                marks = [f for f in (e.get("faults") or []) if f != "dropped"]
                if u["id"] in here:
                    e["faults"] = marks + ["dropped"]
                elif marks:
                    e["faults"] = marks
                else:
                    e.pop("faults", None)
            return here

        def mark_script():
            """A lettered line that still holds letters its language does not use after the line retry (the source's own, or
            another script's): "foreign_script", for a person to look at. Cleared from every other lettered line."""
            for u in ask:
                e = res["units"][str(u["id"])]
                if e.get("keep", translate.keep_default(u, opts)):
                    continue
                marks = [f for f in (e.get("faults") or []) if f != "foreign_script"]
                if {"source_script", "foreign_script"} & set(hard(u, e)):
                    marks.append("foreign_script")
                if marks:
                    e["faults"] = marks
                else:
                    e.pop("faults", None)
        # a line that holds a neighbour's translation is read as "a sentence lost" by the drop check too: the fault of the
        # page is the shift, and asking that line again for its own missing sentence would answer the wrong piece
        if (shifted or clocked) and not redo:
            why = "a shifted line" if shifted else "a lost clock"
            if self._retry_page(jid, page, ask, res, src, dst, opts, names, prev, pic, locked, earlier, why, hon):
                unsure = set()   # (every line of the new answer is on its own piece)
                shifted, clocked = mark_shift(), mark_clock()
            if shifted:
                # still a number on the neighbour's line: the pieces in question alone, as above. An answer is taken when it
                # is no worse a line; one that still lacks its number keeps the mark.
                order = [u["id"] for u in ask]
                doubt = shifted | {order[n] for i in shifted for n in (order.index(i) - 1, order.index(i) + 1)
                                   if 0 <= n < len(order)}
                now = {u["id"]: {"id": u["id"], "text": translate.tr_of(res["units"][str(u["id"])])} for u in ask}
                got, more, _open = self._ask_apart(jid, page, ask, doubt, {}, now, src, dst, opts, names, prev, same_page,
                                                   pic, locked)
                new = translate.collect({"lines": [x for i, x in got.items() if i not in _open], "names": more},
                                        [u for u in ask if u["id"] in got and u["id"] not in _open], opts, earlier)
                new, _held = _hold_verbatim(new, ask)
                for u in ask:
                    e, x = res["units"][str(u["id"])], new["units"].get(str(u["id"]))
                    if x and translate.tr_of(x) and len(hard(u, x)) <= len(hard(u, e)):
                        e["tr"] = translate.tr_of(x)
                shifted, clocked = mark_shift(), mark_clock()
        # A kept line starts as "keep original" (an unsure piece, a sound effect while the option is off) and is not asked
        # again for the faults the other lines are (a kept line has nothing to re-translate, and a page of them would cost
        # a request each). The one fault a kept line must not keep is a line the model wrote in the source's script — a
        # Hangul syllable left in a Chinese line, kana in a German one — which the reader sees as a wrong line, not as
        # "kept as drawn". The keep flag stays either way, so a line that comes back clean is still kept.
        def kept_script(u, e):
            return (res["units"][str(u["id"])]["keep"]
                    and "source_script" in checks.line_faults(u["src"], translate.tr_of(e), src, dst, hon,
                                                              bubble=translate.piece_kind(u) == "bubble"))
        # A page whose lines moved holds another piece's line on a piece, so that piece reads as short: "dropped" there is
        # the shift's own sign, not a lost sentence, and the whole-page re-ask above is the repair. Only a page with no
        # shift asks a line for its missing sentence (and a page re-ask that leaves a shift mark starts no line retry for
        # the same disorder).
        # "seam": it looks a sentence short where two blocks meet without a mark (translate.seam_lost). Only a reason to ask
        # once more, with the line breaks shown: no mark on the line, for a whole line can look like that too.
        def lost(u, e):
            seam = not shifted and translate.seam_lost(u, translate.tr_of(e), src, dst)
            return [f for f in hard(u, e) if f != "dropped" or not shifted] + ["seam"] * seam
        # shifted ids are NOT put in bad: the whole-page re-ask above is their repair, and a second one-line retry would be
        # a second extra request on the same page for the same fault. If the page re-ask failed, the first answer and the
        # mark stay, to be seen and fixed by hand.
        bad = [u for u in ask if kept_script(u, res["units"][str(u["id"])])
               or (not res["units"][str(u["id"])]["keep"] and lost(u, res["units"][str(u["id"])]))]
        seams = {u["id"] for u in bad if "seam" in lost(u, res["units"][str(u["id"])])}
        if redo:   # (lines asked again by hand: once is enough, but for a sentence that can be lost the same way again)
            bad = [u for u in bad if u["id"] in seams]
        # a short last sentence left out: the line's length says nothing there, its closing mark does (checks.end_lost). Like a
        # seam only a reason to ask once more, sentence by sentence, and no mark on the line; not for a line with a reader's
        # comment ("shorter, please"). The sentence can stand at the head of the next line instead: that line is asked with it.
        line = {u["id"]: translate.tr_of(res["units"][str(u["id"])]) for u in ask}
        good = {u["id"] for u in ask if u not in bad and not res["units"][str(u["id"])]["keep"] and u.get("kind") != "sfx"}
        ends = {u["id"] for u in ask if u["id"] in good and not shifted and not u.get("wish")
                and not lost(u, res["units"][str(u["id"])]) and checks.end_lost(u["src"], line[u["id"]], src, dst)}
        took = {b["id"]: a for a, b in zip(ask, ask[1:]) if a["id"] in ends and b["id"] in good - ends
                and checks.took_end(a["src"], b["src"], line[b["id"]], src, dst)}
        bad = [u for u in ask if u in bad or u["id"] in ends or u["id"] in took]
        parts = []
        if bad:
            ctx = "\n".join(f"{u['src']} -> {translate.tr_of(res['units'][str(u['id'])])}" for u in units if u not in bad)
            if same_page:   # the second part of a page asked in parts: the first part's lines are the page's lines too
                ctx = same_page + ("\n" + ctx if ctx else "")
            # the line retry goes through the guard too (its extra rules can make it longer than the page's own request):
            # its optional context is left out first, then its lines are asked in parts like a page (at most quarters);
            # a part that still does not fit is not asked (its lines keep their first answer and marks, logged)
            # a line that lost a sentence is asked sentence by sentence in that same request (translate.by_sentence)
            pieces, whose = translate.by_sentence(
                [{**u, "shown": u["seams"]} if u["id"] in seams else u for u in bad],
                ends | {u["id"] for u in bad if "dropped" in lost(u, res["units"][str(u["id"])])}, src,
                {u["id"] for u in bad if u.get("kind") != "sfx"
                 and checks.broke_off(u["src"], translate.tr_of(res["units"][str(u["id"])]), src, dst)})
            parts = self._fit_parts(jid, page, pieces, src, dst, opts, glossary, prev, ctx, pic, locked)
        if parts:
            more, proven = {"units": {}, "names": {}}, set()
            for part, rplan in parts:
                msgs = translate.page_messages(part, src, dst, opts, rplan["glossary"], rplan["prev"], rplan["same_page"],
                                               pic, log=self.log, retry=True, keep=locked, make=self._pictures(jid))
                back = translate.parse_reply(self.chat(jid, msgs, translate.answer_room(part),
                                                       translate.schema_for(len(part)), "comic_page", temperature=0.6))
                translate.realign(back, part)   # (two sentences that traded places)
                # (a line that slid onto another piece is no answer, whole or a sentence of it)
                translate.own_only(back, part, None if whose else ask)
                proven |= {i for i in unsure if not whose and translate.own_line(back, ask, i)}
                got = translate.collect(back, part, opts, earlier)
                got, _held = _hold_verbatim(got or {}, part)
                more["units"].update(got.get("units") or {})
                more["names"].update({a: b for a, b in (got.get("names") or {}).items() if a not in more["names"]})
            sent = {u["id"] for part, _p in parts for u in part}
            if whose:
                whole = translate.joined(more["units"], whose, dst, pieces)   # (a sentence in a part not asked has no answer)
                more["units"] = {str(u["id"]): {**res["units"][str(u["id"])], "tr": whole.get(u["id"], "")} for u in bad}
                sent = {whose[n] for n in sent}
            bad = [u for u in bad if u["id"] in sent]
            n_asked = len(bad)

            def fuller(u):   # (a line asked again for its last sentence: an answer with nothing wrong and more sentences)
                e = more["units"].get(str(u["id"])) or {}
                got = checks.sentences(translate.tr_of(e), dst)
                if len(got) <= len(checks.sentences(line[u["id"]], dst)) or lost(u, e):
                    return False
                # (it stands on another line already, whose own piece does not say it: `took_end` counts sentences and does not see it
                # behind a comma, two lines on, or where the next line lost its own end too. Better in the wrong balloon than twice)
                def bare(t):
                    return "".join(ch for ch in t.casefold() if ch.isalnum())
                own, new = bare(checks.sentences(u["src"], src)[-1]), bare(got[-1])
                for x in ask:
                    y = more["units"].get(str(x["id"])) if took.get(x["id"]) is u else None
                    if x is not u and new and new in bare(translate.tr_of(y) if y else line[x["id"]]) and own not in bare(x["src"]):
                        return False
                # (its last sentence left in the source's language is no answer)
                return "echo" not in checks.line_faults(checks.sentences(u["src"], src)[-1], got[-1], src, dst)
            for u in [u for u in ask if u["id"] in took]:   # (the sentence goes home: both lines change, or neither, asked or not)
                a, e = took[u["id"]], more["units"].get(str(u["id"])) or {}
                if not (fuller(a) and translate.tr_of(e) and not lost(u, e)
                        and not checks.took_end(a["src"], u["src"], translate.tr_of(e), src, dst)):
                    bad = [x for x in bad if x["id"] not in (u["id"], a["id"])]
            fixed = 0

            def foreign(u, e):
                return bool({"source_script", "foreign_script"} & set(hard(u, e)))

            def clean(u, e, said):
                """An answer for a line with letters its language does not use, when all that is wrong with it is an agreed
                name in a spelling of its own: that spelling is put right (names.respelled)."""
                f = lost(u, e)
                if f and all(x.startswith("name:") for x in f):
                    e["tr"] = names_mod.respelled(translate.tr_of(e), f, said, names, dst)
                return bool(translate.tr_of(e)) and not lost(u, e)

            def beside(u, t):
                """Is `t`, as the line of `u`, only what a lettered line beside it says already (checks.said_beside)?"""
                n = next(i for i, x in enumerate(ask) if x["id"] == u["id"])
                return u.get("kind") != "sfx" and checks.said_beside(u["src"], t, [
                    (x["src"], translate.tr_of(res["units"][str(x["id"])])) for x in ask[max(0, n - checks.BESIDE):n + checks.BESIDE + 1]
                    if x is not u and x.get("kind") != "sfx" and not res["units"][str(x["id"])]["keep"]])
            short = {}   # (lines that only looked short and have a new answer: {id: itself where it was unsure})
            for u in bad:
                k = str(u["id"])
                if more["units"].get(k) and foreign(u, res["units"][k]):
                    clean(u, more["units"][k], more["names"])
                new_tr = translate.tr_of(more["units"].get(k))
                if not new_tr:
                    continue
                # a better answer: fewer hard faults, or (for a shifted line) it now carries its own number
                now, was = lost(u, more["units"][k]), lost(u, res["units"][k])
                # (the faults first, then the seam: a line that is empty or untranslated is never kept for a short one)
                better, stood = ((sum(f != "seam" for f in x), "seam" in x) for x in (now, was))
                better = better < stood
                if u["id"] in seams and now == was:   # (both look short at a seam: the one with more sentences)
                    better = (len(checks.sentences(new_tr, dst))
                              > len(checks.sentences(translate.tr_of(res["units"][k]), dst)))
                if u["id"] in ends or u["id"] in took:
                    better = u["id"] in took or fuller(u)
                if u["id"] in shifted and not better:
                    _i = next(i for i, x in enumerate(ask) if x["id"] == u["id"])
                    better = _i not in checks.shift_faults(
                        [(ask[j]["src"], new_tr if j == _i else translate.tr_of(res["units"][str(ask[j]["id"])]))
                         for j in range(len(ask))])
                if better:
                    res["units"][k]["tr"] = new_tr
                    fixed += 1
                    if u["id"] not in ends and u["id"] not in took and set(was) <= {"dropped", "seam"}:
                        short[u["id"]] = {u["id"]} & unsure
                    unsure -= {u["id"]} & proven
            # a line that only looked short, and alone the model says the line beside it once more: the first one stays. Looked at when every
            # new answer has its place (two lines that had slid by one both come home), from the last one up: the line said first keeps its words
            for u in [u for u in reversed(bad) if u["id"] in short]:
                e = res["units"][str(u["id"])]
                if beside(u, translate.tr_of(e)) and not beside(u, line[u["id"]]):
                    e["tr"] = line[u["id"]]
                    fixed -= 1
                    unsure |= short[u["id"]]
            # letters of another language still in a line that is lettered: once more, sentence by sentence, and only an
            # answer with nothing wrong is taken (else the line stays and is marked, mark_script)
            left = [u for u in bad if not redo and not res["units"][str(u["id"])]["keep"] and u.get("kind") != "sfx"
                    and u["id"] not in shifted and foreign(u, res["units"][str(u["id"])])]
            still = [u for u in left if list(whose.values()).count(u["id"]) < 2]   # (not asked so already)
            last, said = {}, {}
            if still:
                here = {u["id"] for u in still}
                now = "\n".join(f"{u['src']} -> {translate.tr_of(res['units'][str(u['id'])])}" for u in units if u["id"] not in here)
                try:
                    last, said = self._ask_sentences(jid, page, still, src, dst, opts, glossary, prev,
                                                     "\n".join(x for x in (same_page, now) if x), pic, locked, earlier)
                except (Stopped, OtherLanguage):
                    raise
                except Exception as e:   # noqa: BLE001 - one question more, never a lost page
                    self.log(f"[transapp] page {page}: the last question did not run ({e}); the lines stay")
                for u in still:
                    e = {**res["units"][str(u["id"])], "tr": last.get(u["id"], "")}
                    if clean(u, e, said):
                        res["units"][str(u["id"])]["tr"] = e["tr"]
                        fixed += 1
            # no clean answer: one with clearly fewer such letters is the better line to leave to a person, when nothing else
            # is wrong with it (as whole, its names as agreed). It is marked like the first one (mark_script)
            for u in left:
                k = str(u["id"])
                for t, own_names in ((translate.tr_of(more["units"].get(k)), more["names"]), (last.get(u["id"], ""), said)):
                    if not t or not foreign(u, res["units"][k]):
                        continue
                    t = names_mod.respelled(t, lost(u, {**res["units"][k], "tr": t}), own_names, names, dst)
                    if (set(lost(u, {**res["units"][k], "tr": t})) <= {"source_script", "foreign_script"}
                            and checks.fewer_foreign(t, translate.tr_of(res["units"][k]), dst)):
                        res["units"][k]["tr"] = t
                        fixed += 1
            res["names"].update({a: b for a, b in (more.get("names") or {}).items() if a not in res["names"]})
            self.log(f"[transapp] page {page}: {n_asked} line(s) asked again, {fixed} better")
            # (an answer of the retry that says a line beside it once more, where the first one was no line at all: marked)
            unsure |= {u["id"] for u in bad for t in [translate.tr_of(res["units"][str(u["id"])])] if t != line[u["id"]] and beside(u, t)}
            # the page as it now stands: no stale mark on a line the retry put right, and a clock the retry answered in
            # words gets its mark now
            mark_shift()
            if not redo:
                mark_clock()
        mark_dropped()
        mark_script()
        # T-TINYBOX: a page-wide shift the tiny-box guard can see (a sentence tail moved into a 1-character piece, and
        # usually the pieces round it shifted too: three neighbours on bj_en 007). The fault is page-wide, so the repair is a page-wide re-ask, not a join of the one tiny unit: the page is
        # asked again through the existing halves path (_split_page), whose smaller requests shift less and whose every
        # half keeps 20d640f's id repair. Only when a half is STILL flagged is the join applied, to that half, and logged.
        # A page with no flag takes no new branch and no extra request: it returns exactly as before.
        if not redo and _depth == 0:
            res = self._tinybox_repair(jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, res)
        return res

    def _tinybox_repair(self, jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, res):
        """Re-ask a page the tiny-box guard flags, in halves, and join only a half that is still flagged.

        Why halves and not a retry of the whole page: the fault is that the model misplaced text ACROSS the page, and a
        smaller request gives it fewer neighbours to misplace text between — the same reasoning the context guard
        already rests on. Why not the join alone: a join fixes the 1-character box but leaves every other shifted piece
        wrong, which is what a first attempt did, and it was rejected.

        One extra request on the pages the guard flags (~1 page in 300 measured); a page it does not flag never gets here.
        -> the page's result, repaired as far as the evidence allows."""
        src, dst = pair(opts)
        flagged = translate_tinybox.flags(ask, {u["id"]: translate.tr_of(res["units"].get(str(u["id"]))) for u in ask})
        if not flagged:
            return res

        def still(bits):
            return translate_tinybox.flags(ask, {u["id"]: translate.tr_of(bits["units"].get(str(u["id"])))
                                                 for u in ask})
        self.log(f"[transapp] page {page}: a 1-character piece holds a sentence ({len(flagged)} unit(s)): "
                 f"the page is asked again in two parts")
        # _split_page only reads plan["tokens"] / ["limit"] / ["n_ctx"] for its log line, so a stand-in plan is enough
        # here: this call is a DECISION to split, not a context measurement, and the measurement has already been made
        # once for this page (the answer being repaired came through it).
        plan = {"fits": False, "tokens": 0, "limit": 0, "n_ctx": 0}
        try:
            parts = self._split_page(jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, 0, False,
                                     plan)
        except Exception as e:     # a re-ask that cannot run leaves the first answer and its mark, never a lost page
            self.log(f"[transapp] page {page}: the two-part re-ask did not run ({e}); the first answer stands")
            return res
        left = still(parts)
        if not left:
            self.log(f"[transapp] page {page}: the two-part answer is whole")
            return parts
        # a half is still flagged: join that half's tiny unit onto its neighbour, and say so
        fixed, changed = translate_tinybox.fix_join_tiny(ask, {u["id"]: translate.tr_of(parts["units"].get(str(u["id"])))
                                                               for u in ask}, left, dst)
        for i, tgt in changed:
            for k in (str(i), str(tgt)):
                e = parts["units"].get(k)
                if isinstance(e, dict):
                    e["tr"] = fixed.get(i if k == str(i) else tgt, "")
            parts.setdefault("_tinybox", []).append({"id": i, "to": tgt})
        self.log(f"[transapp] page {page}: still shifted after two parts; {len(changed)} sentence tail(s) joined "
                 f"back onto their own piece")
        return parts

    def _page_text(self, jid, page):
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        tr = (_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}
        return "\n".join(f"{u['src']} -> {translate.tr_of(tr.get(str(u['id'])))}" for u in lay.get("units", []) if u.get("src"))

    # ------------------------------------------------------------ project actions
    def stop(self, jid):
        self.read(jid)   # the project exists (raises otherwise)
        with self.cv:
            if jid in self.queue:
                self.queue.remove(jid)
                self._set(jid, state="stopped", progress=None, note="stopped")
                return
            if self.current == jid:
                self.stop_ids.add(jid)
        if self.current != jid:   # not running: nothing to stop (a mark left there would stop its next run at once) …
            if self.signs and self.signs.works_on(jid):   # … but its signs' planning: ▶ Continue goes on with it
                self.signs.drop(jid, wait=2.0)
                with self.cv:
                    if jid in self.page_work:   # (a page is being lettered for an edit: the project rests when that is over)
                        self.hold_signs.add(jid)
                if self.read(jid).get("state") in signs_later.REST:
                    self._set(jid, state="stopped", progress=None, note="stopped")
            return
        p = self.procs.get(jid)
        if p and p.poll() is None:
            p.terminate()

    def rename(self, jid, title):
        """🏷 Change a project's name; also while it runs. Only the shown name changes: the folder keeps
        its id; the ⬇ .cbz file is named after the new title. Refused past the name cap (namecap.py)."""
        title = namecap.check(title)
        if not title:
            raise ValueError("give the project a name")
        self.read(jid)
        self._set(jid, title=title)
        return title

    def set_links(self, jid, urls):
        """🔗 Source links of a project: add, change or remove them. Web links only, at most 20. Pages
        already downloaded stay; a project that has no pages yet downloads from the new links when it is continued, and
        one that was stopped while its links were read goes on with the new ones (none is read twice)."""
        out = self.check_links(urls)
        if not (self.cfg.get("features") or {}).get("links", True):
            raise ValueError(LINKS_OFF)
        for u in out:   # as at create: an address of this computer or a private network is refused now
            download.check_link_text(u)
        self.read(jid)
        self._set(jid, urls=out)
        return out

    def set_reader(self, jid, rtl=None, strip=None):
        """Reader defaults of this project (page direction, scroll strip)."""
        job = self.read(jid)
        reader = dict(job.get("reader") or {})
        for k, v in (("rtl", rtl), ("strip", strip)):
            if v is not None:
                if not isinstance(v, bool):
                    raise ValueError(f"{k}: true or false")
                reader[k] = v
        self._set(jid, reader=reader)
        return reader

    def go_on(self, jid, src=None):
        """▶ Continue as a person or their agent asks for it. src = the answer when the project asks for its page language
        (answer_lang); without one such a project does not go on (LangAsked other_lang)."""
        if src is not None:
            self.answer_lang(jid, src)
            return
        q = lang_question(self.read(jid))
        if q:
            raise LangAsked("other_lang", f"the pages look like {langs.NAMES[q['found']]}, not {langs.NAMES[q['src']]}: continue with "
                                          f"src {q['found']} (change to it) or {q['src']} (keep it)")
        self.resume(jid)

    def resume(self, jid):
        job = self.read(jid)
        with self.cv:
            if job.get("state") in STATES_ACTIVE and (jid in self.queue or self.current == jid):
                return
            self._set(jid, state="queued", error="", note="")
            if jid not in self.queue:
                self.queue.append(jid)
            self.cv.notify_all()

    def delete(self, jid):
        self.read(jid)
        with self.cv:
            if self.current == jid:
                raise ValueError("stop the project first")
            if jid in self.queue:
                self.queue.remove(jid)
        if self.later:
            self.later.drop(jid)
        if self.signs:
            self.signs.drop(jid)
        if self.work:
            self.work.drop(jid)
        shutil.rmtree(self.path(jid))
        legacy = os.path.join(self.legacy_dir, jid)   # legacy stored data (before 12-08): a copy of it in `chapters/` would come back in the list
        if os.path.isdir(legacy):
            shutil.rmtree(legacy)

    # ------------------------------------------------------------ 🙈 hide / show a page, 🗑 delete a page for good
    def _known_page(self, jid, page):
        """The page's own name as the project lists it (pages()) for the name a request gives; else PageRefused no_page
        (404). A name that is no file name part (empty, a leading dot as in "..", a separator, a NUL) never matches one.
        The answer is the listed name, never the request's string, so no path is ever built from what was sent."""
        try:
            draw.check_page(page)
        except draw.DrawError:
            raise PageRefused("no_page", "no such page in this project", 404) from None
        for p in self.pages(jid):
            if p == page:
                return p
        raise PageRefused("no_page", "no such page in this project", 404)

    def _page_busy(self, jid, job, page=None):
        """Inside _page_job: the project's run has it (here, or another process sharing the folder: hist_locked's
        "running"), or — `page` given — the page waits for the translator model in the queue: PageRefused busy (409)."""
        state = job.get("state")
        if self.current == jid or (state in STATES_ACTIVE and state != "queued" and jid not in self.queue):
            raise PageRefused("busy", NOT_NOW, 409)
        if page is not None and jid in self.queue and self._pending(jid, page, job):
            raise PageRefused("busy", "this page waits for the translator model; ask again when the project is done "
                                      "(or ⏹ Stop it first)", 409)

    def _write_hidden(self, jid, page, hidden):
        """The page's mark in job.json `hidden`: in page order, each name once, only pages the project has. The read, the
        merge and the write are one hold of edit_lock (as _names_apply), so a run's own write in between cannot drop it."""
        names = self.pages(jid)
        with self.edit_lock:
            job = self.read(jid)
            marks = _hidden_of(job)
            marks = (marks | {page}) if hidden else (marks - {page})
            job["hidden"] = [p for p in names if p in marks]
            job["updated"] = time.time()
            self._write(jid, job)
        self.notify("project", {"id": jid, "state": job.get("state"), "progress": job.get("progress"),
                                "note": job.get("note", ""), "error": job.get("error", ""),
                                "looks": _looks_event(job.get("looks"))})
        who_mod.update(self, jid)   # 🤖 / ✍ a hidden page is not counted as waiting
        if self.signs:
            self.signs.scan(jid)   # (a page shown again whose signs are still to be planned)

    def set_hidden(self, jid, page, hidden, who="user"):
        """🙈 Hide a page (hidden=True) from the reader, the run and every export, or show it again (False). Its files
        stay: a hidden page is still in pages() and in detail() (marked `hidden`), so it can be shown again. One step of
        the page's history ("hide" / "show"), so ↶ Undo gives the other mark back; a page that already has the mark
        changes nothing and makes no step. A page hidden before the run is never read or translated; shown again, the
        next ▶ Continue does it. Refused (PageRefused): no such page (404), busy (409: the project's run has it, a request
        works on one of its pages, or the page waits for the translator model in the queue).
        -> {page, hidden, hidden_pages, hist}."""
        if not isinstance(hidden, bool):
            raise ValueError("hidden: true or false")
        self.read(jid)   # the project exists (raises otherwise)
        p = self._known_page(jid, page)
        who = who if who in ("user", "agent") else "user"
        h = self.hist(jid)
        try:
            with self._page_job(jid, [p]), h.lock(p):
                job = self.read(jid)
                self._page_busy(jid, job, p)
                if (p in _hidden_of(job)) != hidden:
                    self._write_hidden(jid, p, hidden)
                    try:   # (a step that cannot be written is told in the log; the mark stands, as after any edit)
                        h.record_hide(p, who, hidden)
                    except (OSError, ValueError) as e:
                        self.log(f"[transapp] page {p}: the history step was not kept: {e}")
        except Busy:
            raise PageRefused("busy", NOT_NOW, 409) from None
        job = self.read(jid)
        marks = _hidden_of(job)
        return {"page": p, "hidden": p in marks, "hidden_pages": sum(1 for q in self.pages(jid) if q in marks),
                "hist": h.summary(p, self.hist_locked(jid, p, job))}

    def delete_page(self, jid, page):
        """🗑 Delete one page for good: its source picture and every file made from it (PAGE_FILES, its history folder,
        leftover *.tmp of them) are removed, and job.json forgets it (`hidden`, `redo`; the comic check's record is
        renumbered without it). Not undoable. Only files inside the project's own folder, each named from the page's
        listed name: a file or folder whose place resolves outside the folder is left alone, and a link is removed itself,
        never what it points at. Refused (PageRefused): no such page (404), the project's last page (400 last_page),
        busy (409: the project's run has it, or a request works on one of its pages). A project waiting in the queue may
        lose a page (its run lists the pages when it starts). -> {page, deleted: True, pages: the pages left}."""
        self.read(jid)   # the project exists (raises otherwise)
        p = self._known_page(jid, page)
        h = self.hist(jid)
        try:
            with self._page_job(jid, [p]), h.lock(p):
                self._page_busy(jid, self.read(jid))
                have = self.pages(jid)
                if len(have) <= 1:
                    raise PageRefused("last_page", LAST_PAGE, 400)
                k = have.index(p) + 1   # its 1-based place, which the comic check's record is keyed by
                self._remove_page_files(jid, p)
                with self.edit_lock:
                    job = self.read(jid)
                    job["hidden"] = [q for q in _hidden_of(job) if q != p and q in have]
                    job["hidden"].sort(key=have.index)
                    job["redo"] = [r for r in job.get("redo") or [] if not (isinstance(r, dict) and r.get("page") == p)]
                    if isinstance(job.get("who_pages"), dict):   # 🤖 / ✍: the page's kind goes with it
                        job["who_pages"].pop(p, None)
                    if isinstance(job.get("signs"), dict):   # 🖌 nothing of it is planned any more (signs_later.py)
                        for part in ("pages", "past"):
                            (job["signs"].get(part) or {}).pop(p, None)
                        if not job["signs"].get("pages") and not job["signs"].get("past"):
                            job.pop("signs")
                    lk = job.pop("looks", None)
                    if isinstance(lk, dict) and lk.get("n") == len(have):
                        job["looks"] = _looks_without(lk, k, p)
                    # (a record judged on another page count is left out: the next run judges the pages again, as it
                    # would have anyway)
                    self._write(jid, job)
                self.marks.drop_page(jid, p)   # ☑ its marked lines go with it
                self._set(jid)   # the page is told (event stream), as after an edit
        except Busy:
            raise PageRefused("busy", NOT_NOW, 409) from None
        who_mod.update(self, jid)   # 🤖 / ✍ the waiting counts without the page
        return {"page": p, "deleted": True, "pages": len(self.pages(jid))}

    def _remove_page_files(self, jid, p):
        """delete_page's files, the source picture(s) last (the page is listed until then, so a removal that fails half
        way leaves a page that a second delete finishes). Every entry is a fixed folder of the project + the listed page
        name + a fixed ending. Each folder is entered from the resolved project folder one level at a time and never
        through a link (_AT_FD: a handle opened with O_NOFOLLOW, the entry removed by name inside that handle, so there
        is no gap between a check and the removal): a folder that is a link is left alone, a file that is a link is
        removed itself, never what it points at. A src/ folder that cannot be entered so is refused before anything is
        removed (PageRefused outside, 400): the page could not leave the project."""
        root = os.path.realpath(self.path(jid))
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0) if _AT_FD else 0
        held = {}   # folder parts -> its handle (_AT_FD) or its path; None = missing or a link (left alone)

        def folder(parts):
            if parts in held:
                return held[parts]
            at = None
            if not parts:
                at = os.open(root, flags) if _AT_FD else root
            elif folder(parts[:-1]) is not None:
                up = held[parts[:-1]]
                if _AT_FD:
                    try:
                        at = os.open(parts[-1], flags, dir_fd=up)
                    except FileNotFoundError:
                        pass
                    except OSError:   # a link (ELOOP), or not a folder
                        self.log(f"[transapp] {jid}: page {p}: {'/'.join(parts)} is not a folder of the project; left alone")
                else:
                    cand = os.path.join(up, parts[-1])
                    if os.path.islink(cand):
                        self.log(f"[transapp] {jid}: page {p}: {'/'.join(parts)} is not a folder of the project; left alone")
                    elif os.path.isdir(cand):
                        at = cand
            held[parts] = at
            return at

        def remove(parts, name):   # a link is removed itself; what it points at stays
            d = folder(parts)
            if d is None:
                return
            try:
                if _AT_FD:
                    os.unlink(name, dir_fd=d)
                else:
                    os.remove(os.path.join(d, name))
            except FileNotFoundError:
                pass
            except IsADirectoryError:
                # a folder where the page's file belongs (a sync client's conflict copy, a half-restored backup): it is
                # in the project's own folder under the page's own name, so it goes too — as rmtree removes it, links
                # inside are removed as links and never followed (dir_fd: avoids_symlink_attacks)
                if _AT_FD:
                    shutil.rmtree(name, dir_fd=d)
                else:
                    shutil.rmtree(os.path.join(d, name))

        try:
            src = folder(("src",))
            if src is None:
                raise PageRefused("outside", "this page's picture is not inside the project's folder; nothing was removed", 400)
            pics = [f for f in os.listdir(src) if f.lower().endswith(PAGE_EXT) and os.path.splitext(f)[0] == p]
            for parts, rest in PAGE_FILES:
                for name in (p + rest, p + rest + ".tmp"):
                    remove(parts, name)
            hist = folder(("hist",))   # the history's snapshots: hist/<page>/
            if hist is not None:
                try:
                    st = os.stat(p, dir_fd=hist, follow_symlinks=False) if _AT_FD else os.lstat(os.path.join(hist, p))
                except FileNotFoundError:
                    st = None
                if st is not None and stat.S_ISDIR(st.st_mode):
                    # (rmtree removes links inside as links, and — avoids_symlink_attacks — never follows one out)
                    shutil.rmtree(p, dir_fd=hist) if _AT_FD else shutil.rmtree(os.path.join(hist, p))
                elif st is not None:
                    remove(("hist",), p)
            for f in pics:
                remove(("src",), f)
        finally:
            if _AT_FD:
                for fd in held.values():
                    if fd is not None:
                        os.close(fd)

    @saved_pages.kept(lambda page, *a, **k: [page])
    def edit(self, jid, page, units, panels=_KEEP, who="user", looks=None, skip_same=False):
        """💾 Apply one page's hand edits (see _edit) as one step of the page's history: `who` = "user" or "agent" (a
        label; anything else is "user"). The step holds what the hand changed (none when it changed nothing but lines
        to translate again: the model's step follows when they are in). A page whose 🈂 Re-translate / 🔎 Re-read was
        asked and has not brought its lines yet is refused (PageWaiting): ▶ Continue or ↶ Undo first.
        `looks` = {line key: the line's own lettering as a mark kept it, or None}: ☑ "Undo this change" (mark_undo)
        puts it back in the same step; for this app's own callers only, never taken from a request.
        `skip_same` (for a caller that counts every lettering): an edit that changes nothing of a lettered page
        that waits for nothing writes, records and letters nothing (_as_lettered; the answer then has "same": True).
        Here on the person's own computer it is lettered again all the same: Apply is then also the way to draw a page
        anew."""
        if self.current == jid:
            raise ValueError("this project is being worked on right now; edit when it is done (or ⏹ Stop it first)")
        if not isinstance(page, str) or page not in self.pages(jid):
            raise ValueError("no such page in this project")
        who = who if who in ("user", "agent") else "user"
        h = self.hist(jid)
        with self._page_job(jid, [page]), h.lock(page):
            job = self.read(jid)
            pend = self._pending(jid, page, job, {})   # (a 🈂 / 🔎 only: lines marked for the model may be edited)
            if pend and not self._model_done(jid, page, pend) or self._step_waits(h, page):
                raise PageWaiting(PAGE_WAITS)
            self._hist_base(h, page)
            # (text on disk with no step for it: written by something that stopped half-way, so its picture may be older)
            stray = self._hist_catch_up(h, jid, page, job)
            self._erased_hold(jid, page)
            before = h.text_state(page)

            def saved():   # the page's files are written; before lines join the queue (the run must not come first)
                what = _edit_kind(before, h.text_state(page))
                if what:   # (a box that goes takes its letters out of the text mask: the step holds the mask then)
                    self._hist_record(h, page, who, what[0], ["text"], what[1],
                                      masks=any(isinstance(u, dict) and u.get("remove") is True for u in units))

            r = self._edit(jid, page, units, panels, saved, looks=looks, who=who, skip_same=skip_same and not stray)
            self._hist_base(h, page)   # a page lettered here for the first time: this is its base
            if who == "agent":   # ☑ the marked lines among those the agent changed are done
                self._marks_agent(jid, page, [u.get("id") for u in units if isinstance(u, dict)],
                                  ((before.get("trans") or {}).get("units") or {}))
            return r

    # ------------------------------------------------------------ ☑ marked lines (transapp/marks.py)
    def _is_project(self, jid):
        try:
            return os.path.isfile(self.path(jid, "job.json"))
        except ValueError:
            return False

    def _keep_defaults(self, jid, page):
        """{line key: whether the line is kept as drawn when nobody chose} for a page."""
        opts = self.read(jid).get("options") or {}
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        return {str(u.get("id")): bool(translate.keep_default(u, opts)) for u in lay.get("units") or [] if isinstance(u, dict)}

    @staticmethod
    def _mark_eff(fields, default):
        """A line's fields (marks_mod.line_fields) with `keep` always there: a stored choice equal to the default is no
        change."""
        return dict(fields, keep=bool(fields.get("keep", default)))

    def _marks_agent(self, jid, page, ids, was):
        """An agent's edit touched these lines: those whose text or lettering really changed and that are marked are
        done (marks.agent_changed; `was` = the page's trans units before, for "Undo this change"). Never raises."""
        try:
            now, kd = self.marks.units(jid, page), self._keep_defaults(jid, page)
            keys = []
            for i in ids:
                k = str(i)
                if self._mark_eff(marks_mod.line_fields(was.get(k)), kd.get(k, False)) \
                        != self._mark_eff(marks_mod.line_fields(now.get(k)), kd.get(k, False)):
                    keys.append(k)
            return self.marks.agent_changed(jid, page, keys, before=was, keeps=kd) if keys else []
        except Exception as e:   # noqa: BLE001 - a mark is a note beside the work, never a reason for the work to fail
            self.log(f"[transapp] page {page}: the marked lines were not updated: {e}")
            return []

    def marks_redo(self, jid, pages=None):
        """⚙ "Redo with this app": this app's translator translates the waiting marked lines again, each comment (the
        line's, else the page's) as a hint about the wording. pages = the pages to take (None = every page with a
        waiting mark). One change for all of them, with `retranslate` + `hint` (edit_many "edit"): the project joins the
        queue once, one run translates just those lines and letters the pages; _translate_lines settles each mark (done
        when the line changed, answered "same" when it did not). Settled here at once: a line kept as drawn ("kept") and
        a line without source text, or with a stray letter alone ("no_source"). A page that cannot take the change now
        (it waits for its own re-translate) is skipped and its marks wait on. Refused: Busy while the project is being
        worked on.
        -> {"queued": lines sent, "answered": lines settled at once, "skipped": [{"page", "why"}]}."""
        src = (self.read(jid).get("options") or {}).get("src")
        if self.current == jid or jid in self.page_work:
            raise Busy(NOT_NOW)
        data = self.marks.get(jid)
        have, hidden = self.pages(jid), _hidden_of(self.read(jid))
        if pages is not None:
            if not isinstance(pages, list) or len(pages) > MANY_PAGES or not all(isinstance(p, str) for p in pages):
                raise ValueError("pages: a list of page names")
        todo = [p for p in have if p in data["pages"] and (pages is None or p in pages)
                and any(m["state"] == "waiting" and not m.get("queued") for m in data["pages"][p]["lines"].values())]
        queued = answered = 0
        skipped = []
        # (a read of the marks between queue_app and the edit, e.g. the page's own one on the "marks" event, must not
        # clear "this app is redoing it" before the lines are marked "redo": marks.Marks.taking)
        with self.marks.taking(jid):
            took_of, now_of, plan = {}, {}, []
            for page in todo:
                if page in hidden:
                    skipped.append({"page": page, "why": "page_hidden"})
                    continue
                lines = self.marks.lines(jid, page) or {}
                kd = self._keep_defaults(jid, page)
                took = {k: v for k, v in self.marks.queue_app(jid, page).items() if k in lines}
                now = {k: ("kept" if (lines[k]["keep"] if isinstance(lines[k]["keep"], bool) else kd.get(k, False))
                           else "" if translate.asked(lines[k], src) else "no_source") for k in took}
                took_of[page], now_of[page] = took, now
                send = [{"id": k, "retranslate": True, "hint": took[k]} for k in took if not now[k]]
                if send:
                    plan.append({"page": page, "units": send})
            off = {}   # {page: why it was not taken}
            if plan:
                try:
                    r = self._edit_pages(jid, plan, "user", "edit")
                    off = {s["page"]: s["why"] for s in r["skipped"]}   # (a page is taken or left whole here)
                    queued = r["queued"]
                except (Busy, ValueError) as e:
                    off = {item["page"]: "busy" if isinstance(e, Busy) else "refused" for item in plan}
            skipped += [{"page": p, "why": why} for p, why in off.items()]
            for page, took in took_of.items():
                now = now_of[page]
                if page in off:
                    now = {k: now[k] or "failed" for k in took}
                settled = {k: v for k, v in now.items() if v}
                if settled:
                    self.marks.app_result(jid, page, settled)
                    answered += sum(1 for v in settled.values() if v != "failed")
        return {"queued": queued, "answered": answered, "skipped": skipped}

    def mark_undo(self, jid, page, line, force=False):
        """"Undo this change" of one finished mark: the line's text and lettering as they were before the doer (the
        agent, or this app) changed it, written as one hand edit (one step of the page's history; the page is lettered
        again). Its lettering includes the line's own one (`look`): the one it had is put back, one it did
        not have is removed. The mark stays done and says "undone". Refused (marks_mod.MarkError): no such finished
        mark, or nothing kept to go back to (409 no_undo); a look before that was too large to keep (marks_mod.LOOK_KEEP:
        409 look_not_kept, the page's Undo still can); the line was changed again since (409 changed_since) unless force.
        -> {"ok": True, "page", "line"}."""
        page = marks_mod.check_page(page)
        k = marks_mod.line_key(line)
        m = ((self.marks.get(jid)["pages"].get(page) or {}).get("lines") or {}).get(k)
        if not m or m["state"] != "done" or m.get("undone") or not isinstance(m.get("was"), dict):
            raise marks_mod.MarkError("no_undo", "this mark has no change to undo", 409)
        default = self._keep_defaults(jid, page).get(k, False)
        cur = self._mark_eff(marks_mod.line_fields(self.marks.units(jid, page).get(k)), default)
        was = self._mark_eff(m["was"], default)
        if not force and (not isinstance(m.get("got"), dict) or cur != self._mark_eff(m["got"], default)):
            raise marks_mod.MarkError("changed_since", "the line was changed again after that; undo it all the same?", 409)
        lk = was.get("look")   # the line's own lettering before, or none: put back too, or removed
        if marks_mod.look_kept(lk) is False:
            raise marks_mod.MarkError("look_not_kept", "the lettering before this change was too large to keep here; the "
                                      "page's own Undo can still take the change back", 409)
        u = {"id": int(k), "tr": was["tr"], "keep": was["keep"], "scale": was.get("scale") or 0, "font": was.get("font") or "",
             "dir": was.get("dir") or "", "box": was.get("box")}
        if was.get("box") and "px" in was:
            u["px"] = was["px"]
        if cur != was:
            had = self._line_then(jid, page, k, was, default)
            self.edit(jid, page, [u if had is None else _AsBefore(u, had)], who="user", looks={k: lk})
        self.marks.undone(jid, page, k)
        return {"ok": True, "page": page, "line": int(k)}

    def _line_then(self, jid, page, k, was, default):
        """The line's trans entry in the newest state of the page's history in which it read as `was` (_mark_eff), or None:
        a mark keeps the line's words and lettering, not the translate step's marks on it (never raises)."""
        try:
            for _step, text in reversed(self.hist(jid).texts(page)):
                e = (((text or {}).get("trans") or {}).get("units") or {}).get(k)
                if isinstance(e, dict) and self._mark_eff(marks_mod.line_fields(e), default) == was:
                    return e
        except (history.HistoryError, OSError, ValueError, KeyError, TypeError, AttributeError) as ex:
            self.log(f"[transapp] page {page}: the history was not read for a line's marks: {type(ex).__name__}")
        return None

    def _hist_base(self, h, page):
        try:
            h.ensure_base(page)
        except OSError as e:
            self.log(f"[transapp] page {page}: the history base was not kept: {e}")

    def _as_lettered(self, jid, page):
        """Does the page's lettered picture show the text it has: it is there (with its erased page), nothing is waiting
        for the page (job["redo"]: read, translate, line, letter), no line waits for the translator, and its erase
        fits what it letters? (An erased page another state left, _erase_owed, is not asked for here: an edit that changes
        nothing letters nothing. The next change puts it right.)"""
        if not all(os.path.isfile(self.path(jid, d, page + ".png")) for d in ("out", "clean")):
            return False
        job = self.read(jid)
        if any(isinstance(r, dict) and r.get("page") == page for r in job.get("redo") or []):
            return False
        return not self._pending(jid, page, job) and not self._unerased(jid, page)

    def _edit_read(self, jid, page, units, panels=_KEEP, looks=None, who="user", tr=None):
        """One page's hand edits, checked and laid over its lines and frames in memory: nothing is written, so a
        refusal (ValueError) leaves the project as it was. The one set of rules for a page's edit: 💾 Apply (_edit) and
        a change over many pages (edit_many) both go through it. Per line (`units` items, by id):
        `tr` = the translated line (at most 2000 characters: a longer one is refused, not cut), `keep` = leave the
        original, `scale` = 🔠 letter size (0.6–2.0 × the automatic size; 0 / None = automatic), `font` = 🔤 this line's font (a font of the target language; "" = the project's), `dir` = ↕
        "v" / "h" ("" = the project's; only where the target allows both), `src` = the source text as corrected by hand
        (when the reader misread it), `retranslate` = translate this line again, `box` = ▭ the line's
        text frame [x0, y0, x1, y1] in page pixels (the letters are set inside exactly it; None = automatic). `panels` =
        ▭ the page's panel frames (a list of at most 60 boxes; None = the detector's again; left out = kept): they decide
        the reading order of the page's lines, which is redone at once (ids stay). Frames are hand edits like a size:
        no model run, the page is only lettered again (SPEC_FrameEdit). A corrected line with
        `retranslate`, or 🈂 this line, is only marked here ("redo", the old translation kept until the new one is in): the
        project joins the queue and the run translates just those lines (the rest of the page as context), then letters the
        page. `tr`: the page's trans content with changes laid over it already (edit_many's text changes); None = as
        stored. -> a namespace for _edit_write: page, lay / tr (the two files' new content), opts, lines (sent to the
        translator model), gone (➖ added boxes removed), blocks (their labels in the text mask), looks_dropped,
        unwaited (a line that waited for the model got a hand text), erase (the page must be erased again), layout (its
        layout file changed)."""
        if not isinstance(units, list):
            raise ValueError("units: a list")
        job = self.read(jid)
        opts = job.get("options") or {}
        src_lang, dst = pair(opts)
        t = langs.target(dst)
        lp, tp = self.path(jid, "layout", page + ".json"), self.path(jid, "trans", page + ".json")
        lay = _read(lp) or {}
        W, H = lay.get("w"), lay.get("h")
        lunits = {str(u["id"]): u for u in lay.get("units", [])}
        if tr is None:
            tr = _read(tp) or {"units": {}, "names": {}}
        tr.setdefault("units", {})
        erase_changed = layout_changed = False
        gone, blocks = set(), set()   # hand boxes ➖ removed by this edit, and their blocks
        lines = 0
        looks_dropped = 0   # 🤖 lines' own lettering dropped by this edit (letter_write.edit_look)
        unwaited = False    # a line waiting for the translator model got a hand text (it waits no more)
        last_fit = None     # (out/<page>_fit.json, read when a line with its own lettering is moved)
        if panels is not _KEEP:   # ▭ panel frames: checked before anything is changed
            if not W or not H:
                raise ValueError("units: panels need a page that has been read")
            if panels is None:
                layout_changed = lay.pop("panels_user", None) is not None
            else:
                boxes = [frame_box(p, W, H) for p in panels] if isinstance(panels, list) else [None]
                if len(boxes) > MAX_PANELS or None in boxes:
                    raise ValueError(f"units: panels is a list of at most {MAX_PANELS} boxes [x0, y0, x1, y1] inside the page "
                                     "(x0 < x1, y0 < y1) or null")
                # the detector's own panels sent back unchanged (the page sends what it shows) do not become the user's
                same = boxes == [frame_box(p, W, H) for p in lay.get("panels") or []]
                if "panels_user" in lay or not same:
                    layout_changed = layout_changed or lay.get("panels_user") != boxes
                    lay["panels_user"] = boxes
            if layout_changed:
                lay["units"] = reading_order(lay, opts)
        for u in units:
            if not isinstance(u, dict):
                raise ValueError("units: objects with an id")
            try:
                k = str(int(u["id"]))
            except (KeyError, TypeError, ValueError):
                raise ValueError("units: objects with an id") from None
            if k not in lunits:
                raise ValueError(f"no line {k} on this page")
            e = tr["units"].setdefault(k, {"src": lunits[k].get("src", ""), "tr": ""})
            had = u.faults if isinstance(u, _AsBefore) and u.src == e.get("src") else None   # (read here: edit_look can give a copy)
            if looks and k in looks:
                # ☑ "Undo this change": the line's own lettering is put back after the loop; the one there now is set
                # aside first, so nothing here reads it as a lettering to keep, drop or move with the frame
                e.pop("look", None)
            if "look" in e or "look" in u or "art" in e:   # 🤖 the line's own lettering: set, moved or dropped first
                if last_fit is None:
                    last_fit = _read(self.path(jid, "out", page + "_fit.json")) or {}
                u, dropped = letter_write.edit_look(e, u, W, H, dst, (last_fit.get(k) or {}).get("area"), who=who,
                                                    proj_font=opts.get("font"), made=(last_fit.get(k) or {}).get("made"))
                looks_dropped += dropped
            if "tr" in u:
                new = str(u["tr"] or "")
                if len(new) > TR_MAX:   # refused, not cut short without a word (nothing is written before the loop ends)
                    raise ValueError(f"line {k}: the text is longer than {TR_MAX} characters")
                rewritten = new != e.get("tr")   # (a line may come back with the text it already has)
                if e.get("redo") and new != translate.strip_tag(translate.tr_of(e)) and rewritten:
                    # a line waiting to be translated again, given a new text by hand: the hand text is the answer, the
                    # line waits no more (a `retranslate` in this same edit marks it again, below)
                    e.pop("redo", None)
                    e.pop("hint", None)
                    unwaited = True
                e["tr"] = new
                e.pop("ko", None)
                if rewritten:
                    # a person wrote this line by hand: the translate step's fault marks (a shifted line, a lost clock)
                    # are about the answer it gave, not about this new text. A line sent back UNCHANGED with only its
                    # keep / scale / font changed keeps them: those are about the text, which is the same text.
                    e.pop("faults", None)
            # keep takes a real boolean too: bool("false") is True, and that would keep lettering the person asked to erase
            if "keep" in u and not isinstance(u["keep"], bool):
                raise ValueError(f"line {k}: keep must be true or false")
            if "keep" in u and u["keep"] != bool(e.get("keep", translate.keep_default(lunits[k], opts))):
                e["keep"] = u["keep"]
                lunits[k]["keep"] = u["keep"]   # a person's choice, kept on the piece: it holds from now on (translate.chosen)
                erase_changed = layout_changed = True
                # a kept line is not lettered, so a drop mark or a doubtful reading on it is about a line nobody will print:
                # cleared on the change. It is NOT set again by unticking: a kept line was never asked again, so the mark's
                # help ("the model was asked again") would be untrue of it.
                if u["keep"]:
                    marks = [f for f in (e.get("faults") or []) if f not in LETTERED_FAULTS]
                    if marks:
                        e["faults"] = marks
                    else:
                        e.pop("faults", None)
            elif "keep" in u:
                e["keep"] = u["keep"]
            if had:   # ☑ "Undo this change": the marks that line had come back with its words
                e["faults"] = list(had)
            elif had is not None:
                e.pop("faults", None)
            if "scale" in u:
                try:
                    s = float(u["scale"] or 0)
                except (TypeError, ValueError, OverflowError):   # OverflowError: a 400-digit JSON integer
                    raise ValueError(f"line {k}: scale is a number") from None
                if not math.isfinite(s):
                    raise ValueError(f"line {k}: scale is a number")   # JSON's Infinity / NaN would clamp to 2.0 / 0.6
                scale_was = e.get("scale")
                if s and abs(s - 1) > 0.01:
                    e["scale"] = round(min(2.0, max(0.6, s)), 2)
                else:
                    e.pop("scale", None)
                if e.get("scale") != scale_was:   # another letter size asked for: the kept size no longer holds
                    e.pop("px", None)
            if "font" in u:   # 🔤 this line's font; "" / None / the project's own = the project's
                f = str(u["font"] or "")
                if f and f not in t.fonts:
                    raise ValueError(f"line {k}: {f} is not a {langs.NAMES.get(dst, dst)} font")
                if f and f != opts.get("font"):
                    e["font"] = f
                else:
                    e.pop("font", None)
            if "dir" in u:    # ↕ this line's direction
                d = str(u["dir"] or "")
                if d not in ("", "v", "h"):
                    raise ValueError(f"line {k}: dir is \"v\", \"h\" or \"\"")
                if d and len(t.directions) < 2:
                    raise ValueError(f"line {k}: {langs.NAMES.get(dst, dst)} is lettered in one direction only")
                if d:
                    e["dir"] = d
                else:
                    e.pop("dir", None)
            if "box" in u:    # ▭ this line's text frame (SPEC_FrameEdit §2); None = the letterer finds the place
                if u["box"] is None:
                    e.pop("box", None)
                    e.pop("px", None)
                else:
                    b = frame_box(u["box"], W, H)
                    if b is None:
                        raise ValueError(f"line {k}: box is four numbers inside the page (x0 < x1, y0 < y1) or null")
                    old = e.get("box")
                    if not old or (old[2] - old[0], old[3] - old[1]) != (b[2] - b[0], b[3] - b[1]):
                        e.pop("px", None)   # a new or resized frame: the automatic size plan (a move keeps `px`)
                    e["box"] = b
            if "px" in u:     # the letter size a hand frame keeps (SPEC_EditFeatures §5.1: a moved line); None = the plan's
                if u["px"] is None:
                    e.pop("px", None)
                else:
                    px = u["px"]
                    if isinstance(px, bool) or not isinstance(px, (int, float)) or (isinstance(px, float) and not math.isfinite(px)) \
                            or px != int(px) or not 9 <= px <= 400:
                        raise ValueError(f"line {k}: px is a whole number from 9 to 400 or null")
                    if "box" not in e:
                        raise ValueError(f"line {k}: px goes with a box (the size a hand frame keeps)")
                    e["px"] = int(px)
            src =" ".join(str(u["src"]).split())[:1000] if "src" in u and u["src"] is not None else None
            if src is not None and src != lunits[k].get("src", ""):
                if not src:
                    raise ValueError(f"line {k}: the source text is empty (tick “keep original” to leave a piece alone)")
                read = lunits[k].get("src") or ""
                if "src_read" not in lunits[k] and checks.page_letters(lunits.values(), "src_read") + len(read) <= checks.PAGE_LETTERS:
                    lunits[k]["src_read"] = read   # what the reader read, kept once
                lunits[k]["src"] = e["src"] = src
                layout_changed = True
                # a corrected source clears the old pair's marks, exactly as a text edit does: line and source
                # were just made to match, so a "dropped" left from the pair that did not match would be untrue. The
                # lettering that follows re-earns whatever the new pair earns.
                e.pop("faults", None)
            if u.get("retranslate") and translate.asked(lunits[k], opts.get("src")):   # (else: nothing to translate, no run)
                # ☑ `hint` = the person's comment on a marked line ("Redo with this app"): kept beside the redo mark
                # until the translator has answered (_translate_lines); a redo without one drops an older hint
                try:
                    hint = marks_mod.clean_hint(u.get("hint"))
                except marks_mod.MarkError:
                    raise ValueError(f"line {k}: hint is text of at most {marks_mod.NOTE_MAX} characters") from None
                e["redo"] = True
                if hint:
                    e["hint"] = hint
                else:
                    e.pop("hint", None)
                lines += 1
            if "remove" in u:   # ➖ a box a person added goes again (one history step; the page is lettered after)
                if not isinstance(u["remove"], bool):
                    raise ValueError(f"line {k}: remove must be true or false")
                if u["remove"]:
                    if not lunits[k].get("hand"):
                        raise ValueError(f"line {k}: only a text box a person added can be removed")
                    gone.add(k)
        for k, lk in (looks or {}).items():   # ☑ "Undo this change": the line's own lettering as its mark kept it (None: none)
            e = tr["units"].get(k) if k in lunits else None
            if e is not None and isinstance(lk, dict):
                e["look"] = json.loads(json.dumps(lk))
        if gone:   # ➖ the boxes go: their units, their blocks, their lines, their labels in the text mask
            lay["units"] = [u for u in lay.get("units") or [] if str(u.get("id")) not in gone]
            blocks = {b for k in gone for b in ((lunits.get(k) or {}).get("blocks") or [])}
            if blocks:
                lay["blocks"] = [b for b in lay.get("blocks") or [] if int(b.get("id") or 0) not in blocks]
            for k in gone:
                tr["units"].pop(k, None)
            layout_changed = True
            erase_changed = True   # the letters those boxes named are in the mask no longer: erase the page again
        return types.SimpleNamespace(page=page, lay=lay, tr=tr, opts=opts, lines=lines, gone=gone, blocks=blocks,
                                     looks_dropped=looks_dropped, unwaited=unwaited, erase=erase_changed,
                                     layout=layout_changed)

    def _edit_write(self, jid, e):
        """_edit_read's result into the page's files (the layout, the lines, the mask labels of the boxes removed: these
        last, a box that is still in the layout without its letters in the mask would never be erased again)."""
        if e.layout:
            _write(self.path(jid, "layout", e.page + ".json"), e.lay)
        _write(self.path(jid, "trans", e.page + ".json"), e.tr)
        for bid in e.blocks:
            self._hand_mask_gone(jid, e.page, bid)

    def _edit(self, jid, page, units, panels=_KEEP, saved=None, looks=None, who="user", skip_same=False):
        """💾 Apply: save one page's hand edits (`units`, `panels`, `looks`: _edit_read) and letter it again (CPU, a second
        or two). `skip_same`: see edit(). -> {"queued": n lines waiting for the translator model}."""
        if self.current == jid:
            raise ValueError("this project is being worked on right now; edit when it is done (or ⏹ Stop it first)")
        if not isinstance(page, str) or page not in self.pages(jid):
            raise ValueError("no such page in this project")
        ed = self._edit_read(jid, page, units, panels, looks, who)
        lay0, tr0 = (_read(self.path(jid, d, page + ".json")) or {} for d in ("layout", "trans"))
        _page_holds(ed.lay, ed.tr, lay0, tr0)
        edited = {page: _lines_edited(lay0, tr0, ed.lay, ed.tr, ed.opts)}
        job = self.read(jid)
        lines, looks_dropped, unwaited, erase_changed = ed.lines, ed.looks_dropped, ed.unwaited, ed.erase
        if skip_same and not (lines or ed.gone or looks or unwaited) and self._as_lettered(jid, page) \
                and _says_same(_read(self.path(jid, "layout", page + ".json")) or {},
                               _read(self.path(jid, "trans", page + ".json")) or {}, ed.lay, ed.tr, ed.opts):
            return {"queued": 0, "same": True}   # (nothing written: the files are the ones it was read from)
        self._edit_write(jid, ed)
        if saved:
            saved()
        # a piece now kept as the original (or no longer), or one lettered now that the erase kept: erase that page again
        # (lines sent to the model: the run checks the page before it letters it)
        if erase_changed or (not lines and self._erase_owed(jid, page)):
            try:
                self._erase_again(jid, [page])
            except Exception as e:
                self._page_failed(jid, page, e)
                raise
        if lines:   # lines to translate again: the run does it and letters the page afterwards
            with self.cv:
                job = self.read(jid)
                redo = [r for r in (job.get("redo") or []) if not (r.get("page") == page and r.get("what") == "line")]
                redo.append({"page": page, "what": "line"})
                self._set(jid, redo=redo)
                if jid not in self.queue and self.current != jid:
                    self._set(jid, state="queued", error="", note="")
                    self.queue.append(jid)
                    self.cv.notify_all()
            return {"queued": lines, **({"looks_dropped": looks_dropped} if looks_dropped else {})}
        before = job.get("state")
        try:
            self._worker(jid, "typeset", [page], "lettering", later=True, edited=edited)
        except Exception as e:
            self._page_failed(jid, page, e)
            raise
        self._page_faults(jid, page)   # the new report keeps the "read twice" fault and what the erase left
        # a project still waiting in the queue (e.g. for a page redo) stays waiting; it is not "done" yet; a failed or
        # stopped one keeps that state (its other pages are not finished)
        more = self._lettered(jid, [page])   # (🤖 / ✍ an awaiting project stays awaiting: who.rest_fields)
        if unwaited:   # the page's last waiting line got its text by hand: the page no longer waits for the model
            more = self._line_redo_done(jid, [page], more)
        self._set(jid, **who_mod.rest_fields(self, jid, before, more.get("redo")), progress=None, note="", **more)
        return {"queued": 0, **({"looks_dropped": looks_dropped} if looks_dropped else {})}

    # ------------------------------------------------------------ changes over many pages; the names list
    def edit_many(self, jid, pages, who="user", what="replace", names=None, sync=None):
        """Changes of many pages at once (🔍 find and replace, 📛 a name change, 💾 an edit of several pages, ☑ "Redo with
        this app") and / or changes to the project's names list. The caller found the lines and sends each one's
        finished new text; nothing is searched here.
        `pages` = [{"page", "units": [{"id", "tr", "was"?}]}] (at most 500 pages of 1 … 500 lines; `tr` 1 … 2000
        characters, not blank; `was` = the line's text as the caller saw it: another text now = that line is skipped,
        never overwritten). `names` = {"set": {source: reading | None | ""}, "done": [source]} (transapp/names.py).
        `what` = "replace" | "names" (the history steps' `what`) | "edit", `who` = "user" | "agent".
        `what` "edit": a line may carry every field of the one-page edit (keep, scale, font, dir, src, retranslate, hint,
        box, px, look, remove: _edit_read, the same rules) and a page `panels`; `was` guards such a line whole. A line
        with `id`, `tr` and `was` alone stays a text change with its rules. It may be
        emptied (""), as on one page. Each page's step is named as its own 💾 Apply would name it (_edit_kind).
        In this order: everything is checked, every page of it (a refusal writes nothing) -> the names are applied -> per
        page, under its history lock: the lines written and one step recorded (`n` = lines changed) -> job["redo"] gets
        {"page", "what": "letter"} for every changed page ("line" for one with lines to translate again, and "letter" too
        when it has other changes) -> the pages an
        "edit" makes erase differently are erased again, in one go -> lettering: up to SYNC_PAGES pages (or sync=True,
        or a project that is stopped or failed: its run must not go on because of a text change) by one worker run
        inside this call, more by the project's run (it joins the queue; the entries make the 🔤 stage take the pages, no
        model works). With lines to translate again the project always joins the queue, as after a one-page edit: one run
        translates them all and letters every changed page. A lettering that fails or is cut off leaves the entries: ▶
        Continue letters them. A text change erases nothing here.
        Refused: Busy while the project is the one running or a request letters one of its pages (with `pages`; `names`
        alone is taken while it runs, and a reading changed then is noted in names.later for the earlier pages).
        Skipped lines (`skipped` [{"page", "line", "why"}]): "kept" (kept as drawn), "waiting" (the line waits for the
        translator model), "changed" (`was` is not the stored text), "same" (already that text), "page_waiting" (the
        page waits for its 🈂 / 🔎, or was never translated), "page_hidden" (the page is hidden: a change over many pages
        leaves it as it is).
        -> {"pages": [{"page", "lines", "step": id | None}], "lines", "skipped", "lettering": "done" | "queued" |
        "none", "names", "glossary"} (`step` None: the page had no history yet, the change is part of its base, or its
        lines are translated again first: the model's step follows); of an "edit" also "queued" = the lines sent to the
        translator model."""
        if what not in MANY_WHAT:
            raise ValueError("what: replace or names")   # (or "edit")
        plan = _many_shape(pages, what)
        return self._edit_pages(jid, plan, who, what, names, sync)

    @saved_pages.kept(saved_pages.named)
    def _edit_pages(self, jid, plan, who, what, names=None, sync=None):
        """edit_many with its checked `plan` (_many_shape's answer)."""
        who = who if who in ("user", "agent") else "user"
        held = names_mod.stored(self.read(jid))   # the project exists (raises otherwise)
        if names is not None:
            sets, done = names_mod.check(names, held)
            names = {"set": sets, "done": done} if sets or done else None   # an empty part = left out
        if not plan and names is None:
            raise ValueError("give pages (the lines to change) or names (changes to the proper nouns)")
        known = set(self.pages(jid))
        if any(item["page"] not in known for item in plan):
            raise ValueError("no such page in this project")
        if not plan:
            return self._many_answer(self._names_apply(jid, names, who), [], [], "none")
        h = self.hist(jid)
        with self._page_job(jid, [item["page"] for item in plan]):
            job = self.read(jid)
            opts = job.get("options") or {}
            # every line named exists, before anything is written (a page that waits for its 🈂 / 🔎, or was never
            # translated, has no lines to check: its lines are skipped below; a line file written for it now would
            # make the run skip the page)
            waits, hides = set(), _hidden_of(job)
            for item in plan:
                page = item["page"]
                if page in hides:
                    continue
                pend = self._pending(jid, page, job, {})
                if (pend and not self._model_done(jid, page, pend)) or self._step_waits(h, page) \
                        or not isinstance(_read(self.path(jid, "trans", page + ".json")), dict):
                    waits.add(page)
                    continue
                have = {str(u.get("id")) for u in (_read(self.path(jid, "layout", page + ".json")) or {}).get("units", [])}
                for u in item["units"]:
                    if u["id"] not in have:
                        raise ValueError(f"no line {u['id']} on this page")
                self._many_read(jid, item, who, opts, what)   # (every page through the edit's checks before the first write)
            if names is not None:
                self._names_apply(jid, names, who)   # (its own limits are checked before it writes)
            done_pages, skipped = [], []
            asked, erase = {}, []   # {page: its lines for the translator model}, the pages to erase again
            both = set()            # the pages with lines for the translator and other changes
            edited = {}             # {page: its lines changed}
            try:
                for item in plan:
                    page = item["page"]
                    if page in waits or page in hides:
                        why = "page_hidden" if page in hides else "page_waiting"
                        skipped += [{"page": page, "line": int(u["id"]), "why": why} for u in item["units"]]
                        continue
                    ed, n, step, skip, own = self._many_page(h, jid, item, who, what, opts)
                    skipped += skip
                    if ed is not None:
                        done_pages.append({"page": page, "lines": n, "step": step})
                        edited[page] = ed.edited
                        if ed.lines:
                            asked[page] = ed.lines
                            if own:
                                both.add(page)
                        if ed.erase or not ed.lines and self._erase_owed(jid, page):
                            erase.append(page)
            finally:
                # noted before the lettering starts, and also when a later page could not be written (a full disk): a
                # restart or a failure in the middle leaves pages whose picture shows the text before, and these
                # entries make the next run letter them
                changed = [d["page"] for d in done_pages]
                if changed:
                    redo = [r for r in self.read(jid).get("redo") or []
                            if not (isinstance(r, dict) and (r.get("what") == "letter" and r.get("page") in changed
                                                             or r.get("what") == "line" and r.get("page") in asked))]
                    # (a page with both: "letter" too, so that its other changes are lettered also when its lines do not come)
                    self._set(jid, redo=redo + [{"page": p, "what": "line"} for p in changed if p in asked]
                              + [{"page": p, "what": "letter"} for p in changed if p not in asked or p in both])
            lettering = "none"
            if changed:
                # a project the person stopped, or one that failed, is lettered here whatever the page count: joining
                # the queue would set its whole run going again (the model asked, the stop undone, the error cleared)
                held = job.get("state") in ("stopped", "failed")
                if not asked and (sync is True or held or (sync is None and len(changed) <= SYNC_PAGES)):
                    self._letter_now(jid, changed, h, erase, edited)
                    lettering = "done"
                else:   # (lines for the translator model: the run, whatever the project's state, as after _edit)
                    if erase:
                        self._letter_now(jid, [], h, erase)
                        if jid in self.queue:
                            self._set(jid, state="queued", progress=None, note="")
                    self.resume(jid)
                    lettering = "queued"
        return {**self._many_answer(self.read(jid), done_pages, skipped, lettering),
                **({"queued": sum(asked.values())} if what == "edit" else {})}

    @saved_pages.kept(saved_pages.named)
    def letter(self, jid, pages, who="agent", sync=None, svg_ok=None):
        """🤖 Lines lettered by the user's AI agent: their own lettering and / or a new translation, over
        one or many pages, one history step per page, then lettered. transapp/letter_write.letter has the contract."""
        return letter_write.letter(self, jid, pages, who=who, sync=sync, svg_ok=svg_ok)

    @staticmethod
    def _many_answer(job, pages, skipped, lettering):
        return {"pages": pages, "lines": sum(p["lines"] for p in pages), "skipped": skipped, "lettering": lettering,
                "names": names_mod.layer(job.get("names")), "glossary": job.get("glossary") or {}}

    def _names_apply(self, jid, changes, who):
        """The names part of a multi-page edit into job.json (names.apply; refused = nothing written). Also while the
        project runs: the run reads job.json again after every page (_translate). -> job.json."""
        with self.edit_lock:
            job = self.read(jid)
            names_mod.apply(job, changes, who, running=self.current == jid)
            job["updated"] = time.time()
            self._write(jid, job)
        self.notify("project", {"id": jid, "state": job.get("state"), "progress": job.get("progress"),
                                "note": job.get("note", ""), "error": job.get("error", "")})
        return job

    def _many_read(self, jid, item, who, opts, what="replace"):
        """One page of a multi-page edit, checked and laid over its lines in memory (nothing is written): a text change by
        the rules of edit_many, a line with other fields and the page's frames by the one-page edit's (_edit_read).
        -> (_edit_read's namespace, or None when the page stays as it is; {line: its entry before}; the lines changed;
        the skipped lines)."""
        page = item["page"]
        lay0 = _read(self.path(jid, "layout", page + ".json")) or {}
        tr0 = _read(self.path(jid, "trans", page + ".json")) or {"units": {}, "names": {}}
        tr0.setdefault("units", {})
        lunits = {str(u.get("id")): u for u in lay0.get("units", [])}
        tr = copy.deepcopy(tr0)
        changed, skipped, old, full = set(), [], {}, []
        for u in item["units"]:
            k, new, was = u["id"], u.get("tr"), u.get("was")
            e = tr["units"].get(k)
            if not isinstance(e, dict):
                e = {"src": lunits[k].get("src", ""), "tr": ""}
            old[k] = dict(e)   # ☑ the line before, for a marked line's "Undo this change"
            stored = translate.strip_tag(translate.tr_of(e))   # the line as the project detail gives it
            if not set(u) <= set(MANY_TEXT):   # a line of an "edit" with other fields than its text
                if was is not None and was != stored:
                    skipped.append({"page": page, "line": int(k), "why": "changed"})
                else:
                    full.append({x: v for x, v in u.items() if x != "was"})
                continue
            if e.get("keep", translate.keep_default(lunits[k], opts)):
                why = "kept"
            elif e.get("redo"):
                why = "waiting"
            elif was is not None and was != stored:
                why = "changed"
            elif new == stored:
                why = "same"
            else:
                letter_write.new_text(e)
                e["tr"] = new
                e.pop("ko", None)
                if what == "edit":   # written anew, as on one page (_edit_read): the marks were about the text before.
                    e.pop("faults", None)   # (find and replace, a name change: the rest of the line is as it was)
                tr["units"][k] = e
                changed.add(k)
                continue
            skipped.append({"page": page, "line": int(k), "why": why})
        if full or "panels" in item:
            ed = self._edit_read(jid, page, full, item.get("panels", _KEEP), who=who, tr=tr)
            asked = {u["id"] for u in full if u.get("retranslate") and (ed.tr["units"].get(u["id"]) or {}).get("redo")}
            diff = _lines_changed(lay0, tr0, ed.lay, ed.tr, opts)
            for u in full:
                if u["id"] in diff or u["id"] in asked:
                    changed.add(u["id"])
                else:
                    skipped.append({"page": page, "line": int(u["id"]), "why": "same"})
            if not changed and ed.lay == lay0:
                ed = None
        else:
            ed = types.SimpleNamespace(page=page, lay=lay0, tr=tr, opts=opts, lines=0, gone=set(), blocks=set(),
                                       looks_dropped=0, unwaited=False, erase=False, layout=False) if changed else None
        if ed is not None:
            _page_holds(ed.lay, ed.tr, lay0, tr0)
            ed.edited = _lines_edited(lay0, tr0, ed.lay, ed.tr, opts)
        return ed, old, len(changed), skipped

    def _many_page(self, h, jid, item, who, what, opts):
        """One page of a multi-page edit: its lines written and one history step recorded.
        -> (_edit_read's namespace, or None when nothing was written; lines changed; the step's id or None; the skipped
        lines; did the page's text or frames change now, beside lines only marked for the translator)."""
        page = item["page"]
        with h.lock(page):
            self._hist_base(h, page)
            self._hist_catch_up(h, jid, page, self.read(jid))
            if what == "edit":   # (only such an edit can make the page erase differently)
                self._erased_hold(jid, page)
            before = h.text_state(page) if what == "edit" else None
            ed, old, n, skipped = self._many_read(jid, item, who, opts, what)
            step = kind = None
            if ed is not None:
                self._edit_write(jid, ed)
                kind = (what, n) if what != "edit" else _edit_kind(before, h.text_state(page))
                if kind:   # (none: only lines to translate again; the model's step follows when they are in)
                    step = self._hist_record(h, page, who, kind[0], ["text"], kind[1])
                if who == "agent":   # ☑ the marked lines among those the agent changed are done
                    self._marks_agent(jid, page, list(old), old)
            return ed, n, (step or {}).get("id"), skipped, bool(kind)

    def _letter_now(self, jid, pages, h, erase=(), edited=None):
        """Letter the changed pages of a multi-page edit inside the request: one worker process for all of them; the pages
        `erase` are erased again first (one process too). No `pages`: erased only, the run letters them. `edited`: _worker."""
        before = self.read(jid).get("state")
        try:
            if erase:
                self._erase_again(jid, list(erase))
            if not pages:
                return
            self._worker(jid, "typeset", pages, "lettering", later=True, edited=edited)
        except Exception as e:
            # the project must not stay "lettering"; the pages keep their pictures (they show the text before) and
            # their "letter" entries, so the run that is waiting, or ▶ Continue, letters them
            if jid in self.queue:
                self._set(jid, state="queued", progress=None, note="")
            else:
                self._set(jid, state="failed", progress=None, note="", error=f"lettering again: {_plain_error(e)}")
            raise
        for p in pages:
            self._page_faults(jid, p)
            self._hist_base(h, p)   # a page lettered here for the first time: this is its base
        more = self._lettered(jid, pages)   # (🤖 / ✍ an awaiting project stays awaiting: who.rest_fields)
        self._set(jid, **who_mod.rest_fields(self, jid, before, more.get("redo")), progress=None, note="", **more)

    @saved_pages.kept(lambda page, *a, **k: page if isinstance(page, list) else [page])
    def redo(self, jid, page, what):
        """🈂 translate this page again / 🔎 read it again (then the later stages), as a background job. The page joins the
        end of the project queue. A project that is already waiting in the queue takes more pages; only
        the project being worked on right now refuses, and so does a project one of whose pages a request erases or
        letters right now (↶ ↷, 💾 Apply: its files would go under that work). The pages being redone are kept in
        job["redo"] until it is done.
        `page` may be a list of pages (each once, at most MANY_PAGES): every one is checked before the first one's files
        go, a hidden page of the list stays as it is, and one run does them all. A page that fails there ends the run,
        as with one page (▶ Continue goes on with what is missing). No run works on a hidden page: a redo of hidden pages
        only, one page or a list, is refused with every file in its place. "translate" leaves a lettered page with nothing
        to translate as it is in the same way (translate.nothing_to_ask)."""
        if what not in ("translate", "read"):
            raise ValueError("unknown redo")
        have, asked = self.pages(jid), [page]
        if isinstance(page, list):
            asked = page
            if not 1 <= len(page) <= MANY_PAGES or not all(isinstance(p, str) for p in page) or len(set(page)) != len(page):
                raise ValueError(f"pages: a list of 1 to {MANY_PAGES} page names, each once")
            if any(p not in have for p in page):
                raise ValueError("no such page in this project")
        elif not isinstance(page, str) or page not in have:
            raise ValueError("no such page in this project")
        job = self.read(jid)
        hidden = _hidden_of(job)
        pages = [p for p in have if p in asked and p not in hidden]
        if not pages:
            raise ValueError("pages: every one of them is hidden")
        if what == "translate":
            src = (job.get("options") or {}).get("src")
            pages = [p for p in pages if not (os.path.isfile(self.path(jid, "out", p + ".png"))
                                              and translate.nothing_to_ask(_read(self.path(jid, "layout", p + ".json")), src))]
            if not pages:
                raise ValueError("nothing to translate: no original text on " + ("these pages" if len(asked) > 1 else "this page"))
        h = self.hist(jid)
        with self._page_job(jid, pages):
            gone = False
            try:
                for p in pages:
                    with h.lock(p):
                        self._redo(jid, p, what, h, start=False)
                    gone = True
            finally:   # (one start for all; also when a page could not be taken: the files of those before it are gone)
                if gone:
                    self.resume(jid)   # (nothing to do for a project in the queue already)

    def _redo(self, jid, page, what, h, start=True):
        # always under _page_job; start=False: the caller redoes several pages and starts the run itself once at the end
        # (redo, who.set_who)
        # (the lines before the layout: old lines beside a new reading would pass for its own)
        drop = {"translate": ("trans", "out"), "read": ("trans", "layout", "out")}[what]
        # ↶ the files go at once: a page without a history keeps what it was as its base, and text with no step for it
        # (the model's finished part of an earlier run) becomes one first
        self._hist_base(h, page)
        self._hist_catch_up(h, jid, page, self.read(jid))
        self._erased_hold(jid, page)
        with self.cv:
            # (the caller holds _page_job: a queued project the loop takes from now on waits for it before its run begins,
            # _run_one, so its files may still go)
            queued = jid in self.queue or self.current == jid
            if not queued and self.read(jid).get("state") in STATES_ACTIVE:
                raise ValueError(NOT_NOW)
            if what == "read":   # (first: two readings can number their lines alike, and then the old one's would fit)
                self._erased_gone(jid, page)
            for d in drop:
                for f in (page + ".json", page + ".png", page + "_fit.json"):
                    try:
                        os.remove(self.path(jid, d, f))
                    except OSError:
                        pass
            # its leftover answer was about the picture that just went: never checked until the page is lettered again
            # (its rev kept, so the next answer counts past it)
            leftover.clear(self.path(jid), page)
            old_list = self.read(jid).get("redo") or []
            redo = [r for r in old_list if r.get("page") != page]
            old = next((r for r in old_list if r.get("page") == page and r.get("what") in ("read", "translate")), None)
            redo.append({"page": page, "what": "read" if what == "read" or (old or {}).get("what") == "read" else "translate"})
            self._set(jid, redo=redo)
            if not queued and start:
                self.resume(jid)

    @saved_pages.kept(lambda page, *a, **k: [] if k.get("dry") else [page])
    def addbox(self, jid, page, box, src=None, tr=None, kind=None, who="user", dry=False, only=None):
        """➕ Add a text box the reader missed (SPEC_AddTextBox): the person draws a rectangle over lettering the reading
        left as drawing, and it becomes a normal line of the page.

        `box` = [x0, y0, x1, y1] in page pixels (the line's text frame, like a hand-set 💾 box). `src` / `tr` are what the
        person typed; a blank one is filled from the box's crop — `src` by the project's own reader, `tr` by the
        translator with the page's other lines as context (as 🈂 one line) — and that work follows the page queue rules:
        the project joins the queue and the box is lettered when it comes back (-> queued True).

        Only letters are erased, never the drawing: the box is looked at first, before anything is written
        (worker/boxes.py), its letters go from the box's part of the erased page (the rest of the page is not erased
        again), and the line is lettered in it, as 💾 Apply does. An original text, typed or read there, says that there are
        letters in the box (worker/boxes.box_ink); without one only what the line finder is sure of goes. In a box without
        letters nothing is erased: the line is lettered over the picture, with its outline.

        The line is a normal unit with `hand: True` and one block of its own, so Edit, 🔍 find and replace, the names
        list, the exports and the leftover check treat it like any other; its history is one step (`addbox`), and ↶ Undo
        removes it and puts the erased pixels back. `{"remove": true}` on it in 💾 Apply does the same at that point of
        the history.

        `kind` = "text" (default) or "sfx": a sound effect stays as drawn while the project's 🔊 is off, exactly as a
        found one does.

        `dry` = a preview, for the dialog to show what the box will say before the person commits it: what a blank `src` /
        `tr` would be filled with is looked up (the same reader, the same translator, the same page context) and returned,
        and NOTHING is written — no block, no unit, no trans line, no mask label, no history step, no erase, no lettering.
        The box is still checked, so a preview cannot promise a box that would be refused. `only` = "src": the reading alone (the
        dialog shows it as soon as it is there, and asks for its translation with a second preview).
        -> {"unit", "queued", "letters": whether letters were found in the box to erase, or the page's erase had taken them there
        already} or, with `dry`, {"src", "tr"}: the texts as they would be ("" where none could be had).
        The same box again (same frame and kind, the same source and translation where given: a retry whose first call
        wrote the line but lost its answer) adds nothing: -> {"unit": that line, "queued", "existing": True}.

        Refused: ValueError for a page not read yet, a box that is not four numbers inside the page with x0 < x1, y0 < y1
        and at least 8 x 8 px, or `src` / `tr` over 2000 characters; PageWaiting (409 page_waiting) for a page whose 🈂 /
        🔎 has not brought its lines — a preview too; PageRefused no_page (404) for a page the project does not list, as
        `_known_page` decides for hide / show; Busy (409) while the project is being worked on."""
        if self.current == jid:                     # F3: 409 busy on the route, as 💾 / 🈂 answer it
            raise Busy(NOT_NOW)
        # F2: the app's own page rule — the listed name, never the request's string (404 no_page, as hide / show do)
        page = self._known_page(jid, page)
        job = self.read(jid)
        lp = self.path(jid, "layout", page + ".json")
        lay = _read(lp)
        if not lay or not lay.get("w") or not lay.get("h"):
            raise ValueError("this page has not been read yet: a box cannot be added to it")
        b, kind = self._box_asked(lay, box, kind)
        src, tr = str(src or "").strip(), str(tr or "").strip()
        for name, v in (("src", src), ("tr", tr)):
            if len(v) > TR_MAX:
                raise ValueError(f"{name}: the text is longer than {TR_MAX} characters")
        who = who if who in ("user", "agent") else "user"
        # F1: a page whose re-translate / re-read has not brought its lines is refused here too (409 page_waiting on the
        # route). Without it the preview would be translated against lines that are about to be replaced, the person
        # would accept it, and the committed text would be that stale translation. Read only: no _page_job, no lock.
        pend = self._pending(jid, page, job, {})   # ("read" / "translate" only: the empty map rules the "line" case out)
        if pend and not self._model_done(jid, page, pend) or self._step_waits(self.hist(jid), page):
            raise PageWaiting(PAGE_WAITS)
        if dry:
            return self._addbox_preview(jid, page, b, src, tr, kind, only)
        # a blank source needs a reader that takes pictures; refused HERE, before the first
        # write (block, unit, trans line, mask label, the clean page), as the docstring promises - not after them
        if not (src or tr) and not (self.llm.vision and (job.get("options") or {}).get("picture", True)):
            raise ValueError("this box has no text and this project's translator model takes no pictures: "
                             "type what the box says")
        h = self.hist(jid)
        with self._page_job(jid, [page]), h.lock(page):
            job = self.read(jid)
            pend = self._pending(jid, page, job, {})
            if pend and not self._model_done(jid, page, pend) or self._step_waits(h, page):
                raise PageWaiting(PAGE_WAITS)
            self._hist_base(h, page)
            self._hist_catch_up(h, jid, page, job)
            self._erased_hold(jid, page)
            lay = _read(lp) or {}
            # The same box again (a retry: the first call wrote the line, then its answer was lost — the client gave up
            # while the page was erased and lettered, or was told busy meanwhile): the line it made is the answer, and
            # nothing is written or lettered again (the first call letters it). Same = a box a person added with the
            # same frame and kind, the same source (or none given) and the same translation (or none given).
            old = self._addbox_same(jid, page, lay, b, src, tr, kind)
            if old is not None:
                return old
            # an erased page another state left (_erase_owed) is put right first: the look at the box sees the erased
            # page, and the box's part is put into it
            if os.path.isfile(self.path(jid, "clean", page + ".png")) and self._erase_owed(jid, page):
                try:
                    self._erase_again(jid, [page])
                except BaseException:
                    self._state_back(jid, job)
                    raise
            # One block and one unit of its own: the eraser, the letterer and the layout work per block, and the mask
            # label map is keyed by block id, so a hand box must own an id nothing else uses (the reader's are 1..n).
            blocks, units = lay.setdefault("blocks", []), lay.setdefault("units", [])
            if len(units) >= MANY_UNITS:   # (as many lines as one edit of a page takes)
                raise ValueError("box: no line number left for another text box on this page")
            lines = ((_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}).values()
            room = {"src": checks.PAGE_LETTERS - max(checks.page_letters(blocks, "src"), checks.page_letters(units, "src")),
                    "tr": checks.PAGE_LETTERS - checks.page_letters(lines, "tr")}   # (what the page may hold: _page_holds)
            for name, v in (("src", src), ("tr", tr)):
                if len(v) > room[name]:
                    raise ValueError(f"{name}: the text is longer than {max(0, room[name])} characters")
            bid = max([int(x.get("id") or 0) for x in blocks] or [0]) + 1
            uid = max([int(u.get("id") or 0) for u in units] or [0]) + 1
            vertical = bool((b[3] - b[1]) > 1.6 * (b[2] - b[0]))   # a tall box: a vertical source, as the reader judges one
            block = {"id": bid, "kind": kind, "bbox": [float(v) for v in b], "score": 1.0, "bubble": None,
                     "vertical": vertical, "src": src, "hand": True}
            unit = {"id": uid, "blocks": [bid], "bubble": None, "kind": kind, "bbox": [float(v) for v in b],
                    "src": src, "vertical": vertical, "low": False, "hand": True}
            state0, ahead = job.get("state"), None
            stays = translate.keep_default(unit, job.get("options") or {})
            try:
                # its letters are looked up BEFORE the first write: the page's part without them comes back with the answer
                # … and so is a blank source read from the box's crop. The read can end in Stop (Stopped), a model fault
                # (RuntimeError) or a child fault; each of them now leaves the page as it was. _read_crop writes nothing;
                # the block exists only in this call until the writes below. With both texts blank it is read whatever the
                # look finds: beside the look, not after it. A typed translation needs no reading: it is asked for only where
                # the look cannot tell letters from drawing (words read there tell), and the original stays blank else.
                # What the preview has read there already, or is reading, is taken (_box_words).
                lang, look, read = pair(job.get("options"))[0], self.ahead, ""
                if look is not None and look.key != self._box_key(jid, page, b, kind, not stays):
                    look = None
                if not (src or tr):
                    ahead = self._box_words(look, jid, page, block, lang)
                try:
                    found = self._box_look(jid, page, b, kind, src, not stays, reads=bool(ahead))
                finally:
                    if ahead:
                        ahead.end()
                if ahead or not src and found.get("maybe"):
                    if not (self.llm.vision and (job.get("options") or {}).get("picture", True)):
                        raise ValueError("this box has no text and this project's translator model takes no pictures: "
                                         "type what the box says")
                    read = src = (ahead or self._box_words(look, jid, page, block, lang)).result()
                    src = block["src"] = unit["src"] = src if len(src) <= room["src"] else ""
                elif look:
                    read = look.read()
                if read and _box_bare(found) and not found.get("near"):   # (letters stand there and were not found)
                    found = self._box_look(jid, page, b, kind, read, not stays, near=True)
                if src or tr and found.get("letters"):   # (words for the box say that it holds letters: the look's answer for that)
                    found = found.get("words") or found
            except BaseException:
                self._state_back(jid, job)
                raise
            if found.get("letters"):   # (the block is where the letters are, for every later erase; the unit is the frame)
                block["bbox"], block["bubble"] = [float(v) for v in found["bbox"]], found.get("bubble")
            elif not found.get("gone"):
                unit["no_letters"] = True   # (nothing is erased there: the line stands over the picture as it came)
            blocks.append(block)
            units.append(unit)
            trp = self.path(jid, "trans", page + ".json")
            mp = self.path(jid, "masks", page + "_text.png")
            # the files this step writes, as they were: anything that fails after the first write puts them back, so a
            # refused or failed box never leaves a line without a history step (which Undo could not take away)
            before = {}
            for f in (lp, trp, mp):
                try:
                    with open(f, "rb") as fh:
                        before[f] = fh.read()
                except OSError:
                    before[f] = None
            try:
                # the box's letters join the page's text mask, whose labels the eraser's mask is cut from: before the box is
                # in the layout (should the app end between the two, a label without its box is no harm, but a box without
                # its label would never be erased: its old letters would stand under the new ones)
                self._box_letters(jid, page, bid, found)
                _write(lp, lay)
                # the box is the line's frame: the letterer sets the letters inside exactly it (worker typeset.user_box)
                trd = _read(trp) or {"units": {}, "names": {}}
                trd.setdefault("units", {})
                trd["units"][str(uid)] = {"src": src, "tr": tr, "box": list(b)}
                # the translator owes this box a line: asked for it alone, as 🈂 one line is (the page's rest as
                # context). The mark is what _translate_lines reads, so the queue entry and the mark must agree.
                asked = bool(src and not tr)
                if asked:
                    trd["units"][str(uid)]["redo"] = True
                _write(trp, trd)
                # strict, so a history that cannot be written (full disk, read-only folder,
                # damaged history) fails the box and the put-back below drops the line, instead of a success Undo can't undo
                self._hist_record(h, page, who, "addbox", ["text"], 1, masks=True, strict=True)
            except BaseException:
                for f, data in before.items():
                    try:
                        if data is None:
                            if os.path.exists(f):
                                os.remove(f)
                        else:
                            with open(f + ".undo", "wb") as fh:
                                fh.write(data)
                            os.replace(f + ".undo", f)
                    except OSError as e:
                        self.log(f"[transapp] page {page}: a failed added box could not be fully taken back: {e}")
                self._state_back(jid, job)
                raise

            # the box's letters go from the erased page: its part of it, already erased. A page that has no erased page yet
            # is erased as a whole, by the run below or here
            whole = False
            try:
                whole = not stays and not self._box_erased(jid, page, uid, found)
            except Exception as e:   # (a full disk, a damaged file: the line is there, the page is erased from its source)
                self.log(f"[transapp] page {page}: the added box's part could not be put in: {_plain_error(e)}")
                whole = True
            if whole:
                self._erased_gone(jid, page)
        letters = bool(found.get("letters") or found.get("gone"))
        if asked:
            # the translator owes this box a line: the same queue entry a marked line uses, so its rules (and its
            # history step) are exactly those. Its run letters the page.
            with self.cv:
                job = self.read(jid)
                redo = [r for r in (job.get("redo") or []) if not (r.get("page") == page and r.get("what") == "line")]
                redo.append({"page": page, "what": "line"})
                self._set(jid, redo=redo)
                if jid not in self.queue and self.current != jid:
                    self._set(jid, state="queued", error="", note="")
                    self.queue.append(jid)
                    self.cv.notify_all()
                elif self.current != jid:   # (it waits already: the look's own state goes)
                    self._set(jid, state="queued", progress=None, note="")
            return {"unit": uid, "queued": True, "letters": letters}

        try:
            if whole or self._erase_owed(jid, page):
                self._erase_again(jid, [page])
            self._worker(jid, "typeset", [page], "lettering", later=True, edited={page: [str(uid)]})
        except Exception as e:
            self._page_failed(jid, page, e)
            raise
        self._page_faults(jid, page)
        more = self._lettered(jid, [page])   # (🤖 / ✍ an awaiting project stays awaiting: who.rest_fields)
        self._set(jid, **who_mod.rest_fields(self, jid, state0, more.get("redo")), progress=None, note="", **more)
        return {"unit": uid, "queued": False, "letters": letters}

    @staticmethod
    def _box_asked(lay, box, kind):
        """The box a person drew on a page and its kind, checked. -> (box, kind); ValueError with the plain sentence."""
        # The box's own size is checked before frame_box widens a thin one to its MIN_SIDE: a person's 5 px slip is
        # refused here (the spec's 8 x 8 floor), not silently grown into a box they did not draw.
        raw = box if isinstance(box, (list, tuple)) and len(box) == 4 else None
        try:
            small = raw is not None and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                                            for v in raw) and \
                ((raw[2] - raw[0]) < ADD_MIN or (raw[3] - raw[1]) < ADD_MIN)
        except (OverflowError, ValueError):
            small = True
        b = frame_box(box, lay["w"], lay["h"])
        if b is None or small:
            raise ValueError(f"box: four numbers inside the page (x0 < x1, y0 < y1) at least {ADD_MIN} x {ADD_MIN} px")
        kind = kind or "text"
        if kind not in ADD_KINDS:
            raise ValueError('kind: "text" or "sfx"')
        return b, kind

    def box_ahead(self, jid, page, box, kind=None):
        """➕ A box is drawn and its card is open: the look at it (_box_look, the longest part of adding it) is made now, so that
        Add finds it done, and the card can say whether there are letters. Nothing is written and the project's state does
        not change. One look at a time, the newest; none while a project runs (the card and the processor are its). It
        counts for exactly this box on the page as it is now (_box_key). Refused as addbox refuses the page and the box.
        -> {"letters": True, False, or None when that is not known (no look now, another box was drawn meanwhile, a look
        that failed, something that could be letters), "gone": True where the page's erase has taken them already}."""
        return self._box_told(self._box_ahead(jid, page, box, kind))

    @staticmethod
    def _box_told(look):
        """What a look ahead (a _BoxAhead, or None) found, waited for, as box_ahead answers it."""
        ans = look and look.answer(lambda: None) or {"maybe": True}
        return {"letters": None if ans.get("maybe") else bool(ans.get("letters")), **({"gone": True} if ans.get("gone") else {})}

    def _box_ahead(self, jid, page, box, kind=None):
        """box_ahead's look, begun (or the one on its way for the same box). -> the _BoxAhead, or None: no look now."""
        page = self._known_page(jid, page)
        lay = _read(self.path(jid, "layout", page + ".json"))
        if not lay or not lay.get("w") or not lay.get("h"):
            raise ValueError("this page has not been read yet: a box cannot be added to it")
        b, kind = self._box_asked(lay, box, kind)
        stays = translate.keep_default({"kind": kind}, self.read(jid).get("options") or {})
        key = self._box_key(jid, page, b, kind, not stays)
        with self.cv:
            if self.closed or self.current is not None or self.queue:
                return None
            old = self.ahead
            same = old is not None and old.key == key and not old.failed()
            reads = self.llm.vision and (self.read(jid).get("options") or {}).get("picture", True)   # (the page asks for it now)
            new = old if same else _BoxAhead(self, jid, page, key, self._box_ask(b, kind, "", not stays, reads=reads))
            self.ahead = new
        if not same:
            if old is not None:
                old.end()
            new.start()
        return new

    def _box_key(self, jid, page, box, kind, erase):
        """What a look at a box depends on: the box, and the page's files the look reads, as they are."""
        files = []
        for d, end in (("clean", ".png"), ("masks", "_text.png"), ("masks", "_bubbles.png"), ("layout", ".json"), ("trans", ".json")):
            try:
                st = os.stat(self.path(jid, d, page + end))
                files.append((st.st_mtime_ns, st.st_size))
            except OSError:
                files.append(None)
        return jid, page, tuple(float(v) for v in box), kind, bool(erase), tuple(files)

    def _box_ask(self, box, kind, src, erase, near=False, reads=False):
        """The question to worker/boxes.look. `near`: the reader found `src` there, so where no letters are found the box is looked
        at again a few px beside. `card`: it may use what is free on the graphics card: not beside a run, and not
        where the box is read beside it (`reads`) by a translator model that is still to load on an exclusive card, or loading:
        that load would wait until the look has left the card (_side_turn). Only a box as small as the processor takes at full
        size (BOX_SMALL) stays off the card for it: the picture is the same."""
        due = reads and (self._load_ahead() or bool(getattr(self.gate, "exclusive", False) and getattr(self.llm, "loading", False)))
        small = max(box[2] - box[0], box[3] - box[1]) <= BOX_SMALL
        return {"box": [float(v) for v in box], "kind": kind, "vertical": bool((box[3] - box[1]) > 1.6 * (box[2] - box[0])), "src": src,
                "erase": bool(erase), "card": self.current is None and not (due and small), "near": bool(near)}

    def _ask_turn(self, req, check):
        """A worker that is asked one thing: its turn on the graphics card (_side_turn), or none when it stays off the card."""
        return self._side_turn(check) if req.get("card", True) else contextlib.nullcontext()

    def _addbox_same(self, jid, page, lay, b, src, tr, kind):
        """The line an earlier ➕ of exactly this box made (see addbox), or None. -> {"unit", "queued": whether it is
        not finished yet (it waits for its translation, or the page is still to be erased again / being lettered: the
        first call is at it), "existing": True}."""
        frame = [float(v) for v in b]
        units = (_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}
        for u in reversed(lay.get("units") or []):
            if not (u.get("hand") and u.get("bbox") == frame and (u.get("kind") or "text") == kind):
                continue
            e = units.get(str(u.get("id"))) or {}
            if src and u.get("src") != src:
                continue
            if tr and translate.strip_tag(translate.tr_of(e)) != translate.strip_tag(tr):
                continue
            busy = not os.path.isfile(self.path(jid, "clean", page + ".png")) \
                or self.read(jid).get("state") in ("queued", "reading", "erasing", "translating", "lettering")
            return {"unit": u["id"], "queued": bool(e.get("redo")) or busy, "existing": True}
        return None

    def _jpg_into(self, z, jid, page, wait=None, gone=None):
        """The finished page as `<page>.jpg` into the open archive z, its 🎨 drawing in it as in the .cbz -> True; False =
        the page has a side a JPG cannot have (draw.JPG_SIDE): nothing was written. Decoded holding a place at the picture
        gate, as a flattened page is."""
        size = draw.page_size(self.path(jid), page)
        if not size or max(size) > draw.JPG_SIDE:
            return False

        def into():
            return z.open(_cbz_entry(f"{page}.jpg"), "w")
        if self.drawings and draw.rev(self.path(jid), page) and draw.export_page(
                self.path(jid), page, wait, into=into, gone=gone, save=draw.save_jpg):
            return True
        with picture_gate.held(wait, gone):
            try:
                canvas = draw.page_canvas(self.path(jid, "out", page + ".png"))
            except (OSError, ValueError):
                return False   # (a damaged picture: handed out as it is, as the .cbz does)
            try:
                with into() as f:
                    draw.save_jpg(canvas, f)
            finally:
                canvas.close()
        return True

    def write_cbz(self, jid, f, wait=None, gone=None, ext=".cbz", comic=True, jpg=None):
        """The finished pages as a .cbz, written into f (a file open for writing that can seek) -> its file name
        "<title>_<dst>.cbz". A hidden page is never in it (visible_pages). A page with a 🎨 drawing goes in flattened
        (the stored out/<page>.png is not changed);
        layers of an older page size are left out. A flattened page is written straight into its entry (never whole in
        memory as PNG), holding a place at the server's picture gate (`picture_gate`): wait = seconds a request waits
        for it (picture_gate.Busy after that), None = as long as it takes. gone = a function that is true once the
        download's client went away: the build stops with picture_gate.Gone before the next page and while it waits for
        a place. The entries are the ones ZipFile.writestr makes (stored, dated now, rw-------), so the archive is byte
        for byte the one built in memory before. ext = the file name's ending: ".zip" for "pages as pictures" (the
        download's what=pages), the very same entries under a name any unzip tool takes.

        comic = is this a comic archive? Only then is ComicInfo.xml added — a `.cbz` a comic reader opens (Manga =
        YesAndRightToLeft for a right-to-left project, PageCount, LanguageISO; comicinfo.comicinfo_xml), never the
        pages `.zip`, which is a bag of pictures and not a comic archive. The caller says which it is instead of the
        ending being guessed, so a `.cbz` under another name keeps its metadata and a `.zip` can never gain it.

        PageCount is the number of PICTURES IN THE ARCHIVE, counted as they are written — not the project's pages on
        disk: a page with no finished picture is left out (the loop skips it), and a count of the project's pages would
        call an empty .cbz a two-page comic. A project with no finished page writes the empty archive it always wrote
        (the entries loop writes none and no ComicInfo is written: comicinfo_xml refuses a page count of 0, and an
        empty archive has nothing for a reader to read anyway).

        jpg = a list: every page goes in as `<page>.jpg` instead (the download's what=jpg); a page that cannot (_jpg_into)
        goes in as the PNG it is, and its name is added to the list."""
        job = self.read(jid)
        with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) as z:
            written = 0   # the pictures actually in the archive (the ComicInfo page count)
            for p in self.visible_pages(jid, job):
                if gone is not None and gone():
                    raise picture_gate.Gone()
                path = self.path(jid, "out", p + ".png")
                if not os.path.isfile(path):
                    continue
                if jpg is not None:
                    if self._jpg_into(z, jid, p, wait, gone):
                        written += 1
                        continue
                    jpg.append(p)
                name = f"{p}.png"
                if self.drawings and draw.rev(self.path(jid), p) and draw.export_page(
                        self.path(jid), p, wait, into=lambda name=name: z.open(_cbz_entry(name), "w"), gone=gone):
                    written += 1
                    continue
                z.write(path, name)
                written += 1
            # ComicInfo.xml: the reading direction and the language a comic reader needs (`Manga=YesAndRightToLeft` for a
            # manga project). Written from what the project already says — the pictures in the archive, its reader
            # direction and its target language — never a path, a user name, a host or the machine's date
            # (comicinfo.comicinfo_xml). Only for a comic archive, and only when it holds a picture.
            if comic and written:
                info = comicinfo.comicinfo_xml(written, _reads_rtl(job), pair(job.get("options"))[1])
                z.writestr(_cbz_entry("ComicInfo.xml"), info.encode("utf-8"))
        return _slug(job.get("title") or jid, 60) + "_" + pair(job.get("options"))[1] + ext

    def write_pdf(self, jid, f, wait=None, gone=None):
        """The finished pages as a lossless PDF, written into f (a file open for writing) -> its file name
        "<title>_<dst>.pdf".

        Translated pages only, in the project's order, a hidden page never in it (visible_pages), and a page with a 🎨
        drawing flattened exactly as the .cbz has it — the three exports of one project hold the same pages in the same
        order. One PDF page a picture, the picture's own pixels (pdfout.write_pdf); `/Direction /R2L` when the project
        reads right to left (`_reads_rtl`, the reader's own setting) and `/Lang` = the project's target language.

        A page over the pixel limit (`limits.max_page_mp`, `download.page_megapixels`) is REFUSED by its page name and
        its size before anything is written: a 30 000 x 30 000 page is a 3.6 GB picture, and the PDF would hold it and
        its compressed copy at once. A page is read holding a place at the picture gate (wait = seconds a request waits
        for it, None = as long as it takes); gone = a function that is true once the client went away ->
        picture_gate.Gone before the next page.

        Cost: pdfout.write_pdf takes the pages' PNG bytes as a list, so the project's lettered pages are held at once
        (the page pictures as they already are on disk, plus the PDF written from them) — it never decodes or
        re-compresses them, so that is the export's whole cost. The PDF is written to f in one call at the end, after
        every page has been checked, so a refused page writes nothing."""
        job = self.read(jid)
        pages = [p for p in self.visible_pages(jid, job) if os.path.isfile(self.path(jid, "out", p + ".png"))]
        if not pages:
            raise ValueError("no finished page to export yet")
        mp = download.page_megapixels(self.cfg)
        blobs = []
        for p in pages:
            if gone is not None and gone():
                raise picture_gate.Gone()
            data = None
            # a 🎨 drawing of this page's size goes in flattened, exactly as the .cbz has it (draw.export_page returns
            # None when there is no drawing, so the lettered page goes as it is)
            if self.drawings and draw.rev(self.path(jid), p):
                data = draw.export_page(self.path(jid), p, wait)
            if data is None:
                with open(self.path(jid, "out", p + ".png"), "rb") as fh:
                    data = fh.read()
            # the pixel cap, before the page is handed to the writer: a huge page would be held twice (its bytes and its
            # compressed copy), as a 30000 x 30000 page would be
            try:
                with pageformats.open_page(io.BytesIO(data)) as im:
                    w, h = im.size
            except Exception:
                raise ValueError(f"page {p}: the picture cannot be read") from None
            if w * h > mp * 1000000:
                raise ValueError(f"page {p} is {w} x {h} px: more than {mp:g} megapixels, too large for a PDF download")
            blobs.append(data)
        dst = pair(job.get("options"))[1]
        pdfout.write_pdf(blobs, f, rtl=_reads_rtl(job), lang=dst)
        return _slug(job.get("title") or jid, 60) + "_" + dst + ".pdf"

    def write_psd(self, jid, f, one=None, wait=None, gone=None, text_layers=False):
        """The lettered pages as a .zip of layered PSDs, written into f (open for writing and seeking) -> its file name
        "<title>_<dst>_psd.zip".

        One layered file a page: `<page>.psd`, or `<page>.psb` when a side is over 30 000 px (the format's own limit), made
        by `psdout.write_page` from the project's stored pictures — the original, the cleaned page, its 🎨 drawing layers
        and one group a balloon. A page with no cleaned picture is LEFT OUT and named in `MISSING.txt`: a layered file of
        it would carry an "original" layer that nobody erased, and a letterer opening it would work on the wrong picture.

        `one` = a page name: that page alone, written bare (no zip) into f. A hidden page is in no layered export: the
        zip leaves it out, and `one` naming it is refused as a page the project does not show (FileNotFoundError, 404).

        `text_layers` = also write the EDITABLE TEXT LAYERS (one per horizontal balloon) into every page: the zip's
        entries and the bare page alike. The merged composite is the lettered page either way, and the picture layer is
        what shows on open, so the file looks the same; what changes is that each
        horizontal balloon also carries a hidden type layer a person can show and edit.

        Refused with `psdout.NotReady` (the route's 409) when the project has no lettered page at all, or when `one` names
        a page that was never lettered: there is nothing to export.

        Cost: the pages are made ONE AT A TIME and each is streamed into its entry from a temporary file, so only one page
        is held and the archive is never whole in memory. Each page holds a place at the picture gate (wait = seconds a
        request waits for it, None = as long as it takes; gone = a function that is true once the client went away →
        `picture_gate.Gone` before the next page and while waiting). The temporary file lives in a folder of its own in the
        user's data folder (the disk the projects are on, not a /tmp that may be memory) and the folder is removed on every
        exit path, a failed page and a client that went away among them."""
        job = self.read(jid)
        known = self.visible_pages(jid, job)
        if one is not None and one not in known:
            raise FileNotFoundError(f"page {one} is hidden" if one in _hidden_of(job) else f"no such page: {one}")
        # a page counts as lettered when its finished picture is there: that picture is what the layered file's composite
        # shows, so a page without it has nothing to export
        lettered = [p for p in known if os.path.isfile(self.path(jid, "out", p + ".png"))]
        lim = self.cfg.get("limits") or {}
        if one is not None:
            if one not in lettered:
                raise NotReady(NotReady.sentence)
        elif not lettered:
            raise NotReady(NotReady.sentence)
        elif len(lettered) > int(lim.get("max_psd_pages") or 500):
            raise TooMany(len(lettered), int(lim.get("max_psd_pages") or 500))
        # a whole build's time limit: a project of many big pages takes minutes, and an export nobody is waiting for any
        # more must not fill the disk
        ends = time.monotonic() + float(lim.get("psd_seconds") or 1800)

        with tempfile.TemporaryDirectory(prefix="psd-out-", dir=self.user_dir) as tmpdir:
            if one is not None:
                path, name = self._psd_made(jid, one, tmpdir, wait, gone, text_layers)
                try:
                    with open(path, "rb") as r:
                        shutil.copyfileobj(r, f, PSD_COPY_PIECE)
                    f.seek(0)
                finally:
                    _quiet_remove(path)
                return name

            missing = []
            with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                for p in lettered:
                    if gone is not None and gone():
                        raise picture_gate.Gone()
                    if time.monotonic() > ends:
                        raise TooSlow(float(lim.get("psd_seconds") or 1800))
                    if not os.path.isfile(self.path(jid, "clean", p + ".png")):
                        missing.append(p)
                        continue
                    path, name = self._psd_made(jid, p, tmpdir, wait, gone, text_layers)
                    try:
                        with open(path, "rb") as r, z.open(_cbz_entry(name), "w") as out:
                            shutil.copyfileobj(r, out, PSD_COPY_PIECE)
                    finally:
                        _quiet_remove(path)
                if missing:
                    z.writestr(_cbz_entry("MISSING.txt"), _missing_pages(missing))
        return _slug(job.get("title") or jid, 60) + "_" + pair(job.get("options"))[1] + "_psd.zip"

    def _psd_made(self, jid, page, tmpdir, wait=None, gone=None, text_layers=False):
        """One page's layered file made under tmpdir -> (its path, its entry name). The layers are a whole page's worth, so
        the page holds a place at the picture gate while it is made (wait / gone as write_psd's; text_layers too)."""
        suffix = psdout.suffix(*draw.page_size(self.path(jid), page))
        path = os.path.join(tmpdir, f"{page}{suffix}")
        with picture_gate.held(wait, gone):
            psdout.write_page(self, jid, page, path, text_layers=text_layers)
        return path, f"{page}{suffix}"

    def script_rows(self, jid, rows, who="user"):
        """A script read back in -> {"pages", "lines", "skipped", "ignored", "lettering"}: only the translation column is
        written.

        Each row names its page and the number the page shows on the line (the line's own id, which the page prints and
        edit_many takes), so a row is matched to that page's line of that number. A row whose page or balloon the project
        does not have, or whose stored original is not the row's (an empty original cell too: it matches only an empty
        stored original), is reported in `skipped` with a plain reason and never written; a row with no text at all is
        named in `ignored` (once). The write itself is edit_many's: one history step per page, lettered again, no AI step
        — so one undo takes a page's whole import back. Only a line's translated text is written: never its id, keep,
        font, size or direction, and never another project's line.

        A row is written only to a line that is still as it was exported: every row carries the line's check value
        (script.line_check, written by the export), and a row whose check is not the line's now — or whose original cell
        is not the line's stored original — is listed in `skipped` and not written. Which of the two sentences it gets
        depends on the ORIGINAL cell, not on which of the two changed, because that is the cell the row is matched on:
        a row whose original cell is not the line's stored original is "the original changed", and that covers a line
        read again since the export (reading it again rewrites the original) and a row moved whole onto another line
        (its original is then the other line's). A row whose original cell does match but whose check does not is
        "changed since the export": the line's own translation changed under it (translated again in the app), or the
        check value was edited, or the check was moved onto this line from a row whose original still matches. A skipped
        row is never written either way. The text the check was made from goes to edit_many as `was`, so a change
        between this reading and the write is caught under the page's lock as well ("changed"). A row with an empty
        check is skipped as "no check value"; a script with no check values at all (not made by the export) is refused
        (ValueError).

        Nothing is written until every row is judged, as edit_many refuses before it writes."""
        if rows and all(r.get("check") is None for r in rows):
            raise ValueError("this script has no check column: export the script again and make the changes in that copy")
        job = self.read(jid)
        opts = job.get("options") or {}
        hides = _hidden_of(job)
        known = [p for p in self.pages(jid) if p not in hides]   # (a hidden page is in no script: its rows are skipped)
        by_page = {}          # page -> {the number the page shows (the unit's id): unit}
        room = {}             # page -> the letters its translations may still grow by (_page_holds)
        for p in known:
            lay = _read(self.path(jid, "layout", p + ".json")) or {}
            tr = (_read(self.path(jid, "trans", p + ".json")) or {}).get("units") or {}
            numbered = {}
            for u in lay.get("units") or []:
                # every lettered piece is a script line, numbered as the page numbers it: the unit's own id (the same
                # number edit_many takes, so a row and the page speak of one line the same way)
                try:
                    num = int(u.get("id"))
                except (TypeError, ValueError):
                    continue
                e = tr.get(str(u.get("id"))) or {}
                stored = translate.strip_tag(translate.tr_of(e))   # the line as the project detail (and edit_many) has it
                numbered[num] = {"id": str(u.get("id")), "src": translate.strip_tag(u.get("src") or ""),
                                 "tr": stored, "keep": bool(e.get("keep", translate.keep_default(u, opts))),
                                 "check": script_mod.line_check(p, u.get("id"), u.get("src") or "", stored)}
            by_page[p] = numbered
            room[p] = checks.PAGE_LETTERS - checks.page_letters(tr.values(), "tr")
        # a page is matched by its TEXT or, when both sides are numbers, by its NUMBER. A spreadsheet reads a
        # "001" cell as the number 1 and saves it as "1" (LibreOffice and Excel both, csv or xlsx), so a saved-in-a-
        # spreadsheet script came back with every row on a page the project did not have. An all-digit name that is the
        # same number is the same page; a name that is not a number is only ever matched by its text.
        by_num = {}
        for p in by_page:
            if p.isdigit():
                by_num.setdefault(int(p), p)
        hid_num = {int(p) for p in hides if p.isdigit()}   # (a row of a hidden page is named as such, by text or number)
        skipped, ignored, plan = [], set(), {}
        written_ids = {}      # (page, the line's id) -> how many rows of this script claim it
        for r in rows:
            page, num = r["page"], r["balloon"]
            if r.get("unmarked"):
                # the .txt held a line after the translation with no `| ` mark: the reader cannot tell it from the block's
                # end, so the row's text is not what the person wrote and writing it would lose their second line
                skipped.append({"page": page, "line": num, "why": "a line without | in the translation"})
                continue
            if not (r.get("original") or "").strip() and not (r.get("translation") or "").strip():
                # nothing to write and nothing to compare: the row came from the script but carries no line (a row a
                # spreadsheet left behind, an emptied cell). Named once so the answer is honest about it.
                ignored.add(f"page {page} balloon {num}: no text")
                continue
            lines = by_page.get(page)
            if lines is None and page.isdigit():
                page = by_num.get(int(page), page)
                lines = by_page.get(page)
            if lines is None:
                hid = page in hides or (page.isdigit() and int(page) in hid_num)
                skipped.append({"page": r["page"], "line": num, "why": "the page is hidden" if hid else "no such page"})
                continue
            line = lines.get(num)
            if line is None:
                skipped.append({"page": page, "line": num, "why": "no such balloon"})
                continue
            written_ids[(page, line["id"])] = written_ids.get((page, line["id"]), 0) + 1
            if (r.get("original") or "") != line["src"]:
                skipped.append({"page": page, "line": num, "why": "the original changed"})
                continue
            if line["keep"]:
                skipped.append({"page": page, "line": num, "why": "kept as drawn"})
                continue
            if r["translation"] == line["tr"]:
                skipped.append({"page": page, "line": num, "why": "same"})
                continue
            if not r.get("check"):
                skipped.append({"page": page, "line": num, "why": "no check value"})
                continue
            if r["check"] != line["check"]:
                skipped.append({"page": page, "line": num, "why": "changed since the export"})
                continue
            # The edit's own three rules, applied here so ONE bad row cannot refuse the whole script: the multi-page edit
            # checks the same things and refuses all of it before writing anything, and its sentence names a line by its
            # page-less number ("line 1: the text is empty"), which in a 300-page script says nothing about where. A row
            # that breaks a rule is skipped with the rule's reason; every other row is still written.
            text = r["translation"]
            if not (text or "").strip():
                skipped.append({"page": page, "line": num, "why": "the translation is empty"})
                continue
            if len(text) > TR_MAX:
                skipped.append({"page": page, "line": num, "why": f"longer than {TR_MAX} characters"})
                continue
            grows = len(text) - len(line["tr"])
            if grows > max(0, room[page]):
                skipped.append({"page": page, "line": num, "why": f"longer than {max(0, room[page]) + len(line['tr'])} characters"})
                continue
            room[page] -= grows
            plan.setdefault(page, []).append({"id": line["id"], "tr": text, "was": line["tr"]})
        # A line this script claims twice cannot be written for either row: one of the two texts would be chosen over
        # the other with nothing saying why. Both rows are skipped with their own reason, and the line is left as it was.
        twice = {k for k, n in written_ids.items() if n > 1}
        if twice:
            for k in sorted(twice):
                skipped.append({"page": k[0], "line": int(k[1]), "why": "the line is in the script twice"})
                plan[k[0]] = [u for u in plan.get(k[0], []) if u["id"] != k[1]]
                if not plan[k[0]]:
                    del plan[k[0]]
        if not plan:
            # nothing written, so nothing to letter: edit_many's own word for it
            return {"pages": [], "lines": 0, "skipped": skipped, "ignored": sorted(ignored), "lettering": "none"}
        try:
            answer = self.edit_many(jid, [{"page": p, "units": u} for p, u in plan.items()], who=who, what="replace")
        except RuntimeError as e:
            # the text WAS written and the lettering then failed (edit_many's _letter_now raises RuntimeError): the
            # route caught nothing, so an import answered 500 with the lines already changed. It is a plain refusal in
            # the same shape as the rest — the pages are written, and the project is left for ▶ Continue to letter.
            raise ValueError(f"the lines were written, but lettering them failed: {_plain_error(e)} "
                             f"the pages are saved; ▶ Continue letters them") from None
        # the lettering part of edit_many's answer is carried through (an import of many pages queues them), and
        # `ignored` names any row the script held that this import cannot use, so the answer is never silently short.
        return {"pages": answer.get("pages") or [], "lines": answer.get("lines") or 0,
                "skipped": skipped + (answer.get("skipped") or []), "ignored": sorted(ignored),
                "lettering": answer.get("lettering") or "none"}

    def write_cleaned(self, jid, f, gone=None, wait=None):
        """The cleaned pages as a .zip, written into f (a file open for writing that can seek) -> its file name.

        One pair per page: `<page>_clean.png` is the stored cleaned page exactly as stored (lossless PNG, its stored size:
        nothing is scaled or re-encoded) and `<page>_mask.png` is white where letters were erased. A page with no cleaned
        picture is left out, as the .cbz leaves out a page with no finished picture; so is a hidden page. gone = as
        write_cbz."""
        job = self.read(jid)
        opts = job.get("options") or {}
        with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED) as z:
            for p in self.visible_pages(jid, job):
                if gone is not None and gone():
                    raise picture_gate.Gone()
                src = self.path(jid, "clean", p + ".png")
                if not os.path.isfile(src):
                    continue
                # the label map is decoded whole, which is a picture's worth of memory: the mask takes a place at the same
                # gate the .cbz's flattening does (CONTRACT's "the same picture-gate rules"), so four downloads cannot
                # decode four 64 MP label maps at once
                with picture_gate.held(wait, gone):
                    mask = self._mask_picture(jid, p, opts)
                z.write(src, f"{p}_clean.png")   # the stored bytes, stored: no re-encode, so the pixels are the stored ones
                if mask:
                    z.writestr(_cbz_entry(f"{p}_mask.png"), mask)
        return _slug(job.get("title") or jid, 60) + "_" + pair(job.get("options"))[1] + "_clean.zip"

    # ---- ➕ an added text box's letters (worker/boxes.py)
    def _box_look(self, jid, page, box, kind, src, erase, near=False, reads=False):
        """Which letters lie in the box, and the page's part without them (worker/boxes.look): asked before anything of the
        box is written, and nothing is written here. `src`: the words for the box, "" = none yet (then the answer's "words" is
        the one with words); `erase`: False for a line that stays as drawn (a sound effect while the project's 🔊 is off): its
        letters are named, not erased; `near`: see _box_ask; `reads`: the box is read beside it, and what is read there is waited
        for. A look that began when the box was drawn (box_ahead) is waited for and taken."""
        ahead, key = self.ahead, self._box_key(jid, page, box, kind, erase)
        if ahead is not None and ahead.key == key:
            self._set(jid, state="erasing", progress={"step": 0, "of": 1}, note="")
            ans = ahead.answer(lambda: self._check(jid), reads)
            ahead.end()
            with self.cv:
                if self.ahead is ahead:   # (taken: the page changes now, it counts for nothing any more)
                    self.ahead = None
            if ans is not None and key == self._box_key(jid, page, box, kind, erase):
                return ans
        elif ahead is not None:
            ahead.end()
        return self._worker_ask(jid, "box", page, self._box_ask(box, kind, src, erase, near, reads), "erasing")

    def _state_back(self, jid, job):
        """A request that changed nothing leaves the project in the state it found (`job` as read before it)."""
        state = "queued" if jid in self.queue else job.get("state")
        if state == "queued" and jid not in self.queue:   # (it waited, and was stopped meanwhile)
            state = "stopped"
        self._set(jid, state=state, progress=job.get("progress"), note=job.get("note") or "")

    def _box_letters(self, jid, page, bid, ans):
        """The letters found in an added box join the page's text mask: masks/<page>_text.png is a label map (each pixel the
        id of the block whose letters it holds), which every later erase of the page is cut from. A box without letters
        has no pixel there, so nothing is ever erased for it. A label left by a removed box of this number, which could not
        be taken away then, goes. A project without a mask file (an old one) has nothing to keep in step."""
        mp = self.path(jid, "masks", page + "_text.png")
        if not os.path.isfile(mp):
            return
        import numpy as np
        from PIL import Image

        from .worker.common import save_picture   # the worker's own atomic writer: a half-written label map is no map
        with Image.open(mp) as f:
            lab = np.array(f).astype(np.int32)
        old = lab == bid
        lab[old] = 0
        if not ans.get("letters"):
            if old.any():
                save_picture(Image.fromarray(lab, mode="I"), mp)
            return
        with Image.open(io.BytesIO(base64.b64decode(ans["mask"]))) as f:
            m = np.array(f.convert("L")) > 127
        x, y = ans["at"]
        reg = lab[y:y + m.shape[0], x:x + m.shape[1]]
        if reg.shape != m.shape:
            raise RuntimeError("the box's letters do not lie on the page")
        reg[m] = bid
        save_picture(Image.fromarray(lab, mode="I"), mp)

    def _box_erased(self, jid, page, uid, ans):
        """The erased page without the added box's letters: the box's part put into clean/<page>.png, its line into the
        erase report. -> False when the page must be erased as a whole instead (it has no erased page yet)."""
        cp, rp = self.path(jid, "clean", page + ".png"), self.path(jid, "clean", page + ".json")
        rep = _read(rp)
        if not os.path.isfile(cp) or ans.get("letters") and not ans.get("patch"):
            return False
        if ans.get("patch"):
            from PIL import Image

            from .worker.common import save_picture
            with Image.open(cp) as f:
                pic = f.convert("RGB")
            with Image.open(io.BytesIO(base64.b64decode(ans["patch"]))) as f:
                pic.paste(f.convert("RGB"), tuple(ans["at"]))
            save_picture(pic, cp)
        if isinstance(rep, dict):   # (a page erased before the report existed has none)
            rep.setdefault("units", {})[str(uid)] = ans.get("report") or {}
            _write(rp, rep)
        return True

    def _hand_mask_gone(self, jid, page, bid):
        """A removed box's letters leave the page's text mask: the page's next erase leaves them as drawn. Best effort: a
        project without a mask file (not erased yet, an old project) has nothing to keep in step, and a label that stays
        (a full disk) belongs to no block: nothing is erased for it, a new box of its number clears it (_box_letters)."""
        mp = self.path(jid, "masks", page + "_text.png")
        if not os.path.isfile(mp):
            return
        try:
            from PIL import Image
            import numpy as np

            from .worker.common import save_picture
            with Image.open(mp) as f:
                lab = np.array(f).astype(np.int32)
            if (lab == bid).any():
                lab[lab == bid] = 0
                save_picture(Image.fromarray(lab, mode="I"), mp)
        except (ImportError, OSError, ValueError) as e:   # (the local app always has them)
            self.log(f"[transapp] page {page}: the text mask was not kept in step with the removed box: {e}")

    def _addbox_preview(self, jid, page, b, src, tr, kind, only=None):
        """What ➕ would put in a box, without touching the page (SPEC_AddTextBox, "dry"): a blank `src` is read from the
        box's crop by the project's reader, a blank `tr` translated by the project's translator with the page's other
        lines as context — the same two calls the real addbox makes, on a block and a unit that exist in this method only.
        The box is read beside the look at it (box_ahead), whatever that one finds: it sees the erased page and only says what
        there is to erase; the reader sees the page as it came, where letters erased already and never read still stand. Only when
        nothing is read the look is waited for: "letters": False is in the answer when neither finds any and none were erased
        there. Words read where the look found nothing: it looks once more (_BoxAhead). `only` = "src": the reading alone.
        -> {"src", "tr"} ("" where the model gave nothing). Nothing is written, erased, lettered or recorded."""
        job = self.read(jid)
        opts = job.get("options") or {}
        vertical = bool((b[3] - b[1]) > 1.6 * (b[2] - b[0]))
        # an id nothing on the page uses, so a preview can be taken while the page is otherwise busy being read of its
        # own ids: the block is only ever sent to the reader, never stored
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        bid = max([int(x.get("id") or 0) for x in lay.get("blocks") or []] or [0]) + 1
        uid = max([int(u.get("id") or 0) for u in lay.get("units") or []] or [0]) + 1
        block = {"id": bid, "kind": kind, "bbox": [float(v) for v in b], "score": 1.0, "bubble": None,
                 "vertical": vertical, "src": src, "hand": True}
        if not src:
            if not (self.llm.vision and opts.get("picture", True)):
                raise ValueError("this box has no text and this project's translator model takes no pictures: "
                                 "type what the box says")
            look = self._box_ahead(jid, page, b, kind)
            src = self._box_words(look, jid, page, block, pair(opts)[0]).result()
            if not src:
                # nothing to translate: the person sees an empty reading and can type it, exactly as the real addbox would
                # refuse to invent one
                told = self._box_told(look)
                none = told["letters"] is False and not told.get("gone")
                return {"src": "", "tr": "", **({"letters": False} if none else {})}
        if tr or only == "src":
            return {"src": src, "tr": tr}
        # the translator, on a unit that is not on the page: the page's other lines go along as context, as 🈂 does it
        others = [u for u in lay.get("units") or [] if u.get("src")]
        trd = (_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}
        ctx = "\n".join(f"{u['src']} -> {translate.strip_tag(translate.tr_of(trd.get(str(u['id']))))}" for u in others)
        unit = {"id": uid, "blocks": [bid], "bubble": None, "kind": kind, "bbox": [float(v) for v in b],
                "src": src, "vertical": vertical, "low": False, "hand": True}
        res = self._translate_page(jid, page, [unit], dict(job.get("glossary") or {}), "", opts, same_page=ctx,
                                   layer=job.get("names"))
        return {"src": src, "tr": translate.tr_of((res.get("units") or {}).get(str(uid)))}

    def _box_words(self, look, jid, page, block, lang):
        """The reading of a drawn box (_read_crop) in a thread of its own -> a _Beside. It is kept with the look at the same box
        (`look`: a _BoxAhead, or None), so the preview and the Add that follows it ask the model once; a failed one is made again.
        A model still to load waits until the look has left the card (_load_wait): here, silently. The project is not at work, and
        one that said "waiting" would lock Add, Apply and Undo until the model is loaded."""
        block = dict(block)

        def read():
            if look is not None and look.req["card"] and self._load_ahead():
                look.off.wait()   # (it may still be on its way there)
            while self._load_wait() and not self.closed:
                self.gate.side_wait(self.poll)
            return self._read_crop(jid, page, block, lang)
        with self.cv:
            had = look.words if look is not None else None
            if had and not had.failed():
                return had
            new = _Beside(read, "box-read")
            if look is not None:
                look.words = new
        return new

    def _read_crop(self, jid, page, block, src):
        """One block's crop, read by the reader the project already uses (the reading stage's own message:
        translate.read_messages + READ_SCHEMA, one block) and the decode child's crop as the stage makes it.
        Writes nothing -> the text read ("" when there is none to be had)."""
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        path = os.path.join(self.path(jid, "src"), _srcname(self.path(jid, "src"), page))
        if not os.path.isfile(path):
            return ""
        try:
            msgs, ids = translate.read_messages(src, path, [block], lay.get("w"), lay.get("h"),
                                                make=self._pictures(jid))
        except (OSError, ValueError) as e:
            self.log(f"[transapp] page {page}: the added box was not read: {e}")
            return ""
        if not ids:
            return ""
        data = translate.parse_reply(self.chat(jid, msgs, translate.read_room(len(ids)), translate.READ_SCHEMA, "page_read"),
                                    key="blocks")
        for x in (data or {}).get("blocks") or []:
            if isinstance(x, dict) and int(x.get("id", -1)) in ids:
                text = " ".join(str(x.get("text") or "").split())
                return "" if not text or translate.not_a_reading(text) else text
        return ""

    def _read_hand_block(self, jid, page, bid, src, write=True):
        """Read one hand box and put the text where the line keeps it: the block's `src` and its unit's, in
        layout/<page>.json. write=False = a preview: the same call, nothing on disk.
        -> the text read ("" when the reader gave none)."""
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        block = next((b for b in lay.get("blocks") or [] if int(b.get("id") or 0) == int(bid)), None)
        if block is None:
            return ""
        text = self._read_crop(jid, page, block, src)
        if not text:
            return ""
        lay.setdefault("blocks", [])
        for b in lay["blocks"]:
            if int(b.get("id") or 0) == int(block["id"]):
                b["src"] = text
        for u in lay.get("units") or []:
            if block["id"] in (u.get("blocks") or []):
                u["src"] = text
        if write:
            _write(self.path(jid, "layout", page + ".json"), lay)
        return text

    def _mask_picture(self, jid, page, opts):
        """The page's text mask as a PNG: white where letters were erased, black elsewhere.

        The reader stores masks/<page>_text.png as a label map (each pixel is the unit whose block it belongs to), not as a
        picture, so a letterer's mask is cut from it: the labels of the units that are not kept as drawn — the same set the
        inpainting erases (worker.common.keep_of, the one rule both sides use) — GROWN by the same radius the erase grows
        it (inpaint.erase_mask: `max(2, round(0.0035 x the long side))`). Without the growth the white was narrower than
        the erased area: the stored cleaned page was erased over the grown mask, so a letterer tracing this mask would
        find ink the erase had already taken.

        It is the READER'S text mask of the erased pieces, grown as the erase grows it: the erase's first step only. The
        inpaint step then adds the strokes the reader missed and an outlined piece's outline (complete_glyphs), and takes
        the box-like mask of lettering on art back to its letters; none of that is in this mask. So the white is very
        nearly what was erased -- and on outlined lettering off a balloon the outline that was erased is black here, and
        on lettering on art the box round the letters is white though the drawing there was kept. The inpaint step's own
        final mask is not stored (it would be a picture of every page from the GPU step); when it is, this is the one to
        zip."""
        from PIL import Image
        import numpy as np
        from .worker.common import keep_of
        tpath = self.path(jid, "masks", page + "_text.png")
        if not os.path.isfile(tpath):
            return b""
        lay = _read(self.path(jid, "layout", page + ".json")) or {}
        tr = (_read(self.path(jid, "trans", page + ".json")) or {}).get("units") or {}
        tlab = np.array(Image.open(tpath)).astype(np.int32)
        ids = []
        for u in lay.get("units") or []:
            if keep_of(u, tr.get(str(u.get("id"))), opts):
                continue
            ids += u.get("blocks") or []
        m = np.isin(tlab, ids) if ids else np.zeros(tlab.shape, bool)
        if m.any():
            # the growth the erase applies (inpaint.erase_mask's own radius): the mask must be what was erased, not what
            # the reader labelled
            from .worker.common import dilate
            w = lay.get("w") or tlab.shape[1]
            h = lay.get("h") or tlab.shape[0]
            m = dilate(m, max(2, int(round(0.0035 * max(w, h)))))
        buf = io.BytesIO()
        Image.fromarray(np.where(m, 255, 0).astype("uint8"), mode="L").save(buf, "PNG")
        return buf.getvalue()

    def zip_file(self, jid, wait=None, gone=None, ext=".cbz", comic=True, jpg=None):
        """The .cbz of the download -> (an open temporary file holding it, at its start; its file name); the caller closes
        the file. Made in the user's folder (the disk of the projects, not a /tmp that may live in memory) and, where the
        system allows it, without a name on the disk at all: it goes when it is closed or when the server stops, so a
        download the client leaves half-way leaves nothing behind. wait, gone, ext, comic, jpg: as write_cbz."""
        f = tempfile.TemporaryFile(dir=self.user_dir, prefix="cbz-", suffix=".tmp")
        try:
            name = self.write_cbz(jid, f, wait, gone, ext, comic, jpg)
            f.seek(0)
        except BaseException:
            f.close()
            raise
        return f, name

    def zip_bytes(self, jid):
        """The .cbz as bytes -> (bytes, file name): for the tests and small callers. The server's download answers with
        zip_file, which never holds the archive in memory."""
        buf = io.BytesIO()
        name = self.write_cbz(jid, buf)
        return buf.getvalue(), name


class _FindAhead:
    """⏩ The text finder's fast pass beside the reading (⚡ measured on real pages; Jobs._find_ahead): one
    worker process (`finder_ahead <project> <pages>`, worker/finder.ahead) that starts the fast model's server and asks
    the pages in their order, one request at a time as the stage does, keeping each answer in
    finder/<page>.ahead.json. The fast pass asks about the page pictures alone, so it needs no reading; the finder
    stage after the reading then takes the kept answers as its first step and goes on as always (the check against
    the reader's blocks, the full model's pass, the merge).

    Nothing depends on it: a page without a kept answer (the worker did not start, ended early, had no answer for
    the page; a Stop) is asked by the stage, as before. wait() is the stage's start: until the worker has ended (its
    server gone from the card, so the full model has room). abort() ends it on any way out of the run."""

    END_S = 80.0   # for the worker to end after SIGTERM before it is killed. Longer than its own server stop takes at
    #                the worst (worker/finder.py Server.stop: 60 s for the server, 10 s after its kill): a worker killed
    #                while it still waits there can no longer end a server that hangs, and that server would stay on
    #                the card and on its port. The worker ends in a second or two as a rule

    def __init__(self, jobs, jid, pages):
        self.jobs, self.jid, self.pages = jobs, jid, list(pages)
        self.kept, self.proc, self.reader = 0, None, None
        try:
            self.proc = subprocess.Popen(jobs._worker_cmd(jid, "finder_ahead", self.pages), stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True, env=jobs._finder_env(jobs._worker_env()),
                                         cwd=config.REPO, start_new_session=True)
        except Exception as e:   # noqa: BLE001 - the stage asks every page, as without the pass
            jobs.log(f"[transapp] {jid}: the text finder's pass beside the reading did not start "
                     f"({type(e).__name__}); the finder stage asks the pages")
            return
        self.reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True, name="find-ahead")
        self.reader.start()

    def _read(self, proc):
        try:
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("kept"):
                    self.kept += 1
        except Exception:   # noqa: BLE001
            pass

    def wait(self):
        """Until the pass has ended (the finder stage starts then). A Stop is raised from here; the run's way out
        ends the worker (abort)."""
        p = self.proc
        if p is None:
            return
        shown = None
        while p.poll() is None:
            self.jobs._check(self.jid)
            if self.kept != shown:
                shown = self.kept
                self.jobs._set(self.jid, state="reading", progress={"step": shown, "of": len(self.pages)}, note="finding text")
            try:
                p.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        self._join()
        if p.returncode != 0 or self.kept < len(self.pages):
            self.jobs.log(f"[transapp] {self.jid}: the text finder's pass beside the reading kept {self.kept} of "
                          f"{len(self.pages)} pages' answers (code {p.returncode}); the finder stage asks the others")

    def _join(self):
        th = self.reader   # (the worker's lines are read to their end: `kept` is final after this)
        if th is not None:
            th.join(timeout=10)

    def abort(self):
        """The worker ended, if it still runs (its own end stops its server: worker __main__'s SIGTERM handling)."""
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=self.END_S)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            except OSError:
                pass
        self._join()


class _Beside:
    """fn() in a thread of its own, beside what its maker does meanwhile. end() waits until it is over; result() gives its
    value, or raises its error."""

    def __init__(self, fn, name):
        self.fn, self.out, self.err = fn, None, None
        self.th = threading.Thread(target=self._run, daemon=True, name=name)
        self.th.start()

    def _run(self):
        try:
            self.out = self.fn()
        except BaseException as e:   # (raised in result(), where the caller stands)
            self.err = e

    def failed(self):
        return self.err is not None

    def end(self):
        self.th.join()

    def result(self):
        self.end()
        if self.err is not None:
            raise self.err
        return self.out


def _box_bare(ans):
    """Did a look at a drawn box (worker/boxes.look) find nothing at all: no letters, none with words, none erased there already?"""
    return not (ans.get("letters") or ans.get("words") or ans.get("gone"))


class _BoxAhead:
    """➕ One look at a box that is drawn and not added yet (Jobs.box_ahead), in a thread of its own; answer() waits for it. Where it
    finds nothing and the reader (_box_words, beside it) finds words, it looks once more with them, also a few px beside the
    box (worker/boxes.NEAR); its answer has "near" then."""

    def __init__(self, jobs, jid, page, key, req):
        self.jobs, self.jid, self.page, self.key, self.req = jobs, jid, page, key, req
        self.proc, self.ans, self.gone = None, None, False
        self.words = None    # (the box's reading, a _Beside: _box_words)
        self.waits = False   # (nothing found: it waits for what is read there)
        self.done, self.off = threading.Event(), threading.Event()   # (off: its first look is over, and off the card)
        self.th = threading.Thread(target=self._run, daemon=True, name="box-ahead")

    def start(self):
        self.th.start()

    def _check(self):
        if self.gone:
            raise Stopped()

    def _ask(self, req):
        ans = None
        with self.jobs._ask_turn(req, self._check):
            self._check()
            p, th, _ = self.jobs._ask_start(self.jid, "box", self.page, req)
            self.proc = p
            th.start()
            if self.gone:   # (ended while it started)
                p.terminate()
            for line in p.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and isinstance(ev.get("box"), dict):
                    ans = ev["box"]
            return ans if p.wait() == 0 else None

    def _run(self):
        try:
            try:
                self.ans = self._ask(self.req)
            finally:
                self.off.set()
            if self.words and self.ans and _box_bare(self.ans):
                self.waits = True
                self.words.end()
                self.waits = False
                if self.read():
                    self.ans = {**(self._ask({**self.req, "src": self.read(), "near": True}) or self.ans), "near": True}
        except Stopped:
            pass
        except Exception as e:   # (Add looks at the box itself then)
            self.ans = None
            self.jobs.log(f"[transapp] page {self.page}: the look at the drawn box failed: {_plain_error(e)}")
        finally:
            self.done.set()

    def failed(self):
        return self.done.is_set() and self.ans is None

    def read(self):
        """The words read in the box, "" when there are none (yet)."""
        return self.words.out or "" if self.words else ""

    def answer(self, check, reads=False):
        """The look's answer, waited for (check() may raise: a Stop), or None when it has none. `reads`: what is being read in the
        box is waited for as well, where nothing was found."""
        while not self.done.wait(0.1):
            check()
            if self.waits and not reads:
                break
        return self.ans

    def end(self):
        """Not wanted any more: another box is drawn, or the app closes."""
        self.gone = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass


class _Procs:
    """The worker processes of one stage that run side by side (Jobs._workers), as one entry of Jobs.procs: poll() is
    None while any of them runs, terminate() ends the ones still running (a Stop, a shutdown, a failed stage)."""

    def __init__(self):
        self.procs = []

    def poll(self):
        codes = [p.poll() for p in self.procs]
        if any(c is None for c in codes):
            return None
        return next((c for c in codes if c), 0)

    def terminate(self):
        for p in self.procs:
            if p.poll() is None:
                try:
                    p.terminate()
                except OSError:
                    pass


class _Eraser:
    """🧽 Erases pages again while the translator model translates the next ones (⚡ measured on real pages), on a
    card that is not exclusive. A page whose erase kept a piece the translation letters, or left the letters
    of a piece on the art (kept as drawn now), waited for the end of the translation: its erase in a stage of its own,
    only then its artwork lines' plans, then a lettering stage — one after the other, a third of a 7-page Korean
    project's time for one such page. Here ONE kept-open worker (`inpaint <project> -`, worker/inpaint.serve; started
    with the first page, or ahead: warm) erases such a page as soon as it is translated, with the very steps of the
    stage after the translation (the erase with the keep choices as they are now; a piece on the art whose letters it
    left is kept as drawn and the page erased once more; at most three erases a page). Then the page goes on like any
    other: `then(page)` (its lines planned, the page lettered, beside the translation). What is erased, and what is
    kept, is decided by the same code on the same files as before; only when it happens changes.

    A page not erased here (the worker did not start, ended, failed on the page or took too long; a Stop) is in
    `failed`: the stage after the translation erases it, as before, and its failure there is the run's. One helper
    thread, one page at a time; each erase holds the card's gate against other vision stages, as the stage does.
    close() waits for every page taken and raises the first error `then` met; abort() is for an error elsewhere."""

    LIMIT = 600.0   # seconds one erase may take; then the worker is ended and the page left to the stage

    def __init__(self, jobs, jid, then):
        self.jobs, self.jid, self.then = jobs, jid, then
        self.todo, self.want, self.closed, self.stopped = [], False, False, False
        self.failed, self.errors = set(), []
        self.out = {"pages": 0, "erases": 0, "s": 0.0}
        self.proc, self.reader, self.broken = None, None, False
        self.answers = queue.Queue()
        self.cv = threading.Condition()
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def warm(self):
        """Start the worker now: a page of the project will probably need it, and then finds it loaded."""
        with self.cv:
            self.want = True
            self.cv.notify_all()

    def add(self, page):
        with self.cv:
            self.todo.append(page)
            self.cv.notify_all()

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        self._join()
        if self.errors:
            raise self.errors[0]

    def abort(self):
        """The run is ending with an error of its own (or a Stop): pages not started are left (`failed`), an erase in
        work is given up, the worker is ended. Nothing happens after close()."""
        with self.cv:
            self.stopped = self.closed = True
            self.cv.notify_all()
        self._join()

    def _join(self):
        self.th.join()
        with self.cv:   # a page nobody took (the helper ended on a fault of its own before the page came): left to
            self.failed.update(self.todo)   # the stage after the translation, like every page not erased here
            self.todo = []

    def _loop(self):
        try:
            while True:
                with self.cv:
                    while not (self.stopped or self.todo or self.closed
                               or (self.want and self.proc is None and not self.broken)):
                        self.cv.wait()
                    if self.stopped or (self.closed and not self.todo):
                        return
                    page = self.todo.pop(0) if self.todo else None
                if page is None:
                    self._start()   # started ahead (warm)
                else:
                    self._page(page)
        finally:
            with self.cv:
                self.failed.update(self.todo)
                self.todo = []
            self._end()

    def _page(self, page):
        ok, t0 = False, time.time()
        try:
            ok = self._rounds(page)
        except Stopped:
            pass
        except Exception as e:
            self.jobs.log(f"[transapp] {self.jid} page {page}: erasing again next to the translation failed "
                          f"({type(e).__name__}); erased after the translation")
        finally:   # (also when a line above fails itself: a page not erased here is always left to the stage)
            self.out["s"] += time.time() - t0
            if not ok:
                with self.cv:
                    self.failed.add(page)
        if not ok:
            return
        self.out["pages"] += 1
        try:
            self.then(page)
        except BaseException as e:   # noqa: BLE001 - kept for close(): the run ends with it (a line's error the planner
            with self.cv:            # kept, a Stop), as it did when the translation's own thread handed the page on
                self.errors.append(e)

    def _rounds(self, page):
        """The page erased again as the stage after the translation does it: the erase; a piece on the art whose letters
        it left is kept as drawn and the page erased once more (keeps only grow: at most two rounds, and a last erase
        when the second one kept a piece too: a kept piece is never shown half wiped). -> False: not erased here."""
        for _n in range(3):
            if not self._erase(page):
                return False
            if _n == 2 or not self.jobs._keep_unerased(self.jid, page):
                break
        return True

    def _erase(self, page):
        """One erase of the page by the kept worker, the card's gate held -> True when its new erased page is there."""
        jobs = self.jobs
        if self.stopped or not self._start():
            return False

        def check():   # the wait for the card ends with a Stop, and with the run's own end (abort)
            if self.stopped:
                raise Stopped()
            jobs._check(self.jid)

        with jobs._card("vision:" + self.jid + ":again", check=check, poll=jobs.poll):
            try:
                self.proc.stdin.write(page + "\n")
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.broken = True
                return False
            self.out["erases"] += 1
            t0 = time.time()
            while True:
                try:
                    kind, name = self.answers.get(timeout=1.0)
                except queue.Empty:
                    if self.stopped or self.jid in jobs.stop_ids or time.time() - t0 > self.LIMIT:
                        self._kill()   # (it may still be writing this page: ended before anyone else erases it)
                        return False
                    continue
                if kind == "end":
                    self.broken = True
                    return False
                if name == page:
                    return kind == "erased" and os.path.isfile(jobs.path(self.jid, "clean", page + ".png"))

    def _start(self):
        """The kept-open worker, started with the first page or ahead (warm). -> False when there is none (it did not
        start, or it has ended): the pages are left to the stage after the translation."""
        if self.broken:
            return False
        if self.proc is None:
            try:
                self.proc = subprocess.Popen(self.jobs._worker_cmd(self.jid, "inpaint", ["-"]), stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                             env=self.jobs._worker_env(), cwd=config.REPO, start_new_session=True)
            except Exception as e:
                self.broken = True
                self.jobs.log(f"[transapp] erasing again next to the translation: the worker did not start "
                              f"({type(e).__name__}); such pages are erased after the translation")
                return False
            self.reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True)
            self.reader.start()
        if self.proc.poll() is not None:
            self.broken = True
            return False
        return True

    def _read(self, proc):
        """The kept worker's lines: a page erased, a page it failed on (logged, its kind only), the end of its output."""
        try:
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("erased"):
                    self.answers.put(("erased", str(ev["erased"])))
                elif ev.get("failed"):
                    self.jobs.log(f"[transapp] {self.jid} page {ev.get('failed')}: erasing again next to the "
                                  f"translation failed ({ev.get('why')}); erased after the translation")
                    self.answers.put(("failed", str(ev["failed"])))
        except Exception:
            pass
        finally:
            self.answers.put(("end", None))

    def _kill(self):
        self.broken = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            except OSError:
                pass

    def _end(self):
        """The translation over (or stopped): the kept worker's stdin closed, so it ends (it is idle: every erase was
        waited for); ended by force when it does not, or after a Stop. A worker that never got a page (started ahead,
        or the page still waited for the card) may still be loading its model, and has written nothing: ended at
        once, not waited for."""
        p = self.proc
        if p is None:
            return
        if not self.out["erases"]:
            if p.poll() is None:
                p.kill()
        elif self.stopped:
            self._kill()
        try:
            p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if self.reader is not None:
            self.reader.join(timeout=10)
        if self.out["erases"]:
            self.jobs.log(f"[transapp] {self.jid}: {self.out['pages']} pages erased again next to the translation "
                          f"({self.out['erases']} erases, {round(self.out['s'], 1)} s)")


class _EraseProc:
    """One kept-open erase worker of _FirstErase (`inpaint <project> -`, worker/inpaint.serve), started with its first
    page. Each page is asked on its stdin as a FIRST erase ("<page>\tfirst": with the keep defaults, whatever the
    page's translation file holds by then) and waited for. (_LetterProc is the same for a kept lettering worker: the
    class attributes below are what differs.)"""

    CMD, ASK, DONE, PIC, WHAT = "inpaint", "\tfirst", "erased", "clean", "erasing"   # worker, line suffix, answer, folder

    def __init__(self, jobs, jid):
        self.jobs, self.jid = jobs, jid
        self.proc, self.reader, self.broken, self.asked = None, None, False, 0
        self.answers = queue.Queue()

    def erase(self, page, over, limit):
        """-> True when the page's erased picture is there. False = not erased here: the worker did not start or has
        ended (`broken`), it failed on the page, or it took longer than `limit` seconds or the run is over (`over()`):
        ended then, so nothing of it writes the page later (`broken`)."""
        if over() or not self._start():
            return False
        try:
            self.proc.stdin.write(page + self.ASK + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.broken = True
            return False
        self.asked += 1
        t0 = time.time()
        while True:
            try:
                kind, name = self.answers.get(timeout=1.0)
            except queue.Empty:
                if over() or time.time() - t0 > limit:
                    self.kill()   # (it may still be writing this page: ended before anyone else erases it)
                    if not over():   # (the page named; a picture without its records is told)
                        there = os.path.isfile(self.jobs.path(self.jid, self.PIC, page + ".png"))
                        self.jobs.log(f"[transapp] {self.jid} page {page}: {self.WHAT} next to the translation took "
                                      f"over {limit:.0f} s; its worker was ended"
                                      + (" after the page's picture was written (its records may be missing)" if there
                                         else f" ({self.DONE} after the translation)"))
                    return False
                continue
            if kind == "end":
                self.broken = True
                return False
            if name == page:
                return kind == self.DONE and os.path.isfile(self.jobs.path(self.jid, self.PIC, page + ".png"))

    def _start(self):
        if self.broken:
            return False
        if self.proc is None:
            try:
                self.proc = subprocess.Popen(self.jobs._worker_cmd(self.jid, self.CMD, ["-"]), stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                             env=self.jobs._worker_env(), cwd=config.REPO, start_new_session=True)
            except Exception as e:
                self.broken = True
                self.jobs.log(f"[transapp] {self.WHAT} next to the translation: a worker did not start "
                              f"({type(e).__name__}); its pages are {self.DONE} by the others, or after the translation")
                return False
            self.reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True)
            self.reader.start()
        if self.proc.poll() is not None:
            self.broken = True
            return False
        return True

    def _read(self, proc):
        """The worker's lines: a page erased, a page it failed on (logged, its kind only), the end of its output."""
        try:
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                self._event(ev)
                if ev.get(self.DONE):
                    self.answers.put((self.DONE, str(ev[self.DONE])))
                elif ev.get("failed"):
                    self.jobs.log(f"[transapp] {self.jid} page {ev.get('failed')}: {self.WHAT} next to the translation "
                                  f"failed ({ev.get('why')}); {self.DONE} after the translation")
                    self.answers.put(("failed", str(ev["failed"])))
        except Exception:
            pass
        finally:
            self.answers.put(("end", None))

    def _event(self, ev):
        """Any other line of the worker (a subclass tells the app's clients what it needs to)."""

    def kill(self):
        self.broken = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            except OSError:
                pass

    def stop(self):
        """kill() without its wait: asked to end now (_Letterer._end_side ends all its workers at once, then waits)."""
        self.broken = True
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    def end(self, stopped):
        """No page is left for it: its stdin closed, so it ends (it is idle: every erase was waited for); ended by
        force when it does not, or when the run is over (`stopped`). (It is started with its first page: there is
        no worker that was started and never asked.)"""
        p = self.proc
        if p is None:
            return
        if stopped:
            self.kill()
        try:
            p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if self.reader is not None:
            self.reader.join(timeout=10)


class _LetterProc(_EraseProc):
    """One kept-open lettering worker of _Letterer side by side (gpu.letter_workers > 1; `typeset <project> -`,
    worker/typeset.serve), started with its first page. Each page is asked on its stdin and waited for: the worker
    answers {"lettered": page} once the page's picture and records are written, or {"failed": page}. A page it starts
    is told to the app's clients as the single kept worker tells it, and a page it finished is told again: with two
    workers the start of one can come while the other has written its picture but not yet its leftover answer, and a
    progress push goes on these events."""

    CMD, ASK, DONE, PIC, WHAT = "typeset", "", "lettered", "out", "lettering"

    def _event(self, ev):
        if ev.get("stage") == "lettering" and "page" in ev:
            self.jobs.notify("project", {"id": self.jid, "state": "translating", "lettered": ev.get("name")})
        elif ev.get(self.DONE):
            self.jobs.notify("project", {"id": self.jid, "state": "translating", "lettered": str(ev[self.DONE])})


class _FirstErase:
    """🧽 The pages' first erase beside the translation (⚡ measured on real pages), on a card that is not
    exclusive, with a planner (Jobs._erase_beside names the pages). The erase stage stood before the
    translation, and the translator model, loaded on the same card, waited for it: 14 to 25 s a project. The erase
    needs the reading only, so here it runs while the model translates: as many kept-open workers as the stage had
    processes (gpu.page_slots, never more than pages; `inpaint <project> -`, each page asked as a FIRST erase), the
    pages taken in their order, one hold of the card's gate against other vision stages for all of them, as the
    stage holds it. Each page is erased exactly as the stage erased it, with the keep defaults: the worker takes no
    choice from the page's translation file, which may be written while it erases (worker/inpaint.keep_choices).

    A translated page goes on (when: the run's steps after a page's translation — erased again where the
    translation letters a piece the erase kept, its artwork lines planned, lettered) once its erase is there too.
    `each(page)` is called for every page erased here.

    A page not erased here (a worker did not start, ended, failed on the page or took too long; a Stop) is in
    `failed` and never handed on: the stage after the translation erases it, as before, and its failure there is the
    run's. close() waits for every page and raises the first error a handed-on page met; abort() is for an error
    elsewhere (the pages in work are given up, the workers ended)."""

    LIMIT = 600.0   # seconds one erase may take; then its worker is ended and the page left to the stage

    def __init__(self, jobs, jid, pages, slots, each=None):
        self.jobs, self.jid, self.each = jobs, jid, each
        self.todo = list(pages)                 # not taken yet, in the pages' order
        self.state = {p: None for p in pages}   # None: waiting or in work; True: erased here; False: not erased here
        self.after = {}                         # page -> fn(page), owed once its erase is there (when)
        self.errors, self.stopped = [], False
        self.slots = max(1, min(int(slots), len(self.todo)))
        self.out = {"pages": 0}
        self.cv = threading.Condition()
        self.th = threading.Thread(target=self._run, daemon=True, name="erase-first")
        self.th.start()

    def when(self, page, fn):
        """fn(page) once the page's first erase is there: at once, in the caller's thread, when it is (or the page is
        none of these); from the worker's helper thread when it is still owed (an error of fn is then kept for
        close()). Never for a page not erased here: it is left, with `failed`, to the stages after the translation."""
        with self.cv:
            st = self.state.get(page, True)
            if st is None:
                self.after[page] = fn
                return
        if st:
            fn(page)

    @property
    def failed(self):
        """The pages not erased here (after close() or abort(): every page that is not erased)."""
        with self.cv:
            return {p for p, st in self.state.items() if st is not True}

    def close(self):
        self.th.join()
        if self.errors:
            raise self.errors[0]

    def abort(self):
        """The run is ending with an error of its own (or a Stop): pages not taken are left, an erase in work is given
        up, the workers are ended. Nothing happens after close()."""
        with self.cv:
            self.stopped = True
            self.cv.notify_all()
        self.th.join()

    def _over(self):
        return self.stopped or self.jid in self.jobs.stop_ids

    def _run(self):
        jobs, t0 = self.jobs, time.time()

        def check():   # the wait for the card ends with a Stop, and with the run's own end (abort)
            if self.stopped:
                raise Stopped()
            jobs._check(self.jid)

        try:
            with jobs._card("vision:" + self.jid + ":first", check=check, poll=jobs.poll):
                threads = [threading.Thread(target=self._work, daemon=True, name=f"erase-first-{i}")
                           for i in range(self.slots)]
                for th in threads:
                    th.start()
                for th in threads:
                    th.join()
        except Stopped:
            pass
        except Exception as e:   # noqa: BLE001 - the pages are the stage's then, after the translation
            jobs.log(f"[transapp] {self.jid}: erasing next to the translation failed ({type(e).__name__}); "
                     "the pages are erased after the translation")
        finally:
            with self.cv:   # a page nobody erased (no worker left for it, a Stop, a fault above): not erased here
                for p, st in self.state.items():
                    if st is None:
                        self.state[p] = False
                self.todo, self.after = [], {}
            if self.out["pages"]:
                jobs.log(f"[transapp] {self.jid}: {self.out['pages']} of {len(self.state)} pages erased next to the "
                         f"translation ({self.slots} workers, {round(time.time() - t0, 1)} s)")

    def _work(self):
        """One worker: the next page not taken, until none is left (or the run is over, or this worker has ended:
        the others take what is left)."""
        w = _EraseProc(self.jobs, self.jid)
        try:
            while not w.broken:
                with self.cv:
                    if self.stopped or not self.todo:
                        return
                    page = self.todo.pop(0)
                ok = False
                try:
                    ok = w.erase(page, self._over, self.LIMIT)
                except Exception as e:   # noqa: BLE001
                    self.jobs.log(f"[transapp] {self.jid} page {page}: erasing next to the translation failed "
                                  f"({type(e).__name__}); erased after the translation")
                finally:   # (also when a line above fails itself: the page is never left without an answer)
                    self._done(page, ok)
        finally:
            w.end(self._over())

    def _done(self, page, ok):
        with self.cv:
            self.state[page] = bool(ok)
            fn = self.after.pop(page, None)
            if ok:
                self.out["pages"] += 1
        if not ok:
            return   # (a translated page that waited for this erase is left to the stages after the translation)
        for f in (self.each, fn):
            if f is None:
                continue
            try:
                f(page)
            except BaseException as e:   # noqa: BLE001 - kept for close(): the run ends with it (a line's error the
                with self.cv:            # planner kept, a Stop), as when the translation's own thread handed it on
                    self.errors.append(e)


class _Letterer:
    """Letters translated pages on the CPU while the translator model translates the next ones. One helper thread; each run
    takes every page queued so far in one worker process (the worker starts in about a second). A page it fails on is
    lettered again by the normal 🔤 stage at the end. Each run takes its turn against the model's load (Jobs._side_turn):
    the leftover check after each page may use the graphics card."""

    def __init__(self, jobs, jid):
        self.jobs, self.jid = jobs, jid
        self.todo, self.closed = [], False
        # ⚡ a card that is not exclusive: ONE worker for the whole translation, the pages handed to it on its
        # stdin as they come (`typeset <project> -`, worker/typeset.serve). Each run of its own paid the start again —
        # the imports and the leftover check's first model loads, about 9.5 s on the L40S, 5 runs a 7-page Japanese
        # project. On an exclusive card each run takes its turn against the model's load
        # (_side_turn), so a worker kept open would hold the card: there, a worker per run as before.
        self.keep = not getattr(jobs.gate, "exclusive", True)
        self.proc, self.reader, self.broken = None, None, False
        # ⚡ gpu.letter_workers > 1 (keep mode only): that many kept workers side by side, each taking the
        # next page once its last one is answered (_side_work). One kept worker letters a Japanese page in about 4.4 s
        # (12 GB card) while the translation hands pages on faster, so the lettering ran on alone after it. A second
        # worker starts only while every started one has a page in hand (each holds its own check models).
        self.slots = jobs.letter_workers() if self.keep else 1
        self.side, self.side_procs, self.side_threads = [], [], []   # pages not taken yet; the workers; their threads
        self.side_idle, self.side_live, self.side_end, self.side_done = 0, 0, False, 0
        self.cv = threading.Condition()
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def add(self, page):
        with self.cv:
            self.todo.append(page)
            self.cv.notify_all()

    CLOSE_WAIT = 600.0   # close(): seconds the end of the lettering is waited for (_end_side keeps under it)

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        self.th.join(timeout=self.CLOSE_WAIT)

    def _loop(self):
        try:
            self._runs()
        finally:
            self._end_kept()

    def _runs(self):
        while True:
            with self.cv:
                while not self.todo and not self.closed:
                    self.cv.wait()
                if not self.todo:
                    return
                # An empty first page comes here before the model's first load. On an exclusive card that load would
                # wait for this worker (Jobs._side_turn), and the load is what the translation waits for; the lettering
                # has time. So it holds until the model has started (or the translation is over).
                while not self.closed and self.jobs._load_ahead():
                    self.cv.wait(0.25)
                if self.keep and not self.broken:
                    pages, self.todo = self.todo, []
                else:
                    pages = None
            if pages is not None:
                if self._feed(pages):
                    continue
                with self.cv:   # the kept worker is gone: these pages go in a run of their own, as on an exclusive card
                    self.todo = pages + self.todo
            # the worker's turn against the model's load (its leftover check may use the card); the pages are taken
            # once the turn is ours, so the ones queued while it waited go in the same run
            with self.jobs._side_turn():
                with self.cv:
                    pages, self.todo = self.todo, []
                try:
                    p = subprocess.Popen(self.jobs._worker_cmd(self.jid, "typeset", pages), stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True, env=self.jobs._worker_env(),
                                         cwd=config.REPO, start_new_session=True)
                    for line in p.stdout:
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(ev, dict) and ev.get("stage") == "lettering" and "page" in ev:
                            self.jobs.notify("project", {"id": self.jid, "state": "translating", "lettered": ev.get("name")})
                    p.wait()
                except Exception as e:
                    self.jobs.log(f"[transapp] lettering next to the translation failed: {e}")

    def _feed(self, pages):
        """Keep mode: the pages to the kept-open worker (started with the first ones). False when it cannot take them
        (it did not start, it ended, its stdin is closed): the caller letters them in a run of their own, and so every
        later page (self.broken). Pages it took and then could not letter (it failed on one, or ended) have no picture
        yet: the 🔤 stage after the translation letters them."""
        if self.slots > 1:
            return self._deal(pages)
        if self.proc is None:
            try:
                self.proc = subprocess.Popen(self.jobs._worker_cmd(self.jid, "typeset", ["-"]), stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                             env=self.jobs._worker_env(), cwd=config.REPO, start_new_session=True)
            except Exception as e:
                self.broken = True
                self.jobs.log(f"[transapp] lettering next to the translation: one worker for the project did not "
                              f"start ({type(e).__name__}); a worker per run")
                return False
            self.reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True)
            self.reader.start()
        if self.proc.poll() is not None:
            self.broken = True
            return False
        try:
            self.proc.stdin.write("".join(p + "\n" for p in pages))
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            self.broken = True
            return False

    def _read(self, proc):
        """The kept worker's lines: each lettered page tells the page; a page it could not letter is logged (its kind
        only); the end of its output = it has ended (self.broken: later pages go in runs of their own)."""
        try:
            for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("stage") == "lettering" and "page" in ev:
                    self.jobs.notify("project", {"id": self.jid, "state": "translating", "lettered": ev.get("name")})
                elif ev.get("failed"):
                    self.jobs.log(f"[transapp] {self.jid} page {ev.get('failed')}: lettering next to the translation "
                                  f"failed ({ev.get('why')}); lettered after the translation")
        except Exception:
            pass
        finally:
            self.broken = self.broken or not self.closed or proc.poll() not in (None, 0)
            with self.cv:
                self.cv.notify_all()

    LIMIT = 600.0   # side by side: seconds one page may take; then its worker is ended and the page left to the 🔤 stage

    def _over(self):
        return self.jid in self.jobs.stop_ids

    def _deal(self, pages):
        """Side by side: the pages to the list the workers take from, and a new worker (its thread now, its process
        with its first page) while more pages wait than workers are free and fewer than gpu.letter_workers were
        started. False once every worker started has ended: the caller letters the pages in runs of their own, and
        every later page (self.broken), as with one kept worker. A worker that ended is not replaced."""
        with self.cv:
            if self.side_threads and not self.side_live:
                self.broken = True
                return False
            self.side.extend(pages)
            while len(self.side) > self.side_idle and len(self.side_threads) < self.slots:
                w = _LetterProc(self.jobs, self.jid)
                th = threading.Thread(target=self._side_work, args=(w,), daemon=True,
                                      name=f"letter-{len(self.side_threads)}")
                self.side_procs.append(w)
                self.side_threads.append(th)
                self.side_live += 1
                self.side_idle += 1   # (free until it takes its first page)
                th.start()
            self.cv.notify_all()
        return True

    def _side_work(self, w):
        """One worker side by side: the next page waiting, until none is left and the translation is over. A page it
        could not letter (it failed on it, took too long, or the worker ended) has no picture: the 🔤 stage after the
        translation letters it. When it ended, the others take what is left; when no worker is left, the pages still
        waiting go to runs of their own (_runs), as with one kept worker (not on a Stop)."""
        try:
            while not w.broken:
                with self.cv:
                    while not self.side and not self.side_end:
                        self.cv.wait()
                    if not self.side:
                        return
                    page = self.side.pop(0)
                    self.side_idle -= 1
                try:
                    if w.erase(page, self._over, self.LIMIT):
                        with self.cv:
                            self.side_done += 1
                except Exception as e:   # noqa: BLE001 - the page is the 🔤 stage's then
                    self.jobs.log(f"[transapp] {self.jid} page {page}: lettering next to the translation failed "
                                  f"({type(e).__name__}); lettered after the translation")
                finally:
                    with self.cv:
                        self.side_idle += 1
        finally:
            w.end(self._over())
            with self.cv:
                self.side_idle -= 1
                self.side_live -= 1
                if not self.side_live:
                    self.broken = True
                    if not self._over():
                        self.todo = self.side + self.todo
                    self.side = []
                self.cv.notify_all()

    # _end_side: the workers' own end waited for END_WAIT s; then every one still at work asked to end at once and given
    # END_KILL s in all before it is killed; then their threads END_JOIN s. In all under CLOSE_WAIT, so close() never
    # returns (and the 🔤 stage never starts on a page) while a worker may still write it (one at a
    # time, 10 s each, two workers took up to 625 s).
    END_WAIT, END_KILL, END_JOIN = 570.0, 10.0, 15.0

    def _end_side(self):
        """Side by side, the translation over (or stopped): the workers letter the pages still waiting and end; waited
        for END_WAIT s, then the ones still at work are ended (their page is left to the 🔤 stage, which must not find a
        worker still writing it): all asked at once, killed after END_KILL s, so the whole end stays under close()."""
        with self.cv:
            self.side_end = True
            self.cv.notify_all()
        t_end = time.time() + self.END_WAIT
        for th in list(self.side_threads):
            th.join(timeout=max(0.0, t_end - time.time()))
        for w in self.side_procs:
            w.stop()
        t_kill = time.time() + self.END_KILL
        for w in self.side_procs:
            p = w.proc
            if p is None:
                continue
            try:
                p.wait(timeout=max(0.0, t_kill - time.time()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            except OSError:
                pass
        for th in list(self.side_threads):
            th.join(timeout=max(0.0, t_kill + self.END_JOIN - time.time()))
        if self.side_threads:
            self.jobs.log(f"[transapp] {self.jid}: {self.side_done} pages lettered next to the translation "
                          f"({len(self.side_threads)} of {self.slots} workers)")

    def _end_kept(self):
        """Keep mode, the translation over (or stopped): the kept worker's stdin closed, so it letters what it took and
        ends; waited for (as a run of its own is), at most 600 s, then ended."""
        if self.slots > 1:
            self._end_side()
            return
        p = self.proc
        if p is None:
            return
        try:
            p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=600)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        if self.reader is not None:
            self.reader.join(timeout=10)
