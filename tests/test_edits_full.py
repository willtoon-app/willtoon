# SPDX-License-Identifier: AGPL-3.0-only
"""The many-page edit with every field of the one-page edit (Jobs.edit_many what="edit"): each page's files, history step
and refusals are those of the page's own 💾 Apply, everything is checked before the first write, one lettering run and one
translator run take all pages, `was` guards a line whole, and a page whose marked lines the translator does not bring does
not stop the others (own computer: the run ends failed, naming the page, ▶ Continue asks for it again; lines_let_go: the
hosted job's one call). Made-up pages and lines, stand-in model and workers.
Usage: <python> tests/test_edits_full.py"""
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
root = tmp_root("edits_full_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL"):
    os.environ.pop(k, None)


def until(jid, states=("done",), t=90):
    return wait_for(lambda: jobs.read(jid)["state"] in states and jobs.current != jid, t)


def rj(jid, *parts):
    with open(jobs.path(jid, *parts), encoding="utf-8") as f:
        return json.load(f)


def trans(jid, p):
    return rj(jid, "trans", p + ".json")["units"]


def steps(jid, p):
    return [(s["who"], s["what"], s.get("n")) for s in jobs.history(jid, p)["steps"]]


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def snapshot(jid):
    out = {"log": nlog(jid), "job": jobs.read(jid)}
    for d in ("trans", "layout", "hist"):
        for n in sorted(os.listdir(jobs.path(jid, d))):
            if n.endswith(".json"):
                with open(jobs.path(jid, d, n), "rb") as f:
                    out[d + "/" + n] = f.read()
    return out


def pic(jid, p):
    return os.stat(jobs.path(jid, "out", p + ".png")).st_mtime_ns


def page(p, *units, **more):
    return {"page": p, "units": list(units), **more}


def refused(jid, case, needle, pages, **kw):
    before = snapshot(jid)
    try:
        jobs.edit_many(jid, pages, what="edit", **kw)
        check(False, f"refused: {case}")
    except ValueError as e:
        check(needle in str(e) and snapshot(jid) == before, f"refused, nothing written: {case} ({str(e)[:90]})")


PNG = page_png()
A = jobs.create("Made-up one by one", [], [(f"{i}.png", PNG) for i in range(1, 6)], {"src": "en", "dst": "ja"})
M = jobs.create("Made-up at once", [], [(f"{i}.png", PNG) for i in range(1, 6)], {"src": "en", "dst": "ja"})
check(until(A) and until(M), "two projects of five pages, the same pages and lines")
T1 = trans(M, "001")["1"]["tr"]

# ---- every field: the files and the step of a page are those of its own 💾 Apply
SETS = {
    "001": ([{"id": 1, "tr": "あたらしい せりふ", "scale": 1.3, "font": "ja_heavy"}, {"id": 2, "dir": "h"}], {}),
    "002": ([{"id": 1, "box": [100, 50, 300, 200], "px": 24}], {}),
    "003": ([], {"panels": [[0, 0, 200, 300], [200, 0, 400, 300]]}),
    "004": ([{"id": 2, "keep": True}, {"id": 1, "src": "A corrected line"}], {}),
    "005": ([{"id": 1, "tr": ""}], {}),
}
for p, (units, more) in SETS.items():
    jobs.edit(A, p, json.loads(json.dumps(units)), **more)
n0 = nlog(M)
r = jobs.edit_many(M, [page(p, *units, **more) for p, (units, more) in SETS.items()], what="edit")
check(all(trans(A, p) == trans(M, p) and rj(A, "layout", p + ".json") == rj(M, "layout", p + ".json") for p in SETS),
      "each page's lines and frames are what its own Apply writes")
check([steps(A, p) for p in SETS] == [steps(M, p) for p in SETS] and all(len(steps(M, p)) == 1 for p in SETS),
      f"... and its history step is named the same ({[steps(M, p) for p in SETS]})")
got = cmds(M, n0)
check([c for c, _ in got].count("typeset") == 1 and sorted(next(x for c, x in got if c == "typeset")) == sorted(SETS)
      and [x for c, x in got if c == "inpaint"] == [["004"]],
      f"one lettering run for all pages, only the page with another keep choice erased again ({got})")
check(r["queued"] == 0 and r["lettering"] == "done" and len(r["pages"]) == 5 and r["skipped"] == [] and jobs.read(M)["state"] == "done"
      and not jobs.read(M).get("redo"), f"the answer: five pages, nothing skipped ({r['pages']})")

