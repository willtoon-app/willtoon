# SPDX-License-Identifier: AGPL-3.0-only
"""A line that lost a sentence of its piece: jobs._translate_page asks it once more (the drop check is a hard fault), keeps
a whole answer, and marks "dropped" on a line that comes back short again — the mark the lettered page's report shows and a
hand edit clears. A stand-in model object (no server, no GPU). Made-up text only.
Usage: <python> tests/test_translate_dropped.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
from transapp import checks, jobs as jobs_mod  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402

check = Check()


class Model:
    """Answers page requests from a list of prepared replies (the last one repeats)."""
    vision = False

    def __init__(self, replies):
        self.replies, self.asked = list(replies), 0

    def complete(self, messages, max_tokens=2000, schema=None, name="reply", timeout=900, temperature=0.3):
        r = self.replies[min(self.asked, len(self.replies) - 1)]
        self.asked += 1
        return json.dumps({"lines": r, "names": []}, ensure_ascii=False)


src_kr = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
one = "It rained at night."
whole = "It rained at night. In the morning the road was wet."
units = [{"id": 1, "kind": "text", "bubble": 0, "src": src_kr}]
short = [{"id": 1, "start": "밤에 비", "text": one}]
good = [{"id": 1, "start": "밤에 비", "text": whole}]
opts = {"src": "ko", "dst": "en", "picture": False}
root = tmp_root("translate_dropped_")
logs = []
cfg = make_cfg(root, "http://127.0.0.1:9")


def run(replies, us=None):
    m = Model(replies)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    res = jobs._translate_page("x", "001", us or units, {}, "", opts)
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
asked, res = run([short, good])
check(asked == 2, f"a line short of a sentence costs one more request ({asked})")
check(res["units"]["1"]["tr"] == whole, f"…and the whole answer replaces the short one ({res['units']['1']['tr']!r})")
check(not res["units"]["1"].get("faults"), "…and the line carries no fault mark")

# ---- short twice: the line stays, marked "dropped"
asked, res = run([short, short])
check(asked == 2 and res["units"]["1"]["tr"] == one, f"a line still short is kept, asked once only ({asked})")
check(res["units"]["1"].get("faults") == ["dropped"], f"…and marked dropped ({res['units']['1'].get('faults')})")
check(logs and "asked again" in logs[-1], f"…the log says the line was asked again ({logs[-1] if logs else ''})")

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
m = Model([short, good])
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

_e = redo([short, good], one)
check(_e["tr"] == whole and not _e.get("faults"), f"a redone line that comes back whole clears its drop mark ({_e})")
_e = redo([short, short], one)
check(_e["tr"] == one and _e.get("faults") == ["dropped"], f"a redone line still short keeps the mark ({_e})")

check.done()
