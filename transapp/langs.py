# SPDX-License-Identifier: AGPL-3.0-only
"""Language profiles: the one place for everything that depends on the source or the target language.

Many languages, each read and written, in every direction. A project has `options["src"]` (the
language printed on the pages, one of SRC_LANGS) and `options["dst"]` (the language lettered onto them, one of LANGS). Nothing else in the app may test for
a language by name: it asks the profile. Defaults here can be changed by the user in Settings (store.py `settings.json`),
by the project's options, and per line (see docs/CONTRACT.md "Precedence").

    SOURCES[code]  how pages written in that language are read (order of pages, panels, bubbles; OCR; letter sizes)
    TARGETS[code]  how that language is lettered (direction, line breaks, fonts, size, script, punctuation)

Reading the six new languages is by the same local OCR as the three old ones (`worker/ocr.py`): Spanish, Portuguese,
German and both Chinese scripts by `paddle-en` (its dictionary holds the Latin letters and the common Han characters) and
then `vlm`. Russian is read by `paddle-ru` (a Cyrillic recogniser, in the installer's manifest) and by `vlm` where that
engine is not installed (its OCR entry skips itself, see ocr.py).

The last six (French, Indonesian, Italian, Polish, Ukrainian, Vietnamese) were written only at first and are read as well
since 2026-12-17; their OCR chains were chosen by a measurement on rendered comic lettering (each source's comment below).
Vietnamese has no local recogniser that knows its tone letters: its pages are read by `paddle-en` for the lines' places
and sizes, and every block is read again by the translator model (`Source.reread`); Polish blocks lettered in capitals,
whose marks the recogniser loses, are read again the same way.
"""
from dataclasses import dataclass, field

# The order everywhere a language is listed: English first (the default and fallback language), then by ISO 639 code.
LANGS = ("en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi", "zh-hans", "zh-hant")
# The languages a project can be READ in: every language, each with its Source profile (the pickers, the API's pair
# validation and the MCP enums offer a source from here).
SRC_LANGS = LANGS
NAMES = {"en": "English", "de": "German", "es": "Spanish", "fr": "French", "id": "Indonesian", "it": "Italian",
         "ja": "Japanese", "ko": "Korean", "pl": "Polish", "pt": "Portuguese", "ru": "Russian", "uk": "Ukrainian",
         "vi": "Vietnamese", "zh-hans": "Chinese (Simplified)", "zh-hant": "Chinese (Traditional)"}   # in English
NATIVE = {"en": "English", "de": "Deutsch", "es": "Español", "fr": "Français", "id": "Bahasa Indonesia",
          "it": "Italiano", "ja": "日本語", "ko": "한국어", "pl": "Polski", "pt": "Português", "ru": "Русский",
          "uk": "Українська", "vi": "Tiếng Việt", "zh-hans": "简体中文", "zh-hant": "繁體中文"}   # for the language pickers
DEFAULT_SRC, DEFAULT_DST = "ja", "ko"                # a project without a pair (older folders)


def pairs():
    """Every direction the app offers: [(src, dst), ...] (15 sources x their 14 other targets = 210)."""
    return [(s, d) for s in SRC_LANGS for d in LANGS if s != d]


def valid_pair(src, dst):
    return src in SRC_LANGS and dst in LANGS and src != dst


# ---------------------------------------------------------------- letter widths (in em) for size estimates
_NARROW = set("．.・…‥、。，,!！?？ー―~〜'\"“”‘’:;：；-")


def char_em(ch, lang):
    """Rough advance of one printed character in em (1.0 = a full-width square). Used to estimate the letter size of the
    source lettering from its box (worker `source_size`) and to budget line lengths. Accented Latin letters have about a
    Latin letter's advance, Cyrillic is wider (its capitals especially), Han characters and kana are square."""
    if ch.isspace():
        return 0.3
    if ch in _NARROW:
        return 0.45
    o = ord(ch)
    if 0x0400 <= o <= 0x052F:             # Cyrillic: wider than Latin (Ж, Щ, Ю, Ш, Ы are wider than any Latin capital but W / M)
        return 0.66 if ch.isupper() else 0.54
    if o < 0x2E80:                        # Latin (accents included), digits, Latin punctuation
        if lang == "ja":                  # manga-ocr returns full-width forms; a stray half-width one is still drawn wide
            return 1.0 if o > 0x7F else 0.55
        return 0.62 if ch.isupper() else 0.5
    return 1.0                            # kana, Han characters, Hangul, full-width forms


def text_em(text, lang):
    """Sum of char_em over a text (never 0)."""
    return sum(char_em(c, lang) for c in text) or 1.0


# ---------------------------------------------------------------- source profiles
@dataclass(frozen=True)
class Source:
    code: str
    page_rtl: bool              # pages (and panels inside a row) run right to left: the reader's default direction
    vertical_text: bool         # text blocks can be vertical columns (a block taller than 1.3 x its width is one)
    merge_columns: bool         # neighbouring vertical caption columns are one piece (worker `_merge_columns`)
    ocr: tuple                  # OCR engines in order of preference (worker/ocr.py ENGINES keys); the first installed wins
    strip_ratio: float          # a page taller than this x its width is a scroll strip (webtoon): 0 = never
    joiner: str                 # what joins the readings of a piece's text blocks ("" = written without spaces)
    paper_boxes: bool           # a text block without a detected balloon that sits in a closed plain region (a balloon or
                                # caption box the layout model missed) gets that region as its balloon (detect.paper_region)
    hint: str                   # one sentence for the translator about reading mistakes typical for this source
    honorifics: bool = False    # the project's honorifics option acts on this source: it prints Japanese / Korean name
                                # suffixes (ja, ko) or the English titles of address the option's wording covers (en). A
                                # Spanish, Portuguese, German, Russian or Chinese source has its own titles of address,
                                # but not these suffixes: the option is not offered for it and its prompt says so.
    kana_words: tuple = ()      # (kana, meanings): words that kana-only text (children's and old comics) makes ambiguous;
                                # a piece written mostly in kana that holds one gets their meanings as "notes" (translate.py)
    reread: str = ""            # "all": every block the local OCR read is marked doubtful (worker detect.mark_reread), so
                                # the translator model reads each again from its crop with the OCR's reading as a hint
                                # (jobs "unsure text again"): for a script whose marks no installed recogniser knows
                                # (Vietnamese tones). "caps": only the blocks read in capitals, where the recogniser
                                # loses the marks (Polish). "": none. The OCR still gives the lines' places and sizes;
                                # without a vision model or page pictures the OCR's reading stays


