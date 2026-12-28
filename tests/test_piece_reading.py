# SPDX-License-Identifier: AGPL-3.0-only
"""The text finder's pieces copied by the translator model (the request of the as-is copying test):
the decode child's "pieces" ask (the numbered page + a close-up per piece, null for an empty box, refusal of bad numbers),
the request (images, labels, instructions), the answer's parse, the halves rule, and what the copy replaces (single- vs
multi-block unit, empty, echo, missing; later stages keep it). Made-up pages and text only; no model, no network.
Usage: <python> tests/test_piece_reading.py"""
import base64
import io
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, page_png, tmp_root  # noqa: E402
from transapp import pageimport, translate  # noqa: E402
from PIL import Image  # noqa: E402

check = Check()
d = tmp_root("piece_reading_")
pp = os.path.join(d, "page.png")
with open(pp, "wb") as f:
    f.write(page_png(1600, 2400))


def make(path, ask):
    return pageimport.page_pictures(path, ask, os.path.join(d, "decode"), 64, log=lambda m: None)


def img(b):
    return Image.open(io.BytesIO(b))


# ---- the decode child's "pieces" ask
boxes = [[100, 100, 300, 900], [1000, 200, 1400, 400], [5, 5, 5, 5], [700, 2380, 760, 2399]]
pics = make(pp, {"pieces": boxes, "w": 1600, "h": 2400})
check(len(pics) == 1 + len(boxes), f"pieces: the page + one close-up per box ({len(pics)})")
check(all(p is None or p[:3] == b"\xff\xd8\xff" for p in pics), "pieces: JPEG files")
page = img(pics[0])
check(page.size == (1024, 1536), f"pieces: the page at long side 1536 ({page.size})")
check(pics[3] is None and pics[1] is not None and pics[4] is not None, "pieces: an empty box gets no close-up (null)")
c1, c2 = img(pics[1]), img(pics[2])
# box 1: 200 x 800 + 10 px around = 220 x 820 -> long side 640 (k = 0.78)
check(c1.size == (round(220 * 640 / 820), 640), f"pieces: close-up = box + 10 px, long side at most 640 ({c1.size})")
# box 2: 400 x 200 + margin = 420 x 220 -> k = min(3, 640/420)
check(c2.size == (640, round(220 * 640 / 420)), f"pieces: close-up shape kept ({c2.size})")
small = make(pp, {"pieces": [[50, 50, 80, 70]], "w": 1600, "h": 2400})
check(img(small[1]).size == (150, 120), f"pieces: a small piece enlarged at most 3x ({img(small[1]).size})")
red = img(small[1]).convert("RGB").getpixel((23, 60))   # the outline 3 px outside the box's left edge (x 7-8, at 3x: 21-26)
check(red[0] > 180 and red[1] < 90 and red[2] < 90, f"pieces: the close-up's box outlined in red ({red})")
pr = page.convert("RGB").getpixel((round(100 * 0.64), 300))               # box 1's left edge on the page picture
check(pr[0] > 180 and pr[1] < 90, f"pieces: the page shows each box in red ({pr})")
lab = page.convert("RGB").getpixel((round(1000 * 0.64) + 3, round(200 * 0.64) - 6))   # box 2's label sits on top of it
check(lab[0] > 180 and lab[1] < 90, f"pieces: a red number label above the box ({lab})")
half = make(pp, {"pieces": [[50, 50, 450, 1250]], "w": 800, "h": 1200})    # a layout at half the picture's size
check(img(half[1]).size == img(make(pp, {"pieces": [[100, 100, 900, 2500]], "w": 1600, "h": 2400})[1]).size,
      "pieces: boxes of a layout at another size are scaled to the picture")
for bad, why in (([[0, 0, float("nan"), 5]], "NaN"), ([[0, 0, float("inf"), 5]], "infinity"), ([[0, 0, 5]], "three numbers"),
                 ([["0", 0, 5, 5]], "a string"), ([[True, 0, 5, 5]], "a bool"), ([[0, 0, 5, 5]] * (translate.PIECE_MAX + 1), "too many"),
                 ("0,0,5,5", "not a list")):
    try:
        make(pp, {"pieces": bad, "w": 1600, "h": 2400})
        check(False, f"pieces: refused: {why}")
    except ValueError:
        check(True, f"pieces: refused: {why}")
try:
    make(pp, {"pieces": [[0, 0, 5, 5]], "w": -3, "h": 2400})
    check(False, "pieces: a page width under 0 is refused")
except ValueError:
    check(True, "pieces: a page width under 0 is refused")
check(make(pp, {"pieces": [], "w": 1600, "h": 2400}) == [], "pieces: no boxes, no child")

