# SPDX-License-Identifier: AGPL-3.0-only
"""The project's names list (transapp/names.py and its hooks in jobs.py, translate.py, checks.py): names.apply (set, not a
name, back to the model, limits, `later` while the project runs, `done`), merge_model (a person's entries are locked, the
ones taken off stay out), a project from before the list, the glossary sent (a person's entries first among the 80, a
hiragana-only one kept), and a run with a stand-in model that keeps listing its own spellings: a name set while the run
is at work holds from the next page on and the model never changes it back.
Made-up pages, lines and names only. Usage: <python> tests/test_names.py"""
import copy
import json
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import PIECES_HEAD, Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import checks, names, translate  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
EMPTY = {"v": 1, "set": {}, "off": [], "later": []}


def refused(changes, job, want, what):
    before = copy.deepcopy(job)
    try:
        names.apply(job, changes, "user", False)
        check(False, f"refused: {what}")
    except ValueError as e:
        check(str(e) == want and job == before, f"refused, nothing changed: {what} ({e})")


# ---- a project from before the list
check(names.layer(None) == EMPTY and names.layer("x") == EMPTY and names.set_keys(None) == set(), "no names = the empty layer")
check(names.merge_model({"タロウ": "Taro"}, {"ハナ": "Hana", "タロウ": "Tarou"}, None) == {"タロウ": "Tarou", "ハナ": "Hana"},
      "merge_model without a layer: the model's names go in as before")
check(names.merge_model(None, None, None) == {}, "merge_model of nothing")

# ---- apply: set, change, not a name, use again, back to the model
job = {"id": "x", "glossary": {"タロウ": "Taro", "ハナ": "Hana"}}
names.apply(job, {"set": {"タロウ": "Tarou"}}, "user", False, now=100.0)
check(job["glossary"] == {"タロウ": "Tarou", "ハナ": "Hana"}
      and job["names"] == {"v": 1, "set": {"タロウ": {"tr": "Tarou", "by": "user", "t": 100.0}}, "off": [], "later": []},
      f"set: the reading changed, the entry is a person's; nothing noted for later while not running ({job['names']})")
names.apply(job, {"set": {"  さくら ": " Sakura  "}}, "agent", False, now=101.0)
check(job["glossary"]["さくら"] == "Sakura" and job["names"]["set"]["さくら"] == {"tr": "Sakura", "by": "agent", "t": 101.0},
      "set: a new name, trimmed, by the agent")
names.apply(job, {"set": {"タロウ": "Tarou"}}, "agent", False, now=150.0)
check(job["names"]["set"]["タロウ"] == {"tr": "Tarou", "by": "user", "t": 100.0}, "the same reading again changes nothing")
names.apply(job, {"set": {"ハナ": None, "タロウ": None}}, "user", False)
check("ハナ" not in job["glossary"] and "タロウ" not in job["glossary"] and job["names"]["off"] == ["ハナ", "タロウ"]
      and set(job["names"]["set"]) == {"さくら"}, "null = not a name: out of the glossary and of set, into off")
names.apply(job, {"set": {"ハナ": "Hanna"}}, "user", False, now=102.0)
check(job["names"]["off"] == ["タロウ"] and job["glossary"]["ハナ"] == "Hanna" and job["names"]["set"]["ハナ"]["tr"] == "Hanna",
      "a reading for a name that was off: used again")
names.apply(job, {"set": {"ハナ": "", "タロウ": ""}}, "user", False)
check("ハナ" not in job["names"]["set"] and job["glossary"]["ハナ"] == "Hanna" and job["names"]["off"] == []
      and "タロウ" not in job["glossary"], "\"\" = back to the model: out of set and off, the reading stays in the glossary")
check(job["id"] == "x" and set(job) == {"id", "glossary", "names"}, "apply touches glossary and names only")
old = {"glossary": {"タロウ": "Taro"}, "names": {"v": 1, "set": {"ハナ": {"tr": "Hana"}}, "off": ["タロウ", 5, "ハナ"], "later": "x"}}
names.apply(old, {"done": ["none"]}, "user", False)
check(old["glossary"] == {"ハナ": "Hana"} and old["names"]["off"] == ["タロウ"] and old["names"]["later"] == []
      and old["names"]["set"]["ハナ"]["by"] == "user",
      "a layer that broke its two rules is put right: a set entry is in the glossary, an off entry is not")

