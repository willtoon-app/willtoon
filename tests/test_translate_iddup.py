# SPDX-License-Identifier: AGPL-3.0-only
"""A repeated line id: detected, asked again once, repaired, and marked; and the foreign-script line check.

The cause: the reply is strict JSON with the right line COUNT, but two lines carry the same id — the model
split one piece's translation in two and gave the last piece none. `translate.collect` wrote `got[id]` line by line, so
the later line overwrote the earlier: the piece kept only its second half (silently, it passes checks.line_faults) and
the other piece got "" (the line retry refilled that one only). translate.id_faults names the faults, jobs._translate_page
asks once more and keeps the better try, translate.repair_ids puts the halves back on their piece.

Made-up text only; no model, no GPU. Usage: <python> tests/test_translate_iddup.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp import checks, langs, translate  # noqa: E402

check = Check()

# ---------------------------------------------------------------- the fixture: the first shape
# Piece 1 is split over two id-1 lines (the second line's "start" comes from the middle of piece 1); the short last piece
# gets no line at all. The count is right (4 lines for 4 pieces), so the count re-ask cannot see it.
UNITS = [
    {"id": 1, "src": "そんなの簡単だよ", "kind": "bubble"},
    {"id": 2, "src": "ほんと？", "kind": "bubble"},
    {"id": 3, "src": "うん", "kind": "bubble"},
    {"id": 4, "src": "じゃあ行こう", "kind": "bubble"},
]
SPLIT_REPLY = {"lines": [
    {"id": 1, "start": "そんなの", "text": "It's easy."},
    {"id": 2, "start": "ほんと", "text": "Really?"},
    {"id": 3, "start": "うん", "text": "Yeah."},
    {"id": 1, "start": "簡単だよ", "text": "Simple, I mean."},
], "names": []}
OPTS = {"src": "ja", "dst": "en"}

# ---------------------------------------------------------------- id_faults
rep, miss = translate.id_faults(SPLIT_REPLY, UNITS)
check(rep == [1] and miss == [4], f"a split piece: id 1 repeated, piece 4 missing (got {rep} / {miss})")
GOOD_REPLY = {"lines": [
    {"id": 1, "start": "そんなの", "text": "It's easy."},
    {"id": 2, "start": "ほんと", "text": "Really?"},
    {"id": 3, "start": "うん", "text": "Yeah."},
    {"id": 4, "start": "じゃあ", "text": "Then let's go."},
], "names": []}
check(translate.id_faults(GOOD_REPLY, UNITS) == ([], []), "a clean reply: no id fault")
check(translate.id_faults({"lines": []}, UNITS) == ([], [1, 2, 3, 4]), "an empty reply: every piece missing")
check(translate.id_faults({}, UNITS) == ([], [1, 2, 3, 4]), "no lines key: every piece missing, no crash")
check(translate.id_faults({"lines": [{"id": "x", "text": "?"}]}, UNITS) == ([], [1, 2, 3, 4]),
      "a garbled id is no line for a piece")
check(translate.id_faults(SPLIT_REPLY, []) == ([], []), "no pieces: no fault")
check(translate.id_faults(GOOD_REPLY, UNITS[:2]) == ([], []), "only the first pieces asked: their lines are all there")

# ---------------------------------------------------------------- repair_ids: the split piece is joined
d = json.loads(json.dumps(SPLIT_REPLY))
n = translate.repair_ids(d, UNITS, OPTS)
res = translate.collect(d, UNITS, OPTS)
check(n == 1 and d["_repaired"] == [1], "the split piece: one line repaired, marked")
check(res["units"]["1"]["tr"] == "It's easy. Simple, I mean.",
      f"the two halves are joined, earlier first (got {res['units']['1']['tr']!r})")
check(res["units"]["4"]["tr"] == "", "the piece with no line stays empty (the line retry refills it)")
check(res["units"]["2"]["tr"] == "Really?" and res["units"]["3"]["tr"] == "Yeah.", "the other lines are untouched")
check(n and "It's easy. Simple, I mean." == translate.collect(d, UNITS, OPTS)["units"]["1"]["tr"],
      "collect sees the repaired reply the same way twice (no double join)")

# a join with no space where the target writes none
d = json.loads(json.dumps(SPLIT_REPLY))
d["lines"][0]["text"], d["lines"][3]["text"] = "簡単だよ。", "本当に。"
translate.repair_ids(d, UNITS, dict(OPTS, dst="ja"))
check(translate.collect(d, UNITS, dict(OPTS, dst="ja"))["units"]["1"]["tr"] == "簡単だよ。本当に。",
      "a Japanese join takes no space between the halves")

# ---------------------------------------------------------------- repair_ids: the second line opens another piece
# (the other shape: the repeated line is a whole different piece, not the second half of the first)
OTHER_REPLY = {"lines": [
    {"id": 1, "start": "そんなの", "text": "It's easy."},
    {"id": 1, "start": "じゃあ行こう", "text": "Then let's go."},
    {"id": 2, "start": "ほんと", "text": "Really?"},
    {"id": 3, "start": "うん", "text": "Yeah."},
], "names": []}
check(translate.id_faults(OTHER_REPLY, UNITS) == ([1], [4]), "the other shape: id 1 repeated, piece 4 missing")
d = json.loads(json.dumps(OTHER_REPLY))
n = translate.repair_ids(d, UNITS, OPTS)
res = translate.collect(d, UNITS, OPTS)
check(n == 1 and res["units"]["4"]["tr"] == "Then let's go.",
      f"a line that opens another piece is given that piece (got {res['units']['4']['tr']!r})")
check(res["units"]["1"]["tr"] == "It's easy.", "the first line of the repeated id keeps its own text")

# ---------------------------------------------------------------- a clean reply is untouched, byte for byte
d = json.loads(json.dumps(GOOD_REPLY))
before = json.dumps(d, sort_keys=True, ensure_ascii=False)
check(translate.repair_ids(d, UNITS, OPTS) == 0 and "_repaired" not in d, "a clean reply: nothing repaired")
check(json.dumps(d, sort_keys=True, ensure_ascii=False) == before, "a clean reply: unchanged byte for byte")
r1 = translate.collect(json.loads(json.dumps(GOOD_REPLY)), UNITS, OPTS)
r2 = translate.collect(json.loads(json.dumps(GOOD_REPLY)), UNITS, OPTS)
check(r1 == r2 and r1["units"]["1"]["tr"] == "It's easy.", "a clean reply collects the same way with the repair in place")

# ---------------------------------------------------------------- the re-ask keeps the better try
# The same choice _translate_page makes: fewer id faults wins.
def better(first, second):
    a, b = translate.id_faults(first, UNITS), translate.id_faults(second, UNITS)
    return len(b[0]) + len(b[1]) < len(a[0]) + len(a[1])


check(better(SPLIT_REPLY, GOOD_REPLY) is True, "the re-ask: the clean try beats the split one")
check(better(GOOD_REPLY, SPLIT_REPLY) is False, "the re-ask: the split try does not replace the clean one")
check(better(SPLIT_REPLY, SPLIT_REPLY) is False, "the re-ask: a try no better than the first is let go")

# ---------------------------------------------------------------- the mark
# jobs._translate_page marks every repaired id; the mark is a known trans fault and reaches the lettered page's report.
check("joined" in __import__("transapp.jobs", fromlist=["x"]).TRANS_FAULTS,
      "the joined mark is one of the faults copied to the lettered page (TRANS_FAULTS)")

# ---------------------------------------------------------------- foreign_script: one clean line per language
CLEAN = {
    "ko": ("그럼 이제 갈까?", "それじゃあ行こうか"),
    "ja": ("じゃあ、行こうか", "그럼 이제 갈까?"),
    "en": ("Then let's go.", "それじゃあ行こうか"),
    "es": ("Entonces, ¿vamos?", "それじゃあ行こうか"),
    "pt": ("Então, vamos?", "それじゃあ行こうか"),
    "de": ("Dann lass uns gehen.", "それじゃあ行こうか"),
    "ru": ("Тогда пойдём.", "それじゃあ行こうか"),
    "zh-hans": ("那我们走吧。", "それじゃあ行こうか"),
    "zh-hant": ("那我們走吧。", "それじゃあ行こうか"),
    "fr": ("Alors, on y va ?", "それじゃあ行こうか"),
    "id": ("Kalau begitu, ayo pergi.", "それじゃあ行こうか"),
    "it": ("Allora, andiamo.", "それじゃあ行こうか"),
    "pl": ("To chodźmy.", "それじゃあ行こうか"),
    "uk": ("Тоді ходімо.", "それじゃあ行こうか"),
}
for lg, (line, src) in CLEAN.items():
    f = [x for x in checks.line_faults(src, line, "ja", lg) if x in ("foreign_script", "source_script")]
    check(not f, f"a clean {lg} line is not called foreign (faults {f})")
    check(checks.foreign_script(line, lg) == "", f"foreign_script: a clean {lg} line passes")

# the gap this check fills: a Cyrillic word inside a Korean / Japanese / Chinese line
check(checks.foreign_script("쾅 КРАК", "ko") == "cyrillic", "Cyrillic inside a Korean line: found")
check(checks.foreign_script("ドン КРАК", "ja") == "cyrillic", "Cyrillic inside a Japanese line: found")
check(checks.foreign_script("砰 КРАК", "zh-hans") == "cyrillic", "Cyrillic inside a Chinese line: found")
f = checks.line_faults("クン", "쾅 КРАК", "ja", "ko")
check("foreign_script" in f and "foreign_script" in checks.hard(f), "it is a hard fault (the line is asked again)")
# what must NOT fire
check(checks.foreign_script("Это ведь просто!", "ru") == "", "Cyrillic in a Russian line: allowed")
check(checks.foreign_script("Це ж просто!", "uk") == "", "Cyrillic in a Ukrainian line: allowed")
check(checks.foreign_script("CRASH", "ko") == "", "Latin in a Korean line: allowed (a sound effect, a name)")
check(checks.foreign_script("漢字", "ja") == "", "Han in a Japanese line: allowed (kanji)")
check(checks.foreign_script("漢字", "ko") == "", "Han in a Korean line: allowed (Hanja)")
check(checks.foreign_script("쾅", "ja") == "hangul", "Hangul in a Japanese line: found")
check(checks.foreign_script("ドン", "ko") == "kana", "kana in a Korean line: found")
check(checks.foreign_script("", "ko") == "", "an empty line: nothing")
# the Latin line that source_script already caught must not be named twice
f = checks.line_faults("クン", "CRASH КРАК", "ja", "en")
check("source_script" in f and "foreign_script" not in f, "a script the old check already names is not named twice")

check.done()
