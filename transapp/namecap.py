# SPDX-License-Identifier: AGPL-3.0-only
"""A project name's one cap, the same rule as the page's web/namecap.js (both read tests/vectors/name_cap.json).

A name is cleaned first: line breaks and tabs become spaces, other control and format characters go (a zero-width joiner,
a zero-width non-joiner and the tag letters of a flag stay), runs of spaces become one, the ends are trimmed. Then it is
counted in grapheme clusters (what a reader sees as one character: a letter with its accents, an emoji with its skin
tone or a whole joined family, a flag), each 1 width unit, or 2 when it starts with a character of East Asian width W or
F (Hangul, kana, CJK, fullwidth forms, most emoji). A name may hold UNITS units (about 100 Latin or Cyrillic letters, 50
Korean, Japanese or Chinese ones) and BYTES bytes in UTF-8.
Change the cap here and in web/namecap.js; tests compare the two.

A name the person typed is refused past the cap (check); a name made from a file name or a link is cut to it at a word
boundary (cut). No package: the cluster rule below is Unicode's (UAX #29) for combining marks, spacing marks, joiners,
variation selectors, emoji modifiers, regional-indicator pairs and Hangul jamo; the Indic conjunct rule of Unicode 15.1 is
not followed (a Devanagari conjunct may count one more here than in a browser that follows it). A spacing mark is Mc
less the spec's exclusions, plus Thai SARA AM and Lao VOWEL SIGN AM (_SM_ADD / _SM_NOT); the page counts with the same
sets, so the two agree on every name. The categories are Unicode 15.0 (this Python's unicodedata): a mark assigned a
SpacingMark after 15.0 is unassigned here and so does not join."""
import unicodedata

UNITS = 100
BYTES = 1024
# East Asian Width W or F, as [first, last] pairs (Unicode 15.0; the same list as web/namecap.js NC_WIDE)
WIDE = (
# WIDE-BEGIN
    0x1100, 0x115F, 0x231A, 0x231B, 0x2329, 0x232A, 0x23E9, 0x23EC, 0x23F0, 0x23F0, 0x23F3, 0x23F3, 0x25FD, 0x25FE,
    0x2614, 0x2615, 0x2648, 0x2653, 0x267F, 0x267F, 0x2693, 0x2693, 0x26A1, 0x26A1, 0x26AA, 0x26AB, 0x26BD, 0x26BE,
    0x26C4, 0x26C5, 0x26CE, 0x26CE, 0x26D4, 0x26D4, 0x26EA, 0x26EA, 0x26F2, 0x26F3, 0x26F5, 0x26F5, 0x26FA, 0x26FA,
    0x26FD, 0x26FD, 0x2705, 0x2705, 0x270A, 0x270B, 0x2728, 0x2728, 0x274C, 0x274C, 0x274E, 0x274E, 0x2753, 0x2755,
    0x2757, 0x2757, 0x2795, 0x2797, 0x27B0, 0x27B0, 0x27BF, 0x27BF, 0x2B1B, 0x2B1C, 0x2B50, 0x2B50, 0x2B55, 0x2B55,
    0x2E80, 0x2E99, 0x2E9B, 0x2EF3, 0x2F00, 0x2FD5, 0x2FF0, 0x2FFB, 0x3000, 0x303E, 0x3041, 0x3096, 0x3099, 0x30FF,
    0x3105, 0x312F, 0x3131, 0x318E, 0x3190, 0x31E3, 0x31F0, 0x321E, 0x3220, 0x3247, 0x3250, 0x4DBF, 0x4E00, 0xA48C,
    0xA490, 0xA4C6, 0xA960, 0xA97C, 0xAC00, 0xD7A3, 0xF900, 0xFAFF, 0xFE10, 0xFE19, 0xFE30, 0xFE52, 0xFE54, 0xFE66,
    0xFE68, 0xFE6B, 0xFF01, 0xFF60, 0xFFE0, 0xFFE6, 0x16FE0, 0x16FE4, 0x16FF0, 0x16FF1, 0x17000, 0x187F7, 0x18800,
    0x18CD5, 0x18D00, 0x18D08, 0x1AFF0, 0x1AFF3, 0x1AFF5, 0x1AFFB, 0x1AFFD, 0x1AFFE, 0x1B000, 0x1B122, 0x1B132,
    0x1B132, 0x1B150, 0x1B152, 0x1B155, 0x1B155, 0x1B164, 0x1B167, 0x1B170, 0x1B2FB, 0x1F004, 0x1F004, 0x1F0CF,
    0x1F0CF, 0x1F18E, 0x1F18E, 0x1F191, 0x1F19A, 0x1F200, 0x1F202, 0x1F210, 0x1F23B, 0x1F240, 0x1F248, 0x1F250,
    0x1F251, 0x1F260, 0x1F265, 0x1F300, 0x1F320, 0x1F32D, 0x1F335, 0x1F337, 0x1F37C, 0x1F37E, 0x1F393, 0x1F3A0,
    0x1F3CA, 0x1F3CF, 0x1F3D3, 0x1F3E0, 0x1F3F0, 0x1F3F4, 0x1F3F4, 0x1F3F8, 0x1F43E, 0x1F440, 0x1F440, 0x1F442,
    0x1F4FC, 0x1F4FF, 0x1F53D, 0x1F54B, 0x1F54E, 0x1F550, 0x1F567, 0x1F57A, 0x1F57A, 0x1F595, 0x1F596, 0x1F5A4,
    0x1F5A4, 0x1F5FB, 0x1F64F, 0x1F680, 0x1F6C5, 0x1F6CC, 0x1F6CC, 0x1F6D0, 0x1F6D2, 0x1F6D5, 0x1F6D7, 0x1F6DC,
    0x1F6DF, 0x1F6EB, 0x1F6EC, 0x1F6F4, 0x1F6FC, 0x1F7E0, 0x1F7EB, 0x1F7F0, 0x1F7F0, 0x1F90C, 0x1F93A, 0x1F93C,
    0x1F945, 0x1F947, 0x1F9FF, 0x1FA70, 0x1FA7C, 0x1FA80, 0x1FA88, 0x1FA90, 0x1FABD, 0x1FABF, 0x1FAC5, 0x1FACE,
    0x1FADB, 0x1FAE0, 0x1FAE8, 0x1FAF0, 0x1FAF8, 0x20000, 0x2FFFD, 0x30000, 0x3FFFD,
# WIDE-END
)

