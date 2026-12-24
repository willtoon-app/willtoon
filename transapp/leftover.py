# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover check: what the finished page still holds in the source language's own script.

A reader never finds everything (a caption outside a balloon, a shout beside another shout, a sound effect kept as drawn,
a name it misread), and until this module no check looked at the page after it was lettered. This one reads the FINISHED
page with the reader the project already uses and keeps every piece that still carries letters of the source's script and
does not lie in a line that was kept on purpose.

What is on disk, per page (docs/CONTRACT.md §"A. Leftover check"):

    out/<page>_left.json = {"rev": <int>, "left": [{"box": [x0, y0, x1, y1], "text": "...", "score": 0.0 … 1.0,
                                                    "kind": "text" | "sfx" | "bubble"}]}

`kind` is the check's guess of what a piece is (the page's card says it; `_kind`): "bubble" = it lies in a speech bubble the
reader found, "sfx" = a sound effect (the layout model's own sound-effect class, or a reading that looks like one:
detect.sound_word / detect.starred), "text" = anything else (a caption, words in the art). An answer written before the
kind existed has none, and is read without it.

The sound-effect rule: sound effects the person chose to keep are never counted. A project set to "Speech bubbles and
narration only" (art_text "narration"), or one with "Also translate sound effects" off (the `sfx` option, off by default),
keeps its sound effects as drawn on purpose, so a piece of kind "sfx" is no leftover there and is not reported. A piece
that cannot be told apart from text stays reported. With "Also translate sound effects" on, sound effects are counted.

The same-script guard: where the translation is written in the letters the check counts as the source's (en -> es,
ru -> uk, ja <-> zh: `blind`), the check cannot tell a leftover from a translated line, so such a page is never checked
(typeset.check_left writes no answer), and an answer stored before the guard reads as never checked too (`read`).

`rev` is the page's lettering revision: the count of letterings recorded for the page so far, one more each time the check
runs over a newly written page. It lets a client tell two runs apart without reading the picture (a reader's answer for an
older rev is stale). An empty `left` means the page is clean, and is written as such — "clean" and "never checked" must
not look alike. An answer that is no longer about the page's picture (its check could not run, its lettering was thrown
away: `clear`) becomes {"rev": <the same int>, "left": [], "unchecked": true}: it reads as never checked (rev 0), and the
page's next answer still counts past its rev, so a rev a client has seen never comes back with another answer.

