# SPDX-License-Identifier: AGPL-3.0-only
"""The text finder's pieces copied by the translator model (the request of the as-is copying test):
the decode child's "pieces" ask (the numbered page + a close-up per piece, null for an empty box, refusal of bad numbers),
the request (images, labels, instructions), the answer's parse, the halves rule, and what the copy replaces (single- vs
multi-block unit, empty, echo, missing; later stages keep it). Made-up pages and text only; no model, no network.
Usage: <python> tests/test_piece_reading.py"""
import base64
import io
import json
import os
import re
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
# an answer that breaks off (its limit, mostly in a drawn sound written on without end) or does not parse: what stands whole counts
OFF = translate.BROKE_OFF
check(P('{"1": "a", "2": "b", "3": "clapclapclapclapclapclap', [1, 2, 3]) == ({1: "a", 2: "b"}, OFF), "parse: broken off inside a piece: the pieces before it")
check(P('```json\n{"Piece 1": "a", "2": "clapclap', [1, 2]) == ({1: "a"}, OFF), "parse: … in an open code fence, 'Piece N' keys")
check(P('{"1": "clapclapclap', [1, 2]) == ({}, OFF) and P('{', [1]) == ({}, OFF), "parse: … in the first piece: nothing, and told apart from no answer")
check(P('{"1": "a", "2": "b"', [1, 2, 3]) == ({1: "a"}, OFF), "parse: … just behind a piece: that one is asked again (it may go on)")
check(P('{"1": "a\nb", "2": "c"}', [1, 2]) == ({1: "a\nb", 2: "c"}, None), "parse: a real line break inside a text is no fault")
check(P('{"1": "a", "2": "he said "no", then left", "3": "c"}', [1, 2, 3]) == ({1: "a"}, "no JSON object"),
      "parse: a quote inside a text: the pieces before it, never half a text")
check(P('{"1": "a", "7": "no", "1": "z", "2": "clap', [1, 2]) == ({1: "a"}, OFF), "parse: broken off: unasked dropped, the first of two counts")
# a backslash before a letter JSON does not know: a line break that lost its n to the next word. The pieces behind it are not lost
for a, want, name in ((r"""{"1": "fresh bread\every day", "2": "b\nc", "3": "d"}""", ({1: "fresh bread\nevery day", 2: "b\nc", 3: "d"}, None), "is a line break, the pieces behind it count"),
                      (r"""{"1": "el pan\una vez", "2": "a \u0041 b"}""", ({1: "el pan\nuna vez", 2: "a A b"}, None), "also a u without a number behind it; a true one stays"),
                      (r"""{"1": "fresh bread\before noon", "2": "the\first loaf\\before"}""", ({1: "fresh bread\nbefore noon", 2: "the\nfirst loaf\\before"}, None), "b and f before a letter are one as well"),
                      (r"""{"1": "l\'eau", "2": "so\!"}""", ({1: "l'eau", 2: "so!"}, None), "before a mark it falls away"),
                      (r"""{"1": "flour\eggs", "2": "clapclap""", ({1: "flour\neggs"}, OFF), "in an answer that breaks off as well"),
                      (r"""{"1": "C:\\eggs", "2": "a\"b"}""", ({1: r"C:\eggs", 2: 'a"b'}, None), "a written backslash and a quote inside stay what they are")):
    got = P(a, [1, 2, 3] if "3" in a else [1, 2])
    check(got == want, f"parse: an unknown escape: {name} ({got})")
said = {1: 'He said "no", {then} left.', 2: "", 3: "あ\nい", 4: "C:\\x, \"5\": y", 5: "...", 6: "12, 13"}
whole, wrong = json.dumps({str(k): v for k, v in said.items()}, ensure_ascii=False), []
for cut in range(len(whole)):
    part, why = P(whole[:cut], list(said))
    if why is None or any(said[k] != v for k, v in part.items()) or list(part) != list(said)[:len(part)]:
        wrong.append((cut, part, why))
check(not wrong and P(whole, list(said)) == (said, None), f"parse: cut at every place: whole pieces only, in their order ({wrong[:2]})")
U = [{"kind": "text", "src": "x" * 100}] * 3
check(translate.piece_room(U) == 848 and translate.piece_room(U * 100) == translate.PIECE_TOKENS and translate.piece_room([{"src": None}, {}]) == 232,
      "room: by the pieces and the letters the finder saw, never over the old limit")

# ---- two or three letters the copy left out (checks.nothing_lost): back in the line, and the line is marked as read once only there
for a, b, want in (("暗", "暗くて…", "暗くて…"), ("窓を閉めた。", "誰かが窓を閉めた。", "誰かが窓を閉めた。"), ("暗くて…", "暗くて…", "暗くて…"), ("暗い夜。", "暗くて…", "暗い夜。")):
    one = {"finder": "fast", "w": 100, "h": 100, "blocks": [{"id": 1, "bbox": [0, 0, 9, 9], "found": True, "src": b}], "units": [{"id": 1, "blocks": [1], "bbox": [0, 0, 9, 9], "src": b}]}
    translate.apply_piece_reading(one, {1: a}, "ja")
    x = one["units"][0]
    check(x["src"] == one["blocks"][0]["src"] == want and x["src_finder"] == b and bool(x.get("put_back")) == (want != a), f"few letters: {a} beside {b} -> {want} ({x})")

# ---- the two requests of a page (jobs.Jobs._read_pieces), with a stand-in for the model
import types  # noqa: E402
from transapp import jobs  # noqa: E402


def two(answers, kinds, mode="managed", src="CLAP CLAP"):
    """-> (the copies, [(numbers asked, messages, room)], the log)."""
    asked, log = [], []

    def chat(jid, m, room, schema, name, temperature):
        text = m[0]["content"][-1]["text"]
        asked.append(([int(x) for x in re.search(r"Pieces to read: ([\d, ]+)\.", text)[1].split(",")], len(m), room, len(m[0]["content"])))
        a = answers[len(asked) - 1]
        if isinstance(a, Exception):
            raise a
        return a
    me = types.SimpleNamespace(llm=types.SimpleNamespace(mode=mode), chat=chat, log=log.append)
    us = {n: {"kind": "sfx" if k == "s" else "text", "src": src} for n, k in enumerate(kinds, 1)}
    try:
        return jobs.Jobs._read_pieces(me, "job", "004", "en", b"page", {n: b"crop" for n in us}, us, list(us)), asked, log
    except Exception as e:   # noqa: BLE001
        return e, asked, log


def reply(ns, end="}"):
    return "{" + ", ".join(f'"{n}": "line {n}"' for n in ns) + end


LOOP = ', "%d": "' + "CLAP" * 900
got, asked, log = two([reply([1], LOOP % 2), reply([4, 6])], "tsststss")
check(got == {1: "line 1", 4: "line 4", 6: "line 6"} and [a[0] for a in asked] == [[1, 2, 3, 4, 5, 6, 7, 8], [4, 6]] and asked[1][1] == 1,
      f"broken off in a sound: the pieces before it are kept, then the missing lines only, without the long answer ({got}, {asked})")
check(asked[0][2] == 200 + 8 * 34 and asked[1][2] == 200 + 2 * 34 and asked[1][3] == 2 + 2 * 2 + 1, f"… each with the room and the pictures of its own pieces ({asked})")
check(len(log) == 1 and "page 004: 1 of 8" in log[0] and OFF in log[0] and "2 asked again, 2 came" in log[0] and "CLAP" not in log[0] and "line" not in log[0],
      f"… and the log says why, without a word of the page ({log})")
got, asked, log = two([reply([1, 2], LOOP % 3)], "ttssss")
check(got == {1: "line 1", 2: "line 2"} and len(asked) == 1, f"broken off and only sounds are missing: no second request ({got}, {asked})")
got, asked, log = two([reply([1], LOOP % 2), reply([3], LOOP % 4)], "ttts".replace("s", "t"))
check([a[0] for a in asked] == [[1, 2, 3, 4], [3, 4, 2]] and got == {1: "line 1", 3: "line 3"}, f"broken off in a line: that one is asked last; twice at most ({got}, {asked})")
got, asked, log = two([LOOP[2:] % 1, "{" + LOOP[2:] % 3], "sstt")
check(got == {} and len(asked) == 2, f"nothing in both answers: two requests, the finder's text stays ({got}, {asked})")
got, asked, log = two([reply([1, 2, 4]), reply([3])], "ttst")
check(got == {1: "line 1", 2: "line 2", 3: "line 3", 4: "line 4"} and asked[1][0] == [3], f"a piece left out: only that one again, a sound too ({got}, {asked})")
got, asked, log = two(["I cannot read that.", reply([1, 2])], "ts")
check(got == {1: "line 1", 2: "line 2"} and asked[1][:2] == ([1, 2], 3), f"no piece at all in the answer: the whole request again with the retry line, as before ({got}, {asked})")
got, asked, log = two([reply([1, 2])], "ts")
check(got == {1: "line 1", 2: "line 2"} and len(asked) == 1 and not log, "a good answer: one request, nothing in the log")
got, asked, log = two([reply([1]), RuntimeError("away")], "tt")
check(got == {1: "line 1"} and "RuntimeError" in log[0], f"the second request fails: the first answer's pieces count ({got}, {log})")
check(isinstance(two([RuntimeError("away")], "tt")[0], RuntimeError), "the first request fails: the caller is told")
check(isinstance(two([reply([1]), jobs.Stopped()], "tt")[0], jobs.Stopped), "a Stop stays a Stop")
check(two([reply([1, 2])], "tt", mode="external")[1][0][2] == translate.PIECE_TOKENS, "another program's model (it may think first) keeps the full room")
# the page with 29 times the same clapping between 7 lines
kinds = "tsssssssssttt" + "s" * 7 + "tt" + "s" * 9 + "t" + "s" * 4
lines = [n for n, k in enumerate(kinds, 1) if k == "t"]
got, asked, log = two([reply([1], LOOP % 2), reply(lines[1:])], kinds, src="CLAPCLAP\nCLAPCLAP")
check(len(kinds) == 36 and len(lines) == 7 and sorted(got) == lines and sum(a[2] for a in asked) < translate.PIECE_TOKENS,
      f"the clapping page: every line is copied, with less room in all than one request had ({sorted(got)}, {[a[2] for a in asked]})")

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


def late(copy, src="ja", words=("「花火」", "今夜は", "八時に集合"), past=True):   # a balloon of three finds in a wrong order, the last one boxed past it
    blocks = [{"id": i, "kind": "text", "bbox": [200 - 30 * i, 20, 226 - 30 * i, 140], "bubble": 0, "vertical": True, "src": w, "found": True} for i, w in enumerate(words, 1)]
    if past:
        blocks[-1]["past"] = True
    sep = "" if src == "ja" else " "
    page = {"w": 400, "h": 300, "src": src, "bubbles": [{"bbox": [90, 10, 210, 150]}], "blocks": blocks,
            "units": [{"id": 1, "blocks": [1, 2, 3], "bubble": 0, "kind": "text", "bbox": [90, 10, 210, 150], "src": sep.join(words)}]}
    translate.apply_piece_reading(page, {1: copy}, src)
    return page["units"][0]["src"], bool(page["units"][0].get("put_back"))


