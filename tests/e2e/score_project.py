# SPDX-License-Identifier: AGPL-3.0-only
"""Score a finished project without a model: what the plain checks (transapp/checks.py) see in every translated line, name
consistency against the project's glossary, how the lines were lettered, and the times. For comparing translator presets
on the same pages (before / after) and for the cross-translation matrix.

    python tests/e2e/score_project.py <project folder> [--json out.json] [--list lines.txt]

The numbers name suspicions, not verdicts: read the listing (--list) for the lines behind them.
"""
import argparse
import json
import os
import re
import statistics
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, REPO)
from transapp import checks, langs, translate  # noqa: E402


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def score(project):
    job = _read(os.path.join(project, "job.json")) or {}
    opts = job.get("options") or {}
    src, dst = opts.get("src", "ja"), opts.get("dst", "ko")
    glossary = job.get("glossary") or {}
    pages = sorted(f[:-5] for f in os.listdir(os.path.join(project, "layout")) if f.endswith(".json")) \
        if os.path.isdir(os.path.join(project, "layout")) else []
    lines, faults, modes, ratios, pic = [], {}, {}, [], {}
    n = {"pieces": 0, "kept_sfx": 0, "kept_unsure": 0, "to_translate": 0, "no_hard_flag": 0, "junk_src": 0, "sfx": 0,
         "names_seen": 0, "names_ok": 0, "lettered": 0, "clean": 0, "glossary_bad": 0}
    all_src = []
    for p in pages:
        all_src += [u.get("src") or "" for u in (_read(os.path.join(project, "layout", p + ".json")) or {}).get("units") or []]
    # glossary entries that break the glossary rule (a line, an everyday word, a changed numeral, a name never printed)
    n["glossary_bad"] = sum(1 for a, b in glossary.items() if checks.glossary_faults(a, b, src, all_src))
    opts.setdefault("src", src)
    for p in pages:
        lay = _read(os.path.join(project, "layout", p + ".json")) or {}
        tr = (_read(os.path.join(project, "trans", p + ".json")) or {}).get("units") or {}
        fit = _read(os.path.join(project, "out", p + "_fit.json")) or {}
        for u in lay.get("units") or []:
            if not u.get("src"):
                continue
            k = str(u["id"])
            e = tr.get(k) or {}
            text = translate.tr_of(e)
            keep = bool(e.get("keep"))
            kind = translate.piece_kind(u)
            n["pieces"] += 1
            n["sfx"] += kind == "sfx"
            row = {"page": p, "id": u["id"], "kind": kind, "src": u["src"], "tr": text, "keep": keep, "faults": [],
                   "fit": (fit.get(k) or {}).get("mode", ""), "size": (fit.get(k) or {}).get("size"),
                   "pic": [str(f) for f in ((fit.get(k) or {}).get("faults") or [])]}
            if keep:
                n["kept_sfx" if kind == "sfx" else "kept_unsure"] += 1
                for f, hit in (("sfx_kept", checks.sfx_kept(u, e, opts)), ("speech_kept", checks.speech_kept(u, e, opts))):
                    if hit:   # a sound effect left as drawn although 🔊 is on; speech left as a sound effect
                        row["faults"].append(f)
                        faults[f] = faults.get(f, 0) + 1
                lines.append(row)
                continue
            if checks.junk_source(u["src"]) and not text:   # a stray reading the app left alone: nothing asked, nothing lettered
                n["kept_unsure"] += 1
                row["faults"].append("junk_left")
                lines.append(row)
                continue
            n["to_translate"] += 1
            if checks.junk_source(u["src"]):
                n["junk_src"] += 1
                row["faults"].append("junk_src")
            fs = checks.line_faults(u["src"], text, src, dst, opts.get("honorifics") or "drop",
                                    sfx=kind == "sfx")
            row["faults"] += fs
            for f in row["faults"]:
                faults[f] = faults.get(f, 0) + 1
            unflagged = not checks.hard(fs) and "junk_src" not in row["faults"]
            if unflagged:   # no hard text flag fired; it does not say the line is right (nobody judged the meaning)
                n["no_hard_flag"] += 1
            for f in row["pic"]:   # what the letterer itself reported for this piece: over, small, below, outside, on_ink, ink_left, order
                pic[f] = pic.get(f, 0) + 1
            if unflagged and not row["pic"] and (row["fit"] or not text):
                n["clean"] += 1   # no hard text flag and no picture fault
            if text and checks.letters(u["src"]) >= 4:
                ratios.append(langs.text_em(text, dst) / langs.text_em(u["src"], src))
            for a, b in glossary.items():   # a glossary name printed in this piece: is its agreed spelling in the line?
                # a name in Latin letters counts only as a whole word, in any case ("US" is not in "RUSSIA" or "JUST");
                # an entry that breaks the glossary rule (US = the pronoun) is no name to hold the line to
                if checks.glossary_faults(a, b, src):
                    continue
                if a and (re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", u["src"], re.I) if a.isascii()
                          else a in u["src"]):
                    n["names_seen"] += 1
                    hit = b.casefold() in text.casefold()
                    n["names_ok"] += hit
                    if not hit:
                        row["faults"].append(f"name:{a}")
                        faults["name"] = faults.get("name", 0) + 1
            if row["fit"]:
                n["lettered"] += 1
                modes[row["fit"]] = modes.get(row["fit"], 0) + 1
            lines.append(row)
    n["ok"] = n["no_hard_flag"]   # the old name of no_hard_flag, for older readers of score.json: it is no verdict
    out = {"project": os.path.basename(os.path.normpath(project)), "src": src, "dst": dst, "pages": len(pages), **n,
           "faults": dict(sorted(faults.items())), "modes": dict(sorted(modes.items())), "pic_faults": dict(sorted(pic.items())),
           "len_ratio_median": round(statistics.median(ratios), 2) if ratios else None,
           "glossary": len(glossary), "timings": job.get("timings") or {}, "state": job.get("state"),
           "strip_cut": job.get("strip_cut"), "lines": lines}
    return out


