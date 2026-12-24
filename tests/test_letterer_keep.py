# SPDX-License-Identifier: AGPL-3.0-only
"""⚡ The lettering next to the translation with ONE worker for the whole translation (jobs._Letterer keep mode, a card
that is not exclusive: hosted) and the worker's stdin mode (`typeset <project> -`, worker/typeset.serve). An exclusive
card keeps a worker per run. A page the kept worker fails on, a kept worker that ends early, the project's normal size
kept per worker process (typeset.project_norm). With the stand-ins (tests/fake_worker, tests/fake_llm): no model, no GPU.
Usage: <python> tests/test_letterer_keep.py"""
import contextlib
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
fake = FakeLLM().start()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_FAIL_PAGE", "FAKE_WORKER_FAIL_ONCE", "FAKE_WORKER_HOLD",
          "FAKE_WORKER_SERVE_FAIL", "FAKE_WORKER_DIE_PAGE"):
    os.environ.pop(k, None)


def make(name, exclusive):
    root = tmp_root("letterer_keep_" + name + "_")
    cfg = make_cfg(root, fake.url, gpu={"exclusive": exclusive})
    events, logs = [], []
    gate = Gate(cfg)
    jobs = Jobs(cfg, Llm(cfg, gate, lambda e, d: None), gate, lambda e, d: events.append((e, d)))
    jobs.poll = 0.1
    jobs.log = lambda s: logs.append(s)
    return jobs, events, logs


def pages_of(n):
    return [(f"{i:02d}.png", page_png(label=str(i))) for i in range(1, n + 1)]


def run(jobs, name, n=6):
    jid = jobs.create(name, [], pages_of(n), {"src": "ja", "dst": "ko"})
    ok = wait_for(lambda: jobs.read(jid)["state"] in ("done", "error"), 60)
    return jid, ok and jobs.read(jid)["state"] == "done"


def typeset_calls(jobs, jid):
    return [l["pages"] for l in worker_log(jobs.path(jid)) if l.get("cmd") == "typeset"]


def served(jobs, jid):
    return [l["page"] for l in worker_log(jobs.path(jid)) if l.get("cmd") == "typeset-"]


def all_out(jobs, jid):
    return all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in jobs.pages(jid))


# ---- an exclusive card (the local app's 12 GB card): a worker per run, as before
jx, _ev, _lg = make("excl", True)
check(jx.gate.exclusive is True, "(the test card is exclusive)")
ja, ok = run(jx, "excl")
calls = typeset_calls(jx, ja)
check(ok and all_out(jx, ja), "exclusive card: the project is done, every page lettered")
check(calls and ["-"] not in calls and not served(jx, ja), f"…by workers per run, page names on the command line ({calls})")

# ---- a card that is not exclusive (hosted): ONE worker for the whole translation, pages on its stdin
jk, evk, lgk = make("keep", False)
check(jk.gate.exclusive is False, "(the test card is not exclusive)")
jb, ok = run(jk, "keep")
names = jk.pages(jb)
calls = typeset_calls(jk, jb)
check(ok and all_out(jk, jb), "not exclusive: the project is done, every page lettered")
check(calls == [["-"]], f"one lettering worker in all, started with '-' (stdin), no other lettering run ({calls})")
check(sorted(served(jk, jb)) == names and len(served(jk, jb)) == len(names),
      f"it lettered every page once ({served(jk, jb)})")
lettered = [d.get("lettered") for e, d in evk if e == "project" and d.get("id") == jb and d.get("lettered")]
check(sorted(lettered) == names, f"each lettered page is told while translating ({lettered})")
check(not any("failed" in s for s in lgk), "no failure logged")
fit = json.load(open(jk.path(jb, "out", names[0] + "_fit.json"), encoding="utf-8"))
check(isinstance(fit, dict) and fit, "the lettering record is written as always")

# ---- the kept worker fails on one page: it goes on; the 🔤 stage after the translation letters that page
os.environ["FAKE_WORKER_SERVE_FAIL"] = "typeset:003"
jc, ok = run(jk, "fail1")
os.environ.pop("FAKE_WORKER_SERVE_FAIL")
calls = typeset_calls(jk, jc)
check(ok and all_out(jk, jc), "a page failing in the kept worker: the project is done, every page lettered")
check(calls[0] == ["-"] and ["003"] in calls[1:], f"…that page lettered after the translation in a run of its own ({calls})")
check(set(served(jk, jc)) == set(jk.pages(jc)), "the kept worker went on with the pages after it")
line = [s for s in lgk if "page 003" in s and "failed" in s]
check(line and "RuntimeError" in line[0] and jc in line[0], f"one log line: project id, page, the fault's kind ({line[:1]})")

