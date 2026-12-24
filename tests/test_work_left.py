# SPDX-License-Identifier: AGPL-3.0-only
"""One percentage over a project's whole work (transapp/work_left.py), on your own PC. By hand: a project's files appear one
after the other and the clock is turned, so the number can be held against the time that really passed:

  1. On a PC as fast as thought, and on one twice as slow, the number is the share of the time that has passed; it never
     goes back, is 99 at most while anything is left and 100 at the end. Every page can be read once all are lettered.
  2. A PC whose translator is much slower than thought: known from its first project on.
  3. A sign that takes very long: the number waits. A PC that slept in between, one that waits for its graphics card.
  4. Pages with far more signs than the ones before: it waits, it never goes back.
  5. Stop, the app closed, an old or damaged file of the PC's seconds; pages added; work asked for after the end.
  6. Pages a person or their agent translates, hidden pages, the round switched off.
  6b. The text finder, whose files come for all the pages at once: the number goes on page by page, also at its second look.
With the stand-in letterer and model, the real run:
  7. The number of the project, of the list and of the live event; it only grows; 100 comes when the last sign is there.
Made-up pages and texts only. Usage: <python with numpy / Pillow / OpenCV> tests/test_work_left.py"""
import contextlib
import json
import os
import shutil
import sys
import threading
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, REPO)

from tests.art_answers import is_art, scripted  # noqa: E402
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for  # noqa: E402
from transapp import work_left  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, _read, _write  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()


class SignLLM(FakeLLM):
    """The stand-in model; a planner request waits while `closed` is set."""

    def __init__(self):
        super().__init__()
        self.closed = threading.Event()

    def reply_for(self, body):
        if not is_art(body.get("messages", [])):
            return super().reply_for(body)
        t = time.time()
        while self.closed.is_set() and time.time() - t < 60:
            time.sleep(0.02)
        return scripted(body["messages"], "good")


root = tmp_root("work_left_")
fake = SignLLM().start()
fake.lines = {1: "HELLO THERE", 2: "OPEN ALL NIGHT", 3: "BANG"}
cfg = make_cfg(root, fake.url, features={"art_plan": True})
cfg["paths"]["fonts"] = os.path.join(REPO, "fonts")
gate = Gate(cfg)
llm = Llm(cfg, gate)
for k in ("FAKE_WORKER_DELAY", "FAKE_WORKER_FAIL", "FAKE_WORKER_HOLD"):
    os.environ.pop(k, None)
said = []     # the live events


def make(**kw):
    j = Jobs(cfg, llm, gate, notify=lambda _t, d: said.append(d), **{"later": True, **kw})
    j.poll = 0.1
    if j.signs:
        j.signs.POLL = 0.05
    if j.later:
        j.later.CALM = 0.1
    return j


# ---------------------------------------------------------------- by hand
clock = [1000.0]
work_left._now = lambda: clock[0]
STD = dict(work_left.PACE)


def layout(lines, signs):
    """A page read with `lines` lines, the last `signs` of them on the artwork."""
    return {"w": 800, "h": 1100, "blocks": [], "units": [
        {"id": i, "kind": "text", "src": "あいう", "bbox": [10, 10 * i, 90, 10 * i + 9], "bubble": None if i > lines - signs else 1}
        for i in range(1, lines + 1)]}


