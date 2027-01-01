# SPDX-License-Identifier: AGPL-3.0-only
"""Horizontal lettering (docs/CONTRACT.md §4.2): `fit` finds the biggest size whose wrapped lines all fit inside the free area,
`draw` puts them on the page. Line breaks follow the target language's profile (langs.TARGETS[lang].wrap):
  "words"  break only at spaces; a word is never broken (a Korean word written without spaces stays on one
           line); only the last-resort phase lets a word longer than its line reach past the area
  "cjk"    no spaces: break between chunks (transapp.worker.cjk_break.chunks when present, else one chunk per character with the
           kinsoku rules: a closing mark / small kana / long-vowel mark never starts a line, an opening bracket never ends one;
           Chinese: the same rules over ，。！？；：、 and 》）」』 ……);
           lines are joined without spaces
"""
import importlib
import importlib.util
import re

import numpy as np

from .. import art_text, langs
from . import fonts

# kinsoku (fallback chunker): never at a line's start / never at a line's end (the marks of the Chinese scripts too)
NO_START = set("、。，．,.！？!?）)」』】〕］}｝〉》ー〜～…‥・：；っゃゅょぁぃぅぇぉゎァィゥェォッャュョヮヵヶ々ゝゞヽヾ"
               "；：？！，。、）》」』”’…—")
NO_END = set("（(「『【〔［｛〈《“‘")
_LATIN = re.compile(r"[0-9A-Za-z０-９Ａ-Ｚａ-ｚ'’\-]")


def _cjk_fallback(text):
    """One chunk per character, except: a NO_START character joins the chunk before it, a character after a NO_END one joins
    its chunk, and a run of Latin letters / digits stays one chunk. A space is a chunk of its own (a break opportunity)."""
    out = []
    for c in text:
        if c.isspace():
            if out and not out[-1].isspace():
                out.append(" ")
            continue
        prev = out[-1] if out else ""
        if prev and not prev.isspace() and (c in NO_START or prev[-1] in NO_END
                                             or (_LATIN.match(c) and _LATIN.match(prev[-1]))):
            out[-1] = prev + c
        else:
            out.append(c)
    while out and out[-1].isspace():
        out.pop()
    return out


# before the picture sign close behind a word (STOP!💢, やめてよ！💢)
_SIGN = rf"(?<=[\w.,!?…~)\]”»。、！？」』）】〉》～〜])(?=[{art_text.SIGNS}])"


def _cjk_chunks(text, lang="ja"):
    if importlib.util.find_spec(__package__ + ".cjk_break") is not None:
        mod = importlib.import_module(__package__ + ".cjk_break")
        chunks = [c for c in mod.chunks(text, lang) if c]
    else:
        chunks = _cjk_fallback(text)
    return [p for c in chunks for p in re.split(_SIGN, c)]


GLUE = "\u2060"   # in front of a token: it follows the token before it without a space (the rest of a hyphenated word)
_APART = re.compile(r"(?<=[^\W\d_]{2}-)(?=[^\W\d_]{2})|" + _SIGN)   # after a hyphen with two letters on each side


HOLD_MAX = 12   # a held pair ("16 HOURS", "A BIT") at most this many characters
# a number (16, 38,000, 2:30), a one-letter word or an English article / short preposition, a Korean determiner
_HOLD = re.compile(r"^(?:[0-9][0-9,.:]*|[AaIi]|[Aa]n|[Tt]he|THE|AN|[Oo]f|OF|[Tt]o|TO|이|그|저|한|두|세|네|몇|새|옛|각|매|단|안|못)$")
# a word of one letter in any language written in Latin or Cyrillic letters (y, à, ở, z, в): alone in a balloon's narrow top it looks
# lost, and a letterer does not leave one at a line's end. Held where that costs nothing (hold="ones": `fit`)
_ONE = re.compile(r"^[A-Za-zÀ-ɏЀ-ӿḀ-ỿ]$")
# a Korean title or honorific after a name (김 씨, 선생 님) stays with the word before it
_TAIL = re.compile(r"^(?:씨|님|군|양)[!?.,…~]*$")
# what never begins a line: a mark that closes, written with a space before it (French: QUOI ? « OUI ! »), stays with its word, « with the word behind it
_CLOSES = re.compile(r"^(?:[^\w«‹¿¡(\[]*[!?:;,»›)\]]\W*|\.)$")
_OPENS = re.compile(r"(?:^|\s)[«‹]$")
# ... and a dash between spaces (Lena — my sister), but for one behind a finished sentence: there it may open what the next one says (— Yes? — No!)
_DASH, _SAID = re.compile(r"^[-–—―]+$"), re.compile(r"[.!?…][\"'”’»)]*$")


