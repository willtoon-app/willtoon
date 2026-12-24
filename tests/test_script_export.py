# SPDX-License-Identifier: AGPL-3.0-only
"""transapp/script.py: a project's script out (csv / xlsx / docx / txt) and back in, and the cleaned pages' .zip.

Made-up projects only. Every format round-trips; Korean / Japanese / Chinese survives byte for byte; a formula-looking cell
is defused on the way out and taken back on the way in; a .xlsx / .docx part with a DOCTYPE or an entity, or in another
encoding than UTF-8, is refused, and its depth, elements and attributes are bounded; a zip bomb is refused from the
directory and a damaged or understated entry in words; a cell's column is bounded; a changed original (an empty one too),
an unknown balloon and a line changed in the app since the export are reported and not written; the cleaned pages are the
stored size and pixel-equal to the stored file; a script import writes only the translation column, one history step per
page.

Usage: <python> tests/test_script_export.py
"""
import csv
import io
import json
import os
import re
import struct
import sys
import zipfile
import zlib

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")))
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from tests.fake_llm import Check, FakeLLM, make_cfg, tmp_root  # noqa: E402
from transapp import langs  # noqa: E402
from transapp import script  # noqa: E402
from transapp.gpu import Gate  # noqa: E402
from transapp.jobs import Jobs  # noqa: E402
from transapp.llm import Llm  # noqa: E402

check = Check()
root = tmp_root("script_")
cfg = make_cfg(root, "http://127.0.0.1:9")


def png(color=(20, 40, 60), w=40, h=60):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


JI = "こんにちは、元気ですか"        # a made-up Japanese line
KO = "안녕하세요, 잘 지내세요?"     # its made-up Korean translation
ZH = "中文原文"
KO2 = "관용 <&> \"quoted\""


def make_project(jobs, jid, pages, lines):
    """A finished made-up project written straight into jobs' folder.

    pages = [name]; lines = {page: [(kind, src, tr, keep)]}, written as layout / trans the way the reader writes them,
    with the balloons numbered in the page's order (the number the page shows)."""
    ch = jobs.path(jid)
    for d in ("src", "out", "layout", "trans", "clean", "masks"):
        os.makedirs(os.path.join(ch, d), exist_ok=True)
    with open(os.path.join(ch, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": jid, "title": "Made-up project", "state": "done",
                   "options": {"src": "ja", "dst": "ko"}}, f)
    for i, p in enumerate(pages):
        for d in ("src", "out", "clean"):
            with open(os.path.join(ch, d, p + ".png"), "wb") as f:
                f.write(png((10 * i, 20, 30)))
        units, tr = [], {}
        for n, (kind, src, text, keep) in enumerate(lines.get(p) or []):
            bid = n + 1
            # the layout writes kind = "text" / "sfx" and bubble separately (what the reader writes), not kind =
            # "bubble": the script's kind column is the PAGE's three-way rule, made from these two
            units.append({"id": bid, "kind": "sfx" if kind == "sfx" else "text", "bbox": [0, 0, 10, 10],
                          "bubble": 0 if kind == "bubble" else None, "blocks": [bid], "src": src})
            tr[str(bid)] = {"src": src, "tr": text, **({"keep": True} if keep else {})}
        with open(os.path.join(ch, "layout", p + ".json"), "w", encoding="utf-8") as f:
            json.dump({"page": p, "w": 40, "h": 60, "units": units}, f)
        # the reader's label map: the paper is 0 and each balloon's block is that unit's id
        label = Image.new("I", (40, 60), 0)
        for n in range(len(units)):
            for y in range(10 + 5 * n, 15 + 5 * n):
                for x in range(10, 20):
                    label.putpixel((x, y), n + 1)
        label.save(os.path.join(ch, "masks", p + "_text.png"))
        # the bubbles label map: the detect stage writes this one as well, and the typeset stage reads it by name
        # (worker/typeset.py), so a project that is lettered again from an imported script needs it. It is the same block
        # labels here — a fixture has no separate bubble shape to draw.
        label.save(os.path.join(ch, "masks", p + "_bubbles.png"))
        with open(os.path.join(ch, "trans", p + ".json"), "w", encoding="utf-8") as f:
            json.dump({"units": tr, "names": {}}, f)
    return ch


def stored(jid, page, uid):
    """A line's stored translation, read straight from trans/<page>.json."""
    with open(jobs.path(jid, "trans", page + ".json"), encoding="utf-8") as f:
        return json.load(f)["units"][str(uid)].get("tr")


def a_project(jobs, jid="ch1"):
    """Two pages; page 001 has two balloons and an SFX piece (EVERY lettered piece is a script row, numbered as the
    page numbers it: its own id, in reading order)."""
    return make_project(jobs, jid, ["001", "002"], {
        "001": [("bubble", JI, KO, False), ("bubble", ZH, KO2, False), ("sfx", "ドン", "", False)],
        "002": [("bubble", "second page line", "둘째 쪽", False)],
    })


fake = FakeLLM().start()
gate = Gate(cfg)
jobs = Jobs(cfg, Llm(cfg, gate), gate)
a_project(jobs)
detail = jobs.detail("ch1")
COLS = list(script.COLUMNS)


# ---------------------------------------------------------------- the rows
rows = script.rows(detail)
check(len(rows) == 4, f"every lettered piece is a row, the SFX too ({len(rows)})")
check([r["balloon"] for r in rows if r["page"] == "001"] == [1, 2, 3],
      "a page's pieces are numbered as the page numbers them (the unit's own id, reading order)")
check([r["kind"] for r in rows if r["page"] == "001"] == ["balloon", "balloon", "sfx"],
      "…and the row says what kind of piece it is, by the page's own rule")
check(rows[0]["original"] == JI and rows[0]["translation"] == KO, "the row holds the original and the translation")
check(rows[0]["page"] == "001" and rows[3]["page"] == "002", "the rows run page after page, in the page's order")


# ---------------------------------------------------------------- every format round-trips
for fmt in script.SCRIPT_FORMATS:
    data, name = script.build(rows, fmt)
    check(name.endswith("." + fmt), f"{fmt}: the file name carries the format")
    back = script.read(data, fmt, name)
    check(len(back) == 4, f"{fmt}: every row comes back ({len(back)})")
    check([(r["page"], r["balloon"]) for r in back] == [(r["page"], r["balloon"]) for r in rows],
          f"{fmt}: the pages and balloon numbers survive")
    check([r["translation"] for r in back] == [r["translation"] for r in rows],
          f"{fmt}: every translation survives byte for byte")
    check(back[0]["original"] == JI and back[1]["original"] == ZH, f"{fmt}: Japanese and Chinese originals survive")

# the .csv carries the BOM (a spreadsheet reads CJK right only with it)
csv_bytes, _ = script.build(rows, "csv")
check(csv_bytes.startswith(b"\xef\xbb\xbf"), "the .csv starts with the UTF-8 BOM")
check(JI.encode("utf-8") in csv_bytes, "the .csv holds the Japanese as UTF-8")

# the .txt is a script a person reads: [balloon n] then the two lines
txt_bytes, _ = script.build(rows, "txt", title="Made-up project")
txt = txt_bytes.decode("utf-8")
check("[balloon 1]" in txt and "original: " + JI in txt and "translation: " + KO in txt,
      "the .txt has a [balloon n] block with the original and the translation")
check("=== page 001 ===" in txt and "=== page 002 ===" in txt, "the .txt marks each page")
check(txt.count("[balloon ") == 4, "the .txt has one block per lettered piece")

# ---- the same .txt as a word processor or a Windows tool saves it: the line ends and marks those tools write change
# nothing. A BOM, CR LF line ends, or a space after a page line used to leave every row with no page at all ("no such
# page" for a script whose pages are there), so a .txt saved by Word imported nothing.
_txt_plain = txt.encode("utf-8")
for _name, _blob in (("LF", _txt_plain),
                     ("LF without the BOM", _txt_plain[3:] if _txt_plain.startswith(b"\xef\xbb\xbf") else _txt_plain),
                     ("a BOM", b"\xef\xbb\xbf" + (_txt_plain[3:] if _txt_plain.startswith(b"\xef\xbb\xbf") else _txt_plain)),
                     ("CR LF", (_txt_plain[3:] if _txt_plain.startswith(b"\xef\xbb\xbf") else _txt_plain).replace(b"\n", b"\r\n")),
                     ("CR LF and a BOM", b"\xef\xbb\xbf" + (_txt_plain[3:] if _txt_plain.startswith(b"\xef\xbb\xbf") else _txt_plain).replace(b"\n", b"\r\n")),
                     ("a space after a page line", (_txt_plain[3:] if _txt_plain.startswith(b"\xef\xbb\xbf") else _txt_plain).replace(b"===\n", b"=== \n"))):
    _back = script.read(_blob, "txt", "made-up.txt")
    check([(r["page"], r["balloon"], r["translation"]) for r in _back]
          == [(r["page"], r["balloon"], r["translation"]) for r in script.read(_txt_plain, "txt", "made-up.txt")],
          f"a .txt saved with {_name} reads the same rows ({len(_back)})")
    check(all(r["page"] for r in _back), f"…every row still has its page after {_name} ({[r['page'] for r in _back]})")

# a .txt whose first line is a PAGE line (the title line deleted, or a script written by hand): there a BOM sits in front
# of the page pattern, so without utf-8-sig the first page's rows lose their page and nothing else notices
_notitle = b"=== page 001 ===\n[balloon 1]\noriginal: x\ntranslation: one\ncheck: k1\n"
for _name, _blob in (("plain", _notitle), ("a BOM", b"\xef\xbb\xbf" + _notitle),
                     ("CR LF", _notitle.replace(b"\n", b"\r\n")),
                     ("a BOM and CR LF", b"\xef\xbb\xbf" + _notitle.replace(b"\n", b"\r\n"))):
    _back = script.read(_blob, "txt", "made-up.txt")
    check(len(_back) == 1 and _back[0]["page"] == "001" and _back[0]["translation"] == "one",
          f"a .txt starting at a page line reads with {_name} ({[(r['page'], r['translation']) for r in _back]})")

# ---- the .txt's first line says how a line goes on, and a line typed without that mark is skipped WITH ITS REASON:
# writing the first line alone would throw the person's second line away without a word
check(script.TXT_HOWTO.split("|")[0].strip() != "" and b"|" in script.to_txt(rows, "Made-up project"),
      "the .txt says how a line goes on (a | line)")
_unmarked = ("=== page 001 ===\n[balloon 1]\noriginal: x\ntranslation: one,\ntwo\ncheck: k1\n").encode("utf-8")
_back = script.read(_unmarked, "txt", "made-up.txt")
check(_back[0].get("unmarked") is True, "a line after the translation with no | mark is marked in the row")
# …and the block's own lines are not that: a blank line ends the block, the (kind · font …) line is the writer's
_clean = ("=== page 001 ===\n[balloon 1]\noriginal: x\ntranslation: one\n(text · horizontal)\ncheck: k1\n\n"
          "=== page 002 ===\n[balloon 1]\noriginal: y\ntranslation: two\ncheck: k2\n").encode("utf-8")
_clean = script.read(_clean, "txt", "made-up.txt")
check([r.get("unmarked") for r in _clean] == [False, False],
      f"…while the writer's own lines and a blank line are not ({[r.get('unmarked') for r in _clean]})")
# …and a bracketed line of the translator's own is NOT the note line: only the block note's exact shape is, so a line
# like "(whisper)" is marked like any other unmarked one and the row is skipped with its reason, never dropped silently
_note = script.TXT_NOTE
for _line, _is_note in (("(text · horizontal)", True), ("(balloon · NotoKR · 14 · horizontal)", True),
                        ("(balloon · NotoKR · 14 · vertical)", True), ("(sfx · horizontal)", True),
                        ("(whisper)", False), ("(whisper · soft)", False), ("(text · horizontal) ", True),
                        ("(shout · loud · 12 · horizontal)", False),
                        ("(balloon · My Font (Bold) · 14 · horizontal)", True)):
    check(bool(_note.match(_line.strip())) is _is_note, f"the block note's shape: {_line!r} is a note line: {_is_note}")
_bracket = ("=== page 001 ===\n[balloon 1]\noriginal: x\ntranslation: one\n(whisper)\ncheck: k1\n").encode("utf-8")
_back = script.read(_bracket, "txt", "made-up.txt")
check(_back[0].get("unmarked") is True and _back[0]["translation"] == "one",
      f"a bracketed line after the translation is kept as the person's own, not taken for the note "
      f"({_back[0].get('unmarked')}, {_back[0]['translation']!r})")

