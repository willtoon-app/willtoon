# SPDX-License-Identifier: AGPL-3.0-only
"""Japanese and Chinese line / column breaking: the text cut into unbreakable chunks (a break is allowed only between two
chunks).

Chunks are phrase units (bunsetsu-like) from MeCab (fugashi + unidic_lite): a content word plus the particles, auxiliaries,
suffixes and punctuation that follow it; a prefix or an opening bracket goes with the word after it. A chunk longer than
CAP characters is split at token boundaries, then (a token itself too long) between characters. Every break obeys
kinsoku: no chunk starts with NO_START, none ends with NO_END, a run of the same mark ("……", "！！", "!?", "――") and a
word or number of a spelled script (Latin, Cyrillic, Greek: Anna, Zoë, O'Neil) stay whole. Without fugashi: one character
per chunk, same kinsoku. Never raises.

Whitespace (including U+3000 and newlines) is dropped, but for the space between two words of a spelled script (a name:
Anna Lee), which is a chunk " " of its own: a line may end there (`segments`).
"""
import functools
import unicodedata

CAP = 8   # longest chunk (characters) before it is split further (7 split "深刻なんだから…" inside)
NO_START = set("、。，．・！？!?）」』】〕〉》ー〜～…‥っゃゅょぁぃぅぇぉッャュョァィゥェォヵヶ々ゝゞ"
               ")]｝}］〙〗»”’：；:;,.ゎヮㇰㇱㇲㇳㇴㇵㇶㇷㇸㇹㇺㇻㇼㇽㇾㇿ"
               "—")   # closing marks only: an opening bracket (（ 「 《) may not START a line, so it is in NO_END, never here
NO_END = set("（「『【〔〈《(［[｛{〘〖«“‘")
MARKS = set("…‥―—–ー〜～・。、！？!?♡♥♪☆★※-~，．；：：、，")   # a run of one of these is never broken
BANG = set("!?！？‼⁉")                                 # mixed runs of these are one mark too

# unidic pos1 that attach to the chunk before them
_ATTACH_POS = {"助詞", "助動詞", "接尾辞"}

_tagger = None          # the fugashi Tagger, False once it failed to load
_ALLOW_FUGASHI = True   # tests set False to exercise the fallback

# A Chinese line: no kana, and Han characters, with a Chinese mark or enough of them to be more than a sign.
_ZH_MARKS = set("，。！？；：、“”‘’（）《》〈〉【】〔〕「」『』—…")


def _get_tagger():
    global _tagger
    if not _ALLOW_FUGASHI:
        return None
    if _tagger is None:
        try:
            import fugashi
            _tagger = fugashi.Tagger()
        except Exception:
            _tagger = False
    return _tagger or None


def spelled(c):
    """A letter (or its accent) or a digit of a script that puts spaces between its words: Latin, Cyrillic, Greek. Not the full-width ones."""
    if c.isascii():
        return c.isalnum()
    return (c.isalpha() or unicodedata.combining(c) > 0) and unicodedata.east_asian_width(c) not in "WFH"


def _in_word(t, i):
    """Is the place before index i inside a word of a spelled script, its apostrophe too (O'Neil)?"""
    a, b = t[i - 1], t[i]
    if spelled(a) and spelled(b):
        return True
    return b in "'’" and spelled(a) and i + 1 < len(t) and spelled(t[i + 1]) or a in "'’" and spelled(b) and i > 1 and spelled(t[i - 2])


