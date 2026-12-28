# SPDX-License-Identifier: AGPL-3.0-only
"""line_looks: one line's OWN lettering, stored as `look` in the line's unit of trans/<page>.json — checked, drawn,
measured.

The user's AI agent may letter a line itself (MCP `letter_lines`), and later this app's writing model may too
(`by: "model"`). It says WHAT to write and HOW: a JSON spec (face or font, letter height, colour, outline,
place, turn, perspective, bend, vertical) or, where a spec cannot express it, an SVG. This module is the one place where
such a lettering is checked and stored, and where the letterer (worker/typeset.py) draws it; the drawing itself is
worker/letter_spec.py's (one renderer for every caller). Nothing here calls a model or the network.

The stored record (DESIGN_37 §2):

    "look": {"v": 1, "by": "agent" | "model" | "user", "for": <the translation it letters>, "t": <seconds>,
             "off"?: [dx, dy],                         # a move applied later (the page's frame drag), page px
             "spec": {...}                             # EITHER the checked spec (every field filled, page px) ...
             "svg": "<svg ...>", "region": [x0, y0, x1, y1]   # ... OR the sanitised SVG and the page rectangle it fills
             "default": true}                          # ... OR "this app's letterer, chosen for this line by `by`"

A look is used only while the line's translation is still `for` (`state`): a writer that changes a translation (Apply,
find and replace, a name change, translate again, a script import) needs to know nothing about looks; a stale one is
simply not drawn, and the line gets this app's lettering.

Geometry is in PAGE pixels. letter_spec works in the pixels of a frame; `draw` hands it a frame of scale 1 over just the
region the lettering needs, so a spec costs a small canvas wherever it is on a long webtoon strip.

The text rule (§2.3): what a lettering writes must be the line's translation — the spec's `lines` joined, or the SVG's
text — compared after Unicode width folding (NFKC) and case folding; whitespace removed for Japanese and Chinese, else
collapsed (a line break = a space, or no space where the translation has none); a hyphen at a line end that the
translation does not have, and soft hyphens, are dropped. So a look can never print something its stored translation
does not say, and a later change of the translation makes it stale.
"""
import json
import math
import re
import time
import unicodedata

from . import langs

V = 1
SPEC_BYTES = 4096            # one spec, as compact JSON (UTF-8)
SVG_BYTES = 24 * 1024        # one SVG as sent
SVG_STORED = 48 * 1024       # ... and as stored (the sanitiser can grow it a little: a textPath set letter by letter)
PAGE_BYTES = 256 * 1024      # all looks of one page (each history snapshot holds them: 30 x this at most)
CALL_BYTES = 200 * 1024      # one call's arguments (the relay's body limit is 256 KiB)
HEIGHT = (6.0, 400.0)        # letter_height_px
OUTLINE_MAX = 40.0           # outline.width_px
WHOLE_MAX = 1.4              # original_facts: a letter is at most this x the line's rough letter size
FILL_ON_RIM = 0.5            # original_facts: an outlined letter's fill lies inside its outline; a colour group with more
                             # than this share of its pixels on the ink's rim (next to the ground) is a soft edge, not a fill
SHADOW_MAX = 40.0            # |shadow.dx|, |shadow.dy|
TRACKING = (-0.2, 1.0)       # x the letter height
BEND = (-1.0, 1.0)
ANGLE = (-180.0, 180.0)
WEIGHT = (1, 4)
MAX_LINES = 12
LINE_MAX = 200
SVG_SIDE = (12, 2048)        # the SVG's region, page px a side
SVG_AREA = 4_000_000         # ... and its area
WHO = ("agent", "model", "user")
SPEC_KEYS = ("face", "font", "weight", "italic", "letter_height_px", "lines", "writing", "center", "angle_deg", "quad",
             "bend", "align", "fill", "outline", "shadow", "tracking")
SPEC_DROPPED = ("plan", "case", "lang")     # taken and not stored: the agent's working, capitals (applied), the language
ALIGNS = ("left", "center", "right")
WRITINGS = ("horizontal", "vertical")
NO_SPACE = ("ja", "zh-hans", "zh-hant")     # written without spaces: whitespace is not compared
_SVG_NS = "http://www.w3.org/2000/svg"
_CTRL = re.compile(r"[\x00-\x1f\x7f]")


class Refused(ValueError):
    """A lettering that cannot be taken, with a plain sentence the agent can act on. `code`: "bad_arguments" (fix the
    lettering) or "not_available" (this kind of lettering cannot be drawn here: use a spec)."""

    def __init__(self, msg, code="bad_arguments"):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------- the stored record
def tr_of(e):
    """The translation of one trans unit: key "tr", or the older "ko" (the same rule as translate.tr_of)."""
    e = e or {}
    return e.get("tr", e.get("ko", "")) or ""


def kind(look):
    """-> "spec" | "svg" | "default" | None: what a stored look holds (None: not a look this version can use)."""
    if not isinstance(look, dict):
        return None
    if look.get("default") is True:
        return "default"
    if isinstance(look.get("spec"), dict):
        return "spec"
    if isinstance(look.get("svg"), str) and _region(look.get("region")) is not None:
        return "svg"
    return None


def state(unit):
    """A line's lettering as the counts and the page see it: "agent" (its own lettering, fresh), "app_by_agent" (this
    app's letterer chosen for it, fresh), "stale" (a look made for another text: this app letters it), None (no look).
    Fresh = the look's `for` is the line's translation now (who.look_fresh is the same rule); one this app planned whose `for`
    was emptied (letter_write.new_text) never is, a line without words included."""
    look = (unit or {}).get("look")
    k = kind(look)
    if k is None:
        return None
    if look.get("for") != tr_of(unit) or not look.get("for") and look.get("by") == "model":
        return "stale"
    return "app_by_agent" if k == "default" else "agent"


