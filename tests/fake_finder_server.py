# SPDX-License-Identifier: AGPL-3.0-only
"""A stand-in for the text finder's llama-server (tests/test_worker_finder.py): started by finder.Server exactly like the real
one (the same command line; unknown options are ignored), 127.0.0.1 only, no model, no graphics card.

What it answers is written in the file given as --model (a JSON "scenario"), so one test project can have a fast and a stock
model that behave differently:
  {"load_seconds": 0.0,      /health says "loading" (503) this long after the start, then {"status": "ok"}
   "die_on_start": false,    exit 1 at once (a model that stops while loading)
   "log": "<path>",          one JSON line per request: {"w", "h"} of the picture sent (to count the requests) and
                             "busy" = how many requests were being answered at that moment, this one included
   "argv": "<path>",         the command line it was started with, as a JSON list
   "answers": {"<w>x<h>": A or [A, A, ...]},   by the size of the picture sent; a list is used in order (tiles of one size)
   "default": A}             for any other size (default: "[]")
  A = "the answer's text" | {"content": "...", "sleep": s} | {"status": 500} (no answer) | {"die": true} (exit on this request)

Helpers for the tests: answer(objs) makes the answer text from boxes in the PICTURE SENT's pixels (rel1000 coordinates, as the
model gives them); scenario(path, **kw) writes a scenario file. Run alone: python tests/fake_finder_server.py --model <file> --port N"""
import base64
import json
import os
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def answer(objs, size, wrap="plain"):
    """objs = [(box in the sent picture's pixels, text, kind)], size = (w, h) of the picture sent -> the model's answer text
    (bbox_2d in 0..1000). wrap: "plain" | "fenced" (```json … ```) | "think" (a <think> part first)."""
    w, h = size
    out = [{"bbox_2d": [round(b[0] * 1000 / w), round(b[1] * 1000 / h), round(b[2] * 1000 / w), round(b[3] * 1000 / h)],
            "text": t, "kind": k} for b, t, k in objs]
    s = json.dumps(out, ensure_ascii=False)
    if wrap == "fenced":
        return "```json\n" + s + "\n```"
    if wrap == "think":
        return "<think>the [boxes] are</think>" + s
    return s


def scenario(path, **kw):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(kw, f, ensure_ascii=False)
    return path


def png_size(data):
    """(w, h) of a PNG from its IHDR chunk (no picture library needed)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", data[16:24])


def arg(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


def main(argv):
    with open(arg(argv, "--model"), encoding="utf-8") as f:
        sc = json.load(f)
    if sc.get("die_on_start"):
        print("fake finder server: stopping while loading", flush=True)
        return 1
    port = int(arg(argv, "--port", "8198"))
    host = arg(argv, "--host", "127.0.0.1")
    if host != "127.0.0.1":
        print("fake finder server: 127.0.0.1 only", flush=True)
        return 2
    t_start = time.time()
    used = {}
    lock = threading.Lock()
    busy = [0]
    if sc.get("argv"):
        with open(sc["argv"], "w", encoding="utf-8") as f:
            json.dump(list(argv), f)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path != "/health":
                return self._send(404, {"error": "not found"})
            if time.time() - t_start < float(sc.get("load_seconds") or 0):
                return self._send(503, {"error": {"message": "Loading model"}})
            self._send(200, {"status": "ok"})

        def do_POST(self):
            with lock:
                busy[0] += 1
                now = busy[0]
            try:
                self._post(now)
            finally:
                with lock:
                    busy[0] -= 1

        def _post(self, now):
            if self.path != "/v1/chat/completions":
                return self._send(404, {"error": "not found"})
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            size = None
            for part in req["messages"][0]["content"]:
                if part.get("type") == "image_url":
                    size = png_size(base64.b64decode(part["image_url"]["url"].split(",", 1)[1]))
            key = f"{size[0]}x{size[1]}" if size else "?"
            if sc.get("log"):
                with lock, open(sc["log"], "a", encoding="utf-8") as lg:
                    lg.write(json.dumps({"w": size and size[0], "h": size and size[1], "port": port, "busy": now}) + "\n")
            a = (sc.get("answers") or {}).get(key, sc.get("default", "[]"))
            if isinstance(a, list):
                with lock:
                    n = used.get(key, 0)
                    used[key] = n + 1
                a = a[min(n, len(a) - 1)] if a else "[]"
            if isinstance(a, dict):
                if a.get("die"):
                    os._exit(3)
                if a.get("status"):
                    return self._send(int(a["status"]), {"error": {"message": "made-up failure"}})
                time.sleep(float(a.get("sleep") or 0))
                a = a.get("content", "")
            self._send(200, {"choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": a}}],
                             "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    srv = ThreadingHTTPServer((host, port), H)
    print(f"fake finder server on {host}:{port}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
