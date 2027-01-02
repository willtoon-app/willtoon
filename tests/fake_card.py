# SPDX-License-Identifier: AGPL-3.0-only
"""Stand-ins for the translator-load race on a small graphics card (tests/test_gpu_side.py); no GPU, no model.

The made-up card is a folder (FAKE_CARD): every holder of graphics memory keeps a file there named after it, holding its
MiB; the card holds FAKE_CARD_MB. Every holder's start and end goes to <card>/events.jsonl (wall-clock seconds), so a
test can read who was on the card when.

  <python> tests/fake_card.py server [llama-server's arguments … --port P]
      A stand-in llama-server. Its load takes FAKE_CARD_LOAD s and needs FAKE_CARD_LOAD_MB; if the card cannot hold that
      next to the others at any moment of the load it prints llama.cpp's own cudaMalloc line and exits 1, as llama-server
      did on the 12 GB card (as measured there). Loaded, it keeps FAKE_CARD_MODEL_MB and answers
      as tests/fake_llm.FakeLLM on port P until it is stopped.
      Timing hook FAKE_CARD_WAIT_SIDE = s: the load begins only once a lettering worker is on the card (at most s
      seconds' wait): the worst order, every time, however the machine schedules the threads.

  <python> -m tests.fake_card <cmd> <project dir> [page …]   (paths.worker_module = "tests.fake_card")
      The stand-in page worker (tests/fake_worker). For typeset it holds FAKE_CARD_SIDE_MB from its start to its end,
      the first FAKE_CARD_SIDE_S seconds before lettering (the leftover check's manga-ocr + layout model,
      worker/typeset.check_left). FAKE_CARD_EMPTY=first: detect finds nothing on the project's first page (an empty page:
      it is lettered before the translator model's first load). FAKE_CARD_SAYS = "<cmd>|<text>": that command fails
      with this error text.
"""
import json
import os
import signal
import sys
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OOM_LINE = ("ggml_backend_cuda_buffer_type_alloc_buffer: allocating 1139.46 MiB on device 0: cudaMalloc failed: "
            "out of memory")


def _num(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


def event(card, who, ev, **more):
    with open(os.path.join(card, "events.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": time.time(), "who": who, "ev": ev, "pid": os.getpid(), **more}) + "\n")


def hold(card, name, mb):
    tmp = os.path.join(card, "." + name)
    with open(tmp, "w") as f:
        f.write(str(int(mb)))
    os.replace(tmp, os.path.join(card, name))


def drop(card, name):
    try:
        os.remove(os.path.join(card, name))
    except OSError:
        pass


def holders(card):
    """{holder: MiB} on the card now."""
    out = {}
    for n in os.listdir(card):
        if n.startswith(".") or n == "events.jsonl":
            continue
        try:
            with open(os.path.join(card, n)) as f:
                out[n] = int(f.read() or 0)
        except (OSError, ValueError):
            pass
    return out


def read_events(card):
    try:
        with open(os.path.join(card, "events.jsonl"), encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


# ---------------------------------------------------------------- the stand-in llama-server
def server(args):
    card = os.environ["FAKE_CARD"]
    port = int(args[args.index("--port") + 1])
    cap, need, keep = _num("FAKE_CARD_MB", 1000), _num("FAKE_CARD_LOAD_MB", 900), _num("FAKE_CARD_MODEL_MB", 700)
    me = f"llm.{os.getpid()}"
    t = time.time()
    wait_side = _num("FAKE_CARD_WAIT_SIDE", 0)
    while wait_side and time.time() - t < wait_side and not any(n.startswith("typeset.") for n in holders(card)):
        time.sleep(0.02)
    hold(card, me, need)
    event(card, "llm", "alloc")
    t0 = time.time()
    while time.time() - t0 < _num("FAKE_CARD_LOAD", 1.5):
        if sum(holders(card).values()) > cap:
            print(OOM_LINE, flush=True)
            event(card, "llm", "oom", on_card=holders(card))
            drop(card, me)
            sys.exit(1)
        time.sleep(0.02)
    hold(card, me, keep)

    def stop(*_):
        drop(card, me)
        event(card, "llm", "stop")
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    sys.path.insert(0, REPO)
    from tests.fake_llm import FakeLLM
    FakeLLM().start(port)
    event(card, "llm", "loaded")
    while True:
        time.sleep(1)


# ---------------------------------------------------------------- the stand-in page worker
def _empty_first(d, pages):
    from PIL import Image
    first = sorted(os.path.splitext(f)[0] for f in os.listdir(os.path.join(d, "src")))[0]
    if first not in pages:
        return
    lp = os.path.join(d, "layout", first + ".json")
    with open(lp, encoding="utf-8") as f:
        lay = json.load(f)
    lay.update(blocks=[], units=[], bubbles=[])
    with open(lp, "w", encoding="utf-8") as f:
        json.dump(lay, f, ensure_ascii=False)
    Image.new("I", (lay["w"], lay["h"]), 0).save(os.path.join(d, "masks", first + "_text.png"))


def worker():
    cmd, d, pages = sys.argv[1], sys.argv[2], sys.argv[3:]
    card = os.environ.get("FAKE_CARD") or ""
    fails, _, text = (os.environ.get("FAKE_CARD_SAYS") or "").partition("|")
    if fails == cmd:
        print(json.dumps({"error": text}), flush=True)
        sys.exit(1)
    me = None
    if card and cmd == "typeset":
        me = f"typeset.{os.getpid()}"
        hold(card, me, _num("FAKE_CARD_SIDE_MB", 250))
        event(card, "typeset", "start", pages=pages)
    try:
        if me:
            time.sleep(_num("FAKE_CARD_SIDE_S", 1.0))
        sys.path.insert(0, REPO)
        from tests.fake_worker.__main__ import main
        main()
        if cmd == "detect" and os.environ.get("FAKE_CARD_EMPTY") == "first":
            _empty_first(d, pages)
    finally:
        if me:
            drop(card, me)
            event(card, "typeset", "end")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "server":
        server(sys.argv[2:])
    else:
        worker()
