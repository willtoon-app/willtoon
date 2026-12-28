# SPDX-License-Identifier: AGPL-3.0-only
"""letter_spec: the spec / SVG lettering renderer on made-up lines (no models, no network, CPU only).

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_letter_spec.py

What is checked, and why each check is here:
  - the frame round a line: room along the lettering and across it, never off the page, the box mapped into the crop;
  - the spec arm draws at the size asked for (the letter height is a capital's height, measured, not the em size), the
    fill colour lands where it should, and the layer is exactly the frame's crop (that is the shape the app pastes);
  - line breaks, alignment, tracking, vertical writing, outline, shadow, a bend and a quad all change the drawing in the
    direction they should, and none of them crashes;
  - the spec is checked before drawing: an unknown face, no lines, an absurd size and a missing centre are refused with a
    message that names the field (the agent gets that message back);
  - faces resolve to the app's OWN fonts for Latin, Korean and CJK text (the app must not depend on the machine's fonts
    for a shipped face), and a face name a model may write in another case / with spaces still resolves;
  - the SVG arm: if the system python has librsvg it draws, else it says so plainly (the test does not fail on a machine
    without it); a drawing that carries a script, an external reference or an event handler is refused;
  - the look measure (describe): ink, bbox, colour and a letter size read back from a drawing; and a lettering drawn at
    20 px reads back near 20 px (the review step's measuring stick must agree with the drawing).
"""
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from transapp.worker import letter_spec as L  # noqa: E402

passed = failed = 0


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


def alpha(layer):
    return np.asarray(layer.convert("RGBA"))[:, :, 3]


def ink_box(layer, floor=32):
    a = alpha(layer)
    ys, xs = np.nonzero(a > floor)
    if len(ys) == 0:
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def _second_band_x(layer):
    """The left edge of the SECOND line's ink (the lines are separated by empty rows): for the alignment check, where the
    block's own bbox is dominated by the long first line."""
    a = alpha(layer) > 32
    rows = np.nonzero(a.any(axis=1))[0]
    bands, start, prev = [], rows[0], rows[0]
    for y in rows[1:]:
        if y > prev + 1:
            bands.append((start, prev))
            start = y
        prev = y
    bands.append((start, prev))
    if len(bands) < 2:
        return -1
    y0, y1 = bands[1]
    return int(np.nonzero(a[y0:y1 + 1].any(axis=0))[0].min())


def raised(fn, kind):
    """-> the exception `fn` raises of class `kind` (or None): the tests care about the message, not a traceback."""
    try:
        fn()
    except kind as e:
        return e
    except Exception:
        return None
    return None


# ---------------------------------------------------------------- the frame
def test_frame():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    x1, y1, x2, y2 = f["crop"]
    check("frame: crop_size is the crop's own size", f["crop_size"] == [x2 - x1, y2 - y1], f)
    check("frame: the crop holds the line's box with room on every side",
          x1 < 200 and y1 < 300 and x2 > 500 and y2 > 380, f["crop"])
    check("frame: the crop never leaves the page",
          0 <= x1 and 0 <= y1 and x2 <= 1000 and y2 <= 1500, f["crop"])
    check("frame: scale is an integer 1..4", isinstance(f["scale"], int) and 1 <= f["scale"] <= 4, f["scale"])
    check("frame: the box maps into the crop's own pixels",
          abs(f["box"][0] - (200 - x1) * f["scale"]) < 0.5 and abs(f["box"][2] - (500 - x1) * f["scale"]) < 0.5, f["box"])
    # a line at the page's edge: the crop is clipped, never negative
    g = L.frame_for([0, 0, 60, 20], 1000, 1500)
    check("frame: a line at the edge gives no negative crop", g["crop"][0] >= 0 and g["crop"][1] >= 0, g["crop"])
    # a longer translation needs room along the line: a wide box gets more room sideways than above
    w = L.frame_for([100, 100, 500, 140], 2000, 2000)
    check("frame: a wide line gets room along its length", (w["crop"][2] - 500) >= (w["crop"][3] - 140), w["crop"])
    check("frame: crop_size matches a (w, h) frame for render", L._frame_of(w)[0] == tuple(w["crop_size"]))


# ---------------------------------------------------------------- the spec arm
def test_spec_draw():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    spec = {"lines": ["Hello there"], "face": "comic", "letter_height_px": 60, "center": [330, 340],
            "fill": "#c02020"}
    layer, log = L.render_spec(spec, f)
    check("spec: the layer is exactly the frame's crop", layer.size == tuple(f["crop_size"]), layer.size)
    check("spec: the drawing has ink", (alpha(layer) > 32).sum() > 100, int((alpha(layer) > 32).sum()))
    check("spec: shrunk is 1.0 at a size that fits", log["shrunk"] == 1.0, log)
    check("spec: the letter height drawn is the one asked for",
          abs(log["letter_height_drawn_px"] - 60) < 0.05, log["letter_height_drawn_px"])
    check("spec: placed is center without a quad", log["placed"] == "center", log["placed"])
    check("spec: nothing is lost beyond the picture", log["lost_share"] == 0.0, log["lost_share"])
    # the fill colour is the colour drawn (in the ink's core)
    rgb = np.asarray(layer.convert("RGBA"))[:, :, :3].astype(int)
    core = np.asarray(layer.convert("RGBA"))[:, :, 3] > 200
    got = np.median(rgb[core], axis=0) if core.sum() else np.array([0, 0, 0])
    check("spec: the fill colour is the one asked for", abs(got[0] - 0xC0) <= 12 and abs(got[1] - 0x20) <= 12,
          list(got))
    # the letter height is a capital's height, not the em size: two sizes must differ by about the ratio asked
    a, _ = L.render_spec({"lines": ["H"], "letter_height_px": 40, "center": [330, 340]}, f)
    b, _ = L.render_spec({"lines": ["H"], "letter_height_px": 80, "center": [330, 340]}, f)
    ha = ink_box(a)[3] - ink_box(a)[1]
    hb = ink_box(b)[3] - ink_box(b)[1]
    check("spec: twice the letter height draws about twice as tall", 1.8 <= hb / float(ha) <= 2.2, (ha, hb))


def test_spec_lines_and_style():
    f = L.frame_for([200, 300, 500, 500], 1000, 1500)
    one, _ = L.render_spec({"lines": ["one line"], "letter_height_px": 40, "center": [330, 340]}, f)
    two, _ = L.render_spec({"lines": ["one line", "two line"], "letter_height_px": 40, "center": [330, 340]}, f)
    check("spec: two lines are taller than one", ink_box(two)[3] - ink_box(two)[1] > ink_box(one)[3] - ink_box(one)[1])
    # alignment: left / right move the ink's edge
    left, _ = L.render_spec({"lines": ["MMMM", "M"], "align": "left", "letter_height_px": 40,
                             "center": [330, 340]}, f)
    right, _ = L.render_spec({"lines": ["MMMM", "M"], "align": "right", "letter_height_px": 40,
                              "center": [330, 340]}, f)
    check("spec: align left and right put the short line on opposite sides",
          _second_band_x(left) < _second_band_x(right), (_second_band_x(left), _second_band_x(right)))
    # tracking widens the line
    tight, _ = L.render_spec({"lines": ["abcd"], "letter_height_px": 40, "center": [330, 340]}, f)
    wide, _ = L.render_spec({"lines": ["abcd"], "tracking": 0.5, "letter_height_px": 40, "center": [330, 340]}, f)
    check("spec: tracking widens the line", ink_box(wide)[2] - ink_box(wide)[0] > ink_box(tight)[2] - ink_box(tight)[0])
    # vertical writing: taller than wide, and the columns run right to left
    ver, vlog = L.render_spec({"lines": ["abcd"], "writing": "vertical", "letter_height_px": 40,
                               "center": [330, 340]}, f)
    check("spec: vertical writing is taller than wide",
          (ink_box(ver)[3] - ink_box(ver)[1]) > (ink_box(ver)[2] - ink_box(ver)[0]), ink_box(ver))
    check("spec: vertical writing is placed at the centre", vlog["placed"] == "center")
    # outline and shadow add ink
    plain, _ = L.render_spec({"lines": ["out"], "letter_height_px": 40, "center": [330, 340]}, f)
    outl, _ = L.render_spec({"lines": ["out"], "letter_height_px": 40, "center": [330, 340],
                             "outline": {"width_px": 3, "color": "#ffffff"}}, f)
    shad, _ = L.render_spec({"lines": ["out"], "letter_height_px": 40, "center": [330, 340],
                             "shadow": {"dx": 6, "dy": 6, "color": "#000000"}}, f)
    check("spec: an outline adds ink", (alpha(outl) > 32).sum() > (alpha(plain) > 32).sum())
    check("spec: a shadow adds ink", (alpha(shad) > 32).sum() > (alpha(plain) > 32).sum())
    # a bend lifts the middle: the ink's top edge rises at the middle of the line
    flat, _ = L.render_spec({"lines": ["bending line"], "letter_height_px": 40, "center": [330, 340]}, f)
    bent, blog = L.render_spec({"lines": ["bending line"], "letter_height_px": 40, "center": [330, 340],
                                "bend": 0.5}, f)
    check("spec: a bend changes the drawing", ink_box(bent)[1] <= ink_box(flat)[1], (ink_box(flat), ink_box(bent)))
    # a quad places the text in perspective
    quad, qlog = L.render_spec({"lines": ["perspective"], "letter_height_px": 30,
                                "quad": [[260, 320], [460, 310], [470, 400], [250, 410]]}, f)
    check("spec: a quad is placed as a quad", qlog["placed"] == "quad", qlog["placed"])
    check("spec: a quad draws ink inside the crop", ink_box(quad) is not None)


