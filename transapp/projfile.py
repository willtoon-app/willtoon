# SPDX-License-Identifier: AGPL-3.0-only
"""The project file (.willtoon, CONTRACT §2.9): one project saved as one file, and opened again as a new project.

A plain ZIP, its entries stored without packing (pictures are packed already), in a fixed order with fixed dates:

    manifest.json            first: {"willtoon": "project", "format": 1, "app", "src", "dst", "strip", "pages": [names in
                             order], "files": [[entry, bytes, sha256], …]} — every other entry, in the file's order
    project.json             what goes on out of job.json (PROJECT: an allow-list; a new field stays out until it is added
                             here), and `added_used`: {page: how many added text boxes its picture holds, 3 at most}
    marks.json               the marked lines (transapp/marks.py), when there are any
    pages/<p>/src.<ext>      the source page, then PAGE_ENTRIES: layout, translations, masks, cleaned and finished page,
                             reports, drawing
    hist/<p>/index.json      the page's undo history (transapp/history.py), then each step's files and the saved pages'
                             contents, each once, named by its sha256

Never in it: keys, the account, credits, prices, the billing record, folder paths, logs, links, the names of the uploaded
files, run times. A deleted page is gone; a hidden one is in it.

The file comes from anywhere, so opening trusts nothing in it: names (only the ones above), number and sizes (before a byte
is unpacked), sha256, JSON by schema, pictures by their headers and rows, sizes of a page's pictures against its source,
the agent's lettering by today's check, history steps and their contents. Opening is all or nothing: a folder of its own,
checked, then renamed into place. The hosted job (deploy/openfile.py) runs the same checks page by page.
"""
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile

from . import __version__, checks, download, draw, history, langs, line_looks, namecap, names as names_mod, pageformats, pageimport
from . import marks as marks_mod, signs_later, who as who_mod

EXT = ".willtoon"
KIND = "project"               # GET …/download?what=project
FORMAT = 1
MIME = "application/zip"
MANIFEST = "manifest.json"
PROJECT = "project.json"
MARKS = "marks.json"
MB = 1024 * 1024
FREE_ADDED = 3                 # of a page's added text boxes, how many `added_used` counts at most
SIZE_TIMES = 4                 # the whole file: at most this many times the pages one project may bring
SPARE = 256 * MB               # free space that must be left on the disk after opening or saving
ENTRIES = 120000               # entries of one file, whatever its pages
PAGE_ENTRY_MAX = 900           # … and of one page: its own files and 30 steps with their contents
MANIFEST_MAX = 16 * MB          # the file's own list, more than a real one of 500 pages comes to (= web/projfile_cloud.js LIST_MAX)
JSON_MAX = 16 * MB             # one JSON entry
BRACKETS = 10 ** 6             # "[" and "{" in one JSON: an empty pair is 3 bytes in a file and some 60 in memory
WORK = "opening-"              # the work folder's name in the user's folder (swept at the start of the app)

# a page's files: the entry's name under pages/<p>/, the project's folder, what follows the page's name there
PAGE_ENTRIES = history.BOX_FILES + (("draw.json", "draw", ".json"),) \
    + tuple((f"draw.{k}.png", "draw", f".{k}.png") for k in draw.PARTS)
_PLACE = {n: (d, rest) for n, d, rest in PAGE_ENTRIES}
PAGE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}\Z")   # (no "_": the hosted side takes what follows one for a part's name)
_DEVICE = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)\Z", re.I)   # names Windows gives to devices
_STEP = r"(?:base|s\d{4,9})"
_SNAP = re.compile(_STEP + r"\.(?:text\.json|mask_text\.png|mask_bubbles\.png|draw\.json|draw\.(?:mul|top|frames)\.png|box\.json)\Z")
_MASK_MODES = ("L", "P", "1", "I;16", "I")   # one number a pixel; the reader's text mask numbers its pieces with 16 bits
_MASK_NAMES = tuple(name + ".png" for _, name in history.MASKS)


class Refused(ValueError):
    """A project file that is not opened (or a project that is not saved), with the sentence the person reads."""

    def __init__(self, code, msg, status=400):
        super().__init__(msg)
        self.code, self.status = code, status


SAY = {
    "not_project": "This is not a Willtoon project file.",
    "damaged": "This project file is damaged or incomplete. Save the project again and open the new file.",
    "newer": "This file was saved by a newer version of Willtoon. Update Willtoon to open it.",
    "too_big": "a file is too big: at most {mb:.0f} MB per file",   # (web/i18n.js srv.tooBig)
    "no_room": "There is not enough free space on the disk.",
    "no_rights": "The project folder cannot be written.",
    "running": "Wait until the translation has finished, or stop it first.",
    "unreadable": "Page {page} is damaged.",
}


def refuse(code, **kw):
    return Refused(code, SAY[code].format(**kw), 409 if code == "running" else 507 if code in ("no_room", "no_rights") else 400)


class _Bad(Exception):
    """Something in the file is not as this app writes it: `where` is for the log only (never the person's text)."""


def on(cfg):
    """Is saving and opening project files switched on (config [features] project_file; on unless it says false)?"""
    return ((cfg or {}).get("features") or {}).get("project_file") is True


def os_refusal(e):
    """A file error while a project is saved or opened -> the sentence (never the path the error names)."""
    if e.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1), errno.EFBIG):
        return refuse("no_room")
    if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return refuse("no_rights")
    return None


# ---------------------------------------------------------------- JSON by schema
# A spec is a function (value, where) that raises _Bad. Known keys are typed and ranged; an unknown key stays (a later
# version of the same format may add one) as long as the general limits below hold for it.
_CODE = re.compile(r"[A-Za-z0-9_.+:#-]{0,60}\Z")
_UNIT_KEY = re.compile(r"(?:0|[1-9][0-9]{0,5})\Z")   # a line's number, as the app writes it: "01" would be the same line under a second name
_SURROGATE = re.compile("[\ud800-\udfff]")
_NUM_MAX = 1e15


def _num(lo=-_NUM_MAX, hi=_NUM_MAX):
    def f(v, w):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:   # (no NaN either)
            raise _Bad(w)
    return f


def _int(lo=0, hi=10 ** 9):
    def f(v, w):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise _Bad(w)
    return f


def _bool(v, w):
    if not isinstance(v, bool):
        raise _Bad(w)


def _code(v, w):
    if not isinstance(v, str) or not _CODE.match(v):
        raise _Bad(w)


def _text(most):
    def f(v, w):
        if not isinstance(v, str) or len(v) > most:
            raise _Bad(w)
    return f


def _one(*values):
    def f(v, w):
        if isinstance(v, bool) or v not in values:
            raise _Bad(w)
    return f


def _opt(spec):
    return lambda v, w: None if v is None else spec(v, w)


def _any(v, w):
    pass


def _either(*specs):
    def f(v, w):
        for s in specs:
            try:
                return s(v, w)
            except _Bad:
                pass
        raise _Bad(w)
    return f


def _list(spec, most, least=0):
    def f(v, w):
        if not isinstance(v, list) or not least <= len(v) <= most:
            raise _Bad(w)
        for x in v:
            spec(x, w + "[]")
    return f


def _map(key, spec, most):
    def f(v, w):
        if not isinstance(v, dict) or len(v) > most:
            raise _Bad(w)
        for k, x in v.items():
            if not (key.match(k) if hasattr(key, "match") else len(k) <= key):
                raise _Bad(w + " key")
            spec(x, w + ".#")
    return f


def _obj(need=(), only=False, **fields):
    """`only`: no other key than these."""
    def f(v, w):
        if not isinstance(v, dict) or any(k not in v for k in need) or only and any(k not in fields for k in v):
            raise _Bad(w)
        for k, x in v.items():
            if k in fields:
                fields[k](x, w + "." + k)
    return f


