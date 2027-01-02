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
# ---- what the app's own reader had read where the finds stand now stays in the layout (a third reading: translate.apply_piece_reading)
def read_there(finds, src="ja", texts=("ab", "cd"), third=None):   # -> {the finds' texts: the reader's}, over the page's caption (1) and balloon (2)
    lay, im, bl, tl = page()
    lay["src"] = src
    if third:   # (the caption in two blocks, its second half named first)
        lay["blocks"] = [blk(3, [62, 340, 140, 555], vertical=True, src=third)] + lay["blocks"]
        lay["blocks"][1]["bbox"] = [62, 125, 140, 335]
        lay["units"][0]["blocks"] = [1, 3]
    for b, t in zip([b for b in lay["blocks"] if b["id"] < 3], texts):
        b["src"] = t
    new, _tm, _n = M.merge_page(lay, [{"box": b, "text": t, "kind": "text", "score": 0.9} for b, t in finds], im, bl, tl, dict(OPTS, src=src, rtl=src == "ja"))
    at = {b["id"]: b for b in new["blocks"]}
    assert all(at[i].get("found") for g in new.get("reader_saw", []) for i in g["blocks"]) and new.get("reader_saw") != []
    return {" ".join(at[i]["src"] for i in g["blocks"]): g["src"] for g in new.get("reader_saw", [])}


CAPTION, BALLOON = [62, 125, 140, 555], [408, 398, 432, 472]
for finds, kw, want, why in (
        ([(CAPTION, "xy"), (BALLOON, "cz")], {}, {"xy": "ab", "cz": "cd"}, "the reader's text stays beside the find that replaces its block"),
        ([(CAPTION, "xy")], {}, {"xy": "ab"}, "... a block no find replaces is not named"), ([([300, 600, 340, 700], "xy")], {}, {}, "... nor a find where the reader had read nothing"),
        ([(CAPTION, "xy")], {"texts": ("…", "cd")}, {}, "... or no letters"),
        ([([408, 398, 432, 432], "xy"), ([408, 438, 432, 472], "vw")], {"texts": ("ab", "cdef"), "src": "ko"}, {"xy vw": "cdef"}, "two finds on one block: one text for both"),
        ([(CAPTION, "xyvw")], {"third": "ef"}, {"xyvw": "abef"}, "two blocks under one find: both, in reading order"),
        ([(CAPTION, "xyvw")], {"texts": ("", "cd"), "third": "ef"}, {}, "... one of them without a text: none"),
        *(([(CAPTION, "xy")], {"src": x}, {"xy": "ab"}, f"... {x}: kept") for x in ("ko", "zh-hans", "zh-hant")),
        *(([(CAPTION, "xy")], {"src": x}, {}, f"... {x}: not kept, spelled scripts do not use it") for x in ("en", "fr", "vi"))):
    got = read_there(finds, **kw)
    check(got == want, f"{why} ({got})")
lay, im, bl, tl = page()
lay["reader_saw"] = [{"blocks": [1], "src": "ab"}]
lay["blocks"][0]["found"] = True
new, _tm, _n = M.merge_page(lay, [{"box": CAPTION, "text": "xy", "kind": "text", "score": 0.9}], im, bl, tl, dict(OPTS, src="ja", rtl=True))
check("reader_saw" not in new and lay["reader_saw"], "a page merged a second time: the list of the run before goes out, and a find's own text is not the reader's")
SEEN = {"blocks": [blk(i, (0, 0, 9, 9), src=t) for i, t in ((1, "ab"), (2, "cd"), (3, "ef"), (4, "gh"))], "units": [{"blocks": [3, 1]}]}
check(M.reader_saw(SEEN, {1: [5], 2: [6]}, {5}, "") == [({6}, "cd")], "a piece whose text was put together with the reader's (rules c and h) has no third reading")
check(M.reader_saw(SEEN, {1: [5, 6], 2: [7], 3: [6, 8]}, set(), " ") == [({5, 6, 8}, "ef ab"), ({7}, "cd")], "blocks and finds in a chain stand together, in the reader's order")

# 🖼 the ground mark (worker/ground.py, art_text): only the merge's new pieces get one; a carried piece keeps the reader's
lay, im, bl, tl = page()
lay["units"][0]["ground"] = "art"
new, tm, n = M.merge_page(lay, [{"box": [300, 600, 340, 700], "text": "ドン", "kind": "sfx", "score": 0.9}], im, bl, tl, OPTS)
g = {tuple(u["blocks"]): u.get("ground") for u in new["units"]}
check(g == {(1,): "art", (2,): None, (3,): "plain"},
      f"🖼 the new piece is marked (white ground: plain), the carried one keeps its mark, the balloon has none ({g})")

# ---- drawn sounds in a row behind a balloon: a box that reaches far over the balloon is no word of it
def clapped(sound, others=([460, 360, 560, 440],), mark=None, kind="sfx", said=True):
    """A balloon of two rows on a drawing, the finder's boxes: its words, a sound, the same sound (once more in each) farther off. mark: more ink on the balloon."""
    im, tl, bl = np.full((H, W, 3), (160, 150, 120), np.uint8), np.zeros((H, W), np.int32), np.zeros((H, W), np.uint8)
    im[300:441, 200:401], bl[300:441, 200:401] = 255, 1
    for y in (330, 370):
        for x in range(225, 375, 30):
            im[y:y + 22, x:x + 22], tl[y:y + 22, x:x + 22] = 20, 1
    if mark:
        im[mark[1]:mark[3], mark[0]:mark[2]] = 20
    words = [222, 327, 378, 395]
    lay = {"page": "001", "w": W, "h": H, "src": "ko", "ocr": "", "panels": [[0, 0, W, H]], "bubbles": [{"bbox": [200, 300, 400, 440]}],
           "blocks": [blk(1, words, bubble=0, src="가나다라마바사아자차")], "units": [{"blocks": [1], "bubble": 0, "kind": "text", "bbox": [200, 300, 400, 440], "id": 1, "src": "가나다라마바사아자차", "vertical": False}]}
    fs = ([{"box": words, "text": "가나다라마\n바사아자차", "kind": "bubble", "score": 1.0}] if said else []) + [{"box": list(sound), "text": "뿅 뿅", "kind": kind, "score": 1.0}] + [{"box": list(b), "text": "뿅 뿅뿅", "kind": "sfx", "score": 1.0} for b in others]
    new, tm, _n = M.merge_page(lay, fs, im, bl, tl, dict(OPTS, src="ko", rtl=False))
    letters = {int(v) for v in np.unique(tm[tl > 0])}
    return [u["src"] for u in new["units"] if u["bubble"] == 0], [(b["kind"], b["bbox"]) for b in new["blocks"] if b["src"] == "뿅 뿅"], letters == {b["id"] for b in new["blocks"] if b["src"].startswith("가")}


SAYS = ["가나다라마\n바사아자차"]
NEAR, HID = [170, 360, 270, 440], [185, 360, 265, 430]   # 0.7 and 0.8 of them over the balloon; 0.3 and 0.2 beside it
got = clapped(NEAR)
check(M.balloon_at(NEAR, [{"bbox": [200, 300, 400, 440]}]) == 0 and got == (SAYS, [("sfx", [170, 360, 200, 440])], True),
      f"a sound's box mostly over a balloon that has its own words and nothing else there: a sound beside it, the sentence without it ({got})")
got = clapped(NEAR, others=())
check(len(got[0]) == 1 and "뿅" in got[0][0], f"... none of a row, the page has this sound nowhere else: left as it was ({got})")
check([M.said_once(t) for t in ("뿅 뿅뿅", "Clap CLAP!", "clapclap", "ha", "", "Bang boom")] == ["뿅", "clap", "clap", "ha", "", "bangboom"], "a sound word written several times over, once")
WIDE = [150, 350, 330, 470]
got = clapped(WIDE)
check(M.balloon_at(WIDE, [{"bbox": [200, 300, 400, 440]}]) is None and got == (SAYS, [("sfx", [150, 350, 200, 470])], True), f"... that only covers the text the reader had found there, too ({got})")
got = clapped(HID)
check(got == (SAYS, [], True), f"... of which next to nothing looks out: it stays as it is drawn ({got})")
got = clapped([330, 408, 420, 436], mark=(340, 412, 372, 434))
check(len(got[0]) == 1 and "뿅" in got[0][0], f"a sound written in the balloon under the words stays in it ({got})")
got = clapped(NEAR, said=False)
check(len(got[0]) == 1 and "뿅" in got[0][0], f"a balloon without other words keeps it ({got})")
got = clapped(NEAR, kind="bubble")
check(len(got[0]) == 1 and "뿅" in got[0][0], f"what the finder calls no sound is left as it was ({got})")


# ---- a balloon's last line whose box lies past the balloon (the finder's steps are wider than the lines stand apart)
def stepped(said, rows, step=40, down=False, past=None, aids=False, src="de", kind="bubble", gap=0, high=26, wide=(230, 370), bmap=True, deep=26):
    """A balloon (200, 300, 400, 440; down: its columns from right to left) with `rows` lines of ink 24 apart, on a drawing; the finder's boxes of `said`
    in steps of `step`, the last line's (a list: words side by side) `gap` farther on. past: ink under the balloon, as a cry there has; aids: columns half as wide beside them."""
    im, bl = np.full((H, W, 3), (160, 150, 120), np.uint8), np.zeros((H, W), np.uint8)
    im[300:441, 200:401], bl[300:441, 200:401] = 255, 1
    for r in range(rows):
        for x in range(232, 366, 20):
            im[318 + 24 * r:(330 if aids else 334) + 24 * r, x:x + 14] = 20
        if aids:
            im[333 + 24 * r:339 + 24 * r, 232:366] = 20
    if past:
        im[past[1]:past[3], past[0]:past[2]] = 20
    fs = []
    for n, words in enumerate(said):
        ws = words if isinstance(words, list) else [words]
        y, w = 313 + step * n + (gap if n == len(said) - 1 else 0), (wide[1] - wide[0]) / len(ws)
        fs += [{"box": [wide[0] + w * k, y, wide[0] + w * (k + 1) - 4, y + (high if n == len(said) - 1 else deep)], "text": t, "kind": kind if n == len(said) - 1 else "bubble", "score": 1.0} for k, t in enumerate(ws)]
    if down:   # (the page turned: rows become columns, the first one on the right)
        im, bl = im.transpose(1, 0, 2)[:, ::-1].copy(), bl.T[:, ::-1].copy()
        for f in fs:
            x0, y0, x1, y1 = f["box"]
            f["box"] = [H - y1, x0, H - y0, x1]
    h, w = bl.shape
    ys, xs = np.nonzero(bl)
    lay = {"page": "001", "w": w, "h": h, "src": src, "ocr": "", "panels": [[0, 0, w, h]], "blocks": [], "units": [],
           "bubbles": [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]}]}
    new, tm, _n = M.merge_page(lay, fs, im, bl if bmap else None, np.zeros_like(bl, np.int32), dict(OPTS, src=src, rtl=down))
    return [" ".join(u["src"].split()) for u in new["units"] if u["bubble"] == 0], [u["src"] for u in new["units"] if u["bubble"] is None], int(((tm > 0) & (bl == 0)).sum())