def test_size_by_script():
    """Finding 1: a full letter of the TEXT's own script is the size asked for, within 5 %, and the log reports the
    height actually drawn (not the one asked)."""
    f = L.frame_for([100, 100, 300, 300], 1200, 1200)
    cases = [("Hangul", "\uc548\ub155\ud558\uc138\uc694", "ko", "\uad6d"),
             ("kana", "\u3053\u3093\u306b\u3061\u306f", "ja", "\u56fd"),
             ("Han", "\u4f60\u597d\u6f22\u5b57", "zh-hans", "\u56fd"),
             ("Latin", "Hello", "en", "H"),
             ("Cyrillic", "\u041f\u0440\u0438\u0432\u0435\u0442", "ru", "\u041d")]
    table = []
    for name, text, lang, want_probe in cases:
        for asked in (20, 40, 80):
            _layer, log = L.render_spec({"lines": [text], "letter_height_px": asked, "center": [200, 200]}, f, lang)
            got = log["letter_height_drawn_px"]
            table.append((name, asked, got))
            check("size: %s at %d px is drawn within 5 %%" % (name, asked),
                  abs(got - asked) <= 0.05 * asked, (asked, got))
            check("size: %s is measured on its own script's letter" % name, log["probe"] == want_probe, log["probe"])
            check("size: %s logs the height asked for beside the drawn one" % name,
                  log["letter_height_asked_px"] == asked, log["letter_height_asked_px"])
    # the logged height is measured from the font, not copied from the ask: a capital-only line's ink IS that height
    layer, log = L.render_spec({"lines": ["H"], "letter_height_px": 40, "center": [200, 200]}, f, "en")
    # the layer is returned at the crop's PAGE size, so the ink in layer pixels is the logged height divided by the scale
    ink = _layer_ink_height(layer)
    want = log["letter_height_drawn_px"] / float(f["scale"])
    check("size: a capital-only line's ink agrees with the logged height",
          abs(ink - want) <= max(1.0, 0.1 * want), (ink, want, log["letter_height_drawn_px"], f["scale"]))
    # a face whose letters are not a capital (asked for a size that a CJK probe measures) still logs what it drew
    _l2, log2 = L.render_spec({"lines": ["\u3053\u3093\u306b\u3061\u306f"], "letter_height_px": 40,
                               "center": [200, 200]}, f, "ja")
    check("size: the kana line's log is the measured height, not the ask",
          log2["letter_height_drawn_px"] != 0 and log2["letter_height_asked_px"] == 40,
          (log2["letter_height_drawn_px"], log2["letter_height_asked_px"]))
    globals()["SIZE_TABLE"] = table


def _layer_ink_height(layer):
    """The ink height of the WHOLE layer (all letters), in layer pixels."""
    a = np.asarray(layer.convert("RGBA"))[:, :, 3]
    ys, _xs = np.nonzero(a > 32)
    return int(ys.max() - ys.min() + 1) if len(ys) else 0


def test_numbers_are_clamped():
    """Finding 4: render_spec clamps or refuses every number ITSELF (the limits come from spec_gate), never a PIL error."""
    f = L.frame_for([100, 100, 300, 160], 800, 1200)
    good = {"lines": ["Hi"], "letter_height_px": 40, "center": [200, 130]}
    wild = [("outline.width_px", {"outline": {"width_px": 1e7}}),
            ("tracking", {"tracking": 1e6}),
            ("center", {"center": [1e12, 1e12]}),
            ("letter_height_px", {"letter_height_px": 1e9}),
            ("bend", {"bend": 1e9}),
            ("angle_deg", {"angle_deg": 1e9}),
            ("shadow.dx", {"shadow": {"dx": 1e9}}),
            ("weight", {"weight": 1e9}),
            ("quad", {"quad": [[1e12, 1e12], [0, 0], [1, 1], [2, 2]]}),
            ("center-nan", {"center": [float("nan"), 0]}),
            ("center-inf", {"center": [float("inf"), 0]}),
            ("tracking-bool", {"tracking": True})]
    for name, patch in wild:
        spec = dict(good)
        spec.update(patch)
        try:
            L.render_spec(spec, f)
            outcome = "drew"
        except L.SpecError:
            outcome = "SpecError"
        except Exception as e:
            outcome = "OTHER:" + type(e).__name__
        check("clamp: a wild %s gives SpecError or a draw, never another error" % name,
              outcome in ("drew", "SpecError"), (name, outcome))
    # a value just inside the limit still draws, and the shared limits are the ones spec_gate uses
    from transapp.worker import spec_gate as G
    check("clamp: the renderer's limits ARE spec_gate's", L._limits() is G.LIMITS, L._limits())
    lo, hi = G.LIMITS["letter_height"]
    check("clamp: the top of the letter height range draws",
          _draws({"lines": ["Hi"], "letter_height_px": hi, "center": [200, 130]}, f))
    check("clamp: one above the letter height range is refused",
          raised(lambda: L.render_spec({"lines": ["Hi"], "letter_height_px": hi + 1, "center": [200, 130]}, f),
                 L.SpecError) is not None)
    # too many lines / too long a line are refused rather than drawn
    check("clamp: too many lines are refused",
          raised(lambda: L.render_spec({"lines": ["x"] * (G.MAX_LINES + 1), "letter_height_px": 40,
                                        "center": [200, 130]}, f), L.SpecError) is not None)
    check("clamp: too long a line is refused",
          raised(lambda: L.render_spec({"lines": ["x" * (G.LINE_MAX + 1)], "letter_height_px": 40,
                                        "center": [200, 130]}, f), L.SpecError) is not None)
    # a colour that is not a colour is a SpecError, not a ValueError from int()
    check("clamp: a bad colour is a SpecError",
          raised(lambda: L.render_spec({"lines": ["Hi"], "letter_height_px": 40, "center": [200, 130],
                                        "fill": "not-a-colour"}, f), L.SpecError) is not None)


def _draws(spec, frame):
    try:
        L.render_spec(spec, frame)
        return True
    except Exception:
        return False


def test_canvas_cap():
    """Finding 5: the supersampled canvas is at most 40 MP; a very large frame lowers the supersampling."""
    check("cap: the cap is 40 MP", L.CANVAS_MAX_PX == 40_000_000, L.CANVAS_MAX_PX)
    for (w, h) in ((800, 300), (1000, 1000), (2000, 2000), (4000, 4000), (8000, 5000)):
        ss = L._ss_for(w, h)
        check("cap: a %dx%d frame stays within 40 MP" % (w, h), w * ss * h * ss <= L.CANVAS_MAX_PX, (w, h, ss))
        check("cap: a %dx%d frame still supersamples at least once" % (w, h), ss >= 1, ss)
    check("cap: a small frame keeps the full 3x", L._ss_for(800, 300) == 3, L._ss_for(800, 300))
    check("cap: a 4000 x 4000 frame lowers it", L._ss_for(4000, 4000) < 3, L._ss_for(4000, 4000))
    # and such a frame really draws, with the canvas inside the cap
    big = {"crop": [0, 0, 4000, 4000], "scale": 1, "size": [4000, 4000], "crop_size": [4000, 4000],
           "box": [100, 100, 300, 200]}
    ss = L._ss_for(*big["crop_size"])
    check("cap: the 4000 x 4000 canvas is within the cap", 4000 * ss * 4000 * ss <= L.CANVAS_MAX_PX, ss)
    layer, log = L.render_spec({"lines": ["Big frame"], "letter_height_px": 60, "center": [2000, 2000]}, big)
    check("cap: a 4000 x 4000 frame draws", layer.size == (4000, 4000), layer.size)
    check("cap: it still letters at the size asked", abs(log["letter_height_drawn_px"] - 60) <= 0.05 * 60,
          log["letter_height_drawn_px"])


def test_svg_available_cached():
    """Nit: svg_available() asks the system Python once per process, not on every call."""
    L._AVAIL.clear()
    first = L.svg_available("")
    check("cache: the answer is remembered", ("", L.RASTER_PY) in L._AVAIL, list(L._AVAIL))
    calls = []
    orig = L._svg_available_uncached
    L._svg_available_uncached = lambda *a, **k: (calls.append(1), first)[1]
    try:
        for _ in range(5):
            L.svg_available("")
    finally:
        L._svg_available_uncached = orig
    check("cache: five more calls ask nothing", len(calls) == 0, len(calls))
    check("cache: the cached answer is the same", L.svg_available("") == first, L.svg_available(""))
    # configure() drops the cache, so a new interpreter is asked about
    before = dict(L._AVAIL)
    L.configure(raster_py=L.RASTER_PY)
    check("cache: configure() forgets the old answer", L._AVAIL != before or not before, L._AVAIL)


def test_docstring_published():
    """Nit: the module text must not name an internal scratch path (the file is published)."""
    doc = L.__doc__ or ""
    check("doc: the module has a docstring", len(doc) > 200, len(doc))
    # no path of the machine it was written on: no absolute path, no hidden (dot) folder
    bad = re.findall(r"(?<![\w.])/(?:home|media|mnt|tmp|Users|root)/\S*|(?<![\w])\.[A-Za-z_][\w-]*/", doc)
    check("doc: the docstring names no absolute path or dot-folder", not bad, bad)
    check("doc: the docstring says the lettering test harness", "lettering test harness" in doc, doc[:120])


def test_spec_refuses_bad():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    good = {"lines": ["x"], "letter_height_px": 40, "center": [330, 340]}
    for field, bad, must_say in (
            ("face", {"face": "nonexistent"}, "face"),
            ("lines", {"lines": []}, "lines"),
            ("blank", {"lines": ["  "]}, "text"),
            ("height", {"letter_height_px": 0}, "letter_height_px"),
            ("huge", {"letter_height_px": 99999}, "letter_height_px"),
            ("center", {"center": None}, "center"),
            ("writing", {"writing": "diagonal"}, "writing"),
            ("align", {"align": "justify"}, "align"),
    ):
        spec = dict(good)
        spec.update(bad)
        e = raised(lambda s=spec: L.render_spec(s, f), L.SpecError)
        check("spec refuses %s" % field, e is not None, bad)
        check("spec's message for %s names the field" % field, e is not None and must_say in str(e), e)
    for not_a_dict in ("just a string", 42, ["a", "list"], None):
        e = raised(lambda v=not_a_dict: L.render_spec(v, f), L.SpecError)
        check("spec refuses a non-object (%r)" % (not_a_dict,), e is not None)
    e = raised(lambda: L.render_spec({"lines": ["x"], "letter_height_px": 40, "center": [1, 1],
                                      "fill": "not-a-colour"}, f), L.SpecError)
    check("spec refuses a bad colour", e is not None)


def test_spec_does_not_change_the_callers_spec():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    spec = {"lines": ["x"], "letter_height_px": 40, "center": [330, 340]}
    before = dict(spec)
    L.render_spec(spec, f)
    check("spec: the caller's dict is left as it was", spec == before, spec)
    # lines as a string are split, in the returned log's own copy only
    layer, _log = L.render_spec({"lines": "one\ntwo", "letter_height_px": 40, "center": [330, 340]}, f)
    check("spec: a string of lines with a newline draws two lines", ink_box(layer) is not None)


