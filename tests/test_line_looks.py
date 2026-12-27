# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/line_looks: one line's own lettering — checked, stored, drawn, measured. Made-up lines and
drawn-on-the-spot pages only; no models, no network.

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_line_looks.py

What is checked:
  - the text rule: a lettering writes exactly the line's translation (case-blind, width-folded; whitespace collapsed,
    a break with or without a space, a line-end hyphen the translation lacks, soft hyphens; no whitespace compared for
    Japanese / Chinese); anything else is refused;
  - check_spec: every field filled, numbers clamped into range with a sentence each, the centre and the corners held
    inside the page; refused: an unknown field, a face / font / writing the target language cannot take, a missing
    size / centre / lines, too many or too long lines, control characters, a spec over 4 KB;
  - check_svg: the viewBox is the page rectangle (inside the page, sides and area bounded), the stored drawing is the
    sanitiser's own output, families outside the app's faces become comic, the letters must be text equal to the
    translation (a <textPath> too), unsafe drawings and oversize ones refused;
  - make / state / public / shifted / size_of: the stored record and when it counts as fresh (the same rule as
    who.look_fresh);
  - sized: a spec made larger or smaller about its own middle, less where a length or a corner has no room;
  - draw: the layer covers only the region the lettering needs, letters land where the spec says (and follow a move),
    the size asked for is the size drawn, a cut at the page edge is reported, a look moved off the page draws nothing;
    an SVG lands 1:1 on its region;
  - letter_spec's font override: a font key replaces the face; on the bundled-fonts-only view a machine key is drawn in
    its shipped stand-in and the log says so;
  - original_facts: the source lettering's size, fill, outline (colour and width), angle and direction, read from a
    page drawn here with known values.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from transapp import line_looks as LL  # noqa: E402
from transapp.worker import fonts, spec_gate  # noqa: E402
from transapp.worker import letter_spec as L  # noqa: E402

passed = failed = 0
FAILS = []


def check(ok, msg):
    global passed, failed
    if ok:
        passed += 1
        print("ok:", msg)
    else:
        failed += 1
        FAILS.append(msg)
        print("FAIL:", msg)


def refused(fn, needle, msg, code="bad_arguments"):
    try:
        fn()
    except LL.Refused as e:
        check(needle in str(e) and e.code == code, "%s (%s)" % (msg, str(e)[:110]))
        return
    except Exception as e:  # noqa: BLE001
        check(False, "%s: %r instead of a refusal" % (msg, e))
        return
    check(False, msg + ": taken")


def ink_box(layer, at=(0, 0)):
    a = np.asarray(layer.getchannel("A")) > 96
    if not a.any():
        return None
    ys, xs = np.nonzero(a)
    return [int(xs.min()) + at[0], int(ys.min()) + at[1], int(xs.max()) + 1 + at[0], int(ys.max()) + 1 + at[1]]


def mid(b):
    return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)


W, H = 800, 600

# ------------------------------------------------------------------ the text rule
tm = LL.text_matches
check(tm(["HELLO THERE,", "FRIEND!"], "Hello there, friend!", "en"), "text: two lines, case-blind, the break = a space")
check(tm(["WONDER-", "FUL DAY"], "wonderful day", "en"), "text: a line-end hyphen the translation lacks is dropped")
check(tm(["WELL-", "KNOWN"], "well-known", "en"), "text: a hyphen the translation has is kept")
check(tm(["WONDER", "FUL"], "wonderful", "en"), "text: a break inside a word without a hyphen")
check(tm(["won­der"], "wonder", "en") and tm(["ＡＢＣ　ｄｅｆ"], "abc def", "en"),
      "text: soft hyphens dropped, full-width letters and spaces folded")
check(tm(["  so   many  ", " spaces "], "so many spaces", "en"), "text: whitespace collapsed")
check(not tm(["HELLO"], "Hello there", "en") and not tm(["HELLO THERE FRIEND"], "Hello there, friend", "en")
      and not tm(["HELLO THERE", "FRIEND", "AGAIN"], "Hello there friend", "en") and not tm([], "x", "en")
      and not tm(["", " "], "", "en") and not tm(["HELLO-", "THERE"], "hello there", "en"),
      "text: a missing word, a missing comma, an extra word, no lines, a hyphen standing for a space -> no match")
check(tm(["こんに", "ちは"], "こんにちは", "ja") and tm(["こんにちは世界"], "こんにちは 世界", "ja")
      and tm(["你好", "世界"], "你好 世界", "zh-hans"), "text: Japanese / Chinese compared without whitespace")
check(not tm(["こんにちわ"], "こんにちは", "ja"), "text: one other kana -> no match")
check(tm(["안녕하세요", "친구"], "안녕하세요 친구", "ko") and not tm(["안녕하세요친구야"], "안녕하세요 친구", "ko"),
      "text: Korean keeps its spaces (a joined line may break without one, but no letters may be added)")

# ------------------------------------------------------------------ check_spec
spec, cl = LL.check_spec({"letter_height_px": 30, "lines": ["HELLO"], "center": [100, 100]}, W, H, "en", "Hello")
check(spec == {"face": "comic", "weight": 3, "italic": False, "letter_height_px": 30.0, "lines": ["HELLO"],
               "writing": "horizontal", "center": [100.0, 100.0], "angle_deg": 0.0, "quad": None, "bend": 0.0,
               "align": "center", "fill": "#000000", "outline": None, "shadow": None, "tracking": 0.0} and cl == [],
      "check_spec: the smallest spec gets every field filled, nothing clamped (%s)" % spec)
spec, cl = LL.check_spec({"letter_height_px": 900, "lines": ["HELLO"], "center": [-10, 5000], "angle_deg": 500,
                          "outline": {"color": "white", "width_px": 99}, "shadow": {"color": "#333", "dx": -90, "dy": 3},
                          "tracking": 4, "bend": -2, "weight": 9, "fill": "nonsense"}, W, H, "en", "hello")