# Everyday Japanese words that books and comics for children (and old ones) write in kana, where without their kanji
# they have several meanings or are easily misread. A small model reads the source-language hint once and then forgets
# it; the meanings are put next to each piece written mostly in kana that holds one of these words ("notes", at most a
# few per piece, the longest words first: translate.word_notes), so only the words of that page reach the request.
# A general vocabulary, grouped by kind; each value names every usual meaning, so the picture still decides.
JA_KANA_WORDS = (
    # ---- people and roles
    ("もんばん", "門番 = gatekeeper"),
    ("よばん", "夜番 = night watchman"),
    ("ばんにん", "番人 = guard, keeper"),
    ("とのさま", "殿様 = the lord"),
    ("けらい", "家来 = retainer, follower"),
    ("さむらい", "侍 = samurai"),
    ("おやぶん", "親分 = boss, chief"),
    ("こぶん", "子分 = henchman, follower"),
    ("どろぼう", "泥棒 = thief"),
    ("さんぞく", "山賊 = bandit, mountain robber"),
    ("かいぞく", "海賊 = pirate"),
    ("くせもの", "曲者 = intruder, suspicious fellow"),
    ("やくにん", "役人 = official"),
    ("おぼうさん", "お坊さん = monk"),
    ("むすめ", "娘 = daughter, girl"),
    ("むすこ", "息子 = son"),
    ("こぞう", "小僧 = boy, youngster"),
    ("おじいさん", "お爺さん = old man, grandfather"),
    ("おばあさん", "お婆さん = old woman, grandmother"),
    ("きしゃ", "汽車 = steam train / 記者 = reporter"),
    # ---- things, places, money
    ("こばん", "小判 = old gold coin"),
    ("おかね", "お金 = money"),
    ("きんか", "金貨 = gold coin"),
    ("たから", "宝 = treasure"),
    ("くら", "蔵 = storehouse / 鞍 = saddle / 暗 (くらい = dark)"),
    ("もん", "門 = gate / 紋 = crest / 問 = question"),
    ("とびら", "扉 = door"),
    ("しょうじ", "障子 = paper sliding door"),
    ("ふすま", "襖 = sliding door"),
    ("かぎ", "鍵 = key, lock / 鉤 = hook"),
    ("はし", "橋 = bridge / 箸 = chopsticks / 端 = edge"),
    ("やま", "山 = mountain / 山場 = the high point"),
    ("やしき", "屋敷 = mansion, residence"),
    ("すみか", "住処 = dwelling, hideout"),
    ("かくれが", "隠れ家 = hideout"),
    ("かつら", "鬘 = wig"),
    ("つけひげ", "付け髭 = false beard"),
    ("ひげ", "髭 = beard, moustache, whiskers"),
    ("すみ", "墨 = ink / 炭 = charcoal / 隅 = corner"),
    ("かみ", "紙 = paper / 髪 = hair / 神 = god / 上 = upper"),
    ("はな", "花 = flower / 鼻 = nose"),
    ("あめ", "雨 = rain / 飴 = candy"),
    ("くも", "雲 = cloud / 蜘蛛 = spider"),
    ("かぜ", "風 = wind / 風邪 = a cold"),
    ("かみなり", "雷 = thunder, lightning"),
    ("にもつ", "荷物 = luggage, load"),
    ("つづら", "葛籠 = wicker trunk"),
    ("ふくろ", "袋 = bag, sack"),
    ("かたな", "刀 = sword"),
    ("なわ", "縄 = rope"),
    ("ちょうちん", "提灯 = paper lantern"),
    ("こうえん", "公園 = park / 講演 = talk / 公演 = performance"),
    ("おばけ", "お化け = ghost"),
    ("にんじゅつ", "忍術 = ninja art, magic trick"),
    ("じゅもん", "呪文 = spell, incantation"),
    # ---- verbs
    ("あいた", "開いた = it opened / 空いた = empty, free / あいたっ = ouch"),
    ("あいちゃ", "開いちゃった = it opened (all of a sudden)"),
    ("あいて", "開いて = open / 空いて = free / 相手 = the other one"),
    ("あけて", "開けて = open (it) / 明けて = dawning"),
    ("しまって", "閉まって = closed (a door, a shop) / 締まって = tight / しまった = damn!, (finished)"),
    ("しめて", "閉めて = close (it) / 締めて = tighten"),
    ("はなす", "放す・離す = let go / 話す = talk"),
    ("はなし", "話 = a story, talk / 放し・離し = letting go"),
    ("はこぶ", "運ぶ = carry"),
    ("しょって", "背負って = carrying on one's back"),
    ("かつぐ", "担ぐ = carry on the shoulder / 担ぐ = fool someone"),
    ("とって", "取って = take, pass (it) / 撮って = take a photo / 取っ手 = a handle"),
    ("とる", "取る = take / 撮る = photograph / 捕る = catch"),
    ("きいて", "聞いて = listen, ask / 効いて = working"),
    ("きいた", "聞いた = heard / 効いた = it worked"),
    ("あう", "会う = meet / 合う = fit, suit"),
    ("はって", "貼って = stick on / 張って = stretch / 這って = crawl"),
    ("かえる", "帰る = go home / 変える = change / 蛙 = frog"),
    ("かえして", "返して = give it back / 帰して = let go home"),
    ("きって", "切って = cut / 切手 = a stamp / 着て = wearing"),
    ("きる", "切る = cut / 着る = put on (clothes)"),
    ("かける", "掛ける = hang / 書ける = can write / 駆ける = run / 欠ける = be chipped"),
    ("かいて", "書いて = write / 描いて = draw / 掻いて = scratch"),
    ("はかる", "測る・量る = measure, weigh / 図る = plan"),
    ("おくる", "送る = send, see off / 贈る = give as a present"),
    ("とまる", "止まる = stop / 泊まる = stay the night"),
    ("のぼる", "登る = climb / 昇る = rise (the sun)"),
    ("さがす", "探す・捜す = look for"),
    ("かくれ", "隠れ (かくれる = hide)"),
    ("しのびこ", "忍び込む = sneak in"),
    ("のりこ", "乗り込む = get on (a vehicle) / storm in"),
    ("しばる", "縛る = tie up"),
    ("しばられ", "縛られ = be tied up"),
    ("つかまえ", "捕まえ = catch"),
    ("つかまる", "捕まる = be caught / 掴まる = hold on"),
    ("にげろ", "逃げろ = run away!"),
    ("なげ", "投げ = throw"),
    ("おどろ", "驚 (おどろく = be surprised)"),
    ("ねむ", "眠 (ねむる = sleep)"),
    ("いねむり", "居眠り = dozing"),
    ("ばける", "化ける = disguise oneself, turn into"),
    ("へんそう", "変装 = disguise"),
    ("くらえ", "食らえ = take this!"),
    ("なおす", "直す = repair / 治す = cure"),
    ("うつす", "写す = copy / 移す = move / 映す = reflect"),
    ("つとめ", "勤め = work, job / 務め = duty"),
    ("しんぱい", "心配 = worry"),
    ("あんない", "案内 = guide, show the way"),
    # ---- adjectives, adverbs, set words
    ("あつい", "暑い = hot (weather) / 熱い = hot (to the touch) / 厚い = thick"),
    ("おもい", "重い = heavy / 思い = thought"),
    ("くらい", "暗い = dark / 位 = about, rank"),
    ("こわい", "怖い = scary, afraid"),
    ("はやく", "早く = early, soon / 速く = fast"),
    ("せっかく", "折角 = after all the trouble, specially (never a name)"),
    ("さっき", "a moment ago"),
    ("さきほど", "先程 = a little while ago"),
    ("いくら", "幾ら = how much, however much"),
    ("ざくざく", "in heaps (coins, treasure)"),
    ("ざっと", "roughly, quickly, in a few moves"),
    ("まるで", "just like, as if"),
    ("いくじなし", "意気地なし = coward (said to someone else)"),
    ("なさけない", "情けない = pathetic, shameful"),
    # ---- calls and sounds
    ("まって", "待って = wait! (a call, never a name)"),
    ("まて", "待て = wait! / stop! (a call, never a name)"),
    ("えへん", "ahem (self-important); never a laugh"),
    ("こちょこちょ", "whispering into someone's ear, or tickling"),
    ("ひそひそ", "whispering"),
    ("ぶつぶつ", "muttering, grumbling (or spots on the skin)"),
    ("むにゃ", "mumbling (a muttered spell, or sleep talk)"),
    ("みんな", "everyone, or all of it"),
)