class Hand:
    """A project whose stages the test plays: `pages` = [(lines, signs)], `slow` = {kind: times as long as thought}."""

    def __init__(self, title, pages, slow=None, **opts):
        self.pages = {f"{i:03d}": p for i, p in enumerate(pages, 1)}
        self.slow, self.log, self.t0, self.waits = slow or {}, [], None, 0.0
        self.jid = jobs.create(title, [], [(f"{i}.png", page_png(label=f"{title}{i}")) for i in range(1, len(pages) + 1)],
                               {"src": "ja", "dst": "en", "finder": False, **opts}, queue=False)
        self.begun = set()

    def at(self, *p):
        return jobs.path(self.jid, *p)

    def put(self, folder, name, obj=None):
        os.makedirs(self.at(folder), exist_ok=True)
        if obj is None:
            open(self.at(folder, name), "wb").close()
        else:
            _write(self.at(folder, name), obj)

    def pct(self):
        w = jobs.detail(self.jid)["work"]
        return w["pct"]

    def see(self):
        self.t0 = clock[0] if self.t0 is None else self.t0
        w = jobs.detail(self.jid)["work"]
        self.log.append((clock[0] - self.t0 - self.waits, w["pct"], w["readable"]))

    def spend(self, kind, n=1.0, times=1.0):
        """The time of `n` pieces of the kind passes; the page asks for the number meanwhile."""
        start, each = STD[kind]
        s = (n * each + (0 if kind in self.begun else start)) * self.slow.get(kind, 1.0) * times
        self.begun.add(kind)
        for _ in range(4):
            clock[0] += s / 4
            self.see()

    def begin(self):
        jobs._set(self.jid, state="queued")
        self.see()

    def first_round(self, pages=None, end=True):
        names = list(pages or self.pages)
        for p in names:
            jobs._set(self.jid, state="reading", progress={"step": 1, "of": len(names)})
            self.spend("read")
            self.put("layout", p + ".json", layout(*self.pages[p]))
        for p in names:
            jobs._set(self.jid, state="erasing")
            self.spend("erase")
            self.put("clean", p + ".png")
        for p in names:
            jobs._set(self.jid, state="translating")
            self.spend("translate", 1 + self.pages[p][0])
            self.put("trans", p + ".json", {"units": {str(i): {"tr": "HELLO"} for i in range(1, self.pages[p][0] + 1)}, "names": {}})
            self.put("out", p + ".png")      # (lettered beside the translation)
            self.note(p)
        if end:
            jobs._set(self.jid, state="done", progress=None, finished=1.0)
        self.see()

    def note(self, p):
        lines, signs = self.pages[p]
        if signs and jobs.signs:
            with jobs.edit_lock:
                j = jobs.read(self.jid)
                s = j.setdefault("signs", {"of": 0, "pages": {}})
                s["pages"][p] = {str(i): "m" for i in range(lines - signs + 1, lines + 1)}
                jobs._write(self.jid, j)

    def sign_page(self, p, times=1.0):
        jobs.signs.now = (self.jid, p)
        jobs._set(self.jid)
        plans = {}
        for uid in jobs.read(self.jid)["signs"]["pages"][p]:
            self.spend("sign", times=times)
            plans[uid] = {"mark": "m"}
            self.put("signs", p + ".json", plans)
            jobs._set(self.jid)
        self.spend("again")
        jobs.signs._drop_page(self.jid, p)
        os.remove(self.at("signs", p + ".json"))
        jobs._set(self.jid)

    closed = None                            # (the app is closed and opened again before the second round)

    def second_round(self):
        if self.closed:
            self.closed()
        for p in list(self.pages):
            if p in ((jobs.read(self.jid).get("signs") or {}).get("pages") or {}):
                self.sign_page(p)
        jobs.signs.now = None
        jobs._set(self.jid)
        self.see()

    def play(self):
        self.begin()
        self.first_round()
        self.second_round()
        return self

    def off(self, start=0.0):
        """How far the number was from the share of the time that had really passed, at most."""
        end = self.log[-1][0]
        return max(abs(p - 100 * t / end) for t, p, _r in self.log if t >= start * end)

    def grows(self):
        return all(a[1] <= b[1] for a, b in zip(self.log, self.log[1:]))


jobs = make(start=False)
EVEN = [(8, 2)] * 6
h = Hand("A", EVEN)
check(jobs.detail(h.jid)["work"] == {"pct": 0, "readable": False}, "a project in the queue: 0")
h.play()
check(h.off() <= 6, f"a PC as fast as thought: the number is the share of the time ({h.off():.1f} off at most)")
check(h.grows(), "it never goes back")
check(all(p <= 99 for _t, p, _r in h.log[:-1]) and h.log[-1][1] == 100, f"99 at most until nothing is left, then 100 ({h.log[-2:]})")
first = next(i for i, x in enumerate(h.log) if x[2])
check(all(x[2] for x in h.log[first:]) and h.log[first][1] < 80, f"every page can be read well before the end (at {h.log[first][1]} %)")
check("work" not in jobs.read(h.jid) and next(j for j in jobs.list() if j["id"] == h.jid)["work"]["pct"] == 100, "nothing of the count is left in the finished project")
kept = _read(os.path.join(jobs.user_dir, "pace.json"))
check(set(kept["pace"]) == set(work_left.ORDER) and all(abs(kept["pace"][k][1] - STD[k][1]) <= 0.02 * STD[k][1] for k in STD),
      f"what this PC took is kept ({kept['pace']})")

