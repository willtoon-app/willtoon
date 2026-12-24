# SPDX-License-Identifier: AGPL-3.0-only
"""The six last sources (French, Indonesian, Italian, Polish, Ukrainian, Vietnamese; read since 2026-12-17): their OCR
chains, the engines' choice with and without the new readers (paddle-latin, paddle-cyr), the "read again" marks
(Vietnamese every block, Polish its blocks in capitals), the script checks for their letters (Vietnamese tone letters,
short words, sound words and everyday shouts), and the two new readers on made-up lettering rendered with PIL: invented
everyday Polish / Ukrainian lines, 1-4 lines per crop, 14-48 px, mixed case and ALL CAPS, on white and in drawn balloons
on a screentone page, with the repository's own fonts. CPU, well under a minute. Without the model files only the checks
that need none run. Scratch: $TRANSAPP_TEST_TMP/ocr_sources, else <repo>/data/test_tmp/ocr_sources.
Run:
python tests/test_ocr_sources.py"""
import difflib
import os
import random
import sys
import time
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

REPO = pagekit.REPO
MODELS = os.path.abspath(os.environ.get("TRANSAPP_MODELS") or os.path.join(REPO, "models"))   # TRANSAPP_MODELS: the installed folder
FONTS = os.path.join(REPO, "fonts")
SCRATCH = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "ocr_sources")
from transapp import checks, langs, translate  # noqa: E402
from transapp.worker import detect, ocr  # noqa: E402

check = Checker()
SIX = ("fr", "id", "it", "pl", "uk", "vi")

# ---- the chains and the "read again" setting, as measured (langs.py, each source's comment)
for c in SIX:
    s = langs.SOURCES[c]
    check(c in langs.SRC_LANGS and s.ocr[-1] == "vlm" and all(k in ocr.ENGINES for k in s.ocr),
          f"{c}: a source, its chain {s.ocr} of known engines ends in the translator model")
check(ocr.ENGINES["paddle-latin"].name == "paddle-latin" and ocr.ENGINES["paddle-cyr"].name == "paddle-cyr",
      "the two new readers are engines of their own (models/ocr/paddle-latin, models/ocr/paddle-cyr)")
check(ocr.ENGINES["paddle-cyr"].files(MODELS)[0].endswith(os.path.join("ocr", "paddle-cyr", "inference.onnx")),
      "paddle-cyr reads models/ocr/paddle-cyr/inference.onnx")

# ---- pick: the first installed reader of the chain; an older reader stands in, the translator model last
def fake_models(name, engines):
    d = os.path.join(SCRATCH, name)
    for e in ("paddle-det",) + tuple(engines):
        os.makedirs(os.path.join(d, "ocr", e), exist_ok=True)
        for f in ("inference.onnx", "inference.yml"):
            open(os.path.join(d, "ocr", e, f), "w").close()
    return d


os.makedirs(SCRATCH, exist_ok=True)
old = fake_models("old_readers", ("paddle-ko", "paddle-en", "paddle-ru"))
new = fake_models("all_readers", ("paddle-ko", "paddle-en", "paddle-ru", "paddle-latin", "paddle-cyr"))
none = os.path.join(SCRATCH, "no_models")
os.makedirs(none, exist_ok=True)
check(ocr.pick("pl", "", new) == "paddle-latin" and ocr.pick("uk", "", new) == "paddle-cyr",
      "with the new readers: Polish -> paddle-latin, Ukrainian -> paddle-cyr")
check(ocr.pick("pl", "", old) == "paddle-en" and ocr.pick("uk", "", old) == "paddle-ru",
      "an install without them (made before 2026-12-17): Polish -> paddle-en, Ukrainian -> paddle-ru")
check(all(ocr.pick(c, "", new) == "paddle-en" for c in ("fr", "id", "it", "vi")),
      "French, Indonesian, Italian, Vietnamese -> paddle-en, paddle-latin installed or not")
check(all(ocr.pick(c, "", none) == "vlm" for c in SIX), "no readers at all: every one of the six -> the translator model")
check(ocr.pick("pl", "paddle-cyr", new) == "paddle-cyr", "a reader asked for by name is used when installed (as before)")

