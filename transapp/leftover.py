# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check: what the finished page still holds in the source language's own script.

A reader never finds everything (a caption outside a balloon, a shout beside another shout, a sound effect kept as drawn,
a name it misread), and until this module no check looked at the page after it was lettered. This one reads the ERASED page
(the picture the lettering is set on) with the reader the project already uses, keeps every piece that still carries letters
of the source's script and does not lie in a line that was kept on purpose, and leaves out what the new letters cover on the
finished page (`uncovered`). A find where the original's letters were cleared is none (`standing`): asked with a low floor, the
finder also answers empty balloons, and a reader that must answer reads words into them.

Why the erased page and not the finished one: our own letters do not stand there yet, so no reader can take them for the
source's. A reader made for Japanese knows no Hangul and little Latin and answers kana and kanji for them: on the finished
page it named most lines of a Korean translation as Japanese. A translation that itself holds the source's letters is found
by its text (`untranslated`), not by reading its picture.

What is on disk, per page (docs/CONTRACT.md §"A. Leftover check"):

    out/<page>_left.json = {"rev": <int>, "v": 3, "left": [{"box": [x0, y0, x1, y1], "text": "...", "score": 0.0 … 1.0,
                                                    "kind": "text" | "sfx" | "bubble"}]}

`v` is the rule the answer was found by (RULE), in every answer, whatever else it says. Before rule 3 the finished page was
read: for a Japanese source such an answer named our own letters, so it reads as never checked until the page is lettered
again (`misread`); no page is looked at for it by itself.

`kind` is the check's guess of what a piece is (the page's card says it; `_kind`): "bubble" = it lies in a speech bubble the
reader found, "sfx" = a sound effect (the layout model's own sound-effect class, or a reading that looks like one:
detect.sound_word / detect.starred), "text" = anything else (a caption, words in the art). An answer written before the
kind existed has none, and is read without it.

The sound-effect rule: sound effects the person chose to keep are never counted. A project set to "Speech bubbles and
narration only" (art_text "narration"), or one with "Also translate sound effects" off (the `sfx` option, off by default),
keeps its sound effects as drawn on purpose, so a piece of kind "sfx" is no leftover there and is not reported. A piece
that cannot be told apart from text stays reported. With "Also translate sound effects" on, sound effects are counted.

The same-script guard: where the translation is written in the letters the check counts as the source's (en -> es,
ru -> uk, ja <-> zh: `blind`), those letters say nothing about a translation (`untranslated`), and what the check answers on
such pages has never been measured: such a page is not checked (typeset.check_left writes no answer), and an answer stored
before the guard reads as never checked too (`read`).

`rev` is the page's lettering revision: the count of letterings recorded for the page so far, one more each time the check
runs over a newly written page. It lets a client tell two runs apart without reading the picture (a reader's answer for an
older rev is stale). An empty `left` means the page is clean, and is written as such — "clean" and "never checked" must
not look alike. An answer that is no longer about the page's picture (its check could not run, its lettering was thrown
away: `clear`) becomes {"rev": <the same int>, "left": [], "unchecked": true}: it reads as never checked (rev 0), and the
page's next answer still counts past its rev, so a rev a client has seen never comes back with another answer.

