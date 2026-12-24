# SPDX-License-Identifier: AGPL-3.0-only
"""The letterer's hand-frame hook (SPEC_FrameEdit §5) on made-up pages and boxes: a line whose `trans` entry has `box` is
set inside exactly that rectangle (mode "user"), too long for it = the fault "over", every line's report has `area`,
`box: null` = automatic, the box is clamped to the page, and `panels_user` replaces the detector's panels. Run:
python tests/test_worker_frame.py"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pagekit  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import typeset as ts  # noqa: E402

check = Checker()


def new_ink(job):
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L")).astype(int)
    was = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L")).astype(int)
    return np.abs(out - was) > 40


def in_rect(ink, r, slack=3):
    m = np.zeros(ink.shape, bool)
    m[max(0, r[1] - slack):r[3] + slack, max(0, r[0] - slack):r[2] + slack] = True
    return ink.any() and not (ink & ~m).any()


# ------------------------------------------------------------------ the helpers
check(ts.user_box({"box": [10, 20, 110, 220]}, 500, 400) == (10, 20, 110, 220), "user_box: a plain box")
check(ts.user_box({"box": [110.4, 220, 10, 19.6]}, 500, 400) == (10, 20, 110, 220), "user_box: rounded and ordered")
check(ts.user_box({"box": [-50, -5, 900, 900]}, 500, 400) == (0, 0, 500, 400), "user_box: clamped to the page")
check(ts.user_box({"box": [495, 100, 499, 104]}, 500, 400) == (488, 100, 500, 112), "user_box: each side at least 12 px")
check(ts.user_box({"box": None}, 500, 400) is None and ts.user_box({}, 500, 400) is None
      and ts.user_box({"box": [1, 2, 3]}, 500, 400) is None and ts.user_box({"box": ["a", 2, 3, 4]}, 500, 400) is None,
      "user_box: null / absent / not four numbers = automatic")
check(ts.page_panels({"panels": [[0, 0, 5, 5]]}) == [[0, 0, 5, 5]]
      and ts.page_panels({"panels": [[0, 0, 5, 5]], "panels_user": [[1, 1, 4, 4]]}) == [[1, 1, 4, 4]]
      and ts.page_panels({"panels": [[0, 0, 5, 5]], "panels_user": []}) == []
      and ts.page_panels({"panels": [[0, 0, 5, 5]], "panels_user": None}) == [[0, 0, 5, 5]],
      "page_panels: the user's list when present (also empty), else the detector's")

# ------------------------------------------------------------------ a page: balloons and a caption, en target
job = pagekit.new_job("frame_en", {"src": "ja", "dst": "en"})
p = pagekit.six_balloons(W=1000, H=1400)
cap = p.caption([620, 1310, 900, 1360], src="あいうえお", vertical=False)
p.write(job)
B1 = [430, 300, 570, 480]         # balloon 1's line moved into the empty gap between the balloons
B3 = [560, 560, 600, 600]         # a tiny frame for a long line
B7 = [80, 1290, 460, 1390]        # the caption moved to the left
long_text = "THIS LINE IS FAR TOO LONG FOR THE LITTLE FRAME THE USER DREW AROUND IT, " * 2
pagekit.write_trans(job, {1: {"tr": "HELLO THERE, FRIEND!", "box": B1}, 2: {"tr": "FINE, THANKS.", "box": None},
                          3: {"tr": long_text, "box": B3}, 4: {"tr": "WHAT A LOVELY DAY."}, 5: {"tr": "OKAY."},
                          6: {"tr": "SEE YOU."}, cap: {"tr": "THE NEXT MORNING", "box": B7}})
ts.typeset(job, [])
fit = pagekit.read_fit(job)
ink = new_ink(job)
check(fit[1].get("mode") == "user" and fit[1].get("area") == B1, f"a balloon line with a box: mode user, area = the box {fit[1]}")
check(in_rect(ink[260:500, 425:575], [B1[0] - 425, B1[1] - 260, B1[2] - 425, B1[3] - 260]),
      "… its letters are drawn inside the box, outside the balloon (no balloon mask, no search)")
check(not ink[40:420, 80:420].any(), "… and nothing in its own balloon any more")
check(fit[2].get("mode") != "user" and fit[2].get("area") and in_rect(ink[:480, 580:], [fit[2]["area"][0] - 580, fit[2]["area"][1],
                                                                                           fit[2]["area"][2] - 580, fit[2]["area"][3]], 1),
      f"box null = automatic, and an automatic line's area holds its letters {fit[2]}")
check(fit[3].get("mode") == "user" and "over" in (fit[3].get("faults") or []) and fit[3].get("overflow"),
      f"a line too long for its frame at the smallest size: the fault 'over' {fit[3]}")
check(fit[cap].get("mode") == "user" and fit[cap].get("area") == B7 and in_rect(ink[1200:, :], [B7[0], B7[1] - 1200, B7[2], B7[3] - 1200]),
      f"a caption with a box: set there {fit[cap]}")
check(not ink[1300:1370, 600:920].any(), "… and nothing at its old place")
check(all(isinstance(v.get("area"), list) and len(v["area"]) == 4 and 0 <= v["area"][0] < v["area"][2] <= 1000
          and 0 <= v["area"][1] < v["area"][3] <= 1400 for v in fit.values()), "every line's report has an area inside the page")
check(fit[1]["size"] <= fit[4]["size"] + 1 or fit[4].get("mode") != "fit",
      f"a hand frame starts from the automatic size, not bigger ({fit[1]['size']} vs {fit[4]['size']})")

# ------------------------------------------------------------------ ja target: vertical in a tall frame, the size lowered
job = pagekit.new_job("frame_ja", {"src": "ko", "dst": "ja"})
p = pagekit.six_balloons(W=1000, H=1400, src="ko", src_text="안녕하세요 반가워요")
p.write(job)
TALL = [430, 400, 520, 680]
pagekit.write_trans(job, {1: {"tr": "こんにちは、はじめまして", "box": TALL}, 2: {"tr": "よろしく"}, 3: {"tr": "うん"},
                          4: {"tr": "はい"}, 5: {"tr": "いいえ"}, 6: {"tr": "またね"}})
ts.typeset(job, [])
fit = pagekit.read_fit(job)
ink = new_ink(job)
check(fit[1].get("mode") == "user" and fit[1].get("dir") == "v" and in_rect(ink[300:800, 380:600], [TALL[0] - 380, TALL[1] - 300, TALL[2] - 380, TALL[3] - 300]),
      f"ja: a tall hand frame is lettered in columns inside it {fit[1]}")

# ------------------------------------------------------------------ a balloon line moved onto the drawing: outlined, readable
job = pagekit.new_job("frame_out", {"src": "ja", "dst": "en"})
p = pagekit.six_balloons(W=1000, H=1400)
p.dr.rectangle([430, 560, 570, 900], fill=(40, 40, 40))   # dark art in the gap between the balloons
p.write(job)
DARK = [440, 600, 560, 860]
pagekit.write_trans(job, {1: {"tr": "HEY THERE!", "box": DARK}, 2: {"tr": "FINE.", "box": [600, 100, 900, 300]},
                          3: {"tr": "OK."}, 4: {"tr": "YES."}, 5: {"tr": "NO."}, 6: {"tr": "BYE."}})
ts.typeset(job, [])
fit = pagekit.read_fit(job)
out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("L")).astype(int)
crop = out[DARK[1]:DARK[3], DARK[0]:DARK[2]]
check(fit[1].get("mode") == "user" and (crop > 200).sum() > 100,
      f"a balloon line whose hand frame lies on dark art is lettered light (with an outline), readable ({int((crop > 200).sum())} light px)")
in2 = out[100:300, 600:900]
was2 = np.array(Image.open(os.path.join(job, "clean", "001.png")).convert("L")).astype(int)[100:300, 600:900]
check(fit[2].get("mode") == "user" and (np.abs(in2 - was2) > 60).sum() > 100 and not ((in2 > 200) & (was2 < 128)).any(),
      "a hand frame inside its balloon: dark letters as before")

# ------------------------------------------------------------------ panels_user confines a caption's spreading
job = pagekit.new_job("frame_panels", {"src": "ja", "dst": "en"})
p = pagekit.Page(1000, 800, "ja")
for i in range(5):   # a few balloons so the project has a normal size
    p.balloon(120 + 190 * i, 120, 80, 90, text_box=[100 + 190 * i, 70, 140 + 190 * i, 170], src="あいうえおか")
c = p.caption([420, 500, 580, 530], src="あいう", vertical=False)
p.panels = [[0, 0, 1000, 800]]
p.write(job)
import json  # noqa: E402
lp = os.path.join(job, "layout", "001.json")
with open(lp, encoding="utf-8") as f:
    lay = json.load(f)
lay["panels_user"] = [[380, 300, 620, 760]]
with open(lp, "w", encoding="utf-8") as f:
    json.dump(lay, f)
tr = {k: {"tr": "HI."} for k in range(1, 6)}
tr[c] = {"tr": "MEANWHILE, FAR AWAY ACROSS THE WIDE AND WINDY SEA, A SMALL BOAT SAILED ON THROUGH THE NIGHT."}
pagekit.write_trans(job, tr)
ts.typeset(job, [])
fit = pagekit.read_fit(job)
ink = new_ink(job)
check(ink[300:800].any() and in_rect(ink[300:800], [380, 0, 620, 500], 4),
      f"a caption spreads only inside the user's panel (panels_user), not the detector's whole-page panel {fit[c]}")


# ------------------------------------------------------------------ Rule M (SPEC_EditFeatures §5.1): moving a text
# changes neither its letter size nor its line breaks. A move = the line's frame (its hand `box`, or for an automatic
# line the report's `area`) shifted, the shift cut so that the frame stays inside the page with its size (what the
# page's drag and the agent's move_line do).
# Measured 2026-11-28 before the letterer knew `px`: a second move and a move to the edge kept both; the FIRST move of
# an automatic line did not (the same text fitted into the area's rectangle instead of the balloon's shape: en 42 ->
# 40 px, ja 39 -> 15 px, ko 5 lines -> 4). With the `trans` unit key `px` (§5.1; typeset.user_px) the rule holds.
FIRST_MOVE_HOLDS = True


def moved(box, dx, dy, W, H):
    x0, y0, x1, y1 = box
    dx, dy = max(-x0, min(W - x1, dx)), max(-y0, min(H - y1, dy))
    return [x0 + dx, y0 + dy, x1 + dx, y1 + dy]


def differ(a, b):
    """The lines whose size or number of lines differs between two reports: {id: ((size, lines) before, after)}."""
    return {k: ((a[k]["size"], a[k]["lines"]), (b[k]["size"], b[k]["lines"])) for k in a
            if (a[k]["size"], a[k]["lines"]) != (b[k]["size"], b[k]["lines"])}


RULE_M = {
    "en": ({"src": "ja", "dst": "en"}, "ja", "あいうえおかきく",
           ["HELLO THERE, FRIEND!", "FINE, THANKS. AND HOW ARE YOU DOING ON THIS LOVELY MORNING?", "OK.", "WHAT A LOVELY DAY FOR A WALK.",
            "I NEVER THOUGHT I WOULD SEE THE DAY WHEN THE OLD BRIDGE FELL INTO THE RIVER.", "SEE YOU."], "THE NEXT MORNING, FAR AWAY"),
    "ja": ({"src": "ko", "dst": "ja"}, "ko", "안녕하세요 반가워요",
           ["こんにちは、はじめまして", "よろしくおねがいします。きょうはいいてんきですね", "うん", "そうだね、さんぽにいこうか",
            "むかしむかし、あるところにおじいさんとおばあさんがすんでいました", "またね"], "つぎのひのあさ"),
    "ko": ({"src": "ja", "dst": "ko"}, "ja", "あいうえおかきく",
           ["안녕, 반가워!", "잘 지냈어? 오늘은 날씨가 정말 좋네, 산책이라도 갈까?", "응.", "오늘은 정말 좋은 날이야.",
            "그 오래된 다리가 강물에 무너지는 날을 보게 될 줄은 꿈에도 몰랐어.", "또 봐."], "다음 날 아침, 먼 곳에서"),
}
for name, (options, src, src_text, lines, cap_text) in RULE_M.items():
    W, H = 1000, 1400
    job = pagekit.new_job("frame_move_" + name, options)
    p = pagekit.six_balloons(W=W, H=H, src=src, src_text=src_text)
    cap = p.caption([620, 1310, 900, 1360], src=src_text[:5], vertical=False)
    p.write(job)
    texts = {i + 1: t for i, t in enumerate(lines)}
    texts[cap] = cap_text
    pagekit.write_trans(job, {k: {"tr": t} for k, t in texts.items()})
    ts.typeset(job, [])
    fit0 = pagekit.read_fit(job)
    check(set(fit0) == set(texts) and all(v.get("mode") != "user" and v.get("area") for v in fit0.values()),
          f"rule M, {name}: the page lettered automatically, every line has its area")
    # the first move: an automatic line's frame starts from the area its letters were set in; whoever makes that frame
    # also gives `px`, the size the letters had (SPEC_EditFeatures §5.1: the letterer is to keep it)
    px = {k: fit0[k]["size"] for k in texts}
    box1 = {k: moved(fit0[k]["area"], 40, 25, W, H) for k in texts}
    pagekit.write_trans(job, {k: {"tr": t, "box": box1[k], "px": px[k]} for k, t in texts.items()})
    ts.typeset(job, [])
    fit1 = pagekit.read_fit(job)
    d = differ(fit0, fit1)
    told = f"differs {d}; sizes before {[fit0[k]['size'] for k in sorted(fit0)]}"
    check(all(fit1[k].get("mode") == "user" for k in texts), f"rule M, {name}: after the move every line is set in its hand frame")
    if FIRST_MOVE_HOLDS:
        check(not d, f"rule M, {name}: the first move (the area shifted by 40, 25) keeps every line's size and line count ({told})")
    else:
        check(bool(d), f"KNOWN GAP, rule M, {name}: the first move of an automatic line does NOT keep size and line count yet, "
                       f"the letterer has no `px` ({told}). When this check fails the gap is closed: set FIRST_MOVE_HOLDS = True")
    # a second move of the hand frame
    box2 = {k: moved(box1[k], -60, 35, W, H) for k in texts}
    pagekit.write_trans(job, {k: {"tr": t, "box": box2[k], "px": px[k]} for k, t in texts.items()})
    ts.typeset(job, [])
    fit2 = pagekit.read_fit(job)
    d = differ(fit1, fit2)
    check(not d, f"rule M, {name}: a second move keeps size and line count (differs: {d})")
    # a move past the page's edge is cut: the frame stops at the edge with its size
    box3 = {k: moved(box2[k], 5000, 5000, W, H) for k in texts}
    pagekit.write_trans(job, {k: {"tr": t, "box": box3[k], "px": px[k]} for k, t in texts.items()})
    ts.typeset(job, [])
    fit3 = pagekit.read_fit(job)
    d = differ(fit2, fit3)
    same_size = all((box3[k][2] - box3[k][0], box3[k][3] - box3[k][1]) == (box2[k][2] - box2[k][0], box2[k][3] - box2[k][1]) for k in texts)
    inside = all(0 <= fit3[k]["area"][0] < fit3[k]["area"][2] <= W and 0 <= fit3[k]["area"][1] < fit3[k]["area"][3] <= H for k in texts)
    check(same_size and all(box3[k][2] == W and box3[k][3] == H for k in texts) and inside and not d,
          f"rule M, {name}: a move to the page's edge is cut there, the frame keeps its size and the letters theirs (differs: {d})")

check.done()
