# SPDX-License-Identifier: AGPL-3.0-only
"""🙈 Hide / show a page and 🗑 delete a page for good (CONTRACT §2.1 `hidden`, §5 …/pages/{page}/hide|show|delete), with
the stand-in worker and model: a hidden page left out of the run, the translator's context, the .cbz, the cleaned pages,
the layered PSDs, the script (export and import) and edits over many pages; n_pages / n_hidden in the list; hide / show as
one step of the page's history (undo / redo); the refusals (confirm, last_page, busy, no_page, no_project); and a delete
that stays inside the project's folder: page names that are paths never reach a file, a folder or a source picture that is
a link to elsewhere is never entered, a folder swapped for a link at the worst moment does not lead out, and exactly the
page's own files go. Made-up pages only. Usage: <python> tests/test_page_actions.py"""
import asyncio
import hashlib
import io
import json
import os
import shutil
import sys
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402

from tests.fake_llm import Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import headless, server  # noqa: E402
from transapp import script as script_mod  # noqa: E402
from transapp.jobs import PageRefused  # noqa: E402

check = Check()
fake = FakeLLM().start()
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def jread(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def jwrite(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def page_files(root, n, prefix="p"):
    os.makedirs(root, exist_ok=True)
    out = []
    for i in range(1, n + 1):
        p = os.path.join(root, f"{prefix}{i:02d}.png")
        with open(p, "wb") as f:
            f.write(page_png(label=str(i)))
        out.append(p)
    return out


def listing(d):
    """Every entry under d, not following links: relative path -> sha256 of a file, "link:<target>" of a link, "dir"."""
    out = {}
    for base, dirs, files in os.walk(d):
        for name in dirs + files:
            full = os.path.join(base, name)
            rel = os.path.relpath(full, d)
            if os.path.islink(full):
                out[rel] = "link:" + os.readlink(full)
            elif os.path.isdir(full):
                out[rel] = "dir"
            else:
                with open(full, "rb") as f:
                    out[rel] = hashlib.sha256(f.read()).hexdigest()
    return out


def prompt_text(body):
    return json.dumps(body.get("messages") or [], ensure_ascii=False)


# ================================================================ core: the run, the context, the history
def core():
    root = tmp_root("pageact_core_")
    cfg = make_cfg(root, fake.url)
    files = page_files(os.path.join(root, "in"), 3)
    with headless.Session(cfg, user="u-1", log=lambda *a: None) as s:
        # a page hidden BEFORE the run: never read, translated or lettered
        jid = s.new(files, {"src": "ja", "dst": "en"}, title="made-up hidden", jid="hid-1")
        r = s.jobs.set_hidden(jid, "002", True)
        check(r["page"] == "002" and r["hidden"] is True and r["hidden_pages"] == 1 and isinstance(r["hist"], dict),
              f"set_hidden before the run: {{page, hidden, hidden_pages, hist}} ({r})")
        job = s.run(jid)
        d = s.dir(jid)
        check(job["state"] == "done", f"the run with a hidden page ends done ({job['state']})")
        check(os.path.isfile(os.path.join(d, "out", "001.png")) and os.path.isfile(os.path.join(d, "out", "003.png"))
              and not os.path.exists(os.path.join(d, "out", "002.png"))
              and not os.path.exists(os.path.join(d, "layout", "002.json")) and not os.path.exists(os.path.join(d, "trans", "002.json")),
              "the hidden page is not read, not translated, gets no out picture; the others are lettered")
        lst = next(j for j in s.jobs.list() if j["id"] == jid)
        check(lst["n_pages"] == 2 and lst["n_done"] == 2 and lst["n_hidden"] == 1, f"list: n_pages 2, n_done 2, n_hidden 1 ({lst['n_pages']}, {lst['n_done']}, {lst['n_hidden']})")
        det = s.detail(jid)
        check([p["hidden"] for p in det["pages"]] == [False, True, False] and det["hidden_pages"] == 1, "detail: hidden per page, hidden_pages 1")
        h = s.history(jid, "002")
        check([st["what"] for st in h["steps"]] == ["hide"] and h["can_undo"], f"the unlettered page's history: one hide step ({h['steps']})")
        s.undo(jid, "002")
        check(s.jobs.read(jid).get("hidden") == [] and s.detail(jid)["pages"][1]["hidden"] is False, "undo of the hide of an unlettered page: shown again")
        s.redo(jid, "002")
        check(s.jobs.read(jid).get("hidden") == ["002"], "redo: hidden again")
        s.undo(jid, "002")
        job = s.run(jid)
        check(job["state"] == "done" and os.path.isfile(os.path.join(d, "out", "002.png")), "shown again, the next run letters it")
        check(next(j for j in s.jobs.list() if j["id"] == jid)["n_hidden"] == 0, "list: n_hidden 0 after it is shown")
        # idempotent: hiding a hidden page makes no step
        s.jobs.set_hidden(jid, "003", True)
        n1 = len(s.history(jid, "003")["steps"])
        r = s.jobs.set_hidden(jid, "003", True)
        check(r["hidden"] is True and len(s.history(jid, "003")["steps"]) == n1 and s.jobs.read(jid)["hidden"] == ["003"],
              "hide of a hidden page: no new step, the mark once")
        r = s.jobs.set_hidden(jid, "003", False)
        check(r["hidden"] is False and r["hidden_pages"] == 0 and [st["what"] for st in s.history(jid, "003")["steps"]][-1] == "show",
              "show: a show step")
        try:
            s.jobs.set_hidden(jid, "003", "yes")
            check(False, "hidden must be a bool")
        except ValueError as e:
            check(not isinstance(e, PageRefused), "hidden must be a bool")

        # 🈂 the translator's context: a hidden page is no context for the next one
        lay = os.path.join(d, "layout", "002.json")
        L = jread(lay)
        for u in L["units"]:
            if u.get("src"):
                u["src"] = "HIDDENMARK " + u["src"]
        jwrite(lay, L)
        n = len(fake.requests)
        s.redo(jid, "003", "translate")
        ctl = "".join(prompt_text(b) for b in fake.requests[n:])
        check("HIDDENMARK" in ctl, "control: page 002 shown, its lines are the context of page 003")
        s.jobs.set_hidden(jid, "002", True)
        n = len(fake.requests)
        s.redo(jid, "003", "translate")
        got = "".join(prompt_text(b) for b in fake.requests[n:])
        check(n < len(fake.requests) and "HIDDENMARK" not in got, "page 002 hidden: its lines are no context of page 003")


# ================================================================ server: routes, exports, script, edits, history, delete
async def start(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    app["jobs_for"]("local").poll = 0.1
    return runner, app, f"http://127.0.0.1:{port}"


async def raw(base, method, path, body=b"", ctype="application/json"):
    """A request written byte for byte (a client library would clean the path) -> (status, body text)."""
    host = base.split("//", 1)[1]
    hp = host.rsplit(":", 1)
    r, w = await asyncio.open_connection(hp[0], int(hp[1]))
    head = f"{method} {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    w.write(head.encode() + body)
    await w.drain()
    data = await r.read()
    w.close()
    head, _, text = data.decode("utf-8", "replace").partition("\r\n\r\n")
    return int(head.split("\r\n")[0].split()[1]), text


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


async def zip_names(s, url):
    async with s.get(url) as r:
        if r.status != 200:
            return r.status, []
        return 200, zipfile.ZipFile(io.BytesIO(await r.read())).namelist()


async def routes(s, base, app, jid):
    jobs = app["jobs_for"]("local")
    url = f"{base}/api/projects/{jid}"

    async def detail():
        async with s.get(url) as r:
            return await r.json()

    async def post(path, body=None, headers=None):
        async with s.post(url + path, json=body if body is not None else {}, headers=headers) as r:
            return r.status, await r.json()

    det = await detail()
    check([p["name"] for p in det["pages"]] == ["001", "002", "003", "004"], f"the project's four pages ({[p['name'] for p in det['pages']]})")
    async with s.get(f"{url}/download?what=script&format=csv") as r:
        script_before = script_mod.read(await r.read(), "csv")
    check(any(row["page"] == "002" for row in script_before), "the script before the hide has page 002's rows")

    st, b = await post("/pages/002/hide", headers={"X-Willtoon-Who": "agent"})
    check(st == 200 and b.get("page") == "002" and b.get("hidden") is True and b.get("hidden_pages") == 1
          and isinstance(b.get("hist"), dict) and b["hist"].get("undo") is True, f"POST …/pages/002/hide: 200 {{page, hidden, hidden_pages, hist}} ({st} {b})")
    async with s.get(f"{url}/history/002") as r:
        steps = (await r.json())["steps"]
    check([x["what"] for x in steps][-1] == "hide" and steps[-1]["who"] == "agent", f"the hide step, who from the header ({steps[-1]})")
    n_steps = len(steps)
    st, b = await post("/pages/002/hide")
    async with s.get(f"{url}/history/002") as r:
        n2 = len((await r.json())["steps"])
    check(st == 200 and b["hidden"] is True and n2 == n_steps, "hide again: 200, no new step")
    det = await detail()
    check([p["hidden"] for p in det["pages"]] == [False, True, False, False] and det["hidden_pages"] == 1, "detail: hidden flags, hidden_pages")
    async with s.get(base + "/api/projects") as r:
        mine = next(j for j in (await r.json())["jobs"] if j["id"] == jid)
    check(mine["n_pages"] == 3 and mine["n_done"] == 3 and mine["n_hidden"] == 1, f"list: n_pages 3, n_done 3, n_hidden 1 ({mine})")

    # every export leaves the hidden page out
    st, names = await zip_names(s, f"{url}/download")
    check(st == 200 and "ComicInfo.xml" in names, f"the .cbz carries the comic reader's metadata ({names})")
    names = [n for n in names if n != "ComicInfo.xml"]   # ComicInfo.xml is the reader's metadata, not a page
    check(st == 200 and len(names) == 3 and not any("002" in x for x in names), f"the .cbz lacks page 002 ({names})")
    cbz_names = names
    st, names = await zip_names(s, f"{url}/download?what=pages")
    check(st == 200 and names == cbz_names, f"the pages as pictures (.zip) lack page 002, as the .cbz ({names})")
    st, names = await zip_names(s, f"{url}/download?what=jpg")
    check(st == 200 and names == [n[:-4] + ".jpg" for n in cbz_names], f"the pages as JPG lack page 002 ({names})")
    st, names = await zip_names(s, f"{url}/download?what=clean")
    check(st == 200 and names and not any("002" in x for x in names), f"the cleaned pages lack page 002 ({names})")
    st, names = await zip_names(s, f"{url}/download?what=psd")
    check(st == 200 and names and not any("002" in x for x in names), f"the layered PSDs lack page 002 ({names})")
    async with s.get(f"{url}/download?what=psd&page=002") as r:
        check(r.status == 404, f"the layered PSD of the hidden page alone: 404 ({r.status})")
    async with s.get(f"{url}/download?what=psd&page=001") as r:
        check(r.status == 200, "the layered PSD of a shown page: 200")
    async with s.get(f"{url}/download?what=script&format=csv") as r:
        rows = script_mod.read(await r.read(), "csv")
    check(rows and not any(row["page"] == "002" for row in rows), "the script has no row of page 002")

    # the script from before the hide, page 002's lines changed: those rows are skipped, nothing written
    tr2 = os.path.join(jobs.path(jid), "trans", "002.json")
    with open(tr2, "rb") as f:
        tr2_before = f.read()
    for row in script_before:
        row.update(font="", size="", direction="")
        if row["page"] == "002":
            row["translation"] = "changed while hidden"
    blob, _ = script_mod.build(script_before, "csv")
    sf = aiohttp.FormData()
    sf.add_field("script", blob, filename="script.csv", content_type="text/csv")
    async with s.post(f"{url}/script?format=csv", data=sf) as r:
        b = await r.json()
    sk = [x for x in b.get("skipped") or [] if x.get("page") == "002"]
    with open(tr2, "rb") as f:
        tr2_after = f.read()
    check(r.status == 200 and b.get("lines") == 0 and sk and all(x["why"] == "the page is hidden" for x in sk) and tr2_after == tr2_before,
          f"script import: page 002's rows skipped as 'the page is hidden', nothing written ({r.status} {b})")

    # an edit over many pages leaves the hidden page as it is
    st, b = await post("/edits", {"what": "replace", "pages": [{"page": "002", "units": [{"id": 1, "tr": "hidden edit"}]},
                                                              {"page": "003", "units": [{"id": 1, "tr": "shown edit"}]}]})
    with open(tr2, "rb") as f:
        tr2_after = f.read()
    check(st == 200 and b.get("skipped") == [{"page": "002", "line": 1, "why": "page_hidden"}] and [p["page"] for p in b["pages"]] == ["003"]
          and tr2_after == tr2_before, f"POST edits: page 002 skipped page_hidden, page 003 changed ({st} {b})")

    # ↶ ↷ the hide is one step of the page's history
    async with s.post(f"{url}/history/002/undo", json={}) as r:
        check(r.status == 200, f"undo of the hide: 200 ({r.status})")
    det = await detail()
    check(det["pages"][1]["hidden"] is False and det["hidden_pages"] == 0, "undo of the hide: shown again")
    async with s.post(f"{url}/history/002/redo", json={}) as r:
        check(r.status == 200, f"redo of the hide: 200 ({r.status})")
    det = await detail()
    check(det["pages"][1]["hidden"] is True, "redo: hidden again")
    st, b = await post("/pages/002/show")
    check(st == 200 and b["hidden"] is False and b["hidden_pages"] == 0, f"POST …/show: shown ({st} {b})")
    st, names = await zip_names(s, f"{url}/download")
    pics = [n for n in names if n != "ComicInfo.xml"]   # ComicInfo.xml is the reader's metadata, not a page
    check(len(pics) == 4 and any("002" in x for x in pics), f"shown again: page 002 is back in the .cbz ({names})")

    # refusals
    st, b = await post("/pages/002/frobnicate")
    check(st == 404, f"an unknown page action: 404 ({st})")
    st, b = await post("/pages/nope/hide")
    check(st == 404 and b.get("code") == "no_page", f"an unknown page: 404 no_page ({st} {b})")
    async with s.post(f"{base}/api/projects/20990101-000000_none/pages/001/hide", json={}) as r:
        b = await r.json()
        check(r.status == 404 and b.get("code") == "no_project", f"an unknown project: 404 no_project ({r.status} {b})")
    async with s.post(f"{base}/api/projects/20990101-000000_none/pages/001/delete", json={"confirm": True}) as r:
        b = await r.json()
        check(r.status == 404 and b.get("code") == "no_project", f"delete in an unknown project: 404 no_project ({r.status} {b})")
    for body in ({}, {"confirm": False}, {"confirm": "true"}, {"confirm": 1}):
        st, b = await post("/pages/004/delete", body)
        check(st == 400 and b.get("code") == "confirm", f"delete without confirm true {body}: 400 confirm ({st} {b})")
    check(os.path.isfile(os.path.join(jobs.path(jid), "src", "004.png")), "… and page 004 is still there")
    # busy: the project's run has it, or a request works on one of its pages
    for what in ("current", "page_work"):
        if what == "current":
            jobs.current = jid
        else:
            jobs.page_work.add(jid)
        try:
            before = jread(os.path.join(jobs.path(jid), "job.json"))
            st1, b1 = await post("/pages/003/hide")
            st2, b2 = await post("/pages/004/delete", {"confirm": True})
            after = jread(os.path.join(jobs.path(jid), "job.json"))
            check(st1 == 409 and b1.get("code") == "busy" and st2 == 409 and b2.get("code") == "busy"
                  and os.path.isfile(os.path.join(jobs.path(jid), "src", "004.png")) and after.get("hidden") == before.get("hidden"),
                  f"busy ({what}): hide and delete 409 busy, nothing changed ({st1} {b1} {st2} {b2})")
        finally:
            jobs.current = None
            jobs.page_work.discard(jid)

    # 🗑 page names that are paths never reach a file
    have = listing(jobs.path(jid))
    for path in (f"/api/projects/{jid}/pages/..%2F001/delete", f"/api/projects/{jid}/pages/../001/delete",
                 f"/api/projects/{jid}/pages/a%2Fb/delete", f"/api/projects/{jid}/pages/001%00/delete",
                 f"/api/projects/{jid}/pages/%2E%2E/delete", f"/api/projects/{jid}/pages/.%2F001/delete",
                 f"/api/projects/{jid}/pages/%2Fetc%2Fpasswd/delete", f"/api/projects/{jid}/pages/nope/delete",
                 f"/api/projects/{jid}/pages/001%5C..%5C002/delete"):
        st, text = await raw(base, "POST", path, b'{"confirm": true}')
        check(st in (400, 404, 405), f"delete {path.rsplit('/pages/', 1)[-1]}: refused ({st} {text[:80]})")
    check(listing(jobs.path(jid)) == have, "no file of the project changed")
    for bad in ("../001", "/etc/passwd", "", ".", "..", "001/..", "001\x00", "001\\..", os.path.join(jobs.path(jid), "src", "001"), None, 1):
        for call in (lambda p: jobs.delete_page(jid, p), lambda p: jobs.set_hidden(jid, p, True)):
            try:
                call(bad)
                check(False, f"core page {bad!r} refused")
            except PageRefused as e:
                if e.code != "no_page" or e.status != 404:
                    check(False, f"core page {bad!r}: no_page 404 ({e.code} {e.status})")
    check(listing(jobs.path(jid)) == have, "core: page names that are paths refused as no_page, nothing changed")
    return jobs


async def delete_exact(s, base, jobs, jid, outside):
    """Delete page 004: exactly its own files go; a file that is a link loses the link only, a folder that is a link is
    not entered, a link inside its history folder is removed as a link."""
    d = jobs.path(jid)
    url = f"{base}/api/projects/{jid}"
    async with s.post(f"{url}/pages/004/hide", json={}) as r:
        check(r.status == 200, "page 004 hidden first")
    job = jread(os.path.join(d, "job.json"))
    job["redo"] = (job.get("redo") or []) + [{"page": "004", "what": "translate"}, {"page": "001", "what": "translate"}]
    jwrite(os.path.join(d, "job.json"), job)
    had_looks = isinstance(job.get("looks"), dict) and job["looks"].get("n") == 4
    # outside the project: a file a link points at, a folder a link points at (with a file named like the page's)
    os.makedirs(os.path.join(outside, "prevdir"), exist_ok=True)
    for rel in ("target_fit.json", "prevdir/004.json", "prevdir/004.top.png", "keep.txt"):
        with open(os.path.join(outside, rel), "w") as f:
            f.write("outside, keep me")
    fit = os.path.join(d, "out", "004_fit.json")
    if os.path.lexists(fit):
        os.remove(fit)
    os.symlink(os.path.join(outside, "target_fit.json"), fit)
    os.makedirs(os.path.join(d, "draw"), exist_ok=True)
    if os.path.lexists(os.path.join(d, "draw", "prev")):
        shutil.rmtree(os.path.join(d, "draw", "prev"))
    os.symlink(os.path.join(outside, "prevdir"), os.path.join(d, "draw", "prev"))
    with open(os.path.join(d, "out", "004.png.tmp"), "w") as f:
        f.write("a leftover")
    hd = os.path.join(d, "hist", "004")
    check(os.path.isdir(hd) and not os.path.islink(hd), "page 004 has a history folder (its hide step)")
    os.symlink(os.path.join(outside, "keep.txt"), os.path.join(hd, "evil"))
    # another page's file whose name starts like this one's must stay
    before = listing(d)
    async with s.post(f"{url}/pages/004/delete", json={"confirm": True}) as r:
        b = await r.json()
    check(r.status == 200 and b == {"page": "004", "deleted": True, "pages": 3}, f"delete 004: 200 {{page, deleted, pages}} ({r.status} {b})")
    after = listing(d)
    gone = set(before) - set(after)
    made = set(after) - set(before)
    own = {k for k in before if os.path.basename(k).startswith("004") or k == "hist/004" or k.startswith("hist/004/")}
    check(gone == own and not made, f"exactly page 004's files went ({sorted(gone ^ own)}; new {sorted(made)})")
    check(all(before[k] == after[k] for k in after if k != "job.json"), "every other file is byte for byte as it was")
    check(all(os.path.isfile(os.path.join(outside, rel)) for rel in ("target_fit.json", "prevdir/004.json", "prevdir/004.top.png", "keep.txt"))
          and os.path.islink(os.path.join(d, "draw", "prev")),
          "outside the project nothing went: the linked file, the linked folder's files, the link target in the history folder")
    job = jread(os.path.join(d, "job.json"))
    check("004" not in (job.get("hidden") or []) and not any(x.get("page") == "004" for x in job.get("redo") or [])
          and any(x.get("page") == "001" for x in job.get("redo") or []), "job.json forgets 004 (hidden, redo); other redo entries stay")
    if had_looks:
        check(job.get("looks", {}).get("n") == 3, f"the comic check's record renumbered to 3 pages ({job.get('looks', {}).get('n')})")
    async with s.get(url) as r:
        det = await r.json()
    check([p["name"] for p in det["pages"]] == ["001", "002", "003"] and det["hidden_pages"] == 0, "detail: three pages, none hidden")
    st, names = await zip_names(s, f"{url}/download")
    pics = [n for n in names if n != "ComicInfo.xml"]   # ComicInfo.xml is the reader's metadata, not a page
    check(len(pics) == 3, f"the .cbz has the three pages ({names})")


async def delete_links(s, base, jobs, outside):
    """A src/ folder that is a link: refused before anything is removed. A source picture that is a link: the link goes,
    its target stays. The last page: refused."""
    jid = await new_project(s, base, 2, "srcdir")
    d = jobs.path(jid)
    real = os.path.join(outside, "src_" + jid)
    shutil.move(os.path.join(d, "src"), real)
    os.symlink(real, os.path.join(d, "src"))
    before = listing(d)
    async with s.post(f"{base}/api/projects/{jid}/pages/001/delete", json={"confirm": True}) as r:
        b = await r.json()
    check(r.status == 400 and b.get("code") == "outside", f"src/ a link out of the project: 400 outside ({r.status} {b})")
    check(listing(d) == before and os.path.isfile(os.path.join(real, "001.png")), "… nothing removed, inside or outside")

    jid = await new_project(s, base, 2, "srcfile")
    d = jobs.path(jid)
    pic = os.path.join(outside, "pic_" + jid + ".png")
    shutil.move(os.path.join(d, "src", "001.png"), pic)
    os.symlink(pic, os.path.join(d, "src", "001.png"))
    async with s.post(f"{base}/api/projects/{jid}/pages/001/delete", json={"confirm": True}) as r:
        b = await r.json()
    check(r.status == 200 and b.get("pages") == 1 and not os.path.lexists(os.path.join(d, "src", "001.png")) and os.path.isfile(pic),
          f"a source picture that is a link: the link went, the picture it pointed at stays ({r.status} {b})")
    async with s.post(f"{base}/api/projects/{jid}/pages/002/delete", json={"confirm": True}) as r:
        b = await r.json()
    check(r.status == 400 and b.get("code") == "last_page" and "delete the project instead" in b.get("error", "")
          and os.path.isfile(os.path.join(d, "src", "002.png")), f"the last page: 400 last_page, kept ({r.status} {b})")

    # a FOLDER where one of the page's files belongs (a sync client's conflict copy "001.json/", a half-restored backup):
    # the delete finishes — the folder goes with the page, a link inside it goes as a link, what it points at stays
    jid = await new_project(s, base, 2, "dirfile")
    d = jobs.path(jid)
    lay = os.path.join(d, "layout", "001.json")
    if os.path.lexists(lay):
        os.remove(lay)
    os.makedirs(lay)
    keep = os.path.join(outside, "keep_" + jid + ".txt")
    with open(keep, "w", encoding="utf-8") as f:
        f.write("x")
    os.symlink(keep, os.path.join(lay, "evil"))
    async with s.post(f"{base}/api/projects/{jid}/pages/001/delete", json={"confirm": True}) as r:
        b = await r.json()
    check(r.status == 200 and b.get("pages") == 1 and not os.path.lexists(lay)
          and not os.path.lexists(os.path.join(d, "src", "001.png")) and os.path.isfile(keep),
          f"a folder in the place of layout/001.json: the delete finishes, the folder goes, the link's target stays ({r.status} {b})")


async def delete_race(s, base, jobs, outside):
    """The project's out/ folder is swapped for a link to elsewhere at the worst moment for the delete: right after the
    folder was resolved (a check by path), right before it is entered (a folder handle). Nothing outside may go."""
    jid = await new_project(s, base, 2, "race")
    d = jobs.path(jid)
    out_dir = jobs.path(jid, "out")
    target = os.path.join(outside, "swap_" + jid)
    os.makedirs(target)
    for name in ("001.png", "001_fit.json"):
        shutil.copy(os.path.join(out_dir, name), os.path.join(target, name))
    swapped = []

    def swap():
        if not swapped:
            swapped.append(1)
            os.rename(out_dir, out_dir + "_was")
            os.symlink(target, out_dir)

    real_realpath, real_open = os.path.realpath, os.open

    def realpath(path, *a, **k):
        r = real_realpath(path, *a, **k)
        if path == out_dir:
            swap()
        return r

    def opener(path, flags, mode=0o777, *, dir_fd=None):
        if path == "out" and dir_fd is not None:
            swap()
        return real_open(path, flags, mode, dir_fd=dir_fd)

    os.path.realpath, os.open = realpath, opener
    try:
        r = jobs.delete_page(jid, "001")
    finally:
        os.path.realpath, os.open = real_realpath, real_open
    check(swapped and r.get("deleted") is True, "the folder was swapped during the delete")
    check(os.path.isfile(os.path.join(target, "001.png")) and os.path.isfile(os.path.join(target, "001_fit.json")),
          "out/ swapped for a link mid-delete: the files it points at stay")
    check(not os.path.lexists(os.path.join(d, "src", "001.png")), "the page itself is gone")


async def main_server():
    root = tmp_root("pageact_srv_")
    outside = os.path.join(root, "outside")
    os.makedirs(outside)
    cfg = make_cfg(root, fake.url)
    runner, app, base = await start(cfg)
    try:
        async with aiohttp.ClientSession() as s:
            jid = await new_project(s, base, 4, "main")
            jobs = await routes(s, base, app, jid)
            await delete_exact(s, base, jobs, jid, outside)
            await delete_links(s, base, jobs, outside)
            await delete_race(s, base, jobs, outside)
    finally:
        await runner.cleanup()


core()
asyncio.run(main_server())
fake.stop()
check.done()
