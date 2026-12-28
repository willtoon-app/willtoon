# SPDX-License-Identifier: AGPL-3.0-only
"""🔍 transapp/worker/qwen_merge.py, the text finder's merge: the overlap test (QF 0.3), no finds = the page unchanged, a find over
empty art = a new block with its box in the text mask, a find over an app block replaces it and takes its glyph pixels; rule a
(a wide find takes the balloon of the app blocks it replaces; its fill stays inside that balloon), rule b (stacked vertical
pieces of one caption join into one block on the app's box and glyph pixels), rule c (a caption's columns are one line: a find
beside its caption, two finds on one caption, a caption the reader has a block a column), rule d (a find put beside its
letters goes back to its caption), rule e (a find on a caption is a column of it), rule g (a box that runs on past its caption)
and what neither it nor rule f may cut off, and the net (a piece's box covers the letters it takes over). Synthetic pages; no model, no GPU.
Usage: <python> tests/test_qwen_merge.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check  # noqa: E402
from transapp.worker import qwen_merge as M  # noqa: E402

check = Check()
W, H = 600, 900
OPTS = {"src": "ja", "dst": "en", "rtl": True, "sfx": False}


def blk(i, box, bubble=None, kind="text", vertical=False, src="x"):
    return {"id": i, "kind": kind, "bbox": list(box), "score": 1.0, "bubble": bubble, "vertical": vertical, "src": src}


def added(i, box, bubble=None, kind="text", vertical=True, src="y"):
    return dict(blk(i, box, bubble, kind, vertical, src), found=True, extra="t")


def page():
    """A 600 x 900 Japanese page: a vertical caption app block (two glyph columns), a balloon with one app block."""
    im = np.full((H, W, 3), 255, np.uint8)
    tl = np.zeros((H, W), np.int32)
    for y in range(130, 550, 40):
        tl[y:y + 25, 70:95] = 1
        tl[y:y + 25, 110:135] = 1
    tl[400:470, 410:430] = 2
    im[tl > 0] = 0
    bl = np.zeros((H, W), np.uint8)
    bl[390:480, 400:440] = 1
    lay = {"page": "001", "w": W, "h": H, "src": "ja", "ocr": "manga-ocr", "panels": [[0, 0, W, H]],
           "bubbles": [{"bbox": [400, 390, 440, 480]}],
           "blocks": [blk(1, [62, 125, 140, 555], vertical=True, src="ab"), blk(2, [408, 398, 432, 472], bubble=0, vertical=True, src="cd")],
           "units": [{"blocks": [1], "bubble": None, "kind": "text", "bbox": [62, 125, 140, 555], "id": 1, "src": "ab", "vertical": True},
                     {"blocks": [2], "bubble": 0, "kind": "text", "bbox": [400, 390, 440, 480], "id": 2, "src": "cd", "vertical": True}]}
    return lay, im, bl, tl


# ---- the overlap test
check(M.overlaps([0, 0, 10, 10], [5, 5, 15, 15]) is False, "overlaps: 25 of 100 = 0.25 ≤ 0.3 of the smaller box: no")
check(M.overlaps([0, 0, 10, 10], [2, 2, 12, 12]) is True, "overlaps: 64 of 100 > 0.3: yes")
check(M.overlaps([0, 0, 10, 10], [20, 20, 30, 30]) is False, "overlaps: apart: no")

# ---- no finds: the page as it was
lay, im, bl, tl = page()
new, tm, n = M.merge_page(lay, [], im, bl, tl, OPTS)
check(n == 0 and new["blocks"] == lay["blocks"] and new["units"] == lay["units"], "no finds: blocks and units unchanged")
check(bool((tm == tl).all()), "no finds: the text mask unchanged")
new, tm, n = M.merge_page(lay, [{"box": [300, 600, 340, 700], "text": "  ", "kind": "text"}], im, bl, tl, OPTS)
check(n == 0 and new["blocks"] == lay["blocks"], "a find with no text is ignored")

# ---- a find over empty art: a new block, its box in the mask; the app blocks stay
lay, im, bl, tl = page()
new, tm, n = M.merge_page(lay, [{"box": [300, 600, 340, 700], "text": "ドン", "kind": "sfx", "score": 0.9}], im, bl, tl, OPTS)
nb = [b for b in new["blocks"] if b.get("found")]
check(n == 1 and len(nb) == 1 and nb[0]["kind"] == "sfx" and nb[0]["bubble"] is None and nb[0]["extra"] == "finder",
      "a find over empty art: one new block (kind sfx outside balloons, tagged finder)")
check(len(new["blocks"]) == 3 and {b["src"] for b in new["blocks"]} >= {"ab", "cd"}, "…the app's blocks stay")
check(int((tm == nb[0]["id"]).sum()) == 40 * 100, "…its box fills the text mask")
check(any(u["blocks"] == [nb[0]["id"]] for u in new["units"]), "…and it is a unit of its own")
# 🖼 the ground mark (worker/ground.py, art_text): only the merge's new pieces get one; a carried piece keeps the reader's
lay, im, bl, tl = page()
lay["units"][0]["ground"] = "art"
new, tm, n = M.merge_page(lay, [{"box": [300, 600, 340, 700], "text": "ドン", "kind": "sfx", "score": 0.9}], im, bl, tl, OPTS)
g = {tuple(u["blocks"]): u.get("ground") for u in new["units"]}
check(g == {(1,): "art", (2,): None, (3,): "plain"},
      f"🖼 the new piece is marked (white ground: plain), the carried one keeps its mark, the balloon has none ({g})")

# ---- a balloon only the reader saw words in, weakly (music notes read as a phrase): unsure, and read once more; a real line lifts it
from transapp import translate  # noqa: E402


def heard(score, find=("ドン", [300, 600, 340, 700]), **unit):
    lay, im, bl, tl = page()
    lay["blocks"][1].update(score=score, src="「月」の")
    lay["units"][1].update(src="「月」の", **unit)
    before = repr(lay)
    new, tm, n = M.merge_page(lay, [{"box": find[1], "text": find[0], "kind": "text"}], im, bl, tl, OPTS)
    check(repr(lay) == before, "…the layout given stays untouched")
    u = next(u for u in new["units"] if u["bubble"] == 0)
    return new, u, [b for b in new["blocks"] if b["id"] in u["blocks"]]


new, u, bs = heard(0.325)
check(u.get("low") and u.get("low_score") and bs[0].get("doubt") and u["src"] == "「月」の", f"the finder saw nothing there, the layout model was unsure: unsure, to be read again ({u})")
check(translate.keep_default(u, {"src": "ja", "dst": "ko"}) is True, "…it starts as drawn")
check(not any(x.get("low") for x in new["units"] if x is not u and x["bubble"] is None and x["blocks"] == [1]), "…the other pieces stay as they were")
check([b["id"] for b in translate.doubt_blocks(new)] == [bs[0]["id"]], "…only this one is asked again")
for said, low in (("♪♫♪", True), ("月の", True), ("今日は月がとてもきれいですね", False)):
    new, u, bs = heard(0.325)
    translate.apply_reread(new, {bs[0]["id"]: said}, "ja")
    u = next(x for x in new["units"] if x["bubble"] == 0)
    check(bool(u.get("low")) is low and u["src"] == said and translate.keep_default(u, {}) is low, f"read again as {said!r}: {'stays as drawn' if low else 'a real line: translated'}")
for what, a in (("sure", (0.36,)), ("the finder saw words in it", (0.325, ("つき", [409, 399, 431, 471]))), ("the finder gave no text on the page", (0.325, (" ", [300, 600, 340, 700])))):
    new, u, bs = heard(*a)
    check(not u.get("low") and not any(b.get("doubt") for b in bs), f"{what}: a line like any other")
for said in ("NO!", "응.", "GET OUT OF HERE!"):
    lay, im, bl, tl = page()
    lay["ocr"] = "paddle-en"
    lay["blocks"][1].update(score=0.3, src=said)
    lay["units"][1].update(src=said)
    u = next(u for u in M.merge_page(lay, [{"box": [300, 600, 340, 700], "text": "BANG", "kind": "text"}], im, bl, tl, OPTS)[0]["units"] if u["bubble"] == 0)
    check(not u.get("low") and u["src"] == said, f"a reader that finds the lines itself saw {said!r} in a balloon: a line like any other")

# ---- a find over an app block replaces it and takes its glyph pixels
lay, im, bl, tl = page()
new, tm, n = M.merge_page(lay, [{"box": [64, 126, 138, 552], "text": "あいう", "kind": "caption"}], im, bl, tl, OPTS)
cap = [b for b in new["blocks"] if b.get("found")]
check(len(new["blocks"]) == 2 and len(cap) == 1 and cap[0]["src"] == "あいう", "a find over an app block replaces it")
check(int((tm == cap[0]["id"]).sum()) >= int((tl == 1).sum()), "…and takes its glyph pixels")
check({b["src"] for b in new["blocks"]} == {"あいう", "cd"}, "…the other block stays as it was")

# ---- rule a
bubbles = [{"bbox": [798, 877, 843, 1014]}, {"bbox": [100, 100, 300, 300]}]
check(M.balloon_of_replaced([766, 890, 836, 1040], [blk(9, [802, 885, 842, 1009], bubble=0)], bubbles) == 0,
      "rule a: a wide find takes the balloon of the block it replaces")
check(M.balloon_of_replaced([766, 890, 836, 1040], [blk(9, [10, 10, 40, 40], bubble=0)], bubbles) is None,
      "rule a: no replaced block, no balloon")
check(M.balloon_of_replaced([766, 890, 836, 1040], [blk(9, [802, 885, 842, 1009], bubble=None)], bubbles) is None,
      "rule a: a replaced block outside balloons, no balloon")
check(M.balloon_of_replaced([766, 890, 836, 1040], [blk(1, [802, 885, 842, 1009], bubble=0), blk(2, [790, 1000, 836, 1040], bubble=1)],
                            bubbles) is None, "rule a: blocks of two balloons, no balloon")
pair = [{"bbox": [100, 100, 400, 260], "pair": 1}, {"bbox": [300, 250, 460, 350], "pair": 0}]
two = [blk(1, [150, 150, 350, 200], bubble=0), blk(2, [340, 280, 420, 310], bubble=1)]
check(M.balloon_of_replaced([150, 150, 420, 310], two, pair) == 0, "rule a: one find over the texts of two joined balloons takes the one that holds more of it")
check(M.balloon_of_replaced([150, 150, 420, 310], two, [{"bbox": b["bbox"]} for b in pair]) is None, "rule a: two balloons that are no joined pair: none")
check(M.balloon_of_replaced([600, 700, 900, 1100], [blk(9, [802, 885, 842, 1009], bubble=0)], bubbles) is None,
      "rule a: too small a share in the balloon, no balloon")

# ---- two joined balloons the layout model found as one, a find in each (cut_joined): each find is a line in its own balloon
yy, xx = np.mgrid[0:H, 0:W]


def joined(first, second, src="ja", old=(), at=((190, 210), (370, 380))):
    """A pair on paper, columns (ja) or lines (else) of letters in each -> layout, picture, balloon map, the two finds."""
    (ax, ay), (bx, by) = at
    bl = (((xx - ax) / 130) ** 2 + ((yy - ay) / 110) ** 2 <= 1) | (((xx - bx) / 85) ** 2 + ((yy - by) / 85) ** 2 <= 1)
    d = np.hypot(bx - ax, by - ay)
    along = (xx - ax) * (bx - ax) + (yy - ay) * (by - ay)
    bl |= (abs((xx - ax) * (by - ay) - (yy - ay) * (bx - ax)) < 28 * d) & (along > 0) & (along < d * d)
    im = np.full((H, W, 3), 110, np.uint8)
    im[bl] = 250
    finds, size = [], 24
    for (cx, cy), text, k in (((ax, ay), first, 6), ((bx, by), second, 3)):
        n = -(-len(text) // k)
        w, h = (n, k) if src == "ja" else (k, n)
        x0, y0 = int(cx - w * size / 2), int(cy - h * size / 2)
        for i in range(w):
            for j in range(h):
                im[y0 + j * size + 3:y0 + (j + 1) * size - 3, x0 + i * size + 3:x0 + (i + 1) * size - 3] = 20
        finds.append({"box": [x0, y0, x0 + w * size, y0 + h * size], "text": text, "kind": "bubble", "score": 1.0})
    ys, xs = np.nonzero(bl)
    lay = {"page": "001", "w": W, "h": H, "src": src, "ocr": "manga-ocr", "panels": [[0, 0, W, H]],
           "bubbles": [{"bbox": [20, 600, 80, 700]}, {"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}],
           "blocks": list(old), "units": [dict(blk(1, b["bbox"], 1), blocks=[b["id"]], id=i + 1) for i, b in enumerate(old)]}
    return lay, im, bl.astype(np.uint8) * 2, finds


FIRST, SECOND = "しんぱいしないでマッチはもっているからてをつないでかぞえて", "えっどこいつの"
for src, a, b in (("ja", FIRST, SECOND), ("ko", "걱정하지마성냥이있으니까손을잡고열까지세어봐", "뭐라고언제")):
    for rtl in (True, False):
        for at in (((190, 210), (370, 380)), ((390, 210), (210, 380))):
            lay, im, bl, finds = joined(a, b, src, at=at)
            opts = dict(OPTS, src=src, rtl=rtl)
            what = f"{src}, read from the {'right' if rtl else 'left'}, the second balloon {'right' if at[0][0] < at[1][0] else 'left'} below"
            old = M.merge_page(lay, finds, im, bl, None, opts)[0]["units"]
            check(len(old) == 1 and len(old[0]["blocks"]) == 2, f"{what}: without the cut one line for both ({len(old)})")
            new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
            check(len(new_lay["bubbles"]) == 3 and set(np.unique(bl2)) == {0, 2, 3} and bool(((bl2 > 0) == (bl > 0)).all()) and set(np.unique(bl)) == {0, 2},
                  f"{what}: two balloons, together the whole map, the given map untouched ({len(new_lay['bubbles'])})")
            for turn in (finds, finds[::-1]):
                new = M.merge_page(new_lay, turn, im, bl2, None, opts)[0]
                got = [(u["src"], u["bubble"]) for u in new["units"]]
                mine = [int(bl2[at[k][1], at[k][0]]) - 1 for k in (0, 1)]
                check(got == [(a, mine[0]), (b, mine[1])] and mine[0] != mine[1], f"{what}: two lines, each in its own balloon ({got})")
            check(new_lay["bubbles"][1].get("pair") == 2 and new_lay["bubbles"][2].get("pair") == 1 and "pair" not in new_lay["bubbles"][0], f"{what}: each knows the other half")
            again = M.cut_joined(new_lay, finds, im, bl2)
            check(again[0] is new_lay and again[1] is bl2, f"{what}: cut once")
            check("pair" not in lay["bubbles"][1] and len(lay["bubbles"]) == 2, f"{what}: the given layout untouched")
# (others have taken a balloon's place on the map: a see-through balloon the reading found on a patch of plain ground. A line in it stands on the one under its words)
bubbles = [{"bbox": [100, 100, 500, 500], "score": 0.5, "paper": True}, {"bbox": [120, 120, 300, 220], "score": 0.5, "paper": True, "through": True}, {"bbox": [250, 300, 480, 420], "score": 0.5, "paper": True}]
taken = np.zeros((H, W), np.uint8)
taken[100:500, 100:104] = 1
taken[120:220, 120:300], taken[300:420, 250:480] = 2, 3
check([M.balloon_at(b, bubbles, taken) for b in ([130, 130, 290, 210], [260, 310, 470, 410], [130, 430, 240, 480])] == [1, 2, 0], "a balloon whose place others took: its lines go to those, one on open ground stays with it")
check(M.balloon_at([130, 130, 290, 210], [bubbles[0], dict(bubbles[1], drawn=True)], taken) == 0 and M.balloon_at([130, 130, 290, 210], bubbles[:1], taken) == 0, "... never to a drawing, nor to a number the layout does not have")
got = M.merge_page(dict(joined(FIRST, SECOND)[0], bubbles=bubbles, blocks=[], units=[]), [{"box": [130, 130, 290, 210], "text": FIRST, "kind": "bubble", "score": 1.0}], np.full((H, W, 3), 230, np.uint8), taken, None, OPTS)[0]
check([u["bubble"] for u in got["units"]] == [1], f"... and the page's line hangs on it ({[u['bubble'] for u in got['units']]})")
lay, im, bl, finds = joined(FIRST, SECOND)
for less, what in ((finds[:1], "one find"), ([], "no find"), ([finds[0], dict(finds[1], text=" ")], "one find without words"),
                   ([finds[0], dict(finds[0], box=[finds[0]["box"][0], finds[0]["box"][3] - 30, finds[0]["box"][2], finds[0]["box"][3]])], "two finds in one half")):
    same = M.cut_joined(lay, less, im, bl)
    check(same[0] is lay and same[1] is bl, f"{what}: nothing is cut")
check(M.cut_joined(lay, finds, im, None) == (lay, None), "no balloon map: nothing is cut")
for wrong in (7, -1, "0", True, 1.0, None, [0], 1):   # (a project file can say anything)
    check(M.balloon_at(finds[0]["box"], [lay["bubbles"][0], dict(lay["bubbles"][1], pair=wrong)], bl) == 1, f"a balloon whose other half is {wrong!r}: itself")
box = finds[1]["box"]
lay, im, bl, finds = joined(FIRST, SECOND, old=[blk(1, finds[0]["box"], 1, vertical=True, src="しんぱい"), blk(2, box, 1, vertical=True, src="えっ")])
new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
check([b["bubble"] for b in new_lay["blocks"]] == [int(bl2[210, 190]) - 1, int(bl2[380, 370]) - 1], "the reader's blocks go with their halves")
new = M.merge_page(new_lay, finds, im, bl2, None, OPTS)[0]
check([u["src"] for u in new["units"]] == [FIRST, SECOND] and len({u["bubble"] for u in new["units"]}) == 2, "…and the finds take their places")
for k in (0, 1):   # (the finder read only one of the two, the other half has the reader's text)
    lay, im, bl, finds = joined(FIRST, SECOND)
    lay["blocks"] = [blk(1, finds[1 - k]["box"], 1, vertical=True, src=(FIRST, SECOND)[1 - k])]
    lay["units"] = [dict(blk(1, finds[1 - k]["box"], 1, vertical=True, src=(FIRST, SECOND)[1 - k]), blocks=[1])]
    old = M.merge_page(lay, finds[k:k + 1], im, bl, None, OPTS)[0]["units"]
    new_lay, bl2 = M.cut_joined(lay, finds[k:k + 1], im, bl)
    new = M.merge_page(new_lay, finds[k:k + 1], im, bl2, None, OPTS)[0]
    check(len(old) == 1 and [u["src"] for u in new["units"]] == [FIRST, SECOND] and len({u["bubble"] for u in new["units"]}) == 2,
          f"a find in the {('first', 'second')[k]} half, the reader's text in the other: two lines, each in its own balloon ({[(u['src'], u['bubble']) for u in new['units']]})")

# ---- rule b
app = [blk(5, [213, 112, 344, 570], vertical=True)]
g = M.stacked_groups([added(11, [221, 118, 322, 522]), added(12, [221, 552, 322, 740])], app)
check([[x["id"] for x in grp] for grp in g] == [[11, 12]], "rule b: stacked pieces of one column group")
check(M.stacked_groups([added(11, [221, 118, 270, 522]), added(12, [280, 118, 330, 522])], app) == [],
      "rule b: side-by-side columns do not group")
check(M.stacked_groups([added(11, [221, 118, 322, 522]), added(12, [221, 700, 322, 900])], app) == [],
      "rule b: a far gap does not group")
check(M.stacked_groups([added(11, [621, 118, 722, 522]), added(12, [621, 552, 722, 740])], app) == [],
      "rule b: no replaced app block, no group")
for kw in ({"bubble": 0}, {"kind": "sfx"}, {"vertical": False}):
    check(M.stacked_groups([added(11, [221, 118, 322, 522], **kw), added(12, [221, 552, 322, 740], **kw)], app) == [],
          f"rule b: pieces {kw} do not group")
check(M.stacked_groups([added(11, [221, 118, 322, 522]), added(12, [221, 552, 322, 740])],
                       [blk(5, [213, 112, 344, 570], bubble=0, vertical=True)]) == [], "rule b: a replaced block in a balloon, no group")

two = [added(11, [221, 118, 322, 522]), added(12, [221, 552, 322, 740])]
check(len(M.stacked_groups(two, app, [[200, 100, 400, 800]])) == 1 and len(M.stacked_groups(two, app, [[500, 0, 600, 900]])) == 1,
      "rule b: pieces of one panel, or in none, group")
check(M.stacked_groups(two, app, [[200, 100, 400, 535], [200, 540, 400, 800]]) == [], "rule b: a caption and the words in the panel under it do not group")
check(M.stacked_groups([added(11, [221, 118, 322, 522]), added(12, [250, 530, 290, 740])], app) == [], "rule b: a piece less than half as wide does not group")

# ---- both rules on one page (a made-up page)
lay, im, bl, tl = page()
items = [{"box": [70, 128, 130, 520], "text": "あい", "kind": "caption", "score": 1.0},
         {"box": [70, 545, 130, 760], "text": "うえ", "kind": "caption", "score": 1.0},
         {"box": [360, 395, 432, 478], "text": "ドン", "kind": "sfx", "score": 1.0}]
new, tm, n = M.merge_page(lay, items, im, bl, tl, OPTS)
units = new["units"]
bub = [u for u in units if u.get("bubble") is not None]
capu = [u for u in units if u.get("bubble") is None]
check(len(units) == 2 and len(bub) == 1 and bub[0]["kind"] == "text", "rules a + b: 2 units; the wide sound is balloon text (lettered)")
check(len(capu) == 1, "rule b: one caption unit")
jb = [b for b in new["blocks"] if b.get("joined")]
check(len(jb) == 1 and jb[0]["bbox"] == [62, 125, 140, 555], "rule b: the joined block sits on the app block's box")
check(jb and jb[0]["src"] == "あいうえ", "rule b: both readings, top to bottom, the Japanese joiner")
check(jb and int((tm == jb[0]["id"]).sum()) == 2 * 11 * 25 * 25, "rule b: exactly the app's glyph pixels, no box fill")
check(int((tm[560:900, :] > 0).sum()) == 0, "rule b: nothing masked over the art below the caption")
b0 = [b for b in new["blocks"] if b.get("bubble") == 0]
bm = tm == b0[0]["id"] if b0 else np.zeros((H, W), bool)
check(len(b0) == 1 and int(bm.sum()) > 0 and int(bm[:, :400].sum()) == 0 and int(bm.sum()) == int(bm[390:480, 400:440].sum()),
      "rule a: the wide box's fill stays inside the balloon")
new2, _, _ = M.merge_page(lay, items, im, None, tl, OPTS)
check(any(b.get("bubble") == 0 for b in new2["blocks"]), "rule a without a balloon mask: the balloon's box is used")

# ---- rule c and the net: a caption of three columns off balloons (made-up words); the finder's boxes one column wide
SAID = "あさのひかりがまどからゆっくりとへやにさしこんでくる"   # 26 letters: three columns
COLS = [250, 210, 170]   # the columns' left edges, right to left; each 25 px wide


def caption(blocks=((165, 95, 280, 405, SAID),), src="ja", top=100, last=8):
    """A white page with the caption's letters (three columns of 25 x 25 px letters) and the reader's block(s) on it."""
    im, tl = np.full((H, W, 3), 255, np.uint8), np.zeros((H, W), np.int32)
    lay = {"page": "001", "w": W, "h": H, "src": src, "ocr": "manga-ocr", "panels": [[0, 0, W, H]], "bubbles": [], "blocks": [], "units": []}
    for i, (x0, y0, x1, y1, said) in enumerate(blocks, 1):
        lay["blocks"].append(blk(i, [x0, y0, x1, y1], vertical=True, src=said))
        lay["units"].append({"blocks": [i], "bubble": None, "kind": "text", "bbox": [x0, y0, x1, y1], "id": i, "src": said, "vertical": True})
    for k, cx in enumerate(COLS):
        for n in range(last if k == 2 else 8):
            y = top + n * 38
            i = next((i for i, b in enumerate(blocks, 1) if b[0] <= cx and cx + 25 <= b[2]), 0)
            tl[y:y + 25, cx:cx + 25] = i
            im[y:y + 25, cx:cx + 25] = 0
    return lay, im, tl


def merged(finds, page_of, opts=OPTS):
    lay, im, tl = page_of
    new, tm, _ = M.merge_page(lay, [{"box": list(b), "text": t, "kind": k, "score": 1.0} for b, t, k in finds], im, None, tl, opts)
    bare = []   # letters erased that no line covers
    for b in new["blocks"]:
        ys, xs = np.nonzero((tm == b["id"]) & (tl > 0))
        x0, y0, x1, y1 = b["bbox"]
        bare.append(int(((xs < x0) | (xs >= x1) | (ys < y0) | (ys >= y1)).sum()))
    return new, tm, bare


new, tm, bare = merged([((165, 100, 200, 392), SAID, "caption")], caption())
check([b["bbox"] for b in new["blocks"]] == [[165, 100, 275, 392]] and bare == [0],
      f"net: a find one column wide on a caption of three covers all its letters ({[b['bbox'] for b in new['blocks']]})")
check(len(new["units"]) == 1 and new["units"][0]["bbox"] == [165, 100, 275, 392] and new["units"][0]["src"] == SAID, "…and so does its unit")
check(int((tm > 0).sum()) == int((caption()[2] > 0).sum()) + 292 * 35 - 8 * 25 * 25, "…the box fill stays in the finder's own box")
new, tm, bare = merged([((165, 98, 278, 394), SAID, "caption")], caption())
check([b["bbox"] for b in new["blocks"]] == [[165, 98, 278, 394]], "net: a box that covers its letters stays as the finder wrote it")
new, tm, bare = merged([((165, 100, 278, 361), SAID, "caption")], caption(last=5))
check([b["bbox"] for b in new["blocks"]] == [[165, 100, 278, 391]] and bare == [0],
      f"net: a last letter outside the box, a small share of the pixels ({[b['bbox'] for b in new['blocks']]})")
lay, im, tl = caption(last=5)
tl[tl > 0] = 0
tl[95:405, 165:280] = 1   # the mask as a box round the letters
new, tm, bare = merged([((185, 130, 260, 370), SAID, "caption")], (lay, im, tl))
check([b["bbox"] for b in new["blocks"]] == [[185, 130, 260, 370]], "net: a mask that is a box round the letters says nothing about them")
new, tm, bare = merged([((165, 100, 200, 392), SAID[:8], "caption")], (lay, im, tl))
check([b["bbox"] for b in new["blocks"]] == [[165, 95, 280, 405]], "…but a find that read less than the app covers what it erases")

new, tm, bare = merged([((290, 100, 325, 392), SAID, "caption")], caption())
check(len(new["blocks"]) == 1 and new["blocks"][0]["bbox"] == [165, 95, 325, 405] and new["blocks"][0]["src"] == SAID and bare == [0],
      f"rule c: a find beside its caption replaces it: one line, not two ({[b['bbox'] for b in new['blocks']]})")
new, tm, bare = merged([((290, 100, 325, 392), "つぎのひはあめがふっていた", "caption")], caption())
check(len(new["blocks"]) == 2 and {b["src"] for b in new["blocks"]} == {SAID, "つぎのひはあめがふっていた"}, "rule c: another text beside a caption stays its own")
new, tm, bare = merged([((165, 95, 280, 405), SAID, "caption"), ((290, 100, 325, 392), SAID, "caption")], caption())
check(len(new["blocks"]) == 2, "rule c: a caption read whole, the same words beside it: two lines, as the finder has them")
new, tm, bare = merged([((165, 100, 200, 392), SAID[13:], "caption"), ((250, 100, 285, 392), SAID[:13], "caption")], caption())
check(len(new["blocks"]) == 1 and new["blocks"][0]["src"] == SAID and new["blocks"][0]["joined"] == 2 and bare == [0],
      "rule c: two finds on one caption, the middle column in neither: one line, its halves in reading order")
new, tm, bare = merged([((250, 100, 278, 392), SAID[:9], "caption"), ((165, 100, 240, 392), SAID[9:], "caption")], caption())
check(len(new["blocks"]) == 2 and bare == [0, 0], "rule c: two finds that cover all its columns stay two")
col = [(COLS[k] - 4, 95, COLS[k] + 29, 405, SAID[a:b]) for k, (a, b) in enumerate(((0, 9), (9, 18), (18, 26)))]
new, tm, bare = merged([((165, 100, 200, 392), SAID, "caption")], caption(col))
check(len(new["blocks"]) == 1 and new["blocks"][0]["src"] == SAID and bare == [0] and new["blocks"][0]["bbox"][2] >= 275,
      f"rule c: a caption the reader has a block a column: one line over all of them ({[b['bbox'] for b in new['blocks']]})")
new, tm, bare = merged([((290, 100, 325, 392), SAID, "sfx")], caption())
check(len(new["blocks"]) == 2, "rule c: a sound effect is no part of a caption")
KO = "아침 햇살이 창문으로 천천히 들어온다"
new, tm, bare = merged([((290, 100, 325, 392), KO, "caption")], caption(((165, 95, 280, 405, KO),), src="ko"), dict(OPTS, src="ko", rtl=False))
check(len(new["blocks"]) == 2, "rule c: only where text runs in columns (Korean: the two stay)")

# ---- rule d: the caption's short last column (two letters) came with a box over the art above it (a panel's number)
ON, OFF = (165, 100, 278, 392), (150, 40, 240, 80)
new, tm, bare = merged([(ON, SAID[:-2], "caption"), (OFF, SAID[-2:], "caption")], caption(last=2))
check(len(new["blocks"]) == 1 and new["blocks"][0]["src"] == SAID and bare == [0] and len(new["units"]) == 1,
      f"rule d: the column goes back to its caption, at its end ({[b['bbox'] for b in new['blocks']]})")
check(not (tm[:95] > 0).any(), "…and nothing is masked where the finder had put it: the art there stays")
new, tm, bare = merged([(ON, SAID[2:], "caption"), ((210, 40, 300, 80), SAID[:2], "caption")], caption())
check(len(new["blocks"]) == 1 and new["blocks"][0]["src"] == SAID and not (tm[:95] > 0).any(), "rule d: the caption's first letters go to its start")
for what, finds in (("the caption's find has read these letters too", [(ON, SAID, "caption"), (OFF, SAID[-2:], "caption")]),
                    ("other letters", [(ON, SAID[:-2], "caption"), (OFF, "そら", "caption")]),
                    ("one letter", [(ON, SAID[:-1], "caption"), (OFF, SAID[-1:], "caption")]),
                    ("a box further off than its shorter side", [(ON, SAID[:-2], "caption"), ((150, 5, 240, 45), SAID[-2:], "caption")]),
                    ("no find on the caption", [(OFF, SAID[-2:], "caption")]),
                    ("a sound effect", [(ON, SAID[:-2], "caption"), (OFF, SAID[-2:], "sfx")])):
    new, tm, bare = merged(finds, caption(last=2))
    x0, y0, x1, y1 = finds[-1][0]
    check([x0, y0, x1, y1] in [b["bbox"] for b in new["blocks"]] and (tm[y0:y1, x0:x1] > 0).all(), f"rule d: {what}: it stays a line of its own")
new, tm, bare = merged([(ON, SAID[:-2], "caption"), (OFF, SAID[-2:], "caption"), ((300, 60, 340, 120), SAID[-2:], "caption")], caption(last=2))
check(sorted(b["src"] for b in new["blocks"]) == sorted([SAID, SAID[-2:]]), "rule d: the same letters given twice go into the caption once")
lay, im, tl = caption(((165, 95, 280, 405, SAID), (150, 40, 240, 80, SAID[-2:])), last=2)
tl[48:73, 160:210] = 2
new, tm, bare = merged([(ON, SAID[:-2], "caption"), (OFF, SAID[-2:], "caption")], (lay, im, tl))
check(len(new["blocks"]) == 2, "rule d: where the reader has text too, the find is where its letters are")
cut = len(KO) - 2
new, tm, bare = merged([(ON, KO[:cut], "caption"), (OFF, KO[cut:], "caption")], caption(((165, 95, 280, 405, KO),), src="ko", last=2), dict(OPTS, src="ko", rtl=False))
check(len(new["blocks"]) == 2, "rule d: only where text runs in columns")

# ---- rule e: the caption's box is whole, its short last column a find of its own on it: one line, not two on one another
for n in (2, 1):
    new, tm, bare = merged([(ON, SAID[:-n], "caption"), ((165, 100, 200, 100 + 33 * n), SAID[-n:], "caption")], caption(last=n))
    check(len(new["blocks"]) == 1 and new["blocks"][0]["src"] == SAID and new["blocks"][0]["joined"] == 2 and bare == [0] and len(new["units"]) == 1,
          f"rule e: a last column of {n} on its caption is read into it, at the end ({[b['src'] for b in new['blocks']]})")
FIRST = (244, 100, 278, 166)
new, tm, bare = merged([(ON, SAID[2:], "caption"), (FIRST, SAID[:2], "caption")], caption())
check([b["src"] for b in new["blocks"]] == [SAID], "rule e: a piece at its right side goes to the start")
new, tm, bare = merged([(ON, SAID[2:-2], "caption"), ((165, 100, 200, 166), SAID[-2:], "caption"), (FIRST, SAID[:2], "caption")], caption(last=2))
check([b["src"] for b in new["blocks"]] == [SAID] and new["blocks"][0]["joined"] == 3, "rule e: a piece at either side")
new, tm, bare = merged([(ON, SAID, "caption"), ((165, 100, 200, 166), SAID[-2:], "caption")], caption(last=2))
check([b["src"] for b in new["blocks"]] == [SAID], "rule e: letters the caption's reading has at that end are not said twice")
new, tm, bare = merged([(ON, SAID, "caption"), ((165, 100, 200, 200), SAID[9:12], "caption")], caption())
check([b["src"] for b in new["blocks"]] == [SAID], "rule e: ... nor three letters it has anywhere")
for what, find in (("a reading aid half as large as the letters", ((236, 100, 250, 150), "あさの", "caption")), ("a sound effect", ((165, 100, 200, 166), "ドン", "sfx")),
                   ("a find that lies mostly beside it", ((140, 100, 175, 166), "そら", "caption")), ("a find as wide as the caption", ((170, 330, 275, 392), "そらのいろ", "caption")),
                   ("a find with more than half as many letters", ((165, 100, 240, 392), "つぎのひはあめがふっていたのでした", "caption"))):
    new, tm, bare = merged([(ON, SAID, "caption"), find], caption())
    check(sorted(b["src"] for b in new["blocks"]) == sorted([SAID, find[1]]), f"rule e: {what} stays its own ({[b['src'] for b in new['blocks']]})")
new, tm, bare = merged([(ON, KO, "caption"), ((165, 100, 200, 166), "하늘", "caption")], caption(((165, 95, 280, 405, KO),), src="ko"), dict(OPTS, src="ko", rtl=False))
check(len(new["blocks"]) == 2, "rule e: only where text runs in columns")

# ---- rule f: the finder cut a caption's box into its columns, edge to edge (33, 58 and 37 px wide: too unlike for the reader's
# columns rule): one line over them, the columns blocks of their own
CUT = [((245, 100, 278, 392), SAID[:9], "caption"), ((187, 100, 245, 392), SAID[9:18], "caption"), ((150, 100, 187, 250), SAID[18:], "caption")]


def lines_of(finds, page_of, opts=OPTS):
    new, tm, bare = merged(finds, page_of, opts)
    return [u["src"] for u in new["units"]], new, tm, bare


got, new, tm, bare = lines_of(CUT, caption(last=4))
check(got == [SAID] and new["units"][0]["columns"] == 3 and len(new["blocks"]) == 3 and bare == [0, 0, 0], f"rule f: three columns, one line ({got})")
check([b["bbox"][1] for b in new["blocks"]] == [95] * 3, "rule f: they begin where the caption begins (a bracket above the finder's boxes goes too)")
got, new, tm, bare = lines_of([CUT[0], ((187, 100, 245, 640), SAID[9:18], "caption"), CUT[2]], caption())
check(got == [SAID] and new["units"][0]["bbox"][3] <= 415 and not (tm[420:] > 0).any(),
      f"rule f: a box of them that reaches far below its column ends with the caption ({[b['bbox'] for b in new['blocks']]})")
got = lines_of([CUT[0], CUT[1], ((150, 100, 187, 170), "あさ", "caption")], caption(((165, 95, 280, 405, SAID[:18] + "あさ"),), last=2))[0]
check(got == [SAID[:18] + "あさ"], f"rule f: said from right to left, also where the last one says what the first begins with ({got})")
got = lines_of([CUT[0], CUT[1], ((150, 100, 187, 137), "る", "caption")], caption(((165, 95, 280, 405, SAID[:18] + "る"),), last=1))[0]
check(got == [SAID[:18] + "る"], f"rule f: a last column of one letter, its box no taller than wide ({got})")
for (x0, x1), top, why in (((165, 235), 100, "a gap between them"), ((165, 245), 118, "not level at the top")):   # (they cover all its columns)
    got = lines_of([CUT[0], ((x0, top, x1, 392), SAID[9:], "caption")], caption())[0]
    check(len(got) == 2, f"rule f: {why}: they stay two ({got})")
OTHER = "つぎのひはあめがふっていたので"
got = lines_of([CUT[0], ((187, 100, 245, 392), OTHER, "caption")], caption(((245, 95, 280, 405, SAID[:9]), (187, 95, 245, 405, OTHER))))[0]
check(len(got) == 2, f"rule f: two the reader has as two stay two ({got})")
got = lines_of([CUT[0], ((165, 100, 245, 392), OTHER, "caption")], caption())[0]
check(len(got) == 2, f"rule f: words the reader's caption does not hold stay their own ({got})")
got = lines_of([((165, 100, 200, 392), SAID, "caption"), ((200, 100, 278, 392), SAID, "caption")], caption())[0]
check(len(got) == 2, f"rule f: twice the whole caption is not its columns ({len(got)})")

# ---- rule g: the finder's box of a caption runs on into the panel under it (or over it): it ends with the caption, the drawing stays
for box, what in (((165, 100, 278, 640), "end"), ((165, 0, 278, 392), "top")):
    got, new, tm, bare = lines_of([(box, SAID, "caption")], caption())
    b = new["blocks"][0]["bbox"]
    check(got == [SAID] and 85 <= b[1] <= 100 and 392 <= b[3] <= 415 and not (tm[416:] > 0).any() and not (tm[:84] > 0).any() and bare == [0],
          f"rule g: a box that runs on past its caption's {what} is cut there ({b})")
for what, box, text, kind in (("a letter further", (165, 100, 278, 430), SAID, "caption"), ("more words than the reader has", (165, 100, 278, 640), SAID + "つぎのひはあめがふっていた", "caption"),
                              ("other words", (165, 100, 278, 640), "つぎのひはあめがふっていたのでいえにかえりました", "caption"), ("a sound effect", (165, 100, 278, 640), SAID, "sfx")):
    new = lines_of([(box, text, kind)], caption())[1]
    check([b["bbox"][3] for b in new["blocks"] if b.get("found")] == [box[3]], f"rule g: {what}: the box stays ({[b['bbox'] for b in new['blocks']]})")
new = lines_of([((165, 100, 278, 640), KO, "caption")], caption(((165, 95, 280, 405, KO),), src="ko"), dict(OPTS, src="ko", rtl=False))[1]
check([b["bbox"][3] for b in new["blocks"]] == [640], "rule g: only where text runs in columns")

# ---- ... but no letter is lost to a cut (rules f and g): the reader's block can end before the caption does (a long dash, dots, a last row),
# and what lies past the cut is neither read nor erased


def longer(rows, signs="", ground=None, fat=False, below=0):
    """The caption with `rows` rows of letters where the reader's block holds eight, or `signs` under its last column; `ground`: colour
    of what lies under the page's row 430; `fat`: letters that fill more of the block than the paper does; `below`: rows of a drawing there"""
    lay, im, tl = caption()
    if ground is not None:
        im[430:] = ground
    for k, cx in enumerate(COLS):
        for n in range(8, rows + (len(signs) if k == 2 else 0)):
            im[100 + n * 38:125 + n * 38, cx + 9 * (n >= rows):cx + 25 - 9 * (n >= rows)] = 0
    if fat:
        for k, cx in enumerate(COLS):
            for n in range(rows):
                im[100 + n * 38:137 + n * 38, max(165, cx - 6):cx + 32] = 0
    for y in range(440, 440 + 12 * below, 12):
        im[y:y + 3, 170:270] = (90, 60, 50)
    return lay, im, tl


