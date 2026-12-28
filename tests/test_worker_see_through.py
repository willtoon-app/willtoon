# SPDX-License-Identifier: AGPL-3.0-only
"""worker/see_through.take: words in a balloon the drawing shines through get that balloon's own shape, not the whole panel and not only their own
box, so the new words stand inside it and in its middle; ordinary balloons, two texts in one, a person's box stay as they are. (What is erased in
such balloons: tests/test_worker_erase.py.) Drawn test pictures only, no model.
Usage: <python> tests/test_worker_see_through.py"""
import copy
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import pagekit  # noqa: E402
from transapp.worker import paper_box as pb  # noqa: E402
from transapp.worker import see_through as st  # noqa: E402
from transapp.worker import typeset as ts  # noqa: E402

cv2.setNumThreads(1)
check = pagekit.Checker()
W, H = 1000, 700
PANELS = ((15, 15, 490, 420), (510, 15, 985, 420), (15, 440, 985, 685))
FONT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts", "BalsamiqSans-Regular.ttf")
BALLS = (((250, 205), (212, 150)), ((716, 210), (214, 150)))   # (the second one goes over its panel's left edge)
ROWS = (("Wait for me here,", "I will be back."), ("Someone left the", "old door open."))


def scene(kind="through", rows=ROWS, at=((), ())):
    """-> (the page without words, the page with them, the true balloons, the words' boxes)"""
    a = np.full((H, W, 3), 255, np.uint8)
    for x0, y0, x1, y1 in PANELS:
        p = np.zeros((y1 - y0, x1 - x0, 3), np.uint8) + np.array((196, 200, 206), np.uint8)
        for x in range(-300, x1 - x0, 60):
            cv2.line(p, (x, 0), (x + 300, y1 - y0), (150, 156, 166), 2, cv2.LINE_AA)
        p[int(0.75 * (y1 - y0)):] = (130, 134, 140)
        a[y0:y1, x0:x1] = p
        cv2.rectangle(a, (x0, y0), (x1, y1), (16, 16, 16), 4)
    for x in (180, 800):   # (a head under each)
        cv2.circle(a, (x, 290), 52, (40, 36, 40), -1, cv2.LINE_AA)
        cv2.circle(a, (x, 300), 44, (250, 222, 198), -1, cv2.LINE_AA)
        for e in (-16, 16):
            cv2.circle(a, (x + e, 296), 6, (30, 26, 30), -1, cv2.LINE_AA)
    true = []
    for c, r in BALLS:
        m = np.zeros((H, W), np.uint8)
        cv2.ellipse(m, c, r, 0, 0, 360, 255, -1, cv2.LINE_AA)
        w = m[..., None] / 255.0 * (0.72 if kind == "through" else 1.0)
        a = (a * (1 - w) + np.array((246, 255, 246)) * w + 0.5).astype(np.uint8)
        if kind != "through":
            cv2.ellipse(a, c, r, 0, 0, 360, (16, 16, 16), 4, cv2.LINE_AA)
        true.append(m > 127)
    im, boxes = Image.fromarray(a), []
    f = ImageFont.truetype(FONT, 27)
    for (c, _r), two, xy in zip(BALLS, rows, at):
        x, y = xy or (c[0], c[1])
        box = None
        for i, row in enumerate(two):
            spot = (x, y - 17 + 34 * i)
            ImageDraw.Draw(im).text(spot, row, font=f, fill=(17, 17, 17), anchor="mm")
            b = f.getbbox(row, anchor="mm")
            b = [spot[0] + b[0], spot[1] + b[1], spot[0] + b[2], spot[1] + b[3]]
            box = b if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        boxes.append([int(box[0]) - 3, int(box[1]) - 3, int(box[2]) + 3, int(box[3]) + 3])
    return a, np.array(im), true, boxes