# ---- refusals: nothing changes
for bad, what in (({"set": {"": "x"}}, "an empty source"), ({"set": {"x": "   "}}, "a blank reading"),
                  ({"set": {"x": "a\nb"}}, "a reading of two lines"), ({"set": {"a\tb": "x"}}, "a tab in the source"),
                  ({"set": {"x" * 41: "a"}}, "a source of 41 letters"), ({"set": {"x": "a" * 41}}, "a reading of 41 letters"),
                  ({"set": {"x": 5}}, "a reading that is a number"), ({"set": {"x": False}}, "a reading that is false"),
                  ({"set": {"x": "\ud800"}}, "half a character"), ({"done": ["a b"]}, "a line separator in done"),
                  # a format character is invisible, and some of them change how the rest of the name displays
                  ({"set": {"x": "a\u202eb"}}, "U+202E right-to-left override in a reading"),
                  ({"set": {"x": "a\u200bb"}}, "U+200B zero width space in a reading"),
                  ({"set": {"x": "a\u200db"}}, "U+200D zero width joiner in a reading"),
                  ({"set": {"x": "a\ufeffb"}}, "U+FEFF in a reading"),
                  ({"set": {"x": "a\u2067b"}}, "U+2067 isolate in a reading"),
                  ({"set": {"x": "a\u00adb"}}, "U+00AD soft hyphen in a reading"),
                  ({"set": {"a\u202eb": "x"}}, "…and in the source spelling"),
                  ({"set": {"x": "a", " x ": "b"}}, "one source twice once trimmed (as one name: TWIN)"),
                  ({"set": {"Tom": "Tomu", "tom": "Thomas"}}, "one name in two cases (TWIN)"),
                  ({"set": {"Dr X": "a", "DrX": None}}, "one name with and without a space (TWIN)")):
    # two spellings of one name in ONE request: the twin answer, not the bad-name one
    refused(bad, job, names.TWIN if "TWIN" in what else names.BAD_NAME, what)
# an ordinary name in each of the five scripts still passes (made up)
for good, lang in (("김하늘", "ko"), ("佐藤 花", "ja"), ("林小雨", "zh"), ("Анна Петрова", "ru"), ("Müller-Lüdenscheidt", "de")):
    check(names._name(good) == good, f"an ordinary {lang} name is still a name ({good})")
    plain = {"glossary": {}, "names": dict(EMPTY, set={}, off=[], later=[])}
    names.apply(plain, {"set": {good: good}}, "user", False, now=1.0)
    check(plain["glossary"] == {good: good}, f"…and is taken as a source spelling and a reading ({lang})")
check(all(names._name(c) == c for c in ("Smith-Jones", "O'Neill", "van der Berg", "李", "あ", "한")),
      "one letter, a hyphen, an apostrophe and a space are all still names")

# a twin is refused only against the person's own entries (set, off), never against the model's list
twin = {"glossary": {"Tom": "Tomu", "Ann": "An"}, "names": {"v": 1, "set": {"Ann": {"tr": "An", "by": "user", "t": 1.0}}, "off": ["Bob"], "later": []}}
for bad, what in (({"set": {"ANN": "Anne"}}, "a set name in another case"),
                  ({"set": {"B ob": "Bobu"}}, "a not-a-name entry with a space"),
                  ({"set": {"ann": ""}}, "back to the model, in another case")):
    refused(bad, twin, names.TWIN, what)
names.apply(twin, {"set": {"Tom": "Thomas", "Bob": "Bobu", "Ann": None}}, "user", False)
check(twin["glossary"] == {"Tom": "Thomas", "Bob": "Bobu"} and twin["names"]["off"] == ["Ann"], "the same spellings are changed as before")
model = {"glossary": {"Tom": "Tomu"}, "names": dict(EMPTY, set={}, off=[], later=[])}
names.apply(model, {"set": {"tom": "Thomas"}}, "user", False, now=5.0)
check(model["glossary"] == {"tom": "Thomas"} and set(model["names"]["set"]) == {"tom"},
      f"a person's spelling of a name the model's list holds in another case: taken, it replaces the model's ({model['glossary']})")