# ---- the "read again" marks (detect.mark_reread): what the translator model reads a second time in stage 3
def blocks(n, lh=None):
    return [({"lh": lh} if lh else {}) for _ in range(n)]


t = blocks(4)
t[1]["lh"] = 22
n = detect.mark_reread(t, ["Mẹ ơi, chờ con!", "", "", "ĐI ĐÂU THẾ?"], "vi")
check(n == 3 and [bool(x.get("doubt")) for x in t] == [True, True, False, True],
      "vi: every block the OCR read (a text, or lines it measured) is read again; an empty block is not")
t = blocks(5)
n = detect.mark_reread(t, ["PROSZE, ZACZEKAJ!", "Proszę, zaczekaj.", "OK", "A", "ZOLW 2"], "pl")
check(n == 3 and [bool(x.get("doubt")) for x in t] == [True, False, True, False, True],
      "pl: only blocks read in capitals (two letters or more, none lower case) are read again")
for c in ("en", "fr", "it", "id", "uk", "ru", "ja"):
    t = blocks(2)
    check(detect.mark_reread(t, ["HELLO THERE", "Привіт"], c) == 0 and not any(x.get("doubt") for x in t),
          f"{c}: nothing is marked for a second reading")
check(langs.source("vi").reread == "all" and langs.source("pl").reread == "caps" and langs.source("xx").reread == "",
      "reread: vi all, pl caps, an unknown code the default source's (none)")
t = [{"doubt": True}, {}]
detect.mark_reread(t, ["ĐI ĐI", "ĐI ĐI"], "vi")
check(not t[0].get("reread_only") and t[1].get("reread_only") and t[1]["doubt"],
      "a block the reader already doubted stays a plain doubt; one marked for the second reading alone is reread_only")

# ---- the logo rule: a doubtful reading outside balloons hints at a drawn logo, a block marked for its source alone not
art = np.full((600, 800, 3), 255, np.uint8)
art[0:220, 50:750] = (20, 20, 20)                          # light letters on a dark band, a box 210 px high
art[60:160, 100:700] = (250, 250, 250)
sizes = {1: 22.0, 2: 22.0, 3: 24.0, 4: 22.0}                # its letters measured at the page's usual size


def logo_with(doubt, only):
    us = [{"id": 1, "blocks": [1], "bubble": None, "kind": "text", "bbox": [50, 0, 750, 210], "src": "ĐI ĐI"},
          {"id": 2, "blocks": [2, 3, 4], "bubble": None, "kind": "text", "bbox": [100, 450, 700, 480], "src": "Một dòng chữ"}]
    bl = [{"id": 1, "kind": "text", "doubt": True} if doubt else {"id": 1, "kind": "text"}] + \
         [{"id": i, "kind": "text"} for i in (2, 3, 4)]
    detect.mark_units(art, us, bl, None, sizes, panels=[], src="vi", reread_only=only)
    return us[0].get("keep_why") == "logo"


check(logo_with(True, set()) and not logo_with(False, set()),
      "a short decorated piece whose reading the reader doubted starts as a logo (kept as drawn); undoubted it does not")
check(not logo_with(True, {1}), "doubtful only because its source has every block read again: no logo hint")

# ---- what a second reading does with a Vietnamese block: the model's reading replaces the OCR's, kept as src_ocr
lay = {"blocks": [{"id": 1, "bbox": [0, 0, 80, 40], "src": "Me oi, cho con!", "doubt": True},
                  {"id": 2, "bbox": [0, 50, 80, 90], "src": "Di dau the?", "doubt": True}],
       "units": [{"blocks": [1, 2], "src": "Me oi, cho con! Di dau the?"}]}
n = translate.apply_reread(lay, {1: "Mẹ ơi, chờ con!", 2: ""}, "vi")
b1, b2 = lay["blocks"]
check(n == 1 and b1["src"] == "Mẹ ơi, chờ con!" and b1["src_ocr"] == "Me oi, cho con!" and b2["src"] == "Di dau the?",
      f"vi: the second reading replaces the OCR's; an empty answer keeps the OCR's reading ({n}, {b1}, {b2})")