def left(im, tm, y0=410):
    """Ink past the reader's block that no mask holds, px"""
    return int(((im.sum(axis=2) < 150) & (tm == 0))[y0:].sum())


BESIDE = "よるのまちはしずか"
ROWS = [((245, 100, 278, 392), SAID[:9], "caption"), ((187, 100, 245, 392), SAID[9:18], "caption"), ((165, 100, 187, 392), SAID[18:], "caption")]
for rows in (9, 10, 11):   # rule f: columns longer than the reader's block, its reading as short
    pg = longer(rows)
    cols = [((x0, 100, x1, 100 + 38 * rows), text, kind) for (x0, _, x1, _), text, kind in ROWS]
    got, new, tm, bare = lines_of(cols, pg)
    check(got == [SAID] and left(pg[1], tm) == 0, f"rule f: columns {rows - 8} letters longer than the reader's block lose none ({left(pg[1], tm)} px)")
for signs in ("――", "―――", "……――", "……―――"):   # rule g: what the find reads more
    pg = longer(8, signs)
    got, new, tm, bare = lines_of([((165, 100, 278, 400 + 38 * len(signs)), SAID + signs, "caption")], pg)
    check(got == [SAID + signs] and left(pg[1], tm) == 0, f"rule g: {len(signs)} signs under the reader's block stay in the box ({left(pg[1], tm)} px)")
