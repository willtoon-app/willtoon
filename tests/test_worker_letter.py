# SPDX-License-Identifier: AGPL-3.0-only
"""Lettering (typeset + letter_h, CPU only) on made-up projects: dst ko, en (caps on / off), ja horizontal. Checks: every line
inside its balloon mask, whole words (ko / en), kinsoku (ja), fonts load and cover their language, per-line scale 0.7 / 1.5
/ 2.0 as in the Manga tab's size test, per-line font, unknown font key = the project's font, project size 1.3 > 1.0, `tr` and
the old `ko` key both read, label stripping, direction choice. No model, no real page. Run:
python tests/test_worker_letter.py"""
import importlib.util
import os
import random
import re
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

from transapp import langs  # noqa: E402
from transapp.worker import caption, fonts, letter_h, typeset as ts  # noqa: E402

check = Checker()
SRC = "あいうえおかきく"
HAS_V = importlib.util.find_spec("transapp.worker.letter_v") is not None
HAS_BREAK = importlib.util.find_spec("transapp.worker.cjk_break") is not None
print(f"   letter_v present: {HAS_V}; cjk_break present: {HAS_BREAK}")

# ---- fonts load and cover their language (every offered key of every target, the new languages too)
SAMPLES = {"ko": "안녕하세요! 정말 반가워요, 친구야?", "ja": "そんなこと、言われても困るよ！「待って」…ラーメン食べたい？",
           "en": "Hello, World! What's up? I'm 100% sure... (OK)",
           "es": "¡Hola! ¿Qué tal, señor? Mañana será otro día, corazón.",
           "pt": "Olá! Você está bem? Ação, coração, não, pão, irmã.",
           "de": "Grüß dich! Straße, Äpfel, Übung, größer, Mädchen.",
           "ru": "Привет! Как дела? Ёжик в тумане, съешь ещё этих мягких булок.",
           "zh-hans": "我饿了。你吃了吗？那我们一起吃饭吧！他说：“明天见。”",
           "zh-hant": "我餓了。你吃了嗎？那我們一起吃飯吧！他說：「明天見。」",
           # the six new targets: every letter their own alphabet adds to the Latin / Cyrillic base, in a made-up line
           "fr": "Bonjour ! Ça va ? Où est l'œuvre, s'il vous plaît ? Noël, déjà ? « Très bien. »",
           "id": "Halo! Apa kabar? Jangan khawatir, kita bertemu besok di Jakarta, ya.",
           "it": "Ciao! Come stai? Perché non vieni più? È così, però: città, più, qual è.",
           "pl": "Cześć! Jak się masz? Źle, że źdźbło łódki ń urągałoby źródłu: ą ć ę ł ń ó ś ź ż.",
           "uk": "Привіт! Як справи? Ґанок, їжак, єнот, м'ята, п'ять; ґ є і ї ’ — усе на місці.",
           "vi": "Chào bạn! Bạn khỏe không? Tôi ăn phở, uống cà phê, và đi Đà Nẵng: ạ ả ấ ầ ẩ ẫ ậ ắ ằ ẳ ẵ ặ."}
OLD_LANGS = ("en", "ja", "ko")   # the three languages of the base: their checks are exactly the base's
for lang, t in langs.TARGETS.items():
    for k in t.fonts:
        if not fonts.installed(k):
            if lang in OLD_LANGS:
                check(False, f"{lang} font {k}: its file is not on this machine")   # a shipped key is always there
            else:
                print(f"   ({lang} key {k}: its file is not on this machine, skipped)")
            continue
        f = fonts.font(k, 30, lang)
        if lang in OLD_LANGS:
            # the base check, unchanged: the key's OWN font draws the whole sample, no fallback, no skip
            check(f is not None and fonts.cover(SAMPLES[lang], k, lang) == SAMPLES[lang],
                  f"{lang} font {k} ({os.path.basename(fonts.font_file(k, lang)[0])}): loads, its own file draws every "
                  f"sample character ({fonts.missing(SAMPLES[lang], k, lang)!r} missing)")
            continue
        # a new target: a shipped key holds its sample itself; a face from this machine may borrow a covering font, so
        # a character it lacks is replaced for the line, never dropped or a box
        cov = fonts.cover(SAMPLES[lang], k, lang)
        kc = fonts.covering(SAMPLES[lang], k, lang)
        check(f is not None and fonts.missing(SAMPLES[lang], kc, lang) == "" and cov
              and (kc != k or fonts.missing(SAMPLES[lang], k, lang) == ""),
              f"{lang} font {k} ({os.path.basename(fonts.font_file(k, lang)[0])}): loads, every sample character drawn "
              f"(line lettered in {kc}" + (f", {fonts.missing(SAMPLES[lang], k, lang)!r} replaced)" if kc != k else ")"))
    check(langs.default_font(lang) in t.fonts and fonts.missing(SAMPLES[lang], langs.default_font(lang), lang) == "",
          f"{lang}: the default font ({langs.default_font(lang)}) holds every character of a made-up line")

# ---- a font that lacks a character of the line: the line goes to one that has them all (never a dropped letter)
RARE = "뷁 똠방각하"   # syllables outside the 2,350 of KS X 1001
if fonts.installed("hand"):
    check(fonts.missing("안녕하세요", "hand", "ko") == "" and fonts.covering("안녕하세요", "hand", "ko") == "hand",
          "hand (Gaegu) keeps a line it can draw")
    check(set(fonts.missing(RARE, "hand", "ko")) == {"뷁", "똠"}, f"hand lacks the rare syllables ({fonts.missing(RARE, 'hand', 'ko')!r})")
    k2 = fonts.covering(RARE, "hand", "ko", langs.TARGETS["ko"].fonts)
    check(k2 == fonts.FALLBACK["ko"] and fonts.missing(RARE, k2, "ko") == "" and fonts.cover(RARE, k2, "ko") == RARE,
          f"the line with rare syllables is lettered in {k2}, complete")
else:
    print("   (Gaegu not installed: fallback checks skipped)")
check(fonts.covering("abc", "no_such_font", "en") in langs.TARGETS["en"].fonts, "an unknown key falls back to an installed font")
check(fonts.css("en_comic_italic")[2] == "italic" and fonts.css("round")[2] == "normal" and len(fonts.css("nope")) == 3, "css: family, weight, style")
check(langs.default_font("ja") in langs.offered_fonts("ja") and all(fonts.installed(k) for k in langs.offered_fonts("ja")),
      f"default font = the first installed ({langs.default_font('ja')}, {langs.default_font('ko')}, {langs.default_font('en')})")

# ---- labels stripped in every language
for raw, want in (("[sfx] 쾅", "쾅"), ("【キャプション】そして朝", "そして朝"), ("Caption: and then morning", "and then morning"),
                  ("<narration>Later.</narration>", "Later."), ("［效果］x", "［效果］x"), ("(효과음) 쿵", "쿵"), ("セリフ：はい", "はい")):
    check(ts.strip_tag(raw) == want, f"strip_tag {raw!r} -> {ts.strip_tag(raw)!r}")

# ---- capture what typeset letters (the fit of every drawn unit, in unit order; on the page itself: a smaller line is
# also tried on a cut-out, for the place it has at 100 %)
captured = []
_orig_draw = letter_h.draw


def _rec(d, fit, x0, y0, *a, **kw):
    if d.im.size == page_size[0]:
        captured.append((fit, x0, y0))
    return _orig_draw(d, fit, x0, y0, *a, **kw)


letter_h.draw = _rec
page_size = [None]


def run(job):
    captured.clear()
    page_size[0] = Image.open(os.path.join(job, "clean", "001.png")).size
    ts.typeset(job, [])
    return pagekit.read_fit(job), list(captured)


def letters_inside(job, page, uid_modes):
    """Every new letter pixel (out vs clean) lies inside a balloon (2 px of anti-aliasing allowed) for units lettered fit /
    loose / small; -> (ok, stray pixel count)."""
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    new = np.abs(out - clean).sum(axis=2) > 60
    allowed = np.zeros(new.shape, bool)
    for uid, m in page.balloon_masks.items():
        if uid_modes.get(uid) in ("fit", "loose", "small"):
            allowed |= m
        else:
            allowed |= np.ones(new.shape, bool)
    from transapp.worker.common import dilate
    stray = int((new & ~dilate(allowed, 2)).sum())
    return stray == 0, stray, int(new.sum())


def words_whole(text, lines):
    return " ".join(lines) == " ".join(text.split())


# =========================================================================== text outside balloons stays in its panel
def new_pixels(job):
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
    clean = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("RGB")).astype(int)
    return np.abs(out - clean).sum(axis=2) > 60


job = pagekit.new_job("letter_panel", {"src": "ja", "dst": "ko", "font": "round"})
page = pagekit.six_balloons(rx=120)       # narrower balloons: art between the balloon and the panel's right edge
PANEL = [520, 20, 990, 440]               # the top right panel; its balloon is unit 2
page.panels = [[10, 20, 500, 440], PANEL, [10, 460, 990, 1380]]
col = page.caption([930, 40, 975, 420])   # a narration column at the panel's right edge (as vertical Japanese sits)
page.write(job)
pagekit.write_trans(job, {**{i: {"src": SRC, "tr": "안녕 반가워"} for i in range(1, 7)},
                          col: {"src": "一日平均睡眠時間八時間", "tr": "하루 평균 수면 시간 8시간"}})
fit, cap = run(job)
new = new_pixels(job)
new[page.balloon_masks[2]] = False         # the balloon's own lettering
band = new[:450, 505:]                    # right of the gutter: the left panel's balloon is not looked at
ys, xs = np.nonzero(band)
xs = xs + 505
check(len(xs) > 200 and xs.max() < PANEL[2] and xs.min() > PANEL[0] and ys.max() < PANEL[3] and ys.min() > PANEL[1],
      f"ko: a narration column at a panel's edge, lettered in lines, stays inside the panel (x {xs.min()}–{xs.max()}, panel {PANEL[0]}–{PANEL[2]})")
check(fit[col]["mode"] in ("fit", "loose", "small") and fit[col]["size"] >= 14, f"… readable ({fit[col]['size']} px, {fit[col]['mode']})")
page.panels = []
page.write(job)
fit, cap = run(job)
check(fit[col]["size"] >= 14, "no panel found around the piece: lettered as before (the page is the limit)")

# =========================================================================== a hyphenated word may break after its hyphen
for said, whole in (("그만해!💢", ["그만해!", "💢"]), ("GOOD NIGHT…💤💤", ["GOOD", "NIGHT…", "💤💤"]), ("(💢) 💦 NO♥", ["(💢)", "💦", "NO♥"])):
    tk = [t.replace(letter_h.GLUE, "") for t in letter_h.tokens_of(said, "ko")[0]]
    check(tk == whole, f"a picture sign close behind a word may go on the next line, two stay together ({tk})")
for said, whole in (("もうやめてよ！💢", ["！", "💢"]), ("すごい💦💦ね", ["い", "💦💦ね"]), ("（💢）", ["（💢）"])):
    tk = letter_h.tokens_of(said, "ja")[0]
    check("".join(tk) == said and (tk == whole or any(a.endswith(whole[0]) and b == whole[1] for a, b in zip(tk, tk[1:]))), f"a Japanese line may break there too ({tk})")
