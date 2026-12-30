# SPDX-License-Identifier: AGPL-3.0-only
"""The repairs after the translator's reply and the checks behind them: stray Latin letters from the reading
(checks.stray_latin / drop_stray_latin, fault "stray_latin"), glossary names left out of a line (checks.name_faults, a
hard fault with a glossary), names the lines do not agree with (translate.agreeing_names in collect), compound terms kept
out of a page that prints only their head noun (translate.page_glossary), and the preset rules for split sentences and
credits. Made-up text only; no model.
Usage: <python> tests/test_translate_repairs.py"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp import checks, presets, translate  # noqa: E402

check = Check()

# ---- stray Latin letters
S = checks.stray_latin
check(S("집세가... 5만 엔이라고—W", "家賃は…５万円だぞ――Ｗ", "ja", "ko") == ["W"], "a lone letter after a dash (reading slip): found")
check(S("집세가... 5만 엔이라고—!!", "家賃は…５万円だぞ――！！", "ja", "ko") == [], "no Latin: nothing")
check(S("A형 혈액이 필요해", "Ａ型の血がいる", "ja", "ko") == [] and S("Tシャツ買った", "티셔츠 샀어", "ko", "ja") == [],
      "a letter glued to a word is no slip (A형, Tシャツ)")
check(S("100g만 주세요", "１００ｇだけください", "ja", "ko") == [], "a unit glued to digits is no slip")
check(S("플랜 B로 간다", "WE GO WITH PLAN B", "en", "ko") == [], "an English source's own lone letter stays")
check(S("PC 켜 줘", "ＰＣつけて", "ja", "ko") == [], "two capitals: an acronym stays")
check(S("미스터 X가 왔다", "ミスターＸが来た", "ja", "ko") == [] and S("미스터 X 등장", "ミスターＸ登場", "ja", "ko") == [],
      "a letter the source prints as part of a word stays")
check(S("그래 ic", "そうだ", "ja", "ko") == ["ic"], "two lower-case letters that are no word: found")
check(S("そうなの ｗ", "그렇구나 ㅋㅋ", "ko", "ja") == [], "ｗ (laughing) in a Japanese line stays")
check(S("Is that you, W?", "お前か、Ｗ？", "ja", "en") == [], "English lines are not checked")
D = checks.drop_stray_latin
check(D("집세가... 5만 엔이라고—W", "家賃は…５万円だぞ――Ｗ", "ja", "ko") == "집세가... 5만 엔이라고—", "the slip is dropped")
check(D("정말 c 대단해 c!", "ほんと…すごい！", "ja", "ko") == "정말 대단해!", "spaces tidied after the drop")
check(D("플랜 B로 간다", "WE GO WITH PLAN B", "en", "ko") == "플랜 B로 간다", "nothing to drop: unchanged")
# a letter that a sign joins to more is part of a name (a plane, a music style, a call for help): it stays
for src, tr, sl, dl in (("F-15J戦闘機だ", "F-15J 전투기다", "ja", "ko"), ("Ｆ－１５Ｊだ", "F-15J다", "ja", "ko"), ("Ｃ−１輸送機", "C-1 수송기", "ja", "ko"),
                        ("F-15J 전투기다", "F-15J戦闘機だ", "ko", "ja"), ("B-2 폭격기", "Ｂ－２爆撃機", "ko", "ja"), ("F-15J戦闘機だ", "F‑15J战斗机", "ja", "zh-hans"),
                        ("F-15J戦闘機だ", "F 15J 전투기다", "ja", "ko"), ("K-팝 좋아해", "K-POPが好き", "ko", "ja"), ("케이팝 좋아해", "K-POPが好き", "ko", "ja"),
                        ("K-ポップが好き", "K-팝이 좋아", "ja", "ko"), ("Ｓ．Ｏ．Ｓだ！", "S.O.S다!", "ja", "ko"), ("Q&A 시간", "Q&Aの時間", "ko", "ja"),
                        ("A/S 센터", "A/Sセンター", "ko", "ja"), ("A+ 받았어", "A+もらった", "ko", "ja"), ("L'Etoileへ行こう", "L'Etoile에 가자", "ja", "ko")):
    check(D(tr, src, sl, dl) == tr, f"a letter joined to more of a name stays ({sl} > {dl}: {tr})")
for src, tr, sl, dl, want in (("５万円だぞ-Ｗ", "5만 엔이라고-W", "ja", "ko", "5만 엔이라고-"), ("行くぞ－－Ｗ", "간다--W", "ja", "ko", "간다--"),
                              ("Ｗ――行くぞ", "W—간다", "ja", "ko", "—간다"), ("진짜야-X", "本当だ-X", "ko", "ja", "本当だ-"), ("そうだ。Ｗ", "그래. W", "ja", "ko", "그래.")):
    check(D(tr, src, sl, dl) == want, f"a letter behind a word's dash or full stop is still a slip ({sl} > {dl}: {tr})")
# a letter the source prints alone on purpose: brackets of its own, before a colon or a sharp, an initial
for src, tr, sl, dl in (("「Ｘ」だ", "'X'다", "ja", "ko"), ("(A)로 가", "（A）へ行け", "ko", "ja"), ("Ｑ：名前は？", "Q: 이름은?", "ja", "ko"),
                        ("C#으로 쳐", "C#で弾け", "ko", "ja"), ("J. 스미스다", "J.スミスだ", "ko", "ja"), ("J. 스미스다", "J·史密斯", "ko", "zh-hans"),
                        ("Ｊ．スミスだ", "J. 스미스다", "ja", "ko"), ("J. K. 롤리다", "J. K. ローリだ", "ko", "ja")):
    check(D(tr, src, sl, dl) == tr, f"a letter the source prints alone on purpose stays ({sl} > {dl}: {tr})")
for src, tr, want in (("「行くぞ――Ｗ」", "「간다—W」", "「간다—」"), ("「Ｗ――行くぞ」", "「W—간다」", "「—간다」"), ("行くぞ！（Ｗ", "간다! (W", "간다! (")):
    check(D(tr, src, "ja", "ko") == want, f"beside one bracket only it is still a slip ({tr})")
check(D("K-POPが好き K", "케이팝 좋아해", "ko", "ja") == "K-POPが好き", "the slip goes, the same letter in a name stays")
check("stray_latin" not in checks.line_faults("F-15J戦闘機だ", "F-15J 전투기다", "ja", "ko"), "such a name is no fault: nothing is asked again")
f = checks.line_faults("家賃は…５万円だぞ――Ｗ", "집세가... 5만 엔이라고—W", "ja", "ko")
check("stray_latin" in f and "stray_latin" in checks.hard(f), "stray_latin is a hard fault (asked again)")

# ---- names left out of a line
g = {"竹之進": "Takenoshin", "US": "America", "それはね": "That is"}
N = checks.name_faults
check(N("おーい まってよ 竹ご進 竹之進", "Hey, wait up!", g, "ja") == ["name:竹之進"], "a name printed but left out: found")
check(N("おーい まってよ 竹之進", "Hey, wait up, Takenoshin!", g, "ja") == [], "the name kept: nothing")
check(N("LET US GO", "가자", {"US": "미국"}, "en") == [], "an entry that breaks the glossary rule holds no line")
check(N("RUSSIA IS FAR", "러시아는 멀다", {"US": "미국", "Ike": "아이크"}, "en") == [], "a Latin name counts only as a whole word")
f = checks.line_faults("おーい まってよ 竹之進", "Hey, wait up!", "ja", "en", glossary=g)
check("name:竹之進" in f and checks.hard(f) == ["name:竹之進"], "with a glossary a left-out name is a hard fault")
check(not any(x.startswith("name:") for x in checks.line_faults("おーい まってよ 竹之進", "Hey, wait up!", "ja", "en")),
      "without a glossary no name check")

# ---- names the lines agree with
units = [{"id": 1, "kind": "text", "bubble": 0, "src": "竹之進 どこだ"}, {"id": 2, "kind": "text", "bubble": 1, "src": "竹之進！"},
         {"id": 3, "kind": "text", "bubble": 2, "src": "東西大学の山田です"}]
col = translate.collect({"lines": [{"id": 1, "text": "Where's Takenoshin?"}, {"id": 2, "text": "Hanano!"},
                                   {"id": 3, "text": "I'm Yamada from Tozai University."}],
                         "names": [{"src": "竹之進", "tr": "Takenoshin"}, {"src": "東西大", "tr": "Tozai Univ."}]},
                        units, {"src": "ja", "dst": "en"})
check(col["names"] == {"竹之進": "Takenoshin"},
      f"collect: a name its own lines use is kept (one of two is enough); one no line uses is dropped ({col['names']})")
k_units = [{"id": 1, "kind": "text", "bubble": 0, "src": "청소비 아끼는 법"}]
earlier = [("이번 달 청소비가 꽤 올랐어", "Our cleaning fee went up this month"),
           ("청소비 고지서", "Cleaning fee bill"), ("공동 청소비", "Shared Fee")]
col = translate.collect({"lines": [{"id": 1, "text": "How to save on the Shared Fee"}],
                         "names": [{"src": "청소비", "tr": "Shared Fee"}]}, k_units, {"src": "ko", "dst": "en"}, earlier)
check(col["names"] == {}, "collect: a term the earlier pages mostly rendered otherwise is dropped")
col = translate.collect({"lines": [{"id": 1, "text": "How to save on the cleaning fee"}],
                         "names": [{"src": "청소비", "tr": "cleaning fee"}]}, k_units, {"src": "ko", "dst": "en"}, earlier)
check(col["names"] == {"청소비": "cleaning fee"}, "collect: a term the earlier pages agree with is kept")
col = translate.collect({"lines": [{"id": 1, "text": "집세가... 5만 엔이라고—W"}], "names": []},
                        [{"id": 1, "kind": "text", "bubble": 0, "src": "家賃は…５万円だぞ――Ｗ"}], {"src": "ja", "dst": "ko"})
check(col["units"]["1"]["tr"] == "집세가... 5만 엔이라고—", "collect drops a stray Latin letter")
col = translate.collect({"lines": [{"id": 1, "text": "C-1 수송기와 F-15J다"}], "names": []},
                        [{"id": 1, "kind": "text", "bubble": 0, "src": "Ｃ－１輸送機とF-15Jだ"}], {"src": "ja", "dst": "ko"})
check(col["units"]["1"]["tr"] == "C-1 수송기와 F-15J다", "collect keeps the letter of a name with a hyphen")

# ---- compound terms and the page glossary
gl = {"공동청소비": "Shared Fee", "김하나": "Kim Ha-na", "냥냥이": "Nyangnyang"}
rnd = random.Random(429)
bad = 0
for _ in range(4000):   # the quick look for a name with one letter different gives the plain one's answer
    text, name = ("".join(rnd.choice("あいう") for _ in range(k)) for k in (rnd.randrange(0, 30), rnd.randrange(1, 9)))
    plain = len(name) >= 3 and any(sum(x != y for x, y in zip(name, text[i:i + len(name)])) <= 1 for i in range(len(text) - len(name) + 1))
    bad += translate._near_copy(name, text) != plain
check(not bad, f"_near_copy: a spelling with at most one letter different, wherever it stands ({bad} of 4000 differ)")
t0 = time.perf_counter()
many = {"あ" * 10 + chr(0x4e00 + i) + "山": "x" for i in range(1000)}
got = translate.page_glossary(many, [{"id": 1, "src": "あ" * 5000}], "ja")
check(time.perf_counter() - t0 < 5 and not got, f"page_glossary: 1,000 names on a page of 5,000 letters take no time ({time.perf_counter() - t0:.1f} s, {len(got)} go along)")
pg = translate.page_glossary(gl, [{"id": 1, "src": "청소비 아끼는 법"}, {"id": 2, "src": "냥냥은 어디 갔지?"}], "ko")
check("공동청소비" not in pg and "김하나" in pg and "냥냥이" in pg,
      f"page glossary: a compound whose head noun alone is printed stays out; a name one letter off goes along ({pg})")
check(translate.page_glossary(gl, [{"id": 1, "src": "공동 청소비 안내"}], "ko") == gl, "a compound printed whole goes along")
check(translate.page_glossary({"東西大学": "Tozai University"}, [{"id": 1, "src": "大学に行く"}], "ja") == {},
      "ja: 東西大学 stays out of a page that prints 大学 alone")
check(translate.page_glossary({"Sheridan Company": "셰리던 사"}, [{"id": 1, "src": "THE COMPANY"}], "en") == {"Sheridan Company": "셰리던 사"},
      "en: every entry goes along")
ut = translate.user_text([{"id": 1, "kind": "text", "bubble": 0, "src": "청소비 아끼는 법"}], "ko", "en", gl)
check("공동청소비" not in ut and "김하나 = Kim Ha-na" in ut, "user_text sends the page glossary")

# ---- a piece's sentence carried on into the next piece (counted as misplaced: the page is asked again)
sp_units = [{"id": 1, "src": "좋아! 그럼 비 오기 전에 빨리 집에 가자!!"}, {"id": 2, "src": "출발"}, {"id": 3, "src": "와~!!"}]
spill = [{"id": 1, "text": "Okay! Then let's hurry home"}, {"id": 2, "text": "before it rains!!"}, {"id": 3, "text": "Yay!!"}]
check(translate.spilled(spill, sp_units) == {1: 2} and translate.misplaced(spill, sp_units) == {1: 2},
      "a line that runs on open while its piece ends with !!: spilled into the next id")
good = [{"id": 1, "text": "Okay! Then let's hurry home before it rains!!"}, {"id": 2, "text": "Let's go"}, {"id": 3, "text": "Yay!!"}]
check(translate.spilled(good, sp_units) == {} and translate.misplaced(good, sp_units) == {}, "whole lines: nothing")
check(translate.spilled([{"id": 1, "text": "Okay! Then let's hurry home..."}], sp_units) == {1: 2},
      "a trailing … where the piece ends with !!: spilled")
open_src = [{"id": 1, "src": "밤마다 이웃들에게"}, {"id": 2, "src": "잠 못 들게 하는 행위"}]
check(translate.spilled([{"id": 1, "text": "Late every night, keeping the neighbours"}], open_src) == {},
      "a piece that stops mid-sentence may end open")
check(translate.spilled([{"id": 3, "text": "Yay"}], sp_units) == {}, "the last piece has no next id: not judged")
check(translate.realign({"lines": [dict(x) for x in spill]}, sp_units) == 0, "a spill is not a swap: realign moves nothing")

# ---- the translation begun under "start"
T = translate.translated_start
check(T("Why didn't you", "call me back?", "ko", "en", "왜 전화 안 했어?") == "Why didn't you", "a translated start is found")
check(T("왜 전화", "Why didn't you call me back?", "ko", "en", "왜 전화 안 했어?") == "", "a copied start: nothing")
check(T("Why didn't you", "Why didn't you call?", "ko", "en", "왜 전화 안 했어?") == "", "a start already in the text: nothing")
check(T("OK", "Okay!", "ko", "en", "OK!") == "" and T("どうして", "来ないの？", "ja", "ja") == "", "a start that opens the piece; one script")
check(T("なぜ", "来ないの？", "ko", "ja", "왜 안 와?") == "なぜ" and T("왜", "안 와?", "ja", "ko", "なぜ来ないの？") == "왜",
      "ko<->ja: a start in the target script is found")
late = translate.collect({"lines": [{"id": 1, "text": "call me back?", "start": "Why didn't you"}], "names": []},
                         [{"id": 1, "kind": "text", "bubble": 1, "src": "왜 전화 안 했어?"}], {"src": "ko", "dst": "en"})
check(late["units"]["1"]["tr"] == "call me back?", f"words written after the translation are never its beginning ({late['units']['1']})")
col = translate.collect({"lines": [{"id": 1, "start": "Why didn't you", "text": "call me back?"}], "names": []},
                        [{"id": 1, "kind": "text", "bubble": 0, "src": "왜 전화 안 했어?"}], {"src": "ko", "dst": "en"})
check(col["units"]["1"]["tr"] == "Why didn't you call me back?", "collect joins a translated start to its text")

# ---- glossary: a Hangul name with two words run together
check("joined" in checks.glossary_faults("Mary Ann Brown", "메리 앤브라운", "en"), "en name in Hangul with words run together")
check(checks.glossary_faults("Mary Ann Brown", "메리 앤 브라운", "en") == [] and
      checks.glossary_faults("NATIONAL SPACE OFFICE", "국가우주국", "en") == [], "word for word, or one Korean term: passes")
check("beat them to the moon" in translate.system_prompt("en", "ja") and "keeps the action" in translate.system_prompt("en", "ko"),
      "en sources: 'beat X to Y' and action compounds in the hint")

# ---- kana notes: longest words first, a word inside a longer one found there is left out
wn = translate.word_notes("ほら、ふうせんをはなすなよ", "ja")
check(wn.startswith("はなす:") and "はな:" not in wn, f"word_notes: はなす, not はな inside it ({wn})")

# ---- preset rules
for s, d in (("ko", "en"), ("ko", "ja"), ("ja", "ko"), ("ja", "en"), ("en", "ko"), ("en", "ja")):
    sp = translate.system_prompt(s, d)
    check("ends its own sentence" in sp and "credit line" in sp, f"{s}->{d}: split-sentence and credit rules in the prompt")
check("every noun of a label" in translate.system_prompt("ko", "en") and "금지" in translate.system_prompt("ko", "ja"),
      "ko sources: labels keep every noun; bans read")
check("Every clause of a kana line" in translate.system_prompt("ja", "ko")
      and "Every clause of a kana line" in translate.system_prompt("ja", "en"), "ja sources: kana-only rule for both targets")
check("Keep every part of a piece" in translate.system_prompt("ja", "ko"), "ja->ko keeps every part of a piece, as ja->en")
check("name nobody wrongly" in translate.system_prompt("ja", "en") and "Set phrases and idioms" in translate.system_prompt("ja", "en"),
      "ja->en: no default I; idioms by meaning")
ex = [e for e in presets.PAIRS[("ko", "en")].examples]
check(all(e[2].rstrip()[-1] in "!?." for e in ex if e[0] == "bubble"),
      "ko->en examples: every speech line ends its own sentence (no line runs on into the next piece)")
check("stray Latin" in translate.RETRY_HEAD and "without a name" in translate.RETRY_HEAD,
      "the retry head names the new reasons")
check.done()
