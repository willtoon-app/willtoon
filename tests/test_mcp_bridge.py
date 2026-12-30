# SPDX-License-Identifier: AGPL-3.0-only
"""The local MCP bridge (mcp/willtoon_mcp.mjs, docs/MCP.md) driven over stdio against the real server (transapp/server.py)
with the stand-in worker and the stand-in translator: no models, no GPU. Checks the MCP handshakes of both eras
(2026-07-28 per-request _meta + server/discover; initialize for the earlier revisions), tools/list = mcp/tools.json, a
whole session (list, read lines, edit, style, keep, correct the source, translate again, page redo, rename, reading
direction, strip, links, stars, order, settings, picture, export, new project, delete), the eight drawing tools on a
made-up page with frames and one 3 px opening (areas, fills by point and number, leak, strokes and both erasers, frame
shapes, undo, clear, stale, limits; the agent's fill = the core's fill), the page's history (get_history, undo, redo:
who-labels, undo / redo of the user's and the agent's edits, the base, the lock, undo_drawing as the alias), the six tools
of the edit features (find_in_project, replace_in_project, get_names, set_name, move_line, get_page_colors: against the
server, and with made-up back ends for what goes to the multi-page edit; the pattern's time limit), error cases (unknown
tool, bad arguments, missing project / page / line, busy, server unreachable, pictures off) and malformed JSON-RPC.
The checks that need the server's multi-page edit (POST …/edits) are skipped, with a line saying so, on a server
without that route.
Made-up pages only. Usage: <python> tests/test_mcp_bridge.py"""
import asyncio
import base64
import hashlib
import io
import json
import os
import re
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import server  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
try:   # the layered-PSD tool's own readers: skipped, with a line, where they are not installed
    from psd_tools import PSDImage  # noqa: F401
    from PIL import Image as PILImage
    import photoshopapi  # noqa: F401
    PSD_READER = True
except Exception:
    PSD_READER = False
BRIDGE = os.path.join(REPO, "mcp", "willtoon_mcp.mjs")
TOOLS = json.load(open(os.path.join(REPO, "mcp", "tools.json"), encoding="utf-8"))
NODE = shutil.which("node")
MODERN = "2026-07-28"
META = {"io.modelcontextprotocol/protocolVersion": MODERN, "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "made-up-test-client", "version": "0"}}
EDIT_TOOLS = ["find_in_project", "replace_in_project", "get_names", "set_name", "move_line", "get_page_colors"]

check = Check()
root = tmp_root("mcp_")
fake = FakeLLM().start()
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


class Bridge:
    """One bridge process; every stdout line is parsed (a line that is not JSON fails the test)."""

    def __init__(self, *args):
        self.args, self.next_id, self.waiters, self.extra, self.bad_lines = args, 0, {}, [], []

    async def start(self):
        self.p = await asyncio.create_subprocess_exec(NODE, BRIDGE, *self.args, stdin=asyncio.subprocess.PIPE,
                                                      stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                      limit=64 * 1024 * 1024)
        self.reader = asyncio.create_task(self._read())
        return self

    async def _read(self):
        while True:
            line = await self.p.stdout.readline()
            if not line:
                return
            try:
                msg = json.loads(line)
            except ValueError:
                self.bad_lines.append(line[:200])
                continue
            fut = self.waiters.pop(msg.get("id"), None) if isinstance(msg, dict) else None
            if fut and not fut.done():
                fut.set_result(msg)
            else:
                self.extra.append(msg)

    async def raw(self, text, rid=None, timeout=60):
        """Send one line; wait for the answer with id rid (None = no wait)."""
        fut = None
        if rid is not None:
            fut = asyncio.get_running_loop().create_future()
            self.waiters[rid] = fut
        self.p.stdin.write(text.encode() + b"\n")
        await self.p.stdin.drain()
        return await asyncio.wait_for(fut, timeout) if fut else None

    async def rpc(self, method, params=None, modern=True, timeout=120):
        self.next_id += 1
        params = dict(params or {})
        if modern:
            params["_meta"] = META
        return await self.raw(json.dumps({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params}),
                              self.next_id, timeout)

    async def tool(self, name, args=None, modern=True, timeout=120):
        r = await self.rpc("tools/call", {"name": name, "arguments": args or {}}, modern, timeout)
        return r.get("result") or r

    async def close(self):
        self.p.stdin.close()
        try:
            code = await asyncio.wait_for(self.p.wait(), 15)
        except asyncio.TimeoutError:
            self.p.kill()
            code = None
        await self.reader
        self.stderr = (await self.p.stderr.read()).decode("utf-8", "replace")
        return code


def sc(res):
    return res.get("structuredContent") or {}


def err_code(res):
    return res.get("isError") and sc(res).get("error", {}).get("code")


def expected_tools():
    return [{"name": t["name"], "title": t["title"], "description": t["description"], "inputSchema": t["inputSchema"],
             "annotations": t["annotations"], "_meta": {"willtoon/costs": t["costs"], "willtoon/routes": t["routes"]}}
            for t in TOOLS["tools"] if "local" in t["routes"]]


def tools_json_shape():
    names = [t["name"] for t in TOOLS["tools"]]
    check(len(names) == len(set(names)) and all(n.replace("_", "").isalnum() and n.islower() for n in names),
          f"tools.json: {len(names)} unique plain names")
    ok = all(t["inputSchema"].get("type") == "object" and isinstance(t["costs"], bool) and t["description"]
             and isinstance(t["annotations"].get("readOnlyHint"), bool) and t["routes"] for t in TOOLS["tools"])
    check(ok, "every tool: object inputSchema, description, readOnlyHint, costs, routes")
    costs = {t["name"] for t in TOOLS["tools"] if t["costs"]}
    check(costs == {"correct_source", "translate_line_again", "apply_page_edits", "translate_page_again", "read_page_again",
                    "continue_project", "new_project",
                    "add_text_box"},   # 🤖 a box without its texts is read and translated
          f"the tools that start a model run are marked costs ({sorted(costs)})")
    destroy = {t["name"] for t in TOOLS["tools"] if t["annotations"].get("destructiveHint")}
    check(destroy == {"translate_page_again", "read_page_again", "delete_project", "page_action"}, f"destructive ones annotated ({sorted(destroy)})")
    by = {t["name"]: t for t in TOOLS["tools"]}
    hist = [by.get(n) or {} for n in ("get_history", "undo", "redo")]
    check(all(t.get("routes") == ["local", "hosted"] and t.get("costs") is False for t in hist) and hist[0]["annotations"]["readOnlyHint"] is True
          and "the same as undo" in by["undo_drawing"]["description"], "get_history, undo, redo: both routes, no costs; undo_drawing named the alias of undo")
    hosted = [t["name"] for t in TOOLS["tools"] if "hosted" in t["routes"]]
    new = [by.get(n) or {} for n in EDIT_TOOLS]
    # 53 tools now: export_script, import_script, export_psd and page_action were added. The first three are LOCAL ONLY:
    # the hosted service has no download route (a script or a layered PSD is read from the project's folder on this
    # machine, and the file the user takes away is written here). page_action reaches both routes (hosted: a sealed edit
    # task {page, page_action, confirm?} of the GPU job) — 37 of the 53 reach the hosted route. With the two
    # marked-lines tools (list_marked_lines, reply_to_mark; both routes; tests/test_mcp_marks.py): 55, 39 of them hosted.
    local_only = sorted(n for n, t in by.items() if t.get("routes") == ["local"])
    check("export_script" in local_only and "import_script" in local_only and "export_psd" in local_only
          and "page_action" in hosted and len(local_only) + len(hosted) == len(names),
          f"the script and layered-PSD tools are local-only, as the other local-only tools are; page_action is on both "
          f"({len(local_only)} local, {len(hosted)} hosted)")
    # 🤖 the agent's lettering tools bring it to 62: get_project_text, hand_in_translations, get_lettering_guide, get_lettering_facts, letter_lines,
    # get_line_review and add_text_box, all on both routes (tests/test_letter_tools.mjs tests them) — 46 of the 62 reach
    # the hosted route
    check(len(names) == 62 and len(hosted) == 46 and sum("local" in t["routes"] for t in TOOLS["tools"]) == 62,
          f"tools.json: 62 tools, all on the local route, 46 of them on the hosted one ({len(names)}, {len(hosted)})")
    # the picture flag the tab's picture gate reads (web/agent.js): a tool that hands out page pictures says so
    pics = {t["name"]: t.get("pictures") for t in TOOLS["tools"] if t.get("pictures")}
    check(pics == {"get_page_picture": "required", "letter_lines": "optional", "get_line_review": "required"},
          f"tools.json pictures: required on get_page_picture and get_line_review, optional on letter_lines ({pics})")
    pa = by.get("page_action") or {}
    check(pa.get("annotations", {}).get("destructiveHint") is True and pa.get("annotations", {}).get("readOnlyHint") is False
          and pa.get("costs") is False and pa.get("routes") == ["local", "hosted"]
          and set(pa.get("inputSchema", {}).get("properties", {})) >= {"project_id", "page", "action", "confirm"},
          "page_action: a writing, destructive tool without costs, both routes; project_id, page, action, confirm")
    check(all(t.get("routes") == ["local", "hosted"] and t.get("costs") is False and t.get("annotations", {}).get("openWorldHint") is False for t in new)
          and [t.get("annotations", {}).get("readOnlyHint") for t in new] == [True, False, True, False, False, True]
          and "px" not in by["move_line"]["inputSchema"]["properties"] and "two points = a straight line" in by["draw_strokes"]["description"],
          "the six tools of the edit features: both routes, no costs, the three readers read-only; draw_strokes says two points = a straight line")


async def start_server(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    app["jobs_for"]("local").poll = 0.1
    return runner, f"http://127.0.0.1:{port}"


async def made_up_project(base, title, n=2):
    fd = aiohttp.FormData()
    fd.add_field("title", title)
    fd.add_field("urls", "")
    fd.add_field("options", json.dumps({"src": "ja", "dst": "ko"}))
    for i in range(n):
        fd.add_field("pages", page_png(label=f"made-up {i + 1}"), filename=f"{i + 1:03d}.png", content_type="image/png")
    async with aiohttp.ClientSession() as s:
        async with s.post(base + "/api/projects", data=fd) as r:
            jid = (await r.json())["id"]
        for _ in range(400):
            async with s.get(f"{base}/api/projects/{jid}") as r:
                if (await r.json())["state"] == "done":
                    return jid
            await asyncio.sleep(0.1)
    return jid


LANGUAGE = re.compile(r"\b(?:English|German|Spanish|French|Indonesian|Italian|Japanese|Korean|Polish|Portuguese|Russian|Ukrainian|Vietnamese|Chinese)\b")


def no_list(res):
    """What an agent reads first about Willtoon: "many languages"; a list of names would grow old with the next language."""
    said = res.get("instructions") or ""
    return "from and into many languages" in said and not LANGUAGE.search(said)


async def protocol_modern(b):
    r = await b.rpc("server/discover")
    res = r.get("result", {})
    check(res.get("resultType") == "complete" and res.get("supportedVersions") == [MODERN] and "tools" in res.get("capabilities", {})
          and res.get("_meta", {}).get("io.modelcontextprotocol/serverInfo", {}).get("name") == "willtoon-mcp",
          "server/discover: complete, supportedVersions, tools capability, serverInfo")
    check(no_list(res), f"server/discover: many languages, none by name ({(res.get('instructions') or '')[:110]})")
    r = await b.rpc("tools/list")
    res = r.get("result", {})
    check(res.get("resultType") == "complete" and res.get("tools") == expected_tools() and res.get("cacheScope") == "public"
          and isinstance(res.get("ttlMs"), int), f"tools/list (2026-07-28) = mcp/tools.json ({len(res.get('tools') or [])} tools)")
    r = await b.rpc("tools/list", modern=False)
    check(r.get("error", {}).get("code") == -32602 and "protocolVersion" in r["error"]["message"],
          "a request without _meta and without initialize: -32602")
    b.next_id += 1
    r = await b.raw(json.dumps({"jsonrpc": "2.0", "id": b.next_id, "method": "tools/list",
                                "params": {"_meta": {**META, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}}}), b.next_id)
    check(r.get("error", {}).get("code") == -32022 and r["error"]["data"] == {"supported": [MODERN], "requested": "1900-01-01"},
          "an unknown protocol version: -32022 UnsupportedProtocolVersion with supported / requested")
    b.next_id += 1
    meta = {k: v for k, v in META.items() if k != "io.modelcontextprotocol/clientCapabilities"}
    r = await b.raw(json.dumps({"jsonrpc": "2.0", "id": b.next_id, "method": "tools/list", "params": {"_meta": meta}}), b.next_id)
    check(r.get("error", {}).get("code") == -32602, "_meta without clientCapabilities: -32602")
    r = await b.rpc("ping")
    check(r.get("result", {}).get("resultType") == "complete", "ping answered")


async def malformed(b):
    r = await b.raw("{not json", None)
    await asyncio.sleep(0.3)
    got = [m for m in b.extra if m.get("error", {}).get("code") == -32700 and m.get("id") is None]
    check(len(got) == 1, "a line that is not JSON: -32700 Parse error with id null")
    await b.raw(json.dumps([{"jsonrpc": "2.0", "id": 900, "method": "ping"}]), None)
    await b.raw(json.dumps({"jsonrpc": "2.0", "id": 901}), None)
    await b.raw(json.dumps({"jsonrpc": "1.0", "id": 902, "method": "ping"}), None)
    await b.raw(json.dumps({"jsonrpc": "2.0", "id": None, "method": "ping"}), None)
    await b.raw(json.dumps({"jsonrpc": "2.0", "id": 903, "result": {}}), None)   # a response sent to the server: dropped
    await b.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), None)   # a notification: no answer
    r = await b.raw(json.dumps({"jsonrpc": "2.0", "id": 904, "method": "nothing/here", "params": {"_meta": META}}), 904)
    check(r.get("error", {}).get("code") == -32601, "unknown method: -32601")
    r = await b.raw(json.dumps({"jsonrpc": "2.0", "id": 905, "method": "tools/list", "params": [1]}), 905)
    check(r.get("error", {}).get("code") == -32602, "params not an object: -32602")
    await asyncio.sleep(0.3)
    inval = [m for m in b.extra if m.get("error", {}).get("code") == -32600]
    check(len(inval) == 4 and [m.get("id") for m in inval].count(None) >= 2,
          f"a batch, a request without method, a wrong jsonrpc and an id null: -32600 each ({len(inval)})")
    check(not any(m.get("id") == 903 for m in b.extra), "a stray response and a notification get no answer")
    r = await b.rpc("tools/call", {"name": "no_such_tool", "arguments": {}})
    check(r.get("error", {}).get("code") == -32602 and "no_such_tool" in r["error"]["message"], "unknown tool: -32602 protocol error")
    r = await b.rpc("tools/call", {"name": "list_projects", "arguments": "x"})
    check(r.get("error", {}).get("code") == -32602, "arguments not an object: -32602")
    r = await b.rpc("tools/call", {"arguments": {}})
    check(r.get("error", {}).get("code") == -32602, "tools/call without a name: -32602")


