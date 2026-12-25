# SPDX-License-Identifier: AGPL-3.0-only
"""A page's drawing (transapp/draw.py): the store (round trip, stale, every refusal, undo, clear, an older page size), the
flattened page equal to the JavaScript core's `composite` (mcp/draw_core.mjs through node; skipped with a note when node
is missing), the routes (GET / PUT / DELETE /api/projects/{id}/draw/{page}, POST …/undo, the file kind "draw"), the
project detail's `draw`, the .cbz with flattened pages, and that a headless session neither shows nor lists draw/.
Made-up pages only. Usage: <python> tests/test_draw_store.py"""
import asyncio
import base64
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
import numpy as np  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import REPO, Check, FakeLLM, free_port, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import draw, headless, server  # noqa: E402

check = Check()
root = tmp_root("draw_")
rng = np.random.default_rng(7)


def png(arr, mode=None):
    buf = io.BytesIO()
    Image.fromarray(arr, mode).save(buf, "PNG")
    return buf.getvalue()


def png_raw(w, h, ct, rows, extra=0):
    """A hand-built 8-bit PNG: `rows` = the filtered row bytes, then `extra` zero bytes more in the same zlib stream."""
    def chunk(kind, body):
        return len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")
    ihdr = w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([8, ct, 0, 0, 0])
    z = zlib.compressobj(9)
    data = z.compress(rows) + z.compress(b"\0" * extra) + z.flush()
    return draw.PNG_MAGIC + chunk(b"IHDR", ihdr) + chunk(b"IDAT", data) + chunk(b"IEND", b"")


def layer(w, h, seed_alpha=True):
    """A random RGBA layer: a third of the pixels clear, a third opaque, a third in between."""
    a = rng.integers(0, 256, (h, w, 4), dtype=np.uint8)
    pick = rng.integers(0, 3, (h, w))
    a[..., 3] = np.where(pick == 0, 0, np.where(pick == 1, 255, a[..., 3]))
    return png(a, "RGBA")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def code_of(fn, *a, **k):
    try:
        fn(*a, **k)
    except draw.DrawError as e:
        return e.code, e.status
    return None


def frame(i, **kw):
    f = {"id": i, "panel": None, "pts": [[10, 10], [60, 10], [60, 50], [10, 50]], "width": 4, "color": "#123456"}
    f.update(kw)
    return f


