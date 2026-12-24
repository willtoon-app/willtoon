#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""T-TINYBOX v2 tests: drive the REAL `Jobs._tinybox_repair` with a stand-in, so the three outcomes are proved on the
patched code rather than on a re-implementation of it.

The stand-in replaces only the two things that talk to a model: `_split_page` (which answers from a script) and `_fit`.
Everything else — the guard, the decision to re-ask, the merge of the halves, the join, the logging — is the patched code
itself.

  1. FLAG -> the page is re-asked in halves -> the halves come back whole -> their result is used, no join.
  2. FLAG -> the halves are STILL shifted -> the join is applied, and the log says so.
  3. NO FLAG -> the result is the same object, untouched, and NO extra request is made (the call count proves it).

Run:  python tests/test_tinybox.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)   # tests -> repo root
sys.path.insert(0, BASE)

import transapp.jobs as J          # noqa: E402
import transapp.tinybox as TB      # noqa: E402

FAILS = []


def check(name, got, want):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": got {got!r}, wanted {want!r}"))
    if not ok:
        FAILS.append(name)


UNITS = [{"id": i + 1, "src": s, "kind": "text"} for i, s in enumerate(
    ["aaaa bbbb cccc", "dddd eeee ffff", "gggg hhhh iiii", "jjjj", "kkkk",
     "llll mmmm nnnn oooo pppp", "qqqq rrrr ssss tttt uuuu vvvv wwwww", "xxxx yyyy zzzz", "q"])]
GOOD = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "and"}
SHIFTED = {1: "one", 2: "two", 3: "three cut", 4: "four", 5: "five",
           6: "six cut", 7: "seven carries eight", 8: "eight cut", 9: "the whole tail of eight's sentence"}


def result(units, tr, names=None):
    return {"units": {str(u["id"]): {"src": u["src"], "tr": tr.get(u["id"], ""), "keep": False} for u in units},
            "names": dict(names or {})}


class Stand:
    """A Jobs whose two model-facing methods answer from a script."""
    def __init__(self, halves_answer, split_raises=None):
        self.halves_answer = halves_answer
        self.split_raises = split_raises
        self.logs = []
        self.split_calls = 0

    # --- the two stubs
    def _split_page(self, jid, page, units, ask, glossary, prev, opts, same_page, earlier, layer, depth, redo, plan):
        self.split_calls += 1
        if self.split_raises:
            raise self.split_raises
        return result(units, self.halves_answer)

    def log(self, m):
        self.logs.append(m)

    # --- the real method, bound to this stand-in
    def repair(self, units, first_answer):
        return J.Jobs._tinybox_repair(self, "jid", "007", units, units, {}, "", {"src": "ja", "dst": "en"},
                                      "", None, None, result(units, first_answer))


def case_no_flag():
    st = Stand(GOOD)
    first = result(UNITS, GOOD)
    out = st.repair(UNITS, GOOD)
    check("no flag: the result is the same text", out, first)
    check("no flag: no extra request", st.split_calls, 0)
    check("no flag: nothing logged", st.logs, [])


def case_halves_fix():
    st = Stand(GOOD)
    out = st.repair(UNITS, SHIFTED)
    check("halves fix it: the page was re-asked in halves", st.split_calls, 1)
    check("halves fix it: the halves' answer is used", {k: v["tr"] for k, v in out["units"].items()},
          {str(u["id"]): GOOD[u["id"]] for u in UNITS})
    check("halves fix it: nothing joined", out.get("_tinybox"), None)
    check("halves fix it: the log says the two-part answer is whole",
          any("two-part answer is whole" in m for m in st.logs), True)


def case_halves_still_shifted():
    st = Stand(SHIFTED)
    out = st.repair(UNITS, SHIFTED)
    check("still shifted: the page was re-asked", st.split_calls, 1)
    check("still shifted: the join is recorded", out.get("_tinybox"), [{"id": 9, "to": 8}])
    check("still shifted: the tail moved onto piece 8", out["units"]["8"]["tr"].endswith("sentence"), True)
    check("still shifted: the 1-character piece is emptied", out["units"]["9"]["tr"], "")
    check("still shifted: the log says so",
          any("still shifted after two parts" in m for m in st.logs), True)


def case_split_fails():
    st = Stand(GOOD, split_raises=RuntimeError("no model"))
    out = st.repair(UNITS, SHIFTED)
    check("a re-ask that cannot run: the first answer stands",
          {k: v["tr"] for k, v in out["units"].items()}, {str(u["id"]): SHIFTED[u["id"]] for u in UNITS})
    check("a re-ask that cannot run: it is logged",
          any("the first answer stands" in m for m in st.logs), True)


def case_two_char_word():
    """NO two-character source is tiny, in any script; one-character particles still are.

    This is the regression the app suite found (tests/test_jobs_reading_rules.py): a glossary re-ask of a two-character
    line was being re-asked in halves by the guard and joined, on a perfectly correct answer. The rule is now the simple
    one — only a ONE-character source is tiny — because a two-character source is a word in all three scripts the app
    reads, and because a script-specific test cannot cover them all: a kanji rule does not see Korean, the script with
    the most two-syllable words."""
    import transapp.tinybox as TB
    check("TINY_MAX is 1", TB.TINY_MAX, 1)
    # a two-character source is never tiny: Japanese word, verb, Korean word, Chinese word, kana fragment, digit pair
    for s in ("雨だ", "待て", "네가", "왜요", "是的", "はね", "37", "ZZ"):
        check(f"a 2-character source is not tiny ({s})", TB.tiny_source(s), False)
    # one character still is
    for s in ("は", "아", "2", "Z"):
        check(f"a 1-character source is tiny ({s})", TB.tiny_source(s), True)
    check("empty and whitespace sources are not tiny", (TB.tiny_source(""), TB.tiny_source(" ")), (False, False))
    # the whole guard, on a page shaped like the failing one: the two-character line answered with a sentence
    us = [{"id": 1, "src": "雨だ"}, {"id": 2, "src": "どこへ行く"}, {"id": 3, "src": "タロウ、待て"}]
    trs = {1: "It is raining.", 2: "Where are you going?", 3: "Wait, Taro!"}
    check("a correct short sentence over a 2-character word is not flagged", TB.flags(us, trs), [])
    # …and the Korean shape the kanji rule would have missed
    us_ko = [{"id": 1, "src": "네가"}, {"id": 2, "src": "어디 가"}]
    trs_ko = {1: "Is it you who is going?", 2: ""}
    check("a Korean 2-character word answered with a sentence is not flagged", TB.flags(us_ko, trs_ko), [])
    # and the real failure is still caught: a 1-character particle given a clause
    us2 = [{"id": 1, "src": "は"}, {"id": 2, "src": "長い文章がここにあります"}]
    trs2 = {1: "this whole clause belongs to the line above", 2: ""}
    check("a 1-character particle given a clause is still flagged", [i for i, _ in TB.flags(us2, trs2)], [1])


def main():
    case_two_char_word()
    case_no_flag()
    case_halves_fix()
    case_halves_still_shifted()
    case_split_fails()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        return 1
    print("all tinybox v2 tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