check(spec["letter_height_px"] == 400 and spec["center"] == [0.0, 600.0] and spec["angle_deg"] == 180
      and spec["outline"] == {"color": "#ffffff", "width_px": 40.0}
      and spec["shadow"] == {"color": "#333333", "dx": -40.0, "dy": 3.0} and spec["tracking"] == 1.0
      and spec["bend"] == -1.0 and spec["weight"] == 4 and spec["fill"] == "#000000" and len(cl) == 9,
      "check_spec: out-of-range values clamped, one sentence each (%d: %s)" % (len(cl), "; ".join(cl)[:300]))
spec, cl = LL.check_spec({"letter_height_px": "40px", "lines": ["hello"], "center": {"x": 5, "y": 6}, "case": "upper",
                          "plan": "the agent's own working", "lang": "de", "outline": None, "shadow": False},
                         W, H, "en", "Hello")
check(spec["letter_height_px"] == 40.0, "check_spec: a size written as \"40px\" is taken")
check(spec["lines"] == ["HELLO"] and "plan" not in spec and "case" not in spec and "lang" not in spec
      and spec["center"] == [5.0, 6.0] and spec["outline"] is None and spec["shadow"] is None
      and any("lang" in c for c in cl), "check_spec: case upper applied, plan / case / lang not stored, {x, y} taken")
spec, cl = LL.check_spec({"letter_height_px": 20, "lines": ["SIGN"], "quad": [[100, 100], [300, 120], [290, 200],
                                                                              [110, 180]]}, W, H, "en", "sign")
check(spec["quad"] == [[100.0, 100.0], [300.0, 120.0], [290.0, 200.0], [110.0, 180.0]] and spec["center"] == [200.0, 150.0],
      "check_spec: a quad without a centre: the centre = the corners' mean")
spec, cl = LL.check_spec({"letter_height_px": 20, "lines": ["SIGN"], "quad": [[-50, 100], [300, 120], [290, 900],
                                                                              [110, 180]]}, W, H, "en", "sign")
check(spec["quad"][0] == [0.0, 100.0] and spec["quad"][2] == [290.0, 600.0] and len(cl) == 2,
      "check_spec: corners held inside the page, each said")
spec, _ = LL.check_spec({"letter_height_px": 20, "lines": ["SIGN"], "center": [5, 5], "font": "en_comic_light"},
                        W, H, "en", "sign")
check(spec.get("font") == "en_comic_light", "check_spec: a font key of the target language is stored")
spec, _ = LL.check_spec({"letter_height_px": 20, "lines": ["こんに", "ちは"], "center": [5, 5], "writing": "vertical"},
                        W, H, "ja", "こんにちは")
check(spec["writing"] == "vertical", "check_spec: vertical taken for Japanese")
spec, _ = LL.check_spec({"letter_height_px": 20, "lines": ["X"], "center": [5, 5], "face": "Sans-Bold"}, W, H, "en", "x")
check(spec["face"] == "sans_bold", "check_spec: a face as a model may spell it -> its key")
base = {"letter_height_px": 20, "lines": ["HELLO"], "center": [5, 5]}
refused(lambda: LL.check_spec(dict(base, colour_fill="#fff"), W, H, "en", "hello"), "unknown field", "spec: an unknown field")
refused(lambda: LL.check_spec(dict(base, face="papyrus"), W, H, "en", "hello"), "not one of", "spec: an unknown face")
refused(lambda: LL.check_spec(dict(base, font="ja_gothic"), W, H, "en", "hello"), "not a font of this project",
        "spec: a font of another language")
# the refusal says whose font it is: hand_bold (Gaegu, Hangul and Latin only) on a Japanese
# project, a Latin font there, a name no language has
jbase = dict(base, lines=["こんにちは"])
refused(lambda: LL.check_spec(dict(jbase, font="hand_bold"), W, H, "ja", "こんにちは"),
        "hand_bold is a font for Korean, without the letters Japanese needs", "spec: a Korean font on a Japanese project: said so")
refused(lambda: LL.check_spec(dict(jbase, font="en_comic"), W, H, "ja", "こんにちは"),
        "en_comic is a font for English / German / Spanish and more, without the letters Japanese needs",
        "spec: a Latin font on a Japanese project: said so")
try:
    LL.check_spec(dict(base, font="no_such_font"), W, H, "en", "hello")
    check(False, "spec: an unknown font key refused")
except LL.Refused as e:
    check("is a font for" not in str(e) and "not a font of this project's language (English): one of" in str(e),
          "spec: an unknown font key: the plain refusal (%s)" % str(e)[:90])
refused(lambda: LL.check_spec(dict(base, writing="vertical"), W, H, "en", "hello"), "horizontally only",
        "spec: vertical for a horizontal-only target")
refused(lambda: LL.check_spec(dict(base, writing="diagonal"), W, H, "en", "hello"), "horizontal or vertical",
        "spec: an unknown writing")
refused(lambda: LL.check_spec({"letter_height_px": 20, "lines": ["HELLO"]}, W, H, "en", "hello"), "center is needed",
        "spec: no centre and no quad")
refused(lambda: LL.check_spec({"lines": ["HELLO"], "center": [5, 5]}, W, H, "en", "hello"), "letter_height_px is needed",
        "spec: no letter height")
refused(lambda: LL.check_spec(dict(base, letter_height_px="big"), W, H, "en", "hello"), "letter_height_px",
        "spec: a letter height that is not a number")
refused(lambda: LL.check_spec(dict(base, lines="HELLO"), W, H, "en", "hello"), "spec.lines is needed", "spec: lines as a string")
refused(lambda: LL.check_spec(dict(base, lines=["A"] * 13), W, H, "en", "a " * 13), "more than the 12",
        "spec: 13 lines")
refused(lambda: LL.check_spec(dict(base, lines=["A" * 201]), W, H, "en", "a" * 201), "longer than 200", "spec: a 201-letter line")
refused(lambda: LL.check_spec(dict(base, lines=["HEL\nLO"]), W, H, "en", "hello"), "control characters",
        "spec: a line break inside a line")
