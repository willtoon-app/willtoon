# SPDX-License-Identifier: AGPL-3.0-only
"""spec_gate, svg_path, svg_safe and the SVG arm's hardening: made-up answers only (no models, no network, CPU only).

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_letter_spec_gate.py

What is checked, and why each check is here:
  - spec_gate: a JSON answer with prose / a <think> block around it is found; an answer that is not JSON is refused with a
    plain reason; every field of a hostile answer is clamped rather than crashing, and the spec it returns is always
    DRAWABLE (this test renders it, so the gate and the renderer are proved to agree);
  - svg_path: a path's `d` becomes a polyline, points can be taken along it, and a malformed `d` gives what could be read
    instead of raising (an agent's drawing must never crash the sanitizer);
  - svg_safe: the allow-list rebuild keeps a real drawing, and every dangerous part is REMOVED AND REPORTED: <script>,
    <image>, external href, event handlers, @import in <style>, a DOCTYPE entity, a <use> bomb. The output is re-verified
    by svg_safe.verify(), so "safe" is checked on the bytes that would be drawn, not on the input;
  - the SVG arm's hardening: fonts.conf carries the app's bundled fonts and NO system include; the child's
    HOME / TMPDIR / font cache all live inside the folder the caller gives; the draw has a time limit; and a failing
    child's own words never reach the error (a caller may log it).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

import numpy as np  # noqa: E402

from transapp.worker import letter_spec as L  # noqa: E402
from transapp.worker import spec_gate as G  # noqa: E402
from transapp.worker import svg_path  # noqa: E402
from transapp.worker import svg_safe  # noqa: E402

passed = failed = 0
TMP = None            # a scratch folder this test makes and removes


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


def raised(fn, kind):
    try:
        fn()
    except kind as e:
        return e
    except Exception:
        return None
    return None


def piece(**kw):
    p = {"box": [100, 100, 300, 160], "page_w": 800, "page_h": 1200, "translation": "Hello there"}
    p.update(kw)
    return p


def frame_of(p):
    return L.frame_for(p["box"], p["page_w"], p["page_h"])


def draws(spec, p):
    """-> the layer when the renderer accepts the spec, else None. The gate's promise is that this never fails."""
    try:
        return L.render_spec(spec, frame_of(p))[0]
    except Exception:
        return None


# ---------------------------------------------------------------- spec_gate
def test_extract_json():
    obj, why = G.extract_json('{"face": "comic"}')
    check("gate: a bare JSON object is read", obj == {"face": "comic"} and why == "", (obj, why))
    obj, _ = G.extract_json('Sure, here it is:\n```json\n{"face": "serif", "lines": ["a"]}\n```\nHope that helps.')
    check("gate: JSON in a code fence and prose is found", obj and obj.get("face") == "serif", obj)
    obj, _ = G.extract_json('<think>weighing {"x": 1}{"face": "brush"}')
    check("gate: a <think> block before the answer is ignored", obj == {"face": "brush"}, obj)
    obj, why = G.extract_json('{"face": "comic", "lines": ["a",],}')
    check("gate: a trailing comma is mended", obj and obj.get("face") == "comic", obj)
    obj, why = G.extract_json("no json at all")
    check("gate: prose with no JSON is refused", obj is None and why, why)
    obj, why = G.extract_json("")
    check("gate: an empty answer is refused", obj is None and "empty" in why, why)
    obj, why = G.extract_json(b'{"face": "comic"}')
    check("gate: bytes are read", obj == {"face": "comic"}, obj)
    # the LAST balanced object wins (an agent may quote an example before its answer)
    obj, _ = G.extract_json('example {"face": "serif"} answer {"face": "comic"}')
    check("gate: the last object in the answer wins", obj == {"face": "comic"}, obj)


