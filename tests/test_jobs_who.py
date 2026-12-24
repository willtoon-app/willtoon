# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/who.py with jobs.py ("Who translates?"): options.who / style_note resolved and stored, a 🤖 / ✍
project's run (no model translates its pages; blank lines, a base lettering), the rest state "awaiting" with its counts,
"done" by itself, a Mix project (pages undecided until the grid), set_who (refusals, relabel, ⚙ whole page / marked
lines), "Finish the rest" (with and without the lettering writer), the style note in the translator's request, the
switches, hide / delete, detail fields, a restart keeps "awaiting", headless.Session.
Made-up pages drawn with PIL; the stand-in worker and model; no GPU, no network beyond 127.0.0.1.
Usage: <python> tests/test_jobs_who.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import store, translate, who  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Busy, Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_who_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
events = []
notify = lambda e, d: events.append((e, d))   # noqa: E731
gate = Gate(cfg)
llm = Llm(cfg, gate, notify)
jobs = Jobs(cfg, llm, gate, notify)
jobs.poll = 0.1
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def state(jid):
    return jobs.read(jid)["state"]


def until(jid, states, t=40):
    return wait_for(lambda: state(jid) in states and jid not in jobs.queue and jobs.current != jid, t)


def trans(jid, p):
    with open(jobs.path(jid, "trans", p + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def write_trans(jid, p, units):
    with open(jobs.path(jid, "trans", p + ".json"), "w", encoding="utf-8") as f:
        json.dump({"units": units, "names": {}}, f, ensure_ascii=False)


def refused(f, what, needle="", kind=ValueError):
    try:
        f()
        check(False, f"refused: {what}")
    except kind as e:
        check(needle in str(e), f"refused: {what} ({str(e)[:90]})")


def pages3():
    return [("1.png", page_png(label="a")), ("2.png", page_png(label="b")), ("3.png", page_png(label="c"))]


def n_page_requests():
    return len(fake.page_requests(retries=True))


# ---- options: who and the style note
o = jobs.resolve_options({"src": "ja", "dst": "ko"})
check("who" not in o and "style_note" not in o, "a project of this app's own: options as before (no who, no style_note)")
check(jobs.resolve_options({"src": "ja", "dst": "ko", "who": "agent"})["who"] == "agent", "who agent kept")
check(jobs.resolve_options({"src": "ja", "dst": "ko", "who": "app"}).get("who") is None, "who app = the default, not stored")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "who": "robot"}), "unknown who", "app, agent, me or mix")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "who": 1}), "who not a text", "app, agent, me or mix")
check(jobs.resolve_options({"src": "ja", "dst": "ko", "style_note": "  Casual tone.\x07  "})["style_note"] == "Casual tone.",
      "style note trimmed, control characters dropped")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "style_note": "x" * 2001}), "style note too long", "2000")
refused(lambda: jobs.resolve_options({"src": "ja", "dst": "ko", "style_note": 5}), "style note not a text", "2000")
me_settings = store._merge(store.defaults(), {"form": {"who": "me"}})
jobs_me = Jobs(cfg, llm, gate, settings=lambda: me_settings, start=False, recover=False)
check(jobs_me.resolve_options({"src": "ja", "dst": "ko"})["who"] == "me", "settings form.who is the default start choice")
check(jobs_me.resolve_options({"src": "ja", "dst": "ko", "who": "app"}).get("who") is None, "a given who wins over settings")
check(store.validate({"form": {"who": "mix"}}) == {"form": {"who": "mix"}}, "settings take form.who mix")
refused(lambda: store.validate({"form": {"who": "nobody"}}), "settings form.who unknown", "app, agent, me or mix")
check(store.defaults()["form"]["who"] == "app", "settings default: this app")

# ---- an app project keeps job.json as before
ja = jobs.create("Made-up app", [], [("1.png", page_png())], {"src": "ja", "dst": "ko"})
check(until(ja, ("done",)), "an app project runs to done")
j = jobs.read(ja)
check("awaiting" not in j and "who" not in j["options"] and "who_pages" not in j, "no awaiting / who keys in its job.json")
d = jobs.detail(ja)
check("who" not in d["pages"][0] and "lines" not in d["pages"][0], "detail: no who / lines on its pages")

