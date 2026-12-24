# SPDX-License-Identifier: AGPL-3.0-only
"""A model's SVG answer, made safe to draw. The SVG arm's only way in: nothing reaches the rasteriser but what this writes.

    sanitise(answer_text, (W, H)) -> {"ok", "status", "svg" (bytes or None), "problems", "unsafe", "stats"}

`answer_text` is UNTRUSTED (an AI agent's raw answer or a dropped file). The output is REBUILT element by element from an
allow list: an element, attribute or value that is not known is not copied, so there is no blacklist to slip past.

Rules (ported from the experiments' svgsafe.py, budgets kept)
  * taken from the answer: the last complete <svg>...</svg> (code fences, prose and <think> blocks around it are ignored);
  * parsed with DTDs and entities forbidden (defusedxml when present; a body cut from <svg> on carries no DOCTYPE anyway);
  * elements: svg (root), g, defs, text, tspan, textPath, path, rect, circle, ellipse, line, polyline, polygon, use,
    linearGradient, radialGradient, stop, clipPath, mask, pattern, filter and the fe* primitives listed in FE.
    <a>, <switch> and a nested <svg> are kept as plain groups. <title>, <desc>, <metadata> are dropped quietly.
  * never copied, and reported in "unsafe": <script>, <foreignObject>, <image>, <feImage>, <iframe>, <object>, <embed>,
    <audio>, <video>, <animate*>, <set>, event attributes (on...), any href that is not "#id" of this file, any url(...)
    that is not url(#id) of this file, @import / @font-face / url() in a <style> block. The rest of the picture is still
    drawn: the answer is counted as "unsafe parts removed", not thrown away;
  * references: href / url(#id) must name an id that exists in the cleaned file, else the attribute (or the <use>) goes;
    nested <use> that would unfold to more than USE_BUDGET elements is removed (a "billion laughs" picture);
  * styles: a style="" attribute and simple <style> rules (tag, .class, #id, tag.class) are turned into plain attributes
    through the same checks; classes are not kept;
  * sizes: answer <= MAX_CHARS, elements <= MAX_ELEMENTS, depth <= MAX_DEPTH, one path <= MAX_D, all text <= MAX_TEXT,
    numbers clamped to +-NUM_CAP (blur, octaves, morphology radius lower: FE_CAPS);
  * canvas: width / height are set to the picture's W x H. A viewBox that is not "0 0 W H" is kept (the drawing is scaled
    to fit) and reported as a size mismatch; without a viewBox the answer's own width / height become one.
  * two things librsvg 2.52 does not draw are rewritten so they do not vanish: <feDropShadow> becomes blur + offset +
    flood + composite + merge; <textPath> becomes one rotated <text> per letter along the path (advances from the real
    font file). Both are counted in "stats".

Fonts: a drawing names a face through the app's own face names (letter_spec.FACES), so an agent may write
font-family="comic" and get the app's shipped comic face; any other family name is passed through as text and resolved by
the rasteriser's fontconfig (which is given the app's fonts only, see letter_spec.fontconfig_conf).
"""
import html.entities
import math
import re
import xml.etree.ElementTree as ET

try:
    from defusedxml import ElementTree as _DET
except ImportError:      # the two pythons used here both have it; without it the plain parser + the DOCTYPE cut stand
    _DET = None

from . import fonts
from . import svg_path as svgpath

MAX_CHARS = 400_000
MAX_ELEMENTS = 2000
MAX_DEPTH = 24
MAX_D = 60_000
MAX_TEXT = 4000
MAX_ATTR = 2000
NUM_CAP = 1e5
USE_BUDGET = 20_000
FE_CAPS = {"stdDeviation": 100.0, "numOctaves": 6.0, "radius": 60.0, "scale": 500.0}

FE = {"feGaussianBlur", "feOffset", "feMerge", "feMergeNode", "feFlood", "feComposite", "feColorMatrix", "feMorphology",
      "feBlend", "feComponentTransfer", "feFuncR", "feFuncG", "feFuncB", "feFuncA", "feTurbulence", "feDisplacementMap",
      "feTile", "feDropShadow"}
SHAPES = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
TEXTY = {"text", "tspan", "textPath"}
ELEMENTS = {"g", "defs", "use", "linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern", "filter"} \
    | SHAPES | TEXTY | FE
AS_GROUP = {"a", "switch", "svg"}
QUIET = {"title", "desc", "metadata"}
UNSAFE_TAGS = {"script", "foreignObject", "image", "feImage", "iframe", "object", "embed", "audio", "video", "canvas",
               "animate", "animateTransform", "animateMotion", "animateColor", "set", "handler", "listener", "link",
               "meta", "cursor", "font-face", "font-face-src", "font-face-uri"}