RIGHT = "今夜は「花火」待ち合わせは八時に集合"
check(late(RIGHT, past=False)[0] != RIGHT, "a balloon's columns in a wrong order, a right copy: it passes for a muddle ...")
check(late(RIGHT) == (RIGHT, False), f"... not when the last line was boxed past the balloon and the copy ends with it ({late(RIGHT)})")
got = late("今夜は「花火」")
check(got == ("今夜は「花火」八時に集合", True), f"a copy without that last line: the line is put back, marked \"Check\" ({got})")
got = late("今夜は「花火」ね", words=("「花火」", "今夜は", "ね"))
check(got == ("今夜は「花火」ね", False), f"a last line of one letter that the copy has: once ({got})")
got = late("今夜は「花火」八時に集合", words=("「花火」", "今夜は", "ハ吋に隼含"))
check(got == ("今夜は「花火」八時に集合", False), f"a last line the finder read otherwise: the copy's words, once ({got})")
got = late("We go home. Run! Run!", src="en", words=("We go", "home. Run!", "Run!"))
check(got == ("We go home. Run! Run!", False), f"a cry said twice in the balloon stays twice ({got})")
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

# ---- a copy that took the words of another piece along (the close-up shows the balloon next door too): checks.only_its_own takes them
# out again. Made-up lines
from transapp import checks  # noqa: E402
L = checks._read_letters


def own(copy, finder, others, sep=" "):
    return checks.only_its_own(copy, finder, [(L(a), L(b), shown) for a, b, shown in others], sep)


NEXT = "The kettle is boiling! Who left it on?"
for copy, finder, others, sep, want, why in (
        ("Where are my keys?! " + NEXT, "Where are my keys?!", [(NEXT, NEXT, True)], " ", "Where are my keys?!", "behind its own"),
        (NEXT + " Where are my keys?!", "Where are my keys?!", [(NEXT, NEXT, True)], " ", "Where are my keys?!", "before its own"),
        ("Where are The kettle is boiling! my keys?!", "Where are my keys?!", [(NEXT, NEXT, True)], " ", "Where are my keys?!", "in its middle, a part of the neighbour's"),
        ("Where are my keys?! " + NEXT, "Where are my keys?!", [(NEXT, NEXT, False)], " ", "Where are my keys?!", "copied from the page picture: the close-up does not show it"),
        ("Yes! Where are my keys?! " + NEXT, "Where are my keys?!", [("Yes! Yes, dear.", "Yes! Yes, dear.", True), (NEXT, NEXT, True)], " ", "Yes! Where are my keys?!", "three letters more are too few to tell"),
        ("Come in. Where are my keys?! " + NEXT, "Where are my keys?!", [("Come in.", "Come in.", True), (NEXT, NEXT, True)], " ", "Where are my keys?!", "two neighbours"),
        ("Where are my keys?! The ketlle is boiling! Who left it on?", "Where are my kevs?!", [("The kettle is boiIing! Who left it on?", NEXT, True)], " ", "Where are my keys?!", "a letter read otherwise here and there"),
        ("“Where are my keys?!” “" + NEXT + "”", "Where are my keys?!", [(NEXT, NEXT, True)], " ", "“Where are my keys?!”", "each with its own quotes"),
        ("“" + NEXT + "” “Where are my keys?!”", "Where are my keys?!", [(NEXT, NEXT, True)], " ", "“Where are my keys?!”", "… before its own"),
        ("鍵はどこ？！やかんが沸いてるよ！", "鍵はどこ？！", [("やかんが沸いてるよ！", "やかんが沸いてるよ！", True)], "", "鍵はどこ？！", "Japanese"),
        ("这里太冷了。我不去！你自己去吧…", "你自己去吧…", [("谁去开门？这里太冷了。我不去！", "谁去开门？这里太冷了。我不去！", False)], "", "你自己去吧…", "Chinese"),
        ("열쇠 어디 있어?! 주전자가 끓고 있잖아!", "열쇠 어디 있어?!", [("주전자가 끓고 있잖아!", "주전자가 끓고 있잖아!", True)], " ", "열쇠 어디 있어?!", "Korean"),
        ("Где мои ключи?! Чайник уже кипит!", "Где мои ключи?!", [("Чайник уже кипит!", "Чайник уже кипит!", True)], " ", "Где мои ключи?!", "Russian"),
        (NEXT, "Tap tap tap tap tap", [("Ouch! " + NEXT, "Ouch! " + NEXT, True)], " ", "", "nothing of its own: empty, the finder's text stays"),
        ("Oh! Where are my keys?!", "Where are my keys?!", [("Oh!", "Oh!", True)], " ", "Where are my keys?!", "its whole text, one word of two letters"),
        ("¡EH! ¡La sopa quema! ¡CUIDADO!", "¡La sopa quema! ¡CUIDADO!", [("¡EH!", "¡EH!", True)], " ", "¡La sopa quema! ¡CUIDADO!", "… the opening mark stays with its own sentence"),
        ("Where are my keys?! Hey!", "Where are my keys?!", [("Hey!", "Hey!", True)], " ", "Where are my keys?!", "… behind its own"),
        ("Oh! ...where are my keys?!", "...where are my keys?!", [("Oh!", "Oh!", True)], " ", "...where are my keys?!", "… the dots before a sentence stay with it"),
        ("Oh! Where are my keys?! " + NEXT, "Where are my keys?!", [("Oh!", "Oh!", True), (NEXT, NEXT, True)], " ", "Where are my keys?!", "a short one and a long one"),
        ("え？！鍵はどこ？！", "鍵はどこ？！", [("え？！", "え？！", True)], "", "え？！鍵はどこ？！", "… not one letter alone"),
        ("ねえ！鍵はどこ？！", "鍵はどこ？！", [("ねえ！", "ねえ！", True)], "", "鍵はどこ？！", "… Japanese")):
    got = own(copy, finder, others, sep)
    check(got == want, f"a neighbour's words are taken out, {why} ({got!r})")
SAME = "Where are my keys?! The kettle is boiling!"
for copy, finder, others, sep, why in (
        (SAME, SAME, [(NEXT, NEXT, True)], " ", "the finder saw them here too"),
        ("Tap tap tap tap", "Tap tap", [("Tap tap", "Tap tap", True)], " ", "a sound said more often than the finder saw"),
        (SAME, "Where are my keys?!", [(NEXT, "What a morning!", True)], " ", "the other piece does not say them any more: they would leave the page"),
        ("Where are my keys?! " + NEXT, "Where are my keys?!", [(NEXT, "The kettle is boiling!", True)], " ", "the other piece has lost the end of the line: it stands only here"),
        (SAME, "Where are my keys?!", [("What a morning!", NEXT, True)], " ", "the finder did not see them there"),
        (SAME, "Whoosh xx zzz", [(NEXT, NEXT, True)], " ", "what is left is not what the finder saw: the two readings differ anyway"),
        ("Where are my keys?! Come in.", "Where are my keys?!", [("Come in.", "Come in.", False)], " ", "short words, and the close-up does not show them"),
        ("Where are my unkettled keys?!", "Where are my keys?!", [("kettle", "kettle", True)], " ", "a part of a word"),
        (NEXT, "Tap tap tap tap tap", [("Ouch! " + NEXT, "Ouch! " + NEXT, False)], " ", "a copy of nothing else, but not from the close-up"),
        ("Oh! Where are my keys?!", "Where are my keys?!", [("Oh!", "Oh!", False)], " ", "a word of two letters, and the close-up does not show the other piece"),
        ("Oh! Where are my keys?!", "Where are my keys?!", [("Oh!", "Ah!", True)], " ", "… and the other piece says something else now"),
        ("Oh! Where are my keys?!", "Oh! Where are my keys?!", [("Oh!", "Oh!", True)], " ", "… and the finder saw it here too"),
        ("No! No, not my keys?!", "No, not my keys?!", [("No!", "No!", True)], " ", "… and it is one of this piece's own words"),
        ("Oh! Where are the keys, then?!", "Where are my keys?!", [("Oh!", "Oh!", True)], " ", "… and what is left is not what the finder saw"),
        ("Oh! Where are my keys?!", "Where are my keys?!", [("Oh! Yes, dear.", "Oh! Yes, dear.", True)], " ", "… and it is only a part of what the other piece says"),
        ("Where are my Oh! keys?!", "Where are my keys?!", [("Oh!", "Oh!", True)], " ", "… and it stands in the middle"),
        ("Ohne where are my keys?!", "ne where are my keys?!", [("Oh!", "Oh!", True)], " ", "… and it is the beginning of a longer word"),
        ("Uh-oh, where are my keys?!", "oh, where are my keys?!", [("Uh!", "Uh!", True)], " ", "… and a hyphen makes it one word with the next"),
        ("Qu'est-ce que c'est ?!", "est-ce que c'est ?!", [("Qu !", "Qu !", True)], " ", "… or an apostrophe"),
        ("मकान खोलो अभी!", "न खोलो अभी!", [("मक!", "मक!", True)], " ", "… or only a vowel sign stands between"),
        ("ANNA", "AMMA", [("ANNA, come here!", "ANNA, come here!", True)], " ", "a name on a sign that a balloon says too"),
        ("鍵はどこ", "", [("鍵はどこ", "鍵はどこ", True)], "", "the finder has no text here"), ("", "Where", [(NEXT, NEXT, True)], " ", "no copy"),
        ("Where are my keys?!", "Where are my keys?!", [], " ", "no other piece")):
    got = own(copy, finder, others, sep)
    check(got == copy, f"nothing is taken out: {why} ({got!r})")


def two(copy_a, copy_b, box_b=(0, 60, 90, 100), seen_a="Where are my keys?!", seen_b=NEXT, **kw):
    """A page of two found pieces and their copies -> its two units."""
    page = {"finder": "fast", "w": 100, "h": 100, "blocks": [{"id": 5, "bbox": [0, 0, 90, 50], "found": True, "src": seen_a}, {"id": 6, "bbox": list(box_b), "found": True, "src": seen_b}],
            "units": [{"id": 1, "blocks": [5], "bbox": [0, 0, 90, 50], "src": seen_a, **kw}, {"id": 2, "blocks": [6], "bbox": list(box_b), "src": seen_b}]}
    n = translate.apply_piece_reading(page, {1: copy_a, 2: copy_b}, "en")
    return page["units"], page["blocks"], n


us, bs, n = two("Where are my keys?!\nThe kettle is boiling!\nWho left it on?", NEXT)
check([x["src"] for x in us] == [x["src"] for x in bs] == ["Where are my keys?!", NEXT] and not any("put_back" in x for x in us) and n == 0,
      f"a page: each balloon has its own words again, unit and block, no mark: both readings agree ({us})")
us, bs, n = two(SAME, "Where are my keys?! " + NEXT)
check([x["src"] for x in us] == ["Where are my keys?!", NEXT], f"a page: both copies took the other's words ({us})")
us, bs, n = two(SAME, "Who left it on?")
check([x["src"] for x in us] == ["Where are my keys?!", NEXT] and us[1].get("put_back") is True,
      f"a page: the neighbour's own copy left them out: they are put back there first, then taken out here ({us})")
