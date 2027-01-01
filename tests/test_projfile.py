# SPDX-License-Identifier: AGPL-3.0-only
"""The project file (.willtoon; transapp/projfile.py, saved_pages.py; CONTRACT §2.9) on your own PC.

The proof: a project is saved, opened and saved again, and the two files are the same byte for byte; then 💾 Apply, ↶ Undo
and ↷ Redo work on the opened project, back to the first step. Then the edge cases (one page, kinds of source pictures,
hidden / deleted / unfinished pages, names, a running project, no room, a client that goes away) and files nobody should
trust (cut off, changed, renamed, newer, packed, with foreign names, sizes, JSON, pictures, history). Each refusal leaves
nothing behind.

Made-up pages and lines only. Usage: <python> tests/test_projfile.py
"""
import asyncio
import contextlib
import copy
import errno
import hashlib
import io
import json
import os
import shutil
import sys
import threading
import time
import zipfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import aiohttp  # noqa: E402
from aiohttp import web  # noqa: E402
from PIL import Image  # noqa: E402

from tests import masterkit  # noqa: E402
from tests.fake_llm import Check, FakeLLM, make_cfg, page_png, tmp_root, wait_for, zip_of  # noqa: E402
from transapp import checks, draw, history, names, projfile, saved_pages, script, server, translate  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs, PageWaiting  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("projfile_")
fake = FakeLLM().start()
cfg = make_cfg(root, fake.url, features={"project_file": True})
gate = Gate(cfg)
llm = Llm(cfg, gate)
jobs = Jobs(cfg, llm, gate)
jobs.poll = 0.1
saved_pages.Keeper(jobs)
os.environ.pop("FAKE_WORKER_DELAY", None)
os.environ.pop("FAKE_WORKER_FAIL", None)


def until(jid, states=("done",), t=90, j=jobs):
    return wait_for(lambda: j.read(jid)["state"] in states and j.current != jid, t)


def save(jid, j=jobs):
    f = io.BytesIO()
    projfile.write(j, jid, f)
    return f.getvalue()


def opened(data, j=jobs):
    return projfile.open_project(j, io.BytesIO(data))[0]


def tree(jid, j=jobs, skip=("job.json", "fake_worker.log")):
    """{path: sha256} of a project's files (job.json aside)."""
    out, top = {}, j.path(jid)
    for base, _, files in os.walk(top):
        for n in files:
            p = os.path.join(base, n)
            if n in skip or n.endswith(".tmp"):
                continue
            with open(p, "rb") as f:
                b = f.read()
            if n == "marks.json":   # (the same marks; the order of a mark's fields is not part of them)
                b = json.dumps(json.loads(b), sort_keys=True).encode()
            out[os.path.relpath(p, top)] = hashlib.sha256(b).hexdigest()
    return out


def loose(j=jobs):
    """What lies in the user's folder beside the projects' own files: work folders, half projects."""
    left = [n for n in os.listdir(j.user_dir) if n.endswith(".tmp") or n.startswith(("opening-", "saving-", "project-"))]
    return left + [d for d in os.listdir(j.dir) if not os.path.isfile(os.path.join(j.dir, d, "job.json"))]


def refused(data, code, what, j=jobs, lim=None):
    """The file is not opened, for this reason, and nothing of it stays."""
    before = set(os.listdir(j.dir))
    try:
        jid = opened(data, j)
        shutil.rmtree(j.path(jid))
        check(False, f"refused: {what} (it was opened)")
    except projfile.Refused as e:
        check(e.code == code and set(os.listdir(j.dir)) == before and not loose(j),
              f"refused, nothing left: {what} ({e.code}: {e}{'' if not loose(j) else ' LEFT ' + str(loose(j))})")
    except Exception as e:   # noqa: BLE001
        check(False, f"refused: {what} (instead {type(e).__name__}: {e})")


def entries(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


def packed(es, man=None, method=zipfile.ZIP_STORED, order=None, sums=True, tweak=None):
    """A project file made from {entry: bytes}: its manifest's list made anew (sums=False: left as it is)."""
    es = dict(es)
    m = json.loads(es.pop("manifest.json"))
    if sums:
        m["files"] = [[n, len(b), hashlib.sha256(b).hexdigest()] for n, b in es.items()]
    m.update(man or {})
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", method) as z:
        z.writestr(zipfile.ZipInfo("manifest.json"), json.dumps(m))
        for n in order or es:
            zi = zipfile.ZipInfo(n)
            zi.compress_type = method
            if tweak:
                tweak(zi)
            z.writestr(zi, es[n])
    return f.getvalue()


def pic(color=(250, 250, 250), w=300, h=400, fmt="PNG", mode="RGB", **kw):
    f = io.BytesIO()
    Image.new(mode, (w, h), color).save(f, fmt, **kw)
    return f.getvalue()


def layer(jid, page, color, j=jobs):
    w, h = j.hist(jid).dir and draw.page_size(j.path(jid), page)
    return pic(color, w, h, mode="RGBA")


def units(jid, page, j=jobs):
    with open(j.path(jid, "trans", page + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"]


def steps_of(jid, page, j=jobs):
    return [(s["who"], s["what"]) for s in j.history(jid, page)["steps"]]


# ---------------------------------------------------------------- a project with everything in it
A = jobs.create("고양이 이야기 / 猫の話 🐈", [], [("1.png", page_png(label="1")), ("2.jpg", page_png(label="2", fmt="JPEG")),
                                                  ("3.webp", page_png(label="3", fmt="WEBP")), ("4.png", page_png(label="4"))],
                {"src": "ja", "dst": "ko", "style_note": "made-up note"})
check(until(A), "the project is made")
P = jobs.pages(A)
k1 = next(iter(units(A, P[0])))
jobs.edit(A, P[0], [{"id": int(k1), "tr": "첫째 손질"}])
jobs.edit(A, P[0], [{"id": int(k1), "tr": "둘째 손질"}])
jobs.addbox(A, P[0], [60, 890, 420, 1000], src="ドン", tr="쿵")
r = jobs.draw_write(A, P[0], "user", 0, [], layer(A, P[0], (255, 0, 0, 90)), n=3)
jobs.draw_write(A, P[0], "user", r["rev"], draw.KEEP, layer(A, P[0], (0, 0, 255, 90)))
jobs.edit_many(A, [{"page": p, "units": [{"id": int(next(iter(units(A, p)))), "tr": "모두 바꿈"}]} for p in P[:2]])
jobs.edit(A, P[1], [{"id": int(next(iter(units(A, P[1])))), "retranslate": True, "hint": "shorter"}])
check(until(A), "a line translated again")
jobs.set_hidden(A, P[2], True)
jobs.marks.apply(A, [{"op": "set", "page": P[0], "line": k1, "note": "made-up mark"}]) if hasattr(jobs.marks, "apply") else None
jobs.history_move(A, P[0], "undo")
LOOK = {"face": "serif", "weight": 3, "italic": False, "upper": True, "dst": "ko"}   # (its captions' one look: art_plan.Captions)
jobs._set(A, caption_look=LOOK, lang_answer="ja")

recs = [n for n in os.listdir(jobs.path(A, "hist", P[0])) if n.endswith(".box.json")]
want = [s["id"] for s in jobs.history(A, P[0])["steps"] if s["what"] not in ("draw", "draw_clear", "hide", "show")]
check(len(recs) == len(want) == 4, f"each step that letters the page keeps its finished page ({len(recs)} of {len(want)})")
check(any(n.endswith(".box.json") for n in os.listdir(jobs.path(A, "hist", P[1]))) and steps_of(A, P[1])[-1] == ("model", "line")
      and jobs.box_ready(A, P[1], "undo"), "… a step that waited for the queue too")
two = list(units(A, P[1]))[:2]
jobs.letter(A, [{"page": P[1], "lines": [
    {"id": int(two[0]), "tr": "쾅 쾅", "lettering": {"spec": {"letter_height_px": 30, "lines": ["쾅", "쾅"], "center": [140, 220], "fill": "#cc0000"}}},
    {"id": int(two[1]), "tr": "번쩍", "lettering": {"svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="400 40 200 100"><text x="500" y="100" '
                                                         'font-size="30" font-family="comic">번쩍</text></svg>'}}]}], svg_ok=True)

one = save(A)
check(projfile.is_project(io.BytesIO(one)) and not projfile.is_project(io.BytesIO(zip_of({"1.png": b"x"}))),
      "a project file says what it is in its first bytes")
B = opened(one)
check(B != A and jobs.read(B)["title"] == jobs.read(A)["title"], "the file opens as a new project with the same name")
two = save(B)
check(one == two, f"save → open → save: the same file, byte for byte ({len(one):,} bytes)")
check(tree(A) == tree(B), f"every file of the project is the same ({len(tree(A))} files)")
ja, jb = jobs.read(A), jobs.read(B)
check(all(ja.get(k) == jb.get(k) for k in ("options", "reader", "glossary", "names", "hidden", "who_pages")),
      "options, reading direction, names and hidden pages came with it")
check(jb.get("caption_look") == LOOK, f"... and the one look of its captions ({jb.get('caption_look')})")
check(jb.get("lang_answer") == "ja", f"... and the answer to the question on its page language ({jb.get('lang_answer')})")
check(jb["state"] == "done" and jb["uploads"] == [] and jb["urls"] == [] and not jb.get("timings"),
      f"it rests as the saved one does, without the names of the uploaded files or run times ({jb['state']})")
looks = [u["look"] for u in units(B, P[1]).values() if u.get("look")]
check(sorted(k for x in looks for k in ("spec", "svg") if x.get(k)) == ["spec", "svg"] and steps_of(B, P[1])[-1][0] == "agent",
      "an agent's lettering came with it, a spec and a drawing, and its step")
meta = entries(one)
check(b"1.png" not in meta["project.json"] and root.encode() not in b"".join(v for k, v in meta.items() if k.endswith(".json")),
      "no upload name and no folder path in the file")
check(json.loads(meta["project.json"])["added_used"] == {P[0]: 1}, "the used free text boxes are counted")
# 🖌 what the own PC's second round still has to do goes with the project (tests/test_signs_later.py); a note that names nothing of it does not
was = jobs.read(A)
for left in ({"of": 3, "pages": {P[1]: {"1": "m"}, "099": {"1": "m"}}}, {"of": 2, "pages": {}}, {"pages": [P[0]]}, [P[0]]):
    with jobs.edit_lock:
        jobs._write(A, {**was, "signs": left})
    check("signs" not in json.loads(entries(save(A))["project.json"]), f"no sign is still to come: {left}")
for what, v in (("lines of a page", {P[0]: [1, 77]}), ("a list of pages, an earlier form", [P[0], "099", P[0]])):
    X = opened(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "signs": v}).encode()}))
    check(jobs.pages(X) == P and jobs.read(X)["state"] == "done" and "signs" not in jobs.read(X), f"signs to come where there is no second round: {what}: it opens, without them")
    shutil.rmtree(jobs.path(X))