NUM = {"x", "y", "dx", "dy", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "fx", "fy", "fr",
       "font-size", "stroke-width", "letter-spacing", "word-spacing", "textLength", "startOffset", "stroke-miterlimit",
       "stroke-dashoffset", "opacity", "fill-opacity", "stroke-opacity", "stop-opacity", "flood-opacity", "offset",
       "stdDeviation", "baseFrequency", "numOctaves", "seed", "scale", "k1", "k2", "k3", "k4", "radius", "values",
       "tableValues", "slope", "intercept", "amplitude", "exponent", "rotate", "pathLength", "stroke-dasharray",
       "baseline-shift", "points", "viewBox"}
NUM_OR_WORD = {"letter-spacing", "word-spacing", "stroke-dasharray", "baseline-shift", "rotate", "font-size"}
COLOUR = {"fill", "stroke", "stop-color", "flood-color", "lighting-color", "color"}
URLREF = {"filter", "clip-path", "mask"}
WORD = {"font-weight", "font-style", "font-variant", "font-stretch", "text-anchor", "dominant-baseline",
        "alignment-baseline", "paint-order", "stroke-linejoin", "stroke-linecap", "fill-rule", "clip-rule",
        "writing-mode", "direction", "unicode-bidi", "text-decoration", "lengthAdjust", "gradientUnits", "spreadMethod",
        "clipPathUnits", "maskUnits", "maskContentUnits", "patternUnits", "patternContentUnits", "filterUnits",
        "primitiveUnits", "color-interpolation-filters", "operator", "mode", "type", "in", "in2", "result",
        "xChannelSelector", "yChannelSelector", "edgeMode", "method", "spacing", "side", "display", "visibility",
        "text-rendering", "shape-rendering", "mix-blend-mode", "isolation", "glyph-orientation-vertical",
        "text-orientation", "vector-effect", "preserveAspectRatio", "font-kerning", "overflow", "stitchTiles",
        "xml:space"}
TRANSFORM = {"transform", "gradientTransform", "patternTransform"}
OTHER = {"d", "id", "href", "font-family"}
ATTRS = NUM | COLOUR | URLREF | WORD | TRANSFORM | OTHER
POSITIONAL = {"x", "y", "dx", "dy", "rotate", "textLength", "lengthAdjust", "href", "startOffset", "method", "spacing",
              "side", "id"}

_NUMTOK = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?:px|pt|em|ex|%|mm|cm|in|pc|deg)?")
_SEP = re.compile(r"[\s,]+")
_WORD = re.compile(r"^[A-Za-z0-9_\-]+(?:\s+[A-Za-z0-9_\-]+){0,3}$")
_ID = re.compile(r"^[A-Za-z_][\w\-.:]{0,63}$")
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_FUNC = re.compile(r"^(?:rgb|rgba|hsl|hsla)\(\s*[0-9.,%\s/+\-a-z]{1,60}\)$", re.I)
_NAME = re.compile(r"^[A-Za-z]{3,30}$")
_URL = re.compile(r"^url\(\s*['\"]?#([A-Za-z_][\w\-.:]{0,63})['\"]?\s*\)(?:\s+(\S.*))?$")
_TRANSFORM = re.compile(r"^(?:\s*(?:matrix|translate|scale|rotate|skewX|skewY)\s*\([0-9eE.+\-,\s]*\)\s*,?)*\s*$")
_PATH = re.compile(r"^[MmZzLlHhVvCcSsQqTtAa0-9eE.+\-,\s]*$")
_FAMILY = re.compile(r"^[\w \-,'\".]{1,200}$")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
XLINK = "http://www.w3.org/1999/xlink"


# ---------------------------------------------------------------- the app's faces behind an agent's font-family
# The harness asked its own faces.py; the app's faces live in letter_spec (one table, so the spec arm and the SVG arm can
# never disagree about what "comic" means). A name that is not an app face is passed through as plain text and resolved by
# the rasteriser's fontconfig, which is given the app's fonts (and only them).
def canon_face(name):
    """An agent's font-family -> an app face key, or None."""
    from . import letter_spec
    return letter_spec.canon_face(name)


def script_of(text):
    from . import letter_spec
    return letter_spec.script_of(text)


def face_family(face, text):
    """An app face key -> the app font KEY behind it for this text's script (letter_spec's own mapping)."""
    from . import letter_spec
    return letter_spec.face_key(face, text)


def font_file_for(key, bold=False, italic=False):
    """The file the app letters `key` in (its own fonts first), or "" when the registry knows no such key."""
    if not key or not fonts.known(key):
        return ""
    try:
        got = fonts.font_file(key, "ko")
    except (FileNotFoundError, KeyError):
        return ""
    return got[0] if got else ""




def _local(name):
    return (name or "").rsplit("}", 1)[-1]


def _ns(name):
    return name[1:].split("}", 1)[0] if (name or "").startswith("{") else ""


def result(ok, status, svg=None, problems=None, unsafe=None, stats=None):
    return {"ok": ok, "status": status, "svg": svg, "problems": problems or [], "unsafe": unsafe or [],
            "stats": stats or {}}


