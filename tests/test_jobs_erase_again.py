# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.py against the erase report (clean/<page>.json, transapp/worker/inpaint.py) with the stand-ins: the erase runs
before the translation, so a piece the translation decides to letter (an unsure sound effect with 🔊 on) was kept by
it; such a page is erased again before it is lettered (the run, 💾 Apply, ↶ Undo), never lettered over its source
letters. The page's lettering report (out/<page>_fit.json) carries the erase report's faults (not_erased, not_measured).
Made-up pages and lines; no model, no GPU. Usage: <python> tests/test_jobs_erase_again.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_erase_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def report(jid, units):
    """The erase report as the eraser writes it: the pieces it erased (and what it measured for each)."""
    wj(jobs.path(jid, "clean", "001.json"), {"units": units})


jid = jobs.create("Made-up erase", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "sfx": True})
check(wait_for(lambda: jobs.read(jid)["state"] == "done", 60), "a project with 🔊 on runs to done")

# ---- the run: the erase kept an unsure sound effect (piece 3), the translation letters it -> erased again first
lp = jobs.path(jid, "layout", "001.json")
lay = rj(lp)
next(u for u in lay["units"] if u["id"] == 3)["low"] = True   # unsure: kept by the erase's defaults
wj(lp, lay)
report(jid, {"1": {"ink": 0}, "2": {"ink": 0}})               # the erase took pieces 1 and 2 only
for f in (("trans", "001.json"), ("out", "001.png"), ("out", "001_fit.json")):
    os.remove(jobs.path(jid, *f))
n = len(worker_log(jobs.path(jid)))
jobs.resume(jid)
check(wait_for(lambda: jobs.read(jid)["state"] == "done", 60), "translated again: done")
tr = rj(jobs.path(jid, "trans", "001.json"))["units"]
c = cmds(jid, n)
check(tr["3"].get("keep") is False and (tr["3"].get("tr") or "").strip(), f"the translation letters the sound effect ({tr['3']})")
check(c == [("inpaint", ["001"]), ("typeset", ["001"])],
      f"the page is erased again before it is lettered, and lettered once, after it ({c})")
check(not os.path.isfile(jobs.path(jid, "clean", "001.json")) or "3" in rj(jobs.path(jid, "clean", "001.json"))["units"],
      "the old erase report went with the old erased page")
check(jobs.read(jid)["timings"].get("erase") is not None, "the second erase is timed as erasing")

# ---- 💾 Apply on such a page: erased again, then lettered
report(jid, {"1": {"ink": 0}, "2": {"ink": 0}})
n = len(worker_log(jobs.path(jid)))
jobs.edit(jid, "001", [{"id": 1, "tr": "A made-up hand line"}])
c = cmds(jid, n)
check(c == [("inpaint", ["001"]), ("typeset", ["001"])], f"💾 Apply: erased again, then lettered ({c})")

# ---- ↶ Undo letters the page again: the same
report(jid, {"1": {"ink": 0}, "2": {"ink": 0}})
n = len(worker_log(jobs.path(jid)))
jobs.history_step(jid, "001", "undo")
c = cmds(jid, n)
check(c == [("inpaint", ["001"]), ("typeset", ["001"])], f"↶ Undo: erased again, then lettered ({c})")

# ---- an erase report that names every lettered piece: no second erase; its faults reach the page's lettering report
report(jid, {"1": {"ink": 3, "same": 0.9, "fault": "not_erased"}, "2": {"ink": None, "fault": "not_measured"},
             "3": {"ink": 40, "fault": "ink_left"}})
n = len(worker_log(jobs.path(jid)))
jobs.edit(jid, "001", [{"id": 2, "tr": "Another made-up line"}])
c = cmds(jid, n)
fit = rj(jobs.path(jid, "out", "001_fit.json"))
check(c == [("typeset", ["001"])], f"nothing kept that is lettered: lettered only ({c})")
check("not_erased" in fit["1"].get("faults", []) and "not_measured" in fit["2"].get("faults", [])
      and "ink_left" not in fit["3"].get("faults", []),
      f"the report's not_erased / not_measured are the page's faults; ink_left stays the letterer's own ({fit})")
units = {u["id"]: u for u in jobs.detail(jid)["pages"][0]["units"]}
check("not_erased" in (units[1]["fit"] or {}).get("faults", []), "the page's detail shows it")