# ---- the .txt row cap: the rows are counted as the blocks are read, so the refusal comes before the rest of a big
# file's rows are built (the after-the-fact count alone had built every row first: 873811 of them, about +242 MB)
_many = b"=== page 001 ===\n" + (b"[balloon 1]\noriginal: x\ntranslation: y\ncheck: k1\n" * (script.MAX_ROWS + 1))
try:
    script.read(_many, "txt", "made-up.txt")
    check(False, "a .txt past the row cap is refused")
except ValueError as e:
    check(f"at most {script.MAX_ROWS}" in str(e), f"a .txt past the row cap is refused in words ({str(e)[:70]})")
# the refusal is the reader's own early one, not the count after the last row: a file of far more blocks than that is
# refused without building them (the rows a build would make are what the old count's sentence named)
_huge = b"=== page 001 ===\n" + (b"[balloon 1]\noriginal: x\ntranslation: y\ncheck: k1\n" * 60000)
try:
    script.read(_huge, "txt", "big-made-up.txt")
    check(False, "a .txt far past the row cap is refused")
except ValueError as e:
    # the early count's sentence says "more than N"; the after-the-fact one names how many rows were built
    check(f"more than {script.MAX_ROWS}" in str(e),
          f"a .txt far past the cap is refused as the rows are read, not after they are built: {str(e)[:70]}")

# a formula-looking cell is defused on the way out, and taken back on the way in
danger = [{"page": "001", "balloon": 1, "original": "=SUM(A1)", "translation": "+1 test",
           "font": "@font", "size": "", "direction": "horizontal"}]
for fmt in ("csv", "xlsx", "docx"):
    data, name = script.build(danger, fmt)
    back = script.read(data, fmt, name)
    check(back[0]["translation"] == "+1 test", f"{fmt}: the defusing apostrophe is taken off on the way in")
    check(back[0]["original"] == "=SUM(A1)", f"{fmt}: a formula-looking original comes back as its text")

# tab and CR start a formula too: the usual CSV-injection list is = + - @ tab CR
for start in ("\t", "\r"):
    one = [{"page": "001", "balloon": 1, "original": start + "x", "translation": start + "y",
            "font": "", "size": "", "direction": "horizontal"}]
    for fmt in ("csv", "xlsx", "docx"):
        data, name = script.build(one, fmt)
        back = script.read(data, fmt, name)
        check(back[0]["translation"] == start + "y" and back[0]["original"] == start + "x",
              f"{fmt}: a cell starting with {start!r} is defused and comes back")
    check(script._defuse(start + "z").startswith("'"), f"a cell starting with {start!r} gets the apostrophe")

csv_danger, _ = script.build(danger, "csv")
check(b"'=SUM(A1)" in csv_danger and b"'+1 test" in csv_danger,
      "the .csv puts an apostrophe in front of a cell a spreadsheet would run")


# the file's own name is what a refusal names (script_mod.read's `what`)
try:
    script.read(b"page,balloon\n1,1\n", "csv", "the-editor-export.csv")
    check(False, "a refusal names the file")
except ValueError as e:
    check("the-editor-export.csv" in str(e), f"a refusal names the file it read: {e}")

# ---------------------------------------------------------------- only the translation column is written
def import_rows(rows_in, fmt="csv", jid="ch1", who="user"):
    data, name = script.build(rows_in, fmt)
    back = script.read(data, fmt, name)
    return jobs.script_rows(jid, back, who)


def export_now(jid="ch1"):
    """The project's script rows as the export writes them now (each row with its line's check value)."""
    return script.rows(jobs.detail(jid))


def edited(rows_in, page, num, **change):
    """rows_in with the one row (page, balloon number) changed; every other row as it was."""
    out, hit = [], False
    for r in rows_in:
        if r["page"] == page and r["balloon"] == num:
            r, hit = dict(r, **change), True
        out.append(r)
    assert hit, (page, num)
    return out


def tr_now(page_i, unit_i, jid="ch1"):
    return jobs.detail(jid)["pages"][page_i]["units"][unit_i]["tr"]


def whys(answer):
    return [(s["page"], s["line"], s["why"]) for s in answer["skipped"]]


check(all(r["check"].startswith("k") and len(r["check"]) == 13 for r in rows), "every exported row carries a check value")
check(len({r["check"] for r in rows}) == len(rows), "every line has its own check value")

for _fmt in script.SCRIPT_FORMATS:      # the check value survives every format
    _data, _name = script.build(rows, _fmt)
    check([r["check"] for r in script.read(_data, _fmt, _name)] == [r["check"] for r in rows],
          f"{_fmt}: the check values come back as exported")

# the font, size and direction cells are the person's to read: changing them writes nothing of them
changed = import_rows(edited(export_now(), "001", 1, translation="바뀐 번역", font="Made Up Font", size="3",
                             direction="vertical"))
check(changed["lines"] == 1, "a script with one changed translation writes one line")
check(changed["pages"] == [{"page": "001", "lines": 1, "step": (changed["pages"] or [{}])[0].get("step")}],
      "the write is one page's change")
after = jobs.detail("ch1")
check(after["pages"][0]["units"][0]["tr"] == "바뀐 번역", "the project now holds the script's translation")
check(after["pages"][0]["units"][0]["src"] == JI, "the original is untouched")
check(jobs.hist("ch1").summary("001", False)["undo"] >= 1, "the import is one undo step on the page")
check(after["pages"][0]["units"][0]["font"] is None and after["pages"][0]["units"][0]["scale"] is None,
      "the font and size columns are not written by the import")
check([u["id"] for u in after["pages"][0]["units"]] == [u["id"] for u in detail["pages"][0]["units"]],
      "the import keeps every line's id")

# the same script again: nothing to write
again = import_rows(export_now())
check(again["lines"] == 0 and any(s["why"] == "same" for s in again["skipped"]), "an unchanged row is skipped as same")

# a changed original: reported, not written
kept = tr_now(0, 0)
bad = import_rows(edited(export_now(), "001", 1, original="別の原文", translation="덮어쓰기"))
check(bad["lines"] == 0 and any(s["why"] == "the original changed" for s in bad["skipped"]),
      "a row whose original changed is reported and not written")
check(tr_now(0, 0) == kept, "…and the stored translation is untouched")

# which of the two sentences a mismatched row gets depends on its ORIGINAL cell, as script_rows' docstring says: a row
# whose original still matches but whose check does not was changed under it, and a row whose original does not match
# (a whole row moved onto another line, a line read again) is "the original changed"
# (a translation that differs, so the row is not skipped as "same" before its check is looked at)
_only_check = import_rows(edited(export_now(), "001", 1, translation="체크만 바뀐 줄", check="k000000000000"))
check(_only_check["lines"] == 0 and any(s["why"] == "changed since the export" for s in _only_check["skipped"]),
      f"a row whose original matches but whose check does not is 'changed since the export' ({whys(_only_check)})")
_moved = export_now()
_first = dict(_moved[0])
_moved[0] = dict(_moved[1], translation="옮긴 줄")     # line 2's row, carrying line 1's original and check
_onto = import_rows([dict(_first, balloon=2)] + _moved[1:])
check(_onto["lines"] == 0 and any(s["why"] == "the original changed" for s in _onto["skipped"]),
      f"a row moved onto another line is 'the original changed' ({whys(_onto)})")

# an unknown page / balloon: reported, not written
for page, num, why in (("999", 1, "no such page"), ("001", 99, "no such balloon")):
    miss = import_rows([dict(export_now()[0], page=page, balloon=num, original="", translation="x")])
    check(miss["lines"] == 0 and any(s["why"] == why for s in miss["skipped"]), f"an unknown {why} is reported")

keptrow = import_rows(edited(export_now(), "002", 1, translation="새 번역"))
check(keptrow["lines"] == 1, "a normal line on page 002 is written")

# ---------------------------------------------------------------- a line changed in the app since the export
# The person exports the script, then changes a line in the app (or the agent does), then imports the script they edited
# meanwhile. The line changed in the app must not get the script's older text back: it is listed as a conflict, and the
# script's own changes to the other lines are still written.
old_script = export_now()
jobs.edit_many("ch1", [{"page": "001", "units": [{"id": "1", "tr": "앱에서 고친 번역"}]}])
mixed = import_rows(edited(old_script, "001", 2, translation="스크립트의 새 줄"))
check(tr_now(0, 0) == "앱에서 고친 번역",
      f"an untouched row does not put back a line changed in the app since the export ({tr_now(0, 0)!r})")
check(("001", 1, "changed since the export") in whys(mixed), f"…it is listed as a conflict ({whys(mixed)})")
check(mixed["lines"] == 1 and tr_now(0, 1) == "스크립트의 새 줄", "…and the script's change to another line is written")

clash = import_rows(edited(old_script, "001", 1, translation="스크립트가 고친 같은 줄"))
check(clash["lines"] == 0 and tr_now(0, 0) == "앱에서 고친 번역" and ("001", 1, "changed since the export") in whys(clash),
      "a line changed both in the app and in the script keeps the app's text and is listed as a conflict")

# a row moved onto another line (its check is the first line's) is not written there
moved = [dict(r, balloon=2, original=ZH, translation="옮겨진 줄") for r in export_now()
         if r["page"] == "001" and r["balloon"] == 1]
mv = import_rows(moved)
check(mv["lines"] == 0 and tr_now(0, 1) == "스크립트의 새 줄" and ("001", 2, "changed since the export") in whys(mv),
      f"a row moved onto another line is not written there ({whys(mv)})")

# an empty original is checked like any other: it matches only a line whose original is empty
blank = import_rows(edited(export_now(), "001", 2, original="", translation="원문 칸을 비운 줄"))
check(blank["lines"] == 0 and tr_now(0, 1) == "스크립트의 새 줄" and ("001", 2, "the original changed") in whys(blank),
      f"a row with an empty original is checked against the stored original ({whys(blank)})")

# an empty check cell: that row is not written
nocheck = import_rows(edited(export_now(), "001", 2, check="", translation="검사값 없는 줄"))
check(nocheck["lines"] == 0 and ("001", 2, "no check value") in whys(nocheck), "a row with an empty check value is not written")

# a script with no check column at all was not made by the export: refused, nothing written
_hand = ("page,balloon,original,translation\n001,2," + ZH + ",손으로 만든 줄\n").encode("utf-8")
try:
    jobs.script_rows("ch1", script.read(_hand, "csv", "hand.csv"), "user")
    check(False, "a script with no check column is refused")
except ValueError as e:
    check("no check column" in str(e), f"a script with no check column is refused: {e}")
check(tr_now(0, 1) == "스크립트의 새 줄", "…and nothing is written")

# the line's text the check was made from goes to the write as `was`: a line changed between the import's reading and its
# write (another tab, the agent) is not overwritten either
_real_many = jobs.edit_many


def _racing(jid, pages, *a, **k):
    _real_many(jid, [{"page": "001", "units": [{"id": "2", "tr": "그 사이에 고친 줄"}]}])
    return _real_many(jid, pages, *a, **k)


jobs.edit_many = _racing
try:
    race = import_rows(edited(export_now(), "001", 2, translation="늦게 온 스크립트"))
finally:
    jobs.edit_many = _real_many
check(tr_now(0, 1) == "그 사이에 고친 줄" and race["lines"] == 0 and ("001", 2, "changed") in whys(race),
      f"a line changed between the import's reading and its write is not overwritten ({tr_now(0, 1)!r}, {whys(race)})")

# only the named project's lines; a kept line keeps its text and its keep
def _lines_of(jid):
    return [[(u["id"], u["src"], u["tr"], u.get("keep"), u.get("font"), u.get("scale")) for u in p["units"]]
            for p in jobs.detail(jid)["pages"]]


make_project(jobs, "ch2", ["001"], {"001": [("bubble", JI, KO, False), ("bubble", ZH, KO2, True)]})
_other = _lines_of("ch1")
_kept_script = edited(export_now("ch2"), "001", 2, translation="고정된 줄에 쓰기")
_k = import_rows(edited(_kept_script, "001", 1, translation="둘째 장의 새 줄"), jid="ch2")
check(("001", 2, "kept as drawn") in whys(_k) and tr_now(0, 1, "ch2") == KO2, "a line kept as drawn is not written")
check(jobs.detail("ch2")["pages"][0]["units"][1].get("keep") is True, "…and stays kept")
check(_k["lines"] == 1 and tr_now(0, 0, "ch2") == "둘째 장의 새 줄", "the named project's line is written")
check(_lines_of("ch1") == _other, "another project is untouched by the import")