for signs, fat in (("―――", False), ("――――", False), ("――――", True)):   # ... and what neither of the two reads
    pg = longer(8, signs, fat=fat)
    got, new, tm, bare = lines_of([((165, 100, 278, 760), SAID, "caption")], pg)
    b = new["blocks"][0]["bbox"]
    check(left(pg[1], tm) == 0 and b[3] <= 430 + 38 * len(signs), f"rule g: {len(signs)} signs nobody read{', the letters fat' * fat}: on the caption's paper the box goes as far as they do ({left(pg[1], tm)} px, {b})")
pg = longer(8, "――", ground=(90, 130, 80), below=20)
got, new, tm, bare = lines_of([((165, 100, 278, 760), SAID + "――", "caption")], pg)
b = new["blocks"][0]["bbox"]
check(left(pg[1], tm) == 0 and b[3] < 600, f"rule g: signs that stand past the paper keep their room, the drawing under them stays ({b})")
pg = longer(8)
for words, end, why in ((SAID + "―", 500, "with a sign more: past the block, but not past the room of that sign"), (SAID + BESIDE[:4], 760, "with four letters more: the reader missed some")):
    got, new, tm, bare = lines_of([((165, 100, 278, end), words, "caption")], pg)
    check(new["blocks"][0]["bbox"][3] == end, f"rule g: {why}: the box stays ({new['blocks'][0]['bbox']})")