def one_line(s):
    f = " ".join(f"{k}={v}" for k, v in s["faults"].items()) or "-"
    m = " ".join(f"{k}={v}" for k, v in s["modes"].items()) or "-"
    pf = " ".join(f"{k}={v}" for k, v in (s.get("pic_faults") or {}).items()) or "-"
    return (f"{s['src']}->{s['dst']} pages={s['pages']} pieces={s['pieces']} kept(sfx/unsure)={s['kept_sfx']}/{s['kept_unsure']} "
            f"no_hard_flag={s['no_hard_flag']}/{s['to_translate']} clean={s.get('clean')}/{s['to_translate']} faults[{f}] "
            f"pic[{pf}] names={s['names_ok']}/{s['names_seen']} glossary_bad={s['glossary_bad']}/{s['glossary']} fit[{m}] "
            f"len={s['len_ratio_median']} t={s['timings'].get('total')}")


def listing(s):
    out = [one_line(s), ""]
    page = None
    for r in s["lines"]:
        if r["page"] != page:
            page = r["page"]
            out.append(f"--- page {page}")
        flag = (" KEPT" if r["keep"] else "") + (" !" + ",".join(r["faults"]) if r["faults"] else "") \
            + (" #" + ",".join(r["pic"]) if r.get("pic") else "")
        out.append(f"{r['id']:>3} {r['kind']:<7} {r['fit'] or '':<5}{flag}\n      {r['src']}\n   => {r['tr']}")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--json", default="")
    ap.add_argument("--list", default="")
    a = ap.parse_args()
    s = score(a.project)
    print(one_line(s))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
    if a.list:
        with open(a.list, "w", encoding="utf-8") as f:
            f.write(listing(s))
    return 0


if __name__ == "__main__":
    sys.exit(main())
