# SPDX-License-Identifier: AGPL-3.0-only
"""The shipped full-Hangul family (fonts/NanumGothic-{Bold,Regular}.ttf): on a machine without any system font every Korean
key still letters in a real file, a line with rare syllables is complete in every Korean key (no dropped letter, no
missing-glyph box), the font folders of Windows / macOS are looked in (when they exist, any file-name case), and the
Japanese and English keys resolve exactly as before. Made-up text only; CPU only. Run:
python tests/test_fonts_shipped.py"""
import importlib.util
import os
import shutil
import sys
import tempfile
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from transapp import langs  # noqa: E402
from transapp.worker import fonts  # noqa: E402

check = Checker()
RARE = "뷁 쀍 똠방각하 흘읊"            # syllables outside the 2,350 of KS X 1001 (Gaegu lacks them)
KO = langs.TARGETS["ko"].fonts
SHIPPED_KEYS = ("gothic_shipped", "soft_shipped")
REAL_DIRS = fonts.SYSTEM_DIRS
fonts.set_dir(os.path.join(REPO, "fonts"))


def use_dirs(dirs):
    """Look for system fonts only in `dirs` (() = a machine with no system font at all)."""
    fonts.SYSTEM_DIRS = tuple(dirs)
    fonts._index = None
    fonts._paths.clear()
    fonts._font_cache.clear()
    fonts._cmaps.clear()


def old_file(key, lang):
    """worker/fonts.py font_file before the shipped family: own files of (key, the language's fallback, every key)."""
    for k in (key, fonts.FALLBACK.get(lang, "round"), *(k for k in fonts.FONTS if k not in SHIPPED_KEYS)):
        for name in (fonts.FONTS[k][0] if k in fonts.FONTS else ()):
            p = fonts._find(name)
            if p:
                return p, fonts.FONTS[k][1]
    return None


# ---- 1. the shipped files: in fonts/, every syllable, the comic jamo and punctuation
for k in SHIPPED_KEYS:
    f = fonts.font_file(k, "ko")
    cm = fonts.cmap(k, "ko")
    syl = sum(1 for c in range(0xAC00, 0xD7A4) if c in cm)
    extra = "ㅋㅎㅠㅜㅡㄷㄱㅇㅏ…!?~♥“”·—0123456789AZaz"
    check(os.path.dirname(f[0]) == fonts.APP_FONTS and syl == 11172 and all(ord(c) in cm for c in extra),
          f"{k}: {os.path.basename(f[0])} in fonts/, {syl} of 11,172 syllables, jamo and punctuation")
check(all(n in {e["file"] for e in fonts.faces()} for n in ("NanumGothic-Bold.ttf", "NanumGothic-Regular.ttf")),
      "both files are served to the page (faces)")

# ---- 2. a machine with no system font at all
use_dirs(())
check(fonts.FALLBACK["ko"] in KO and fonts.usable(fonts.FALLBACK["ko"])
      and os.path.basename(fonts.font_file(fonts.FALLBACK["ko"], "ko")[0]) == "NanumGothic-Bold.ttf",
      "FALLBACK['ko'] resolves to the shipped Nanum Gothic Bold")
for k in KO:
    p, _i = fonts.font_file(k, "ko")
    want = os.path.basename(p) if fonts.installed(k) else (
        "NanumGothic-Regular.ttf" if fonts.FONTS[k][4] < 600 else "NanumGothic-Bold.ttf")
    check(os.path.isfile(p) and os.path.dirname(p) == fonts.APP_FONTS and os.path.basename(p) == want and fonts.usable(k),
          f"no system fonts: {k} letters in {os.path.basename(p)}")
check(os.path.basename(fonts.font_file("no_such_key", "ko")[0]) == "NanumGothic-Bold.ttf", "an unknown Korean key: Nanum Gothic Bold")

# ---- 2b. the cloud build offers shipped keys only, and every language's FALLBACK names one (REVIEW §2)
use_dirs(())
for c in langs.LANGS:
    t = langs.TARGETS[c]
    cloud = langs.offered_fonts(c, True)
    check(set(cloud) <= set(t.fonts) and all(fonts.shipped(k) for k in cloud),
          f"cloud {c}: only shipped keys are offered ({len(cloud)} of {len(t.fonts)})")
    check(langs.default_font(c, True) in cloud,
          f"cloud {c}: the default font is in the offered list ({langs.default_font(c, True)})")
    # FALLBACK may be a machine key (ja for Noto Sans CJK; en / es / pt / de and the new Latin-script targets fr / id / it /
    # pl for Lato, the rare letters the shipped Latin face lacks): what must hold with no system font is that the resolution
    # still ends in a shipped file, which the next check reads. uk / vi name a shipped Cyrillic / Vietnamese face outright.
    fb = fonts.FALLBACK[c]
    check(fonts.shipped(fb) or c in ("ko", "ja", "en", "es", "pt", "de", "fr", "id", "it", "pl"),
          f"cloud {c}: FALLBACK {fb!r} is a shipped face or a machine face with a shipped last step")
    # and it really resolves to a file inside fonts/
    p2, _i = fonts.font_file(fb, c)
    check(os.path.dirname(p2) == fonts.APP_FONTS, f"cloud {c}: {fb!r} letters in {os.path.basename(p2)} from fonts/")
check(not any(fonts.shipped(k) for k in langs.TARGETS["ja"].fonts if k in ("ja_gothic", "ja_heavy")),
      "ja_gothic / ja_heavy are machine keys: the cloud does not offer them")