pg = longer(8, ground=(90, 130, 80), below=20)
got, new, tm, bare = lines_of([((165, 100, 278, 760), SAID, "caption")], pg)
b = new["blocks"][0]["bbox"]
check(395 <= b[3] <= 430 and not (tm[430:] > 0).any(), f"rule g: a box that runs on into a drawing ends on the caption's paper ({b})")
got, new, tm, bare = lines_of([((245, 100, 278, 760), SAID[:9], "caption")] + ROWS[1:], pg)
check(got == [SAID] and not (tm[430:] > 0).any(), f"rule f: and so does one of its columns ({[b['bbox'] for b in new['blocks']]})")
pg = longer(11)
pg[1][100 + 38 * 11:, :] = 255
cols = [((x0, 100, x1, 760), text, kind) for (x0, _, x1, _), text, kind in ROWS]
got, new, tm, bare = lines_of(cols, pg)
check(got == [SAID] and left(pg[1], tm) == 0 and not (tm[540:] > 0).any() and len({b["bbox"][3] for b in new["blocks"]}) == 1,
      f"rule f: cut once, where the letters end, not once more by rule g ({[b['bbox'] for b in new['blocks']]}, {left(pg[1], tm)} px)")

# ---- a caption cut into its columns takes in nothing beside it that a gap parts from it, and two captions of several columns are not one
# caption cut in two: a gap of one letter is a small part of their width
WIDE = [((243, 100, 280, 392), SAID[:9], "caption"), ((204, 100, 243, 392), SAID[9:18], "caption"), ((165, 100, 204, 392), SAID[18:], "caption")]
for gap in (10, 20, 30):
    x1 = 165 - gap
    got = lines_of(WIDE + [((x1 - 36, 100, x1, 392), BESIDE, "caption")], caption(((165, 95, 280, 405, SAID), (x1 - 38, 95, x1, 405, BESIDE))))[0]
    check(sorted(got) == sorted([SAID, BESIDE]), f"rule f: a caption {gap} px beside one cut into its columns stays its own ({got})")