refused(lambda: LL.check_spec(dict(base, italic="yes"), W, H, "en", "hello"), "true or false", "spec: italic not a bool")
refused(lambda: LL.check_spec(dict(base, align="justify"), W, H, "en", "hello"), "left, center or right", "spec: align")
refused(lambda: LL.check_spec(dict(base, case="title"), W, H, "en", "hello"), "as_is or upper", "spec: case")
refused(lambda: LL.check_spec(dict(base, quad=[[0, 0], [1, 0], [1, 1]]), W, H, "en", "hello"), "four [x, y] corners",
        "spec: three corners")
refused(lambda: LL.check_spec(dict(base, quad=[[0, 0], [5, 0], [5, 5], [0, 5]]), W, H, "en", "hello"), "almost nothing",
        "spec: a quad of 25 px²")
refused(lambda: LL.check_spec(dict(base, outline={"color": "#fff", "width_px": 2, "blur": 3}), W, H, "en", "hello"),
        "spec.outline", "spec: an outline with an unknown key")
refused(lambda: LL.check_spec(dict(base, center=[float("nan"), 3]), W, H, "en", "hello"), "spec.center", "spec: a NaN centre")
refused(lambda: LL.check_spec(dict(base, plan="x" * 5000), W, H, "en", "hello"), "more than the 4096", "spec: over 4 KB")
refused(lambda: LL.check_spec(dict(base, lines=["GOODBYE"]), W, H, "en", "hello"), "does not write the line's translation",
        "spec: another text")
refused(lambda: LL.check_spec(["HELLO"], W, H, "en", "hello"), "a JSON object", "spec: not an object")
check(LL.MAX_LINES == spec_gate.MAX_LINES and LL.LINE_MAX == spec_gate.LINE_MAX
      and spec_gate.LIMITS["letter_height"][0] <= LL.HEIGHT[0] and LL.HEIGHT[1] <= spec_gate.LIMITS["letter_height"][1]
      and LL.OUTLINE_MAX <= spec_gate.LIMITS["outline_width"][1] and LL.SHADOW_MAX <= spec_gate.LIMITS["shadow"][1]
      and tuple(LL.TRACKING) == tuple(spec_gate.LIMITS["tracking"]) and tuple(LL.BEND) == tuple(spec_gate.LIMITS["bend"]),
      "the ranges lie inside the renderer's own gate")

# ------------------------------------------------------------------ make / state / public / shifted
look, cl = LL.make("app", W, H, "en", "Hello", "Hello", by="agent", now=100)
check(look == {"v": 1, "by": "agent", "for": "Hello", "t": 100, "default": True} and cl == [],
      "make: \"app\" = this app's letterer chosen for the line")
look, _ = LL.make({"spec": base}, W, H, "en", "hello", "<i>hello</i>", by="nobody", now=5)
check(look["by"] == "user" and look["for"] == "<i>hello</i>" and look["spec"]["lines"] == ["HELLO"] and LL.kind(look) == "spec",
      "make: a spec look; `for` = the stored translation, an unknown author = user")
refused(lambda: LL.make({"svg": "<svg/>"}, W, H, "en", "x", "x", svg_ok=False), "use a spec", "make: SVG where it cannot be drawn",
        code="not_available")
refused(lambda: LL.make({"spec": base, "svg": "<svg/>"}, W, H, "en", "x", "x"), "lettering:", "make: spec and svg together")
refused(lambda: LL.make("mine", W, H, "en", "x", "x"), "lettering:", "make: an unknown word")
unit = {"tr": "Hello", "look": {"v": 1, "by": "agent", "for": "Hello", "t": 1, "spec": dict(spec)}}
check(LL.state({}) is None and LL.state({"tr": "x", "look": None}) is None and LL.state({"tr": "x", "look": {"v": 1}}) is None
      and LL.state(unit) == "agent"
      and LL.state({"tr": "Hello", "look": dict(unit["look"], spec=None, default=True)}) == "app_by_agent"
      and LL.state({"tr": "Hello!", "look": unit["look"]}) == "stale"
      and LL.state({"ko": "Hello", "look": unit["look"]}) == "agent",
      "state: none / agent / app_by_agent / stale; the older key ko read as the translation")
sv = {"v": 1, "by": "agent", "for": "x", "t": 1, "svg": "<svg/>", "region": [1, 2, 30, 40]}
pub = LL.public({"tr": "x", "look": sv})
check(pub == {"state": "agent", "by": "agent", "t": 1, "svg_bytes": 6, "region": [1, 2, 30, 40]} and LL.public({}) is None,
      "public: the SVG's size, not its text")
m = LL.shifted(unit["look"], 10.4, -3)
m2 = LL.shifted(m, -10, 3)
check(m["off"] == [10, -3] and "off" not in m2 and "off" not in unit["look"], "shifted: off adds up, back to 0 = no off")
check(LL.page_bytes({"1": unit, "2": {"tr": "y"}}) == LL.size_of(unit["look"]) > 100, "size_of / page_bytes")

# ------------------------------------------------------------------ restore (☑ the hosted "Undo this change", seam 3)
import json  # noqa: E402

made, _ = LL.make({"spec": {"letter_height_px": 31, "lines": ["HELLO", "THERE"], "center": [130, 90],
                            "outline": {"colour": "white", "width_px": 2}}}, W, H, "en", "Hello there", "Hello there",
                  by="agent", now=1796668000)
moved = LL.shifted(made, 3, -2)
pub = json.loads(json.dumps(LL.public({"tr": "Hello there", "look": moved})))   # (as the detail gives it, through JSON)
rec = {k: pub[k] for k in ("by", "t", "off", "spec")}
back = LL.restore(rec, W, H, "en", "Hello there", "Hello there")
check(back == moved, "restore: the look as the detail gave it comes back exactly: by, t, off and the spec (%s)" % back)
app = LL.restore({"by": "user", "t": 7, "default": True}, W, H, "en", "x", "<b>x</b>")
check(app == {"v": 1, "by": "user", "for": "<b>x</b>", "t": 7, "default": True},
      "restore: \"this app's letterer\" with its maker and time; `for` = the stored translation")