Cost: a source whose reader reads a whole page (paddle: ko, en, ru, zh …) takes one `page_lines` pass on the CPU; a Japanese
source loads the layout model and manga-ocr. The models are loaded once per worker process, and a one-page 💾 Apply is a
process of its own, so there the check takes far longer than the lettering. So a page whose answer still holds is not
looked at again: a stored answer also says what it was given for (`of`, below), and when only the lettering changed since,
in a way that cannot show anything new of the original (`holds`), the same pieces are stored again under the next rev and
no model is loaded. Any doubt = the page is looked at. What a kept answer does not do is give the reader a second chance: it
is not quite steady, and letters changed elsewhere on the page now and then make it see, or lose, a piece that stood there
all along (a few in a hundred on real pages); a kept answer repeats what it said last.

    "of" = {"v": 1, "base": sha256 of the erased picture's file, "asks": sha256 of all else the answer hangs on (the pair,
            the reader, the page's reading, the boxes kept on purpose, the sound-effect rule), "pic": sha256 of the lettered
            picture's file the answer is about}

An answer without `of` never holds: the page's next lettering looks at the page. That is one from before `of` existed, and
every one found with the layout model's boxes (a Japanese source): which boxes that model gives changes with letters
elsewhere on the page, so there an answer is only good for the very picture it was given for.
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
    before the guard existed would count every lettered line.

    A `left` entry whose box is not four finite numbers, or whose `text` is not a string, is dropped rather than handed to
    a reader that will .get() it (the rule the project's other JSON readers follow)."""
    obj = _read_json(path(project_dir, page))
    if obj is None or obj.get(UNCHECKED) or blind(*_pair(project_dir)):   # (cleared, or a pair it cannot check)
        return {"rev": 0, "left": []}
    out = {"rev": _rev(obj.get("rev")), "left": []}
    for e in obj.get("left") if isinstance(obj.get("left"), list) else []:
        b = e.get("box") if isinstance(e, dict) else None
        if not (isinstance(b, list) and len(b) == 4):
            continue
        try:
            box = [float(v) for v in b]
        except (TypeError, ValueError, OverflowError):   # (OverflowError: an integer too large for a float)
            continue
        if not all(v == v and v not in (float("inf"), float("-inf")) for v in box):
            continue
        text = e.get("text")
        if not isinstance(text, str):
            continue
        # page pixels, whole: what the contract says a box is, and what a client draws (a hand-edited 10.5 is rounded)
        piece = {"box": [int(round(v)) for v in box], "text": text, "score": _score(e.get("score"))}
        if e.get("kind") in KINDS:
            piece["kind"] = e["kind"]
        out["left"].append(piece)
    return out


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
        b = bb.get("bbox") if isinstance(bb, dict) else None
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
    when the target writes in those same letters (en -> es, ru -> uk, ja -> zh, zh -> ja, zh-hans -> zh-hant) every
    lettered line would come back as "left". Such a page is not checked (typeset.check_left: never checked, no spots)."""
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
    pass): find the text boxes on the finished page with the project's layout detector, read each crop with that reader,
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
    """Read the finished page `picture` (PIL) and answer what is left in the source's script.

    `reader` is the project's own reader (transapp.worker.ocr.load). Two ways to look at a page:

    - the reader has a line finder (`page_lines`: paddle for ko / en / ru / zh, which reads a whole page in bands): its
      own whole-page pass is used, as `source_left` documents;
    - it has none (manga-ocr for a Japanese source, VLM): `finder` (the project's layout detector on the finished page) and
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


# ---------------------------------------------------------------- an answer that still holds (see the head, "Cost")
# `of`["v"]: another number here = every stored answer is measured anew once. Raise it whenever a page could now be answered
# differently for the same picture and reading, which the sums in `of` cannot see: another LEFT_SCORE, LEFT_LETTERS or list
# of sound words (worker/detect.py), other model files of the reader, another rule in `holds`.
OF_RULE = 2
HOLD_NEAR = 4          # px round the letters that went that must be plain ground too (at least; 1/300 of the short side)
HOLD_STEP = 20         # a pixel further than this from its ground's colour (0 … 255, any channel) is not plain …
HOLD_SHARE = 0.01      # … and this share of such pixels is what paper grain and JPEG noise reach
HOLD_MARK = 32         # a pixel this far off is a mark, not grain …
HOLD_MARKS = 6         # … and more of them than this could be a small letter
HOLD_INK = 90          # a pixel this far from the ground's colour is ink: the original's letters, a mark beside the ground
HOLD_REST = 3          # the ground where the original had ink may differ this much from the rest of it (a faint rest)
HOLD_ROW = 60          # px beside the letters that went in which the reader may have taken original text for their line …
HOLD_LETTER = (70, 60)   # … and the widest and tallest single letter there (these two grow with the page, as HOLD_NEAR does)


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
    """What an answer hangs on besides the lettering -> {"v", "base", "asks"}, or None when it cannot be said (the page is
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
    return {"v": OF_RULE, "base": base, "asks": hashlib.sha256(asks.encode("utf-8", "surrogatepass")).hexdigest()}


def stored_for(project_dir, page, of, picture):
    """The page's stored pieces when their answer was given for exactly this (`of` = about(…)) and for the lettered
    picture that is still there (`picture`, its file) -> a list ([] = nothing left), else None."""
    obj = _read_json(path(project_dir, page))
    was = obj.get("of") if obj is not None and not obj.get(UNCHECKED) else None
    if of is None or not isinstance(was, dict) or not isinstance(was.get("pic"), str):
        return None
    if {k: was.get(k) for k in of} != of or was["pic"] != file_sum(picture):
        return None
    got = read(project_dir, page)
    return got["left"] if got["rev"] > 0 and len(got["left"]) == len(obj.get("left") or []) else None


def _rest(ground, orig):
    """Does the plain ground under letters that went still show the original's letters faintly? `ground`, `orig` = its
    pixels (n × 3) on the page before any letters and on the source picture. The pixels where the source had ink are
    compared with the others: their colour, and how far they are from the ground's colour (grain hides neither)."""
    import numpy as np

    middle = np.median(ground, axis=0)
    ink = np.abs(orig - middle).max(axis=1) > HOLD_INK
    if ink.sum() <= 50 or (~ink).sum() <= 50:
        return False
    off = np.abs(ground - middle).max(axis=1)
    return bool(np.abs(ground[ink].mean(axis=0) - ground[~ink].mean(axis=0)).max() > HOLD_REST
                or abs(off[ink].mean() - off[~ink].mean()) > HOLD_REST)


def _beside(clean, middle, box, near):
    """Do two or more letter-sized marks stand in the row of the letters that went (`box`, their rectangle), the nearest at
    most HOLD_ROW away, on the page before any letters (`clean`; `middle` = the ground's colour there)? The reader may have
    read them and those letters as one line, and so have missed them."""
    import cv2
    import numpy as np

    x0, y0, x1, y1 = box
    reach, wide, tall = (int(round(v * near / HOLD_NEAR)) for v in (HOLD_ROW, *HOLD_LETTER))
    far = reach + wide   # (a letter that starts within reach, and the one next to it)
    # (so far out that a mark which is cut off here is larger than a letter)
    ax, ay = max(0, x0 - far - wide - 1), max(0, y0 - tall - 1)
    part = clean[ay:y1 + tall + 2, ax:x1 + far + wide + 2].astype(np.int16)
    _, _, marks, _ = cv2.connectedComponentsWithStats((np.abs(part - middle).max(axis=2) > HOLD_INK).astype(np.uint8), connectivity=8)
    away = [max(x + ax - x1, x0 - x - ax - w, 0) for x, y, w, h, area in marks[1:].tolist()
            if 3 <= w <= wide and 8 <= h <= tall and area >= 25 and y + ay < y1 and y + ay + h > y0]
    return sum(d <= far for d in away) >= 2 and min(away) <= reach


def holds(old, new, clean, left, unsure=(), orig=None):
    """Does the answer `left` for the lettered page `old` also hold for the page as it is lettered now (`new`)? `clean` =
    the page before any letters, the same for both; `orig` = the source picture (None: not compared); all RGB arrays of
    one size. True only when nothing of the original can have come to light or changed under a piece:

    - no piece of `left` lies where the page changed (it may be covered now, or a line put right by hand);
    - no line that may itself read as the source changed (`unsure` = [(its ink as a mask, (x, y) of its corner)]: a
      translation with letters of the source's own script, a line drawn by the agent's own lettering);
    - where old letters went, the page under and round them is plain ground (paper in a balloon): on a drawing, or
      beside anything drawn, a piece of the original could have been covered by them when the page was looked at;
    - that ground does not show the original's letters faintly (_rest), and no letters of the original stand beside it in
      the same row (_beside): the reader may see either only now that the letters are gone.
    """
    import cv2
    import numpy as np

    if old.shape != new.shape or old.shape != clean.shape or (orig is not None and orig.shape != old.shape):
        return False
    changed = (old != new).any(axis=2)
    if not changed.any():
        return True
    H, W = changed.shape
    near = max(HOLD_NEAR, int(round(min(H, W) / 300)))
    wide = cv2.dilate(changed.astype(np.uint8), np.ones((2 * near + 1, 2 * near + 1), np.uint8)) > 0
    for e in left:
        x0, y0, x1, y1 = e["box"]
        if wide[max(0, y0):max(0, y1) + 1, max(0, x0):max(0, x1) + 1].any():
            return False
    for ink, (x, y) in unsure:
        if ink is None:
            return False
        h, w = ink.shape
        if (wide[y:y + h, x:x + w] & ink).any():
            return False
    gone = changed & (old != clean).any(axis=2)
    if not gone.any():
        return True
    # one ground per group of letters that went (about a line, a balloon): its pixels = the letters and `near` round them
    ground = cv2.dilate(gone.astype(np.uint8), np.ones((2 * near + 1, 2 * near + 1), np.uint8)) > 0
    n, groups, boxes, _ = cv2.connectedComponentsWithStats(
        cv2.dilate(gone.astype(np.uint8), np.ones((8 * near + 1, 8 * near + 1), np.uint8)), connectivity=8)
    for i in range(1, n):
        x, y, w, h = (int(v) for v in boxes[i][:4])
        here = groups[y:y + h, x:x + w] == i
        at = here & ground[y:y + h, x:x + w]
        px = clean[y:y + h, x:x + w][at].astype(np.int16)
        middle = np.median(px, axis=0)
        off = np.abs(px - middle).max(axis=1)
        if (off > HOLD_MARK).sum() > HOLD_MARKS or (off > HOLD_STEP).mean() > HOLD_SHARE:
            return False
        if orig is not None and _rest(px, orig[y:y + h, x:x + w][at].astype(np.int16)):
            return False
        ys, xs = np.nonzero(here & gone[y:y + h, x:x + w])
        if _beside(clean, middle, (x + int(xs.min()), y + int(ys.min()), x + int(xs.max()), y + int(ys.max())), near):
            return False
    return True


def write(project_dir, page, left, rev, of=None):
    """Store the answer for the page -> the object written. `rev` is the page's lettering revision (see run); `of` = what
    the answer was given for (about(…) and the lettered picture's sum), kept for the page's next lettering."""
    obj = {"rev": _rev(rev),
           "left": [{"box": [int(round(float(v))) for v in e["box"]], "text": str(e["text"]), "score": _score(e["score"]),
                     **({"kind": e["kind"]} if e.get("kind") in KINDS else {})}
                    for e in (left or [])],
           **({"of": of} if of else {})}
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


def settle(project_dir, page, pic, left, of=None):
    """The answer of a check that was put off (`left` = its pieces; None = the page could not be looked at: never checked)
    for the lettered picture with the sum `pic` -> was it stored? Not when the page waits for no check any more, or for
    another picture's, or its picture is another one by now."""
    if not pic or waits_for(project_dir, page) != pic \
            or file_sum(os.path.join(project_dir, "out", page + ".png")) != pic:
        return False
    if left is None:
        clear(project_dir, page)
    else:
        write(project_dir, page, left, next_rev(project_dir, page), of)
    return True