_f = [letter_h.fit(t, np.ones((90, 60), bool), "ja_antique", "ja", 40) for t in ("やめてよ", "やめてよ💢")]
check(_f[0]["size"] == _f[1]["size"] and _f[1]["lines"][-1] == "💢", f"... and its word keeps its size ({[(f['size'], f['lines']) for f in _f]})")
_f = [letter_h.fit(t, np.ones((90, 100), bool), langs.default_font("ko", shipped_only=True), "ko", 40) for t in ("도착했어요.", "도착했어요.💦😊")]
check(_f[0]["size"] == _f[1]["size"] and _f[1]["lines"][-1] == "💦😊", f"... so the word keeps its size in a narrow place ({[(f['size'], f['lines']) for f in _f]})")
tk, _j = letter_h.tokens_of("DING-DONG went the well-known bell, W-wait, a U-2!", "en")
check([t.lstrip(letter_h.GLUE) for t in tk] == ["DING-", "DONG", "went", "the", "well-", "known", "bell,", "W-wait,", "a U-2!"]
      and [t.startswith(letter_h.GLUE) for t in tk] == [False, True, False, False, False, True, False, False, False],
      "en: a hyphenated word gives a break after the hyphen; a stutter and U-2 stay whole ('a' held to the next word; "
      "'the well-known' is longer than HOLD_MAX)")
# marks written with a space before them (French): never at a line's start, « never at a line's end, however long the word and also where nothing else is held
for said, whole in (("Extraordinairement ! Tu viens ?", ["Extraordinairement !", "Tu", "viens ?"]), ("Il dit : « Oui ; demain » ?!", ["Il", "dit :", "« Oui ;", "demain » ?!"]),
                    ("OUI !💢", ["OUI !", "💢"]), ("Rien ... encore", ["Rien", "...", "encore"]), ("! ! !", ["!", "!", "!"])):
    for hold in (True, False):
        tk = [t.lstrip(letter_h.GLUE) for t in letter_h.tokens_of(said, "fr", hold=hold)[0]]
        check(tk == whole, f"fr: a mark stays with its word ({tk})")
tk = letter_h.tokens_of("Quel gouvernement !", "fr", "box")[0]
check(tk == ["Quel", "gouver", letter_h.SOFT + "nement !"], f"fr: a long word with its mark can still be broken in a narrow box ({tk})")
for w in range(60, 400, 20):
    ff = letter_h.fit("Quel beau bateau ! Tu viens ? Alors : « En avant ! »", np.ones((300, w), bool), "en_comic", "fr", 30)
    check(ff is None or not any(x[0] in "!?:;»" or x[-1] == "«" for x in ff["lines"]), f"fr, {w} px wide: no line begins with a mark ({ff and ff['lines']})")
# a dash between spaces ends a line, never begins one; behind a finished sentence it may open what the next one says; Korean is left as it is
for lang, said, whole in (("ru", "Мой кот — рыжий", ["Мой", "кот —", "рыжий"]), ("en", "My cat – the red one", ["My", "cat –", "the red", "one"]),
                          ("fr", "— Du thé ? — Non !", ["—", "Du", "thé ?", "—", "Non !"]), ("ru", "Чаю! — сказал повар.", ["Чаю! —", "сказал", "повар."]),
                          ("pt", "Um bolo , dois pães ) e mel .", ["Um", "bolo ,", "dois", "pães )", "e", "mel ."]), ("ko", "내 고양이 — 빨간색", ["내", "고양이", "—", "빨간색"])):
    tk = letter_h.tokens_of(said, lang)[0]
    check(tk == whole, f"{lang}: no line begins with a dash or a mark that closes ({tk})")
for w in range(60, 400, 20):
    ff = letter_h.fit("Моя тётя — лучший пекарь города", np.ones((300, w), bool), "en_comic", "ru", 30)
    check(ff is None or not any(x[0] == "—" for x in ff["lines"]), f"ru, {w} px wide: no line begins with the dash ({ff and ff['lines']})")
# ... but not at any price: in a narrow balloon, one word a line, the dash may stand alone or begin one rather than make the letters more than a tenth smaller
def dashed():
    for w, free in ((58, True), (300, False)):
        room = np.ones((230, w), bool)
        was, now = (ts.letter_h.fit(s, room, "en_comic", "es", 17) for s in ("El pan duerme silencio", "El pan duerme — silencio"))
        first = any(x[0] == "—" for x in now["lines"][1:])
        check(first == free and now["size"] >= 0.9 * was["size"], f"es, {w} px wide: the dash {'is free, the letters keep their size' if free else 'stays with its word'} ({was['size']} -> {now['size']}, {now['lines']})")


dashed()
# the rows a model chose for a line: the same rule, and Japanese and Chinese by their own; letters stacked one a row stay
for lang, said, rows, whole in (
        ("fr", "DU PAIN FRAIS !", ["DU PAIN", "FRAIS", "!"], ["DU PAIN", "FRAIS !"]), ("en", "FRESH BREAD!", ["FRESH", "BREAD", "!"], ["FRESH", "BREAD!"]),
        ("ru", "Хлеб — свежий", ["Хлеб", "— свежий"], ["Хлеб —", "свежий"]), ("ko", "갓 구운 빵!", ["갓 구운 빵", "!"], ["갓 구운 빵!"]),
        ("ko", "빵 — 오늘만", ["빵집", "— 오늘만"], ["빵집", "— 오늘만"]), ("zh-hans", "今天有热面包，明天没有！！", ["今天有热面包", "，明天没有", "！！"], ["今天有热面包，", "明天没有！！"]),
        ("ja", "焼きたてのパン、あります", ["焼きたてのパン", "、あります"], ["焼きたてのパン、", "あります"]), ("en", "BUN!", ["B", "U", "N", "!"], ["B", "U", "N", "!"]),
        ("en", "FRESH BREAD", ["FRESH", "BREAD"], ["FRESH", "BREAD"]), ("en", "!!! ???", ["!!!", "???"], ["!!!", "???"])):
    got = letter_h.rows_kept(rows, said, lang)
    check(got == whole, f"{lang}: a chosen row never begins with such a mark ({rows} -> {got})")
narrow = np.ones((200, 100), bool)
fh = letter_h.fit("DING-DONG", narrow, "en_comic", "en", 26, phases=((False, 26),))
fw = letter_h.fit("DINGADONG", narrow, "en_comic", "en", 26, phases=((False, 26),))
check(fh is not None and fh["lines"] == ["DING-", "DONG"] and fw is None, f"en: DING-DONG in a narrow balloon breaks after the hyphen ({fh and fh['lines']}); a word without one is never broken")
fl = letter_h.fit("DING-DONG", np.ones((200, 400), bool), "en_comic", "en", 26)

# the row counts that cannot hold the text are left out before they are tried (_least_rows): the same setting, sooner
rnd, bad, many = random.Random(429), [], 0
SOME = {"en": "I it the of you Together AWAY! don't W-wait twenty-five Tonight, To Yes... AVATAR Ta. fifty".split(),
        "ko": "그래 어서 와요! 정말? 같이 가자. 아니야... 오늘은 비가 온다 12시".split(), "ja": list("これは本ですか？ピカッ！カタカナ、東京へ行くよ…"),
        "ru": "Да нет Почему? Тогда Идём Ты".split(), "de": "Donaudampfschifffahrt ja Straßenbahn Wir gehen! Tür".split()}
least_rows = letter_h._least_rows
for i in range(60):
    lang = rnd.choice(list(SOME))
    t = ("" if lang == "ja" else " ").join(rnd.choice(SOME[lang]) for _ in range(rnd.choice((1, 2, 4, 8, 16, 30))))
    if rnd.random() < 0.2:
        t = t.replace(" ", "\n", 1)
    h, w = rnd.randrange(40, 300), rnd.randrange(30, 300)
    yy, xx = np.mgrid[0:h, 0:w]
    room = (np.ones((h, w), bool), ((yy - h / 2) / (h / 2)) ** 2 + ((xx - w / 2) / (w / 2)) ** 2 <= 1, xx > w * 0.3 * np.abs(np.sin(yy / 40.0 + i)))[i % 3]
    kw = dict(phases=rnd.choice((None, ((False, 14), (False, 9), (True, 9)))), hyph=rnd.random() < 0.5, rows=rnd.choice((None, 2, 5)))
    size, key = rnd.choice((20, 36)), lang if lang in ("ko", "ja") else "en"
    got = letter_h.fit(t, room, key, lang, size, 9, **kw)
    letter_h._least_rows = lambda *a: 1
    plain = letter_h.fit(t, room, key, lang, size, 9, **kw)
    letter_h._least_rows = least_rows
    many += bool(got)
    if repr(got) != repr(plain):
        bad.append((lang, len(t), h, w))
check(not bad and many > 30, f"60 texts are set as when every number of rows is tried ({many} fit, differ: {bad})")
tight = letter_h.fit("YI-YI-YI-YI-YI-YI-YI-YI!", np.ones((30, 251), bool), "en_comic", "en", 24, 9)
check(tight and tight["size"] == 24, f"a stutter that just fits keeps its size: letters stand closer after a hyphen ({tight and tight['size']})")
t0 = time.perf_counter()
long_fit = letter_h.fit("word of it " * 180, np.ones((900, 700), bool), "en", "en", 48, 9, phases=((False, 9), (True, 9)))
took = time.perf_counter() - t0
check(long_fit and took < 20, f"a line of 2,000 letters is set in seconds, not minutes ({took:.1f} s)")
check(fl["lines"] == ["DING-DONG"], "en: with room the hyphenated word stays on one line, without a space")
check(letter_h.tokens_of("민수-씨 안녕", "ko")[0] == ["민수-", letter_h.GLUE + "씨", "안녕"] or letter_h.tokens_of("민수-씨 안녕", "ko")[0] == ["민수-씨", "안녕"],
      "ko: tokens stay words")

# =========================================================================== dst = ko (from ja)
short_ko = "안녕 반가워"
long_ko = "이건 꽤 긴 문장이라서 큰 글씨로는 말풍선 안에 다 들어가지 않을 수도 있어요 정말로요"
job = pagekit.new_job("letter_ko", {"src": "ja", "dst": "ko", "font": "round"})
page = pagekit.six_balloons()
page.write(job)
scale = {1: None, 2: None, 3: 0.7, 4: 1.5, 5: 2.0, 6: None}
text = {1: short_ko, 2: short_ko, 3: short_ko, 4: short_ko, 5: long_ko, 6: long_ko}
pagekit.write_trans(job, {i: {"src": SRC, "tr": text[i], "keep": False, **({"scale": scale[i]} if scale[i] else {})} for i in range(1, 7)})
fit, cap = run(job)
print("   ko sizes:", {k: (v["size"], v["mode"], v.get("scale")) for k, v in fit.items()})
auto = fit[1]["size"]
check(fit[2]["size"] == auto, f"ko: auto lines get the same size ({auto} px)")
check(abs(fit[3]["size"] - 0.7 * auto) <= 2, f"ko: 70 % -> {fit[3]['size']} px (~ {0.7 * auto:.0f})")
check(fit[4]["size"] >= 1.3 * auto, f"ko: 150 % on a short line -> {fit[4]['size']} px (>= 1.3 x auto)")
check(not fit[5].get("overflow") and fit[5]["size"] >= fit[6]["size"] and fit[5]["mode"] in ("fit", "loose"),
      f"ko: 200 % on a long line: {fit[5]['size']} px, {fit[5]['mode']}, not smaller than auto ({fit[6]['size']} px)")