# P2b-1: the cloud's Korean default is the shipped stand-in of the profile's first key (Nanum Gothic Bold), as HEAD had it —
# not the first key that happens to ship (hand, Gaegu handwriting) for the default project ja -> ko
check(langs.default_font("ko", True) == "gothic_shipped",
      f"cloud ko: the default is round's shipped stand-in, not the first shipping key ({langs.default_font('ko', True)})")
_p, _i = fonts.font_file(langs.default_font("ko", True), "ko")
check(os.path.basename(_p) == "NanumGothic-Bold.ttf" and os.path.dirname(_p) == fonts.APP_FONTS,
      f"cloud ko: the default letters in the shipped Nanum Gothic Bold ({os.path.basename(_p)})")
check(langs.default_font("ko", True) != "hand", "cloud ko: the default is not Gaegu handwriting")

# P2b-2: on this machine English keeps its Lato fallback for the letters Comic Neue lacks, and the shipped face is only the
# last step (so a fontless machine still ends in fonts/)
use_dirs(REAL_DIRS)
RARE_EN = "ĀĞğİ"
for k in ("en",):
    check(langs and fonts.FALLBACK[k] == "en_sans", f"local {k}: FALLBACK is the machine's wide-coverage face (en_sans)")
    got = fonts.covering(RARE_EN, "en_comic", k)
    check(got == "en_sans" and fonts.missing(RARE_EN, got, k) == "",
          f"local {k}: a {RARE_EN} line in the default font is lettered whole in Lato ({got})")
    check(fonts.missing(RARE_EN, "en_comic", k) != "", f"the shipped Latin face really lacks {RARE_EN}")
# the same Latin fallback for es / pt / de (a name may print Ā or Ğ); ru / zh keep their shipped face
for k in ("es", "pt", "de"):
    check(fonts.FALLBACK[k] == "en_sans", f"local {k}: FALLBACK is Lato (en_sans), as for English")
    got = fonts.covering("Señor Ā", "en_comic", k)
    check(got == "en_sans" and fonts.missing("Señor Ā", got, k) == "",
          f"local {k}: an es line with Ā in the default font is lettered whole in Lato ({got})")
check(fonts.FALLBACK["ru"] == "ru_comic" and fonts.FALLBACK["zh-hans"] == "zhs_round"
      and fonts.FALLBACK["zh-hant"] == "zht_round", "ru / zh keep their shipped face as the fallback (unchanged)")
# with no system font (the cloud container) a Latin line with a letter Comic Neue lacks is still lettered whole, in
# the shipped Balsamiq Sans; a line Comic Neue covers never reaches it
use_dirs(())
for k in ("es", "pt", "de", "en"):
    _got = fonts.covering("Señor Ā", fonts.SHIPPED[k], k)
    check(_got == fonts.LATIN_EXTRA and fonts.missing("Señor Ā", _got, k) == "",
          f"fontless {k}: a line with Ā is lettered whole in the shipped face ({_got})")
    _file, _i = fonts.font_file(_got, k)
    check(os.path.basename(_file) == "BalsamiqSans-Bold.ttf" and os.path.dirname(_file) == fonts.APP_FONTS,
          f"fontless {k}: that face is the shipped Balsamiq Sans ({os.path.basename(_file)})")
    check(fonts.covering("Señor", fonts.SHIPPED[k], k) == fonts.SHIPPED[k],
          f"fontless {k}: a line Comic Neue covers stays in Comic Neue (unchanged)")
check(fonts.missing("ĀĞğİ", fonts.SHIPPED["es"], "es") != "", "the shipped Latin comic face really lacks ĀĞğİ")
check(fonts.shipped(fonts.LATIN_EXTRA), "the extra Latin face is a shipped file, so it is there on the cloud too")
use_dirs(REAL_DIRS)
check(fonts.FALLBACK["ja"] == "ja_gothic", "local ja: FALLBACK is the machine's Noto Sans CJK (ja_gothic)")
check(fonts.SHIPPED["ja"] == "ja_antique", "ja: the shipped face is ja_antique, tried after the fallback")
# with no system font the same line still ends in a shipped file (it may lack the letter: no shipped face has it)
use_dirs(())
_p, _i = fonts.font_file(fonts.FALLBACK["en"], "en")
check(os.path.dirname(_p) == fonts.APP_FONTS, f"no system fonts: the English fallback still lands in fonts/ ({os.path.basename(_p)})")
_p, _i = fonts.font_file(fonts.FALLBACK["ja"], "ja")
check(os.path.dirname(_p) == fonts.APP_FONTS, f"no system fonts: the Japanese fallback still lands in fonts/ ({os.path.basename(_p)})")
check(langs.describe(shipped_only=True)["langs"]["ja"]["target"]["fonts"] ==
      {k: fonts.label(k) for k in langs.offered_fonts("ja", True)},
      "describe(shipped_only=True) publishes the shipped list, describe() the machine's")
use_dirs(REAL_DIRS)   # back to this machine's fonts: the local server must keep offering them
check(set(langs.offered_fonts("ja")) > set(langs.offered_fonts("ja", True)),
      "the local server still offers the machine's Japanese fonts (they are not the cloud's business)")
use_dirs(())

# ---- 3. the rare-syllable line is complete in every Korean key (with and without the machine's fonts)
for dirs, where in (((), "no system fonts"), (REAL_DIRS, "this machine's fonts")):
    use_dirs(dirs)
    for k in KO:
        for others in ((), KO):
            k2 = fonts.covering(RARE, k, "ko", others)
            ok = fonts.missing(RARE, k2, "ko") == "" and fonts.cover(RARE, k2, "ko") == RARE
            check(ok, f"{where}: {k} (others={len(others)}) -> {k2} "
                      f"({os.path.basename(fonts.font_file(k2, 'ko')[0])}) draws {RARE!r} whole")