h = Hand("B", EVEN, slow=dict.fromkeys(STD, 2.0)).play()
check(h.off() <= 8 and h.grows(), f"a PC twice as slow: the share of the time all the same ({h.off():.1f} off at most)")

# ---------------------------------------------------------------- a slow translator, known from the first project on
os.remove(os.path.join(jobs.user_dir, "pace.json"))
jobs = make(start=False)
slow = {"translate": 4.0}
one, two = Hand("C", EVEN, slow=slow).play(), None
two = Hand("D", EVEN, slow=slow).play()
check(two.off() < one.off() and two.off() <= 10, f"a translator four times as slow: {one.off():.1f} off in the first project, {two.off():.1f} in the second")
check(one.grows() and two.grows(), "it never goes back in either")
again = make(start=False)
check(again.work.pace == jobs.work.pace and again.work.pace["translate"][1] > 2 * STD["translate"][1], "the seconds of this PC outlive the app")



def shut():
    global jobs
    jobs = make(start=False)


os.remove(os.path.join(jobs.user_dir, "pace.json"))
shut()
Hand.closed = staticmethod(shut)
h = Hand("P", EVEN, slow=dict.fromkeys(STD, 5.0)).play()
Hand.closed = None
check(h.off() <= 12 and h.grows(), f"a PC five times as slow, the app closed and opened again in the middle: the share of the time all the same ({h.off():.1f} off at most)")

# ---------------------------------------------------------------- a hard sign; a PC that slept; one that waits
os.remove(os.path.join(jobs.user_dir, "pace.json"))
jobs = make(start=False)
h = Hand("E", [(8, 2)] * 3)
h.begin()
h.first_round()
jobs.signs.now = (h.jid, "001")
jobs._set(h.jid)
a = h.pct()
clock[0] += STD["sign"][1] + STD["sign"][0]
b = h.pct()
clock[0] += 600
c = h.pct()
clock[0] += 3000
check(a < b == c == h.pct() < 90, f"a sign that takes an hour: the number waits ({a}, {b}, {c}, {h.pct()})")
h.put("signs", "001.json", {"7": {"mark": "m"}})
jobs._set(h.jid)
check(b <= h.pct() < 95, f"… and goes on after it ({h.pct()})")
h = Hand("F", [(8, 2)] * 3)
h.begin()
jobs._set(h.jid, state="reading")
clock[0] += 10
a = h.pct()
clock[0] += 8 * 3600
b = h.pct()
h.put("layout", "001.json", layout(8, 2))
jobs._set(h.jid, state="reading")
c = h.pct()
check(b - a <= 8 and c < 60, f"a PC that slept a night in the middle of a page ({a}, {b}, {c})")
learnt = jobs.work._cost(jobs.work.runs[h.jid], "read", 1)
check(learnt < 60, f"… does not think a page takes a night ({learnt:.0f} s)")
jobs._set(h.jid, state="waiting", note="waiting: the graphics card is in use")
a = h.pct()
clock[0] += 500
check(h.pct() == a, "waiting for the graphics card is not work")
h = Hand("P", [(8, 2)] * 2)
h.begin()
h.first_round()
jobs.signs.now, jobs.signs.wait = (h.jid, "001"), True
jobs._set(h.jid)
a = h.pct()
clock[0] += 500
check(h.pct() == a, f"… nor in the second round ({a}, {h.pct()})")
jobs.signs.wait = False
h.pct()
clock[0] += 20
check(h.pct() > a, "… and it goes on with the card")
jobs.signs.now = None
h = Hand("Q", [(6, 0)] * 2)
h.begin()
h.first_round(end=False)
jobs._set(h.jid, state="translating")
a = h.pct()
check(a == 99, f"nothing left, but the project is still at work: 99 ({a})")
jobs._set(h.jid, state="done", progress=None, finished=1.0)
check(h.pct() == 100, "… and 100 when it is over")

