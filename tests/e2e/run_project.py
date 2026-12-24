# SPDX-License-Identifier: AGPL-3.0-only
"""End-to-end run of one project through the real app (real models, GPU): start the server, add the pages, wait until the
project is done, write a report. For measuring a translation direction on a development machine.

    python tests/e2e/run_project.py --config <config.toml> --pages <folder | files…> --src ja --dst ko [--title T]
        [--options '{"sfx": true}'] [--report out.json] [--timeout 1500] [--min-free-mb 10500] [--keep]

Before anything starts it checks that the graphics card is free enough (nvidia-smi) and, when the config has
`gpu.busy_url`, that the ComfyUI there has an empty queue; otherwise it exits with code 3 and touches nothing.
Run it under the machine's GPU lock when one is agreed (e.g. `flock -w 1800 <lock file> timeout 1800 python …`).
The server it starts is stopped at the end (also the translator model, so the graphics memory is free again).
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, REPO)
PAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".avif", ".zip", ".cbz", ".rar", ".cbr", ".7z", ".cb7", ".epub", ".pdf", ".tif", ".tiff", ".psd", ".psb")


def gpu_free_mb():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=memory.total,memory.used", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=20)
        total, used = [int(x) for x in r.stdout.strip().splitlines()[0].split(",")]
        return total - used
    except Exception:
        return None


def comfy_busy(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            q = json.load(r)
        return bool(q.get("queue_running") or q.get("queue_pending"))
    except Exception:
        return False   # not running = not busy


def get(base, path, token=""):
    req = urllib.request.Request(base + path, headers={"Authorization": "Bearer " + token} if token else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


async def post_project(base, files, title, options, token=""):
    import aiohttp
    fd = aiohttp.FormData()
    fd.add_field("urls", "")
    fd.add_field("title", title)
    fd.add_field("options", json.dumps(options))
    for f in files:
        fd.add_field("pages", open(f, "rb"), filename=os.path.basename(f))
    async with aiohttp.ClientSession(headers={"Authorization": "Bearer " + token} if token else {}) as s:
        async with s.post(base + "/api/projects", data=fd) as r:
            body = await r.json()
            if r.status != 200:
                raise RuntimeError(f"create failed ({r.status}): {body}")
            return body["id"]


def post(base, path, body=None, token=""):
    req = urllib.request.Request(base + path, json.dumps(body or {}).encode(),
                                 {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--pages", nargs="+", required=True)
    ap.add_argument("--src", default="ja")
    ap.add_argument("--dst", default="ko")
    ap.add_argument("--title", default="")
    ap.add_argument("--options", default="{}")
    ap.add_argument("--report", default="")
    ap.add_argument("--timeout", type=int, default=1500)
    ap.add_argument("--min-free-mb", type=int, default=10500)
    ap.add_argument("--keep", action="store_true", help="leave the project in the data root (default: it stays; nothing is deleted)")
    a = ap.parse_args()

    from transapp import config as config_mod
    cfg = config_mod.load(a.config)
    base = f"http://127.0.0.1:{cfg['server']['port']}"
    token = cfg["server"].get("token", "")
    files = []
    for p in a.pages:
        if os.path.isdir(p):
            files += sorted(os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(PAGE_EXT))
        elif os.path.isfile(p):
            files.append(p)
    if not files:
        print("no page files given")
        return 2
    free = gpu_free_mb()
    if free is not None and free < a.min_free_mb:
        print(f"GPU busy: {free} MB free < {a.min_free_mb} MB; nothing started")
        return 3
    if cfg["gpu"].get("busy_url") and comfy_busy(cfg["gpu"]["busy_url"]):
        print("ComfyUI has jobs in its queue; nothing started")
        return 3

    log = open(os.path.join(os.path.dirname(a.report) or ".", "e2e_server.log"), "w") if a.report else subprocess.DEVNULL
    env = {**os.environ, "TRANSAPP_CONFIG": os.path.abspath(a.config), "PYTHONUNBUFFERED": "1"}
    srv = subprocess.Popen([sys.executable, "-m", "transapp"], cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    rep = {"src": a.src, "dst": a.dst, "files": len(files), "gpu_free_mb_before": free, "events": []}
    t0 = time.time()
    code = 1
    try:
        for _ in range(120):
            if srv.poll() is not None:
                raise RuntimeError("the server stopped while starting (see e2e_server.log)")
            try:
                info = get(base, "/api/info", token)
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("the server did not answer within 60 s")
        rep["installed"] = info.get("installed")
        opts = {"src": a.src, "dst": a.dst, **json.loads(a.options)}
        jid = asyncio.run(post_project(base, files, a.title or f"e2e {a.src}-{a.dst}", opts, token))
        rep["id"] = jid
        t0 = time.time()
        last, first_page, seen_done = None, None, 0
        while True:
            if time.time() - t0 > a.timeout:
                post(base, f"/api/projects/{jid}/stop", token=token)
                raise RuntimeError(f"timeout after {a.timeout} s")
            if srv.poll() is not None:
                raise RuntimeError("the server stopped during the run (see e2e_server.log)")
            job = get(base, f"/api/projects/{jid}", token)
            done = sum(1 for p in job["pages"] if p["done"])
            if done and first_page is None:
                first_page = round(time.time() - t0, 1)
            key = (job["state"], job.get("note", ""), done)
            if key != last:
                last = key
                ev = {"t": round(time.time() - t0, 1), "state": job["state"], "note": job.get("note", ""), "done": done,
                      "progress": job.get("progress")}
                rep["events"].append(ev)
                print(json.dumps(ev, ensure_ascii=False), flush=True)
            seen_done = done
            if job["state"] in ("done", "failed", "stopped"):
                break
            time.sleep(2)
        rep.update({"state": job["state"], "error": job.get("error", ""), "seconds": round(time.time() - t0, 1),
                    "first_page_s": first_page, "timings": job.get("timings"), "options": job.get("options"),
                    "reader": job.get("reader"), "glossary": job.get("glossary"), "pages": []})
        for p in job["pages"]:
            us = p["units"]
            rep["pages"].append({"name": p["name"], "w": p["w"], "h": p["h"], "done": p["done"], "units": len(us),
                                 "translated": sum(1 for u in us if u.get("tr")), "kept": sum(1 for u in us if u.get("keep")),
                                 "overflow": sum(1 for u in us if (u.get("fit") or {}).get("overflow")),
                                 "dirs": sorted({(u.get("fit") or {}).get("dir", "") for u in us} - {""}),
                                 "lines": [{"id": u["id"], "kind": u["kind"], "src": u["src"], "tr": u["tr"], "keep": u["keep"],
                                            "fit": u.get("fit")} for u in us]})
        rep["out_dir"] = os.path.join(config_mod.user_dir(cfg), "projects", jid, "out")
        code = 0 if job["state"] == "done" and seen_done == len(job["pages"]) else 1
    except Exception as e:
        rep["failure"] = f"{type(e).__name__}: {e}"
        print("FAILED:", rep["failure"])
    finally:
        try:
            post(base, "/api/llm/stop", token=token)   # the translator model leaves the graphics card
        except Exception:
            pass
        srv.terminate()
        try:
            srv.wait(timeout=40)
        except subprocess.TimeoutExpired:
            srv.kill()
        rep["gpu_free_mb_after"] = gpu_free_mb()
        if a.report:
            with open(a.report, "w", encoding="utf-8") as f:
                json.dump(rep, f, ensure_ascii=False, indent=1)
    s = rep
    print(f"{a.src}->{a.dst}: state={s.get('state')} pages={len(s.get('pages') or [])} seconds={s.get('seconds')} "
          f"first_page={s.get('first_page_s')} units={sum(p['units'] for p in s.get('pages') or [])} "
          f"translated={sum(p['translated'] for p in s.get('pages') or [])} overflow={sum(p['overflow'] for p in s.get('pages') or [])}")
    return code


if __name__ == "__main__":
    sys.exit(main())