check(all(v["dir"] == "h" for v in fit.values()), "ko: every line horizontal (dir h in the fit report)")
check(all(words_whole(text[i + 1], c[0]["lines"]) for i, c in enumerate(cap)), "ko: words whole: " +
      " | ".join("/".join(c[0]["lines"]) for c in cap[4:6]))
ok, stray, tot = letters_inside(job, page, {k: v["mode"] for k, v in fit.items()})
check(ok and tot > 1000, f"ko: every letter inside its balloon ({tot} letter pixels, {stray} outside)")
check(fit[3].get("scale") == 0.7 and fit[4].get("scale") == 1.5 and "scale" not in fit[1], "ko: the fit report carries the scale")

# a line too long even at auto: 200 % behaves exactly like auto
pagekit.write_trans(job, {**{i: {"src": SRC, "tr": "짧게"} for i in range(1, 7)},
                          5: {"src": SRC, "tr": long_ko * 3, "scale": 2.0}, 6: {"src": SRC, "tr": long_ko * 3}})
fit2, _ = run(job)
check((fit2[5]["size"], fit2[5]["mode"]) == (fit2[6]["size"], fit2[6]["mode"]),
      f"ko: too long even at auto: 200 % = auto ({fit2[5]['size']} px {fit2[5]['mode']} / {fit2[6]['size']} px {fit2[6]['mode']})")

# per-line font, unknown key, the old `ko` key, `tr` wins over `ko`
fonts_ = {1: None, 2: "heavy", 3: "soft", 4: "nope", 5: "en_comic", 6: None}
units = {i: {"src": SRC, "tr": short_ko, **({"font": fonts_[i]} if fonts_[i] else {})} for i in range(1, 7)}
units[6] = {"src": SRC, "ko": short_ko}   # a project copied from the Manga tab
pagekit.write_trans(job, units)
fit3, cap3 = run(job)
check("font" not in fit3[1] and fit3[2].get("font") == "heavy" and fit3[3].get("font") == "soft",
      "ko: the fit report names the line's font (none for the project's)")
