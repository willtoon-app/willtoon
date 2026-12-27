# SPDX-License-Identifier: AGPL-3.0-only
"""Font registry for the lettering: key -> file (+ face index in a .ttc), label for the pickers, CSS for the page preview.

A font file is looked up by name in the app's own `fonts/` folder first (the fonts shipped with a published build), then in
the system font folders (Linux, Windows, macOS: those that exist). Keys are grouped per target language in langs.py
TARGETS[...].fonts; the first key of a language is its default: the first one that is installed (langs.default_font). The
first seven Korean keys are the Manga tab's (same files).

Shipped with the app in `fonts/` (all SIL Open Font License 1.1, licence texts in `fonts/licences/`): GenEi Antique (the
manga "antique" face: gothic kanji + mincho kana), Dela Gothic One, Reggae One (Japanese), Comic Neue, Bangers (English),
Gaegu (Korean hand), Nanum Gothic (Korean, all 11,172 syllables), Balsamiq Sans and Russo One (Russian), Resource Han
Rounded CN / TW, LXGW Marker Gothic and Ma Shan Zheng (Chinese). The other keys use fonts of the machine (Nanum, Noto CJK,
IPAex, Lato …) and are offered only where they are installed. Comic Sans (msttcorefonts) is deliberately not used: not
redistributable.

Latin targets (English, Spanish, Portuguese, German) share the English keys: Comic Neue holds the Spanish, Portuguese and
German letters (it lacks only the capital ẞ, which its bold face draws for the lettering's capitals and which is never
needed in a lower-case line, ẞ -> SS). Russian has its own shipped comic family (Balsamiq Sans) and a shout face (Russo
One); the English machine keys are listed after them only where they hold Cyrillic, and Comic Neue / Bangers (no Cyrillic)
are never offered. Chinese has a shipped round dialogue face per script (Resource Han Rounded CN / TW), the marker hand
(LXGW Marker Gothic) and a brush (Ma Shan Zheng, Simplified's sound effects), then the machine Noto CJK faces of its script
(.ttc face 2 = SC, 3 = TC).

A Korean key whose own file is not on this machine (a project made elsewhere, the hosted service, a PC without Nanum) is
lettered in the shipped Nanum Gothic (`STAND_IN`: Bold for the bold keys, Regular for the thin ones), never in a font that
lacks syllables. A font that lacks a character of a line (Gaegu has 2,350 of the 11,172 Hangul syllables) is replaced for
that line by one that has them all (`covering`; the shipped family is always tried last), so no letter is ever dropped for
a font's sake.
"""
import os

