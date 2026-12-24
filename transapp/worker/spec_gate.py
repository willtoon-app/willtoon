# SPDX-License-Identifier: AGPL-3.0-only
"""The JSON spec arm's gate: an AI agent's answer -> a lettering spec the renderer can draw without crashing.

Points are kept inside the PICTURE (the roomy frame), not the line's box: the box is a guide. Without a `quad` the text is
centred on `center` at `letter_height_px`; a `quad` is the agent's own area.

    extract_json(answer_text)   -> (dict or None, why)      code fences, prose and <think> blocks around it are ignored
    coerce(raw, frame_source)   -> (spec, clamps)           `clamps` = plain sentences naming every value that was changed

All geometry is in the PICTURE's pixels (letter_spec.frame_for), like the SVG arm. A field that is left out is simply
unset (no clamp); a field with a wrong or wild value is clamped and counted, so nothing an agent sends can crash the
renderer. Every spec `coerce` returns is drawable by letter_spec.render_spec.

Ported from the experiments' spec.py; `hints.original()` (the harness's measure of the original's letter size) is
not part of the app, so a caller that knows the original's height passes it in `piece["letter_height_px"]`.
"""
import json
import math
import os
import re

from . import fonts
from . import letter_spec

HERE = os.path.dirname(os.path.abspath(__file__))
FACES = letter_spec.NAMES
CASES = ("as_is", "upper")
ALIGNS = ("left", "center", "right")
WRITINGS = ("horizontal", "vertical")
LINE_MAX = 200
MAX_LINES = 12
MAX_ANSWER = 200_000

# THE spec's number limits, in one place: letter_spec.render_spec imports these (letter_spec._limits) so a spec that was
# clamped by coerce() and one handed straight to the renderer obey the same bounds. Lengths are in picture pixels, except
# the "-share" ones (tracking / bend, of a letter's height) and the angles (degrees).
LIMITS = {
    "letter_height": (1.0, 5000.0),   # the full-letter ink height, picture px (coerce narrows it to the picture)
    "outline_width": (0.0, 400.0),    # picture px (coerce narrows it to a quarter of the line's short side)
    "shadow": (0.0, 400.0),           # picture px, the absolute offset on each axis
    "coord": 1e6,                     # any x / y: a centre or a quad corner, picture px
    "tracking": (-0.2, 1.0),          # share of the letter height, between letters
    "bend": (-1.0, 1.0),              # share of the text block's height, the middle's rise
    "angle": (-180.0, 180.0),         # degrees
    "weight": (1, 4),                 # 1 thin .. 4 black
    "line_max": LINE_MAX,
    "max_lines": MAX_LINES,
}

_NAMED = {"white": "#ffffff", "black": "#000000", "red": "#ff0000", "yellow": "#ffff00", "orange": "#ffa500",
          "blue": "#0000ff", "green": "#008000", "purple": "#800080", "pink": "#ffc0cb", "brown": "#8b4513",
          "gray": "#808080", "grey": "#808080", "cyan": "#00ffff", "magenta": "#ff00ff", "navy": "#000080",
          "silver": "#c0c0c0", "gold": "#ffd700", "beige": "#f5f5dc"}


# ------------------------------------------------------------------ the JSON out of the answer
def extract_json(answer):
    if isinstance(answer, (bytes, bytearray)):
        answer = bytes(answer).decode("utf-8", "replace")
    if not isinstance(answer, str) or not answer.strip():
        return None, "the answer is empty"
    if len(answer) > MAX_ANSWER:
        return None, "the answer has %d characters (limit %d)" % (len(answer), MAX_ANSWER)
    t = re.sub(r"<think\b[^>]*>.*?</think\s*>", "", answer, flags=re.S | re.I)
    if re.search(r"</think\s*>", t, re.I):
        t = re.split(r"</think\s*>", t, flags=re.I)[-1]
    # every balanced {...} at top level, strings respected; the LAST one that parses to an object wins
    found = []
    depth, start, in_str, esc = 0, -1, False, False
    for i, ch in enumerate(t):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"' and depth > 0:
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                found.append(t[start:i + 1])
    for cand in reversed(found):
        for text in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):      # a trailing comma is mended
            try:
                obj = json.loads(text)
            except ValueError:
                continue
            if isinstance(obj, dict):
                return obj, ""
    return None, "no JSON object in the answer" if not found else "the JSON in the answer cannot be read"