# ---- 4. the rendered line has no missing-glyph box: each syllable has ink and differs from the font's .notdef
use_dirs(())
for k in KO:
    k2 = fonts.covering(RARE, k, "ko")
    f = fonts.font(k2, 40, "ko")
    cm = fonts.cmap(k2, "ko")
    lack = next(c for c in ("", "\U0001f47e", "ༀ", "Ⴀ") if ord(c) not in cm)

    def ink(c):
        im = Image.new("L", (64, 64), 255)
        ImageDraw.Draw(im).text((8, 8), c, font=f, fill=0)
        return np.array(im) < 128

    box = ink(lack)
    bad = [c for c in RARE if not c.isspace() and (not ink(c).any() or np.array_equal(ink(c), box))]
    check(not bad, f"{k}: rendered in {k2}, every syllable drawn (none blank, none the missing-glyph box){' ' + ''.join(bad) if bad else ''}")

# ---- 5. Japanese and English keys: exactly the files they resolved to before
for dirs, where in ((REAL_DIRS, "this machine"), ((), "no system fonts")):
    use_dirs(dirs)
    diff = [(lang, k) for lang in ("ja", "en") for k in langs.TARGETS[lang].fonts
            if fonts.font_file(k, lang) != old_file(k, lang) or fonts.usable(k) != fonts.installed(k)]
    if dirs:
        check(not diff, f"{where}: every ja / en key resolves as before{' ' + str(diff) if diff else ''}")
    else:
        # P2b-2: with no system font the old chain ended in Gaegu (no kana at all); it must now end in the language's
        # shipped face, and the machine-facing FALLBACK is still what a machine with the fonts would use
        check(set(diff) and all(os.path.dirname(fonts.font_file(k, lang)[0]) == fonts.APP_FONTS for lang, k in diff),
              f"no system fonts: the {len(diff)} machine keys now end in fonts/ (the shipped face), not Gaegu")
        check(all(os.path.basename(fonts.font_file(k, lang)[0]) ==
                  os.path.basename(fonts.font_file(fonts.SHIPPED[lang], lang)[0]) for lang, k in diff),
              "no system fonts: they end in that language's SHIPPED face (ja_antique / en_comic)")
use_dirs(REAL_DIRS)
check(langs.default_font("ko") == "round", "local ko: the default is still the profile's first key (round)")
check(langs.default_font("ja") == "ja_antique", "local ja: the default is the profile's first installed key")

# ---- 6. Windows / macOS folders: looked in when they exist (made-up folders, any file-name case)
base = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "fonts_shipped")
os.makedirs(base, exist_ok=True)
T = tempfile.mkdtemp(prefix="dirs_", dir=base)
win, local, empty = os.path.join(T, "win"), os.path.join(T, "local"), os.path.join(T, "app_fonts")
for d in (os.path.join(win, "Fonts"), os.path.join(local, "Microsoft", "Windows", "Fonts"), empty):
    os.makedirs(d)
src = os.path.join(REPO, "fonts", "NanumGothic-Bold.ttf")
shutil.copy(src, os.path.join(win, "Fonts", "NANUMSQUAREROUNDB.TTF"))                       # system-wide, upper case
shutil.copy(src, os.path.join(local, "Microsoft", "Windows", "Fonts", "NanumBarunGothicBold.ttf"))   # per-user install
saved = {k: os.environ.get(k) for k in ("WINDIR", "LOCALAPPDATA", "TRANSAPP_FONTS")}
os.environ.update({"WINDIR": win, "LOCALAPPDATA": local, "TRANSAPP_FONTS": empty})
try:
    spec = importlib.util.spec_from_file_location("fonts_dirs_probe", fonts.__file__)
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    probe.SYSTEM_DIRS = tuple(d for d in probe.SYSTEM_DIRS if d.startswith(T))   # only the made-up folders
    check(len(probe.SYSTEM_DIRS) == 2 and all(os.path.isdir(d) for d in probe.SYSTEM_DIRS),
          "%WINDIR%\\Fonts and %LOCALAPPDATA%\\Microsoft\\Windows\\Fonts are looked in when they exist")
    check(probe.installed("round") and probe.installed("gothic") and not probe.installed("square"),
          "a Windows font file is found in any case (NANUMSQUAREROUNDB.TTF) and in the per-user folder")
finally:
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    shutil.rmtree(T, ignore_errors=True)
check(all(os.path.isdir(d) for d in REAL_DIRS), "only folders that exist are in SYSTEM_DIRS")

# ---- 7. the new shipped families (Russian and Chinese): in fonts/, the licence text beside the app's, their letters held
NEW_SHIPPED = {"ru_comic": "BalsamiqSans-Bold.ttf", "ru_comic_italic": "BalsamiqSans-BoldItalic.ttf",
               "ru_comic_light": "BalsamiqSans-Regular.ttf", "ru_comic_light_italic": "BalsamiqSans-Italic.ttf",
               "ru_shout": "RussoOne-Regular.ttf", "zhs_round": "ResourceHanRoundedCN-Bold.ttf",
               "zht_round": "ResourceHanRoundedTW-Bold.ttf", "zh_comic": "LXGWMarkerGothic-Regular.ttf",
               "zhs_brush": "MaShanZheng-Regular.ttf"}