FOUR = ["Heute regnet", "es sehr, wir", "gehen lieber", "nach Hause."]
got = stepped(FOUR, 4)
check(got == (["Heute regnet es sehr, wir gehen lieber nach Hause."], [], 0), f"four lines of ink, the fourth box lies past the balloon: its last line, nothing beside it is marked as letters ({got})")
got = stepped(FOUR[:3] + [["nach", "Hause."]], 4)
check(got == (["Heute regnet es sehr, wir gehen lieber nach Hause."], [], 0), f"... boxed word by word: both words, in order ({got})")
got = stepped(["今日は雨", "だから", "もう家に", "帰ろうよ"], 4, down=True, src="ja")
check([t.replace(" ", "") for t in got[0]] == ["今日は雨だからもう家に帰ろうよ"] and got[1:] == ([], 0), f"... in columns: the last one on the left ({got})")
CRY = ["Komm her!", "Schnell!", "Lauf!", "Lauf!"]
got = stepped(CRY, 3, past=(240, 446, 360, 462))
check(got[:2] == (["Komm her! Schnell! Lauf!"], ["Lauf!"]), f"a cry said again under the balloon, a box for each line of ink in it: both stay ({got})")
got = stepped(CRY, 4, step=24)
check(got[:2] == (["Komm her! Schnell! Lauf! Lauf!"], []), f"a cry said twice in the balloon stays twice in it ({got})")
got = stepped(["今日は雨", "だから", "帰ろうよ", "帰ろうよ"], 3, down=True, src="ja", aids=True, past=(240, 446, 360, 462))
check(len(got[1]) == 1, f"reading aids beside the columns are no line left over: the cry stays beside it ({got})")
for what, kw in (("a sound", {"kind": "sfx"}), ("farther off than a line", {"gap": 24}), ("in letters twice as large", {"high": 56}), ("no map of the balloons", {"bmap": False})):
    got = stepped(FOUR, 4, **kw)
    check(len(got[1]) == 1, f"the same box, {what}: it stays beside the balloon ({got})")
got = stepped(["Heute regnet es sehr,\nwir gehen", "lieber", "nach", "Hause."], 4)
check(len(got[1]) == 1, f"a find of several lines in the balloon: its lines are not counted, all stays as it was ({got})")
got = stepped(["Heute regnet es sehr, wir", "gehen lieber nach Hause.", "Lauf schnell, lauf!"], 4, step=48, gap=24, high=50, deep=50, past=(240, 446, 360, 476))
check(len(got[0]) == 1 and len(got[1]) == 1, f"... also when the finder named no line breaks in them: a text of their size right under the balloon stays beside it ({got})")

def moved(down):   # (four lines of ink, three boxes on them, the fourth past the balloon) -> (that box, the last one in the balloon)
    im, bl = np.full((H, W, 3), (160, 150, 120), np.uint8), np.zeros((H, W), np.uint8)
    im[300:441, 200:401], bl[300:441, 200:401] = 255, 1
    for n in range(4):
        im[318 + 24 * n:333 + 24 * n, 240:360] = 0
    boxes = [[230, 313 + 32 * n, 370, 343 + 32 * n] for n in range(3)] + [[230, 411, 370, 441]]
    if down:
        im, bl = im.transpose(1, 0, 2)[:, ::-1].copy(), bl.T[:, ::-1].copy()
        boxes = [[H - 1 - b[3], b[0], H - 1 - b[1], b[2]] for b in boxes]
    fs = [{"box": [float(v) for v in b], "text": x, "kind": "bubble", "score": 1.0} for b, x in zip(boxes, ["今日は雨", "だから", "早くに", "帰ろうよ"])]
    return M.next_line({"src": "ja"}, fs, [0, 0, 0, None], im, bl).get(3, (0, None))[1], boxes[2]


got, last = moved(False)
check(bool(got) and got[3] <= last[3] + 0.5 and got[1] + got[3] > last[1] + last[3], f"the last line's box: no farther out than the balloon's own, its middle past the last one's ({got}, the last {last})")
got, last = moved(True)
check(bool(got) and got[0] >= last[0] - 0.5 and got[0] + got[2] < last[0] + last[2], f"... and a column's ({got}, the last {last})")

