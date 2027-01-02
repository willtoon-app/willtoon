# SPDX-License-Identifier: AGPL-3.0-only
"""checks.py piece checks: a sound effect kept while 🔊 is on (sfx_kept), the glossary sanity rule (glossary_faults),
own_letters. Made-up text only; no model.
Usage: <python> tests/test_checks.py"""
import os
import sys
import time as _time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp import checks  # noqa: E402

check = Check()
G = checks.glossary_faults

# ---- glossary: names and fixed terms pass
check(G("山田", "야마다", "ja") == [] and G("ジョン・スミス", "John Smith", "ja") == [] and G("東西大学病院", "도자이 대학 병원", "ja") == [],
      "ja names and terms in kanji / katakana pass")
check(G("김민수", "Kim Min-su", "ko") == [] and G("김 대리", "Mr. Kim", "ko") == [], "ko names pass ('.' of Mr. allowed)")
check(G("Dr. Smith", "スミス博士", "en") == [] and G("U.S. Air Force", "미 공군", "en") == [], "en names with dots pass")
# ---- what is no name
check("long" in G("それはぼくのせいではないのだと思う", "그건 내 탓이 아니라고 생각해", "ja"), "a sentence: too long")
check("sentence" in G("あっにげろ！", "앗, 도망쳐!", "ja") and "sentence" in G("山田", "Yamada, sir!", "ja"),
      "sentence punctuation in either spelling")
check("kana" in G("ねえまって", "네에맛테", "ja") and "kana" in G("あかいはな", "red flower", "ja") and "kana" in G("でー", "And...", "ja"),
      "ja all-hiragana: an interjection, a phrase with a particle, a filler")
check("long" in G("The day the whole city went dark", "도시가 어두워진 날", "en"), "en: more than 4 words")
check("long" in G("山田", "a very long explanation of who this person is and why", "ja"), "a translation over 40 characters")
check(G("", "x", "ja") == ["empty"] and G("山田", " ", "ja") == ["empty"], "an empty side")
# ---- against the pieces of the request
pieces = ["山田先生がきた", "ザザン", "ほら、ジョンだ"]
check(G("山田先生", "야마다 선생님", "ja", pieces) == [] and G("ジョン", "존", "ja", pieces) == [], "printed in a piece: kept")
check("not_printed" in G("田中", "다나카", "ja", pieces), "a name printed nowhere (a corrected OCR slip, made up) is not stored")
check("lone_sound" in G("ザザン", "철썩", "ja", pieces), "a whole piece in kana only (a sound effect found as a bubble)")
check(G("SMITH", "스미스", "en", ["MR. SMITH IS HERE"]) == [] and G("Smith", "스미스", "en", ["MR. SMITH IS HERE"]) == [],
      "en: compared without case")
check("common" in G("US", "미국", "en") and "common" in G("HIM", "彼", "en") and G("NATO", "나토", "en") == [],
      "en: an everyday word in capitals is no name (US = us)")
check("abbrev" in G("N.W.", "북서", "en") and "abbrev" in G("S.", "남", "en") and G("U.S. Navy", "미 해군", "en") == [],
      "a dotted one- or two-letter abbreviation is no fixed term")
check("numeral" in G("Henry Gale I", "ヘンリー・ゲール３世", "en") and "numeral" in G("Henry Gale II", "헨리 게일 3세", "en")
      and G("Henry Gale III", "ヘンリー・ゲール三世", "en") == [] and G("Henry Gale I", "ヘンリー・ゲール１世", "en") == []
      and G("Henry Gale", "ヘンリー・ゲール", "en") == [], "numeral: the number of a name must not change")
check("cut" in G("Rockwell", "ロックウェッ", "en") and G("Rockwell", "ロックウェル", "en") == [], "cut: a katakana name cut short")
check("half" in G("우리동네 소식지", "うちの町の 소식지", "ko") and "half" in G("Bob Miller", "ボブ・ミラly", "en")
      and G("NATO", "ＮＡＴＯ", "en") == [] and G("한강공원", "漢江公園", "ko") == [], "half: a translation half left in the source's script")
check("long" in G("The Red Tower Of Doom", "赤い塔", "en"), "en: four words or more is no name")
# the same name rules for the new target scripts: a name in the target's own letters, half of it the source's = "half"
check(G("田中", "Tanaka", "ja") == [] and G("田中", "Танака", "ja") == [] and G("田中", "田中 健太", "ja") == [],
      "a Japanese name in Latin letters or Cyrillic is a name (no half)")
check("half" in G("김민수", "Kim 민수", "ko") and "half" in G("Smith", "スミス Smith", "en"),
      "half: a name half left in the source's letters")
check(G("山田太郎", "山田太郎", "ja") == ["common"] or G("山田太郎", "山田太郎", "ja") == [],
      "a name that is only Han characters: no half fault")
check(checks.numbers("１万２,５００と3.5") == ["1", "2500", "3", "5", "12500"] and checks.new_numbers("in 19", "in 2019") == ["2019"]
      and checks.new_numbers("three", "3333") == [], "numbers / new_numbers")
check(checks.new_numbers("月給は２万５千円", "a salary of 25,000 yen") == [] and checks.new_numbers("１０万円の７割", "70% of 100,000 yen") == []
      and checks.new_numbers("IN 198O", "in 1980") == [] and checks.new_numbers("MAY 5TH, 1984", "1984년 5월 5일") == []
      and checks.new_numbers("6월 12일", "June 12, 2012") == ["2012"], "new_numbers: 万 / 千 / 割 values, an OCR O, months; a year added")

# ---- 📛 a name a person set (job.json names.set) holds its lines although the glossary rule would drop the entry
N = checks.name_faults
gl = {"さくら": "Sakura", "US": "America", "山田": "Yamada"}
check(N("さくらがきた", "She came", gl, "ja") == [] and N("さくらがきた", "She came", gl, "ja", locked={"さくら"}) == ["name:さくら"]
      and N("さくらがきた", "Sakura came", gl, "ja", locked={"さくら"}) == [],
      "name_faults(locked=): a hiragana-only name is checked when a person set it")
check(N("TELL US NOW", "Tell me", gl, "en") == [] and N("TELL US NOW", "Tell me", gl, "en", locked={"US"}) == ["name:US"]
      and N("RUSSIA", "Russia", gl, "en", locked={"US"}) == [], "locked: an everyday word a person set; still a whole word only")
check(N("山田だ", "It's him", gl, "ja", locked={"さくら"}) == ["name:山田"] and N("山田だ", "It's him", gl, "ja", locked=()) == ["name:山田"],
      "locked changes nothing for the entries that pass the rule")
lf = checks.line_faults("さくらがきた", "She came", "ja", "en", glossary=gl, locked={"さくら"})
check("name:さくら" in lf and "name:さくら" in checks.hard(lf)
      and not checks.hard(checks.line_faults("さくらがきた", "She came", "ja", "en", glossary=gl)),
      "line_faults(locked=) passes it on: the line is worth asking again")

# ---- speech found as a sound effect
S = checks.speech_like
check(S("빨리열어!", "ko") and S("거기서!", "ko") and S("살려줘?!", "ko") and not S("쾅쾅!", "ko") and not S("으아아!", "ko")
      and not S("푸하하하", "ko") and not S("띠링!", "ko"), "ko: a verb ending + !/? is speech; sounds and cries are not")
check(S("あけろ！", "ja") and S("たすけて！", "ja") and not S("ドンドン！", "ja") and not S("うわあ！", "ja") and not S("ガシャーン！", "ja"),
      "ja: hiragana speech ending in ろ / て … is speech; katakana sounds and cries are not")
check(S("PASS THE SALT!", "en") and S("HELP ME!", "en") and not S("BANG BANG!", "en") and not S("CLICK CLACK!", "en")
      and not S("KA-BOOM!", "en"), "en: two different words with an everyday word among them")
check(checks.speech_kept({"kind": "sfx", "src": "빨리열어!"}, {"keep": True}, {"sfx": False, "src": "ko"})
      and not checks.speech_kept({"kind": "sfx", "src": "쾅!"}, {"keep": True}, {"sfx": False, "src": "ko"})
      and not checks.speech_kept({"kind": "sfx", "src": "빨리열어!"}, {"keep": False}, {"sfx": False, "src": "ko"}),
      "speech_kept: speech left in the source language as a sound effect")

# ---- sound effect kept while 🔊 is on
on, off = {"sfx": True, "dst": "ko"}, {"sfx": False, "dst": "ko"}
sfx = {"kind": "sfx", "src": "ガタン"}
check(checks.sfx_kept(sfx, {"keep": True, "tr": "덜컹"}, on) and checks.sfx_kept(sfx, {"keep": True, "tr": ""}, on),
      "flag: an sfx with lettering kept while sfx is on")
check(not checks.sfx_kept(sfx, {"keep": True}, off) and not checks.sfx_kept(sfx, {"keep": False, "tr": "덜컹"}, on)
      and not checks.sfx_kept({"kind": "text", "src": "ほら"}, {"keep": True}, on)
      and not checks.sfx_kept({"kind": "sfx", "src": "ic"}, {"keep": True}, on),
      "no flag: sfx off, lettered sfx, a text piece, stray letters")
check(checks.own_letters("덜컹 ガタン", "ko") == 2 and checks.own_letters("THUD", "en") == 4 and checks.own_letters("THUD", "ja") == 0,
      "own_letters per language")

# ---- a short reading inside a big box: held only at the start / end of the big reading, as its box lies
SPLITS = (("IF YOU WANT IT THAT BADLY THEN TAKE", "IT"), ("Please tell me you brought the map with", "you."),
          ("지금 당장 여기서 나가지 않으면 큰일", "나"))   # three dropped splits: the word also stands in line 1
for l1, l2 in SPLITS:
    check(not checks.holds_text(l1, l2, "end"), f"holds_text: the big box read line 1 only, the short last line {l2!r} is kept")
    check(checks.holds_text(l1 + " " + l2, l2, "end"), f"holds_text: the big box read both lines, the short last line {l2!r} is held")
    check(checks.holds_text(l1, l2), f"holds_text without a place: as before, anywhere ({l2!r})")
check(checks.holds_text("IT IS LATE, LET'S GO HOME", "IT", "start") and not checks.holds_text("NOT NOW, IT IS LATE", "IT", "start"),
      "holds_text: a short first line is held only at the start of the big reading")
long = "".join(chr(0xac00 + i * 7 % 900) for i in range(20000))
t0 = _time.perf_counter()
check(checks.holds_text(long, long[5000:15000]) and not checks.holds_text(long, long[5000:15000] + "가") and not checks.holds_text(long[:300], long[:500] + "가")
      and checks.holds_text(long[:480] + "가", long[:480] + "나") and _time.perf_counter() - t0 < 5, "holds_text: a reading of 20,000 letters is only looked for as it stands")
check(checks.holds_text("WHERE DID THE KITTEN GO", "DID THE", "end") and checks.holds_text("WHERE DID THE", "D1D THE", "end"),
      "holds_text: a reading of HELD_LEAST letters and more is compared as before, the place does not matter")
check(checks.held_where([10, 70, 90, 100], [0, 0, 100, 100]) == "end" and checks.held_where([10, 0, 90, 30], [0, 0, 100, 100]) == "start"
      and checks.held_where([10, 35, 90, 65], [0, 0, 100, 100]) is None,
      "held_where, horizontal lines: the lower part = end, the upper part = start, a middle line = no place")
check(checks.held_where([0, 0, 30, 300], [0, 0, 100, 300], True) == "end" and checks.held_where([70, 0, 100, 300], [0, 0, 100, 300], True) == "start"
      and checks.held_where([35, 0, 65, 300], [0, 0, 100, 300], True) is None,
      "held_where, vertical right-to-left columns: the left part = end, the right part = start")
check(checks.held_where(None, [0, 0, 100, 100]) is None and checks.held_where([0, 0, 10, 10], [0, 0, 100, 0]) is None
      and checks.held_where([0, 0, 10, 10], None) is None, "held_where without two boxes (or a flat big box): no place")
# ---- the new scripts: counts, own_letters through the profile, the Chinese pair table
C = checks.counts
check(C("Привет!") == {"hangul": 0, "kana": 0, "han": 0, "latin": 0, "cyrillic": 6, "digit": 0},
      f"Cyrillic letters counted ({C('Привет!')})")
check(C("¿Qué tal? Mañana")["latin"] == 12 and C("¿Qué tal? Mañana")["cyrillic"] == 0, "Spanish letters are Latin letters")
check(C("我餓了。")["han"] == 3 and C("我餓了。")["latin"] == 0, "Chinese characters are Han")
check(checks.own_count(C("Привет"), "cyrillic") == 6 and checks.own_count(C("我饿了"), "han") == 3
      and checks.own_count(C("Ich habe Hunger"), "latin") == 13, "own_count per script")
check(checks.own_letters("Привет", "ru") == 6 and checks.own_letters("我饿了", "zh-hans") == 3
      and checks.own_letters("¡Hola!", "es") == 4, "own_letters for the new targets")
check(checks.script_mix("我饿了", "zh-hans") == "" and checks.script_mix("我餓了", "zh-hans") == "餓"
      and checks.script_mix("我餓了", "zh-hant") == "" and checks.script_mix("我饿了", "zh-hant") == "饿"
      and checks.script_mix("我饿了", "ru") == "", "script_mix: the other script's forms only, both directions")
check(checks.echo("x", "The road is long and you are late", "en", "es") == "source_lang"
      and checks.echo("x", "El camino es largo", "en", "es") == "" and checks.echo("x", "Hola", "en", "es") == "",
      "echo(): a line of the source language, never a short one")
check(checks.echo("x", "The road is long and you are late", "ja", "es") == "" and checks.echo("x", "El rio es largo", "es", "es") == "",
      "echo(): only for an English source into a Latin-script target")
# ---- N1: an everyday word is no suffix of address. The newer targets need a hyphen AND a capitalised name before it, so
#      a word after a space never counts; English keeps the base's own rule
F = checks.line_faults
for t, lang in (("Я пойду с ним.", "ru"), ("За ним!", "ru"), ("Пошли к ним.", "ru"), ("Она сама это сделала.", "ru"),
                ("¡Feliz San Valentín!", "es"), ("Vamos a San Juan.", "es")):
    got = F("", t, "ja", lang)
    check(got == [], f"N1 {lang}: an everyday word / place is no honorific ({t!r} -> {got})")
for t, lang in (("Кэнта-кун, подожди", "ru"), ("Минсу-сси, подожди", "ru"), ("José-kun!", "es"), ("Kenta-san", "de")):
    check("honorific" in F("", t, "ja", lang), f"N1 {lang}: a name with a real suffix is flagged ({t!r})")
check("honorific" not in F("", "Kenta san dijo", "ja", "es") and "honorific" not in F("", "Kenta san", "ja", "ru"),
      "N1: a space before san is no suffix outside English")
check("honorific" in F("", "Kenta san", "ja", "en") and "honorific" in F("", "Kenta-san", "ja", "en")
      and not F("", "San Francisco", "ja", "en"), "en: the base's own rule, unchanged (space or hyphen, no place)")
# ---- N1b: -сси is Korean 씨 in Cyrillic (polish drops it, so the check must see it)
check("honorific" in F("", "Минсу-сси, подожди", "ja", "ru"), "N1b: -сси is an honorific too")
check(F("", "Она сама это сделала.", "ja", "ru", honorifics="keep") == [], "N1: a keep project has no honorific fault")

# ---- checks.shift_faults: a line that holds a neighbour's translation (a model that split one numbered piece hands
# every later piece the next line; the count is unchanged, so nothing else notices)
S = checks.shift_faults
# the shape of a shifted page (made-up lines, invented for this test): piece 1 is a name and a message read as one piece,
# piece 2 a clock, and from piece 2 on every line is the next piece's
shifted = [("하늘 하늘 내일 보자", "小雨："), ("오후 2:15", "小雨明天見"),
           ("여보세요? 거기 누구세요", "下午 2:15"), ("3일 동안 연락이 없었어", "請問是誰？現在幾點"),
           ("새우튀김", "三天都沒有消息"), ("그래", "是啊")]
_got = S(shifted)
# piece 2's digits (2:15) are printed by piece 3's line, so piece 2 is caught; piece 4's 3 is written 三天 (a word) in the
# line that took it, so the rule rightly declines it — the narrowness it needs
check(_got == [1], f"a page where each line holds its neighbour's: the piece whose digits a neighbour prints is flagged ({_got})")
# the numbers stay with their own pieces: no fault
check(S([("오후 2:15", "下午 2:15"), ("3일", "3 天"), ("5시", "5 點")]) == [],
      "a right page is not flagged (each line prints its own number)")