async def session(b, base, jid, jid2, out_dir):
    T = b.tool
    info = sc(await T("get_app_info"))
    ko = info.get("languages", {}).get("ko", {}).get("as_target", {})
    check(set(info.get("languages", {})) == {"en", "de", "es", "fr", "id", "it", "ja", "ko", "pl", "pt", "ru", "uk", "vi",
                                            "zh-hans", "zh-hant"}
          and len(info.get("languages", {})) == 15
          and ko.get("fonts") and ko.get("directions") == ["horizontal"]
          and info.get("pictures_allowed") is True,
          "get_app_info: fifteen languages (each read and written), Korean fonts, one direction, pictures allowed")
    # every language is read: its as_source is a page-reading shape, never null and never a made-up one
    for code, L in (info.get("languages") or {}).items():
        check(L.get("as_source") is not None and set(L["as_source"]) == {"reads_right_to_left", "strip_ratio"},
              f"get_app_info: {code} as_source is a page-reading shape")
    check(set(info.get("sources") or []) <= set(info.get("languages") or {}), "get_app_info: sources names languages it lists")
    # P2-2: the flags an agent needs to choose direction / caps / honorifics per target, not a prose list that names only ja / en
    langs_i = info.get("languages") or {}
    caps = {c for c, L in langs_i.items() if (L.get("as_target") or {}).get("caps")}
    hon = {c for c, L in langs_i.items() if (L.get("as_target") or {}).get("honorifics")}
    dirs = {c: (L.get("as_target") or {}).get("directions") for c, L in langs_i.items()}
    check(caps == {"en", "de", "es", "fr", "id", "it", "pl", "pt", "vi"},
          f"get_app_info: as_target.caps on exactly the targets that default to capitals ({sorted(caps)})")
    check(hon == {"en", "de", "es", "fr", "id", "it", "pl", "pt", "ru", "uk", "vi"},
          f"get_app_info: as_target.honorifics on exactly the targets that have the option ({sorted(hon)})")
    check([c for c, d in dirs.items() if d and len(d) > 1] and set(c for c, d in dirs.items() if d and len(d) > 1) == {"ja", "zh-hans", "zh-hant"},
          f"get_app_info: only ja / zh-hans / zh-hant letter both ways ({ {c: d for c, d in dirs.items() if d and len(d) > 1} })")
    check(info["languages"]["ru"]["as_target"]["honorifics"] is True and info["languages"]["zh-hant"]["as_target"]["honorifics"] is False,
          "get_app_info: ru keeps the honorifics option, zh-hant does not")
    # 7.2: `exports` is the server's own list, word for word (transapp/server.py DOWNLOAD_KINDS via GET /api/info), so an
    # agent knows which of export_project / export_script / export_psd this server serves before calling one. Read the
    # endpoint here, not a made-up list: the tool must carry what this server builds.
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{base}/api/info") as r:
            served = (await r.json()).get("exports")
    check(isinstance(info.get("exports"), list), f"get_app_info: exports is a list ({type(info.get('exports')).__name__})")
    check(info.get("exports") == served, f"get_app_info: exports is the server's /api/info exports ({info.get('exports')} vs {served})")
    lst = sc(await T("list_projects"))
    ids = [c["id"] for c in lst.get("projects", [])]
    check(jid in ids and jid2 in ids and all(c["state"] == "done" for c in lst["projects"]), "list_projects: both made-up projects, done")
    # line 1 of page 001 lettered below the size floor: the fit report's faults (as the real letterer writes them)
    fitp = next(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(root, "data")) for f in fs
                if f == "001_fit.json" and os.path.basename(os.path.dirname(dp)) == jid)
    for p, said in ((fitp, ["small"]), (os.path.join(os.path.dirname(fitp), "002_fit.json"), [])):
        with open(p, encoding="utf-8") as f:
            fit = json.load(f)
        for e in fit.values():   # (the stand-in's lines keep the source's letters: that mark is not what this looks at)
            if isinstance(e, dict):
                e["faults"] = []
        fit["1"]["faults"] = said
        with open(p, "w", encoding="utf-8") as f:
            json.dump(fit, f)
    ch = sc(await T("get_project", {"project_id": jid}))
    check(ch.get("title") == "ZZ made-up harbour" and [p["page"] for p in ch.get("pages", [])] == ["001", "002"]
          and ch["pages"][0]["lettered"] and ch["pages"][0]["lines"] >= 1 and ch.get("from") == "ja" and ch.get("to") == "ko"
          and "lines" not in json.dumps(ch.get("options")), "get_project: head and one row per page, no line texts")
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001"}))
    lines = pl.get("lines", [])
    check(lines and lines[0]["translation"].startswith("TR1") and {"line", "kind", "source", "translation", "keep", "size", "font",
                                                                    "direction", "unsure", "waiting", "does_not_fit", "faults"} <= set(lines[0]),
          f"get_page_lines: {len(lines)} line(s) with source and translation")
    check(lines[0]["faults"] == ["small"] and not lines[0]["does_not_fit"] and all(isinstance(x["faults"], list) for x in lines)
          and ch["pages"][0]["flagged"] == 1 and ch["pages"][1]["flagged"] == 0,
          f"a line lettered too small: get_page_lines gives its faults, get_project counts it as flagged ({lines[0]['faults']}, "
          f"{[p.get('flagged') for p in ch['pages']]})")
    pl2 = sc(await T("get_page_lines", {"project_id": jid, "page": 2, "lines": [1]}))
    check(pl2.get("page") == "002" and [x["line"] for x in pl2.get("lines", [])] == [1], "a page by its position, one line asked")
    old = lines[0]["translation"]

    # ---- line edits
    r = await T("edit_line", {"project_id": jid, "page": "001", "line": 1, "text": "고친 줄입니다"})
    d = sc(r)
    check(not r.get("isError") and any("translation" in c for c in d.get("changed", [])) and d["lines_before"][0]["translation"] == old
          and "고친 줄입니다" in r["content"][0]["text"], "edit_line: the change is named, with the text before it")
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001", "lines": [1]}))
    check(pl["lines"][0]["translation"] == "고친 줄입니다", "the server has the new translation")
    r = await T("edit_line", {"project_id": jid, "page": "001", "line": 1, "text": "고친 줄입니다"})
    check(not r.get("isError") and sc(r).get("changed") == [], "the same text again: nothing changed, said so")
    other = next((k for k in ko["fonts"] if k != ch["options"]["font"]), None)
    r = await T("set_line_style", {"project_id": jid, "page": "001", "line": 1, "size": 1.25, **({"font": other} if other else {})})
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001", "lines": [1]}))
    check(not r.get("isError") and pl["lines"][0]["size"] == 1.25 and (not other or pl["lines"][0]["font"] == other)
          and any("letter size" in c for c in sc(r).get("changed", [])), f"set_line_style: size 1.25 and font {other}")
    r = await T("set_line_style", {"project_id": jid, "page": "001", "line": 1, "size": None})
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001", "lines": [1]}))
    check(pl["lines"][0]["size"] is None, "size null = automatic again")
    r = await T("set_line_style", {"project_id": jid, "page": "001", "line": 1, "direction": "v"})
    check(err_code(r) == "refused" and "one direction" in r["content"][0]["text"], "↕ on a Korean target: refused with the server's reason")
    r = await T("set_line_style", {"project_id": jid, "page": "001", "line": 1})
    check(err_code(r) == "bad_arguments", "set_line_style without size / font / direction: bad_arguments")
    r = await T("set_line_keep", {"project_id": jid, "page": "001", "line": 1, "keep": True})
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001", "lines": [1]}))
    check(not r.get("isError") and pl["lines"][0]["keep"] is True and "kept as original" in r["content"][0]["text"], "set_line_keep: kept")
    await T("set_line_keep", {"project_id": jid, "page": "001", "line": 1, "keep": False})
    r = await T("correct_source", {"project_id": jid, "page": "001", "line": 1, "source": "なおした せりふ"})
    d = sc(r)
    check(not r.get("isError") and d.get("queued_lines") == 1 and d.get("model_runs") == 1, "correct_source: corrected and queued for the translator")
    w = sc(await T("wait_for_project", {"project_id": jid, "timeout_seconds": 60}))
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "001", "lines": [1]}))
    check(w.get("state") == "done" and pl["lines"][0]["source"] == "なおした せりふ" and pl["lines"][0]["translation"].startswith("TR1 なおした")
          and pl["lines"][0].get("source_as_read") and not pl["lines"][0]["waiting"], "wait_for_project: done; translated from the corrected source")
    r = await T("translate_line_again", {"project_id": jid, "page": "001", "line": 1})
    check(not r.get("isError") and sc(r).get("queued_lines") == 1, "translate_line_again: queued")
    await T("wait_for_project", {"project_id": jid})
    r = await T("apply_page_edits", {"project_id": jid, "page": "002", "lines": [{"line": 1, "text": "둘째 쪽", "size": 0.8}]})
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "002", "lines": [1]}))
    check(not r.get("isError") and len(sc(r).get("changed", [])) == 2 and pl["lines"][0]["translation"] == "둘째 쪽"
          and pl["lines"][0]["size"] == 0.8, "apply_page_edits: two changes on one line, one lettering")
    r = await T("apply_page_edits", {"project_id": jid, "page": "002", "lines": [{"line": 1, "text": "a"}, {"line": 1, "keep": True}]})
    check(err_code(r) == "bad_arguments", "apply_page_edits: the same line twice is refused")

    # ---- ▭ frames (SPEC_FrameEdit §6): made-up page 800 x 1100; ja: read right to left
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "002"}))
    l2 = next(x for x in pl["lines"] if x["line"] == 2)
    check(pl.get("size") == {"w": 800, "h": 1100} and pl.get("panels") == [[0, 0, 800, 1100]] and pl.get("panels_user") is False
          and l2["box"] is None and l2["area"] == [560, 40, 760, 223] and l2["bbox"] == [560, 40, 760, 223],
          "get_page_lines: size, panels, panels_user; per line box, area, bbox")
    r = await T("set_line_frame", {"project_id": jid, "page": "002", "line": 2, "box": [500.4, 30, 790, 250]})
    d = sc(r)
    check(not r.get("isError") and d.get("box") == [500, 30, 790, 250] and d.get("area") == [500, 30, 790, 250]
          and any("text frame automatic → [500, 30, 790, 250]" in c for c in d.get("changed", [])) and d.get("model_runs") == 0,
          "set_line_frame: stored, lettered, the new area answered, no model run")
    r = await T("set_line_frame", {"project_id": jid, "page": "002", "line": 2, "box": [500, 30, 790, 250]})
    check(not r.get("isError") and sc(r).get("changed") == [] and sc(r).get("area") == [500, 30, 790, 250], "the same frame again: nothing changed")
    r = await T("set_line_frame", {"project_id": jid, "page": "002", "line": 2, "box": [900, 0, 1000, 50]})
    check(err_code(r) == "bad_arguments" and "inside the page" in r["content"][0]["text"], "a frame outside the page: bad_arguments")
    r = await T("set_line_frame", {"project_id": jid, "page": "002", "line": 2, "box": [1, 2, 3]})
    check(err_code(r) == "bad_arguments", "a frame of three numbers: bad_arguments (schema)")
    r = await T("set_line_frame", {"project_id": jid, "page": "002", "line": 2, "box": None})
    d = sc(r)
    check(not r.get("isError") and d.get("box") is None and d.get("area") == [560, 40, 760, 223], "set_line_frame null: automatic, its area again")
    r = await T("set_panel_frames", {"project_id": jid, "page": "002", "panels": [[0, 0, 400, 1100], [405, 0, 800, 1100]]})
    d = sc(r)
    check(not r.get("isError") and d.get("order") == [2, 1, 3] and d.get("panels_user") is True and d.get("panels_before", {}).get("panels_user") is False
          and any("panel frames as found (1) → the user's (2)" in c for c in d.get("changed", [])), "set_panel_frames: the new order of the lines")
    r = await T("set_panel_frames", {"project_id": jid, "page": "002", "panels": [[0, 0, 10]]})
    check(err_code(r) == "bad_arguments", "set_panel_frames with a bad panel: bad_arguments")
    r = await T("apply_page_edits", {"project_id": jid, "page": "002", "lines": [{"line": 1, "box": [40, 40, 300, 400]}], "panels": None})
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "002"}))
    check(not r.get("isError") and len(sc(r).get("changed", [])) == 2 and pl["panels_user"] is False
          and next(x for x in pl["lines"] if x["line"] == 1)["box"] == [40, 40, 300, 400], "apply_page_edits: box per line and panels null")
    r = await T("set_panel_frames", {"project_id": jid, "page": "002", "panels": None})
    check(not r.get("isError") and sc(r).get("changed") == [] and sc(r).get("panels_user") is False, "panels null when as found: nothing changed")

    # ---- page redo
    r = await T("translate_page_again", {"project_id": jid, "page": "002"})
    w = sc(await T("wait_for_project", {"project_id": jid}))
    pl = sc(await T("get_page_lines", {"project_id": jid, "page": "002", "lines": [1]}))
    check(not r.get("isError") and "dropped" in sc(r)["changed"][0] and w.get("state") == "done"
          and pl["lines"][0]["translation"].startswith("TR1"), "translate_page_again: hand edit dropped, translated again")
    r = await T("read_page_again", {"project_id": jid, "page": "002"})
    w = sc(await T("wait_for_project", {"project_id": jid}))
    check(not r.get("isError") and w.get("state") == "done" and w.get("lettered") == 2, "read_page_again: read and lettered again")

    # ---- busy: a project at work refuses edits; wait_for_project can be cancelled
    fake.delay = 1.5
    await T("translate_page_again", {"project_id": jid, "page": "001"})
    for _ in range(100):
        st = sc(await T("get_project", {"project_id": jid})).get("state")
        if st not in ("queued",):
            break
        await asyncio.sleep(0.05)
    r = await T("edit_line", {"project_id": jid, "page": "002", "line": 1, "text": "x"})
    check(err_code(r) == "busy", f"edit while the project is at work ({st}): busy")
    b.next_id += 1
    wid = b.next_id
    fut = asyncio.get_running_loop().create_future()
    b.waiters[wid] = fut
    b.p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": wid, "method": "tools/call", "params": {
        "name": "wait_for_project", "arguments": {"project_id": jid, "timeout_seconds": 30}, "_meta": META}}) + "\n").encode())
    await asyncio.sleep(0.3)
    await b.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": wid}}), None)
    p = await b.rpc("ping")
    await asyncio.sleep(1.5)
    check("result" in p and not fut.done(), "a cancelled wait_for_project gets no answer; others still are answered")
    b.waiters.pop(wid, None)
    fake.delay = 0
    w = sc(await T("wait_for_project", {"project_id": jid, "timeout_seconds": 60}))
    check(w.get("state") == "done", "the project finished after the wait was cancelled")

    # ---- project actions
    r = await T("rename_project", {"project_id": jid, "title": "ZZ  renamed   harbour"})
    check(sc(r).get("title") == "ZZ renamed harbour" and sc(r).get("title_before") == "ZZ made-up harbour", "rename_project: new name, old name kept in the result")
    r = await T("set_reading_direction", {"project_id": jid, "right_to_left": False})
    ch = sc(await T("get_project", {"project_id": jid}))
    check(sc(r).get("changed") and ch.get("page_turning_right_to_left") is False, "set_reading_direction: left to right saved")
    r = await T("set_strip_view", {"project_id": jid, "strip": True})
    ch = sc(await T("get_project", {"project_id": jid}))
    check(sc(r).get("changed") and ch.get("strip_view") is True, "set_strip_view: strip saved")
    r = await T("set_source_links", {"project_id": jid, "links": ["https://example.invalid/made-up"]})
    check(sc(r).get("links") == ["https://example.invalid/made-up"], "set_source_links: saved")
    r = await T("set_source_links", {"project_id": jid, "links": ["not a link"]})
    check(err_code(r) == "refused", "a bad link: refused")
    r = await T("star_project", {"project_id": jid, "starred": True})
    lst = sc(await T("list_projects"))
    check(sc(r).get("changed") == ["starred"] and lst["projects"][0]["id"] == jid and lst["projects"][0]["starred"], "star_project: starred and on top")
    r = await T("order_starred", {"project_ids": [jid]})
    check(not r.get("isError"), "order_starred: saved")
    r = await T("order_starred", {"project_ids": [jid2]})
    check(err_code(r) == "refused", "order_starred with an unstarred project: refused")
    await T("star_project", {"project_id": jid, "starred": False})
    r = await T("order_projects", {"project_ids": [jid, jid2]})
    lst = sc(await T("list_projects"))
    check(sc(r).get("order") == [jid, jid2] and [c["id"] for c in lst["projects"]][:2] == [jid, jid2], "order_projects: own order saved and used")
    r = await T("update_settings", {"targets": {"ko": {"size": 1.1}}})
    s = sc(await T("get_settings"))
    check(any("targets.ko.size" in c for c in sc(r).get("changed", [])) and s["settings"]["targets"]["ko"]["size"] == 1.1, "update_settings: merged and named")
    r = await T("update_settings", {"targets": {"ko": {"font": "no_such_font"}}})
    check(err_code(r) == "refused", "update_settings with a bad value: refused")
    r = await T("get_page_picture", {"project_id": jid, "page": "001"})
    img = next((c for c in r.get("content", []) if c.get("type") == "image"), {})
    check(img.get("mimeType") == "image/png" and base64.b64decode(img.get("data", ""))[:4] == b"\x89PNG", "get_page_picture: an image content block (PNG)")
    r = await T("get_page_picture", {"project_id": jid, "page": "001", "which": "original"})
    check(any(c.get("type") == "image" for c in r.get("content", [])), "get_page_picture: the original")
    r = await T("export_project", {"project_id": jid, "folder": out_dir})
    f = sc(r).get("file", "")
    with zipfile.ZipFile(f) as z:
        pics = [n for n in z.namelist() if n != "ComicInfo.xml"]   # ComicInfo.xml is the reader's metadata, not a page
        info = z.read("ComicInfo.xml").decode("utf-8") if "ComicInfo.xml" in z.namelist() else ""
    check(os.path.isfile(f) and pics == ["001.png", "002.png"] and f.endswith("_ko.cbz")
          and "<PageCount>2</PageCount>" in info and "<LanguageISO>ko</LanguageISO>" in info,
          f"export_project: a .cbz written, its ComicInfo counting the two pages in Korean ({pics!r} {info[:60]!r})")
    r = await T("export_project", {"project_id": jid, "folder": out_dir})
    f2 = sc(r).get("file", "")
    check(f2 != f and os.path.isfile(f2) and " (2)" in f2, "export again: a new file, the first one is not overwritten")
    r = await T("export_project", {"project_id": jid, "folder": "relative/folder"})
    check(err_code(r) == "file_error", "export into a relative folder: file_error")
    r = await T("get_translator_status")
    check(not r.get("isError") and "translator" in sc(r), "get_translator_status")
    r = await T("free_translator_memory")
    check(not r.get("isError") and sc(r).get("stopped") is False, "free_translator_memory: nothing to unload for a translator reached by address")
    r = await T("stop_project", {"project_id": jid})
    check(err_code(r) == "nothing_to_do", "stop_project on a done project: nothing_to_do")
    r = await T("continue_project", {"project_id": jid})
    check(err_code(r) == "nothing_to_do", "continue_project on a done project: nothing_to_do")

    # ---- new project (a file from this computer + an inline page), stop, continue, delete
    pic = os.path.join(out_dir, "001.png")
    with open(pic, "wb") as fh:
        fh.write(page_png(label="made-up new"))
    r = await T("new_project", {"files": [pic], "pages_inline": [{"name": "002.png", "data_base64": base64.b64encode(page_png()).decode()}],
                                "title": "ZZ made-up new", "options": {"src": "ja", "dst": "en"}})
    nid = sc(r).get("id")
    w = sc(await T("wait_for_project", {"project_id": nid or "x"}))
    check(nid and w.get("state") == "done" and w.get("pages") == 2 and w.get("to") == "en", "new_project: two pages (file + inline), ja → en, done")
    r = await T("new_project", {"files": ["relative.png"]})
    check(err_code(r) == "file_error", "new_project with a relative path: file_error")
    r = await T("new_project", {"files": [os.path.join(out_dir, "missing.png")]})
    check(err_code(r) == "file_error", "new_project with a missing file: file_error")
    r = await T("new_project", {})
    check(err_code(r) == "bad_arguments", "new_project without pages: bad_arguments")
    r = await T("new_project", {"pages_inline": [{"name": "a.txt", "data_base64": base64.b64encode(b"made-up text").decode()}]})
    check(err_code(r) == "refused", f"new_project with a text file only: refused by the server ({r['content'][0]['text'][:80]})")
    # ---- 🙈 🗑 page_action on the new project (pages 001, 002)
    r = await T("page_action", {"project_id": nid or "x", "page": "002", "action": "hide"})
    check(not r.get("isError") and sc(r).get("hidden") is True and sc(r).get("hidden_pages") == 1 and sc(r).get("changed") == ["page 002: hidden"],
          f"page_action hide: hidden, one hidden page, changed ({sc(r)})")
    r = await T("page_action", {"project_id": nid or "x", "page": "002", "action": "hide"})
    check(not r.get("isError") and sc(r).get("hidden") is True and sc(r).get("changed") == [], "page_action hide again: nothing changed")
    g = sc(await T("get_project", {"project_id": nid or "x"}))
    gp = g.get("pages") or [{}, {}]
    check(len(gp) == 2 and gp[1].get("hidden") is True and gp[1].get("position") is None and gp[0].get("position") == 1
          and g.get("hidden_pages") == 1, f"get_project: page 002 hidden, no position; hidden_pages 1 ({gp})")
    r = await T("get_page_lines", {"project_id": nid or "x", "page": "002"})
    check(err_code(r) == "hidden", f"get_page_lines of a hidden page: hidden ({sc(r)})")
    r = await T("get_page_lines", {"project_id": nid or "x", "page": 2})
    check(err_code(r) == "not_found", "a position past the shown pages: not_found (a hidden page has no position)")
    r = await T("undo", {"project_id": nid or "x", "page": "002"})
    check(not r.get("isError") and sc(r).get("hidden") is False and sc(r).get("lettering") == "none"
          and (sc(r).get("undone") or {}).get("what") == "hide", f"undo of the hide: shown again, nothing lettered ({sc(r)})")
    r = await T("redo", {"project_id": nid or "x", "page": "002"})
    check(not r.get("isError") and sc(r).get("hidden") is True and sc(r).get("lettering") == "none", "redo of the hide: hidden again")
    r = await T("page_action", {"project_id": nid or "x", "page": "002", "action": "show"})
    check(not r.get("isError") and sc(r).get("hidden") is False and sc(r).get("changed") == ["page 002: shown again"], "page_action show: shown again")
    r = await T("page_action", {"project_id": nid or "x", "page": "002", "action": "delete"})
    g = sc(await T("get_project", {"project_id": nid or "x"}))
    check(err_code(r) == "bad_arguments" and len(g.get("pages") or []) == 2,
          "page_action delete without confirm: bad_arguments, and the server was never asked (both pages still there)")
    r = await T("page_action", {"project_id": nid or "x", "page": "002", "action": "delete", "confirm": True})
    g = sc(await T("get_project", {"project_id": nid or "x"}))
    check(not r.get("isError") and sc(r).get("deleted") is True and sc(r).get("pages") == 1 and sc(r).get("changed") == ["page 002: deleted"]
          and [p.get("page") for p in g.get("pages") or []] == ["001"], f"page_action delete confirmed: deleted, one page left ({sc(r)})")
    r = await T("page_action", {"project_id": nid or "x", "page": "001", "action": "delete", "confirm": True})
    check(err_code(r) == "refused" and "delete the project instead" in r["content"][0]["text"],
          f"page_action delete of the last page: refused, the project keeps it ({sc(r)})")
    r = await T("page_action", {"project_id": nid or "x", "page": "../001", "action": "hide"})
    check(err_code(r) == "not_found", "page_action on a page name that is a path: not_found")
    r = await T("delete_project", {"project_id": nid or "x", "confirm": False})
    check(err_code(r) == "bad_arguments", "delete_project without confirm true: bad_arguments")
    r = await T("delete_project", {"project_id": nid or "x", "confirm": True})
    check(sc(r).get("changed") == ["deleted"], "delete_project: deleted")
    r = await T("get_project", {"project_id": nid or "x"})
    check(err_code(r) == "not_found", "the deleted project: not_found")

    # ---- errors the agent can act on
    for args, code, what in [
        ({"project_id": "20990101-000000_none", "page": "001"}, "not_found", "a project that does not exist"),
        ({"project_id": jid, "page": "099"}, "not_found", "a page that does not exist"),
        ({"project_id": jid, "page": 9}, "not_found", "a page position past the end"),
        ({"project_id": jid}, "bad_arguments", "a missing argument"),
        ({"project_id": jid, "page": "001", "colour": "red"}, "bad_arguments", "an unknown argument"),
        ({"project_id": jid, "page": 1.5}, "bad_arguments", "a page that is neither a name nor a whole number"),
        ({"project_id": "../../etc", "page": "001"}, "not_found", "a project id with a path in it"),
    ]:
        r = await T("get_page_lines", args)
        check(err_code(r) == code, f"get_page_lines with {what}: {code}")
    r = await T("edit_line", {"project_id": jid, "page": "001", "line": 99, "text": "x"})
    check(err_code(r) == "not_found" and "line 99" in r["content"][0]["text"], "edit_line on a line that does not exist: not_found")
    r = await T("edit_line", {"project_id": jid, "page": "001", "line": "1", "text": "x"})
    check(err_code(r) == "bad_arguments", "a line number as text: bad_arguments")
    r = await T("set_line_style", {"project_id": jid, "page": "001", "line": 1, "size": 3})
    check(err_code(r) == "bad_arguments" and "at most 2" in r["content"][0]["text"], "a size over 2.0: bad_arguments")
    r = await T("star_project", {"project_id": "20990101-000000_none", "starred": True})
    check(err_code(r) == "not_found", "star a project that does not exist: not_found")


