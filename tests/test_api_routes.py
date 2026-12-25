# SPDX-License-Identifier: AGPL-3.0-only
"""server.py through a real HTTP client (aiohttp) on 127.0.0.1: every route of CONTRACT §5 once, with the stand-in worker and
model; error shapes; upload size limit; links switched off; the token off and on (the header only, ?token= refused
everywhere; the one-time download ticket); one Server-Sent Event received; the page folder served at / and /static/.
Made-up pages only. Usage: <python> tests/test_api_routes.py"""
import asyncio
import io
import json
import os
import sys
import urllib.parse
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image, ImageChops, ImageStat  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root, zip_of  # noqa: E402
from transapp import draw, langs, server  # noqa: E402
from transapp.jobs import NOT_NOW  # noqa: E402

check = Check()
root = tmp_root("api_")
fake = FakeLLM().start()
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
webdir = os.path.join(root, "web")
os.makedirs(os.path.join(webdir, "static"))
with open(os.path.join(webdir, "index.html"), "w") as f:
    f.write("<!doctype html><title>made-up page</title>")
with open(os.path.join(webdir, "static", "app.js"), "w") as f:
    f.write("console.log('x')")
os.makedirs(os.path.join(webdir, "static", "uifonts"))
with open(os.path.join(webdir, "static", "uifonts", "made-up.woff2"), "wb") as f:
    f.write(b"wOF2 made-up")
server.WEB_DIR = webdir   # the test's own page folder (web/ of the repo is not touched)


async def start(cfg, app=None):
    app = app or server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    app["jobs_for"]("local").poll = 0.1
    return runner, app, f"http://127.0.0.1:{port}"


async def wait_state(s, base, jid, states, t=40, headers=None):
    for _ in range(int(t / 0.1)):
        async with s.get(f"{base}/api/projects/{jid}", headers=headers) as r:
            if r.status == 200 and (await r.json())["state"] in states:
                return True
        await asyncio.sleep(0.1)
    return False


def form(files, options=None, urls="", title=""):
    fd = aiohttp.FormData(default_to_multipart=True)   # as the page's FormData, also without files (never urlencoded)
    fd.add_field("title", title)
    fd.add_field("urls", urls)
    fd.add_field("options", json.dumps(options or {}))
    for name, data in files:
        fd.add_field("pages", data, filename=name, content_type="application/octet-stream")
    return fd


async def raw(base, method, path, ctype, body):
    """A request written byte for byte (a client library would refuse or clean it) -> (status, Content-Type, body text)."""
    host = base.split("//", 1)[1]
    hp = host.rsplit(":", 1)
    r, w = await asyncio.open_connection(hp[0], int(hp[1]))
    head = f"{method} {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    w.write(head.encode() + body)
    await w.drain()
    data = await r.read()
    w.close()
    head, _, text = data.decode("utf-8", "replace").partition("\r\n\r\n")
    lines = head.split("\r\n")
    ct = next((x.split(":", 1)[1].strip() for x in lines if x.lower().startswith("content-type:")), "")
    return int(lines[0].split()[1]), ct, text


def json_error(status, ct, text):
    try:
        return 400 <= status < 500 and ct.startswith("application/json") and isinstance(json.loads(text).get("error"), str)
    except ValueError:
        return False


async def open_events(s, url, headers=None):
    """Open the event stream; -> (response, reader task collecting 'event:' blocks)."""
    resp = await s.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=None, sock_read=None))
    got = []

    async def read():
        buf = ""
        async for chunk in resp.content.iter_any():
            buf += chunk.decode()
            while "\n\n" in buf:
                block, buf = buf.split("\n\n", 1)
                got.append(block)
    return resp, asyncio.create_task(read()), got


async def many_edits(s, base, jid, app, post):
    """POST /api/projects/{id}/edits (text changes over many pages, the names list): the answer's shape, the who header,
    the refusals (each writes nothing), the fixed sentence while the project is at work, the size limit; features.edits."""
    async def detail():
        async with s.get(f"{base}/api/projects/{jid}") as r:
            return await r.json()

    def line(det, page, i):
        return next(u for u in det["pages"][page]["units"] if u["id"] == i)

    def kept(det):   # what a refused call must leave alone
        return {"pages": [[(u["id"], u["tr"], u["fit"]) for u in p["units"]] + [p["v"], p["hist"]] for p in det["pages"]],
                "glossary": det.get("glossary"), "names": det.get("names"), "redo": det.get("redo"), "state": det.get("state")}

    async with s.get(base + "/api/info") as r:
        f = (await r.json())["features"]
    check(f.get("edits") is True and f.get("links") is True, f"info: features.edits is true beside the configured features ({f})")
    # the bottom bar's address (web/about.js "E-mail us"): config.toml [about] contact, a plain address only, else none
    from transapp import config as config_mod
    check(f.get("about") == {"contact": "contact@willtoon.com"}, f"info: features.about names the default [about] contact ({f.get('about')})")
    got = [config_mod.about_contact(c) for c in ({"about": {"contact": " a.b+c@x-y.example "}}, {"about": {"contact": ""}},
                                                 {"about": {"contact": "a@b"}}, {"about": {"contact": "a?subject=x@b.example"}},
                                                 {"about": {"contact": "a@b.example\n"}}, {"about": {"contact": 5}}, {})]
    check(got == ["a.b+c@x-y.example", "", "", "", "a@b.example", "", ""],
          f"[about] contact: a plain address is named (trimmed); empty, malformed, a ? / & address or a non-text value names none ({got})")
    det = await detail()
    was2 = line(det, 1, 1)["tr"]
    url = f"{base}/api/projects/{jid}/edits"
    body = {"what": "replace", "pages": [{"page": "002", "units": [{"id": 1, "tr": "바꾼 줄", "was": was2}]},
                                         {"page": "003", "units": [{"id": 2, "tr": "또 바꾼 줄", "was": "다른 글"}, {"id": 1, "tr": "셋째 쪽"}]}]}
    async with s.post(url, json=body, headers={"X-Willtoon-Who": "agent"}) as r:
        b = await r.json()
    check(r.status == 200 and b == {"pages": [{"page": "002", "lines": 1, "step": "s0001"}, {"page": "003", "lines": 1, "step": "s0001"}],
                                    "lines": 2, "skipped": [{"page": "003", "line": 2, "why": "changed"}], "lettering": "done",
                                    "names": {"v": 1, "set": {}, "off": [], "later": []}, "glossary": {}},
          f"POST edits -> pages with their steps, lines, skipped, lettering, names, glossary ({r.status} {b})")
    async with s.get(f"{base}/api/projects/{jid}/history/002") as r:
        st = (await r.json())["steps"]
    check(len(st) == 1 and st[0]["who"] == "agent" and st[0]["what"] == "replace" and st[0]["n"] == 1, f"its step: who from the header, what replace, n ({st})")
    det = await detail()
    check(line(det, 1, 1)["tr"] == "바꾼 줄" and line(det, 2, 1)["tr"] == "셋째 쪽" and line(det, 2, 2)["tr"] != "또 바꾼 줄"
          and det["state"] == "done" and "names" not in det and not any("relettering" in p for p in det["pages"]),
          "GET detail: the new lines; the skipped one as it was; done, no relettering")
    # names alone
    st, b = await post("edits", {"what": "names", "names": {"set": {"タロウ": "타로", "ハナ": None}}})
    check(st == 200 and b["pages"] == [] and b["lettering"] == "none" and b["glossary"] == {"タロウ": "타로"}
          and b["names"]["off"] == ["ハナ"] and b["names"]["set"]["タロウ"]["tr"] == "타로" and b["names"]["set"]["タロウ"]["by"] == "user",
          f"POST edits with names alone -> the list ({st} {b.get('names')})")
    det = await detail()
    check(det["glossary"] == {"タロウ": "타로"} and det["names"]["off"] == ["ハナ"], "GET detail carries glossary and names")
    # refusals: 400 with a fixed sentence, nothing written
    before = kept(det)
    ok1 = {"page": "002", "units": [{"id": 2, "tr": "쓰이면 안 되는 줄"}]}
    name1 = {"set": {"ジロウ": "지로"}}
    refusals = [
        ({}, "give pages (the lines to change) or names (changes to the proper nouns)"),
        ({"pages": [], "names": {"set": {}}}, "give pages (the lines to change) or names (changes to the proper nouns)"),
        ({"pages": [ok1], "names": name1, "page": "002"}, "send only what, pages and names"),
        ({"what": "letter", "pages": [ok1], "names": name1}, "what: replace or names"),
        ({"pages": [ok1, {"page": "009", "units": [{"id": 1, "tr": "x"}]}], "names": name1}, "no such page in this project"),
        ({"pages": [ok1, {"page": "003", "units": [{"id": 9, "tr": "x"}]}], "names": name1}, "no line 9 on this page"),
        ({"pages": [ok1, {"page": "003", "units": [{"id": 1, "tr": " "}]}], "names": name1}, "line 1: the text is empty"),
        ({"pages": [ok1, {"page": "003", "units": [{"id": 1, "tr": "x" * 2001}]}], "names": name1}, "line 1: the text is longer than 2000 characters"),
        ({"pages": [ok1, {"page": "003", "units": [{"id": 1, "tr": "x", "keep": True}]}], "names": name1}, "units: only id, tr and was"),
        ({"pages": [ok1, {"page": "003", "units": []}], "names": name1}, "units: a list of 1 to 500 lines"),
        ({"pages": [ok1, {"page": "003", "units": [{"id": i, "tr": "x"} for i in range(501)]}], "names": name1}, "units: a list of 1 to 500 lines"),
        ({"pages": [{"page": f"{i:03d}", "units": [{"id": 1, "tr": "x"}]} for i in range(501)], "names": name1},
         "pages: a list of at most 500 objects with page and units"),
        ({"pages": [ok1], "names": {"set": {"ジロウ": "지\n로"}}}, "name: 1 to 40 characters on one line"),
        ({"pages": [ok1], "names": {"set": {"ジ" * 41: "지로"}}}, "name: 1 to 40 characters on one line"),
        ({"pages": [ok1], "names": {"set": {f"이름{i}": "x" for i in range(201)}}}, "names: at most 200"),
        ({"pages": [ok1], "names": ["ジロウ"]}, 'names: an object with set ({source: reading, null or ""}) and done ([source])'),
        ([ok1], "send a JSON object"),
    ]
    for bad, want in refusals:
        async with s.post(url, json=bad) as r:
            b = await r.json()
        check(r.status == 400 and b == {"error": want}, f"POST edits refused: {want[:60]} ({r.status} {str(b)[:90]})")
    async with s.post(url, skip_auto_headers=["Content-Type"]) as r:
        check(r.status == 400 and (await r.json())["error"].startswith("give pages"), "POST edits without a body: 400")
    async with s.post(f"{base}/api/projects/20990101-000000_none/edits", json={"pages": [ok1]}) as r:
        check(r.status == 404 and await r.json() == {"error": "no project 20990101-000000_none"}, "POST edits of an unknown project: 404")
    # the size limit of every JSON route (limits.max_upload_mb, 1 MB here): the same 413 as the edit route's
    async with s.post(url, json={"pages": [{"page": "002", "units": [{"id": 2, "tr": "x", "was": "y" * 1_200_000}]}]}) as r:
        b = await r.json()
    async with s.post(f"{base}/api/projects/{jid}/edit", json={"page": "002", "units": [{"id": 2, "tr": "y" * 1_200_000}]}) as r2:
        b2 = await r2.json()
    check(r.status == 413 and b == b2 == {"error": "a file is too big: at most 1 MB per file"} and r2.status == 413,
          f"a body over the size limit: 413, as the edit route ({r.status} {b})")
    st, b = await post("edit", {"page": "002", "units": [{"id": 2, "tr": "y" * 2001}]})
    check(st == 400 and b == {"error": "line 2: the text is longer than 2000 characters"}, f"POST edit with 2001 characters: refused, not cut ({st} {b})")
    # while the project is at work: pages get the fixed sentence, names alone are taken
    J = app["jobs_for"]("local")
    J.page_work.add(jid)   # as while a request letters one of its pages
    st, b = await post("edits", {"pages": [ok1], "names": name1})
    check(st == 400 and b == {"error": NOT_NOW}, f"POST edits with pages while the project is at work: 400 with the fixed sentence ({st} {b})")
    J.page_work.discard(jid)
    check(kept(await detail()) == before, "none of the refused calls wrote a line, a name or a step")
    J.page_work.add(jid)
    st, b = await post("edits", {"names": name1})
    check(st == 200 and b["glossary"] == {"タロウ": "타로", "ジロウ": "지로"} and b["lettering"] == "none", "… names alone are taken then")
    J.page_work.discard(jid)
    st, b = await post("edits", {"names": {"set": {"ジロウ": None, "ハナ": ""}}, "pages": [{"page": "002", "units": [{"id": 2, "tr": "타로의 줄"}]}],
                                 "what": "names"})
    check(st == 200 and b["lines"] == 1 and b["glossary"] == {"タロウ": "타로"} and b["names"]["off"] == ["ジロウ"] and b["lettering"] == "done",
          f"names and pages in one call ({st} {b.get('names')})")
    async with s.get(f"{base}/api/projects/{jid}/history/002") as r:
        st = (await r.json())["steps"]
    check([(x["who"], x["what"], x["n"]) for x in st] == [("agent", "replace", 1), ("user", "names", 1)], f"a names step, by the user ({st})")
    async with s.post(f"{base}/api/projects/{jid}/history/002/undo", json={"step": st[-1]["id"]}) as r:
        u = await r.json()
    check(r.status == 200 and u["cursor"] == 1 and line(await detail(), 1, 2)["tr"] != "타로의 줄", "its step is undone by id (Undo all, page by page)")


