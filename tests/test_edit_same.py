# SPDX-License-Identifier: AGPL-3.0-only
"""💾 Apply with nothing changed (Jobs.edit / Session.edit `skip_same`, the hosted job's: a lettering there is a paid fix):
an edit that says what a lettered page already says, on a page that waits for nothing, writes no file, makes no history
step, starts no worker and answers "same". Every real change (text, keep, scale, font, dir, box, px, src, panels, a removed
box, retranslate) is lettered as before, and so is a page whose picture may not show its text (no lettered or erased
picture, a line or the page waiting for the translator, text on disk without a history step). Without `skip_same` (the
app on the person's own computer) the page is lettered again as before. Made-up pages and lines only.
Usage: <python> tests/test_edit_same.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import langs  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _says_same  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("edit_same_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
SAME = {"queued": 0, "same": True}


def until(jid, states, t=40):
    return wait_for(lambda: jobs.read(jid)["state"] in states, t)


def rd(jid, *parts):
    with open(jobs.path(jid, *parts), encoding="utf-8") as f:
        return json.load(f)


def wr(jid, data, *parts):
    with open(jobs.path(jid, *parts), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def files(jid):
    """Every file of the project but the worker's log: its bytes and the time it was written."""
    out, top = {}, jobs.path(jid)
    for d, _, names in os.walk(top):
        for n in names:
            p = os.path.join(d, n)
            if not n.endswith(".log") and "worker" not in n:
                with open(p, "rb") as f:
                    out[os.path.relpath(p, top)] = (f.read(), os.stat(p).st_mtime_ns)
    return out


def cmds(jid, n0):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n0:]]


def as_shown(jid, page):
    """The page's lines as the page sends them back with 💾 Apply: every field, as the detail shows it."""
    pg = next(p for p in jobs.detail(jid)["pages"] if p["name"] == page)
    return [{"id": u["id"], "tr": u["tr"], "keep": u["keep"], "scale": u.get("scale") or 1, "font": u.get("font") or "",
             "dir": u.get("dir") or "", "box": u.get("box")} for u in pg["units"]]


def nothing(jid, page, units, what, **kw):
    before, n0 = files(jid), len(worker_log(jobs.path(jid)))
    r = jobs.edit(jid, page, units, skip_same=True, **kw)
    after = files(jid)
    moved = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    check(r == SAME and not moved and cmds(jid, n0) == [], f"nothing changed, nothing done: {what} ({r}, {moved}, {cmds(jid, n0)})")


def lettered(jid, page, units, what, **kw):
    n0, step0 = len(worker_log(jobs.path(jid))), len(rd(jid, "hist", page + ".json")["steps"])
    r = jobs.edit(jid, page, units, skip_same=True, **kw)
    check(r == {"queued": 0} and ("typeset", [page]) in cmds(jid, n0) and len(rd(jid, "hist", page + ".json")["steps"]) >= step0,
          f"lettered: {what} ({r}, {cmds(jid, n0)})")


J = jobs.create("Made-up project", [], [("1.png", page_png()), ("2.png", page_png()), ("3.png", page_png())], {"src": "en", "dst": "ja"})
check(until(J, ("done",)), "a project of three pages is done")
P = "001"

# ---- the same again
nothing(J, P, as_shown(J, P), "every line sent back as it is shown")
nothing(J, P, [], "no line at all")
one = as_shown(J, P)[0]
nothing(J, P, [{"id": one["id"], "tr": one["tr"]}], "one line's text")
nothing(J, P, as_shown(J, P), "by the person's AI agent", who="agent")
nothing(J, P, [{"id": one["id"], "tr": f"[{sorted(langs.all_labels())[0]}] " + one["tr"]}], "a tag the letterer leaves out")

# ---- without the switch (the app on one's own computer): lettered again, as before
n0 = len(worker_log(jobs.path(J)))
r = jobs.edit(J, P, as_shown(J, P))
check(r == {"queued": 0} and ("typeset", [P]) in cmds(J, n0), f"without skip_same the page is lettered again ({r}, {cmds(J, n0)})")

