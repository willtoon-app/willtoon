# SPDX-License-Identifier: AGPL-3.0-only
"""The layered PSD download (`GET …/download?what=psd`): the route, its ticket, and the writer behind it.

Made-up projects only. Each written file is read back with psd-tools: the layers' names and order, and the composite
equal to the lettered page. Also: a page over 30 000 px goes in as a PSB, `&page=` answers one bare file, a project with no
lettered page is a 409, a page without its cleaned picture is left out and named in MISSING.txt, and a client that goes
away stops the build and leaves no file behind.

Usage: <python> tests/test_psd_route.py
"""
import io
import json
import os
import sys
import threading
import time
import urllib.parse
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402
from psd_tools import PSDImage  # noqa: E402

from tests.fake_llm import Check, FakeLLM, make_cfg, tmp_root  # noqa: E402
from transapp import psdout, server  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, NotReady  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("psdroute_")
cfg = make_cfg(root, "http://127.0.0.1:9")


def png(color=(20, 40, 60), w=40, h=60):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def make_project(jobs, jid, pages, lines=None, clean=True, lettered=True):
    """A made-up project written straight into jobs' folder, as test_script_export's make_project does: src / out /
    clean / layout / trans / masks, one balloon a line, numbered as the page shows."""
    lines = lines or {}
    ch = jobs.path(jid)
    for d in ("src", "out", "layout", "trans", "clean", "masks"):
        os.makedirs(os.path.join(ch, d), exist_ok=True)
    with open(os.path.join(ch, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "title": "Made-up project", "state": "done",
                   "options": {"src": "ja", "dst": "ko"}}, f)
    for p in pages:
        with open(os.path.join(ch, "src", p + ".png"), "wb") as f:
            f.write(png((200, 30, 30)))
        if lettered:
            with open(os.path.join(ch, "out", p + ".png"), "wb") as f:
                f.write(png((30, 200, 30)))
        if clean:
            with open(os.path.join(ch, "clean", p + ".png"), "wb") as f:
                f.write(png((240, 240, 240)))
        units, tr = [], {}
        for n, (kind, src, text) in enumerate(lines.get(p) or []):
            bid = n + 1
            units.append({"id": bid, "kind": kind, "bbox": [10, 10 + 5 * n, 20, 15 + 5 * n], "bubble": 0,
                          "blocks": [bid], "src": src})
            tr[str(bid)] = {"src": src, "tr": text}
        with open(os.path.join(ch, "layout", p + ".json"), "w", encoding="utf-8") as f:
            json.dump({"page": p, "w": 40, "h": 60, "units": units}, f)
        with open(os.path.join(ch, "trans", p + ".json"), "w", encoding="utf-8") as f:
            json.dump({"units": tr, "names": {}}, f)
        label = Image.new("I", (40, 60), 0)
        for n in range(len(units)):
            for y in range(10 + 5 * n, 15 + 5 * n):
                for x in range(10, 20):
                    label.putpixel((x, y), n + 1)
        label.save(os.path.join(ch, "masks", p + "_text.png"))
    return ch


new_jobs = lambda: Jobs(cfg, FakeLLM(), Gate(cfg), recover=False)  # noqa: E731


# ---------------------------------------------------------------- the writer alone: a page's layered file
jobs = new_jobs()
make_project(jobs, "c1", ["001", "002", "003"],
             {"001": [("bubble", "こんにちは", "안녕하세요")], "002": [("bubble", "おはよう", "좋은 아침")],
              "003": [("bubble", "おやすみ", "잘 자요")]})
buf = io.BytesIO()
name = jobs.write_psd("c1", buf)
check(name.endswith("_psd.zip"), f"the archive is named '<title>_<dst>_psd.zip' ({name})")
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    entries = sorted(z.namelist())
    check(entries == ["001.psd", "002.psd", "003.psd"], f"one layered file a page, named by the page ({entries})")
    check("MISSING.txt" not in entries, "every page had its cleaned picture: nothing is missing")
    for e in entries:
        data = z.read(e)
        d = PSDImage.open(io.BytesIO(data))
        page = e[:-4]
        names = [l.name.rstrip("\x00") for l in d]
        # bottom to top as the file stores them: the original at the bottom, then the cleaned page, then the line's group
        check(names == ["original", "cleaned", "1"],
              f"{e}: the layers are stored bottom to top — original, cleaned, the line's group ({names})")
        comp = np.array(d.composite().convert("RGB"))
        with Image.open(jobs.path("c1", "out", page + ".png")) as fin:
            check(np.array_equal(comp, np.array(fin.convert("RGB"))),
                  f"{e}: the composite is the lettered page, pixel for pixel")