# ---- a 🤖 project: no model translates, blank lines, a base lettering, "awaiting" with its counts
before = n_page_requests()
jg = jobs.create("Made-up agent", [], pages3()[:2], {"src": "ja", "dst": "ko", "who": "agent", "style_note": "Short lines."})
check(until(jg, ("awaiting",)), f"the agent project rests awaiting ({state(jg)})")
check(n_page_requests() == before, "no page went to this app's translator")
t1 = trans(jg, "001")
check(set(t1) == {"1", "2", "3"} and all(e["tr"] == "" for e in t1.values()), "blank lines: every piece, no translation")
check(t1["1"]["src"] and "keep" not in t1["1"], "a blank line carries its source text and the default keep")
check(all(os.path.isfile(jobs.path(jg, "out", p + ".png")) for p in ("001", "002")), "each page lettered once (the cleared page)")
check(jobs.hist(jg).index("001") is not None, "the page's history has its base")
aw = jobs.read(jg)["awaiting"]
check(aw["agent"] == {"pages": 2, "pages_done": 0, "lines": 4, "filled": 0, "lettered": 0} and aw["me"]["pages"] == 0
      and aw["choose"] == 0, f"counts: 2 pages, 4 lines (the kept sound effect does not count) ({aw})")
check(who.note_code(aw) == "await_agent", "note code await_agent")
ev = [dd for e, dd in events if e == "project" and dd.get("id") == jg]
check(ev and ev[-1]["state"] == "awaiting" and ev[-1]["awaiting"]["agent"]["lines"] == 4, "the event carries the counts")
d = jobs.detail(jg)
check(d["pages"][0]["who"] == "agent" and d["pages"][0]["lines"] == {"of": 2, "filled": 0, "lettered": 0},
      "detail: page who + its lines")
check(d["options"]["style_note"] == "Short lines.", "the style note is stored in options")

# the agent hands in page 001's lines (💾 Apply path): filled, but not lettered by the agent yet
r = jobs.edit(jg, "001", [{"id": 1, "tr": "줄 하나"}, {"id": 2, "tr": "줄 둘"}], who="agent")
aw = jobs.read(jg)["awaiting"]
check(state(jg) == "awaiting" and aw["agent"]["filled"] == 2 and aw["agent"]["lettered"] == 0 and aw["agent"]["pages_done"] == 0,
      f"filled lines without the agent's lettering still wait ({aw['agent']})")
# its lettering (the stored look record), then the counts again
t1 = trans(jg, "001")
for k in ("1", "2"):
    t1[k]["look"] = {"v": 1, "by": "agent", "for": t1[k]["tr"], "default": True}
write_trans(jg, "001", t1)
who.update(jobs, jg)
aw = jobs.read(jg)["awaiting"]
check(aw["agent"]["lettered"] == 2 and aw["agent"]["pages_done"] == 1 and state(jg) == "awaiting", "page 001 done, 002 waits")
t1["1"]["tr"] = "바뀐 줄"
write_trans(jg, "001", t1)
check(not who.look_fresh(t1["1"]) and who.look_fresh(t1["2"]), "a lettering made for another text is stale")
t1["1"]["look"]["for"] = "바뀐 줄"
write_trans(jg, "001", t1)
# the last page: filled with looks -> done by itself
jobs.edit(jg, "002", [{"id": 1, "tr": "셋"}, {"id": 2, "tr": "넷"}], who="agent")
t2 = trans(jg, "002")
for k in ("1", "2"):
    t2[k]["look"] = {"v": 1, "by": "agent", "for": t2[k]["tr"], "spec": {"x": 1}}
write_trans(jg, "002", t2)
fin0 = jobs.read(jg).get("finished")
who.update(jobs, jg)
j = jobs.read(jg)
check(j["state"] == "done" and j["awaiting"] is None and j["finished"] >= fin0, "every line in and lettered: done by itself")
# a line emptied again -> awaiting again
jobs.edit(jg, "002", [{"id": 2, "tr": ""}], who="user")
check(state(jg) == "awaiting" and jobs.read(jg)["awaiting"]["agent"]["filled"] == 3, "a line emptied: awaiting again")