# ---------------------------------------------------------------- faces and the app's own fonts
def test_faces():
    check("faces: the harness's nine names are all there",
          set(L.NAMES) == {"comic", "sans_bold", "serif", "handwritten", "brush", "pixel", "stencil", "rounded",
                           "shout"}, L.NAMES)
    check("faces: a name in another case / with a dash still resolves",
          L.canon_face("Sans-Bold") == "sans_bold" and L.canon_face("sans bold") == "sans_bold"
          and L.canon_face("  Comic ") == "comic", (L.canon_face("Sans-Bold"), L.canon_face("  Comic ")))
    check("faces: an unknown name does not resolve", L.canon_face("wingdings-of-doom") is None)
    # a line with kana is Japanese (kana exist only in Japanese); Han only is "cjk", the caller's language decides
    check("faces: script_of reads Latin, Korean, kana, Han, Cyrillic and Greek",
          (L.script_of("hello"), L.script_of("\uc548\ub155"), L.script_of("\u3053\u3093"),
           L.script_of("\u6f22\u5b57"), L.script_of("\u041f\u0440\u0438\u0432\u0435\u0442"),
           L.script_of("\u0391\u03b8\u03ae\u03bd\u03b1"))
          == ("latin", "ko", "kana", "cjk", "cyrillic", "greek"),
          (L.script_of("hello"), L.script_of("\uc548\ub155"), L.script_of("\u3053\u3093"),
           L.script_of("\u6f22\u5b57"), L.script_of("\u041f\u0440\u0438\u0432\u0435\u0442"),
           L.script_of("\u0391\u03b8\u03ae\u03bd\u03b1")))
    # every face names a known app font key for every target family
    bad = []
    for name in L.NAMES:
        for col in L.COLS:
            key = L.FACES[name][L.COLS.index(col)]
            if key is not None and not L.fonts.known(key):
                bad.append((name, col, key))
    check("faces: every named font key is one the app knows", not bad, bad)
    # face_table is the guidance table: name, one key per column, and what the face is for
    rows = L.face_table()
    check("faces: face_table has a row per face", len(rows) == len(L.NAMES), len(rows))
    check("faces: face_table has a column per target family plus the description",
          all(len(r) == len(L.COLS) + 2 for r in rows), [len(r) for r in rows[:1]])
    check("faces: face_table's rows say what each face is for", all(r[-1] for r in rows), rows[:1])
    # a face whose key cannot draw a character is handed to fonts.covering(): no character is ever dropped
    dropped = []
    for name in L.NAMES:
        for text, lang in (("Hello", "en"), ("\uc548\ub155\ud558\uc138\uc694 \ud7a3", "ko"),
                           ("\u3053\u3093\u306b\u3061\u306f\u6f22\u5b57", "ja"),
                           ("\u4f60\u597d\u6f22\u5b57", "zh-hans"), ("\u4f60\u597d\u6f22\u5b57", "zh-hant"),
                           ("\u041f\u0440\u0438\u0432\u0435\u0442 \u0401\u0436", "ru")):
            key = L.fonts.covering(text, L.face_key(name, text, lang), L.lang_col(lang)[1])
            if L.fonts.missing(text, key, L.lang_col(lang)[1]):
                dropped.append((name, lang, L.fonts.missing(text, key, L.lang_col(lang)[1])))
    check("faces: no character is dropped for any face and language", not dropped, dropped)


def test_faces_per_language():
    """Finding 2: a target language chooses its own face column. Japanese text never uses a zh_ key, and the reverse."""
    ja_text, zhs_text, zht_text = "\u3053\u3093\u306b\u3061\u306f\u6f22\u5b57", "\u4f60\u597d\u6c49\u5b57", "\u4f60\u597d\u6f22\u5b57"
    # ja: every face names a ja_ key wherever it has a Japanese column
    bad = []
    for name in L.NAMES:
        ja_key = L.FACES[name][L.COLS.index("ja")]
        if ja_key is not None and not ja_key.startswith("ja_"):
            bad.append((name, ja_key))
    check("lang: a Japanese column only ever names ja_ keys", not bad, bad)
    # R5a: and the same over the HOSTED view - a shipped neighbour of the ja column must be a ja_ face, never a Chinese
    # one standing in for Japanese (the round-2 defect: pixel and handwritten drew zh_comic for Japanese on hosted)
    bad = []
    for name in L.NAMES:
        if L.FACES[name][L.COLS.index("ja")] is None:
            continue
        for lang in ("ja",):
            key = L.face_key(name, "\u3053\u3093\u306b\u3061\u306f", lang, shipped_only=True)
            if not key.startswith("ja_"):
                bad.append((name, key))
    check("r5a: the hosted ja column only ever names ja_ keys", not bad, bad)
    # the table, and the neighbour table itself, must agree (a Chinese key there would be a silent leak)
    bad = [(n, r[L.COLS.index("ja")]) for n, r in L.SHIPPED_NEIGHBOUR.items()
           if r[L.COLS.index("ja")] is not None and not r[L.COLS.index("ja")].startswith("ja_")]
    check("r5a: SHIPPED_NEIGHBOUR's ja column is ja_ only", not bad, bad)
    # zhs / zht: their own columns
    for col in ("zhs", "zht"):
        bad = []
        for name in L.NAMES:
            k = L.FACES[name][L.COLS.index(col)]
            if k is not None and not (k.startswith(col + "_") or k.startswith("zh_")):
                bad.append((name, k))
        check("lang: the %s column only names %s_ / zh_ keys" % (col, col), not bad, bad)
    check("lang: the ja or zhs / zht columns never hand Japanese a zh_ key",
          all(not (L.FACES[n][L.COLS.index("ja")] or "").startswith(("zhs_", "zht_")) for n in L.NAMES))
    # face_key follows the language, not the text's script
    for lang, want_prefix in (("ja", ("ja_",)), ("zh-hans", ("zhs_", "zh_")), ("zh-hant", ("zht_", "zh_"))):
        for name in L.NAMES:
            k = L.face_key(name, ja_text, lang)
            if k is not None and not k.startswith(want_prefix):
                check("lang: face_key(%s, %s) names its own column" % (name, lang), False, k)
    # every target language the app has resolves to a column and a key for every face
    bad = []
    for lang in L.LANG_COL:
        col, fontlang = L.lang_col(lang)
        for name in L.NAMES:
            k = L.face_key(name, "Hello", lang)
            if not k or not L.fonts.known(k):
                bad.append((lang, name, k))
    check("lang: every target language gives every face a known key", not bad, bad[:3])
    check("lang: an unknown language falls back to the text's script", L.lang_col("klingon") == (None, None))
    # a face with no column for a language falls back to that language's default face (and says so by the key)
    check("lang: brush has no Traditional Chinese style", L.FACES["brush"][L.COLS.index("zht")] is None)
    k = L.face_key("brush", zht_text, "zh-hant")
    check("lang: brush on a zht target falls back to a real zht key", k and k.startswith(("zht_", "zh_")), k)
    # the renderer's log names the font key AND the language its fonts came from, for a Japanese and a Chinese line
    f = L.frame_for([100, 100, 300, 200], 800, 1200)
    spec = {"lines": ["\u3053\u3093\u306b\u3061\u306f"], "face": "comic", "letter_height_px": 40,
            "center": [200, 150]}
    _l, log = L.render_spec(spec, f, "ja")
    check("lang: a Japanese line is lettered in a ja_ key", log["font_key"].startswith("ja_"), log["font_key"])
    check("lang: the log says the fonts came from the Japanese set", log["font_lang"] == "ja", log["font_lang"])
    _l2, log2 = L.render_spec({"lines": [zhs_text], "face": "comic", "letter_height_px": 40, "center": [200, 150]},
                              f, "zh-hans")
    check("lang: a Simplified Chinese line is lettered in a zhs_ key", log2["font_key"].startswith(("zhs_", "zh_")),
          log2["font_key"])
    # left out: the text's script decides; kana is Japanese (never a Chinese face), Han only is Chinese
    _l3, log3 = L.render_spec(spec, f)
    check("lang: left out, kana text is lettered in a Japanese face", log3["font_key"].startswith("ja_"),
          log3["font_key"])
    _l5, log5 = L.render_spec({"lines": ["\u6f22\u5b57"], "face": "comic", "letter_height_px": 40,
                               "center": [200, 150]}, f)
    check("lang: left out, Han-only text is lettered in a Chinese face", log5["font_key"].startswith(("zhs_", "zh_")),
          log5["font_key"])
    # a lang given in the spec is honoured when the argument is not
    spec2 = dict(spec)
    spec2["lang"] = "ko"
    _l4, log4 = L.render_spec(spec2, f)
    check("lang: a lang in the spec is used", log4["font_lang"] == "ko", log4["font_lang"])


# ---------------------------------------------------------------- the SVG arm
SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">'
       '<text x="10" y="55" font-family="sans-serif" font-size="50" fill="#000000">Hi</text></svg>')


def test_svg():
    ok, why = L.svg_available()
    check("svg: svg_available says yes or gives a plain reason", isinstance(ok, bool) and (ok or why), (ok, why))
    if not ok:
        e = raised(lambda: L.render_svg(SVG, (200, 80)), L.SvgUnavailable)
        check("svg: without librsvg render_svg raises SvgUnavailable", e is not None)
        check("svg: the reason is a plain sentence", e is not None and len(str(e)) > 10, e)
        return
    img = L.render_svg(SVG, (200, 80))
    check("svg: draws exactly the size asked for", img.size == (200, 80), img.size)
    check("svg: the drawing has ink", (np.asarray(img)[:, :, 3] > 32).sum() > 50)
    # the sanitised bytes are what the rasteriser takes: text in, bytes out
    data = L.sanitize_svg(SVG)
    check("svg: sanitize_svg gives bytes", isinstance(data, bytes) and data.startswith(b"<svg"), type(data))
    for bad, what in (('<svg xmlns="x"><script>alert(1)</script></svg>', "a script"),
                      ('<svg xmlns="x"><image href="http://example.invalid/a.png"/></svg>', "an external reference"),
                      ('<svg xmlns="x" onload="alert(1)"/>', "an event handler"),
                      ("no drawing here at all", "no <svg>")):
        e = raised(lambda b=bad: L.sanitize_svg(b), L.SpecError)
        check("svg: refuses %s" % what, e is not None, bad)
    # the pre-check refuses nothing the real gate (svg_safe) keeps: a <use> of "#id" is kept there under its budget
    check("svg: the pre-check lets a <use> of #id through", isinstance(
        L.sanitize_svg('<svg xmlns="x"><use href="#a"/></svg>'), bytes))
    e = raised(lambda: L.render_svg(SVG, (0, 80)), L.SpecError)
    check("svg: refuses a zero-sized canvas", e is not None)
    e = raised(lambda: L.render_svg("not svg", (10, 10)), L.SpecError)
    check("svg: refuses an answer with no drawing", e is not None)