def _stays(mark, before, after, lang, dash=True):
    """Must the word `mark` stay on the line of the words `before` it? `after` = the word behind it. (Korean keeps its own way with a dash;
    dash=False: a dash may stand anywhere.)"""
    return bool(_CLOSES.match(mark) or dash and _DASH.match(mark) and lang[:2] not in ("ja", "ko", "zh") and not (_SAID.search(before) and not after[:1].islower()))


SOFT = "­"   # in front of a token: the rest of a word broken by hyphenate (no hyphen unless the line breaks there)
HYPH_MIN = 8      # only words of at least this many letters are broken, and only with hyphenate=True (a last step before
                  # letters past a balloon's outline: "SOMETHING?" wider than a narrow oval)
_PRE = ("every", "some", "any", "with", "over", "under", "after", "out", "no")
_SUF = ("thing", "body", "where", "one", "self", "tion", "sion", "ment", "ness", "less", "ful", "able", "ible", "ing")


def hyphenate(word, least=HYPH_MIN):
    """-> the word in two parts at a safe break (a common English prefix or ending, at least 3 letters each side:
    SOME-THING, EVERY-WHERE, DISGUIS-ING), or None. Letters only (trailing marks stay with the second part)."""
    m = re.match(r"^([A-Za-z]+)([^A-Za-z]*)$", word)
    if not m or len(m.group(1)) < least:
        return None
    core, tail = m.group(1), m.group(2)
    low = core.lower()
    cuts = [len(p) for p in _PRE if low.startswith(p) and len(core) - len(p) >= 3]
    cuts += [len(core) - len(s) for s in _SUF if low.endswith(s) and len(core) - len(s) >= 3]
    if not cuts:
        return None
    c = min(cuts, key=lambda k: abs(k - len(core) / 2))
    return core[:c], core[c:] + tail


BOX_MIN = 7   # in a drawn box words of this many letters are broken too (GOOD-BYE)
_VOWEL = frozenset("aeiouyàáâãäåæèéêëìíîïòóôõöøœùúûüýÿąęаеёиоуыэюяіїє")
_STARTS = frozenset("bl br cl cr dr fl fr gl gr pl pr tr".split())   # consonants a syllable may start with, in every language here
_STARTS_EN = _STARTS | frozenset("sk sl sm sn sp st sw tw scr shr spr str thr".split())
_ONE_SOUND = {"en": "ch sh th ph gh ck wh", "es": "ch ll rr", "pt": "ch lh nh", "de": "sch ch ck ph th", "fr": "ch ph th gn",
              "it": "ch gh gl gn sc", "id": "ng ny sy kh", "pl": "ch cz sz rz dz"}   # two letters, one sound: never parted
_ENDS_EN = ("ant", "ance", "ent", "ence", "ous")   # UNPLEAS-ANT, DIFFER-ENT, DANGER-OUS
_SILENT = {"en": re.compile("(?:e|es|ed)$"), "fr": re.compile("(?:e|es|ent)$")}   # an ending that is no syllable of its own