def no_frame(r):
    """The answer tells the browser to show it in no frame, of whatever site."""
    return r.headers.getall("X-Frame-Options", []) == ["DENY"] and r.headers.getall("Content-Security-Policy", []) == ["frame-ancestors 'none'"]


async def main_open():
    cfg = make_cfg(root, fake.url, limits={"max_pages": 300, "max_upload_mb": 1})
    runner, app, base = await start(cfg)
    async with aiohttp.ClientSession() as s:
        # ---- the page
        async with s.get(base + "/") as r:
            check(r.status == 200 and "made-up page" in await r.text(), "GET / serves web/index.html")
            check(no_frame(r), "… in no other site's frame")
        async with s.get(base + "/static/app.js") as r:
            check(r.status == 200 and no_frame(r), "GET /static/* serves the page's files, in no frame")
        for path, method, want in (("/api/info", "GET", 200), ("/api/projects/20990101-000000_none", "GET", 404), ("/no-such-page", "GET", 404),
                                   ("/static/no-such-file.js", "GET", 404), ("/", "POST", 405), ("/", "HEAD", 200)):
            async with s.request(method, base + path) as r:
                check(r.status == want and no_frame(r), f"{method} {path}: {r.status}, in no frame")
        async with s.post(base + "/api/projects", headers={"Origin": "https://other.example"}) as r:
            check(r.status == 403 and no_frame(r), "… and a refused request's answer")
        async with s.get(base + "/static/uifonts/made-up.woff2") as r:
            check(r.status == 200 and r.headers.get("Content-Type") == "font/woff2",
                  f"the page's fonts are served as font/woff2 ({r.headers.get('Content-Type')})")
        # ---- info
        async with s.get(base + "/api/info") as r:
            info = await r.json()
        check(r.status == 200 and info["version"] and set(info["installed"]) == {"layout", "lama", "ocr", "llm", "finder"}, "GET /api/info")
        check(info["installed"]["finder"] is False, "info: the text finder's model files not installed here (finder false)")
        check(info["installed"]["layout"] is False and info["installed"]["ocr"]["vlm"] is True and info["installed"]["llm"] is True
              and info["installed"]["ocr"]["manga-ocr"] is False, "installed: no models yet, vlm = vision, llm external = true")
        check(len(info["pairs"]) == 210 and "ko" in info["langs"] and info["features"]["links"] is True
              and info["models"] == {"default": {"label": "fake-model", "default": True}}, "info: langs, pairs, features, models")
        # ---- fifteen languages, each read and written: 210 directions, one order
        check(list(info["langs"]) == ["en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi",
                                      "zh-hans", "zh-hant"],
              f"info: fifteen languages, English first then by ISO 639 code ({list(info['langs'])})")
        check(info["sources"] == list(langs.SRC_LANGS) == list(info["langs"]),
              "info: every language is one a project is read in, in the same order")
        check(all(info["langs"][c]["source"] for c in info["sources"]),
              "info: every read language has a source profile")
        check(all(info["langs"][c]["native"] == n for c, n in (("es", "Español"), ("pt", "Português"), ("de", "Deutsch"),
                                                             ("ru", "Русский"), ("zh-hans", "简体中文"), ("zh-hant", "繁體中文"))),
              "info: each language's own name for the pickers")
        pairs = {tuple(p) for p in info["pairs"]}
        check(len(pairs) == 210 and all(s in info["sources"] and d in info["langs"] and s != d for s, d in pairs),
              "info: every read language into each of its 14 other targets (210 directions)")
        check(pairs == {(s, d) for s in info["sources"] for d in info["langs"] if s != d},
              "info: 210 directions and no others")
        for c, want in (("es", "horizontal"), ("ru", "horizontal"), ("zh-hans", "horizontal"), ("zh-hant", "vertical")):
            t = info["langs"][c]["target"]
            check(t["direction"] == want and t["direction"] in t["directions"] and t["default_font"] in t["fonts"]
                  and t["fonts"] and len(t["css"]) == len(t["fonts"]), f"info: {c} direction {want}, fonts and css listed")
        check(info["langs"]["zh-hant"]["target"]["directions"] == ["auto", "vertical", "horizontal"]
              and info["langs"]["zh-hans"]["target"]["directions"] == ["auto", "horizontal", "vertical"],
              "info: both Chinese targets offer auto / horizontal / vertical")
        check([c for c in info["langs"] if info["langs"][c]["target"]["honorifics"]]
              == ["en", "de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi"],
              "info: the honorifics option only where the target has it (the Latin / Cyrillic targets)")
        os.makedirs(os.path.join(cfg["paths"]["models"], "koharu-layout-highres"))
        open(os.path.join(cfg["paths"]["models"], "koharu-layout-highres", "model.safetensors"), "w").close()
        os.makedirs(os.path.join(cfg["paths"]["models"], "ocr", "paddle-ko"))
        async with s.get(base + "/api/info") as r:
            inst = (await r.json())["installed"]
        check(inst["layout"] is True and inst["ocr"]["paddle-ko"] is False, "an empty OCR folder is not an installed reader")
        os.makedirs(os.path.join(cfg["paths"]["models"], "ocr", "paddle-det"))
        for part in (("paddle-ko", "inference.onnx"), ("paddle-ko", "inference.yml"), ("paddle-det", "inference.onnx")):
            open(os.path.join(cfg["paths"]["models"], "ocr", *part), "w").close()
        async with s.get(base + "/api/info") as r:
            inst = (await r.json())["installed"]
        check(inst["layout"] is True and inst["ocr"]["paddle-ko"] is True and inst["ocr"]["paddle-en"] is False, "installed follows the files")

        # ---- events: open the stream first
        ev_resp, ev_task, ev_got = await open_events(s, base + "/api/events")
        check(ev_resp.status == 200 and ev_resp.headers["Content-Type"].startswith("text/event-stream") and no_frame(ev_resp), "GET /api/events streams")

        # ---- create (multipart), list, detail
        z = zip_of({"002.png": page_png(), "001.png": page_png()})
        async with s.post(base + "/api/projects", data=form([("a.png", page_png()), ("b.zip", z)], {"src": "ja", "dst": "ko"},
                                                            title="Made-up")) as r:
            jid = (await r.json()).get("id")
        check(r.status == 200 and jid, "POST /api/projects (multipart) -> {id}")
        # a project option sent as a string is refused with the plain message (bool("false") would be true)
        for _key, _msg in (("sfx", "sfx: true (letter the sound effects too) or false"),
                           ("caps", "caps: true (letters in capitals) or false"),
                           ("picture", "picture: true (send page pictures to the translator) or false")):
            async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": "ja", "dst": "ko", _key: "false"})) as r:
                b = await r.json()
            check(r.status == 400 and b == {"error": _msg}, f"POST /api/projects with {_key}: \"false\" -> 400, the plain message ({r.status} {b})")
        check(await wait_state(s, base, jid, ("done",)), "project done")
        await asyncio.sleep(0.3)
        proj_ev = [b for b in ev_got if b.startswith("event: project")]
        check(proj_ev and json.loads(proj_ev[-1].split("data: ", 1)[1])["id"] == jid, "SSE: event: project received")
        check(any(b.startswith("event: llm") for b in ev_got), "SSE: event: llm received")
        check(ev_got and ev_got[0].startswith(":"), "SSE: a comment line first (keep-alive form)")
        async with s.get(base + "/api/projects") as r:
            lst = await r.json()
        check(r.status == 200 and lst["jobs"][0]["id"] == jid and lst["jobs"][0]["n_pages"] == 3 and lst["jobs"][0]["n_done"] == 3
              and "current" in lst and lst["queue"] == [], "GET /api/projects: jobs with n_pages / n_done, current, queue")
        async with s.get(f"{base}/api/projects/{jid}") as r:
            det = await r.json()
        check(r.status == 200 and len(det["pages"]) == 3 and det["pages"][0]["units"][0]["tr"].startswith("TR1"),
              "GET /api/projects/{id}: pages with units")
        async with s.get(f"{base}/api/projects/20990101-000000_none") as r:
            msg = (await r.json()).get("error", "")
            check(r.status == 404 and msg == "no project 20990101-000000_none" and root not in msg,
                  f"unknown project: 404 {{error}} naming the project id, not a folder ({msg})")
        for path in ("/api/projects/20990101-000000_none/history/001","/api/projects/20990101-000000_none/download"):
            async with s.get(base + path) as r:
                msg = await r.text()
            check(r.status == 404 and root not in msg and os.sep + "job.json" not in msg,
                  f"unknown project: GET {path.rsplit('/', 1)[-1]} names no folder ({r.status} {msg[:80]})")
        # ---- an id longer than a project's folder may be: the usual 404, and no path or errno text (it used to be
        # "[Errno 36] File name too long: '<the data path>/…/job.json'", 300 characters making a file name over 255 bytes)
        for _lab, _jid in (("300 characters", "A" * 300), ("70 Hangul letters (210 bytes)", "\uac00" * 70)):
            for _route in ("", "/download"):
                async with s.get(f"{base}/api/projects/{_jid}{_route}") as r:
                    msg = (await r.json()).get("error", "")
                check(r.status == 404 and root not in msg and "Errno" not in msg and "job.json" not in msg
                      and msg == f"no project {_jid}",
                      f"a {_lab} id on {_route or 'the detail'} route: 404, the plain sentence, no path ({msg[:60]})")
        # ---- a file error inside the draw routes: its reason only, never the server's path (the draw routes used to let an
        # OSError past: only DrawError was caught, and draw.py's writes are real file writes)
        _real_read = server.draw.read

        def _boom(*a, **kw):
            raise OSError(28, "No space left on device", os.path.join(root, "data", "users", "local", "projects", "x", "draw"))

        server.draw.read = _boom
        try:
            async with s.get(f"{base}/api/projects/{jid}/draw/001") as r:
                b = await r.json()
        finally:
            server.draw.read = _real_read
        check(r.status in (400, 500) and root not in json.dumps(b) and "No space left on device" in b.get("error", "")
              and "Errno" not in b.get("error", ""),
              f"a file error in the draw route: its reason only, no path ({r.status} {b})")
        # ---- a worker's error on an edit is answered in its plain form: no CUDA text, no folder of this computer
        _real_edit = server.Jobs.edit

        def _edit_boom(self, *a, **kw):
            raise RuntimeError("FileNotFoundError: [Errno 2] No such file or directory: "
                               "'/home/someone/data/projects/007/out/001.png'")

        server.Jobs.edit = _edit_boom
        try:
            async with s.post(f"{base}/api/projects/{jid}/edit", json={"page": "001", "units": {}}) as r:
                b = await r.json()
        finally:
            server.Jobs.edit = _real_edit
        check(r.status >= 400 and "/home/someone" not in json.dumps(b) and "Errno" not in b.get("error", "")
              and "No such file or directory" in b.get("error", ""),
              f"an edit's worker error: its reason only, no path ({r.status} {b})")
        # ---- malformed bodies: a JSON error with a 4xx status, never a plain-text 500
        part = b'--XX\r\nContent-Disposition: form-data; name="pages"; filename="a\x01b.png"\r\nContent-Type: image/png\r\n\r\nPNG\r\n--XX--\r\n'
        got = await raw(base, "POST", "/api/projects", "multipart/form-data; boundary=XX", part)
        check(json_error(*got), f"a control character in an upload's file name: JSON 4xx ({got[0]} {got[2][:80]})")
        part = b'--XX\r\nContent-Disposition: form-data; name="title"\r\nContent-Type: text/plain; charset=no-such-set\r\n\r\nx\r\n--XX--\r\n'
        got = await raw(base, "POST", "/api/projects", "multipart/form-data; boundary=XX", part)
        check(json_error(*got), f"a form field in an unknown charset: JSON 4xx ({got[0]} {got[2][:80]})")
        got = await raw(base, "POST", "/api/projects", "application/json; charset=no-such-set", b'{"urls": "", "options": {}}')
        check(json_error(*got), f"a JSON body in an unknown charset: JSON 4xx ({got[0]} {got[2][:80]})")
        deep = b"[" * 100_000 + b"]" * 100_000
        for path, method in (("/api/projects", "POST"), ("/api/settings", "PUT"), ("/api/favorites", "POST")):
            got = await raw(base, method, path, "application/json", deep)
            check(json_error(*got), f"JSON nested 100,000 deep, {method} {path}: JSON 4xx ({got[0]} {got[2][:80]})")
        part = b'--XX\r\nContent-Disposition: form-data; name="options"\r\n\r\n' + deep + b"\r\n--XX--\r\n"
        got = await raw(base, "POST", "/api/projects", "multipart/form-data; boundary=XX", part)
        check(json_error(*got), f"options nested 100,000 deep in a form: JSON 4xx ({got[0]} {got[2][:80]})")
        async with s.post(base + "/api/projects", json={"urls": "", "title": "j", "options": {}}) as r:
            check(r.status == 400 and "error" in await r.json(), "POST /api/projects JSON without pages: 400 {error}")
        async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": "ko", "dst": "ko"})) as r:
            check(r.status == 400 and "pair" in (await r.json())["error"], "bad pair: 400")
        # ---- every language is a source now: a project read in each of the six newer ones is accepted, and a same-language
        # pair of one is refused the same way (72 directions, never 0)
        from transapp import langs as _langs
        for src in ("es", "pt", "de", "ru", "zh-hans", "zh-hant"):
            async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": src, "dst": "en"})) as r:
                b = await r.json()
                cid = b.get("id")
                ok = bool(r.status == 200 and cid)
                if ok:   # the jobs list carries the pair each project was made with (the create answer names the id only)
                    async with s.get(base + "/api/projects") as g:
                        jobs = (await g.json()).get("jobs") or []
                        j = next((x for x in jobs if x.get("id") == cid), {})
                        ok = ((j.get("options") or {}).get("src") == src and (j.get("options") or {}).get("dst") == "en")
                check(ok, f"POST /api/projects: a project read in {src} is accepted with that pair ({r.status} {str(b)[:70]})")
            async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": src, "dst": src})) as r:
                check(r.status == 400 and "pair" in (await r.json())["error"], f"a same-language pair {src}->{src}: 400")
        async with s.post(base + "/api/projects", data=form([("big.png", os.urandom(1_200_000))])) as r:
            b = await r.json()
            check(r.status == 413 and b["error"] == "a file is too big: at most 1 MB per file",
                  f"upload over limits.max_upload_mb: 413 with a fixed sentence naming the limit ({r.status} {b})")
        # ---- refused before a project is made: fixed sentences naming the file, no project left over
        async with s.get(base + "/api/projects") as r:
            n_before = len((await r.json())["jobs"])
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (4, 4), "white").save(buf, "PNG")
        tiny = buf.getvalue()   # a real (tiny) picture: these uploads are refused before any page is looked at
        refusals = [
            ([("empty.jpg", b"")], "empty.jpg is not a picture file"),
            ([("a.png", tiny), ("notapic.jpg", b"just some text, not a picture")], "notapic.jpg is not a picture file"),
            ([("notazip.zip", b"PK? not really a zip")], "notazip.zip is not a zip file"),
            ([("bad.cbz", zip_of({"001.png": tiny, "002.png": b"broken"}))], "bad.cbz/002.png is not a picture file"),
            ([("notapdf.pdf", b"%PDF-1.4 but nothing else")], "notapdf.pdf is not a readable PDF"),
            ([(f"{i:03d}.png", tiny) for i in range(301)], "301 pages is more than 300; split the project"),
            ([("many.zip", zip_of({f"{i:03d}.png": tiny for i in range(301)}))], "301 pages is more than 300; split the project"),
            ([("a.png", tiny), ("many.zip", zip_of({f"{i:03d}.png": tiny for i in range(300)}))], "301 pages is more than 300; split the project"),
        ]
        for files, want in refusals:
            async with s.post(base + "/api/projects", data=form(files, {"src": "ja", "dst": "ko"})) as r:
                b = await r.json()
            check(r.status == 400 and b.get("error") == want, f"upload refused: {want} ({r.status} {b.get('error', '')[:80]})")
        async with s.get(base + "/api/projects") as r:
            check(len((await r.json())["jobs"]) == n_before, "no project was made by the refused uploads")

        # ---- files
        for kind, name in (("src", "001"), ("src", "001.png"), ("out", "001.png"), ("clean", "002")):
            async with s.get(f"{base}/api/projects/{jid}/file/{kind}/{name}") as r:
                body = await r.read()
            check(r.status == 200 and body[:4] == b"\x89PNG", f"GET file/{kind}/{name}")
        for kind, name in (("layout", "001.json"), ("src", "..%2Fjob.json"), ("src", "job.json"), ("out", "999.png")):
            async with s.get(f"{base}/api/projects/{jid}/file/{kind}/{name}") as r:
                check(r.status == 404, f"file/{kind}/{name}: 404")
        async with s.get(f"{base}/api/projects/..%2F..%2Fx/file/src/001") as r:
            check(r.status == 404, "file of a bad project id: 404")

        # ---- actions
        async def post(path, body=None):
            async with s.post(f"{base}/api/projects/{jid}/{path}", json=body if body is not None else {}) as r:
                return r.status, await r.json()
        st, b = await post("rename", {"title": "Renamed  one"})
        check(st == 200 and b == {"title": "Renamed one"}, "POST rename -> {title}")
        st, b = await post("links", {"urls": ["https://example.com/x"]})
        check(st == 200 and b == {"urls": ["https://example.com/x"]}, "POST links -> {urls}")
        st, b = await post("links", {"urls": [fake.url + "/x"]})
        check(st == 400 and "error" in b, "POST links with an address of this computer: 400 (as at create)")
        st, b = await post("links", {"urls": ["nope"]})
        check(st == 400 and "error" in b, "POST links with a bad link: 400")
        st, b = await post("reader", {"rtl": False})
        check(st == 200 and b == {"reader": {"rtl": False, "strip": False}}, "POST reader -> {reader}")
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "tr": "고친 줄", "scale": 1.2}]})
        check(st == 200 and b == {"queued": 0}, "POST edit -> {queued: 0}")
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "font": "en_comic"}]})
        check(st == 400 and "Korean" in b["error"], "POST edit with a wrong-language font: 400")
        st, b = await post("edit", {"units": []})
        check(st == 400 and "page" in b["error"], "POST edit without page: 400")
        # a line's keep takes a real boolean: the string "false" would read as true and keep lettering asked to be erased
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "keep": "false"}]})
        check(st == 400 and b == {"error": "line 1: keep must be true or false"},
              f"POST edit with keep: \"false\" -> 400, the plain message ({st} {b})")
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "keep": False}]})   # back as it was
        check(st == 200, f"POST edit with a real keep is taken ({st} {b})")
        # ▭ frames (SPEC_FrameEdit): a line's box, the page's panels (ja: read right to left -> the right panel first)
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "box": [50, 60, 350.6, 300]}],
                                    "panels": [[0, 0, 400, 1100], [405, 0, 800, 1100]]})
        check(st == 200 and b == {"queued": 0}, "POST edit with box and panels -> {queued: 0}")
        async with s.get(f"{base}/api/projects/{jid}") as r:
            p1 = (await r.json())["pages"][0]
        u1 = next(u for u in p1["units"] if u["id"] == 1)
        check(u1["box"] == [50, 60, 351, 300] and u1["area"] == [50, 60, 351, 300] and p1["panels_user"] is True
              and p1["panels"] == [[0, 0, 400, 1100], [405, 0, 800, 1100]] and [u["id"] for u in p1["units"]] == [2, 1, 3],
              "GET detail: box, area, the user's panels, the lines in the new order")
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "box": [1, 2, 3]}]})
        check(st == 400 and b["error"].startswith("line 1: box is four numbers"), "POST edit with a bad box: 400 line 1: …")
        st, b = await post("edit", {"page": "001", "units": [], "panels": [[0, 0, 10]]})
        check(st == 400 and b["error"].startswith("units: panels is a list"), "POST edit with bad panels: 400 units: …")
        st, b = await post("edit", {"page": "001", "units": [{"id": 2, "scale": 1.1}]})
        async with s.get(f"{base}/api/projects/{jid}") as r:
            p1 = (await r.json())["pages"][0]
        check(st == 200 and p1["panels_user"] is True, "POST edit without panels keeps them")
        st, b = await post("edit", {"page": "001", "units": [{"id": 1, "box": None}], "panels": None})
        async with s.get(f"{base}/api/projects/{jid}") as r:
            p1 = (await r.json())["pages"][0]
        check(st == 200 and p1["panels_user"] is False and p1["panels"] == [[0, 0, 800, 1100]]
              and next(u for u in p1["units"] if u["id"] == 1)["box"] is None, "POST edit with null: automatic frames again")
        await many_edits(s, base, jid, app, post)
        st, b = await post("redo", {"page": "002", "what": "translate"})
        check(st == 200 and b == {"ok": True}, "POST redo -> ok")
        check(await wait_state(s, base, jid, ("done",)), "redo done")
        st, b = await post("redo", {"page": "002", "what": "nope"})
        check(st == 400, "POST redo unknown kind: 400")
        st, b = await post("redo", {"pages": ["001", "002"], "what": "translate"})
        check(st == 200 and b == {"ok": True} and await wait_state(s, base, jid, ("done",)), "POST redo with a list of pages -> ok, done")
        for case, body in (("page and pages", {"page": "001", "pages": ["002"]}), ("no list", {"pages": "001"}), ("no page", {"pages": []}),
                           ("a page twice", {"pages": ["001", "001"]}), ("an unknown page", {"pages": ["001", "099"]})):
            st, b = await post("redo", {**body, "what": "translate"})
            check(st == 400, f"POST redo, {case}: 400")
        st, b = await post("stop")
        check(st == 200, "POST stop -> ok")
        st, b = await post("resume")
        check(st == 200 and await wait_state(s, base, jid, ("done",)), "POST resume -> ok, done again")
        st, b = await post("frobnicate")
        check(st == 404, "unknown action: 404")
        async with s.get(f"{base}/api/projects/{jid}/download") as r:
            data = await r.read()
            cd = r.headers.get("Content-Disposition", "")
        check(r.status == 200 and zipfile.ZipFile(io.BytesIO(data)).namelist() == ["001.png", "002.png", "003.png", "ComicInfo.xml"]
              and "Renamed_one_ko.cbz" in cd, "GET download: .cbz named _<dst>.cbz, the pages then ComicInfo.xml")
        # 📄 the script and 🧼 the cleaned pages, on the download route's own terms
        for fmt in ("csv", "xlsx", "docx", "txt"):
            async with s.get(f"{base}/api/projects/{jid}/download?what=script&format={fmt}") as r:
                body = await r.read()
                cd = r.headers.get("Content-Disposition", "")
            check(r.status == 200 and body and f"_ko.{fmt}" in urllib.parse.unquote(cd),
                  f"GET download?what=script&format={fmt}: a file named _<dst>.{fmt}")
        async with s.get(f"{base}/api/projects/{jid}/download?what=script&format=pdf") as r:
            check(r.status == 400, "GET download?what=script&format=pdf: 400")
        async with s.get(f"{base}/api/projects/{jid}/download?what=nonsense") as r:
            check(r.status == 400, "GET download?what=nonsense: 400")
        async with s.get(f"{base}/api/projects/{jid}/download?what=clean") as r:
            body = await r.read()
            cd = r.headers.get("Content-Disposition", "")
        check(r.status == 200 and zipfile.is_zipfile(io.BytesIO(body))
              and "_clean.zip" in urllib.parse.unquote(cd),
              f"GET download?what=clean: a .zip named _clean.zip ({r.status})")
        for q in ("what=script&format=CSV", "what=SCRIPT&format=csv", "what=script", "what=Clean"):
            async with s.get(f"{base}/api/projects/{jid}/download?{q}") as r:
                check(r.status == 400, f"GET download?{q}: 400 (what / format as written; nothing is lower-cased)")
        # GET /api/info's `exports` (the page's Export box shows only those groups) is what this route builds: each kind
        # it lists is served, the others are refused (the layered PSD before the route serves it). The editable-text PSD
        # is asked as what=psd&text=1: once listed it must be served (a route that only ignores text=1 does not build it,
        # so its 200 alone does not count it)
        async with s.get(base + "/api/info") as r:
            exports = (await r.json()).get("exports")
        kind_query = {"cbz": "", "pages": "?what=pages", "jpg": "?what=jpg", "pdf": "?what=pdf", "script": "?what=script&format=csv",
                      "clean": "?what=clean", "psd": "?what=psd", "psd_text": "?what=psd&text=1", "project": "?what=project"}
        served = {}
        for kind, q in kind_query.items():
            async with s.get(f"{base}/api/projects/{jid}/download{q}") as r:
                await r.read()
                served[kind] = r.status
        check(isinstance(exports, list) and exports == [*server.DOWNLOAD_KINDS, "project"] and set(exports) <= set(kind_query)
              and all(served[k] == 200 for k in exports)
              and all(served[k] == 400 for k in kind_query if k not in exports),
              f"GET /api/info exports = the kinds GET …/download serves, and no other ({exports}; {served})")
        check(exports == ["cbz", "pages", "jpg", "pdf", "script", "clean", "psd", "psd_text", "project"] and served["psd"] == 200
              and served["psd_text"] == 200 and served["pages"] == 200 and served["jpg"] == 200 and served["pdf"] == 200,
              "at this release: the .cbz, the pages as pictures (PNG, JPG), the PDF, the script, the cleaned pages, both "
              "layered PSDs and the project file, each listed and served")
        # pages as pictures: the .cbz's very pages (names, order, bytes) as a plain .zip, named <title>_<dst>.zip
        async with s.get(f"{base}/api/projects/{jid}/download") as r:
            cbz_z = zipfile.ZipFile(io.BytesIO(await r.read()))
            cbz_cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
        async with s.get(f"{base}/api/projects/{jid}/download?what=pages") as r:
            pages_z = zipfile.ZipFile(io.BytesIO(await r.read()))
            pages_cd = urllib.parse.unquote(r.headers.get("Content-Disposition", ""))
            pages_type = r.headers.get("Content-Type", "")
        cbz_names = cbz_z.namelist()
        cbz_pics = [n for n in cbz_names if n != "ComicInfo.xml"]   # (the .zip is a bag of pictures: no comic metadata)
        check(r.status == 200 and pages_type.startswith("application/zip") and cbz_pics
              and pages_z.namelist() == cbz_pics
              and all(pages_z.read(n) == cbz_z.read(n) for n in cbz_pics)
              and "ComicInfo.xml" not in pages_z.namelist()
              and cbz_cd.endswith(".cbz") and pages_cd.endswith(".zip") and pages_cd[:-4] == cbz_cd[:-4],
              f"GET download?what=pages: the .cbz's pages, same names, order and bytes, as application/zip named "
              f"<title>_<dst>.zip, and no ComicInfo.xml in it ({pages_type}; {pages_z.namelist()} vs {cbz_names}; {pages_cd})")
        # the same pages as JPG: each at its page's size and colours, no comic metadata, <title>_<dst>_jpg.zip; a page longer
        # than a JPG can be stays its PNG, byte for byte, and the answer names it (readable from another origin, too)
        async def as_jpg():
            async with s.get(f"{base}/api/projects/{jid}/download?what=jpg", headers={"Origin": "https://willtoon.com"}) as r:
                return zipfile.ZipFile(io.BytesIO(await r.read())), r.status, r.headers.copy()
        jpg_z, st, h = await as_jpg()
        jpg_cd = urllib.parse.unquote(h.get("Content-Disposition", ""))

        def off(n):   # (kind, same size, the mean and the largest mean-of-a-column difference of a page's JPG from its PNG)
            a, b = Image.open(io.BytesIO(cbz_z.read(n + ".png"))).convert("RGB"), Image.open(io.BytesIO(jpg_z.read(n + ".jpg")))
            d = ImageStat.Stat(ImageChops.difference(a, b.convert("RGB"))).mean if a.size == b.size else [255.0]
            return b.format, a.size == b.size, max(d)
        stems = [n[:-4] for n in cbz_pics]
        offs = [off(n) for n in stems] if jpg_z.namelist() == [n + ".jpg" for n in stems] else []
        check(st == 200 and h.get("Content-Type", "").startswith("application/zip") and offs
              and all(f == "JPEG" and same and d < 3 for f, same, d in offs)
              and jpg_cd.endswith("_ko_jpg.zip") and "X-Willtoon-Png" not in h,
              f"GET download?what=jpg: every page a JPG of its own size and colours, in the .cbz's order, named "
              f"<title>_<dst>_jpg.zip ({jpg_z.namelist()}; {offs}; {jpg_cd})")
        _side = draw.JPG_SIDE
        draw.JPG_SIDE = 10
        try:
            png_z, st, h = await as_jpg()
        finally:
            draw.JPG_SIDE = _side
        check(st == 200 and png_z.namelist() == cbz_pics and all(png_z.read(n) == cbz_z.read(n) for n in cbz_pics)
              and h.get("X-Willtoon-Png") == ",".join(stems),
              f"... a page no JPG can hold is in the file as its PNG, and the answer names it ({png_z.namelist()}; {h.get('X-Willtoon-Png')})")
        # unlisted, the editable-text PSD is refused (not served as the plain one): text=1 is read only while listed
        _kinds = server.DOWNLOAD_KINDS
        server.DOWNLOAD_KINDS = tuple(k for k in _kinds if k != "psd_text")
        try:
            async with s.get(f"{base}/api/projects/{jid}/download?what=psd&text=1") as r:
                await r.read()
                unlisted = r.status
            async with s.get(base + "/api/info") as r:
                unlisted_info = (await r.json()).get("exports")
        finally:
            server.DOWNLOAD_KINDS = _kinds
        check(unlisted == 400 and "psd_text" not in unlisted_info,
              f"psd_text unlisted: what=psd&text=1 is 400, not the plain PSD ({unlisted}; {unlisted_info})")
        # a project with more lines than a script holds is there: 400 in the script's own words, and the 404 stays for a
        # project that does not exist
        from transapp import script as _script_cap
        _cap = _script_cap.MAX_ROWS
        _script_cap.MAX_ROWS = 0
        try:
            async with s.get(f"{base}/api/projects/{jid}/download?what=script&format=csv") as r:
                b = await r.json()
            check(r.status == 400 and "a script holds at most 0" in b.get("error", ""),
                  f"the script of a project with more lines than a script holds: 400 in words ({r.status} {b})")
        finally:
            _script_cap.MAX_ROWS = _cap
        async with s.get(f"{base}/api/projects/20990101-000000_none/download?what=script&format=csv") as r:
            check(r.status == 404, f"the script of no such project: 404 ({r.status})")
        # the script back in: only the translation column is written, and only to a line still as it was exported
        from transapp import script as _script_mod
        async with s.get(f"{base}/api/projects/{jid}") as r:
            _d = await r.json()
        _page = _d["pages"][0]["name"]
        _num = 1

        async def _export_edited(fmt, text):
            """The project's script as the export gives it now, the first balloon's translation set to text."""
            async with s.get(f"{base}/api/projects/{jid}/download?what=script&format={fmt}") as r:
                got = _script_mod.read(await r.read(), fmt)
            for row in got:
                row.update(font="", size="", direction="")
                if row["page"] == _page and row["balloon"] == _num:
                    row["translation"] = text
            return _script_mod.build(got, fmt)

        _csv, _ = await _export_edited("csv", "imported line")
        sf = aiohttp.FormData()
        sf.add_field("script", _csv, filename="script.csv", content_type="text/csv")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", data=sf) as r:
            b = await r.json()
        check(r.status == 200 and b.get("lines") == 1, f"POST script: one line imported ({r.status} {b})")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", data=sf) as r:
            b2 = await r.json()
        check(r.status == 200 and b2.get("lines") == 0, "the same script again writes nothing")
        _hand = aiohttp.FormData()
        _hand.add_field("script", f"page,balloon,translation\n{_page},{_num},hand line\n".encode(), filename="h.csv")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", data=_hand) as r:
            b = await r.json()
        check(r.status == 400 and b.get("code") == "bad_script" and "check column" in b.get("error", ""),
              f"POST script with no check column: 400 bad_script ({r.status} {b})")

        # a damaged .xlsx is 400 bad_script in the script's own words (it was a 500), a directory that understates the
        # sheet is caught by the size check, and a project that does not exist is 404 before the file is read
        async with s.get(f"{base}/api/projects/{jid}/download?what=script&format=xlsx") as r:
            _x = await r.read()
        _sheet = "xl/worksheets/sheet1.xml"
        with zipfile.ZipFile(io.BytesIO(_x)) as _z:
            _info = _z.getinfo(_sheet)

        def _cd_set(blob, off, value):
            out = bytearray(blob)
            i = out.find(b"PK\x01\x02")
            while i >= 0:
                n = int.from_bytes(out[i + 28:i + 30], "little")
                if bytes(out[i + 46:i + 46 + n]) == _sheet.encode():
                    out[i + off:i + off + 4] = value.to_bytes(4, "little")
                    return bytes(out)
                i = out.find(b"PK\x01\x02", i + 4)
            raise KeyError(_sheet)

        for _label, _blob, _words in (("a wrong CRC", _cd_set(_x, 16, _info.CRC ^ 1), "damaged"),
                                      ("an understated size", _cd_set(_x, 24, _info.file_size - 1),
                                       "bigger than its directory says"),
                                      ("no zip at all", b"PK\x03\x04 not really", "not a zip file")):
            _form = aiohttp.FormData()
            _form.add_field("script", _blob, filename="d.xlsx")
            async with s.post(f"{base}/api/projects/{jid}/script?format=xlsx", data=_form) as r:
                b = await r.json()
            check(r.status == 400 and b.get("code") == "bad_script" and _words in b.get("error", ""),
                  f"POST script, {_label}: 400 bad_script in words ({r.status} {b})")
            _form = aiohttp.FormData()
            _form.add_field("script", _blob, filename="d.xlsx")
            async with s.post(f"{base}/api/projects/20991231-000000_no-such/script?format=xlsx", data=_form) as r:
                check(r.status == 404, f"POST script, {_label}, to a project that does not exist: 404 ({r.status})")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", json={}) as r:
            check(r.status == 415, "POST script with a JSON body: 415")
        form_bad = aiohttp.FormData()
        form_bad.add_field("script", b"page,balloon\n1,1\n", filename="x.csv", content_type="text/csv")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", data=form_bad) as r:
            b = await r.json()
        check(r.status == 400 and b.get("code") == "bad_script", "POST script with no translation column: 400 bad_script")

        # a script over limits.max_script_mb: 413 before the rest of the part is read
        _big = b"page,balloon,original,translation\n" + b"001,1,x," + b"y" * (11 * 1024 * 1024) + b"\n"
        form_big = aiohttp.FormData()
        form_big.add_field("script", _big, filename="big.csv", content_type="text/csv")
        async with s.post(f"{base}/api/projects/{jid}/script?format=csv", data=form_big) as r:
            b = await r.json()
        check(r.status == 413 and b.get("code") == "too_big", f"a script over max_script_mb: 413 too_big ({r.status})")

        # every format the export offers must come back in: a .xlsx / .docx is a zip, and its limits are its own
        # (script_mb and 5x it), not the page upload's — a wrong shape there answered 500 instead of importing
        for _i, _fmt in enumerate(_script_mod.SCRIPT_FORMATS):
            # each format: the export as it is now, its first balloon changed, back in — a real import every time
            _blob, _name = await _export_edited(_fmt, "imported via " + _fmt)
            _form = aiohttp.FormData()
            _form.add_field("script", _blob, filename=_name)
            async with s.post(f"{base}/api/projects/{jid}/script?format={_fmt}", data=_form) as r:
                _b = await r.json()
                _st = r.status
            check(_st == 200, f"POST script as {_fmt}: accepted ({_st} {_b.get('code') or ''})")
            check(_st == 200 and _b.get("lines") == 1,
                  f"POST script as {_fmt}: the file is read and its one changed line written ({_b})")

        async with s.post(f"{base}/api/projects/{jid}/download-ticket") as r:
            b = await r.json()
        async with s.get(base + b.get("url", "/none")) as r2:
            check(r.status == 200 and r2.status == 200 and zipfile.is_zipfile(io.BytesIO(await r2.read())),
                  "no token configured: the download-ticket answers too, and its address downloads")

        # ---- ★ / ✋
        async with s.post(base + "/api/favorites", json={"id": jid, "on": True}) as r:
            b = await r.json()
        check(r.status == 200 and set(b) == {"projects"} and jid in b["projects"], "POST /api/favorites -> {projects: {...}}")
        await s.post(base + "/api/favorites", json={"id": "other", "on": True})
        async with s.post(base + "/api/favorites/order", json={"ids": [jid, "other"], "kind": "projects"}) as r:
            b = await r.json()
        check(r.status == 200 and sorted(b["projects"], key=lambda k: -b["projects"][k]) == [jid, "other"], "POST /api/favorites/order")
        async with s.get(base + "/api/favorites") as r:
            check(r.status == 200 and set((await r.json())["projects"]) == {jid, "other"}, "GET /api/favorites")
        async with s.post(base + "/api/favorites", json={"id": jid, "on": True, "kind": "library"}) as r:
            check(r.status == 400, "favorites with another kind: 400")
        for _bad in ("false", 0, "", None):
            async with s.post(base + "/api/favorites", json={"id": "other", "on": _bad}) as r:
                check(r.status == 400, f"favorites with on = {_bad!r}: 400, not read as a star")
        async with s.get(base + "/api/favorites") as r:
            check(set((await r.json())["projects"]) == {jid, "other"}, "…and the stars are as they were")
        async with s.post(base + "/api/favorites", json={"id": "other", "on": False}) as r:
            check(r.status == 200 and set((await r.json())["projects"]) == {jid}, "on = false takes the star off")
        await s.post(base + "/api/favorites", json={"id": "other", "on": True})
        async with s.post(base + "/api/orders", json={"ids": ["b", jid, "b"]}) as r:
            check(r.status == 200 and await r.json() == {"projects": ["b", jid]}, "POST /api/orders -> {projects: [...]}")
        async with s.get(base + "/api/orders") as r:
            check(await r.json() == {"projects": ["b", jid]}, "GET /api/orders")
        async with s.post(base + "/api/orders", json={"ids": "b"}) as r:
            check(r.status == 400, "orders not a list: 400")

        # ---- settings
        async with s.get(base + "/api/settings") as r:
            g = await r.json()
        check(r.status == 200 and g["form"]["dst"] == "ko", "GET /api/settings")
        async with s.put(base + "/api/settings", json={"targets": {"ko": {"font": "gothic"}}}) as r:
            g = await r.json()
        check(r.status == 200 and g["targets"]["ko"]["font"] == "gothic" and g["targets"]["ko"]["size"] == 1.0, "PUT /api/settings merges")
        async with s.put(base + "/api/settings", json={"targets": {"ko": {"font": "en_comic"}}}) as r:
            check(r.status == 400 and "error" in await r.json(), "PUT /api/settings bad value: 400")
        # a huge number in a setting: the type check passes, then float() in the range comparison would raise OverflowError
        for _name, _v in (("a 400-digit integer", 10 ** 400), ("1e400", float("inf")), ("NaN", float("nan"))):
            async with s.put(base + "/api/settings", json={"targets": {"ko": {"size": _v}}}) as r:
                b = await r.json()
            check(r.status == 400 and b.get("error", "").endswith("a number from 0.6 to 1.6"),
                  f"PUT /api/settings with size {_name} -> 400, the plain message ({r.status} {b})")
        # ---- what GET gives must go back in. Every target's defaults carry honorifics "drop", and for a target
        # without the option "drop" is a no-op while "keep" is refused (ja, ko, zh-hans, zh-hant).
        async with s.get(base + "/api/settings") as r:
            g = await r.json()
        async with s.put(base + "/api/settings", json={"targets": g["targets"]}) as r:
            back = await r.json()
        check(r.status == 200 and back["targets"] == g["targets"],
              "the whole GET answer saves back unchanged (every target carries honorifics: drop)")
        for c in ("ja", "ko", "zh-hans", "zh-hant"):
            async with s.put(base + "/api/settings", json={"targets": {c: {"honorifics": "drop"}}}) as r:
                check(r.status == 200 and (await r.json())["targets"][c]["honorifics"] == "drop",
                      f"targets.{c}.honorifics = drop is a no-op and is accepted")
            async with s.put(base + "/api/settings", json={"targets": {c: {"honorifics": "keep"}}}) as r:
                check(r.status == 400 and "honorific" in (await r.json())["error"],
                      f"targets.{c}.honorifics = keep is refused (that target has nothing to keep)")
        for c in ("en", "es", "pt", "de", "ru"):
            async with s.put(base + "/api/settings", json={"targets": {c: {"honorifics": "keep"}}}) as r:
                check(r.status == 200 and (await r.json())["targets"][c]["honorifics"] == "keep",
                      f"targets.{c}.honorifics = keep still works where the target has the option")
        async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": "ja", "dst": "ko"})) as r:
            j2 = (await r.json())["id"]
        async with s.get(f"{base}/api/projects/{j2}") as r:
            check((await r.json())["options"]["font"] == "gothic", "a new project takes the settings font")
        await wait_state(s, base, j2, ("done",))

        # ---- translator model
        async with s.get(base + "/api/llm") as r:
            b = await r.json()
        check(r.status == 200 and {"loaded", "loading", "busy"} <= set(b) and b["mode"] == "external", "GET /api/llm")
        async with s.post(base + "/api/llm/stop") as r:
            check(r.status == 200 and await r.json() == {"stopped": False}, "POST /api/llm/stop (external: nothing to stop)")

        # ---- delete
        async with s.post(f"{base}/api/projects/{jid}/delete", json={}) as r:
            check(r.status == 200, "POST delete -> ok")
        async with s.get(f"{base}/api/projects/{jid}") as r:
            check(r.status == 404, "deleted project is gone")
        async with s.get(base + "/api/favorites") as r:
            check(jid not in (await r.json())["projects"], "its star is dropped")

        # ---- links switched off
        cfg["features"]["links"] = False
        async with s.post(base + "/api/projects", data=form([], urls="https://example.invalid/c")) as r:
            b = await r.json()
        check(r.status == 400 and b["error"] == "links are switched off: add the pages as files", "links off: create 400")
        async with s.post(f"{base}/api/projects/{j2}/links", json={"urls": ["https://example.invalid/c"]}) as r:
            check(r.status == 400 and "switched off" in (await r.json())["error"], "links off: POST links 400")
        cfg["features"]["links"] = True
        ev_task.cancel()
        ev_resp.close()
    await runner.cleanup()