# ------------------------------------------------------------------ values
def colour(v, default, clamps, what):
    if isinstance(v, str):
        s = v.strip().lower()
        if s in _NAMED:
            return _NAMED[s]
        m = re.match(r"^#?([0-9a-f]{6})(?:[0-9a-f]{2})?$", s)
        if m:
            return "#" + m.group(1)
        m = re.match(r"^#?([0-9a-f])([0-9a-f])([0-9a-f])$", s)
        if m:
            return "#" + "".join(c * 2 for c in m.group(1, 2, 3))
        m = re.match(r"^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})", s)
        if m:
            return "#" + "".join("%02x" % min(255, int(g)) for g in m.group(1, 2, 3))
    if isinstance(v, (list, tuple)) and len(v) >= 3 and all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in v[:3]):
        return "#" + "".join("%02x" % int(min(255, max(0, c))) for c in v[:3])
    if v is not None:
        clamps.append("%s: not a colour (%s); used %s" % (what, str(v)[:24], default))
    return default


def num(v, lo, hi, default, clamps, what):
    if isinstance(v, bool):
        v = None
    if isinstance(v, str):
        try:
            v = float(re.sub(r"\s*(px|deg|°)$", "", v.strip()))
        except ValueError:
            clamps.append("%s: not a number (%s); used %g" % (what, v[:20], default))
            return float(default)
    if v is None:
        return float(default)
    if not isinstance(v, (int, float)) or not math.isfinite(v):
        clamps.append("%s: not a number; used %g" % (what, default))
        return float(default)
    f = float(v)
    if f < lo:
        clamps.append("%s: %g is below %g, clamped" % (what, f, lo))
        return float(lo)
    if f > hi:
        clamps.append("%s: %g is above %g, clamped" % (what, f, hi))
        return float(hi)
    return f


def pick(v, allowed, default, clamps, what):
    if v is None:
        return default
    if isinstance(v, str):
        k = re.sub(r"[\s\-]+", "_", v.strip().lower())
        if k in allowed:
            return k
    clamps.append("%s: %s is not one of %s; used %s" % (what, str(v)[:24], ", ".join(allowed), default))
    return default


def quad_of(v, box, limit, clamps):
    """4 points [x, y] (top-left, top-right, bottom-right, bottom-left of the text area as it sits on the surface) kept
    inside `limit` (the picture). None, or anything malformed, crossed or flat -> None: the text is then set at
    `center`."""
    fallback = None
    if v is None:
        return fallback
    if isinstance(v, (list, tuple)) and len(v) == 8 and all(isinstance(c, (int, float)) for c in v):
        v = [v[0:2], v[2:4], v[4:6], v[6:8]]
    if not (isinstance(v, (list, tuple)) and len(v) == 4):
        clamps.append("quad: not 4 points; not used (the text is set at the centre)")
        return fallback
    pts, moved = [], 0
    for pt in v:
        if isinstance(pt, dict):
            pt = [pt.get("x"), pt.get("y")]
        ok = isinstance(pt, (list, tuple)) and len(pt) >= 2 and all(
            isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) for c in pt[:2])
        if not ok:
            clamps.append("quad: a point is not [x, y]; not used (the text is set at the centre)")
            return fallback
        px, py = float(pt[0]), float(pt[1])
        cx, cy = min(max(px, limit[0]), limit[2]), min(max(py, limit[1]), limit[3])
        moved += (cx, cy) != (px, py)
        pts.append([round(cx, 1), round(cy, 1)])
    if moved:
        clamps.append("quad: %d point(s) outside the picture, pulled back in" % moved)
    # it must be a convex four-sided shape with an area, corners in order (clockwise on screen)
    cross = []
    for i in range(4):
        a, b, c = pts[i], pts[(i + 1) % 4], pts[(i + 2) % 4]
        cross.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    area = abs(sum(pts[i][0] * pts[(i + 1) % 4][1] - pts[(i + 1) % 4][0] * pts[i][1] for i in range(4))) / 2.0
    if area < 16 or not (all(c > 0 for c in cross) or all(c < 0 for c in cross)):
        clamps.append("quad: crossed or flat; not used (the text is set at the centre)")
        return fallback
    return pts


