# SPDX-License-Identifier: AGPL-3.0-only
"""🖼 "Text on the artwork" (transapp/art_text.py, options.art_text): the rule (mode / check / left),
the one keep rule in every place that decides it (translate.keep_default, worker/common.keep_of, art_plan._kept /
wanted, checks.sfx_kept), the pieces that stay in every mode (a number, an address, a sign, words in the target
language already: transapp/already.py), the ground mark (worker/ground.py) on made-up pages (narration on a plain ground, drawn art, a
badge on art, white on black, too little ground, balloons; the finder's merge marks only its new pieces), the option resolved / stored / refused
(settings form, resolve_options), and with the stand-in worker and model: a first run in both modes, the detail's
`art`, un-keep and keep again, a line translated again, the page translated again and read again, and "Finish the rest".
Made-up pages drawn with numpy / PIL; no model, no GPU, no network beyond 127.0.0.1. Usage: <python> tests/test_art_text.py"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import already, art_plan, art_text, checks, erased, store, translate, who  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import ground  # noqa: E402
from transapp.worker.common import keep_of  # noqa: E402

check = Check()
NAR, ALL = {"art_text": "narration"}, {"art_text": "all"}


def refused(f, what, needle="", kind=ValueError):
    try:
        f()
        check(False, f"refused: {what}")
    except kind as e:
        check(needle in str(e), f"refused: {what} ({str(e)[:90]})")


# ---------------------------------------------------------------- the rule
BAL = {"id": 1, "bubble": 0, "kind": "text", "src": "a"}
ART = {"id": 2, "bubble": None, "kind": "text", "src": "b", "ground": "art"}
PLAIN = {"id": 3, "bubble": None, "kind": "text", "src": "c", "ground": "plain"}
UNMARKED = {"id": 4, "bubble": None, "kind": "text", "src": "d"}
SFX = {"id": 5, "bubble": None, "kind": "sfx", "src": "e", "ground": "plain"}
HAND = {"id": 6, "bubble": None, "kind": "text", "src": "f", "ground": "art", "hand": True}
check(art_text.mode(None) == "all" and art_text.mode({}) == "all" and art_text.mode(NAR) == "narration"
      and art_text.mode({"art_text": "bogus"}) == "all" and art_text.mode({"art_text": 1}) == "all" and art_text.mode("x") == "all",
      "mode(): narration only when said; anything else (none, unknown, not a text) = all")
check(art_text.check("all") == "all" and art_text.check("narration") == "narration", "check(): the two modes pass")
for bad in ("everything", "", "ALL", 1, None, ["narration"]):
    refused(lambda b=bad: art_text.check(b), f"check({bad!r})", "art_text: all (translate everything) or narration")
left = {u["id"]: art_text.left(u, NAR) for u in (BAL, ART, PLAIN, UNMARKED, SFX, HAND)}
check(left == {1: False, 2: True, 3: False, 4: False, 5: True, 6: False},
      f"left() in narration: drawn art + every sound word left; balloon, plain ground, no mark, hand box translated ({left})")
check(not any(art_text.left(u, ALL) or art_text.left(u, {}) for u in (BAL, ART, PLAIN, UNMARKED, SFX, HAND)),
      "left() in all (and with no option): nothing left")
check(not art_text.left(None, NAR) and not art_text.left("x", NAR), "left(): a malformed unit is not left")

# ---------------------------------------------------------------- one keep rule everywhere
for u in (BAL, ART, PLAIN, UNMARKED, SFX, HAND):
    for opts in (NAR, ALL, {**NAR, "sfx": True}, {**ALL, "sfx": True}):
        a, b, c = translate.keep_default(u, opts), keep_of(u, {}, opts), art_plan._kept(u, {}, opts)
        if not (a == b == c):
            check(False, f"keep_default / keep_of / _kept agree on unit {u['id']} {opts} ({a}, {b}, {c})")
check(True, "keep_default / keep_of / art_plan._kept agree on every unit kind in both modes, 🔊 on and off")
check(translate.keep_default(ART, NAR) and translate.keep_default(SFX, {**NAR, "sfx": True})
      and not translate.keep_default(ART, ALL) and not translate.keep_default(SFX, {**ALL, "sfx": True})
      and translate.keep_default(SFX, ALL), "narration keeps drawn art and sound words even with 🔊 on; all keeps a sound word only with 🔊 off")
check(keep_of(ART, {"keep": False}, NAR) is False and keep_of(PLAIN, {"keep": True}, NAR) is True
      and art_plan._kept(ART, {"keep": False}, NAR) is False, "the line's own keep wins (un-keep / keep in the lines list)")
check(translate.keep_default(dict(UNMARKED, low=True), NAR) and keep_of(dict(PLAIN, low=True), {}, NAR),
      "an unsure piece stays kept in narration too")
check(not checks.sfx_kept(SFX, {"keep": True}, {**NAR, "sfx": True, "src": "ja"})
      and checks.sfx_kept(dict(SFX, src="ドカーン"), {"keep": True}, {**ALL, "sfx": True, "src": "ja"}),
      "sfx_kept: no suspicion for a sound word narration leaves by choice; still one in all")
# ---------------------------------------------------------------- a page or panel number stays as printed
NUM = {"id": 7, "bubble": None, "kind": "text", "src": "6", "ground": "art", "bbox": [0, 0, 9, 9]}
for t in ("6", "(14)", "（１４）", "- 3 -", "—6—", "12.", " 128 ", "19・20", "[7]", "1999"):
    check(art_text.number(dict(NUM, src=t)), f"a number as printed: {t!r}")
for t in ("", "   ", "()", "—", "6!", "6?", "100円", "10%", "#3", "No. 3", "3人", "三", "A1", "12345", "3x", "…", None, 6):
    check(not art_text.number(dict(NUM, src=t)), f"not a bare number: {t!r}")
for t in ("ー7ー", "ー 12 ー"):
    check(art_text.number(dict(NUM, src=t)), f"its dashes read as long vowel marks: {t!r}")
for t in ("7ー", "ー7", "ーー", "ー"):
    check(not art_text.number(dict(NUM, src=t)), f"a drawn-out sound is none: {t!r}")
check(not art_text.number(dict(NUM, bubble=0)) and not art_text.number(dict(NUM, hand=True)) and not art_text.number(None)
      and not art_text.number({"bubble": None}), "a number in a balloon is said, a box a person added is theirs: both are lettered")
# ---------------------------------------------------------------- an address or an @name alone stays as drawn
ADR = dict(NUM, src="@some_one", ground="plain")
for t in ("@some_one", "@SOME.ONE", "＠ｓｏｍｅ＿ｏｎｅ", "@b612", "someone@example.com", "SOMEONE@EXAMPLE.CO.KR", "a.b-c+d@mail.example.org", "www.example.com",
          "WWW.EXAMPLE.COM", "https://example.com/a/b?c=1", "http://example.me", "blog.example.com/someone", "example.co.jp", "EXAMPLE.COM", "www.my-place.de/",
          "youtu.example/watch", "example.me/some_one", " @some_one ", "(www.example.com)", "example.com.", "@some_one\nwww.example.com", "someone@example.com / @some_one".replace("/ ", "| ")):
    check(art_text.address(dict(ADR, src=t)) and art_text.same(dict(ADR, src=t)), f"only an address or an @name: {t!r}")
for t in ("", "@", "@@", "@_@", "@ @", "@!#", "@12", "@a", "@some_one look!", "mail: someone@example.com", "www.example.com を見て", "メール", "tell.me", "STOP.IT", "Mr.Smith",
          "wait.what", "oh...no", "No.3", "3.14", "example", "com", ".com", "a@b", "#a-tag", "and/or", "24/7", "@あいう", "WHAT.NOW!", "OK.COME", "www", "http://", None, 6):
    check(not art_text.address(dict(ADR, src=t)), f"no mere address: {t!r}")
for t in ("SONO.IO", "SOU.EU.", "FUI.EU", "NO.TV", "OK.GG", "MS.LY", "THIS.SITE", "MORE.INFO", "WHAT.APP?", "I.DO/YOU", "ME.YOU/US"):
    check(not art_text.address(dict(ADR, src=t, bubble=0)), f"words run together in a balloon are said: {t!r}")
for t in ("someone@example.com", "@some_one", "www.example.tv", "https://example.io/a", "example.com", "EXAMPLE.CO.KR", "example.com/a", "example.gg/some_one"):
    check(art_text.address(dict(ADR, src=t, bubble=0)), f"an address in a balloon: {t!r}")
check(not art_text.address(dict(ADR, src="THIS.SITE?")) and art_text.address(dict(ADR, src="example.com?a=1")), "a question mark alone is no path")
check(art_text.address(dict(ADR, bubble=0)) and not art_text.address(dict(ADR, hand=True)) and not art_text.address(None) and not art_text.address({"bubble": None}),
      "in a balloon too there is nothing to translate; a box a person added is theirs")
SGN = dict(NUM, src="💢", ground="plain")
for t in ("💢", "💦💦", " 💤 ", "⚡", "⚡\ufe0f", "😊", "💢\n💢", "👍\U0001f3fd", "💔", "🍀"):
    check(art_text.sign(dict(SGN, src=t)) and art_text.same(dict(SGN, src=t)) and art_text.sign(dict(SGN, src=t, bubble=0)),
          f"only a picture sign, in a balloon or not: {ascii(t)}")
for t in ("", " ", "\ufe0f", "💢!", "やめて💢", "💤 zzz", "!", "?!", "…", "♥", "♡", "★", "♪", "♫", "→", "=", "Z", "💢♥", "🆗", "🈲", None, 6):
    check(not art_text.sign(dict(SGN, src=t)), f"no mere picture sign: {ascii(t)}")
for t in ("♪", "♪♫♬", "♪ ♫\n♩", "♥", "♡♡", "★", "♥\ufe0f", "💢♥"):
    check(art_text.sign(dict(SGN, src=t, bubble=0)) and art_text.same(dict(SGN, src=t, bubble=0)), f"a balloon with only notes, hearts or stars: {ascii(t)}")
for t in ("ラララ♪", "♪ la la", "♥!", "…♥", "!?", "…", "♪3", "→", ""):
    check(not art_text.sign(dict(SGN, src=t, bubble=0)), f"words or marks beside them are lettered: {ascii(t)}")
check(not art_text.sign(dict(SGN, src="♪", bubble=0, hand=True)), "a box a person added is theirs, also with a note")
check(not art_text.sign(dict(SGN, hand=True)) and not art_text.sign(None) and not art_text.sign({"bubble": None}), "a box a person added is theirs")
# ---------------------------------------------------------------- marks alone off a balloon stay as drawn
MRK = dict(NUM, src="?!", ground="plain")
for t in ("!", "?", "?!", "！！", "？！", "!!!", "...", "…", "．．．", "・・・", "。。。", "-", "—", "~", "〜", "&", "→", "×", "⁉\ufe0f", "? !\n!", "💢!", "¿?", "?!؟", "“…”"):
    check(art_text.marks(dict(MRK, src=t)) and art_text.same(dict(MRK, src=t)), f"marks alone off a balloon: {ascii(t)}")
    check(not art_text.marks(dict(MRK, src=t, bubble=0)) and not art_text.same(dict(MRK, src=t, bubble=0)) and not art_text.same(dict(MRK, src=t, hand=True)),
          f"… said in a balloon, or in a box a person added: lettered as ever: {ascii(t)}")
for t in ("", " ", "\ufe0f", "え!?", "No!", "ッ!", "ー", "ーー!", "3!", "!1", "三", "あ…", "네?", "хм…", "٣!", "♥", "♪!", "★★", "…♥", "💢", "㊙", "㊙️!", "(㈱)", "℡", "Ⓐ", None, 6):
    check(not art_text.marks(dict(MRK, src=t)), f"not marks alone: {ascii(t)}")
check(not art_text.marks(None) and not art_text.marks({"bubble": None}), "marks: a malformed piece is none")
for opts in (NAR, ALL, {}, {**NAR, "sfx": True}, {**ALL, "sfx": True}):
    for u in (MRK, dict(MRK, src="!", ground="art"), dict(MRK, src="...", kind="sfx"), NUM, dict(NUM, ground="plain"), dict(NUM, kind="sfx"), SGN, dict(SGN, bubble=0), dict(SGN, src="♪♫", bubble=0), dict(SGN, kind="sfx"), ADR, dict(ADR, bubble=0), dict(ADR, kind="sfx"), dict(ADR, src="www.example.com", ground="art")):
        check(translate.keep_default(u, opts) and keep_of(u, {}, opts) and keep_of(u, None, opts) and art_plan._kept(u, {}, opts),
              f"a number, an address, a sign, marks alone start kept in every rule ({u['src']}, {u['kind']}, {u['ground']}, {opts})")
        check(keep_of(u, {"keep": False}, opts) is False and art_plan._kept(u, {"keep": False}, opts) is False,
              "… and the line's own switch letters it after all")
check(translate.keep_default(dict(NUM, kind="sfx", low=True), {**ALL, "sfx": True, "dst": "en"}, tr="six", dst="en"),
      "a number read as an unsure sound effect stays, whatever the model wrote for it")
check(not checks.sfx_kept(dict(NUM, kind="sfx", src="17"), {"keep": True}, {**ALL, "sfx": True, "src": "ja"})
      and not checks.sfx_kept(dict(ADR, kind="sfx"), {"keep": True}, {**ALL, "sfx": True, "src": "en"})
      and not checks.sfx_kept(dict(SGN, kind="sfx"), {"keep": True}, {**ALL, "sfx": True, "src": "ja"})
      and not checks.sfx_kept(dict(MRK, kind="sfx"), {"keep": True}, {**ALL, "sfx": True, "src": "ja"}),
      "sfx_kept: no suspicion for a number, an address, a sign or marks that stay on purpose")
# ---------------------------------------------------------------- words in the target language already stay as drawn
JAEN, FREN = {"src": "ja", "dst": "en"}, {"src": "fr", "dst": "en"}
WRD = dict(NUM, src="GOOD LUCK")


def there(text, src="ja", dst="en", **more):
    u = dict(WRD, src=text, **more)
    return already.there(u, {"src": src, "dst": dst}) and art_text.same(u, {"src": src, "dst": dst})


for t in ("GOOD LUCK", "Closed on Sunday", "THE END", "To be continued...", "CHAPTER 3", "COFFEE", "ＣＯＦＦＥＥ", "STOPTHEBUS", "TOBECONTINUED", "DONT LOOK BACK", "DON’T LOOK BACK!",
          "OPEN\nALL NIGHT", "PAIN", "Please keep off the grass, and do not feed the ducks in our pond"):
    check(there(t) and there(t, bubble=0) and there(t, kind="sfx") and there(t, src="ko") and there(t, src="ru"), f"English on a page in other letters, for sure: {t!r}")
for t in ("", " ", "12", "!?", "OK", "NO", "THE", "TBC", "A B C", "MADE", "SAKE", "TAKE NO SHIRT", "ROSE", "Mina", "Mina Lund", "HELLO MINA", "GRABADOOM", "COFFEE 大好き", "コーヒー COFFEE", "KAWAII NIGHT", "CAFÉ",
          "ÉCOLE", "привет", "THANKYOUMINA", "COFFEE ☕ กาแฟ", "X" * 50, "GOOD" * 20, "Não se preocupe, tudo vai ficar bem com você e com a minha mãe", None, 6):
    check(not there(t), f"not for sure: translated as ever: {t!r}")
for t in ("GOOD LUCK", "COFFEE", "Chapter 3", "NEXT WEEK"):
    check(there(t, src="fr") and there(t, src="es") and not there(t, src="fr", bubble=0), f"on a page in Latin letters: off the balloons only: {t!r}")
for t in ("PAIN", "GIFT", "CHAT", "COME", "SALE", "FOUR", "STOPTHEBUS", "LE SHOP", "Bon week-end", "DÉCISION", "NO", "PLOUF", "Please keep off the grass, and do not feed the ducks in our pond"):
    check(not there(t, src="fr"), f"… and no word that may be the page's own, none run together: {t!r}")
for src, dst, yes, no in (("ja", "ko", ("어서 오세요", "오늘은 쉽니다!"), ("꽝", "ㅋㅋ", "COFFEE", "어서 오세요 HELLO", "営業中")),
                          ("en", "ja", ("いらっしゃいませ", "本日はお休みです", "パーティー"), ("の", "だめ", "大売出し", "驚喜サプライズ", "営業中", "いらっしゃい Tokyo")),
                          ("zh-hant", "ja", ("また明日ね",), ("美の味", "貓咪カフェ", "今天的天氣很好そ")),
                          ("ja", "ru", ("Рыбный рынок открыт",), ("Кафе", "Вхід вільний", "привіт", "Open рынок")),
                          ("ja", "uk", ("Вхід вільний",), ("Рыбный рынок открыт", "Кафе")), ("ru", "uk", (), ("Вхід вільний",)), ("uk", "ru", (), ("Рыбный рынок открыт",)),
                          ("ja", "es", ("No es para mí, pero te quiero mucho y ahora estoy aquí.",), ("SALIDA", "Mina", "Please keep off the grass, and do not feed the ducks")),
                          ("ja", "fr", ("Je ne sais pas pourquoi, mais il est toujours dans la cuisine",), ("Tôi không biết vì sao mẹ tôi nói như thế, nên tôi đi về nhà",)),
                          ("ja", "vi", ("Tôi không biết vì sao mẹ tôi nói như thế, nên tôi đi về nhà",), ("COFFEE",)),
                          ("en", "es", (), ("No es para mí, pero te quiero mucho y ahora estoy aquí.",)),
                          ("ja", "zh-hans", (), ("欢迎光临", "这里没有人")), ("en", "zh-hant", (), ("歡迎光臨",))):
    for t in yes:
        check(there(t, src, dst), f"{src} > {dst}, already {dst}: {t!r}")
    for t in no:
        check(not there(t, src, dst), f"{src} > {dst}, not for sure: {t!r}")
check(not there("GOOD LUCK", hand=True) and not there("GOOD LUCK", src="en") and not there("GOOD LUCK", src="xx") and not there("GOOD LUCK", dst="xx") and not already.there(None, JAEN)
      and not any(already.there(WRD, o) for o in (None, {}, "x", {"dst": "en"}, {"src": "ja"}, {"src": ["ja"], "dst": "en"})) and not art_text.same(WRD),
      "a box a person added is theirs; without the project's two languages nothing is sure")
for src, t in (("it", "PIANO 2"), ("it", "STUDIO"), ("de", "ANGEL"), ("de", "STATION 3"), ("fr", "SALON"), ("fr", "NOTICE"), ("pt", "ROMANCE"), ("es", "SAUCE"), ("vi", "THAN")):
    check(not there(t, src=src) and there(t + " BAKERY SHOP", src=src), f"a word the page's language has with another meaning proves nothing: {src} {t!r}")
for t in ("FIGHTING!", "Fighting, fighting!", "SERVICE", "MORNING CALL", "HOT CAKE"):
    check(not there(t, src="ko", bubble=0) and not there(t, bubble=0), f"an English word with a meaning of its own in Korean or Japanese is translated as ever: {t!r}")
check(there("STOP FIGHTING", bubble=0) and there("SERVICE DOOR") and there("FIGHTING", src="fr"), "… but not among others, nor on a page of another language")
# the model may give a translation where a copy was asked for: what the first reader saw there has to be in the same letters
for src, dst, text, seen, want in (("en", "ko", "집에 가자", "LET'S GO HOME", False), ("en", "ja", "おうちに帰ろう", "LET'S GO HOME", False), ("ko", "en", "GOOD LUCK", "힘내세요", False), ("en", "ru", "Рыбный рынок открыт", "THE FISH MARKET IS OPEN", False),
                                   ("ja", "en", "GOOD LUCK", "GDLK", True), ("ja", "en", "GOOD LUCK", "ＧＯＯＤ", True), ("ja", "en", "GOOD LUCK", "", True), ("ja", "en", "GOOD LUCK", "一", True), ("ja", "en", "GOOD LUCK", 5, True),
                                   ("en", "ja", "本日はお休みです", "本日休", True)):
    check(there(text, src, dst, src_finder=seen) is want, f"{src} > {dst}: {text!r}, first read as {seen!r}")
check(not already.ENGLISH & already.TOO and already.UNSURE <= already.ENGLISH | already.TOO and all(w == w.casefold() and w.isascii() for w in already.ENGLISH | already.TOO),
      "the word lists: no word in both, all in small plain letters")
check(already.words("were don't dont stopthebus") == ["were", "don't", "don't", "stop", "the", "bus"] and already.words("stopthebus", runs=False) is None,
      "a word with its apostrophe lost, words run together; a plain word stays itself")
for opts in ({**NAR, **JAEN}, {**ALL, **JAEN}, {**ALL, **JAEN, "sfx": True}):
    for u in (WRD, dict(WRD, ground="plain"), dict(WRD, bubble=0), dict(WRD, kind="sfx"), dict(WRD, kind="sfx", low=True)):
        check(translate.keep_default(u, opts) and translate.keep_default(u, opts, tr="Viel Erfolg", dst="en") and keep_of(u, {}, opts) and keep_of(u, None, opts) and art_plan._kept(u, {}, opts),
              f"words in the target language start kept in every rule ({u['kind']}, {u['ground']}, {opts})")
        check(keep_of(u, {"keep": False}, opts) is False and art_plan._kept(u, {"keep": False}, opts) is False and translate.keep_default(dict(u, keep=False), opts) is False,
              "… and the line's own switch letters them after all")
    u = dict(WRD, src="GOOD MINA", ground="plain")
    check(not translate.keep_default(u, opts) and not keep_of(u, {}, opts) and not art_plan._kept(u, {}, opts), "a name beside them: translated as ever, in every rule")
check(not checks.sfx_kept(dict(WRD, kind="sfx"), {"keep": True}, {**ALL, **JAEN, "sfx": True}), "sfx_kept: no suspicion for words in the target language")
LAY1 = {"units": [dict(WRD, blocks=[1]), dict(PLAIN, src="やめて", blocks=[2])], "blocks": [{"id": 1}, {"id": 2}]}
check(erased.whole(LAY1, {}, {**ALL, **JAEN}, {"units": {"3": {}}}) and not erased.whole(LAY1, {}, {**ALL, "src": "ja", "dst": "de"}, {"units": {"3": {}}})
      and erased.whole(LAY1, {}, {**ALL, "src": "ja", "dst": "de"}, {"units": {"3": {}, "7": {}}}),
      "the erase leaves them alone; the same page into another language is erased anew, with them")
check([w[0] for w in art_plan.wanted({"units": [NUM, dict(ART, bbox=[0, 0, 9, 9])]}, {"7": {"tr": "6"}, "2": {"tr": "B"}}, ALL)] == [2]
      and [w[0] for w in art_plan.wanted({"units": [NUM]}, {"7": {"tr": "6", "keep": False}}, ALL)] == [7],
      "the planner is not asked about a number, unless the person switched it on")
lay_w = {"units": [dict(BAL, bbox=[0, 0, 9, 9]), dict(ART, bbox=[0, 0, 9, 9]), dict(PLAIN, bbox=[0, 0, 9, 9]),
                   dict(UNMARKED, bbox=[0, 0, 9, 9]), dict(SFX, bbox=[0, 0, 9, 9])]}
units_w = {str(i): {"tr": t} for i, t in ((1, "A"), (2, "B"), (3, "C"), (4, "D"), (5, "E"))}
check([w[0] for w in art_plan.wanted(lay_w, units_w, ALL)] == [2, 3, 4], "planner in all: every piece off a balloon but the sound word")
check([w[0] for w in art_plan.wanted(lay_w, units_w, {**ALL, "sfx": True})] == [2, 3, 4, 5], "planner in all with 🔊 on: the sound word too")
check([w[0] for w in art_plan.wanted(lay_w, units_w, {**NAR, "sfx": True})] == [3, 4],
      "planner in narration: only the narration pieces (a left piece is not lettered, so not planned)")
units_w["2"]["keep"] = False
check([w[0] for w in art_plan.wanted(lay_w, units_w, NAR)] == [2, 3, 4], "planner in narration: a left piece a person switched on is planned")


# ---------------------------------------------------------------- the ground mark on made-up pages
H, W = 600, 400
BOX = [100, 200, 300, 240]


def letters(im, box, colour):
    """Upright strokes like a line of letters inside the box (about a fifth of it inked)."""
    x0, y0, x1, y1 = box
    for x in range(x0 + 10, x1 - 10, 20):
        im[y0 + 10:y1 - 10, x:x + 8] = colour


def labels(*boxes):
    t = np.zeros((H, W), np.int32)
    for i, (x0, y0, x1, y1) in enumerate(boxes, 1):
        t[y0:y1, x0:x1] = i
    return t


def piece(box=BOX, uid=1, bubble=None, kind="text", block=1, **kw):
    return {"id": uid, "blocks": [block], "bubble": bubble, "kind": kind, "bbox": list(box), "src": "x", **kw}


def noise(seed=1):
    return np.random.default_rng(seed).integers(0, 256, (H, W, 3)).astype(np.uint8)


def hatch():
    """A drawn scene: hatching over a shaded ground (no flat colour anywhere)."""
    yy, xx = np.mgrid[0:H, 0:W]
    v = (60 + (xx * 0.45 + yy * 0.3) % 170).astype(np.uint8)
    im = np.stack([v, (v * 0.9).astype(np.uint8), (v * 0.8).astype(np.uint8)], axis=2)
    im[((xx + yy) % 9) < 2] = 20
    return im


def ground_of(im, units, tl, bl=None, **kw):
    ground.mark(im, units, tl, bl if bl is not None else np.zeros((H, W), np.uint8), **kw)
    return [u.get("ground") for u in units]


white = np.full((H, W, 3), 255, np.uint8)
letters(white, BOX, 0)
m = ground.measure(white, labels(BOX), None, piece())
check(ground.ground_of(m) == "plain" and m["ring"] >= 0.95 and m["reach"] >= 0.9 and m["inside"] >= 0.7,
      f"narration on white: plain ({m})")
black = np.zeros((H, W, 3), np.uint8)
letters(black, BOX, 255)
check(ground_of(black, [piece()], labels(BOX)) == ["plain"], "white letters on black: plain")
tint = np.full((H, W, 3), (200, 180, 240), np.uint8)
letters(tint, BOX, (40, 20, 60))
check(ground_of(tint, [piece()], labels(BOX)) == ["plain"], "letters on a flat tint: plain")
for name, im in (("busy drawing", noise()), ("hatched scene", hatch())):
    im = im.copy()
    letters(im, BOX, 0)
    m = ground.measure(im, labels(BOX), None, piece())
    check(ground.ground_of(m) == "art", f"letters over a {name}: art ({m})")
badge = noise(2)
badge[190:250, 90:310] = 255   # a flat white sign just round the letters, drawn art beyond it
letters(badge, BOX, 0)
m = ground.measure(badge, labels(BOX), None, piece())
check(ground.ground_of(m) == "art", f"a sign on drawn art (flat only just round the letters): art ({m})")
check(ground.measure(white, labels(BOX), None, piece(box=[0, 0, W, H])) is None
      and ground_of(white, [piece(box=[0, 0, W, H], ground="art")], labels([0, 0, W, H])) == [None],
      "a piece that fills the page: too little ground to tell, no mark (an old mark is dropped)")
check(ground.measure(white, labels(BOX), None, {"id": 1, "bbox": None}) is None
      and ground.measure(white, labels(BOX), None, {"id": 1, "bbox": [5, 5, 6, 6]}) is None, "no box / a sliver: no measure")
check(ground_of(white, [piece(bubble=0, ground="art")], labels(BOX)) == [None], "a balloon piece gets no mark (an old one goes)")
check(ground_of(white, [piece(ground="art")], labels(BOX)) == ["plain"], "a fresh mark measures again (an old one is replaced)")
# the other pieces' text and the balloons are left out of the measure: a neighbour's letters do not turn plain into art
nb = white.copy()
OTHER = [100, 250, 300, 300]
nb[OTHER[1]:OTHER[3], OTHER[0]:OTHER[2]] = noise(3)[OTHER[1]:OTHER[3], OTHER[0]:OTHER[2]]
check(ground_of(nb, [piece()], labels(BOX, OTHER)) == ["plain"], "a neighbouring piece's busy letters are left out (still plain)")
bl = np.zeros((H, W), np.uint8)
bl[OTHER[1]:OTHER[3], OTHER[0]:OTHER[2]] = 1
check(ground_of(nb, [piece()], labels(BOX), bl) == ["plain"], "a balloon next to the piece is left out (still plain)")
check(ground_of(white, [piece()], labels(BOX), None) == ["plain"] and ground.mark(None, [piece()], None, None) is None,
      "no balloon mask, or no picture: no failure")
_inf = piece(box=[10, 10, float("inf"), 50])
check(ground_of(white, [_inf], labels(BOX)) == [None], "a non-finite box: no mark (translated), no failure")
check(ground_of(white, [piece(block="x")], labels(BOX)) in (["plain"], [None]), "a malformed block id does not fail the page")
# ---- letters that hardly show (`faint`): an artist's signature, nearly white on white
for name, back, ink, want in (("nearly white on white", 255, 225, True), ("nearly black on black", 8, 44, True), ("grey on white", 255, 150, False),
                              ("black on white", 255, 0, False), ("light yellow on white", 255, (255, 250, 215), True), ("yellow on white", 255, (255, 240, 60), False),
                              ("dark grey on grey", 110, 52, False)):
    im = np.full((H, W, 3), back, np.uint8)
    letters(im, BOX, ink)
    u = piece(faint=not want)
    ground.mark(im, [u], labels(BOX), None)
    check(u.get("faint", False) is want and u.get("ground") == "plain", f"letters {name}: {'faint' if want else 'not faint'} ({u})")
for ink, want in ((225, True), (0, False)):   # (a panel's frame just inside the box, on each side)
    for z in (np.s_[196:204, :], np.s_[236:244, :], np.s_[:, 96:104], np.s_[:, 296:304]):
        im = np.full((H, W, 3), 255, np.uint8)
        letters(im, BOX, ink)
        im[z] = 0
        u = piece()
        ground.mark(im, [u], labels(BOX), None)
        check(u.get("faint", False) is want, f"a frame along the box's edge, letters {ink}: {'faint' if want else 'not faint'} ({u})")
im = np.full((H, W, 3), 255, np.uint8)
im[215:225, 150:166] = 0   # (2 % of the box)
u = piece()
ground.mark(im, [u], labels(BOX), None)
check("faint" not in u, "a few thin black letters in a large box are not faint")
im = np.full((H, W, 3), 255, np.uint8)
letters(im, BOX, 225)
u = piece(bubble=0, faint=True)
ground.mark(im, [u], labels(BOX), None)
check("faint" not in u, "a balloon's text gets no such mark (an old one goes)")
us = [piece(box=b) for b in ([5, 5, 6, 6], [10, 10, float("nan"), 50], [W - 2, 0, W + 90, 40], [-50, -50, -10, -10])] + [{**piece(), "bbox": None}, {**piece(), "bbox": [1, 2]}]
ground.mark(im, us, labels(BOX), None)
check(not any("faint" in x for x in us), "a sliver, a box off the page or no box: no mark, no failure")

# one made-up page per case, end to end (mark -> left -> keep): narration translated, drawn art left, a sound word left
case = white.copy()
ART_BOX, SFX_BOX = [40, 60, 200, 100], [220, 420, 380, 470]
case[0:150, 0:W] = hatch()[0:150, 0:W]
letters(case, ART_BOX, 0)
letters(case, SFX_BOX, 0)
units = [piece(uid=1, block=1), piece(box=ART_BOX, uid=2, block=2), piece(box=SFX_BOX, uid=3, block=3, kind="sfx")]
marks = ground_of(case, units, labels(BOX, ART_BOX, SFX_BOX))
check(marks == ["plain", "art", "plain"], f"the made-up page: narration plain, the piece on the drawn strip art, the sound word plain ({marks})")
check([translate.keep_default(u, NAR) for u in units] == [False, True, True]
      and [keep_of(u, {}, NAR) for u in units] == [False, True, True]
      and [translate.keep_default(u, ALL) for u in units] == [False, False, True],
      "narration: the narration is translated, the piece on art and the sound word stay; all: only the sound word (🔊 off)")

# ---------------------------------------------------------------- the option: settings, resolve, refuse
root = tmp_root("art_text_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
jobs = Jobs(cfg, llm, gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
settings = store.Settings(os.path.join(jobs.user_dir, "settings.json"))
check(settings.get()["form"]["art_text"] == "all", "the settings form starts at all")
check(jobs.resolve_options({"src": "ja", "dst": "ko"})["art_text"] == "all", "a project with no choice: all (the form's default)")
check(jobs.resolve_options({"src": "ja", "dst": "ko", "art_text": "narration"})["art_text"] == "narration", "given narration kept")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "art_text": "bubbles"}), "art_text unknown", "art_text: all")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "art_text": True}), "art_text not a text", "art_text: all")
refused(lambda: settings.put({"form": {"art_text": "some"}}), "a settings form art_text unknown", "all (translate everything)")
check(settings.put({"form": {"art_text": "narration"}})["form"]["art_text"] == "narration"
      and jobs.resolve_options({"src": "ja", "dst": "ko"})["art_text"] == "narration"
      and jobs.resolve_options({"src": "ja", "dst": "ko", "art_text": "all"})["art_text"] == "all",
      "⚙ Defaults narration: a project with no choice takes it; a given choice wins")
with open(settings.path, encoding="utf-8") as f:
    raw = json.load(f)
raw["form"]["art_text"] = "bogus"   # a stored value no longer valid falls back quietly
with open(settings.path, "w", encoding="utf-8") as f:
    json.dump(raw, f)
check(settings.get()["form"]["art_text"] == "all" and jobs.resolve_options({"src": "ja", "dst": "ko"})["art_text"] == "all",
      "a broken stored value: back to all, nothing fails")
settings.put({"form": {"art_text": "all"}})


# ---------------------------------------------------------------- with the stand-ins
def state(jid):
    return jobs.read(jid)["state"]


def until(jid, states, t=60):
    return wait_for(lambda: state(jid) in states and jid not in jobs.queue and jobs.current != jid, t)


def trans(jid, p="001"):
    with open(jobs.path(jid, "trans", p + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def fit(jid, p="001"):
    with open(jobs.path(jid, "out", p + "_fit.json"), encoding="utf-8") as f:
        return set(json.load(f))


def det(jid, p="001"):
    pg = next(x for x in jobs.detail(jid)["pages"] if x["name"] == p)
    return {u["id"]: u for u in pg["units"]}


def pages2():
    return [("1.png", page_png(label="a")), ("2.png", page_png(label="b"))]


os.environ["FAKE_WORKER_GROUND"] = "2=art"   # unit 2 (off a balloon) stands on drawn art; unit 3 is the sound word
jn = jobs.create("Made-up narration", [], pages2(), {"src": "ja", "dst": "ko", "art_text": "narration"})
check(until(jn, ("done",)), "narration project runs to done")
t = trans(jn)
check(jobs.read(jn)["options"]["art_text"] == "narration", "the project stores narration")
check(t["1"]["keep"] is False and t["2"]["keep"] is True and t["3"]["keep"] is True,
      f"first run: the balloon translated, the piece on art and the sound word kept ({ {k: v['keep'] for k, v in t.items()} })")
check(bool(t["2"]["tr"]) and bool(t["3"]["tr"]), "the left pieces are still translated in the background (an un-keep is instant)")
check(fit(jn) == {"1"} and fit(jn, "002") == {"1"}, "only the balloon is lettered on both pages")
d = det(jn)
check(d[2]["art"] is True and d[2]["keep"] is True and d[3]["art"] is True and d[1]["art"] is False and d[1]["keep"] is False,
      "detail: art true on the left pieces (the lines list's 'kept as in the original')")
ja = jobs.create("Made-up all", [], pages2(), {"src": "ja", "dst": "ko"})
check(until(ja, ("done",)), "all project runs to done")
t = trans(ja)
check(jobs.read(ja)["options"]["art_text"] == "all" and t["1"]["keep"] is False and t["2"]["keep"] is False
      and t["3"]["keep"] is True and fit(ja) == {"1", "2"}, "all: the piece on art is translated and lettered, the sound word kept (🔊 off)")
check(not any(u["art"] for u in det(ja).values()), "detail in all: nothing marked art")
os.environ["FAKE_WORKER_GROUND"] = "2=plain"
jp = jobs.create("Made-up narration plain", [], pages2(), {"src": "ja", "dst": "ko", "art_text": "narration", "sfx": True})
check(until(jp, ("done",)), "narration project (plain ground, 🔊 on) runs to done")
t = trans(jp)
check(t["2"]["keep"] is False and t["3"]["keep"] is True and fit(jp) == {"1", "2"} and det(jp)[2]["art"] is False
      and det(jp)[3]["art"] is True, "narration on a plain ground is translated and lettered; the sound word stays even with 🔊 on")
os.environ["FAKE_WORKER_GROUND"] = "2=art"

# un-keep in the lines list, then keep again
r = jobs.edit(jn, "001", [{"id": 2, "keep": False}])
check(until(jn, ("done",)) and trans(jn)["2"]["keep"] is False and "2" in fit(jn), f"un-keep: the left piece is erased and lettered ({r})")
d = det(jn)
check(d[2]["keep"] is False and d[2]["art"] is True, "detail after un-keep: keep false (no 'kept' chip), art still true")
jobs.edit(jn, "001", [{"id": 2, "keep": True}])
check(until(jn, ("done",)) and trans(jn)["2"]["keep"] is True and "2" not in fit(jn), "keep again: back as in the original")

# a line translated again: the person's choice holds through it
jobs.edit(jn, "001", [{"id": 2, "keep": False}])
until(jn, ("done",))
r = jobs.edit(jn, "001", [{"id": 2, "retranslate": True}])
check(until(jn, ("done",)), f"a line translated again (run done) ({r})")
t = trans(jn)
check(t["2"]["keep"] is False and not t["2"].get("redo") and bool(t["2"]["tr"]) and "2" in fit(jn),
      "the un-kept piece translated again stays un-kept and lettered")
r = jobs.edit(jn, "002", [{"id": 2, "retranslate": True}])
check(until(jn, ("done",)) and trans(jn, "002")["2"]["keep"] is True and "2" not in fit(jn, "002"),
      "a left piece translated again stays left (its new translation waits in the background)")

# the page translated again: what a person chose holds, the project's rule where nobody did; read again: new pieces, the rule again
jobs.redo(jn, "001", "translate")
check(until(jn, ("done",)), "the page translated again (run done)")
t = trans(jn)
check(t["2"]["keep"] is False and t["3"]["keep"] is True and t["1"]["keep"] is False and fit(jn) == {"1", "2"},
      "page translated again: the piece a person un-kept stays lettered, the other left one is kept by the rule")
jobs.redo(jn, "002", "translate")
check(until(jn, ("done",)) and trans(jn, "002")["2"]["keep"] is True and fit(jn, "002") == {"1"},
      "... a page where nobody chose: its left pieces kept again by the rule")
jobs.redo(jn, "002", "read")
check(until(jn, ("done",)), "the page read again (run done)")
with open(jobs.path(jn, "layout", "002.json"), encoding="utf-8") as f:
    lay2 = json.load(f)
check({u["id"]: u.get("ground") for u in lay2["units"]} == {1: None, 2: "art", 3: None}
      and trans(jn, "002")["2"]["keep"] is True and fit(jn, "002") == {"1"}, "page read again: marked again, left again")

# "Finish the rest" on an agent's project: the left pieces are not lines the agent or this app must fill
jf = jobs.create("Made-up finish narration", [], pages2(), {"src": "ja", "dst": "ko", "who": "agent", "art_text": "narration"})
check(until(jf, ("awaiting",)), "agent narration project awaiting")
plan = who.finish_plan(jobs, jf)
check(plan["translate"] == {"001": 1, "002": 1}, f"the plan in narration: only the balloon of each page is empty ({plan})")
jg = jobs.create("Made-up finish all", [], pages2(), {"src": "ja", "dst": "ko", "who": "agent"})
check(until(jg, ("awaiting",)), "agent all project awaiting")
check(who.finish_plan(jobs, jg)["translate"] == {"001": 2, "002": 2}, "the plan in all: the balloon and the piece on art")
r = who.finish(jobs, jf)
check(sorted(r["retranslate"]) == ["001", "002"], f"finish: both pages to this app ({r})")
check(until(jf, ("done",)), "finish: done")
t = trans(jf)
check(t["1"]["keep"] is False and bool(t["1"]["tr"]) and t["2"]["keep"] is True and t["3"]["keep"] is True and fit(jf) == {"1"},
      "finish in narration: the balloon translated and lettered, the left pieces stay as in the original")
os.environ.pop("FAKE_WORKER_GROUND", None)

fake.stop()
check.done()