model = {"glossary": {"Tom": "Tomu", "Ann": "An"}, "names": dict(EMPTY, set={}, off=[], later=[])}
names.apply(model, {"set": {"TOM": None}}, "user", False)
check(model["glossary"] == {"Ann": "An"} and model["names"]["off"] == ["TOM"]
      and names.merge_model(model["glossary"], {"Tom": "Tomu"}, model["names"]) == {"Ann": "An"},
      "not a name, in another case than the model's: taken, the model's spelling goes too and stays out")
# three cases: the model's list holds one name twice (two pages); each spelling can be corrected
for gl, change, want, what in (
        ({"Tom": "Tomu", "TOM": "Tomu"}, {"Tom": "Thomas"}, {"Tom": "Thomas"}, "a reading for one of two capitals"),
        ({"Tom": "Tomu", "TOM": "Tomu"}, {"TOM": None}, {}, "not a name, for the other spelling"),
        ({"김철수": "a", "김 철수": "b"}, {"김철수": "Kim"}, {"김철수": "Kim"}, "a reading for a name with and without a space")):
    job2 = {"glossary": dict(gl), "names": dict(EMPTY, set={}, off=[], later=[])}
    names.apply(job2, {"set": change}, "user", False)
    check(job2["glossary"] == want, f"the model's list holds one name twice: {what} is taken and covers both spellings ({job2['glossary']})")
job2 = {"glossary": {"Tom": "Tomu", "TOM": "Tomo"}, "names": dict(EMPTY, set={}, off=[], later=[])}
names.apply(job2, {"set": {"tom": "Thomas"}}, "user", True, now=7.0)
check(job2["names"]["later"] == [{"src": "tom", "from": "Tomu", "to": "Thomas", "by": "user", "t": 7.0}],
      f"while the project runs, a new spelling notes the model's reading as the one earlier pages still write ({job2['names']['later']})")
# merge_model: a name the list holds already in another spelling is not added again; the first spelling stays
check(names.merge_model({"Tom": "Tomu"}, {"TOM": "Tomu", "Ann": "An"}, None) == {"Tom": "Tomu", "Ann": "An"}
      and names.merge_model({"김철수": "Kim Cheolsu"}, {"김 철수": "Kim Chul-soo"}, None) == {"김철수": "Kim Cheolsu"}
      and names.merge_model({}, {"Tom": "Tomu", "TOM": "Tomo"}, None) == {"Tom": "Tomu"}
      and names.merge_model({"Tom": "Tomu"}, {"Tom": "Tommy"}, None) == {"Tom": "Tommy"},
      "merge_model: another spelling of a name the list holds is skipped (the first stays); the same spelling still takes the model's new reading")
for bad, what in (({"set": []}, "set as a list"), ({"put": {}}, "another key"), ("x", "not an object"), ({"done": "x"}, "done as text"),
                  ({"set": {"x": "a"}, "who": "model"}, "who inside names")):
    refused(bad, job, names.BAD_SHAPE, what)
check(names.check({"set": {"x" * 40: "y" * 40}, "done": []}) == ({"x" * 40: "y" * 40}, []) and names.check({}) == ({}, [])
      and names.check({"set": None, "done": None}) == ({}, []), "40 letters pass; empty parts pass")
full = {"glossary": {}}
names.apply(full, {"set": {f"name{i}": f"N{i}" for i in range(200)}}, "user", False)
check(len(full["names"]["set"]) == 200 and len(full["glossary"]) == 200, "200 names of a person's own")
refused({"set": {"one more": "x"}}, full, names.TOO_MANY, "name 201")
names.apply(full, {"set": {"name7": "Seven"}}, "user", False)
check(full["glossary"]["name7"] == "Seven", "a full list still takes a change of one of its names")
names.apply(full, {"set": {f"name{i}": None for i in range(200)}}, "user", False)
check(len(full["names"]["off"]) == 200 and full["glossary"] == {} and full["names"]["set"] == {}, "200 taken off")
refused({"set": {"one more": None}}, full, names.TOO_MANY, "off 201")
refused({"set": {f"n{i}": "x" for i in range(401)}}, {"glossary": {}}, names.TOO_MANY, "401 entries in one request")

# ---- later: a reading changed while the project is being translated
run = {"glossary": {"タロウ": "Taro"}}
names.apply(run, {"set": {"タロウ": "Tarou"}}, "user", True, now=5.0)
check(run["names"]["later"] == [{"src": "タロウ", "from": "Taro", "to": "Tarou", "by": "user", "t": 5.0}],
      f"while running: the change is noted for the earlier pages ({run['names']['later']})")