# ---------------------------------------------------------------- a newline inside a line survives every format
# A script line holding a newline (a hand edit of the trans JSON, or Alt+Enter in a spreadsheet) must come back as it went
# in: .xlsx keeps it as a run break, .docx as <w:br/>, .txt as a marked continuation line. It is NOT silently joined.
_nl_rows = [{"page": "001", "balloon": 1, "original": "line one\nline two",
             "translation": "첫 줄\n둘째 줄", "font": None, "size": None, "direction": None, "keep": False},
            {"page": "001", "balloon": 2, "original": "a\n\nb", "translation": "x\ny\nz",
             "font": None, "size": None, "direction": None, "keep": False}]
for _fmt in ("csv", "xlsx", "docx", "txt"):
    _out, _ = script.build(_nl_rows, _fmt, title="T")
    _in = script.read(_out, _fmt)
    check(len(_in) == 2, f"{_fmt}: two lines with a newline inside are read back as two rows")
    if len(_in) == 2:
        check(_in[0]["original"] == "line one\nline two",
              f"{_fmt}: the newline in an original is kept ({_in[0]['original']!r})")
        check(_in[0]["translation"] == "첫 줄\n둘째 줄",
              f"{_fmt}: the newline in a translation is kept ({_in[0]['translation']!r})")
        check(_in[1]["original"] == "a\n\nb", f"{_fmt}: an empty line inside a line is kept too ({_in[1]['original']!r})")

# a .txt continuation line that itself starts with a field label must not be taken for one
_nl_label = [{"page": "001", "balloon": 1, "original": "x", "translation": "translation: not a field",
              "font": None, "size": None, "direction": None, "keep": False}]
_txt_out, _ = script.build(_nl_label, "txt")
_txt_back = script.read(_txt_out, "txt")
check(len(_txt_back) == 1 and _txt_back[0]["translation"] == "translation: not a field",
      f"txt: a translation that looks like a field label is kept ({_txt_back[0]['translation']!r})")

# ---------------------------------------------------------------- an Excel-style .csv with ";" separators
# Excel writes ";" in any locale whose decimal comma is the list separator (Korean among them), so a person's own save is
# not readable with "," only. The separator is taken from the header row, where the column names are known.
_semi = ("page;balloon;original;translation;font;size;direction\r\n"
         "001;1;hello;안녕;;;;\r\n"
         '001;2;"a;b";"c;d";;;;\r\n').encode("utf-8")
try:
    _semi_rows = script.read(_semi, "csv")
except ValueError as _e:
    _semi_rows = []
    check(False, f"a ;-separated .csv is read (refused: {_e})")
check(len(_semi_rows) == 2, f"a ;-separated .csv is read ({len(_semi_rows)} rows)")
if len(_semi_rows) == 2:
    check(_semi_rows[0]["translation"] == "안녕" and _semi_rows[1]["original"] == "a;b",
          f"…its cells are not split at the wrong place ({_semi_rows[0]['translation']!r}, {_semi_rows[1]['original']!r})")
_comma = ("page,balloon,original,translation\n001,1,a,b\n").encode("utf-8")
check(script.read(_comma, "csv")[0]["translation"] == "b", "a normal ,-separated .csv still reads")

# ---------------------------------------------------------------- the .xlsx / .docx are safe to read
def xlsx_from(parts):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return buf.getvalue()


good = script.build(rows, "xlsx")[0]
with zipfile.ZipFile(io.BytesIO(good)) as z:
    sheet = z.read("xl/worksheets/sheet1.xml")

# A spreadsheet saved by Excel or LibreOffice puts cell TEXT in xl/sharedStrings.xml and leaves a NUMBER in the cell.
# Reading only the cell's <v> therefore gives an empty table, which is refused as "no page, balloon and translation
# columns" — the whole file, for every person who saved it in a spreadsheet rather than exporting it here.
_ss = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="9" uniqueCount="9">'
       '<si><t>page</t></si><si><t>balloon</t></si><si><t>original</t></si><si><t>translation</t></si>'
       '<si><t>001</t></si><si><t>1</t></si>'
       '<si><t>the original</t></si>'
       '<si><r><t>two </t></r><r><t>runs</t></r></si>'          # rich text: the runs make one cell
       '<si><r><t>漢字</t></r><rPh sb="0" eb="2"><t>かんじ</t></rPh><r><t> text</t></r></si>'
       '</sst>')
_sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
          '<row r="1">' + "".join(f'<c r="{col}1" t="s"><v>{i}</v></c>'
                                  for i, col in enumerate("ABCD")) + '</row>'
          '<row r="2"><c r="A2" t="s"><v>4</v></c><c r="B2"><v>1</v></c><c r="C2" t="s"><v>6</v></c>'
          '<c r="D2" t="s"><v>7</v></c></row>'
          '<row r="3"><c r="A3" t="s"><v>4</v></c><c r="B3"><v>2</v></c>'
          '<c r="C3" t="inlineStr"><is><t>inline text</t></is></c>'
          '<c r="D3" t="s"><v>8</v></c></row>'
          '</sheetData></worksheet>')
_shared = xlsx_from({"xl/sharedStrings.xml": _ss.encode("utf-8"),
                     "xl/worksheets/sheet1.xml": _sheet.encode("utf-8")})
try:
    _back = script.read(_shared, "xlsx", "saved.xlsx")
except ValueError as _e:      # a file written by a spreadsheet must not be refused: report, do not abort the run
    _back = []
    check(False, f"a .xlsx with a shared-string table is read (refused: {_e})")
check(len(_back) == 2, f"a .xlsx with a shared-string table is read: {len(_back)} rows")
if len(_back) == 2:
    check(_back[0]["original"] == "the original" and _back[0]["translation"] == "two runs",
          f"a shared string is read (and its runs joined): {_back[0]}")
    check(_back[1]["page"] == "001" and _back[1]["balloon"] == 2,
          f"a shared page and a number balloon are read: {_back[1]}")
    check(_back[1]["original"] == "inline text", f"an inline string is read: {_back[1]['original']!r}")
    check(_back[1]["translation"] == "漢字 text",
          f"a phonetic run is NOT part of the text: {_back[1]['translation']!r}")

# a shared-string index that points past the table is a broken file, refused in words rather than by an IndexError
_bad_idx = xlsx_from({"xl/sharedStrings.xml": _ss.encode("utf-8"),
                      "xl/worksheets/sheet1.xml": ('<?xml version="1.0"?>'
                                                   '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                                                   '<sheetData><row r="1"><c r="A1" t="s"><v>99</v></c></row>'
                                                   '</sheetData></worksheet>').encode("utf-8")})
try:
    script.read(_bad_idx, "xlsx", "broken.xlsx")
    check(False, "a shared-string index past the table is refused")
except ValueError as e:
    check("shared string" in str(e), f"a shared-string index past the table is refused: {e}")

bomb = xlsx_from({"xl/worksheets/sheet1.xml": sheet,
                  "xl/media/big.xml": b"x" * (9 * 1024 * 1024)})
try:
    script.read(bomb, "xlsx", "bomb.xlsx", (50 * 1024 * 1024, 2 * 1024 * 1024))
    check(False, "a zip bomb .xlsx is refused from the directory")
except ValueError as e:
    check("too big" in str(e), f"a zip bomb .xlsx is refused from the directory: {e}")