with jobs.edit_lock:
    jobs._write(A, was)
check(save(A) == one, "... and without them the file is the one from before")
for what, v in (("a page the project does not have", {P[0]: [1], "099": [1]}), ("a page without its lines", {P[0]: 1}), ("a line that is no number", {P[0]: ["1"]})):
    refused(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "signs": v}).encode()}), "damaged", f"signs to come: {what}")

X = opened(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "caption_look": {**LOOK, "font": "x", "more": 1}}).encode()}))
check(jobs.read(X).get("caption_look") == LOOK, f"the look of its captions: nothing but its own five fields is taken ({jobs.read(X).get('caption_look')})")
shutil.rmtree(jobs.path(X))
for what, v in (("no target language", {k: x for k, x in LOOK.items() if k != "dst"}), ("a weight out of range", {**LOOK, "weight": 9}), ("a face that is no name", {**LOOK, "face": "../x"}),
                ("a list", [LOOK])):
    refused(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "caption_look": v}).encode()}), "damaged", f"the look of its captions: {what}")
X = opened(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "lang_answer": "ko"}).encode()}))
check("lang_answer" not in jobs.read(X), "an answer that is not the project's language is no answer")
shutil.rmtree(jobs.path(X))
refused(packed({**meta, "project.json": json.dumps({**json.loads(meta["project.json"]), "lang_answer": ["ja"]}).encode()}), "damaged", "the answer on the page language: a list")
KEPT = {"v": 1, "lines": {}, "kept": {"0123456789ab": 45, "0123456789ab*1.5<": 45}}   # (the letter sizes a page remembers)
X = opened(packed({**meta, f"pages/{P[0]}/facts.json": json.dumps(KEPT).encode()}))
with open(jobs.path(X, "out", P[0] + "_facts.json"), encoding="utf-8") as f:
    check(json.load(f) == KEPT, "the letter sizes a page remembers come with the file")
shutil.rmtree(jobs.path(X))
for what, v in (("a list", [45]), ("a size that is text", {"0123456789ab": "45"}), ("a name without end", {"x" * 41: 45})):
    refused(packed({**meta, f"pages/{P[0]}/facts.json": json.dumps({**KEPT, "kept": v}).encode()}), "damaged", f"the letter sizes a page remembers: {what}")
with jobs.edit_lock:
    jobs._write(A, {**was, "caption_look": {**LOOK, "weight": "bold"}})
check("caption_look" not in json.loads(entries(save(A))["project.json"]), "... a damaged one in an old project stays out of the file")
with jobs.edit_lock:
    jobs._write(A, was)

# ---------------------------------------------------------------- Apply, Undo, Redo on the opened project
start = [s for s in jobs.history(B, P[0])["steps"]]
cur = jobs.history(B, P[0])["cursor"]
seen = [tree(B)]
n0 = os.path.getsize(jobs.path(B, "fake_worker.log")) if os.path.exists(jobs.path(B, "fake_worker.log")) else 0
while jobs.history(B, P[0])["can_undo"]:
    jobs.history_move(B, P[0], "undo")
    jobs.history_move(A, P[0], "undo")
    seen.append(tree(B))
n1 = os.path.getsize(jobs.path(B, "fake_worker.log")) if os.path.exists(jobs.path(B, "fake_worker.log")) else 0
check(jobs.history(B, P[0])["cursor"] == 0 and len(seen) == cur + 1, f"↶ to the very first step after opening ({cur} steps)")
check(n0 == n1, "… nothing erased or lettered again: every step's finished page came with the file")


def shown(jid, page):
    return {k: v for k, v in tree(jid).items() if page in os.path.basename(k) and not k.startswith("hist")}


check(shown(A, P[0]) == shown(B, P[0]), "… and the page is the one the saved project goes back to")
while jobs.history(B, P[0])["can_redo"]:
    jobs.history_move(B, P[0], "redo")
    jobs.history_move(A, P[0], "redo")
check(shown(A, P[0]) == shown(B, P[0]) and jobs.history(B, P[0])["cursor"] == len(start), "↷ to the newest step: the same page again")
jobs.edit(B, P[0], [{"id": int(k1), "tr": "연 뒤의 손질"}])
check(units(B, P[0])[k1]["tr"] == "연 뒤의 손질" and jobs.box_ready(B, P[0], "undo"), "💾 Apply after opening is one more step")
jobs.history_move(B, P[0], "undo")
check(units(B, P[0])[k1]["tr"] == units(A, P[0])[k1]["tr"], "… and ↶ takes it back")
jobs.set_hidden(B, P[2], False)
check(P[2] in jobs.visible_pages(B), "a hidden page can be shown again")
check(jobs.box_caps == saved_pages.CAPS == (128 * 1024 ** 2, 1024 ** 3) and history.REC_BYTES > saved_pages.CAPS[0],
      "an own PC keeps at most 128 MiB of saved pages a page and 1 GiB a project, not the online service's numbers")
