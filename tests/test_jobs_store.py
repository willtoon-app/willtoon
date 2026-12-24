# SPDX-License-Identifier: AGPL-3.0-only
"""store.py: ★ stars and their order, ✋ own order, settings.json merge and refusal of bad values, per user folder.
Throwaway data root; made-up ids only. Usage: <python> tests/test_jobs_store.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import config, langs, store  # noqa: E402

check = Check()
root = tmp_root("store_")
cfg = make_cfg(root, "http://127.0.0.1:9")
st = store.Store(cfg, "local")
check(st.dir == os.path.join(root, "data", "users", "local"), "files under <data>/users/local")
try:
    config.user_dir(cfg, "../x")
    check(False, "bad user id refused")
except ValueError:
    check(True, "bad user id refused")

# ---- ★
fav = st.favorites
check(fav.all() == {"projects": {}}, "no stars yet: {projects: {}}")
fav.set("A", True)
fav.set("B", True)
d = fav.set("C", True)
order = sorted(d["projects"], key=lambda k: -d["projects"][k])
check(order == ["C", "B", "A"], "newest star on top")
d = fav.reorder(["A", "C", "nope"])
order = sorted(d["projects"], key=lambda k: -d["projects"][k])
check(order == ["A", "C", "B"], "star order: given ids first, the rest after, unknown ignored")
d = fav.set("D", True)
check(max(d["projects"], key=lambda k: d["projects"][k]) == "D", "a star added later lands on top")
d = fav.set("C", False)
check("C" not in d["projects"], "unstar")
fav.drop("A")
check("A" not in fav.all()["projects"], "drop (deleted project)")
for bad in ("", "x" * 201):
    try:
        fav.set(bad, True)
        check(False, f"bad id {bad[:5]!r} refused")
    except ValueError:
        check(True, f"bad id {bad[:5]!r} refused")
with open(os.path.join(st.dir, "favorites.json")) as f:
    check(set(json.load(f)) == {"projects"}, "favorites.json = {projects: {...}} (the stored key; the routes' name is S1's)")

# ---- ✋
o = st.orders
check(o.all() == {"projects": []}, "no own order yet")
check(o.set(["b", "a", "b", " ", "c"]) == {"projects": ["b", "a", "c"]}, "own order: duplicates and blanks dropped")
check(o.all() == {"projects": ["b", "a", "c"]}, "own order kept")
for bad in ("a,b", ["x"] * 5001):
    try:
        o.set(bad)
        check(False, "own order: not a list / too long refused")
    except ValueError:
        check(True, "own order: not a list / too long refused")
try:
    store.check_kind("library")
    check(False, "kind other than projects refused")
except ValueError:
    check(True, "kind other than projects refused")
store.check_kind("projects")
store.check_kind(None)

# ---- settings
s = st.settings
g = s.get()
check(g["targets"]["ko"] == {"font": "round", "size": 1.0, "direction": "horizontal", "caps": False, "honorifics": "drop"},
      "defaults for ko from langs.py")
check(g["targets"]["en"]["size"] == langs.TARGETS["en"].size_factor and g["targets"]["en"]["caps"] is True
      and g["targets"]["ja"]["direction"] == "auto", "en size = size_factor, caps on; ja direction auto")
check(g["sources"]["ja"] == {"rtl": True, "ocr": ""} and g["form"] == {"src": "ja", "dst": "ko", "sfx": False, "picture": True,
                                                                       "skip_plain": False, "finder": True, "art_text": "all",
                                                                       "model": "", "who": "app"},
      "sources and form defaults")
# ---- the languages: a settings block for every one of the fifteen, as a target and as a source (each is read and written)
check(set(g["targets"]) == set(langs.LANGS) and len(g["targets"]) == 15
      and set(g["sources"]) == set(langs.SRC_LANGS) == set(langs.LANGS) and len(g["sources"]) == 15,
      f"settings for all fifteen targets and all fifteen sources ({sorted(g['targets'])} / {sorted(g['sources'])})")
for code in ("es", "pt", "de", "ru", "zh-hans", "zh-hant"):
    t = langs.TARGETS[code]
    check(g["targets"][code] == {"font": langs.default_font(code), "size": t.size_factor,
                                 "direction": "auto" if "auto" in t.directions else t.direction,
                                 "caps": t.caps, "honorifics": "drop"},
          f"{code}: defaults from its profile (font {langs.default_font(code)}, direction {g['targets'][code]['direction']}, "
          f"caps {g['targets'][code]['caps']})")
g2 = s.put({"targets": {"ru": {"font": "ru_shout", "size": 1.2, "caps": False},
                        "zh-hant": {"direction": "horizontal"}, "zh-hans": {"font": "zhs_gothic"}}})
check(g2["targets"]["ru"]["font"] == "ru_shout" and g2["targets"]["ru"]["size"] == 1.2 and g2["targets"]["ru"]["caps"] is False
      and g2["targets"]["zh-hant"]["direction"] == "horizontal" and g2["targets"]["zh-hans"]["font"] == "zhs_gothic",
      "a font, size, caps and direction for the new targets are kept")
g3 = s.put({"form": {"src": "en", "dst": "zh-hans", "model": ""}})
check(g3["form"]["src"] == "en" and g3["form"]["dst"] == "zh-hans", "a new target as the form's target, English as the source")
s.put({"form": {"src": "ja", "dst": "zh-hans"}})
g3 = s.put({"targets": {"es": {"font": "en_shout"}}, "form": {"src": "ja"}})
g = s.put({"targets": {"en": {"font": "en_sans", "size": 1.1}}, "form": {"dst": "en"}})
check(g["targets"]["en"]["font"] == "en_sans" and g["targets"]["en"]["size"] == 1.1 and g["targets"]["en"]["caps"] is True
      and g["form"]["dst"] == "en" and g["form"]["src"] == "ja", "partial PUT merges, the rest stays")
g = s.put({"targets": {"en": {"caps": False}}, "sources": {"ko": {"rtl": True, "ocr": "vlm"}}})
check(g["targets"]["en"]["font"] == "en_sans" and g["targets"]["en"]["caps"] is False and g["sources"]["ko"]["ocr"] == "vlm",
      "second PUT keeps the first")
with open(os.path.join(st.dir, "settings.json")) as f:
    saved = json.load(f)
check("ja" not in saved.get("targets", {}), "only changed values are saved (defaults stay in langs.py)")
bad = [({"targets": {"ko": {"font": "en_comic"}}}, "font of another language"),
       ({"targets": {"ko": {"direction": "vertical"}}}, "direction the target does not allow"),
       ({"targets": {"ja": {"size": 3}}}, "size out of range"),
       ({"targets": {"ja": {"size": True}}}, "size not a number"),
       ({"targets": {"en": {"honorifics": "maybe"}}}, "unknown honorifics"),
       ({"targets": {"zh-hans": {"honorifics": "keep"}}}, "honorifics on a target that has no such option"),
       ({"targets": {"es": {"font": "ja_sfx"}}}, "a Japanese font on a Spanish line"),
       ({"targets": {"zh-hant": {"font": "zhs_round"}}}, "a Simplified font on the Traditional target"),
       ({"sources": {"xx": {"rtl": False}}}, "an unknown language as a reading source"),
       ({"form": {"src": "xx"}}, "an unknown language as the form's source"),
       ({"targets": {"xx": {"font": "round"}}}, "unknown language"),
       ({"targets": {"ko": {"colour": "red"}}}, "unknown key"),
       ({"sources": {"ja": {"ocr": "paddle-ko"}}}, "OCR engine of another language"),
       ({"form": {"src": "ko", "dst": "ko"}}, "same source and target"),
       ({"form": {"picture": "yes"}}, "not a bool"),
       ({"theme": "dark"}, "unknown section"),
       ([1, 2], "not an object")]
before = s.get()
for body, what in bad:
    try:
        s.put(body)
        check(False, f"refused: {what}")
    except ValueError as e:
        check(True, f"refused: {what} ({str(e)[:60]})")
check(s.get() == before, "a refused PUT changes nothing")
with open(os.path.join(st.dir, "settings.json"), "w") as f:   # a value made invalid by a later langs.py
    json.dump({"targets": {"ko": {"font": "gone_font", "size": 1.2}}, "form": {"sfx": True}}, f)
g = s.get()
check(g["targets"]["ko"]["font"] == "round" and g["targets"]["ko"]["size"] == 1.2 and g["form"]["sfx"] is True,
      "stored bad value falls back to the default; the good ones stay")
st2 = store.Store(cfg, "other_user")
check(st2.settings.get()["targets"]["ko"]["size"] == 1.0 and st2.favorites.all() == {"projects": {}}, "users are separate")

check.done()