def public(unit):
    """The stored look as the project detail gives it (no SVG text: its size only, so a page of drawings does not make
    every detail answer large) -> dict or None."""
    look = (unit or {}).get("look")
    k = kind(look)
    if k is None:
        return None
    out = {"state": state(unit), "by": look.get("by"), "t": look.get("t")}
    if look.get("off"):
        out["off"] = look["off"]
    if k == "spec":
        out["spec"] = look["spec"]
    elif k == "svg":
        out["svg_bytes"] = len(look["svg"].encode("utf-8"))
        out["region"] = look["region"]
    else:
        out["default"] = True
    return out


def sent(unit):
    """The line's look in the form the hosted "Undo this change" sends it back in (web/marks_cloud.js lookBack; restore()
    makes the record of it again): None = none, or a stale one (not drawn: the line is lettered the same without it);
    False = an SVG look, which cannot be sent."""
    look = (unit or {}).get("look")
    k = kind(look)
    if k is None or state(unit) == "stale":
        return None
    if k == "svg":
        return False
    rec = {"by": look.get("by"), "t": look.get("t")}
    if k == "default":
        return {"restore": {**rec, "default": True}}
    if any(look.get("off") or ()):
        rec["off"] = list(look["off"])
    return {"restore": {**rec, "spec": look["spec"]}}


