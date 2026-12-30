# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.edit_many (text changes over many pages: find and replace, a name change) with the stand-ins: the files written,
one history step per page (what / n / who), lines skipped (was is another text, kept, waiting, the same text, a page that
waits for its re-translate), a refusal writes nothing, refused while the project runs (names alone are taken), up to 12
pages lettered inside the call by one worker run, 13 queued and lettered by the project's run with no model step, a
lettering that fails or is stopped is finished by Continue, a restart finishes it too, the undo of one page leaves the
others, `relettering` in the detail, the headless call; and the single edit's 2000-character limit (refused, not cut).
Made-up pages and lines only. Usage: <python> tests/test_jobs_edits.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import headless, history  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import NOT_NOW, SYNC_PAGES, Busy, Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_edits_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
llm = Llm(cfg, gate)
jobs = Jobs(cfg, llm, gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL"):
    os.environ.pop(k, None)
HOLD = os.path.join(root, "hold")
os.environ["FAKE_WORKER_HOLD"] = HOLD


def hold(on):
    """While on, every stand-in worker page waits: a running project stays running for as long as the checks take."""
    if on:
        open(HOLD, "w").close()
    elif os.path.exists(HOLD):
        os.remove(HOLD)


def state(jid):
    return jobs.read(jid)["state"]


def until(jid, states, t=90):
    """The project's run has ended in one of `states` (all end states here) and has let go of the project: the run
    writes its end state a moment before it does, and a request in between is still told it is being worked on."""
    return wait_for(lambda: state(jid) in states and jobs.current != jid, t)


def rj(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def trans(jid, p):
    return rj(jobs.path(jid, "trans", p + ".json"))["units"]


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def steps(jid, p):
    return [(s["who"], s["what"], s.get("n")) for s in jobs.history(jid, p)["steps"]]


def snapshot(jid):
    """Everything a refused call must leave alone: job.json, every line file, every history index, the worker's log."""
    out = {"job": jobs.read(jid), "log": nlog(jid)}
    for d in ("trans", "layout", "hist"):
        base = jobs.path(jid, d)
        for n in sorted(os.listdir(base)) if os.path.isdir(base) else []:
            if n.endswith(".json"):
                with open(os.path.join(base, n), "rb") as f:
                    out[d + "/" + n] = f.read()
    return out


def refused(jid, case, needle, pages, exact=False, **kw):
    before = snapshot(jid)
    try:
        jobs.edit_many(jid, pages, **kw)
        check(False, f"refused: {case}")
    except ValueError as e:
        ok = str(e) == needle if exact else needle in str(e)
        check(ok and snapshot(jid) == before, f"refused, nothing written: {case} ({str(e)[:90]})")


def one(page, *units):
    return {"page": page, "units": [dict(zip(("id", "tr", "was"), u)) for u in units]}


PNG = page_png()
jid = jobs.create("Made-up edits", [], [(f"{i}.png", PNG) for i in range(1, 4)], {"src": "ja", "dst": "en"})
big = jobs.create("Made-up long", [], [(f"{i:02d}.png", PNG) for i in range(1, 15)], {"src": "ja", "dst": "en"})
check(until(jid, ("done",)) and until(big, ("done",)), "two projects done (3 and 14 pages)")
BP = jobs.pages(big)
# the stand-in model's lines 1 and 2, the same on every page (line 3 is a sound effect, kept as drawn)
T1, T2 = trans(jid, "001")["1"]["tr"], trans(jid, "001")["2"]["tr"]
check(len(BP) == 14 and BP[0] == "001" and BP[13] == "014" and T1.startswith("TR1") and T2.startswith("TR2")
      and trans(big, "014")["1"]["tr"] == T1 and trans(jid, "001")["3"]["keep"] is True,
      f"the stand-in's lines: two lettered lines and a kept sound effect per page ({T1!r}, {T2!r})")

# ---- two pages in one call: files, one step per page, one worker run, the answer
n, n_req = nlog(jid), len(fake.requests)
r = jobs.edit_many(jid, [one("001", (1, "A new first line", T1)), one("002", (1, "Second page, line one"), ("2", "And line two", T2))],
                   who="agent", what="replace")
check(r == {"pages": [{"page": "001", "lines": 1, "step": "s0001"}, {"page": "002", "lines": 2, "step": "s0001"}], "lines": 3,
            "skipped": [], "lettering": "done", "names": {"v": 1, "set": {}, "off": [], "later": []}, "glossary": {}},
      f"the answer: pages with lines and step ids, lines, skipped, lettering done, names, glossary ({r})")
check(trans(jid, "001")["1"]["tr"] == "A new first line" and trans(jid, "001")["2"]["tr"] == T2
      and trans(jid, "002")["1"]["tr"] == "Second page, line one" and trans(jid, "002")["2"]["tr"] == "And line two"
      and trans(jid, "003")["1"]["tr"] == T1, "the line files: the named lines changed, the others not")
check(cmds(jid, n) == [("typeset", ["001", "002"])], f"one worker run letters both pages, nothing is erased ({cmds(jid, n)})")
check(steps(jid, "001") == [("agent", "replace", 1)] and steps(jid, "002") == [("agent", "replace", 2)] and steps(jid, "003") == [],
      f"one history step per changed page: who, what replace, n = its lines ({steps(jid, '001')}, {steps(jid, '002')})")
j = jobs.read(jid)
check(j["state"] == "done" and j["redo"] == [] and j["progress"] is None and len(fake.requests) == n_req and "names" not in j,
      "the project stays done, no letter entry left, the model was not asked, no names key made")
check(not any("relettering" in p for p in jobs.detail(jid)["pages"]), "detail: no page says relettering")
check(jobs.detail(jid)["pages"][0]["units"][0]["tr"] == "A new first line", "the detail shows the new line")

# ---- undo of one page leaves the others (the step id comes from the answer)
v = jobs.history_step(jid, "001", "undo", r["pages"][0]["step"])
check(v["cursor"] == 0 and trans(jid, "001")["1"]["tr"] == T1 and trans(jid, "002")["1"]["tr"] == "Second page, line one"
      and steps(jid, "002") == [("agent", "replace", 2)] and jobs.history(jid, "002")["cursor"] == 1,
      "↶ on page 1 by the answer's step id: page 1 back, page 2 as changed")
jobs.history_step(jid, "001", "redo")
check(trans(jid, "001")["1"]["tr"] == "A new first line", "↷ brings it back")

# ---- skipped lines: was is another text, kept, waiting for the model, the same text
tp3 = jobs.path(jid, "trans", "003.json")
t3 = rj(tp3)
t3["units"]["2"]["redo"] = True   # as 🈂 this line leaves it while the project waits for the model
with open(tp3, "w", encoding="utf-8") as f:
    json.dump(t3, f, ensure_ascii=False)
n = nlog(jid)
r = jobs.edit_many(jid, [one("001", (1, "Too late", "an older text"), (2, T2, T2), (3, "A sound")),
                         one("003", (2, "Not while it waits", T2), (1, "Third page", T1))])
check(r["skipped"] == [{"page": "001", "line": 1, "why": "changed"}, {"page": "001", "line": 2, "why": "same"},
                       {"page": "001", "line": 3, "why": "kept"}, {"page": "003", "line": 2, "why": "waiting"}],
      f"skipped: changed, same, kept, waiting ({r['skipped']})")
check(r["pages"] == [{"page": "003", "lines": 1, "step": "s0001"}] and r["lines"] == 1 and r["lettering"] == "done"
      and cmds(jid, n) == [("typeset", ["003"])], "only the page with a changed line is written and lettered")
check(trans(jid, "001")["1"]["tr"] == "A new first line" and trans(jid, "001")["3"]["keep"] is True
      and trans(jid, "003")["2"] == {"src": "テスト3", "tr": T2, "keep": False, "faults": ["foreign_script"], "redo": True} and trans(jid, "003")["1"]["tr"] == "Third page",
      "a skipped line is left exactly as it was (its marks too: the stand-in's Korean line holds the source's kana)")
check(len(jobs.history(jid, "001")["steps"]) == 1 and steps(jid, "003") == [("user", "replace", 1)], "no step for a page with no changed line")
n = nlog(jid)
r = jobs.edit_many(jid, [one("001", (2, T2, T2))])
check(r["pages"] == [] and r["lines"] == 0 and r["lettering"] == "none" and r["skipped"] == [{"page": "001", "line": 2, "why": "same"}]
      and cmds(jid, n) == [] and state(jid) == "done", "every line skipped: nothing written, lettering none")
t3 = rj(tp3)
t3["units"]["2"].pop("redo")
with open(tp3, "w", encoding="utf-8") as f:
    json.dump(t3, f, ensure_ascii=False)

# ---- a refusal writes nothing: the first page of each call is fine, something later is not
good = one("001", (2, "Would be written", T2))
refused(jid, "a line that is not on its page", "no line 99 on this page", [good, one("002", (99, "x"))], exact=True)
refused(jid, "a page that is not in the project", "no such page in this project", [good, one("009", (1, "x"))], exact=True)
refused(jid, "a page name with a path", "no such page in this project", [good, one("../001", (1, "x"))], exact=True)
refused(jid, "an empty text", "line 2: the text is empty", [good, one("002", (2, ""))], exact=True)
refused(jid, "a blank text", "line 2: the text is empty", [good, one("002", (2, " \n "))], exact=True)
refused(jid, "a text that is not text", "line 2: the text is empty", [good, {"page": "002", "units": [{"id": 2, "tr": 5}]}], exact=True)
refused(jid, "a line without tr", "line 2: the text is empty", [good, {"page": "002", "units": [{"id": 2}]}], exact=True)
refused(jid, "2001 characters", "line 2: the text is longer than 2000 characters", [good, one("002", (2, "x" * 2001))], exact=True)
refused(jid, "half a character", "line 2: the text holds a broken character", [good, one("002", (2, "a\ud800b"))], exact=True)
refused(jid, "another key in a line", "units: only id, tr and was", [good, {"page": "002", "units": [{"id": 1, "tr": "x", "keep": True}]}], exact=True)
refused(jid, "was that is not text", "units: only id, tr and was", [good, {"page": "002", "units": [{"id": 1, "tr": "x", "was": 5}]}], exact=True)
refused(jid, "a line without an id", "units: objects with an id", [good, {"page": "002", "units": [{"tr": "x"}]}], exact=True)
refused(jid, "an id that is true", "units: objects with an id", [good, {"page": "002", "units": [{"id": True, "tr": "x"}]}], exact=True)
refused(jid, "a line that is no object", "units: objects with an id", [good, {"page": "002", "units": ["x"]}], exact=True)
refused(jid, "one line twice", "units: each line once", [good, one("002", (1, "x"), ("1", "y"))], exact=True)
refused(jid, "no lines for a page", "units: a list of 1 to 500 lines", [good, {"page": "002", "units": []}], exact=True)
refused(jid, "501 lines for a page", "units: a list of 1 to 500 lines", [good, one("002", *[(i, "x") for i in range(1, 502)])], exact=True)
refused(jid, "units not a list", "units: a list of 1 to 500 lines", [good, {"page": "002", "units": "all"}], exact=True)
refused(jid, "one page twice", "pages: each page once", [good, one("001", (1, "x"))], exact=True)
refused(jid, "501 pages", "pages: a list of at most 500", [one(f"{i:03d}", (1, "x")) for i in range(1, 502)])
refused(jid, "pages not a list", "pages: a list of at most 500", {"001": []})
refused(jid, "a page that is no object", "pages: a list of at most 500", [good, "002"])
refused(jid, "another key in a page", "pages: a list of at most 500", [good, {"page": "002", "units": [{"id": 1, "tr": "x"}], "panels": None}])
refused(jid, "a page name that is a number", "pages: a list of at most 500", [good, {"page": 2, "units": [{"id": 1, "tr": "x"}]}])
refused(jid, "neither pages nor names", "give pages", None)
refused(jid, "empty pages and empty names", "give pages", [], names={"set": {}, "done": []})
refused(jid, "another what", "what: replace or names", [good], exact=True, what="letter")
refused(jid, "names with a bad name beside good pages", "name: 1 to 40 characters on one line", [good], exact=True, names={"set": {"x": "a\nb"}})
refused(jid, "good names beside a bad page", "no line 99 on this page", [one("002", (99, "x"))], exact=True, names={"set": {"テスト": "Tess"}})
refused(jid, "name 201 beside good pages", "names: at most 200", [good], exact=True, names={"set": {f"n{i}": "x" for i in range(201)}})
try:
    jobs.edit_many("20990101-000000_none", [good])
    check(False, "an unknown project refused")
except FileNotFoundError as e:
    check(str(e) == "no project 20990101-000000_none", "an unknown project: not found, by its id")
r = jobs.edit_many(jid, [one("001", (2, "y" * 2000, T2))], who="model")
check(r["lines"] == 1 and len(trans(jid, "001")["2"]["tr"]) == 2000 and steps(jid, "001")[-1] == ("user", "replace", 1),
      "2000 characters pass; who model from outside is user")

# ---- names in the same call: what names, the list in the answer; names alone
r = jobs.edit_many(jid, [one("002", (1, "Tess is here", "Second page, line one"))], what="names", who="agent",
                   names={"set": {"テスト": "Tess", "ドン": None}})
check(r["glossary"] == {"テスト": "Tess"} and r["names"]["set"]["テスト"]["by"] == "agent" and r["names"]["off"] == ["ドン"]
      and r["names"]["later"] == [] and steps(jid, "002")[-1] == ("agent", "names", 1) and r["lettering"] == "done",
      f"names + pages: the list changed, the step is a names step, nothing noted for later ({r['names']})")
upd = jobs.read(jid)["updated"]
r = jobs.edit_many(jid, None, names={"set": {"テスト": ""}})
check(r["pages"] == [] and r["lettering"] == "none" and r["names"]["set"] == {} and r["glossary"] == {"テスト": "Tess"}
      and jobs.read(jid)["updated"] >= upd and state(jid) == "done", "names alone: no page touched, the reading given back to the model stays")

# ---- a page that waits for its 🈂 Re-translate page (asked, never run): its lines are skipped, no line file is made
jp = jobs.path(jid, "job.json")
job = rj(jp)
job["redo"] = [{"page": "002", "what": "translate"}]
with open(jp, "w", encoding="utf-8") as f:
    json.dump(job, f)
os.remove(jobs.path(jid, "trans", "002.json"))   # (what the re-translate takes away at once)
r = jobs.edit_many(jid, [one("002", (1, "Too early"), (77, "No such line")), one("003", (2, "Third page, line two", T2))])
check(r["skipped"] == [{"page": "002", "line": 1, "why": "page_waiting"}, {"page": "002", "line": 77, "why": "page_waiting"}]
      and r["pages"] == [{"page": "003", "lines": 1, "step": "s0002"}] and not os.path.isfile(jobs.path(jid, "trans", "002.json")),
      f"page_waiting: every line of that page skipped, nothing written for it; the other page is changed ({r['skipped']})")
check(jobs.read(jid)["redo"] == [{"page": "002", "what": "translate"}], "the page's re-translate is still asked; the lettered page left no entry")
jobs.resume(jid)
check(until(jid, ("done",)) and trans(jid, "002")["1"]["tr"] == T1 and jobs.read(jid)["redo"] == [], "▶ Continue: the page is translated again, done")
check(steps(jid, "002")[-1][:2] == ("model", "retranslate") and steps(jid, "003")[-1] == ("user", "replace", 1),
      "the re-translated page got the model's step, the replaced page none")

# ---- the single edit's limit: a line over 2000 characters is refused, not cut (and writes nothing)
before = snapshot(jid)
try:
    jobs.edit(jid, "001", [{"id": 1, "tr": "z" * 2001}, {"id": 2, "scale": 1.5}])
    check(False, "edit: 2001 characters refused")
except ValueError as e:
    check(str(e) == "line 1: the text is longer than 2000 characters" and snapshot(jid) == before, "edit: 2001 characters refused, nothing written")
jobs.edit(jid, "001", [{"id": 1, "tr": "z" * 2000}])
check(len(trans(jid, "001")["1"]["tr"]) == 2000, "edit: 2000 characters pass")

# ---- refused while the project runs, or while another request letters one of its pages; names alone are taken
hold(True)
jobs.redo(jid, "003", "read")
check(wait_for(lambda: jobs.current == jid, 60), "the project is running")
before = (trans(jid, "001"), jobs.read(jid).get("names"), jobs.read(jid).get("glossary"), steps(jid, "001"))
try:
    jobs.edit_many(jid, [one("001", (1, "Not now"))], names={"set": {"タロウ": "Taro"}})
    check(False, "refused while running")
except Busy as e:
    check(str(e) == NOT_NOW and before == (trans(jid, "001"), jobs.read(jid).get("names"), jobs.read(jid).get("glossary"), steps(jid, "001")),
          "while it runs: pages refused with the fixed sentence, the names beside them not taken")
r = jobs.edit_many(jid, None, names={"set": {"テスト": "Tessa"}})
check(r["lettering"] == "none" and r["glossary"]["テスト"] == "Tessa"
      and [(x["src"], x["from"], x["to"]) for x in r["names"]["later"]] == [("テスト", "Tess", "Tessa")],
      f"while it runs: names alone are taken and noted for the earlier pages ({r['names']['later']})")
hold(False)
check(until(jid, ("done",)), "the run ends")
job = jobs.read(jid)
check(job["glossary"]["テスト"] == "Tessa" and job["names"]["later"][0]["to"] == "Tessa", "the run kept the name set meanwhile")
jobs.page_work.add(jid)   # as if another request were lettering a page of this project
try:
    jobs.edit_many(jid, [one("001", (2, "Not now either"))])
    check(False, "refused beside another request's page work")
except Busy as e:
    check(str(e) == NOT_NOW and trans(jid, "001")["2"]["tr"] != "Not now either", "beside another request's page work: refused")
with jobs.cv:
    jobs.page_work.discard(jid)
    jobs.cv.notify_all()

# ---- 12 pages: lettered inside the call by one worker run
check(SYNC_PAGES == 12, "SYNC_PAGES is 12")
n, n_req = nlog(big), len(fake.requests)
r = jobs.edit_many(big, [one(p, (1, f"Twelve {p}", T1)) for p in BP[:12]])
check(r["lettering"] == "done" and len(r["pages"]) == 12 and r["lines"] == 12 and cmds(big, n) == [("typeset", BP[:12])]
      and state(big) == "done" and jobs.read(big)["redo"] == [], "12 pages: lettered in the call, one worker run for all of them")

# ---- 13 pages: queued; the project's run letters them, the model is not asked and gets no step
hold(True)
r = jobs.edit_many(big, [one(p, (1, f"Thirteen {p}", f"Twelve {p}" if p in BP[:12] else T1)) for p in BP[:13]], who="agent")
check(r["lettering"] == "queued" and len(r["pages"]) == 13 and all(p["step"] for p in r["pages"]), "13 pages: lettering queued, the steps are made")
check(sorted(x["page"] for x in jobs.read(big)["redo"] if x["what"] == "letter") == BP[:13], "job.json redo: a letter entry per changed page")
check(wait_for(lambda: jobs.current == big and state(big) == "lettering", 60), "the project's run is lettering")
d = jobs.detail(big)["pages"]
check([p.get("relettering") for p in d] == [True] * 13 + [None], "detail: relettering on the 13 pages only")
check(d[0]["units"][0]["tr"] == f"Thirteen {BP[0]}" and d[0]["hist"]["locked"] == "running", "… their new lines show; the history is locked while it runs")
hold(False)
check(until(big, ("done",)), "the run ends: done")
check(cmds(big, n)[1:] == [("typeset", BP[:13])] and len(fake.requests) == n_req, f"the run lettered exactly those pages in one worker run; no model request ({cmds(big, n)[1:]})")
check(jobs.read(big)["redo"] == [] and not any("relettering" in p for p in jobs.detail(big)["pages"]), "no entry and no relettering left")
check(steps(big, BP[0]) == [("user", "replace", 1), ("agent", "replace", 1)] and steps(big, BP[12]) == [("agent", "replace", 1)]
      and steps(big, BP[13]) == [], f"each page has its replace steps and no model step ({steps(big, BP[0])})")

# ---- the run is stopped while it letters: the entries stay, ▶ Continue finishes
hold(True)
r = jobs.edit_many(big, [one(p, (2, f"Stopped {p}", T2)) for p in BP[:13]])
check(r["lettering"] == "queued" and wait_for(lambda: jobs.current == big and state(big) == "lettering", 60), "13 pages again: the run is lettering")
jobs.stop(big)
hold(False)
check(until(big, ("stopped",)) and len([x for x in jobs.read(big)["redo"] if x["what"] == "letter"]) == 13
      and jobs.detail(big)["pages"][0].get("relettering") is True and trans(big, BP[0])["2"]["tr"] == f"Stopped {BP[0]}",
      "⏹ Stop while lettering: stopped, the letter entries and the new lines are still there")
check(jobs.history(big, BP[0])["locked"] == "" and jobs.history(big, BP[0])["can_undo"], "a stopped project's page is not locked by its letter entry")
n = nlog(big)
jobs.resume(big)
check(until(big, ("done",)) and cmds(big, n) == [("typeset", BP[:13])] and jobs.read(big)["redo"] == [] and len(fake.requests) == n_req,
      "▶ Continue letters them: done, no model request")
check(len(steps(big, BP[0])) == 3 and all(s[0] != "model" for p in BP for s in steps(big, p)), "still no model step on any page")

# ---- lettering inside the call fails: the project says failed, the entries stay, ▶ Continue letters the pages
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs.edit_many(big, [one(BP[0], (1, "Fails to letter")), one(BP[1], (1, "This one too"))])
    failed = False
except RuntimeError:
    failed = True
os.environ.pop("FAKE_WORKER_FAIL", None)
job = jobs.read(big)
check(failed and job["state"] == "failed" and job["error"].startswith("lettering again: ") and job["progress"] is None
      and [x for x in job["redo"]] == [{"page": BP[0], "what": "letter"}, {"page": BP[1], "what": "letter"}],
      f"lettering fails in the call: failed with its reason, the letter entries left ({job['state']}, {job['error'][:50]})")
check(trans(big, BP[0])["1"]["tr"] == "Fails to letter" and steps(big, BP[0])[-1] == ("user", "replace", 1)
      and os.path.isfile(jobs.path(big, "out", BP[0] + ".png")) and jobs.detail(big)["pages"][1].get("relettering") is True,
      "… the lines and their steps are kept, the pictures stay (relettering says they show the text before)")
# a hand edit of one of them letters that page: its entry goes, the other stays
jobs.edit(big, BP[0], [{"id": 1, "tr": "By hand meanwhile"}])
check(jobs.read(big)["redo"] == [{"page": BP[1], "what": "letter"}] and state(big) == "failed"
      and steps(big, BP[0])[-1] == ("user", "edit", 1), "💾 Apply on one of the pages letters it: its letter entry goes; a user step, not the model's")
# ↶ on the other one letters it too
jobs.history_step(big, BP[1], "undo")
check(jobs.read(big)["redo"] == [] and "relettering" not in jobs.detail(big)["pages"][1] and trans(big, BP[1])["1"]["tr"] == f"Thirteen {BP[1]}",
      "↶ on the other page letters it: no entry left")
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs.edit_many(big, [one(BP[2], (1, "Fails again"))])
except RuntimeError:
    pass
os.environ.pop("FAKE_WORKER_FAIL", None)
n = nlog(big)
jobs.resume(big)
check(until(big, ("done",)) and cmds(big, n) == [("typeset", [BP[2]])] and jobs.read(big)["redo"] == [] and jobs.read(big)["error"] == "",
      "▶ Continue after the failure: that page lettered, done")

# ---- text a cut-off call left on a page without a step (its letter entry is still there): the next change keeps it as
# a hand step first; a letter entry is no model work, so it is never credited to the model
tp = jobs.path(big, "trans", BP[3] + ".json")
t = rj(tp)
t["units"]["2"]["tr"] = "Written, the step was not kept"
with open(tp, "w", encoding="utf-8") as f:
    json.dump(t, f, ensure_ascii=False)
jp = jobs.path(big, "job.json")
job = rj(jp)
job["redo"] = [{"page": BP[3], "what": "letter"}]
with open(jp, "w", encoding="utf-8") as f:
    json.dump(job, f)
k = len(steps(big, BP[3]))
r = jobs.edit_many(big, [one(BP[3], (1, "The next change"))], who="agent")
check(steps(big, BP[3])[k:] == [("user", "edit", 1), ("agent", "replace", 1)] and jobs.read(big)["redo"] == [] and r["lettering"] == "done",
      f"text left without a step beside a letter entry: a user step first, then the new one; no model step ({steps(big, BP[3])[k:]})")

# ---- a page with no history and no picture yet: the change is part of its base (step null)
import shutil  # noqa: E402
shutil.rmtree(jobs.path(big, "hist", BP[13]), ignore_errors=True)
os.remove(jobs.path(big, "hist", BP[13] + ".json"))
os.remove(jobs.path(big, "out", BP[13] + ".png"))
r = jobs.edit_many(big, [one(BP[13], (1, "Before any picture", T1))])
check(r["pages"] == [{"page": BP[13], "lines": 1, "step": None}] and r["lettering"] == "done" and os.path.isfile(jobs.path(big, "out", BP[13] + ".png"))
      and jobs.history(big, BP[13]) == {"page": BP[13], "cursor": 0, "steps": [], "can_undo": False, "can_redo": False, "locked": ""},
      "a page never lettered: step null, lettered now, and that is its base")

# ---- a restart in the middle of a lettering: the next start letters the pages
jobs.shutdown()
r = None
jp = jobs.path(big, "job.json")
job = rj(jp)
for p in BP[:2]:
    t = rj(jobs.path(big, "trans", p + ".json"))
    t["units"]["2"]["tr"] = "Written before the restart"
    with open(jobs.path(big, "trans", p + ".json"), "w", encoding="utf-8") as f:
        json.dump(t, f, ensure_ascii=False)
job.update(state="lettering", progress={"step": 1, "of": 2}, redo=[{"page": p, "what": "letter"} for p in BP[:2]])
with open(jp, "w", encoding="utf-8") as f:
    json.dump(job, f)
n = nlog(big)
jobs = Jobs(cfg, llm, gate)   # as the app started again
jobs.poll = 0.1
check(until(big, ("done",)) and cmds(big, n) == [("typeset", BP[:2])] and jobs.read(big)["redo"] == [] and len(fake.requests) == n_req,
      "after a restart: the project is queued again and its letter pages are lettered, nothing else")
check(all(s[0] != "model" for p in BP for s in steps(big, p)) and "continued after a restart" not in jobs.read(big).get("note", ""),
      "… and the run made no model step")
# ---- a stopped or a failed project is not set going by a text change, whatever the page count
for held in ("stopped", "failed"):
    jobs._set(big, state=held, error="x" if held == "failed" else "")
    n = nlog(big)
    r = jobs.edit_many(big, [one(p, (1, f"Held {held} {p}")) for p in BP[:13]], who="agent")
    job = jobs.read(big)
    check(r["lettering"] == "done" and len(r["pages"]) == 13 and job["state"] == held and big not in jobs.queue and jobs.current != big
          and cmds(big, n) == [("typeset", BP[:13])] and job["redo"] == [] and len(fake.requests) == n_req
          and job["error"] == ("x" if held == "failed" else ""),
          f"13 pages on a {held} project: lettered inside the call, still {held}, not queued, no model request ({r['lettering']}, {job['state']})")
jobs._set(big, state="done", error="")
jobs.shutdown()

# ---- headless: the call the hosted job uses letters every page inside the call
ses = headless.Session(cfg, user="local", log=lambda *a: None)
try:
    n = nlog(big)
    out = ses.edit_many(big, [one(p, (1, f"Hosted {p}")) for p in BP], who="agent", what="names", names={"set": {"テスト": "Tess"}})
    e = out["edits"]
    check(out["state"] == "done" and out["id"] == big and e["lettering"] == "done" and e["lines"] == 14 and cmds(big, n) == [("typeset", BP)]
          and out["glossary"] == {"テスト": "Tess"} and e["names"]["set"]["テスト"]["by"] == "agent" and out["redo"] == [],
          "Session.edit_many: job.json + edits; 14 pages lettered inside the call")
    check(ses.history(big, BP[5])["steps"][-1]["what"] == "names" and ses.history(big, BP[5])["steps"][-1]["who"] == "agent",
          "… one names step per page")
    check("relettering" not in ses.detail(big)["pages"][0] and ses.detail(big)["names"]["set"]["テスト"]["tr"] == "Tess", "headless detail: names")
    try:
        ses.edit_many(big, [one("999", (1, "x"))])
        check(False, "Session.edit_many refuses a bad page")
    except ValueError as err:
        check("no such page" in str(err), "Session.edit_many refuses as the route does")
    try:
        ses.jobs.history_step(big, BP[5], "undo", "s9999")
        check(False, "undo of another step refused")
    except history.HistoryError as err:
        check(err.code == "no_undo", "↶ naming a step that is not the page's newest: no_undo (Undo all reports it)")
finally:
    ses.close()

# ---- the drop mark and a hand edit: a keep change is not a rewrite
# (a) a line sent back UNCHANGED with only its keep switched on: the marks about its text stay, and the drop mark goes
# (a kept line is never lettered, so a lost sentence of it is nothing a person prints - §2.3 of CONTRACT)
tpk = jobs.path(jid, "trans", "001.json")
tk = rj(tpk)
tk["units"]["2"]["faults"] = ["dropped", "clock"]
tk["units"]["2"]["keep"] = False
with open(tpk, "w", encoding="utf-8") as f:
    json.dump(tk, f, ensure_ascii=False)
jobs.edit(jid, "001", [{"id": 2, "tr": tk["units"]["2"]["tr"], "keep": True}], who="user")
e2 = trans(jid, "001")["2"]
check(e2.get("keep") is True and "dropped" not in (e2.get("faults") or []) and e2.get("faults") == ["clock"],
      f"a keep change clears the line's drop mark and leaves its other marks ({e2.get('faults')})")
# (b) and unticking keep does not bring the drop mark back by itself: a kept line was never asked again, so the mark's
# help ("the model was asked again") would be untrue of it
jobs.edit(jid, "001", [{"id": 2, "tr": e2["tr"], "keep": False}], who="user")
e3 = trans(jid, "001")["2"]
check(e3.get("keep") is False and "dropped" not in (e3.get("faults") or []),
      f"unticking keep does not set the drop mark again ({e3.get('faults')})")
# (c) a line the person actually REWRITES still loses every old mark: they are about the answer the model gave
tk = rj(tpk)
tk["units"]["2"]["faults"] = ["dropped", "clock"]
with open(tpk, "w", encoding="utf-8") as f:
    json.dump(tk, f, ensure_ascii=False)
jobs.edit(jid, "001", [{"id": 2, "tr": "A line the person wrote"}], who="user")
e4 = trans(jid, "001")["2"]
check(e4.get("tr") == "A line the person wrote" and "faults" not in e4,
      f"a rewritten line loses its old marks ({e4.get('faults')})")

# (d) a CORRECTED SOURCE clears the old pair's marks, exactly as a rewritten line does. The person cuts a
# misread source (the reader joined two balloons) down to the one sentence the line actually says; the page sends the line
# back unchanged, so nothing about the LINE is rewritten — the source is. The drop mark was about that source, and the pair
# now matches, so it must not stay. A fresh project, so no earlier sub-test's text is on the line: the source is the ONLY
# change the edit makes, which is the whole point (with the line's text changed too, the older "rewritten" path would
# clear the marks and this test would pass for the wrong reason).
_w = jobs.create("w128 source", [], [("1.png", page_png())], {"src": "ko", "dst": "en"})
os.makedirs(jobs.path(_w, "layout"), exist_ok=True)
os.makedirs(jobs.path(_w, "trans"), exist_ok=True)
_src = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
_tr = "It rained at night."
with open(jobs.path(_w, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": _src, "bbox": [10, 10, 50, 30]}]}, f, ensure_ascii=False)
with open(jobs.path(_w, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": _src, "tr": _tr, "faults": ["dropped"]}}, "names": {}}, f, ensure_ascii=False)
check(rj(jobs.path(_w, "trans", "001.json"))["units"]["1"].get("faults") == ["dropped"],
      "the mark is on the line before its source is corrected")
jobs.edit(_w, "001", [{"id": 1, "tr": _tr, "src": "밤에 비가 왔다."}], who="user")
_e5 = trans(_w, "001")["1"]
check(_e5.get("src") == "밤에 비가 왔다." and "faults" not in _e5,
      f"a corrected source clears the old pair's drop mark, the line unchanged ({_e5.get('src')!r}, {_e5.get('faults')})")
# …and a mark of a different kind goes too: every mark on the pair is about the old pair
with open(jobs.path(_w, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump({"units": {"1": {"src": "밤에 비가 왔다.", "tr": _tr, "faults": ["dropped", "clock"]}}, "names": {}},
              f, ensure_ascii=False)
jobs.edit(_w, "001", [{"id": 1, "tr": _tr, "src": "아침에는 길이 젖어 있었다."}], who="user")
_e6 = trans(_w, "001")["1"]
check("faults" not in _e6, f"…whatever the mark was ({_e6.get('faults')})")

fake.stop()
check.done()