def test_svg_layer():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    ok, _why = L.svg_available()
    if not ok:
        check("svg layer: skipped without librsvg", True)
        return
    layer, log = L.render_svg_layer(SVG, f)
    check("svg layer: the layer is the frame's crop", layer.size == tuple(f["crop_size"]), layer.size)
    check("svg layer: the log says it was drawn as a drawing", log["placed"] == "svg", log)


# ---------------------------------------------------------------- the look measure
def test_describe():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    base = Image.new("RGB", tuple(f["crop_size"]), (255, 255, 255))
    page, _layer, _log = L.render_page(f, {"lines": ["Measure me"], "letter_height_px": 60, "center": [330, 340],
                                            "fill": "#101010"}, base)
    d = L.describe(page, base)
    check("describe: finds the ink", d["ink_px"] > 100, d["ink_px"])
    check("describe: gives a bounding box", d["bbox"] and d["bbox"][2] > d["bbox"][0], d["bbox"])
    check("describe: reads the ink's colour as dark", d["colour"] and max(d["colour"]) < 120, d["colour"])
    check("describe: gives a letter size", d["tall"] and d["tall"] > 5, d["tall"])
    check("describe: gives a stroke thickness", d["stroke"] and d["stroke"] > 0, d["stroke"])
    check("describe: letter_size follows describe's own numbers",
          L.letter_size(d) == d["tall"], (L.letter_size(d), d["tall"]))
    # an empty page has no ink, and describe says so instead of guessing
    flat = Image.new("RGB", tuple(f["crop_size"]), (255, 255, 255))
    e = L.describe(flat, base)
    check("describe: an empty page reads as no ink", e["ink_px"] == 0 and e["bbox"] is None, e)
    # the measured letter height matches the height asked for (picture px -> page px through the frame's scale)
    want = 60.0 / f["scale"]
    got = d["tall"]
    check("describe: the letter size read back is near the size asked for (page px)", abs(got - want) <= max(2.0, 0.35 * want),
          (got, want))
    # ink outside a box is ignored when a box is given (the original's measure runs inside the line's box)
    box = [300, 250, 400, 320]
    inside = L.describe(page, base, box)
    check("describe: a box narrows the ink it measures", inside["ink_px"] <= d["ink_px"], (inside["ink_px"], d["ink_px"]))
    m, _a = L.ink_mask(page, base)
    check("ink_mask: the mask is boolean and the size of the pictures", m.dtype == bool and m.shape == (f["crop_size"][1],
                                                                                                       f["crop_size"][0]))


def test_measures_ported():
    """stacked_size, level_angle and original(): the measures the agent's facts are built on."""
    # --- stacked_size: a column of square letters, one under the other with a gap, is as wide as one letter
    m = np.zeros((60, 20), bool)
    for y in (5, 25, 45):
        m[y:y + 10, 5:15] = True
    check("measure: stacked_size reads one square letter's width", L.stacked_size(m) == 10.0, L.stacked_size(m))
    check("measure: stacked_size of no ink is None", L.stacked_size(np.zeros((10, 10), bool)) is None)
    check("measure: stacked_size of a speck is None", L.stacked_size(np.zeros((10, 10), bool) | False) is None)
    # two columns side by side are not "one letter per band": their bands are far wider than high
    wide = np.zeros((40, 40), bool)
    for y in (5, 20):
        wide[y:y + 10, 5:35] = True
    check("measure: stacked_size refuses bands that are columns", L.stacked_size(wide) is None, L.stacked_size(wide))
    # a band made of separate strokes (a letter in pieces) still counts once, because a band is a row run
    strokes = np.zeros((40, 20), bool)
    strokes[5:15, 5:8] = True
    strokes[5:15, 12:15] = True
    check("measure: stacked_size reads a letter made of two strokes", L.stacked_size(strokes) == 10.0,
          L.stacked_size(strokes))
    # describe() carries it, so a vertical line's letter size can be read from a drawing
    f = L.frame_for([100, 100, 300, 300], 1200, 1200)
    base = Image.new("RGB", tuple(f["crop_size"]), (255, 255, 255))
    layer, _log = L.render_spec({"lines": ["\u3053\u3093"], "writing": "vertical", "letter_height_px": 60,
                                 "center": [200, 200]}, f, "ja")
    page, _l, _lo = L.render_page(f, {"lines": ["\u3053\u3093"], "writing": "vertical", "letter_height_px": 60,
                                      "center": [200, 200]}, base, "ja")
    check("measure: describe() reports a stacked size for a vertical drawing",
          "stacked" in L.describe(page, base) and L.describe(page, base)["stacked"] is not None,
          L.describe(page, base).get("stacked"))
    # --- level_angle: a slanted bar is turned flat, a level one is left alone
    from PIL import ImageDraw
    sl = Image.new("L", (80, 80), 0)
    ImageDraw.Draw(sl).line([(10, 70), (70, 10)], fill=255, width=8)
    box = sl.getbbox()
    ang = L.level_angle(sl.crop(box))
    check("measure: level_angle turns a slanted line", abs(ang) >= 3, ang)
    check("measure: level_angle's turn really levels it", abs(ang) > 30, ang)
    fl = Image.new("L", (80, 80), 0)
    ImageDraw.Draw(fl).rectangle([10, 30, 70, 45], fill=255)
    check("measure: level_angle leaves a level line alone", L.level_angle(fl.crop(fl.getbbox())) == 0.0,
          L.level_angle(fl.crop(fl.getbbox())))
    check("measure: level_angle of a blank picture is 0", L.level_angle(Image.new("L", (5, 5), 0)) == 0.0)
    # --- original(): the letters the erasing removed are read from the source against the erased page
    src = Image.new("RGB", (120, 60), (255, 255, 255))
    ImageDraw.Draw(src).rectangle([20, 20, 90, 34], fill=(10, 10, 10))
    clean = Image.new("RGB", (120, 60), (255, 255, 255))
    d, mask, how = L.original(src, clean, None)
    check("measure: original() reads the erased letters", how == "erased", how)
    check("measure: original() finds their ink", d["ink_px"] > 100, d["ink_px"])
    check("measure: original() reads their colour as the letters'", d["colour"] and max(d["colour"]) < 60, d["colour"])
    check("measure: original() reads a letter height", d["tall"] and d["tall"] > 5, d["tall"])
    check("measure: original() gives back a mask of the crop's size", mask.shape == (60, 120), mask.shape)
    # a box narrows what is measured
    d2, _m2, _h2 = L.original(src, clean, [0, 0, 60, 60])
    check("measure: original() honours the box", d2["ink_px"] <= d["ink_px"], (d2["ink_px"], d["ink_px"]))
    # the erase's own region is used when it is given: a region that IS the letters changes nothing (the usual case)
    region = np.zeros((60, 120), bool)
    region[20:35, 20:91] = True
    d_none, m_none, how_none = L.original(src, clean, None)
    d_rg, m_rg, how_rg = L.original(src, clean, None, region)
    check("measure: giving the erase's region keeps the erased reading for a clean erase",
          how_rg == "erased" and d_rg["ink_px"] == d_none["ink_px"], (how_rg, d_rg["ink_px"], d_none["ink_px"]))
    check("measure: the region masks the same pixels as no region here", np.array_equal(m_rg, m_none))
    # a region that is NOT letter-shaped (a repainted patch) may be read from the source instead; either reading is
    # allowed, but it must never raise and must always give a mask of the crop's size
    patch = Image.new("RGB", (120, 60), (40, 40, 40))
    ImageDraw.Draw(patch).rectangle([20, 20, 90, 34], fill=(235, 235, 235))
    repaint = Image.new("RGB", (120, 60), (40, 40, 40))
    ImageDraw.Draw(repaint).rectangle([20, 20, 90, 34], fill=(150, 150, 150))
    d3, m3, how3 = L.original(patch, repaint, None, region)
    check("measure: a repainted region is read without raising", how3 in ("source", "erased"), how3)
    check("measure: its mask is the crop's size", m3.shape == (60, 120), m3.shape)
    # a region of another size must be ignored, not crash
    d4, m4, how4 = L.original(patch, repaint, None, np.ones((3, 3), bool))
    check("measure: a region of the wrong size is ignored", how4 == "erased" and m4.shape == (60, 120), how4)


def test_render_page():
    f = L.frame_for([200, 300, 500, 380], 1000, 1500)
    base = Image.new("RGB", tuple(f["crop_size"]), (240, 240, 240))
    img, layer, log = L.render_page(f, {"lines": ["On the page"], "letter_height_px": 50, "center": [330, 340]}, base)
    check("render_page: the page frame is the crop's size", img.size == tuple(f["crop_size"]), img.size)
    check("render_page: the base is kept where there is no lettering",
          np.asarray(img)[2, 2].tolist() == [240, 240, 240], np.asarray(img)[2, 2].tolist())
    check("render_page: the lettering is on the page", (np.asarray(img) < 100).any(), None)
    check("render_page: the log is the spec's log", log["placed"] == "center")
    # a white page when no base is given
    img2, _l, _lo = L.render_page(f, {"lines": ["x"], "letter_height_px": 50, "center": [330, 340]})
    check("render_page: no base gives a white page", np.asarray(img2)[2, 2].tolist() == [255, 255, 255])


def ink_height_pic(layer, scale, threshold=128):
    """The ink height of a drawn layer in PICTURE pixels, measured on the ALPHA with a fixed threshold (> 128,
    so an antialiased edge pixel does not count as a drawn row).

    The layer comes back at the crop's PAGE size (`frame_for`'s `crop_size`), which is the same pixels the letter height
    is asked for in — so the measured height IS the picture height and must not be multiplied by the frame's scale. (The
    scale is the renderer's oversampling: it is already undone before the layer is returned.)"""
    a = np.asarray(layer.convert("RGBA"))[:, :, 3]
    ys, _xs = np.nonzero(a > threshold)
    return int(ys.max() - ys.min() + 1) if len(ys) else 0