us, bs, n = two("Oh! " + NEXT, "Oh!", box_b=(0, 50, 90, 100), seen_a=NEXT, seen_b="Oh!")
check([x["src"] for x in us] == [x["src"] for x in bs] == [NEXT, "Oh!"] and not any("put_back" in x for x in us), f"a page: two balloons that touch, the first one's short shout is said once ({us})")
us, bs, n = two(NEXT, NEXT, box_b=(0, 50, 90, 100), seen_a="Tap tap tap tap tap")
check(us[0]["src"] == bs[0]["src"] == us[0]["src_finder"] == "Tap tap tap tap tap" and us[0]["put_back"] is True,
      f"a page: nothing but the neighbour's words: the finder's text, read once only ({us[0]})")
us, bs, n = two(SAME, "", box_b=(0, 60, 90, 100))
check(us[0]["src"] == "Where are my keys?!" and us[1]["src"] == NEXT, "a page: the neighbour has the finder's text (its copy came back empty): its words all the same")


# ---- copies that ARE another piece's text (the model answered the page's pieces in another order): each goes back to its own place, for the
# whole page at once, and no text the finder saw leaves the page: checks.in_the_wrong_piece. Made-up lines; seen on real pages 12-29
def page_of(seen, copies, src="en", apart=200):
    """A page of found pieces one under the other (`apart` px: under 60 their close-ups show each other) -> (the texts, put_back?, number changed)."""
    boxes = [[0, i * apart, 90, i * apart + 50] for i in range(len(seen))]
    lay = {"finder": "fast", "w": 100, "h": 9000, "blocks": [{"id": i + 1, "bbox": b, "found": True, "src": t} for i, (b, t) in enumerate(zip(boxes, seen))],
           "units": [{"id": i + 1, "blocks": [i + 1], "bbox": b, "src": t} for i, (b, t) in enumerate(zip(boxes, seen))]}
    n = translate.apply_piece_reading(lay, {k + 1: c for k, c in enumerate(copies) if c is not None}, src)
    if [u["src"] for u in lay["units"]] != [b["src"] for b in lay["blocks"]]:
        return "unit and block differ", None, n
    return [u["src"] for u in lay["units"]], [bool(u.get("put_back")) for u in lay["units"]], n


A, B, D, E = "There! That is the last nail.", "We can dry both pairs of boots by the stove.", "We are late again.", "Then run!"
for seen, copies, want, back, why in (
        ([A, B], [B, A], [A, B], [0, 0], "two exchanged"),
        ([A, B, D], [D, A, B], [A, B, D], [0, 0, 0], "three in a ring"),
        ([A, B, D, E], [B, A, E, D], [A, B, D, E], [0, 0, 0, 0], "two pairs"),
        ([A, B, D, E], ["Tap tap", A, B, D], [A, B, D, E], [0, 0, 0, 1], "a row of them one too far: the last one's text stood nowhere"),
        ([A, B, D], [A, A, B], [A, B, D], [0, 0, 1], "… and the first one right"),
        ([A, B, D], [A, B, B], [A, B, D], [0, 0, 1], "one said twice, one nowhere"),
        (["There! Thut is the lost nail.", "We con dry both pairs of boots by the stowe."], [B, A], [A, B], [0, 0], "the better reading moves along, the finder's slips do not come back"),
        (["Quiet!", "Only this once!"], ["Quiet! Only this once!", "Quiet!"], ["Quiet!", "Only this once!"], [0, 1], "one has both, the other the first one's"),
        (["Mar-vel-lous!", "You did bring your own cup...", "...then we can have the tea now."], ["", "Mar-vel-lous!", "You did bring your own cup... ...then we can have the tea now."],
         ["Mar-vel-lous!", "You did bring your own cup...", "...then we can have the tea now."], [0, 1, 0], "three in a chain; the dots before a sentence stay with it"),
        (["Yes!", "No!"], ["No!", "Yes!"], ["Yes!", "No!"], [0, 0], "two short ones")):
    for apart in (200, 55):
        got, marks, _n = page_of(seen, copies, apart=apart)
        check(got == want and marks == [bool(x) for x in back], f"every text at its own place: {why} ({got}, {marks})")
PAGE = "Page seven of Birdlands: \"The Nests of Nightingales\", at once!"
got, marks, _n = page_of(["Carlos!", PAGE], ["", "Carlos! Page seven of B \"The Nests of Nightin , at once!"], apart=55)
check(got == ["Carlos!", PAGE] and marks == [False, True], f"the neighbour's word taken along, and words that break off: the finder's text ({got}, {marks})")
got, marks, _n = page_of(["Carlos!", PAGE], ["Carlos!", "Page seven of B \"The Nests of Nightin , at once!"], apart=55)
check(got == ["Carlos!", PAGE] and marks == [False, True], f"… words that break off alone: whole again (checks.cut_short) ({got}, {marks})")
# … and copies that are only an end of the text next door (the close-up shows a corner of it), the piece's own sentence nowhere, or in the copy of a third one
ROOF, FETCH = "Who sat on the roof?!", "We fetch a ladder!"
JA, ZH, KO = (("今夜は寒いよ！", "窓をしめて、暖炉に火をつけよう。", "そのあいだに猫をさがしてくるね。"), ("外面好冷！", "把窗户关上，再生个火。", "我去找猫，马上回来。"),
              ("밖이 춥다!", "창문을 닫고 불을 피우자.", "나는 고양이를 찾아볼게."))
for lang, (one, own2, third), ends in (("en", (ROOF, FETCH, D), ("on the roof?!", "the roof?!", "Who sat", "roof?!", "of?!", "f?!")),
                                       ("ja", JA, ("寒いよ！", "いよ！", "よ！", "今夜")), ("zh-hans", ZH, ("好冷！", "冷！", "外面")), ("ko", KO, ("춥다!", "다!", "밖이"))):
    gap = "" if lang in ("ja", "zh-hans") else " "
    for end in ends:
        got, marks, _n = page_of([one, own2, third], [one, end, third], lang, 55)
        check(got == [one, own2, third] and marks == [False, True, False], f"a copy that is only an end of the text next door: the piece has its own again ({end!r}: {got}, {marks})")
        for both in (own2 + gap + third, third + gap + own2):
            got, marks, _n = page_of([one, own2, third], [one, end, both], lang, 55)
            check(got == [one, own2, third] and marks == [False, True, False], f"… its own sentence in the third one's copy: each has its own, once ({end!r}, {both!r}: {got}, {marks})")
got, marks, _n = page_of([ROOF, FETCH, D], ["Who sat", "the roof?!", D], apart=55)
check(got == [ROOF, FETCH, D] and marks == [True, True, False], f"… the end was missing next door too: it is put back there ({got}, {marks})")
got, marks, _n = page_of(["Who sat on the rooif?!", FETCH, D], [ROOF, "roof?!", D], apart=55)
check(got == [ROOF, FETCH, D], f"… the finder has a letter too many in the text next door ({got}, {marks})")
got, marks, _n = page_of([ROOF, "Come!", D], [ROOF, "the roof?!", "Come! " + D], apart=55)
check(got == [ROOF, "Come!", D], f"… a short one, and the third copy shows that it is right ({got}, {marks})")
for name, both in (("Birgit!", "We are late again. Birgit!"), ("Tom!", "Tom! We are late again.")):
    got, marks, _n = page_of([ROOF, name, FETCH, D], [ROOF, "the roof?!", FETCH, both], apart=55)
    check(got == [ROOF, name, FETCH, D], f"… a name, in the copy of a piece further off: taken out there too ({got}, {marks})")
for x, y, copy in (("窓をしめて、暖炉に火をつけよう...", "...そのあいだに猫をさがしてくるね。", "窓をしめて、暖炉に火をつけよう......そのあいだに猫をさがしてくるね。"),
                   ("窓をしめて、暖炉に火をつけよう……", "そのあいだに猫をさがしてくるね。", "窓をしめて、暖炉に火をつけよう……そのあいだに猫をさがしてくるね。")):
    got, marks, _n = page_of([JA[0], x, y], [JA[0], "よ！", copy], "ja", 55)
    check(got == [JA[0], x, y], f"… the dots between two sentences go where the finder saw them ({got}, {marks})")
got, marks, _n = page_of([ROOF, FETCH, "Tap tap tap"], [ROOF, "the roof?!", FETCH], apart=55)
check(got == [ROOF, FETCH, "Tap tap tap"], f"… the third copy is the lost sentence alone: it goes back to its place, as before ({got}, {marks})")
for lang, seen, copies, why in (
        ("en", [ROOF, "The roof?!", D], [ROOF, "The roof?!", D], "a balloon that says the last words next door again"),
        ("ko", [KO[0], "춥다!", KO[2]], [KO[0], "춥다!", KO[2]], "… two characters, a whole word"), ("zh-hans", [ZH[0], "好冷！", ZH[2]], [ZH[0], "好冷！", ZH[2]], "… in Chinese"),
        ("ja", [JA[0], "寒いよ！", JA[2]], [JA[0], "寒いよ！", JA[2]], "… in Japanese"),
        ("en", [ROOF, "Tne rocf?!", D], [ROOF, "The roof?!", D], "… read badly by the finder"), ("ko", [KO[0], "줍다", KO[2]], [KO[0], "춥다!", KO[2]], "… in Korean"),
        ("en", [ROOF, "Tne rocf?! lil", D], [ROOF, "The roof?!", D], "… and with lines of the drawing read as letters"),
        ("en", [ROOF, "Yes!", D], [ROOF, "the roof?!", D], "the finder saw a few letters here only: they can be a slip"),
        ("en", [ROOF, "lililililili", D], [ROOF, "the roof?!", D], "the same letters over and over: hatching, no text"),
        ("en", [ROOF, FETCH, D], [ROOF, "sat", D], "a few letters from the middle: no corner of it"),
        ("en", [ROOF, FETCH, D, FETCH], [ROOF, "the roof?!", D, FETCH], "the finder saw this text in another piece too")):
    got, marks, _n = page_of(seen, copies, lang, 55)
    check(got[:2] == copies[:2] and not marks[1], f"the copy stays: {why} ({got}, {marks})")