# ------------------------------------------------------------------ taking the SVG out of the answer
def extract_svg(answer):
    """-> the candidate SVG texts of an answer, best first (the last complete block, then first '<svg' to last '</svg>')."""
    t = answer
    t = re.sub(r"<think\b[^>]*>.*?</think\s*>", "", t, flags=re.S | re.I)
    if re.search(r"</think\s*>", t, re.I):          # a reasoning block whose opening tag was not sent
        t = re.split(r"</think\s*>", t, flags=re.I)[-1]
    out = []
    blocks = re.findall(r"<svg\b.*?</svg\s*>", t, flags=re.S | re.I)
    if blocks:
        out.append(blocks[-1])
    i, j = t.lower().find("<svg"), t.lower().rfind("</svg")
    if 0 <= i < j:
        k = t.find(">", j)
        whole = t[i:(k + 1 if k >= 0 else len(t))]
        if whole not in out:
            out.append(whole)
    return out


def _repair(s):
    """Small faults a careful editor would mend without changing the picture; -> (text, [notes])."""
    notes = []
    def ent(m):
        name = m.group(1)
        if name in ("amp", "lt", "gt", "quot", "apos"):
            return m.group(0)
        cp = html.entities.name2codepoint.get(name)
        if cp is None:
            return "&amp;" + name + ";"
        return "&#%d;" % cp
    s2 = re.sub(r"&([A-Za-z][A-Za-z0-9]{1,30});", ent, s)
    s3 = re.sub(r"&(?!#\d{1,7};|#x[0-9a-fA-F]{1,6};|amp;|lt;|gt;|quot;|apos;)", "&amp;", s2)
    if s3 != s:
        notes.append("a bare & or an HTML entity was mended")
    s = s3
    if re.search(r"\bxlink:", s) and "xmlns:xlink" not in s:
        s = re.sub(r"<svg\b", '<svg xmlns:xlink="%s"' % XLINK, s, count=1, flags=re.I)
    return s, notes