# ---- the run: the erase left the letters of a sound effect drawn over the art (piece 3, outside balloons; the eraser
# would not wipe the drawing under it) and of a balloon's line (piece 1): the sound effect is kept as drawn (keep true,
# not lettered) and its page erased again so it shows whole; the balloon's line is lettered as before
jid2 = jobs.create("Made-up kept effect", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "sfx": True})
check(wait_for(lambda: jobs.read(jid2)["state"] == "done", 60), "a second project with 🔊 on runs to done")
wj(jobs.path(jid2, "clean", "001.json"), {"units": {"1": {"ink": 5, "same": 0.9, "fault": "not_erased"}, "2": {"ink": 0},
                                                    "3": {"ink": None, "same": 0.8, "fault": "not_erased"}}})
for f in (("trans", "001.json"), ("out", "001.png"), ("out", "001_fit.json")):
    os.remove(jobs.path(jid2, *f))
n = len(worker_log(jobs.path(jid2)))
jobs.resume(jid2)
check(wait_for(lambda: jobs.read(jid2)["state"] == "done", 60), "translated again: done")
tr = rj(jobs.path(jid2, "trans", "001.json"))["units"]
fit = rj(jobs.path(jid2, "out", "001_fit.json"))
c = cmds(jid2, n)
check(tr["3"].get("keep") is True and "3" not in fit, f"the sound effect left on the art is kept as drawn, not lettered "
      f"({tr['3']}, {sorted(fit)})")
check(not tr["1"].get("keep") and "1" in fit, "the balloon's line whose letters were left is still lettered")
check(c == [("inpaint", ["001"]), ("typeset", ["001"])],
      f"the page is erased again with the piece kept (shown whole), then lettered once ({c})")
# ---- a run stopped between the keep and the second erase: the piece is kept in the file, the erased page is still the first
# erase's (its report lists the piece). The run that goes on erases the page again before it letters it
wj(jobs.path(jid2, "clean", "001.json"), {"units": {"1": {"ink": 0}, "2": {"ink": 0},
                                                    "3": {"ink": None, "same": 0.8, "fault": "not_erased"}}})
for f in (("out", "001.png"), ("out", "001_fit.json")):
    os.remove(jobs.path(jid2, *f))
n = len(worker_log(jobs.path(jid2)))
check(jobs._erase_owed(jid2, "001"), "a kept piece the erase report lists is half wiped on the page: its erase is owed")
jobs.resume(jid2)
check(wait_for(lambda: jobs.read(jid2)["state"] == "done", 60), "the stopped run goes on to done")
c = cmds(jid2, n)
check(c == [("inpaint", ["001"]), ("typeset", ["001"])],
      f"a kept piece is shown as drawn after a stopped run too: erased again, then lettered ({c})")
wj(jobs.path(jid2, "clean", "001.json"), {"units": {"1": {"ink": 0}, "2": {"ink": 0}, "3": {"none": True}}})
check(not jobs._erase_owed(jid2, "001"), "a kept text box without letters had nothing erased")
# the same as a unit: only pieces outside balloons with "not_erased", only lettered ones, the file written once
lp2, tp2, rp2 = (os.path.join(root, x) for x in ("lay.json", "tr.json", "rep.json"))
wj(lp2, {"units": [{"id": 1, "bubble": 0}, {"id": 2, "bubble": None}, {"id": 3, "bubble": None}, {"id": 4, "bubble": None}]})
wj(tp2, {"units": {"1": {"tr": "a"}, "2": {"tr": "b"}, "3": {"tr": "c"}, "4": {"tr": ""}}})
wj(rp2, {"units": {"1": {"fault": "not_erased"}, "2": {"fault": "not_measured"}, "3": {"fault": "not_erased"},
                   "4": {"fault": "not_erased"}}})
check(jobs_mod.keep_unerased_art(rp2, lp2, tp2) == [3] and rj(tp2)["units"]["3"]["keep"] is True
      and "keep" not in rj(tp2)["units"]["1"] and jobs_mod.keep_unerased_art(rp2, lp2, tp2) == [],
      "keep_unerased_art: a piece on the art left by the erase is kept; a balloon's line, an unmeasured or an empty "
      "piece not; a second call keeps nothing more")
# a line in a balloon the drawing shines through whose letters could not be told from it (the report's `through`): kept as drawn, in the balloon or
# with no balloon known; not one a person chose to letter, nor one without a translation
wj(lp2, {"units": [{"id": 1, "bubble": 0}, {"id": 2, "bubble": None}, {"id": 3, "bubble": 0, "keep": False}, {"id": 4, "bubble": 0}, {"id": 5, "bubble": 0}]})
wj(tp2, {"units": {"1": {"tr": "a"}, "2": {"tr": "b"}, "3": {"tr": "c"}, "4": {"tr": ""}, "5": {"tr": "e"}}})
wj(rp2, {"units": {**{str(i): {"ink": 0, "through": True} for i in (1, 2, 3, 4)}, "5": {"ink": 0}}})
check(jobs_mod.keep_unerased_art(rp2, lp2, tp2) == [1, 2] and [rj(tp2)["units"][str(i)].get("keep_why") for i in range(1, 6)] == ["art", "art", None, None, None]
      and jobs_mod.keep_unerased_art(rp2, lp2, tp2) == [],
      f"keep_unerased_art: a line the drawing shines through, its letters not sure, stays as drawn ({rj(tp2)['units']})")
