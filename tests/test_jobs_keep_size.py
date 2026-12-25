# SPDX-License-Identifier: AGPL-3.0-only
"""Which pages and lines the letterer is told after an edit (TRANSAPP_KEEP_SIZES, typeset.kept_sizes: a page's other lines keep
their letter size), with the stand-ins: a first lettering names none; 💾 Apply, an edit of several pages (inside the call and
by the run), a line and a page translated again. Made-up pages and lines only. Usage: <python> tests/test_jobs_keep_size.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

os.environ["FAKE_WORKER_KEEP"] = "1"   # (the stand-in worker notes what it is told)
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD", "TRANSAPP_KEEP_SIZES"):
    os.environ.pop(k, None)
check = Check()
fake = FakeLLM().start()
cfg = make_cfg(tmp_root("jobs_keep_"), fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
jobs.poll = 0.1
PNG = page_png()


def until(jid, states, t=90):
    return wait_for(lambda: jobs.read(jid)["state"] in states and jobs.current != jid, t)


def nlog(jid):
    return len(worker_log(jobs.path(jid)))


def one(page, *units):
    return {"page": page, "units": [dict(zip(("id", "tr"), u)) for u in units]}


def told(jid, n):
    """What the last lettering since log line n was told."""
    x = [x for x in worker_log(jobs.path(jid))[n:] if x["cmd"] == "typeset" and "keep" in x]
    return json.loads(x[-1]["keep"] or "{}") if x else None


kj = jobs.create("Made-up sizes", [], [(f"{i:02d}.png", PNG) for i in range(1, 15)], {"src": "ja", "dst": "en"})
check(until(kj, ("done",)), "a project of 14 pages done")
check(all(json.loads(x.get("keep") or "{}") == {} for x in worker_log(jobs.path(kj))), "a first lettering names no page")
n = nlog(kj)
with open(jobs.path(kj, "trans", "001.json"), encoding="utf-8") as f:
    T2 = json.load(f)["units"]["2"]["tr"]
jobs.edit(kj, "001", [{"id": 1, "tr": "Other words"}, {"id": 2, "tr": T2}])
check(told(kj, n) == {"001": ["1"]}, f"💾 Apply: the page and the one line that says something else ({told(kj, n)})")
n = nlog(kj)
jobs.edit(kj, "001", [{"id": 2, "scale": 1.3}])
check(told(kj, n) == {"001": ["2"]}, f"… another letter size ({told(kj, n)})")
n = nlog(kj)
jobs.edit(kj, "001", [{"id": 1, "tr": "Once more"}], panels=[[0, 0, 40, 40]])
check(told(kj, n) == {"001": None}, f"… the page's panel frames changed: no line is said to be unchanged ({told(kj, n)})")
n = nlog(kj)
jobs.edit_many(kj, [one("002", (1, "Two")), one("003", (1, "Three"), (2, "And three"))])
check(told(kj, n) == {"002": ["1"], "003": ["1", "2"]}, f"two pages in one call: each with its lines ({told(kj, n)})")
n = nlog(kj)
jobs.edit_many(kj, [one(p, (1, f"Page {p}")) for p in jobs.pages(kj)[:13]])
check(wait_for(lambda: told(kj, n) is not None, 60) and until(kj, ("done",))
      and told(kj, n) == {p: None for p in jobs.pages(kj)[:13]}, f"13 pages, lettered by the run: named ({told(kj, n)})")
n = nlog(kj)
jobs.edit(kj, "014", [{"id": 1, "retranslate": True}])
check(wait_for(lambda: told(kj, n) is not None, 60) and until(kj, ("done",)) and told(kj, n) == {"014": None},
      f"one line translated again: its page is named ({told(kj, n)})")
n = nlog(kj)
jobs.redo(kj, "014", "translate")
check(wait_for(lambda: told(kj, n) is not None, 60) and until(kj, ("done",)) and told(kj, n) == {},
      f"a page translated again as a whole: a first lettering ({told(kj, n)})")
jobs.shutdown()
fake.stop()
check.done()