def page(kind="through", panel=True, **k):
    """-> (pagekit's page, the page without words, the true balloons): the first text off balloons, the second's balloon on the map is its panel"""
    bare, im, true, boxes = scene(kind, **k)
    p = pagekit.Page(W, H, "en")
    p.im, p.panels = Image.fromarray(im), [list(q) for q in PANELS]
    p.dr = ImageDraw.Draw(p.im)
    for b, rows in zip(boxes, k.get("rows", ROWS)):
        p.caption(b, src=" ".join(rows), vertical=False)
    p.units[0]["ground"], p.units[1]["caption"] = "art", True
    if panel:
        x0, y0, x1, y1 = [q + s for q, s in zip(PANELS[1], (3, 3, -2, -2))]
        p.blab[y0:y1, x0:x1] = 1
        p.bubbles.append({"bbox": [x0, y0, x1, y1], "score": 0.5, "paper": True, "taken": True})
        p.blocks[1]["bubble"] = p.units[1]["bubble"] = 0
        p.units[1]["bbox"] = [x0, y0, x1, y1]
    return p, bare, true


def layout(p):
    return {"page": "001", "w": W, "h": H, "src": "en", "panels": p.panels, "bubbles": p.bubbles, "blocks": p.blocks, "units": p.units}


# ---- both get their own shape: the one off balloons, and the one whose balloon was the whole panel
p, bare, true = page()
im, lay = np.array(p.im), layout(p)
held, was = copy.deepcopy(lay), p.blab.copy()
new, lab, n = st.take(lay, im, p.blab, p.tlab)
check(n == 2 and [u["bubble"] for u in new["units"]] == [1, 2] and [b["bubble"] for b in new["blocks"]] == [1, 2], f"both texts get a balloon of their own ({n}, {[u['bubble'] for u in new['units']]})")
for i, t in enumerate(true):
    g = lab == i + 2
    ys, xs = np.nonzero(g) if g.any() else ([0], [0])
    cy, cx = (float(np.mean(q)) for q in np.nonzero(t))
    check((g & t).sum() >= 0.9 * (g | t).sum(), f"… its shape is the drawn one's ({(g & t).sum() / max(1, (g | t).sum()):.2f} of both)")
    check(abs(np.mean(xs) - cx) <= 6 and abs(np.mean(ys) - cy) <= 10, f"… and its middle ({np.mean(xs) - cx:.0f}, {np.mean(ys) - cy:.0f} px off)")
    check(new["units"][i]["bbox"] == new["bubbles"][i + 1]["bbox"] == [float(v) for v in (min(xs), min(ys), max(xs) + 1, max(ys) + 1)] and new["bubbles"][i + 1].get("through") is True,
          f"… the piece's frame is the balloon's ({new['units'][i]['bbox']})")
check(not any("caption" in u for u in new["units"]), "a round balloon is speech, though the panel had looked like a narration box")
check("ground" not in new["units"][0] and new["bubbles"][0] == lay["bubbles"][0] and (lab == 1).any(), "the panel keeps its number and the rest of its place")
check(lay == held and np.array_equal(p.blab, was) and lab.dtype == p.blab.dtype, "what it was given is unchanged")
again = st.take(new, im, lab, p.tlab)
check(again[2] == 0 and again[0] is new and again[1] is lab, "a second look changes nothing")
back = pb.own_labels(lab, lay)
check((back[lab == 3] == 1).all() and not (back[lab == 2]).any(), "a run stopped between map and layout: the panel is whole again, the other place free")
check(st.take(lay, im, back, p.tlab)[0] == new, "… and the page comes out the same")

# ---- the map has the balloon already in its own shape: it keeps its number and gets the mark, for the letterer; a bite where a head shines through is filled
p2, _bare, true2 = page(panel=False)
p2.blab[true2[1]] = 1
ys, xs = np.nonzero(true2[1])
p2.bubbles.append({"bbox": [float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)], "score": 0.9})
p2.blocks[1]["bubble"] = p2.units[1]["bubble"] = 0
p2.units[1]["bbox"] = p2.bubbles[0]["bbox"]
one, lab2, n = st.take(layout(p2), np.array(p2.im), p2.blab, p2.tlab)
check(n == 2 and [u["bubble"] for u in one["units"]] == [1, 0] and one["bubbles"][0].get("through") and len(one["bubbles"]) == 2 and (lab2 == 1)[p2.blab == 1].all()
      and (lab2 == 1).sum() < 1.03 * (p2.blab == 1).sum() and "through" not in p2.bubbles[0],
      f"a see-through balloon the map has already: only the mark ({n}, {one['bubbles'][0]})")