def segments(text):
    """The text cut at the spaces that stay: those between two words of a spelled script, marks beside them or not (Anna Lee, Tom & Mia).
    Every other space goes, as Japanese and Chinese are written; so does one before a mark that may not begin a line, and behind a long dash."""
    words = str(text or "").split()
    first = [next((c for c in w if c.isalnum()), "") for w in words]
    last = [next((c for c in reversed(w) if c.isalnum()), "") for w in words]
    for k in range(len(words) - 2, -1, -1):   # a word of marks alone (&): what stands behind it, before it
        first[k] = first[k] or first[k + 1]
    for k in range(1, len(words)):
        last[k] = last[k] or last[k - 1]
    out = words[:1]
    for k in range(1, len(words)):
        a, b = last[k - 1], first[k]
        ends = words[k - 1][-1], words[k][0]
        if a and b and spelled(a) and spelled(b) and ends[0] not in NO_END and ends[0] not in "—―" and ends[1] not in NO_START \
                and not any(unicodedata.east_asian_width(c) in "WF" for c in ends):
            out.append(words[k])
        else:
            out[-1] += words[k]
    return out


def is_chinese(lang):
    """True for a Chinese target (zh-hans / zh-hant): the caller's language decides the chunking, never a guess from the
    text. Japanese and Chinese share the Han characters, so a guess had to read the marks — and it cut a Japanese title
    such as 2024年東京大会 into single characters. A caller that has no language (= "ja") keeps the Japanese tagger."""
    return lang in ("zh-hans", "zh-hant")


KATA_WHOLE = 8   # a katakana run of up to this many characters is never broken (the tagger splits unknown names)


def _kata(c):
    return "ァ" <= c <= "ヺ" or c == "ー"


def break_ok(t, i, kata=True):
    """May the text t be broken before index i (0 < i < len(t))? kata=False: also inside a katakana word."""
    a, b = t[i - 1], t[i]
    if b in NO_START or a in NO_END:
        return False
    if a == b and a in MARKS:
        return False
    if a in BANG and b in BANG:
        return False
    if _in_word(t, i):
        return False
    if kata and _kata(a) and _kata(b):   # inside a katakana word (a name, a loan word): whole, unless the run is very long
        s, e = i - 1, i
        while s > 0 and _kata(t[s - 1]):
            s -= 1
        while e < len(t) - 1 and _kata(t[e + 1]):
            e += 1
        if e - s + 1 <= KATA_WHOLE:
            return False
    return True


def kinsoku_ok(lines):
    """True when no line but the first starts with a forbidden mark, no line but the last ends with an opening bracket,
    and no break falls inside a run of marks / an ASCII word."""
    lines = [x for x in lines if x]
    for k in range(1, len(lines)):
        t = lines[k - 1] + lines[k]
        if not break_ok(t, len(lines[k - 1])):
            return False
    return True


def _tokens(text):
    """-> [(surface, pos1, pos2, pos3)] or None (no tagger / the surfaces do not rebuild the text)."""
    tg = _get_tagger()
    if tg is None:
        return None
    try:
        out = []
        for w in tg(text):
            ft = w.feature
            out.append((w.surface, getattr(ft, "pos1", "") or "", getattr(ft, "pos2", "") or "", getattr(ft, "pos3", "") or ""))
    except Exception:
        return None
    if "".join(t[0] for t in out) != text:
        return None
    return out


def _counter(tok, prev):
    """A noun right after a number: its counter or what it counts (2024年, 1990年代, 100万円, 10メートル, 12チーム,
    5ステージ), of any length; the tagger marks only some of them 助数詞可能. A phrase longer than a line may still be cut
    there, as the last choice (NUM_UNIT)."""
    return prev is not None and prev[2] == "数詞" and tok[1] == "名詞"