names.apply(run, {"set": {"タロウ": "Tarow"}}, "agent", True, now=6.0)
check([(x["from"], x["to"], x["by"]) for x in run["names"]["later"]] == [("Taro", "Tarow", "user"), ("Tarou", "Tarow", "agent")],
      "changed again: every open item goes to the newest reading, the reading between is noted too")
names.apply(run, {"set": {"タロウ": "Taro"}}, "user", True, now=7.0)
check([(x["from"], x["to"]) for x in run["names"]["later"]] == [("Tarou", "Taro"), ("Tarow", "Taro")],
      "changed back: the item whose pages already write it is gone")
names.apply(run, {"set": {"ジロウ": "Jiro"}}, "user", True, now=8.0)
check(run["names"]["later"][-1] == {"src": "ジロウ", "from": "", "to": "Jiro", "by": "user", "t": 8.0}, "a new name while running: from is empty")
names.apply(run, {"set": {"ジロウ": "Jirou"}}, "user", False, now=9.0)
check([(x["src"], x["from"], x["to"]) for x in run["names"]["later"]][-1] == ("ジロウ", "", "Jirou") and len(run["names"]["later"]) == 3,
      "changed after the run: the open item follows, no new one")
names.apply(run, {"done": ["タロウ"]}, "user", False)
check([x["src"] for x in run["names"]["later"]] == ["ジロウ"] and run["glossary"]["タロウ"] == "Taro", "done drops that name's items only")
names.apply(run, {"set": {"ジロウ": None}}, "user", True)
check(run["names"]["later"] == [], "not a name: nothing left to update")

# ---- merge_model: locked and blocked entries
layer = {"v": 1, "set": {"タロウ": {"tr": "Tarou", "by": "user", "t": 1.0}}, "off": ["ドン"], "later": []}
m = names.merge_model({"タロウ": "Tarou", "ハナ": "Hana"}, {"タロウ": "Taro", "ドン": "Don", "ハナ": "Hanna", "ジロウ": "Jiro", "タ ロウ": "Ta Ro"}, layer)
check(m == {"タロウ": "Tarou", "ハナ": "Hanna", "ジロウ": "Jiro"},
      f"the model cannot change a person's name nor bring back one taken off, also under a spelling with a space ({m})")
check(names.merge_model({"ドン": "Don"}, {}, layer) == {"タロウ": "Tarou"}, "the glossary given is put right by the layer")
g0 = {"タロウ": "Tarou"}
names.merge_model(g0, {"ハナ": "Hana"}, layer)
check(g0 == {"タロウ": "Tarou"}, "merge_model returns a new dict")

# ---- the model's sanity rule does not judge a person's names; they go first among the 80 sent
gl = {"ねこ": "Neko", "ねえまって": "Wait", "山田": "Yamada"}
check(translate.clean_glossary(gl, "ja") == {"山田": "Yamada"} and translate.clean_glossary(gl, "ja", keep={"ねこ"}) == {"ねこ": "Neko", "山田": "Yamada"},
      "clean_glossary(keep=): a hiragana-only name a person set stays; the model's hiragana phrase does not")
check(checks.name_faults("ねこがきた", "The cat came", gl, "ja") == []
      and checks.name_faults("ねこがきた", "The cat came", gl, "ja", locked={"ねこ"}) == ["name:ねこ"]
      and checks.name_faults("ねこがきた", "Neko came", gl, "ja", locked={"ねこ"}) == [],
      "name_faults(locked=): a line is held to a person's hiragana-only name")
check("name:ねこ" in checks.line_faults("ねこがきた", "The cat came", "ja", "en", glossary=gl, locked={"ねこ"})
      and not any(f.startswith("name:") for f in checks.line_faults("ねこがきた", "The cat came", "ja", "en", glossary=gl)),
      "line_faults passes locked on")
units = [{"id": 1, "kind": "text", "bubble": 0, "src": "やあ"}]
big = {f"名前{i}": f"Name{i}" for i in range(100)}
big["ねこ"] = "Neko"
big["最後"] = "Last"
ut = translate.user_text(units, "ja", "en", big, keep={"ねこ", "最後"})
line = ut.split("\n", 1)[0]
check(line.startswith("Glossary (Japanese -> English): ねこ = Neko; 最後 = Last; 名前0 = Name0") and line.count(" = ") == 80
      and "名前77 = " in line and "名前78 = " not in line, "user_text(keep=): a person's entries first, 80 entries in all")
