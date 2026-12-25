# SPDX-License-Identifier: AGPL-3.0-only
"""Stand-in page worker for the tests (no model, no GPU): `python -m tests.fake_worker <detect|inpaint|typeset> <dir> [page …]`.
Writes plausible layout / masks / clean / out files and prints the JSON lines of CONTRACT §4.
Environment: FAKE_WORKER_DELAY = seconds per page (to test ⏹ Stop); FAKE_WORKER_HOLD = a file: while it exists, every
page waits (at most 120 s), so a test keeps a project running for as long as it needs, however busy the machine is;
FAKE_WORKER_FAIL = a command that fails; FAKE_WORKER_FAIL_PAGE = "<command>:<page>": the process fails at that page;
FAKE_WORKER_FAIL_ONCE = "<command>:<page>": the same, the first time only (a fault of several processes side by side);
FAKE_WORKER_DOUBT = block ids ("2,3") whose reading is marked doubtful (the translator model reads them again);
FAKE_WORKER_MORE = pages ("002,005") on which detect finds one text box more than on the others (a page named twice: two);
FAKE_WORKER_NONE = pages on which detect finds no text at all;
FAKE_WORKER_LANG = a JSON file {"<page>": "own" | "off" | "killed" | [[script, text], …]}: what detect says of that page's
balloons when the app asks (TRANSAPP_LANG_LOOK; worker/lang_look.py; killed = the process is gone, as by the memory's guard);
the pages asked for: one line a look in <project>/fake_look.log;
FAKE_WORKER_GROUND = "2=art,3=plain": the 🖼 ground mark (worker/ground.py) a unit off a balloon gets from detect;
FAKE_WORKER_BROKEN = "typeset:<page>[:cut|zero|size]": that page's lettered picture comes out cut (the default), empty or
of another size, and the real letterer's check (transapp.worker.common.save_picture check_size) refuses it: the page fails.
FAKE_LEFT = 1: typeset leaves the leftover check's answer as the real one does: with TRANSAPP_LEFT_LATER the note that it is
still to come (leftover.put_off), else the answer. `left <dir> <page …>` (worker/typeset.look_later) says one piece a page,
its text the picture's sum; FAKE_LEFT_HOLD = a file: while it exists, every page waits (at most 120 s); FAKE_LEFT_DIE = 1: the
process fails; FAKE_LEFT_BLIND = 1: it cannot look (left: null, as the real one says when the page's picture is gone). Its start and each page said are logged as {"cmd": "left+",
"at": "start" | "said", "page", "pid"}.
Every call is appended to <dir>/fake_worker.log as one JSON line {cmd, pages, models} (the tests read it).
`box <dir> <page>` (worker/boxes.py: an added text box's letters): the request on stdin, the answer on stdout; the letters are
the pixels under half grey in the box, taken off as white. FAKE_BOX_MAYBE = 1: they are letters only with words for the box. FAKE_BOX_NONE = 1:
it finds none (gone: they were taken there already). FAKE_BOX_NEAR = 1: it finds them only when it may look beside the box ("near").
Without letters the answer says "gone" where the page as it came has some and the erased page has not. Its question's "card" is logged.
FAKE_BOX_HOLD = a file: while it exists, it waits (at most 120 s).
`finder_ahead <dir> <page …>` (worker/finder.ahead: the finder's fast pass alone, beside the reading): each page's
answer is kept in finder/<page>.ahead.json and said ({"kept": page}); nothing else is written. FAKE_AHEAD_DELAY =
seconds per page; FAKE_AHEAD_HOLD = a file: while it exists, every page waits (at most 120 s); FAKE_AHEAD_SKIP =
"<page>": no answer for that page; FAKE_AHEAD_DIE = "<page>": the process ends at that page (code 3);
FAKE_AHEAD_FAIL = 1: it ends at once (code 1); FAKE_AHEAD_DEAF = 1: it does not end when told (SIGTERM ignored: only
a kill ends it). Its start and end are logged as {"cmd": "finder_ahead+", "at": "start" |
"end", "laid": the pages that had a layout at that moment, "pid"}. The finder stage's record (finder/<page>.json) says
"ahead": was the page's kept answer there (it is removed with the page, as the real stage does)."""
import base64
import io
import json
import os
import sys
import time