def between(word, lang):
    """A word for a narrow drawn box, in two parts -> or None: where `hyphenate` breaks it, else between two consonants with a vowel
    on each side (GOOD-BYE, BUTTER-FLY), never inside two letters of one sound nor before an ending that is not spoken (STRANGE), always
    with three letters or more on each side; English words with -nch- and -tch- break behind it, and before a few more endings
    (UNPLEAS-ANT). Of several places the one that leaves the shortest parts."""
    h = hyphenate(word, BOX_MIN) if lang == "en" else None
    m = None if h else re.match(r"^([^\W\d_]+)(\W*)$", word)
    if not m or len(m.group(1)) < BOX_MIN:
        return h
    core, tail = m.groups()
    low, one = core.lower(), frozenset(_ONE_SOUND.get(lang, "").split())
    starts, cuts, i = one | (_STARTS_EN if lang == "en" else _STARTS), [], 0
    if len(low) != len(core):   # (a letter that grows when written small)
        return None
    while i < len(low):
        j = i
        while j < len(low) and low[j] not in _VOWEL:
            j += 1
        if j - i >= 2 and i and j < len(low):   # consonants between two vowels
            run = low[i:j]
            if lang == "en" and run.endswith(("nch", "tch")):
                cuts.append(j)
            else:
                n = next((n for n in (3, 2) if run[-n:] in starts and len(run) >= n), 1)
                rest = low[j - n:]
                spoken = _SILENT[lang].sub("", rest) if lang in _SILENT else rest
                if n < len(run) and run[-n] not in "ьъй" and run[-n - 1:len(run) - n + 1] not in one \
                        and any(c in _VOWEL for c in spoken):
                    cuts.append(j - n)
        i = max(j, i + 1)
    if lang == "en":
        cuts += [len(low) - len(s) for s in _ENDS_EN if low.endswith(s)]
    cuts = [k for k in cuts if 3 <= k <= len(low) - 3]
    if not cuts:
        return None
    longest = {k: max(k + 1, len(low) - k) for k in cuts}   # (one letter more is no matter: the later place reads better)
    c = max(k for k in cuts if longest[k] <= min(longest.values()) + 1)
    return core[:c], core[c:] + tail


FINE_GAIN = 1.15   # a short Japanese line is broken between its words (not only between phrases) only when that keeps
                   # the letters this much bigger; inside a word only when no size keeps the words whole

BREAK = "\n"   # a token of its own: the translation's own line break (a bullet list, a title over a subtitle)