fonts.set_dir(os.path.join(REPO, "fonts"))
for k, name in NEW_SHIPPED.items():
    lang = "ru" if k.startswith("ru_") else "zh-hans" if k.startswith("zhs_") else "zh-hant"
    check(fonts.installed(k) and os.path.basename(fonts.font_file(k, lang)[0]) == name
          and os.path.join(REPO, "fonts", name) == os.path.abspath(fonts.font_file(k, lang)[0]),
          f"{k}: {name} is shipped in fonts/ and is the key's own file")
    check(os.path.isfile(os.path.join(REPO, "fonts", "licences", {"ru_comic": "OFL-BalsamiqSans.txt",
                                                                   "ru_comic_italic": "OFL-BalsamiqSans.txt",
                                                                   "ru_comic_light": "OFL-BalsamiqSans.txt",
                                                                   "ru_comic_light_italic": "OFL-BalsamiqSans.txt",
                                                                   "ru_shout": "OFL-RussoOne.txt",
                                                                   "zhs_round": "OFL-ResourceHanRounded.md",
                                                                   "zht_round": "OFL-ResourceHanRounded.md",
                                                                   "zh_comic": "OFL-LXGWMarkerGothic.txt",
                                                                   "zhs_brush": "OFL-MaShanZheng.txt"}[k])),
          f"{k}: its licence text is in fonts/licences/")
check(os.path.basename(fonts.font_file("zhs_round", "zh-hans")[0]).endswith("CN-Bold.ttf")
      and os.path.basename(fonts.font_file("zht_round", "zh-hant")[0]).endswith("TW-Bold.ttf"),
      "each Chinese script its own shipped face")
ALL_RU = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя"
for k in ("ru_comic", "ru_comic_italic", "ru_comic_light", "ru_comic_light_italic", "ru_shout"):
    check(fonts.missing(ALL_RU, k, "ru") == "", f"{k}: every Russian letter (66 / 66)")
for k, lang, line in (("zhs_round", "zh-hans", "我饿了。你吃了吗？那我们一起吃饭吧！"), ("zht_round", "zh-hant", "我餓了。你吃了嗎？那我們一起吃飯吧！")):
    check(fonts.missing(line, k, lang) == "", f"{k}: the everyday characters of a made-up line")
check(fonts.FALLBACK["ru"] == "ru_comic" and fonts.FALLBACK["zh-hans"] == "zhs_round" and fonts.FALLBACK["zh-hant"] == "zht_round"
      and fonts.SHIPPED["ru"] == "ru_comic" and fonts.SHIPPED["zh-hans"] == "zhs_round" and fonts.SHIPPED["zh-hant"] == "zht_round",
      "the new languages' fallback and shipped keys are the round shipped faces")
# a Chinese character none of a line's fonts holds falls to the shipped round face (which holds all of Big5 and GB 2312)
check(fonts.covering("你好，世界", "zhs_brush", "zh-hans") in langs.TARGETS["zh-hans"].fonts
      and fonts.missing("你好，世界", fonts.covering("你好，世界", "zhs_brush", "zh-hans"), "zh-hans") == "",
      "covering(): a Chinese line lettered in a font that holds every character")
# English-comic capital ẞ: Comic Neue's bold face has it (the caps option letters ẞ, never an empty box)
if fonts.installed("en_comic"):
    check(fonts.missing("GROẞ", "en_comic", "de") == "" or fonts.covering("GROẞ", "en_comic", "de") != "en_comic",
          f"de: the capital ẞ is drawn or the line moves to a font that has it ({fonts.missing('GROẞ', 'en_comic', 'de')!r})")

# ---- 8. every font a Chinese target offers holds its own sample in ITS OWN file (#5): a Japanese display face lacks
#         half of a Traditional line, and offering it means the user's choice silently falls through to another font
ZH_SAMPLE = {"zh-hans": "我饿了。你吃了吗？那我们一起吃饭吧！他说：“走吧。”砰！咚！哗啦——",
             "zh-hant": "我餓了。你吃了嗎？那我們一起吃飯吧！他說：「走吧。」砰！咚！嘩啦——嗎吧說啦嘿哼咻颼噗啪"}
check("ja_sfx" not in langs.TARGETS["zh-hant"].fonts,
      "zh-hant offers no Japanese display face (it cannot write Traditional Chinese: the choice would silently do nothing)")
for code, sample in ZH_SAMPLE.items():
    for k in langs.offered_fonts(code):
        check(fonts.missing(sample, k, code) == "", f"{code}: {k} writes its sample itself ({fonts.missing(sample, k, code)!r})")
        check(fonts.covering(sample, k, code) == k, f"{code}: {k} does not fall through to another font")

# ---- 9. Vietnamese: speech in the round comic face, not in a headline face; every letter with its marks in that one file, and
#         the page is told the family and weight under which that very file is offered (else the browser shows another font)
VI = "".join(unicodedata.normalize("NFC", v + t) for v in "aăâeêioôơuưy" for t in ("", "\u0300", "\u0301", "\u0309", "\u0303", "\u0323")) + "đ"
for dirs, where in ((REAL_DIRS, "this machine"), ((), "no system fonts")):
    use_dirs(dirs)
    k = langs.default_font("vi")
    check(k == "vi_comic" and os.path.basename(fonts.font_file(k, "vi")[0]) == "ResourceHanRoundedTW-Bold.ttf",
          f"{where}: Vietnamese speech is lettered in {os.path.basename(fonts.font_file(k, 'vi')[0])}")
    check(fonts.missing(VI + VI.upper() + "bcdghklmnpqrstvx0123456789.,!?…“”‘’—", k, "vi") == "", f"{where}: ... which holds every Vietnamese letter")
use_dirs(())
for code in langs.LANGS:
    for k in langs.offered_fonts(code, True):
        f = [e for e in fonts.faces() if e["file"] == os.path.basename(fonts.font_file(k, code)[0])]
        check(len(f) == 1 and [f[0]["family"], f[0]["weight"], f[0]["style"]] == fonts.css(k),
              f"{code}: the page shows {k} in the file it is lettered in ({fonts.css(k)})")