# ---- the request: the test's message, byte for byte in its words
crops = {1: pics[1], 2: pics[2], 4: pics[4]}
msgs = translate.piece_messages("ja", pics[0], crops, [1, 2, 4])
parts = msgs[0]["content"]
check(len(msgs) == 1 and msgs[0]["role"] == "user", "request: one user message, no system message")
check([p["text"] for p in parts if p["type"] == "text"][:4] == ["Page:", "Piece 1:", "Piece 2:", "Piece 4:"],
      "request: Page, then Piece N per asked number")
check([p["type"] for p in parts] == ["text", "image_url"] + ["text", "image_url"] * 3 + ["text"], "request: picture after each label")
check(base64.b64decode(parts[1]["image_url"]["url"].split(",", 1)[1]) == pics[0]
      and parts[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"), "request: the child's page JPEG as it is")
inst = parts[-1]["text"]
check(inst.startswith("You are given a Japanese comic page.") and "Pieces to read: 1, 2, 4." in inst
      and inst.endswith('{"1": "...", "2": "...", "4": "..."}'), "request: the instructions name the language, numbers, keys")
check("write \\n" in inst and "Do NOT translate" in inst, "request: the test's own wording (\\n written as in the test)")
check(translate.piece_prompt("ko", [3]).startswith("You are given a Korean comic page."), "request: Korean")
rt = translate.piece_retry(msgs, "oops", "no JSON object", [1, 2, 4])
check(rt[1] == {"role": "assistant", "content": "oops"} and rt[2]["content"].startswith("Your answer could not be used (no JSON object).")
      and "keys 1, 2, 4," in rt[2]["content"], "retry: the answer, then the test's retry line")

# ---- the answer
P = translate.parse_pieces
check(P('{"1": "あ", "2": "い"}', [1, 2]) == ({1: "あ", 2: "い"}, None), "parse: plain object")
check(P('<think>{"1": "x"}</think>```json\n{"Piece 1": "a\\nb", "2": ""}\n```', [1, 2]) == ({1: "a\nb", 2: ""}, None),
      "parse: <think> removed, fenced, 'Piece N' keys")
check(P('Sure: {"1": "a", "3": "b",}', [1, 2, 3]) == ({1: "a", 3: "b"}, "missing pieces 2"), "parse: trailing comma, missing named")
check(P('{"x": 1}', [1]) == ({}, "the JSON object has none of the piece numbers"), "parse: none of the numbers")
check(P("no json here", [1]) == ({}, "no JSON object"), "parse: no object")
check(P('{"1": null, "2": 7, "9": "no"}', [1, 2]) == ({1: "", 2: "7"}, None), "parse: null -> '', number -> text, unasked dropped")
check(translate.too_long_for_context("the translator model answered 400: the request exceeds the available context size"),
      "halves: a 400 naming the context")
check(not translate.too_long_for_context("the translator model answered 401: context") and
      not translate.too_long_for_context("the translator model answered 400: bad image") and
      not translate.too_long_for_context("the translator model cannot be reached"), "halves: not for other errors")


# ---- what the copy replaces
def lay_of():
    return {"finder": "fast", "w": 100, "h": 100,
            "blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "found": True, "src": "Q1"},
                       {"id": 2, "bbox": [0, 0, 9, 9], "found": True, "src": "Q2"},
                       {"id": 3, "bbox": [0, 0, 9, 9], "src": "OCR3"},
                       {"id": 4, "bbox": [0, 0, 9, 9], "found": True, "src": "Q4"},
                       {"id": 5, "bbox": [0, 0, 9, 9], "found": True, "src": "Q5"},
                       {"id": 6, "bbox": [0, 0, 9, 9], "src": "OCR6"}],
            "units": [{"id": 1, "blocks": [1, 3], "bbox": [0, 0, 9, 9], "src": "Q1 OCR3"},
                      {"id": 2, "blocks": [2], "bbox": [0, 0, 9, 9], "src": "Q2"},
                      {"id": 3, "blocks": [6], "bbox": [0, 0, 9, 9], "src": "OCR6"},
                      {"id": 4, "blocks": [4], "bbox": [0, 0, 9, 9], "src": "Q4"},
                      {"id": 5, "blocks": [5], "bbox": [0, 0, 9, 9], "src": "Q5"}]}


lay = lay_of()
check([n for n, _ in translate.piece_units(lay)] == [1, 2, 3, 4, 5], "pieces = the units, numbered 1..n in layout order")
echo = "Task: write down the text inside each listed box EXACTLY AS IT IS WRITTEN, in its original language and script."
n = translate.apply_piece_reading(lay, {1: "GOOD\nLINE", 2: "", 3: "NOT A FIND", 4: echo, 5: "NEW"}, "en")
by, u = {b["id"]: b for b in lay["blocks"]}, {x["id"]: x for x in lay["units"]}
check(n == 2, f"apply: two units changed ({n})")
check(u[1]["src"] == "GOOD LINE" and u[1]["src_finder"] == "Q1 OCR3", "apply: a multi-block unit takes the copy (lines folded)")
check(by[1]["src"] == "Q1" and by[3]["src"] == "OCR3" and "src_finder" not in by[1], "apply: …its blocks stay as they are")
check(u[5]["src"] == by[5]["src"] == "NEW" and u[5]["src_finder"] == by[5]["src_finder"] == "Q5",
      "apply: a single-block unit: block and unit both take it, the finder's kept")
check(u[2]["src"] == "Q2" and "src_finder" not in u[2], "apply: an empty answer keeps the finder's text")
check(u[3]["src"] == "OCR6" and "src_finder" not in u[3], "apply: a unit with no found piece keeps the reader's text")
check(u[4]["src"] == "Q4" and by[4]["src"] == "Q4", "apply: the instructions coming back are no reading")
check(lay["finder_read"] == "translator" and translate.found_blocks(lay) == [], "apply: marked, copied once")
lay = lay_of()
translate.apply_piece_reading(lay, {5: "NEW"}, "en")
check(lay["units"][0]["src"] == "Q1 OCR3" and lay["units"][4]["src"] == "NEW", "apply: a missing number keeps the finder's text")
lay = lay_of()
translate.apply_piece_reading(lay, {1: "あい\nうえ"}, "ja")
check(lay["units"][0]["src"] == "あいうえ", "apply: Japanese lines joined without a space (the source's joiner)")
lay = lay_of()
lay["blocks"][0]["src"], lay["blocks"][2]["src"], lay["units"][0]["src"] = "心配しないで。", "えっ？ううん。", "心配しないで。えっ？ううん。"
translate.apply_piece_reading(lay, {1: "心配しないで。"}, "ja")
check(lay["units"][0]["src"] == "心配しないで。えっ？ううん。", f"apply: a copy without the second block's words: they stay in the line ({lay['units'][0]['src']})")
check(lay["units"][0].get("put_back") is True and not any("put_back" in x for x in lay["units"][1:]), "apply: …and the line says so")
translate.apply_piece_reading(lay, {1: "心配しないで。えっ？ううん。"}, "ja")
check("put_back" not in lay["units"][0], "apply: …until a copy has them itself")
lay = lay_of()
translate.apply_piece_reading(lay, {5: "x"}, "en")
check(lay["units"][4].get("low") is True, "apply: stray letters only start as keep original")

# later stages keep the copy: the second reading of doubtful blocks and the vlm reading rebuild units from blocks
lay = lay_of()
translate.apply_piece_reading(lay, {1: "WHOLE", 5: "NEW"}, "en")
lay["blocks"][2]["doubt"] = True
translate.apply_reread(lay, {3: "OCR3 AGAIN"}, "en")
check(lay["units"][0]["src"] == "WHOLE", "apply_reread after: the copied multi-block unit keeps the copy")
check(lay["units"][2]["src"] == "OCR6", "apply_reread after: other units rebuilt as before")
lay = lay_of()
translate.apply_piece_reading(lay, {1: "WHOLE", 5: "NEW"}, "en")
lay["ocr_pending"] = True
translate.apply_reading(lay, {3: "R3", 6: "R6", 1: "LOST", 5: "LOST"}, "en")
check(lay["units"][0]["src"] == "WHOLE" and lay["units"][4]["src"] == "NEW" and lay["blocks"][4]["src"] == "NEW",
      "apply_reading after: copied units and found blocks stay")
check(lay["units"][2]["src"] == "R6" and lay["blocks"][2]["src"] == "R3", "apply_reading after: the other blocks are read")

# a damaged, older or hand-edited layout never fails the project in the copying step's helpers
for bad in ("nope", {"a": 1}, [None], [None, "x", 3], 7, None):
    for key in ("blocks", "units"):
        lay = lay_of()
        lay[key] = bad
        try:
            fb = translate.found_blocks(lay)
            pu = translate.piece_units(lay)
            translate.apply_piece_reading(lay, {1: "NEW"}, "en")
            ok = isinstance(fb, list) and isinstance(pu, list)
        except Exception as e:   # noqa: BLE001
            ok = False
            print("   raised", type(e).__name__, e)
        check(ok, f"{key} = {bad!r}: no exception")
check(translate.found_blocks(None) == [] and translate.found_blocks("x") == [] and translate.piece_units(None) == [],
      "a layout that is no dict gives no pieces")
lay = lay_of()
lay["blocks"][0]["id"] = "zz"
lay["units"][0]["blocks"] = ["1", None, True]
try:
    translate.apply_piece_reading(lay, {1: "NEW"}, "en")
    ok = True
except Exception:   # noqa: BLE001
    ok = False
check(ok, "damaged ids in blocks / a unit's block list are skipped")

check.done()
