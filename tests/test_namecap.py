# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/namecap.py, a project name's cap: every case of tests/vectors/name_cap.json (web/namecap.js passes the same
ones, tests/test_namecap.mjs), the copies of the cap compared (the page's constants and width table, the hosted Worker's
sealed-title bound, the MCP tools' schema), and every place a name comes in on the server: create (typed: refused past the
cap, nothing made; from a file name or a link: cut at a word boundary), rename (refused, the old name kept), the headless
library, and both HTTP routes. Every name is made up. Usage: <python> tests/test_namecap.py"""
import asyncio
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root, zip_of  # noqa: E402
from transapp import headless, namecap, server  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
check = Check()
V = json.load(open(os.path.join(REPO, "tests", "vectors", "name_cap.json"), encoding="ascii"))


def read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- the shared cases
check(namecap.UNITS == V["units"] and namecap.BYTES == V["bytes"], f"the server's cap = the cases' cap ({namecap.UNITS} units, "
      f"{namecap.BYTES} bytes)")
for c in V["cases"]:
    clean = namecap.clean(c["in"])
    units, n, fits = namecap.units(clean), len(namecap.clusters(clean)), namecap.fits(clean)
    check(clean == c["clean"] and units == c["units"] and n == c["clusters"] and fits == c["fits"],
          f"{c['what']}: {units} units in {n} clusters, {'fits' if fits else 'over the cap'}"
          + ("" if units == c["units"] and n == c["clusters"] else f" (want {c['units']} in {c['clusters']})"))
for c in V["cuts"]:
    got = namecap.cut(c["in"])
    check(got == c["out"] and namecap.fits(got), f"cut: {c['what']} ({len(got)} characters)")
long_ = next(c["in"] for c in V["cases"] if c["what"] == "101 Latin letters do not")
try:
    namecap.check(long_)
    check(False, "check: a typed name past the cap is refused")
except ValueError as e:
    check(str(e) == namecap.TOO_LONG == "a project name is at most 100 characters (50 in Korean, Japanese or Chinese; "
          "a letter with its accents counts once)",
          f"check: a typed name past the cap is refused in characters, not units ({e})")

# ---------------------------------------------------------------- the copies of the cap
js = read("web/namecap.js")
m = re.search(r"const NC_UNITS = (\d+), NC_BYTES = (\d+);", js)
check(bool(m) and (int(m.group(1)), int(m.group(2))) == (namecap.UNITS, namecap.BYTES),
      "web/namecap.js has the server's cap (NC_UNITS, NC_BYTES)")
body = re.search(r"const NC_WIDE = \[(.*?)\];", js, re.S)
js_wide = tuple(int(x, 16) for x in re.findall(r"0x[0-9A-Fa-f]+", body.group(1))) if body else ()
check(js_wide == namecap.WIDE and len(js_wide) > 200, f"the page's wide-character table = the server's ({len(js_wide) // 2} ranges)")
if unicodedata.unidata_version == "15.0.0":
    mine = tuple(cp for cp in range(0x110000) if unicodedata.east_asian_width(chr(cp)) in ("W", "F"))
    flat = []
    for cp in mine:
        if flat and flat[-1] == cp - 1:
            flat[-1] = cp
        else:
            flat += [cp, cp]
    check(tuple(flat) == namecap.WIDE, "the table is Unicode 15.0's East Asian Width W and F")
for rel in ("mcp/tools.json", "web/mcp/tools.json"):
    tools = {t["name"]: t for t in json.loads(read(rel))["tools"]}
    rn, nc = tools["rename_project"], tools["new_project"]
    ok = all(t["inputSchema"]["properties"]["title"]["maxLength"] == namecap.BYTES for t in (rn, nc))
    check(ok and "at most 100 characters" in rn["description"] and "at most 100 characters" in
          nc["inputSchema"]["properties"]["title"]["description"],
          f"{rel}: rename_project / new_project say the cap, the schema bound = its bytes")
check(".mg-j-title" in read("web/style.css") and "title[:120]" not in read("transapp/jobs.py")
      and "[:120]" not in read("transapp/jobs.py"), "jobs.py: the old 120-character cut is gone")

# ---------------------------------------------------------------- the server: create, rename, headless
root = tmp_root("namecap_")
fake = FakeLLM().start()
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
cfg = make_cfg(root, fake.url)
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate, start=False)
OPTS = {"src": "ja", "dst": "en"}
PAGE = ("001.png", page_png(64, 90))
AT_CAP = "A made-up project " + "x" * 82   # 100
KO_AT_CAP = chr(0xAC00) * 50
OVER = AT_CAP + "y"
KO_OVER = chr(0xAC00) * 50 + "z"


def projects():
    return sorted(d for d in os.listdir(jobs.dir)) if os.path.isdir(jobs.dir) else []


def refused(fn, what):
    before = projects()
    try:
        fn()
        check(False, f"{what}: refused")
    except ValueError as e:
        check(str(e) == namecap.TOO_LONG and projects() == before, f"{what}: refused with the cap's sentence, nothing made")


refused(lambda: jobs.create(OVER, [], [PAGE], OPTS, queue=False), "create, a typed Latin name of 101")
refused(lambda: jobs.create(KO_OVER, [], [PAGE], OPTS, queue=False), "create, a typed name of 50 Hangul and a letter")
refused(lambda: jobs.create("a" + chr(0x301) * 600, [], [PAGE], OPTS, queue=False), "create, one letter with 600 accents (bytes)")
j1 = jobs.create("  " + AT_CAP + "\n", [], [PAGE], OPTS, queue=False)
check(jobs.read(j1)["title"] == AT_CAP, "create: a typed name at the cap is kept whole (cleaned)")
j2 = jobs.create(KO_AT_CAP, [], [PAGE], OPTS, queue=False)
check(jobs.read(j2)["title"] == KO_AT_CAP, "create: 50 Hangul are kept whole")
words = " ".join(["Made-up"] * 20)   # 159 characters
j3 = jobs.create("", [], [(words + ".cbz", zip_of({"001.png": page_png(64, 90)}))], OPTS, queue=False)
t3 = jobs.read(j3)["title"]
check(t3 == " ".join(["Made-up"] * 12) and namecap.fits(t3),
      f"create without a name: an archive's long file name is cut at a word boundary ({len(t3)} characters)")
link = "https://example.com/" + "/".join(["made-up-series"] * 12)
try:
    j4 = jobs.create("", [link], [], OPTS, queue=False)
    t4 = jobs.read(j4)["title"]
    check(t4.startswith("example.com/made-up-series") and namecap.fits(t4) and not t4.endswith("/") and len(t4) > 60,
          f"create without a name: a long link's name is cut at a boundary ({len(t4)} characters)")
except ValueError as e:
    check(False, f"create from a link: {e}")
before = jobs.read(j1)["title"]
for name, what in ((OVER, "Latin 101"), (KO_OVER, "Hangul 50 + 1"), ("\U0001F44D\U0001F3FD" * 51, "51 emoji with tones")):
    try:
        jobs.rename(j1, name)
        check(False, f"rename, {what}: refused")
    except ValueError as e:
        check(str(e) == namecap.TOO_LONG and jobs.read(j1)["title"] == before, f"rename, {what}: refused, the old name kept")
check(jobs.rename(j1, "\U0001F44D\U0001F3FD" * 50) == "\U0001F44D\U0001F3FD" * 50, "rename: 50 emoji with skin tones fit")
check(jobs.rename(j1, "a\tb\n" + chr(0x202E) + "c") == "a b c", "rename: tabs / line breaks to spaces, a bidi override taken out")
s = headless.Session(cfg) if hasattr(headless, "Session") else None
if s is not None:
    try:
        s.new([PAGE], OPTS, title=OVER)
        check(False, "headless new: a name past the cap is refused")
    except ValueError as e:
        check(str(e) == namecap.TOO_LONG, "headless new: a name past the cap is refused")
else:
    check(False, "headless.Session is there")


# ---------------------------------------------------------------- the HTTP routes
async def http():
    webdir = os.path.join(root, "web")
    os.makedirs(os.path.join(webdir, "static"), exist_ok=True)
    with open(os.path.join(webdir, "index.html"), "w") as f:
        f.write("<!doctype html><title>made-up page</title>")
    server.WEB_DIR = webdir
    app = server.make_app(make_cfg(tmp_root("namecap_http_"), fake.url))
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    base = f"http://127.0.0.1:{port}"
    try:
        async with aiohttp.ClientSession() as cs:
            def form(title):
                fd = aiohttp.FormData(default_to_multipart=True)
                fd.add_field("title", title)
                fd.add_field("urls", "")
                fd.add_field("options", json.dumps(OPTS))
                fd.add_field("pages", PAGE[1], filename=PAGE[0], content_type="application/octet-stream")
                return fd
            async with cs.post(f"{base}/api/projects", data=form(OVER)) as r:
                b = await r.json()
                check(r.status == 400 and b.get("error") == namecap.TOO_LONG, f"POST /api/projects, a name past the cap: 400 ({r.status})")
            async with cs.post(f"{base}/api/projects", json={"title": KO_OVER, "urls": [link], "options": OPTS}) as r:
                check(r.status == 400, f"POST /api/projects as JSON, 50 Hangul + 1: 400 ({r.status})")
            async with cs.get(f"{base}/api/projects") as r:
                rows = await r.json()
                rows = rows.get("jobs") if isinstance(rows, dict) else rows
                check(rows == [], "no project was made by either")
            async with cs.post(f"{base}/api/projects", data=form(AT_CAP)) as r:
                jid = (await r.json()).get("id")
                check(r.status == 200 and jid, f"POST /api/projects at the cap: made ({r.status})")
            async with cs.post(f"{base}/api/projects/{jid}/rename", json={"title": OVER}) as r:
                b = await r.json()
                check(r.status == 400 and b.get("error") == namecap.TOO_LONG, f"POST rename past the cap: 400 ({r.status})")
            async with cs.post(f"{base}/api/projects/{jid}/rename", json={"title": KO_AT_CAP}) as r:
                check(r.status == 200 and (await r.json()).get("title") == KO_AT_CAP, "POST rename, 50 Hangul: 200")
    finally:
        await runner.cleanup()


asyncio.run(http())
fake.stop()
check.done()