def _parse(s):
    if re.search(r"<!\s*(DOCTYPE|ENTITY)", s, re.I):
        raise ValueError("a DOCTYPE / ENTITY inside the SVG")
    if _DET is not None:
        return _DET.fromstring(s, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    return ET.fromstring(s)


_TAG = re.compile(r"<[A-Za-z][^<>]*>")
_ATTR = re.compile(r"""([^\s"'<>/=]+)\s*=\s*("[^"]*"|'[^']*'|[^\s"'<>=`]+)""")


def _quote_bare(s):
    """Attribute values written without quotes (x=495) get them: inside tags only. -> (text, how many)"""
    n = [0]

    def attr(a):
        v = a.group(2)
        if v[:1] in ("\"", "'"):
            return a.group(0)
        n[0] += 1
        return '%s="%s"' % (a.group(1), v)

    def tag(m):
        t = m.group(0)
        end = "/>" if t.endswith("/>") else ">"
        return _ATTR.sub(attr, t[:-len(end)]) + end

    return _TAG.sub(tag, s), n[0]


def _parse_lenient(s):
    try:
        return _parse(s), []
    except ET.ParseError as e:
        if "unbound prefix" not in str(e):
            s2, n = _quote_bare(s)                      # a local model's slip: x=495 instead of x="495"
            if not n:
                raise
            try:
                return _parse(s2), ["%d attribute value%s without quotes were mended" % (n, "" if n == 1 else "s")]
            except ET.ParseError:
                raise e
    # editor namespaces (inkscape:…, sodipodi:…) used without a declaration: those attributes / tags carry no drawing
    s2 = re.sub(r"\s(?!xlink:|xml:)[A-Za-z][\w\-]*:[\w\-]+\s*=\s*(?:\"[^\"]*\"|'[^']*')", "", s)
    s2 = re.sub(r"<(?!xlink:)([A-Za-z][\w\-]*):[\w\-]+\b[^>]*/>", "", s2)
    return _parse(s2), ["attributes of an undeclared namespace were removed"]


# ------------------------------------------------------------------ values
def _numlist(v, name, problems, max_tokens=8192):
    toks = [t for t in _SEP.split(v.strip()) if t]
    if not toks or len(toks) > max_tokens:
        return None
    cap = FE_CAPS.get(name, NUM_CAP)
    out = []
    for t in toks:
        m = _NUMTOK.fullmatch(t)
        if not m:
            return None
        unit = re.search(r"[a-z%]+$", t)
        unit = unit.group(0) if unit and not re.fullmatch(r"[eE][+-]?\d+", unit.group(0)) else ""
        try:
            f = float(t[:len(t) - len(unit)] if unit else t)
        except ValueError:
            return None
        if not math.isfinite(f):
            return None
        if abs(f) > cap:
            problems.append("%s: %g is beyond %g, clamped" % (name, f, cap))
            f = math.copysign(cap, f)
            t = ("%g" % f) + unit
        out.append(t)
    return " ".join(out)


class _Cleaner:
    def __init__(self, size):
        self.W, self.H = int(size[0]), int(size[1])
        self.problems, self.unsafe = [], []
        self.stats = {"elements": 0, "text_elements": 0, "path_elements": 0, "shape_elements": 0, "text_chars": 0,
                      "families": [], "dropped_attrs": 0, "dropped_elements": 0, "textpath_converted": 0,
                      "dropshadow_rewritten": 0, "size_mismatch": False, "viewBox": "", "filters": 0, "gradients": 0}
        self.refs = []          # (element, attribute, id) to check once every id is known
        self.rules = []         # (specificity, order, tag, cls, id, {prop: value})
        self.text_left = MAX_TEXT
        self.count = 0
        self.stop = False

    def note(self, s):
        if s not in self.problems and len(self.problems) < 60:
            self.problems.append(s)

    def bad(self, s):
        if s not in self.unsafe and len(self.unsafe) < 60:
            self.unsafe.append(s)

    # ---- one attribute value -> safe text or None
    def value(self, name, v, el_tag):
        v = _CTRL.sub("", (v or "")).strip()
        v = re.sub(r"\s*!important\s*$", "", v)
        if not v or len(v) > (MAX_D if name in ("d", "points") else MAX_ATTR):
            if name == "d" and len(v) > MAX_D:
                self.note("a path longer than %d characters was left out" % MAX_D)
            return None
        low = v.lower()
        if "url(" in low and not (name in URLREF or name in ("fill", "stroke")):
            self.bad("url(…) in %s" % name)
            return None
        if any(k in low for k in ("javascript:", "data:", "expression(", "@import", "\\")):
            self.bad("a scripted or external value in %s" % name)
            return None
        if name in COLOUR:
            if _HEX.match(v) or _FUNC.match(v) or _NAME.match(v):
                return v
            m = _URL.match(v) if name in ("fill", "stroke") else None
            if m:
                fb = m.group(2) or ""
                fb = fb if (_HEX.match(fb) or _NAME.match(fb)) else ""
                return ("url(#%s) %s" % (m.group(1), fb)).strip()
            if "url(" in low:
                self.bad("an external url(…) in %s" % name)
            else:
                self.note("%s: not a colour, left out" % name)
            return None
        if name in URLREF:
            if low == "none":
                return "none"
            m = _URL.match(v)
            if m and not m.group(2):
                return "url(#%s)" % m.group(1)
            self.bad("an external url(…) in %s" % name) if "url(" in low else self.note("%s: not understood" % name)
            return None
        if name == "href":
            if v.startswith("#") and _ID.match(v[1:]):
                return v
            self.bad("an external link (href) on <%s>" % el_tag)
            return None
        if name == "id":
            return v if _ID.match(v) else None
        if name == "d":
            return v if _PATH.match(v) else None
        if name in TRANSFORM:
            return v if _TRANSFORM.match(v) else None
        if name == "font-family":
            if not _FAMILY.match(v):
                return None
            fams = [f.strip().strip("'\"").strip() for f in v.split(",") if f.strip().strip("'\"").strip()]
            out = []
            for f in fams[:6]:
                c = canon_face(f)
                out.append(c if c else f)
            if out and out[0] not in self.stats["families"]:
                self.stats["families"].append(out[0])
            return ", ".join("'%s'" % f if " " in f else f for f in out) or None
        if name in NUM:
            got = _numlist(v, name, self.problems)
            if got is not None:
                return got
            if name in NUM_OR_WORD and _WORD.match(v):
                return v
            return None
        if name in WORD:
            return v if _WORD.match(v) and len(v) <= 80 else None
        return None

    # ---- styles
    def read_style_blocks(self, root):
        order = 0
        for el in root.iter():
            if _local(el.tag) != "style":
                continue
            css = re.sub(r"/\*.*?\*/", "", el.text or "", flags=re.S)
            if "@" in css or "url(" in css.lower():
                if re.search(r"@import|@font-face|url\(", css, re.I):
                    self.bad("@import / @font-face / url() in a <style> block")
                css = re.sub(r"@[^{};]*\{(?:[^{}]|\{[^{}]*\})*\}|@[^;{]*;", "", css)
            for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
                decl = self.declarations(body)
                if not decl:
                    continue
                for one in sel.split(","):
                    m = re.fullmatch(r"\s*(\*|[A-Za-z][\w\-]*)?(?:\.([\w\-]+))?(?:#([\w\-.:]+))?\s*", one)
                    if not m or not (m.group(1) or m.group(2) or m.group(3)):
                        self.note("a <style> rule with a selector the harness does not apply was left out")
                        continue
                    tag = None if m.group(1) in (None, "*") else m.group(1)
                    spec = (1 if tag else 0) + (10 if m.group(2) else 0) + (100 if m.group(3) else 0)
                    order += 1
                    self.rules.append((spec, order, tag, m.group(2), m.group(3), decl))
        self.rules.sort(key=lambda r: (r[0], r[1]))

    @staticmethod
    def declarations(body):
        out = {}
        for part in (body or "").split(";"):
            k, sep, v = part.partition(":")
            if sep and k.strip():
                out[k.strip()] = v.strip()
        return out

    def styled(self, el):
        """The element's attributes with <style> rules and its style="" folded in -> {local name: raw value}."""
        raw = {}
        for k, v in el.attrib.items():
            name = _local(k)
            if _ns(k) == "http://www.w3.org/XML/1998/namespace":
                name = "xml:" + name
            elif _ns(k) not in ("", XLINK, "http://www.w3.org/2000/svg"):
                self.stats["dropped_attrs"] += 1
                continue
            raw[name] = v
        tag, cls, eid = _local(el.tag), (raw.get("class") or "").split(), raw.get("id")
        for _spec, _order, rtag, rcls, rid, decl in self.rules:
            if (rtag is None or rtag == tag) and (rcls is None or rcls in cls) and (rid is None or rid == eid):
                raw.update(decl)
        if raw.get("style"):
            raw.update(self.declarations(raw["style"]))
        raw.pop("style", None)
        raw.pop("class", None)
        return raw

    def attributes(self, el, new):
        tag = new.tag
        for name, v in self.styled(el).items():
            if name.lower().startswith("on"):
                self.bad("an event attribute (%s)" % name[:20])
                continue
            if name in ("xmlns", "version", "baseProfile", "xml:lang"):
                continue
            if name not in ATTRS:
                self.stats["dropped_attrs"] += 1
                continue
            vv = self.value(name, v, tag)
            if vv is None:
                self.stats["dropped_attrs"] += 1
                continue
            new.set(name, vv)
            if name == "href":
                self.refs.append((new, "href", vv[1:]))
            else:
                m = re.match(r"^url\(#([^)]+)\)", vv)
                if m:
                    self.refs.append((new, name, m.group(1)))

    def text_of(self, s):
        s = _CTRL.sub("", s or "")
        if not s:
            return None
        if len(s) > self.text_left:
            self.note("more than %d characters of text: the rest was left out" % MAX_TEXT)
            s = s[:max(0, self.text_left)]
        self.text_left -= len(s)
        self.stats["text_chars"] += len(s.strip())
        return s or None

    # ---- the walk
    def clean(self, el, depth, in_text=False, in_filter=False):
        if self.stop or not isinstance(el.tag, str):
            return None
        tag = _local(el.tag)
        if _ns(el.tag) not in ("", "http://www.w3.org/2000/svg"):
            self.stats["dropped_elements"] += 1
            return None
        if tag in UNSAFE_TAGS:
            self.bad("<%s>" % tag)
            return None
        if tag in QUIET or tag == "style":
            return None
        if tag in AS_GROUP:
            if tag == "svg":
                self.note("a nested <svg> was drawn as a plain group")
            tag = "g"
        if tag not in ELEMENTS:
            self.stats["dropped_elements"] += 1
            self.note("<%s> is not drawn by the harness" % tag[:24])
            return None
        if (tag in FE) != in_filter or (tag in ("tspan", "textPath") and not in_text):
            self.stats["dropped_elements"] += 1
            return None
        if depth > MAX_DEPTH:
            self.note("nested deeper than %d: cut" % MAX_DEPTH)
            return None
        self.count += 1
        if self.count > MAX_ELEMENTS:
            self.note("more than %d elements: the rest was left out" % MAX_ELEMENTS)
            self.stop = True
            return None
        new = ET.Element(tag)
        self.attributes(el, new)
        if tag == "text":
            self.stats["text_elements"] += 1
        elif tag == "path":
            self.stats["path_elements"] += 1
        elif tag in SHAPES:
            self.stats["shape_elements"] += 1
        elif tag == "filter":
            self.stats["filters"] += 1
        elif tag in ("linearGradient", "radialGradient"):
            self.stats["gradients"] += 1
        texty = tag in TEXTY
        if texty:
            new.text = self.text_of(el.text)
        kids = []
        for ch in list(el):
            sub = self.clean(ch, depth + 1, in_text=texty, in_filter=(tag == "filter" or (in_filter and tag in FE)))
            if sub is not None:
                kids.append(sub)
                if texty:
                    sub.tail = self.text_of(ch.tail)
            elif texty and ch.tail and kids:
                kids[-1].tail = (kids[-1].tail or "") + (self.text_of(ch.tail) or "")
            elif texty and ch.tail:
                new.text = (new.text or "") + (self.text_of(ch.tail) or "")
        if tag == "filter":
            kids = self.filter_children(kids)
        for k in kids:
            new.append(k)
        return new

    def filter_children(self, kids):
        """<feDropShadow> (not drawn by librsvg 2.52: the whole element would vanish) -> its five-step equivalent."""
        out = []
        n = 0
        for k in kids:
            if k.tag != "feDropShadow":
                out.append(k)
                continue
            n += 1
            self.stats["dropshadow_rewritten"] += 1
            src = k.get("in")
            if not src:
                if out:
                    if not out[-1].get("result"):
                        out[-1].set("result", "hx_prev%d" % n)
                    src = out[-1].get("result")
                else:
                    src = "SourceGraphic"
            name = "hx_shadow%d" % n
            out.append(ET.Element("feGaussianBlur", {"in": src, "stdDeviation": k.get("stdDeviation") or "2"}))
            out.append(ET.Element("feOffset", {"dx": k.get("dx") or "2", "dy": k.get("dy") or "2", "result": name}))
            out.append(ET.Element("feFlood", {"flood-color": k.get("flood-color") or "#000000",
                                              "flood-opacity": k.get("flood-opacity") or "1"}))
            out.append(ET.Element("feComposite", {"in2": name, "operator": "in"}))
            merge = ET.Element("feMerge")
            merge.append(ET.Element("feMergeNode"))
            merge.append(ET.Element("feMergeNode", {"in": src}))
            if k.get("result"):
                merge.set("result", k.get("result"))
            out.append(merge)
        return out


# ------------------------------------------------------------------ after the walk: references, <use> budget, textPath
def _check_refs(root, c):
    ids = {}
    for el in root.iter():
        i = el.get("id")
        if i:
            if i in ids:
                del el.attrib["id"]
            else:
                ids[i] = el
    parent = {ch: p for p in root.iter() for ch in p}
    for el, attr, ref in c.refs:
        if ref in ids:
            continue
        c.note("a reference to #%s, which is not in the file, was left out" % ref[:30])
        if attr == "href" and el.tag in ("use", "textPath"):
            p = parent.get(el)
            if p is not None and el in list(p):
                p.remove(el)
        elif attr in el.attrib:
            del el.attrib[attr]
    for el in list(root.iter("use")):
        if not el.get("href"):
            p = parent.get(el)
            if p is not None and el in list(p):
                p.remove(el)
    # the unfolded size of nested <use>
    memo, visiting, cyclic = {}, set(), [False]

    def cost(el):
        k = id(el)
        if k in memo:
            return memo[k]
        if k in visiting:
            cyclic[0] = True
            return USE_BUDGET + 1
        visiting.add(k)
        n = 1 + sum(cost(ch) for ch in el)
        if el.tag == "use":
            tgt = ids.get((el.get("href") or "#")[1:])
            if tgt is not None:
                n += cost(tgt)
        visiting.discard(k)
        memo[k] = min(n, USE_BUDGET + 1)
        return memo[k]

    if cost(root) > USE_BUDGET or cyclic[0]:
        c.bad("<use> elements that refer to themselves or unfold to more than %d elements" % USE_BUDGET)
        parent = {ch: p for p in root.iter() for ch in p}
        for el in list(root.iter("use")):
            p = parent.get(el)
            if p is not None:
                p.remove(el)
    return ids


def _inherited(el, name, parent, default=None):
    while el is not None:
        if el.get(name) is not None:
            return el.get(name)
        el = parent.get(el)
    return default


def _px(v, default):
    m = re.match(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(px)?$", (v or "").split(" ")[0])
    return float(m.group(1)) if m else default


def _advances(text, family_attr, size, bold, italic):
    """Advance width of each character at `size` px, from the real font file when it can be found."""
    fam = (family_attr or "sans-serif").split(",")[0].strip().strip("'\"")
    alias = canon_face(fam)
    real = face_family(alias, text) if alias else fam
    path = font_file_for(real, bold, italic)
    try:
        from PIL import ImageFont
        font = ImageFont.truetype(path, 200)
        return [font.getlength(ch) * size / 200.0 for ch in text]
    except Exception:
        return [size * (1.0 if script_of(ch) != "latin" else 0.6) for ch in text]


def _convert_textpaths(root, ids, c):
    """<textPath> is not drawn by librsvg 2.52: set each letter on the path here (one rotated <text> per letter)."""
    parent = {ch: p for p in root.iter() for ch in p}
    for text in [t for t in root.iter("text") if any(ch.tag == "textPath" for ch in t)]:
        group = ET.Element("g")
        for k, v in text.attrib.items():
            if k not in POSITIONAL:
                group.set(k, v)
        rest = ET.Element("text", {k: v for k, v in text.attrib.items() if k in ("x", "y", "dx", "dy")})
        rest.text = text.text
        for ch in list(text):
            if ch.tag != "textPath":
                rest.append(ch)
                continue
            if ch.tail and ch.tail.strip():
                rest.text = (rest.text or "") + ch.tail
            target = ids.get((ch.get("href") or "#")[1:])
            if target is None or target.tag != "path" or not target.get("d"):
                c.note("a <textPath> without a path to follow was left out")
                continue
            if target.get("transform"):
                c.note("a <textPath> follows a path with its own transform: the transform was not applied")
            if len(ch):
                c.note("styles of <tspan> inside a <textPath> were flattened")
            s = "".join(ch.itertext())
            s = re.sub(r"\s+", " ", s).strip()
            if not s:
                continue
            run = ET.SubElement(group, "g")
            for k, v in ch.attrib.items():
                if k not in POSITIONAL:
                    run.set(k, v)
            size = _px(ch.get("font-size") or _inherited(text, "font-size", parent), 16.0)
            fam = ch.get("font-family") or _inherited(text, "font-family", parent)
            weight = (ch.get("font-weight") or _inherited(text, "font-weight", parent) or "").lower()
            bold = weight in ("bold", "bolder", "600", "700", "800", "900")
            italic = (ch.get("font-style") or _inherited(text, "font-style", parent) or "").lower() in ("italic", "oblique")
            sp = _px(ch.get("letter-spacing") or _inherited(text, "letter-spacing", parent), 0.0)
            adv = [a + sp for a in _advances(s, fam, size, bold, italic)]
            along = svgpath.Along(svgpath.flatten(target.get("d")))
            off = ch.get("startOffset") or "0"
            start = along.length * float(off[:-1]) / 100.0 if off.endswith("%") else _px(off, 0.0)
            anchor = (ch.get("text-anchor") or _inherited(text, "text-anchor", parent) or "start").lower()
            total = sum(adv)
            if anchor == "middle":
                start -= total / 2.0
            elif anchor == "end":
                start -= total
            pos = start
            placed = 0
            for a, letter in zip(adv, s):
                mid = along.at(pos + a / 2.0)
                pos += a
                if mid is None or letter == " ":
                    continue
                ang = math.radians(mid[2])
                gx, gy = mid[0] - math.cos(ang) * a / 2.0, mid[1] - math.sin(ang) * a / 2.0
                t = ET.SubElement(run, "text", {"transform": "translate(%.2f %.2f) rotate(%.2f)" % (gx, gy, mid[2]),
                                                "text-anchor": "start"})
                t.text = letter
                placed += 1
            if placed < len(s.replace(" ", "")):
                c.note("a <textPath> is longer than its path: %d letter(s) fell off the end" % (len(s.replace(" ", "")) - placed))
            c.stats["textpath_converted"] += 1
        if (rest.text and rest.text.strip()) or len(rest):
            group.insert(0, rest)
        p = parent.get(text)
        if p is not None:
            i = list(p).index(text)
            p.remove(text)
            group.tail = text.tail
            p.insert(i, group)
    if c.stats["textpath_converted"]:
        c.note("textPath is set by the harness (librsvg has none): letter by letter along the path")


def _has_ink(root):
    for el in root.iter():
        if el.tag in ("text", "tspan") and (el.text or "").strip():
            return True
        if el.tag == "path" and (el.get("d") or "").strip():
            return True
        if el.tag in SHAPES and el.tag != "path":
            return True
        if el.tag == "use":
            return True
    return False


def verify(svg_bytes):
    """The invariant of this module, checked on its own output (and by the tests): [] when the bytes hold only allowed
    elements and attributes, hrefs to '#id' and url(#id). Never fed by the harness with anything but sanitise()'s output."""
    faults = []
    root = ET.fromstring(svg_bytes)
    for el in root.iter():
        tag = _local(el.tag)
        if tag != "svg" and tag not in ELEMENTS:
            faults.append("element <%s>" % tag)
        if tag in UNSAFE_TAGS:
            faults.append("unsafe element <%s>" % tag)
        for k, v in el.attrib.items():
            name = _local(k)
            if name.lower().startswith("on"):
                faults.append("event attribute %s" % name)
            if tag == "svg" and name in ("xmlns", "width", "height", "viewBox"):
                continue
            if name not in ATTRS and name != "space":
                faults.append("attribute %s" % name)
            if name == "href" and not v.startswith("#"):
                faults.append("href %r" % v[:30])
            if "url(" in v.lower() and not re.match(r"^url\(#[A-Za-z_][\w\-.:]*\)( [#A-Za-z0-9]+)?$", v):
                faults.append("url value %r" % v[:30])
            if re.search(r"javascript:|data:|@import|expression\(", v, re.I):
                faults.append("scripted value in %s" % name)
    return faults


def sanitise(answer, size):
    """See the module text. `size` = (W, H) of the picture the model was shown (its SVG's own pixels)."""
    W, H = int(size[0]), int(size[1])
    if isinstance(answer, (bytes, bytearray)):
        answer = bytes(answer).decode("utf-8", "replace")
    if not isinstance(answer, str) or not answer.strip():
        return result(False, "no_svg", problems=["the answer is empty"])
    if len(answer) > MAX_CHARS:
        return result(False, "too_large", problems=["the answer has %d characters (limit %d)" % (len(answer), MAX_CHARS)])
    answer = answer.replace("\x00", "")
    cands = extract_svg(answer)
    if not cands:
        return result(False, "no_svg", problems=["no complete <svg>…</svg> in the answer"])
    root, notes, err = None, [], ""
    for cand in cands:
        try:
            text, n1 = _repair(cand)
            root, n2 = _parse_lenient(text)
            notes = n1 + n2
            break
        except Exception as e:           # ParseError, defusedxml's refusals, ValueError: all mean "cannot be read"
            err = "%s" % e.__class__.__name__
            root = None
    if root is None or _local(root.tag) != "svg":
        return result(False, "bad_xml", problems=["the SVG cannot be read as XML (%s)" % (err or "no <svg> root")])

    c = _Cleaner((W, H))
    for n in notes:
        c.note(n)
    c.read_style_blocks(root)
    out = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(W), "height": str(H)})
    # the canvas
    raw = c.styled(root)
    for name in raw:
        if name.lower().startswith("on"):
            c.bad("an event attribute (%s)" % name[:20])
    vb = None
    got = _numlist(raw.get("viewBox") or "", "viewBox", c.problems, 4) if raw.get("viewBox") else None
    if got and len(got.split()) == 4 and not re.search(r"[a-z%]", got):
        v = [float(x) for x in got.split()]
        if v[2] > 0 and v[3] > 0:
            vb = v
    if vb is None:
        w0, h0 = _px(raw.get("width"), None), _px(raw.get("height"), None)
        if w0 and h0 and w0 > 0 and h0 > 0 and (abs(w0 - W) > 1.5 or abs(h0 - H) > 1.5):
            vb = [0.0, 0.0, min(w0, NUM_CAP), min(h0, NUM_CAP)]
        else:
            vb = [0.0, 0.0, float(W), float(H)]
            if not raw.get("viewBox"):
                c.note("no viewBox: the picture's 0 0 %d %d was used" % (W, H))
    if abs(vb[0]) > 1.5 or abs(vb[1]) > 1.5 or abs(vb[2] - W) > max(1.5, 0.01 * W) or abs(vb[3] - H) > max(1.5, 0.01 * H):
        c.stats["size_mismatch"] = True
        c.note("the canvas is %g %g %g %g, not the picture's 0 0 %d %d: drawn scaled to fit" % (vb[0], vb[1], vb[2], vb[3], W, H))
    out.set("viewBox", "%g %g %g %g" % tuple(vb))
    c.stats["viewBox"] = out.get("viewBox")
    # presentation attributes on the root are inherited by everything: carry them on a group
    holder = ET.Element("g")
    for name, v in raw.items():
        if name in ATTRS and name not in ("id", "href", "x", "y", "width", "height", "viewBox", "d", "points",
                                          "preserveAspectRatio", "transform", "overflow"):
            vv = c.value(name, v, "svg")
            if vv is not None:
                holder.set(name, vv)
                m = re.match(r"^url\(#([^)]+)\)", vv)
                if m:
                    c.refs.append((holder, name, m.group(1)))
    for ch in list(root):
        sub = c.clean(ch, 1)
        if sub is not None:
            holder.append(sub)
    out.append(holder)
    ids = _check_refs(out, c)
    try:
        _convert_textpaths(out, ids, c)
    except Exception as e:               # a fault in the emulation must not take the answer down: the rest is drawn
        c.note("a <textPath> could not be set (%s)" % e.__class__.__name__)
        parent = {ch: p for p in out.iter() for ch in p}
        for tp in list(out.iter("textPath")):
            if parent.get(tp) is not None:
                parent[tp].remove(tp)
    c.stats["elements"] = sum(1 for _ in out.iter()) - 2
    c.stats["uses_text"] = any(e.tag == "text" for e in out.iter())
    c.stats["uses_path"] = any(e.tag == "path" for e in out.iter())
    if not _has_ink(out):
        return result(False, "empty", problems=c.problems + ["nothing to draw is left in the SVG"], unsafe=c.unsafe,
                      stats=c.stats)
    data = ET.tostring(out, encoding="utf-8")
    faults = verify(data)
    if faults:                            # cannot happen by construction; if it does, nothing is drawn
        return result(False, "unsafe_after_clean", problems=c.problems + faults[:5], unsafe=c.unsafe, stats=c.stats)
    return result(True, "ok", svg=data, problems=c.problems, unsafe=c.unsafe, stats=c.stats)


def main(argv=None):
    """python svgsafe.py <answer file> <W> <H> [<clean.svg>]   -> the report; writes the cleaned SVG when a path is given"""
    import json
    import sys
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 3:
        print(main.__doc__)
        return 2
    with open(argv[0], encoding="utf-8", errors="replace") as f:
        r = sanitise(f.read(), (int(argv[1]), int(argv[2])))
    if r["ok"] and len(argv) > 3:
        with open(argv[3], "wb") as f:
            f.write(r["svg"])
    print(json.dumps({k: v for k, v in r.items() if k != "svg"}, indent=1, ensure_ascii=False))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    import sys
    sys.exit(main())