# narrow on purpose: a number written as a word, or a clock's leading zero, is no fault
check(S([("일곱 시", "七點"), ("seven", "七")]) == [], "a number written as a word is not a fault (일곱, seven)")
check(S([("07:05", "上午 7:05")]) == [], "a leading zero is no fault (07:05)")
check(S([("오후 2:15", "下午兩點一刻")]) == [],
      "a lone timestamp is no fault: the neighbour rule needs a line that prints its digits")
check(S([]) == [] and S([("abc", "abc")]) == [], "an empty page / a line with no numbers is not flagged")
check(S([("1월 2일", "1月2日"), ("3시", "3點")]) == [], "a page whose digits all stay put is not flagged")
# a page whose model numbered its own lines in order is no shift: every piece prints digits of its own
check(S([("テスト1テスト2", "say 1"), ("テスト3", "say 2"), ("テスト4", "say 3")]) == [],
      "a page whose lines count 1, 2, 3 is not a shift (each neighbour prints digits itself)")

# ---- a clock whose own line prints no digits is a fault of the page, and the neighbour comparison takes a thousands
# separator and the other half of the day — made-up lines
C = checks.clock_faults
check(C([("오후 2:15", "下午兩點一刻")], "ko") == [0], "a clock whose line prints no digit is flagged")
check(C([("오후 2:15", "下午 2:15")], "ko") == [], "a clock whose line keeps its digits is not")
check(C([("오후 9:15", "21:15")], "ko") == [], "an afternoon clock printed as hour + 12 keeps its digits (21:15)")
check(C([("아홉 시 십오 분", "九點十五分")], "ko") == [], "a source that writes the time as words is no clock")
check(C([("2026-11-29", "2026 年")], "en") == [], "a date is no clock")
check(C([("2.15 pm", "下午 2:15")], "en") == [] and C([("2.15 pm", "兩點一刻")], "en") == [0],
      "a full stop clock with pm reads the same way")
# thousands separators are the same number whichever side writes one. With a neighbour that would print them if they were
# read as a lost number, the rule must still see them as printed.
check(S([("1,000원", "1000 元"), ("오후 2:15", "下午 2:15")]) == [],
      "1,000 is the same number as 1000 (the neighbour is no evidence)")
check(S([("1.000원", "1000 元"), ("오후 2:15", "下午 2:15")]) == [], "…and 1.000")
check(S([("1 000원", "1000 元"), ("오후 2:15", "下午 2:15")]) == [], "…and 1 000")
# the case normalisation is for: the source writes 1,000 and the line writes 1.000 (two ways of the same number, with no
# clock to borrow digits from)
check(S([("1,000원", "1.000 元")]) == [] and S([("1,000원", "1.000 元"), ("고마워", "謝謝")]) == [],
      "1,000 in the source and 1.000 in the line are the same number (no fault, no neighbour)")
# a line's numbers are compared one by one, never by joining them: "3" and "14" are not the number 314
check(S([("314원", "小雨"), ("고마워", "3 14 元")]) == [],
      "3 and 14 on one line do not print 314, so there is no neighbour printing it (no shift is claimed)")
check(S([("45,000원", "４万５０００")]) == [], "a written-out number counts as its digits (45,000 in ４万５０００)")
# …and a real shift of a thousands number is still caught when the neighbour prints it in its own form
check(S([("1.000원", "小雨："), ("고마워", "1000 元")]) == [0],
      "a thousands number moved to the neighbour's line is still a shift, in either separator")
# an afternoon clock may be printed on the 24-hour clock
check(S([("오후 9:15", "21:15")]) == [], "an afternoon clock as 21:15 is not a shift")
check(S([("21:15", "오후 9:15")]) == [], "…and the other way round")
# …while a real shift still shows: a different hour is not the same number
check(S([("오후 9:15", "22:15")]) == [], "another hour alone is not a shift: no neighbour prints it")

# ---- clock forms: an AM / PM word glued to the digits is a clock; a full stop counts only beside such a word
for _t, _l in (("午後4:30", "ja"), ("오후9:15", "ko"), ("4:30pm", "en"), ("4:30 pm", "en"), ("9:15 p. m.", "en")):
    check(checks.clock_text(_t, _l) is not None, f"a glued or spaced clock reads as a clock ({_t})")
for _t, _l in (("12.25", "en"), ("3.14", "en"), ("9.99", "en"), ("4.30", "en"), ("2026-11-29", "en"), ("7", "en")):
    check(checks.clock_text(_t, _l) is None, f"a number, a date or a price with a full stop is no clock ({_t})")
check(checks.clock_text("12.25pm", "en") is not None, "a full stop with an AM / PM word is a clock (12.25pm)")
# a glued form is a fault when its digits are lost, and no fault when they stay
check(checks.clock_faults([("오후9:15", "晚上九點一刻")], "ko") == [0], "a glued clock whose digits are lost is flagged")
check(checks.clock_faults([("오후9:15", "21:15")], "ko") == [], "a glued clock whose digits stay is not")
# ---- a written-out number with a unit is one number: 3만 is 30000, not 3 and 30000
check(S([("3만원", "小雨"), ("고마워", "30,000 元")]) == [0],
      "3만 is printed by 30,000 (one number, not its parts)")
check(S([("3만원", "3만 元")]) == [], "3만 is printed by 3만")
check(S([("30,000원", "小雨"), ("고마워", "3만 元")]) == [0], "30,000 is printed by 3만")
# ---- a clock's other form of the day comes from the piece whose number is looked for, not from the neighbour's own clock
check(S([("오후 9:15", "21:15")]) == [], "an afternoon clock as 21:15 is the same time")
check(S([("314원", "7:15"), ("7:15", "314 元")]) == [],
      "a neighbour that is itself a clock does not lend its half of the day to another piece's number")

# ---- a numbered label before a digit-led line is still a label, and a clock is not one (made-up lines)
_LABELS = ["2. 7:15 AM", "4. 3 days later", "3) 10 minutes later", "1: 30,000 won", "id 2: 21:15", "2. 3 Tage später",
           "1. Hello", "2) yes", "10: the end", "id 4: okay", "3] fine", "1.Hello"]
_NOT_LABELS = ["7:15 AM", "21:15 Uhr", "9:15 p. m.", "4.30pm", "07:05", "1.000 Won", "3.5 km"]
_bad = [t for t in _LABELS if "label" not in checks.line_faults("x", t, "ko", "de")]
check(not _bad, f"a numbered label is caught even when a digit follows ({_bad})")
_bad = [t for t in _NOT_LABELS if "label" in checks.line_faults("x", t, "ko", "de")]
check(not _bad, f"a clock or a decimal number is no label ({_bad})")
check(all("label" in checks.line_faults("x", t, "ko", "de") for t in ("1.Hello", "2) yes", "3] fine")),
      "a label mark with a word glued to it is caught (1.Hello, 2) yes, 3] fine)")

# ---- a bare 24-hour source: its hour is the afternoon's, so a line may write 9:15 PM for 21:15
check(S([("21:15", "小雨"), ("고마워", "9:15 PM")]) == [0],
      "a bare 21:15 moved onto a neighbour writing 9:15 PM is caught")
check(S([("오후 9:15", "小雨"), ("고마워", "9:15 PM")]) == [0],
      "…and so is a named afternoon clock moved onto 9:15 PM")
check(S([("09:15", "小雨"), ("고마워", "9:15")]) == [], "a bare 09:15 is the same time either way (no fault)")
check(S([("21:15", "21:15")]) == [] and S([("오후 9:15", "21:15")]) == [],
      "a bare or named afternoon clock printed as itself is no fault")
check(S([("21:15", "小雨"), ("고마워", "11:15 PM")]) == [],
      "a different hour is no shift: no neighbour prints 21:15")

# ---------------------------------------------------------------- the six new sources: their own lines
# The script checks ask the TARGET's profile, so every new source works into every target; these pin the source side too.
F = checks.line_faults
# a source line of each new language into a Latin target is clean, and one that came back half-translated is caught
# (the source line, its English, its Japanese, and its Spanish / Portuguese translation — made up, one road on each)
CLEAN = [("es", "El camino es largo y tú llegas tarde", "The road is long and you are late",
          "道は長い、お前は遅い。", "O caminho é longo e você está atrasado"),
         ("pt", "O caminho é longo e você está atrasado", "The road is long and you are late",
          "道は長い、お前は遅い。", "El camino es largo y tú llegas tarde"),
         ("de", "Der Weg ist weit und du bist spät", "The road is long and you are late",
          "道は長い、お前は遅い。", "El camino es largo y tú llegas tarde"),
         ("ru", "Дорога длинная, а ты опоздал", "The road is long and you are late",
          "道は長い、お前は遅い。", "El camino es largo y tú llegas tarde"),
         ("zh-hans", "路很远，你来晚了。", "The road is long and you are late",
          "道は長い、お前は遅い。", "El camino es largo y tú llegas tarde"),
         ("zh-hant", "路很遠，你來晚了。", "The road is long and you are late",
          "道は長い、お前は遅い。", "El camino es largo y tú llegas tarde")]
for src, a, b, ja, lat in CLEAN:
    check(F(a, b, src, "en") == [], f"{src}->en: an honest line is clean ({F(a, b, src, 'en')})")
    check(F(a, ja, src, "ja") == [], f"{src}->ja: an honest line is clean ({F(a, ja, src, 'ja')})")
    other = "pt" if src == "es" else "es"
    check(F(a, lat, src, other) == [], f"{src}->{other}: an honest line is clean ({F(a, lat, src, other)})")
# a Spanish / Portuguese / German / Russian / Chinese line left as it was is caught entering any of the others
for src, a, _b, _ja, _lat in CLEAN:
    for dst in ("en", "ja", "ko", "es", "pt", "de", "ru", "zh-hans", "zh-hant"):
        if dst == src:
            continue
        f = F(a, a, src, dst)
        check("echo" in f or "source_script" in f or "no_target_script" in f,
              f"{src}->{dst}: the source's own line coming back is caught ({f})")
# source_script: a line of another script left inside the line
check("source_script" in F("El camino es largo", "El camino です", "es", "de"), "es: kana left in a Spanish line")
check("source_script" in F("Дорога длинная", "Дорога длинная", "ru", "de"),
      "ru: Cyrillic left in a German line")
check("source_script" not in F("路很远", "The road is long", "zh-hans", "en"), "zh-hans -> en: no false source_script")
# a Spanish line into Portuguese: the close pair, caught by its own words and not by the other's
check("source_lang" in F("El camino es largo y tú llegas tarde", "El camino es muy largo", "es", "pt"),
      "es->pt: a Spanish line kept is caught by its own words (muy, está)")
check("source_lang" not in F("El camino es largo y tú llegas tarde", "O caminho é longo e você está atrasado", "es", "pt"),
      "es->pt: an honest Portuguese line is not flagged")
check("source_lang" in F("O caminho é longo e você está atrasado", "Não sei onde está o menino", "pt", "es"),
      "pt->es: a Portuguese line kept is caught (não, onde)")
check(F("O caminho é longo e você está atrasado", "No sé dónde está el niño", "pt", "es") == [],
      "pt->es: an honest Spanish line of the same scene is not flagged")
# no new source is judged by another one's markers
check(F("El camino es largo", "Der Weg ist weit", "es", "de") == [], "es->de: honest German, no Spanish markers left")
check(F("Der Weg ist weit", "El camino es largo", "de", "es") == [], "de->es: honest Spanish")
# a Cyrillic source counts its own letters (the Latin look-alikes do not count for it)
check(checks.own_letters("Дорога", "ru") == 6 and checks.own_letters("Dоrоga", "ru") == 2,
      "ru: own letters are the Cyrillic ones only, a Latin look-alike is not counted")
check(checks.junk_source("Да", "ru") is False and checks.junk_source("El", "es") is False
      and checks.junk_source("ic", "en") is True and checks.junk_source("M", "de") is True,
      "junk readings ask the source: a real short word of Spanish / Russian is lettering, a speck is not")

# ---------------------------------------------------------------- the rework's cases (review of part 1)
F = checks.line_faults
# Simplified <-> Traditional is a script change, not a rewording: an honest line is not a hard echo
for a, b, s, d in (("你好！", "你好！", "zh-hans", "zh-hant"), ("大家好，走吧！", "大家好，走吧！", "zh-hans", "zh-hant"),
                   ("我不知道。", "我不知道。", "zh-hant", "zh-hans")):
    check(F(a, b, s, d) == [], f"{s}->{d} an honest, unchanged line is clean ({F(a, b, s, d)})")
# ... but a line still in the source's characters is the source coming back
for a, b, s, d in (("我们明天再来吧", "我们明天再来吧", "zh-hans", "zh-hant"), ("我們走吧", "我們走吧", "zh-hant", "zh-hans")):
    check("echo" in F(a, b, s, d), f"{s}->{d} a line left in the source's characters is echo ({F(a, b, s, d)})")
# zh -> ja: a kanji-only line that is the same in Japanese is often right
for a in ("李明！", "出口", "注意！", "東京大學"):
    check(F(a, a, "zh-hant", "ja") == [] and F(a, a, "zh-hans", "ja") == [],
          f"zh->ja: {a} may stay as it is ({F(a, a, 'zh-hant', 'ja')})")
for a in ("你們走吧", "這是什麼"):
    check("echo" in F(a, a, "zh-hant", "ja"), f"zh->ja: {a} holds a Chinese-only function character, echo")
# a one-word balloon holding a real short word is lettering, not junk
for t, s in (("¡Sí!", "es"), ("¿Tú?", "es"), ("Eu?", "pt"), ("Ja!", "de"), ("Du?", "de"), ("Wo?", "de"), ("Já!", "pt")):
    check(checks.junk_source(t, s) is False, f"junk ({s}): {t!r} is a whole short word")
check(checks.junk_source("ic", "es") and checks.junk_source("M", "de"), "junk: a speck is still no lettering in a new source")
# pt / es: the words the two languages share must not flag an honest line
for src, s, d, t in (("Ele me dá dois.", "pt", "es", "Me da dos."), ("Você me dá dois beijos?", "pt", "es", "¿Me das dos besos?"),
                     ("Dá para os dois.", "pt", "es", "Da para los dos."), ("Ela tem dois filhos.", "pt", "es", "Ella tiene dos hijos.")):
    check(F(src, t, s, d) == [], f"{s}->{d}: an honest line is clean ({t!r}: {F(src, t, s, d)})")
for t in ("¿Você não vai com nosotros?", "Yo estou muito cansado hoy", "O caminho es muy largo"):
    check("source_lang" in F("x", t, "pt", "es"), f"pt->es: a half-copied line is caught ({t!r})")
# a lower-case el / del is still a Spanish function word and still counts
check("source_lang" in F("x", "el camino es muy largo", "es", "pt"), "es->pt: a lower-case el still counts")
# the measurement: 30 made-up honest lines each way are clean
HONEST_ES2PT = ("El camino es largo y tú llegas tarde.|O caminho é longo e você está atrasado.", "No sé dónde está el niño.|Não sei onde está o menino.",
                "La casa de mi madre es pequeña.|A casa da minha mãe é pequena.", "Tengo doce monedas de plata.|Tenho doze moedas de prata.",
                "¿Vienes conmigo esta noche?|Você vem comigo esta noite?", "Mañana salimos antes del amanecer.|Amanhã saímos antes do amanhecer.",
                "El perro ladró toda la noche.|O cachorro latiu a noite toda.", "Quiero ver el mar otra vez.|Quero ver o mar outra vez.",
                "Ella dijo que volvería pronto.|Ela disse que voltaria logo.", "Hay malas noticias para todos.|Há más notícias para todos.",
                "Mi hermano trabaja en la ciudad.|Meu irmão trabalha na cidade.", "Este pan está muy duro.|Este pão está muito duro.",
                "Los niños juegan en la calle.|As crianças brincam na rua.", "Necesito un poco de agua.|Preciso de um pouco de água.",
                "¿Dónde compraste ese sombrero?|Onde você comprou esse chapéu?", "La puerta estaba abierta.|A porta estava aberta.",
                "Nunca había visto tanta nieve.|Nunca tinha visto tanta neve.", "Él corre más rápido que yo.|Ele corre mais rápido que eu.",
                "Tres años después volvimos.|Três anos depois voltamos.", "El tren sale a las ocho.|O trem sai às oito.",
                "No tengo tiempo para esto.|Não tenho tempo para isso.", "Ella cocina mejor que su madre.|Ela cozinha melhor que a mãe dela.",
                "El médico llegó demasiado tarde.|O médico chegou tarde demais.", "¿Quién dejó esta carta aquí?|Quem deixou esta carta aqui?",
                "Los dos hermanos se parecen.|Os dois irmãos se parecem.", "Dame la mano, por favor.|Me dê a mão, por favor.",
                "Aquella casa tiene un jardín.|Aquela casa tem um jardim.", "El sol se puso muy pronto.|O sol se pôs muito cedo.",
                "No me gusta esperar solo.|Não gosto de esperar sozinho.", "Todo el pueblo lo sabía.|A cidade toda sabia disso.",
                "Su voz sonaba cansada.|A voz dela soava cansada.", "El río baja muy crecido.|O rio desce muito cheio.",
                "Vamos a la playa mañana.|Vamos à praia amanhã.", "Ese hombre no es mi padre.|Aquele homem não é meu pai.",
                "Comimos juntos en el jardín.|Comemos juntos no jardim.", "La carta llegó sin remitente.|A carta chegou sem remetente.")