E1 = opened(one)
for caps, left in (((1, saved_pages.CAPS[1]), 0), ((saved_pages.CAPS[0], 1), 0), (saved_pages.CAPS, 1)):
    jobs.box_caps = caps
    jobs.edit(E1, P[0], [{"id": int(k1), "tr": f"made-up {caps}"}])
    had = sum(n.startswith(f"hist/{P[0]}/") and n.endswith(".box.json") for n in tree(E1))
    check(had == left, f"... over the limit {caps} the saved pages go ({had} left)")
C1, C2 = opened(one), opened(one)
check(len({A, B, C1, C2}) == 4 and tree(C1) == tree(C2), "the same file opened twice: two projects")
jobs.delete_page(C1, P[3])
D = opened(save(C1))
check(jobs.pages(D) == P[:3] and not any(P[3] in n.split("/") for n in entries(save(C1))), "a deleted page is not in the file")

# ---------------------------------------------------------------- one action that waits for the translator is one step
O = jobs.create("one action", [], [("1.png", page_png(label="1"))], {"src": "ja", "dst": "ko"})
until(O)
o1 = jobs.pages(O)[0]
ok1 = int(next(iter(units(O, o1))))
for what, act, step in (
        ("a corrected source line", lambda: jobs.edit(O, o1, [{"id": ok1, "src": "テスト文", "retranslate": True}]), "edit"),
        ("an added box with both fields empty", lambda: jobs.addbox(O, o1, [60, 890, 420, 1000]), "addbox"),
        ("an added box with its original only", lambda: jobs.addbox(O, o1, [60, 890, 420, 1000], src="ドン"), "addbox")):
    was, page0, c0 = units(O, o1), shown(O, o1), jobs.history(O, o1)["cursor"]
    act()
    until(O)
    h = jobs.history(O, o1)
    made, new, page1 = [(s["who"], s["what"]) for s in h["steps"][c0:h["cursor"]]], units(O, o1), shown(O, o1)
    n0 = os.path.getsize(jobs.path(O, "fake_worker.log"))
    jobs.history_move(O, o1, "undo")
    back = units(O, o1) == was and shown(O, o1) == page0
    jobs.history_move(O, o1, "redo")
    again = units(O, o1) == new and shown(O, o1) == page1
    jobs.history_move(O, o1, "undo")
    check(made == [("user", step)] and new != was and back and again and os.path.getsize(jobs.path(O, "fake_worker.log")) == n0,
          f"{what}, translated by the model right after: one step; one ↶ takes all of it back, ↷ brings it again, nothing lettered ({made}, {back}, {again})")

# ---------------------------------------------------------------- a page that waited for its quote in the online service
Q = jobs.create("waits", [], [("1.png", page_png(label="1")), ("2.png", page_png(label="2"))], {"src": "ja", "dst": "ko"})
check(until(Q), "a project of two pages is made")
Q1, Q2 = jobs.pages(Q)
jobs.edit(Q, Q1, [{"id": int(next(iter(units(Q, Q1)))), "tr": "손질"}])
jobs.draw_write(Q, Q1, "user", 0, [], layer(Q, Q1, (255, 0, 0, 90)))
whole = shown(Q, Q1)
jobs.hold_back = lambda _jid, pages: {Q1}   # (as the online service holds it: read, neither translated nor lettered)
os.environ["FAKE_WORKER_MORE"] = Q1
jobs.redo(Q, Q1, "read")
check(until(Q, ("awaiting",)), "🔎 finds one text box more: the page waits")
jobs.hold_back = None
os.environ.pop("FAKE_WORKER_MORE")
idx = json.load(open(jobs.path(Q, "hist", Q1 + ".json"), encoding="utf-8"))
check([(s["what"], s.get("wait")) for s in idx["steps"]] == [("edit", None), ("draw", None), ("reread", True)] and f"out/{Q1}.png" not in tree(Q),
      f"... a step that says so ({[(s['what'], s.get('wait')) for s in idx['steps']]})")
held, data = shown(Q, Q1), save(Q)
R = opened(data)
check(save(R) == data and jobs.read(R)["state"] == "stopped" and shown(R, Q1) == held, f"it opens as it was saved, ▶ Continue goes on with it ({jobs.read(R)['state']})")
n0 = os.path.getsize(jobs.path(R, "fake_worker.log")) if os.path.exists(jobs.path(R, "fake_worker.log")) else 0
jobs.history_move(R, Q1, "undo")
check(shown(R, Q1) == whole and jobs.read(R)["state"] == "done", f"↶ gives the finished page back, the project is done ({jobs.read(R)['state']})")
back = save(R)
jobs.history_move(R, Q1, "redo")
n1 = os.path.getsize(jobs.path(R, "fake_worker.log")) if os.path.exists(jobs.path(R, "fake_worker.log")) else 0
check(shown(R, Q1) == held and jobs.read(R)["state"] == "stopped" and n0 == n1, f"↷ the page that is not lettered yet, for ▶ Continue; nothing worked ({jobs.read(R)['state']})")
jobs.resume(R)
check(until(R) and f"out/{Q1}.png" in tree(R) and not any(s.get("wait") for s in json.load(open(jobs.path(R, "hist", Q1 + ".json"), encoding="utf-8"))["steps"]),
      f"▶ Continue letters it, and it waits no longer ({jobs.read(R)['state']})")
new = shown(R, Q1)
jobs.history_move(R, Q1, "undo")
was = shown(R, Q1)
jobs.history_move(R, Q1, "redo")
check(was == whole and shown(R, Q1) == new and len(jobs.history(R, Q1)["steps"]) == 3, "... ↶ the finished page of before, ↷ the new one")
R = opened(back)
check(save(R) == back and jobs.read(R)["state"] == "done" and jobs.history(R, Q1)["can_redo"], "saved after the ↶: it opens done, ↷ is still there")
# ... whatever is done with it: the step it waits at stays, and so does the finished page before it, over every bound of the saved pages
R = opened(data)
jobs.box_caps = (1, 1)
jobs.edit(R, Q2, [{"id": int(next(iter(units(R, Q2)))), "tr": "손질 둘"}])
for _ in range(20):
    for mark in (True, False):
        jobs.set_hidden(R, Q1, mark)
idx = json.load(open(jobs.path(R, "hist", Q1 + ".json"), encoding="utf-8"))
recs = [p for p in (Q1, Q2) if any(n.startswith(f"hist/{p}/") and n.endswith(".box.json") for n in tree(R))]
check(len(idx["steps"]) <= history.DEPTH and idx["steps"][0].get("wait") is True and recs == [Q1] and shown(R, Q1) == held,
      f"hidden and shown 20 times with no room for saved pages: it still waits, one ↶ away from the finished page ({len(idx['steps'])} steps, saved pages of {recs})")
R = opened(save(R))
jobs.box_caps = saved_pages.CAPS
n = len(idx["steps"])
for _ in range(n):
    jobs.history_move(R, Q1, "undo")
check(shown(R, Q1) == whole and not jobs.read(R).get("hidden") and jobs.read(R)["state"] == "done", f"... saved and opened again: {n} times ↶ gives the finished page back")
# ... nothing is laid over the step it waits at, for that step would then go like any old one, and the finished page with it
def over(jid):
    """Every change a person or their agent can ask of the page's lines and its drawing. -> what each was answered."""
    k, box = int(json.load(open(jobs.path(jid, "layout", Q1 + ".json"), encoding="utf-8"))["units"][0]["id"]), [60, 890, 420, 1000]
    out = []
    for do in (lambda: jobs.edit(jid, Q1, [{"id": k, "tr": "손질 셋"}]), lambda: jobs.addbox(jid, Q1, box, src="ドン", tr="쿵"),
               lambda: jobs.addbox(jid, Q1, box, src="ドン", tr="쿵", dry=True),
               lambda: jobs.edit_many(jid, [{"page": Q1, "units": [{"id": k, "tr": "손질 셋"}]}])["skipped"],
               lambda: jobs.letter(jid, [{"page": Q1, "lines": [{"id": k, "tr": "손질 셋"}]}])["skipped"],
               lambda: jobs.draw_write(jid, Q1, "user", None, [], layer(jid, Q2, (0, 255, 0, 90))), lambda: jobs.draw_clear(jid, Q1, "user")):
        try:
            r = do()
            out.append(r[0]["why"] if r and isinstance(r, list) else "taken")
        except (PageWaiting, draw.DrawError) as e:
            out.append(e.code)
    return out