def test_r3p_ink_measured():
    """R3': the size is solved with the FIXED stroke the renderer draws, and the tests measure the drawn INK (not the log).
    Every face, emulated bold included, is within 5 % at 14 / 40 / 120 / 300 px, and the log is within 1 px of the ink."""
    # a scale-1 frame: the layer comes back at the crop's PAGE size, so at scale 1 a layer pixel IS a picture pixel and
    # the drawn ink can be compared with the ask directly (at scale 3 a 14 px letter is only 4-5 layer pixels tall, too
    # coarse to measure the ink; the layer-to-picture relation is checked separately below)
    f = L.frame_for([100, 100, 1000, 1000], 2000, 2000)
    check("r3': the ink probe frame is at scale 1", f["scale"] == 1, f["scale"])
    rows, bad_log, bad_ink = [], [], []
    for face in L.NAMES:
        for text, lang in (("H", "en"), ("\u041d", "ru"), ("\u56fd", "ja"), ("\uad6d", "ko")):
            for asked in (14, 40, 120, 300):
                layer, log = L.render_spec({"lines": [text], "face": face, "letter_height_px": asked,
                                            "center": [500, 500]}, f, lang)
                ink = ink_height_pic(layer, f["scale"])
                rows.append((face, lang, asked, ink, log["letter_height_drawn_px"], log["bold_emulated"]))
                if abs(ink - asked) > 0.05 * asked:
                    bad_ink.append((face, lang, asked, ink, round(ink / float(asked), 3)))
                # the log reports the probe's ink as drawn; the canvas is reduced with LANCZOS, which moves the last
                # antialiased row by a fraction of a pixel (0.4 % at 300 px). The review asks for 1 px: allow that, and
                # for a large cap also the fraction the resize can shift (never more than 1 % of the ask).
                if abs(log["letter_height_drawn_px"] - ink) > max(1.0, 0.01 * asked):
                    bad_log.append((face, lang, asked, ink, log["letter_height_drawn_px"]))
    check("r3': every face and script is within 5 %% of the ask, measured on the ink (%d draws)" % len(rows),
          not bad_ink, bad_ink[:4])
    check("r3': the log agrees with the measured ink to within 1 px (1 %% of the ask above 100 px)", not bad_log,
          bad_log[:4])
    # the round-2 defect was emulated bold at a LARGE cap; assert that case specifically, on the ink
    emulated = [r for r in rows if r[5]]
    check("r3': there are emulated-bold draws to check", len(emulated) > 20, len(emulated))
    check("r3': emulated bold at 120 and 300 px is within 5 % on the ink",
          all(abs(r[3] - r[2]) <= 0.05 * r[2] for r in emulated if r[2] >= 120),
          [(r[0], r[2], r[3]) for r in emulated if r[2] >= 120 and abs(r[3] - r[2]) > 0.05 * r[2]][:4])
    # ... and it was an OVER-size turned into an UNDER-size: the ink must not sit below the ask at 120 px
    check("r3': at 120 px the ink is not under-sized (the round-2 defect)",
          all(r[3] >= 0.95 * r[2] for r in rows if r[2] == 120),
          [(r[0], r[1], r[3]) for r in rows if r[2] == 120 and r[3] < 0.95 * r[2]][:4])
    # the layer is the crop's PAGE size: on a scale-3 frame, ink_layer x scale is the picture height the log reports
    f3 = L.frame_for([100, 100, 300, 300], 1200, 1200)
    check("r3': the scale-3 frame really does oversample", f3["scale"] > 1, f3["scale"])
    for asked in (120, 300):
        layer, log = L.render_spec({"lines": ["H"], "face": "comic", "letter_height_px": asked,
                                    "center": [200, 200]}, f3, "en")
        a = np.asarray(layer.convert("RGBA"))[:, :, 3]
        ys, _xs = np.nonzero(a > 128)
        ink_layer = int(ys.max() - ys.min() + 1) if len(ys) else 0
        check("r3': at %d px a page-pixel ink of %d x scale is the picture height" % (asked, ink_layer),
              abs(ink_layer * f3["scale"] - asked) <= 0.05 * asked,
              (ink_layer, ink_layer * f3["scale"], log["letter_height_drawn_px"]))
    # a FIXED stroke is what the renderer draws: the stroke must not grow with the candidate font size
    cap = 360.0
    check("r3': the stroke the renderer draws is fixed for the cap",
          L._stroke_px(cap) == max(1, int(round(cap * 0.035))), L._stroke_px(cap))
    p_i = L._font_path_and_flags({"face": "handwritten"}, "H", "en")
    path, index = p_i[0], p_i[1]
    check("r3': and it is really drawn (the stroked measure is taller than the bare one)",
          L._ink_height(path, index, 200, "H", L._stroke_px(cap)) > L._ink_height(path, index, 200, "H"),
          None)


def test_r1_measures_match_harness():
    """R1: the measures are the harness's numbers: 4-connected labelling, precise distance."""
    # a 30-px diagonal is 30 pieces when 4-connected (as scipy.ndimage.label's default), 1 when 8-connected
    m = np.zeros((40, 40), bool)
    for i in range(30):
        m[i, i] = True
    check("r1: a 30-px diagonal is 30 pieces (4-connected)", L._label(m)[1] == 30, L._label(m)[1])
    # two squares touching only at a corner are two pieces
    corner = np.zeros((10, 10), bool)
    corner[2:5, 2:5] = True
    corner[5:8, 5:8] = True
    check("r1: corner-touching ink is two pieces", L._label(corner)[1] == 2, L._label(corner)[1])
    # the distance is exact, not the 5 x 5 approximation: a disc's centre is its radius away from the edge
    disc = np.zeros((61, 61), bool)
    yy, xx = np.mgrid[0:61, 0:61]
    disc[((yy - 30) ** 2 + (xx - 30) ** 2) <= 30 ** 2] = True
    edt = L._edt(disc)
    check("r1: the distance at a disc's centre is its radius, precisely", abs(edt[30, 30] - 30.0) <= 0.6, edt[30, 30])
    # a line's stroke thickness is 4 x the MEAN half width, which includes the edge pixels: for a 4-px line the harness
    # itself gives 5.9, so this pins the harness's number (not "the drawn width")
    line = np.zeros((40, 60), bool)
    line[18:22, 10:50] = True                       # 4 px thick
    d = L.describe_mask(line, np.full((40, 60, 3), 255, np.int16))
    check("r1: a 4-px line reads its stroke as the harness's 5.9", abs(d["stroke"] - 5.9) <= 0.05, d["stroke"])
    # the exact distance is what makes that number stable: the 5 x 5 approximation would shift it
    check("r1: the distance map is not the coarse approximation", L._edt(np.ones((5, 5), bool))[2, 2] > 2.0,
          L._edt(np.ones((5, 5), bool))[2, 2])


def test_r2_otsu_whole_numbers():
    """R2: the split uses the same whole numbers as the histogram, so a flat band at 53.33 reads as 53.00 does."""
    # the split itself, on the two band values that used to disagree
    for band in (53.0, 53.33, 53.66, 54.0):
        lum = np.array([band] * 100 + [235.0] * 100)
        li = np.clip(lum, 0, 255).astype(int)
        cut = L._otsu(li)
        hi, lo = (li > cut).sum(), (li <= cut).sum()
        check("r2: a band at %.2f splits into two non-empty classes" % band, hi > 0 and lo > 0, (hi, lo))
    # the synthetic spoiled erase the review names: five 10 x 60 light bars on a (50,50,60) band, the region = the bars
    # widened by 4 px, the erase paints the region LIGHT -> the letters must be read from the SOURCE, in their own colour
    from PIL import ImageDraw
    W, H = 200, 90
    src = Image.new("RGB", (W, H), (50, 50, 60))
    dr = ImageDraw.Draw(src)
    for x in range(15, 180, 35):
        dr.rectangle([x, 20, x + 9, 79], fill=(235, 235, 235))
    erased = src.copy()
    de = ImageDraw.Draw(erased)
    for x in range(15, 180, 35):
        de.rectangle([x - 4, 16, x + 13, 83], fill=(235, 235, 235))     # the erasing repainted the surface light
    region = np.zeros((H, W), bool)
    for x in range(15, 180, 35):
        region[16:84, x - 4:x + 14] = True
    d, mask, how = L.original(src, erased, None, region)
    check("r2: a spoiled erase is read from the source", how == "source", how)
    check("r2: the source reading has the letters' own light colour",
          d["colour"] is not None and min(d["colour"]) > 180, d["colour"])
    check("r2: the source reading keeps the letters' ink", d["ink_px"] > 1000, d["ink_px"])
    check("r2: its mask is the crop's size", mask.shape == (H, W), mask.shape)
    # the same picture with the band at 53.33 instead of 53.00 gives the same answer (the old float split did not)
    def case(band_val):
        a = np.zeros((H, W, 3), np.float64)
        a[:, :, 0] = band_val
        a[:, :, 1] = band_val
        a[:, :, 2] = band_val + 10
        b = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        db = ImageDraw.Draw(b)
        for x in range(15, 180, 35):
            db.rectangle([x, 20, x + 9, 79], fill=(235, 235, 235))
        e = b.copy()
        de2 = ImageDraw.Draw(e)
        for x in range(15, 180, 35):
            de2.rectangle([x - 4, 16, x + 13, 83], fill=(235, 235, 235))
        return L.original(b, e, None, region)[2]
    check("r2: a band at 53.00 and one at 53.33 give the same answer", case(53.0) == case(53.33),
          (case(53.0), case(53.33)))