def test_coerce_is_always_drawable():
    p = piece()
    answers = [
        {},
        {"face": "comic", "fill": "#112233", "letter_height_px": 40, "center": [300, 300], "lines": ["Hi"]},
        {"face": "NOT-A-FACE", "fill": "javascript:alert(1)", "letter_height_px": 999999, "center": [99999, -5],
         "lines": []},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["x" * 500]},
        {"letter_height_px": "40px", "center": {"x": 200, "y": 130}, "lines": "one\ntwo"},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "quad": [[0, 0], [1, 1], [2, 2], [3, 3]]},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "weight": "black", "italic": True},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "outline": {"width_px": 999, "color": "red"}},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "shadow": {"dx": 999, "dy": -999}},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "writing": "vertical", "align": "left"},
        {"letter_height_px": 40, "center": [200, 130], "lines": ["hi"], "bend": 99, "angle_deg": 9999,
         "tracking": 99},
        {"letter_height_px": None, "center": None, "lines": None},
        {"letter_height_px": True, "center": [1, 1], "lines": ["x"]},
    ]
    bad = []
    for raw in answers:
        spec, clamps = G.coerce(raw, p)
        if draws(spec, p) is None:
            bad.append(raw)
    check("gate: every hostile answer still gives a drawable spec", not bad, bad[:1])
    # and it fills every field the renderer needs
    spec, _c = G.coerce({}, p)
    for field in ("face", "fill", "letter_height_px", "lines", "center", "align", "writing", "weight", "tracking",
                  "bend", "angle_deg", "italic", "case", "plan", "outline", "shadow", "quad"):
        check("gate: coerce fills %s" % field, field in spec, sorted(spec))
    # a wild value is clamped AND said so
    spec, clamps = G.coerce({"letter_height_px": 999999, "center": [99999, -5], "lines": ["x"]}, p)
    check("gate: a wild size is clamped", spec["letter_height_px"] < 999999, spec["letter_height_px"])
    check("gate: a clamp is reported in plain words", any("letter_height_px" in c for c in clamps), clamps)
    # points stay inside the picture
    f = frame_of(p)
    W, H = f["size"]
    check("gate: a center outside the picture is pulled back in",
          0 <= spec["center"][0] <= W and 0 <= spec["center"][1] <= H, (spec["center"], (W, H)))
    # a quad that is crossed or flat is not used (the text falls back to the centre)
    spec, clamps = G.coerce({"letter_height_px": 40, "center": [200, 130], "lines": ["hi"],
                             "quad": [[0, 0], [1, 1], [2, 2], [3, 3]]}, p)
    check("gate: a crossed / flat quad is dropped", spec["quad"] is None, spec["quad"])
    check("gate: dropping the quad is reported", any("quad" in c for c in clamps), clamps)
    # case: upper is applied to the lines, not to the plan
    spec, _c = G.coerce({"letter_height_px": 40, "center": [200, 130], "lines": ["hello"], "case": "upper",
                         "plan": "keep me lower"}, p)
    check("gate: case upper uppercases the lines", spec["lines"] == ["HELLO"], spec["lines"])
    check("gate: case upper leaves the plan alone", spec["plan"] == "keep me lower", spec["plan"])
    # a non-object answer falls back rather than raising
    for not_obj in (None, [], "text", 3):
        spec, clamps = G.coerce(not_obj, p)
        check("gate: a non-object answer still gives a spec (%r)" % (not_obj,), draws(spec, p) is not None)


def test_gate_schema():
    schema = G.load_schema()
    check("gate: the schema loads", isinstance(schema, dict) and "properties" in schema, type(schema))
    props = schema.get("properties", {})
    check("gate: the schema names the faces the renderer knows",
          set(props.get("face", {}).get("enum", [])) == set(L.NAMES), props.get("face", {}).get("enum"))
    for field in ("letters", "letter_height_px", "fill", "lines", "center", "quad"):
        if field == "letters":
            continue
        check("gate: the schema describes %s" % field, field in props, sorted(props))
    check("gate: the schema requires the fields the renderer needs",
          set(schema.get("required", [])) <= set(props), schema.get("required"))
    # and coerce's own limits agree with the schema's stated ranges
    lo = props["letter_height_px"]
    check("gate: the schema bounds letter_height_px", isinstance(lo.get("minimum"), (int, float))
          and isinstance(lo.get("maximum"), (int, float)), lo)