# ---- a ✍ project: lines typed by the person; no lettering mark needed
jm = jobs.create("Made-up me", [], pages3()[:1], {"src": "ja", "dst": "ko", "who": "me"})
check(until(jm, ("awaiting",)), "the me project rests awaiting")
check(who.note_code(jobs.read(jm)["awaiting"]) == "await_me", "note code await_me")
jobs.edit(jm, "001", [{"id": 1, "tr": "내가 쓴 줄"}])
check(jobs.read(jm)["awaiting"]["me"] == {"pages": 1, "pages_done": 0, "lines": 2, "filled": 1, "lettered": 1},
      "one of two lines typed (and drawn)")
jobs.edit(jm, "001", [{"id": 2, "tr": "또 한 줄"}])
check(state(jm) == "done" and jobs.read(jm)["awaiting"] is None, "every line typed: done")

# ---- a Mix project: read and cleared, nothing translated or lettered until the grid decides
before = n_page_requests()
jx = jobs.create("Made-up mix", [], pages3(), {"src": "ja", "dst": "ko", "who": "mix"})
check(until(jx, ("awaiting",)), "the mix project rests awaiting")
check(n_page_requests() == before, "no page translated before the grid")
check(all(os.path.isfile(jobs.path(jx, "clean", p + ".png")) and not os.path.isfile(jobs.path(jx, "out", p + ".png"))
          and not os.path.isfile(jobs.path(jx, "trans", p + ".json")) for p in ("001", "002", "003")),
      "pages read and cleared, no lines, no out picture")
aw = jobs.read(jx)["awaiting"]
check(aw["choose"] == 3 and who.note_code(aw) == "await_choose", f"3 pages to choose: await_choose ({aw})")
check(jobs.detail(jx)["pages"][0]["who"] == "choose", "detail: an undecided page says choose")
refused(lambda: who.set_who(jobs, jx, pages={"001": "choose"}), "choose is not a kind a caller sends", "app, agent or me")
refused(lambda: who.set_who(jobs, jx, pages={"009": "app"}), "an unknown page", "no such page")
refused(lambda: who.set_who(jobs, jx, pages={"001": "app"}, every="me"), "pages and every together", "give pages")
refused(lambda: who.set_who(jobs, jx), "nothing given", "give pages")
refused(lambda: who.set_who(jobs, jx, pages=[]), "pages not an object", "an object")
r = who.set_who(jobs, jx, pages={"001": "app", "002": "agent", "003": "me"})
check(r["queued"] and r["who_pages"] == {"001": "app", "002": "agent", "003": "me"}, f"the grid's choice queues the run ({r})")
check(until(jx, ("awaiting",)), "mix: the run ends awaiting (agent + me pages)")
check(n_page_requests() > before and trans(jx, "001")["1"]["tr"], "the ⚙ page is translated by this app")
check(trans(jx, "002")["1"]["tr"] == "" and trans(jx, "003")["1"]["tr"] == "", "the 🤖 / ✍ pages got blank lines")
aw = jobs.read(jx)["awaiting"]
check(aw["choose"] == 0 and aw["agent"]["pages"] == 1 and aw["me"]["pages"] == 1, f"counts after the grid ({aw})")
# refusals on decided pages
refused(lambda: who.set_who(jobs, jx, pages={"001": "agent"}), "a page this app translated, to the agent",
        "translated by this app")
r = who.set_who(jobs, jx, every="agent")
check(r["skipped"] == ["001"] and r["who_pages"]["003"] == "agent" and not r["queued"],
      f"All 🤖: the translated page is skipped, ✍ -> 🤖 only relabels ({r})")
check(jobs.read(jx)["awaiting"]["agent"]["pages"] == 2 and jobs.read(jx)["awaiting"]["me"]["pages"] == 0, "relabel counted")