# ---------------------------------------------------------------- more to do than thought
h = Hand("G", [(6, 0)] * 5 + [(20, 9)] * 3).play()
check(h.grows() and h.log[-1][1] == 100, "pages with far more signs than the ones before: it waits, it never goes back")
h = Hand("H", [(20, 9)] * 3 + [(6, 0)] * 5).play()
check(h.grows() and all(p <= 99 for _t, p, _r in h.log[:-1]), "… with far fewer: neither")


# ---------------------------------------------------------------- captions beside the panels take a tenth of a sign
class Told(Hand):
    """`pages` = [(lines, signs)], `told` = how many of each page's signs are captions on the page's paper."""
    told = (6, 6, 6, 0, 0, 0)

    def put(self, folder, name, obj=None):
        if folder == "layout" and obj:
            k = self.told[int(name[:3]) - 1]
            signs = [u for u in obj["units"] if u["bubble"] is None]
            for i, u in enumerate(signs):     # (the panel ends at x = 400; a sign stands in it)
                u.update(src="むかしむかしあるところに", bbox=[500, 10 * i, 700, 10 * i + 9] if i < k else [10, 10 * i, 90, 10 * i + 9])
            obj["panels"] = [[0, 0, 400, 1100]]
        super().put(folder, name, obj)

    def sign_page(self, p, times=1.0):
        k, n = self.told[int(p) - 1], 0
        spend = self.spend

        def one(kind, m=1.0, times=1.0):
            nonlocal n
            n += kind == "sign"
            spend(kind, work_left.CAPTION if kind == "sign" and n <= k else m, times)
        self.spend = one
        try:
            super().sign_page(p, times)
        finally:
            self.spend = spend


h = Told("T", [(8, 6)] * 6).play()
check(h.off() <= 6 and h.grows() and h.log[-1][1] == 100, f"captions on the first pages, signs on the last: the number is the share of the time ({h.off():.1f} off at most)")
h = Hand("U", EVEN).play()                  # (… and a sign costs what it did)
check(h.off() <= 6 and h.grows(), f"… and the next project's signs are counted as before ({h.off():.1f} off at most)")

# ---------------------------------------------------------------- ⏹ Stop, the app closed, pages added, a new order
h = Hand("I", EVEN)
h.begin()
h.first_round()
h.sign_page("001")
jobs.signs.now = None
jobs._set(h.jid, state="stopped")
a = h.pct()
clock[0] += 5000
check(0 < a == h.pct() < 100, f"stopped: the number stays ({a})")
jobs = make(start=False)
check(h.pct() == a, "… after the app was closed too")
jobs._set(h.jid, state="done")
jobs.signs.now = (h.jid, "002")
jobs._set(h.jid)
clock[0] += 12
a = h.pct()
jobs = make(start=False)
check(h.pct() >= a, f"the app closed in the middle of a sign: not lower than it was shown ({a}, {h.pct()})")
h.second_round()
check(h.pct() == 100, "it goes on to its end")
jobs._set(h.jid, state="queued", redo=[{"page": "003", "what": "translate"}])
os.remove(h.at("trans", "003.json"))
os.remove(h.at("out", "003.png"))
w = jobs.detail(h.jid)["work"]
check(w == {"pct": 0, "readable": False}, f"a page asked for again after the end is a new count ({w})")
jobs._set(h.jid, state="translating")
h.begun.clear()
h.spend("translate", 9)
a = h.pct()
h.put("trans", "003.json", {"units": {str(i): {"tr": "HELLO"} for i in range(1, 9)}, "names": {}})
h.put("out", "003.png")
h.note("003")
jobs._set(h.jid, state="done", redo=[])
b = h.pct()
h.second_round()
check(30 < a <= b < 100 and h.pct() == 100, f"… over that work alone ({a}, {b})")
h = Hand("J", [(8, 0)] * 2)
h.begin()
h.first_round(["001"], end=False)
jobs._set(h.jid, state="stopped")
a = h.pct()
for i in range(3, 11):
    shutil.copy(h.at("src", "001.png"), h.at("src", f"{i:03d}.png"))
jobs._set(h.jid)
check(h.pct() < a, f"pages were added: the way is longer than the one shown ({a}, {h.pct()})")