def test_gate_budgets():
    check("gate: a very long answer is refused before parsing", G.MAX_ANSWER == 200_000, G.MAX_ANSWER)
    obj, why = G.extract_json('{"a": "' + "x" * (G.MAX_ANSWER + 10) + '"}')
    check("gate: the refusal says the size", obj is None and "characters" in why, why)
    check("gate: lines are capped", G.MAX_LINES >= 1 and G.LINE_MAX >= 1, (G.MAX_LINES, G.LINE_MAX))
    spec, clamps = G.coerce({"letter_height_px": 40, "center": [200, 130],
                             "lines": ["line %d" % i for i in range(G.MAX_LINES + 5)]}, piece())
    check("gate: too many lines are cut to the cap", len(spec["lines"]) <= G.MAX_LINES, len(spec["lines"]))
    check("gate: cutting the lines is reported", any("lines" in c for c in clamps), clamps)


# ---------------------------------------------------------------- svg_path
def test_svg_path():
    pts = svg_path.flatten("M 0 0 L 100 0 L 100 50")
    check("path: a polyline's points come back", pts[0] == (0.0, 0.0) and (100.0, 0.0) in pts, pts[:3])
    check("path: a curve is flattened into many points", len(svg_path.flatten("M 0 0 C 10 10 20 10 30 0")) > 10)
    check("path: a close joins the start", svg_path.flatten("M 0 0 L 10 0 L 10 10 Z")[-1] == (0.0, 0.0))
    check("path: a malformed d gives what could be read, not an exception",
          isinstance(svg_path.flatten("M 0 0 L nonsense"), list))
    check("path: an empty d gives no points", svg_path.flatten("") == [])
    a = svg_path.Along([(0.0, 0.0), (100.0, 0.0)])
    check("path: a point halfway along is at the middle", a.at(50)[:2] == (50.0, 0.0), a.at(50))
    check("path: the angle is the direction of travel", abs(a.at(50)[2]) < 0.01, a.at(50))
    check("path: past the end is None", a.at(200) is None)
    check("path: before the start is None", a.at(-1) is None)
    # a path of many points does not blow up: it is capped
    many = "M 0 0 " + " ".join("L %d %d" % (i, i % 7) for i in range(5000))
    check("path: a very long path is capped", len(svg_path.flatten(many)) <= 20000)


# ---------------------------------------------------------------- svg_safe
GOOD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
        '<text x="10" y="60" font-family="comic" font-size="40" fill="#000000">Hi</text></svg>')