check("off" not in LL.restore(dict(rec, off=[0, 0]), W, H, "en", "Hello there", "Hello there"), "restore: off [0, 0] = no off")
for bad, needle, why in (
        (dict(rec, state="agent"), "lettering.restore", "a key the record does not have"),
        (dict(rec, by="model2"), "lettering.restore", "an unknown maker"),
        (dict(rec, t=1.5), "lettering.restore", "a time that is not a whole number"),
        (dict(rec, t=True), "lettering.restore", "a time that is true"),
        (dict(rec, t=-1), "lettering.restore", "a negative time"),
        ({"by": "agent", "t": 1}, "lettering.restore", "neither spec nor default"),
        ({"by": "agent", "t": 1, "default": True, "spec": rec["spec"]}, "lettering.restore", "spec and default together"),
        ({"by": "agent", "t": 1, "default": True, "off": [1, 1]}, "lettering.restore", "a move with this app's letterer"),
        ({"by": "agent", "t": 1, "default": 1}, "lettering.restore", "default not true"),
        (dict(rec, off=[1.5, 0]), "restore.off", "a move that is not whole"),
        (dict(rec, off=[W + 1, 0]), "restore.off", "a move larger than the page"),
        (dict(rec, off=[1, 2, 3]), "restore.off", "a move of three numbers"),
        (dict(rec, spec=dict(rec["spec"], letter_height_px=900)), "not a stored lettering spec", "a spec the check would clamp"),
        (dict(rec, spec=dict(rec["spec"], letter_height_px="31px")), "not a stored lettering spec", "a spec in another form"),
        (dict(rec, spec=dict(rec["spec"], plan="made-up")), "not a stored lettering spec", "a spec with a key that is not stored"),
        (dict(rec, spec={"letter_height_px": 31, "lines": ["HELLO", "THERE"], "center": [130, 90]}), "not a stored lettering spec",
         "a spec with fields left out (not the stored form)"),
        (dict(rec, spec=dict(rec["spec"], lines=["ELSE"])), "does not write the line's translation", "a spec of another text"),
        (dict(rec, spec=dict(rec["spec"], wobble=1)), "unknown field", "a spec with an unknown field")):
    refused(lambda b=bad: LL.restore(b, W, H, "en", "Hello there", "Hello there"), needle, "restore refuses " + why)
refused(lambda: LL.restore({"by": "agent", "t": 1, "svg": "<svg/>", "region": [1, 2, 30, 40]}, W, H, "en", "x", "x"),
        "lettering.restore", "restore refuses an SVG look (the detail has no SVG text)")
refused(lambda: LL.restore(["agent"], W, H, "en", "x", "x"), "lettering.restore", "restore refuses a list")

# ------------------------------------------------------------------ draw: a spec
look, _ = LL.make({"spec": {"letter_height_px": 30, "lines": ["HELLO"], "center": [400, 300]}}, W, H, "en", "hello", "hello")
lay, at, log = LL.draw(look, W, H, "en")
ib = ink_box(lay, at)
reg = log["region"]
check(lay is not None and lay.size == (reg[2] - reg[0], reg[3] - reg[1]) and tuple(at) == (reg[0], reg[1])
      and lay.size[0] * lay.size[1] < W * H / 10, "draw: the layer covers only its region %s" % reg)
check(ib is not None and abs(mid(ib)[0] - 400) <= 2 and abs(mid(ib)[1] - 300) <= 2 and not log["clipped"],
      "draw: the letters are centred where the spec says (%s)" % ib)
sz = LL.layer_size(lay)
check(sz is not None and abs(sz - 30) <= 2 and abs(log["letter_height_drawn_px"] - 30) <= 1.5,
      "draw: the size asked for is drawn (layer %s, log %s)" % (sz, log["letter_height_drawn_px"]))
check(log["font_key"].startswith("en_"), "draw: the target language's font (%s)" % log["font_key"])
# the size of a drawn lettering: one letter with its edge, whatever touches in the picture
for dst, lines, px, ew in (("es", ["\u00d1AM", "\u00d1AM"], 20, 4), ("es", ["\u00d1AM", "\u00d1AM"], 44, 4), ("fr", ["MIAM", "MIAM"], 20, 4),
                           ("vi", ["NH\u00d3P", "NH\u00c9P"], 44, 1), ("vi", ["CH\u1ed8P"], 76, 4)):
    tx = " ".join(lines)
    lk, _ = LL.make({"spec": {"face": "shout", "weight": 4, "letter_height_px": px, "lines": lines, "center": [400, 300],
                              "fill": "#ffffff", "outline": {"color": "#000000", "width_px": ew}}}, W, H, dst, tx, tx)
    la, _, lg = LL.draw(lk, W, H, dst)
    one, pic = LL.drawn_size(la, lk["spec"], lg), LL.layer_size(la)
    check(abs(one - (px + 2 * ew)) <= 2 and pic > 1.25 * one,
          "drawn_size: %s set at %d px with an edge of %d is %.0f px (the picture alone: %.0f)" % (tx, px, ew, one, pic))
check(LL.drawn_size(lay, look["spec"], log) == sz and LL.drawn_size(lay, None, log) == sz
      and LL.drawn_size(lay, look["spec"], {}) == sz and LL.drawn_size(lay, look["spec"], log, vertical=True)
      == LL.layer_size(lay, True), "drawn_size: plain letters, an SVG and vertical writing stay as measured")
# …and of letters set smaller because their quad is too low for the size asked: the shrink counts once
for lines, hh in ((["MIAM"], 30), (["MIAM", "MIAM"], 60), (["MIAM"], 48)):
    tx = " ".join(lines)
    lk, _ = LL.make({"spec": {"face": "shout", "weight": 4, "letter_height_px": 60, "lines": lines, "center": [400, 300],
                              "quad": [[100, 300], [700, 300], [700, 300 + hh], [100, 300 + hh]], "fill": "#ffffff"}}, W, H, "fr", tx, tx)
    la, _, lg = LL.draw(lk, W, H, "fr")
    one, pic = LL.drawn_size(la, lk["spec"], lg), LL.layer_size(la)
    check(lg["shrunk"] < 0.9 and abs(one - pic) <= 2,
          "drawn_size: %d line(s) asked at 60 px in a quad %d px high are told as drawn (told %.1f, the picture %.1f, shrunk %s)"
          % (len(lines), hh, one, pic, lg["shrunk"]))