NO = ["page_waiting"] * 5 + ["no_page"] * 2
R = opened(data)
had, got = tree(R), over(R)
check(got == NO and tree(R) == had and save(R) == data, f"no line, box or drawing is changed on a page that waits: ▶ Continue or ↶ first ({got})")
os.environ["FAKE_WORKER_FAIL"] = "typeset"
jobs.resume(R)
until(R, ("failed",))
os.environ.pop("FAKE_WORKER_FAIL")
had, got = tree(R), over(R)
check(jobs.read(R)["state"] == "failed" and os.path.isfile(jobs.path(R, "trans", Q1 + ".json")) and got == NO and tree(R) == had,
      f"... nor when it is translated and its lettering failed ({jobs.read(R)['state']}, {got})")
es = entries(save(R))
sid = json.loads(es[f"hist/{Q1}/index.json"])["steps"][-1]["id"]
check(json.loads(es[f"hist/{Q1}/{sid}.text.json"]) == {k: json.loads(es[f"pages/{Q1}/{k}.json"]) for k in ("layout", "trans")}, "... saved so, its step holds the page as it is")
R = opened(save(R))
jobs.resume(R)
check(until(R), "... opened, ▶ Continue letters it")
got = over(R)
idx = json.load(open(jobs.path(R, "hist", Q1 + ".json"), encoding="utf-8"))
n = idx["cursor"] - 2
for _ in range(n):
    jobs.history_move(R, Q1, "undo")
revs = f"draw/{Q1}.json"   # (a drawing put back has a new number)
check(not {"page_waiting", "no_page"} & set(got) and not any("wait" in s for s in idx["steps"])
      and {k: v for k, v in shown(R, Q1).items() if k != revs} == {k: v for k, v in whole.items() if k != revs} and save(opened(save(R))) == save(R), f"... then every change is taken as on any page ({got}), and {n} times ↶ gives the finished page back")
# ... and the file's size limit counts that page: one step under it the file is refused, as any other
room = sum(len(b) for x, b in entries(data).items() if x != "manifest.json") // projfile.SIZE_TIMES
for more, want in ((2, "opened"), (-2, "too_big")):
    small = copy.deepcopy(cfg)
    small["limits"]["max_unpacked_mb"] = (room + more) / projfile.MB
    jobs.cfg = small
    if want == "opened":
        check(save(opened(data)) == data, "a file with a waiting page, exactly as large as a file may be, opens")
    else:
        refused(data, want, "... a few bytes larger, the finished page before the waiting one counted")
    jobs.cfg = cfg
EQ = entries(data)
rq = next(n for n in EQ if n.startswith(f"hist/{Q1}/") and n.endswith(".box.json") and "whole" in json.loads(EQ[n]))
vq = json.loads(EQ[rq])
same = next(n for n in vq["pre"] if vq["pre"][n] and vq["pre"][n] == vq["post"][n])   # (a file the reading left as it was)
for what, es in (("a page that waits whose saved page does not say it is whole", {rq: {k: v for k, v in vq.items() if k != "whole"}}),
                 ("... says so with a number", {rq: {**vq, "whole": 1}}), ("... says no", {rq: {**vq, "whole": False}}),
                 ("... has not every file of the page before", {f"hist/{Q1}/{vq['pre'][same]}{os.path.splitext(same)[1]}": None})):
    refused(packed({**{n: b for n, b in EQ.items() if es.get(n, b) is not None}, **{n: json.dumps(v).encode() for n, v in es.items() if v}}), "damaged", what)
iq, sq = json.loads(EQ[f"hist/{Q1}/index.json"]), rq.split("/")[-1].split(".")[0]
for on, by in ((True, ""), (False, ", taken back")):
    for what, step, files in (("an edit", {"what": "edit", "parts": ["text"]}, {"text.json": EQ[f"hist/{Q1}/{sq}.text.json"]}),
                              ("a drawing", {"what": "draw_clear", "parts": ["draw"]}, {"draw.json": json.dumps({**json.loads(EQ[f"pages/{Q1}/draw.json"]), "parts": [], "frames": []}).encode()})):
        v = copy.deepcopy(iq)
        v["steps"].append({"id": "s0099", "who": "user", "t": v["steps"][-1]["t"] + 1, **step})
        v.update(seq=99, cursor=len(v["steps"]) - (not on))
        refused(packed({**EQ, f"hist/{Q1}/index.json": json.dumps(v).encode(), **{f"hist/{Q1}/s0099.{n}": b for n, b in files.items()}}), "damaged",
                f"{what} after the step a page waits at{by}")
v = copy.deepcopy(iq)
v["steps"][-1].pop("wait")
plain = {k: x for k, x in vq.items() if k != "whole"}
keep = {f"hist/{Q1}/{sha}{os.path.splitext(n)[1]}" for r in [plain, *(json.loads(b) for n, b in EQ.items() if n.startswith(f"hist/{Q1}/") and n.endswith(".box.json") and n != rq)]
        for sha, n in history.History._rec_blobs(r).items()}
refused(packed({**{n: b for n, b in EQ.items() if not (n.startswith(f"hist/{Q1}/") and history.BLOB_RE.match(n.split("/")[-1])) or n in keep},
                f"hist/{Q1}/index.json": json.dumps(v).encode(), rq: json.dumps(plain).encode()}), "damaged", "a step that leaves a page without its picture and does not say that it waits")

# ---------------------------------------------------------------- kinds of projects
S = jobs.create("one", [], [("only.png", page_png())], {"src": "en", "dst": "ja"})
check(until(S) and save(opened(save(S))) == save(S), "one page")
strip = jobs.create("strip", [], [(f"{k}.png", page_png(720, 3000, str(k))) for k in range(3)], {"src": "ko", "dst": "en", "strip": True})
check(until(strip), "a strip is made")
X = opened(save(strip))
check(jobs.pages(X) == jobs.pages(strip) and jobs.read(X)["reader"]["strip"] is True and save(X) == save(strip),
      f"a long webtoon strip ({len(jobs.pages(strip))} pages)")
from_psd = jobs.create("photoshop", [], [("a.psd", masterkit.psd(400, 560, [b"\xf0" * (400 * 560)] * 3, merged=True))], {"src": "ja", "dst": "ko"})
check(until(from_psd) and save(opened(save(from_psd))) == save(from_psd), "a page that came as a Photoshop file")
fake_q = jobs.create("not translated", [], [("1.png", page_png()), ("2.png", page_png(label="b"))], {"src": "ja", "dst": "ko"}, queue=False)
jobs._set(fake_q, state="stopped", note="stopped")
Y = opened(save(fake_q))
check(jobs.read(Y)["state"] == "stopped" and jobs.pages(Y) == jobs.pages(fake_q), "a project not translated yet opens as a stopped one")
jobs.resume(Y)
check(until(Y) and all(os.path.isfile(jobs.path(Y, "out", p + ".png")) for p in jobs.pages(Y)), "… and ▶ Continue finishes it")
half = opened(one)
for f in (("out", P[3] + ".png"), ("out", P[3] + "_fit.json")):
    with contextlib.suppress(FileNotFoundError):
        os.remove(jobs.path(half, *f))