from PIL import Image, ImageDraw

TEXT = {"ja": "テスト{n}", "ko": "테스트 {n}", "en": "TEST {n}"}


def write(path, what):
    """A picture or a JSON object, whole or not at all, as the real worker writes them (a process may be ended here)."""
    if isinstance(what, Image.Image):
        what.save(path + ".tmp", "PNG")
    else:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(what, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def out(**ev):
    print(json.dumps(ev, ensure_ascii=False), flush=True)


def fake_box(d, page, req):
    with open(os.path.join(d, "fake_worker.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"cmd": "box+", "card": req.get("card"), "sees": os.environ.get("CUDA_VISIBLE_DEVICES")}) + "\n")
    hold, t = os.environ.get("FAKE_BOX_HOLD") or "", time.time()
    while hold and os.path.exists(hold) and time.time() - t < 120:
        time.sleep(0.02)

    def png(im):
        f = io.BytesIO()
        im.save(f, "PNG")
        return base64.b64encode(f.getvalue()).decode("ascii")
    x0, y0, x1, y1 = [int(v) for v in req["box"]]
    clean = os.path.join(d, "clean", page + ".png")
    with Image.open(clean if os.path.isfile(clean) else src_file(d, page)) as im:
        part = im.convert("RGB").crop((x0, y0, x1, y1))
    mask = part.convert("L").point(lambda v: 255 if v < 128 else 0)
    at = mask.getbbox()
    none = {"letters": False, "lines": 0, "report": {"ink": None, "blobs": None, "none": True}}
    if at is None or os.environ.get("FAKE_BOX_NONE") or os.environ.get("FAKE_BOX_NEAR") and not (req.get("near") and req.get("src")):
        with Image.open(src_file(d, page)) as im:
            was = im.convert("L").crop((x0, y0, x1, y1)).point(lambda v: 255 if v < 128 else 0).getbbox()
        out(box={**none, "gone": True} if at is None and was or os.environ.get("FAKE_BOX_NONE") == "gone" else none)
        return
    ans = {"letters": True, "lines": 1, "at": [x0, y0], "mask": png(mask), "bubble": None,
           "bbox": [x0 + at[0], y0 + at[1], x0 + at[2], y0 + at[3]]}
    if req.get("erase", True) and os.path.isfile(clean):
        part.paste((255, 255, 255), mask=mask)
        ans.update(patch=png(part), report={"ink": 0, "blobs": 0, "same": 0.0, "left": 0.0})
    out(box={**none, "maybe": True, "words": ans} if os.environ.get("FAKE_BOX_MAYBE") and not req.get("src") else ans)


def src_file(d, page):
    for f in os.listdir(os.path.join(d, "src")):
        if os.path.splitext(f)[0] == page:
            return os.path.join(d, "src", f)
    raise FileNotFoundError(page)


def layout(page, w, h, src, ocr):
    pending = ocr == "vlm"
    t = (lambda n: "") if pending else (lambda n: TEXT[src].format(n=n))
    bw, bh = w // 4, h // 6
    boxes = [[40, 40, 40 + bw, 40 + bh], [40, 60 + bh, 40 + bw, 60 + 2 * bh], [w - 40 - bw, 40, w - 40, 40 + bh],
             [w // 2 - bw // 2, h - 40 - bh, w // 2 + bw // 2, h - 40]]
    blocks = [{"id": 1, "kind": "text", "bbox": boxes[0], "score": 0.9, "bubble": 0, "vertical": src == "ja", "src": t(1)},
              {"id": 2, "kind": "text", "bbox": boxes[1], "score": 0.9, "bubble": 0, "vertical": src == "ja", "src": t(2)},
              {"id": 3, "kind": "text", "bbox": boxes[2], "score": 0.8, "bubble": None, "vertical": False, "src": t(3)},
              {"id": 4, "kind": "sfx", "bbox": boxes[3], "score": 0.7, "bubble": None, "vertical": False, "src": t(4)}]
    for i in [int(x) for x in (os.environ.get("FAKE_WORKER_DOUBT") or "").split(",") if x.strip()]:
        if not pending:
            blocks[i - 1]["doubt"] = True   # a reading the real worker would mark as doubtful
    join = "" if src == "ja" else " "
    units = [{"id": 1, "blocks": [1, 2], "bubble": 0, "kind": "text", "bbox": [40, 40, 40 + bw, 60 + 2 * bh],
              "src": "" if pending else join.join([t(1), t(2)]), "vertical": src == "ja", "low": False},
             {"id": 2, "blocks": [3], "bubble": None, "kind": "text", "bbox": boxes[2], "src": t(3), "vertical": False,
              "low": False},
             {"id": 3, "blocks": [4], "bubble": None, "kind": "sfx", "bbox": boxes[3], "src": t(4), "vertical": False,
              "low": False}]
    for part in (os.environ.get("FAKE_WORKER_GROUND") or "").split(","):   # 🖼 "2=art": the ground the real worker's
        k, _, g = part.partition("=")                                       # worker/ground.py would mark on a unit
        for u in units:
            if k.strip() == str(u["id"]) and u["bubble"] is None and g.strip() in ("plain", "art"):
                u["ground"] = g.strip()
    return {"page": page, "w": w, "h": h, "src": src, "ocr": ocr or "fake-ocr", "ocr_pending": pending,
            "panels": [[0, 0, w, h]], "bubbles": [{"bbox": [30, 30, 50 + bw, 70 + 2 * bh], "score": 0.9}],
            "blocks": blocks, "units": units}


def left_piece(pic):
    return [{"box": [10, 10, 60, 40], "text": pic[:12], "score": 0.9, "kind": "text"}]


def left_after(d, page):
    from transapp import leftover

    pic = leftover.file_sum(os.path.join(d, "out", page + ".png"))
    if os.environ.get("TRANSAPP_LEFT_LATER") == "1":
        leftover.put_off(d, page, pic)
    else:
        leftover.write(d, page, left_piece(pic), leftover.next_rev(d, page))


def left(d, pages):
    from transapp import leftover

    def log(**ev):
        with open(os.path.join(d, "fake_worker.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"cmd": "left+", "pid": os.getpid(), **ev}) + "\n")

    log(at="start")
    hold = os.environ.get("FAKE_LEFT_HOLD") or ""
    for p in pages:
        pic, t0 = leftover.file_sum(os.path.join(d, "out", p + ".png")), time.time()
        while hold and os.path.exists(hold) and time.time() - t0 < 120:
            time.sleep(0.02)
        if os.environ.get("FAKE_LEFT_DIE") == "1":
            sys.exit(1)
        log(at="said", page=p)
        out(looked=p, pic=pic, left=None if not pic or os.environ.get("FAKE_LEFT_BLIND") == "1" else left_piece(pic))


def main():
    cmd, d, pages = sys.argv[1], sys.argv[2], sys.argv[3:]
    with open(os.path.join(d, "fake_worker.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps({"cmd": cmd, "pages": pages, "models": os.environ.get("TRANSAPP_MODELS", ""),
                            **({"keep": os.environ.get("TRANSAPP_KEEP_SIZES")} if os.environ.get("FAKE_WORKER_KEEP") else {})}) + "\n")
    if os.environ.get("FAKE_WORKER_FAIL") == cmd:
        out(error=f"fake {cmd} failed on purpose")
        sys.exit(1)
    if cmd == "left":
        return left(d, pages)
    if cmd == "artplan":   # 🖌 the artwork-lettering planner's pictures and checks: the real one, on the
        # stand-in pages (it needs no model of its own; with no line reader installed it skips the read-back)
        from transapp.worker.art_plan import serve
        sys.exit(serve(d))
    with open(os.path.join(d, "job.json"), encoding="utf-8") as f:
        job = json.load(f)
    opts = job.get("options") or {}
    delay = float(os.environ.get("FAKE_WORKER_DELAY") or 0)
    if cmd == "finder_ahead":
        def mark(at):
            laid = [p for p in pages if os.path.exists(os.path.join(d, "layout", p + ".json"))]
            with open(os.path.join(d, "fake_worker.log"), "a", encoding="utf-8") as f:
                f.write(json.dumps({"cmd": "finder_ahead+", "at": at, "laid": laid, "pid": os.getpid(),
                                    "env": bool(os.environ.get("TRANSAPP_FINDER"))}) + "\n")

        mark("start")
        if os.environ.get("FAKE_AHEAD_FAIL") == "1":
            sys.exit(1)
        if os.environ.get("FAKE_AHEAD_DEAF") == "1":
            import signal
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        out(stage="loading", what="fake text finder")
        os.makedirs(os.path.join(d, "finder"), exist_ok=True)
        hold, kept = os.environ.get("FAKE_AHEAD_HOLD") or "", 0
        for i, p in enumerate(pages, 1):
            out(stage="finding text", page=i, of=len(pages), name=p)
            time.sleep(float(os.environ.get("FAKE_AHEAD_DELAY") or 0))
            t_hold = time.time()
            while hold and os.path.exists(hold) and time.time() - t_hold < 120:
                time.sleep(0.02)
            if os.environ.get("FAKE_AHEAD_DIE") == p:
                sys.exit(3)
            if os.environ.get("FAKE_AHEAD_SKIP") == p:
                continue
            with Image.open(src_file(d, p)) as im:
                w, h = im.size
            ap = os.path.join(d, "finder", p + ".ahead.json")
            with open(ap + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"items": [{"box": [w - 40.0, h - 40.0, w - 10.0, h - 10.0], "text": "fake find", "kind": "sfx",
                                      "score": 1.0}], "seconds": 0.1}, f)
            os.replace(ap + ".tmp", ap)
            kept += 1
            out(kept=p)
        mark("end")
        out(done="finder_ahead", pages=kept)
        return
    if cmd == "box":
        fake_box(d, pages[0], json.loads(sys.stdin.readline()))
        return
    look, ask = {}, json.loads(os.environ.get("TRANSAPP_LANG_LOOK") or "[]")
    if cmd == "detect" and ask and os.environ.get("FAKE_WORKER_LANG"):
        with open(os.path.join(d, "fake_look.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps(ask) + "\n")
        with open(os.environ["FAKE_WORKER_LANG"], encoding="utf-8") as f:
            look = {p: v for p, v in json.load(f).items() if p in ask}
    stage = {"detect": "reading", "finder": "reading", "inpaint": "erasing", "typeset": "lettering"}[cmd]
    t0 = time.time()
    if cmd != "typeset":
        out(stage="loading", what="fake models")
    hold = os.environ.get("FAKE_WORKER_HOLD") or ""
    # `typeset <dir> -` (worker/typeset.serve): the page names come on stdin, one a line, each lettered as it comes; a
    # page that fails is said ({"failed": page}) and the next one goes on (FAKE_WORKER_SERVE_FAIL = "typeset:<page>": that
    # page fails in this mode only); FAKE_WORKER_DIE_PAGE = "typeset:<page>": the process ends there (a crash), in this
    # mode only. Each served page is logged as {"cmd": "typeset-", "page": p}.
    # `inpaint <dir> -` (worker/inpaint.serve): the same for the erase — page names on stdin, each erased as it comes and
    # answered with {"erased": page} or {"failed": page}; FAKE_WORKER_SERVE_FAIL / FAKE_WORKER_DIE_PAGE = "inpaint:<page>"
    # work as above; each served page is logged as {"cmd": "inpaint-", "page": p}. FAKE_WORKER_SERVE_FAIL_LATE =
    # "inpaint:<page>": that page fails after its erased picture was written (no report), in this mode only.
    # FAKE_WORKER_REPORTS = a JSON file {"<page>": [report, report, …]}: the erase report (clean/<page>.json) the n-th
    # erase of that page writes, in either mode (none left: no report, as an erase before the report existed).
    # A line "<page>\tfirst" of `inpaint <dir> -` is the page's FIRST erase (worker/inpaint.serve): logged as {"cmd":
    # "inpaint-", "page": p, "mode": "first", "trans": was the page's translation file there, "pid": this process};
    # a line with another mode fails ({"failed": page, "why": "ValueError"}).
    served = cmd in ("typeset", "inpaint") and pages == ["-"]
    if served and cmd == "inpaint":
        out(ready="inpaint")

    def stdin_pages():
        while True:
            line = sys.stdin.readline()
            if not line:
                return
            if line.strip():
                yield line.strip()

    for i, p in enumerate(stdin_pages() if served else pages, 1):
        mode = ""
        if served and cmd == "inpaint":
            p, _, mode = p.partition("\t")
            p, mode = p.strip(), mode.strip()
            if mode not in ("", "first"):
                out(failed=p, why="ValueError")
                continue
        time.sleep(delay)
        t_hold = time.time()
        while hold and os.path.exists(hold) and time.time() - t_hold < 120:
            time.sleep(0.02)
        if served:
            with open(os.path.join(d, "fake_worker.log"), "a", encoding="utf-8") as f:
                rec = {"cmd": cmd + "-", "page": p}
                if cmd == "typeset":
                    rec["pid"] = os.getpid()   # (which kept worker lettered it: gpu.letter_workers side by side)
                if mode:
                    rec.update(mode=mode, trans=os.path.exists(os.path.join(d, "trans", p + ".json")), pid=os.getpid())
                f.write(json.dumps(rec) + "\n")
            if os.environ.get("FAKE_WORKER_DIE_PAGE") == f"{cmd}:{p}":
                sys.exit(3)
            if os.environ.get("FAKE_WORKER_SERVE_FAIL") == f"{cmd}:{p}":
                if cmd == "inpaint":   # as the real one: the old erased page and its report went first
                    for f in (p + ".png", p + ".json"):
                        if os.path.exists(os.path.join(d, "clean", f)):
                            os.remove(os.path.join(d, "clean", f))
                out(failed=p, why="RuntimeError")
                continue
        if os.environ.get("FAKE_WORKER_FAIL_PAGE") == f"{cmd}:{p}":   # this process fails when it comes to this page
            out(error=f"fake {cmd} failed on page {p} on purpose")
            sys.exit(1)
        once = os.path.join(d, "fake_fail_once")
        if os.environ.get("FAKE_WORKER_FAIL_ONCE") == f"{cmd}:{p}" and not os.path.exists(once):
            open(once, "w").close()   # …the first time only: the next process that comes to this page works
            out(error=f"fake {cmd} failed once on page {p} on purpose")
            sys.exit(1)
        with Image.open(src_file(d, p)) as im:
            im = im.convert("RGB")
        w, h = im.size
        if cmd == "detect":
            lay = layout(p, w, h, opts.get("src", "ja"), opts.get("ocr", ""))
            for k in range((os.environ.get("FAKE_WORKER_MORE") or "").split(",").count(p)):   # more text boxes, in the empty middle
                y = h // 2 - 30 + 70 * k
                box, src = [w // 2 - 60, y, w // 2 + 60, y + 60], "" if lay["ocr_pending"] else f"テスト{5 + k}"
                lay["blocks"].append({"id": 5 + k, "kind": "text", "bbox": box, "score": 0.9, "bubble": None,
                                      "vertical": False, "src": src})
                lay["units"].append({"id": 4 + k, "blocks": [5 + k], "bubble": None, "kind": "text", "bbox": box, "src": src,
                                     "vertical": False, "low": False})
            if p in (os.environ.get("FAKE_WORKER_NONE") or "").split(","):
                lay["blocks"], lay["units"] = [], []
            os.makedirs(os.path.join(d, "layout"), exist_ok=True)
            os.makedirs(os.path.join(d, "masks"), exist_ok=True)
            m = Image.new("I", (w, h), 0)
            dr = ImageDraw.Draw(m)
            for b in lay["blocks"]:
                dr.rectangle(b["bbox"], fill=b["id"])
            write(os.path.join(d, "masks", p + "_text.png"), m)
            write(os.path.join(d, "masks", p + "_bubbles.png"), Image.new("L", (w, h), 0))
            write(os.path.join(d, "layout", p + ".json"), lay)
            if p in look:
                if look[p] == "killed":
                    os.kill(os.getpid(), 9)
                out(lang={"page": p, "own": True} if look[p] == "own" else {"page": p, "off": "TypeError"} if look[p] == "off"
                    else {"page": p, "said": look[p]})
        elif cmd == "finder":
            # as the real finder (worker/finder.py): the layout says who found its blocks, finder/<page>.json is the page log;
            # FAKE_FINDER_ADD=1 adds one found block (kind sfx, outside balloons) as a merged find would
            lp = os.path.join(d, "layout", p + ".json")
            with open(lp, encoding="utf-8") as f:
                lay = json.load(f)
            added = 0
            if os.environ.get("FAKE_FINDER_ADD") == "1":
                nid = max([b["id"] for b in lay["blocks"]] or [0]) + 1
                lay["blocks"].append({"id": nid, "kind": "sfx", "bbox": [w - 40, h - 40, w - 10, h - 10], "score": 1.0,
                                      "bubble": None, "vertical": False, "src": "fake find", "found": True, "extra": "finder"})
                # its own unit, as the merge rebuilds the units (qwen_merge.rebuild)
                uid = max([u["id"] for u in lay["units"]] or [0]) + 1
                lay["units"].append({"id": uid, "blocks": [nid], "bubble": None, "kind": "sfx",
                                     "bbox": [w - 40, h - 40, w - 10, h - 10], "src": "fake find", "vertical": False})
                added = 1
            lay["finder"] = "fast"
            # FAKE_STOCK_FAILED=<reason>: say the stock build could not start, once, exactly as worker/finder.py does
            # (T-FAILSAFE); the job must record it and go on
            if os.environ.get("FAKE_STOCK_FAILED") and p == pages[0]:
                print(json.dumps({"stock_failed": True, "reason": os.environ["FAKE_STOCK_FAILED"]}), flush=True)
            os.makedirs(os.path.join(d, "finder"), exist_ok=True)
            ap = os.path.join(d, "finder", p + ".ahead.json")
            had = os.path.exists(ap)
            if had:
                os.remove(ap)
            write(os.path.join(d, "finder", p + ".json"), {"used": "fast", "found": added, "added": added,
                                                           "env": bool(os.environ.get("TRANSAPP_FINDER")), "ahead": had})
            write(lp, lay)
        elif cmd == "inpaint":
            os.makedirs(os.path.join(d, "clean"), exist_ok=True)
            rp = os.path.join(d, "clean", p + ".json")
            if served and os.path.exists(rp):
                os.remove(rp)   # (as the real one in this mode: never an old report beside the new erased page)
            write(os.path.join(d, "clean", p + ".png"), im)
            if os.environ.get("FAKE_WORKER_REPORTS"):
                with open(os.environ["FAKE_WORKER_REPORTS"], encoding="utf-8") as f:
                    reports = (json.load(f) or {}).get(p) or []
                np_ = os.path.join(d, "fake_erase_n_" + p)   # how many erases of this page wrote a report so far
                k = int(open(np_).read() or 0) if os.path.exists(np_) else 0
                with open(np_, "w") as f:
                    f.write(str(k + 1))
                if k < len(reports):
                    with open(rp, "w", encoding="utf-8") as f:
                        json.dump(reports[k], f)
            if served:
                out(stage=stage, page=1, of=1, name=p)
                if os.environ.get("FAKE_WORKER_SERVE_FAIL_LATE") == f"{cmd}:{p}":   # a fault after the picture was
                    if os.path.exists(rp):                                           # written, before its report
                        os.remove(rp)
                    out(failed=p, why="RuntimeError")
                    continue
                out(erased=p)
                continue
        else:
            os.makedirs(os.path.join(d, "out"), exist_ok=True)
            try:
                with open(os.path.join(d, "trans", p + ".json"), encoding="utf-8") as f:
                    tr = json.load(f).get("units") or {}
            except OSError:
                tr = {}
            try:
                with open(os.path.join(d, "layout", p + ".json"), encoding="utf-8") as f:
                    bbox = {str(u["id"]): u.get("bbox") for u in json.load(f).get("units") or []}
                # as the real letterer (typeset loops over the layout's units): a line with no layout unit (a ➕ whose
                # layout never reached the store) is not lettered
                tr = {k: v for k, v in tr.items() if k in bbox}
            except OSError:
                bbox = {}
            # (a line kept as drawn is not lettered: its fit report below leaves it out too)
            # (a line with a lettering of its own, made for its words, is marked)
            ImageDraw.Draw(im).text((10, 10), " / ".join(
                ("* " if isinstance(v.get("look"), dict) and v["look"].get("spec") and v["look"].get("for") == v.get("tr") else "")
                + (v.get("tr") or v.get("ko") or "") for v in tr.values() if not v.get("keep"))[:80], fill=(255, 0, 0))
            broken = os.environ.get("FAKE_WORKER_BROKEN", "").split(":")
            if broken[:2] == [cmd, p]:
                # the letterer's own check (worker/typeset.save_lettered -> common.save_picture check_size) on a picture
                # that comes out cut / empty / of another size: the page fails as the real one does
                from transapp.worker import common
                kind = broken[2] if len(broken) > 2 else "cut"
                bad = im.crop((0, 0, w, max(1, h - 4))) if kind == "size" else None

                class Cut:
                    def save(self, fp, **kw):
                        b = __import__("io").BytesIO()
                        im.save(b, "PNG")
                        fp.write(b"" if kind == "zero" else b.getvalue()[:len(b.getvalue()) // 2])
                try:
                    common.save_picture(bad or Cut(), os.path.join(d, "out", p + ".png"), check_size=(w, h))
                except common.PictureFault as e:
                    if served:
                        out(failed=p, why="PictureFault")
                        continue
                    out(error=f"PictureFault: the lettered picture of page {p} {e}")
                    sys.exit(1)
            write(os.path.join(d, "out", p + ".png"), im)
            # as the real letterer (SPEC_FrameEdit §5): a line with a hand frame `box` is set in exactly it (mode "user");
            # every line's report gives `area`, the rectangle its letters were set in (here: the old letters' place)
            fit = {k: {"size": 30, "lines": 1, "mode": "user" if v.get("box") else "fit", "dir": v.get("dir") or "h",
                       "area": [int(round(x)) for x in (v.get("box") or bbox.get(k) or [0, 0, 12, 12])]}
                   for k, v in tr.items() if not v.get("keep")}
            write(os.path.join(d, "out", p + "_fit.json"), fit)
            if os.environ.get("FAKE_LEFT") == "1":
                left_after(d, p)
        out(stage=stage, page=1 if served else i, of=1 if served else len(pages), name=p)
        if served and cmd == "typeset":
            out(lettered=p)   # as worker/typeset.serve: the page is written
    if served:
        out(served=cmd)
    else:
        out(done=cmd, pages=len(pages))
    out(seconds=round(time.time() - t0, 2))


if __name__ == "__main__":
    main()