use_dirs(REAL_DIRS)
# a heart in a line is drawn in every language, on this machine and with the shipped fonts alone: the plain ones and those of a
# phone's keyboard (with or without the mark "as a picture" behind it), and the line keeps all its letters
for where, dirs in (("local", REAL_DIRS), ("fontless", ())):
    use_dirs(dirs)
    for code in langs.TARGETS:
        base = langs.default_font(code, not dirs)
        words = {"ko": "안녕", "ja": "そんな", "zh-hans": "你好", "zh-hant": "你好", "ru": "Привет", "uk": "Їжак", "vi": "Chào bạn", "fr": "Ça, cœur",
                 "pl": "Zażółć gęślą jaźń", "de": "Grüße", "es": "¡Mañana!", "pt": "Coração", "it": "Perché"}.get(code, "Hello")
        lost = []
        for h in ("♥", "♡", "\u2764", "\u2764\ufe0f", "\u2665\ufe0f", "\U0001f495", "\U0001f49c", "\U0001f90d"):
            key = fonts.covering(f"{words} {h}", base, code)
            got = fonts.cover(f"{words} {h}", key, code)
            if not got.startswith(words + " ") or not set(got[len(words) + 1:]) & set("♥♡\u2764") or fonts.missing(f"{words} {h}", key, code):
                lost.append(ascii(h))
        check(not lost, f"{where} {code}: a heart in a line is drawn ({lost})")
        fire = f"{words} \u2764\ufe0f\u200d\U0001f525"   # (two signs joined into one: the heart stays, the joiner is no letter)
        key = fonts.covering(fire, base, code)
        check(set(fonts.cover(fire, key, code)[len(words) + 1:]) & set("♥♡\u2764"), f"{where} {code}: the heart of a joined sign is drawn ({key})")
        check(fonts.covering(words + "\ufe0f", base, code) == fonts.covering(words, base, code), f"{where} {code}: a mark without a shape changes no line's font")
# music notes in a line are drawn in every language with Latin or Cyrillic letters, and the line keeps all its letters
LETTERS = {"en": "é’“”", "es": "áéíóúüñÁÉÍÓÚÜÑ¡¿", "pt": "ãõáéíóúâêôàçÃÕÁÉÍÓÚÂÊÔÀÇ", "de": "äöüßÄÖÜ„“", "fr": "àâæçéèêëîïôœùûüÿÀÂÆÇÉÈÊËÎÏÔŒÙÛÜŸ«»", "id": "éÉ",
           "it": "àèéìîòóùÀÈÉÌÎÒÓÙ", "pl": "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ„”", "ru": "абвгдеёжзийклмнопрстуфхцчшщъыьэюяАБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ«»",
           "uk": "абвгґдеєжзиіїйклмнопрстуфхцчшщьюяАБВГҐДЕЄЖЗИІЇЙКЛМНОПРСТУФХЦЧШЩЬЮЯ’«»"}
for where, dirs in (("local", REAL_DIRS), ("fontless", ())):
    use_dirs(dirs)
    for code, letters in LETTERS.items():
        lost = []
        for k in langs.offered_fonts(code, not dirs):
            for note in "♪♫♬":
                line = f"La la {letters}… {note}!"
                got = fonts.covering(line, k, code)
                if fonts.cover(line, got, code) != line:
                    lost.append(f"{k} {note}")
        check(not lost, f"{where} {code}: a music note in a line is drawn, with every letter beside it, whatever font the line has ({lost[:4]})")
        check(fonts.covering(f"La la {letters}", langs.default_font(code, not dirs), code) == langs.default_font(code, not dirs), f"{where} {code}: ... and a line without one keeps its font")
        got = [fonts.covering(f"La la {word}", langs.default_font(code, not dirs), code) for word in ("테스트", "万", "テスト")]
        check(not set(got) & set(fonts.NOTED), f"{where} {code}: a foreign word left in a line does not change its font to those ({got})")

# ---- 10. the signs comics use, in every font a language offers: nothing of them vanishes from a line, and the line keeps its font
from transapp import art_text  # noqa: E402
SIGNS = "♪♫♬♩♭♯★☆♡♥…‥～〜※→←↑↓⇒！？‼⁉⁈⁇●○◎■□◆◇△▲▽▼✿❀❁✨☀☁☂☃☺☹♨♀♂☎✓✔〇①×÷＊＃＆＠％＋＝・「」『』【】《》〈〉（）〝〟“”‘’—―￥、。，．：；" + "\u2b50\U0001f3b5\U0001f3b6"
SIGNS += art_text.SIGNS + "\u2757\u2753\U0001f603\U0001f642\U0001f923\U0001f5ef"   # the picture signs (anger, sweat, sleep, faces), a few near relatives
JA_ONLY = "々ゝゞヽヾ"                                      # letters, no signs: they belong to Japanese words
WORD = {"ko": "안녕", "ja": "そんな", "zh-hans": "你好", "zh-hant": "你好", "ru": "Привет", "uk": "Привіт"}
for where, dirs in (("local", REAL_DIRS), ("fontless", ())):
    use_dirs(dirs)
    for code in langs.TARGETS:
        w, lost, moved = WORD.get(code, "Hello"), set(), set()
        for k in langs.offered_fonts(code, not dirs):
            if fonts.missing(w, k, code):
                continue
            for c in SIGNS:
                got = fonts.cover(w + c, k, code)
                if not got.startswith(w) or not got[len(w):].strip() or fonts.missing(w + c, k, code):
                    lost.add(c)
                elif fonts.covering(w + c, k, code) != k:
                    moved.add(c)
        check(not lost, f"{where} {code}: no comic sign vanishes ({''.join(sorted(lost))})")
        check(not moved, f"{where} {code}: a line with a sign keeps its font ({''.join(sorted(moved))})")
        k = langs.default_font(code, not dirs)
        check(all(fonts.cover(w + c, k, code) == w + c for c in art_text.SIGNS), f"{where} {code}: a picture sign is drawn as itself, not as a look-alike")
        check(fonts.cover(w + "\U0001f44d\U0001f3fd\u26a1\ufe0f", k, code) == w + "\U0001f44d\u26a1" and not fonts.missing(w + "\U0001f3fd\ufe0f", k, code),
              f"{where} {code}: a sign's skin colour is no sign of its own")
        check(fonts.cover(w + "\U0001f340", k, code) == w, f"{where} {code}: a picture no font has leaves the line, never an empty box")
    check(fonts.missing("Hello" + JA_ONLY, "en_comic", "en") == JA_ONLY, f"{where}: a Japanese letter is not put into a word of another font")