_COORD = _num(-10 ** 6, 10 ** 6)
_BOX = _list(_COORD, 4, 4)
_LINE = _text(checks.LINE_MOST)   # (what a page may hold: checks.py; the app writes no more than that itself)
_T = _num(0, 1e12)
_ID = _int(0, 999999)

_ART = _obj(**{"for": _LINE, "got": _code, "rounds": _int(0, 1000), "s": _num(0, 1e7), "why": _code, "with": _code})
_LOOK = _obj(by=_code, t=_num(0, 1e12), v=_int(0, 1000), off=_list(_COORD, 2, 2), region=_BOX, svg=_text(line_looks.SVG_STORED),
             default=_bool, spec=_obj(lines=_list(_text(line_looks.LINE_MAX), line_looks.MAX_LINES)), **{"for": _LINE})
_TR_UNIT = _obj(src=_LINE, tr=_LINE, ko=_LINE, keep=_bool, keep_why=_opt(_code), scale=_opt(_num(0, 100)), font=_opt(_code),
                dir=_opt(_one("", "v", "h")), box=_opt(_BOX), px=_opt(_num(0, 10000)), redo=_bool, hint=_text(marks_mod.NOTE_MAX),
                faults=_list(_code, 100), art=_ART, look=_LOOK)
_NAMES = _map(400, _opt(_text(2000)), 5000)
TRANS = _obj(("units",), units=_map(_UNIT_KEY, _TR_UNIT, checks.PAGE_LINES), names=_opt(_NAMES))
_FLAG = _either(_bool, _code)
_LAY_UNIT = _obj(("id", "kind", "bbox", "blocks", "bubble"), id=_ID, kind=_code, bbox=_BOX, blocks=_list(_ID, 5000), bubble=_opt(_int(-1, 10 ** 6)),
                 src=_LINE, src_finder=_opt(_LINE), src_read=_opt(_LINE), vertical=_bool, low=_bool, low_score=_bool,
                 hand=_bool, keep=_bool, caption=_bool, ground=_opt(_code), repeated=_list(_ID, 5000), no_letters=_bool, extra=_FLAG,
                 columns=_int(0, 10 ** 4), low_weak=_bool, was_sfx=_bool, put_back=_bool, faint=_bool)
_BLOCK = _obj(("id", "bbox"), id=_ID, kind=_code, bbox=_BOX, bubble=_opt(_int(-1, 10 ** 6)), src=_LINE,
              src_finder=_opt(_LINE), src_ocr=_opt(_LINE), weak=_bool, angle=_opt(_COORD), vertical=_bool, score=_opt(_COORD), doubt=_FLAG, extra=_FLAG, found=_FLAG, hand=_bool,
              reread=_bool, letters=_opt(_BOX))
_PANELS = _opt(_list(_BOX, 2000))
LAYOUT = _obj(("w", "h", "blocks", "units"), page=_code, src=_text(255), w=_int(1, 10 ** 6), h=_int(1, 10 ** 6), ocr=_opt(_code),
              ocr_pending=_bool, finder=_opt(_code), finder_read=_opt(_code), panels=_PANELS, panels_user=_PANELS,
              blocks=_list(_BLOCK, 5000), bubbles=_list(_obj(bbox=_BOX, score=_opt(_COORD), paper=_bool, pair=_int(0, 5000), chain=_list(_int(0, 5000), 5000)), 5000),
              units=_list(_LAY_UNIT, checks.PAGE_LINES), reader_saw=_list(_obj(("blocks", "src"), blocks=_list(_ID, 5000), src=_LINE), 5000))
_FACTS = dict(src_angle=_opt(_COORD), src_dir=_opt(_code), src_fill=_opt(_code), src_outline=_opt(_code),
              src_outline_px=_opt(_COORD), src_px=_opt(_COORD), src_stacked=_opt(_bool))
FIT = _map(_UNIT_KEY, _obj(**{"as": _opt(_code)}, area=_opt(_BOX), by=_code, dir=_opt(_code),
                           faults=_list(_code, 100), font=_opt(_code),
                           lines=_opt(_int(0, 10000)), look=_opt(_code), mode=_opt(_code), scale=_opt(_COORD), size=_opt(_COORD),
                           size_ratio=_opt(_COORD), target=_opt(_COORD), wide=_opt(_bool), made=_LOOK, **_FACTS), 5000)
_LEFT = _list(_obj(box=_BOX, kind=_code, score=_opt(_COORD), text=_LINE, words=_bool), 5000)
LEFT = _obj(left=_LEFT, under=_LEFT, of=_opt(_map(40, _any, 40)), rev=_int(0, 10 ** 9), v=_int(0, 10 ** 9))
FACTS = _obj(v=_int(0, 1000), lines=_map(_UNIT_KEY, _obj(bbox=_opt(_BOX), **_FACTS), 5000))
CLEAN = _obj(units=_map(_UNIT_KEY, _obj(fault=_opt(_code), blobs=_opt(_COORD), ink=_opt(_COORD), left=_opt(_COORD),
                                        same=_opt(_COORD)), 5000))
_DRAW = dict(v=_one(1), w=_opt(_int(1, 10 ** 6)), h=_opt(_int(1, 10 ** 6)), frames=_list(_any, draw.MAX_FRAMES),
             parts=_list(_one(*draw.PARTS), len(draw.PARTS)))
DRAW = _obj(("v", "w", "h", "frames", "parts"), rev=_int(0, 10 ** 9), **_DRAW)
KEPT = _obj(kept=_opt(_map(40, _COORD, 5000)))   # (in the facts: the letter sizes a page remembers, typeset.py)
_ENTRY_SPECS = {"layout.json": LAYOUT, "trans.json": TRANS, "clean.json": CLEAN, "fit.json": FIT, "left.json": LEFT,
                "facts.json": lambda v, w: (FACTS(v, w), KEPT(v, w)), "draw.json": DRAW}
SNAP = _obj(("layout", "trans"), layout=_opt(LAYOUT), trans=_opt(TRANS))
_PARTS = _list(_one("text", "draw", history.HIDE), 2)
_STEP_SPEC = _obj(("id", "who", "what", "t", "parts"), id=lambda v, w: None if isinstance(v, str) and re.match(r"s\d{4,9}\Z", v)
                  else _raise(w), who=_one(*history.WHO), what=_one(*history.WHAT), t=_T, parts=_PARTS, n=_int(0, 10 ** 6),
                  g=_text(200), own=_int(0, 10 ** 6), back=_code, wait=lambda v, w: None if v is True else _raise(w))
INDEX = _obj(("v", "seq", "cursor", "base", "steps"), v=_one(1), seq=_int(0, 10 ** 8), cursor=_int(0, history.DEPTH),
             base=_obj(("parts",), t=_opt(_T), parts=_PARTS, own=_int(0, 10 ** 6)), steps=_list(_STEP_SPEC, history.DEPTH))

_PAGE = re.compile(PAGE_RE.pattern)
_NAME_TEXT = _text(200)
_LOOKS = _obj(verdict=_opt(_code), pages=_map(_UNIT_KEY, _code, 5000), sampled=_list(_int(0, 10 ** 6), 5000), n=_int(0, 10 ** 6),
              skipped=_list(_either(_code, _int(0, 10 ** 6)), 5000), left_out=_list(_obj(page=_either(_code, _int(0, 10 ** 6)), kind=_code), 5000),
              strip=_bool, skip=_bool, kept=_int(0, 10 ** 6))