got, marks, _n = page_of([ROOF, FETCH, D], [ROOF, "the roof?!", D], apart=200)
check(got == [ROOF, "the roof?!", D] and not any(marks), f"the copy stays: the close-up does not show the text next door ({got}, {marks})")
got = checks.in_the_wrong_piece({1: (L(ROOF), L("Who sat there?!"), L("Who sat there?!"), [2]), 2: (L(FETCH), L("the roof?!"), L("the roof?!"), [1])})
check(got == {}, f"the copy stays: next door the words are not said any more, they would leave the page ({got})")
# … and the words next door in another order than they stand there (a drawn sound, and the balloon beside it)
BREAD, MIX = "Bring the basket,\nfetch the bread\nbefore the noon bell!", "Fetch the bread bring the basket..."
for lang, seen, copy, why in (
        ("en", ["Tap tap tap", BREAD, D], MIX, "two rows exchanged"), ("en", ["Tap tap tap", BREAD, D], "Before the noon bell, fetch the bread! Bring the baskets!", "three rows, and a letter of its own"),
        ("ja", ["コトコト", "焼きたての\nパンを\n運んでくるよ。\nだから窓ぎわのテーブルを\n早く片づけておいてね！", JA[0]], "パンを焼きたての運んでくるるよ…", "in Japanese"),
        ("zh-hans", ["咚咚咚", "刚出炉的\n热面包\n拿来给你！\n你快把窗边的桌子\n收拾干净吧！", ZH[0]], "热面包刚出炉的拿来给你！", "in Chinese"), ("ko", ["톡톡톡", "갓 구운 빵을\n바구니에 담아\n가져올게!\n그러니까 창가에 있는\n식탁을 얼른 치워 줘!", KO[0]], "바구니에 담아 갓 구운 빵을 가져올게!", "in Korean")):
    got, marks, _n = page_of(seen, [copy, " ".join(seen[1].split()) if lang in ("en", "ko") else "".join(seen[1].split()), seen[2]], lang, 55)
    check(got and got[0] == seen[0] and marks == [True, False, False], f"the words next door in another order: {why}: the finder's text, marked ({got}, {marks})")
for seen, copies, apart, why in (
        (["Tap tap tap", BREAD], [MIX, " ".join(BREAD.split())], 200, "the close-up does not show the text next door"),
        (["Tap tap tap", BREAD], ["Fetch the bread and wake the baker, it is late!", " ".join(BREAD.split())], 55, "words of its own beside a few that stand next door, too"),
        (["Tap tap tap", BREAD], ["The noon bread!", " ".join(BREAD.split())], 55, "words from here and there"),
        (["Fetch! Tap tap!", BREAD], [MIX, " ".join(BREAD.split())], 55, "the finder saw some of it here, too")):
    got, marks, _n = page_of(seen, copies, apart=apart)
    check(got and got[0] == copies[0], f"the copy stays: {why} ({got}, {marks})")
got = checks.in_the_wrong_piece({1: (L("Tap tap tap"), L(MIX), L(MIX), [2]), 2: (L(BREAD), L("Ring the bell!"), L("Ring the bell!"), [1])})
check(got.get(1, 0) == 0, f"the copy stays: next door those words are not said any more, they would leave the page ({got})")
for text, a, b, want in ((FETCH + D, FETCH, D, True), (D + FETCH, FETCH, D, True), (FETCH, FETCH, D, False), (FETCH + NEXT, FETCH, D, False), (FETCH, FETCH, "", False)):
    check(checks._both(L(text), L(a), L(b)) is want, f"is a text these two, one behind the other ({text!r}, {a!r}, {b!r})")
# (the pairs of letters of a short sentence are found all over a long text: that text does not say it)
FAR = "Weather for the week: fresh wind, chilly at night, a late thaw, ladies' day at the pier, dry on Sunday, then rain."
check(checks._shared(L(FAR), L(FETCH)) >= checks.GUESS_SHARED * len(L(FETCH)) and not checks._stands_in(L(FAR), L(FETCH)), "letters scattered over a long text are no sentence in it")
got = checks.in_the_wrong_piece({1: (L(ROOF), L(ROOF), L(ROOF), [2]), 2: (L(FETCH), L("on the roof?!"), L("on the roof?!"), [1]), 3: (L(FAR), L(FAR), L(FAR), [])})
check(got == {2: None}, f"… so the lost sentence is known as lost ({got})")
for text, seen, want, why in (
        ("Well then. " + FETCH + " " + NEXT, FETCH, True, "in the middle of a longer one"), (NEXT + " We fetoh a laddcr!", FETCH, True, "… a letter read otherwise here and there"),
        (FETCH, FETCH, True, "the same"), (NEXT, FETCH, False, "another sentence"), ("", FETCH, False, "no text")):
    check(checks._stands_in(L(text), L(seen)) is want, f"does a text say it: {why}")
for src, a, b, c in (("ja", "玄関にあるのは母の傘です", "先生が探していた鍵はこれですね", "もう行きましょう"), ("zh-hans", "这里太冷了，我不去！", "王小明，等一下！", "伞在我这里"),
                     ("ko", "열쇠 어디 있어?!", "주전자가 끓고 있잖아!", "그럼 뛰어!"), ("ru", "Где мои ключи?!", "Чайник уже кипит!", "Тогда беги!"),
                     ("fr", "C'est le dernier clou !", "On peut sécher les bottes ici...", "Bon voyage, Martine.")):
    got = page_of([a, b, c], [b, c, a], src)
    check(got[0] == [a, b, c] and not any(got[1]), f"… in {src} ({got})")
for seen, copies, why in (
        (["Quiet!", "Quiet!"], ["Quiet!", "Quiet!"], "two balloons that say the same"),
        (["Quiet!", "Quiet!", A], ["Quiet!", "Quiet!", A], "… beside another one"),
        (["Clop", "Clap"], ["Clap", "Clap"], "a sound the finder misread, the same one drawn beside it"),
        (["AMMA", "Anna!"], ["ANNA", "Anna!"], "a name on a sign, and a balloon that calls it"),
        ([A, B], [A, "We can try both bears of roots by the store."], "a line read otherwise"),
        (["Tap tap", A], ["Whoosh! Who is there?", A], "a line the finder did not see at all"),
        (["Yes", "Yes, dear, I am coming."], ["Yes", "Yes, dear, I am coming."], "one text begins with the other")):
    got, marks, _n = page_of(seen, copies, apart=55)
    check(got == copies and not any(marks), f"no copy is moved: {why} ({got}, {marks})")
check(page_of(["Hallo", "", "!!!"], ["Hallo", "Hallo", "???"])[0] == ["Hallo", "Hallo", "???"], "a piece without letters in the finder's reading takes its copy as before")
# … and copies that are only partly another piece's, pieces read badly by the finder, balloons of marks only
KNOW, KNEW, LONG = "I know. Nothing to explane.", "I know. Nothing to explain.", "We can dry both pairs of boots by the stove before the evening is over."
TWICE = "The wind rose. The light went out."
for seen, copies, want, back, why in (
        ([KNOW, LONG], [KNEW + " " + LONG, LONG], [KNEW, LONG], [0, 0], "its own text with a slip of the finder's, and the longer one next door: only that goes, no mark"),
        ([KNOW, LONG], [LONG + " " + KNEW, LONG], [KNEW, LONG], [0, 0], "… the other way round"),
        ([TWICE + " " + TWICE, A], [TWICE, TWICE], [TWICE, A], [0, 1], "a text the finder read twice over: the piece's own copy is as good as the one that gives way"),
        (["Back to bed! Go!", "Zooom", D], ["Zium!", "And now you are awake again? Back to bed! Go!", D], ["And now you are awake again? Back to bed! Go!", "Zooom", D], [0, 1, 0], "the finder missed some of the words"),
        (["!!!", A, B], [A, "!!!", B], ["!!!", A, B], [1, 0, 0], "a balloon of marks only exchanged with its neighbour"),
        (["!!!", A, B], [A, B, "?!"], ["!!!", A, B], [1, 0, 0], "… and in a row"),
        (["!!!", A], [A, A], [A, A], [0, 0], "… its copy stays where the other piece has its text")):
    for apart in (200, 55):
        got, marks, _n = page_of(seen, copies, apart=apart)
        check(got == want and marks == [bool(x) for x in back], f"every text at its own place: {why} ({got}, {marks})")
got, marks, _n = page_of(["什么？你是谁？", "谁在那儿？是我。"], ["什么？你是谁？", "什么？你是谁？"], "zh-hans")
check(got == ["什么？你是谁？", "谁在那儿？是我。"] and marks == [False, True], f"a short line in Chinese said twice, one nowhere ({got}, {marks})")
long = ["word%d and some more of it, " % i * 30 for i in range(3)]
check(page_of(long, long[1:] + long[:1])[0] == [" ".join(x.split()) for x in long[1:] + long[:1]], "texts of more than READ_MOST letters are not compared")
import time  # noqa: E402
many = ["Line %d of a very full page, number %d." % (i, i * 7919) for i in range(150)]
t0 = time.process_time()
check(page_of(many, many)[0] == many and time.process_time() - t0 < 20, "150 pieces, all right: nothing moves, and it takes no time to speak of (%.1f s)" % (time.process_time() - t0))
check(translate._in_close_up({"bbox": [10, 10, 50, 50]}, [[59, 10, 90, 50]]) and not translate._in_close_up({"bbox": [10, 10, 50, 50]}, [[60, 10, 90, 50]])
      and not translate._in_close_up({"bbox": [10, 10, 50, 50]}, [None, "x", [20, 20, 20, 30], [1, 2]]) and not translate._in_close_up({}, []), "the close-up = the box and 10 px round it")
# ---- a copy that breaks a word or a sentence off which the finder read whole: checks.cut_short gives the letters back. Made-up lines; seen on
# eight real pages 12-30 (a sentence cut to two of its letters, a word without its end)
def cut(copy, finder, others=(), sep=" "):
    return checks.cut_short(copy, finder, [L(t) for t in others], sep)


BAKER = "Did the baker's daughter mend that lantern already?"
for copy, finder, sep, want, why in (
        ("Did the baker's daughter mend that lant already?", BAKER, " ", BAKER, "a word without its end"),
        ("Did the baker's daughter end that lantern already?", BAKER, " ", BAKER, "… without its first letter"),
        ("Did the baker's daughter mend that lantern alrea", BAKER, " ", BAKER, "… the last word, and its mark with it"),
        ("Did the baker's daugh mend that lantern alrea", BAKER, " ", BAKER, "… two of them"),
        ("DID THE BAKER'S DAUGHTER MEND THAT LANTER ALREADY?", BAKER, " ", BAKER.upper(), "… in the copy's capitals"),
        ("Did the baker's daughter mend this lant already?", BAKER, " ", "Did the baker's daughter mend this lantern already?", "… a word read otherwise beside it stays as copied"),
        ("Bring the ladd quickly", "Bring the ladder, quickly", " ", "Bring the ladder, quickly", "… the comma went with it"),
        ("Bring the ladd, quickly", "Bring the ladder! quickly", " ", "Bring the ladder, quickly", "… the copy's own mark stays"),
        ("Bring the ladd he said", "Bring the ladder,\" he said", " ", "Bring the ladder, he said", "… but not a quote's mark, which can open one too"),
        ("Ho Hopla", "Hopla Hopla", " ", "Hopla Hopla", "… the first of two words that are one"),
        ("I don wear hats.", "I don't wear hats.", " ", "I don't wear hats.", "… from the apostrophe on"),
        ("Der Wagen steht im Schu", "Der Wagen steht im Schuppen.", " ", "Der Wagen steht im Schuppen.", "German"),
        ("Не забудь фона", "Не забудь фонарь!", " ", "Не забудь фонарь!", "Russian"),
        ("우산을 어디에 두었", "우산을 어디에 두었더라?", " ", "우산을 어디에 두었더라?", "Korean"),
        ("ш", "шляпа...", " ", "шляпа...", "one word, only its first letter left"),
        ("Шля 7 ?...", "Шляпник ?...", " ", "Шляпник ?...", "a word cut short and a digit nobody drew: the finder's text"),
        ("はやくかさをてよ。", "はやくかさをもってよ。", "", "はやくかさをもってよ。", "Japanese: two letters"),
        ("はやくかさをって！", "はやくかさをもって！", "", "はやくかさをもって！", "… one letter"),
        ("ガタ", "ガタン", "", "ガタン", "… a sound"),
        ("…が呼んでいる!", "…誰が呼んでいる!", "", "…誰が呼んでいる!", "… the first letter, behind the dots"),
        ("傘を忘れた人がいただよ。", "傘かさを忘れた人がいたんだよ。", "", "傘を忘れた人がいたんだよ。", "… without the small kana beside a kanji"),
        ("雨だ傘だ」", "雨だよ「傘だ」", "", "雨だよ「傘だ」", "… and the mark behind it"),
        ("雨", "雨伞…", "", "雨伞…", "Chinese: one of two letters, and the dots"),
        ("这把雨伞慢用。", "这把雨伞慢慢用。", "", "这把雨伞慢慢用。", "… a character said twice in earnest"),
        ("這把雨傘慢用。", "这把雨伞慢慢用。", "", "這把雨傘慢慢用。", "… the copy's own characters stay (Traditional)"),
        ("别担心，修他我", "别担心，修伞交给我！", "", "别担心，修伞交给我！", "most of a sentence: the finder's text"),
        ("!", "Balthazar", " ", "Balthazar", "a mark only, for a word drawn large")):
    got = cut(copy, finder, sep=sep)
    check(got == want, f"what the copy cut short comes back: {why} ({got!r})")