# ---------------------------------------------------------------- a page is stored as it came: .jpg, .webp, … not only .png
for ext, fmt, mode in ((".jpg", "JPEG", "RGB"), (".jpeg", "JPEG", "L"), (".webp", "WEBP", "RGB"), (".gif", "GIF", "P"),
                       (".bmp", "BMP", "RGB"), (".avif", "AVIF", "RGB"), (".png", "PNG", "RGBA"), (".png", "PNG", "I;16")):
    jid = "ext" + ext[1:] + mode[0]
    make_project(jobs, jid, ["001", "002"], {"001": [("bubble", "こんにちは", "안녕하세요")]})
    for p in ("001", "002"):
        os.remove(jobs.path(jid, "src", p + ".png"))
        pic = Image.new("RGBA", (40, 60), (200, 30, 30, 255))
        pic.paste((0, 0, 0, 0) if mode == "RGBA" else (30, 30, 200, 255), (0, 30, 40, 60))   # RGBA: a see-through half
        if mode == "I;16":   # 16-bit grey: a page of a project made before the import decoded such pages
            pic = Image.fromarray((np.arange(2400, dtype=np.uint16) * 27).reshape(60, 40))
        (pic if mode == "I;16" else pic.convert(mode)).save(jobs.path(jid, "src", p + ext), fmt)
    from transapp.worker.common import load_rgb   # noqa: E402  (what the letterer reads the page as)
    for one in ("001", None):
        buf = io.BytesIO()
        jobs.write_psd(jid, buf, one=one)
        buf.seek(0)
        if one is None:
            with zipfile.ZipFile(buf) as z:
                check(sorted(z.namelist()) == ["001.psd", "002.psd"], f"{ext}: every page is in the archive ({z.namelist()})")
                buf = io.BytesIO(z.read("001.psd"))
        base = list(PSDImage.open(buf))[0]
        check(base.name.rstrip("\x00") == "original"
              and np.array_equal(np.array(base.topil().convert("RGB")), np.array(load_rgb(jobs.path(jid, "src", "001" + ext)))),
              f"{ext} ({mode}): the `original` layer is the stored page, pixel for pixel ({'one page' if one else 'the zip'})")


# ---------------------------------------------------------------- the editable text layers reach the download
# ?what=psd&text=1 asks for the same layered files with one live type layer per horizontal balloon. psd-tools' own
# accessors refuse these files ("Failed to read engine data"), so the TySh block is read raw: the text is `Txt ` and the
# orientation `Ornt`.
def tysh_of(layer):
    """(the type layer's text, its orientation) read from the raw TySh block, or None when the layer has none."""
    try:
        td = layer._record.tagged_blocks.get(b"TySh").data.text_data
    except Exception:
        return None
    txt = td.get(b"Txt ")
    v = str(getattr(txt, "value", txt) or "").rstrip("\x00")
    o = td.get(b"Ornt")
    e = getattr(o, "enum", None)
    return v, (e.decode("latin-1") if isinstance(e, bytes) else "")


def types_in(data):
    """[(the group name, the layer name, the text)] for every type layer in a written file's bytes."""
    d = PSDImage.open(io.BytesIO(data))
    out = []

    def walk(ls, group=""):
        for l in ls:
            if l.kind == "type":
                got = tysh_of(l)
                out.append((group, l.name.rstrip("\x00"), got[0] if got else None))
            elif l.is_group():
                walk(l, l.name.rstrip("\x00"))
    walk(d)
    return out


jobs_t = new_jobs()
make_project(jobs_t, "tx", ["001"],
             {"001": [("bubble", "こんにちは", "안녕하세요"), ("bubble", "おはよう", "좋은 아침")]})
# a type layer needs the size and the box the letterer left (out/<page>_fit.json), so this project has one
with open(os.path.join(jobs_t.path("tx", "out"), "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({"1": {"size": 12, "lines": 1, "dir": "h", "area": [10.0, 10.0, 20.0, 15.0]},
               "2": {"size": 12, "lines": 1, "dir": "h", "area": [10.0, 15.0, 20.0, 20.0]}}, f)
buf = io.BytesIO()
jobs_t.write_psd("tx", buf, text_layers=True)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    tx_types = types_in(z.read("001.psd"))
check(len(tx_types) == 2, f"write_psd(text_layers=True) writes a type layer per horizontal balloon ({len(tx_types)})")
check(all(t[2] for t in tx_types), f"…each carrying the translation ({[t[2] for t in tx_types]})")
check(sorted(t[0] for t in tx_types) == ["1", "2"],
      f"…each inside its own balloon's group, named by the unit's id ({[t[0] for t in tx_types]})")
buf = io.BytesIO()
jobs_t.write_psd("tx", buf)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    plain_types = types_in(z.read("001.psd"))
check(plain_types == [], f"the same project without it has no type layer ({plain_types})")