def paragraphs(text):
    """The translation's own lines (a `\\n` in it is a forced break; empty lines dropped)."""
    return [p.strip() for p in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n") if p.strip()]


def tokens_of(text, lang, hyph=False, hold=True, dash=True):
    """-> (tokens, joiner): the pieces a line may be broken between, and what joins two pieces on one line.
    "words": a word is never broken, but a word written with a hyphen (DING-DONG, twenty-five) may go on after the
    hyphen on the next line, and so may a picture sign close behind a word; a stutter (W-wait) and a name with a digit (U-2) stay whole. hyph=True: long words may also
    break where `hyphenate` allows (a hyphen is added at the line's end), hyph="box": where `between` does. A `\\n` in the text is a
    BREAK token."""
    paras = paragraphs(text)
    if len(paras) > 1:
        out, joiner = [], " "
        for k, p in enumerate(paras):
            toks, joiner = tokens_of(p, lang, hyph, hold, dash)
            out += ([BREAK] if k else []) + toks
        return out, joiner
    text = paras[0] if paras else ""
    if langs.target(lang).wrap == "cjk":
        return _cjk_chunks(text.strip(), lang), ""
    out = []
    for w in held(text, lang, hold, dash):
        parts = _APART.split(w)
        out.append(parts[0])
        out += [GLUE + p for p in parts[1:]]
    if hyph:
        out2 = []
        for t in out:
            g = t[0] if t[:1] in (GLUE, SOFT) else ""
            h = None if re.search(r" .*\w", t) else between(t[len(g):], lang) if hyph == "box" else hyphenate(t[len(g):])
            out2 += [g + h[0], SOFT + h[1]] if h else [t]
        out = out2
    return out, " "


def held(text, lang, hold=False, dash=True):
    """The words of a text, each with the marks that stay with it. hold: also words a letterer never leaves at a line's end, held to the
    next word while the pair stays short (False: not held; fit tries that when the held pair is too wide; "ones": the words of one letter too); dash=False: a dash is a word like others."""
    words = text.split()
    said = re.search(r"\w", text)   # (a text of marks alone, "! ! !", may stand in several lines)
    out, i = [], 0
    while i < len(words):
        w = words[i]
        while i + 1 < len(words) and (
                said and (_stays(words[i + 1], w, words[i + 2] if i + 2 < len(words) else "", lang, dash) or _OPENS.search(w))   # (always)
                or hold and (_HOLD.match(re.split(r"[\s,.…!?~]+", w)[-1]) or _TAIL.match(words[i + 1])
                             or hold == "ones" and _ONE.match(re.split(r"[\s,.…!?~]+", w)[-1])) and len(w) + 1 + len(words[i + 1]) <= HOLD_MAX):
            w, i = w + " " + words[i + 1], i + 1
        out.append(w)
        i += 1
    return out


def rows_kept(rows, text, lang):
    """The rows a model chose for `text` (worker.art_plan), a mark that may not begin one moved up to the row before. Letters stacked one a row
    stay so."""
    if not re.search(r"\w", text):
        return rows
    cjk, out = langs.target(lang).wrap == "cjk", list(rows[:1])
    for row in rows[1:]:
        while len(out[-1].strip()) > 1 and row.strip():
            mark, _, rest = (row.strip()[0], "", row.strip()[1:]) if cjk else row.strip().partition(" ")
            if not (mark in NO_START if cjk else _stays(mark, out[-1], rest, lang)):
                break
            gap = " " if not cjk and re.search(r"\s" + re.escape(mark), text) else ""
            out[-1], row = out[-1].rstrip() + gap + mark, rest
        if row.strip():
            out.append(row)
    return out


DASH_LEAST = 0.9   # a dash stays on the line before it as long as the letters keep this share of their size without that rule (fit)
RIM = 3   # rows: a bump this low in the area's top or bottom edge is only the margin kept from what is drawn or lettered there
SPECK = 0.1   # a spot in the middle no wider and no higher than this share of the area is a speck (a bit of dust, with its margin): the letters go across


def _row_runs(area, cx, beside=False):
    """For each row of `area` (bool HxW): (left, right) of the free run that contains column cx, else of the widest one; -1 = no room.
    What lies between two runs is taken (the line above, a drawing), and no line of letters goes across it: a row cut like that is
    room only where one run is at least half of the area wide (a word alone beside what is taken looks lost), and over a low bump in
    the area's top or bottom edge (RIM) it counts from its first to its last free pixel; so it does over a speck (SPECK). Where that
    leaves next to no row (a line all the way down the middle), the lines stand beside it, all on the side with the widest row
    (`beside`: that second look)."""
    H, W = area.shape
    left = np.full(H, -1)
    right = np.full(H, -1)
    cut, gap = np.zeros(H, bool), np.zeros(H, int)
    for y in range(H):
        row = area[y]
        if not row.any():
            continue
        if 0 <= cx < W and row[cx]:
            l = cx
            while l > 0 and row[l - 1]:
                l -= 1
            r = cx
            while r < W - 1 and row[r + 1]:
                r += 1
        else:
            ends = np.flatnonzero(np.diff(np.pad(row.astype(np.int8), 1)))   # each run's start and its end, in turn
            k = 2 * int(np.argmax(ends[1::2] - ends[::2]))
            l, r = ends[k], ends[k + 1] - 1
            cut[y] = len(ends) > 2
            gap[y] = ends[2] - ends[1] if len(ends) == 4 else W
        left[y], right[y] = l, r
    rows = np.flatnonzero(left >= 0)
    for side in (rows, rows[::-1]):
        n = next((i for i, y in enumerate(side) if not cut[y]), len(side))
        for y in side[:n] if n <= RIM else ():
            xs = np.flatnonzero(area[y])
            left[y], right[y] = xs[0], xs[-1]
            cut[y] = False
    ends = np.flatnonzero(np.diff(np.pad(cut.astype(np.int8), 1)))
    for a, b in zip(ends[::2], ends[1::2]):   # each block of rows cut one after the other
        if b - a <= SPECK * H and gap[a:b].max() <= SPECK * W:
            for y in range(a, b):
                xs = np.flatnonzero(area[y])
                left[y], right[y] = xs[0], xs[-1]
            cut[a:b] = False
    lost = cut & (right - left + 1 < W / 2)
    if not beside and lost.sum() > 0.8 * (left >= 0).sum():
        y = int(np.argmax(right - left))
        return _row_runs(area, int(left[y] + right[y]) // 2, True)
    left[lost] = right[lost] = -1
    return left, right


def _wrap(tokens, widths, fnt, spill=False, joiner=" "):
    """Greedy wrap of `tokens` into lines whose pixel widths are given by `widths` (one per line). None if it does not fit.
    A token is never broken. spill=True (last resort only): a token longer than its line gets a line of its own and reaches
    past the line's ends. joiner "" (cjk): a space token is only a break opportunity (dropped at a line's start or end)."""
    lines, cur, li = [], "", 0
    for w in tokens:
        if li >= len(widths):
            return None
        if w == BREAK:   # the translation's own line break: the line ends here
            if cur:
                lines.append(cur.rstrip())
                cur = ""
                li += 1
            continue
        if not joiner and w.isspace():
            if cur and fnt.getlength(cur + w) <= widths[li]:
                cur += w
            elif cur:
                lines.append(cur.rstrip())
                cur = ""
                li += 1
            continue
        soft = w.startswith(SOFT)
        glued = soft or w.startswith(GLUE)
        if glued:
            w = w[1:]
        cand = (cur + ("" if glued else joiner) + w) if cur else w
        if fnt.getlength(cand) <= widths[li]:
            cur = cand
            continue
        if cur:   # the word goes to the next line
            if soft:   # a word broken where hyphenate allows it: the line ends with a hyphen, which must fit too
                if fnt.getlength(cur.rstrip() + "-") > widths[li]:
                    return None
                cur = cur.rstrip() + "-"
            lines.append(cur.rstrip())
            li += 1
            if li >= len(widths):
                return None
            if fnt.getlength(w) <= widths[li]:
                cur = w
                continue
        if not spill:   # one word longer than the line
            return None
        lines.append(w)
        cur = ""
        li += 1
    cur = cur.rstrip()
    if cur:
        if li >= len(widths):
            return None
        lines.append(cur)
    return lines


STACK_MAX = 6   # a word of at most this many letters may be stacked letter by letter in a tall narrow balloon
_STACK_RE = re.compile(r"^([^\W\d_]{2,%d})([!?.…~\-]*)$" % STACK_MAX)


def stack_lines(text):
    """A short sound word / shout in a tall narrow oval ("RING!" twice as wide as its oval spilled out of it):
    what a letterer does is stack it, one letter per line ("!" / "?" beside the last letter, other closing marks such as
    "..." on a line of their own). -> the lines, or None
    when the text is not one short word (letters only, at most STACK_MAX, then marks such as "!" or "...")."""
    m = _STACK_RE.match((text or "").strip())
    if not m:
        return None
    letters, tail = list(m.group(1)), m.group(2)
    if tail and len(tail) <= 2 and set(tail) <= set("!?"):   # "G!" on one line: an oval rarely has room for one more
        letters[-1] += tail
        tail = ""
    return letters + ([tail] if tail else [])


def _centre_axis(lines, f, cents, left, right, top, lh, H):
    """Lines centred on one common axis (as a letterer does): the middle of the lines' own centres (their median). In a
    cloud-shaped or bumpy balloon (one corner bulging in) a line that does not fit its own rows there moves off the axis
    only as far as it must to stay inside (before, one such line put every line on the centre of its own rows: the first
    line jumped far right, the last far left). The axis stays in the balloon's middle: moving it towards the line that
    does not fit had pushed the whole block against the outline on that side."""
    if len(lines) < 2:
        return cents
    spans = []   # per line: where its centre may be (lowest, highest) so that the line stays inside its rows
    for k, line in enumerate(lines):
        y0, y1 = max(0, top + k * lh), min(H, top + (k + 1) * lh)
        l, r = left[y0:y1], right[y0:y1]
        hw = f.getlength(line) / 2
        if not len(l) or (l < 0).any():
            return cents
        lo, hi = float(l.max() + hw), float(r.min() - hw)
        spans.append((lo, hi) if lo <= hi else (cents[k], cents[k]))   # wider than its rows (a word reaching past): as it is
    c = float(np.median(cents))
    return [float(min(max(c, lo), hi)) for lo, hi in spans]


def fit(text, area, font_key, lang, max_size, min_size=9, phases=None, stack=False, hyph=False, rows=None):
    """Biggest size whose wrapped lines all fit inside the free area (bool HxW crop), tokens kept whole.
    rows = a number of lines to keep: at each size the text is set in that many lines when it can be (a moved line
    keeps its line count: typeset, the `px` key), else as always.
    phases = [(spill, lowest size), ...] tried in order (see _wrap; the project-wide sizing in typeset).
    stack=True: the lines of stack_lines (one letter per line, lines a little closer), None when the text is no short word.
    hyph=True: long words may break where `hyphenate` allows ("box": where `between` does).
    -> {"dir": "h", "size", "lines", "top", "lh", "centres", "lefts", "rights", "w", "h"} or None ("lefts" / "rights" =
    per line the ends of its free rows)."""
    H, W = area.shape
    ys, xs = np.nonzero(area)
    if not len(ys):
        return None
    cy = (ys.min() + ys.max()) / 2
    cx = int(round(np.median(xs)))
    left, right = _row_runs(area, cx)
    if stack:
        return _fit_stack(text, left, right, cy, H, W, font_key, lang, max_size, min_size, phases)
    tokens, joiner = tokens_of(text, lang, hyph)
    if not tokens:
        return None
    token_sets = [tokens]
    loose = tokens_of(text, lang, hyph, hold=False)[0]
    if loose != tokens:
        token_sets.append(loose)
    ones = tokens_of(text, lang, hyph, hold="ones")[0]
    finer = []   # a short Japanese line: between its words, then inside them too
    if joiner == "" and BREAK not in tokens and importlib.util.find_spec(__package__ + ".cjk_break") is not None:
        cb = importlib.import_module(__package__ + ".cjk_break")
        for alt, inside in ((cb.word_chunks(text, lang), False), (cb.fine_chunks(text, lang), True)):
            if alt and alt != tokens and all(alt != a for a, _i in finer):
                finer.append((alt, inside))
    max_size = int(max(min_size, max_size))

    def search(sets, any_size=False):
        for spill, floor in (((False, min_size),) if any_size else (phases or ((False, min_size),))):
            floor = int(max(min_size, min(floor, max_size)))
            for size in range(max_size, floor - 1, -1 if max_size < 40 else -2):
                f = fonts.font(font_key, size, lang)
                lh = int(round(size * 1.18))
                for toks in sets:   # held pairs first; at the same size without them rather than smaller
                    res = _place(toks, joiner, f, size, lh, left, right, cy, H, W, spill, rows)
                    if res and ones != tokens and sets is token_sets:   # the words of one letter held, when it costs nothing
                        alt = _place(ones, joiner, f, size, lh, left, right, cy, H, W, spill, rows)
                        a, b = len(alt["lines"]) if alt else 0, len(res["lines"])
                        if alt and (a == b or a < b and not rows) and _past(alt, f) <= max(1.0, _past(res, f)):
                            return alt
                    if res:
                        return res
        return None
    res = search(token_sets)
    whole = list(token_sets)
    for alt, inside in finer:
        if inside:   # inside a word (ピカ / ン！) only when no size at all keeps the words whole in this area
            if res or search(whole, any_size=True):
                break
        rf = search([alt])   # between words (ネコ / です！) when that keeps the letters clearly bigger (FINE_GAIN)
        if rf and (not res or (len(rf["lines"]) > 1 and rf["size"] >= FINE_GAIN * res["size"])):
            res = rf
        whole.append(alt)
    free = tokens_of(text, lang, hyph, hold=False, dash=False)[0]
    if free != loose:   # a dash kept on the line before it: not when that makes the letters more than a tenth smaller (one word a line: "duerme —")
        rf = search([free])
        if rf and (not res or res["size"] < DASH_LEAST * rf["size"]):
            res = rf
    return res


def _past(fit, f):
    """How far (px) the widest line of a setting goes past its free rows (`spill`); 0: every line is inside."""
    return max(max(0.0, f.getlength(t) - (b - a)) for t, a, b in zip(fit["lines"], fit["lefts"], fit["rights"]))


def _least_rows(tokens, joiner, f, left, right, spill):
    """No fewer rows than these take the tokens at this size, wherever they stand: the tokens' own widths together (10 %
    less, for letters set closer than each alone, most of all after a hyphen: Ti-Ti-Ti 8.5 %; a token past the widest row counts as a full one) over the widest row's.
    0 = no number of rows does: a token is wider than the widest row and none may reach past it (`spill`)."""
    most = float((right - left)[left >= 0].max())
    if most <= 0:
        return 1   # (a column of single pixels: _place_at says no)
    need = 0.0
    for t in tokens:
        w = f.getlength((t[1:] if t[:1] in (GLUE, SOFT) else t).strip()) if t != BREAK else 0.0
        if w > most and not spill:
            return 0
        need += min(w, most)
    return max(1, int(np.ceil(0.90 * need / most - 1e-6)))


def _place(tokens, joiner, f, size, lh, left, right, cy, H, W, spill, want=None):
    """The fewest rows whose widths take `tokens` at this size -> fit dict, or None. The block is centred on cy; when it
    does not fit there, it may move up or down in steps of half a line (a bowl-shaped balloon is wide at the top and
    narrow below: a letterer sets the lines higher rather than smaller). want = a number of rows to try first, with
    the text spread over all of them (_place_at)."""
    rows = np.flatnonzero(left >= 0)
    if not len(rows):
        return None
    least = _least_rows(tokens, joiner, f, left, right, spill)   # (a long text: most row counts are too few, at most sizes all)
    if not least:
        return None
    ns = [n for n in range(least, max(2, H // lh) + 1) if n * lh <= H]
    if want and want in ns and not spill:
        res = _place_at(tokens, joiner, f, size, lh, left, right, cy, H, W, spill, want, True)
        if res:
            return res
    for n in ns:   # centred first, with as few rows as take the text
        res = _place_at(tokens, joiner, f, size, lh, left, right, cy, H, W, spill, n)
        if res:
            return res
    for n in ns:   # then moved up or down, nearest first
        slack = max(0, (rows[-1] - rows[0] + 1 - n * lh) / 2)
        k = 1
        while k * lh / 2 <= slack:
            for off in (-k * lh / 2, k * lh / 2):
                res = _place_at(tokens, joiner, f, size, lh, left, right, cy + off, H, W, spill, n)
                if res:
                    return res
            k += 1
    return None


def _balance(tokens, widths, f, joiner, lines):
    """Lines of even length, as a letterer breaks them (a lone "BY" on the last line): the narrowest
    uniform share of the row widths that takes the text in the same number of lines with the most even line lengths."""
    def cost(ls):
        ws = [f.getlength(x) for x in ls]
        return float(np.var(ws)) + (4.0 * max(ws) ** 2 if min(ws) < 0.25 * max(ws) else 0.0)   # no lone short word
    best, bc = lines, cost(lines)
    for s in np.linspace(0.95, 0.4, 12):
        got = _wrap(tokens, [w * s for w in widths], f, False, joiner)
        if got is None or len(got) > len(lines):
            break
        c = cost(got)
        if c < bc:
            best, bc = got, c
    return best


def _spread(tokens, widths, f, joiner, n):
    """The text in exactly n lines although fewer would take it: the rows taken narrower step by step; of the settings
    with n lines the one with the most even line lengths. None when no share gives n lines."""
    best, bc = None, None
    for s in np.linspace(0.97, 0.2, 40):
        got = _wrap(tokens, [w * s for w in widths], f, False, joiner)
        if got is None or len(got) > n:
            break
        if len(got) == n:
            c = float(np.var([f.getlength(x) for x in got]))
            if bc is None or c < bc:
                best, bc = got, c
    return best


def _place_at(tokens, joiner, f, size, lh, left, right, cy, H, W, spill, n, exact=False):
    """n rows centred on cy: -> fit dict when the tokens wrap into them (and still fit re-centred as fewer rows), else None.
    exact=True: only a setting in exactly n rows (the rows taken narrower until the text needs all n; the most even
    line lengths among those), else None."""
    top = int(round(cy - n * lh / 2))
    if top < 0 or top + n * lh > H:
        return None
    widths = []
    for k in range(n):
        l, r = left[top + k * lh:top + (k + 1) * lh], right[top + k * lh:top + (k + 1) * lh]
        if (l < 0).any() or r.min() - l.max() < size:
            return None
        widths.append(r.min() - l.max())
    lines = _wrap(tokens, widths, f, spill, joiner)
    if lines is None or len(lines) > n:
        return None
    if exact and len(lines) < n:
        lines = _spread(tokens, widths, f, joiner, n)
        if lines is None:
            return None
    elif len(lines) >= 2 and not spill:
        lines = _balance(tokens, widths, f, joiner, lines)
    m = len(lines)
    top2 = int(round(cy - m * lh / 2))
    # line centres / left ends for the rows actually used (re-measured around the new top)
    cents, lefts, rights = [], [], []
    for k in range(m):
        y0, y1 = max(0, top2 + k * lh), min(H, top2 + (k + 1) * lh)
        l, r = left[y0:y1], right[y0:y1]
        good = len(l) and (l >= 0).all()
        if not spill and (not good or f.getlength(lines[k]) > r.min() - l.max()):
            # the widths were measured for n rows; re-centred as m rows a line may sit where the room is narrower
            # (review: a line ran past an open balloon's edge into the next panel)
            return None
        cents.append(float((l.max() + r.min()) / 2) if good else W / 2)
        lefts.append(float(l.max()) if good else 0.0)
        rights.append(float(r.min()) if good else float(W))
    cents = _centre_axis(lines, f, cents, left, right, top2, lh, H)
    return {"dir": "h", "size": size, "lines": lines, "top": top2, "lh": lh, "centres": cents, "lefts": lefts,
            "rights": rights, "w": W, "h": H}


def _fit_stack(text, left, right, cy, H, W, font_key, lang, max_size, min_size, phases):
    lines = stack_lines(text)
    if not lines:
        return None
    n = len(lines)
    max_size = int(max(min_size, max_size))
    for _spill, floor in (phases or ((False, min_size),)):
        floor = int(max(min_size, min(floor, max_size)))
        for size in range(max_size, floor - 1, -1):
            f = fonts.font(font_key, size, lang)
            lh = int(round(size * 0.98))
            top = int(round(cy - n * lh / 2))
            if top < 0 or top + n * lh > H:
                continue
            cents, lefts, rights = [], [], []
            for k, line in enumerate(lines):
                l, r = left[top + k * lh:top + (k + 1) * lh], right[top + k * lh:top + (k + 1) * lh]
                if (l < 0).any() or f.getlength(line) > r.min() - l.max():
                    break
                cents.append(float((l.max() + r.min()) / 2))
                lefts.append(float(l.max()))
                rights.append(float(r.min()))
            else:
                cents = _centre_axis(lines, f, cents, left, right, top, lh, H)
                return {"dir": "h", "size": size, "lines": lines, "top": top, "lh": lh, "centres": cents, "lefts": lefts,
                        "rights": rights, "w": W, "h": H, "stack": True}
    return None


def fallback(text, w, h):
    """Nothing usable at all (an empty box): the smallest size, one line in the middle."""
    return {"dir": "h", "size": 9, "lines": [text], "top": h // 2 - 6, "lh": 11, "centres": [w / 2], "lefts": [0.0],
            "rights": [float(w)], "w": w, "h": h}


def draw(d, fit, x0, y0, font_key, lang, fill, outline, stroke_width, align="center"):
    """Letter a `fit` result on the page (d = PIL.ImageDraw) with the area's top-left corner at (x0, y0). align "left" = a
    narration block: the block of lines centred in its box, each line starting at the same left edge."""
    f = fonts.font(font_key, fit["size"], lang)
    lines, top, lh = fit["lines"], fit["top"], fit["lh"]
    if align == "left":
        lx = max(min(fit["lefts"]), (fit["w"] - max(f.getlength(x) for x in lines)) / 2)
    for k, line in enumerate(lines):
        cyl = y0 + top + k * lh + lh / 2
        ends = (x0 + fit["lefts"][k], x0 + fit["rights"][k])
        if align == "left":
            fonts.write(d, (x0 + lx, cyl), line, f, fill, "lm", stroke_width, outline, ends)
        else:
            fonts.write(d, (x0 + fit["centres"][k], cyl), line, f, fill, "mm", stroke_width, outline, ends)
