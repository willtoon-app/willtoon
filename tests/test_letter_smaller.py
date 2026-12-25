# SPDX-License-Identifier: AGPL-3.0-only
"""Another letter size of a line (its `scale`) on made-up pages, the letterer itself: a smaller one counts from the size
the letters have at 100 %, also where the balloon keeps them under the size aimed at (every step shows), in the same place,
direction and lines; the report says that size (`auto`) and how large the letters get at most (`most`), and what it says is
what the letterer then does; a line that was not touched, 100 % and larger ones come out as before, pixel by pixel, also an
older page with a smaller line on it. No model, no GPU, made-up text only. Run:
python tests/test_letter_smaller.py"""
import copy
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import typeset as ts  # noqa: E402

ts.emit = ts.check_left = lambda *a, **k: None
check = Checker()
SRC = "あいうえおかきく"


def letter(job, units, last=None):
    """The page lettered -> (the report, the picture). last = the report the letterer finds (None: a first lettering)."""
    pagekit.write_trans(job, units)
    f = os.path.join(job, "out", "001_fit.json")
    if last is None:
        if os.path.exists(f):
            os.remove(f)
    else:
        with open(f, "w", encoding="utf-8") as h:
            json.dump({str(k): v for k, v in last.items()}, h)
    ts.typeset(job, [])
    return pagekit.read_fit(job), np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)


def less(size, scale):
    return max(9, int(size * scale + 0.5))


def middle(r):
    a = r["area"]
    return (a[0] + a[2]) / 2, (a[1] + a[3]) / 2


def run(name, options, page, units, own=()):
    """units: {id: fields at 100 %}; own = ids whose number of lines is not compared (a broken word may close up)."""
    job = pagekit.new_job("smaller_" + name, options)
    page.write(job)
    base, pic0 = letter(job, units)
    print(f"   {name} at 100 %:", {k: (r["size"], r.get("target"), r["mode"], r["dir"], r["lines"], r.get("most")) for k, r in base.items()})
    full = [k for k, r in base.items() if r.get("most") == r["size"]]
    # ---- one line smaller: x the size it has, the others where they were
    bad = []
    for k in units:
        for s in (0.95, 0.6):
            u = copy.deepcopy(units)
            u[k]["scale"] = s
            f, _pic = letter(job, u, base)
            r, b = f[k], base[k]
            if r["size"] != less(b["size"], s) or r.get("auto") != b["size"] or r.get("scale") != s or r["dir"] != b["dir"] \
                    or (r["lines"] != b["lines"] and k not in own) or r.get("target") != b.get("target") or r.get("most") != b.get("most"):
                bad.append((k, s, b["size"], r["size"], b["lines"], r["lines"], b["dir"], r["dir"], r.get("auto")))
            if "box" not in units[k] and max(abs(x - y) for x, y in zip(middle(r), middle(b))) > 0.75 * b["size"]:
                bad.append((k, s, "its middle", middle(b), middle(r)))
            if any(f[j] != base[j] for j in units if j != k):
                bad.append((k, s, "another line changed"))
    check(not bad, f"{name}: every line at 95 and 60 % is that much smaller than it was, in as many lines, about the same middle, "
          f"the others as they were ({bad[:4]})")
    # ---- a line on a page that is lettered again stays, pixel by pixel
    u = copy.deepcopy(units)
    for k in u:
        u[k]["scale"] = 0.8
    one, pic1 = letter(job, u, base)
    two, pic2 = letter(job, u, one)
    check(one == two and (pic1 == pic2).all(), f"{name}: all lines at 80 %, lettered again: the same page")
    back, pic3 = letter(job, units, one)
    check(back == base and (pic3 == pic0).all(), f"{name}: back at 100 %: the page it was")
    # ---- `most`: what a larger size gives at most
    said, same = [], []
    for k, r in base.items():
        for s in (1.05, 2.0) if k in full else (2.0,):
            u = copy.deepcopy(units)
            u[k]["scale"] = s
            f, pic = letter(job, u, base)
            if r.get("most") is None:
                continue
            if s == 2.0 and abs(f[k]["size"] - r["most"]) > 1:
                said.append((k, r["size"], r["most"], f[k]["size"]))
            if f[k]["size"] > r["most"] + 1 or f[k].get("auto", r["size"]) != r["size"]:
                said.append((k, s, r["size"], r["most"], f[k]["size"], f[k].get("auto")))
            # (from 40 px on the letterer tries every second size, so another start can end 1 px beside it)
            alike = bool((pic == pic0).all())
            if (k in full and f[k]["size"] == r["size"] and not alike) or (k not in full and alike):
                same.append((k, s, r["size"], r["most"], f[k]["size"]))
    check(not said, f"{name}: `most` is the size a line gets at 200 % ({said[:4]})")
    check(not same, f"{name}: a line whose letters are as large as they get: 105 and 200 % leave the page as it is; the others "
          f"change it at 200 % (full: {full}; {same[:4]})")
    return job, base, pic0