def size_of(look):
    """Bytes of a look as stored (compact JSON)."""
    return len(json.dumps(look, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def page_bytes(units):
    """Bytes of all looks of one page's units (dict id -> unit)."""
    return sum(size_of(e["look"]) for e in (units or {}).values() if isinstance(e, dict) and isinstance(e.get("look"), dict))


def letters_font(own, rep, offered):
    """The font a line's letters stand in: its key, or "" = the project's. `rep` = the line's report (out/<page>_fit.json),
    `own` = the font the line has stored, `offered` = the target language's fonts.

    The report names the font when it is not the project's: the line's own, or one that has all its characters. A line whose
    own font lacks one of them and which went into the project's has only `font_fallback` there, one lettered by numbers
    (a spec) in the project's font nothing: the stored font is not asked there. No report: the stored font."""
    rep = rep if isinstance(rep, dict) else {}
    if rep.get("font"):
        return rep["font"]
    return own if own in offered and not rep.get("font_fallback") and rep.get("look") != "spec" else ""


def shifted(look, dx, dy):
    """The look moved by (dx, dy) page px (the page's frame drag of an agent line): `off` += the move."""
    out = dict(look)
    ox, oy = _off(look)
    out["off"] = [int(round(ox + dx)), int(round(oy + dy))]
    if out["off"] == [0, 0]:
        out.pop("off")
    return out


def sized(spec, by, W, H):
    """The spec's lettering `by` times as large, about its own middle: letter height, outline, shadow and corners (turn,
    bend and spacing are shares of these). -> (spec, the factor used): `by`, or less of a change where a length would leave
    its range or a corner the page (the lettering keeps its shape). A `center` beside four corners is not used for drawing
    and can lie anywhere: it stays as it is (moved with them it could leave the page, and check_spec would not take it)."""
    out, sh, q = dict(spec), spec.get("shadow"), spec.get("quad")
    lens = [(spec["letter_height_px"], HEIGHT[1])]
    if spec.get("outline"):
        lens.append((spec["outline"]["width_px"], OUTLINE_MAX))
    if sh:
        lens += [(abs(sh["dx"]), SHADOW_MAX), (abs(sh["dy"]), SHADOW_MAX)]
    if q:
        mid = [sum(p[i] for p in q) / 4.0 for i in (0, 1)]
        for p in q:
            for v, m, most in zip(p, mid, (W, H)):
                lens.append((v - m, most - m) if v > m else (m - v, m))   # (from the middle to the corner, to the page's edge)
    by = min([by] + [max(1.0, most / v) for v, most in lens if v > 0])
    by = max(by, min(1.0, HEIGHT[0] / spec["letter_height_px"]))
    out["letter_height_px"] = spec["letter_height_px"] * by
    if spec.get("outline"):
        out["outline"] = dict(spec["outline"], width_px=spec["outline"]["width_px"] * by)
    if sh:
        out["shadow"] = dict(sh, dx=sh["dx"] * by, dy=sh["dy"] * by)
    if q:
        out["quad"] = [[m + (v - m) * by for v, m in zip(p, mid)] for p in q]
    return out, by


def _off(look):
    o = (look or {}).get("off")
    if isinstance(o, (list, tuple)) and len(o) == 2 and all(_finite(v) for v in o):
        return float(o[0]), float(o[1])
    return 0.0, 0.0


def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _region(r):
    if isinstance(r, (list, tuple)) and len(r) == 4 and all(_finite(v) for v in r) and r[0] < r[2] and r[1] < r[3]:
        return [int(v) for v in r]
    return None


# ---------------------------------------------------------------- the text rule
def _fold(s):
    return unicodedata.normalize("NFKC", str(s or "")).replace("­", "").casefold()


def text_matches(lines, text, dst):
    """Does a lettering write exactly the translation `text`? `lines` = its lines (a spec's `lines`, or the SVG's text
    pieces in document order). See the module text for the rule."""
    parts = [ln for ln in (lines or []) if isinstance(ln, str) and _fold(ln).strip()]
    if not parts:
        return False
    if dst in NO_SPACE:
        return re.sub(r"\s+", "", "".join(_fold(p) for p in parts)) == re.sub(r"\s+", "", _fold(text))
    t = " ".join(_fold(text).split())
    pos = 0
    for i, raw in enumerate(parts):
        ln = " ".join(_fold(raw).split())
        if i == len(parts) - 1:
            return t[pos:] == ln
        if t.startswith(ln, pos):                                  # as written (a hyphen of the translation kept)
            pos += len(ln)
        elif ln.endswith("-") and t.startswith(ln[:-1], pos):      # a hyphen at the line end the translation does not have
            pos += len(ln) - 1
            if t.startswith(" ", pos):                             # ... only inside a word: a hyphen for a space is wrong
                return False
            continue
        else:
            return False
        if t.startswith(" ", pos):                                 # the break was a space (or it breaks inside a word)
            pos += 1
    return False


def _mismatch(written, text):
    return Refused("the lettering does not write the line's translation (it writes %r; the translation is %r): letter "
                   "the translation as it is, or send the new translation with the lettering (the same step)"
                   % (written[:300], str(text)[:300]))


# ---------------------------------------------------------------- the spec
def _number(raw, name, lo, hi, default, clamps, required=False, whole=False, where="spec"):
    v = raw.get(name) if isinstance(raw, dict) else None
    if v is None:
        if required:
            raise Refused("%s.%s is needed (a number from %g to %g)" % (where, name, lo, hi))
        return default
    if isinstance(v, str):                       # "40px", "30 deg": a number with its unit, as a model may write it
        try:
            v = float(re.sub(r"\s*(px|deg|°)$", "", v.strip()))
        except ValueError:
            pass
    if not _finite(v):
        raise Refused("%s.%s: a number from %g to %g" % (where, name, lo, hi))
    f = float(v)
    if f < lo or f > hi:
        g = min(hi, max(lo, f))
        clamps.append("%s: %g is outside %g .. %g, set to %g" % (name, f, lo, hi, g))
        f = g
    return int(round(f)) if whole else round(f, 2)


def _point(v, name, W, H, clamps):
    if isinstance(v, dict):
        v = [v.get("x"), v.get("y")]
    if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(_finite(c) for c in v)):
        raise Refused("spec.%s: [x, y] in page pixels" % name)
    x, y = float(v[0]), float(v[1])
    cx, cy = min(float(W), max(0.0, x)), min(float(H), max(0.0, y))
    if (cx, cy) != (x, y):
        clamps.append("%s: [%g, %g] is outside the page (%d x %d), set to [%g, %g]" % (name, x, y, W, H, cx, cy))
    return [round(cx, 1), round(cy, 1)]


def _colour(v, name, default, clamps):
    from .worker import spec_gate
    return spec_gate.colour(v, default, clamps, name)


def check_spec(raw, W, H, dst, text):
    """An agent's spec for one line of a W x H page (page px), the project's target language `dst`, the line's
    translation `text` -> (the spec to store: every field filled, numbers clamped; the clamps as sentences).
    Raises Refused (unknown field, a wrong type, a face / font / writing the target cannot take, the text rule, size)."""
    from .worker import letter_spec
    if not isinstance(raw, dict):
        raise Refused("lettering.spec: a JSON object (the fields: %s)" % ", ".join(SPEC_KEYS))
    try:
        n = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError):
        raise Refused("lettering.spec: plain JSON values only") from None
    if n > SPEC_BYTES:
        raise Refused("lettering.spec is %d bytes, more than the %d allowed" % (n, SPEC_BYTES))
    unknown = sorted(k for k in raw if k not in SPEC_KEYS and k not in SPEC_DROPPED)
    if unknown:
        raise Refused("lettering.spec: unknown field %s (the fields: %s)" % (", ".join(map(repr, unknown[:5])),
                                                                         ", ".join(SPEC_KEYS)))
    clamps = []
    T = langs.target(dst)
    face = raw.get("face", "comic")
    canon = letter_spec.canon_face(face) if isinstance(face, str) else None
    if canon is None:
        raise Refused("spec.face %r is not one of %s" % (face, ", ".join(letter_spec.NAMES)))
    font = raw.get("font")
    if font is not None and (not isinstance(font, str) or font not in T.fonts):
        # (a font of another language has no letters of this one: say whose it is, so the refusal is not read as a
        # mistake of the app's; e.g. hand_bold, a Korean font, on a Japanese project)
        of = [langs.NAMES.get(c, c) for c in langs.LANGS if isinstance(font, str) and font in langs.target(c).fonts]
        whose = (", " + font + " is a font for " + (" / ".join(of) if len(of) <= 3 else " / ".join(of[:3]) + " and more")
                 + ", without the letters " + langs.NAMES.get(dst, dst) + " needs") if of else ""
        raise Refused("spec.font %r is not a font of this project's language (%s)%s: one of %s"
                      % (font, langs.NAMES.get(dst, dst), whose, ", ".join(T.fonts)))
    italic = raw.get("italic", False)
    if not isinstance(italic, bool):
        raise Refused("spec.italic: true or false")
    lines = raw.get("lines")
    if not isinstance(lines, list) or not lines or not all(isinstance(x, str) for x in lines):
        raise Refused("spec.lines is needed: a list of 1 to %d strings (the translation as drawn, one entry per line; "
                      "vertical: one per column, right to left)" % MAX_LINES)
    if len(lines) > MAX_LINES:
        raise Refused("spec.lines has %d lines, more than the %d allowed" % (len(lines), MAX_LINES))
    if any(len(x) > LINE_MAX for x in lines):
        raise Refused("spec.lines: a line is longer than %d characters" % LINE_MAX)
    if any(_CTRL.search(x) for x in lines):
        raise Refused("spec.lines: plain text, no control characters (one entry per line instead of a line break)")
    case = raw.get("case", "as_is")
    if case not in ("as_is", "upper"):
        raise Refused("spec.case: as_is or upper")
    if case == "upper":
        lines = [x.upper() for x in lines]
    if raw.get("lang") is not None and raw.get("lang") != dst:
        clamps.append("lang: the project's target language (%s) is used" % dst)
    writing = raw.get("writing", "horizontal")
    if writing not in WRITINGS:
        raise Refused("spec.writing: horizontal or vertical")
    if writing == "vertical" and not ("auto" in T.directions or "vertical" in T.directions):
        raise Refused("spec.writing: %s is lettered horizontally only" % langs.NAMES.get(dst, dst))
    align = raw.get("align", "center")
    if align not in ALIGNS:
        raise Refused("spec.align: left, center or right")
    quad = raw.get("quad")
    if quad is not None:
        if not isinstance(quad, list) or len(quad) != 4:
            raise Refused("spec.quad: null or four [x, y] corners in reading order (top left, top right, bottom right, "
                          "bottom left), page pixels")
        quad = [_point(p, "quad[%d]" % i, W, H, clamps) for i, p in enumerate(quad)]
        area = 0.5 * abs(sum(quad[i][0] * quad[(i + 1) % 4][1] - quad[(i + 1) % 4][0] * quad[i][1] for i in range(4)))
        if area < 64:
            raise Refused("spec.quad: the corners enclose almost nothing (%g px²) inside the page" % area)
    if raw.get("center") is not None:
        center = _point(raw.get("center"), "center", W, H, clamps)
    elif quad is not None:
        center = [round(sum(p[0] for p in quad) / 4.0, 1), round(sum(p[1] for p in quad) / 4.0, 1)]
    else:
        raise Refused("spec.center is needed without quad: [x, y], the middle of the lettering in page pixels")
    outline = raw.get("outline")
    if outline not in (None, False):
        if not isinstance(outline, dict) or any(k not in ("color", "colour", "width_px") for k in outline):
            raise Refused("spec.outline: null or {\"color\": \"#rrggbb\", \"width_px\": 0-%g}" % OUTLINE_MAX)
        w = _number(outline, "width_px", 0.0, OUTLINE_MAX, 0.0, clamps, where="spec.outline")
        outline = {"color": _colour(outline.get("color", outline.get("colour")), "outline.color", "#ffffff", clamps),
                   "width_px": w} if w > 0 else None
    else:
        outline = None
    shadow = raw.get("shadow")
    if shadow not in (None, False):
        if not isinstance(shadow, dict) or any(k not in ("color", "colour", "dx", "dy") for k in shadow):
            raise Refused("spec.shadow: null or {\"color\": \"#rrggbb\", \"dx\": n, \"dy\": n} (-%g .. %g)"
                          % (SHADOW_MAX, SHADOW_MAX))
        shadow = {"color": _colour(shadow.get("color", shadow.get("colour")), "shadow.color", "#000000", clamps),
                  "dx": _number(shadow, "dx", -SHADOW_MAX, SHADOW_MAX, 2.0, clamps, where="spec.shadow"),
                  "dy": _number(shadow, "dy", -SHADOW_MAX, SHADOW_MAX, 2.0, clamps, where="spec.shadow")}
    else:
        shadow = None
    spec = {"face": canon,
            "weight": _number(raw, "weight", WEIGHT[0], WEIGHT[1], 3, clamps, whole=True),
            "italic": italic,
            "letter_height_px": _number(raw, "letter_height_px", HEIGHT[0], HEIGHT[1], None, clamps, required=True),
            "lines": lines,
            "writing": writing,
            "center": center,
            "angle_deg": _number(raw, "angle_deg", ANGLE[0], ANGLE[1], 0.0, clamps),
            "quad": quad,
            "bend": _number(raw, "bend", BEND[0], BEND[1], 0.0, clamps),
            "align": align,
            "fill": _colour(raw.get("fill"), "fill", "#000000", clamps),
            "outline": outline,
            "shadow": shadow,
            "tracking": _number(raw, "tracking", TRACKING[0], TRACKING[1], 0.0, clamps)}
    if font is not None:
        spec["font"] = font
    if not text_matches(lines, text, dst):
        raise _mismatch(" / ".join(lines), text)
    return spec, clamps