dtd = xlsx_from({"xl/worksheets/sheet1.xml":
                 b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData/></worksheet>'})
try:
    script.read(dtd, "xlsx", "dtd.xlsx")
    check(False, "a .xlsx with a DOCTYPE is refused")
except ValueError as e:
    check("DTD or an entity" in str(e), f"a .xlsx with a DOCTYPE is refused: {e}")

docx_bad = xlsx_from({"word/document.xml": b"<w:document xmlns:w=\"x\"><!ENTITY x \"y\"></w:document>"})
try:
    script.read(docx_bad, "docx", "entity.docx")
    check(False, "a .docx with an entity is refused")
except ValueError as e:
    check("DTD or an entity" in str(e), f"a .docx with an entity is refused: {e}")

try:
    script.read(b"page,balloon\n001,1\n", "csv", "headless.csv")
    check(False, "a table with no translation column is refused")
except ValueError as e:
    check("translation columns" in str(e), f"a table with no translation column is refused: {e}")

# a column added by the person is ignored, and the rest still reads
with_col = b"page,balloon,original,translation,notes\n001,1," + JI.encode() + b"," + "새 줄".encode() + b",todo\n"
read_col = script.read(with_col, "csv", "extra.csv")
check(read_col[0]["translation"] == "새 줄", "an extra column is ignored and the row still reads")

# ---------------------------------------------------------------- the unpacked total
# An .xlsx / .docx is a zip, and its entries were checked only if they were named `.xml` / `.rels`, so a binary of any size
# was invisible to the limit; and the cap was multiplied by 5 twice (the route passed cap*5 and the module's own
# conversion multiplied again). Every entry now counts, the total is 5 x the script's cap exactly once, and an entry the
# reader never needs is never decompressed.
MB = 1024 * 1024
SCRIPT_CAP = 10 * MB          # the default limits.max_script_mb


def script_zip(rows=(("page", "balloon", "original", "translation"), ("001", "1", "안녕", "Hello")), extra=()):
    """A small .xlsx holding `rows`, plus any extra (name, bytes) entries. Made here so the test needs no library."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    shared = [c for row in rows for c in row]

    def sheet():
        out = [f'<worksheet xmlns="{ns}"><sheetData>']
        for ri, row in enumerate(rows, start=1):
            out.append(f'<row r="{ri}">')
            for ci, _v in enumerate(row):
                ref = f"{chr(65 + ci)}{ri}"
                out.append(f'<c r="{ref}" t="s"><v>{shared.index(row[ci])}</v></c>')
            out.append("</row>")
        out.append("</sheetData></worksheet>")
        return "".join(out)

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0"?>' + sheet())
        z.writestr("xl/sharedStrings.xml",
                   f'<?xml version="1.0"?><sst xmlns="{ns}">'
                   + "".join(f"<si><t>{c}</t></si>" for c in shared) + "</sst>")
        for name, data in extra:
            z.writestr(name, data)
    return b.getvalue()


def read_xlsx(blob):
    return script.read(blob, "xlsx", "bomb.xlsx", limits=SCRIPT_CAP, file_bytes=SCRIPT_CAP)


# a normal file still reads
check(len(read_xlsx(script_zip())) == 1, "a plain .xlsx reads")

# a binary entry over the total is refused: this is the one that used to read, because only .xml names were counted
try:
    read_xlsx(script_zip(extra=[("bomb.bin", b"\0" * (60 * MB))]))
    check(False, "an .xlsx with a 60 MB binary entry is refused")
except ValueError as e:
    check("too big" in str(e), f"an .xlsx with a 60 MB binary entry is refused: {e}")

# two XML entries whose total passes the cap are refused: 5 x 10 = 50 MB, once (it used to be 250 MB effective)
try:
    read_xlsx(script_zip(extra=[("a.xml", b" " * (30 * MB)), ("b.xml", b" " * (30 * MB))]))
    check(False, "two 30 MB XML entries (60 MB together) are refused")
except ValueError as e:
    check("too big" in str(e), f"two 30 MB XML entries are refused: {e}")

# an entry just under the total is read: the limit is not so tight that a real script is refused
check(len(read_xlsx(script_zip(extra=[("small.bin", b"\0" * (20 * MB))]))) == 1,
      "an .xlsx with a 20 MB binary entry is read (under the total)")

# the .docx side uses the same rule
def docx_with(extra):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    cells = "".join(f'<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>' for c in ("page", "balloon", "original", "translation"))
    row = f"<w:tr>{cells}</w:tr>"
    body = f"<w:tbl>{row}<w:tr>" + "".join(
        f'<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>' for c in ("001", "1", "안녕", "Hello")) + "</w:tr></w:tbl>"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
        for name, data in extra:
            z.writestr(name, data)
    return b.getvalue()


check(len(script.read(docx_with([]), "docx", "s.docx", limits=SCRIPT_CAP, file_bytes=SCRIPT_CAP)) == 1,
      "a plain .docx reads")
try:
    script.read(docx_with([("media/bomb.bin", b"\0" * (60 * MB))]), "docx", "s.docx", limits=SCRIPT_CAP, file_bytes=SCRIPT_CAP)
    check(False, "a .docx with a 60 MB media entry is refused")
except ValueError as e:
    check("too big" in str(e), f"a .docx with a 60 MB media entry is refused: {e}")

# the total is checked from the directory before anything is read: a lying directory is caught on the part it matters for
check(script._unpack_limit(SCRIPT_CAP) == 5 * SCRIPT_CAP, "the unpacked total is 5 x the script's cap, once")
check(script._unpack_limit((SCRIPT_CAP, 7 * SCRIPT_CAP)) == 7 * SCRIPT_CAP,
      "a caller that already has a total is not multiplied again")


_SSNS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_WNS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _refused(blob, fmt, words, label):
    """blob must be refused as a ValueError holding `words` (anything else reaches the route as a 500)."""
    try:
        script.read(blob, fmt, "s." + fmt, limits=SCRIPT_CAP, file_bytes=SCRIPT_CAP)
    except Exception as e:  # noqa: BLE001 — the point is that nothing but a ValueError comes out
        check(isinstance(e, ValueError) and words in str(e), f"{label} is refused in words ({type(e).__name__}: {e})")
        return
    check(False, f"{label} is refused")


# ---------------------------------------------------------------- a damaged archive is a refusal in words
# Every fault of a damaged or tampered .xlsx / .docx is a ValueError in the module's own sentence (so the route answers
# 400, not 500), and an entry is inflated here from the archive's own bytes with room for one byte past its declared size,
# so a directory that understates an entry is caught (zipfile stopped at the declared size, so that check never fired).
SHEET = "xl/worksheets/sheet1.xml"


def _cd_at(blob, name):
    """Where `name`'s central directory record starts."""
    i = blob.find(b"PK\x01\x02")
    while i >= 0:
        n = struct.unpack_from("<H", blob, i + 28)[0]
        if blob[i + 46:i + 46 + n] == name.encode():
            return i
        i = blob.find(b"PK\x01\x02", i + 4)
    raise KeyError(name)


def _set(blob, name, cd=(), local=(), data_at=None, data=b""):
    """blob with fields of `name`'s central record (cd) and local header (local) set: [(offset, fmt, value)]; data
    written over the entry's stored bytes at data_at."""
    b = bytearray(blob)
    c = _cd_at(blob, name)
    lh = struct.unpack_from("<I", blob, c + 42)[0]
    for off, fmt, v in cd:
        struct.pack_into(fmt, b, c + off, v)
    for off, fmt, v in local:
        struct.pack_into(fmt, b, lh + off, v)
    if data_at is not None:
        n, x = struct.unpack_from("<HH", blob, lh + 26)
        start = lh + 30 + n + x + data_at
        b[start:start + len(data)] = data
    return bytes(b)


def _both(cd_off, fmt, v):
    """The same field in the central record and the local header (the local one sits 4 bytes … 2 bytes earlier)."""
    local_off = {8: 6, 10: 8, 16: 14, 20: 18, 24: 22}[cd_off]
    return {"cd": [(cd_off, fmt, v)], "local": [(local_off, fmt, v)]}


_good = script_zip()
with zipfile.ZipFile(io.BytesIO(_good)) as _z:
    _si = _z.getinfo(SHEET)
    _sheet_bytes = _z.read(SHEET)
check(_si.compress_type == zipfile.ZIP_DEFLATED, "the damage tests start from a deflated sheet")
check(len(read_xlsx(_good)) == 1, "the undamaged archive reads")

_short = _si.file_size - 10            # a directory that understates the sheet: it inflates to more
_refused(_set(_good, SHEET, **{k: _both(24, "<I", _short)[k] + _both(16, "<I", zlib.crc32(_sheet_bytes[:_short]))[k]
                               for k in ("cd", "local")}),
         "xlsx", "bigger than its directory says", "an entry bigger than its directory says (its CRC that of the prefix)")
_refused(_set(_good, SHEET, **_both(24, "<I", _si.file_size + 10)), "xlsx", "smaller than its directory says",
         "an entry smaller than its directory says")
_refused(_set(_good, SHEET, **_both(16, "<I", _si.CRC ^ 1)), "xlsx", "damaged or encrypted", "a wrong CRC")
_refused(_set(_good, SHEET, data_at=0, data=b"\xff\xff"), "xlsx", "damaged or encrypted", "a broken deflate stream")
_refused(_set(_good, SHEET, cd=[(20, "<I", _si.compress_size - 4)]), "xlsx", "damaged or encrypted",
         "a deflate stream cut short")
_refused(_set(_good, SHEET, **_both(8, "<H", 1)), "xlsx", "damaged or encrypted", "an encrypted entry")
_refused(_set(_good, SHEET, **_both(8, "<H", 0x40)), "xlsx", "damaged or encrypted", "an entry with strong encryption")
_refused(_set(_good, SHEET, **_both(10, "<H", 99)), "xlsx", "compressed in a way", "an entry in an unknown method (99)")
_refused(_set(_good, SHEET, **_both(10, "<H", 12)), "xlsx", "compressed in a way", "a bzip2 entry")
_refused(_set(_good, SHEET, cd=[(10, "<H", 0)]), "xlsx", "compressed in a way",
         "an entry whose directory and local header name different methods")
_refused(_set(_good, SHEET, cd=[(20, "<I", 10 * len(_good))]), "xlsx", "damaged or encrypted",
         "an entry whose stored bytes run past the archive")
_lname = _cd_at(_good, SHEET)
_lh = struct.unpack_from("<I", _good, _lname + 42)[0]
_renamed = bytearray(_good)
_renamed[_lh + 30:_lh + 30 + len(SHEET)] = SHEET.replace("sheet1", "sheet9").encode()
_refused(bytes(_renamed), "xlsx", "damaged or encrypted", "an entry whose local header names another file")
_refused(_good[: len(_good) // 2], "xlsx", "not a zip file", "an archive cut in half")
_refused(b"not a zip at all", "xlsx", "not a zip file", "a file that is no zip")
_stored = xlsx_from({SHEET: _sheet_bytes})
_refused(_set(_stored, SHEET, **_both(24, "<I", len(_sheet_bytes) - 10)), "xlsx", "bigger than its directory says",
         "a stored entry bigger than its directory says")
_docx = docx_with([])
_refused(_set(_docx, "word/document.xml", **_both(16, "<I", 0)), "docx", "damaged or encrypted", "a .docx with a wrong CRC")

# ---------------------------------------------------------------- every XML part: UTF-8 only, no DTD, bounded
# A part is read in UTF-8 only: the DOCTYPE / ENTITY refusal used to be a byte search, so the same declaration written
# in UTF-16 (or UTF-32) passed it and the parser, reading UTF-16, expanded the entity. And the parser itself refuses a
# DTD, an entity and a notation, nests no deeper than XML_DEPTH and makes no more than XML_ELEMENTS / XML_ATTRIBUTES.
_ent = ('<?xml version="1.0" encoding="{enc}"?><!DOCTYPE w [<!ENTITY a "ENTITY-TEXT">]>'
        f'<worksheet xmlns="{_SSNS}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>&a;</t></is></c></row>'
        '</sheetData></worksheet>')
for _label, _part in (("UTF-16 with a byte-order mark", _ent.format(enc="UTF-16").encode("utf-16")),
                      ("UTF-16 without a mark", _ent.format(enc="UTF-16").encode("utf-16-le")),
                      ("UTF-16 big-endian", _ent.format(enc="UTF-16").encode("utf-16-be")),
                      ("UTF-32", _ent.format(enc="UTF-32").encode("utf-32"))):
    _refused(xlsx_from({SHEET: _part}), "xlsx", "not UTF-8", f"a sheet in {_label} that declares an entity")
    _refused(xlsx_from({"word/document.xml": _part}), "docx", "not UTF-8", f"a document in {_label}")
_refused(xlsx_from({SHEET: b'<?xml version="1.0" encoding="ISO-8859-1"?><worksheet/>'}), "xlsx", "not UTF-8",
         "a part that declares another encoding")
_refused(xlsx_from({SHEET: b"<worksheet><sheetData>\xe9</sheetData></worksheet>"}), "xlsx", "not UTF-8",
         "a part with bytes that are not UTF-8")
_refused(xlsx_from({SHEET: _ent.format(enc="UTF-8").replace("DOCTYPE", "doctype").encode()}), "xlsx",
         "DTD or an entity", "a DOCTYPE in lower case")
_refused(xlsx_from({SHEET: _ent.format(enc="UTF-8").encode("utf-8-sig")}), "xlsx", "DTD or an entity",
         "a UTF-8 part with a byte-order mark that declares an entity")
_refused(xlsx_from({"xl/sharedStrings.xml": _ent.format(enc="UTF-16").encode("utf-16"),
                    SHEET: _sheet_bytes}), "xlsx", "not UTF-8", "a shared-string table in UTF-16")

# the parser refuses a DTD on its own too, not only the text check in front of it
_dtd_text = getattr(script, "_DTD", None)
script._DTD = re.compile(r"(?!)")       # the text check switched off for these calls
try:
    for _decl in ('<!DOCTYPE r [<!ENTITY e "boom">]>', '<!DOCTYPE r SYSTEM "file:///made-up">',
                  '<!DOCTYPE r [<!NOTATION n SYSTEM "x">]>', '<!DOCTYPE r [<!ENTITY % p "x">]>'):
        try:
            script._xml(('<?xml version="1.0"?>' + _decl + "<r>x</r>").encode(), "p.xml")
            check(False, f"the parser refuses {_decl}")
        except ValueError as e:
            check("DTD or an entity" in str(e), f"the parser itself refuses {_decl}: {e}")
finally:
    script._DTD = _dtd_text


def _xml_refused(blob, words, label):
    try:
        script._xml(blob, "p.xml")
    except ValueError as e:
        check(words in str(e), f"{label} is refused: {e}")
        return
    check(False, f"{label} is refused")


_xml_refused(b"<a>" * 101 + b"</a>" * 101, "nested more than 100 deep", "a part nested 101 deep")
check(script._xml(b"<a>" * 100 + b"</a>" * 100, "p.xml") is not None, "a part nested 100 deep reads")
_caps = (script.XML_ELEMENTS, script.XML_ATTRIBUTES)
script.XML_ELEMENTS, script.XML_ATTRIBUTES = 50, 50
try:
    _xml_refused(b"<r>" + b"<c/>" * 50 + b"</r>", "more than 50 elements", "a part with one element too many")
    check(len(script._xml(b"<r>" + b"<c/>" * 49 + b"</r>", "p.xml")) == 49, "a part at the element bound reads")
    _xml_refused(b"<r>" + b'<c a="1" b="2"/>' * 26 + b"</r>", "more than 50 attributes", "a part with too many attributes")
    check(len(script._xml(b"<r>" + b'<c a="1" b="2"/>' * 25 + b"</r>", "p.xml")) == 25, "a part at the attribute bound reads")
finally:
    script.XML_ELEMENTS, script.XML_ATTRIBUTES = _caps
_xml_refused(b"<r><unclosed></r>", "not readable as XML", "a part that is not XML")
_xml_refused(b"", "not readable as XML", "an empty part")
_ns_root = script._xml(f'<w:document xmlns:w="{_WNS}" w:x="1"><w:body/></w:document>'.encode(), "p.xml")
check(_ns_root.tag == "{" + _WNS + "}document" and _ns_root.get("{" + _WNS + "}x") == "1",
      "names come out as ElementTree has them ({uri}local), attributes too")

# the largest script a project makes still fits the bounds, in both formats
_big = [{"page": f"{1 + i // 20:03d}", "balloon": 1 + i % 20, "original": f"原文 {i}", "translation": f"번역 {i}",
         "font": "", "size": "", "direction": "horizontal", "check": f"k{i:012x}"} for i in range(script.MAX_ROWS)]
for _fmt in ("xlsx", "docx"):
    _data, _name = script.build(_big, _fmt)
    check(len(script.read(_data, _fmt, _name)) == script.MAX_ROWS, f"{_fmt}: a {script.MAX_ROWS}-row script reads")

# ---------------------------------------------------------------- what a part BUILDS is bounded too
# The parsing bounds are on time; the tree a part builds has its own bound on memory, XML_KEPT, counting the built
# elements and the attributes they keep. A reader keeps only the attributes it reads, and the formatting round a word
# processor's text (`skip`) is parsed and counted but never built.
_caps = (script.XML_ELEMENTS, script.XML_ATTRIBUTES, script.XML_KEPT)
script.XML_KEPT = 50
try:
    _xml_refused(b"<r>" + b"<c/>" * 50 + b"</r>", "more than 50 elements and attributes to read",
                 "a part that builds one element too many")
    check(len(script._xml(b"<r>" + b"<c/>" * 49 + b"</r>", "p.xml")) == 49, "a part at the built bound reads")
    _xml_refused(b"<r>" + b'<c a="1"/>' * 25 + b"</r>", "elements and attributes to read",
                 "a part whose kept attributes pass the built bound")
    check(len(script._xml(b"<r>" + b'<c a="1"/>' * 24 + b"</r>", "p.xml")) == 24, "a part whose kept attributes are at it reads")
    # 1 + 20 x (the element + b) = 41 built; all attributes kept would be 61, past the bound
    _r = script._xml(b"<r>" + b'<c a="1" b="2"/>' * 20 + b"</r>", "p.xml", attrs=("b",))
    check(len(_r) == 20 and _r[0].get("b") == "2" and _r[0].get("a") is None,
          "a reader keeps only the attributes it names, and only they count toward the built bound")
    _r = script._xml(b'<r>a<s x="1">' + b'<i y="2"/>' * 200 + b"hidden</s>b<c>t</c></r>", "p.xml",
                     skip=frozenset({"s"}), attrs=())
    check([n.tag for n in _r] == ["c"] and _r.text == "ab" and _r[0].text == "t",
          f"a skipped element is not built, nor anything or any text inside it ({[n.tag for n in _r]}, {_r.text!r})")
    script.XML_ELEMENTS, script.XML_ATTRIBUTES = 50, 50
    for _blob, _words, _label in ((b"<r><s>" + b"<i/>" * 60 + b"</s></r>", "more than 50 elements",
                                   "skipped elements still count toward the parsing bound"),
                                  (b"<r><s>" + b'<i a="1" b="2" c="3"/>' * 20 + b"</s></r>", "more than 50 attributes",
                                   "a skipped element's attributes still count toward the parsing bound")):
        try:
            script._xml(_blob, "p.xml", skip=frozenset({"s"}))
            check(False, _label)
        except ValueError as e:
            check(_words in str(e), f"{_label}: {e}")
finally:
    script.XML_ELEMENTS, script.XML_ATTRIBUTES, script.XML_KEPT = _caps
try:
    script._xml(b"<r><s>" + b"<i>" * 100 + b"</i>" * 100 + b"</s></r>", "p.xml", skip=frozenset({"s"}))
    check(False, "a part nested too deep inside a skipped element is refused")
except ValueError as e:
    check("nested more than 100 deep" in str(e), f"the depth is counted inside a skipped element too: {e}")

# ---------------------------------------------------------------- a cell's column is bounded
# A cell names its own column, and a row used to be a list up to its last cell: one cell at "AAAAAAA2" made a list of
# 321 million cells (about 2.6 GB) for a 474-byte sheet. The column is held to a sheet's own (A … XFD), the row to
# 1 … 1 048 576, a reference that is no cell is refused, and only the header's own columns are kept.


def _inline_sheet(rows_in):
    """A .xlsx whose sheet holds rows_in = [[(ref or None, text)]] as inline strings."""
    out = [f'<worksheet xmlns="{_SSNS}"><sheetData>']
    for cells in rows_in:
        out.append("<row>")
        for ref, text in cells:
            r = f' r="{ref}"' if ref else ""
            out.append(f'<c{r} t="inlineStr"><is><t>{text}</t></is></c>')
        out.append("</row>")
    out.append("</sheetData></worksheet>")
    return xlsx_from({SHEET: "".join(out).encode()})


_HEAD = [("A1", "page"), ("B1", "balloon"), ("C1", "original"), ("D1", "translation")]
for _ref, _words in (("XFE2", "last column"), ("AAAA2", "not a cell"), ("A1048577", "not a cell"),
                     ("A0", "not a cell"), ("1A", "not a cell"), ("A-1", "not a cell")):
    _refused(_inline_sheet([_HEAD, [("A2", "001"), ("B2", "1"), (_ref, "far")]]), "xlsx", _words, f"a cell at {_ref}")
_far = _inline_sheet([_HEAD + [("XFD1", "a note far right")], [("A2", "001"), ("B2", "1"), ("D2", "번역"), ("XFD2", "x")]])
_far_rows = script._xlsx_rows(_far, "far.xlsx", None)
check(max(len(r) for r in _far_rows) <= len(script.COLUMNS),
      f"a row keeps only the header's own columns, not a list up to its last cell ({max(len(r) for r in _far_rows)})")
check(script.read(_far, "xlsx", "far.xlsx")[0]["translation"] == "번역", "a sheet with a cell at XFD still reads")
_norefs = _inline_sheet([[(None, "page"), (None, "balloon"), (None, "original"), (None, "translation")],
                         [(None, "001"), (None, "1"), (None, JI), (None, "참조 없는 칸")]])
try:
    _nr = script.read(_norefs, "xlsx", "norefs.xlsx")
except ValueError as e:
    _nr = [{"error": str(e)}]
check(_nr and _nr[0].get("original") == JI and _nr[0].get("translation") == "참조 없는 칸",
      f"cells without a reference are read in their order ({_nr})")
_rows_cap = script.MAX_ROWS
script.MAX_ROWS = 3
try:
    try:
        script._xlsx_rows(_inline_sheet([_HEAD] + [[("A%d" % i, "001"), ("B%d" % i, "1")] for i in range(2, 8)]),
                          "many.xlsx", None)
        check(False, "a sheet with more rows than a script holds is refused while it is read")
    except ValueError as e:
        check("a script holds at most 3" in str(e), f"a sheet with more rows than a script holds is refused while read: {e}")
finally:
    script.MAX_ROWS = _rows_cap

# ---------------------------------------------------------------- a csv field past csv's own limit
# Python's csv module raises csv.Error for a field over 131072 characters, and csv.Error is NOT a ValueError, so the
# route let it through and answered 500. It is one plain refusal now.
long_cell = ("page,balloon,original,translation\n001,1," + JI + "," + "x" * 140000 + "\n").encode()
try:
    script.read(long_cell, "csv", "long.csv")
    check(False, "a csv cell over csv's own field limit is refused")
except ValueError as e:
    check("csv" in str(e) and "not a readable" in str(e), f"a csv cell over the field limit is a plain ValueError: {e}")
check(not issubclass(csv.Error, ValueError), "csv.Error is not a ValueError (so the module must catch it)")

# ---------------------------------------------------------------- a blank row is skipped
# The reader always skipped an all-empty row; this pins it for the shapes a real writer makes. (It was reported once as a
# defect from a fixture of mine that wrote the literal text "None" into a cell — no code change was needed.)
for label, blob in (
        ("a row with empty cells", script_zip(rows=(("page", "balloon", "original", "translation"),
                                                    ("001", "1", "안녕", "Hello"),
                                                    ("", "", "", ""),
                                                    ("002", "1", "잘 가", "Bye")))),
        ("a row of empty cells before the data", script_zip(rows=(("page", "balloon", "original", "translation"),
                                                                  ("", "", "", ""),
                                                                  ("001", "1", "안녕", "Hello"))))):
    got = read_xlsx(blob)
    check(all(r["page"] for r in got) and len(got) >= 1, f"an .xlsx with {label} reads only its real rows")

blank_csv = ("page,balloon,original,translation\n001,1," + JI + ",Hello\n,,,\n002,1," + ZH + ",Bye\n").encode()
check([r["page"] for r in script.read(blank_csv, "csv", "b.csv")] == ["001", "002"],
      "a csv with a blank line in the middle skips it")

# ---------------------------------------------------------------- a .csv / .tsv is read row by row, as a sheet is
# Every row used to be built first and counted after, so a file of empty lines (ten million in 10 MB) cost about 800 MB
# before the count. A blank row is skipped as it comes, a row keeps only the header's own columns, and the count stops
# the reading as soon as it passes the cap.
_hdr = "page,balloon,translation,check\n"
check(script._csv_rows((_hdr + "\n,,,\n001,1,a,k\n\n").encode(), "r.csv")
      == [["page", "balloon", "translation", "check"], ["001", "1", "a", "k"]],
      "a csv's blank rows (an empty line, a row of separators) are skipped as they are read, never kept")
check(script._csv_rows(b"x,page,balloon,translation,check,page\nq,001,1,a,k,002\n", "c.csv")
      == [["page", "balloon", "translation", "check"], ["001", "1", "a", "k"]],
      "a csv row keeps only the header's own columns (the first of each name), as a sheet's does")
check(script._csv_rows(b"page\tballoon\ttranslation\tcheck\n\n\t\t\t\n001\t1\ta\tk\n", "t.tsv", "\t")
      == [["page", "balloon", "translation", "check"], ["001", "1", "a", "k"]],
      "a tsv's blank rows are skipped as they are read too")
try:
    _lead = [r["page"] for r in script.read(("\n\n" + _hdr + "001,1,a,k\n").encode(), "csv", "lead.csv")]
except ValueError as e:
    _lead = str(e)
check(_lead == ["001"], f"a csv with empty lines before its header reads: the first row with text is the header ({_lead})")
_rows_cap = script.MAX_ROWS
script.MAX_ROWS = 3
try:
    # past the cap, a field csv cannot read (over its own 131072 characters): the count stops the reading first
    _past = (_hdr + "001,1,a,k\n" * 4 + "001,1,a," + "x" * 140000 + "\n").encode()
    for _fmt, _blob in (("csv", _past), ("tsv", _past.replace(b",", b"\t"))):
        try:
            script.read(_blob, _fmt, "many." + _fmt)
            check(False, f"a {_fmt} with more rows than a script holds is refused")
        except ValueError as e:
            check("more than 3 rows" in str(e) and "a script holds at most 3" in str(e),
                  f"a {_fmt} with more rows than a script holds is refused as soon as the count passes it: {e}")
    check(len(script.read((_hdr + "\n" * 50 + "001,1,a,k\n,,,\n" * 3).encode(), "csv", "b.csv")) == 3,
          "blank rows do not count toward the cap")
finally:
    script.MAX_ROWS = _rows_cap
# what reading a csv of a million empty lines holds at once: the text and a row at a time, never a list per line (that
# was about 72 MB here), and the header is found without a list of the lines (about 8 MB)
import tracemalloc  # noqa: E402
_empty = (_hdr + "\n" * 1_000_000).encode()
_late = "\n" * 1_000_000 + _hdr
tracemalloc.start()
try:
    _got = script.read(_empty, "csv", "empty.csv")
    _peak = tracemalloc.get_traced_memory()[1] / 1e6
    tracemalloc.reset_peak()
    _base = tracemalloc.get_traced_memory()[0]
    _sep = script._csv_delimiter(_late)
    _peak_h = (tracemalloc.get_traced_memory()[1] - _base) / 1e6
finally:
    tracemalloc.stop()
check(_got == [] and _peak < 16, f"a csv of a million empty lines reads with a peak of {_peak:.1f} MB (under 16 MB)")
check(_sep == "," and _peak_h < 2,
      f"its header, after a million empty lines, is found with a peak of {_peak_h:.1f} MB (under 2 MB)")

# ---------------------------------------------------------------- "=" round-trips in all four formats
# The .txt reader kept the defusing apostrophe: `to_txt` writes `translation: '=x` (the same apostrophe .csv / .xlsx /
# .docx get), and the txt parser handed the value on without taking it off, so a line starting with "=" came back as
# "'=x" — a line that silently changed on a round trip. The separator space was the cause: the reader kept it, so
# _undefuse looked at a space instead of at the apostrophe.
for start in ("=", "+", "-", "@", "\t", "\r"):
    for fmt in script.SCRIPT_FORMATS:
        row = {"page": "001", "balloon": "1", "original": "x", "translation": start + "danger",
               "font": "round", "size": 1.0, "direction": "horizontal"}
        built, _name = script.build([row], fmt, "formula")
        back = script.read(built, fmt)
        check(back[0]["translation"] == start + "danger",
              f"a line starting with {start!r} comes back exact from .{fmt}")


# ---------------------------------------------------------------- the cleaned pages
clean_zip = io.BytesIO()
cname = jobs.write_cleaned("ch1", clean_zip)
check(cname.endswith("_clean.zip") and "ko" in cname, f"the cleaned .zip is named after the project and language ({cname})")
clean_zip.seek(0)
with zipfile.ZipFile(clean_zip) as z:
    names = z.namelist()
    check("001_clean.png" in names and "001_mask.png" in names, "a page gives a cleaned picture and a mask")
    stored_path = jobs.path("ch1", "clean", "001.png")
    entry = z.read("001_clean.png")
    with open(stored_path, "rb") as f:
        check(entry == f.read(), "the cleaned picture is the stored bytes, not re-encoded")
    im = Image.open(io.BytesIO(entry))
    src = Image.open(stored_path)
    check(im.size == src.size, "the cleaned picture is the stored size (never scaled)")
    mask = Image.open(io.BytesIO(z.read("001_mask.png")))
    check(mask.size == im.size, "the mask is the page's size")
    pixels = set(mask.get_flattened_data() if hasattr(mask, "get_flattened_data") else mask.getdata())
    check(mask.mode == "L" and pixels <= {0, 255}, "the mask is white-and-black only")
    check(pixels == {0, 255}, "the mask marks the erased letters white and the paper black")


# ---------------------------------------------------------------- line breaks through a spreadsheet
# the forms Excel, LibreOffice and Word write, and the forms this module writes, are read back as the break they are
BREAKS = [
    ("a\nb", "a plain newline"),
    ("Wait for me,\nplease!", "a line broken with a comma before it"),
    ("a\n\nb", "an empty line in the middle"),
    ("\na", "a break at the start"),
    ("a\n", "a break at the end"),
    ("a\r\nb", "a CR LF (read as one break)"),
]
for text, what in BREAKS:
    one = [{"page": "001", "balloon": 1, "original": text, "translation": text, "font": "", "size": "",
            "direction": "horizontal", "keep": False}]
    for fmt in ("csv", "xlsx", "docx", "txt"):
        back = script.read(script.build(one, fmt)[0], fmt)
        want = text.replace("\r\n", "\n")
        check(back[0]["original"] == want and back[0]["translation"] == want,
              f"{fmt}: {what} survives the round trip ({back[0]['original']!r})")

# what LibreOffice actually writes: one <t> with a literal LF inside it, and (for a docx) a <w:p> a line
def rewrite_xlsx_text(blob, fn):
    z = zipfile.ZipFile(io.BytesIO(blob))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as w:
        for n in z.namelist():
            b = z.read(n)
            if n == "xl/worksheets/sheet1.xml":
                b = fn(b.decode("utf-8")).encode("utf-8")
            w.writestr(n, b)
    return buf.getvalue()


def rewrite_docx(blob, fn):
    z = zipfile.ZipFile(io.BytesIO(blob))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as w:
        for n in z.namelist():
            b = z.read(n)
            if n == "word/document.xml":
                b = fn(b.decode("utf-8")).encode("utf-8")
            w.writestr(n, b)
    return buf.getvalue()


one = [{"page": "001", "balloon": 1, "original": "Wait for me,\nplease!", "translation": "기다려,\n제발!",
        "font": "", "size": "", "direction": "horizontal", "keep": False}]
# LibreOffice's form: the break as a LITERAL newline in the text node (not &#10;)
lo = rewrite_xlsx_text(script.build(one, "xlsx")[0], lambda x: x.replace("&#10;", "\n"))
check(script.read(lo, "xlsx")[0]["original"] == "Wait for me,\nplease!", "xlsx: LibreOffice's literal newline in <t> reads as a break")
# the old broken form: <t>a</t><br/><t>b</t> — runs glued. It must STILL read as a break (a file already saved that way)
old_form = rewrite_xlsx_text(script.build(one, "xlsx")[0],
                             lambda x: x.replace("<t xml:space=\"preserve\">Wait for me,\nplease!</t>",
                                                 "<t xml:space=\"preserve\">Wait for me,</t><br/><t xml:space=\"preserve\">please!</t>"))
check(script.read(old_form, "xlsx")[0]["original"] == "Wait for me,\nplease!",
      "xlsx: the run break a file saved by the old writer holds still reads as a break")
# a docx cell whose Enter is its own <w:p>: our own writer already writes it that way; Word's save keeps it, so read it
doc = rewrite_docx(script.build(one, "docx")[0],
                   lambda x: x.replace("<w:p><w:r><w:t xml:space=\"preserve\">Wait for me,</w:t></w:r></w:p>"
                                       "<w:p><w:r><w:t xml:space=\"preserve\">please!</w:t></w:r></w:p>",
                                       "<w:p><w:r><w:t xml:space=\"preserve\">Wait for me,</w:t></w:r></w:p>"
                                       "<w:p><w:r><w:t xml:space=\"preserve\">please!</w:t></w:r></w:p>"))
check(script.read(doc, "docx")[0]["original"] == "Wait for me,\nplease!", "docx: a cell's <w:p> a line reads as a break")
# and the Shift+Enter form (<w:br/>) is still a break
doc_br = rewrite_docx(script.build(one, "docx")[0],
                      lambda x: x.replace("<w:p><w:r><w:t xml:space=\"preserve\">Wait for me,</w:t></w:r></w:p>"
                                          "<w:p><w:r><w:t xml:space=\"preserve\">please!</w:t></w:r></w:p>",
                                          "<w:p><w:r><w:t xml:space=\"preserve\">Wait for me,</w:t><w:br/>"
                                          "<w:t xml:space=\"preserve\">please!</w:t></w:r></w:p>"))
check(script.read(doc_br, "docx")[0]["original"] == "Wait for me,\nplease!", "docx: Shift+Enter (<w:br/>) is still a break")

# an unchanged line written with a break is NOT counted as changed: it is written once and reads back the same
make_project(jobs, "brk", ["001"], {"001": [("bubble", "Wait for me,\nplease!", "기다려,\n제발!", False)]})
det = jobs.detail("brk")
for fmt in ("csv", "xlsx", "docx", "txt"):
    data, name = script.build(script.rows(det), fmt)
    back = script.read(data, fmt, name)
    answer = jobs.script_rows("brk", back)
    check(answer["lines"] == 0 and answer["skipped"] and answer["skipped"][0]["why"] == "same",
          f"{fmt}: an unchanged line with a break is not written again ({answer['lines']} written)")

# ---------------------------------------------------------------- a page a spreadsheet turned into a number
for n, saved_as in enumerate(("1", "001")):
    jid = f"num{n}"
    make_project(jobs, jid, ["001"], {"001": [("bubble", "一", "하나", False)]})
    # the export's own row (with its check value), its page cell as the spreadsheet saved it
    back = [dict(r, page=saved_as) for r in edited(export_now(jid), "001", 1, translation="새 번역")]
    answer = jobs.script_rows(jid, back)
    check(answer["lines"] == 1 and not answer["skipped"], f"a page saved as {saved_as!r} matches page 001 by its number")
    check(stored(jid, "001", 1) == "새 번역", f"…and the line is written (page {saved_as!r})")

# ---------------------------------------------------------------- the shown number, and every piece
make_project(jobs, "shown", ["001"], {"001": [("caption", "キャプション一", "캡션 하나", False),
                                              ("bubble", "吹き出し一", "말풍선 하나", False),
                                              ("sfx", "ドン", "쾅", False),
                                              ("bubble", "吹き出し二", "말풍선 둘", False),
                                              ("caption", "看板の字", "간판 글씨", False)]})
det = jobs.detail("shown")
srows = script.rows(det)
check(len(srows) == 5, f"every lettered piece is a row ({len(srows)})")
check([r["balloon"] for r in srows] == [1, 2, 3, 4, 5],
      f"the numbers are the ones the page shows, not a count of balloons ({[r['balloon'] for r in srows]})")
# the decisive case: a caption above the balloons. The page numbers every piece in reading order, so with the caption
# at id 9 the first balloon's SHOWN number is 2 while it is only the first balloon: a balloon count would call it 1,
# which is the caption's line. (The fixture's ids are set so the two numberings cannot agree by accident.)
make_project(jobs, "offby", ["001"], {"001": [("caption", "キャプション", "캡션", False),
                                              ("bubble", "吹き出し", "말풍선", False)]})
off = jobs.path("offby", "layout", "001.json")
with open(off, encoding="utf-8") as f:
    lay = json.load(f)
lay["units"][0]["id"] = 9        # the caption keeps its reading-order place but has an id of its own
lay["units"][1]["id"] = 2        # the first balloon is the page's line 2
with open(off, "w", encoding="utf-8") as f:
    json.dump(lay, f)
tr = jobs.path("offby", "trans", "001.json")
with open(tr, encoding="utf-8") as f:
    t = json.load(f)
t["units"] = {"9": {"src": "キャプション", "tr": "캡션"}, "2": {"src": "吹き出し", "tr": "말풍선"}}
with open(tr, "w", encoding="utf-8") as f:
    json.dump(t, f)
orows = script.rows(jobs.detail("offby"))
check([r["balloon"] for r in orows] == [9, 2],
      f"the row's number is the page's own (9, 2), never a balloon count (1, 2) ({[r['balloon'] for r in orows]})")
answer = jobs.script_rows("offby", edited(export_now("offby"), "001", 2, translation="새 말풍선"))
check(answer["lines"] == 1 and stored("offby", "001", 2) == "새 말풍선",
      f"page line 2 is the balloon the page shows, and it is the line written ({answer['lines']})")
check(stored("offby", "001", 9) == "캡션", "…and the caption is not touched")
check([r["kind"] for r in srows] == ["text", "balloon", "sfx", "balloon", "text"],
      f"a caption and a sign are rows of their own, with their kind ({[r['kind'] for r in srows]})")
check(srows[0]["original"] == "キャプション一" and srows[4]["original"] == "看板の字",
      "the caption's and the sign's text are in the script")
# the page's number is what the import uses: a caption's row finds the caption, not a balloon
# a caption is not a balloon: the import must write the CAPTION (id 1), not "the first balloon" (id 2)
answer = jobs.script_rows("shown", edited(export_now("shown"), "001", 1, translation="새 캡션"))
check(answer["lines"] == 1, f"row 1 writes line 1 (the caption), as the page numbers it ({answer['lines']})")
check(stored("shown", "001", 1) == "새 캡션", "…and it is the caption's line that changed")


# ---------------------------------------------------------------- the mask is what the erase took, and gated
make_project(jobs, "mask", ["001"], {"001": [("bubble", "あいう", "아이우", False)]})
buf = io.BytesIO()
jobs.write_cleaned("mask", buf)
buf.seek(0)
with zipfile.ZipFile(buf) as z:
    mask = np.array(Image.open(io.BytesIO(z.read("001_mask.png"))))
    raw = np.array(Image.open(jobs.path("mask", "masks", "001_text.png")))
check(mask.shape == raw.shape, "the mask is the page's size")
# the mask is the labelled area GROWN by the erase's own radius: strictly more white than the bare labels
bare = (raw == 1)
check(mask.sum() > bare.sum(), f"the mask is grown like the erase, not the bare labels ({int(mask.sum())} > {int(bare.sum())})")
from transapp.worker.common import dilate
want = dilate(bare, max(2, int(round(0.0035 * max(40, 60)))))
check(np.array_equal(mask > 0, want), "the growth is exactly inpaint.erase_mask's radius")
# the picture gate: a mask build waits for its place like the .cbz flattening
from transapp import picture_gate


class NoGate:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        self.calls.append("enter")
        return self

    def __exit__(self, *a):
        return False


gate_calls = NoGate()
real_held = picture_gate.held
picture_gate.held = lambda wait=None, gone=None: gate_calls
try:
    buf = io.BytesIO()
    jobs.write_cleaned("mask", buf)
finally:
    picture_gate.held = real_held
check(gate_calls.calls == ["enter"], f"the mask build holds a picture-gate place ({gate_calls.calls})")

# ---------------------------------------------------------------- text corners
# (a) an error cell is refused, not read as "#NAME?"
bad = rewrite_xlsx_text(script.build([{"page": "001", "balloon": 1, "original": "x", "translation": "y", "font": "",
                                       "size": "", "direction": "horizontal"}], "xlsx")[0],
                        lambda x: x.replace('t="inlineStr"', 't="e"').replace("<is><t xml:space=\"preserve\">x</t></is>", "<v>#NAME?</v>"))
try:
    script.read(bad, "xlsx")
    check(False, "a spreadsheet error cell is refused")
except ValueError as e:
    check("error cell" in str(e), f"a spreadsheet error cell is refused: {e}")
# (b) U+FFFE / U+FFFF and half a surrogate pair do not break a file (they are not characters)
odd = [{"page": "001", "balloon": 1, "original": "a\ufffeb", "translation": "x\ud800y", "font": "", "size": "",
        "direction": "horizontal"}]
for fmt in ("csv", "xlsx", "docx", "txt"):
    back = script.read(script.build(odd, fmt)[0], fmt)
    check(back[0]["original"] == "ab" and back[0]["translation"] == "xy",
          f"{fmt}: U+FFFE and half a surrogate pair are dropped, the rest survives")
# (c) _xHHHH_ is decoded
check(script._decode_x_escapes("bell_x0007_here") == "bell\x07here", "_xHHHH_ is decoded back to its character")
xls = rewrite_xlsx_text(script.build([{"page": "001", "balloon": 1, "original": "bell_x0007_here", "translation": "t",
                                       "font": "", "size": "", "direction": "horizontal"}], "xlsx")[0],
                        lambda x: x.replace("bell_x0007_here", "bell_x005F_x0007_here"))
check(script.read(xls, "xlsx")[0]["original"] == "bell_x0007_here",
      "an escaped literal (_x005F_x0007_) reads as the text, not a bell")

# ---------------------------------------------------------------- a trimmed .txt continuation
make_project(jobs, "txtc", ["001"], {"001": [("bubble", "one\n\nthree", "하나\n\n셋", False)]})
txt = script.build(script.rows(jobs.detail("txtc")), "txt")[0].decode("utf-8")
trimmed = txt.replace("| \n", "|\n")     # an editor that trims trailing spaces
back = script.read(trimmed.encode("utf-8"), "txt")
check(back[0]["translation"] == "하나\n\n셋" and back[0]["original"] == "one\n\nthree",
      f"a trimmed continuation line keeps the rest of the line ({back[0]['translation']!r})")
# and the untouched line is not written again
answer = jobs.script_rows("txtc", back)
check(answer["lines"] == 0, f"…and it is not counted as a change ({answer['lines']})")

# ---------------------------------------------------------------- the answer is complete
make_project(jobs, "ans", ["001"], {"001": [("bubble", "あ", "아", False)]})
answer = jobs.script_rows("ans", edited(export_now("ans"), "001", 1, translation="새"))
check("lettering" in answer and answer["lettering"] in ("done", "queued", "none"),
      f"the answer says how the lettering went ({answer.get('lettering')!r})")
answer = jobs.script_rows("ans", edited(export_now("ans"), "001", 1, original="", translation=""))
check(answer["ignored"] and answer["lines"] == 0, f"a row with no text is named in ignored ({answer['ignored']})")
check(answer["lettering"] == "none", f"nothing written: the lettering is \"none\", edit_many's word ({answer['lettering']!r})")

# ---------------------------------------------------------------- small ones
# a project of more than 5000 pieces is still exportable (300 pages at 17 pieces = 5100)
big = {"pages": [{"name": f"{n:03d}", "units": [{"id": i, "kind": "bubble", "bubble": True, "src": "a", "tr": "b"}
                                                for i in range(1, 18)]} for n in range(1, 301)]}
check(len(script.rows(big)) == 5100, "a 300-page project of 17 pieces a page exports (5100 rows)")
# the bridge's import description names the script's own limits, not the page upload's
import json as _json
for path in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mcp", "tools.json"),):
    with open(path, encoding="utf-8") as f:
        tools = _json.load(f)["tools"]
    imp = next(t for t in tools if t["name"] == "import_script")
    check("upload zip's own directory limits" not in imp["description"]
          and "max_script_mb" in imp["description"], "the import's description names the script's own limit")


# ---------------------------------------------------------------- a real LibreOffice round trip
# An untouched file opened and saved by LibreOffice came back with the break gone. The formats
# are checked through LibreOffice 25.8 when it is installed; where it is not, the written
# form is checked instead, so the rule is still proven on a machine without it.
import shutil as _shutil
import subprocess as _subprocess
import tempfile as _tempfile

LO = _shutil.which("soffice") or _shutil.which("libreoffice")
break_rows = [{"page": "001", "balloon": 1, "original": "Wait for me,\nplease!", "translation": "기다려,\n제발!",
               "font": "", "size": "", "direction": "horizontal", "keep": False},
              {"page": "001", "balloon": 2, "original": "Fine.", "translation": "좋아.", "font": "", "size": "",
               "direction": "horizontal", "keep": False}]
if LO:
    work = _tempfile.mkdtemp(prefix="lo-", dir=root)   # my scratch: the profile and the files go here
    try:
        prof = "file://" + work + "_prof"
        for fmt in ("xlsx", "docx"):
            src = os.path.join(work, "s." + fmt)
            with open(src, "wb") as f:
                f.write(script.build(break_rows, fmt)[0])
            out = os.path.join(work, "out")
            os.makedirs(out, exist_ok=True)
            r = _subprocess.run([LO, "-env:UserInstallation=" + prof, "--headless", "--norestore", "--nologo",
                                 "--nodefault", "--convert-to", fmt, "--outdir", out, src],
                                capture_output=True, timeout=240)
            saved = os.path.join(out, "s." + fmt)
            if not os.path.exists(saved):
                check(False, f"LibreOffice saved the {fmt} ({r.stderr[-200:]})")
                continue
            with open(saved, "rb") as f:
                back = script.read(f.read(), fmt)
            check(back[0]["original"] == "Wait for me,\nplease!" and back[0]["translation"] == "기다려,\n제발!",
                  f"an untouched .{fmt} saved by LibreOffice keeps its break ({back[0]['original']!r})")
            check(back[1]["translation"] == "좋아.", f"…and the other line is unchanged too ({fmt})")
    finally:
        _shutil.rmtree(work, ignore_errors=True)
else:
    for fmt in ("xlsx", "docx"):
        blob = script.build(break_rows, fmt)[0]
        if fmt == "xlsx":
            text = zipfile.ZipFile(io.BytesIO(blob)).read("xl/worksheets/sheet1.xml").decode()
            check("&#10;" in text and "<br/>" not in text,
                  "xlsx writes one <t> with &#10; (LibreOffice not installed here)")
        else:
            text = zipfile.ZipFile(io.BytesIO(blob)).read("word/document.xml").decode()
            check("<w:br/>" not in text and text.count("<w:p>") >= 4,
                  "docx writes one <w:p> a line (LibreOffice not installed here)")


# ---------------------------------------------------------------- tsv: the csv reader and writer with a tab
check("tsv" in script.SCRIPT_FORMATS, f"tsv is one of the formats ({script.SCRIPT_FORMATS})")
trows = [{"page": "001", "balloon": 1, "original": "a\tb", "translation": "c\td", "font": "", "size": "",
          "direction": "horizontal"}]
tb, tname = script.build(trows, "tsv")
check(tname.endswith(".tsv") and tb.startswith(b"\xef\xbb\xbf"), "tsv: a .tsv name and the BOM, as the csv")
check(b"page\tballoon\toriginal" in tb, "tsv: the header is separated by tabs")
tback = script.read(tb, "tsv")
check(tback[0]["original"] == "a\tb" and tback[0]["translation"] == "c\td",
      f"tsv: a tab inside a cell is quoted and comes back ({tback[0]['original']!r})")
# the same rows as csv and as tsv hold the same values
cback = script.read(script.build(trows, "csv")[0], "csv")
check([(r["page"], r["balloon"], r["original"], r["translation"]) for r in tback]
      == [(r["page"], r["balloon"], r["original"], r["translation"]) for r in cback],
      "tsv and csv read to the same rows")
# a tsv saved by a spreadsheet with a leading BOM and CRLF
crlf = b"\xef\xbb\xbf" + "page\tballoon\ttranslation\r\n001\t1\tnew\r\n".encode("utf-8")
check(script.read(crlf, "tsv")[0]["translation"] == "new", "tsv: a BOM and CRLF (a spreadsheet's save) read fine")


# ---------------------------------------------------------------- a genuine apostrophe survives
for text in ("'- quoted dash", "'=not a formula", "'plain", "'", "''two"):
    one = [{"page": "001", "balloon": 1, "original": text, "translation": text, "font": "", "size": "",
            "direction": "horizontal"}]
    for fmt in script.SCRIPT_FORMATS:
        back = script.read(script.build(one, fmt)[0], fmt)
        check(back[0]["original"] == text and back[0]["translation"] == text,
              f"{fmt}: a line's own leading apostrophe survives ({text!r} -> {back[0]['original']!r})")


# ---------------------------------------------------------------- a word processor's formatting reads as the same text
# A word processor writes formatting round every cell (LibreOffice: tcPr / tcW / tcBorders round the cell, pPr / pStyle /
# bidi / jc and an rPr round the paragraph, an rPr round the run). It is parsed, never built: a tab STOP inside pPr is
# not a tab in the text, a bookmark or a spelling mark is no text, and a run's own tab still is one.
def word_processor_shape(xml):
    """Our own document.xml with LibreOffice's formatting round every cell, paragraph and run."""
    xml = xml.replace("<w:tc>", '<w:tc><w:tcPr><w:tcW w:w="1102" w:type="dxa"/><w:tcBorders></w:tcBorders></w:tcPr>')
    xml = xml.replace("<w:p>", '<w:p><w:pPr><w:pStyle w:val="TableContents"/><w:bidi w:val="0"/><w:jc w:val="start"/>'
                               "<w:rPr></w:rPr></w:pPr>")
    return re.sub(r"<w:r>(?=<w:t)", "<w:r><w:rPr></w:rPr>", xml)


def with_tab_stops(xml):
    """…and, on top, a tab stop in every paragraph, a bookmark and a spelling mark round every run."""
    xml = xml.replace("<w:pStyle ", '<w:tabs><w:tab w:val="left" w:pos="709"/></w:tabs><w:pStyle ')
    return xml.replace("<w:r>", '<w:proofErr w:type="spellStart"/><w:bookmarkStart w:id="0" w:name="b"/>'
                                '<w:bookmarkEnd w:id="0"/><w:r>')


plain = script.build(break_rows, "docx")[0]
_tabbed = rewrite_docx(plain, lambda x: x.replace('<w:t xml:space="preserve">Fine.</w:t>',
                                                   '<w:t xml:space="preserve">Fi</w:t><w:tab/><w:t xml:space="preserve">ne.</w:t>'))
_want = script.read(_tabbed, "docx")
check(_want[1]["original"] == "Fi\tne.", f"a run's own tab is a tab in the text ({_want[1]['original']!r})")
for _label, _fn in (("LibreOffice's formatting", word_processor_shape),
                    ("tab stops, bookmarks and spelling marks", lambda x: with_tab_stops(word_processor_shape(x)))):
    _got = script.read(rewrite_docx(_tabbed, _fn), "docx")
    check(_got == _want, f"docx: a cell under {_label} reads as the same text ({_got[1]['original']!r})")

# a script of MAX_ROWS rows saved by a word processor: about 13 elements a cell, more than XML_KEPT in all, is read,
# because only its text's own elements are built (deflated, as a word processor saves it: about 48 MB unpacked)
with zipfile.ZipFile(io.BytesIO(script.build(_big, "docx")[0])) as _z:
    _doc = word_processor_shape(_z.read("word/document.xml").decode("utf-8")).encode("utf-8")
_buf = io.BytesIO()
with zipfile.ZipFile(_buf, "w", zipfile.ZIP_DEFLATED) as _w:
    _w.writestr("word/document.xml", _doc)
_lo = _buf.getvalue()
_parsed = _doc.count(b"<w:")
del _doc
check(script.XML_KEPT < _parsed < script.XML_ELEMENTS,
      f"the word processor's {script.MAX_ROWS}-row docx parses more elements than a part may build ({_parsed})")
_lo_back = script.read(_lo, "docx", "lo.docx", limits=SCRIPT_CAP, file_bytes=SCRIPT_CAP)
check(len(_lo_back) == script.MAX_ROWS and _lo_back[-1]["translation"] == _big[-1]["translation"],
      f"…and it reads, every row ({len(_lo_back)})")


# ---------------------------------------------------------------- the font column: the font the letters on the page stand in
_mine, _other = langs.target("ko").fonts[1:3]
_cases = [   # (what, the line's stored font, its report in out/<page>_fit.json, the font column)
    ("lettered by numbers in the project's font", _mine, {"look": "spec"}, ""),
    ("lettered by numbers in a font of its own", _mine, {"look": "spec", "font": _other}, _other),
    ("in its own font", _mine, {"font": _mine}, _mine),
    ("its own font is the project's", _mine, {}, _mine),
    ("its own font lacks a letter, the project's has them all", _mine, {"font_fallback": True}, ""),
    ("its own font lacks a letter, a third one has them all", _mine, {"font_fallback": True, "font": _other}, _other),
    ("no font of its own", None, {}, ""),
    ("a font this language does not offer", "en_comic", {}, ""),
    ("not lettered yet", _mine, None, _mine),
    ("a damaged report", _mine, "x", _mine)]
_fdir = make_project(jobs, "fonts", ["001"], {"001": [("bubble", f"line {n}", f"줄 {n}", False) for n in range(len(_cases))]})
with open(os.path.join(_fdir, "trans", "001.json"), encoding="utf-8") as f:
    _ftr = json.load(f)
for n, (_what, _own, _rep, _want) in enumerate(_cases):
    _ftr["units"][str(n + 1)].update({"font": _own} if _own else {})
with open(os.path.join(_fdir, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump(_ftr, f)
with open(os.path.join(_fdir, "out", "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({str(n + 1): c[2] for n, c in enumerate(_cases) if c[2] is not None}, f)
frows = script.rows(jobs.detail("fonts"), {"src": "ja", "dst": "ko"})
for (_what, _own, _rep, _want), r in zip(_cases, frows, strict=True):
    check(r["font"] == _want, f"font column, {_what}: {r['font']!r}, wanted {_want!r}")
check([r["font"] for r in script.rows(jobs.detail("fonts"))] == [c[3] for c in _cases], "… the same without the options handed over")
_ftab = script._csv_rows(script.build(frows, "csv")[0], "k")
check([r[_ftab[0].index("font")] for r in _ftab[1:]] == [c[3] for c in _cases], "… and so in the file")
with open(os.path.join(_fdir, "job.json"), encoding="utf-8") as f:
    _fjob = json.load(f)
with open(os.path.join(_fdir, "job.json"), "w", encoding="utf-8") as f:
    json.dump(dict(_fjob, redo=[{"page": "001", "what": "letter"}]), f)
_fwait = jobs.detail("fonts")
check(_fwait["pages"][0].get("relettering") is True and [r["font"] for r in script.rows(_fwait)][:3] == [_mine] * 3,
      f"a page still to be lettered again: the report is about the letters before, the lines' own fonts count ({[r['font'] for r in script.rows(_fwait)]})")


# ---------------------------------------------------------------- the size and direction columns: those of the letters on the page
_spec, _svg = {"mode": "agent", "look": "spec"}, {"mode": "agent", "look": "svg"}
_v, _h = "vertical", "horizontal"
_cases = [   # (what, the line's stored size and direction, its report, the size column, the direction column, … while it waits)
    ("lettered by numbers across, columns stored", 1.3, "v", dict(_spec, dir="h"), 1.3, _h, _v),
    ("lettered by numbers in columns, lines stored", 0.8, "h", dict(_spec, dir="v"), 0.8, _v, _h),
    ("lettered by numbers in columns, nothing stored", None, None, dict(_spec, dir="v"), "", _v, _h),
    ("drawn as a picture", 1.3, "v", dict(_svg, dir="h"), "", _h, _v),
    ("lettered as set", 1.3, "v", {"mode": "fit", "scale": 1.3, "dir": "v"}, 1.3, _v, _v),
    ("columns wanted, lettered across", 1.3, "v", {"mode": "fit", "scale": 1.3, "dir": "h", "dir_fallback": True}, 1.3, _h, _v),
    ("nothing set, lettered in columns", None, None, {"mode": "fit", "dir": "v"}, "", _v, _h),
    ("a report without a direction", 1.3, "v", {"mode": "fit"}, 1.3, _v, _v),
    ("not lettered yet", 1.3, "v", None, 1.3, _v, _v),
    ("a damaged report", 1.3, "v", "x", 1.3, _v, _v)]
_cdir = make_project(jobs, "columns", ["001"], {"001": [("bubble", f"line {n}", f"줄 {n}", False) for n in range(len(_cases))]})
with open(os.path.join(_cdir, "trans", "001.json"), encoding="utf-8") as f:
    _ctr = json.load(f)
for n, c in enumerate(_cases):
    _ctr["units"][str(n + 1)].update({k: v for k, v in (("scale", c[1]), ("dir", c[2])) if v is not None})
with open(os.path.join(_cdir, "trans", "001.json"), "w", encoding="utf-8") as f:
    json.dump(_ctr, f)
with open(os.path.join(_cdir, "out", "001_fit.json"), "w", encoding="utf-8") as f:
    json.dump({str(n + 1): c[3] for n, c in enumerate(_cases) if c[3] is not None}, f)
crows = script.rows(jobs.detail("columns"), {"src": "ja", "dst": "ko"})
for c, r in zip(_cases, crows, strict=True):
    check(r["size"] == c[4], f"size column, {c[0]}: {r['size']!r}, wanted {c[4]!r}")
    check(r["direction"] == c[5], f"direction column, {c[0]}: {r['direction']!r}, wanted {c[5]!r}")
_ctab = script._csv_rows(script.build(crows, "csv")[0], "k")
check([[r[_ctab[0].index(k)] for k in ("size", "direction")] for r in _ctab[1:]] == [[str(c[4]), c[5]] for c in _cases],
      "… and so in the file")
with open(os.path.join(_cdir, "job.json"), encoding="utf-8") as f:
    _cjob = json.load(f)
with open(os.path.join(_cdir, "job.json"), "w", encoding="utf-8") as f:
    json.dump(dict(_cjob, redo=[{"page": "001", "what": "letter"}]), f)
_cwait = script.rows(jobs.detail("columns"))
check([(r["size"], r["direction"]) for r in _cwait] == [("" if c[1] is None else c[1], c[6]) for c in _cases],
      f"a page still to be lettered again: the lines' own size and direction count ({[(r['size'], r['direction']) for r in _cwait]})")


# ---------------------------------------------------------------- the kind column: in every format, never read back
make_project(jobs, "kinds", ["001"], {"001": [("caption", "看板", "간판", False), ("sfx", "ドン", "쾅", False)]})
# (a "caption" in this fixture's own words = a piece off a balloon, so the page calls it text)
krows = script.rows(jobs.detail("kinds"))
# the page's own three-way rule (web/lines.js, the line editor's label): a sound, else a piece in a balloon, else a
# caption / a sign. The fixture's "caption" is a piece with no balloon, so it reads "text".
check([r["kind"] for r in krows] == ["text", "sfx"], f"a row carries its piece's kind ({[r['kind'] for r in krows]})")
_tables = {"csv": lambda b: script._csv_rows(b, "k"), "tsv": lambda b: script._csv_rows(b, "k", "\t"),
           "xlsx": lambda b: script._xlsx_rows(b, "k", None), "docx": lambda b: script._docx_rows(b, "k", None)}
for fmt in script.SCRIPT_FORMATS:
    data, name = script.build(krows, fmt)
    if fmt == "txt":
        check("(text · " in data.decode("utf-8") and "(sfx · " in data.decode("utf-8"),
              "txt: the kind leads each line's bracket")
    else:
        table = _tables[fmt](data)
        head = [script._norm(c).lower() for c in table[0]]
        check(head[-2:] == ["kind", "check"] and [r[head.index("kind")] for r in table[1:]] == ["text", "sfx"],
              f"{fmt}: the kind column sits before the check column, with each piece's kind ({head})")
    back = script.read(data, fmt, name)
    check(all({"page", "balloon", "original", "translation", "check"} <= set(r) and "kind" not in r for r in back),
          f"{fmt}: the kind is not read back ({sorted(back[0])})")
# a kind changed in the file changes nothing: the rows are the same lines, so nothing is written (the caption is the
# same line; the sound effect stays kept as drawn, as a project without lettered sound effects keeps it)
_csv_k = script.build(krows, "csv")[0].replace(b",text,", b",balloon,").replace(b",sfx,", b",text,")
answer = jobs.script_rows("kinds", script.read(_csv_k, "csv"))
check(answer["lines"] == 0 and [s["why"] for s in answer["skipped"]] == ["same", "kept as drawn"],
      f"a kind changed in the file is not an edit ({answer['lines']} written, {answer['skipped']})")

# ---- one bad row is skipped alone, with its own reason: the whole script is not refused, and the reason carries its
# page (the multi-page edit's own refusal says "line 1" with no page, which in a 300-page script names nothing)
# Each case imports into a SEEDED project of its own (a project written from the same rows), so the rows being imported
# are the exported ones and no earlier case's write is left in the stored lines.
_SEED = {"001": [("bubble", "一つ", "하나", False), ("bubble", "二つ", "둘", False)],
         "002": [("bubble", "三つ", "셋", False)]}


def seeded(jid):
    make_project(jobs, jid, ["001", "002"], _SEED)
    return export_now(jid)


def import_one(jid, rows_in, fmt="csv"):
    """The exported rows (one changed) -> the import's answer, through the reader and script_rows."""
    data, name = script.build(rows_in, fmt)
    return jobs.script_rows(jid, script.read(data, fmt, name))


# the translation cell emptied
_base = seeded("bad_empty")
_ans = import_one("bad_empty", [dict(r, translation="") if (r["page"], r["balloon"]) == ("002", 1) else r
                                for r in _base])
check(_ans["lines"] == 0
      and [s for s in _ans["skipped"] if s["why"] == "the translation is empty"]
      == [{"page": "002", "line": 1, "why": "the translation is empty"}],
      f"an emptied translation cell skips that row alone, naming its page ({_ans['skipped']})")

# the same line claimed twice: BOTH rows are skipped, whichever text each carries
_base = seeded("bad_twice")
_row_of = {(r["page"], r["balloon"]): r for r in _base}
_ans = import_one("bad_twice", _base + [dict(_row_of[("001", 1)], translation="둘!")])
check(_ans["lines"] == 0
      and [s for s in _ans["skipped"] if s["why"] == "the line is in the script twice"]
      == [{"page": "001", "line": 1, "why": "the line is in the script twice"}],
      f"a line in the script twice is skipped, and the line is left as it was ({_ans['skipped']})")
check([s["why"] for s in _ans["skipped"]].count("same") == 3,
      f"…while every row whose text is unchanged is still reported as such ({_ans['skipped']})")

# a translation past the limit
_base = seeded("bad_long")
_ans = import_one("bad_long", [dict(r, translation="가" * (2000 + 1)) if (r["page"], r["balloon"]) == ("001", 2)
                               else r for r in _base])
check(_ans["lines"] == 0
      and [s for s in _ans["skipped"] if s["why"] == "longer than 2000 characters"]
      == [{"page": "001", "line": 2, "why": "longer than 2000 characters"}],
      f"a translation past 2000 characters skips that row alone ({_ans['skipped']})")

# …and a good row BESIDE a bad one is still written: the whole import is not refused
_base = seeded("bad_mixed")
_rows = []
for r in _base:
    r = dict(r)
    if (r["page"], r["balloon"]) == ("001", 1):
        r["translation"] = "고친 하나"
    if (r["page"], r["balloon"]) == ("002", 1):
        r["translation"] = ""
    _rows.append(r)
_ans = import_one("bad_mixed", _rows)
check(_ans["lines"] == 1 and stored("bad_mixed", "001", 1) == "고친 하나"
      and {"page": "002", "line": 1, "why": "the translation is empty"} in _ans["skipped"],
      f"one bad row does not refuse the good ones beside it ({_ans['lines']} written, {_ans['skipped']})")

# ---- a .txt line typed without the | mark is skipped with its own reason, and nothing is written for that row
_base = seeded("bad_unmarked")
txt_out, name = script.build(_base, "txt")
_broken = txt_out.replace("translation: 셋".encode("utf-8"), "translation: 셋\nand more".encode("utf-8"))
_broken = _broken.replace("translation: 하나".encode("utf-8"), "translation: 고친 하나".encode("utf-8"))
_ans = jobs.script_rows("bad_unmarked", script.read(_broken, "txt", name))
check(any(s["why"] == "a line without | in the translation" for s in _ans["skipped"]),
      f"a .txt line without the | mark is skipped with its own reason ({_ans['skipped']})")
check(_ans["lines"] == 1 and stored("bad_unmarked", "001", 1) == "고친 하나",
      f"…and the other rows in that .txt are still imported ({_ans['lines']})")

fake.stop()
check.done()
