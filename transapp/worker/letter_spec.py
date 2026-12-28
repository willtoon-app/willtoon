# SPDX-License-Identifier: AGPL-3.0-only
"""letter_spec: draw one line of lettering from a spec or from an SVG, as a transparent layer for a project's page.

Ported from the lettering test harness (its render_spec.py, faces.py, look.py and common.frame/composite, plus svgsafe.py,
svgpath.py and spec.py as svg_safe / svg_path / spec_gate) so that the user's own AI agent can letter a line itself: it
says WHAT to write and HOW (face, size, colour, angle, place, line breaks, vertical), and this module draws it. Nothing here calls a model or the network; it is PIL, numpy and the app's own fonts.

TWO WAYS IN, both ending in the same RGBA layer the app's letterer produces:

    a JSON spec   the gate is spec_gate.coerce(raw, piece) -> a drawable spec; then
                  render_spec(spec, frame, lang=None) -> (RGBA layer, log)
    an SVG        the gate is svg_safe.sanitise(), and BOTH ways to draw run it: render_svg_safe(answer, size) draws
                  what is left after unsafe parts are removed (and reports them); render_svg(svg, size) refuses a
                  drawing that had anything unsafe. The rasteriser only ever gets the sanitiser's own bytes.

    render_page(frame, spec, base=, lang=) -> the whole frame, the layer drawn on the erased page (the composite)
    describe(img, clean, box)     -> one lettering as numbers, for the review step (ink, bbox, colour, size, stroke)
    stacked_size / level_angle / original  -> the measures of a stacked lettering, a slanted line and the source page

`lang` is the PROJECT's target language ("ja", "ko", "zh-hans" / "zh-hant", "ru", "en", ...). It chooses which column
of FACES letters the line, so Japanese text is always drawn in a Japanese face (shared Han characters then keep their
Japanese forms) and a Chinese project never borrows the Japanese set. Left out, the text's own script decides (a line
with kana is Japanese; Han only is Chinese). `shipped_only=True` answers for a machine that sees only the app's bundled
`fonts/` (the hosted worker): a face whose key is a machine font is drawn in its named shipped neighbour, and the log
names the key really drawn. The letter
height a spec asks for is the ink height of a full letter of the line's own script (a Hangul syllable, a full-height Han
letter such as 国, or a capital H / Н / Η), measured from the font; the log reports the height actually drawn.

The `frame` is the crop of the page around the line, in the shape `frame_for(box, page_w, page_h)` returns:
{"crop": [x1, y1, x2, y2], "scale": s, "crop_size": [w, h]}. Spec geometry is in PICTURE pixels (the frame's own
pixels); the layer comes back at page size, exactly the size `frame["crop_size"]`, ready to paste.

Why the draws are faithful, not coarsely resized: the text is set flat at the letter height asked for (no stretch to fill
a box), drawn at 3x and reduced, so edges are smooth; a quad warps it in perspective; the letter height is the height of a
capital H (or a full-height CJK letter), measured from the font, not guessed from the em size.

The SVG arm's child process (librsvg through PyGObject, which the app's venv does not ship and the system python does):
the caller may give it a scratch folder (configure() / work_dir_arg=), else a private one is made per process; either
way the folder must be this user's, mode 700, under folders no other account can swap (checked on every use), and the
child's script, HOME, TMPDIR, font cache and fontconfig file all live inside it. Its fontconfig names the app's BUNDLED
fonts and does NOT include the system's font config, so a page cannot change look with the fonts of the machine. The
child sets its own limits before it reads the drawing (address space, CPU seconds, file size, no core file) and gets
few threads; a draw has a time limit, and a failing child's own words never reach the error (a caller may log it).
`svg_available()` says whether the arm can run here and why not.
"""
import io
import math
import os
import re
import subprocess
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import fonts

SS = 3                      # drawn at SS x the page size, then reduced (smooth edges)
CANVAS_MAX_PX = 40_000_000  # the supersampled canvas is never larger than this many pixels (40 MP): a 4000 x 4000
                            # frame or a webtoon strip would otherwise eat hundreds of MB for one line
LINE_GAP = 0.45             # of the letter height, between lines
COL_GAP = 0.25              # of the letter height, between vertical columns
BEND_SHARE = 0.35           # bend 1.0 lifts the middle by this share of the text area's height
FLAT_MAX_SIDE = 6000        # the flat text picture is never larger than this a side ...
FLAT_MAX_AREA = 16e6        # ... or this many pixels (an absurd spec must not eat the RAM)
FINDER_PAD_MAX = 240        # frame_for(): at most this many page px of room round the line
FINDER_PAD_MIN = 48         # ... at least this many
LONG_SIDE = 1400            # frame_for(): the frame is scaled up to this long side when the crop is small

# The faces a spec may name, and what stands behind each. These are the harness's face NAMES, so a spec written for the
# test pages draws with the same kind of face here; behind each name stand the app's OWN shipped font keys (fonts/FONTS
# keys whose file is in `fonts/`), so lettering works on a machine with no system fonts at all.
#
# A face is chosen per TARGET LANGUAGE, not per script: Japanese text must never be drawn in a Chinese face (shared Han
# characters then show the wrong regional forms), and a Chinese target must not go through the Japanese set. So each face
# has a column for every target family the app letters:
#
#     lat  Latin / Greek        en_ keys
#     cyr  Cyrillic             ru_ / uk_ keys
#     ja   Japanese             ja_ keys
#     ko   Korean               Korean keys
#     zhs  Chinese, Simplified  zhs_ / zh_ keys
#     zht  Chinese, Traditional zht_ / zh_ keys
#
# A column of None means "this face has no style of its own for that language": the language's own default face is used
# instead (DEFAULT_FACE below), which is honest — a brush stroke does not exist for every script. A line the chosen face
# cannot fully draw is handed to fonts.covering() (the app's own rule: never drop a character).
FACES = {
    #              lat                  cyr                  ja                    ko                zhs                zht
    "comic":       ("en_comic",          "ru_comic",          "ja_antique",         "gothic_shipped", "zh_comic",        "zht_round",
                    "comic-book lettering, casual notes"),
    "sans_bold":   ("en_sans",           "ru_comic",          "ja_gothic",          "gothic",         "zhs_gothic",      "zht_gothic",
                    "a plain heavy sans: signs, labels, printed notices"),
    "serif":       ("en_serif",          "ru_comic",          "ja_mincho",          "myeongjo",       "zhs_song",        "zht_song",
                    "a book serif: documents, books, formal notices"),
    "handwritten": ("en_comic_light",    "ru_comic_light",    "ja_gothic",          "soft_shipped",   "zh_comic",        "zh_comic",
                    "a loose hand: a written note, a scribble"),
    "brush":       ("ru_shout",          "ru_shout",          "ja_sfx",             "soft_shipped",   "zhs_brush",       None,
                    "brush strokes: painted signs, banners"),
    "pixel":       ("en_condensed",      "ru_comic",          "ja_ipa_gothic",      "gothic",         "zhs_gothic",      "zht_gothic",
                    "a fixed-width screen face: phones, monitors, displays"),
    "stencil":     ("en_shout",          "ru_shout",          "ja_shout",           "gothic_shipped", "zhs_heavy",       "zht_heavy",
                    "a geometric display face: crates, walls, uniforms"),
    "rounded":     ("en_round",          "ru_comic",          "ja_antique",         "gothic_shipped", "zhs_round",       "zht_round",
                    "soft rounded lettering: packaging, shop signs"),
    "shout":       ("en_shout",          "ru_shout",          "ja_shout",           "heavy",          "zhs_heavy",       "zht_heavy",
                    "loud comic display capitals: sound effects, posters"),
}
NAMES = tuple(FACES)
COLS = ("lat", "cyr", "ja", "ko", "zhs", "zht")

# the face a language uses when the asked face has no column for it (or the caller names none)
DEFAULT_FACE = {"ja": "comic", "ko": "comic", "zhs": "comic", "zht": "comic", "cyr": "sans_bold"}
# a target language -> its column and the app language its fonts come from (fonts.font_file's `lang`)
LANG_COL = {"ja": ("ja", "ja"), "ko": ("ko", "ko"), "zhs": ("zhs", "zh-hans"), "zht": ("zht", "zh-hant"),
            "zh-hans": ("zhs", "zh-hans"), "zh-hant": ("zht", "zh-hant"), "cyr": ("cyr", "ru"), "ru": ("cyr", "ru"),
            "uk": ("cyr", "uk"),
            "en": ("lat", "en"), "es": ("lat", "en"), "pt": ("lat", "en"), "de": ("lat", "en"), "fr": ("lat", "en"),
            "id": ("lat", "en"), "it": ("lat", "en"), "pl": ("lat", "en"), "vi": ("lat", "vi")}

# The hosted worker sees ONLY the app's bundled `fonts/` (its image copies that folder and installs no system fonts), so
# a face column whose key is a machine font would silently letter in a different file there — and the same spec would
# draw differently locally and hosted. For each such cell this names the SHIPPED face that keeps the style: a neighbour
# of the same family, not "whatever falls back". shipped_only=True (the hosted worker passes True) uses these rows, and
# face_table(shipped_only=True) lists only the faces that really differ there. A None means the face keeps its own key
# (that column is already a bundled font); "-" in a cell means the face has no style for that language at all.
SHIPPED_NEIGHBOUR = {
    #              lat            cyr            ja            ko            zhs            zht
    "sans_bold":   ("en_comic",    None,          "ja_antique", "gothic_shipped", "zh_comic",    "zht_round"),
    "serif":       ("en_comic_light", None,       "ja_antique", "gothic_shipped", "zh_comic",    "zht_round"),
    "pixel":       ("en_comic",    None,          "ja_sfx",     "gothic_shipped", "zh_comic",    "zht_round"),
    "handwritten": (None,          None,          "ja_antique", None,             None,          None),
    "rounded":     ("en_comic",    None,          None,         None,             None,          None),
    "stencil":     (None,          None,          None,         None,             "zhs_round",   "zht_round"),
    "shout":       (None,          None,          None,         "gothic_shipped", "zhs_round",   "zht_round"),
}

# script tests, for choosing a face's column when the caller names no target language (the old behaviour)
_HANGUL = re.compile(r"[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
_KANA = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u31f0-\u31ff\uff66-\uff9f]")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CYRILLIC = re.compile(r"[\u0400-\u04ff\u0500-\u052f]")
_GREEK = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")
# the ONE letter a size is measured on, per script: a full syllable / a full-height CJK letter / a capital
PROBE = {"latin": "H", "cyrillic": "\u041d", "greek": "\u0397", "ko": "\uad6d", "cjk": "\u56fd"}


class SpecError(ValueError):
    """The spec cannot be drawn as asked (an unknown face, no text, a bad size). The message names the field."""


class SvgUnavailable(RuntimeError):
    """The SVG arm cannot run here (no librsvg binding); the message says what is missing."""


# ---------------------------------------------------------------- the frame (what the harness called common.frame)
def frame_for(box, page_w, page_h):
    """The crop of the page round a line: the line's box plus room, so a longer translation is not cut off.

    `box` = [x1, y1, x2, y2] in page pixels. -> {"crop": [x1, y1, x2, y2], "scale": s, "crop_size": [w, h],
    "size": [w*s, h*s], "box": [x1, y1, x2, y2] in crop pixels}. Shaped like the harness's frame so a spec written for
    the test pages draws the same here."""
    x1, y1, x2, y2 = [float(v) for v in box]
    pw, ph = int(page_w), int(page_h)
    bw, bh = x2 - x1, y2 - y1
    long_, short = max(bw, bh), min(bw, bh)
    along = min(FINDER_PAD_MAX, max(FINDER_PAD_MIN, 0.6 * long_))       # along the lettering: a longer translation
    across = min(FINDER_PAD_MAX, max(FINDER_PAD_MIN, 1.5 * short, 0.25 * long_))   # across it: more lines, bigger letters
    if long_ < 1.5 * short:
        along = across = max(along, across)
    padx, pady = (along, across) if bw >= bh else (across, along)
    padx, pady = int(round(padx)), int(round(pady))
    cx1, cy1 = max(0, int(x1) - padx), max(0, int(y1) - pady)
    cx2, cy2 = min(pw, int(round(x2)) + padx), min(ph, int(round(y2)) + pady)
    w, h = cx2 - cx1, cy2 - cy1
    s = max(1, min(4, int(round(LONG_SIDE / float(max(w, h))))))
    return {"crop": [cx1, cy1, cx2, cy2], "scale": s, "size": [w * s, h * s], "crop_size": [w, h],
            "box": [round((x1 - cx1) * s, 1), round((y1 - cy1) * s, 1), round((x2 - cx1) * s, 1),
                    round((y2 - cy1) * s, 1)]}


