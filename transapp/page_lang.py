# SPDX-License-Identifier: AGPL-3.0-only
"""Do the pages speak another language than the one that was chosen for them? (pure: no model, no file)

While a project's first pages are read, their speech balloons are looked at (worker/lang_look.py): when they are clearly in
another language than the project's page language, the run rests and the person is asked once, "Change to <found> and
continue" or "Keep <chosen>" (Jobs.answer_lang). Rather silent than wrong: a question on a project that is right costs the
person more than a missed one.

A balloon is read by up to three small readers, each of which writes only the letters it knows:
  wide  Latin letters, kana, Han (paddle-en)     hang  Hangul (paddle-ko)     cyr  Cyrillic (paddle-ru)
`voice` says which script one balloon surely is in, `verdict` which language the pages surely are in, or nothing. Only
speech balloons are given to it (no sign, no sound effect: a Japanese comic has English ones, a Korean edition keeps the
Japanese ones).
"""
import unicodedata

MIN_LETTERS = 4      # a balloon with fewer letters of a script says nothing ("OK", "?!", a name's initial)
SURE = {"kana": 0.62, "han": 0.72, "lat": 0.80, "hang": 0.72, "cyr": 0.80}   # the reader's own certainty, per script
ALONE = 0.75         # … and what one reader alone must reach to end the look before the others are asked (the kana reader took a
                     # long Korean line for Japanese at 0.64; on Japanese pages it is surer than this nearly always)
MOSTLY = 0.75        # so much of a balloon's letters must be of the script
BALLOONS = 3         # so many balloons must surely be in the other script
PAGES = 5            # the pages with balloons that are looked at …
FIRST = 10
PER_PAGE = 8         # the most balloons of a page (the biggest)
OWN = {"ko": ("hang",), "zh-hans": ("han",), "zh-hant": ("han",), "ru": ("cyr",), "uk": ("cyr",)}
READER = {"kana": "wide", "han": "wide", "lat": "wide", "hang": "hang", "cyr": "cyr"}


def script(c):
    o = ord(c)
    if 0x3041 <= o <= 0x30ff and o not in (0x30fb, 0x30fc) or 0x31f0 <= o <= 0x31ff:
        return "kana"
    if 0xac00 <= o <= 0xd7a3 or 0x1100 <= o <= 0x11ff or 0x3130 <= o <= 0x318f:
        return "hang"
    if 0x4e00 <= o <= 0x9fff or 0x3400 <= o <= 0x4dbf:
        return "han"
    if 0x400 <= o <= 0x52f:
        return "cyr"
    return "lat" if c.isalpha() and o < 0x2000 else ""


def letters(text):
    n = {}
    for c in text or "":
        k = script(c)
        if k:
            n[k] = n.get(k, 0) + 1
    return n


def voice(reads):
    """reads = {"wide": (text, certainty), "hang": …, "cyr": …} of one balloon -> its script, or "" (not sure).
    Japanese = any kana among kana + Han: "kana"; Han alone: "han"."""
    best = []
    for r, (text, sure) in reads.items():
        n = letters(text)
        total = sum(n.values())
        if not total:
            continue
        mine = {k: v for k, v in n.items() if READER[k] == r}
        if r == "wide" and mine.get("kana"):   # kanji stand among the kana
            mine["kana"] += mine.pop("han", 0)
        for k, v in mine.items():
            if v >= MIN_LETTERS and v >= MOSTLY * total and sure >= SURE[k]:
                best.append((sure * v, sure, k))
    if not best:
        return ""
    best.sort(reverse=True)
    if len(best) > 1 and best[1][1] > best[0][1] - 0.08:   # two readers are both sure: nobody is
        return ""
    return best[0][2]


def voiced(reads):
    """(script, text) of one balloon: `voice` and what its reader wrote."""
    k = voice(reads)
    return k, reads[READER[k]][0] if k else ""