check(st.take(one, np.array(p2.im), lab2, p2.tlab)[2] == 0, "… once")
bite, bx = np.array(p2.blab), int(p2.bubbles[0]["bbox"][0])
bite[:, :bx + int(0.12 * (p2.bubbles[0]["bbox"][2] - bx))] = 0
cut = copy.deepcopy(layout(p2))
cut["bubbles"][0]["bbox"][0] = cut["units"][1]["bbox"][0] = float(np.flatnonzero((bite == 1).any(axis=0))[0])
one, lab2, n = st.take(cut, np.array(p2.im), bite, p2.tlab)
true_mid, mids = np.nonzero(true2[1])[1].mean(), [np.nonzero(m == 1)[1].mean() for m in (bite, lab2)]
check(n == 2 and abs(mids[0] - true_mid) > 5 and abs(mids[1] - true_mid) < 2 and one["units"][1]["bbox"] == one["bubbles"][0]["bbox"] and abs(one["bubbles"][0]["bbox"][0] - bx) <= 3
      and (bite == 1).sum() < (lab2 == 1).sum(), f"… with a side missing: filled in, its middle is the balloon's again ({true_mid:.0f}: {mids[0]:.0f} > {mids[1]:.0f})")
two = layout(p2)
x0, y0, x1, y1 = two["units"][1]["bbox"]
two["blocks"] = two["blocks"] + [{"id": 99, "bbox": [(x0 + x1) / 2 - 9, y1 - 30, (x0 + x1) / 2 + 9, y1 - 12], "bubble": 0}]
one, _lab, n = st.take(two, np.array(p2.im), p2.blab, p2.tlab)
check(n == 1 and "through" not in one["bubbles"][0], f"… not when another piece stands in it: the letterer keeps clear of that one ({n})")

# ---- never: an outlined balloon, a person's own box, two texts in one balloon, letters that are not told from the drawing
q, _bare, _true = page("plain")
check(st.take(layout(q), np.array(q.im), q.blab, q.tlab)[2] == 0, "ordinary balloons with an outline: none")
for what in ("units", "blocks"):
    own = copy.deepcopy(lay)
    own[what][0]["hand"] = True
    check([u["bubble"] for u in st.take(own, im, p.blab, p.tlab)[0]["units"]] == [None, 1], f"a person's own box stays as it is ({what})")
two = copy.deepcopy(lay)
x0, y0, x1, y1 = two["blocks"][0]["bbox"]
two["blocks"][0]["bbox"] = [x0, y0, x1, y0 + 34]
two["units"][0].update(src=ROWS[0][0], bbox=[x0, y0, x1, y0 + 34])
two["blocks"].append(dict(two["blocks"][0], id=9, bbox=[x0, y0 + 36, x1, y1], src=ROWS[0][1]))
two["units"].append(dict(two["units"][0], id=9, blocks=[9], bbox=[x0, y0 + 36, x1, y1], src=ROWS[0][1]))
tl = p.tlab.copy()
tl[y0 + 35:y1, x0:x1] = np.where(tl[y0 + 35:y1, x0:x1] == 1, 9, tl[y0 + 35:y1, x0:x1])
got = st.take(two, im, p.blab, tl)[0]["units"]
check([got[0]["bubble"], got[2]["bubble"]] == [None, None] and got[1]["bubble"] == 1, f"two texts in one balloon: whose it is, is not known ({[u['bubble'] for u in got]})")
for side in ((160, 205), (250, 270)):   # (the shape is a side of the balloon, or a light part of the drawing: the new words would leave the old ones' place)
    aside, _bare, _true = page(at=(side, ()))
    a_im, a_lay = np.array(aside.im), layout(aside)
    tm = aside.tlab == 1
    check(st.balloon(a_im, tm) is not None and st.letters(a_im, tm, aside.units[0]["src"], st.balloon(a_im, tm)) is not None, f"words off a shape's middle ({side}): the shape is found")
    got = st.take(a_lay, a_im, aside.blab, aside.tlab)[0]
    check([u["bubble"] for u in got["units"]] == [None, 1] and got["units"][0] == a_lay["units"][0], "… but off balloons they stay where they are")