def _ss_for(w, h):
    """The supersampling this frame can afford: SS, lowered (1, 2 or 3) so the canvas stays within CANVAS_MAX_PX."""
    w, h = max(1, int(w)), max(1, int(h))
    for k in range(SS, 0, -1):
        if w * k * h * k <= CANVAS_MAX_PX:
            return k
    return 1


def _frame_of(frame):
    """Accept either frame_for()'s dict or (w, h); -> (crop_size (w, h), scale)."""
    if isinstance(frame, dict):
        return tuple(frame["crop_size"]), float(frame.get("scale") or 1)
    w, h = frame
    return (int(w), int(h)), 1.0


# ---------------------------------------------------------------- the faces (what the harness called faces.py)
def canon_face(name):
    """A face name as a model may write it ('Sans-Bold', 'sans bold') -> the key, or None."""
    k = re.sub(r"[\s\-]+", "_", (name or "").strip().strip("'\"").lower())
    return k if k in FACES else None


def script_of(text):
    """'ko' / 'kana' / 'cjk' / 'cyrillic' / 'greek' / 'latin': which kind of letters this text is made of.

    'kana' is Japanese text that carries kana: kana exist only in Japanese, so such a line is lettered in a Japanese face
    even when the caller names no target language. 'cjk' is Han only, which may be Japanese, Chinese Simplified or
    Traditional; a caller that knows the project's language should pass `lang`.

    Used only when the caller names no target language."""
    t = text or ""
    if _HANGUL.search(t):
        return "ko"
    if _KANA.search(t):
        return "kana"
    if _CJK.search(t):
        return "cjk"
    if _CYRILLIC.search(t):
        return "cyrillic"
    if _GREEK.search(t):
        return "greek"
    return "latin"


def lang_col(lang):
    """A target language ('ja', 'zh-hans', 'ru', 'en', ...) -> (its face column, the app language its fonts come from).

    -> (None, None) when the language is not one the app letters, so the caller falls back to the text's script."""
    key = str(lang or "").strip().lower().replace("_", "-")
    return LANG_COL.get(key, (None, None))


def _col_for(face, lang, text):
    """-> (column, app language) for this face, target language and text.

    A named language wins over the text's script: Japanese text must not be drawn in a Chinese face, and the reverse.
    A face with no column for the language falls back to DEFAULT_FACE for it (a brush has no every-script style)."""
    col, fontlang = lang_col(lang)
    if col:
        return col, fontlang
    scr = script_of(text)
    if scr == "kana":
        return "ja", "ja"          # kana exist only in Japanese: never draw them in a Chinese face
    if scr == "cjk":
        # Han only and no target language named: the Chinese column (a caller that knows the project should pass `lang`)
        return "zhs", "zh-hans"
    if scr == "ko":
        return "ko", "ko"
    if scr == "cyrillic":
        return "cyr", "ru"
    return "lat", "en"


def face_key(face, text, lang=None, shipped_only=False, fallback=None):
    """The app font key behind `face` for this text and target language, or None when the app has no file for it.

    `shipped_only=True` answers for a machine that sees ONLY the app's bundled `fonts/` (the hosted worker): where the
    face's own key is a machine font, the named shipped neighbour of the same style is returned instead (a face with no
    shipped neighbour for that language falls back to the language's default, as before). The key returned is the key
    REALLY drawn, so a log or a consent screen never names a font the machine does not have."""
    col, _fontlang = _col_for(face, lang, text)
    idx = COLS.index(col)
    name = canon_face(face)
    if name is None or FACES[name][idx] is None:
        name = DEFAULT_FACE.get(col) or "comic"
    key = FACES[name][idx]
    if shipped_only and not _shipped(key):
        was = name
        neigh = SHIPPED_NEIGHBOUR.get(name, (None,) * len(COLS))[idx]
        if neigh:
            key = neigh
        else:                                            # no named neighbour: the language's own default face
            key = FACES[DEFAULT_FACE.get(col) or "comic"][idx]
        if fallback is not None:
            # the log says the style asked for was not available on a machine with only bundled fonts, and the font that
            # really drew (the honest fact: a neighbour of another face may itself be that face's light / bold cut)
            fallback.append("%s -> %s" % (was, key))
    return key


def _face_of_key(key):
    """The face a font key belongs to, for a log line ("en_comic_light" -> "comic"): the first face naming it."""
    for name, row in FACES.items():
        if key in row[:len(COLS)]:
            return name
    return key


def _shipped(key):
    """Is this key one of the app's bundled fonts? (fonts.shipped, tolerant of a registry without it.)"""
    try:
        return bool(fonts.shipped(key))
    except AttributeError:
        return True


def has_shipped_style(name):
    """Does this face draw a style of its own among the app's bundled fonts? -> bool.

    The question is about the face's DEFINING style, which is its LATIN column (the one every face names, and the one an
    agent's "a book serif" / "a fixed-width screen face" describes). A face whose Latin key is a machine font has no look
    of its own on a hosted machine: serif would draw Comic Neue Regular, pixel would draw Comic Neue Bold. Those are left
    out of the hosted guide, and a spec that still names one draws through its neighbour, with the log saying so.

    (A face whose Latin key ships keeps its row even when another face shares some of its other columns: stencil and
    shout both use the shipped Bangers / Dela / Russo display faces, and both really look like that on hosted.)"""
    row = FACES.get(canon_face(name) or "", ())
    if not row:
        return False
    latin = row[COLS.index("lat")]
    return latin is not None and _shipped(latin)


def face_table(shipped_only=False):
    """Rows for the agent's guidance and the docs: (name, lat, cyr, ja, ko, zhs, zht, what it is for).

    A None column means the face has no style of its own there; that language's default face is used instead.
    `shipped_only=True` answers for the hosted worker (only bundled fonts): a column whose key is a machine font names
    the shipped neighbour actually drawn, and the table lists only faces the hosted machine can really show in a style
    of their own (a face with no bundled font at all, like serif, is left out: it would promise a look it does not draw),
    and never two rows that draw the same picture — plus each row's last field says what the face is for."""
    rows = []
    for name, row in FACES.items():
        if shipped_only and not has_shipped_style(name):
            continue
        cols = []
        for i, key in enumerate(row[:len(COLS)]):
            if key is None:
                cols.append(None)
                continue
            if shipped_only:
                key = face_key(name, "x", _lang_of_col(COLS[i]), shipped_only=True)
            cols.append(key)
        rows.append((name,) + tuple(cols) + (row[-1],))
    if shipped_only:
        seen, out = {}, []
        for r in rows:
            # a face whose shipped row is identical to an earlier face's draws the same picture: keep the earlier one,
            # which is the plainer style (the table is in that order), and do not offer the look-alike on hosted
            if r[1:len(COLS) + 1] in seen:
                continue
            seen[r[1:len(COLS) + 1]] = r[0]
            out.append(r)
        return out
    return rows


def _lang_of_col(col):
    """A face column -> a target language that picks it (for face_key's language argument)."""
    for lang, (c, _f) in LANG_COL.items():
        if c == col:
            return lang
    return "en"


def font_path(key, lang="ko"):
    """-> (path, face index) of an app font key, the app's own `fonts/` first (fonts.font_file). None when missing.

    The registry never fails: a missing file falls back to the language's default and then to the shipped family, so a
    spec's face always letters something here."""
    try:
        return fonts.font_file(key, lang)
    except (FileNotFoundError, KeyError):
        return None


# ---------------------------------------------------------------- the spec arm (the harness's render_spec.py)
def _rgb(c):
    c = str(c or "#000000").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise SpecError("fill / outline colour must be #rrggbb")


def _font_path_and_flags(spec, text, lang=None):
    """-> (font file, face index, font key, fake bold?, fake italic?, the app language its fonts came from).

    The face's column is chosen by the TARGET LANGUAGE when the caller named one (`lang`), else by the text's script."""
    col, fontlang = _col_for(spec.get("face"), lang, text)
    fallback = []
    key = None
    own = spec.get("font")
    if isinstance(own, str) and own in fonts.FONTS:
        # one of the app's own font keys, named by the caller (transapp/line_looks checks it is a key of the project's
        # target language): it replaces the face. A machine font on a machine that sees only the bundled fonts is drawn
        # in its shipped stand-in, else in the face's own key, and the log says so (as for a face).
        key = own
        if spec.get("shipped_only") and not _shipped(own):
            stand = fonts.stand_in(own)
            key = stand if stand and _shipped(stand) else None
            if key:
                fallback.append("%s -> %s" % (own, key))
    if not key:
        key = face_key(spec.get("face"), text, lang, shipped_only=bool(spec.get("shipped_only")),
                       fallback=fallback)
        if own and isinstance(own, str) and own in fonts.FONTS:
            fallback[:] = ["%s -> %s" % (own, key)]
    if not key:
        raise SpecError("face %r is not one of %s" % (spec.get("face"), ", ".join(NAMES)))
    # the app's own rule: letter the whole line in one font that can draw all of it, never drop a character
    key = fonts.covering(text, key, fontlang)
    got = font_path(key, fontlang)
    if not got:
        raise SpecError("the app has no font file for face %r (%s)" % (spec.get("face"), key))
    path, index = got
    bold, it = int(spec.get("weight") or 3) >= 3, bool(spec.get("italic"))
    # the registry's keys already name a weight / slant (en_comic_light, en_comic_italic ...); a key that is not bold
    # itself is thickened here, and a face without an italic file is slanted here (PIL draws no synthetic styles)
    is_bold = bool(re.search(r"(?i)(bold|heavy|black)", key)) or fonts.FONTS.get(key, ("", 0, "", "", 700))[4] >= 700
    is_slant = bool(re.search(r"(?i)italic", key))
    return path, index, key, bold and not is_bold, it and not is_slant, fontlang, (fallback[0] if fallback else "")


def _truetype(path, size, index):
    return ImageFont.truetype(path, size, index=index)


def _probe_char(text):
    """The ONE letter a full letter of this text's script is measured on.

    A capital for Latin / Cyrillic / Greek, a full syllable for Korean, a full-height CJK letter for kana and Han: the
    same rule the app's own lettering sizes a line by. A line of digits and punctuation has no letters, so "H" is used."""
    scr = script_of(text)
    if scr == "ko":
        return PROBE["ko"]
    if scr in ("kana", "cjk"):
        return PROBE["cjk"]
    if scr == "cyrillic":
        return PROBE["cyrillic"]
    if scr == "greek":
        return PROBE["greek"]
    return PROBE["latin"]


def _ink_height(path, index, size, ch, stroke=0):
    """The ink height of `ch` in this font at this size, with a `stroke` px outline round it (0 when the font has no such
    letter). The stroke is what an EMULATED bold adds (PIL draws it as an outline round the glyph), so it must be in the
    measure: a face with no bold file, asked for weight 3, otherwise draws 5 - 8 % taller than the size it was sized for."""
    if not ch:
        return 0
    try:
        if stroke:
            _l, t, _r, b = _truetype(path, size, index).getbbox(ch, stroke_width=int(stroke))
        else:
            _l, t, _r, b = _truetype(path, size, index).getbbox(ch)
    except (OSError, ValueError):
        return 0
    return max(0, b - t)


def _stroke_px(cap_px):
    """The stroke an EMULATED bold draws, for a letter of this height: the renderer's own rule (cap * 0.035, at least 1)."""
    return max(1, int(round(float(cap_px) * 0.035)))


# A font whose own strokes are this share of the letter height is bold by itself (Bangers, Russo One, Dela Gothic) and is not made
# bolder; the fonts that need it are far below. A dense character gets a thinner stroke than a plain one (0.035): half of the
# openings inside it stay. Letters that would touch then stand at least LETTER_ROOM of their size and a pixel of the page apart.
HEAVY, LETTER_ROOM = 0.18, 0.04
SLIM = 0.94      # a heavy font set bold: how far its line closes up in a frame before its letters are made smaller
_STEMS = {"latin": "HNE", "cyrillic": "\u041d\u041f\u0418", "greek": "\u0397\u039d\u0395", "ko": "\ubb38\uc744\uc774", "cjk": "\u56fd\u66f8\u6765"}
_LINES = frozenset("-_~=\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2500\u2501\u301c\u30fc\uff5e")   # two of them side by side are one longer line
_inner = {}


