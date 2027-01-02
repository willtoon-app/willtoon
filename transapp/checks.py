# SPDX-License-Identifier: AGPL-3.0-only
"""Plain checks of one translated line (no model): empty, echoed, wrong script, a label leak, far too long or too short,
punctuation of the wrong language. Used by the translate stage to ask again for the lines that failed (jobs.py) and by the
project scoring tool (tests/e2e/score_project.py). A check names a suspicion; it never changes a line itself.

Every rule that depends on a language asks the profile (langs.TARGETS[dst].script / .spaces / .fullwidth_marks), not the
language code: the six Latin-script targets share the Latin rules, the Cyrillic target has its own, and the two Chinese
targets differ in the character forms alone (the Simplified / Traditional pair table).
"""
import difflib
import operator
import re
import unicodedata

from . import art_text, langs

# What one page may hold. A person's edit past it is refused when it is made (jobs._page_holds), a model's text past it is no
# answer: so a project this app saved can always be opened again (projfile.py holds a file to the same numbers). The time of
# the checks grows with the square of them.
LINE_MOST = 10000      # letters of one text (an edit takes 2,000: jobs.TR_MAX); a model that writes more goes round in circles
PAGE_LETTERS = 50000   # … of all texts of one kind on a page (a page of a novel has 2,000)
PAGE_LINES = 1000      # … and its lines (a person adds no text box past jobs.MANY_UNITS)
TEXTS = ("src", "src_finder", "src_read", "src_ocr", "tr", "ko")   # a line's or a block's texts


def page_letters(rows, key, but=None):
    """How many letters the texts `key` of a page's lines (or blocks) have together, the row `but` aside."""
    return sum(len(r.get(key) or "") for r in rows if r is not but and isinstance(r, dict))


def fit_page(rows):
    """A reader's or a translator model's texts of one page held to what a page may hold: a text past LINE_MOST, and each one
    that has no room left in PAGE_LETTERS, is taken out (as if no answer had come). -> how many."""
    n = 0
    for key in TEXTS:
        left = PAGE_LETTERS
        for r in rows:
            k = len(r.get(key) or "")
            if k > min(LINE_MOST, left):
                r[key] = ""
                n += 1
            else:
                left -= k
    return n


HARD = ("empty", "echo", "source_script", "foreign_script", "no_target_script", "no_letters", "label", "mixed",
        "stray_latin", "source_lang", "dropped")   # worth asking the model again; so is "name:<spelling>" (a glossary
                                                   # name left out, see name_faults)
# The English rule of the base, unchanged: a Latin suffix joined by a hyphen or a space (Kenta-san, Kenta san).
_HONORIFIC_EN = re.compile(r"(?i)(?:-| )(san|kun|chan|sama|senpai|sensei|ssi|nim|sunbae|hyung|oppa|noona|unnie)\b")
# Spanish / Portuguese / German / Russian: only a hyphen and a name before it. A space is no suffix there — «с ним»,
# «она сама» and «San Juan» are everyday words and places, not a name with an honorific — and «сси» is Korean
# 씨 in Cyrillic, which polish drops (N1b).
_HONORIFIC_NAME = r"[A-ZÀ-ÞА-ЯЁ][A-Za-zÀ-ÿА-яЁё']*(?:-[A-Za-zÀ-ÿА-яЁё']+)?"
_HONORIFIC_OTHER = re.compile(r"\b%s-(?i:kun|san|chan|sama|dono|tan|ssi|nim|sunsaeng|seonbae|oppa|hyung|noona|unnie"
                              r"|кун|сан|тян|чан|сама|доно|сэмпай|семпай|сенсей|сси|ним|оппа|сонбэ)\b(?!-)"
                              % _HONORIFIC_NAME)
_HONORIFIC_KO = re.compile(r"[가-힣]{2,}\s?(상|짱|쨩|사마|쿤)(?![가-힣])")
_FULL_LATIN = {c: c - 0xFEE0 for c in (*range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B))}
# a numbered label ("1. Hello", "2) yes", "3) 10 minutes later"): a colon or a full stop is a label's mark unless a digit is
# glued to it, so a clock is no label ("7:15", "21:15 Uhr", "4.30pm", "3.5 km"); the lookahead sits against the mark, not
# after the space, so "2. 7:15 AM" is still a label. ) and ] are marks either way.
_ID_HEAD = re.compile(r"^\s*(?:id\s*)?\d{1,3}\s*(?:[:.](?!\d)|[)\]])\s*\S")
_MIXED = re.compile(r"[가-힣ぁ-ゖァ-ヺー][a-z]{2,}")          # 모건하son, ミラly (Latin before them is normal: TV에서, Tシャツ)
_JOIN = re.compile(r"[|｜•●▪]")
_JOIN_SRC = re.compile(r"[|｜•●▪·・]")   # a source with list dots may become a list
_HANGING_JA = re.compile(r"[をへ]\s*$")
_DIGITS = {c: c - 0xFF10 + 0x30 for c in range(0xFF10, 0xFF1A)}
_CJK_HAN = "\u3400-\u9fff\uf900-\ufaff"   # Han characters (extension A and the compatibility block too)


_UNITS = {"万": 10 ** 4, "만": 10 ** 4, "千": 1000, "천": 1000, "百": 100, "백": 100, "億": 10 ** 8, "억": 10 ** 8, "割": 10}
# a written-out number (3万5千, 2억, 35,000 cut down): the lookbehind starts a try only at a run's first digit, so a
# long run of digits is walked once instead of from every position inside it (which was quadratic and cost 1 s at 18,000)
_UNIT_RUN = re.compile(r"(?<![0-9])(?:[0-9]+[万만千천百백億억割])+[0-9]*")


def numbers(text):
    """The numbers printed in a text, as digit strings (full-width digits read as digits, thousands commas dropped; an
    OCR "O" between digits read as 0), plus the value of a number written with 万 / 千 / 만 / 천 / 割 (３万８千 = 38000)."""
    t = (text or "").translate(_DIGITS)
    t = re.sub(r"(?<=[0-9])[Oo]|[Oo](?=[0-9])", "0", t)
    out = [re.sub(r"\D", "", m) for m in re.findall(r"[0-9](?:[0-9,]*[0-9])?", t)]
    for run in _UNIT_RUN.findall(re.sub(r"(?<=[万만千천百백億억])\s+(?=[0-9])", "", t.replace(",", ""))):   # 3만 8천
        groups = re.findall(r"([0-9]+)([万만千천百백億억割]?)", run)
        # a digit group past 15 digits is no written-out number (and Python refuses int() of 4,300+ digits): the run adds
        # no total, so a line of page text can never fail the project (its plain digit strings are kept above)
        if any(len(num) > 15 for num, _unit in groups):
            continue
        total = 0
        for num, unit in groups:
            total += int(num) * _UNITS.get(unit, 1)
        out.append(str(total))
    return out


# thousands as a group separator in any of the three ways a page writes one: 1,000 / 1.000 / 1 000 (and the narrow
# no-break space a typesetter uses)
_THOUSANDS = re.compile(r"(?<!\d)\d{1,3}(?:[,.\u00a0\u202f ]\d{3})+(?!\d)")
_AFTERNOON_WORDS = ("오후", "午後", "下午", "pm", "p.m.")
_MORNING_WORDS = ("오전", "午前", "上午", "am", "a.m.")


def _plainer(text):
    """A text with a thousands separator dropped (`1,000` / `1.000` / `1 000` -> `1000`), so the numbers of a line and of
    its source are compared the same way whichever one writes the separator."""
    return _THOUSANDS.sub(lambda m: re.sub(r"\D", "", m.group(0)), text or "")


def _clock_hours(src):
    """(hour, afternoon?) for a clock's source, else None.

    An afternoon clock's hour may be printed as hour + 12 by a line that writes the time on the 24-hour clock
    (오후 9:15 -> 21:15), and a 24-hour source's hour as hour - 12 by a line that names the half of the day (21:15 -> 9:15 PM).
    The second needs no AM / PM word in the source: a bare hour of 13 – 23 is the afternoon on the 24-hour clock already.
    A morning clock (AM, 1 – 11) has no other form: its hour is the same on both clocks."""
    t = " ".join((src or "").split())
    low = t.lower()
    pm = any(w in low for w in _AFTERNOON_WORDS)
    am = any(w in low for w in _MORNING_WORDS)
    m = re.search(r"(\d{1,2})\s*[:.]\s*\d{2}", t)
    if not m:
        return None
    hour = int(m.group(1))
    if not (pm or am):
        # a bare 24-hour source: its hour is the afternoon's own, so a line may write 9:15 PM for 21:15
        return (hour, True) if 13 <= hour <= 23 else None
    return hour, pm


def _number_alts(n, clock):
    """The digit strings that count as printing the source number `n` (itself, and the other half of the day's hour)."""
    out = {n}
    if not clock:
        return out
    hour, pm = clock
    try:
        v = int(n)
    except ValueError:
        return out
    if v != hour:
        return out
    if pm and v < 12:
        out.add(str(v + 12))
    elif v >= 13:
        out.add(str(v - 12))
    return out


def shift_faults(pairs):
    """["shift"] for each unit in `pairs` = [(source, line), …] (one page's lines, in reading order) that looks like a
    neighbour's translation: its source prints a number that its own line does not print, while a line next to it prints
    that number. A model that splits one numbered piece (a name and a message read as one unit) hands every later piece the
    next one's line, so a timestamp ends up in the reply box and the reply in the balloon; the line count is unchanged, so
    nothing else notices.

    Kept narrow, since a wrong guess costs a request: only digits count (`numbers`), so a number written as a word (seven,
    일곱, 七年) or a clock's leading zero is no evidence either way; the number must be absent from its own line and printed
    by a line next to it, and that line must have no digits of its own. Both sides are compared the same way: a thousands
    separator is dropped before the numbers are read (1,000 / 1.000 / 1 000 are one number), and a line's numbers are
    compared one by one, never by joining them ("3" and "14" are not 314). An afternoon clock counts as its hour or the
    24-hour form of it (오후 9:15 is 21:15). -> a list of indices into `pairs`, in order."""
    # both sides are read the same way: thousands separators dropped first (1,000 / 1.000 / 1 000 -> 1000), then the
    # numbers of the text, so a number compares equal however its page writes a separator
    num = [numbers(_plainer(s)) for s, _t in pairs]
    have = [numbers(_plainer(t)) for _s, t in pairs]
    clocks = [_clock_hours(s) for s, _t in pairs]
    def prints(i, n, wanted_for=None):
        """Does line `i` print the number `n` — as one of its own numbers, or as part of a written-out number (45,000 counts
        as printed in ４万５０００)? Numbers are compared one by one, never by joining a line's numbers: "3" and "14" are not
        the number 314.

        `wanted_for` is the piece whose number is looked for: a clock's other form of the day (오후 9:15 as 21:15) is only a
        form of *that* piece's hour, so it comes from the looked-for piece's source, not from the line's own (a line that
        happens to be a clock itself must not lend its half of the day to someone else's number)."""
        who = i if wanted_for is None else wanted_for
        for a in _number_alts(n, clocks[who]):
            if any(a == g or (len(a) > 2 and a in g) for g in have[i]):
                return True
        return False
    def whole(nums):
        """A written-out number with a unit is one number, not its parts: 3만 is 30000 (not 3 and 30000), ３万８千 is 38000
        (not 3, 8 and 38000). A part that another number of the same text begins with is dropped, so the piece and its
        neighbour are compared on the number a person reads."""
        return [n for n in nums if not any(m != n and len(m) > len(n) and m.startswith(n) for m in nums)]
    out = []
    for i, (mine, got) in enumerate(zip(num, have)):
        mine = whole(mine)
        # every number of the piece must be missing from its own line: one printed of two ("say 1" for a source with 1
        # and 2) is a reworded line, not a neighbour's
        if not mine or any(prints(i, n) for n in mine):
            continue
        # a neighbouring line must print them all, and must have no digits of its own: in a shift the line lands on a piece
        # whose source has none, while a page whose model numbered its lines in order prints digits on every piece
        near = [j for j in (i - 1, i + 1) if 0 <= j < len(pairs)]
        if any(all(prints(j, n, i) for n in mine) and not num[j] for j in near):
            out.append(i)
    return out


# a source that is only a clock: digits with a ":" or ".", at most with one AM / PM word in front (or after, in a language
# that writes it so). The words are the three source languages' own, since the source side is what prints the digits here
_CLOCK_AMPM = {
    "ko": ("오전", "오후"), "ja": ("午前", "午後"), "en": ("am", "pm", "a.m.", "p.m."),
}
_CLOCK_TAIL = re.compile(r"^(\d{1,2})\s*[:.]\s*(\d{2})$")


def clock_text(text, src_lang):
    """The digits of a clock-only source (`4:30`, `오후 2:15`, `2.15 pm`, `午後4:30`, `4:30pm`), or None when the text is
    anything else.

    A colon always counts (a time of day reads that way in every language here). A full stop counts only beside an AM / PM
    word, because without one `12.25`, `3.14` and `9.99` are a number, a date or a price, not a clock. The AM / PM word may
    be glued to the digits (`午後4:30`) or set off by a space (`2.15 pm`), before or after them."""
    t = " ".join((text or "").split()).strip()
    words = _CLOCK_AMPM.get(src_lang) or ()
    had_word = False
    for w in sorted(words, key=len, reverse=True):
        low, wl = t.lower(), w.lower()
        if low.startswith(wl):
            t, had_word = t[len(w):].strip(), True
            break
        if low.endswith(wl):
            t, had_word = t[:-len(w)].strip(), True
            break
    if not had_word:
        # a dotted abbreviation some pages space out: "p. m.", "a. m." (the dots are part of the word, not a separator)
        for w in words:
            if "." not in w:
                continue
            spaced = r"\s*".join(re.escape(part) for part in w)
            m2 = re.search(r"(?:^|\s)(" + spaced + r")\s*$", t, re.I)
            if m2:
                t, had_word = t[:m2.start()].strip(), True
                break
    m = _CLOCK_TAIL.match(t)
    if m and (m.group(0).count(":") or m.group(0).count(".") and had_word):
        return (m.group(1), m.group(2))
    return None


def clock_faults(pairs, src_lang):
    """["clock"] for each unit in `pairs` = [(source, line), …] whose source is a clock and whose own line prints no digit:
    the model read the time as words ("half past four") or lost it. The digits are what a reader looks for on a clock, so
    this is a fault like a shift and the page is asked again. -> the indices, in order."""
    out = []
    for i, (s_, t_) in enumerate(pairs):
        if not clock_text(s_, src_lang):
            continue
        # the line may print the time on the 24-hour clock although the source names the half of the day (오후 9:15 -> 21:15):
        # that is the digits kept, not lost
        if numbers(t_):
            continue
        out.append(i)
    return out


def new_numbers(src, tr):
    """The numbers of three or more digits in a line that its source does not print (part of a source number counts as
    printed: 45,000 -> ４万５０００). Only when the source has digits itself: a source that writes a number in words or
    kanji may rightly become digits; two-digit numbers are left alone (a month: October -> 10월)."""
    have = numbers(src)
    if not have:
        return []
    return [n for n in numbers(tr) if len(n) >= 3 and not any(n in s for s in have)]


# ---------------------------------------------------------------- a sentence lost from a line
# The end of a sentence: a run of ! ? (also the double marks), 。 or ｡. A single . / ． counts only in the places below,
# because a decimal, a date and an abbreviation all wear one. Ellipses (… ‥ ...) and ~ 〜 are pauses, not ends.
_SENT_END = "!?！？‼⁉"
_SENT_STOP = "。｡"
_SENT_DOT = ".．"
# closing quotes and brackets stay with the sentence they close
_SENT_CLOSE = "\"'”’»」』)）]】｝〕〉》"
# A full stop after one of these words is no sentence end (a Latin / Cyrillic source): a title, an abbreviation, a
# number's label. Compared without the dot, in lower case; a one-letter word before a dot is no end either (U.S., e.g.).
_ABBREV_WORDS = frozenset((
    "mr mrs ms dr dra sr sra srta jr prof st etc vs hr fr usw bzw nr no vol pag pág cap art fig "
    # Spanish / Portuguese address and number labels
    "ud uds dña núm nº exc lic ing arq tel av avda cía dcha izda "
    # Russian address
    "ул г гг др им т п см тыс млн").split())


def _latin_letter(ch):
    """A Latin letter (ASCII or accented, the Vietnamese tone letters ạ ặ ồ … of Latin Extended Additional included): a full
    stop before one runs the word on (www.x, 3.5km), not a sentence end."""
    return bool(ch) and (ch.isascii() and ch.isalpha() or 0x00C0 <= ord(ch) <= 0x024F or 0x1E00 <= ord(ch) <= 0x1EFF)


# The German words a date or a rank follows: "am 3. Mai", "vom 1. bis 3. Mai", "der 1. Platz", "die 2. Runde",
# "den 21. Juni", "dem 3. Kapitel", "des 1. Bandes". A dot after a number with one of these before it is an ordinal, not a
# sentence end. A four-digit number is never an ordinal, so "im Jahr 1999." is no example of this list: the word before
# the number there is "Jahr", which is not one of them. Their own name, so a change to one list never moves the other.
_DE_DATE_WORDS = frozenset("am im vom zum zur der die den dem des".split())
# The twelve months (and the common abbreviations): an ordinal before one is a date, whatever stands before the number.
_DE_MONTHS = frozenset((
    "januar februar märz maerz april mai juni juli august september oktober november dezember "
    "jan feb mär apr jun jul aug sep sept okt nov dez").split())


def _de_date_word_before(t, j):
    """True when the word that ends just before `j` is a German word a date or a rank follows ("am", "der")."""
    while j >= 0 and t[j].isspace():
        j -= 1
    end = j + 1
    while j >= 0 and t[j].isalpha():
        j -= 1
    return t[j + 1:end].casefold() in _DE_DATE_WORDS


def _de_month(t, k):
    """True when the word that begins at `k` is a German month name (or its usual abbreviation)."""
    j = k
    while j < len(t) and t[j].isalpha():
        j += 1
    return t[k:j].casefold() in _DE_MONTHS


def sentences(text, lang):
    """The segments of a text that hold a letter, one per sentence (a sentence end and the closing marks after it end a
    segment). Split after a run of ! ? ！ ？ ‼ ⁉, after 。 or ｡, and after a single . or ． when it is not between digits
    (0.5, 2011.3.18), not followed by a lower-case Latin letter or a digit (www.x, 3.5km), and not after a one-letter word
    or a short abbreviation in a Latin / Cyrillic language (Mr. Kim, U.S., ул.). Ellipses (… ‥ ...) and ~ 〜 are pauses:
    a segment may hold any number of them, and one that holds no letter (a line of dots, a sound word) is not counted.
    `lang` decides only whether the abbreviation rule applies (a Latin / Cyrillic profile)."""
    t = text or ""
    # The abbreviation rule reads a LATIN (or Cyrillic) TEXT, not a Latin target: a Korean or Japanese translation often
    # carries a Latin name, "Mr.", "Ph.D." or "a.m.", and splitting at it made one sentence read as two. The target's
    # script still decides the target's own marks below (ko / ja / zh have their own ends), so this changes nothing for
    # a line written wholly in the target's script.
    latin = langs.target(lang).script in ("latin", "cyrillic") or bool(
        sum(1 for ch in t if ch.isascii() and ch.isalpha()))
    out, start, i, n = [], 0, 0, len(t)
    while i < n:
        ch = t[i]
        cut = False
        if ch in _SENT_END:
            i += 1
            while i < n and t[i] in _SENT_END:      # !!! / ?! / ‼ are one end
                i += 1
            cut = True
        elif ch in _SENT_STOP:
            i += 1
            cut = True
        elif ch in _SENT_DOT:
            if ch == ".":                            # ... is a pause, and the run is skipped whole
                j = i
                while j < n and t[j] in _SENT_DOT:
                    j += 1
                if j - i >= 2:
                    i = j
                    continue
            prev = t[i - 1] if i else ""
            nxt = t[i + 1] if i + 1 < n else ""
            if prev.isdigit() and nxt.isdigit():
                i += 1
                continue
            if nxt.isdigit() or _latin_letter(nxt) and nxt.islower():
                i += 1
                continue
            # a German ordinal, but ONLY where German really writes one: a date ("Am 3. Mai", "der 21. Juni") or a rank
            # ("der 1. Platz"). The dot runs a sentence on when the word before the number is one that takes a date or a
            # rank, or when the word after it is a month. Every German sentence begins with a capital, so a bare "a number
            # and a capital" rule makes an age, a time or a score run on: "Er ist 12. Er geht noch zur Schule.",
            # "Wir treffen uns um 8. Sei bitte pünktlich.".
            if prev.isdigit() and lang == "de":
                k = i + 1
                while k < n and t[k].isspace():
                    k += 1
                if k < n and _latin_letter(t[k]) and t[k].isupper():
                    j = i - 1
                    while j >= 0 and t[j].isdigit():
                        j -= 1
                    if (i - 1 - j <= 2 and not (j >= 0 and t[j].isalnum())
                            and (_de_date_word_before(t, j) or _de_month(t, k))):
                        i = k
                        continue
            if latin and prev.isalpha():
                w, j = "", i - 1
                while j >= 0 and t[j].isalpha():
                    w = t[j] + w
                    j -= 1
                if len(w) == 1 or w.casefold() in _ABBREV_WORDS:
                    i += 1
                    continue
            i += 1
            cut = True
        else:
            i += 1
            continue
        if cut:
            while i < n and t[i] in _SENT_CLOSE:    # a closing quote or bracket belongs to the sentence it closes
                i += 1
            seg = t[start:i].strip()
            if any(c.isalpha() for c in seg):
                out.append(seg)
            start = i
    seg = t[start:].strip()
    if any(c.isalpha() for c in seg):
        out.append(seg)
    return out


