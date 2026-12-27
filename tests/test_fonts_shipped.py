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
from PIL import Image, ImageDraw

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

check.done()