wj(lp2, {"units": [{"id": 1, "bubble": 0}, {"id": 2, "bubble": None}, {"id": 3, "bubble": None}, {"id": 4, "bubble": None}]})
wj(tp2, {"units": {"1": {"tr": "a"}, "2": {"tr": "b"}, "3": {"tr": "c"}, "4": {"tr": ""}}})
wj(rp2, {"units": {"1": {"fault": "not_erased"}, "2": {"fault": "not_measured"}, "3": {"fault": "not_erased"}, "4": {"fault": "not_erased"}}})
jobs_mod.keep_unerased_art(rp2, lp2, tp2)
# WHY it was kept is on the piece (MissedText slice 4, the 쾅쾅 case): a kept piece with no reason looks like the person's
# own choice and nothing says why a sound effect with 🔊 on is still drawn
check(rj(tp2)["units"]["3"].get("keep_why") == "art",
      f"keep_unerased_art says why: the erase refused to wipe the art under its letters ({rj(tp2)['units']['3']})")
check("keep_why" not in rj(tp2)["units"]["1"], "and a piece it did not keep gets no reason")
check(jobs_mod.keep_unerased_art(os.path.join(root, "none.json"), lp2, tp2) == [], "no erase report: nothing kept")
# one sound drawn twice on a page: the erase left one copy (kept), the other went; the other is kept too (one decision),
# also when its reading repeats the syllable. A twin is a sound effect too (same_sounds has run: a real twin is one by
# now) and its reading no longer than a sound word: a dialogue line sharing a short reading ("No, no, no..." beside a
# drawn NO) is lettered, and so is a sound effect whose reading is longer than one word. The same sound in a balloon,
# another sound and a one-letter twin are not kept
lp3, tp3, rp3 = (os.path.join(root, x) for x in ("lay3.json", "tr3.json", "rep3.json"))
wj(lp3, {"src": "en", "units": [{"id": 1, "bubble": None, "kind": "sfx", "src": "Ba-dum!"},
                                {"id": 2, "bubble": None, "kind": "sfx", "src": "badum badum"},
                                {"id": 3, "bubble": 0, "kind": "sfx", "src": "BADUM"},
                                {"id": 4, "bubble": None, "kind": "sfx", "src": "thud"},
                                {"id": 5, "bubble": None, "kind": "sfx", "src": "a"},
                                {"id": 6, "bubble": None, "kind": "text", "src": "badum!"},
                                {"id": 7, "bubble": None, "kind": "sfx", "src": "badum bonk crash"}]})
wj(tp3, {"units": {str(i): {"tr": "x"} for i in range(1, 8)}})
wj(rp3, {"units": {"1": {"fault": "not_erased"}, "2": {"ink": 0}, "3": {"ink": 0}, "4": {"ink": 0},
                   "5": {"fault": "not_erased"}, "6": {"ink": 0}, "7": {"ink": 0}}})
got = jobs_mod.keep_unerased_art(rp3, lp3, tp3)
keeps = {k: v.get("keep") for k, v in rj(tp3)["units"].items()}
check(sorted(got) == [1, 2, 5] and keeps == {"1": True, "2": True, "3": None, "4": None, "5": True, "6": None,
                                              "7": None},
      f"keep_unerased_art: the twin of a kept sound word outside balloons is kept too, one decision; a text line and a "
      f"reading longer than one sound word not ({got}, {keeps})")

# ---- a piece lettered although the erase kept it (an erase that could not be run again): told as not_erased
fp = os.path.join(root, "fit.json")
rp = os.path.join(root, "report.json")
wj(fp, {"1": {"size": 30}, "3": {"size": 30, "faults": ["overflow"]}})
wj(rp, {"units": {"1": {"ink": 0}}})
jobs_mod.add_erase_faults(rp, fp, [3])
jobs_mod.add_erase_faults(rp, fp, [3])
check(rj(fp) == {"1": {"size": 30}, "3": {"size": 30, "faults": ["overflow", "not_erased"]}},
      "add_erase_faults: a kept piece that is lettered gets not_erased once; a clean piece nothing")
jobs_mod.add_erase_faults(os.path.join(root, "none.json"), fp)
check(rj(fp)["1"] == {"size": 30}, "no erase report (a page erased before it existed): nothing added")

jobs.shutdown()
fake.stop()
check.done()
