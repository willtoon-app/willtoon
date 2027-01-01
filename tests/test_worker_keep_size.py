# SPDX-License-Identifier: AGPL-3.0-only
"""A page lettered again after an edit (TRANSAPP_KEEP_SIZES names it): a line nobody changed keeps its letter size, also
when the line above it took more or less room; smaller only where that size no longer fits, and its own size again as soon
as there is room; a line whose words, size, font, frame or panel changed is planned as on a first lettering; nothing
changed = the same picture byte for byte; a page that is not named is lettered as before; another size of a line that kept
its size counts from that size, and the page's own sums (web/lines.js) say what comes; a line put back as it was has the size
it had there. Made-up pages, CPU only. Run:
python tests/test_worker_keep_size.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402
import pagekit  # noqa: E402
from PIL import Image  # noqa: E402
from pagekit import Checker  # noqa: E402

os.environ["TRANSAPP_MODELS"] = os.path.join(pagekit.SCRATCH, "no_models")
from transapp.worker import typeset as ts  # noqa: E402

check = Checker()
KEEP = "TRANSAPP_KEEP_SIZES"


def picture(job):
    with open(os.path.join(job, "out", "001.png"), "rb") as f:
        return f.read()


def letter(job, units, edit=True, env=None):
    """-> (the page's report, its picture). edit: True = after an edit, {page: ids} = that edit changed these lines"""
    pagekit.write_trans(job, units)
    os.environ[KEEP] = env if env is not None else json.dumps({"001": None} if edit is True else edit or {})
    try:
        ts.typeset(job, ["001"])
    finally:
        os.environ.pop(KEEP)
    return pagekit.read_fit(job), picture(job)


def remembered(job, uid):
    """The size this line keeps at 100 % against the plan (out/<page>_facts.json `kept`), or None."""
    with open(os.path.join(job, "out", "001_facts.json"), encoding="utf-8") as f:
        kept = json.load(f).get("kept") or {}
    return kept.get(pagekit.read_fit(job)[uid].get("as"))


def near(shows, gets, v):
    """The page shows what comes: a smaller size to the pixel; a larger one within 1 px (the letterer tries every second size over 40 px)."""
    return abs(shows - gets) <= (v > 1)


def shown(r, v):
    """What the page shows for a line (its report r) at the scale v before 💾 Apply: web/lines.js lnFit / lnSizeAt."""
    was, aim, one = r.get("scale") or 1, r["target"], r.get("auto") or r["size"]
    if v <= 1:
        return max(9, int(one * v + 0.5))
    top = max(aim + 1, round(aim * v))
    return min(r["most"], min(top, r["size"]) if v < was else top)


def change(units, uid, **kw):
    return {k: {**v, **(kw if k == uid else {})} for k, v in units.items()}


def two_captions(name, size=1.2, gap=2):
    """Two plain captions close under each other: what the upper one's letters take, the lower one has not."""
    job = pagekit.new_job(name, {"src": "ko", "dst": "en", "size": size, "font": "en_comic"})
    pagekit.six_balloons(W=1000, H=1400, src="ko", src_text="안녕하세요 반가워요").write(job, "002")   # (the project's normal size)
    p = pagekit.Page(1060, 1000, "ko")
    a = p.caption([55, 64, 285, 162], src="가나다라마", vertical=False)
    b = p.caption([62, 162 + gap, 641, 218 + gap], src="가나다라마바사아자차카타", vertical=False)
    p.write(job)
    return job, a, b, {a: {"tr": "A few days later,"}, b: {"tr": "Returning to the old park"}}


LONG = "Some days later, once more in the old park"

# ------------------------------------------------------------------ the neighbour changes, the line does not
job, a, b, base = two_captions("keep_a")
first, pic0 = letter(job, base, edit=False)
again, pic1 = letter(job, base)
check(pic0 == pic1 and first == again, "nothing changed: the same picture byte for byte, the same report")
longer, pic2 = letter(job, change(base, a, tr=LONG))
check(longer[a]["size"] < first[a]["size"], f"(the upper caption's longer words are set smaller: {first[a]['size']} -> {longer[a]['size']})")
check(longer[b]["size"] == first[b]["size"] and longer[b]["lines"] == first[b]["lines"],
      f"the lower caption, unchanged, keeps its size ({first[b]['size']} -> {longer[b]['size']})")
_, pic3 = letter(job, change(base, a, tr=LONG))
check(pic2 == pic3, "lettered once more without a change: the same picture")
_, pic3 = letter(job, change(base, a, tr=LONG), edit=False)
check(pic2 == pic3, "… also when the page is lettered for another reason than an edit")
back, pic4 = letter(job, base)
check(pic4 == pic0, "the old words typed again: the first picture")
empty, _ = letter(job, change(base, a, tr=""))
check(empty[b]["size"] == first[b]["size"], f"the upper caption taken away: the lower one keeps its size ({empty[b]['size']})")

# ------------------------------------------------------------------ a drawn line runs through a line's place (typeset.own_side)
def crossed(name, x=340):
    job = pagekit.new_job(name, {"src": "ko", "dst": "en", "font": "en_comic"})
    p = pagekit.Page(1000, 900, "ko")
    p.panels = [[10, 10, 990, 890]]
    c = p.caption([300, 200, 560, 380], src="가나다라마", vertical=False)
    p.dr.line((x, 150, x + 20, 440), fill="black", width=4)
    d = p.balloon(500, 680, 130, 110, src="가나다라마")
    p.write(job)
    return job, c, d, {c: {"tr": "PUEDES ENCONTRAR EL VOLUMEN"}, d: {"tr": "HELLO THERE"}}


job1, c, d, base1 = crossed("keep_side_old")
rule, ts.own_side = ts.own_side, lambda clean, own, margin, need: own   # (a page lettered before there was that rule)
old, _ = letter(job1, base1, edit=False)
ts.own_side = rule
now, _ = letter(job1, change(base1, d, tr="GOOD EVENING"))
check(old[c]["area"][0] < 340 and "side" not in old[c] and now[c] == old[c], f"lettered across the line before: it stays as it is while another line changes ({old[c]} -> {now[c]})")
new, _ = letter(job1, change(base1, c, tr="PUEDES ENCONTRAR EL LIBRO"))
check(new[c]["area"][0] > 340 and new[c].get("side") is True, f"its own words changed: they keep to their side of the line ({new[c]})")
job1, c, d, base1 = crossed("keep_side_new")
one, _ = letter(job1, base1, edit=False)
two, _ = letter(job1, change(base1, d, tr="GOOD EVENING"))
check(one[c]["area"][0] > 340 and one[c].get("side") is True and two[c] == one[c], f"on its side from the start: it stays there ({one[c]} -> {two[c]})")
for scale in (1.4, 0.8, 1.0):
    got, _ = letter(job1, change(base1, c, scale=scale))
    check(got[c].get("side") is True and got[c]["area"][0] > 340, f"... and with another size of its own ({scale}: {got[c]})")
job1, c, d, said = crossed("keep_side_least", 385)   # (the line nearer to the middle, a long word: small letters beside it)
said = change(said, c, tr="NOTWITHSTANDING ALL THAT")
one, _ = letter(job1, said, edit=False)
two, _ = letter(job1, change(said, d, tr="GOOD EVENING"))
check(one[c]["area"][0] < 385 and "side" not in one[c] and two[c] == one[c], f"across the line for the size of its letters: it stays there too ({one[c]} -> {two[c]})")

# ------------------------------------------------------------------ a head beside a line's place (typeset.clear_of)
def headed(name):
    job = pagekit.new_job(name, {"src": "ja", "dst": "en", "font": "en_comic"})
    p = pagekit.Page(1000, 900, "ja")
    p.panels = [[10, 10, 990, 890]]
    c = p.caption([300, 200, 352, 380], src="あいうえおか")
    p.dr.ellipse((356, 190, 560, 420), fill="black")
    d = p.balloon(500, 680, 130, 110)
    p.write(job)
    return job, c, d, {c: {"tr": "THE TIN KITE HAS A TAIL."}, d: {"tr": "HELLO THERE"}}


def on_it(job):
    """How many of the new letters' pixels stand on the head."""
    was, now = (np.asarray(Image.open(os.path.join(job, k, "001.png")).convert("L")).astype(int) for k in ("clean", "out"))
    return int(((was < 60) & (now > 120))[190:420, 356:560].sum())


job1, c, d, base1 = headed("keep_head_old")
rule, ts.clear_of = ts.clear_of, lambda *a: None   # (a page lettered before there was that rule)
old, _ = letter(job1, base1, edit=False)
ts.clear_of = rule
now, _ = letter(job1, change(base1, d, tr="GOOD EVENING"))
check(on_it(job1) > 100 and "clear" not in old[c] and now[c] == old[c], f"lettered over the head before: it stays as it is while another line changes ({old[c]} -> {now[c]})")
new, _ = letter(job1, change(base1, c, tr="THE TIN KITE HAS A BELL."))
check(on_it(job1) == 0 and new[c].get("clear"), f"its own words changed: they stand beside the head ({new[c]})")
job1, c, d, base1 = headed("keep_head_new")
one, _ = letter(job1, base1, edit=False)
two, _ = letter(job1, change(base1, d, tr="GOOD EVENING"))
check(on_it(job1) == 0 and one[c].get("clear") and two[c] == one[c], f"beside the head from the start: it stays there ({one[c]} -> {two[c]})")
for scale in (1.4, 0.8, 1.0):
    got, _ = letter(job1, change(base1, c, scale=scale))
    check(got[c].get("clear") == one[c]["clear"] and on_it(job1) == 0, f"... and with another size of its own ({scale}: {got[c]})")

# ------------------------------------------------------------------ what a first lettering does is as before
job2, a, b, base = two_captions("keep_b")
fresh, _ = letter(job2, change(base, a, tr=LONG), edit=False)
check(fresh[b]["size"] > first[b]["size"] and remembered(job2, b) is None,
      f"a first lettering plans freely ({fresh[b]['size']}, not {first[b]['size']})")
free, _ = letter(job2, base, edit=False)
check(free[b]["size"] == first[b]["size"], "a page nobody named is lettered as before, whatever the last report says")

# ------------------------------------------------------------------ smaller only where it no longer fits, and back
job3, a, b, base = two_captions("keep_c", 1.5, 11)
big, _ = letter(job3, change(base, a, tr=""), edit=False)
tight, _ = letter(job3, change(base, a, tr=LONG))
check(tight[b]["size"] < big[b]["size"] and remembered(job3, b) == big[b]["size"],
      f"the upper caption takes its room: the lower one is set smaller, its own size is remembered ({big[b]['size']} -> {tight[b]['size']})")
part, _ = letter(job3, base)
check(tight[b]["size"] < part[b]["size"] < big[b]["size"] and remembered(job3, b) == big[b]["size"],
      f"a little more room: as large as fits, never larger than its own size ({part[b]['size']})")
wide, _ = letter(job3, change(base, a, tr=""))
check(wide[b]["size"] == big[b]["size"], f"room again: its own size again ({wide[b]['size']})")

# ------------------------------------------------------------------ a changed line is free
job4, a, b, base = two_captions("keep_d")
letter(job4, base, edit=False)
kept, _ = letter(job4, change(base, a, tr=LONG))
new, _ = letter(job4, change(change(base, a, tr=LONG), b, tr="Back at the old park"))
check(kept[b]["size"] == first[b]["size"] and new[b]["size"] == fresh[b]["size"] and remembered(job4, b) is None,
      f"new words: planned as on a first lettering ({new[b]['size']})")
j, a, b, base = two_captions("keep_e")
letter(j, base, edit=False)
got, _ = letter(j, change(change(base, a, tr=LONG), b, font="en_condensed"))
j2, *_ = two_captions("keep_f")
want, _ = letter(j2, change(change(base, a, tr=LONG), b, font="en_condensed"), edit=False)
check(got[b]["size"] == want[b]["size"], f"its font changed: planned as on a first lettering ({got[b]['size']})")
j, a, b, base = two_captions("keep_g")
letter(j, base, edit=False)
framed, _ = letter(j, change(base, b, box=[60, 400, 640, 520]))
check(framed[b]["mode"] == "user" and "as" not in framed[b], "a hand frame has its own way")
unframed, _ = letter(j, base)
check(unframed[b]["size"] == first[b]["size"], "the frame taken away again: its size as before")

# ------------------------------------------------------------------ a project lettered by an earlier version: no marks yet
def unmarked(job, uid=None, **kw):
    path = os.path.join(job, "out", "001_fit.json")
    with open(path, encoding="utf-8") as f:
        rep = {k: {x: y for x, y in v.items() if x not in ("as", "auto", "most")} for k, v in json.load(f).items()}
        rep.get(str(uid), {}).update(kw)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rep, f)
    facts = path.replace("_fit", "_facts")
    with open(facts, encoding="utf-8") as f:
        got = json.load(f)
    got.pop("kept", None)
    with open(facts, "w", encoding="utf-8") as f:
        json.dump(got, f)