LONG = "This is quite a long sentence, so it can not have the size the others have inside this balloon, not at all, really."
p = pagekit.six_balloons()
cap = p.caption([360, 1310, 640, 1375], src=SRC, vertical=False)
sfx = p.caption([800, 30, 980, 110], src="ドン", vertical=False, kind="sfx")
frame = {"tr": "In a frame of its own", "box": [420, 380, 590, 520]}
job, base, pic0 = run("en", {"src": "ja", "dst": "en", "font": "en_comic", "sfx": True}, p,
                      {1: {"tr": "Hi there!"}, 2: {"tr": LONG}, 3: {"tr": "What a lovely day it is."}, 4: {"tr": LONG + " " + LONG},
                       5: {"tr": "Unbelievablenesses!"}, 6: frame, cap: {"tr": "The next morning, at home"}, sfx: {"tr": "BOOM"}}, own=(5,))
check(base[2]["size"] < base[2]["target"] and base[2].get("most") == base[2]["size"], f"a long line fills its balloon under the size aimed at: {base[2]['size']} of {base[2]['target']} px, and the report says so")
check(base[1].get("most", 0) > base[1]["size"], f"a short one has room: {base[1]['size']} px, at most {base[1].get('most')}")
check(base[sfx].get("target") and base[6].get("target"), "a sound effect's report has the size aimed at, like a frame's")

# ---- a short word in a tall narrow balloon, one letter a line: larger ones have room up to the balloon's width
q = pagekit.Page(1000, 1400)
for i, rx in enumerate((170, 170, 170, 26, 38, 54)):
    cx, cy = 250 + 500 * (i % 2), 230 + 460 * (i // 2)
    q.balloon(cx, cy, rx, 200, text_box=[cx - min(40, rx - 8), cy - 110, cx + min(40, rx - 8), cy + 110], src=SRC)
_job, stacked, _pic = run("stack", {"src": "ja", "dst": "en"}, q, {1: {"tr": "What a lovely day it is."}, 2: {"tr": "Hi there, you two!"}, 3: {"tr": "We have to go home now."},
                                                                  4: {"tr": "OUCH"}, 5: {"tr": "HELP!"}, 6: {"tr": "WHAT?"}})
check(all(stacked[k]["mode"] == "stack" and stacked[k]["most"] > stacked[k]["size"] for k in (4, 5, 6)),
      f"a stacked word has room for larger letters, and the report says so ({[(stacked[k]['mode'], stacked[k]['size'], stacked[k].get('most')) for k in (4, 5, 6)]})")

# ---- a moved line (`px`) keeps the way it had: its size is `px`, whatever the scale beside it
u = {1: {"tr": "Hi there!"}, 2: {"tr": "Moved", "box": [430, 300, 570, 380], "px": 20, "scale": 0.8}, 3: {"tr": "Moved too", "box": [430, 760, 570, 840], "px": 24}}
f, _ = letter(job, u)
check(f[2]["size"] == 20 and f[3]["size"] == 24 and "auto" not in f[2] and "most" not in f[2] and "most" not in f[3], f"a moved line has the size it was moved with ({f[2]['size']}, {f[3]['size']} px)")

# ---- an older page: its report has a smaller line without `auto`; lettered again it stays as it is, a new size counts the new way
u = {1: {"tr": "Hi there!"}, 2: {"tr": LONG, "scale": 0.8}, 3: {"tr": "What a lovely day it is.", "scale": 0.7}}
new, _ = letter(job, u)
old = {k: {x: y for x, y in r.items() if x not in ("auto", "most")} for k, r in new.items()}
again, pic1 = letter(job, u, old)
once, pic2 = letter(job, u, again)
check(all("auto" not in again[k] for k in (2, 3)) and again == once and (pic1 == pic2).all(), f"an older page's smaller lines keep the way they were lettered, each time again ({[again[k]['size'] for k in (2, 3)]} px)")
check(again[2]["size"] > new[2]["size"], f"… which had left a line that fills its balloon nearly as large as it was ({again[2]['size']} px, now {new[2]['size']})")
u2 = copy.deepcopy(u)
u2[1]["tr"] = "Hello!"
f, _ = letter(job, u2, again)
check(f[2] == again[2] and f[3] == again[3], "… also when another line of the page is changed")
u2 = copy.deepcopy(u)
u2[2]["scale"] = 0.75
f, _ = letter(job, u2, again)
check(f[2]["size"] == less(new[2]["auto"], 0.75) and f[3] == again[3], f"… and a new size of it counts from the size at 100 % ({f[2]['size']} px of {new[2]['auto']})")

# ---- vertical Japanese and Korean
ja = "今日は、とてもいい天気ですね。"
run("ja", {"src": "en", "dst": "ja", "direction": "vertical"}, pagekit.six_balloons(src="en", src_text="WE HAVE TO GO HOME NOW"),
    {1: {"tr": ja}, 2: {"tr": "え？"}, 3: {"tr": ja * 3}, 4: {"tr": "だから言ったじゃないか、もう少し早く家を出ようって。"}, 5: {"tr": ja * 6}, 6: {"tr": ja, "dir": "h"}}, own=(4, 5, 3))
ko = "이건 꽤 긴 문장이라서 큰 글씨로는 말풍선 안에 다 들어가지 않을 수도 있어요 정말로요"
run("ko", {"src": "ja", "dst": "ko", "font": "round"}, pagekit.six_balloons(), {1: {"tr": "안녕 반가워"}, 2: {"tr": ko}, 3: {"tr": ko * 2}, 4: {"tr": ko * 4}, 5: {"tr": "짧게"}, 6: {"tr": "쾅"}})
check.done()