def _attaches(tok, prev, before=None):
    """Does token `tok` stay with the chunk before it (prev = the previous token, before = the one before that)?"""
    s, p1, p2, _ = tok
    if prev is None:
        return False
    ps, pp1, pp2, _ = prev
    if pp1 == "接頭辞" or ps[-1] in NO_END:
        return True
    if p1 in _ATTACH_POS:
        return True
    if p1 in ("動詞", "形容詞") and p2 == "非自立可能" and (pp1 in ("動詞", "形容詞") or ps in ("て", "で")):
        return True   # an auxiliary verb after a verb or て / で (食べ始める, 見ている); after に it is a word of its own (買いに来た)
    if p1 == "補助記号" and p2 != "括弧開":
        return True
    if s[0] in NO_START:
        return True
    counted = pp1 == "接尾辞" and pp2 == "名詞的" and before is not None and before[2] == "数詞"   # 3人, 3枚 (the tagger: a suffix)
    if p1 == "名詞" and (pp1 == "名詞" or counted) and p2 != "数詞" and len(ps) + len(s) <= 4:
        return True   # short compound noun (駅前, 東京駅), also after a number's counter (3人組, 300人規模); not after
                      # さん / たち with no number (田中さん / 今日)
    if _counter(tok, prev):
        return True
    return False


INSIDE = 40.0   # cost of a cut before a word that leans on the one before it (an auxiliary, a particle, a suffix): a long
                # phrase is cut between its words ("買いに/来たんだよ"), not inside them ("買いに来/たんだよ")
NUM_UNIT = 2 * INSIDE   # cost of a cut between a number and its counter: the last place a long phrase is cut
                        # ("2024年/東京大会", not "2024/年東京大会")