lay2, at2, _ = LL.draw(LL.shifted(look, 50, -20), W, H, "en")
ib2 = ink_box(lay2, at2)
check(ib2 is not None and abs(mid(ib2)[0] - 450) <= 2 and abs(mid(ib2)[1] - 280) <= 2, "draw: a moved look draws moved")
lay3, at3, log3 = LL.draw(LL.shifted(look, -5000, 0), W, H, "en")
check(lay3 is None and at3 is None and log3["clipped"], "draw: a look moved off the page draws nothing")
edge, _ = LL.make({"spec": {"letter_height_px": 30, "lines": ["HELLO"], "center": [10, 300]}}, W, H, "en", "hello", "hello")
lay4, at4, log4 = LL.draw(edge, W, H, "en")
check(lay4 is not None and at4[0] == 0 and log4["clipped"], "draw: letters cut at the page edge are reported (clipped)")
rot, _ = LL.make({"spec": {"letter_height_px": 30, "lines": ["HELLO THERE"], "center": [400, 300], "angle_deg": 30}},
                 W, H, "en", "hello there", "hello there")
lay5, at5, log5 = LL.draw(rot, W, H, "en")
d5 = LL.layer_look(lay5)
check(not log5["clipped"] and abs(abs(d5.get("turn", 0)) - 30) <= 3 and abs(d5["tall"] - 30) <= 3,
      "draw: a turned line is not cut by its region, measured flat at the size asked (%s)" % d5)
fat, _ = LL.make({"spec": {"letter_height_px": 30, "lines": ["HELLO"], "center": [400, 300], "bend": 1,
                           "outline": {"color": "#fff", "width_px": 12}, "shadow": {"color": "#000", "dx": 20, "dy": 20}}},
                 W, H, "en", "hello", "hello")
lay6, at6, log6 = LL.draw(fat, W, H, "en")
check(not log6["clipped"], "draw: outline, shadow and bend stay inside the region")
q, _ = LL.make({"spec": {"letter_height_px": 20, "lines": ["SIGN"], "quad": [[100, 100], [300, 120], [290, 200],
                                                                             [110, 180]]}}, W, H, "en", "sign", "sign")
lay7, at7, log7 = LL.draw(q, W, H, "en")
ib7 = ink_box(lay7, at7)
check(log7["region"] == [96, 96, 304, 204] and ib7 and ib7[0] >= 98 and ib7[2] <= 302 and log7["placed"] == "quad",
      "draw: a quad's region = its corners + 4, the letters inside (%s)" % ib7)
vj, _ = LL.make({"spec": {"letter_height_px": 24, "lines": ["こんにちは"], "center": [400, 300], "writing": "vertical"}},
                W, H, "ja", "こんにちは", "こんにちは")
lay8, at8, log8 = LL.draw(vj, W, H, "ja")
ib8 = ink_box(lay8, at8)
check(ib8 and (ib8[3] - ib8[1]) > 3 * (ib8[2] - ib8[0]) and log8["font_key"].startswith("ja_"),
      "draw: Japanese vertical is a tall column in a Japanese font (%s, %s)" % (ib8, log8["font_key"]))

# ------------------------------------------------------------------ letter_spec's font override
fl, flog = L.render_spec({"lines": ["HELLO"], "letter_height_px": 30, "center": [100, 50], "font": "en_comic_light"},
                         (200, 100), lang="en")
check(flog["font_key"] == "en_comic_light" and not flog["face_fallback"], "font override: the key replaces the face")
if fonts.usable("myeongjo") and not fonts.shipped("myeongjo"):
    _, k1 = L.render_spec({"lines": ["가나다"], "letter_height_px": 30, "center": [100, 50], "font": "myeongjo"},
                          (200, 100), lang="ko")
    _, k2 = L.render_spec({"lines": ["가나다"], "letter_height_px": 30, "center": [100, 50], "font": "myeongjo",
                           "shipped_only": True}, (200, 100), lang="ko", shipped_only=True)
    check(k1["font_key"] == "myeongjo" and k2["font_key"] == fonts.stand_in("myeongjo")
          and k2["face_fallback"] == "myeongjo -> " + fonts.stand_in("myeongjo"),
          "font override: a machine font on the bundled-fonts view = its shipped stand-in, logged (%s / %s)"
          % (k2["font_key"], k2["face_fallback"]))
else:
    check(True, "font override: (machine font myeongjo not installed here: stand-in case not run)")
_, k3 = L.render_spec({"lines": ["HELLO"], "letter_height_px": 30, "center": [100, 50], "font": "no_such_key"},
                      (200, 100), lang="en")
check(k3["font_key"].startswith("en_"), "font override: an unknown key is ignored (the face decides)")

# ------------------------------------------------------------------ check_svg / draw an SVG
SVG_OK = L.svg_available()[0]
TXT = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="100 100 200 80">'
       '<text x="200" y="150" font-size="30" text-anchor="middle" font-family="%s" fill="#000">%s</text></svg>')
clean, region, cl = LL.check_svg(TXT % ("papyrus", "HELLO"), W, H, "en", "hello")
check(region == [100, 100, 300, 180] and 'font-family="comic"' in clean and any("comic used" in c for c in cl),
      "check_svg: region = the viewBox; a family outside the faces -> comic, said (%s)" % cl)