pairs = [x.split("|") for x in HONEST_ES2PT]
bad_es_pt = [b for _a, b in pairs if "source_lang" in F("x", b, "es", "pt") or "echo" in F("x", b, "es", "pt")]
bad_pt_es = [a for a, _b in pairs if "source_lang" in F("x", a, "pt", "es")]
check(not bad_es_pt and not bad_pt_es,
      f"es <-> pt: the {len(pairs)} honest lines are clean each way (flagged {bad_es_pt + bad_pt_es})")
# no word may stand in both lists: a word both languages write flags an honest line of the other one, and the marker has no
# way out (the reread at 0.6 seldom clears a whole line)
check(not (set(checks._OWN["es"]) & set(checks._OWN["pt"])),
      f"es <-> pt: no word is in both lists ({sorted(set(checks._OWN['es']) & set(checks._OWN['pt']))})")
# the 11 pairs of the shared-word check: each in both directions, none flagged
SHARED_PAIRS = [("As más notícias chegaram.", "Han llegado las malas noticias."),
                ("Volto para o meu país hoje.", "Vuelvo a mi país hoy."),
                ("Cortei o cabelo.", "Me corté el pelo."), ("Tenho o cabelo comprido.", "Tengo el pelo largo."),
                ("O menino se comporta bem.", "El niño se porta bien."), ("É o país mais bonito.", "Es el país más bonito."),
                ("Volto ao meu país hoje.", "Vuelvo a mi país hoy."), ("Ele me dá dois.", "Me da dos."),
                ("Você me dá dois beijos?", "¿Me das dos besos?"), ("Dá para os dois.", "Da para los dos."),
                ("Ela tem dois filhos.", "Ella tiene dos hijos."),
                # words both languages can spell the same way (padre / madre in Portuguese, as = "an ace" in Spanish)
                ("O padre não veio hoje.", "El padre no vino hoy."), ("Padre, você está bem?", "Padre, ¿está bien?"),
                ("O padre mora nesta rua.", "El padre vive en esta calle."),
                ("A madre superiora chegou hoje.", "La madre superiora llegó hoy."),
                ("É um ás do volante.", "Es un as del volante."),
                # a Spanish NAME kept in a Portuguese line is right, not the source come back (el / del count only in
                # lower case: "El Dorado", "Del Toro")
                ("Você conhece El Dorado?", "¿Conoces El Dorado?"), ("El Lobo não veio hoje.", "El Lobo no vino hoy."),
                ("Eu vi o filme do Del Toro.", "Vi la película de Del Toro.")]
sb = []
for pt_line, es_line in SHARED_PAIRS:      # pt -> es: the Portuguese source, the Spanish target, and the other way
    for src_line, tr, s_lang, d_lang in ((pt_line, es_line, "pt", "es"), (es_line, pt_line, "es", "pt")):
        f = F(src_line, tr, s_lang, d_lang)
        if "source_lang" in f or "echo" in f:
            sb.append((f"{s_lang}->{d_lang}", tr, f))
check(not sb, f"es <-> pt: the {len(SHARED_PAIRS)} shared-word pairs are clean each way (flagged {sb})")
# a held-out set written after the rules were fixed (30 more everyday lines each way): the same, no false flag
HONEST_HELD = ("El niño come pan cada mañana.|O menino come pão cada manhã.", "Mi padre tiene un caballo viejo.|Meu pai tem um cavalo velho.",
               "No hay nadie en la casa.|Não há ninguém em casa.", "Ella vive cerca del río.|Ela mora perto do rio.",
               "Compramos fruta en el mercado.|Compramos fruta no mercado.", "El cielo está lleno de estrellas.|O céu está cheio de estrelas.",
               "Su hermana es más alta que él.|A irmã dele é mais alta que ele.", "Dime la verdad, por favor.|Me diga a verdade, por favor.",
               "Todos salieron al patio.|Todos saíram para o quintal.", "La sopa necesita más sal.|A sopa precisa de mais sal.",
               "Guardé las cartas en el cajón.|Guardei as cartas na gaveta.", "Ese perro no muerde.|Esse cachorro não morde.",
               "El viento movió la ventana.|O vento mexeu a janela.", "Volveré antes de la noche.|Voltarei antes da noite.",
               "Las flores se marchitaron pronto.|As flores murcharam cedo.", "Su casa queda lejos de aquí.|A casa dele fica longe daqui.",
               "Cierra la puerta al salir.|Feche a porta ao sair.", "El viejo contó una historia larga.|O velho contou uma história longa.",
               "Nadie sabía su nombre.|Ninguém sabia o nome dele.", "Compré dos libros nuevos.|Comprei dois livros novos.",
               "El médico dijo que descanse.|O médico disse que eu descanse.", "Hay tres sillas en la cocina.|Há três cadeiras na cozinha.",
               "Trabajamos juntos muchos años.|Trabalhamos juntos muitos anos.", "Ella perdió las llaves otra vez.|Ela perdeu as chaves outra vez.",
               "El pan de mi madre es dulce.|O pão da minha mãe é doce.", "Corrimos hasta el final del camino.|Corremos até o fim do caminho.",
               "Todos los días leo un poco.|Todos os dias leio um pouco.", "La luna brillaba sobre el agua.|A lua brilhava sobre a água.",
               "Su voz temblaba un poco.|A voz dele tremia um pouco.", "Ninguno de los dos contestó.|Nenhum dos dois respondeu.")
hpairs = [x.split("|") for x in HONEST_HELD]
hb_es_pt = [b for _a, b in hpairs if "source_lang" in F("x", b, "es", "pt")]
hb_pt_es = [a for a, _b in hpairs if "source_lang" in F("x", a, "pt", "es")]
check(not hb_es_pt and not hb_pt_es,
      f"es <-> pt: the {len(hpairs)} held-out honest lines are clean each way (flagged {hb_es_pt + hb_pt_es})")
# ---- numbers() of written-out numbers: the same values, now read without rescanning a long run
check(checks.numbers("3万5千") == ["3", "5", "35000"], f"3万5千 is 35000 (parts and total: {checks.numbers('3万5千')})")
check(checks.numbers("2억") == ["2", "200000000"], f"2억 is 200000000 ({checks.numbers('2억')})")
check(checks.numbers("1,200") == ["1200"], f"1,200 is 1200 ({checks.numbers('1,200')})")
check(checks.numbers("３万８千") == ["3", "8", "38000"], "full-width ３万８千 is 38000")
check(checks.numbers("3만 8천") == ["3", "8", "38000"], "a spaced 3만 8천 is 38000 too")
check(checks.numbers("abc 3만 8천 def") == ["3", "8", "38000"], "a unit run inside a line is found")
check(checks.numbers("99999") == ["99999"], "a run of plain digits is one number, unchanged")

# ---- echo on an es <-> pt pair: a capitalised "El" / "Del" before a name is no mark, a lower-case one is
check(checks.line_faults("x", "El Dorado es muy largo", "pt", "es") == [],
      "a capitalised El before a name is no sign the Spanish source came back")
check(checks.line_faults("x", "Del Toro no viene", "pt", "es") == [], "…and so is Del before a name")
check(checks.line_faults("x", "O caminho es muy largo", "pt", "es") == ["source_lang"],
      "a half-copied line still flags (the lower-case es kept in a Portuguese line)")

# ---- an e-mail address, a web address, an @handle, a #tag: found, and held letter for letter (made-up lines)
T = checks.verbatim_tokens
K = checks.keep_verbatim
check(T("ab3cd8@example.com") == [("mail", "ab3cd8@example.com")], "an e-mail address is found")
check(T("see www.example.com now") == [("url", "www.example.com")], "a www address is found")
check(T("see http://example.org/a?b=1 now") == [("url", "http://example.org/a?b=1")], "an http address is found")
check(T("see example.org/a now") == [("bare", "example.org/a")], "a bare name.tld/path is found")
check(T("@some_one and #a-tag") == [("handle", "@some_one"), ("handle", "#a-tag")], "an @handle and a #tag are found")
check(T("plain line, no address") == [] and T("") == [] and T(None) == [], "a line with none, an empty line, no line")
check(T("3.5 km and Mr. Smith") == [], "a decimal and an initial are no address")
check(T("Mr.Kim said so") == [] and T("Really.Then we go") == [] and T("NO.WAY") == [],
      "two words a reading ran together around a full stop are no address (the ending is not lower case)")
check(checks.keep_verbatim("Really.Then go", "Vale.Entonces vamos") == "Vale.Entonces vamos",
      "…so such a pair in the translation is never replaced by the source's words")
check(T("mail ab3cd8@example.com.") == [("mail", "ab3cd8@example.com")], "the full stop ending the sentence is no part of it")
check(T("＠some_one and ＃a-tag") == [("handle", "＠some_one"), ("handle", "＃a-tag")],
      "full-width marks are read as their ASCII forms when finding them")
check([t for _, t in T("ｍａｉｌ ａｂ３ｃｄ８＠ｅｘａｍｐｌｅ．ｃｏｍ")] == ["ａｂ３ｃｄ８＠ｅｘａｍｐｌｅ．ｃｏｍ"],
      "a full-width address is found and kept as it is written")
# ---- the translation's altered copy is put back to the source's
check(K("메일은 ab3cd8@example.com 입니다", "메일은 ab3cd9@example.com 입니다") == "메일은 ab3cd8@example.com 입니다",
      "ko: a changed letter in the address is put back")
check(K("メールは ab3cd8@example.com です", "メールは ab3cd8@examp1e.com です") == "メールは ab3cd8@example.com です",
      "ja: a changed letter in the domain is put back")
# an e-mail address and a web address are different kinds: they are never each other's altered copy, so an address the model
# left out is not put in the place of the one it kept (a wrong address is worse than a reworded one left alone)
check(K("write to ab3cd8@example.com", "write to example-ab3cd8.com") == "write to example-ab3cd8.com",
      "en: an address of another kind is not put in (the model's own line stands)")
check(K("write to ab3cd8@example.com", "write to ab3cd8.example.com") == "write to ab3cd8.example.com",
      "en: an e-mail address is no web address, so the model's web address stays")
# a reworded address of the same kind is still put back (the model dropped the "www.")
check(K("visit www.example.com/shop", "visit www.example.com/shopp") == "visit www.example.com/shop",
      "en: a changed path of the same kind is put back")
check(K("escríbele a ab3cd8@example.com", "escríbele a ab3cd8@ejemplo.com") == "escríbele a ab3cd8@example.com",
      "es: a localised domain is put back")
check(K("写信到 ab3cd8@example.com", "写信到 ab3cd8@例子.com") == "写信到 ab3cd8@example.com",
      "zh: an address with Chinese characters in it is put back")
check(K("visit www.example.com today", "visit www.example.org today") == "visit www.example.com today",
      "a changed top-level domain is put back")
check(K("follow @some_one now", "follow @some-one now") == "follow @some_one now", "a changed @handle is put back")
check(K("tag it #a-tag now", "tag it #atag now") == "tag it #a-tag now", "a changed #tag is put back")
# ---- a line with nothing to hold is unchanged, and the same line is fine
_same = "메일은 ab3cd8@example.com 입니다"
check(K(_same, _same) is _same, "a line that already holds its address comes back as it was (the same text)")
_plain = "주소가 없는 줄"
check(K(_plain, _plain) is _plain and K("no address here", "no address here") is not None,
      "a line with no address on either side is unchanged")
check(K("메일 ab3cd8@example.com", "메일") == "메일", "an address the translation dropped is left alone")
check(K("", "메일 ab3cd9@example.com") == "메일 ab3cd9@example.com" and K("x", "") == "",
      "an empty source changes nothing, an empty line stays empty")
# ---- two addresses, and the order they are put back in
_src2, _tr2 = "두 곳 a1@example.com 과 b2@example.org", "두 곳 a9@example.com 과 b9@example.org"
check(K(_src2, _tr2) == _src2, "two addresses, both changed, both put back in their order")
_src3, _tr3 = "두 곳 a1@example.com 과 b2@example.org", "두 곳 b2@example.org 와 a1@example.com"
_fix3 = K(_src3, _tr3)
# both are held as they stand, so neither is taken for the other's altered copy: a line the model reordered keeps the
# model's order (a credits line names the right person)
check(_fix3 == _tr3, f"two addresses the model put in another order are left in the model's order ({_fix3!r})")
check(K(_src3, "두 곳 a1@example.com 과 b9@example.org") == _src3, "…while one altered address of two is still restored")
check(K(_src3, "두 곳 a9@example.com 과 b9@example.org") == _src3, "…and both altered, both restored in the source's order")
# the same with @handles: a credits line the model reordered keeps the model's order
_h_src, _h_tr = "art by @bob, story by @alice", "story by @alice, art by @bob"
check(K(_h_src, _h_tr) == _h_tr, "two @handles in another order stay in the model's order")
# one altered, in the place the model put it: the held one is taken out first, so the altered copy takes the source's
# token of its kind and the surrounding sentence keeps the model's order
check(K(_h_src, "story by @alice, art by @b0b") == "story by @alice, art by @bob",
      "…while one altered handle of two is put back where the model wrote it")
# ---- the rest of the line is untouched, and full-width on either side
check(K("전각 ａｂ３ｃｄ８＠ｅｘａｍｐｌｅ．ｃｏｍ 끝", "전각 ab3cd8@example.com 끝") == "전각 ab3cd8@example.com 끝",
      "a full-width address written in ASCII is the same address: held, and the model's line kept")
check(K("전각 ａｂ３ｃｄ８＠ｅｘａｍｐｌｅ．ｃｏｍ 끝", "전각 ab3cd9@example.com 끝") == "전각 ａｂ３ｃｄ８＠ｅｘａｍｐｌｅ．ｃｏｍ 끝",
      "…but a changed one comes back in the form the source prints")
check(K("메일 ab3cd8@example.com 로", "메일  ab3cd9@example.com  로") == "메일  ab3cd8@example.com  로",
      "the spaces around the token are left as the model wrote them")

# ---- letters stuck to a token are no part of it (a Korean particle, Chinese / Japanese after an address, a
# closing quote). Both sides: the source's token is the address alone, and the model's own line comes back as it wrote it
check(T("www.example.com에서") == [("url", "www.example.com")], "ko: a particle after a web address is no part of it")
check(T("https://example.com/a으로") == [("url", "https://example.com/a")], "ko: an https address with a particle")
check(T("help@example.com咨询") == [("mail", "help@example.com")], "zh-hans: characters after an address are no part of it")
check(T("help@example.com宛") == [("mail", "help@example.com")], "ja: a character after an address is no part of it")
check(T("a@例子.com") == [("mail", "a@例子.com")], "a localised domain label before the last dot is part of the address")
check(T("a@example.c") == [] and T("a@example.12") == [],
      "the last label is ASCII letters, two or more: no one-letter or all-digit domain")
check(T("Go to “www.example.com” now") == [("url", "www.example.com")], "a closing quotation mark is no part of it")
check(T("see www.example.com…") == [("url", "www.example.com")], "an ellipsis after it is no part of it")
check(T("see example.com/shop…") == [("bare", "example.com/shop")], "…nor after a bare address's path")
for _lang, _s, _t in [
        ("ko → en", "자세한 내용은 www.example.com에서 확인하세요", "For details, see www.example.com"),
        ("ko → ja", "www.example.com에서 만나요", "www.example.comで会いましょう"),
        ("zh-hans → en", "请发邮件到help@example.com咨询", "Email help@example.com with questions"),
        ("ja → en", "お問い合わせはhelp@example.com宛にお願いします", "Please write to help@example.com"),
        ("en → ja", "Go to “www.example.com” now", "今すぐwww.example.comへ")]:
    check(K(_s, _t) == _t, f"{_lang}: the model's line is left as it wrote it (no source letters pasted in)")
