# SPDX-License-Identifier: AGPL-3.0-only
"""Makes fonts/WilltoonSigns-Bold.ttf: the picture signs comics use beside their words (an anger mark, sweat drops, a sleep sign, the
common faces: transapp/art_text.py SIGNS), cut out of Noto Emoji, the one-colour one. The lettering borrows them for a line whose
font lacks them (transapp/worker/fonts.py LENDERS); nobody is offered this font and no page loads it.

    python tools/signs_font.py <NotoEmoji[wght].ttf>     # needs fontTools; writes the font and prints its size and SHA-256

Noto Emoji: github.com/google/fonts, ofl/notoemoji, version 3.002, SIL Open Font License 1.1 (fonts/licences/OFL-NotoEmoji.txt; it
reserves no font name). The cut is a Modified Version, so it has a name of its own; the copyright and licence lines stay in it. What
is changed: the weight is fixed at Bold, every other sign is left out, and a sign is as wide as a Chinese character and stands as
high as one (Noto's are a quarter wider and hang lower). The same file comes out every time. After a change: the web copy
(python deploy/tools/web_fonts.py), its entry in tools/models.json, THIRD_PARTY.md.
"""
import hashlib
import os
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(REPO, "fonts", "WilltoonSigns-Bold.ttf")
SOURCE = "de6c18832938afc99caf132b39d6a30a19bac7f2e812e28db2535b4608d27551"   # the SHA-256 of the font it is cut from
FAMILY, WEIGHT = "Willtoon Signs", 700
EM = 2600                       # the width of every sign in Noto Emoji, in its own units: here that is one em
UP = 310                        # the signs are raised by this (units), to the height of a Chinese character's middle
ASCENT, DESCENT = 2288, 312     # 0.88 and 0.12 em, as the Japanese and Chinese faces have them


def cut(source, signs):
    """-> the cut font (a fontTools TTFont)."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer
    f = instancer.instantiateVariableFont(TTFont(source, recalcTimestamp=False), {"wght": WEIGHT})
    o = subset.Options()
    o.layout_features, o.hinting, o.notdef_outline, o.name_IDs, o.glyph_names = [], False, True, ["*"], False
    s = subset.Subsetter(o)
    s.populate(unicodes=[ord(c) for c in signs])
    s.subset(f)
    lacks = [c for c in signs if ord(c) not in f.getBestCmap()]
    if lacks:
        raise SystemExit(f"the source lacks {lacks}")
    glyf = f["glyf"]
    for name in f.getGlyphOrder():
        g = glyf[name]
        if g.isComposite():
            raise SystemExit(f"{name} is put together from other glyphs: raise those instead")
        if g.numberOfContours > 0:
            g.coordinates.translate((0, UP))
            g.recalcBounds(glyf)
    f["head"].unitsPerEm = EM
    hhea, os2 = f["hhea"], f["OS/2"]
    hhea.ascent, hhea.descent, hhea.lineGap = ASCENT, -DESCENT, 0
    os2.sTypoAscender, os2.sTypoDescender, os2.sTypoLineGap = ASCENT, -DESCENT, 0
    os2.usWinAscent, os2.usWinDescent, os2.usWeightClass = ASCENT, DESCENT, WEIGHT
    os2.fsSelection = os2.fsSelection & ~0x41 | 0x20   # Bold, not Regular, not Italic
    f["head"].macStyle = 1
    names = f["name"]
    keep = {n: names.getDebugName(n) for n in (0, 13, 14)}   # copyright, licence, the licence's address
    names.names = []
    for n, text in {**keep, 1: FAMILY, 2: "Bold", 3: "WilltoonSigns-Bold;1.000", 4: FAMILY + " Bold", 5: "Version 1.000; cut from Noto Emoji 3.002",
                    6: "WilltoonSigns-Bold"}.items():
        if text:
            names.setName(text, n, 3, 1, 0x409)
    return f


def main(source, out=OUT):
    sys.path.insert(0, REPO)
    from transapp.art_text import SIGNS
    with open(source, "rb") as fh:
        got = hashlib.sha256(fh.read()).hexdigest()
    if got != SOURCE:
        raise SystemExit(f"another file than the one this font is cut from: SHA-256 {got}")
    cut(source, SIGNS).save(out)
    with open(out, "rb") as fh:
        data = fh.read()
    print(f"{out}: {len(SIGNS)} signs, {len(data)} bytes, SHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
