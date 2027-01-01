# SPDX-License-Identifier: AGPL-3.0-only
"""The artwork-lettering planner (transapp/art_plan.py + worker/art_plan.py) with the stand-ins: the stand-in
pages (line 1 in a balloon, line 2 on the art at the top right, line 3 a sound effect kept as drawn), the real planner
worker, and scripted model answers made from the request itself (its PIECE data and width guide):
- a good answer: kept after its one review (2 answers), the line's look by "model" for its translation, inside the page;
  the first request at temperature 0.7 with one picture, the review at 0.3 with the two-panel picture and the checks;
- an answer that runs off the picture: the review says so ("Cut:"), the next round is kept;
- every round off the picture, each another way: 3 answers, no look, the line's record says this app letters it
  ("checks"); the same failing answer twice: 2 answers, the same record;
- an answer with another text: asked once more with the reason (the conversation keeps the answer), then kept;
- answers that are no JSON: asked once more, then this app letters it ("unusable");
- an empty answer ("" for a request the model refused): a failed round, the next round asks the same
  again; empty every round: this app letters it ("empty");
- a balloon line and a kept sound effect are never planned; a line planned for its text is not planned again;
- the project's translator decides: its requests go to the local model ("local"), for the first run, a line translated
  again and a page translated again alike; an outage of the model (a Down) reaches the caller, nothing is recorded for
  the line;
- the switch [features] art_plan off: no request, no record;
- wanted(): a person's size / font / direction / frame, an agent's lettering, a hand text box, a line waiting for its
  new translation are left out;
- the letterer: a stale look by "model" is lettered by this app without a note, an agent's stale look keeps its note;
- when a line's rounds end ([art_plan]): a first answer rated top (read back in full by a line reader,
  letters near the original's size) is kept without a review, never one without a read-back; the same failing
  lettering again ends the rounds; a short review (off by default) is answered as the changed fields only and laid
  over the last answer, and the plain review's text is the one it was.
Made-up pages and texts only. Usage: <python with numpy / Pillow / OpenCV> tests/test_art_plan.py"""
import json
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests.art_answers import images_of, is_art, scripted, texts_of  # noqa: E402
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import art_plan, config, line_looks  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker import agent_letters  # noqa: E402
from transapp.worker import art_plan as W  # noqa: E402

REVIEW_MARK = "checking your own work"
check = Check()


class ArtLLM(FakeLLM):
    """The stand-in model; planner requests (no schema, the planner's prompt) get the scripted answers in `modes`."""

    def __init__(self):
        super().__init__()
        self.modes, self.art = [], []

    def reply_for(self, body):
        msgs = body.get("messages", [])
        if is_art(msgs):
            with self.lock:
                self.art.append(body)
                mode = self.modes.pop(0) if self.modes else "good"
            return scripted(msgs, mode)
        return super().reply_for(body)