for gap in (10, 20, 30):   # ... and on its other side, read before it
    x0 = 280 + gap
    got = lines_of(WIDE + [((x0, 100, x0 + 36, 392), BESIDE, "caption")], caption(((165, 95, 280, 405, SAID), (x0, 95, x0 + 38, 405, BESIDE))))[0]
    check(sorted(got) == sorted([SAID, BESIDE]), f"rule f: a caption {gap} px before one cut into its columns stays its own ({got})")
check(M.cut([[245, 100, 278, 392], [187, 100, 245, 392]], 25) and M.cut([[430, 100, 580, 392], [280, 100, 430, 392]], 25), "rule f: edge to edge is cut in two")
check(not M.cut([[430, 100, 580, 392], [268, 100, 418, 392]], 25), "rule f: a gap of half a letter is one, however wide the boxes are")
# ... and the finder pushed both boxes of a caption to one side, so that one lies half over the other
OVER = [((218, 100, 290, 392), SAID[:9], "caption"), ((185, 100, 255, 392), SAID[9:], "caption")]
got, new, tm, bare = lines_of(OVER, caption())
check(got == [SAID] and len(new["blocks"]) == 2 and left(caption()[1], tm, 0) == 0, f"rule f: two boxes half over one another that read the caption once are its columns ({got})")
got = lines_of([OVER[0], ((185, 118, 255, 392), SAID[9:], "caption")], caption())[0]
check(len(got) == 2, f"rule f: ... not level at the top: they stay two ({got})")
got = lines_of([OVER[0], (OVER[1][0], SAID, "caption")], caption())[0]
check(len(got) == 2, f"rule f: ... the second reads the whole caption: they stay two ({got})")
got = lines_of([OVER[0], (OVER[1][0], SAID[5:], "caption")], caption())[0]
check(len(got) == 2, f"rule f: ... or the end of the first once more: they stay two ({got})")
got = lines_of([OVER[0], (OVER[1][0], SAID[9:].replace("へや", "へか"), "caption")], caption())[0]
check(len(got) == 1, f"rule f: ... a letter misread in one of them: they are its columns all the same ({got})")
# ... but a box over the caption's that reads something else is another caption's, pushed there: together the two still hold most of the caption
SHORT, AT = "みずたまり", {"after": ((165, 100, 278, 392), (125, 98, 185, 290), (117, 95, 155, 303)), "before": ((168, 100, 280, 392), (260, 98, 320, 290), (290, 95, 328, 303))}
for side, (box, pushed, block) in AT.items():
    finds, both = [(box, SAID, "caption"), (pushed, SHORT, "caption")], ((165, 95, 280, 405, SAID), (*block, SHORT))
    got = lines_of(finds, caption(both))[0]
    check(sorted(got) == sorted([SAID, SHORT]), f"rule f: a short caption {side} it, its box over the caption's, stays its own ({got})")
    got = lines_of(finds, caption(both[:1]))[0]
    check(sorted(got) == sorted([SAID, SHORT]), f"rule f: ... also where the reader has only the long one ({got})")
