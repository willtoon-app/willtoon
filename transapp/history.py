# SPDX-License-Identifier: AGPL-3.0-only
"""One undo / redo history per page (CONTRACT: the page history), shared by the local app and the hosted GPU job.

Per page, in the project folder:

    hist/<page>.json            {"v": 1, "seq": n, "cursor": k, "base": {"t", "parts"}, "steps": [{"id", "who", "what", "n"?, "t", "parts"}]}
    hist/<page>/<id>.text.json  {"layout": …, "trans": …}: the page's layout/<page>.json + trans/<page>.json after the step
    hist/<page>/<id>.mask_text.png, <id>.mask_bubbles.png
                                the reader's masks (masks/<page>_text.png, _bubbles.png), only with the base, a re-read, an
                                added box and a text step after which they are not the last saved ones: an older layout
                                needs its own masks to be erased and lettered again
    hist/<page>/<id>.draw.json, <id>.draw.<mul|top|frames>.png
                                the page's drawing after the step ("no drawing" is a snapshot too)

A step keeps the state after it, only for the parts it changed ("text", "draw"); the base's snapshots have the id "base"
(the first pass's result; nothing below it). The state at cursor k = per part the newest snapshot among the base and
steps[0 … k-1]; steps[k …] are the undone ones. A new step drops them; more than DEPTH steps fold the oldest into the base.
A "hide" / "show" step (part "hide", no snapshot files) only records that the page was hidden / shown again: its undo
gives the other mark back, its redo the same one (move() answers `hide`); the mark itself lives in the project's job.json.
`who` is a label ("user", "agent", "model"), never an access rule. This module only keeps the files: the caller (jobs.py)
decides when the page is locked and letters the page again after a text part was put back.
"""
import copy
import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time

from . import draw

DEPTH = 30                                  # steps kept per page; older ones fold into the base
WHO = ("user", "agent", "model")
WHAT = ("edit", "frames", "line", "retranslate", "reread", "addbox", "draw", "draw_clear",
        "replace", "names",             # … a find-and-replace / a name change over the project (n = lines changed)
        "hide", "show",                 # … the page hidden from the reader and every export / shown again
        "letter")                       # … lines' own lettering set or removed, nothing else (n = lines)
PARTS = ("text", "draw")
HIDE = "hide"                               # a hide / show step's one part: no snapshot, the step itself says the mark
WHO_HEADER = "X-Willtoon-Who"               # local requests: "agent" from the agent bridge, anything else = the user
MASKS = (("text", "mask_text"), ("bubbles", "mask_bubbles"))   # masks/<page>_<kind>.png -> <id>.<name>.png
DRAW_STEPS = ("draw", "draw_clear")
STEP_ID = re.compile(r"s\d{4,}\Z")           # a step's id as record() makes it
_MAIN = {"text.": "text.json", "draw.": "draw.json"}   # a part's main snapshot file (_fold)
# ↶ ↷ a step's saved page (History.box_* / rec_*, kept only where Jobs.box_undo is on): the page's files a step changes,
# by the name the record gives each (its folder, what follows the page's name)
BOX_FILES = (("layout.json", "layout", ".json"), ("trans.json", "trans", ".json"),
             ("mask_text.png", "masks", "_text.png"), ("mask_bubbles.png", "masks", "_bubbles.png"),
             ("clean.png", "clean", ".png"), ("clean.json", "clean", ".json"), ("out.png", "out", ".png"),
             ("fit.json", "out", "_fit.json"), ("left.json", "out", "_left.json"), ("facts.json", "out", "_facts.json"))
BOX_NAMES = tuple(n for n, _, _ in BOX_FILES)
BOX_REC = "box.json"                        # hist/<page>/<id>.box.json: the record of step <id> (its saved page)
BOX_STANDIN = "-"                           # box_ready's mark for an empty file its caller names a stand-in
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
BLOB_RE = re.compile(r"[0-9a-f]{64}\.(png|json)\Z")   # hist/<page>/<name>.png | .json: a kept content (a blob, _blob)
# the blobs one page's records may name together (plaintext bytes); beyond it the records of the steps farthest from
# the cursor go (their ↶ / ↷ letters the page again, free all the same: Jobs.hist_plan). 256 MiB holds more states of a
# large page than the DEPTH steps it keeps
REC_BYTES = 256 * 1024 * 1024
# ... and all the pages of one project together (rec_cap_all, after every change that keeps a saved page): beyond it
# the records of the oldest steps go first, the ones just made last. 4 GiB holds several hundred states of large pages
REC_PROJECT_BYTES = 4 * 1024 * 1024 * 1024


class HistoryError(ValueError):
    """A refused history request: code = history_locked | no_undo | no_redo | no_page; status = the HTTP status;
    locked = the reason when the page is locked."""

    def __init__(self, code, msg, status=409, locked=""):
        super().__init__(msg)
        self.code, self.status, self.locked = code, status, locked

    def answer(self):
        out = {"error": str(self), "code": self.code}
        if self.code == "history_locked":
            out["locked"] = self.locked
        return out


def who_from(value):
    """A request's who-label: "agent" only when it says so; "model" never comes from outside."""
    return "agent" if str(value or "").strip().lower() == "agent" else "user"


def check_page(page):
    try:
        return draw.check_page(page)
    except draw.DrawError:
        raise HistoryError("no_page", "no such page in this project", 404) from None


# ---------------------------------------------------------------- the per-page lock (a step is one unit of work)
_locks = draw.Locks(threading.RLock)


def page_lock(project_dir, page):
    return _locks((os.path.realpath(project_dir), page))


# ---------------------------------------------------------------- small file helpers
def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _write_json(path, obj, indent=None):
    _write_bytes(path, json.dumps(obj, ensure_ascii=False, indent=indent).encode("utf-8"))