root = tmp_root("art_plan_")
fake = ArtLLM().start()
fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
cfg = make_cfg(root, fake.url, features={"art_plan": True})
cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")    # the app's shipped fonts (the planner's renderer draws with them)
gate = Gate(cfg)
base_llm = Llm(cfg, gate)
jobs = Jobs(cfg, base_llm, gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
PNG = page_png()


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def trans(jid, p="001"):
    return rj(jobs.path(jid, "trans", p + ".json"))["units"]


def done(jid, timeout=120):
    return wait_for(lambda: jobs.read(jid)["state"] in ("done", "error", "stopped") and jobs.current != jid, timeout) \
        and jobs.read(jid)["state"] == "done"


def art_cfg(**kw):
    """config.toml [art_plan] for the next projects (no key: the defaults)."""
    jobs.cfg["art_plan"] = dict(config.DEFAULTS["art_plan"], **kw)


def project(title, modes=None, router=None):
    """A one-page project run to the end with these scripted answers -> (id, the planner requests it made)."""
    jobs.llm = router or base_llm
    sink = router.modes if router else fake.modes
    sink[:] = list(modes or [])
    n = len(router.calls) if router else len(fake.art)
    jid = jobs.create(title, [], [("1.png", PNG)], {"src": "ja", "dst": "en"})
    ok = done(jid)
    check(ok, f"{title}: project done")
    reqs = (router.calls[n:] if router else [b for b in fake.art[n:]])
    return jid, reqs


def bubble_untouched(jid, case):
    t = trans(jid)
    check("art" not in t["1"] and "look" not in t["1"] and "art" not in t.get("3", {}) and "look" not in t.get("3", {}),
          f"{case}: the balloon line and the kept sound effect have no plan and no look")


def look_inside(look, lay):
    x1, y1, x2, y2 = [u for u in lay["units"] if u["id"] == 2][0]["bbox"]
    cx, cy = look["spec"]["center"]
    return x1 <= cx <= x2 and y1 <= cy <= y2


# ---------------------------------------------------------------- a good answer: kept after its review
jid, reqs = project("Made-up sign good", ["good", "good"])
t = trans(jid)
lay = rj(jobs.path(jid, "layout", "001.json"))
u2 = t["2"]
check(len(reqs) == 2, f"good: 2 answers (the first + one review), got {len(reqs)}")
check(u2.get("art", {}).get("got") == "look" and u2["art"].get("rounds") == 2 and u2["art"].get("with") == "local"
      and u2["art"].get("for") == u2["tr"] and isinstance(u2["art"].get("s"), (int, float)),
      f"good: the line's record (got look, 2 rounds, local, for its text): {u2.get('art')}")
look = u2.get("look") or {}
check(look.get("by") == "model" and look.get("for") == u2["tr"] and look.get("spec", {}).get("lines") == [u2["tr"]]
      and line_looks.state(u2) == "agent", "good: the look by 'model' for the translation, its lines = the translation")
check(look_inside(look, lay), f"good: the look's centre (page px) inside the line's box: {look.get('spec', {}).get('center')}")
first, review = reqs
check(first.get("temperature") == 0.7 and review.get("temperature") == 0.3, "good: first answer at 0.7, the review at 0.3")
check(len(images_of(first["messages"][-1])) == 1 and len(images_of(review["messages"][-1])) == 1,
      "good: one picture in each request")
rtext = "\n".join(texts_of(review["messages"][-1]))
check(REVIEW_MARK in rtext and "YOUR LETTERING" in rtext and "What our checks found in it:" in rtext
      and "Your last answer:" in rtext, "good: the review shows the two panels, the last answer and the checks")
check("response_format" not in first, "good: no JSON grammar is sent (the prompt asks for JSON)")
bubble_untouched(jid, "good")
check(os.path.isfile(jobs.path(jid, "out", "001.png")), "good: the page is lettered")
# planned for its text: not again
n = len(fake.art)
r = art_plan.plan_pages(jobs, jid, ["001"])
check(r["lines"] == 0 and len(fake.art) == n, "a line planned for its text is not planned again")

# ---------------------------------------------------------------- off the picture, then right
jid, reqs = project("Made-up sign off then good", ["off", "good"])
u2 = trans(jid)["2"]
rtext = "\n".join(texts_of(reqs[1]["messages"][-1]))
check(len(reqs) == 2 and "Cut: your lettering runs off the picture" in rtext,
      f"bad then good: the review names the cut ({len(reqs)} answers)")
check(u2.get("art", {}).get("got") == "look" and look_inside(u2.get("look") or {}, lay),
      "bad then good: the second round is kept (inside the box)")

# ---------------------------------------------------------------- every round off the picture: this app letters it
jid, reqs = project("Made-up sign all off", ["off", "off2", "off"])
u2 = trans(jid)["2"]
check(len(reqs) == 3, f"all bad: the cap of 3 answers, got {len(reqs)}")
check("look" not in u2 and u2.get("art", {}).get("got") == "app" and u2["art"].get("why") == "checks"
      and u2["art"].get("rounds") == 3 and u2["art"].get("for") == u2["tr"],
      f"all bad: no look, the record says this app letters it: {u2.get('art')}")
check(jobs.read(jid).get("error") in (None, "") and os.path.isfile(jobs.path(jid, "out", "001.png")),
      "all bad: no error for the person, the page is lettered (this app's letterer)")
bubble_untouched(jid, "all bad")
# the same failing lettering twice: the rounds end there ([art_plan] stop_on_repeat), the third answer is not asked
jid, reqs = project("Made-up sign off twice", ["off", "off", "good"])
u2 = trans(jid)["2"]
check(len(reqs) == 2 and "look" not in u2 and u2.get("art", {}).get("got") == "app" and u2["art"].get("why") == "checks"
      and u2["art"].get("rounds") == 2 and os.path.isfile(jobs.path(jid, "out", "001.png")),
      f"the same failing answer twice: 2 answers, this app letters it: {len(reqs)}, {u2.get('art')}")
fake.modes[:] = []
art_cfg(stop_on_repeat=False)
jid, reqs = project("Made-up sign off twice, rule off", ["off", "off", "good"])
check(len(reqs) == 3 and trans(jid)["2"].get("art", {}).get("got") == "look",
      f"stop_on_repeat off: the third answer is asked and kept ({len(reqs)} answers)")
# a short review through the real worker ([art_plan] short_review): "{}" = the same lettering again, kept
art_cfg(short_review=True)
jid, reqs = project("Made-up sign short review", ["good", "same"])
u2 = trans(jid)["2"]
rtext = "\n".join(texts_of(reqs[-1]["messages"][-1]))
check(len(reqs) == 2 and u2.get("art", {}).get("got") == "look" and u2["art"].get("rounds") == 2
      and "answer with an empty JSON object: {}" in rtext and "corrected, complete JSON object" not in rtext,
      f"short review: the review asks for the changed fields only, '{{}}' keeps the lettering ({len(reqs)}, {u2.get('art')})")
art_cfg(short_review=False)
jid, reqs = project("Made-up sign plain review, empty object", ["good", "same", "good"])
check(len(reqs) == 3 and "corrected, complete JSON object" in "\n".join(texts_of(reqs[1]["messages"][-1]))
      and "Your answer could not be used" in texts_of(reqs[2]["messages"][-1])[0]
      and trans(jid)["2"].get("art", {}).get("got") == "look",
      f"plain review (short_review off): the whole object is asked for; '{{}}' is no answer and is asked once more "
      f"({len(reqs)} answers)")
art_cfg()

# ---------------------------------------------------------------- another text: asked again with the reason
jid, reqs = project("Made-up sign other text", ["other", "good", "good"])
u2 = trans(jid)["2"]
retry = reqs[1]["messages"]
check(len(reqs) == 3 and [m["role"] for m in retry][-2:] == ["assistant", "user"]
      and "Your answer could not be used" in texts_of(retry[-1])[0] and "SOMETHING ELSE" in retry[-2]["content"],
      "another text: asked once more, the conversation keeps the answer and says why")
check(u2.get("art", {}).get("got") == "look" and u2["art"].get("rounds") == 3, f"another text: then kept: {u2.get('art')}")

# ---------------------------------------------------------------- no JSON twice: this app letters it
jid, reqs = project("Made-up sign junk", ["junk", "junk"])
u2 = trans(jid)["2"]
check(len(reqs) == 2 and "look" not in u2 and u2.get("art", {}).get("why") == "unusable",
      f"no JSON twice: 2 answers, no look, why unusable: {u2.get('art')}")

# ---------------------------------------------------------------- a fenced answer is read
jid, reqs = project("Made-up sign fenced", ["fenced", "fenced"])
check(trans(jid)["2"].get("art", {}).get("got") == "look", "a ```json fenced answer is read")

# ---------------------------------------------------------------- the switch off
jobs.cfg["features"]["art_plan"] = False
jid, reqs = project("Made-up sign switch off", ["good"])
check(not reqs and "art" not in trans(jid)["2"] and "look" not in trans(jid)["2"],
      "switch off: no planner request, no record, no look")
jobs.cfg["features"]["art_plan"] = True
fake.modes[:] = []
JID_OFF = jid

# a plain project: the local model
fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
jid, reqs = project("Made-up sign local again", ["good", "good"])
check(len(reqs) == 2 and trans(jid)["2"].get("art", {}).get("with") == "local", "a plain project: the local model")
# a plain line translated again: the local model again
n = len(fake.art)
fake.lines = {1: "HELLO THERE", 2: "NEW HOURS", 3: "BANG"}
jobs.edit(jid, "001", [{"id": 2, "retranslate": True}])
check(done(jid) and len(fake.art) > n and trans(jid)["2"].get("art", {}).get("for") == "NEW HOURS"
      and trans(jid)["2"]["art"].get("with") == "local", "a plain line translated again: planned by the local model")

# ---------------------------------------------------------------- wanted(): what is left out
lay_w = {"units": [{"id": 1, "bubble": 0, "src": "a", "bbox": [0, 0, 9, 9]},
                   {"id": 2, "bubble": None, "src": "b", "bbox": [0, 0, 9, 9]},
                   {"id": 3, "bubble": None, "src": "c", "bbox": [0, 0, 9, 9], "kind": "sfx"},
                   {"id": 4, "bubble": None, "src": "d", "bbox": [0, 0, 9, 9]},
                   {"id": 5, "bubble": None, "src": "e", "bbox": [0, 0, 9, 9]},
                   {"id": 6, "bubble": None, "src": "f", "bbox": [0, 0, 9, 9], "hand": True},
                   {"id": 7, "bubble": None, "src": "g", "bbox": [0, 0, 9, 9]},
                   {"id": 8, "bubble": None, "src": "h", "bbox": [0, 0, 9, 9]},
                   {"id": 9, "bubble": None, "src": "i", "bbox": [0, 0, 9, 9]},
                   {"id": 10, "bubble": None, "src": "j", "bbox": [0, 0, 9, 9], "low": True}]}
units_w = {"1": {"tr": "A"}, "2": {"tr": "B"}, "3": {"tr": "C"}, "4": {"tr": "D", "scale": 1.2},
           "5": {"tr": "E", "look": {"v": 1, "by": "agent", "for": "E", "spec": {"lines": ["E"]}}},
           "6": {"tr": "F"}, "7": {"tr": "G", "redo": True}, "8": {"tr": "H", "art": {"for": "H", "got": "app"}},
           "9": {"tr": "I", "look": {"v": 1, "by": "model", "for": "OLD", "spec": {"lines": ["OLD"]}}}, "10": {"tr": "J"}}
got = [w[0] for w in art_plan.wanted(lay_w, units_w, {})]
check(got == [2, 9], f"wanted: only the plain art line and the one with a stale plan ({got})")
check([w[0] for w in art_plan.wanted(lay_w, units_w, {"sfx": True})] == [2, 3, 9], "wanted: 🔊 on letters the sound effect")
units_w["10"]["keep"] = False
check(10 in [w[0] for w in art_plan.wanted(lay_w, units_w, {})], "wanted: an unsure piece a person switched on")
check(art_plan.on({"features": {}}) and not art_plan.on({"features": {"art_plan": False}})
      and not art_plan.on({"features": {"art_plan": "false"}}), "on(): default on; false / 'false' off")
check(art_plan.answered_by(jobs) == "local", "answered_by: local (the translator model this app runs)")

# ---------------------------------------------------------------- the worker's verdicts
check(W.good({"edge": [], "visible": True, "ocr": None, "shrunk": 1.0, "balloon": 0, "letters": 0}), "good(): a clean check")
check(not W.good({"edge": [], "visible": True, "ocr": 0.5}) and not W.good({"edge": ["right"], "visible": True})
      and not W.good({"edge": [], "visible": True, "balloon": 0.05}) and not W.good({"edge": [], "visible": False}),
      "good(): poor reading / cut / on a balloon / not visible fail")
check(W.accept({"edge": [], "visible": True, "height_ratio": 1.1}) and not W.accept({"edge": [], "visible": True,
                                                                                        "height_ratio": 2.6}),
      "accept(): letters far from the original's size are not used")
check(W.score({"edge": [], "visible": True, "ocr": 0.9, "height_ratio": 1.0}) >
      W.score({"edge": [], "visible": True, "ocr": 0.9, "height_ratio": 1.9}) >
      W.score({"edge": ["right"], "visible": True, "ocr": 1.0, "height_ratio": 1.0}), "score(): placed, then near size")
check(not W.good({"edge": [], "visible": True, "art": 0.2}) and W.good({"edge": [], "visible": True, "art": 0.05})
      and W.score({"edge": [], "visible": True, "art": 0.0})[0] == 1 and W.score({"edge": [], "visible": True,
                                                                                    "art": 0.2})[0] == 0,
      "good() / score(): letters on the drawn art beside the spot fail and are not 'placed'")


def art_piece(caps=False, text="OPEN"):
    """A made-up page: white surface with the line's box, a drawn blue shape just below it (inside the piece's frame)."""
    Wa, Ha = 400, 200
    pg = W.Page.__new__(W.Page)
    u = {"id": 1, "bubble": None, "bbox": [40, 80, 160, 120], "blocks": [], "src": "x", "kind": "text"}
    pg.name, pg.W, pg.H, pg.lay = "001", Wa, Ha, {"w": Wa, "h": Ha, "blocks": [], "units": [u]}
    clean = np.full((Ha, Wa, 3), 255, np.uint8)
    clean[125:170, 30:200] = (30, 60, 200)
    pg.src, pg.clean = clean.copy(), clean
    pg.tlab, pg.blab = np.zeros((Ha, Wa), np.int32), np.zeros((Ha, Wa), np.uint8)
    pg.bmap, pg.units, pg.shipped, pg.caps = {}, {1: u}, True, caps
    return W.Piece(pg, u, text, "en")


# the project's caps option (5c): on = the plan is drawn in capitals, whatever case the model chose
for caps in (False, True):
    pc = art_piece(caps, "Open late")
    first = pc.first_messages()
    ans = json.loads(scripted(first, "good"))
    ans["case"], ans["lines"] = "as_is", ["Open late"]
    r = pc.check(json.dumps(ans))
    got = (r.get("spec") or {}).get("lines")
    if caps:
        check(r.get("usable") and got == ["OPEN LATE"] and W.CASE_CAPS in pc.rules() and W.CASE_RULE not in pc.rules()
              and '"OPEN LATE"' in pc.facts_text(),
              f"caps on: the plan is drawn in capitals, the rules say so, the room guide is measured in capitals ({got})")
    else:
        check(r.get("usable") and got == ["Open late"] and W.CASE_RULE in pc.rules() and '"Open late"' in pc.facts_text(),
              f"caps off: the model's case is kept ({got})")
check(W.Page.__init__.__code__.co_names.count("job_options") >= 1, "the worker's page reads the caps option from job.json")

# a sound word on two lines with a thick edge: lines that touch in the picture are not taken for one tall letter
pg_t = W.Page.__new__(W.Page)
u_t = {"id": 1, "bubble": None, "bbox": [220, 130, 380, 270], "blocks": [], "src": "\ub0e0\ub0e0", "kind": "sfx"}
pg_t.name, pg_t.W, pg_t.H, pg_t.lay = "001", 600, 400, {"w": 600, "h": 400, "blocks": [], "units": [u_t]}
pg_t.clean = np.full((400, 600, 3), 150, np.uint8)
pg_t.src, pg_t.tlab, pg_t.blab = pg_t.clean.copy(), np.zeros((400, 600), np.int32), np.zeros((400, 600), np.uint8)
pg_t.bmap, pg_t.units, pg_t.shipped, pg_t.caps = {}, {1: u_t}, True, False
told = {}
for px in (44, 20):
    pc = W.Piece(pg_t, u_t, "\u00d1am \u00f1am", "es")
    pc.facts = dict(pc.facts or {}, src_px=52.0, src_fill="#ffffff", src_outline="#000000", src_angle=0.0)
    ans = json.loads(scripted(pc.first_messages(), "good"))
    ans.update(face="shout", weight=4, lines=["\u00d1AM", "\u00d1AM"], letter_height_px=round(px * pc.s, 1), fill="#ffffff",
               outline={"color": "#000000", "width_px": round(4 * pc.s, 1)})
    r = pc.check(json.dumps(ans))
    told[px] = ((r.get("check") or {}).get("height_ratio"), r.get("accept"), any("clear difference" in f for f in r.get("findings") or []))
check(told[44][0] and 0.85 <= told[44][0] <= 1.15 and told[44][1] and not told[44][2],
      f"two lines that touch, set at the original's size: measured so, and used ({told[44]})")
check(told[20][0] and told[20][0] < W.SIZE_CLEAR[0] and told[20][2],
      f"two lines that touch, set at less than half of it: the planner hears that they are too small ({told[20]})")

# the box floor (12-11, a deployed defect: a sign's letters measured at 3.4 px in a 96 x 55 box, planned at 5 px and kept)
_ok = {"edge": [], "visible": True, "height_ratio": 1.47}
check(not W.accept(dict(_ok, letter_height_px=20, box_floor_px=33)) and W.accept(dict(_ok, letter_height_px=40,
                                                                                       box_floor_px=33))
      and W.accept(dict(_ok, letter_height_px=20, box_floor_px=None)) and W.accept(dict(_ok, letter_height_px=None,
                                                                                         box_floor_px=33)),
      "accept(): letters under the plan's box floor are not used, whatever their share of the measured size")
check(not W.accept(dict(_ok, letter_height_px=40, box_floor_px=33, src_px=10, src_floor_px=24))
      and W.accept(dict(_ok, letter_height_px=40, box_floor_px=33, src_px=30, src_floor_px=24))
      and W.accept(dict(_ok, letter_height_px=40, box_floor_px=33, src_px=None, src_floor_px=24)),
      "accept(): nothing is used while the measured original is under its own box floor (the measure is wrong)")
check(W.score(dict(_ok, ocr=0.9, height_ratio=1.9, letter_height_px=40, box_floor_px=33)) >
      W.score(dict(_ok, ocr=0.9, height_ratio=1.0, letter_height_px=20, box_floor_px=33)),
      "score(): a round under the box floor comes after a usable one that is off the measured size")


# no row begins with a mark that closes: neither in the rows the model is shown as an example nor in the ones it answers with
for dst, text, bad, whole in (("zh-hans", "今天有热面包，明天没有面包，后天再来！", ["今天有热面包", "，明天没有面包", "，后天再来！"], ["今天有热面包，", "明天没有面包，", "后天再来！"]),
                              ("fr", "Du pain frais ! Et du miel !", ["Du pain frais", "! Et du miel", "!"], ["Du pain frais !", "Et du miel !"])):
    pc = art_piece(text=text)
    pc.dst, pc.vertical, pc.can_vertical = dst, dst != "fr", dst != "fr"
    ways = pc.layouts()
    shown = [rows for rows, _stacked, _w in ways]
    got = pc.to_page({"lines": bad})["lines"]
    check(len(shown) > 1 and (dst == "fr" or sum(stacked and len(rows) > 1 for rows, stacked, _w in ways) == 2) and all("".join("".join(r).split()) == "".join(text.split()) and not any(x[0] in "，！!" for x in r) for r in shown),
          f"{dst}: the rows shown as an example never begin with a mark ({shown})")
    check(got == whole, f"{dst}: nor do the rows of its answer ({got})")


def sign_piece(src_px=3.4, angle=0.0, src="출구", text="出口"):
    """A made-up sign: a grey plate on a white page, the line's 96 x 55 box on it, 2 source characters; its measured
    letter size is GIVEN (src_px: 3.4 = the defect's wrong measure; None = not measured), as is its turn."""
    Wa, Ha = 400, 200
    pg = W.Page.__new__(W.Page)
    u = {"id": 1, "bubble": None, "bbox": [150, 70, 246, 125], "blocks": [], "src": src, "kind": "text"}
    pg.name, pg.W, pg.H, pg.lay = "001", Wa, Ha, {"w": Wa, "h": Ha, "blocks": [], "units": [u]}
    clean = np.full((Ha, Wa, 3), 255, np.uint8)
    clean[60:135, 130:266] = 205
    pg.src, pg.clean = clean.copy(), clean
    pg.tlab, pg.blab = np.zeros((Ha, Wa), np.int32), np.zeros((Ha, Wa), np.uint8)
    pg.bmap, pg.units, pg.shipped, pg.caps = {}, {1: u}, True, False
    pc = W.Piece(pg, u, text, "ja")
    pc.facts = dict(pc.facts or {}, src_px=src_px, src_fill="#000000", src_outline=None, src_angle=angle)
    return pc


def sign_rounds(pc):
    """-> (a round at the box's size, a round at 1.47 x a 3.4 px measure: what the deployed plan drew)."""
    spec_s = json.loads(scripted(pc.first_messages(), "good"))
    r_good = pc.check(json.dumps(spec_s))
    spec_s["letter_height_px"] = round(3.4 * pc.s * 1.47, 1)
    return r_good, pc.check(json.dumps(spec_s))


pc = sign_piece()                                                  # the deployed defect: measured at 3.4 px
r_good, r_tiny = sign_rounds(pc)
c_t, c_g = r_tiny.get("check") or {}, r_good.get("check") or {}
check(r_tiny.get("usable") and r_tiny.get("good") and c_t.get("height_ratio")
      and W.SIZE_ACCEPT[0] <= c_t["height_ratio"] <= W.SIZE_ACCEPT[1] and c_t["src_px"] < c_t["src_floor_px"]
      and c_t["letter_height_px"] < c_t["box_floor_px"] and not r_tiny.get("accept"),
      f"the box floors: a plan at 1.47 x a wrong 3.4 px measure passes every other check but is not used ({c_t})")
check(r_good.get("usable") and r_good.get("good") and not r_good.get("accept"),
      f"the box floors: while the measure is under its box floor no plan is used, not even one at the box's size ({c_g})")
pc = sign_piece(src_px=None)                                       # not measured: only the plan's floor speaks
r_good, r_tiny = sign_rounds(pc)
c_t, c_g = r_tiny.get("check") or {}, r_good.get("check") or {}
check(r_tiny.get("usable") and r_tiny.get("good") and c_t.get("height_ratio") is None
      and c_t["letter_height_px"] < c_t["box_floor_px"] and not r_tiny.get("accept"),
      f"the box floors: unmeasured, a plan drawn at 5 px in a 96 x 55 box is not used ({c_t})")
check(r_good.get("accept") and c_g["letter_height_px"] >= c_g["box_floor_px"]
      and tuple(r_good["score"]) > tuple(r_tiny["score"]),
      f"the box floors: unmeasured, the same piece planned at the box's size is used and scores above ({c_g})")
f0 = pc.floors()
check(f0[0] and f0[0] == f0[1] and sign_piece(angle=30.0).floors() == (None, None) and sign_piece(angle=5.0).floors() == f0
      and sign_piece(src="  ").floors() == (None, None) and sign_piece(src_px=40.0).floors() == f0
      and sign_piece(text="Closed for the holidays").floors()[1] < f0[1]
      and sign_piece(text="Closed for the holidays").floors()[0] == f0[0],
      f"the box floors: none for a turned line or without a source text; never from the measured size; a longer "
      f"translation lowers the plan's floor only ({f0})")

pc = art_piece()
first = pc.first_messages()
r_ok = pc.check(scripted(first, "good"))
spec_d = json.loads(scripted(first, "good"))
spec_d["center"] = [spec_d["center"][0], (148 - pc.f["crop"][1]) * pc.f["scale"]]   # moved down onto the blue shape
r_art = pc.check(json.dumps(spec_d))
check(r_ok.get("usable") and r_ok["check"].get("art", 1) <= W.ART_BAD and r_ok.get("good"),
      f"the check: letters on the surface of the spot are not on the art ({r_ok.get('check', {}).get('art')})")
check(r_art.get("usable") and r_art["check"].get("art", 0) > W.ART_BAD and not r_art.get("good")
      and not r_art.get("accept") and any(f.startswith("On the art:") for f in r_art.get("findings") or []),
      f"the check: letters moved onto the drawn shape fail, with an 'On the art' finding ({r_art.get('check', {}).get('art')})")


def banner_piece(busy=False, src="x"):
    """A made-up page: a grey photo with a magenta banner (rows 80-120) and the line's letters on the banner (the
    page's text mask marks them); busy=True: the ground is many-coloured everywhere (a sound word over busy art).
    `src` = the original's text (its characters set the box floors)."""
    Wa, Ha = 400, 200
    pg = W.Page.__new__(W.Page)
    u = {"id": 1, "bubble": None, "bbox": [60, 88, 340, 112], "blocks": [], "src": src, "kind": "text"}
    pg.name, pg.W, pg.H, pg.lay = "001", Wa, Ha, {"w": Wa, "h": Ha, "blocks": [], "units": [u]}
    if busy:
        clean = np.random.default_rng(7).integers(0, 256, (Ha, Wa, 3)).astype(np.uint8)
    else:
        clean = np.full((Ha, Wa, 3), 90, np.uint8)
        clean[80:120, 20:380] = (150, 20, 90)
    pg.src, pg.clean = clean.copy(), clean
    pg.tlab, pg.blab = np.zeros((Ha, Wa), np.int32), np.zeros((Ha, Wa), np.uint8)
    pg.tlab[94:106, 70:330] = 1
    pg.bmap, pg.units, pg.shipped = {}, {1: u}, True
    return W.Piece(pg, u, "OPEN", "en")


for busy in (False, True):
    pc = banner_piece(busy)
    first = pc.first_messages()
    r_on = pc.check(scripted(first, "good"))
    spec_b = json.loads(scripted(first, "good"))
    spec_b["center"] = [spec_b["center"][0], (78 - pc.f["crop"][1]) * pc.f["scale"]]   # half above the banner's edge
    r_off = pc.check(json.dumps(spec_b))
    s_on, s_off = r_on.get("check", {}).get("surface"), r_off.get("check", {}).get("surface")
    if not busy:
        check(r_on.get("usable") and s_on is not None and s_on <= W.SURFACE_BAD and r_on.get("good"),
              f"the surface check: letters on the banner stay on its surface ({s_on})")
        check(r_off.get("usable") and (s_off or 0) > W.SURFACE_BAD and not r_off.get("good") and not r_off.get("accept")
              and W.score(r_off["check"])[0] == 0
              and any(f.startswith("Off its surface:") for f in r_off.get("findings") or []),
              f"the surface check: letters moved half off the banner fail, with an 'Off its surface' finding ({s_off})")
    else:
        check(r_off.get("usable") and (s_off or 0) <= W.SURFACE_BAD
              and not any(f.startswith("Off its surface:") for f in r_off.get("findings") or []),
              f"the surface check: on a many-coloured ground the same move is not called off its surface ({s_off})")
check(not W.good({"visible": True, "edge": [], "surface": 0.2}) and W.good({"visible": True, "edge": [], "surface": 0.03}),
      "verdict: a plan off its surface is not good; a little beyond the box on the same ground is")
check(W.extract_json('<think>{"a": 1}</think> here: {"b": 2,}')[0] == {"b": 2}, "extract_json: think block, trailing comma")
check(W.similarity("Open, all night!", "OPEN ALL NIGHT") == 1.0 and W.similarity("Café", "CAFE", True) == 1.0,
      "similarity: letters only, case and accents folded")

# ---------------------------------------------------------------- the edge guard
def edge_piece(box, Wa=400, Ha=200, panels=None, text="OPEN"):
    """A made-up white page with the line's box (and the layout's panels, when given)."""
    pg = W.Page.__new__(W.Page)
    u = {"id": 1, "bubble": None, "bbox": list(box), "blocks": [], "src": "x", "kind": "text"}
    pg.name, pg.W, pg.H, pg.lay = "001", Wa, Ha, {"w": Wa, "h": Ha, "blocks": [], "units": [u]}
    if panels is not None:
        pg.lay["panels"] = panels
    clean = np.full((Ha, Wa, 3), 255, np.uint8)
    pg.src, pg.clean = clean.copy(), clean
    pg.tlab, pg.blab = np.zeros((Ha, Wa), np.int32), np.zeros((Ha, Wa), np.uint8)
    pg.bmap, pg.units, pg.shipped, pg.caps = {}, {1: u}, True, False
    return W.Piece(pg, u, text, "en")


# the two lines of the hosted check (xcheck_1211_141601, page 007 line 7: an 800 px wide page, the original 87 px
# inside each side): one drawn from side to side with nothing lost, one with 0.89 % lost beyond both sides
pc = edge_piece([87.2, 2383.2, 708.8, 2471.2], 800, 5200)
check(pc.f["crop"][0] == 0 and pc.f["crop"][2] == 800, f"edge guard: the long line's picture spans the page ({pc.f['crop']})")
lim, what, own = pc.edge_room()
check(lim[0] == 0 and lim[2] == 800 and own["left"] == 87 and own["right"] == 91 and what["left"] == "picture",
      f"edge guard: the limits are the picture's sides, the original's own room in whole px ({lim}, {own})")
n_touch = pc.near_edges((0, 2388, 800, 2466), 31, {"lost_share": 0.0, "lost_sides": []})
check(n_touch == {"left": 0, "right": 0},
      f"edge guard: letters touching both page sides, nothing lost, are too near both ({n_touch})")
n_lost = pc.near_edges((0, 2388, 800, 2466), 24, {"lost_share": 0.0089, "lost_sides": ["left", "right"]})
check(n_lost == {"left": -1, "right": -1} and 0.0089 <= W.LOST_BAD,
      f"edge guard: 0.89 % lost beyond both sides (under LOST_BAD) counts as beyond both ({n_lost})")
check(pc.near_edges((10, 2388, 790, 2466), 31, {"lost_share": 0.0}) == {},
      "edge guard: 10 px of room at letters 31 px high keeps the margin (6 px)")
n_big = pc.near_edges((10, 2388, 790, 2466), 100, {"lost_share": 0.0})
check(n_big == {"left": 10, "right": 10}, f"edge guard: 10 px of room at letters 100 px high is too near (15 px) ({n_big})")
check(pc.near_edges((6, 2388, 794, 2466), 31, {"lost_share": 0.0}) == {}
      and pc.near_edges((5, 2388, 794, 2466), 31, {"lost_share": 0.0}) == {"left": 5},
      "edge guard: exactly the margin keeps it, a pixel less does not")
# an original that runs to the page's side: matched, never crossed
pc = edge_piece([0, 2383.2, 708.8, 2471.2], 800, 5200)
check(pc.near_edges((0, 2388, 700, 2466), 31, {"lost_share": 0.0}) == {},
      "edge guard: the original touches the left side, so may the plan (its own room there is 0)")
check(pc.near_edges((0, 2388, 700, 2466), 31, {"lost_share": 0.003, "lost_sides": ["left"]}) == {"left": -1},
      "edge guard: no ink beyond a page side at all, even where the original touches it")
# the panel holding the line (the smallest that holds the box's centre), where the original keeps inside it
pc = edge_piece([100, 80, 250, 120], panels=[[0, 0, 400, 200], [0, 0, 300, 200]])
lim, what, own = pc.edge_room()
check(lim[2] == 300 and what["right"] == "panel" and own["right"] == 50 and what["left"] == "picture",
      f"edge guard: the right limit is the smaller panel's border ({lim}, {what}, {own})")
check(pc.near_edges((110, 85, 296, 115), 20, {"lost_share": 0.0}) == {"right": 4}
      and pc.near_edges((110, 85, 294, 115), 20, {"lost_share": 0.0}) == {},
      "edge guard: 4 px from the panel's border is too near, 6 px is not")
pc = edge_piece([100, 80, 250, 120], panels=[[0, 0, 200, 200]])   # the original crosses this panel's right border
lim, what, own = pc.edge_room()
check(what["right"] == "picture" and lim[2] > 250 and pc.near_edges((110, 85, 296, 115), 20, {"lost_share": 0.0}) == {},
      f"edge guard: a panel border the original itself crosses is no limit ({lim}, {what})")
pc = edge_piece([100, 80, 250, 120], panels=[[0, 0, 300, 200]])
pc.pg.lay["panels_user"] = []   # the person removed every panel
check(pc.edge_room()[1]["right"] == "picture", "edge guard: the person's panels (none) win over the detector's")
pc = edge_piece([100, 80, 250, 120], panels=[[0, 0, 300], {"x": 1}, ["a", 0, 1, 2], [0, 0, float("nan"), 200]])
check(pc.edge_room()[1] == dict.fromkeys(W.SIDES, "picture"), "edge guard: broken panel entries are left out")
pc = edge_piece([100, 80, 250, 120])   # the picture's own side inside the page (no panel)
cx2 = pc.f["crop"][2]
check(cx2 < 400 and pc.near_edges((110, 85, cx2 - 2, 115), 20, {"lost_share": 0.0}) == {"right": 2},
      f"edge guard: 2 px from the picture's side inside the page is too near ({cx2})")
# the verdicts
check(not W.good(dict(TOP_E := {"edge": [], "visible": True, "ocr": 1.0, "shrunk": 1.0, "height_ratio": 1.0,
                                "balloon": 0, "letters": 0, "art": 0, "surface": 0}, near={"right": 2}))
      and W.good(dict(TOP_E, near={})) and not W.accept(dict(TOP_E, near={"left": -1}))
      and not W.top(dict(TOP_E, near={"left": 0})) and W.top(dict(TOP_E, near={}))
      and W.score(dict(TOP_E, near={"right": 2}))[0] == 0 and W.score(dict(TOP_E, near={}))[0] == 1,
      "edge guard: a plan too near an edge is not good, not usable, not top, and not 'placed'")
# through check(): the scripted plan inside the box keeps its room; moved to 2 px from the page's side it does not
pc = edge_piece([300, 80, 390, 120])
first = pc.first_messages()
r_in = pc.check(scripted(first, "good"))
spec_e = json.loads(scripted(first, "good"))
s_e, cx1_e = pc.f["scale"], pc.f["crop"][0]
right_now = cx1_e + r_in["check"]["bbox"][2] / s_e   # page px (the drawn letters' reach)
spec_e["center"] = [spec_e["center"][0] + (400 - 2 - right_now) * s_e, spec_e["center"][1]]
r_near = pc.check(json.dumps(spec_e))
nr = (r_near.get("check") or {}).get("near") or {}
check(r_in.get("usable") and r_in["check"].get("near") == {} and r_in.get("good"),
      f"edge guard (check): the plan inside the box keeps its room ({r_in.get('check', {}).get('near')})")
check(r_near.get("usable") and set(nr) == {"right"} and 0 <= nr["right"] < 6 and r_near["check"]["edge"] == []
      and not r_near.get("good") and not r_near.get("accept") and not r_near.get("top")
      and any(f.startswith("Too near the edge:") and "the picture's right edge" in f for f in r_near.get("findings") or []),
      f"edge guard (check): moved to the page's side it is too near, said in a 'Too near the edge' finding ({nr})")
r_off = pc.check(scripted(first, "off"))
check(r_off.get("usable") and "right" in r_off["check"]["edge"] and "right" in (r_off["check"].get("near") or {})
      and not any(f.startswith("Too near the edge:") for f in r_off.get("findings") or []),
      "edge guard (check): a side the 'Cut' finding names already is not named twice")

# ---------------------------------------------------------------- when a line's rounds end ([art_plan])
TOP = {"edge": [], "visible": True, "ocr": 1.0, "shrunk": 1.0, "height_ratio": 1.0, "balloon": 0, "letters": 0, "art": 0,
       "surface": 0}
check(W.top(TOP) and W.top(dict(TOP, ocr=0.98, height_ratio=1.4)),
      "top(): on the picture, read back in full, letters near the original's size")
check(not W.top(dict(TOP, ocr=None)), "top(): no read-back (a target without a line reader) is never top")
_ok = W.OCR_OK   # (the rating's stand-in number for "no read-back" is what keeps it from top today: the rule must
try:             # hold without it too, whatever a later change rates such an answer)
    W.OCR_OK = 1.0
    check(tuple(W.score(dict(TOP, ocr=None))) == tuple(W.score(TOP)) and not W.top(dict(TOP, ocr=None)) and W.top(TOP),
          "top(): no read-back is never top, also where its rating equals a full read-back's")
finally:
    W.OCR_OK = _ok
check(not W.top(dict(TOP, height_ratio=None)), "top(): no measured letter size is never top")
not_top = ({"ocr": 0.97}, {"ocr": 0.85}, {"height_ratio": 1.6}, {"height_ratio": 0.6}, {"height_ratio": 2.6},
           {"edge": ["right"]}, {"visible": False}, {"art": 0.2}, {"surface": 0.2}, {"balloon": 0.05},
           {"letters": 0.05}, {"shrunk": 0.5}, {"near": {"right": 2}})
check(not any(W.top(dict(TOP, **d)) for d in not_top) and not W.top({}) and not W.top(None),
      "top(): a letter not read back, a clearly other size, a failed check or no check at all is not top")
check(all(W.accept(dict(TOP, **d)) for d in not_top[:4]), "top() is narrower than accept(): such answers are still usable")


class LineChild:
    """A stand-in for the planner's worker: the checks' results in turn; the requests are kept."""

    def __init__(self, results):
        self.results, self.asked = list(results), []

    def ask(self, req):
        self.asked.append(req)
        if req["op"] == "start":
            return {"ok": True, "messages": ["first"]}
        if req["op"] == "check":
            return dict(self.results.pop(0), review=["review after answer %d" % len(self.asked)])
        return {}


class LineJobs:
    """A stand-in for Jobs: chat() answers in turn."""

    def __init__(self, answers, cfg):
        self.answers, self.sent = list(answers), []
        if cfg is not None:
            self.cfg = cfg

    def chat(self, jid, msgs, max_tokens, schema, name, temp):
        self.sent.append(msgs)
        return self.answers.pop(0)


def res(spec, good=False, top=False, score=(0, 0, 0, 0.8)):
    return {"usable": True, "spec": spec, "check": {}, "good": good, "accept": good, "top": top, "score": list(score)}


def line(results, answers=None, cfg="unset", **art):
    child = LineChild(results)
    j = LineJobs(answers or ["an answer"] * 6, ({"art_plan": art} if art else None) if cfg == "unset" else cfg)
    out = art_plan.plan_line(j, "jid", child, "001", 2, "OPEN", "OPEN", "en")
    return out, len(j.sent), child


A, B = {"lines": ["OPEN"], "letter_height_px": 20.0}, {"lines": ["OPEN"], "letter_height_px": 16.0}
BEST = (1, 1, 0, 1.0)
out, n, child = line([res(A, True, True, BEST)])
check(n == 1 and out.get("spec") == A and out["art"].get("got") == "look" and out["art"].get("rounds") == 1,
      f"keep_top: a first answer rated top is kept without a review ({n} answers, {out['art']})")
check(child.asked[0].get("short") is True and [r["op"] for r in child.asked] == ["start", "check", "done"],
      "keep_top: one check; the worker is asked for short reviews by default (short_review on)")
out, n, _c = line([res(A, True, True, BEST), res(B, True, True, BEST)], keep_top=False)
check(n == 2 and out.get("spec") == B and out["art"].get("rounds") == 2,
      f"keep_top off: the top answer is reviewed, the later round wins the tie ({n} answers)")
out, n, _c = line([res(A, True, False, (1, 1, 0, 0.8)), res(A, True, False, (1, 1, 0, 0.8))])
check(n == 2 and out["art"].get("got") == "look" and out["art"].get("rounds") == 2,
      f"keep_top: a good answer that is not top (no read-back) keeps its one review ({n} answers)")
out, n, _c = line([res(A, True, True, BEST)], answers=["", "an answer"])
check(n == 2 and out["art"].get("got") == "look" and out["art"].get("rounds") == 2,
      f"keep_top: after an empty round the first drawn answer, rated top, is kept ({n} requests)")
out, n, _c = line([res(A), res(A), res(B, True)])
check(n == 2 and "spec" not in out and out["art"].get("got") == "app" and out["art"].get("why") == "checks",
      f"stop_on_repeat: the same failing lettering again ends the rounds, this app letters it ({n} answers, {out['art']})")
out, n, _c = line([res(A), res(A), res(B, True)], stop_on_repeat=False)
check(n == 3 and out.get("spec") == B, f"stop_on_repeat off: the third answer is asked ({n} answers)")
out, n, _c = line([res(A), res(B), res(A, True)])
check(n == 3 and out.get("spec") == A and out["art"].get("got") == "look",
      f"stop_on_repeat: a review that changed the lettering and still fails is asked again ({n} answers)")
out, n, _c = line([res(A), res(B, False, False, (1, 0, 0, 0.5)), res(B, False, False, (1, 0, 0, 0.5))])
check(n == 3, f"stop_on_repeat: only an answer equal to the one just before it ends the rounds ({n} answers)")
_o, _n, child = line([res(A, True, True, BEST)], short_review=True)
check(child.asked[0].get("short") is True, "short_review on: the worker is asked for short reviews at the line's start")
_o, _n, child = line([res(A, True, True, BEST)], short_review=False)
check("short" not in child.asked[0] and [r["op"] for r in child.asked] == ["start", "check", "done"],
      "short_review off: the worker is not asked for short reviews (the plain review)")
check(art_plan.rounds_cfg(None) == (True, True, True) and art_plan.rounds_cfg({"art_plan": "x"}) == (True, True, True)
      and art_plan.rounds_cfg({"art_plan": {"keep_top": "false", "short_review": "1"}}) == (False, True, True),
      "rounds_cfg: keep_top, stop_on_repeat and short_review on by default; each can be set")
out, n, _c = line([res(A, True, True, BEST)], cfg=None)
check(n == 1, "plan_line: a stand-in without a config gets the defaults")
check(config.DEFAULTS["art_plan"] == {"keep_top": True, "stop_on_repeat": True, "short_review": True, "captions": True},
      f"config: [art_plan]'s defaults ({config.DEFAULTS['art_plan']})")
os.environ.update({"TRANSAPP_ART_PLAN_SHORT_REVIEW": "1", "TRANSAPP_ART_PLAN_KEEP_TOP": "false", "TRANSAPP_ART_PLAN_CAPTIONS": "0"})
try:
    got = config.load(os.path.join(root, "no_such_config.toml"), secrets=False)["art_plan"]
finally:
    for k in ("TRANSAPP_ART_PLAN_SHORT_REVIEW", "TRANSAPP_ART_PLAN_KEEP_TOP", "TRANSAPP_ART_PLAN_CAPTIONS"):
        os.environ.pop(k, None)
check(got == {"keep_top": False, "stop_on_repeat": True, "short_review": True, "captions": False},
      f"config: TRANSAPP_ART_PLAN_<KEY> sets each ({got})")


class EchoReader:
    """A stand-in line reader: every picture reads as `text`."""

    def __init__(self, text):
        self.text = text

    def read(self, pics, blocks=None):
        return [self.text for _ in pics]


BANNER_SRC = "OPEN ALL NIGHT EVERY DAY"   # 20 characters: the banner's text mask (260 x 12 px) at 12 px letters


def sized_piece(short=False, src=BANNER_SRC):
    """The banner piece with a measured original letter size (12 page px) and its first messages, as serve() sets it.
    Its original is a line as long as the text mask, so 12 px is above its box floor (a one-character original in
    the 280 x 24 px box would put it under, sqrt(0.025 x 280 x 24) = 13 px: the measure is then taken as wrong)."""
    pc = banner_piece(src=src)
    pc.short, pc.msgs = short, pc.first_messages()
    pc.facts["src_px"] = 12.0
    return pc


def review_text(r):
    return "\n".join(texts_of(r["review"][-1]))


def shown_answer(r):
    t = review_text(r)
    return t[t.index("Your last answer:\n") + 18:t.index("\n\nWhat our checks found in it:")]


had = dict(W._READERS)
try:
    tops = {}
    for name, reader in (("none", None), ("reads", EchoReader("OPEN")), ("misreads", EchoReader("OPE"))):
        W._READERS["paddle-en"] = reader
        for size in ("near", "large"):
            pc = sized_piece()
            ans = json.loads(scripted(pc.msgs, "good"))
            ans["letter_height_px"] = pc.src_px() * (1.0 if size == "near" else 1.6)
            r = pc.check(json.dumps(ans))
            tops[name, size] = (r.get("usable"), r.get("accept"), r.get("top"))
    check(tops["reads", "near"] == (True, True, True),
          f"the check: read back in full at the original's size = top ({tops['reads', 'near']})")
    check(tops["none", "near"] == (True, True, False) and tops["none", "large"] == (True, True, False),
          f"the check: without a line reader an accepted answer is not top ({tops['none', 'near']})")
    check(tops["reads", "large"] == (True, True, False) and tops["misreads", "near"][2] is False,
          f"the check: clearly larger letters, or a letter not read back, are not top ({tops['reads', 'large']})")
    # the box floor comes before top: the same answer, read back in full at the measured size, for a one-character
    # original whose 12 px is under its box floor (the measure is wrong) is neither kept nor top
    W._READERS["paddle-en"] = EchoReader("OPEN")
    pc = sized_piece(src="x")
    ans = json.loads(scripted(pc.msgs, "good"))
    ans["letter_height_px"] = pc.src_px()
    r = pc.check(json.dumps(ans))
    ck = r.get("check") or {}
    check(r.get("usable") and ck.get("src_px") and ck.get("src_floor_px") and ck["src_px"] < ck["src_floor_px"]
          and (ck.get("ocr") or 0) >= W.OCR_OK and W.SIZE_CLEAR[0] <= (ck.get("height_ratio") or 0) <= W.SIZE_CLEAR[1]
          and r.get("good") and not r.get("accept") and not r.get("top") and r["score"][2] == -99,
          f"the check: under the original's box floor a full read-back at its size is not kept and not top "
          f"({ck.get('src_px')} < {ck.get('src_floor_px')}, {r.get('accept')}, {r.get('top')}, {r.get('score')})")
    W._READERS["paddle-en"] = None

    # a short review: the changed fields only, laid over the last answer
    ASK_SHORT = W.REVIEW_ASK_SHORT.replace("{{}}", "{}")
    pc = sized_piece(short=True)
    a1 = scripted(pc.msgs, "good")
    check(W.REVIEW_ASK not in pc.msgs[-1]["content"][-1]["text"] and W.RULES_HEAD in pc.msgs[-1]["content"][-1]["text"],
          "short review: the first request is the plain one")
    r1 = pc.check(a1)
    t1 = review_text(r1)
    check(r1.get("usable") and ASK_SHORT in t1 and W.REVIEW_ASK not in t1 and W.RULES_HEAD_SHORT in t1
          and W.RULES_HEAD not in t1 and shown_answer(r1) == a1 and "- `quad`:" in t1,
          "short review: asks for the changed fields only ({} = nothing), names every field, shows the last answer whole")
    r2 = pc.check("{}")
    check(r2.get("usable") and r2["spec"] == r1["spec"] and r2["score"] == r1["score"]
          and json.loads(shown_answer(r2)) == json.loads(a1),
          "short review: {} = the same lettering again; the answer shown stays the whole one")
    h1 = json.loads(a1)["letter_height_px"]
    r3 = pc.check(json.dumps({"letter_height_px": round(h1 * 0.8, 1)}))
    s1, s3 = r1["spec"], r3.get("spec") or {}
    check(r3.get("usable") and s3.get("letter_height_px") < s1["letter_height_px"]
          and sorted(k for k in s1 if s1[k] != s3.get(k)) == ["letter_height_px"] and sorted(s3) == sorted(s1),
          f"short review: one changed field is laid over the last answer, the others stay ({s3.get('letter_height_px')})")
    sh3 = json.loads(shown_answer(r3))
    want = dict(json.loads(a1), letter_height_px=round(h1 * 0.8, 1))
    want.pop("plan")
    check(sh3 == want, "short review: the next review shows the whole answer with the change (the old plan sentence gone)")
    r4 = pc.check('```json\n{"plan": "a little lower", "center": [%s, %s]}\n```' % (want["center"][0], want["center"][1] + 2))
    sh4 = json.loads(shown_answer(r4))
    check(r4.get("usable") and sh4.get("plan") == "a little lower" and sh4["letter_height_px"] == want["letter_height_px"]
          and sh4["center"][1] == want["center"][1] + 2, "short review: a change with its own plan keeps it; changes add up")
    r5 = pc.check(json.dumps({"lines": ["SOMETHING ELSE ENTIRELY"]}))
    check(not r5.get("usable") and "the fields you change only" in r5["retry"][-1]["content"]
          and "complete JSON object only" not in r5["retry"][-1]["content"] and r5["retry"][-2]["role"] == "assistant",
          "short review: a change that cannot be used is asked once more, again for the changed fields only")
    r6 = pc.check("{}", 2)
    check(r6.get("usable") and r6["spec"] == r4["spec"], "short review: the unusable change is not kept: {} is the answer before it")
    r7 = pc.check(a1)
    check(r7.get("usable") and r7["spec"] == r1["spec"] and json.loads(shown_answer(r7)) == json.loads(a1),
          "short review: a whole object is taken as it is")
    # the plain review does not change
    pc = sized_piece()
    r = pc.check(a1)
    t = review_text(r)
    check(W.REVIEW_ASK in t and W.RULES_HEAD in t and ASK_SHORT not in t and W.RULES_HEAD_SHORT not in t
          and t == W.REVIEW.format(W=pc.f["size"][0], H=pc.f["size"][1], PIECE=pc.piece_json(), LANG=pc.lang_name,
                                   FACTS=pc.facts_text(), ANSWER=a1, FINDINGS="- " + "\n- ".join(r["findings"])
                                   if r["findings"] else "- Nothing: no check failed.", RULES=pc.rules()),
          "plain review: the text is the one it was (the whole object is asked for)")
    r = pc.check("{}")
    check(not r.get("usable") and "complete JSON object only" in r["retry"][-1]["content"],
          "plain review: {} is no answer; asked once more for the complete object")
    check(W.REVIEW.count(W.REVIEW_ASK) == 1 and W.REVIEW_SHORT.count(W.REVIEW_ASK_SHORT) == 1
          and W.REVIEW_SHORT.replace(W.REVIEW_ASK_SHORT, W.REVIEW_ASK) == W.REVIEW,
          "the short review's text differs from the plain one in the asking sentences only")
finally:
    W._READERS.clear()
    W._READERS.update(had)

# ---------------------------------------------------------------- the letterer: a stale plan is quiet, an agent's is not
Wp, Hp = 240, 120
lay_l = {"w": Wp, "h": Hp, "blocks": [], "units": [{"id": 1, "bubble": None, "bbox": [20, 20, 220, 100], "blocks": [],
                                                      "src": "x", "kind": "text"}]}


def notes_for(by):
    look = {"v": 1, "by": by, "for": "OLD SIGN", "t": 0,
            "spec": {"lines": ["OLD SIGN"], "letter_height_px": 20, "center": [120, 60]}}
    base = Image.new("RGB", (Wp, Hp), "white")
    arr = np.array(base)
    _done, notes = agent_letters.letter_page(base, arr, arr.copy(), lay_l, {1: {"tr": "NEW SIGN", "look": look}}, {},
                                             "en", "sans", np.zeros((Hp, Wp), bool), [], {},
                                             np.zeros((Hp, Wp), np.int32), np.zeros((Hp, Wp), np.uint8), "ja")
    return notes


check(notes_for("model") == {}, "letterer: a stale look by 'model' is lettered by this app without a note")
check(notes_for("agent") == {1: ["look_stale"]}, "letterer: an agent's stale look keeps its look_stale note")

fake.stop()
check.done()