for copy, finder, others, sep, why in (
        (BAKER, BAKER, (), " ", "read alike twice"),
        (BAKER, "Did the bakers daughtter memd that lantern allready?", (), " ", "the finder's slips inside words"),
        ("Did the baker's daughter mind that lantern already?", BAKER, (), " ", "a letter read otherwise"),
        ("Diese Schuppen sind leer.", "Dieses Schuppen sind leer.", (), " ", "the next word's first letter, read twice"),
        ("Stop there", "Stopp tthere", (), " ", "a letter said again beside itself"),
        ("No, the ladder!", "Nooo, the ladder!", (), " ", "… three of them"),
        ("Haha, the ladder!", "Hahahaha, the ladder!", (), " ", "a laugh drawn out"),
        ("The ladder!", "The ladderl", (), " ", "the mark read as a letter"),
        ("Keep walkin' east", "Keep walking east", (), " ", "… an apostrophe that stands for a letter"),
        ("¡Una escalera!", "¡Una escalerai", (), " ", "… the last one"),
        ("¡Escalera!", "iEscalera!", (), " ", "… the one in front"),
        ("I was looking for the lad...", "I was looking for the ladder", (), " ", "a line that is drawn breaking off"),
        ("Never touch", "Never disassemble", (), " ", "a word read otherwise"),
        ("Never dismal", "Never disassemble", (), " ", "… and shorter, with nearly all of its letters"),
        ("Take the lad nine wide roads east", "Did the ladder go under our old boat", (), " ", "a text read otherwise: no mix of the two"),
        ("Take the lad down nine roads", "Move the ladder over that fence", (), " ", "… with as many words"),
        ("别修他你", "别修伞交给我！", (), "", "… and shorter, two letters its own"),
        ("雨がふるから戸をしめう。", "雨がふるから窓をしめよう。", (), "", "a letter left out and another one read otherwise, in a script without spaces"),
        ("傘を忘れた犬は", "傘かさを忘わすれた人ひとは", (), "", "small kana beside every kanji are no letters left out"),
        ("The rain stopped. Nobody came.", "The rain stopped. Nobody came. The rain stopped. Nobody came.", (), " ", "a text the finder found twice"),
        ("ザブ", "ザブザブザブ", (), "", "a sound the finder says more often"),
        ("ぬれるよ", "ぬれるるよ", (), "", "Japanese: a letter said again beside itself"),
        ("なーんだ", "ななんだ", (), "", "… a sound drawn out"),
        ("えー傘", "え一傘", (), "", "… its mark read as a letter"),
        ("傘を忘れた", "傘かさを忘れた", (), "", "… the small kana that say how a kanji is read"),
        ("傘を忘れた人", "傘かさを忘わすれた人ひと", (), "", "… of every kanji: nearly half of the finder's letters"),
        ("BROLLY", "BROLLYnx傘", (), "", "Latin letters the finder found in a Japanese text"),
        ("傘売り場BROLLY", "傘売り場BROLbnLY", (), "", "… inside a word"),
        ("修伞他我", "修伞交给我收下好意思", ("收下好意思",), "", "the rest stands in another piece"),
        ("Ladd 7", "Ladder under the bridge", ("under the bridge",), " ", "… with spaces"),
        ("?!", "Balthazar", ("Balthazar!",), " ", "a mark only, and the word stands in another piece"),
        ("!!!", "llIl", (), " ", "marks read as letters"),
        ("...", "Balthazar", (), " ", "dots only: no letters to be seen there"), ("⋯⋯", "雨伞在这里啊", (), "", "… Chinese"),
        ("In to the barn with all of the wet hay tonight", "Into the barn with all of of the wet hay tonight", (), " ", "a word parted in two, and as many words in all: nothing is cut short"),
        ("우산을 두고 온 것 같은데 다시 가서 찾아 봐야겠어", "우산을 두고온 것 같은데 다시 가서 찾아 봐 야겠어요", (), " ", "… Korean, whose blanks the two often set otherwise"),
        ("", "Balthazar", (), " ", "no copy"), ("Balthazar", "", (), " ", "the finder has no text here"),
        ("Balthazar " * 60, "Balthazars " * 60, (), " ", "more than READ_MOST letters are not compared")):
    got = cut(copy, finder, others, sep)
    check(got == copy, f"the copy stays: {why} ({got!r})")
got, marks, n = page_of(["Did you mend the lantern?", "Шляпник ?...", "Come in."], ["Did you mend the lant", "Шля 7 ?...", "Come in."])
check(got == ["Did you mend the lantern?", "Шляпник ?...", "Come in."] and marks == [True, True, False] and n == 0, f"a page: the letters are back, and the lines are marked as read once only there ({got}, {marks})")
got, marks, _n = page_of(["别担心，修伞交给我！", "雨伞…"], ["别担心，修他我", "雨"], "zh-hans")
check(got == ["别担心，修伞交给我！", "雨伞…"] and marks == [True, True], f"… Chinese ({got}, {marks})")
# ---- the app's own reader has read the place, too (the layout's "reader_saw", qwen_merge.merge_page): where it says exactly what the finder says, the copy is wrong
def third(copy, seen, reader, src="ja", more=None):   # -> (the line, is it marked "Check", the number of lines changed)
    pieces = [(seen, reader)] + ([more] if more else [])
    blocks = [{"id": i, "kind": "text", "bbox": [200 - 60 * i, 20, 250 - 60 * i, 160], "bubble": 0, "found": True, "src": s} for i, (s, _r) in enumerate(pieces, 1)]
    sep = translate.langs.source(src).joiner
    page = {"w": 400, "h": 300, "src": src, "bubbles": [{"bbox": [60, 10, 210, 170]}], "blocks": blocks,
            "units": [{"id": 1, "blocks": [b["id"] for b in blocks], "bubble": 0, "kind": "text", "bbox": [60, 10, 210, 170], "src": sep.join(b["src"] for b in blocks)}]}
    page["reader_saw"] = reader if isinstance(reader, list) else [{"blocks": [i], "src": r} for i, (_s, r) in enumerate(pieces, 1) if r is not None]
    n = translate.apply_piece_reading(page, {1: copy}, src)
    u = page["units"][0]
    assert len(blocks) > 1 or blocks[0]["src"] == u["src"]
    return u["src"], bool(u.get("put_back")), n


SEEN = "窯の火を\n消してくる"
for copy, seen, reader, src, more, want, why in (
        ("窯の火を見てくる", SEEN, "窯の火を消してくる", "ja", None, ("窯の火を消してくる", False), "the finder's text stays, two of three agree: no \"Check\""),
        ("窯の火を見てくる", SEEN, "窯の火を消してくろ", "ja", None, ("窯の火を見てくる", True), "the reader says a third thing: the copy stays, marked \"Check\""),
        ("窯の火を見てくる", SEEN, "窯の火を見てくる", "ja", None, ("窯の火を見てくる", False), "the reader says what the copy says: the copy"),
        ("窯の火を見てくる", SEEN, None, "ja", None, ("窯の火を見てくる", False), "no reader's text (an older layout): the copy, as before"),
        ("窯の火を見てくる", SEEN, "", "ja", None, ("窯の火を見てくる", False), "... an empty one"),
        ("窯の火を見てくる", SEEN, 5, "ja", None, ("窯の火を見てくる", False), "... a number in a damaged layout"),
        ("パンをたべる", "ハンをたへる", "ハンをたへる", "ja", None, ("パンをたべる", False), "only marks on kana differ: the copy"),
        ("窯の火を、消してくる！", SEEN, "窯の火を消してくる", "ja", None, ("窯の火を、消してくる！", False), "the same letters: the copy with its marks, no \"Check\""),
        ("내일 방을 구울게", "내일 빵을\n구울게", "내일 빵을 구울게", "ko", None, ("내일 빵을 구울게", False), "Korean: one letter, the spaces stay"),
        ("她把麵包賣了", "她把麵包\n買了", "她把麵包買了", "zh-hant", None, ("她把麵包買了", False), "Chinese, Traditional"),
        ("她把面包卖了", "她把面包\n买了", "她把面包买了", "zh-hans", None, ("她把面包买了", False), "... Simplified"),
        ("她把面包卖了", "她把面包\n买了", "她把面包卷了", "zh-hans", None, ("她把面包卖了", True), "three texts in Simplified Chinese: the copy stays, marked"),
        ("她把麵包賣了", "她把麵包\n買了", "她把麵包捲了", "zh-hant", None, ("她把麵包賣了", False), "... in Traditional Chinese: no mark"),
        ("Bake the head now", "Bake the\nbread now", "Bake the bread now", "en", None, ("Bake the head now", False), "a spelled script: the copy, as before"),
        ("窯の火を見てくるすぐ戻る", SEEN, "窯の火を消してくる", "ja", ("すぐ戻る", "すぐ戻る"), ("窯の火を消してくるすぐ戻る", False), "a line of two blocks, both read by the reader"),
        ("Bake the head now", "Bake the\nbread now", "Bake the broad now", "en", None, ("Bake the head now", False), "... three texts in a spelled script: no mark"),
        ("내일 방을 구울게", "내일 빵을\n구울게", "내일 봉을 구울게", "ko", None, ("내일 방을 구울게", False), "three texts in Korean: no mark"),
        ("내일 방을 구울게 언니", "내일 빵을\n구울게 언니", "내일 빵을 구울개 언니", "ko", None, ("내일 방을 구울게 언니", True), "... but the reader has the finder's word where the copy has another: marked, the copy stays"),
        ("她把麵包賣了再回家", "她把麵包\n買了再回家", "她把麵包買了再回冢", "zh-hant", None, ("她把麵包賣了再回家", True), "... in Traditional Chinese"),
        ("窯の火を見てくるすぐ戻る", SEEN, "窯の火を消してくる", "ja", ("すぐ戻る", "すぐ帰る"), ("窯の火を見てくるすぐ戻る", True), "two blocks, the reader has one of them otherwise: a third text"),
        ("窯の火を見てくるすぐ戻る", SEEN, "窯の火を消してくる", "ja", ("すぐ戻る", None), ("窯の火を見てくるすぐ戻る", False), "... one of them not: the copy"),
        ("窯の火を見てくる", "窯の火を", [{"blocks": [1, 2], "src": "窯の火を消してくる"}], "ja", ("消してくる", None), ("窯の火を消してくる", False), "the reader has one block where the finder boxed each row"),
        ("내일 빵을 구울게", "내일 빵을", [{"blocks": [1, 2], "src": "내일빵을 나눌게"}], "ko", ("나눌게", None), ("내일 빵을 나눌게", False), "... in Korean, the finder's spaces"),
        ("窯の火を見てくる", "窯の火を", [{"blocks": [1, 2], "src": "窯の火を貸してくる"}], "ja", ("消してくる", None), ("窯の火を見てくる", True), "... with a third text: the copy stays, marked"),
        ("窯の火を見てくる", "窯の火を", [{"blocks": [1], "src": "窯の火を消してくる"}], "ja", ("消してくる", None), ("窯の火を消してくる", False), "its block covers the first row only, its text is the whole line's"),
        ("窯の火を見てくる", "窯の火を", [{"blocks": [1], "src": "窯の人を"}], "ja", ("消してくる", None), ("窯の火を見てくる", False), "it read the first row only, otherwise: that says nothing about the line"),
        ("窯の火を見てくる", SEEN, [{"blocks": [1, 9], "src": "窯の火を消してくるすぐ戻る"}], "ja", None, ("窯の火を見てくる", False), "its text holds another line's words, too: no mark"),
        ("窯の火を見てくる", SEEN, [None, {"blocks": None, "src": "x"}, {"blocks": [1]}, {"src": "窯"}, {"blocks": ["1", None], "src": 5}], "ja", None, ("窯の火を見てくる", False), "a damaged list: none")):
    got = third(copy, seen, reader, src, more)
    check(got[:2] == want, f"a third reading: {why} ({got})")
