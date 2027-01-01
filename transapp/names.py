# SPDX-License-Identifier: AGPL-3.0-only
"""The project's names list: the glossary with a person's layer (job.json `names`, CONTRACT §2.1).

    "glossary": {"<source>": "<reading>"}                 the map in force (what every reader of a project knows)
    "names": {"v": 1,
              "set":   {"<source>": {"tr": "<reading>", "by": "user" | "agent", "t": seconds}},   set by a person
              "off":   ["<source>"],                                                               not a name
              "later": [{"src", "from", "to", "by", "t"}]}    changed while the project ran: earlier pages still
                                                              write `from` (the caller updates them, then says `done`)

Always: each `set` entry is in `glossary` with its `tr`; no `off` entry is in `glossary`. The translator model never
changes a `set` entry and never brings back an `off` one (merge_model). A project without `names` has no such layer and
works as before. This module only changes the dicts: jobs.py reads and writes job.json (under its lock).
"""
import re
import time
import unicodedata

# Ordinary words no person is called by: the adverbs, conjunctions and interjections a bubble here often opens with.
# The translator model reads such a word on a page and reports it as a name now and then (an adverb like 기왕 "anyway"
# became a person called Gi-wang, and every later page kept the name), so merge_model skips a model name whose source is
# one of these. A word listed here can still be a name: a person setting it (the `names` layer's `set`) wins, as for any
# other model name. Kept to the kinds above — no kinship or address terms (오빠 / 언니 / 선배), which a project may want in
# its list, and no single Han character (the lists serve every source, and a Chinese surname such as 何 is a name).
# Compared the way _bare compares (no spaces or case). One place: this table.
ORDINARY = {
    "ko": (
        "기왕", "어차피", "차라리", "그냥", "역시", "진짜", "정말", "혹시", "설마", "제발", "아직", "이미", "벌써", "계속",
        "그래서", "그런데", "하지만", "근데", "아무튼", "어쨌든", "일단", "혹은", "또는", "그리고", "아니", "응", "네", "예",
        "야", "어", "아", "그래", "그럼", "왜", "뭐", "뭘", "좀", "잠깐", "다시", "먼저", "나중", "결국", "드디어", "갑자기",
        "절대", "전혀", "별로", "너무", "아주", "매우", "정도", "약간", "조금", "마침", "과연", "혹은", "따라서", "즉",
        "예를", "그러니까", "그러면", "그렇지만", "그러나", "그래도", "아니면", "만약", "비록", "오히려", "차마", "설령",
        "어디", "언제", "누구", "무슨", "어떻게", "이제", "곧", "방금", "아까", "지금", "여기", "거기", "저기", "이거",
        "그거", "저거", "잘", "못", "안", "다", "또", "만", "까지", "부터", "보다", "처럼", "밖에", "마다", "조차", "커녕",
        "하긴", "글쎄", "글쎄요", "참", "정말로", "진심으로", "정말이지", "아마", "아마도", "혹시나", "어쩌면", "아무래도",
    ),
    "ja": (
        "やっぱり", "とにかく", "まあ", "ちょっと", "やはり", "さっき", "もう", "まだ", "すぐ", "きっと", "たぶん", "ぜんぜん",
        "全然", "とても", "すごく", "かなり", "本当", "本当に", "実は", "つまり", "そして", "でも", "しかし", "だから",
        "それで", "ところが", "ところで", "また", "まだ", "ずっと", "だんだん", "そろそろ", "しばらく", "いきなり",
        "突然", "絶対", "決して", "別に", "特に", "一番", "とても", "あまり", "ほとんど", "たしか", "たしかに", "もちろん",
        "やっと", "ついに", "とうとう", "なかなか", "はっきり", "しっかり", "ゆっくり", "こっそり", "しっかり", "ええ",
        "はい", "いいえ", "うん", "ああ", "おい", "ねえ", "さあ", "ほら", "あら", "まさか", "なるほど", "えっと", "あの",
        "その", "この", "どれ", "なに", "だれ", "どこ", "いつ", "どう", "なぜ", "どうして", "いくつ", "いくら",
    ),
}

