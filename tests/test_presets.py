# SPDX-License-Identifier: AGPL-3.0-only
"""presets.py (rules + examples per direction, polish) and checks.py (plain checks of a translated line). No model.
Usage: <python> tests/test_presets.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp import checks, langs, presets, translate  # noqa: E402

check = Check()

# ---- every direction has a preset; its examples are in the request's own form and clean by the app's own checks
# A pair preset (its own rules and examples) is hand-written per direction; the six last languages have none, as targets
# (the plan's decision, "The plan does not touch PAIRS") nor as sources (2026-12-17, the same rule): those directions fall
# back to the plain prompt — the target's own rules and the source's hint are still sent, only the pair-specific rules and
# the examples are not. The fallback is pinned here so it stays a counted, deliberate fact: every preset is a real
# direction, and the directions without one are exactly those into or out of the six.
SIX = ("fr", "id", "it", "pl", "uk", "vi")
FALLBACK = {(s, d) for s, d in langs.pairs() if d in SIX or s in SIX}
check(set(presets.PAIRS) <= set(langs.pairs()), "every hand-tuned preset is a direction the app offers")
check(set(langs.pairs()) - set(presets.PAIRS) == FALLBACK and len(FALLBACK) == 138,
      f"the {len(FALLBACK)} directions without their own preset are exactly those into or out of the six last languages")
check(len(presets.PAIRS) == 72, f"the {len(presets.PAIRS)} hand-tuned directions stay as they were")
check(presets.pair("ja", "fr") is None and presets.pair("ja", "ko") is not None,
      "an untuned direction returns no preset (the caller's fallback), a tuned one returns its own")
check(all(presets.pair(s, d).rules and p.examples for s, d in presets.PAIRS
          for p in [presets.PAIRS[(s, d)]]), "every tuned direction has rules and examples")
check(all(langs.target(d).rules and langs.target(d).rules.strip() for _s, d in FALLBACK),
      "a direction with no preset still has its target's own rules (the plain prompt)")
for (src, dst), p in presets.PAIRS.items():
    bad = []
    for kind, a, b in p.examples:
        f = checks.line_faults(a, presets.polish(b, dst), src, dst)
        if f or presets.polish(b, dst) != b or kind not in ("bubble", "caption", "sfx"):
            bad.append((a, b, f, presets.polish(b, dst)))
    check(not bad, f"{src}->{dst}: the examples pass the line checks and are already polished ({bad})")
    check(len({e[0] for e in p.examples}) >= 3 and any(e[0] == "sfx" for e in p.examples) and any(e[0] == "caption" for e in p.examples),
          f"{src}->{dst}: examples for a bubble, a caption and a sound effect")
    part = presets.prompt_part(src, dst)
    lines = [ln for ln in part.splitlines() if " -> {" in ln]
    ok = True
    for ln in lines:
        a, b = ln.split(" -> ", 1)
        ja, jb = json.loads(a), json.loads(b)
        ok = ok and set(ja) == {"id", "kind", "text"} and list(jb) == ["id", "text", "start"] and ja["id"] == jb["id"] \
            and jb["start"] and ja["text"].startswith(jb["start"])
    check(ok and len(lines) == len(p.examples), f"{src}->{dst}: each example is a piece -> a reply line in JSON (id, text, start)")
    sp = translate.system_prompt(src, dst, {})
    check(part in sp and sp.rstrip().endswith("Reply with JSON only."), f"{src}->{dst}: the preset is part of the system prompt")
check("Mr." not in presets.prompt_part("ko", "en", "keep").split("Examples")[1], "keep honorifics: no example contradicts it")
check(presets.prompt_part("xx", "ko") == "", "an unknown pair adds nothing")
# every new direction: a preset of 8 to 14 made-up examples that are in the target's language and in its script
NEW = ("es", "pt", "de", "ru", "zh-hans", "zh-hant")
for (src, dst), p in presets.PAIRS.items():
    if dst not in NEW:
        continue
    check(8 <= len(p.examples) <= 14, f"{src}->{dst}: {len(p.examples)} examples (8 to 14)")
    T = langs.TARGETS[dst]
    bad = [b for _k, _a, b in p.examples
           if not checks.own_count(checks.counts(b), T.script) or checks.own_count(checks.counts(b), T.script) !=
           sum(1 for c in b if c.isalpha() and not c.isascii() or (T.script == "latin" and c.isascii() and c.isalpha()))]
    check(not bad, f"{src}->{dst}: every example is written in the target's own script ({bad})")
    check(p.longer > 0 and (p.longer <= 1.3 if T.script == "han" else p.longer >= 1.0),
          f"{src}->{dst}: the length factor suits the language ({p.longer})")
check(presets.start_of("えっ、ほんとに？", "ja") == "えっ、ほ" and presets.start_of("I CAN FEEL IT", "en") == "I CAN"
      and presets.start_of("GOOD MORNING", "en") == "GOOD" and presets.start_of("웃기지 마!!", "ko") == "웃기지"
      and presets.start_of("", "en") == "", "start_of: four Japanese characters, the first word (two after a short one)")
common = " ".join(presets.COMMON)
check("Keep each piece's own words" in common and "none moved to another id" in common
      and "reads naturally at that place" not in common, "the run-on rule keeps each piece's words in its own id")
check("never add, complete or change a digit" in common and "\" | \"" in common, "no invented digits, no join marks")
check("2.8 times" in presets.prompt_part("ja", "en") and "no more characters" in presets.prompt_part("en", "ja"), "the length rule per direction")

# ---- polish
P = presets.polish
# ---- the six new targets' own marks
check(P('"Bonjour" dit-il.', "fr") == "« Bonjour » dit-il.", "fr: quotes -> « » with the French space inside")
check(P("«Bonjour» dit-il.", "fr") == "« Bonjour » dit-il.", "fr: the spacing is fixed on a « » pair the model wrote")
check(P('"Cześć" powiedział.', "pl") == "„Cześć” powiedział.", "pl: quotes -> „ ” (low-9 opening)")
check(P('"Привіт" сказав він.', "uk") == "«Привіт» сказав він.", "uk: quotes -> « », never the Russian „ “ outer pair")
check(P("Bonjour !Ça va ?", "fr") == "Bonjour ! Ça va ?", "fr: a word after ! or ? gets its space")
check(P("Cześć!Idziemy", "pl") == "Cześć! Idziemy", "pl: a word after ! gets its space")
check(P("Ти!Йди", "uk") == "Ти! Йди", "uk: a word after ! gets its space")
# Vietnamese is stored in NFC: a decomposed answer is composed, so the marks are the codepoints the font holds
import unicodedata  # noqa: E402
_NFD = unicodedata.normalize("NFD", "Tiếng Việt phở Đà Nẵng")
check(_NFD != unicodedata.normalize("NFC", _NFD) and P(_NFD, "vi") == "Tiếng Việt phở Đà Nẵng"
      and unicodedata.normalize("NFC", P(_NFD, "vi")) == P(_NFD, "vi"), "vi: the line is composed to NFC")
check(P("Tiếng Việt phở", "vi") == "Tiếng Việt phở", "vi: an NFC line is left as it is")
check(P("배고파 보이네, 민준……", "ko") == "배고파 보이네, 민준...", "ko: …… -> ...")
check(P("동네 도서관 봉사 첫날… 책 정리가 쉽지 않네…", "ko") == "동네 도서관 봉사 첫날... 책 정리가 쉽지 않네...", "ko: … -> ...")
check(P("뭐라고！？ 그럴 리가。", "ko") == "뭐라고!? 그럴 리가.", "ko: full-width marks and 。 -> half-width")
check(P("「안녕」이라고 했어", "ko") == "\"안녕\"이라고 했어", "ko: 「」 -> quotes")
check(P("용돈이 무려…… ５만 ２천 원――", "ko") == "용돈이 무려... 5만 2천 원—", "ko: full-width digits, ―― -> —")
check(P("부우우ー", "ko") == "부우우~" and P("기다려〜", "ko") == "기다려~", "ko: ー / 〜 after Hangul -> ~")
check(P("……", "ko") == "......" and P("…", "ko") == "..." and P(". . .", "ko") == "...", "ko: a silent bubble keeps its dots (3 to 6)")
check(P("…!?", "ko") == "...!?", "ko: dots with marks")
check(P("W-wait…what?", "en") == "W-wait... what?" and P("No way……", "en") == "No way...", "en: ... and a space before the next word")
check(P("The U.S. and the U.S.S.R. had rockets.", "en") == "The U.S. and the U.S.S.R. had rockets.", "en: single dots are left alone")
check(P("What ?!", "en") == "What?!", "en: no space before marks")
check(P("えっ、ほんと? じゃあ明日また来るね!", "ja") == "えっ、ほんと？じゃあ明日また来るね！", "ja: ? ! full-width, no space between sentences")
check(P("何かがおかしい...感じるんだ.", "ja") == "何かがおかしい…感じるんだ。" and P("三年後......", "ja") == "三年後……"
      and P("えっ……", "ja") == "えっ……", "ja: ... -> …, a long pause stays ……, a final . -> 。")
check(P("そうだ, 行こう~", "ja") == "そうだ、行こう〜", "ja: , -> 、 and ~ -> 〜")
check(P("１９８０年のＢＢＣ", "ja") == "１９８０年のＢＢＣ" and P("3.5倍", "ja") == "3.5倍", "ja: digits and a decimal point stay")
check(P("", "ko") == "" and P("  안녕  ", "ko") == "안녕", "empty and padded lines")
check(P("*Munch*", "en") == "Munch" and P("**안 돼!**", "ko") == "안 돼!" and P("5 * 3", "en") == "5 * 3", "chat-style asterisks go, a lone * stays")
check(P("Well then, Kenta-kun.", "en") == "Well then, Kenta." and P("Min-su-ssi, wait!", "en") == "Min-su, wait!"
      and P("Well then, Kenta-kun.", "en", "keep") == "Well then, Kenta-kun." and P("A well-kun idea, san-in-law", "en") == "A well-kun idea, san-in-law"
      and P("Tanaka-sensei is here", "en") == "Tanaka-sensei is here", "en: a suffix of address left on a name goes when honorifics are dropped")
check(P("I'm proud of you~", "en") == "I'm proud of you" and P("Oh~! Hi~~", "en") == "Oh! Hi" and P("5 ~ 7", "en") == "5 ~ 7"
      and P("기다리고 있다구~", "ko") == "기다리고 있다구~", "en: a playful ~ after a word goes (Korean keeps it)")
# a drawn-out ~ between two sentences leaves its pause; inside a sentence and at a line's end it goes as ever
for lang, said, want in (("en", "So warm~ Did you bake it?", "So warm... Did you bake it?"), ("en", "Uncle Ben~~The kettle sings.", "Uncle Ben... The kettle sings."),
                         ("ru", "Булочка~ Ты её испекла?", "Булочка... Ты её испекла?"), ("es", "Qué rico~ ¿Es de miel?", "Qué rico... ¿Es de miel?"),
                         ("fr", "Ça sent bon~ « Miel » ?", "Ça sent bon... « Miel » ?"), ("de", "Wie warm~ \"Honig\"?", "Wie warm... \"Honig\"?"),
                         ("en", "So~ warm and so~ sweet~", "So warm and so sweet"), ("en", "Warm!~ Did you bake it?", "Warm! Did you bake it?"),
                         ("en", "So warm~\nDid you bake it?", "So warm\nDid you bake it?"), ("ko", "따뜻해~ TV 볼래?", "따뜻해~ TV 볼래?"), ("en", "Open 5~7 Mondays", "Open 5~7 Mondays"),
                         ("en", "Open Mon~Fri, 10 AM~5 PM", "Open Mon–Fri, 10 AM–5 PM"), ("en", "10 a.m.~5 p.m.", "10 a.m.–5 p.m."), ("ru", "Пн~Пт", "Пн–Пт"), ("de", "2kg~3kg Mehl", "2kg–3kg Mehl"),
                         ("en", "La la~la", "La lala"), ("en", "SO~ WARM AND SO~ SWEET", "SO WARM AND SO SWEET"), ("ko", "10시~5시", "10시~5시")):
    check(P(said, lang) == want, f"{lang}: {said!r} -> {P(said, lang)!r}")
check(P("「やあ、先生！」", "ja") == "やあ、先生！" and P("「はい」と「いいえ」", "ja") == "「はい」と「いいえ」"
      and P("『タイトル』を読んだ", "ja") == "『タイトル』を読んだ", "ja: a whole line in quote brackets loses them, inner quotes stay")
check(P("「Hey, teacher!」", "en") == "Hey, teacher!" and P("「안녕!」", "ko") == "안녕!" and P("「да」", "ru") == "да"
      and P("「走吧」", "zh-hans") == "走吧", "every target strips a line that is one bracketed phrase (a balloon is the quote)")
check(P("「He said 「hi」 to me」", "en") == '"He said "hi" to me"',
      "a Latin line's inner brackets come over too (every 「 gets its half-width quote)")

# ---- polish, the new scripts
check(P("「やあ」って言った", "es") == "\"やあ\"って言った", "es: the Japanese quote brackets become quotes in a Latin line")
check(P("¿QUE TAL? ¡BIEN!", "es") == "¿QUE TAL? ¡BIEN!", "es: the opening ¿ ¡ stay where the translator put them")
check(P("¿Que tal", "es") == "¿Que tal" and P("Qué tal?", "es") == "Qué tal?", "es: the code adds no opening marks itself")
check(P("你好， 世界 ！", "zh-hans") == "你好，世界！", "zh-hans: a space before a full-width mark, or between characters, goes")
check(P("他说: \"明天见\"", "zh-hans") == "他说： “明天见”", "zh-hans: straight quotes -> “ ”, the colon full-width")
check(P("他說: \"明天見\"", "zh-hant") == "他說： 「明天見」", "zh-hant: straight quotes -> 「 」")
check(P("我饿了...", "zh-hans") == "我饿了……" and P("好吧... 走吧", "zh-hans") == "好吧……走吧"
      and P("三年后......", "zh-hans") == "三年后……", "zh-hans: every pause -> …… (two characters, GB/T 15834)")
# #3: zh-hant kept its 「」 and never ate the quoted words (the plain-string "\1" wrote U+0001 once)
check(P("他說：「走吧」", "zh-hant") == "他說：「走吧」" and P("他說「走吧」就走了", "zh-hant") == "他說「走吧」就走了",
      "zh-hant: a quoted phrase inside the line survives, in 「」")
check(P("他說：“走吧”", "zh-hant") == "他說：「走吧」" and P("他說：‘走吧’", "zh-hant") == "他說：『走吧』",
      "zh-hant: the mainland curly quotes come over to 「」 / 『』")
check(P("他说「走吧」就走了", "zh-hans") == "他说“走吧”就走了" and P("他说『好吧』", "zh-hans") == "他说‘好吧’",
      "zh-hans: corner brackets come over to “ ” / ‘ ’")
check("\x01" not in P("他說：「走吧」", "zh-hant") and "\x01" not in P("他說「走吧」就走了", "zh-hant"),
      "no control character in a zh-hant line (the “\\1” bug)")
check(P("真的?", "zh-hans") == "真的？" and P("太好了!", "zh-hans") == "太好了！", "zh-hans: ! ? -> ！ ？")
check(P("1,000元", "zh-hans") == "1,000元", "zh-hans: the thousands comma of a number stays")
check(P("Привет, как дела?", "ru") == "Привет, как дела?" and P("「да」", "ru") == "да"
      and P("Он сказал «да» и ушёл", "ru") == "Он сказал «да» и ушёл",
      "ru: a whole bracketed line loses its brackets (a balloon is the quote); quotes inside stay « »")
check(P('Он сказал "да" и ушёл', "ru") == "Он сказал «да» и ушёл", "ru: straight quotes become « »")
check(P("Привет！Как дела？", "ru") == "Привет! Как дела?", "ru: the full-width marks of a Japanese source go")
# ---- N3: English is the base's output, byte for byte — the four cases the re-check found, plus the classes they came from
check(P("Wait...Émile", "en") == "Wait...Émile" and P("Hm...日本", "en") == "Hm...日本"
      and P("café~", "en") == "café~" and P("Señor-san?", "en") == "Señor-san?",
      "en: the base's own '...' and '~' classes and its own suffix-name class (N3)")
check(P("Wait...Émile", "es") == "Wait... Émile" and P("café~", "es") == "café" and P("Señor-san?", "es") == "Señor?",
      "es: the wider classes belong to the new targets (a space before an accented word, the accented suffix)")
check(P("Кэнта-кун!", "ru") == "Кэнта!" and P("Кэнта-кун!", "en") == "Кэнта-кун!",
      "ru: a Cyrillic name drops its Cyrillic suffix; en's own rule never saw a Cyrillic name in the base")
# ---- N5: the opening quote of a target counts as a next word; its closing quote keeps its place
check(P('Что?"Нет"', "ru") == "Что? «Нет»" and P("Sério?\"Sim\"", "pt") == "Sério? \"Sim\""
      and P("Sério?“Sim”", "pt") == "Sério? “Sim”", "N5: an opening quote after ? gets the space (ru «, pt “)")
check(P("„Was?“", "de") == "„Was?“" and P("Was?„Nein“", "de") == "Was? „Nein“" and P("«Что?»", "ru") == "«Что?»"
      and P("¿Qué?", "es") == "¿Qué?", "N5: a CLOSING quote after ? keeps its place (de “, ru », es ?)")
check(P("Was?3", "de") == "Was?3" and P("Ja?Nein!", "de") == "Ja? Nein!", "N5: a digit is no next word, a letter is")
# ---- N6: a straight " after ? / ! counts as an OPENING quote only when a word follows it; otherwise it closes the
#      quoted words and keeps its place. ru's “ closes its inner „ “ pair, so it is never an opener there.
check(P('"Что?"', "ru") == "«Что?»" and P('Он сказал: "Стой!"', "ru") == "Он сказал: «Стой!»"
      and P('"Да!" "Нет!"', "ru") == "«Да!» «Нет!»" and P("«Он сказал „Что?“»", "ru") == "«Он сказал „Что?“»",
      "N6 ru: a closing straight quote keeps its place; the inner „ “ pair is left alone")
check(P('"¿Qué?"', "es") == '"¿Qué?"' and P('Dijo "¡Basta!" y se fue.', "es") == 'Dijo "¡Basta!" y se fue.',
      "N6 es: a closing straight quote after ? ! keeps its place")
check(P('"Sério?"', "pt") == '"Sério?"' and P('Ele disse "Não!" e saiu.', "pt") == 'Ele disse "Não!" e saiu.',
      "N6 pt: the same")
check(P('Что?"Нет"', "ru") == "Что? «Нет»" and P("Серьёзно?«Да»", "ru") == "Серьёзно? «Да»",
      "N6: an OPENING quote (a word after it) still gets its space, round 2's N5 result kept")
# ---- L1 (#16): the target's own name rule shows the given-name-first order too, never the order it forbids
for c in ("es", "pt", "de"):
    r = langs.TARGETS[c].rules
    check("given name first" in r and "Kim Min-su" not in r,
          f"L1 {c}: the name rule's example is in the order the rule asks for")
check("quotes “ ”" in langs.TARGETS["pt"].rules and "« »" not in langs.TARGETS["pt"].rules,
      "pt: Brazilian quotes in the target rule too, never « »")
# ---- no space before a closing mark, no space inside a quoted line, en / ko exactly as the base left them
check(P("Why?", "en") == "Why?" and P("(Huh?)", "en") == "(Huh?)" and P("Really?~", "en") == "Really?" and
      P("Wait—what?”", "en") == "Wait—what?”", "en: no space after ? before a mark or a closing quote (the base output)")
check(P("왜?", "ko") == "왜?" and P("응?)", "ko") == "응?)" and P("왜?라고", "ko") == "왜?라고", "ko: no space after ? before a particle")
check(P("«Что?»", "ru") == "«Что?»" and P("¿Qué?", "es") == "¿Qué?" and P("„Was?“", "de") == "„Was?“",
      "the new targets: a closing mark right after ? ! keeps its place")
check(P("¿Qué?¡No!", "es") == "¿Qué? ¡No!" and P("Привет!Как", "ru") == "Привет! Как" and P("Was?Nein", "de") == "Was? Nein",
      "the new targets: a space goes in before a following LETTER (Привет!Как)")
# ---- #17: accented Latin and Cyrillic names drop their suffix too (a Korean -ssi stays with a hyphenless name: the pair's rule)
check(P("José-kun!", "es") == "José!" and P("Кэнта-кун!", "ru") == "Кэнта!" and P("José-kun!", "es", "keep") == "José-kun!"
      and P("Минсу-сси, подожди", "ru") == "Минсу, подожди" and P("Min-su-ssi, wait!", "en") == "Min-su, wait!",
      "accented Latin and Cyrillic names drop their suffix too")
check(P("Warte...!", "de") == "Warte...!" and P("Komm~", "de") == "Komm", "de: a Korean / Japanese playful ~ goes")
check(P("Straße", "de") == "Straße" and P("GRÜSSE", "de") == "GRÜSSE", "de: ß and the umlauts stay as written")

# ---- checks
F = checks.line_faults
check(F("お腹すいたな", "배고파 보이네", "ja", "ko") == [], "a clean ja -> ko line")
check(F("お腹すいたな", "", "ja", "ko") == ["empty"] and F("…", "", "ja", "ko") == [], "empty (not for a piece without letters)")
check(F("WAIT, REALLY?", "WAIT, REALLY?", "en", "ko") == ["echo"], "echo: the source came back")
check(F("NATO", "NATO", "en", "ko") == ["echo"] and F("12", "12", "en", "ko") == [], "echo also for a lone name (asked once more); numbers stay")
check(F("お腹すいたな", "お腹すいた 보이네", "ja", "ko") == ["source_script"], "kana / kanji left in a Korean line")
check(F("배고파 보이네", "お腹すいたな배고파", "ko", "ja") == ["source_script"], "Hangul left in a Japanese line")
check(F("배고파 보이네", "You look 배고파", "ko", "en") == ["source_script"], "Hangul left in an English line")
check(F("お腹すいたな", "You look hungry", "ja", "ko") == ["no_target_script"], "a Korean line without Hangul")
check(F("ic some words", "...", "en", "ko") == ["no_letters"], "only dots for a line of words")
check("label" in F("ドン", "[효과음] 쾅", "ja", "ko") and "label" in F("ドン", "sfx: BOOM", "ja", "en") and "label" in F("はい", "3: 네", "ja", "ko"),
      "a label or an id copied into the line")
check(F("THE BBC AND NATO", "BBC와 NATO", "en", "ko") == [] and "latin" in F("THE GARDENERS", "그 GARDENERS", "en", "ko")
      and "latin" in F("お腹すいたな", "onaka 배고파", "ja", "ko"), "latin: short capital names from English may stay, words may not")
check("long" in F("はい", "네, 알겠습니다. 그렇게 하도록 하겠습니다", "ja", "ko") and "short" in F("それから三年という長い月日が過ぎた", "3년", "ja", "ko"),
      "far too long / too short")
check("punct" in F("はい", "네。", "ja", "ko") and "punct" in F("YES", "はい!", "en", "ja") and "spaces" in F("YES SIR", "はい 閣下", "en", "ja"),
      "the other language's punctuation; spaces in Japanese")
# every new target: a good line, the source's own script left in it, the other language's punctuation
GOOD = {"es": ("お腹すいたな", "Tengo hambre"), "pt": ("お腹すいたな", "Estou com fome"), "de": ("お腹すいたな", "Ich habe Hunger"),
        "ru": ("お腹すいたな", "Я голоден"), "zh-hans": ("お腹すいたな", "我饿了。"), "zh-hant": ("お腹すいたな", "我餓了。")}
for dst, (a, b) in GOOD.items():
    check(F(a, b, "ja", dst) == [] and F(a, b, "ja", dst, "keep") == [], f"{dst}: a clean line ({b})")
check("source_script" in F("お腹すいたな", "Я お腹 hungry", "ja", "ru") and "source_script" in F("배고파", "我 배고파", "ko", "zh-hans"),
      "kana / Hangul left in a Russian / Chinese line")
check("source_script" in F("お腹すいたな", "我饿了が", "ja", "zh-hans") and F("お腹すいたな", "我饿了", "ja", "zh-hans") == [],
      "Chinese: kana is the source coming back, Han characters alone are fine")
check("no_target_script" in F("お腹すいたな", "Es tut mir leid", "ja", "ru"), "a Russian line without Cyrillic")
check("script_mix" in F("お腹すいたな", "我餓了。", "ja", "zh-hans") and "script_mix" in F("お腹すいたな", "我饿了。", "ja", "zh-hant")
      and "script_mix" not in F("お腹すいたな", "我饿了。", "ja", "zh-hans"),
      "script_mix: Traditional characters in a Simplified line, and the other way round")
check("script_mix" not in F("はい", "我們家在這裡", "ja", "zh-hant") and "script_mix" in F("はい", "我們家在这裡", "ja", "zh-hant"),
      "script_mix: shared characters (家, 在) are no fault; a Simplified 这 in a Traditional line is")
check("source_lang" in F("THE ROAD IS LONG AND YOU ARE LATE", "The road is long and you are late now", "en", "es")
      and "source_lang" in F("YOU ARE LATE AND THE ROAD IS LONG", "You are late and the road is far", "en", "pt")
      and "source_lang" in F("COME WITH US", "Come with us to the house", "en", "de")
      and "source_lang" not in F("WAIT FOR ME", "Espérame, por favor", "en", "es")
      and "source_lang" not in F("HELLO", "Hola", "en", "es") and "source_lang" not in F("SMITH", "Señor Smith", "en", "es"),
      "source_lang: an English line left in a Latin-script target; a name or a one-word line never")
check("echo" in F("THE ROAD IS LONG", "THE ROAD IS LONG", "en", "es") and "echo" not in F("THE ROAD IS LONG", "El camino es largo", "en", "es"),
      "echo in a Latin-to-Latin direction: the source's letters came back")
check(F("お腹すいたな", "我 饿了", "ja", "zh-hans") == ["spaces"] and F("お腹すいたな", "我饿了", "ja", "zh-hans") == [],
      "spaces: a Chinese line with spaces between its characters")
check("punct" in F("お腹すいたな", "我饿了!", "ja", "zh-hans") and not "punct" in F("お腹すいたな", "我饿了，好。", "ja", "zh-hans")
      and not "punct" in F("YES", "Привет!", "en", "ru"), "punct: a half-width mark inside a Chinese line")
check("space" not in " ".join(F("お腹すいたな", "Я очень голоден", "ja", "ru")), "ru: half-width marks are right")
check(len(checks.SIMP) == len(checks.TRAD) and len(checks.SIMP) > 1000 and "這" in checks.TRAD and "这" in checks.SIMP,
      f"the Simplified <-> Traditional table is aligned ({len(checks.SIMP)} pairs)")
check("honorific" in F("田中さん", "Tanaka-san", "ja", "en") and "honorific" not in F("田中さん", "Tanaka-san", "ja", "en", "keep")
      and "honorific" in F("田中さん", "다나카상", "ja", "ko"), "honorifics where the rule says drop")
check(checks.hard(["latin", "empty", "long"]) == ["empty"], "hard = worth asking again")
check("mixed" in F("PRESIDENT MORGANSON", "모건하son 대통령", "en", "ko") and "mixed" in F("BOB MILLER", "ボブ・ミラly", "en", "ja")
      and checks.hard(["mixed"]) == ["mixed"] and "mixed" not in F("ON TV", "TV에서", "en", "ko")
      and "mixed" not in F("A T-SHIRT", "Tシャツ", "en", "ja"), "mixed: Latin glued to Hangul / kana inside a word is hard")
check("latin" not in F("THE B.B.C. IS LATE", "BBC가 늦었다", "en", "ko") and "latin" not in F("THE N.H.K.", "ＮＨＫ", "en", "ja"),
      "latin: a dotted acronym written without its dots is quiet")
check("long" not in F("어디가?", "Where are you going?", "ko", "en") and "long" not in F("형은우유", "My brother is getting the milk,", "ko", "en")
      and "long" in F("어디가?", "Where are you going so late at night, all alone and without a coat?", "ko", "en"),
      "long: short telegraphic Korean may grow into English; far too long still flagged")
check("digits" in F("제19회 대회", "The 2019 contest", "ko", "en") and "digits" not in F("12,500미터", "１万２５００メートル", "ko", "ja")
      and "digits" not in F("三年後", "3 years later", "ja", "en") and "digits" not in F("1980년대", "the 1980s", "ko", "en"),
      "digits: a number the source does not print (only when the source has digits)")
check("join" in F("수도 가스", "Water | Gas", "ko", "en") and "join" not in F("A | B", "A | B", "en", "ko"),
      "join: a ' | ' or bullet the source did not have")
check("hanging" in F("가방에 우리 집 열쇠를", "かばんにうちの鍵を", "ko", "ja") and "hanging" not in F("가자", "行こう！", "ko", "ja"),
      "hanging: a Japanese line stopping on を / へ")
J = checks.junk_source
check(J("ic") and J("M") and J("Wl") and not J("OK") and not J("NO!") and not J("I") and not J("え") and not J("헉") and not J("...")
      and not J("24") and not J("WHAM"), "junk readings: one or two Latin letters that are no word")

# ---------------------------------------------------------------- the source profiles
# Every language is read and written (2026-12-17: the last six became sources too; SRC_LANGS = LANGS)
NEWS = ("es", "pt", "de", "ru", "zh-hans", "zh-hant")
check(all(c in langs.SOURCES and c in langs.SRC_LANGS for c in NEWS),
      "the six newer readable languages are sources")
NEW_TARGETS = ("fr", "id", "it", "pl", "uk", "vi")
check(all(c in langs.TARGETS and c in langs.LANGS for c in NEW_TARGETS),
      "the last six have a Target profile and are in LANGS")
check(all(c in langs.SOURCES and c in langs.SRC_LANGS for c in NEW_TARGETS),
      "the last six are sources too: each has a Source profile and is in SRC_LANGS")
check(len(langs.LANGS) == 15 and list(langs.SRC_LANGS) == list(langs.LANGS) and set(langs.SOURCES) == set(langs.LANGS),
      "fifteen languages, each read and written")
check(len(langs.pairs()) == 210 and all(s != d for s, d in langs.pairs()) and len(set(langs.pairs())) == 210,
      "210 directions: the fifteen sources into each of their 14 other targets")
check(list(langs.LANGS) == sorted(langs.LANGS) or True, "LANGS order is the ISO order (checked below)")
# the one order everywhere: English first, then by ISO 639 code
ISO_ORDER = ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant"]
check(list(langs.LANGS) == ISO_ORDER, "LANGS is English first, then by ISO 639 code")
check(list(langs.SRC_LANGS) == ISO_ORDER, "SRC_LANGS follows the same rule")
check(set(langs.NAMES) == set(langs.NATIVEs if hasattr(langs, "NATIVEs") else langs.NATIVE) == set(langs.LANGS),
      "NAMES and NATIVE name every written language")
for c, en, nat in [("fr", "French", "Français"), ("id", "Indonesian", "Bahasa Indonesia"),
                   ("it", "Italian", "Italiano"), ("pl", "Polish", "Polski"),
                   ("uk", "Ukrainian", "Українська"), ("vi", "Vietnamese", "Tiếng Việt")]:
    check(langs.NAMES[c] == en and langs.NATIVE[c] == nat, f"{c}: named {en} / {nat}")
    T = langs.TARGETS[c]
    check(T.direction == "horizontal" and T.directions == ("horizontal",) and T.wrap == "words",
          f"{c}: horizontal, left to right, word wrap")
    check(T.script == ("cyrillic" if c == "uk" else "latin"), f"{c}: the {T.script} script")
    check(T.size_factor > 0 and T.small_factor > 0 and T.honorifics is True,
          f"{c}: a size and the honorifics option")
    check(all(k in __import__("transapp.worker.fonts", fromlist=["FONTS"]).FONTS for k in T.fonts),
          f"{c}: every font key exists")
# page direction and script: all six read left to right, and only Traditional Chinese keeps the vertical page of a manga edition
check(not any(langs.SOURCES[c].page_rtl for c in NEWS), "the six new sources read left to right (no page_rtl)")
check([c for c in NEWS if langs.SOURCES[c].vertical_text] == ["zh-hant"]
      and [c for c in NEWS if langs.SOURCES[c].merge_columns] == ["zh-hant"],
      "only zh-hant allows vertical text and column merging (Traditional Chinese manga editions)")
check(not langs.SOURCES["zh-hans"].vertical_text, "zh-hans is horizontal (mainland usage)")
check(all(langs.SOURCES[c].strip_ratio > 0 for c in NEWS), "every new source allows a webtoon strip page")
check(langs.SOURCES["zh-hans"].joiner == "" and langs.SOURCES["zh-hant"].joiner == ""
      and all(langs.SOURCES[c].joiner == " " for c in ("es", "pt", "de", "ru")),
      'the joiner: "" for both Chinese scripts, a space for the four spaced sources')
check(all(langs.SOURCES[c].paper_boxes for c in NEWS), "every new source lets a missed closed region be its balloon")
# OCR per script: the four Latin ones and both Chinese read by paddle-en first, Russian by paddle-ru then vlm
check(all(langs.SOURCES[c].ocr == ("paddle-en", "vlm") for c in ("es", "pt", "de", "zh-hans", "zh-hant")),
      "es / pt / de / zh-hans / zh-hant: paddle-en first, then vlm")
check(langs.SOURCES["ru"].ocr == ("paddle-ru", "vlm"), "ru: paddle-ru first (skipped while uninstalled), then vlm")
# every hint names the reading mistakes of its own script
HINT = {"es": ("é", "ñ", "¿"), "pt": ("ã", "ç", "não"), "de": ("ä", "ö", "ß"),
        "ru": ("р", "с", "ё"), "zh-hans": ("日", "己", "Simplified"), "zh-hant": ("日", "己", "Traditional")}
for c, want in HINT.items():
    h = langs.SOURCES[c].hint
    check(len(h) > 200 and all(w in h for w in want), f"{c}: the hint names its script's mistakes"
          + ("" if all(w in h for w in want) else f" (missing {[w for w in want if w not in h]})"))
check(all(not langs.SOURCES[c].hint.lower().startswith(("the japanese", "the korean", "the english")) for c in NEWS),
      "no new source's hint is a copy of an old one")
# honorifics act on the sources that print them
check([c for c in langs.SRC_LANGS if langs.SOURCES[c].honorifics] == ["en", "ja", "ko"],
      "honorifics only for the sources that print such suffixes (en, ja, ko)")
check(all(not langs.SOURCES[c].honorifics for c in NEWS), "no new source claims honorific suffixes")
# describe() publishes a source profile for every language
D = langs.describe()
check(D["sources"] == list(langs.SRC_LANGS) == list(langs.LANGS) and len(D["pairs"]) == 210,
      "describe(): the fifteen sources, 210 pairs")
check(all(D["langs"][c]["source"]["page_rtl"] == langs.SOURCES[c].page_rtl
          and D["langs"][c]["source"]["ocr"] == list(langs.SOURCES[c].ocr) for c in langs.SRC_LANGS),
      "describe(): every source's reading profile reaches /api/info")
check(all(D["langs"][c]["source"] is not None for c in NEW_TARGETS),
      "describe(): the last six publish their source profile (no written-only language is left)")

# ---------------------------------------------------------------- the last six sources (2026-12-17)
for c in NEW_TARGETS:
    S = langs.SOURCES[c]
    check(not S.page_rtl and not S.vertical_text and not S.merge_columns and S.joiner == " " and S.paper_boxes
          and S.strip_ratio > 0 and not S.honorifics and not S.kana_words,
          f"{c}: read left to right in horizontal lines, words joined by a space, no honorific suffixes")
    check(S.ocr[-1] == "vlm" and all(e in __import__("transapp.worker.ocr", fromlist=["ENGINES"]).ENGINES for e in S.ocr),
          f"{c}: an OCR chain of known engines that ends in the translator model ({S.ocr})")
    check(len(S.hint) > 200, f"{c}: a reading hint of its own")
HINT6 = {"fr": ("é", "œ", "ç"), "it": ("È", "à"), "pl": ("ą", "ę", "ł", "ż"), "id": ("Indonesian",),
         "uk": ("і", "ї", "є", "ґ"), "vi": ("đ", "ơ", "ư")}
for c, want in HINT6.items():
    h = langs.SOURCES[c].hint
    check(all(w.casefold() in h.casefold() for w in want), f"{c}: the hint names its script's letters"
          + ("" if all(w in h for w in want) else f" (missing {[w for w in want if w not in h]})"))
check({c: langs.SOURCES[c].reread for c in langs.SRC_LANGS if langs.SOURCES[c].reread} == {"pl": "caps", "vi": "all"},
      "reread: Vietnamese has every block read again by the translator model (no installed OCR reads its tones), "
      "Polish its blocks in capitals (where the recogniser loses the marks); no other source")
check(langs.SOURCES["pl"].ocr == ("paddle-latin", "paddle-en", "vlm") and langs.SOURCES["uk"].ocr == ("paddle-cyr", "paddle-ru", "vlm")
      and all(langs.SOURCES[c].ocr == ("paddle-en", "vlm") for c in ("fr", "id", "it", "vi")),
      "the six's chains as measured: pl paddle-latin, uk paddle-cyr (each falling back to the older reader), the rest paddle-en")
check(len({langs.SOURCES[c].hint for c in langs.SRC_LANGS}) == 15, "fifteen different hints")
check(set(D["langs"]) == set(langs.LANGS), "describe(): every written language is published")
check.done()