# ---- a waiting page becomes ⚙: nothing filled -> the whole page; partly filled -> its empty lines
before = n_page_requests()
r = who.set_who(jobs, jx, pages={"002": "app"})
check(r["retranslate"] == ["002"] and r["queued"], f"nothing filled: the page is translated again ({r})")
check(until(jx, ("awaiting",)), "run done, page 003 still waits")
check(trans(jx, "002")["1"]["tr"] and n_page_requests() > before, "page 002 translated by this app")
steps = jobs.hist(jx).index("002")["steps"]
check(any(s.get("who") == "model" and s.get("what") == "retranslate" for s in steps), "one model retranslate step (↶ works)")
jobs.edit(jx, "003", [{"id": 1, "tr": "사람이 쓴 줄"}])
r = who.set_who(jobs, jx, pages={"003": "app"})
check(r["marked"] == {"003": 1} and not r["retranslate"], f"partly filled: its empty line is marked ({r})")
check(until(jx, ("done",)), "every page this app's or done: the project is done")
t3 = trans(jx, "003")
check(t3["1"]["tr"] == "사람이 쓴 줄" and t3["2"]["tr"] and not t3["2"].get("redo"), "the filled line stays, the empty one is translated")
check("awaiting" in jobs.read(jx) and jobs.read(jx)["awaiting"] is None, "awaiting cleared (null) once nothing waits")

# ---- Finish the rest: empty lines to this app (page -> ⚙), filled lines take this app's lettering (page stays 🤖)
jf = jobs.create("Made-up finish", [], pages3(), {"src": "ja", "dst": "ko", "who": "agent"})
check(until(jf, ("awaiting",)), "finish project awaiting")
jobs.edit(jf, "001", [{"id": 1, "tr": "에이"}, {"id": 2, "tr": "비"}], who="agent")   # all filled, no lettering
jobs.edit(jf, "002", [{"id": 1, "tr": "씨"}], who="agent")                           # partly filled
plan = who.finish_plan(jobs, jf)
check(plan["translate"] == {"002": 1, "003": 2} and plan["accept"] == {"001": ["1", "2"], "002": ["1"]},
      f"the plan: empty lines to translate, filled lines without a lettering to accept ({plan})")
jobs.letter = None   # a core without the lettering writer (an older core): only the translation part
r = who.finish(jobs, jf)
check(r["accepted"] == {} and r["who_pages"].get("002") == "app" and r["who_pages"].get("003") == "app"
      and r["retranslate"] == ["003"] and r["marked"] == {"002": 1}, f"finish without the writer ({r})")
check(until(jf, ("awaiting",)), "page 001 still waits for its lettering")
check(jobs.read(jf)["awaiting"]["agent"] == {"pages": 1, "pages_done": 0, "lines": 2, "filled": 2, "lettered": 0},
      "only page 001 waits (filled, not lettered)")
calls = []


def fake_letter(jid, body, who="user"):   # Jobs.letter as designed: lettering "app" -> look default
    calls.append((jid, body, who))
    for pg in body:
        units = trans(jid, pg["page"])
        for ln in pg["lines"]:
            e = units[str(ln["id"])]
            e["look"] = {"v": 1, "by": who, "for": e["tr"], "default": True}
        write_trans(jid, pg["page"], units)


jobs.letter = fake_letter
r = who.finish(jobs, jf)
check(calls and calls[0][2] == "user" and calls[0][1] == [{"page": "001", "lines": [
    {"id": 1, "tr": "에이", "was": "에이", "lettering": "app"}, {"id": 2, "tr": "비", "was": "비", "lettering": "app"}]}],
      f"the writer gets the filled lines with lettering app, by the user ({calls[:1]})")
check(r["accepted"] == {"001": 2} and state(jf) == "done", f"nothing waits after the button ({r})")
check(who.kind_of(jobs.read(jf), "001") == "agent", "an all-filled page stays the agent's")
del jobs.letter
# the same button with the real writer (Jobs.letter): both parts in one press
jr = jobs.create("Made-up finish real", [], pages3(), {"src": "ja", "dst": "ko", "who": "agent"})
check(until(jr, ("awaiting",)), "finish (real writer) project awaiting")
jobs.edit(jr, "001", [{"id": 1, "tr": "에이"}, {"id": 2, "tr": "비"}], who="agent")   # all filled, no lettering
r = who.finish(jobs, jr)
check(r["accepted"] == {"001": 2} and sorted(r["retranslate"]) == ["002", "003"], f"real writer: 001 accepted, the rest to this app ({r})")
check(until(jr, ("done",)), "real writer: nothing waits after the button")
t1 = trans(jr, "001")
check(all(t1[k]["look"].get("default") is True and t1[k]["look"]["by"] == "user" and t1[k]["look"]["for"] == t1[k]["tr"]
          for k in ("1", "2")), "real writer: page 001's lines hold this app's lettering, chosen by the user, for their text")
