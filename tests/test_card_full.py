# SPDX-License-Identifier: AGPL-3.0-only
"""The graphics card is full because another program holds some of it, on a person's own computer; no GPU, no model.

The translator model then finds no room while it loads. It is tried again after a little while, twice at most; then the
project fails with a sentence that says what it was, and nothing of it is lost. A page is named as the cause only when
it is the cause.

  1. projects on a made-up 1000 MiB card (tests/fake_card.py), on which "another program" holds 300: for a moment, for
     good, stopped while it waits; the online service (gpu.exclusive = false) behaves as it always did;
  2. the signs' planning behind a finished project (signs_later.py) waits the same way;
  3. a page worker's out-of-memory text: whose fault it was.
Usage: <python> tests/test_card_full.py"""
import hashlib
import os
import stat
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests import fake_card  # noqa: E402
from tests.fake_llm import Check, make_cfg, page_png, tmp_root, wait_for, free_port, REPO  # noqa: E402
from transapp import gpu, signs_later  # noqa: E402
from transapp import jobs as jobs_mod  # noqa: E402
from transapp import llm as llm_mod  # noqa: E402
from transapp.gpu import Gate  # noqa: E402

check = Check()
PAGE_SENTENCE = "a page was too large for the graphics card's memory"
ENV = {"FAKE_CARD_MB": "1000", "FAKE_CARD_LOAD_MB": "900", "FAKE_CARD_MODEL_MB": "700", "FAKE_CARD_SIDE_MB": "50",
       "FAKE_CARD_SIDE_S": "0", "FAKE_CARD_LOAD": "0.3", "FAKE_CARD_WAIT_SIDE": "0", "FAKE_CARD_EMPTY": ""}
check(len(jobs_mod.CARD_FULL_WAITS) == 2 and 10 <= sum(jobs_mod.CARD_FULL_WAITS) <= 120, "two more tries, after a little while each")
jobs_mod.CARD_FULL_WAITS = (0.5, 0.7)
told = []   # every state a project said: (state, note)


def setup(name, exclusive=True, **env):
    r = tmp_root("cardfull_" + name + "_")
    card = os.path.join(r, "card")
    os.makedirs(card)
    os.environ.update({**ENV, **env, "FAKE_CARD": card})
    bin_, model = os.path.join(r, "llama-server-stand-in"), os.path.join(r, "model.gguf")
    with open(bin_, "w") as f:
        f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(REPO, "tests", "fake_card.py")}" server "$@"\n')
    os.chmod(bin_, os.stat(bin_).st_mode | stat.S_IXUSR)
    open(model, "w").close()
    cfg = make_cfg(r, f"http://127.0.0.1:{free_port()}",
                   llm={"mode": "managed", "server_bin": bin_, "model_file": model, "mmproj_file": model, "args": [],
                        "idle_seconds": 0},
                   paths={"worker_module": "tests.fake_card"}, gpu={"exclusive": exclusive, "lock_file": ""})
    gate = Gate(cfg)
    model_ = llm_mod.Llm(cfg, gate)
    told.clear()
    jobs = jobs_mod.Jobs(cfg, model_, gate, notify=lambda ev, d: ev == "project" and told.append((d.get("state"), d.get("note"))))
    jobs.poll = 0.1
    return jobs, model_, card


def loads(card):
    """How each load of the model ended, in order."""
    return [e["ev"] for e in fake_card.read_events(card) if e["who"] == "llm" and e["ev"] in ("loaded", "oom")]


def ended(jobs, jid, n=60):
    wait_for(lambda: jobs.current is None and not jobs.queue and jobs.read(jid)["state"] not in jobs_mod.STATES_ACTIVE, n, 0.05)
    return jobs.read(jid)


def start(jobs):
    return jobs.create("full", [], [(f"{i}.png", page_png(label=f"p{i}")) for i in (1, 2, 3)], {"src": "ja", "dst": "en"})


def files(jobs, jid, *kinds):
    """{file: its sum} of the project's folders."""
    out = {}
    for k in kinds:
        d = jobs.path(jid, k)
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, n), "rb") as f:
                out[k + "/" + n] = hashlib.sha256(f.read()).hexdigest()
    return out


WAITING = ("waiting", "waiting: " + gpu.SIDE_WHY)

# ---------------------------------------------------------------- 1a. another program has the memory for a moment
jobs, model_, card = setup("moment")
fake_card.hold(card, "other", 300)
threading.Thread(target=lambda: wait_for(lambda: loads(card), 60, 0.02) and fake_card.drop(card, "other"), daemon=True).start()
jid = start(jobs)
job = ended(jobs, jid)
check(job["state"] == "done" and not job.get("error"), f"the project is done ({job['state']}: {job.get('error')})")
check(loads(card) == ["oom", "loaded"], f"the model was tried once more ({loads(card)})")
check(WAITING in told, "meanwhile the project said that the graphics card is in use")
check(jobs._full == {}, "a load that went well ends the count")

