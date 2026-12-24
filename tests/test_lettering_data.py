# SPDX-License-Identifier: AGPL-3.0-only
"""mcp/lettering.json: the lettering guidance the user's own AI agent reads (get_lettering_guide), made by
tools/lettering_data.py from the app's own tables and fonts. No models, no network.

Plain script: prints "n/n passed", exit 1 on failure. Usage: <python> tests/test_lettering_data.py

What is checked:
  - the file is what the script makes now (the measures of the computer's own fonts aside), and web/mcp holds the same
    bytes; `--check` says so too;
  - spec_fields: exactly the fields check_spec takes (+ case, plan), with its ranges, defaults and the faces;
  - faces / faces_hosted: letter_spec.face_table() and its bundled-fonts-only table, with an SVG letter size per script;
  - fonts: every font a target language offers and every font behind a face; its languages, `machine` = not bundled;
    the bundled fonts measured (a full letter's height ÷ font-size per script, mean widths per class) and the numbers
    match a fresh measure of the font file;
  - guide / svg.rules: name only tools that exist, say "project" (never "chapter"), and quote check_svg's limits.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from PIL import ImageFont  # noqa: E402

import lettering_data as LD  # noqa: E402
from transapp import langs, line_looks  # noqa: E402
from transapp.worker import fonts, letter_spec  # noqa: E402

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


PATH = os.path.join(ROOT, "mcp", "lettering.json")
WEB = os.path.join(ROOT, "web", "mcp", "lettering.json")
data = json.load(open(PATH, encoding="utf-8"))
fresh = LD.build()

# ---------------------------------------------------------------- the file is current
check(LD.comparable(data) == LD.comparable(fresh), "mcp/lettering.json is what tools/lettering_data.py makes now")
check(open(PATH, "rb").read() == open(WEB, "rb").read(), "web/mcp/lettering.json holds the same bytes (tools/sync_mcp.py)")
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "lettering_data.py"), "--check"], capture_output=True, text=True)
check(r.returncode == 0 and "current" in r.stdout, "lettering_data.py --check: current (%s)" % r.stdout.strip()[:80])
check(data["version"] == 1 and set(data) == {"about", "version", "guide", "spec_fields", "faces", "faces_hosted", "fonts", "svg"},
      "the file's fields: %s" % sorted(data))
changed = json.loads(json.dumps(data))
changed["spec_fields"]["fill"]["default"] = "#ffffff"
check(LD.comparable(changed) != LD.comparable(fresh), "a changed field is seen by the comparison")
m = next(k for k, e in data["fonts"].items() if e.get("machine"))
changed = json.loads(json.dumps(data))
changed["fonts"][m]["letter_per_size"] = {"latin": 0.1}
check(LD.comparable(changed) == LD.comparable(data), "a computer font's measures are left out of the comparison (%s)" % m)

# ---------------------------------------------------------------- spec_fields
sf = data["spec_fields"]
check(set(sf) == set(line_looks.SPEC_KEYS) | {"case", "plan"}, "spec_fields = check_spec's fields + case, plan: %s"
      % sorted(set(sf) ^ (set(line_looks.SPEC_KEYS) | {"case", "plan"})))
check(sf["letter_height_px"]["range"] == list(line_looks.HEIGHT) and sf["weight"]["range"] == list(line_looks.WEIGHT)
      and sf["tracking"]["range"] == list(line_looks.TRACKING) and sf["bend"]["range"] == list(line_looks.BEND)
      and sf["angle_deg"]["range"] == list(line_looks.ANGLE) and sf["lines"]["range"] == [1, line_looks.MAX_LINES]
      and sf["lines"]["max_chars"] == line_looks.LINE_MAX and sf["outline"]["range_width_px"] == [0, line_looks.OUTLINE_MAX],
      "spec_fields ranges = line_looks' limits")
check(sf["face"]["values"] == list(letter_spec.NAMES) and sf["writing"]["values"] == list(line_looks.WRITINGS)
      and sf["align"]["values"] == list(line_looks.ALIGNS), "faces, writings and aligns as check_spec takes them")
check(sf["lines"]["required"] is True and sf["letter_height_px"]["required"] is True and sf["center"]["required"] == "without quad"
      and not sf["face"].get("required"), "required: lines, letter_height_px; center without quad")
# the defaults are what check_spec fills in for a spec that leaves them out
spec, _cl = line_looks.check_spec({"lines": ["Hi"], "letter_height_px": 20, "center": [50, 50]}, 200, 200, "en", "Hi")
same = [k for k in ("face", "weight", "italic", "writing", "align", "angle_deg", "quad", "bend", "fill", "outline", "shadow", "tracking")
        if sf[k].get("default") != spec[k]]
check(not same, "every default is what check_spec fills in (differ: %s)" % same)
check(all(isinstance(e.get("means"), str) and e["means"] for e in sf.values()), "every field says what it means")
check(all("pixel" not in e["means"] or "page pixels" in e["means"] for e in sf.values())
      and not any("picture pixel" in e["means"] for e in sf.values()), "lengths are in page pixels")

# ---------------------------------------------------------------- faces
check([f["face"] for f in data["faces"]] == [r[0] for r in letter_spec.face_table()], "faces = face_table()")
check([f["face"] for f in data["faces_hosted"]] == [r[0] for r in letter_spec.face_table(shipped_only=True)],
      "faces_hosted = face_table(shipped_only=True): %s" % [f["face"] for f in data["faces_hosted"]])
row = letter_spec.face_table()[0]
f0 = data["faces"][0]
check([f0[c] for c in ("latin", "cyrillic", "ja", "ko", "zh_hans", "zh_hant")] == list(row[1:7]) and f0["for"] == row[-1],
      "a face's fonts per target family and what it is for")
check(all(set(f) == {"face", "for", "latin", "cyrillic", "ja", "ko", "zh_hans", "zh_hant", "svg_letter_per_size"} for f in data["faces"])
      and all("svg_letter_per_size" not in f for f in data["faces_hosted"]), "SVG letter sizes on the local faces only")
comic = next(f for f in data["faces"] if f["face"] == "comic")
check(set(comic["svg_letter_per_size"]) == {"latin", "cyrillic", "ko", "cjk"}, "comic: an SVG letter size for every script: %s"
      % comic["svg_letter_per_size"])
k = letter_spec.face_key("comic", letter_spec.PROBE["ko"])
check(comic["svg_letter_per_size"]["ko"] == data["fonts"][k]["letter_per_size"]["ko"], "comic's Hangul SVG size is %s's" % k)

# ---------------------------------------------------------------- fonts
F = data["fonts"]
want = set()
for t in langs.TARGETS.values():
    want |= set(t.fonts)
for r in letter_spec.FACES.values():
    want |= {x for x in r[:len(letter_spec.COLS)] if x}
check(want <= set(F), "every target's fonts and every face's fonts are listed (missing: %s)" % sorted(want - set(F)))
check(all(F[x]["langs"] == [c for c, t in langs.TARGETS.items() if x in t.fonts] for x in F),
      "each font's langs = the target languages that offer it")
check(all(bool(e.get("machine")) == (not fonts.shipped(x)) for x, e in F.items()), "machine = not in the app's fonts/ folder")
check(all(e["label"] == fonts.label(x) for x, e in F.items()), "labels from the font registry")
shipped = [x for x, e in F.items() if not e.get("machine")]
check(len(shipped) >= 10 and all("letter_per_size" in F[x] and "advance" in F[x] for x in shipped),
      "every bundled font is measured (%d)" % len(shipped))
MAIN = {"hangul": ("ko", "hangul"), "kana": ("cjk", "kana"), "han": ("cjk", "han"), "latin": ("latin", "latin_lower"),
        "cyrillic": ("cyrillic", "cyrillic_lower")}
bad = []
for x in shipped:
    for c in F[x]["langs"]:
        script, cls = MAIN[langs.TARGETS[c].script]
        n = F[x]["letter_per_size"].get(script)
        if not (n and 0.4 < n < 1.2) or not (0.1 < F[x]["advance"].get(cls, 0) < 1.3):
            bad.append((x, c))
check(not bad, "a bundled font has its language's letter size and widths, in a sane range (bad: %s)" % bad[:5])
# a fresh measure of one file, by hand: the capital H of the shipped comic face
fp = fonts._file("en_comic")
fnt = ImageFont.truetype(fp[0], 200, index=fp[1])
_l, t_, _r, b_ = fnt.getbbox("H")
check(abs((b_ - t_) / 200 - F["en_comic"]["letter_per_size"]["latin"]) < 0.01
      and abs(fnt.getlength("a") / 200 - F["en_comic"]["advance"]["latin_lower"]) < 0.25,
      "en_comic: H height ÷ size = %.3f (file %.3f)" % ((b_ - t_) / 200, F["en_comic"]["letter_per_size"]["latin"]))
fk = fonts._file("gothic_shipped")
fnt = ImageFont.truetype(fk[0], 200, index=fk[1])
_l, t_, _r, b_ = fnt.getbbox("국")
check(abs((b_ - t_) / 200 - F["gothic_shipped"]["letter_per_size"]["ko"]) < 0.01
      and abs(fnt.getlength("가") / 200 - F["gothic_shipped"]["advance"]["hangul"]) < 0.02,
      "gothic_shipped: 국 height ÷ size = %.3f" % ((b_ - t_) / 200))
check(all(set(e.get("advance", {})) <= set(LD.CLASSES) for e in F.values()), "only the classes letter_tools.mjs sorts characters into")
js = open(os.path.join(ROOT, "mcp", "letter_tools.mjs"), encoding="utf-8").read()
check(all('"%s"' % c in js for c in LD.CLASSES), "letter_tools.mjs charClass() knows every class of the data")

# ---------------------------------------------------------------- guide and svg rules
names = {t["name"] for t in json.load(open(os.path.join(ROOT, "mcp", "tools.json"), encoding="utf-8"))["tools"]}
# a tool-like word not after a dot (original.letter_px is a field)
cited = set(re.findall(r"(?<![.\w])(?:get|letter|hand|add|set|list|wait|correct)_[a-z_]+\b", data["guide"] + data["svg"]["rules"]))
check(cited and cited <= names, "the guide names only real tools: %s (unknown: %s)" % (sorted(cited), sorted(cited - names)))
blob = json.dumps(data, ensure_ascii=False).lower()
check("chapter" not in blob, "the file says project, never chapter")
for word in ("original.letter_px", "original.angle_deg", "original.fill", "balloon", "size_ratio", "on_ink", "on_letters",
             "clipped", "svg.available", '"lettering": "app"', "tracking", "quad"):
    check(word in data["guide"], "the guide speaks of %s" % word)
rules = data["svg"]["rules"]
check(("%d to %d px" % line_looks.SVG_SIDE) in rules and ("%d px²" % line_looks.SVG_AREA) in rules
      and ("%d KB" % (line_looks.SVG_BYTES // 1024)) in rules and all(n in rules for n in letter_spec.NAMES),
      "svg.rules quote check_svg's limits and the faces")
check(len(json.dumps(data, ensure_ascii=False).encode("utf-8")) < 64 * 1024, "the file stays small (< 64 KB)")

print()
for x in FAILS:
    print("  failed:", x)
print("%d/%d passed" % (passed, passed + failed))
sys.exit(1 if failed else 0)