clean2, _, cl2 = LL.check_svg(TXT % ("Sans Bold", "HELLO"), W, H, "en", "hello")
check('font-family="sans_bold"' in clean2 and cl2 == [], "check_svg: a face's spelling -> its key, no clamp")
nofam = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80"><text x="10" y="50" font-size="30">HI</text></svg>')
clean3, _, _ = LL.check_svg(nofam, W, H, "en", "hi")
check('font-family="comic"' in clean3, "check_svg: no family at all -> comic on the drawing")
from transapp.worker import svg_safe  # noqa: E402
rep = svg_safe.sanitise(clean, (200, 80))
check(rep["ok"] and not rep["unsafe"], "check_svg: what is stored passes the sanitiser again")
refused(lambda: LL.check_svg(TXT % ("comic", "GOODBYE"), W, H, "en", "hello"), "does not write", "svg: another text")
refused(lambda: LL.check_svg(TXT.replace(' viewBox="100 100 200 80"', ' width="200" height="80"') % ("comic", "HELLO"),
                             W, H, "en", "hello"), "needs viewBox", "svg: no viewBox")
refused(lambda: LL.check_svg(TXT.replace("100 100 200 80", "700 100 200 80") % ("comic", "HELLO"), W, H, "en", "hello"),
        "not inside the page", "svg: a viewBox past the page edge")
refused(lambda: LL.check_svg(TXT.replace("100 100 200 80", "100 100 5 80") % ("comic", "HELLO"), W, H, "en", "hello"),
        "each side", "svg: a side of 5 px")
refused(lambda: LL.check_svg(TXT.replace("100 100 200 80", "0 0 2048 2048") % ("comic", "HELLO"), 4000, 4000, "en", "hello"),
        "each side", "svg: more than 4 MP")
refused(lambda: LL.check_svg((TXT % ("comic", "HELLO")).replace("</svg>", "<script>alert(1)</script></svg>"), W, H, "en",
                             "hello"), "lettering.svg", "svg: a script")
refused(lambda: LL.check_svg((TXT % ("comic", "HELLO")).replace("</svg>", "<!--" + "x" * 25000 + "--></svg>"), W, H, "en",
                             "hello"), "more than the", "svg: over 24 KB")
refused(lambda: LL.check_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><path d="M0 0L50 50"/></svg>',
                             W, H, "en", "hello"), "does not write", "svg: letters drawn as paths, not text")
refused(lambda: LL.check_svg("", W, H, "en", "x"), "SVG text", "svg: empty")
tp = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><defs><path id="arc" d="M20 150 Q200 0 380 150"/>'
      '</defs><text font-size="28" font-family="comic"><textPath href="#arc">HI THERE</textPath></text></svg>')
try:
    _c, _r, _ = LL.check_svg(tp, W, H, "en", "hi there")
    check(_r == [0, 0, 400, 200], "check_svg: a <textPath> (rewritten letter by letter) still writes the translation")
except LL.Refused as e:
    check(False, "check_svg: a <textPath> refused (%s)" % e)
if SVG_OK:
    look, _ = LL.make({"svg": TXT % ("comic", "HELLO")}, W, H, "en", "hello", "hello")
    lay9, at9, log9 = LL.draw(look, W, H, "en")
    ib9 = ink_box(lay9, at9)
    check(lay9.size == (200, 80) and tuple(at9) == (100, 100) and ib9 and abs(mid(ib9)[0] - 200) <= 6
          and 115 <= ib9[1] and ib9[3] <= 160 and not log9["clipped"],
          "draw: an SVG lands 1:1 on its region (%s)" % ib9)
    lay10, at10, log10 = LL.draw(LL.shifted(look, 650, 0), W, H, "en")
    check(lay10 is not None and at10[0] == 750 and lay10.size[0] == 50 and log10["clipped"],
          "draw: an SVG moved past the edge is cut there and reported")
else:
    check(True, "draw: (no SVG rasteriser here: SVG draw not run)")

# ------------------------------------------------------------------ original_facts
def page_with(spec, ground=(255, 255, 255), size=(600, 300), lang="en"):
    """A made-up source page: `spec` drawn on a plain ground; -> (src, clean) arrays and the ink box."""
    bg = Image.new("RGBA", size, ground + (255,))
    lay, _log = L.render_spec(spec, size, lang=lang)
    src = Image.alpha_composite(bg, lay).convert("RGB")
    return np.asarray(src), np.asarray(bg.convert("RGB")), ink_box(lay)


src, cln, ib = page_with({"lines": ["HELLO"], "letter_height_px": 40, "center": [300, 150]})
f = LL.original_facts(src, cln, ib)
check(f["src_fill"] is not None and int(f["src_fill"][1:3], 16) < 60 and f["src_outline"] is None and f["src_dir"] == "h"
      and abs(f["src_px"] - 40) <= 3 and abs(f["src_angle"]) <= 2 and f["src_stacked"] is False,
      "original_facts: black letters, 40 px, flat, no outline (%s)" % f)
src, cln, ib = page_with({"lines": ["HELLO"], "letter_height_px": 50, "center": [300, 150], "fill": "#ffffff",
                          "outline": {"color": "#000000", "width_px": 5}}, ground=(128, 128, 128))
f = LL.original_facts(src, cln, ib)
check(f["src_fill"] and int(f["src_fill"][1:3], 16) > 200 and f["src_outline"] and int(f["src_outline"][1:3], 16) < 60
      and f["src_outline_px"] is not None and 2.5 <= f["src_outline_px"] <= 10,
      "original_facts: white letters with a black outline on grey: fill, outline colour and width (%s)" % f)
src, cln, ib = page_with({"lines": ["HELLO THERE"], "letter_height_px": 30, "center": [300, 150], "angle_deg": -20})
f = LL.original_facts(src, cln, ib)
check(f["src_angle"] is not None and abs(abs(f["src_angle"]) - 20) <= 3, "original_facts: a slanted line's angle (%s)" % f["src_angle"])
src, cln, ib = page_with({"lines": ["こんにちは"], "letter_height_px": 30, "center": [300, 150], "writing": "vertical"},
                         size=(600, 400), lang="ja")
f = LL.original_facts(src, cln, ib, vertical=True)
check(f["src_dir"] == "v" and f["src_angle"] == 0.0 and f["src_px"] is not None, "original_facts: a vertical column (%s)" % f)
f = LL.original_facts(src, cln, [10, 10, 11, 11])
check(f["src_px"] is None or f["src_px"] >= 0, "original_facts: a tiny box answers without failing")
f = LL.original_facts(src, cln, ib, measured_px=33.3)
check(f["src_px"] == 33.3, "original_facts: the letterer's own measure wins")