for bad in ("{", "[]", json.dumps({"pace": {"read": ["a", -1], "sign": [1, 0], "translate": 5, "erase": [float("1e300"), 2]}, "page": [None]})):
    with open(os.path.join(jobs.user_dir, "pace.json"), "w", encoding="utf-8") as f:
        f.write(bad)
    j2 = make(start=False)
    check(all(a >= 0 and b > 0 for a, b in j2.work.pace.values()) and j2.work.pace["sign"][1] == STD["sign"][1]
          and j2.work.page == work_left.PAGE, f"a damaged file of this PC's seconds is left out ({bad[:24]})")
os.remove(os.path.join(jobs.user_dir, "pace.json"))
h = Hand("K", [(8, 0)] * 2)
h.begin()
with jobs.edit_lock:
    j = jobs.read(h.jid)
    j["work"] = {"s": "x", "pct": -5, "n": None}
    jobs._write(h.jid, j)
jobs = make(start=False)
check(h.pct() == 0, "a damaged count begins at 0")

# ---------------------------------------------------------------- who translates; hidden pages; no second round
h = Hand("L", [(8, 2)] * 2, who="agent")
h.begin()
for p in h.pages:
    h.put("layout", p + ".json", layout(8, 2))
    h.put("clean", p + ".png")
units = jobs.work._left(work_left._Run({}), h.jid, jobs.read(h.jid)).units
check(not {"translate", "sign", "again"} & set(units), f"lines the person's agent translates are not this app's work, before they come either ({units})")
for p in h.pages:
    h.put("trans", p + ".json", {"units": {}, "names": {}})
jobs._set(h.jid, state="reading")
clock[0] += 60
jobs._set(h.jid, state="awaiting", awaiting={"agent": 16})
w = jobs.detail(h.jid)["work"]
check(w["pct"] < 100 and not w["readable"], f"pages that wait for the person's agent: not at its end ({w})")
check(not {"translate", "sign", "again"} & set(jobs.work._left(work_left._Run({}), h.jid, jobs.read(h.jid)).units), "… whose lines are not this app's work")
h = Hand("M", [(8, 2)] * 3)
with jobs.edit_lock:
    j = jobs.read(h.jid)
    j["hidden"] = ["002"]
    jobs._write(h.jid, j)
units = jobs.work._left(work_left._Run({}), h.jid, jobs.read(h.jid)).units
check(units["read"] == units["erase"] == units["letter"] == 2, f"a hidden page is no work ({units})")
j = dict(jobs.read(h.jid), state="done", signs={"of": 1, "pages": {"002": {"7": "m"}}})
check(jobs.work.public(h.jid, j) == {"pct": 100, "readable": True}, "… nor are the signs of one")
cfg["features"]["art_plan"] = False
jobs = make(start=False)
h = Hand("N", EVEN)
h.begin()
h.first_round()
check(h.off() <= 6 and h.log[-1][1] == 100, f"the round switched off: the end is when every page is there ({h.off():.1f} off at most)")
check(jobs.work.public(h.jid, dict(jobs.read(h.jid), signs={"of": 1, "pages": {"001": {"7": "m"}}}))["pct"] == 100, "… also with signs noted before")
cfg["features"]["art_plan"] = True


# ---------------------------------------------------------------- the text finder: no file of it before its end
def with_finder(title, slow, second=()):
    h = Hand(title, [(8, 0)] * 4, slow=slow, finder=True)
    names = list(h.pages)
    h.begin()
    for i, p in enumerate(names, 1):
        jobs._set(h.jid, state="reading", progress={"step": i, "of": 4}, note="reading", finder_todo=names)
        h.spend("read")
        h.put("layout", p + ".json", layout(*h.pages[p]))
    jobs._set(h.jid, state="reading", progress={"step": 0, "of": 4}, note="")
    seen = []
    for of, note, what in ((names, "finding text", ""), (list(second), "finding text again", " (full model)")):
        if of:
            jobs._set(h.jid, note="loading text finder" + what)
        for i, _p in enumerate(of, 1):
            jobs._set(h.jid, progress={"step": i, "of": len(of)}, note=note)
            h.spend("find")
            seen.append(h.pct())
    for p in names:
        h.put("layout", p + ".json", {**layout(*h.pages[p]), "finder": "stock"})
    for p in names:
        jobs._set(h.jid, state="erasing", progress=None, note="")
        h.spend("erase")
        h.put("clean", p + ".png")
    for p in names:
        jobs._set(h.jid, state="translating")
        h.spend("translate", 9)
        h.put("trans", p + ".json", {"units": {str(i): {"tr": "HELLO"} for i in range(1, 9)}, "names": {}})
        h.put("out", p + ".png")
    jobs._set(h.jid, state="done", finished=1.0)
    h.see()
    return h, seen