Z = opened(save(half))
check(jobs.read(Z)["state"] == "stopped", "a project with a page that is not lettered opens as a stopped one")
long_name = jobs.create("long name", [], [("a.png", page_png())], {"src": "ja", "dst": "ko"}, queue=False)
jobs._set(long_name, state="stopped", title="🐈" * 40 + "/../" + "é" * 40)
L = opened(save(long_name))
check(os.path.dirname(os.path.realpath(jobs.path(L))) == os.path.realpath(jobs.dir) and "/" not in L and jobs.read(L)["title"],
      f"a long name with a / and emoji ({len(jobs.read(L)['title'])} characters)")

# ---------------------------------------------------------------- the largest page the app lets a person write opens again
def said(f):
    try:
        return f() and "taken"
    except ValueError as e:
        return str(e)


L = jobs.create("largest", [], [("1.png", page_png(label="1"))], {"src": "ja", "dst": "ko"})
check(until(L), "the project of the largest page is made")
p1 = jobs.pages(L)[0]
lp, tp = (jobs.path(L, d, p1 + ".json") for d in ("layout", "trans"))
lay, tr = (json.load(open(f, encoding="utf-8")) for f in (lp, tp))
one_u, one_b = lay["units"][0], next(b for b in lay["blocks"] if b["id"] == lay["units"][0]["blocks"][0])
lay["blocks"] = [{**one_b, "id": i, "src": "あ"} for i in range(1, 500)]   # (a page of 499 small pieces, as a reading could give it)
lay["units"] = [{**one_u, "id": i, "blocks": [i], "src": "あ"} for i in range(1, 500)]
tr["units"] = {str(i): {"src": "あ", "tr": "가"} for i in range(1, 500)}
for f, v in ((lp, lay), (tp, tr)):
    json.dump(v, open(f, "w", encoding="utf-8"), ensure_ascii=False)
AT = [60, 890, 420, 1000]
last = jobs.addbox(L, p1, AT, src="ドン", tr="쿵")["unit"]
got = said(lambda: jobs.addbox(L, p1, [60, 700, 420, 800], src="ドン", tr="쿵"))
check(got == "box: no line number left for another text box on this page" and len(units(L, p1)) == 500, f"a 501st line by hand: {got}")
# 25 translations of 2,000 letters are 50,000; the other lines have 474 and the box 1: the 25th line has room for 1,525
long_ = [{"id": i, "tr": "가" * 2000} for i in range(1, 26)]
before = tree(L)
got = [said(lambda: jobs.edit(L, p1, long_)), said(lambda: jobs.edit_many(L, [{"page": p1, "units": long_}])),
       said(lambda: jobs.letter(L, [{"page": p1, "lines": long_}]))]
check(got[:2] == ["line 1: the text is longer than 1525 characters"] * 2 and got[2] == "page 001, line 1: the text is longer than 1525 characters"
      and tree(L) == before, f"more letters than a page may hold: refused when they are written, nothing changed ({got})")
long_[0]["tr"] = "가" * 1525
check(said(lambda: jobs.edit(L, p1, long_)) == "taken" and sum(len(u["tr"]) for u in units(L, p1).values()) == 50000, "… one letter less: taken, 50,000 letters")
got = said(lambda: jobs.addbox(L, p1, [60, 700, 420, 800], tr="쿵"))
jobs.edit(L, p1, [{"id": last, "remove": True}])
got = [got, said(lambda: jobs.addbox(L, p1, AT, src="ドン", tr="쿵쾅"))]
check(got == ["box: no line number left for another text box on this page", "tr: the text is longer than 1 characters"], f"an added box on the full page ({got})")
last = jobs.addbox(L, p1, AT, src="ドン", tr="쿵")["unit"]
# the original's texts: 49 corrected to 1,000 letters, the 450 others 1 each, the box 2: 548 are left
for a in (range(1, 26), range(26, 50)):
    jobs.edit(L, p1, [{"id": i, "src": "い" * 1000} for i in a])
got = [said(lambda: jobs.edit(L, p1, [{"id": 50, "src": "い" * 550}])), said(lambda: jobs.edit(L, p1, [{"id": 50, "src": "い" * 549}]))]
check(got == ["line 50: the text is longer than 549 characters", "taken"], f"the original's texts too ({got})")
rows = [{"page": p1, "balloon": n, "original": u["src"], "translation": t, "keep": False, "check": script.line_check(p1, n, u["src"], u["tr"])}
        for n, t in ((26, "가가"), (27, "나")) for u in [units(L, p1)[str(n)]]]
r = jobs.script_rows(L, rows)
check(r["lines"] == 1 and [(s["line"], s["why"]) for s in r["skipped"]] == [(26, "longer than 1 characters")], f"a script: the row without room is left out, the other one written ({r['skipped']})")
t0, big = time.time(), save(L)
L2 = opened(big)
check(save(L2) == big and tree(L2) == tree(L) and len(units(L2, p1)) == 500, f"the largest page a person can write: saved, opened, saved again, the same file ({time.time() - t0:.1f} s)")
check(said(lambda: jobs.edit(L2, p1, [{"id": 2, "tr": "가" * 1999}])) == "taken" and said(lambda: jobs.edit(L2, p1, [{"id": 2, "tr": "가" * 2000}])) == "taken"
      and said(lambda: jobs.edit(L2, p1, [{"id": 27, "tr": "나나"}])) == "line 27: the text is longer than 1 characters", "… and the opened one is edited by the same rule")
for x in (L, L2):
    shutil.rmtree(jobs.path(x))
# what a model writes: one that goes round in circles gives no answer, on a full page too
rowsm = [{"id": 1, "src": "あ" * 10001}, *({"id": i, "src": "あ" * 10000, "tr": "가"} for i in range(2, 8))]
check(checks.fit_page(rowsm) == 2 and [len(r["src"]) for r in rowsm] == [0] + [10000] * 5 + [0] and rowsm[6]["tr"] == "가", "a reading of 10,001 letters, and what is past 50,000 on a page: no text")
col = translate.collect({"lines": [{"id": 1, "text": "가" * 10001}, {"id": 2, "text": "나" * 10000}], "names": []}, [{"id": 1, "src": "あ"}, {"id": 2, "src": "い"}], {"src": "ja", "dst": "ko"})
check(col["units"]["1"]["tr"] == "" and len(col["units"]["2"]["tr"]) == 10000 and translate.not_a_reading("あ" * 10001) and not translate.not_a_reading("あ" * 10000),
      "a translation or a second reading of 10,001 letters is no answer, one of 10,000 is")
full_list = {f"名{i}": "x" for i in range(names.MODEL_MOST)}
got = names.merge_model(full_list, {"新": "New", "名1": "y"}, {"set": {"私": {"tr": "Me"}}})
check(len(got) == names.MODEL_MOST + 1 and "新" not in got and got["名1"] == "y" and got["私"] == "Me", "a list of 5,000 names takes no more from the model, a person's own goes in")


# ---------------------------------------------------------------- saving refused
jobs._set(fake_q, state="reading")
try:
    save(fake_q)
    check(False, "a running project is not saved")
except projfile.Refused as e:
    check(e.code == "running" and e.status == 409 and not loose(), f"a running project is not saved: “{e}”")
jobs._set(fake_q, state="stopped")
real_usage = shutil.disk_usage
shutil.disk_usage = lambda p: type("U", (), {"free": 1000})()
try:
    for what, fn in (("saving", lambda: save(A)), ("opening", lambda: opened(one))):
        try:
            fn()
            check(False, f"{what} with a full disk is refused")
        except projfile.Refused as e:
            check(e.code == "no_room" and not loose(), f"{what} with a full disk: “{e}”, nothing left")
finally:
    shutil.disk_usage = real_usage
real_write, calls = projfile._unpack, []


def full(z, info, size, sha, path):
    calls.append(path)
    if len(calls) > 5:
        raise OSError(errno.ENOSPC, "No space left on device", path)
    return real_write(z, info, size, sha, path)