for _lang, _s, _t in [
        ("ja → ko", "詳しくはwww.example.comで確認してね", "자세한 건 www.example.com에서 확인해"),
        ("en → ko", "Visit example.com/shop today", "오늘 example.com/shop에 방문하세요"),
        ("en → zh-hans", "Write to help@example.com today", "今天就写信到help@example.com吧"),
        ("en → ru", "Go to www.example.com now", "Заходите на «www.example.com»"),
        ("ko → ko", "See www.example.com…", "www.example.com 참고…")]:
    check(K(_s, _t) == _t, f"{_lang}: none of the model's own letters are cut away")
# ---- an address holding a letter outside ASCII is cut in pieces by the token classes, and a piece is no address at all:
# holding it would paste source letters into the translation or cut the model's own. A dropped token is simply not held.
for _s, _lab in [("www.bäckerei.example", "a German IDN host (ä)"), ("example.com/año-nuevo", "a Spanish path (ñ)"),
                 ("https://example.org/wiki/Манга", "a Cyrillic path"), ("#Straßenkunst", "a German tag (ß)"),
                 ("@josé_example", "a Spanish handle (é)"),
                 ("https://example.org/wiki/漫画", "a Han path after \"/\"")]:
    check(T(_s) == [], f"{_lab} is no token: a piece of it is not the address")
check(T("www.example.com에서") == [("url", "www.example.com")],
      "…while a Korean particle on an address still leaves the address (those scripts write onto it)")
check(T("help@example.com咨询") == [("mail", "help@example.com")], "…and Chinese after an address the same")
# both sides, the model's line comes back as it wrote it
for _lang, _s, _t in [
        ("de → en", "Mehr auf www.bäckerei.example!", "More at www.baeckerei.example!"),
        ("de → en", "Mehr auf www.bäckerei.example!", "More at www.backerei.example!"),
        ("es → en", "Más en example.com/año-nuevo", "More at example.com/ano-nuevo"),
        ("ko → en", "자세한 건 https://wiki.example.org/w/웹툰 참고", "See https://wiki.example.org/w/Webtoon"),
        ("ru → en", "Подробнее: https://example.org/wiki/Манга", "More: https://example.org/wiki/Manga"),
        ("ja → en", "詳しくは https://example.org/wiki/漫画 へ", "See https://example.org/wiki/Manga"),
        ("en → es", "Visit www.cafe-paris.example", "Visita www.café-paris.example"),
        ("en → de", "Write to info@cafe-paris.example", "Schreib an info@café-paris.example"),
        ("en → pt", "See example.com/acao", "Veja example.com/ação"),
        ("de → en", "Folgt #Straßenkunst", "Follow #StreetArt"),
        ("en → es", "Follow @jose_example", "Sigue a @josé_example")]:
    check(K(_s, _t) == _t, f"{_lang}: the model's line is left as it wrote it ({_s[:22]}…)")
# the model copied a non-ASCII address exactly: nothing changes either
for _lang, _s, _t in [("de → en", "Mehr auf www.bäckerei.example!", "More at www.bäckerei.example!"),
                      ("ko → en", "자세한 건 https://wiki.example.org/w/웹툰 참고", "See https://wiki.example.org/w/웹툰")]:
    check(K(_s, _t) == _t, f"{_lang}: an address copied as printed comes back unchanged")
# an English possessive is no part of the address
check(T("Check www.example.com's shop") == [("url", "www.example.com")], "a straight possessive is no part of the address")
check(T("Check www.example.com’s shop") == [("url", "www.example.com")], "…nor a curly one")
check(T("Visit example.com/shop's sale") == [("bare", "example.com/shop")], "…nor after a path (the /s is no possessive)")
check(K("Check www.example.com's shop", "www.example.com의 상점을 확인하세요") == "www.example.com의 상점을 확인하세요",
      "…and the model's line keeps its own particles")
# ---- an address the model left out is not put in place of one it kept: tokens pair only within their kind
check(K("https://example.com/에서 확인하고 help@example.com 으로 문의", "Check https://example.com/") == "Check https://example.com/",
      "ko → en: the source's other address is not put in (the model's own line stands)")
check(K("Mehr auf www.baeckerei.example, info@baeckerei.example", "More at www.baeckerei.example")
      == "More at www.baeckerei.example", "de → en: a web address is no e-mail address")
check(K("@jose_example 님과 www.example.com", "Follow @jose_example") == "Follow @jose_example",
      "es → en: an @handle is no web address")
# two addresses of one kind, one altered: still put right
check(K("두 곳 a1@example.com 과 b2@example.org", "두 곳 a9@example.com 과 b2@example.org")
      == "두 곳 a1@example.com 과 b2@example.org", "two addresses of one kind, one altered: the altered one is put back")
check(K("두 곳 a1@example.com 과 b2@example.org", "두 곳 a1@example.com 과 b9@example.org")
      == "두 곳 a1@example.com 과 b2@example.org", "…and the other, the kept one left alone")
# ---- a piece dropped on one side alone leaves the other side one token more, so that kind is not paired at all: otherwise
# the in-order pairing hands the source's next address of the kind to the model's copy of the dropped one
check(K("詳しくは https://example.com/search?q=漫画 と https://example.com/help へ",
        "See https://example.com/search?q=manga and https://example.com/hepl")
      == "See https://example.com/search?q=manga and https://example.com/hepl",
      "a query piece dropped in the source: the model's two links stand (neither replaced by the other)")
check(K("詳しくは https://example.org/wiki/漫画 と https://example.org/help へ",
        "See https://example.org/wiki/manga and https://example.org/hepl")
      == "See https://example.org/wiki/manga and https://example.org/hepl",
      "a path piece dropped in the source: the same")
check(K("https://example.com/event-웹툰 또는 https://example.com/faq 참고",
        "See https://example.com/event-webtoon or https://example.com/fqa")
      == "See https://example.com/event-webtoon or https://example.com/fqa",
      "a '-' piece dropped in the source: the same")
check(K("Thanks to @mina_ and @jun_example", "@mina_님과 @jun_exmaple 님께 감사드립니다")
      == "@mina_님과 @jun_exmaple 님께 감사드립니다",
      "a handle dropped in the translation: the model's other handle is not replaced by the source's")
check(K("Art by @mina- and story by @jun_example", "作画は@mina-さん、原作は@jun_exmapleさん")
      == "作画は@mina-さん、原作は@jun_exmapleさん", "…nor with a '-' handle before kana")
check(K("@mina_さん と @jun_example さんに感謝", "Thanks to @mina_ and @jun_exmaple")
      == "Thanks to @mina_ and @jun_exmaple", "…nor when the source's piece is the dropped one")
check(K("Visit https://example.com/ or https://example.org/help",
        "https://example.com/에서 또는 https://example.org/hepl 에서 확인하세요")
      == "https://example.com/에서 또는 https://example.org/hepl 에서 확인하세요",
      "…nor when the model glued a particle onto one of them")
# the trade, stated as a test: the model left one of two addresses of a kind out, so that kind is left as written (the
# typo in the one it kept is not put right either — a wrong address put in would be worse)
check(K("문의 a1@example.com 또는 b2@example.org", "Write to b9@example.org") == "Write to b9@example.org",
      "one of two addresses left out: that kind is left as the model wrote it")

# ---- a piece ending in a sign other than a letter or digit, with a letter after it, is no token
for _s, _lab in [("https://example.com/search?q=漫画", "a query string before Han"),
                 ("https://example.com/search?q=웹툰", "a query string before Hangul"),
                 ("https://example.org/wiki/Example_(漫画", "an underscore and a bracket before Han"),
                 ("https://example.org/page#漫画", "# before Han"),
                 ("https://example.com/event-웹툰", "- before Hangul")]:
    check(T(_s) == [], f"{_lab}: the piece is no token")
for _lang, _s, _t in [("ja → en", "詳しくは https://example.com/search?q=漫画 へ", "See https://example.com/search?q=manga"),
                      ("ja → en", "詳しくは https://example.org/wiki/Example_(漫画) へ",
                       "See https://example.org/wiki/Example_(manga)"),
                      ("ja → en", "詳しくは https://example.org/page#漫画 へ", "See https://example.org/page#manga"),
                      ("ko → en", "자세한 건 https://example.com/event-웹툰 참고", "See https://example.com/event-webtoon")]:
    check(K(_s, _t) == _t, f"{_lang}: the model's own tail is not cut off")
# ---- 々, 〆 and half-width Hangul write words onto an address too
check(T("人々help@example.com") == [("mail", "help@example.com")], "々 before an address: the address is still held")
check(T("お問い合わせhelp@example.com宛") == [("mail", "help@example.com")], "…and a character after it")
# 〆 touching the address directly: with a kana between them this would pass even if 〆 were not one of the scripts that
# write words onto an address, so it must sit against the address itself
check(T("〆www.example.com") == [("url", "www.example.com")], "〆 against an address: still held")
check(T("〆切はwww.example.comで") == [("url", "www.example.com")], "…and 〆 at the start of a sentence, a kana further off")
check(T("ﾡwww.example.com") == [("url", "www.example.com")], "half-width Hangul before an address: still held")
check(T("www.example.comﾡ") == [("url", "www.example.com")], "…and after it")
check(K("人々help@example.com", "Everyone: help@exampel.com") == "Everyone: help@example.com",
      "…so a typo in the model's address is still put right")
# ---- a censored word holds no tag (the lookbehind and the lookahead hold for every alternative)
check(T("What the f#ck?!") == [] and T("d@mn it") == [] and T("sh#t happens") == [],
      "a censored word holds no token (f#ck, d@mn, sh#t)")
check(K("m#erda", "m#erda") == "m#erda" and T("C# and F#") == [], "a censored word in the line is not given a tag in place of its mark")
check(T("xwww.example.com") == [("bare", "xwww.example.com")], "a label run up against the address is part of it (xwww is a label)")
check(T("ab.cd.ef") == [("bare", "ab.cd.ef")], "a dotted run whose last label is two letters is a bare address")
_t0 = _time.perf_counter()
T("a." * 50000)
_dots_s = _time.perf_counter() - _t0
check(_dots_s < 1.0, f"50,000 x \"a.\" is quick ({_dots_s:.3f}s; it was 50s)")
_t0 = _time.perf_counter()
T("a" * 100000)
_aa_s = _time.perf_counter() - _t0
check(_aa_s < 1.0, f"100,000 x \"a\" is quick ({_aa_s:.3f}s; it was 6.5s)")
# the pairing is linear too: many tokens on both sides (the per-token scan was quadratic, 3.7 s at this size)
_many_src = " ".join(f"a{i}@example.com" for i in range(700))
_many_tr = " ".join(f"b{i}@example.com" for i in range(8000))
_t0 = _time.perf_counter()
K(_many_src, _many_tr)
_many_s = _time.perf_counter() - _t0
check(_many_s < 1.0, f"700 source tokens against 8,000 in the line is quick ({_many_s:.3f}s; it was 3.7s)")

# ---- time bounds: these were quadratic, so a long line must stay quick (bounds set with room for a slow CPU)
_el = " ".join(["el"] * 6000)
_t0 = _time.perf_counter()
checks.line_faults("x", _el, "pt", "es")
_echo_s = _time.perf_counter() - _t0
check(_echo_s < 0.5, f"echo on 6,000 x el is quick ({_echo_s:.3f}s; it was 5.3s)")
_digits = "1" * 18000
_t0 = _time.perf_counter()
checks.numbers(_digits)
_num_s = _time.perf_counter() - _t0
check(_num_s < 0.1, f"numbers() on 18,000 digits is quick ({_num_s:.4f}s; it was 1.0s)")

# ---- a number past Python's int() limit (4,300 digits) must not fail a project: page text can hold anything
_big = "1" * 5000
_threw = None
try:
    _nums = checks.numbers(_big + "万")
except Exception as _e:      # noqa: BLE001 - the point of the test is that nothing is raised
    _threw = _e
check(_threw is None, f"numbers() on 5,000 digits and 万 does not raise ({_threw!r})")
check(_threw is not None or _nums == [_big],
      f"…and the plain digit string is kept, with no written-out total added ({(len(_nums) if _threw is None else 'n/a')} values)")
_threw = None
try:
    _faults = checks.line_faults("x", _big + "万", "ko", "de")
except Exception as _e:      # noqa: BLE001
    _threw = _e
check(_threw is None, f"line_faults on a line of 5,000 digits and 万 does not raise ({_threw!r})")
check(isinstance(_faults, list), "…and gives its fault list")
_threw = None
try:
    _names = checks.name_numbers("A" + _big)
except Exception as _e:      # noqa: BLE001
    _threw = _e
check(_threw is None, f"name_numbers on a name with 5,000 digits does not raise ({_threw!r})")
check(_names == checks.name_numbers("A" + _big),
      "…and the same long run in two names is the same value (they still match)")
check(checks.name_numbers("000" + "7" + "1" * 20) == checks.name_numbers("7" + "1" * 20),
      "…with leading zeros dropped, so a padded long run matches the same run unpadded")
# ---- a zero-padded run is the same number: "0000000000000001" and "1" are one number, and the zeros go before
# anything is measured, so a run of thousands of zeros never reaches int()
check(checks.name_numbers("0000000000000001") == checks.name_numbers("1"),
      "a 16-digit zero-padded run equals its number")
check(checks.name_numbers("0000000000000001") == {1}, f"…and is the int 1 ({checks.name_numbers('0000000000000001')})")
check(checks.name_numbers("A 000042 and B 42") == {42}, "a padded run and its number in two names: one value")
_threw = None
try:
    _padded = checks.name_numbers("0" * 5000 + "1")
except Exception as _e:      # noqa: BLE001
    _threw = _e
check(_threw is None, f"a run of 5,000 zeros and a 1 does not raise ({_threw!r})")
check(_padded == checks.name_numbers("1"), f"…and is the number 1 ({_padded})")

# ---- checks.sentences: the ends of a sentence in each script. A full stop is the hard one: a decimal, a date, an address
# and a title all wear one, and none of them ends a sentence.
_S = checks.sentences
check(_S("밤에 비가 왔다. 아침에는 길이 젖어 있었다.", "ko") == ["밤에 비가 왔다.", "아침에는 길이 젖어 있었다."],
      "ko: a full stop ends a sentence")
check(_S("夜に雨が降った。朝には道が濡れていた。", "ja") == ["夜に雨が降った。", "朝には道が濡れていた。"],
      "ja: 。 ends a sentence")
check(_S("夜里下了雨。早上的路还是湿的。", "zh-hans") == ["夜里下了雨。", "早上的路还是湿的。"], "zh-hans: 。 ends a sentence")
check(_S("夜裡下了雨。早上的路還是濕的。", "zh-hant") == ["夜裡下了雨。", "早上的路還是濕的。"], "zh-hant: 。 ends a sentence")
check(_S("Die Lampe ging aus. Niemand sagte ein Wort.", "de") == ["Die Lampe ging aus.", "Niemand sagte ein Wort."],
      "de: a full stop ends a sentence")
check(_S("Лампа погасла. Никто не сказал ни слова.", "ru") == ["Лампа погасла.", "Никто не сказал ни слова."],
      "ru: a full stop ends a sentence")
check(_S("El Sr. Gómez llegó. Luego se fue.", "es") == ["El Sr. Gómez llegó.", "Luego se fue."], "es: Sr. is no end")
check(_S("Mr. Kim waited. Mrs. Lee came.", "en") == ["Mr. Kim waited.", "Mrs. Lee came."], "Mr. / Mrs. are no ends")
check(_S("He was 0.5 seconds late. Then the door closed.", "en") == ["He was 0.5 seconds late.", "Then the door closed."],
      "0.5 is no end")
check(_S("It happened on 2011.3.18. Nobody saw it.", "en") == ["It happened on 2011.3.18.", "Nobody saw it."],
      "a date's dots are no ends, and the last one is")
check(_S("Visit www.example.com. Then call me.", "en") == ["Visit www.example.com.", "Then call me."],
      "a bare address's dots are no ends")
check(_S('He said "Go." Then he left.', "en") == ['He said "Go."', "Then he left."],
      "a closing quote stays with its sentence")
check(_S("그래… 알았어. 이제 가자.", "ko") == ["그래… 알았어.", "이제 가자."], "an ellipsis is a pause, not an end")
check(_S("Okay... I get it. Let's go now.", "en") == ["Okay... I get it.", "Let's go now."], "…and three dots")
check(_S("정말?! 그래!", "ko") == ["정말?!", "그래!"], "?! is one end")
check(_S("정말?!!", "ko") == ["정말?!!"], "a run of ends closes one sentence")
check(_S("......", "en") == [], "a line of dots holds no sentence")
check(_S("어~ 그래.", "ko") == ["어~ 그래."] and _S("", "ko") == [], "a tilde is no end; an empty line has no sentence")