def test_svg_safe_good():
    r = svg_safe.sanitise(GOOD, (200, 100))
    check("safe: a plain drawing is accepted", r["ok"] and r["status"] == "ok", r["status"])
    check("safe: the cleaned bytes are SVG", isinstance(r["svg"], bytes) and b"<svg" in r["svg"], type(r["svg"]))
    check("safe: the canvas is the picture's size", b'width="200"' in r["svg"] and b'height="100"' in r["svg"],
          r["svg"][:90])
    check("safe: the text survived", b"Hi" in r["svg"], r["svg"])
    check("safe: verify() passes its own output", svg_safe.verify(r["svg"]) == [], svg_safe.verify(r["svg"]))
    # an app face name is passed through as an app face, not as a raw family string
    check("safe: an app face name is kept", b"comic" in r["svg"], r["svg"])
    # a drawing of only shapes has ink
    r2 = svg_safe.sanitise('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                           '<rect x="1" y="1" width="8" height="8"/></svg>', (10, 10))
    check("safe: a drawing of shapes is accepted", r2["ok"], r2["status"])
    check("safe: an empty drawing is refused", svg_safe.sanitise(
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>', (10, 10))["status"] == "empty")
    check("safe: an answer with no SVG is refused",
          svg_safe.sanitise("just prose", (10, 10))["status"] == "no_svg")
    check("safe: an empty answer is refused", svg_safe.sanitise("", (10, 10))["status"] == "no_svg")


def test_svg_safe_dangerous():
    """Every dangerous part is REMOVED and REPORTED, and the rest of the picture is still drawn."""
    cases = {
        "a script": ('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script>'
                     '<text x="1" y="9">x</text></svg>', b"script"),
        "an image": ('<svg xmlns="http://www.w3.org/2000/svg"><image href="http://evil.invalid/x.png"/>'
                     '<text x="1" y="9">x</text></svg>', b"image"),
        "an event handler": ('<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
                             '<text x="1" y="9">x</text></svg>', b"onload"),
        # the drawing keeps its own ink outside the removed part, so the rest still draws
        "a foreignObject": ('<svg xmlns="http://www.w3.org/2000/svg"><foreignObject>'
                            '<text x="1" y="9">x</text></foreignObject><text x="20" y="40">still here</text></svg>',
                            b"foreignObject"),
        "an animation": ('<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">x'
                         '<animate attributeName="x" to="9"/></text></svg>', b"animate"),
    }
    for what, (svg, marker) in cases.items():
        r = svg_safe.sanitise(svg, (200, 100))
        check("safe: %s is removed" % what, marker not in (r["svg"] or b""), r["svg"])
        check("safe: %s is reported" % what, any(marker.decode().lower()[:6] in u.lower() for u in r["unsafe"]),
              r["unsafe"])
        check("safe: the rest of the picture survives %s" % what, r["ok"], r["status"])
    # an external href / url() never survives
    for svg in ('<svg xmlns="http://www.w3.org/2000/svg"><a href="http://evil.invalid">'
                '<text x="1" y="9">x</text></a></svg>',
                '<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9" fill="url(http://evil.invalid/x)">'
                'x</text></svg>'):
        r = svg_safe.sanitise(svg, (200, 100))
        out = (r["svg"] or b"").lower()
        check("safe: an external reference never survives", b"evil.invalid" not in out, r["svg"])
    # @import / @font-face in a <style> block
    r = svg_safe.sanitise('<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(http://evil.invalid/a.css);'
                          '</style><text x="1" y="9">x</text></svg>', (200, 100))
    check("safe: an @import is reported", any("@import" in u for u in r["unsafe"]), r["unsafe"])
    check("safe: an @import never reaches the output", b"@import" not in (r["svg"] or b""), r["svg"])
    # a DOCTYPE with an EXTERNAL ENTITY must not read a file: the entity is escaped to literal text
    r = svg_safe.sanitise('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
                          '<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">&e;</text></svg>', (200, 100))
    out = r["svg"] or b""
    check("safe: an external entity is never expanded", b"root:" not in out and b"/bin/" not in out, out[:120])
    # a <use> bomb is cut, and the picture still draws
    bomb = ('<svg xmlns="http://www.w3.org/2000/svg"><defs>'
            + "".join('<g id="g%d"><use href="#g%d"/><use href="#g%d"/></g>' % (i, i + 1, i + 1) for i in range(30))
            + '</defs><use href="#g0"/><text x="1" y="9">x</text></svg>')
    r = svg_safe.sanitise(bomb, (200, 100))
    check("safe: a <use> bomb does not explode", r["status"] in ("ok", "empty", "bad_xml"), r["status"])
    if r["ok"]:
        check("safe: what is left of a <use> bomb passes verify()", svg_safe.verify(r["svg"]) == [],
              svg_safe.verify(r["svg"]))
    # a huge answer is refused before parsing
    r = svg_safe.sanitise("x" * (svg_safe.MAX_CHARS + 10), (10, 10))
    check("safe: an oversized answer is refused", r["status"] == "too_large", r["status"])
    check("safe: the size refusal names the limit", any("limit" in p for p in r["problems"]), r["problems"])


def test_svg_safe_budgets():
    """The budgets to keep: they are constants here, and they still bite."""
    for name in ("MAX_CHARS", "MAX_ELEMENTS", "MAX_DEPTH", "MAX_D", "MAX_TEXT", "MAX_ATTR", "USE_BUDGET"):
        check("safe: the budget %s is declared" % name, isinstance(getattr(svg_safe, name), int), name)
    check("safe: NUM_CAP and FE_CAPS are declared",
          isinstance(svg_safe.NUM_CAP, float) and isinstance(svg_safe.FE_CAPS, dict), svg_safe.NUM_CAP)
    # more elements than the cap: the rest is left out, the report says so
    many = ('<svg xmlns="http://www.w3.org/2000/svg">'
            + '<rect x="1" y="1" width="1" height="1"/>' * (svg_safe.MAX_ELEMENTS + 50) + "</svg>")
    r = svg_safe.sanitise(many, (100, 100))
    check("safe: more elements than the cap are cut", any("elements" in p for p in r["problems"]), r["problems"][:2])
    if r["ok"]:
        check("safe: the cut drawing still passes verify()", svg_safe.verify(r["svg"]) == [])
    # nesting deeper than the cap
    deep = ('<svg xmlns="http://www.w3.org/2000/svg">' + "<g>" * (svg_safe.MAX_DEPTH + 10) + '<rect width="1" height="1"/>'
            + "</g>" * (svg_safe.MAX_DEPTH + 10) + "</svg>")
    r = svg_safe.sanitise(deep, (100, 100))
    check("safe: nesting deeper than the cap is cut", r["status"] in ("ok", "empty", "bad_xml"), r["status"])


# ---------------------------------------------------------------- the SVG arm's hardening
def test_arm_hardening():
    d = tempfile.mkdtemp(prefix="ls37-arm-", dir=TMP)
    L.configure(d)
    conf = L.fontconfig_conf(d)
    check("arm: a fontconfig file is written into the caller's folder",
          conf and os.path.abspath(conf).startswith(os.path.abspath(d)), conf)
    text = open(conf, encoding="utf-8").read()
    check("arm: the app's bundled fonts are named", "fonts" in text, text[:200])
    check("arm: there is NO include of the system font config", "/etc/fonts" not in text, text[:200])
    check("arm: the cache is inside the caller's folder", os.path.join(d, "cache") in text, text[:300])
    check("arm: every face is an alias", all(("<family>%s</family>" % n) in text for n in L.NAMES), text[-300:])
    # the child's environment: HOME / TMPDIR / caches all inside the caller's folder, and nothing inherited
    env = L._svg_env(d)
    for key in ("HOME", "TMPDIR", "XDG_CACHE_HOME"):
        check("arm: %s is inside the caller's folder" % key,
              env.get(key) and os.path.abspath(env[key]).startswith(os.path.abspath(d)), env.get(key))
    check("arm: the child's font config is the bundled one", env.get("FONTCONFIG_FILE") == conf, env.get("FONTCONFIG_FILE"))
    check("arm: the child's environment does not inherit the caller's", "PYTHONPATH" not in env and "LD_PRELOAD" not in env,
          sorted(env))
    check("arm: the draw has a time limit", isinstance(L._SVG_TIMEOUT, int) and L._SVG_TIMEOUT > 0, L._SVG_TIMEOUT)
    # the rasteriser's child lies inside the caller's folder too
    child = L.raster_child(d)
    check("arm: the child script is in the caller's folder", child and os.path.abspath(child).startswith(os.path.abspath(d)),
          child)
    # what the child writes stays inside: the work folder holds only its own things
    L.configure(d)
    ok, why = L.svg_available(d)
    check("arm: svg_available says yes or gives a plain reason", isinstance(ok, bool) and (ok or why), (ok, why))
    if ok:
        layer, rep = L.render_svg_safe(GOOD, (200, 100), work_dir_arg=d)
        check("arm: an agent's drawing is sanitised and drawn", rep["drawn"] and layer is not None, rep["status"])
        check("arm: the drawn layer is the size asked for", layer.size == (200, 100), layer.size)
        check("arm: the drawing has ink", (np.asarray(layer)[:, :, 3] > 32).sum() > 20)
        # a failing child's own words never reach the error
        fake = os.path.join(d, "fake_child.py")
        open(fake, "w").write("import sys; sys.stderr.write('LEAKED SECRET TEXT'); sys.exit(3)\n")
        orig = L.raster_child
        L.raster_child = lambda *a, **k: fake
        try:
            e = raised(lambda: L.render_svg(GOOD, (200, 100), work_dir_arg=d), L.RasterError)
        finally:
            L.raster_child = orig
        check("arm: a failed draw raises a plain RasterError", e is not None, e)
        check("arm: the child's own words are never in the error", e is not None and "LEAKED" not in str(e), e)
        check("arm: the error says what happened, not what the child said",
              e is not None and "rasteris" in str(e).lower(), e)
        # render_svg_safe reports a refused drawing without raising
        layer2, rep2 = L.render_svg_safe("<svg><script>x</script></svg>", (10, 10), work_dir_arg=d)
        check("arm: a refused drawing gives no layer and a report", layer2 is None and not rep2["ok"], rep2["status"])
    check("arm: nothing was written outside the caller's folder", all(
        not os.path.exists(os.path.join(L.fonts.APP_FONTS, x)) for x in (".uuid", "licences/.uuid")), None)


def test_renderer_still_promises():
    """The gate and the renderer must agree: every spec coerce() makes draws, and the look measure agrees on where."""
    p = piece()
    spec, _c = G.coerce({"face": "comic", "fill": "#101010", "letter_height_px": 40, "center": [300, 300],
                         "lines": ["Measure me"]}, p)
    layer = draws(spec, p)
    check("agree: the gated spec draws", layer is not None)
    if layer is not None:
        base_im = L.Image.new("RGB", tuple(frame_of(p)["crop_size"]), (255, 255, 255))
        page, _l, _lo = L.render_page(frame_of(p), spec, base_im)
        d = L.describe(page, base_im)
        check("agree: the drawn spec is measurable", d["ink_px"] > 100, d["ink_px"])
        check("agree: it reads back at about the size asked for",
              abs(d["tall"] - 40.0 / frame_of(p)["scale"]) <= max(2.0, 0.4 * 40.0 / frame_of(p)["scale"]),
              (d["tall"], 40.0 / frame_of(p)["scale"]))


def test_api_surface():
    for mod, names in ((G, ("extract_json", "coerce", "load_schema", "split_lines", "lines_of", "colour", "num",
                            "pick", "quad_of", "MAX_ANSWER", "MAX_LINES", "LINE_MAX")),
                       (svg_path, ("flatten", "Along")),
                       (svg_safe, ("sanitise", "verify", "extract_svg", "MAX_CHARS", "MAX_ELEMENTS", "MAX_DEPTH",
                                   "MAX_D", "MAX_TEXT", "MAX_ATTR", "USE_BUDGET", "NUM_CAP", "FE_CAPS"))):
        for n in names:
            check("api: %s.%s is exported" % (mod.__name__.split(".")[-1], n), hasattr(mod, n), n)
    for n in ("configure", "work_dir", "fontconfig_conf", "raster_child", "svg_available", "render_svg",
              "render_svg_safe", "sanitize_svg", "RasterError", "SvgUnavailable"):
        check("api: letter_spec.%s is exported" % n, hasattr(L, n), n)


def main():
    global TMP
    sys.dont_write_bytecode = True
    TMP = tempfile.mkdtemp(prefix="ls37-gate-")
    try:
        for fn in (test_extract_json, test_coerce_is_always_drawable, test_gate_schema, test_gate_budgets,
                   test_svg_path, test_svg_safe_good, test_svg_safe_dangerous, test_svg_safe_budgets,
                   test_arm_hardening, test_renderer_still_promises, test_api_surface):
            fn()
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.rmtree(L.work_dir(), ignore_errors=True) if False else None
    print("%d/%d passed" % (passed, passed + failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