# ------------------------------------------------------------------ the line's own letter size (its `scale`) beside that
job, a, b, base = two_captions("keep_small")
small = change(base, b, scale=0.8)
f0, p0 = letter(job, small, edit=False)
runs = [letter(job, small) for _ in range(3)]
check(all(p == p0 for _, p in runs), f"a line at 80 %, nothing changed, lettered again three times: the same picture ({f0[b]['size']} -> {[f[b]['size'] for f, _ in runs]})")
runs = [letter(job, change(small, a, tr=t))[0][b] for t in (LONG, "A few days later,", LONG)]
check(all((r["size"], r["auto"]) == (f0[b]["size"], f0[b]["auto"]) for r in runs),
      f"… the line above it changed three times: it keeps its size, and the size it has at 100 % ({f0[b]['size']} of {f0[b]['auto']} -> {[(r['size'], r['auto']) for r in runs]})")
unmarked(job)
with open(os.path.join(job, "out", "001_fit.json"), encoding="utf-8") as f:
    old = json.load(f)[str(b)]["size"]
runs = [letter(job, change(small, a, tr=t), edit={"001": [str(a)]})[0][b] for t in ("A few days later,", LONG)]
check(all(r["size"] == old and "auto" not in r for r in runs), f"… a page lettered by an earlier version: the size it had there ({old} -> {[r['size'] for r in runs]})")