# a kept sound's box over half a sign: the sign's letters are the sign's, whichever the finder names first; a small sound in a text's large box stays the sound's
for name, sound, words in (("a sound's large box over half a sign", [120, 560, 330, 760], [250, 640, 460, 672]), ("a small sound in a text's large box", [250, 640, 300, 672], [120, 560, 330, 760])):
    fs = [{"box": sound, "text": "ドン", "kind": "sfx", "score": 0.9}, {"box": words, "text": "学校", "kind": "text", "score": 0.9}]
    for order in (fs, fs[::-1]):
        new, tm, n = M.merge_page(lay, order, im, bl, np.zeros_like(tl), OPTS)
        ids = {b["kind"]: b["id"] for b in new["blocks"] if b.get("extra") == "finder"}
        x0, y0, x1, y1 = small = min((sound, words), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        want = ids["text" if small is words else "sfx"]
        if small is words or order is fs:   # (the text first and larger: as before)
            check((tm[y0:y1, x0:x1] == want).all(), f"{name}, {'the sound' if order is fs else 'the text'} found first: the smaller one's place is its own")
        if small is words:
            check((tm[y0 - 8:y0, x0:sound[2]] == 0).all() and (tm[y0 - 40:y0 - 14, x0:sound[2]] == ids["sfx"]).all(), "... close round it nobody's (tall letters reach out of the box), farther off the sound's")
new, tm, n = M.merge_page(lay, [{"box": [408, 398, 432, 472], "text": "cd", "kind": "text", "score": 0.9}, {"box": [120, 560, 330, 760], "text": "ドン", "kind": "sfx", "score": 0.9},
                                {"box": [250, 640, 460, 680], "text": "学校\n学校", "kind": "text", "score": 0.9}], im, bl, tl, OPTS)
ids = {b["src"]: b["id"] for b in new["blocks"]}
check(sorted(ids.values()) == [1, 2, 3, 4] and (tm[640:680, 250:330] == ids["学校\n学校"]).all() and (tm[633:640, 250:330] == 0).all() and (tm[600:620, 250:330] == ids["ドン"]).all(),
      "a sign of two rows, another block replaced beside it: its own place too, the margin by the letters' size")
# ... a text in a balloon: the sound keeps what lies beside the balloon (it guards the drawing there)
new, tm, n = M.merge_page(lay, [{"box": [380, 380, 520, 600], "text": "ドン", "kind": "sfx", "score": 0.9}, {"box": [408, 398, 432, 472], "text": "cd", "kind": "text", "score": 0.9}], im, bl,
                          np.zeros_like(tl), OPTS)
ids = {b["src"]: b["id"] for b in new["blocks"]}
check((tm[398:472, 408:432] == ids["cd"]).all() and (tm[380:600, 380:520][bl[380:600, 380:520] == 0] == ids["ドン"]).all(), "a sound's box over a whole balloon: the balloon's text has its place, beside the balloon all is the sound's")
short = bl.copy()
short[468:] = np.where(short[468:] == bl[430, 420], 0, short[468:])   # (the balloon's map lacks the strip under its last row)
new, tm, n = M.merge_page(lay, [{"box": [380, 380, 520, 600], "text": "ドン", "kind": "sfx", "score": 0.9}, {"box": [408, 398, 432, 472], "text": "cd", "kind": "text", "score": 0.9}], im, short,
                          np.zeros_like(tl), OPTS)
ids = {b["src"]: b["id"] for b in new["blocks"]}
check(short[430, 420] > 0 and short[470, 420] == 0 and (tm[398:472, 408:432] == ids["cd"]).all() and (tm[474:600, 380:520] == ids["ドン"]).all(), "... whose map lacks a strip under the last row: the text's box is all its own (its letters' feet stayed)")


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
# (the reader read one text as two and laid two paper balloons in the balloon: one find over both, and the balloon has its place again)
halves = [{"bbox": [100, 100, 500, 300], "score": 0.96}, {"bbox": [100, 100, 280, 300], "score": 0.5, "paper": True}, {"bbox": [280, 100, 500, 300], "score": 0.5, "paper": True}]
cut = np.zeros((H, W), np.uint8)
cut[100:300, 100:280], cut[100:300, 280:500] = 2, 3
one, left, right = ({"box": b, "text": FIRST, "kind": "bubble", "score": 1.0} for b in ([150, 150, 450, 250], [120, 150, 260, 250], [300, 150, 480, 250]))
got = M.whole_again({"bubbles": halves}, [one], cut)
check((got == 1).sum() == 400 * 200 and not (got > 1).any() and (cut == 2).any(), "a balloon in two paper halves, one find over both: one again, the given map untouched")
check(M.balloon_at(one["box"], halves, got) == 0, "... and the find hangs on the balloon")
check(M.whole_again({"bubbles": halves}, [left, right], cut) is cut and M.whole_again({"bubbles": halves}, [one, left], cut) is cut, "... a find in one half alone: they stay two")
check(M.whole_again({"bubbles": halves}, [one], np.where(cut == 2, 1, cut)) is not None and (M.whole_again({"bubbles": halves}, [one], np.where(cut == 2, 1, cut)) == 3).any(), "... a balloon that still has its place takes nothing")
check(M.whole_again({"bubbles": halves}, [one], None) is None and M.whole_again({"bubbles": []}, [one], cut) is cut, "... no map, no balloons: as given")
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
# (a chain of three on thin bridges: three balloons, each with its own line; a find over two of them is one of the two)
bl = np.zeros((H, W), bool)
spots = (150, 120), (300, 330), (150, 540)
for k, (cx, cy) in enumerate(spots):
    bl |= ((xx - cx) / 105) ** 2 + ((yy - cy) / 72) ** 2 <= 1
    if k:
        (ax, ay), (dx, dy) = spots[k - 1], (cx - spots[k - 1][0], cy - spots[k - 1][1])
        t = ((xx - ax) * dx + (yy - ay) * dy) / (dx * dx + dy * dy)
        bl |= (abs((xx - ax) * dy - (yy - ay) * dx) / np.hypot(dx, dy) < 8) & (t > 0) & (t < 1)
im, finds = np.full((H, W, 3), 110, np.uint8), []
im[bl] = 250
for (cx, cy), text in zip(spots, ("걱정하지마성냥은", "손을꼭잡고열까지", "그래하지만언제야")):
    x0, y0 = cx - 48, cy - 24
    for i in range(4):
        for j in range(2):
            im[y0 + j * 24 + 3:y0 + j * 24 + 21, x0 + i * 24 + 3:x0 + i * 24 + 21] = 20
    finds.append({"box": [x0, y0, x0 + 96, y0 + 48], "text": text, "kind": "bubble", "score": 1.0})
ys, xs = np.nonzero(bl)
three = dict(lay, src="ko", blocks=[], units=[], bubbles=[lay["bubbles"][0], {"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}])
new_lay, bl2 = M.cut_joined(three, finds, im, bl.astype(np.uint8) * 2)
mine = [int(bl2[cy, cx]) - 1 for cx, cy in spots]
check(sorted(mine) == [1, 2, 3] and [sorted(new_lay["bubbles"][i]["chain"]) for i in mine] == [sorted(set(mine) - {i}) for i in mine] and bool(((bl2 > 0) == bl).all()),
      f"a chain of three: three balloons, each knows the others ({mine})")
for turn in (finds, finds[::-1]):
    new = M.merge_page(new_lay, turn, im, bl2, None, dict(OPTS, src="ko", rtl=False))[0]
    check([(u["src"], u["bubble"]) for u in new["units"]] == [(f["text"], i) for f, i in zip(finds, mine)], f"... each its own line in its own balloon ({[(u['src'], u['bubble']) for u in new['units']]})")
check(M.balloon_of_replaced([102, 96, 348, 354], [blk(1, finds[0]["box"], mine[0]), blk(2, finds[1]["box"], mine[1])], new_lay["bubbles"]) in mine[:2], "... a find over two of a chain is one of the two")
check(all(M.other_halves([dict(b, chain=wrong) for b in new_lay["bubbles"]], 1) == [] for wrong in ([7], [-1], ["0"], [True], [1], [])), "... numbers that say nothing: none")
# (the layout model saw two of the three and only specks of the first: the map of the second does not run over the bridge and the first one's words)
first = ((xx - 150) / 105) ** 2 + ((yy - 120) / 72) ** 2 <= 1
speck = (((xx - 200) / 40) ** 2 + ((yy - 172) / 12) ** 2 <= 1) | (((xx - 240) / 12) ** 2 + ((yy - 140) / 24) ** 2 <= 1)
seen = bl & ((yy > 250) | speck)
ys, xs = np.nonzero(seen)
two = dict(three, bubbles=[three["bubbles"][0], {"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}])
x0, y0, x1, y1 = finds[0]["box"]
for turn in (finds, finds[::-1]):
    new_lay, bl2 = M.cut_joined(two, turn, im, seen.astype(np.uint8) * 2)
    over = (bl2 > 0) & ~seen
    check(len(new_lay["bubbles"]) == 3 and not over[y0:y1, x0:x1].any() and (over & first).sum() < 40, f"two of a chain cut apart, the third seen in specks only: its place stays its own ({(over & first).sum()} px taken)")
reader = dict(two, blocks=[blk(1, finds[0]["box"], None)], units=[dict(blk(1, finds[0]["box"], None), blocks=[1])])
new_lay, bl2 = M.cut_joined(reader, finds[1:], im, seen.astype(np.uint8) * 2)
check(((bl2 > 0) & ~seen & first).sum() < 40, f"... also when only the reader has the third one's words ({((bl2 > 0) & ~seen & first).sum()} px taken)")
from transapp import projfile  # noqa: E402
stored = {"w": W, "h": H, "blocks": [], "units": [], "bubbles": [dict(b, bbox=[float(v) for v in b["bbox"]]) for b in new_lay["bubbles"]]}
projfile.LAYOUT(stored, "layout")   # (a project file with such a page can be opened again)
try:
    projfile.LAYOUT(dict(stored, bubbles=[dict(stored["bubbles"][1], chain="2")]), "layout")
    check(False, "a project file whose chain is no list of numbers: refused")
except projfile._Bad:
    check(True, "a project file whose chain is no list of numbers: refused")
# (the finder's box round one of two joined balloons' words is much too wide: its letters counted as half as large again, the two texts passed for
# the lines of one, and one balloon stayed empty. The size then comes from the rows of letters themselves: row_sizes)
from transapp.worker import detect  # noqa: E402


def row_size(im, mask, box, text, src):
    return M.row_sizes(im, mask, [(box, text)], src)[0]


def lines_of(rows, x, y, size, im):
    """Rows of block letters round x, the first one's top at y -> the box they take."""
    for j, n in enumerate(rows):
        x0 = int(x - n * size / 2)
        for i in range(n):
            im[y + j * size + 2:y + (j + 1) * size - 2, x0 + i * size + 2:x0 + (i + 1) * size - 2] = 20
    return [int(x - max(rows) * size / 2), y, int(x + max(rows) * size / 2), y + len(rows) * size]


def wide_box(gap, more, src="ko", size=22, second=(4, 5), shape=(112, 58, 100, 48, 60), text="걱정하지마\n성냥은있어서\n손을잡고"):
    """Two flat balloons, broadly grown together, the words `gap` px apart, the first one's box `more` px too wide on its right -> as `joined`."""
    im, rows = np.full((H, W, 3), 110, np.uint8), (5, 6, 4)
    ay = 150
    by = ay + len(rows) * size + gap
    mid = ((ay + len(rows) * size / 2), by + len(second) * size / 2)
    a, b, c, d, right = shape
    bl = (((xx - 190) / a) ** 2 + ((yy - mid[0]) / b) ** 2 <= 1) | (((xx - 190 - right) / c) ** 2 + ((yy - mid[1]) / d) ** 2 <= 1)
    im[bl] = 250
    one, two = lines_of(rows, 190, ay, size, im), lines_of(second, 190 + right, by, size, im)
    ys, xs = np.nonzero(bl)
    lay = {"page": "001", "w": W, "h": H, "src": src, "ocr": "x", "panels": [[0, 0, W, H]], "blocks": [], "units": [],
           "bubbles": [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}]}
    finds = [{"box": [one[0], one[1], one[2] + more, one[3]], "text": text, "kind": "bubble", "score": 1.0},
             {"box": two, "text": "문닫아봐\n춥단말이야", "kind": "bubble", "score": 1.0}]
    return lay, im, bl.astype(np.uint8), finds


for more in (0, 40, 90, 140):
    lay, im, bl, finds = wide_box(26, more)
    f = finds[0]
    size = row_size(im, bl == 1, f["box"], f["text"], "ko")
    plain = detect.block_size({"bbox": f["box"], "src": f["text"]}, None, "ko")
    check(size == plain if more == 0 else 17 <= size <= 22 and size <= plain, f"a box {more} px too wide: letters of {size:.1f} px (22 with their gaps; the box alone says {plain:.1f})")
    new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
    units = M.merge_page(new_lay, finds, im, bl2, None, dict(OPTS, src="ko", rtl=False))[0]["units"]
    check(len(new_lay["bubbles"]) == 2 and [u["blocks"].__len__() for u in units] == [1, 1] and len({u["bubble"] for u in units}) == 2, f"... two balloons, each its own words ({len(new_lay['bubbles'])}, {[u['src'] for u in units]})")
lay, im, bl, finds = wide_box(24, 90, shape=(105, 76, 95, 44, 70))   # (as close as on the real page)
plain = [detect.block_size({"bbox": f["box"], "src": f["text"]}, None, "ko") for f in finds]
check(detect.joined_lobes(bl == 1, [f["box"] for f in finds], plain, im) is None, "two balloons grown together closely, one box much too wide: by the boxes' sizes they are one")
new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
got = [(u["src"], u["bubble"]) for u in M.merge_page(new_lay, finds, im, bl2, None, dict(OPTS, src="ko", rtl=False))[0]["units"]]
check([t for t, _b in got] == [f["text"] for f in finds] and sorted(b for _t, b in got) == [0, 1] and bool(((bl2 > 0) == (bl > 0)).all()), f"... by the letters' own size two, each its own words, the whole map shared ({got})")
once = M.cut_joined(new_lay, finds, im, bl2)
check(once[0] is new_lay and once[1] is bl2, "... and cut once")
lay, im, bl, finds = wide_box(26, 90)
seen, real = [], M.row_sizes
M.row_sizes = lambda *a: seen.append(a) or real(*a)
M.cut_joined(lay, finds, im, bl)
M.row_sizes = real
check(not seen, "two balloons the boxes' sizes part already: the cut stays that one, the letters are not asked")
f = finds[0]
wide = detect.block_size({"bbox": f["box"], "src": f["text"]}, None, "ko")
for text, what in ((f["text"].replace("\n", " "), "its lines are not told"), (f["text"] + "\n그래", "more lines than rows of letters"), ("걱정하지마 걱정하지마 걱정\n성냥은있어서 성냥은있어서\n손을잡고 손을잡고 손을", "far more words than the rows hold")):
    check(row_size(im, bl == 1, f["box"], text, "ko") == detect.block_size({"bbox": f["box"], "src": text}, None, "ko"), f"a wide box, {what}: the size its box gives, as before")
check(row_size(np.full_like(im, 250), bl == 1, f["box"], f["text"], "ko") == wide and row_size(im, np.zeros_like(bl, bool), f["box"], f["text"], "ko") == wide, "... no ink, or none of it on the balloon: as before")
check(row_size(im, bl == 1, f["box"], "", "ko") > 0, "... no words: the box's short side, no fault")
check(row_size(im, bl == 1, [-30, -20, W + 40, H + 30], f["text"], "ko") > 0, "... a box past the page's edges: no fault")
im = np.full((H, W, 3), 250, np.uint8)   # (three columns of eight letters, the box a column and a half too wide)
for i in range(3):
    for j in range(8):
        im[100 + j * 22 + 2:100 + (j + 1) * 22 - 2, 200 + i * 22 + 2:200 + (i + 1) * 22 - 2] = 20
col, said = [200, 100, 300, 276], "しんぱいしないで\nマッチはもってい\nるからてをつない"
size, plain = row_size(im, np.ones((H, W), bool), col, said, "ja"), detect.block_size({"bbox": col, "src": said}, None, "ja")
check(17 <= size <= 22 < plain, f"vertical columns in a box too wide: letters of {size:.1f} px by the columns (22 with their gaps; the box alone says {plain:.1f})")
# (the finder's box misses the first of the three rows, and it wrote two lines: the rows it shows do not tell the size, the text beside it does)
def hollow(im):
    """Block letters as outlines: solid ones fill most of a close box, and the ground's colour would be theirs."""
    dark = im[:, :, 0] == 20
    im[np.logical_and.reduce([np.roll(dark, k, ax) for ax in (0, 1) for k in (-4, 4)]) & dark] = 250
    return im


def row_missed(gap, more):
    """wide_box, the first find without its first row."""
    lay, im, bl, finds = wide_box(gap, more, shape=(105, 76, 95, 44, 70))
    x0, y0, x1, y1 = finds[0]["box"]
    finds[0].update(box=[x0, y0 + 23, x1, y1], text="걱정하지마아아 성냥은있어서\n손을잡고요")
    return lay, hollow(im), bl, finds


lay, im, bl, finds = row_missed(17, 140)
texts, plain = [(f["box"], f["text"]) for f in finds], [detect.block_size({"bbox": f["box"], "src": f["text"]}, None, "ko") for f in finds]
size = M.row_sizes(im, bl == 1, texts, "ko")
check(row_size(im, bl == 1, *texts[0], "ko") == plain[0] and size == [plain[1]] * 2 and size[0] <= 22 < plain[0],
      f"a row of letters outside the box: alone the size its box gives ({plain[0]:.1f}), beside a text with rows as high that one's ({size[0]:.1f}; 22 with their gaps)")
check(M.row_sizes(im, bl == 1, texts[::-1], "ko") == size[::-1], "... whichever comes first")
check(detect.joined_lobes(bl == 1, [f["box"] for f in finds], plain, im) is None, "... by the boxes' sizes the two balloons are one")
new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
got = [(u["src"], u["bubble"]) for u in M.merge_page(new_lay, finds, im, bl2, None, dict(OPTS, src="ko", rtl=False))[0]["units"]]
check([t for t, _b in got] == [f["text"] for f in finds] and sorted(b for _t, b in got) == [0, 1], f"... with it two, each its own words ({got})")
big, (x0, y0, x1, y1) = im.copy(), finds[1]["box"]   # (the words beside it in letters half as large again: another lettering)
big[y0:y1, x0:x1] = 250
hollow(big)
at = lines_of((3, 2), (x0 + x1) // 2, y0, 33, big)
hollow(big)
other = [texts[0], (at, "문닫아\n춥다")]
check(M.row_sizes(big, bl == 1, other, "ko") == [plain[0], detect.block_size({"bbox": at, "src": other[1][1]}, None, "ko")], "... rows of another height tell nothing about it: the size its box gives")
check(M.row_sizes(im, bl == 1, [], "ko") == [], "... no texts, no sizes")
lay, im, bl, finds = row_missed(18, 180)
texts = [(f["box"], f["text"]) for f in finds]
parts = detect.joined_lobes(bl == 1, [b for b, _t in texts], M.row_sizes(im, bl == 1, texts, "ko"), im)
check(parts is not None and len(parts[0]) == 2, "a box that reaches far out of the balloon: its letters' size parts the two")
new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
check(new_lay is lay and bl2 is bl and M.balloon_at(finds[0]["box"], lay["bubbles"], bl) == 0, "... but alone it would stand in neither of them: they stay one, no text loses its balloon")
lay, im, bl, finds = wide_box(4, 90, second=(6, 5))   # (the lines of ONE text in a balloon that is a little narrower in the middle)
bl = np.where(((xx - 215) / 150) ** 2 + ((yy - 205) / 115) ** 2 <= 1, 1, 0).astype(np.uint8)
one = M.cut_joined(dict(lay, bubbles=[{"bbox": [65, 90, 366, 321], "score": 0.9}]), finds, im, bl)
check(len(one[0]["bubbles"]) == 1 and one[1] is bl, "one balloon with one text the finder gave as two, the first box too wide: it stays one")
# (one find over two balloons grown together, a blank line in its text; the same without two balloons, without the blank line)
def paragraphs(shape, tops, text):
    im = np.full((H, W, 3), 110, np.uint8)
    im[shape] = 250
    for y, n in tops:
        for i in range(n):
            im[y:y + 16, 150 + i * 20:150 + i * 20 + 15] = 20
    ys, xs = np.nonzero(shape)
    box = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    lay = {"page": "001", "w": W, "h": H, "src": "en", "panels": [[0, 0, W, H]], "blocks": [], "units": [], "bubbles": [{"bbox": box, "score": 0.9}]}
    return lay, [{"box": [140, tops[0][0] - 8, 320, tops[-1][0] + 24], "text": text, "kind": "bubble", "score": 1.0}], im, shape.astype(np.uint8)


both = (((xx - 225) / 130) ** 2 + ((yy - 200) / 62) ** 2 <= 1) | (((xx - 235) / 130) ** 2 + ((yy - 318) / 66) ** 2 <= 1)
rows = [(172, 7), (198, 8), (294, 8), (320, 7)]
TWO = "Come in now!\nIt is raining!\n\nThe kettle is\nboiling over!"
opts = dict(OPTS, src="en", rtl=False)
lay, finds, im, bl = paragraphs(both, rows, TWO)
got = M.part_finds(lay, finds, im, bl)
check([f["text"] for f in got] == TWO.split("\n\n") and got[0]["box"][3] < 230 < 280 < got[1]["box"][1] and len(finds) == 1, f"one find over two joined balloons, a blank line in it: two finds ({[(f['text'][:8], f['box']) for f in got]})")
new_lay, bl2 = M.cut_joined(lay, got, im, bl)
new = M.merge_page(new_lay, got, im, bl2, None, opts)[0]
check([u["src"] for u in new["units"]] == TWO.split("\n\n") and len({u["bubble"] for u in new["units"]}) == 2, f"... two lines, each in its own balloon ({[(u['src'], u['bubble']) for u in new['units']]})")
ONE = TWO.replace("\n\n", "\n")
got = M.part_finds(lay, [dict(finds[0], text=ONE)], im, bl)
check([f["text"] for f in got] == TWO.split("\n\n") and got[0]["box"][3] < 230 < 280 < got[1]["box"][1] and not any("part" in f for f in got), "... no blank line: the wide gap between its rows tells, the neck beside it")
for what, text in (("its lines are not told", ONE.replace("\n", " ")), ("more lines than rows", ONE + "\nNow!"), ("fewer, none ends at the gap", "Come in\n" + ONE[8:].replace("\n", " "))):
    check(M.part_finds(lay, [dict(finds[0], text=text)], im, bl)[0]["text"] == text, f"... {what}: one find")
got = M.part_finds(lay, [dict(finds[0], text=ONE.replace("\n", " ", 1))], im, bl)
check([f["text"] for f in got] == ["Come in now! It is raining!", "The kettle is\nboiling over!"], f"... fewer, one ends at the gap: two finds ({[f['text'] for f in got]})")
lay, finds, im, bl = paragraphs(((xx - 230) / 150) ** 2 + ((yy - 255) / 140) ** 2 <= 1, rows, TWO)
check(M.part_finds(lay, finds, im, bl) is finds, "two paragraphs in one balloon: one find")
one = [dict(finds[0], text=ONE)]
check(M.part_finds(lay, one, im, bl) is one, "... without a blank line, a wide gap in it: one find")
lay, finds, im, bl = paragraphs(both, [(178, 7), (207, 8), (236, 8), (265, 8), (294, 8), (323, 7)], "Mind the pan!\nIt is\nstill too hot\nand there is\nno cloth\nhere.")
check(M.part_finds(lay, finds, im, bl) is finds, "one text that runs on through the neck: one find")
check(M.part_finds(lay, finds, im, None) is finds and M.part_finds(dict(lay, bubbles=[]), finds, im, bl) is finds, "... no balloons, no map: the finds as they are")
# (no blank line, no gap as wide as a row: the ONE gap that is clearly wider than the text's others, and the outline has its neck there)
rows = [(191, 7), (212, 8), (242, 8), (263, 7), (284, 6)]
close = (((xx - 225) / 130) ** 2 + ((yy - 196) / 40) ** 2 <= 1) | (((xx - 235) / 130) ** 2 + ((yy - 276) / 46) ** 2 <= 1)
FIVE = "Come in now!\nIt is raining!\nThe kettle is\nboiling over\non the stove!"
lay, finds, im, bl = paragraphs(close, rows, FIVE)
got = M.part_finds(lay, finds, im, bl)
check([f["text"] for f in got] == ["\n".join(FIVE.split("\n")[:2]), "\n".join(FIVE.split("\n")[2:])] and got[0]["box"][3] < 235 < got[1]["box"][1], f"the widest gap of a find's own rows, a neck of the outline there: two finds ({[(f['text'][:8], f['box']) for f in got]})")
new_lay, bl2 = M.cut_joined(lay, got, im, bl)
new = M.merge_page(new_lay, got, im, bl2, None, opts)[0]
check(len({u["bubble"] for u in new["units"]}) == 2 and [u["src"] for u in new["units"]] == [f["text"] for f in got], f"... each its own words in its own balloon ({[(u['src'][:8], u['bubble']) for u in new['units']]})")
less = [dict(finds[0], text="Come in now! It is raining!\nThe kettle is boiling over on the stove!")]
got = M.part_finds(lay, less, im, bl)
check([f["text"] for f in got] == less[0]["text"].split("\n"), f"... the finder wrote fewer lines than are drawn: parted where a line ends at the gap ({[f['text'][:12] for f in got]})")
for what, text in (("no line of it ends there", "Come in\nnow! It is raining! The kettle is boiling over on the stove!"), ("one line", FIVE.replace("\n", " "))):
    check(len(M.part_finds(lay, [dict(finds[0], text=text)], im, bl)) == 1, f"... {what}: one find")
lay, finds, im, bl = paragraphs(((xx - 230) / 150) ** 2 + ((yy - 240) / 90) ** 2 <= 1, rows, FIVE)
check(M.part_finds(lay, finds, im, bl) is finds, "... the same rows in one balloon: one find")
lay, finds, im, bl = paragraphs(close, [(y, n) for y, n in zip((184, 205, 226, 247, 268), (7, 8, 8, 7, 6))], FIVE)
check(M.part_finds(lay, finds, im, bl) is finds, "... rows as far apart as each other, across the neck: one find")
# (the reader saw two of three joined balloons, so the page came here with one of the two halves holding two: it is looked at again)
lay, finds, im, bl = paragraphs(both, [(172, 7), (198, 8), (294, 8), (320, 7)], "x")
third = ((xx - 235) / 60) ** 2 + ((yy - 440) / 40) ** 2 <= 1
third |= (abs(xx - 235) < 6) & (yy > 370) & (yy < 410)
bl = bl | third
im[third] = 250
for i in range(4):
    im[432:448, 199 + i * 20:199 + i * 20 + 15] = 20
texts = [("Come in now!\nIt is raining!", [148, 170, 312, 216]), ("The kettle is\nboiling over!", [148, 292, 312, 338]), ("Oh no!", [197, 430, 277, 450])]
finds = [{"box": b, "text": t, "kind": "bubble", "score": 1.0} for t, b in texts]
top = (yy < 258) & (bl > 0)
half = np.where(top, 1, np.where(bl > 0, 2, 0)).astype(np.uint8)
pair = [{"bbox": [90, 138, 366, 258], "score": 0.9, "pair": 1}, {"bbox": [105, 258, 366, 481], "score": 0.9, "pair": 0}]
lay = dict(lay, bubbles=pair)
new_lay, bl2 = M.cut_joined(lay, finds, im, half)
new = M.merge_page(new_lay, finds, im, bl2, None, opts)[0]
check([u["src"] for u in new["units"]] == [t for t, _b in texts] and len({u["bubble"] for u in new["units"]}) == 3, f"a half of two joined balloons that holds two texts: a balloon each ({[(u['src'][:8], u['bubble']) for u in new['units']]})")
check([sorted(M.other_halves(new_lay["bubbles"], i)) for i in range(3)] == [[1, 2], [0, 2], [0, 1]], f"... and all three know each other ({[(b.get('pair'), b.get('chain')) for b in new_lay['bubbles']]})")
check([b.get("pair") for b in pair] == [1, 0] and not any("chain" in b for b in pair) and set(np.unique(half)) == {0, 1, 2}, "... the given layout and map untouched")
again = M.cut_joined(new_lay, finds, im, bl2)
check(again[0] is new_lay and again[1] is bl2, "... and not cut a second time")
over = [finds[0], {"box": [148, 292, 312, 450], "text": texts[1][0] + "\n" + texts[2][0], "kind": "bubble", "score": 1.0}]
got = M.part_finds(lay, over, im, half)
check([f["text"] for f in got] == [t for t, _b in texts], f"... one find over two balloons in such a half: a find each ({[f['text'][:8] for f in got]})")
# (one find over a drawn sound and the balloon under it; and the rows of a balloon the layout does not know, found one by one)
def written(shape, rows, ground=110):
    im = np.full((H, W, 3), ground, np.uint8)
    im[shape] = 250
    for x, y, n in rows:
        for i in range(n):
            if i % 6 != 5:
                im[y:y + 20, x + i * 10:x + i * 10 + 7] = 20
    return im


def aslant(at, rx=133, ry=58, power=2.8):
    """Flat balloons grown together broadly, each a little to the right of the one above, two rows of words in each."""
    shape = np.zeros((H, W), bool)
    for cx, cy in at:
        shape |= np.abs((xx - cx) / rx) ** power + np.abs((yy - cy) / ry) ** power <= 1
    im = written(shape, [(cx - 6 * n, cy + dy, n) for cx, cy in at for dy, n in ((-26, 11), (6, 13))])
    ys, xs = np.nonzero(shape)
    lay = {"page": "001", "w": W, "h": H, "src": "en", "panels": [[0, 0, W, H]], "blocks": [], "units": [],
           "bubbles": [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}]}
    finds = [{"box": [cx - 80, cy - 28, cx + 82, cy + 28], "text": SAID3[i], "kind": "bubble", "score": 1.0} for i, (cx, cy) in enumerate(at)]
    return lay, finds, im, shape.astype(np.uint8)


# (three balloons set aslant in one outline: whichever neck was looked at, one side of it was two balloons, hollow, no balloon's shape: no cut at all,
# and one text ran down through all three. Seen on a drawn page on 12-29; two alone, or three on thin bridges, were parted)
SAID3 = ["We leave\nat sunrise.", "The bridge\nis open.", "And bring\nthe lantern.", "Then come\nback home."]
AT = [(150, 100), (225, 191), (300, 282), (375, 373), (450, 464)]   # (even steps: the deepest notch on the left is one neck's, that on the right the other's)
for n, at, how in ((2, AT, {}), (3, AT, {"rx": 125, "ry": 52}), (3, AT, {"rx": 125, "ry": 52, "power": 2}), (4, AT, {"rx": 125, "ry": 52}),
                   (3, [(150, 100), (240, 205), (352, 303)], {"rx": 140}), (3, [(300, 100), (188, 191), (263, 282)], {"rx": 125, "ry": 52, "power": 2})):
    lay, finds, im, bl = aslant(at[:n], **how)
    new_lay, bl2 = M.cut_joined(lay, finds, im, bl)
    new = M.merge_page(new_lay, finds, im, bl2, None, opts)[0]
    check([u["src"] for u in new["units"]] == SAID3[:n] and len({u["bubble"] for u in new["units"]}) == n and bool(((bl2 > 0) == (bl > 0)).all()), f"{n} balloons aslant in one outline: each its own words, the whole map shared ({[(u['src'], u['bubble']) for u in new['units']]})")
    one = [{"box": [min(f["box"][0] for f in finds), finds[0]["box"][1], max(f["box"][2] for f in finds), finds[-1]["box"][3]], "text": "\n".join(SAID3[:n]), "kind": "bubble", "score": 1.0}]
    got = M.part_finds(lay, one, im, bl)
    check([f["text"] for f in got] == SAID3[:n] and all(detect._inside(f["box"], g["box"]) > 0.95 for f, g in zip(got, finds)), f"... one single find over all of them, no blank line: {n} finds ({[f['text'] for f in got]})")
bow = (((xx - 300) / 250) ** 2 + ((yy - 300) / 230) ** 2 <= 1) & ~(((xx - 420) / 240) ** 2 + ((yy - 300) / 120) ** 2 <= 1)
im = written(bow, [(200, 130, 16), (80, 290, 9), (200, 440, 16)])
lay = {"page": "001", "w": W, "h": H, "src": "en", "panels": [[0, 0, W, H]], "blocks": [], "units": [], "bubbles": [{"bbox": [50, 70, 551, 531], "score": 0.9}]}
finds = [{"box": b, "text": t, "kind": "bubble", "score": 1.0} for b, t in (([198, 126, 362, 154], "Over the hill,"), ([78, 286, 172, 314], "round it,"), ([198, 436, 362, 464], "and home again."))]
same = M.cut_joined(lay, finds, im, bow.astype(np.uint8))
check(same[0] is lay, "three texts in one hollow shape without a neck (a caption that bends round a head): it stays one")
for left, right, r in ((250, 320, 50), (270, 350, 70), (290, 320, 70)):
    bitten = (((xx - 300) / 200) ** 2 + ((yy - 300) / 230) ** 2 <= 1) & ((xx - 100) ** 2 + (yy - left) ** 2 > r * r) & ((xx - 500) ** 2 + (yy - right) ** 2 > r * r)
    im = written(bitten, [(260, y + dy, 8) for y in (170, 285, 400) for dy in (0, 32)])
    lay = {"page": "001", "w": W, "h": H, "src": "en", "panels": [[0, 0, W, H]], "blocks": [], "units": [], "bubbles": [{"bbox": [100, 70, 501, 531], "score": 0.9}]}
    finds = [{"box": [258, y - 2, 340, y + 54], "text": t, "kind": "bubble", "score": 1.0} for y, t in zip((170, 285, 400), SAID3)]
    same = M.cut_joined(lay, finds, im, bitten.astype(np.uint8))
    check(same[0] is lay, f"one balloon behind two heads, a round bite on each side ({left}, {right}, {r}), three paragraphs: it stays one")



# (the finder counts its rows evenly from the first to the last: with a wide gap between two joined balloons a box of it lies across the joint. And texts
# it gave one by one, near each other, with two flat notches between them. Seen on drawn pages on 12-31: one balloon stayed empty)
ROWS7 = ["Bring bread.", "Not today, no", "Come home!", "It is late now", "The oven is", "still warm and", "smells good."]


def grown_two(shape, rows, many, evenly=True):
    """Words `rows` [(middle, top)] on `shape`; one find for each `many` rows, its box counted evenly over all of them or drawn close."""
    said = [(x - 5 * len(w), y, len(w)) for (x, y), w in zip(rows, ROWS7)]
    im, finds, k = written(shape, said), [], 0
    top, high = rows[0][1] - 4, (rows[-1][1] - rows[0][1] + 28) / len(rows)
    for n in many:
        mine = said[k:k + n]
        y0, y1 = (top + k * high, top + (k + n) * high) if evenly else (mine[0][1] - 4, mine[-1][1] + 24)
        finds.append({"box": [min(r[0] for r in mine) - 4.0, y0, max(r[0] + 10 * r[2] for r in mine) + 4.0, y1], "text": "\n".join(ROWS7[k:k + n]), "kind": "bubble", "score": 1.0})
        k += n
    ys, xs = np.nonzero(shape)
    lay = {"page": "001", "w": W, "h": H, "src": "en", "panels": [[0, 0, W, H]], "blocks": [], "units": [],
           "bubbles": [{"bbox": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], "score": 0.9}]}
    return lay, finds, im, shape.astype(np.uint8)


def oval(cx, cy, rx, ry):
    return ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2 <= 1


def stands(lay, finds, im, bl):
    """-> (the finds as they are cut by, the words of each balloon)."""
    put = M.on_rows(lay, finds, im, bl)
    new_lay, bl2 = M.cut_joined(lay, M.part_finds(lay, put, im, bl), im, bl)
    units = M.merge_page(new_lay, put, im, bl2, None, opts)[0]["units"]
    return put, sorted((u["bubble"], u["src"].replace("\n", " ")) for u in units)


for above, joint in ((2, 60), (2, 68), (4, 60)):
    many = 7 if above == 2 else 6
    ys = [100 + 25 * i for i in range(above)]
    ys += [ys[-1] + joint + 25 * i for i in range(many - above)]
    rows = [(230 if i < above else 260, y) for i, y in enumerate(ys)]
    a, b, c, d = ys[0] - 26, ys[above - 1] + 20 + 0.32 * joint, ys[above] - 0.32 * joint, ys[-1] + 46
    shape = oval(230, (a + b) / 2, 120, (b - a) / 2) | oval(260, (c + d) / 2, 130, (d - c) / 2)
    lay, finds, im, bl = grown_two(shape, rows, [1] * many)
    check(len(M.cut_joined(lay, finds, im, bl)[0]["bubbles"]) == 1, f"{above} rows and {many - above} in two joined balloons {joint} apart, a find for each row, counted evenly: by its boxes one balloon")
    put, got = stands(lay, finds, im, bl)
    check(got == [(0, " ".join(ROWS7[:above])), (1, " ".join(ROWS7[above:many]))], f"... the boxes on their own rows: each balloon its own words ({got})")
    on = [(f["box"][1] < y + 4 and y + 16 < f["box"][3], f["box"][3] - f["box"][1] < 30) for f, (_x, y) in zip(put, rows)]
    check(all(p and q for p, q in on) and [f["text"] for f in put] == [f["text"] for f in finds] and finds[0]["box"][1] == ys[0] - 4, "... each box round its row, no word changed, the given finds untouched")
    less = [dict(f) for f in finds[:-2]] + [dict(finds[-1], text=" ".join(ROWS7[many - 2:many]))]
    check(M.on_rows(lay, less, im, bl) is less, "... fewer lines than rows are drawn: nobody can tell which is whose, the finds as they are")
    drawn = [dict(f, kind="sfx") if i == 1 else f for i, f in enumerate(finds)]
    check(M.on_rows(lay, drawn, im, bl) is drawn, "... a drawn sound among them: the same")
    check(M.on_rows(lay, finds, im, None) is finds and M.on_rows(lay, finds[:1], im, bl) is not None and M.on_rows(dict(lay, bubbles=[]), finds, im, bl) is finds, "... no map, one find, no balloon: no fault")
# (its rows counted too close together: a box one row too high, and the balloon was cut beside the joint, through the lower one's sentence. Seen on a
# drawn page on 01-02)
for above, many, joint, close in ((1, 7, 52, 0.75), (2, 4, 52, 0.7), (1, 5, 68, 0.7)):
    ys = [100 + 25 * i for i in range(above)]
    ys += [ys[-1] + joint + 25 * i for i in range(many - above)]
    a, b, c, d = ys[0] - 30, ys[above - 1] + 20 + 0.36 * joint, ys[above] - 0.36 * joint, ys[-1] + 50
    shape = oval(230, (a + b) / 2, 120, (b - a) / 2) | oval(260, (c + d) / 2, 125, (d - c) / 2)
    lay, finds, im, bl = grown_two(shape, [(230 if i < above else 260, y) for i, y in enumerate(ys)], [1] * many)
    top, own = finds[0]["box"][1], [dict(f, box=[f["box"][0], y - 4.0, f["box"][2], y + 24.0]) for f, y in zip(finds, ys)]
    finds = [dict(f, box=[f["box"][0], top + close * (f["box"][1] - top), f["box"][2], top + close * (f["box"][3] - top)]) for f in finds]
    cut, at = M.cut_joined(lay, finds, im, bl)
    check(len(cut["bubbles"]) == 2 and M.balloon_at(finds[above]["box"], cut["bubbles"], at) == 0, f"{above} row(s) and {many - above} in two joined balloons, counted too close: by its boxes two, the lower one's first row in the upper one")
    put, got = stands(lay, finds, im, bl)
    check(got == [(0, " ".join(ROWS7[:above])), (1, " ".join(ROWS7[above:many]))], f"... the boxes on their own rows: each balloon its own words ({got})")
    check(M.on_rows(lay, own, im, bl) is own, "... boxes that stand right: the cut is the same, none is moved")
one = oval(245, 200, 170, 150)
rows = [(245, y) for y in (100, 125, 150, 200, 225, 250, 275)]
for what, shape in (("one balloon", one), ("one balloon behind a head", one & ~oval(75, 185, 50, 40))):
    for many in ([1] * 7, [3, 4]):
        lay, finds, im, bl = grown_two(shape, rows, many)
        put, got = stands(lay, finds, im, bl)
        check(put is finds and {b for b, _t in got} == {0}, f"{what}, a wide gap between its rows, {len(many)} finds: it stays one, no box moved")
flat = [((200, 120), (225, 156), (250, 192))]
for at in flat:
    shape = oval(*at[0], 105, 24) | oval(*at[1], 105, 24) | oval(*at[2], 105, 24)
    lay, finds, im, bl = grown_two(shape, [(x, y - 10) for x, y in at], [1] * 3, evenly=False)
    put, got = stands(lay, finds, im, bl)
    check(got == [(i, ROWS7[i]) for i in range(3)], f"three flat balloons close together, two shallow notches at each joint, a find each: three ({got})")
    kept, detect.LOBE_FINDS = detect.LOBE_FINDS, ()
    few = len(M.cut_joined(lay, M.part_finds(lay, finds, im, bl), im, bl)[0]["bubbles"])
    detect.LOBE_FINDS = kept
    check(few < 3, f"... by the rules for the reader's own texts alone they are not ({few})")
block = lambda cx, cy, rx, ry: (abs(xx - cx) / rx) ** 6 + (abs(yy - cy) / ry) ** 6 <= 1
far = [(oval(230, 130, 130, 56) | block(x, 195, rx, 32), [(230, 100), (230, 125), (230, 150), (x, 193)], [3, 1]) for x, rx in ((250, 52), (262, 60))]
near = [(oval(170, 138, 88, 62) | oval(170 + dx, 178 + dy, 88, 62), [(170, 110), (170, 135), (170, 160)] + [(170 + dx, y + dy) for y in (142, 167, 192)], [3, 3]) for dx, dy in ((95, 40), (80, 43))]
for what, both in (("the lower one hardly wider than its neck, the texts well apart", far), ("texts close together, a narrow neck between deep notches", near)):
    for shape, rows, many in both:
        lay, finds, im, bl = grown_two(shape, rows, many, evenly=False)
        put, got = stands(lay, finds, im, bl)
        check(got == [(0, " ".join(ROWS7[:3])), (1, " ".join(ROWS7[3:sum(many)]))], f"two joined balloons, {what}: two ({got})")
for one, y0 in ((block(240, 182, 110, 78), 157), (block(240, 182, 110, 78), 182), (oval(240, 182, 120, 85), 182)):
    left, right = np.flatnonzero(one[y0])[[0, -1]]
    lay, finds, im, bl = grown_two(one & ~oval(left, y0, 20, 16) & ~oval(right, y0, 20, 16), [(240, y) for y in (134, 159, 184, 209)], [1] * 4, evenly=False)
    put, got = stands(lay, finds, im, bl)
    check({b for b, _t in got} == {0}, f"one balloon with a bite on either side between two of its rows, a find for each row: it stays one ({got})")
for (rx, ry), (x, y, rx2) in (((105, 30), (240, 156, 70)), ((110, 34), (225, 160, 65))):
    both, rows = oval(200, 120, rx, ry) | oval(x, y, rx2, ry), [(200, 110), (x, y - 10)]
    lay, finds, im, bl = grown_two(both, rows, [1] * 2, evenly=False)
    put, got = stands(lay, finds, im, bl)
    check(got == [(0, ROWS7[0]), (1, ROWS7[1])], f"a small balloon deep in a wide one, nearly as full as one balloon, a find each: two ({got})")
    whole = oval((200 + x) / 2, (120 + y) / 2, rx + 30, ry + 32)
    for what, shape in (("one oval round the same words", whole), ("... with a head before it", whole & ~oval((200 + x) / 2 - rx - 20, (120 + y) / 2, 40, 26))):
        lay, finds, im, bl = grown_two(shape, rows, [1] * 2, evenly=False)
        put, got = stands(lay, finds, im, bl)
        check({b for b, _t in got} == {0}, f"{what}: it stays one ({got})")


# (two joined balloons that the reader told apart, and the finder gave one box with the words of both: all of them stood in one, the other stayed empty)
def both_in_one(text, reads, cut=(3, 4), slips=None):
    """Seven rows in two joined balloons, each half with a text of the reader's (`reads`), one find `text` over both."""
    ys = [100, 125, 150, 210, 235, 260, 285]
    rows = [(230 if i < 3 else 260, y) for i, y in enumerate(ys)]
    shape = oval(230, 131, 120, 57) | oval(260, 262, 130, 70)
    lay, finds, im, bl = grown_two(shape, rows, cut, evenly=False)
    lay2, bl2 = M.cut_joined(lay, finds, im, bl)
    assert len(lay2["bubbles"]) == 2
    b0, b1 = finds[0]["box"], finds[1]["box"]
    blocks = [dict(id=i, kind="bubble", bubble=i, bbox=list(b), src=r, order=i, vertical=False) for i, (b, r) in enumerate(zip((b0, b1), reads))]
    one = {"box": [min(b0[0], b1[0]) - 6, b0[1] - 4, max(b0[2], b1[2]) + 6, b1[3] + 4], "text": text, "kind": "bubble", "score": 1.0}
    return dict(lay2, blocks=blocks), one, im, bl2, (b0, b1)


up, low = " ".join(ROWS7[:3]), " ".join(ROWS7[3:])
for what, text, reads in (("read well", f"{up} {low}", (up, low)), ("in the finder's lines", "\n".join(ROWS7), (up, low)), ("the lower one first", f"{low} {up}", (up, low)),
                          ("with slips", f"{up} {low}", ("Bring bnead. Not tolay, no Come hone", "lt is lale now The ovon is still warn and smells g00d")),
                          ("a row of each missed", "\n".join(ROWS7), ("Bring bread. Not today, no", "The oven is still warm and smells good."))):
    lay, one, im, bl, (b0, b1) = both_in_one(text, reads)
    check(len({u["bubble"] for u in M.merge_page(lay, [one], im, bl, None, opts)[0]["units"]}) == 1, f"one find over two joined balloons, {what}: as it was given all its words stand in one")
    got = M.one_each(lay, [one], im, bl)
    units = M.merge_page(lay, got, im, bl, None, opts)[0]["units"]
    check(sorted((u["bubble"], u["src"].replace("\n", " ")) for u in units) == [(0, up), (1, low)], f"... parted by what was read in each: each balloon its own ({[g['text'][:9] for g in got]})")
    check(all(detect._iou(g["box"], b0 if g["text"].startswith("Bring") else b1) > 0.75 for g in got) and one["text"] == text, "... each on the place of its letters, the given find untouched")
for what, text, reads in (("nothing of it was read", f"{up} {low}", ("Quite other words here", "and nothing like it at all")), ("the words of one alone", up, (up, low)),
                          ("a word of the other's by chance", f"{up} {low}", (f"{up} {low}", "now"))):
    lay, one, im, bl, _b = both_in_one(text, reads)
    given = [one]
    check(M.one_each(lay, given, im, bl) is given, f"one find over two joined balloons, {what}: as it is")
lay, one, im, bl, (b0, b1) = both_in_one(f"{up} {low}", (up, low))
for what, given, on in (("the other balloon has its own find", [one, {"box": list(b1), "text": low, "kind": "bubble", "score": 1.0}], lay), ("a drawn sound", [dict(one, kind="sfx")], lay),
                        ("no words", [dict(one, text="")], lay), ("the reader read only one of them", [one], dict(lay, blocks=lay["blocks"][:1])),
                        ("the other is a drawing", [one], dict(lay, bubbles=[lay["bubbles"][0], dict(lay["bubbles"][1], drawn=True)]))):
    check(M.one_each(on, given, im, bl) is given, f"... {what}: as it is")
check(M.one_each(lay, given, im, None) is given, "... no map: no fault")
as_read = lambda text, reads, spaced=False: M.parted_text(text, [M.letters_of(r) for r in reads], spaced, [len(r) for r in reads])
check(as_read("パンがやけましたかごをもっていってね", ("かごをもっていってね", "パンがやけました")) == ["かごをもっていってね", "パンがやけました"], "words without blanks: parted between two letters, each reading's part in the readings' order")
check(as_read("面包烤好了快把篮子拿来", ("面包烤好", "把篮子拿来")) == ["面包烤好了", "快把篮子拿来"], "letters that nobody read go by the room in each balloon")
check(as_read("パンがやけたってかごをもって", ("パンがやけ", "かごをもって"))[1][0] not in M.NO_START, "... never before a letter that no word begins with")
check(as_read("パンがやけたよ。\nんっ、いいにおい！", ("パンがやけたよ", "んっいいにおい")) == ["パンがやけたよ。", "んっ、いいにおい！"], "... only where the sentence before is over")
check(as_read(" ".join(ROWS7), (ROWS7[0] + ROWS7[1], ROWS7[2] + ROWS7[3], "".join(ROWS7[4:])), True) == [" ".join(ROWS7[:2]), " ".join(ROWS7[2:4]), " ".join(ROWS7[4:])], "three balloons: three parts")
check(as_read("Bread", ("Bread", "Bread"), True) is None and as_read("", ("Bread", "now"), True) is None, "one word is never parted")


egg = ((xx - 260) / 170) ** 2 + ((yy - 330) / 60) ** 2 <= 1
im = written(egg, [(170, 300, 18), (150, 334, 22)])
im[190:240, 180:330:12] = (240, 200, 60)   # (the drawn sound over it)
bl = egg.astype(np.uint8)
lay = {"page": "001", "w": W, "h": H, "src": "fr", "panels": [[80, 170, 460, 520]], "blocks": [], "units": [], "bubbles": [{"bbox": [90, 270, 431, 391], "score": 0.7}]}
SAID = "Ned! It is a cold day, get a cap and scarf."
finds = [{"box": [84, 172, 500, 440], "text": "Krring !!\n" + SAID, "kind": "bubble", "score": 1.0}]
got = M.parted_outside(lay, finds, im, bl)
check([(f["text"], f["kind"]) for f in got] == [("Krring !!", "sfx"), (SAID, "bubble")] and got[0]["box"][3] <= 270 and got[0]["box"][2] <= 460 and M.balloon_at(got[1]["box"], lay["bubbles"], bl) == 0,
      f"a sound over a balloon in one find: two finds, the balloon's words in it ({[(f['text'], f['kind'], [round(v) for v in f['box']]) for f in got]})")
new = M.merge_page(lay, got, im, bl, None, opts)[0]
check([(u["src"], u["bubble"]) for u in new["units"]] == [("Krring !!", None), (SAID, 0)], f"... two lines ({[(u['src'], u['bubble']) for u in new['units']]})")
low = [dict(finds[0], box=[84, 262, 500, 470], text=SAID + "\nHe turned round and went away.")]
got = M.parted_outside(lay, low, im, bl)
check([(f["text"], f["kind"]) for f in got] == [(SAID, "bubble"), ("He turned round and went away.", "bubble")] and got[1]["box"][1] > 385, "... words under the balloon the same, a sentence stays text")
for what, one in (("its own words on two lines", dict(finds[0], text=SAID.replace("day, ", "day,\n"))), ("words on one line", dict(finds[0], text="Krring !! " + SAID)),
                  ("no room above it for the words", dict(finds[0], box=[84, 262, 500, 395]))):
    f = [one]
    check(M.parted_outside(lay, f, im, bl) is f, f"a find larger than its balloon, {what}: as it was")
f = finds + [{"box": [150, 296, 370, 360], "text": SAID, "kind": "bubble", "score": 1.0}]
check(M.parted_outside(lay, f, im, bl) is f and M.parted_outside(lay, finds, im, None) is finds and M.parted_outside(dict(lay, bubbles=[]), finds, im, bl) is finds, "... the balloon has a find of its own, no map, no balloons: as it was")
# (the same picture on another day: one box again, but only the balloon's words in it, on one line. What the app's own reader read there tells the two apart)
READ = [blk(1, [150, 296, 370, 360], 0, src="Ned! lt is a cold day, get a cap and scarf."), blk(2, [178, 188, 334, 242], None, src="Krring!!")]
both = [84, 172, 500, 440]


def parted(lay, finds, im=im, bl=bl):
    """The finds as the finder's step parts them, and the page's lines from them."""
    got = M.parted_outside(lay, M.sound_beside(lay, finds, im, bl), im, bl)
    return got, [(u["kind"], u["bubble"], u["src"], u["bbox"]) for u in M.merge_page(lay, got, im, bl, None, opts)[0]["units"]]


def as_it_should(us, sound="Krring !!", said=SAID):
    """One line in the balloon with its words, one sound over it that keeps off the balloon's words."""
    return sorted((k, b, M.letters_of(t)) for k, b, t, _bx in us if b is None) == [("sfx", None, M.letters_of(sound))] and \
        [M.letters_of(t) for _k, b, t, _bx in us if b == 0] == [M.letters_of(said)] and all(bx[3] <= 296 for _k, b, _t, bx in us if b is None)


for reader, blocks in (("read well", READ), ("the sound misread", [READ[0], dict(READ[1], src="Kmhy!!")]), ("the sound seen, not read", [READ[0], dict(READ[1], src="")]), ("the sound a sound", [READ[0], dict(READ[1], kind="sfx")])):
    for form, text in (("two lines", "Krring !!\n" + SAID), ("one line", "Krring !! " + SAID), ("the sound twice", "Krring !! Krring !! " + SAID), ("the sound last", SAID + " Krring !!"),
                       ("a new line inside the balloon's words", "Krring !! " + SAID.replace("day, ", "day,\n")), ("the balloon's words alone", SAID), ("the sound alone", "Krring !!")):
        alone = form == "the balloon's words alone"
        for box in (both, [140, 180, 380, 366]):
            got, us = parted(dict(lay, blocks=[dict(b) for b in blocks]), [dict(finds[0], box=box, text=text)])
            want = "Krring!!" if not alone else blocks[1]["src"]
            if alone and blocks[1]["src"] == "":
                ok = [(b, t) for _k, b, t, _bx in us if t] == [(0, SAID)]
            else:
                ok = as_it_should(us, want * (2 if "twice" in form else 1), SAID if form != "the sound alone" else READ[0]["src"])
            check(ok, f"one find over a sound and a balloon, {form}, the reader: {reader}: the balloon's words in it, the sound beside it ({us})")
for form, text in (("one line", "Krring !! " + SAID), ("two lines", "Krring !!\n" + SAID), ("the sound last", SAID + " Krring !!")):
    got, us = parted(dict(lay, blocks=[dict(READ[0])]), [dict(finds[0], text=text)])
    check(as_it_should(us) and all(80 <= bx[0] and bx[2] <= 460 for _k, b, _t, bx in us if b is None), f"... the reader never saw the sound, {form}: it stands over the balloon, inside the panel ({us})")


def sound_lent(src, words, sound, text):   # -> [the texts of the app's own reader that stay, as a third reading], the sound's line
    blocks = [dict(READ[0], src=words), dict(READ[1], src=sound, kind="sfx")]
    one = dict(lay, src=src, blocks=blocks)
    new = M.merge_page(one, M.parted_outside(one, M.sound_beside(one, [dict(finds[0], text=text)], im, bl), im, bl), im, bl, None, dict(opts, src=src, sfx=True))[0]
    return [g["src"] for g in new.get("reader_saw", [])], [u["src"] for u in new["units"] if u["bubble"] is None]


for src, words, sound in (("ko", "오늘은 정말 추우니까 모자와 장갑을 챙겨 가거라", "덜킥덜킥"), ("zh-hans", "今天外面非常冷你要记得带上帽子和手套再出门", "轰陸")):
    got = sound_lent(src, words, sound, words)
    check(got == ([words], [sound]), f"... {src}, the finder left the sound out, its line has the reader's own text: that text is no second witness against the copy ({got})")
    got = sound_lent(src, words, sound, sound + "\n" + words)
    check(sorted(got[0]) == sorted([words, sound]) and got[1] == [sound], f"... {src}, the finder named the sound itself: both readings stay ({got})")
more = bl.copy()
more[600:700, 100:300] = 7
got, us = parted(dict(lay, blocks=[dict(b) for b in READ]), [dict(finds[0], text="Krring !! " + SAID)], bl=more)
check(as_it_should(us), f"... a map with a number that no balloon has: the same ({us})")
said_twice = [dict(finds[0], text="Krring !! " + SAID), {"box": [150, 296, 370, 360], "text": SAID, "kind": "bubble", "score": 1.0}]
got, us = parted(dict(lay, blocks=[dict(b) for b in READ]), said_twice)
check(as_it_should(us), f"... the balloon's words in a find of their own, too: once in the balloon, the sound beside it ({us})")
here = dict(lay, blocks=[dict(b) for b in READ])
row = {"box": [84, 180, 560, 330], "text": "Krring !! Krring !! Krring !! Krring !!", "kind": "sfx", "score": 1.0}
two_eggs = bl.copy()
two_eggs[420:520, 100:420] = 2
for what, lay2, f, map2 in (("a row of sounds that runs on behind a balloon with its own find", here, [row, said_twice[1]], bl),
                            ("a find that lies in the balloon", here, [said_twice[1]], bl),
                            ("words like neither reading, as many as both have", here, [dict(finds[0], text="Bom dia! Hoje faz sol, vamos juntos passear no jardim.")], bl),
                            ("words the reader missed in the balloon", dict(lay, blocks=[dict(READ[0], src="Ned! It is a cold")]), [dict(finds[0], box=[84, 262, 500, 440], text=SAID)], bl),
                            ("two balloons in one find", dict(here, bubbles=[lay["bubbles"][0], {"bbox": [100, 420, 420, 520], "score": 0.9}]), [dict(finds[0], box=[84, 172, 500, 530])], two_eggs),
                            ("no block of the reader's", lay, finds, bl), ("no map", here, finds, None), ("no balloons", dict(here, bubbles=[]), finds, bl), ("no words", here, [dict(finds[0], text=" !? ")], bl),
                            ("the reader's balloon is not on the map", here, finds, bl * 0)):
    check(M.sound_beside(lay2, f, im, map2) is f, f"{what}: as it was")
upper, lower = bl * (yy < 328), bl * (yy >= 328)
TWO = [blk(1, [166, 296, 350, 324], 0, src="Ned! It is a cold day,"), blk(2, [146, 330, 374, 358], 0, src="get a cap and scarf.")]
for what, half, blocks in (("upper", upper, [TWO[0], dict(TWO[1], bubble=None)]), ("lower", lower, [dict(TWO[0], bubble=None), TWO[1]])):
    f = [dict(finds[0], box=[146, 296, 374, 358], text=SAID.replace("day, ", "day,\n"))]
    check(M.sound_beside(dict(lay, blocks=blocks), f, im, half) is f, f"the map holds only the {what} half of a balloon, the other words are a block of their own: its paper runs on, it stays one")
    check(M.same_paper(im, half == 1, blocks[1 if what == "upper" else 0]["bbox"]) and not M.same_paper(im, half == 1, READ[1]["bbox"]), "... the paper runs on into those words, not into the sound over the balloon")
white = im.copy()
white[190:300, 200:230] = np.median(im[bl == 1], axis=0)   # a white letter of the sound reaches into the balloon
check(0.1 < 30 * 52 / (156 * 54) < 0.35 and M.same_paper(white, bl == 1, READ[1]["bbox"]) and not M.same_paper(white, bl == 1, READ[1]["bbox"], "sfx"), "a sound's white letter touches the balloon's paper: a part of its box only")
for kind, text in (("sfx", "Krring !! " + SAID), ("sfx", SAID), ("text", "Krring !! " + SAID)):
    f = [dict(finds[0], text=text)]
    got = M.sound_beside(dict(lay, blocks=[dict(READ[0]), dict(READ[1], kind=kind)]), f, white, bl)
    check([(x["kind"], M.letters_of(x["text"])) for x in got] == [("bubble", M.letters_of(SAID)), ("sfx", M.letters_of("Krring"))] if kind == "sfx" else got is f,
          f"... the reader calls it {kind}: {'the sound is parted off' if kind == 'sfx' else 'it stays one, it may be the same balloon'} ({[(x['kind'], x['text']) for x in got]})")
grain = im.copy()
grain[325:331] = 90   # a line across the balloon, as on a wooden board: its paper does not run on evenly
for what, half, mine in (("upper", upper, 0), ("lower", lower, 1)):
    f = [dict(finds[0], box=[146, 296, 374, 358], text=SAID.replace("day, ", "day,\n"))]
    blocks = [dict(b, bubble=0 if i == mine else None) for i, b in enumerate(TWO)]
    check(not M.same_paper(grain, half == 1, blocks[1 - mine]["bbox"]) and M.sound_beside(dict(lay, blocks=blocks), f, grain, half) is f, f"... a line across it, the map holds the {what} half: words on the same colour, it stays one")
wide = im.copy()
wide[180:300, 150:370] = np.median(im[bl == 1], axis=0)   # other words over the balloon, on paper that runs on into it
f = [dict(finds[0], text="He turned round and went away.\n" + SAID)]
got, us = parted(dict(lay, blocks=[dict(READ[0])]), f, im=wide)
check(M.same_paper(wide, bl == 1, [84, 172, 460, 269]) and M.sound_beside(dict(lay, blocks=[dict(READ[0])]), f, wide, bl) is f, "the reader never saw the words over the balloon, their line tells where they stand: parted_outside parts them")
check([(b, t) for _k, b, t, _bx in us] == [(None, "He turned round and went away."), (0, SAID)], f"... the balloon's words in it, the others over it ({us})")
AME, DON = "あしたはきっと晴れるから一緒に行こうね。", "ポコリン"
for form, text in (("one line", DON + AME), ("two lines", DON + "\n" + AME), ("the balloon's words alone", AME), ("the sound alone", DON)):
    got, us = parted(dict(lay, src="ja", blocks=[dict(READ[0], src=AME.replace("緒", "諸")), dict(READ[1], src=DON)]), [dict(finds[0], text=text)])
    check(as_it_should(us, DON, AME if "sound" not in form else AME.replace("緒", "諸")), f"... Japanese, no blanks, {form}: the same ({us})")
for t, inn, out, spaced, want in (("Zzip! Wait for me", "waitforme", "zzip", True, ("Wait for me", "Zzip!", "")), ("Wait for me Zzip !!", "waitforme", "", True, ("Wait for me", "", "Zzip !!")),
                                  ("Wait far me", "waitforme", "zzip", True, ("Wait far me", "", "")), ("Zzip !", "waitforme", "zzip", True, ("", "Zzip !", "")),
                                  ("Hum hum", "waitforme", "zzip", True, None), ("", "waitforme", "zzip", True, None), ("?!", "waitforme", "zzip", True, None)):
    check(M.whose_words(t, inn, out, spaced) == want, f"whose words: {t!r}: {M.whose_words(t, inn, out, spaced)}")
HARE, HAO = "あしたはきっと晴れるね", "明天一定是晴天吧。"   # (no blanks between the words, and the reader missed the balloon's first or last letter: it stays in the balloon)
for t, inn, out, want in (("ドン" + HARE, HARE[1:], "ドン", (HARE, "ドン", "")), ("ドン" + HARE, HARE[:-1], "ドン", (HARE, "ドン", "")), (HARE + "ドン", HARE[:-1], "ドン", (HARE, "", "ドン")),
                          (HARE, HARE[1:], "ポコリン", (HARE, "", "")), (HAO + "哗啦哗啦", HAO[:-2], "哗啦哗啦", (HAO, "", "哗啦哗啦")), (HAO, HAO[1:-1], "哗啦", (HAO, "", "")),
                          ("ザーッ" + HARE, HARE, "サキ", (HARE, "ザーッ", "")), ("ザーッ\n" + HARE, HARE, "サキキキキキ", (HARE, "ザーッ", "")),   # (a misread sound: beside it, as before)
                          ("ゴトンゴトン" + HARE, HARE, "ゴトンゴ", (HARE, "ゴトンゴトン", "")), (HARE + "ゴトンゴトン", HARE, "ンゴトン", (HARE, "", "ゴトンゴトン")), ("ゴトーん" + HARE, HARE, "ゴトーン", (HARE, "ゴトーん", "")), ("ガタンガタン" + HARE, HARE, "ガン", (HARE, "ガタンガタン", "")),   # (the sound goes on, or ends in the other kana)
                          ("ドスン" + HARE, HARE, "ドス", (HARE, "ドスン", "")), ("ゴロゴロゴロゴロピカ" + HARE, HARE, "ゴロゴロゴロゴロヒナ", (HARE, "ゴロゴロゴロゴロピカ", ""))):   # (the reader missed the sound's own end, or misread it)
    check(M.whose_words(t, inn, out, False) == want, f"whose words, no blanks, the reader read {inn!r} and {out!r}: {t!r}: {M.whose_words(t, inn, out, False)}")
check(M.whose_words("쿵 내일은 꼭 맑을 거야", "내일은꼭맑을거야", "쿠구궁", True) == ("내일은 꼭 맑을 거야", "쿵", ""), "... with blanks a short word that nobody read is a word of its own: the sound's")
cut_off = (((xx - 270) / 180) ** 2 + ((yy - 190) / 90) ** 2 <= 1) & (yy >= 170)
ROWS = ["When the old boat is dry", "I will take you for a nice", "trip. And not on the road"]
im = written(cut_off, [(150, 176, 24), (150, 204, 24), (150, 232, 24)])
im[:166] = 250   # (the page's white over the panel's edge)
im[166:170] = 0
lay = dict(lay, src="en", bubbles=[], panels=[[80, 170, 460, 520]])
finds = [{"box": [146, 172 + 28 * i, 394, 200 + 28 * i], "text": t, "kind": "bubble", "score": 1.0} for i, t in enumerate(ROWS)]
none = np.zeros((H, W), np.uint8)
got = M.joined_rows(lay, finds, im, none)
check([f["text"] for f in got] == ["\n".join(ROWS)] and got[0]["box"] == [146, 172, 394, 256], f"three rows of a balloon the layout does not know: one find ({[(f['text'], f['box']) for f in got]})")
wall = written(yy >= 170, [(150, 176, 24), (150, 204, 24), (150, 232, 24)])
check(M.joined_rows(lay, finds, wall, none) is finds, "... on a white wall: as they were")
apart = [dict(finds[0]), dict(finds[1], box=[146, 228, 394, 256])]
check(M.joined_rows(lay, apart, im, none) is apart, "... well apart: as they were")
sound = [finds[0], dict(finds[1], kind="sfx")]
check(M.joined_rows(lay, sound, im, none) is sound, "... a sound: never")
pair = (((xx - 270) / 150) ** 2 + ((yy - 200) / 34) ** 2 <= 1) | (((xx - 270) / 150) ** 2 + ((yy - 262) / 34) ** 2 <= 1)
im = written(pair, [(180, 190, 18), (180, 252, 18)])
f = [{"box": [176, 182, 364, 224], "text": "Hm. That was quick!", "kind": "bubble", "score": 1.0}, {"box": [176, 228, 364, 280], "text": "Ah, the tea is hot!", "kind": "bubble", "score": 1.0}]
check(M.joined_rows(lay, f, im, none) is f, "... two balloons that touch: as they were")
# (the layout model drew one balloon round others, which have taken its place on the map: a line in it stands on the one under its words)
bubbles = [{"bbox": [100, 100, 500, 500], "score": 0.9}, {"bbox": [120, 120, 300, 220], "score": 0.5, "paper": True}, {"bbox": [250, 300, 480, 420], "score": 0.5, "paper": True}]
taken = np.zeros((H, W), np.uint8)
taken[100:500, 100:104] = 1
taken[120:220, 120:300], taken[300:420, 250:480] = 2, 3
check([M.balloon_at(b, bubbles, taken) for b in ([130, 130, 290, 210], [260, 310, 470, 410], [130, 430, 240, 480])] == [1, 2, 0], "a balloon whose place others took: its lines go to those, one on open ground stays with it")
check(M.balloon_at([130, 130, 290, 210], [bubbles[0], dict(bubbles[1], drawn=True)], taken) == 0 and M.balloon_at([130, 130, 290, 210], bubbles[:1], taken) == 0, "... never to a drawing, nor to a number the layout does not have")
# (two joined balloons below another one: the box of the upper one of the two reaches up over that balloon, its place does not)
three = [{"bbox": [100, 100, 500, 330], "score": 0.9, "pair": 2}, {"bbox": [110, 100, 310, 200], "score": 0.9}, {"bbox": [250, 330, 480, 420], "score": 0.9, "pair": 0}]
lies = np.zeros((H, W), np.uint8)
lies[100:200, 110:310], lies[230:330, 200:500], lies[330:420, 250:480] = 2, 1, 3
check([M.balloon_at(b, three, lies) for b in ([120, 110, 300, 190], [210, 240, 480, 320], [260, 340, 470, 410])] == [1, 0, 2], "a balloon beside two joined ones keeps its words, also inside the box of one of them")
check(M.balloon_at([120, 110, 300, 190], [three[0], dict(three[1], drawn=True), three[2]], lies) == 0, "... never to a drawing")
lay, im, bl, finds = joined(FIRST, SECOND)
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

# ---- rule h: a sign at a slant, three lines the reader read, the finder only the first of them (made-up words): its upright box lies on the others too
LINES = ["Our Valley News", "HARBOUR FAIR OPENS AGAIN", "SUNDAY"]
SIGN = " ".join(LINES)
EN = dict(OPTS, src="en", rtl=False)


def sign(words=SIGN, box=(100, 200, 340, 330), kind="text", more=()):
    """A slanted sign: three bands of letters rising to the right; the text mask has all three."""
    im, tl = np.full((H, W, 3), 255, np.uint8), np.zeros((H, W), np.int32)
    for k, (y, h) in enumerate(((250, 24), (285, 14), (308, 14))):
        for x in range(110, 330, 14):
            y0 = y - (x - 110) // 4
            tl[y0:y0 + h, x:x + 9] = 1
    im[tl > 0] = 0
    lay = {"page": "001", "w": W, "h": H, "src": "en", "ocr": "paddle-en", "panels": [[0, 0, W, H]], "bubbles": [],
           "blocks": [blk(1, box, kind=kind, src=words)] + [blk(i, b, src=t) for i, (b, t) in enumerate(more, 2)], "units": []}
    return lay, im, tl


TITLE = (105, 195, 335, 278)
new, tm, bare = merged([(TITLE, LINES[0], "sign")], sign(), EN)
check([b["src"] for b in new["blocks"]] == [SIGN] and new["blocks"][0]["bbox"] == [100, 200 - 5, 340, 330] and bare == [0],
      f"rule h: the find read one line of three: its piece has the words of all, on all of their place ({[(b['src'], b['bbox']) for b in new['blocks']]})")
check([u["src"] for u in new["units"]] == [SIGN], "… one line of the page")
new, tm, bare = merged([(TITLE, LINES[0], "sign")], sign("0ur Va1ley Newss HARBOUR FAIR OPENS AGAIN SUNDAY"), EN)
check([b["src"] for b in new["blocks"]] == [SIGN], f"rule h: the reader has the finder's line with three faults: that line stays as the finder read it ({[b['src'] for b in new['blocks']]})")
for own, words, want in (("Our Valley News", SIGN, SIGN), ("HARBOUR FAIR OPENS AGAIN", "Our Valley News HARB0UR FAlR 0PENS AGAIN SUNDAY", SIGN), ("SUNDAY", "Our Valley News HARBOUR FAIR OPENS AGAIN 5UNDAYY", SIGN),
                         ("駅前の花屋さん", "駅前の化屋さん朝八時から営業", "駅前の花屋さん朝八時から営業"), ("OPEN SUNDAY", "OPEN from nine to five SUNDAY", "OPEN from nine to five SUNDAY"),
                         ("RING", "SPRING FAIR RING", "SPRING FAIR RING"), ("Fresh bread", SIGN, SIGN), ("OUR FAIR", "0UR FAIR\nOPENS AGAIN", "OUR FAIR OPENS AGAIN")):
    check(M.with_own(own, words) == want, f"rule h: its own reading in the reader's ({M.with_own(own, words)!r})")
for what, finds, page_of in (
        ("the find has read it all, some letters otherwise", [(TITLE, "Our Valley Newt HARB0UR FAIR OPEN AGAIN SUNDAY", "sign")], sign()),
        ("other words than the reader's", [(TITLE, "Fresh bread", "sign")], sign()),
        ("only a short word more in the reader's", [(TITLE, LINES[0], "sign")], sign(LINES[0] + " NOW")),
        ("a sound", [(TITLE, LINES[0], "sfx")], sign())):
    new, tm, bare = merged(finds, page_of, EN)
    check([b["src"] for b in new["blocks"]] == [finds[0][1]], f"rule h: {what}: the finder's words stay ({[b['src'] for b in new['blocks']]})")
new, tm, bare = merged([(TITLE, LINES[0], "sign"), ((105, 270, 335, 330), "HARBOUR FAIR", "sign")], sign(), EN)
check(sorted(b["src"] for b in new["blocks"]) == sorted([LINES[0], "HARBOUR FAIR"]), "rule h: two finds on it: they stay two, as the finder has them")
new, tm, bare = merged([((100, 195, 560, 330), LINES[0], "sign")], sign(more=(((380, 200, 560, 330), "FISH AND CHIPS"),)), EN)
check([b["src"] for b in new["blocks"]] == [LINES[0]], "rule h: a find over two of the reader's texts: neither one's words alone")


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