async def download_tickets(s, base, jid, app, H):
    """The .cbz download's one-time ticket (server.DownloadTickets): minted with the header, opens that project's
    download once, within 60 s, and nothing else."""
    tk = app["tickets"]
    mint = f"{base}/api/projects/{jid}/download-ticket"
    async with s.post(mint) as r:
        check(r.status == 401, "download-ticket without the header -> 401")
    async with s.post(mint, headers={**H, "Origin": "https://other.example"}) as r:
        check(r.status == 403 and (await r.json()).get("code") == "bad_origin", "download-ticket from another site -> 403 bad_origin")
    async with s.post(f"{base}/api/projects/20990101-000000_none/download-ticket", headers=H) as r:
        check(r.status == 404, "download-ticket for no such project -> 404")

    async def ticket():
        async with s.post(mint, headers=H) as r:
            b = await r.json()
        return r.status, b

    st, b = await ticket()
    url = b.get("url", "")
    check(st == 200 and b.get("expires") == 60 and url.startswith(f"/api/projects/{jid}/download?ticket=")
          and "token" not in url and "s3cret" not in url, f"download-ticket -> {{url, expires: 60}}, no token in it ({url[:60]}…)")
    async with s.head(base + url) as r:
        check(r.status == 401, "a ticket is not taken on HEAD (and not used up by it)")
    async with s.get(base + url) as r:
        body = await r.read()
        check(r.status == 200 and zipfile.is_zipfile(io.BytesIO(body)), "the ticket opens the download once (a .cbz)")
    async with s.get(base + url) as r:
        check(r.status == 401, "the same ticket a second time -> 401")
    # another project's download path, the other routes: refused, and the ticket is not used up by that
    async with s.post(base + "/api/projects", data=form([("b.png", page_png())]), headers=H) as r:
        other = (await r.json())["id"]
    st, b = await ticket()
    q = b["url"].split("?", 1)[1]
    for route in (f"/api/projects/{other}/download", f"/api/projects/{jid}/file/out/001.png", f"/api/projects/{jid}",
                  "/api/projects", "/api/events", f"/api/projects/{jid}/download/x"):
        async with s.get(f"{base}{route}?{q}") as r:
            check(r.status in (401,), f"a ticket on {route.replace(jid, '<id>').replace(other, '<other id>')} -> {r.status}")
    async with s.get(base + b["url"]) as r:
        check(r.status == 200, "…and it still opens its own project's download")
    # the binding itself, before any request: a ticket's record is the path plus what / format, and never the bare path
    class _Q(dict):
        pass

    class _R(object):
        def __init__(self, q):
            self.query = _Q(q)

    _t = f"{base}/api/projects/{jid}/download"
    check(server.download_target(_t, _R({"what": "script", "format": "csv"})) == f"{_t}?what=script&format=csv"
          and server.download_target(_t, _R({"what": "clean"})) == f"{_t}?what=clean&format="
          and server.download_target(_t, _R({})) == _t
          and server.download_target(_t, _R({"what": "script", "format": "csv"}))
          != server.download_target(_t, _R({"what": "clean"})),
          "a ticket's target is the path plus what / format (the .cbz keeps the bare path)")
    check(server.download_target(_t, _R({"what": "clean", "format": "zip"})) == f"{_t}?what=clean&format="
          and server.download_target(_t, _R({"what": "", "format": "csv"})) == _t,
          "the .cbz and the cleaned pages read no format, as the route (one target each)")
    check(server.download_target(_t, _R({"what": "pages"})) == f"{_t}?what=pages&format="
          and server.download_target(_t, _R({"what": "pages"})) != server.download_target(_t, _R({})),
          "the pages as pictures have a target of their own: a ticket for the .cbz does not open them, nor the reverse")
    for q in ({"what": "bogus"}, {"what": "script", "format": "CSV"}, {"what": "SCRIPT", "format": "csv"},
              {"what": "script"}, {"what": "Clean"}):
        try:
            server.download_target(_t, _R(q))
            _no = False
        except ValueError:
            _no = True
        check(_no, f"no target for {q}: the route does not serve it")
    # a ticket is bound to what it was minted for: one ticket, one kind of download
    async with s.post(f"{base}/api/projects/{jid}/download-ticket?what=script&format=csv", headers=H) as r:
        b = await r.json()
    check(r.status == 200 and "what=script" in b.get("url", "") and "format=csv" in b.get("url", ""),
          "download-ticket?what=script&format=csv names that download in its address")
    async with s.get(base + b.get("url", "/none")) as r:
        check(r.status == 200, "…and it opens the script")
    # the same ticket, pointed at another kind of download: the ticket does not carry over
    _tk = b["url"].split("ticket=")[1].split("&")[0]
    async with s.get(f"{base}/api/projects/{jid}/download?ticket={_tk}&what=clean") as r:
        check(r.status == 401, "a ticket minted for the script does not open the cleaned pages")
    async with s.post(f"{base}/api/projects/{jid}/download-ticket?what=script&format=csv", headers=H) as r:
        b2 = await r.json()
    async with s.get(f"{base}/api/projects/{jid}/download?ticket={b2['url'].split('ticket=')[1].split('&')[0]}"
                     f"&what=script&format=txt") as r:
        check(r.status == 401, "a ticket minted for format=csv does not open format=txt")
    # a download the route does not serve: no ticket is made for it, and a ticket sent with one is not used up
    for q in ("?what=bogus", "?what=script&format=bogus", "?what=script&format=CSV", "?what=SCRIPT&format=csv",
              "?what=script"):
        async with s.post(f"{mint}{q}", headers=H) as r:
            b = await r.json()
        check(r.status == 400 and "url" not in b, f"download-ticket{q}: 400, no ticket ({r.status} {b})")
    st, b = await ticket()
    async with s.get(base + b["url"] + "&what=bogus") as r:
        check(r.status == 401, f"a .cbz ticket sent with what=bogus -> 401 ({r.status})")
    async with s.get(base + b["url"]) as r:
        body = await r.read()
        check(r.status == 200 and zipfile.is_zipfile(io.BytesIO(body)),
              f"…and it was not used up: sent as minted, it opens the .cbz ({r.status})")
    async with s.post(f"{mint}?what=script&format=csv", headers=H) as r:
        b = await r.json()
    async with s.get(base + b["url"].replace("format=csv", "format=CSV")) as r:
        check(r.status == 401, f"a csv ticket sent with format=CSV (no format of the route's) -> 401 ({r.status})")
    async with s.get(base + b["url"]) as r:
        check(r.status == 200, f"…and sent as minted it opens the script ({r.status})")
    async with s.post(f"{mint}?what=clean&format=zip", headers=H) as r:
        b = await r.json()
    async with s.get(base + b["url"]) as r:
        check(r.status == 200 and "format=zip" not in b["url"],
              f"a ticket for the cleaned pages is bound to them, not to a format they do not read ({r.status})")

    # a changed ticket, an empty one, a ticket of the token's shape
    st, b = await ticket()
    tid, exp, mac = b["url"].split("ticket=", 1)[1].split(".")
    for bad in (f"{tid}.{exp}.{mac[:-1]}{'A' if mac[-1] != 'A' else 'B'}", f"{tid}.{int(exp) + 60000}.{mac}", "", "s3cret-made-up", "a.b.c"):
        async with s.get(f"{base}/api/projects/{jid}/download?ticket={bad}") as r:
            check(r.status == 401, f"a forged / changed ticket -> 401 ({bad[:24]}…)")
    # odd expiry parts and odd bytes: 401, never 500 (no traceback for a request without the token)
    for bad in ("a.%C2%B2.b", "a.%E2%91%A0.b", "a." + "9" * 4301 + ".b", f"{tid}%ED%A0%80.{exp}.{mac}", f"{tid}.{exp}.{mac}%ED%A0%80"):
        async with s.get(f"{base}/api/projects/{jid}/download?ticket={bad}") as r:
            check(r.status == 401, f"an odd ticket -> 401, not 500 ({bad[:24]}…: {r.status})")
    # a token header with bytes that are not UTF-8 (raw: the client library would encode a str as UTF-8)
    hp = urllib.parse.urlsplit(base)
    rd, wr = await asyncio.open_connection(hp.hostname, hp.port)
    wr.write(b"GET /api/info HTTP/1.1\r\nHost: " + hp.netloc.encode() + b"\r\nAuthorization: Bearer \xff\xfe\r\n"
             b"Connection: close\r\n\r\n")
    await wr.drain()
    line = (await rd.readline()).decode("latin-1").strip()
    wr.close()
    check(line.startswith("HTTP/1.1 401"), f"a token header with bytes that are not UTF-8 -> 401, not 500 ({line})")
    # its life: 60 s on the server's clock (injected here)
    real = tk.clock
    st, b = await ticket()
    t0 = real()
    tk.clock = lambda: t0 + 59
    st2, b2 = await ticket()   # (minted at +59: lives to +119)
    async with s.get(base + b["url"]) as r:
        check(r.status == 200, "a ticket 59 s old still opens the download")
    st, b = await ticket()
    tk.clock = lambda: t0 + 59 + 61
    async with s.get(base + b["url"]) as r:
        check(r.status == 401, "a ticket 61 s old -> 401")
    async with s.get(base + b2["url"]) as r:
        check(r.status == 401, "…also one minted later that has run out")
    tk.clock = real
    async with s.get(f"{base}/api/projects/{jid}/download", headers=H) as r:
        check(r.status == 200, "the download with the header still works (programs)")