# ---------------------------------------------------------------- 1b. … for good: two more tries, then the true sentence; nothing is lost
jobs.edit(jid, "001", [{"id": 1, "tr": "MY OWN WORDS"}])
jobs.edit(jid, "002", [{"id": 1, "tr": "MY WORDS ON PAGE TWO"}])
wait_for(lambda: not jobs.page_work, 20, 0.05)
model_.stop()
fake_card.hold(card, "other", 300)
before, mine = len(loads(card)), files(jobs, jid, "src", "layout", "clean")
words, two = files(jobs, jid, "trans")["trans/001.json"], jobs_mod._read(jobs.path(jid, "trans", "002.json"))["units"]
told.clear()
t0 = time.time()
jobs.redo(jid, "002", "translate")
job = ended(jobs, jid)
check(loads(card)[before:] == ["oom"] * 3, f"one load and two more tries, no more ({loads(card)[before:]})")
check(time.time() - t0 >= sum(jobs_mod.CARD_FULL_WAITS), "a little while before each of them")
check(job["state"] == "failed" and job["error"] == llm_mod.CARD_FULL, f"then the project says what it was ({job['state']}: {job.get('error')})")
check("page" not in llm_mod.CARD_FULL and "CUDA" not in job["error"] and "MiB" not in job["error"], "no page is blamed, no technical line is shown")
check(jobs.gate.holder is None and not model_.loading, "the graphics card is free for others again")
check(files(jobs, jid, "src", "layout", "clean") == mine and files(jobs, jid, "trans").get("trans/001.json") == words,
      "nothing is lost: pages, readings, erased pictures and the person's own words are as they were")
jobs.history_step(jid, "002", "undo")
check(jobs_mod._read(jobs.path(jid, "trans", "002.json"))["units"] == two and two["1"]["tr"] == "MY WORDS ON PAGE TWO" and os.path.isfile(jobs.path(jid, "out", "002.png")),
      "Undo gives the page back that was to be translated again, its words and its picture")
jobs.redo(jid, "002", "translate")
job = ended(jobs, jid)
check(job["state"] == "failed" and job["error"] == llm_mod.CARD_FULL, f"asked again while the card is full: the same ({job['state']})")
fake_card.drop(card, "other")
jobs.resume(jid)
job = ended(jobs, jid)
tr = jobs_mod._read(jobs.path(jid, "trans", "001.json"))["units"]["1"]["tr"]
check(job["state"] == "done" and not job.get("error") and os.path.isfile(jobs.path(jid, "out", "002.png")) and tr == "MY OWN WORDS",
      f"the other program closed, Continue: done, the own words still there ({job['state']}, {tr!r})")

# ---------------------------------------------------------------- 1c. a new project whose first load fails goes on without reading a page again
model_.stop()
fake_card.hold(card, "other", 300)
new = start(jobs)
job = ended(jobs, new)
read = files(jobs, new, "src", "layout")
check(job["state"] == "failed" and job["error"] == llm_mod.CARD_FULL and len([f for f in read if f.startswith("layout/00")]) >= 3,
      f"a new project fails the same way, its pages are read and kept ({job['state']}, {len(read)} files)")
before = len(loads(card))   # (and the run that goes on has its own two tries: the card is full for one more moment)
threading.Thread(target=lambda: wait_for(lambda: len(loads(card)) > before, 60, 0.02) and fake_card.drop(card, "other"), daemon=True).start()
jobs.resume(new)
job = ended(jobs, new)
check(loads(card)[before:] == ["oom", "loaded"], f"the run that goes on has its own tries ({loads(card)[before:]})")
with open(jobs.path(new, "fake_worker.log"), encoding="utf-8") as f:
    n = f.read().count('"cmd": "detect"')
check(job["state"] == "done" and n == 1, f"Continue: done, no page was read twice ({job['state']}, {n} reading)")

# ---------------------------------------------------------------- 1d. a Stop ends the wait at once
model_.stop()
fake_card.hold(card, "other", 300)
jobs_mod.CARD_FULL_WAITS = (30, 30)
before = len(loads(card))
told.clear()
jobs.redo(jid, "002", "translate")
check(wait_for(lambda: WAITING in told, 30, 0.02), "the project waits")
t0 = time.time()
jobs.stop(jid)
job = ended(jobs, jid)
check(job["state"] == "stopped" and time.time() - t0 < 5 and len(loads(card)) == before + 1,
      f"Stop ends the wait at once, no further load ({job['state']}, {time.time() - t0:.1f} s)")
