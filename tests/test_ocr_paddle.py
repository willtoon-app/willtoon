# SPDX-License-Identifier: AGPL-3.0-only
"""paddle-ko / paddle-en OCR engines (worker/ocr.py + worker/paddle_ocr.py) on made-up lettering rendered with PIL: invented
everyday Korean / English lines, 1-5 lines per crop, 14-48 px, on white and in drawn balloons on a screentone page. CPU, about
a minute. Without the model files only the checks of the whole-page pass on made-up line boxes run. Scratch: $TRANSAPP_TEST_TMP/ocr, else <repo>/data/test_tmp/ocr.
Run:
python tests/test_ocr_paddle.py"""
import os
import random
import subprocess
import sys
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

REPO = pagekit.REPO
MODELS = os.path.abspath(os.environ.get("TRANSAPP_MODELS") or os.path.join(REPO, "models"))   # TRANSAPP_MODELS: the installed folder
FONTS = os.path.join(REPO, "fonts")
SCRATCH = os.path.join(os.environ.get("TRANSAPP_TEST_TMP") or os.path.join(REPO, "data", "test_tmp"), "ocr")
NEEDED = [os.path.join(MODELS, "ocr", d, f) for d in ("paddle-det", "paddle-ko", "paddle-en") for f in ("inference.onnx", "inference.yml")]
from transapp.worker import paddle_ocr  # noqa: E402
from transapp.worker import detect  # noqa: E402

check = Checker()


# ---- page_lines on a page of very many lines: sorted out in a moment; over the cap the page gives no lines at all
class Passes(paddle_ocr.PaddleReader):   # the line finder's passes stood in for: no model is loaded
    def __init__(self, lines):
        self.lines = lines

    def _page_pass(self, bgr, k):
        return list(self.lines)


