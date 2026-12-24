# SPDX-License-Identifier: AGPL-3.0-only
"""The routes of "who translates" through a real HTTP client on 127.0.0.1 (transapp/who.py; the job flow itself:
tests/test_jobs_who.py): /api/info features.who; a project created with options.who / style_note; POST
/api/projects/{id}/who, …/finish, …/style_note with their answers, refusals (400 with a sentence, 404, 409 busy) and
the switches of config.toml [agent]. Made-up pages and text only. Usage: <python> tests/test_who_routes.py"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import server  # noqa: E402

check = Check()
root = tmp_root("whoroutes_")
fake = FakeLLM().start()
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)
webdir = os.path.join(root, "web")
os.makedirs(os.path.join(webdir, "static"))
with open(os.path.join(webdir, "index.html"), "w") as f:
    f.write("<!doctype html><title>made-up page</title>")
server.WEB_DIR = webdir


async def start(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    app["jobs_for"]("local").poll = 0.1
    return runner, app, f"http://127.0.0.1:{port}"


def form(n, options):
    fd = aiohttp.FormData(default_to_multipart=True)
    fd.add_field("title", "")
    fd.add_field("urls", "")
    fd.add_field("options", json.dumps(options))
    for i in range(n):
        fd.add_field("pages", page_png(label=f"made-up {i}"), filename=f"{i + 1:03d}.png",
                     content_type="application/octet-stream")
    return fd


async def main(cfg_agent, tag):
    cfg = make_cfg(os.path.join(root, tag), fake.url)
    cfg["agent"] = cfg_agent
    runner, app, base = await start(cfg)
    J = app["jobs_for"]("local")
    async with aiohttp.ClientSession() as s:
        async def get(path):
            async with s.get(base + path) as r:
                return r.status, await r.json()

        async def post(path, body):
            async with s.post(base + path, json=body) as r:
                return r.status, await r.json()

        async def wait(jid, states, t=60):
            for _ in range(int(t / 0.1)):
                st, d = await get(f"/api/projects/{jid}")
                if st == 200 and d["state"] in states:
                    return d
                await asyncio.sleep(0.1)
            return None

        st, info = await get("/api/info")
        w = info["features"].get("who")
        return_off = cfg_agent.get("finish_rest") is False
        if return_off:
            check(w == {"modes": ["app", "agent", "me", "mix"], "finish_rest": False, "style_note": False, "letter_when": "end"},
                  f"info: the switches of [agent] as set ({w})")
        else:
            check(w == {"modes": ["app", "agent", "me", "mix"], "finish_rest": True, "style_note": True, "letter_when": "page"},
                  f"info: features.who, every switch on by default ({w})")

        # a bad start choice is refused before anything is written
        async with s.post(base + "/api/projects", data=form(1, {"src": "ja", "dst": "ko", "who": "robot"})) as r:
            b = await r.json()
        check(r.status == 400 and "who" in b.get("error", ""), f"create: who robot -> 400 with a sentence ({r.status} {b})")

        async with s.post(base + "/api/projects", data=form(2, {"src": "ja", "dst": "ko", "who": "me",
                                                              "style_note": "  made-up tone note  "})) as r:
            b = await r.json()
        check(r.status == 200 and b.get("id"), f"create: who me + a style note ({r.status} {b})")
        jid = b["id"]
        d = await wait(jid, ("awaiting", "done", "failed"))
        if return_off:
            check(d and d["state"] == "awaiting" and d["options"].get("who") == "me" and "style_note" not in d["options"],
                  f"style note switched off: not stored ({d and d['options']})")
        else:
            check(d and d["state"] == "awaiting" and d["options"].get("who") == "me"
                  and d["options"].get("style_note") == "made-up tone note",
                  f"the project waits for me; who + the note (trimmed) stored ({d and (d['state'], d['options'])})")
        check(d and d["awaiting"]["me"]["pages"] == 2 and d["awaiting"]["me"]["filled"] == 0
              and [p.get("who") for p in d["pages"]] == ["me", "me"] and d["pages"][0]["lines"]["of"] == 2,
              f"detail: awaiting counts, page who + lines ({d and (d.get('awaiting'), [p.get('lines') for p in d['pages']])})")

        # the style note
        st, b = await post(f"/api/projects/{jid}/style_note", {"style_note": "new made-up note"})
        if return_off:
            check(st == 400 and "switched off" in b.get("error", ""), f"style_note switched off -> 400 ({st} {b})")
        else:
            check(st == 200 and b == {"style_note": "new made-up note"}, f"POST style_note -> the note kept ({st} {b})")
            st, d = await get(f"/api/projects/{jid}")
            check(d["options"].get("style_note") == "new made-up note", "…and the detail has it")
            for bad in ({}, {"style_note": 5}, {"style_note": "", "x": 1}, {"style_note": "x" * 2001}):
                st, b = await post(f"/api/projects/{jid}/style_note", bad)
                check(st == 400 and isinstance(b.get("error"), str), f"style_note refused: {str(bad)[:40]} -> 400 ({st})")
            st, b = await post(f"/api/projects/{jid}/style_note", {"style_note": ""})
            st2, d = await get(f"/api/projects/{jid}")
            check(st == 200 and d["options"].get("style_note") == "", f"an empty note clears it ({st} {d['options']})")

        # who
        st, b = await post(f"/api/projects/{jid}/who", {"pages": {"001": "agent"}})
        check(st == 200 and b["who_pages"] == {"001": "agent"} and b["queued"] is False and b["retranslate"] == [],
              f"POST who: ✍ -> 🤖 only relabels ({st} {b})")
        for bad, why in (({"pages": {"999": "app"}}, "no such page"), ({"pages": {"001": "robot"}}, "app, agent or me"),
                         ({"pages": {}}, "pages"), ({"every": "choose"}, "every"), ({"bad": 1}, "send pages"),
                         ({"pages": {"001": "app"}, "every": "me"}, "give pages")):
            st, b = await post(f"/api/projects/{jid}/who", bad)
            check(st == 400 and why in b.get("error", ""), f"who refused: {bad} -> 400 '{why}' ({st} {b})")
        st, b = await post("/api/projects/no-such-project/who", {"every": "me"})
        check(st == 404, f"who on a project that does not exist -> 404 ({st} {b})")

        # busy: the run holds the project
        J.current = jid
        try:
            for act, body in (("who", {"every": "me"}), ("finish", {})):
                st, b = await post(f"/api/projects/{jid}/{act}", body)
                if act == "finish" and return_off:
                    check(st == 400 and "switched off" in b.get("error", ""), f"finish switched off -> 400 ({st} {b})")
                else:
                    check(st == 409 and b.get("code") == "busy", f"{act} while the project is worked on -> 409 busy ({st} {b})")
        finally:
            J.current = None

        # Finish the rest
        st, b = await post(f"/api/projects/{jid}/finish", {"x": 1})
        check(st == 400, f"finish with a body -> 400 ({st} {b})")
        st, b = await post(f"/api/projects/{jid}/finish", {})
        if return_off:
            check(st == 400 and "switched off" in b.get("error", ""), f"finish switched off -> 400 ({st} {b})")
        else:
            check(st == 200 and b["retranslate"] == ["001"] and b["queued"] is True and b["accepted"] == {}
                  and b["who_pages"] == {"001": "app"}, f"POST finish: the empty 🤖 page goes to this app ({st} {b})")
            for _ in range(600):   # (the answer can come before the run has taken the project: wait for the page itself)
                d = await wait(jid, ("awaiting", "done", "failed"))
                if not d or all(u["tr"] for u in d["pages"][0]["units"] if not u["keep"]):
                    break
                await asyncio.sleep(0.1)
            p1 = d and d["pages"][0]
            check(d and d["state"] == "awaiting" and p1["who"] == "app" and all(u["tr"] for u in p1["units"] if not u["keep"])
                  and d["awaiting"]["me"]["pages"] == 1 and d["awaiting"]["agent"]["pages"] == 0,
                  f"…page 001 translated by this app, the ✍ page still waits ({d and (d['state'], d.get('awaiting'))})")
    await runner.cleanup()


asyncio.run(main({}, "on"))
asyncio.run(main({"finish_rest": False, "style_note": False, "letter_when": "end"}, "off"))
fake.stop()
check.done()
