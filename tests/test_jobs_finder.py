# SPDX-License-Identifier: AGPL-3.0-only
"""🔍 The text finder in the project run (jobs.py + options + settings + llm.use_ctx), with the stand-ins (tests/fake_worker,
tests/fake_llm): finder off = the old path (no finder step, the same files); on with no model files = the old path and a
plain note; on with its files = the finder step on the pages just read, once (a run again or an edit never repeats it), its
env, its finds kept; the machine switch; a project made before the option; the option's resolution (default on, settings,
refusal); the translator's context per project. Made-up pages; no model, no GPU. Usage: <python> tests/test_jobs_finder.py"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, worker_log  # noqa: E402
from transapp import config, headless, store  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_finder_")
fake = FakeLLM().start()
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_FINDER_ADD"):
    os.environ.pop(k, None)
pages_dir = os.path.join(root, "in")
os.makedirs(pages_dir)
files = []
for n in (1, 2):
    p = os.path.join(pages_dir, f"p{n:02d}.png")
    with open(p, "wb") as f:
        f.write(page_png(label=str(n)))
    files.append(p)
# stand-in model files of the finder's fast pass (the stand-in worker never opens them)
mdir = os.path.join(root, "finder_models")
os.makedirs(mdir)
stand = {}
for k in ("fast_server_bin", "fast_model", "fast_mmproj"):
    stand[k] = os.path.join(mdir, k)
    open(stand[k], "w").close()


def cfg_of(**finder):
    c = make_cfg(root, fake.url)
    c["finder"].update(finder)
    return c


def cmds(s, jid):
    return [e["cmd"] for e in worker_log(s.dir(jid))]


def snapshot(d, sub):
    """The files of one folder of a project, by name -> bytes (layout and masks: what the reading made)."""
    out = {}
    base = os.path.join(d, sub)
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        with open(os.path.join(base, name), "rb") as f:
            out[name] = f.read()
    return out


# ---- the option's resolution and the settings default
s0 = store.defaults() if callable(getattr(store, "defaults", None)) else None
check(s0 is None or s0["form"].get("finder") is True, "settings: the form's default is finder on")
with headless.Session(cfg_of(), user="u-res", log=lambda *a: None) as s:
    jid = s.new(files, {"src": "ja", "dst": "en"}, jid="res-default")
    check(s.jobs.read(jid)["options"]["finder"] is True, "a new project: finder on by default")
    jid = s.new(files, {"src": "ja", "dst": "en", "finder": False}, jid="res-off")
    check(s.jobs.read(jid)["options"]["finder"] is False, "finder: false is kept")
    try:
        s.new(files, {"src": "ja", "dst": "en", "finder": "maybe"}, jid="res-bad")
        check(False, "finder: a non-bool is refused")
    except ValueError as e:
        check("finder" in str(e), f"finder: a non-bool is refused ({e})")

# ---- off = the old path; on without the model files = the same path, said plainly
logs = []
with headless.Session(cfg_of(), user="u-off", log=logs.append) as s:
    a = s.new(files, {"src": "ja", "dst": "en", "finder": False}, jid="off")
    ja = s.run(a)
    b = s.new(files, {"src": "ja", "dst": "en", "finder": True}, jid="missing")
    jb = s.run(b)
    check(ja["state"] == "done" and jb["state"] == "done", f"both projects done ({ja['state']}, {jb['state']})")
    check("finder" not in cmds(s, a) and "finder" not in cmds(s, b), "no finder step: off, and on without its files")
    check(not os.path.exists(os.path.join(s.dir(a), "finder")) and not os.path.exists(os.path.join(s.dir(b), "finder")),
          "no finder/ folder in either")
    check("finder" not in ja.get("timings", {}) and "finder_todo" not in ja and "finder_missing" not in ja,
          "off: job.json as before (no finder timing, todo or note)")
    check(jb.get("finder_missing") is True and "finder_todo" not in jb, "on without its files: job.json says so (finder_missing)")
    check(any("text finder's model files are not installed" in str(m) for m in logs), "on without its files: the log says so")
    check(snapshot(s.dir(a), "layout") == snapshot(s.dir(b), "layout") and snapshot(s.dir(a), "masks") == snapshot(s.dir(b), "masks"),
          "on without its files: the same layouts and masks as off")
    check(all("finder" not in json.load(open(os.path.join(s.dir(a), "layout", n), encoding="utf-8"))
              for n in os.listdir(os.path.join(s.dir(a), "layout"))), "off: no finder key in the layouts")

# ---- the machine switch, and a project made before the option existed
with headless.Session(cfg_of(on=False, **stand), user="u-sw", log=lambda *a: None) as s:
    j = s.new(files, {"src": "ja", "dst": "en", "finder": True}, jid="switch")
    check(s.run(j)["state"] == "done" and "finder" not in cmds(s, j), "finder.on = false in config: no finder step")
with headless.Session(cfg_of(**stand), user="u-old", log=lambda *a: None) as s:
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="old")
    with s.jobs.edit_lock:
        job = s.jobs.read(j)
        job["options"].pop("finder")
        s.jobs._write(j, job)
    check(s.run(j)["state"] == "done" and "finder" not in cmds(s, j), "a project made before the option: no finder step")

# ---- on with its files: the finder step on the pages just read, once
os.environ["FAKE_FINDER_ADD"] = "1"
with headless.Session(cfg_of(**stand), user="u-on", log=lambda *a: None) as s:
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="on")
    job = s.run(j)
    log = worker_log(s.dir(j))
    order = [e["cmd"] for e in log]
    check(job["state"] == "done", f"on: done ({job['state']})")
    check(order[:2] == ["detect", "finder"] and order.count("finder") == 1, f"on: read, then the finder, once ({order})")
    fl = [e for e in log if e["cmd"] == "finder"][0]
    check(sorted(fl["pages"]) == ["001", "002"], f"on: the finder got the pages just read ({fl['pages']})")
    lays = {p: json.load(open(os.path.join(s.dir(j), "layout", p + ".json"), encoding="utf-8")) for p in ("001", "002")}
    check(all(l.get("finder") == "fast" for l in lays.values()), "on: each layout says who found its text")
    check(all(any(b.get("found") for b in l["blocks"]) for l in lays.values()), "on: the finder's blocks are kept in the layouts")
    pl = json.load(open(os.path.join(s.dir(j), "finder", "001.json"), encoding="utf-8"))
    check(pl.get("env") is True, "on: the worker got the [finder] section (TRANSAPP_FINDER)")
    check("finder" in job["timings"] and "finder_todo" not in job and "finder_missing" not in job,
          "on: a finder timing; no todo left; no missing note")
    job = s.run(j)
    check(job["state"] == "done" and cmds(s, j).count("finder") == 1, "run again: the finder is not repeated")


# ---- [finder] reader: the translator model copies the found pieces' text (default "translator"), with the
# request of the as-is copying test: every unit of the page in one request, the numbered page + a
# close-up of each piece, no response schema, temperature 0, 4096 tokens; only units holding a found piece take the copy
def reads(since=0):
    return fake.piece_requests(since)


def images_of(req):
    return [p for p in req["messages"][0]["content"] if p.get("type") == "image_url"]


def found_of(s, j):
    """{page: (layout, found blocks, units holding a found block, the other units)}."""
    out = {}
    for p in ("001", "002"):
        lay = json.load(open(os.path.join(s.dir(j), "layout", p + ".json"), encoding="utf-8"))
        fids = {b["id"] for b in lay["blocks"] if b.get("found")}
        fu = [u for u in lay["units"] if fids & set(u["blocks"])]
        out[p] = (lay, [b for b in lay["blocks"] if b.get("found")], fu, [u for u in lay["units"] if u not in fu])
    return out


check(config.DEFAULTS["finder"].get("reader") == "translator", "config: [finder] reader defaults to translator")
with headless.Session(cfg_of(**stand), user="u-rd", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader")
    job = s.run(j)
    got = found_of(s, j)
    check(job["state"] == "done", f"reader: done ({job['state']})")
    check(len(reads(n0)) == 2, f"reader: one copying request per page ({len(reads(n0))})")
    check(all(l.get("finder_read") == "translator" for l, _, _, _ in got.values()), "reader: each layout says the translator copied it")
    n_units = len(got["001"][0]["units"])
    pos = {p: [i for i, u in enumerate(l["units"], 1) if u in fu] for p, (l, _, fu, _) in got.items()}
    check(all(fu and all(u["src"] == f"よみ{pos[p][k]}" and u.get("src_finder") == "fake find" for k, u in enumerate(fu))
              for p, (_, _, fu, _) in got.items()),
          "reader: the unit of the found piece holds the translator's copy (by its piece number), the finder's kept as src_finder")
    check(all(fb and all(b["src"].startswith("よみ") and b.get("src_finder") == "fake find" for b in fb) for _, fb, _, _ in got.values()),
          "reader: …and its single block too")
    check(all(not any("src_finder" in u or u["src"].startswith("よみ") for u in rest) for _, _, _, rest in got.values()),
          "reader: units without a found piece keep the reader's text")
    req = reads(n0)[0]
    sent = json.dumps(req, ensure_ascii=False)
    check("fake find" not in sent, "reader: the finder's reading is not shown to the translator (no hint)")
    check("response_format" not in req and req.get("temperature") == 0 and req.get("max_tokens") == 4096,
          f"reader: no schema, temperature 0, 4096 tokens ({req.get('temperature')}, {req.get('max_tokens')})")
    check(len(images_of(req)) == 1 + n_units, f"reader: the page + a close-up of every piece ({len(images_of(req))})")
    texts = [p["text"] for p in req["messages"][0]["content"] if p.get("type") == "text"]
    check(texts[0] == "Page:" and texts[1] == "Piece 1:" and
          f"Pieces to read: {', '.join(str(i) for i in range(1, n_units + 1))}." in texts[-1] and "Japanese" in texts[-1],
          "reader: the test's labels and instructions")
    check("finder_todo" not in job, "reader: no finder todo left")
    n1 = len(fake.requests)
    job = s.run(j)
    check(job["state"] == "done" and not reads(n1), "reader: run again: nothing copied again")
# an unusable first answer: one retry with the test's retry line
with headless.Session(cfg_of(**stand), user="u-rr", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    fake.piece_answers = ["I cannot read that.", "I cannot read that."]   # page 1: both attempts; page 2: the plain reply
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader-retry")
    job = s.run(j)
    got = found_of(s, j)
    rq = reads(n0)
    check(job["state"] == "done" and len(rq) == 3, f"retry: page 1 asked twice, page 2 once ({len(rq)})")
    check(rq[1]["messages"][1] == {"role": "assistant", "content": "I cannot read that."} and
          rq[1]["messages"][2]["content"].startswith("Your answer could not be used (no JSON object)."), "retry: the test's retry line")
    check(all(u["src"] == "fake find" and "src_finder" not in u for u in got["001"][2]) and got["001"][0].get("finder_read"),
          "retry: no usable answer: the finder's text stays (and the page is marked done)")
    check(all(u["src"].startswith("よみ") for u in got["002"][2]), "retry: the next page is copied")
    fake.piece_answers = []
# the first answer breaks off inside a piece (its limit): its finished pieces are kept, one more request for the lines missing
with headless.Session(cfg_of(**stand), user="u-ro", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    fake.piece_answers = ['{"1": "よみ1", "2": "' + "パチ" * 500]
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader-off")
    job = s.run(j)
    got = found_of(s, j)
    rq = reads(n0)
    kinds = [u["kind"] for u in got["001"][0]["units"]]
    want = [n for n in list(range(3, len(kinds) + 1)) + [2] if kinds[n - 1] != "sfx"]
    check(job["state"] == "done" and len(rq) == 3 and FakeLLM.piece_numbers(rq[1]) == want and len(rq[1]["messages"]) == 1,
          f"broken off: page 1 asked once more, for the missing lines only, without the long answer ({[FakeLLM.piece_numbers(r) for r in rq]}, {kinds})")
    check(all(u["src"].startswith("よみ") and "パチ" not in u["src"] for p in ("001", "002") for u in got[p][2] if u["kind"] != "sfx"),
          "broken off: every line of both pages is the translator's copy, nothing of the half piece")
    fake.piece_answers = []
# a request too long for the model's context: halves (as the test's run_model)
with headless.Session(cfg_of(**stand), user="u-rh", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    fake.piece_max = 2
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader-halves")
    job = s.run(j)
    got = found_of(s, j)
    asked = [FakeLLM.piece_numbers(b) for b in reads(n0)]
    n_units = len(got["001"][0]["units"])
    whole = list(range(1, n_units + 1))
    h = (n_units + 1) // 2
    check(job["state"] == "done" and asked[:3] == [whole, whole[:h], whole[h:]],
          f"halves: refused whole, then asked in halves ({asked[:3]})")
    check(all(fu and all(u["src"].startswith("よみ") for u in fu) for _, _, fu, _ in got.values()), "halves: the pieces are copied")
    fake.piece_max = 0
with headless.Session(cfg_of(reader="finder", **stand), user="u-rf", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader-finder")
    job = s.run(j)
    got = found_of(s, j)
    check(job["state"] == "done" and not reads(n0), "reader = finder: no copying request")
    check(all(fb and all(b["src"] == "fake find" and "src_finder" not in b for b in fb) and "finder_read" not in l
              for l, fb, _, _ in got.values()), "reader = finder: the finder's reading stays, as before")
with headless.Session(cfg_of(**stand), user="u-rp", log=lambda *a: None) as s:
    n0 = len(fake.requests)
    j = s.new(files, {"src": "ja", "dst": "en", "picture": False}, jid="reader-nopic")
    job = s.run(j)
    got = found_of(s, j)
    check(job["state"] == "done" and not reads(n0),
          "external translator, page pictures off: no picture is sent for the found pieces")
    check(all(fb and all(b["src"] == "fake find" for b in fb) for _, fb, _, _ in got.values()), "…and the finder's reading stays")
with headless.Session(cfg_of(**stand), user="u-rv", log=lambda *a: None) as s:
    s.jobs.llm.vision = False
    n0 = len(fake.requests)
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="reader-novision")
    job = s.run(j)
    got = found_of(s, j)
    check(job["state"] == "done" and not reads(n0), "a translator without vision: no copying request")
    check(all(fb and all(b["src"] == "fake find" for b in fb) for _, fb, _, _ in got.values()), "…and the finder's reading stays")
os.environ.pop("FAKE_FINDER_ADD", None)
# (the copy's rules on single / multi-block units, empty, echo, missing numbers: tests/test_piece_reading.py)

# ---- the stock build cannot start: the project goes on, and job.json records why (T-FAILSAFE)
GLIBC_WHY = ("the stock text-finder build needs a newer system C library (glibc 2.38); set [finder] stock_loader, "
             "or use the fast pass only")
os.environ["FAKE_STOCK_FAILED"] = GLIBC_WHY
with headless.Session(cfg_of(**stand), user="u-stockfail", log=lambda *a: None) as s:
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="stockfail")
    job = s.run(j)
    check(job["state"] == "done", f"stock cannot start: the project still finishes ({job['state']})")
    check(job.get("finder_stock_failed") is True, f"…job.json records finder_stock_failed ({job.get('finder_stock_failed')!r})")
    check("glibc 2.38" in str(job.get("finder_stock_reason") or ""),
          f"…with the cause ({str(job.get('finder_stock_reason'))[:60]!r})")
    check("stock_loader" in str(job.get("finder_stock_reason") or ""), "…and the way out")
    named, s.jobs.log = [], lambda *a: named.append(" ".join(map(str, a)))
    check(s.jobs._worker_event(j, {"through_error": "KeyError"}, 2) is None and len(named) == 1 and "shines through" in named[0] and "KeyError" in named[0],
          f"a failed look for see-through balloons is no failure of the project; the app's log names the error ({named})")
    named.clear()
    check(s.jobs._worker_event(j, {"through_error": "KeyError", "name": "002"}, 2) is None and len(named) == 1 and "page 002" in named[0] and "stays as it was found" in named[0],
          f"… with the page's name where the page is looked at ({named})")
    named.clear()
    check(s.jobs._worker_event(j, {"label_error": "KeyError"}, 2) is None and len(named) == 1 and "painted label" in named[0] and "KeyError" in named[0],
          f"a failed look for words on a painted label: the same ({named})")
    said, s.jobs.log = [], lambda *a: said.append(" ".join(map(str, a)))
    check(s.jobs._worker_event(j, {"boxed_error": "ValueError", "name": "002"}, 2) is None and len(said) == 1 and "page 002" in said[0] and "ValueError" in said[0],
          f"a failed search for drawn boxes is no failure of the project; the app's log names the page and the error ({said})")
    said.clear()
    check(s.jobs._worker_event(j, {"drawn_error": "KeyError", "name": "001"}, 2) is None and len(said) == 1 and "page 001" in said[0] and "KeyError" in said[0],
          f"… a failed look for faces: the same ({said})")
    said.clear()
    check(s.jobs._worker_event(j, {"bare_error": "KeyError", "name": "003"}, 2) is None and len(said) == 1 and "page 003" in said[0] and "KeyError" in said[0]
          and "without an outline" in said[0], f"… a failed look for balloons without an outline: the same ({said})")
    lays = {p: json.load(open(os.path.join(s.dir(j), "layout", p + ".json"), encoding="utf-8")) for p in ("001", "002")}
    check(all(l.get("finder") == "fast" for l in lays.values()),
          "…the pages keep the fast finder's result (finder=fast)")
    job2 = s.run(j)
    check(job2["state"] == "done" and job2.get("finder_stock_failed") is True, "…and it stays recorded on a later run")
os.environ.pop("FAKE_STOCK_FAILED", None)

# ---- a finder that fails: the project fails plainly (the worker's own fallbacks are tests/test_worker_finder.py)
os.environ["FAKE_WORKER_FAIL"] = "finder"
with headless.Session(cfg_of(**stand), user="u-fail", log=lambda *a: None) as s:
    j = s.new(files, {"src": "ja", "dst": "en"}, jid="fail")
    job = s.run(j)
    check(job["state"] == "failed" and "finder" in (job.get("error") or ""), f"a crashed finder step: the project fails, named ({job.get('error')})")
    check(job.get("finder_todo") == ["001", "002"], "…and its pages stay in finder_todo for the next run")
    os.environ.pop("FAKE_WORKER_FAIL", None)
    job = s.run(j)
    check(job["state"] == "done" and cmds(s, j).count("finder") == 2 and "finder_todo" not in job, "the next run does the finder step, then clears the todo")
os.environ.pop("FAKE_WORKER_FAIL", None)

# ---- the translator's context per project (managed server; nothing is started here)
lc = copy.deepcopy(config.DEFAULTS)
lc["llm"].update({"mode": "managed", "ctx": 32768})
lc["gpu"].update({"lock_file": os.path.join(root, "gpu2.lock"), "busy_url": "", "min_free_ram_gb": 0})
llm = Llm(lc, Gate(lc), lambda *a: None)
check(llm._ctx() == 32768, "use_ctx: llm.ctx when no project asked")
llm.use_ctx(16384)
check(llm._ctx() == 16384, "use_ctx(16384): the finder's projects load the translator at 16384")
llm.use_ctx(None)
check(llm._ctx() == 32768, "use_ctx(None): back to llm.ctx")
ext = Llm(make_cfg(root, fake.url), Gate(make_cfg(root, fake.url)), lambda *a: None)
ext.use_ctx(16384)
check(ext.want_ctx is None, "use_ctx on an external endpoint: nothing changes")

fake.stop()
check.done()