# ... and they are really drawn: ink in the sign's own place, no missing-glyph box; the letters before it stay as they were; the line is as
# wide as it was measured; the outline of the sign does not cover the letter beside it
from transapp.worker import letter_h, letter_spec, letter_v  # noqa: E402
use_dirs(())


def row(text, key, lang, stroke=0):
    f = fonts.font(key, 40, lang)
    w = f.getlength(text)
    im = Image.new("RGB", (int(w) + 60, 80), "white")
    letter_h.draw(ImageDraw.Draw(im), {"size": 40, "lines": [text], "top": 16, "lh": 47, "centres": [w / 2], "lefts": [0.0], "rights": [w], "w": w, "h": 80},
                  20, 0, key, lang, (0, 0, 0), (255, 0, 0) if stroke else None, stroke)
    return np.asarray(im).astype(int), w


def same(a, b):   # (letters are set to whole pixels: up to one apart in a longer line)
    ink = [np.pad(x < 128, 1) for x in (a, b)]
    near = [np.logical_or.reduce([np.roll(x, (dy, dx), (0, 1)) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]) for x in ink]
    return not (ink[0] & ~near[1]).any() and not (ink[1] & ~near[0]).any()


for code in langs.TARGETS:
    key, w = langs.default_font(code, True), WORD.get(code, "Hello")
    plain, wide = row(w, key, code)
    end, bad, pictures = 20 + int(wide), [], []
    for c in "♪♫♬★☆♡♥※→" + art_text.SIGNS:
        line = fonts.cover(w + c, key, code)
        im, n = row(line, key, code)
        sign = im[:, end + 1:, 0] < 128
        xs = np.nonzero(sign.any(axis=0))[0]
        if not len(xs) or sign.sum() < 60 or end + 1 + xs.max() > 20 + n + 2 or not same(im[:, :end - 1, 0], plain[:, :end - 1, 0]):
            bad.append(c)
        pictures.append(sign[:, :40].tobytes() if sign.shape[1] >= 40 else sign.tobytes())
    check(not bad and len(set(pictures)) == len(pictures), f"{code}: every sign is drawn beside its word, each its own picture ({''.join(bad)})")
# whatever sign a line keeps (fonts.cover) is drawn by a font that has it, never as an empty box: every sign there is, in every font
every = [chr(c) for c in (*range(0x21, 0x3100), *range(0xfe00, 0x10000), *range(0x1f000, 0x1fb00)) if fonts.unicodedata.category(chr(c))[0] in "SPN"]
for code, key in sorted({(code, k) for code in ("ko", "ja", "en", "ru", "vi", "zh-hans") for k in langs.offered_fonts(code, True)}):
    own, f, box = fonts.cmap(key, code), fonts.font(key, 30, code), set()
    for c in {x for c in every for x in fonts.cover(c, key, code) if ord(x) not in own and not x.isspace()}:
        if any(c in t and g is f for t, g in f.parts("A" + c)):
            box.add(c)
    check(not box, f"{code} {key}: no sign is an empty box ({[ascii(c) for c in sorted(box)][:5]}, {len(box)})")
im, _w = row("I♥I", "en_comic", "en", 4)
solo, _w = row("I", "en_comic", "en", 4)
dark = [(a[:, :30].sum(axis=2) < 100).sum() for a in (im, solo)]
check(dark[0] == dark[1], f"the outline of a borrowed sign does not cover the letter beside it ({dark})")
f = fonts.font("en_comic", 40, "en")
b = f.getbbox("I♥", anchor="ls")
check(b[2] > f.getbbox("I", anchor="ls")[2] + 20 and abs(f.getlength("I♥") - f.getlength("I") - fonts.font("zht_round", 40, "en").getlength("♥")) < 0.01,
      f"a line is measured as it is drawn ({b})")
for key in ("ja_antique", "ja_shout", "ja_sfx"):
    pics = []
    for c in "♪♫♡✨い💢💤💦⚡":
        im = Image.new("L", (60, 60), 255)
        letter_v.draw(ImageDraw.Draw(im), {"size": 44, "adv": 48, "cols": [{"x": 8, "y": 8, "cells": [c]}]}, 0, 0, key, "ja", 0, None, 0)
        pics.append((np.asarray(im) < 128).tobytes())
    check(len(set(pics)) == 9 and all(any(p) for p in pics), f"{key}: signs in a column are drawn, each its own picture")