jobs_mod.CARD_FULL_WAITS = (0.5, 0.7)

# ---------------------------------------------------------------- 1e. the count: the run's own, and no new wait at every request after it is used up
jobs.current = "run"
got = [jobs._full_again("run") for _ in range(4)]
check(got == [0.5, 0.7, None, None], f"in a run: two waits, then none ({got})")
jobs._when_card_free("run", lambda: 1)
check(jobs._full_again("run") == 0.5, "a request that went through: a later moment has its own two")
jobs.current = None
jobs._full.clear()
got = [jobs._full_again("box") for _ in range(4)]
check(got == [0.5, 0.7, None, 0.5], f"a request outside a run: the next one has its own tries ({got})")
jobs._full.clear()

# ---------------------------------------------------------------- 1f. a load that ended for another reason is not tried again
for log, full in (("E alloc: cudaMalloc failed: out of memory\nE load: failed to allocate CUDA0 buffer\n", True),
                  ("W host: failed to allocate 64.00 MiB of pinned memory: out of memory\nE error loading model: no such file\n", False),
                  ("E error loading model: no such file\n", False)):
    with open(model_.log_path, "w", encoding="utf-8") as f:
        f.write(log)
    check(model_._card_was_full() is full, f"the log {log.splitlines()[-1]!r}: {'the card was full' if full else 'another reason'}")
was = llm_mod.Llm._card_was_full
llm_mod.Llm._card_was_full = lambda self: False
before = len(loads(card))
try:
    jobs._model_up(jid)
    check(False, "a load that ended for another reason fails")
except RuntimeError as e:
    check(str(e).startswith("the translator model stopped while loading: ") and not isinstance(e, llm_mod.CardFull) and len(loads(card)) == before + 1,
          "another reason: said as before, after one load")
finally:
    llm_mod.Llm._card_was_full = was

# ---------------------------------------------------------------- 2. the signs' planning behind a finished project
later = signs_later.SignsLater(jobs)
view = signs_later._View(later)
asked = []


def answer(fulls):
    def complete(*_a, **_k):
        asked.append(time.time())
        if len(asked) <= fulls:
            raise llm_mod.CardFull(llm_mod.CARD_FULL)
        return "words"
    return complete


real = (model_.complete, jobs._load_wait)
jobs._load_wait = lambda: None
model_.complete = answer(2)
got = view.chat(jid, [])
check(got == "words" and len(asked) == 3 and asked[1] - asked[0] >= 0.5 and asked[2] - asked[1] >= 0.7 and not jobs._full and later.wait == "",
      f"two full moments: it waits and goes on ({got!r}, {len(asked)} tries)")
asked.clear()
model_.complete = answer(9)
try:
    view.chat(jid, [])
    check(False, "a card that stays full ends the planning")
except llm_mod.CardFull as e:
    check(len(asked) == 3 and jobs_mod._plain_error(e) == llm_mod.CARD_FULL and later.wait == gpu.SIDE_WHY, f"it stays full: three tries, then the sentence ({len(asked)})")
asked.clear()
jobs_mod.CARD_FULL_WAITS = (30, 30)
threading.Thread(target=lambda: wait_for(lambda: asked, 10, 0.02) and setattr(later, "off", True), daemon=True).start()
t0 = time.time()
try:
    view.chat(jid, [])
    check(False, "called off: it ends")
except signs_later.Gone:
    check(time.time() - t0 < 5 and len(asked) == 1, "called off: the wait ends at once")
jobs_mod.CARD_FULL_WAITS = (0.5, 0.7)
model_.complete, jobs._load_wait = real
jobs._full.clear()

# ---------------------------------------------------------------- 3. a page worker's out-of-memory text: whose fault it was
NEW = ("OutOfMemoryError: CUDA out of memory. Tried to allocate {ask}. GPU 0 has a total capacity of 11.63 GiB of which 40.00 MiB is free. "
       "{other}Including non-PyTorch memory, this process has {own} memory in use. Of the allocated memory 1.00 GiB is allocated by PyTorch, "
       "and 90.00 MiB is reserved by PyTorch but unallocated.")
OLD = "RuntimeError: CUDA out of memory. Tried to allocate {ask} (GPU 0; 11.63 GiB total capacity; 1.00 GiB already allocated; 40.00 MiB free; {own} reserved in total by PyTorch)"
# (Windows' driver has no number for one program: NVML answers -1, which PyTorch writes as 2 ** 34 GiB)
WIN = ("OutOfMemoryError: CUDA out of memory. Tried to allocate {ask}. GPU 0 has a total capacity of 11.63 GiB of which 40.00 MiB is free. "
       "{other}Of the allocated memory {own} is allocated by PyTorch, and 90.00 MiB is reserved by PyTorch but unallocated.")