# the app's own fonts folder: $TRANSAPP_FONTS (set by the server from the config), else <repo>/fonts
APP_FONTS = os.path.abspath(os.environ.get("TRANSAPP_FONTS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "fonts"))
# the machine's font folders, those that exist: Linux; Windows (system-wide, then per-user installs); macOS
SYSTEM_DIRS = tuple(d for d in (
    "/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.local/share/fonts"), os.path.expanduser("~/.fonts"),
    os.path.join(os.environ.get("WINDIR") or "C:\\Windows", "Fonts"),
    *([os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts")] if os.environ.get("LOCALAPPDATA") else []),
    "/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")) if os.path.isdir(d))

# key -> (file names to look for, in order; face index in a .ttc; label; CSS family; CSS weight[; CSS style])
# Noto CJK .ttc faces: 0 = JP, 1 = KR, 2 = SC, 3 = TC, 4 = HK
FONTS = {
    # ---- Korean (the Manga tab's set, then the shipped hand font, then the shipped full-Hangul family)
    "round": (("NanumSquareRoundB.ttf",), 0, "NanumSquareRound (rounded, comic-like)", "NanumSquareRound", 700),
    "gothic": (("NanumBarunGothicBold.ttf",), 0, "NanumBarunGothic (plain)", "NanumBarunGothic", 700),
    "square": (("NanumSquareB.ttf",), 0, "NanumSquare (square, bold)", "NanumSquare", 700),
    "myeongjo": (("NanumMyeongjoBold.ttf",), 0, "NanumMyeongjo (serif)", "NanumMyeongjo", 700),
    "soft": (("NanumSquareRoundR.ttf",), 0, "NanumSquareRound Regular (thin, soft: whispers, thoughts)", "NanumSquareRound", 400),
    "heavy": (("NotoSansCJK-Black.ttc",), 1, "Noto Sans KR Black (very bold: shouts)", "Noto Sans CJK KR", 900),
    "serif_heavy": (("NotoSerifCJK-Black.ttc",), 1, "Noto Serif KR Black (heavy serif: dramatic captions)", "Noto Serif CJK KR", 900),
    "hand": (("Gaegu-Regular.ttf",), 0, "Gaegu (handwriting: notes, asides)", "Gaegu", 400),
    "hand_bold": (("Gaegu-Bold.ttf",), 0, "Gaegu Bold (handwriting, bold)", "Gaegu", 700),
    "gothic_shipped": (("NanumGothic-Bold.ttf",), 0, "Nanum Gothic Bold (plain; every syllable)", "NanumGothic", 700),
    "soft_shipped": (("NanumGothic-Regular.ttf",), 0, "Nanum Gothic Regular (thin; every syllable)", "NanumGothic", 400),
    # ---- Japanese
    "ja_antique": (("GenEiAntiqueNv6-M.ttf",), 0, "GenEi Antique (the manga dialogue face)", "GenEi Antique v6", 500),
    "ja_gothic": (("NotoSansCJK-Bold.ttc",), 0, "Noto Sans JP Bold (gothic, the usual manga look)", "Noto Sans CJK JP", 700),
    "ja_heavy": (("NotoSansCJK-Black.ttc",), 0, "Noto Sans JP Black (very bold: shouts)", "Noto Sans CJK JP", 900),
    "ja_mincho": (("NotoSerifCJK-Bold.ttc",), 0, "Noto Serif JP Bold (mincho: narration, thoughts)", "Noto Serif CJK JP", 700),
    "ja_mincho_heavy": (("NotoSerifCJK-Black.ttc",), 0, "Noto Serif JP Black (heavy mincho: dramatic captions)", "Noto Serif CJK JP", 900),
    "ja_ipa_gothic": (("ipaexg.ttf",), 0, "IPAex Gothic (thin, plain)", "IPAexGothic", 400),
    "ja_ipa_mincho": (("ipaexm.ttf",), 0, "IPAex Mincho (thin serif: whispers)", "IPAexMincho", 400),
    "ja_shout": (("DelaGothicOne-Regular.ttf",), 0, "Dela Gothic One (fat: shouts, titles)", "Dela Gothic One", 400),
    "ja_sfx": (("ReggaeOne-Regular.ttf",), 0, "Reggae One (rough brush: sound effects)", "Reggae One", 400),
    # ---- English (Comic Neue and Bangers are shipped; the rest are fonts of the machine)
    "en_comic": (("ComicNeue-Bold.ttf", "Comfortaa-Bold.ttf"), 0, "Comic Neue Bold (comic hand)", "Comic Neue", 700),
    "en_comic_italic": (("ComicNeue-BoldItalic.ttf",), 0, "Comic Neue Bold Italic (thoughts, emphasis)", "Comic Neue", 700, "italic"),
    "en_comic_light": (("ComicNeue-Regular.ttf",), 0, "Comic Neue Regular (thin: whispers)", "Comic Neue", 400),
    "en_comic_light_italic": (("ComicNeue-Italic.ttf",), 0, "Comic Neue Italic (thin: whispered thoughts)", "Comic Neue", 400, "italic"),
    "en_shout": (("Bangers-Regular.ttf",), 0, "Bangers (loud: shouts, sound effects)", "Bangers", 400),
    "en_round": (("Comfortaa-Bold.ttf", "Quicksand-Bold.ttf"), 0, "Comfortaa Bold (round)", "Comfortaa", 700),
    "en_sans": (("Lato-Bold.ttf", "OpenSans-Bold.ttf"), 0, "Lato Bold (plain)", "Lato", 700),
    "en_condensed": (("FiraSansCondensed-SemiBold.otf", "RobotoCondensed-Bold.ttf"), 0, "Fira Sans Condensed (narrow: long lines)", "Fira Sans Condensed", 600),
    "en_heavy": (("Lato-Black.ttf", "OpenSans-ExtraBold.ttf"), 0, "Lato Black (very bold: shouts)", "Lato", 900),
    "en_serif": (("NotoSerif-Bold.ttf", "DejaVuSerif-Bold.ttf"), 0, "Noto Serif Bold (serif: captions)", "Noto Serif", 700),
    # ---- Russian (the shipped comic family and the shout face; then the machine keys that hold Cyrillic)
    "ru_comic": (("BalsamiqSans-Bold.ttf",), 0, "Balsamiq Sans Bold (comic hand)", "Balsamiq Sans", 700),
    "ru_comic_italic": (("BalsamiqSans-BoldItalic.ttf",), 0, "Balsamiq Sans Bold Italic (thoughts, emphasis)", "Balsamiq Sans", 700, "italic"),
    "ru_comic_light": (("BalsamiqSans-Regular.ttf",), 0, "Balsamiq Sans Regular (thin: whispers)", "Balsamiq Sans", 400),
    "ru_comic_light_italic": (("BalsamiqSans-Italic.ttf",), 0, "Balsamiq Sans Italic (thin: whispered thoughts)", "Balsamiq Sans", 400, "italic"),
    "ru_shout": (("RussoOne-Regular.ttf",), 0, "Russo One (fat: shouts)", "Russo One", 400),
    # ---- Chinese, Simplified (mainland forms: the shipped round face, marker hand, brush; then the Noto CJK SC faces)
    "zhs_round": (("ResourceHanRoundedCN-Bold.ttf",), 0, "Resource Han Rounded CN (round dialogue face)", "Resource Han Rounded CN", 700),
    "zh_comic": (("LXGWMarkerGothic-Regular.ttf",), 0, "LXGW Marker Gothic (marker-pen comic hand)", "LXGW Marker Gothic", 400),
    "zhs_brush": (("MaShanZheng-Regular.ttf",), 0, "Ma Shan Zheng (brush: sound effects)", "Ma Shan Zheng", 400),
    "zhs_gothic": (("NotoSansCJK-Bold.ttc",), 2, "Noto Sans SC Bold (gothic)", "Noto Sans CJK SC", 700),
    "zhs_heavy": (("NotoSansCJK-Black.ttc",), 2, "Noto Sans SC Black (very bold: shouts)", "Noto Sans CJK SC", 900),
    "zhs_song": (("NotoSerifCJK-Bold.ttc",), 2, "Noto Serif SC Bold (song: narration, thoughts)", "Noto Serif CJK SC", 700),
    "zhs_song_heavy": (("NotoSerifCJK-Black.ttc",), 2, "Noto Serif SC Black (heavy song: dramatic captions)", "Noto Serif CJK SC", 900),
    # ---- Chinese, Traditional (Taiwan forms: the shipped round face, marker hand; then the Noto CJK TC faces)
    "zht_round": (("ResourceHanRoundedTW-Bold.ttf",), 0, "Resource Han Rounded TW (round dialogue face)", "Resource Han Rounded TW", 700),
    "zht_gothic": (("NotoSansCJK-Bold.ttc",), 3, "Noto Sans TC Bold (gothic)", "Noto Sans CJK TC", 700),
    "zht_heavy": (("NotoSansCJK-Black.ttc",), 3, "Noto Sans TC Black (very bold: shouts)", "Noto Sans CJK TC", 900),
    "zht_song": (("NotoSerifCJK-Bold.ttc",), 3, "Noto Serif TC Bold (song: narration, thoughts)", "Noto Serif CJK TC", 700),
    "zht_song_heavy": (("NotoSerifCJK-Black.ttc",), 3, "Noto Serif TC Black (heavy song: dramatic captions)", "Noto Serif CJK TC", 900),
    # ---- Polish: every Latin face of the comic family holds ą ć ę ł ń ó ś ź ż (measured 18/18), so Polish takes the
    # same set as Spanish and needs no key of its own.
    # ---- Vietnamese: only the faces whose cmap holds every stacked mark (measured 52/52) may letter it: Bangers,
    # Dela Gothic One, LXGW Marker Gothic, Resource Han Rounded. Never a per-glyph mix of faces inside one word, so the
    # italic / light / serif keys of the Latin set are NOT offered (Comic Neue holds 5/52: it would mix faces mid-word).
    # Speech is in Resource Han Rounded: Dela is a fat headline face. Its CN and TW files draw the Vietnamese letters
    # alike; TW is the smaller one for the page to load.
    "vi_comic": (("ResourceHanRoundedTW-Bold.ttf",), 0, "Resource Han Rounded (round, every Vietnamese mark)", "Resource Han Rounded TW", 700),
    "vi_comic_light": (("LXGWMarkerGothic-Regular.ttf",), 0, "LXGW Marker Gothic (thin: whispers, every mark)", "LXGW Marker Gothic", 400),
    "vi_shout": (("Bangers-Regular.ttf",), 0, "Bangers (loud: shouts, sound effects; every mark)", "Bangers", 400),
    # ---- Ukrainian: the Cyrillic faces of the family (Balsamiq Sans, Dela, LXGW, Russo One hold Ґ ґ Є є І і Ї ї and ’)
    "uk_comic": (("BalsamiqSans-Bold.ttf",), 0, "Balsamiq Sans Bold (comic hand, Cyrillic)", "Balsamiq Sans", 700),
    "uk_comic_italic": (("BalsamiqSans-BoldItalic.ttf",), 0, "Balsamiq Sans Bold Italic (thoughts, emphasis)", "Balsamiq Sans", 700, "italic"),
    "uk_comic_light": (("BalsamiqSans-Regular.ttf",), 0, "Balsamiq Sans Regular (thin: whispers)", "Balsamiq Sans", 400),
    "uk_comic_light_italic": (("BalsamiqSans-Italic.ttf",), 0, "Balsamiq Sans Italic (thin: whispered thoughts)", "Balsamiq Sans", 400, "italic"),
    "uk_shout": (("RussoOne-Regular.ttf",), 0, "Russo One (fat: shouts)", "Russo One", 400),
}
# The font a language falls back to (a missing file, a character the chosen font lacks): full coverage of the language.
# These are the machine's own faces where a language has one — Lato for English, Spanish, Portuguese and German, Noto Sans
# CJK for Japanese — because they cover rare letters the shipped faces lack (Comic Neue has no Ā Ğ ğ İ, and a Spanish /
# Portuguese / German name may print one). ru / zh keep the shipped face: a Noto or Resource Han one would gain little
# there. A machine without them (the cloud container) is caught by SHIPPED below, which font_file and covering try after.
FALLBACK = {"ko": "round", "ja": "ja_gothic", "en": "en_sans", "es": "en_sans", "pt": "en_sans", "de": "en_sans",
            "ru": "ru_comic", "zh-hans": "zhs_round", "zh-hant": "zht_round",
            "fr": "en_sans", "id": "en_sans", "it": "en_sans", "pl": "en_sans", "uk": "uk_comic", "vi": "vi_comic"}
# the shipped full-coverage key of a language: tried last for a line, it is always there (fonts/)
# (English, Spanish, Portuguese and German: Comic Neue, every one of their letters but a capital ẞ; the smaller of the
# two shipped families covers a line's letters best when a machine key is missing.)
SHIPPED = {"ko": "gothic_shipped", "ja": "ja_antique", "en": "en_comic", "es": "en_comic", "pt": "en_comic",
           "de": "en_comic", "ru": "ru_comic", "zh-hans": "zhs_round", "zh-hant": "zht_round",
           # fr / id / it / pl: Comic Neue holds every one of their letters. uk: Russo One (Cyrillic, always shipped).
           # vi: Bangers, with every stacked mark: tried after vi_comic (FALLBACK), which is shipped as well.
           "fr": "en_comic", "id": "en_comic", "it": "en_comic", "pl": "en_comic", "uk": "ru_shout", "vi": "vi_shout"}
# The Latin targets' comic face (Comic Neue) lacks Ā Ğ ğ İ, which a name from another language may print. On a machine
# with no Lato (the cloud container) such a line is lettered whole in this shipped face instead, before the last step; a
# line Comic Neue covers never reaches it. It is a shipped file (fonts/BalsamiqSans-Bold.ttf), so it is always there.
LATIN_EXTRA = "ru_comic"
# a Korean key whose own file is missing is lettered in the shipped family: Bold, Regular for the thin ones (weight < 600)
KO_KEYS = ("round", "gothic", "square", "myeongjo", "soft", "heavy", "serif_heavy", "hand", "hand_bold")


def stand_in(key):
    """-> the shipped key that letters `key` when its own file is not installed (Korean keys only), else None."""
    if key not in KO_KEYS:
        return None
    return "soft_shipped" if FONTS[key][4] < 600 else "gothic_shipped"


_paths = {}      # file name -> path or None
_index = None    # lazily built {file name: path} of the system folders


def set_dir(path):
    """Use another folder for the app's own fonts (the server calls this with `paths.fonts`; the worker gets it by
    $TRANSAPP_FONTS)."""
    global APP_FONTS
    path = os.path.abspath(path)
    if path != APP_FONTS:
        APP_FONTS = path
        _paths.clear()
        _font_cache.clear()
        _cmaps.clear()


def _find(name):
    if name in _paths:
        return _paths[name]
    p = os.path.join(APP_FONTS, name)
    if not os.path.isfile(p):
        global _index
        if _index is None:
            _index = {}
            for d in SYSTEM_DIRS:
                for root, _dirs, files in os.walk(d):
                    for f in files:
                        if f.lower().endswith((".ttf", ".otf", ".ttc")):
                            _index.setdefault(f, os.path.join(root, f))
                            _index.setdefault(f.lower(), os.path.join(root, f))   # Windows: any case
        p = _index.get(name) or _index.get(name.lower())
    _paths[name] = p
    return p


def _own(key):
    """-> (path, face index) of the key's own file, or None."""
    ent = FONTS.get(key)
    for name in (ent[0] if ent else ()):
        p = _find(name)
        if p:
            return p, ent[1]
    return None


def _file(key):
    """-> (path, face index) the key is lettered in: its own file, else (Korean) the shipped stand-in; or None."""
    return _own(key) or (_own(stand_in(key)) if stand_in(key) else None)


def known(key):
    return key in FONTS


def font_file(key, lang="ko"):
    """-> (path, face index) of a font key. A Korean key whose file is missing is lettered in the shipped family; an
    unknown key, or another key whose files are all missing, falls back to the language's default font (then to any
    installed font of the registry) so lettering never fails for a missing file."""
    for k in (key, FALLBACK.get(lang, "round"), SHIPPED.get(lang), *shipped_more(lang)):
        f = _file(k) if k in FONTS else None
        if f:
            return f
    for k in FONTS:   # the shipped family is in FONTS: on a machine without any system font this still ends in a file
        f = _own(k)
        if f:
            return f
    raise FileNotFoundError("no lettering font is installed (see fonts/ and worker/fonts.py)")


def installed(key):
    """The key's own file is on this machine (what the pickers offer; a Korean key without it still letters, in the
    shipped stand-in)."""
    ent = FONTS.get(key)
    return bool(ent) and any(_find(n) for n in ent[0])


def shipped(key):
    """One of the key's own files is in the app's fonts folder (`paths.fonts`, `fonts/` in a checkout) — what the cloud's
    container image has. The local server asks `installed()` instead, which also counts the machine's system fonts.

    Reads the folder directly, not `_find`, so the system-font index and its cache are neither built nor reused."""
    ent = FONTS.get(key)
    return bool(ent) and any(os.path.isfile(os.path.join(APP_FONTS, n)) for n in ent[0])


def usable(key):
    """The key letters in a real file here: its own, or (Korean) the shipped stand-in."""
    return key in FONTS and _file(key) is not None


def label(key):
    return FONTS[key][2] if key in FONTS else key


def css(key):
    """-> [family, weight, style] for the page's preview of a line in this font."""
    if key not in FONTS:
        return ["sans-serif", 700, "normal"]
    ent = FONTS[key]
    return [ent[3], ent[4], ent[5] if len(ent) > 5 else "normal"]


def faces(keys=None):
    """The shipped fonts (files in the app's own fonts folder) as @font-face data for the page:
    [{"family", "weight", "style", "file"}], one per file. Fonts of the machine are not listed (the page names them by
    family only)."""
    out, seen = [], set()
    for k in (keys or FONTS):
        ent = FONTS.get(k)
        if not ent:
            continue
        for name in ent[0]:
            p = _find(name)
            if p:
                if os.path.dirname(os.path.abspath(p)) == APP_FONTS and name not in seen:
                    seen.add(name)
                    out.append({"family": ent[3], "weight": ent[4], "style": ent[5] if len(ent) > 5 else "normal", "file": name})
                break
    return out


_font_cache = {}
_cmaps = {}


def font(key, size, lang="ko"):
    """A PIL font at `size` px (cached)."""
    from PIL import ImageFont
    f = font_file(key, lang)
    k = (f, int(size))
    if k not in _font_cache:
        _font_cache[k] = ImageFont.truetype(f[0], int(size), index=f[1])
    return _font_cache[k]


# look-alikes for characters a font cannot draw (empty boxes otherwise); tried in order, the first the font has wins
GLYPH_MAP = {"ー": ("—", "-"), "－": ("-",), "〜": ("~",), "～": ("~",), "・": ("·", "."), "♡": ("♥",), "‥": ("..",), "！": ("!",),
             "？": ("?",), "「": ("“", '"'), "」": ("”", '"'), "『": ("“", '"'), "』": ("”", '"'),
             "“": ('"',), "”": ('"',), "‘": ("'",), "’": ("'",), "—": ("-",), "–": ("-",), "…": ("...",),
             "~": ("〜",), "!": ("！",), "?": ("？",), "♥": ("♡",), "　": (" ",),
             "ẞ": ("SS",)}   # the capital of ß: Comic Neue lacks it, and SS is how German writes it in capitals


def cmap(key, lang="ko"):
    f = font_file(key, lang)
    if f not in _cmaps:
        try:
            from fontTools.ttLib import TTFont
            _cmaps[f] = set(TTFont(f[0], fontNumber=f[1]).getBestCmap().keys())
        except Exception:
            _cmaps[f] = None
    return _cmaps[f]


def missing(text, key, lang="ko"):
    """The characters of `text` this font cannot draw, not even as a mapped look-alike (a string, "" = none)."""
    cm = cmap(key, lang)
    if not cm:
        return ""
    out = []
    for c in text:
        if c.isspace() or ord(c) in cm or c in out:
            continue
        if not any(all(ord(x) in cm for x in alt) for alt in GLYPH_MAP.get(c, ())):
            out.append(c)
    return "".join(out)


def shipped_more(lang):
    """The shipped faces tried after the language's own shipped one: the Latin targets' comic face lacks Ā Ğ ğ İ, so a
    line with one is lettered whole in LATIN_EXTRA when no machine face (Lato) has it. Nothing for the other targets."""
    return (LATIN_EXTRA,) if lang in ("en", "es", "pt", "de") and LATIN_EXTRA != SHIPPED.get(lang) else ()


def covering(text, key, lang="ko", others=()):
    """-> the font key to letter `text` with: `key` when it has every character, else the first usable font of
    (the language's fallback, *others, the shipped family) that has them all, else whichever of them lacks the fewest."""
    miss = missing(text, key, lang) if usable(key) else None
    if miss == "":
        return key
    best, best_n = key, len(miss) if miss is not None else 10 ** 9
    for k in (FALLBACK.get(lang), *others, SHIPPED.get(lang), *shipped_more(lang)):
        if not k or k == key or not usable(k):
            continue
        m = missing(text, k, lang)
        if not m:
            return k
        if len(m) < best_n:
            best, best_n = k, len(m)
    return best


def cover(text, key, lang="ko"):
    """Replace characters the lettering font cannot draw: mapped look-alikes, else dropped (never an empty box)."""
    cm = cmap(key, lang)
    if not cm:
        return text
    out = []
    for c in text:
        if c.isspace() or ord(c) in cm:
            out.append(c)
            continue
        for alt in GLYPH_MAP.get(c, ()):
            if all(ord(x) in cm for x in alt):
                out.append(alt)
                break
    return "".join(out)