# (the tuples are deduplicated once, in order, so a word added twice by mistake costs nothing)
ORDINARY = {k: tuple(dict.fromkeys(v)) for k, v in ORDINARY.items()}

NAME_MAX = 40        # letters of a source spelling and of a reading
MAX_NAMES = 200      # entries a person set; entries a person took off
MAX_LATER = 400      # changes kept for the earlier pages (the oldest go first)
MAX_CHANGES = 400    # entries of one request
MODEL_MOST = 5000    # a project's list this long takes no more names from the model (a person's own always go in)
WHO = ("user", "agent")
BAD_NAME = "name: 1 to 40 characters on one line"
TOO_MANY = "names: at most 200"
TWIN = "names: this name is in the list already in another spelling (capitals or spaces): change that one"
BAD_SHAPE = "names: an object with set ({source: reading, null or \"\"}) and done ([source])"


def _bare(text):
    """A spelling as it is compared: without spaces, any case (as checks.name_faults compares a name with a piece)."""
    return "".join((text or "").split()).casefold()


def _name(value):
    """A source spelling or a reading: trimmed, 1 … NAME_MAX characters, one line, text that can be stored."""
    if not isinstance(value, str):
        raise ValueError(BAD_NAME)
    s = value.strip()
    # a format character (Cf: U+202E right-to-left override, U+200B zero width space, U+00AD soft hyphen, …) is invisible
    # and can make the rest of the name display as something else, so it is no part of a name either
    if not 1 <= len(s) <= NAME_MAX or any(unicodedata.category(c) in ("Cc", "Zl", "Zp", "Cs", "Cf") for c in s):
        raise ValueError(BAD_NAME)
    return s


def _clean(value):
    """A name or reading from the model: its format characters (Cf) and control characters (Cc) dropped, trimmed.
    -> the name `_name` takes, or None (nothing usable is left; the model's name is a suggestion, so it is skipped)."""
    if not isinstance(value, str):
        return None
    try:
        return _name("".join(c for c in value if unicodedata.category(c) not in ("Cf", "Cc")))
    except ValueError:
        return None


def stored(job):
    """The source spellings a project holds already (job.json `glossary`, `names` set / off / later): `check` takes
    these as they are stored, so a name kept from older data with a character the rule now refuses can still be
    changed, taken off, given back or marked done."""
    out = set()
    if not isinstance(job, dict):
        return out
    gl = job.get("glossary")
    out.update(k for k in (gl if isinstance(gl, dict) else ()) if isinstance(k, str) and k)
    n = layer(job.get("names"))
    out.update(n["set"])
    out.update(n["off"])
    out.update(x["src"] for x in n["later"])
    return out


def layer(names):
    """job.json's `names` as this module keeps it (a copy; anything malformed is left out): {"v": 1, "set", "off",
    "later"}. No `names` = the empty layer."""
    out = {"v": 1, "set": {}, "off": [], "later": []}
    if not isinstance(names, dict):
        return out
    st = names.get("set")
    for k, v in (st.items() if isinstance(st, dict) else ()):
        if isinstance(k, str) and k and isinstance(v, dict) and isinstance(v.get("tr"), str) and v["tr"]:
            t = v.get("t")
            out["set"][k] = {"tr": v["tr"], "by": v.get("by") if v.get("by") in WHO else "user",
                             "t": float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else 0.0}
    off = names.get("off")
    for s in (off if isinstance(off, list) else ()):
        if isinstance(s, str) and s and s not in out["set"] and s not in out["off"]:
            out["off"].append(s)
    later = names.get("later")
    for x in (later if isinstance(later, list) else ()):
        if isinstance(x, dict) and isinstance(x.get("src"), str) and x["src"] and isinstance(x.get("to"), str) and x["to"]:
            t = x.get("t")
            out["later"].append({"src": x["src"], "from": x["from"] if isinstance(x.get("from"), str) else "", "to": x["to"],
                                 "by": x.get("by") if x.get("by") in WHO else "user",
                                 "t": float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else 0.0})
    return out


def set_keys(names):
    """The source spellings a person set (job.json `names`): locked against the model and its sanity rule."""
    return set(layer(names)["set"])