PROJECT_KEYS = dict(
    title=_text(1024),
    options=_obj(("src", "dst"), src=_code, dst=_code, rtl=_bool, strip=_opt(_bool), font=_opt(_code), direction=_opt(_code),
                 size=_opt(_num(0, 100)), caps=_bool, honorifics=_code, sfx=_bool, picture=_bool, skip_plain=_bool, finder=_bool,
                 art_text=_code, model=_code, ocr=_code, who=_one(*who_mod.MODES), style_note=_text(who_mod.STYLE_MAX)),
    reader=_obj(rtl=_bool, strip=_bool), glossary=_map(400, _text(2000), names_mod.MODEL_MOST + names_mod.MAX_NAMES),
    names=_obj(set=_map(400, _obj(tr=_text(400), by=_code, t=_T), 1000), off=_list(_text(400), 1000),
               later=_list(_obj(src=_text(400), to=_text(400), by=_code, t=_T, **{"from": _text(400)}), 1000)),
    hidden=_list(_code, 5000), who_pages=_map(_PAGE, _one(*who_mod.KINDS), 5000),
    strip_cut=_opt(_obj(**{"forced": _int(), "from": _int(), "height": _int(), "pieces": _int(), "width": _int()})),
    finder_todo=_list(_code, 5000), redo=_list(_obj(("page", "what"), page=_code, what=_one("read", "translate", "line", "letter")), 5000),
    looks=_opt(_LOOKS), caption_look=_obj(("dst",), dst=_code, face=_code, weight=_int(1, 4), italic=_bool, upper=_bool), lang_answer=_code,
    added_used=_map(_PAGE, _int(0, FREE_ADDED), 5000),
    signs=_either(_map(_PAGE, _list(_int(0, 999999), checks.PAGE_LINES), 5000), _list(_code, 5000)))   # (a list of pages: an earlier form, read as none)
PROJECT_SPEC = _obj(("title", "options"), **PROJECT_KEYS)
CAPTION_LOOK = ("dst", "face", "weight", "italic", "upper")   # (art_plan.Captions)
_SHA = lambda v, w: None if isinstance(v, str) and history.SHA_RE.match(v) else _raise(w)   # noqa: E731


def _raise(w):
    raise _Bad(w)


def _file_row(v, w):
    if not isinstance(v, list) or len(v) != 3:
        raise _Bad(w)
    _text(120)(v[0], w)
    _int(0, 2 ** 40)(v[1], w)
    _SHA(v[2], w)


MANIFEST_SPEC = _obj(("willtoon", "format", "app", "src", "dst", "strip", "pages", "files"), only=True, willtoon=_one("project"), format=_one(FORMAT), app=_code, src=_code, dst=_code, strip=_bool,
                     pages=_list(lambda v, w: None if isinstance(v, str) and PAGE_RE.match(v) and not _DEVICE.match(v)
                                 else _raise(w), 5000, 1), files=_list(_file_row, ENTRIES, 1))


def _letters(rows, w):
    """A page's lines (or its blocks) together: at most checks.PAGE_LETTERS of each of their texts."""
    rows = list(rows)
    for k in checks.TEXTS:
        if checks.page_letters(rows, k) > checks.PAGE_LETTERS:
            raise _Bad(f"{w}: {k}: too many letters")


def _pairs(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("a key twice")
    return d


def _no_const(_name):
    raise ValueError("not a number")


def _general(v, w):
    """The limits every value holds to, a known key or not: depth, number of values, length of a text, no text that
    cannot be written as UTF-8, no NUL, finite numbers."""
    todo, n = [(v, 0)], 0
    while todo:
        x, depth = todo.pop()
        n += 1
        if depth > 12 or n > 400000:
            raise _Bad(w + ": too deep or too many values")
        if isinstance(x, dict):
            for k in x:
                if len(k) > 400 or "\0" in k or _SURROGATE.search(k):
                    raise _Bad(w + ": a key")
            todo += [(y, depth + 1) for y in x.values()]
        elif isinstance(x, list):
            todo += [(y, depth + 1) for y in x]
        elif isinstance(x, str):
            if len(x) > 64 * 1024 or "\0" in x or _SURROGATE.search(x):
                raise _Bad(w + ": a text")
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            if not abs(x) <= _NUM_MAX:   # (an int of any length compares; NaN does not)
                raise _Bad(w + ": a number")


def light(data, where):
    """JSON bytes from a file that may be read: their brackets counted before a value is made of them (raises _Bad)."""
    if data.count(b"[") + data.count(b"{") > BRACKETS:
        raise _Bad(where + ": too many values")
    return data


def read_json(data, spec, where):
    """JSON bytes from a file -> the value, checked by `spec` (raises _Bad)."""
    if len(data) > (MANIFEST_MAX if where == MANIFEST else JSON_MAX):
        raise _Bad(where + ": too long")
    light(data, where)
    try:
        v = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_no_const)
    except (ValueError, RecursionError):
        raise _Bad(where + ": not JSON") from None
    if where != MANIFEST:
        _general(v, where)
    spec(v, where)
    return v


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


# ---------------------------------------------------------------- the entries' names and places
def place_of(entry, pages):
    """Where an entry goes in the project's folder -> (page | None, its path there, "/" between folders). Raises _Bad for
    any name this module does not write: the names are a fixed list, so no "..", no absolute path, no other folder."""
    bits = entry.split("/")
    if len(bits) != 3 or bits[1] not in pages:
        raise _Bad("an entry's name")
    top, p, name = bits
    if top == "pages":
        if name in _PLACE:
            d, rest = _PLACE[name]
            return p, f"{d}/{p}{rest}"
        stem, ext = os.path.splitext(name)
        if stem == "src" and ext in download.PAGE_EXT:
            return p, f"src/{p}{ext}"
    elif top == "hist":
        if name == "index.json":
            return p, f"hist/{p}.json"
        if _SNAP.match(name) or history.BLOB_RE.match(name):
            return p, f"hist/{p}/{name}"
    raise _Bad("an entry's name")