def grid_lines(n, twice=False):
    out = []
    for i in range(n):
        x, y = 20.0 + 70 * (i % 50), 20.0 + 30 * (i // 50)
        out.append((x, y, x + 50, y + 20, "가나다라", 0.9 + (i % 7) / 100.0, 0.0, None))
        if twice:   # the same line found again at the other scale, a little shifted and less sure
            out.append((x + 2, y + 1, x + 52, y + 21, "가나다라", 0.5, 0.0, None))
    return out


wide = np.zeros((2400, 1600, 3), np.uint8)   # (as wide as PAGE_WIDTH: one pass)
t0 = time.time()
got = Passes(grid_lines(1900, twice=True)).page_lines(wide)
took = time.time() - t0
check(len(got) == 1900 and all(r[5] >= 0.9 for r in got) and took < 5.0,
      f"page_lines: 3,800 found lines, each one twice: 1,900 kept, the surer reading of each, in {took:.2f} s ({len(got)})")
t0 = time.time()
check(Passes(grid_lines(paddle_ocr.PAGE_LINES + 1)).page_lines(wide) == [] and time.time() - t0 < 2.0,
      "page_lines: more lines than a comic page can have: no lines, at once")
got = Passes([(10.0, 10.0, 110.0, 40.0, "A", 0.9, 0.0, None), (20.0, 12.0, 60.0, 38.0, "B", 0.8, 0.0, None),
              (300.0, 10.0, 400.0, 40.0, "C", 0.7, 0.0, None)]).page_lines(wide)
check([r[4] for r in got] == ["A", "C"], f"page_lines: a line inside a surer one is dropped, a line apart stays ({[r[4] for r in got]})")


# ---- one band of very many found lines, some of them upper and lower halves listed last: sorted in a moment
def kb(x, y, w, h, pad=2.0):   # a (box, kernel) pair as the line finder gives it
    k = np.float32([[x, y], [x + w, y], [x + w, y + h], [x, y + h]])
    return np.float32([[x - pad, y - pad], [x + w + pad, y - pad], [x + w + pad, y + h + pad], [x - pad, y + h + pad]]), k


def band_lines(singles, halves):
    """`singles` lone lines on a grid of 25 x 40 slots, then `halves` lines found as an upper and a lower half."""
    out = []
    for s in range(singles + halves):
        x, y = 20.0 + 64 * (s % 25), 10.0 + 19 * (s // 25)
        out += [kb(x, y, 40, 5), kb(x, y + 6, 40, 5)] if s >= singles else [kb(x, y, 40, 10)]
    return out


class Bands(paddle_ocr.PaddleReader):   # the line finder and the recogniser stood in for: the pass itself runs
    def __init__(self, lines):
        self.lines, self.calls = lines, 0

    def find_lines(self, bgr, up=None, long_side=None, pad=None):
        self.calls += 1
        return list(self.lines)

    def cut(self, bgr, box):
        return np.zeros((10, 40, 3), np.uint8)

    def recognise(self, pics):
        return [("가나다", 0.95)] * len(pics)


band = np.zeros((800, 1600, 3), np.uint8)   # one band, one pass
t0 = time.time()
got = Bands(band_lines(960, 20)).page_lines(band)
took = time.time() - t0
check(len(got) == 980 and took < 1.0, f"page pass: 1,000 lines in one band, 20 upper / lower halves listed last: 980 lines in {took:.2f} s ({len(got)})")
tall = np.zeros((19 * 640 + 160, 1600, 3), np.uint8)   # 19 bands
many = Bands(band_lines(paddle_ocr.PAGE_LINES // 10 + 1, 0))   # in each band: the tenth band passes the cap
t0 = time.time()
check(many.page_lines(tall) == [] and many.calls == 10 and time.time() - t0 < 2.0,
      f"page pass: more found lines than PAGE_LINES: no lines, the bands after the cap not looked at ({many.calls} bands)")


def join_by_restart(lines):   # the plain form of the join: start over after every join
    lines = list(lines)
    changed = True
    while changed:
        changed = False
        for i in range(len(lines)):
            x0, y0, x1, y1 = paddle_ocr._aabb(lines[i][1])
            for j in range(i + 1, len(lines)):
                u0, v0, u1, v1 = paddle_ocr._aabb(lines[j][1])
                if max(v0 - y1, y0 - v1) <= paddle_ocr.SPLIT_GAP * min(y1 - y0, v1 - v0) \
                        and min(x1, u1) - max(x0, u0) >= 0.7 * min(x1 - x0, u1 - u0):
                    lines = [x for n, x in enumerate(lines) if n not in (i, j)] \
                        + [(paddle_ocr._union([lines[i][0], lines[j][0]]), paddle_ocr._union([lines[i][1], lines[j][1]]))]
                    changed = True
                    break
            if changed:
                break
    return lines


def same(a, b):   # the same lines, in any order (order_lines sorts them afterwards)
    a, b = (sorted(x, key=lambda bk: paddle_ocr._aabb(bk[1])) for x in (a, b))
    return len(a) == len(b) and all(np.allclose(np.sort(p[1], 0), np.sort(q[1], 0), atol=0.01) for p, q in zip(a, b))


rng = random.Random(7)
alike = True
for _ in range(40):   # small blocks: lines, some found as two or three stacked pieces, in shuffled order
    ls = []
    for r in range(rng.randint(1, 6)):
        x, y, w = rng.uniform(0, 40), 30.0 * r, rng.uniform(40, 160)
        cuts = rng.choice([1, 1, 2, 3])
        ls += [kb(x + rng.uniform(-3, 3), y + 7 * c, w, 6.5 - 0.5 * (cuts > 1)) for c in range(cuts)]
    rng.shuffle(ls)
    alike &= same(paddle_ocr._join_split(ls), join_by_restart(ls))
three = [kb(0, 0, 50, 6), kb(200, 0, 50, 12), kb(2, 7, 48, 6), kb(1, 14, 49, 6)]
j3 = paddle_ocr._join_split(three)
check(alike and len(j3) == 2 and np.allclose(j3[0][1], three[1][1]) and np.allclose(paddle_ocr._aabb(j3[1][1])[1:4:2], (0.0, 20.0), atol=0.01),
      "join of stacked halves: the same joins as starting over after each join; three pieces one line, a line apart stays first")
t0 = time.time()
late = band_lines(960, 20)
joined = paddle_ocr._join_split(late)
check(len(joined) == 980 and time.time() - t0 < 0.5, f"join of stacked halves: 20 joins late in 1,000 lines at once ({len(joined)})")


# ---- a block of thin ink has no column to measure: the column split must leave it whole, not crash (made-up pictures)
class _PaddleLike:
    """A reader the split is asked about: the column split only checks that it has page_lines."""
    def page_lines(self, *a, **k):
        return []
_thin = Image.new("L", (300, 150), 255)
ImageDraw.Draw(_thin).line([(5, 10), (290, 140)], fill=0, width=1)   # one 1-px sloping line
_ticks = Image.new("L", (900, 800), 255)
_dt = ImageDraw.Draw(_ticks)
for _x in range(5, 895, 12):                                          # short 1-px ticks, 8 px tall
    for _y in range(5, 795, 30):
        _dt.line([(_x, _y), (_x, _y + 7)], fill=0, width=1)
for _name, _pic, _box in (("a 1-px sloping line", _thin, (0, 0, 300, 150)),
                          ("a field of 1-px ticks", _ticks, (0, 0, 900, 800))):
    _threw = None
    try:
        _m = detect._column_ink(_pic, _box)
        _bands = detect.column_bands(_pic, _box, "zh-hant")
        _cols = detect.block_columns(_pic, _box, "zh-hant", _PaddleLike())
        _out = detect.split_columns(_pic, [{"bbox": list(_box), "text": "x", "vertical": False}],
                                    "zh-hant", "paddle-ocr", _PaddleLike())
    except Exception as _e:      # noqa: BLE001 - the point of the test is that nothing is raised
        _threw = _e
    check(_threw is None, f"a block of thin ink ({_name}) does not crash the column split ({_threw!r})")
    # the sloping line leaves nothing to measure (None); the ticks are measurable but are no balloon of columns, so either way
    # the block must come back whole and with no column doubt
    check(not _cols and [u["bbox"] for u in _out] == [list(map(float, _box))] and not _out[0].get("column_gap")
          and (_m is None or _bands == 0),
          f"…and it is left whole ({_name}: bands={_bands}, columns={_cols})")

if not all(os.path.isfile(f) for f in NEEDED):
    print("(model files missing: the readings of rendered lettering are skipped)")
    check.done()

# MissedText slice 4c: a short reading is doubtful even at a high score (a name misread with confidence is the worst case:
# it needs no repair and so gets none). Here the reader is only loaded (not run) — the readings themselves are tested
# further down — so the rule is exercised on the shape `PaddleReader.read` hands `doubtful`: kept [(text, score, box)].
from transapp.worker import ocr  # noqa: E402

os.makedirs(SCRATCH, exist_ok=True)

KO = ["오늘 점심은 뭐 먹을까?", "비가 와서 우산을 챙겼어.", "잠깐만, 열쇠를 어디 뒀더라?", "버스가 벌써 떠났네!",
      "내일 아침 일찍 만나자.", "이 케이크 정말 맛있다!", "숙제는 다 끝냈어?", "창문 좀 닫아 줄래?",
      "고양이가 또 상자에 들어갔어.", "주말에 같이 산책 갈래?", "전화가 계속 울리잖아.", "괜찮아, 천천히 해도 돼.",
      "커피 한 잔 더 마실래요?", "길을 잃은 것 같아요.", "지금 몇 시야?", "엘리베이터가 고장 났대.",
      "도서관은 여섯 시에 닫아요.", "우리 강아지 이름은 콩이야.", "냉장고에 우유가 없어!", "다음 역에서 내려야 해.",
      "자전거 바퀴에 바람이 빠졌어.", "생일 축하해, 민지야!", "시험이 생각보다 쉬웠어.", "불 좀 꺼 줄래?",
      "어제 본 영화 어땠어?", "조금만 기다려, 거의 다 왔어!", "아무도 파티 얘기를 안 해 줬어.", "조심해, 여기 미끄러워!"]
EN = ["Where did I leave my keys?", "The bus is already gone!", "Let's meet early tomorrow.", "This cake is really good.",
      "Did you finish your homework?", "Can you close the window?", "The cat climbed into the box again.",
      "Want to go for a walk this weekend?", "My phone keeps ringing.", "It's fine, take your time.", "Another cup of coffee?",
      "I think we're lost.", "What time is it now?", "The elevator is broken again.", "The library closes at six.",
      "We're out of milk!", "We get off at the next stop.", "My bike has a flat tire.", "Happy birthday, Mina!",
      "The test was easier than I thought.", "Could you turn off the light?", "How was the movie last night?",
      "Hold on, I'm almost there!", "Nobody told me about the party.", "Look out, it's slippery here!"]


def sys_font(name):
    for root, _, files in os.walk("/usr/share/fonts"):
        if name in files:
            return os.path.join(root, name)
    return None


def font_files(lang):
    if lang == "ko":
        out = {"Gaegu-Regular": os.path.join(FONTS, "Gaegu-Regular.ttf"), "Gaegu-Bold": os.path.join(FONTS, "Gaegu-Bold.ttf")}
        for n in ("NanumSquareRoundB.ttf", "NanumBarunGothicBold.ttf"):
            p = sys_font(n)
            if p:
                out[n[:-4]] = p
    else:
        out = {"ComicNeue-Bold": os.path.join(FONTS, "ComicNeue-Bold.ttf"), "Bangers": os.path.join(FONTS, "Bangers-Regular.ttf")}
    return {k: v for k, v in out.items() if os.path.isfile(v)}


def wrap(text, per_line):
    lines, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > per_line:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    return lines + ([cur] if cur else [])


def render(lines, font_path, size, style="white", fg=(0, 0, 0)):
    """A crop as the worker cuts it: the text block + a margin of 0.06 x its long side + 2 px ("white": on white; "bubble": in a
    drawn balloon on a screentone page; "whole": the same balloon, the crop holding all of it)."""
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
        d.text((pad + (tw - (b[2] - b[0])) / 2 - b[0], pad + i * (lh + gap) - top), t, font=f, fill=fg)
    if style == "whole":
        m = 0.12 * max(ex, ey) + 2
        box = (cx - ex - m, cy - ey - m, cx + ex + m, cy + ey + m)
    else:
        m = 0.06 * max(tw, th) + 2
        box = (pad - m, pad - m, pad + tw + m, pad + th + m)
    return im.crop(tuple(int(round(v)) for v in box))


def cases(lang, seed):
    """Every font x size band (14-20, 22-32, 34-48) x 1..5 lines, one crop each."""
    rng = random.Random(seed)
    pool = KO if lang == "ko" else EN
    out = []
    for fname, fpath in font_files(lang).items():
        for bi, band in enumerate(((14, 20), (22, 32), (34, 48))):
            for nl in (1, 2, 3, 4, 5):
                size = rng.randint(*band)
                lines = wrap(" ".join(rng.sample(pool, 2)), rng.randint(7, 11) if lang == "ko" else rng.randint(10, 18))[:nl]
                if lang == "en" and (fname == "Bangers" or rng.random() < 0.5):
                    lines = [t.upper() for t in lines]
                out.append((lines, fname, fpath, size, ("white", "bubble", "whole")[(nl + bi) % 3]))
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
    return "".join(s.split())


def accuracy(rows):
    """1 - (edit distance / reference length) over all rows [(ref, hyp)], spaces ignored (OCR spacing is not judged)."""
    e = sum(edist(nospace(r), nospace(h)) for r, h in rows)
    return 1 - e / max(1, sum(len(nospace(r)) for r, _ in rows))


# ---- engine table: installed / pick / heavy imports
empty = os.path.join(SCRATCH, "no_models")
os.makedirs(empty, exist_ok=True)
inst = ocr.installed(MODELS)
check(inst["paddle-ko"] and inst["paddle-en"], f"paddle-ko and paddle-en installed with the real models folder ({inst})")
check(ocr.installed(empty) == {"manga-ocr": False, "paddle-ko": False, "paddle-en": False, "paddle-ru": False,
                               "paddle-latin": False, "paddle-cyr": False, "vlm": True},
      "empty models folder: paddle engines not installed")
half = os.path.join(SCRATCH, "rec_only")
os.makedirs(os.path.join(half, "ocr", "paddle-ko"), exist_ok=True)
for f in ("inference.onnx", "inference.yml"):
    open(os.path.join(half, "ocr", "paddle-ko", f), "w").close()
check(not ocr.installed(half)["paddle-ko"], "a recogniser without the line finder (paddle-det) is not installed")
check(ocr.pick("ko", "", MODELS) == "paddle-ko" and ocr.pick("en", "", MODELS) == "paddle-en",
      "pick: ko -> paddle-ko, en -> paddle-en")
check(ocr.pick("ko", "", empty) == "vlm" and ocr.pick("en", "paddle-en", empty) == "vlm", "pick without models: vlm")
r = subprocess.run([sys.executable, "-c", "import sys, transapp.worker.ocr; print('onnxruntime' in sys.modules, 'cv2' in sys.modules)"],
                   capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=REPO), timeout=120)
check(r.returncode == 0 and r.stdout.split() == ["False", "False"],
      f"importing worker.ocr imports neither onnxruntime nor cv2 ({r.stdout.strip()!r} {r.stderr.strip()[-200:]!r})")
try:
    ocr.load("paddle-en", empty)
    check(False, "load without models raises")
except NotImplementedError as e:
    check("ocr/paddle-en" in str(e), "load without models: ModelMissing naming the folder")

# ---- load (sessions once) + the dictionary / class count
t = time.time()
readers = {"ko": ocr.load("paddle-ko", MODELS), "en": ocr.load("paddle-en", MODELS)}

# ---- MissedText slice 4c: a short reading gets a second reading even at a high score
def _line_box(n, h=40):
    """A line box of the shape a reader gives: n letters wide (a letter is about 0.55 x the line height)."""
    return np.array([[0, 0], [n * h * 0.55, 0], [n * h * 0.55, h], [0, h]], np.float32)


def _read(text, score=0.99):
    return {"kept": [(text, score, _line_box(len(text)))]}


check(paddle_ocr.doubtful(_read("미나", 0.94), 400, 60, "ko"),
      "a short Korean name read with confidence-but-not-cleanly (0.94) is read again")
check(not paddle_ocr.doubtful(_read("미나", 0.99), 400, 60, "ko"),
      "…a cleanly read one (0.99) is trusted: clean short lettering is not sent to the model again")
check(paddle_ocr.doubtful(_read("가자!!", 0.90), 400, 60, "ko"), "…and so is a short shout read at 0.90")
check(not paddle_ocr.doubtful(_read("안녕하세요반갑습니다", 0.94), 400, 60, "ko"),
      "…while a long reading at 0.94 is not: its length is its own evidence")
check(paddle_ocr.doubtful(_read("Hi", 0.5), 400, 60, "en"), "a low score still doubts a short English line")
check(not paddle_ocr.doubtful(_read("SEE YOU TOMORROW MORNING", 0.99), 400, 60, "en"),
      "and a long clean English line is not read again")
load_s = time.time() - t
print(f"load both engines: {load_s:.2f} s")
for lang, n in (("ko", 11947), ("en", 18710)):
    rd = readers[lang]
    out_n = rd.rec.run(None, {rd.rec_in: np.zeros((1, 3, 48, 320), np.float32)})[0].shape[-1]
    check(len(rd.chars) == out_n == n and rd.chars[0] == "" and rd.chars[-1] == " ",
          f"{lang}: blank + {len(rd.chars) - 2} dictionary characters + space = {len(rd.chars)} = the model's {out_n} classes")
check(readers["ko"].joiner == " " and readers["en"].joiner == " ", "lines joined with SOURCES[src].joiner (a space)")

# ---- accuracy on rendered crops
BARS = {"ko": 0.96, "en": 0.99}   # measured 2026-11-24 on this set: ko 0.974, en 0.999
for lang, seed in (("ko", 7), ("en", 8)):
    cs = cases(lang, seed)
    crops = [render(l, fp, s, st) for l, fn, fp, s, st in cs]
    t = time.time()
    got = readers[lang](crops, [{"kind": "text", "bbox": [0, 0, 1, 1], "vertical": False}] * len(crops))
    dt = time.time() - t
    check(len(got) == len(crops) and all(isinstance(g, str) for g in got), f"{lang}: one string per crop ({len(got)})")
    rows = [(" ".join(c[0]), g) for c, g in zip(cs, got)]
    acc = accuracy(rows)
    print(f"{lang}: {len(crops)} crops, {dt / len(crops):.3f} s per crop, character accuracy {acc:.4f}")
    for key, sel in (("font", lambda c: c[1]), ("size", lambda c: "14-20" if c[3] <= 20 else "22-32" if c[3] <= 32 else "34-48"),
                     ("lines", lambda c: "1" if len(c[0]) == 1 else "2-5"), ("style", lambda c: c[4])):
        groups = {}
        for c, row in zip(cs, rows):
            groups.setdefault(sel(c), []).append(row)
        print(f"  by {key}: " + ", ".join(f"{k} {accuracy(v):.3f}" for k, v in sorted(groups.items())))
    if lang == "en":
        ci = 1 - sum(edist(nospace(r).lower(), nospace(h).lower()) for r, h in rows) / sum(len(nospace(r)) for r, _ in rows)
        print(f"  case-insensitive {ci:.4f}")
    bad = sorted(((edist(nospace(r), nospace(h)) / max(1, len(nospace(r))), i) for i, (r, h) in enumerate(rows)), reverse=True)[:3]
    for e, i in bad:
        if e > 0:
            crops[i].save(os.path.join(SCRATCH, f"worst_{lang}_{i:02d}.png"))
            print(f"  worst {e:.2f}: {rows[i][0]!r} -> {rows[i][1]!r} ({cs[i][1]}, {cs[i][3]} px, {cs[i][4]})")
    check(acc >= BARS[lang], f"{lang}: character accuracy {acc:.4f} >= {BARS[lang]}")

# ---- line order: top to bottom
for lang, font, lines in (("ko", "NanumSquareRoundB", ["버스가 벌써 떠났네!", "지금 몇 시야?", "냉장고에 우유가 없어!"]),
                          ("en", "ComicNeue-Bold", ["FIRST LINE HERE", "THEN THE SECOND", "AND THE LAST ONE"])):
    fp = font_files(lang).get(font) or list(font_files(lang).values())[0]
    got = readers[lang]([render(lines, fp, 26, "bubble")])[0]
    pos = [nospace(got).find(nospace(t)) for t in lines]
    check(all(p >= 0 for p in pos) and pos == sorted(pos), f"{lang}: lines read top to bottom ({got!r})")
for lang, font, lines in (("ko", "NanumBarunGothicBold", ["창문 좀 닫아 줄래?", "숙제는 다 끝냈어?", "지금 몇 시야?"]),
                          ("en", "ComicNeue-Bold", ["CAN YOU CLOSE", "THE WINDOW? MY", "PHONE KEEPS RINGING."])):
    fp = font_files(lang).get(font) or list(font_files(lang).values())[0]
    tilted = render(lines, fp, 24, "white").rotate(15, expand=True, fillcolor="white", resample=Image.BICUBIC)
    got = readers[lang]([tilted])[0]
    a = accuracy([(" ".join(lines), got)])
    check(a >= 0.9, f"{lang}: a block tilted 15 degrees reads in order (accuracy {a:.3f}: {got!r})")
fp = font_files("en")["ComicNeue-Bold"]
f = ImageFont.truetype(fp, 24)
im = Image.new("RGB", (420, 90), "white")
d = ImageDraw.Draw(im)
d.text((10, 10), "LEFT", font=f, fill="black")
d.text((260, 12), "RIGHT", font=f, fill="black")
d.text((10, 52), "BELOW", font=f, fill="black")
got = readers["en"]([im])[0]
check(nospace(got) == "LEFTRIGHTBELOW", f"en: same row left to right, then the next row ({got!r})")

# ---- empty / blank / tiny / no-text crops
rng = np.random.default_rng(3)
noise = Image.fromarray(rng.integers(0, 256, (150, 150, 3), dtype=np.uint8))
shape = Image.new("RGB", (200, 160), "white")
d = ImageDraw.Draw(shape)
d.ellipse((20, 20, 180, 140), outline="black", width=4)
d.line((20, 80, 180, 80), fill="black", width=3)
d.polygon([(100, 30), (130, 120), (70, 120)], outline="black", width=3)
specials = [Image.new("RGB", (0, 0)), Image.new("RGB", (200, 100), "white"), Image.new("RGB", (4, 3), "black"),
            Image.new("RGB", (300, 60), (40, 40, 40)), noise, shape]
for rd_lang in ("ko", "en"):
    got = readers[rd_lang](specials)
    check(len(got) == len(specials) and got[:4] == ["", "", "", ""],
          f"{rd_lang}: empty, blank white, tiny and plain dark crops read '' ({got[:4]})")
    check(len(nospace(got[4])) <= 2 and len(nospace(got[5])) <= 2, f"{rd_lang}: noise / a drawn shape read (near) nothing ({got[4:]!r})")
check(readers["ko"]([]) == [], "no crops -> []")

# ---- doubtful readings (read again by the translator model): the signs, on made-up line boxes


def lbox(w, h):
    return np.array([[0, 0], [w, 0], [w, h], [0, h]], np.float32)


D = paddle_ocr.doubtful
check(not D({"kept": [("AMBUSH!", 0.99, lbox(90, 20))]}, 97, 21) and not D({"kept": [("안녕하세요", 0.97, lbox(120, 30))]}, 120, 30, "ko")
      and not D({"kept": [("A LONG LINE OF TEXT", 0.98, lbox(300, 26)), ("AND A SECOND ONE", 0.96, lbox(280, 26))]}, 310, 60),
      "doubt: clean one- and two-line readings are trusted")
check(D({"kept": []}, 200, 50) and not D({"kept": []}, 10, 8) and not D(None, 50, 50), "doubt: nothing read in a real box; a speck or a tiny crop is not")
check(D({"kept": [("WELLBAKF", 0.70, lbox(80, 30))]}, 89, 35) and D({"kept": [("GOOD LINE", 0.99, lbox(150, 24)), ("B4D L1NE", 0.6, lbox(150, 24))]}, 150, 50),
      "doubt: a weak line score")
check(D({"kept": [("BORRYT", 0.97, lbox(66, 48))]}, 66, 35) and D({"kept": [("안녕하세요반가워요", 0.97, lbox(60, 30))]}, 60, 30, "ko"),
      "doubt: a line box too narrow for its letters (stacked lines read as one)")
check(D({"kept": [("THIS", 0.99, lbox(50, 22))]}, 53, 47), "doubt: the lines cover less than half of the block (lines missed)")
check(D({"kept": [("WHOLE", 0.97, None)]}, 60, 40), "doubt: the whole crop read as one line")

# ---- whole-page search: each line's angle on request (level lettering vs a slogan tilted on an object)
LA = paddle_ocr.line_angle
rot = paddle_ocr._order_pts(np.float32([[0, 0], [100, 0], [100, 20], [0, 20]]) @ np.float32([[0.94, 0.342], [-0.342, 0.94]]))
check(LA(lbox(200, 30)) == 0.0 and abs(LA(rot) - 20) < 0.6 and abs(abs(LA(lbox(30, 200))) - 90) < 0.1 and LA(lbox(40, 35)) == 0.0,
      f"line_angle: level 0, tilted 20 ({LA(rot)}), a column +-90, a near-square box 0 (direction unknown)")
fp = font_files("ko").get("NanumSquareRoundB") or list(font_files("ko").values())[0]
fk = ImageFont.truetype(fp, 34)
pg = Image.new("RGB", (1000, 700), "white")
ImageDraw.Draw(pg).text((80, 100), "오늘 점심은 뭐 먹을까", font=fk, fill="black")
strip = Image.new("RGB", (520, 70), "white")
ImageDraw.Draw(strip).text((10, 12), "텃밭 채소에 물을 주었습니다", font=fk, fill="black")
strip = strip.rotate(-20, expand=True, fillcolor="white", resample=Image.BICUBIC)   # falling to the right
pg.paste(strip, (300, 300))
bgr = np.ascontiguousarray(np.asarray(pg)[:, :, ::-1])
plain, angled = readers["ko"].page_lines(bgr), readers["ko"].page_lines(bgr, angles=True)
check(len(plain) >= 2 and all(len(r) == 6 for r in plain) and all(len(r) == 7 for r in angled) and [r[:6] for r in angled] == plain,
      f"page_lines: 6-tuples as before, angles=True adds the angle as a 7th ({[(r[4], r[6]) for r in angled]})")
lv = [r for r in angled if r[1] < 200]
tt = [r for r in angled if r[1] >= 250]
check(lv and all(abs(r[6]) <= 3 for r in lv) and tt and all(15 <= r[6] <= 25 for r in tt),
      f"page_lines angles: the level line ~0, the line tilted 20 degrees 15-25 ({[(r[4], r[6]) for r in angled]})")

# ---- the vertical Chinese turn happens on the path detect.py takes (read(crops, detail=True, blocks=...)), not only in
# __call__: three made-up Traditional Chinese columns, read through read() with the block's vertical flag, and their line
# boxes come back in the CROP's own pixels (a column is taller than wide in the crop, not in the turned reading).
# paddle-en reads both Chinese scripts, so the "en" reader is the engine a Chinese project gets.
if all(os.path.isfile(f) for f in NEEDED):
    ftw = os.path.join(FONTS, "ResourceHanRoundedTW-Bold.ttf")
    if os.path.isfile(ftw):
        def column(chars, fp, size):
            f = ImageFont.truetype(fp, size)
            adv = int(size * 1.1)
            im = Image.new("RGB", (size + 40, adv * len(chars) + 40), "white")
            d = ImageDraw.Draw(im)
            for i, ch in enumerate(chars):
                b = f.getbbox(ch)
                d.text(((im.size[0] - (b[2] - b[0])) / 2 - b[0], 20 + i * adv - b[1]), ch, font=f, fill=(0, 0, 0))
            return im
        # a character and its other-script / variant form count as read: 裡 / 里, 沒 / 没 are the same character
        VARIANT = {"裡": "里", "裏": "里", "沒": "没", "麼": "么", "說": "说", "過": "过", "這": "这", "們": "们"}

        def checks_variant(got, want):
            return len(got) == len(want) and all(a == b or VARIANT.get(a) == b or VARIANT.get(b) == a for a, b in zip(got, want))
        zh = readers["en"]
        for txt in ("我們明天再來吧", "這裡沒有人", "快點走"):
            im = column(txt, ftw, 34)
            text, info = zh.read([im], detail=True, blocks=[{"kind": "text", "vertical": True}])[0]
            boxes = [k[2] for k in info["kept"] if k[2] is not None]
            in_crop = all(0 <= b[:, 0].min() and b[:, 0].max() <= im.size[0] and 0 <= b[:, 1].min() and b[:, 1].max() <= im.size[1]
                          for b in boxes)
            taller = bool(boxes) and all((b[:, 1].max() - b[:, 1].min()) > (b[:, 0].max() - b[:, 0].min()) for b in boxes)
            # the reading is compared by its Han characters, not by its exact glyphs: 裡 / 里 and 沒 / 没 are the same
            # character's variant forms and the recogniser may return either (measured: it returns 里 / 没 here)
            same = (len(text) == len(txt) and all(a == b for a, b in zip(text, txt))
                    or checks_variant(text, txt))
            check(same and in_crop and taller,
                  f"zh-hant column {txt!r}: read through read(detail=True, blocks) -> {text!r}, boxes in crop pixels "
                  f"({len(boxes)} box(es), a column: {taller})")
        # a horizontal Chinese block through the same call is unchanged, and the project's joiner joins its lines
        f = ImageFont.truetype(ftw, 34)
        bx = [f.getbbox(t) for t in ("我們今天", "不去學校")]
        lh = int(34 * 1.35)
        im = Image.new("RGB", (max(b[2] - b[0] for b in bx) + 40, lh * 2 + 40), "white")
        d = ImageDraw.Draw(im)
        for i, (t, b) in enumerate(zip(("我們今天", "不去學校"), bx)):
            d.text((20 - b[0], 20 + i * lh - b[1]), t, font=f, fill=(0, 0, 0))
        zh.set_joiner("")     # the PROJECT source's joiner, "" for Chinese (detect.detect sets it)
        got = zh.read([im], detail=True, blocks=[{"kind": "text", "vertical": False}])[0][0]
        check(got == "我們今天不去學校", f"a horizontal Chinese block, joined by the project's joiner (''): {got!r}")
        zh.set_joiner(" ")    # back for the tests that follow


# ---- a vertical column is sized across its reading direction, and a whole balloon of short columns is read as columns
if all(os.path.isfile(f) for f in NEEDED):
    ftw = os.path.join(FONTS, "ResourceHanRoundedTW-Bold.ttf")
    if os.path.isfile(ftw):
        def one_column(chars, size=34):
            f = ImageFont.truetype(ftw, size)
            adv = int(size * 1.1)
            im = Image.new("RGB", (size + 40, adv * len(chars) + 40), "white")
            d = ImageDraw.Draw(im)
            for i, ch in enumerate(chars):
                b = f.getbbox(ch)
                d.text(((im.size[0] - (b[2] - b[0])) / 2 - b[0], 20 + i * adv - b[1]), ch, font=f, fill=(0, 0, 0))
            return im
        def group(cols, size=34):
            f = ImageFont.truetype(ftw, size)
            adv, gap = int(size * 1.1), int(size * 1.4)
            im = Image.new("RGB", (700, 700), "white")
            d = ImageDraw.Draw(im)
            for ci, col in enumerate(cols):
                x = 400 - ci * gap
                for i, ch in enumerate(col):
                    b = f.getbbox(ch)
                    d.text((x - b[0], 120 + i * adv - b[1]), ch, font=f, fill=(0, 0, 0))
            a = np.asarray(im.convert("L")) < 128
            ys, xs = np.nonzero(a)
            return im, [float(xs.min() - 4), float(ys.min() - 4), float(xs.max() + 5), float(ys.max() + 5)]
        zh = readers["en"]
        # the letter size of one column is its width across the reading direction (34-px letters), not the column's length
        for txt in ("我們明天再來吧", "快點走"):
            im = one_column(txt)
            _t, d = zh.read([im], detail=True, blocks=[{"kind": "text", "vertical": True}])[0]
            hs = sorted(detect._line_heights(d, paddle_ocr))
            check(hs and 25 <= hs[len(hs) // 2] <= 60 and not paddle_ocr.doubtful(d, im.size[0], im.size[1], "zh-hant"),
                  f"a vertical column {txt!r}: its letter size is across the reading direction, not its length "
                  f"({round(hs[len(hs)//2]) if hs else None} px for 34-px letters; the column is {im.size[1]} px long)")
        # a balloon of three short columns: found as columns, each read in the page's own order (right to left)
        im, bb = group(["你好嗎", "我很好", "謝謝你"])
        boxes = detect.block_columns(im, bb, "zh-hant", zh)
        got = []
        for b in boxes or []:
            x0, y0, x1, y1 = b
            crop = im.crop((max(0, int(x0) - 4), max(0, int(y0) - 4), int(x1) + 4, int(y1) + 4))
            t, d = zh.read([crop], detail=True, blocks=[{"kind": "text", "bbox": list(b), "vertical": True}])[0]
            got.append(t)
        bl = [{"id": i, "bbox": [float(v) for v in b], "vertical": True} for i, b in enumerate(boxes or [])]
        order = [b["id"] for b in detect._bubble_order(bl, "zh-hant")] if bl else []
        check(len(boxes or []) == 3 and "".join(got[i] for i in order) == "你好嗎我很好謝謝你",
              f"a balloon of three short columns: three columns found, read right to left "
              f"({len(boxes or [])} columns: {got} in order {order})")
        # the same with marks, and a horizontal block is never taken for columns
        im, bb = group(["你好嗎？", "我很好，", "謝謝你。"])
        check(len(detect.block_columns(im, bb, "zh-hant", zh) or []) == 3, "a balloon of three columns with marks: three columns")
        # 哈哈哈 | 你們好 | 走吧: 哈's own halves (口 | 合) must not be cut into two columns
        im, bb = group(["哈哈哈", "你們好", "走吧"])
        cb = detect.block_columns(im, bb, "zh-hant", zh)
        got2 = []
        for b in cb or []:
            x0, y0, x1, y1 = b
            crop = im.crop((max(0, int(x0) - 4), max(0, int(y0) - 4), int(x1) + 4, int(y1) + 4))
            t, _d = zh.read([crop], detail=True, blocks=[{"kind": "text", "bbox": list(b), "vertical": True}])[0]
            got2.append(t)
        bl2 = [{"id": i, "bbox": [float(v) for v in b], "vertical": True} for i, b in enumerate(cb or [])]
        order2 = [b["id"] for b in detect._bubble_order(bl2, "zh-hant")] if bl2 else []
        check(len(cb or []) == 3 and "".join(got2[i] for i in order2) == "哈哈哈你們好走吧",
              f"a balloon 哈哈哈 | 你們好 | 走吧: three columns (a character's own halves not cut), right to left "
              f"({len(cb or [])} columns: {got2} in order {order2})")
        # a balloon boxed wider than tall whose ink still shows columns: 4 columns and 2 x 2 split (the ink decides)
        for cols, want in ((["快走", "別回頭", "我們", "沒時間"], 4), (["哈哈", "你們"], 2)):
            im, bb = group(cols)
            cb = detect.block_columns(im, bb, "zh-hant", zh)
            got3 = []
            for b in cb or []:
                x0, y0, x1, y1 = b
                crop = im.crop((max(0, int(x0) - 4), max(0, int(y0) - 4), int(x1) + 4, int(y1) + 4))
                t, _d = zh.read([crop], detail=True, blocks=[{"kind": "text", "bbox": list(b), "vertical": True}])[0]
                got3.append(t)
            bl3 = [{"id": i, "bbox": [float(v) for v in b], "vertical": True} for i, b in enumerate(cb or [])]
            order3 = [b["id"] for b in detect._bubble_order(bl3, "zh-hant")] if bl3 else []
            check(len(cb or []) == want and "".join(got3[i] for i in order3) == "".join(cols),
                  f"a balloon of {want} columns boxed wider than tall: split and read right to left "
                  f"({len(cb or [])} columns: {got3} in order {order3})")
        # a horizontal one-line balloon and a block of rows are left whole (the ink tells them apart)
        for one in (["走吧！"], ["小心！"], ["川川"], ["吃吧！"], ["快吃！"], ["什麼？！"], ["八十八"], ["叫什麼？"]):
            im, bb = group([one[0]])
            check(detect.block_columns(im, bb, "zh-hant", zh) is None,
                  f"a horizontal one-line balloon {one[0]!r} is not split into columns")
        # the split reads the ink alone: no whole-page line-finder pass per block (1.1-1.7 s each on the CPU)
        calls = {"n": 0}
        orig_lines = zh.page_lines

        def counting(*a, **k):
            calls["n"] += 1
            return orig_lines(*a, **k)
        zh.page_lines = counting
        try:
            for one in ("走吧！", "小心！", "川川"):
                im, bb = group([one])
                detect.block_columns(im, bb, "zh-hant", zh)
        finally:
            zh.page_lines = orig_lines
        check(calls["n"] == 0,
              f"the column split costs no whole-page line finder pass, one per block before ({calls['n']} calls for 3 blocks)")
        # the safety net: a block the split refuses, whose ink shows column bands, is never sure (doubt True -> the
        # translator model reads it again); a horizontal balloon's ink shows no column band, so it stays sure
        im, bb = group(["快走", "別回頭", "我們", "沒時間"])
        check(detect.column_bands(im, bb, "zh-hant") >= 2,
              f"the safety net: a refused column block still shows its bands ({detect.column_bands(im, bb, 'zh-hant')})")
        for lines in (["走吧！"], ["我們今天", "不去學校"], ["哈哈哈！"]):
            im = Image.new("RGB", (700, 700), "white")
            d = ImageDraw.Draw(im)
            f3 = ImageFont.truetype(ftw, 34)
            for i, t in enumerate(lines):
                b = f3.getbbox(t)
                d.text((120 - b[0], 120 + i * int(34 * 1.35) - b[1]), t, font=f3, fill=(0, 0, 0))
            a3 = np.asarray(im.convert("L")) < 128
            ys, xs = np.nonzero(a3)
            hb3 = [float(xs.min() - 4), float(ys.min() - 4), float(xs.max() + 5), float(ys.max() + 5)]
            # a horizontal line's ink is one band (its characters' gaps are far under a gutter), so it never reaches the
            # net's two: the block is not made doubtful by its own ink
            check(detect.column_bands(im, hb3, "zh-hant") < 2,
                  f"the safety net: a horizontal block {' / '.join(lines)!r} is not made doubtful by its ink")
        # Japanese is never split: manga-ocr reads its columns whole, and it has no line finder to ask
        class NoFinder:
            pass
        im, bb = group(["ハハハ", "いいよ", "だめ！"])
        check(detect.block_columns(im, bb, "ja", NoFinder()) is None,
              "a Japanese block is never split (manga-ocr reads columns itself)")
        rows = [("你看那边有一只猫", "它在睡觉")]
        f = ImageFont.truetype(os.path.join(FONTS, "ResourceHanRoundedCN-Bold.ttf"), 34)
        im = Image.new("RGB", (700, 700), "white")
        d = ImageDraw.Draw(im)
        for i, t in enumerate(rows[0]):
            b = f.getbbox(t)
            d.text((120 - b[0], 120 + i * int(34 * 1.35) - b[1]), t, font=f, fill=(0, 0, 0))
        a = np.asarray(im.convert("L")) < 128
        ys, xs = np.nonzero(a)
        hb = [float(xs.min() - 4), float(ys.min() - 4), float(xs.max() + 5), float(ys.max() + 5)]
        check(detect.block_columns(im, hb, "zh-hant", zh) is None and detect.block_columns(im, hb, "zh-hans", zh) is None,
              "a horizontal Chinese block is never taken for columns (and zh-hans has no vertical text at all)")


# ---- the column split through detect.detect()'s own sequence (block_vertical -> split_columns -> the crop margin ->
# read(detail, blocks) -> own_lines -> the doubt -> the bubble order), on made-up balloons with the real models (CPU):
# a horizontal balloon reads exactly as before the split existed (whole, not doubtful), a balloon of columns is split and
# read right to left, and a near miss is left whole and doubtful (the safety net), never lettered from one wrong wide line
if all(os.path.isfile(f) for f in NEEDED):
    ftw = os.path.join(FONTS, "ResourceHanRoundedTW-Bold.ttf")
    if os.path.isfile(ftw):
        from transapp import checks, langs
        zh = readers["en"]
        TC_VARIANT = {"裡": "里", "沒": "没", "麼": "么", "們": "们", "時": "时", "間": "间", "別": "别", "頭": "头",
                      "點": "点", "來": "来", "嗎": "吗", "誰": "谁", "謝": "谢", "學": "学", "對": "对"}

        def same_han(got, want):   # a character and its other-script form count as read (the recogniser may return either)
            return len(got) == len(want) and all(a == b or TC_VARIANT.get(a) == b for a, b in zip(got, want))

        def ink_box(im):
            a = np.asarray(im.convert("L")) < 128
            ys, xs = np.nonzero(a)
            return [float(xs.min() - 4), float(ys.min() - 4), float(xs.max() + 5), float(ys.max() + 5)]

        def tc_rows(lines, size=34, spacing=0.0, centre=False):
            """horizontal lines, left aligned or centred, at a 1.35 line pitch; spacing = extra space between letters (em)"""
            f = ImageFont.truetype(ftw, size)
            im = Image.new("RGB", (700, 700), "white")
            d = ImageDraw.Draw(im)
            widths = [sum(f.getlength(ch) + spacing * size for ch in t) - spacing * size for t in lines]
            for li, t in enumerate(lines):
                x = 120.0 + ((max(widths) - widths[li]) / 2 if centre else 0)
                for ch in t:
                    d.text((x, 120 + li * int(size * 1.35)), ch, font=f, fill=(0, 0, 0))
                    x += f.getlength(ch) + spacing * size
            return im

        def tc_columns(cols, size=34, gutter=0.38):
            """columns in reading order (the right one first), 1.1 character pitch; gutter = empty space between them (em)"""
            f = ImageFont.truetype(ftw, size)
            adv, pitch = int(size * 1.1), int(size * (1 + gutter))
            im = Image.new("RGB", (700, 700), "white")
            d = ImageDraw.Draw(im)
            for ci, col in enumerate(cols):
                for i, ch in enumerate(col):
                    b = f.getbbox(ch)
                    d.text((400 - ci * pitch - b[0] + (size - (b[2] - b[0])) // 2, 120 + i * adv - b[1]), ch, font=f,
                           fill=(0, 0, 0))
            return im

        def as_detect(im, src="zh-hant", engine="paddle-en"):
            """-> [(text, vertical, doubt, column_gap)] in the reading order, read exactly as detect.detect() reads"""
            bb = ink_box(im)
            texts = detect.split_columns(im, [{"bbox": bb, "bubble": None, "cls": "bubble",
                                               "vertical": detect.block_vertical(bb, src)}], src, engine, zh)
            zh.set_joiner(langs.source(src).joiner)
            try:
                crops, offs = [], []
                for t in texts:
                    x0, y0, x1, y1 = t["bbox"]
                    m = 0.06 * max(x1 - x0, y1 - y0) + 2
                    offs.append((int(max(0, x0 - m)), int(max(0, y0 - m))))
                    crops.append(im.crop((offs[-1][0], offs[-1][1], int(min(im.width, x1 + m)), int(min(im.height, y1 + m)))))
                det = zh.read(crops, detail=True, blocks=[{"kind": t["cls"], "bbox": t["bbox"], "vertical": t["vertical"]}
                                                          for t in texts])
                for t, (s, d), off in zip(texts, det, offs):
                    s, d = detect.own_lines(t, s, d, off, texts, [], zh.joiner)
                    x0, y0, x1, y1 = t["bbox"]
                    t["src"] = s
                    t["doubt"] = bool(paddle_ocr.doubtful(d, x1 - x0, y1 - y0, src) or checks.junk_source(s, src)
                                      or t.get("column_gap"))
            finally:
                zh.set_joiner(" ")
            return [(t["src"], t["vertical"], t["doubt"], bool(t.get("column_gap"))) for t in detect._bubble_order(texts, src)]

        def whole_and_sure(out, want):
            return len(out) == 1 and not out[0][1] and same_han(out[0][0], want) and not out[0][2]

        def split_right(out, want, n):
            return (len(out) == n and all(v for _t, v, _d, _g in out) and not any(g for *_x, g in out)
                    and same_han("".join(t for t, *_x in out), want))

        # 1. never worse than before the split for a horizontal balloon: two-line questions (the ？'s dot is no second
        #    character row), one-line balloons, letters spaced 0.1-0.2 em apart (closer than the lines), left or centred
        bad = []
        for lines, sp in ((["你在哪裡？", "我在家。"], 0.0), (["真的嗎？", "嗯。"], 0.0), (["怎麼了？", "沒事。"], 0.0),
                          (["你要去哪？", "我不知道"], 0.0), (["你是誰？", "我是他哥哥"], 0.0), (["你好嗎？"], 0.0),
                          (["我們今天", "不去學校"], 0.0), (["今天很冷", "多穿一點", "別感冒了"], 0.0), (["我們今天", "不去學校"], 0.1),
                          (["我們今天", "不去學校"], 0.15), (["你好嗎", "我很好"], 0.15), (["快走吧", "沒時間"], 0.2)):
            for centre in (False, True):
                out = as_detect(tc_rows(lines, spacing=sp, centre=centre))
                if not whole_and_sure(out, "".join(lines)):
                    bad.append((" / ".join(lines), sp, centre, out))
        check(not bad, f"24 horizontal balloons (questions, one line, letters spaced up to 0.2 em): whole, read as lines, "
                       f"not doubtful ({len(bad)} not: {bad[:2]})")
        # ... and lines whose marks stand at the same place (a ， / ！ / ？ band of its own is punctuation, not a column)
        bad = []
        for lines in (["好，走吧", "快，來吧"], ["對，是我", "不，是他"], ["嗯，好的", "那，走吧"], ["走吧！", "快點！"],
                      ["吃吧！", "快吃！"], ["好嗎？", "走嗎？"]):
            out = as_detect(tc_rows(lines))
            if not whole_and_sure(out, "".join(lines)):
                bad.append((" / ".join(lines), out))
        check(not bad, f"horizontal lines with a mark at the same place: whole, not doubtful ({bad[:2]})")

        # 2. a balloon of columns is split where the ink says so and read right to left
        for cols in (["快走", "別回頭", "我們", "沒時間"], ["哈哈", "你們"], ["哈哈哈", "你們好", "走吧"], ["你好嗎", "我很好", "謝謝你"]):
            out = as_detect(tc_columns(cols))
            check(split_right(out, "".join(cols), len(cols)),
                  f"a balloon {' | '.join(cols)}: {len(cols)} columns, read right to left ({out})")
        # ... at any gutter from 0.2 to 1.0 em and letter size from 24 to 48 px; the one layout whose gutter is no wider
        # than the gap between its characters (three columns, 0.2 em at 24 px: both 4 px) cannot be told from lines spaced
        # apart, so it is left whole and doubtful: the translator model reads it again (CONTRACT 9.2, a known limit)
        bad = []
        for size in (24, 34, 48):
            for g in (0.2, 0.3, 0.5, 0.7, 1.0):
                for cols in (["你好嗎", "我很好", "謝謝你"], ["哈哈", "你們"]):
                    out = as_detect(tc_columns(cols, size=size, gutter=g))
                    if size == 24 and g == 0.2 and len(cols) == 3:
                        ok = len(out) == 1 and out[0][2] and out[0][3]
                    else:
                        ok = split_right(out, "".join(cols), len(cols))
                    if not ok:
                        bad.append((size, g, " | ".join(cols), out))
        check(not bad, f"the gutter / size sweep: 29 balloons split and read right, 1 near miss whole and doubtful ({bad[:2]})")

        # 3. the safety net only for a block left whole whose ink shows two or more character-tall columns: a column one
        #    character short is no sure split, so the block is read whole and doubtful
        out = as_detect(tc_columns(["快走", "嗯", "我們"]))
        check(len(out) == 1 and out[0][2] and out[0][3], f"a balloon with a one-character column: whole and doubtful ({out})")
        # Japanese is never split, through detect's own step too (manga-ocr reads its columns whole)
        im = tc_columns(["ハハハ", "いいよ", "だめだ"])
        bb = ink_box(im)
        ja = detect.split_columns(im, [{"bbox": bb, "bubble": None, "cls": "bubble", "vertical": False}], "ja", "manga-ocr", zh)
        check(len(ja) == 1 and ja[0]["bbox"] == bb and not ja[0].get("column_gap"),
              "a Japanese balloon of columns is never split nor marked by the net")


# ---- a line dropped from a turned block must not leave its measure behind: the per-line sizes travel beside the kept lines
if all(os.path.isfile(f) for f in NEEDED):
    ftw = os.path.join(FONTS, "ResourceHanRoundedTW-Bold.ttf")
    if os.path.isfile(ftw):
        zh2 = readers["en"]
        f2 = ImageFont.truetype(ftw, 34)
        adv = int(34 * 1.1)

        def pair_of_columns(left, right, gutter):
            """Two columns boxed one under the other's side, with a white gutter: the crop's margin can take a sliver of
            the neighbour, which is what `own_lines` then drops."""
            def draw(chars, x):
                for i, ch in enumerate(chars):
                    b = f2.getbbox(ch)
                    d.text((x - b[0], 20 + i * adv - b[1]), ch, font=f2, fill=(0, 0, 0))
            w = 40 * 2 + gutter
            im = Image.new("RGB", (w + 20, adv * max(len(left), len(right)) + 40), "white")
            d = ImageDraw.Draw(im)
            draw(right, 10)                       # right column first: the page reads right to left
            draw(left, 10 + 40 + gutter)
            return im

        bad = []
        for gutter in (2, 4, 6, 8, 10, 12):
            for left, right in (("我們明天再來吧", "你們今天別去了"), ("快點走", "等一下"), ("這裡沒有人", "那裡也沒有")):
                im = pair_of_columns(left, right, gutter)
                t, d = zh2.read([im], detail=True, blocks=[{"kind": "bubble", "bbox": [0, 0, im.size[0], im.size[1]],
                                                           "vertical": True}])[0]
                box = {"bbox": [0, 0, float(im.size[0]), float(im.size[1])], "bubble": None, "cls": "bubble"}
                _s, d2 = detect.own_lines(box, t, d, (0, 0), [box], [], zh2.joiner)
                hs = detect._line_heights(d2, paddle_ocr)
                kept = [k for k in d2.get("kept") or [] if k[2] is not None]
                own = [min(paddle_ocr._height(k[2]), paddle_ocr._width(k[2])) for k in kept]
                if hs and own and any(abs(h - o) > 4 for h, o in zip(sorted(hs), sorted(own))):
                    bad.append((gutter, left, [round(h) for h in hs], [round(o) for o in own]))
        check(not bad, f"a dropped line leaves no measure behind: every kept line keeps its own size ({bad[:2]})")

check.done()