# ---------------------------------------------------------------- the SVG
def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def svg_text_pieces(root):
    """The text an SVG writes, piece by piece in document order (each text / tspan / textPath's own text and the text
    after its children)."""
    pieces = []

    def walk(el, inside):
        t = inside or _local(el.tag) in ("text", "tspan", "textPath")
        if t and el.text:
            pieces.append(el.text)
        for ch in el:
            walk(ch, t)
            if t and ch.tail:
                pieces.append(ch.tail)
    walk(root, False)
    return pieces


def check_svg(svg, W, H, dst, text):
    """An agent's SVG for one line of a W x H page -> (the sanitised SVG to store, its region [x0, y0, x1, y1] in page
    px, the clamps). Its root viewBox is the page rectangle it draws in, in page pixels; it must lie inside the page.
    Refused: no viewBox / outside the page / too large, anything the sanitiser calls unsafe, letters not written as
    text equal to the translation."""
    import xml.etree.ElementTree as ET
    from .worker import letter_spec, svg_safe
    if not isinstance(svg, str) or not svg.strip():
        raise Refused("lettering.svg: the drawing as SVG text")
    n = len(svg.encode("utf-8"))
    if n > SVG_BYTES:
        raise Refused("lettering.svg is %d bytes, more than the %d allowed" % (n, SVG_BYTES))
    root_tag = re.search(r"<svg\b[^>]*>", svg, re.I)
    vb = re.search(r"\bviewBox\s*=\s*([\"'])([^\"']*)\1", root_tag.group(0)) if root_tag else None
    nums = re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", vb.group(2)) if vb else []
    if len(nums) != 4:
        raise Refused("lettering.svg: the root <svg> needs viewBox=\"x y width height\": the page rectangle it draws "
                      "in, in page pixels")
    x, y, w, h = (float(v) for v in nums)
    if not (SVG_SIDE[0] <= w <= SVG_SIDE[1] and SVG_SIDE[0] <= h <= SVG_SIDE[1] and w * h <= SVG_AREA):
        raise Refused("lettering.svg: the viewBox is %g x %g; each side %d to %d px and at most %d px² in all"
                      % (w, h, SVG_SIDE[0], SVG_SIDE[1], SVG_AREA))
    if x < -0.5 or y < -0.5 or x + w > W + 0.5 or y + h > H + 0.5:
        raise Refused("lettering.svg: the viewBox %g %g %g %g is not inside the page (0 0 %d %d)" % (x, y, w, h, W, H))
    x0, y0 = max(0, int(round(x))), max(0, int(round(y)))
    x1, y1 = min(int(W), int(round(x + w))), min(int(H), int(round(y + h)))
    try:
        letter_spec.sanitize_svg(svg)
    except letter_spec.SpecError as e:
        raise Refused("lettering.svg: %s" % e) from None
    rep = svg_safe.sanitise(svg, (x1 - x0, y1 - y0))
    if not rep["ok"] or rep["unsafe"]:
        raise Refused("lettering.svg: %s" % letter_spec._refusal(rep))
    clean = rep["svg"]
    clean = clean.decode("utf-8") if isinstance(clean, (bytes, bytearray)) else str(clean)
    try:
        root = ET.fromstring(clean)
    except ET.ParseError:
        raise Refused("lettering.svg: the drawing cannot be read after the safety check") from None
    clamps, changed = [], False
    # letters only in the app's faces: a family that is not one becomes comic (the sanitiser has already turned the
    # spellings of a face into its key), and lettering that names no family at all is given comic on the drawing itself
    for el in root.iter():
        ff = el.get("font-family")
        if not ff:
            continue
        names = [f.strip(" '\"") for f in ff.split(",")]
        face = next((letter_spec.canon_face(f) for f in names if letter_spec.canon_face(f)), None)
        if face is None:
            clamps.append("font-family %r: not one of the faces (%s); comic used" % (ff[:40], ", ".join(letter_spec.NAMES)))
            face = "comic"
        if face != ff:
            el.set("font-family", face)
            changed = True
    if not root.get("font-family"):
        root.set("font-family", "comic")
        changed = True
    if not text_matches(svg_text_pieces(root), text, dst):
        raise _mismatch(" / ".join(p.strip() for p in svg_text_pieces(root) if p.strip()), text)
    if changed:
        # what is stored is always the sanitiser's own output: the changed drawing goes through it once more (written
        # with plain tag names and the SVG namespace on the root, as the sanitiser reads it; ElementTree would write
        # "ns0:" prefixes)
        for el in root.iter():
            el.tag = _local(el.tag)
        root.set("xmlns", _SVG_NS)
        rep = svg_safe.sanitise(ET.tostring(root, encoding="unicode"), (x1 - x0, y1 - y0))
        if not rep["ok"] or rep["unsafe"]:
            raise Refused("lettering.svg: %s" % letter_spec._refusal(rep))
        clean = rep["svg"]
        clean = clean.decode("utf-8") if isinstance(clean, (bytes, bytearray)) else str(clean)
    if len(clean.encode("utf-8")) > SVG_STORED:
        raise Refused("lettering.svg: the drawing is too large after the safety check (%d bytes)" % len(clean.encode("utf-8")))
    return clean, [x0, y0, x1, y1], clamps