steps = jobs.hist(jr).index("001")["steps"]
check(any(s.get("who") == "user" and s.get("what") == "letter" for s in steps), "real writer: one letter step by the user (↶ works)")
check(who.kind_of(jobs.read(jr), "001") == "agent", "real writer: the all-filled page stays the agent's")
# several whole pages to this app in one call: each is redone, the run starts once at the end (no NOT_NOW between pages)
jq = jobs.create("Made-up all back", [], pages3(), {"src": "ja", "dst": "ko", "who": "agent"})
check(until(jq, ("awaiting",)), "all-back project awaiting")
r = who.set_who(jobs, jq, every="app")
check(sorted(r["retranslate"]) == ["001", "002", "003"] and r["queued"], f"three blank pages to this app in one call ({r})")
check(until(jq, ("done",)) and all(trans(jq, p)["1"]["tr"] for p in ("001", "002", "003")), "the run translated all three")
# ✍ pages are not touched by the button
jm2 = jobs.create("Made-up me 2", [], pages3()[:1], {"src": "ja", "dst": "ko", "who": "me"})
check(until(jm2, ("awaiting",)), "me project 2 awaiting")
r = who.finish(jobs, jm2)
check(r["who_pages"] == {} and not r["queued"] and state(jm2) == "awaiting", "Finish the rest leaves ✍ pages alone")

# ---- the style note: this app's translator gets it; a change applies to the next request
js = jobs.create("Made-up style", [], pages3()[:1], {"src": "ja", "dst": "ko", "style_note": "Polite speech; Taro stays Taro."})
check(until(js, ("done",)), "style project done")
last = fake.page_requests(retries=True)[-1]
user = [m for m in last["messages"] if m["role"] == "user"][-1]
utext = " ".join(p.get("text", "") for p in user["content"] if p.get("type") == "text")
sysm = [m for m in last["messages"] if m["role"] == "system"][0]["content"]
check(translate.STYLE_HEAD in utext and "Polite speech; Taro stays Taro." in utext, "the note is in the user message")
check("Polite speech" not in (sysm if isinstance(sysm, str) else json.dumps(sysm)), "never in the system prompt")
check(utext.index("Polite speech") < utext.index(translate.PIECES_HEAD.strip()[:20]), "before the pieces")
check(who.set_style_note(jobs, js, "  Rough speech.  ") == "Rough speech." and jobs.read(js)["options"]["style_note"] == "Rough speech.",
      "the note changed")
refused(lambda: who.set_style_note(jobs, js, "y" * 2001), "a changed note too long", "2000")
jobs.redo(js, "001", "translate")
check(until(js, ("done",)), "re-translated")
last = fake.page_requests(retries=True)[-1]
utext = " ".join(p.get("text", "") for p in [m for m in last["messages"] if m["role"] == "user"][-1]["content"]
                 if p.get("type") == "text")
check("Rough speech." in utext and "Polite speech" not in utext, "the next request carries the changed note")
check(who.set_style_note(jobs, js, "") == "" and translate.STYLE_HEAD not in translate.user_text(
    [{"id": 1, "src": "テスト"}], "ja", "ko", style=translate.style_of(jobs.read(js)["options"])), "an empty note sends nothing")
est0 = translate.estimate_tokens([{"id": 1, "src": "テスト"}], "ja", "ko", {"src": "ja", "dst": "ko"})
est1 = translate.estimate_tokens([{"id": 1, "src": "テスト"}], "ja", "ko", {"src": "ja", "dst": "ko", "style_note": "z" * 600})
check(est1 > est0 + 150, f"the context guard counts the note ({est0} -> {est1})")

# ---- the switches (config.toml [agent])
cfg["agent"] = {"finish_rest": False, "style_note": False}
refused(lambda: who.finish(jobs, jm2), "finish switched off", "switched off")
refused(lambda: who.set_style_note(jobs, js, "x"), "style note switched off", "switched off")
check("style_note" not in jobs.resolve_options({"src": "ja", "dst": "ko", "style_note": "dropped"}), "switch off: the note is dropped")
check(who.features(cfg) == {"modes": ["app", "agent", "me", "mix"], "finish_rest": False, "style_note": False,
                            "letter_when": "page"}, "features tell the switches")