def sound_word(size, edge, ground, floor=None, fill="#ffffff", line="#141210"):
    """A sound word as comics draw it on the art: `size` px letters with an `edge` px line round them, on `ground` (with a
    `floor` of another colour under its lower half), erased cleanly; the erase's own region is a box round the word."""
    spec = {"lines": ["HELLO"], "letter_height_px": size, "center": [300, 150], "fill": fill,
            "outline": {"color": line, "width_px": edge} if edge else None}
    src, cln, ib = page_with(spec, ground=ground)
    if floor:
        low = page_with(spec, ground=floor)
        src, cln = (np.concatenate([a[:150], b[150:]]) for a, b in ((src, low[0]), (cln, low[1])))
    reg = np.zeros(src.shape[:2], bool)
    reg[int(ib[1]) - 6:int(ib[3]) + 6, int(ib[0]) - 6:int(ib[2]) + 6] = True
    return src, cln, ib, reg


# (the edge's dark and the letters' white make a grey middle colour: near the ground's, it had read as "the surface was
# repainted", the edge was dropped with the ground, and the planner was told an edge without its width, or dark letters)
for name, args in (("on a light wall", (70, 5, (250, 224, 130))), ("on a road", (36, 5, (110, 108, 104))),
                   ("on dark wood", (36, 6, (128, 82, 24))), ("across two grounds", (50, 5, (214, 160, 78), (104, 98, 92))),
                   ("yellow letters on a wall", (60, 5, (232, 220, 196), None, "#ffe040"))):
    src, cln, ib, reg = sound_word(*args)
    f = LL.original_facts(src, cln, ib, region=reg)
    check(f["src_fill"] and int(f["src_fill"][1:3], 16) > 200 and f["src_outline"] and int(f["src_outline"][1:3], 16) < 60
          and f["src_outline_px"] and 0.6 * args[1] <= f["src_outline_px"] <= 1.6 * args[1]
          and abs(f["src_px"] - args[0]) <= 0.12 * args[0],
          "original_facts: white letters with a dark edge %s keep both colours, the edge's width and their size (%s)" % (name, f))
# letters made of separate strokes: the white insides of an outlined syllable are pieces of it (told: half the size)
for word, lines, rough, want in (("꼬르륵", 1, 60, 60), ("골골", 1, 60, 60), ("냠냠", 1, 60, 60), ("골골", 2, 60, None)):
    spec = {"lines": [word] * lines, "letter_height_px": 60, "center": [300, 150], "fill": "#ffffff", "line_spacing": 1.0,
            "outline": {"color": "#141210", "width_px": 6}}
    src, cln, ib = page_with(spec, ground=(128, 82, 24), lang="ko")
    small = LL.original_facts(src, cln, ib)["src_px"]
    f = LL.original_facts(src, cln, ib, rough_px=rough)
    if want:
        check(small < 0.8 * want and abs(f["src_px"] - want) <= 0.15 * want,
              "original_facts: outlined %s is measured by whole syllables (%s px, by its insides %s)" % (word, f["src_px"], small))
    else:
        check(f["src_px"] <= 1.15 * 60, "original_facts: two outlined lines are not one letter (%s px)" % f["src_px"])
check(LL.original_facts(src, cln, ib, rough_px=20)["src_px"] == small,
      "original_facts: … nor letters far larger than the line's rough size")
# the same upright (a column) and slanted: outlined letters that touch climb with their line and make one piece, higher
# than a letter
from transapp.worker import typeset  # noqa: E402
for word, lang, way, more in (("꼬르륵", "ko", "column", {"writing": "vertical"}), ("골골", "ko", "column", {"writing": "vertical"}), ("ゴゴゴ", "ja", "slanted", {"angle_deg": 18}),
                              ("ざわざわ", "ja", "slanted", {"angle_deg": -15}), ("꼬르륵", "ko", "slanted", {"angle_deg": 18})):
    spec = {"lines": [word], "letter_height_px": 60, "center": [300, 150], "fill": "#ffffff", "outline": {"color": "#141210", "width_px": 7}, **more}
    if "writing" in more:
        spec["letter_height_px"] = 48
    src, cln, ib = page_with(spec, ground=(128, 82, 24), lang=lang)
    f = LL.original_facts(src, cln, ib, vertical="writing" in more, rough_px=typeset.source_size([{"bbox": ib}], word))
    check(f["src_px"] and 0.8 * spec["letter_height_px"] <= f["src_px"] <= 1.3 * spec["letter_height_px"],
          "original_facts: outlined %s, %s: one letter's size (%s px of %s)" % (word, way, f["src_px"], spec["letter_height_px"]))
src, cln, ib, reg = sound_word(50, 0, (255, 255, 255), (110, 108, 104), fill="#101010")
f = LL.original_facts(src, cln, ib, region=reg)
check(f["src_fill"] and int(f["src_fill"][1:3], 16) < 60 and abs(f["src_px"] - 50) <= 5,
      "original_facts: black letters across a white wall and a road are black, not the wall's white (%s)" % f)
# the surface really repainted, by a patch over a part of the region only: still read from the source
_bg = np.full((90, 200, 3), (50, 50, 60), np.uint8)
_sp = _bg.copy()
for _x in range(15, 180, 35):
    _sp[20:80, _x:_x + 10] = 235
_er = _sp.copy()
_er[14:86, 8:120] = 235
_rg = np.zeros((90, 200), bool)
_rg[14:86, 8:192] = True
check(L.original(Image.fromarray(_sp), Image.fromarray(_er), None, _rg)[2] == "source",
      "original: light letters under a light patch over a part of the region are still read from the source")