# ---------------------------------------------------------------- one page's files checked, in a project's folder
class Checker:
    """The checks of one opened project's pages: `root` holds the files at their places in a project (place_of). `dst`:
    the project's target language; `mp`: megapixels a page may have. `ends`: a history that leads to an unfinished page, but for
    the one that waits, is refused (else the caller looks at every saved page itself: deploy/openfile.py _steps). `tick`: called
    before each picture and each JSON file (it raises when the opening is to end)."""

    def __init__(self, root, dst, mp, ends=False, tick=lambda: None):
        self.root, self.dst, self.mp, self.ends, self.tick = root, dst, mp, ends, tick
        self.ok = set()   # pictures of the page in hand already looked at: (sha256, size, layer or not)

    def _bytes(self, rel):
        self.tick()
        with open(os.path.join(self.root, *rel.split("/")), "rb") as f:
            return f.read()

    def _picture(self, rel, size, modes=draw.MODES, same=None):
        """A picture the app made: a whole still PNG of the page's size (no decode), or the source page itself (`same`:
        its sha256: a page left as it came)."""
        data = self._bytes(rel)
        if same is not None and data.startswith(draw.PNG_MAGIC) and hashlib.sha256(data).hexdigest() == same:
            return
        try:
            draw.check_png(data, size, "picture", most=size[0] * size[1] * 4 + size[1] + size[0] * size[1] // 16 + 65536, modes=modes)
        except draw.DrawError as e:
            raise _Bad(f"{rel}: {e}") from None

    def _look(self, look, w, h, where):
        """A line's own lettering as stored: a spec must be one today's check gives back unchanged, a drawing (SVG) one
        that passes the sanitiser and holds only what the sanitiser writes."""
        k = line_looks.kind(look)
        if k is None:
            raise _Bad(where + ": look")
        if look.get("by") not in line_looks.WHO:
            raise _Bad(where + ": look by")
        if k == "spec":
            raw = look["spec"]
            spec = dict(raw)
            fonts = langs.target(self.dst).fonts
            font = spec.get("font")
            if font is not None and font not in fonts:   # a font this side does not have: drawn with its usual one
                _code(font, where + ": look font")
                spec.pop("font")
            try:
                got, clamps = line_looks.check_spec(spec, w, h, self.dst, " ".join(x for x in raw.get("lines") or []))
            except (line_looks.Refused, TypeError, ValueError) as e:
                raise _Bad(f"{where}: look spec: {type(e).__name__}") from None
            if clamps or got != spec:
                raise _Bad(where + ": look spec is not a stored one")
        elif k == "svg":
            from .worker import svg_safe
            r = look["region"]
            if not (0 <= r[0] < r[2] <= w and 0 <= r[1] < r[3] <= h):
                raise _Bad(where + ": look region")
            try:
                rep = svg_safe.sanitise(look["svg"], (r[2] - r[0], r[3] - r[1]))
                bad = not rep["ok"] or rep["unsafe"] or svg_safe.verify(look["svg"].encode("utf-8"))
            except Exception as e:   # noqa: BLE001 (whatever its XML reader raises)
                raise _Bad(f"{where}: look svg: {type(e).__name__}") from None
            if bad:
                raise _Bad(where + ": look svg")

    def _looks(self, trans, w, h, where, seen):
        _letters((trans.get("units") or {}).values(), where)
        for u in (trans.get("units") or {}).values():
            look = u.get("look")
            if look is not None:
                key = json.dumps(look, sort_keys=True)
                if key not in seen:
                    self._look(look, w, h, where)
                    seen.add(key)

    def _drawing(self, meta, where):
        try:
            draw.check_frames(meta["frames"])
        except draw.DrawError as e:
            raise _Bad(f"{where}: {e}") from None
        if meta["parts"] and not (meta["w"] and meta["h"]) or len(set(meta["parts"])) != len(meta["parts"]):
            raise _Bad(where + ": layers")

    def _layers(self, meta, prefix, have):
        for k in meta["parts"]:
            rel = f"{prefix}.{k}.png"
            if rel not in have:
                raise _Bad(rel + " is not there")
            key = (have[rel], meta["w"], meta["h"])   # (one layer stands in many steps of the history)
            if key in self.ok:
                continue
            try:
                draw.check_png(self._bytes(rel), (meta["w"], meta["h"]), "layer")
            except draw.DrawError as e:
                raise _Bad(f"{rel}: {e}") from None
            self.ok.add(key)

    def page(self, p, have):
        """One page: `have` = {its path in the project: sha256} of the files that came for it (every one already hashed).
        -> {"size": [w, h], "done": lettered, "layout", "trans": the parsed files or None, "index": its history or None}.
        Raises _Bad."""
        src = [r for r in have if r.startswith("src/")]
        if len(src) != 1:
            raise _Bad("a page needs one source picture")
        path = os.path.join(self.root, *src[0].split("/"))
        try:
            download.check_picture(path, "the page", self.mp)
            with pageformats.open_page(path) as im:
                size = tuple(im.size)
        except ValueError as e:
            raise _Bad(f"{src[0]}: {e}") from None
        except Exception as e:   # noqa: BLE001 (whatever Pillow raises for a header it cannot read)
            raise _Bad(f"{src[0]}: {type(e).__name__}") from None
        self.ok = set()
        raw, out = have[src[0]], {"size": list(size), "done": f"out/{p}.png" in have, "layout": None, "trans": None, "index": None}
        looks, checked = set(), {}
        for name, d, rest in PAGE_ENTRIES:
            rel = f"{d}/{p}{rest}"
            if rel not in have:
                continue
            v = self._entry(name, rel, size, raw, looks)
            checked[(have[rel], name)] = True
            if name in ("layout.json", "trans.json"):
                out[name[:-5]] = v
            elif name == "draw.json":
                self._layers(v, f"draw/{p}", have)
        if out["trans"] is not None and out["layout"] is None:
            raise _Bad("translations without a layout")
        if out["layout"] is not None and not {f"masks/{p}_{k}.png" for k, _ in history.MASKS} <= set(have):
            raise _Bad("a page that was read without its masks")
        if any(f"draw/{p}.{k}.png" in have for k in draw.PARTS) and f"draw/{p}.json" not in have:
            raise _Bad("a drawing without its list")
        if any(r.startswith(f"hist/{p}") for r in have):
            out["index"] = self._history(p, have, size, raw, looks, checked)
        return out

    def _entry(self, name, rel, size, raw, looks):
        """One file of BOX_FILES or the drawing's list, by its name. -> the parsed JSON, or None for a picture."""
        if name.startswith("draw.") and name.endswith(".png"):
            return None   # (checked with its list)
        if name.endswith(".png"):
            self._picture(rel, size, _MASK_MODES if name.startswith("mask_") else draw.MODES,
                          None if name.startswith("mask_") else raw)
            return None
        v = read_json(self._bytes(rel), _ENTRY_SPECS[name], rel)
        if name == "layout.json":
            self._layout(v, size, rel)
        elif name == "trans.json":
            self._looks(v, size[0], size[1], rel, looks)
        elif name == "draw.json":
            self._drawing(v, rel)
        return v

    @staticmethod
    def _layout(v, size, rel):
        if (v["w"], v["h"]) != tuple(size):
            raise _Bad(rel + ": another size than the page")
        ids = [u["id"] for u in v["units"]]
        if len(set(ids)) != len(ids):
            raise _Bad(rel + ": a line's number twice")
        for x0, y0, x1, y1 in (u["bbox"] for k in ("units", "blocks") for u in v[k]):
            if not (x0 <= x1 and y0 <= y1 and x0 <= size[0] and y0 <= size[1] and x1 >= 0 and y1 >= 0):
                raise _Bad(rel + ": a box beside the page")
        _letters(v["units"], rel)
        _letters(v.get("blocks") or [], rel)
        _letters(v.get("reader_saw") or [], rel)

    def _history(self, p, have, size, raw, looks, checked):
        """The page's history: the index (steps in order, each with its own number, the position inside), every snapshot of
        a step the index names, every saved page's contents (each as the file its record names it for), nothing else."""
        rel = f"hist/{p}.json"
        if rel not in have:
            raise _Bad("history files without their list")
        idx = read_json(self._bytes(rel), INDEX, rel)
        nums = [int(s["id"][1:]) for s in idx["steps"]]
        if idx["cursor"] > len(nums) or nums != sorted(set(nums)) or (nums and nums[-1] > idx["seq"]) \
                or any(s["id"] != f"s{int(s['id'][1:]):04d}" for s in idx["steps"]):
            raise _Bad(rel + ": steps")
        for s in idx["steps"]:
            hide = s["what"] in ("hide", "show")
            if not s["parts"] or hide != (s["parts"] == [history.HIDE]) or (not hide and history.HIDE in s["parts"]):
                raise _Bad(rel + ": a step's parts")
            if "wait" in s and (s["parts"] != ["text"] or s["what"] not in ("reread", "retranslate")):   # (CONTRACT §2.7)
                raise _Bad(rel + ": a step that cannot wait")
        if any("wait" in s for s in [s for s in idx["steps"] if s["parts"] != [history.HIDE]][:-1]):
            raise _Bad(rel + ": a change after the step the page waits at")   # (that step would not be kept: History._wait_at)
        steps = {s["id"]: s for s in idx["steps"]}
        steps["base"] = {"parts": idx["base"]["parts"]}
        blobs, used = {r[len(f"hist/{p}/"):] for r in have if r.startswith(f"hist/{p}/")}, set()
        for name in sorted(n for n in blobs if _SNAP.match(n)):
            sid, what = name.split(".", 1)
            r = f"hist/{p}/{name}"
            if sid not in steps:
                raise _Bad(r + ": no such step")
            used.add(name)
            if what == "text.json":
                v = read_json(self._bytes(r), SNAP, r)
                if v["layout"] is not None:
                    self._layout(v["layout"], size, r)
                if v["trans"] is not None:
                    self._looks(v["trans"], size[0], size[1], r, looks)
            elif what.startswith("mask_"):
                self._picture(r, size, _MASK_MODES)
            elif what == "draw.json":
                v = read_json(self._bytes(r), DRAW, r)
                self._drawing(v, r)
                self._layers(v, r[:-len(".json")], have)
            elif what == history.BOX_REC:
                self._record(p, steps[sid], r, have, size, raw, looks, checked, used)
            elif f"hist/{p}/{sid}.draw.json" not in have:   # (a layer: checked with its list)
                raise _Bad(r + ": a layer without its list")
        if blobs - used:
            raise _Bad(rel + ": contents no step names")
        return idx

    def _record(self, p, step, rel, have, size, raw, looks, checked, used):
        """A step's saved page (history.BOX_REC, v 2), each content it needs (History._rec_blobs) as the file it stands for.
        `whole`, every file of the page before it, stands on a step that waits (`wait`) and on no other (CONTRACT §2.7)."""
        rec = read_json(self._bytes(rel), _any, rel)
        sums = _map(20, _opt(_SHA), len(history.BOX_NAMES))
        _obj(("v", "pre", "post", "size", "t"), v=_one(2), pre=sums, post=sums, t=_T, whole=lambda v, w: None if v is True else _raise(w),
             size=_map(history.SHA_RE, _int(0, 2 ** 40), 2 * len(history.BOX_NAMES)))(rec, rel)
        if step.get("parts") != ["text"] or rec["t"] != step["t"] or any(set(rec[k]) != set(history.BOX_NAMES) for k in ("pre", "post")):
            raise _Bad(rel + ": not this step's")
        if ("whole" in rec) != ("wait" in step):
            raise _Bad(rel + ": the whole page before a step that waits, and only there")
        if self.ends and any(rec[k]["out.png"] is None and (k == "pre" or "wait" not in step) for k in ("pre", "post")):
            raise _Bad(rel + ": a page without its picture, of a step that does not wait")
        if any(s["trans.json"] and not s["layout.json"] or s["layout.json"] and not all(s[n] for n in _MASK_NAMES) for s in (rec["pre"], rec["post"])):
            raise _Bad(rel + ": a page that was read without its masks")
        for sha, name in ((rec[k][n], n) for k in ("pre", "post") for n in history.BOX_NAMES
                          if rec[k][n] and (rec["pre"][n] != rec["post"][n] or (k == "pre" and "whole" in rec))):
            blob = sha + os.path.splitext(name)[1]
            r = f"hist/{p}/{blob}"
            if have.get(r) != sha:
                raise _Bad(rel + ": a content is not there")
            used.add(blob)
            if os.path.getsize(os.path.join(self.root, *r.split("/"))) != rec["size"].get(sha):
                raise _Bad(rel + ": a content's size")
            if (sha, name) not in checked:
                self._entry(name, r, size, raw, looks)
                checked[(sha, name)] = True


# ---------------------------------------------------------------- limits
def limits(cfg):
    """{"pages", "page_bytes", "bytes" (the whole file), "mp"} from the config."""
    lim = (cfg or {}).get("limits") or {}
    page_bytes, total = download.size_limits(cfg)
    return {"pages": int(lim.get("max_pages") or 500), "page_bytes": page_bytes, "bytes": SIZE_TIMES * total,
            "mp": download.page_megapixels(cfg)}


def _room(folder, need):
    """Is there room for `need` bytes more in `folder`? (An unknown answer is yes: the write itself then says.)"""
    try:
        return shutil.disk_usage(folder).free >= need + SPARE
    except OSError:
        return True


# ---------------------------------------------------------------- saving (the own PC)
def _project_json(jobs, jid, job, pages):
    """project.json: the fields of job.json that go on, by PROJECT_KEYS, each checked as it will be at opening."""
    job = dict(job)
    opts = dict(job.get("options") or {})
    opts["src"], opts["dst"] = _pair(opts)
    job["options"] = {k: v for k, v in opts.items() if k in ("src", "dst", "rtl", "strip", "font", "direction", "size", "caps",
                      "honorifics", "sfx", "picture", "skip_plain", "finder", "art_text", "model", "ocr", "who", "style_note")}
    if isinstance(job.get("names"), dict):
        job["names"] = names_mod.layer(job["names"])
    if isinstance(job.get("looks"), dict):   # (its measures are this app's own; an error's text may name a path)
        lk = job["looks"]
        job["looks"] = None if lk.get("error") else {k: v for k, v in lk.items() if k not in ("measures", "error")}
    job["redo"] = [{"page": r["page"], "what": r["what"]} for r in job.get("redo") or []
                   if isinstance(r, dict) and r.get("page") in pages and r.get("what") in ("read", "translate", "line", "letter")]
    job["hidden"] = [p for p in job.get("hidden") or [] if p in pages]
    still = signs_later.still(jobs, jid, job)   # (job.json: {"pages": {page: {line: what it was}}, …}; the file: {page: [line]})
    job["signs"] = {p: still[p] for p in pages if p in still}
    job["added_used"] = {p: n for p in pages for n in [added_used(jobs.path(jid), p)] if n}
    out = {}
    for k, spec in PROJECT_KEYS.items():
        if k in job and job[k] not in (None, [], {}) or k in ("title", "options"):
            try:
                spec(job.get(k), k)
            except _Bad:
                if k in ("title", "options"):
                    raise
                continue   # (a damaged field of an old project: the project goes without it)
            out[k] = job[k]
    return out


def _pair(opts):
    return opts.get("src") or "ja", opts.get("dst") or opts.get("lang") or "ko"


def added_used(root, page):
    """How many added text boxes (➕) the page's finished picture holds, FREE_ADDED at most."""
    if not os.path.isfile(os.path.join(root, "out", page + ".png")):
        return 0
    try:
        with open(os.path.join(root, "layout", page + ".json"), encoding="utf-8") as f:
            units = json.load(f).get("units") or []
        return min(FREE_ADDED, sum(1 for u in units if isinstance(u, dict) and u.get("hand") is True))
    except (OSError, ValueError, AttributeError):
        return 0


def _keep_copy(src, dst, link=True):
    """`src` as it is now, at `dst`: a hard link (the app replaces its files, it never writes into one), a copy where the
    disk takes no links and for the reader's masks (written in place)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if link:
        try:
            return os.link(src, dst)
        except OSError as e:
            if e.errno == errno.ENOENT:
                raise
    shutil.copyfile(src, dst)


def _page_entries(jobs, jid, page):
    """What a page puts into the file: [(entry, path)], and {entry: bytes} for the parts written here (the history's
    list, without steps no version can read)."""
    root = jobs.path(jid)
    from .jobs import _srcname
    src = _srcname(os.path.join(root, "src"), page)
    out = [(f"pages/{page}/src{os.path.splitext(src)[1].lower()}", os.path.join(root, "src", src))]
    meta = draw._meta(root, page) if os.path.isfile(os.path.join(root, "draw", page + ".json")) else None
    for name, d, rest in PAGE_ENTRIES:
        path = os.path.join(root, d, page + rest)
        if d == "draw" and (meta is None or (name != "draw.json" and name.split(".")[1] not in meta["parts"])):
            continue
        if os.path.isfile(path):
            out.append((f"pages/{page}/{name}", path))
    made = {}
    h = jobs.hist(jid)
    idx = h.index(page)
    if idx is not None:   # (`own`, how often a step was lettered free, counts for this project only)
        idx = {**idx, "base": {k: v for k, v in idx["base"].items() if k != "own"},
               "steps": [{k: v for k, v in s.items() if k != "own"} for s in idx["steps"]]}
        made[f"hist/{page}/index.json"] = json.dumps(idx, ensure_ascii=False, indent=1).encode("utf-8")
        for s in [{"id": "base", "parts": idx["base"]["parts"]}] + idx["steps"]:
            names = []
            if "text" in s["parts"]:
                names += ["text.json", "mask_text.png", "mask_bubbles.png"]
            if "draw" in s["parts"]:
                snap = history._read_json(h.snap(page, s["id"], "draw.json"))
                if isinstance(snap, dict):
                    names += ["draw.json"] + [f"draw.{k}.png" for k in draw.PARTS if k in (snap.get("parts") or [])]
            for n in names:
                if os.path.isfile(h.snap(page, s["id"], n)):
                    out.append((f"hist/{page}/{s['id']}.{n}", h.snap(page, s["id"], n)))
            rec = h._box_rec(page, s) if s["id"] != "base" else None
            if rec is None or rec["v"] != 2:   # (v 1: an added box's record from the days before saved pages)
                continue
            files = {x: h._blob(page, x, n) for x, n in h._rec_blobs(rec).items()}
            if all(os.path.isfile(f) and os.path.getsize(f) == rec["size"][x] for x, f in files.items()):
                out.append((f"hist/{page}/{s['id']}.{history.BOX_REC}", h.snap(page, s["id"], history.BOX_REC)))
                out += [(f"hist/{page}/{x}{os.path.splitext(f)[1]}", f) for x, f in files.items()]
    return list(dict.fromkeys(out)), made


def write(jobs, jid, f, wait=None, gone=None):
    """The project as one .willtoon file into `f` (a file open for writing and seeking). Its files are taken as they are
    at one moment (a folder of links beside the projects), so an edit meanwhile changes nothing of it. Every JSON file is
    checked as opening will check it: a project that could not be opened again is refused here, not after its first copy
    is gone. Refused while the project is being translated. -> how many pages."""
    from .jobs import Busy, STATES_ACTIVE
    if jobs.read(jid).get("state") in STATES_ACTIVE:
        raise refuse("running")
    root = jobs.path(jid)
    with tempfile.TemporaryDirectory(prefix="saving-", suffix=".tmp", dir=jobs.user_dir) as work:
        try:
            files, made, held = [], {}, {}
            try:
                with jobs._page_job(jid, []):
                    job = jobs.read(jid)
                    if job.get("state") in STATES_ACTIVE:
                        raise refuse("running")
                    pages = jobs.pages(jid)
                    if any(not PAGE_RE.match(p) or _DEVICE.match(p) for p in pages) or not pages:
                        raise _Bad("a page's name")
                    for p in pages:
                        with jobs.hist(jid).lock(p):
                            if jobs.hist(jid).waits(p):   # (what the page became since: its step's own, as before any change of it)
                                jobs.hist(jid).wait_take(p)
                            es, mk = _page_entries(jobs, jid, p)
                            for k, (entry, path) in enumerate(es):
                                kept = os.path.join(work, p, f"{k}")
                                _keep_copy(path, kept, link=not path.startswith(os.path.join(root, "masks") + os.sep))
                                held[entry] = kept
                            made.update(mk)
                    project = _project_json(jobs, jid, job, pages)
                    marks = marks_mod.load(root)
            except Busy:
                raise refuse("running") from None
            _go(gone)
            made[PROJECT] = _dump(project)
            if marks["pages"]:
                made[MARKS] = _dump(marks)
            order = [PROJECT] + ([MARKS] if MARKS in made else [])
            order += sorted(set(held) | {e for e in made if "/" in e}, key=lambda e: _order(e, pages))
            for p in pages:   # (as opening asks for them: Checker.page)
                if f"pages/{p}/layout.json" in held and not all(f"pages/{p}/{n}" in held for n in _MASK_NAMES):
                    raise _Bad(f"pages/{p}/layout.json: a page that was read without its masks")
            total = sum(len(made[e]) if e in made else os.path.getsize(held[e]) for e in order)
            if not _room(jobs.user_dir, total):
                raise refuse("no_room")
            lim = limits(jobs.cfg)
            if total > lim["bytes"]:
                raise refuse("too_big", mb=lim["bytes"] / MB)
            for e in order:
                files.append([e, *_check_saved(e, made.get(e), held.get(e))])
                _go(gone)
            opts = project["options"]
            man = {"willtoon": "project", "format": FORMAT, "app": __version__, "src": opts["src"], "dst": opts["dst"],
                   "strip": bool((job.get("reader") or {}).get("strip")), "pages": pages, "files": files}
            check_list(read_json(_dump(man), MANIFEST_SPEC, MANIFEST), lim)   # (the list as opening will check it)
            with zipfile.ZipFile(f, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
                _put(z, MANIFEST, _dump(man))
                for e in order:
                    _put(z, e, made.get(e), held.get(e), gone)
            return len(pages)
        except _Bad as e:
            jobs.log(f"[transapp] project {jid} was not saved: {e}")
            bits = str(e).split("/")
            raise refuse("unreadable", page=bits[1] if len(bits) > 2 else "?") from None
        except OSError as e:
            say = os_refusal(e)
            if say is None:
                raise
            raise say from None


def _go(gone):
    if gone is not None and gone():
        raise pageimport.Stopped()


_ENTRY_ORDER = {n: k for k, n in enumerate(["index.json"] + [n for n, _, _ in PAGE_ENTRIES])}


def _order(entry, pages):
    """The fixed order: every page's own files (the source first), then every page's history (its list first)."""
    top, p, name = entry.split("/")
    return (top != "pages", pages.index(p), not name.startswith("src."), _ENTRY_ORDER.get(name, 99), name)


def _check_saved(entry, data, path):
    """(bytes, sha256) of an entry about to be written; its JSON checked by the schema opening uses (raises _Bad)."""
    if data is None:
        if not entry.endswith(".json"):
            h, n = hashlib.sha256(), 0
            with open(path, "rb") as f:
                for b in iter(lambda: f.read(MB), b""):
                    h.update(b)
                    n += len(b)
            return n, h.hexdigest()
        with open(path, "rb") as f:
            data = f.read()
    name = entry.split("/")[-1]
    spec = PROJECT_SPEC if entry == PROJECT else INDEX if name == "index.json" else SNAP if name.endswith(".text.json") \
        else DRAW if name.endswith("draw.json") else _ENTRY_SPECS.get(name, _any)
    v = read_json(data, spec, entry)
    lay = v if spec is LAYOUT else v["layout"] if spec is SNAP else None
    if lay is not None:
        Checker._layout(lay, (lay["w"], lay["h"]), entry)
    return len(data), hashlib.sha256(data).hexdigest()


def _put(z, entry, data, path=None, gone=None):
    zi = zipfile.ZipInfo(entry, date_time=(1980, 1, 1, 0, 0, 0))
    zi.create_system, zi.external_attr = 3, 0o600 << 16
    if data is not None:
        return z.writestr(zi, data)
    zi.file_size = os.path.getsize(path)
    with open(path, "rb") as src, z.open(zi, "w") as out:
        for b in iter(lambda: src.read(MB), b""):
            out.write(b)
            _go(gone)


# ---------------------------------------------------------------- opening
def is_project(fp):
    """Does the file begin as a project file (a ZIP whose first entry is manifest.json)? Its name does not count."""
    fp.seek(0)
    head = fp.read(30 + len(MANIFEST))
    fp.seek(0)
    return head[:4] == b"PK\3\4" and head[30:] == MANIFEST.encode()


def _version(s):
    try:
        return tuple(int(x) for x in s.split(".")[:3])
    except (ValueError, AttributeError):
        return ()


def read_manifest(data):
    """manifest.json's bytes -> the manifest, checked. Refused: not a project file's, a newer format, or the same one from a
    newer version with something in it this one does not know."""
    if len(data) > MANIFEST_MAX:
        raise _Bad(MANIFEST + ": too long")
    try:
        head = json.loads(light(data, MANIFEST).decode("utf-8"))
        if not isinstance(head, dict) or head.get("willtoon") != "project":
            raise refuse("not_project")
        if not isinstance(head.get("format"), int) or isinstance(head.get("format"), bool) or head["format"] < 1:
            raise refuse("not_project")
    except (ValueError, RecursionError) as e:
        if isinstance(e, Refused):
            raise
        raise refuse("damaged") from None
    if head["format"] > FORMAT:
        raise refuse("newer")
    try:
        man = read_json(data, MANIFEST_SPEC, MANIFEST)
    except _Bad:
        if _version(head.get("app")) > _version(__version__):
            raise refuse("newer") from None
        raise
    if len({p.lower() for p in man["pages"]}) != len(man["pages"]):
        raise _Bad("a page twice")
    if not langs.valid_pair(man["src"], man["dst"]):
        raise _Bad("the languages")
    return man


def check_list(man, lim):
    """The manifest's list of entries against the limits and the names -> {page: [(entry, place, bytes, sha256)]}, and
    the entries beside the pages {name: (bytes, sha256)}. Nothing is unpacked yet."""
    if len(man["pages"]) > lim["pages"]:
        raise Refused("too_many_pages", download.too_many(len(man["pages"]), lim["pages"]))
    pages, per, top, seen, total = set(man["pages"]), {p: [] for p in man["pages"]}, {}, set(), 0
    for entry, size, sha in man["files"]:
        if entry.lower() in seen:
            raise _Bad("an entry twice")
        seen.add(entry.lower())
        total += size
        if entry in (PROJECT, MARKS):
            top[entry] = (size, sha)
            continue
        p, place = place_of(entry, pages)
        if entry.endswith(".json") and size > JSON_MAX or place.startswith("src/") and size > lim["page_bytes"]:
            raise _Bad("an entry's size")
        per[p].append((entry, place, size, sha))
        if len(per[p]) > PAGE_ENTRY_MAX:
            raise _Bad("too many entries for a page")
    if total > lim["bytes"]:
        raise refuse("too_big", mb=lim["bytes"] / MB)
    if PROJECT not in top or any(size > JSON_MAX for size, _ in top.values()):
        raise _Bad(PROJECT)
    return per, top


def _directory(fp, size):
    """The file's own list of entries, held to what write() makes: at most ENTRIES of them (counted before the reader
    builds an object for each), every one stored as it is (not packed, not encrypted, no folder, no link), none twice, and
    together no longer than the file. -> the open ZipFile and {name: its ZipInfo}."""
    if download._zip_entries_over(fp, ENTRIES):
        raise _Bad("too many entries")
    fp.seek(0)
    try:
        z = zipfile.ZipFile(fp)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, RuntimeError):
        raise _Bad("not a whole zip") from None
    infos, total = {}, 0
    for i in z.infolist():
        mode = i.external_attr >> 16
        if i.compress_type != zipfile.ZIP_STORED or i.flag_bits & 0x41 or i.compress_size != i.file_size or i.is_dir() \
                or (mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG)) or i.filename in infos:
            raise _Bad("an entry is not as this app writes it")
        infos[i.filename] = i
        total += i.file_size
    if total > size:
        raise _Bad("entries longer than the file")
    return z, infos


def _unpack(z, info, size, sha, path):
    """One entry to `path`, its length and sha256 as the manifest says."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h, n = hashlib.sha256(), 0
    with z.open(info) as src, open(path, "xb") as out:
        for b in iter(lambda: src.read(MB), b""):
            n += len(b)
            if n > size:
                raise _Bad("an entry's length")
            h.update(b)
            out.write(b)
    if n != size or h.hexdigest() != sha:
        raise _Bad("an entry's content")


