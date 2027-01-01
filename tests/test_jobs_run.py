# SPDX-License-Identifier: AGPL-3.0-only
"""jobs.py, the queue end to end with the stand-ins (tests/fake_worker, tests/fake_llm): create (pictures, a zip, bad pair,
wrong font), options resolved from settings + langs, run to done, events, glossary, waiting for the card (busy_url, flock),
stop / resume, worker failure, cut-off reply retried, vlm reading, links on / off (a direct picture link on 127.0.0.1),
reader defaults (rtl, strip), .cbz, delete, restart re-queues, path safety, page limit.
Made-up pages drawn with PIL; no model, no GPU, no network beyond 127.0.0.1. Usage: <python> tests/test_jobs_run.py"""
import fcntl
import io
import json
import os
import sys
import threading
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, worker_log, zip_of  # noqa: E402
from transapp import checks, download, langs, store, translate  # noqa: E402
from transapp import pageimport as _pi_stop  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import LINKS_OFF, Jobs, _hold_verbatim, _looks_ready, _plain_error, _read, frame_box, mark_readings  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("jobs_run_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url, gpu={"busy_url": fake.url + "/queue"})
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


def until_local(jid, states, t=40):
    return wait_for(lambda: jobs_local.read(jid)["state"] in states, t)


def until(jid, states, t=40):
    return wait_for(lambda: state(jid) in states, t)


# ---- create from pictures and a zip, run to done
z = zip_of({"b/002.png": page_png(label="z2"), "b/001.png": page_png(label="z1"), "__MACOSX/b/._001.png": b"junk",
            "b/.hidden.png": b"junk", "../evil.png": page_png(label="evil"), "notes.txt": b"hi"})
jid = jobs.create("", [], [("p02.png", page_png(label="2")), ("p01.jpg", page_png(label="1", fmt="JPEG")), ("vol.zip", z)],
                  {"src": "ja", "dst": "ko"})
check(jobs.read(jid)["title"] == "vol", "no title typed: the archive's name")
pages = jobs.pages(jid)
check(pages == ["001", "002", "003", "004", "005"], f"pictures in name order, then the zip's pictures ({pages})")
check(sorted(os.listdir(jobs.path(jid, "src")))[0] == "001.jpg", "file kinds kept, names numbered")
check(not os.path.exists(os.path.join(jobs.dir, "evil.png")) and not os.path.exists(os.path.join(root, "evil.png")),
      "zip member with ../ saved under a number, never as a path")
opts = jobs.read(jid)["options"]
check(opts == {"src": "ja", "dst": "ko", "rtl": True, "strip": False, "font": "round", "direction": "horizontal", "size": 1.0, "caps": False,
               "honorifics": "drop", "sfx": False, "picture": True, "skip_plain": False, "finder": True, "art_text": "all",
               "model": "", "ocr": ""},
      f"options resolved ({opts})")
check(jobs.read(jid)["reader"] == {"rtl": True, "strip": False}, "reader from SOURCES[ja]: rtl, no strip")
check(until(jid, ("done",)), "project runs to done")
job = jobs.read(jid)
check(all(os.path.isfile(jobs.path(jid, "out", p + ".png")) for p in pages), "every page lettered")
tr = json.load(open(jobs.path(jid, "trans", "001.json"), encoding="utf-8"))
check(tr["units"]["1"]["tr"].startswith("TR1 テスト1テスト2") and "ko" not in tr["units"]["1"], "trans written with key tr")
check(tr["units"]["3"]["keep"] is True and tr["units"]["1"]["keep"] is False, "sfx kept as original while sfx is off")
check(job["glossary"] == {}, "a name the pages never print (the stand-in model's タロウ) is not stored (glossary rule)")
check(set(job["timings"]) >= {"read", "erase", "translate", "total"} and job["finished"] > 0 and job["redo"] == [], "timings, finished")
log = worker_log(jobs.path(jid))
check([l["cmd"] for l in log][:2] == ["detect", "inpaint"] and all(l["models"] == cfg["paths"]["models"] for l in log),
      "worker: detect, inpaint, then typeset; TRANSAPP_MODELS passed")
reqs = fake.page_requests()
check(len(reqs) == 5 and all(r["model"] == "fake-model" for r in reqs), "one request per page, carrying the model name")
check(reqs[0]["messages"][1]["content"][0]["type"] == "image_url", "page picture sent (picture on, vision on)")
check("The page before" in reqs[1]["messages"][1]["content"][-1]["text"], "second page carries the page before")
check(reqs[0]["temperature"] == 0.3 and reqs[0]["top_p"] == 0.95 and reqs[0]["chat_template_kwargs"] == {"enable_thinking": False}
      and reqs[0]["response_format"]["json_schema"]["name"] == "comic_page", "sampling, thinking off, json schema")
ev = [d for e, d in events if e == "project" and d.get("id") == jid]
check(any(d.get("lettered") for d in ev) and ev[-1]["state"] == "done", "events: per-page lettered, then done")
check(any(e == "llm" for e, _ in events), "llm events sent")
# a glossary goes with every page request (one stored by hand; an entry that breaks the glossary rule is not sent)
with jobs.edit_lock:
    jg = jobs.read(jid)
    jg["glossary"] = {"タロウ": "Taro", "ねえまって": "Neematte"}
    jobs._write(jid, jg)
jobs._translate(jid, ["002"])
jobs._set(jid, state="done", progress=None, note="")
greq = json.dumps(fake.page_requests()[-1], ensure_ascii=False)
check("Glossary (Japanese -> Korean): タロウ = Taro" in greq and "ねえまって" not in greq,
      "a page request carries the glossary, without entries that break the rule")
check(gate.holder is None, "gate free after the project")
data, name = jobs.zip_bytes(jid)
zz = zipfile.ZipFile(io.BytesIO(data))
# the .cbz's pictures, then its ComicInfo.xml (the metadata a comic reader reads: TASK_DSW2_PdfWiring 3)
check(name == "vol_ko.cbz" and zz.namelist() == [p + ".png" for p in pages] + ["ComicInfo.xml"],
      f".cbz name ends _<dst>.cbz, the pages then ComicInfo.xml ({name}: {zz.namelist()})")
lst = {j["id"]: j for j in jobs.list()}
check(lst[jid]["n_pages"] == 5 and lst[jid]["n_done"] == 5, "list: n_pages, n_done")
det = jobs.detail(jid)
u1 = det["pages"][0]["units"][0]
OPT37 = {"lettering", "look", "facts", "balloon"}   # 🤖 each only when there is something to say
check(set(u1) - OPT37 == {"id", "kind", "bbox", "bubble", "src", "tr", "low", "keep", "keep_why", "fit", "scale", "font", "dir",
                          "pending", "src_read", "box", "area", "hand", "art"}
      and u1["bubble"] is True and u1["keep_why"] is None and det["pages"][0]["src"] == "001.jpg"
      and "lettering" not in u1 and "look" not in u1,
      "detail: page and unit fields (keep_why = why the piece is drawn, None when the person chose it; "
      f"hand = a text box a person added with …/addbox; the agent lettering's optional keys here: {sorted(set(u1) & OPT37)})")

# ---- refusals at create
bad = [(("t", [], [("a.png", page_png())], {"src": "ko", "dst": "ko"}), "same source and target"),
       (("t", [], [("a.png", page_png())], {"src": "xx", "dst": "ko"}), "unknown language"),
       (("t", [], [("a.png", page_png())], {"src": "ja", "dst": "en", "font": "round"}), "font of another language"),
       (("t", [], [("a.png", page_png())], {"src": "ja", "dst": "ko", "direction": "vertical"}), "direction ko does not allow"),
       (("t", [], [("a.png", page_png())], {"src": "ja", "dst": "ko", "size": 5}), "size out of range"),
       (("t", [], [("a.png", page_png())], {"src": "ko", "dst": "en", "ocr": "manga-ocr"}), "OCR engine of another language"),
       (("t", [], [("notes.txt", b"x")], {}), "no pictures in the files"),
       (("t", [], [], {}), "nothing given"),
       (("t", ["ftp://x/y"], [], {}), "not a web link"),
       # a link to this computer, a private network or a cloud's metadata service, written as an address in any form:
       # refused when the project is made (not only when it runs), with no lookup
       (("t", ["http://169.254.169.254/latest/meta-data/"], [], {}), download.PRIVATE),
       (("t", ["http://127.0.0.1:8190/x"], [], {}), download.PRIVATE),
       (("t", ["http://[::1]/x"], [], {}), download.PRIVATE),
       (("t", ["http://0.0.0.0/x"], [], {}), download.PRIVATE),
       (("t", ["http://10.1.2.3/x"], [], {}), download.PRIVATE),
       (("t", ["https://192.168.0.1/x"], [], {}), download.PRIVATE),
       (("t", ["http://2130706433/x"], [], {}), download.PRIVATE),
       (("t", ["http://0x7f.1/x"], [], {}), download.PRIVATE),
       (("t", ["http://0177.0.0.1/x"], [], {}), download.PRIVATE),
       (("t", ["http://[::ffff:10.0.0.1]/x"], [], {}), download.PRIVATE),
       (("t", ["http://localhost:8190/x"], [], {}), download.PRIVATE),
       (("t", ["http://127\u30020\u30020\u30021/x"], [], {}), download.PRIVATE),
       (("t", ["http://127\uff0e0\uff0e0\uff0e1/x"], [], {}), download.PRIVATE),
       (("t", ["http://127\uff610\uff610\uff611/x"], [], {}), download.PRIVATE),
       (("t", ["http://\uff11\uff12\uff17.0.0.1/x"], [], {}), download.PRIVATE),
       (("t", ["http://\u2460\u2461\u2466.0.0.\u2460/x"], [], {}), download.PRIVATE),
       (("t", ["http://\uff4c\uff4f\uff43\uff41\uff4c\uff48\uff4f\uff53\uff54/x"], [], {}), download.PRIVATE),
       (("t", ["http://metadata.google.internal/x"], [], {}), download.PRIVATE),
       (("t", ["https://example.com/a", "http://172.16.0.9/b"], [], {}), download.PRIVATE)]
for ok in ("https://example.com/x", "http://8.8.8.8/x", "https://[2001:4860:4860::8888]/x", "https://1.example/x"):
    try:
        download.check_link_text(ok)
        check(True, f"no lookup: {ok} may be tried")
    except ValueError as e:
        check(False, f"no lookup: {ok} may be tried ({e})")
n0 = len(os.listdir(jobs.dir))
for args, what in bad:
    try:
        jobs.create(*args)
        check(False, f"refused: {what}")
    except ValueError as e:
        check(what in ("same source and target", "unknown language", "font of another language", "direction ko does not allow",
                       "size out of range", "OCR engine of another language", "no pictures in the files", "nothing given")
              or str(e).startswith(what), f"refused: {what} ({str(e)[:70]})")
check(len(os.listdir(jobs.dir)) == n0, "a refused project leaves no folder")

# ---- options from settings; en target; ko source reader; strip
st = store.Store(cfg, "local")
st.settings.put({"targets": {"en": {"font": "en_serif"}}})
j2 = jobs.create("tall", [], [(f"{i}.png", page_png(800, 3000)) for i in range(3)], {"src": "ko", "dst": "en", "sfx": True})
o2 = jobs.read(j2)["options"]
check(o2["font"] == "en_serif" and o2["size"] == 0.9 and o2["caps"] is True and o2["sfx"] is True, "en: settings font, size 0.9, caps")
check(jobs.read(j2)["reader"] == {"rtl": False, "strip": True}, "ko source: rtl off; tall pages = a scroll strip")
j3 = jobs.create("jp", [], [("1.png", page_png())], {"src": "en", "dst": "ja"})
check(jobs.read(j3)["options"]["direction"] == "auto" and jobs.read(j3)["options"]["font"] == langs.default_font("ja"), "ja target: auto, the default Japanese font")
o_ko = jobs.resolve_options({"src": "ko", "dst": "ja"})
o_ko_rtl = jobs.resolve_options({"src": "ko", "dst": "ja", "rtl": True})
check(o_ko["rtl"] is False and o_ko_rtl["rtl"] is True and jobs.resolve_options({"src": "ja", "dst": "ko"})["rtl"] is True,
      "option rtl: the source language's direction unless given")
try:
    jobs.resolve_options({"src": "ko", "dst": "ja", "rtl": "yes"})
    check(False, "rtl must be a bool")
except ValueError:
    check(True, "rtl must be a bool")
# a project into a target without the honorifics option takes "drop" (the default every target carries,
# so a project built from the settings saves back) and refuses "keep" (that target has nothing to keep); where the
# target has the option, "keep" is kept. This is the local project side, next to the settings and Worker tests.
check(jobs.resolve_options({"src": "ja", "dst": "ko", "honorifics": "drop"})["honorifics"] == "drop",
      "project: ja -> ko with honorifics drop is taken (a no-op)")
check(jobs.resolve_options({"src": "ja", "dst": "zh-hans", "honorifics": "drop"})["honorifics"] == "drop",
      "project: ja -> zh-hans with honorifics drop is taken (a no-op)")
check(jobs.resolve_options({"src": "ja", "dst": "en", "honorifics": "keep"})["honorifics"] == "keep",
      "project: a target with the option keeps 'keep'")
try:
    jobs.resolve_options({"src": "ja", "dst": "ko", "honorifics": "keep"})
    check(False, "project: keep into a target without the option is refused")
except ValueError as ex:
    check("to keep" in str(ex), f"project: keep into ko is refused, naming 'keep' ({ex})")
try:
    jobs.resolve_options({"src": "ko", "dst": "zh-hant", "honorifics": "keep"})
    check(False, "project: keep into zh-hant is refused")
except ValueError as ex:
    check("to keep" in str(ex), f"project: keep into zh-hant is refused ({ex})")
check(until(j2, ("done",)) and until(j3, ("done",)), "en and ja projects done")
r2 = [r for r in fake.page_requests() if "into natural English" in r["messages"][0]["content"]]
check(r2 and "Korean comic pages" in r2[0]["messages"][0]["content"], "ko->en prompt")
p2 = FakeLLM.pieces_of(r2[0])
check([p["kind"] for p in p2] == ["bubble", "caption", "sfx"], "pieces kinds bubble / caption / sfx")
check(json.load(open(jobs.path(j2, "trans", "001.json")))["units"]["3"]["keep"] is False, "sfx on: sfx not kept")
check(jobs.zip_bytes(j3)[1] == "jp_ja.cbz", "cbz name for ja target")

# ---- waiting for the card: busy_url, then flock
fake.queue_busy = True
j4 = jobs.create("wait", [], [("1.png", page_png())], {})
check(wait_for(lambda: state(j4) == "waiting", 10) and "another program" in jobs.read(j4)["note"], "busy_url lists a job: waiting")
fake.queue_busy = False
check(until(j4, ("done",)), "queue empty again: runs to done")
fd = os.open(cfg["gpu"]["lock_file"], os.O_RDWR | os.O_CREAT)
fcntl.flock(fd, fcntl.LOCK_EX)
j5 = jobs.create("lock", [], [("1.png", page_png())], {})
check(wait_for(lambda: state(j5) == "waiting", 10), "lock file held by another program: waiting")
check(not worker_log(jobs.path(j5)), "no worker started while the lock is held")
fcntl.flock(fd, fcntl.LOCK_UN)
os.close(fd)
check(until(j5, ("done",)), "lock released: runs to done")

# ---- stop / resume; delete refused while running
os.environ["FAKE_WORKER_DELAY"] = "0.6"
j6 = jobs.create("stop", [], [(f"{i}.png", page_png()) for i in range(4)], {})
check(wait_for(lambda: state(j6) == "reading", 10), "reading")
try:
    jobs.delete(j6)
    check(False, "delete of the running project refused")
except ValueError:
    check(True, "delete of the running project refused")
jobs.stop(j6)
check(until(j6, ("stopped",), 10), "stop: stopped")
check(not os.path.exists(jobs.path(j6, "layout", "004.json")), "the worker was ended before the last page")
check(jobs.current is None and gate.holder is None, "queue and gate free after stop")
os.environ["FAKE_WORKER_DELAY"] = "0"
# a run killed in the middle of a picture write leaves a *.tmp (the final file is whole or absent): the resume drops it
for _sub, _name in (("clean", "004.png.tmp"), ("out", "004.png.tmp"), ("masks", "004_text.png.tmp")):
    _d = jobs.path(j6, _sub)
    os.makedirs(_d, exist_ok=True)
    with open(os.path.join(_d, _name), "wb") as _f:
        _f.write(b"half a page of an interrupted write")
_left = sum(1 for _sub in ("clean", "out", "masks") for _n in os.listdir(jobs.path(j6, _sub)) if _n.endswith(".tmp"))
check(_left == 3, f"three leftover temporary files are there before the resume ({_left})")
jobs.resume(j6)
check(until(j6, ("done",)), "resume: runs to done")
_left = sum(1 for _sub in ("clean", "out", "masks") if os.path.isdir(jobs.path(j6, _sub))
            for _n in os.listdir(jobs.path(j6, _sub)) if _n.endswith(".tmp"))
check(_left == 0, f"the resume removed every leftover .tmp ({_left} left)")
check(all(os.path.isfile(jobs.path(j6, "out", p + ".png")) for p in jobs.pages(j6)),
      "…and every page's final file is there and whole (a page file exists, or it does not)")
wait_for(lambda: jobs.current != j6, 10)   # the run has ended (its "done" is written just before the run lets go)
jobs.stop(j6)   # a finished project: nothing happens, and its next run is not stopped at once
check(state(j6) == "done" and j6 not in jobs.stop_ids, "stop of a finished project does nothing")
os.environ["FAKE_WORKER_DELAY"] = "0.5"
j6b = jobs.create("busy one", [], [("1.png", page_png()), ("2.png", page_png())], {})
wait_for(lambda: jobs.current == j6b, 10)
j6c = jobs.create("queued stop", [], [("1.png", page_png())], {})
check(j6c in jobs.queue, "second project waits in the queue")
jobs.stop(j6c)
check(state(j6c) == "stopped" and j6c not in jobs.queue and j6c not in jobs.stop_ids, "stop of a queued project: out of the queue")
os.environ["FAKE_WORKER_DELAY"] = "0"
check(until(j6b, ("done",)) and state(j6c) == "stopped", "the running one finishes; the stopped one stays stopped")

# ---- worker failure; cut-off reply; page limit
os.environ["FAKE_WORKER_FAIL"] = "inpaint"
j7 = jobs.create("fail", [], [("1.png", page_png())], {})
check(until(j7, ("failed",)) and "fake inpaint failed on purpose" in jobs.read(j7)["error"], "worker error -> failed with its text")
os.environ.pop("FAKE_WORKER_FAIL")
n_before = len(fake.page_requests())
fake.cut = 1
j8 = jobs.create("cut", [], [("1.png", page_png())], {})
check(until(j8, ("done",)), "cut-off reply: project done")
t8 = json.load(open(jobs.path(j8, "trans", "001.json")))["units"]
check(len(fake.page_requests()) - n_before == 2 and all(t8[k]["tr"] for k in ("1", "2", "3")), "cut-off reply asked again; all lines")
check(fake.page_requests()[-1]["max_tokens"] == 6000, "the retry has 6000 tokens of room")
jobs.max_pages = 2
j9 = jobs.create("many", [], [(f"{i}.png", page_png()) for i in range(3)], {})
check(until(j9, ("failed",)) and "split the project" in jobs.read(j9)["error"], "more pages than limits.max_pages: failed")
jobs.max_pages = 300

# ---- vlm reading
j10 = jobs.create("vlm", [], [("1.png", page_png()), ("2.png", page_png())], {"src": "ja", "dst": "en", "ocr": "vlm"})
check(until(j10, ("done",)), "vlm project done")
lay = json.load(open(jobs.path(j10, "layout", "001.json"), encoding="utf-8"))
check(lay["ocr_pending"] is False and lay["units"][0]["src"] == "よみ1よみ2" and lay["blocks"][2]["src"] == "よみ3",
      "vlm: blocks and units filled (ja join without space), ocr_pending cleared")
rr = [r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"]
check(len(rr) == 2 and sum(1 for p in rr[0]["messages"][1]["content"] if p["type"] == "image_url") == 4, "vlm: one request per page, a crop per block")
check(any(d.get("id") == j10 and d.get("note") == "with the translator model" and d.get("state") == "reading" for e, d in events),
      "vlm: state reading, note 'with the translator model'")
check(json.load(open(jobs.path(j10, "trans", "001.json"), encoding="utf-8"))["units"]["1"]["tr"].startswith("TR1 よみ1"),
      "the read text is translated")

# ---- text blocks the OCR was unsure of are read again by the translator model (with the OCR's reading as a hint)
os.environ["FAKE_WORKER_DOUBT"] = "2,3"
n_read = len([r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"])
jd = jobs.create("doubt", [], [("1.png", page_png())], {"src": "en", "dst": "ko"})
check(until(jd, ("done",)), "doubt project done")
del os.environ["FAKE_WORKER_DOUBT"]
lay = json.load(open(jobs.path(jd, "layout", "001.json"), encoding="utf-8"))
bl = {b["id"]: b for b in lay["blocks"]}
check(bl[2]["src"] == "よみ2" and bl[2]["src_ocr"] == "TEST 2" and bl[2].get("reread") is True and "doubt" not in bl[2]
      and bl[1]["src"] == "TEST 1" and "reread" not in bl[1], "doubt: only the marked blocks get the model's reading; the OCR's is kept as src_ocr")
check(lay["units"][0]["src"] == "TEST 1 よみ2" and lay["units"][1]["src"] == "よみ3", "doubt: the units' text is rebuilt")
rr = [r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"][n_read:]
parts = rr[0]["messages"][1]["content"] if rr else []
check(len(rr) == 1 and sum(1 for p in parts if p["type"] == "image_url") == 2
      and any(p.get("text", "").startswith('Block 2 (the OCR read: "TEST 2")') for p in parts if p["type"] == "text")
      and "what an OCR program read" in rr[0]["messages"][0]["content"], "doubt: one request, a crop per marked block, with the OCR's reading")
check(any(d.get("id") == jd and d.get("note") == "unsure text again, with the translator model" for e, d in events), "doubt: its own note while reading")
check(json.load(open(jobs.path(jd, "trans", "001.json"), encoding="utf-8"))["units"]["2"]["tr"].startswith("TR2 よみ3"), "doubt: the new reading is what gets translated")
jobs.llm.vision = False
os.environ["FAKE_WORKER_DOUBT"] = "2"
jd2 = jobs.create("doubt2", [], [("1.png", page_png())], {"src": "en", "dst": "ko"})
check(until(jd2, ("done",)), "doubt without a model that takes pictures: done")
del os.environ["FAKE_WORKER_DOUBT"]
jobs.llm.vision = True
b2 = json.load(open(jobs.path(jd2, "layout", "001.json"), encoding="utf-8"))["blocks"][1]
check(b2["src"] == "TEST 2" and b2.get("doubt") is True, "… the OCR's reading stays (and stays marked)")
llm.vision = False
try:
    jobs.create("vlm2", [], [("1.png", page_png())], {"ocr": "vlm"})
    check(False, "vlm refused at create when the model takes no pictures")
except ValueError:
    check(True, "vlm refused at create when the model takes no pictures")
llm.vision = True
os.environ["FAKE_WORKER_DELAY"] = "0.4"
j11 = jobs.create("vlm3", [], [("1.png", page_png())], {"ocr": "vlm"})
llm.vision = False
check(until(j11, ("failed",)) and "vlm reader" in jobs.read(j11)["error"], "vlm pages without a vision model: clear failure")
n_pic = len(fake.page_requests())
os.environ["FAKE_WORKER_DELAY"] = "0"
j11b = jobs.create("nopic", [], [("1.png", page_png())], {})
until(j11b, ("done",))
check(all(p["type"] == "text" for p in fake.page_requests()[n_pic]["messages"][1]["content"]), "vision off: no page picture sent")
llm.vision = True

# ---- page pictures to an external translator only when the project allows them (reading stage 2 reads a vlm page
#      with that model, one request with a crop per block, so the project's own reader must stand in when it may not)
n_read0 = len([r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"])
jpic = jobs.create("picoff", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "ocr": "vlm", "picture": False})
check(until(jpic, ("failed",)), "external translator, page pictures off, vlm page: the project stops")
err = jobs.read(jpic)["error"]
check("does not allow page pictures" in err and "tools/install.py" in err and "page picture" in err,
      f"… with a message that says what to do ({err[:60]}…)")
n_read1 = len([r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"])
check(n_read1 == n_read0, "… and no page picture went to the translator (no read request at all)")
jpic2 = jobs.create("picon", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "ocr": "vlm", "picture": True})
check(until(jpic2, ("done",)), "page pictures on: the same page is read by the translator model, as before")
check(len([r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"]) == n_read0 + 1,
      "… with one read request for its blocks")
# a local translator (llm.mode not "external"): the app's own model, so the project's picture option does not apply to it.
# The stand-in plays it the way tests/test_deploy_pipeline.py does: the same fake endpoint, reached as a managed server
managed = Llm(make_cfg(root, fake.url, llm={"mode": "managed", "server_bin": "/nonexistent", "model_file": "/nonexistent"}), gate, notify)
managed.installed = lambda: True
managed.running = lambda: True
managed.start = lambda *a, **k: True
jobs_local = Jobs(cfg, managed, gate, notify, recover=False)   # a second runner on the same folder: its own projects only
jobs_local.poll = 0.1
jpic3 = jobs_local.create("localpic", [], [("1.png", page_png())], {"src": "ja", "dst": "en", "ocr": "vlm", "picture": False})
check(until_local(jpic3, ("done",)), "local translator, page pictures off: the page is read by it as before")
check(len([r for r in fake.requests if r.get("response_format", {}).get("json_schema", {}).get("name") == "page_read"]) == n_read0 + 2,
      "… one more read request; the option only guards an external endpoint")
jobs_local.shutdown()

# ---- an address, an @handle or a #tag a model alters comes back as the source prints it, before the line is stored
# the page is seeded (a layout written by hand, as the tests above do) so that its source really prints an address
_jv = jobs.create("verbatim", [], [("1.png", page_png())], {"src": "ja", "dst": "en"})
os.makedirs(jobs.path(_jv, "layout"), exist_ok=True)
_ADDR, _ADDR_BAD = "ab3cd8@example.com", "ab3cd9@example.com"
with open(jobs.path(_jv, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [
        {"id": 1, "src": f"メールは {_ADDR} です", "bbox": [10, 10, 50, 30]},
        {"id": 2, "src": "@some_one と #a-tag", "bbox": [10, 35, 50, 55]},
        {"id": 3, "src": "www.example.com を見て", "bbox": [10, 60, 50, 80]}]}, fh, ensure_ascii=False)
# the model keeps each line's sense but "localises" the token
fake.lines = {1: f"write to {_ADDR_BAD} today", 2: "@some-one and #atag", 3: "see www.example.org"}
fake.replies = 0
_res = jobs._translate_page(_jv, "001", [
    {"id": 1, "src": f"メールは {_ADDR} です"},
    {"id": 2, "src": "@some_one と #a-tag"},
    {"id": 3, "src": "www.example.com を見て"}],
    {}, "", jobs.read(_jv)["options"])
fake.lines = None
fake.replies = 0
check(_res["units"]["1"]["tr"] == f"write to {_ADDR} today",
      f"the model's changed address is put back before the line is stored ({_res['units']['1']['tr']!r})")
check(_res["units"]["2"]["tr"] == "@some_one and #a-tag",
      f"…and so is an @handle and a #tag ({_res['units']['2']['tr']!r})")
check(_res["units"]["3"]["tr"] == "see www.example.com",
      f"…and a web address ({_res['units']['3']['tr']!r})")
# a kept line ("keep original") is left as drawn: the rule touches the model's lines only
_kept = {"units": {"1": {"src": _ADDR, "tr": "kept as drawn", "keep": True}}}
_held_kept, _n = _hold_verbatim(_kept, [{"id": 1, "src": _ADDR}])
check(_kept["units"]["1"]["tr"] == "kept as drawn" and _n == 0, "a kept line is not touched")
# …and a line a person writes by hand keeps what the person wrote, even when it differs from the page
_jh = jobs.create("verbatim-hand", [], [("1.png", page_png())], {"src": "ja", "dst": "en"})
os.makedirs(jobs.path(_jh, "layout"), exist_ok=True)
os.makedirs(jobs.path(_jh, "trans"), exist_ok=True)
with open(jobs.path(_jh, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": f"メールは {_ADDR} です", "bbox": [10, 10, 50, 30]}]},
              fh, ensure_ascii=False)
with open(jobs.path(_jh, "trans", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"units": {"1": {"src": f"メールは {_ADDR} です", "tr": "a line as the person wrote it"}}, "names": {}},
              fh, ensure_ascii=False)
jobs._edit(_jh, "001", [{"id": 1, "tr": f"by hand: {_ADDR_BAD}"}])
_hand = _read(jobs.path(_jh, "trans", "001.json"))["units"]["1"]
check(_hand["tr"] == f"by hand: {_ADDR_BAD}",
      f"a hand-edited line is never rewritten by the verbatim rule ({_hand['tr']!r})")

# ---- links: a direct picture on 127.0.0.1; the flag off
# the test's own server on 127.0.0.1 stands in for the internet: that one address passes the public-address check
# (as in tests/test_download.py); every other non-public address is still refused
real_public = download._public
download._public = lambda ip: ip == "127.0.0.1" or real_public(ip)
try:
    fake.files["p1.png"] = page_png(label="dl")
    j12 = jobs.create("", [fake.url + "/files/p1.png"], [], {})
    check(jobs.read(j12)["title"].startswith("127.0.0.1"), "no title typed: the link")
    check(until(j12, ("done",)) and jobs.pages(j12) == ["001"] and jobs.read(j12)["timings"].get("download") is not None,
          "direct picture link downloaded, project done")
finally:
    download._public = real_public
check(jobs.set_links(j12, ["https://example.com/a", "https://example.com/a", ""]) == ["https://example.com/a"],
      "set_links: duplicates and blanks dropped")
for link in (fake.url + "/a", "http://192.168.0.5/a", "http://127\u30020\u30020\u30021/a", "http://localhost/a",
             "http://1\u00ad27.0.0.1/a", "http://local\u200dhost/a"):   # B.1 characters dropped as the resolver does
    try:
        jobs.set_links(j12, ["https://example.com/a", link])
        check(False, f"set_links refuses a private address ({link!r})")
    except ValueError as e:
        check(str(e) == download.PRIVATE and jobs.read(j12)["urls"] == ["https://example.com/a"],
              f"set_links refuses a private address as create does, the links stay ({link!r}: {e})")
cfg["features"]["links"] = False
for f, what in ((lambda: jobs.create("x", ["https://example.invalid/c"], [], {}), "create"),
                (lambda: jobs.set_links(j12, ["https://example.invalid/c"]), "set_links")):
    try:
        f()
        check(False, f"links off: {what} refused")
    except ValueError as e:
        check(str(e) == LINKS_OFF, f"links off: {what} refused ({e})")
cfg["features"]["links"] = True

# ---- ⏹ while the second of two links is read: "stopped" (not "failed"), and ▶ Continue reads both links, none is left out
_real_dl, _asked = download.download, []


def _two_links(url, dest, tmp, n, *a, decode=None, **kw):
    _asked.append(url)
    if url.endswith("/2") and len(_asked) == 2:
        wait_for(decode["stop"], 20)
        raise _pi_stop.Stopped()
    with open(os.path.join(dest, f"{n + 1:03d}.png"), "wb") as f:
        f.write(page_png(label=url[-1]))
    return n + 1


download.download = _two_links
try:
    j12s = jobs.create("two links", ["https://example.com/1", "https://example.com/2"], [], {})
    check(wait_for(lambda: len(_asked) == 2, 10), "the second link is being read")
    jobs.stop(j12s)
    check(until(j12s, ("stopped", "failed"), 10) and state(j12s) == "stopped",
          f"Stop while a link is read: stopped, not failed ({state(j12s)} {jobs.read(j12s).get('error')})")
    wait_for(lambda: jobs.current != j12s, 10)
    jobs.resume(j12s)
    check(until(j12s, ("done", "failed")) and state(j12s) == "done" and len(jobs.pages(j12s)) == 2,
          f"Continue after it: the pages of both links ({state(j12s)}, {jobs.pages(j12s)}, {_asked})")
    check(_asked.count("https://example.com/1") == 1, f"…and the first link, read before the Stop, is not read again ({_asked})")
    # pictures and a link in one project: the pages of both
    _asked[:] = [0, 0]
    j12f = jobs.create("files and a link", ["https://example.com/1"], [("a.png", page_png(label="up"))], {})
    check(until(j12f, ("done", "failed")) and state(j12f) == "done" and len(jobs.pages(j12f)) == 2,
          f"pictures and a link in one project: the pages of both ({state(j12f)}, {jobs.pages(j12f)})")

    # a link that fails for good does not hold the pages of the others back
    def _second_dead(url, dest, tmp, n, *a, **kw):
        if url.endswith("/2"):
            raise ValueError("the link cannot be reached")
        return _two_links(url, dest, tmp, n, *a, **kw)
    _asked[:] = [0, 0]
    download.download = _second_dead
    j12d = jobs.create("a dead link", ["https://example.com/1", "https://example.com/2"], [], {})
    check(until(j12d, ("failed",)) and jobs.read(j12d)["error"] == "the link cannot be reached", "a dead second link: failed, with its reason")
    wait_for(lambda: jobs.current != j12d, 10)
    jobs.resume(j12d)
    check(until(j12d, ("done",)) and len(jobs.pages(j12d)) == 1, f"Continue after it: the pages that came are translated ({state(j12d)})")
finally:
    download.download = _real_dl

# ---- links and ▶ Continue, further: nothing is written over, read twice or left out
def _numbered(url, dest, tmp, n, *a, **kw):
    """two pages a link; a link in _dead fails, the one in _hold breaks off after its first page"""
    _asked.append(url[-1])
    if url[-1] in _dead:
        raise ValueError("the link cannot be reached")
    for k in (1, 2):
        with open(os.path.join(dest, f"{n + k:03d}.png"), "wb") as f:
            f.write(page_png(label=f"{url[-1]}{k}"))
        if url[-1] in _hold:
            _hold.discard(url[-1])
            raise _pi_stop.Stopped()
    return n + 2


def _is(j, *want):
    """are the project's pages these pictures, in this order?"""
    have = [open(jobs.path(j, "src", p + ".png"), "rb").read() for p in jobs.pages(j)]
    return have == [page_png(label=w) for w in want]


def _again(j, *states):
    wait_for(lambda: jobs.current != j, 10)
    jobs.resume(j)
    return until(j, states or ("done",))


def _url(k):
    return f"https://example.com/{k}"


_dead, _hold = set(), {"2"}
download.download = _numbered
try:
    # ⏹ in the middle of the second link's pages, then a page of the first link deleted
    _asked.clear()
    j12g = jobs.create("a page less", [_url(1), _url(2)], [], {})
    check(until(j12g, ("stopped",)) and _is(j12g, "11", "12"), f"Stop in the middle of a link's pages: none of them stays ({jobs.pages(j12g)})")
    wait_for(lambda: jobs.current != j12g, 10)
    if len(jobs.pages(j12g)) == 2:
        jobs.delete_page(j12g, "001")
    check(_again(j12g) and _is(j12g, "12", "21", "22"), f"a page deleted before Continue: no other page is written over ({jobs.pages(j12g)}, {_asked})")
    # the app was killed (a power cut) while the second link's pages were written
    _asked.clear()
    j12k = jobs.create("a power cut", [_url(1), _url(2)], [], {}, queue=False)
    for p in ("11", "12", "21"):
        with open(jobs.path(j12k, "src", f"{len(jobs.pages(j12k)) + 1:03d}.png"), "wb") as f:
            f.write(page_png(label=p))
    jobs._set(j12k, state="downloading", links_read=[_url(1)], link_from=2)
    check(_again(j12k) and _is(j12k, "11", "12", "21", "22") and _asked == ["2"], f"a link broken off by a power cut: read anew, no page twice ({jobs.pages(j12k)}, {_asked})")
    check(jobs.read(j12k).get("links_read") is None and jobs.read(j12k).get("link_from") is None, "...and the project knows that its links are all read")
    # a dead link between two good ones; a dead last one: the scroll strip is still looked for
    _asked.clear()
    _dead.add("2")
    j12m = jobs.create("dead in the middle", [_url(1), _url(2), _url(3)], [], {})
    check(until(j12m, ("failed",)) and _again(j12m) and _is(j12m, "11", "12", "31", "32") and _asked == ["1", "2", "3"],
          f"a dead link between two good ones: Continue reads the one after it ({state(j12m)}, {_asked})")
    j12e = jobs.create("dead at the end", [_url(1), _url(2)], [], {})
    check(until(j12e, ("failed",)) and _again(j12e) and _is(j12e, "11", "12"), "a dead last link: the pages that came")
    check(isinstance(jobs.read(j12e)["options"].get("strip"), bool), f"...and whether they are one strip is decided ({jobs.read(j12e)['options'].get('strip')})")
    # the links changed between ⏹ and ▶: the new ones are read; changed on a finished project: nothing is fetched (as before)
    _asked.clear()
    _dead.clear()
    _hold.add("2")
    j12c = jobs.create("another link", [_url(1), _url(2)], [], {})
    until(j12c, ("stopped",))
    wait_for(lambda: jobs.current != j12c, 10)
    jobs.set_links(j12c, [_url(1), _url(4)])
    check(_again(j12c) and _is(j12c, "11", "12", "41", "42"), f"a link changed before Continue: the new one is read, the first not again ({_asked})")
    _dead.add("2")
    _asked.clear()
    j12r = jobs.create("a mended link", [_url(1), _url(2)], [], {})   # (2 is dead)
    until(j12r, ("failed",))
    wait_for(lambda: jobs.current != j12r, 10)
    jobs.set_links(j12r, [_url(3)])   # the dead one's right address; the first one, read already, taken off the list
    check(_again(j12r) and _is(j12r, "11", "12", "31", "32") and _asked == ["1", "2", "3"], f"a dead link mended before Continue: read ({_asked})")
    jobs.set_links(j12c, [_url(1), _url(4), _url(5)])
    check(_again(j12c) and len(jobs.pages(j12c)) == 4 and "5" not in _asked, f"a link added to a finished project: a note, nothing is fetched ({_asked})")
    # a cover picture and a link to a scroll strip: one strip or pages is decided when all of them are there
    def _tall(url, dest, tmp, n, *a, **kw):
        for k in range(1, 4):
            Image.new("RGB", (400, 2400), (90 * k, 200, 90)).save(os.path.join(dest, f"{n + k:03d}.png"))
        return n + 3
    from PIL import Image
    download.download = _tall
    j12t = jobs.create("cover and strip", [_url(1)], [("cover.png", page_png(label="up"))], {"src": "ko", "dst": "en"}, queue=False)
    before = jobs.read(j12t)["options"].get("strip")
    jobs.resume(j12t)
    until(j12t, ("done", "failed"))
    check(before is None and jobs.read(j12t)["options"].get("strip") is True, f"a cover beside a linked scroll strip: a strip ({before}, {jobs.read(j12t)['options'].get('strip')})")
finally:
    download.download = _real_dl

# ---- path safety
for bad_id in ("..", ".", "../x", "a/b", "", "x y"):
    try:
        jobs.path(bad_id)
        check(False, f"bad id {bad_id!r} refused")
    except ValueError:
        check(True, f"bad id {bad_id!r} refused")

# ---- delete
jobs.delete(j3)
check(not os.path.exists(jobs.path(j3)), "delete removes the folder")

# ---- restart re-queues (one project cut off by the shutdown, one left half-done)
os.environ["FAKE_WORKER_DELAY"] = "0.6"
jcut = jobs.create("cut by shutdown", [], [("1.png", page_png()), ("2.png", page_png())], {})
check(wait_for(lambda: state(jcut) == "reading", 10), "a project is running")
jobs.shutdown()
os.environ["FAKE_WORKER_DELAY"] = "0"
check(state(jcut) == "reading", "shutdown leaves the running project active (not stopped)")
os.remove(jobs.path(jid, "trans", "002.json"))
os.remove(jobs.path(jid, "out", "002.png"))
jj = json.load(open(jobs.path(jid, "job.json")))
jj["state"] = "translating"
json.dump(jj, open(jobs.path(jid, "job.json"), "w"))
n_before = len(fake.page_requests())
jobs2 = Jobs(cfg, llm, gate, notify, start=False)
check(jobs2.read(jid)["state"] == "queued" and jobs2.read(jid)["note"] == "continued after a restart"
      and sorted(jobs2.queue) == sorted([jid, jcut]), "restart: unfinished projects queued again")
jobs2.poll = 0.1
jobs2.start()
check(wait_for(lambda: jobs2.read(jid)["state"] == "done" and jobs2.read(jcut)["state"] == "done", 30), "restart: both run to done")
check(len(fake.page_requests()) - n_before == 3, "restart: only the missing pages translated (1 + 2)")
jobs2.shutdown()
# the page steps below are called directly, on an app that is not shut down: a shut-down app stops every decode, the
# one that makes a step's page picture included
jobs = Jobs(cfg, llm, gate, notify, start=False, recover=False)
# ---- a page whose model split one numbered piece: every later piece holds the neighbour's line
# Made-up pieces, invented for this test. Piece 2 is a clock: the model put its digits on piece 3's line, so piece 2's own
# line has none while a neighbour prints them. The engine asks the page again and takes the answer that puts each line back
# on its piece.
_shift_units = [{"id": 1, "src": "하늘 하늘 내일 보자", "kind": "text"},
                {"id": 2, "src": "오후 2:15", "kind": "text"},
                {"id": 3, "src": "여보세요? 거기 누구세요", "kind": "text"},
                {"id": 4, "src": "새우튀김", "kind": "text"}]
_shift_opts = {"src": "ko", "dst": "zh-hant", "sfx": False}
_jid = jobs.create("shift", [], [("1.png", page_png())], _shift_opts)
fake.lines = {1: "小雨：", 2: "小雨明天見", 3: "下午 2:15", 4: "請問是誰？現在幾點"}
fake.lines_after = {1: "小雨：明天見", 2: "下午 2:15", 3: "請問是誰？現在幾點", 4: "是啊"}
fake.replies = 0
_n0 = len(fake.requests)
_res = jobs._translate_page(_jid, "001", _shift_units, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _n0 == 2, f"a shifted page is asked again (2 requests, {len(fake.requests) - _n0})")
_got = {k: _res["units"][k]["tr"] for k in _res["units"]}
check(_got == {"1": "小雨：明天見", "2": "下午 2:15", "3": "請問是誰？現在幾點", "4": "是啊"},
      f"the page's own answer is taken: every line on its own piece ({_got})")
check(all(not _res["units"][k].get("faults") for k in _res["units"]),
      "no line keeps a shift mark once the page is right")
# a page whose retry is still shifted keeps its first answer and the mark, so the lines list shows it
fake.lines_after = None
fake.replies = 0
_jid2 = jobs.create("shift2", [], [("1.png", page_png())], _shift_opts)
_n1 = len(fake.requests)
_res2 = jobs._translate_page(_jid2, "001", _shift_units, {}, "", _shift_opts, earlier=[], layer=None)
check("shift" in (_res2["units"]["2"].get("faults") or []),
      "a page the retry does not put right keeps the shift mark on the line")
check(_res2["units"]["2"]["tr"] == "小雨明天見", "…and keeps its first answer rather than a worse one")
# a right page is asked once, with no shift mark
fake.lines = {1: "小雨：明天見", 2: "下午 2:15", 3: "請問是誰？現在幾點", 4: "是啊"}
fake.lines_after = None
fake.replies = 0
_jid3 = jobs.create("shift3", [], [("1.png", page_png())], _shift_opts)
_n2 = len(fake.requests)
_res3 = jobs._translate_page(_jid3, "001", _shift_units, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _n2 == 1, f"a right page is asked once ({len(fake.requests) - _n2})")
check(all(not _res3["units"][k].get("faults") for k in _res3["units"]), "a right page carries no shift mark")

# ---- a kept line the model wrote in the source's script: asked again although it starts as "keep original"
# An unsure piece (an sfx with the option off) starts kept, and a kept line was never asked again: a Hangul syllable left in
# a Chinese line stayed, with no hint. Made-up source and line.
_kept = [{"id": 1, "src": "쿵쾅", "kind": "sfx", "low": True},
         {"id": 2, "src": "지은", "kind": "text"}]
fake.lines = {1: "砰쾅", 2: "智恩"}
fake.lines_after = {1: "砰", 2: "智恩"}
fake.replies = 0
_jid4 = jobs.create("kept", [], [("1.png", page_png())], _shift_opts)
_n3 = len(fake.requests)
_res4 = jobs._translate_page(_jid4, "001", _kept, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _n3 == 2, f"a kept line with the source's script is asked again ({len(fake.requests) - _n3})")
check(_res4["units"]["1"]["tr"] == "砰", f"the clean answer replaces it ({_res4['units']['1']['tr']!r})")
check(_res4["units"]["1"]["keep"] is True, "the keep flag stays: a kept line is still kept as drawn")
# a kept line with no fault is not asked again
_clean = [{"id": 1, "src": "ドン", "kind": "sfx", "low": True}]
fake.lines = {1: "咚"}
fake.lines_after = None
fake.replies = 0
_jid5 = jobs.create("kept2", [], [("1.png", page_png())], {"src": "ja", "dst": "zh-hans", "sfx": False})
_n4 = len(fake.requests)
_res5 = jobs._translate_page(_jid5, "001", _clean, {}, "", {"src": "ja", "dst": "zh-hans", "sfx": False},
                             earlier=[], layer=None)
check(len(fake.requests) - _n4 == 1, f"a clean kept line is asked once, not again ({len(fake.requests) - _n4})")

# ---- a clock whose own line lost its digits is a fault of the page like a shift (made-up lines, invented here)
# The model wrote the time as words, so the reader gets no clock. The page is asked again; the right answer is taken.
_clock_units = [{"id": 1, "src": "오후 9:15", "kind": "text"},
                {"id": 2, "src": "늦었네", "kind": "text"}]
fake.lines = {1: "晚上九點一刻", 2: "好晚了"}
fake.lines_after = {1: "晚上 9:15", 2: "好晚了"}
fake.replies = 0
_jidc = jobs.create("clock", [], [("1.png", page_png())], _shift_opts)
_nc = len(fake.requests)
_resc = jobs._translate_page(_jidc, "001", _clock_units, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _nc == 2, f"a clock that lost its digits is asked again ({len(fake.requests) - _nc})")
check(_resc["units"]["1"]["tr"] == "晚上 9:15", f"the answer that keeps the digits is taken ({_resc['units']['1']['tr']!r})")
check(not (_resc["units"]["1"].get("faults") or []), "no clock mark once the digits are back")
# an honest page that writes the time as words in the source too costs one request and keeps its lines
_honest = [{"id": 1, "src": "아홉 시 십오 분", "kind": "text"}]
fake.lines = {1: "九點十五分"}
fake.lines_after = None
fake.replies = 0
_jidh = jobs.create("honest", [], [("1.png", page_png())], _shift_opts)
_nh = len(fake.requests)
_resh = jobs._translate_page(_jidh, "001", _honest, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _nh == 1, f"a source that writes the time as words is no clock fault ({len(fake.requests) - _nh})")
check(_resh["units"]["1"]["tr"] == "九點十五分", "…and its line is kept")

# ---- a page that stays shifted: asked again once as a page, then the piece in question and the two beside it alone, once
fake.lines = {1: "小雨：", 2: "小雨明天見", 3: "下午 2:15", 4: "請問是誰？現在幾點"}
fake.lines_after = None
fake.replies = 0
_jid3b = jobs.create("shift-once", [], [("1.png", page_png())], _shift_opts)
_n3b = len(fake.requests)
_res3b = jobs._translate_page(_jid3b, "001", _shift_units, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _n3b == 5, f"a page that stays shifted: the page again, three pieces alone, no more ({len(fake.requests) - _n3b})")
_lines3b = [translate.tr_of(_res3b["units"][k]) for k in ("1", "2", "3", "4")]
# the page as the stand-in answered it, once: a second retry would show as a line repeated or an empty one
check(_lines3b == ["小雨：", "小雨明天見", "下午 2:15", "請問是誰？現在幾點"],
      f"…and its lines are the first answer exactly, not retried twice ({_lines3b})")
check(any("shift" in (_res3b["units"][k].get("faults") or []) for k in _res3b["units"]),
      "…and the mark stays, to be seen and fixed by hand")

# ---- a re-ask whose page has more hard faults than the first answer is not taken
_bad_page = [{"id": 1, "src": "오후 2:15", "kind": "text"}, {"id": 2, "src": "고마워", "kind": "text"}]
fake.lines = {1: "小雨明天見", 2: "謝謝"}
fake.lines_after = {1: "小雨明天見끼", 2: "謝謝끼"}   # the retry keeps the shift and adds a source-script fault
fake.replies = 0
_jid5b = jobs.create("worse", [], [("1.png", page_png())], _shift_opts)
_res5b = jobs._translate_page(_jid5b, "001", _bad_page, {}, "", _shift_opts, earlier=[], layer=None)
check(_res5b["units"]["1"]["tr"] == "小雨明天見", f"a re-ask with more hard faults is not taken ({_res5b['units']['1']['tr']!r})")

# ---- a redo of the line clears the mark (the redone answer is fresh, so an old fault mark would lie)
_mk2 = jobs.create("mark-redo", [], [("1.png", page_png())], _shift_opts)
os.makedirs(jobs.path(_mk2, "trans"), exist_ok=True)
os.makedirs(jobs.path(_mk2, "layout"), exist_ok=True)
with open(jobs.path(_mk2, "trans", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"units": {"1": {"src": "가", "tr": "一", "faults": ["shift"], "redo": True}}, "names": {}},
              fh, ensure_ascii=False)
with open(jobs.path(_mk2, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": "가", "bbox": [10, 10, 50, 30]}]}, fh, ensure_ascii=False)
fake.lines = {1: "二"}
fake.lines_after = None
fake.replies = 0
jobs._translate_lines(_mk2, "001")
with open(jobs.path(_mk2, "trans", "001.json"), encoding="utf-8") as fh:
    _after = json.load(fh)["units"]["1"]
check("faults" not in _after, f"a redone line loses its old fault mark ({_after.get('faults')})")
check(_after.get("redo") is None, "…and its redo flag")

# ---- ... but a redone line that may be another piece's (translate.doubtful) keeps the mark the new answer earned
with open(jobs.path(_mk2, "trans", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"units": {"1": {"src": "가", "tr": "一", "redo": True}}, "names": {}}, fh, ensure_ascii=False)
_page_step = jobs._translate_page
jobs._translate_page = lambda *_a, **_k: {"units": {"1": {"src": "가", "tr": "二", "keep": False, "faults": ["shift"]}}, "names": {}}
jobs._translate_lines(_mk2, "001")
jobs._translate_page = _page_step
_after = json.load(open(jobs.path(_mk2, "trans", "001.json"), encoding="utf-8"))["units"]["1"]
check(_after.get("tr") == "二" and _after.get("faults") == ["shift"], f"a redone line still in doubt is marked ({_after})")

# ---- a redo whose answer is EMPTY keeps the old line AND its marks: nothing new was said about that line
_mk3 = jobs.create("mark-empty", [], [("1.png", page_png())], _shift_opts)
os.makedirs(jobs.path(_mk3, "trans"), exist_ok=True)
os.makedirs(jobs.path(_mk3, "layout"), exist_ok=True)
with open(jobs.path(_mk3, "trans", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"units": {"1": {"src": "가", "tr": "一", "faults": ["dropped"], "redo": True}}, "names": {}},
              fh, ensure_ascii=False)
with open(jobs.path(_mk3, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": "가", "bbox": [10, 10, 50, 30]}]}, fh, ensure_ascii=False)
fake.lines = {1: ""}          # the model answers nothing for this line
fake.lines_after = None
fake.replies = 0
jobs._translate_lines(_mk3, "001")
with open(jobs.path(_mk3, "trans", "001.json"), encoding="utf-8") as fh:
    _kept = json.load(fh)["units"]["1"]
check(_kept.get("tr") == "一" and _kept.get("faults") == ["dropped"],
      f"an empty redo answer keeps the old line and its drop mark ({_kept.get('tr')!r}, {_kept.get('faults')})")

# ---- a redo reads the STORED keep (the person's), not the layout piece's default. Two halves, each of
# which was wrong the other way round before: a line the person KEPT as drawn stays unlettered and unmarked through its
# redo, and a line they UNTICKED is lettered and checked.
def _redo_with(low, keep, line):
    """One page, one line: the layout piece's `low`, the trans file's stored `keep`, the model's answer for the redo."""
    mk = jobs.create("redo-keep-%s-%s" % (low, keep), [], [("1.png", page_png())], _shift_opts)
    os.makedirs(jobs.path(mk, "trans"), exist_ok=True)
    os.makedirs(jobs.path(mk, "layout"), exist_ok=True)
    src = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
    with open(jobs.path(mk, "trans", "001.json"), "w", encoding="utf-8") as fh:
        json.dump({"units": {"1": {"src": src, "tr": "It rained at night.", "keep": keep, "redo": True}}, "names": {}},
                  fh, ensure_ascii=False)
    with open(jobs.path(mk, "layout", "001.json"), "w", encoding="utf-8") as fh:
        json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": src, "low": low, "bbox": [10, 10, 50, 30]}]},
                  fh, ensure_ascii=False)
    fake.lines = {1: line}
    fake.lines_after = {1: line, 2: ""}   # (the question by sentences: the second one gets no answer)
    fake.lines_third = {1: line, 2: ""}
    fake.replies = 0
    jobs._translate_lines(mk, "001")
    with open(jobs.path(mk, "trans", "001.json"), encoding="utf-8") as fh:
        return json.load(fh)["units"]["1"]

# (a) an ORDINARY piece (low = False, so keep_default is False) that the person KEPT as drawn: its redo must not letter it
# and must not mark it, even though the answer is one sentence short. Here the stored keep is the only thing that says so.
_a = _redo_with(False, True, "It rained at night.")
check(not _a.get("faults"),
      f"a redo of a line the person kept as drawn carries no drop mark ({_a.get('faults')})")
check(bool(_a.get("keep")) is True,
      f"…and its stored keep is left as the person set it ({_a.get('keep')})")
# (b) an UNSURE piece (low = True, kept by default) that the person UNTICKED to have it lettered: its redo is lettered
# and IS checked, so the sentence it loses is marked
_b = _redo_with(True, False, "It rained at night.")
check(_b.get("faults") == ["dropped"],
      f"a redo of a line the person unticked is checked and marked ({_b.get('faults')})")
check(_b.get("keep") is False, f"…and it is lettered ({_b.get('keep')})")

# ---- a line kept as drawn gets no drop mark: mark_dropped says nothing about a line that is never lettered
_mk4 = jobs.create("mark-keep", [], [("1.png", page_png())], _shift_opts)
os.makedirs(jobs.path(_mk4, "layout"), exist_ok=True)
with open(jobs.path(_mk4, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                                              "bbox": [10, 10, 50, 30]}]}, fh, ensure_ascii=False)
fake.lines = {1: "It rained at night.", 2: ""}   # one sentence of two, also when it is asked sentence by sentence: "dropped"
fake.lines_after = None
fake.replies = 0
# (a lettered line short of a sentence IS marked: that is the fault the mark exists for)
_res4 = jobs._translate_page(_mk4, "001", [{"id": 1, "src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다."}], {}, "",
                             _shift_opts, earlier=[], layer=None)
check(_res4["units"]["1"].get("faults") == ["dropped"],
      f"a lettered line short of a sentence carries the drop mark ({_res4['units']['1'].get('faults')})")
# …and `mark_dropped` marks nothing on a line kept as drawn: it is never lettered, so a missing sentence of it is nothing
# a person prints. The check itself says the line IS short (the mark would be truthful about the TEXT); the keep flag is
# what keeps it clear, which is the rule this test pins.
check(checks.dropped("밤에 비가 왔다. 아침에는 길이 젖어 있었다.", "It rained at night.", "ko", "en"),
      "the line itself is short of a sentence by the check's own rule (so the keep flag is what keeps it clear)")
# the same page run as a project's translation, once with the piece lettered and once with it KEPT as drawn (a piece the
# reader marked "low" is kept by default: keep_default -> True, so collect() writes keep: True and mark_dropped skips it)
def _page_with(low):
    mk = jobs.create("mark-keep-" + str(low), [], [("1.png", page_png())], _shift_opts)
    os.makedirs(jobs.path(mk, "layout"), exist_ok=True)
    src = "밤에 비가 왔다. 아침에는 길이 젖어 있었다."
    with open(jobs.path(mk, "layout", "001.json"), "w", encoding="utf-8") as fh:
        json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": src, "low": low, "bbox": [10, 10, 50, 30]}]},
                  fh, ensure_ascii=False)
    fake.lines = {1: "夜裡下雨了。"}                  # one sentence of the source's two, in the target's script
    fake.lines_after = {1: "夜裡下雨了。"}             # the line retry (if the page asks) answers the same
    fake.lines_third = {1: "夜裡下雨了。"}
    fake.replies = 0
    r = jobs._translate_page(mk, "001", [{"id": 1, "src": src, "low": low}], {}, "", _shift_opts, earlier=[], layer=None)
    return r["units"]["1"]
_lettered = _page_with(False)
check(_lettered.get("keep") is False and _lettered.get("faults") == ["dropped"],
      f"a lettered line short of a sentence is marked ({_lettered.get('keep')}, {_lettered.get('faults')})")
_kept = _page_with(True)
check(_kept.get("keep") is True and "faults" not in _kept,
      f"a kept line is not marked, though its text is just as short ({_kept.get('keep')}, {_kept.get('faults')})")
# …and the mark is not merely absent because the check said nothing: the same text lettered IS marked (above)

# ---- _retry_page's score leaves "dropped" out: a page re-ask that puts a shift right is taken even with one more line
# still short of a sentence (the page re-ask is for shift / clock; a short line is the line retry's business)
_mk5 = jobs.create("mark-retry", [], [("1.png", page_png())], _shift_opts)
os.makedirs(jobs.path(_mk5, "layout"), exist_ok=True)
with open(jobs.path(_mk5, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                                              "bbox": [10, 10, 50, 30]},
                                             {"id": 2, "src": "가", "bbox": [10, 40, 50, 60]}]}, fh, ensure_ascii=False)
# the answer in hand: line 1 is whole, line 2 holds the neighbour's piece (the shift). The new answer puts line 2 right
# and leaves line 1 one sentence short - one more hard fault, but the fault it adds is "dropped", which the page re-ask
# does not count.
_res5 = {"units": {"1": {"src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다.",
                         "tr": "It rained at night. In the morning the road was wet."},
                   "2": {"src": "가", "tr": "一"}}, "names": {}}
_ask = [{"id": 1, "src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다."}, {"id": 2, "src": "가"}]
fake.lines = {1: "It rained at night.", 2: "二"}   # the new page: line 2 right, line 1 now short of a sentence
fake.lines_after = None
fake.replies = 0
_took = jobs._retry_page(_mk5, "001", _ask, _res5, "ko", "en", _shift_opts, {}, "", None, (), [],
                         "a shifted line")
# The new answer fixes the shift (line 2 is its own translation now) and leaves line 1 short of a sentence. With
# "dropped" counted among the hard faults this is refused ("no worse" fails by one); with it left out (the rule) the
# re-ask is taken, which is what the page re-ask is for.
check(_took and _res5["units"]["2"]["tr"] == "二",
      f"a page re-ask is taken with one more line still short ({_took}, {_res5['units']['2']['tr']!r})")
# the same answer with the short line NOT short goes through either rule, so the one above is the discriminating case:
# line 1's text here is two sentences kept whole
_res6 = {"units": {"1": {"src": "밤에 비가 왔다. 아침에는 길이 젖어 있었다.", "tr": "It rained at night."},
                   "2": {"src": "가", "tr": "一"}}, "names": {}}
fake.lines = {1: "It rained at night. In the morning the road was wet.", 2: "二"}
fake.lines_after = None
fake.replies = 0
check(jobs._retry_page(_mk5, "001", _ask, _res6, "ko", "en", _shift_opts, {}, "", None, (), [], "a shifted line"),
      "a page re-ask that puts the shift right and loses nothing is taken (the control)")

# ---- the mark reaches the fit report (the chip path), and a hand edit clears it
_mk = jobs.create("mark-chip", [], [("1.png", page_png())], _shift_opts)
_tr_path = jobs.path(_mk, "trans", "001.json")
_fit_path = jobs.path(_mk, "out", "001_fit.json")
os.makedirs(os.path.dirname(_fit_path), exist_ok=True)
os.makedirs(os.path.dirname(_tr_path), exist_ok=True)
with open(_tr_path, "w", encoding="utf-8") as fh:
    json.dump({"units": {"1": {"src": "가", "tr": "一", "faults": ["shift"]}}, "names": {}}, fh, ensure_ascii=False)
with open(_fit_path, "w", encoding="utf-8") as fh:
    json.dump({"1": {"faults": ["not_erased"]}}, fh)
jobs._page_faults(_mk, "001")
with open(_fit_path, encoding="utf-8") as fh:
    _fit1 = json.load(fh)
check("shift" in (_fit1["1"].get("faults") or []), f"the shift mark reaches the lettered report ({_fit1['1'].get('faults')})")
check("not_erased" in (_fit1["1"].get("faults") or []), "…and the letterer's own fault is not lost")
# a person writes the line by hand, through the same _edit the page's Apply calls: the mark goes with it
os.makedirs(jobs.path(_mk, "layout"), exist_ok=True)
with open(jobs.path(_mk, "layout", "001.json"), "w", encoding="utf-8") as fh:
    json.dump({"w": 100, "h": 100, "units": [{"id": 1, "src": "가", "bbox": [10, 10, 50, 30]}]}, fh, ensure_ascii=False)
jobs._edit(_mk, "001", [{"id": 1, "tr": "一個人"}])
with open(_tr_path, encoding="utf-8") as fh:
    _edited = json.load(fh)["units"]["1"]
check(_edited.get("tr") == "一個人" and "faults" not in _edited,
      f"a hand edit writes the line and drops its mark ({_edited.get('faults')})")
jobs._page_faults(_mk, "001")
with open(_fit_path, encoding="utf-8") as fh:
    _fit2 = json.load(fh)
check("shift" not in (_fit2.get("1", {}).get("faults") or []), f"a hand edit clears the mark ({_fit2.get('1', {}).get('faults')})")

# ---- a line whose two readings differ much (the text finder's and the translator model's): marked when its page is translated,
# without a request of its own; not a kept line, a sound, or a line whose source a person corrected. Made-up pieces.
_rd_opts = {"src": "en", "dst": "ko", "sfx": True}
_rd = jobs.create("reading", [], [("1.png", page_png())], _rd_opts)
for _d in ("layout", "trans", "out"):
    os.makedirs(jobs.path(_rd, _d), exist_ok=True)
_rd_lay = {"w": 100, "h": 100, "units": [
    {"id": 1, "kind": "text", "src": "The harbour is closed until noon.", "src_finder": "THE HARBOUR IS CLOSED UNTIL NOON"},
    {"id": 2, "kind": "text", "src": "Bring the lantern with you.", "src_finder": "Being them on turn whose yew"},
    {"id": 3, "kind": "sfx", "src": "CRASHHHH", "src_finder": "GROSSMUM"},
    {"id": 4, "kind": "text", "low": True, "src": "Bring the lantern with you.", "src_finder": "Being them on turn whose yew"},
    {"id": 5, "kind": "text", "src": "We will wait at the gate.", "src_read": "Me wit went a tea goat.", "src_finder": "Me wit went a tea goat."},
    {"id": 6, "kind": "text", "src": "Then come back quickly.", "src_finder": "Them cone bark quirky"},
    {"id": 7, "kind": "text", "src": "A line the finder did not find."}]}
for _i, _u in enumerate(_rd_lay["units"]):
    _u["bbox"] = [10, 10 + 12 * _i, 60, 20 + 12 * _i]


def _rd_json(kind, name="001.json", put=None):
    with open(jobs.path(_rd, kind, name), "r" if put is None else "w", encoding="utf-8") as fh:
        return json.load(fh) if put is None else json.dump(put, fh, ensure_ascii=False)


def _rd_marks():
    return {k: (v.get("faults") or []) for k, v in _rd_json("trans")["units"].items() if v.get("faults")}


_rd_json("layout", put=_rd_lay)
fake.lines = {1: "항구는 정오까지 닫혀 있어요.", 2: "등불을 가져오세요.", 3: "쾅", 4: "등불을 가져오세요.", 5: "문에서 기다릴게요.",
              6: "그럼 빨리 돌아와요.", 7: "찾지 못한 대사예요."}
fake.lines_after = fake.lines_third = None   # (a Chinese third answer stood here still from the part above)
fake.replies = 0
_n0 = len(fake.requests)
jobs._translate(_rd, ["001"])
check(_rd_marks() == {"2": ["reading"], "6": ["reading"]}, f"the lines read differently twice are marked, the others not ({_rd_marks()})")
check(len(fake.requests) - _n0 == 1, f"...without a request of its own ({len(fake.requests) - _n0})")
_rd_json("out", "001_fit.json", {str(i): {"faults": ["small"] if i == 2 else []} for i in range(1, 8)})
jobs._page_faults(_rd, "001")
_rd_fit = lambda: {k: v["faults"] for k, v in _rd_json("out", "001_fit.json").items() if v.get("faults")}   # noqa: E731
check(_rd_fit() == {"2": ["small", "reading"], "6": ["reading"]}, f"the mark reaches the lettered report, beside the letterer's own ({_rd_fit()})")
for _back, _want in ((True, ["reading"]), (None, None)):   # (words the copy left out, put back from the finder's reading: read once only)
    _u8 = {"id": 8, "kind": "text", "src": "Hold my hand. What?", "src_finder": "HOLD MY HAND. WHAT?", **({"put_back": True} if _back else {})}
    _got8 = {"units": {"8": {"tr": "손을 잡아. 뭐?"}}}
    mark_readings([_u8], _got8, _rd_opts)
    check(_got8["units"]["8"].get("faults") == _want, f"a line with words put back is marked, one without is not ({_got8})")
# translated again with the same source: the doubt about the source stays; a corrected source takes it off
_rd_tr = _rd_json("trans")
_rd_tr["units"]["2"]["redo"] = _rd_tr["units"]["6"]["redo"] = True
_rd_json("trans", put=_rd_tr)
jobs._translate_lines(_rd, "001")
check(_rd_marks() == {"2": ["reading"], "6": ["reading"]}, f"a line translated again from the same source keeps the mark ({_rd_marks()})")
jobs._edit(_rd, "001", [{"id": 2, "src": "Bring the lantern to me."}])
check(_rd_marks() == {"6": ["reading"]}, f"a corrected source takes the mark off ({_rd_marks()})")
check(_rd_fit() == {"6": ["reading"]}, f"...in the new report too ({_rd_fit()})")
_rd_rep = _rd_json("out", "001_fit.json")
_rd_rep["2"]["faults"] = ["small", "reading"]
_rd_json("out", "001_fit.json", _rd_rep)
jobs._page_faults(_rd, "001")
check(_rd_fit() == {"2": ["small"], "6": ["reading"]}, f"...and a mark left in a report goes, the letterer's own stays ({_rd_fit()})")
fake.replies = 0
jobs._translate(_rd, ["001"])
check(_rd_marks() == {"6": ["reading"]}, f"the page translated again: a corrected source is not doubted ({_rd_marks()})")
jobs._edit(_rd, "001", [{"id": 6, "keep": True}])
check(_rd_marks() == {}, f"a line kept as drawn loses the mark ({_rd_marks()})")
jobs._translate(_rd, ["001"])
check(_rd_json("trans")["units"]["6"].get("keep") is True and _rd_marks() == {},
      f"the page translated again: a line a person keeps stays kept, without a mark ({_rd_marks()})")
jobs._edit(_rd, "001", [{"id": 6, "keep": False}])
jobs._translate(_rd, ["001"])
jobs._edit(_rd, "001", [{"id": 6, "scale": 1.2}])
check(_rd_marks() == {"6": ["reading"]}, f"another letter size leaves it ({_rd_marks()})")
jobs._edit(_rd, "001", [{"id": 6, "tr": "그러면 얼른 와요."}])
check(_rd_marks() == {}, f"a line written by hand loses it ({_rd_marks()})")
for _what, _left in (("replace", {"6": ["reading"]}), ("edit", {})):   # ... also when the change goes over many pages
    jobs._translate(_rd, ["001"])
    jobs.edit_many(_rd, [{"page": "001", "units": [{"id": 6, "tr": "그러면 얼른 와요, " + _what}]}], what=_what, sync=True)
    check(_rd_marks() == _left, f"edits, {_what}: {_rd_marks()}")

# ---- marks alone off a balloon stay as drawn; where the finder read a word there, the line carries "Check" all the same (made-up pieces)
_rd_lay = {"w": 100, "h": 100, "bubbles": [{"bbox": [10, 82, 60, 92]}], "units": [
    {"id": 1, "kind": "text", "src": "...", "src_finder": "HARBOUR\nCLOSED"},
    {"id": 2, "kind": "text", "src": "?!", "src_finder": "I?"},
    {"id": 3, "kind": "text", "src": "...", "src_finder": "..."},
    {"id": 4, "kind": "sfx", "src": "!!", "src_finder": "CREAK"},
    {"id": 5, "kind": "text", "src": "...", "src_finder": "12:30"},
    {"id": 6, "kind": "text", "src": "...", "src_finder": "www.lantern.example"},
    {"id": 7, "kind": "text", "bubble": 0, "src": "...", "src_finder": "HARBOUR"},
    {"id": 8, "kind": "text", "src": "...", "src_finder": "HARBOUR", "keep_why": "logo"},
    {"id": 9, "kind": "text", "src": "...", "src_finder": "HARBOUR", "keep": True},
    {"id": 10, "kind": "text", "src": "..."},
    {"id": 11, "kind": "text", "src": "…", "src_finder": "No"},
    {"id": 12, "kind": "text", "src": "We will wait at the gate.", "src_finder": "WE WILL WAIT AT THE GATE"}]}
for _i, _u in enumerate(_rd_lay["units"]):
    _u["bbox"] = [10, 2 + 8 * _i, 60, 9 + 8 * _i]
_rd = jobs.create("marks over words", [], [("1.png", page_png())], _rd_opts)
for _d in ("layout", "trans", "out"):
    os.makedirs(jobs.path(_rd, _d), exist_ok=True)
_rd_json("layout", put=_rd_lay)
fake.lines = {**{_i: "..." for _i in range(1, 12)}, 12: "문에서 기다릴게요."}
jobs._translate(_rd, ["001"])
_rd_json("out", "001_fit.json", {"7": {"size": 9, "faults": []}, "12": {"size": 9, "faults": []}})   # (what the letterer writes: the lettered lines only)
jobs._page_faults(_rd, "001")
_rd_seen = lambda: {u["id"]: (u["keep"], (u["fit"] or {}).get("faults") or []) for u in jobs.detail(_rd)["pages"][0]["units"]}   # noqa: E731
_got = _rd_seen()
check([i for i, (_k, f) in _got.items() if f] == [1, 4, 7, 11] and all(_got[i] == (True, ["reading"]) for i in (1, 4, 11)) and _got[7] == (False, ["reading"]) and _got[12] == (False, []),
      f"marks alone where the finder read two letters or more: as drawn, with \"Check\"; not one letter, marks, a clock, an address, a logo, a person's choice, no second reading ({_got})")
check(set(_rd_json("out", "001_fit.json")) == {"7", "12"}, "... the lettered page's report stays the lettered lines' own")
_job = jobs.read(_rd)
_job["options"]["sfx"] = False
jobs._write(_rd, _job)
check(_rd_seen()[4] == (True, []) and _rd_seen()[1] == (True, ["reading"]), f"... a sound carries it only while sound effects are translated ({_rd_seen()})")
_job["options"]["sfx"] = True
jobs._write(_rd, _job)
check(_rd_seen()[4] == (True, ["reading"]), "... switched on again: there again")
jobs._edit(_rd, "001", [{"id": 1, "src": "Harbour closed"}, {"id": 4, "tr": "끼익"}, {"id": 11, "keep": False}])
_got = _rd_seen()
check(_got[1][1] == [] and _got[4][1] == [] and _got[11][0] is False, f"... gone with a corrected source and with a line written by hand; unticked, the line is lettered ({_got})")
jobs._edit(_rd, "001", [{"id": 11, "keep": True}])
check(_rd_seen()[11] == (True, []), f"... a person keeps it as drawn: no mark ({_rd_seen()[11]})")
jobs._translate(_rd, ["001"])
check(_rd_seen()[11] == (True, []) and _rd_seen()[1][1] == [], f"... also when the page is translated again ({_rd_seen()})")

# ---- a clock put right in every Latin / Cyrillic target: the re-ask that brings the digits back is taken (this is the
# case the label fault used to refuse: a clock line starts with digits and a colon). Made-up pieces.
_clock_words = {"en": ("nine fifteen", "thanks"), "es": ("las nueve y cuarto", "gracias"),
                "pt": ("nove e quinze", "obrigado"), "de": ("neun Uhr fünfzehn", "danke"),
                "ru": ("девять пятнадцать", "спасибо")}
for _dst, _want in (("en", "21:15"), ("es", "21:15"), ("pt", "21:15"), ("de", "21:15 Uhr"), ("ru", "21:15")):
    _cu = [{"id": 1, "src": "오후 9:15", "kind": "text"}, {"id": 2, "src": "고마워", "kind": "text"}]
    _words, _thx = _clock_words[_dst]
    fake.lines = {1: _words, 2: _thx}
    fake.lines_after = {1: _want, 2: _thx}
    fake.replies = 0
    _jd = jobs.create("clock-" + _dst, [], [("1.png", page_png())], {"src": "ko", "dst": _dst, "sfx": False})
    _nd = len(fake.requests)
    _rd = jobs._translate_page(_jd, "001", _cu, {}, "", {"src": "ko", "dst": _dst, "sfx": False}, earlier=[], layer=None)
    check(len(fake.requests) - _nd == 2, f"[{_dst}] a clock lost and put right costs 2 requests ({len(fake.requests) - _nd})")
    check(_rd["units"]["1"]["tr"] == _want, f"[{_dst}] the answer that brings the clock back is taken ({_rd['units']['1']['tr']!r})")
    check(not (_rd["units"]["1"].get("faults") or []), f"[{_dst}] no clock mark once the digits are back")
# a right clock page costs one request and keeps its digits (the label fault used to cost a second request here)
# a right clock page costs one request and keeps its digits (the label fault used to cost a second request here). Each
# pair is a source that writes its clock with an AM / PM word or on the 24-hour clock, into a Latin / Cyrillic target.
for _src, _dst, _clock, _other in (("ko", "en", "7:15 AM", "thanks"), ("ko", "de", "21:15 Uhr", "danke"),
                                   ("en", "ru", "21:15", "спасибо"), ("en", "es", "9:15 p. m.", "gracias")):
    _ru = [{"id": 1, "src": _clock, "kind": "text"}, {"id": 2, "src": "고마워" if _src == "ko" else "thank you", "kind": "text"}]
    fake.lines = {1: _clock, 2: _other}
    fake.lines_after = None
    fake.replies = 0
    _opts_r = {"src": _src, "dst": _dst, "sfx": False}
    _jr = jobs.create("right-" + _dst, [], [("1.png", page_png())], _opts_r)
    _nr = len(fake.requests)
    _rr = jobs._translate_page(_jr, "001", _ru, {}, "", _opts_r, earlier=[], layer=None)
    check(len(fake.requests) - _nr == 1, f"[{_src}->{_dst}] a right clock page is asked once ({len(fake.requests) - _nr})")
    check(_rr["units"]["1"]["tr"] == _clock, f"[{_src}->{_dst}] …and its digits are kept ({_rr['units']['1']['tr']!r})")

# ---- two clocks, one put right: the re-ask with fewer page faults is taken, and the clock left keeps its mark
_two = [{"id": 1, "src": "오후 9:15", "kind": "text"}, {"id": 2, "src": "오후 11:40", "kind": "text"},
        {"id": 3, "src": "고마워", "kind": "text"}]
fake.lines = {1: "晚上九點一刻", 2: "晚上十一點四十分", 3: "謝謝"}
fake.lines_after = {1: "21:15", 2: "晚上十一點四十分", 3: "謝謝"}   # one clock back, the other still in words
fake.replies = 0
_jt = jobs.create("two-clocks", [], [("1.png", page_png())], _shift_opts)
_nt = len(fake.requests)
_rt = jobs._translate_page(_jt, "001", _two, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _nt == 2, f"two clocks, one put right: one page re-ask ({len(fake.requests) - _nt})")
check(_rt["units"]["1"]["tr"] == "21:15", f"the clock that came back is taken ({_rt['units']['1']['tr']!r})")
check("clock" in (_rt["units"]["2"].get("faults") or []), "the clock still in words keeps its mark")
check(not (_rt["units"]["1"].get("faults") or []), "…and the one put right carries none")

# ---- the mark follows the line retry too: a clock line with a fault of its own is retried, and the retry answers the
# clock in words (fewer hard faults, so the answer is taken). The digits are gone now, so the mark must be there — the
# page re-ask is not the only path that can lose a clock.
_retry_clock = [{"id": 1, "src": "고마워", "kind": "text"}, {"id": 2, "src": "오후 9:15", "kind": "text"}]
# the page answer loses the clock's digits and carries a Hangul letter; the page re-ask is no better, so that answer stays and
# the line retry then fixes the Hangul letter while keeping the digits — the clock mark must go with the digits
fake.lines = {1: "謝謝", 2: "晚上九點十五分끼"}
fake.lines_after = {1: "謝謝", 2: "晚上九點十五分끼"}
fake.lines_third = {1: "謝謝", 2: "晚上 9:15"}
fake.replies = 0
_jm = jobs.create("clock-mark-after", [], [("1.png", page_png())], _shift_opts)
_nm = len(fake.requests)
_rm = jobs._translate_page(_jm, "001", _retry_clock, {}, "", _shift_opts, earlier=[], layer=None)
check(len(fake.requests) - _nm == 3, f"the page is re-asked for the clock, then its line for the fault ({len(fake.requests) - _nm})")
check(_rm["units"]["2"]["tr"] == "晚上 9:15", f"…and the answer that keeps the digits is taken ({_rm['units']['2']['tr']!r})")
check("clock" not in (_rm["units"]["2"].get("faults") or []),
      f"…and no stale clock mark is left on it ({_rm['units']['2'].get('faults')})")

# ---- a project's error as a client may read it: the CUDA / PyTorch text stays in the server log, and no absolute path
# of this computer is named in an answer (GET /api/projects/{id}, the MCP bridge)
check(_plain_error(RuntimeError("CUDA out of memory. Tried to allocate 536.00 GiB (GPU 0; 23.99 GiB total capacity)"))
      == "a page was too large for the graphics card's memory",
      "an out-of-memory error is a short plain message, not the CUDA text")
check(_plain_error(RuntimeError("torch.OutOfMemoryError: out of memory at device cuda:0"))
      == "a page was too large for the graphics card's memory", "…also as PyTorch puts it")
check(_plain_error(RuntimeError("cannot open /home/someone/data/projects/007/003.png"))
      == "cannot open 003.png", "an absolute path is cut to its last part")
check("/home/someone" not in _plain_error(RuntimeError("read /home/someone/x.png failed")),
      "…and the folders before it are gone")
check(_plain_error(RuntimeError(r"missing C:\work\pages\004.png")) == "missing 004.png", "a Windows path too")
check(_plain_error(RuntimeError("see https://example.test/a/b for why")) == "see https://example.test/a/b for why",
      "a web address is no path on this computer: left whole")
check(_plain_error(RuntimeError("the model gave no answer")) == "the model gave no answer", "an ordinary error is kept")
check(_plain_error(RuntimeError("")) == "the project failed", "an empty error still says something")
check(len(_plain_error(RuntimeError("x" * 5000))) <= 600, "a very long error is cut short")
# ---- project options take real booleans only: a client sending the string "false" must not turn a setting on
for _key in ("caps", "sfx", "picture"):
    for _bad in ("false", "0", "", "no", 0, 1):
        try:
            jobs.resolve_options({"src": "ja", "dst": "en", _key: _bad})
            check(False, f"{_key}: {_bad!r} is refused, not read as true")
        except ValueError as e:
            check(isinstance(e, ValueError), f"{_key}: {_bad!r} is refused ({str(e)})")
    _t = jobs.resolve_options({"src": "ja", "dst": "en", _key: True})[_key]
    _f = jobs.resolve_options({"src": "ja", "dst": "en", _key: False})[_key]
    check(_t is True and _f is False, f"{_key}: true and false stay real booleans ({_t!r} {_f!r})")
    _n = jobs.resolve_options({"src": "ja", "dst": "en", _key: None})[_key]
    _d = jobs.resolve_options({"src": "ja", "dst": "en"})[_key]
    check(_n is _d and isinstance(_n, bool), f"{_key}: null reads as left out, the same as the default ({_n!r})")
# ---- null = left out also against a saved setting: an agent that fills every option with null must not send page
# pictures to the external translator for a person who turned that off (saved: no pictures, sound effects on, no capitals)
_saved_get = jobs.settings
_saved = {"form": {"src": "ja", "dst": "en", "picture": False, "sfx": True}, "targets": {"en": {"caps": False}}}
jobs.settings = lambda: _saved
try:
    _want = {"caps": False, "sfx": True, "picture": False}
    for _o, _what in (({"caps": None, "sfx": None, "picture": None}, "all three null"), ({}, "all three left out")):
        _r = {k: jobs.resolve_options(_o)[k] for k in _want}
        check(_r == _want, f"{_what}: the saved settings ({_r})")
        _jn = jobs.create("saved-" + str(len(_o)), [], [("1.png", page_png())], _o, queue=False)
        _r = {k: jobs.read(_jn)["options"][k] for k in _want}
        check(_r == _want, f"{_what}: a project created so keeps them ({_r})")
        jobs.delete(_jn)
    for _key in _want:
        _n = jobs.resolve_options({_key: None})[_key]
        check(_n is _want[_key], f"{_key}: null alone reads the saved setting ({_n!r})")
        for _v in (True, False):
            check(jobs.resolve_options({_key: _v})[_key] is _v, f"{_key}: {_v} is taken as sent over the saved setting")
    # a saved value that is not a boolean (hand-edited settings.json) is not refused at create: the default instead
    _saved = {"form": {"picture": "no", "sfx": 1}, "targets": {"en": {"caps": "yes"}}}
    _r = jobs.resolve_options({"src": "ja", "dst": "en", "caps": None, "sfx": None, "picture": None})
    check((_r["caps"], _r["sfx"], _r["picture"]) == (langs.TARGETS["en"].caps, False, True),
          f"a saved value that is not a boolean gives the default ({_r['caps']!r} {_r['sfx']!r} {_r['picture']!r})")
    # the other options already read null as left out: the saved setting (or, for strip, decided from the pictures)
    _saved = {"form": {"src": "ko", "dst": "en", "model": "default"},
              "targets": {"en": {"size": 1.3}}, "sources": {"ko": {"rtl": True}}}
    _r = jobs.resolve_options({k: None for k in ("src", "dst", "font", "direction", "size", "honorifics", "ocr", "model",
                                                 "rtl", "strip")})
    check(_r["src"] == "ko" and _r["dst"] == "en" and _r["size"] == 1.3 and _r["rtl"] is True and _r["strip"] is None
          and _r["model"] == _saved["form"]["model"], f"null for every other option reads the saved setting too ({_r})")
finally:
    jobs.settings = _saved_get
# ---- two projects of the same title in the same second: the id is reserved with one atomic mkdir, so no create fails
# (this was a check-then-make: forty at once gave ten FileExistsError, and their text carried the server's own path)
_par_opts = {"src": "ja", "dst": "en"}
_par_png = page_png()
_par_ids, _par_errs, _par_lock = [], [], threading.Lock()
_par_gate = threading.Barrier(40)
def _par_create():
    _par_gate.wait()   # all forty start together, as a busy page does
    try:
        j = jobs.create("Same", [], [("p.png", _par_png)], _par_opts, queue=False)
        with _par_lock:
            _par_ids.append(j)
    except Exception as e:      # noqa: BLE001 - a failure here is the test's finding
        with _par_lock:
            _par_errs.append(e)
_par_threads = [threading.Thread(target=_par_create) for _ in range(40)]
for _t in _par_threads:
    _t.start()
for _t in _par_threads:
    _t.join()
check(not _par_errs, f"forty creates of one title in one second all succeed ({len(_par_ids)} ok, {len(_par_errs)} failed: "
                     f"{[_par_errs[0].__class__.__name__] if _par_errs else []})")
check(len(_par_ids) == 40 and len(set(_par_ids)) == 40,
      f"…with forty distinct ids ({len(set(_par_ids))} distinct of {len(_par_ids)})")
check(all(os.path.isdir(jobs.path(j, "src")) and len(jobs.pages(j)) == 1 for j in _par_ids),
      "…and every one of them has its own page")
# an explicit id that exists already is the clean error
try:
    jobs.create("Same", [], [("p.png", _par_png)], _par_opts, queue=False, jid=_par_ids[0])
    check(False, "an explicit existing id raises")
except ValueError as e:
    check(str(e) == f"a project {_par_ids[0]} exists already" and "/" not in str(e),
          f"an explicit existing id gives the clean error, no path ({str(e)!r})")
# ---- a huge number a client sends is a plain ValueError, never OverflowError (a 400-digit JSON integer is no float)
_huge = 10 ** 400
def _refused(fn, want, label):
    """A check that a value is refused with a plain ValueError: any other exception is a failure of its own, never a
    traceback that would stop the file (an OverflowError escaping here is exactly the fault these checks exist for)."""
    try:
        fn()
    except ValueError as e:
        check(want in str(e), f"{label} -> the plain message ({str(e)[:40]})")
        return
    except Exception as e:      # noqa: BLE001 - reported as the failure it is
        check(False, f"{label}: refused with {type(e).__name__}, not a plain ValueError ({str(e)[:40]})")
        return
    check(False, f"{label}: refused")


for _name, _v in (("a 400-digit integer", _huge), ("1e400 (Infinity)", float("inf")), ("NaN", float("nan"))):
    _refused(lambda: jobs.resolve_options({"src": "ja", "dst": "en", "size": _v}), "from 0.6 to 1.6",
             f"size: {_name} is refused")
    _refused(lambda: store._check_target("en", "size", _v), "from 0.6 to 1.6",
             f"the settings' size: {_name} is refused")
    try:     # frame_box answers None for a value it refuses; OverflowError here is the fault, so it is reported, not thrown
        check(frame_box([_v, 0, 100, 100], 800, 1200) is None, f"a frame box with {_name} is refused, not crashed")
    except Exception as e:      # noqa: BLE001
        check(False, f"a frame box with {_name}: {type(e).__name__}, not None ({str(e)[:40]})")
# a good number still passes
check(jobs.resolve_options({"src": "ja", "dst": "en", "size": 1.2})["size"] == 1.2, "size: a good number is taken")
check(store._check_target("en", "size", 1.2) == 1.2, "the settings' size: a good number is taken")
check(frame_box([10, 10, 100, 100], 800, 1200) == [10, 10, 100, 100], "a good frame box is taken")

# ---- an id no project's folder may have: at most 200 bytes of UTF-8 (a file name has 255, and \w takes Hangul, kana and
# Han at three bytes each), refused before anything touches the disk
for _jid, _what in (("A" * 300, "300 characters"), ("\uac00" * 70, "70 Hangul letters (210 bytes)")):
    try:
        jobs.path(_jid)
        check(False, f"{_what} is a path")
    except ValueError as e:
        check(str(e) == "bad job id", f"{_what}: no path ({e})")
check(len(jobs.path("A" * 200)) > 0 and jobs.path("A" * 200).endswith("A" * 200), "an id of exactly 200 bytes is a path")
try:
    jobs.path("A" * 201)
    check(False, "201 bytes is a path")
except ValueError:
    check(True, "201 bytes is one too many")
# our own ids stay well inside it
_own = jobs.create("byte bound", [], [("1.png", page_png())], {})
check(len(_own.encode("utf-8")) <= 200, f"a project's own id is inside the bound ({len(_own.encode('utf-8'))} bytes)")
# an explicit jid over the bound is refused at create with a plain sentence, and makes nothing
_n_before = len([d for d in os.listdir(jobs.dir) if os.path.isdir(os.path.join(jobs.dir, d))])
for _jid, _what in (("A" * 300, "300 characters"), ("\uac00" * 70, "70 Hangul letters")):
    try:
        jobs.create("too long", [], [("1.png", _par_png)], _par_opts, queue=False, jid=_jid)
        check(False, f"an explicit {_what} jid is taken")
    except ValueError as e:
        check(str(e) == 'a project id is letters, digits, "_", "-" and ".", at most 200 bytes' and jobs.dir not in str(e),
              f"an explicit {_what} jid: refused with a plain sentence ({e})")
check(len([d for d in os.listdir(jobs.dir) if os.path.isdir(os.path.join(jobs.dir, d))]) == _n_before,
      "…and no project folder was made")
# an id with a character outside the rule is refused the same way, never with a path
for _bad in ("../escape", "a/b", "a b", ".", "..", ""):
    try:
        jobs.path(_bad)
        check(False, f"{_bad!r} is a path")
    except ValueError:
        check(True, f"{_bad!r}: no path")

# ---- a file error while the uploads are read: its reason only, never the server's own path in the sentence a page reads
_save_ref = download.save_uploads


def _save_denied(*a, **kw):
    raise OSError(28, "No space left on device", "/abs/data/users/local/projects/x/src/001.png")


download.save_uploads = _save_denied
try:
    jobs.create("denied", [], [("1.png", page_png())], {}, queue=False)
    check(False, "a file error while reading the uploads is raised")
except ValueError as e:
    check(str(e) == "could not read the files: No space left on device" and "/abs/data" not in str(e)
          and "Errno" not in str(e),
          f"an upload's file error gives its reason only, no path ({e})")
finally:
    download.save_uploads = _save_ref

# ---- a page's erase / lettering failed outside a run: the worker's own words are for the log, and what a client reads
# (the project's error, GET /api/projects/{id}) is the plain form — no CUDA text, no folder of this computer
# a project not waiting in the queue (the queue branch keeps its error for the run that follows): made without queueing
_jpf = jobs.create("page failed", [], [("1.png", page_png())], {}, queue=False)
jobs._set(_jpf, state="done")
for _err, _want in (
        ("RuntimeError: CUDA out of memory. Tried to allocate 536.00 GiB (GPU 0; 23.99 GiB total capacity)",
         "a page was too large for the graphics card's memory"),
        ("FileNotFoundError: [Errno 2] No such file or directory: '/home/someone/data/projects/007/out/001.png'",
         "No such file or directory: '001.png'")):
    jobs._page_failed(_jpf, "001", RuntimeError(_err))
    _stored = jobs.read(_jpf)["error"]
    check(_stored == f"page 001: {_want}" and "/home/someone" not in _stored and "CUDA" not in _stored,
          f"a failed page stores the plain error, no path and no CUDA text ({_stored!r})")
# the same for a multi-page edit lettering inside the request (Jobs._letter_now)
_jl = jobs.create("letter now", [], [("1.png", page_png())], {}, queue=False)
jobs._set(_jl, state="done")
os.environ["FAKE_WORKER_FAIL"] = "typeset"
try:
    jobs._letter_now(_jl, ["001"], None)
    check(False, "a failed lettering raises")
except Exception:
    _stored = jobs.read(_jl)["error"]
    check(_stored is not None and "lettering again:" in _stored and "failed on purpose" in _stored,
          f"a failed lettering in an edit stores the plain error ({_stored!r})")
os.environ.pop("FAKE_WORKER_FAIL", None)

# ---- a Stop during the comic check is not kept as the project's verdict: the next start checks again
from transapp import looks as _looks  # noqa: E402
from transapp import pageimport as _pi  # noqa: E402
from transapp.jobs import Stopped as _Stopped  # noqa: E402
_looks_ready_ok = lambda d: _looks_ready(d, 3, True)   # noqa: E731
check(not _looks_ready_ok({"n": 3, "skip": True, "error": "Stopped: the run was stopped"}),
      "a stored check that holds an error does not answer for the next run")
check(_looks_ready_ok({"n": 3, "skip": True}), "…while an error-free record for the same pages does")
# a Stop raised by the check's own child is re-raised, not stored as an unknown page
_orig = _looks.measure
_looks.READER.set(lambda _p: (_ for _ in ()).throw(_pi.Stopped()))
try:
    try:
        _looks.page_kind("x.png")
        check(False, "a Stop inside the child's reader is re-raised by page_kind")
    except _pi.Stopped:
        check(True, "a Stop inside the child's reader is re-raised by page_kind")
finally:
    _looks.READER.set(None)

fake.stop()
check.done()