SOURCES = {
    "ja": Source("ja", page_rtl=True, vertical_text=True, merge_columns=True, ocr=("manga-ocr", "vlm"), strip_ratio=0.0, joiner="", paper_boxes=False,
                 hint="The Japanese was read by OCR from vertical or horizontal lettering: similar-looking kana or kanji, "
                      "dropped small kana (っ, ゃ), missing long-vowel marks (ー) and look-alikes (日 / 目, 口 / ロ, 力 / カ, 二 / ニ, "
                      "一 / ー) are typical mistakes: read the word that makes sense. A comic for children or an old one is "
                      "written almost only in hiragana, without spaces: first split the line into words, then give each kana "
                      "word that has several meanings the one this panel's picture shows (what is cut, worn, measured, "
                      "who comes), never the meaning a neighbouring line suggests (かみ = 紙 / 髪 / 神; はし = 橋 / 箸 / 端; "
                      "き = 木, a tree, as well as 気); a piece's \"notes\" give the meanings of such words in it. "
                      "In such text the reading often loses or adds the marks ゛ ゜ (ば / ぱ, か / が): read the word they "
                      "make. Every clause of a kana line appears in the translation (a question, a short answer, an "
                      "aside), and no noun is added or two merged into one. "
                      "Interjections and calls are never names: おい / こら = hey; まって = wait, stop; へえ = oh?; …め "
                      "after a word is an insult (ばかめ = you fool).",
                 honorifics=True, kana_words=JA_KANA_WORDS),
    "ko": Source("ko", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-ko", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Korean was read by OCR: wrong or missing spaces between words and similar-looking syllables "
                      "(e.g. 를/롤, 의/외, 고/괴) are typical mistakes: a word that makes no sense is a real word one stroke away; a line break inside a bubble is not a sentence break. "
                      "Signs, notices and lists run nouns together without spaces: split them into words first, then say "
                      "plainly what is offered, asked or forbidden; every noun of a label is translated. In a ban (… 금지) "
                      "the act banned stands right before 금지 and the nouns before it say who may not do it, where or by "
                      "what means (외부인 출입 금지 = outsiders may not enter).", honorifics=True),
    "en": Source("en", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The English was read by OCR from comic lettering, usually ALL CAPS: I/l/1 and O/0 are mixed up, and a "
                      "word hyphenated at a line end (\"SOME-\" / \"THING\") is one word; do not shout just because it is in caps. "
                      "In capitals \"US\" is mostly the word us, and a dotted U.N. is UN. Keep who does what in set "
                      "phrases: \"beat them into space\" / \"beat them to the moon\" = get there before them, never drive "
                      "them there; \"give us away\" = betray where we are; \"only he could survive that\" = he "
                      "alone could; \"allow me to show you\" = the speaker shows. Idioms and old slang by their meaning, "
                      "never word by word (on the drawing board = being planned; mind your own business = your own "
                      "affairs; old slang: mug / map = face, bird = fellow, plug-ugly = thug, snooper = someone prying "
                      "around, come a cropper = fail, get caught); a pun by its meaning in the target language, never "
                      "spelled out in its letters. A made-up compound with an action in it (smash-a-…, bash-the-… day) "
                      "keeps the action, also when a glossary name is inside it: the name alone does not replace it.", honorifics=True),
}