got = lines_of([(AT["after"][0], SAID[:20], "caption"), (AT["after"][1], "みちでくまと", "caption")], caption())[0]
check("みちでくまと" in got, f"rule f: ... also with two letters that stand in the caption by chance, where the long box missed them ({got})")
TWICE = ("はるのかぜがふくまちに", "はるのあめがふるまちで")
got = lines_of([((245, 100, 278, 392), TWICE[0], "caption"), ((165, 100, 245, 392), TWICE[1], "caption")], caption(((165, 95, 280, 405, "".join(TWICE)),)))[0]
check(got == ["".join(TWICE)], f"rule f: edge to edge, the same words may stand in both columns ({got})")
check(M.cut([[218, 100, 290, 392], [185, 100, 260, 392]], 25) and not M.cut([[218, 100, 290, 392], [185, 100, 265, 392]], 25), "rule f: ... over one another by more than that is one place read twice")

# ---- two captions of three columns beside each other, the gap under a caption's width: never one line (detect._merge_columns takes the gap
# by the block's width: a caption that got all of its columns looked like one wide column beside another)
NEXT = "よるになるとまちのあかりがひとつずつきえていきました"   # 26 letters


def neighbours(said, finds, gap=60):
    """Two captions, `gap` px between them; `finds` = [(box, text)] on them -> the page's lines as [box, text, joined columns]"""
    im, tl = np.full((H, W, 3), 255, np.uint8), np.zeros((H, W), np.int32)
    lay = {"page": "001", "w": W, "h": H, "src": "ja", "ocr": "manga-ocr", "panels": [[0, 0, W, H]], "bubbles": [], "blocks": [], "units": []}
    for i, (left, text) in enumerate(((340, said[0]), (225 - gap, said[1])), 1):
        bb = [left, 95, left + 115, 405]
        lay["blocks"].append(blk(i, bb, vertical=True, src=text))
        lay["units"].append({"blocks": [i], "bubble": None, "kind": "text", "bbox": bb, "id": i, "src": text, "vertical": True})
        for k in range(3):
            for n in range(8):
                x, y = left + 5 + k * 40, 100 + n * 38
                tl[y:y + 25, x:x + 25] = i
                im[y:y + 25, x:x + 25] = 0
    new, _, _ = M.merge_page(lay, [{"box": list(b), "text": t, "kind": "caption", "score": 1.0} for b, t in finds], im, None, tl, OPTS)
    return [[u["bbox"], u["src"], u.get("columns")] for u in new["units"]]