check(third("窯の火を見てくる", SEEN, "窯の火を消してくる")[2] == 1 and third("窯の火を見てくる", "窯の火を消してくる", "窯の火を消してくる")[2] == 0, "... the line says what the finder saw: none changed")



def as_one(copies, seen, reader, src="ko", blocks=None, held=None):   # lines one under the other that the reader took for one text -> [(the line, is it marked "Check")]
    held = held or [[i] for i in range(1, len(seen) + 1)]
    page = {"w": 600, "h": 900, "src": src, "bubbles": [], "blocks": [{"id": i, "kind": "text", "bbox": [40, 100 * i, 440, 100 * i + 50], "bubble": None, "found": True, "src": seen[n] if i == ids[0] else ""}
                                                                      for n, ids in enumerate(held) for i in ids],
            "units": [{"id": n, "blocks": ids, "bubble": None, "kind": "text", "bbox": [40, 100 * ids[0], 440, 100 * ids[-1] + 50], "src": seen[n - 1]} for n, ids in enumerate(held, 1)],
            "reader_saw": [{"blocks": blocks or list(range(1, len(seen) + 1)), "src": reader}]}
    translate.apply_piece_reading(page, dict(enumerate(copies, 1)), src)
    return [(u["src"], bool(u.get("put_back"))) for u in page["units"]]


ROWS, SLIP = ["내일은 일찍", "빵을 굽고", "모레는 쉰다"], ["내일은 일찍", "방을 굽고", "모레는 쉰다"]
for copies, seen, reader, src, more, want, why in (
        (SLIP, ROWS, "내일은 일찍 빵을굽고 모레는 쉰다", "ko", {}, ROWS, "it says what the finder says in all of them: the finder's line stays"),
        (["내일은 일직", "방을 굽고", "모레는 쉰다"], ROWS, "내일은 일찍 빵을 굽고 모레는 쉰다", "ko", {}, ROWS, "... two of them copied wrong"),
        (SLIP, ROWS, "내일은 일찍 방을 굽고 모레는 쉰다", "ko", {}, SLIP, "it says what the copy says: the copy"),
        (SLIP, ROWS, "내일은 일찍 빵을 굽고 모래는 쉰다", "ko", {}, SLIP, "it has another of the lines otherwise: the copy, as before"),
        (SLIP, ROWS, "빵을 굽고 내일은 일찍 모레는 쉰다", "ko", {}, SLIP, "... the lines in another order"),
        (SLIP, ROWS, "내일은 일찍 빵을 굽고", "ko", {}, SLIP, "... a line less than its blocks"),
        (SLIP, ROWS, "내일은 일찍 빵을 굽고 모레는 쉰다", "ko", {"blocks": [1, 2, 3, 9]}, SLIP, "... a block that is no line's"),
        (SLIP, ROWS, "내일은 일찍 빵을 굽고 모레는 쉰다", "ko", {"blocks": [1, 2, 3], "held": [[1], [2], [3, 4]]}, SLIP, "... a part of a line"),
        (["朝いちばんに", "窯の火を見てくる"], ["朝いちばんに", "窯の火を消してくる"], "朝いちばんに窯の火を消してくる", "ja", {}, ["朝いちばんに", "窯の火を消してくる"], "Japanese"),
        (["朝いちばんに", "パンをたべる"], ["朝いちばんに", "ハンをたへる"], "朝いちばんにハンをたへる", "ja", {}, ["朝いちばんに", "パンをたべる"], "... only marks on kana differ: the copy"),
        (["朝いちばんに", "窯の火を見てくる"], ["朝いちばんに", "窯の火を消してくる"], "朝いちばんに窯の火を貸してくる", "ja", {}, ["朝いちばんに", "窯の火を見てくる"], "... a third text over two lines: the copy, no mark of its own"),
        (["明天一早", "她把面包卖了"], ["明天一早", "她把面包买了"], "明天一早她把面包买了", "zh-hans", {}, ["明天一早", "她把面包买了"], "Chinese, Simplified"),
        (["Early tomorrow", "bake the head"], ["Early tomorrow", "bake the bread"], "Early tomorrow bake the bread", "en", {}, ["Early tomorrow", "bake the head"], "a spelled script: the copy"),
        (["夜はパンを", "焼いて朝は休む", "窯を見てくる"], ["夜はパンを", "焼いて朝は休む", "窯を消してくる"], "夜はパンを焼いて朝は休む窯を消してくる", "ja", {}, ["夜はパンを", "焼いて朝は休む", "窯を消してくる"], "the last of three")):
    got = as_one(copies, seen, reader, src, **more)
    check(got == [(t, False) for t in want], f"the reader took several lines for one text: {why} ({got})")

for copies, seen, n, why in (   # n: the line whose copy must stay; in the other one the word stands twice, marked "Check", as where nothing else was read
        (["내일은 일찍 빵을", "굽고 모레는 쉰다", "가게 문을 닫고"], ["내일은 일찍", "빵을 굽고 모레는 쉰다", "가게 문을 닫고"], 0, "the finder put a word to the line below"),
        (["내일은 일찍", "빵을 굽고 모레는 쉰다", "가게 문을 닫고"], ["내일은 일찍 빵을", "굽고 모레는 쉰다", "가게 문을 닫고"], 1, "... to the line above"),
        (["내일은 일찍", "빵을 굽고 모래는 쉰다", "가게 문을 닫고"], ["내일은 일찍 빵을", "굽고 모레는 쉰다", "가게 문을 닫고"], 1, "... and a letter is read otherwise")):
    got = as_one(copies, seen, " ".join(seen))
    check(got[n] == (copies[n], False) and got[1 - n][1] and got[2] == (seen[2], False), f"one text over several lines does not say where a line ends: {why}, the copy stays ({got})")
got = as_one(["내일은 일찍 빵을", "굽고 모레는 쉰다", "가게 물을 닫고"], ["내일은 일찍", "빵을 굽고 모레는 쉰다", "가게 문을 닫고"], "내일은 일찍 빵을 굽고 모레는 쉰다 가게 문을 닫고")
check(got[0] == ("내일은 일찍 빵을", False) and got[2] == ("가게 문을 닫고", False), f"... a third line with a wrong letter takes the finder's text all the same ({got})")
got = as_one(["내일은 일찍", "내일은 일찍 빵을 굽고", "모레는 쉰다"], ROWS, "내일은 일찍 빵을 굽고 모레는 쉰다")
check([t for t, _c in got] == ROWS, f"... a copy that says the line above along is no moved end: the finder's text ({got})")


# (the finder's letters went back into the copy, and the reader says what the copy says: the copy stays as it came, the mark too. Not where both can have missed a row)
ROW = "朝いちばんに\n窯の火を消して\nすぐ戻ってくる"
for copy, seen, reader, src, more, want, why in (
        ("明天我来买面包", "明天天我来买\n面包", "明天我来买面包", "zh-hans", None, "明天我来买面包", "a character the finder saw twice"),
        ("明天我来买面包", "明天天我来买\n面包", "明天我来买", "zh-hans", None, "明天天我来买面包", "... the reader has a word less: the finder's letter is back, as before"),
        ("明天我来买面包", "明天天我来买\n面包", None, "zh-hans", None, "明天天我来买面包", "... no reader's text: as before"),
        ("トマトを、たべる！", "トッマトを\nたべる", "トマトをたべる", "ja", None, "トマトを、たべる！", "a small kana; the copy with its marks"),
        ("明天一早她去买面包", "明天一早\n小王和小李的\n她去买面包", "明天一早她去买面包", "zh-hans", None, "明天一早她去买面包", "a row that only the finder has, between two that all have"),
        ("내일은 일찍 빵을 굽자", "내일은 일찍\n그러면 혹시\n빵을 굽자", "내일은일찍 빵을굽자", "ko", None, "내일은 일찍 빵을 굽자", "... Korean, the copy's spaces"),
        ("她明天去買麵包", "她明天那麼就是去\n買麵包", "她明天去買麵包", "zh-hant", None, "她明天去買麵包", "... Traditional Chinese"),
        ("朝いちばんに窯の火を消して", ROW, "朝いちばんに窯の火を消して", "ja", None, "朝いちばんに窯の火を消してすぐ戻ってくる", "the last row is in neither of them: it is back, as before"),
        ("窯の火を消してすぐ戻ってくる", ROW, "窯の火を消してすぐ戻ってくる", "ja", None, "朝いちばんに窯の火を消してすぐ戻ってくる", "... the first row"),
        ("窯の火を消して", ROW, "窯の火を消して", "ja", None, "朝いちばんに窯の火を消してすぐ戻ってくる", "... both of them"),
        ("朝いちばんに窯の火を消して", "朝いちばんに\n窯の火を消して", "朝いちばんに窯の火を消して", "ja", ("すぐ戻ってくる", None), "朝いちばんに窯の火を消してすぐ戻ってくる", "... a block of its own that the reader did not read"),
        ("朝いちばんに窯の火を消して", "朝いちばんに", [{"blocks": [1, 2], "src": "朝いちばんに窯の火を消して"}], "ja", ("窯の火を消してすぐ戻ってくる", None), "朝いちばんに窯の火を消してすぐ戻ってくる", "... and one the reader's block only touches"),
        ("窯の火を窯の火を消してくる", SEEN, "窯の火を窯の火を消してくる", "ja", None, "窯の火を窯の火を消してくる", "words the copy says twice, and so does the reader"),
        ("窯の火を窯の火を消してくる", SEEN, "窯の火を消してくる", "ja", None, "窯の火を消してくる", "... the reader has them once: once"),
        ("窯の火を窯の火を消してくる", SEEN, "窯の火を消してくろ", "ja", None, "窯の火を消してくる", "... the reader says a third thing: once"),
        ("パンが六時焼けまでたよ取りにて来ね", "パンが焼けたよ\n六時までに\n取りに来てね", "パンが焼けたよ六時までに取りに来て", "ja", None, "パンが焼けたよ六時までに取りに来てね", "a muddle that the reader does not have: the finder's text, as before"),
        ("六時パンが焼けまでにたよ取りに来てね", "パンが焼けたよ\n六時までに\n取りに来てね", "六時パンが焼けまでにたよ取りに来てね", "ja", None, "六時パンが焼けまでにたよ取りに来てね", "all of the finder's letters in another order, and the reader has that order too"),
        ("Bake it now", "Bake it very soon right now", "Bake it now", "en", None, "Bake it very soon right now", "a spelled script: the finder's words are back, as before")):
    got = third(copy, seen, reader, src, more)
    check(got[:2] == (want, True), f"the finder's letters went back, the reader agrees with the copy: {why} ({got})")