def _strokes(path, index, ch):
    """(the thickness of a character's strokes, the middle width of the openings between them), as shares of the letter height."""
    k = (path, index, ch)
    if k not in _inner:
        cap = 200
        font, _h = _sized(path, cap, index, _probe_char(ch))
        im = Image.new("L", (4 * cap, 4 * cap))
        ImageDraw.Draw(im).text((cap, 2 * cap), ch, font=font, fill=255, anchor="ls")
        a, ink, gap = np.asarray(im) > 127, [], []
        for lines in (a, a.T):
            d = np.diff(np.pad(lines.astype(np.int8), ((0, 0), (1, 1))), axis=1)
            for row in d[d.any(axis=1)]:
                on, off = np.nonzero(row == 1)[0], np.nonzero(row == -1)[0]
                gap += list(on[1:] - off[:-1])
                if lines is a:
                    ink += list(off - on)
        _inner[k] = (float(np.percentile(ink, 25)) / cap if ink else 0.0, float(np.median(gap)) / cap if len(gap) > cap // 10 else 1.0)
    return _inner[k]


def _heavy(path, index, text):
    """Is this font bold by itself, in the script of the text?"""
    scr = next(k for k, v in PROBE.items() if v == _probe_char(text))
    return float(np.median([_strokes(path, index, ch)[0] for ch in _STEMS[scr]])) >= HEAVY


def _bolder(path, index, cap, ch):
    """The stroke an emulated bold draws round this character (px)."""
    return min(_stroke_px(cap), int(round(cap * _strokes(path, index, ch)[1] / 4.0)))


def _sized(path, cap_px, index=0, probe=None, stroke=0):
    """The font at the size whose full letter `probe` is cap_px high -> (font, the measured ink height at that size).

    The size is measured from the font itself, not guessed from the em size, so a face whose letters sit high or low in
    the em box still comes out at the height asked for. `probe` is that script's full letter (`_probe_char`); a face
    without it (e.g. a Latin-only face asked for a CJK probe) falls back to H, then to the em size.

    `stroke`: the face has no bold file, so the renderer thickens it with a stroke of a FIXED width for this cap (see
    `_bolder`), not one that grows with the font size; this is the probe's. A stroke
    widens the glyph by about 2 x its width, so the size is solved for the INKED letter:
    the unstroked ratio gives a first size with `cap - 2 * stroke`, then every candidate size near it is measured with
    that same fixed stroke and the closest is kept. Measuring with a size-grown stroke would over-size at a large cap
    (the round-2 defect: 120 px asked, 0.91 drawn)."""
    probe = probe or PROBE["latin"]
    base = 200
    # the unstroked ratio: how tall the probe is at the base size, per base pixel of font size
    h0 = _ink_height(path, index, base, probe)                 # unstroked: the font's own ratio
    if h0 < 20:                                   # the face has no such letter: try the other scripts' probes
        for alt in (PROBE["latin"], PROBE["cjk"], PROBE["ko"]):
            if alt != probe:
                h0 = _ink_height(path, index, base, alt)
                if h0 >= 20:
                    probe = alt
                    break
    if h0 < 20:                                   # a face with no letter at all the probe can use: the em size
        return _truetype(path, max(4, int(round(cap_px))), index), float(cap_px)
    # a stroke adds about 2 x its width to the ink: solve the size for what is left of the cap, then measure for real
    size = max(4, int(round(base * max(1.0, float(cap_px) - 2.0 * stroke) / h0)))
    best = None
    for cand in range(max(4, size - 2), size + 3):
        ink = _ink_height(path, index, cand, probe, stroke)      # the FIXED stroke the renderer will draw
        score = abs(ink - float(cap_px))
        if best is None or score < best[0]:
            best = (score, cand, ink)
    _score, size, drawn = best
    return _truetype(path, size, index), float(drawn)


def _limits():
    """The one place the spec's number limits live: spec_gate's own (imported, not copied), so the gate and the renderer
    can never drift apart. A caller that clamps with spec_gate.coerce and a caller that hands render_spec a raw dict get
    the same bounds."""
    from . import spec_gate
    return spec_gate.LIMITS


def _num(v, name, lo, hi, default=None):
    """A finite number in [lo, hi], or SpecError. `default` fills a value that was left out (None = required)."""
    if v is None:
        if default is None:
            raise SpecError("`%s` is needed (a number between %g and %g)" % (name, lo, hi))
        return float(default)
    if isinstance(v, bool):
        raise SpecError("`%s` must be a number, not true / false" % name)
    if isinstance(v, str):
        try:
            v = float(re.sub(r"\s*(px|deg|°)$", "", v.strip()))
        except ValueError:
            raise SpecError("`%s` is not a number (%r)" % (name, v[:24]))
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        raise SpecError("`%s` is not a number" % name)
    f = float(v)
    if f < lo or f > hi:
        raise SpecError("`%s` is %g, outside %g .. %g" % (name, f, lo, hi))
    return f


def _colour(v, name, default):
    """A colour as '#rrggbb' (a name, a short hex, rgb(...) or a channel list is accepted), or SpecError."""
    if v is None:
        return default
    if isinstance(v, (list, tuple)) and len(v) >= 3 and all(
            isinstance(c, (int, float)) and not isinstance(c, bool) for c in v[:3]):
        return "#" + "".join("%02x" % int(min(255, max(0, c))) for c in v[:3])
    if not isinstance(v, str):
        raise SpecError("`%s` is not a colour" % name)
    t = v.strip().lower()
    named = {"white": "#ffffff", "black": "#000000", "red": "#ff0000", "yellow": "#ffff00", "orange": "#ffa500",
             "blue": "#0000ff", "green": "#008000", "purple": "#800080", "pink": "#ffc0cb", "brown": "#8b4513",
             "gray": "#808080", "grey": "#808080", "cyan": "#00ffff", "magenta": "#ff00ff", "navy": "#000080",
             "silver": "#c0c0c0", "gold": "#ffd700", "beige": "#f5f5dc"}
    if t in named:
        return named[t]
    m = re.match(r"^#?([0-9a-f]{6})(?:[0-9a-f]{2})?$", t)
    if m:
        return "#" + m.group(1)
    m = re.match(r"^#?([0-9a-f])([0-9a-f])([0-9a-f])$", t)
    if m:
        return "#" + "".join(c * 2 for c in m.group(1, 2, 3))
    m = re.match(r"^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})", t)
    if m:
        return "#" + "".join("%02x" % min(255, int(g)) for g in m.group(1, 2, 3))
    raise SpecError("`%s` is not a colour (%r)" % (name, t[:24]))


def _norm_spec(spec, lang=None):
    """Validate a spec, clamp every number and fill what may be left out. -> a new dict (the caller's is not changed).

    All the limits come from spec_gate.LIMITS, so this is the same gate a spec_gate.coerce()d spec has already passed.
    A value out of range is refused with SpecError (never handed to PIL); a missing optional value takes its default."""
    L = _limits()
    if not isinstance(spec, dict):
        raise SpecError("a spec must be a JSON object")
    lines = spec.get("lines")
    if isinstance(lines, str):
        lines = lines.split("\n")
    if not lines or not isinstance(lines, (list, tuple)):
        raise SpecError("a spec needs `lines`: a list of the lines to set")
    lines = [re.sub(r"[\x00-\x1f\x7f]+", " ", unicodedata.normalize("NFC", str(ln))) for ln in lines]   # (a letter and its accent: one character)
    if not "".join(lines).strip():
        raise SpecError("a spec needs some text to set (`lines` is empty)")
    if len(lines) > L["max_lines"]:
        raise SpecError("`lines` has %d lines, more than the %d allowed" % (len(lines), L["max_lines"]))
    if any(len(ln) > L["line_max"] for ln in lines):
        raise SpecError("a line is longer than the %d characters allowed" % L["line_max"])
    face = spec.get("face")
    if face is not None and not isinstance(face, str):
        raise SpecError("`face` must be a face name, not %s" % type(face).__name__)
    if canon_face(face) is None and face:
        raise SpecError("face %r is not one of %s" % (face, ", ".join(NAMES)))
    out = dict(spec)
    out["lines"] = lines
    out["letter_height_px"] = _num(spec.get("letter_height_px"), "letter_height_px",
                                   L["letter_height"][0], L["letter_height"][1])
    out["lang"] = lang if lang is not None else spec.get("lang")
    if out["lang"] is not None and not isinstance(out["lang"], str):
        raise SpecError("`lang` must be a language name (ja, ko, zh-hans, zh-hant, ru, en, ...)")
    out["writing"] = spec.get("writing") or "horizontal"
    if out["writing"] not in ("horizontal", "vertical"):
        raise SpecError("writing must be horizontal or vertical")
    out["align"] = spec.get("align") or "center"
    if out["align"] not in ("left", "center", "right"):
        raise SpecError("align must be left, center or right")
    out["fill"] = _colour(spec.get("fill"), "fill", "#000000")
    if spec.get("outline"):
        o = spec["outline"]
        if not isinstance(o, dict):
            raise SpecError("outline must be an object with width_px and color")
        w = _num(o.get("width_px"), "outline.width_px", 0.0, L["outline_width"][1], 0.0)
        out["outline"] = {"width_px": w, "color": _colour(o.get("color") or o.get("colour"), "outline.color",
                                                          "#ffffff")} if w > 0 else None
    else:
        out["outline"] = None
    if spec.get("shadow"):
        sh = spec["shadow"]
        if not isinstance(sh, dict):
            raise SpecError("shadow must be an object with dx, dy, color")
        out["shadow"] = {"dx": _num(sh.get("dx"), "shadow.dx", -L["shadow"][1], L["shadow"][1], 0.0),
                         "dy": _num(sh.get("dy"), "shadow.dy", -L["shadow"][1], L["shadow"][1], 0.0),
                         "color": _colour(sh.get("color") or sh.get("colour"), "shadow.color", "#000000")}
    else:
        out["shadow"] = None
    out["bend"] = _num(spec.get("bend"), "bend", L["bend"][0], L["bend"][1], 0.0)
    out["angle_deg"] = _num(spec.get("angle_deg"), "angle_deg", L["angle"][0], L["angle"][1], 0.0)
    out["tracking"] = _num(spec.get("tracking"), "tracking", L["tracking"][0], L["tracking"][1], 0.0)
    out["weight"] = int(_num(spec.get("weight"), "weight", L["weight"][0], L["weight"][1], 3))
    out["italic"] = spec.get("italic") is True
    if spec.get("quad"):
        q = spec["quad"]
        if not isinstance(q, (list, tuple)):
            raise SpecError("`quad` must be a list of four [x, y] corners, not %s" % type(q).__name__)
        if len(q) != 4:
            raise SpecError("quad must be four [x, y] corners")
        pts = []
        for pt in q:
            if isinstance(pt, dict):
                pt = [pt.get("x"), pt.get("y")]
            if not (isinstance(pt, (list, tuple)) and len(pt) >= 2):
                raise SpecError("quad corners must be [x, y]")
            pts.append([_num(pt[0], "quad.x", -L["coord"], L["coord"]),
                        _num(pt[1], "quad.y", -L["coord"], L["coord"])])
        out["quad"] = pts
        out["center"] = [_num((spec.get("center") or [0, 0])[0], "center.x", -L["coord"], L["coord"], 0.0),
                         _num((spec.get("center") or [0, 0])[1], "center.y", -L["coord"], L["coord"], 0.0)]
    else:
        out["quad"] = None
        c = spec.get("center")
        if not c:
            raise SpecError("a spec without `quad` needs `center`: [x, y] in picture pixels")
        if isinstance(c, dict):
            c = [c.get("x"), c.get("y")]
        if not (isinstance(c, (list, tuple)) and len(c) >= 2):
            raise SpecError("center must be [x, y]")
        out["center"] = [_num(c[0], "center.x", -L["coord"], L["coord"]),
                         _num(c[1], "center.y", -L["coord"], L["coord"])]
    return out


def _drawn_ink(font, probe, stroke, italic=False):
    """The ink height of `probe` as PIL really draws it, stroke included: the font's own measure can be a pixel out from
    what lands on the canvas. -> float (the font's measure if the probe cannot be drawn)."""
    if not probe:
        return 0.0
    try:
        _l, t, _r, b = font.getbbox(probe, stroke_width=int(stroke or 0))
        h = float(max(0, b - t))
    except (OSError, ValueError):
        return 0.0
    return h


def _mark_room(line, face, track, bold, unit, free, apart=0.0):
    """{i: px}: how much further on than the letters' own widths the i-th letter of a line stands, and all behind it, so that a comma or
    full stop is not drawn at the leg of its letter (fonts.short), nor a letter nearer than `apart` px to the one before it (the dashes of
    one long line stay joined, an accent stays on its letter). bold: {letter: the stroke round it}. free: the pixels the line may grow by; where they are too few its spaces give up to a third of themselves, then
    only the marks get room, and where that is too little the line stays as it is."""
    marks = {m.start(): m for m in fonts.STOP.finditer(line)}
    for near, give in ((apart, False), (apart, True), (0.0, False), (0.0, True)):
        out, push = {}, 0.0
        for i, ch in enumerate(line[:-1]):
            b, on, more = line[i + 1], face[ch].getlength(ch), 0.0
            if ch.isspace():
                more = -min(push, on / 3) if give else 0.0
            elif face[b] is face[ch] and not b.isspace():
                on += track - bold[ch] - bold[b]
                if i in marks:
                    more = fonts.short(face[ch], ch, b, on, 0.0, on, marks[i].group(1), unit)
                elif near and not (ch in _LINES and b in _LINES) and not unicodedata.combining(b):
                    more = max(0.0, near - on - fonts._room(face[ch], ch, b) * face[ch].size)
            if more:
                out[i + 1], push = more, push + more
        if push <= free:
            return out
    return {}


def _whole(top, colour, draw_on, ow):
    """The outlines with the pieces the font library leaves out of some (a hiragana ko in Noto Serif has none along its top)."""
    import cv2
    ink = Image.new("L", top.size)
    draw_on(ink, 255)
    far = cv2.distanceTransform((np.asarray(ink) < 128).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    a = np.array(top)
    near = far <= ow - 1
    if not (near & (a[:, :, 3] < 128)).any():
        return top
    a[near] = colour
    return Image.fromarray(a, "RGBA")


def _accented(ch):
    """Has this letter an accent or a mark below it (a capital with an acute, a c with a cedilla)?"""
    return any(unicodedata.category(c) == "Mn" for c in unicodedata.normalize("NFD", ch))


def _line_tops(lines, marks, ink, gap):
    """How much further down each line stands than its place, so that its accents keep clear of the letters over them (a Vietnamese capital
    with two accents reaches into the line above), and the marks below those of its letters. All other lines stay where they are."""
    down, above = [0.0] * len(lines), []
    for i in range(len(lines)):
        here = [(x + ink[ch][0], x + ink[ch][2], y + ink[ch][1], y + ink[ch][3], _accented(ch)) for n, x, y, ch in marks if n == i and ch in ink]
        hit = max([low - top for l, r, top, _low, a in here for l2, r2, _top, low, a2 in above if (a or a2) and l < r2 and l2 < r] or [0.0])
        down[i] = (down[i - 1] if i else 0.0) + (math.ceil(hit + gap) if hit > 0 else 0.0)
        above = here
    return down


def _set_flat(spec, cap, scale_px, upto=0.0, unit=1.0):
    """-> (RGBA picture of the text block, tight to its ink + room for outline / shadow, log).

    upto: the pixels a line may be wide with the room its commas and full stops get (_mark_room; 0 = none is given: how the text is
    measured); unit: the pixels drawn for one of the page. The log's `room`: whether some was given. Its `over`: how far accents stand
    above the first line's letters and marks below the last one's (px).

    The log's `cap` is the font size the letters are SET at, and `cap_drawn` the ink height the script's full letter
    really came out at (the two differ a little: a font's letters do not sit exactly in its em box)."""
    lines = spec["lines"]
    text = "".join(lines)
    path, index, key, fake_bold, fake_italic, fontlang, face_fb = _font_path_and_flags(spec, text,
                                                                                       spec.get("lang"))
    lines = [fonts.cover(ln, key, fontlang) for ln in lines]   # a character the font lacks: its look-alike, never an empty box
    probe = _probe_char(text)
    thicken = fake_bold and not _heavy(path, index, text)
    font, cap_drawn = _sized(path, cap, index, probe, _bolder(path, index, cap, probe) if thicken else 0)
    lent = {ch: fonts.lender(ch, key, fontlang) for ch in set("".join(lines))}   # a sign the font lacks: from the font that lends it
    face = {ch: _truetype(font_path(k, fontlang)[0], font.size, font_path(k, fontlang)[1]) if k else font for ch, k in lent.items()}
    track = float(spec.get("tracking") or 0.0) * cap
    ow = 0
    if spec.get("outline"):
        ow = max(1, int(round(float(spec["outline"]["width_px"]) * scale_px)))
    bold = {ch: _bolder(face[ch].path, face[ch].index, cap, ch) if thicken and ch.strip() else 0 for ch in face}
    stroke = ow + max(bold.values())
    sh = spec.get("shadow")
    sdx = int(round(float(sh["dx"]) * scale_px)) if sh else 0
    sdy = int(round(float(sh["dy"]) * scale_px)) if sh else 0
    pad = stroke + max(abs(sdx), abs(sdy)) + int(math.ceil(cap * 0.35)) + 4
    _asc, desc = font.getmetrics()
    vertical = spec.get("writing") == "vertical"
    marks = []                                   # (line, x, y, letter) with anchor "ls" (left, baseline)
    ink = {ch: face[ch].getbbox(ch, anchor="ls") for ch in face if ch.strip()}
    rooms = [{} for _ln in lines]
    if not vertical:
        widths = [sum(face[ch].getlength(ch) for ch in ln) + track * max(0, len(ln) - 1) for ln in lines]
        if upto > 0:
            apart = max(LETTER_ROOM * cap, unit) if fake_bold else 0.0
            rooms = [_mark_room(ln, face, track, bold, unit, upto - 2 * stroke - w, apart) for ln, w in zip(lines, widths)]
            widths = [w + sum(r.values()) for w, r in zip(widths, rooms)]
        wmax = max(widths + [1.0])
        pitch = cap * (1.0 + LINE_GAP)
        for i, ln in enumerate(lines):
            x = {"left": 0.0, "right": wmax - widths[i]}.get(spec.get("align"), (wmax - widths[i]) / 2.0)
            y = cap + i * pitch
            for j, ch in enumerate(ln):
                x += rooms[i].get(j, 0.0)
                marks.append((i, x, y, ch))
                x += face[ch].getlength(ch) + track
        lower = _line_tops(lines, marks, ink, LETTER_ROOM * cap)
        if lower[-1]:
            marks = [(i, x, y + lower[i], ch) for i, x, y, ch in marks]
        bw_, bh_ = wmax, cap + pitch * (len(lines) - 1) + lower[-1] + desc * 0.6
        base = cap + pitch * (len(lines) - 1) + lower[-1]
    else:
        em = max(cap * 1.15, font.getlength("\u56fd") if script_of(text) != "latin" else cap * 1.15)
        step = em + track
        heights = [step * len(ln) for ln in lines]
        hmax = max(heights + [1.0])
        colw = em * (1.0 + COL_GAP)
        for i, ln in enumerate(lines):           # columns right to left
            cx = (len(lines) - 1 - i) * colw + em / 2.0
            y0 = {"left": 0.0, "right": hmax - heights[i]}.get(spec.get("align"), (hmax - heights[i]) / 2.0)
            for j, ch in enumerate(ln):
                marks.append((i, cx - face[ch].getlength(ch) / 2.0, y0 + j * step + cap, ch))
        bw_, bh_ = colw * (len(lines) - 1) + em, hmax + desc * 0.3
        base = bh_
    # letters that reach further than the room round them get their own (else the picture's edge cuts their accents off)
    room = int(math.ceil(cap * 0.35)) + 4
    tops, lows = [(-y - ink[ch][1], ch) for _i, _x, y, ch in marks if ch in ink], [(y + ink[ch][3], ch) for _i, _x, y, ch in marks if ch in ink]
    over = [max([0.0] + [v for v, ch in tops if _accented(ch)]), max([0.0] + [v - base for v, ch in lows if _accented(ch)])]
    more = [int(math.ceil(v)) + 2 - room for v in (max(tops)[0] if tops else 0.0, max(lows)[0] - bh_ if lows else 0.0)]
    more = [v + int(math.ceil(cap * 0.06)) if v > 0 else 0 for v in more]
    W, H = int(math.ceil(bw_)) + 2 * pad, int(math.ceil(bh_)) + 2 * pad + sum(more)
    if (max(W, H) > FLAT_MAX_SIDE or W * H > FLAT_MAX_AREA) and cap > 3.0:
        if any(rooms):   # (not for the room of its commas)
            return _set_flat(spec, cap, scale_px)
        # an absurd answer (hundreds of letters at a huge height): never build that picture; set it smaller at once
        k = min(FLAT_MAX_SIDE / float(max(W, H)), math.sqrt(FLAT_MAX_AREA / float(W * H))) * 0.9
        return _set_flat(spec, max(3.0, cap * k), scale_px)
    W, H = min(W, FLAT_MAX_SIDE), min(H, FLAT_MAX_SIDE)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fill = _rgb(spec.get("fill")) + (255,)

    def draw_on(target, colour, wider=0, dx=0, dy=0):
        d = ImageDraw.Draw(target)
        for _i, x, y, ch in marks:
            if ch.strip():
                d.text((pad + x + dx, pad + more[0] + y + dy), ch, font=face[ch], fill=colour, anchor="ls",
                       stroke_width=bold[ch] + wider, stroke_fill=colour)

    if sh:
        shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        sc = _rgb(sh["color"]) + (255,)
        draw_on(shadow, sc, ow, sdx, sdy)
        img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(max(0.5, cap * 0.02))))
    top = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if ow:                                       # all outlines first, the letters over them (never one's outline over the letter before)
        colour = _rgb(spec["outline"]["color"]) + (255,)
        draw_on(top, colour, ow)
        top = _whole(top, colour, draw_on, ow)
    draw_on(top, fill)
    img.alpha_composite(top)
    if fake_italic:
        k = 0.2
        img = img.transform((W + int(k * H), H), Image.AFFINE, (1, k, -k * H, 0, 1, 0), resample=Image.BICUBIC)
    box = img.getchannel("A").getbbox() or (0, 0, 1, 1)
    img = img.crop(box)
    # the height of the PROBE letter as it really comes out on the canvas: _sized measured the font at the size it picked,
    # but the drawn glyph carries the stroke, and the caller's downsizing moves an antialiased edge by a fraction of a
    # pixel - so measure what was drawn rather than trust the font's own figure. (The probe is the script's full letter,
    # which is the tallest thing on the line for a single-line spec; a multi-line spec keeps the font's measure.)
    probe_drawn = cap_drawn
    if len(lines) == 1:
        probe_drawn = _drawn_ink(font, probe, ow + (_bolder(path, index, cap, probe) if thicken else 0), fake_italic)
    return img, {"font_file": os.path.basename(path), "font_index": index, "font_key": key, "font_lang": fontlang,
                 "cap_drawn_measured": probe_drawn, "room": any(rooms), "over": over,
                 "face_fallback": face_fb, "bold_emulated": thicken, "loud": fake_bold and not thicken, "italic_emulated": fake_italic, "cap": cap,
                 "cap_drawn": probe_drawn, "probe": _probe_char(text)}