projfile._unpack = full
refused(one, "no_room", "the disk fills up half-way through opening")
projfile._unpack = lambda *a: (_ for _ in ()).throw(OSError(errno.EACCES, "Permission denied", a[-1]))
refused(one, "no_rights", "no right to write")
projfile._unpack = real_write
real_state = projfile.settle_state
projfile.settle_state = lambda j, jid: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device"))
refused(one, "no_room", "the disk full at the very last step")
projfile.settle_state = real_state
before = set(os.listdir(jobs.dir))
stop = iter([False] * 8 + [True] * 1000)
try:
    projfile.open_project(jobs, io.BytesIO(one), lambda: next(stop))
    check(False, "a client that goes away stops the opening")
except projfile.pageimport.Stopped:
    check(set(os.listdir(jobs.dir)) == before and not loose(), "a client that goes away stops the opening, nothing left")

# ---------------------------------------------------------------- files nobody should trust
E1 = entries(one)
page1 = f"pages/{P[0]}/"
check(opened(packed(E1)) and True, "(the test's own packing opens)")
refused(b"", "not_project", "an empty file")
refused(b"x" * 5000, "not_project", "another kind of file")
refused(zip_of({"1.png": page_png()}), "not_project", "a renamed .zip or .cbz")
refused(page_png(), "not_project", "a renamed picture")
refused(packed(E1, {"willtoon": "other"}), "not_project", "a zip with another manifest")
for share in (0.001, 0.2, 0.5, 0.99, 0.99999):
    refused(one[:int(len(one) * share)], "not_project" if len(one) * share < 43 else "damaged", f"cut off at {share:.3%}")
for at in (0.3, 0.6, 0.9):
    b = bytearray(one)
    b[int(len(b) * at)] ^= 0x55
    refused(bytes(b), "damaged", f"one byte changed at {at:.0%}")
refused(packed(E1, {"format": 2}), "newer", "a newer format")
newer = {**E1, page1 + "layout.json": b'{"w": "new", "h": 1, "units": []}'}
refused(packed(newer, {"app": "99.0.0"}), "newer", "the same format from a newer version with something unknown in it")
refused(packed(newer), "damaged", "the same without a newer version")
refused(packed(E1, {"later": 1}), "damaged", "something in its list that this version does not know")
refused(packed(E1, {"later": 1, "app": "99.0.0"}), "newer", "the same in a newer version's list")


def long_list(n):
    """The file with n bytes of list: the same one, blanks behind it."""
    es = dict(E1)
    m = json.dumps(json.loads(es.pop("manifest.json"))).encode()
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w") as z:
        for k, b in {"manifest.json": m.ljust(n), **es}.items():
            z.writestr(zipfile.ZipInfo(k), b)
    return f.getvalue()


check(opened(long_list(16 * 1024 * 1024)), "a list of 16 MB opens")
refused(long_list(16 * 1024 * 1024 + 1), "damaged", "a list of one byte more")
made = []
real_json, projfile.json = projfile.json, type("J", (), {"dumps": json.dumps, "loads": staticmethod(lambda s, **kw: made.append(len(s)) or json.loads(s, **kw))})
try:
    for what, read in (("the list", lambda b: projfile.read_manifest(b)), ("any other JSON", lambda b: projfile.read_json(b, projfile._any, "x.json"))):
        try:
            read(b'{"willtoon": "project", "format": 1, "x": [' + b"[]," * 1200000 + b"[]]}")
            got = "read"
        except projfile._Bad:
            got = "refused"
        check(got == "refused" and not made, f"3.6 MB of empty brackets in {what}: refused before a value is made of them ({got}, {made})")
finally:
    projfile.json = real_json
check(opened(packed(E1, {"app": "99.0.0"})), "a newer version's file that holds nothing unknown opens")
check(opened(packed({**E1, "project.json": json.dumps({**json.loads(E1["project.json"]), "later": {"x": 1}}).encode()})),
      "a field this version does not know is no reason to refuse")
refused(packed(E1, method=zipfile.ZIP_DEFLATED), "damaged", "packed entries (a zip bomb needs them)")
for bad in ("../x.png", "/etc/x.png", "pages/../../x.png", f"pages/{P[0]}/../001/out.png", "pages\\001\\out.png", f"pages/{P[0]}/evil.sh",
            f"hist/{P[0]}/s0001.sh", "job.json", f"pages/{P[0]}/src.svg", "pages/009/out.png", f"PAGES/{P[0]}/out.png"):
    refused(packed({**E1, bad: page_png()}), "damaged", f"an entry named {bad}")


def link(zi):
    if zi.filename.endswith("out.png"):
        zi.external_attr = 0o120777 << 16


refused(packed(E1, tweak=link), "damaged", "an entry that is a link")
refused(packed(E1, {"pages": P + ["con"]}), "damaged", "a page named after a device")
refused(packed(E1, {"pages": P + [P[0]]}), "damaged", "a page twice")
refused(packed(E1, {"pages": [f"{k:03d}" for k in range(1, 600)]}), "too_many_pages", "more pages than a project may have")
refused(packed({k: v for k, v in E1.items() if k != page1 + "out.png"}, sums=False), "damaged", "an entry the list names is missing")


def many(n):
    """A file of n pages: one page without steps, n times."""
    es = {k: v for k, v in entries(save(S)).items()}
    p0, q = jobs.pages(S)[0], [f"{k:03d}" for k in range(1, n + 1)]
    own = {k.split("/", 2)[2]: v for k, v in es.items() if k.startswith(f"pages/{p0}/")}
    out = {k: v for k, v in es.items() if not k.startswith(("pages/", "hist/"))}
    pj = json.loads(out["project.json"])
    pj.update(hidden=[], added_used={})
    out["project.json"] = json.dumps(pj).encode()
    for p in q:
        out.update({f"pages/{p}/{k}": v for k, v in own.items()})
    return packed(out, {"pages": q})


most, t0 = projfile.limits(cfg)["pages"], time.time()
full_file = many(most)
G = opened(full_file)
check(len(jobs.pages(G)) == most and entries(save(G)).keys() == entries(full_file).keys(),
      f"the largest project: {most} pages, {len(full_file):,} bytes, opened and saved again in {time.time() - t0:.0f} s")
shutil.rmtree(jobs.path(G))
refused(many(most + 1), "too_many_pages", "one page more than that")
refused(packed({**E1, page1 + "out.png": E1[page1 + "clean.png"]}, sums=False), "damaged", "an entry with another content")
refused(packed({k: v for k, v in E1.items() if k != page1 + "src.png"}), "damaged", "a page without its source")
refused(packed({k: v for k, v in E1.items() if k != "project.json"}), "damaged", "no project.json")
small = copy.deepcopy(cfg)
small["limits"]["max_unpacked_mb"] = 0.01
jobs.cfg = small
refused(one, "too_big", "a file over the size limit")
jobs.cfg = cfg
entry_max, projfile.PAGE_ENTRY_MAX = projfile.PAGE_ENTRY_MAX, 3
try:
    save(A)
    got = "saved"
except projfile.Refused as e:
    got = e.code
projfile.PAGE_ENTRY_MAX = entry_max
check(got == "unreadable", f"a project whose file could not be opened again is refused when it is saved ({got})")


# the longest list a project can have that willtoon.com takes: 200 pages of the longest names it gives, 30 steps on each, every one with a
# saved page of which nothing is the same as before (30 more readings of every page)
sha, step = "f" * 64, ["text.json", "mask_text.png", "mask_bubbles.png", "draw.json", "draw.mul.png", "draw.top.png", "draw.frames.png", "box.json"]
rows = [["project.json", 16 * 1024 * 1024, sha], ["marks.json", 16 * 1024 * 1024, sha]]
for p in [f"{k:03d}-1" for k in range(1, 201)]:
    rows += [[f"pages/{p}/{n}", 2 * 10 ** 8, sha] for n in ["src.jpeg"] + [n for n, _, _ in projfile.PAGE_ENTRIES]] + [[f"hist/{p}/index.json", 10 ** 6, sha]]
    rows += [[f"hist/{p}/{s}.{n}", 2 * 10 ** 7, sha] for s in ["base"] + [f"s{k:04d}" for k in range(1, 31)] for n in step]
    rows += [[f"hist/{p}/{sha}.{'json' if n.endswith('json') else 'png'}", 2 * 10 ** 7, sha] for _ in range(31) for n, _, _ in history.BOX_FILES]