TOO_LONG = (f"a project name is at most {UNITS} characters ({UNITS // 2} in Korean, Japanese or Chinese; "
            f"a letter with its accents counts once)")

_SPACES = set("\t\n\v\f\r \x85\xa0\u1680\u2028\u2029\u202f\u205f\u3000") | {chr(c) for c in range(0x2000, 0x200B)}
_KEEP_CF = {0x200C, 0x200D} | set(range(0xE0020, 0xE0080))
# Grapheme_Cluster_Break=SpacingMark is UAX #29's Mc (a spacing mark joins its base) less the code points the spec
# excludes from it, plus Thai SARA AM and Lao VOWEL SIGN AM (category Lo, but a mark in the rule). The page counts with
# this same set. The exclusions are the ones UAX #29 lists; the page checks them too, so the two agree on every name.
_SM_ADD = {0x0E33, 0x0EB3}
_SM_NOT = {0x102B, 0x102C, 0x1038, 0x1062, 0x1063, 0x1064, 0x1067, 0x1068, 0x1069, 0x106A, 0x106B, 0x106C, 0x106D,
           0x1083, 0x1087, 0x1088, 0x1089, 0x108A, 0x108B, 0x108C, 0x108F, 0x109A, 0x109B, 0x109C,
           0x1A61, 0x1A63, 0x1A64, 0xAA7B, 0xAA7D, 0x11720, 0x11721}
# Extended_Pictographic (emoji-data.txt), the ranges that matter for a joined emoji
_PICT = ((0xA9, 0xA9), (0xAE, 0xAE), (0x203C, 0x203C), (0x2049, 0x2049), (0x2122, 0x2122), (0x2139, 0x2139),
         (0x2194, 0x2199), (0x21A9, 0x21AA), (0x231A, 0x231B), (0x2328, 0x2328), (0x2388, 0x2388), (0x23CF, 0x23CF),
         (0x23E9, 0x23F3), (0x23F8, 0x23FA), (0x24C2, 0x24C2), (0x25AA, 0x25AB), (0x25B6, 0x25B6), (0x25C0, 0x25C0),
         (0x25FB, 0x25FE), (0x2600, 0x27BF), (0x2934, 0x2935), (0x2B05, 0x2B07), (0x2B1B, 0x2B1C), (0x2B50, 0x2B50),
         (0x2B55, 0x2B55), (0x3030, 0x3030), (0x303D, 0x303D), (0x3297, 0x3297), (0x3299, 0x3299),
         (0x1F000, 0x1F0FF), (0x1F10D, 0x1F10F), (0x1F12F, 0x1F12F), (0x1F16C, 0x1F171), (0x1F17E, 0x1F17F),
         (0x1F18E, 0x1F18E), (0x1F191, 0x1F19A), (0x1F1AD, 0x1F1E5), (0x1F201, 0x1F20F), (0x1F21A, 0x1F21A),
         (0x1F22F, 0x1F22F), (0x1F232, 0x1F23A), (0x1F23C, 0x1F23F), (0x1F249, 0x1F3FA), (0x1F400, 0x1F53D),
         (0x1F546, 0x1F64F), (0x1F680, 0x1F6FF), (0x1F774, 0x1F77F), (0x1F7D5, 0x1F7FF), (0x1F80C, 0x1F80F),
         (0x1F848, 0x1F84F), (0x1F85A, 0x1F85F), (0x1F888, 0x1F88F), (0x1F8AE, 0x1F8FF), (0x1F90C, 0x1F93A),
         (0x1F93C, 0x1F945), (0x1F947, 0x1FAFF), (0x1FC00, 0x1FFFD))