def test_r3_emulated_bold_size():
    """R3: a face drawn with an EMULATED bold is sized with its stroke, so the inked letter is the height asked for."""
    f = L.frame_for([100, 100, 300, 300], 1200, 1200)
    bad = []
    for face in L.NAMES:
        for text, lang in (("Hello", "en"), ("\u041f\u0440\u0438\u0432\u0435\u0442", "ru"),
                           ("\u3053\u3093\u306b\u3061\u306f", "ja"), ("\uc548\ub155\ud558\uc138\uc694", "ko"),
                           ("\u4f60\u597d\u6c49\u5b57", "zh-hans")):
            for asked in (40, 120):          # 14 px is a whole-pixel limit of the font itself, checked separately
                _l, log = L.render_spec({"lines": [text], "face": face, "letter_height_px": asked,
                                         "center": [200, 200]}, f, lang)
                ratio = log["letter_height_drawn_px"] / float(asked)
                if abs(ratio - 1.0) > 0.05:
                    bad.append((face, lang, asked, round(ratio, 3), log["bold_emulated"]))
    check("r3: every face, at 40 and 120 px, is within 5 % (emulated bold included)", not bad, bad[:4])
    # and an emulated-bold face is really the case being covered: it must be bold-emulated somewhere
    _l, log = L.render_spec({"lines": ["Hello"], "face": "handwritten", "letter_height_px": 120, "center": [200, 200]},
                            f, "en")
    check("r3: 'handwritten' really is an emulated-bold case", log["bold_emulated"] is True, log["bold_emulated"])
    check("r3: and its drawn height is the ask, not 5 - 8 % over",
          abs(log["letter_height_drawn_px"] - 120) <= 0.05 * 120, log["letter_height_drawn_px"])
    # at 14 px the font's own whole-pixel steps may not reach the ask; the log must still be the best reachable
    _l, log14 = L.render_spec({"lines": ["\uc548\ub155\ud558\uc138\uc694"], "face": "comic",
                               "letter_height_px": 14, "center": [200, 200]}, f, "ko")
    check("r3: at 14 px the log reports a reachable height, not the ask", log14["letter_height_drawn_px"] in (13.0, 14.0, 15.0),
          log14["letter_height_drawn_px"])


def test_r4_types_and_quad_cap():
    """R4: face / quad of the wrong type are SpecError; a huge quad cannot make a huge canvas."""
    f = L.frame_for([100, 100, 300, 200], 800, 1200)
    good = {"lines": ["x"], "letter_height_px": 40, "center": [200, 150]}
    for name, patch in (("face a number", {"face": 123}), ("face a list", {"face": ["comic"]}),
                        ("quad a number", {"quad": 5}), ("quad a string", {"quad": "abcd"}),
                        ("quad a short list", {"quad": [1, 2, 3]})):
        spec = dict(good)
        spec.update(patch)
        e = raised(lambda s=spec: L.render_spec(s, f), L.SpecError)
        check("r4: %s gives SpecError" % name, e is not None, patch)
    # a huge quad is bounded: the corners are held within the frame + one frame side, so the canvas is bounded
    import resource
    import time
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    t0 = time.time()
    layer, log = L.render_spec({"lines": ["x"], "letter_height_px": 40,
                                "quad": [[0, 0], [100000, 0], [100000, 100000], [0, 100000]]}, f)
    after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    check("r4: a 1e5-px quad draws", layer.size == tuple(f["crop_size"]), layer.size)
    check("r4: a 1e5-px quad does not eat the RAM", (after - before) < 200 * 1024,
          "%.0f MB" % ((after - before) / 1024.0))
    check("r4: and it is quick", time.time() - t0 < 5.0, "%.2f s" % (time.time() - t0))


def test_r5_shipped_only():
    """R5: with only the bundled fonts visible, every face and language draws a bundled font, named by its own key."""
    _saved = L.fonts.SYSTEM_DIRS
    L.fonts.SYSTEM_DIRS = ()
    L.fonts._paths.clear()
    L.fonts._index = None
    try:
        f = L.frame_for([100, 100, 300, 300], 1200, 1200)
        bad = []
        for face in L.NAMES:
            for lang, text in (("en", "Hello"), ("ru", "\u041f\u0440\u0438\u0432\u0435\u0442"),
                               ("ja", "\u3053\u3093\u306b\u3061\u306f"), ("ko", "\uc548\ub155\ud558\uc138\uc694"),
                               ("zh-hans", "\u4f60\u597d\u6c49\u5b57"), ("zh-hant", "\u4f60\u597d\u6f22\u5b57")):
                _l, log = L.render_spec({"lines": [text], "face": face, "letter_height_px": 40,
                                         "center": [200, 200]}, f, lang, shipped_only=True)
                if not L.fonts.shipped(log["font_key"]):
                    bad.append((face, lang, log["font_key"]))
        check("r5: with no system fonts, every face and language draws a bundled font", not bad, bad[:4])
        # the log names the key ACTUALLY drawn, not the machine key the face asked for
        _l, log = L.render_spec({"lines": ["Hello"], "face": "serif", "letter_height_px": 40,
                                 "center": [200, 200]}, f, "en", shipped_only=True)
        check("r5: the log names the shipped stand-in, not en_serif", log["font_key"] != "en_serif", log["font_key"])
        check("r5: the stand-in really is a bundled font", L.fonts.shipped(log["font_key"]), log["font_key"])
        # a face with no shipped neighbour falls back to a real shipped key, never to nothing
        _l2, log2 = L.render_spec({"lines": ["Hello"], "face": "rounded", "letter_height_px": 40,
                                   "center": [200, 200]}, f, "en", shipped_only=True)
        check("r5: a face without a named neighbour still draws a bundled font",
              L.fonts.shipped(log2["font_key"]), log2["font_key"])
        # face_table(shipped_only=True) lists only faces that really differ, and names the shipped keys
        rows = L.face_table(shipped_only=True)
        check("r5: the hosted table is shorter than the local one", len(rows) < len(L.face_table()), len(rows))
        check("r5: every shipped table column is a bundled font or None",
              all(k is None or L.fonts.shipped(k) for r in rows for k in r[1:len(L.COLS) + 1]), None)
        seen = [tuple(r[1:len(L.COLS) + 1]) for r in rows]
        check("r5: no two hosted rows draw the same picture", len(seen) == len(set(seen)), len(seen))
        # face_key agrees with the table
        check("r5: face_key(shipped_only) agrees with the table",
              all(L.face_key(r[0], "x", L._lang_of_col(L.COLS[i]), shipped_only=True) == r[1 + i]
                  for r in rows for i in range(len(L.COLS)) if r[1 + i] is not None))
        # the local (default) call is unchanged
        check("r5: shipped_only defaults to False", L.face_key("serif", "Hello", "en") == "en_serif",
              L.face_key("serif", "Hello", "en"))
    finally:
        L.fonts.SYSTEM_DIRS = _saved
        L.fonts._paths.clear()
        L.fonts._index = None


def test_r5b_hosted_table():
    """R5b: the hosted guide leaves out a style with no shipped font, and the draw says it fell back."""
    _saved = L.fonts.SYSTEM_DIRS
    L.fonts.SYSTEM_DIRS = ()
    L.fonts._paths.clear()
    L.fonts._index = None
    try:
        rows = L.face_table(shipped_only=True)
        names = [r[0] for r in rows]
        # serif has no bundled serif: every one of its columns is a machine font, so it is left out
        check("r5b: the hosted table names no serif", "serif" not in names, names)
        check("r5b: and no pixel face either (its Latin key is a machine font)", "pixel" not in names, names)
        check("r5b: it still offers the faces that really ship", {"comic", "brush", "stencil"} <= set(names), names)
        # 'shout' draws exactly what 'stencil' draws on hosted (the same Bangers / Dela / Russo keys), so only one of the
        # two is offered - the look-alike is dropped, which is the point of the hosted table
        check("r5b: a look-alike is offered once, so shout and stencil cannot both be listed",
              len({"shout", "stencil"} & set(names)) == 1, names)
        # every hosted row draws what its description says: a row with a Latin key really draws that key, in a bundled file
        bad = []
        for r in rows:
            key = L.face_key(r[0], "H", "en", shipped_only=True)
            if key is None or not L.fonts.shipped(key):
                bad.append((r[0], key))
            elif key != r[1]:
                bad.append((r[0], key, r[1]))
        check("r5b: every hosted row draws the bundled font its row names", not bad, bad)
        # a style that IS in the table must not be a look-alike of an earlier row
        seen = [tuple(r[1:len(L.COLS) + 1]) for r in rows]
        check("r5b: no two hosted rows draw the same picture", len(seen) == len(set(seen)), len(seen))
        # an old spec that still names serif draws, through a neighbour, and the log says so
        f = L.frame_for([100, 100, 300, 300], 1200, 1200)
        layer, log = L.render_spec({"lines": ["Hello"], "face": "serif", "letter_height_px": 40,
                                    "center": [200, 200]}, f, "en", shipped_only=True)
        check("r5b: an old spec naming serif still draws", layer.getbbox() is not None, layer.size)
        check("r5b: the log says serif fell back", log["face_fallback"].startswith("serif ->"), log["face_fallback"])
        check("r5b: the fallback names the font really drawn", log["face_fallback"].endswith(log["font_key"]),
              (log["face_fallback"], log["font_key"]))
        check("r5b: and what it drew is a bundled font", L.fonts.shipped(log["font_key"]), log["font_key"])
        # a face that keeps its own style does NOT claim a fallback
        _l, log2 = L.render_spec({"lines": ["Hello"], "face": "comic", "letter_height_px": 40,
                                  "center": [200, 200]}, f, "en", shipped_only=True)
        check("r5b: a face drawn in its own font has an empty fallback", log2["face_fallback"] == "",
              log2["face_fallback"])
    finally:
        L.fonts.SYSTEM_DIRS = _saved
        L.fonts._paths.clear()
        L.fonts._index = None
    # and locally (no shipped_only) nothing falls back at all: this is checked AFTER the system fonts are restored, so
    # it measures the ordinary machine, not the hosted one
    f = L.frame_for([100, 100, 300, 300], 1200, 1200)
    _l3, log3 = L.render_spec({"lines": ["Hello"], "face": "serif", "letter_height_px": 40,
                               "center": [200, 200]}, f, "en")
    check("r5b: a local draw never claims a fallback", log3["face_fallback"] == "", log3["face_fallback"])
    check("r5b: locally serif really draws the serif", log3["font_key"] == "en_serif", log3["font_key"])


