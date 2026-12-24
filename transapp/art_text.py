# SPDX-License-Identifier: AGPL-3.0-only
"""🖼 "Text on the artwork": a project option, `art_text`.

- "all" (the default): every piece is translated, and the text drawn in the art (signs, clothing, screens, sound words)
  is lettered again to match the drawing (transapp/art_plan.py).
- "narration": speech bubbles, boxed captions and narration on a plain ground are translated; every other piece off a
  balloon (a sign, clothing, a screen, a sound word) is LEFT as in the original: not erased and not lettered. It is kept
  like any line kept as drawn, so the lines list shows it as kept, and a person can translate it after all with the
  line's keep switch (its translation is made with the page's, as for every kept line, so that switch needs no new run).

Which piece off a balloon is narration: the reader marks it with its `ground` (worker/ground.py): "plain" (one flat
colour round it and between its letters, reaching well beyond it) or "art". A sound word (kind "sfx") is always left; a
piece with no mark (a text box a person added, a page read before the mark existed, a piece with too little ground
round it to tell) is translated.

One rule for every place that decides what is kept: translate.keep_default (the server), worker/common.keep_of (the erase
and the letterer) and art_plan._kept (the artwork planner).

A piece off a balloon that is ONLY a number (a page number, a panel number) stays as printed in both modes (`number`): it reads
the same in every language, so there is nothing to translate; lettered again it stood in another font, beside its place, or
as another number when it was misread."""
import re

MODES = ("all", "narration")
DEFAULT = "all"
BAD = "art_text: all (translate everything) or narration (speech bubbles and narration only)"


def mode(opts):
    """The project's mode; anything not known (an older project without the option) = the default."""
    v = (opts or {}).get("art_text") if isinstance(opts, dict) else None
    return v if isinstance(v, str) and v in MODES else DEFAULT


def check(v):
    """A given option value -> itself; anything but one of MODES raises ValueError (BAD)."""
    if not isinstance(v, str) or v not in MODES:
        raise ValueError(BAD)
    return v


NUMBER = re.compile(r"[\s\d()（）\[\]［］【】〔〕.．・·\-‐–—―－]+")   # digits of any width, brackets, dots and dashes round them
NUMBER_DIGITS = 4       # at most: a page, a panel, a year


def number(u):
    """True: this piece off a balloon is only a number as printed on a page or a panel ("6", "(14)", "- 3 -"). Not in a
    balloon (somebody says it), not a text box a person added, and not a number with anything else beside it ("6!", "100円")."""
    if not isinstance(u, dict) or u.get("bubble") is not None or u.get("hand") or not isinstance(u.get("src"), str):
        return False
    s = u["src"].strip()
    if len(s) > 2 and s[0] == s[-1] == "ー":   # (the dashes on both sides of a page number, read as the long vowel mark)
        s = s[1:-1]
    return bool(NUMBER.fullmatch(s)) and 1 <= sum(c.isdigit() for c in s) <= NUMBER_DIGITS


def left(u, opts):
    """True: in "narration" mode this piece stays as in the original (a sound word, or a piece on drawn art, off any
    balloon). Never a piece in a balloon, and never a text box a person added (they added it to have it translated)."""
    if mode(opts) != "narration" or not isinstance(u, dict):
        return False
    if u.get("bubble") is not None or u.get("hand"):
        return False
    return u.get("kind") == "sfx" or u.get("ground") == "art"