def check(changes, known=()):
    """The `names` part of a multi-page edit -> ({source: reading | None | ""}, [source done]); ValueError when it is
    malformed. A reading: text = add or change, None = not a name, "" = give it back to the model. `known` = the
    project's stored source spellings (`stored`): one of them, given exactly as stored, is taken as it is."""
    if not isinstance(changes, dict) or any(k not in ("set", "done") for k in changes):
        raise ValueError(BAD_SHAPE)
    st, done = changes.get("set", {}), changes.get("done", [])
    if st is None:
        st = {}
    if done is None:
        done = []
    if not isinstance(st, dict) or not isinstance(done, list):
        raise ValueError(BAD_SHAPE)
    if len(st) > MAX_CHANGES or len(done) > MAX_CHANGES:
        raise ValueError(TOO_MANY)
    known = set(known or ())

    def src_of(k):
        return k if isinstance(k, str) and k in known else _name(k)
    sets, seen = {}, set()
    for k, v in st.items():
        src = src_of(k)
        if _bare(src) in seen:   # two keys that are one name as it is compared (trimmed, spaces, capitals)
            raise ValueError(TWIN)
        seen.add(_bare(src))
        sets[src] = v if v is None or v == "" else _name(v)
    return sets, [src_of(s) for s in done]


def apply(job, changes, who="user", running=False, now=None):
    """The `names` part of a multi-page edit put into a job.json dict (its `glossary` and `names`; nothing else, and
    nothing at all when it is refused: ValueError). `changes` = {"set": {source: reading}, "done": [source]}:
    a reading as text = add the name or change how it is written (also takes it out of `off`); None = not a name (out
    of `glossary` and `set`, into `off`); "" = give it back to the model (out of `set` and `off`; the reading stays in
    `glossary` as the model's). `done` drops those sources' `later` items. `running` (the project is being translated
    right now): a reading that changed is also noted in `later`, for the pages translated before. -> job."""
    sets, done = check(changes, stored(job))
    who = who if who in WHO else "user"
    now = time.time() if now is None else float(now)
    n = layer(job.get("names"))
    gl = {k: v for k, v in (job.get("glossary") or {}).items()} if isinstance(job.get("glossary"), dict) else {}
    for src in sets:
        # the same name in another spelling among the person's own entries (the model and the name check compare
        # without spaces and capitals): two entries with two readings could never both hold on a line, and both would
        # go to the model. The model's list is not asked: it may hold one name twice, from two pages, and the
        # person's entry covers all its spellings (below)
        if any(isinstance(k, str) and k != src and _bare(k) == _bare(src) for k in [*n["set"], *n["off"]]):
            raise ValueError(TWIN)
    for src, reading in sets.items():
        # the model's other spellings of this name (none of them is a person's entry, see above)
        twins = [k for k in gl if isinstance(k, str) and k != src and _bare(k) == _bare(src)]
        old = gl.get(src) if isinstance(gl.get(src), str) else next((gl[k] for k in twins if isinstance(gl[k], str)), "")
        if reading is not None and reading != "":
            for k in twins:   # the person's spelling replaces the model's
                gl.pop(k, None)
        if reading is None:
            for k in twins:   # not a name, in any spelling (merge_model keeps them out from now on)
                gl.pop(k, None)
            gl.pop(src, None)
            n["set"].pop(src, None)
            if src not in n["off"]:
                n["off"].append(src)
            n["later"] = [x for x in n["later"] if x["src"] != src]   # nothing to update the earlier pages to
            continue
        n["off"] = [s for s in n["off"] if s != src]
        if reading == "":
            n["set"].pop(src, None)
            continue
        had = n["set"].get(src)
        if not (had and had["tr"] == reading):   # the same reading again changes nothing (who set it first stays)
            n["set"][src] = {"tr": reading, "by": who, "t": now}
        gl[src] = reading
        if old != reading:
            for x in n["later"]:   # an earlier change still open: its pages go to the newest reading
                if x["src"] == src:
                    x["to"] = reading
            if running:
                n["later"].append({"src": src, "from": old, "to": reading, "by": who, "t": now})
            seen, kept = set(), []
            for x in n["later"]:
                key = (x["src"], x["from"])
                if x["from"] == x["to"] or key in seen:
                    continue
                seen.add(key)
                kept.append(x)
            n["later"] = kept
    n["later"] = [x for x in n["later"] if x["src"] not in done][-MAX_LATER:]
    if len(n["set"]) > MAX_NAMES or len(n["off"]) > MAX_NAMES:
        raise ValueError(TOO_MANY)
    for src, e in n["set"].items():   # the two rules that always hold
        gl[src] = e["tr"]
    for src in n["off"]:
        gl.pop(src, None)
    job["glossary"], job["names"] = gl, n
    return job