Cost: a source whose reader reads a whole page (paddle: ko, en, ru, zh …) takes one `page_lines` pass on the CPU; a Japanese
source loads the layout model and manga-ocr. The models are loaded once per worker process, and a one-page 💾 Apply is a
process of its own, so there the check takes far longer than the lettering. But what the reader found hangs on the erased
page and not on the letters set on it, so it is stored with what it was given for (`of`) and serves every later lettering of
the same erased page: 💾 Apply, ↶ ↷, 🔍 and signs put in later load no model. Only which pieces are covered is asked anew,
from the two pictures.

    "of" = {"base": sha256 of the erased picture's file, "asks": sha256 of all else the answer hangs on (the pair, the reader,
            the page's reading, the boxes kept on purpose, the sound-effect rule), "pic": sha256 of the lettered
            picture's file the answer is about}
    "under" = the pieces found that the letters cover now, as `left` has them: with `left` they are all that was found

An answer without `of`, or of another rule, is never used again: the page's next lettering looks at the page.
"""
import hashlib
import json
import os

LEFT_FILE = "_left.json"
KINDS = ("text", "sfx", "bubble")   # a piece's kind (see the head; _kind)
UNCHECKED = "unchecked"   # the key of a cleared answer (clear): it reads as never checked, its rev still counts


def path(project_dir, page):
    """out/<page>_left.json"""
    return os.path.join(project_dir, "out", str(page) + LEFT_FILE)


def _read_json(p):
    try:
        with open(p, encoding="utf-8") as f:
            obj = json.load(f)
    except (OSError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(p, obj):
    """Whole file or none: a crash after the replace must not leave an empty one (the worker's write_json rule)."""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def read(project_dir, page):
    """The stored answer for the page: {"rev", "left"} as written, {"rev": 0, "left": []} when it was never checked
    (rev 0 = no lettering recorded) and a shape-checked copy when the file was damaged by hand. In a project whose pair
    the check cannot tell apart (`blind`, from the project's job.json) every answer reads as never checked: one stored
    before the guard existed would count every lettered line. So does an answer `misread` names.

    A `left` entry whose box is not four finite numbers, or whose `text` is not a string, is dropped rather than handed to
    a reader that will .get() it (the rule the project's other JSON readers follow)."""
    obj = _read_json(path(project_dir, page))
    src, dst = _pair(project_dir)
    if obj is None or obj.get(UNCHECKED) or blind(src, dst) or misread(obj, src):   # (cleared, a pair it cannot check, an old answer)
        return {"rev": 0, "left": []}
    out = {"rev": _rev(obj.get("rev")), "left": []}
    for e in obj.get("left") if isinstance(obj.get("left"), list) else []:
        piece = _piece(e)
        if piece is not None:
            out["left"].append(piece)
    return out


def misread(obj, src):
    """Is this stored answer one of the finished page's days (before rule 3) for a source whose reader reads single crops
    (Japanese)? That reader answers kana for any letters it is shown, so such an answer names our own lines."""
    return src == "ja" and _rev(obj.get("v")) < 3


def _piece(e):
    """One stored piece, its shape checked (read), or None."""
    b = e.get("box") if isinstance(e, dict) else None
    if not (isinstance(b, list) and len(b) == 4):
        return None
    try:
        box = [float(v) for v in b]
    except (TypeError, ValueError, OverflowError):   # (OverflowError: an integer too large for a float)
        return None
    if not all(v == v and v not in (float("inf"), float("-inf")) for v in box) or not isinstance(e.get("text"), str):
        return None
    # page pixels, whole: what the contract says a box is, and what a client draws (a hand-edited 10.5 is rounded)
    piece = {"box": [int(round(v)) for v in box], "text": e["text"], "score": _score(e.get("score"))}
    if e.get("kind") in KINDS:
        piece["kind"] = e["kind"]
    return piece


def count(project_dir, page):
    """How many pieces the finished page still holds (0 when clean or never checked)."""
    return len(read(project_dir, page)["left"])


def summary(project_dir, page):
    """(how many pieces are left, the page's lettering revision) from one read: what the project detail gives each page
    as `left` and `left_rev`. rev 0 = the page was never checked (a reader that cannot look at a whole page, a page not
    lettered yet), which a client must not show as "clean": that is rev > 0 with `left` 0."""
    obj = read(project_dir, page)
    return len(obj["left"]), obj["rev"]


def _rev(v):
    """The stored revision as a whole number, or 0 ("never checked") for anything a file can hold that a revision cannot
    be. `OverflowError` is the one that used to escape: `int(float("inf"))` raises it, and a `_left.json` may hold `1e400`
    (read back as infinity). One such number turned three routes into a 500."""
    if isinstance(v, bool):
        return 0
    try:
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        return 0
    return n if n >= 0 else 0


def _score(v):
    try:
        s = float(v)
    except (TypeError, ValueError, OverflowError):   # (OverflowError: a 400-digit integer in the file)
        return 0.0
    if s != s:      # NaN
        return 0.0
    return min(1.0, max(0.0, round(s, 3)))


ART_KEEP = "art"   # keep_why of a piece kept because the erase refused to wipe the drawing under its letters


def _kept_on_purpose(u, t):
    """Was this piece kept DELIBERATELY (so its source letters are meant to stay on the page and are not a leftover)?

    Everything kept is deliberate — the person's own `keep`, a sound effect with 🔊 off, a logo, an unsure piece, a copy
    of a touching line — EXCEPT one kept by the art guard: `keep_why: "art"` means the erase REFUSED to wipe the drawing
    under the letters. Nothing chose that; it is the failure path, so its letters still being on the page is exactly what
    the person must be told (MissedText slice 4: the 쾅쾅 case). Those are left IN the answer, not excluded. A person who
    ticked "keep original" for such a piece since (the piece's own `keep`) did choose it."""
    if u.get("keep") is True:
        return True
    why = t.get("keep_why") if isinstance(t, dict) else None
    return why != ART_KEEP


def keep_boxes(layout, trans, opts=None):
    """The boxes of the pieces that keep their original lettering ON PURPOSE, which the check must not report: a unit with
    `keep` (the person's choice, a sound effect while 🔊 is off, an unsure piece, a logo), plus the unit's own frame. One
    unit's box is its `bbox`; a hand frame (`trans` entry's `box`) can differ from it and is added when present, so a kept
    line whose letters were moved is still covered. A piece kept by the ART GUARD (`keep_why: "art"`) is not excluded: its
    letters are still on the page because the erase failed, which is what the check is for. -> [[x0, y0, x1, y1], …]"""
    from .worker.common import keep_of

    lay = layout if isinstance(layout, dict) else {}
    units = trans.get("units") if isinstance(trans, dict) else None
    units = units if isinstance(units, dict) else {}
    # ids reach this function as JSON keys ("3") and, from the letterer's own table, as ints (3): a lookup by one form
    # silently misses the other, and a kept line would be reported as a leftover. Index both.
    by_id = {str(k): v for k, v in units.items()}
    out = []
    for u in lay.get("units") or []:
        if not isinstance(u, dict):
            continue
        t = by_id.get(str(u.get("id"))) or {}
        u = {"kind": "text", **u}       # keep_of reads u["kind"] (a layout always has one; a hand-made file may not)
        try:
            kept = keep_of(u, t, opts or {})
        except Exception:
            kept = False                # a unit this cannot judge is not a reason to stop the whole page's answer
        if not kept or not _kept_on_purpose(u, t):
            continue
        # A box reaches this function as a JSON list (a project's file) AND as a tuple (a layout built in memory, which
        # is how the letterer has it): requiring a list silently dropped every kept line of a tuple-shaped layout, and the
        # kept line came back as a false leftover. Any four numbers are a box.
        for val in (u.get("bbox"), (t.get("box") if isinstance(t, dict) else None)):
            if isinstance(val, (list, tuple)) and len(val) == 4:
                try:
                    out.append([float(v) for v in val])
                except (TypeError, ValueError, OverflowError):
                    continue    # a box of something that is not a number (or too large for one) is no box
    return out


def _kind(box, text, src, layout=None, cls=None):
    """The check's guess of what a piece is: "bubble" when it lies mostly (over half) inside a speech bubble of the page's
    layout (a line in a balloon is a line, whatever it says: "Speech bubbles and narration only" translates every balloon),
    else "sfx" when the layout model calls it a sound effect (`cls`). A find the model gave no class (the whole-page
    reader's lines) is judged by its reading, as the app judges lettering the model missed (detect.sound_word,
    detect.starred); a class the model gave is trusted, as the app trusts it. Anything else is "text"."""
    from .worker.detect import _inside, sound_word, starred

    bubbles = layout.get("bubbles") if isinstance(layout, dict) else None
    for bb in bubbles if isinstance(bubbles, list) else ():
        b = bb.get("bbox") if isinstance(bb, dict) and not bb.get("drawn") else None   # ("drawn": a face, no balloon)
        try:
            if isinstance(b, (list, tuple)) and len(b) == 4 and _inside(box, [float(v) for v in b]) > 0.5:
                return "bubble"
        except (TypeError, ValueError, OverflowError):
            continue
    try:
        sfx = cls == "sfx" if cls in ("text", "sfx") else bool(sound_word(text, src) or starred(text))
    except Exception:
        sfx = False     # a reading this cannot judge is text: it stays reported
    return "sfx" if sfx else "text"


_PAIRS = {}   # project folder -> ((job.json's mtime_ns, size), (src, dst)): read once per change of the file


def _pair(project_dir):
    """The project's (src, dst) from its job.json `options` ("", "" when it cannot be read): what `read` asks `blind`."""
    p = os.path.join(project_dir, "job.json")
    try:
        st = os.stat(p)
    except OSError:
        return "", ""
    sig = (st.st_mtime_ns, st.st_size)
    hit = _PAIRS.get(project_dir)
    if hit and hit[0] == sig:
        return hit[1]
    opts = (_read_json(p) or {}).get("options")
    opts = opts if isinstance(opts, dict) else {}
    pair = (str(opts.get("src") or ""), str(opts.get("dst") or ""))
    if len(_PAIRS) > 256:
        _PAIRS.clear()
    _PAIRS[project_dir] = (sig, pair)
    return pair


def blind(src, dst):
    """Can the check not tell the source's lettering from the translation's? It counts the letters of the source's own
    script (detect._own_letters: Latin for every Latin-script source, kana + Han for Japanese, Han for Chinese, …), so
    not when the target writes in those same letters (en -> es, ru -> uk, ja -> zh, zh -> ja, zh-hans -> zh-hant). Such a
    page is not checked (typeset.check_left: never checked, no spots)."""
    from . import langs

    if src not in langs.NAMES or dst not in langs.NAMES:
        return False
    a, b = langs.target(src).script, langs.target(dst).script
    counted = {"kana": {"kana", "han"}}.get(a, {a})
    written = {"kana": {"kana", "han"}}.get(b, {b})
    return bool(counted & written)


def sfx_kept(opts):
    """Does the project keep its sound effects as drawn on purpose ("Speech bubbles and narration only", or "Also
    translate sound effects" off: the `sfx` option, off by default)? Then a piece of kind "sfx" is no leftover (the
    sound-effect rule: sound effects the person chose to keep are never counted)."""
    from . import art_text

    return isinstance(opts, dict) and (art_text.mode(opts) == "narration" or not opts.get("sfx"))


def _crop(picture, box, margin=4):
    """The picture's part `box`, a little around it (a letter's edge is never cut off), clamped to the picture."""
    W, H = picture.size
    x0, y0, x1, y1 = box
    return picture.crop((max(0, int(x0) - margin), max(0, int(y0) - margin),
                         min(W, int(x1) + margin), min(H, int(y1) + margin)))


def _own_jp(text):
    """How many kana and kanji a reading holds (the reader's own rule for a Japanese source, detect._own_letters): a
    reading of Latin-only (a big drawn "BANG", a logo, an English caption already lettered) is not Japanese left."""
    from . import checks

    c = checks.counts(text)
    return c["kana"] + c["han"]


def _merge_overlaps(boxes, W, H, cover=0.5, whole=False):
    """One box per text: a box that overlaps one already kept by more than `cover` of the smaller one is dropped (the
    surest wins, then the bigger), and a box almost inside a kept one goes too. -> [box, …] in the finder's order
    (`whole`: each find as it came, its score and class after the box)."""
    from .worker.detect import _inside

    order = sorted(boxes, key=lambda b: (-(b[4] if len(b) > 4 else 0.0), -_area(b)))
    out, finds = [], []
    for box in order:
        b = box[:4]
        if any(_inside(b, k) > cover or _inside(k, b) > cover for k in out):
            continue
        out.append(b)
        finds.append(box)
    return finds if whole else out


def _area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def check_page_crops(picture, reader, src, layout=None, trans=None, opts=None, finder=None, need=None, outside=()):
    """The leftover check for a source whose reader reads a CROP at a time (manga-ocr for Japanese, which has no whole-page
    pass): find the text boxes on the erased page with the project's layout detector, read each crop with that reader,
    and keep the boxes whose reading still holds the source's own script.

    `finder(picture)` -> [(box, score, class?)] is the detector pass (the layout model, GPU; the class "text" or "sfx",
    which the piece's kind uses); `need` is the reading's minimum
    number of own-script letters (default LEFT_LETTERS for the source). A box is left out when it lies mostly inside a
    kept line (`outside`, the boxes from keep_boxes) — the same rule source_left applies to its lines.

    -> [{"box", "text", "score"}] top to bottom as check_page gives them, the reader reading a whole crop at a time so
    its answer has no per-crop confidence: the score is 1.0 (it was read, not guessed).

    A finder or a reader that raises (the card out of memory, a model that will not load) raises here too: the page
    was not looked at, and [] would be stored as "looked at, nothing left" (typeset.check_left writes no answer for
    it then, so the page reads as never checked)."""
    from .worker.detect import LEFT_LETTERS, LEFT_SCORE, _inside

    need = LEFT_LETTERS.get(src, 3) if need is None else need
    boxes = [(b[0][0], b[0][1], b[0][2], b[0][3], b[1], b[2] if len(b) > 2 else None)
             for b in (finder(picture) or [])] if finder is not None else []
    W, H = picture.size
    # The finder asks lower than the project's own pass (see _layout_finder), so the same lettering can come back several
    # times, in boxes of growing size. One find per text: the biggest of a group that overlap, kept once — reading them all
    # would report the same leftover two or three times and cost a crop read each.
    boxes = _merge_overlaps(boxes, W, H, whole=True)
    keep, crops, clss = [], [], []
    for box in boxes:
        x0, y0 = max(0, int(round(box[0]))), max(0, int(round(box[1])))
        x1, y1 = min(W, int(round(box[2]))), min(H, int(round(box[3])))
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue        # a speck, not lettering
        if any(_inside((x0, y0, x1, y1), k) > 0.5 for k in outside or ()):
            continue        # a line kept on purpose is not a leftover
        keep.append([x0, y0, x1, y1])
        clss.append(box[5] if len(box) > 5 else None)
        crops.append(_crop(picture, (x0, y0, x1, y1)))
    if not crops:
        return []
    read = list(reader(crops))      # manga-ocr reads a list of crops
    out = []
    for b, text, cls in zip(keep, read, clss):
        text = (text or "").strip()
        if not text or _own_jp(text) < need:
            continue        # nothing Japanese there (Latin lettering, a drawn logo): not a leftover
        score = 1.0         # manga-ocr answers text only: there is no per-crop confidence to report
        out.append({"box": b, "text": text, "score": _score(score), "kind": _kind(b, text, src, layout, cls)})
    # the contract's order for both ways of looking at a page: top to bottom (the merge above reorders by confidence)
    return sorted(out, key=lambda e: (e["box"][1], e["box"][0]))


def check_page(picture, reader, src, layout=None, trans=None, opts=None, finder=None):
    """Read the page `picture` (PIL: the erased page, before any new letters) and answer what is left on it in the source's
    script; `uncovered` then says what of it still shows on the finished page.

    `reader` is the project's own reader (transapp.worker.ocr.load). Two ways to look at a page:

    - the reader has a line finder (`page_lines`: paddle for ko / en / ru / zh, which reads a whole page in bands): its
      own whole-page pass is used, as `source_left` documents;
    - it has none (manga-ocr for a Japanese source, VLM): `finder` (the project's layout detector on that page) and
      the reader's crop reading are used instead (`check_page_crops`). Without a `finder` such a reader answers nothing,
      which the caller must treat as "never checked", not as "clean".

    `layout` / `trans` / `opts` say which pieces were kept on purpose; without them nothing is excluded.

    -> [{"box": [x0, y0, x1, y1], "text": str, "score": float, "kind": str}], top to bottom. A reader or finder that
    raises raises here: the page was not looked at, which the caller must not store as "nothing left" (typeset.check_left).
    When the project keeps its sound effects (sfx_kept: "Speech bubbles and narration only", or "Also translate sound
    effects" off) a piece of kind "sfx" is left out (the sound-effect rule).
    """
    from .worker.detect import source_left

    try:
        boxes = keep_boxes(layout, trans, opts)
    except Exception:
        boxes = []      # a damaged layout must not stop the check: the page's own answer still counts
    if not hasattr(reader, "page_lines"):
        if finder is None:
            return []
        out = check_page_crops(picture, reader, src, layout, trans, opts, finder=finder, outside=boxes)
    else:
        # A reader that cannot look at a whole page (no line finder) answers []; source_left already says so. A reader
        # that raises did not look at the page: that goes to the caller, which keeps the run going and stores no answer.
        found = source_left(picture, reader, src, keep_boxes=boxes)
        out = []
        for b in found:
            box = [int(round(b[0])), int(round(b[1])), int(round(b[2])), int(round(b[3]))]
            out.append({"box": box, "text": str(b[4]), "score": _score(b[5]), "kind": _kind(box, str(b[4]), src, layout)})
    if sfx_kept(opts):
        out = [e for e in out if e.get("kind") != "sfx"]   # the sound-effect rule (see the head)
    return out


# ---------------------------------------------------------------- what of it still shows on the finished page
COVERED = 0.8          # a piece with this share of its ink under our letters (their outline, their paper) no longer shows
COVER_STEP = 24        # a pixel this far from what it was (0 … 255, any channel) is under them
CLEARED = 0.65         # a find with more than this share of the original's ink gone from the erased page is none: an empty
                       # balloon had 0.69 … 1.0 gone, made leftovers at most 0.44 (211 of them on real pages)
MEASURE_TOP = 8        # so many times the page's area may one page's boxes ask to be measured (83 boxes on a page nobody had
                       # erased: 0.22 times)


class TooMuch(ValueError):
    """The boxes ask for more than MEASURE_TOP times the page. No check finds that much: a stored answer somebody wrote by
    hand does (a project file holds thousands of boxes, each as big as the page). The page then reads as never checked."""


def _shares(a, b, boxes):
    """`_changed` for every box, cut to the page; equal ones are measured once. Raises TooMuch before anything is measured."""
    h, w = a.shape[:2]
    cut = [tuple(min(top, max(0, int(v))) for v, top in zip(box, (w, h, w, h))) for box in boxes]
    size = {c: max(0, c[2] - c[0]) * max(0, c[3] - c[1]) for c in cut}
    if sum(size.values()) > MEASURE_TOP * w * h:
        raise TooMuch(f"{len(size)} boxes, {sum(size.values()) / (w * h):.0f} times the page")
    share = {c: _changed(a, b, c) if size[c] else None for c in size}
    return [share[c] for c in cut]


def _changed(a, b, box):
    """The share of the ink picture `a` has in `box` (inside the page, with a pixel) that is another colour in `b` (RGB arrays
    of one size). Ink = the pixels furthest from the ground's colour (the box's median); without any (a plain patch) every
    pixel counts. A box where nothing changed is not measured further."""
    import numpy as np

    x0, y0, x1, y1 = box
    was, now = a[y0:y1, x0:x1].astype(np.int16), b[y0:y1, x0:x1].astype(np.int16)
    gone = np.abs(was - now).max(axis=2) > COVER_STEP
    if not gone.any():
        return 0.0
    off = np.abs(was - np.median(was.reshape(-1, was.shape[-1]), axis=0)).max(axis=2)
    ink = off >= max(COVER_STEP, float(np.percentile(off, 99)) / 2)
    if not ink.any():
        ink[:] = True
    return float(gone[ink].mean())


def standing(found, source, erased):
    """The pieces found on the erased page where the original's letters still stand (`source` = the source page; two
    pictures, PIL or RGB arrays). Pictures of two sizes can't be compared: every piece stays."""
    import numpy as np

    a, b = np.asarray(source), np.asarray(erased)
    if a.shape != b.shape:
        return list(found)
    return [e for e, gone in zip(found, _shares(a, b, [e["box"] for e in found])) if (gone or 0.0) <= CLEARED]


def uncovered(found, erased, page):
    """The pieces found on the erased page -> (those that still show on the finished page, those the new letters cover).
    `erased`, `page` = the two pictures (PIL or RGB arrays of one size)."""
    import numpy as np

    a, b = np.asarray(erased), np.asarray(page)
    if a.shape != b.shape:
        return list(found), []
    show, under = [], []
    for e, gone in zip(found, _shares(a, b, [e["box"] for e in found])):
        (under if (gone or 0.0) >= COVERED else show).append(e)
    return show, under


def untranslated(layout, trans, opts, src, areas=None):
    """The lines whose own translation still holds the source's letters (the source came back, a word was left in it), as
    pieces of the answer: their text says it, no reader is asked. Judged as the app judges a translation (checks.line_faults),
    with the reading's least number of letters. `areas` = the page's lettering report ({line: {"area": box}}: where the
    letters were set), else the line's own box."""
    from . import checks, langs, translate
    from .worker.common import keep_of
    from .worker.detect import LEFT_LETTERS, _own_letters

    dst = (opts or {}).get("dst") or ""
    units = trans.get("units") if isinstance(trans, dict) else None
    by_id = {str(k): v for k, v in (units if isinstance(units, dict) else {}).items()}
    out = []
    if src not in langs.NAMES or dst not in langs.NAMES:
        return out
    for u in (layout.get("units") if isinstance(layout, dict) else None) or []:
        t = by_id.get(str(u.get("id"))) if isinstance(u, dict) else None
        if not isinstance(t, dict) or keep_of({"kind": "text", **u}, t, opts or {}):
            continue
        text = translate.strip_tag(translate.tr_of(t))
        if _own_letters(text, src) < LEFT_LETTERS.get(src, 3) or \
                not {"echo", "source_script", "no_target_script"} & set(checks.line_faults(u.get("src") or "", text, src, dst)):
            continue
        box = ((areas or {}).get(str(u["id"])) or {}).get("area") or u.get("bbox")
        if isinstance(box, (list, tuple)) and len(box) == 4:
            box = [int(round(float(v))) for v in box]
            out.append({"box": box, "text": text, "score": 1.0, "kind": _kind(box, text, src, layout, u.get("kind"))})
    return out


# ---------------------------------------------------------------- an answer that serves the next lettering too (see the head, "Cost")
# `v` of an answer: another number here = every stored answer is measured anew once. Raise it whenever a page could now be answered
# differently for the same picture and reading, which the sums in `of` cannot see: another LEFT_SCORE, LEFT_LETTERS or list
# of sound words (worker/detect.py), other model files of the reader.
RULE = 3


def file_sum(p):
    """The sha256 of a file's bytes, or None when it cannot be read."""
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for part in iter(lambda: f.read(1 << 20), b""):
                h.update(part)
    except OSError:
        return None
    return h.hexdigest()


def about(base, src, dst, reader, layout, trans, opts):
    """What an answer hangs on besides the lettering -> {"base", "asks"}, or None when it cannot be said (the page is
    then looked at). `base` = the picture the page is lettered on (the erased page's file); `reader` = the reader's name;
    `layout` = the page's reading as a whole: a corrected source line, a box added or removed, other panels change it."""
    base = file_sum(base)
    if base is None:
        return None
    try:
        asks = json.dumps([src, dst, reader, layout, keep_boxes(layout, trans, opts), bool(sfx_kept(opts)),
                           (opts or {}).get("art_text"), bool((opts or {}).get("sfx"))],
                          ensure_ascii=False, sort_keys=True, default=float)
    except (TypeError, ValueError, OverflowError):
        return None
    return {"base": base, "asks": hashlib.sha256(asks.encode("utf-8", "surrogatepass")).hexdigest()}


def found_before(project_dir, page, of):
    """All the pieces the page's stored answer found on the erased page, when it was given for exactly this (`of` =
    about(…)) -> a list ([] = nothing left), else None: the page must be looked at."""
    obj = _read_json(path(project_dir, page))
    was = obj.get("of") if obj is not None and not obj.get(UNCHECKED) else None
    if of is None or not isinstance(was, dict) or obj.get("v") != RULE or {k: was.get(k) for k in of} != of:
        return None
    stored = [obj.get("left"), obj.get("under")]
    if not all(isinstance(x, list) for x in stored) or _rev(obj.get("rev")) < 1:
        return None
    got = [_piece(e) for e in stored[0] + stored[1] if not (isinstance(e, dict) and e.get("words"))]
    return None if None in got else sorted(got, key=lambda e: (e["box"][1], e["box"][0]))


def write(project_dir, page, left, rev, of=None, under=()):
    """Store the answer for the page -> the object written. `rev` is the page's lettering revision (see run); `of` = what
    the answer was given for (about(…) and the lettered picture's sum) and `under` = the pieces the letters cover: both kept
    for the page's next lettering. A piece known by its translation's text (`untranslated`) has "words": true: the next
    lettering asks its text again."""
    def out(e):
        return {"box": [int(round(float(v))) for v in e["box"]], "text": str(e["text"]), "score": _score(e["score"]),
                **({"kind": e["kind"]} if e.get("kind") in KINDS else {}), **({"words": True} if e.get("words") else {})}

    obj = {"rev": _rev(rev), "v": RULE, "left": [out(e) for e in left or []],
           **({"of": of, "under": [out(e) for e in under]} if of else {})}
    _write_json(path(project_dir, page), obj)
    return obj


def _stored_rev(obj):
    """The revision a stored file holds, a cleared one's too (0 for no file or a damaged one)."""
    return _rev(obj.get("rev")) if obj is not None else 0


def next_rev(project_dir, page):
    """The next lettering revision for the page: the stored one + 1 (1 when never checked). A cleared answer's rev counts
    too: the own-PC client keeps a page's answer by its rev, so a rev must never come back."""
    return _stored_rev(_read_json(path(project_dir, page))) + 1


def clear(project_dir, page):
    """The page's answer is no longer about its picture (its check could not run on the new one, its lettering was
    thrown away): a later read is "never checked", not the answer for a picture that is gone. The file stays as
    {"rev": <its rev>, "left": [], "unchecked": true}, so next_rev still counts past that rev (a removed file would
    start again at 1). No file: nothing to clear. Never raises; when the marker cannot be written
    the file is removed instead (better a rev that starts again than an answer about another picture)."""
    p = path(project_dir, page)
    if not os.path.lexists(p):
        return
    obj = _read_json(p)
    if obj is not None and obj.get(UNCHECKED) is True and obj.get("left") == [] and LATER not in obj:
        return   # cleared already
    try:
        _write_json(p, {"rev": _stored_rev(obj), "left": [], UNCHECKED: True})
    except (OSError, ValueError):
        try:
            os.remove(p)
        except OSError:
            pass


# ---------------------------------------------------------------- the check after the answer (transapp/left_later.py)
LATER = "later"        # in a cleared answer: its check is still to come, for the lettered picture with this sum


def put_off(project_dir, page, pic):
    """The page was lettered and its check follows: the answer it had is cleared as `clear` does (it reads as never
    checked, its rev still counts), with the sum of the lettered picture's file to look at."""
    p = path(project_dir, page)
    _write_json(p, {"rev": _stored_rev(_read_json(p)), "left": [], UNCHECKED: True, LATER: pic})


def waits_for(project_dir, page):
    """The sum of the picture whose check is still to come (put_off), or None."""
    obj = _read_json(path(project_dir, page))
    pic = obj.get(LATER) if obj is not None and obj.get(UNCHECKED) else None
    return pic if isinstance(pic, str) and pic else None


def settle(project_dir, page, pic, left, of=None, under=()):
    """The answer of a check that was put off (`left` = its pieces; None = the page could not be looked at: never checked)
    for the lettered picture with the sum `pic` -> was it stored? Not when the page waits for no check any more, or for
    another picture's, or its picture is another one by now."""
    if not pic or waits_for(project_dir, page) != pic \
            or file_sum(os.path.join(project_dir, "out", page + ".png")) != pic:
        return False
    if left is None:
        clear(project_dir, page)
    else:
        write(project_dir, page, left, next_rev(project_dir, page), of, under or ())
    return True