# a damaged out/<page>_fit.json through the REAL detail() — which copies the fit's area onto the
# unit that the PSD's picture layers read — never fails the export; the good balloon keeps its type layer, a damaged
# rectangle off the page is kept on the page, one that is not a number / has no room gives the damaged line no type layer.
good2 = {"size": 12, "lines": 1, "dir": "h", "area": [10.0, 15.0, 20.0, 20.0]}
for area, size, want in (([0, 0, 9e9, 9e9], 12, 2), ([-5e9, -5e9, 9e9, 9e9], 12, 2), ([0, 0, "nan", 50], 12, 1),
                         ([0, 0, float("inf"), 50], 12, 1), ("garbage", 12, 1), (["a", "b", "c", "d"], 12, 1),
                         ([30, 30, 10], 12, 1), ([20, 20, 10, 10], 12, 1), ([10.0, 10.0, 20.0, 15.0], 9e9, 1)):
    with open(os.path.join(jobs_t.path("tx", "out"), "001_fit.json"), "w", encoding="utf-8") as f:
        json.dump({"1": {"size": size, "lines": 1, "dir": "h", "area": area}, "2": good2}, f)
    u1 = jobs_t.detail("tx")["pages"][0]["units"][0]["area"]
    check(u1 is None or (0 <= u1[0] < u1[2] <= 40 and 0 <= u1[1] < u1[3] <= 60),
          f"fit area {area}: detail() gives a rectangle on the page or none ({u1})")
    for one in (None, "001"):
        buf = io.BytesIO()
        try:
            jobs_t.write_psd("tx", buf, one=one, text_layers=True)
            buf.seek(0)
            data = buf.getvalue()
            if zipfile.is_zipfile(buf):
                with zipfile.ZipFile(buf) as z:
                    data = z.read("001.psd")
            got = len(types_in(data))
        except Exception as e:
            got = f"raised {type(e).__name__}: {e}"
        check(got == want, f"fit area {area} size {size} ({'page' if one else 'project'}): the export is made with "
                           f"{want} type layer(s) ({got})")
# a fit report that is valid JSON but not an object (or holds an entry that is not one) reads as
# nothing recorded: detail() and the PSD (project and page, with and without type layers) never fail on it.
for bad in ('"nope"', "42", "true", '["x"]', '[{"area": [0, 0, 10, 10]}]',
            json.dumps({"1": "nope", "2": good2}), json.dumps({"1": 42, "2": ["x"]})):
    with open(os.path.join(jobs_t.path("tx", "out"), "001_fit.json"), "w", encoding="utf-8") as f:
        f.write(bad)
    try:
        units = jobs_t.detail("tx")["pages"][0]["units"]
        ok = all(u["area"] is None or len(u["area"]) == 4 for u in units)
    except Exception as e:
        ok = f"raised {type(e).__name__}: {e}"
    check(ok is True, f"fit file {bad[:30]}: detail() reads it as nothing recorded ({ok})")
    for one in (None, "001"):
        for text_layers in (False, True):
            try:
                jobs_t.write_psd("tx", io.BytesIO(), one=one, text_layers=text_layers)
                got = "ok"
            except Exception as e:
                got = f"raised {type(e).__name__}: {e}"
            check(got == "ok", f"fit file {bad[:30]} ({'page' if one else 'project'}, text={text_layers}): the PSD is made ({got})")