for said, what in (((SAID, NEXT), "other words"), ((SAID, SAID[:-3] + "いった"), "nearly the same words"), ((SAID, SAID), "the same words")):
    want = [[[345, 100, 450, 391], said[0], None], [[170, 100, 275, 391], said[1], None]]
    got = neighbours(said, [((425, 100, 450, 391), said[0]), ((250, 100, 275, 391), said[1])])
    check(got == want, f"two captions side by side, a find one column wide on each: two lines ({what}: {len(got)})")
got = neighbours((SAID, NEXT), [((425, 100, 450, 391), SAID), ((170, 100, 275, 391), NEXT)])
check(len(got) == 2, f"…and beside a caption the finder has whole ({len(got)})")
got = neighbours((SAID[:13], SAID[:-3] + "いった"), [((345, 100, 450, 391), SAID)], gap=110)   # (too wide a gap for the reader's columns rule)
check(len(got) == 2 and {g[1] for g in got} == {SAID, SAID[:-3] + "いった"},
      f"a caption the reader had read by half, beside one with nearly the same words that the finder missed: both stay ({len(got)})")

# ---- rule g on ground that is no one colour: letters neither the reader nor the finder read are not left standing by the cut


def on_ground(pg, make):
    """The page `pg` with its white paper replaced by `make(rows, columns)` (h x w x 3)"""
    lay, im, tl = pg
    h, w = im.shape[:2]
    white = im.min(axis=2) == 255
    im[white] = np.clip(make(np.arange(h)[:, None, None], np.arange(w)[None, :, None]) * np.ones((h, w, 3)), 0, 255).astype(np.uint8)[white]
    return lay, im, tl