def tickets_bounded():
    """The used ticket ids are kept only until they run out, and at most max_used of them."""
    now = [1000.0]
    tk = server.DownloadTickets(ttl=60, max_used=2, clock=lambda: now[0])
    p = "/api/projects/x/download"
    a, b, c = tk.mint(p), tk.mint(p), tk.mint(p)
    check(tk.use(a, p) and tk.use(b, p) and not tk.use(c, p), "tickets: at most max_used used ids are kept (a third is refused)")
    now[0] += 61
    d = tk.mint(p)
    check(tk.use(d, p) and len(tk._used) == 1, "tickets: run-out ids leave memory; then a new ticket opens again")
    other = server.DownloadTickets()
    check(not other.use(tk.mint(p), p), "tickets: a ticket of another server start does not open")


async def main_token():
    root2 = os.path.join(root, "tok")
    cfg = make_cfg(root2, fake.url, server={"token": "s3cret-made-up"})
    runner, app, base = await start(cfg)
    H = {"Authorization": "Bearer s3cret-made-up"}
    async with aiohttp.ClientSession() as s:
        async with s.get(base + "/api/projects") as r:
            b = await r.json()
        check(r.status == 401 and "error" in b, "token on: no header -> 401 {error}")
        async with s.get(base + "/api/projects", headers={"Authorization": "Bearer wrong"}) as r:
            check(r.status == 401, "wrong token -> 401")
        async with s.get(base + "/api/projects?token=s3cret-made-up") as r:
            check(r.status == 401, "?token= not accepted on ordinary routes")
        async with s.get(base + "/api/projects", headers=H) as r:
            check(r.status == 200, "Bearer token -> 200")
        async with s.get(base + "/") as r:
            check(r.status == 200, "the page itself needs no token")
        async with s.post(base + "/api/projects", data=form([("a.png", page_png())]), headers=H) as r:
            jid = (await r.json())["id"]
        check(await wait_state(s, base, jid, ("done",), headers=H), "project done with the token")
        async with s.get(f"{base}/api/projects/{jid}/file/out/001.png") as r:
            check(r.status == 401, "file without token -> 401")
        async with s.get(f"{base}/api/projects/{jid}/file/out/001.png", headers=H) as r:
            check(r.status == 200, "file with the header -> 200")
        async with s.post(base + "/api/projects", headers=H,
                          data=form([("1.webp", page_png(fmt="WEBP")), ("2.avif", page_png(fmt="AVIF")),
                                     ("3.jpg", page_png(fmt="JPEG")), ("4.gif", page_png(fmt="GIF")), ("5.png", page_png())])) as r:
            kinds = (await r.json())["id"]
        check(await wait_state(s, base, kinds, ("done",), headers=H), "a project of five kinds of pictures is done")
        async with s.get(f"{base}/api/projects/{kinds}", headers=H) as r:
            names = [p["src"] for p in (await r.json())["pages"]]
        for name, want in zip(names, ("webp", "avif", "jpeg", "gif", "png")):
            async with s.get(f"{base}/api/projects/{kinds}/file/src/{name}", headers=H) as r:
                check(r.status == 200 and r.headers.get("Content-Type") == "image/" + want,
                      f"an original is served as the picture it is ({name}: {r.headers.get('Content-Type')})")
        async with s.post(f"{base}/api/projects/{jid}/edits", json={"names": {"set": {"タロウ": "타로"}}}) as r:
            check(r.status == 401, "POST edits without the token -> 401")
        async with s.post(f"{base}/api/projects/{jid}/edits", json={"names": {"set": {"タロウ": "타로"}}}, headers=H) as r:
            check(r.status == 200 and (await r.json())["names"]["set"]["タロウ"]["tr"] == "타로", "POST edits with the header -> 200")
        # ?token= is taken nowhere (a token in an address ends up in histories and logs)
        for route in (f"/api/projects/{jid}/file/out/001.png", f"/api/projects/{jid}/download", "/api/events", "/api/projects",
                      f"/api/projects/{jid}", "/api/info"):
            async with s.get(f"{base}{route}?token=s3cret-made-up") as r:
                check(r.status == 401, f"?token= refused on {route.replace(jid, '<id>')}")
        await download_tickets(s, base, jid, app, H)
        async with s.get(base + "/api/events") as r:
            check(r.status == 401, "events without token -> 401")
        resp, task, got = await open_events(s, base + "/api/events", headers=H)
        check(resp.status == 200, "events with the header -> 200")
        await s.post(f"{base}/api/projects/{jid}/rename", json={"title": "x"}, headers=H)
        for _ in range(30):
            if any(b.startswith("event: project") for b in got):
                break
            await asyncio.sleep(0.1)
        check(any(b.startswith("event: project") for b in got), "token on: SSE event received")
        task.cancel()
        resp.close()
    await runner.cleanup()


