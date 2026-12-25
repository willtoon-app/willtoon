# SPDX-License-Identifier: AGPL-3.0-only
"""The leftover route and the `left` count (MissedText slice 1, docs/CONTRACT.md §A) against a live server: a real
project, the answer written to out/<page>_left.json, `GET …/pages/{page}/left` and each page's `left` in the detail
agree; a page never checked answers rev 0; a page whose check
is still to come says so (`pending`, left_later.py); the refusals are 404 no_project / no_page; and a deleted page takes its
answer with it. Made-up pages only. Usage: <python> tests/test_leftover_route.py"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import leftover, server  # noqa: E402

check = Check()
fake = FakeLLM().start()   # the stand-in translator model (no request leaves this machine)


async def start(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    app["jobs_for"]("local").poll = 0.1
    return runner, app, f"http://127.0.0.1:{port}"


def form(n, label="p"):
    fd = aiohttp.FormData(default_to_multipart=True)
    fd.add_field("title", f"made-up {label}")
    fd.add_field("urls", "")
    fd.add_field("options", json.dumps({"src": "ja", "dst": "ko"}))
    for i in range(1, n + 1):
        fd.add_field("pages", page_png(label=f"{label}{i}"), filename=f"{i:03d}.png", content_type="application/octet-stream")
    return fd


async def new_project(s, base, n, label):
    async with s.post(base + "/api/projects", data=form(n, label)) as r:
        jid = (await r.json())["id"]
    for _ in range(600):
        async with s.get(f"{base}/api/projects/{jid}") as r:
            if (await r.json())["state"] == "done":
                return jid
        await asyncio.sleep(0.1)
    raise AssertionError(f"project {jid} did not finish")


async def main():
    root = tmp_root("leftover-route")
    cfg = make_cfg(root, fake.url)
    runner, app, base = await start(cfg)
    jobs = app["jobs_for"]("local")
    try:
        async with aiohttp.ClientSession() as s:
            jid = await new_project(s, base, 3, "left")
            url = f"{base}/api/projects/{jid}"

            async def detail():
                async with s.get(url) as r:
                    return await r.json()

            async def left(page):
                async with s.get(f"{url}/pages/{page}/left") as r:
                    return r.status, (await r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {})

            # ---- a page never checked: rev 0, nothing left, and the detail agrees
            st, b = await left("001")
            check(st == 200 and b == {"rev": 0, "left": []}, f"a page never checked: 200 rev 0, nothing left ({st} {b})")
            det = await detail()
            check([p.get("left") for p in det["pages"]] == [0, 0, 0], f"each page's left is 0 before any answer ({[p.get('left') for p in det['pages']]})")
            check([p.get("left_rev") for p in det["pages"]] == [0, 0, 0],
                  f"left_rev is 0 before any answer: never checked, not 'clean' ({[p.get('left_rev') for p in det['pages']]})")

            # ---- an answer on disk: the route returns it and the detail counts it
            cdir = jobs.path(jid)
            leftover.write(cdir, "002", [{"box": [10, 20, 110, 60], "text": "가자!!", "score": 0.97},
                                        {"box": [200, 30, 300, 70], "text": "쾅쾅", "score": 0.9}], 4)
            st, b = await left("002")
            check(st == 200 and b["rev"] == 4 and [e["text"] for e in b["left"]] == ["가자!!", "쾅쾅"],
                  f"a page's answer is the file on disk, its texts whole ({st} {b})")
            check(all(isinstance(v, int) for v in b["left"][0]["box"]), "boxes are whole page pixels")
            det = await detail()
            by = {p["name"]: p.get("left") for p in det["pages"]}
            check(by == {"001": 0, "002": 2, "003": 0}, f"the detail counts each page (2 on 002, 0 elsewhere) ({by})")
            revs = {p["name"]: p.get("left_rev") for p in det["pages"]}
            check(revs == {"001": 0, "002": 4, "003": 0},
                  f"and gives the revision it was measured at: 002 was written at rev 4, the other two never checked ({revs})")

            # ---- an empty answer: checked and clean, which is not the same as never checked
            leftover.write(cdir, "003", [], 1)
            st, b = await left("003")
            check(st == 200 and b == {"rev": 1, "left": []}, "a clean page: rev set, nothing left")
            det = await detail()
            check([p.get("left") for p in det["pages"]] == [0, 2, 0], "the count does not distinguish clean from never checked (it is 0 either way)")
            revs = {p["name"]: p.get("left_rev") for p in det["pages"]}
            check(revs == {"001": 0, "002": 4, "003": 1},
                  f"left_rev does: 003 is clean (checked at rev 1), 001 was never checked (0) ({revs})")

            # ---- a number a JSON file can hold but an int cannot take must not become a 500 on any route
            # that reads the answer: the page route, the project detail (its summary per page) and the script export.
            # A real project file can hold `1e400` (read back as inf) by a hand edit, a script or a crash mid-write.
            with open(os.path.join(cdir, "out", "001_left.json"), "w", encoding="utf-8") as f:
                f.write('{"rev": 1e400, "v": 3, "left": [{"box": [10, 20, 110, 60], "text": "가자!!", "score": 0.9}]}')
            st, b = await left("001")
            check(st == 200 and b.get("rev") == 0 and [e["text"] for e in b.get("left") or []] == ["가자!!"],
                  f"an infinite rev on disk answers 200 as rev 0, its whole entries served, not a 500 ({st} {b})")
            async with s.get(url) as r:
                det = await r.json()
                check(r.status == 200 and {p["name"]: p.get("left_rev") for p in det["pages"]}["001"] == 0,
                      f"… and the project detail still answers 200, the page at rev 0 ({r.status})")
            # the script export builds from Jobs.detail() - the same summary this file breaks - so it is the third
            # caller that must not 500. (It answers 400 here for its own reason: this made-up project has no lines to
            # write a script from. The point is that it is NOT a 500 with the server's-fault code.)
            async with s.get(f"{url}/download?what=script") as r:
                body = await r.json()
                check(r.status != 500 and body.get("code") != "server_error",
                      f"… and the script export does not 500 ({r.status} {str(body)[:70]})")
            # a 400-digit INTEGER in the box / score: json reads it as an int and float(huge) raises
            _big = "1" + "0" * 400
            with open(os.path.join(cdir, "out", "001_left.json"), "w", encoding="utf-8") as f:
                f.write('{"rev": 1, "v": 3, "left": [{"box": [' + _big + ', 0, 5, 5], "text": "a", "score": 1},'
                        ' {"box": [1, 2, 3, 4], "text": "b", "score": ' + _big + '}]}')
            st, b = await left("001")
            check(st == 200 and [e["text"] for e in b["left"]] == ["b"],
                  f"a box too large to convert is dropped, the rest of the answer still served ({st} {b})")
            async with s.get(url) as r:
                check(r.status == 200, f"… and the detail answers 200 with such a file ({r.status})")
            leftover.clear(cdir, "001")   # (off page 001 again: the refusal checks below start from a plain state)
            st, b = await left("001")
            revs = {p["name"]: p.get("left_rev") for p in (await detail())["pages"]}
            check(st == 200 and b == {"rev": 0, "left": []} and revs["001"] == 0 and leftover.next_rev(cdir, "001") == 2,
                  f"a cleared answer: the route and the detail say never checked; its rev still counts (next 2) ({b} {revs})")

            # ---- a page lettered a moment ago: its check is still to come (left_later.py)
            wait = os.path.join(root, "wait")
            open(wait, "w").close()
            os.environ["FAKE_LEFT_HOLD"] = wait
            leftover.put_off(cdir, "001", leftover.file_sum(os.path.join(cdir, "out", "001.png")))
            st, b = await left("001")
            check(st == 200 and b == {"rev": 0, "left": [], "pending": True}, f"its check still to come: pending ({st} {b})")
            check([p.get("left_pending") for p in (await detail())["pages"]] == [True, None, None], "…the detail's page says left_pending")
            os.remove(wait)
            for _ in range(200):
                st, b = await left("001")
                if not b.get("pending"):
                    break
                await asyncio.sleep(0.1)
            check(st == 200 and b["rev"] == 2 and len(b["left"]) == 1 and "pending" not in b, f"…and a little later the answer ({b})")
            check([p.get("left_pending") for p in (await detail())["pages"]] == [None, None, None], "…nothing pending in the detail")
            os.environ.pop("FAKE_LEFT_HOLD")
            leftover.clear(cdir, "001")

            # ---- the refusals
            st, b = await left("999")
            check(st == 404 and b.get("code") == "no_page", f"an unknown page: 404 no_page ({st} {b})")
            async with s.get(f"{base}/api/projects/no-such-project/pages/001/left") as r:
                body = await r.json()
                check(r.status == 404 and body.get("code") == "no_project", f"an unknown project: 404 no_project ({r.status} {body})")
            # a page name that is a path is refused as "no such page", never read from the disk
            st, b = await left("..%2F..%2Fjob.json")
            check(st == 404 and b.get("code") in ("no_page", "no_project"), f"a page name that is a path: 404, no file read ({st} {b})")

            # ---- 🈂 a page sent to translate again: its answer was about the picture that goes, so it is cleared at once
            # (its rev kept: the next answer counts past it)
            await asyncio.to_thread(jobs.redo, jid, "003", "translate")
            st, b = await left("003")
            check(st == 200 and b == {"rev": 0, "left": []} and leftover.next_rev(cdir, "003") == 2,
                  f"🈂 redo: the page's answer cleared (never checked), its rev 1 still counted ({st} {b})")
            for _ in range(600):
                if (await detail())["state"] == "done":
                    break
                await asyncio.sleep(0.1)
            st, b = await left("003")
            check((await detail())["state"] == "done" and b == {"rev": 0, "left": []},
                  f"…and after the run (its stand-in letterer has no check): still never checked, not the old clean ({b})")

            # ---- deleting the page takes its answer with it
            for _ in range(100):   # (a run says "done" a moment before it lets go of the project: 409 busy until then)
                async with s.post(f"{url}/pages/002/delete", json={"confirm": True}) as r:
                    st, b = r.status, await r.json()
                if st != 409 or b.get("code") != "busy":
                    break
                await asyncio.sleep(0.1)
            check(st == 200, f"page 002 deleted ({st} {b})")
            check(not os.path.exists(leftover.path(cdir, "002")), "the deleted page's answer is gone with its other files")
            det = await detail()
            check("002" not in [p["name"] for p in det["pages"]], "and it is no longer a page of the project")
    finally:
        await runner.cleanup()
    check.done()


asyncio.run(main())