STEPS = (0.6, 0.8, 0.95, 1.05, 1.2, 1.5, 2.0)


def steps(name, size, gap, before, after):
    """Two captions, the upper one's words `before`, then `after`: the lower one keeps its size -> its report, and what every
    other size of it gives: {scale: (what the page shows, the size it gets)}"""
    out = {}
    for v in STEPS:
        job, a, b, base = two_captions(name, size, gap)
        letter(job, change(base, a, tr=before), edit=False)
        now = change(base, a, tr=after)
        kept, pic = letter(job, now)
        got, _ = letter(job, change(now, b, scale=v))
        out[v] = shown(kept[b], v), got[b]["size"]
        back, pic1 = letter(job, now)
        if pic1 != pic:
            out[v] += (f"back at 100 %: {back[b]['size']} px, another picture",)
    return kept[b], out


r, got = steps("keep_steps", 1.2, 2, "A few days later,", LONG)
check(r["size"] == first[b]["size"] < r["most"], f"a line that kept its size though it has room: the report says it can be larger ({r['size']}, at most {r['most']} px)")
check(all(near(*x[:2], v) for v, x in got.items()), f"… another size of it counts from the size it kept: the page shows what comes ({got})")
check(all((x[1] < r["size"]) == (v < 1) and x[1] != r["size"] for v, x in got.items()), "… smaller is smaller and larger is larger, at every step")
check(all(len(x) == 2 for x in got.values()), f"… and back at 100 % it is the page it was ({[x[2:] for x in got.values()]})")
r, got = steps("keep_full", 1.5, 11, "", LONG)
check(r["size"] == r["most"] < r["target"], f"a line set smaller for want of room is full, and the report says so ({r['size']}, at most {r['most']}, its own size {r['target']} px)")
check(all(near(*x[:2], v) and x[1] <= r["size"] for v, x in got.items()) and got[2.0][1] == r["size"], f"… larger sizes leave it as it is, smaller ones count from what it has ({got})")
check(all(len(x) == 2 for x in got.values()), f"… back at 100 %: the page it was ({[x[2:] for x in got.values()]})")