def _substantial(seg, lang):
    """A source sentence long enough that losing it is a loss: at least 4 letters in a Hangul, kana or Han language, and
    at least 2 words and 6 letters in a Latin or Cyrillic one (a cry, a thank-you, a two-word answer is no loss)."""
    n = sum(1 for ch in seg or "" if ch.isalpha())
    if langs.target(lang).script in ("hangul", "kana", "han"):
        return n >= 4
    return n >= 6 and len([w for w in (seg or "").split() if any(ch.isalpha() for ch in w)]) >= 2


# A run of two or more of . ． 。 is one pause, not a sentence end: manga-ocr writes "…" as "．．．" and the informal zh
# writes "。。。" the same way (presets._DOTS reads the same set). Without this a pause between two clauses reads as a
# sentence end the translation is then wrongly said to have lost.
#
# The run takes only what is the PAUSE, never the sentence end after it: "そうか…。" trails off and then ends, and its
# full stop is the end. So a 。 or ． after a "…" is left standing, a "." after a "…" is left standing, and a run of 。。。
# is still one pause because every 。 there is the pause's own. Four dots are not that case: "I see...." takes all four,
# so "I see.... Well, I'm off then." is one sentence, and only "I see…." keeps the stop after its pause.
_PAUSE_RUN = re.compile(r"(?:。{2,}|[.．]{2,}|[…‥]+)")
# A sentence joined inside the line: a comma, semicolon, colon, dash or a pause, then a letter. It can stand for a
# sentence end the translator joined away ("Hold on, coming!" for two lines, "It happened, then I left"). Its own name:
# the module's _JOIN above is the list-dot fault, which has nothing to do with this.
_WORD_JOIN = re.compile(r"(?:[,;，、；：—–]|" + _PAUSE_RUN.pattern + r")(?=\s*[^\W\d_])")


def _pause_folded(text):
    """A text whose runs of pauses are one "…", so "待って．．．行かないで" is one sentence and not two."""
    return _PAUSE_RUN.sub("…", text or "")


def _em_positions(parts, lang):
    """Where each sentence but the last ends, as a share (0..1) of the whole text's em: a sentence boundary's place."""
    ems = [langs.text_em(x, lang) for x in parts]
    tot = sum(ems)
    if not tot:
        return []
    out, c = [], 0.0
    for e in ems[:-1]:
        c += e
        out.append(c / tot)
    return out


def _joined_at_boundary(source_parts, src_lang, tr_parts, dst_lang, bubble, tol=0.2):
    """How many of the missing sentence boundaries the line shows as a join: a merge the translator made on purpose
    ("잠깐만요. 지금 갈게요." -> "Hold on, coming!"). Only one join per missing sentence is counted, and only when it sits
    where the source's own boundary falls in the line's own em, and the line is long enough to hold what it kept plus what
    it joined (a terse line that translated only part of the source explains nothing: it is the shape of a loss too). A
    comma anywhere else (a list) explains nothing. A balloon's dialogue is written whole, so a source whose last segment has no sentence end is a running-on
    fragment only OFF a balloon (a caption, "… 2050. But the city")."""
    if not source_parts:
        return 0, False
    # A closed caption is not an open tail: the last segment's end mark is looked for BEFORE the closing marks, as
    # `sentences` does, so a caption ending '”' '」' ')' or 'ー' or '~' is closed by the stop just inside it, and only a
    # segment with no end mark at all (Korean narration often has none) runs on.
    tail = source_parts[-1].rstrip()
    while tail and tail[-1] in _SENT_CLOSE:
        tail = tail[:-1].rstrip()
    # The long-vowel mark ー ends a drawn-out ending (よねー, なー) but NOT a word: サッカー, パーティー and サーバー end in it
    # too, and a caption that runs on after one of those is still running on. So it counts as an end only after hiragana;
    # after katakana it is read as the word's own last letter and the tail stays open. The other marks end a sentence
    # wherever they stand.
    end = tail[-1:]
    if end == "ー":
        closed = len(tail) > 1 and "ぁ" <= tail[-2] <= "ゖ"
    else:
        closed = end in "!?！？‼⁉。｡.．…～~"
    run_on = (not bubble) and not closed
    bps = _em_positions(source_parts, src_lang)
    missing = len(source_parts) - len(tr_parts)
    if not bps or missing <= 0:
        return 0, run_on
    joined = "".join(tr_parts)
    tot = langs.text_em(joined, dst_lang) or 1.0
    # A merge holds BOTH sentences it joined, so the line must be long enough for what it kept plus what it joined. A cut
    # holds only the part it translated, so it is too short for that and its comma explains nothing.
    r = yardstick(src_lang, dst_lang)
    n = 0
    for m in _WORD_JOIN.finditer(joined):
        pos = langs.text_em(joined[:m.start()], dst_lang) / tot
        # a mismatch of up to a quarter of the line is a translation's own rewording of where the break falls (a terse
        # target packs one clause early); a wider one is a comma inside a single clause, which explains nothing
        if not any(abs(pos - b) <= tol for b in bps):
            continue
        # what the joined group must hold: the line's own sentences' worth of the source plus the one it joined, at a terse
        # translation's bar. A cut line falls under it: it is the length of what it kept, not of what it kept plus a
        # clause. The boundary match alone is too common (a cut's comma often lands near it by arithmetic).
        keep = sorted(source_parts, key=lambda x: langs.text_em(x, src_lang))
        need = r * sum(langs.text_em(x, src_lang) for x in keep[:len(tr_parts) + n + 1])
        if langs.text_em(joined, dst_lang) < 0.6 * need:
            continue
        n += 1
        if n >= missing:
            break
    return n, run_on


_YARDSTICK = {}


def yardstick(src_lang, dst_lang):
    """The middle length share (the translation's `langs.text_em` over the source's) of a direction's own worked
    examples, sound effects left out: what a good line of that direction usually measures. A direction whose examples are
    not known (an unknown pair) measures 1.0. Cached: the examples are read once per direction, through a late import
    (checks imports langs only)."""
    key = (src_lang, dst_lang)
    r = _YARDSTICK.get(key)
    if r is None:
        from . import presets     # late: no import of the presets at load (checks stays a plain module)
        p = presets.PAIRS.get(key)
        shares = sorted(langs.text_em(b, dst_lang) / langs.text_em(a, src_lang)
                        for kind, a, b in (p.examples if p else ()) if kind != "sfx")
        if shares:
            mid = len(shares) // 2
            r = shares[mid] if len(shares) % 2 else (shares[mid - 1] + shares[mid]) / 2
        else:
            r = 1.0
        _YARDSTICK[key] = r
    return r


# The open tail of a caption (`_carries_tail`; the rule never runs for a balloon). Measured on the three sets as
# captions: 0 of 746 whole examples flagged, 60 of 308 cuts missed (56 as balloons), 6 of 36 held-out right lines
# flagged and 35 of 43 held-out drops caught, and the six run-on captions the tests pin still cleared.
# A line shorter than this fraction of `r * (the source WITHOUT its tail)` is taken as a compressed rendering of what
# it kept, the shape a caption has when its last fragment ran on into the next piece, and the tail is forgiven. That is
# a trade-off, not a proof: a line that short which lost its tail is not seen. At or above it the line has the length
# everything-but-the-tail would have, and the tail is then not carried.
_TAIL_SHORT = 0.65

# From `_TAIL_SHORT` up, how far of the way from "without the tail" to "with it" a line must reach to count as carrying
# the tail: nearer the whole source than the part. Measured on the three sets and the pinned run-on captions.
_TAIL_CARRY = 0.6

# gate A: how much of the whole source's expected length a line must reach before "it is all here" is believed
_GATE_A = 0.8


def _carries_tail(te, r, se, tail):
    """Whether a line carries its unfinished last segment (the tail), so the tail is not a lost sentence.

    The line is measured against the TWO lengths it could have, both in the target's own measure through the direction's
    yardstick `r`: **without** the tail, `r * (se - tail)`; **with** it, `r * se`.

    Below `_TAIL_SHORT` x the "without" length the line is taken as a compressed rendering of the part it kept, which is
    the shape a caption has when its last fragment runs on into the next piece: the tail is forgiven (and a line that
    short which did lose its tail is not seen: the trade-off that keeps the run-on captions clear). At or above it the line is as
    long as everything-but-the-tail would be and did not put the tail there, so the line must reach `_TAIL_CARRY` of the
    way to the "with the tail" length before the tail is called carried.

    The old test compared the whole line with the TAIL alone (`te >= 0.8 * r * tail`): not the two lengths a line could
    have but the line against one of its own parts, with an English constant. A line that kept only its first sentence
    cleared it whenever that sentence was longer than 0.8 x the tail, which is usually, so the tail was forgiven and the
    lost sentence went unseen in eight of the nine targets.

    -> bool. The same rule in every direction; no direction gets a constant of its own."""
    without = r * (se - tail)
    with_it = r * se
    if with_it <= without:
        return te >= with_it
    if te < _TAIL_SHORT * without:
        return True
    return te >= without + _TAIL_CARRY * (with_it - without)


# The half sentence (`halved`). Measured on 3,407 whole lines of the six directions between ko, ja and en (the worked
# examples, the front page's texts, the app's own interface words): 2 called short; on the 746 worked examples of all 72
# directions: none. Of 5,386 made-up cuts of those lines 3,789 are seen (1,902 by the sentence rule alone).
_HALF_ENDS = "!?！？‼⁉。｡.．"        # a source that ends in one of these is closed: its line should end too
_HALF_TRAILS = "…‥—–―～~ー♪♥♡☆★:：;；"   # a line that ends in one of these stops on purpose
_HALF_COMMAS = ",，、､"
_HALF_OPEN = 0.7      # a line without any end where the source has one: short under this share of the usual length
_HALF_COMMA = 0.5     # a line that stops on a comma where the source has no end mark either (it runs on itself)
_HALF_BARE = 0.35     # a line that does not end with a mark of its own, whatever the source's end, from 8 em of source on


def _last_mark(text):
    """A text's last character, the closing quotes and brackets after it left out."""
    t = (text or "").rstrip()
    while t and t[-1] in _SENT_CLOSE:
        t = t[:-1].rstrip()
    return t[-1:]


def _last_word(tail, lang):
    """Is what stands behind a text's last pause a word of its own, closed by a mark ("… Rosa!")? Not the rest of a word or a phrase with the
    pause inside it ("s…sorry!", "ごめん…なさい！"): a space stands before it, and in the scripts without spaces it is not hiragana alone."""
    word = tail.strip("".join(_HALF_ENDS) + _SENT_CLOSE + " ")
    return (_last_mark(tail) in _HALF_ENDS and len(_read_letters(word[:READ_MOST])) > 1
            and (tail[:1].isspace() if langs.source(lang).joiner else not _HIRA_ONLY.match(word)))


def at_pauses(text, lang):
    """A text cut behind each pause ("Wait… I forgot my umbrella" -> "Wait…", "I forgot my umbrella") that has words before it
    and, up to the next pause, enough of them to be a loss (`_substantial`; at the very end one word is enough, the name in "And the
    winner is… Rosa!": `_last_word`) that are not the words before it said again ("Sorry… so sorry": one line may say both). Not inside
    a Japanese thank-you or greeting ("ありがとう…ございます"): its second half says nothing
    alone. Nothing to cut: the text alone."""
    t = _pause_folded(text)
    out, start, ends = [], 0, []
    for m in _PAUSE_RUN.finditer(t):
        end = m.end()
        while end < len(t) and t[end] in _SENT_END + _SENT_STOP + _SENT_CLOSE:   # (the marks that close it stay with it)
            end += 1
        ends.append(end)
    for end, stop in zip(ends, ends[1:] + [len(t)]):
        word = not _substantial(t[end:stop], lang)   # (too short to be a loss, but for a last word)
        if word and not (stop == len(t) and _last_word(t[end:], lang)) or t[end:stop].lstrip().startswith("ござ"):
            continue
        was, new = _read_letters(t[start:end][-READ_MOST:]), _read_letters(t[end:stop][:READ_MOST])
        again = difflib.SequenceMatcher(None, was, new, autojunk=False).find_longest_match(0, len(was), 0, len(new)).size
        if was and (again < len(new) if word else 2 * again < len(new)):
            out.append(t[start:end].strip())
            start = end
    return out + [t[start:].strip()]


def broke_off(src, tr, src_lang, dst_lang):
    """True when a line stops at a pause that stands in the MIDDLE of its piece and leaves out what comes behind it ("Wait…" for
    "Wait… I forgot my umbrella"): it ends in a pause, the piece does not (one that trails off itself may end so), the piece has
    more pauses with words behind them than the line, and the line is shorter than the direction usually writes. (Whole lines with
    pauses in them measure 0.61 to 1.8 of that length: more than "shorter" the length cannot say. Of one lost word at the end it says nothing:
    there the marks are the sign, the piece closes with one of its own and the line with the pause.)"""
    a, b = (_pause_folded((t or "").strip()).rstrip(_SENT_CLOSE + " ") for t in (src, tr))
    if not _PAUSE_RUN.search(b[-1:]) or a[-1:] in _HALF_TRAILS or _PAUSE_RUN.search(a.rstrip(_HALF_ENDS)[-1:]):
        return False
    parts = at_pauses(a, src_lang)
    if len(parts) < 2 or sum(1 for m in _PAUSE_RUN.finditer(b) if b[:m.start()].strip() and b[m.end():].strip()) >= len(parts) - 1:
        return False
    tail = a[[m.end() for m in _PAUSE_RUN.finditer(a)][-1]:]
    if not _substantial(tail, src_lang) and _last_word(tail, src_lang):   # (not where the line says it further on: "Rosa, bienvenida…")
        words, apart = ([_read_letters(w) for w in re.findall(r"[^\W_]+", x)] for x in (tail, b))
        return not all(w in (apart if langs.source(src_lang).joiner else _read_letters(b)) for w in words)
    return langs.text_em(b, dst_lang) < yardstick(src_lang, dst_lang) * langs.text_em(a, src_lang)


def halved(src, tr, src_lang, dst_lang):
    """True when a line looks cut off inside its sentence: a small model now and then writes the first half of a piece and
    leaves the rest out ("그렇게 함께 집으로 돌아가는 길." -> "そうして一緒に"). `dropped` compares sentences, so a piece
    of one sentence went through it unseen. Four signs, each against the length the direction usually has (`yardstick`):

      - the line stops on a comma while the source ends its sentence (or, when the source runs on too, the line is under
        `_HALF_COMMA` of the usual length);
      - the source ends with a mark, the line with none at all, and the line is under `_HALF_OPEN` of the usual length
        (Japanese comics leave the 。 off whole lines, so the missing mark alone says nothing);
      - the line is under `_HALF_BARE` of the usual length and does not end with a mark (polite phrases shrink that far and
        are whole: "本当にありがとうございます！" -> "Thank you!");
      - the line stops at a pause in the middle of its piece (`broke_off`).

    A cut that ends with a mark of its own, or a source without any end mark whose line keeps more than a third, is not
    seen. For lines of words only: the callers leave sound effects out."""
    if not _substantial(src, src_lang):
        return False
    a, b = _last_mark(src), _last_mark(tr)
    if not a or not b:
        return False
    se = langs.text_em(src, src_lang)
    usual, te = yardstick(src_lang, dst_lang) * se, langs.text_em(tr, dst_lang)
    if broke_off(src, tr, src_lang, dst_lang):
        return True
    if b in _HALF_COMMAS and (a in _HALF_ENDS or a not in _HALF_COMMAS + _HALF_TRAILS and te < _HALF_COMMA * usual):
        return True
    if a in _HALF_ENDS and b not in _HALF_ENDS + _HALF_TRAILS and te < _HALF_OPEN * usual:
        return True
    return b not in _HALF_ENDS and se >= 8 and te < _HALF_BARE * usual


def dropped(src, tr, src_lang, dst_lang, *, bubble=True, sfx=False):
    """True when a line looks like it lost a part of its piece: it is cut off inside its sentence (`halved`, not asked for
    a sound effect, `sfx`), or it lost a whole sentence: the source holds two sentences or more, the line
    holds fewer, at least one source sentence is long enough to be a loss (`_substantial`), the line is shorter than the
    direction usually writes (under 0.8 × `yardstick` × the source's em), and about a sentence's worth is missing (the
    shortfall is at least 0.5 × the yardstick × the smallest substantial source sentence's em). The line's own sentence
    ends are read with its target's profile (ko / ja / zh have their own marks); runs of "．．．" / "。。。" / "..." are one
    pause, as `presets._DOTS` reads them, so a pause is never mistaken for a lost sentence.

    A sentence the line does not have is not counted as lost when its place is taken by a join the translator made (a
    comma, semicolon, colon, dash or pause sitting where the source's own sentence boundary falls AND the line long enough
    to hold what it kept plus what it joined: "알았어. 바로 갈게." -> "Okay, on my way." is cleared;
    "잠깐만요. 지금 갈게요." -> "Hold on, coming!" is not, the line too short for the rule to credit it), nor when it is
    the open tail of a caption OFF a balloon (a source whose last segment has no sentence end at all, "… 2050. But the
    city": that fragment runs on into a piece this check cannot see. A caption whose last sentence does end is closed,
    even when the stop sits inside a closing quote or bracket). A word a translator folded (`…although it was late` for
    two sentences) leaves no join and is still flagged: no measure tells a fold from a loss, and a wrong guess costs one
    request.

    `bubble` says whether the piece is a balloon (dialogue, written whole) or a caption; every caller passes the piece's
    own kind (`translate.piece_kind`). Called without it, the piece is taken to be a balloon."""
    src, tr = (src or "").strip(), (tr or "").strip()
    if not src or not tr:
        return False
    if not sfx and halved(src, tr, src_lang, dst_lang):
        return True
    ss = sentences(_pause_folded(src), src_lang)
    if len(ss) < 2:
        return False
    tline = _pause_folded(tr)
    if len(sentences(tline, dst_lang)) >= len(ss):
        return False
    subs = [x for x in ss if _substantial(x, src_lang)]
    if not subs:
        return False
    r = yardstick(src_lang, dst_lang)
    se, te = langs.text_em(src, src_lang), langs.text_em(tr, dst_lang)
    if te >= _GATE_A * r * se:
        return False
    tparts = sentences(tline, dst_lang)
    joins, run_on = _joined_at_boundary(ss, src_lang, tparts, dst_lang, bubble)
    # the sentences whose loss the line does not show: what it does not have, less the merges it made on purpose
    lost = len(ss) - len(tparts) - joins
    if lost <= 0:
        return False


    if run_on and _carries_tail(langs.text_em(tr, dst_lang), r, se, langs.text_em(ss[-1], src_lang)):
        # The open tail is out of the count -- but only when the line really carries that tail. A caption's unfinished
        # last fragment runs on into the piece after it, and the translator who kept it shows it in the line's length: a
        # line long enough for the tail has translated the tail, so the tail is not a sentence lost. A line too short for
        # the tail did not translate it -- and then the tail being unfinished explains nothing about the whole FINISHED
        # sentence that is also missing ("He looked up. The sky was empty" -> "He looked up." kept the first sentence and
        # dropped the second: the source's last segment has no mark, but the sentence that went had one).
        lost -= 1
        if lost <= 0:
            return False
        subs = [x for x in ss[:-1] if _substantial(x, src_lang)] or subs
    # The line must be short by about a SENTENCE WORTH, measured on the smallest sentence that could be the lost one. A
    # line that only lacks a two-word answer ("진짜?", "알겠어.") is a fold of an aside, not a lost sentence: the smallest
    # substantial sentence is a whole clause, and it is that clause's length the shortfall is measured against.
    return (r * se - te) >= 0.5 * r * min(langs.text_em(x, src_lang) for x in subs)


_END_KINDS = {"!": "!", "！": "!", "‼": "!", "?": "?", "？": "?", "⁉": "!?", "。": ".", "｡": ".", ".": ".", "．": "."}


def _end_kind(text):
    """What a sentence ends with, as a set of ! ? and . ("?!" is both ! and ?; closing quotes left out). A pause or no mark: empty."""
    t = _pause_folded(text).rstrip(_SENT_CLOSE + " ")
    return set("".join(_END_KINDS[ch] for ch in t[len(t.rstrip("".join(_END_KINDS))):]))


def end_lost(src, tr, src_lang, dst_lang):
    """True when the piece's last sentence is missing by its mark: the line has fewer sentences than the piece and closes with
    the mark of an earlier one ("Is the bakery closed today? Too bad!" -> "¿Está cerrada hoy la panadería?"). For a last sentence
    of a word or two, which `dropped` cannot see: the line is hardly shorter without it. A translator who draws two sentences
    into one closes it as the piece closes, so a mark in common says nothing, and neither does a line without one. Only a reason
    to ask once more, no fault of the line."""
    ss, ts = sentences(_pause_folded(src), src_lang), sentences(_pause_folded(tr), dst_lang)
    if not 0 < len(ts) < len(ss):
        return False
    end = _end_kind(ts[-1])
    return bool(end) and bool(_end_kind(ss[-1])) and not end & _end_kind(ss[-1]) and any(end & _end_kind(x) for x in ss[:-1])


def took_end(src, after, line, src_lang, dst_lang):
    """True when the last sentence of the piece `src` seems to stand at the head of the next piece's line ("Too bad! Let's come
    back tomorrow." for "Let's come back tomorrow."): `line` has more sentences than its own piece (`after`), and its first one
    closes as `src` does."""
    ss, ts = sentences(_pause_folded(src), src_lang), sentences(_pause_folded(line), dst_lang)
    return (bool(ss) and len(ts) > max(1, len(sentences(_pause_folded(after), src_lang)))
            and bool(_end_kind(ts[0]) & _end_kind(ss[-1])))


BESIDE, BESIDE_WORDS, BESIDE_LETTERS = 3, 3, 6   # said_beside: so many pieces on either side; a line of so many words (or letters, in a script without words apart)