def project_fields(jobs, raw, pages):
    """project.json (checked) -> (job.json's fields for the new project, notes). What this side does not have is left
    to its usual choice, each said by a note: "font" (the project's font), "model" (the reader or translator)."""
    notes, given = [], dict(raw["options"])
    if isinstance(raw.get("signs"), dict) and not set(raw["signs"]) <= set(pages):
        raise _Bad("signs: a page the project does not have")
    if not langs.valid_pair(given["src"], given["dst"]):
        raise _Bad("the languages")
    t = langs.TARGETS[given["dst"]]
    if given.get("font") and given["font"] not in t.fonts:
        given.pop("font")
        notes.append("font")
    for k, good in (("ocr", ("",) + tuple(langs.SOURCES[given["src"]].ocr)), ("model", _model_keys())):
        if given.get(k) and given[k] not in good:
            given[k] = ""
            notes.append("model")
    if given.get("direction") not in t.directions:
        given.pop("direction", None)
    if given.get("size") is not None and not 0.6 <= given["size"] <= 1.6:
        given.pop("size")
    if not t.honorifics or given.get("honorifics") not in langs.HONORIFIC_VALUES:
        given["honorifics"] = "drop"
    given.setdefault("who", "app")
    try:
        opts = jobs.resolve_options(given)
    except ValueError:
        given["ocr"] = ""   # (a reader this server cannot run: its usual one)
        notes.append("model")
        try:
            opts = jobs.resolve_options(given)
        except ValueError as e:
            raise _Bad(f"options: {e}") from None
    reader = raw.get("reader") or {}
    out = {"title": namecap.cut(raw["title"]) or f"{opts['src'].upper()}→{opts['dst'].upper()} {time.strftime('%m-%d %H:%M')}",
           "options": opts, "reader": {"rtl": reader.get("rtl", opts["rtl"]), "strip": reader.get("strip", bool(opts.get("strip")))},
           "glossary": raw.get("glossary") or {},
           "redo": [r for r in raw.get("redo") or [] if r["page"] in pages]}
    if raw.get("names"):
        out["names"] = names_mod.layer(raw["names"])
    hidden = set(raw.get("hidden") or [])
    if hidden & set(pages):
        if hidden >= set(pages):
            raise _Bad("every page is hidden")
        out["hidden"] = [p for p in pages if p in hidden]
    if raw.get("who_pages"):
        out["who_pages"] = {p: k for p, k in raw["who_pages"].items() if p in pages}
    if raw.get("strip_cut"):
        out["strip_cut"] = raw["strip_cut"]
    if raw.get("finder_todo"):
        out["finder_todo"] = [p for p in raw["finder_todo"] if p in pages]
    if raw.get("looks"):
        out["looks"] = raw["looks"]
    if raw.get("caption_look"):   # (without it a caption lettered again could get other letters than its neighbours)
        out["caption_look"] = {k: v for k, v in raw["caption_look"].items() if k in CAPTION_LOOK}
    if raw.get("lang_answer") == opts["src"]:   # (answered: the project is not asked for its page language again)
        out["lang_answer"] = opts["src"]
    return out, list(dict.fromkeys(notes))