# a line at 150 % that filled its room, and has more of it now: it stays, and no smaller percent makes it larger
job, a, b, base = two_captions("keep_large")
large = change(base, b, scale=1.5)
f0, p0 = letter(job, large, edit=False)
now = change(large, a, tr="")
f1, p1 = letter(job, now)
check(f1[b]["size"] == f0[b]["size"] < f0[b]["target"] and f1[b]["most"] > f1[b]["size"], f"a line at 150 % in its room ({f0[b]['size']} px, its own size {f0[b]['target']}), then with more: it keeps its size, and could be larger ({f1[b]['size']}, at most {f1[b]['most']})")
for v in (1.4, 1.1, 1.0, 0.9, 1.6, 2.0):
    letter(job, now)
    f2, _ = letter(job, change(now, b, scale=v if v != 1 else None))
    check(near(shown(f1[b], v), f2[b]["size"], v) and (f2[b]["size"] <= f1[b]["size"] if v < 1.5 else f2[b]["size"] >= f1[b]["size"]),
          f"… then {v * 100:.0f} %: {f2[b]['size']} px, as the page shows ({shown(f1[b], v)})")
    f3, p3 = letter(job, now)
    check(p3 == p1, f"… and back at 150 %: the page it was ({f3[b]['size']})")

# ------------------------------------------------------------------ taken back (↶): the page as it was
for name, kw in (("other words", {"tr": "Back at the old park"}), ("no words", {"tr": ""}), ("kept as drawn", {"keep": True}), ("another font", {"font": "en_condensed"}),
                 ("another size", {"scale": 0.8}), ("a larger size", {"scale": 1.4}), ("a frame", {"box": [60, 400, 640, 520]}), ("moved", {"box": [60, 400, 640, 520], "px": 30})):
    job, a, b, base = two_captions("keep_undo")
    f0, p0 = letter(job, base, edit=False)
    s1 = change(base, a, tr=LONG)
    f1, p1 = letter(job, s1)
    letter(job, change(s1, b, **kw))
    letter(job, change(change(s1, b, **kw), a, tr="A day later,"))
    letter(job, change(s1, b, **kw))
    f2, p2 = letter(job, s1)
    f3, p3 = letter(job, base)
    check(p2 == p1 and p3 == p0, f"the lower caption gets {name}, and that is taken back step by step: each page as it was ({f1[b]['size']} -> {f2[b]['size']}, {f0[b]['size']} -> {f3[b]['size']})")