# words of a few letters that are everywhere in one language and in none, or few, of the others (without their accents,
# as a reader that has not the letter writes them)
WORDS = {
    "en": "the you and what this that is it my me your with have don't i'm it's not we are was he she they for be do can't of him his her "
          "will just about know there how who why them then would could should",
    "es": "que no el los las una por con para mi tu eso esta pero como muy yo te se es donde ahora aqui bien nada porque",
    "pt": "que nao voce uma com para meu minha isso esta mas como muito eu se por aqui agora bem nada seu ele ela dos das foi",
    "fr": "je tu le les des est pas que qui une c'est j'ai vous nous mais dans pour avec sur ce ca mon ton il elle ne moi toi",
    "de": "ich du der die das und ist nicht ein eine mir mich dir dich was wir sie mit auf den es war aber noch auch so wie",
    "it": "che non il la di un una per con sono mi ti e lo gli della questo ma come piu io tu sei ho hai qui cosa perche",
    "pl": "nie to sie jest co na ze ja ty mnie jak ale tak czy mi do ci za jestem tego juz moj moja gdzie tylko dla bardzo",
    "id": "aku kamu yang tidak ini itu di dan ada apa kau dia akan sudah saja ke dengan untuk bisa jangan kita mau lagi dari",
    "vi": "toi khong la co ban cua nay anh em cai gi mot nguoi da duoc cho nhung va chung ta minh ong sao day roi con se",
}
WORDS = {k: frozenset(v.split()) for k, v in WORDS.items()}
MARKS = {"es": "ñ¿¡", "pt": "ãõ", "de": "ßäöü", "pl": "łąęśźżćń", "vi": "ơưđạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ", "fr": "êœçèùûî"}
ONLY = {   # characters that only one of the two Chinese ways of writing has
    "zh-hans": frozenset("们这说么个来对时会没过还让给谁请话吗开关门问间见现发动国学习样东车马鸟鱼长张当虽气电脑书写画乐欢爱听读认识觉应该难边进远运达从众优伤价儿几岁师带帮"),
    "zh-hant": frozenset("們這說麼個來對時會沒過還讓給誰請話嗎開關門問間見現發動國學習樣東車馬鳥魚長張當雖氣電腦書寫畫樂歡愛聽讀認識覺應該難邊進遠運達從眾優傷價兒幾歲師帶幫"),
    "ru": frozenset("ыэъё"), "uk": frozenset("іїєґ"),
}


def _plain(w):
    return "".join(c for c in unicodedata.normalize("NFD", w.replace("đ", "d").replace("ł", "l").replace("ß", "ss"))
                   if not unicodedata.combining(c))


def latin(texts):
    """The one language the Latin text surely is in, or ""."""
    words = []
    for t in texts:
        t = "".join(c if c.isalpha() or c in "'’" else " " for c in (t or "").lower().replace("’", "'"))
        words += [w.strip("'") for w in t.split()]
    words = [w for w in words if w]
    if len(words) < 6:
        return ""
    plain = [_plain(w) for w in words]
    score = {k: sum(1 for w in plain if w in ws) for k, ws in WORDS.items()}
    joined = "".join(words)
    for k, ms in MARKS.items():   # (no more than its words: Swedish and Finnish are full of ä and ö, Italian of è)
        score[k] += min(score[k], 2 * sum(1 for c in joined if c in ms))
    top = sorted(score.items(), key=lambda x: -x[1])
    a, b = top[0], top[1]
    return a[0] if a[1] >= 4 and a[1] >= 1.6 * b[1] and a[1] >= 0.12 * len(words) else ""


def _of_two(texts, a, b):
    t = "".join(texts).lower()
    na, nb = sum(1 for c in t if c in ONLY[a]), sum(1 for c in t if c in ONLY[b])
    if na >= 2 and na >= 4 * nb:
        return a
    return b if nb >= 2 and nb >= 4 * na else ""


def language(kind, texts):
    if kind == "kana":
        return "ja"
    if kind == "hang":
        return "ko"
    if kind == "han":
        return _of_two(texts, "zh-hans", "zh-hant")
    if kind == "cyr":
        return _of_two(texts, "ru", "uk")
    return latin(texts)


def verdict(src, dst, said):
    """said = [(script, text)] of each balloon looked at (`voice`; "" = not sure). -> the language the pages surely are in
    when it is another than `src`, else "". One balloon that surely speaks the chosen language's script is enough to stay
    silent, and so are a language that cannot be named, one of the same script (English / Spanish), and the language the
    project is translated into (there is nothing to change to)."""
    own = own_scripts(src)
    n = {}
    for k, _ in said:
        if k:
            n[k] = n.get(k, 0) + 1
    kind = max(n, key=lambda k: n[k]) if n else ""
    if not kind or n[kind] < BALLOONS or any(k in own for k in n):
        return ""
    lang = language(kind, [t for k, t in said if k == kind])
    return lang if lang not in ("", src, dst) else ""


def own_scripts(src):
    """The scripts a balloon of this language is in. Japanese: a balloon with kana (one of Han letters alone says nothing for
    it: a Chinese comic is full of them)."""
    return ("kana",) if src == "ja" else OWN.get(src, ("lat",))
