# SPDX-License-Identifier: AGPL-3.0-only
"""cjk_break: chunks round-trip, kinsoku, length cap, mark runs, phrase grouping, the no-fugashi fallback, the Chinese path
(one character per chunk for zh-hans / zh-hant only — the language decides, never a guess from the text).
Plain script: prints "n/n passed", exit 1 on failure."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))

from transapp.worker import cjk_break as cb  # noqa: E402

# made-up dialogue / narration (no published text)
LINES = [
    "おーい！！　こっちだよーっ",
    "えっ……本当に？",
    "ちょっと待ってくれ、まだ話は終わってないぞ！",
    "「明日の朝、駅前のパン屋で会おう」って言ったじゃん!?",
    "うわぁぁぁっ！！",
    "――そんなはずはない。絶対に。",
    "お母さんは東京駅で待っていたよ。",
    "ねえ、今日の晩ごはんは何にする？　カレー？　それともラーメン？",
    "あの日、少年は小さな船に乗って、まだ誰も見たことのない島を目指して旅立った。",
    "ふふっ……バレちゃった？",
    "12時になったら、屋上に集合な!!",
    "『秘密基地』の場所は、誰にも言っちゃダメだからね〜",
    "ギャーーーッ！！　虫！　虫がいるぅ！",
    "（どうしよう……完全に寝坊した……）",
    "ありがとうございます。ＡＢＣ商事の山田です",
    "そ、それは……ちょっと……",
    "超超超超超超超超超超超超長い",
]

passed = failed = 0


def check(name, ok, info=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL", name, info)


def chunk_rules(name, ch, text):
    t = "".join(text.split())
    check(name + " round-trip", "".join(ch) == t, ch)
    check(name + " kinsoku_ok", cb.kinsoku_ok(ch), ch)
    for k, c in enumerate(ch):
        if k and c[0] in cb.NO_START:
            check(name + " starts with a forbidden mark", False, c)
        if k < len(ch) - 1 and c[-1] in cb.NO_END:
            check(name + " ends with an opening bracket", False, c)
    # a chunk longer than CAP only when no allowed break is inside it
    for c in ch:
        if len(c) > cb.CAP:
            check(name + " overlong chunk has no allowed break", not any(cb.break_ok(c, i) for i in range(1, len(c))), c)
    # mark runs whole
    for a, b in zip(ch, ch[1:]):
        check(name + " mark run kept", not (a[-1] == b[0] and a[-1] in cb.MARKS), (a, b))
        check(name + " !? run kept", not (a[-1] in cb.BANG and b[0] in cb.BANG), (a, b))


# ---- with fugashi
for i, s in enumerate(LINES):
    ch = cb.chunks(s)
    chunk_rules("mecab line %d" % i, ch, s)
    check("mecab line %d cap" % i, all(len(c) <= cb.CAP or not any(cb.break_ok(c, j) for j in range(1, len(c)))
                                       for c in ch), ch)
check("unbreakable shout stays one chunk", cb.chunks("ギャーーーッ！！虫！")[0] == "ギャーーーッ！！")

# phrase grouping: particles / auxiliaries / suffixes stay with their word; opening bracket with the next word
ch = cb.chunks("お母さんは東京駅で待っていたよ。")
check("phrase お母さんは", "お母さんは" in ch, ch)
check("phrase 待っていたよ。", "待っていたよ。" in ch, ch)
ch = cb.chunks("「明日の朝、駅前のパン屋で会おう」")
check("opening bracket with its word", ch[0].startswith("「") and len(ch[0]) > 1, ch)
check("closing bracket with its word", ch[-1].endswith("」") and len(ch[-1]) > 1, ch)
ch = cb.chunks("えっ……本当に？")
check("…… kept whole", any("……" in c for c in ch), ch)
ch = cb.chunks("うそでしょ!?マジで!!")
check("!? kept whole", any("!?" in c for c in ch) and any("!!" in c for c in ch), ch)
ch = cb.chunks("――そんな")
check("―― kept whole", "――" in "".join(c for c in ch if "―" in c), ch)
ch = cb.chunks("超超超超超超超超超超超超長い")
check("long token split by characters, even", max(len(c) for c in ch) <= cb.CAP and len(ch) == 2, ch)

# kinsoku_ok itself
check("kinsoku_ok catches 。 at a line start", not cb.kinsoku_ok(["そうだ", "。"]))
check("kinsoku_ok catches 「 at a line end", not cb.kinsoku_ok(["そう「", "だ」"]))
check("kinsoku_ok catches a split ……", not cb.kinsoku_ok(["え…", "…"]))
check("kinsoku_ok catches a split !?", not cb.kinsoku_ok(["え!", "?"]))
check("kinsoku_ok accepts a good split", cb.kinsoku_ok(["本当に", "そうだ。"]))

# odd input never raises
for odd in (None, "", "   ", "\n", "😀😀😀", "A B C", "x" * 300, "ー" * 30, "「「「", "」」」"):
    try:
        ch = cb.chunks(odd)
        check("odd %r" % (odd if not isinstance(odd, str) else odd[:10]), "".join("".join(ch).split()) == "".join(str(odd or "").split()), ch)
    except Exception as e:
        check("odd input raised", False, repr(e))

# ---- a name in a spelled script inside the line: the space between its words stays, and a word is never broken
for lang in ("zh-hans", "zh-hant", "ja"):
    for text, want in (("Anna Lee", ["Anna", " ", "Lee"]), ("Anna Lee！", ["Anna", " ", "Lee！"]), ("Mia O'Neil", ["Mia", " ", "O'Neil"]),
                       ("Zoë\u3000Vânh", ["Zoë", " ", "Vânh"]), ("Zoe\u0308 Lee", ["Zoe\u0308", " ", "Lee"]), ("Анна Ли", ["Анна", " ", "Ли"]),
                       ("Tom & Mia", ["Tom", " ", "&", " ", "Mia"]), ("Mia ! Tom", ["Mia!", " ", "Tom"]), ("Mia — Tom", ["Mia—", "Tom"])):
        check(f"{lang} {text!r}", cb.chunks(text, lang) == want, cb.chunks(text, lang))
    for text, gone in (("我 是 Mia 吗", "我是Mia吗"), ("Mia！ Tom", "Mia！Tom"), ("Mia ！", "Mia！"), ("ＡＢ ＣＤ", "ＡＢＣＤ"), ("第 3 话", "第3话"), ("えっ　Mia　さん", "えっMiaさん")):
        check(f"{lang} {text!r}: no space stays", "".join(cb.chunks(text, lang)) == gone, cb.chunks(text, lang))
    ch = cb.chunks("我们在 Mia's Café 等你", lang)
    check(f"{lang}: the name in the line", "".join(ch) == "我们在Mia's Café等你" and " " in ch and any(c.endswith("Mia's") for c in ch), ch)
check("a short name cut finer keeps its space", cb.fine_chunks("Al Bo") == ["Al", " ", "Bo"] and cb.word_chunks("Al Bo") is None, cb.fine_chunks("Al Bo"))
check("no break at an accent or an apostrophe", not any(cb.break_ok("Zoë's", i) for i in range(1, 5)))
check("a quote mark beside a word is no apostrophe", cb.break_ok("说'Mia", 1) and cb.segments("") == [] and cb.segments(None) == [])

# ---- fallback: fugashi refused
cb._ALLOW_FUGASHI = False
cb.reset()
for i, s in enumerate(LINES):
    ch = cb.chunks(s)
    chunk_rules("fallback line %d" % i, ch, s)
ch = cb.chunks("えっ……本当に？")
check("fallback one char per chunk", ch == ["えっ……", "本", "当", "に？"], ch)
cb._ALLOW_FUGASHI = True
cb.reset()

# ---- fallback: fugashi import fails
saved = sys.modules.get("fugashi")
sys.modules["fugashi"] = None   # import raises ImportError
cb.reset()
ch = cb.chunks("ちょっと待ってくれ、まだ話は終わってないぞ！")
chunk_rules("import-fail", ch, "ちょっと待ってくれ、まだ話は終わってないぞ！")
t = "ちょっと待ってくれ、まだ話は終わってないぞ！"
check("import-fail -> fallback (no tagger)", cb._tagger is False and len(ch) == 1 + sum(cb.break_ok(t, i) for i in range(1, len(t))), ch)
if saved is not None:
    sys.modules["fugashi"] = saved
else:
    del sys.modules["fugashi"]
cb.reset()
check("tagger back", len(cb.chunks("お母さんは東京駅で")) == 2, cb.chunks("お母さんは東京駅で"))

# a katakana word (a made-up name the tagger does not know) is never broken; a very long katakana run may be
ch = cb.chunks("僕は今、サクロネ町の駅にいる")
check("katakana name stays whole", any("サクロネ" in c for c in ch), ch)
check("no break inside a short katakana run", not cb.break_ok("サクロネ", 2) and not cb.kinsoku_ok(["サク", "ロネ"]))
check("a katakana run longer than KATA_WHOLE may break", cb.break_ok("ア" * (cb.KATA_WHOLE + 1), 4))
check("kanji next to katakana may break", cb.break_ok("駅前サク", 2))

# a phrase is cut between its words, not before an auxiliary; a short line may break inside a word
ch = cb.chunks("本を借りに来たんだよ")
check("借りに / 来たんだよ, never 借りに来 / たんだよ", not any(c.endswith("来") for c in ch) and "来たんだよ" in "|".join(ch), ch)
ch = cb.chunks("本当に大変なんだから…")
check("大変なんだから… stays one chunk", any(c.startswith("大変なんだから") for c in ch), ch)
check("fine_chunks: a short line breaks inside its katakana word", cb.fine_chunks("マシュマロ！") and "マシュマロ！" not in cb.fine_chunks("マシュマロ！")
      and not any(c[0] in cb.NO_START for c in cb.fine_chunks("マシュマロ！")[1:]) and cb.fine_chunks("これはとても長いせりふです") is None, cb.fine_chunks("マシュマロ！"))
# between words: a short line may break before a copula after a noun, never inside an inflected word or before a particle
for t, whole in (("1990年代、この町には大きな港があった。", "1990年代"), ("2024年に、ふたりは港町へ引っ越した。", "2024年"),
                 ("１９９０年代の話だよ。", "１９９０年代"), ("それは100万円もする船だった。", "100万円"),
                 ("12人の船乗りが待っていた。", "12人"), ("3月の海はまだ冷たい。", "3月")):
    ch = cb.chunks(t)
    check("a number keeps its counter: " + whole, any(whole in c for c in ch), ch)
# a long counter, also one the tagger does not mark 助数詞可能 (チーム, ステージ), and a long phrase cut right after the number
for t, whole in (("10メートル先に灯台が見えた。", "10メートル"), ("50パーセントの確率で雨だ。", "50パーセント"),
                 ("3000メートル級の山に登る。", "3000メートル"), ("2024年東京大会", "2024年"),
                 ("5チームの記録が残った。", "5チーム"), ("12チームの記録が残った。", "12チーム"),
                 ("5ステージの記録が残った。", "5ステージ"), ("12ステージの記録が残った。", "12ステージ")):
    ch = cb.chunks(t)
    check("a number keeps its long counter: " + whole, any(whole in c for c in ch), ch)
# a short noun after a number's counter (the tagger: a suffix) stays with it; after さん with no number it does not
for t, whole in (("3人組のバンドが来た。", "3人組"), ("300人規模の会場だった。", "300人規模"), ("5人分の弁当を買った。", "5人分")):
    ch = cb.chunks(t)
    check("a counted noun stays whole: " + whole, any(whole in c for c in ch), ch)
ch = cb.chunks("田中さん今日は休みだ。")
check("田中さん / 今日 stay apart", not any("さん今日" in c for c in ch), ch)
check("a short line never breaks 10 / メートル", not cb._word_break(("10", "名詞", "数詞", ""), ("メートル", "名詞", "普通名詞", "助数詞可能"))
      and cb._word_break(("ネコ", "名詞", "普通名詞", "一般"), ("です", "助動詞", "", "")))
check("word_chunks: never 2024 / 年に", not any(c.endswith("2024") for c in (cb.word_chunks("2024年に") or [])),
      cb.word_chunks("2024年に"))
check("word_chunks: ネコ / です！", cb.word_chunks("ネコです！") == ["ネコ", "です！"], cb.word_chunks("ネコです！"))
check("word_chunks: nothing for 始まっ / た or おやつ / は…", cb.word_chunks("もう始まったよ") is None and cb.word_chunks("おやつは…") is None,
      (cb.word_chunks("もう始まったよ"), cb.word_chunks("おやつは…")))
check("word_chunks: a katakana word and a long line stay out", cb.word_chunks("ピカン！") is None
      and cb.word_chunks("これはとても長いせりふです") is None)

# ---- Chinese (both scripts): one character per chunk, the Chinese marks' kinsoku — and only for a Chinese TARGET (#11)
zh = "那我们一起吃饭吧"
check(cb.chunks(zh, "zh-hans") == list(zh) and cb.chunks(zh, "zh-hant") == list(zh),
      f"zh: one character per chunk for both Chinese targets ({cb.chunks(zh, 'zh-hans')})")
check("".join(cb.chunks("明天见，我们走吧！", "zh-hans")) == "明天见，我们走吧！"
      and not any(c[0] in cb.NO_START for c in cb.chunks("明天见，我们走吧！", "zh-hans")[1:]),
      "zh: kinsoku over ， 。 ！ ？ (a mark never starts a chunk)")
check("2024年" in cb.chunks("2024年東京大会", "ja") or cb.chunks("2024年東京大会", "ja") == ["2024", "年", "東京", "大会"],
      f"#11: a Japanese title is still cut by the tagger, not one character at a time ({cb.chunks('2024年東京大会', 'ja')})")
check(all(len(c) == 1 or c.isdigit() for c in cb.chunks("2024年東京大会", "zh-hans")),
      f"a Chinese target cuts the same text one character, a digit run whole ({cb.chunks('2024年東京大会', 'zh-hans')})")
check(cb.chunks("これは日本語の文です", "ja") != list("これは日本語の文です")
      and cb.chunks("这是中文的句子", "zh-hant") == ["这", "是", "中", "文", "的", "句", "子"],
      "the language decides the chunking, not the characters")
check(cb.is_chinese("zh-hans") and cb.is_chinese("zh-hant") and not cb.is_chinese("ja") and not cb.is_chinese(""),
      "is_chinese(lang): the Chinese targets only")
check(cb.word_chunks("走吧", "zh-hans") is None and cb.fine_chunks("走吧", "ja") is not None,
      "word_chunks: no tagger for a Chinese target (its lines break one character at a time)")
# ---- #12: no opening bracket may start a line (an opening mark is in NO_END, never in NO_START)
OPENERS = set("（「『【〔〈《(［[｛{〘〖«“‘")
check(not (OPENERS & cb.NO_START) and not (cb.NO_START & cb.NO_END),
      f"#12: opening brackets never in NO_START ({sorted(OPENERS & cb.NO_START)}; both sets: {sorted(cb.NO_START & cb.NO_END)})")
ch = cb.chunks("（「それぞれの」）", "ja")
check(not any(c[0] in cb.NO_START for c in ch[1:]), f"ja: no line starts with a closing mark or a bracket ({ch})")
ch = cb.chunks("「明日の朝、駅前のパン屋で会おう」って言った", "ja")
check(cb.kinsoku_ok(ch) and not any(c[0] in cb.NO_START for c in ch[1:]), f"ja: kinsoku over a quoted line ({ch})")

total = passed + failed
print("%d/%d passed" % (passed, total))
sys.exit(1 if failed else 0)
