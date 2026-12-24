# SPDX-License-Identifier: AGPL-3.0-only
"""jobs._translate_page with a reply whose lines sit on the wrong pieces (each line's copied "start" opens another piece):
asked once more, the better reply kept, lines that only traded places put back; a sound effect that reads like speech
becomes a text piece before the erase. A stand-in model object (no server, no GPU). Made-up text only.
Usage: <python> tests/test_translate_shift.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, tmp_root  # noqa: E402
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
        self.schema = schema
        return json.dumps({"lines": r, "names": []}, ensure_ascii=False)


units = [{"id": 1, "kind": "text", "bubble": 0, "src": "さむいけどたのしい"},
         {"id": 2, "kind": "text", "bubble": 1, "src": "あらきれいなはなをもらった"},
         {"id": 3, "kind": "text", "bubble": 2, "src": "いるならもっとあげるよ"}]
good = [{"id": 1, "start": "さむい", "text": "Cold, but it's fun"}, {"id": 2, "start": "あらきれ", "text": "Oh, pretty flowers"},
        {"id": 3, "start": "いるなら", "text": "Need more? Have some"}]
rotated = [{"id": 1, "start": "あらきれ", "text": "Oh, pretty flowers"}, {"id": 2, "start": "いるなら", "text": "Need more? Have some"},
           {"id": 3, "start": "さむい", "text": "Cold, but it's fun"}]
half = [{"id": 1, "start": "さむい", "text": "Cold, but it's fun"}, {"id": 2, "start": "いるなら", "text": "Need more? Have some"},
        {"id": 3, "start": "いるな", "text": "If you need some, take more"}]   # (a whole line: a half one is asked again for that)
opts = {"src": "ja", "dst": "en", "picture": False}
root = tmp_root("translate_shift_")
logs = []
cfg = make_cfg(root, "http://127.0.0.1:9")


def run(replies):
    m = Model(replies)
    jobs = Jobs(cfg, m, None, start=False, recover=False, log=logs.append)
    res = jobs._translate_page("x", "001", units, {}, "", opts)
    run.schema = m.schema
    return m.asked, [res["units"][str(i)]["tr"] for i in (1, 2, 3)]


asked, trs = run([good])
lines_schema = run.schema["properties"]["lines"]
check(lines_schema.get("minItems") == 3 and lines_schema.get("maxItems") == 3,
      "the page request's schema asks for exactly one line per piece (an empty line list cannot be decoded)")
check(asked == 1 and trs == ["Cold, but it's fun", "Oh, pretty flowers", "Need more? Have some"], f"lines on their pieces: one request ({asked})")
asked, trs = run([rotated, good])
check(asked == 2 and trs[0] == "Cold, but it's fun" and trs[2] == "Need more? Have some" and "wrong piece" in logs[-1],
      f"a rotated reply is asked again and the clean answer kept ({asked}, {trs})")
asked, trs = run([rotated, rotated])
check(asked == 2 and trs == ["Cold, but it's fun", "Oh, pretty flowers", "Need more? Have some"],
      f"rotated twice: the lines that only traded places are put back ({trs})")
asked, trs = run([half, half])
check(asked == 2 and trs[1] == "Need more? Have some", "a misplaced line that is no clean swap stays (no blind move); asked once only")

# ---- a shout read as a sound effect becomes a text piece before the erase (jobs._run calls translate.speech_units)
from transapp import translate  # noqa: E402
lay = {"units": [{"id": 1, "kind": "sfx", "src": "はやくあけろ！"}, {"id": 2, "kind": "sfx", "src": "ドンドン！"}]}
check(translate.speech_units(lay, "ja") == 1 and lay["units"][0]["kind"] == "text" and lay["units"][1]["kind"] == "sfx",
      "speech_units: speech found as a sound effect is a text piece; a sound word stays")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "transapp", "jobs.py"), encoding="utf-8").read()
run = src[src.index("    def _run(self, jid):"):]   # the run itself (other methods erase a page again after a change)
check(run.index("translate.speech_units") < run.index('self._gpu_stage(jid, "inpaint"'), "speech_units runs before the erase")

# ---- one caption read twice on a page: marked in the layout, a fault in the page's lettering report
from transapp import jobs as jobs_mod  # noqa: E402
rl = {"units": [{"id": 1, "src": "THE CITY SLEPT WHILE THE RIVER ROSE"}, {"id": 2, "src": "WHO GOES THERE?"},
                {"id": 3, "src": "LOGO THE CITY SLEPT WHILE THE RIVER ROSE ALL NIGHT"}]}
check(jobs_mod.mark_repeated(rl) == 2 and rl["units"][0]["repeated"] == [3] and rl["units"][2]["repeated"] == [1]
      and "repeated" not in rl["units"][1], "mark_repeated: two pieces holding the same words point at each other")
check(jobs_mod.mark_repeated(rl) == 0, "mark_repeated: nothing changes the second time")
lp, fp = os.path.join(root, "rl.json"), os.path.join(root, "rl_fit.json")
json.dump(rl, open(lp, "w"))
json.dump({"1": {"mode": "fit"}, "2": {"mode": "fit"}, "3": {"mode": "fit", "faults": ["ink_left"]}}, open(fp, "w"))
jobs_mod.add_repeated_faults(lp, fp)
jobs_mod.add_repeated_faults(lp, fp)
fit = json.load(open(fp))
check(fit["1"].get("faults") == ["repeated"] and "faults" not in fit["2"] and fit["3"]["faults"] == ["ink_left", "repeated"],
      f"add_repeated_faults: the fit report names the repeated pieces once ({fit})")
check(src.index("mark_repeated(lay)") < src.index('self._gpu_stage(jid, "inpaint"') and "add_repeated_faults(" in src,
      "jobs: repeated pieces marked before the erase and written into the reports after the lettering")

check.done()