FILL_HELPER = r"""
// the core's own fill, without the bridge: page PNG -> fillAt at (x, y) -> paintMask into an empty layer -> raw RGBA
import { readFileSync, writeFileSync } from "node:fs";
const [core, pagePath, x, y, gap, tol, color, outPath] = process.argv.slice(2);
const C = await import(core);
const page = C.decodePNG(readFileSync(pagePath)), c = C.composite(page, {});
const f = C.fillAt(c.data, c.width, c.height, Number(x), Number(y), { gap: Number(gap), tol: Number(tol) });
const layer = C.newLayer(c.width, c.height);
C.paintMask(layer, f.mask, color);
writeFileSync(outPath, Buffer.from(layer.data.buffer, layer.data.byteOffset, layer.data.byteLength));
"""
STALE_HELPER = r"""
// tools.mjs against a back end whose store answers stale n times: one fresh read and retry, then the stale answer
import { readFileSync } from "node:fs";
const [toolsUrl, defsPath] = process.argv.slice(2);
const { makeTools, ToolError } = await import(toolsUrl);
const defs = JSON.parse(readFileSync(defsPath, "utf8")).tools;
const out = {};
for (const n of [1, 2]) {
  let loads = 0, saves = 0;
  const backend = {
    project: async (id) => ({ id, pages: [{ name: "001", done: true, w: 8, h: 8, units: [], panels: [] }] }),
    drawLoad: async () => { loads++; return { rev: loads, frames: [], page: { width: 8, height: 8, data: new Uint8ClampedArray(256).fill(255) }, mul: null, top: null }; },
    drawSave: async () => { saves++; if (saves <= n) throw new ToolError("stale", "changed"); return { rev: 99 }; },
  };
  const t = makeTools(defs, backend, { route: "local", picturesAllowed: false });
  const r = await t.call("draw_strokes", { project_id: "c", page: "001", strokes: [{ points: [[3, 3]], size: 2 }] });
  out[n] = { loads, saves, error: r.structuredContent.error?.code || null, rev: r.structuredContent.rev ?? null };
}
console.log(JSON.stringify(out));
"""
PANEL_A, PANEL_B, BALLOON =(40, 40, 760, 520), (40, 560, 760, 1060), (480, 100, 700, 250)


def drawing_page(path):
    """A made-up page 800 x 1100: white, two panels with 6 px black borders, a balloon (3 px) in the first, and one
    opening 3 px wide in the second panel's top border."""
    from PIL import Image
    import numpy as np
    a = np.full((1100, 800, 3), 255, np.uint8)

    def outline(b, t):
        x0, y0, x1, y1 = b
        a[y0:y0 + t, x0:x1] = 0
        a[y1 - t:y1, x0:x1] = 0
        a[y0:y1, x0:x0 + t] = 0
        a[y0:y1, x1 - t:x1] = 0
    outline(PANEL_A, 6)
    outline(PANEL_B, 6)
    outline(BALLOON, 3)
    a[560:566, 300:303] = 255   # the opening
    Image.fromarray(a).save(path)


def layer_px(chd, part, x, y):
    from PIL import Image
    p = os.path.join(chd, "draw", f"001.{part}.png")
    if not os.path.isfile(p):
        return None
    with Image.open(p) as im:
        return im.convert("RGBA").getpixel((x, y))


def layer_bytes(chd, part):
    from PIL import Image
    p = os.path.join(chd, "draw", f"001.{part}.png")
    if not os.path.isfile(p):
        return None
    with Image.open(p) as im:
        return im.convert("RGBA").tobytes()