cfg.setdefault("finder", {})["reader"] = "finder"     # (its own reading: no second reader in the count)
with contextlib.suppress(OSError):
    os.remove(os.path.join(jobs.user_dir, "pace.json"))
jobs = make(start=False)
h, seen = with_finder("V", {})
check(all(a + 8 < b for a, b in zip(seen, seen[1:])), f"the text finder: the number goes on with each of its pages ({seen})")
check(h.off() <= 8 and h.grows(), f"… and is the share of the time ({h.off():.1f} off at most)")
os.remove(os.path.join(jobs.user_dir, "pace.json"))
jobs = make(start=False)
h, seen = with_finder("W", dict.fromkeys(STD, 5.0))
check(h.off(0.3) <= 12 and h.grows(), f"… on a PC that needs five times as long ({seen}, {h.off(0.3):.1f} off at most after the first third)")
h, seen = with_finder("X", {}, second=("002", "004"))
check(h.grows() and h.log[-1][1] == 100 and seen[-1] < 100, f"… with a second look at two of the pages: it waits, it never goes back ({seen})")
cfg["finder"].pop("reader")
jobs = make(later=False, start=False)
h = Hand("O", [(3, 0)])
jobs._set(h.jid, state="reading", work={"s": 1, "pct": 5, "n": 1})
check(jobs.work is None and "work" not in jobs.detail(h.jid) and "work" not in jobs.list()[0], "no number where nobody asks for one (no app of your own)")

# ---------------------------------------------------------------- the real run
work_left._now = time.monotonic
for d in os.listdir(jobs.dir):
    shutil.rmtree(os.path.join(jobs.dir, d))
os.environ["FAKE_WORKER_DELAY"] = "0.05"
jobs = make()
fake.closed.set()
said[:] = []
r = jobs.create("R", [], [(f"{i}.png", page_png(label=f"R{i}")) for i in range(1, 4)], {"src": "ja", "dst": "en"})
asked = []
stop = threading.Event()


def ask():
    while not stop.is_set():
        with contextlib.suppress(FileNotFoundError):
            asked.append(jobs.detail(r)["work"])
        time.sleep(0.02)


th = threading.Thread(target=ask)
th.start()
check(wait_for(lambda: jobs.signs.asks, 60), "the real run: every page is there, the first sign is asked for")
time.sleep(0.3)
w = jobs.detail(r)["work"]
check(w["readable"] and 0 < w["pct"] < 100, f"every page can be read, the number is not at its end ({w})")
row = next(j for j in jobs.list() if j["id"] == r)
check(row["work"]["readable"] and row["work"]["pct"] >= w["pct"], f"the list says the same ({row['work']})")
fake.closed.clear()
check(wait_for(lambda: jobs.detail(r)["work"]["pct"] == 100, 60), "100 when the last sign is there")
check(not jobs.read(r).get("signs") and jobs.read(r)["state"] == "done", "… and not before")
stop.set()
th.join(10)
nums = [w["pct"] for w in asked]
check(len(nums) > 20 and all(a <= b for a, b in zip(nums, nums[1:])), f"what the page was told only grew ({nums[:3]} … {nums[-3:]}, {len(nums)} answers)")
events = [d["work"]["pct"] for d in said if d.get("id") == r and "work" in d]
check(len(events) > 8 and all(a <= b for a, b in zip(events, events[1:])) and events[-1] == 100, f"the live events too ({events})")
check(all(d["work"]["pct"] < 100 for d in said if d.get("id") == r and "work" in d and d.get("signs")), "no event says 100 while signs are to come")
real, jobs.work._left = jobs.work._left, lambda *a: 1 / 0
r2 = jobs.create("S", [], [("1.png", page_png(label="S"))], {"src": "ja", "dst": "en"})
check(wait_for(lambda: jobs.read(r2)["state"] == "done" and not jobs.read(r2).get("signs"), 60), "a count that fails ends no run")
jobs.work._left = real
jobs.shutdown(10)
os.environ.pop("FAKE_WORKER_DELAY", None)
with contextlib.suppress(Exception):
    fake.stop()
check.done()