# ---- a refusal on any page writes nothing on any other
ok = page("001", {"id": 1, "tr": "これは かかれない"})
refused(M, "a font that is none, on the last page", "font", [ok, page("002", {"id": 1, "font": "no_such"})])
refused(M, "a frame outside the page", "box", [ok, page("002", {"id": 1, "box": [9000, 9000, 9100, 9100]})])
refused(M, "a size that is no number", "scale", [ok, page("002", {"id": 1, "scale": "big"})])
refused(M, "keep that is no choice", "keep", [ok, page("002", {"id": 1, "keep": "false"})])
refused(M, "px without a frame", "px", [ok, page("003", {"id": 1, "px": 24})])
refused(M, "a removal of a line nobody added", "removed", [ok, page("002", {"id": 1, "remove": True})])
refused(M, "a field a line does not have", "a field a line does not have", [ok, page("002", {"id": 1, "tr": "x", "note": "y"})])
refused(M, "a line that is not there", "no line 99", [ok, page("002", {"id": 99, "keep": True})])
refused(M, "panels that are none", "panels", [ok, page("002", panels=[[1, 2, 3]])])
refused(M, "a page without lines or frames", "1 to 500 lines", [ok, page("002")])
refused(M, "a line twice", "each line once", [page("001", {"id": 1, "keep": True}, {"id": "1", "tr": "x"})])
refused(M, "half a character in a corrected source", "broken character", [ok, page("002", {"id": 1, "src": "a\ud800"})])
refused(M, "a hint that is too long", "hint", [ok, page("002", {"id": 1, "retranslate": True, "hint": "h" * 501})])
before = snapshot(M)
for w in ("replace", "names"):
    try:
        jobs.edit_many(M, [page("001", {"id": 1, "tr": "x", "keep": False})], what=w)
        check(False, f"what {w}: another field refused")
    except ValueError as e:
        check("only id, tr and was" in str(e) and snapshot(M) == before, f"what {w} takes texts only, as before")

# ---- `was` guards a line whole; the others on the page go on; the same again letters nothing
now = trans(M, "002")["1"]["tr"]
r = jobs.edit_many(M, [page("002", {"id": 1, "keep": True, "was": "not this text"}, {"id": 2, "tr": "ふたつめ", "scale": 1.2, "was": trans(M, "002")["2"]["tr"]})],
                   what="edit")
check(r["skipped"] == [{"page": "002", "line": 1, "why": "changed"}] and not trans(M, "002")["1"].get("keep") and r["lines"] == 1
      and trans(M, "002")["2"]["tr"] == "ふたつめ", f"a line that reads otherwise by now stays as it is and is named ({r['skipped']})")
n0, before = nlog(M), snapshot(M)
r = jobs.edit_many(M, [page("002", {"id": 2, "tr": "ふたつめ", "scale": 1.2}), page("004", {"id": 2, "keep": True})], what="edit")
check(r["pages"] == [] and [s["why"] for s in r["skipped"]] == ["same", "same"] and r["lettering"] == "none" and nlog(M) == n0
      and snapshot(M)["trans/002.json"] == before["trans/002.json"], f"the same sent again: nothing written, nothing lettered ({r['skipped']})")
r = jobs.edit_many(M, [page("004", {"id": 2, "tr": "のこした ぎょう"})], what="edit")
check([s["why"] for s in r["skipped"]] == ["kept"], "a text alone for a line kept as drawn: skipped, as in find and replace")

# ---- lines to translate again on several pages: one run, one lettering, each page's step the model's
jobs.edit_many(M, [page(p, {"id": 1, "tr": "まえの ぎょう"}) for p in ("001", "002", "003")])   # (not the model's own answer)
n0, q0, pics = nlog(M), len(fake.requests), {p: pic(M, p) for p in SETS}
r = jobs.edit_many(M, [page(p, {"id": 1, "retranslate": True, "hint": f"wish for {p}"}) for p in ("001", "002", "003")], what="edit")
check(r["queued"] == 3 and r["lettering"] == "queued" and until(M), f"three pages' lines asked for, in one run ({r['queued']})")
got = cmds(M, n0)
check([x for c, x in got if c == "typeset"] == [["001", "002", "003"]] and len(fake.requests) - q0 == 3
      and all(steps(M, p)[-1][:2] == ("model", "line") for p in ("001", "002", "003")) and pic(M, "004") == pics["004"],
      f"one lettering run, one request a page, the model's step on each ({got}, {len(fake.requests) - q0})")
check(all(f"wish for {p}" in json.dumps(fake.requests[q0 + i], ensure_ascii=False) for i, p in enumerate(("001", "002", "003")))
      and not any("hint" in e or "redo" in e for p in SETS for e in trans(M, p).values()), "each with its own hint; no mark is left")

# ---- a page whose lines do not come: the others go on
fake.refuse = ["wish for 002"]
jobs.edit_many(M, [page(p, {"id": 1, "tr": "まえの ぎょう"}) for p in ("001", "002", "003")], what="edit")
old2, pics = trans(M, "002"), {p: pic(M, p) for p in SETS}
r = jobs.edit_many(M, [page(p, {"id": 1, "retranslate": True, "hint": f"wish for {p}"}) for p in ("001", "002", "003")], what="edit")
check(until(M, ("failed",)), "own computer: the run ends failed")
job = jobs.read(M)
check("page 002" in job["error"] and job["redo"] == [{"page": "002", "what": "line"}] and job["lines_failed"] == ["002"],
      f"... it names the page, which alone still waits ({job['error']!r}, {job['redo']})")