def _same_joint(a, b, dst):
    """Can the reading `b` stand where `a` stood, the words around it unchanged? Korean: the particle behind a word goes by
    its last syllable (none, ㄹ or another consonant under it); a language with spaces: a word before it can go by its
    first letter (a / an, d')."""
    if dst == "ko":
        def under(t):
            n = ord(t[-1]) - 0xAC00
            return (n % 28 if n % 28 in (0, 8) else 1) if 0 <= n < 11172 else None
        return under(a) is not None and under(a) == under(b)
    return dst in ("ja", "zh-hans", "zh-hant") or a[:1].casefold() == b[:1].casefold()


def respelled(text, faults, said, glossary, dst):
    """A line whose only fault is a name in another spelling than the agreed one, with the agreed spelling put in. The
    answer itself tells which words are the name: `said`, its "names" {source: reading}. faults = the line's hard faults.
    -> the line; unchanged when a name is not surely found (not listed, not in the line, a part of a longer word)."""
    out = text or ""
    for f in faults or []:
        a = f[5:] if f.startswith("name:") else ""
        was, now = str((said or {}).get(a) or "").strip(), str((glossary or {}).get(a) or "").strip()
        if len(was) < 2 or not now or not _same_joint(was, now, dst):
            continue
        # a name is a word of its own: no letter goes on beside it (kana beside kana, a letter beside a letter)
        part = "ァ-ヺー・" if dst == "ja" else "" if dst in ("ko", "zh-hans", "zh-hant") else r"\w"
        before = "(?<![%s])" % part if part and re.match("[%s]" % part, was) else ""
        behind = "(?![%s])" % part if part and re.search("[%s]$" % part, was) else ""
        out = re.sub(before + re.escape(was) + behind, lambda _m: now, out)
    return out


def merge_model(glossary, new, names=None):
    """The glossary in force with the model's names of one page (`new` {source: reading}) added: a name a person set
    keeps the person's reading, one a person took off stays out (both compared without spaces and case, so the model
    cannot bring either back under a spelling with another space), and a name the list holds already in another
    spelling is not added again: the first spelling stays. A model's name or reading is cleaned first (`_clean`: no
    format or control characters) and skipped when nothing usable is left. -> a new dict; `names` = job.json's `names`."""
    n = layer(names)
    out = dict(glossary or {})
    held = {_bare(k) for k in n["set"]} | {_bare(k) for k in n["off"]}
    # an ordinary word the model took for a name is no name (see ORDINARY); a word a person set is in `held` above and is
    # added from `n["set"]` below, so the person's own choice still wins. The lists of all sources are one set here because
    # they are disjoint by script (Hangul vs kana/Han) — a Korean word is no Japanese name and the other way round — and
    # this function is given no source language; if a word ever appears in two lists, split them by the project's source.
    ordinary = {_bare(w) for ws in ORDINARY.values() for w in ws}
    for a, b in (new or {}).items():
        a, b = _clean(a), _clean(b)
        if a is None or b is None or _bare(a) in held or _bare(a) in ordinary:
            continue
        if a not in out and any(isinstance(k, str) and _bare(k) == _bare(a) for k in out):
            continue   # the list's own spelling of this name stays
        if a in out or len(out) < MODEL_MOST:
            out[a] = b
    for src, e in n["set"].items():
        out[src] = e["tr"]
    for src in n["off"]:
        out.pop(src, None)
    return out
