# SPDX-License-Identifier: AGPL-3.0-only
"""A line that lost a sentence of its piece: jobs._translate_page asks it once more (the drop check is a hard fault), keeps
a whole answer, and marks "dropped" on a line that comes back short again — the mark the lettered page's report shows and a
hand edit clears. That one question asks the line sentence by sentence and puts the answers together in the source's order. A stand-in model object (no server, no GPU). Made-up text only.
Usage: <python> tests/test_translate_dropped.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import checks, jobs as jobs_mod, translate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()


class Model:
    """Answers page requests from a list of prepared replies (the last one repeats)."""
    vision = False

    def __init__(self, replies):
        self.replies, self.asked, self.pieces = list(replies), 0, []

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        r = self.replies[min(self.asked, len(self.replies) - 1)]
        self.asked += 1
        said = messages[1]["content"]
        said = said if isinstance(said, str) else "".join(x.get("text") or "" for x in said)
        self.pieces.append([json.loads(x) for x in said.split(translate.PIECES_HEAD)[1].split("\n") if x.startswith("{")])
        return json.dumps({"lines": r, "names": []}, ensure_ascii=False)


src_kr = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
one = "It rained at night."
whole = "It rained at night. In the morning the road was wet."
units = [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}]
short = [{"id": 1, "start": "밤에 비", "text": one}]
good = [{"id": 1, "start": "밤에 비", "text": whole}]
# the answer to the question by sentences: each sentence of the piece is a piece of its own there
apart = [{"id": 1, "start": "밤에 비", "text": one}, {"id": 2, "start": "아침에", "text": "In the morning the road was wet."}]
opts = {"src": "ko", "dst": "en", "picture": False}
root = tmp_root("translate_dropped_")
logs = []
cfg = make_cfg(root, "http://127.0.0.1:9")


def run(replies, us=None, o=None):
    global model
    model = m = Model(replies)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    res = jobs._translate_page("x", "001", us or units, {}, "", o or opts)
    return m.asked, res


# ---- a piece of one sentence cut off half-way: asked once more alone; the whole answer is taken without a mark, a second
# cut keeps the mark, and a whole page costs nothing
h_units = [{"id": 1, "kind": "text", "bubble": None, "src": "그렇게 함께 집으로 돌아가는 길."}]
h_all = [{"id": 1, "start": "그렇게", "text": "And so they walked the way home together."}]
h_cut = [{"id": 1, "start": "그렇게", "text": "And so"}]
asked, res = run([h_cut, h_all], h_units)
check(asked == 2 and res["units"]["1"]["tr"] == h_all[0]["text"] and not res["units"]["1"].get("faults"),
      f"a half sentence costs one more request and the whole one is taken, no mark ({asked}, {res['units']['1']})")
asked, res = run([h_cut, h_cut], h_units)
check(asked == 2 and res["units"]["1"].get("faults") == ["dropped"],
      f"cut again: no third request, the line carries the mark ({asked}, {res['units']['1']})")
asked, res = run([h_all], h_units)
check(asked == 1 and not res["units"]["1"].get("faults"), f"a whole one costs nothing ({asked})")

# ---- the check itself: a line with the first sentence only is a drop; the whole line is not
check(checks.dropped(src_kr, one, "ko", "en") and not checks.dropped(src_kr, whole, "ko", "en"),
      "made-up lines: one sentence of two is a drop, both sentences are not")

# ---- a whole answer: no request is spent, no mark
asked, res = run([good])
check(asked == 1 and not res["units"]["1"].get("faults"), f"a whole line is not asked again ({asked}, {res['units']['1']})")

# ---- a short line: asked once more, the whole answer taken, the mark gone
asked, res = run([short, apart])
check(asked == 2, f"a line short of a sentence costs one more request ({asked})")
check([p["text"] for p in model.pieces[1]] == ["밤에 비가 왔다.", "아침에는 길이 젖어 있었다."],
      f"…which asks its two sentences as two pieces ({model.pieces[1]})")
check(res["units"]["1"]["tr"] == whole, f"…and the whole answer replaces the short one ({res['units']['1']['tr']!r})")
check(not res["units"]["1"].get("faults"), "…and the line carries no fault mark")

# ---- short twice: the line stays, marked "dropped"
asked, res = run([short, short])
check(asked == 2 and res["units"]["1"]["tr"] == one, f"a line still short is kept, asked once only ({asked})")
check(res["units"]["1"].get("faults") == ["dropped"], f"…and marked dropped ({res['units']['1'].get('faults')})")
check(logs and "asked again" in logs[-1], f"…the log says the line was asked again ({logs[-1] if logs else ''})")

# ---- the question by sentences, in every direction: three lines asked again together, the one in the middle cut in three;
# the sentences come back in the source's order, a line nobody split keeps its number, and nothing else on the page changes
from transapp import langs  # noqa: E402
SAID = {"ko": ("배고프지? ", "자, 이거 먹어. ", "천천히 먹어도 돼."), "ja": ("お腹すいた？", "ほら、これ食べて。", "ゆっくりでいいよ。"),
        "en": ("Are you hungry? ", "Here, eat this. ", "Take all the time you need."),
        "es": ("¿Tienes hambre? ", "Toma, come esto. ", "Puedes comer despacio."), "pt": ("Está com fome? ", "Tome, coma isto. ", "Pode comer devagar."),
        "fr": ("Tu as faim ? ", "Tiens, mange ça. ", "Prends tout ton temps."), "de": ("Hast du Hunger? ", "Hier, iss das. ", "Lass dir ruhig Zeit."),
        "it": ("Hai fame? ", "Tieni, mangia questo. ", "Mangia pure con calma."), "pl": ("Jesteś głodny? ", "Masz, zjedz to. ", "Możesz jeść powoli."),
        "ru": ("Ты голоден? ", "Вот, съешь это. ", "Можешь есть не спеша."), "id": ("Kamu lapar? ", "Ini, makanlah. ", "Makan pelan-pelan saja."),
        "uk": ("Ти голодний? ", "Ось, з'їж це. ", "Можеш їсти не поспішаючи."),
        "vi": ("Bạn đói à? ", "Này, ăn cái này đi. ", "Cứ ăn từ từ thôi nhé.")}
SAID["zh-hans"] = ("你肚子饿了吗？", "来，把这个吃了吧。", "慢慢吃就可以了，没关系。")
SAID["zh-hant"] = ("你肚子餓了嗎？", "來，把這個吃了吧。", "慢慢吃就可以了，沒關係。")
wrong, tried = [], 0
for a in langs.SRC_LANGS:
    for b in langs.LANGS:
        if a == b:
            continue
        tried += 1
        parts = [x.strip() for x in SAID[b]]
        us = [{"id": i, "kind": "text", "bubble": i, "src": s} for i, s in ((3, SAID[a][0].strip()), (7, "".join(SAID[a])), (9, SAID[a][2]))]
        first = [{"id": 3, "text": parts[0]}, {"id": 7, "text": parts[0]}, {"id": 9, "text": parts[2]}]
        n, r = run([first, [{"id": 1, "text": parts[0]}, {"id": 2, "text": parts[1]}, {"id": 3, "text": parts[2]}]], us, {**opts, "src": a, "dst": b})
        want = ("" if b in ("ja", "zh-hans", "zh-hant") else " ").join(parts)
        got = {k: v["tr"] for k, v in r["units"].items()}
        if n != 2 or got != {"3": parts[0], "7": want, "9": parts[2]} or any(v.get("faults") for v in r["units"].values()):
            wrong.append((a, b, n, got))
check(tried == 210 and not wrong, f"every direction: the short line is whole, in order, for one more question ({tried} directions; wrong: {wrong[:2]})")

# ---- two short lines in one question, answered with the pieces' numbers in another order: each sentence goes home
us = [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}, {"id": 2, "kind": "text", "bubble": 1, "src": "문이 천천히 열렸다. 안에는 아무도 없었다."}]
a1, a2, b1, b2 = "It rained at night.", "In the morning the road was wet.", "The door opened slowly.", "There was nobody inside."
first = [{"id": 1, "text": a1}, {"id": 2, "text": b1}]
asked, res = run([first, [{"id": 4, "text": b2}, {"id": 2, "text": a2}, {"id": 3, "text": b1}, {"id": 1, "text": a1}]], us)
check(asked == 2 and [res["units"][k]["tr"] for k in "12"] == [a1 + " " + a2, b1 + " " + b2],
      f"two lines cut in one question, answered out of order: each whole and in order ({asked}, {res['units']})")
asked, res = run([first, [{"id": 1, "start": "아침에는", "text": a2}, {"id": 2, "start": "밤에 비가", "text": a1}, {"id": 3, "text": b1}, {"id": 4, "text": b2}]], us)
check(asked == 2 and res["units"]["1"]["tr"] == a1 + " " + a2, f"two sentences that traded places are put back ({res['units']['1']})")

# ---- a sentence without an answer: half a line is never put together, the first answer and its mark stay
asked, res = run([short, [{"id": 1, "text": one}, {"id": 2, "text": ""}]])
check(asked == 2 and res["units"]["1"]["tr"] == one and res["units"]["1"].get("faults") == ["dropped"],
      f"a sentence that stayed empty: no third question, the line keeps its mark ({asked}, {res['units']['1']})")
# ---- a sentence that came back without a mark of its own is closed before the next one follows
asked, res = run([short, [{"id": 1, "text": "It rained at night"}, {"id": 2, "text": a2}]])
check(res["units"]["1"]["tr"] == whole, f"two sentences never run into one ({res['units']['1']['tr']!r})")
# ---- a piece with a part the sentence rule does not count (a number alone): asked whole, so nothing of it is left out
odd = "밤에 비가 왔다! 1234! 아침에는 길이 젖어 있었다."
got, whose = translate.by_sentence([{"id": 5, "src": odd}], {5}, "ko")
check([u["src"] for u in got] == [odd] and not whose, f"a piece that cannot be cut without loss is asked whole ({got})")

# ---- lines that slid in the question by sentences: the copied letters say which sentence a line translates; one that is
# another's is no answer, so a sentence that got none is seen and no neighbour's words come into the line
us = [{"id": 7, "kind": "text", "bubble": 0, "src": "밤에 비가 왔다. 우산은 없었다. 아침에는 길이 젖어 있었다."}, {"id": 9, "kind": "text", "bubble": 1, "src": "문이 천천히 열렸다. 안에는 아무도 없었다."}]
first = [{"id": 7, "text": a1}, {"id": 9, "text": b1}]
asked, res = run([first, [{"id": 1, "text": a1, "start": "밤에 비가"}, {"id": 2, "text": a2, "start": "아침에는"}, {"id": 3, "text": b1, "start": "문이 천천히"},
                          {"id": 4, "text": b1, "start": "문이 천천히"}, {"id": 5, "text": b2, "start": "안에는"}]], us)
check(asked == 2 and res["units"]["7"]["tr"] == a1 and res["units"]["7"].get("faults") == ["dropped"],
      f"sentences that slid onto their neighbours are not put together, the mark stays ({res['units']['7']})")
check(res["units"]["9"]["tr"] == b1 + " " + b2 and not res["units"]["9"].get("faults"), f"…and the other line, whole and in place, is taken ({res['units']['9']})")
# ---- a sentence whose part of the question was too long to be asked at all: no answer for it, so no line without it
long_src = "밤에 비가 많이 왔다. 아침에는 길이 젖어 있었다. 우리는 천천히 걸어서 학교에 갔다. 춥다."
said = ["It rained a lot during the night.", "In the morning the road was still wet all over.", "We walked to school slowly and carefully together."]
_fp = Jobs._fit_parts
Jobs._fit_parts = lambda self, jid, page, items, *a, **k: [(items[:3], _fp(self, jid, page, items[:3], *a, **k)[0][1])]
try:
    asked, res = run([[{"id": 1, "text": said[0]}], [{"id": i + 1, "text": s} for i, s in enumerate(said)]], [{"id": 1, "kind": "text", "bubble": 0, "src": long_src}])
finally:
    Jobs._fit_parts = _fp
check(asked == 2 and res["units"]["1"]["tr"] == said[0] and res["units"]["1"].get("faults") == ["dropped"],
      f"three of four sentences are no whole line: the first answer and its mark stay ({res['units']['1']})")
# ---- a line redone with the reader's comment, no other line on the page: the comment and the line so far belong to the
# whole piece, so it is asked whole (a model told to keep "now" would write the whole line for every sentence)
wish = [{**units[0], "wish": {"now": whole, "note": "bigger letters please"}}]
asked, res = run([short, good], wish)
check(asked == 2 and [p["text"] for p in model.pieces[1]] == [src_kr] and res["units"]["1"]["tr"] == whole,
      f"a line with a comment is asked again whole ({model.pieces[-1]}, {res['units']['1']['tr']!r})")

# ---- the mark reaches the lettered page's report (add_trans_faults copies the trans file's marks) and is cleared again
from transapp import jobs as _j  # noqa: E402
tp = os.path.join(root, "trans", "001.json")
fp = os.path.join(root, "out", "001_fit.json")
os.makedirs(os.path.dirname(tp), exist_ok=True)
os.makedirs(os.path.dirname(fp), exist_ok=True)
with open(tp, "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": src_kr, "tr": one, "faults": ["dropped"]}}}, f, ensure_ascii=False)
with open(fp, "w", encoding="utf-8") as f:
    json.dump({"1": {"text": one}}, f, ensure_ascii=False)
_j.add_trans_faults(tp, fp)
fit = json.load(open(fp, encoding="utf-8"))
check(fit["1"].get("faults") == ["dropped"], f"the lettered page's report shows the drop mark ({fit['1'].get('faults')})")
with open(tp, "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": src_kr, "tr": whole}}}, f, ensure_ascii=False)
_j.add_trans_faults(tp, fp)
fit = json.load(open(fp, encoding="utf-8"))
check("faults" not in fit["1"], f"a hand edit that puts the sentence back clears it ({fit['1'].get('faults')})")
check("dropped" in _j.TRANS_FAULTS, "dropped is a fault the trans file owns (so a stale mark is cleared)")

# ---- the retry asks with the reason named (the model is told a sentence may be missing)
m = Model([short, apart])
jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
seen = []
_orig = m.complete
def _spy(messages, **kw):
    seen.append(messages)
    return _orig(messages, **kw)
m.complete = _spy
jobs._translate_page("x", "001", units, {}, "", opts)
check(any("left out" in str(mm).lower() for mm in seen), "the retry tells the model a sentence may have been left out")

# ---- a page whose lines moved is a shift, not a drop: the piece that reads short there carries no drop mark (the page
# re-ask is the repair, and a second line retry for the same disorder would answer the wrong piece)
two = [{"id": 1, "kind": "text", "bubble": 0, "src": "오후 2:15"},
       {"id": 2, "kind": "text", "bubble": 1, "src": src_kr}]
# each line copies its own piece's start (so the neighbour check sees nothing) but holds the other piece's words
shifted = [{"id": 1, "start": "오후 2", "text": one},
           {"id": 2, "start": "밤에 비", "text": "2:15 PM"}]
asked, res = run([shifted, shifted], two)
marks = {k: (res["units"][k].get("faults") or []) for k in ("1", "2")}
check("shift" in marks["1"], f"a line holding a neighbour's words carries the shift mark ({marks})")
check(not any("dropped" in v for v in marks.values()),
      f"…and a page that moved carries no drop mark on its short pieces ({marks})")
check(asked == 2, f"…and the page re-ask is its repair, not a line retry per piece ({asked})")

# ---- the redo path: a line redone by hand is asked again on its own; a whole answer clears its mark, a short one keeps it
from tests.fake_llm import page_png  # noqa: E402

def redo(replies, tr_text):
    """A project with one laid-out page, its trans file holding `tr_text` marked for a redo, run through _translate_lines."""
    jobs = Jobs(cfg, Model(replies), None, start=False, recover=False, log=logs.append)
    jid = jobs.create("redo", [], [("1.png", page_png())], opts)
    for sub, obj in (("layout", {"units": [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}]}),
                     ("trans", {"units": {"1": {"src": src_kr, "tr": tr_text, "faults": ["dropped"], "redo": True}}})):
        d = jobs.path(jid, sub)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "001.json"), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
    jobs._translate_lines(jid, "001")
    with open(os.path.join(jobs.path(jid, "trans"), "001.json"), encoding="utf-8") as f:
        return json.load(f)["units"]["1"]

_e = redo([short, apart], one)
check(_e["tr"] == whole and not _e.get("faults"), f"a redone line that comes back whole clears its drop mark ({_e})")
_e = redo([short, short], one)
check(_e["tr"] == one and _e.get("faults") == ["dropped"], f"a redone line still short keeps the mark ({_e})")

check.done()
