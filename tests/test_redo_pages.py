# SPDX-License-Identifier: AGPL-3.0-only
"""🈂 Re-translate / 🔎 Re-read of several pages in the core (Jobs.redo with a list): everything is checked before the first
page's files go, one run does all pages, each page gets its own history step, a hidden page stays as it is, a project the
queue takes up between two pages loses none of them, one page as before. A page with nothing to translate (no original text
on it) stays as it is when it is translated again, and words typed on a line without an original stay on every page.
Made-up pages, stand-in model and workers.
Usage: <python> tests/test_redo_pages.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

class NewWords(FakeLLM):
    """New words on every call: a page done again really changes (the same words leave no step and no new picture)."""
    n = 0

    def reply_for(self, body):
        d = json.loads(super().reply_for(body))
        with self.lock:
            self.n += 1
        for x in d.get("lines", ()):
            x["text"] += f" {self.n}"
        return json.dumps(d, ensure_ascii=False)


check = Check()
root = tmp_root("redo_pages_")
fake = NewWords().start()
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE"):
    os.environ.pop(k, None)


def until(jid, states=("done",), t=90):
    return wait_for(lambda: jobs.read(jid)["state"] in states and jobs.current != jid, t)


def cmds(jid, n):
    return [(x["cmd"], x["pages"]) for x in worker_log(jobs.path(jid))[n:]]


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def steps(jid, p):
    return [s["what"] for s in jobs.history(jid, p)["steps"]]


def tree(jid, pages):
    """Each page's stored files (time and size): what a redo must leave alone until it is taken."""
    out = {}
    for d in ("layout", "trans", "clean", "out"):
        for n in sorted(os.listdir(jobs.path(jid, d))):
            if n.split(".")[0].split("_")[0] in pages:
                st = os.stat(jobs.path(jid, d, n))
                out[d + "/" + n] = (st.st_mtime_ns, st.st_size)
    return out


P = [f"{i:03d}" for i in range(1, 7)]
M = jobs.create("Made-up pages", [], [(f"{i}.png", page_png()) for i in range(1, 7)], {"src": "en", "dst": "ja"})
check(until(M) and jobs.pages(M) == P, "a project of six pages")

# ---- one run for the list, a step for each page, the others untouched
for what, step in (("translate", "retranslate"), ("read", "reread")):
    n0, rest = nlog(M), tree(M, P[3:])
    jobs.redo(M, ["003", "001", "002"], what)
    check(until(M), f"{what}: three pages in one go: done")
    got = cmds(M, n0)
    read = [x for c, x in got if c == "detect"]
    check(all(steps(M, p)[-1] == step for p in P[:3]) and not jobs.read(M).get("redo") and tree(M, P[3:]) == rest,
          f"{what}: each page has its own step, the other pages are as they were ({[steps(M, p)[-1:] for p in P[:3]]})")
    check(read == ([["001", "002", "003"]] if what == "read" else []), f"{what}: read {'at once' if read else 'not again'} ({got})")

# ---- everything is checked first
for case, pages, needle in (("an unknown page last", ["001", "002", "099"], "no such page"), ("a page twice", ["001", "001"], "each once"),
                            ("no page", [], "a list of 1"), ("a number", ["001", 2], "page names"),
                            ("too many", ["001"] * (jobs_mod.MANY_PAGES + 1), "a list of 1")):
    was, n0 = tree(M, P), nlog(M)
    try:
        jobs.redo(M, pages, "translate")
        check(False, f"refused: {case}")
    except ValueError as e:
        check(needle in str(e) and tree(M, P) == was and nlog(M) == n0 and jobs.read(M)["state"] == "done",
              f"refused, no file gone: {case} ({str(e)[:70]})")
try:
    jobs.redo(M, ["001"], "nope")
    check(False, "an unknown kind of redo is refused")
except ValueError:
    check(True, "an unknown kind of redo is refused")

# ---- a hidden page
jobs.set_hidden(M, "005", True)
was = tree(M, ["005"])
jobs.redo(M, ["004", "005"], "read")
check(until(M) and steps(M, "004")[-1] == "reread" and tree(M, ["005"]) == was, "a hidden page of the list stays as it is")
try:
    jobs.redo(M, ["005"], "read")
    check(False, "hidden pages alone are refused")
except ValueError as e:
    check("hidden" in str(e) and tree(M, ["005"]) == was, "hidden pages alone are refused")
for what in ("read", "translate"):
    n0, had = nlog(M), steps(M, "005")
    try:
        jobs.redo(M, "005", what)
        said = "taken"
        until(M)
    except ValueError as e:
        said = str(e)
    check("hidden" in said and tree(M, ["005"]) == was and steps(M, "005") == had and nlog(M) == n0
          and not jobs.read(M).get("redo") and jobs.read(M)["state"] == "done",
          f"one hidden page by its name, {what}: refused, every file of it in its place ({said})")