n = len(projfile._dump({**json.loads(E1["manifest.json"]), "files": rows}))
check(len(rows) <= projfile.ENTRIES and n < projfile.MANIFEST_MAX and len(rows) // 200 <= projfile.PAGE_ENTRY_MAX,
      f"the longest list of a project of 200 pages is within the limits ({len(rows):,} entries, {n / 1024 / 1024:.1f} MB)")


def with_json(name, change):
    v = json.loads(E1[name])
    return packed({**E1, name: json.dumps(change(v) or v).encode()})


def put(v, *path):
    *way, last, new = path
    for k in way:
        v = v[k]
    v[last] = new


def drop(v, *path):
    *way, last = path
    for k in way:
        v = v[k]
    del v[last]


tn, ln = page1 + "trans.json", page1 + "layout.json"
for what, name, change in (
        ("a line's text that is a number", tn, lambda v: put(v, "units", k1, "tr", 5)),
        ("a line of 10,001 letters", tn, lambda v: put(v, "units", k1, "tr", "가" * 10001)),
        ("... read, 10,001 letters", ln, lambda v: put(v, "units", 0, "src", "あ" * 10001)),
        ("a page of more than 50,000 letters", ln, lambda v: v["blocks"].extend({**v["blocks"][0], "id": 900 + i, "src": "あ" * 5000} for i in range(10 if v["blocks"][0]["src"] else 11))),
        ("... its translation", tn, lambda v: v["units"].update({str(900 + i): {"tr": "가" * 5000} for i in range(11)})),
        ("a page of 1,001 lines", ln, lambda v: v["units"].extend({**v["units"][0], "id": 900 + i} for i in range(1001 - len(v["units"])))),
        ("a column count that is a text", ln, lambda v: put(v, "units", 0, "columns", "3")),
        ("a reader's first reading that is a number", ln, lambda v: put(v, "blocks", 0, "src_ocr", 5)),
        ("a reader's own reading that is a number", ln, lambda v: put(v, "reader_saw", [{"blocks": [1], "src": 5}])),
        ("... without its blocks", ln, lambda v: put(v, "reader_saw", [{"src": "あ"}])),
        ("... of more than 50,000 letters a page", ln, lambda v: put(v, "reader_saw", [{"blocks": [1], "src": "あ" * 5000}] * 11)),
        ("the letters' place with three numbers", ln, lambda v: put(v, "blocks", 0, "letters", [1, 2, 3])),
        ("a tilt that is a text", ln, lambda v: put(v, "blocks", 0, "angle", "x")),
        ("a font name with markup", tn, lambda v: put(v, "units", k1, "font", "<img src=x>")),
        ("a size out of range", tn, lambda v: put(v, "units", k1, "px", 1e9)),
        ("a line's number that is a path", tn, lambda v: put(v, "units", "../1", {"tr": "x"})),
        *((f"a line under a second name ({name!r}, {file.split('/')[-1]})", file, lambda v, way=way, name=name: put(v, *way, name, {}))
          for file, way in ((tn, ["units"]), (page1 + "fit.json", []))
          for name in ("0" + k1, "\u0661", "\u0967", "1 ", "+1")),
        ("... in an undo step", f"hist/{P[0]}/base.text.json", lambda v: put(v, "trans", "units", "0" + k1, {"tr": "x"})),
        *((f"a line without its {k}", ln, lambda v, k=k: drop(v, "units", 0, k)) for k in ("kind", "blocks", "bubble")),
        ("a page's reading without its blocks", ln, lambda v: drop(v, "blocks")),
        ("a block whose text is null", ln, lambda v: put(v, "blocks", 0, "src", None)),
        *((f"a {what}'s box {where}", ln, lambda v, k=k, box=box: put(v, k, 0, "bbox", [float(x) for x in box(v["w"], v["h"])]))
          for what, k in (("line", "units"), ("block", "blocks")) for where, box in (
              ("from right to left", lambda w, h: (90, 10, 20, 60)), ("from the bottom up", lambda w, h: (20, 60, 90, 10)),
              ("right of the page", lambda w, h: (w + 5, 10, w + 90, 60)), ("below the page", lambda w, h: (20, h + 5, 90, h + 60)),
              ("left of the page", lambda w, h: (-90, 10, -5, 60)), ("above the page", lambda w, h: (20, -60, 90, -5)))),
        ("... in an undo step", f"hist/{P[0]}/base.text.json", lambda v: put(v, "layout", "units", 0, "bbox", [90.0, 10.0, 20.0, 60.0])),
        ("a number of 400 digits in a box", ln, lambda v: put(v, "units", 0, "bbox", [0, 0, 10 ** 400, 9])),
        ("... in a size", tn, lambda v: put(v, "units", k1, "scale", -10 ** 400)),
        ("... in a field this version does not know", tn, lambda v: put(v, "later", 10 ** 400)),
        ("... in project.json", "project.json", lambda v: put(v, "later", 10 ** 400)),
        ("another page size", ln, lambda v: put(v, "w", v["w"] + 1)),
        ("a line's number twice", ln, lambda v: v["units"].append(v["units"][0])),
        ("a box with text in it", ln, lambda v: put(v, "units", 0, "bbox", [0, 0, "9", 9])),
        ("a drawing (SVG) with a script", tn, lambda v: put(v, "units", k1, "look", {
            "v": 1, "by": "user", "t": 1, "for": "x", "region": [0, 0, 50, 50],
            "svg": '<svg xmlns="http://www.w3.org/2000/svg"><script>1</script><text x="1" y="9">x</text></svg>'})),
        ("unknown languages", "project.json", lambda v: put(v, "options", "dst", "xx")),
        ("every page hidden", "project.json", lambda v: put(v, "hidden", P)),
        ("a history position past its steps", f"hist/{P[0]}/index.json", lambda v: put(v, "cursor", 30)),
        ("a step's number twice", f"hist/{P[0]}/index.json", lambda v: put(v, "steps", 1, "id", v["steps"][0]["id"])),
        ("a step of an unknown kind", f"hist/{P[0]}/index.json", lambda v: put(v, "steps", 0, "what", "<b>")),
        ("a page that waits after an edit", f"hist/{P[0]}/index.json", lambda v: put(v, "steps", 0, "wait", True)),
        ("a page that waits: a number", f"hist/{P[0]}/index.json", lambda v: v["steps"][0].update(what="reread", wait=1)),
        ("a page that waits: false", f"hist/{P[0]}/index.json", lambda v: v["steps"][0].update(what="reread", wait=False))):
    refused(with_json(name, change), "damaged", what)
# letter sizes no letters have in a page's report (a file made by hand): the project opens, its files as they came, and what the
# page is given of them is a size it can count with
fn = page1 + "fit.json"
own = json.loads(E1[fn])
fk = next(k for k, v in own.items() if v.get("size"))
shown = lambda jid: next(u["fit"] for u in jobs.detail(jid)["pages"][0]["units"] if str(u["id"]) == fk)   # noqa: E731
was = {k: v for k, v in own[fk].items() if k not in ("made", "as")}
O1 = opened(packed(E1))
check(shown(O1) == was, f"a line's report as the letterer wrote it is given as it is ({was})")
for mad, want in ({"size": 5e-324, "target": 1e6}, (1, 10000)), ({"size": 1e-6, "target": 10 ** 6}, (1, 10000)), ({"size": 10 ** 6, "target": 1e-6}, (10000, 1)), \
        ({"size": -3, "target": 0}, (None, None)), ({"size": 12, "target": 30, "auto": 1e15, "most": "x"}, (12, 30, 10000, None)), ({"size": 30.5, "target": 9, "most": [1]}, (30.5, 9, None)):
    O2 = opened(with_json(fn, lambda v, mad=mad: v[fk].update(mad)))
    got = shown(O2)
    with open(jobs.path(O2, "out", P[0] + "_fit.json"), encoding="utf-8") as fh:
        kept = json.load(fh)[fk]
    check(tuple(got.get(k) for k in mad) == want and None not in got.values() and {**was, **mad} == {k: v for k, v in kept.items() if k not in ("made", "as")},
          f"letter sizes {mad}: opened, the page is given {want} (None: nothing)")
    shutil.rmtree(jobs.path(O2))