# ---- the yardstick: the direction's own worked examples' middle length share. It is measured per direction, never guessed
# (a Korean name in English runs about 1.4 x its Hangul, a Han line in English about 1.9).
check(abs(checks.yardstick("ko", "en") - 1.43) < 0.02 and abs(checks.yardstick("zh-hans", "en") - 1.90) < 0.02,
      f"ko->en and zh->en read 1.43 / 1.90 ({checks.yardstick('ko', 'en'):.2f} / {checks.yardstick('zh-hans', 'en'):.2f})")
check(abs(checks.yardstick("en", "ko") - 0.72) < 0.02 and abs(checks.yardstick("ja", "ko") - 0.83) < 0.02,
      f"en->ko and ja->ko read 0.72 / 0.83 ({checks.yardstick('en', 'ko'):.2f} / {checks.yardstick('ja', 'ko'):.2f})")
check(all(0.5 < checks.yardstick(s, d) < 2.0 for s in ("en", "ja", "ko", "es", "pt", "de", "ru", "zh-hans", "zh-hant")
            for d in ("en", "ja", "ko") if s != d),
      "every direction between the nine languages measures a share a line can have (no missing direction)")
check(checks.yardstick("ko", "en") == checks.yardstick("ko", "en"), "the yardstick is read once and kept")

# ---- checks.dropped: a two-sentence source whose line keeps one sentence, in each of the nine languages. The line has the
# first sentence only and is far short of the direction's usual length, so the second is lost, not merged.
for _sl, _dl, _src, _all, _one in (
    ("ko", "en", "밤에 비가 왔다. 아침에는 길이 젖어 있었다.", "It rained at night. In the morning the road was wet.",
     "It rained at night."),
    ("ja", "en", "夜に雨が降った。朝には道が濡れていた。", "It rained at night. In the morning the road was wet.",
     "It rained at night."),
    ("zh-hans", "en", "夜里下了雨。早上的路还是湿的。", "It rained at night. In the morning the road was still wet.",
     "It rained at night."),
    ("zh-hant", "en", "夜裡下了雨。早上的路還是濕的。", "It rained at night. In the morning the road was still wet.",
     "It rained at night."),
    ("en", "ko", "The lamp went out. Nobody said a word.", "램프가 꺼졌다. 아무도 말하지 않았다.", "램프가 꺼졌다."),
    ("es", "ko", "La lámpara se apagó. Nadie dijo una palabra.", "램프가 꺼졌다. 아무도 말하지 않았다.", "램프가 꺼졌다."),
    ("pt", "ko", "A lâmpada apagou. Ninguém disse uma palavra.", "램프가 꺼졌다. 아무도 말하지 않았다.", "램프가 꺼졌다."),
    ("de", "ko", "Die Lampe ging aus. Niemand sagte ein Wort.", "램프가 꺼졌다. 아무도 말하지 않았다.", "램프가 꺼졌다."),
    ("ru", "ko", "Лампа погасла. Никто не сказал ни слова.", "램프가 꺼졌다. 아무도 말하지 않았다.", "램프가 꺼졌다."),
):
    check(not checks.dropped(_src, _all, _sl, _dl), f"dropped: {_sl}->{_dl} whole line is no fault")
    check(checks.dropped(_src, _one, _sl, _dl), f"dropped: {_sl}->{_dl} line with one sentence of two is a fault")
    check("dropped" in checks.hard(["dropped"]), f"dropped is a hard fault in {_sl}->{_dl} (asked again once)")

# ---- checks.halved: a piece of ONE sentence whose line stops half-way (a small model leaves the rest out). Lines of the
# app's own sample comic, as the model answered them; then the same pieces whole
_H = (("어느 가을 저녁, 노을이 내려앉은 공원.", "ある秋の夕暮れ、", "ある秋の夕暮れ、夕焼けに染まる公園。"),
      ("그렇게 함께 집으로 돌아가는 길.", "そうして一緒に", "そうやって一緒に家へと帰る道"),
      ("새 집에서의 첫 순서는 따뜻한 목욕.", "新しい家での最初の行事は、", "新しい家での最初の行事は、温かいお風呂。"),
      ("도시의 불빛이 번지는 조용한 저녁.", "都会の明かりが滲む", "都会の明かりが滲む静かな夜"))
for _s, _cut, _all in _H:
    check(checks.halved(_s, _cut, "ko", "ja") and "dropped" in checks.line_faults(_s, _cut, "ko", "ja", bubble=False),
          f"halved: a line that stops half-way is a fault ({_cut})")
    check(not checks.halved(_s, _all, "ko", "ja") and "dropped" not in checks.line_faults(_s, _all, "ko", "ja", bubble=False),
          f"halved: the whole line is none, also without its last mark ({_all})")
check(checks.halved("The road home was long and quiet.", "집으로 가는,", "en", "ko")
      and not checks.halved("When the two of them came into the forest", "두 사람이 숲으로 들어오자,", "en", "ko"),
      "halved: a comma at the end is a cut where the source ends its sentence, none where the source runs on too")
for _s, _t, _sl in (("ちょっと待ってください！", "Hold on!", "ja"), ("本当にありがとうございます！", "Thank you!", "ja"),
                    ("정말로 감사합니다!", "Thanks!", "ko"), ("잠시만 기다려 주시겠어요?", "One moment?", "ko")):
    check(not checks.halved(_s, _t, _sl, "en"), f"halved: a short whole line that ends with its own mark is none ({_t})")
check(checks.halved("그렇게 함께 집으로 돌아가는 길…", "And so", "ko", "en"), "halved: a far too short line without a mark is a cut")
check(not checks.halved("I was going to say something else…", "그게 아니라…", "en", "ko"), "halved: a line that trails off is none")
check(checks.dropped("우당탕탕쿵쾅!", "ドン", "ko", "ja") and not checks.dropped("우당탕탕쿵쾅!", "ドン", "ko", "ja", sfx=True)
      and "dropped" not in checks.line_faults("우당탕탕쿵쾅!", "ドン", "ko", "ja", sfx=True),
      "halved: a sound effect has no sentence to be cut off in")

# ---- checks.broke_off: a line that stops at a pause in the MIDDLE of its piece. The pause at its end looks like an end meant so,
# and a piece without any end mark has no second sentence to miss
B = checks.broke_off
for _sl, _dl, _s, _cut, _all in (
        ("zh-hans", "en", "嗯...要说修这把旧伞......用这根铁丝大概不太行", "Hmm... if we're talking about fixing this old umbrella...",
         "Hmm... if we're talking about fixing this old umbrella... this wire probably won't do."),
        ("en", "de", "They never water the garden... ...so I do it for them.", "Sie gießen den Garten nie...",
         "Sie gießen den Garten nie... also mache ich es für sie."),
        ("ja", "ko", "待って．．．傘を電車に忘れてきた", "잠깐만…", "잠깐만… 우산을 전철에 두고 왔어"),
        ("ko", "ja", "잠깐만… 우산을 전철에 두고 왔어!", "ちょっと待って……", "ちょっと待って……傘を電車に忘れてきた！")):
    check(B(_s, _cut, _sl, _dl) and checks.dropped(_s, _cut, _sl, _dl) and "dropped" in checks.line_faults(_s, _cut, _sl, _dl),
          f"broke off: {_sl}->{_dl} a line that stops at a pause inside its piece is a fault")
    check(not B(_s, _all, _sl, _dl) and not checks.dropped(_s, _all, _sl, _dl), f"broke off: {_sl}->{_dl} the whole line is none")
for _s, _t, _why in (
        ("待って…傘を電車に忘れてきた…", "Wait...", "the piece trails off itself"),
        ("待って…傘を電車に忘れてきた…。", "Wait... I left my umbrella...", "… with a full stop behind its pause"),
        ("待って…傘を電車に忘れてきたよ～", "I left my umbrella...", "… or a drawn-out end"),
        ("傘を電車に忘れてきた", "I left my umbrella...", "no pause inside the piece"),
        ("えっ…うそ", "What...", "too little behind the pause to be a loss"),
        ("ごめんね…本当にごめんね", "I'm so sorry...", "the same words said again"),
        ("待って…傘を電車に忘れてきた", "Wait... I left my umbrella on the train...", "as many pauses as the piece"),
        ("待って…傘を電車に忘れてきた", "Hold on a second, I went and left my umbrella on the train again...", "as long as a whole line"),
        ("待って…傘を電車に忘れてきた", "I left it", "no pause at its end"),
        ("ありがとう…ございます", "Thank you...", "one phrase, its second half says nothing alone"),
        ("…", "...", "nothing but a pause"), ("", "...", "no text"), ("待って…傘を電車に忘れてきた", "", "no line")):
    check(not B(_s, _t, "ja", "en"), f"broke off: none, {_why}")
check(not checks.dropped("쿵… 우당탕탕쿵쾅", "THUD...", "ko", "en", sfx=True), "broke off: a sound effect has no sentence to break off")
# (one word behind the last pause, a name mostly, closed by its own mark; the pause a line begins with is no pause inside it)
for _sl, _dl, _s, _cut, _all in (
        ("id", "vi", "... roti terbaik hari ini dibuat oleh... Rosa !", "... bánh mì ngon nhất hôm nay do...", "... bánh mì ngon nhất hôm nay do... Rosa làm!"),
        ("en", "es", "... and the best bread today was baked by... Rosa!", "... y el mejor pan de hoy lo ha hecho...", "... y el mejor pan de hoy lo ha hecho... ¡Rosa!"),
        ("ja", "en", "今日いちばんのパンを焼いたのは……ローザ！", "Today's best bread was by...", "Today's best bread was by... Rosa!"),
        ("ko", "en", "오늘 제일 맛있는 빵을 구운 사람은... 로사!", "Today's best bread was by...", "Today's best bread was by... Rosa!"),
        ("en", "es", "And the best bread was baked by... Al!", "Y el mejor pan, recién salido del horno...", "Y el mejor pan lo ha hecho... ¡Al!"),
        ("zh-hans", "en", "今天最好吃的面包是……罗莎！", "The best bread is by...", "The best bread is by... Rosa!")):
    check(B(_s, _cut, _sl, _dl) and "dropped" in checks.line_faults(_s, _cut, _sl, _dl), f"broke off: {_sl}->{_dl} the name behind the last pause is missing ({_cut!r})")
    check(not B(_s, _all, _sl, _dl), f"broke off: {_sl}->{_dl} ... with the name it is none")
for _sl, _s, _t, _why in (
        ("ja", "ほんとうにごめん…なさい！", "So sorry...", "a phrase with the pause inside, Japanese"), ("ko", "정말 정말 미안...해요!", "So sorry...", "... Korean"), ("en", "I am so very s...sorry!", "Lo siento...", "a stutter"),
        ("en", "Please welcome our baker... Rosa!", "Rosa, nuestra panadera, bienvenida...", "the name stands further on in the line"),
        ("en", "And the best bread was baked by... Rosa", "Y el mejor pan...", "one word without a mark: as before"), ("en", "Come here... !!", "Ven...", "marks alone"), ("en", "Come, wait... wait!", "Espera...", "the word before it said again")):
    check(not B(_s, _t, _sl, "en" if _sl != "en" else "es"), f"broke off: none, {_why}")
check(checks.at_pauses("... and the best bread was baked by... Rosa!", "en") == ["… and the best bread was baked by…", "Rosa!"], "cut behind its pauses: one word at the end is a piece of its own")
for _s, _want in (("A… I left my umbrella", ["A…", "I left my umbrella"]), ("Wait...! I left my umbrella. Come... with me now", ["Wait…!", "I left my umbrella. Come…", "with me now"]),
                  ("待って…うそ…傘を電車に忘れてきた", ["待って…うそ…", "傘を電車に忘れてきた"]), ("ごめんね…本当にごめんね", ["ごめんね…本当にごめんね"]),
                  ("「待って…」傘を電車に忘れてきた", ["「待って…」", "傘を電車に忘れてきた"]), ("… I left my umbrella", ["… I left my umbrella"]), ("Wait… no", ["Wait… no"]), ("", [""])):
    check(checks.at_pauses(_s, "ja" if "ごめん" in _s or "待" in _s else "en") == _want, f"cut behind its pauses: {_s!r} ({checks.at_pauses(_s, 'en')})")

# ---- a line short of a sentence but with no fault to report: the checks that keep the rule off an honest merge
# An interjection folded into its neighbour ("어? 진짜?" -> "Really?") is a merge of two asides. The rule cannot tell it from
# a terse line that lost a sentence: both are two short source sentences and one line. Measured both ways (the report's
# trade-off table), clearing this one costs 19 of the 308 worked-example cuts, so it is flagged: a wrong guess costs one
# request, and the folded line comes back whole. (Before this round the line stayed clear at that price.)
check(checks.dropped("어? 진짜? 그럼 내일 또 올게!", "Really? See you tomorrow.", "ko", "en"),
      "an interjection folded into a short call reads as a drop (the one case the rule cannot tell from a loss)")