# ---- every real change is lettered; the same change sent once more (a second tab) is not
k = one["id"]
for what, u in (("a new text", {"id": k, "tr": "新しい せりふ"}), ("a text emptied", {"id": k, "tr": ""}),
                ("the text again", {"id": k, "tr": "もどした せりふ"}), ("another size", {"id": k, "scale": 1.3}),
                ("a font", {"id": k, "font": "ja_heavy"}), ("a direction", {"id": k, "dir": "h"}),
                ("a frame", {"id": k, "box": [100, 50, 300, 200]}), ("a frame moved", {"id": k, "box": [120, 50, 320, 200]}),
                ("a frame's letter size", {"id": k, "px": 24}), ("a corrected source", {"id": k, "src": "A corrected line"}),
                ("kept as drawn", {"id": k, "keep": True}), ("no longer kept", {"id": k, "keep": False}),
                ("the frame taken away", {"id": k, "box": None}), ("the font taken away", {"id": k, "font": ""})):
    lettered(J, P, [u], what)
    nothing(J, P, [u], what + ", sent a second time")
lettered(J, P, [], "panel frames", panels=[[0, 0, 400, 1100], [400, 0, 800, 1100]])
nothing(J, P, [], "the same panel frames", panels=[[0, 0, 400, 1100], [400, 0, 800, 1100]])
lettered(J, P, [], "the detector's frames again", panels=None)
nothing(J, P, [], "the detector's frames once more", panels=None)
both = as_shown(J, P)
both[1]["tr"] = "二つ目だけ"
lettered(J, P, both, "one changed line among lines sent back as they are")

# ---- a stored line in another shape says the same
t = rd(J, "trans", "002.json")
u2 = as_shown(J, "002")
for e in t["units"].values():
    e["ko"] = e.pop("tr")
wr(J, t, "trans", "002.json")
jobs.edit(J, "002", [])   # (its text on disk without a step: taken in, lettered)
t = rd(J, "trans", "002.json")
lay = rd(J, "layout", "002.json")
check(_says_same(lay, t, lay, {**t, "units": {i: {**{a: b for a, b in e.items() if a != "ko"}, "tr": e.get("tr", e.get("ko"))}
                                              for i, e in t["units"].items()}}, {}), "the older key of a line's text says the same")
check(_says_same(lay, {"units": {}}, lay, {"units": {str(u["id"]): {"src": u["src"], "tr": ""} for u in lay["units"]}}, {}),
      "a line without a stored text and its empty one say the same")
check(not _says_same(lay, {"units": {}}, lay, {"units": {str(lay["units"][0]["id"]): {"tr": "x"}}}, {})
      and not _says_same(lay, t, {**lay, "panels_user": [[0, 0, 9, 9]]}, t, {}), "... another text or other frames do not")

# ---- a page whose picture may not show its text is lettered, whatever is sent
nothing(J, "003", as_shown(J, "003"), "(page 003 as it is)")
os.remove(jobs.path(J, "out", "003.png"))
lettered(J, "003", as_shown(J, "003"), "no lettered picture")
os.replace(jobs.path(J, "clean", "003.png"), os.path.join(root, "clean_003.png"))
n0 = len(worker_log(jobs.path(J)))
r = jobs.edit(J, "003", as_shown(J, "003"), skip_same=True)
check("same" not in r and os.path.isfile(jobs.path(J, "out", "003.png")), f"no erased picture: not skipped ({r}, {cmds(J, n0)})")
os.replace(os.path.join(root, "clean_003.png"), jobs.path(J, "clean", "003.png"))
check(until(J, ("done",)), "(done)")
t = rd(J, "trans", "003.json")
first = sorted(t["units"])[0]
t["units"][first]["tr"] = "ディスクの上だけ"
wr(J, t, "trans", "003.json")
lettered(J, "003", as_shown(J, "003"), "text on disk with no history step (a run cut off half-way)")
nothing(J, "003", as_shown(J, "003"), "... and once it is lettered, nothing")
job = jobs.read(J)
wr(J, {**job, "redo": [{"page": "003", "what": "letter"}]}, "job.json")
n0 = len(worker_log(jobs.path(J)))
r = jobs.edit(J, "003", as_shown(J, "003"), skip_same=True)
check("same" not in r and ("typeset", ["003"]) in cmds(J, n0), f"a page that waits to be lettered: not skipped ({r}, {cmds(J, n0)})")
wr(J, {**jobs.read(J), "redo": []}, "job.json")
r = jobs.edit(J, "003", [{"id": int(first), "retranslate": True}], skip_same=True)
check(r == {"queued": 1} and until(J, ("done",)), f"a line to be translated again is never skipped ({r})")

jobs.shutdown()
fake.stop()
check.done()