async def drawing(b, app, jid):
    """🎨 The eight drawing tools against the made-up page (spec: page drawing edits §5)."""
    T = b.tool
    chd = app["jobs_for"]("local").path(jid)
    r = await T("set_panel_frames", {"project_id": jid, "page": "001", "panels": [list(PANEL_A), list(PANEL_B)]})
    await T("wait_for_project", {"project_id": jid})
    check(not r.get("isError"), "drawing page: its two panels set")
    page_path = os.path.join(chd, "out", "001.png")
    drawing_page(page_path)   # the lettered page = the made-up page with frames, a balloon and one 3 px opening
    P = {"project_id": jid, "page": "001"}

    r = await T("get_page_drawing", P)
    d = sc(r)
    check(not r.get("isError") and d.get("rev") == 0 and d.get("size") == {"w": 800, "h": 1100} and d.get("frames") == []
          and d.get("layers") == {"mul": False, "top": False, "frames": False} and d.get("undo") is False,
          "get_page_drawing: rev 0, the page size, no layers, no shapes, no undo")
    r = await T("list_fill_areas", P)
    d = sc(r)
    ar = d.get("areas", [])
    tops = [x["bbox"][1] for x in ar]
    white = [x for x in ar if x["color"] == "#ffffff"]   # the insides; the 6 px black borders are areas of their own
    check(len(white) == 3 and [x["n"] for x in ar] == list(range(1, len(ar) + 1)) and tops == sorted(tops) and white[0]["bbox"][1] < 60
          and BALLOON[0] < white[1]["bbox"][0] and white[1]["bbox"][3] < BALLOON[3] and white[2]["bbox"][1] >= PANEL_B[1]
          and not any(x.get("leaked") for x in ar) and d.get("rev") == 0,
          f"list_fill_areas: panel, balloon, panel in reading order; the gutter (open) left out ({[(x['bbox'], x['color']) for x in ar]})")
    r = await T("list_fill_areas", {**P, "gap": 0})
    w0 = [x for x in sc(r).get("areas", []) if x["color"] == "#ffffff"]
    check(len(w0) == 2 and all(x["bbox"][1] < PANEL_B[1] for x in w0), "list_fill_areas gap 0: the panel with the 3 px opening runs out (left out)")

    # ---- fill by area number: the pixels equal the core's own fill (hash)
    a1 = white[0]
    n1 = a1["n"]
    r = await T("fill_area", {**P, "area": n1, "rev": 0, "color": "#3b82f6"})
    d = sc(r)
    check(not r.get("isError") and d.get("rev") == 1 and d.get("leaked") is False and d.get("area", 0) > 250000
          and d.get("area_n") == n1 and any(f"area {n1} filled" in c for c in d.get("changed", [])), f"fill_area by area {n1}: filled, not leaked, rev 1 ({d.get('area')} px)")
    helper = os.path.join(root, "fill_helper.mjs")
    with open(helper, "w", encoding="utf-8") as fh:
        fh.write(FILL_HELPER)
    raw = os.path.join(root, "fill.raw")
    core = "file://" + os.path.join(REPO, "mcp", "draw_core.mjs")
    proc = await asyncio.create_subprocess_exec(NODE, helper, core, page_path, str(a1["inside"][0]), str(a1["inside"][1]), "2", "32",
                                                "#3b82f6", raw, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    mul_first = layer_bytes(chd, "mul")
    want = open(raw, "rb").read() if proc.returncode == 0 else b""
    check(mul_first is not None and want and hashlib.sha256(mul_first).hexdigest() == hashlib.sha256(want).hexdigest(),
          f"the agent's fill = the core's fill, pixel for pixel (sha256 of the mul layer){'' if proc.returncode == 0 else ': ' + err.decode()[-200:]}")
    check(layer_px(chd, "mul", 100, 300) == (0x3b, 0x82, 0xf6, 255) and layer_px(chd, "mul", 600, 180)[3] == 0,
          "the fill is in the mul layer; the balloon (its own area) stays unfilled")

    # ---- a leak: gap 0 through the 3 px opening; undo; one level only
    r = await T("fill_area", {**P, "at": [400, 800], "gap": 0, "color": "#e0524a"})
    d = sc(r)
    check(not r.get("isError") and d.get("leaked") is True and d.get("rev") == 2 and "undo_drawing" in r["content"][0]["text"],
          "fill_area through the opening with gap 0: leaked, said with what to do (undo_drawing)")
    check("with rev" in r["content"][0]["text"], "the leak hint says to give undo_drawing the answer's rev")
    r = await T("undo_drawing", {**P, "rev": 1})
    check(err_code(r) == "stale" and layer_bytes(chd, "mul") != mul_first,
          "undo_drawing pinned to an older rev: stale, nothing undone (a change made after the caller's step is safe)")
    r = await T("undo_drawing", {**P, "rev": 2})
    check(not r.get("isError") and sc(r).get("rev") == 3 and layer_bytes(chd, "mul") == mul_first, "undo_drawing: the version before back, under rev 3")
    r = await T("undo_drawing", P)
    check(err_code(r) == "nothing_to_do", "undo_drawing again: nothing_to_do (one level)")
    r = await T("fill_area", {**P, "area": 1, "rev": 1, "color": "#3b82f6"})
    check(err_code(r) == "stale" and "read it again" in r["content"][0]["text"], "fill_area by area with an old rev: stale, read again")
    r = await T("fill_area", {**P, "at": [400, 800], "color": "#F2B632", "mode": "cover"})
    d = sc(r)
    check(not r.get("isError") and d.get("leaked") is False and d.get("rev") == 4 and layer_px(chd, "top", 400, 800) == (0xf2, 0xb6, 0x32, 255)
          and layer_px(chd, "top", 20, 540)[3] == 0, "fill_area at a point with gap 2: the 3 px opening holds; cover mode paints the top layer")
    for args, code, what in [
        ({"at": [1, 1], "area": 1, "color": "#000000"}, "bad_arguments", "at and area both"),
        ({"color": "#000000"}, "bad_arguments", "neither at nor area"),
        ({"at": [800, 10], "color": "#000000"}, "bad_arguments", "a point outside the page"),
        ({"area": 201, "color": "#000000"}, "bad_arguments", "an area number over 200 (schema)"),
        ({"area": 50, "color": "#000000"}, "not_found", "an area number the page does not have"),
        ({"at": [100, 300], "color": "red"}, "bad_arguments", "a colour that is not #rrggbb"),
        ({"at": [100, 300], "color": "#000000", "gap": 13}, "bad_arguments", "a gap over 12"),
        ({"at": [100, 300], "color": "#000000", "mode": "paint"}, "bad_arguments", "an unknown mode"),
    ]:
        r = await T("fill_area", {**P, **args})
        check(err_code(r) == code, f"fill_area with {what}: {code}")

    # ---- strokes: brush, both erasers, limits
    r = await T("draw_strokes", {**P, "strokes": [{"points": [[100, 300], [300, 300]], "size": 10, "color": "#e0524a"}]})
    d = sc(r)
    check(not r.get("isError") and d.get("strokes") == 1 and d.get("rev") == 5 and d["bbox"][0] <= 95 and d["bbox"][2] >= 305
          and layer_px(chd, "top", 200, 300) == (0xe0, 0x52, 0x4a, 255), "draw_strokes brush: painted into the top layer, its box answered")
    r = await T("draw_strokes", {**P, "strokes": [{"points": [[150, 300], [250, 300]], "size": 30, "kind": "erase_edits"}]})
    check(not r.get("isError") and layer_px(chd, "top", 200, 300)[3] == 0 and layer_px(chd, "mul", 200, 300)[3] == 0
          and layer_px(chd, "mul", 100, 400)[3] == 255, "erase_edits: the paint and the fill go there only; the page shows again")
    r = await T("draw_strokes", {**P, "strokes": [{"points": [[400, 800]], "size": 20, "kind": "erase"}]})
    check(not r.get("isError") and layer_px(chd, "top", 400, 800) == (255, 255, 255, 255) and layer_px(chd, "top", 400, 830)[:3] == (0xf2, 0xb6, 0x32),
          "erase (to paper): paper white over the page there, the rest stays")
    for strokes, what in [
        ([{"points": [[1, 1]], "size": 2}] * 201, "201 strokes"),
        ([{"points": [[i % 800, 5] for i in range(2001)], "size": 2}], "2001 points in a stroke"),
        ([{"points": [[1, 1]], "size": 0}], "size 0"),
        ([{"points": [[1, 1]], "size": 201}], "size 201"),
        ([{"points": [[1, 1]], "size": 5, "color": "#12345"}], "a bad colour"),
        ([{"points": [[1, 1, 1]], "size": 5}], "a point of three numbers"),
        ([{"points": [[1e9, 1]], "size": 5}], "a point far off the page"),
        ([{"points": [[1, 1]], "size": 5, "kind": "smudge"}], "an unknown kind"),
    ]:
        r = await T("draw_strokes", {**P, "strokes": strokes})
        check(err_code(r) == "bad_arguments", f"draw_strokes with {what}: bad_arguments")
    rev0 = sc(await T("get_page_drawing", P)).get("rev")
    r1, r2 = await asyncio.gather(T("draw_strokes", {**P, "strokes": [{"points": [[100, 450]], "size": 8, "color": "#000000"}]}),
                                  T("draw_strokes", {**P, "strokes": [{"points": [[600, 450]], "size": 8, "color": "#000000"}]}))
    rev1 = sc(await T("get_page_drawing", P)).get("rev")
    check(not r1.get("isError") and not r2.get("isError") and rev1 == rev0 + 2 and layer_px(chd, "top", 100, 450)[3] == 255
          and layer_px(chd, "top", 600, 450)[3] == 255, "two agents' strokes at once: both kept (a stale save is read again once)")
    helper = os.path.join(root, "stale_helper.mjs")
    with open(helper, "w", encoding="utf-8") as fh:
        fh.write(STALE_HELPER)
    proc = await asyncio.create_subprocess_exec(NODE, helper, "file://" + os.path.join(REPO, "mcp", "tools.mjs"), os.path.join(REPO, "mcp", "tools.json"),
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    so, se = await proc.communicate()
    try:
        st = json.loads(so)
    except ValueError:
        st = {"err": se.decode()[-300:]}
    check(st.get("1") == {"loads": 2, "saves": 2, "error": None, "rev": 99}, f"stale once: read again and stored ({st.get('1') or st})")
    check(st.get("2") == {"loads": 2, "saves": 2, "error": "stale", "rev": None}, f"stale twice: the stale answer, no third try ({st.get('2') or st})")

    # ---- frame shapes: a panel's border as a shape, moved, changed, a new one, removed
    r = await T("set_frame_shape", {**P, "panel": 1})
    d = sc(r)
    f = d.get("frame", {})
    check(not r.get("isError") and f.get("panel") == 1 and f.get("width") == 6 and f.get("color") == "#000000"
          and f.get("pts") == [[42.5, 42.5], [756.5, 42.5], [756.5, 516.5], [42.5, 516.5]] and f.get("cover") == f.get("pts")
          and f.get("cover_width") == 10 and layer_px(chd, "frames", 42, 300) == (0, 0, 0, 255),
          f"set_frame_shape panel 1: the border measured (6 px, black, centred on it), cover on ({f.get('pts')}, {f.get('width')})")
    fid = f.get("id")
    moved = [[42.5, 42.5], [756.5, 42.5], [756.5, 516.5], [100, 516.5]]
    r = await T("set_frame_shape", {**P, "frame": fid, "points": moved})
    d = sc(r)
    check(not r.get("isError") and d["frame"]["pts"] == moved and d["frame"]["cover"] == f.get("pts") and d.get("frame_before", {}).get("pts") == f.get("pts")
          and layer_px(chd, "frames", 42, 400) == (255, 255, 255, 255), "set_frame_shape moves a corner: the old border under it is covered with paper")
    r = await T("set_frame_shape", {**P, "panel": 1, "width": 8, "color": "#333"})
    d = sc(r)
    dr = sc(await T("get_page_drawing", P))
    check(not r.get("isError") and d["frame"]["id"] == fid and d["frame"]["width"] == 8 and d["frame"]["color"] == "#333333"
          and len(dr.get("frames", [])) == 1 and dr["layers"]["frames"] is True, "set_frame_shape panel 1 again: the same shape changed (one per panel)")
    r = await T("set_frame_shape", {**P, "panel": 1, "width": 8})
    check(not r.get("isError") and sc(r).get("changed") == [], "the same values again: nothing changed")
    r = await T("set_frame_shape", {**P, "points": [[100, 600], [300, 600], [200, 700]], "color": "#e0524a"})
    d = sc(r)
    fid2 = d.get("frame", {}).get("id")
    check(not r.get("isError") and fid2 not in (None, fid) and d["frame"]["panel"] is None and d["frame"]["cover"] is None and d["frame"]["width"] == 4,
          "set_frame_shape with points only: a new shape (width 4, no cover)")
    for args, code, what in [
        ({"points": [[1, 1], [5, 5]]}, "bad_arguments", "two corners"),
        ({"points": [[i, i % 7] for i in range(25)]}, "bad_arguments", "25 corners"),
        ({"frame": fid, "width": 61}, "bad_arguments", "width 61"),
        ({"frame": fid, "panel": 1}, "bad_arguments", "frame and panel both"),
        ({"points": [[1, 1], [50, 1], [1, 50]], "cover": True}, "bad_arguments", "cover on a new free shape"),
        ({"panel": 9}, "not_found", "a panel the page does not have"),
        ({"frame": 99, "width": 3}, "not_found", "a shape that does not exist"),
        ({"width": 3}, "bad_arguments", "nothing to start from"),
    ]:
        r = await T("set_frame_shape", {**P, **args})
        check(err_code(r) == code, f"set_frame_shape with {what}: {code}")
    r = await T("remove_frame_shape", {**P, "frame": fid2})
    dr = sc(await T("get_page_drawing", P))
    check(not r.get("isError") and sc(r).get("removed", {}).get("id") == fid2 and [x["id"] for x in dr["frames"]] == [fid],
          "remove_frame_shape: removed, the other shape stays")
    r = await T("remove_frame_shape", {**P, "frame": fid2})
    check(err_code(r) == "not_found", "remove_frame_shape again: not_found")

    # ---- clear, undo, clear again; the lettered page is never changed
    rev = dr["rev"]
    r = await T("clear_page_drawing", P)
    dr = sc(await T("get_page_drawing", P))
    check(not r.get("isError") and sc(r).get("removed") is True and sc(r).get("rev") == rev + 1 and dr["frames"] == []
          and dr["layers"] == {"mul": False, "top": False, "frames": False} and dr["undo"] is True, "clear_page_drawing: every layer and shape gone; undo possible")
    r = await T("undo_drawing", P)
    dr = sc(await T("get_page_drawing", P))
    check(not r.get("isError") and dr["layers"] == {"mul": True, "top": True, "frames": True} and len(dr["frames"]) == 1, "undo_drawing after the clear: the drawing is back")
    await T("clear_page_drawing", P)
    r = await T("clear_page_drawing", P)
    check(not r.get("isError") and sc(r).get("removed") is False and sc(r).get("changed") == [], "clear_page_drawing on an empty page: removed false")
    from PIL import Image
    with Image.open(page_path) as im:
        check(im.size == (800, 1100) and im.convert("RGB").getpixel((100, 300)) == (255, 255, 255), "the lettered page itself was never changed")
    r = await T("get_page_drawing", {"project_id": jid, "page": "009"})
    check(err_code(r) == "not_found", "get_page_drawing on a page that does not exist: not_found")


async def history(b, app, base, jid, other):
    """↶ ↷ The page's one history through the tools (the same steps as the page's buttons): who-labels in order, the
    agent undoes and redoes the user's edit, the user undoes the agent's, the base, the tail cut by a new change, the lock
    while the page waits for the translator model, undo_drawing as the alias of undo for a drawing step."""
    T = b.tool
    chd = app["jobs_for"]("local").path(jid)
    P = {"project_id": jid, "page": "001"}

    def disk_tr(line=1):
        with open(os.path.join(chd, "trans", "001.json"), encoding="utf-8") as fh:
            return ((json.load(fh).get("units") or {}).get(str(line)) or {}).get("tr")

    async def user(path, body):   # the person in the page: a plain request without the who header
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{base}/api/projects/{jid}{path}", json=body) as r:
                return r.status, await r.json()

    async def settle():
        await T("wait_for_project", {"project_id": jid, "timeout_seconds": 60})

    r = await T("get_history", P)
    d = sc(r)
    check(not r.get("isError") and d.get("steps") == [] and d.get("cursor") == 0 and d.get("can_undo") is False
          and d.get("can_redo") is False and d.get("locked") == "", f"get_history on a page just lettered: no steps (the base), free ({d})")
    r = await T("undo", P)
    check(err_code(r) == "no_undo" and "base" in r["content"][0]["text"], "undo at the base: no_undo, said why")
    r = await T("redo", P)
    check(err_code(r) == "no_redo", "redo with nothing undone: no_redo")
    r = await T("get_history", {"project_id": jid, "page": "009"})
    check(err_code(r) == "not_found", "get_history on a page that does not exist: not_found")

    # ---- the user's edit, then the agent's: both labelled, in order
    first = disk_tr()
    st, _ = await user("/edit", {"page": "001", "units": [{"id": 1, "tr": "사람이 고친 줄"}]})
    r = await T("edit_line", {**P, "line": 1, "text": "에이전트가 고친 줄"})
    await settle()
    h = sc(await T("get_history", P))
    steps = h.get("steps", [])
    check(st == 200 and not r.get("isError") and [(s["who"], s["what"]) for s in steps] == [("user", "edit"), ("agent", "edit")]
          and h.get("cursor") == 2 and h.get("can_undo") is True and h.get("can_redo") is False and steps[0].get("time")
          and steps[1].get("said") == "Agent — edit of 1 line" and disk_tr() == "에이전트가 고친 줄",
          f"get_history: the user's edit, then the agent's, with their who-labels in order ({[(s.get('who'), s.get('what')) for s in steps]})")

    # ---- the user undoes the agent's edit; the agent undoes the user's and redoes it
    st, body = await user("/history/001/undo", {})
    await settle()
    check(st == 200 and body.get("cursor") == 1 and body.get("steps", [{}, {}])[1].get("undone") is True and disk_tr() == "사람이 고친 줄",
          f"the user (no who header) undoes the agent's edit: the line on disk is the user's again ({st}, {disk_tr()!r})")
    r = await T("undo", P)
    d = sc(r)
    await settle()
    check(not r.get("isError") and (d.get("undone") or {}).get("who") == "user" and d["undone"].get("what") == "edit"
          and d.get("history", {}).get("cursor") == 0 and disk_tr() == first and "You — edit of 1 line" in r["content"][0]["text"]
          and d.get("changed") == ["page 001: undone: You — edit of 1 line"], f"undo by the agent: the user's edit undone, the line on disk as first lettered ({disk_tr()!r})")
    r = await T("undo", P)
    check(err_code(r) == "no_undo", "undo again at the base: no_undo")
    r = await T("redo", P)
    d = sc(r)
    await settle()
    pl = sc(await T("get_page_lines", {**P, "lines": [1]}))
    check(not r.get("isError") and (d.get("redone") or {}).get("who") == "user" and d.get("history", {}).get("cursor") == 1
          and d["history"].get("can_redo") is True and disk_tr() == "사람이 고친 줄" and pl["lines"][0]["translation"] == "사람이 고친 줄",
          "redo by the agent: the user's edit is back on disk and in the page; the agent's step can still be redone")

    # ---- a new change drops the undone step; a frame edit is a step of its own
    r = await T("set_line_frame", {**P, "line": 1, "box": [40, 40, 300, 300]})
    await settle()
    h = sc(await T("get_history", P))
    check(not r.get("isError") and [(s["who"], s["what"]) for s in h.get("steps", [])] == [("user", "edit"), ("agent", "frames")]
          and h.get("can_redo") is False, f"a new agent change (a text frame) drops the undone step ({[(s.get('who'), s.get('what')) for s in h.get('steps', [])]})")
    r = await T("redo", P)
    check(err_code(r) == "no_redo", "redo after a new change: no_redo")

    # ---- undo_drawing = undo when the newest step is a drawing step
    r = await T("draw_strokes", {**P, "strokes": [{"points": [[100, 600], [300, 600]], "size": 10, "color": "#e0524a"}]})
    dr = sc(await T("get_page_drawing", P))
    h = sc(await T("get_history", P))
    last = (h.get("steps") or [{}])[-1]
    check(not r.get("isError") and dr.get("undo") is True and (last.get("who"), last.get("what")) == ("agent", "draw")
          and layer_px(chd, "top", 200, 600) == (0xe0, 0x52, 0x4a, 255), "draw_strokes: an agent's drawing step; get_page_drawing undo true")
    r = await T("undo_drawing", P)
    d = sc(r)
    h = sc(await T("get_history", P))
    check(not r.get("isError") and (d.get("undone") or {}).get("what") == "draw" and (layer_px(chd, "top", 200, 600) or (0, 0, 0, 0))[3] == 0
          and h.get("can_redo") is True and h["steps"][-1].get("undone") is True, "undo_drawing as the alias: the history's drawing step undone (redo can take it back)")
    r = await T("undo_drawing", P)
    check(err_code(r) == "nothing_to_do", "undo_drawing with the drawing step already undone: nothing_to_do")
    r = await T("redo", P)
    check(not r.get("isError") and (sc(r).get("redone") or {}).get("what") == "draw" and sc(r).get("lettering") == "none"
          and layer_px(chd, "top", 200, 600) == (0xe0, 0x52, 0x4a, 255), "redo of the drawing step: the paint is back, no lettering")
    st, _ = await user("/edit", {"page": "001", "units": [{"id": 1, "tr": "사람이 또 고친 줄"}]})
    await settle()
    dr = sc(await T("get_page_drawing", P))
    r = await T("undo_drawing", P)
    check(st == 200 and dr.get("undo") is False and err_code(r) == "nothing_to_do" and "get_history" in r["content"][0]["text"]
          and layer_px(chd, "top", 200, 600) == (0xe0, 0x52, 0x4a, 255),
          "after the user's text edit: get_page_drawing undo false; undo_drawing nothing_to_do (use undo), the drawing stays")

    # ---- locked while the page waits for the translator model (another project at work, this page's redo queued
    # behind it), then while its own project runs; the model's step after it
    fake.delay = 2.0
    await T("translate_page_again", {"project_id": other, "page": 1})
    for _ in range(100):
        if sc(await T("get_project", {"project_id": other})).get("state") != "queued":
            break
        await asyncio.sleep(0.05)
    r = await T("translate_page_again", P)
    hl = sc(await T("get_history", P))
    ru = await T("undo", P)
    rr = await T("redo", P)
    err = sc(ru).get("error", {})
    check(not r.get("isError") and hl.get("locked") == "waiting" and hl.get("can_undo") is False
          and err.get("code") == "history_locked" and err.get("locked") == "waiting" and "waits for the translator model" in err.get("message", "")
          and "wait_for_project" in err.get("message", "") and err_code(rr) == "history_locked",
          f"while the page waits for the model: get_history locked waiting, undo / redo refused history_locked ({hl.get('locked')!r}, {err.get('locked')!r})")
    for _ in range(200):
        if sc(await T("get_history", P)).get("locked") != "waiting":
            break
        await asyncio.sleep(0.05)
    ru = await T("undo", P)
    check(sc(ru).get("error", {}).get("locked") == "running" and "being worked on" in sc(ru).get("error", {}).get("message", ""),
          f"while its project runs: history_locked running ({sc(ru).get('error')})")
    fake.delay = 0
    await T("wait_for_project", {"project_id": other, "timeout_seconds": 60})
    await settle()
    h = sc(await T("get_history", P))
    last = (h.get("steps") or [{}])[-1]
    check(h.get("locked") == "" and (last.get("who"), last.get("what")) == ("model", "retranslate") and last.get("said") == "Gemma — page translated again"
          and [s["who"] for s in h["steps"]].count("agent") >= 2 and "user" in [s["who"] for s in h["steps"]],
          f"after the run: free again; the model's step last, the user's and the agent's before it ({[(s.get('who'), s.get('what')) for s in h.get('steps', [])]})")

    # ---- a re-translate that did not end (its project stopped while it waited): undo calls it off, no step moves
    fake.delay = 2.0
    await T("translate_page_again", {"project_id": other, "page": 1})
    for _ in range(100):
        if sc(await T("get_project", {"project_id": other})).get("state") != "queued":
            break
        await asyncio.sleep(0.05)
    await T("translate_page_again", P)
    rs = await T("stop_project", {"project_id": P["project_id"]})
    hp = sc(await T("get_history", P))
    ru = await T("undo", P)
    du = sc(ru)
    ha = sc(await T("get_history", P))
    check(not rs.get("isError") and hp.get("pending") == "translate" and hp.get("can_undo") is True and hp.get("locked") == ""
          and not ru.get("isError") and du.get("cancelled") == "translate" and du.get("undone") is None
          and "called off the re-translate" in ru["content"][0]["text"] and len(ha.get("steps") or []) == len(hp.get("steps") or [0])
          and ha.get("cursor") == hp.get("cursor") and not ha.get("pending"),
          f"a stopped re-translate: get_history says pending, undo calls it off and says so, no step moved "
          f"({hp.get('pending')!r}, {hp.get('locked')!r}, {du.get('cancelled')!r}, {du.get('error')})")
    fake.delay = 0
    await T("wait_for_project", {"project_id": other, "timeout_seconds": 60})
    await settle()


FIND_HELPER = r"""
// tools.mjs's find, replace, names and move tools against made-up back ends (no server): what goes to editMany, the
// fall-back to one page's own edit, the busy / stale / not_available answers, the pattern hook, and the bridge's own
// worker with its time limit. Prints [{ok, msg}, …].
import { readFileSync } from "node:fs";
const [toolsUrl, defsPath, bridgeUrl] = process.argv.slice(2);
const { makeTools, ToolError, stepText, FIND_OPS } = await import(toolsUrl);
const { runFind } = await import(bridgeUrl);
const defs = JSON.parse(readFileSync(defsPath, "utf8")).tools;
const out = [];
const check = (ok, msg) => out.push({ ok: !!ok, msg });
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const sc = (r) => r.structuredContent || {};
const code = (r) => (r.isError ? sc(r).error?.code : null);

function project(o = {}) {
  const line = (id, src, tr, more = {}) => ({ id, kind: "text", bubble: true, bbox: [10, 10 * id, 110, 10 * id + 60], box: null, area: [10, 10 * id, 110, 10 * id + 60],
    src, tr, keep: false, pending: false, fit: { size: 30, faults: [] }, ...more });
  return { id: "c1", title: "made-up", state: "done", options: { src: "ja", dst: "ko" }, glossary: { 太郎: "타로" }, ...o,
    pages: [
      { name: "001", done: true, w: 400, h: 600, panels: [], units: [line(1, "太郎が来た", "타로가 왔다"), line(2, "港だ", "항구다"), line(3, "太郎！", "타로!", { keep: true })] },
      { name: "002", done: true, w: 400, h: 600, panels: [], units: [line(1, "太郎と港", "타로와 항구"), line(2, "太郎か", "그 아이인가")] },
      { name: "003", done: true, w: 400, h: 600, panels: [], units: [line(1, "港", "항구")] },
    ] };
}
/** A back end that records what it is asked: calls = [[method, …args]]. */
function made(o = {}) {
  const calls = [];
  const backend = {
    calls,
    info: async () => ({ features: o.edits === false ? {} : { edits: true } }),
    project: async () => o.job || project(),
    edit: async (...a) => { calls.push(["edit", ...a]); return { queued: 0 }; },
    exportScript: async (...a) => { calls.push(["exportScript", ...a]);
      return { bytes: new Uint8Array([0xef, 0xbb, 0xbf, 0x61]), name: "made-up_ko." + (a[1] || "csv") }; },
    importScript: async (...a) => { calls.push(["importScript", ...a]);
      return o.importAnswer || { pages: [{ page: "001", lines: 1, step: "s0001" }], lines: 1, skipped: [], ignored: [], lettering: "done" }; },
    editMany: async (...a) => { calls.push(["editMany", ...a]); return o.answer ? o.answer(a[1]) : { pages: (a[1].pages || []).map((p) => ({ page: p.page, lines: p.units.length, step: "s0001" })),
      lines: (a[1].pages || []).reduce((n, p) => n + p.units.length, 0), skipped: [], lettering: (a[1].pages || []).length ? "done" : "none" }; },
  };
  if (o.runFind) backend.runFind = o.runFind;
  return { backend, tools: makeTools(defs, backend, { route: o.route || "local", picturesAllowed: false, ...(o.host || {}) }) };
}

// ---- export_script / import_script: the two tools are CALLABLE, not just listed
{
  const saved = [];
  const { backend, tools } = made({ host: { saveFile: async (folder, name, bytes) => { saved.push([folder, name, bytes.length]); return "/made-up/" + name; },
    readFile: async (path) => ({ name: path.split("/").pop(), bytes: new Uint8Array([112, 97, 103, 101, 10]) }) } });
  const r = await tools.call("export_script", { project_id: "c1", format: "xlsx" });
  check(!r.isError && saved.length === 1 && saved[0][1] === "made-up_ko.xlsx" && backend.calls[0][0] === "exportScript"
    && backend.calls[0][1] === "c1" && backend.calls[0][2] === "xlsx",
    "export_script: saveFile is handed the script under its own name, from exportScript");
  check(!r.isError && /Saved project c1's script as XLSX/.test(r.content[0].text),
    "export_script: its sentence names the file and the format (" + (r.content[0].text || "").slice(0, 80) + ")");
  const r2 = await tools.call("import_script", { project_id: "c1", file: "/made-up/script.csv" });
  check(!r2.isError && backend.calls.at(-1)[0] === "importScript" && backend.calls.at(-1)[3] === "script.csv"
    && backend.calls.at(-1)[4] === "csv", "import_script: the file is read and sent, with its own name and format");
  check(!r2.isError && /1 line\(s\) written/.test(r2.content[0].text) && sc(r2).lettering === "done",
    "import_script: the answer says how many lines were written and how the lettering went (" + r2.content[0].text + ")");
  const r3 = await tools.call("import_script", { project_id: "c1", file: "/made-up/script.txt" });
  check(!r3.isError && backend.calls.at(-1)[4] === "txt", "import_script: the format comes from the file's own extension");
  // a .tsv is one of the five formats the export writes: without its extension in the list it was sent as csv and
  // refused, "has no page, balloon and translation columns", while the tool says the format comes from the extension
  const r4 = await tools.call("import_script", { project_id: "c1", file: "/made-up/script.tsv" });
  check(!r4.isError && backend.calls.at(-1)[4] === "tsv",
    "import_script: a .tsv is read as a .tsv from its own extension (" + backend.calls.at(-1)[4] + ")");
}

// ---- replace_in_project: one editMany for all pages, the plan's units as they are
{
  const { backend, tools } = made();
  const r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", expect_total: 3 });
  const d = sc(r), b = backend.calls[0]?.[2];
  check(!r.isError && backend.calls.length === 1 && backend.calls[0][0] === "editMany" && backend.calls[0][1] === "c1" && eq(Object.keys(b), ["what", "pages"]) && b.what === "replace"
    && eq(b.pages, [{ page: "001", units: [{ id: 2, tr: "부두다", was: "항구다" }] }, { page: "002", units: [{ id: 1, tr: "타로와 부두", was: "타로와 항구" }] },
      { page: "003", units: [{ id: 1, tr: "부두", was: "항구" }] }]),
    "replace_in_project: one editMany {what: replace, pages} with id, tr and was per line, no names part");
  check(d.hits === 3 && d.lines === 3 && d.total === 3 && eq(d.pages.map((p) => [p.page, p.lines, p.step]), [["001", 1, "s0001"], ["002", 1, "s0001"], ["003", 1, "s0001"]])
    && d.lettering === "done" && d.changed.length === 3 && d.changed[0] === 'page 001 line 2: translation "항구다" → "부두다"' && eq(d.skipped, []),
    "… answered with hits, lines, the pages' steps, the changes as sentences, lettering done");
}
{
  const { backend, tools } = made();
  let r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", expect_total: 2 });
  check(code(r) === "stale" && /gives 3 hit/.test(r.content[0].text) && backend.calls.length === 0, "expect_total with another count: stale, nothing sent");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", dry_run: true });
  check(!r.isError && backend.calls.length === 0 && sc(r).preview.length === 3 && eq(sc(r).changed, []) && sc(r).lines === 3 && sc(r).lettering === "none" && sc(r).dry_run === true,
    "dry_run: the preview, nothing sent");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "타로", replacement: "민준", only: [{ page: 1, line: 3 }] });
  check(!r.isError && backend.calls.length === 0 && eq(sc(r).skipped, [{ page: "001", line: 3, why: "kept" }]) && eq(sc(r).changed, []) && sc(r).total === 3,
    "only a kept line chosen: nothing sent, the line listed as kept");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "없는 말", replacement: "x" });
  check(!r.isError && backend.calls.length === 0 && sc(r).total === 0 && /no hit/.test(r.content[0].text), "no hit: nothing sent, said so");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", pages: [3, "003"], only: [{ page: "003", line: 1 }] });
  check(!r.isError && eq(backend.calls[0][2].pages.map((p) => p.page), ["003"]) && sc(r).total === 1, "pages by position and name (the same page twice counts once), with only");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", pages: ["009"] });
  check(code(r) === "not_found", "a page the project does not have: not_found");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "x".repeat(201), replacement: "" });
  check(code(r) === "bad_arguments", "a query over 200 characters: bad_arguments (schema)");
}
{
  // the server left one line alone (it had changed meanwhile): the answer does not claim it
  const { tools } = made({ answer: (b) => ({ pages: [{ page: "001", lines: 1, step: "s0004" }, { page: "003", lines: 1, step: null }], lines: 2,
    skipped: [{ page: "002", line: 1, why: "changed" }], lettering: "queued", names: {}, glossary: {} }) });
  const r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두" });
  const d = sc(r);
  check(!r.isError && d.hits === 2 && d.lines === 2 && d.changed.length === 2 && !d.changed.join(" ").includes("page 002") && eq(d.skipped, [{ page: "002", line: 1, why: "changed" }])
    && d.lettering === "queued" && /wait_for_project/.test(r.content[0].text) && d.pages.length === 2 && d.pages[1].step === null,
    "a line the server skipped (changed meanwhile) is listed, not counted; lettering queued says to wait");
}
{
  const { backend, tools } = made({ job: project({ state: "translating" }) });
  let r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두" });
  check(code(r) === "busy" && backend.calls.length === 0, "replace while the project is at work: busy, nothing sent");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", dry_run: true });
  check(!r.isError && sc(r).lines === 3, "… a dry run still answers");
  r = await tools.call("find_in_project", { project_id: "c1", query: "항구" });
  check(!r.isError && sc(r).total === 3, "… and find works on what is translated so far");
}
{
  const many = project();
  many.pages = Array.from({ length: 70 }, (_, i) => ({ name: String(i + 1).padStart(3, "0"), done: true, w: 400, h: 600, units: [{ id: 1, src: "港", tr: `항구 ${i}`, keep: false }] }));
  const { tools } = made({ job: many });
  const r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두" });
  check(!r.isError && sc(r).lines === 70 && sc(r).changed.length === 51 && sc(r).changed[50] === "… and 20 more", "more than 50 changed lines: the first 50 as sentences, then how many more");
}

// ---- a Willtoon without the multi-page edit: one page goes as that page's own edit, more is not_available
{
  const { backend, tools } = made({ edits: false, route: "hosted" });
  let r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두" });
  check(code(r) === "not_available" && /pages with one page/.test(r.content[0].text) && /001, 002, 003/.test(r.content[0].text) && backend.calls.length === 0,
    "no features.edits, three pages touched: not_available, says to give one page and names them");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", pages: ["002"] });
  check(!r.isError && eq(backend.calls, [["edit", "c1", "002", [{ id: 1, tr: "타로와 부두" }]]]) && sc(r).lettering === "queued" && sc(r).lines === 1
    && eq(sc(r).pages, [{ page: "002", lines: 1, step: null }]), "… one page: that page's own edit (id and tr only), lettering queued on the hosted route");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "민준" });
  check(code(r) === "not_available" && backend.calls.length === 1, "… set_name: not_available (the proper nouns need the multi-page edit)");
  r = await tools.call("get_names", { project_id: "c1" });
  check(!r.isError && sc(r).names.length === 1, "… get_names still reads the list");
  const local = made({ edits: false });
  r = await local.tools.call("replace_in_project", { project_id: "c1", query: "항구", replacement: "부두", pages: [1] });
  check(!r.isError && sc(r).lettering === "done" && local.backend.calls[0][0] === "edit", "the same fall-back on the local route answers lettering done");
}

// ---- set_name
{
  const { backend, tools } = made();
  let r = await tools.call("set_name", { project_id: "c1", source: " 太郎 ", reading: "민준" });
  const d = sc(r), b = backend.calls[0]?.[2];
  check(!r.isError && backend.calls.length === 1 && b.what === "names" && eq(b.names, { set: { 太郎: "민준" } })
    && eq(b.pages, [{ page: "001", units: [{ id: 1, tr: "민준이 왔다", was: "타로가 왔다" }] }, { page: "002", units: [{ id: 1, tr: "민준과 항구", was: "타로와 항구" }] }]),
    `set_name: one editMany {what: names, names.set, pages}; the Korean particles follow the new name (${JSON.stringify(b?.pages?.map((p) => p.units[0].tr))})`);
  check(d.reading === "민준" && d.reading_before === "타로" && d.lines === 2 && d.pages.length === 2 && d.lettering === "done"
    && eq(d.unmatched, [{ page: "002", line: 2, translation: "그 아이인가" }]) && eq(d.skipped, [{ page: "001", line: 3, why: "kept" }])
    && d.changed[0] === `name "太郎": "타로" → "민준" (the agent's)` && d.changed.length === 3,
    "… answered with reading_before, the lines and pages, the unmatched line with its translation, the kept line skipped");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "민준", update_lines: false });
  check(!r.isError && eq(backend.calls[1][2], { what: "names", names: { set: { 太郎: "민준" } } }) && sc(r).lines === 0 && sc(r).lettering === "none",
    "update_lines false: the list only (no pages part)");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: null });
  check(!r.isError && eq(backend.calls[2][2], { what: "names", names: { set: { 太郎: null } } }) && sc(r).reading === null && /taken off the list/.test(sc(r).changed[0]),
    "reading null: not a name ({set: {source: null}}), no line");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "" });
  check(!r.isError && backend.calls.length === 3 && eq(sc(r).changed, []), "an empty reading on an entry that already is the translator's: nothing sent");
  r = await tools.call("set_name", { project_id: "c1", source: "港", reading: "부두", also_replace: ["항구", " 항구 "] });
  check(!r.isError && backend.calls[3][2].pages.length === 3 && /added as/.test(sc(r).changed[0]) && sc(r).reading_before === null, "a new name with also_replace: added, its lines updated");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "two\nlines" });
  check(code(r) === "bad_arguments" && backend.calls.length === 4, "a reading on two lines: bad_arguments, nothing sent");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "   " });
  check(code(r) === "bad_arguments" && backend.calls.length === 4, "a reading of spaces only: bad_arguments (not taken as the empty reading)");
  r = await tools.call("set_name", { project_id: "c1", source: "x".repeat(41), reading: "y" });
  check(code(r) === "bad_arguments", "a source over 40 characters: bad_arguments (schema)");
}
{
  const job = project(); job.pages[1].units[1].tr = "타로인가";
  const { backend, tools } = made({ job });
  const r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "타로" });
  check(!r.isError && eq(backend.calls[0][2], { what: "names", names: { set: { 太郎: "타로" } } }) && /is the agent's now/.test(sc(r).changed[0]) && sc(r).lines === 0,
    "the translator's own entry set to the reading it has: kept as the agent's (the list only, no line)");
}
{
  // the user's own entry, already in force everywhere: nothing to do; set back to the translator: {source: ""}
  const job = project({ names: { v: 1, set: { 太郎: { tr: "타로", by: "user", t: 1 } }, off: ["港"], later: [] } });
  job.pages[1].units[1].tr = "타로인가";
  const { backend, tools } = made({ job });
  let r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "타로" });
  check(!r.isError && backend.calls.length === 0 && eq(sc(r).changed, []) && /Nothing changed/.test(r.content[0].text), "the reading already set and in every line: nothing sent");
  r = await tools.call("set_name", { project_id: "c1", source: "太郎", reading: "" });
  check(!r.isError && eq(backend.calls[0][2], { what: "names", names: { set: { 太郎: "" } } }) && sc(r).reading === "타로", "an empty reading: given back to the translator (set: source = the empty text)");
  r = await tools.call("set_name", { project_id: "c1", source: "港", reading: null });
  check(!r.isError && backend.calls.length === 1, "null on a source that already is no name: nothing sent");
  r = await tools.call("get_names", { project_id: "c1" });
  check(!r.isError && sc(r).from === "ja" && sc(r).to === "ko" && eq(sc(r).not_names, ["港"]) && sc(r).names[0].by === "user" && sc(r).names[0].lines === 4
    && sc(r).names[0].differs === 0 && eq(sc(r).pending_updates, []), "get_names: from, to, the rows, not_names");
}
{
  // while the project is being translated: the list only; afterwards the earlier lines (names.later) are updated and marked done
  const running = made({ job: project({ state: "translating" }) });
  let r = await running.tools.call("set_name", { project_id: "c1", source: "太郎", reading: "민준" });
  check(!r.isError && eq(running.backend.calls[0][2], { what: "names", names: { set: { 太郎: "민준" } } }) && sc(r).lines === 0 && sc(r).lettering === "none"
    && /pending_updates/.test(sc(r).note || "") && sc(r).changed.length === 1, "set_name while the project runs: the name is stored, no line, the note says the earlier pages wait");
  const job = project({ glossary: { 太郎: "민준" }, names: { v: 1, set: { 太郎: { tr: "민준", by: "agent", t: 2 } }, off: [], later: [{ src: "太郎", from: "타로", to: "민준", by: "agent", t: 2 }] } });
  const after = made({ job });
  r = await after.tools.call("get_names", { project_id: "c1" });
  check(eq(sc(r).pending_updates, [{ source: "太郎", from: "타로", to: "민준", lines: 2 }]) && sc(r).names[0].differs === 3 && sc(r).names[0].by === "agent",
    "get_names after the run: pending_updates with how many lines wait");
  r = await after.tools.call("set_name", { project_id: "c1", source: "太郎", reading: "민준" });
  const b = after.backend.calls[0]?.[2];
  check(!r.isError && b.what === "names" && eq(b.names, { done: ["太郎"] }) && b.pages.length === 2 && sc(r).lines === 2 && sc(r).changed.length === 2,
    "set_name with the same reading then: the earlier lines updated, names.done drops the pending note, the list is not set again");
}

// ---- the pattern hook: a pattern goes to the host (or the back end), plain text is searched here
{
  const seen = [];
  const hook = async (op, args) => { seen.push([op, Object.keys(args[0]).join(), Object.keys(args[0].pages[0].units[0]).join(), args.length]); const F = await import(new URL("./find_core.mjs", toolsUrl)); return F[op](...args); };
  const { tools } = made({ host: { runFind: hook } });
  let r = await tools.call("find_in_project", { project_id: "c1", query: "항구" });
  check(!r.isError && seen.length === 0, "a plain search does not use the pattern hook");
  r = await tools.call("find_in_project", { project_id: "c1", query: "타로[가와]", regex: true, context: 2, limit: 1 });
  const h = sc(r).hits?.[0] || {};
  check(!r.isError && eq(seen, [["findInProject", "options,pages", "id,src,tr,keep,pending", 2]]) && sc(r).total === 2 && sc(r).truncated === true && sc(r).hits.length === 1
    && eq([h.page, h.line, h.start, h.end, h.match, h.state], ["001", 1, 0, 3, "타로가", "ok"]) && h.source === "太郎が来た" && h.translation === "타로가 왔다"
    && eq(h.before, []) && eq(h.after, [{ line: 2, source: "港だ", translation: "항구다" }, { line: 3, source: "太郎！", translation: "타로!" }]),
    "a pattern goes through host.runFind with a slim copy of the project; hits carry source, translation and the neighbour lines");
  r = await tools.call("replace_in_project", { project_id: "c1", query: "(타로)([가와])", regex: true, replacement: "$1님$2", dry_run: true });
  check(!r.isError && seen[1]?.[0] === "replacePlan" && seen[1][3] === 4 && sc(r).preview[0].after === "타로님가 왔다", "replace with a pattern: replacePlan through the hook");
  const slow = made({ host: { runFind: async () => { throw Object.assign(new Error("too long"), { code: "slow_pattern" }); } } });
  r = await slow.tools.call("find_in_project", { project_id: "c1", query: "(a+)+$", regex: true });
  check(code(r) === "bad_arguments" && /slow_pattern/.test(r.content[0].text), "the hook's slow_pattern: bad_arguments with slow_pattern in the message");
  const viaBackend = made({ runFind: async (op) => { seen.push(["backend", op]); return { hits: [], total: 0, pages: 0, truncated: false }; } });
  r = await viaBackend.tools.call("find_in_project", { project_id: "c1", query: "a+", regex: true });
  check(!r.isError && eq(seen[seen.length - 1], ["backend", "findInProject"]), "without a host hook the back end's runFind is used");
  r = await made().tools.call("find_in_project", { project_id: "c1", query: "(", regex: true });
  check(code(r) === "bad_arguments" && /cannot be used/.test(r.content[0].text), "a pattern that does not compile: bad_arguments with the engine's reason");
  r = await made().tools.call("find_in_project", { project_id: "c1", query: "x*", regex: true });
  check(!r.isError && sc(r).total === 0 && sc(r).empty_pattern === true, "a pattern that matches only nothing: total 0, empty_pattern");
  r = await made().tools.call("find_in_project", { project_id: "c1", query: "港", in: "source", source_contains: "太郎" });
  check(!r.isError && sc(r).total === 1 && sc(r).hits[0].page === "002" && sc(r).in === "source", "in: source with source_contains");
}

// ---- the bridge's own worker (mcp/willtoon_mcp.mjs runFind): the core's answer, its refusals, the time limit
{
  const job = { pages: [{ name: "001", units: [{ id: 1, src: "", tr: "a".repeat(40) + "!" }, { id: 2, src: "", tr: "made-up line" }] }] };
  const r = await runFind("findInProject", [job, { query: "l[a-z]+e", regex: true }]);
  check(r.total === 1 && r.hits[0].match === "line" && eq(FIND_OPS, ["findInProject", "replacePlan"]), "runFind (worker thread): the core's result comes back");
  const p = await runFind("replacePlan", [job, { query: "(made)-up", regex: true }, "$1", undefined]);
  check(p.lines === 1 && p.pages[0].units[0].tr === "made line", "runFind: replacePlan in the worker");
  let e1 = null; try { await runFind("findInProject", [job, { query: "(", regex: true }]); } catch (e) { e1 = e; }
  check(e1?.code === "bad_pattern" && /regular expression/i.test(e1.message), "runFind: a bad pattern is refused with the core's code and the engine's message");
  let e2 = null; try { await runFind("nameRows", [job]); } catch (e) { e2 = e; }
  check(e2?.code === "bad_query", "runFind: only the two search calls run in the worker");
  const t0 = Date.now(); let e3 = null;
  try { await runFind("findInProject", [job, { query: "(a+)+$", regex: true }], 400); } catch (e) { e3 = e; }
  const took = Date.now() - t0;
  check(e3?.code === "slow_pattern" && took >= 380 && took < 3000, `runFind: a pattern that runs away is ended at the time limit: slow_pattern (${took} ms with a 400 ms limit)`);
  const again = await runFind("findInProject", [job, { query: "made", regex: true }]);
  check(again.total === 1, "… and the next search works");
}

// ---- move_line where the lettering is queued (the hosted route): the frame is answered, the size and faults are not known yet
{
  const { backend, tools } = made({ route: "hosted" });
  let r = await tools.call("move_line", { project_id: "c1", page: 1, line: 2, dx: 30.4, dy: -500 });
  const d = sc(r);
  check(!r.isError && eq(backend.calls[0], ["edit", "c1", "001", [{ id: 2, box: [40, 0, 140, 60], px: 30 }], undefined]) && eq(d.moved, [30, -20]) && d.clamped === true
    && eq(d.box, [40, 0, 140, 60]) && eq(d.area, [40, 0, 140, 60]) && d.lettered_px_before === 30 && d.lettered_px === null && d.faults === null && d.lettering === "queued",
    `move_line (hosted): the frame shifted and cut at the page's edge goes as the page's edit; size and faults come after the task (${JSON.stringify(d.moved)})`);
  r = await tools.call("move_line", { project_id: "c1", page: 1, line: 3, dx: 5, dy: 5 });
  check(code(r) === "refused" && /set_line_keep false first/.test(r.content[0].text), "move_line on a kept line: refused, says what to do");
  r = await tools.call("move_line", { project_id: "c1", page: 1, line: 2, dx: 0.2, dy: -0.4 });
  check(!r.isError && eq(sc(r).changed, []) && eq(sc(r).moved, [0, 0]) && sc(r).clamped === false && backend.calls.length === 1, "a move that rounds to 0, 0: nothing changed, nothing sent");
  const job = project(); job.pages[0].units[1].area = null; job.pages[0].done = false;
  r = await made({ job }).tools.call("move_line", { project_id: "c1", page: 1, line: 2, dx: 5, dy: 5 });
  check(code(r) === "not_found" && /not lettered yet/.test(r.content[0].text), "move_line on a line that is not lettered yet: not_found");
}
check(stepText({ who: "agent", what: "replace", n: 3 }) === "Agent — find and replace of 3 lines" && stepText({ who: "user", what: "names", n: 1 }) === "You — name change of 1 line",
  "the history's words for the two new kinds of step");

// ---- get_app_info's exports: the server's own list, [] on a server too old to send one, and named in
// the one-line text when the list is short (a longer one stays out of the sentence and is in the data only)
{
  const infoWith = (more) => {
    // makeTools reads `info` off the BACKEND (mcp/tools.mjs:176), so the made-up back end carries it itself
    const m = made({});
    const b = m.backend;
    b.info = async () => ({ langs: { ko: { name: "Korean", native: "한국어" } }, version: "9.9", ...more });
    return { tools: makeTools(defs, b, { route: "local", picturesAllowed: false }) };
  };
  let r = await infoWith({ exports: ["cbz", "script", "clean", "psd"] }).tools.call("get_app_info", {});
  let d = sc(r);
  check(eq(d.exports, ["cbz", "script", "clean", "psd"]) && /exports cbz, script, clean, psd/.test(r.content[0].text),
    `get_app_info: the server's exports, in the data and named in the line (${JSON.stringify(d.exports)})`);
  r = await infoWith({}).tools.call("get_app_info", {});
  d = sc(r);
  check(eq(d.exports, []) && !/exports/.test(r.content[0].text), "get_app_info: a server that sends no exports gives [] and names none");
  r = await infoWith({ exports: ["cbz", "script", "clean", "psd", "psd_text", "more"] }).tools.call("get_app_info", {});
  d = sc(r);
  check(eq(d.exports, ["cbz", "script", "clean", "psd", "psd_text", "more"]) && !/exports/.test(r.content[0].text),
    "get_app_info: a long export list is in the data, out of the one-line text");
  r = await infoWith({ exports: "not a list" }).tools.call("get_app_info", {});
  check(eq(sc(r).exports, []), "get_app_info: an exports field that is not a list gives [], never the raw value");
}
console.log(JSON.stringify(out));
"""


async def find_helper():
    """🔍 📛 The find, replace, names and move tools against made-up back ends (FIND_HELPER): each of its checks is one
    check here."""
    helper = os.path.join(root, "find_helper.mjs")
    with open(helper, "w", encoding="utf-8") as fh:
        fh.write(FIND_HELPER)
    proc = await asyncio.create_subprocess_exec(NODE, helper, "file://" + os.path.join(REPO, "mcp", "tools.mjs"), os.path.join(REPO, "mcp", "tools.json"),
                                                "file://" + BRIDGE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    so, se = await proc.communicate()
    try:
        rows = json.loads(so)
    except ValueError:
        rows = []
    check(proc.returncode == 0 and len(rows) == 65, f"the made-up back ends ran ({len(rows)} checks){'' if rows else ': ' + se.decode()[-300:]}")
    for row in rows:
        check(row.get("ok"), "made-up back end: " + str(row.get("msg")))


async def edits_route(base, jid):
    """Does this server have the multi-page edit (docs/CONTRACT.md §5 POST …/edits)? It refuses an empty body with a
    sentence of its own; a server without the route answers 404 or 405."""
    async with aiohttp.ClientSession() as s:
        async with s.post(f"{base}/api/projects/{jid}/edits", json={}) as r:
            route = r.status not in (404, 405)
        async with s.get(f"{base}/api/info") as r:
            feature = bool(((await r.json()).get("features") or {}).get("edits"))
    return route, feature


async def export_psd(b, app, base, jid, out_dir):
    """📚 export_psd through tools/call, against the stand-in server: the whole project (a zip of layered files, read back
    with psd-tools), one page bare with `page=`, a page with no cleaned picture left out and reported, and the refusals: a
    page the project does not have (not_found), a page never lettered / a project with no lettered page (nothing_to_do),
    and a folder that is not a full path (file_error). Made-up pages only; skipped, with a line, when psd-tools or
    PhotoshopAPI is not installed — the app's own route test covers the writer in that case."""
    T = b.tool
    if not PSD_READER:
        check(True, "export_psd: skipped (psd-tools or PhotoshopAPI is not installed on this test machine)")
        return

    C = {"project_id": jid}
    j = sc(await T("get_project", C))
    names = [p["page"] for p in j.get("pages", [])]
    # ---- the whole project: one zip, a layered file a page
    r = await T("export_psd", {**C, "folder": out_dir})
    d = sc(r)
    f = d.get("file", "")
    if not check(not r.get("isError") and os.path.isfile(f) and f.endswith("_psd.zip"),
                 f"export_psd: a .zip written ({f or r.get('content', [{}])[0].get('text', '')[:120]})"):
        # no implementation (or the call failed): say the rest cannot be judged, so a tree without the tool fails here
        # instead of stopping the file on an empty path
        check(False, "export_psd: the layered export could not be read back (no file was written)")
        return
    with zipfile.ZipFile(f) as z:
        entries = z.namelist()
        check(entries == [f"{n}.psd" for n in names], f"export_psd: one <page>.psd a page ({entries})")
        ok = []
        for n in names:
            fd = PSDImage.open(io.BytesIO(z.read(f"{n}.psd")))
            out = os.path.join(app["jobs_for"]("local").path(jid), "out", n + ".png")
            with PILImage.open(out) as im:
                want = im.convert("RGB")
            got = fd.composite().convert("RGB")
            # the layers are stored bottom to top: psd-tools' index 0 is the bottom, so the original picture is FIRST
            ok.append(got.size == want.size and got.tobytes() == want.tobytes()
                      and [l.name.rstrip("\x00") for l in fd][:1] == ["original"])
        check(all(ok), f"export_psd: every layered file's composite is the lettered page ({len(ok)} pages, psd-tools)")
        check(d.get("pages") == len(names) and d.get("missing") == [],
              f"export_psd: the result counts the pages it made and reports none missing ({d.get('pages')}, {d.get('missing')})")
    r = await T("export_psd", {**C, "folder": out_dir})
    check(sc(r).get("file") not in ("", f) and " (2)" in sc(r).get("file", ""),
          "export_psd again: a new file, the first one is not overwritten")
    # a page without its cleaned picture: left out of the zip, and named in the result (the writer's MISSING.txt rule)
    jobs = app["jobs_for"]("local")
    clean2 = jobs.path(jid, "clean", names[1] + ".png")
    keep = open(clean2, "rb").read()
    os.remove(clean2)
    try:
        r = await T("export_psd", {**C, "folder": out_dir})
        d = sc(r)
        with zipfile.ZipFile(d.get("file", "")) as z:
            got = [n for n in z.namelist() if n.endswith((".psd", ".psb"))]
            has_txt = "MISSING.txt" in z.namelist()
        check(got == [f"{names[0]}.psd"] and has_txt and d.get("missing") == [names[1]],
              f"export_psd: a page with no cleaned picture is left out, MISSING.txt is in the zip and the result names it "
              f"({got}, {d.get('missing')})")
    finally:
        with open(clean2, "wb") as fh:
            fh.write(keep)
    # ---- the editable text layers: `text: true` reaches the route, and the file really carries them
    # the project's pages need the fit the letterer leaves (out/<page>_fit.json), or no type layer can be placed
    for _n in names:
        _f = os.path.join(app["jobs_for"]("local").path(jid), "out", _n + "_fit.json")
        with open(_f, "w", encoding="utf-8") as fh:
            json.dump({"1": {"size": 12, "lines": 1, "dir": "h", "area": [10.0, 10.0, 20.0, 15.0]}}, fh)

    def _types(data):
        d = PSDImage.open(io.BytesIO(data))
        out = []

        def walk(ls):
            for l in ls:
                if l.kind == "type":
                    out.append(l.name.rstrip("\x00"))
                elif l.is_group():
                    walk(l)
        walk(d)
        return out

    r = await T("export_psd", {**C, "folder": out_dir, "text": True})
    d = sc(r)
    check(not r.get("isError") and d.get("text_layers") is True,
          f"export_psd: text: true is accepted and reported ({d.get('text_layers')!r})")
    with zipfile.ZipFile(d.get("file", "")) as z:
        typed = {n: _types(z.read(n)) for n in z.namelist() if n.endswith((".psd", ".psb"))}
    check(all(v for v in typed.values()) and len(typed) == len(names),
          f"export_psd: with text: true every page carries its type layer ({ {k: len(v) for k, v in typed.items()} })")
    r = await T("export_psd", {**C, "folder": out_dir})
    d = sc(r)
    with zipfile.ZipFile(d.get("file", "")) as z:
        plain = {n: _types(z.read(n)) for n in z.namelist() if n.endswith((".psd", ".psb"))}
    check(all(v == [] for v in plain.values()),
          f"export_psd: without it the same pages have no type layer ({ {k: len(v) for k, v in plain.items()} })")
    check(sc(r).get("text_layers") is False, "export_psd: …and the result says so")

    # ---- one page, bare
    r = await T("export_psd", {**C, "page": names[0], "folder": out_dir})
    d = sc(r)
    bare = d.get("file", "")
    with open(bare, "rb") as fh:
        head = fh.read(4)
    check(not r.get("isError") and bare.endswith(".psd") and head == b"8BPS" and d.get("page") == names[0],
          f"export_psd page=: one bare .psd, not a zip ({os.path.basename(bare)}, {head!r})")
    # ---- the refusals
    r = await T("export_psd", {**C, "page": "999"})
    check(err_code(r) == "not_found", "export_psd page=999: not_found")
    # a page the FORMAT cannot hold, and a line id that cannot name a layer: the bridge maps them to its own errors, not
    # not_found — the project and the page are there (the app answers 400 too_big / 400 bad_line). Both are made up here,
    # on the server's own folder, like the route test's.
    def plant(jid_bad, w, h, unit):
        chd = app["jobs_for"]("local").path(jid_bad)
        for dd in ("src", "out", "clean", "layout", "trans", "draw", "masks"):
            os.makedirs(os.path.join(chd, dd), exist_ok=True)
        # the picture really is the claimed size: the writer's size check reads the stored page, not the layout
        PILImage.new("RGB", (w, h), (12, 12, 12)).save(os.path.join(chd, "src", "001.png"))
        PILImage.new("RGB", (w, h), (12, 12, 12)).save(os.path.join(chd, "out", "001.png"))
        with open(os.path.join(chd, "layout", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"page": "001", "w": w, "h": h, "units": [unit] if unit else []}, f)
        with open(os.path.join(chd, "trans", "001.json"), "w", encoding="utf-8") as f:
            json.dump({"units": {unit["id"]: {"src": "s", "tr": "t"}} if unit else {}}, f)
        with open(os.path.join(chd, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"id": jid_bad, "title": jid_bad, "state": "done", "pages": ["001"], "options": {},
                       "created": 1, "updated": 1}, f)
        return jid_bad

    tall = plant("ZZ_tall_page", 4, 300_001, None)
    r = await T("export_psd", {"project_id": tall, "page": "001", "folder": out_dir})
    check(err_code(r) == "too_big" and "300000" in r["content"][0]["text"],
          f"export_psd on a 4 x 300 001 page: too_big, its sentence kept ({err_code(r)}; "
          f"{r.get('content', [{}])[0].get('text', '')[:160]})")
    weird = plant("ZZ_bad_line", 40, 60, {"id": "a\x00b", "kind": "bubble", "bubble": True, "area": [2, 2, 20, 10]})
    r = await T("export_psd", {"project_id": weird, "page": "001", "folder": out_dir})
    check(err_code(r) == "bad_arguments" and "layer name" in r["content"][0]["text"],
          f"export_psd on a line id with a NUL: bad_arguments, its sentence kept ({err_code(r)})")
    r = await T("export_psd", {**C, "folder": "relative/folder"})
    check(err_code(r) == "file_error", "export_psd into a relative folder: file_error")
    # a project with no lettered page: nothing_to_do (the app's 409 not_ready, its sentence kept)
    fresh = await made_up_project(base, "ZZ made-up unlettered")
    out = jobs.path(fresh, "out")
    moved = os.path.join(root, "moved_out_" + fresh)
    os.rename(out, moved)
    try:
        r = await T("export_psd", {"project_id": fresh})
        check(err_code(r) == "nothing_to_do" and "no lettered page" in r["content"][0]["text"],
              f"export_psd on a project with no lettered page: nothing_to_do ({err_code(r)})")
        r = await T("export_psd", {"project_id": fresh, "page": "001"})
        check(err_code(r) == "nothing_to_do", "export_psd page= on a page never lettered: nothing_to_do")
    finally:
        os.rename(moved, out)


async def agent_lettering(b, jid):
    """🤖 The agent lettering through the bridge and the real local app: get_project_text, hand_in_translations, letter_lines (a spec,
    "app", a lettering that does not write the translation), its history step and undo, get_lettering_facts, add_text_box
    (a dry run). (tests/test_letter_tools.mjs tests every branch behind a made-up back end.)"""
    T = b.tool
    C = {"project_id": jid}
    r = sc(await T("get_project_text", C))
    pages = r.get("pages") or [{}]
    p1 = pages[0]
    check(len(pages) == 1 and p1.get("page") == "001" and len(p1.get("lines") or []) == 3 and r.get("next_cursor") is None
          and all(set(x) >= {"line", "kind", "source", "translation", "lettering"} for x in p1["lines"])
          and (r.get("totals") or {}).get("lines") == 3 and r.get("style_note") is None and isinstance(r.get("names"), list),
          f"get_project_text: the project's one page, its three lines, totals, the style note and names ({r.get('totals')})")
    one = p1["lines"][0]
    k = one["line"]
    res = await T("hand_in_translations", {**C, "pages": [{"page": "001", "lines": [{"line": k, "text": "MADE UP HELLO", "was": one["translation"]}]}]})
    d = sc(res)
    pg = (d.get("pages") or [{}])[0]
    check(not res.get("isError") and d.get("lines") == 1 and d.get("lettering") == "done" and pg.get("lettered") is True
          and isinstance(pg.get("step"), str) and pg["step"] and (d.get("filled") or {}).get("lines", 0) >= 1,
          f"hand_in_translations: one line, one step, lettered, filled counted ({d})")
    lines = {x["line"]: x for x in sc(await T("get_page_lines", {"project_id": jid, "page": "001"}))["lines"]}
    bb = lines[k]["bbox"]
    check(lines[k]["translation"] == "MADE UP HELLO" and lines[k]["lettering"] == "app", "… the line says it, lettered by this app")
    spec = {"face": "comic", "fill": "#ff0000", "letter_height_px": 16, "lines": ["MADE UP", "HELLO"],
            "center": [(bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2]}
    res = await T("letter_lines", {**C, "pages": [{"page": "001", "lines": [{"line": k, "lettering": {"spec": spec}}]}]})
    d = sc(res)
    now = ((d.get("pages") or [{}])[0].get("lines_now") or [{}])[0]
    check(not res.get("isError") and now.get("lettered") == "agent" and isinstance(now.get("letter_height_px"), (int, float))
          and isinstance(now.get("area"), list), f"letter_lines: the line lettered by the agent's spec, its numbers ({now})")
    # the review step in the same answer: ORIGINAL | NOW of the line, the same part and scale, magenta corner marks
    imgs = [c for c in res.get("content", []) if c.get("type") == "image"]
    rv = d.get("review") or {}
    shown = (rv.get("shown") or [{}])[0]
    pic = Image.open(io.BytesIO(base64.b64decode(imgs[0]["data"]))) if imgs else None
    check(len(imgs) == 1 and imgs[0].get("mimeType") == "image/png" and rv.get("pictures") == 1 and shown.get("line") == k
          and shown.get("panels") == ["original", "now"] and pic is not None and pic.size == (shown.get("width"), shown.get("height"))
          and res["content"][0]["type"] == "text" and res["content"][2]["type"] == "text" and "magenta" in res["content"][2]["text"],
          f"letter_lines: one review picture with its caption ({rv.get('pictures')}, {shown})")
    if pic is not None:
        px = pic.convert("RGB")
        half = (pic.size[0] - 6) // 2
        mag = [sum(1 for x in range(x0, x0 + half) for y in range(pic.size[1]) if px.getpixel((x, y)) == (255, 0, 255)) for x0 in (0, half + 6)]
        check(mag[0] > 0 and abs(mag[0] - mag[1]) <= 8, f"… the corner marks in both panels, at the same place ({mag})")
    res = await T("get_line_review", {**C, "page": "001"})
    rv = sc(res)
    imgs = [c for c in res.get("content", []) if c.get("type") == "image"]
    check(not res.get("isError") and len(imgs) == 1 and [x.get("line") for x in rv.get("pictures") or []] == [k]
          and rv["pictures"][0].get("by") == "agent" and isinstance(rv["pictures"][0].get("crop"), list),
          f"get_line_review: the line the agent lettered, by default ({rv.get('pictures')})")
    res = await T("get_line_review", {**C, "page": "001", "lines": [k], "with_erased": True})
    w3 = (sc(res).get("pictures") or [{}])[0]
    check(not res.get("isError") and w3.get("panels") == ["original", "now", "erased"] and w3.get("width", 0) > shown.get("width", 0),
          f"… with_erased: a third panel ({w3.get('panels')}, {w3.get('width')})")
    res = await T("get_line_review", {**C, "page": "001", "whole_page": True})
    wp = (sc(res).get("pictures") or [{}])[0]
    check(not res.get("isError") and wp.get("lines") == [k] and wp.get("crop") == [0, 0, 800, 1100] and wp.get("scale") == 1,
          f"… whole_page: one picture of the page with the line's marks ({wp.get('crop')}, {wp.get('scale')})")
    res = await T("get_line_review", {**C, "page": "001", "lines": [999]})
    check(err_code(res) == "not_found", "… a line the page does not have: not_found")
    h = sc(await T("get_history", {"project_id": jid, "page": "001"}))
    applied = [s for s in h.get("steps") or [] if not s.get("undone")]
    check(applied and applied[-1].get("what") == "letter" and applied[-1].get("who") == "agent"
          and applied[-1].get("said") == "Agent — lettering of 1 line", f"… one history step: {applied[-1] if applied else None}")
    res = await T("letter_lines", {**C, "pages": [{"page": "001", "lines": [{"line": k, "lettering": {"spec": {**spec, "lines": ["ELSE"]}}}]}]})
    check(err_code(res) == "bad_arguments" and "does not write" in sc(res)["error"]["message"],
          "a spec that does not write the line's translation: bad_arguments with the app's sentence, nothing written")
    lines = {x["line"]: x for x in sc(await T("get_page_lines", {"project_id": jid, "page": "001"}))["lines"]}
    check(lines[k]["lettering"] == "agent", "… the agent's lettering stays")
    f = sc(await T("get_lettering_facts", {**C, "page": "001"}))
    fl = {x["line"]: x for x in f.get("lines") or []}
    check(len(fl) == 3 and fl[k]["now"]["by"] == "agent" and "spec" in (fl[k]["now"].get("look") or {})
          and all({"bbox", "balloon", "panel", "original", "now"} <= set(x) for x in fl.values()),
          "get_lettering_facts: every line, the agent's look among them")
    # the guidance the bridge reads from the real mcp/lettering.json (tools/lettering_data.py)
    g = sc(await T("get_lettering_guide", C))
    gf = g.get("fonts") or {}
    check(str(g.get("guide", "")).startswith("Lettering a translated line") and len(g.get("faces") or []) == 9 and g.get("target")
          and gf and all("letter_per_size" in e and "advance" in e and "langs" not in e for e in gf.values())
          and g.get("project_font") in gf and isinstance((g.get("svg") or {}).get("available"), bool)
          and "lines" in (g.get("spec_fields") or {}) and "viewBox" in (g.get("svg") or {}).get("rules", ""),
          f"get_lettering_guide: the real guidance: guide, 9 faces, {len(gf)} font(s) of {g.get('target')} with measures, svg rules")
    w = fl[k].get("widths") or {}
    check(w.get("font") == g.get("project_font") and w.get("one_line", 0) > w.get("two_lines", 0) > 0,
          f"get_lettering_facts: the translation's widths in the project's font ({w})")
    await T("undo", {"project_id": jid, "page": "001"})
    lines = {x["line"]: x for x in sc(await T("get_page_lines", {"project_id": jid, "page": "001"}))["lines"]}
    check(lines[k]["lettering"] == "app" and lines[k]["translation"] == "MADE UP HELLO", "undo of the letter step: this app letters the line again, its text stays")
    res = await T("letter_lines", {**C, "pages": [{"page": "001", "lines": [{"line": k, "lettering": "app"}]}]})
    now = ((sc(res).get("pages") or [{}])[0].get("lines_now") or [{}])[0]
    check(not res.get("isError") and now.get("lettered") == "app_by_agent", f"\"app\": this app's letterer, chosen by the agent ({now})")
    dry = sc(await T("add_text_box", {**C, "page": "001", "box": [20, 20, 120, 80], "source": "MADE", "translation": "UP", "dry_run": True}))
    after = sc(await T("get_page_lines", {"project_id": jid, "page": "001"}))["lines"]
    check(dry.get("dry_run") is True and dry.get("source") == "MADE" and dry.get("translation") == "UP" and len(after) == 3,
          f"add_text_box dry run: what the box would say, nothing written ({dry})")
    res = await T("add_text_box", {**C, "page": "001", "box": [5000, 5000, 5100, 5100], "source": "MADE", "translation": "UP", "dry_run": True})
    check(err_code(res) == "bad_arguments", f"add_text_box: a box off the page is the agent's to fix (bad_arguments, {err_code(res)})")
    res = await T("letter_lines", {**C, "review": "none", "pages": [{"page": "001", "lines": [{"line": k, "lettering": {"spec": spec}}]}]})
    check(not res.get("isError") and sc(res).get("lines") == 1 and not any(c.get("type") == "image" for c in res.get("content", []))
          and (sc(res).get("review") or {}).get("pictures") == 0, f"letter_lines review none: numbers only ({sc(res).get('review')})")


async def edit_features(b, app, base, jid):
    T = b.tool
    chd = app["jobs_for"]("local").path(jid)
    C = {"project_id": jid}

    async def lines(page):
        return {x["line"]: x for x in sc(await T("get_page_lines", {**C, "page": page})).get("lines", [])}

    first = await lines("001")
    check(len(first) == 3 and first[1]["translation"].startswith("TR1") and first[2]["translation"].startswith("TR2") and first[2]["source"],
          f"the made-up project: three lines a page ({[x['translation'] for x in first.values()]})")
    src2, tr2 = first[2]["source"], first[2]["translation"]
    order = list(first)   # the page's lines in reading order: a hit's neighbours are the lines beside it there
    at = order.index(2)

    # ---- find_in_project
    r = await T("find_in_project", {**C, "query": "tr2"})
    d = sc(r)
    hits = d.get("hits") or [{}]
    check(not r.get("isError") and d.get("total") == 3 and d.get("pages") == 3 and d.get("truncated") is False and d.get("in") == "translation"
          and [(h["page"], h["line"], h["start"], h["end"], h["match"], h["state"]) for h in hits] == [(p, 2, 0, 3, "TR2", "ok") for p in ("001", "002", "003")]
          and hits[0]["source"] == src2 and hits[0]["translation"] == tr2
          and [x["line"] for x in hits[0]["before"]] == order[max(0, at - 1):at] and [x["line"] for x in hits[0]["after"]] == order[at + 1:at + 2]
          and all(set(x) == {"line", "source", "translation"} for x in hits[0]["before"] + hits[0]["after"]),
          f"find_in_project: three hits on three pages, each with place, source, translation and its neighbour lines ({d.get('total')}, {d.get('pages')})")
    r = await T("find_in_project", {**C, "query": "tr2", "match_case": True})
    check(not r.get("isError") and sc(r).get("total") == 0 and sc(r).get("hits") == [], "Match case: no hit for the other case")
    r = await T("find_in_project", {**C, "query": src2, "in": "source", "context": 0})
    d = sc(r)
    check(d.get("total") == 3 and all(h["line"] == 2 and h["before"] == [] and h["after"] == [] for h in d.get("hits", [])) and d.get("in") == "source",
          "in: source finds the source text; context 0 gives no neighbours")
    r = await T("find_in_project", {**C, "query": "TR[12]\\b", "regex": True, "limit": 4})
    d = sc(r)
    check(not r.get("isError") and d.get("total") == 6 and len(d.get("hits", [])) == 4 and d.get("truncated") is True and "first 4" in r["content"][0]["text"],
          "a pattern (run in the bridge's worker thread): six hits, limit 4 listed, truncated")
    r1 = await T("find_in_project", {**C, "query": "TR", "whole_word": True})
    r2 = await T("find_in_project", {**C, "query": "TR2", "whole_word": True, "pages": [2], "source_contains": src2})
    check(sc(r1).get("total") == 0 and sc(r2).get("total") == 1 and sc(r2)["hits"][0]["page"] == "002", "Whole word; pages by position; source_contains")
    for args, code, what in [
        ({"query": "(", "regex": True}, "bad_arguments", "a pattern that does not compile"),
        ({"query": ""}, "bad_arguments", "an empty query"),
        ({"query": "x", "pages": ["009"]}, "not_found", "a page the project does not have"),
        ({"query": "x", "limit": 2001}, "bad_arguments", "a limit over 2000"),
        ({"query": "x", "in": "both"}, "bad_arguments", "an unknown side"),
    ]:
        r = await T("find_in_project", {**C, **args})
        check(err_code(r) == code, f"find_in_project with {what}: {code}")
    r = await T("find_in_project", {"project_id": "20990101-000000_none", "query": "x"})
    check(err_code(r) == "not_found", "find_in_project in a project that does not exist: not_found")

    # ---- a pattern that runs away is ended by the bridge after 5 s; the bridge answers the next request
    r = await T("edit_line", {**C, "page": "003", "line": 1, "text": "a" * 40 + "!"})
    t0 = asyncio.get_running_loop().time()
    rs = await T("find_in_project", {**C, "query": "(a+)+$", "regex": True})
    took = asyncio.get_running_loop().time() - t0
    p = await b.rpc("ping")
    check(not r.get("isError") and err_code(rs) == "bad_arguments" and "slow_pattern" in rs["content"][0]["text"] and 4.5 <= took < 30 and "result" in p,
          f"a pattern that runs away: ended after the time limit with slow_pattern ({took:.1f} s); the bridge goes on answering")

    # ---- replace_in_project: a dry run changes nothing; expect_total guards
    r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째", "dry_run": True, "expect_total": 3})
    d = sc(r)
    check(not r.get("isError") and d.get("lines") == 3 and d.get("hits") == 3 and d.get("changed") == [] and d.get("lettering") == "none"
          and [(x["page"], x["line"]) for x in d.get("preview", [])] == [("001", 2), ("002", 2), ("003", 2)]
          and d["preview"][0]["before"] == tr2 and d["preview"][0]["after"] == tr2.replace("TR2", "둘째") and (await lines("002"))[2]["translation"] == tr2,
          "replace_in_project dry_run: the preview of three lines, nothing changed on the server")
    r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째", "expect_total": 7})
    check(err_code(r) == "stale" and (await lines("001"))[2]["translation"] == tr2, "expect_total with another count: stale, nothing changed")
    r = await T("replace_in_project", {**C, "query": "tr2", "replacement": "TR2", "pages": ["001"], "only": [{"page": 1, "line": 2}], "regex": True})
    check(not r.get("isError") and sc(r).get("changed") == [] and sc(r).get("lines") == 0 and sc(r).get("skipped") == [{"page": "001", "line": 2, "why": "unchanged"}],
          "a replace that would write what is there: the line listed as unchanged, nothing sent")

    # ---- get_names: the list as the project's job.json holds it (written here: the engine's slice makes it by itself)
    jp = os.path.join(chd, "job.json")
    with open(jp, encoding="utf-8") as fh:
        job = json.load(fh)
    job["glossary"] = {src2: "둘째"}
    job["names"] = {"v": 1, "set": {src2: {"tr": "둘째", "by": "agent", "t": 2.0}}, "off": ["made-up-no-name"],
                    "later": [{"src": src2, "from": "TR2", "to": "둘째", "by": "agent", "t": 2.0}]}
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, ensure_ascii=False)
    r = await T("get_names", C)
    d = sc(r)
    row = (d.get("names") or [{}])[0]
    check(not r.get("isError") and d.get("from") == "ja" and d.get("to") == "ko" and d.get("not_names") == ["made-up-no-name"]
          and (row.get("source"), row.get("reading"), row.get("by"), row.get("lines"), row.get("pages"), row.get("differs"), row.get("first")) == (src2, "둘째", "agent", 3, 3, 3, "001")
          and row.get("check") == ["differs"] and d.get("pending_updates") == [{"source": src2, "from": "TR2", "to": "둘째", "lines": 3}],
          f"get_names: the row with who set it, where it is printed and how many lines differ; pending_updates ({row}, {d.get('pending_updates')})")

    # ---- the multi-page edit itself: only on a server that has the route
    route, feature = await edits_route(base, jid)
    if not (route and feature):
        print(f"skip: this server has no multi-page edit (POST …/edits: {'there' if route else 'no such route'}; /api/info features.edits: {feature}). "
              "NOT run here: replace_in_project over several pages, set_name and their history steps against the real route "
              "(they run when the engine's slice is in the same tree). Run instead: the answers of a Willtoon without it.")
        r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째"})
        check(err_code(r) == "not_available" and "one page" in r["content"][0]["text"] and (await lines("002"))[2]["translation"] == tr2,
              "without the multi-page edit: a replace over three pages is not_available, nothing changed")
        r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째", "pages": ["002"], "expect_total": 1})
        d = sc(r)
        await T("wait_for_project", C)
        h = sc(await T("get_history", {**C, "page": "002"}))
        check(not r.get("isError") and d.get("lines") == 1 and d.get("pages") == [{"page": "002", "lines": 1, "step": None}] and d.get("lettering") == "done"
              and (await lines("002"))[2]["translation"] == tr2.replace("TR2", "둘째") and (await lines("001"))[2]["translation"] == tr2
              and [(s["who"], s["what"]) for s in h.get("steps", [])] == [("agent", "edit")],
              "… on one page it goes as that page's own edit: changed, lettered, one step of the agent's in the page's history")
        r = await T("set_name", {**C, "source": src2, "reading": "셋째"})
        check(err_code(r) == "not_available", "… set_name: not_available")
    else:
        r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째", "expect_total": 3})
        d = sc(r)
        await T("wait_for_project", C)
        h = sc(await T("get_history", {**C, "page": "002"}))
        last = (h.get("steps") or [{}])[-1]
        check(not r.get("isError") and d.get("lines") == 3 and d.get("hits") == 3 and [p["page"] for p in d.get("pages", [])] == ["001", "002", "003"]
              and all(p.get("lines") == 1 and p.get("step") for p in d["pages"]) and d.get("lettering") == "done" and len(d.get("changed", [])) == 3
              and all([(await lines(p))[2]["translation"] == tr2.replace("TR2", "둘째") for p in ("001", "002", "003")]),
              f"replace_in_project over three pages: every page changed and lettered in the call, a step id per page ({d.get('pages')}, {d.get('lettering')})")
        check((last.get("who"), last.get("what"), last.get("n")) == ("agent", "replace", 1) and last.get("said") == "Agent — find and replace of 1 line",
              f"each page's history holds one step of the agent's: find and replace ({last})")
        r = await T("replace_in_project", {**C, "query": "TR2", "replacement": "둘째", "expect_total": 3})
        check(err_code(r) == "stale", "the same replace again with the old total: stale")
        r = await T("undo", {**C, "page": "002"})
        await T("wait_for_project", C)
        check(not r.get("isError") and (await lines("002"))[2]["translation"] == tr2 and (await lines("001"))[2]["translation"] == tr2.replace("TR2", "둘째"),
              "undo on one page takes back that page's line only")
        # set_name: the reading in force (written above), with the earlier lines still to update (names.later)
        r = await T("set_name", {**C, "source": src2, "reading": "둘째"})
        d = sc(r)
        await T("wait_for_project", C)
        g = sc(await T("get_names", C))
        check(not r.get("isError") and d.get("lines") == 1 and [p["page"] for p in d.get("pages", [])] == ["002"] and d.get("lettering") == "done"
              and (await lines("002"))[2]["translation"] == tr2.replace("TR2", "둘째") and g.get("pending_updates") == [] and g["names"][0]["differs"] == 0,
              f"set_name with the reading in force: the line that still had the old spelling updated, pending_updates emptied ({d.get('pages')}, {g.get('pending_updates')})")
        r = await T("set_name", {**C, "source": src2, "reading": "셋째"})
        d = sc(r)
        await T("wait_for_project", C)
        g = sc(await T("get_names", C))
        h = sc(await T("get_history", {**C, "page": "001"}))
        last = (h.get("steps") or [{}])[-1]
        check(not r.get("isError") and d.get("reading_before") == "둘째" and d.get("lines") == 3 and d.get("unmatched") == []
              and (await lines("003"))[2]["translation"] == tr2.replace("TR2", "셋째") and g["names"][0]["reading"] == "셋째" and g["names"][0]["by"] == "agent"
              and (last.get("who"), last.get("what")) == ("agent", "names"),
              f"set_name with a new reading: three lines on three pages, the list says the agent's, a names step per page ({d.get('lines')}, {last})")
        src1 = first[1]["source"]
        r = await T("set_name", {**C, "source": src1, "reading": "첫째"})
        d = sc(r)
        g = sc(await T("get_names", C))
        check(not r.get("isError") and d.get("reading_before") is None and d.get("lines") == 0 and len(d.get("unmatched", [])) >= 2
              and all(set(u) == {"page", "line", "translation"} for u in d["unmatched"]) and any(n["source"] == src1 and n["reading"] == "첫째" for n in g["names"]),
              f"set_name on a new name with no old spelling: added, the lines that print it listed as unmatched ({len(d.get('unmatched', []))})")
        r = await T("set_name", {**C, "source": src1, "reading": None})
        g = sc(await T("get_names", C))
        check(not r.get("isError") and src1 in g.get("not_names", []) and not any(n["source"] == src1 for n in g["names"]), "set_name null: off the list, among not_names")
        # while the project is at work: the names part is taken, the lines are not
        fake.delay = 1.5
        await T("translate_page_again", {**C, "page": "001"})
        for _ in range(100):
            if sc(await T("get_project", C)).get("state") != "queued":
                break
            await asyncio.sleep(0.05)
        r = await T("set_name", {**C, "source": src2, "reading": "넷째"})
        rr = await T("replace_in_project", {**C, "query": "TR1", "replacement": "첫"})
        fake.delay = 0
        d = sc(r)
        check(not r.get("isError") and d.get("lines") == 0 and d.get("lettering") == "none" and "pending_updates" in (d.get("note") or "") and err_code(rr) == "busy",
              f"while the project runs: set_name stores the name and changes no line; replace_in_project is busy ({d.get('note', '')[:60]})")
        await T("wait_for_project", {**C, "timeout_seconds": 60})
        g = sc(await T("get_names", C))
        check(any(n["source"] == src2 and n["reading"] == "넷째" for n in g.get("names", [])), "after the run the list holds the name set meanwhile")

    # ---- move_line: page 003, line 2 lettered in [560, 40, 760, 223] on the 800 x 1100 page
    P = {**C, "page": "003"}
    l2 = (await lines("003"))[2]
    check(l2["box"] is None and l2["area"] == [560, 40, 760, 223], f"before the move: an automatic line with its area ({l2['box']}, {l2['area']})")
    r = await T("move_line", {**P, "line": 2, "dx": 30.4, "dy": 25})
    d = sc(r)
    check(not r.get("isError") and d.get("moved") == [30, 25] and d.get("clamped") is False and d.get("box") == [590, 65, 790, 248] and d.get("area") == [590, 65, 790, 248]
          and d.get("lettered_px_before") == 30 and d.get("lettered_px") == 30 and d.get("faults") == ["foreign_script"] and d.get("model_runs") == 0
          and any("text frame automatic → [590, 65, 790, 248]" in c for c in d.get("changed", [])),
          f"move_line: the line's area shifted by (30, 25) with its size, lettered again, letter size and faults answered ({d.get('box')})")
    r = await T("move_line", {**P, "line": 2, "dx": 100, "dy": -1000})
    d = sc(r)
    check(not r.get("isError") and d.get("moved") == [10, -65] and d.get("clamped") is True and d.get("box") == [600, 0, 800, 183],
          f"move_line past the page's edge: cut so the frame stays inside with its size ({d.get('moved')}, {d.get('box')})")
    r = await T("move_line", {**P, "line": 2, "dx": 50, "dy": -3})
    check(not r.get("isError") and sc(r).get("moved") == [0, 0] and sc(r).get("clamped") is True and sc(r).get("changed") == [] and sc(r).get("box") == [600, 0, 800, 183],
          "move_line against the edge it stands at: nothing changed, clamped")
    r = await T("move_line", {**P, "line": 2, "dx": 0, "dy": 0})
    check(not r.get("isError") and sc(r).get("changed") == [] and sc(r).get("clamped") is False, "move_line by 0, 0: nothing changed")
    h = sc(await T("get_history", P))
    check([(s["who"], s["what"]) for s in h.get("steps", [])][-2:] == [("agent", "frames"), ("agent", "frames")], "each move is a frames step of the agent's in the page's history")
    await T("set_line_keep", {**P, "line": 2, "keep": True})
    r = await T("move_line", {**P, "line": 2, "dx": 5, "dy": 5})
    check(err_code(r) == "refused" and "set_line_keep false first" in r["content"][0]["text"], "move_line on a line kept as original: refused, says what to do")
    await T("set_line_keep", {**P, "line": 2, "keep": False})
    for args, code, what in [
        ({"line": 99, "dx": 1, "dy": 1}, "not_found", "a line the page does not have"),
        ({"line": 2, "dx": 1}, "bad_arguments", "no dy"),
        ({"line": 2, "dx": "1", "dy": 1}, "bad_arguments", "dx as text"),
        ({"line": 2, "dx": 1, "dy": 1, "px": 30}, "bad_arguments", "px (not an argument)"),
    ]:
        r = await T("move_line", {**P, **args})
        check(err_code(r) == code, f"move_line with {what}: {code}")

    # ---- get_page_colors: the made-up page (white, 4 px black frames), then a straight line drawn with draw_strokes
    r = await T("get_page_colors", {**P, "points": [[12, 300], [400, 300], [11.6, 299.5]]})
    d = sc(r)
    check(not r.get("isError") and d.get("rev") == 0 and d.get("size") == {"w": 800, "h": 1100}
          and d.get("colors") == [{"at": [12, 300], "color": "#000000", "line_width": 4}, {"at": [400, 300], "color": "#ffffff", "line_width": None},
                                  {"at": [11.6, 299.5], "color": "#000000", "line_width": 4}],
          f"get_page_colors: a frame line is black and 4 px wide, the paper is white and no line ({d.get('colors')})")
    r = await T("draw_strokes", {**P, "strokes": [{"points": [[300, 700], [500, 700]], "size": 6, "color": "#e0524a"}]})
    rc = await T("get_page_colors", {**P, "points": [[400, 700], [300, 700], [400, 720]]})
    d = sc(rc)
    cols = d.get("colors") or [{}, {}, {}]
    check(not r.get("isError") and sc(r).get("strokes") == 1 and d.get("rev") == 1 and cols[0] == {"at": [400, 700], "color": "#e0524a", "line_width": 6}
          and cols[1]["color"] == "#e0524a" and cols[2] == {"at": [400, 720], "color": "#ffffff", "line_width": None},
          f"draw_strokes with two points draws a straight line; get_page_colors reads its colour and width through the drawing ({cols})")
    for args, code, what in [
        ({"points": [[800, 10]]}, "bad_arguments", "a point outside the page"),
        ({"points": [[-1, 10]]}, "bad_arguments", "a point left of the page"),
        ({"points": []}, "bad_arguments", "no point"),
        ({"points": [[1, 1]] * 51}, "bad_arguments", "51 points"),
        ({"points": [[1, 2, 3]]}, "bad_arguments", "a point of three numbers"),
    ]:
        r = await T("get_page_colors", {**P, **args})
        check(err_code(r) == code, f"get_page_colors with {what}: {code}")
    r = await T("get_page_colors", {**C, "page": "009", "points": [[1, 1]]})
    check(err_code(r) == "not_found", "get_page_colors on a page that does not exist: not_found")


async def legacy_and_limits(base):
    """An agent app of the initialize era; a bridge whose app is not running; pictures switched off."""
    dead = f"http://127.0.0.1:{free_port()}"
    b = await Bridge("--server", dead, "--no-pictures").start()
    r = await b.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "made-up", "version": "0"}}, modern=False)
    res = r.get("result", {})
    check(res.get("protocolVersion") == "2025-06-18" and res.get("capabilities", {}).get("tools") is not None
          and res.get("serverInfo", {}).get("name") == "willtoon-mcp" and "resultType" not in res, "initialize (2025-06-18): the asked revision, tools, serverInfo")
    check(no_list(res), "initialize: many languages, none by name")
    await b.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), None)
    r = await b.rpc("tools/list", modern=False)
    check(r.get("result", {}).get("tools") == expected_tools(), "tools/list after initialize (no _meta) = mcp/tools.json")
    r = await b.tool("list_projects", modern=False)
    check(err_code(r) == "server_unreachable" and all(x in r["content"][0]["text"] for x in ("python -m transapp", "Not installed yet?", "https://willtoon.com/connect")),
          "the app not running: server_unreachable with what to do, for somebody who has not installed it too")
    r = await b.tool("get_page_picture", {"project_id": "x", "page": "001"}, modern=False)
    check(err_code(r) == "pictures_off", "--no-pictures: get_page_picture refused with pictures_off")
    r = await b.tool("get_line_review", {"project_id": "x", "page": "001"}, modern=False)
    check(err_code(r) == "pictures_off", "--no-pictures: get_line_review refused with pictures_off (before the app is asked)")
    r = await b.rpc("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}}, modern=False)
    check(r.get("result", {}).get("protocolVersion") == "2025-11-25", "initialize with an unknown revision: answered with 2025-11-25")
    code = await b.close()
    check(code == 0 and not b.bad_lines, "closing stdin ends the bridge (exit 0); every stdout line was JSON")


async def through_a_link():
    """npm starts a package's program through a link in node_modules/.bin."""
    link = os.path.join(root, "willtoon-mcp")
    try:
        os.symlink(BRIDGE, link)
    except OSError:
        print("SKIP: no right to make links here (npm writes a .cmd file there)")
        return
    said = []
    for start in (BRIDGE, link):
        p = await asyncio.create_subprocess_exec(NODE, start, "--version", stdout=asyncio.subprocess.PIPE)
        said.append((await asyncio.wait_for(p.communicate(), 60))[0].decode("utf-8").strip())
    check(said[0] and said[1] == said[0], f"started through a link: the bridge answers as it does by its own name ({said})")


async def main():
    tools_json_shape()
    cfg = make_cfg(root, fake.url, limits={"max_pages": 300, "max_upload_mb": 50})
    cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")   # the shipped fonts: more than one Korean font to choose from
    runner, base = await start_server(cfg)
    try:
        jid = await made_up_project(base, "ZZ made-up harbour")
        jid2 = await made_up_project(base, "ZZ made-up lighthouse", 1)
        out_dir = os.path.join(root, "export")
        os.makedirs(out_dir)
        b = await Bridge("--server", base).start()
        await protocol_modern(b)
        await malformed(b)
        await session(b, base, jid, jid2, out_dir)
        await drawing(b, runner.app, await made_up_project(base, "ZZ made-up drawing", 1))
        await history(b, runner.app, base, await made_up_project(base, "ZZ made-up history", 1), jid2)
        await edit_features(b, runner.app, base, await made_up_project(base, "ZZ made-up names", 3))
        await agent_lettering(b, await made_up_project(base, "ZZ made-up lettering", 1))   # 🤖 the agent's lettering
        await export_psd(b, runner.app, base, jid, out_dir)
        await find_helper()
        code = await b.close()
        check(code == 0 and not b.bad_lines, "closing stdin ends the bridge (exit 0); every stdout line was JSON")
        check("ready" in b.stderr and "harbour" not in b.stderr and "made-up" not in b.stderr,
              "stderr: the start line only, no title or line of the user's")
        await legacy_and_limits(base)
        await through_a_link()
    finally:
        await runner.cleanup()


if not NODE:
    print("FAIL: node is not installed")
    print("0/1 passed")
    sys.exit(1)
asyncio.run(main())
fake.stop()
check.done()