check(lay["units"][0]["src"] == "Mẹ ơi, chờ con! Di dau the?" and not any("doubt" in b for b in lay["blocks"]),
      "the piece's text is rebuilt from its blocks, and the marks are gone")

# ---- the script checks know the six's letters
vi = "Mẹ ơi, đợi con với! Ừ, được rồi."
c = checks.counts(vi)
check(c["latin"] == sum(ch.isalpha() for ch in vi) and not c["cyrillic"],
      f"Vietnamese tone letters (ạ ợ ừ ồ …) count as Latin letters ({c})")
check(all(checks._latin_letter(ch) for ch in "ẹơợừồđ") and not checks._latin_letter("ї"), "…one by one too")
check(checks.counts("Їжак ґанок є")["cyrillic"] == 10, "Ukrainian letters (ї ґ є) count as Cyrillic")
for lang, word in (("fr", "où"), ("it", "sì"), ("pl", "ty"), ("id", "ya"), ("vi", "ừ"), ("vi", "ơi"), ("uk", "ні")):
    check(not checks.junk_source(word, lang), f"{lang}: the short word {word!r} is lettering, not a speck")
for lang in ("fr", "it", "pl", "id", "vi"):
    check(checks.junk_source("qx", lang), f"{lang}: two letters that are no word ('qx') are still junk")
for lang, text, want in (("fr", "BOUM!", True), ("fr", "VLAN", True), ("fr", "Attends!", False), ("fr", "ATTENDS!", False),
                         ("it", "SBAM", True), ("it", "BASTA!", False), ("pl", "TRZASK", True), ("pl", "ŁUP!", True),
                         ("pl", "STÓJ!", False), ("id", "DUAR", True), ("id", "TOLONG!", False), ("vi", "RẦM", True),
                         ("vi", "ĐOÀNG!", True), ("vi", "CHẠY!", False), ("uk", "ГУП", True), ("uk", "ТРІСЬ!", True),
                         ("uk", "СТІЙ!", False), ("uk", "Гей!", False)):
    check(detect.sound_word(text, lang) is want, f"{lang}: {text!r} is {'a sound effect' if want else 'dialogue'}")

# ---- the two new readers on rendered lettering (skipped without the model files)
LINES = {
    "pl": ["Zaczekaj, jeszcze nie skończyłem kawy!", "Gdzie się podział klucz od skrzynki?",
           "Źle się czuję, chyba zjadłem za dużo.", "Dziękuję, to bardzo miłe z twojej strony.",
           "Żółw idzie powoli, ale zawsze dochodzi.", "Słyszysz ten dźwięk za ścianą?",
           "Nie martw się, uda nam się razem.", "Hej! Oddaj mi natychmiast moje śniadanie!",
           "Pociąg odjeżdża za minutę, pośpiesz się!", "Mój brat już śpi, bądź cicho.",
           "Ćma wleciała przez otwarte okno.", "Łąka była pełna kwiatów i pszczół."],
    "uk": ["Зачекай, я ще не допив каву!", "Де подівся ключ від скриньки?", "Мені це зовсім не заважає.",
           "Сьогодні вранці дуже холодно.", "Ти бачив хлопця біля вікна?", "Їжак сховався під ґанком.",
           "Не хвилюйся, ми впораємося разом.", "Гей! Негайно віддай мій сніданок!",
           "Потяг їде за хвилину, поспішай!", "Мій брат уже спить, тихіше.",
           "Є ще одна ідея, слухай уважно.", "Яка чудова погода сьогодні!"],
}
FACES = {"pl": [("ComicNeue-Bold.ttf", False), ("Bangers-Regular.ttf", True)],      # (file, capitals only)
         "uk": [("BalsamiqSans-Bold.ttf", False), ("RussoOne-Regular.ttf", False)]}
READERS = {"pl": ("paddle-latin", "paddle-en"), "uk": ("paddle-cyr", "paddle-ru")}   # the new one, the one it replaces