def _break(words, n, joiner):
    """`words` in n runs of about equal length (greedy on the running length)."""
    total = sum(len(w) for w in words) + len(joiner) * (len(words) - 1)
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        left_runs = n - len(out) - 1
        left_words = len(words) - i - 1
        if left_runs > 0 and left_words >= left_runs and (
                len(joiner.join(cur)) >= total / float(n) - 0.5 * len(w) or left_words == left_runs):
            out.append(joiner.join(cur))
            cur = []
    if cur:
        out.append(joiner.join(cur))
    return out


def split_lines(text, bw=4.0, bh=1.0, vertical=False, max_lines=4):
    """The translation in the number of lines (columns when vertical) that lets the letters be largest in a bw x bh
    area: the harness's fallback when a model sends no usable `lines`."""
    text = (text or "").strip()
    if not text:
        return [""]
    if vertical:
        units, joiner = [c for c in text if not c.isspace()], ""
    else:
        units, joiner = text.split(), " "
    wide = 1.0 if letter_spec.script_of(text) != "latin" else 0.62            # a letter's width per letter height
    best, best_cap = None, -1.0
    for n in range(1, min(max_lines, len(units)) + 1):
        cand = _break(units, n, joiner)
        longest = max(len(c) for c in cand)
        if vertical:
            cap = min(bw / (len(cand) * 1.45), bh / (longest * 1.15))
        else:
            cap = min(bh / (len(cand) * 1.45 - 0.45), bw / (longest * wide))
        if cap > best_cap * 1.05:                                       # more lines only when clearly better
            best, best_cap = cand, cap
    return best


def lines_of(v, translation, clamps, bw=4.0, bh=1.0, vertical=False):
    def clean(s):
        s = re.sub(r"<[^>]*>", "", str(s))
        return re.sub(r"[\x00-\x1f\x7f]+", " ", s).strip()[:LINE_MAX]

    if isinstance(v, str):
        v = v.split("\n")
    out = [clean(s) for s in v] if isinstance(v, (list, tuple)) else []
    out = [s for s in out if s]
    if not out:
        if v is not None:
            clamps.append("lines: empty; the translation was split instead")
        out = split_lines(translation, bw, bh, vertical)
    if len(out) > MAX_LINES:
        clamps.append("lines: %d lines, kept the first %d" % (len(out), MAX_LINES))
        out = out[:MAX_LINES]
    return out