job, a, b, base = two_captions("keep_again")
letter(job, change(base, a, tr=""), edit=False)
f1, _ = letter(job, change(base, a, tr=LONG))
f2, _ = letter(job, change(base, a, tr=""))
os.remove(os.path.join(job, "out", "001_fit.json"))
f3, _ = letter(job, change(base, a, tr="A few days later,"), edit=False)
check(f3[b]["size"] == first[b]["size"] and remembered(job, b) is None, f"a page translated again as a whole (its report is gone): a first lettering, no size of before ({f3[b]['size']})")

j, a, b, base = two_captions("keep_old")
letter(j, base, edit=False)
unmarked(j)
got, _ = letter(j, change(base, a, tr=LONG), edit={"001": [str(a)]})
check(got[b]["size"] == first[b]["size"] and got[b].get("as"), f"an old report: the edit says which line it changed, the other keeps its size ({got[b]['size']})")
letter(j, base, edit=False)
unmarked(j)
got, _ = letter(j, change(change(base, a, tr=LONG), b, tr="Back at the old park"), edit={"001": [str(a), str(b)]})
check(got[b]["size"] == fresh[b]["size"], f"… and a line it changed is planned freely ({got[b]['size']})")
letter(j, base, edit=False)
unmarked(j)
got, _ = letter(j, change(base, a, tr=LONG))
check(got[b]["size"] == fresh[b]["size"], "… nobody can say what changed: planned freely")
letter(j, base, edit=False)
unmarked(j, b, font="en_serif")
got, _ = letter(j, change(base, a, tr=LONG), edit={"001": [str(a)]})
check(got[b]["size"] == fresh[b]["size"], "… it stood in another font there: planned freely")
letter(j, change(base, b, box=[60, 400, 640, 520]), edit=False)
unmarked(j)
got, _ = letter(j, base, edit={"001": []})
check(got[b]["size"] == first[b]["size"], "… a report of a hand frame is no planned size")