with open(os.path.join(jobs_t.path("tx", "out"), "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({"1": {"size": 12, "lines": 1, "dir": "h", "area": [10.0, 10.0, 20.0, 15.0]}, "2": good2}, f)
# a job.json that is not JSON or not an object is a project the list skips, so a direct read of it
# is "no project" too (FileNotFoundError, the API's 404), never an AttributeError from a .get() on a string (a 500).
with open(jobs_t.path("tx", "job.json"), encoding="utf-8") as f:
    tx_job = f.read()
for bad in ('"nope"', "42", "true", '["x"]', "[]", "null", "{not json"):
    with open(jobs_t.path("tx", "job.json"), "w", encoding="utf-8") as f:
        f.write(bad)
    for name, call in (("detail", lambda: jobs_t.detail("tx")), ("read", lambda: jobs_t.read("tx")),
                       ("psd", lambda: jobs_t.write_psd("tx", io.BytesIO()))):
        try:
            call()
            got = "no error"
        except FileNotFoundError:
            got = "no project"
        except Exception as e:
            got = f"raised {type(e).__name__}: {e}"
        check(got == "no project", f"job.json {bad}: {name} answers no project ({got})")
    check(all(j["id"] != "tx" for j in jobs_t.list()), f"job.json {bad}: the list skips the project")
with open(jobs_t.path("tx", "job.json"), "w", encoding="utf-8") as f:
    f.write(tx_job)
check(jobs_t.detail("tx")["id"] == "tx", "the restored job.json reads again")

# ---------------------------------------------------------------- a page over 30 000 px is a PSB
jobs2 = new_jobs()
make_project(jobs2, "tall", ["001"])
# a 40 x 30 001 page: the height alone decides the format
tall = Image.new("RGB", (40, 30001), (200, 30, 30))
tall.save(jobs2.path("tall", "src", "001.png"))
tall.save(jobs2.path("tall", "clean", "001.png"))
tall.save(jobs2.path("tall", "out", "001.png"))
del tall
buf = io.BytesIO()
jobs2.write_psd("tall", buf)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    check(z.namelist() == ["001.psb"], f"a page over 30 000 px is a .psb ({z.namelist()})")
    d = PSDImage.open(io.BytesIO(z.read("001.psb")))
    check(d.size == (40, 30001), f"the PSB is the page's size ({d.size})")

# ---------------------------------------------------------------- one page bare, with its own name
buf = io.BytesIO()
one = jobs.write_psd("c1", buf, one="002")
check(one == "002.psd", f"one page is written bare, under its own name ({one})")
buf.seek(0)
first = buf.read(4)
check(first == b"8BPS", "…and the bytes are the file itself, not a zip")
buf.seek(0)
d = PSDImage.open(buf)
check([l.name.rstrip("\x00") for l in d] == ["original", "cleaned", "1"], "…a readable PSD, in the page's order")

# a page the project does not have: no such page; a page that was never lettered: not ready
try:
    jobs.write_psd("c1", io.BytesIO(), one="999")
    check(False, "a page the project does not have is refused")
except FileNotFoundError as e:
    check("no such page" in str(e), f"a page the project does not have is refused: {e}")
jobs3 = new_jobs()
make_project(jobs3, "half", ["001", "002"], lettered=False)
os.makedirs(jobs3.path("half", "out"), exist_ok=True)
with open(jobs3.path("half", "out", "001.png"), "wb") as f:
    f.write(png((30, 200, 30)))
try:
    jobs3.write_psd("half", io.BytesIO(), one="002")
    check(False, "a page that was never lettered is not ready (409)")
except NotReady as e:
    check(e.code == "not_ready" and e.status == 409, f"a page that was never lettered is not ready: {e}")

# ---------------------------------------------------------------- a page without its cleaned picture
jobs4 = new_jobs()
make_project(jobs4, "gap", ["001", "002", "003"])
os.remove(jobs4.path("gap", "clean", "002.png"))
buf = io.BytesIO()
jobs4.write_psd("gap", buf)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    names = sorted(z.namelist())
    check(names == ["001.psd", "003.psd", "MISSING.txt"],
          f"a page without its cleaned picture is left out ({names})")
    text = z.read("MISSING.txt").decode("utf-8")
    check("002" in text and "cleaned picture" in text,
          f"MISSING.txt names it and says why: {text.splitlines()[-1]!r}")
    check("001" not in text, "…and does not name the pages that are there")

# a project with no lettered page at all: not ready
jobs5 = new_jobs()
make_project(jobs5, "fresh", ["001"], lettered=False)
try:
    jobs5.write_psd("fresh", io.BytesIO())
    check(False, "a project with no lettered page is not ready (409)")
except NotReady as e:
    check(e.status == 409, f"a project with no lettered page is not ready: {e}")

# ---------------------------------------------------------------- the page-count limit
# limits.max_psd_pages: a download of more pages is refused in words (400), never started
small = make_cfg(root + "_small", "http://127.0.0.1:9")
small = dict(small, limits=dict(small.get("limits") or {}, max_psd_pages=2))
jobs_lim = Jobs(small, FakeLLM(), Gate(small), recover=False)
make_project(jobs_lim, "many", ["001", "002", "003"])
try:
    jobs_lim.write_psd("many", io.BytesIO())
    check(False, "a download of more pages than max_psd_pages is refused")
except Exception as e:
    from transapp.jobs import TooMany
    check(isinstance(e, TooMany) and e.code == "too_many" and "more than 2" in str(e),
          f"a download of more pages than max_psd_pages is refused: {e}")
buf = io.BytesIO()
check(jobs_lim.write_psd("many", buf, one="003") == "003.psd",
      "one page still exports when the project has more pages than the limit")

# ---------------------------------------------------------------- the time limit
# limits.psd_seconds: a build that runs past it stops (504) and leaves no archive behind
slow = make_cfg(root + "_slow", "http://127.0.0.1:9")
slow = dict(slow, limits=dict(slow.get("limits") or {}, psd_seconds=0.0001))
jobs_slow = Jobs(slow, FakeLLM(), Gate(slow), recover=False)
make_project(jobs_slow, "slow", ["001", "002"])
try:
    jobs_slow.write_psd("slow", io.BytesIO())
    check(False, "a build past psd_seconds stops")
except Exception as e:
    from transapp.jobs import TooSlow
    check(isinstance(e, TooSlow) and e.status == 504, f"a build past psd_seconds stops: {e}")
after_slow = set(os.listdir(jobs_slow.user_dir))
check(not any(n.startswith("psd-out-") for n in after_slow),
      f"…and leaves no temporary folder behind ({sorted(n for n in after_slow if n.startswith('psd-out-'))})")

# ---------------------------------------------------------------- gone: the build stops, nothing is left
jobs6 = new_jobs()
make_project(jobs6, "leave", ["001", "002", "003"], {"001": [("bubble", "あ", "아")]})
seen = {"n": 0}


def gone_after_two():
    seen["n"] += 1
    return seen["n"] > 2


before = set(os.listdir(jobs6.user_dir))
try:
    jobs6.write_psd("leave", io.BytesIO(), gone=gone_after_two)
    check(False, "a client that goes away stops the build")
except Exception as e:      # picture_gate.Gone, a Busy: what matters is that it stopped and left nothing
    check(type(e).__name__ == "Gone", f"a client that goes away stops the build ({type(e).__name__})")
after = set(os.listdir(jobs6.user_dir))
check(after == before, f"…and leaves no temporary file behind ({sorted(after - before)})")

# ---------------------------------------------------------------- the route: the whole address
# the ticket rules only apply with a token configured (with none, the auth middleware lets every call through), so the
# route half of this test runs a server that has one, and sends it in the header
TOKEN = "made-up-psd-token"
H = {"Authorization": f"Bearer {TOKEN}"}


RC = make_cfg(root + "_srv", "http://127.0.0.1:9", server={"token": TOKEN})
new_server_jobs = lambda: Jobs(RC, FakeLLM(), Gate(RC), recover=False)  # noqa: E731


async def route_tests():
    rcfg = RC
    app = server.make_app(rcfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = server_thread_port = 0
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    app["jobs_for"]("local").poll = 0.1
    j = app["jobs_for"]("local")
    # the projects the route is asked about must live in the SERVER's own folder (its cfg, its users folder)
    jobs7 = new_server_jobs()
    make_project(jobs7, "c1", ["001", "002", "003"],
                 {"001": [("bubble", "こんにちは", "안녕하세요")], "002": [("bubble", "おはよう", "좋은 아침")],
                  "003": [("bubble", "おやすみ", "잘 자요")]})
    # a type layer needs the size and the box the letterer left in out/<page>_fit.json
    for _p, _n in (("001", 1), ("002", 1), ("003", 1)):
        with open(os.path.join(jobs7.path("c1", "out"), _p + "_fit.json"), "w", encoding="utf-8") as f:
            json.dump({str(_n): {"size": 12, "lines": 1, "dir": "h",
                                 "area": [10.0, 10.0, 20.0, 15.0]}}, f)
    make_project(jobs7, "fresh", ["001"], lettered=False)
    s = aiohttp.ClientSession()
    try:
        # a ticket for the psd download, then the address it gives
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd") as r:
            check(r.status == 401, f"a ticket is not minted without the header ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd", headers=H) as r:
            tk = await r.json()
        check(r.status == 200 and "what=psd" in tk.get("url", ""),
              f"a ticket for the psd download is bound to what=psd ({tk.get('url')})")
        async with s.get(base + tk["url"]) as r:
            body = await r.read()
            ctype = r.headers.get("Content-Type", "")
        check(r.status == 200 and ctype == "application/zip",
              f"GET …?what=psd&ticket=… answers a zip ({r.status} {ctype})")
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            check(sorted(z.namelist()) == ["001.psd", "002.psd", "003.psd"],
                  f"…holding the project's three pages ({sorted(z.namelist())})")
        async with s.get(base + tk["url"]) as r:
            check(r.status in (401, 403, 404), f"the same ticket twice is refused ({r.status})")
        # ---- ?text=1: the same layered files, with the editable text layers ----
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&text=1", headers=H) as r:
            tk_t = await r.json()
        check("text=1" in tk_t.get("url", ""), f"a ticket for the text-layer file carries it ({tk_t.get('url')})")
        async with s.get(base + tk_t["url"]) as r:
            body_t = await r.read()
        check(r.status == 200, f"GET …?what=psd&text=1 answers a zip ({r.status})")
        with zipfile.ZipFile(io.BytesIO(body_t)) as z:
            with_t = types_in(z.read("001.psd"))
        check(len(with_t) == 1, f"…and its pages carry the type layers ({with_t})")
        check(with_t and with_t[0][2] == "안녕하세요", f"…with the translation ({with_t})")
        # the same project without the value: the picture-only file, no type layer
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd", headers=H) as r:
            tk_p = await r.json()
        async with s.get(base + tk_p["url"]) as r:
            body_p = await r.read()
        with zipfile.ZipFile(io.BytesIO(body_p)) as z:
            without = types_in(z.read("001.psd"))
        check(without == [], f"without the value the same pages have no type layer ({without})")

        # a value the route does not serve: 400, and nothing is built
        for bad in ("0", "yes", "2", "true"):
            # with the header: the point is the route's 400, not the auth middleware's 401
            async with s.get(f"{base}/api/projects/c1/download?what=psd&text={bad}", headers=H) as r:
                check(r.status == 400, f"text={bad} is refused with 400 ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&text=0", headers=H) as r:
            check(r.status == 400, f"…and no ticket is minted for it ({r.status})")

        # a ticket minted WITH the value does not open the download without it, and the other way round
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&text=1", headers=H) as r:
            tk_with = await r.json()
        tid = urllib.parse.parse_qs(urllib.parse.urlsplit(tk_with["url"]).query)["ticket"][0]
        async with s.get(f"{base}/api/projects/c1/download?what=psd&ticket={tid}") as r:
            check(r.status in (401, 403, 404), f"a ticket for the text-layer file does not open the plain one ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd", headers=H) as r:
            tk_without = await r.json()
        tid2 = urllib.parse.parse_qs(urllib.parse.urlsplit(tk_without["url"]).query)["ticket"][0]
        async with s.get(f"{base}/api/projects/c1/download?what=psd&text=1&ticket={tid2}") as r:
            check(r.status in (401, 403, 404), f"a ticket for the plain file does not open the text-layer one ({r.status})")

        # &page= with the value: the one bare page, with its type layer
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=001&text=1", headers=H) as r:
            tk_one = await r.json()
        check("page=001" in tk_one["url"] and "text=1" in tk_one["url"],
              f"a ticket for one page with the value is bound to both ({tk_one.get('url')})")
        async with s.get(base + tk_one["url"]) as r:
            one_body = await r.read()
        check(r.status == 200 and one_body[:4] == b"8BPS", f"&page= with the value answers the file itself ({len(one_body)} B)")
        one_types = types_in(one_body)
        check(len(one_types) == 1, f"…carrying its type layer ({one_types})")
        # and that ticket does not open the same page without the value
        _tid1 = urllib.parse.parse_qs(urllib.parse.urlsplit(tk_one["url"]).query)["ticket"][0]
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=001&ticket={_tid1}") as r:
            check(r.status in (401, 403, 404), f"…and it does not open the same page without the value ({r.status})")

        # a ticket for the .cbz must not open the psd download, and the other way round
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=cbz", headers=H) as r:
            tk_cbz = await r.json()
        async with s.get(f"{base}/api/projects/c1/download?what=psd&ticket="
                         + tk_cbz["url"].split("ticket=")[1]) as r:
            check(r.status in (401, 403, 404), f"a ticket for the .cbz does not open the psd download ({r.status})")

        # &page= answers one bare file, with the picture's own type
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=002", headers=H) as r:
            tk2 = await r.json()
        check("page=002" in tk2.get("url", ""), f"a ticket for one page is bound to that page ({tk2.get('url')})")
        async with s.get(base + tk2["url"]) as r:
            body = await r.read()
            cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
            ctype = r.headers.get("Content-Type", "")
        check(r.status == 200 and body[:4] == b"8BPS", f"&page= answers the file itself, not a zip ({len(body)} B)")
        check(ctype == "image/vnd.adobe.photoshop", f"…with the picture's own type ({ctype})")
        check("002.psd" in cd, f"…named 002.psd ({cd})")

        # a ticket for page 002 does not open the whole archive, nor page 003 (the page is part of what a ticket binds:
        # without that, "This page" with an access key would quietly export the whole project)
        # (the ticket is the query's own value: splitting on "ticket=" would carry the rest of the address with it)
        def tid_of(u):
            return urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)["ticket"][0]

        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=002", headers=H) as r:
            tk_p2a = await r.json()
        async with s.get(f"{base}/api/projects/c1/download?what=psd&ticket=" + tid_of(tk_p2a["url"])) as r:
            check(r.status in (401, 403, 404), f"a one-page ticket opens no other psd download ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=002", headers=H) as r:
            tk_p2b = await r.json()
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=003&ticket=" + tid_of(tk_p2b["url"])) as r:
            check(r.status in (401, 403, 404), f"a ticket for page 002 does not open page 003 ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=002&text=1", headers=H) as r:
            tk_p2t = await r.json()
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=002&ticket=" + tid_of(tk_p2t["url"])) as r:
            check(r.status in (401, 403, 404),
                  f"a ticket for page 002 with text layers does not open the plain page 002 ({r.status})")
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd&page=003&text=1", headers=H) as r:
            tk_p3t = await r.json()
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=003&text=1&ticket=" + tid_of(tk_p3t["url"])) as r:
            check(r.status == 200, f"a ticket for its own page and text layer still opens ({r.status})")

        # a project with no lettered page: 409 with its code
        async with s.post(f"{base}/api/projects/fresh/download-ticket?what=psd", headers=H) as r:
            tk3 = await r.json()
        async with s.get(base + tk3["url"]) as r:
            b = await r.json()
        check(r.status == 409 and b.get("code") == "not_ready",
              f"a project with no lettered page: 409 not_ready ({r.status} {b.get('code')})")

        # a machine without the writing library: 501 naming the package, not a 404 (the project is there)
        import transapp.psdout as _psdout

        def _no_api():
            raise _psdout.Missing("photoshopapi", "the layered PSD / PSB export needs the PhotoshopAPI package: run "
                                                 "./install.sh (or python tools/install.py --deps)")
        real = _psdout._photoshop_api
        _psdout._photoshop_api = _no_api
        try:
            async with s.post(f"{base}/api/projects/c1/download-ticket?what=psd", headers=H) as r:
                tk4 = await r.json()
            async with s.get(base + tk4["url"]) as r:
                b = await r.json()
            check(r.status == 501 and b.get("code") == "missing_library",
                  f"a machine without PhotoshopAPI: 501 missing_library ({r.status} {b.get('code')})")
            check("PhotoshopAPI" in b.get("error", "") and "install.sh" in b.get("error", ""),
                  f"…and the sentence says what to install ({b.get('error')})")
        finally:
            _psdout._photoshop_api = real

        # a bad what / a page name that is a path: 400
        async with s.post(f"{base}/api/projects/c1/download-ticket?what=nonsense", headers=H) as r:
            check(r.status == 400, f"a ticket for another what is refused ({r.status})")
        # a page name that is a path is refused before anything is built (the token is in the header here: no ticket)
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=../x", headers=H) as r:
            b = await r.json()
        check(r.status == 400, f"a page name that is a path: 400 ({r.status})")
        # a page the project does not have: 404, it is a page name like any other
        async with s.get(f"{base}/api/projects/c1/download?what=psd&page=999", headers=H) as r:
            check(r.status == 404, f"a page the project does not have: 404 ({r.status})")

        # a page the FORMAT cannot hold (4 x 300 001): the project and the page are there, so 400 too_big, not 404
        big = Image.new("RGB", (4, 300_001), (12, 12, 12))
        ch_big = jobs7.path("tall")
        for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
            os.makedirs(os.path.join(ch_big, dd), exist_ok=True)
        for dd in ("src", "out"):
            big.save(os.path.join(ch_big, dd, "001.png"))
        with open(os.path.join(ch_big, "layout", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"page": "001", "w": 4, "h": 300_001, "units": []}, f)
        with open(os.path.join(ch_big, "trans", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"units": {}}, f)
        with open(os.path.join(ch_big, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"id": "tall", "title": "tall", "state": "done", "pages": ["001"], "options": {},
                       "created": 1, "updated": 1}, f)
        async with s.get(f"{base}/api/projects/tall/download?what=psd&page=001", headers=H) as r:
            b = await r.json()
        check(r.status == 400 and b.get("code") == "too_big",
              f"a 4 x 300 001 page is refused 400 too_big, not 404 ({r.status} {b.get('code')})")
        check("300000" in b.get("error", "") and "side" in b.get("error", "").lower(),
              f"…with its own sentence ({b.get('error')})")

        # a line id that cannot name a layer (a NUL, or 300 bytes): 400 bad_line with the sentence, not a 500
        for bad_id, label in (("a\x00b", "a NUL in the id"), ("x" * 300, "a 300-byte id")):
            jid_bad = "badline" + ("nul" if "\x00" in bad_id else "long")
            ch_bad = jobs7.path(jid_bad)
            for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
                os.makedirs(os.path.join(ch_bad, dd), exist_ok=True)
            Image.new("RGB", (40, 60), (200, 200, 200)).save(os.path.join(ch_bad, "src", "001.png"))
            Image.new("RGB", (40, 60), (200, 200, 200)).save(os.path.join(ch_bad, "out", "001.png"))
            with open(os.path.join(ch_bad, "layout", "001.json"), "w", encoding="utf-8") as f:
                json.dump({"page": "001", "w": 40, "h": 60,
                           "units": [{"id": bad_id, "kind": "bubble", "bubble": True, "area": [2, 2, 20, 10]}]}, f)
            with open(os.path.join(ch_bad, "trans", "001.json"), "w", encoding="utf-8") as f:
                json.dump({"units": {bad_id: {"src": "s", "tr": "t"}}}, f)
            with open(os.path.join(ch_bad, "job.json"), "w", encoding="utf-8") as f:
                json.dump({"id": jid_bad, "title": jid_bad, "state": "done", "pages": ["001"], "options": {},
                           "created": 1, "updated": 1}, f)
            async with s.get(f"{base}/api/projects/{jid_bad}/download?what=psd&page=001", headers=H) as r:
                b = await r.json()
            check(r.status == 400 and b.get("code") == "bad_line",
                  f"{label}: 400 bad_line, not 500 ({r.status} {b.get('code')} {str(b.get('error'))[:80]})")
            check("layer name" in b.get("error", ""),
                  f"…with the writer's own sentence ({b.get('error')})")
    finally:
        s.close()
        await runner.cleanup()


import asyncio  # noqa: E402
asyncio.run(route_tests())

# ---------------------------------------------------------------- time and memory: a 30-page 2000 x 3000 project
# Measured in a process of its own, so the figure is this build's and not the tests' above (ru_maxrss is even inherited
# across exec, which is why the number is taken in a standalone script and printed here as a fact, not asserted on).
def big_project():
    import resource
    import subprocess
    code = r"""
import os, sys, json, resource, time, io
sys.path.insert(0, os.environ["WT"])
sys.path.insert(0, os.environ["WT"])
from tests.fake_llm import make_cfg
from transapp.gpu import Gate
from transapp.jobs import Jobs
from tests.fake_llm import FakeLLM
root = os.environ["BASE"]
cfg = make_cfg(root, "http://127.0.0.1:9")
jobs = Jobs(cfg, FakeLLM(), Gate(cfg), recover=False)
w, h = 2000, 3000
import numpy as np
from PIL import Image
ch = jobs.path("big")
for d in ("src", "out", "clean", "layout", "trans", "masks"):
    os.makedirs(os.path.join(ch, d), exist_ok=True)
a = np.zeros((h, w, 3), np.uint8)
a[..., 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
a[..., 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
a[..., 2] = ((np.arange(w)[None, :] * 7) % 256).astype(np.uint8)
im = Image.fromarray(a)
json.dump({"id": "big", "title": "Made-up thirty", "state": "done",
           "options": {"src": "ja", "dst": "ko"}}, open(os.path.join(ch, "job.json"), "w"))
for n in range(1, 31):
    p = f"{n:03d}"
    im.save(os.path.join(ch, "src", p + ".png"))
    im.save(os.path.join(ch, "out", p + ".png"))
    im.save(os.path.join(ch, "clean", p + ".png"))
    units = [{"id": 1, "kind": "bubble", "bbox": [10, 10, 300, 120], "bubble": 0,
              "blocks": [1], "src": "made-up"}]
    json.dump({"page": p, "w": w, "h": h, "units": units}, open(os.path.join(ch, "layout", p + ".json"), "w"))
    json.dump({"units": {"1": {"src": "made-up", "tr": "지어낸 줄"}}, "names": {}},
              open(os.path.join(ch, "trans", p + ".json"), "w"))
del a, im
import gc
gc.collect()
before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
t = time.monotonic()
with open(os.path.join(ch, "out_big.zip"), "wb") as f:
    name = jobs.write_psd("big", f)
secs = time.monotonic() - t
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
import zipfile
with zipfile.ZipFile(os.path.join(ch, "out_big.zip")) as z:
    n_entries = len(z.namelist())
print(json.dumps({"secs": round(secs, 1), "peak": round(peak), "growth": round(peak - before),
                  "entries": n_entries, "mb": round(os.path.getsize(os.path.join(ch, "out_big.zip")) / 1048576, 1),
                  "name": name}))
"""
    env = dict(os.environ, WT=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")),
               BASE=os.path.join(root, "big30"))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    check(r.returncode == 0, f"a 30-page 2000 x 3000 project exports ({r.stderr.strip()[-300:]})")
    if r.returncode == 0:
        info = json.loads(r.stdout.strip().splitlines()[-1])
        check(info["entries"] == 30, f"…all 30 pages ({info['entries']} entries, {info['mb']} MB)")
        check(info["secs"] < 600, f"…in {info['secs']} s")
        print(f"    [fact] 30 pages at 2000x3000: {info['secs']} s, peak RSS {info['peak']} MB "
              f"(+{info['growth']} MB over the baseline), {info['mb']} MB of layered files")


big_project()

check.done()
