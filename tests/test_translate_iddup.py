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
# ... the languages in Latin letters among each other: an everyday word that only another one writes
for line, lg, src, of, held, want, why in (
        ("Compra pan con nosotros. Et reviens vite !", "fr", "Compra pão conosco. E volta logo!", "pt", (), "latin", "a Spanish sentence in a French line"),
        ("¿Und qué horno usamos?", "es", "Welchen Ofen nehmen wir?", "de", (), "latin", "a word of the source's at the start of a Spanish line"),
        ("Il pane è pronto, aber è caldo.", "it", "Das Brot ist fertig, aber heiß.", "de", (), "latin", "... in the middle, printed in the piece"),
        ("Das Brot ist fertig, però es quema, muy schnell!", "de", "빵이 다 됐어!", "ko", (), "latin", "a Spanish word in a German line"),
        ("O pão está pronto e cheira mais forte.", "pt", "빵이 다 됐어!", "ko", (), "", "Portuguese words that Spanish and French write too"),
        ("El pan está listo. ¿Quién lo prueba?", "es", "빵이 다 됐어!", "ko", (), "", "... Spanish"),
        ("Hast du je so gutes Brot gegessen?", "de", "빵이 다 됐어!", "ko", (), "", "... German"),
        ("Już je kupiłem, ich chleb jest dobry.", "pl", "빵이 다 됐어!", "ko", (), "", "... Polish"),
        ("Dem rolls are hot, dem rolls are good!", "en", "빵이 다 됐어!", "ko", (), "", "... spoken English"),
        ("The bread has a certain je ne sais quoi.", "en", "빵이 다 됐어!", "ko", (), "", "... a borrowed phrase"),
        ("Le chat est perché sur le four.", "fr", "빵이 다 됐어!", "ko", (), "", "... French, as Italian"),
        ("Dietro il forno c'è un pero.", "it", "빵이 다 됐어!", "ko", (), "", "... Italian, as Spanish"),
        ("W piecu szaleje wir ognia.", "pl", "빵이 다 됐어!", "ko", (), "", "... Polish, as German"),
        ("Tu estás com fome?", "pt", "빵이 다 됐어!", "ko", (), "", "... Portuguese, as Spanish"),
        ("Ông già nướng bánh mệt cả não rồi.", "vi", "빵이 다 됐어!", "ko", (), "", "... Vietnamese, as Italian and Portuguese"),
        ("We baked at the Café Salz und Brot.", "en", "빵이 다 됐어!", "ko", (), "", "a word between two capitals: a name"),
        ("J'ai lu When Bread Was Warm.", "fr", "빵이 다 됐어!", "ko", (), "", "... a title"),
        ("Elle a crié « pero » et elle est partie.", "fr", "She yelled “pero” and left.", "en", (), "", "a word of a third language that the piece prints"),
        ("Le pain de Muy est bon, dit muy.", "fr", "빵이 다 됐어!", "ko", ("Muy",), "", "a name the project holds"),
        ("Écris à und@brot.example !", "fr", "빵이 다 됐어!", "ko", (), "", "an address"),
        ("Und?", "fr", "빵이 다 됐어!", "ko", (), "", "one word with a capital: a name for all we know"),
        ("Minha, where is the flour?", "en", "민하야, 밀가루 어디 있어?", "ko", (), "", "a Korean name that is a Portuguese word"),
        ("Minha amiga trouxe el pan.", "es", "Minha amiga trouxe o pão.", "pt", (), "latin", "... from Portuguese: the word itself"),
        ("Della baked the bread.", "en", "빵은 델라가 구웠어.", "ko", (), "", "... an English one, as Italian"),
        ("Ich liebe dich!", "en", "イッヒ・リーベ・ディッヒ！", "ja", (), "", "a phrase that the piece spells in katakana"),
        ("Ich liebe dich, sagt er, and the bread is hot.", "en", "パンが焼けた！", "ja", (), "latin", "... no such piece"),
        ("Delle im Blech, na toll.", "de", "빵이 다 됐어!", "ko", (), "", "... German, as Italian"),
        ("Na stole stoi pięć mich z ciastem.", "pl", "빵이 다 됐어!", "ko", (), "", "... Polish, as German")):
    check(checks.foreign_script(line, lg, src, of, held) == want, f"{lg}: {why} ({checks.foreign_script(line, lg, src, of, held)!r})")