# ---------------------------------------------------------------- one lettering in, one look out
def make(lettering, W, H, dst, text, tr, by="agent", svg_ok=True, now=None):
    """A tool's `lettering` for one line -> (the look to store, the clamps). `lettering` = {"spec": {…}} |
    {"svg": "<svg …>"} | "app" (this app's letterer, chosen for this line). `text` = the translation the lettering must
    write (tags stripped, as the project detail gives it), `tr` = the stored translation (the look's `for`).
    `svg_ok` False: an SVG is refused "not_available" (no rasteriser here, or the hosted service)."""
    base = {"v": V, "by": by if by in WHO else "user", "for": tr, "t": int(now if now is not None else time.time())}
    if lettering == "app":
        return dict(base, default=True), []
    if not isinstance(lettering, dict) or len(lettering) != 1 or next(iter(lettering)) not in ("spec", "svg"):
        raise Refused("lettering: {\"spec\": {…}}, {\"svg\": \"<svg …>\"} or \"app\"")
    if "spec" in lettering:
        spec, clamps = check_spec(lettering["spec"], W, H, dst, text)
        return dict(base, spec=spec), clamps
    if not svg_ok:
        raise Refused("SVG lettering cannot be drawn here: use a spec", "not_available")
    svg, region, clamps = check_svg(lettering["svg"], W, H, dst, text)
    return dict(base, svg=svg, region=region), clamps


RESTORE_KEYS = ("by", "t", "off", "spec", "default")
T_MAX = 10 ** 11             # a look's time, seconds since 1970


