# SPDX-License-Identifier: AGPL-3.0-only
"""Legacy stored data (before the 12-08 rename of "chapter" to "project"): a library made earlier keeps its folders in
`chapters/` and its favorites / orders files under the key "chapters". New code reads them where they are, writes new
projects to `projects/` and the stored key "projects", and never moves old data by itself. Made-up ids and pages only.
Usage: <python> tests/test_legacy_stored.py"""
import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
from tests.fake_llm import Check, make_cfg, page_png, tmp_root  # noqa: E402
from transapp import headless, store  # noqa: E402

check = Check()
root = tmp_root("legacy_")
cfg = make_cfg(root, "http://127.0.0.1:9")
user_dir = os.path.join(root, "data", "users", "u-1")
pages = []
for n in (1, 2):
    p = os.path.join(root, f"p{n:02d}.png")
    with open(p, "wb") as f:
        f.write(page_png(label=str(n)))
    pages.append(p)

log = lambda *a: None   # noqa: E731
# ---- an old library: made with the app, then its folder moved to the old name (what a library of 12-07 looks like)
with headless.Session(cfg, user="u-1", log=log) as s:
    old1 = s.new(pages, {"src": "ja", "dst": "en"}, title="made-up one", jid="20261101-000001_aaaaaa")
    old2 = s.new(pages, {"src": "ja", "dst": "en"}, title="made-up two", jid="20261101-000002_bbbbbb")
    check(s.dir(old1).startswith(os.path.join(user_dir, "projects")), "a new project is made in projects/")
os.rename(os.path.join(user_dir, "projects"), os.path.join(user_dir, "chapters"))
check(sorted(os.listdir(os.path.join(user_dir, "chapters"))) == [old1, old2] and not os.path.exists(os.path.join(user_dir, "projects", old1)),
      "set-up: the library sits in chapters/ only")

with headless.Session(cfg, user="u-1", log=log) as s:
    j = s.jobs
    check(sorted(x["id"] for x in j.list()) == [old1, old2], "the old library is listed")
    check(j.read(old1)["title"] == "made-up one", "an old project is read (job.json)")
    check(j.path(old1) == os.path.join(user_dir, "chapters", old1) and s.dir(old1) == j.path(old1), "its path is where it is")
    check(j.pages(old1) == ["001", "002"] and j.detail(old1)["id"] == old1, "its pages and detail open")
    check(j.list()[0]["n_pages"] == 2, "list counts its pages")
    # a new project goes to projects/, next to the old ones
    new = s.new(pages, {"src": "ja", "dst": "en"}, title="made-up new", jid="20261201-000003_cccccc")
    check(s.dir(new) == os.path.join(user_dir, "projects", new) and os.path.isdir(s.dir(new)), "a new project is made in projects/")
    check([x["id"] for x in j.list()] == [new, old2, old1], "old and new are listed together, newest first")
    # an id that exists in the old folder cannot be made again
    try:
        s.new(pages, {"src": "ja", "dst": "en"}, jid=old1)
        check(False, "an id of the old folder is taken")
    except ValueError:
        check(True, "an id of the old folder is taken")
    check(not os.path.exists(os.path.join(user_dir, "projects", old1)), "…and nothing was made for it in projects/")
    # both folders hold an id (after a copy into projects/): projects/ wins, one row
    import shutil
    shutil.copytree(os.path.join(user_dir, "chapters", old2), os.path.join(user_dir, "projects", old2))
    with open(os.path.join(user_dir, "projects", old2, "job.json"), encoding="utf-8") as f:
        jj = json.load(f)
    jj["title"] = "made-up two (copy)"
    with open(os.path.join(user_dir, "projects", old2, "job.json"), "w", encoding="utf-8") as f:
        json.dump(jj, f)
    rows = [x for x in j.list() if x["id"] == old2]
    check(len(rows) == 1 and rows[0]["title"] == "made-up two (copy)" and j.path(old2) == os.path.join(user_dir, "projects", old2),
          "an id in both folders: one row, projects/ wins")
    # delete removes the project from both, so a left-over twin does not come back
    j.delete(old2)
    check(not os.path.exists(os.path.join(user_dir, "projects", old2)) and not os.path.exists(os.path.join(user_dir, "chapters", old2))
          and old2 not in [x["id"] for x in j.list()], "delete removes the project from projects/ and chapters/")
    j.delete(old1)
    check(os.path.isdir(os.path.join(user_dir, "chapters")) and old1 not in [x["id"] for x in j.list()],
          "delete of an old project; the old folder itself stays")
    # an id that is no id, a missing one
    try:
        j.read("20990101-000000_none")
        check(False, "an unknown id is refused")
    except FileNotFoundError:
        check(True, "an unknown id is refused")

# ---- an old library with only a stray file and an empty folder in chapters/ must not break the list
os.makedirs(os.path.join(user_dir, "chapters", "empty-folder"), exist_ok=True)
with open(os.path.join(user_dir, "chapters", "stray.txt"), "w") as f:
    f.write("x")
with headless.Session(cfg, user="u-1", log=log) as s:
    check([x["id"] for x in s.jobs.list()] == [new], "a stray file and an empty folder in chapters/ are no projects")

# ---- ★ favorites and ✋ orders written before the rename: key "chapters"
st = store.Store(cfg, "u-2")
os.makedirs(st.dir, exist_ok=True)
with open(os.path.join(st.dir, "favorites.json"), "w", encoding="utf-8") as f:
    json.dump({"chapters": {"A": 3.0, "B": 2.0}}, f)
with open(os.path.join(st.dir, "orders.json"), "w", encoding="utf-8") as f:
    json.dump({"chapters": ["b", "a"]}, f)
check(st.favorites.all()[store.KIND] == {"A": 3.0, "B": 2.0}, "old favorites.json (key chapters) is read")
check(st.orders.all()[store.KIND] == ["b", "a"], "old orders.json (key chapters) is read")
st.favorites.set("C", True)
st.orders.set(["a", "b", "c"])
with open(os.path.join(st.dir, "favorites.json"), encoding="utf-8") as f:
    fav = json.load(f)
with open(os.path.join(st.dir, "orders.json"), encoding="utf-8") as f:
    ordr = json.load(f)
check(set(fav) == {"projects"} and set(fav["projects"]) == {"A", "B", "C"}, "after a change favorites.json is written with the key projects (nothing lost)")
check(ordr == {"projects": ["a", "b", "c"]}, "…and orders.json too")
check(st.favorites.all()[store.KIND].keys() == {"A", "B", "C"} and st.orders.all()[store.KIND] == ["a", "b", "c"], "files with the new key are read")
with open(os.path.join(st.dir, "favorites.json"), "w", encoding="utf-8") as f:
    json.dump({"projects": {"N": 1.0}, "chapters": {"OLD": 9.0}}, f)
check(list(st.favorites.all()[store.KIND]) == ["N"], "both keys in one file: the new key wins")
st.favorites.drop("N")
with open(os.path.join(st.dir, "favorites.json"), encoding="utf-8") as f:
    check(json.load(f) == {"projects": {}}, "drop writes the new key")

check.done()
