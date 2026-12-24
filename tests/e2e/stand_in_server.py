# SPDX-License-Identifier: AGPL-3.0-only
"""The app's server with the stand-in worker and the stand-in translator model (tests/fake_worker/, tests/fake_llm.py):
for trying the page's flows by hand or with a browser driver — uploads, wrong files, tall strips, stop / continue, edits —
without a graphics card and without any model. The "translations" are made up; the pages are real copies with boxes drawn.

    python tests/e2e/stand_in_server.py --data <empty folder> [--port 8791] [--max-pages 300] [--max-upload-mb 200]
                                        [--delay 0.4] [--project-file]

--delay = seconds the stand-in worker waits per page (so that progress, ⏳ Now and ⏹ Stop can be seen). --project-file =
projects can be saved as a .willtoon file and opened from one ([features] project_file).
--signs FILE = the second round is on (transapp/signs_later.py): the signs are planned after the pages, by the real planner with
a scripted model; it letters as many signs as the number in FILE says (0 at first), the next one waits. (A sign is asked for more
than once: its first question counts, the reviews of it are answered at once.)
Ctrl+C stops it.
STAND_IN_TOKEN in the environment = the server's access key (server.token; none by default).
"""
import argparse
import os
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, REPO)


def sign_llm(may):
    """The stand-in model that also answers the planner of the signs, for as many signs as the file `may` says."""
    from tests.art_answers import is_art, is_first, scripted
    from tests.fake_llm import FakeLLM

    def allowed():
        try:
            with open(may, encoding="utf-8") as f:
                return int(f.read().strip() or 0)
        except (OSError, ValueError):
            return 0

    class SignLLM(FakeLLM):
        answered = 0

        def reply_for(self, body):
            if not is_art(body.get("messages", [])):
                return super().reply_for(body)
            if not is_first(body["messages"]):
                return scripted(body["messages"], "good")
            t0 = time.time()
            while time.time() - t0 < 300:
                with self.lock:
                    if self.answered < allowed():
                        self.answered += 1
                        return scripted(body["messages"], "good")
                time.sleep(0.05)
            return ""

    fake = SignLLM()
    fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
    return fake


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--max-pages", type=int, default=300)
    ap.add_argument("--max-upload-mb", type=int, default=200)
    ap.add_argument("--delay", type=float, default=0.4)
    ap.add_argument("--project-file", action="store_true")
    ap.add_argument("--signs", default="")
    a = ap.parse_args()
    from tests.fake_llm import FakeLLM, make_cfg
    from transapp import server
    os.makedirs(a.data, exist_ok=True)
    if a.delay > 0:
        os.environ["FAKE_WORKER_DELAY"] = str(a.delay)
    fake = (sign_llm(a.signs) if a.signs else FakeLLM()).start()
    cfg = make_cfg(os.path.abspath(a.data), fake.url, limits={"max_pages": a.max_pages, "max_upload_mb": a.max_upload_mb},
                   server={"host": "127.0.0.1", "port": a.port, "token": os.environ.get("STAND_IN_TOKEN", "")},
                   features={"art_plan": bool(a.signs)})
    cfg["features"]["project_file"] = a.project_file
    cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")   # the shipped fonts, so the page's font previews work
    print(f"stand-in server: http://127.0.0.1:{a.port}/  (data: {os.path.abspath(a.data)}; no model, no GPU)", flush=True)
    try:
        server.run(cfg)
    finally:
        fake.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