def said_beside(src, line, near):
    """True when the line of the piece `src` only says once more what a line beside it says, though the two pieces print different
    texts. One sentence over three captions ("Even if I have to wait in line / at the bakery / we love"): the last one
    asked again alone came back as "even if I have to wait". `near`: [(source, line), ...] of the pieces beside it. The whole line must
    stand there, word for word, and be long enough that two texts seldom share it; two pieces with more than half their letters in
    common, in stretches of three and more (a pair of letters is soon found in a long text), may well say the same, and so may a
    chant ("Run! Run! Run!")."""
    def words(t):
        out = []
        for w in re.findall(r"[^\W_]+", re.sub("['\u2019]", "", unicodedata.normalize("NFKC", t or "").casefold())):
            out += [w] if _SPELT.match(w) or w.isdigit() else w
        return out

    def alike(a, b):
        return 2 * sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size > 2) > len(a)
    own, said = _read_letters(src), words(line)
    if not own or len(set(said)) < BESIDE_WORDS or not any(map(_SPELT.match, said)) and len(said) < BESIDE_LETTERS:
        return False
    return any(any(there[k:k + len(said)] == said for k in range(len(there) - len(said) + 1))
               and not alike(own, _read_letters(s))
               for s, t in near for there in [words(t)])


def counts(text):
    """How many letters of each script a text holds: {"hangul", "kana", "han", "latin", "cyrillic", "digit"}."""
    c = {"hangul": 0, "kana": 0, "han": 0, "latin": 0, "cyrillic": 0, "digit": 0}
    for ch in text or "":
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            c["hangul"] += 1
        elif 0x3040 <= o <= 0x30FF and ch not in "・ー゛゜":
            c["kana"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or ch in "々〆":
            c["han"] += 1
        elif 0x0400 <= o <= 0x052F and o not in (0x0483, 0x0484, 0x0485, 0x0486, 0x0487):
            c["cyrillic"] += 1
        elif ch.isdigit():
            c["digit"] += 1
        elif (("a" <= ch.lower() <= "z") or 0xFF21 <= o <= 0xFF3A or 0xFF41 <= o <= 0xFF5A or 0x00C0 <= o <= 0x024F
              or 0x1E00 <= o <= 0x1EFF):   # Latin Extended Additional: the Vietnamese tone letters (ạ ặ ồ ở ữ …)
            c["latin"] += 1
    return c


def _norm(text):
    return "".join(ch for ch in (text or "").casefold() if ch.isalnum())


def letters(text):
    """Letters and digits of any script in a text."""
    return sum(1 for ch in text or "" if ch.isalnum())


# ---------------------------------------------------------------- the target's own script
def own_count(c, script):
    """How many letters of a script the counts dict `c` holds (a target's own letters)."""
    return {"hangul": c["hangul"], "kana": c["kana"] + c["han"], "latin": c["latin"],
            "cyrillic": c["cyrillic"], "han": c["han"]}.get(script, 0)


# ---------------------------------------------------------------- Simplified <-> Traditional (a compact common table)
# Characters whose Simplified and Traditional forms differ, as two aligned strings: SIMP[i] is the Simplified form of
# TRAD[i] (generated from the Unicode Unihan variants: the 1,200 frequent characters of GB 2312 level 1 whose forms
# differ between the mainland and Taiwan, minus the forms both scripts write the same way). Enough to see a line written
# in the other script; it is not a converter, and a Simplified letter with several Traditional forms (发 -> 發 / 髮)
# keeps its commonest one here, the rest in SIMP_EXTRA.
SIMP = (
    "专业丛东丝丢两严丧个临为丽举义乌乐乔习乡书买乱争亏亚产亩亲亿仅从仑仓仪们众会伞伟传伤伦伪侠侣侥侦侧侨侩俩"
    "俭债倾偿储兑兰关兴兹养兽内冈册写军农冯冲决况冻净凉减凑凛凤凭凯击凿刘则刚创删别刹刽剂剐剑剥剧劝办务动励劲"
    "劳势勋匀区医华协单卖卢卤卫却厅历厉压厌厕厢厦厨厩县叁参双发变叙叠叶号叹吓吕吗启吴呐呕员呛呜咏咙响哑哗哟唤"
    "啮啸喷嘘嘱嚣团园囱围国图圆场块坚坛坝坞坟坠垄垒垦垫堑堕墙壮声壳壶处备够头夹夺奋奖奥妆妇妈娄娇娱婴婶孙学孪"
    "宝实宠审宪宫宽宾寝对寻导寿将尔尘尝尧尽层屉届属屡屿岁岂岗岛岿峡峦崭巩币帅师帐帜带帧帮幂广庆庐库应庙庞废开"
    "弃张弥弯弹强归当录彝彦彻径忆忧态怂总恋恒恳恶恼悦悬悯惧惨惩惫惭惮惯愤慑懒戏战户执扩扫扬抚抛抠抡抢护报担拟"
    "拢拣拥拦拧拨择挚挛挝挞挟挠挡挣挤挥捞损捡换捣掳掷掸掺揽搀搁搂搅携摄摆摇摈摊撑撵擞攒敌敛数斋斩断无旧时旷昼"
    "显晋晓晕暂曲术杀杂权条来杨枢枣枪枫柠栅标栈栋栏树样档桥桨桩梦检椭楼槛横樱橱欢欧歼残殴毁毕毙毡氢汇汉汤汹沟"
    "没沤沥沦沧沪泪泻泼泽浅浆浇浊测济浑浓涛涝涟涡涣涤润涧涨涩渊渍渐渔渗温湾湿溃溅滚滞满滤滥滦滨滩潍潜澜濒灭灯"
    "灵灶灾灿炉点炼炽烁烂烃烛烟烦烧烩烫烬热焕爱爷牵牺犊状犹狈狞独狭狮狰狱猎猪猫献獭玛环现珐琐琼瑶电画畅畴疗疟"
    "疡疮疯痈痉痪瘪瘫癣皑皱盏盐监盖盗盘睁瞒瞩矫矾矿码砖砚砾础硕硷碍礼祷祸禄秃秆积称秽税稳穷窃窍窑窜窝窥竖竞笋"
    "笔笺笼筛筹签简箩篓篮类粤粪粮紧纠红纤约级纪纫纬纯纱纲纳纵纶纷纸纹纺纽线练组绅细织终绊绍绎经绑绒结绕绘给绚"
    "络绝绞统绢绣绥绦继绩绪续绰绳维绵绷绸综绽绿缀缄缅缆缉缎缓缔缕编缘缚缝缠缨缩缮缴罗罚罢翘耸耻聂聋职联聪肃肠"
    "肤肾肿胀胁胆胶脉脏脐脑脓脚脱脸腻腾舆舰舱艰艳艺节芜芦苇苍苏茎荆荚荡荣荤荧荫药莱莲获莹萝萤营萧萨葱蒋蓝蓟蔷"
    "蔼蕴虏虑虚虽虾蚀蚁蚂蛊蛮蛰蜕蜗蝇蝉衅衔补衬袄袜袭装裤见观规觅视览觉誉誊计订讣认讥讨让讫训议讯记讲讳讶许讹"
    "论讼讽设访诀证评诅识诈诉诊诌词译试诗诚诛话诞诡询诣该详诧诫诬语误诱诲说诵请诸诺读诽课谁调谅谆谈谊谋谍谎谐"
    "谓谗谚谜谢谣谤谦谨谩谬谭谰谱谴贝贞负贡财责贤败账货质贩贪贫贬购贮贯贰贱贴贵贷贸费贺贼贾贿赁赂赃资赊赋赌赎"
    "赏赐赔赖赘赚赛赞赠赡赢赣赵趋跃践踌踪蹿躯车轧轨轩转轮软轰轴轻载轿较辅辆辈辉辊辐辑输辕辖辗辙辞辩辫边辽达迁"
    "过迈运还这进远违连迟迹选逊递逻遗遥邓邮邹邻郑郧郸酝酱酿释鉴针钉钎钒钓钙钝钞钟钠钡钢钥钦钧钨钩钮钱钳钵钻钾"
    "铀铁铂铃铅铆铜铝铡铣铬铭铰铱铲银铸铺链销锁锄锅锈锋锌锐锑锗错锚锡锣锤锥锦锨锭键锯锰锹锻镀镁镇镊镍镐镑镜镣"
    "镭镰镶长门闪闭问闯闰闲间闷闸闹闺闻闽阀阁阂阅阉阎阐阑阔队阳阴阵阶际陆陇陈陕陨险随隐隶难雏雾静韦韧韩韵页顶"
    "顷项顺须顽顾顿颁颂预颅领颇颈颊颐频颓颖颗题颜额颠颤颧风飘飞饥饭饮饯饰饱饲饵饶饺饼饿馁馅馆馈馋馏馒马驭驮驯"
    "驰驱驳驴驶驹驻驼驾骂骄骆骇骋验骏骑骗骚骡骤鱼鲁鲍鲜鲤鲸鳃鳖鳞鸟鸡鸣鸥鸦鸭鸯鸳鸵鸽鸿鹃鹅鹊鹏鹤鹰麦黄齐齿龄"
    "龋龙龚龟"
)
TRAD = (
    "專業叢東絲丟兩嚴喪個臨為麗舉義烏樂喬習鄉書買亂爭虧亞產畝親億僅從侖倉儀們眾會傘偉傳傷倫偽俠侶僥偵側僑儈倆"
    "儉債傾償儲兌蘭關興茲養獸內岡冊寫軍農馮沖決況凍凈涼減湊凜鳳憑凱擊鑿劉則剛創刪別剎劊劑剮劍剝劇勸辦務動勵勁"
    "勞勢勛勻區醫華協單賣盧鹵衛卻廳歷厲壓厭廁廂廈廚廄縣叄參雙發變敘疊葉號嘆嚇呂嗎啟吳吶嘔員嗆嗚詠嚨響啞嘩喲喚"
    "嚙嘯噴噓囑囂團園囪圍國圖圓場塊堅壇壩塢墳墜壟壘墾墊塹墮牆壯聲殼壺處備夠頭夾奪奮獎奧妝婦媽婁嬌娛嬰嬸孫學孿"
    "寶實寵審憲宮寬賓寢對尋導壽將爾塵嘗堯盡層屜屆屬屢嶼歲豈崗島巋峽巒嶄鞏幣帥師帳幟帶幀幫冪廣慶廬庫應廟龐廢開"
    "棄張彌彎彈強歸當錄彞彥徹徑憶憂態慫總戀恆懇惡惱悅懸憫懼慘懲憊慚憚慣憤懾懶戲戰戶執擴掃揚撫拋摳掄搶護報擔擬"
    "攏揀擁攔擰撥擇摯攣撾撻挾撓擋掙擠揮撈損撿換搗擄擲撣摻攬攙擱摟攪攜攝擺搖擯攤撐攆擻攢敵斂數齋斬斷無舊時曠晝"
    "顯晉曉暈暫麯術殺雜權條來楊樞棗槍楓檸柵標棧棟欄樹樣檔橋槳樁夢檢橢樓檻橫櫻櫥歡歐殲殘毆毀畢斃氈氫匯漢湯洶溝"
    "沒漚瀝淪滄滬淚瀉潑澤淺漿澆濁測濟渾濃濤澇漣渦渙滌潤澗漲澀淵漬漸漁滲溫灣濕潰濺滾滯滿濾濫灤濱灘濰潛瀾瀕滅燈"
    "靈竈災燦爐點煉熾爍爛烴燭煙煩燒燴燙燼熱煥愛爺牽犧犢狀猶狽獰獨狹獅猙獄獵豬貓獻獺瑪環現琺瑣瓊瑤電畫暢疇療瘧"
    "瘍瘡瘋癰痙瘓癟癱癬皚皺盞鹽監蓋盜盤睜瞞矚矯礬礦碼磚硯礫礎碩鹼礙禮禱禍祿禿稈積稱穢稅穩窮竊竅窯竄窩窺豎競筍"
    "筆箋籠篩籌簽簡籮簍籃類粵糞糧緊糾紅纖約級紀紉緯純紗綱納縱綸紛紙紋紡紐線練組紳細織終絆紹繹經綁絨結繞繪給絢"
    "絡絕絞統絹繡綏絛繼績緒續綽繩維綿繃綢綜綻綠綴緘緬纜緝緞緩締縷編緣縛縫纏纓縮繕繳羅罰罷翹聳恥聶聾職聯聰肅腸"
    "膚腎腫脹脅膽膠脈臟臍腦膿腳脫臉膩騰輿艦艙艱艷藝節蕪蘆葦蒼蘇莖荊莢盪榮葷熒蔭藥萊蓮獲瑩蘿螢營蕭薩蔥蔣藍薊薔"
    "藹蘊虜慮虛雖蝦蝕蟻螞蠱蠻蟄蛻蝸蠅蟬釁銜補襯襖襪襲裝褲見觀規覓視覽覺譽謄計訂訃認譏討讓訖訓議訊記講諱訝許訛"
    "論訟諷設訪訣證評詛識詐訴診謅詞譯試詩誠誅話誕詭詢詣該詳詫誡誣語誤誘誨說誦請諸諾讀誹課誰調諒諄談誼謀諜謊諧"
    "謂讒諺謎謝謠謗謙謹謾謬譚讕譜譴貝貞負貢財責賢敗賬貨質販貪貧貶購貯貫貳賤貼貴貸貿費賀賊賈賄賃賂贓資賒賦賭贖"
    "賞賜賠賴贅賺賽贊贈贍贏贛趙趨躍踐躊蹤躥軀車軋軌軒轉輪軟轟軸輕載轎較輔輛輩輝輥輻輯輸轅轄輾轍辭辯辮邊遼達遷"
    "過邁運還這進遠違連遲跡選遜遞邏遺遙鄧郵鄒鄰鄭鄖鄲醞醬釀釋鑒針釘釺釩釣鈣鈍鈔鐘鈉鋇鋼鑰欽鈞鎢鈎鈕錢鉗缽鑽鉀"
    "鈾鐵鉑鈴鉛鉚銅鋁鍘銑鉻銘鉸銥鏟銀鑄鋪鏈銷鎖鋤鍋鏽鋒鋅銳銻鍺錯錨錫鑼錘錐錦鍁錠鍵鋸錳鍬鍛鍍鎂鎮鑷鎳鎬鎊鏡鐐"
    "鐳鐮鑲長門閃閉問闖閏閒間悶閘鬧閨聞閩閥閣閡閱閹閻闡闌闊隊陽陰陣階際陸隴陳陝隕險隨隱隸難雛霧靜韋韌韓韻頁頂"
    "頃項順須頑顧頓頒頌預顱領頗頸頰頤頻頹穎顆題顏額顛顫顴風飄飛飢飯飲餞飾飽飼餌饒餃餅餓餒餡館饋饞餾饅馬馭馱馴"
    "馳驅駁驢駛駒駐駝駕罵驕駱駭騁驗駿騎騙騷騾驟魚魯鮑鮮鯉鯨鰓鱉鱗鳥雞鳴鷗鴉鴨鴦鴛鴕鴿鴻鵑鵝鵲鵬鶴鷹麥黃齊齒齡"
    "齲龍龔龜"
)
SIMP_EXTRA = {
    "么": "幺麽", "伪": "僞", "冲": "衝", "历": "曆", "发": "髮", "坛": "罈", "尽": "儘", "当": "噹", "汇": "彙",
    "硷": "礆", "绦": "縧", "脏": "髒", "荡": "蕩", "获": "穫", "钟": "鍾", "钩": "鉤", "锈": "銹", "闲": "閑",
    "须": "鬚",
}
_TRAD_ONLY = set(TRAD)          # characters that are Traditional writing
_SIMP_ONLY = set(SIMP)          # characters that are Simplified writing
_SIMP_OF_TRAD = {t: s for s, t in zip(SIMP, TRAD) if s != t}
_TRAD_OF_SIMP = {}
for _s, _t in zip(SIMP, TRAD):
    if _s != _t:
        _TRAD_OF_SIMP.setdefault(_s, set()).add(_t)
for _s, _ts in SIMP_EXTRA.items():
    if _ts:
        _TRAD_OF_SIMP.setdefault(_s, set()).update(_ts)
        for _t in _ts:
            _SIMP_OF_TRAD.setdefault(_t, _s)


def script_mix(text, dst):
    """-> the characters of a Chinese line written in the OTHER script's forms (a Simplified line holding Traditional
    characters, or the other way round), as a string; "" when none. A soft fault (a name keeps its own characters, and
    a few forms are shared). Only for zh-hans / zh-hant."""
    if dst == "zh-hans":
        return "".join(c for c in _uniq(text) if c in _SIMP_OF_TRAD)
    if dst == "zh-hant":
        return "".join(c for c in _uniq(text) if c in _TRAD_OF_SIMP)
    return ""


# Chinese characters that are function words and no Japanese word: a Han-only line holding one is Chinese, not Japanese
# (李明！, 出口, 注意！, 東京大學 have none of these and may rightly stay as they are). Simplified and Traditional forms both.
# (不 / 没 / 沒 are left out on purpose: 不 is everyday Japanese too, 不安, 不意, and a wrong echo costs a re-ask)
# Chinese-only function characters: a line of one in a Japanese line says the source was left as it was. 過 / 個 / 著 are
# out: Japanese writes them itself (過去 / 個人 / 著者), and a kanji-only line is often the same in Japanese.
_CN_FUNCTION = frozenset("的了嗎吗們们這这吧呢說说咱啥您嘛咩喔哦欸")


def _has_cn_function(text):
    """True when a Han-only line holds a Chinese-only function character (see _CN_FUNCTION)."""
    return any(c in _CN_FUNCTION for c in text or "")


def _uniq(text):
    out, seen = [], set()
    for c in text or "":
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


# ---------------------------------------------------------------- Latin-to-Latin echo (every Latin-script language)
# A short function-word list per language, the words every line of that language uses and no other one does ("the", "and",
# "you" vs "el", "que", "y" vs "o", "que", "não" vs "der", "und"). The check is deliberately small: a line of three or more
# words whose words are mostly one of these languages and none of the target's is the source language coming back
# untranslated. Its limits: a line of names or of words shared by both languages is never flagged (fewer than three words
# with a list entry, or names only); a short exclamation ("Mamma mia!") is not judged; Spanish / Portuguese are close, so a
# Portuguese line is not flagged for Spanish words alone (only the source's own list counts where the source is English).
_STOP = {
    "en": frozenset("the and you your this that with they have from what when there here was were will would could should "
                    "not are his her its our their them she he we me my it is of to in on at for as but he's don't".split()),
    "es": frozenset("el la los las un una unos unas y o que de del en con por para es son está están esto este esta "
                    "estos estas pero porque como cuando muy más ya todo toda todos todas me te se nos les lo le "
                    "mi mis tu tus su sus hay ser está había".split()),
    "pt": frozenset("o a os as um uma uns umas e ou que de do da dos das em no na nos nas com por para é são está estão "
                    "isto este esta estes estas estes mas porque como quando muito mais já tudo toda todos todas me "
                    "te se nos lhe lhes o meu minha seu sua há ser estava".split()),
    "de": frozenset("der die das den dem des ein eine einen einem einer und oder aber dass daß ist sind war waren "
                    "nicht mit von zu zum zur im in an auf für als auch er sie es ich du wir ihr mich dich sich "
                    "uns euch mein meine dein deine sein seine ihr ihre haben hat hatte wird werden".split()),
    "fr": frozenset("le la les un une des du de et ou où que qui quoi ne pas plus je tu il elle on nous vous ils elles me te "
                    "se moi toi lui leur mon ma mes ton ta tes son sa ses notre votre ce cet cette ces ça en au aux dans sur "
                    "sous pour par avec sans mais donc si est sont suis es as ai avons avez ont était être avoir fait c'est "
                    "j'ai n'est d'un d'une qu'il très bien tout tous toute comme quand rien ici".split()),
    "id": frozenset("yang dan di ke dari ini itu tidak tak bukan jangan aku saya kamu kau anda dia kita kami mereka akan "
                    "sudah belum telah sedang bisa harus mau ada apa siapa kenapa kapan mana dengan untuk pada dalam oleh "
                    "atau tapi tetapi karena kalau jika juga saja lagi hanya sangat sekali adalah satu semua seperti "
                    "sini sana ya nya pun lah".split()),
    "it": frozenset("il lo la gli le un uno una di da in con su per tra fra del dello della dei degli delle al allo alla ai "
                    "alle dal dalla nel nella sul sulla ed che chi cui non più ma se come quando dove perché anche io tu "
                    "lui lei noi voi loro mi ti ci vi si ne mio mia tuo tua suo sua questo questa quello quella sono sei "
                    "siamo è era ho hai ha hanno essere tutto tutti così già qui molto cosa c'è".split()),
    "pl": frozenset("nie to się jest są był była było na do od ze za po we dla przez przy bez ale czy że żeby bo jak co kto "
                    "gdzie kiedy ja ty on ona ono my wy oni mnie mi mię cię ci go mu jej jego ich im nas nam was wam ten ta "
                    "te tego tej tym mój moja moje twój twoja tak już tylko jeszcze bardzo też tu tam teraz jestem jesteś "
                    "będzie może być sobie coś nic".split()),
    "vi": frozenset("là và của có không tôi bạn anh em cô chị ông bà mình ta nó họ này đó kia đây ấy gì nào sao ai cho với "
                    "một các những đã đang sẽ được bị trong trên ở từ đến ra vào lên lại rồi thì mà nhưng cũng nếu khi "
                    "như để nữa vẫn chỉ rất quá phải đi thôi chưa đừng hãy nhé người cái con".split()),
}

# A Closer pair (Spanish <-> Portuguese) shares most of its function words, so a line copied half-translated is not caught
# by _STOP (both lists fire). These words belong to one of the two and never to the other: two of them in a line that is
# not the source's own words mean the source's spelling came back. Kept to the everyday words a translator would carry over.
# Every word here is one the other language does not write in that sense: a word both write flags an honest line of the
# other language, and the line is then marked for the translator's reread with no other way out. Out for that reason:
# "da", "das", "do", "dos", "os" (Spanish da / dos / os are everyday), "país" (both), "más" (Portuguese "bad", plural),
# "pelo" / "pela" (Spanish "hair" / "through"), "porta" (Spanish "he carries"), "padre" and "madre" (Portuguese would
# write both of those as they are), "as" (Spanish "an ace"), "está" (both). "também" / "también" and "muito" / "muy" are
# each one language's, so they stay; "cabeça" / "noite" are here too, and Spanish writes them cabeza / noche.
_OWN = {
    "es": frozenset("el los las una unos unas del pero muy tú eres tiene tengo niño niña años año días día "
                    "estoy dónde también hay señor señora dinero corazón ventana calle agua hermano "
                    "hermana yo hoy".split()),
    "pt": frozenset("uma uns umas ao aos você não muito tem tenho menino menina onde também é são estão "
                    "estou isso isto senhor senhora dinheiro coração janela rua manhã água mãe pai irmão "
                    "irmã eu hoje caminho noite cabeça trabalho".split()),
}
_MARK = _OWN        # the whole-line rule and the half-copied rule read the same words


# Spanish and Portuguese share so much that a line can be half one and half the other ("O caminho es muy largo"): the
# source's words carried over into the target's spelling. That is not the whole source back, so the function-word count
# above cannot see it. Every word here is one the OTHER language does not write at all — the everyday nouns and adverbs that
# tell the two spellings apart ("caminho" against "camino", "muito" against "muy"); one of the source's plus one of the
# target's makes a half-copied line, and two of the source's with none of the target's do too.
# (Words both languages write are out: "tarde", "da", "dos", "porta" — an honest line of the other language holds them, and
# flagging them cost honest lines in the measurement. "cabeça" and "noite" are IN the Portuguese list below, and Spanish
# writes them "cabeza" and "noche".)


def echo(src, tr, src_lang, dst_lang):
    """-> "source_lang" when a line of a Latin-to-Latin direction looks like the SOURCE language rather than the target
    (the source came back untranslated: "The road is long and you are late" into Spanish), else "". Names and one- or
    two-word lines never trigger it; see _STOP for the words it knows."""
    if src_lang not in _STOP or dst_lang not in langs.TARGETS or langs.target(dst_lang).script != "latin" \
            or src_lang == dst_lang:
        return ""
    # the words as they are written (for the case test below) and folded for the lists
    # (À-ɏ and Ḁ-ỿ: every accented Latin letter, Polish ł / ę and Vietnamese ơ / ạ among them; ’ read as ')
    raw = [w.strip("'-") for w in re.findall(r"[A-Za-zÀ-ɏḀ-ỿ'-]+", (tr or "").replace("’", "'")) if len(w.strip("'-")) >= 2]
    words = [w.casefold() for w in raw]
    if len(words) < 3:
        return ""
    # (.get: a language without a list is not judged. It must never end a project: tests/test_all_directions.py)
    if not _STOP.get(dst_lang):
        return ""
    s_hits = sum(1 for w in words if w in _STOP[src_lang])
    d_hits = sum(1 for w in words if w in _STOP[dst_lang])
    # Spanish <-> Portuguese: both lists fire on an honest line and neither on a half-copied one, so the two words that
    # belong to one language alone decide, when a few of them stand in the source's own spelling and not one of the
    # target's does (a Portuguese line into Spanish that still says você / não / muito is Spanish's target line half done)
    # a Spanish "el" / "del" counts only in lower case: a capitalised one is a NAME kept in the target's line
    # ("El Dorado", "Del Toro"), which is right in Portuguese and is no sign the Spanish source came back. It counts in
    # neither rule below (the function-word count and the half-copied pair), so one helper answers for both.
    # "el" / "del" standing capitalised before a capitalised word is a name ("El Dorado", "El Lobo", "Del Toro"), not the
    # article, so it is no sign the Spanish source came back. That depends on the word and the one after it, never on where
    # it is asked about, so the line is read once here (reading it per word made this quadratic in the line's length).
    _es_names = set()
    if src_lang == "es" or dst_lang == "es":
        _es_names = {r.casefold() for i, r in enumerate(raw[:-1]) if r[:1].isupper() and raw[i + 1][:1].isupper()}
    def own(w, lang):
        if w not in _OWN.get(lang, ()):
            return False
        if lang == "es" and w in ("el", "del"):
            # this is a name — "El Dorado", "El Lobo", "Del Toro" — when the word after it is capitalised too, wherever it
            # stands; "El camino es muy largo" is a Spanish line kept, its el being the ordinary article before a small word
            return w not in _es_names
        return True
    src_mark = len({w for w in words if own(w, src_lang)})
    dst_mark = len({w for w in words if own(w, dst_lang)})
    # a half-copied line: the source's own everyday words kept in the target's line, alongside the target's own
    if src_lang in _OWN and dst_lang in _OWN:
        s_proper = {w for w in words if own(w, src_lang)}
        d_proper = {w for w in words if own(w, dst_lang)}
        if len(s_proper) >= 1 and len(d_proper) >= 1 and (len(s_proper) + len(d_proper)) >= 2:
            return "source_lang"
        if len(s_proper) >= 2 and not d_proper:
            return "source_lang"
        # (measured: 66 made-up honest lines each way — 36 + 30 held out — flag none, and the three half-copied lines
        # "O caminho es muy largo", "¿Você não vai com nosotros?" and "Yo estou muito cansado hoy" all flag)
    if src_lang in _OWN and dst_lang in _OWN and src_mark >= 2 and not dst_mark \
            and src_mark * 2 >= len(words):
        return "source_lang"
    # (two different words at least: "Ha ha ha!", "La la la", "No, no, no!" are the same in many languages)
    if d_hits or s_hits < 0.4 * len(words) or len(_STOP[src_lang].intersection(words)) < 2:
        return ""
    if src_lang in _OWN and dst_lang in _OWN and src_mark < 2:
        return ""      # a Spanish / Portuguese line of shared words alone (não, mas, muito): the lists cannot tell it
    return "source_lang"


# Which scripts a target language may show. Latin is always allowed (names, sound effects, a book title); Han for ja
# (kanji) and the two Chinese targets; kana only for ja; Hangul only for ko; Cyrillic only for the two Cyrillic targets.
_SCRIPT_OK = {
    "ko": ("hangul", "han", "latin"),
    "ja": ("kana", "han", "latin"),
    "zh-hans": ("han", "latin", "bopomofo"),
    "zh-hant": ("han", "latin", "bopomofo"),
    "ru": ("cyrillic", "latin"),
    "uk": ("cyrillic", "latin"),
}
_SCRIPT_OK_DEFAULT = ("latin",)
# The scripts a line can carry that some target does not use. Han is left out of the "unused" test for ko (Hanja is
# honest Korean) and `source_script` already answers kana / Han in a Korean line and Hangul / kana in a Chinese one.
_SCRIPT_KEYS = (("cyrillic", "cyrillic"), ("hangul", "hangul"), ("kana", "kana"))
# The script of any letter, by its Unicode name ("THAI CHARACTER KO KAI", "HALFWIDTH KATAKANA LETTER A"): `counts` has a
# class for five scripts only, a letter of another one was seen by no check. Signs that only look like letters (µ, ª, ℓ, the
# long mark ー) have no such name or are no plain letter.
_SCRIPT_NAME = re.compile(r"(?:HALFWIDTH |FULLWIDTH )?([A-Z]+)\b.* (?:LETTER|SYLLABLE|CHARACTER|IDEOGRAPH)\b")
_SCRIPT_SAME = {"katakana": "kana", "hiragana": "kana", "cjk": "han"}
_SCRIPT_USED = {s for scripts in _SCRIPT_OK.values() for s in scripts}
# (´Д`) (ﾟДﾟ) (ツ) (´_ゝ`): the mouth or the face of a drawn face, no word; and its arms: ヽ(´▽`)ノ (ﾉ◕ヮ◕)ﾉ
_FACE = re.compile(r"(?<=[^\w\s]|[ﾟ_])[Ддツヮゝ](?=[^\w\s]|ﾟ)|[ヽヾノﾉ](?=[(（])|(?<=[(（])[ノﾉ](?=[^\w\s])|(?<=[)）])[ノﾉ]")
# small Latin words that everyday Russian and Ukrainian write so: the net and the kinds of files (e-mail, wifi, pdf)
_SMALL_USED = frozenset("mail email wifi www http https com net org pdf zip jpg jpeg png gif txt".split())
_LATIN_WORDS = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ]+(?:[ '’.&-]+[A-Za-zÀ-ɏḀ-ỿ]+)*")


def _script_name(ch):
    """The script of a letter in small letters ("thai", "kana", "greek"), "" for a sign that is no letter."""
    m = _SCRIPT_NAME.match(unicodedata.name(ch, "")) if unicodedata.category(ch) in ("Lu", "Ll", "Lt", "Lo") else None
    return _SCRIPT_SAME.get(m.group(1).lower(), m.group(1).lower()) if m else ""


def _small_latin(tr, src, src_lang, held):
    """True for a Cyrillic line with a Latin word in small letters, three or more ("это parte дома"): a word of another
    language left in it. Fine: a name, a title or a brand (a capital anywhere in the words that stand together: "Ludwig van
    Beethoven", "iPhone"), an address or a tag, the words of _SMALL_USED, a spelling
    the glossary holds, a word a Japanese, Korean or Chinese piece itself prints in Latin letters."""
    for _kind, tok in verbatim_tokens(tr):
        tr = tr.replace(tok, "\n")
    have = " ".join([str(x) for x in held] + ([] if src_lang and langs.target(src_lang).script == "latin" else [src]))
    have = _SMALL_USED.union(_words_latin(have.casefold()))
    return any(len(w) >= 3 and w not in have for m in _LATIN_WORDS.finditer(tr) if m.group(0).islower()
               for w in _words_latin(m.group(0)))


# Everyday words that only ONE of the Latin-script languages writes: one of them in a line of another language was left in it ("¿Und qué dices?").
# Kept out: what another of them writes too, in any sense (Italian "sono" is Portuguese "sleep", French "pour" is an English verb), and what
# people borrow or quote ("gracias", "you", "très", "je ne sais quoi").
_ONLY = {k: frozenset(v.split()) for k, v in {
    "en": "your they with this that what when where were would could should because there their them don't didn't can't won't isn't i'm i'll you're it's",
    "es": "ellas ellos nosotros vosotros usted ustedes pero muy también qué quién cómo dónde cuándo eres tienes estás están estoy aquí ahí allí ahora "
          "entonces nuestro nuestra quiero puedo puede",
    "pt": "você vocês não muito também nós isso aquilo então são estão meu minha seu ainda aqui tenho estou quem nossa nosso",
    "de": "und nicht ich dich mich euch ihr ihm ihn wir ist eine einen einem einer dem für auch aber oder dass kein keine habe haben wird werden kann "
          "noch schon jetzt doch sind",
    "fr": "nous vous ils elles avec dans sont était être n'est j'ai qu'il cette toujours alors pourquoi aussi où",
    "it": "siamo perché questo questa quello quella gli della dello degli delle nella sulla più così già",
    "pl": "się że czy tylko jeszcze bardzo jestem jesteś będzie może teraz dlaczego gdzie kiedy który która które przez przed",
    "id": "tidak kamu mereka sudah belum dengan untuk dalam karena kalau adalah itu ini",
    "vi": "không của được những người đã đang với một bạn chúng mình nếu",
}.items()}
# ... and the few that one other language writes in a sense of its own: spoken "dem" and "nous" (wits), French "perched", Italian "pear tree",
# Polish "their" and "whirl", "you are" in Portugal, Vietnamese "brain" and "old"
_ONLY_BUT = {"de": {"delle", "nous"}, "en": {"dem", "nous"}, "fr": {"perché"}, "it": {"pero"}, "pl": {"ich", "wir", "mich", "dans"}, "pt": {"estás"},
             "vi": {"não", "già"}}
_ONLY_NAMES = frozenset(("minha", "della", "nella", "karena", "ini"))   # with a capital also people: Minha (Korean), Della, Nella, Karena
_KATAKANA_ONLY = re.compile(r"[^\u3041-\u3096\u3400-\u9fff]*[\u30a1-\u30fa][^\u3041-\u3096\u3400-\u9fff]*")
_ONLY_WORD = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ]+(?:['-][A-Za-zÀ-ɏḀ-ỿ]+)*")


def _other_latin(tr, src, src_lang, dst_lang, held):
    """True for a line of a Latin-script language with a word in it that only another one writes (_ONLY): a word or a whole sentence of a third
    language, or a word of the source's. In small letters, or first in its sentence with a word in small letters behind it. Fine: a word between
    two capitals (a title, two names), an address or a tag, a spelling the glossary holds, a word the piece itself prints (of a third
    language only: the source's own words are to be translated), a name that is such a word (_ONLY_NAMES), and a phrase that a Japanese
    piece all in katakana spells out by its sound ("イッヒ・リーベ・ディッヒ": the foreign words are meant)."""
    if src_lang == "ja" and _KATAKANA_ONLY.fullmatch(src):
        return False
    tr = unicodedata.normalize("NFC", tr).replace("’", "'")
    for _kind, tok in verbatim_tokens(tr):
        tr = tr.replace(tok, "\n")
    have = {w for x in held for w in _ONLY_WORD.findall(str(x).casefold().replace("’", "'"))} | _ONLY_BUT.get(dst_lang, set())
    printed = set(_ONLY_WORD.findall(unicodedata.normalize("NFC", src).casefold().replace("’", "'")))
    ms = list(_ONLY_WORD.finditer(tr))
    for i, m in enumerate(ms):
        w, before, after = m.group(0), ms[i - 1].group(0) if i else "", ms[i + 1].group(0) if i + 1 < len(ms) else ""
        if w[:1].isupper():
            opens = re.sub(r"[^\w.!?…:]", "", tr[:m.start()])[-1:]   # (the sign before it, quotes and ¿ ¡ aside)
            if opens not in ("", ".", "!", "?", "…", ":") or not w[1:].islower() or not after[:1].islower():
                continue
        elif not w.islower() or before[:1].isupper() and after[:1].isupper():
            continue
        name, w = w[:1].isupper() and w.casefold() in _ONLY_NAMES, w.casefold()
        if w not in have and any(w in v and (lang == src_lang or w not in printed and not name) for lang, v in _ONLY.items() if lang != dst_lang):
            return True
    return False


def _words_latin(text):
    return re.findall(r"[A-Za-zÀ-ɏḀ-ỿ]+", text)


def foreign_script(tr, dst_lang, src="", src_lang="", held=(), sfx=False):
    """Letters of a script this target language never uses — the narrow gap `source_script` cannot see: a Cyrillic word
    inside a Korean, Japanese or Chinese line (a kept sound effect the model echoed in the wrong script),
    Hangul in a Cyrillic line, kana in a Korean line that is otherwise clean.

    Conservative on purpose: one letter of a script the language never uses is already a fault (there is no honest
    one-letter Cyrillic use inside Korean), Latin is always allowed (names, sound effects), and Han is allowed for ja and
    both Chinese targets and never counted here for ko.

    A script no target uses (Thai, Arabic, Greek ...) is one too, unless the piece `src` prints letters of it. One such letter
    alone among marks is a face, not a word: (´ω`), ಠ_ಠ; a lone Greek letter may also touch a word (β版). In a Cyrillic line
    a Latin word in small letters counts as well (_small_latin; `held`: the glossary's spellings), but not in a sound
    effect; and in a line of a Latin-script language an everyday word that only another one writes (_other_latin). -> the script's
    name, or "" when nothing is out of place."""
    tr = _FACE.sub("", tr or "")
    c = counts(tr)
    allowed = _SCRIPT_OK.get(dst_lang, _SCRIPT_OK_DEFAULT)
    for script, key in _SCRIPT_KEYS:
        if script not in allowed and c[key]:
            return script
    names = [_script_name(ch) for ch in tr if unicodedata.category(ch)[0] != "M"]   # (a vowel mark parts no word)
    printed = {_script_name(ch) for ch in src or ""}
    for i, s in enumerate(names):
        if not s or s in allowed:
            continue
        near = names[max(0, i - 1):i] + names[i + 1:i + 2]
        if s in _SCRIPT_USED or (s not in printed and (s in near or (s != "greek" and any(near)))):
            return s
    if "cyrillic" in allowed and c["cyrillic"] and not sfx and _small_latin(tr, src or "", src_lang, held):
        return "latin"
    if dst_lang in _ONLY and not sfx and _other_latin(tr, src or "", src_lang, dst_lang, held):
        return "latin"
    return ""


def fewer_foreign(tr, was, dst_lang):
    """Two lines for one piece, both with letters their language does not use: is `tr` clearly the better one? At most half
    as many of those letters, and no less of the line itself: as many letters of its own language and as many sentences
    or more (the words left standing are translated, not left out). In doubt: no."""
    fine = set(_SCRIPT_OK.get(dst_lang, _SCRIPT_OK_DEFAULT)) - ({"han"} if dst_lang == "ko" else set())

    def held(t):
        names = [s for s in (_script_name(ch) for ch in _FACE.sub("", t or "")) if s]
        own = sum(s in fine for s in names)
        return len(names) - own, own
    (left, own), (left_was, own_was) = held(tr), held(was)
    return left * 2 <= left_was and left_was > 0 and own >= own_was and len(sentences(tr, dst_lang)) >= len(sentences(was, dst_lang))


def line_faults(src, tr, src_lang, dst_lang, honorifics="drop", glossary=None, locked=(), bubble=True, sfx=False):
    """-> the list of suspicions about one translated line (empty list = nothing seen).
    hard (HARD): empty, echo (the source came back, by its letters), source_lang (a Latin-to-Latin direction whose line
    is mostly the source language's function words: Spanish / Portuguese / German line that is still English),
    source_script (letters of the source language's own script left in the line: kana or Hangul in a Chinese line, kana in
    a German one, Hangul in a Russian one; Han characters alone are fine in Chinese), foreign_script (letters of another
    script the target never uses, see there), no_target_script (letters, but none
    of the target language's script), no_letters (only dots or marks for a line of words), label (a piece label or id
    copied in), mixed (lower-case Latin letters glued to Hangul or kana inside one word: a name half transliterated,
    "모건하son"), stray_latin (a lone Latin letter in a Korean / Japanese line that is no word of the source: an OCR slip
    carried over, see stray_latin), name:<spelling> (with glossary: a name printed in the piece whose agreed spelling the
    line lacks, see name_faults).
    soft: latin (Latin words in a Korean / Japanese / Chinese line that the source did not have as such), long / short
    (far from the source's length), punct (the other language's punctuation), spaces (a Japanese / Chinese line with
    spaces), honorific (a name honorific where the project's rule says to drop it; every Latin / Cyrillic target),
    script_mix (a Chinese line mixing the other script's character forms), digits (a number of two or more digits that the
    source, which has digits itself, does not print: a year or an amount made up), join (" | " or a bullet the source did
    not have), hanging (a Japanese line that stops on a particle: を / へ with no closing mark).
    `bubble` says whether the piece is a balloon (dialogue, written whole) or a caption; `dropped` reads it, so a caption's
    running-on last segment is not counted as a lost sentence. Every caller passes the piece's own kind. `sfx`: the piece
    is a sound effect, which has no sentence to be cut off in."""
    out = []
    tr = (tr or "").strip()
    src = (src or "").strip()
    if not tr:
        return ["empty"] if letters(src) >= 1 else []
    T = langs.target(dst_lang)
    script = T.script
    c, cs = counts(tr), counts(src)
    own = own_count(c, script)
    # echo: the same letters came back (a name or a foreign word alone may rightly stay: only when the source has
    # letters of its own script and the line has none of the target's; a pair whose scripts are the same — English into
    # Spanish, Portuguese or German — is caught by the letters alone)
    same_script = src_lang in langs.TARGETS and langs.target(src_lang).script == script
    # a clock read as a clock is the same time, not the source come back: "7:15 AM" -> "7:15 AM" and "21:15" -> "21:15"
    # are the line a person wants (the AM / PM letters are part of the clock, not words left untranslated)
    clock_here = clock_text(src, src_lang)
    # A Chinese line into Japanese is NOT the same script, although Japanese's own letters are counted as kana + Han: the
    # target's kana are the letters a Chinese line has none of. So a line of Han characters that came back as it was into
    # Japanese is caught by the source's own Han count, not by the target's mixed one.
    src_own = own_count(cs, langs.target(src_lang).script) if src_lang in langs.TARGETS else 0
    # Simplified <-> Traditional: both scripts are "Han", so same_script compared them and an honest line — identical
    # characters, which is exactly what that pair asks for — was a hard echo. The pair's own rule is a script
    # change, not a rewording, so a line is only the source coming back when it still holds a character of the source
    # form; `script_mix` answers that at the character level (only characters whose form differs: 你好, 出口, 東京大學 pass;
    # 這 / 这, 們 / 们, 學 / 学 are caught).
    zh_pair = {src_lang, dst_lang} == {"zh-hans", "zh-hant"}
    if zh_pair:
        if script_mix(tr, dst_lang):
            out.append("echo")
    elif _norm(tr) == _norm(src) and letters(src) - cs["digit"] >= 2 and src_lang != dst_lang \
            and (own == 0 or same_script or (script == "kana" and not c["kana"] and src_own)) \
            and not (clock_here and numbers(tr)):
        # zh -> ja: a Han-only line that is the same in Japanese is often right (李明！, 出口, 注意！, 東京大學): fire only
        # when it holds a Chinese-only function character
        if not (script == "kana" and not _has_cn_function(tr)):
            out.append("echo")
    else:
        e = echo(src, tr, src_lang, dst_lang)
        if e:
            out.append(e)
    # letters of the source's script that the target language does not use (a spelling a person set may hold any: 桜 in a name)
    bare = _FACE.sub("", tr)
    for a in locked:
        bare = bare.replace(str((glossary or {}).get(a) or "\n"), " ")
    o = counts(bare)
    if script == "hangul" and (o["kana"] or o["han"]):
        out.append("source_script")
    elif script == "kana" and o["hangul"]:
        out.append("source_script")
    elif script == "han" and (o["hangul"] or o["kana"]):
        out.append("source_script")
    elif script in ("latin", "cyrillic") and (o["hangul"] or o["kana"] or o["han"]
                                              or (script == "latin" and o["cyrillic"])):
        out.append("source_script")
    # a script this target never uses that the branch above cannot name: a Cyrillic word in a Korean / Japanese / Chinese
    # line, Hangul in a Cyrillic one (a kept sound effect the model echoed in another script)
    if "source_script" not in out and foreign_script(bare, dst_lang, src, src_lang, (glossary or {}).values(), sfx):
        out.append("foreign_script")
    if own == 0 and letters(tr) - c["digit"] >= 2 and "echo" not in out and "source_script" not in out \
            and "source_lang" not in out:
        out.append("no_target_script")
    if letters(tr) == 0 and letters(src) - cs["digit"] >= 2:   # "..." for a line of words
        out.append("no_letters")
    from . import translate   # late: translate imports langs only
    if translate.TAG_RE.search(tr) or translate.HEAD_RE.search(tr) or _ID_HEAD.match(tr):
        out.append("label")
    if script in ("hangul", "kana", "han") and _MIXED.search(tr):
        out.append("mixed")
    if stray_latin(tr, src, src_lang, dst_lang):
        out.append("stray_latin")
    if script in ("hangul", "kana", "han") and own and c["latin"] >= 2:
        # Latin words the source did not print (an English source's words left untranslated; romaji)
        # (a word the source itself printed in Latin letters stays; from English only a short all-capitals name: NATO,
        # R2-D2, and a dotted one written without its dots: U.N. -> UN)
        have = set(re.findall(r"[a-z]{2,}", src.casefold()))
        if src_lang == "en":
            caps = src.upper().replace(".", "")
            new = [w for w in re.findall(r"[A-Za-zＡ-Ｚａ-ｚ]{2,}", tr)
                   if not (w.isupper() and len(w) <= 6 and w.translate(_FULL_LATIN) in caps)]
        else:
            new = [w for w in re.findall(r"[A-Za-zＡ-Ｚａ-ｚ]{2,}", tr) if w.casefold() not in have]
        if new:
            out.append("latin")
    se, te = langs.text_em(src, src_lang), langs.text_em(tr, dst_lang)
    if letters(src) >= 2:
        # Korean and Japanese say much in few letters ("어디 가?" = "Where are you going?"; a telegraphic sign): into
        # English a line may grow more before it is suspicious; into Chinese it gets shorter, not longer
        far = 3.0 * se + 4 if src_lang in ("ko", "ja") and dst_lang == "en" else 2.2 * se + 3
        if script == "han":
            far = 1.8 * se + 3
        if te > far:
            out.append("long")
        elif se >= 8 and te < 0.3 * se:
            out.append("short")
    if script == "han":
        mix = script_mix(tr, dst_lang)
        if mix and len(mix) >= 1:
            out.append("script_mix")
    if new_numbers(src, tr):
        out.append("digits")
    if _JOIN.search(tr) and not _JOIN_SRC.search(src):
        out.append("join")
    if script == "kana":
        if re.search(r"[!?,;]|\.\.\.|(?<![0-9])\.(?![0-9])", tr):
            out.append("punct")
        if not T.spaces and (" " in tr or "　" in tr):
            out.append("spaces")
        if _HANGING_JA.search(tr):
            out.append("hanging")
    elif script == "han":
        # full-width marks; a half-width , . ! ? between Chinese characters is the other language's punctuation
        if re.search(r"(?<=[%s])\s*[,;:!?](?![0-9])" % _CJK_HAN, tr) or re.search(r"(?<=[%s])\.(?=\s|$)" % _CJK_HAN, tr):
            out.append("punct")
        if " " in tr or "　" in tr:
            if re.search(r"[%s]\s+[%s]" % (_CJK_HAN, _CJK_HAN), tr) or "　" in tr:
                out.append("spaces")
        if re.search(r"[。、！？]", tr) and dst_lang == "zh-hans" and re.search(r"[「『]|』", tr):
            out.append("punct")
    elif script == "cyrillic":
        if re.search(r"[。、！？「」『』]", tr):
            out.append("punct")
    elif script == "hangul":
        if re.search(r"[！？。、「」『』]", tr):
            out.append("punct")
    elif script == "latin":
        if re.search(r"[！？。、「」『』〜]", tr):
            out.append("punct")
    if T.honorifics and honorifics != "keep":
        # English keeps the base's own rule; the newer targets need a hyphen and a name before the suffix
        if (_HONORIFIC_EN if dst_lang == "en" else _HONORIFIC_OTHER).search(tr):
            out.append("honorific")
    if dst_lang == "ko" and src_lang == "ja" and _HONORIFIC_KO.search(tr):
        out.append("honorific")
    if glossary:
        out += name_faults(src, tr, glossary, src_lang, locked)
    if dropped(src, tr, src_lang, dst_lang, bubble=bubble, sfx=sfx):
        out.append("dropped")
    return out


def hard(faults):
    """The suspicions that are worth one more request to the model (a left-out glossary name among them: a name called
    out twice was dropped whole when the reading garbled its first copy)."""
    return [f for f in faults if f in HARD or str(f).startswith("name:")]


def name_faults(src, tr, glossary, src_lang, locked=()):
    """["name:<spelling>", …] for each glossary name printed in the piece whose agreed spelling the line does not hold.
    A name in Latin letters counts only as a whole word in any case ("US" is not in "RUSSIA"); entries that break the
    glossary rule (glossary_faults: US = the pronoun, a sentence) hold no line to them, except the ones a person set
    (`locked`: their source spellings, job.json names.set; the rule is for the model's entries)."""
    out = []
    src, low = src or "", (tr or "").casefold()
    for a, b in (glossary or {}).items():
        if not a or not b or (a not in locked and glossary_faults(a, b, src_lang)):
            continue
        if a.isascii():
            printed = re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", src, re.I)
        else:
            printed = a in src or "".join(a.split()) in "".join(src.split())
        if printed and b.casefold() not in low:
            out.append("name:" + a)
    return out


# ---------------------------------------------------------------- stray Latin letters (an OCR slip carried over)
# The reading turns a run of marks into a Latin letter (a dash and !!! read as a dash and "Ｗ"), and the model copies it to the end of a
# Korean caption. In a Korean / Japanese line a Latin run of one or two letters that stands alone (no letter or digit
# of any script right before or after it) is such a slip unless the piece prints it as a word: an English source's
# "PLAN B" stays "플랜 B", "ＰＣつけて" may become "PC 켜 줘". A letter glued to a word is no slip (A형, Tシャツ, 100g),
# and two capitals are kept as an acronym. In a Korean / Japanese source a Latin run with no letter or digit within a
# space of it (a lone "Ｗ" after a dash at the end of a line) is no word either: it is the same slip in the reading.
# A letter that a sign joins to more is part of a name on both sides, whatever the other side prints (F-15J, K-POP for
# 케이팝, S.O.S, Q&A, L'Arc, A+): a hyphen before any word, one of the signs between Latin letters or digits, a plus behind.
# A dash is no such sign, and neither is a hyphen behind a Korean / Japanese / Chinese word ("…라고-W" is the slip).
# A source also prints a letter alone on purpose: in brackets or quotation marks of its own (「Ｘ」, (A)), before a colon, a
# sharp or a flat (Q:, C#), as an initial (J. Smith). A slip stands behind a dash or a "!", never so.
_WORDISH = r"A-Za-zＡ-Ｚａ-ｚ0-9０-９가-힣ㄱ-ㅣぁ-ヿ㐀-鿿々"
_LONE_LATIN = re.compile(r"(?<![%s])[A-Za-zＡ-Ｚａ-ｚ]{1,2}(?![%s])" % (_WORDISH, _WORDISH))
_LATIN_RUN = re.compile(r"[A-Za-zＡ-Ｚａ-ｚ]+")
_NEAR_WORD = re.compile(r"[%s] ?$" % _WORDISH)
_WORD_NEAR = re.compile(r"^ ?[%s]" % _WORDISH)
_HYPHENS = r"\-‐‑−－"
_JOINS = _HYPHENS + r".．&＆/／'’・·"
_LATIN_DIGIT = r"A-Za-zＡ-Ｚａ-ｚ0-9０-９"
_NAME_GOES_ON = re.compile(r"[%s][%s]|[%s][%s]|[+＋]" % (_HYPHENS, _WORDISH, _JOINS, _LATIN_DIGIT))
_NAME_BEFORE = re.compile(r"[%s][%s]$" % (_LATIN_DIGIT, _JOINS))
_ON_PURPOSE = re.compile(r"[:：#＃♯♭]|[.．] ?[%s]" % _WORDISH)
_LETTER_OPENS, _LETTER_CLOSES = "(（[［「『【〈《<＜\"“'‘", ")）]］」』】〉》>＞\"”'’"


def _in_name(text, m):
    """Is this Latin run joined by a sign to more of a name (F-15J, S.O.S, A+)?"""
    return bool(_NAME_GOES_ON.match(text, m.end()) or _NAME_BEFORE.search(text[max(0, m.start() - 2):m.start()]))


def _on_purpose(text, m):
    """Does this Latin run of a source stand alone on purpose (「Ｘ」, Q:, C#, J. Smith)?"""
    i = _LETTER_OPENS.find(text[m.start() - 1]) if m.start() else -1
    return bool(_ON_PURPOSE.match(text, m.end())) or (i >= 0 and text[m.end():m.end() + 1] == _LETTER_CLOSES[i])


def _source_latin_words(src, src_lang):
    """The Latin runs a source prints as words (upper case, full-width read as half-width)."""
    out = set()
    for m in _LATIN_RUN.finditer(src or ""):
        if src_lang in ("ko", "ja") and not (_NEAR_WORD.search(src[:m.start()]) or _WORD_NEAR.match(src[m.end():])
                                             or _in_name(src, m) or _on_purpose(src, m)):
            continue   # alone among marks: a reading slip, no word
        out.add(m.group(0).translate(_FULL_LATIN).upper())
    return out


def _stray_runs(tr, src, src_lang, dst_lang):
    """stray_latin's runs as matches in the line (a slip's letter may also stand in a name of the same line)."""
    if dst_lang not in ("ko", "ja", "zh-hans", "zh-hant"):
        return []
    have = _source_latin_words(src, src_lang)
    out = []
    for m in _LONE_LATIN.finditer(tr or ""):
        w = m.group(0).translate(_FULL_LATIN)
        if w.upper() in have or (len(w) == 2 and (w.isupper() or w.upper() in _SHORT_WORDS)) or _in_name(tr, m):
            continue
        if dst_lang == "ja" and w.lower() in ("w", "ww"):   # ｗ = laughing in a Japanese chat line
            continue
        out.append(m)
    return out


def stray_latin(tr, src, src_lang, dst_lang):
    """-> the lone Latin runs of a Korean / Japanese / Chinese line that are OCR slips (see above); [] for other targets
    (a Latin-script target's letters are its own, and a Cyrillic target's line has no Hangul / kana to confuse them)."""
    return [m.group(0) for m in _stray_runs(tr, src, src_lang, dst_lang)]


def drop_stray_latin(tr, src, src_lang, dst_lang):
    """The line without its stray Latin letters (stray_latin), with the spaces around them tidied; unchanged when none."""
    runs = _stray_runs(tr, src, src_lang, dst_lang)
    if not runs:
        return tr
    t = tr
    for m in reversed(runs):
        t = t[:m.start()] + t[m.end():]
    t = re.sub(r"[ \t]{2,}", " ", t)
    return re.sub(r"\s+(?=[,.!?…、。！？])", "", t).strip()


# ---------------------------------------------------------------- verbatim tokens (an address, a handle, a tag)
# An e-mail address, a web address, an @handle or a #tag is printed once on the page and means nothing to translate: a
# model that "localises" one corrupts something the reader has to type. Full-width forms (＠ ＃ and full-width letters and
# digits) are read as their ASCII forms when finding them, so a project set in full-width Latin still finds its tokens.
_FW = {chr(c): chr(c - 0xFEE0)
       for c in (*range(0xFF21, 0xFF3B), *range(0xFF41, 0xFF5B), *range(0xFF10, 0xFF1A), 0xFF20, 0xFF03,
                 0xFF0E, 0xFF0F, 0xFF3C, 0xFF0D)}   # ＠ ＃ ． ／ ＼ － have no letter of their own in that block
# The four alternatives sit in one group so the lookbehind and the lookahead hold for every one of them: with "|" binding
# looser, they guarded the mail and the handle alone, so "url" and "bare" were tried inside words (50,000 x "a." took 50 s)
# and a censored word's "#" or "@" counted as a tag ("f#ck", "d@mn").
# The url body and a bare address's path are printable ASCII: Korean particles and Chinese / Japanese written onto an
# address ("www.example.com에서", "help@example.com咨询") are no part of it, and full-width forms are mapped to ASCII before
# matching anyway. In an e-mail domain Han characters may stand in the labels before the last dot (a localised name), and
# the last label is ASCII letters, two or more: "help@example.com咨询" stops at ".com".
_VERBATIM = re.compile(
    r"""(?<![A-Za-z0-9._%+-])(?:"""
    r"""(?P<mail>[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9\u4e00-\u9fff-]+\.)+[A-Za-z]{2,})"""
    r"""|(?P<url>(?:https?://|www\.)[!-;=?-~]+)"""
    r"""|(?P<bare>(?:[A-Za-z0-9-]+\.)+[a-z]{2,}(?![A-Za-z])(?:/[!-;=?-~]*)?)"""
    r"""|(?P<handle>[@#](?![A-Za-z0-9._-]*@)[A-Za-z0-9._-]*[A-Za-z0-9_-])"""   # no handle that runs into an address's "@"
    r""")(?![A-Za-z0-9-])""")
# the closing marks a sentence may end an address with: "…" and the quotation marks too, so a URL inside “…” keeps its
# own characters and does not take the quote in (a translation's own closing mark must not be cut away)
_TRAIL = ".,;:!?'\")]}>”’»…"


def _ascii_forms(text):
    """The text with full-width ＠ ＃ letters and digits read as ASCII (same length, so a match's place still holds)."""
    return "".join(_FW.get(ch, ch) for ch in text or "")


# the scripts that write words straight onto an address (a Korean particle, Chinese / Japanese after an e-mail): a token
# touching one of those is still the address, as it was before the url body became ASCII only
_CJK = ((0x1100, 0x11FF), (0x3130, 0x318F), (0xA960, 0xA97F), (0xAC00, 0xD7FF), (0x3040, 0x30FF), (0x31F0, 0x31FF),
        (0xFF66, 0xFF9F), (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF),
        (0x3005, 0x3006),    # 々 and 〆: the repeat and the closing mark of a Japanese word
        (0xFFA0, 0xFFDC))    # half-width Hangul


def _is_cjk(ch):
    """A Hangul, kana or Han letter (with 々, 〆 and half-width Hangul): those write a word straight onto an address, so
    they end no token."""
    o = ord(ch)
    return any(a <= o <= b for a, b in _CJK)


def _word_char(ch):
    """A letter, a mark or a digit — what a token class leaves out when it is outside ASCII (é, ß, м, 一 is no such)."""
    return bool(ch) and unicodedata.category(ch)[0] in "LMN"


def _glued(ch):
    """A letter, mark or digit that a token class leaves out, other than the scripts that write words onto an address."""
    return _word_char(ch) and not _is_cjk(ch)


def _piece_of_longer(text, start, tok):
    """True when the token is a piece of something longer that the class could not hold whole: a letter, mark or digit of
    another script sits directly against it ("www.bäckerei.example" -> the class stops at "www.b"), or it ends in a sign
    that is no letter or digit with a letter right after it ("https://…/wiki/漫画" -> "…/wiki/", "…/search?q=漫画" ->
    "…/search?q="). Such a piece is no address, and the model's own copy of the line stands: holding the piece would
    paste source letters into the translation or cut the model's own."""
    end = start + len(tok)
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    return _glued(before) or _glued(after) or (bool(tok) and not tok[-1].isalnum() and _word_char(after))


def _clean_token(t):
    """A token without the mark that ended the sentence around it ("see www.example.com." -> the address), and without an
    English possessive's "'s" / "’s" that is no part of it ("Check www.example.com's shop"); a path ending in "/" keeps the
    slash (it is what makes the piece check know the address went on)."""
    t = t.rstrip(_TRAIL)
    if t.endswith(("/s", "/S")):
        return t
    if t.endswith(("'s", "’s")):
        t = t[:-2]
    return t


def _spans(text):
    """The token found in a text with where each one sits and which kind it was found as: (kind, as printed, start).
    A token that is a piece of something longer the classes cannot hold whole is left out (see _piece_of_longer): the
    address holds a letter outside ASCII, so "www.bäckerei.example" stops at "www.b" and that piece is no address."""
    out = []
    for m in _VERBATIM.finditer(_ascii_forms(text)):
        tok = _clean_token(m.group(0))
        if not tok:
            continue
        kind = ("mail" if m.group("mail") else "url" if m.group("url")
                else "bare" if m.group("bare") else "handle")
        if kind == "handle" and len(tok) < 2:   # a lone "@" or "#" is no handle
            continue
        if _piece_of_longer(text or "", m.start(), tok):
            continue
        out.append((kind, (text or "")[m.start():m.start() + len(tok)], m.start()))
    return out


def verbatim_tokens(text):
    """The tokens a line must keep letter for letter, in the order they are printed: e-mail addresses, web addresses
    (http(s)://…, www.…, or a bare name.tld/…), @handles and #tags over Latin letters, digits, "_", "." and "-". Full-width
    forms (＠ ＃ and full-width letters and digits) are read as their ASCII forms when finding them; a token is returned as
    it was written, so a full-width address is held against a full-width copy in the translation. -> [(kind, token)] with
    kind "mail" / "url" / "bare" / "handle"."""
    return [(kind, tok) for kind, tok, _ in _spans(text)]


def keep_verbatim(src, tr):
    """The translation with every token of the source held exactly as the source prints it. The tokens the translation
    already holds (compared in ASCII form) are taken out first, and then what is left is paired: for each remaining source
    token, the translation's remaining token of the same kind, in the same order, is the model's altered copy of it and is
    replaced by the source's — never across kinds: an e-mail address, a web address and an @handle are not each other's
    altered copy, and a wrong address put in is worse than a reworded one left alone. Taking the held tokens out first is
    what keeps a reordered line in the model's order: two addresses the model wrote the other way round are both held, so
    neither is mistaken for the other's altered copy and swapped back (a credits line naming the wrong person). A kind
    whose remaining tokens the translation has none of is left alone (the model dropped the address, which is the
    person's to see, not this rule's to invent). A kind is paired only when the source and the translation have the same
    number of its tokens left: a piece of an address the token classes cannot hold whole is dropped on one side alone, and
    the other side's copy of it is then one token more, so an in-order pairing would give the source's next address of that
    kind to the wrong token. Only the tokens change: every other character of the line stays where it is, and a line with
    nothing to change comes back unchanged."""
    if not tr:
        return tr
    want = _spans(src)
    have = _spans(tr)
    if not want or not have:
        return tr
    # The tokens the translation already holds are taken out of the pairing first: two tokens of one kind that the model
    # put in another order are then both "held", so neither is taken for the other's altered copy and swapped back.
    pool = {}      # (kind, ascii text) -> the places the translation holds it, earliest first
    for hk, h, start in have:
        pool.setdefault((hk, _ascii_forms(h)), []).append(start)
    held_at = set()   # the translation's places a source token already holds
    left_want = []
    for kind, tok, _ in want:
        here = pool.get((kind, _ascii_forms(tok)))
        if here:
            held_at.add(here.pop(0))
        else:
            left_want.append((kind, tok))
    if not left_want:
        return tr
    # what is left pairs within its own kind, in order, so the whole line stays linear. Never across kinds: a piece the
    # token classes could not hold whole is left out of the count, so a source with one held address and one dropped piece
    # would otherwise put its one address where the model's other one stands (a wrong address is worse than a reworded one)
    by_kind = {}
    for hk, h, start in have:
        if start not in held_at:
            by_kind.setdefault(hk, []).append((h, start))
    left_n = {}     # kind -> how many of the source's tokens of that kind are left to pair
    for kind, _ in left_want:
        left_n[kind] = left_n.get(kind, 0) + 1
    edits = []      # (start, end, replacement), by place in the translation
    seen = {}       # kind -> how many of the translation's own tokens of that kind were taken already
    for kind, tok in left_want:
        same = by_kind.get(kind)
        n = seen.get(kind, 0)
        # only when both sides have as many of that kind left: a piece dropped on one side alone leaves the other side
        # holding the address it copied whole, so one token more — and pairing in order would then hand the source's next
        # address of that kind to the model's copy of the dropped one (a query link replaced by the help link, a credits
        # line naming one person twice). With no equal count, that kind is left as the model wrote it
        if not same or len(same) != left_n[kind] or n >= len(same):
            continue
        h, start = same[n]
        seen[kind] = n + 1
        edits.append((start, start + len(h), tok))
    if not edits:
        return tr
    out, last = [], 0
    for start, end, rep in sorted(edits):
        if start < last:
            continue
        out.append(tr[last:start])
        out.append(rep)
        last = end
    out.append(tr[last:])
    return "".join(out)


def own_letters(text, lang):
    """How many letters of a language's own script a text holds, by its profile (ko: Hangul; ja: kana + kanji; en, es, pt,
    de: Latin; ru: Cyrillic; zh-hans / zh-hant: Han characters)."""
    return own_count(counts(text), langs.target(lang).script)


# ---------------------------------------------------------------- piece checks (a whole piece, not only its line)
def sfx_kept(u, entry, opts):
    """True when a sound effect stays in the source language although 🔊 is on (options.sfx): the piece is kind "sfx",
    marked keep, and has real lettering (not one or two stray letters). With 🔊 on, translate.keep_default keeps such a
    piece only when the model gave no line in the target language: a suspicion either way. Not with 🖼 "speech bubbles
    and narration only" (art_text.left): there every sound word stays as drawn by the person's choice. Nor a number, an address,
    a sign or words in the target language read as a sound effect (art_text.same): it stays as printed on purpose."""
    opts = opts or {}
    return bool(opts.get("sfx") and (u or {}).get("kind") == "sfx" and (entry or {}).get("keep") and not art_text.left(u, opts)
                and not art_text.same(u, opts)
                and letters((u or {}).get("src")) and not junk_source((u or {}).get("src")))


# A line found as a sound effect that is really speech: a short call through a door ("밥 먹자!" = let's eat!) read in big
# letters. It ends in a verb or sentence ending and an ! or ?; cries and sound words do not.
_KO_END = re.compile(r"[가-힣](?:어|아|라|해|줘|와|요|까|니|냐|자|지|래|게|다|네|마|서|봐|가)\s*[!?！？~〜…]+\s*$")
_KO_CRY = set("아어으오우이에와야악앗윽헉흑휴흥하호히헤후음")
_JA_END = re.compile(r"[ろれてなよぞかだねせ][!?！？〜ー…]*[!?！？]\s*$")
_JA_CRY = set("あいうえおぁぃぅぇぉっゃゅょわー〜")


def speech_like(text, lang):
    """True when a piece read as a sound effect reads like speech: ko a syllable before a verb / sentence ending + !/?
    (not a cry made of 아 / 으 / 악 …); ja hiragana or kanji ending in ろ / て / な / よ / ぞ / か … + ！/？ (katakana sound
    words and cries are not speech); en two different words with an everyday word among them (PASS THE SALT!, HELP ME!)."""
    t = (text or "").strip()
    if not t:
        return False
    if lang == "ko":
        syl = [ch for ch in t if "가" <= ch <= "힣"]
        return bool(_KO_END.search(t)) and len(syl) >= 2 and not all(ch in _KO_CRY for ch in syl)
    if lang == "ja":
        kana = [ch for ch in t if "ぁ" <= ch <= "ゖ" or "一" <= ch <= "鿿"]
        return bool(_JA_END.search(t)) and len(kana) >= 2 and not all(ch in _JA_CRY for ch in kana)
    if lang != "en":
        return False
    words = re.findall(r"[A-Za-z']+", t.upper())
    return len(set(words)) >= 2 and bool(re.search(r"[!?]\s*$", t)) and any(
        w.replace("'", "") in _SHORT_WORDS or w in _COMMON_EN or w in ("DON'T", "OPEN", "STOP", "HELP", "COME", "LET") for w in words)


def speech_kept(u, entry, opts):
    """True when a piece found as a sound effect stays in the source language while 🔊 is off although it reads like
    speech (speech_like): a line the reader needs was left untranslated."""
    opts = opts or {}
    return bool(not opts.get("sfx") and (u or {}).get("kind") == "sfx" and (entry or {}).get("keep")
                and speech_like((u or {}).get("src"), opts.get("src") or "ja"))


# ---------------------------------------------------------------- glossary sanity
# The glossary (job.json "glossary") is sent with every later page (up to 80 entries), so a wrong entry forces its wrong
# reading onto the rest of the project. The model's "names" list held whole sentences, interjections, phrases with particles
# and OCR slips. The rule, for each names pair the model gives (translate.collect keeps only entries
# without faults; translate.user_text sends only entries without faults other than "not_printed"):
#   long        the source spelling has more letters than GLOSS_MAX[src] (ja / ko 12, en 30) or more words than GLOSS_WORDS[src]
#               words, or the translation more than 40 characters: a sentence or a phrase, not a name.
#   sentence    sentence punctuation in either spelling (。、！？!?…,;: quotes, ".."); a lone "." stays (Dr., U.S.).
#   kana        a Japanese source spelling in hiragana only: in a kana-only comic that is an ordinary word or a phrase
#               with particles (ねえまって, あかいはな), and an OCR slip of one (さくう for さくら). The hint teaches the model the
#               common kana words instead; a character's name written in hiragana is then translated by its sound on
#               each page (less sure, but never a phrase that forces later lines).
#   lone_sound  the entry is a whole piece by itself, in kana only (no kanji): a sound effect or a cry found as a bubble
#               (an OCR slip of one, too). A katakana name shouted alone is then not stored from that piece.
#   not_printed the source spelling is printed in none of the pieces of the request (compared without spaces and case):
#               a reading the model corrected or made up.
#   common      an English source word that is an everyday word, not a name: in an all-capitals comic "US" is the
#               pronoun far more often than the country, and an entry US -> 미국 pushes "us" -> "America" into lines.
#   abbrev      a dotted abbreviation of one or two letters (S.E., N.): a direction or an initial, not a fixed term.
#   numeral     the source and the translation hold different numbers (a roman numeral, digits, 三世): Henry Gale I is not
#               ヘンリー・ゲール３世, and the wrong entry turns an ancestor into his grandson on every later page.
#   cut         a Japanese translation that ends in a small kana or ッ: a name cut short.
#   half        the translation is half in the source's own script and half in another (うちの町の 소식지,
#               ボブ・ミラly): a stored half-translation forces untranslated words onto every later page.
#   joined      an English name of several words spelled in Hangul word by word (two words or more) but with fewer
#               words: two run together, a slip every later page copies (a term made one word, 국가우주국, passes).
GLOSS_MAX = {"ja": 12, "ko": 12, "en": 30}
GLOSS_WORDS = {"ja": 2, "ko": 3, "en": 3}
_COMMON_EN = frozenset("THE AND BUT FOR YOU HIM HER HIS SHE THEY THEM OUR YOUR ITS ALL ONE NOT YES WHO WHAT THIS THAT "
                       "HERE THERE NOW HEY SIR BOSS GUY GUYS".split())
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
_KANJI_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_ABBREV = re.compile(r"^(?:[A-Za-z]\.){1,2}$")
_CUT_JA = re.compile(r"[ッャュョァィゥェォ]$")


def name_numbers(text):
    """The numbers in a name: digits (also full-width), a roman numeral after the first word (Gale I, Henry VIII; also
    Ⅰ – Ⅹ), a kanji numeral before 世 (三世)."""
    t = (text or "").translate(_DIGITS)
    vals = set()
    for n in re.findall(r"[0-9]+", t):
        # the leading zeros go first: "0000000000000001" is the number 1, and that is true of a run too long for int()
        # (Python refuses int() of 4,300+ digits, so the zeros of a padded run would otherwise hit that limit). Only what
        # is left is measured, so a run of 15 digits or fewer is an int and a longer one its own digit string, and two
        # names holding the same long run still match
        m = n.lstrip("0") or "0"
        vals.add(int(m) if len(m) <= 15 else m)
    words = re.findall(r"[A-Za-z]+", t)
    vals |= {_ROMAN[w] for w in words[1:] if w in _ROMAN}
    vals |= {ord(ch) - 0x215F for ch in t if 0x2160 <= ord(ch) <= 0x2169}
    vals |= {_KANJI_NUM[k] for k in re.findall(r"([一二三四五六七八九十])世", t)}
    return vals
_SENT_MARKS = re.compile(r"[。、！？!?…‥，,;；:：「」『』\"“”]|\.\.|．．")
_HIRA_ONLY = re.compile(r"^[ぁ-ゖー〜～っ゛゜・\s]+$")
_KANA_ONLY = re.compile(r"^[ぁ-ゖァ-ヺー〜～゛゜・\s]+$")


def _bare(text):
    return "".join(ch for ch in (text or "").casefold() if ch.isalnum())


def glossary_faults(src, tr, src_lang, pieces=None):
    """-> the reasons a names pair is no name or fixed term ([] = store it). pieces: the source texts of the request's
    pieces (None = not known: "not_printed" and "lone_sound" are not checked). See the rule above."""
    src, tr = (src or "").strip(), (tr or "").strip()
    out = []
    if not src or not tr:
        return ["empty"]
    n = sum(1 for ch in src if ch.isalnum())
    if (n > GLOSS_MAX.get(src_lang, 12) or len(src.split()) > GLOSS_WORDS.get(src_lang, 3) or len(tr) > 40):
        out.append("long")
    if _SENT_MARKS.search(src) or _SENT_MARKS.search(tr):
        out.append("sentence")
    if src_lang == "ja" and _HIRA_ONLY.match(src):
        out.append("kana")
    if src_lang == "en" and (_bare(src).upper() in _COMMON_EN or _bare(src).upper() in _SHORT_WORDS):
        out.append("common")
    if _ABBREV.match(src):
        out.append("abbrev")
    c = counts(tr)
    own = {"ko": c["hangul"], "ja": c["kana"], "en": c["latin"]}.get(src_lang, 0)   # a name's translation: the target's
    other = c["hangul"] + c["kana"] + c["han"] + c["latin"] - own - (c["han"] if src_lang == "ja" else 0)   # script
    if own and other:
        out.append("half")
    a, b = name_numbers(src), name_numbers(tr)
    if a and b and a != b:
        out.append("numeral")
    if _CUT_JA.search(tr):
        out.append("cut")
    if (src_lang == "en" and c["hangul"] and "." not in src and any(len(w) >= 4 for w in tr.split())
            and 2 <= len(tr.split()) < len([w for w in src.split() if any(ch.isalpha() for ch in w)])):
        out.append("joined")   # a name written in Hangul word by word, two of its words run together
    if pieces is not None:
        bare = _bare(src)
        texts = [_bare(p) for p in pieces if p]
        if bare and not any(bare in t for t in texts):
            out.append("not_printed")
        elif src_lang == "ja" and _KANA_ONLY.match(src) and bare in texts:
            out.append("lone_sound")
    return out


_SHORT_WORDS = frozenset(
    "I A O OK NO GO HI OH AH UH HM HA HO HE ME WE UP IT IS SO MY YO EH UM OW EW AW ON IN AT TO DO IF OR AN AS BE BY OF US AM YA "
    "YE OI OY MM SH PS TV DR MR MS VS".split())


# Real two- and three-letter words of the sources whose short words are not English's (a piece "El" or "ir" is lettering)
_SHORT_WORDS_BY_LANG = {
    # the everyday one-word balloons: a call, an answer, a question. ACCENTED forms count — ¡Sí! and ¿Tú? are a whole line
    # of a Spanish balloon, and without them the piece started "keep original" and stayed untranslated.
    "es": frozenset("el la lo los las un una y o a de en es mi tu su al si sí no sé me te se ya ir he ha ve di "
                    "él tú sí más qué quién cómo dónde cuándo por qué va voy ven aquí ahí".split()),
    "pt": frozenset("o a e é um uma de do da em no na ao os as me te se já não eu tu ele ela vai vou vem aqui aí "
                    "sim mas quê quem como onde quando".split()),
    "de": frozenset("am an im in zu es er sie du ihr wir ob wo da ja so nun nur ich mich mir uns euch wer was wie "
                    "wohin hier weg los und nein doch".split()),
    "ru": frozenset("я ты он она мы вы да нет не что кто где как тут там ну вот эй ух ах ох".split()),
    # the last six sources' one- and two-letter words (a longer reading is lettering anyway): a lone "Où ?", "Sì!", "Tak",
    # "Ya" or "Ừ" is a whole balloon. Ukrainian needs none: a Cyrillic letter is always lettering
    "fr": frozenset("à a y où ou et je tu il on ne le la un de du en au si ça ce là va hé ma ta sa me te se ni ô "
                    "oui non moi toi lui qui quoi".split()),
    "it": frozenset("a e è o i il lo la le un di da in su se si sì no ma tu io ci ne va mi ti fa ho ha là "
                    "già può ehi chi che".split()),
    "pl": frozenset("a i o u w z ty ja on my wy co to tu no ta do na po za że ze we ku od aż ej aj oj "
                    "tak nie kto gdzie".split()),
    "id": frozenset("ya di ke ia ga si oh ah eh hm yo om "
                    "aku kau dia apa ini itu sih kok".split()),
    "vi": frozenset("à á ạ ả ừ ồ ô ơ ê ờ ở ư ừm dạ ơi hả hử nè ai đi có gì là và mà ra vô ăn đó ấy ta tớ mẹ bố em "
                    "anh chị ông cô bà".split()),
    "zh-hans": frozenset("我 你 他 她 好 是 不 沒 没 的 了 嗎 吗 呢 吧 啊 喂 走 來 来 去".split()),
    "zh-hant": frozenset("我 你 他 她 好 是 不 沒 的 了 嗎 呢 吧 啊 喂 走 來 去".split()),
}

_SPEAK_MARKS = frozenset(".．。…‥・·!！?？~〜～ー―—–♥♡❤♪♫♬★☆")


def stray_marks(src):
    """A reading without any letter or digit whose marks say nothing: a lone "=", "'", "-", "√" (two motion lines beside
    a head were read as "=" and listed as a sound-effect line). Marks that speak are lettering: dots, "!", "?", "~", a
    long dash, a heart, a note, a star ("…", "!?" or "♥" alone are real pieces)."""
    t = "".join((src or "").split())
    return bool(t) and not any(ch.isalnum() or ch in _SPEAK_MARKS for ch in t)


HELD_LEAST = 5   # holds_text: a reading of fewer letters is held only as a whole
HELD = 0.6       # holds_text: this share of the small reading, in runs of two letters and more in the big one's order
HELD_EDGE = 0.4  # held_where: a box whose middle lies in the first / last this share of its big box (along the reading)


def held_where(inner, outer, vertical=False):
    """Where a box found inside a bigger one lies in it, along the reading, for holds_text: "start" when its middle is in
    the big box's first HELD_EDGE (the top; for vertical right-to-left text the right side), "end" in its last HELD_EDGE
    (the bottom; the left side), None in between (a middle line of three) or without two boxes."""
    try:
        x0, y0, x1, y1 = (float(v) for v in outer[:4])
        if vertical:
            span, at = x1 - x0, x1 - (float(inner[0]) + float(inner[2])) / 2
        else:
            span, at = y1 - y0, (float(inner[1]) + float(inner[3])) / 2 - y0
    except (TypeError, ValueError, IndexError):
        return None
    if span <= 0:
        return None
    return "start" if at < HELD_EDGE * span else "end" if at > (1 - HELD_EDGE) * span else None


HELD_MOST = 500   # holds_text: longer readings are not compared letter by letter (that time grows with the cube of their length)


def holds_text(big, small, where=None):
    """Does the big box's reading already hold the small box's text (a box found inside a bigger one: detect.settle_inner,
    translate.apply_reread)? Compared as text, letters and digits only, in any case: the small reading stands in the big
    one, or runs of two and more letters they share in the same order make up HELD of it (the two readings of one line
    differ by a letter or two; from HELD_LEAST letters on: "run" shares "un" with "… you not …"). Asked letter by
    letter, any English line was "held" by any other (26 letters): a balloon's second line in a box of its own was
    dropped, its words missing from the piece and the translation. A small reading without letters is held.
    A reading under HELD_LEAST letters ("IT", "you.") stands in many lines, so with `where` (held_where: the small box
    in the big box's "start" or "end") it is held only when the big reading starts / ends with it: a short last line
    whose word also stands in line 1 is not dropped when the big box read line 1 only. Without `where`, anywhere."""
    a = "".join(c for c in (big or "") if c.isalnum()).casefold()
    b = "".join(c for c in (small or "") if c.isalnum()).casefold()
    if not b:
        return True
    if len(b) < HELD_LEAST:
        return a.endswith(b) if where == "end" else a.startswith(b) if where == "start" else b in a
    if b in a:
        return True
    if len(a) < HELD * len(b) or max(len(a), len(b)) > HELD_MOST:   # (too short to hold it, or too long to compare)
        return False
    same = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(m.size for m in same if m.size >= 2) >= HELD * len(b)


READ_LEAST = 5       # doubtful_reading: readings under this many letters say nothing (a sound, "Yes.")
READ_SHARED = 0.85   # ... and the share of the finder's letters the text as read must hold
READ_MOST = 500      # ... and longer ones are not compared letter by letter: the time grows with the cube of the length
_ONE_FORM = str.maketrans("ゐゑをゔぢづぁぃぅぇぉゃゅょっゎđł", "いえおぶじずあいうえおやゆよつわdl")
_ONE_FORM.update({i: _ONE_FORM.get(i - 0x60, i - 0x60) for i in range(0x30A1, 0x30F7)})   # (katakana as hiragana)


def _read_letters(t, long=False):
    """A reading's letters and digits, one form each, for doubtful_reading: any case, no accents, one kind of kana (old and
    small ones as the usual ones), no long-sound mark (`long`: with it), Traditional characters as the Simplified ones."""
    out = []
    for c in unicodedata.normalize("NFKC", t or "").casefold():
        if c.isalnum() and (long or c != "ー"):
            out.append(unicodedata.normalize("NFD", c)[0] if ord(c) < 0x2000 else _SIMP_OF_TRAD.get(c, c))
    return "".join(out).translate(_ONE_FORM)


SEEN_RUN, SEEN_BLOCK = 4, 2   # nothing_lost: so many letters left out in one go count (of a block of its own: so many) …
SEEN_SAME = 0.85              # … in a copy that has this share of its letters from the finder's text
SEEN_FEW, SEEN_ONE = 2, 20    # … or so many, where the two readings are one text otherwise (one letter in SEEN_ONE may differ)
GUESS_SHARED, GUESS_MOST = 0.6, 20   # two_guesses
JUMBLED_LEAST, JUMBLED_SHARED = 6, 0.6   # jumbled: a copy of so many letters or more, this share of them the finder's …
JUMBLED_BACK, JUMBLED_STRETCH = 2, 7     # … with so many steps back in the finder's text, and fewer letters than this between two of them
AGAIN_RUN, AGAIN_SHARED = 3, 0.5         # said_again: a stretch of so many letters, in a copy that has this share of its letters from the finder's text
SEEN_APART = 0.5              # in_the_wrong_piece: two texts with less than this share of their letters in common are two texts
SEEN_THERE = 0.9              # only_its_own: the share of a neighbour's words that its own text must still say, if it is not what the finder saw
_RUBY = re.compile("[\u3040-\u309f\u30fc]+")
_KANJI = re.compile("[\u3005\u3400-\u9fff]*")
_HAN, _KANA_HAN = re.compile("[\u3400-\u9fff]"), re.compile("[\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff]")
_OPENS = "\"'([{\u300c\u300e\uff08\u3010\u201c\u2018\u00bf\u00a1"
_SPELT = re.compile("[^\\W\\d_\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u9fff\uac00-\ud7af]")   # a letter of a script whose words stand apart


def nothing_lost(copy, finder, parts=(), sep=" "):
    """The translator model's copy of a piece with the words the finder saw there and the copy leaves out put back in their place. (Two
    texts in one balloon: the copy sometimes holds only the first; the words of the second were erased and stood in no line.) Only words
    left out whole: SEEN_RUN letters in a row, or a block of the piece (`parts`: the blocks' texts) of SEEN_BLOCK letters, with nothing in
    their place in the copy (other words there: read otherwise, the copy is right) and not elsewhere in it (the finder sometimes finds a
    text twice, or says one sound over and over); of a script with spaces whole words, between words of the copy. Not the small kana beside kanji that say how they are
    read (three a kanji at most). A copy that reads much of the piece otherwise gets only whole blocks back: a mix of two readings is
    neither. SEEN_FEW letters are enough where the two readings are one text apart from that gap (a word like "we", a line's last two
    letters); not letters that only moved, a sound or syllable said once more, or a gap where the copy draws the sound out (ー)."""
    a, b = ([(x, i) for i, c in enumerate(t or "") for x in _read_letters(c)] for t in (copy, finder))
    if not a or len(b) < SEEN_BLOCK or max(len(a), len(b)) > READ_MOST:
        return copy
    has, blocks, at = "".join(x for x, _i in a), set(), 0
    whole = "".join(x for x, _i in b)
    for p in parts if len(parts) > 1 else ():
        t = _read_letters(p)
        k = whole.find(t, at) if t else -1
        if k >= 0:
            blocks.add((k, k + len(t)))
            at = k + len(t)

    def place(ka, k0, k1):   # (where in the copy, from where to where in the finder's text)
        return a[ka][1] if ka < len(a) else len(copy), b[k0 - 1][1] + 1 if k0 else 0, b[k1][1] if k1 < len(b) else len(finder)

    def apart(t, i):
        return not (0 < i < len(t) and _SPELT.match(t[i]) and (_SPELT.match(t[i - 1]) or i > 1 and t[i - 1] in "-'\u2019" and _SPELT.match(t[i - 2])))

    def ends(t, i):   # (no letter on one of its sides: a word or a sentence ends there)
        return not (0 < i < len(t) and t[i - 1].isalnum() and t[i].isalnum())
    put, ia, ib, was = [], 0, 0, 0
    same = difflib.SequenceMatcher(None, has, whole, autojunk=False).get_matching_blocks()
    shared = sum(m.size for m in same)
    agree = shared >= SEEN_SAME * len(has)

    def few(run):   # (the run in front of the match m, with nothing in its place)
        n = len(run)
        return SEEN_FEW <= n < SEEN_RUN and m.a == ia and len(set(run)) > 1 and whole.count(run) > has.count(run) \
            and run not in (whole[max(0, ib - n):ib], whole[m.b:m.b + n]) \
            and max(len(has) - shared, len(whole) - n - shared) <= len(has) // SEEN_ONE \
            and not set("ー〜～~") & set(copy[a[ia - 1][1] + 1 if ia else 0:a[ia][1] if ia < len(a) else len(copy)])
    for m in same:
        run = whole[ib:m.b]
        own = any(ib <= s and e <= m.b and e - s >= SEEN_BLOCK for s, e in blocks)
        some = not own and few(run)
        if some or (own or agree and len(run) >= SEEN_RUN and 3 * len({run[k:k + 2] for k in range(len(run) - 1)}) > len(run)) and (m.a - ia) * 4 <= len(run) \
                and 2 * sum(x.size for x in difflib.SequenceMatcher(None, run, has, autojunk=False).get_matching_blocks() if x.size > 1) < len(run):
            tries, d = [place(m.a, ib, m.b)], m.a - ia
            if d:   # (the copy's letters beside the gap, read otherwise, stand for as many of the finder's, behind the missing words or before)
                tries += [place(ia + k, ib + k, m.b - d + k) for k in range(d, -1, -1)]
            elif sep:   # (the same letters before and behind: "han|d and do not …|d and": the words begin where a word does)
                back = next((k for k in range(was) if whole[ib - 1 - k] != whole[m.b - 1 - k]), was)
                on = next((k for k in range(m.size) if whole[ib + k] != whole[m.b + k]), m.size)
                tries = [place(m.a + k, ib + k, m.b + k) for k in sorted(range(-back, on + 1), key=abs)]
            whole_words = [p for p in tries if not sep or apart(copy, p[0]) and apart(finder, p[1]) and apart(finder, p[2])]
            to, i0, i1 = max(whole_words or tries[:1], key=lambda p: ends(copy, p[0]) + ends(finder, p[1]) + ends(finder, p[2]))   # (the first of the best)
            if sep:   # (half a word: the copy has the other half, read otherwise)
                while i0 < i1 and not apart(finder, i0):
                    i0 += 1
                while i0 < i1 and not apart(finder, i1):
                    i1 -= 1
            words = finder[i0:i1]
            if sep or not (to and copy[to - 1].isalnum()):   # (the marks that end what stands before: the copy has its own)
                while ib and words and not words[0].isalnum() and words[0] not in _OPENS:
                    words = words[1:]
            words = words.rstrip(_OPENS + " ") if i1 < len(finder) else words   # (… and that begin what comes after)
            last = max((k + 1 for k in range(to) if copy[k].isalnum()), default=0)
            if some and last and copy[last:to].strip() and not finder[i0:finder.index(words, i0)].strip():
                # (the letters belong to what stands before: in front of the copy's own marks there, not behind them)
                to, words = last, words[:max((k + 1 for k, c in enumerate(words) if c.isalnum()), default=0)]
            kanji = max(len(_KANJI.match(finder[:i0][::-1]).group()), len(_KANJI.match(finder[i1:]).group()))
            if (not sep or apart(copy, to)) and len(_read_letters(words)) >= (SEEN_FEW if some else SEEN_BLOCK if own else SEEN_RUN) \
                    and not (not own and _RUBY.fullmatch(words) and len(words) <= 3 * kanji):
                while to and copy[to - 1] in _OPENS[2:]:
                    to -= 1
                put.append((to, words.strip()))
        ia, ib, was = m.a + m.size, m.b + m.size, m.size
    for i, words in reversed(put):
        head, tail = copy[:i].rstrip() if sep else copy[:i], copy[i:].lstrip() if sep else copy[i:]
        if tail and i and copy[i - 1].isalnum() and copy[i] == tail[0] and not tail[0].isalnum() and tail[0] not in _OPENS[2:]:
            words, tail = words + tail, ""   # (a mark that ends the words before it, no space between)
        copy = sep.join(x for x in (head, words, tail) if x)
    return copy


def _shared(a, b):
    """How many letters two readings have in common, in their order, in runs of two or more."""
    return sum(m.size for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size > 1)


def _much(t):
    """Are a text's letters many enough to say something? (A Chinese character says as much as two letters; the same one over and over, a sound, does not.)"""
    return max(len(t), 2 * len({c for c in t if "\u3400" <= c <= "\u9fff"})) >= 2 * SEEN_RUN


def _stands_in(text, seen):
    """Does a text say what the finder saw in another piece: all of it, or most of its letters, and those in one stretch about as long? (Over a
    long text the pairs of letters of any short sentence are found somewhere.)"""
    least, room = (GUESS_SHARED if len(seen) >= 2 * SEEN_RUN else SEEN_SAME) * len(seen), len(seen) // 4 + 2
    if seen in text or _shared(text, seen) < least:
        return seen in text
    return len(text) <= len(seen) + 2 * room or any(
        m.size > 1 and _shared(text[max(0, m.a - m.b - room):m.a - m.b + len(seen) + room], seen) >= least
        for m in difflib.SequenceMatcher(None, text, seen, autojunk=False).get_matching_blocks())


def _both(text, a, b):
    """Is a text these two, one behind the other?"""
    k = len(b)
    return 0 < k < len(text) and any(_shared(x, a) >= SEEN_SAME * len(a) and _shared(y, b) >= SEEN_SAME * k
                                     for x, y in ((text[:-k], text[-k:]), (text[k:], text[:k])))


def _in_parts(copy, text):
    """Are a copy's letters another text's, in up to three long stretches, in any order? (One letter in seven may be another. Three letters in a row
    are long in Japanese, Chinese and Korean; of an alphabet's it takes six: "the noon b" and "read" are found in any long sentence.)"""
    spare, least = (1 - SEEN_SAME) * len(copy), 3 if min(copy, default="") > "\u2fff" else 6
    for _ in range(3):
        m = difflib.SequenceMatcher(None, copy, text, autojunk=False).find_longest_match(0, len(copy), 0, len(text))
        if m.size < least:
            return False
        copy, text = copy[:m.a] + "\0" + copy[m.a + m.size:], text[:m.b] + "\1" + text[m.b + m.size:]
        if sum(c != "\0" for c in copy) <= spare:
            return True
    return False


def in_the_wrong_piece(page):
    """The pieces whose copy is ANOTHER piece's text: the translator model sometimes answers a page's pieces in another order (two
    balloons exchanged, or a row of them each with the words of the one before, and the last one's words nowhere). The finder read every
    text at its own place, so there it goes back to: -> {number: the piece whose copy is this one's text, or None: the finder's own text
    is taken}. `page` = {number: (the letters the finder saw there, the copy's letters, the letters of the text it has now, the numbers
    of the pieces its close-up shows)}, letters as `_read_letters` gives them. Only where the copy is, by the finder's own reading, the
    text of another piece (all of it, most of it, or a long part of it in one go) and the finder saw something clearly different here; two
    balloons that say the same are none. A few letters can be the same by chance (a sound the finder misread, the same one drawn beside
    it): then the other piece must have lost its text, or the finder saw this piece's text only once and it is a long one, stands in
    another copy, or has no letter of the copy (of a copy under SEEN_RUN letters only if the close-up shows the other). A piece in which
    the finder saw marks only ("!!!") gives a long copy back where the other piece lost its text. A copy that begins or ends with this
    piece's own text is `only_its_own`'s matter.
    The copy can have the words next door in another order, too (the balloon beside a drawn sound, its rows exchanged: `_in_parts`): only a long
    copy without two letters in a row of the finder's text here, and only if the close-up shows that piece and it still says its words.
    A copy can also be only an END of the text next door: the close-up of a piece shows a corner of it, down to one letter and its mark
    ("...cold!" -> "d!"), and the piece's own sentence is nowhere, or in the copy of a third piece before or behind that one's own. The
    finder's text counts then, if the piece next door still says those words, no other piece has this text by the finder's reading, and
    the third piece's copy shows that it is right, or it is a clear one (`_much`, not one sound over and over)."""
    def differ(a, b):   # (a text and a part of it are one text; a "we" in a long line is no part)
        few, more = sorted((a, b), key=len)
        return 2 * _shared(a, b) < SEEN_APART * (len(a) + len(b)) and not (few in more and (len(few) >= SEEN_RUN or len(more) < 2 * SEEN_RUN))

    def holds(copy, seen):   # (its own text, and another one's behind it or before)
        k = len(seen) + 2
        return len(seen) >= SEEN_RUN and max(_shared(copy[:k], seen), _shared(copy[-k:], seen)) >= SEEN_SAME * len(seen)

    def says(text, seen):   # (a long text is known again with more letters read otherwise: hand-drawn ones)
        return seen in text or _shared(text, seen) >= (GUESS_SHARED if len(seen) >= 2 * SEEN_RUN else SEEN_SAME) * len(seen)
    ps = {n: p for n, p in page.items() if max(map(len, p[:3])) <= READ_MOST}
    whose = {}
    for n, (seen, copy, _now, near) in ps.items():
        if not copy or not differ(copy, seen) or holds(copy, seen):
            continue
        long = _much(copy)
        of = [m for m, p in ps.items() if m != n and (copy == p[0] or long and copy in p[0] or len(copy) >= SEEN_RUN and 2 * len(copy) >= len(p[0]) and says(p[0], copy)
                                                      or len(p[0]) >= 2 * SEEN_RUN and p[0] in copy and not says(p[2], p[0])) and differ(p[0], seen)]
        # (the last one: the finder missed some of its words, and it says something else now)
        if not of and long and _shared(copy, seen) < SEEN_FEW:   # (the text next door, its parts in another order)
            of = [m for m in near if m in ps and says(ps[m][2], ps[m][0]) and _in_parts(copy, ps[m][0])]
        if not of or not seen and all(says(ps[m][2], ps[m][0]) for m in of):
            continue
        there = [m for m, p in ps.items() if m != n and _stands_in(p[2], seen)]   # (the pieces that say what the finder saw here)
        twin = any(says(ps[m][0], seen) for m in there)   # (it saw this text twice: this one can be too many)
        if long or any(not says(ps[m][2], ps[m][0]) for m in of) or not twin and (
                _much(seen) or any(len(seen) >= SEEN_RUN or ps[m][2] == seen for m in there)
                or not set(copy) & set(seen) and (len(copy) >= SEEN_RUN or set(of) & set(near))):
            whose[n] = of

    def an_end(n):   # (is this copy only an end of the text next door, and the finder's text here to be trusted?)
        seen, copy, _now, near = ps[n]
        if not seen or not copy or _shared(copy, seen) > SEEN_FEW:
            return False

        def next_door(theirs, now):   # (from SEEN_RUN letters on the finder may have slips in them)
            return _stands_in(now, copy) and (_shared(theirs, copy) >= GUESS_SHARED * len(copy) if len(copy) >= SEEN_RUN else theirs.startswith(copy) or theirs.endswith(copy))
        if not any(next_door(ps[m][0], ps[m][2]) for m in near if m in ps) or any(_stands_in(p[0], seen) for m, p in ps.items() if m != n):
            return False
        there = [p for m, p in ps.items() if m != n and _stands_in(p[2], seen)]
        if there:   # (the model read it too, in another piece's copy: that one's own words and these)
            return all(_both(p[2], seen, p[0]) for p in there)
        return _much(seen) and 3 * len({seen[k:k + 2] for k in range(len(seen) - 1)}) > len(seen)
    gone = dict.fromkeys([*whose, *(n for n in ps if n not in whose and an_end(n))])
    for n, of in whose.items():
        if not any(m in gone or says(ps[m][2], ps[m][0]) or _shared(ps[m][2], ps[m][0]) >= _shared(ps[n][1], ps[m][0]) > 0 for m in of):
            gone[of[0]] = None   # (its text stood only in a copy that gives way; one read as well by its own copy did not)
    for n in gone:
        gone[n] = max((m for m, of in whose.items() if n in of and says(ps[m][1], ps[n][0])), key=lambda m: (_shared(ps[m][1], ps[n][0]), -len(ps[m][1])), default=None)
    return gone


def _starts(text, i):
    """Where the sentence with its first letter at i begins: its opening marks, and dots that stand apart ("cup... ...then we")."""
    while text[i - 1] in _OPENS[2:]:
        i -= 1
    dots = i - len(text[:i].rstrip(".…"))
    return i - dots if dots and text[:i - dots][-1:].isspace() else i


def _short_word_out(copy, own, others):
    """For only_its_own: a copy without a shown neighbour's whole text of SEEN_FEW letters and more, too few for a stretch of SEEN_RUN ("Hey!"
    in one balloon, "Hey! Mind the step!" in the copy of the next one). Only where it stands before or behind all of this piece's own words
    and apart from them, the other piece still says it, the finder saw nothing like it here, and both readings agree without it."""
    a = [(x, i) for i, c in enumerate(copy) for x in _read_letters(c)]
    has = "".join(x for x, _i in a)

    def apart(k):   # (a blank or a mark before letter k; a hyphen, an apostrophe, a vowel sign stand inside a word too)
        return any(c.isspace() or unicodedata.category(c)[0] in "PS" and c not in "-'\u2019" for c in copy[a[k - 1][1] + 1:a[k][1]])
    for seen, now, shown in others:
        n = len(seen)
        if not shown or not SEEN_FEW <= n < min(SEEN_RUN, len(has)) or seen not in now or seen in own:
            continue
        for front in (True, False):
            k = n if front else len(has) - n   # (the first letter behind the cut)
            word, rest = (has[:k], has[k:]) if front else (has[k:], has[:k])
            if word == seen and max(len(rest), len(own)) - _shared(rest, own) <= len(own) // SEEN_ONE and apart(k):
                i = _starts(copy, a[k][1])
                return (copy[i:] if front else copy[:i]).strip()
    return copy


def only_its_own(copy, finder, others, sep=" "):
    """The translator model's copy of a piece without the words of ANOTHER piece. (A close-up can show the balloon next door too, and the
    model has the whole page: the copy then held that balloon's words as well, and they stood on the page twice.) `finder` = what the
    finder saw in this piece; `others` = the page's other pieces: (the letters the finder saw there, the letters of the text they have
    now, does this piece's close-up show them?), as `_read_letters` gives them. Words are taken out when the finder saw them there and not
    here, the other piece still says them (no word leaves the page), and what is left is what the finder saw here: both readings then
    agree. From SEEN_RUN letters in a row on, twice as many where the close-up does not show the other piece; whole words only in a
    script with spaces. A copy of nothing but a shown neighbour's words -> "": the finder's text is the piece's own; so it is where what
    is left is only a part of it (words that break off). A neighbour's one short word: `_short_word_out`. Copies that ARE another piece's
    text: `in_the_wrong_piece`, before this."""
    a = [(x, i) for i, c in enumerate(copy or "") for x in _read_letters(c)]
    has, own = "".join(x for x, _i in a), _read_letters(finder)
    if not own or max(len(has), len(own)) > READ_MOST:
        return copy
    more, at = [], 0   # the stretches of the copy that the finder did not see here
    for m in difflib.SequenceMatcher(None, has, own, autojunk=False).get_matching_blocks():
        if m.size > 2 or m.a == len(has):
            if m.a - at >= SEEN_RUN and 2 * _shared(has[at:m.a], own) < m.a - at:
                more.append((at, m.a))
            at = m.a + m.size
    if not more:
        return _short_word_out(copy, own, others)

    def apart(i):   # (as in nothing_lost: a word begins or ends here)
        return not (0 < i < len(copy) and _SPELT.match(copy[i]) and (_SPELT.match(copy[i - 1]) or i > 1 and copy[i - 1] in "-'\u2019" and _SPELT.match(copy[i - 2])))
    bits = {has[k:k + SEEN_RUN] for k0, k1 in more for k in range(k0, k1 - SEEN_RUN + 1)}
    theirs = [0] * len(has)   # 1 = another piece's letter, 2 = a shown one's
    for seen, now, shown in sorted(others, key=lambda o: not o[2]):   # (the shown ones first)
        if all(theirs[k0:k1].count(0) < SEEN_RUN for k0, k1 in more):   # (every one of them has its piece)
            break
        if len(seen) > READ_MOST or len(now) > READ_MOST or not any(seen[k:k + SEEN_RUN] in bits for k in range(len(seen) - SEEN_RUN + 1)):
            continue
        runs, at = [], 0   # [from, to, letters the same]: with up to two letters read otherwise between them, one run
        for m in difflib.SequenceMatcher(None, has, seen, autojunk=False).get_matching_blocks():
            if runs and m.size and m.a - runs[-1][1] <= 2 and m.b - at <= 2:
                runs[-1] = [runs[-1][0], m.a + m.size, runs[-1][2] + m.size]
            elif m.size:
                runs.append([m.a, m.a + m.size, m.size])
            at = m.b + m.size
        for k0, k1, same in runs:
            while sep and k0 < k1 and not apart(a[k0][1]):
                k0 += 1
            while sep and k0 < k1 and not apart(a[k1 - 1][1] + 1):
                k1 -= 1
            run = has[k0:k1]
            if len(run) >= (SEEN_RUN if shown else 2 * SEEN_RUN) and same >= SEEN_SAME * len(run) \
                    and 2 * _shared(run, own) < len(run) and (now == seen or _shared(run, now) >= SEEN_THERE * len(run)):
                theirs[k0:k1] = [max(t, 1 + bool(shown)) for t in theirs[k0:k1]]
    left = "".join(x for x, t in zip(has, theirs) if not t)
    if not left:
        return "" if len(has) >= 2 * SEEN_RUN and min(theirs) == 2 else copy
    if left == has or 2 * _shared(left, own) < SEEN_SAME * (len(left) + len(own)):
        return "" if left != has and len(left) < len(own) and _shared(left, own) >= SEEN_SAME * len(left) >= SEEN_SAME * 2 * SEEN_RUN else copy
    out, k = [], 0
    while k < len(a):   # (from letter to letter: the marks behind a letter are its own, an opening one is the next letter's)
        k1 = k + 1
        while k1 < len(a) and bool(theirs[k1]) == bool(theirs[k]):
            k1 += 1
        i0, i1 = _starts(copy, a[k][1]) if k else 0, _starts(copy, a[k1][1]) if k1 < len(a) else len(copy)
        if not theirs[k]:
            if k and not out and finder.lstrip()[0] in ".…":   # (two sentences' dots in one go, no blank between them: half are its own)
                i0 -= (i0 - len(copy[:i0].rstrip(".…"))) // 2
            out.append(copy[i0:i1].strip())
        k = k1
    return _short_word_out(sep.join(out), own, others)


_WORD = re.compile("[^\\W_]+(?:[-'\u2019][^\\W_]+)*")
_DOTS = " .\u2026\u30fb\uff65\u00b7\u22ef"
SEEN_CUT = 0.8   # cut_short: a copy with less than this share of the finder's letters, all but one of its own the finder's, broke off


def cut_short(copy, finder, others=(), sep=" "):
    """The translator model's copy of a piece, mended from the finder's reading where it breaks a word or a sentence off. (Text that stands
    clearly in the picture and that the finder read whole: "Mend the lantern, please" comes back as "Mend the lant please".) Only
    letters left out; where the two read a letter otherwise the copy stays: it is the better one far more often. In a script with spaces a
    word that is only the beginning or the end of the finder's word at its place -> the whole word; in one without, where the two readings
    are one text otherwise -> the letters left out, back in their place. A copy under SEEN_CUT of the finder's letters, all but one of
    its own the finder's in their order (with spaces: and a word broken off among them) -> the finder's text.
    Not what the finder has too many: a letter said again beside itself (but a Chinese character is often doubled in earnest), a mark read
    as a letter ("No!" -> "Nol"), a text found twice, words that stand in another piece (`others`: the letters of their texts now), Latin
    letters in a Chinese or Japanese text, the small kana beside kanji, a letter inside a word of a script with spaces. A copy of marks
    only ("!") for READ_LEAST different letters and more is no reading of them: the finder's text; but one of dots only ("...") says that
    no letters are to be seen there, and stays."""
    a, b = ([(x, i) for i, c in enumerate(t or "") for x in _read_letters(c)] for t in (copy, finder))
    has, whole = "".join(x for x, _i in a), "".join(x for x, _i in b)
    if not b or has == whole or max(len(a), len(b)) > READ_MOST:
        return copy
    if not a:
        return finder if (copy or "").strip(_DOTS) and len(set(whole)) >= READ_LEAST and not any(whole in t for t in others) and (sep or not any(map(_SPELT.match, whole))) else copy
    ops = [o for o in difflib.SequenceMatcher(None, has, whole, autojunk=False).get_opcodes() if o[0] != "equal"]

    def bare(j0, j1):   # (the finder's letters j0:j1 without the small kana beside kanji that say how they are read: three a kanji at most)
        k0, k1 = b[j0][1], b[j1 - 1][1] + 1
        return _read_letters(_RUBY.sub(lambda m: m.group() if len(m.group()) > 3 * max(len(_KANJI.match(t).group()) for t in (
            finder[:k0 + m.start()][::-1], finder[k0 + m.end():])) else "", finder[k0:k1]))
    gone = [(j0, j1) for _t, _i0, _i1, j0, j1 in ops if j1 > j0]   # (the finder's letters that the copy does not have there)
    same = len(whole) - sum(j1 - j0 for j0, j1 in gone)
    out = [run for run in (bare(j0, j1) for j0, j1 in gone) if run]
    if not out or not sep and any(_SPELT.match(c) for run in out for c in run):
        return copy

    def again(run, before, after):   # (letters said once more: "Nooo", "hahaha")
        n = len(run)
        return not set(run) - set(before[-n:]) or not set(run) - set(after[:n])

    def stands(run, t):   # (a letter says less in a script with spaces: twice as many there)
        n = max(SEEN_RUN * (1 + bool(sep)), (len(run) + 1) // 2)
        return any(run[k:k + n] in t for k in range(len(run) - n + 1))

    def marks(t):   # (the marks right behind a word, up to a blank)
        return re.match(r"\S*", t).group()
    ws, fs = ([(m.start(), m.end(), _read_letters(m.group())) for m in _WORD.finditer(t)] if sep else [] for t in (copy, finder))
    at = [(i, i + 1, i, i + 1) for i in range(len(ws))]   # [words i0:i1 of the copy stand at the place of the finder's j0:j1]
    if len(ws) != len(fs):
        at = [o[1:] for o in difflib.SequenceMatcher(None, [w[2] for w in ws], [f[2] for f in fs], autojunk=False).get_opcodes() if o[0] == "replace"]
    broke = not sep or any(SEEN_FEW <= len(w) < len(f) and (f.startswith(w) if first else f.endswith(w)) for i0, i1, j0, j1 in at
                           for first, w, f in ((True, ws[i0][2], fs[j0][2]), (False, ws[i1 - 1][2], fs[j1 - 1][2])))
    if broke and len(whole) >= READ_LEAST and len(has) < SEEN_CUT * (same + sum(map(len, out))) and len(has) - same <= min(1, same - 1) \
            and set("".join(out)) - set(has) and not any(stands(run, t) for run in out for t in (has, *others)):
        return finder
    put = []   # [(where in the copy, the letters left out there)]
    for i, j in ((i0 + k, j0 + k) for i0, i1, j0, j1 in at if i1 - i0 == j1 - j0 for k in range(i1 - i0)):
        (i0, i1, w), (j0, j1, f) = ws[i], fs[j]
        n = len(f) - len(w)
        if n < 1 or not w:
            continue
        letter = [k for k in range(j0, j1) for _x in _read_letters(finder[k])]
        up = str.upper if len(w) > 1 and copy[i0:i1].isupper() else str
        behind, seen = marks(copy[i1:]), marks(finder[j1:])
        if f.startswith(w) and not again(f[-n:], w, fs[j + 1][2] if j + 1 < len(fs) else "") and (seen or not behind):
            put.append((i1, up(finder[letter[len(w) - 1] + 1:j1]) + (seen.rstrip(_OPENS) if not behind else "")))
        elif f.endswith(w) and not again(f[:n], fs[j - 1][2] if j else "", w) and (finder[:j0][-1:].strip() or not copy[:i0][-1:].strip()):
            put.append((i0, up(finder[j0:letter[n]])))
    for _t, i, _i1, j0, j1 in ops if not sep and same == len(has) else ():
        i0, i1 = a[i - 1][1] + 1 if i else 0, a[i][1] if i < len(a) else len(copy)
        k0, k1 = b[j0][1], b[j1 - 1][1] + 1
        run, words = whole[j0:j1], finder[k0:k1]
        there = copy[i0:i1].strip()   # (the copy's marks at that place, and the finder's before the letters and behind them)
        before, behind = finder[b[j0 - 1][1] + 1 if j0 else 0:k0].strip(), finder[k1:b[j1][1] if j1 < len(b) else len(finder)].strip()
        if len(run) < SEEN_RUN and run == bare(j0, j1) and (_KANJI.fullmatch(run) or not again(run, whole[:j0], whole[j1:])) and (before or behind or not there):
            put.append((i1 if there and before else i0, words + (marks(behind) if not there else "")))
    def shared(t):
        return sum(m.size for m in difflib.SequenceMatcher(None, t, whole, autojunk=False).get_matching_blocks())
    new, now, both = copy, has, shared(has)
    for i, words in reversed(put):
        t = new[:i] + words + new[i:]
        letters = _read_letters(t)
        n = shared(letters)
        if n - both >= len(letters) - len(now):   # (else they are in the copy already, in the word beside: "In to" for "Into")
            new, now, both = t, letters, n
    if both < SEEN_SAME * len(now):
        return copy   # (much of it read otherwise: a mix of two readings is neither)
    return new


def two_guesses(src, finder):
    """Are a piece's two readings (as for `doubtful_reading`) two different texts? Fewer than GUESS_SHARED of their letters are the same.
    A single letter that the other reading has too is none, nor is a reading of more than GUESS_MOST letters: a name is short, a line of
    the story is not (its box can lie beside its letters: on plain paper they then seem faint)."""
    a, b = _read_letters(src), _read_letters(finder)
    if not a or not b or max(len(a), len(b)) > GUESS_MOST or min(len(a), len(b)) == 1 and (a in b or b in a):
        return False
    return 2 * _shared(a, b) < GUESS_SHARED * (len(a) + len(b))


def unconfirmed(copy, finder, src):
    """Do a piece's words stand in one reading only? For tiny lettering, where a reader makes up words that nobody wrote. `copy`: what the
    translator model copied there ("" = nothing it could read), `finder`: what the finder saw, `src`: the text the piece has now. True when
    the copy is empty, when the two are different texts (less than half of the shorter one's letters are in both: a finder that saw
    less than the copy says nothing), or when more than half of the piece's text is not in the copy."""
    a, b, now = _read_letters(copy), _read_letters(finder), _read_letters(src)
    if not a or not b:
        return bool(b)
    if min(len(a), len(b)) == 1 and (a in b or b in a):
        return False
    if max(len(a), len(b), len(now)) > READ_MOST:   # (too long to compare)
        return 2 * len(a) < len(now)
    return 2 * _shared(a, b) < min(len(a), len(b)) or 2 * _shared(a, now) < len(now)


def jumbled(copy, finder):
    """Does the copy have the finder's letters in a muddle? The translator model sometimes loses its way between the columns of a balloon and
    takes a few letters here and a few there; the finder reads column by column. The copy is laid out with the longest runs of the finder's
    letters: True when it steps back in the finder's text again and again, after a few letters each time. A step from the end of a line of
    the finder's to the start of an earlier one is none (there the finder took the columns in another order, and the copy may be right).
    Only for scripts written without spaces between words."""
    lines = [t for t in (_read_letters(x) for x in str(finder or "").split()) if t]
    a, b = "".join(lines), _read_letters(copy)
    if len(b) < JUMBLED_LEAST or max(len(a), len(b)) > READ_MOST or a == b or 2 * len(_SPELT.findall(b)) > len(b):
        return False
    left = list(a)
    for c in b:
        if c in left:
            left.remove(c)
    if len(a) - len(left) < JUMBLED_SHARED * max(len(a), len(b)):
        return False
    begins, n = {}, 0   # {where a line ends: where it begins}
    for t in lines:
        begins[n + len(t)] = n
        n += len(t)
    free, i, last, runs = [True] * len(a), 0, 0, []
    while i < len(b):
        size, at = 0, -1
        for j in range(len(a)):
            m = 0
            while i + m < len(b) and j + m < len(a) and free[j + m] and a[j + m] == b[i + m]:
                m += 1
            if m > size or m and m == size and at < last <= j:   # (of two equal ones the one that goes on)
                size, at = m, j
        if size:
            free[at:at + size] = [False] * size
            last = at + size
            runs.append((at, last))
        i += size or 1
    back = sum(at < end and not (at in begins.values() and at < begins.get(end, 0)) for (_s, end), (at, _e) in zip(runs, runs[1:]))
    return back >= JUMBLED_BACK and len(b) < JUMBLED_STRETCH * (back + 1)


def said_again(copy, finder):
    """The translator model's copy of a piece without what it says a second time by a slip: while it writes, the model sometimes takes the letter
    or the words beside once more. A Chinese character that is its neighbour's double where the finder saw another one -> the finder's
    character; a stretch of AGAIN_RUN kana or characters and more, twice in a row where the finder saw it once (not once more beside it, a letter or
    two misread) -> once. Nothing else: kana
    are often doubled in earnest, and so are words of two letters; a letter that the finder has not seen at all is mostly one it missed; three
    of a kind are laughter, and a stretch that is itself said twice (clapping) goes on as long as it likes. Only for scripts written without
    spaces between words: a spelled word has double letters that the finder misses."""
    a, b = ([(x, i) for i, c in enumerate(t or "") for x in _read_letters(c)] for t in (copy, finder))
    has, whole = "".join(x for x, _i in a), "".join(x for x, _i in b)
    if not a or not b or has == whole or max(len(a), len(b)) > READ_MOST:
        return copy
    ops = difflib.SequenceMatcher(None, has, whole, autojunk=False).get_opcodes()
    if sum(i1 - i0 for t, i0, i1, _j0, _j1 in ops if t == "equal") < AGAIN_SHARED * max(len(a), len(b)):
        return copy
    written = [copy[i] for _x, i in a]   # (as they stand there: in the letters' one form two kana can look like a double)
    new = copy
    for t, i0, i1, j0, j1 in reversed(ops):
        n, run = i1 - i0, written[i0:i1]
        if t == "replace" and n == 1 == j1 - j0:
            c, seen = run[0], finder[b[j0][1]]
            beside = [i for i, j in ((i0 - 1, j0 - 1), (i1, j1)) if 0 <= i < len(a) and 0 <= j < len(b) and written[i] == c and has[i] == whole[j]]
            if beside and _HAN.match(c) and _HAN.match(seen) and c * 3 not in "".join(written[max(0, i0 - 2):i1 + 2]):
                new = new[:a[i0][1]] + seen + new[a[i0][1] + 1:]
        elif t == "delete" and n >= AGAIN_RUN and "".join(run) not in ("".join(run) * 2)[1:-1] and all(map(_KANA_HAN.match, run)):
            ahead = i0 >= n and written[i0 - n:i0] == run   # (then the finder's own one ends at j0, else it begins there)
            near = [whole[max(0, j0 + k * n):max(0, j0 + k * n + n)] for k in ((-2, 0) if ahead else (-1, 1))]
            if (ahead or written[i1:i1 + n] == run) and not any(2 * _shared(has[i0:i1], w) >= n for w in near):
                new = new[:a[i0][1]] + new[a[i1][1] if i1 < len(a) else len(copy):]
    return new


THIRD_LOOK = ("ja", "ko", "zh-hans", "zh-hant")   # finder_was_right: not in spelled scripts, where two readers make the same slip more often


def finder_was_right(now, finder, reader):
    """A piece's text and the finder's are two: does the app's own reader, which read the same place before either of them and knows neither
    (`reader`; "" or None = it read nothing there), say exactly what the finder says? Then two of three agree against the copy. Exactly:
    letter for letter, the long-sound mark and the marks on kana too. Not where the copy differs from the finder in such marks only: the
    small reader loses them as the finder does, and the copy has them right."""
    def bare(t):
        return "".join(c for c in unicodedata.normalize("NFD", _read_letters(t)) if c not in "\u3099\u309a")
    saw = _read_letters(finder, long=True)
    return bool(saw) and _read_letters(reader, long=True) == saw and bare(now) != bare(finder)


def read_as_one(finders, copies, reader):
    """The app's own reader took several lines for one text (`reader`): does it say exactly what the finder says in these lines one after the
    other (`finders`)? Then the finder's text is confirmed (finder_was_right) -> the places of these lines, 0 for the first. Letter for letter
    as there, over all the lines: one that is read otherwise, or another order of the lines, and none of them is. Which letters, but not where
    a line ends: lines beside each other whose `copies` have the same letters (one in BORDER_SLIPS may differ) and only end elsewhere are left
    out, for the finder may have put a word to the wrong line."""
    a, b = ([_read_letters(t, long=True) for t in texts] for texts in (finders, copies))
    if not any(a) or "".join(a) != _read_letters(reader, long=True):
        return set()
    yes = set(range(len(a)))
    for i in range(len(a)):
        for j in range(i + 2, min(len(a), i + BORDER_LINES) + 1):
            x, y = "".join(a[i:j]), "".join(b[i:j])
            if len(x) == len(y) and sum(map(operator.ne, x, y)) * BORDER_SLIPS <= len(x) \
                    and all(sum(map(len, a[i:m])) != sum(map(len, b[i:m])) for m in range(i + 1, j)):   # (every end between them is another)
                yes -= set(range(i, j))
    return yes


BORDER_LINES, BORDER_SLIPS = 4, 5   # read_as_one: so many lines are looked at together; one letter in so many may differ


# The months as they stand behind a day's number, and the letters a 3, a 0, a 6 and a 1 are taken for
_MONTHS = {"uk": frozenset("січня лютого березня квітня травня червня липня серпня вересня жовтня листопада грудня".split()),
           "ru": frozenset("января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split())}
_AS_DIGIT = str.maketrans("зЗэЭоОoOбіІlI", "3333000061111")


def day_back(text, finder, src_lang):
    """`text` with a day's number put back where it holds the letters that look like it: "3 травня", copied as "з травня". In Ukrainian that is good
    language ("since May"), so the slip shows nowhere. Only right before a month, and only the number the finder read before the same month."""
    months = _MONTHS.get(src_lang, ())
    days = {m[2].casefold(): m[1] for m in re.finditer(r"(?<!\w)(\d{1,2})\s+([^\W\d_]+)", finder or "") if m[2].casefold() in months}

    def put(m):
        day = days.get(m[2].casefold())
        return day if day and m[1].translate(_AS_DIGIT) == day else m[1]
    return re.sub(r"(?<!\w)(\w{1,2})(?=\s+([^\W\d_]+))", put, text) if days else text


# the words that say "not", by language: whole words, or (Japanese, Korean, Chinese) their signs in the letters without spaces
_NOT = {k: frozenset(v.split()) for k, v in {
    "en": "not no never cannot nothing nobody none nor nowhere without noone nothin dont doesnt didnt wont cant isnt arent wasnt werent couldnt shouldnt wouldnt havent "
          "hasnt hadnt aint mustnt neednt shant",
    "de": "nicht nichts nie niemals kein keine keinen keinem keiner keines niemand niemanden niemandem nein ohne weder",
    "es": "no nunca jamás jamas nada nadie ningún ningun ninguna ninguno sin tampoco ni",
    "fr": "ne n pas jamais rien aucun aucune sans non ni",
    "id": "tidak tak bukan jangan belum tanpa nggak ngga gak ga enggak tiada",
    "it": "non no mai niente nulla nessun nessuno nessuna senza né",
    "pl": "nie nigdy nic nikt bez żaden żadna żadne ani",
    "pt": "não nao nunca jamais nada ninguém ninguem nenhum nenhuma sem nem",
    "ru": "не нет нету никогда ничего никто нельзя без ни",
    "uk": "не ні немає нема ніколи нічого ніхто без",
    "vi": "không đừng chưa chẳng chả chớ"}.items()}
_STOP_WORD = {"vi": ("dừng", "ngừng", "ngưng")}   # (one mark wrong, and "dừng", stop, is "dùng", use, or "đừng", do not)
_NOT_SIGNS = {"ja": re.compile("ない|なく|なかつ|なきや|なけれ|ませ[んぬ]|ずに|じやね|[不无]"), "zh": re.compile("[不没沒别別無无勿]"),
              "ko": re.compile("못|않|없|아[니닌닐님닙냐뇨]|지(?:는|도)?말|지마")}   # (_read_letters writes 無 as 无)
_NOT_APART = re.compile(r"(?<![가-힣])안(?=\s|[돼되해하])")   # (Korean's short "not" counts as a word of its own only: hello, glasses and inside begin with it)


def _not_bare(word, src_lang):
    """A word without its accents (Vietnamese keeps them: they are the word there) and without what is drawn out: "Nooo", "Nâo"."""
    if src_lang != "vi":
        word = "".join(c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c))
    return re.sub(r"(.)\1+", r"\1", word)


_NOT_BARE = {k: frozenset(_not_bare(w, k) for w in v if k != "fr" or w not in ("ne", "n")) for k, v in _NOT.items()}


def _nots(text, src_lang, loose=False, more=()):
    """How many words of `text` say "not" (or are one of `more`), a number to compare two readings by. `loose`: the same words also where they are only written otherwise: a word broken at the row's end is one word
    ("no-" + "che" is a night), drawn out ("Nooo!", "なーい"), an accent or the apostrophe wrong, a Korean "안" with its space or without, a French
    "ne" only where nothing else says it ("on ouvre pas")."""
    signs = _NOT_SIGNS.get((src_lang or "")[:2])
    if signs:
        letters = _read_letters(text, long=not loose)
        letters = re.sub("なあ+い", "ない", letters) if loose else letters
        return len(signs.findall(letters)) + (0 if src_lang != "ko" else letters.count("안") if loose else len(_NOT_APART.findall(text)))
    text = re.sub(r"\bno?\s?[.°]\s?(?=\d)", "", unicodedata.normalize("NFC", text).lower())   # ("No. 5", "n° 5")
    if not loose:
        return sum(w in _NOT.get(src_lang, ()) or w in more for w in re.findall(r"[^\W\d_]+", re.sub(r"(?<=n)\s?['’‘`´]\s?(?=t\b)", "", text)))
    words = re.findall(r"[^\W\d_]+", re.sub(r"(?<=n)[\s'’‘`´ʼ＇′]{1,3}(?=t\b)", "", re.sub(r"(?<=\w)[-‐]\s*\n\s*(?=\w)", "", text)))
    found = sum(w in more or _not_bare(w, src_lang) in _NOT_BARE.get(src_lang, ()) for w in words)
    return 2 * found if found else int(src_lang == "fr" and not {"ne", "n"}.isdisjoint(words))   # (a "ne" left alone is less than its "pas")


def lost_not(text, finder, src_lang):
    """True when the finder read one "not" more than `text` holds: one letter copied wrong ("đừng", do not, as "dùng", use) turns a sentence into its
    opposite, and it stays good language. Which reading is right cannot be told from here, so the line only gets the mark. The other way round,
    a "not" the finder did not have, says nothing: there it was the finder that had misread the word. Counted strictly and loosely (_nots), and lost
    only if it is lost both ways: two readings that only write the same words otherwise get no mark. A lost "stop" (_STOP_WORD) is one, too, but where the
    "not" became a "stop" it is lost as well: counted without these words and with them."""
    return bool(text and finder) and any(all(_nots(text, src_lang, way, more) < _nots(finder, src_lang, way, more) for way in (False, True))
                                         for more in {(), _STOP_WORD.get(src_lang, ())})


def copy_was_right(now, copy, finder, reader):
    """The other way round: letters of the finder's went back into the copy, or its whole text did (`now`), and the app's own reader says exactly
    what the copy says (finder_was_right with the two exchanged: letter for letter). Then two of three agree against the finder, and the copy
    stays. But words can be missing in both: the app's reader often has only some of a balloon's rows, mostly without the first or the last
    ones, and a copy breaks off there too. So only where all that the finder has more stands between letters the copy has, with nothing else
    at its place; or where the copy has every letter of the finder's, in another order."""
    if not finder_was_right(now, copy, reader):
        return False
    a, b = _read_letters(copy), _read_letters(finder)
    if max(len(a), len(b)) > READ_MOST:
        return False
    return sorted(a) == sorted(b) or all(
        j1 - j0 <= i1 - i0 or i0 == i1 and 0 < i0 < len(a) for _t, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes())


THIRD_MARK = False   # True: a line gets the mark "Check" because the finder's text went back (finder_was_right). Two of three agree there, and that text was the right one on every line looked at: no mark of its own
THREE_TEXTS = ("ja", "zh-hans")   # the languages whose lines with three different texts get the mark (three_texts): those where it stood on wrong lines more often than on right ones (not so in Korean; Traditional Chinese had no such line); none: ()


def three_texts(now, finder, reader):
    """Three readings of one piece, and each says something else (`now`: the text it has, `finder`, `reader`: as in finder_was_right)? Nobody
    can tell which one is right: the text stays, the line is to be looked at. Letters only (_read_letters). Nothing read by the reader says nothing."""
    a, b, c = (_read_letters(t) for t in (now, finder, reader))
    return bool(a and b and c) and len({a, b, c}) == 3


def two_against_one(now, finder, reader):
    """Three different texts of one piece (three_texts), but at a place where the text and the finder part, the app's own reader has the finder's
    letters, between the same neighbours, and not the text's: the copy read that place wrong, whatever slips the other two have elsewhere ("room"
    for "bread", one letter in Korean). Only a sign: the line gets the mark, its text stays."""
    a, b, c = (f"<{_read_letters(t)}>" for t in (finder, now, reader))   # (the first and the last letter have a neighbour, too)
    if max(len(a), len(b)) > READ_MOST or not three_texts(now, finder, reader):
        return False
    return any(t != "equal" and a[max(0, i0 - 1):i1 + 1] in c and b[max(0, j0 - 1):j1 + 1] not in c
               for t, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes())


def doubtful_reading(src, finder):
    """Was a piece's text perhaps read wrong? Every piece the text finder found is read twice: by the finder (`finder`, the
    unit's "src_finder") and by the translator model, whose text is taken (`src`). True when the taken text holds less than
    READ_SHARED of the letters the finder saw, in their order: the two saw something else there. A finder that saw less than
    the taken text says nothing (it often misses a line's end), nor do two readings of about one length over READ_MOST."""
    a, b = _read_letters(src), _read_letters(finder)
    if not b or max(len(a), len(b)) < READ_LEAST:
        return False
    if len(a) < READ_SHARED * len(b):   # (too short to hold them)
        return True
    if max(len(a), len(b)) > READ_MOST:
        return False
    same = difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    return sum(m.size for m in same) < READ_SHARED * len(b)


def junk_source(src, src_lang=None):
    """A reading that is no lettering: one or two Latin letters that are no word (a speck or a bit of drawing read as
    "ic", a lone "M"), or marks that say nothing (stray_marks: a lone "="). Marks that speak ("...", "!?", "♥"), numbers,
    any Japanese / Korean letter and any Cyrillic letter are real pieces.

    `src_lang`: the project's source. A Spanish, Portuguese, German, French, Italian, Polish, Indonesian, Vietnamese or
    Chinese source reads many a real two-letter word ("El", "ir", "zu", "où", "sì", "ty", "ya", "ừ"); with the language given, such a word is lettering, and a lone one or two Latin letters is junk
    only for a source whose language has no such word (English's "ic", "M"). Without it the older English rule stays."""
    if stray_marks(src):
        return True
    c = counts(src)
    if c["hangul"] or c["kana"] or c["han"] or c["cyrillic"] or not c["latin"] or c["latin"] + c["digit"] >= 3:
        return False
    word = "".join(ch for ch in src if ch.isalnum())
    if src_lang in _SHORT_WORDS_BY_LANG:
        return word.upper() not in _SHORT_WORDS and word.casefold() not in _SHORT_WORDS_BY_LANG[src_lang]
    return word.upper() not in _SHORT_WORDS