# ---- the kept worker ends early (a crash at a page): the pages after it are lettered all the same
os.environ["FAKE_WORKER_DIE_PAGE"] = "typeset:003"
os.environ["FAKE_WORKER_DELAY"] = "0.15"   # (pages come while it runs, so some are handed over after its end)
jd, ok = run(jk, "die")
os.environ.pop("FAKE_WORKER_DIE_PAGE")
os.environ["FAKE_WORKER_DELAY"] = "0"
calls = typeset_calls(jk, jd)
check(ok and all_out(jk, jd), f"the kept worker crashing: the project is done, every page lettered ({calls})")
later = sorted(p for c in calls[1:] for p in c)
check(calls[0] == ["-"] and "003" in later, "…the page it died on (and any after it) lettered by later runs")
check(all(c != ["-"] for c in calls[1:]), "no second kept worker for the same translation (later pages: runs of their own)")

# ---- a 1-page project, and a project with nothing to translate again (a second run of a done project)
je, ok = run(jk, "single", n=1)
check(ok and all_out(jk, je) and typeset_calls(jk, je) == [["-"]] and served(jk, je) == ["001"], "1 page: one kept worker")

# ---- worker/typeset.serve: one page at a time from the stream; a failing page is said and the next one goes on
from transapp.worker import typeset as ts  # noqa: E402

seen = []


def stub(job, names):
    seen.append(list(names))
    if names == ["002"]:
        raise ValueError("a line of the page must not be quoted")


real = ts.typeset
ts.typeset = stub
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        ts.serve("/nowhere", io.StringIO("001\n\n  \n002\n003\n"))
finally:
    ts.typeset = real
evs = [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]
check(seen == [["001"], ["002"], ["003"]], f"serve: each name alone, in order, blank lines skipped ({seen})")
check({"failed": "002", "why": "ValueError"} in evs, f"serve: the failing page said with its kind only ({evs})")
check([e["lettered"] for e in evs if "lettered" in e] == ["001", "003"],
      f"serve: each page lettered is said after it (gpu.letter_workers side by side waits for it), not a failed one ({evs})")
check(not any("quoted" in json.dumps(e) for e in evs), "serve: the fault's message is not passed on")
check(evs[-1] == {"served": "typeset", "pages": 2}, f"serve: the end line counts the pages lettered ({evs[-1]})")

# ---- the worker's command line: `typeset <dir> -` is the stdin mode, not a page called "-" (and not every page)
from transapp.worker import __main__ as wm  # noqa: E402

seen.clear()
ts.typeset = stub
old_in = sys.stdin
sys.stdin = io.StringIO("004\n")
try:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = wm.main(["typeset", tmp_root("letterer_keep_main_"), "-"])
finally:
    sys.stdin = old_in
    ts.typeset = real
check(rc == 0 and seen == [["004"]], f"worker main: '-' reads the names from stdin ({rc}, {seen})")

# ---- typeset.project_norm: kept per process while no layout file changes, read again when one does
root = tmp_root("letterer_keep_norm_")
os.makedirs(os.path.join(root, "layout"))


def lay(n, size):
    blocks, units = [], []
    for i in range(1, n + 1):
        blocks.append({"id": i, "bbox": [0, 0, size * 4, size], "src": "テストです"})
        units.append({"id": i, "blocks": [i], "bubble": 0, "kind": "text"})
    return {"src": "ja", "blocks": blocks, "units": units}


with open(os.path.join(root, "layout", "001.json"), "w", encoding="utf-8") as f:
    json.dump(lay(6, 40), f)
n1 = ts.project_norm(root, "ja")
reads = []
orig = ts._project_norm
ts._project_norm = lambda ldir, lang: reads.append(ldir) or orig(ldir, lang)
try:
    n2 = ts.project_norm(root, "ja")
    check(n1 is not None and n2 == n1 and reads == [], f"project_norm: the same answer, the layouts not read again ({n1})")
    time.sleep(0.01)
    with open(os.path.join(root, "layout", "002.json"), "w", encoding="utf-8") as f:
        json.dump(lay(6, 80), f)
    n3 = ts.project_norm(root, "ja")
    check(len(reads) == 1 and n3 is not None and n3 > n1, f"…a new layout file: read again, a new answer ({n1} -> {n3})")
    with open(os.path.join(root, "layout", "002.json"), "w", encoding="utf-8") as f:
        json.dump(lay(6, 20), f)
    os.utime(os.path.join(root, "layout", "002.json"), ns=(time.time_ns() + 5_000_000_000,) * 2)
    n4 = ts.project_norm(root, "ja")
    check(len(reads) == 2 and n4 < n3, f"…a layout file rewritten: read again ({n3} -> {n4})")
finally:
    ts._project_norm = orig

jx.shutdown()
jk.shutdown()
fake.stop()
check.done()