def restore(rec, W, H, dst, text, tr):
    """☑ "Undo this change" on the hosted service: the look a line had, as the project detail
    gave it (`public`: by, t, off?, spec | default; no SVG text, so an SVG look cannot come back this way), put back
    EXACTLY — its `by`, `t` and `off` as they were — for the line's translation `tr` (its `for`; `text` = tr as the
    page shows it, tags stripped). Nothing here is taken on trust: the keys are RESTORE_KEYS only; `by` one of WHO; `t`
    a whole number; `off` (only with a spec) two whole numbers within the page's size, [0, 0] = none; the spec must be
    one check_spec gives back unchanged (stored form: every field filled, nothing clamped, the text rule for `text`).
    -> the record to store. Raises Refused."""
    bad = "lettering.restore: {by, t, off?, spec} or {by, t, default: true}, as the project detail gives the look"
    if not isinstance(rec, dict) or any(k not in RESTORE_KEYS for k in rec):
        raise Refused(bad)
    by, t = rec.get("by"), rec.get("t")
    if by not in WHO or not isinstance(t, int) or isinstance(t, bool) or not 0 <= t <= T_MAX:
        raise Refused(bad)
    base = {"v": V, "by": by, "for": tr, "t": t}
    if "default" in rec:
        if rec["default"] is not True or "spec" in rec or "off" in rec:
            raise Refused(bad)
        return dict(base, default=True)
    if not isinstance(rec.get("spec"), dict):
        raise Refused(bad)
    off = rec.get("off")
    if off is not None:
        if not (isinstance(off, list) and len(off) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in off)
                and abs(off[0]) <= W and abs(off[1]) <= H):
            raise Refused("lettering.restore.off: [dx, dy], whole page pixels within the page's size")
    spec, clamps = check_spec(rec["spec"], W, H, dst, text)
    if clamps or spec != rec["spec"]:
        raise Refused("lettering.restore.spec: not a stored lettering spec (send the spec as the project detail gave it)")
    out = dict(base, spec=spec)
    if off and off != [0, 0]:
        out["off"] = list(off)
    return out


# ---------------------------------------------------------------- drawing (the letterer calls this)
def _spec_moved(spec, dx, dy):
    s = dict(spec)
    s["center"] = [spec["center"][0] + dx, spec["center"][1] + dy]
    if spec.get("quad"):
        s["quad"] = [[p[0] + dx, p[1] + dy] for p in spec["quad"]]
    return s


def _spec_region(spec, W, H, dst, shipped_only):
    """The page rectangle a spec's letters can reach -> [x0, y0, x1, y1] inside the page, or None (all off the page).
    A quad: its corners (turned as the renderer turns them). Else the text block measured flat by the renderer itself,
    turned about the centre (its diagonal), plus the bend."""
    from .worker import letter_spec as L
    if spec.get("quad"):
        q = [(float(x), float(y)) for x, y in spec["quad"]]
        ang = math.radians(float(spec.get("angle_deg") or 0.0))
        if abs(ang) > 1e-4:
            cx, cy = sum(p[0] for p in q) / 4.0, sum(p[1] for p in q) / 4.0
            q = [(cx + (x - cx) * math.cos(ang) - (y - cy) * math.sin(ang),
                  cy + (x - cx) * math.sin(ang) + (y - cy) * math.cos(ang)) for x, y in q]
        x0, y0 = min(p[0] for p in q) - 4, min(p[1] for p in q) - 4
        x1, y1 = max(p[0] for p in q) + 4, max(p[1] for p in q) + 4
    else:
        probe = dict(spec, center=[4.0, 4.0], angle_deg=0.0, bend=0.0, quad=None)
        _layer, log = L.render_spec(probe, (8, 8), lang=dst, shipped_only=shipped_only)
        tw, th = (float(v) for v in log.get("text_size_px") or (8, 8))
        th += 2.0 * (abs(float(spec.get("bend") or 0.0)) * th * L.BEND_SHARE + 2.0)
        r = math.hypot(tw, th) / 2.0 + 4.0
        cx, cy = float(spec["center"][0]), float(spec["center"][1])
        over = max(log.get("over_px") or [0.0])
        if over and min(cx, cy, W - cx, H - cy) < r:   # at the page's edge the renderer may move it in, for its accents
            r += over + 0.25 * float(spec["letter_height_px"])
        x0, y0, x1, y1 = cx - r, cy - r, cx + r, cy + r
    x0, y0 = max(0, int(math.floor(x0))), max(0, int(math.floor(y0)))
    x1, y1 = min(int(W), int(math.ceil(x1))), min(int(H), int(math.ceil(y1)))
    return [x0, y0, x1, y1] if x1 - x0 >= 1 and y1 - y0 >= 1 else None


def draw(look, W, H, dst, shipped_only=False):
    """Draw a stored look for a W x H page -> (RGBA layer, (x0, y0) its place on the page, log). The layer covers only
    the region the lettering needs. log: the renderer's (font_key, letter_height_drawn_px, …) + "region", "clipped"
    (ink cut at the page edge or the SVG's own region). layer None = nothing of it lies on the page.
    Raises letter_spec.SpecError / SvgUnavailable / RasterError, or ValueError for a look this version cannot draw."""
    from .worker import letter_spec as L
    k = kind(look)
    dx, dy = _off(look)
    if k == "spec":
        spec = _spec_moved(look["spec"], dx, dy)
        region = _spec_region(spec, W, H, dst, shipped_only)
        if region is None:
            return None, None, {"region": None, "clipped": True}
        x0, y0, x1, y1 = region
        layer, log = L.render_spec(_spec_moved(spec, -x0, -y0), (x1 - x0, y1 - y0), lang=dst, shipped_only=shipped_only)
        log["region"] = region
        log["clipped"] = float(log.get("lost_share") or 0.0) > 0.002
        return layer, (x0, y0), log
    if k == "svg":
        r = look["region"]
        rx0, ry0 = int(round(r[0] + dx)), int(round(r[1] + dy))
        w, h = r[2] - r[0], r[3] - r[1]
        layer = L.render_svg(look["svg"], (w, h))
        alpha = layer.getchannel("A")
        edge = any(alpha.crop(b).getextrema()[1] > 32 for b in ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h),
                                                                 (w - 1, 0, w, h)))
        px0, py0, px1, py1 = max(0, rx0), max(0, ry0), min(int(W), rx0 + w), min(int(H), ry0 + h)
        log = {"region": [px0, py0, px1, py1], "placed": "svg"}
        if px1 <= px0 or py1 <= py0:
            return None, None, dict(log, region=None, clipped=True)
        cut = (px0, py0, px1, py1) != (rx0, ry0, rx0 + w, ry0 + h)
        if cut:
            whole = sum(1 for v in alpha.getdata() if v > 32)
            layer = layer.crop((px0 - rx0, py0 - ry0, px1 - rx0, py1 - ry0))
            kept = sum(1 for v in layer.getchannel("A").getdata() if v > 32)
            cut = whole > 0 and kept < 0.998 * whole
        log["clipped"] = bool(edge or cut)
        return layer, (px0, py0), log
    raise ValueError("a look this version cannot draw")