check(checks.foreign_script("¿Und qué?", "es", "Und was?", "de", sfx=True) == "", "... not in a sound effect")
f = checks.line_faults("Compra pão conosco. E volta logo!", "Compra pan con nosotros. Et reviens vite !", "pt", "fr")
check("foreign_script" in checks.hard(f), f"a sentence of a third language is a hard fault ({f})")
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

# a script no target uses (Thai, Arabic, Greek ...), half-width katakana, and a Latin word in small letters in a Cyrillic line
FOREIGN = [("ja", "もう少しน้ำを飲もう", "thai"), ("ja", "雨だกね", "thai"), ("ko", "비가 مطر 와요", "arabic"), ("en", "Bring the νερό now.", "greek"),
           ("de", "Der גשם kommt.", "hebrew"), ("zh-hant", "快下बारिश了", "devanagari"), ("vi", "Trời ฝน rồi", "thai"),
           ("ko", "그래 ﾊｲ 좋아", "kana"), ("en", "Hey ㄟ!", "bopomofo"), ("ru", "Это parte дома.", "latin"), ("uk", "Бери umbrella й ходімо.", "latin"),
           ("en", "Take the (red)ノート.", "kana"), ("ru", "Открой pdf, please.", "latin")]
for lg, line, want in FOREIGN:
    got = checks.foreign_script(line, lg, "", "")
    check(got == want, f"foreign_script {lg}: {want} found ({got!r})")
    for s_lang, s in (("ja", "雨が降るね"), ("ko", "비가 오네요"), ("fr", "Il va pleuvoir.")):
        if s_lang != lg:
            f = checks.line_faults(s, line, s_lang, lg)
            check({"foreign_script", "source_script"} & set(checks.hard(f)), f"... a hard fault from {s_lang} into {lg} ({f})")
FINE = [("ja", "うわあ(´Д`)", "", ""), ("ko", "뭐야 (ﾟДﾟ)", "", ""), ("en", "Whatever ¯\\_(ツ)_/¯", "", ""),
        ("ja", "そうだね(´・ω・`)", "", ""), ("en", "Oh no ಠ_ಠ", "", ""), ("ja", "これはβ版だよ", "", ""), ("en", "Just 5 µm, the 1ª time, 3 ℓ.", "", ""),
        ("ja", "看板にน้ำとある", "น้ำって書いてある", "ko"), ("zh-hant", "他ㄅㄅ叫", "", ""), ("ja", "ラーメンー！ ﾊｲ", "", ""),
        ("ru", "Включи iPhone, WiFi и MP3.", "", ""), ("ru", "Это Ludwig van Beethoven!", "", ""), ("ru", "Пиши на post@example.com или example.com", "", ""),
        ("ru", "На двери написано «open».", "ドアにopenって書いてある", "ja"), ("uk", "Тоді ходімо, ok?", "", ""),
        ("en", "Yay! ヽ(´▽｀)ﾉ", "", ""), ("ko", "좋아 (ﾉ◕ヮ◕)ﾉ", "", ""), ("de", "Na und (´_ゝ`)", "", ""), ("en", "Hooray (^▽^)ノ", "", ""),
        ("ru", "Напиши мне на e-mail.", "", ""), ("uk", "Відкрий той pdf.", "", ""), ("ru", "Там есть wifi?", "", "")]
for lg, line, s, s_lang in FINE:
    got = checks.foreign_script(line, lg, s, s_lang)
    check(got == "", f"foreign_script {lg}: nothing in {line!r} ({got!r})")
    f = checks.line_faults(s or "...", line, s_lang or "fr", lg)
    check(not {"source_script", "foreign_script"} & set(f), f"... nor among its faults ({f})")
check(checks.foreign_script("Это gardeners!", "ru", "Look, the gardeners!", "en") == "latin", "a word an English piece prints, left as it is: found")
check(checks.foreign_script("Это lumora!", "ru", "Lumora!", "en", ("lumora",)) == "", "... a spelling the glossary holds: fine")
for a, b, line in (("桜", "Sakura (桜)", "Sakura (桜) is here."), ("ナナ", "Nana น", "Nana น is here.")):
    f = checks.line_faults(a + "が来た。", line, "ja", "en", glossary={a: b}, locked=(a,))
    check(not {"source_script", "foreign_script"} & set(f), f"a name spelled so by a person: fine ({f})")
check("source_script" in checks.line_faults("桜が来た。", "Sakura (桜) is here.", "ja", "en", glossary={"桜": "Sakura (桜)"}), "... the model's own spelling is no excuse")
check(checks.foreign_script("Дверь: bam bam", "ru", "쾅쾅", "ko", sfx=True) == "", "a sound in small Latin letters: fine")

check.done()
