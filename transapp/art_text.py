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

A piece off a balloon that is ONLY a number (a page number, a panel number) stays as printed in both modes (`number`), and so does
a piece that is ONLY an address or an @name (`address`): it reads the same in every language, so there is nothing to translate;
lettered again it stood in another font, beside its place, or as another number or name when it was misread. So does a piece
that is ONLY a drawn sign (`sign`: an anger mark, a sweat drop, a sleep sign). `same` = any of these."""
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


# one word: a mail address, an @name, a web address. A bare "place.end" only with an ending that is no word of its own ("tell.me",
# "stop.it" are words run together): the others need www, http or a path. Letters of the Latin script only, as in addresses.
_PLACE = r"(?:[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?\.)+"
_PATH = r"(?:/[^\s@]*|[?#][^\s@]+)?"
_ENDS, _WORDS = "com|net|org|biz|xyz|kr|jp|cn|tw|hk|vn|ru|ua|uk", "info|io|tv|eu|app|dev|blog|shop|site|gg|ly|cc|fm"
_SURE = (r"(?:mailto:)?[a-z0-9._%+\-]+@" + _PLACE + r"[a-z]{2,}"
         r"|@(?=[0-9_.]*[a-z])[a-z0-9_.]{2,40}"
         r"|(?:https?://|www\.)" + _PLACE + r"[a-z]{2,}" + _PATH
         + "|" + _PLACE + "(?:" + _ENDS + ")" + _PATH + "|" + _PLACE + "(?:" + _WORDS + r")/[^\s@]+")
ADDRESS = re.compile(_SURE + "|" + _PLACE + "(?:" + _WORDS + ")" + _PATH + "|" + _PLACE + r"[a-z]{2,}/[^\s@]+", re.I)
# in a balloon somebody speaks, and the reader runs words together ("SONO.IO", "SOU.EU", "NO.TV", "I.DO/YOU"): only the sure forms
SAID = re.compile(_SURE, re.I)
WIDE = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}   # full-width letters and signs -> the plain ones


def address(u):
    """True: this piece is only an address or an @name as printed ("name@example.com", "www.example.com/name", "@name"), or several of
    them. In a balloon only when its words cannot be speech (SAID); not a text box a person added, and not an address with words beside it."""
    if not isinstance(u, dict) or u.get("hand") or not isinstance(u.get("src"), str):
        return False
    words = [w.strip("()[]<>,;|・·") for w in u["src"].translate(WIDE).split()]
    words = [w[:-1] if w.endswith((".", ":")) else w for w in words if w]
    return bool(words) and all((ADDRESS if u.get("bubble") is None else SAID).fullmatch(w) for w in words)


# The picture signs comics use beside their words, as the reader writes them. fonts/WilltoonSigns-Bold.ttf has exactly these (tools/signs_font.py
# cuts it): it lends them to a line whose font lacks them (worker/fonts.py).
SIGNS = "⚡💢💣💤💥💦💧💨💫💡💔🔥💀👀👍👏🙏👊✌🎉😀😂😅😆😉😊😍😘😎😢😭😠😡😤😨😱😳😴😵🤔🥺"
_JOINS = "\ufe0e\ufe0f\u200d"   # "as text", "as a picture", "one picture with the next"
SUNG = "♩♪♫♬♭♮♯♥♡❤★☆"   # notes, hearts and stars: a balloon with nothing else in it stays as drawn too; beside words they are lettered


def sign(u):
    """True: this piece is only one or more picture signs (💢, 💦💦), in a balloon too: the drawn one stays. Not one with a word or a mark
    beside it ("💢!"), and not a text box a person added. Hearts, stars and notes of the plain kind (SUNG: ♥ ★ ♪) stay as drawn when they
    are all a balloon holds; off balloons they often end a line read in two pieces and are lettered as ever."""
    if not isinstance(u, dict) or u.get("hand") or not isinstance(u.get("src"), str):
        return False
    s = [c for c in u["src"] if not c.isspace() and c not in _JOINS]
    return bool(s) and all(c in SIGNS or 0x1F300 <= ord(c) <= 0x1FAFF or u.get("bubble") is not None and c in SUNG for c in s)


def same(u):
    """True: this piece reads the same in every language, so it starts as in the original: only a number, an address or a sign."""
    return number(u) or address(u) or sign(u)


def left(u, opts):
    """True: in "narration" mode this piece stays as in the original (a sound word, or a piece on drawn art, off any
    balloon). Never a piece in a balloon, and never a text box a person added (they added it to have it translated)."""
    if mode(opts) != "narration" or not isinstance(u, dict):
        return False
    if u.get("bubble") is not None or u.get("hand"):
        return False
    return u.get("kind") == "sfx" or u.get("ground") == "art"