got = third("Пекарня відкриється з травня.", "Пекарня відкриється\n3 травня.", None, "uk")
check(got[:2] == ("Пекарня відкриється 3 травня.", True), f"a day's number taken for a letter goes back, the line is marked ({got})")
got = third("Пекарня відкриється 3 травня.", "Пекарня відкриється\n3 травня.", None, "uk")
check(got[:2] == ("Пекарня відкриється 3 травня.", False), f"... read right: no mark ({got})")
got = third("Dùng mở cửa lò nướng bánh!", "Đừng mở cửa\nlò nướng bánh!", None, "vi")
check(got[:2] == ("Dùng mở cửa lò nướng bánh!", True), f"a not that the copy has lost: the copy stays, the line is marked ({got})")
got = third("Đừng mở cửa lò nướng bánh!", "Dùng mở cửa\nlò nướng bánh!", None, "vi")
check(got[:2] == ("Đừng mở cửa lò nướng bánh!", False), f"... a not that only the copy has: no mark, as before ({got})")


def side_by_side(copies, seen, readers, src="ja"):   # lines beside each other in one picture, each with the reader's text -> the lines
    page = {"w": 900, "h": 400, "src": src, "bubbles": [], "blocks": [{"id": i, "kind": "text", "bbox": [90 * i, 40, 90 * i + 60, 340], "bubble": None, "found": True, "src": t} for i, t in enumerate(seen, 1)],
            "units": [{"id": i, "blocks": [i], "bubble": None, "kind": "text", "bbox": [90 * i, 40, 90 * i + 60, 340], "src": t} for i, t in enumerate(seen, 1)],
            "reader_saw": [{"blocks": [i], "src": t} for i, t in enumerate(readers, 1)]}
    translate.apply_piece_reading(page, dict(enumerate(copies, 1)), src)
    return [u["src"] for u in page["units"]]


TWO = ["朝いちばんに窯の火を消してくる", "六時までにパンを取りに来てね"]
for copies, readers, why in (([TWO[1], TWO[0]], [TWO[1], TWO[0]], "two copies exchanged"), ([TWO[1], TWO[1]], [TWO[1], TWO[1]], "one line's text in both"),
                             ([TWO[0] + TWO[1], TWO[1]], [TWO[0] + TWO[1], TWO[1]], "the next line's words behind its own"), ([TWO[1] + TWO[0], TWO[1]], [TWO[1] + TWO[0], TWO[1]], "... before them")):
    got = side_by_side(copies, TWO, readers)
    check(got == TWO, f"words of another line do not come back in because the reader has them too: {why} ({got})")
LATE = ["ほんとうに焼けましたか", "トン"]
got = side_by_side(["トン" + LATE[0], "トン"], LATE, ["トン" + LATE[0], "トン"])
check(got == LATE, f"... a sound of two letters drawn beside it ({got})")

KEPT, translate.checks.THREE_TEXTS = translate.checks.THREE_TEXTS, ("ko",)
check(third("窯の火を見てくる", SEEN, "窯の火を貸してくる")[:2] == ("窯の火を見てくる", False) and third("窯の火を見てくる", SEEN, "窯の火を消してくる")[:2] == ("窯の火を消してくる", False)
      and third("내일 빵을 구울게", "내일 빵을 나눌게", "내일 방을 나눌게", "ko")[:2] == ("내일 빵을 구울게", True), "the mark for three texts is a list of languages: Korean alone")
translate.checks.THREE_TEXTS = KEPT
check(third("朝に見てくる", "朝になったら窯の火を\n消してくる", "朝になったら窯の火を消してくる")[:2] == ("朝になったら窯の火を消してくる", True), "the finder's text goes back without a mark of its own, but a mark for another reason (the copy left words out) stays")
KEPT, translate.checks.THIRD_MARK = translate.checks.THIRD_MARK, True
check(third("窯の火を見てくる", SEEN, "窯の火を消してくる")[:2] == ("窯の火を消してくる", True) and third("窯の火を見てくる", SEEN, "窯の火を見てくる")[:2] == ("窯の火を見てくる", False), "... its own mark switched on: marked, no other line")
translate.checks.THIRD_MARK = KEPT

# ---- a faint text off balloons with two different readings is a guess twice over: it stays as drawn (an artist's tiny signature)


def faint(copy, seen="Fern", **kw):
    page = {"finder": "fast", "w": 400, "h": 200, "blocks": [{"id": 1, "bbox": [60, 90, 300, 150], "found": True, "src": seen}],
            "units": [{"id": 1, "kind": "text", "bubble": None, "blocks": [1], "bbox": [60, 90, 300, 150], "src": seen, "faint": True, **kw}]}
    translate.apply_piece_reading(page, {1: copy}, "en")
    return page["units"][0]


u = faint("Queen of Diamonds")
check(u.get("low") is True and u.get("keep_why") == "faint" and translate.keep_default(u, {}) is True, f"faint, read as two different texts: kept as drawn ({u})")
check(translate.keep_default({**u, "keep": False}, {}) is False, "… until a person switches it to translate")
for copy, kw, why in (("Queen of Diamonds", {"faint": False}, "letters that show"), ("Queen of Diamonds", {"bubble": 0}, "in a balloon"), ("Queen of Diamonds", {"kind": "sfx"}, "a sound"),
                      ("Queen of Diamonds", {"hand": True}, "a text box a person added"), ("FERN!", {}, "both readings the same"), ("Ferns", {}, "nearly the same"), ("", {}, "no second reading")):
    u = faint(copy, **kw)
    check("keep_why" not in u and not u.get("low"), f"not kept for being faint: {why} ({u})")
for copy, seen, why in (("え？", "え", "one letter, read alike twice"), ("えっ", "え", "… or with a small one behind it"),
                        ("Nobody had been in the old house for years", "Naboby hed 6een im tne olb", "too long for a name: a line of the story")):
    u = faint(copy, seen)
    check("keep_why" not in u and not u.get("low"), f"not kept for being faint: {why} ({u})")
check(faint("Queen of Diamonds", keep_why="logo")["keep_why"] == "logo", "a reason the reader gave stays")
# ---- tiny lettering (a message on a drawn phone, a sign far off): a reader makes up a likely text there, so it needs both readings
def small(copies, seen, px=8, src="en", **kw):
    """Lines of the finder's one above the other, each in a box for letters of `px` pixels -> the units after the second reading (None in `copies`: no answer for that line)."""
    page, y = {"finder": "fast", "w": 900, "h": 900, "blocks": [], "units": []}, 10
    for i, t in enumerate(seen, 1):
        side = (px * px * len(checks._read_letters(t)) / 4) ** 0.5
        box = [20, y, 20 + 4 * side, y + side]
        y += side + 200
        page["blocks"].append({"id": i, "bbox": box, "found": True, "src": t})
        page["units"].append({"id": i, "kind": "text", "bubble": None, "blocks": [i], "bbox": box, "src": t, **kw})
    translate.apply_piece_reading(page, {i: c for i, c in enumerate(copies, 1) if c is not None}, src)
    return page["units"]


READY, FLOUR = "Your bread is ready. Come and get it before six.", "We ran out of flour this morning, the shop stays shut."
for copy, seen, px, kw, kept, why in (
        ("", READY, 8, {}, True, "nothing readable for the second reader"), ("", READY, 18, {}, True, "… letters a little larger"), ("", READY, 24, {}, False, "… but not letters of the usual size: it misses real lines now and then"),
        (FLOUR, READY, 8, {}, True, "two different texts"), (FLOUR, READY, 8, {"bubble": 0}, True, "… on a phone taken for a balloon"), (FLOUR, READY, 18, {}, False, "… not where the letters can be read"),
        (READY, READY, 8, {}, False, "both readings the same"), (READY.upper(), READY, 8, {}, False, "… in capitals"), ("Your bread is reody. Come and get if before six.", READY, 8, {}, False, "nearly the same"),
        ("The Morning Loaf: a new oven for the old mill by the river", "The Morning Loaf", 8, {}, False, "the finder saw less"),
        ("Bread", "Your bread is ready. Come and get it before six. The cake is for Nell, the rolls are for Tom.", 8, {}, True, "one word of many confirmed"),
        (FLOUR, READY, 8, {"kind": "sfx"}, False, "a sound (its own rules)"), (FLOUR, READY, 8, {"hand": True}, False, "a text box a person added"), ("", "...", 8, {}, False, "no words to doubt")):
    u = small([copy], [seen], px, **kw)[0]
    check((u.get("keep_why") == "tiny" and u.get("low") is True and translate.keep_default(u, {}) is True) is kept and (kept or "keep_why" not in u), f"tiny lettering: {why} -> {'as drawn' if kept else 'lettered'} ({u})")
u = small([""], [READY])[0]
check(u["src"] == READY and translate.keep_default({**u, "keep": False}, {}) is False, "… its words stay in the list, and a person can switch it to translate")
check(small([FLOUR], [READY], keep_why="partial")[0]["keep_why"] == "partial", "… a reason the reader gave stays")
for copy, seen, src in (("", "빵이 다 구워졌어요. 여섯 시까지 오세요.", "ko"), ("밀가루가 떨어져서 오늘은 쉽니다.", "빵이 다 구워졌어요. 여섯 시까지 오세요.", "ko"), ("", "パンが焼けました。六時までにどうぞ。", "ja"), ("今天没有面粉了", "面包已经烤好请来取", "zh-hans")):
    check(small([copy], [seen], src=src)[0].get("keep_why") == "tiny" and "keep_why" not in small([seen], [seen], src=src)[0], f"… {src}: {copy or 'nothing'} for {seen}")