def _in(cp, ranges, flat=False):
    if flat:
        lo, hi = 0, len(ranges) // 2 - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if cp < ranges[2 * mid]:
                hi = mid - 1
            elif cp > ranges[2 * mid + 1]:
                lo = mid + 1
            else:
                return True
        return False
    return any(a <= cp <= b for a, b in ranges)


def clean(s):
    """The name as it is stored: line breaks / tabs -> spaces, control and format characters out, spaces collapsed."""
    out = []
    for ch in str(s or ""):
        cp = ord(ch)
        if ch in _SPACES:
            out.append(" ")
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cs", "Zl", "Zp") or (cat == "Cf" and cp not in _KEEP_CF):
            continue
        out.append(ch)
    return " ".join(w for w in "".join(out).split(" ") if w)


def _kind(cp):
    if 0x1F1E6 <= cp <= 0x1F1FF:
        return "RI"
    if cp == 0x200D:
        return "ZWJ"
    if 0x1100 <= cp <= 0x115F or 0xA960 <= cp <= 0xA97C:
        return "L"
    if 0x1160 <= cp <= 0x11A7 or 0xD7B0 <= cp <= 0xD7C6:
        return "V"
    if 0x11A8 <= cp <= 0x11FF or 0xD7CB <= cp <= 0xD7FB:
        return "T"
    if 0xAC00 <= cp <= 0xD7A3:
        return "LV" if (cp - 0xAC00) % 28 == 0 else "LVT"
    if (cp == 0x200C or 0xFF9E <= cp <= 0xFF9F or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F
            or unicodedata.category(chr(cp)) in ("Mn", "Me")):
        return "EX"
    if cp in _SM_ADD or (unicodedata.category(chr(cp)) == "Mc" and cp not in _SM_NOT):
        return "SM"
    if _in(cp, _PICT):
        return "PICT"
    return ""


def clusters(s):
    """s (cleaned) -> its grapheme clusters, as strings."""
    # ri: regional indicators in a row; ep: the cluster ends in ExtPict Extend*; ep_zwj: it ends in ExtPict Extend* ZWJ
    out, prev, ri, ep, ep_zwj = [], None, 0, False, False
    for ch in s:
        k = _kind(ord(ch))
        join = False
        if prev is not None:
            if k in ("EX", "ZWJ", "SM"):
                join = True
            elif prev == "L" and k in ("L", "V", "LV", "LVT"):
                join = True
            elif prev in ("LV", "V") and k in ("V", "T"):
                join = True
            elif prev in ("LVT", "T") and k == "T":
                join = True
            elif k == "PICT" and ep_zwj:
                join = True
            elif prev == "RI" and k == "RI" and ri % 2 == 1:
                join = True
        if join:
            out[-1] += ch
        else:
            out.append(ch)
        # the state for the next character
        if k == "PICT":
            ep, ep_zwj = True, False
        elif k == "EX":
            ep_zwj = False
        elif k == "ZWJ":
            ep, ep_zwj = False, ep
        else:
            ep = ep_zwj = False
        ri = ri + 1 if k == "RI" else 0
        prev = k
    return out


def _width(c):
    return 2 if _in(ord(c[0]), WIDE, flat=True) else 1


def units(s):
    """A cleaned name's width units."""
    return sum(_width(c) for c in clusters(s))


def fits(s):
    """True when the cleaned name is within the cap."""
    return units(s) <= UNITS and len(s.encode("utf-8")) <= BYTES


def check(s):
    """A name the person typed -> the name as stored (cleaned); ValueError past the cap. An empty name stays empty (the
    caller decides whether one is needed)."""
    c = clean(s)
    if not fits(c):
        raise ValueError(TOO_LONG)
    return c


_BREAK_AFTER = set("/_-")


def cut(s):
    """A name made from a file name or a link -> cleaned and, past the cap, cut at the last space (or after the last
    "/", "_" or "-") that keeps at least half of the cap, else where the cap falls; no mark is added."""
    c = clean(s)
    if fits(c):
        return c
    cl, kept, u, b = clusters(c), 0, 0, 0
    for x in cl:
        xu, xb = _width(x), len(x.encode("utf-8"))
        if u + xu > UNITS or b + xb > BYTES:
            break
        u, b, kept = u + xu, b + xb, kept + 1
    if cl[kept] != " ":
        half, best, run = UNITS / 2, None, 0
        for i in range(kept):
            run += _width(cl[i])
            if run < half:
                continue
            if cl[i] == " ":
                best = i
            elif cl[i] in _BREAK_AFTER:
                best = i + 1
        if best is not None:
            kept = best
    return "".join(cl[:kept]).rstrip(" /_-") or "".join(cl[:kept])