def _split(t, cands, pen=None):
    """Split t at a subset of the break positions `cands` (sorted, inside t) into pieces of <= CAP characters, as even as
    possible; `pen` = {position: extra cost}. A piece longer than CAP stays when there is no candidate inside it. -> list
    of cut positions."""
    pen = pen or {}
    L = len(t)
    if L <= CAP or not cands:
        return []
    k = -(-L // CAP)
    target = L / k
    pts = [0] + list(cands) + [L]
    INF = float("inf")
    best = [INF] * len(pts)
    prev = [-1] * len(pts)
    best[0] = 0.0
    for j in range(1, len(pts)):
        for i in range(j):
            if best[i] == INF:
                continue
            n = pts[j] - pts[i]
            cost = (n - target) ** 2 + (1000.0 * (n - CAP) ** 2 if n > CAP else 0.0) + 1.0 + pen.get(pts[j], 0.0)
            if best[i] + cost < best[j]:
                best[j], prev[j] = best[i] + cost, i
    cuts, j = [], len(pts) - 1
    while prev[j] > 0:
        j = prev[j]
        cuts.append(pts[j])
    return sorted(cuts)


def _spaced(text, cut):
    """Each segment of the text cut by `cut`, a chunk " " between two."""
    out = []
    for k, t in enumerate(segments(text)):
        out += ([" "] if k else []) + list(cut(t))
    return out


@functools.lru_cache(maxsize=4096)
def _chunks(text, zh=False):
    return tuple(_spaced(text, _zh_chunks if zh else _ja_chunks))   # (Chinese: one character per chunk)


def _ja_chunks(t):
    toks = _tokens(t)
    if toks is None:   # fallback: every allowed boundary between characters
        out, s = [], 0
        for i in range(1, len(t)):
            if break_ok(t, i):
                out.append(t[s:i])
                s = i
        out.append(t[s:])
        return tuple(out)
    # token boundaries, phrase boundaries
    tb, pb, pos, pen = [], [], 0, {}
    for k, tok in enumerate(toks):
        if k:
            tb.append(pos)
            if not _attaches(tok, toks[k - 1], toks[k - 2] if k > 1 else None):
                pb.append(pos)
            elif _counter(tok, toks[k - 1]):
                pen[pos] = NUM_UNIT
            elif tok[1] in _ATTACH_POS or tok[2] == "非自立可能":
                pen[pos] = INSIDE
        pos += len(tok[0])
    pieces, s = [], 0
    for b in pb + [len(t)]:
        if b < len(t) and not break_ok(t, b):
            continue
        pieces.append((s, b))
        s = b
    out = []
    for s, e in pieces:
        seg = t[s:e]
        cuts = _split(seg, [b - s for b in tb if s < b < e and break_ok(t, b)],
                      {b - s: p for b, p in pen.items() if s < b < e})
        parts, a = [], 0
        for c in cuts + [len(seg)]:
            parts.append(seg[a:c])
            a = c
        for p in parts:
            if len(p) > CAP:   # one token too long: between characters
                pc = _split(p, [i for i in range(1, len(p)) if break_ok(p, i)])
                a = 0
                for c in pc + [len(p)]:
                    out.append(p[a:c])
                    a = c
            else:
                out.append(p)
    return tuple(x for x in out if x)


def _zh_chunks(t):
    """A Chinese line: one character per chunk (a break between any two characters), except that a NO_START mark joins the
    character before it, a character after a NO_END one joins it, and a word or number of a spelled script stays whole."""
    out = []
    for i, c in enumerate(t):
        prev = out[-1] if out else ""
        if prev and (c in NO_START or prev[-1] in NO_END or _in_word(t, i)):
            out[-1] = prev + c
        else:
            out.append(c)
    return tuple(out)


def chunks(text, lang="ja"):
    """The text cut into unbreakable chunks (the spaces: `segments`). `lang` is the target language: a Chinese target is cut one
    character at a time (is_chinese), every other language by the Japanese tagger. Never raises."""
    try:
        return list(_chunks(str(text or ""), is_chinese(lang)))
    except Exception:
        t = "".join(str(text or "").split())
        return [t] if t else []


SHORT = 8   # a line of at most this many characters (a shout, a name in a small balloon) may break inside its words


def pieces(text):
    """The text cut at every place kinsoku allows, inside words and katakana words too (the spaces: `segments`)."""
    return _spaced(text, _pieces)


def _pieces(t):
    cuts = [0] + [i for i in range(1, len(t)) if break_ok(t, i, kata=False)] + [len(t)]
    return [t[a:b] for a, b in zip(cuts, cuts[1:]) if b > a]


def fine_chunks(text, lang="ja"):
    """A short line cut at every place kinsoku allows, inside words and katakana words too (as a letterer sets キャン /
    ディ！ in two columns of a small round balloon rather than tiny letters); None for a longer line."""
    t = "".join(str(text or "").split())
    return pieces(text) if 0 < len(t) <= SHORT else None


def word_chunks(text, lang="ja"):
    """A short line cut between its words (the tagger's tokens; kinsoku kept, a katakana word whole): コミ / です！ rather
    than コミで / す！. None for a longer line, without the tagger, or when that gives no more breaks than `chunks`. A
    Chinese target has no tagger of its own: its lines break one character at a time (chunks), so this is None there."""
    t = "".join(str(text or "").split())
    if not t or len(t) > SHORT or is_chinese(lang) or len(segments(text)) > 1:
        return None
    try:
        toks = _tokens(t)
    except Exception:
        toks = None
    if not toks:
        return None
    out, s, pos = [], 0, 0
    for k, tok in enumerate(toks):
        if k and pos > s and break_ok(t, pos) and _word_break(toks[k - 1], tok):
            out.append(t[s:pos])
            s = pos
        pos += len(tok[0])
    out.append(t[s:])
    return out if len(out) > len(chunks(t, lang)) else None


_INFLECTS = {"動詞", "形容詞", "助動詞", "形状詞"}


def _word_break(prev, tok):
    """May a short line break between these two tokens? Never before a particle, a suffix or a non-independent word, nor
    before an auxiliary that ends an inflected word (始まっ / た); before a copula after a noun it may (ネコ / です)."""
    if prev[1] == "接頭辞" or tok[1] in ("助詞", "接尾辞", "補助記号") or tok[2] == "非自立可能":
        return False
    if _counter(tok, prev):   # a number and its counter (2024 / 年, 10 / メートル never)
        return False
    return not (tok[1] == "助動詞" and prev[1] in _INFLECTS)


def reset():
    """Forget the tagger and the cache (tests)."""
    global _tagger
    _tagger = None
    _chunks.cache_clear()
