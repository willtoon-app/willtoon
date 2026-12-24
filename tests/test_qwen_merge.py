# SPDX-License-Identifier: AGPL-3.0-only
"""🔍 transapp/worker/qwen_merge.py, the text finder's merge: the overlap test (QF 0.3), no finds = the page unchanged, a find over
empty art = a new block with its box in the text mask, a find over an app block replaces it and takes its glyph pixels; rule a
(a wide find takes the balloon of the app blocks it replaces; its fill stays inside that balloon), rule b (stacked vertical
pieces of one caption join into one block on the app's box and glyph pixels), rule c (a caption's columns are one line: a find
beside its caption, two finds on one caption, a caption the reader has a block a column), rule d (a find put beside its
letters goes back to its caption) and the net (a piece's box covers the
letters it takes over). Synthetic pages; no model, no GPU.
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
check(M.balloon_of_replaced([600, 700, 900, 1100], [blk(9, [802, 885, 842, 1009], bubble=0)], bubbles) is None,
      "rule a: too small a share in the balloon, no balloon")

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

check.done()