shutil.rmtree(jobs.path(O1))
for what, raw in (("a number that is none", b'{"units": {"1": {"px": NaN}}}'), ("JSON nested too deeply", b"[" * 100000 + b"]" * 100000),
                  ("a key twice", b'{"units": {}, "units": {}}'), ("broken JSON", b'{"units": '), ("not UTF-8", b'{"units": {"1": {"tr": "\xff"}}}')):
    refused(packed({**E1, tn: raw}), "damaged", what)
w, h = Image.open(io.BytesIO(E1[page1 + "out.png"])).size
for what, name, raw in (("a finished page of another size", "out.png", pic(w=10, h=10)), ("a finished page that is a JPEG", "out.png", pic(w=w, h=h, fmt="JPEG")),
                        ("a cleaned page cut off", "clean.png", E1[page1 + "clean.png"][:-30]), ("a mask that is text", "mask_text.png", b"hello"),
                        ("a source that is no picture", "src.png", b"<svg/>"), ("a drawing layer of another size", "draw.mul.png", pic(w=9, h=9, mode="RGBA", color=(0, 0, 0, 0)))):
    refused(packed({**E1, page1 + name: raw}), "damaged", what)
for name in ("mask_text.png", "mask_bubbles.png"):
    refused(packed({k: v for k, v in E1.items() if k != page1 + name}), "damaged", f"a page that was read without its {name}")
    refused(packed({**E1, page1 + name: pic(w=w, h=h, mode="RGB")}), "damaged", f"a {name} with three numbers a pixel")
half = {"half a source page that was read": E1[page1 + "src.png"][:len(E1[page1 + "src.png"]) // 2], "... a JPEG": pic(w=w, h=h, fmt="JPEG")}
half["... a JPEG"] = half["... a JPEG"][:len(half["... a JPEG"]) * 2 // 3]
for what, raw in half.items():
    refused(packed({**{k: v for k, v in E1.items() if k != page1 + "src.png"}, page1 + ("src.jpg" if "JPEG" in what else "src.png"): raw}), "damaged", what)
rec = next(n for n in E1 if n.endswith(".box.json"))
for what, change in (("a saved page of another step", lambda v: put(v, "t", 1.0)), ("a saved page whose content is not there", lambda v: put(v, "pre", "out.png", "0" * 64)),
                     ("a saved page of an older kind", lambda v: put(v, "v", 1)),
                     ("a saved page that was read without its masks", lambda v: (put(v, "pre", "mask_text.png", None), put(v, "post", "mask_text.png", None)) and None),
                     ("a saved page said to be the whole one before a quote, of a step that does not wait", lambda v: put(v, "whole", True))):
    refused(with_json(rec, change), "damaged", what)
refused(packed({**E1, f"hist/{P[0]}/{'a' * 64}.png": page_png()}), "damaged", "a content under a false name")
refused(packed({**E1, f"hist/{P[0]}/s0099.text.json": b'{"layout": null, "trans": null}'}), "damaged", "files of a step the list does not have")
big = json.loads(E1["project.json"])
big["options"].update(font="no-such-font", model="", ocr="no-such-reader", size=9, direction="x", honorifics="later")
N, notes = projfile.open_project(jobs, io.BytesIO(packed({**E1, "project.json": json.dumps(big).encode()})))
check(notes == ["font", "model"] and jobs.read(N)["options"]["font"] and jobs.read(N)["options"]["size"] != 9,
      f"a font or a reader this server does not have: its usual one, said ({notes})")
evil = json.loads(E1["project.json"])
evil.update(id="../../x", state="done", error="<b>", uploads=["/etc/passwd"], urls=["http://127.0.0.1/"], timings={"x": 1})
V = jobs.read(opened(packed({**E1, "project.json": json.dumps(evil).encode()})))
check(not V["uploads"] and not V["urls"] and not V["error"] and V["id"] != "../../x" and not V["timings"],
      "nothing but the fields on the list is taken from project.json")
projfile.sweep(jobs.user_dir)
os.makedirs(os.path.join(jobs.user_dir, "opening-abc.tmp", "project"))
projfile.sweep(jobs.user_dir)
check(not loose(), "a work folder a stopped app left goes at the next start")


# ---------------------------------------------------------------- the routes
async def routes():
    rc = make_cfg(root + "_srv", fake.url, features={"project_file": True})
    app = server.make_app(rc)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    j = app["jobs_for"]("local")
    j.poll = 0.1
    bin_ = {"Content-Type": "application/octet-stream"}
    async with aiohttp.ClientSession() as s:
        async with s.get(base + "/api/info") as r:
            info = await r.json()
        check("project" in info["exports"] and info["features"]["project_file"] is True, "the switch on: /api/info says so")
        async with s.post(base + "/api/projects/open", data=one, headers=bin_) as r:
            a = await r.json()
            check(r.status == 200 and a["notes"] == [], f"POST …/open answers the new project ({r.status} {a})")
        async with s.get(f"{base}/api/projects/{a['id']}/download?what=project&link=1") as r:
            got = await r.read()
            check(r.status == 200 and got == one and ".willtoon" in r.headers["Content-Disposition"],
                  f"GET …/download?what=project gives the same file ({r.headers.get('Content-Disposition', '')[:60]})")
        async with s.post(f"{base}/api/projects/{a['id']}/history/{P[0]}/undo", json={}) as r:
            check(r.status == 200, f"↶ on the opened project by the route ({r.status})")
        async with s.post(base + "/api/projects/open", data=zip_of({"1.png": b"x"}), headers=bin_) as r:
            e = await r.json()
            check(r.status == 400 and e["code"] == "not_project", f"a wrong file: {e}")
        async with s.post(base + "/api/projects/open", data=one, headers={"Content-Type": "text/plain"}) as r:
            check(r.status == 415, f"another content type: {r.status}")
        async with s.post(base + "/api/projects/open", data=one, headers={**bin_, "Origin": "https://example.com"}) as r:
            check(r.status == 403, f"another site's page: {r.status}")
        # a client that goes away while it sends: nothing stays
        before = set(os.listdir(j.dir))
        rd, wr = await asyncio.open_connection("127.0.0.1", site._server.sockets[0].getsockname()[1])
        wr.write(f"POST /api/projects/open HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/octet-stream\r\n"
                 f"Content-Length: {len(one)}\r\n\r\n".encode() + one[:len(one) // 2])
        await wr.drain()
        wr.close()
        await asyncio.sleep(1.5)
        check(set(os.listdir(j.dir)) == before and not loose(j), "the connection lost while sending: nothing left")
    await runner.cleanup()
    off = make_cfg(root + "_off", fake.url, features={"project_file": False})
    app = server.make_app(off)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    async with aiohttp.ClientSession() as s:
        async with s.get(base + "/api/info") as r:
            info = await r.json()
        async with s.post(base + "/api/projects/open", data=one, headers=bin_) as r:
            shut = r.status
        async with s.get(base + "/api/projects/x/download?what=project") as r:
            shut2 = r.status
    check("project" not in info["exports"] and shut == 404 and shut2 == 400 and app["jobs_for"]("local").keeper is None,
          f"the switch off: no route, no kind, no saved pages kept ({shut}, {shut2})")
    await runner.cleanup()


asyncio.run(routes())
for d in ("_srv", "_off"):
    shutil.rmtree(root + d, ignore_errors=True)
jobs.shutdown()
check.done()