# ---------------------------------------------------------------- the store
def store_tests():
    ch = os.path.join(root, "ch1")
    os.makedirs(os.path.join(ch, "out"))
    W, H = 64, 48
    out = png(rng.integers(0, 256, (H, W, 3), dtype=np.uint8), "RGB")
    with open(os.path.join(ch, "out", "001.png"), "wb") as f:
        f.write(out)
    m = draw.read(ch, "001")
    check(m["rev"] == 0 and m["parts"] == [] and m["frames"] == [] and "undo" not in m and m["size"] == [W, H]
          and m["stale_size"] is False, "read without a drawing: rev 0, nothing, the page size (undo: the server's)")
    check(draw.rev(ch, "001") == 0 and not os.path.isdir(os.path.join(ch, "draw")), "rev() 0 and no draw/ folder made")
    mul, top, fr = layer(W, H), layer(W, H), layer(W, H)
    r = draw.write(ch, "001", 0, [frame(1, color="#ABC", pts=[[10, 10], [60, 10], [60, 50], [10, 50], [10, 10]])],
                   mul, top, fr)
    check(r == {"rev": 1, "parts": ["mul", "top", "frames"]}, "write: rev 1, three parts")
    m = draw.read(ch, "001")
    f0 = m["frames"][0]
    check(m["rev"] == 1 and [m["w"], m["h"]] == [W, H] and f0["color"] == "#aabbcc"
          and len(f0["pts"]) == 4 and f0["cover"] is None and f0["cover_width"] == 6 and f0["panel"] is None,
          "read: the frames as normalised (#abc -> #aabbcc, closing corner dropped, cover_width = width + 2)")
    files = sorted(os.listdir(os.path.join(ch, "draw")))
    check(files == ["001.frames.png", "001.json", "001.mul.png", "001.top.png"], "the four files (no prev/: undo is the history's)")
    with open(draw.part_path(ch, "001", "mul"), "rb") as f:
        check(f.read() == mul, "a layer is stored as sent")
    check(draw.rev(ch, "001") == 1, "rev() of a drawn page")
    # stale
    try:
        draw.write(ch, "001", 0, [], None, None, None)
        check(False, "stale base_rev refused")
    except draw.Stale as e:
        check(e.code == "stale" and e.status == 409 and e.rev == 1, "stale base_rev refused (409, the stored rev told)")
    # refusals, nothing changes
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, layer(W + 1, H)) == ("bad_draw", 400), "wrong size: bad_draw")
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, b"GIF89a not a png") == ("bad_draw", 400), "not a PNG: bad_draw")
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, mul[:200]) == ("bad_draw", 400), "a cut PNG: bad_draw")
    jpg = io.BytesIO()
    Image.new("RGB", (W, H)).save(jpg, "JPEG")
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, jpg.getvalue()) == ("bad_draw", 400), "a JPEG: bad_draw")
    g16 = io.BytesIO()
    Image.fromarray(np.full((H, W), 40000, np.uint16)).save(g16, "PNG")
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, g16.getvalue()) == ("bad_draw", 400), "a 16-bit grey PNG: bad_draw")
    big = draw.PNG_MAGIC + b"\0" * draw.MAX_PART_BYTES
    check(code_of(draw.write, ch, "001", 1, draw.KEEP, big) == ("too_big", 413), "over 24 MB: too_big (413)")
    rgba_rows = b"".join(b"\0" + bytes(W * 4) for _ in range(H))
    exact, bomb = png_raw(W, H, 6, rgba_rows), png_raw(W, H, 6, rgba_rows, extra=64 * 1024 * 1024)
    check(code_of(draw.check_png, exact, (W, H), "mul") is None, "a hand-built PNG whose stream holds exactly its rows is accepted")
    check(len(bomb) < 100_000 and code_of(draw.write, ch, "001", 1, draw.KEEP, bomb) == ("bad_draw", 400),
          f"a layer whose image data goes on 64 MB past its rows ({len(bomb) // 1024} kB of PNG): bad_draw")
    one_past = png_raw(W, H, 6, rgba_rows, extra=1)
    check(code_of(draw.check_png, one_past, (W, H), "mul") == ("bad_draw", 400), "a stream one byte past its rows: bad_draw")
    grey = png_raw(W, H, 0, b"".join(b"\0" + bytes(W) for _ in range(H)))
    check(code_of(draw.check_png, grey, (W, H), "mul") is None
          and code_of(draw.check_png, png_raw(W, H, 0, b"".join(b"\0" + bytes(W) for _ in range(H)), extra=5000),
                      (W, H), "mul") == ("bad_draw", 400),
          "an 8-bit grey layer: its own row length (exact accepted, longer refused)")
    check(code_of(draw.check_png, mul, (W, H), "mul") is None, "a layer Pillow wrote is accepted (the stream ends at its rows)")
    check(code_of(draw.decode_b64, "A" * (draw.MAX_PART_BYTES // 3 * 4 + 400), "mul") == ("too_big", 413),
          "base64 over 24 MB refused before decoding")
    check(code_of(draw.decode_b64, "not base64!", "mul") == ("bad_draw", 400), "bad base64: bad_draw")
    check(draw.decode_b64("data:image/png;base64," + base64.b64encode(mul).decode(), "mul") == mul, "a data: address is read")
    bad_frames = {
        "two corners": [frame(1, pts=[[0, 0], [5, 5]])],
        "25 corners": [frame(1, pts=[[i, i * i % 7] for i in range(25)])],
        "three corners, two the same": [frame(1, pts=[[0, 0], [5, 5], [5, 5]])],
        "width 0": [frame(1, width=0)],
        "width 61": [frame(1, width=61)],
        "colour red": [frame(1, color="red")],
        "id used twice": [frame(1), frame(1)],
        "id -1": [frame(-1)],
        "id 1.5": [frame(1.5)],
        "id true": [frame(True)],
        "panel -2": [frame(1, panel=-2)],
        "corner text": [frame(1, pts=[[0, 0], [5, "x"], [9, 9]])],
        "corner far off": [frame(1, pts=[[0, 0], [70000, 0], [9, 9]])],
        "cover_width 121": [frame(1, cover=[[0, 0], [5, 0], [5, 5]], cover_width=121)],
        "not a list": {"id": 1},
        "201 shapes": [frame(i) for i in range(201)],
    }
    for what, fl in bad_frames.items():
        check(code_of(draw.write, ch, "001", 1, fl) == ("bad_draw", 400), f"frames refused: {what}")
    check(draw.read(ch, "001")["rev"] == 1, "after the refusals the drawing is unchanged (rev 1)")
    check(code_of(draw.write, ch, "001", "1", []) == ("bad_draw", 400), "base_rev as text: bad_draw")
    check(code_of(draw.read, ch, "../x") == ("no_page", 404) and code_of(draw.write, ch, "a/b", 0, []) == ("no_page", 404)
          and code_of(draw.read, ch, ".hidden") == ("no_page", 404), "page names with a path or a dot: no_page")
    check(code_of(draw.write, ch, "002", 0, []) == ("no_page", 404), "a page without a lettered picture: no_page (404)")
    # unchanged / removed parts; a kept copy put back (the history's copy_out / copy_in)
    snap = os.path.join(root, "ch1_snap", "s1.draw")
    draw.copy_out(ch, "001", snap)
    r = draw.write(ch, "001", 1, draw.KEEP, draw.KEEP, None)
    m = draw.read(ch, "001")
    check(r["rev"] == 2 and m["parts"] == ["mul", "frames"] and len(m["frames"]) == 1
          and not os.path.exists(draw.part_path(ch, "001", "top")), "left out = unchanged, null = removed")
    with open(draw.part_path(ch, "001", "mul"), "rb") as f:
        check(f.read() == mul, "an unchanged layer keeps its bytes")
    with open(snap + ".top.png", "rb") as f:
        check(f.read() == top, "the kept copy still has the removed layer")
    r = draw.copy_in(ch, "001", snap)
    m = draw.read(ch, "001")
    with open(draw.part_path(ch, "001", "top"), "rb") as f:
        check(r == 3 and m["parts"] == ["mul", "top", "frames"] and f.read() == top and m["frames"][0]["color"] == "#aabbcc",
              "copy_in: the kept version back under a new rev")
    check(draw.copy_in(ch, "001", None) == 4 and draw.read(ch, "001")["parts"] == [] and draw.rev(ch, "001") == 0,
          "copy_in of no copy: no drawing, rev grows")
    check(draw.copy_in(ch, "001", snap) == 5, "and back again")
    check(code_of(draw.check_rev, ch, "001", 4) == ("stale", 409) and draw.check_rev(ch, "001", 5) is None,
          "check_rev: an old rev is stale")
    r = draw.write(ch, "001", 5, [])
    check(r["rev"] == 6 and draw.read(ch, "001")["frames"] == [], "frames list replaced, layers kept")
    snap2 = os.path.join(root, "ch1_snap", "s2.draw")
    draw.copy_out(ch, "001", snap2)
    draw.write(ch, "001", 6, draw.KEEP, top)
    with open(snap2 + ".mul.png", "rb") as f:
        check(f.read() == mul, "a kept copy (a hard link where the disk allows) is not changed by a later write")
    check(code_of(draw.clear, ch, "001", 6) == ("stale", 409), "clear with an old base_rev: stale")
    r = draw.clear(ch, "001", 7)
    m = draw.read(ch, "001")
    check(r == {"rev": 8, "removed": True} and m["parts"] == [] and draw.rev(ch, "001") == 0
          and not any(os.path.exists(draw.part_path(ch, "001", p)) for p in draw.PARTS),
          "clear: the layers gone, rev grows (8), detail rev 0")
    check(draw.clear(ch, "001") == {"rev": 8, "removed": False}, "clearing nothing changes nothing")
    check(draw.copy_in(ch, "001", snap2) == 9 and draw.read(ch, "001")["parts"] == ["mul", "top", "frames"],
          "a kept copy brings the cleared drawing back")
    os.makedirs(os.path.join(ch, "draw", "prev"), exist_ok=True)
    with open(os.path.join(ch, "draw", "prev", "001.json"), "w") as f:
        f.write("{}")
    draw.clear(ch, "001")
    check(not os.path.exists(os.path.join(ch, "draw", "prev", "001.json")), "an old one-level undo copy goes at the next change")
    r = draw.write(ch, "001", 0, [frame(2)], layer(W, H))
    check(r["rev"] == 11, "base_rev 0 is taken on an emptied page (rev keeps growing)")
    check(code_of(draw.write, ch, "001", 0, []) == ("stale", 409), "base_rev 0 on a drawn page: stale")
    # an older page size
    flat_before = draw.export_page(ch, "001")
    check(flat_before is not None, "export_page flattens a drawn page")
    with open(os.path.join(ch, "out", "001.png"), "wb") as f:
        f.write(png(np.zeros((H + 2, W, 3), np.uint8), "RGB"))
    m = draw.read(ch, "001")
    check(m["stale_size"] is True and m["size"] == [W, H + 2] and [m["w"], m["h"]] == [W, H], "a new page size: stale_size")
    check(draw.export_page(ch, "001") is None, "export leaves that page unflattened")
    check(code_of(draw.write, ch, "001", 11, []) == ("bad_draw", 400), "keeping layers of the old size is refused")
    check(draw.write(ch, "001", 11, [], None)["rev"] == 12 and draw.read(ch, "001")["stale_size"] is False,
          "removing them is taken; stale_size gone")
    leftovers = [n for _b, _d, ns in os.walk(os.path.join(ch, "draw")) for n in ns if n.endswith(".tmp")]
    check(leftovers == [], "no temp files left")


# ---------------------------------------------------------------- Python = JavaScript
NODE_HELPER = """import { readFileSync, writeFileSync } from "node:fs";
const core = await import(process.argv[2]);
const [pagePath, outPath, ...layers] = process.argv.slice(3);
const L = {};
for (const a of layers) { const i = a.indexOf("="); L[a.slice(0, i)] = core.decodePNG(readFileSync(a.slice(i + 1))); }
const c = core.composite(core.decodePNG(readFileSync(pagePath)), L);
writeFileSync(outPath, Buffer.from(c.data.buffer, c.data.byteOffset, c.data.byteLength));
"""


def js_tests():
    node = shutil.which("node")
    if not node:
        print("note: node not found: the Python = JavaScript check is not run")
        return
    d = os.path.join(root, "js")
    os.makedirs(d)
    helper = os.path.join(d, "composite.mjs")
    with open(helper, "w", encoding="utf-8") as f:
        f.write(NODE_HELPER)
    core = pathlib.Path(REPO, "mcp", "draw_core.mjs").as_uri()
    cases = [(37, 23, ("mul", "top", "frames")), (64, 64, ("mul",)), (50, 31, ("top", "frames")), (19, 41, ("frames",)),
             (80, 60, ("mul", "frames"))]
    for n, (w, h, parts) in enumerate(cases):
        page = png(rng.integers(0, 256, (h, w, 3 if n % 2 else 4), dtype=np.uint8), "RGB" if n % 2 else "RGBA")
        lay = {p: layer(w, h) for p in parts}
        args = [node, helper, core, os.path.join(d, f"page{n}.png"), os.path.join(d, f"out{n}.raw")]
        with open(args[3], "wb") as f:
            f.write(page)
        for p, b in lay.items():
            path = os.path.join(d, f"{p}{n}.png")
            with open(path, "wb") as f:
                f.write(b)
            args.append(f"{p}={path}")
        res = subprocess.run(args, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            check(False, f"node composite ran ({res.stderr.strip()[-300:]})")
            continue
        with open(args[4], "rb") as f:
            js = np.frombuffer(f.read(), np.uint8).reshape(h, w, 4)[..., :3]
        py = np.asarray(Image.open(io.BytesIO(draw.flatten(page, lay.get("mul"), lay.get("top"), lay.get("frames")))))
        check(py.shape == js.shape and np.array_equal(py, js),
              f"flatten = the core's composite, {w} x {h}, layers {'+'.join(parts)}")


# ---------------------------------------------------------------- routes, detail, export, headless
async def start(cfg):
    app = server.make_app(cfg)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    app["jobs_for"]("local").poll = 0.1
    return runner, app, f"http://127.0.0.1:{port}"


async def wait_done(s, base, jid, t=40):
    for _ in range(int(t / 0.1)):
        async with s.get(f"{base}/api/projects/{jid}") as r:
            if r.status == 200 and (await r.json())["state"] == "done":
                return True
        await asyncio.sleep(0.1)
    return False


async def route_tests(cfg):
    runner, app, base = await start(cfg)
    b64 = lambda b: base64.b64encode(b).decode()   # noqa: E731
    try:
        async with aiohttp.ClientSession() as s:
            fd = aiohttp.FormData()
            fd.add_field("title", "Made-up drawing")
            fd.add_field("options", json.dumps({"src": "ja", "dst": "en"}))
            for n in ("001.png", "002.png"):
                fd.add_field("pages", page_png(300, 200, n), filename=n, content_type="application/octet-stream")
            async with s.post(base + "/api/projects", data=fd) as r:
                jid = (await r.json())["id"]
            check(await wait_done(s, base, jid), "a made-up project is done")
            chd = app["jobs_for"]("local").path(jid)
            size = draw.page_size(chd, "001")
            with open(os.path.join(chd, "out", "001.png"), "rb") as f:
                out1 = f.read()
            url = f"{base}/api/projects/{jid}/draw/001"
            async with s.get(url) as r:
                g = await r.json()
            check(r.status == 200 and g["rev"] == 0 and g["layers"] == {"mul": None, "top": None, "frames": None}
                  and g["undo"] is False and g["size"] == list(size), "GET draw without a drawing: rev 0, no layers")
            async with s.get(f"{base}/api/projects/{jid}") as r:
                det = await r.json()
            check([p.get("draw") for p in det["pages"]] == [0, 0], "detail: draw 0 on every page")
            w, h = size
            mul, top, fr = layer(w, h), layer(w, h), layer(w, h)
            body = {"base_rev": 0, "frames": [frame(1)], "mul": b64(mul), "top": "data:image/png;base64," + b64(top),
                    "frames_png": b64(fr)}
            async with s.put(url, json=body) as r:
                p = await r.json()
            check(r.status == 200 and p == {"rev": 1, "parts": ["mul", "top", "frames"]}, "PUT draw -> {rev: 1, parts}")
            async with s.get(url) as r:
                g = await r.json()
            want = f"/api/projects/{jid}/file/draw/001.mul.png?v=1"
            check(g["rev"] == 1 and g["layers"]["mul"] == want and g["undo"] is True and g["frames"][0]["id"] == 1,
                  "GET draw: layer addresses with ?v=<rev>, undo, frames")
            async with s.get(base + g["layers"]["top"]) as r:
                check(r.status == 200 and await r.read() == top, "the file route serves a layer (kind draw)")
            for bad in ("001.side.png", "009.mul.png", "..%2F..%2Fjob.json", "..%2Fout%2F001.png", ".mul.png", "001.png"):
                async with s.get(f"{base}/api/projects/{jid}/file/draw/{bad}") as r:
                    check(r.status == 404, f"file route draw: {bad} -> 404")
            async with s.put(url, json={"base_rev": 0, "frames": []}) as r:
                e = await r.json()
            check(r.status == 409 and e.get("code") == "stale" and "error" in e, "PUT with an old base_rev: 409 stale")
            async with s.put(url, json={"base_rev": 1, "mul": b64(layer(w + 1, h))}) as r:
                e = await r.json()
            check(r.status == 400 and e.get("code") == "bad_draw", "PUT a wrong size: 400 bad_draw")
            async with s.put(url, json={"base_rev": 1, "frames": [frame(1, width=99)]}) as r:
                check(r.status == 400 and (await r.json()).get("code") == "bad_draw", "PUT bad frames: 400 bad_draw")
            async with s.put(url, json={"frames": []}) as r:
                check(r.status == 400 and (await r.json()).get("code") == "bad_draw", "PUT without base_rev: 400 bad_draw")
            async with s.put(url, data=json.dumps({"base_rev": 1}), headers={"Content-Type": "text/plain"}) as r:
                check(r.status == 415 and (await r.json()).get("code") == "bad_content_type", "PUT not as JSON: 415")
            async with s.put(url, json={"base_rev": 1, "top": "A" * (draw.MAX_PART_BYTES // 3 * 4 + 400)}) as r:
                e = await r.json()
            check(r.status == 413 and e.get("code") == "too_big", "PUT a layer over 24 MB: 413 too_big")
            async with s.get(f"{base}/api/projects/{jid}/draw/009") as r:
                check(r.status == 404 and (await r.json()).get("code") == "no_page", "unknown page: 404 no_page")
            async with s.get(f"{base}/api/projects/20990101-000000_none/draw/001") as r:
                check(r.status == 404 and "error" in await r.json(), "unknown project: 404 {error}")
            async with s.get(f"{base}/api/projects/{jid}") as r:
                det = await r.json()
            check([p.get("draw") for p in det["pages"]] == [1, 0], "detail: draw = rev on the drawn page, 0 elsewhere")
            # the .cbz holds the flattened page; the stored page is untouched
            async with s.get(f"{base}/api/projects/{jid}/download") as r:
                z = zipfile.ZipFile(io.BytesIO(await r.read()))
            with open(os.path.join(chd, "out", "002.png"), "rb") as f:
                out2 = f.read()
            flat = draw.flatten(out1, mul, top, fr)
            got1 = np.asarray(Image.open(io.BytesIO(z.read("001.png"))).convert("RGB"))
            check(np.array_equal(got1, np.asarray(Image.open(io.BytesIO(flat)))), "the .cbz holds the flattened page")
            check(not np.array_equal(got1, np.asarray(Image.open(io.BytesIO(out1)).convert("RGB"))),
                  "… which differs from the lettered page")
            check(z.read("002.png") == out2, "a page without a drawing goes in as lettered")
            # the pages as pictures (.zip): the .cbz's entries, the drawn page flattened alike
            async with s.get(f"{base}/api/projects/{jid}/download?what=pages") as r:
                zp = zipfile.ZipFile(io.BytesIO(await r.read()))
            # the .cbz is a comic archive (ComicInfo.xml tells a reader the page count), the .zip is a bag of pictures:
            # the pictures themselves must be the same entries, byte for byte
            z_pics = [n for n in z.namelist() if n != "ComicInfo.xml"]
            check(zp.namelist() == z_pics and all(zp.read(n) == z.read(n) for n in z_pics)
                  and "ComicInfo.xml" in z.namelist() and "ComicInfo.xml" not in zp.namelist(),
                  f"the pages as pictures hold the .cbz's pages, the drawn one flattened ({zp.namelist()} vs {z.namelist()})")
            # as JPG: the drawing is in the drawn page (nearer to the flattened page than to the lettered one)
            async with s.get(f"{base}/api/projects/{jid}/download?what=jpg") as r:
                zj = zipfile.ZipFile(io.BytesIO(await r.read()))
            jpg1 = np.asarray(Image.open(io.BytesIO(zj.read("001.jpg"))).convert("RGB")).astype(int)
            bare = np.asarray(Image.open(io.BytesIO(out1)).convert("RGB")).astype(int)
            changed = np.abs(got1.astype(int) - bare).max(axis=2) > 60
            near, far = np.abs(jpg1 - got1)[changed].mean(), np.abs(jpg1 - bare)[changed].mean()
            check(zj.namelist() == ["001.jpg", "002.jpg"] and changed.any() and near < 15 and far > 3 * near,
                  f"the pages as JPG hold the drawing ({zj.namelist()}; off by {near:.1f}, from the page without it {far:.1f})")
            with open(os.path.join(chd, "out", "001.png"), "rb") as f:
                check(f.read() == out1, "out/001.png is never changed")
            # undo / delete
            async with s.post(url + "/undo", json={"base_rev": 0}) as r:
                check(r.status == 409 and (await r.json()).get("code") == "stale", "undo with an old base_rev: 409 stale")
            async with s.post(url + "/undo", json={}) as r:
                u = await r.json()
            check(r.status == 200 and u == {"rev": 2}, f"POST undo -> {{rev: 2}} (the empty first version): {r.status} {u}")
            async with s.post(url + "/undo", json={}) as r:
                check(r.status == 409 and (await r.json()).get("code") == "no_undo", "a second undo: 409 no_undo")
            async with s.put(url, json={"base_rev": 0, "top": b64(top)}) as r:
                check(r.status == 200 and (await r.json())["rev"] == 3, "PUT on the emptied page with base_rev 0")
            async with s.delete(url + "?base_rev=1") as r:
                check(r.status == 409 and (await r.json()).get("code") == "stale", "DELETE with an old base_rev: 409 stale")
            async with s.delete(url) as r:
                dl = await r.json()
            check(r.status == 200 and dl == {"rev": 4, "removed": True}, "DELETE -> {rev: 4, removed: true}")
            async with s.get(f"{base}/api/projects/{jid}") as r:
                det = await r.json()
            check(det["pages"][0]["draw"] == 0, "detail: draw 0 after DELETE")
            async with s.post(url + "/undo", json={}) as r:
                check(r.status == 200 and (await r.json())["rev"] == 5, "undo after DELETE brings the layer back")
            # 🈂 redo of the page: the layers stay
            async with s.post(f"{base}/api/projects/{jid}/redo", json={"page": "001", "what": "read"}) as r:
                check(r.status == 200, "redo read on the drawn page")
            check(await wait_done(s, base, jid), "… done again")
            async with s.get(url) as r:
                g = await r.json()
            check(g["rev"] == 5 and g["parts"] == ["top"] and g["stale_size"] is False, "redo leaves draw/ alone")
            # headless: no "draw" in the detail, draw/ not listed
            ses = headless.Session(cfg, user="local", log=lambda *a: None)
            try:
                hd = ses.detail(jid)
                hf = ses.files(jid)
            finally:
                ses.close()
            check(all("draw" not in p for p in hd["pages"]), "headless detail: no draw field")
            check(hf and not any(f.startswith("draw/") for f in hf), "headless files(): draw/ not listed")
            async with s.post(f"{base}/api/projects/{jid}/delete", json={}) as r:
                check(r.status == 200 and not os.path.exists(chd), "deleting the project removes draw/ with it")
    finally:
        await runner.cleanup()


def main():
    store_tests()
    js_tests()
    fake = FakeLLM().start()
    try:
        cfg = make_cfg(root, fake.url, limits={"max_pages": 300, "max_upload_mb": 200})
        asyncio.run(route_tests(cfg))
    finally:
        fake.stop()
    check.done()


if __name__ == "__main__":
    main()