def test_r6_nits():
    """R6: kana without a language is Japanese; the docstring does not claim a kana is measured."""
    check("r6: kana text is its own script", L.script_of("\u3053\u3093\u306b\u3061\u306f") == "kana",
          L.script_of("\u3053\u3093\u306b\u3061\u306f"))
    check("r6: Han only is still 'cjk'", L.script_of("\u6f22\u5b57") == "cjk", L.script_of("\u6f22\u5b57"))
    f = L.frame_for([100, 100, 300, 300], 1200, 1200)
    _l, log = L.render_spec({"lines": ["\u3053\u3093\u306b\u3061\u306f"], "letter_height_px": 40,
                             "center": [200, 200]}, f)
    check("r6: kana with no lang is lettered in a Japanese face", log["font_key"].startswith("ja_"), log["font_key"])
    doc = L.__doc__ or ""
    check("r6: the docstring does not say a kana line is measured on a kana",
          "a kana, or a" not in doc, None)
    check("r6: the docstring names 国 as the full-height letter", "\u56fd" in doc, None)


def _mark_gap(text, face, lang, cap, **more):
    """The clear pixels between the last mark of a sign and what stands before it, in the row where they are nearest; -1 = one piece."""
    n = len(text)
    layer, _log = L.render_spec(dict({"lines": [text], "face": face, "letter_height_px": cap, "center": [cap * n, cap * 2]}, **more),
                                (cap * n * 2, cap * 4), lang, True)
    ink = alpha(layer) > 110
    labels, count = L._label(ink)
    last = labels[:, np.nonzero(ink.any(axis=0))[0][-1]].max()          # the piece at the right end: the mark, when it stands alone
    ys, xs = np.nonzero(labels == last)
    if ys.max() - ys.min() > 0.6 * cap:
        return -1
    rest = ink & (labels != last)
    gaps = [int(xs[ys == y].min() - np.nonzero(near)[0][-1] - 1) for y in range(ys.min(), ys.max() + 1)
            for near in [rest[max(0, y - 1):y + 2].any(axis=0)] if near.any()]
    return min(gaps) if gaps else 99


def test_marks_have_room():
    """A comma or full stop of a sign does not touch its letter, in the plain and the loud faces; what is measured stays as it was."""
    for face in ("comic", "handwritten", "shout", "brush"):
        for lang, ends in (("fr", ("LÀ,", "MER.", "OK.")), ("ru", ("ДА,", "ТАК,", "ОТЕЦ.", "вода,"))):
            low = [(t, cap, g) for t in ends for cap in (12, 16, 28, 44) for g in [_mark_gap(t, face, lang, cap)] if g < max(1, 0.05 * cap)]
            check("marks: %s %s: a mark stands off its letter" % (face, lang), not low, low)
    low = [(g, more) for more in ({"angle_deg": 0, "tracking": -0.05}, {"weight": 4}, {"outline": {"color": "#ffffff", "width_px": 2}})
           for g in [_mark_gap("LÀ,", "comic", "fr", 28, **more)] if g < 1 and not more.get("outline")]
    check("marks: also set tight or black", not low, low)
    # Korean marks have their room: nothing moves; nor does a line without a mark
    f = (600, 120)
    for face, lang, text in (("comic", "ko", "여기, 문 닫음."), ("shout", "ko", "그래... 알았다."), ("comic", "fr", "OUI ET NON"), ("shout", "ru", "ВОТ ОН")):
        s = L._norm_spec({"lines": [text], "face": face, "letter_height_px": 30, "center": [300, 60]}, lang)
        plain, log = L._set_flat(s, 90.0, 3.0)
        w, h = plain.size
        layer, log = L.render_spec({"lines": [text], "face": face, "letter_height_px": 30, "center": [300, 60]}, f, lang)
        check("marks: %s %s %s is as wide as its letters" % (face, lang, text), abs(log["text_size_px"][0] - w / 3.0) <= 1, (log["text_size_px"], w / 3.0))
    # a text is measured without it (the guides and the captions measure in a small frame), so line breaks and sizes stay
    for face, lang, text in (("comic", "fr", "VIENS LÀ, IL Y EN A."), ("shout", "ru", "ДА, ТУДА. ТАК, ВОТ.")):
        spec = {"lines": [text], "face": face, "letter_height_px": 40, "center": [4, 4]}
        s = L._norm_spec(spec, lang)
        bare = L._set_flat(s, 120.0, 3.0)[0].size
        _im, log = L.render_spec(spec, (8, 8), lang)
        check("marks: %s measures as its letters are wide" % face, log["text_size_px"] == [round(v / 3.0) for v in bare], (log["text_size_px"], bare))
        # in a frame of its own (a quad) it is never made smaller for a mark: at just its size, a little over it, and too long for it
        for wide in (1.0, 1.01, 1.03, 0.8):
            w, h = bare[0] / 3.0 * wide, bare[1] / 3.0 + 6
            q = [[10, 10], [10 + w, 10], [10 + w, 10 + h], [10, 10 + h]]
            _im, a = L.render_spec(dict(spec, quad=q), (900, 200), lang)
            least, most = (1.0, 1.0) if wide >= 1 else (0.75, 0.8 / (L.SLIM if face == "shout" else 1.0))   # (a loud line closes up a little)
            check("marks: %s in a frame %.2f of its width keeps its size" % (face, wide), least <= a["shrunk"] <= most, a["shrunk"])
    # nor at the largest size a line is drawn at
    s = L._norm_spec({"lines": ["LÀ, LÀ, LÀ, LÀ, LÀ."], "face": "comic", "letter_height_px": 200, "center": [4, 4]}, "fr")
    cap = 500.0
    bare, roomy = L._set_flat(s, cap, 3.0)[1], L._set_flat(s, cap, 3.0, 99999.0, 3.0)[1]
    check("marks: the longest line there is keeps its size", bare["cap"] == cap == roomy["cap"], (cap, bare["cap"], roomy["cap"]))


def _asked(text, key, lang, cap, weight, **more):
    """A line in one of the app's fonts, alone in its picture, and the renderer's log."""
    n = max(4, len(text))
    return L.render_spec(dict({"lines": [text], "font": key, "letter_height_px": cap, "center": [cap * n, cap * 2], "weight": weight}, **more),
                         (cap * n * 2, cap * 4), lang)


def _count(ink):
    return L._label(ink)[1]


def test_bold_stays_readable():
    """Asked for bold, a font heavy by itself is not thickened, a dense character keeps its openings, no letters run together; and an outline
    lies under every letter and all round it. In every font the app offers."""
    from transapp import langs
    text = {"ko": "이리와닫", "ja": "国音へ来", "zh-hans": "国音来过", "zh-hant": "國音來過", "ru": "ИДИНАМ", "uk": "ИДИНАМ", "vi": "VIENAM"}
    dense = {"ja": "轟", "zh-hans": "隆", "zh-hant": "轟", "ko": "뿔"}
    seen, close, sizes, holes, under, between, heavy, one = set(), [], [], [], [], [], set(), {}
    for dst, t in langs.TARGETS.items():
        for key in t.fonts:
            line = text.get(dst, "VIENAM")
            if (key, line) in seen or not L.font_path(key, dst):
                continue
            seen.add((key, line))
            (a, la), (b, lb) = (_asked(line, key, dst, 48, w) for w in (2, 4))
            if la["font_key"] != key:
                continue
            # as many pieces of ink as its letters have one by one: none has grown together with the next
            if key not in one:
                one[key] = {}
            for ch in line:
                if ch not in one[key]:
                    one[key][ch] = _count(alpha(_asked(ch, key, dst, 48, 4)[0]) > 110)
            if _count(alpha(b) > 110) < sum(one[key][ch] for ch in line):
                close.append((key, dst, _count(alpha(b) > 110), sum(one[key][ch] for ch in line)))
            if abs(lb["letter_height_drawn_px"] - 48) > 2.5:
                sizes.append((key, dst, lb["letter_height_drawn_px"]))
            path, index, _k, bolder = L._font_path_and_flags({"font": key, "weight": 4, "lines": [line]}, line, dst)[:4]
            if bolder:
                stem = [L._strokes(path, index, ch)[0] for ch in L._STEMS[next(k for k, v in L.PROBE.items() if v == L._probe_char(line))]]
                stem = float(np.median(stem))
                if L.HEAVY - 0.02 < stem < L.HEAVY + 0.015:
                    between.append((key, round(stem, 3)))
                if stem >= L.HEAVY:
                    heavy.add(key)
                check("bold: %s (%s) is thickened only when it is not heavy itself" % (key, dst), lb["bold_emulated"] == (stem < L.HEAVY), (stem, lb))
            if dst in dense:
                open_ = []
                for w in (2, 4):
                    ink = alpha(_asked(dense[dst], key, dst, 96, w)[0]) > 127
                    ys, xs = np.nonzero(ink)
                    open_.append(float((~ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]).mean()))
                if open_[1] < 0.5 * open_[0]:
                    holes.append((key, dst, [round(v, 3) for v in open_]))
            # the letters lie over all the outlines: as much of their colour as without one
            c, _log = _asked(line, key, dst, 48, 2, fill="#00ff00", outline={"color": "#ff0000", "width_px": 6})
            c = np.asarray(c).astype(int)
            green = ((c[:, :, 1] > 128) & (c[:, :, 0] < 128) & (c[:, :, 3] > 127)).sum()
            if green < 0.97 * (alpha(a) > 127).sum():
                under.append((key, dst, int(green), int((alpha(a) > 127).sum())))
    check("bold: the fonts heavy by themselves are the loud ones and the narrow one",
          heavy == {k for k in ("en_shout", "vi_shout", "ru_shout", "ja_shout", "en_condensed") if any(k == s[0] for s in seen)}, heavy)
    check("bold: no font is near the line between the two", not between, between)
    check("bold: letters do not run together, in any font", not close, close)
    check("bold: the letters keep the height asked for, in any font", not sizes, sizes)
    check("bold: a dense character keeps its openings, in any font", not holes, holes)
    check("outline: no letter lies under the next one's outline, in any font", not under, under)
    path, index = L.font_path("ja_antique", "ja")[:2]
    check("bold: a dense character gets a thinner stroke than a plain one", 0 < L._bolder(path, index, 200, "轟") < L._bolder(path, index, 200, "こ") == L._stroke_px(200),
          (L._bolder(path, index, 200, "轟"), L._bolder(path, index, 200, "こ")))
    path, index = L.font_path("en_comic_light", "en")[:2]
    low = [ch for ch in "ABCDEGHKMNORSWabcdeghkmnosw0689" if L._bolder(path, index, 200, ch) != L._stroke_px(200)]
    check("bold: the light comic font is thickened as before", not low, low)
    # in a frame too narrow for it a loud line closes up a little before its letters are made smaller; one that fits is left alone
    for key, lang, line, more in (("en_shout", "en", "SPLASH!", {}), ("ru_shout", "ru", "\u0425\u041b\u041e\u041f!", {}),
                                  ("ja_shout", "ja", "\u30ac\u30d6\u30c3", {"writing": "vertical"})):
        high = []
        for w in (2, 4):
            quad = [[20, 20], [110, 20], [110, 140], [20, 140]] if more else [[20, 20], [160, 20], [160, 110], [20, 110]]
            _l, log = L.render_spec(dict({"lines": [line], "font": key, "letter_height_px": 60, "weight": w, "quad": quad}, **more), (180, 160), lang)
            high.append(log["letter_height_drawn_px"])
        check("bold: a loud line in a narrow frame keeps the height of its letters (%s)" % key, 1.03 * high[0] < high[1] < 59, high)
        wide = [L.render_spec(dict({"lines": [line], "font": key, "letter_height_px": 30, "weight": w, "quad": [[5, 5], [595, 5], [595, 595], [5, 595]]}, **more),
                              (600, 600), lang)[1]["text_size_px"] for w in (2, 4)]
        check("bold: a loud line that fits its frame is not closed up (%s)" % key, wide[1][0] >= wide[0][0] and wide[1][1] >= wide[0][1], wide)
    # what is one line or one letter stays one: the dashes of a long line, an accent typed as a character of its own
    for key, lang, line in (("ja_antique", "ja", "\u2015\u2015"), ("zh_comic", "zh-hans", "\u2014\u2014"), ("en_shout", "en", "___"), ("ja_antique", "ja", "\u301c\u301c")):
        if L.font_path(key, lang):
            pieces = _count(alpha(_asked(line, key, lang, 48, 3)[0]) > 110)
            check("bold: a line of dashes stays one line (%s %s)" % (key, line), pieces == 1, pieces)
    one, two = (_asked(line, "vi_comic_light", "vi", 48, 3) for line in ("D\u1eebng l\u1ea1i", "Du\u031b\u0300ng la\u0323i"))
    check("letters: an accent that is a character of its own stands on its letter", one[1] == two[1] and (alpha(one[0]) > 0).sum() == (alpha(two[0]) > 0).sum(), (one[1], two[1]))
    # the font library leaves a piece out of some outlines (this one in Noto Serif, where the machine has it)
    for key in ("ja_antique", "ja_mincho"):
        if L.font_path(key, "ja"):
            whole = []
            for ch in "こにた":
                c, _log = _asked(ch, key, "ja", 80, 2, fill="#00ff00", outline={"color": "#ff0000", "width_px": 5})
                c = np.asarray(c).astype(int)
                letter = (c[:, :, 1] > 128) & (c[:, :, 3] > 127)
                near = np.zeros_like(letter)
                for dy in range(-3, 4):
                    for dx in range(-3, 4):
                        if dx * dx + dy * dy <= 9:
                            near |= np.roll(np.roll(letter, dy, axis=0), dx, axis=1)
                whole.append(int((near & (c[:, :, 3] < 127)).sum()))
            check("outline: it goes all round a letter (%s)" % key, max(whole) == 0, whole)