jobs.set_hidden(M, "005", False)
check(tree(M, ["005"]) == was and jobs.read(M)["state"] == "done", "... shown again it is the finished page it was")
jobs.set_hidden(M, "005", True)

# ---- the queue takes the project up between two pages: its run waits for the request, no page is refused
orig, seen = jobs._redo, []


def slow(jid, page, what, h, start=True):
    orig(jid, page, what, h, start=start)
    seen.append(page)
    if len(seen) == 1:
        jobs.resume(jid)                                            # (as if it had waited in the queue already)
        seen.append(wait_for(lambda: jobs.current == jid, 20))     # the loop has it now, and waits


jobs._redo = slow
try:
    jobs.redo(M, P[:3], "translate")
finally:
    jobs._redo = orig
check(seen == ["001", True, "002", "003"] and until(M) and not jobs.read(M).get("redo")
      and all(steps(M, p)[-1] == "retranslate" and os.path.isfile(jobs.path(M, "out", p + ".png")) for p in P[:3]),
      f"taken up between two pages: all three are redone ({seen})")

# ---- a page that fails ends the run, ▶ Continue goes on with what is missing
os.environ["FAKE_WORKER_FAIL_PAGE"] = "detect:002"
jobs.redo(M, P[:3], "read")
check(until(M, ("failed",)), "a page that cannot be read: the project says so")
os.environ.pop("FAKE_WORKER_FAIL_PAGE")
jobs.resume(M)
check(until(M) and all(steps(M, p)[-1] == "reread" for p in P[:3]) and not jobs.read(M).get("redo"), "... ▶ Continue finishes all three")

# ---- one page as before
n0 = nlog(M)
jobs.redo(M, "006", "translate")
check(until(M) and steps(M, "006")[-1] == "retranslate" and all(x in (["006"], []) for _c, x in cmds(M, n0)), "one page, by its name: as before")

# ---- nothing to translate: a lettered page without a line that has an original text
def lines(jid, p):
    with open(jobs.path(jid, "trans", p + ".json"), encoding="utf-8") as f:
        return {k: e.get("tr") for k, e in json.load(f)["units"].items()}