ut = translate.user_text(units, "ja", "en", big)
check("ねこ" not in ut and "最後" not in ut.split("\n", 1)[0] and ut.split("\n", 1)[0].count(" = ") == 80,
      "without keep: the first 80 that pass the rule, as before")
msgs = translate.page_messages(units, "ja", "en", {}, {"ねこ": "Neko"}, keep={"ねこ"})
check("ねこ = Neko" in msgs[1]["content"][-1]["text"], "page_messages passes keep on")


# ---- a run: the stand-in model lists its own spellings on every page and never obeys the glossary
class NameLLM(FakeLLM):
    """Every line is "Tesuto and Suto say <id>"; every page's names are テスト -> Tesuto and スト -> Suto (both printed in the
    stand-in pages' pieces, so they pass the glossary rule). `hook(n)` is called before page request n is answered."""
    hook = None

    def reply_for(self, body):
        if ((body.get("response_format") or {}).get("json_schema") or {}).get("name") == "page_read":
            return super().reply_for(body)
        if self.hook and not self.is_retry(body):
            self.hook(len(self.page_requests()))
        ids = [p["id"] for p in self.pieces_of(body)]
        return json.dumps({"lines": [{"id": i, "text": f"Tesuto and Suto say {i}"} for i in ids],
                           "names": [{"src": "テスト", "tr": "Tesuto"}, {"src": "スト", "tr": "Suto"}]}, ensure_ascii=False)


def glossary_line(body):
    user = [m for m in body["messages"] if m["role"] == "user"][-1]
    text = next(p["text"] for p in user["content"] if p.get("type") == "text" and PIECES_HEAD in p.get("text", ""))
    m = re.search(r"^Glossary \([^)]*\): (.*)$", text, re.M)
    return m.group(1) if m else ""


root = tmp_root("names_")
fake = NameLLM().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
pages3 = [("1.png", page_png()), ("2.png", page_png()), ("3.png", page_png())]

# a project nobody touched: the model's names, no layer (as before the list existed)
j0 = jobs.create("Made-up plain", [], pages3, {"src": "ja", "dst": "en"})
def ended(jid):
    """The project's run is done and has let go of the project (it writes "done" a moment before it does)."""
    return wait_for(lambda: jobs.read(jid)["state"] == "done" and jobs.current != jid, 60)


check(ended(j0), "a plain project done")
job0 = jobs.read(j0)
check(job0["glossary"] == {"テスト": "Tesuto", "スト": "Suto"} and "names" not in job0 and "names" not in jobs.detail(j0),
      f"nobody set a name: the model's glossary, no names key ({job0['glossary']})")
reqs = fake.page_requests()
check(glossary_line(reqs[0]) == "" and glossary_line(reqs[1]) == "テスト = Tesuto; スト = Suto", "the next page gets the model's names")

# a name set, one taken off and one added while page 2 is at the model
n0 = len(fake.page_requests())
j1 = jobs.create("Made-up names", [], pages3, {"src": "ja", "dst": "en"}, queue=False)
seen = {}


def during(n):
    if n - n0 == 2 and not seen:   # page 2's request is at the model: the run waits for this reply
        seen["running"] = jobs.current == j1
        seen["answer"] = jobs.edit_many(j1, None, who="agent", what="names",
                                        names={"set": {"テスト": "Tess", "スト": None, "ねこ": "Neko"}})


fake.hook = during
jobs.resume(j1)
check(ended(j1), "the project with a name change in the middle: done")
fake.hook = None
a = seen.get("answer") or {}
check(seen.get("running") is True and a.get("lettering") == "none" and a.get("pages") == [] and a.get("lines") == 0
      and a.get("glossary") == {"テスト": "Tess", "ねこ": "Neko"} and set(a["names"]["set"]) == {"テスト", "ねこ"}
      and a["names"]["off"] == ["スト"], f"names alone are taken while the project runs ({a.get('glossary')})")