# a comma or full stop is not drawn at the leg of its letter (LÀ, in Comic Neue: two thirds of a pixel): at least a pixel and a half of
# light, more in a larger size; the letters before it stay where they were; a mark that has its room, and a line without one, as before
def line_at(text, key, lang, size, x=20.0, ends=None, align="left"):
    f = fonts.font(key, size, lang)
    w, (a, b) = f.getlength(text), ends or (0.0, 700.0)
    im = Image.new("L", (760, 3 * size), 0)
    letter_h.draw(ImageDraw.Draw(im), {"size": size, "lines": [text], "top": size, "lh": size, "centres": [(a + b) / 2], "lefts": [a], "rights": [b],
                                       "w": w if align == "left" else b, "h": 3 * size}, x, 0, key, lang, 255, None, 0, align)
    return np.asarray(im).astype(int)


def light(letter, both):
    """The pixels' worth of ground between a letter and its mark, in the row where the two are nearest."""
    mark, out = np.where(letter > 0, 0, both), 99.0
    for r in np.flatnonzero((mark > 128).any(axis=1)):
        near = letter[max(0, r - 1):r + 2].max(axis=0)
        if (near > 60).any():
            i, j = np.flatnonzero(near >= near.max() * 0.9)[-1], np.flatnonzero(mark[r] >= mark[r].max() * 0.9)[0]
            out = min(out, float((255 - np.minimum(255, near[i:j + 1] + mark[r][i:j + 1])).sum()) / 255 if j > i else 0.0)
    return out


NEAR = (("en_comic", "fr", ("À,", "A.", "Á,", "E.", "L,", "K.")), ("en_comic_light", "es", ("Á,", "K.")), ("en_comic_italic", "pt", ("Ã,", "L.")),
        ("ru_comic", "ru", ("А,", "Д,", "Щ.", "К,", "Х.")), ("ru_comic_light", "ru", ("А,", "Ц.")), ("en_shout", "en", ("A,", "M.")), ("ru_shout", "ru", ("А,", "Х.")))
for key, code, pairs in NEAR:
    low, moved = [], 0
    for size in (11, 14, 18, 30, 48):
        for x in (20.0, 20.3, 20.5, 20.8):
            for p in pairs:
                letter, both = line_at(p[0], key, code, size, x), line_at(p, key, code, size, x)
                got, need = light(letter, both), max(1.0, 0.06 * size - 0.35)
                if got < need:
                    low.append(f"{p} {size} px: {got:.1f}")
                moved += bool((both[letter > 128] < letter[letter > 128]).any())
    check(not low and not moved, f"{key}: a mark at the leg of its letter has room ({len(low)} too near: {', '.join(low[:4])}; {moved} letters moved)")


def plain_line(text, key, lang, size):
    f, im = fonts.font(key, size, lang), Image.new("L", (760, 3 * size), 0)
    ImageDraw.Draw(im).text((20, size * 1.5), text, font=f, fill=255, anchor="lm")
    return np.asarray(im).astype(int)


same_as = [(k, t, s) for k, c, t in (("en_comic", "fr", "NON. ON EST LIBRES, MAIS"), ("en_comic", "en", "2.5 A.M"), ("ru_comic", "ru", "НО ВОТ И МЫ. ОН"), ("en_comic", "en", "WHAT NOW?"))
           for s in (27, 40) if (line_at(t, k, c, s) != plain_line(t, k, c, s)).any()]
check(not same_as, f"a mark that has its room stays, and so does one between two letters it does not touch ({same_as})")


def gaps(a, least):   # -> [(start, end)] of the empty columns between words
    ink = np.flatnonzero((a > 60).any(axis=0))
    return [(int(i), int(j)) for i, j in zip(ink, ink[1:]) if j - i > least]


old, new = plain_line("VIENS LÀ, IL", "en_comic", "fr", 30), line_at("VIENS LÀ, IL", "en_comic", "fr", 30)
(a, b), (c, d) = gaps(old, 6)[-1], gaps(new, 6)[-1]
check(c > a and d - c == b - a, f"the word behind the mark moves on with it: the space between them stays ({b - a} and {d - c} px)")
# in a row that is just as long as the line: nothing passes its ends, the space gives the room
for key, code, text in (("en_comic", "fr", "VIENS LÀ, IL Y EN A."), ("ru_comic", "ru", "ДА, ТУДА. ТАК, ВОТ"), ("en_shout", "en", "BOOM, STOP. HEY, YOU")):
    out = []
    for size in (14, 20, 30):
        w = fonts.font(key, size, code).getlength(text)
        ink, was = (np.flatnonzero((x > 60).any(axis=0)) for x in (line_at(text, key, code, size, 20.0, (0.0, w), "center"), plain_line(text, key, code, size)))
        out.append((int(was[0] - ink[0]), int(ink[-1] - was[-1])))
    check(all(max(e) <= 2 for e in out), f"{key}: a line in a row of just its length keeps to it (past its ends: {out} px)")
f = fonts.font("en_comic", 14, "fr")
check(abs(f.getlength("LÀ, IL") - ImageFont.truetype(f.path, 14).getlength("LÀ, IL")) < 0.01, "a line is measured as before: its breaks and its size stay")