# ---------------------------------------------------------------- measures (from the lettering experiments' look.py)
def layer_look(layer, vertical=False):
    """height / tall / wide of a drawn lettering layer (RGBA) from its own ink, with slanted lines laid flat first
    (stacked lettering is not turned); "turn" = the turn that laid it flat. -> {} when it holds no readable ink."""
    import numpy as np
    from PIL import Image
    from .worker import letter_spec as L
    try:
        al = layer.convert("RGBA").getchannel("A")
        box = al.point(lambda v: 255 if v > 96 else 0).getbbox()
        if box is None:
            return {}
        al = al.crop(box)
        turn = 0.0 if vertical else L.level_angle(al)
        if turn:
            al = al.rotate(turn, resample=Image.BICUBIC, expand=True)
        a = np.asarray(al) > 96
    except Exception:
        return {}
    if int(a.sum()) < 12:
        return {}
    big = L._blobs(a)
    if not big:
        return {}
    hs = [b[0][1] - b[0][0] for b in big]
    ws = [b[1][1] - b[1][0] for b in big]
    return {"height": float(np.median(hs)), "tall": float(np.percentile(hs, 90)), "wide": float(np.percentile(ws, 90)),
            "stacked": L.stacked_size(a) if vertical else None, "turn": float(turn)}


def layer_size(layer, vertical=False, stacked=False):
    """The size of one full letter of a drawn layer: a line's letters by their height, vertical ones by their width
    (stacked: the letter-by-letter width where it can be read). -> px or None."""
    d = layer_look(layer, vertical)
    if not d:
        return None
    if not vertical:
        return d.get("tall")
    return (d.get("stacked") or d.get("wide")) if stacked else d.get("wide")


def drawn_size(layer, spec, log, vertical=False, stacked=False):
    """layer_size of a lettering this app drew from a `spec`, never more than the renderer set: one full letter and its
    edge, as the original's letters are measured. In the picture alone two lines whose edges touch are one tall letter,
    and so is a capital with an accent: a plan was then told that its letters were far too large, and drew them tiny.
    log: the renderer's. An SVG and vertical writing: as measured. -> px or None."""
    got = layer_size(layer, vertical, stacked)
    was = (log or {}).get("letter_height_drawn_px")
    if not got or not was or not spec or vertical:
        return got
    edge = float((spec.get("outline") or {}).get("width_px") or 0.0)
    return min(got, was + (2.0 * edge if len(spec.get("lines") or []) > 1 else 0.0))   # (of one line it holds the edge)


def _hex(c):
    if c is None:
        return None
    return "#" + "".join("%02x" % max(0, min(255, int(round(float(v))))) for v in list(c)[:3])


def _two_colours(a, c, mask, L, hollow=None):
    """The fill and, for outlined lettering, the outline of the ink `mask` of a source crop `a` (float RGB) against its
    erased crop `c` -> (fill, outline or None, the fill's own pixels (bool) or None). The ink is split into two colour
    groups (2-means, started from the ink's inside and its rim). The group holding most of the rim is the outer one; it
    is an outline when it is far from the inner colour AND is not a blend of the inner colour into the ground (the soft
    rim every drawn letter has) AND the inner group lies inside it (at most FILL_ON_RIM of it on the rim): bold dark
    letters on a grey plate whose soft edge is thin give a dark group that holds most of the rim and a group of the
    edge's blend pixels, all on the rim, that is no fill. `hollow` = the letterer's own (fill, outline) when it found
    one: taken as it is."""
    import numpy as np
    if mask is None or int(mask.sum()) < 24:
        return None, None, None
    rim = mask & ~L._erode(mask)
    if hollow:
        f, o = np.array(hollow[0], np.float32)[:3], np.array(hollow[1], np.float32)[:3]
        inner = mask & (np.linalg.norm(a - f, axis=2) <= np.linalg.norm(a - o, axis=2))
        return [int(v) for v in f], [int(v) for v in o], inner
    pix = a[mask]
    core = L._erode(mask)
    c1 = np.median(a[core] if core.sum() >= 8 else pix, axis=0)
    c2 = np.median(a[rim] if rim.sum() >= 8 else pix, axis=0)
    g = np.zeros(len(pix), bool)
    for _ in range(8):
        g = np.linalg.norm(pix - c2, axis=1) < np.linalg.norm(pix - c1, axis=1)
        if g.all() or not g.any():
            break
        c1, c2 = np.median(pix[~g], axis=0), np.median(pix[g], axis=0)
    fill = [int(round(float(v))) for v in np.median(a[core] if core.sum() >= 8 else pix, axis=0)]
    if g.all() or not g.any():
        return fill, None, None
    in2 = np.zeros(mask.shape, bool)
    in2[mask] = g
    in1 = mask & ~in2
    if (rim & in2).sum() >= (rim & in1).sum():
        outer, inner, co, ci = in2, in1, c2, c1
    else:
        outer, inner, co, ci = in1, in2, c1, c2
    ground = np.median(c[mask], axis=0)
    gap = float(np.linalg.norm(co - ci))
    seg = ground - ci
    l2 = float(seg @ seg)
    t = float(np.clip(((co - ci) @ seg) / l2, 0.0, 1.0)) if l2 > 1e-6 else 0.0
    off = float(np.linalg.norm(co - (ci + t * seg)))          # how far the outer colour is from a blend into the ground
    share = float(outer.sum()) / float(mask.sum())
    rim_share = float((rim & outer).sum()) / float(max(1, rim.sum()))
    on_rim = float((rim & inner).sum()) / float(max(1, inner.sum()))   # a fill is closed in by its outline
    if gap > 120 and off > max(40.0, 0.3 * gap) and share >= 0.1 and rim_share >= 0.6 and int(inner.sum()) >= 12 \
            and on_rim <= FILL_ON_RIM:
        return [int(round(float(v))) for v in ci], [int(round(float(v))) for v in co], inner
    return fill, None, None