def coerce(raw, piece):
    """Any value -> (spec, clamps). The spec holds every field, in picture pixels."""
    clamps = []
    if not isinstance(raw, dict):
        raw = {}
        clamps.append("answer: not a JSON object; every field fell back")
    f = letter_spec.frame_for(piece["box"], piece["page_w"], piece["page_h"])
    W, H = f["size"]
    s = f["scale"]
    box = [float(v) for v in f["box"]]
    limit = [0.0, 0.0, float(W), float(H)]
    bw, bh = box[2] - box[0], box[3] - box[1]
    seen = piece.get("letter_height_px")   # when the caller knows the original's letter size, it is the best default
    c = raw.get("center", raw.get("centre"))
    if isinstance(c, dict):
        c = [c.get("x"), c.get("y")]
    if not (isinstance(c, (list, tuple)) and len(c) >= 2):
        if c is not None:
            clamps.append("center: not [x, y]; used the middle of the box")
        c = [None, None]
    center = [round(num(c[0], 0.0, float(W), (box[0] + box[2]) / 2.0, clamps, "center.x"), 1),
              round(num(c[1], 0.0, float(H), (box[1] + box[3]) / 2.0, clamps, "center.y"), 1)]

    weight = raw.get("weight")
    if isinstance(weight, str):
        w = weight.strip().lower()
        weight = {"light": 1, "thin": 1, "regular": 2, "normal": 2, "medium": 2, "bold": 3, "semibold": 3, "heavy": 4,
                  "black": 4, "extrabold": 4}.get(w, weight)
    if isinstance(weight, (int, float)) and not isinstance(weight, bool) and weight > 4:
        weight = 1 if weight < 350 else 2 if weight < 550 else 3 if weight < 750 else 4      # a CSS 100..900 weight
    outline = raw.get("outline")
    if isinstance(outline, dict):
        outline = {"color": colour(outline.get("color", outline.get("colour")), "#ffffff", clamps, "outline.color"),
                   "width_px": round(num(outline.get("width_px", outline.get("width")), 0.0,
                                         min(LIMITS["outline_width"][1], 0.25 * min(bw, bh) + 2 * s), 0.0,
                                         clamps, "outline.width_px"), 1)}
        if outline["width_px"] <= 0:
            outline = None
    elif outline not in (None, False):
        clamps.append("outline: not an object; none")
        outline = None
    else:
        outline = None
    shadow = raw.get("shadow")
    if isinstance(shadow, dict):
        far = min(LIMITS["shadow"][1], 0.5 * min(bw, bh) + 2 * s)
        shadow = {"color": colour(shadow.get("color", shadow.get("colour")), "#000000", clamps, "shadow.color"),
                  "dx": round(num(shadow.get("dx"), -far, far, 2.0 * s, clamps, "shadow.dx"), 1),
                  "dy": round(num(shadow.get("dy"), -far, far, 2.0 * s, clamps, "shadow.dy"), 1)}
    elif shadow not in (None, False):
        clamps.append("shadow: not an object; none")
        shadow = None
    else:
        shadow = None
    lo = max(LIMITS["letter_height"][0], 4.0 * s)
    hi = min(LIMITS["letter_height"][1], max(lo, 0.9 * max(W, H)))
    writing = pick(raw.get("writing"), WRITINGS, "horizontal", clamps, "writing")
    spec = {
        "plan": re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw.get("plan") or ""))[:400],     # the model's own working: kept, not drawn
        "face": pick(raw.get("face"), FACES, "comic", clamps, "face"),
        "weight": int(num(weight, LIMITS["weight"][0], LIMITS["weight"][1], 3, clamps, "weight")),
        "italic": raw.get("italic") is True,
        "case": pick(raw.get("case"), CASES, "as_is", clamps, "case"),
        "fill": colour(raw.get("fill"), "#000000", clamps, "fill"),
        "outline": outline,
        "shadow": shadow,
        "center": center,
        "quad": quad_of(raw.get("quad"), box, limit, clamps),
        "bend": round(num(raw.get("bend"), LIMITS["bend"][0], LIMITS["bend"][1], 0.0, clamps, "bend"), 3),
        "angle_deg": round(num(raw.get("angle_deg"), LIMITS["angle"][0], LIMITS["angle"][1], 0.0, clamps, "angle_deg"), 2),
        "letter_height_px": round(num(raw.get("letter_height_px"), lo, hi,
                                      max(lo, min(hi, float(seen))) if seen else max(lo, min(0.5 * min(bw, bh), 40.0 * s)),
                                      clamps, "letter_height_px"), 1),
        "lines": lines_of(raw.get("lines"), piece.get("translation") or "", clamps, bw, bh, writing == "vertical"),
        "align": pick(raw.get("align"), ALIGNS, "center", clamps, "align"),
        "tracking": round(num(raw.get("tracking"), LIMITS["tracking"][0], LIMITS["tracking"][1], 0.0, clamps,
                                  "tracking"), 3),
        "writing": writing,
    }
    if raw.get("italic") is not None and not isinstance(raw.get("italic"), bool):
        clamps.append("italic: not true / false; used false")
    if spec["case"] == "upper":
        spec["lines"] = [ln.upper() for ln in spec["lines"]]
    return spec, clamps


def load_schema():
    """The JSON schema this gate's limits follow, for an agent's guidance and the docs (read-only data)."""
    with open(os.path.join(HERE, "letter_spec_schema.json"), encoding="utf-8") as fh:
        return json.load(fh)