check(st.take(lay, None, p.blab, p.tlab)[2] == st.take(lay, im, None, p.tlab)[2] == 0, "without a picture or a map: nothing")

# ---- a look that fails leaves the page as it was found
from transapp.worker import common  # noqa: E402
told, emit, common.emit = [], common.emit, lambda **k: told.append(k)
good = st.look(lay, im, p.blab, p.tlab, "001")
balloon, st.balloon = st.balloon, lambda *a, **k: 1 // 0
try:
    got = st.look(lay, im, p.blab, p.tlab, "001")
finally:
    st.balloon, common.emit = balloon, emit
check(good[2:] == (2, None) and got[0] is lay and got[1] is p.blab and got[2:] == (0, "ZeroDivisionError") and told == [{"through_error": "ZeroDivisionError", "name": "001"}],
      f"a look that fails: the page as it was found, an event names the error ({got[2:]}, {told})")


# ---- the new words stand inside the balloon and in its middle, over what shines through; no false word about it
def lettered(lay, lab, lines, dst="en"):
    job = pagekit.new_job("through", {"src": "en", "dst": dst})
    p.write(job)
    Image.fromarray(lab).save(os.path.join(job, "masks", "001_bubbles.png"))
    Image.fromarray(bare).save(os.path.join(job, "clean", "001.png"))
    with open(os.path.join(job, "layout", "001.json"), "w", encoding="utf-8") as f:
        json.dump(lay, f)
    pagekit.write_trans(job, {u["id"]: {"src": u["src"], "tr": t} for u, t in zip(lay["units"], lines)})
    ts.typeset(job, [])
    out = np.array(Image.open(os.path.join(job, "out", "001.png")).convert("RGB")).astype(int)
    return np.abs(out - bare).sum(axis=2) > 60, pagekit.read_fit(job)


for dst, lines in (("en", ("Please wait for me, I will come back with the soup.", "Look over there! Somebody left the lighthouse door open.")),
                   ("ko", ("여기서 기다려 줘. 수프를 가지고 금방 돌아올게.", "저기 봐! 누가 등대 문을 열어 놨어. 같이 가 보자.")),
                   ("ja", ("ここで待ってて。すぐにスープを持って戻るから。", "あそこを見て！誰かが灯台のドアを開けっ放しにしてる。"))):
    ink, fit = lettered(new, lab, lines, dst)
    for i, t in enumerate(true):
        mine = ink.copy()
        mine[:, 495:] &= i == 1
        mine[:, :495] &= i == 0
        ys, xs = np.nonzero(mine)
        cy, cx = (float(np.mean(q)) for q in np.nonzero(t))
        off = ((xs.min() + xs.max()) / 2 - cx, (ys.min() + ys.max()) / 2 - cy) if len(xs) else (999, 999)
        check(len(xs) > 200 and not (mine & ~t).any(), f"{dst}, balloon {i + 1}: every new letter inside ({len(xs)} px, {int((mine & ~t).sum())} outside)")
        check(abs(off[0]) <= 16 and abs(off[1]) <= 16, f"… in its middle ({off[0]:.0f}, {off[1]:.0f} px off)")
        check(fit[i + 1]["mode"] in ("fit", "loose", "per-piece") and fit[i + 1]["size"] >= 24 and not fit[i + 1].get("faults"), f"… at a normal size, nothing wrong told ({fit[i + 1]['size']} px, {fit[i + 1]['mode']}, {fit[i + 1].get('faults')})")

check(st.plain(bare, lay, p.blab) is bare, "a page without such balloons: the letterer measures the picture itself")
flat = st.plain(bare, new, lab)
check(np.ptp(flat[lab == 2].reshape(-1, 3), axis=0).max() == 0 and np.array_equal(flat[lab < 2], bare[lab < 2]), "… else those in one colour, the rest of the page as it is")
check.done()