def wrap(text, per_line):
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > per_line:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + ([cur] if cur else [])


def render(lines, font_path, size, style="white"):
    """A crop as the worker cuts it (tests/test_ocr_paddle.py render): the text block + a margin of 0.06 x its long side
    + 2 px; "white" on white, "bubble" in a drawn balloon on screentone, "whole" the same balloon, the crop holding all."""
    f = ImageFont.truetype(font_path, size)
    gap = int(size * 0.3)
    boxes = [f.getbbox(t) for t in lines]
    top = min(b[1] for b in boxes)
    lh = max(b[3] for b in boxes) - top
    tw, th = max(b[2] - b[0] for b in boxes), lh * len(lines) + gap * (len(lines) - 1)
    pad = int(max(tw, th) * 0.8) + 40
    W, H = tw + 2 * pad, th + 2 * pad
    if style == "white":
        im = Image.new("RGB", (W, H), "white")
    else:
        a = np.full((H, W), 235, np.uint8)
        a[(np.add.outer(np.arange(H), np.arange(W)) % 6) < 2] = 170
        im = Image.fromarray(a).convert("RGB")
    d = ImageDraw.Draw(im)
    cx, cy = pad + tw / 2, pad + th / 2
    ex, ey = tw * 0.62 + size, th * 0.72 + size
    if style != "white":
        d.ellipse((cx - ex, cy - ey, cx + ex, cy + ey), fill="white", outline="black", width=max(2, size // 8))
    for i, (t, b) in enumerate(zip(lines, boxes)):
        d.text((pad + (tw - (b[2] - b[0])) / 2 - b[0], pad + i * (lh + gap) - top), t, font=f, fill=(0, 0, 0))
    if style == "whole":
        m = 0.12 * max(ex, ey) + 2
        box = (cx - ex - m, cy - ey - m, cx + ex + m, cy + ey + m)
    else:
        m = 0.06 * max(tw, th) + 2
        box = (pad - m, pad - m, pad + tw + m, pad + th + m)
    return im.crop(tuple(int(round(v)) for v in box))


def cases(lang, seed):
    """Each face x size band (14-20, 22-32, 34-48) x 1..4 lines x mixed case / ALL CAPS, one crop each."""
    rng = random.Random(seed)
    out = []
    for f, caps_only in FACES[lang]:
        for bi, band in enumerate(((14, 20), (22, 32), (34, 48))):
            for nl in (1, 2, 3, 4):
                for caps in (False, True):
                    size = rng.randint(*band)
                    lines = wrap(" ".join(rng.sample(LINES[lang], 2)), rng.randint(10, 18))[:nl]
                    if caps or caps_only:
                        lines = [t.upper() for t in lines]
                    out.append((lines, os.path.join(FONTS, f), size, caps or caps_only, ("white", "bubble", "whole")[(nl + bi) % 3]))
    return out


def edist(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def nospace(s):
    return "".join(unicodedata.normalize("NFC", s).split())


def accuracy(rows):
    """1 - (edit distance / reference length) over all rows [(ref, hyp)], spaces ignored (OCR spacing is not judged)."""
    e = sum(edist(nospace(r), nospace(h)) for r, h in rows)
    return 1 - e / max(1, sum(len(nospace(r)) for r, _ in rows))


STRIP = str.maketrans({"ł": "l", "Ł": "L"})


def unmark(s):
    s = unicodedata.normalize("NFD", s.translate(STRIP))
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def marks_right(rows):
    """The share of the reference's marked letters (ą ę ł ż …, й ї ґ …) read as that letter, in either case (aligned on
    the unmarked strings, so a letter read without its mark counts as wrong, not as missing; the case is the accuracy's
    business, not the marks')."""
    tot = ok = 0
    for r, h in rows:
        r, h = nospace(r).casefold(), nospace(h).casefold()
        mk = [ch.isalpha() and unmark(ch) != ch for ch in r]
        tot += sum(mk)
        ur, uh = unmark(r), unmark(h)
        if len(ur) != len(r) or len(uh) != len(h):
            continue
        for a, b, n in difflib.SequenceMatcher(None, ur, uh, autojunk=False).get_matching_blocks():
            ok += sum(1 for k in range(n) if mk[a + k] and r[a + k] == h[b + k])
    return ok / tot if tot else 1.0


def needed(engine):
    return [os.path.join(MODELS, "ocr", d, f) for d in ("paddle-det", engine) for f in ("inference.onnx", "inference.yml")]


# measured 2026-12-17 on this very set (seeds 21 / 22; the older reader on the same crops in brackets): pl paddle-latin
# 0.936 (paddle-en 0.922), marks right in mixed case 0.971, in capitals 0.531; uk paddle-cyr 0.964 (paddle-ru 0.955),
# every mark right.
# Each bar sits a little under its measure.
BARS = {"pl": {"acc": 0.92, "mixed_marks": 0.94}, "uk": {"acc": 0.95, "marks": 0.97}}
for lang, seed in (("pl", 21), ("uk", 22)):
    new_e, old_e = READERS[lang]
    if not all(os.path.isfile(f) for f in needed(new_e)):
        print(f"skipped: {lang} on rendered lettering ({new_e} not installed in {MODELS})")
        continue
    rd = ocr.load(new_e, MODELS)
    letters = "ąęłńóśźżć" if lang == "pl" else "іїєґ"
    check(all(ch in rd.chars and ch.upper() in rd.chars for ch in letters),
          f"{new_e}: its dictionary holds every {lang} letter in both cases ({letters})")
    cs = cases(lang, seed)
    crops = [render(l, fp, s, st) for l, fp, s, caps, st in cs]
    blocks_in = [{"kind": "text", "bbox": [0, 0, 1, 1], "vertical": False}] * len(crops)
    t0 = time.time()
    got = rd(crops, blocks_in)
    dt = (time.time() - t0) / len(crops)
    rows = [(" ".join(c[0]), g) for c, g in zip(cs, got)]
    mixed = [r for r, c in zip(rows, cs) if not c[3]]
    caps = [r for r, c in zip(rows, cs) if c[3]]
    a, mm, mc = accuracy(rows), marks_right(mixed), marks_right(caps)
    print(f"{lang} {new_e}: {len(crops)} crops, {dt:.3f} s per crop, accuracy {a:.4f}, marks right: mixed case {mm:.3f}, "
          f"capitals {mc:.3f}")
    worst = sorted(((edist(nospace(r), nospace(h)) / max(1, len(nospace(r))), i) for i, (r, h) in enumerate(rows)),
                   reverse=True)[:3]
    for e, i in worst:
        if e > 0:
            print(f"  worst {e:.2f}: {rows[i][0]!r} -> {rows[i][1]!r} ({os.path.basename(cs[i][1])}, {cs[i][2]} px, {cs[i][4]})")
    check(a >= BARS[lang]["acc"], f"{lang} {new_e}: character accuracy {a:.4f} >= {BARS[lang]['acc']}")
    if lang == "pl":
        check(mm >= BARS["pl"]["mixed_marks"], f"pl: marks right in mixed case {mm:.3f} >= {BARS['pl']['mixed_marks']}")
        check(mc < mm, f"pl: in capitals the marks are read worse ({mc:.3f} < {mm:.3f}): why its blocks in capitals are "
                       "read again by the translator model (langs reread 'caps')")
    else:
        check(min(mm, mc) >= BARS["uk"]["marks"], f"uk: marks right {mm:.3f} / {mc:.3f} >= {BARS['uk']['marks']}")
    if all(os.path.isfile(f) for f in needed(old_e)):
        got_old = ocr.load(old_e, MODELS)(crops, blocks_in)
        b = accuracy([(r, g) for (r, _), g in zip(rows, got_old)])
        print(f"{lang} {old_e} on the same crops: accuracy {b:.4f}")
        check(a > b, f"{lang}: {new_e} reads it better than {old_e} ({a:.4f} > {b:.4f}): why it comes first in the chain")

check.done()