# ------------------------------------------------------------------ speech balloons and columns
job = pagekit.new_job("keep_balloons", {"src": "ja", "dst": "en"})
p = pagekit.six_balloons(W=1000, H=1400)
p.write(job)
talk = {1: {"tr": "HELLO THERE, FRIEND!"}, 2: {"tr": "FINE, THANKS."}, 3: {"tr": "WHAT A LOVELY DAY."}, 4: {"tr": "OKAY."},
        5: {"tr": "UNBELIEVABLY COMPLICATED ARRANGEMENTS, EVERYWHERE."}, 6: {"tr": "SEE YOU."}}
f0, p0 = letter(job, talk, edit=False)
f1, p1 = letter(job, talk)
check(p0 == p1, "balloons: nothing changed, the same picture")
f2, _ = letter(job, change(talk, 2, tr="FINE, THANKS, AND HOW ARE YOU AND ALL OF YOUR FRIENDS TODAY?"))
check(all(f2[k] == f0[k] for k in f0 if k != 2), "balloons: one line changed, every other report is the same")
job = pagekit.new_job("keep_columns", {"src": "ko", "dst": "ja"})
p = pagekit.six_balloons(W=1000, H=1400, src="ko", src_text="안녕하세요 반가워요")
p.write(job)
talk = {1: {"tr": "こんにちは、はじめまして"}, 2: {"tr": "よろしく"}, 3: {"tr": "うん"}, 4: {"tr": "はい"}, 5: {"tr": "いいえ"}, 6: {"tr": "またね"}}
f0, p0 = letter(job, talk, edit=False)
f1, p1 = letter(job, talk)
f2, _ = letter(job, change(talk, 1, tr="こんにちは"))
check(p0 == p1 and all(f2[k] == f0[k] for k in f0 if k != 1), "Japanese columns: the same")

# ------------------------------------------------------------------ odd values are no reason to fail
job, a, b, base = two_captions("keep_odd")
letter(job, base, edit=False)
for v in ("", "no list", "{}", "[1, null]", '["001"]', '{"002": null}', '{"001": "x"}', '{"001": [null, [], {}]}'):
    got, pic = letter(job, base, env=v)
    check(pic == pic0, f"{KEEP}={v!r}: lettered as before")
path = os.path.join(job, "out", "001_facts.json")
for v in ("x", -5, 10 ** 9, None, [1], True, "all"):
    with open(path, encoding="utf-8") as f:
        rep = json.load(f)
    rep["kept"] = {got[b]["as"]: v} if v != "all" else v
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rep, f)
    got, _ = letter(job, base)
    check(0 < got[b]["size"] <= 200, f"a report with the size {v!r}: still lettered ({got[b]['size']})")
with open(path, encoding="utf-8") as f:
    rep = json.load(f)
rep["kept"] = {f"{i:012x}": 20 for i in range(3000)}
with open(path, "w", encoding="utf-8") as f:
    json.dump(rep, f)
letter(job, change(base, a, tr=LONG))
with open(path, encoding="utf-8") as f:
    kept = json.load(f)["kept"]
check(len(kept) <= 1000 and list(kept)[-1] == pagekit.read_fit(job)[b]["as"], f"the sizes remembered are not without end, and the newest stay ({len(kept)})")
check.done()