def _model_keys():
    from . import store
    return store.MODEL_KEYS


def open_project(jobs, fp, stop=None):
    """A project file (open for reading and seeking) -> (the new project's id, notes): a new project beside the others,
    whole or not at all. Refused says why. `stop`: asked between two entries; True = nothing is left of it."""
    try:
        return _open_project(jobs, fp, stop)
    except _Bad as e:
        jobs.log(f"[transapp] a project file was not opened: {e}")
        raise refuse("damaged") from None
    except OSError as e:
        say = os_refusal(e)
        if say is None:
            raise
        raise say from None


def _open_project(jobs, fp, stop):
    if not is_project(fp):
        raise refuse("not_project")
    size = fp.seek(0, os.SEEK_END)
    lim = limits(jobs.cfg)
    if size > lim["bytes"] + 2 * MANIFEST_MAX:   # (the list, and what the ZIP writes about each entry)
        raise refuse("too_big", mb=lim["bytes"] / MB)
    z, infos = _directory(fp, size)
    newer = False
    work = None
    try:
        with z:
            if MANIFEST not in infos or infos[MANIFEST].file_size > MANIFEST_MAX:
                raise _Bad(MANIFEST)
            man = read_manifest(z.read(infos[MANIFEST]))
            newer = _version(man["app"]) > _version(__version__)
            per, top = check_list(man, lim)
            listed = {e: n for e, n, _ in man["files"]}
            if set(infos) - {MANIFEST} != set(listed) or any(infos[e].file_size != n for e, n in listed.items()):
                raise _Bad("the list and the entries differ")
            if not _room(jobs.user_dir, size):
                raise refuse("no_room")
            os.makedirs(jobs.dir, exist_ok=True)
            work = tempfile.mkdtemp(prefix=WORK, suffix=".tmp", dir=jobs.user_dir)
            root = os.path.join(work, "project")
            for e, name in ((PROJECT, "p.json"), (MARKS, "m.json")):
                if e in top:
                    _unpack(z, infos[e], *top[e], os.path.join(work, name))
            raw = read_json(_read(os.path.join(work, "p.json")), PROJECT_SPEC, PROJECT)
            if (raw["options"]["src"], raw["options"]["dst"]) != (man["src"], man["dst"]):
                raise _Bad("the languages")
            fields, notes = project_fields(jobs, raw, man["pages"])
            check, state = Checker(root, man["dst"], lim["mp"], ends=True, tick=lambda: _go(stop)), {}
            for p in man["pages"]:
                for e, place, n, sha in per[p]:
                    _go(stop)
                    _unpack(z, infos[e], n, sha, os.path.join(root, *place.split("/")))
                state[p] = check.page(p, {place: sha for _, place, _, sha in per[p]})
            _settle(jobs, root, man["pages"], lim["mp"], stop)
            src = {os.path.splitext(n)[0]: os.path.join(root, "src", n) for n in os.listdir(os.path.join(root, "src"))}
            load_sources([src[p] for p in man["pages"] if state[p]["layout"] is not None], root, lim["mp"],
                         {**jobs.decode, **({"stop": stop} if stop else {})}, jobs.log)
            if MARKS in top:
                marks = marks_mod.clean(read_json(_read(os.path.join(work, "m.json")), _any, MARKS))
                marks["pages"] = {p: v for p, v in marks["pages"].items() if p in state}
                for v in marks["pages"].values():
                    for m in v["lines"].values():
                        _mark_looks(check, m, state)
                if marks["pages"]:
                    history._write_json(os.path.join(root, marks_mod.FILE), marks, indent=1)
        _go(stop)
        jid = _place(jobs, root, fields, raw["signs"] if isinstance(raw.get("signs"), dict) else None)
        return jid, notes
    except (_Bad, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError) as e:
        if newer:   # (a newer version may write what this one does not know, in the same format)
            raise refuse("newer") from None
        if isinstance(e, _Bad):
            raise
        raise _Bad(f"{type(e).__name__}") from None
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _mark_looks(check, mark, state):
    """A mark's lettering before / after its change (what "Undo this change" puts back): one that is not a stored look
    goes, and the mark with it keeps its words."""
    for k in ("was", "got"):
        look = (mark.get(k) or {}).get("look")
        if look is None or marks_mod.look_kept(look) is False:
            continue
        try:
            _general(look, "mark")
            _LOOK(look, "mark")
            check._look(look, 10 ** 6, 10 ** 6, "mark")
        except _Bad:
            mark.pop(k)