check(not checks.dropped("밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                         "It rained at night, and in the morning the road was wet.", "ko", "en"),
      "two sentences joined with a comma at the usual length: no fault")
check(not checks.dropped("밤새 비가 내렸다. 알겠어.", "Rain all night, got it.", "ko", "en"),
      "a short line whose second sentence is a two-word answer (nothing substantial is missing): no fault")
# A caption whose second sentence is simply gone IS a loss: the rule now catches it (the old expectation here was written
# when a short line stayed clear at any cost, and that cost was the short-line miss this round exists to fix).
check(checks.dropped("이른 아침 등교시간. 학교는 조용했다.", "Early morning on the way to school.", "ko", "en"),
      "a caption whose second sentence is gone is a loss (the school was quiet, and the line does not say it)")
# …and a line that really does keep both sentences' facts, joined with a comma, stays clear.
check(not checks.dropped("The rain fell all night. The road was wet at dawn.", "밤새 비, 새벽엔 젖은 길.", "en", "ko"),
      "a short line that is right to be short (both sentences' facts kept, in fewer words): no fault")

# the word is a fault line_faults reports: a made-up line with the first sentence only
_FAULT = checks.line_faults("밤에 비가 왔다. 아침에는 길이 젖어 있었다.", "It rained at night.", "ko", "en")
check(_FAULT == ["dropped"], f"line_faults reports dropped alone for a lost sentence ({_FAULT})")
check(checks.hard(_FAULT) == ["dropped"], "…and it is worth one more request")
check(checks.line_faults("밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                         "It rained at night. In the morning the road was wet.", "ko", "en") == [],
      "a whole line reports nothing")

# ---- the task's own worked example: a two-sentence source of 20.5 em whose line keeps only the second (10.35 em)
check(checks.dropped("He opened the door. It was already too late.", "이미 너무 늦어 있었다.", "en", "ko"),
      "a short line that lost one of two sentences is a drop (10.35 em against the 10.37 em length bar)")

# ---- a run of ．．． / 。。。 / ... is one PAUSE, not a sentence end the line has to match. manga-ocr writes "…" as
# "．．．" and the informal zh writes "。。。" the same way (presets._DOTS reads the same set).
# The sentence count is the sharp measure: before this round each of these read as two or three sentences, so a line of
# one sentence looked like a loss. (The first one's em happens to clear the length gate under the old rule too, which is
# why the count is what the test pins, not the verdict alone.)
check(checks.sentences("待って．．．行かないで", "ja") == ["待って．", "行かないで"],
      "unfolded, ．．． reads as a sentence end (this is the reading the round removes)")
check(checks.sentences(checks._pause_folded("待って．．．行かないで"), "ja") == ["待って…行かないで"],
      "folded, a run of ．．． is one pause: one sentence, not two")
check(len(checks.sentences(checks._pause_folded("そんな．．．嘘だろ．．．信じられない"), "ja")) == 1,
      "two ．．． pauses in a ja source are still one sentence")
check(len(checks.sentences(checks._pause_folded("我不知道。。。真的不知道"), "zh-hans")) == 1,
      "the informal zh 。。。 is one pause too")
check(not checks.dropped("我不知道。。。真的不知道", "I don't know... really.", "zh-hans", "en"),
      "…so the zh line that says the same thing is not a drop (the old rule called it one)")
# the RULE must use the fold, not only the helper: an unfolded reading of this zh line is a drop under the old bars,
# so this check fails if dropped() ever goes back to sentences() on the raw source
_unfolded = checks.sentences("我不知道。。。真的不知道", "zh-hans")
check(len(_unfolded) >= 2 and not checks.dropped("我不知道。。。真的不知道", "I don't know... really.", "zh-hans", "en"),
      f"dropped() itself folds the pause (unfolded there would be {len(_unfolded)} sentences)")
check(not checks.dropped("待って．．．行かないで", "Wait... don't go.", "ja", "en"),
      "a ja line whose pause is written ．．． is not a drop")
check(not checks.dropped("そんな．．．嘘だろ．．．信じられない", "No way... I can't believe it...", "ja", "en"),
      "two ．．． pauses in a ja source are not a loss either")
# these three are right lines that the OLD reading flagged and the fold alone clears: the source reads as two sentences
# without it and its line says the one thing it means
for _src, _tr, _dl in (("ごめんなさい．．．本当にごめんなさい", "I'm so sorry...", "en"),
                       ("どうして．．．どうしてなんだよ", "왜... 왜냐고", "ko"),
                       ("ありがとう．．．本当に", "Danke... wirklich.", "de")):
    check(len(checks.sentences(_src, "ja")) >= 2 and not checks.dropped(_src, _tr, "ja", _dl),
          f"the fold is what keeps this line clear: {_src}")

# ---- a merge the translator made on purpose is not a loss: a join sitting where the source's own sentence boundary
# falls, in a line long enough to hold both clauses.
check(not checks.dropped("밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                         "It rained at night, and in the morning the road was wet.", "ko", "en"),
      "two sentences joined with a comma at the usual length: no fault")
check(not checks.dropped("잠깐만요. 지금 갈게요.", "Hold on, coming, right away!", "ko", "en"),
      "a comma that sits on the source's own boundary is a merge, not a loss")

# ---- a caption's open tail OFF a balloon runs on into the next piece: out of the count. The same source read as a
# balloon's dialogue is not a run-on, so the flag matters.
# The same source read as a caption (its last segment runs on into the next piece) and as a balloon's dialogue (written
# whole, so the second sentence IS gone). Each pair differs by the flag alone, which is what the test pins.
for _src, _sl in (("戦争は二〇五〇年に終わった。しかし街は", "ja"),
                  ("전쟁은 2050년에 끝났다. 그러나 그", "ko"),
                  ("战争在2050年结束了。但是这座城市", "zh-hans")):
    check(not checks.dropped(_src, "The war ended in 2050.", _sl, "en", bubble=False),
          f"a caption that runs on into the next piece is no drop ({_sl})")
    check(checks.dropped(_src, "The war ended in 2050.", _sl, "en", bubble=True),
          f"the same line inside a balloon lost its second sentence ({_sl})")

# ---- a comma inside the KEPT sentence is not the join at the source's boundary. Each of these kept its first
# sentence and lost the second; the comma sits inside the kept one, near enough to the source's own boundary that the
# join rule would credit it. A join is only credited when the line is long enough to hold BOTH sentences, so a line that
# carries one sentence's length is a loss, not a merge.
for _src, _first, _second in (
        ("Good morning, Mr. Smith. Your report is ready.", "Good morning, Mr. Smith.", "Your report is ready."),
        ("Wait, hold on. I am coming with you.", "Wait, hold on.", "I am coming with you."),
        ("Listen, you fool. This is the last time.", "Listen, you fool.", "This is the last time.")):
    for _tr in (_first, _second):
        check(checks.dropped(_src, _tr, "en", "en", bubble=True),
              f"a comma inside the kept sentence is no join: the second sentence is a loss ({_tr!r})")
        check(checks.dropped(_src, _tr, "en", "en", bubble=False),
              f"…and as a caption too ({_tr!r})")
# the abbreviation rule reads the TEXT's own Latin, not just a Latin target: "Mr." inside a Korean translation is one
# sentence, so the line that kept it is not "two sentences" and its loss is not hidden by the count
check(len(checks.sentences("Good morning, Mr. Smith.", "ko")) == 1,
      "a Latin abbreviation inside a Korean-target line is not a sentence end")
check(len(checks.sentences("Meet me at 7 a.m. sharp. Don't be late.", "ja")) == 2,
      "…the abbreviation rule reads the text, and the real sentence ends are still counted")

# ---- a caption whose source ends without a mark: the unfinished tail may be forgiven, a whole finished sentence may
# not. "He looked up. The sky was empty" is a caption whose last segment runs on; a line that kept only the first
# sentence lost a whole one and must be flagged.
check(checks.dropped("He looked up. The sky was empty", "He looked up.", "en", "en", bubble=False),
      "a caption that lost a whole sentence is flagged though its source's last segment has no mark")
# …while the line that carries the tail itself is still cleared (the tail is not a lost sentence)
check(not checks.dropped("He looked up. The sky was empty", "He looked up. The sky", "en", "en", bubble=False),
      "…and a line that carries the running-on tail is still no drop")

# ---- the example CONTRACT gives is the one the code really clears. The old row's example is NOT
# cleared, so it must not be written down as if it were (this pair is pinned both ways: the chosen one passes, the old
# one fails, so the test fails if either the rule or the words drift apart).
check(not checks.dropped("알았어. 바로 갈게.", "Okay, on my way.", "ko", "en"),
      "the example CONTRACT gives for a cleared merge is really cleared (알았어. 바로 갈게. -> Okay, on my way.)")
check(checks.dropped("잠깐만요. 지금 갈게요.", "Hold on, coming!", "ko", "en"),
      "…and the example CONTRACT used to give is NOT cleared (so it is no longer claimed)")

# ---- a sentence that trails off and THEN ends keeps its full stop, so the sentence after it is a
# second sentence and its loss is checked. Runs of dots stay one pause (the lines above must stay clear).
for _src, _sl in (("そうか…。じゃあ、俺はもう行くよ。", "ja"),
                  ("そうか．．．。じゃあ、俺はもう行くよ。", "ja"),
                  ("原来如此……。那我先走了。", "zh-hans"),
                  ("그렇구나…。그럼 난 이제 먼저 갈게.", "ko")):
    check(len(checks.sentences(checks._pause_folded(_src), _sl)) >= 2,
          f"a full stop after an ellipsis ends the sentence ({_sl})")
    check(checks.dropped(_src, "I see...", _sl, "en"),
          f"…so the sentence after it, lost, is a drop ({_sl})")
check(not checks.dropped("そうか…。じゃあ、俺はもう行くよ。", "I see... Well, I'm off then.", "ja", "en"),
      "…and both sentences kept is no drop")
check(checks.sentences(checks._pause_folded("我不知道。。。真的不知道"), "zh-hans") == ["我不知道…真的不知道"],
      "a run of 。。。 is still one pause, not sentence ends (that line stays one sentence)")

# ---- a German dot after a number is an ordinal only where German writes one (a date, a rank). An age,
# a time or a score at a sentence end ends the sentence.
for _src in ("Er ist 12. Er geht noch zur Schule.",
             "Wir treffen uns um 8. Sei bitte pünktlich.",
             "Das Spiel endete 2:1. Wir haben endlich gewonnen."):
    check(len(checks.sentences(_src, "de")) == 2, f"a German sentence ending in a number is two sentences ({_src!r})")
check(len(checks.sentences("Am 3. Mai fahren wir los. Es wird warm.", "de")) == 2
      and len(checks.sentences("der 21. Juni ist der längste Tag.", "de")) == 1,
      "…while a real German date is still one sentence (Am 3. Mai / der 21. Juni)")
check(checks.dropped("Er ist 12. Er geht noch zur Schule.", "He's 12.", "de", "en"),
      "…so a German drop after a number is caught")

# ---- a CLOSED caption is not an open tail. Its last sentence ends, so its drop is checked even when
# the stop sits inside a closing quote or bracket, or after ー / ~. Only a segment with no end mark at all runs on.
for _src, _sl in (("전쟁은 2050년에 끝났다. 도시는 “다시 일어났다.”", "ko"),
                  ("戦争は二〇五〇年に終わった。街は「また立ち上がった。」", "ja"),
                  ("The war ended in 2050. The city (rose again.)", "en")):
    _parts = checks.sentences(_src, _sl)
    check(len(_parts) >= 2 and checks._joined_at_boundary(_parts, _sl, ["x"], _sl, False)[1] is False,
          f"a caption whose last sentence ends inside a closing mark is closed ({_src[-14:]!r})")
check(checks._joined_at_boundary(checks.sentences("전쟁은 2050년에 끝났다. 그러나 그", "ko"),
                                 "ko", ["x"], "en", False)[1] is True,
      "…while a caption with no end mark at all still runs on")

# ---- ー ends a drawn-out ending only AFTER HIRAGANA. A katakana word ends in it too (サッカー, パーティー, サーバー), so a
# caption that runs on after one is still running on: it is one piece whose next box the translator took the fragment
# into, and marking it `dropped` asks the line again for a sentence that was never lost.
for _tail in ("よねー", "なー", "だよー"):
    _parts = checks.sentences("ここまでだ。" + _tail, "ja")
    check(len(_parts) == 2 and checks._joined_at_boundary(_parts, "ja", ["x"], "en", False)[1] is False,
          f"a caption ending in a drawn-out hiragana ending is closed ({_tail!r})")
for _tail in ("サッカー", "パーティー", "サーバー", "ヨー"):
    _parts = checks.sentences("ここまでだ。" + _tail, "ja")
    check(len(_parts) == 2 and checks._joined_at_boundary(_parts, "ja", ["x"], "en", False)[1] is True,
          f"a caption running on after a katakana word that ends in ー still runs on ({_tail!r})")
# through the drop rule itself, on ONE source shape whose tail is the only difference: the two-sentence source "the war
# ended in 2050. <tail>", whose line kept only the first sentence.
check(not checks.dropped("戦争は二〇五〇年に終わった。サッカー", "The war ended in 2050.", "ja", "en", bubble=False),
      "a katakana run-on caption: the fragment carried into the next box is no lost sentence")
check(not checks.dropped("戦争は二〇五〇年に終わった。パーティー", "The war ended in 2050.", "ja", "en", bubble=False),
      "…and the same after パーティー")
check(checks.dropped("戦争は二〇五〇年に終わった。よねー", "The war ended in 2050.", "ja", "en", bubble=False),
      "…while a caption closed by a drawn-out hiragana ending has its drop checked")

# ---- line_faults passes the piece's kind on to the drop check, so the RETRY (which reads line_faults)
# judges a caption as a caption. The same pair differs by the flag alone.
check("dropped" in checks.line_faults("전쟁은 2050년에 끝났다. 그러나 그", "The war ended in 2050.", "ko", "en",
                                      bubble=True),
      "line_faults reads a balloon's running-on piece as a drop")
check(not checks.line_faults("전쟁은 2050년에 끝났다. 그러나 그", "The war ended in 2050.", "ko", "en", bubble=False),
      "…and a caption's as none, through the same call the retry makes")

# ---- (a) one sentence cut off every two-sentence worked example: most must be caught (a bound, not every one: a cut of a
# sentence too short to be a line of its own is no loss any measure can tell from a fold)
_CUTS = 0
_MISSED = []
try:
    from transapp import presets as _pr
    for (_s, _d), _p in _pr.PAIRS.items():
        for _k, _a, _b in _p.examples:
            if _k == "sfx":
                continue
            _parts = checks.sentences(checks._pause_folded(_b), _d)
            if len(_parts) < 2:
                continue
            for _cut in ("".join(_parts[1:]), "".join(_parts[:-1])):
                _CUTS += 1
                if not checks.dropped(_a, _cut, _s, _d):
                    _MISSED.append((_s, _d, _a, _cut))
except Exception as _e:       # noqa: BLE001
    _MISSED = _e
check(not isinstance(_MISSED, Exception) and _CUTS >= 300,
      f"the cut set is the worked examples' own sentences ({_CUTS} cuts)")
# before this round 70 of 308 were missed (22.7 %); the rule must stay well under that
check(isinstance(_MISSED, list) and len(_MISSED) <= 60,
      f"a sentence cut off a two-sentence example is caught in most cases ({len(_MISSED) if isinstance(_MISSED, list) else _MISSED}"
      f" missed of {_CUTS})")

# ---- the false-alarm guard: every worked example of every direction (746 lines, 72 directions) is a good line
_P = None
try:
    from transapp import presets as _presets
    _P = [b for (_s, _d), _p in _presets.PAIRS.items() for _k, _a, b in _p.examples if _k != "sfx"
          if checks.dropped(_a, b, _s, _d)]
except Exception as _e:       # noqa: BLE001
    _P = _e
check(_P == [], f"no worked example of the 72 directions is called a drop ({len(_P) if isinstance(_P, list) else _P})")


# ---- the drop check's tail rule, in EVERY direction of `presets.PAIRS`.
# A caption's last segment may be a fragment that runs on into the next piece ("...the war ended in 2050. But the city"),
# and a line that kept the complete sentence before it and left that fragment out has lost nothing this check can see.
# The rule must decide "the line carries the tail" from the line's own length against the TWO lengths it could have,
# both in the target's measure through the direction's yardstick r: without the tail, r x (source em - tail em); with it,
# r x source em. The old rule compared the whole line with the TAIL alone (te >= 0.8 x r x tail), an English constant,
# so a line that kept only its first sentence cleared it in eight of the nine targets and the lost sentence went unseen.
#
# Per pair, with made-up lines built from that pair's own examples (never a real title or line):
#   1. only the FIRST sentence of a two-sentence caption kept                       -> caught
#   2. only the SECOND (a complete sentence, so no run-on is involved) kept          -> caught
#   3. the whole caption carried, in one sentence of the target                     -> not flagged
#   and 1-3 again with the piece read as a balloon.
# The source for 1 and 2 is two COMPLETE example sentences (both ending with a mark), so `run_on` is false and the
# tail rule is not what decides them: this is the shape the old rule missed, and it is what "every direction" means.
from transapp import langs as _lg
_pr = __import__("transapp.presets", fromlist=["PAIRS"]).PAIRS
_tail_n = 0
_tail_bad = []
for (_sl, _dl), _pair in sorted(_pr.items()):
    # two substantial sentences of the target, from one example when it has two, else from two examples (a direction
    # whose lines are all one sentence each still gets its two-sentence source)
    _sent = []
    for _k, _a, _b in _pair.examples:
        if _k == "sfx":
            continue
        for _x in checks.sentences(_b, _dl):
            if checks._substantial(_x, _dl):
                _sent.append(_x)
    # The first should be the longer one, so the pair is not the shape a translator legitimately merges; and the KEPT
    # sentence must carry no comma, dash or pause sitting near the boundary, because a comma there is exactly what the
    # join rule credits as a deliberate merge (a real behaviour this test must not confuse with a loss).
    _INNER = ",，、;；:：—–-…．.。!?！？"
    _clean = [x for x in _sent if not any(c in x[:-1] for c in _INNER)]
    if len(_clean) >= 2:
        _sent = _clean
    _p = _sent[:2]
    if len(_p) < 2:
        continue
    if checks.langs.text_em(_p[1], _dl) > checks.langs.text_em(_p[0], _dl):
        _p = [_p[1], _p[0]]
    _src = _p[0] + (" " if _dl in ("en", "es", "pt", "de", "ru") else "") + _p[1]
    if len(checks.sentences(checks._pause_folded(_src), _dl)) < 2:
        _tail_bad.append((_sl, _dl, f"not a two-sentence source ({_src!r})"))
        continue
    _tail_n += 1
    for _bubble in (False, True):
        _kind = "balloon" if _bubble else "caption"
        if not checks.dropped(_src, _p[0], _dl, _dl, bubble=_bubble):
            _tail_bad.append((_sl, _dl, f"{_kind}: keeping only the first sentence is not caught"))
        if not checks.dropped(_src, _p[1], _dl, _dl, bubble=_bubble):
            _tail_bad.append((_sl, _dl, f"{_kind}: keeping only the second sentence is not caught"))
        if checks.dropped(_src, _p[0] + _p[1], _dl, _dl, bubble=_bubble):
            _tail_bad.append((_sl, _dl, f"{_kind}: the whole caption is flagged"))

check(_tail_n == len(_pr), f"a sentence cut from a caption is caught in every direction ({_tail_n} of {len(_pr)})")
check(_tail_bad == [], f"…and every one of them is caught ({_tail_bad[:4]})")

# ---- the OPEN TAIL itself: a caption whose source ends with a fragment (no end mark at all), and a line that kept only
# the complete sentence BEFORE it. That line is nearer the length the source would have without the tail than the length
# with it, so the tail is not carried and the missing sentence is a loss. This is the shape the old rule got wrong in
# eight of the nine targets: it compared the whole line with the TAIL alone, and a first sentence longer than 0.8 x the
# tail always cleared that bar.
_open_bad = []
_open_n = 0
for (_sl, _dl), _pair in sorted(_pr.items()):
    _full, _sent = [], []
    for _k, _a, _b in _pair.examples:
        if _k == "sfx":
            continue
        for _x in checks.sentences(_b, _dl):
            if checks._substantial(_x, _dl):
                _full.append(_x)                                   # with its end mark: the sentence the line keeps
                _y = _x.rstrip("!?！？‼⁉。｡.．…～~")
                if _y:
                    _sent.append(_y)                               # the same, for cutting a fragment out of
    # two DIFFERENT sentences: a repeated one would make the "fragment" a copy of the sentence it follows
    _seen = set()
    _full = [x for x in _full if not (x in _seen or _seen.add(x))]
    _seen = set()
    _sent = [x for x in _sent if not (x in _seen or _seen.add(x))]
    if len(_full) < 2 or len(_sent) < 2:
        continue
    # the first sentence (WITH its own end mark, so it stays one sentence), then a FRAGMENT after it: the second's words
    # with nothing that ends a sentence, so the source's last segment runs on
    _first = _full[0]
    # the fragment: the second sentence's own words, CUT before any punctuation inside it, so the source's last
    # segment ends in nothing at all
    _words = [w for w in _sent[1].split() if not any(c in w for c in ",，、;；:：—–-…．.。!?！？")]
    if " " in _sent[1]:
        # as many words as `_substantial` needs (2 words and 6 letters in a Latin or Cyrillic language), not more
        _frag = ""
        for _w in _words:
            _frag = (_frag + " " + _w).strip()
            if checks._substantial(_frag, _dl):
                break
    else:
        _frag = "".join(c for c in _sent[1][:6] if c not in ",，、;；:：—–-…．.。!?！？")
    if not _frag or not checks._substantial(_frag, _dl):
        continue
    _src = _first + (" " if " " in _first else "") + _frag
    _ss = checks.sentences(checks._pause_folded(_src), _dl)
    if len(_ss) < 2 or _ss[-1][-1:] in "!?！？‼⁉。｡.．…～~" or not checks._substantial(_ss[-1], _dl):
        continue
    # A line that would hold BOTH sentences is what the join rule credits as a deliberate merge, and that is a real
    # behaviour, not the fault this test is for: skip such a pair rather than call it a miss.
    _both = _lg.text_em(_first, _dl) + _lg.text_em(_ss[-1], _dl)
    _tparts = checks.sentences(checks._pause_folded(_first), _dl)
    _j, _ = checks._joined_at_boundary(_ss, _dl, _tparts, _dl, False)
    if _j:
        continue
    _open_n += 1
    if not checks.dropped(_src, _first, _dl, _dl, bubble=False):
        _open_bad.append((_sl, _dl, "a caption that kept the sentence before an open tail is not caught"))
    if not checks.dropped(_src, _first, _dl, _dl, bubble=True):
        _open_bad.append((_sl, _dl, "…nor as a balloon"))
    # and the whole thing carried is still no drop
    _whole = _first + (" " if " " in _first else "") + _ss[-1]
    if checks.dropped(_src, _whole, _dl, _dl, bubble=False):
        _open_bad.append((_sl, _dl, "a caption carrying its open tail is flagged"))

check(_open_n >= 36, f"the open tail is exercised in most directions ({_open_n} of {len(_pr)})")
check(_open_bad == [], f"an open tail does not hide a lost sentence in any direction ({_open_bad[:4]})")

# ---- unconfirmed: words that stand in one of the two readings only (for tiny lettering). Made-up lines.
for _c, _f, _s, _want, _why in (
        ("", "The oven is hot.", "The oven is hot.", True, "nothing copied"), ("", "...", "...", False, "no letters at all"), ("Bread", "", "Bread", False, "the finder gave no text: the copy is all there is"),
        ("The oven is hot.", "The oven is hot!", "The oven is hot.", False, "the same"), ("Two rolls, please", "The oven is hot.", "Two rolls, please", True, "another text"),
        ("The oven is hot. Bring the flour.", "The oven", "The oven is hot. Bring the flour.", False, "the finder saw less"), ("The oven", "The oven is hot. Bring the flour and the salt.", "The oven is hot. Bring the flour and the salt.", True, "most of the text is not in the copy"),
        ("The oven is hot. Bring", "The oven is hot. Bring the salt.", "The oven is hot. Bring the salt.", False, "a part of it is not"), ("7", "17", "7", False, "one letter the other has too"), ("7", "4", "7", True, "one letter, another one"),
        ("rolls " * 200, "bread " * 200, "rolls " * 200, False, "too long to compare"), ("rolls", "bread " * 200, "bread " * 200, True, "… but a word for a whole page")):
    check(checks.unconfirmed(_c, _f, _s) is _want, f"unconfirmed: {_why} -> {_want}")

# ---- jumbled: the finder's letters in a muddle (columns of a balloon mixed up). Made-up lines.
for _c, _f, _want, _why in (
        ("パンが六時焼けまでたよ取りにて来ね", "パンが焼けたよ\n六時までに\n取りに来てね", True, "a few letters here, a few there"), ("今天的麵賣包都完了請明天早來再", "今天的麵包都賣完了\n請明天早上再來", True, "… in Chinese"),
        ("パンが焼けたよ六時までに取りに来てね", "パンが焼けたよ\n六時までに\n取りに来てね", False, "the same"), ("パンが焼けたよ六時までに取りに来てね", "取りに来てね\n六時までに\nパンが焼けたよ", False, "the finder took the columns from the wrong side"),
        ("パンが焼けたよ六時までに取りに来てね", "六時までにパンが焼けたよ\n取りに来てね", False, "one step back"), ("パンが焼けたよ七時までに取りに来てね", "パソが焼けたょ\n六時まてに\n取リに来てね", False, "letters read otherwise"),
        ("小麦粉がもうないから店は休みだよ", "パンが焼けたよ\n六時までに\n取りに来てね", False, "another text"), ("よたけや", "やけたよ", False, "too short to tell"), ("パンが焼けたよ", "", False, "the finder gave no text"), ("", "パンが焼けたよ", False, "no copy"),
        ("bread the is ready now", "the bread is now ready", False, "a spelled script"), ("パン焼" * 200, "焼パン" * 200, False, "too long to compare")):
    check(checks.jumbled(_c, _f) is _want, f"jumbled: {_why} -> {_want}")

# ---- said_again: what a copy says a second time by a slip, in scripts without spaces. Made-up lines.
for _c, _f, _want, _why in (
        ("麵團放在爐爐等它發起來", "麵團放在爐邊\n等它發起來", "麵團放在爐邊等它發起來", "a character is its neighbour's double"), ("北門市場と南南市場は朝から開いている！", "北門市場と南門市場は\n朝から開いている", "北門市場と南門市場は朝から開いている！", "… in Japanese, the copy's marks stay"),
        ("粉粉倉在河邊", "麵粉倉在河邊", "麵粉倉在河邊", "… the one before it"), ("呼呼", "呼嚕", "呼嚕", "two characters in all"),
        ("你先去烤麵包，我等你。我等你。", "你先去烤麵包，\n我等你。", "你先去烤麵包，我等你。", "the last words twice"), ("窯を見てきて！窯を見てきて！粉は私が運ぶから", "窯を見てきて！\n粉は私が運ぶから", "窯を見てきて！粉は私が運ぶから", "the first words twice"),
        ("媽媽買了麵包", "媽媽買了麵包", "媽媽買了麵包", "a double both saw"), ("媽媽買了麵包", "媽買了麵包", "媽媽買了麵包", "a letter the finder has not seen"), ("パンはいいから粉を運んで", "パンはいしから粉を運んで", "パンはいいから粉を運んで", "kana are often double"),
        ("顔を出して", "顔お出して", "顔を出して", "two kana of one sound are no double"), ("かおをだして", "かおらだして", "かおをだして", "… nor beside another letter"), ("哈哈哈", "哈哈啊", "哈哈哈", "laughter"), ("ぺたぺたぺたぺた", "ぺたぺた", "ぺたぺたぺたぺた", "a sound that goes on"), ("やったあ！やったあ！", "やったあ！", "やったあ！", "… but words twice"), ("いろいろなパンがある", "いろなパンがある", "いろいろなパンがある", "a word of two letters, twice"),
        ("焼けた！焼けた！", "焼けた！\n焼けた！", "焼けた！焼けた！", "twice in both"), ("パンだ、パンだ！", "パンた、パンだ！", "パンだ、パンだ！", "twice in both, one misread"), ("窯だよ！窯だよ！", "窯だよ！\n窯たよ！", "窯だよ！窯だよ！", "… the second one"),
        ("ときどきパンを焼く", "ときパンを焼く", "ときどきパンを焼く", "a word that only sounds double"), ("港港口中午才開門", "爐子今天又壞掉了", "港港口中午才開門", "another text"),
        ("一一號窯", "一二號窯", "一二號窯", "a number"), ("11時に焼ける", "12時に焼ける", "11時に焼ける", "figures"), ("", "麵包", "", "no copy"), ("麵包", "", "麵包", "the finder gave no text"), ("麵麵" * 300, "麵包" * 300, "麵麵" * 300, "too long to compare")):
    check(checks.said_again(_c, _f) == _want, f"said_again: {_why} -> {checks.said_again(_c, _f)!r}"[:200])

# ---- a day's number the copy took for the letter that looks like it goes back; nothing else does
for text, finder, src, want, why in (
        ("Пекарня відкриється з травня. Приходьте!", "Пекарня відкриється\n3 травня. Приходьте!", "uk", "Пекарня відкриється 3 травня. Приходьте!", "a 3"),
        ("Печь новая с ЗО мая.", "Печь новая с 30\nмая.", "ru", "Печь новая с 30 мая.", "a 30, Russian, over two rows"),
        ("Печемо з З травня.", "Печемо з 3 травня.", "uk", "Печемо з 3 травня.", "the word before it stays"),
        ("Печемо з травня.", "Печемо з травня.", "uk", "Печемо з травня.", "the finder read the word, too"),
        ("Печемо з 5 травня.", "Печемо з 3 травня.", "uk", "Печемо з 5 травня.", "another number: the copy"),
        ("Ходімо з нами!", "Ходімо 3 нами!", "uk", "Ходімо з нами!", "no month behind it: the copy"),
        ("Печемо з червня.", "Печемо 3 травня.", "uk", "Печемо з червня.", "another month"),
        ("Ich komme I Mai", "Ich komme 1 Mai", "de", "Ich komme I Mai", "other languages: as before"),
        ("", "3 травня", "uk", "", "an empty copy"), ("з травня", None, "uk", "з травня", "no finder's text")):
    check(checks.day_back(text, finder, src) == want, f"a day's number: {why} ({checks.day_back(text, finder, src)!r})")

# ---- a "not" the finder read and the text has lost: the line gets the mark, whoever is right. Made-up lines.
for text, finder, src, want, why in (
        ("Dùng mở lò bánh!", "Đừng mở\nlò bánh!", "vi", True, "Vietnamese, one letter: do not became use"),
        ("DÙNG MỞ LÒ BÁNH!", "ĐỪNG MỞ LÒ BÁNH!", "vi", True, "... in capitals"),
        ("Đừng mở lò bánh!", "Dùng mở lò bánh!", "vi", False, "... the other way round: the finder misread the word"),
        ("Hãy dùng lò bánh đi!", "Hãy dừng lò bánh đi!", "vi", True, "... stop became use"), ("Hãy đừng mở lò bánh!", "Hãy dừng mở lò bánh!", "vi", False, "... stop became do not: the sense stays"),
        ("Dừng mở lò bánh!", "Đừng mở\nlò bánh!", "vi", True, "... do not became stop"), ("Ngưng lại, bánh cháy!", "Ngừng lại, bánh cháy!", "vi", False, "... stop, in its other spelling"),
        ("窯の火を消して！", "窯の火を\n消さないで！", "ja", True, "Japanese"), ("まだ焼けてません。", "まだ焼けて\nません。", "ja", False, "... in both"),
        ("早く行かなきやパンがなくなる", "早く行かなきゃ\nパンがなくなる", "ja", False, "... a small kana written large"),
        ("오븐을 열지 마세요", "오븐을 열지\n마세요", "ko", False, "Korean, in both"), ("오븐을 열어 보세요", "오븐을 열지\n마세요", "ko", True, "Korean"),
        ("빵이 다 팔렸어", "빵이 안\n팔렸어", "ko", True, "... the short one, a word of its own"), ("인녕하세요, 빵 주세요", "안녕하세요, 빵 주세요", "ko", False, "... hello only begins like it"),
        ("这个面包能吃", "这个面包\n不能吃", "zh-hans", True, "Simplified Chinese"), ("麵包還有了", "麵包還沒有了", "zh-hant", True, "Traditional Chinese"), ("麵包没有了", "麵包沒有了", "zh-hant", False, "... its other form"),
        ("Do open the oven!", "Do not open\nthe oven!", "en", True, "English"), ("You can not bake. I don 't know.", "You cannot bake. I don't know.", "en", False, "... written apart"),
        ("I want to bake.", "I won't bake.", "en", True, "... n't"), ("Nobody bakes here.", "No one bakes here.", "en", False, "... another word for it"),
        ("Der Ofen ist heiß.", "Der Ofen ist nicht heiß.", "de", True, "German"), ("On ouvre le four.", "On n’ouvre pas le four.", "fr", True, "French"), ("Nao abra o forno.", "Não abra o forno.", "pt", False, "Portuguese without the accent"),
        ("Печь горячая.", "Печь не горячая.", "ru", True, "Russian"), ("Піч гаряча.", "Піч не гаряча.", "uk", True, "Ukrainian"), ("Piec jest gorący.", "Piec nie jest gorący.", "pl", True, "Polish"),
        ("Abre el horno.", "Nunca abre el horno.", "es", True, "Spanish"), ("Apro il forno.", "Non apro il forno.", "it", True, "Italian"), ("Buka oven itu!", "Jangan buka oven itu!", "id", True, "Indonesian"), ("Do open it", "", "en", False, "no finder's text"),
        # (the same words, only written otherwise: no mark)
        ("왜 안와?", "왜 안 와?", "ko", False, "a space more or less"), ("방 안에서 기다려", "방 안\n에서 기다려", "ko", False, "... inside, its row ends there"),
        ("방 안에서는 먹어", "방 안에서는 안 먹어", "ko", True, "... inside stays, the not is lost"), ("아닐 거야", "아니 거야", "ko", False, "... its other form"),
        ("Esta noche hay pan.", "Esta no-\nche hay pan.", "es", False, "a word broken at the row's end"), ("Смотри на небо!", "Смотри на не-\nбо!", "ru", False, "... in Russian"),
        ("We can bake.", "We can-\nnot bake.", "en", True, "... a broken word that says not"), ("NOOOO!", "NO OOO!", "en", False, "drawn out"),
        ("Nooo! Do open it!", "No! Don't open it!", "en", True, "... and another not lost"), ("焼けなーい！", "焼けない！", "ja", False, "... in Japanese"),
        ("パンが無い", "パンがない", "ja", False, "in kana and in a sign"), ("無理だ", "理だ", "ja", False, "a not that only the text has"), ("理だよ", "無理だよ", "ja", True, "the sign for it lost"),
        ("There's nothin' here.", "There's nothing here.", "en", False, "spoken"), ("I DON T bake", "I DONT bake", "en", False, "the apostrophe lost"),
        ("On ouvre pas.", "On n'ouvre pas.", "fr", False, "French without its ne"), ("Il mange plus.", "Il ne mange plus.", "fr", True, "... the ne was all there was"),
        ("Je ne mange bas.", "Je ne mange pas.", "fr", True, "... its other half lost"), ("Le no 5 est cuit.", "Le n° 5 est cuit.", "fr", False, "a number"), ("", "Do not open it", "en", False, "no text"), ("a", "no", None, False, "no language")):
    check(checks.lost_not(text, finder, src) is want, f"a lost not: {why} ({text!r} for {finder!r})")
check(set(checks._NOT) | {"ja", "ko", "zh-hans", "zh-hant"} == set(_lg.SRC_LANGS), "every language a project can be read in has its words for not")

# ---- finder_was_right: the app's own reader says exactly what the finder says, the copy something else. Made-up lines.
for _now, _f, _r, _want, _why in (
        ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を消してくる", True, "two of three agree"), ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を消してくろ", False, "the reader has one letter otherwise"),
        ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を見てくる", False, "the reader agrees with the copy"), ("窯の火を見てくる", "窯の火を\n消してくる", "", False, "the reader read nothing"),
        ("窯の火を見てくる", "窯の火を\n消してくる", None, False, "no reader's text"), ("窯の火を見てくる", "", "", False, "the finder gave no text"), ("窯の火を見てくる", "……", "……", False, "marks only"),
        ("窯の火を、消してくる！", "窯の火を\n消してくる", "窯の火を消してくる", False, "the copy has the same letters"), ("パンをたべる", "ハンをたへる", "ハンをたへる", False, "only marks on kana are lost"),
        ("パンをやいた", "ハンをたへた", "ハンをたへた", True, "… more than marks"), ("ケーキの粉", "ケキの箱", "ケーキの箱", False, "the reader has a long sound that the finder lacks"),
        ("チョット待つテ", "チョット\n持って", "チヨツト持つて", True, "small kana are the usual ones"), ("내일 빵을 구울게", "내일 빵을\n나눌게", "내일빵을 나눌게", True, "Korean, spaces aside"),
        ("내일 방을 구울게", "내일 빵을\n구울게", "내일 빵을 구울게", True, "… one letter"), ("她把爐子賣了", "她把爐子\n買了", "她把炉子买了", True, "Traditional and Simplified are one")):
    check(checks.finder_was_right(_now, _f, _r) is _want, f"finder_was_right: {_why} -> {_want}")
# ---- copy_was_right: the finder's letters went back into the copy, and the app's own reader says what the copy says. Made-up lines.
for _now, _c, _f, _r, _want, _why in (
        ("明天天买面包", "明天买面包", "明天天买面包", "明天买面包", True, "a character more, between the others"),
        ("明天天买面包", "明天，买面包！", "明天天买\n面包", "明天买面包。", True, "... marks and breaks do not count"),
        ("明天天买面包", "明天买面包", "明天天买面包", "明天天买面包", False, "the reader says what the finder says"),
        ("明天天买面包", "明天买面包", "明天天买面包", "明天卖面包", False, "the reader says a third thing"),
        ("明天天买面包", "明天买面包", "明天天买面包", "", False, "the reader has nothing"), ("明天天买面包", "明天买面包", "明天天买面包", None, False, "... none"),
        ("明天买面包", "明天买面包", "明天卖面包", "明天买面包", False, "nothing went back: the line says what the copy says"),
        ("パンをたべる", "ハンをたへる", "パンをたべる", "ハンをたへる", False, "only marks on kana differ"),
        ("明天买面包吧", "明天买面包", "明天买面包吧", "明天买面包", False, "a character more at the end: both can have missed it"),
        ("她明天买面包", "明天买面包", "她明天买面包", "明天买面包", False, "... at the beginning"),
        ("她明天天买面包", "明天买面包", "她明天天买面包", "明天买面包", False, "... there and between"),
        ("明天早上就买面包", "明天买面包", "明天早上就卖面包", "明天买面包", False, "words more with another one read otherwise beside them"),
        ("明天天卖面包", "明天买面包", "明天天卖面包", "明天买面包", False, "... a character beside it"),
        ("明天天买面包吗", "明天买面包啊", "明天天买面包吗", "明天买面包啊", True, "a letter read otherwise elsewhere, as many for as many"),
        ("明天买面包", "明天明天买面包", "明天买面包", "明天明天买面包", True, "the copy has more than the finder, and the reader has it too"),
        ("买面包明天", "明天买面包", "买面包明天", "明天买面包", True, "the same letters in another order"),
        ("一" * 400 + "二" + "三" * 400, "一" * 400 + "三" * 400, "一" * 400 + "二" + "三" * 400, "一" * 400 + "三" * 400, False, "too long to compare")):
    check(checks.copy_was_right(_now, _c, _f, _r) is _want, f"copy_was_right: {_why} -> {_want}")
# ---- three_texts: three readings, three texts. Made-up lines.
for _now, _f, _r, _want, _why in (
        ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を貸してくる", True, "each says something else"), ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を消してくる", False, "the reader says what the finder says"),
        ("窯の火を見てくる", "窯の火を\n消してくる", "窯の火を、見てくる。", False, "… what the copy says, its marks aside"), ("窯の火を見てくる", "窯の火を\n見てくる", "窯の火を貸してくる", False, "the two readings agree"),
        ("窯の火を見てくる", "窯の火を\n消してくる", "", False, "the reader read nothing"), ("窯の火を見てくる", "窯の火を\n消してくる", "……", False, "… marks only"), ("窯の火を見てくる", "", "窯の火を貸してくる", False, "the finder gave no text"),
        ("내일 빵을 구울게", "내일 빵을\n나눌게", "내일 방을 나눌게", True, "Korean"), ("她把爐子賣了", "她把爐子\n買了", "她把炉子卖了", False, "Traditional and Simplified are one")):
    check(checks.three_texts(_now, _f, _r) is _want, f"three_texts: {_why} -> {_want}")
# ---- two_against_one: three texts, and where the line and the finder part, the reader has the finder's letters. Made-up lines.
for _now, _f, _r, _want, _why in (
        ("내일 방을 구울게 언니", "내일 빵을\n구울게 언니", "내일빵을 구울개 언니", True, "the reader has the finder's word there, and a slip of its own elsewhere"),
        ("내일 방을 구울게 언니", "내일 빵을\n구울게 언니", "내일 봉을 구울게 언니", False, "... a third word there"),
        ("내일 방을 구울게 언니", "내일 빵을\n구울게 언니", "내일 방을 구울개 언니", False, "... the line's own word"),
        ("내일 방을 구울게 언니", "내일 빵을\n구울게 언니", "내일 빵을 구울게 언니", False, "the reader says all that the finder says: two texts, not three (finder_was_right)"),
        ("내일 빵을 구울게 언니", "내일 빵을\n구울게 언니", "내일 빵을 구울개 언니", False, "the line says what the finder says"),
        ("내일 빵을 구울게 언니", "내일 빵을\n구울게 언", "내일 빵을 구울개 언니", False, "the finder lost the last letter, the other two have it"),
        ("내일 구울게 언니", "내일 빵을\n구울게 언니", "내일 빵을 구울개 언니", True, "a word the line has lost"),
        ("내일 빵을 꼭 구울게 언니", "내일 빵을\n구울게 언니", "내일 빵을 구울개 언니", True, "a word only the line has"),
        ("방을 구울게 언니", "빵을\n구울게 언니", "빵을 구울개 언니", True, "the first letter"),
        ("她把麵包賣了再回家", "她把麵包\n買了再回家", "她把面包买了再回冢", True, "Traditional and Simplified are one"),
        ("내일 방을 구울게", "내일 빵을\n구울게", "", False, "the reader read nothing"), ("내일 방을 구울게", "내일 빵을\n구울게", None, False, "no reader's text"),
        ("방" + "가나" * 500, "빵" + "가나" * 500, "빵" + "가나" * 499, False, "too long to compare")):
    check(checks.two_against_one(_now, _f, _r) is _want, f"two_against_one: {_why} -> {_want}")
check(checks._read_letters("ケーキ") == "けき" and checks._read_letters("ケーキ", long=True) == "けーき", "the long-sound mark counts only where it is asked for")

# ---- doubtful_reading: a piece read twice (the finder, then the translator model, whose text is taken). Made-up lines.
for _a, _f, _want, _why in (
        ("The harbour is closed until noon.", "The harbour is closed until noon.", False, "the same twice"),
        ("The harbour is closed until noon.", "THE HARBOUR IS\nCLOSED UNTIL NOON", False, "case, line breaks and marks say nothing"),
        ("The harbour is closed until noon.", "The harbor is closed until noon.", False, "one letter in thirty"),
        ("The harbour is closed until noon.", "The harbour is", False, "the finder missed the end"),
        ("The harbour is", "The harbour is closed until noon.", True, "the end the finder saw is missing"),
        ("The harbour is closed until noon.", "Our barber was cross at one moon.", True, "two other sentences"),
        ("Cảng đóng cửa đến trưa.", "Cang dong cua den trua", False, "accents say nothing"),
        ("港は昼まで閉まっているよ", "港は昼まで閉まつてゐるヨ", False, "old and small kana say nothing"),
        ("港は昼まで閉まっている", "巷に尽きて明るい夜だ", True, "other characters"),
        ("ねええええええ", "ねーーーー", False, "a drawn-out sound"),
        ("港口中午才開門", "港口中午才开门", False, "Traditional and Simplified forms are one"),
        ("항구는 정오까지 닫혀 있어요", "항구는 정오까지 닫혀 있어요!", False, "a mark more"),
        ("항구는 정오까지 닫혀 있어요", "한 구름 정말 다쳐 이써오", True, "other syllables"),
        ("Hm.", "Ahem", False, "under five letters"),
        ("The harbour is closed.", "", False, "the finder read nothing"),
        ("The harbour is closed.", None, False, "read once only"),
        ("", "The harbour is closed.", True, "nothing taken of a line the finder saw"),
        ("aaaaaaab" * 62, "aaaaac" * 83, True, "the longest text compared"),
        ("aaaaaaab" * 2500, "aaaaac" * 3300, False, "two texts no balloon holds are not compared (it would take hours)"),
        ("The harbour is closed.", "ha" * 2000, True, "a second reading far longer than the text")):
    check(checks.doubtful_reading(_a, _f) is _want, f"doubtful_reading: {_why} -> {_want}")

# ---- nothing_lost: words the finder saw and the copy leaves out whole come back in their place. Made-up lines.
for _c, _f, _parts, _sep, _want, _why in (
        ("心配しないで。手をつないで。", "心配しないで。手をつないで。えっ？ううん。", ("心配しないで。手をつないで。", "えっ？ううん。"), "", "心配しないで。手をつないで。えっ？ううん。", "the second balloon's words"),
        ("心配しないで。手をつないで。", "はい。心配しないで。手をつないで。", ("はい。", "心配しないで。手をつないで。"), "", "はい。心配しないで。手をつないで。", "the first balloon's two letters"),
        ("心配しないで。手をつないで。", "心配しないで。あ。手をつないで。", ("心配しないで。", "あ。", "手をつないで。"), "", "心配しないで。手をつないで。", "one letter is none"),
        ("걱정하지 마. 손을 잡아.", "걱정하지 마. 손을 잡아. 뭐라고? 언제?", ("걱정하지 마. 손을 잡아.", "뭐라고? 언제?"), " ", "걱정하지 마. 손을 잡아. 뭐라고? 언제?", "Korean"),
        ("Hold my hand.", "HOLD MY HAND. WHAT? NO!", ("HOLD MY HAND.", "WHAT? NO!"), " ", "Hold my hand. WHAT? NO!", "English"),
        ("Hold my hand and count to ten.", "HOLD MY HAND AND DO NOT BE AFRAID AND COUNT TO TEN.", (), " ", None, "one block: a long run in the middle"),
        ("The harbour is closed until noon.", "THE HARBOUR IS CLOSED UNTIL NOON", (), " ", "The harbour is closed until noon.", "the same twice"),
        ("Do not reuse", "Do not reproduce", (), " ", "Do not reuse", "half a word is none"),
        ("The harbour is closed until noon.", "Our barber was cross at one moon.", (), " ", "The harbour is closed until noon.", "two other sentences are not mixed"),
        ("先生は学校へ行った", "先生せんせいは学校がっこうへ行った", (), "", "先生は学校へ行った", "small kana that say how a word is read"),
        ("先生は学校へ行った", "せんせい先生は学校へ行った", (), "", "先生は学校へ行った", "…also read before the word"),
        ("先生は学校へ行った", "だからいったのに先生は学校へ行った", (), "", "だからいったのに先生は学校へ行った", "too many kana for that: words"),
        ("心配しないで", "うん心配しないで", ("うん", "心配しないで"), "", "うん心配しないで", "a block of its own before a kanji"),
        ("「心配しないで」", "「うん」「心配しないで」", ("「うん」", "「心配しないで」"), "", "「うん」「心配しないで」", "marks"),
        ("もう帰ろう。", "もう帰ろう。もう帰ろう。", ("もう帰ろう。", "もう帰ろう。"), "", "もう帰ろう。", "a text the finder found twice"),
        ("ははは、まさか", "はははははははははははははははは、まさか", (), "", "ははは、まさか", "one sound over and over"),
        ("まさか", "まさか。はははははは", ("まさか。", "はははははは"), "", "まさか。はははははは", "a laugh in a balloon of its own"),
        ("もう帰るぞ。", "もう帰るぞ。", ("もう帰るぞ。",), "", "もう帰るぞ。", "nothing left out"),
        ("파티 얘기는 못 들었어.", "어젯밤에 어디 있었어? 쇠티 얘기는 못 들었어.", (), " ", "어젯밤에 어디 있었어? 파티 얘기는 못 들었어.", "the letter behind the gap read otherwise: the word stays whole"),
        ("戻ったらドアが開いていた。", "鍵をよこせ、何も聞くな。間ったらドアが開いていた。", (), "", "鍵をよこせ、何も聞くな。戻ったらドアが開いていた。", "... also without spaces"),
        ("昨日の夜はどこにいたの?", "昨日の夜はどこにいたな?鍵をよこせ、何も聞くな。", (), "", "昨日の夜はどこにいたの?鍵をよこせ、何も聞くな。", "... and the letter before the gap"),
        # two or three letters, where the two readings are one text otherwise
        ("Nun, gehen heim.", "Nun, wir gehen heim.", (), " ", "Nun, wir gehen heim.", "few letters: a short word in the middle"),
        ("Shall go home now?", "SHALL WE GO HOME NOW?", (), " ", "Shall WE go home now?", "few letters: … of two letters"),
        ("窓を閉めた。", "誰かが窓を閉めた。", (), "", "誰かが窓を閉めた。", "few letters: at the start"),
        ("暗", "暗くて…", (), "", "暗くて…", "few letters: the end of a word, with the marks behind it"),
        ("暗…", "暗くら…", (), "", "暗…", "few letters: … not the kana that say how it is read"),
        ("We can do.", "WE CAN DO IT.", (), " ", "We can do IT.", "few letters: the last word stands before the end mark"),
        ("もう寒い！", "もう寒いから！", (), "", "もう寒いから！", "few letters: … also without spaces"),
        ("でも…嫌だよ", "でも…嫌だよ…帰れ！", (), "", "でも…嫌だよ…帰れ！", "few letters: a last word behind a pause"),
        ("春がやって。町が明るい。", "春がやって来た。町が明るい。", (), "", "春がやって来た。町が明るい。", "few letters: before a mark in the middle"),
        ("We can do, she said.", "WE CAN DO IT, SHE SAID.", (), " ", "We can do IT, she said.", "few letters: … with spaces"),
        ("彼は「待て」と言う。", "彼は今日「待て」と言う。", (), "", "彼は今日「待て」と言う。", "few letters: … before an opening mark"),
        ("She said \"wait\" twice.", "SHE SAID IT \"WAIT\" TWICE.", (), " ", "She said IT \"wait\" twice.", "few letters: … and before a quotation"),
        ("この犬大もう好き。一匹いい？", "この犬大好き。もう一匹いい？", (), "", "この犬大もう好き。一匹いい？", "few letters: words that only moved"),
        ("The green one decides.", "THE GREEN ONE DECICIDES.", (), " ", "The green one decides.", "few letters: a syllable the finder said twice"),
        ("はい、行く。", "はいはい、行く。", (), "", "はい、行く。", "few letters: a sound said once more"),
        ("うわーー、来た", "うわああ、来た", (), "", "うわーー、来た", "few letters: a sound the copy draws out"),
        ("コラーー待て", "コライッ待て", (), "", "コラーー待て", "few letters: … or writes otherwise"),
        ("窓を閉めて、すぐ寝た。", "誰かが鍵を開けて、また寝た。", (), "", "窓を閉めて、すぐ寝た。", "few letters: two readings that differ elsewhere"),
        ("The harbour is shut until noon.", "THE HARBOUR IS NOT SHUT UNTIL MOON.", (), " ", "The harbour is NOT shut until noon.", "few letters: one letter in twenty may differ"),
        ("The hare is shut until noon.", "THE HARBOUR IS NOT SHUT UNTIL MOON.", (), " ", "The hare is shut until noon.", "few letters: … not more"),
        ("Do not use it", "Do not reuse it", (), " ", "Do not use it", "few letters: half a word is none"),
        ("Hm.", "", (), " ", "Hm.", "the finder read nothing"),
        ("aaaaaaab" * 2500, "aaaaac" * 3300, (), " ", "aaaaaaab" * 2500, "two texts no balloon holds are not compared (it would take hours)"),
        ("...", "HELLO THERE", (), " ", "...", "a copy without letters stays (another rule's)")):
    _got = checks.nothing_lost(_c, _f, _parts, _sep)
    if _want is None:
        check("NOT BE AFRAID" in _got and _got.startswith("Hold my hand") and _got.endswith("count to ten."), f"nothing_lost: {_why} ({_got})")
    else:
        check(_got == _want, f"nothing_lost: {_why} ({_got[:200]})")

check.done()