def hub_drop():
    """A slow client is dropped, never waited for."""
    async def go():
        h = server.Hub(size=3)
        h.loop = asyncio.get_running_loop()
        sub = h.subscribe()
        for i in range(10):
            h.notify("project", {"i": i})
        await asyncio.sleep(0.05)
        check(sub["dropped"] and sub["q"].qsize() == 3, "hub: a full client queue is dropped, notify never blocks")
        h.loop = None
        h.notify("project", {})   # no loop: ignored
        check(True, "hub: notify without a loop is ignored")
    asyncio.run(go())


async def main_cors():
    """A page hosted on another origin (server.cors_origins) + the shipped fonts route."""
    froot = os.path.join(root, "fonts_cors")
    os.makedirs(froot)
    with open(os.path.join(froot, "Bangers-Regular.ttf"), "wb") as f:
        f.write(b"made-up font bytes")
    with open(os.path.join(froot, "secret.txt"), "w") as f:
        f.write("x")
    cfg = make_cfg(root, fake.url, server={"token": "made-up-token", "cors_origins": ["https://pages.example"]},
                   paths={"fonts": froot})
    runner, app, base = await start(cfg)
    ok, bad = {"Origin": "https://pages.example"}, {"Origin": "https://other.example"}
    auth = {"Authorization": "Bearer made-up-token"}
    async with aiohttp.ClientSession() as s:
        async with s.options(base + "/api/projects", headers={**ok, "Access-Control-Request-Method": "POST",
                                                              "Access-Control-Request-Headers": "authorization,content-type"}) as r:
            check(r.status == 204 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example"
                  and "POST" in r.headers.get("Access-Control-Allow-Methods", "")
                  and "authorization" in r.headers.get("Access-Control-Allow-Headers", "").lower(), "preflight answered without a token")
        async with s.options(base + "/api/projects", headers={**bad, "Access-Control-Request-Method": "POST"}) as r:
            check("Access-Control-Allow-Origin" not in r.headers and r.status >= 400, "preflight from an unknown origin: no CORS headers")
        async with s.get(base + "/api/info", headers={**ok, **auth}) as r:
            info = await r.json()
            check(r.status == 200 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example"
                  and "Origin" in r.headers.get("Vary", ""), "an allowed origin gets the CORS headers on a reply")
        async with s.get(base + "/api/info", headers=ok) as r:
            check(r.status == 401 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example", "a 401 carries them too (the page can read the error)")
        async with s.get(base + "/api/nothing-here", headers={**ok, **auth}) as r:
            check(r.status == 404 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example", "a 404 carries them too")
        async with s.get(base + "/api/info", headers={**bad, **auth}) as r:
            check(r.status == 200 and "Access-Control-Allow-Origin" not in r.headers, "another origin gets none")
        resp, task, got = await open_events(s, base + "/api/events", headers=auth)
        check(resp.status == 200 and "Access-Control-Allow-Origin" not in resp.headers, "events without an Origin: plain")
        task.cancel()
        resp.close()
        async with s.get(base + "/api/events", headers={**ok, **auth},
                         timeout=aiohttp.ClientTimeout(total=None, sock_read=None)) as r:
            check(r.status == 200 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example", "the event stream carries them")
        # ---- shipped fonts
        faces = info.get("faces") or []
        check([f["file"] for f in faces] == ["Bangers-Regular.ttf"] and faces[0]["family"] == "Bangers", f"info.faces lists the shipped fonts ({faces})")
        en = info["langs"]["en"]["target"]
        check("en_shout" in en["fonts"] and en["css"]["en_shout"] == ["Bangers", 400, "normal"] and en["default_font"] in en["fonts"],
              "the pickers offer the installed fonts; css = family, weight, style")
        async with s.get(base + "/fonts/Bangers-Regular.ttf", headers=ok) as r:
            check(r.status == 200 and await r.read() == b"made-up font bytes" and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example"
                  and "max-age" in r.headers.get("Cache-Control", ""), "GET /fonts/<file>: no token needed, CORS headers, cached")
            check(r.headers.get("Content-Type") == "font/ttf", f"GET /fonts/<file>: sent as a font ({r.headers.get('Content-Type')})")
        async with s.get(base + "/fonts/secret.txt") as r:
            check(r.status == 404, "only registered font files are served")
        async with s.get(base + "/fonts/..%2Fgpu.lock") as r:
            check(r.status == 404, "no path tricks")
    await runner.cleanup()
    from transapp.worker import fonts as lettering_fonts
    lettering_fonts.set_dir(os.path.join(server.config.REPO, "fonts"))


async def main_guard():
    """Only the app's own page and local programs: a foreign Host (DNS rebinding) gets 421, a request of another site that
    changes something gets 403, a JSON body without its content type 415; the page, programs and listed names pass."""
    groot = os.path.join(root, "guard")
    cfg = make_cfg(groot, fake.url, server={"cors_origins": ["https://pages.example"], "hosts": ["app.example.test"]})
    runner, app, base = await start(cfg)
    port = int(base.rsplit(":", 1)[1])
    evil = {"Origin": "https://evil.example"}
    async with aiohttp.ClientSession() as s:
        async with s.post(base + "/api/projects", data=form([("a.png", page_png())], {"src": "ja", "dst": "ko"})) as r:
            jid = (await r.json())["id"]
        check(await wait_state(s, base, jid, ("done",)), "guard: a project made by a program (no Origin)")

        async def n_jobs():
            async with s.get(base + "/api/projects") as r:
                return len((await r.json())["jobs"])

        async def state():
            async with s.get(f"{base}/api/projects/{jid}") as r:
                return r.status, (await r.json()).get("state")

        # ---- a form or a script of another site: refused before any handler, nothing made, stopped or deleted
        n0, st0 = await n_jobs(), await state()
        cross = [
            ("/api/projects", "urls=http%3A%2F%2F192.168.0.1%2Fx&title=made-up", "application/x-www-form-urlencoded"),
            ("/api/projects", "urls=http://192.168.0.1/x", "text/plain"),
            (f"/api/projects/{jid}/stop", "x=1", "text/plain"),
            (f"/api/projects/{jid}/delete", "x=1", "application/x-www-form-urlencoded"),
            (f"/api/projects/{jid}/edits", '{"names": {"set": {"タロウ": "x"}}}', "text/plain"),
            ("/api/llm/stop", "", "text/plain"),
            ("/api/favorites", '{"id": "x", "on": true}', "text/plain"),
        ]
        for path, body, ctype in cross:
            for hdr in (evil, {"Origin": "null"}, {**evil, "Sec-Fetch-Site": "cross-site"}):
                async with s.post(base + path, data=body, headers={**hdr, "Content-Type": ctype}) as r:
                    b = await r.json()
                check(r.status == 403 and b.get("code") == "bad_origin" and b.get("error"),
                      f"cross-site {ctype} POST {path.split('/')[-1]} ({hdr['Origin']}): 403 bad_origin ({r.status} {b})")
        mp = form([("a.png", page_png())], {"src": "ja", "dst": "ko"})
        async with s.post(base + "/api/projects", data=mp, headers=evil) as r:
            check(r.status == 403, "a multipart form of another site: 403")
        async with s.post(base + "/api/projects", json={"urls": "", "title": "x"}, headers={"Sec-Fetch-Site": "cross-site"}) as r:
            check(r.status == 403, "Sec-Fetch-Site: cross-site without an Origin: 403")
        async with s.post(base + "/api/projects", json={"urls": "", "title": "x"},
                          headers={"Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "cross-site"}) as r:
            check(r.status == 403, "Sec-Fetch-Site: cross-site from an origin not in cors_origins: 403")
        async with s.post(base + "/api/projects", json={"urls": "", "title": "x"}, headers={"Origin": f"http://127.0.0.1:{port + 1}"}) as r:
            check(r.status == 403, "another port of this machine is another site: 403")
        for o in ("http://[::1", f"http://127.0.0.1:{port}/x", f"ftp://127.0.0.1:{port}", f"http://user@evil.example:{port}"):
            async with s.post(base + "/api/projects", json={"urls": "", "title": "x"}, headers={"Origin": o}) as r:
                check(r.status == 403, f"a malformed or foreign Origin {o}: 403 ({r.status})")
        edits = f"{base}/api/projects/{jid}/edits"
        one_line = {"pages": [{"page": "001", "units": [{"id": 1, "tr": "다른 사이트의 줄"}]}], "names": {"set": {"タロウ": "x"}}}
        for hdr in (evil, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}, {"Origin": f"http://127.0.0.1:{port + 1}"}):
            async with s.post(edits, json=one_line, headers=hdr) as r:
                b = await r.json()
            check(r.status == 403 and b.get("code") == "bad_origin", f"POST edits as JSON from another site ({hdr}): 403 bad_origin ({r.status})")
        async with s.get(f"{base}/api/projects/{jid}") as r:
            det = await r.json()
        check("names" not in det and det["glossary"] == {} and det["pages"][0]["units"][0]["tr"] != "다른 사이트의 줄" and det["pages"][0]["hist"]["n"] == 0,
              "… no line, name or step came of them")
        check(await n_jobs() == n0 and await state() == st0, f"nothing was made, stopped or deleted ({st0})")
        async with s.get(base + "/api/projects", headers=evil) as r:
            check(r.status == 200 and "Access-Control-Allow-Origin" not in r.headers,
                  "a GET with a foreign Origin is answered without CORS headers (its page cannot read it)")

        # ---- the own page, programs, cors_origins and server.hosts pass
        for hdr, what in (({"Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"}, "the own origin"),
                          ({"Origin": f"http://localhost:{port}"}, "the own origin by name"),
                          ({}, "no Origin (a program)"),
                          ({"Origin": "https://pages.example", "Sec-Fetch-Site": "cross-site"}, "a cors_origins origin"),
                          ({"Host": "app.example.test", "Origin": "https://app.example.test"}, "a server.hosts name, https"),
                          ({"Host": f"localhost:{port}"}, "Host localhost:<port>"),
                          ({"Host": f"[::1]:{port}"}, "Host [::1]:<port>")):
            async with s.post(f"{base}/api/projects/{jid}/rename", json={"title": "Guarded"}, headers=hdr) as r:
                b = await r.json()
            check(r.status == 200 and b == {"title": "Guarded"}, f"POST rename from {what}: 200 ({r.status} {b})")
        async with s.post(edits, json={"names": {"set": {"タロウ": "타로"}}},
                          headers={"Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": "same-origin"}) as r:
            b = await r.json()
        check(r.status == 200 and b.get("glossary") == {"タロウ": "타로"}, f"POST edits from the own origin: 200 ({r.status})")
        async with s.options(base + "/api/projects", headers={"Origin": "https://pages.example", "Access-Control-Request-Method": "POST",
                                                              "Access-Control-Request-Headers": "content-type"}) as r:
            check(r.status == 204 and r.headers.get("Access-Control-Allow-Origin") == "https://pages.example", "preflight of cors_origins: 204")

        # ---- a foreign Host (DNS rebinding): 421 on every /api route, the event stream too; the page itself is served
        for host in ("evil.example", f"evil.example:{port}", f"127.0.0.1:{port + 1}", "127.0.0.1", f"app.example.test.evil:{port}", "[::1"):
            async with s.get(base + "/api/projects", headers={"Host": host}) as r:
                b = await r.json()
            check(r.status == 421 and b.get("code") == "bad_host" and b.get("error"), f"GET with Host {host}: 421 bad_host ({r.status})")
        async with s.post(f"{base}/api/projects/{jid}/delete", json={}, headers={"Host": f"evil.example:{port}"}) as r:
            check(r.status == 421, "POST with a foreign Host: 421")
        async with s.post(edits, json=one_line, headers={"Host": f"evil.example:{port}"}) as r:
            check(r.status == 421 and (await r.json()).get("code") == "bad_host", "POST edits with a foreign Host: 421")
        async with s.get(base + "/api/events", headers={"Host": f"evil.example:{port}"}) as r:
            check(r.status == 421, "the event stream with a foreign Host: 421")
        async with s.get(f"{base}/api/projects/{jid}/file/src/001", headers={"Host": f"evil.example:{port}"}) as r:
            check(r.status == 421, "a page picture with a foreign Host: 421")
        async with s.get(base + "/", headers={"Host": f"evil.example:{port}"}) as r:
            check(r.status == 200 and "made-up page" in await r.text(), "the page itself (no data) under any Host")

        # ---- odd ports in Host or Origin (raw bytes: the client library would refuse them): 421 / 403, never 500, no traceback
        import logging
        errs = []

        class Keep(logging.Handler):
            def emit(self, rec):
                errs.append(rec.getMessage())

        keep = Keep(logging.ERROR)
        logging.getLogger("aiohttp").addHandler(keep)

        async def raw_status(head):
            rd, wr = await asyncio.open_connection("127.0.0.1", port)
            wr.write(head + b"Connection: close\r\n\r\n")
            await wr.drain()
            line = (await rd.readline()).decode("latin-1").strip()
            wr.close()
            return line

        nines = b"9" * 4301
        for host in (b"127.0.0.1:\xc2\xb2", b"127.0.0.1:\xe2\x91\xa0", b"[::1]:\xc2\xb2", b"127.0.0.1:" + nines, b"127.0.0.1:123456"):
            line = await raw_status(b"GET /api/projects HTTP/1.1\r\nHost: " + host + b"\r\n")
            check(line.startswith("HTTP/1.1 421"), f"Host with the port {host[10:22]!r}…: 421, not 500 ({line})")
        for origin in (b"http://127.0.0.1:\xc2\xb2", b"http://127.0.0.1:" + nines):
            line = await raw_status(f"POST /api/projects/{jid}/stop HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n".encode()
                                    + b"Origin: " + origin + b"\r\nContent-Length: 0\r\n")
            check(line.startswith("HTTP/1.1 403"), f"Origin with the port {origin[17:29]!r}…: 403, not 500 ({line})")
        logging.getLogger("aiohttp").removeHandler(keep)
        check(not errs, f"no error logged for the odd ports ({errs[:1]})")

        # ---- JSON only with its content type (415 bad_content_type); a program's stop without a body still works
        for method, path, body in (("POST", f"/api/projects/{jid}/rename", '{"title": "x"}'),
                                   ("POST", f"/api/projects/{jid}/edits", '{"names": {"set": {"x": "y"}}}'),
                                   ("POST", "/api/projects", '{"urls": "", "title": "x"}'),
                                   ("POST", "/api/favorites", '{"id": "x", "on": true}'),
                                   ("POST", "/api/favorites/order", '{"ids": []}'),
                                   ("POST", "/api/orders", '{"ids": []}'),
                                   ("PUT", "/api/settings", "{}")):
            for ctype in ("text/plain", "application/x-www-form-urlencoded", None):
                hdr = {"Content-Type": ctype} if ctype else {}
                async with s.request(method, base + path, data=body.encode(), headers=hdr, skip_auto_headers=["Content-Type"]) as r:
                    b = await r.json()
                check(r.status == 415 and b.get("code") == "bad_content_type", f"{method} {path.split('/')[-1]} as {ctype}: 415 ({r.status} {b})")
        async with s.post(base + "/api/projects", data="urls=&title=x", headers={"Content-Type": "application/x-www-form-urlencoded"}) as r:
            check(r.status == 415 and await n_jobs() == n0, "create: no urlencoded form any more (415), nothing made")
        async with s.post(f"{base}/api/projects/{jid}/stop", skip_auto_headers=["Content-Type"]) as r:
            check(r.status == 200, "POST stop without a body or a content type (a program): 200")
        async with s.post(f"{base}/api/projects/{jid}/rename", data=b"{not json", headers={"Content-Type": "application/json"}) as r:
            check(r.status == 400 and (await r.json())["error"] == "send a JSON body", "bad JSON with the right type: 400")
    await runner.cleanup()


asyncio.run(main_open())
asyncio.run(main_token())
async def main_file_errors():
    """A file error's answer holds its reason, never the server's own path (a project folder under the data folder); the
    full error goes to the server's log."""
    # _err itself, without a server: a made-up absolute path must not reach the answer
    for exc, want in ((FileExistsError(17, "File exists", "/abs/path"), "File exists"),
                      (FileNotFoundError(2, "No such file or directory", "/abs/path/x/src"), "No such file or directory"),
                      (PermissionError(13, "Permission denied", "/abs/path"), "Permission denied")):
        resp = server._err(exc)
        body = json.loads(resp.body)
        check(body == {"error": want} and "/abs/path" not in resp.body.decode(),
              f"_err gives a file error's reason only, no path ({body})")
    check(json.loads(server._err(ValueError("a project x exists already")).body) == {"error": "a project x exists already"},
          "…and another exception keeps its own text")
    cfg = make_cfg(os.path.join(root, "fileerr"), fake.url, limits={"max_pages": 300, "max_upload_mb": 1})
    runner, app, base = await start(cfg)
    J = app["jobs_for"]("local")
    jid = await asyncio.to_thread(J.create, "made-up", [], [("p.png", page_png())], {"src": "ja", "dst": "en"}, False)
    # a real route that fails on a file error: the project's folder is gone, so reading its job.json raises FileNotFoundError
    import shutil as _shutil
    _shutil.rmtree(J.path(jid), ignore_errors=True)
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{base}/api/projects/{jid}") as r:
            st, text = r.status, await r.text()
        body = json.loads(text)
        check(st == 404 and isinstance(body.get("error"), str) and "No such file" not in body["error"].lower()
              and root not in text and "/" not in body["error"],
              f"a route failing on a file error answers without the server's path ({st} {body})")
        async with s.get(f"{base}/api/projects/{jid}/src/p.png") as r2:
            st2, text2 = r2.status, await r2.text()
        check(st2 in (404, 400) and root not in text2 and "/abs" not in text2,
              f"…also the file route ({st2} {text2[:80]!r})")
    await runner.cleanup()


asyncio.run(main_cors())
async def main_huge_numbers():
    """A huge number is a plain 400 (not a bare HTML 500), and an unexpected error answers JSON with a code while the
    traceback goes to the log; aiohttp's own 404 and the event stream keep working."""
    cfg = make_cfg(os.path.join(root, "huge_numbers"), fake.url, limits={"max_pages": 300, "max_upload_mb": 1})
    app0 = server.make_app(cfg)

    async def boom(request):
        """A route that lets an unexpected error escape: the guard middleware must answer JSON, not bare HTML."""
        raise RuntimeError("made-up explosion")
    app0.router.add_get("/api/__test_boom", boom)   # before anything is served: the router is frozen on the first request
    runner, app, base = await start(cfg, app=app0)
    J = app["jobs_for"]("local")
    jid = await asyncio.to_thread(J.create, "made-up", [], [("p.png", page_png())], {"src": "ja", "dst": "en"}, False)
    # a layout with one line (as the reader leaves it), so the edit route has a line to refuse a value for
    _laydir = J.path(jid, "layout")
    os.makedirs(_laydir, exist_ok=True)
    with open(os.path.join(_laydir, "001.json"), "w") as f:
        json.dump({"w": 800, "h": 1200, "blocks": [{"id": 1, "bbox": [0, 0, 100, 100], "src": "MADE UP"}],
                   "units": [{"id": 1, "blocks": [1], "src": "MADE UP"}]}, f)
    huge, inf, nan = 10 ** 400, float("inf"), float("nan")
    async with aiohttp.ClientSession() as s:
        # size: the create route answers the plain message, 400
        for name, v in (("a 400-digit integer", huge), ("1e400", inf), ("NaN", nan)):
            fd = form([("p.png", page_png())], {"src": "ja", "dst": "en", "size": v})
            async with s.post(base + "/api/projects", data=fd) as r:
                b = await r.json()
            check(r.status == 400 and b == {"error": "size: a number from 0.6 to 1.6"},
                  f"POST /api/projects with size {name} -> 400, the plain message ({r.status} {b})")
        # scale / box through the edit route (a JSON body keeps the huge int and the non-finite floats)
        for name, v in (("a 400-digit integer", huge), ("1e400", inf), ("NaN", nan)):
            async with s.post(f"{base}/api/projects/{jid}/edit",
                              json={"page": "001", "units": [{"id": 1, "scale": v}]}) as r:
                b = await r.json()
            check(r.status == 400 and b.get("error") == "line 1: scale is a number",
                  f"POST edit with scale {name} -> 400 ({r.status} {b})")
            async with s.post(f"{base}/api/projects/{jid}/edit",
                              json={"page": "001", "units": [{"id": 1, "box": [v, 0, 100, 100]}]}) as r:
                b = await r.json()
            check(r.status == 400 and "box" in b.get("error", ""),
                  f"POST edit with a box holding {name} -> 400 ({r.status} {b})")
        # ➕ addbox (SPEC_AddTextBox): the route's own shape — a body with no box, a box that is refused, and the
        # 404 for a page the project does not have (each with its own code, so a broken route is told from a refusal)
        async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json={"src": "x", "tr": "y"}) as r:
            b = await r.json()
        check(r.status == 400 and "box" in b.get("error", ""),
              f"POST addbox with no box -> 400 naming box ({r.status} {b})")
        async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json={"box": [0, 0, 5, 5], "src": "x", "tr": "y"}) as r:
            b = await r.json()
        check(r.status == 400 and "at least 8 x 8" in b.get("error", ""),
              f"POST addbox with an 5 x 5 box -> 400, the plain message ({r.status} {b})")
        # a page the project does not list is 404 no_page, as …/hide and …/show answer it (the card reads a 404 on this
        # route as "this server has no addbox yet", so a 400 here would be shown as a real error instead of the truth)
        # (".." is not here on purpose: the HTTP client strips it from the path before any route sees it, so it would test
        #  the client, not the page rule. "999" and ".hidden" are the two shapes that really reach the handler.)
        for bad_page in ("999", ".hidden"):
            async with s.post(f"{base}/api/projects/{jid}/pages/{bad_page}/addbox",
                              json={"box": [10, 10, 100, 100], "src": "x", "tr": "y"}) as r:
                b = await r.json()
            check(r.status == 404 and b.get("code") == "no_page",
                  f"POST addbox on page {bad_page!r} -> 404 no_page ({r.status} {b})")
        # … and the same through …/hide, which the addbox route must answer as (the rule is the app's one page rule)
        async with s.post(f"{base}/api/projects/{jid}/pages/999/hide", json={}) as r:
            bh = await r.json()
        check(r.status == 404 and bh.get("code") == "no_page",
              f"POST hide on a page the project does not have -> 404 no_page, as addbox does ({r.status} {bh})")
        async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json={"box": [10, 10, 100, 100], "dry": "yes"}) as r:
            b = await r.json()
        check(r.status == 400 and "dry" in b.get("error", ""),
              f"POST addbox with a dry that is no boolean -> 400 ({r.status} {b})")
        # "look": the box is drawn, not added: it is looked at, nothing is written; it takes box and kind only
        asked, was = [], J.box_ahead
        J.box_ahead = lambda *a: asked.append(a) or {"letters": True}
        try:
            for body, ok in (({"box": [10, 10, 100, 100], "look": True}, True), ({"box": [10, 10, 100, 100], "kind": "sfx", "look": True}, True),
                             ({"box": [10, 10, 100, 100], "look": "yes"}, False), ({"box": [10, 10, 100, 100], "look": True, "src": "x"}, False),
                             ({"look": True}, False)):
                async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json=body) as r:
                    b = await r.json()
                check((r.status == 200 and b == {"letters": True}) if ok else (r.status == 400 and b.get("error")),
                      f"POST addbox {body} -> {'whether it holds letters' if ok else 'refused, 400'} ({r.status} {b})")
        finally:
            J.box_ahead = was
        check(asked == [(jid, "001", [10, 10, 100, 100], None), (jid, "001", [10, 10, 100, 100], "sfx")],
              f"... only the two proper ones reached the look ({asked})")
        # "only": the preview's reading alone
        asked, was = [], J.addbox
        J.addbox = lambda *a, **k: asked.append(k) or {"src": "x", "tr": ""}
        try:
            for body, ok in (({"dry": True, "only": "src"}, True), ({"dry": True}, True), ({"only": "src"}, False), ({"dry": False, "only": "src"}, False),
                             ({"dry": True, "only": "tr"}, False), ({"dry": True, "only": None}, False), ({"dry": True, "only": ["src"]}, False)):
                async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json={"box": [10, 10, 100, 100], **body}) as r:
                    b = await r.json()
                check((r.status == 200 and b == {"src": "x", "tr": ""}) if ok else (r.status == 400 and "only" in b.get("error", "")),
                      f"POST addbox {body} -> {'answered' if ok else 'refused, 400'} ({r.status} {b})")
        finally:
            J.addbox = was
        check([(k["dry"], k["only"]) for k in asked] == [(True, "src"), (True, None)], f"... only the two proper ones reached the box ({asked})")
        async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox", json={"box": [0, 0, 5, 5], "look": True}) as r:
            b = await r.json()
        check(r.status == 400 and "at least 8 x 8" in b.get("error", ""), f"a look at a 5 x 5 box -> 400 as the add ({r.status} {b})")
        async with s.post(f"{base}/api/projects/{jid}/pages/001/hide", json={"box": [10, 10, 100, 100]}) as r:
            b = await r.json()
        check(r.status == 400 and "addbox" in b.get("error", ""),
              f"POST hide with addbox fields -> 400 (the two routes are told apart, {r.status} {b})")
        # a page whose 🈂 / 🔎 has not brought its lines: the REAL call answers 409 page_waiting — and so must a preview,
        # or the card would show a translation made against lines that are about to be replaced and then commit it.
        # The state is written straight into job.json (asking through the route would start a run and clear it again).
        # (a `translate` redo keeps the layout and drops the trans file: with both still on disk the page counts as
        #  finished and the wait check would pass for the wrong reason)
        J._set(jid, redo=[{"page": "001", "what": "translate"}])
        try:
            os.remove(J.path(jid, "trans", "001.json"))   # (this project's run never made one: it is a hand-written page)
        except OSError:
            pass
        for dry in (False, True):
            async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox",
                              json={"box": [10, 10, 100, 100], "src": "x", "tr": "y", "dry": dry}) as r:
                b = await r.json()
            what = "a preview" if dry else "the call"
            check(r.status == 409 and b.get("code") == "page_waiting",
                  f"addbox: {what} on a page waiting for its re-translate -> 409 page_waiting ({r.status} {b})")
        check(not os.path.isfile(J.path(jid, "trans", "001.json")) and bool(J.read(jid).get("redo")),
              "the waiting state is really set (no trans file, a translate in redo)")
        J._set(jid, redo=[])   # (off again: the busy checks below must fail on `busy` alone)
        # a project being worked on right now: 409 busy with its code (not a 400 that reads like a bad box)
        J.current = jid
        try:
            for dry in (False, True):
                async with s.post(f"{base}/api/projects/{jid}/pages/001/addbox",
                                  json={"box": [10, 10, 100, 100], "src": "x", "tr": "y", "dry": dry}) as r:
                    b = await r.json()
                what = "a preview" if dry else "the call"
                check(r.status == 409 and b.get("code") == "busy",
                      f"addbox: {what} on a project being worked on -> 409 busy ({r.status} {b})")
        finally:
            J.current = None
        # the fallback: the /api/__test_boom route added above raises a plain RuntimeError -> JSON 500 with the code
        async with s.get(base + "/api/__test_boom") as r:
            ct, st, b = r.headers.get("Content-Type"), r.status, await r.text()
        check(st == 500 and ct.startswith("application/json")
              and json.loads(b) == {"error": server.SERVER_ERROR, "code": "server_error"},
              f"an unexpected error answers JSON 500 with the code ({st} {ct} {b[:70]})")
        check(st == 500 and ct.startswith("application/json")
              and json.loads(b) == {"error": server.SERVER_ERROR, "code": "server_error"},
              f"an unexpected error answers JSON 500 with the code ({st} {ct} {b[:70]})")
        # …aiohttp's own 404 still answers as before
        async with s.get(base + "/api/no-such-route") as r:
            check(r.status == 404 and (await r.json()).get("error") == "Not Found", "a 404 still answers as before")
        # …and the event stream still streams
        async with s.get(base + "/api/events") as r:
            first = await asyncio.wait_for(r.content.read(14), 10)
            check(r.status == 200 and first == b": connected\n\n", f"the event stream still works ({first!r})")
        # …and a page that is still open does not hold the app's quit (it did, for two minutes)
        async with s.get(base + "/api/events") as r:
            await asyncio.wait_for(r.content.read(14), 10)
            t0 = asyncio.get_running_loop().time()
            await runner.cleanup()
            took = asyncio.get_running_loop().time() - t0
            check(took < 30, f"the server ends although a page's event stream is open ({took:.1f} s)")
    await runner.cleanup()


asyncio.run(main_guard())
asyncio.run(main_file_errors())
asyncio.run(main_huge_numbers())
hub_drop()
tickets_bounded()
fake.stop()
check.done()