def _bend(img, amp):
    """Shift each column of the picture up (amp > 0: the middle rises) along a parabola; the canvas grows to hold it."""
    a = np.asarray(img)
    h, w = a.shape[:2]
    pad = int(math.ceil(abs(amp))) + 1
    big = np.zeros((h + 2 * pad, w, 4), np.uint8)
    big[pad:pad + h] = a
    t = np.linspace(-1.0, 1.0, w) if w > 1 else np.zeros(1)
    shift = np.round(-amp * ((1.0 - t * t) - 2.0 / 3.0)).astype(int)        # per column, mean 0
    rows = np.arange(h + 2 * pad)[:, None] - shift[None, :]
    ok = (rows >= 0) & (rows < h + 2 * pad)
    rows = np.clip(rows, 0, h + 2 * pad - 1)
    out = np.take_along_axis(big, rows[:, :, None].repeat(4, axis=2), axis=0)
    out[~ok] = 0
    return Image.fromarray(out, "RGBA")


def _coeffs(quad, cw, ch):
    """PIL PERSPECTIVE coefficients: for an OUTPUT pixel (where the quad is) the canvas pixel to sample."""
    src = [(0.0, 0.0), (cw, 0.0), (cw, ch), (0.0, ch)]
    A, B = [], []
    for (x, y), (u, v) in zip(quad, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        B.append(u)
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        B.append(v)
    try:
        return np.linalg.solve(np.array(A, float), np.array(B, float)).tolist()
    except np.linalg.LinAlgError:
        return None


def _at_centre(spec, k, w, h, ss=SS):
    """No quad: the text at the letter height asked for, turned by angle_deg, centred on `center`."""
    cx, cy, turn = float(spec["center"][0]) * k, float(spec["center"][1]) * k, math.radians(float(spec.get("angle_deg") or 0.0))
    # the longest line that ends inside the picture; and no letter leaves the picture for the room of a comma
    upto = 2 * min(min(cx, w * ss - cx) / max(1e-6, abs(math.cos(turn))), min(cy, h * ss - cy) / max(1e-6, abs(math.sin(turn))))
    out, log = _centred(spec, k, w, h, ss, cx, cy, upto)
    if log.pop("room") and log["lost_sides"]:
        out, log = _centred(spec, k, w, h, ss, cx, cy, 0.0)
        del log["room"]
    return out, log


def _moved_in(part, ox, oy, w, h, over, cap, turn):
    """(x, y): how far a sign at the edge of the picture moves in, so that its accents or lower marks are not cut off there. Only one that
    would lose little more than those: big letters that run off the page are meant to, and stay."""
    box = part.split()[3].point(lambda v: 255 if v > 32 else 0).getbbox()
    if not box or not any(over) or box[2] - box[0] > w or box[3] - box[1] > h:
        return 0, 0
    x = max(0, -ox - box[0]) or min(0, w - ox - box[2])
    y = max(0, -oy - box[1]) or min(0, h - oy - box[3])
    down = y * math.cos(turn) - x * math.sin(turn)   # along the letters: > 0 = away from their accents' side, < 0 = from their marks below
    reach = over[0] if down > 0 else over[1]
    return (x, y) if down and reach > 0.06 * cap and math.hypot(x, y) <= reach + 0.25 * cap else (0, 0)


def _centred(spec, k, w, h, ss, cx, cy, upto):
    cap = max(3.0, float(spec["letter_height_px"]) * k)
    flat, log = _set_flat(spec, cap, k, upto, ss)
    drawn = log.pop("cap")
    cap_drawn = log.pop("cap_drawn")            # the ink height of the script's full letter, at the size drawn
    del log["loud"]
    amp = float(spec.get("bend") or 0.0) * flat.size[1] * BEND_SHARE
    if abs(amp) >= 0.5:
        flat = _bend(flat, amp)
    part = flat.convert("RGBa")
    ang = float(spec.get("angle_deg") or 0.0)
    if abs(ang) > 0.05:
        part = part.rotate(-ang, resample=Image.BICUBIC, expand=True)     # PIL turns anticlockwise for a positive angle
    ox, oy = int(round(cx - part.size[0] / 2.0)), int(round(cy - part.size[1] / 2.0))
    over = log.pop("over")
    in_x, in_y = _moved_in(part, ox, oy, w * ss, h * ss, over, cap, math.radians(ang))
    ox, oy = ox + in_x, oy + in_y
    log["over_px"] = [round(v / k, 1) for v in over]
    if in_x or in_y:
        log["moved_px"] = [round(in_x / k, 1), round(in_y / k, 1)]
    big = Image.new("RGBa", (w * ss, h * ss), (0, 0, 0, 0))
    sx, sy = max(0, -ox), max(0, -oy)
    ex, ey = min(part.size[0], w * ss - ox), min(part.size[1], h * ss - oy)
    if ex > sx and ey > sy:
        big.paste(part.crop((sx, sy, ex, ey)), (ox + sx, oy + sy))
    # what lies beyond the picture is lost: measured here (a line cut in the gap between two letters touches no border)
    ink = part.split()[3].point(lambda v: 255 if v > 32 else 0)
    total = ink.histogram()[255]
    kept = ink.crop((sx, sy, ex, ey)).histogram()[255] if (ex > sx and ey > sy) else 0
    ib = ink.getbbox()
    log["lost_share"] = round(1.0 - kept / float(total), 4) if total else 0.0
    log["lost_sides"] = [name for name, hit in (("left", ib[0] < sx), ("top", ib[1] < sy), ("right", ib[2] > ex),
                                                ("bottom", ib[3] > ey)) if hit] if ib else []
    log["shrunk"] = round(min(1.0, drawn / cap), 3)   # < 1 only for an absurd size (the flat picture's limit)
    # the height ACTUALLY drawn, in picture pixels: what the font's own letter measured at the size it was set
    log["letter_height_drawn_px"] = round(cap_drawn / k, 1)
    log["letter_height_asked_px"] = round(float(spec["letter_height_px"]), 1)
    log["quad_fallback"] = False
    log["placed"] = "center"
    log["text_size_px"] = [round(flat.size[0] / k), round(flat.size[1] / k)]
    return big.resize((w, h), Image.LANCZOS).convert("RGBA"), log


def _with_quad(spec, k, w, h, ss=SS):
    """The spec's own quad: the flat text fitted into it, then warped onto it in perspective.

    The corners are held within the frame plus one frame side on every edge (the renderer's own bound, see _norm_spec):
    a quad a million pixels out would otherwise build a canvas of that size. spec_gate.coerce already pulls corners
    into the picture, so this bounds only a DIRECT caller."""
    quad = [(float(x) * k, float(y) * k) for x, y in spec["quad"]]
    lim = spec.get("_quad_limit")
    if lim:
        x0, y0, x1, y1 = lim
        quad = [(min(max(x, x0 * k), x1 * k), min(max(y, y0 * k), y1 * k)) for x, y in quad]
    ang = math.radians(float(spec.get("angle_deg") or 0.0))
    if abs(ang) > 1e-4:
        cx, cy = sum(p[0] for p in quad) / 4.0, sum(p[1] for p in quad) / 4.0
        quad = [(cx + (x - cx) * math.cos(ang) - (y - cy) * math.sin(ang),
                 cy + (x - cx) * math.sin(ang) + (y - cy) * math.cos(ang)) for x, y in quad]

    def d(a, b):
        return math.hypot(a[0] - b[0], a[1] - b[1])

    cw = max(4.0, (d(quad[0], quad[1]) + d(quad[3], quad[2])) / 2.0)
    ch = max(4.0, (d(quad[0], quad[3]) + d(quad[1], quad[2])) / 2.0)
    cap = max(3.0, float(spec["letter_height_px"]) * k)
    amp = float(spec.get("bend") or 0.0) * ch * BEND_SHARE
    room_h = max(4.0, ch - 2.0 * abs(amp))

    def fitted(at):   # (the room for a comma never makes the letters smaller: where they would have to be, none is given)
        for upto in (cw, 0.0):
            flat, log = _set_flat(spec, at, k, upto, ss)
            if log["loud"]:
                fw, fh = flat.size
                if spec.get("writing") == "vertical":
                    fh = max(int(fh * SLIM), min(fh, int(room_h)))
                else:
                    fw = max(int(fw * SLIM), min(fw, int(cw)))
                if (fw, fh) != flat.size:
                    flat = flat.resize((fw, fh), Image.LANCZOS)
            fit = min(1.0, cw / flat.size[0], room_h / flat.size[1])
            if fit >= 0.999 or not log["room"]:
                break
        return flat, log, fit

    flat, log, fit = fitted(cap)
    drawn, less = log["cap"], 1.0                     # less: how much smaller the set picture itself was made
    if fit < 0.999:                                   # it does not fit at the height asked for: set it smaller
        flat, log, fit2 = fitted(max(3.0, log["cap"] * fit * 0.98))
        drawn = log["cap"]
        if fit2 < 0.999:
            flat = flat.resize((max(1, int(flat.size[0] * fit2)), max(1, int(flat.size[1] * fit2))), Image.LANCZOS)
            drawn, less = drawn * fit2, fit2
    cap_drawn = log.pop("cap_drawn")                  # the ink height of the script's full letter, at the size drawn
    del log["cap"], log["room"], log["loud"], log["over"]
    log["placed"] = "quad"
    log["lost_share"], log["lost_sides"] = 0.0, []    # a quad lies inside the picture and the text is fitted into it
    log["quad_size_px"] = [round(cw / k), round(ch / k)]
    log["text_size_px"] = [round(flat.size[0] / k / max(0.05, drawn / cap)), round(flat.size[1] / k / max(0.05, drawn / cap))]
    log["shrunk"] = round(min(1.0, drawn / cap), 3)   # 1.0 = drawn at the letter height the spec asked for
    log["letter_height_drawn_px"] = round(cap_drawn / k * less, 1)   # (cap_drawn: at the size set last)
    log["letter_height_asked_px"] = round(float(spec["letter_height_px"]), 1)
    if abs(amp) >= 0.5:
        flat = _bend(flat, amp)
    # The quad laid flat may be up to three frame sides long each way (the corner bound above), i.e. up to 9 x the
    # drawing canvas: never build it larger than CANVAS_MAX_PX. The flat text shrinks with it, so the warp puts the same
    # letters in the same place, only from fewer pixels (a quad that big lies mostly outside the frame anyway).
    red = min(1.0, math.sqrt(CANVAS_MAX_PX / (cw * ch)))
    if red < 1.0:
        cw, ch = cw * red, ch * red
        flat = flat.resize((max(1, int(round(flat.size[0] * red))), max(1, int(round(flat.size[1] * red)))),
                           Image.LANCZOS)
        log["quad_reduced"] = round(red, 4)
    canvas = Image.new("RGBA", (int(math.ceil(cw)), int(math.ceil(ch))), (0, 0, 0, 0))
    vertical = spec.get("writing") == "vertical"
    free_x, free_y = canvas.size[0] - flat.size[0], canvas.size[1] - flat.size[1]
    if vertical:
        ox, oy = free_x // 2, {"left": 0, "right": free_y}.get(spec.get("align"), free_y // 2)
    else:
        ox, oy = {"left": 0, "right": free_x}.get(spec.get("align"), free_x // 2), free_y // 2
    canvas.alpha_composite(flat, (max(0, ox), max(0, oy)))
    co = _coeffs(quad, float(canvas.size[0]), float(canvas.size[1]))
    big = None
    if co is not None:
        try:
            big = canvas.convert("RGBa").transform((w * ss, h * ss), Image.PERSPECTIVE, co, resample=Image.BICUBIC)
        except Exception:
            big = None
    log["quad_fallback"] = big is None
    if big is None:                                   # a quad the warp cannot take: its bounding rectangle
        x1, y1 = min(p[0] for p in quad), min(p[1] for p in quad)
        x2, y2 = max(p[0] for p in quad), max(p[1] for p in quad)
        big = Image.new("RGBa", (w * ss, h * ss), (0, 0, 0, 0))
        part = canvas.convert("RGBa").resize((max(1, int(x2 - x1)), max(1, int(y2 - y1))), Image.LANCZOS)
        big.paste(part, (int(x1), int(y1)))
    layer = big.resize((w, h), Image.LANCZOS).convert("RGBA")
    return layer, log


def render_spec(spec, frame, lang=None, shipped_only=False):
    """Draw a JSON spec onto a transparent layer the size of the frame's crop. -> (RGBA layer, log dict).

    `frame` is frame_for()'s dict (or a (w, h) tuple). `lang` is the PROJECT's target language ("ja", "ko", "zh-hans",
    "zh-hant" / "zhs" / "zht", "ru", "uk", "en", ...): it chooses which column of FACES letters the line, so Japanese text
    is always drawn in a Japanese face and a Chinese project never borrows the Japanese set. Left out, the text's own
    script decides (the old behaviour, kept for callers that have no language yet); a `lang` in the spec itself is used
    when the argument is omitted.

    The log says what was drawn and what did not fit: font_file, font_index, font_key, font_lang, bold_emulated,
    italic_emulated, probe (the letter the size was measured on), placed ("center" / "quad"), shrunk (1.0 = at the size
    asked), letter_height_asked_px / letter_height_drawn_px (the MEASURED ink height of that full letter, in picture
    pixels), text_size_px, over_px (how far accents stand above the letters and marks below them), moved_px (how far a sign at the
    picture's edge was moved in for those), lost_share / lost_sides (ink beyond the picture), quad_fallback.

    `shipped_only=True` letters for a machine that sees only the app's bundled `fonts/` (the hosted worker passes True
    from its build flag, as langs.offered_fonts does): a face whose key is a machine font is drawn in its named shipped
    neighbour, and the log's font_key is the key really drawn.

    Every number is clamped here (the limits are spec_gate's, imported, so the gate and the renderer cannot drift apart):
    a wild value never reaches PIL. Raises SpecError for a spec that cannot be drawn at all."""
    spec = _norm_spec(spec, lang)
    if shipped_only:
        spec["shipped_only"] = True
    (w, h), s = _frame_of(frame)
    ss = _ss_for(w, h)                                # lower for a big frame: the canvas stays within CANVAS_MAX_PX
    k = ss / s                                        # picture px -> drawing px
    if not spec.get("quad"):
        return _at_centre(spec, k, w, h, ss)
    # a quad's corners are held within the frame plus one frame side on every edge: a direct caller may hand corners
    # millions of pixels out, and the warp canvas is the quad laid flat, so that would be a canvas of that size.
    # (spec_gate.coerce already pulls corners into the picture; this bounds the renderer's own callers.)
    # The bound is in the SPEC's pixels: the frame is w x h crop pixels shown at `s` x, so its side is w * s of them.
    spec = dict(spec)
    fw, fh = w * s, h * s
    spec["_quad_limit"] = (-fw, -fh, 2.0 * fw, 2.0 * fh)
    return _with_quad(spec, k, w, h, ss)


def render_page(piece, spec, base=None, lang=None, shipped_only=False):
    """The whole page frame with the spec drawn on it: `base` is the erased page crop (frame size), or None.

    The composite the app's own letterer uses: nothing is clipped at the line's box (the box is a guide, not a limit).
    `lang` is the project's target language and `shipped_only` is as in render_spec. -> (RGB frame, RGBA layer, log)."""
    layer, log = render_spec(spec, piece, lang, shipped_only)
    w, h = _frame_of(piece)[0]
    if layer.size != (w, h):
        raise SpecError("the layer is %dx%d, the frame %dx%d" % (layer.size + (w, h)))
    img = (base.convert("RGB").copy() if base is not None else Image.new("RGB", (w, h), (255, 255, 255)))
    img.paste(layer, (0, 0), layer)
    return img, layer, log


# ---------------------------------------------------------------- the SVG arm (the harness's raster.py)
RASTER_PY = "/usr/bin/python3"      # the system python: it has PyGObject + librsvg 2, the app's venv does not
_SVG_TIMEOUT = 40
_CHILD_MEM_MB = 1536        # the child's address space (RLIMIT_AS): the worst drawing the sanitiser lets through (4096 x
                            # 4096, its largest blur and morphology) needed about 770 MB; a small one needs under 256 MB
_CHILD_CPU_S = 60           # the child's CPU seconds (RLIMIT_CPU), all threads together: a backstop behind the timeout
_CHILD_FILE_MB = 64         # the largest file the child may write (its font cache; the picture goes down a pipe)
_SVG_ROOT = re.compile(r"<svg\b[^>]*>", re.I)
# What a drawing must never carry: scripts, external references, event handlers. A drawing is a drawing. This is only
# the cheap refusal in front of svg_safe.sanitise(), so it refuses nothing the sanitiser keeps (a <use> of "#id" is kept
# there, under its USE_BUDGET, and so passes here).
_SVG_BAD = re.compile(r"(?is)<\s*(script|foreignObject|iframe|image|animate|set)\b|\bon[a-z]+\s*=|"
                      r"(?:xlink:)?href\s*=\s*[\"'](?!#)|javascript:")


class RasterError(RuntimeError):
    """librsvg could not draw the SVG (or drew the wrong size)."""


# The child script that does one draw, and the fontconfig file that gives librsvg the app's own fonts. Both are written
# into a folder of this module's making on first use: the app ships no PyGObject, so the draw runs in the system python,
# and librsvg names faces through fontconfig, which must be told where the app's `fonts/` is.
_CHILD_SRC = '''\
"""The rasteriser's child: sanitised SVG bytes on stdin -> a PNG (RGBA, exactly <w> x <h>) on stdout.

Run only as `<system python> -I _letter_spec_raster.py <w> <h> <memory MB> <cpu s> <file MB>`: the app's venv has no
PyGObject, the system python has librsvg 2. The limits are set BEFORE the drawing is read, and the child refuses to
draw when it cannot set them. Nothing but the sanitised bytes is read."""
import io
import sys


def limit(mem_mb, cpu_s, file_mb):
    import resource
    want = ((resource.RLIMIT_AS, mem_mb * 1024 * 1024, mem_mb * 1024 * 1024),
            (resource.RLIMIT_CPU, cpu_s, cpu_s + 5),
            (resource.RLIMIT_FSIZE, file_mb * 1024 * 1024, file_mb * 1024 * 1024),
            (resource.RLIMIT_CORE, 0, 0))
    for what, soft, hard in want:
        _s, cur = resource.getrlimit(what)
        if cur != resource.RLIM_INFINITY:
            hard = min(hard, cur)
            soft = min(soft, hard)
        resource.setrlimit(what, (soft, hard))


def main():
    if len(sys.argv) != 6:
        sys.stderr.write("usage: w h memory_mb cpu_s file_mb\\n")
        return 2
    w, h, mem_mb, cpu_s, file_mb = [int(v) for v in sys.argv[1:6]]
    if not (0 < w <= 4096 and 0 < h <= 4096):
        sys.stderr.write("size out of range\\n")
        return 2
    if not (mem_mb > 0 and cpu_s > 0 and file_mb > 0):
        sys.stderr.write("limits out of range\\n")
        return 2
    try:
        limit(mem_mb, cpu_s, file_mb)
    except (ImportError, OSError, ValueError):
        sys.stderr.write("limits could not be set\\n")
        return 2
    import gi
    gi.require_version("Rsvg", "2.0")
    from gi.repository import Rsvg
    import cairo
    data = sys.stdin.buffer.read()
    handle = Rsvg.Handle.new_from_data(data)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    ctx = cairo.Context(surf)
    vp = Rsvg.Rectangle()
    vp.x, vp.y, vp.width, vp.height = 0, 0, w, h
    handle.render_document(ctx, vp)
    buf = io.BytesIO()
    surf.write_to_png(buf)
    sys.stdout.buffer.write(buf.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


_WORK = {"dir": None, "own": None}
_OWN_PREFIX = "transapp-letter-spec-"
_OWN_NAME = re.compile(r"transapp-letter-spec-[a-z0-9_]{8}\Z")   # tempfile.mkdtemp's names: the prefix + 8 of a-z 0-9 _
_OWN_LOCK = ".owner.lock"
_OWN_HELD = []                       # the lock files this process holds open, one per own folder (_own_lock)
_OWN_SWEPT = {"done": False}         # sweep_stale ran in this process (once, before its first own folder)
SWEEP_AGE_S = 3600                   # a folder without a lock file, unchanged this long, is a dead process's


def _own_dir():
    """The default work folder: a fresh one made for this process by tempfile.mkdtemp (random name, mode 700, this user's),
    removed when the process ends. Never a fixed name: a folder another account could make first is a folder it controls.
    The process holds a lock file in it while it lives (_own_lock); before its first one it sweeps away the folders that
    killed processes of this user left (sweep_stale: atexit does not run on a SIGKILL)."""
    if _WORK["own"] is None or not os.path.isdir(_WORK["own"]):
        import atexit
        import shutil
        import tempfile
        if not _OWN_SWEPT["done"]:
            _OWN_SWEPT["done"] = True
            sweep_stale()
        d = tempfile.mkdtemp(prefix=_OWN_PREFIX)
        _own_lock(d)
        _WORK["own"] = d
        atexit.register(shutil.rmtree, d, True)
    return _WORK["own"]


def _own_lock(d):
    """Mark the own folder `d` as this live process's: a lock file in it, held with flock until the process ends (the
    kernel lets go of it however the process ends, a SIGKILL too). Taken under a temporary name and renamed into place,
    so a sweep never finds the lock file unlocked while its process lives. Where there is no flock the folder has no
    lock file, and sweep_stale goes by its age."""
    if os.name != "posix":
        return
    try:
        import fcntl
        tmp = os.path.join(d, _OWN_LOCK + ".tmp")
        fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except (ImportError, OSError):
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.rename(tmp, os.path.join(d, _OWN_LOCK))
    except OSError:
        os.close(fd)
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return
    _OWN_HELD.append(fd)


def sweep_stale(base=None, max_age_s=SWEEP_AGE_S, now=None):
    """Remove the own work folders (_own_dir) that ended processes of THIS user left in the temp folder: atexit does not
    run on a SIGKILL, a crash or an out-of-memory kill (~200 KB each: the child script, the
    font list and cache, the last sanitised drawing).

    Looked at: only the entries directly in `base` (default: the temp folder, tempfile.gettempdir()) named exactly as
    _own_dir names its folders, and of those only plain folders of this user: a link is never followed nor removed, a
    file is left alone, nothing outside `base` is touched. Removed: a folder whose lock file (_own_lock) is free, so its
    process has ended; a folder without a lock file (made before there was one, or where flock is missing) when neither
    it nor its cache / data folder changed for `max_age_s` (default 1 h). Never removed: a folder whose lock is held (a
    live process, this one too), a lock file that is a link, this process's own folder. Only where shutil.rmtree does
    not follow links inside the folder (POSIX); elsewhere nothing is swept. Never raises. -> the number removed."""
    import shutil
    if os.name != "posix" or not getattr(shutil.rmtree, "avoids_symlink_attacks", False):
        return 0
    import fcntl
    import stat
    import tempfile
    import time
    try:
        base = os.path.realpath(base or tempfile.gettempdir())
        me = os.geteuid()
        now = time.time() if now is None else now
        own = os.path.realpath(_WORK["own"]) if _WORK["own"] else None
        with os.scandir(base) as entries:
            names = sorted(e.name for e in entries if _OWN_NAME.match(e.name))
    except OSError:
        return 0
    removed = 0
    for name in names:
        p = os.path.join(base, name)
        fd = None
        try:
            st = os.lstat(p)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != me or p == own:
                continue
            try:
                fd = os.open(os.path.join(p, _OWN_LOCK), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except FileNotFoundError:
                fd = None                    # no lock file: by its age
            if fd is None:
                newest = st.st_mtime
                for sub in ("cache", "data"):
                    try:
                        newest = max(newest, os.lstat(os.path.join(p, sub)).st_mtime)
                    except OSError:
                        pass
                if now - newest < max_age_s:
                    continue
            else:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:              # held: its process lives
                    continue
            st2 = os.lstat(p)                # (the same folder still: not swapped for a link meanwhile)
            if stat.S_ISDIR(st2.st_mode) and st2.st_uid == me and (st2.st_dev, st2.st_ino) == (st.st_dev, st.st_ino):
                shutil.rmtree(p, ignore_errors=True)
                removed += not os.path.lexists(p)
        except OSError:                      # (a lock file that is a link: ELOOP; gone meanwhile; ...) left as it is
            continue
        finally:
            if fd is not None:
                os.close(fd)
    return removed


def _check_private(d):
    """Raise SvgUnavailable unless `d` (a real path) is a folder of this user that no other account can write into.

    The child script, its font list and its font cache live there and are run / read by the rasteriser, so whoever can
    write into the folder chooses what runs. The folder itself must be this user's and mode 700 (no group or other
    access); every folder above it must belong to this user or to root and must not be writable by others unless it has
    the sticky bit (/tmp), so no one can move the folder away and put another in its place. Group write on the folders
    ABOVE is allowed: with the usual private group per user (umask 002) it gives no one else access."""
    if os.name != "posix":
        return                                       # no uid / mode bits to read: mkdtemp's own ACL is all there is
    import stat
    me = os.geteuid()
    st = os.lstat(d)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise SvgUnavailable("the drawing's work folder is not a plain folder")
    if st.st_uid != me:
        raise SvgUnavailable("the drawing's work folder belongs to another account")
    if st.st_mode & 0o077:
        raise SvgUnavailable("the drawing's work folder is open to other accounts (mode %o; it must be 700)"
                             % (st.st_mode & 0o777))
    p = os.path.dirname(d)
    while True:
        st = os.stat(p)
        if st.st_uid not in (0, me):
            raise SvgUnavailable("a folder above the drawing's work folder belongs to another account")
        if st.st_mode & 0o002 and not st.st_mode & stat.S_ISVTX:
            raise SvgUnavailable("a folder above the drawing's work folder is writable by every account")
        up = os.path.dirname(p)
        if up == p:
            return
        p = up


def work_dir(caller_dir=None):
    """The folder the rasteriser's child, its fontconfig file and its caches live in.

    The CALLER may give it (`render_svg(..., work_dir_arg=...)`, `configure(work_dir=...)`): the hosted job and the local
    app each keep their scratch where their own policy says. It is made mode 700 when missing, and it is CHECKED on every
    use (_check_private): a folder other accounts can write into is refused with SvgUnavailable. Without one, a private
    folder of this process's own is used (_own_dir; never a folder inside the app's own tree: a checkout must not grow
    files as a side of drawing). -> the real path, created."""
    d = os.path.realpath(caller_dir or _WORK["dir"] or _own_dir())
    os.makedirs(d, mode=0o700, exist_ok=True)
    _check_private(d)
    for sub in ("cache", "data"):
        os.makedirs(os.path.join(d, sub), mode=0o700, exist_ok=True)
    return d


def configure(work_dir=None, raster_py=None):
    """Point the SVG arm at a caller's scratch folder and (optionally) at the Python that has librsvg.

    Call it once at a job's start: everything the child writes (its script, its font file list, its font cache, its HOME
    and TMPDIR) then stays inside that one folder, which the caller may delete afterwards. A missing folder is made with
    mode 700; one that other accounts can write into is not used (svg_available() then says why)."""
    if work_dir:
        _WORK["dir"] = os.path.realpath(work_dir)
        os.makedirs(_WORK["dir"], mode=0o700, exist_ok=True)
        _AVAIL.clear()
    if raster_py:
        global RASTER_PY
        RASTER_PY = raster_py
        _AVAIL.clear()
    return _WORK["dir"]


def raster_child(work_dir_arg=None):
    """The child script's path, written from _CHILD_SRC when it is missing or out of date. None when it cannot be."""
    try:
        path = os.path.join(work_dir(work_dir_arg), "_letter_spec_raster.py")
        old = open(path, encoding="utf-8").read() if os.path.isfile(path) else None
        if old != _CHILD_SRC:
            tmp = "%s.%d.tmp" % (path, os.getpid())      # two runs at once never see a half-written file
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(_CHILD_SRC)
            os.replace(tmp, path)
    except OSError:
        return None
    return path


def _font_links(d):
    """-> the folder of links to the app's OWN fonts, for fontconfig to scan (see fontconfig_conf: never the app folder).

    One link per font file, so fontconfig sees exactly the app's bundled fonts and writes its `.uuid` marker in the work
    folder. A link needs no privilege; where the filesystem refuses them the app's folder is used as it is, and the marker
    lands there: drawing must work even then."""
    src = fonts.APP_FONTS
    link_dir = os.path.join(d, "fonts")
    if not os.path.isdir(src):
        return link_dir
    try:
        os.makedirs(link_dir, mode=0o700, exist_ok=True)
        have = set(os.listdir(link_dir))
        for f in sorted(os.listdir(src)):
            if f.lower().endswith((".ttf", ".ttc", ".otf")) and f not in have:
                os.symlink(os.path.join(src, f), os.path.join(link_dir, f))
        return link_dir
    except OSError:
        return src


def fontconfig_conf(caller_dir=None):
    """Write the fontconfig file the child draws with, and return its path.

    BUNDLED FONTS ONLY: the system's font config is deliberately NOT included. A drawing may name an app face ("comic") or
    one of the app's own families, and nothing else is resolvable, so what a page shows cannot depend on which fonts the
    machine happens to have (and a name a drawing invents cannot reach a system font). The cache is the work folder's."""
    d = work_dir(caller_dir)
    fams = []
    for name, row in FACES.items():
        want = []
        for key in row[:len(COLS)]:                 # every column's family, so any target language resolves the face
            ent = fonts.FONTS.get(key) if key else None
            if ent and ent[3] not in want:
                want.append(ent[3])
        if want:
            fams.append("<alias binding=\"same\"><family>%s</family><prefer>%s</prefer></alias>"
                        % (name, "".join("<family>%s</family>" % f for f in want)))
    text = ("<?xml version=\"1.0\"?>\n<!DOCTYPE fontconfig SYSTEM \"fonts.dtd\">\n<fontconfig>\n"
            "<dir>%s</dir>\n<cachedir>%s</cachedir>\n%s\n</fontconfig>\n"
            % (_font_links(d), os.path.join(d, "cache"), "\n".join(fams)))
    path = os.path.join(d, "fonts.conf")
    try:
        old = open(path, encoding="utf-8").read() if os.path.isfile(path) else None
        if old != text:
            tmp = "%s.%d.tmp" % (path, os.getpid())
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, path)
    except OSError:
        return None
    return path


_AVAIL = {}


def svg_available(caller_dir=None):
    """Can the SVG arm run here? -> (bool, a plain reason when not). The answer is asked ONCE per process and remembered:
    it starts the system Python (a few hundred ms), and it cannot change while the process lives."""
    key = (os.path.abspath(caller_dir) if caller_dir else "", RASTER_PY)
    if key in _AVAIL:
        return _AVAIL[key]
    _AVAIL[key] = _svg_available_uncached(caller_dir)
    return _AVAIL[key]


def _svg_available_uncached(caller_dir=None):
    if not os.path.isfile(RASTER_PY):
        return False, "the system Python (%s) is not there" % RASTER_PY
    try:
        child = raster_child(caller_dir)
    except SvgUnavailable as e:                      # the work folder is not private (see _check_private)
        return False, str(e)
    if not child:
        return False, "the rasteriser's child script cannot be written"
    try:
        r = subprocess.run([RASTER_PY, "-I", "-c",
                            "import gi;gi.require_version('Rsvg','2.0');from gi.repository import Rsvg;import cairo"],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return False, "could not ask the system Python: %s" % e.__class__.__name__
    if r.returncode != 0:
        return False, "the system Python has no librsvg 2 binding (PyGObject + Rsvg)"
    return True, ""


def sanitize_svg(svg_text):
    """A drawing as bytes, pre-checked: no scripts, no external references, no event handlers. -> bytes (raises SpecError).

    NOT the gate: the gate is svg_safe.sanitise() (the allow-list rebuild), which render_svg() always runs. This is only
    the cheap refusal in front of it, so a drawing that is plainly not one never reaches the parser; its bytes are never
    drawn as they are. Nothing here touches the network."""
    if isinstance(svg_text, (bytes, bytearray)):
        svg_text = bytes(svg_text).decode("utf-8", "replace")
    if not isinstance(svg_text, str) or not svg_text.strip():
        raise SpecError("an SVG drawing is needed (empty)")
    if not _SVG_ROOT.search(svg_text):
        raise SpecError("the answer holds no <svg> element")
    if _SVG_BAD.search(svg_text):
        raise SpecError("the drawing carries a part a lettering never needs (script, external reference or event handler)")
    return svg_text.encode("utf-8")


def _svg_env(d):
    """The child's environment: the app's fonts through fontconfig, HOME / TMPDIR / the font cache inside `d`, nothing
    else. A clean environment, so a drawing cannot lean on anything the caller's shell happens to carry."""
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
           "HOME": d, "XDG_CACHE_HOME": os.path.join(d, "cache"), "TMPDIR": os.path.join(d, "cache"),
           "XDG_DATA_HOME": os.path.join(d, "data"),
           # few threads and few malloc arenas: the draw stays inside its address-space limit, and one drawing does not
           # take every core of a machine other jobs share
           "MALLOC_ARENA_MAX": "2", "RAYON_NUM_THREADS": "2"}
    conf = fontconfig_conf(d)
    if conf:
        env["FONTCONFIG_FILE"] = conf
    return env


def _refusal(rep):
    """svg_safe's report of a refused drawing -> one plain sentence (its status, and its first problem cut short)."""
    first = ""
    for p in list(rep.get("unsafe") or []) + list(rep.get("problems") or []):
        first = " (%s)" % str(p)[:120]
        break
    return "the drawing was refused: %s%s" % (rep.get("status") or "unsafe", first)


def render_svg(svg_text, size, timeout=_SVG_TIMEOUT, work_dir_arg=None):
    """A drawing -> an RGBA image of exactly `size` (w, h). Raises SvgUnavailable / SpecError / RasterError.

    Whatever it is given, what it DRAWS is svg_safe.sanitise()'s rebuild of it, never the given bytes: the pre-check
    (sanitize_svg) refuses the plainly bad, the sanitiser rebuilds the rest from its allow list, and a drawing from which
    the sanitiser had to remove anything unsafe is refused here (SpecError) rather than drawn in part. A drawing that has
    already passed the sanitiser passes again unchanged in what it draws. (render_svg_safe is the lenient way in: it
    draws what is left and reports what was removed.)"""
    ok, why = svg_available(work_dir_arg)
    if not ok:
        raise SvgUnavailable(why)
    w, h = int(size[0]), int(size[1])
    if not (0 < w <= 4096 and 0 < h <= 4096):
        raise SpecError("a drawing is drawn between 1 and 4096 pixels a side")
    sanitize_svg(svg_text)
    from . import svg_safe
    rep = svg_safe.sanitise(svg_text, (w, h))
    if not rep["ok"] or rep["unsafe"]:
        raise SpecError(_refusal(rep))
    return _draw_clean(rep["svg"], (w, h), timeout, work_dir_arg)


def _draw_clean(data, size, timeout, work_dir_arg):
    """svg_safe.sanitise()'s bytes, from the SAME call -> the RGBA image. Private: its only callers are render_svg and
    render_svg_safe, each right after the sanitiser, so no bytes reach the rasteriser that the sanitiser did not write."""
    w, h = size
    d = work_dir(work_dir_arg)
    child = raster_child(d)
    if not child:
        raise RasterError("the rasteriser's child script cannot be written")
    try:
        r = subprocess.run([RASTER_PY, "-I", child, str(w), str(h), str(_CHILD_MEM_MB), str(_CHILD_CPU_S),
                            str(_CHILD_FILE_MB)], input=data, capture_output=True,
                           timeout=timeout, env=_svg_env(d), cwd=d)
    except subprocess.TimeoutExpired:
        raise RasterError("the draw took longer than %d s" % timeout)
    except OSError as e:
        raise RasterError("the rasteriser could not start (%s)" % e.__class__.__name__)
    if r.returncode != 0 or not r.stdout:
        # The child's own words are NEVER carried: a message from a failed draw is a plain sentence here, and the
        # stderr is neither logged nor put in the exception (it can quote the drawing, and a caller may log exceptions).
        raise RasterError("the drawing could not be rasterised")
    try:
        im = Image.open(io.BytesIO(r.stdout))
        im.load()
    except Exception:
        raise RasterError("the rasteriser's output is not a picture")
    if im.size != (w, h):
        raise RasterError("the rasteriser drew the wrong size")
    return im.convert("RGBA")


def render_svg_safe(answer, size, work_dir_arg=None, timeout=_SVG_TIMEOUT):
    """An UNTRUSTED SVG answer -> (RGBA layer, report). The whole SVG arm in one call: svg_safe's allow-list rebuild, then
    the draw. The report is svg_safe's own (ok / status / problems / unsafe / stats), plus "drawn" when it drew.

    This is the lenient way in for an agent's drawing (unsafe parts removed, the rest drawn, both reported); render_svg()
    is the strict one (any unsafe part refuses the whole drawing). Both draw only the sanitiser's own bytes."""
    from . import svg_safe
    rep = svg_safe.sanitise(answer, size)
    rep["drawn"] = False
    if not rep["ok"]:
        return None, rep
    try:
        ok, why = svg_available(work_dir_arg)
        if not ok:
            raise SvgUnavailable(why)
        w, h = int(size[0]), int(size[1])
        if not (0 < w <= 4096 and 0 < h <= 4096):
            raise SpecError("a drawing is drawn between 1 and 4096 pixels a side")
        layer = _draw_clean(rep["svg"], (w, h), timeout, work_dir_arg)
    except (SvgUnavailable, RasterError, SpecError) as e:
        rep["ok"] = False
        rep["status"] = "draw_failed"
        rep["problems"] = list(rep["problems"]) + [str(e)]
        return None, rep
    rep["drawn"] = True
    return layer, rep


def render_svg_layer(svg_text, frame, work_dir_arg=None):
    """A drawing -> (RGBA layer the size of the frame's crop, log), through render_svg (sanitised again, strict)."""
    (w, h), _s = _frame_of(frame)
    layer = render_svg(svg_text, (w, h), work_dir_arg=work_dir_arg)
    return layer, {"placed": "svg", "size": [w, h]}


# ---------------------------------------------------------------- the look of a drawing (the harness's look.py)
def ink_mask(img, clean, box=None, margin=6):
    """The pixels where `img` differs from `clean` (max channel difference > 40), inside `box` (+ margin) when given."""
    a = np.asarray(img.convert("RGB")).astype(np.int16)
    c = np.asarray(clean.convert("RGB")).astype(np.int16)
    m = np.abs(a - c).max(axis=2) > 40
    if box is not None:
        keep = np.zeros_like(m)
        keep[max(0, int(box[1]) - margin):int(round(box[3])) + margin,
             max(0, int(box[0]) - margin):int(round(box[2])) + margin] = True
        m &= keep
    return m, a


def describe(img, clean, box=None, margin=6):
    """One lettering as numbers: ink_px, bbox, colour, edge_colour, angle, height, tall, wide, stroke (None: not readable).

    This is the review step's measuring stick: what the line looks like against the original, so an agent (or the app)
    can compare its own drawing with the erased page. `box` = the line's box in picture pixels (None = the whole crop)."""
    m, a = ink_mask(img, clean, box, margin)
    return describe_mask(m, a)


def describe_mask(m, a):
    """The look of the ink `m` (bool array) of a picture `a` (RGB array) as numbers (None where it cannot be taken).

    Split out of describe() so a caller that already has a mask (original() after a spoiled erase, a drawn layer's own
    alpha) measures it the same way, without taking the difference against an erased page twice."""
    m = np.asarray(m, bool)
    n = int(m.sum())
    d = {"ink_px": n, "bbox": None, "colour": None, "edge_colour": None, "angle": None, "height": None, "tall": None,
         "wide": None, "stroke": None}
    if n < 12:
        return d
    ys, xs = np.nonzero(m)
    d["bbox"] = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    core = _erode(m)
    if core.sum() < 8:
        core = m
    d["colour"] = [int(v) for v in np.median(a[core], axis=0)]
    ring = m & ~_erode(m)
    if ring.sum() >= 8:
        d["edge_colour"] = [int(v) for v in np.median(a[ring], axis=0)]
    pts = np.stack([xs, ys], 1).astype(float)
    pts -= pts.mean(axis=0)
    w, v = np.linalg.eigh(np.cov(pts.T))
    if w[0] > 0 and w[1] / max(w[0], 1e-6) > 4.0:                 # clearly longer one way: the main axis means something
        ang = float(np.degrees(np.arctan2(v[1, 1], v[0, 1])))
        d["angle"] = round(((ang + 90.0) % 180.0) - 90.0, 1)
    big = _blobs(m)
    hs = [b[0][1] - b[0][0] for b in big]
    if hs:
        d["height"] = float(np.median(hs))
        d["tall"] = float(np.percentile(hs, 90))                  # a whole letter (a median blob may be half a syllable)
        d["wide"] = float(np.percentile([b[1][1] - b[1][0] for b in big], 90))
    d["stroke"] = round(float(4.0 * _edt(m)[m].mean()), 2)
    d["stacked"] = stacked_size(m)
    return d


def _erode(mask):
    """One step of binary erosion (a 4-neighbour kernel): the ring of ink is mask & ~_erode(mask)."""
    m = np.asarray(mask, bool)
    out = m.copy()
    out[1:, :] &= m[:-1, :]
    out[:-1, :] &= m[1:, :]
    out[:, 1:] &= m[:, :-1]
    out[:, :-1] &= m[:, 1:]
    out[0, :] = out[-1, :] = False
    out[:, 0] = out[:, -1] = False
    return out


def _label(mask):
    """Connected components of a bool mask, 4-CONNECTED (like scipy.ndimage.label's default, which the harness used:
    two ink pixels touching only at a corner are two pieces, as they are in the harness's numbers). -> (labels, n).

    cv2 is a worker dependency already (detect.py, inpaint.py, paddle_ocr.py, typeset.py use it), so the labelling and
    the distance below use it: a whole page's ink is thousands of letters and a Python loop would crawl."""
    import cv2
    m = np.asarray(mask, bool).astype(np.uint8)
    n, labels = cv2.connectedComponents(m, connectivity=4)
    return labels.astype(np.int32), max(0, n - 1)


def _blobs(mask, floor=0.002, least=6):
    """The bounding boxes ((y0, y1), (x0, x1)) of the pieces of ink worth measuring (>= max(least, floor x the ink))."""
    labels, n = _label(mask)
    if n <= 0:
        return []
    total = int(np.count_nonzero(mask))
    ids, counts = np.unique(labels[labels > 0], return_counts=True)
    keep = [int(i) for i, c in zip(ids, counts) if c >= max(least, floor * total)]
    if not keep:
        return []
    # one pass per kept label, over that label's own bounding rectangle only (not the whole page per label)
    out = []
    for i in keep:
        ys, xs = np.nonzero(labels == i)
        out.append(((int(ys.min()), int(ys.max()) + 1), (int(xs.min()), int(xs.max()) + 1)))
    return out


def _edt(mask):
    """The distance of each ink pixel to the nearest non-ink pixel (cv2's PRECISE euclidean transform): a stroke's half
    width is its mean, so 4 x that is the thickness describe() reports. DIST_MASK_PRECISE, not the 5 x 5 approximation,
    so the thickness the review step reads is the harness's own number and not a rounded one."""
    import cv2
    m = np.asarray(mask, bool).astype(np.uint8)
    return cv2.distanceTransform(m, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def letter_size(d, vertical=False):
    """The size of one full letter from describe()'s numbers: a line's letters by height, stacked ones by width."""
    return (d.get("wide") if vertical else d.get("tall"))


# ---------------------------------------------------------------- the measures the review step needs (was look.py)
# These three are the parts of the harness's look.py that were NOT in this module before: they measure a STACKED
# lettering's letter size, the turn that lays a slanted line flat, and the ORIGINAL's look taken from the source page
# against the erased one. The agent's facts wrap them; they are here so the drawing and its measuring stick are
# one module (the numbers a spec is checked with cannot come from a different copy of the code than the one that drew).
def _runs(v):
    """The (start, end) runs of True in a 1-D bool sequence."""
    out, start = [], None
    for i, x in enumerate(list(v) + [False]):
        if x and start is None:
            start = i
        elif not x and start is not None:
            out.append((start, i))
            start = None
    return out


def stacked_size(mask):
    """The width of one letter of STACKED lettering, read letter by letter. -> px, or None when no band counts.

    The blob measure (`wide`) takes a piece of ink for a letter; where a letter is made of separate strokes (Hangul
    ssang-giyeok + i, the strokes of a kana) that is only PART of a letter. Stacked letters stand one under the other
    with a little room between them, so here a letter = a band of rows with ink between empty rows, over the whole width
    (not split sideways). A band counts as ONE letter only when it is about as wide as high (0.6 - 1.7: two columns side
    by side are wider) and not several letters run together (its height at most 1.35 x its tallest piece of ink); of
    those, the ones at least half the biggest; the size = the 90th percentile of their widths. Specks are left out.
    None when no band counts (letters that touch, columns that touch)."""
    m = np.asarray(mask, bool)
    n = int(m.sum())
    if n < 12:
        return None
    labels, count = _label(m)
    if count <= 0:
        return None
    objs = _blob_boxes(labels, count)
    floor = max(6, 0.002 * n)
    counts = np.bincount(labels.ravel(), minlength=count + 1)
    keep = np.zeros(count + 1, bool)
    for i in range(1, count + 1):
        if objs[i] is not None and counts[i] >= floor:
            keep[i] = True
    a = keep[labels]
    cand = []
    for y0, y1 in _runs(a.any(axis=1)):
        band = a[y0:y1]
        xs = np.nonzero(band.any(axis=0))[0]
        if len(xs) == 0:
            continue
        w, h = int(xs.max() - xs.min() + 1), y1 - y0
        if h <= 0 or not 0.6 <= w / float(h) <= 1.7:
            continue
        ids = [int(i) for i in np.unique(labels[y0:y1][band]) if i]
        tallest = max((objs[i][0][1] - objs[i][0][0] for i in ids if objs[i] is not None), default=0)
        if tallest and h <= 1.35 * tallest:
            cand.append((w, h))
    if not cand:
        return None
    big = max(max(w, h) for w, h in cand)
    return float(np.percentile([w for w, h in cand if max(w, h) >= 0.5 * big], 90))


def _blob_boxes(labels, count):
    """-> a list indexed by label (0 unused) of ((y0, y1), (x0, x1)), or None where a label has no ink."""
    out = [None] * (count + 1)
    if count <= 0:
        return out
    ys, xs = np.nonzero(labels)   # (one pass over the picture, however many pieces it has)
    ids = labels[ys, xs]
    top, left = np.full(count + 1, labels.shape[0]), np.full(count + 1, labels.shape[1])
    low, right = np.full(count + 1, -1), np.full(count + 1, -1)
    np.minimum.at(top, ids, ys)
    np.minimum.at(left, ids, xs)
    np.maximum.at(low, ids, ys)
    np.maximum.at(right, ids, xs)
    for i in range(1, count + 1):
        if low[i] >= 0:
            out[i] = ((int(top[i]), int(low[i]) + 1), (int(left[i]), int(right[i]) + 1))
    return out


def level_angle(alpha):
    """The turn (degrees, as PIL's Image.rotate() counts them) that lays a slanted lettering's lines FLAT.

    The one with the sharpest row profile, searched from -45 to 45: a line of letters lying level puts much ink in a few
    rows, a slanted one smears it over many. `alpha` is a PIL "L" picture cropped to the ink. 0.0 = leave it as it is
    (also when no turn is clearly better than none)."""
    if alpha is None or alpha.size[0] < 2 or alpha.size[1] < 2:
        return 0.0

    def sharp(t):
        rows = (np.asarray(alpha.rotate(t, resample=Image.BILINEAR, expand=True)) > 96).sum(axis=1).astype(float)
        return float((rows ** 2).sum())

    try:
        base = sharp(0)
        best = max(range(-45, 46, 3), key=sharp)
        best = max(range(best - 2, best + 3), key=sharp)
        return float(best) if abs(best) >= 3 and sharp(best) > 1.05 * base else 0.0
    except (ValueError, OSError):
        return 0.0


def _otsu(values):
    """The brightness that splits `values` (0 - 255) into two classes best."""
    hist = np.bincount(np.clip(values, 0, 255).astype(int), minlength=256).astype(float)
    total, levels = hist.sum(), np.arange(256)
    w0 = np.cumsum(hist)
    m0 = np.cumsum(hist * levels)
    w1 = total - w0
    with np.errstate(divide="ignore", invalid="ignore"):
        between = w0 * w1 * (m0 / w0 - (m0[-1] - m0) / w1) ** 2
    return int(np.nanargmax(between[:-1]))


def original(src, clean, box, region=None, margin=6):
    """The ORIGINAL lettering's look, taken from the source page against the erased one. -> (describe, mask, how).

    Normally the letters are what the erasing removed (source against erased frame, inside the line's box): "erased".
    A spoiled erase is caught with the unit's erase `region` (a bool array from the app's text mask; None = no check):
    when the erasing repainted the SURFACE (a light patch over a dark band, whose light letters then no longer differ
    from the patch), what it "removed" has the colour of the region's ground, and the letters are still there on both
    pages. The letters are then taken from the source alone: the minority brightness class inside the region ("source").

    `src` / `clean`: the source page crop and the erased crop (PIL pictures, the same size); `box`: the line's box in
    crop pixels, or None for the whole crop; `region`: the erase's own mask (bool, crop size) or None."""
    m, a = ink_mask(src, clean, box, margin)
    d = describe_mask(m, a)
    if region is None or d["colour"] is None:
        return d, m, "erased"
    region = np.asarray(region, bool)
    if region.shape != m.shape:
        return d, m, "erased"
    win = np.ones_like(m)
    if box is not None:
        win[:] = False
        win[max(0, int(box[1]) - margin):int(round(box[3])) + margin,
            max(0, int(box[0]) - margin):int(round(box[2])) + margin] = True
    rg = region & win
    n = int(rg.sum())
    if n < 50 or (m & rg).sum() >= 0.6 * n:          # a letter-shaped region: it IS the letters themselves
        return d, m, "erased"
    # The cut is chosen on WHOLE brightnesses (the histogram's bins) and the split must use the same whole numbers:
    # splitting the float brightness put a flat band at 53.33 into bin 53 (= the cut) and then into the LIGHT class, so
    # one class came out empty and the branch gave up. With the same numbers on both sides, a band at 53.00 and one at
    # 53.33 give the same answer (the harness had this bug too: it is fixed here, not ported).
    lum = a.mean(axis=2)
    li = np.clip(lum, 0, 255).astype(int)
    cut = _otsu(li[rg])
    hi, lo = rg & (li > cut), rg & (li <= cut)
    few, many = (hi, lo) if hi.sum() <= lo.sum() else (lo, hi)
    if few.sum() < 12:
        return d, m, "erased"
    # A spoiled erase changed the ground (at least half of it) and left the letters (they changed less than half as much).
    # Without that the letters were erased: white letters with a dark edge have a middle colour that can lie near the
    # ground's, and reading them from the source dropped their edge with the ground.
    gone_few, gone_many = (m & few).sum() / few.sum(), (m & many).sum() / many.sum()
    if gone_many < 0.5 or gone_few >= 0.5 * gone_many:
        return d, m, "erased"
    seen = np.array(d["colour"], float)
    to_few = float(np.linalg.norm(seen - np.median(a[few], axis=0)))
    to_many = float(np.linalg.norm(seen - np.median(a[many], axis=0)))
    if to_many < to_few:                             # the "letters" have the ground's colour: they are the ground
        d2 = describe_mask(few, a)
        if d2["colour"] is not None:
            return d2, few, "source"
    return d, m, "erased"
