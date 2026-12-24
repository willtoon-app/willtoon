# SPDX-License-Identifier: AGPL-3.0-only
"""headless.py with the stand-ins (tests/fake_worker, tests/fake_llm): a project made and run without the server and without
the queue thread, a given id, the changed-files list, 💾 Apply and page redo run in the calling thread, a second process's
running project left alone, the command line. Made-up pages; no model, no GPU. Usage: <python> tests/test_headless.py"""
import io
import json
import os
import sys
import time
from contextlib import redirect_stdout

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import config, headless  # noqa: E402

check = Check()
root = tmp_root("headless_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url)
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
pages_dir = os.path.join(root, "in")
os.makedirs(pages_dir)
files = []
for n in (1, 2, 3):
    p = os.path.join(pages_dir, f"p{n:02d}.png")
    with open(p, "wb") as f:
        f.write(page_png(label=str(n)))
    files.append(p)

events = []
with headless.Session(cfg, user="u-1", on_event=lambda e, d: events.append((e, d)), log=lambda *a: None) as s:
    check(s.jobs.thread is None, "no queue thread")
    t0 = time.time()
    jid = s.new(files, {"src": "ja", "dst": "en"}, title="made-up project", jid="job-17")
    check(jid == "job-17" and s.dir(jid) == os.path.join(root, "data", "users", "u-1", "projects", "job-17"), "the given id; the folder under the user")
    job = s.jobs.read(jid)
    check(job["state"] == "queued" and job["options"]["dst"] == "en" and job["options"]["font"] and s.jobs.queue == [], "made, options resolved, not queued")
    try:
        s.new(files, {"src": "ja", "dst": "en"}, jid="job-17")
        check(False, "an id in use is refused")
    except ValueError as e:
        check("exists" in str(e), f"an id in use is refused ({e})")
    for bad in ("../x", "a/b", ""):
        try:
            s.new(files, {}, jid=bad)
            check(False, f"bad id {bad!r} refused")
        except ValueError:
            check(True, f"bad id {bad!r} refused")
    job = s.run(jid)
    check(job["state"] == "done" and set(job["timings"]) >= {"read", "erase", "translate", "total"}, f"run() returns when the project is done ({job['state']})")
    check(all(os.path.isfile(os.path.join(s.dir(jid), "out", f"00{n}.png")) for n in (1, 2, 3)), "every page lettered")
    check(any(e == "project" and d.get("state") == "translating" for e, d in events) and s.jobs.current is None, "progress events came; nothing left running")
    allf = s.files(jid)
    check("job.json" in allf and "out/001.png" in allf and "layout/002.json" in allf and "trans/003.json" in allf and "src/001.png" in allf
          and not any(f.endswith(".tmp") for f in allf), f"files(): the whole project ({len(allf)} files)")
    # 💾 Apply a hand edit: only that page's files change
    time.sleep(1.1)
    mark = time.time()
    time.sleep(0.05)
    job = s.edit(jid, "002", [{"id": 1, "tr": "A line changed by hand"}])
    ch = s.files(jid, mark)
    check(job["state"] == "done" and "trans/002.json" in ch and "out/002.png" in ch and "out/001.png" not in ch and "src/002.png" not in ch,
          f"edit: the page lettered again, only its files changed ({ch})")
    tr = json.load(open(os.path.join(s.dir(jid), "trans", "002.json"), encoding="utf-8"))
    check(tr["units"]["1"]["tr"] == "A line changed by hand", "the edit is saved")
    # ▭ frames: `panels` as a keyword (left out = kept, None = the detector's); a box per line
    n_req = len(fake.page_requests())
    job = s.edit(jid, "002", [{"id": 2, "box": [500, 30, 790, 260]}], panels=[[0, 0, 400, 1100], [405, 0, 800, 1100]])
    lay = json.load(open(os.path.join(s.dir(jid), "layout", "002.json"), encoding="utf-8"))
    tr = json.load(open(os.path.join(s.dir(jid), "trans", "002.json"), encoding="utf-8"))
    check(job["state"] == "done" and tr["units"]["2"]["box"] == [500, 30, 790, 260] and len(lay["panels_user"]) == 2
          and len(fake.page_requests()) == n_req, "edit(panels=…): frames saved, no translator request")
    s.edit(jid, "002", [{"id": 1, "tr": "A line changed by hand"}])
    check("panels_user" in json.load(open(os.path.join(s.dir(jid), "layout", "002.json"), encoding="utf-8")), "edit without panels keeps them")
    s.edit(jid, "002", [], None)
    p2 = s.detail(jid)["pages"][1]
    check(p2["panels_user"] is False and next(u for u in p2["units"] if u["id"] == 2)["box"] == [500, 30, 790, 260],
          "edit(panels=None): the detector's panels again; the line's frame stays")
    # a line marked for the translator model: translated in this call
    n_req = len(fake.page_requests())
    job = s.edit(jid, "002", [{"id": 2, "retranslate": True}])
    tr = json.load(open(os.path.join(s.dir(jid), "trans", "002.json"), encoding="utf-8"))
    check(job["state"] == "done" and len(fake.page_requests()) == n_req + 1 and not tr["units"]["2"].get("redo") and job["redo"] == [],
          "edit with retranslate: the line translated and the page lettered before edit() returns")
    # 🈂 page redo
    n_req = len(fake.page_requests())
    job = s.redo(jid, "003", "translate")
    check(job["state"] == "done" and len(fake.page_requests()) == n_req + 1 and os.path.isfile(os.path.join(s.dir(jid), "out", "003.png")),
          "redo translate: done in the calling thread")
    try:
        s.redo(jid, "009", "translate")
        check(False, "a page that is not there is refused")
    except ValueError:
        check(True, "a page that is not there is refused")
    d = s.detail(jid)
    check(len(d["pages"]) == 3 and next(u for u in d["pages"][1]["units"] if u["id"] == 1)["tr"] == "A line changed by hand",
          "detail(): pages with their lines")   # (by id: the panel edit above put the page's lines in the detector's order)
    # ➕ addbox: typed texts lettered in the call; a blank box read and translated in the call (run_now); refusals raise
    n0 = len(s.detail(jid)["pages"][0]["units"])
    job = s.addbox(jid, "001", [40, 600, 300, 700], "made-up typed source", "made-up typed line", who="agent")
    u = s.detail(jid)["pages"][0]["units"][-1]
    check(job["state"] == "done" and len(s.detail(jid)["pages"][0]["units"]) == n0 + 1 and u["hand"] and u["tr"] == "made-up typed line"
          and s.history(jid, "001")["steps"][-1]["who"] == "agent", "addbox with both texts: a hand line, lettered before addbox() returns")
    n_req = len(fake.requests)
    job = s.addbox(jid, "001", [40, 900, 300, 1000])
    u = s.detail(jid)["pages"][0]["units"][-1]
    check(job["state"] == "done" and u["hand"] and (u["src"] or "").strip() and (u["tr"] or "").strip() and not u["pending"]
          and len(fake.requests) > n_req and job["redo"] == [], "addbox with nothing typed: read and translated before addbox() returns")
    for args, why in (((jid, "001", [40, 600, 44, 700]), "a box 4 px wide"), ((jid, "009", [40, 600, 300, 700]), "a page that is not there")):
        try:
            s.addbox(*args)
            check(False, f"addbox refuses {why}")
        except ValueError:
            check(True, f"addbox refuses {why}")
    # a failing worker: the state says so, run() still returns
    os.environ["FAKE_WORKER_FAIL"] = "detect"
    j2 = s.new(files[:1], {"src": "ko", "dst": "ja"})
    job = s.run(j2)
    os.environ.pop("FAKE_WORKER_FAIL", None)
    check(job["state"] == "failed" and job["error"], f"a failed stage: state failed with its error ({job['error'][:60]})")
    job = s.run(j2)
    check(job["state"] == "done", "run() again continues the project")

# another process works on a project of the same data folder: a new Session leaves it alone
jp = os.path.join(root, "data", "users", "u-1", "projects", "job-17", "job.json")
j = json.load(open(jp, encoding="utf-8"))
j["state"] = "translating"
json.dump(j, open(jp, "w", encoding="utf-8"))
with headless.Session(cfg, user="u-1", log=lambda *a: None) as s2:
    check(s2.jobs.read("job-17")["state"] == "translating" and s2.jobs.queue == [], "a project another process runs is not queued again")
j["state"] = "done"
json.dump(j, open(jp, "w", encoding="utf-8"))

# ---- the command line
real_load = config.load
config.load = lambda path=None: cfg
try:
    def cli(*argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = headless.main(list(argv))
        return code, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]

    code, out = cli("--user", "u-2", "new", "--id", "c1", "--options", '{"src": "en", "dst": "ko"}', "--run", *files[:2])
    check(code == 0 and out[-1]["job"]["state"] == "done" and out[-1]["job"]["id"] == "c1" and any(o.get("event") == "project" for o in out),
          "cli new --run: events as JSON lines, then the job; exit 0")
    code, out = cli("--user", "u-2", "files", "c1")
    check(code == 0 and "out/002.png" in out[-1]["files"], "cli files")
    code, out = cli("--user", "u-2", "redo", "c1", "001", "translate")
    check(code == 0 and out[-1]["job"]["state"] == "done", "cli redo")
    units = os.path.join(root, "units.json")
    json.dump([{"id": 1, "tr": "cli edit"}], open(units, "w", encoding="utf-8"))
    code, out = cli("--user", "u-2", "edit", "c1", "001", units)
    check(code == 0 and out[-1]["job"]["state"] == "done", "cli edit")
    json.dump({"units": [{"id": 1, "box": [10, 10, 200, 200]}], "panels": [[0, 0, 800, 600]]}, open(units, "w", encoding="utf-8"))
    code, out = cli("--user", "u-2", "edit", "c1", "001", units)
    lay = json.load(open(os.path.join(root, "data", "users", "u-2", "projects", "c1", "layout", "001.json"), encoding="utf-8"))
    check(code == 0 and lay.get("panels_user") == [[0, 0, 800, 600]], "cli edit with the body {units, panels}")
    json.dump({"units": [{"id": 1, "box": [10, 10]}]}, open(units, "w", encoding="utf-8"))
    code, out = cli("--user", "u-2", "edit", "c1", "001", units)
    check(code == 2 and out[-1]["error"].startswith("line 1: box"), "cli edit with a bad box = exit 2")
    boxf = os.path.join(root, "box.json")
    json.dump({"box": [40, 600, 300, 700], "src": "cli box", "tr": "cli box line"}, open(boxf, "w", encoding="utf-8"))
    code, out = cli("--user", "u-2", "addbox", "c1", "001", boxf)
    check(code == 0 and out[-1]["job"]["state"] == "done", "cli addbox")
    json.dump({"box": [40, 600, 44, 700]}, open(boxf, "w", encoding="utf-8"))
    code, out = cli("--user", "u-2", "addbox", "c1", "001", boxf)
    check(code == 2 and out[-1]["error"].startswith("box:"), "cli addbox with a box too small = exit 2")
    code, out = cli("--user", "u-2", "history", "c1", "001")
    hv = out[-1]["history"]
    newest = hv["steps"][hv["cursor"] - 1]["id"]
    code2, out2 = cli("--user", "u-2", "history", "c1", "001", "undo", "--step", "s9999")
    code3, out3 = cli("--user", "u-2", "history", "c1", "001", "undo", "--step", newest)
    check(code == 0 and code2 == 2 and out2[-1].get("code") == "no_undo" and code3 == 0 and out3[-1]["history"]["cursor"] == hv["cursor"] - 1,
          "cli history undo --step: another step refused (exit 2, no_undo), the newest one undone")
    code, out = cli("--user", "u-2", "run", "nothing-here")
    check(code == 2 and "error" in out[-1], "cli: an unknown project = exit 2 with the error")
    code, out = cli("--user", "u-2", "new", "--options", '{"src": "en", "dst": "en"}', files[0])
    check(code == 2 and "pair" in out[-1]["error"], "cli: a refused option = exit 2")
finally:
    config.load = real_load
fake.stop()
check.done()