def _turn_of(mask, L):
    """The turn (degrees) that lays the slanted ink `mask` flat (letter_spec.level_angle)."""
    import numpy as np
    from PIL import Image
    ys, xs = np.nonzero(mask)
    al = Image.fromarray((mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1] * 255).astype(np.uint8), "L")
    big = max(al.size)
    if big > 320:          # the angle does not change with the scale, and the search turns the crop 40 times
        al = al.resize((max(2, round(al.size[0] * 320 / big)), max(2, round(al.size[1] * 320 / big))), Image.BILINEAR)
    return float(L.level_angle(al))


def _level_tall(mask, tall, turn, L):
    """The height of the pieces of `mask` with its line laid flat (by `turn` degrees): letters joined by their
    outlines climb with a slanted line, and the piece they make is higher than any of them. Never more than `tall`, the
    height as it stands."""
    import numpy as np
    from PIL import Image
    if not turn or not tall:
        return tall
    flat = np.asarray(Image.fromarray((mask * 255).astype(np.uint8), "L").rotate(turn, resample=Image.BILINEAR, expand=True)) > 127
    return min(tall, L.describe_mask(flat, np.zeros(flat.shape + (3,), np.uint8)).get("tall") or tall)


def original_facts(src, clean, bbox, region=None, vertical=False, measured_px=None, hollow=None, rough_px=None):
    """What the ORIGINAL lettering of one line looks like, from the source page against the erased one (never from the
    new lettering, so the numbers do not move between letterings). `src` / `clean`: the page as H x W x 3 arrays;
    `bbox`: the line's box (page px); `region`: the erase's mask of the line (bool, page size) or None — it catches a
    spoiled erase (letter_spec.original); `measured_px`: the letterer's own letter size of the line when it has one;
    `hollow`: the letterer's (fill, outline) of outlined lettering when it found it; `rough_px`: for writing whose letters
    are made of separate strokes (Hangul, kana, Han) one letter's rough size (typeset.source_size): the insides of such
    outlined letters are pieces of a letter, so whole letters are measured, by the outline that joins them.
    -> {"src_px", "src_fill", "src_outline", "src_outline_px", "src_angle", "src_dir", "src_stacked"} (None where
    nothing could be read)."""
    import numpy as np
    from PIL import Image
    from .worker import letter_spec as L
    out = {"src_px": None, "src_fill": None, "src_outline": None, "src_outline_px": None, "src_angle": None,
           "src_dir": "v" if vertical else "h", "src_stacked": False}
    Hh, Ww = src.shape[:2]
    m = 8
    x0, y0 = max(0, int(bbox[0]) - m), max(0, int(bbox[1]) - m)
    x1, y1 = min(Ww, int(math.ceil(bbox[2])) + m), min(Hh, int(math.ceil(bbox[3])) + m)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return out
    s_c = Image.fromarray(np.ascontiguousarray(src[y0:y1, x0:x1, :3]).astype(np.uint8))
    c_c = Image.fromarray(np.ascontiguousarray(clean[y0:y1, x0:x1, :3]).astype(np.uint8))
    box = [bbox[0] - x0, bbox[1] - y0, bbox[2] - x0, bbox[3] - y0]
    reg = np.asarray(region, bool)[y0:y1, x0:x1] if region is not None else None
    try:
        d, mask, _how = L.original(s_c, c_c, box, reg)
    except Exception:
        return out
    a = np.asarray(s_c).astype(np.float32)
    fill, outline, inner = _two_colours(a, np.asarray(c_c).astype(np.float32), mask, L, hollow)
    if fill is None:
        fill = d.get("colour")
    out["src_fill"] = _hex(fill)
    out["src_outline"] = _hex(outline)
    if outline is not None and inner is not None and inner.any():
        ring = mask & ~inner
        per = inner & ~L._erode(inner)
        if ring.any() and per.any():
            out["src_outline_px"] = round(min(OUTLINE_MAX, float(ring.sum()) / float(per.sum())), 1)
    turn = _turn_of(mask, L) if not vertical and mask is not None and mask.sum() >= 12 else 0.0
    px = measured_px
    if not px:
        if outline is not None and inner is not None and int(inner.sum()) >= 12:
            whole = d.get("wide") if vertical else _level_tall(mask, d.get("tall"), turn, L) if rough_px else None
            d = dict(d, **{k: v for k, v in L.describe_mask(inner, a).items() if k in ("tall", "wide", "stacked")})
            if rough_px and whole and out["src_outline_px"]:
                whole = min(whole, bbox[2] - bbox[0] if vertical else bbox[3] - bbox[1]) - 2 * out["src_outline_px"]
                was = (d.get("stacked") or d.get("wide")) if vertical else d.get("tall")
                if (was or 0) < whole <= WHOLE_MAX * rough_px:   # (more: two lines joined by their outlines)
                    d["stacked" if vertical and d.get("stacked") else "wide" if vertical else "tall"] = whole
        px = (d.get("stacked") or d.get("wide")) if vertical else d.get("tall")
    out["src_px"] = round(float(px), 1) if px else None
    out["src_stacked"] = bool(vertical and d.get("stacked"))
    if mask is not None and mask.sum() >= 12:
        if vertical:
            out["src_angle"] = 0.0
        else:
            out["src_angle"] = turn
    return out
