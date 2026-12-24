# SPDX-License-Identifier: AGPL-3.0-only
""""Keep original", ticked or unticked by a person: the choice stays, in both directions, whatever is done with the page
afterwards. A line the app kept as drawn itself (a sound effect whose letters the eraser would not wipe, a logo) and a
person unticked stays lettered; a line a person ticked stays as drawn. Then the page is worked on again in each way there
is: another line translated again, the line itself, a corrected source, a changed name, the page translated again, one of
several pages, Undo and Redo, saved as a file and opened, given to a person or an agent and back. Without a choice the app
decides as before, and it decides again after the choice was undone.

The stand-in eraser refuses the letters of the pieces in REFUSED, as the real one does on drawn art, and names in its
report what it erased. Made-up pages; no model, no GPU. Usage: <python> tests/test_keep_choice.py"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import art_plan, erased, leftover, projfile, translate, who  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402
from transapp.worker.common import keep_of  # noqa: E402

check = Check()
root = tmp_root("keep_choice_")


class NewWords(FakeLLM):
    """New words on every call, so that a line translated again really changes."""
    n = 0

    def reply_for(self, body):
        d = json.loads(super().reply_for(body))
        with self.lock:
            self.n += 1
        for x in d.get("lines", ()) if isinstance(d, dict) else ():
            x["text"] += f" {self.n}"
        return json.dumps(d, ensure_ascii=False)


fake = NewWords().start()
cfg = make_cfg(root, fake.url, features={"project_file": True})
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL"):
    os.environ.pop(k, None)
REFUSED = {3}      # the pieces whose letters the eraser leaves on the page (3: the sound effect on the art)
BALLOON, CAPTION, SOUND = 1, 2, 3


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def wj(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


real_worker = Jobs._worker


def worker(self, jid, cmd, pages, state, later=False):
    real_worker(self, jid, cmd, pages, state, later)
    for p in pages if cmd == "inpaint" else ():   # the eraser's report: what it went over, and what it left
        lay, opts = rj(self.path(jid, "layout", p + ".json")), self.read(jid)["options"]
        tp = self.path(jid, "trans", p + ".json")
        tr = rj(tp)["units"] if os.path.isfile(tp) else {}
        wj(self.path(jid, "clean", p + ".json"), {"units": {
            str(u["id"]): {"ink": None, "same": 0.9, "fault": "not_erased"} if u["id"] in REFUSED else {"ink": 0}
            for u in lay["units"] if not keep_of(u, tr.get(str(u["id"])), opts)}})


Jobs._worker = worker


def done(jid, t=60):
    return wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, t)


def new(title, n=1, **opts):
    jid = jobs.create(title, [], [(f"{i}.png", page_png(label=f"{title}{i}")) for i in range(1, n + 1)],
                      {"src": "ja", "dst": "en", "sfx": True, **opts})
    if not done(jid):
        raise SystemExit(f"setup: {jobs.read(jid)}")
    return jid


def line(jid, k, page="001"):
    """-> (kept as drawn?, lettered on the page?) of a line, as the page shows it."""
    u = next(u for p in jobs.detail(jid)["pages"] if p["name"] == page for u in p["units"] if u["id"] == k)
    return u["keep"], str(k) in rj(jobs.path(jid, "out", page + "_fit.json"))


KEPT, LETTERED = (True, False), (False, True)


def tick(jid, k, keep, page="001"):
    jobs.edit(jid, page, [{"id": k, "keep": keep}])


def words(jid, k, page="001"):
    return rj(jobs.path(jid, "trans", page + ".json"))["units"][str(k)]["tr"]


# ---------------------------------------------------------------- each way a page is worked on again
def other_line(jid):
    jobs.edit(jid, "001", [{"id": 4, "retranslate": True}])


def itself(jid):
    jobs.edit(jid, "001", [{"id": SOUND, "retranslate": True}, {"id": CAPTION, "retranslate": True}])


def source(jid):
    jobs.edit(jid, "001", [{"id": 4, "src": "なおした", "retranslate": True}])


def own_source(jid):
    jobs.edit(jid, "001", [{"id": SOUND, "src": "ドーン"}, {"id": CAPTION, "src": "なおした"}])


def names(jid):
    jobs.edit_many(jid, [{"page": "001", "units": [{"id": 4, "tr": "Made-up Name"}]}], what="names",
                   names={"set": {"テスト": "Made-up Name"}})


def many(jid):
    jobs.edit_many(jid, [{"page": "001", "units": [{"id": 4, "retranslate": True}]}], what="edit")


def page_again(jid):
    jobs.redo(jid, "001", "translate")


def pages_again(jid):
    jobs.redo(jid, ["001"], "translate")


def continued(jid):   # the run was stopped after the translation, before the page was erased and lettered
    os.remove(jobs.path(jid, "out", "001.png"))
    jobs.resume(jid)


WAYS = (other_line, itself, source, own_source, names, many, page_again, pages_again, continued)
os.environ["FAKE_WORKER_MORE"] = "001"     # (a fourth line: the one worked on)
base = new("Choice")
check(line(base, SOUND) == KEPT and rj(jobs.path(base, "trans", "001.json"))["units"]["3"].get("keep_why") == "art",
      f"the app keeps the sound effect the eraser left on the art, and says why ({line(base, SOUND)})")
check(line(base, CAPTION) == line(base, BALLOON) == LETTERED, "the other lines are lettered")
why = lambda jid, k: next(u for u in jobs.detail(jid)["pages"][0]["units"] if u["id"] == k)["keep_why"]   # noqa: E731
check(why(base, SOUND) == "art", "the page can say why")
other_line(base)
check(done(base) and line(base, SOUND) == KEPT, "nobody chose: it stays the app's decision when another line is translated again")

tick(base, SOUND, False)
tick(base, CAPTION, True)
tick(base, BALLOON, True)
check(line(base, SOUND) == LETTERED and line(base, CAPTION) == line(base, BALLOON) == KEPT,
      f"a person unticks the sound effect and ticks two lines: so it is ({line(base, SOUND)}, {line(base, CAPTION)})")
check(why(base, SOUND) is None and not jobs._erase_likely(base, ["001"]), "a person's line names no reason, and no run waits for a second erase of it")
for way in WAYS:
    was = {k: words(base, k) for k in (4, SOUND)}
    way(base)
    ok = done(base)
    check(ok and line(base, SOUND) == LETTERED, f"{way.__name__}: the line a person unticked stays lettered ({line(base, SOUND)})")
    check(line(base, CAPTION) == line(base, BALLOON) == KEPT,
          f"{way.__name__}: the lines a person ticked stay as drawn ({line(base, CAPTION)}, {line(base, BALLOON)})")
    if way not in (own_source, continued):
        check(was != {k: words(base, k) for k in was}, f"{way.__name__}: (the page was really worked on)")

# ---------------------------------------------------------------- Undo and Redo
u = new("Undo")
tick(u, SOUND, False)
tick(u, BALLOON, True)
other_line(u)
check(done(u) and line(u, SOUND) == LETTERED and line(u, BALLOON) == KEPT, "(three steps: unticked, ticked, another line again)")
jobs.history_step(u, "001", "undo")
check(line(u, SOUND) == LETTERED and line(u, BALLOON) == KEPT, "Undo of the new translation leaves both choices")
page_again(u)
check(done(u) and line(u, SOUND) == LETTERED and line(u, BALLOON) == KEPT, "... and they hold when the page is translated again")
jobs.history_step(u, "001", "undo")
jobs.history_step(u, "001", "undo")
check(line(u, SOUND) == LETTERED and line(u, BALLOON) == LETTERED, "Undo of the tick takes that choice back, the other stays")
jobs.history_step(u, "001", "undo")
check(line(u, SOUND) == KEPT, "Undo of the untick: the app's decision again")
jobs.history_step(u, "001", "redo")
jobs.history_step(u, "001", "redo")
check(line(u, SOUND) == LETTERED and line(u, BALLOON) == KEPT, "Redo brings both choices back")
page_again(u)
check(done(u) and line(u, SOUND) == LETTERED and line(u, BALLOON) == KEPT, "... for the page translated again too")
jobs.history_step(u, "001", "undo")
jobs.history_step(u, "001", "undo")
jobs.history_step(u, "001", "undo")
page_again(u)
check(done(u) and line(u, SOUND) == KEPT and line(u, BALLOON) == LETTERED,
      "both choices undone: a new translation of the page is the app's own decision again")

# ---------------------------------------------------------------- the other way round, and changed again
c = new("Again")
tick(c, SOUND, False)
tick(c, SOUND, True)
check(line(c, SOUND) == KEPT, "unticked and ticked again: kept")
REFUSED.clear()   # (now the eraser would manage it)
page_again(c)
check(done(c) and line(c, SOUND) == KEPT, "the last choice counts: kept, though the app would letter it now")
tick(c, SOUND, False)
page_again(c)
check(done(c) and line(c, SOUND) == LETTERED, "and unticked once more it is lettered")
REFUSED.add(SOUND)
lay = rj(jobs.path(c, "layout", "001.json"))
rep = {"trans": rj(jobs.path(c, "trans", "001.json"))}
check(leftover._kept_on_purpose({"id": 3, "keep": True}, {"keep": True, "keep_why": "art"})
      and not leftover._kept_on_purpose({"id": 3}, {"keep": True, "keep_why": "art"}),
      "letters a person wants to stay are no leftover; the ones the eraser could not wipe still are")

# ---------------------------------------------------------------- a logo, text read in part (the reader's own decision)
g = new("Logo")
lp = jobs.path(g, "layout", "001.json")
lay = rj(lp)
next(x for x in lay["units"] if x["id"] == CAPTION).update(low=True, keep_why="logo")
wj(lp, lay)
page_again(g)
check(done(g) and line(g, CAPTION) == KEPT, "a logo is kept as drawn")
tick(g, CAPTION, False)
other_line(g)
check(done(g) and line(g, CAPTION) == LETTERED, "unticked by a person, another line again: lettered")
page_again(g)
check(done(g) and line(g, CAPTION) == LETTERED, "... and with the page translated again")
blank = who.blank_trans(rj(lp))["units"]
check(blank["2"].get("keep") is False and "keep" not in blank["1"], f"blank lines for a person or an agent carry the choice ({blank})")
lay = rj(lp)
next(x for x in lay["units"] if x["id"] == CAPTION).pop("keep")
check(who.blank_trans(lay)["units"]["2"].get("keep") is True, "... and without one the logo stays kept there")

# ---------------------------------------------------------------- the same sound drawn twice
lp3, tp3, rp3 = (os.path.join(root, x) for x in ("lay3.json", "tr3.json", "rep3.json"))
wj(lp3, {"src": "en", "units": [{"id": 1, "bubble": None, "kind": "sfx", "src": "Ba-dum!"},
                                {"id": 2, "bubble": None, "kind": "sfx", "src": "badum badum", "keep": False},
                                {"id": 3, "bubble": None, "kind": "sfx", "src": "badum"},
                                {"id": 4, "bubble": None, "kind": "sfx", "src": "thud", "keep": False}]})
wj(tp3, {"units": {str(i): {"tr": "x", "keep": False} for i in range(1, 5)}})
wj(rp3, {"units": {"1": {"fault": "not_erased"}, "2": {"ink": 0}, "3": {"ink": 0}, "4": {"fault": "not_erased"}}})
check(sorted(jobs_mod.keep_unerased_art(rp3, lp3, tp3)) == [1, 3],
      "one sound drawn twice is one decision, but a copy a person unticked is lettered, as is a refused one they unticked")
# a project from before the choice was kept on the piece: "kept, the eraser could not wipe it" and lettered now = a person
wj(lp3, {"src": "en", "units": [{"id": 1, "bubble": None, "kind": "sfx", "src": "Ba-dum!"}]})
wj(tp3, {"units": {"1": {"tr": "x", "keep": False, "keep_why": "art"}}})
wj(rp3, {"units": {"1": {"fault": "not_erased"}}})
check(jobs_mod.keep_unerased_art(rp3, lp3, tp3) == [], "an older project: a line unticked there stays lettered")

# ---------------------------------------------------------------- saved as a file and opened
f = io.BytesIO()
projfile.write(jobs, base, f)
o = projfile.open_project(jobs, io.BytesIO(f.getvalue()))[0]
check(line(o, SOUND) == LETTERED and line(o, CAPTION) == KEPT, "an opened project shows both choices")
for way in (other_line, page_again):
    way(o)
    check(done(o) and line(o, SOUND) == LETTERED and line(o, CAPTION) == line(o, BALLOON) == KEPT,
          f"opened, then {way.__name__}: both choices hold ({line(o, SOUND)}, {line(o, CAPTION)})")
try:
    projfile.LAYOUT({**rj(jobs.path(o, "layout", "001.json")), "units": [
        {**x, "keep": "no"} for x in rj(jobs.path(o, "layout", "001.json"))["units"]]}, "layout")
    check(False, "a file whose choice is no yes or no is refused")
except projfile._Bad:
    check(True, "a file whose choice is no yes or no is refused")

# ---------------------------------------------------------------- what is no choice, and what a choice does not cost
n = new("Same")
sent = [{"id": x["id"], "tr": x["tr"], "keep": x["keep"]} for x in jobs.detail(n)["pages"][0]["units"]]
jobs.edit(n, "001", [{**sent[0], "tr": "By hand"}] + sent[1:])
check(not any("keep" in x for x in rj(jobs.path(n, "layout", "001.json"))["units"]),
      "Apply sends every line's box as it is: none of them is a choice")
tick(n, BALLOON, True)
lay, tr = rj(jobs.path(n, "layout", "001.json")), rj(jobs.path(n, "trans", "001.json"))
bare = {**lay, "units": [{a: b for a, b in x.items() if a != "keep"} for x in lay["units"]]}
check(erased.state(lay, tr, {}) == erased.state(bare, tr, {}) and not jobs_mod._lines_changed(bare, tr, lay, tr, {}),
      "the note of a choice alone is no other page: nothing to erase again, no line that changed")
at = len(worker_log(jobs.path(n)))
tick(n, BALLOON, False)
check([x["cmd"] for x in worker_log(jobs.path(n))[at:]] == ["typeset"], "ticked and unticked again: the erased picture from memory")
opts = {"src": "ja", "dst": "en", "sfx": True}
check([translate.keep_default({"id": 1, "kind": "sfx", "low": True, **x}, opts) for x in ({}, {"keep": False}, {"keep": True})]
      == [keep_of({"id": 1, "kind": "sfx", "low": True, **x}, {}, opts) for x in ({}, {"keep": False}, {"keep": True})]
      == [art_plan._kept({"id": 1, "kind": "sfx", "low": True, **x}, {}, opts) for x in ({}, {"keep": False}, {"keep": True})]
      == [True, False, True], "before a page is translated the choice counts already (erase, lettering, the signs' planner)")

os.environ.pop("FAKE_WORKER_MORE", None)
jobs.shutdown()
fake.stop()
check.done()