def plate_sign(text, with_text=True):
    """A made-up sign as the 12-11 made-up pages drew one (a deployed defect): bold black 44 px letters drawn by PIL on a
    205 grey plate with a dark 5 px border; the erased page is the same drawing without the letters."""
    from PIL import ImageDraw, ImageFont
    im = Image.new("RGB", (600, 400), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([188, 127, 412, 273], fill=(205, 205, 205), outline=(40, 40, 40), width=5)
    if with_text:
        path, idx = L.font_path("gothic_shipped", "ko")
        fo = ImageFont.truetype(path, 44, index=idx)
        d.text((300 - d.textlength(text, font=fo) / 2, 171), text, fill="black", font=fo)
    return np.asarray(im)


src, cln = plate_sign("서점"), plate_sign("", False)
_m = np.abs(src.astype(int) - cln.astype(int)).max(axis=2) > 30
_ys, _xs = np.nonzero(_m)
f = LL.original_facts(src, cln, [int(_xs.min()) - 4, int(_ys.min()) - 4, int(_xs.max()) + 5, int(_ys.max()) + 5])
check(f["src_outline"] is None and f["src_fill"] and int(f["src_fill"][1:3], 16) < 60 and f["src_px"]
      and 30 <= f["src_px"] <= 46,
      "original_facts: bold black letters on a grey plate are black, about 40 px, with no outline; their soft edge is "
      "no fill (12-11: read as a grey fill in a black outline, 21.8 px; with the made-up pages' font 3.4 px) (%s)" % f)
src, cln, ib = page_with({"lines": ["HELLO"], "letter_height_px": 50, "center": [300, 150], "fill": "#ffff00",
                          "outline": {"color": "#000000", "width_px": 6}}, ground=(205, 205, 205))
f = LL.original_facts(src, cln, ib)
check(f["src_fill"] and int(f["src_fill"][1:3], 16) > 200 and int(f["src_fill"][5:7], 16) < 60 and f["src_outline"]
      and int(f["src_outline"][1:3], 16) < 60 and f["src_px"] and 45 <= f["src_px"] <= 55,
      "original_facts: yellow letters in a black outline on a grey plate keep their fill and outline (%s)" % f)
src, cln, ib = page_with({"lines": ["HELLO"], "letter_height_px": 50, "center": [300, 150], "fill": "#ffffff",
                          "outline": {"color": "#000000", "width_px": 8}}, ground=(128, 128, 128))
f = LL.original_facts(src, cln, ib)
check(f["src_fill"] and int(f["src_fill"][1:3], 16) > 200 and f["src_outline"] and int(f["src_outline"][1:3], 16) < 60
      and f["src_px"] and 45 <= f["src_px"] <= 55,
      "original_facts: white letters in a thick black outline keep their outline (%s)" % f)
# ---- sized: the lettering `by` times as large
base, _c = LL.check_spec({"lines": ["HELLO"], "letter_height_px": 20, "center": [300, 150], "fill": "#000000",
                          "outline": {"color": "#ffffff", "width_px": 5}, "shadow": {"color": "#000000", "dx": -4, "dy": 3}},
                         800, 600, "en", "HELLO")
kept = repr(base)
s2, by = LL.sized(base, 1.5, 800, 600)
check(by == 1.5 and s2["letter_height_px"] == 30 and s2["outline"]["width_px"] == 7.5 and (s2["shadow"]["dx"], s2["shadow"]["dy"]) == (-6, 4.5)
      and s2["center"] == base["center"] and repr(base) == kept, "sized: every length x 1.5 about its middle, the spec given is not touched")
check(LL.sized(base, 1.0, 800, 600) == (base, 1.0), "sized: by 1 = the same spec")
check(LL.sized(base, 0.1, 800, 600)[1] == 0.3 and LL.sized(base, 100, 800, 600)[1] == 8
      and LL.sized(dict(base, outline=None, shadow=None), 100, 800, 600)[1] == 20,
      "sized: stops at the smallest letters, the widest outline and the largest letters")
qs = dict(base, outline=None, shadow=None, quad=[[100, 100], [500, 100], [500, 200], [100, 200]], center=[300, 150])
s3, by = LL.sized(qs, 1.2, 800, 600)
check(by == 1.2 and [[round(v, 6) for v in p] for p in s3["quad"]] == [[60, 90], [540, 90], [540, 210], [60, 210]],
      "sized: four corners grow about their middle (%s)" % s3["quad"])
s4, by = LL.sized(qs, 2, 800, 600)
check(abs(by - 1.5) < 1e-9 and min(p[0] for p in s4["quad"]) >= -1e-6, "sized: … up to the page's edge (%s, %s)" % (by, s4["quad"]))
s5, by = LL.sized(dict(qs, center=[0.0, 0.0]), 1.2, 800, 600)
c5, cl5 = LL.check_spec(s5, 800, 600, "en", " ".join(base["lines"]))
check(by == 1.2 and s5["center"] == [0.0, 0.0] and s5["quad"] == s3["quad"] and not cl5 and c5["quad"] == [[round(v, 1) for v in p] for p in s5["quad"]]
      and LL.draw({"spec": s5}, 800, 600, "en")[0] is not None,
      "sized: a center that four corners do not use stays where it is, on the page; the lettering is taken and drawn (%s, %s)" % (s5["center"], cl5))
low = dict(base, letter_height_px=6.0)
check(LL.sized(low, 0.8, 800, 600)[1] == 1.0 and LL.sized(low, 1.5, 800, 600)[1] == 1.5,
      "sized: at the smallest letters smaller changes nothing, larger does")

src, cln, ib = page_with({"lines": ["HELLO"], "letter_height_px": 50, "center": [300, 150], "fill": "#000000",
                          "outline": {"color": "#ffffff", "width_px": 4}}, ground=(40, 90, 200))
f = LL.original_facts(src, cln, ib)
check(f["src_fill"] and int(f["src_fill"][1:3], 16) < 60 and f["src_outline"] and int(f["src_outline"][1:3], 16) > 200
      and f["src_px"] and 45 <= f["src_px"] <= 55,
      "original_facts: black letters in a white outline on blue keep their outline (%s)" % f)

print()
for x in FAILS:
    print("  failed:", x)
print("%d/%d passed" % (passed, passed + failed))
sys.exit(1 if failed else 0)