def _settle(jobs, root, pages, mp, stop):
    """Source pages an early version took in as they were (CMYK, an EXIF turn, …): made as today's upload makes them, by
    the decode child. Nothing to do for a project of this version."""
    src = os.path.join(root, "src")
    paths = [os.path.join(src, f) for f in sorted(os.listdir(src))]
    try:
        download.settle(paths, None, mp, {**jobs.decode, **({"stop": stop} if stop else {})}, jobs.log)
    except ValueError as e:
        if isinstance(e, pageimport.Refused):
            raise _Bad(f"a source page: {e}") from None
        raise


def load_sources(paths, work_parent, mp, decode, log):
    """The source pictures of pages that were read before they were saved: each must decode to its last row, or the first
    lettering of the page would fail (an upload is looked at by its header, and read by the run that follows). The decode
    child does it, pageimport.MEASURE_PAGES a run."""
    for i in range(0, len(paths), pageimport.MEASURE_PAGES):
        got = pageimport.measure_pages(paths[i:i + pageimport.MEASURE_PAGES], work_parent, mp, memory_mb=decode.get("memory_mb") or pageimport.MEMORY_MB,
                                       seconds=decode.get("seconds") or pageimport.SECONDS, log=log, stop=decode.get("stop") or (lambda: False),
                                       wait=decode.get("wait"), load=True)
        for path, m in zip(paths[i:], got):
            if "error" in m:
                raise _Bad(f"the source of page {os.path.splitext(os.path.basename(path))[0]}: {m['error'].split(':')[0]}")