# the picture signs' own font: exactly the signs of art_text, as wide as a Chinese character and at its height; it lends, nobody chooses it
from fontTools.ttLib import TTFont  # noqa: E402
sf = TTFont(os.path.join(fonts.APP_FONTS, "WilltoonSigns-Bold.ttf"))
cm, em = sf.getBestCmap(), sf["head"].unitsPerEm
check(set(cm) == {ord(c) for c in art_text.SIGNS} and len(set(art_text.SIGNS)) == len(art_text.SIGNS), f"the font has the {len(art_text.SIGNS)} signs of art_text.SIGNS and no other")
box = [sf["glyf"][n] for n in cm.values()]
check({sf["hmtx"][n][0] for n in cm.values()} == {em} and min(g.yMin for g in box) > -0.1 * em and max(g.yMax for g in box) < 0.85 * em, "every sign is one em wide and stands as high as the letters")
nm = {n: sf["name"].getDebugName(n) for n in (0, 1, 13, 14)}
check(nm[1] == fonts.css("signs")[0] == "Willtoon Signs" and "Google" in nm[0] and "Open Font License" in nm[13] and nm[14], f"a name of its own, the copyright and the licence in it ({nm})")
check(not any("signs" in langs.TARGETS[c].fonts or "signs" in langs.offered_fonts(c, True) for c in langs.TARGETS)
      and not any("Signs" in e["file"] for e in fonts.faces() + fonts.faces(["signs"])), "no language offers it, no page is told of it")
check(fonts.LENDERS[-1] == "signs" and all(fonts.lender(c, "zht_round", "zh-hant") == "signs" for c in "💢💦💤"), "it is the last to lend")
with open(os.path.join(REPO, "fonts", "licences", "OFL-NotoEmoji.txt"), encoding="utf-8") as fh:
    check("SIL OPEN FONT LICENSE Version 1.1" in fh.read(), "its licence text is there")
pics = []
for c in "♪♥★":
    im = letter_spec.render_spec({"face": "sans_bold", "weight": 3, "lines": ["I" + c], "letter_height_px": 40, "center": [100, 60], "fill": "#000000"}, (200, 120),
                                 lang="en", shipped_only=True)[0]
    pics.append((np.asarray(im)[..., 3] > 128).tobytes())
box = letter_spec.render_spec({"face": "sans_bold", "weight": 3, "lines": ["I"], "letter_height_px": 40, "center": [100, 60], "fill": "#000000"}, (200, 120),
                              lang="en", shipped_only=True)[0]
check(len(set(pics)) == 3 and all(sum(p) > 1.5 * (np.asarray(box)[..., 3] > 128).sum() for p in pics), "the planned lettering borrows signs too")
use_dirs(REAL_DIRS)

# a line with an outline in a balloon: the outline goes all round its letters, across and in columns. The font library leaves pieces out in
# Noto Serif (its hiragana ko has none along the top); in every other font the line is drawn as the library draws it
import cv2  # noqa: E402


def bare(key, lang, text, size, w, down):
    """The largest piece missing in the outline of a line of a balloon (px)."""
    ground, area = (120, 150, 130), np.ones((400, 90) if down else (90, 400), bool)
    how = letter_v if down else letter_h
    fit = how.fit(text, area, key, lang, size)
    pages = []
    for ink, edge, sw in (((0, 0, 0), None, 0), ((0, 0, 0), (255, 255, 255), w)):
        im = Image.new("RGB", (area.shape[1] + 40, area.shape[0] + 40), ground)
        how.draw(ImageDraw.Draw(im), fit, 20, 20, key, lang, ink, edge, sw)
        pages.append(np.asarray(im).astype(int))
    letters = pages[0].sum(axis=2) < 200
    far = cv2.distanceTransform((~letters).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    gone = (far > 0) & (far <= max(1, w - 1)) & (np.abs(pages[1] - ground).sum(axis=2) < (40 if w == 1 else 120)) & ~letters
    return int(cv2.connectedComponentsWithStats(gone.astype(np.uint8))[2][1:, 4].max()) if gone.any() else 0


for key in langs.TARGETS["ja"].fonts:
    if fonts.font_file(key, "ja"):
        out = {(size, w, down): bare(key, "ja", "\u3053\u3054\u306b\u305f\u3060", size, w, down) for size, w in ((16, 1), (22, 1), (30, 3), (44, 5)) for down in (False, True)}
        check(all(n < max(4, 0.012 * k[0] ** 2) for k, n in out.items()), f"{key}: an outline in a balloon has no gaps (largest: {out})")
gappy, other = [], []
for lang in ("ja", "ko", "zh-hans", "zh-hant", "en", "ru", "vi"):
    for key in langs.TARGETS[lang].fonts:
        if not fonts.font_file(key, lang):
            continue
        f, a, b = fonts.font(key, 30, lang), Image.new("RGB", (200, 60)), Image.new("RGB", (200, 60))
        line = {"ja": "\u56fd\u3042", "ko": "\ubb38\ube68", "zh-hans": "\u7535\u56fd", "zh-hant": "\u96fb\u570b"}.get(lang, "ABg")
        ImageDraw.Draw(a).text((20, 40), line, font=f, fill=(255, 0, 0), anchor="ls", stroke_width=3, stroke_fill=(255, 0, 0))
        fonts.outline(ImageDraw.Draw(b), (20, 40), line, f, (255, 0, 0), 3, anchor="ls")
        if a.tobytes() != b.tobytes():
            other.append((lang, key))
        if fonts._has_gaps(f):
            gappy.append(os.path.basename(f.path))
check(not other, f"a line whose outline has no gap is drawn as before, in every font ({other})")
check(all("Serif" in n for n in gappy), f"only Noto Serif has such gaps ({sorted(set(gappy))})")
ink, out = np.zeros((40, 40), np.uint8), np.zeros((40, 40), np.uint8)
ink[15:25, 10:30], out[12:28, 7:33] = 255, 255
whole = fonts._lacks(ink, out, 3)[0]
out[:15] = 0   # (none along the top)
check(whole == 0 and fonts._lacks(ink, out, 3)[0] >= 40, "a gap in an outline is seen")

check.done()