later = [(x["src"], x["from"], x["to"], x["by"]) for x in a["names"]["later"]]
check(later == [("テスト", "Tesuto", "Tess", "agent"), ("ねこ", "", "Neko", "agent")], f"… and noted for the earlier pages ({later})")
job1 = jobs.read(j1)
check(job1["glossary"] == {"テスト": "Tess", "ねこ": "Neko"} and job1["names"]["off"] == ["スト"]
      and job1["names"]["set"]["テスト"]["tr"] == "Tess" and job1["names"]["set"]["テスト"]["by"] == "agent",
      f"after the run: the model listed テスト and スト again on pages 2 and 3 and changed neither ({job1['glossary']})")
mine = fake.page_requests()[n0:]
lines = [glossary_line(r) for r in mine]
check(len(mine) == 3 and lines[0] == "" and lines[1] == "テスト = Tesuto; スト = Suto" and lines[2] == "テスト = Tess; ねこ = Neko",
      f"page 3 is sent the person's names (a hiragana-only one too), not the one taken off ({lines})")
retry = [r for r in fake.retry_requests() if glossary_line(r) == "テスト = Tess; ねこ = Neko"]
check(len(retry) == 1 and [p["id"] for p in FakeLLM.pieces_of(retry[0])] == [1, 2],
      "page 3's lettered lines that lack the person's name are asked once more (held to it)")
with open(jobs.path(j1, "trans", "003.json"), encoding="utf-8") as f:
    t3 = json.load(f)
check(t3["units"]["1"]["tr"] == "Tesuto and Suto say 1", "(the stand-in never obeys: the line stays for the person to fix)")
check(jobs.detail(j1)["names"]["set"]["ねこ"]["tr"] == "Neko" and jobs.detail(j1)["glossary"]["テスト"] == "Tess",
      "the project detail carries names and glossary")
# the update of the earlier pages, as the page does it afterwards: the lines + done in one call
r = jobs.edit_many(j1, [{"page": "001", "units": [{"id": 1, "tr": "Tess and Suto say 1", "was": "Tesuto and Suto say 1"}]}],
                   what="names", names={"done": ["テスト", "ねこ"]})
check(r["lettering"] == "done" and r["names"]["later"] == [] and r["pages"][0]["lines"] == 1
      and jobs.history(j1, "001")["steps"][-1]["what"] == "names", f"the earlier page updated, the later items done ({r['pages']})")
# a line marked for the model again reads the names fresh
n1 = len(fake.requests)
jobs.edit(j1, "002", [{"id": 1, "retranslate": True}])
check(ended(j1), "one line translated again")
again = [r for r in fake.requests[n1:] if not FakeLLM.is_retry(r)]
check(len(again) == 1 and glossary_line(again[0]) == "テスト = Tess; ねこ = Neko", "a line translated again is sent the person's names")
check(jobs.read(j1)["glossary"] == {"テスト": "Tess", "ねこ": "Neko"}, "… and the glossary is as it was")

# ---- an ordinary word the model reported as a name is no name unless a person set it (made-up words from the list)
_ordinary = names.merge_model(None, {"기왕": "Gi-wang", "어차피": "Eo-chapi", "やっぱり": "Yappari"}, None)
check(_ordinary == {}, f"an ordinary word the model took for a name adds no entry ({_ordinary})")
# a real-looking made-up name next to them is still added
_mixed = names.merge_model(None, {"기왕": "Gi-wang", "하늘": "Haneul", "やっぱり": "Yappari"}, None)
check(_mixed == {"하늘": "Haneul"}, f"…while a real name beside them is added ({_mixed})")
# a person who sets one of the words keeps it
_person = {"v": 1, "set": {"기왕": {"tr": "Gi-wang", "by": "user", "t": 0}}, "off": [], "later": []}
_set = names.merge_model(None, {"기왕": "Gi-wang"}, _person)
check(_set == {"기왕": "Gi-wang"}, f"a person's own setting of an ordinary word stays ({_set})")
# the list is the kinds it should be: no kinship or address terms, and the words the fault named are in it
check(all(w not in names.ORDINARY["ko"] for w in ("오빠", "언니", "선배", "아버지")),
      "no kinship or address term is listed as ordinary")
check("기왕" in names.ORDINARY["ko"] and "やっぱり" in names.ORDINARY["ja"], "the words the fault named are listed")
check(not (set(names.ORDINARY["ko"]) & set(names.ORDINARY["ja"])),
      "no word is in two sources' lists (the merged set is safe)")

