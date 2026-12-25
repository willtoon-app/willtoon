# SPDX-License-Identifier: AGPL-3.0-only
"""Captions on the page's paper in one look for the project (worker/caption.py, art_plan.Captions): what is a caption and what
is not, its room (it ends at a panel's edge), its ink, size and lines, and the one question for the project's look; and a
caption whose words are changed later (caption.again: Apply, find and replace, an agent's line, Undo / Redo). Made-up
pages (PIL), no model: the planner's answers and the worker are stand-ins on the app's side.
Usage: <python with numpy / Pillow / OpenCV> tests/test_art_captions.py"""
import contextlib
import io
import json
import os
import shutil
import sys
import threading

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from tests.pagekit import new_job  # noqa: E402
from transapp import art_plan, letter_write, line_looks as LL, projfile  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _write  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import agent_letters, art_plan as W, caption as C, letter_spec, typeset as TS  # noqa: E402

check = Check()
PW, PH = 900, 1200
PAPER, INK = (235, 215, 170), (70, 50, 35)
SAID = "むかしむかしあるところにおじいさんがいました"
PANEL = [60, 60, 500, 500]


def cols(d, box, ink=INK, n=2, w=22):
    """`n` columns of letter-like rings in `box`."""
    x0, y0, x1, y1 = box
    step = (x1 - x0 - w) / max(1, n - 1)
    for i in range(n):
        for y in range(int(y0), int(y1) - w, w + 6):
            x = x0 + i * step
            d.rectangle((x, y, x + w, y + w), outline=ink[(y // 28) % len(ink)] if isinstance(ink[0], tuple) else ink, width=5)


def page(units, paper=PAPER, ink=INK, panels=(PANEL,), draw=None, opts=None, name="001"):
    """A page with drawn panels and these text pieces [(box, extra fields)] -> the worker's Page."""
    job = new_job("captions", dict({"src": "ja", "dst": "en"}, **(opts or {})))
    clean = Image.new("RGB", (PW, PH), paper)
    d = ImageDraw.Draw(clean)
    for p in panels:
        d.rectangle(p, fill=(90, 140, 80), outline=(20, 20, 20), width=4)
        for x in range(p[0] + 10, p[2] - 10, 14):
            d.line((x, p[1] + 8, x + 6, p[3] - 8), fill=(40, 70, 40), width=3)
    if draw:
        draw(d)
    src = clean.copy()
    d = ImageDraw.Draw(src)
    tlab = np.zeros((PH, PW), np.int32)
    blocks, us = [], []
    for i, (box, more) in enumerate(units, 1):
        more = dict(more)
        cols(d, box, more.pop("ink", ink), more.pop("n", 2), more.pop("w", 22))
        x0, y0, x1, y1 = box
        diff = np.abs(np.asarray(src).astype(int) - np.asarray(clean).astype(int)).sum(axis=2) > 0
        tlab[y0:y1, x0:x1][diff[y0:y1, x0:x1]] = i
        u = dict({"id": i, "blocks": [i], "bubble": None, "kind": "text", "bbox": list(box), "src": SAID, "vertical": True, "low": False}, **more)
        us.append(u)
        blocks.append({"id": i, "kind": u["kind"], "bbox": list(box), "score": 0.9, "bubble": u["bubble"], "vertical": u["vertical"], "src": u["src"]})
    for sub in ("src", "clean", "masks", "layout"):
        os.makedirs(os.path.join(job, sub), exist_ok=True)
    src.save(os.path.join(job, "src", name + ".png"))
    clean.save(os.path.join(job, "clean", name + ".png"))
    Image.fromarray(tlab, mode="I").save(os.path.join(job, "masks", name + "_text.png"))
    Image.fromarray(np.zeros((PH, PW), np.uint8)).save(os.path.join(job, "masks", name + "_bubbles.png"))
    _write(os.path.join(job, "layout", name + ".json"), {"page": name, "w": PW, "h": PH, "src": "ja", "panels": [list(p) for p in panels],
                                                        "bubbles": [], "blocks": blocks, "units": us})
    pg = W.Page(job, name)
    pg.job = job
    return pg


CAP = [600, 80, 680, 460]
LOOK = {"face": "sans_bold", "weight": 3, "italic": False, "upper": False}
TEXT = "Once upon a time there was an old man who lived by the sea"

# ---------------------------------------------------------------- what is a caption
pg = page([(CAP, {})])
check(C.is_caption(pg, pg.units[1]), "told text beside a panel, on the page's paper, is a caption")
got = C.of_page(pg)
check(len(got) == 1 and got[0]["unit"] == 1 and got[0]["letters"] == len(SAID) and 14 <= (got[0]["px"] or 0) <= 32, f"of_page: its letters and size ({got})")
pg = page([(CAP, {"ink": (245, 245, 245)})], paper=(15, 15, 20))
check(C.is_caption(pg, pg.units[1]), "white letters on a black page are one too")


def no(what, box=CAP, more=None, **k):
    pg = page([(box, more or {})], **k)
    check(not C.is_caption(pg, pg.units[1]) and C.of_page(pg) == [], f"no caption: {what}")


no("a page without panels", panels=())
no("text inside a panel", box=[200, 100, 280, 400])
no("text half over a panel's edge", box=[460, 80, 540, 400])
no("a sound effect", more={"kind": "sfx"})
no("an unsure piece", more={"low": True})
no("a text box a person added", more={"hand": True})
no("a piece in a balloon", more={"bubble": 0})
no("a page number", more={"src": "12"})
no("a sign on a coloured board beside the panels", draw=lambda d: d.rectangle((580, 60, 700, 480), fill=(180, 60, 50)))
no("a title in several colours", more={"ink": ((190, 30, 30), (30, 60, 190), (20, 140, 40))})
no("text on a small label of the paper's colour", draw=lambda d: d.rectangle((540, 30, 760, 520), fill=(60, 90, 160)) or d.rectangle((594, 74, 686, 466), fill=PAPER))

# the reader may have read only a few letters of one: beside a caption in letters of the same size its long columns tell it
LOW = [600, 560, 680, 940]


def second(more, box=LOW, first=True):
    pg = page(([(CAP, {})] if first else []) + [(box, dict({"src": "キエタ"}, **more))])
    return [c["unit"] for c in C.of_page(pg)]


check(second({}) == [1, 2], "three letters read of two long columns, in the page's caption size: a caption")
check(second({}, first=False) == [], "... on a page without another caption it is none")
check(second({"src": ""}) == [1], "... nothing read of it: none")
check(second({"w": 60, "n": 1}) == [1], "a short word in far larger letters (a title) is none")
check(second({"w": 10, "n": 1}) == [1], "... nor one in far smaller letters")
check(second({"n": 1}, box=[600, 560, 622, 640]) == [1], "a mark of three letters in the caption's size (a page number) is none")

# ---------------------------------------------------------------- its room on old paper


def right_end(draw):
    pg = page([(CAP, {})], draw=draw)
    return C.room(W.Piece(pg, pg.units[1], TEXT, "en"))[2]


def stain(d, box=(720, 200, 760, 260), k=0.65):
    d.ellipse(box, fill=tuple(int(v * k) for v in PAPER))


whole = right_end(None)
check(whole >= 860, f"the room beside a caption goes to the page's margin ({whole})")
check(right_end(stain) == whole, f"a brown stain in old paper does not end it ({right_end(stain)})")
check(right_end(lambda d: stain(d, k=0.3)) < 720, "a black blot of that size does (a drawing, a letter)")
check(right_end(lambda d: d.ellipse((720, 200, 760, 260), fill=(150, 160, 220))) < 720, "a coloured one too")
check(right_end(lambda d: d.rectangle((720, 60, 860, 480), fill=tuple(int(v * 0.8) for v in PAPER))) < 720, "a grey area as high as the caption too")
check(right_end(lambda d: d.line((730, 60, 730, 480), fill=tuple(int(v * 0.6) for v in PAPER), width=2)) < 730, "a faint printed line too")

# a panel's printed number stays as it is, so it takes no paper from a caption near it; other lettering there does
OVER = ([100, 40, 600, 380], [520, 400, 860, 740])
near = [page([([300, 390, 420, 730], {}), ([110, 348, 124, 370], {"n": 1, "w": 10, "src": s})], panels=OVER) for s in ("3", "あらまあたいへん")]
rooms = [C.room(W.Piece(pg, pg.units[1], TEXT, "en")) for pg in near]
check(rooms[0][0] <= 30, f"a panel's number up beside it: all the paper to the page's margin ({rooms[0]})")
check(200 <= rooms[1][0] <= 220, f"... a line there that is lettered anew: half the paper between them ({rooms[1]})")

# a number at a caption's side: read as the caption's beginning it is erased with it and takes no room; one still printed keeps its place,
# and the caption stands beside it, below it or above it
SAYS = "The grandmother remembered everything about yesterday"
THIN, STRIP = [520, 80, 566, 460], [PANEL, [720, 60, 880, 1000]]      # one column between two panels


def told(number=None, printed=False, box=THIN, units=(), panels=STRIP):
    """The column, a number at its side (a unit "(2)"; `printed`: it stands on the erased page too) -> (its page, what the rule makes of it)"""
    more = [(number, {"n": 0 if printed else 1, "w": 14, "src": "(2)"})] if number else []
    pg = page([(box, {"n": 1, "src": SAID[:13]})] + more + list(units), panels=panels,
              draw=(lambda d: cols(d, number, n=1, w=14)) if printed else None)
    return pg, C.letter(W.Piece(pg, pg.units[1], SAYS, "en"), LOOK)


def apart(r, b):
    """The letters keep off the box `b` (page px)."""
    spec, box = r.get("spec"), None
    if spec:
        layer, (x, y), _log = LL.draw({"v": LL.V, "by": "model", "for": "", "t": 0, "spec": spec}, PW, PH, "en", shipped_only=True)
        ink = layer.getchannel("A").getbbox()
        box = [ink[0] + x, ink[1] + y, ink[2] + x, ink[3] + y]
    return bool(box) and (box[0] >= b[2] or box[2] <= b[0] or box[1] >= b[3] or box[3] <= b[1]), box


_pg, free_ = told()
check(free_.get("accept"), f"a caption between two panels ({free_.get('why')}, {free_.get('room')})")
NUM = [580, 90, 594, 150]
_pg, r = told(NUM)
check(r.get("accept") and r["spec"] == free_["spec"], f"a number beside it that is erased with it: lettered as if there were none ({r.get('why')}, {r.get('room')})")
for where, b in (("up", NUM), ("down", [580, 400, 594, 460])):
    _pg, r = told(b, printed=True)
    ok, box = apart(r, b)
    check(r.get("accept") and ok and r["spec"]["letter_height_px"] >= C.SMALLEST * free_["spec"]["letter_height_px"] - 0.1 and box[2] > b[0],
          f"a printed number {where} at its side: the caption takes the paper beside it, not the number's place ({r.get('why')}, {box}, {b})")
_pg, r = told([580, 230, 594, 290], printed=True)
ok, box = apart(r, [580, 230, 594, 290])
check(ok if r.get("accept") else r.get("why") or not ok, f"... one in the middle: never over it ({r.get('why')}, {r.get('accept')}, {box})")
_pg, r = told(units=[([580, 90, 640, 150], {"src": "あらまあたいへん"})])
check(not r.get("accept") or apart(r, [580, 90, 640, 150])[0], f"... words there are no number: they keep their place ({r.get('why')}, {r.get('accept')})")
# two captions whose boxes lie over each other (columns the reader took in twice): each on its side of the middle
twice = page([([560, 80, 640, 460], {"bbox": [560, 80, 684, 460]}), ([664, 80, 744, 460], {})])
got = [C.letter(W.Piece(twice, twice.units[i], TEXT, "en"), LOOK) for i in (1, 2)]
boxes = [apart(r, [0, 0, 0, 0])[1] for r in got]
check(all(r.get("accept") for r in got) and boxes[0][2] <= boxes[1][0], f"two captions whose boxes overlap: both lettered, side by side ({[r.get('why') for r in got]}, {boxes})")
for one, other in (([600, 80, 680, 460], [600, 80, 680, 460]), ([580, 80, 700, 460], [600, 80, 680, 460]), ([600, 80, 680, 460], [580, 80, 700, 460])):
    twice = page([(one, {}), (other, {})])
    boxes = [C.rooms(W.Piece(twice, twice.units[i], TEXT, "en"))[-1][0] for i in (1, 2)]
    check(boxes[0][2] <= boxes[1][0] or boxes[0][3] <= boxes[1][1], f"one place read as two captions ({one}, {other}): each has its half of it ({boxes})")

# a narrow column (the planner's picture of it ends a little beside it): the whole margin is its room, and its lines stand in an even block
thin = page([([680, 80, 726, 460], {"n": 1, "src": SAID[:13]})])
r = C.letter(W.Piece(thin, thin.units[1], TEXT + ", who had a wife and a dog and a cat", "en"), LOOK)
x0, _y0, x1, _y1 = r.get("room") or [0, 0, 0, 0]
sp = r.get("spec") or {}
check(x0 <= 512 and x1 >= 860 and r.get("accept"), f"one narrow column: all the paper between the panel and the page's margin ({r.get('room')}, {r.get('why')})")
check(3 <= len(sp.get("lines") or []) <= 7, f"... for a few even lines ({sp.get('lines')})")
free = page([([420, 700, 466, 1000], {"n": 1, "src": SAID[:13]})], panels=([60, 60, 840, 500],))
r = C.letter(W.Piece(free, free.units[1], TEXT, "en"), LOOK)
sp = r.get("spec") or {}
check(r.get("accept") and len(sp.get("lines") or []) >= 3, f"... no long flat line where the paper is wide ({r.get('room')}, {sp.get('lines')})")

# ---------------------------------------------------------------- its lettering
pg = page([(CAP, {}), ([600, 560, 680, 940], {})], panels=(PANEL, [60, 540, 500, 980]))
pc = W.Piece(pg, pg.units[1], TEXT, "en")
r = C.letter(pc, LOOK)
sp = r.get("spec") or {}
x0, y0, x1, y1 = r.get("room") or [0, 0, 0, 0]
check(r.get("usable") and r.get("accept"), f"lettered and accepted by the planner's own checks ({r.get('why')}, {r.get('check')})")
check(500 <= x0 <= 512 and x1 >= 800 and y1 < 560, f"its room: from the panel's edge to the page's margin, not over the next caption ({r.get('room')})")
check(sp.get("writing") == "horizontal" and sp.get("angle_deg") == 0 and len(sp.get("lines") or []) >= 2 and " ".join(sp["lines"]) == TEXT,
      f"level lines, though the original stands in columns ({sp.get('lines')})")
check(sp.get("outline") is None and sp.get("shadow") is None and (sp.get("face"), sp.get("weight")) == ("sans_bold", 3), "the project's face and weight, no white edge")
rgb = [int(sp["fill"][i:i + 2], 16) for i in (1, 3, 5)]
check(sum(abs(a - b) for a, b in zip(rgb, INK)) < 60, f"its own ink ({sp['fill']})")
b = (r.get("check") or {}).get("near")
check(b == {}, f"it ends inside with room left ({b})")
r2 = C.letter(W.Piece(pg, pg.units[2], "The old man went to the hill to cut the grass", "en"), LOOK)
check(r2.get("accept") and r2["spec"]["letter_height_px"] == sp["letter_height_px"], "the page's captions have one size")
# its lines are about equally long, as a letterer breaks them: no line of one short word between long ones
drawn = letter_spec._truetype(*letter_spec._font_path_and_flags({"face": "sans_bold", "weight": 3, "shipped_only": True}, "A", "en")[:1], 32, 0)
for said in ("(9) Only when his beard was pulled did the old man wake up. What do you think you are doing? he shouted, digging in both heels.",
             "(14) The old man was crying so hard that they stepped in to break up the fight.",
             "(19) They walked over young spring grass like velvet and came out before a rock with a pattern as beautiful as a great bird's feathers."):
    r = C.letter(W.Piece(pg, pg.units[1], said, "en"), dict(LOOK, upper=True))
    ls = (r.get("spec") or {}).get("lines") or [""]
    long_ = [drawn.getlength(x) for x in ls]
    check(r.get("accept") and " ".join(ls) == said.upper() and len(ls) >= 3 and min(long_) >= 0.6 * max(long_), f"even lines ({[round(v) for v in long_]}, {ls})")
# a size that can't be: as wide as the whole piece, or as small as the marks beside the letters
odd = page([(CAP, {}), ([600, 560, 680, 940], {})], panels=(PANEL, [60, 540, 500, 980]))
real, W_facts = agent_letters._facts_of, {1: 9.0, 2: 75.0}
agent_letters._facts_of = lambda u, *a: dict(real(u, *a), src_px=W_facts.get(u["id"]))
got = C.of_page(odd)
check([c["px"] for c in got] == [None, None] and C.letter(W.Piece(odd, odd.units[1], TEXT, "en"), LOOK).get("why") == "no size", f"a measured size that can't be is none ({got})")
odd = page([(CAP, {}), ([600, 560, 680, 940], {})], panels=(PANEL, [60, 540, 500, 980]))
W_facts[2] = 23.0
r = C.letter(W.Piece(odd, odd.units[1], TEXT, "en"), LOOK)
check(r.get("accept") and abs(r["spec"]["letter_height_px"] - 23.0 * C.LATIN) < 0.02, f"... the page's caption size letters it ({r.get('why')}, {(r.get('spec') or {}).get('letter_height_px')})")
agent_letters._facts_of = real
left = page([(CAP, {}), ([600, 560, 680, 940], {})], panels=(PANEL, [60, 540, 500, 980]))
left.clean = np.array(left.clean)
left.clean[80:460, 600:680] = left.src[80:460, 600:680]
check(C.letter(W.Piece(left, left.units[1], TEXT, "en"), LOOK).get("why") == "not erased", "its old letters still on the erased page: left to the planner")
check(C.letter(W.Piece(left, left.units[2], TEXT, "en"), LOOK).get("accept"), "... the erased one beside it is lettered")
two = page([([640, 80, 700, 460], {}), ([740, 80, 800, 460], {"kind": "sfx"})])
a, b = [C.room(W.Piece(two, two.units[i], TEXT, "en")) for i in (1, 2)]
check(a[2] <= b[0] and a[0] < 640 and b[2] > 800 and a[2] >= 700 and b[0] <= 740, f"two pieces side by side: the paper between them is halved, never lettered twice ({a}, {b})")
dot = [letter_spec.render_spec({"face": "sans_bold", "weight": 3, "lines": [t], "letter_height_px": 40, "center": [200, 60], "fill": "#000000"}, (400, 120), lang="en", shipped_only=True)[0]
       for t in ("19・20", "19·20", "19\ue00020")]
check((np.asarray(dot[0]) == np.asarray(dot[1])).all() and np.asarray(dot[2])[..., 3].any(), "a character the face lacks is drawn as its look-alike, never as an empty box")
r3 = C.letter(W.Piece(pg, pg.units[1], TEXT, "en"), dict(LOOK, upper=True))
check(r3.get("accept") and " ".join(r3["spec"]["lines"]) == TEXT.upper(), "a look in capitals")
r4 = C.letter(W.Piece(pg, pg.units[1], "옛날 옛적에 바닷가에 할아버지가 살았습니다", "ko"), LOOK)
check(r4.get("accept") and r4["spec"]["letter_height_px"] > sp["letter_height_px"], f"Korean: full-size letters are as high as the original's ({r4.get('why')})")
long = " ".join([TEXT] * 30)
r5 = C.letter(W.Piece(pg, pg.units[1], long, "en"), LOOK)
check(r5.get("accept") is not True and not (r5.get("spec")), f"a text too long for its room at a readable size is left to the planner ({r5.get('why')})")
pg = page([(CAP, {"ink": (245, 245, 245)})], paper=(15, 15, 20))
r = C.letter(W.Piece(pg, pg.units[1], TEXT, "en"), LOOK)
check(r.get("accept") and all(int(r["spec"]["fill"][i:i + 2], 16) > 200 for i in (1, 3, 5)), f"white on a dark page stays white ({(r.get('spec') or {}).get('fill')})")
pg = page([(CAP, {})])
pc = W.Piece(pg, pg.units[1], TEXT, "en")
pc.facts = dict(pc.facts, src_fill="#e0d0a8", src_outline=None)
C.of_page(pg)[0]["ink"] = None
check(C.ink_of(pc) == "#000000", "an ink measured as good as the paper's colour: black on light paper")
C.of_page(pg)[0]["ink"] = "#403020"
check(C.ink_of(pc) == "#403020", "... or that of the page's other captions")
pc.facts = dict(pc.facts, src_outline="#204060")
check(C.ink_of(pc) == "#204060", "hollow letters: their outline's colour")
pg = page([([520, 80, 560, 460], {"n": 1, "w": 22})], panels=(PANEL, [580, 60, 880, 500]))
r = C.letter(W.Piece(pg, pg.units[1], TEXT, "en"), LOOK)
check(not r.get("accept"), f"a narrow strip between two panels: left to the planner, never over a panel ({r.get('why')}, {r.get('room')})")

# ---------------------------------------------------------------- one question for the project
root = tmp_root("captions_")
PAGES = {"001": [(1, 5, 30.0, "Title"), (2, 30, 20.0, "First told text"), (3, 44, 20.0, "Second told text, the longest one"), (4, 8, 20.0, "A sign")],
         "002": [(1, 40, 20.0, "Next page")]}
CAPS = {"001": [1, 2, 3], "002": [1]}


class FakeJobs:
    def __init__(self, options=None):
        self.cfg, self.job, self.sets, self.chats = {}, {"options": dict({"src": "ja", "dst": "en"}, **(options or {}))}, 0, []
        self.said = []
        for p, us in PAGES.items():
            for sub, v in (("layout", {"w": 100, "h": 100, "units": [{"id": i, "bubble": None, "kind": "text", "src": "x", "bbox": [0, 0, 9, 9]} for i, *_x in us]}),
                           ("trans", {"units": {str(i): {"tr": t, "keep": False} for i, _n, _p, t in us}})):
                os.makedirs(os.path.join(root, sub), exist_ok=True)
                _write(os.path.join(root, sub, p + ".json"), v)

    def path(self, _jid, *parts):
        return os.path.join(root, *parts)

    def read(self, _jid):
        return self.job

    def _set(self, _jid, **kw):
        self.sets += 1
        self.job.update(kw)

    def log(self, *a):
        self.said.append(" ".join(map(str, a)))

    def chat(self, _jid, msgs, *_a):
        self.chats.append(msgs[0]["unit"])
        return "answer"


class FakeChild:
    """The worker's answers: a planned spec is kept at once ("top"); the rule's lettering passes unless its line is in `long`;
    a question in `fails` ({op: the error}) is answered with that error."""

    def __init__(self, keep=True, long=(), fails=None):
        self.keep, self.long, self.asked, self.fails = keep, set(long), [], fails or {}

    def ask(self, q):
        self.asked.append(q)
        if q["op"] in self.fails:
            raise art_plan.ChildError(self.fails[q["op"]])
        if q["op"] == "captions":
            return {"captions": [{"unit": i, "letters": n, "px": p} for i, n, p, _t in PAGES[q["page"]] if i in CAPS[q["page"]]]}
        if q["op"] == "start":
            return {"ok": True, "messages": [{"unit": (q["page"], q["unit"])}]}
        if q["op"] == "caption":
            return {"usable": True, "accept": q["unit"] not in self.long, "spec": {"face": q["look"]["face"], "by": "rule"}, "check": {}}
        if q["op"] == "check":
            return {"usable": True, "top": True, "accept": self.keep, "score": [1], "spec": {"face": "serif", "weight": 3, "lines": ["SECOND TOLD", "TEXT, THE LONGEST ONE"]}}
        return {}


def plan(jobs, child, page, caps):
    lines = {i: (i, t, t) for i, _n, _p, t in PAGES[page]}
    return {i: art_plan.plan_line(jobs, "jid", child, page, *lines[i], "en", caps) for i in lines}


jobs, child = FakeJobs(), FakeChild()
caps = art_plan.captions_of(jobs, "jid")
got = plan(jobs, child, "001", caps)
check(jobs.chats == [("001", 3), ("001", 4)], f"one question for the look (the first caption is a short title: the longest is asked), one for the sign ({jobs.chats})")
check(jobs.job.get("caption_look") == {"face": "serif", "weight": 3, "italic": False, "upper": True, "dst": "en"}, f"the look is kept with the project ({jobs.job.get('caption_look')})")
check(all(got[i]["spec"].get("by") == "rule" and got[i]["art"]["with"] == "rule" and got[i]["art"]["rounds"] == 0 and got[i]["art"]["got"] == "look" for i in (1, 2, 3)),
      "every caption is lettered by rule in it, also the one that was asked about")
check(got[4]["art"]["with"] == "local" and got[4]["art"]["rounds"] == 1 and got[4]["spec"].get("by") is None, "the sign is planned as before")
got = plan(jobs, child, "002", art_plan.captions_of(jobs, "jid"))
check(len(jobs.chats) == 2 and got[1]["spec"].get("by") == "rule" and jobs.sets == 1, "a later page and a later run: the same look, no question")
jobs.job["caption_look"]["dst"] = "ko"
plan(jobs, child, "002", art_plan.captions_of(jobs, "jid"))
check(jobs.chats[-1] == ("002", 1) and jobs.job["caption_look"]["dst"] == "en", "another target language: asked again")

jobs, child = FakeJobs(), FakeChild(long=[2])
got = plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check(got[2]["art"]["with"] == "local" and got[2]["art"]["rounds"] == 1 and got[3]["art"]["with"] == "rule", "a caption that does not fit its room is planned like any other line")
jobs, child = FakeJobs(), FakeChild(fails={"captions": "KeyError"})
got = plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check(all(g["art"]["with"] == "local" and g["art"]["got"] == "look" and "why" not in g["art"] for g in got.values()) and len(jobs.chats) == 4,
      f"the captions cannot be looked for: every line of the page is planned like any other, none goes to the plain letterer ({[g['art'].get('why') for g in got.values()]})")
check(sum(q["op"] == "captions" for q in child.asked) == 1 and len(jobs.said) == 1 and "page 001" in jobs.said[0] and "KeyError" in jobs.said[0], f"... asked once, and the log names the error ({jobs.said})")
jobs, child = FakeJobs(), FakeChild(fails={"caption": "ValueError"})
got = plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check(all(g["art"]["with"] == "local" and g["art"]["got"] == "look" for g in got.values()) and len(jobs.said) == 3 and all("ValueError" in x for x in jobs.said),
      f"a caption whose lettering by rule fails is planned like any other line, each one logged ({len(jobs.said)})")
jobs, child = FakeJobs(), FakeChild(fails={"caption": "ended"})
jobs.job["caption_look"] = {"dst": "en", "face": "serif", "weight": 3, "italic": False, "upper": True}
got = plan(jobs, child, "002", art_plan.captions_of(jobs, "jid"))
check(got[1]["art"].get("why") == "worker" and not jobs.chats, f"the worker is gone at that question: the model is not asked for nothing ({jobs.chats})")
jobs, child = FakeJobs(), FakeChild(keep=False)
got = plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check("caption_look" not in jobs.job and sum(q["op"] == "caption" for q in child.asked) == 0 and all(g["art"]["with"] == "local" for g in got.values()),
      "no look was kept for the sample: this page's captions are planned one by one")
check(len(jobs.chats) == 5, f"... and the sample is not asked for again on the page ({len(jobs.chats)})")
first = [(1, 30, 20.0, "First told text"), (2, 44, 20.0, "Longer")]
PAGES["001"], CAPS["001"], keep = first, [1, 2], (PAGES["001"], CAPS["001"])
jobs, child = FakeJobs(), FakeChild()
plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check(jobs.chats == [("001", 1)], f"a good first caption is the sample ({jobs.chats})")
PAGES["001"] = [(1, 30, 40.0, "A long title in large letters"), (2, 44, 20.0, "Told"), (3, 20, 20.0, "Told too")]
CAPS["001"] = [1, 2, 3]
jobs, child = FakeJobs(), FakeChild()
plan(jobs, child, "001", art_plan.captions_of(jobs, "jid"))
check(jobs.chats == [("001", 2)], f"a first one in letters of another size (a title) is not ({jobs.chats})")
PAGES["001"], CAPS["001"] = keep

# side by side: the page's captions wait for the one answer
jobs, child = FakeJobs(), FakeChild()
slow, caps = threading.Event(), art_plan.captions_of(jobs, "jid")
chat = jobs.chat
jobs.chat = lambda *a: (slow.wait(5), chat(*a))[1]
res = {}
ts = [threading.Thread(target=lambda i=i, t=t: res.update({i: art_plan.plan_line(jobs, "jid", child, "001", i, t, t, "en", caps)})) for i, _n, _p, t in PAGES["001"][:3]]
for t in ts:
    t.start()
slow.set()
for t in ts:
    t.join(20)
check(len(res) == 3 and jobs.chats == [("001", 3)] and all(r["art"]["with"] == "rule" for r in res.values()), f"three captions at the same time: one question ({jobs.chats})")

# the switch, and who never comes here
jobs, child = FakeJobs(), FakeChild()
jobs.cfg = {"art_plan": {"captions": False}}
check(art_plan.captions_of(jobs, "jid") is None, "[art_plan] captions = false: every caption is planned")
plan(jobs, child, "001", None)
check(len(jobs.chats) == 4 and not any(q["op"] in ("caption", "captions") for q in child.asked), "... as before")
lay = {"units": [{"id": 1, "bubble": None, "kind": "text", "src": SAID, "bbox": CAP}]}
check(art_plan.wanted(lay, {"1": {"tr": "x", "keep": False}}, {}) != [] and art_plan.wanted(lay, {"1": {"tr": "x", "keep": False, "font": "en_comic"}}, {}) == [],
      "a line with a font a person chose keeps it")

# ---------------------------------------------------------------- through the worker's own request loop
pg = page([(CAP, {}), ([200, 100, 280, 400], {})])
out = io.StringIO()
W.serve(pg.job, io.StringIO("".join(json.dumps(q) + "\n" for q in (
    {"op": "captions", "page": "001"}, {"op": "caption", "unit": 1, "look": LOOK}, {"op": "start", "page": "001", "unit": 1, "text": TEXT, "dst": "en"},
    {"op": "caption", "unit": 1, "look": LOOK}, {"op": "done", "unit": 1}))), out)
a = [json.loads(ln) for ln in out.getvalue().splitlines()]
check([x["re"] for x in a] == ["captions", "caption", "start", "caption", "done"] and [c["unit"] for c in a[0]["captions"]] == [1],
      f"the loop names the page's captions ({a[0]})")
check(a[1].get("why") == "no_piece" and a[3].get("accept") and a[3]["spec"]["writing"] == "horizontal", "... and letters a started one, no other")

# ---------------------------------------------------------------- a caption whose words change: the letterer keeps its look
A, B, SIGN, TOLD = "1", "2", "3", "4"      # two captions beside their panels, a planned line and an app-lettered one inside a panel
WORDS = {A: TEXT, B: "The old man went to the hill to cut the grass and came home late", SIGN: "KEEP OUT", TOLD: "What a fine day"}
NEW = "Once upon a time there was an old wasp who lived by the river"


class Here(Jobs):
    """The app's jobs with the letterer in this process (no other worker is asked for)."""
    def _worker(self, jid, cmd, pages, state, later=False, edited=None):
        assert cmd == "typeset"
        with contextlib.redirect_stdout(io.StringIO()):
            TS.typeset(self.path(jid), pages)


cfg = make_cfg(tmp_root("captions_app_"), "http://127.0.0.1:9")
gate = Gate(cfg)
app = Here(cfg, Llm(cfg, gate), gate)
app.log = lambda t: None
UNITS = [(CAP, {}), ([600, 560, 680, 940], {}), ([330, 600, 400, 800], {}), ([200, 100, 280, 400], {})]
PANELS = (PANEL, [60, 540, 500, 980])
base = page(UNITS, panels=PANELS)
SPECS = {k: C.letter(W.Piece(base, base.units[int(k)], WORDS[k], "en"), LOOK)["spec"] for k in (A, B)}


def project(jid, change=None):
    """A finished project of that page: its captions in the project's look, the sign as a model planned it. `change(units)`: the
    trans entries before the page is lettered."""
    es = {k: {"src": SAID, "tr": t, "keep": False, "art": {"for": t, "with": "rule" if k in (A, B) else "local", "got": "look" if k != TOLD else "app"}}
          for k, t in WORDS.items()}
    for k in (A, B):
        es[k]["look"] = {"v": LL.V, "by": "model", "for": WORDS[k], "t": 5, "spec": SPECS[k]}
    es[SIGN]["look"] = LL.make({"spec": {"letter_height_px": 24, "lines": ["KEEP", "OUT"], "center": [365, 700], "fill": "#cc0000"}},
                               PW, PH, "en", WORDS[SIGN], WORDS[SIGN], by="model", now=5)[0]
    if change:
        change(es)
    home = app.path(jid)
    shutil.copytree(base.job, home)
    for d in ("trans", "out"):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    _write(os.path.join(home, "trans", "001.json"), {"units": es, "names": {}})
    _write(os.path.join(home, "job.json"), {"id": jid, "title": "made-up", "options": {"src": "ja", "dst": "en", "art_text": "all"}, "state": "done",
                                            "uploads": ["001.png"], "urls": [], "created": 1, "updated": 1, "caption_look": dict(LOOK, dst="en")})
    app._worker(jid, "typeset", ["001"], "lettering")
    return jid


def rj(jid, *f):
    with open(app.path(jid, *f), encoding="utf-8") as fh:
        return json.load(fh)


def fit(jid, k=None):
    f = rj(jid, "out", "001_fit.json")
    return f if k is None else f.get(k) or {}


def entry(jid, k):
    return rj(jid, "trans", "001.json")["units"][k]


def look_of(jid, k):
    return entry(jid, k).get("look") or {}


def pic(jid):
    return np.asarray(Image.open(app.path(jid, "out", "001.png")).convert("RGB")).astype(int)


def near_only(a, b, *areas):
    """The two pictures differ, and only in these areas (a few px round them)."""
    d = np.abs(a - b).sum(axis=2) > 0
    some = bool(d.any())
    for x0, y0, x1, y1 in areas:
        d[max(0, y0 - 4):y1 + 4, max(0, x0 - 4):x1 + 4] = False
    return some and not d.any()


def off_panels(f):
    x0, y0, x1, y1 = f.get("area") or (0, 0, 0, 0)
    return x0 > PANEL[2] and x1 <= PW and y1 > y0


def edit(jid, k, **u):
    return app.edit(jid, "001", [dict(u, id=int(k))])


def without(fn):
    """What the letterer makes of it without `again`: this app's lettering as it was before there was one."""
    real, C.again = getattr(C, "again", None), lambda *a, **k: None
    try:
        return fn()
    finally:
        C.again = real


def letter_again(jid):
    app._worker(jid, "typeset", ["001"], "lettering")
    return pic(jid)


def same(a, b):
    return a.shape == b.shape and bool((a == b).all())


p1 = project("20260101-000001_words")
was, f0 = pic(p1), fit(p1)
check([f0[k].get("mode") for k in (A, B, SIGN)] == ["agent"] * 3 and off_panels(f0[A]) and off_panels(f0[B]) and "made" not in f0[A], f"a page with two captions in one look ({f0[A]})")
edit(p1, A, tr=NEW)
now, f1 = pic(p1), fit(p1)
check(f1[A].get("mode") == "agent" and abs(f1[A]["size"] - f0[A]["size"]) <= 1 and off_panels(f1[A]) and f1[A].get("font") == f0[A].get("font"),
      f"new words in a caption: the look, the size and the room it had, not over the panel ({f1[A]})")
made = f1[A].get("made") or {}
check(" ".join((made.get("spec") or {}).get("lines") or []) == NEW and made.get("for") == NEW and not f1[A].get("faults"), f"... the new words, and nothing to say about them ({f1[A].get('faults')})")
check({x: (made.get("spec") or {}).get(x) for x in ("face", "weight", "fill", "outline", "shadow", "writing")} ==
      {x: SPECS[A][x] for x in ("face", "weight", "fill", "outline", "shadow", "writing")} and look_of(p1, A) == {"v": LL.V, "by": "model", "for": TEXT, "t": 5, "spec": SPECS[A]},
      "... its colour and edge are the ones it had; what the planner made for the old words stays as it was, beside the line")
check(near_only(was, now, f0[A]["area"], f1[A]["area"]) and all(f1[k] == f0[k] for k in (B, SIGN, TOLD)), "... no other line changes by a pixel")
u = next(u for u in app.detail(p1)["pages"][0]["units"] if u["id"] == int(A))
check("made" not in u["fit"] and u["fit"]["mode"] == "agent" and u["area"] == f1[A]["area"], "... the project's answer holds its place and size, not the lettering itself")
check(same(letter_again(p1), now), "lettered once more: the same picture")
app.history_step(p1, "001", "undo")
check(same(pic(p1), was) and entry(p1, A)["tr"] == TEXT and fit(p1) == f0, "Undo: the picture before, pixel for pixel")
app.history_step(p1, "001", "redo")
check(same(pic(p1), now) and entry(p1, A)["tr"] == NEW, "Redo: the changed one, pixel for pixel")
edit(p1, A, tr="Something else altogether")
edit(p1, A, tr=NEW)
check(same(pic(p1), now), "other words between: the same words give the same picture again")
edit(p1, A, tr=TEXT)
check(same(pic(p1), was), "the old words typed again: the old picture")

# find and replace, and an agent's line: the same rule
app.edit_many(p1, [{"page": "001", "units": [{"id": int(A), "tr": NEW}, {"id": int(B), "tr": WORDS[B].replace("man", "wasp")}]}])
f2 = fit(p1)
check([f2[k].get("mode") for k in (A, B)] == ["agent"] * 2 and off_panels(f2[A]) and off_panels(f2[B]) and near_only(was, pic(p1), *(f[k]["area"] for f in (f0, f2) for k in (A, B))),
      f"find and replace: both captions in their look ({f2[B]})")
check(same(pic(p1)[:540], now[:540]), "... the one changed before by hand looks the same either way")
app.history_step(p1, "001", "undo")
check(same(pic(p1), was), "... Undo puts both back")
app.edit(p1, "001", [{"id": int(A), "tr": NEW}], who="agent")
check(same(pic(p1), now), "an agent's new words: the same picture")
app.letter(p1, [{"page": "001", "lines": [{"id": int(B), "tr": "He came home late"}]}])
check(fit(p1, B).get("mode") == "agent" and off_panels(fit(p1, B)), "... through its letter tool too")
again = project("20260101-000002_dropped", lambda es: (es[A].pop("look"), es[A].update(tr=NEW)))
f = fit(again, A)
check(f.get("mode") == "agent" and abs(f["size"] - f0[A]["size"]) <= 1 and off_panels(f) and f["made"]["spec"]["face"] == LOOK["face"] and "look" not in entry(again, A),
      f"a caption that lost its look with its words before: the project's look ({f})")

# what is not its business: the same picture as without it
for name, k, words in (("a planned line that is no caption", SIGN, "GO AWAY"), ("a line this app letters", TOLD, "What a rainy day")):
    q = project("20260101-0000%02d_other" % (10 + int(k)))
    edit(q, k, tr=words)
    a = pic(q)
    check(fit(q, k).get("mode") != "agent" and same(a, without(lambda: letter_again(q))), f"{name}: lettered as before when its words change")
q = project("20260101-000020_same")
edit(q, TOLD, tr="Another fine day")
a = pic(q)
check(same(a[:, 505:], was[:, 505:]) and same(a, without(lambda: letter_again(q))), "captions whose words nobody touched look exactly as before when another line changes")
edit(q, A, tr=TEXT, scale=1, font="", dir="")
check(same(pic(q), a) and look_of(q, A).get("for") == TEXT and "made" not in fit(q, A), "... and when their own words are sent back unchanged")
q = project("20260101-000021_moved")
x0, y0, x1, y1 = f0[A]["area"]
edit(q, A, box=[x0 + 10, y0 + 30, x1 + 10, y1 + 30])
a, area = pic(q), fit(q, A)["area"]
edit(q, TOLD, tr="Another fine day")
check(look_of(q, A).get("off") == [10, 30] and same(pic(q)[:, 505:], a[:, 505:]) and area[1] == y0 + 30, "a caption moved by hand stays exactly where and as it was put")
check(same(pic(q), without(lambda: letter_again(q))), "... as before there was this rule")
edit(q, A, tr=NEW)
f = fit(q, A)
check(f.get("mode") == "agent" and off_panels(f) and abs((f["area"][1] + f["area"][3]) - (area[1] + area[3])) <= 30 and abs(f["size"] - f0[A]["size"]) <= 1,
      f"... new words stand there too ({f}, {area})")
q = project("20260101-000026_over")
dx = PANEL[2] - 20 - x0                      # its left end over the panel's frame, where the picture was never erased
edit(q, A, box=[x0 + dx, y0 + 30, x1 + dx, y1 + 30])
area = fit(q, A)["area"]
edit(q, A, tr=NEW)
f = fit(q, A)
check(f.get("mode") == "agent" and abs(f["size"] - f0[A]["size"]) <= 1 and f["area"][0] <= area[0] + 8 and f["area"][2] >= area[2] - 30
      and abs(f["area"][1] + f["area"][3] - area[1] - area[3]) <= 30,
      f"... and when it was moved over a panel's edge ({f}, {area})")
q = project("20260101-000022_sized")
edit(q, A, scale=1.3)
a = pic(q)
f = fit(q, A)
check(abs(f["size"] - 1.3 * f0[A]["size"]) <= 1.5 and same(a, without(lambda: letter_again(q))) and "made" not in f, "a caption sized by hand looks exactly as before there was this rule")
edit(q, TOLD, tr="Another fine day")
check(same(pic(q)[:, 505:], a[:, 505:]), "... also when another line changes")
letter_again(q)
edit(q, A, tr=NEW)
f = fit(q, A)
check(f.get("mode") == "agent" and abs(f["size"] - 1.3 * f0[A]["size"]) <= 1.5 and off_panels(f), f"... new words have the size the person chose ({f})")
a, lk = pic(q), look_of(q, A)
app.edit(q, "001", [{"id": int(A), "tr": "Quite another tale of a wasp by the sea"}], who="agent")
back = app.line_back(q, "001", {"id": int(A), "tr": NEW, "keep": False, "scale": 1.3, "font": "", "dir": "", "box": None, "look": None})
check(back and "look" not in back["unit"] and back["unit"]["scale"] == 1.3, f"\"Undo this change\" of an agent's next words, as the hosted page asks for it: nothing is said of the lettering ({back})")
app.edit(q, "001", [back["unit"]])
check(same(pic(q), a) and look_of(q, A) == lk, "... the picture before it, pixel for pixel")
for own in ({"scale": 1.3}, {"font": "en_comic"}, {"box": [540, 100, 800, 400]}):
    name = next(iter(own))
    q = project("20260101-000027_none_" + name)
    if name == "box":
        edit(q, A, tr=NEW)                   # (a frame on the changed caption keeps its look)
    edit(q, A, **own)
    edit(q, A, tr="")
    a, lk = pic(q), look_of(q, A)
    app.edit(q, "001", [{"id": int(A), "tr": "Quite another tale"}], who="agent")
    back = app.line_back(q, "001", dict({"id": int(A), "tr": "", "keep": False, "scale": 0, "font": "", "dir": "", "box": None, "look": None}, **own))
    try:
        app.edit(q, "001", [back["unit"]])
        why = "" if same(pic(q), a) and look_of(q, A) == lk and entry(q, A)["tr"] == "" else "another picture"
    except (letter_write.LetterRefused, TypeError) as e:
        why = str(e)
    check(not why, f"... a caption with its own {name} and no words before the change: back to that ({why})")
q = project("20260101-000023_framed")
box = [540, 100, 800, 400]
edit(q, A, box=box)
a = pic(q)
check("look" not in entry(q, A) and fit(q, A).get("mode") != "agent" and same(a, without(lambda: letter_again(q))), "a text frame drawn for a caption: this app's letters in it, as before")
edit(q, A, tr=NEW)
check(fit(q, A).get("mode") != "agent", "... they stay so with new words")
q = project("20260101-000024_agent", lambda es: es[A].update(tr=NEW, look=dict(es[A]["look"], by="agent")))
check(fit(q, A).get("mode") != "agent" and "look_stale" in (fit(q, A).get("faults") or []), "an agent's lettering for other words is not taken up: it stays the agent's to make")
q = project("20260101-000025_app", lambda es: es[A].update(tr=NEW, look={"v": LL.V, "by": "user", "for": TEXT, "t": 5, "default": True}))
check(fit(q, A).get("mode") != "agent", "this app's letters chosen for a caption stay chosen")
for more in ({"dir": "v"}, {"font": "en_comic"}, {"scale": 1.2}):
    q = project("20260101-0000%d_%s" % (30 + len(str(more)), next(iter(more))), lambda es: (es[A].pop("look"), es[A].update(tr=NEW, **more)))
    check(fit(q, A).get("mode") != "agent", f"a line somebody gave {next(iter(more))} on this app's letters keeps that")

# a size, a font, a drag and a frame after the words
q = project("20260101-000040_after")
edit(q, A, tr=NEW)
f1 = fit(q, A)
edit(q, A, scale=1.2)
f = fit(q, A)
check(f.get("mode") == "agent" and abs(f["size"] - 1.2 * f1["size"]) <= 1.5 and look_of(q, A).get("for") == NEW, f"a size chosen for the changed caption: its look, that size ({f})")
edit(q, A, scale=1)
check(abs(fit(q, A)["size"] - f1["size"]) <= 1 and fit(q, A)["mode"] == "agent", "... and 100 % again")
q = project("20260101-000041_drag")
edit(q, A, tr=NEW)
x0, y0, x1, y1 = fit(q, A)["area"]
edit(q, A, box=[x0 + 12, y0 + 40, x1 + 12, y1 + 40])
check(fit(q, A)["area"] == [x0 + 12, y0 + 40, x1 + 12, y1 + 40] and fit(q, A)["mode"] == "agent" and entry(q, A).get("box") is None, f"dragged: the same letters there ({fit(q, A)['area']})")
q = project("20260101-000042_frame")
edit(q, A, tr=NEW)
edit(q, A, box=box)
f = fit(q, A)
check(f.get("mode") == "agent" and box[0] <= f["area"][0] and box[1] <= f["area"][1] and f["area"][2] <= box[2] and f["area"][3] <= box[3] and entry(q, A)["box"] == box,
      f"a text frame of another size: its look, inside the frame ({f['area']})")
edit(q, A, tr=TEXT)
f = fit(q, A)
check(f.get("mode") == "agent" and box[0] <= f["area"][0] and f["area"][2] <= box[2] and f["area"][3] <= box[3], "... the next words stand in it too")

# more words: smaller letters only when they are needed, never over the panel; far too many go to this app's letterer as before
q = project("20260101-000043_long")
edit(q, A, tr=" ".join([TEXT] * 2))
f = fit(q, A)
check(f.get("mode") == "agent" and off_panels(f) and abs(f["size"] - f0[A]["size"]) <= 1 and f["area"][3] < 560, f"twice the words fit: the size stays ({f})")
edit(q, A, tr=" ".join([TEXT] * 8))
f = fit(q, A)
check(f.get("mode") == "agent" and off_panels(f) and C.CHANGED * f0[A]["size"] - 1 <= f["size"] < f0[A]["size"] and f["area"][3] < 560, f"eight times: smaller, inside its room ({f})")
edit(q, A, tr=" ".join([TEXT] * 30))
a = pic(q)
check(fit(q, A).get("mode") != "agent" and same(a, without(lambda: letter_again(q))), "thirty times: this app's letterer takes it")
edit(q, A, tr="")
check(A not in fit(q) or fit(q, A).get("mode") != "agent", "no words: no letters")
edit(q, A, tr=NEW)
check(fit(q, A).get("mode") == "agent" and abs(fit(q, A)["size"] - f0[A]["size"]) <= 1, "... and words again: its look again")

# a caption this app's letterer has to letter (no lettering of the planner's passed its checks, a size, a text frame, far too many words): in the
# project's caption look, not in the comic font of the balloons
KEY = f0[A].get("font")
APP = {"for": TEXT, "with": "local", "got": "app", "why": "checks"}


def in_look(q, k=A, own=None):
    """The line stands in the caption look: its font (or its `own`), its ink, no edge."""
    f, ink = fit(q, k), np.zeros((PH, PW), bool)
    x0, y0, x1, y1 = f["area"]
    ink[y0:y1, x0:x1] = True
    a, paper = pic(q), np.array(PAPER)
    off = np.abs(a - paper).sum(axis=2)
    core = a[ink & (off > 300)]
    light = int((ink & ((a - paper).sum(axis=2) > 24)).sum())
    ok = f.get("font") == (own or KEY) and len(core) > 30 and np.abs(np.median(core, axis=0) - np.array(INK)).sum() < 60 and not light
    return bool(ok), {k: f.get(k) for k in ("font", "size", "mode", "area", "lines")}, len(core), light


check(KEY and KEY != "en_comic", f"(the look has a font of its own: {KEY})")
q = project("20260101-000070_app", lambda es: (es[A].pop("look"), es[A].update(art=dict(APP))))
f = fit(q, A)
check(f.get("mode") == "agent" and f.get("font") == KEY and f["made"]["spec"]["face"] == LOOK["face"] and abs(f["size"] - f0[A]["size"]) <= 1 and off_panels(f),
      f"no lettering of the planner's was good enough for a caption: the rule letters it, as the page's others ({f})")
check(same(pic(q)[540:], was[540:]) and fit(q, B) == f0[B] and "look" not in entry(q, A), "... nothing else changes, nothing is stored")
edit(q, A, tr=NEW)
check(fit(q, A).get("mode") == "agent" and fit(q, A).get("font") == KEY, "... with new words too")
q = project("20260101-000071_app_long", lambda es: (es[A].pop("look"), es[A].update(tr=" ".join([TEXT] * 30), art=dict(APP, **{"for": " ".join([TEXT] * 30)}))))
ok, *said = in_look(q)
check(ok and fit(q, A).get("mode") != "agent" and off_panels(fit(q, A)), f"far too many words for its room: this app's letterer, in the look ({said})")
q = project("20260101-000072_framed")
edit(q, A, box=box)
ok, *said = in_look(q)
check(ok and fit(q, A).get("mode") == "user" and "look" not in entry(q, A), f"a text frame drawn for a caption: the look's font and ink in it ({said})")
edit(q, A, scale=1.2)
check(in_look(q)[0], f"... with a size of its own ({in_look(q)[1:]})")
edit(q, A, font="en_comic")
check(fit(q, A).get("font") in (None, "en_comic"), f"... a font somebody chose for it stays ({fit(q, A).get('font')})")
q = project("20260101-000073_scaled", lambda es: (es[A].pop("look"), es[A].update(scale=1.2, art=dict(APP))))
ok, *said = in_look(q)
check(ok and fit(q, A)["size"] > f["size"], f"a caption with a size somebody gave it on this app's letters: the look, that size ({said})")
q = project("20260101-000074_plain", lambda es: (es[A].pop("look"), es[A].update(scale=1.2, art=dict(APP)), es[B].pop("look"), es[B].update(scale=1.2, art=dict(APP))))
a = [fit(q, k)["size"] for k in (A, B)]
check(in_look(q)[0] and in_look(q, B)[0] and a[0] == a[1], f"... two of them on one page have one size ({a})")
q = project("20260101-000075_upper", lambda es: (es[A].pop("look"), es[A].update(scale=1.2, art=dict(APP))))
job = rj(q, "job.json")
_write(app.path(q, "job.json"), dict(job, caption_look=dict(job["caption_look"], upper=True)))
low = pic(q)
check(not same(letter_again(q), low) and in_look(q)[0], "... in capitals when the look has them")
for name, look in (("none is known", None), ("it was asked for another language", dict(LOOK, dst="ko"))):
    q = project("20260101-00007%d_nolook" % (6 + bool(look)), lambda es: (es[A].pop("look"), es[A].update(art=dict(APP))))
    job = rj(q, "job.json")
    job.pop("caption_look")
    _write(app.path(q, "job.json"), dict(job, **({"caption_look": look} if look else {})))
    letter_again(q)
    check(fit(q, A).get("mode") != "agent" and fit(q, A).get("font") in (None, "en_comic"), f"no caption look ({name}): the project's font, as before ({fit(q, A)})")
q = project("20260101-000079_brush", lambda es: (es[A].pop("look"), es[A].update(scale=1.2, art=dict(APP))))
job = rj(q, "job.json")
_write(app.path(q, "job.json"), dict(job, caption_look=dict(job["caption_look"], face="brush")))
letter_again(q)
check(fit(q, A).get("mode") != "agent" and fit(q, A).get("font") in (None, "en_comic"), f"a look in a font the language's list has not: the project's font ({fit(q, A)})")
q = project("20260101-000078_chosen", lambda es: es[A].update(look={"v": LL.V, "by": "user", "for": TEXT, "t": 5, "default": True}))
check(fit(q, A).get("mode") != "agent" and fit(q, A).get("font") in (None, "en_comic"), "this app's letters chosen for a caption: they stay what they were")
check(all(fit(x, TOLD) == f0[TOLD] for x in ("20260101-000070_app", "20260101-000074_plain", "20260101-000078_chosen")), "a line in a panel is lettered as ever")

# the stored look when the text changes (letter_write.new_text), and the report's lettering in a project file
lk = {"v": LL.V, "by": "model", "for": "OLD", "t": 5, "spec": {"lines": ["OLD"]}}
got = []
for e, u in (({"tr": "OLD", "look": lk}, None), ({"tr": "OLD", "look": lk, "scale": 1.2}, None), ({"tr": "OLD", "look": lk}, {"font": "en_comic"}),
             ({"tr": "OTHER", "look": lk, "scale": 1.2}, None), ({"tr": "OLD", "look": dict(lk, by="agent"), "scale": 1.2}, None)):
    getattr(letter_write, "new_text", lambda e, u: None)(e, u)
    got.append(e["look"]["for"])
check(got == ["OLD", "", "", "OLD", "OLD"], f"a size or font the line had with its planned lettering is noted with it, one it got later is not ({got})")
# a project saved to its file and opened again (projfile.py): its captions go on in the same look
cfg["features"] = {**(cfg.get("features") or {}), "project_file": True}
q = project("20260101-000060_file", lambda es: (es[A].pop("look"), es[A].update(tr=NEW)))
app._set(q, options=app.resolve_options({**app.read(q)["options"], "caps": False}))   # (every option written out, as a real project has them)
data = io.BytesIO()
projfile.write(app, q, data)
o = projfile.open_project(app, data)[0]
check(same(pic(o), pic(q)) and fit(o, A) == fit(q, A), "saved and opened: the page as it was")
edit(q, TOLD, tr="Another fine day")
edit(o, TOLD, tr="Another fine day")
check(fit(o, A).get("mode") == "agent" and same(pic(o), pic(q)), f"... a caption without a look of its own is lettered in the project's look when another line changes ({fit(o, A)})")
edit(q, A, tr=TEXT)
edit(o, A, tr=TEXT)
check(fit(o, A).get("mode") == "agent" and same(pic(o), pic(q)), f"... and with new words ({fit(o, A)})")
one = art_plan.Captions(app, o)
check((one.look(type("Kid", (), {"ask": lambda self, q: {"captions": []}})(), "001", "en") or {}).get("face") == LOOK["face"] and not one.asked, "... pages still to come have it too, no model is asked for another")

projfile.FIT({"1": {"mode": "agent", "made": made or {}}}, "fit")
try:
    projfile.FIT({"1": {"mode": "agent", "made": {"spec": {"lines": "x"}}}}, "fit")
    check(False, "a project file with a damaged lettering in a report is refused")
except Exception as e:   # noqa: BLE001
    check("made" in str(e), f"a project file with a damaged lettering in a report is refused ({e})")

check.done()