def test_accents_stay_whole():
    """No sign loses the accents above its letters or the marks below them: in every language and font, turned, outlined, on two lines, at the
    edge of the page; and a sign without them stands where it stood."""
    from PIL import ImageFont
    from transapp import langs
    texts = {"vi": "\u1ea6M \u1ed4 \u1eb4 \u1ee2", "fr": "\u00c9T\u00c9 \u00c7\u00c0", "de": "\u00c4\u00d6\u00dc", "es": "\u00d1\u00c1", "pt": "\u00c3\u00c7", "it": "\u00c8\u00d9",
             "ru": "\u0419\u0401", "uk": "\u0407\u0419", "pl": "\u0143\u0118", "tr": "\u0130\u015e", "id": "\u00c9"}
    cap = 40
    out = {"outline": {"color": "#101010", "width_px": 3}}
    def ink(lang, key, lines, size=(600, 300), **more):
        layer, log = L.render_spec(dict({"lines": lines, "font": key, "letter_height_px": cap, "weight": 2, "center": [300, 150]}, **more), size, lang)
        return alpha(layer) / 255.0, log
    def rows(m):
        ys = np.nonzero((m > 0.5).any(axis=1))[0]
        return int(ys[-1] - ys[0] + 1)
    cut, turned, edge, joined, n = [], [], [], [], 0
    for lang, text in texts.items():
        if lang not in langs.TARGETS:
            continue
        for key in langs.TARGETS[lang].fonts:
            if not L.font_path(key, lang):
                continue
            whole, log = ink(lang, key, [text])
            if log["font_key"] != key:
                continue
            n += 1
            path, index = L.font_path(key, lang)[:2]
            f = ImageFont.truetype(path, 400, index=index)
            boxes = [f.getbbox(ch, anchor="ls") for ch in text if ch != " "]
            full = -f.getbbox(L._probe_char(text), anchor="ls")[1]
            up, low = (cap * v / full for v in (-min(b[1] for b in boxes) - full, max(b[3] for b in boxes)))
            tall = up + cap + low
            lined, _log = ink(lang, key, [text], **out)
            if abs(rows(whole) - tall) > 2.5 or abs(rows(lined) - tall - 6) > 2.5:
                cut.append((lang, key, round(tall, 1), rows(whole), rows(lined)))
            for deg in (-90.0, 30.0):
                m, _log = ink(lang, key, [text], angle_deg=deg)
                if abs(m.sum() - whole.sum()) > 0.02 * whole.sum():
                    turned.append((lang, key, deg, int(m.sum()), int(whole.sum())))
            if lang in ("vi", "fr", "de"):
                # its letters just inside the page, most of its accents or of the marks below them outside
                a, b = tall / 2.0 - 0.7 * up, tall / 2.0 - 0.7 * low
                for at, deg in (((300, a), 0.0), ((a, 150), -90.0), ((600 - a, 150), 90.0), ((300, 300 - b), 0.0), ((b, 150), 90.0)):
                    if at in ((300, 300 - b), (b, 150)) and low < 0.15 * cap:
                        continue
                    m, log = ink(lang, key, [text], center=[round(v, 1) for v in at], angle_deg=deg)
                    if abs(m.sum() - whole.sum()) > 0.02 * whole.sum() or log["lost_share"] > 0.002:
                        edge.append((lang, key, at, deg, int(m.sum()), int(whole.sum()), log.get("moved_px")))
                over, under = {"vi": ("\u1ea0 \u1ea0 \u1ea0", "\u1ec2 \u1ec2 \u1ec2"), "fr": ("\u00c7 \u00c7", "\u00c9 \u00c9"), "de": ("JgJg", "\u00c4\u00d6\u00dc")}[lang]
                parts = [_count(ink(lang, key, v)[0] > 0.4) for v in ([over, under], [over], [under])]
                if parts[0] < parts[1] + parts[2]:   # (an accent has grown together with a letter of the line above)
                    joined.append((lang, key, parts))
    check("accents: a good number of fonts was looked at", n > 60, n)
    check("accents: whole above and below the letters, also outlined, in any font", not cut, cut)
    check("accents: whole on a turned sign, in any font", not turned, turned)
    check("accents: whole at each edge of the page, in any font", not edge, edge)
    check("accents: clear of the line above, in any font", not joined, joined)
    # signs without them: at the edge as before, and their lines as far apart as before; big letters that run off the page stay there
    for lang, key, line in (("en", "en_comic", "Joy, gypsy"), ("en", "en_shout", "BOOM"), ("ko", "round", "\ubb38, \uc544")):
        moved = [ink(lang, key, [line], center=at)[1].get("moved_px") for at in ([300, 12], [300, 288])]
        check("accents: a sign without them stays where it is (%s)" % line, moved == [None, None], moved)
    for text in ("\u00c9T\u00c9", "\u1ea6M"):
        _m, log = ink("vi", "vi_comic", [text], center=[300, -8])
        check("accents: a sign that runs off the page stays there (%s)" % ascii(text), log.get("moved_px") is None and "top" in log["lost_sides"], log)
        _m, log = ink("vi", "vi_comic", [text], center=[8, 150])
        check("accents: a sign cut off at its side stays there (%s)" % ascii(text), log.get("moved_px") is None and "left" in log["lost_sides"], log)
    tops = []
    for a, b in (("BOLD", "BOLD"), ("gypsy", "BOLD")):
        m, _log = ink("en", "en_comic", [a, b])
        tops.append(rows(m))
    one = rows(ink("en", "en_comic", ["BOLD"])[0])
    check("accents: lines without them stand as far apart as before", abs(tops[0] - one - cap * 1.45) <= 1.5, (tops, one))


def test_api_surface():
    """The names other modules call: they must all be there and callable."""
    for name in ("frame_for", "render_spec", "render_page", "render_svg", "render_svg_layer", "sanitize_svg",
                 "svg_available", "describe", "ink_mask", "letter_size", "face_table", "canon_face", "face_key",
                 "script_of", "font_path", "FACES", "NAMES", "SpecError", "SvgUnavailable", "RasterError"):
        check("api: %s is exported" % name, hasattr(L, name), name)
    check("api: the face names are data, not a hard-coded branch", isinstance(L.FACES, dict) and len(L.FACES) == 9)


def main():
    sys.dont_write_bytecode = True
    for fn in (test_frame, test_spec_draw, test_spec_lines_and_style, test_size_by_script, test_numbers_are_clamped, test_canvas_cap,
               test_svg_available_cached, test_docstring_published, test_spec_refuses_bad,
               test_spec_does_not_change_the_callers_spec, test_faces, test_faces_per_language, test_svg, test_svg_layer, test_describe,
               test_r3p_ink_measured, test_r1_measures_match_harness, test_r2_otsu_whole_numbers, test_r3_emulated_bold_size,
               test_r4_types_and_quad_cap, test_r5_shipped_only, test_r5b_hosted_table, test_r6_nits, test_measures_ported, test_render_page, test_marks_have_room,
               test_bold_stays_readable, test_accents_stay_whole, test_api_surface):
        fn()
    print("%d/%d passed" % (passed, passed + failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