for down in (0.12, 0.2, -0.2):
    for rows, signs, what in ((11, "", "three rows of letters"), (8, "――――", "four signs")):
        pg = on_ground(longer(rows, signs), lambda y, x: 255 - down * y if down > 0 else 90 - down * y)
        got, new, tm, bare = lines_of([((165, 100, 278, 700), SAID, "caption")], pg)
        b = new["blocks"][0]["bbox"]
        check(left(pg[1], tm) == 0 and b[3] <= 600, f"rule g: {what} nobody read, on paper that grows {'darker' if down > 0 else 'lighter'} downwards ({abs(down)} a row): "
              f"the box goes as far as they do ({left(pg[1], tm)} px, {b})")
pg = on_ground(longer(8, "――――"), lambda y, x: np.concatenate([150 + 70 * np.sin(y / 9 + x / 13), 170 + 60 * np.sin(y / 14 - x / 8), 160 + 70 * np.sin(x / 6 + y / 30)], axis=2))
got, new, tm, bare = lines_of([((165, 100, 278, 760), SAID, "caption")], pg)
b = new["blocks"][0]["bbox"]
check(b[3] == 760 and left(pg[1], tm) == 0, f"rule g: a caption written on a picture: no paper tells where it ends, the box stays ({b})")
pg = longer(8, ground=(90, 130, 80))
for y in range(434, 760, 9):   # (as many black lines as the caption has ink)
    pg[1][y:y + 2, 120:320] = 0
got, new, tm, bare = lines_of([((165, 100, 278, 760), SAID, "caption")], pg)
b = new["blocks"][0]["bbox"]
check(395 <= b[3] <= 430 and not (tm[430:] > 0).any(), f"rule g: black lines in the drawing under a caption on plain paper are not its letters ({b})")

# ---- the finder frames the whole balloon instead of its words (letters_box): the letters' own place is kept beside the box
from transapp.worker import typeset  # noqa: E402

EM = 30


def framed(rows, tall=False, paper=250, ink=20, more=None, src="zh-hant"):
    """A balloon with rows (tall: columns) of letters in its middle -> layout, picture, balloon map, the letters' box, the balloon's box, the text"""
    yy, xx = np.mgrid[0:H, 0:W]
    far = ((xx - 300) / 190) ** 2 + ((yy - 300) / 160) ** 2
    im = np.full((H, W, 3), 130, np.uint8)
    im[far <= 1.05] = ink          # (the outline)
    im[far <= 1] = paper
    n, m = max(rows), len(rows)
    w, h = (m, n) if tall else (n, m)
    x0, y0 = 300 - w * EM // 2, 300 - h * EM // 2
    for i, r in enumerate(rows):
        for k in range(r):
            x, y = (x0 + (m - 1 - i) * EM, y0 + k * EM) if tall else (x0 + k * EM, y0 + i * EM)
            im[y + 2:y + EM - 2, x + 2:x + EM - 2] = ink
            im[y + 9:y + EM - 9, x + 9:x + EM - 9] = paper
    if more:
        more(im)
    lay = {"page": "001", "w": W, "h": H, "src": src, "ocr": "paddle-en", "panels": [[0, 0, W, H]], "bubbles": [{"bbox": [110, 140, 491, 461], "score": 0.98}], "blocks": [], "units": []}
    return lay, im, (far <= 1.02).astype(np.uint8), (x0, y0, x0 + w * EM, y0 + h * EM), (112, 138, 460, 459), "字" * sum(rows)


def merged(pg, box, **kw):
    lay, im, bl, _own, _all, text = pg
    return M.merge_page(lay, [{"box": list(box), "text": kw.get("text", text), "kind": "bubble", "score": 1.0}], im, bl, None, dict(OPTS, src=lay["src"]))[0]["blocks"][0]


for what, pg in (("two rows", framed((8, 6))), ("one row", framed((6,))), ("two columns", framed((8, 5), tall=True)), ("white letters on black paper", framed((8, 6), paper=15, ink=240)),
                 ("a word of two letters", framed((2,)))):
    own, b = pg[3], merged(pg, pg[4])
    t, size = b.get("letters"), typeset.source_size([b], b["src"], "zh-hant")
    check(t is not None and all(abs(p - q) <= 9 for p, q in zip(t, own)) and b["bbox"] == list(pg[4]), f"a frame round the whole balloon, {what}: the letters' place is kept, the box stays ({t}, {own})")
    fits = merged(pg, (own[0] - 6, own[1] - 6, own[2] + 6, own[3] + 6))
    near = typeset.source_size([fits], fits["src"], "zh-hant")
    check("letters" not in fits and abs(size / near - 1) <= 0.15 and typeset.source_size([dict(b, letters=None)], b["src"], "zh-hant") > 1.5 * near,
          f"… {what}: the same letter size as with a box round the words ({size:.0f}, {near:.0f} px)")
b = merged(framed((8, 6)), (112, 138, 400, 459))
check(b.get("letters") is not None and b["letters"][2] <= 400, f"a frame that cuts the last letter off: measured on what it holds ({b.get('letters')})")
for what, more in (("a tone", lambda im: im[150:450:3, 150:450:3].__setitem__(slice(None), 60)),
                   ("a drawing that fills the balloon", lambda im: im[190:410, 190:410].__setitem__(slice(None), 90))):
    pg = framed((8, 6), more=more)
    b = merged(pg, pg[4])
    check("letters" not in b or b["letters"][2] - b["letters"][0] > 200, f"a balloon with {what}: no small letters are made up ({b.get('letters')})")
pg = framed((9,))
for k in range(6):   # (a line that runs on over the outline: its last letters stand on it or beyond)
    pg[1][287:313, 380 + 30 * k:406 + 30 * k] = 20
    pg[1][294:306, 387 + 30 * k:399 + 30 * k] = 250
pg[1][299:301, 360:560] = 20
b = merged(pg, (150, 280, 565, 320), text="字" * 13)
check("letters" not in b, f"a line that runs on over the balloon's outline: no size is made of the few letters inside ({b.get('letters')})")
pg = framed((8, 6))
new = M.merge_page(pg[0], [{"box": list(pg[4]), "text": pg[5], "kind": "bubble", "score": 1.0}], pg[1], None, None, dict(OPTS, src="zh-hant"))[0]["blocks"][0]
check("letters" not in new, "no balloon map: nothing is measured")
pg[0]["bubbles"] = []
check("letters" not in merged((pg[0], pg[1], pg[2] * 0) + pg[3:], pg[4]), "a text off balloons: nothing is measured")

check.done()