def _copy(src, dst):
    """A file copied through a temp file (the reader writes its masks in place, so never a hard link)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _brings(was, lay):
    """Does the layout `lay` hold a block that the layout `was` lacks? Then the masks go in before it: should the app end
    between the two, a mask may hold letters of no text, but no text is without its letters in the mask (the erase would
    never find them). A text that goes: the layout first, for the same reason."""
    had = {b.get("id") for b in (was or {}).get("blocks") or []}
    return any(b.get("id") not in had for b in (lay or {}).get("blocks") or [])


def _same_file(a, b):
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            return fa.read() == fb.read()
    except OSError:
        return False


def strip_marks(trans):
    """A copy of a trans file without the "waiting for the model" marks (a snapshot never holds one)."""
    t = copy.deepcopy(trans) if isinstance(trans, dict) else {"units": {}, "names": {}}
    for v in (t.get("units") or {}).values():
        if isinstance(v, dict):
            v.pop("redo", None)
            v.pop("hint", None)   # (the comment that goes to the translator with a marked line's redo)
    return t


def _valid(idx):
    if not isinstance(idx, dict) or idx.get("v") != 1 or not isinstance(idx.get("steps"), list) \
            or not isinstance(idx.get("base"), dict):
        return None
    # a step's id goes into file names (snap): only the ids this module makes are kept
    steps = [s for s in idx["steps"] if isinstance(s, dict) and isinstance(s.get("id"), str) and STEP_ID.match(s["id"])
             and isinstance(s.get("parts"), list)]
    cur = idx.get("cursor")
    cur = cur if isinstance(cur, int) and not isinstance(cur, bool) else len(steps)
    idx["steps"], idx["cursor"] = steps, max(0, min(len(steps), cur))
    idx["seq"] = idx.get("seq") if isinstance(idx.get("seq"), int) else len(steps)
    idx["base"]["parts"] = [p for p in idx["base"].get("parts") or [] if p in PARTS]
    return idx


# ---------------------------------------------------------------- one project's histories
class History:
    """The histories of one project folder. `drawings` = the folder's drawing layers belong to this caller (the local
    app); without them (the hosted GPU job) only the text part is kept."""

    def __init__(self, project_dir, drawings=True, names=None, caps=None):
        """`names`: the project's key for the names of the saved pages' blobs (_blob); None: a blob is named by its
        content's sha256. `caps`: (REC_BYTES, REC_PROJECT_BYTES) of this caller; None: those."""
        self.dir = project_dir
        self.parts = PARTS if drawings else ("text",)
        self.names = bytes(names) if names else None
        self.caps = caps

    # ------------------------------------------------ paths
    def index_path(self, page):
        return os.path.join(self.dir, "hist", check_page(page) + ".json")

    def snap(self, page, sid, name):
        return os.path.join(self.dir, "hist", check_page(page), f"{sid}.{name}")

    def lock(self, page):
        return page_lock(self.dir, check_page(page))

    def lettered(self, page):
        return os.path.isfile(os.path.join(self.dir, "out", check_page(page) + ".png"))

    def index(self, page):
        """The page's history index, or None (no history yet: an old project, or a page not lettered yet)."""
        return _valid(_read_json(self.index_path(page)))

    def _save(self, page, idx):
        _write_json(self.index_path(page), idx, indent=1)

    # ------------------------------------------------ the page's state
    def text_state(self, page):
        """{"layout", "trans"} as they are on disk now (trans without waiting marks)."""
        lay = _read_json(os.path.join(self.dir, "layout", check_page(page) + ".json"))
        tr = _read_json(os.path.join(self.dir, "trans", page + ".json"))
        return {"layout": lay if isinstance(lay, dict) else None, "trans": strip_marks(tr) if isinstance(tr, dict) else None}

    def _snap_text(self, page, sid, masks):
        _write_json(self.snap(page, sid, "text.json"), self.text_state(page))
        if masks:
            for kind, name in MASKS:
                src = os.path.join(self.dir, "masks", f"{page}_{kind}.png")
                if os.path.isfile(src):
                    _copy(src, self.snap(page, sid, name + ".png"))
                else:
                    _remove(self.snap(page, sid, name + ".png"))

    def _snap_draw(self, page, sid):
        draw.copy_out(self.dir, page, self.snap(page, sid, "draw"))

    def _snapshot(self, page, sid, parts, masks=False):
        for p in parts:
            if p == "text":
                self._snap_text(page, sid, masks)
            elif p == "draw":
                self._snap_draw(page, sid)

    def _drop_files(self, page, sid):
        d = os.path.join(self.dir, "hist", check_page(page))
        try:
            names = os.listdir(d)
        except OSError:
            return
        for n in names:
            if n.startswith(sid + "."):
                _remove(os.path.join(d, n))

    @staticmethod
    def _newest(idx, part, k):
        for s in reversed(idx["steps"][:k]):
            if part in s["parts"]:
                return s["id"]
        return "base" if part in idx["base"]["parts"] else None

    def _in_force(self, page, idx, part, k):
        """Like _newest, but a step whose snapshot file is gone (a stop between two writes) is passed over: the next
        older one is in force."""
        name = "text.json" if part == "text" else "draw.json"
        for s in reversed(idx["steps"][:k]):
            if part in s["parts"] and os.path.isfile(self.snap(page, s["id"], name)):
                return s["id"]
        return "base" if part in idx["base"]["parts"] else None

    def _masks_at(self, page, idx, k):
        for s in reversed(idx["steps"][:k]):
            if "text" in s["parts"] and os.path.isfile(self.snap(page, s["id"], MASKS[0][1] + ".png")):
                return s["id"]
        return "base" if os.path.isfile(self.snap(page, "base", MASKS[0][1] + ".png")) else None

    def _masks_moved(self, page, idx):
        """Are the page's masks other ones than the newest saved at the cursor? Whatever changed them (a box taken away, a
        change whose own step was never written because the app ended), the next text step keeps them with its lines: put
        back over an older mask, a line's letters would be missing in it, and no erase would find them."""
        mid = self._masks_at(page, idx, idx["cursor"])
        for kind, name in MASKS:
            p = os.path.join(self.dir, "masks", f"{page}_{kind}.png")
            if os.path.isfile(p) and not (mid and _same_file(self.snap(page, mid, name + ".png"), p)):
                return True
        return False

    # ------------------------------------------------ base, steps
    def ensure_base(self, page, parts=None):
        """Before the first change of a page without a history: its present state becomes the base (only when the page
        is lettered; a page that is not has nothing to go back to). A part the base lacks (and no step holds yet) is
        added from the present state — the text only once the page is lettered (a history begun by a hide / show step
        of a page not lettered yet holds no text until then). -> True when something was written."""
        parts = [p for p in (parts or self.parts) if p in self.parts]
        with self.lock(page):
            idx = self.index(page)
            if idx is None:
                if not self.lettered(page):
                    return False
                self._snapshot(page, "base", parts, masks=True)
                self._save(page, {"v": 1, "seq": 0, "cursor": 0, "base": {"t": time.time(), "parts": list(parts)},
                                  "steps": []})
                return True
            missing = [p for p in parts if p not in idx["base"]["parts"] and not any(p in s["parts"] for s in idx["steps"])]
            if "text" in missing and not self.lettered(page):
                missing.remove("text")
            if not missing:
                return False
            self._snapshot(page, "base", missing, masks=True)
            idx["base"]["parts"] = [p for p in PARTS if p in idx["base"]["parts"] or p in missing]
            self._save(page, idx)
            return True

    def record(self, page, who, what, parts, n=None, masks=False, wait=False):
        """A step after a change: the state of `parts` as it is now. A text part equal to the state in force is left out
        (nothing changed); no part left = no step. A page without a history gets its base instead (the change is part
        of what it starts from). The undone steps go first; more than DEPTH fold the oldest into the base. `wait`: the
        page is not lettered after it, it waits for its quote (waits, wait_take).
        -> the step, or None."""
        if who not in WHO:
            who = "user"
        if what not in WHAT:
            raise ValueError(f"unknown step: {what}")
        parts = [p for p in PARTS if p in parts and p in self.parts]
        with self.lock(page):
            idx = self.index(page)
            if idx is None:
                self.ensure_base(page)
                return None
            missing = [p for p in parts if self._newest(idx, p, idx["cursor"]) is None]
            if missing:   # a part never snapshotted: the present state is all there is (it becomes the base's)
                self.ensure_base(page, missing)
                idx = self.index(page)
                parts = [p for p in parts if p not in missing]
            if "text" in parts:
                sid = self._in_force(page, idx, "text", idx["cursor"])
                if _read_json(self.snap(page, sid, "text.json")) == self.text_state(page):
                    parts.remove("text")
            if not parts:
                return None
            return self._append(page, idx, who, what, parts, n, masks, wait)

    def record_hide(self, page, who, hidden):
        """A "hide" (hidden=True) or "show" step: the page was just hidden from / shown again in the reader and the
        exports (the caller wrote the mark). A page without a history starts one here: its base from the present state
        when it is lettered, else an empty base (a page hidden before the run is never translated, and its undo still
        works). -> the step."""
        if who not in WHO:
            who = "user"
        with self.lock(page):
            idx = self.index(page)
            if idx is None:
                if not self.ensure_base(page):
                    self._save(page, {"v": 1, "seq": 0, "cursor": 0, "base": {"t": time.time(), "parts": []}, "steps": []})
                idx = self.index(page)
            step = self._append(page, idx, who, "hide" if hidden else "show", [HIDE])
            self._rec_gc(page)   # (the blobs only the redo steps it dropped, or a step folded, named go now)
            return step

    def _append(self, page, idx, who, what, parts, n=None, masks=False, wait=False):
        """The step itself (record / record_hide, under the page's lock): the redo tail goes, the parts' snapshots are
        written, more than DEPTH steps fold the oldest into the base. -> the step."""
        tail = [s["id"] for s in idx["steps"][idx["cursor"]:]]   # the redo tail goes
        del idx["steps"][idx["cursor"]:]
        idx["seq"] += 1
        sid = f"s{idx['seq']:04d}"
        # files of this id from a step whose index was never saved (a stop after its files, before the index) are not
        # this step's: they go before its own are written (a mask or a record left there would pass for this step's)
        self._drop_files(page, sid)
        self._snapshot(page, sid, parts, masks="text" in parts and (masks or self._masks_moved(page, idx)))
        step = {"id": sid, "who": who, "what": what, "t": time.time(), "parts": parts}
        if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
            step["n"] = n
        if wait:
            step["wait"] = True
        idx["steps"].append(step)
        idx["cursor"] = len(idx["steps"])
        # the index first, then the files it no longer names: a stop between the two leaves files nobody reads,
        # never an index that names files that are gone
        self._save(page, idx)
        for old in tail:
            self._drop_files(page, old)
        while len(idx["steps"]) > DEPTH:
            if self._wait_at(idx) == 0:
                self._wait_hold(page, idx)
                continue
            self._fold(page, idx)
            self._save(page, idx)
        return step

    def _fold(self, page, idx):
        """The oldest step becomes the base: its snapshots replace the base's for its parts (its masks, when it has
        them, replace the base's masks)."""
        s = idx["steps"].pop(0)
        d = os.path.join(self.dir, "hist", page)
        own = [n[len(s["id"]) + 1:] for n in os.listdir(d) if n.startswith(s["id"] + ".")] if os.path.isdir(d) else []
        kinds = []
        for p in s["parts"]:   # (a hide / show step has no files: nothing of it moves)
            if p == "text":
                kinds += ["text."] + (["mask_"] if any(r.startswith("mask_") for r in own) else [])
            elif p == "draw":
                kinds += ["draw."]
        # each part's main file first (text.json, draw.json), then the rest
        moved = sorted((rest for rest in own if any(rest.startswith(k) for k in kinds)), key=lambda r: r not in _MAIN.values())
        for rest in moved:   # over the base's file of that name at once; what the base had beyond these goes after
            os.replace(os.path.join(d, s["id"] + "." + rest), os.path.join(d, "base." + rest))
        # Only a part whose main file moved just now drops the base's other files of that part. A fold stopped after its
        # moves and before the index was saved runs again at the next step: the step's files are the base's by then, and
        # a base file it did not just replace may be one of them (removing it would lose the oldest kept state)
        for n in os.listdir(d) if os.path.isdir(d) else []:
            rest = n[5:]
            if n.startswith("base.") and rest not in moved and not n.endswith(".tmp") \
                    and any(rest.startswith(k) and _MAIN["draw." if k == "draw." else "text."] in moved for k in kinds):
                _remove(os.path.join(d, n))
        self._drop_files(page, s["id"])
        idx["base"] = {"t": s.get("t") or time.time(),
                       "parts": [p for p in PARTS if p in idx["base"]["parts"] or p in s["parts"]]}
        idx["cursor"] = max(0, idx["cursor"] - 1)

    # ------------------------------------------------ undo / redo
    def move(self, page, back):
        """Undo (back=True) or redo one step: every part the step named is put back from the snapshot in force at the
        new cursor. -> {"step", "text": None | {"before", "after", "masks"}, "draw": None | the drawing's new rev,
        "hide": None | the page's hidden mark after the move (a hide / show step: the caller writes it)}.
        The caller letters the page again when a text part came back (and erases it again when it must)."""
        with self.lock(page):
            idx = self.index(page)
            cur = idx["cursor"] if idx else 0
            if back and cur == 0:
                raise HistoryError("no_undo", "nothing to undo on this page")
            if not back and (idx is None or cur >= len(idx["steps"])):
                raise HistoryError("no_redo", "nothing to redo on this page")
            step = idx["steps"][cur - 1] if back else idx["steps"][cur]
            k = cur - 1 if back else cur + 1
            out = {"step": step, "text": None, "draw": None, "hide": None}
            for p in step["parts"]:
                if p == HIDE:   # undoing a hide shows the page, undoing a show hides it; a redo makes the step's own mark
                    out["hide"] = (step.get("what") == "hide") != back
                    continue
                sid = self._in_force(page, idx, p, k)
                if p == "text":
                    out["text"] = self._put_text(page, idx, k, sid, back)
                elif p == "draw":
                    try:
                        out["draw"] = draw.copy_in(self.dir, page, self.snap(page, sid, "draw") if sid else None)
                    except draw.DrawError:
                        raise HistoryError("no_undo" if back else "no_redo", "this step's saved drawing is missing", 409) from None
            idx["cursor"] = k
            self._save(page, idx)
            return out

    def restore(self, page):
        """The page's text (and masks) put back as the history has them at the cursor; no step moves. For a page whose
        files a re-translate / re-read took away and did not bring back. -> like move(), with "step": None."""
        with self.lock(page):
            idx = self.index(page)
            if idx is None:
                raise HistoryError("no_undo", "nothing to undo on this page")
            k = idx["cursor"]
            return {"step": None, "text": self._put_text(page, idx, k, self._in_force(page, idx, "text", k)), "draw": None}

    def expect(self, page, back, sid):
        """The caller means step `sid` (its list shows it as the next one to undo / redo): refused (no_undo / no_redo,
        nothing changed) when the page's own next one is another step — a list older than the history never moves a
        step it does not show."""
        with self.lock(page):
            idx = self.index(page)
            cur = idx["cursor"] if idx else 0
            if back:
                nxt = idx["steps"][cur - 1] if cur > 0 else None
            else:
                nxt = idx["steps"][cur] if idx and cur < len(idx["steps"]) else None
            if nxt is None or nxt["id"] != sid:
                raise HistoryError("no_undo" if back else "no_redo",
                                   "this page's history has changed: look at it again (the step "
                                   + ("to undo" if back else "to redo") + " is another one now)")

    def each_text(self, page, fn):
        """Every kept text of the page (the base's and each step's, the undone ones too) as fn may change it: fn({"layout",
        "trans"}) -> was it changed. For lettering the app adds after the lines were stored (transapp/signs_later.py): no
        step is made, the cursor stays."""
        with self.lock(page):
            idx = self.index(page)
            for sid in ["base"] + [s["id"] for s in idx["steps"]] if idx else ():
                f = self.snap(page, sid, "text.json")
                snap = _read_json(f)
                if isinstance(snap, dict) and fn(snap):
                    _write_json(f, snap)

    def text_in_force(self, page):
        """The text snapshot in force at the cursor ({"layout", "trans"}), or None."""
        idx = self.index(page)
        sid = self._in_force(page, idx, "text", idx["cursor"]) if idx else None
        snap = _read_json(self.snap(page, sid, "text.json")) if sid else None
        return snap if isinstance(snap, dict) else None

    def _put_text(self, page, idx, k, sid, back=True):
        snap = _read_json(self.snap(page, sid, "text.json")) if sid else None
        if not isinstance(snap, dict) or not isinstance(snap.get("layout"), dict) or not isinstance(snap.get("trans"), dict):
            raise HistoryError("no_undo" if back else "no_redo", "this step's saved text is missing", 409)
        before = self.text_state(page)
        mid = self._masks_at(page, idx, k)
        masks = [(self.snap(page, mid, name + ".png"), os.path.join(self.dir, "masks", f"{page}_{kind}.png"))
                 for kind, name in MASKS] if mid else []
        masks = [(src, dst) for src, dst in masks if os.path.isfile(src) and not _same_file(src, dst)]
        if masks:   # (the erased page goes before its masks do: two readings can number their lines alike, and then its
            # report could not say that it is the other reading's, should the app end before the erase that follows)
            _remove(os.path.join(self.dir, "clean", page + ".png"))
        first = _brings(before.get("layout"), snap["layout"])
        for src, dst in masks if first else ():
            _copy(src, dst)
        _write_json(os.path.join(self.dir, "layout", page + ".json"), snap["layout"], indent=1)
        _write_json(os.path.join(self.dir, "trans", page + ".json"), snap["trans"], indent=1)
        for src, dst in () if first else masks:
            _copy(src, dst)
        return {"before": before, "after": snap, "masks": bool(masks)}

    def undo_drawing(self, page):
        """The old drawing undo: the newest step, only when it is a drawing step that is not undone yet."""
        with self.lock(page):
            if not self.drawing_undo(page):
                raise HistoryError("no_undo", "the newest change of this page is not a drawing change that can be undone")
            return self.move(page, True)

    def drawing_undo(self, page):
        idx = self.index(page)
        return bool(idx and idx["steps"] and idx["cursor"] == len(idx["steps"]) and idx["steps"][-1].get("what") in DRAW_STEPS)

    # ------------------------------------------------ what callers show
    def view(self, page, locked=""):
        """The routes' answer: {page, cursor, steps: [{id, who, what, n?, t, undone}], can_undo, can_redo, locked}."""
        idx = self.index(page) or {"cursor": 0, "steps": []}
        steps = []
        for i, s in enumerate(idx["steps"]):
            e = {"id": s["id"], "who": s.get("who", "user"), "what": s.get("what", "edit"), "t": s.get("t")}
            if "n" in s:
                e["n"] = s["n"]
            e["undone"] = i >= idx["cursor"]
            steps.append(e)
        return {"page": page, "cursor": idx["cursor"], "steps": steps, "can_undo": idx["cursor"] > 0 and not locked,
                "can_redo": idx["cursor"] < len(idx["steps"]) and not locked, "locked": locked}

    def summary(self, page, locked=""):
        """The project detail's per-page `hist`: {undo, redo, locked, n}."""
        idx = self.index(page) or {"cursor": 0, "steps": []}
        return {"undo": idx["cursor"] > 0 and not locked, "redo": idx["cursor"] < len(idx["steps"]) and not locked,
                "locked": locked, "n": len(idx["steps"])}

    # ------------------------------------------------ ↶ ↷ a step's saved page (Jobs.box_undo; off unless switched on)
    # Every step that letters the page keeps the page's files (BOX_FILES) as they were before it and as it left them, so
    # that ↶ / ↷ of that step puts them back exactly, with no erase and no lettering. hist/<page>/<id>.box.json =
    # {"v": 2, "pre": {name: sha256 | null}, "post": {name: sha256 | null}, "size": {sha256: bytes}, "t": the step's
    # time} (null: no such file; t binds the record to its step: an id a later step took again after a stop never
    # inherits a record, _box_rec). Each content is kept once per page, whatever the steps that name it, as the blob hist/<page>/<name>.png
    # or .json (<name>: the HMAC of the page's name and its sha256 under the project's `names` key, _blob; like a git
    # object: the state after a step is the state before the next one, kept once; ↶ / ↷ write no new blob). The blobs
    # are written before the change (rec_keep) and after its lettering (rec_seal), the record last: a stop before it
    # leaves blobs no record names (they go at the page's next seal), never a record without its blobs.
    # A step moves this way only while the page's files are exactly the ones its record names for that side and the
    # other side's blobs are there (box_ready, hashed): anything else (a step without a record, the page changed since,
    # a blob that is not there) leaves the step to move(), which letters the page again. A record goes with its step (a
    # dropped redo side, a fold: _drop_files); the page's records over REC_BYTES of blobs go farthest from the cursor
    # first (_rec_cap). v 1 = an added box's record from before ({"v": 1, "unit", "pre", "post", "kept"}, the step's
    # copies <id>.pre.<name> / <id>.post.<name> of the files it changed, the post ones written by its first ↶): read and
    # moved as before, never written any more.
    def _box_at(self, page, name):
        d, rest = next((d, rest) for n, d, rest in BOX_FILES if n == name)
        return os.path.join(self.dir, d, page + rest)

    @staticmethod
    def _box_sum(path, standin=None):
        """The file's sha256, None when there is none; BOX_STANDIN for an empty file that `standin(path)` names a
        stand-in (one its caller left for a stored file with content that it did not fetch: a picture or a blob, never
        one of the page's lines, which every task fetches)."""
        try:
            if standin is not None and os.path.getsize(path) == 0 and standin(path):
                return BOX_STANDIN
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            return h.hexdigest()
        except FileNotFoundError:
            return None

    def _blob(self, page, sha, name):
        """The blob that keeps `sha`, the content of the page's file `name` (BOX_FILES). Under the project's `names` key
        it is named by the HMAC-SHA-256 of the page's name and `sha` (the hosted store sees the names: a content's own
        hash there would let it match a page with the same page elsewhere, or with a picture someone has; the page's
        name in it: two pages of one project that hold the same file do not share a name either)."""
        if self.names:
            sha = hmac.new(self.names, (page + "\0" + sha).encode("utf-8"), hashlib.sha256).hexdigest()
        return os.path.join(self.dir, "hist", page, sha + (".png" if name.endswith(".png") else ".json"))

    def _box_rec(self, page, s):
        """Step s's record (BOX_REC, v 1 or v 2), or None (none, or not of this shape, or a v 2 record that is not this
        step's own: its `t` is not the step's - a record a stopped task left under an id a later step took again is
        never that step's saved page)."""
        rec = _read_json(self.snap(page, s["id"], BOX_REC))
        if not isinstance(rec, dict) or rec.get("v") not in (1, 2) or isinstance(rec.get("v"), bool):
            return None
        if rec["v"] == 2 and (not isinstance(rec.get("t"), (int, float)) or isinstance(rec.get("t"), bool)
                              or rec["t"] != s.get("t")):
            return None
        if rec["v"] == 1 and not isinstance(rec.get("kept"), bool):
            return None
        for side in ("pre", "post"):
            v = rec.get(side)
            if not isinstance(v, dict) or set(v) != set(BOX_NAMES) \
                    or not all(x is None or (isinstance(x, str) and SHA_RE.match(x)) for x in v.values()):
                return None
        if rec["v"] == 2:
            size = rec.get("size")
            if not isinstance(size, dict) or not all(
                    isinstance(k, str) and SHA_RE.match(k) and isinstance(n, int) and not isinstance(n, bool) and n >= 0
                    for k, n in size.items()) \
                    or not all(x in size for x in History._rec_blobs(rec)):
                return None
        return rec

    @staticmethod
    def _rec_blobs(rec):
        """The blobs a v 2 record needs: {sha: the file name}, of the files its step changed (both sides); of a `wait`
        step (`whole`) every file of the page before it: what else changes until the page is lettered is not known yet."""
        return {rec[side][n]: n for side in ("pre", "post") for n in BOX_NAMES
                if rec[side][n] and (rec["pre"][n] != rec["post"][n] or (side == "pre" and rec.get("whole") is True))}

    def _box_copy(self, page, sid, rec, side, name):
        """Where step sid's record keeps `side`'s content of `name`: its blob (v 2), the step's copy (v 1)."""
        if rec["v"] == 2:
            return self._blob(page, rec[side][name], name)
        return self.snap(page, sid, side + "." + name)

    def _rec_store(self, page):
        """The page's files of BOX_FILES as they are now, each kept as its blob (one already there is not written again:
        an empty one stands in for a stored blob the caller did not fetch). -> ({name: sha | None}, {sha: bytes},
        [the blobs written])."""
        sums, size, wrote = {}, {}, []
        for name in BOX_NAMES:
            src = self._box_at(page, name)
            s = self._box_sum(src)
            sums[name] = s
            if s is None:
                continue
            size[s] = os.path.getsize(src)
            dst = self._blob(page, s, name)
            try:
                have = os.path.getsize(dst)
            except OSError:
                have = None
            if have is None or (have != size[s] and have != 0):
                _copy(src, dst)
                wrote.append(os.path.basename(dst))
        return sums, size, wrote

    def rec_keep(self, page):
        """Before a change of the page (a lettered page the model owes nothing; the caller checks): its files as they
        are now, kept as blobs, and what rec_seal checks the step against. -> {"seq", "pre", "size", "text", "wrote"},
        or None (the page has no history yet: the change becomes part of its base)."""
        page = check_page(page)
        with self.lock(page):
            idx = self.index(page)
            if not idx:
                return None
            pre, size, wrote = self._rec_store(page)
            return {"seq": idx["seq"], "pre": pre, "size": size, "text": self.text_state(page), "wrote": wrote}

    def rec_seal(self, page, keep, unit=None):
        """After a change of the page and its lettering: the record of the step it made, from rec_keep's `keep`. Only
        when the history agrees with the files: that step is the only one made since the keep and the newest (the
        cursor right after it), its own text is the page's now and the text in force below it is the kept page's. A box
        added without its translation (`unit` = the box's line id): the model's "line" step that translated it right
        after becomes part of the box's step first (_box_fold), and the step must hold that box. The same for a change
        whose own step is followed by the model's "line" step (a line's source corrected, or another line typed, and
        lines translated again in one Apply: _line_fold): one change is one step. The records over REC_BYTES go, then every blob no record names (the keep's own when no record came of it; those of the redo
        steps the change dropped, of a step folded).
        -> the step's id, or None (no record: its ↶ / ↷ stay move()'s)."""
        page = check_page(page)
        with self.lock(page):
            sid = None
            try:
                sid = self._rec_seal(page, keep, unit)
            finally:
                self._rec_gc(page)
            return sid

    def rec_forget(self, page, keep):
        """A kept page whose change gets no record (the model owes it work, it is not lettered): the blobs no record
        names go (the keep's own; those of the redo steps the change dropped). -> None."""
        page = check_page(page)
        with self.lock(page):
            self._rec_gc(page)

    def _rec_seal(self, page, keep, unit):
        idx = self.index(page)
        if not idx or not isinstance(keep, dict) or not idx["steps"] or idx["cursor"] != len(idx["steps"]):
            return None
        seq = lambda s: int(s["id"][1:])   # noqa: E731
        st = idx["steps"]
        if unit is not None and len(st) >= 2 and st[-1].get("what") == "line" and st[-1].get("who") == "model" \
                and st[-2].get("what") == "addbox" and seq(st[-2]) > keep["seq"] and not self._box_fold(page, idx, unit):
            return None
        new = [s for s in idx["steps"] if seq(s) > keep["seq"]]
        if unit is None and len(new) == 2 and self._line_fold(page, idx):
            new = new[:1]
        if len(new) != 1 or new[0] is not idx["steps"][-1] or new[0]["parts"] != ["text"]:
            return None
        s = new[0]
        own = _read_json(self.snap(page, s["id"], "text.json"))
        if not isinstance(own, dict) or own != self.text_state(page):
            return None
        if unit is not None and (s.get("what") != "addbox" or not any(
                isinstance(u, dict) and u.get("id") == unit and u.get("hand")
                for u in (own.get("layout") or {}).get("units") or [])):
            return None
        below = self._in_force(page, idx, "text", len(idx["steps"]) - 1)
        if not below or _read_json(self.snap(page, below, "text.json")) != keep["text"]:
            return None
        post, size, _ = self._rec_store(page)
        rec = {"v": 2, "pre": keep["pre"], "post": post, "size": {}, "t": s["t"],   # (t: the step's own, _box_rec)
               **({"whole": True} if s.get("wait") is True else {})}
        size = {**keep["size"], **size}
        rec["size"] = {k: size[k] for k in self._rec_blobs(rec)}
        _write_json(self.snap(page, s["id"], BOX_REC), rec)
        self._rec_cap(page, idx)
        return s["id"]

    # A finished page read or translated again whose text boxes no confirmed quote holds is not lettered: its step
    # (`wait`) keeps the page as it waits, its lines without a translation, and its saved page has the finished page on the
    # other side: ↶ puts that one back, ↷ the waiting one. What the page becomes once its quote is confirmed is the same
    # change: that step takes it in (wait_take), so one ↶ gives the finished page back then too.
    @staticmethod
    def _wait_at(idx):
        """The place of the `wait` step in force: the newest applied one, hide / show steps passed over. None: none."""
        i = idx["cursor"] - 1 if idx else -1
        while i >= 0 and idx["steps"][i]["parts"] == [HIDE]:
            i -= 1
        return i if i >= 0 and idx["steps"][i].get("wait") is True else None

    def waits(self, page):
        """Is the page's change in force one that waits for its quote (or did, and the page was not taken in since)?"""
        return self._wait_at(self.index(page)) is not None

    def _wait_hold(self, page, idx):
        """More than DEPTH steps, and the oldest is the one the page waits at: folded into the base, it would take the
        finished page with it. It stays as long as the page waits. Every step after it is a hide or a show (_wait_at), each
        the other's opposite: the two oldest of them go instead, which leaves the page's mark as it is. (No files of theirs.)"""
        del idx["steps"][1:3]
        idx["cursor"] -= 2
        self._save(page, idx)

    def wait_take(self, page):
        """The `wait` step in force takes the page in as it is now (lettered once its quote was confirmed, or read again
        before that): its lines, its masks and its saved page's side after the change; the side before it, the finished
        page, stays. Lettered: it waits no longer. A page that is still as the step has it, or without its reading: nothing.
        -> was it taken in?"""
        page = check_page(page)
        with self.lock(page):
            idx = self.index(page)
            i, now = self._wait_at(idx), self.text_state(page)
            if i is None or now["layout"] is None:
                return False
            s, done = idx["steps"][i], self.lettered(page)
            if not done and _read_json(self.snap(page, s["id"], "text.json")) == now:
                return False
            rec = self._box_rec(page, s)
            self._snap_text(page, s["id"], True)
            if rec is not None and rec["v"] == 2:
                post, size, _ = self._rec_store(page)
                size = {**rec["size"], **size}
                rec = {**{k: v for k, v in rec.items() if k != "whole" or not done}, "post": post}
                _write_json(self.snap(page, s["id"], BOX_REC), {**rec, "size": {k: size[k] for k in self._rec_blobs(rec)}})
            if done:
                del s["wait"]
                self._save(page, idx)
            self._rec_cap(page, idx)
            self._rec_gc(page)
            return True

    def _rec_cap(self, page, idx):
        """The page's records whose blobs come to more than REC_BYTES: those of the steps farthest from the cursor go
        first (the next ↶ and ↷ are the last to lose theirs). The step the page waits at never loses its own."""
        recs, held = [], self._wait_at(idx)
        for i, s in enumerate(idx["steps"]):
            rec = self._box_rec(page, s)
            if rec is not None and rec["v"] == 2:
                recs.append(((i != held, abs(i + 0.5 - idx["cursor"])), s["id"], rec))
        recs.sort(key=lambda r: r[0])

        def total():
            seen = {}
            for _, _, rec in recs:
                for x in self._rec_blobs(rec):
                    seen[x] = rec["size"].get(x, 0)
            return sum(seen.values())

        while recs and recs[-1][0][0] and total() > (self.caps[0] if self.caps else REC_BYTES):
            _remove(self.snap(page, recs.pop()[1], BOX_REC))

    def _rec_gc(self, page, only=None):
        """The page's blobs that no record of its steps names go (`only`: of those, only these names)."""
        d = os.path.join(self.dir, "hist", page)
        try:
            names = os.listdir(d)
        except OSError:
            return
        used = set()
        for s in (self.index(page) or {"steps": []})["steps"]:
            rec = self._box_rec(page, s)
            if rec is not None and rec["v"] == 2:
                used.update(os.path.basename(self._blob(page, x, n)) for x, n in self._rec_blobs(rec).items())
        for n in names:
            if BLOB_RE.match(n) and n not in used and (only is None or n in only):
                _remove(os.path.join(d, n))

    def rec_cap_all(self, pages, fresh=()):
        """The project's records whose blobs (every page's, each content once per page) come to more than
        REC_PROJECT_BYTES: those of the oldest steps (by their time) go first, the ones just made (`fresh`: {(page,
        step id)}) last; a page that lost one loses at once the blobs no record names. Their ↶ / ↷ then letter the page
        again, free all the same. The step a page waits at keeps its own whatever they come to (one state of the page, until
        its quote is confirmed or the step undone). -> [(page, step id)] of the records removed."""
        recs, refs = [], {}
        for p in pages:
            try:
                p = check_page(p)
            except ValueError:
                continue
            idx = self.index(p) or {"steps": [], "cursor": 0}
            held = self._wait_at(idx)
            for i, s in enumerate(idx["steps"]):
                rec = self._box_rec(p, s)
                if rec is None or rec["v"] != 2:
                    continue
                blobs = [(p, x) for x in self._rec_blobs(rec)]
                if i != held:
                    recs.append(((p, s["id"]) in fresh, s["t"], p, s["id"], blobs))
                for k in blobs:
                    refs.setdefault(k, [0, rec["size"].get(k[1], 0)])[0] += 1
        total = sum(n for _, n in refs.values())
        gone = []
        for _, _, p, sid, blobs in sorted(recs, key=lambda r: (r[0], r[1])):
            if total <= (self.caps[1] if self.caps else REC_PROJECT_BYTES):
                break
            gone.append((p, sid))
            for k in blobs:
                refs[k][0] -= 1
                if not refs[k][0]:
                    total -= refs[k][1]
        for p in sorted({p for p, _ in gone}):
            with self.lock(p):
                for q, sid in gone:
                    if q == p:
                        _remove(self.snap(p, sid, BOX_REC))
                self._rec_gc(p)
        return gone

    def _box_fold(self, page, idx, unit):
        """A box added without its translation: the model's "line" step that translated it right after (the newest
        step) becomes part of the box's own step, its text snapshot the box's, so ↶ takes the box away in one step.
        Only when that line step changed nothing but the box's own line (and the page's names). -> done?"""
        a, b = idx["steps"][-2], idx["steps"][-1]
        ta, tb = (_read_json(self.snap(page, s["id"], "text.json")) for s in (a, b))
        if not (isinstance(ta, dict) and isinstance(tb, dict) and isinstance(ta.get("trans"), dict)
                and isinstance(tb.get("trans"), dict)) or ta.get("layout") != tb.get("layout") or b["parts"] != ["text"]:
            return False
        rest = lambda t: ({k: v for k, v in (t.get("units") or {}).items() if k != str(unit)},   # noqa: E731
                          {k: v for k, v in t.items() if k not in ("units", "names")})
        if rest(ta["trans"]) != rest(tb["trans"]):
            return False
        d = os.path.join(self.dir, "hist", page)
        if any(n.startswith(b["id"] + ".") and n != b["id"] + ".text.json" for n in os.listdir(d)):
            return False
        # the line step's snapshot over the box's first (the index then names a step whose file is gone: passed over,
        # _in_force), then the index without it
        os.replace(self.snap(page, b["id"], "text.json"), self.snap(page, a["id"], "text.json"))
        del idx["steps"][-1]
        idx["cursor"] = len(idx["steps"])
        self._save(page, idx)
        return True

    def _line_fold(self, page, idx):
        """One Apply that made two steps: the person's (or the agent's) own text step and, right after it, the model's
        "line" step (the lines it was asked to translate again). The second becomes part of the first - its text snapshot
        the first's - so ↶ takes the whole Apply back in one step. Only for these two, the newest ones, when both keep
        nothing but the page's text. -> done?"""
        a, b = idx["steps"][-2], idx["steps"][-1]
        if b.get("what") != "line" or b.get("who") != "model" or a.get("who") == "model" \
                or a["parts"] != ["text"] or b["parts"] != ["text"]:
            return False
        if not isinstance(_read_json(self.snap(page, b["id"], "text.json")), dict):
            return False
        d = os.path.join(self.dir, "hist", page)
        if any(n.startswith(b["id"] + ".") and n != b["id"] + ".text.json" for n in os.listdir(d)):
            return False
        # (as _box_fold: the snapshot first, then the index without the step)
        os.replace(self.snap(page, b["id"], "text.json"), self.snap(page, a["id"], "text.json"))
        del idx["steps"][-1]
        idx["cursor"] = len(idx["steps"])
        self._save(page, idx)
        return True

    def texts(self, page):
        """The page's text at each of its steps up to the cursor: [(None, the base's), (step, the text after it), ...], a
        text no snapshot holds None (steps that change no text carry the one before)."""
        idx = self.index(page)
        if not idx:
            return []
        read, out = {}, []
        for k in range(idx["cursor"] + 1):
            sid = self._in_force(page, idx, "text", k)
            if sid not in read:
                read[sid] = _read_json(self.snap(page, sid, "text.json")) if sid else None
            out.append((idx["steps"][k - 1] if k else None, read[sid]))
        return out

    def step_back(self, page, sid):
        """The page's newest step took back step `sid` for one line ("Undo this change"): it says so (`back`)."""
        page = check_page(page)
        with self.lock(page):
            idx = self.index(page)
            if idx and idx["steps"] and idx["cursor"] == len(idx["steps"]) and idx["steps"][-1]["id"] != sid:
                idx["steps"][-1]["back"] = sid
                self._save(page, idx)

    def rec_moved(self, page, sid, back, keep):
        """After ↶ (back) / ↷ of step `sid` that lettered the page (it had no saved page): the step gets its record now,
        from the files as they were before the move (`keep`: rec_keep's, None when they were not the history's own state)
        and as they are, so moving it again letters nothing. The new files also stand for that state in the page's other
        records (_rec_same), so the steps beside it still move from their saved pages. `sid` None: no step moved, the
        text in force was lettered again. -> was the step's record written?"""
        page = check_page(page)
        with self.lock(page):
            try:
                idx = self.index(page)
                if not idx or self.text_in_force(page) != self.text_state(page):
                    return False
                i, cur = next((k for k, s in enumerate(idx["steps"]) if s["id"] == sid), None), idx["cursor"]
                if sid is not None and (i is None or cur != (i if back else i + 1)):
                    return False
                now, size, _ = self._rec_store(page)
                self._rec_same(page, idx, sid, now, size, below=sid is None or back, above=sid is None or not back)
                if sid is None:
                    self._rec_cap(page, idx)
                    return False
                other = self._in_force(page, idx, "text", i + 1 if back else i)
                done = isinstance(keep, dict) and bool(other) and _read_json(self.snap(page, other, "text.json")) == keep["text"]
                if done:
                    pre, post = (now, keep["pre"]) if back else (keep["pre"], now)
                    rec = {"v": 2, "pre": pre, "post": post, "size": {}, "t": idx["steps"][i]["t"]}
                    size = {**keep["size"], **size}
                    rec["size"] = {k: size[k] for k in self._rec_blobs(rec)}
                    _write_json(self.snap(page, sid, BOX_REC), rec)
                self._rec_cap(page, idx)
                return done
            finally:
                self._rec_gc(page)

    def _rec_same(self, page, idx, sid, now, size, below=True, above=True):
        """The state in force was lettered again: its files `now` ({name: sha256 | None}) stand for the ones the page's
        records name for it (the nearest step's `below` the cursor, the nearest one's `above` it: _box_in_force), in every
        record that names those (a file a step did not change stays the same on both its sides). A record that would then
        need a content no blob holds goes. `sid`'s own is left out (rec_moved writes it)."""
        cur, rest = idx["cursor"], [s for s in idx["steps"] if s["id"] != sid]
        parts = ([(idx["steps"][:cur], cur)] if below else []) + ([(idx["steps"][cur:], 0)] if above else [])
        was = [dict(w) for part, at in parts for w in self._box_in_force(page, {"steps": part, "cursor": at})]
        swap = {(n, w[n]): now[n] for w in was for n in BOX_NAMES if w[n] is not None and now[n] is not None and w[n] != now[n]}
        if not swap:
            return
        for s in rest:
            rec = self._box_rec(page, s)
            if rec is None or rec["v"] != 2:
                continue
            new = {side: {n: swap.get((n, x), x) for n, x in rec[side].items()} for side in ("pre", "post")}
            if new["pre"] == rec["pre"] and new["post"] == rec["post"]:
                continue
            have = {**rec["size"], **{k: v for k, v in size.items() if k in now.values()}}
            need = self._rec_blobs(new)
            if all(k in have for k in need):
                _write_json(self.snap(page, s["id"], BOX_REC), {**rec, **new, "size": {k: have[k] for k in need}})
            else:
                _remove(self.snap(page, s["id"], BOX_REC))

    def box_ready(self, page, back, standin=None, files=None):
        """Can ↶ (back) / ↷ move the page's next step from its record: a step with a record (v 1: an "addbox" step
        whose ↷ needs the copies its ↶ kept), the page's files exactly the ones the record names for that side (as the
        step left them for ↶, as they were before it for ↷), and the record's copies of what the move puts back there?
        `standin` (the view's only; None = every file hashed): path -> True when an empty file there stands in for one
        with content that its caller did not fetch; such a file is taken for the one named. `files` ({name: sha256 |
        None}, box_repair's `want`): the page's files as a repair will leave them, instead of as they are.
        -> the step, or None."""
        page = check_page(page)
        idx = self.index(page)
        if not idx:
            return None
        cur = idx["cursor"]
        if (back and cur == 0) or (not back and cur >= len(idx["steps"])):
            return None
        s = idx["steps"][cur - 1] if back else idx["steps"][cur]
        rec = self._box_rec(page, s)
        if rec is None or (rec["v"] == 1 and (s.get("what") != "addbox" or (not back and not rec["kept"]))):
            return None
        now, put = (rec["post"], "pre") if back else (rec["pre"], "post")
        for n in BOX_NAMES:
            have = files[n] if files is not None else self._box_sum(self._box_at(page, n), standin)
            if have not in (now[n], BOX_STANDIN if now[n] else None):
                return None
            if rec["pre"][n] != rec["post"][n] and rec[put][n] is not None \
                    and self._box_sum(self._box_copy(page, s["id"], rec, put, n), standin) not in (rec[put][n], BOX_STANDIN):
                return None
        return s

    def box_need(self, page, back):
        """The blobs a move of the page's next step from its record would put back (hist/<page>/… names, for a caller
        that fetches only those): [] when it has no v 2 record."""
        page = check_page(page)
        idx = self.index(page)
        if not idx:
            return []
        cur = idx["cursor"]
        if (back and cur == 0) or (not back and cur >= len(idx["steps"])):
            return []
        s = idx["steps"][cur - 1] if back else idx["steps"][cur]
        rec = self._box_rec(page, s)
        if rec is None or rec["v"] != 2:
            return []
        put = "pre" if back else "post"
        return sorted({os.path.basename(self._blob(page, rec[put][n], n)) for n in BOX_NAMES
                       if rec["pre"][n] != rec["post"][n] and rec[put][n]})

    def box_repair(self, page, standin=None, apply=False):
        """↶ ↷ The page's files as the history has them at the cursor, from its saved pages, for a page a push that
        stopped half-way left otherwise (the lines or the reading of a change whose step never came; an old picture
        removed before the new one went): the state in force is the `post` of the nearest step below the cursor, or the
        `pre` of the nearest one above it (only hide / show steps between, which change no file), that has a v 2 record,
        when that state's lines are the history's text in force and each of its files the page lacks or holds otherwise
        is a blob of the page that hashes right. Nothing is erased or lettered and no step is made or moved. `standin`
        (its caller's, while the blobs are not fetched yet; None = every file hashed and read): an empty file it names
        is taken for the one named, and its lines are not compared. `apply`: those files written (every file hashed and
        read again under the page's lock). -> {"want": {name: sha256 | None} (the state in force), "put": {name: sha256
        | None} (the files that change: written, or removed for None), "need": [the hist/<page>/… names of the blobs it
        puts back]} - "put" empty: the page is that state already - or None: no saved page proves the state in force
        (the caller letters the page again), nothing written."""
        page = check_page(page)
        with self.lock(page):
            idx = self.index(page)
            snap = self.text_in_force(page) if idx else None
            if snap is None:
                return None
            for want in self._box_in_force(page, idx):
                plan = self._repair_plan(page, want, snap, None if apply else standin)
                if plan is None:
                    continue
                if apply:
                    self._box_put(page, {n: x and self._blob(page, x, n) for n, x in plan["put"].items()})
                    if any(self._box_sum(self._box_at(page, n)) != want[n] for n in BOX_NAMES):
                        raise HistoryError("no_undo", "the page could not be put back as its history has it", 409)
                return plan
            return None

    def _box_in_force(self, page, idx):
        """box_repair's candidates for the state in force at the cursor: the `post` side of the nearest step below it and
        the `pre` side of the nearest one above it (hide / show steps passed over: they change no file), each only from a
        v 2 record of that step."""
        steps, cur = idx["steps"], idx["cursor"]
        i = cur - 1
        while i >= 0 and steps[i]["parts"] == [HIDE]:
            i -= 1
        j = cur
        while j < len(steps) and steps[j]["parts"] == [HIDE]:
            j += 1
        for k, side in ((i, "post"), (j, "pre")):
            if 0 <= k < len(steps):
                rec = self._box_rec(page, steps[k])
                if rec is not None and rec["v"] == 2:
                    yield rec[side]

    def _repair_plan(self, page, want, snap, standin):
        """box_repair's check of one candidate state `want` against the page's files and blobs, and of its lines
        against the text in force `snap`. -> {"want", "put", "need"}, or None."""
        put, need, lines = {}, [], {}
        for n in BOX_NAMES:
            path, x = self._box_at(page, n), want[n]
            have = self._box_sum(path, standin)
            if have == x or (have == BOX_STANDIN and x is not None):
                src = path if have == x else None
            elif x is None:
                put[n] = None
                continue
            else:
                src = self._blob(page, x, n)
                got = self._box_sum(src, standin)
                if got not in (x, BOX_STANDIN):
                    return None
                put[n] = x
                need.append(os.path.basename(src))
                src = src if got == x else None
            if n in ("layout.json", "trans.json"):
                if x is None:   # (a state without its lines is no lettered page's)
                    return None
                if src is not None:
                    lines[n] = _read_json(src)
        if len(lines) == 2:
            lay, tr = lines["layout.json"], lines["trans.json"]
            if not isinstance(lay, dict) or not isinstance(tr, dict) or {"layout": lay, "trans": strip_marks(tr)} != snap:
                return None
        elif standin is None:   # (every file read: the lines are always compared; a stand-in's are, once it is fetched)
            return None
        return {"want": dict(want), "put": put, "need": sorted(need)}

    def _box_put(self, page, put):
        """The files of a saved page put in their places: `put` = {name (BOX_FILES): the file it comes from, None: there is
        none, the page's own goes}. In an order that does no harm should it end half-way (a stop, a full disk): the erased
        picture goes first and comes back after its report (a page without one is erased before it is lettered), the
        masks before the lines or after them (_brings)."""
        if "clean.png" in put:
            _remove(self._box_at(page, "clean.png"))
        lines, masks = [n for n in put if n in ("layout.json", "trans.json")], [n for n in put if n.startswith("mask_")]
        new = _read_json(put["layout.json"]) if put.get("layout.json") else None
        first = _brings(_read_json(self._box_at(page, "layout.json")), new)
        rest = [n for n in put if n not in lines + masks and n != "clean.png"]
        for n in (masks + lines if first else lines + masks) + rest + [n for n in put if n == "clean.png"]:
            if put[n] is None:
                _remove(self._box_at(page, n))
            else:
                _copy(put[n], self._box_at(page, n))

    def box_move(self, page, back, standin=None):
        """↶ (back) / ↷ the page's next step from its record (box_ready, every file hashed): the files put back, the
        cursor moved; nothing is erased or lettered. Refused (no_undo / no_redo, nothing changed) when the record cannot
        do it. `standin` (as box_ready's): a blob of the side the move leaves that its caller did not fetch is not
        written again.
        -> like move(), with "box": True."""
        page = check_page(page)
        code = "no_undo" if back else "no_redo"
        with self.lock(page):
            s = self.box_ready(page, back)
            if s is None:
                raise HistoryError(code, "this step's saved page is not there, or the page changed since", 409)
            rec = self._box_rec(page, s)
            changed = [n for n in BOX_NAMES if rec["pre"][n] != rec["post"][n]]
            if back and rec["v"] == 1:
                # (v 1) the files as the box left them (box_ready: exactly those), for ↷; a copy an earlier ↶ left whole
                # is kept, one it did not finish (a stop, a store that holds the record but not the copy) is written again
                for n in changed:
                    if rec["post"][n] is not None \
                            and self._box_sum(self.snap(page, s["id"], "post." + n)) != rec["post"][n]:
                        _copy(self._box_at(page, n), self.snap(page, s["id"], "post." + n))
                if not rec["kept"]:
                    rec["kept"] = True
                    _write_json(self.snap(page, s["id"], BOX_REC), rec)
            if rec["v"] == 2:
                # the side the move leaves (box_ready: the page's files are exactly those): a blob of it that is not
                # whole (a stop, a store that holds the record but not the blob) is kept again, so the move back is free;
                # one the caller left as a stand-in for a stored blob is the store's (not written again)
                for n in changed:
                    was = rec["post" if back else "pre"][n]
                    if was is not None and self._box_sum(self._blob(page, was, n), standin) not in (was, BOX_STANDIN):
                        _copy(self._box_at(page, n), self._blob(page, was, n))
            side = "pre" if back else "post"
            self._box_put(page, {n: rec[side][n] and self._box_copy(page, s["id"], rec, side, n) for n in changed})
            idx = self.index(page)
            idx["cursor"] += -1 if back else 1
            self._save(page, idx)
            return {"step": s, "text": None, "draw": None, "hide": None, "box": True}

    def group_of(self, page, back, pages):
        """↶ (back) / ↷ of a step of a change over many pages (its `g`, Jobs.edit_many under box_undo): the pages that
        move together = every page of `pages` whose history holds a step of that group, when each has it as its next
        step on that side (the group is whole); else [page] (a page of it moved on, or was moved alone before: each
        moves alone). A step without a group: [page]. -> the page names, `page` first."""
        page = check_page(page)
        idx = self.index(page)
        if not idx:
            return [page]
        cur = idx["cursor"]
        if (back and cur == 0) or (not back and cur >= len(idx["steps"])):
            return [page]
        g = (idx["steps"][cur - 1] if back else idx["steps"][cur]).get("g")
        if not isinstance(g, str) or not g:
            return [page]
        out = [page]
        for p in pages:
            if p == page:
                continue
            try:
                other = self.index(p)
            except ValueError:
                continue
            if not other or not any(s.get("g") == g for s in other["steps"]):
                continue
            c = other["cursor"]
            nxt = (other["steps"][c - 1] if c > 0 else None) if back else (other["steps"][c] if c < len(other["steps"]) else None)
            if not nxt or nxt.get("g") != g:
                return [page]
            out.append(p)
        return out

    def group_mark(self, steps, g):
        """The steps of one change over many pages ({page: step id}, each its page's newest) become one group `g`."""
        for page, sid in steps.items():
            page = check_page(page)
            with self.lock(page):
                idx = self.index(page)
                if idx and idx["steps"] and idx["steps"][-1]["id"] == sid:
                    idx["steps"][-1]["g"] = g
                    self._save(page, idx)