# The six sources of the first extension are written after the old three so those stay byte for byte as they were (the
# last six follow in _SIX_SOURCES); where the order counts, the code goes by LANGS / SRC_LANGS, never by SOURCES' order.
_NEW_SOURCES = {
    # ---- the six new source languages. All six are read left to right, as their comics are printed; Traditional Chinese
    # manga editions (Taiwan / Hong Kong) keep the Japanese right-to-left page and its vertical columns, so zh-hant alone
    # allows vertical text and merging columns: the reader's own direction switch still decides, and a page found to be
    # right-to-left is read that way (detect.py reads the panels' order from the page, not from this flag alone).
    "es": Source("es", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Spanish was read by OCR from comic lettering: accents and the tilde are often lost or moved "
                      "(é / e, ñ / n, á / a, ü / u), so a word that makes no sense is usually the accented word one mark "
                      "away (esta / está, ano / año, si / sí, el / él, mas / más); ¿ and ¡ are often dropped, so a line "
                      "ending in ? or ! is still a question or an exclamation and takes its opening mark in the "
                      "translation. ñ is never n and ll is never l + l: do not split a word where the reading put a gap "
                      "(la mariposa, not la mari posa). A line hyphenated at the end (\"ma-\" / \"ñana\") is one word. "
                      "Names keep their Spanish spelling (José, Muñoz); do not turn them into English ones."),
    "pt": Source("pt", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Portuguese was read by OCR from comic lettering: the marks are often lost or moved (ã / a, õ / o, "
                      "ç / c, á / a, ê / e), so a word that makes no sense is usually the marked word one sign away (nao / "
                      "não, e / é, esta / está, avo / avô / avó); ç is never c where it softens the c (caça, not caca). "
                      "The reading may be Brazilian or European Portuguese: keep the variant of the source's own words "
                      "(você / tu, ônibus / autocarro) and do not mix the two in one line. A line hyphenated at the end "
                      "is one word. Names keep their Portuguese spelling."),
    "de": Source("de", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The German was read by OCR from comic lettering: the umlauts are often lost (ä / a, ö / o, ü / u, "
                      "ß / ss or B), so a word that makes no sense is usually the umlaut word one mark away (schon / "
                      "schön, Mutter / Mütter, Masse / Maße); ß stays ß where the source prints it. German long compounds "
                      "are one word even when the reading put a gap or a hyphen at a line end (\"Haus-\" / \"tür\" = "
                      "Haustür): join them before translating, and split them into words only to find their meaning. "
                      "Nouns keep their capitals in the translation into a language that has no capitals for them only "
                      "where the target's own rule says so. Umlauts lost in a NAME are still the name (Muller = Müller)."),
    "ru": Source("ru", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-ru", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Russian was read by OCR (or, with no Cyrillic recogniser installed, by the translator model "
                      "itself, so expect more slips): Cyrillic letters that look like Latin ones are the usual mistake "
                      "(р / p, с / c, у / y, х / x, а / a, е / e, о / o, к / k, м / m, т / T, в / B, н / H), so a "
                      "Latin-looking word inside a Russian line is usually a Russian word read in the wrong alphabet. The "
                      "letter ё is printed and read as е: read the word the sentence needs (все / всё, еще / ещё). A "
                      "line hyphenated at the end is one word; a dash (—) is a dash, not a hyphen in a word. Names keep "
                      "their Cyrillic spelling (Иван, Наташа) and are transliterated by the target's own rule, never "
                      "read as Latin look-alikes."),
    "zh-hans": Source("zh-hans", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner="", paper_boxes=True,
                      hint="The Chinese was read by OCR from comic lettering: look-alike characters are the usual mistake "
                           "(日 / 目, 己 / 已 / 巳, 未 / 末, 天 / 夭, 人 / 入, 大 / 太, 王 / 玉, 干 / 千), and a character "
                           "is never split into two. The source is Simplified Chinese: a Traditional form in the "
                           "reading is the same character in the other script (发 / 發, 后 / 後), never a different "
                           "word, so read it as its Simplified form. Chinese has no spaces and no word endings: split "
                           "the line into words by meaning, not by the reading's gaps, and do not invent a subject the "
                           "sentence leaves out (Chinese often drops it; the picture tells who acts). Punctuation is "
                           "full-width (，。！？) and a line may hold several clauses: keep every clause. Names keep "
                           "their Chinese characters and are written by the target's own rule."),
    "zh-hant": Source("zh-hant", page_rtl=False, vertical_text=True, merge_columns=True, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner="", paper_boxes=True,
                      hint="The Chinese was read by OCR from comic lettering: look-alike characters are the usual mistake "
                           "(日 / 目, 己 / 已 / 巳, 未 / 末, 天 / 夭, 人 / 入, 大 / 太, 王 / 玉, 干 / 乾 / 幹), and a "
                           "character is never split into two. The source is Traditional Chinese (Taiwan / Hong Kong): "
                           "a Simplified form in the reading is the same character in the other script (發 / 发, 後 / "
                           "后), never a different word, so read it as its Traditional form. Chinese has no spaces and "
                           "no word endings: split the line into words by meaning, not by the reading's gaps. Columns "
                           "may run top to bottom, right to left, as Japanese manga editions do: a vertical column is "
                           "one line, read downwards, and the rightmost column comes first. Punctuation is full-width "
                           "(，。！？) and a line may hold several clauses: keep every clause. Names keep their "
                           "characters and are written by the target's own rule."),}

SOURCES.update(_NEW_SOURCES)

# The last six sources (2026-12-17): written only at first, read as well since. All six are read left to right with
# horizontal lettering, as their comics are printed; their bubbles are often lettered in capitals. The OCR chains come from
# a measurement on rendered comic lettering (three faces: comic, loud capitals, hand style; three size bands; mixed case and
# ALL CAPS; on white, in a balloon on screentone, and the whole balloon; character accuracy, spaces ignored), see each one.
_SIX_SOURCES = {
    # fr: paddle-en 98.9 % (marks 94 %), paddle-latin 99.2 % (96 %): too close to change; paddle-en is installed everywhere
    "fr": Source("fr", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The French was read by OCR from comic lettering, usually in capitals: accents are often lost or "
                      "swapped in capitals (É / E / È / Ê, À / A, Ç / C), so a word that makes no sense is usually the "
                      "accented word one mark away (a / à, ou / où, la / là, du / dû); œ is read as oe or dropped (cœur, "
                      "sœur, œil). An elision (l', d', j', qu', n', c', s') belongs to the next word. A space before ! ? : "
                      "; is French typography, not a gap in a word, and « » are quotation marks. A line hyphenated at the "
                      "end is one word, but a word's own hyphen stays (dis-moi, est-ce, peut-être). Do not shout just "
                      "because it is in caps. Names keep their French spelling."),
    # id: paddle-en 99.8 %, paddle-latin 99.6 %
    "id": Source("id", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Indonesian was read by OCR from comic lettering, often in capitals: I / l / 1 and O / 0 are mixed "
                      "up. A doubled word keeps its hyphen and is one word (anak-anak, laki-laki, pelan-pelan); any other "
                      "hyphen at a line end joins the two halves into one word. The endings -ku, -mu, -nya, -lah, -kah "
                      "belong to their word, and the particles (sih, dong, kok, deh, nih, kan, lho) carry the tone of the "
                      "speech: translate the tone, not the particle. A form of address (Kak, Bang, Mas, Mbak, Pak, Bu, "
                      "Dik) says how close or how respectful the speaker is: the target's own way of addressing carries "
                      "that. Do not shout just because it is in caps."),
    # it: paddle-en 98.5 % (marks 88 %), paddle-latin 98.0 % (87 %)
    "it": Source("it", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Italian was read by OCR from comic lettering, often in capitals: the accent of a final vowel is "
                      "often lost or swapped (è / é / e, à, ì, ò, ù), so a word that makes no sense is usually the accented "
                      "word (e = and, è = is; si / sì; perche / perché; citta / città); capitals are often printed with an "
                      "apostrophe for the accent (E' = È, PERCHE' = PERCHÉ). An elision (l', un', c', dell') belongs to "
                      "the next word. A line hyphenated at the end is one word. Do not shout just because it is in caps. "
                      "Names keep their Italian spelling."),
    # pl: paddle-latin 95.5 % (mixed case 99.3 %, ALL CAPS 93.6 % with 60 % of the marks), paddle-en 93.5 % (caps marks
    # 43 %); the translator model with the OCR's reading as a hint read the same caps 99.8 %, every mark right: the
    # blocks read in capitals are read again (reread "caps")
    "pl": Source("pl", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-latin", "paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Polish was read by OCR from comic lettering, often in capitals: in capitals the marks are often "
                      "lost or misread (Ę read as E, Ą as A, Ł as L, E or T, Ż / Ź as Z or Ž, Ś / Ć / Ń / Ó as S / C / N / "
                      "O), so a word that makes no sense is the word with its Polish letters (PROSZE = PROSZĘ, ZOLW = "
                      "ŻÓŁW, MOWIE = MÓWIĘ); lower-case lettering is read more reliably. A line hyphenated at the end is "
                      "one word. Do not shout just because it is in caps. Names keep their Polish spelling.",
                 reread="caps"),
    # uk: paddle-cyr 97.3 % (case-blind 98.8 %, marks 100 %), paddle-ru 96.0 %; the translator model alone 80 % (it
    # lowers capitals), so the OCR's reading stands
    "uk": Source("uk", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-cyr", "paddle-ru", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Ukrainian was read by OCR from comic lettering: the letters Russian lacks are misread (І / і as "
                      "И / и or I / i, Ї as I or Й, Є as Е, Ґ as Г), and Cyrillic letters that look like Latin ones may "
                      "come back in the wrong alphabet (р / p, с / c, і / i, х / x, а / a, е / e, о / o). The text is "
                      "Ukrainian: read the Ukrainian word the sentence needs (кіт / кит, він / вин), never a Russian one. "
                      "The apostrophe inside a word is part of it (м'ясо, п'ять, сім'я). A line hyphenated at the end is "
                      "one word; a dash (—) is a dash. Names keep their Ukrainian spelling and are transliterated by the "
                      "target's own rule."),
    # vi: paddle-en 80.6 % with 41 % of the tone marks (paddle-latin the same: it has no tone letters); the translator
    # model with the OCR's reading as a hint 99.4 %, 99 % of the marks: every block is read again (reread "all")
    "vi": Source("vi", page_rtl=False, vertical_text=False, merge_columns=False, ocr=("paddle-en", "vlm"), strip_ratio=3.0, joiner=" ", paper_boxes=True,
                 hint="The Vietnamese was read from comic lettering by an OCR that does not know its tone marks, then again "
                      "from the picture: marks above and below the vowels may still be lost or wrong (à á ả ã ạ), the hook "
                      "and the breve too (ơ / o, ư / u, ă / a, â / a, ê / e, ô / o), and đ may be read as d. Each "
                      "syllable is written apart: never join two syllables into one word or split one. Read the marks the "
                      "sentence needs: syllables that differ only by their marks are different words (ma / má / mà / mả / "
                      "mã / mạ). Pronouns and forms of address (anh, chị, em, ông, bà, cô, chú, bác, cháu, mày, tao) tell "
                      "who is older and how close the speakers are: the target's own way carries that. A line break inside "
                      "a bubble is not a sentence break.", reread="all"),
}
SOURCES.update(_SIX_SOURCES)


# ---------------------------------------------------------------- target profiles
@dataclass(frozen=True)
class Target:
    code: str
    direction: str              # default lettering direction: "vertical" (columns right to left) or "horizontal"
    directions: tuple           # what the user may pick ("auto" = this profile's rule, see typeset `pick_direction`)
    wrap: str                   # "words" = break only at spaces (a word is never broken); "cjk" = no spaces: break between
                                # phrases, never against the kinsoku rules
    fonts: tuple                # font keys offered for this language (worker/fonts.py FONTS), the first = the default
    size_factor: float          # letter size relative to the project's normal size (the source lettering's size)
    caps: bool                  # letter everything in capitals by default (English comic style)
    sfx_style: str              # how a sound effect is written (for the translator); its examples are the language's own, never English ones
    rules: str                  # the translator's rules for writing this language (translate.py)
    labels: tuple = field(default=())   # piece-kind words the model may copy into a line in this language (stripped)
    small_factor: float = 0.7   # how far below the project's normal size a long line may shrink to stay inside its balloon
                                # before it is let past the edge (typeset "small" stage); English runs longer, so it goes lower
    # ---- script facts the checks and prompts ask for instead of naming language codes
    script: str = "hangul"      # "hangul" | "kana" (kana + Han) | "latin" | "cyrillic" | "han"
    spaces: bool = True         # words are written with spaces between them
    fullwidth_marks: bool = False   # punctuation and digits are full-width (Japanese / Chinese)
    honorifics: bool = False    # the project option "honorifics" (drop / keep) applies to this target


TARGETS = {
    "ko": Target(
        "ko", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("round", "gothic", "square", "myeongjo", "soft", "heavy", "serif_heavy", "hand", "hand_bold",
               "gothic_shipped", "soft_shipped"),
        size_factor=1.0, caps=False,
        sfx_style="a short Korean onomatopoeia or mimetic word (의성어 / 의태어)",
        rules="- Korean: keep each character's speech level (존댓말 / 반말) the same from page to page, and choose it from "
              "who talks to whom (the picture and the glossary help). Use natural spoken endings, not written ones.\n"
              "- Write names in Hangul as they sound. Do not leave Japanese or English words untranslated unless they are "
              "names or the original used a foreign word on purpose.",
        labels=("캡션", "말풍선", "효과음", "의성어", "자막", "내레이션", "나레이션", "해설", "대사"),
        script="hangul"),
    "ja": Target(
        "ja", direction="vertical", directions=("auto", "vertical", "horizontal"), wrap="cjk",
        fonts=("ja_antique", "ja_gothic", "ja_heavy", "ja_mincho", "ja_mincho_heavy", "ja_shout", "ja_sfx",
               "ja_ipa_gothic", "ja_ipa_mincho"),
        size_factor=1.0, caps=False,
        sfx_style="a short Japanese onomatopoeia in katakana (hiragana for soft sounds)",
        rules="- Japanese: give each character a fitting, consistent way of speaking (first-person word such as 俺 / 僕 / 私 / "
              "あたし, sentence endings, polite or plain form) and keep it from page to page.\n"
              "- The text is lettered vertically: no spaces; full-width punctuation (！ ？ … 、 。); write numbers and Latin "
              "words in full-width or in kana / kanji; foreign names in katakana; use kanji a manga for general readers would "
              "use, no furigana, no romaji.",
        labels=("キャプション", "吹き出し", "ふきだし", "フキダシ", "効果音", "擬音", "ナレーション", "セリフ", "台詞", "字幕"),
        script="kana", spaces=False, fullwidth_marks=True),
    "en": Target(
        "en", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.9, caps=True,
        sfx_style="a short English sound word (WHAM, CLICK, THUD)",
        rules="- English: natural comic-book dialogue, contractions, each character's own voice; short lines that fit a bubble. "
              "Write in normal sentence case (the lettering makes capitals itself when asked).\n"
              "- Honorifics: {honorifics}",
        labels=("sfx", "se", "caption", "bubble", "text", "narration", "speech", "onomatopoeia", "dialogue"),
        small_factor=0.6, script="latin", honorifics=True),
    # ---- Spanish: neutral Latin-American Spanish, the comic hand in capitals like English
    "es": Target(
        "es", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.9, caps=True,
        sfx_style="a short sound word as Spanish comics write it, not the English one (¡PUM!, ¡ZAS!, ¡CRAC!, ¡PLAF!; a cat: MIAU, PRRR, FSSS)",
        rules="- Spanish: neutral Latin-American Spanish. tú between friends, family and children; usted for strangers, "
              "elders, bosses and customers; keep each pair's choice from page to page and never mix tú and usted in one "
              "line. Spoken lines use natural Spanish word order, not an English one.\n"
              "- Opening marks: put ¿ at the start of every question and ¡ at the start of every exclamation, also when the "
              "source line has only the closing mark or none; one question or exclamation per pair of marks.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first in Spanish text (김민수 -> Min-su Kim); well-known people and places in their usual Spanish form "
              "(Estados Unidos, Tokio). Titles: Sr. / Sra. / Srta., don / doña by the scene.\n"
              "- Punctuation half-width: , . ! ? ... and quotes “ ” (or straight \" \"); never the full-width 。 、 ！ ？ or the Japanese "
              "〜. Numbers in Arabic digits; a decimal comma only where the source's number has one.\n"
              "- Spanish runs longer than English: cut filler first (muy, realmente, simplemente), never a fact, a name or a "
              "call; keep a line about as short as the source's.\n"
              "- Honorifics: {honorifics}",
        labels=("bocadillo", "globo", "viñeta", "cartela", "rótulo", "subtítulo", "efecto de sonido", "onomatopeya",
                "narración", "diálogo"),
        small_factor=0.6, script="latin", honorifics=True),
    # ---- Portuguese: Brazilian, você
    "pt": Target(
        "pt", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.9, caps=True,
        sfx_style="a short Brazilian Portuguese sound word (PUM!, CABRUM!, TCHIM!)",
        rules="- Portuguese: Brazilian Portuguese. você between friends, family, children and most people; o senhor / a "
              "senhora for elders, customers and superiors; keep each pair's choice from page to page. Spoken lines use "
              "natural Brazilian word order and contractions (pra, tá, né) where the character would say them.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first in Portuguese text (김민수 -> Min-su Kim); well-known people and places in their usual Brazilian form "
              "(Estados Unidos, Tóquio). Titles: Sr. / Sra. / Srta., seu / dona by the scene.\n"
              "- Punctuation half-width: , . ! ? ... and quotes “ ” (or straight \" \"); never the full-width 。 、 ！ ？ or the Japanese "
              "〜. Numbers in Arabic digits.\n"
              "- Portuguese runs longer than English: cut filler first (muito, realmente, simplesmente), never a fact, a name "
              "or a call.\n"
              "- Honorifics: {honorifics}",
        labels=("balão", "quadro", "quadrinho", "legenda", "título", "efeito sonoro", "onomatopeia", "narração", "diálogo"),
        small_factor=0.6, script="latin", honorifics=True),
    # ---- German: du / Sie by relationship; longer words, so a smaller size and a lower floor
    "de": Target(
        "de", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.85, caps=True,
        sfx_style="a short German sound word (WUMMS!, KLIRR!, ZISCH!)",
        rules="- German: du between friends, family and children; Sie for strangers, elders, bosses and customers; keep each "
              "pair's choice from page to page and never mix du and Sie in one line. Spoken lines use natural German word "
              "order (the verb where a German says it), not an English one.\n"
              "- Nouns are capitalised. Write ß where the word has it; the lettering in capitals writes SS.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first in German text (김민수 -> Min-su Kim); well-known people and places in their usual German form (USA, "
              "Tokio); Mr. / Mrs. -> Herr / Frau.\n"
              "- Long compounds: use the compound a German would use (Krankenhaus, nicht Spital), but split a compound the "
              "character would not say as one word; a compound that does not fit the bubble gives way to a short phrase "
              "before any fact is dropped.\n"
              "- Punctuation half-width: , . ! ? ... and quotes „ “ or » «; never the full-width 。 、 ！ ？ or the Japanese 〜. "
              "Numbers in Arabic digits; a decimal comma only where the source's number has one.\n"
              "- German runs longer than English: cut filler first (sehr, wirklich, einfach), never a fact, a name or a call.\n"
              "- Honorifics: {honorifics}",
        labels=("Sprechblase", "Sprechblasen", "Panel", "Bildunterschrift", "Lautmalerei", "Geräusch", "Erzählung",
                "Dialog", "Untertitel", "Soundeffekt"),
        small_factor=0.55, script="latin", honorifics=True),
    # ---- Russian: Cyrillic, ты / вы, Polivanov for Japanese names
    "ru": Target(
        "ru", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("ru_comic", "ru_comic_italic", "ru_comic_light", "ru_comic_light_italic", "ru_shout", "ja_shout", "ja_sfx",
               "en_round", "en_sans", "en_heavy", "en_condensed", "en_serif"), size_factor=0.9, caps=False,
        sfx_style="a short Russian sound word in Cyrillic (БАМ!, ХЛОП!, ШШШ)",
        rules="- Russian: ты between friends, family and children; вы for strangers, elders, bosses and customers, and "
              "always for more than one person; keep each pair's choice from page to page and never mix ты and вы in one "
              "line. Spoken lines use natural Russian word order, not an English one; the verb's aspect stays what the "
              "scene shows (one act or a repeated one).\n"
              "- Write everything in Cyrillic: names, places and sounds. Japanese names by the Polivanov system "
              "(Кэнта, Сакура), Korean names by the Kontsevich system (Ким Минсу); well-known people and places in their "
              "usual Russian form (США, Токио).\n"
              "- Punctuation: half-width , . ! ? ... ; quotes « » („ “ inside them); the dialogue dash (—) is for prose, "
              "never inside a balloon; no full-width 。 、 ！ ？ and no Japanese 〜. Numbers in Arabic digits; a decimal "
              "comma only where the source's number has one.\n"
              "- Russian runs longer than English: cut filler first (очень, просто, вообще), never a fact, a name or a call.\n"
              "- Honorifics: {honorifics}",
        labels=("пузырь", "облачко", "кадр", "подпись", "надпись", "звукоподражание", "звук", "повествование", "диалог",
                "субтитры"),
        small_factor=0.6, script="cyrillic", honorifics=True),
    # ---- Simplified Chinese: mainland usage, full-width marks, horizontal by default
    "zh-hans": Target(
        "zh-hans", direction="horizontal", directions=("auto", "horizontal", "vertical"), wrap="cjk",
        fonts=("zhs_round", "zh_comic", "zhs_brush", "zhs_gothic", "zhs_heavy", "zhs_song", "zhs_song_heavy"),
        size_factor=1.0, caps=False,
        sfx_style="a short Chinese sound word in Han characters (砰, 哗啦, 咚咚)",
        rules="- Chinese (Simplified, mainland usage): write natural spoken Chinese, short lines; a line is one sentence or "
              "one call, not written-style prose. Use the measure word a speaker would use (个 / 只 / 条 / 张 / 位), and keep "
              "each character's way of speaking (我 / 咱们, 你 / 您, 了 / 着 / 过) from page to page.\n"
              "- Write Simplified Chinese characters only (mainland forms); never a Traditional form, never Japanese kana. "
              "No spaces between Chinese characters; half-width spaces only around a Latin name or a number.\n"
              "- Full-width punctuation: ， 。 ！ ？ 、 ： ； and …… for a pause; quotes “ ” and ‘ ’; no half-width , . ! ? in "
              "Chinese text, no Japanese 。 〜 ー. Numbers in Arabic digits.\n"
              "- Names: Japanese and Korean names in the usual Chinese characters when they have one (田中, 金敏秀), else "
              "by sound in Chinese characters (ケンタ -> 健太); Western names by their usual Chinese form (美国, 东京); use "
              "the name the glossary gives.\n"
              "- Do not translate a sound effect into a Chinese sentence: a short sound word (砰, 哗啦, 咚咚).",
        labels=("气泡", "对话框", "旁白", "字幕", "拟声词", "音效", "说明", "台词", "对白"),
        script="han", spaces=False, fullwidth_marks=True),
    # ---- Traditional Chinese: Taiwan usage, vertical by default (manga editions), horizontal for web comics
    "zh-hant": Target(
        "zh-hant", direction="vertical", directions=("auto", "vertical", "horizontal"), wrap="cjk",
        fonts=("zht_round", "zh_comic", "zht_gothic", "zht_heavy", "zht_song", "zht_song_heavy"),
        size_factor=1.0, caps=False,
        sfx_style="a short Chinese sound word in Han characters (砰, 嘩啦, 咚咚)",
        rules="- Chinese (Traditional, Taiwan usage): write natural spoken Chinese, short lines; a line is one sentence or "
              "one call, not written-style prose. Use the measure word a speaker would use (個 / 隻 / 條 / 張 / 位), and keep "
              "each character's way of speaking (我 / 我們, 你 / 您, 了 / 著 / 過) from page to page.\n"
              "- Write Traditional Chinese characters only (Taiwan forms); never a Simplified form, never Japanese kana. "
              "No spaces between Chinese characters; half-width spaces only around a Latin name or a number.\n"
              "- Full-width punctuation: ， 。 ！ ？ 、 ： ； and …… for a pause; quotes 「 」 and 『 』; no half-width , . ! ? in "
              "Chinese text, no Japanese 〜 ー. Numbers in Arabic digits.\n"
              "- Names: Japanese and Korean names in the usual Chinese characters when they have one (田中, 金敏秀), else "
              "by sound in Chinese characters (ケンタ -> 健太); Western names by their usual Taiwan form (美國, 東京); use the "
              "name the glossary gives.\n"
              "- This target is lettered in vertical columns by default, as Taiwan manga editions are; a wide web-comic "
              "balloon is lettered in lines.",
        labels=("氣泡", "對話框", "旁白", "字幕", "擬聲詞", "音效", "說明", "台詞", "對白"),
        script="han", spaces=False, fullwidth_marks=True),
    # ================================================================ the last six targets
    # They follow the language they are modelled on (es / pt / de for the Latin ones, ru for Ukrainian); the Target's
    # own fields carry what differs. Their Source profiles are _SIX_SOURCES above.
    # ---- French: « » with their spaces, longer than English, no hyphenation
    "fr": Target(
        "fr", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.88, caps=True,
        sfx_style="a short French sound word (PAN!, CRAC!, BAM!)",
        rules="- French: neutral, spoken French. tu between friends, family and children; vous for strangers, elders, "
              "bosses and customers; keep each pair's choice from page to page and never mix tu and vous in one line. "
              "Spoken lines use natural French word order, not an English one.\n"
              "- Quotes: « and » with a space inside each ( « mot » ), nested „ mot “ ; a line that is one whole quotation "
              "loses its brackets (the balloon is the quote).\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first in French text (김민수 -> Min-su Kim); well-known people and places in their usual French form "
              "(États-Unis, Tokyo). Titles: M. / Mme / Mlle, monsieur / madame by the scene.\n"
              "- Punctuation with a space before ! ? : ; and none before , . ; never the full-width 。 、 ！ ？ or the "
              "Japanese 〜. Numbers in Arabic digits; a decimal comma.\n"
              "- French runs longer than English: cut filler first (très, vraiment, simplement), never a fact, a name or a "
              "call; keep a line about as short as the source's. Never hyphenate a word at a line end.\n"
              "- Honorifics: {honorifics}",
        labels=("bulle", "bulles", "case", "cartouche", "légende", "sous-titre", "onomatopée", "bruitage", "narration",
                "dialogue"),
        small_factor=0.58, script="latin", honorifics=True),
    # ---- Indonesian: plain, no honorific suffixes; shorter words than English
    "id": Target(
        "id", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.92, caps=True,
        sfx_style="a short Indonesian sound word (DUAR!, BRAAK!, TEK!)",
        rules="- Indonesian: standard Bahasa Indonesia. aku / kamu between friends and children, saya / Anda for "
              "strangers, elders and customers; keep each pair's choice from page to page. Spoken lines use natural "
              "Indonesian word order and the usual shortened forms where the character would say them (nggak, mau, udah).\n"
              "- No grammatical gender and no verb endings: do not copy a European word order word for word; write what "
              "an Indonesian says. Reduplication is a plural or a repeated action, never a typo.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first (김민수 -> Min-su Kim); well-known places in their usual Indonesian form (Amerika Serikat, Tokyo). "
              "Titles: Bapak / Ibu + name, Pak / Bu by the scene.\n"
              "- Punctuation half-width: , . ! ? ... and quotes “ ”; never the full-width 。 、 ！ ？ or the Japanese 〜. "
              "Numbers in Arabic digits; a decimal comma.\n"
              "- Indonesian is usually shorter than English: keep the line about the source's length, never pad it.\n"
              "- Honorifics: {honorifics}",
        labels=("balon", "balon kata", "panel", "keterangan", "narasi", "teks", "efek suara", "onomatope", "dialog",
                "subtitle"),
        small_factor=0.62, script="latin", honorifics=True),
    # ---- Italian: tu / Lei, shorter than English
    "it": Target(
        "it", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.9, caps=True,
        sfx_style="a short sound word as Italian comics write it, not the English one (BUM!, SBAM!, CRAC!, CIAF!; a cat: MIAO, RON RON, FSSS)",
        rules="- Italian: neutral, spoken Italian. tu between friends, family and children; Lei for strangers, elders, "
              "bosses and customers; keep each pair's choice from page to page and never mix tu and Lei in one line. "
              "Spoken lines use natural Italian word order.\n"
              "- Elision and apostrophes are normal (l'ho, un'altra, d'accordo): never split the word after an apostrophe, "
              "and never turn an elided form back into a full one to fill a line.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first (김민수 -> Min-su Kim); well-known people and places in their usual Italian form (Stati Uniti, "
              "Tokyo). Titles: Sig. / Sig.ra / Sig.na, signore / signora by the scene.\n"
              "- Punctuation half-width: , . ! ? ... and quotes « » (nested “ ”); never the full-width 。 、 ！ ？ or the "
              "Japanese 〜. Numbers in Arabic digits; a decimal comma.\n"
              "- Italian is usually shorter than English: keep the line about the source's length, never pad it.\n"
              "- Honorifics: {honorifics}",
        labels=("nuvoletta", "nuvolette", "vignetta", "didascalia", "legenda", "sottotitolo", "onomatopea", "effetto "
                "sonoro", "narrazione", "dialogo"),
        small_factor=0.62, script="latin", honorifics=True),
    # ---- Polish: Latin with ogonki, „…”, longer than English
    "pl": Target(
        "pl", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("en_comic", "en_comic_italic", "en_comic_light", "en_comic_light_italic", "en_shout", "en_round", "en_sans",
               "en_condensed", "en_heavy", "en_serif"), size_factor=0.87, caps=True,
        sfx_style="a short Polish sound word (BUM!, TRZASK!, ŁUP!)",
        rules="- Polish: neutral, spoken Polish. ty between friends, family and children; pan / pani for strangers, "
              "elders, bosses and customers (and the verb in the third person); keep each pair's choice from page to page "
              "and never mix ty and pan in one line. Spoken lines use natural Polish word order.\n"
              "- Write every Polish letter (ą ć ę ł ń ó ś ź ż), also inside a name; never replace one with a plain Latin "
              "letter.\n"
              "- Quotes: „ and ” (low-9 opening, high-9 closing), nested » «; a line that is one whole quotation loses its "
              "brackets. A speech line may start with an em dash and a space (— ).\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first (김민수 -> Min-su Kim); well-known places in their usual Polish form (Stany Zjednoczone, Tokio). "
              "Titles: pan / pani, pani for a woman by the scene.\n"
              "- Punctuation half-width: , . ! ? ... ; never the full-width 。 、 ！ ？ or the Japanese 〜. Numbers in Arabic "
              "digits; a decimal comma. Never hyphenate a word at a line end.\n"
              "- Polish runs longer than English: cut filler first (bardzo, naprawdę, po prostu), never a fact, a name or a "
              "call.\n"
              "- Honorifics: {honorifics}",
        labels=("dymek", "dymki", "kadr", "podpis", "legenda", "napis", "onomatopeja", "efekt dźwiękowy", "narracja",
                "dialog"),
        small_factor=0.55, script="latin", honorifics=True),
    # ---- Ukrainian: Cyrillic, «…», ти / ви, no hyphenation
    "uk": Target(
        "uk", direction="horizontal", directions=("horizontal",), wrap="words",
        fonts=("ru_comic", "ru_comic_italic", "ru_comic_light", "ru_comic_light_italic", "ru_shout", "ja_shout", "ja_sfx",
               "en_round", "en_sans", "en_heavy", "en_condensed", "en_serif"), size_factor=0.9, caps=False,
        sfx_style="a short Ukrainian sound word in Cyrillic (БАМ!, ХЛОП!, ШШШ)",
        rules="- Ukrainian: write Ukrainian, never Russian with swapped letters. ти between friends, family and children; "
              "ви for strangers, elders, bosses and customers; keep each pair's choice from page to page. Use і ї є ґ and "
              "the apostrophe ’ (U+2019) where Ukrainian has them (м’ята, п’ять); never ы э ё ъ.\n"
              "- Quotes: « and » (nested „ “ ); a line that is one whole quotation loses its brackets. A speech line may "
              "start with an em dash and a space (— ).\n"
              "- Names: Japanese names in Polivanov (Кэнта, Сакура), Korean names in Revised Romanisation transliterated "
              "by the Ukrainian rule, the given name first (김민수 -> Мін-су Кім); well-known places in their usual "
              "Ukrainian form (США, Токіо).\n"
              "- Punctuation half-width: , . ! ? ... ; never the full-width 。 、 ！ ？ or the Japanese 〜. Numbers in Arabic "
              "digits; a decimal comma. Never hyphenate a word at a line end.\n"
              "- Ukrainian runs longer than English: cut filler first, never a fact, a name or a call.\n"
              "- Honorifics: {honorifics}",
        labels=("бульбашка", "бульбашки", "кадр", "підпис", "легенда", "напис", "звуконаслідування", "звук", "розповідь",
                "діалог"),
        small_factor=0.58, script="cyrillic", honorifics=True),
    # ---- Vietnamese: Latin with stacked marks, NFC, shorter than English
    "vi": Target(
        "vi", direction="horizontal", directions=("horizontal",), wrap="words",
        # only faces that hold every stacked mark: no italic or "thin" key (the Latin italics hold 5-6 of the 52 marks,
        # so they would mix faces inside a word). en_round / en_sans / en_heavy are machine faces, tried after these.
        fonts=("vi_comic", "vi_comic_light", "vi_shout", "en_round", "en_sans", "en_heavy", "en_condensed", "en_serif"),
        size_factor=0.92, caps=True,
        sfx_style="a short Vietnamese sound word (BÙM!, RẦM!, BỐP!)",
        rules="- Vietnamese: neutral, spoken Vietnamese. bạn between friends and people of the same age; anh / chị / em "
              "and ông / bà / cô / chú by age and relationship, as the scene shows; keep each pair's choice from page to "
              "page. Spoken lines use natural Vietnamese word order.\n"
              "- Write the tone marks on every word that has one (ạ ả ấ ầ ẩ ẫ ậ ắ ằ ẳ ẵ ặ ẹ ẻ ẽ ế ề ể ễ ệ ị ọ ỏ ố ồ ổ ỗ ộ ớ "
              "ờ ở ỡ ợ ụ ủ ứ ừ ử ữ ự ỳ ỵ ỷ ỹ) and đ; the text is NFC. Never drop a mark to fit a line.\n"
              "- Names: Japanese names in Hepburn (Kenta, Sakura), Korean names in Revised Romanisation, the given name "
              "first (김민수 -> Min-su Kim); well-known places in their usual Vietnamese form (Hoa Kỳ, Tokyo).\n"
              "- Punctuation half-width: , . ! ? ... and quotes “ ”; never the full-width 。 、 ！ ？ or the Japanese 〜. "
              "Numbers in Arabic digits; a decimal comma.\n"
              "- Vietnamese is usually shorter than English: keep the line about the source's length, never pad it.\n"
              "- Honorifics: {honorifics}",
        labels=("bong bóng", "khung", "chú thích", "lời dẫn", "phụ đề", "hiệu ứng âm thanh", "tượng thanh", "hội thoại"),
        small_factor=0.62, script="latin", honorifics=True),
}

# What to do with -san / 씨 / 선배 and the like (project option "honorifics"). The option applies to every target written
# in Latin or Cyrillic letters (English, Spanish, Portuguese, German, Russian); Chinese has no honorific suffixes of this
# kind, and Japanese / Korean keep their own (さん / 씨), so the option is not offered there.
# The keys are the option's values; the texts are written per target language (English keeps the wording it always had).
HONORIFICS = {
    "en": {
        "drop": "drop Japanese / Korean honorifics and titles of address or turn them into natural English (Mr., Ms., sir, "
                "first names) as the relationship suggests.",
        "keep": "keep name honorifics in romanised form (-san, -kun, -chan, -senpai, -ssi, oppa, sunbae) as fans of the "
                "original would expect.",
    },
    "es": {
        "drop": "drop Japanese / Korean honorifics and titles of address or turn them into natural Spanish (señor / señora, "
                "don / doña, the first name) as the relationship suggests; never write -san, -kun, -chan, -sama, -ssi, -nim or 씨.",
        "keep": "keep name honorifics in romanised form (-san, -kun, -chan, -senpai, -ssi, oppa, sunbae) as fans of the "
                "original would expect.",
    },
    "pt": {
        "drop": "drop Japanese / Korean honorifics and titles of address or turn them into natural Portuguese (senhor / "
                "senhora, dona, the first name) as the relationship suggests; never write -san, -kun, -chan, -sama, -ssi, -nim or 씨.",
        "keep": "keep name honorifics in romanised form (-san, -kun, -chan, -senpai, -ssi, oppa, sunbae) as fans of the "
                "original would expect.",
    },
    "de": {
        "drop": "drop Japanese / Korean honorifics and titles of address or turn them into natural German (Herr / Frau, "
                "the first name) as the relationship suggests; never write -san, -kun, -chan, -sama, -ssi, -nim or 씨.",
        "keep": "keep name honorifics in romanised form (-san, -kun, -chan, -senpai, -ssi, oppa, sunbae) as fans of the "
                "original would expect.",
    },
    "ru": {
        "drop": "drop Japanese / Korean honorifics and titles of address or turn them into natural Russian (господин / "
                "госпожа, the first name and patronymic where it tells the reader who is speaking) as the relationship "
                "suggests; never write -san / -сан, -kun / -кун, -chan / -тян, -sama / -сама, -ssi / -сси or -nim.",
        "keep": "keep name honorifics in Cyrillic letters (-сан, -кун, -тян, -сэмпай, -сси, оппа, сонбэ) as Russian fans "
                "of the original expect.",
    },
}
# the option's values, wherever a list of them is needed (store.py, jobs.py, /api/info)
HONORIFIC_VALUES = tuple(HONORIFICS["en"])


def honorifics_text(dst, value):
    """The honorifics instruction for this target and option value; English's wording for a target without the option."""
    texts = HONORIFICS.get(dst) or HONORIFICS["en"]
    return texts.get(value) or texts["drop"]


def source(code):
    return SOURCES.get(code, SOURCES[DEFAULT_SRC])


def target(code):
    return TARGETS.get(code, TARGETS[DEFAULT_DST])


def offered_fonts(code, shipped_only=False):
    """The fonts of a target language that are installed here, in the profile's order (all of them when none is found,
    so the pickers are never empty).

    `shipped_only` = a build that letters with the shipped fonts only: only a key whose own file is in this repo's
    `fonts/` folder counts, because such a machine has no system fonts. Without it the local server offers the fonts of
    the machine too, which is what a desktop user can actually letter in."""
    from .worker import fonts as _fonts
    fs = TARGETS[code].fonts
    have = _fonts.shipped if shipped_only else _fonts.installed
    return tuple(k for k in fs if have(k)) or fs


def default_font(code, shipped_only=False):
    """A target language's default font: the first of its fonts that is installed.

    `shipped_only` (the shipped fonts only): a profile key counts when it ships **or** its shipped stand-in does, so Korean's `round` —
    which has no file of its own in fonts/ — still defaults to the shipped Nanum Gothic Bold (`gothic_shipped`), as it
    did before, instead of jumping to the first key that happens to ship (`hand`, Gaegu handwriting)."""
    if not shipped_only:
        return offered_fonts(code)[0]
    from .worker import fonts as _fonts
    offered = offered_fonts(code, True)
    for k in TARGETS[code].fonts:
        if _fonts.shipped(k) and k in offered:
            return k
        st = _fonts.stand_in(k)
        if st and st in offered and _fonts.shipped(st):
            return st
    return offered[0]


def all_labels():
    """Every piece-kind label in every language (the model may answer with a label of the source language too)."""
    out = []
    for t in TARGETS.values():
        out += [x for x in t.labels if x not in out]
    return tuple(out)


def describe(shipped_only=False):
    """The profiles as plain data for GET /api/info (the page builds its pickers from this).

    `shipped_only`: the shipped fonts only (see `offered_fonts`) — the local server answers with every font `installed()`
    finds."""
    from .worker import fonts as _fonts   # late import: the page-facing labels live with the font files
    return {
        "langs": {c: {"name": NAMES[c], "native": NATIVE[c],
                      "script": TARGETS[c].script, "spaces": TARGETS[c].spaces,
                      "source": ({"page_rtl": SOURCES[c].page_rtl, "strip_ratio": SOURCES[c].strip_ratio,
                                  "ocr": list(SOURCES[c].ocr), "honorifics": bool(SOURCES[c].honorifics)}
                                 if c in SOURCES else None),
                      "target": {"direction": TARGETS[c].direction, "directions": list(TARGETS[c].directions),
                                 "fonts": {k: _fonts.label(k) for k in offered_fonts(c, shipped_only)},
                                 "default_font": default_font(c, shipped_only),
                                 "css": {k: _fonts.css(k) for k in offered_fonts(c, shipped_only)},
                                 "size_factor": TARGETS[c].size_factor, "caps": TARGETS[c].caps,
                                 "honorifics": TARGETS[c].honorifics}}
                  for c in LANGS},
        "faces": _fonts.faces(),      # the shipped fonts, for the page's @font-face rules (GET /fonts/<file>)
        "pairs": [list(p) for p in pairs()],
        "sources": list(SRC_LANGS),
        "default": {"src": DEFAULT_SRC, "dst": DEFAULT_DST},
        "honorifics": list(HONORIFIC_VALUES),
    }