check(trans(M, "001")["1"]["tr"] != "まえの ぎょう" and trans(M, "003")["1"]["tr"] != "まえの ぎょう"
      and trans(M, "002")["1"]["tr"] == old2["1"]["tr"] and trans(M, "002")["1"].get("redo") is True
      and pic(M, "002") == pics["002"] and pic(M, "001") != pics["001"] and pic(M, "003") != pics["003"],
      "the other pages have their new lines and pictures, this one its old ones")
fake.refuse = []
jobs.resume(M)
check(until(M) and not trans(M, "002")["1"].get("redo") and pic(M, "002") != pics["002"] and not jobs.read(M).get("lines_failed")
      and steps(M, "002")[-1][:2] == ("model", "line"), "▶ Continue asks for that page alone, and it is done")

# ---- ... with a change of its own beside: that one is lettered all the same
fake.refuse = ["wish for 002"]
pics = {p: pic(M, p) for p in SETS}
jobs.edit_many(M, [page("001", {"id": 1, "retranslate": True}),
                   page("002", {"id": 1, "retranslate": True, "hint": "wish for 002"}, {"id": 2, "tr": "べつの ことば"})], what="edit")
check(until(M, ("failed",)) and trans(M, "002")["2"]["tr"] == "べつの ことば" and pic(M, "002") != pics["002"]
      and steps(M, "002")[-1][:2] == ("user", "edit") and jobs.read(M)["redo"] == [{"page": "002", "what": "line"}],
      f"a page with another change beside the line that did not come: that change is lettered ({steps(M, '002')[-1]})")

# ---- lines_let_go (the hosted job's one call): the page waits no more, the project rests done and names it
job = jobs.lines_let_go(M)
check(job["state"] == "done" and not job.get("error") and job["redo"] == [] and job["lines_failed"] == ["002"]
      and "redo" not in trans(M, "002")["1"] and "hint" not in trans(M, "002")["1"], f"let go: done, no line waits ({job['state']})")
check(jobs.lines_let_go(M) == jobs.read(M), "let go again: nothing changes")

# ---- no page's lines come, or the translator is out: the run ends there, nothing lettered, every line still marked
for case, refuse, down, asked in (("two pages in a row", ["wish for"], False, 2), ("the translator is out", [], True, 1)):
    fake.refuse, n0, q0 = refuse, nlog(M), len(fake.requests)
    chat = jobs.chat
    if down:
        def out(*a, **kw):
            fake.requests.append({})
            e = RuntimeError("the translator is out")
            e.ends_run = True
            raise e
        jobs.chat = out
    try:
        jobs.edit_many(M, [page(p, {"id": 1, "retranslate": True, "hint": f"wish for {p}"}) for p in ("001", "002", "003")], what="edit")
        check(until(M, ("failed",)), f"{case}: failed")
    finally:
        jobs.chat = chat
    job = jobs.read(M)
    check(len(fake.requests) - q0 == asked and [c for c, _ in cmds(M, n0)] == [] and not job.get("lines_failed")
          and sorted(x["page"] for x in job["redo"]) == ["001", "002", "003"]
          and all(trans(M, p)["1"].get("redo") for p in ("001", "002", "003")) and jobs.lines_let_go(M) == job,
          f"{case}: the rest is not asked ({len(fake.requests) - q0} asked), nothing lettered, all still wait")
    fake.refuse = []
    jobs.resume(M)
    check(until(M) and not any(trans(M, p)["1"].get("redo") for p in SETS), f"{case}: ▶ Continue brings them")

# ---- ☑ "Redo with this app" on several pages: one change, one run
for p in ("001", "002", "004"):
    jobs.marks.apply(M, [{"op": "set", "page": p, "line": 1, "note": f"wish for {p}"}], "user")
fake.refuse, n0 = ["wish for 004"], nlog(M)
r = jobs.marks_redo(M)
check(r["queued"] == 3 and until(M, ("failed",)), f"three marked pages sent as one change ({r})")
m = {p: jobs.marks.get(M)["pages"][p]["lines"]["1"] for p in ("001", "002", "004")}
check([x for c, x in cmds(M, n0) if c == "typeset"] == [["001", "002"]] and m["001"]["state"] in ("done", "answered")
      and m["002"]["state"] in ("done", "answered") and m["004"]["state"] == "waiting",
      f"two are settled, the one that did not come waits ({ {p: x['state'] for p, x in m.items()} })")
jobs.lines_let_go(M)
m4 = jobs.marks.get(M)["pages"]["004"]["lines"]["1"]
check(m4["state"] == "waiting" and not m4.get("queued"), "let go: its mark waits again, free to be sent")
fake.refuse = []

check(jobs_mod.MANY_FIELDS[:3] == jobs_mod.MANY_TEXT, "(the fields of a text change come first)")
jobs.shutdown()
fake.stop()
check.done()