def originals(jid, p, texts):
    """The page's originals as the reader can leave them: {line: text} ("" = nothing read there); None = no text box."""
    path = jobs.path(jid, "layout", p + ".json")
    with open(path, encoding="utf-8") as f:
        lay = json.load(f)
    if texts is None:
        lay["units"] = []
    for u in lay["units"]:
        u["src"] = texts.get(str(u["id"]), u["src"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(lay, f, ensure_ascii=False)


def refused_redo(pages, what="translate"):
    """-> what the redo says when it is refused ("" = taken)."""
    try:
        jobs.redo(E, pages, what)
    except ValueError as e:
        return str(e)
    until(E)
    return ""


E = jobs.create("Made-up pages with little text", [], [(f"{i}.png", page_png()) for i in range(1, 7)], {"src": "en", "dst": "ja"})
check(until(E) and len(lines(E, "001")) == 3, "a project of six pages, three lines each")
LAST = ["001", "002", "003", "004", "005", "006"]
originals(E, "001", None)                                      # no text box at all
originals(E, "002", {"1": "", "2": "ic", "3": ""})             # nothing read, a stray letter of the drawing
originals(E, "003", {"1": "", "2": "ic"})                      # ... and one line with an original
jobs.edit(E, "002", [{"id": 1, "tr": "typed one"}, {"id": 2, "tr": "typed two", "keep": False}])
jobs.edit(E, "003", [{"id": 1, "tr": "typed one"}, {"id": 2, "tr": "typed two", "keep": False}])
jobs.edit(E, "004", [{"id": k, "keep": True} for k in (1, 2, 3)])
until(E)
strays = {q["name"]: [u["id"] for u in q["units"] if u.get("stray")] for q in jobs.detail(E)["pages"]}
check(strays == {"001": [], "002": [2], "003": [2], "004": [], "005": [], "006": []}, f"the detail marks the stray letters, no other line ({strays})")
for pages, name in ((["001"], "no text box at all"), ("001", "... by its name"), (["002"], "typed words alone"), ("002", "... by its name"),
                    (["001", "002"], "both")):
    was, had, n0, q0 = tree(E, LAST), [steps(E, p) for p in LAST], nlog(E), len(fake.requests)
    said = refused_redo(pages)
    check("nothing to translate" in said and tree(E, LAST) == was and [steps(E, p) for p in LAST] == had and nlog(E) == n0
          and len(fake.requests) == q0 and jobs.read(E)["state"] == "done" and not jobs.read(E).get("redo"),
          f"{name}: refused, every file in its place, no model asked ({said!r})")
was, had, before = tree(E, ["001", "002", "005", "006"]), [steps(E, p) for p in ("001", "002")], lines(E, "003")
jobs.redo(E, ["001", "002", "003"], "translate")
check(until(E) and tree(E, ["001", "002", "005", "006"]) == was and [steps(E, p) for p in ("001", "002")] == had and steps(E, "003")[-1] == "retranslate",
      "in a list with another page: the other is translated, they stay as they are")
got = lines(E, "003")
check((got.get("1"), got.get("2")) == ("typed one", "typed two") and got.get("3") not in ("", None, before["3"]),
      f"... and on that page the typed words stay, the line with an original is new ({got})")
jobs.history_step(E, "003", "undo")
check(until(E) and lines(E, "003") == before, "... one Undo brings the page back as it was")
before = lines(E, "004")
check(refused_redo("004") == "" and steps(E, "004")[-1] == "retranslate" and set(lines(E, "004").values()).isdisjoint(before.values()),
      "a page whose lines are all kept as drawn has originals: translated")
for d, x in (("layout", ".json"), ("trans", ".json"), ("clean", ".png")):   # (a page left out of its run has its picture alone)
    os.remove(jobs.path(E, d, "005" + x))
check(refused_redo("005") == "" and len(lines(E, "005")) == 3 and all(lines(E, "005").values()), "a page nobody read yet: read and translated")
os.remove(jobs.path(E, "out", "001.png"))
check(refused_redo("001") == "" and os.path.isfile(jobs.path(E, "out", "001.png")), "a page without a text box and without its finished picture: goes, the picture is made")
check("nothing to translate" in refused_redo("001"), "... then it is refused again")
check(refused_redo("001", "read") == "" and len(lines(E, "001")) == 3 and all(lines(E, "001").values()),
      "a page without a text box, read again: goes, its text is found")

# ---- one line translated again: a line without an original text, or with a stray letter alone, is not marked for it
AGAIN = lambda *ids: [{"id": k, "retranslate": True, "hint": "shorter"} for k in ids]   # noqa: E731
pend = lambda p: [u["id"] for q in jobs.detail(E)["pages"] if q["name"] == p for u in q["units"] if u.get("pending")]   # noqa: E731
for name, go in (("an edit of the page", lambda: jobs.edit(E, "002", AGAIN(1, 2))),
                 ("an edit of several pages", lambda: jobs.edit_many(E, [{"page": "002", "units": AGAIN(1, 2)}], what="edit"))):
    was, had, q0 = lines(E, "002"), steps(E, "002"), len(fake.requests)
    r = go()
    check(until(E) and r["queued"] == 0 and not r.get("pages") and lines(E, "002") == was and steps(E, "002") == had and pend("002") == [] and len(fake.requests) == q0,
          f"{name}, both lines to translate again: not marked, no model asked, the words stay ({r})")
before, q0 = lines(E, "003"), len(fake.requests)
r = jobs.edit(E, "003", AGAIN(1, 2, 3))
check(r["queued"] == 1 and pend("003") == [3], f"beside a line with an original: that one alone is marked ({r}, {pend('003')})")
check(until(E) and [lines(E, "003")[k] for k in "12"] == [before[k] for k in "12"] and lines(E, "003")["3"] != before["3"] and len(fake.requests) == q0 + 1,
      f"... and translated, the typed words stay ({lines(E, '003')})")
jobs.edit(E, "003", [{"id": 3, "keep": False}])
until(E)
jobs.marks.apply(E, [{"op": "set", "page": "003", "line": k, "note": "shorter"} for k in (1, 2, 3)])
r = jobs.marks_redo(E)
marks = lambda: {k: (m["state"], m.get("code")) for k, m in jobs.marks.get(E)["pages"]["003"]["lines"].items()}   # noqa: E731
check(r == {"queued": 1, "answered": 2, "skipped": []} and marks()["1"] == marks()["2"] == ("answered", "no_source"),
      f"three marked lines redone: the two are answered at once, there is nothing to translate ({r}, {marks()})")
check(until(E) and marks()["3"][0] == "done" and [lines(E, "003")[k] for k in "12"] == [before[k] for k in "12"], f"... the third is done ({marks()})")
before = lines(E, "002")
r = jobs.edit(E, "002", [{"id": 1, "src": "HELLO THERE", "retranslate": True}])
check(r["queued"] == 1 and until(E) and lines(E, "002")["1"] not in ("", None, before["1"]) and lines(E, "002")["2"] == before["2"],
      f"an original text typed for one: translated, the other stays ({lines(E, '002')})")

jobs.shutdown()
fake.stop()
check.done()