NO = "Process 7 has 17179869184.00 GiB memory in use. Including non-PyTorch memory, this process has 17179869184.00 GiB memory in use. "
TEXTS = (
    ("Windows, another program holds 9 GiB", WIN.format(ask="512.00 MiB", own="1.50 GiB", other=NO), False),
    ("Windows, a big page", WIN.format(ask="4.00 GiB", own="9.00 GiB", other=NO), True),
    ("no program's number at all, a big page", WIN.format(ask="4.00 GiB", own="9.00 GiB", other=""), True),
    ("another program holds 9 GiB", NEW.format(ask="512.00 MiB", own="2.10 GiB", other="Process 7 has 9.00 GiB memory in use. "), False),
    ("the page needs 4 GiB more than there is", NEW.format(ask="6.00 GiB", own="9.60 GiB", other=""), True),
    ("just more than the card", NEW.format(ask="1.64 GiB", own="10.00 GiB", other=""), True),
    ("just as much as the card", NEW.format(ask="1.63 GiB", own="10.00 GiB", other=""), False),
    ("one request above the whole card", NEW.format(ask="36.00 GiB", own="612.00 MiB", other="Process 7 has 9.00 GiB memory in use. "), True),
    ("the older form, little of its own", OLD.format(ask="512.00 MiB", own="2.00 GiB"), False),
    ("the older form, a big page", OLD.format(ask="4.00 GiB", own="9.00 GiB"), True),
    ("a text without numbers", "torch.OutOfMemoryError: out of memory at device cuda:0", False),
    ("a model server's load in a worker", "the full text-finder build stopped while loading: alloc_buffer: allocating 1139.46 MiB on device 0: cudaMalloc failed: out of memory", False),
)
for what, text, page in TEXTS:
    said = jobs_mod._plain_error(jobs._worker_event(jid, {"error": text}, 1))
    check(said == (PAGE_SENTENCE if page else llm_mod.CARD_FULL), f"{what}: {'the page' if page else 'the card'} ({said[:60]!r})")
check(jobs._worker_event(jid, {"error": "ValueError: no such picture"}, 1) == "ValueError: no such picture" and jobs._worker_event(jid, {"page": 1, "of": 1}, 1) is None,
      "any other error stays as it is")
jobs._worker_event(jid, {"stock_failed": True, "reason": TEXTS[-1][1]}, 1)
check(jobs.read(jid)["finder_stock_reason"] == llm_mod.CARD_FULL, "the text finder's second look that could not start: the same")

# a real worker process that fails so
fake_card.drop(card, "other")
os.environ["FAKE_CARD_SAYS"] = "detect|" + next(t for w, t, _p in TEXTS if w == "another program holds 9 GiB")
jid = start(jobs)
job = ended(jobs, jid)
check(job["state"] == "failed" and job["error"] == llm_mod.CARD_FULL, f"the reading found the card full: the sentence ({job.get('error')})")
os.environ["FAKE_CARD_SAYS"] = "detect|" + next(t for w, t, _p in TEXTS if w == "the page needs 4 GiB more than there is")
jobs.resume(jid)
job = ended(jobs, jid)
check(job["state"] == "failed" and job["error"] == PAGE_SENTENCE, f"a page that is really too large: named ({job.get('error')})")
os.environ.pop("FAKE_CARD_SAYS")
jobs.resume(jid)
check(ended(jobs, jid)["state"] == "done", "then Continue: done")
jobs.shutdown()
model_.close()

# ---------------------------------------------------------------- 1g. the online service: one load, no wait, the sentence and the code of always
jobs, model_, card = setup("hosted", exclusive=False)
fake_card.hold(card, "other", 300)
jid = start(jobs)
job = ended(jobs, jid)
check(loads(card) == ["oom"] and not any(s == "waiting" for s, _n in told), f"hosted: one load, never a wait ({loads(card)})")
check(job["state"] == "failed" and job["error"] == PAGE_SENTENCE, f"hosted: the same sentence as before ({job.get('error')})")
check(all(jobs._worker_event(jid, {"error": t}, 1) == t for _w, t, _p in TEXTS), "hosted: a worker's text goes on as it came")
check(jobs._full == {}, "hosted: nothing is counted")
jobs.shutdown()
model_.close()

for k in list(ENV) + ["FAKE_CARD"]:
    os.environ.pop(k, None)
check.done()