# ---- the model's names: format and control characters are dropped; a name kept from older data stays changeable
ZW, SHY, RLM = "​", "­", "‏"
_clean = names.merge_model(None, {f"タ{ZW}ロウ": f"Ta{ZW}rou", f"ハ{SHY}ナ": f"Ha{SHY}na", f"{RLM}ジロウ{RLM}": f"Jiro{RLM}",
                                  f"ド\tン": "Don", ZW: "Nothing", f"{SHY}{RLM}": "Nothing", "ケン": f"{ZW}{RLM}"}, None)
check(_clean == {"タロウ": "Tarou", "ハナ": "Hana", "ジロウ": "Jiro", "ドン": "Don"},
      f"a model's name and reading are stored cleaned; one with nothing usable left is skipped ({_clean})")
_off = {"v": 1, "set": {"タロウ": {"tr": "Tarou", "by": "user", "t": 1.0}}, "off": ["ハナ"], "later": []}
_back = names.merge_model(None, {f"タ{ZW}ロウ": "Taro", f"ハ{SHY}ナ": "Hana"}, _off)
check(_back == {"タロウ": "Tarou"}, f"a hidden character no longer gets past a person's own entry or one taken off ({_back})")
for ch, what in ((ZW, "a zero width space"), (SHY, "a soft hyphen"), (RLM, "a right-to-left mark")):
    src = f"マ{ch}リ"
    old = {"glossary": {src: "Mari", "ユキ": "Yuki"}, "names": dict(EMPTY, set={}, off=[], later=[])}
    names.apply(old, {"set": {src: "Marie"}}, "user", True, now=3.0)
    check(old["glossary"][src] == "Marie" and old["names"]["set"][src]["tr"] == "Marie"
          and old["names"]["later"] == [{"src": src, "from": "Mari", "to": "Marie", "by": "user", "t": 3.0}],
          f"an old stored name with {what} can still be changed")
    names.apply(old, {"done": [src]}, "user", False)
    check(old["names"]["later"] == [], f"…marked done")
    names.apply(old, {"set": {src: ""}}, "user", False)
    check(src not in old["names"]["set"] and old["glossary"][src] == "Marie", f"…given back to the model")
    names.apply(old, {"set": {src: None}}, "user", False)
    check(src not in old["glossary"] and old["names"]["off"] == [src] and old["glossary"] == {"ユキ": "Yuki"},
          f"…and taken off")
    names.apply(old, {"set": {src: "Mari"}}, "user", False)
    check(old["glossary"][src] == "Mari" and old["names"]["off"] == [], f"…and set again from the taken-off list")
    refused({"set": {f"ユ{ch}キ": "Yuki"}}, old, names.BAD_NAME, f"a new name with {what} is still refused")
    refused({"set": {src: f"Ma{ch}ri"}}, old, names.BAD_NAME, f"a new reading with {what} is still refused, also for an old name")
check(names.check({"set": {f"マ{ZW}リ": None}}, {f"マ{ZW}リ"}) == ({f"マ{ZW}リ": None}, [])
      and names.stored({"glossary": {"a": "A"}, "names": {"v": 1, "set": {"b": {"tr": "B"}}, "off": ["c"],
                                                          "later": [{"src": "d", "from": "", "to": "D"}]}}) == {"a", "b", "c", "d"},
      "check takes a stored spelling exactly as stored; stored lists glossary, set, off and later")
# …and through the project: the multi-page edit (the route's call) finds the old name by its stored text
_j = jobs.read(j0)
_j["glossary"] = dict(_j.get("glossary") or {}, **{f"テ{ZW}スト": "Tesuto"})
jobs._write(j0, _j)
_r = jobs.edit_many(j0, None, what="names", names={"set": {f"テ{ZW}スト": "Test"}})
check(_r["glossary"].get(f"テ{ZW}スト") == "Test", "an old stored name is changed through the project's multi-page edit")
_r = jobs.edit_many(j0, None, what="names", names={"set": {f"テ{ZW}スト": None}})
check(f"テ{ZW}スト" not in _r["glossary"] and _r["names"]["off"] == [f"テ{ZW}スト"], "…and taken off there")
try:
    jobs.edit_many(j0, None, what="names", names={"set": {f"ス{ZW}ト": "Suto"}})
    check(False, "a new name with a zero width space is refused through the project")
except ValueError as e:
    check(str(e) == names.BAD_NAME, f"a new name with a zero width space is refused through the project ({e})")

jobs.shutdown()
fake.stop()
check.done()