cfg["agent"] = {"letter_when": "end"}
check(who.features(cfg)["finish_rest"] is True and who.letter_when(cfg) == "end", "on by default; letter_when end")
del cfg["agent"]

# ---- hide / delete a waiting page
jh = jobs.create("Made-up hide", [], pages3()[:2], {"src": "ja", "dst": "ko", "who": "me"})
check(until(jh, ("awaiting",)), "hide project awaiting")
jobs.edit(jh, "001", [{"id": 1, "tr": "가"}, {"id": 2, "tr": "나"}])
check(state(jh) == "awaiting", "page 002 still waits")
jobs.set_hidden(jh, "002", True)
check(state(jh) == "done", "the waiting page hidden: done")
jobs.set_hidden(jh, "002", False)
check(state(jh) == "awaiting", "shown again: awaiting")
who.set_who(jobs, jh, pages={"002": "agent"})
jobs.delete_page(jh, "002")
check(state(jh) == "done" and "002" not in (jobs.read(jh).get("who_pages") or {}), "the page deleted: its kind goes, done")

# ---- busy: a project being worked on refuses a who change
jb = jobs.create("Made-up busy", [], pages3()[:1], {"src": "ja", "dst": "ko", "who": "agent"})
check(until(jb, ("awaiting",)), "busy project awaiting")
jobs.page_work.add(jb)
refused(lambda: who.set_who(jobs, jb, pages={"001": "me"}), "a request works on the project", "worked on", Busy)
refused(lambda: who.finish(jobs, jb), "finish while a request works on it", "worked on", Busy)
jobs.page_work.discard(jb)
check(who.handle(jobs, jb, "style_note", {"style_note": "Note."}) == {"style_note": "Note."}, "the route handler: style note")
refused(lambda: who.handle(jobs, jb, "who", {"pages": {"001": "me"}, "x": 1}), "the route: extra keys", "send pages")
refused(lambda: who.handle(jobs, jb, "finish", {"x": 1}), "the route: finish takes nothing", "empty object")
refused(lambda: who.handle(jobs, jb, "style_note", {}), "the route: style_note missing", "style_note")
refused(lambda: who.handle(jobs, "20990101-000000_nope", "finish", {}), "the route: no project", "no project", FileNotFoundError)

# ---- a restart keeps "awaiting" (it is no active state: never queued again)
jobs2 = Jobs(cfg, llm, gate, start=False)
check(jb not in jobs2.queue and jobs2.read(jb)["state"] == "awaiting", "a restart leaves an awaiting project resting")
jobs2.shutdown()

# ---- the helpers: kinds and counts with a change laid over
jjob = jobs.read(jx)
check(who.counts(jjob, ["001", "002", "003"]) == {"app": 3, "agent": 0, "me": 0, "choose": 0}, "counts of the mix project now")
check(who.counts({"options": {"who": "mix"}}, ["001", "002"], {"002": "agent"}) == {"app": 0, "agent": 1, "me": 0, "choose": 1},
      "counts with a change laid over")

# ---- headless.Session: set_who / finish / style_note run their work at once
from transapp import headless  # noqa: E402
jobs.shutdown()
with headless.Session(cfg, "hl") as s:
    sid = s.new(pages3()[:2], {"src": "ja", "dst": "ko", "who": "mix"})
    j = s.run(sid)
    check(j["state"] == "awaiting" and j["awaiting"]["choose"] == 2, "Session: a mix project rests awaiting")
    j = s.set_who(sid, pages={"001": "app", "002": "agent"})
    check(j["state"] == "awaiting" and j["who"]["who_pages"] == {"001": "app", "002": "agent"}
          and os.path.isfile(os.path.join(s.dir(sid), "out", "001.png")), "Session.set_who ran the run at once")
    check(s.style_note(sid, "Brief.") == "Brief.", "Session.style_note")
    j = s.finish(sid)
    check(j["state"] == "done" and j["who"]["retranslate"] == ["002"], "Session.finish: the agent's page translated here")

fake.stop()
check.done()