# (a page that comes in small, 690 px wide say: its speech is as small as that, and the second reader misses a line now and then)
def beside(px, others, copy="", copies=None):
    page, y = {"finder": "fast", "w": 690, "h": 2000, "blocks": [], "units": []}, 10
    for i, (t, p) in enumerate([(READY, px), *others], 1):
        side = (p * p * len(checks._read_letters(t)) / 4) ** 0.5
        page["blocks"].append({"id": i, "bbox": [20, y, 20 + 4 * side, y + side], "found": True, "src": t})
        page["units"].append({"id": i, "kind": "text", "bubble": i, "blocks": [i], "bbox": [20, y, 20 + 4 * side, y + side], "src": t})
        y += side + 100
    translate.apply_piece_reading(page, {i: c for i, c in enumerate([copy, *(copies or [t for t, _p in others])], 1) if c is not None}, "en")
    return [u.get("keep_why") or ("check" if u.get("put_back") else None) for u in page["units"]]


for px, others, copy, want, why in ((12, [(FLOUR, 13), (FLOUR, 12)], "", "check", "speech among speech of its size, missed by the second reader"), (12, [(FLOUR, 13), (FLOUR, 12)], FLOUR[:20], "check", "… read as another text"),
                                    (12, [(FLOUR, 13), (FLOUR, 12)], None, "check", "… no answer for it"), (12, [(FLOUR, 13), (FLOUR, 12)], READY, None, "… both readings the same"),
                                    (8, [(FLOUR, 13), (FLOUR, 14)], "", "tiny", "a phone's lines on that page"), (12, [(FLOUR, 30), (FLOUR, 28)], "", "tiny", "small beside large speech"), (12, [(FLOUR, 13)], "", "tiny", "one other text says nothing about the page")):
    got = beside(px, others, copy)
    check(got[0] == want and not any(got[1:]), f"{px} px beside {[p for _t, p in others]}: {why} -> {want} ({got})")
# (the lines of a phone that was taken for a balloon are no speech: made-up ones say nothing about the page's size)
for others, copies, want, why in (([(FLOUR, 8), ("Six rolls and a loaf, paid.", 9)], ["", ""], ["tiny"] * 3, "nothing else on the page"),
                                  ([(FLOUR, 8), ("Six rolls and a loaf, paid.", 9)], ["Good night, Tom, sleep well.", "It rains in the old mill."], ["tiny"] * 3, "… read as other texts"),
                                  ([(FLOUR, 8), ("Six rolls and a loaf, paid.", 9), (FLOUR, 30)], ["", "", FLOUR], ["tiny"] * 3 + [None], "one real balloon beside them")):
    got = beside(8, others, "", copies)
    check(got == want, f"a phone's lines, each in a balloon of its own, {why}: as drawn ({got})")
# (what puts words back goes on there: a lost sentence, exchanged copies; the words read once are marked)
u = small(["Your bread is ready."], ["Your bread is ready. Come and get it."])[0]
check(u["src"] == "Your bread is ready. Come and get it." and u.get("put_back") is True and "keep_why" not in u, f"a sentence the copy lost is back in tiny lettering, marked, and lettered ({u})")
us = small([FLOUR, READY], [READY, FLOUR])
check([u["src"] for u in us] == [READY, FLOUR] and not any("keep_why" in u for u in us), f"two exchanged copies go back to their places: both confirmed ({us})")
us = small([READY, READY], [READY, FLOUR])
check([u["src"] for u in us] == [READY, FLOUR] and [u.get("keep_why") for u in us] == [None, "tiny"], f"a copy that is the other line's text confirms nothing here ({us})")
# (no answer at all, a request that failed: the line is lettered, but not as if it were sure)
u, big = small([None], [READY])[0], small([None], [READY], 24)[0]
got = {"units": {"1": {"tr": "x"}}}
jobs.mark_readings([u], got, {})
check(u.get("put_back") is True and "keep_why" not in u and got["units"]["1"].get("faults") == ["reading"] and "put_back" not in big, f"no second reading: tiny lettering is marked \"Check\" ({u}, {got})")
page = {"finder": "fast", "w": 90, "h": 90, "blocks": [{"id": 1, "found": True, "src": "Bread"}, {"id": 2, "bbox": [5, 5, 5, 9], "found": True, "src": "Rolls"}],
        "units": [{"id": 1, "kind": "text", "blocks": [1], "src": "Bread"}, {"id": 2, "kind": "text", "blocks": [2, 7], "src": "Rolls"}]}
translate.apply_piece_reading(page, {1: "", 2: "Cake"}, "en")
check(not any("keep_why" in u for u in page["units"]), "a block without a box or with an empty one: no size to tell, no failure")
# a copy that lost its way between the columns: the finder's text stays, marked "Check" (Japanese and Chinese; where words stand apart the copy is taken as it is)
def columns(seen, copy, src):
    page = {"finder": "fast", "w": 900, "h": 900, "blocks": [{"id": 1, "bbox": [0, 0, 200, 300], "found": True, "src": seen}], "units": [{"id": 1, "kind": "text", "bubble": 1, "blocks": [1], "bbox": [0, 0, 200, 300], "src": seen}]}
    translate.apply_piece_reading(page, {1: copy}, src)
    u, got = page["units"][0], {"units": {"1": {"tr": "x"}}}
    jobs.mark_readings([u], got, {})
    return u["src"], got["units"]["1"].get("faults")
for seen, copy, src, want, why in (("パンが焼けたよ\n六時までに\n取りに来てね", "パンが六時焼けまでたよ取りにて来ね", "ja", ("パンが焼けたよ六時までに取りに来てね", ["reading"]), "jumbled"),
                                   ("今天的麵包都賣完了\n請明天早上再來", "今天的麵賣包都完了請明天早來再", "zh-hant", ("今天的麵包都賣完了請明天早上再來", ["reading"]), "jumbled, Chinese"),
                                   ("取りに来てね\n六時までに\nパンが焼けたよ", "パンが焼けたよ六時までに取りに来てね", "ja", "パンが焼けたよ六時までに取りに来てね", "the finder's columns from the wrong side"),
                                   ("麵團放在爐邊\n等它發起來", "麵團放在爐爐等它發起來", "zh-hant", ("麵團放在爐邊等它發起來", ["reading"]), "a character doubled by a slip"),
                                   ("你先去烤麵包，\n我等你。", "你先去烤麵包，我等你。我等你。", "zh-hans", ("你先去烤麵包，我等你。", ["reading"]), "the last words twice"),
                                   ("粉はもうない\nサバモカツオモ\n売り切れだよ", "粉はもうない売り切れだよ売り切れだよ", "ja", ("粉はもうないサバモカツオモ売り切れだよ", ["reading"]), "… in the place of others, which come back"),
                                   ("媽買了麵包", "媽媽買了麵包", "zh-hant", "媽媽買了麵包", "a letter the finder missed"),
                                   ("The oven is hod", "The oven is hoo", "en", "The oven is hoo", "a script with spaces is left alone"),
                                   ("パンが焼けたよ\n六時まてに\n取リに来てね", "パンが焼けたよ六時までに取りに来てね！", "ja", "パンが焼けたよ六時までに取りに来てね！", "a repair")):
    got = columns(seen, copy, src)
    check(got == want if isinstance(want, tuple) else got[0] == want, f"columns, {why}: {got}")
for kind, want in (("text", "ばたん"), ("sfx", "ばたんばたん")):
    page = {"finder": "fast", "w": 90, "h": 90, "blocks": [{"id": 1, "bbox": [0, 0, 60, 60], "found": True, "src": "ばたん"}], "units": [{"id": 1, "kind": kind, "blocks": [1], "bbox": [0, 0, 60, 60], "src": "ばたん"}]}
    translate.apply_piece_reading(page, {1: "ばたんばたん"}, "ja")
    check(page["units"][0]["src"] == want, f"said twice, {kind}: {page['units'][0]['src']}")
# two balloons whose copies came back exchanged, one of them with a slip: each goes home, the slip goes out
page = {"finder": "fast", "w": 900, "h": 900, "blocks": [{"id": 1, "bbox": [0, 0, 200, 300], "found": True, "src": "麵團放在爐邊\n等它發起來"}, {"id": 2, "bbox": [205, 0, 400, 300], "found": True, "src": "港口中午\n才開門"}],
        "units": [{"id": 1, "kind": "text", "bubble": 1, "blocks": [1], "bbox": [0, 0, 200, 300], "src": "麵團放在爐邊\n等它發起來"}, {"id": 2, "kind": "text", "bubble": 2, "blocks": [2], "bbox": [205, 0, 400, 300], "src": "港口中午\n才開門"}]}
translate.apply_piece_reading(page, {1: "港口中午才開門", 2: "麵團放在爐爐等它發起來"}, "zh-hant")
check([u["src"] for u in page["units"]] == ["麵團放在爐邊等它發起來", "港口中午才開門"] and page["units"][0].get("put_back") is True, f"exchanged copies, one with a slip: {[u['src'] for u in page['units']]}")
# the label of a close-up in the request is no text of the piece
for copy, seen, want in (("Piece 1: Hello there", "Hello there", "Hello there"), ("piece 1：\nHello there", "Hello there", "Hello there"), ("Piece 1:", "Hello there", "Hello there"),
                         ("Piece 2: Hello there", "Hello there", "Piece 2: Hello there"), ("Piece 1: the corner", "Piece I: the corner", "Piece 1: the corner"), ("One piece 1: no", "One piece 1: no", "One piece 1: no")):
    u = faint(copy, seen, faint=False)
    check(u["src"] == want, f"the request's label: {copy!r} is read as {u['src']!r}")

import time  # noqa: E402
import random  # noqa: E402
rnd = random.Random(7)
words = ["".join(rnd.choice("bdfgklmnprst") + rnd.choice("aeiou") for _ in range(rnd.randint(1, 4))) for _ in range(900)]
for what, say in (("different lines", lambda i: " ".join(rnd.choice(words) for _ in range(16)).capitalize() + "."),
                  ("nearly one line", lambda i: f"Number {i} says: the water in the river is cold today, take {i * 7} coats with you, and the lamp too.")):
    many = {"finder": "fast", "w": 100, "h": 100, "blocks": [], "units": []}
    for i in range(1, translate.PIECE_MAX + 1):
        line, box = say(i), [0, i * 9, 90, i * 9 + 8]
        many["blocks"].append({"id": i, "bbox": box, "found": True, "src": line})
        many["units"].append({"id": i, "blocks": [i], "bbox": box, "src": line})
    t0 = time.process_time()
    translate.apply_piece_reading(many, {i: u["src"] + " " + many["units"][i % 400]["src"] for i, u in enumerate(many["units"], 1)}, "en")
    took, right = time.process_time() - t0, sum(u["src"] == u["src_finder"] for u in many["units"])
    check(took < 10 and right == (400 if what == "different lines" else 0),
          f"a page of 400 pieces that all took the next one's words along, {what}: {took:.1f} s of work, {right} right")

check.done()