check("font" not in fit3[4] and "font" not in fit3[5], "ko: an unknown key and another language's key fall back to the project's font")
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L"))
ink = {}
for i in range(6):
    cx, cy = 250 + 500 * (i % 2), 230 + 460 * (i // 2)
    ink[i + 1] = int((out[cy - 150:cy + 150, cx - 150:cx + 150] < 128).sum())
print("   ko ink per balloon:", ink)
check(ink[2] > ink[1] > ink[3] > 0, f"ko: very bold > round > thin ({ink[2]} > {ink[1]} > {ink[3]} dark pixels)")
check(abs(ink[4] - ink[1]) <= ink[1] * 0.02 and abs(ink[5] - ink[1]) <= ink[1] * 0.02, "ko: the fallback keys look like the project's font")
check(6 in fit3 and abs(ink[6] - ink[1]) <= ink[1] * 0.02, "ko: the old `ko` key is lettered like `tr`")
pagekit.write_trans(job, {i: {"src": SRC, "tr": short_ko, "ko": "다른 글"} for i in range(1, 7)})
_, cap4 = run(job)
check(all(c[0]["lines"] == ["안녕 반가워"] for c in cap4), "ko: `tr` wins over the old `ko` key")

# project size 1.3 vs 1.0
pagekit.write_trans(job, {i: {"src": SRC, "tr": short_ko} for i in range(1, 7)})
fa, _ = run(job)
pagekit.set_options(job, {"src": "ja", "dst": "ko", "font": "round", "size": 1.3})
fb, _ = run(job)
pagekit.set_options(job, {"src": "ja", "dst": "ko", "font": "round", "size": 0.7})
fc, _ = run(job)
print(f"   ko project size 1.0 / 1.3 / 0.7: {fa[1]['size']} / {fb[1]['size']} / {fc[1]['size']} px")
check(fb[1]["size"] >= 1.2 * fa[1]["size"] and fb[1]["mode"] == "fit", f"ko: project size 1.3 -> {fb[1]['size']} px vs {fa[1]['size']} px")
check(abs(fc[1]["size"] - 0.7 * fa[1]["size"]) <= 2, f"ko: project size 0.7 -> {fc[1]['size']} px")
check(fb[1].get("target") and fb[1]["target"] == round(fa[1]["target"] * 1.3), "ko: the fit report's target is the scaled one")

# =========================================================================== dst = en (caps off / on)
short_en = "Hi there!"
long_en = "This is quite a long sentence, so it may not fit inside the balloon at a big size at all, really."
text_en = {1: short_en, 2: short_en, 3: short_en, 4: short_en, 5: long_en, 6: long_en}
for caps in (False, True):
    job = pagekit.new_job("letter_en", {"src": "ja", "dst": "en", "font": "en_comic", "caps": caps})
    page = pagekit.six_balloons()
    page.write(job)
    pagekit.write_trans(job, {i: {"src": SRC, "tr": text_en[i], **({"scale": scale[i]} if scale[i] else {})} for i in range(1, 7)})
    fit, cap = run(job)
    tag = f"en caps {'on' if caps else 'off'}"
    print(f"   {tag} sizes:", {k: (v["size"], v["mode"]) for k, v in fit.items()}, "| long:", " / ".join(cap[5][0]["lines"]))
    auto = fit[1]["size"]
    check(fit[2]["size"] == auto and abs(fit[3]["size"] - 0.7 * auto) <= 2 and fit[4]["size"] >= 1.3 * auto,
          f"{tag}: auto {auto}, 70 % {fit[3]['size']}, 150 % {fit[4]['size']} px")
    check(not fit[5].get("overflow") and fit[5]["size"] >= fit[6]["size"], f"{tag}: 200 % long line {fit[5]['size']} px {fit[5]['mode']}")
    want = {i: (text_en[i].upper() if caps else text_en[i]) for i in text_en}
    check(all(words_whole(want[i + 1], c[0]["lines"]) for i, c in enumerate(cap)), f"{tag}: words whole, text as wanted")
    check(caps == all(c[0]["lines"][0].isupper() for c in cap), f"{tag}: capitals only when the project asks")
    ok, stray, tot = letters_inside(job, page, {k: v["mode"] for k, v in fit.items()})
    check(ok and tot > 1000, f"{tag}: every letter inside its balloon ({tot} letter pixels, {stray} outside)")
    check("font" not in fit[1], f"{tag}: project font en_comic is not reported per line")
    check(all(v["dir"] == "h" for v in fit.values()), f"{tag}: horizontal")
# en project with no font option: the target's first font
job = pagekit.new_job("letter_en_nofont", {"src": "ko", "dst": "en"})
p = pagekit.six_balloons(src="ko", src_text="안녕하세요 반가워요")
p.write(job)
pagekit.write_trans(job, {1: {"tr": "Hello", "font": "en_heavy"}, 2: {"tr": "Hello"}, 3: {"tr": "Hello", "font": "round"}})
fit, _ = run(job)
check(fit[1].get("font") == "en_heavy" and "font" not in fit[2] and "font" not in fit[3],
      "en: no project font -> the target's first; a Korean key on an English line -> the project's")

# =========================================================================== dst = ja, horizontal (from ko)
ja_long = "そんなこと、言われても困るよ！「ちょっと待って」って言ったでしょ？ぜったいにゆるさないからね…っ"
ja_short = "ありがとう！"
job = pagekit.new_job("letter_ja_h", {"src": "ko", "dst": "ja", "direction": "horizontal"})
page = pagekit.six_balloons(src="ko", src_text="안녕하세요 반가워요")
page.write(job)
tx = {1: ja_short, 2: ja_short, 3: ja_long, 4: ja_long, 5: ja_long, 6: ja_short}
pagekit.write_trans(job, {1: {"tr": tx[1]}, 2: {"tr": tx[2], "font": "ja_mincho"}, 3: {"tr": tx[3]}, 4: {"tr": tx[4], "scale": 0.7},
                          5: {"tr": tx[5], "font": "ja_heavy"}, 6: {"tr": tx[6], "dir": "h"}})
fit, cap = run(job)
print("   ja-h sizes:", {k: (v["size"], v["mode"], v["lines"]) for k, v in fit.items()})
print("   ja-h long lines:", " | ".join(cap[2][0]["lines"]))
check(all(v["dir"] == "h" for v in fit.values()), "ja horizontal (project direction): every line horizontal")
check(all("".join(c[0]["lines"]) == tx[i + 1].replace(" ", "") for i, c in enumerate(cap)), "ja: lines joined without spaces give the text back")
bad = [ln for c in cap for ln in c[0]["lines"] if ln[0] in letter_h.NO_START or ln[-1] in letter_h.NO_END]
check(not bad and max(len(c[0]["lines"]) for c in cap) >= 3, f"ja: kinsoku kept on multi-line text (bad lines: {bad})")
ok, stray, tot = letters_inside(job, page, {k: v["mode"] for k, v in fit.items()})
check(ok and tot > 1000, f"ja: every letter inside its balloon ({tot} letter pixels, {stray} outside)")
check(fit[2].get("font") == "ja_mincho" and fit[5].get("font") == "ja_heavy" and "font" not in fit[1], "ja: per-line fonts reported")
check(fit[4]["size"] < fit[3]["size"], f"ja: 70 % line smaller ({fit[4]['size']} < {fit[3]['size']} px)")

# a name in Latin letters inside a Japanese or Chinese line keeps its space on a line, and breaks only there
for lang, key in (("zh-hans", "zhs_round"), ("zh-hant", "zht_round"), ("ja", "ja_gothic")):
    for text, w, h, want in (("Anna Lee！", 400, 80, ["Anna Lee！"]), ("Anna Lee！", 120, 200, ["Anna", "Lee！"]), ("Zoë's Vânh", 400, 80, ["Zoë's Vânh"]),
                             ("Zoë's Vânh", 130, 200, ["Zoë's", "Vânh"])):
        f = letter_h.fit(text, np.ones((h, w), bool), key, lang, 48)
        check(f and f["lines"] == want, f"{lang} {text!r} in {w} x {h}: {f and f['lines']}")
pc = type("P", (), {"dst": "zh-hans"})()
words, joiner = caption._words(pc, "来自 Anna Lee")
check(joiner == "" and "".join(words) == "来自Anna Lee" and caption.even_lines(["Anna ", "Lee"], 2, "", len) == ["Anna", "Lee"], f"a caption keeps the space, no row ends with it: {words}")

# fallback chunker on its own (whatever cjk_break does)
ch = letter_h._cjk_fallback("「えっ、ほんと？」ＯＫだよー　OK!")
check("".join(ch).replace(" ", "") == "「えっ、ほんと？」ＯＫだよーOK!" and not any(c[0] in letter_h.NO_START for c in ch[1:] if c.strip())
      and not any(c[-1] in letter_h.NO_END for c in ch), f"cjk fallback chunks: {ch}")
check("ＯＫ" in ch and "OK!" in ch, "cjk fallback: a Latin run stays one chunk")

# a short Japanese line breaks between its words before inside them, and inside a word only for clearly bigger letters
if HAS_BREAK:
    narrow, flat = np.ones((200, 60), bool), np.ones((40, 100), bool)
    f_n = letter_h.fit("ネコです！", narrow, langs.default_font("ja"), "ja", 40)
    f_f = letter_h.fit("ピカン！", flat, langs.default_font("ja"), "ja", 40)
    check(f_n and f_n["lines"] == ["ネコ", "です！"], f"ja: a narrow box breaks between words ({f_n and f_n['lines']})")
    check(f_f and f_f["lines"] == ["ピカン！"], f"ja: a low box keeps a short word whole ({f_f and (f_f['lines'], f_f['size'])})")

# =========================================================================== direction choice
U_wide, U_tall = {"bbox": [0, 0, 400, 100]}, {"bbox": [0, 0, 100, 300]}
check(ts.pick_direction(U_tall, {}, {}, "ko") == ("h", False) and ts.pick_direction(U_tall, {"dir": "v"}, {"direction": "vertical"}, "en") == ("h", False),
      "ko / en: always horizontal")
check(ts.pick_direction(U_tall, {}, {"direction": "auto"}, "ja") == ("v", True) and ts.pick_direction(U_wide, {}, {}, "ja") == ("h", True),
      "ja auto: tall box vertical, box wider than 1.6 x its height horizontal")
check(ts.pick_direction(U_tall, {"dir": "h"}, {"direction": "vertical"}, "ja") == ("h", False)
      and ts.pick_direction(U_wide, {}, {"direction": "vertical"}, "ja") == ("v", False), "ja: line dir > project direction > auto")
job = pagekit.new_job("letter_ja_auto", {"src": "ko", "dst": "ja"})
page = pagekit.six_balloons(src="ko", src_text="안녕하세요 반가워요", rx=140, ry=200)   # clearly taller than wide
page.write(job)
pagekit.write_trans(job, {i: {"tr": ja_short} for i in range(1, 7)})
fit, _ = run(job)
if HAS_V:
    print("   ja auto with letter_v:", {k: (v["size"], v["mode"], v["dir"]) for k, v in fit.items()})
    check(all(v["dir"] == "v" for v in fit.values()), "ja auto with letter_v: tall balloons lettered vertically")
    ok, stray, tot = letters_inside(job, page, {k: v["mode"] for k, v in fit.items()})
    check(ok and tot > 1000, f"ja vertical: every letter inside its balloon ({tot} letter pixels, {stray} outside)")
# without letter_v (simulated): horizontal, marked dir_fallback
_orig_lm = ts.letter_module
ts.letter_module = lambda d: (letter_h, d == "v")
fit, _ = run(job)
ts.letter_module = _orig_lm
check(all(v["dir"] == "h" and v.get("dir_fallback") for v in fit.values()), "ja auto without letter_v: horizontal, marked dir_fallback")
# a wide balloon goes horizontal by the auto rule; a line's dir "h" wins
job = pagekit.new_job("letter_ja_wide", {"src": "en", "dst": "ja"})
page = pagekit.Page(1000, 600, "en")
for i in range(6):
    page.balloon(250 + 500 * (i % 2), 100 + 200 * (i // 2), 220, 34, src="HELLO THERE", vertical=False)
page.write(job)
pagekit.write_trans(job, {i: {"tr": ja_short, **({"dir": "v"} if i == 6 else {})} for i in range(1, 7)})
fit, _ = run(job)
check(all(fit[i]["dir"] == "h" for i in range(1, 6)), f"ja auto: balloons too flat for columns lettered horizontally {fit}")
# the project's rule for balloons: columns only in a balloon taller than wide whose columns hold MIN_CELLS letters; lines
# in a wide oval (however tall), a chat-app bubble, and (a source written in lines) a balloon only a little taller than wide
def ellipse(w, h):
    m = np.zeros((h, w), bool)
    yy, xx = np.ogrid[:h, :w]
    m[((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2 <= 1] = True
    return m


oval, tall, roundish = ellipse(400, 200), ellipse(200, 400), ellipse(220, 250)
chat = np.zeros((120, 400), bool)
chat[5:115, 5:395] = True
check(ts.balloon_dir(oval, oval, 30) == "h" and ts.balloon_dir(tall, tall, 30) == "v" and ts.balloon_dir(tall, tall, 100) == "h"
      and ts.balloon_dir(chat, chat, 20) == "h",
      "balloon_dir: a wide oval: horizontal; a tall oval: vertical, unless its columns hold under 4 letters; a chat bubble: horizontal")
check(ts.balloon_dir(roundish, roundish, 30) == "v" and ts.balloon_dir(roundish, roundish, 30, True) == "h"
      and ts.balloon_dir(tall, tall, 30, True) == "v",
      "balloon_dir: a balloon a little taller than wide keeps columns on a page written in columns, lines on a page written "
      "in lines; a clearly tall one keeps columns on both")
# columns a letterer would not set: words broken across columns, or several columns of under 4 letters each
check(ts.poor_columns({"dir": "v", "cols": [{"cells": list("ab")}, {"cells": list("cd")}, {"cells": list("e")}]})
      and ts.poor_columns({"dir": "v", "fine": True, "cols": [{"cells": list("abcde")}, {"cells": list("fg")}]})
      and not ts.poor_columns({"dir": "v", "cols": [{"cells": list("abc")}]})
      and not ts.poor_columns({"dir": "v", "cols": [{"cells": list("abcde")}, {"cells": list("fg")}]})
      and not ts.poor_columns({"dir": "h", "lines": ["ab", "cd"]}), "poor_columns: split words / short columns only")
if HAS_V:
    check(fit[6]["dir"] == "v" or fit[6]["mode"] != "below", f"ja: a line's dir v is kept ({fit[6]})")

# columns are the rule for ja balloons, but lines win when the columns' letters are under DIR_RATIO x the lines' size
if HAS_V:
    job = pagekit.new_job("letter_ja_ratio", {"src": "ko", "dst": "ja"})
    page = pagekit.six_balloons(src="ko", src_text="안녕하세요 반가워요", rx=140, ry=200)
    page.write(job)
    pagekit.write_trans(job, {i: {"tr": ja_short} for i in range(1, 7)})
    fit_r, _ = run(job)
    saved = ts.DIR_RATIO
    ts.DIR_RATIO = 1.5   # any column fit counts as "much smaller": every rule-led balloon switches to lines
    pagekit.write_trans(job, {i: {"tr": ja_short, **({"dir": "v"} if i == 1 else {})} for i in range(1, 7)})
    fit_s, _ = run(job)
    ts.DIR_RATIO = saved
    check(all(v["dir"] == "v" for v in fit_r.values()) and fit_s[1]["dir"] == "v"
          and all(fit_s[i]["dir"] == "h" and "mixed_dir" in (fit_s[i].get("faults") or []) for i in range(2, 7)),
          f"ja: columns kept at DIR_RATIO {saved}; columns much smaller than lines -> lines, flagged mixed_dir "
          f"({[(v['dir'], v['size']) for v in fit_s.values()]})")

# the same page of balloons a little taller than wide: a page written in columns keeps its columns, a page written in
# lines is lettered in lines throughout (no columns of a few letters next to lines on one page)
if HAS_V:
    ja_mid = "そんなこと言われても困るよ！"
    dirs = {}
    for s in ("ja", "ko"):
        job = pagekit.new_job("letter_ja_lean_" + s, {"src": s, "dst": "ja"})
        page = pagekit.six_balloons(src=s, src_text="あいうえおかきく" if s == "ja" else "안녕하세요 반가워요")
        page.write(job)
        pagekit.write_trans(job, {i: {"tr": ja_mid} for i in range(1, 7)})
        fit_l, _ = run(job)
        dirs[s] = [v["dir"] for v in fit_l.values()]
        if s == "ja":
            ok, stray, tot = letters_inside(job, page, {k: v["mode"] for k, v in fit_l.items()})
            check(ok and all(v["mode"] == "fit" for v in fit_l.values()), f"ja columns: inside, at the normal size ({stray} outside)")
    check(dirs["ja"] == ["v"] * 6 and dirs["ko"] == ["h"] * 6, f"ja auto: columns on a page written in columns, lines on a page "
          f"written in lines ({dirs})")

# a title on a drawn prop (a yellow board on white paper, hardly bigger than the old title) with a long translation: the
# letters stay on the board (smaller), never past its edge onto the paper around it (they had: mode loose, 13 px, about 700 px outside)
job = pagekit.new_job("letter_prop", {"src": "ko", "dst": "ja"})
page = pagekit.Page(1000, 1000, "ko")
for i in range(6):   # balloons for the project's normal size
    page.balloon(150 + 350 * (i % 3), 150 + 300 * (i // 3), 120, 90, src="안녕하세요", vertical=False)
page.dr.rectangle([392, 727, 548, 793], fill=(250, 220, 120))
uid = page.caption([400, 735, 540, 785], src="우리 집 이야기", vertical=False)
page.write(job)
pagekit.write_trans(job, {**{i: {"tr": "はい"} for i in range(1, 7)}, uid: {"tr": ("わたしたちの家のとても長いお話をしよう" * 4)[:70]}})
fit_p, _ = run(job)
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L")).astype(int)
was = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L")).astype(int)
new = np.abs(out - was) > 60
board = np.zeros(new.shape, bool)
board[727:794, 392:549] = True
check(new[700:820, 360:580].sum() > 100 and not (new[700:820, 360:580] & ~board[700:820, 360:580]).any(),
      f"a title on a drawn board stays on the board ({fit_p[uid]['mode']}, {fit_p[uid]['size']} px, "
      f"{int((new[700:820, 360:580] & ~board[700:820, 360:580]).sum())} px outside)")

# a short piece outside balloons boxed in by other text, at the right end of a wide panel (a whole row of the page taken as
# one panel), with a long translation: its letters stay near the piece, never at the far side of the panel
job = pagekit.new_job("letter_near", {"src": "en", "dst": "en"})
page = pagekit.Page(1000, 1000, "en")
for i in range(6):
    page.balloon(150 + 350 * (i % 3), 560 + 220 * (i // 3), 120, 80, src="HELLO THERE", vertical=False)
page.panels = [[10, 10, 990, 420]]
near = page.caption([880, 300, 920, 330], src="EH!", vertical=False)
others = [page.caption(b, src="AH", vertical=False) for b in ([815, 290, 872, 340], [928, 290, 985, 340],
                                                               [865, 245, 935, 293], [865, 337, 935, 385])]
page.write(job)
pagekit.write_trans(job, {**{i: {"tr": "HI"} for i in range(1, 7)}, **{o: {"tr": "AH"} for o in others},
                          near: {"tr": "WAIT, THIS CANNOT BE HAPPENING TO ALL OF US RIGHT NOW!"}})
fit_n, _ = run(job)
new = new_pixels(job)[:430]
xs = np.nonzero(new)[1]
check(len(xs) > 50 and xs.min() >= 600, f"a boxed-in piece at a wide panel's end is lettered near it ({fit_n[near]['mode']}, "
      f"letters from x {xs.min() if len(xs) else None}; piece at 880)")

# a caption outside balloons whose box measures big (several signs taken as one piece) is lettered near the size of its
# source letters, not at the size its box suggests
job = pagekit.new_job("letter_cap", {"src": "en", "dst": "ja"})
page = pagekit.Page(1000, 1000, "en")
for i in range(6):
    page.balloon(150 + 350 * (i % 3), 150 + 220 * (i // 3), 120, 80, src="HELLO THERE", vertical=False)
f40 = fonts.font("en_comic", 40, "en")
for k, line in enumerate(("BIG SALE", "FRESH FISH", "OPEN LATE")):   # three signs, 40 px letters, far apart
    page.dr.text((115 + 245 * k, 610 + 70 * k), line, font=f40, fill="black")
cap = page.caption([105, 600, 985, 820], src="BIG SALE FRESH FISH OPEN LATE", vertical=False)
page.write(job)
pagekit.write_trans(job, {**{i: {"tr": "はい"} for i in range(1, 7)}, cap: {"tr": "今日は大売り出し、新鮮な魚"}})
fit_c, _ = run(job)
lh = ts.letter_height(np.array(Image.open(os.path.join(job, "src", "001.png")).convert("RGB")), [105, 600, 985, 820])
check(lh and 22 <= lh <= 40 and fit_c[cap]["size"] <= ts.LETTER_CAP * lh + 1,
      f"a big caption box is lettered near its source letters (letters {lh} px, lettered {fit_c[cap]['size']} px)")

# Japanese in small balloons of a scan lettered small: inside the balloon a little under the readable size (either
# direction) rather than whole lines past the outline
job = pagekit.new_job("letter_ja_tight", {"src": "en", "dst": "ja"})
page = pagekit.Page(660, 900, "en")
for i in range(6):
    page.balloon(120 + 210 * (i % 3), 150 + 300 * (i // 3), 70, 30, src="HI THERE", vertical=False)
page.write(job)
pagekit.write_trans(job, {i: {"tr": "そんなに急がなくても大丈夫だよ、また明日ね！"} for i in range(1, 7)})
fit_t, _ = run(job)
ok, stray, tot = letters_inside(job, page, {k: "fit" for k in fit_t})
check(ok and tot > 500 and all(v["mode"] != "over" for v in fit_t.values()),
      f"ja in small balloons: inside, never `over` ({[(v['mode'], v['size']) for v in fit_t.values()]}, {stray} px outside)")

# a word of one letter goes with the next one, in every language written in Latin or Cyrillic letters, where that costs nothing: the same
# letter size, no more lines, no further past the edge
for _t, _l, _w in (("Ở đây có bánh mì ngon", "vi", "Ở đây"), ("Pan y queso", "es", "y queso"), ("Pão e queijo", "pt", "e queijo"), ("Pane e olio", "it", "e olio"),
                   ("Du pain à midi", "fr", "à midi"), ("Chleb z serem", "pl", "z serem"), ("Хлеб в печи", "ru", "в печи"), ("Хліб у печі", "uk", "у печі")):
    for _s in (_t, _t.upper()):
        tk = letter_h.tokens_of(_s, _l, hold="ones")[0]
        check(_w in tk or _w.upper() in tk, f"{_l}: a word of one letter is held to the next ({tk})")
check(letter_h.tokens_of("왜 나 좀 봐", "ko", hold="ones")[0] == ["왜", "나", "좀", "봐"], "a Korean word of one syllable is none")
check(letter_h.tokens_of("Đi à?", "vi", hold="ones")[0] == ["Đi", "à?"], "nothing is held behind a mark")
for _s, _want in (("Tu vas où ? À la boulangerie !", ["Tu", "vas", "où ?", "À la", "boulangerie !"]), ("On y va ? « À table ! »", ["On", "y va ?", "« À table ! »"]),
                  ("Il en a ! Il y en a !", ["Il", "en", "a !", "Il", "y en", "a !"])):
    tk = letter_h.tokens_of(_s, "fr", hold="ones")[0]
    check(tk == _want, f"fr: a word of one letter beside marks written apart: each stays with its own word ({tk})")
_yy, _xx = np.mgrid[:96, :160]
_o = ((_yy - 47.5) / 48) ** 2 + ((_xx - 79.5) / 80) ** 2 <= 1
_f = letter_h.fit("Ở ĐÂY CÓ RẤT NHIỀU BÁNH MÌ!", _o, langs.default_font("vi", shipped_only=True), "vi", 19, 9, phases=((False, 19), (True, 19)))
check(_f and _f["lines"][0] != "Ở" and _f["size"] == 19, f"an oval's narrow top: no word of one letter alone in it, and no smaller letters ({_f and _f['lines']}, {_f and _f['size']})")
_was, _one = letter_h.tokens_of, re.compile(r"(?:^|\s)[^\W\d_]$")
_n = [0, 0, 0]
for _t, _l in (("Vou à loja e compro pão, queijo e um bolo.", "pt"), ("Compra pan y queso, y ven a casa.", "es"), ("Я пойду в лавку и куплю хлеб с сыром.", "ru"), ("Pójdę z tobą i kupię chleb w sklepie.", "pl")):
    for _w in range(90, 260, 10):
        _a, _r = [], np.ones((150, _w), bool)
        for _hold in (True, "ones"):   # (as it was before: "ones" read like True)
            letter_h.tokens_of = lambda t, l, h=False, hold=True, dash=True, _k=_hold: _was(t, l, h, _k if hold == "ones" else hold, dash)
            _a.append(letter_h.fit(_t, _r, langs.default_font(_l, shipped_only=True), _l, 24, 9))
        letter_h.tokens_of = _was
        _n[0] += _a[0] != _a[1]
        _n[1] += _a[0]["size"] != _a[1]["size"] or len(_a[1]["lines"]) > len(_a[0]["lines"])
        _n[2] += sum(bool(_one.search(x)) for x in _a[1]["lines"][:-1]) > sum(bool(_one.search(x)) for x in _a[0]["lines"][:-1])
check(_n[0] > 5 and _n[1:] == [0, 0], f"held in 68 rooms: {_n[0]} settings change, none gets smaller letters or more lines, none leaves more such words at a line's end ({_n})")
# Korean: a name keeps its title (카터 씨), a negation its verb (안 돼)
tk, _j = letter_h.tokens_of("그래요, 민수 씨! 아,안 돼!", "ko")
check("민수 씨!" in tk and "아,안 돼!" in tk, f"ko: 민수 씨 and 안 돼 stay together ({tk})")

# ja auto, a low balloon (not wide enough for the 1.6 rule) with a line too long for it either way: both directions are laid
# out and the one with less ink outside the balloon is used; a project set to vertical stays vertical
if HAS_V:
    import numpy as np
    from PIL import Image
    # (five times: a balloon's letters shrink down to the smallest readable size inside it before going past its
    # outline)
    ja_long = "これはとても長いせりふで、縦書きではこの低い吹き出しに" * 8

    def low_balloons(direction):
        job = pagekit.new_job("letter_ja_low_" + direction, {"src": "en", "dst": "ja", "direction": direction})
        page = pagekit.Page(1000, 900, "en")
        for i in range(6):
            page.balloon(250 + 500 * (i % 2), 150 + 300 * (i // 2), 120, 80, src="HEY YOU", vertical=False)
        page.write(job)
        pagekit.write_trans(job, {i: {"tr": ja_long} for i in range(1, 7)})
        fit, _ = run(job)
        inside = np.zeros((900, 1000), bool)
        for m in page.balloon_masks.values():
            inside |= m
        out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L")).astype(int)
        was = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L")).astype(int)
        return fit, int(((np.abs(out - was) > 60) & ~inside).sum())

    fit_a, out_a = low_balloons("auto")
    fit_v, out_v = low_balloons("vertical")
    print("   ja low balloons: auto", {k: (v["mode"], v["dir"]) for k, v in fit_a.items()}, out_a, "px outside | vertical",
          {k: (v["mode"], v["dir"]) for k, v in fit_v.items()}, out_v, "px outside")
    check(all(v["dir"] == "v" for v in fit_v.values()), "ja project direction vertical: stays vertical even when it does not fit")
    check(out_a <= out_v and all(set(v.get("faults") or []) & {"over", "small", "below"} for v in fit_a.values()),
          f"ja auto: the direction with less ink outside the balloon is used ({out_a} px outside, vertical {out_v}); "
          f"the fit that gave way is named")

# =========================================================================== text drawn in the picture (a post, a phone)
# a made-up post with three small left-aligned lines (one grey), a tilted label and a whisper with room, on a page whose
# six balloons give the project's dialogue size (about 28 px)
from PIL import ImageDraw  # noqa: E402

job = pagekit.new_job("letter_picture", {"src": "ko", "dst": "en", "font": "en_comic", "caps": True})
page = pagekit.Page(1000, 1400, "ko")
for i in range(6):
    page.balloon(250 + 450 * (i % 2), 500 + 300 * (i // 2), 150, 100, src="안녕하세요 반가워요", vertical=False)
page.dr.rectangle((100, 60, 560, 220), outline="black", width=2)    # the post's frame
erased = page.im.copy()                                              # the erased page: the art without the small text
F12, F14 = fonts.font("round", 12, "ko"), fonts.font("round", 14, "ko")
rows = []
for k, (s, col) in enumerate((("댓글 모두 보기", (150, 150, 150)), ("민수 정말 멋져요", (0, 0, 0)), ("세 시간 전", (0, 0, 0)))):
    xy = (120, 100 + 22 * k)
    page.dr.text(xy, s, font=F12, fill=col, anchor="lt")
    rows.append((page.caption(page.dr.textbbox(xy, s, font=F12, anchor="lt"), src=s, vertical=False), xy))
layer = Image.new("L", (90, 30), 0)                                  # a label on a prop drawn at an angle
ImageDraw.Draw(layer).text((45, 15), "사진 보기", font=F14, fill=255, anchor="mm")
layer = layer.rotate(17, expand=True, resample=Image.BICUBIC)
page.im.paste((0, 0, 0), (700, 80), layer)
lb = layer.getbbox()
tilt = page.caption([700 + lb[0], 80 + lb[1], 700 + lb[2], 80 + lb[3]], src="사진 보기", vertical=False)
page.blocks[-1]["angle"] = -17.0
page.dr.text((640, 300), "저기요", font=F14, fill="black", anchor="lt")   # a whisper with room around it
wb = page.dr.textbbox((640, 300), "저기요", font=F14, anchor="lt")
whisper = page.caption([wb[0] - 9, wb[1] - 4, wb[2] + 9, wb[3] + 4], src="저기요", vertical=False)
page.write(job, clean=False)
erased.save(os.path.join(job, "clean", "001.png"))
long_line = "MINSU YOU LOOK REALLY GREAT"
pagekit.write_trans(job, {**{i: {"tr": "Hello there"} for i in range(1, 7)}, rows[0][0]: {"tr": "VIEW ALL COMMENTS"},
                          rows[1][0]: {"tr": long_line}, rows[2][0]: {"tr": "THREE HOURS AGO"}, tilt: {"tr": "PHOTOS"},
                          whisper: {"tr": "HEY"}})
fit, cap = run(job)
norm = ts.project_norm(job, "ko")
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
new = np.abs(out - np.array(erased.convert("RGB")).astype(int)).sum(axis=2) > 60
sizes = [fit[u]["size"] for u, _xy in rows]
print(f"   picture text: project size {norm:.1f}; post lines {sizes} px {[fit[u]['mode'] for u, _xy in rows]}, tilted label "
      f"{fit[tilt]['size']} px (target {fit[tilt].get('target')}), whisper {fit[whisper]['size']} px {fit[whisper]['mode']}")
check(all(10 <= s <= 15 for s in sizes), f"lines of a drawn post (12 px in the source, dialogue {norm:.0f} px) keep about their size: {sizes}")
lefts = []
for u, (x, y) in rows:
    ys, xs = np.nonzero(new[y - 6:y + 18, 100:560])
    lefts.append(int(xs.min()) + 100 if len(xs) else -1)
check(all(abs(lx - 120) <= 3 for lx in lefts), f"… and start at the source's left edge, x 120 ({lefts}), also the line longer than its source")
check(not any("small" in (fit[u].get("faults") or []) for u, _xy in rows), "… without a `small` fault: they are as big as the source's letters")
band = out[94:118, 100:560][new[94:118, 100:560]]
check(len(band) > 40 and band.mean(axis=1).min() > 90, f"… the grey line is lettered grey, not black (darkest new pixel {band.mean(axis=1).min():.0f})")
check(not any(line.endswith("-") for c in cap[6:9] for line in c[0]["lines"]), "… no word of them is broken with a hyphen")
check(10 <= fit[tilt]["size"] <= 17, f"a tilted label of 14 px letters is not lifted to the dialogue size although its slanted box "
      f"would hold that ({fit[tilt]['size']} px)")
check(fit[whisper]["size"] >= round(0.82 * norm) - 1 and fit[whisper]["mode"] == "fit",
      f"a whisper whose lifted size fits its own box keeps the lift ({fit[whisper]['size']} px, {fit[whisper]['mode']})")

# ---- a balloon written in columns, the last one the longest: its letters side by side are no left-aligned rows
job = pagekit.new_job("letter_columns", {"src": "ja", "dst": "en", "font": "en_comic", "caps": True})
page = pagekit.Page(700, 700, "ja")
J30, cols, text_box = fonts.font("ja_gothic", 30, "ja"), ((372, "いろ"), (328, "はにほへ")), [308, 262, 392, 440]
cu = page.balloon(350, 350, 120, 160, text_box=text_box, src="いろはにほへ", vertical=True)
erased = page.im.copy()
for x, col in cols:
    for k, ch in enumerate(col):
        page.dr.text((x, 285 + 42 * k), ch, font=J30, fill="black", anchor="mm")
page.write(job, clean=False)
erased.save(os.path.join(job, "clean", "001.png"))
pagekit.write_trans(job, {cu: {"tr": "HEAVE HO!"}})
run(job)
new = np.abs(np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int) - np.array(erased.convert("RGB")).astype(int)).sum(axis=2) > 60
rows_on = np.flatnonzero(new.any(axis=1))
mids = [float(np.flatnonzero(new[r[0]:r[-1] + 1].any(axis=0))[[0, -1]].mean()) for r in np.split(rows_on, np.flatnonzero(np.diff(rows_on) > 3) + 1)]
check(max(abs(m - 350) for m in mids) <= 5, f"a balloon written in columns, the last one the longest: the new lines stand in its middle, x 350 ({mids})")

# ---- `small` is not a fault at the source's own letter size
u0 = {"id": 1, "blocks": [], "bubble": None}
check(ts.piece_faults(u0, "small", None, (0, 0, 10, 10), None, None, {}, "ko", 12.0, 12, 12.4) == []
      and ts.piece_faults(u0, "small", None, (0, 0, 10, 10), None, None, {}, "ko", 12.0, 9, 12.4) == ["small"]
      and ts.piece_faults(u0, "small", None, (0, 0, 10, 10), None, None, {}, "ko", 12.0) == ["small"],
      "piece_faults: mode small at the source's letter size (within 5 %) is no fault; smaller than the source is")

# ---- rows in a bumpy balloon share one centre line; a row at a bulge moves only as far as it must
bumpy = np.ones((160, 300), bool)
bumpy[:40, :120] = False        # the top left corner bulges in
words = "AMAZING EXTRAORDINARILY MAGNIFICENT"
fb = letter_h.fit(words, bumpy, "en_comic", "en", 30, phases=((False, 30),))
fnt = fonts.font("en_comic", 30, "en")
check(fb is not None and len(fb["lines"]) == 3, f"bumpy balloon: three lines at 30 px ({fb and fb['lines']})")
if fb and len(fb["lines"]) == 3:
    cs, w0 = fb["centres"], fnt.getlength(fb["lines"][0])
    check(max(cs[1:]) - min(cs[1:]) < 0.01, f"… the lines clear of the bulge share one centre line ({[round(c, 1) for c in cs]})")
    check(abs((cs[0] - w0 / 2) - 120) <= 1.0 and cs[1] < cs[0] < 205,
          f"… the line beside the bulge moves only as far as it must (starts at x {cs[0] - w0 / 2:.1f}, the bulge ends at 120), "
          f"not to the middle of its own rows (x 210)")
oval = np.zeros((200, 300), bool)
yy, xx = np.ogrid[:200, :300]
oval[((xx - 150) / 150.0) ** 2 + ((yy - 100) / 100.0) ** 2 <= 1] = True
fo = letter_h.fit("ONE TWO THREE FOUR FIVE SIX SEVEN", oval, "en_comic", "en", 30, phases=((False, 20),))
check(fo is not None and max(fo["centres"]) - min(fo["centres"]) < 0.01, f"an oval balloon: every line on one centre line ({fo and fo['centres']})")

# ---- ink_left: a hairline drawn in a paper region is no leftover lettering, a lone capital I is
paper = Image.new("RGB", (200, 120), "white")
dr = ImageDraw.Draw(paper)
dr.line((60, 40, 76, 52), fill="black", width=1)
sin = np.ones((120, 200), bool)
n_hair = ts.ink_left(np.array(paper), sin, (20, 20, 180, 100), 24.0)
dr.text((130, 60), "I", font=fonts.font("en_comic", 24, "en"), fill="black", anchor="mm")
n_both = ts.ink_left(np.array(paper), sin, (20, 20, 180, 100), 24.0)
check(n_hair == 0 and n_both == 1, f"ink_left: a 1 px hairline of letter length is not counted ({n_hair}), a capital I of 24 px letters is ({n_both})")

# ---- the hyphen break keeps a moved line's px, and never beats a whole word in a grown frame
# A moved line keeps its letter size (`px`). Whole words are tried through the growth of the frame first (up to 30 %);
# only then is the size tried once more with a word broken where `hyphenate` allows. So a line that fits whole in a
# slightly grown frame keeps its words, and a line that only fits with a break (likelier in German) keeps its size
# instead of shrinking. `hyphenate` knows English prefixes and endings, which reaches German -tion words:
# "Kommunikation" breaks as "Kommunika-tion"; "UNDERSTANDING" as "UNDER-STANDING".
import json  # noqa: E402
import shutil  # noqa: E402


def _moved_px(dst, text, box, px, first=None):
    """Letter one made-up moved line in a hand frame; -> its report entry (size / lines / mode / area)."""
    job = pagekit.new_job("pxhyph", {"dst": dst})
    page = pagekit.Page(900, 1300, "ja")
    page.balloon(450, 300, 180, 150, text_box=[410, 220, 490, 380], src=SRC)
    page.write(job)
    if first is not None:   # case C: first lettered whole at that size, in a wider frame
        pagekit.write_trans(job, {1: {"src": SRC, "tr": text, "box": first, "px": px}})
        ts.typeset(job, [])
    pagekit.write_trans(job, {1: {"src": SRC, "tr": text, "box": box, "px": px}})
    ts.typeset(job, [])
    out = pagekit.read_fit(job)[1]
    shutil.rmtree(job, ignore_errors=True)
    return out


DE, EN_W = "Kommunikation", "UNDERSTANDING"
_fd, _fe = fonts.font("en_comic", 34, "de"), fonts.font("en_comic", 34, "en")
check(_fd.getlength(DE) > 196 > _fd.getlength("Kommunika-"),
      f"the made-up German line needs the break only in a narrow frame at 34 px (whole {_fd.getlength(DE):.0f}, "
      f"break {_fd.getlength('Kommunika-'):.0f})")
# B: a new frame mid-page, 196 .. 222 px wide: the whole word fits once the frame has grown, so 1 line at 34 px
for _w in (196, 200, 206, 212, 218, 222):
    _f = _moved_px("de", DE, [350, 150, 350 + _w, 350], 34)
    check(_f["size"] == 34 and _f["lines"] == 1,
          f"B: a {_w} px frame mid-page sets the whole German word, 1 line at 34 px (got {_f['size']}, {_f['lines']})")
    check(_f.get("area") and _f["area"][2] - _f["area"][0] > _w,
          f"B: the {_w} px frame grew to keep it ({_f.get('area')})")
# C: a moved line that was lettered whole keeps its one line when the frame is made narrower
_f = _moved_px("de", DE, [350, 150, 556, 350], 34, first=[350, 150, 590, 350])
check(_f["size"] == 34 and _f["lines"] == 1,
      f"C: a moved line lettered whole keeps 1 line at 34 px (got {_f['size']}, {_f['lines']})")
# D: the same for an English word (the hyphen table's home ground), frame 16 px too narrow for the whole word
check(_fe.getlength(EN_W) > 245,
      f"the made-up English word is wider than its frame at 34 px ({_fe.getlength(EN_W):.0f} > 245)")
_f = _moved_px("en", EN_W, [300, 150, 545, 350], 34)
check(_f["size"] == 34 and _f["lines"] == 1,
      f"D: en {EN_W} keeps 1 line at 34 px in a grown frame (got {_f['size']}, {_f['lines']})")
# A: at the page's right edge the growth is clamped, so only the break fits — the size is kept by hyphenating
_f = _moved_px("de", DE, [710, 150, 900, 330], 34)
check(_f["size"] == 34 and _f["lines"] == 2,
      f"A: at the page edge the break keeps 34 px in 2 lines (got {_f['size']}, {_f['lines']})")
# and a line that fits whole without growth is still set whole, with no hyphen
_f = _moved_px("de", DE, [710, 150, 900, 330], 18)
check(_f["size"] == 18 and _f["lines"] == 1,
      f"a line that fits whole is still set whole, with no hyphen ({_f['lines']} line(s) at {_f['size']})")

# ---- a long word in a narrow drawn box no balloon was found for (worker/paper_box.py: "taken"): broken before the letters get small
_B = letter_h.between
for _w, _want in (("GOODBYE!", ("GOOD", "BYE!")), ("BUTTERFLY,", ("BUTTER", "FLY,")), ("UNPLEASANT", ("UNPLEAS", "ANT")), ("SOMETHING", ("SOME", "THING")),
                  ("YESTERDAY", ("YESTER", "DAY")), ("KINGDOM", ("KING", "DOM")), ("MERCHANT", ("MERCH", "ANT")), ("DOWNSTAIRS", ("DOWN", "STAIRS"))):
    check(_B(_w, "en") == _want, f"en: {_w} breaks as {'-'.join(_want)} ({_B(_w, 'en')})")
for _w in ("BRANCHES...", "UPSTAIRS", "ACTUALLY", "STRANGE", "TRAPPED", "TOGETHER", "POCKETS", "LITTLE", "HOUSE", "U-2", "W-WAIT", "12345678", ""):
    check(_B(_w, "en") is None, f"en: {_w!r} stays whole ({_B(_w, 'en')})")
for _l, _w, _want in (("de", "SCHMETTERLING", ("SCHMET", "TERLING")), ("es", "ENCONTRAR", ("ENCON", "TRAR")), ("pt", "PASSARINHO", ("PAS", "SARINHO")),
                      ("ru", "МАЛЬЧИК", ("МАЛЬ", "ЧИК")), ("es", "MUCHACHO", None), ("pt", "TRABALHO", None), ("es", "DESARROLLO", None), ("ru", "СЕМЬЯМИ", None),
                      ("fr", "PARLENT", None), ("it", "MONTAGNA", ("MON", "TAGNA"))):
    check(_B(_w, _l) == _want, f"{_l}: {_w} -> {_want} ({_B(_w, _l)})")
_long = [w for w in "GOODBYE BUTTERFLY UNPLEASANT IMPORTANT DIFFERENT ADVENTURE IMMEDIATELY UNDERSTAND EXCITED ALREADY SCHMETTERLING BRANCHES".split()]
check(all(min(len(x) for x in _B(w, _l)) >= 3 for w in _long for _l in ("en", "de", "es") if _B(w, _l)), "never fewer than three letters on a side")


def _boxed(text, w, h, taken):
    """Letter one made-up drawn box (w x h px) between six balloons, as a box that was taken for one or as a balloon -> its report entry."""
    job = pagekit.new_job("boxhyph", {"dst": "en"})
    page = pagekit.six_balloons(W=1300, rx=150)
    x0, y0 = 1130 - w // 2, 700 - h // 2
    page.balloon(1130, 700, w // 2, h // 2, src=SRC)
    page.dr.rectangle((x0, y0, x0 + w, y0 + h), outline="black", width=3, fill="white")
    page.blab[page.blab == 7] = 0
    page.blab[y0 + 2:y0 + h - 1, x0 + 2:x0 + w - 1] = 7
    page.write(job)
    lp = os.path.join(job, "layout", "001.json")
    lay = json.load(open(lp, encoding="utf-8"))
    if taken:
        lay["bubbles"][-1]["taken"] = True
        json.dump(lay, open(lp, "w", encoding="utf-8"))
    uid = lay["units"][-1]["id"]
    pagekit.write_trans(job, {uid: {"src": SRC, "tr": text}})
    ts.typeset(job, [])
    out = pagekit.read_fit(job)[uid]
    shutil.rmtree(job, ignore_errors=True)
    return out


for _t, _w, _h in (("Yes, goodbye!", 60, 120), ("It is a big butterfly, but slow.", 70, 240), ("It is a big butterfly, but slow.", 112, 260)):
    _a, _b = _boxed(_t, _w, _h, False), _boxed(_t, _w, _h, True)
    check(_b["size"] >= 1.15 * _a["size"] and _b["lines"] > _a["lines"], f"{_t!r} in a narrow drawn box: the word is broken, the letters bigger (balloon {_a['size']} px in {_a['lines']}, box {_b['size']} px in {_b['lines']})")
_a, _b = _boxed("Yes, goodbye!", 260, 200, False), _boxed("Yes, goodbye!", 260, 200, True)
check(_a == _b, f"with room the box is lettered as a balloon is ({_a['size']}, {_b['size']})")
_a, _b = _boxed("It is a big butterfly, but slow.", 124, 260, False), _boxed("It is a big butterfly, but slow.", 124, 260, True)
check(_a == _b, f"a word is not broken for a little: whole words of a good size stay whole ({_a}, {_b})")
# a word of two letters: beside each other in a drawn box; a longer one, and one in a balloon, one letter per line as before
_a, _b = _boxed("Eh?", 48, 130, False), _boxed("Eh?", 48, 130, True)
check(_a["mode"] == "stack" and _b["mode"] != "stack" and _b["lines"] == 1 and _b["size"] >= 12, f"'Eh?' in a narrow drawn box stands in one line ({_a['mode']} {_a['size']}, {_b['mode']} {_b['size']} px)")
_a, _b = _boxed("Ring!", 44, 200, False), _boxed("Ring!", 44, 200, True)
check(_a == _b and _a["mode"] == "stack", f"'Ring!' is stacked in both ({_a['mode']}, {_b['mode']})")
_b = _boxed("Eh?", 26, 130, True)
check(_b["mode"] == "stack", f"... and 'Eh?' where one line would be too small ({_b['mode']} {_b['size']})")

# ---- a drawn line runs through a piece's own spot (a balloon with an open outline): the words keep to their side of it
white, spot = np.full((60, 90, 3), 255, np.uint8), np.zeros((60, 90), bool)
white[:, 28:30], spot[22:38, 24:64] = 0, True
got = ts.own_side(white, spot, 4, 20)
check(got[22:38, 34:64].all() and got.sum() == 16 * 30, f"the bigger side of the line, a little off it ({got.sum()})")
check((ts.own_side(white, spot, 4, 40) == spot).all(), "the longest word is wider than that side: the whole spot")
spot[:, 40:] = False
check((ts.own_side(white, spot, 12, 5) == spot).all(), "nothing left beside the line: the whole spot, and nothing outside it")
for said_, at in (("PUEDES ENCONTRAR EL VOLUMEN", "left"), ("YOU CAN FIND IT IN THE BOOK NOW", "right"), ("WE MEET AGAIN IN THE NEXT VOLUME", None), ("SHAMPOO", "middle")):
    job = pagekit.new_job("letter_open_line", {"src": "ko", "dst": "en"})
    page = pagekit.Page(900, 1100)
    page.panels = [[10, 10, 890, 1090]]
    u = page.caption([300, 300, 560, 520] if at != "middle" else [390, 400, 470, 422], vertical=False)
    if at == "middle":
        page.dr.line((426, 300, 424, 520), fill="black", width=3)
    elif at:
        x = 330 if at == "left" else 530
        page.dr.line([(x + (20 if at == "left" else -20) * ((y - 410) / 110.0) ** 2, y) for y in range(240, 581, 4)], fill="black", width=4)
    page.write(job)
    pagekit.write_trans(job, {u: {"tr": said_}})
    ts.typeset(job, [])
    a = pagekit.read_fit(job)[u]["area"]
    was, now = (np.asarray(Image.open(os.path.join(job, k, "001.png")).convert("L")).astype(int) for k in ("clean", "out"))
    ink = now < was - 60
    xs = np.nonzero(ink.any(axis=0))[0]
    if at in ("left", "right"):
        side = xs.min() > x if at == "left" else xs.max() < x
        check(side, f"the words stand on their side of the line ({at}: line at {x}, words {xs.min()}..{xs.max()}, {a})")
    else:
        check(abs((xs.min() + xs.max()) / 2 - 430) <= 6, f"no line near its edge ({at}): the words stay in the middle of their spot ({xs.min()}..{xs.max()})")
    shutil.rmtree(job, ignore_errors=True)
# ... but not at any price: letters that would come out far smaller there stay across the line, as large as without that rule
got = [ts.side_least(whole, 10) for whole in (61, 37, 32, 20, 12, 9)]
check(got == [25, 25, 24, 15, 10, 9], f"the smallest letters beside the line, for these sizes across it: a share, no more than reads well, never unreadable ({got})")
one_side = ts.own_side
for at, stays in ((400, False), (346, True)):   # (where the line runs through 300..530)
    got = []
    for rule in (lambda clean, own, margin, need: own, one_side):
        ts.own_side = rule
        job = pagekit.new_job("letter_side_least", {"src": "ko", "dst": "en"})
        page = pagekit.Page(900, 900)
        page.panels = [[10, 10, 890, 890]]
        u, v = page.caption([300, 300, 530, 390], vertical=False), page.caption([300, 600, 530, 690], vertical=False)
        page.dr.line((at - 8, 240, at + 8, 450), fill="black", width=4)
        page.write(job)
        pagekit.write_trans(job, {u: {"tr": "NEVERTHELESS WE WENT ON"}, v: {"tr": "SO IT IS"}})
        ts.typeset(job, [])
        got.append((pagekit.read_fit(job), open(f"{job}/out/001.png", "rb").read()))
        shutil.rmtree(job, ignore_errors=True)
    (whole, pic0), (now, pic1) = got
    if stays:
        check(now[u].get("side") is True and now[u]["area"][0] > at - 8 and 0.7 * whole[u]["size"] < now[u]["size"] < whole[u]["size"],
              f"a little smaller beside the line: the words stay there ({whole[u]['size']} -> {now[u]['size']} px)")
    else:
        check(now == whole and pic0 == pic1 and "side" not in now[u], f"far smaller beside the line: across it, the page as without the rule ({whole[u]['size']} -> {now[u]['size']} px)")
    check(now[v] == whole[v] and list(now) == list(whole), "... and the next line is as it was")
ts.own_side = one_side

# ---- a line off balloons beside a figure (a head beside the words): its letters stand clear of it, on their own ground: smaller, a word
# broken; as they were where not even the smallest readable letters fit there
SAND = (212, 192, 140)


def beside(name, head, box, tr, vertical=False, slant=False, panel=(10, 10, 890, 890), strokes=False, line=None, balloons=6):
    """A page of sand with `head` (an ellipse) near the line in `box`; the mask is the line's whole box, as the finder gives it."""
    job = pagekit.new_job(name, {"src": "ja" if vertical else "ko", "dst": "en", "font": "en_comic"})
    page = pagekit.Page(900, 900, "ja" if vertical else "ko")
    page.im.paste(SAND, (0, 0, 900, 900))
    page.panels = [list(panel)]
    if strokes:
        for y in range(200, 520, 14):
            page.dr.line((120, y + 40, 700, y - 40), fill=(120, 96, 60), width=2)
    if line:
        page.dr.line(line, fill="black", width=4)
    if head:
        page.dr.ellipse(head, fill=(16, 14, 18))
    u = page.caption(box, vertical=vertical)
    tr_ = {u: {"tr": tr}}
    for i in range(balloons):   # (the project's normal size; with too few balloons each line is sized on its own)
        tr_[page.balloon(90 + 144 * i, 790, 68, 60, src="가나다라마바사아", vertical=False)] = {"tr": "HELLO"}
    page.write(job)
    x0, y0, x1, y1 = box   # the old letters, erased on the clean page: small squares in a column, a row or a slanted row
    n, step = (int((y1 - y0) // 30), (0, 30)) if vertical else (int((x1 - x0) // 30), (30, -14 if slant else 0))
    im = page.im.copy()
    for i in range(n):
        x, y = x0 + 4 + step[0] * i, (y0 + 4 if vertical or not slant else y1 - 28) + step[1] * i
        ImageDraw.Draw(im).rectangle((x, y, x + 20, y + 20), outline="black", width=5)
    im.save(os.path.join(job, "src", "001.png"))
    pagekit.write_trans(job, tr_)
    return job, u


def on_head(job, head):
    """The share of the new dark or light pixels that stand on the head."""
    was, now = (np.asarray(Image.open(os.path.join(job, k, "001.png")).convert("RGB")).astype(int) for k in ("clean", "out"))
    m = Image.new("L", (900, 900), 0)
    ImageDraw.Draw(m).ellipse(head, fill=1)
    ink = np.abs(now - was).sum(axis=2) > 90
    ink[660:] = False   # (the balloons)
    return float((ink & (np.asarray(m) > 0)).sum() / max(1, ink.sum()))


look = ts.clear_of
for name, head, box, tr, kw in (
        ("slanted", (300, 262, 450, 420), (200, 230, 380, 320), "TWO LEMONS IN A BASKET!", dict(slant=True)),
        ("column", (256, 230, 420, 400), (200, 220, 252, 400), "THE TIN KITE HAS A TAIL.", dict(vertical=True)),
        ("alone", (256, 230, 420, 400), (200, 220, 252, 400), "THE TIN KITE HAS A TAIL.", dict(vertical=True, balloons=0)),
        ("thin", (252, 230, 420, 400), (220, 220, 248, 400), "THE TIN KITE HAS A TAIL.", dict(vertical=True)),
        ("grass", (300, 262, 450, 420), (200, 230, 380, 320), "PLUM AND PEAR", dict(slant=True, strokes=True))):
    got = []
    for rule in (lambda *a: None, look):
        ts.clear_of = rule
        job, u = beside("letter_beside_" + name, head, box, tr, **kw)
        ts.typeset(job, [])
        got.append((on_head(job, head), pagekit.read_fit(job)))
        shutil.rmtree(job, ignore_errors=True)
    (was, old), (now, new) = got
    check(was > 0.04 and now == 0, f"{name}: no letter stands on the head beside the line ({was:.2f} -> {now:.2f} of them)")
    check("clear" not in old[u] and new[u].get("clear") == old[u]["size"] and ts.readable_floor("en", 900) <= new[u]["size"] <= old[u]["size"]
          and not {"over", "below", "on_ink"} & set(new[u].get("faults") or []), f"... smaller at most, still readable ({old[u]['size']} -> {new[u]['size']}, {new[u]})")
    check({k: v for k, v in new.items() if k != u} == {k: v for k, v in old.items() if k != u}, "... and the other lines as they were")
for name, head, box, tr, kw in (
        ("far", (560, 270, 680, 420), (200, 230, 380, 320), "TWO LEMONS IN A BASKET!", {}),
        ("line", None, (300, 300, 530, 390), "NINETEEN SPOONS OF FLOUR", dict(line=(392, 240, 408, 450)))):
    got = []
    for rule in (lambda *a: 1 / 0, look):   # (the second look is not even asked for)
        ts.clear_of = rule
        job, u = beside("letter_beside_" + name, head, box, tr, **kw)
        ts.typeset(job, [])
        got.append(pagekit.read_fit(job))
        shutil.rmtree(job, ignore_errors=True)
    check(got[0] == got[1] and "clear" not in got[1][u], f"{name}: {'no figure under its letters' if head else 'a drawn line is no figure'}: lettered once ({got[1][u]})")
for name, head, box, tr, kw, room in (   # (`room`: of the place looked for, whose old letters' box starts at x, y, only this is left)
        ("tight", (214, 100, 700, 560), (200, 230, 250, 290), "INCOMPREHENSIBILITIES EVERYWHERE", dict(panel=(190, 60, 890, 650)), lambda v, x, y: v),
        ("no room", (300, 262, 450, 420), (200, 230, 380, 320), "PLUM AND PEAR", dict(slant=True), lambda v, x, y: v & False),
        ("tiny", (300, 262, 450, 420), (200, 230, 380, 320), "PLUM AND PEAR", dict(slant=True), lambda v, x, y: part(v, x, y + 50, x + 42, y + 84)),
        ("half", (300, 262, 450, 420), (200, 230, 380, 320), "TWO LEMONS IN A BASKET!", dict(slant=True, strokes=True), lambda v, x, y: v),
        ("away", (300, 262, 450, 420), (200, 230, 380, 320), "PLUM AND PEAR", dict(slant=True, balloons=0),
         lambda v, x, y: part(np.roll(v, (84, -90), (0, 1)), 0, y + 84, v.shape[1], v.shape[0]))):
    got, asked = [], []

    def part(v, x0, y0, x1, y1):
        m = np.zeros_like(v)
        m[y0:y1, x0:x1] = v[y0:y1, x0:x1]
        return m

    def looked(*a):
        y, x = (int(np.flatnonzero(a[3].any(axis=k))[0]) for k in (1, 0))
        asked.append(tuple(room(v, x, y) for v in look(*a)))
        return asked[-1]
    for rule in (lambda *a: None, looked):
        ts.clear_of = rule
        job, u = beside("letter_beside_" + name[:2], head, box, tr, **kw)
        ts.typeset(job, [])
        got.append((pagekit.read_fit(job), open(os.path.join(job, "out", "001.png"), "rb").read()))
        shutil.rmtree(job, ignore_errors=True)
    check(got[0] == got[1] and len(asked) == 1 and "clear" not in got[1][0][u],
          f"{name}: no readable letters at the old letters' place clear of the figure: looked for once, the page as without the rule ({len(asked)}, {got[1][0][u]})")
ts.clear_of = look
check([ts.side_least(w, 10, ts.CLEAR_LEAST) for w in (38, 24, 12, 8)] == [20, 0.6 * 24, 10, 8] and ts.side_least(38, 10) == 25,
      "clear of a figure a line keeps three fifths of its size, or letters twice as large as the smallest readable ones, and never less than those")
# (the ground is told by the colour under the letters, not by their box; a drawn line and strokes of the ground are no figures)
clean = np.full((200, 300, 3), SAND, np.uint8)
clean[60:200, 150:260], clean[:, 100:104], clean[20:22, :] = 10, 10, 10
said = np.zeros((200, 300), bool)
said[70:90, 20:60] = True
fig = ts.figures(clean, said, 24)
check(fig[150, 200] and not fig[150, 102] and not fig[21, 280] and not fig[80, 40], "a dark shape is a figure, lines are none")
clean[70:90, 20:60] = np.random.default_rng(1).integers(0, 255, (20, 40, 3))
check(ts.figures(clean, said, 24) is None, "no plain ground under the letters: nothing is said")
box_, src_ = np.zeros((200, 300), bool), clean.copy()
box_[60:120, 20:180], src_[70:90, 30:50] = True, 255 - src_[70:90, 30:50]
check(ts.letters_place(src_, clean, box_).sum() <= 400 and (ts.letters_place(clean, clean, box_) == box_).all(), "the old letters are where the erasing changed the page; nothing changed: the whole mask")

# ---- two lines close under each other, off any balloon: the second is never set across the words of the first
area = np.ones((40, 200), bool)
area[:14, 30:150] = False                  # the line above takes the middle of the upper rows: a strip is left at each side
lft, rgt = letter_h._row_runs(area, 100)
check((lft[:14] == -1).all() and (rgt[:14] == -1).all() and (lft[14:] == 0).all() and (rgt[14:] == 199).all(),
      f"a row taken in the middle is no room for a line, neither across nor in a narrow strip beside it ({lft[0]}, {rgt[0]})")
area = np.ones((40, 200), bool)
area[:14, 60:110] = False
lft, rgt = letter_h._row_runs(area, 100)
check((lft[:14] == -1).all() and (letter_h._row_runs(area[:, 30:], 70)[0][:14] == 80).all(),
      f"... its widest run counts where it is half of the room or more ({lft[0]})")
area = np.ones((40, 200), bool)
area[:3, 30:150] = area[-2:, 60:140] = False
lft, rgt = letter_h._row_runs(area, 100)
check((lft == 0).all() and (rgt == 199).all(), "... a low bump in the area's top or bottom edge is no such row: a balloon's rim is never quite even")
area = np.ones((170, 240), bool)
area[80:90, 115:125] = False
lft, rgt = letter_h._row_runs(area, 120)
check((lft == 0).all() and (rgt == 239).all(), "... nor is a speck in the middle one (a bit of dust the erase left): the letters stay as large as without it")
area[73:97, 108:132] = False
lft, rgt = letter_h._row_runs(area, 120)
check((lft[73:97] == -1).all(), "... a small drawing there (a heart) is: no line goes across it")
area = np.ones((170, 240), bool)
area[:, 100:130] = False
lft, rgt = letter_h._row_runs(area, 120)
check((lft == 130).all() and (rgt == 239).all(), f"something drawn all the way down the middle: the lines stand beside it, on the wider side ({lft[0]}, {rgt[0]})")
job = pagekit.new_job("letter_line_down", {"src": "ja", "dst": "en"})
page = pagekit.Page(900, 700)
beside = page.balloon(250, 200, 150, 170)
for i in range(4):
    page.balloon(170 + 180 * i, 540, 80, 90)
page.write(job)
clean = Image.open(f"{job}/clean/001.png")
clean.paste(0, (248, 35, 253, 366))
clean.save(f"{job}/clean/001.png")
pagekit.write_trans(job, {beside: {"tr": "Where have you been all this time, my friend?"}})
ts.typeset(job, [])
_f = pagekit.read_fit(job)[beside]
check(_f["mode"] != "over" and (_f["area"][2] <= 249 or _f["area"][0] >= 252), f"... on a page: the words of a balloon with a line down its middle stay on one side of it ({_f['mode']} {_f['size']} {_f['area']})")
shutil.rmtree(job, ignore_errors=True)
for balloons in (0, 6):                    # (a project without balloons sizes each line on its own)
    for first, second in (("SAID SO?", "BUT THE ONE WHO PLAYS ALONG"), ("NO WAY!", "THAT IS WHAT THE OTHERS SAID"), ("HM", "WHO WOULD EVER HAVE THOUGHT IT")):
        job = pagekit.new_job("letter_two_lines", {"src": "ja", "dst": "en"})
        page = pagekit.Page(900, 1100)
        page.panels = [[10, 10, 890, 420]]
        one = page.caption([614, 129, 720, 150], vertical=False)
        two = page.caption([614, 150, 761, 171], vertical=False)
        tr = {one: {"tr": first}, two: {"tr": second}}
        for i in range(balloons):
            tr[page.balloon(170 + 280 * (i % 3), 600 + 300 * (i // 3), 110, 120)] = {"tr": "HELLO THERE"}
        page.write(job)
        pagekit.write_trans(job, tr)
        ts.typeset(job, [])
        a, b = (pagekit.read_fit(job)[u]["area"] for u in (one, two))
        check(a[3] <= b[1] + 2, f"two lines close under each other: the second stands under the first ({balloons} balloons, {a}, {b})")
        shutil.rmtree(job, ignore_errors=True)

check.done()