def _place(jobs, root, fields, signs=None):
    """The checked folder becomes a project: its id reserved with one mkdir, job.json written, the folder renamed over
    the reservation at once. `signs` {page: [line]}: the second round goes on with them (signs_later.py). -> the id."""
    from .jobs import _slug
    now = time.time()
    jid = None
    base = time.strftime("%Y%m%d-%H%M%S") + "_" + _slug(fields["title"], 30)
    for k in range(1, 1001):
        jid = base if k == 1 else f"{base}-{k}"
        try:
            os.mkdir(jobs.path(jid))
            break
        except FileExistsError:
            continue
    else:
        raise refuse("no_rights")
    final = jobs.path(jid)
    try:
        job = {"id": jid, "title": fields["title"], "urls": [], "uploads": [], "state": "stopped", "progress": None, "note": "stopped",
               "error": "", "created": now, "updated": now, "run_started": 0.0, "finished": 0.0, "timings": {},
               **{k: v for k, v in fields.items() if k != "title"}}
        history._write_json(os.path.join(root, "job.json"), job, indent=1)
        try:
            os.rename(root, final)
        except OSError:   # Windows renames over no folder, not even an empty one
            os.rmdir(final)
            os.rename(root, final)
    except BaseException:
        try:
            os.rmdir(final)   # (the reservation only: a folder with files in it stays)
        except OSError:
            pass
        raise
    try:
        if signs and jobs.signs:
            jobs.signs.note(jid, list(signs), only=signs)
        settle_state(jobs, jid)
    except BaseException:   # (refused with a sentence: then the project is not there either)
        shutil.rmtree(final, ignore_errors=True)
        raise
    if jobs.signs:
        jobs.signs.scan(jid)   # (a project with something left to do: after its run, as ever)
    return jid


def settle_state(jobs, jid):
    """The opened project's state: "done" or "awaiting" (pages that wait for the person or their agent) when nothing is
    left for this app to do, else "stopped" (▶ Continue goes on where it was)."""
    job = jobs.read(jid)
    owed = bool(job.get("redo")) or bool(job.get("finder_todo"))
    for p in jobs.visible_pages(jid, job):
        if owed or jobs._pending(jid, p, job):
            owed = True
            break
        if not os.path.isfile(jobs.path(jid, "out", p + ".png")):
            waits = who_mod.waits_for_words(job) and who_mod.kind_of(job, p) in ("agent", "me", who_mod.CHOOSE)
            if not (waits and os.path.isfile(jobs.path(jid, "trans", p + ".json"))):
                owed = True
                break
    if owed:
        jobs._set(jid, state="stopped", note="stopped")
    else:
        end = who_mod.end_state(jobs, jid)
        jobs._set(jid, **end, note="", finished=time.time())


def sweep(user_dir):
    """Work folders a stopped app left (saving, opening): gone at the next start."""
    try:
        names = os.listdir(user_dir)
    except OSError:
        return
    for n in names:
        if n.startswith((WORK, "saving-")) and n.endswith(".tmp") and not os.path.islink(os.path.join(user_dir, n)):
            shutil.rmtree(os.path.join(user_dir, n), ignore_errors=True)
