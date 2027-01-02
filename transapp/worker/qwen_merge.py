# SPDX-License-Identifier: AGPL-3.0-only
"""The text finder's merge (Qwen-first, overlap 0.3): the finder's pieces become the page's blocks, and an app block stays
only where no piece overlaps it by more than QF of the smaller box. A dropped block's glyph pixels go to the nearest of the
pieces on it; a piece's box fills the text mask where nothing was. The units are rebuilt with the reader's own rules
(detect.build_units + mark_units); a unit made of the same blocks as one of the app's stays as the app wrote it (its marks
come from the reader's later passes), only its number follows the new reading order.

This is the merge measured in the experiments (det/layout_build.py's Qwen-first path, as the experiments' fc_merge.py runs it), kept in
one module so a change of its rules lands in one place. Rules on top (a and b: MERGEFIX 12-07; with no hit the output is
unchanged):
  a  a find no balloon holds > 0.6 of, whose replaced app blocks all sit in ONE balloon and which has >= A_MIN_SHARE of its box
     in it, takes that balloon (kind text, lettered); its box fill is clipped to that balloon's own pixels.
  b  vertical pieces outside balloons (not sfx) stacked in one column, one of them replacing an app block outside balloons, join
     into one block: box = the replaced app blocks + the pieces that replace one, reading = the pieces top to bottom (the
     source's joiner), mask = the replaced blocks' glyph pixels (no box fill while there are any).
  c  a caption's columns are one line: finds beside each other that each hold a part of one caption's reading, and a find
     beside a caption that holds the caption's whole reading (its box one column wide), become one block over all of its
     columns; without it the caption stood on the page twice, or in two halves (caption_groups).
  d  a find the finder put beside its letters goes back to its caption: a caption's short last column came with a box round
     the panel's number next to it, so the number was erased and the column's words lettered over it (strays).
  e  a find that lies on a caption is a column of it: the finder gave a caption's box whole, but its short last column (one
     or two letters) as a piece of its own on it, so two lines stood on one another (columns_on).
  f  finds on one caption whose boxes share their edges are its columns: the finder cut the caption's box, each column as wide
     as its share of the gaps, too unlike for the reader's own columns rule, so every column was a line of its own. They stay
     blocks, one line takes them all (cut_groups, detect._merge_columns).
  g  a find with no more words than the reader's one caption under it ends where that caption ends: the finder's box can run
     on into the next panel, and the drawing there was erased as the caption's ground (too_long, run_on).
  h  a find that has read only one of several lines of a sign or a headline takes the reader's words for all of them: its box lies on the
     other lines too (at a slant even an exact one does), so they were erased with it and stood nowhere (read_in_part).
  net  no text is erased that no line covers: a piece's box grows over the letters it took over from a dropped app block
     (the finder's box is often one column of a caption wide, its text the whole caption: all columns were erased, and
     the second reading, which looks at the box, read the one column) (grown).

  alone  a balloon in which the finder saw no words, though it found some on the page, and which the layout model scored low: music
     notes read as a short phrase were wiped and the phrase lettered (F37). The piece is unsure like one off balloons (`low`,
     `low_score`): it stays as drawn, and is read once more (`doubt`); a real line lifts it (reader_alone).

merge_page(lay, finds, im_np, blab, tlab, opts) -> (layout, text label image, pieces added)
  lay    the page's layout from the reader (detect), as written in layout/<page>.json
  finds  [{"box": [x0, y0, x1, y1] page px, "text": str, "kind": str, "score": float}]
  im_np  the page picture (H x W x 3 uint8); blab the balloon label image or None; tlab the text label image or None
  opts   the project's options (job_options)"""
import difflib
import itertools
import re
import unicodedata

import numpy as np

QF = 0.3
A_MIN_SHARE = 0.3    # rule a: the least share of the find's box inside the balloon it takes from the app blocks it replaces
B_XOV = 0.7          # rule b: x overlap of two stacked pieces, of the narrower width
B_GAP = (-0.2, 0.5)  # rule b: the vertical gap between them, in narrower widths
B_WIDE = 2.0         # rule b: the wider one is at most this many times as wide as the narrower one
C_HELD = 0.5         # rule c: two readings are of one text when the longer one holds this share of the shorter one, in runs
                     # of two or more letters (measured: one caption 0.54 to 1.0, two texts side by side 0 to 0.33)
C_LETTERS = 6        # rule c: ... and the shorter one has at least this many letters (for a find beside the caption)
C_FULL = 0.7         # rule c: finds with fewer letters than this share of the caption's reading have not read all of it
E_ON = 0.7           # rule e: this share of the find's box lies on the caption's ...
E_NARROW = 0.7       # rule e: ... and it is at most this part of the caption's width: a column of several
E_SIZE = 1.6         # rule e: ... with letters of the caption's size (detect._merge_columns' own ratio; reading aids are half as large)
F_EDGE = 0.15        # rule f: boxes cut out of one: edge to edge and level at the top to this part of the narrower one's width
                     # (of two letters at most: beside a caption of many columns a gap of one letter is under this part of its width)
F_OVER = 0.6         # rule f: ... or one lies over the next by up to this part of the narrower one's width (the finder pushed
                     # both to a side), when they read nothing twice
G_PAST = 2.0         # rule g: a box runs on past its caption by more than so many letters (measured on 112 captions: 0.8 at
                     # most, and 4.8 and 6.8 where it ran on into a drawing), and by one more for each sign it reads more ...
G_MORE = 1.1         # rule g: ... and has at most this many times the caption's letters (more: the reader missed the rest)
OPEN = 0.15          # rule c, net: this share of a caption's glyph pixels outside the finds' boxes = columns no box covers
WIDER = 1.4          # rule c, net: a piece this much wider than the finder's widest box of it holds several columns: a whole
                     # caption, never one column of the caption beside it (detect._merge_columns' own ratio of two columns)
BOXY = 0.6           # net: a glyph mask that fills this share of its own extent is a box round the letters, not the letters
NEAR = 10            # net: a glyph pixel at most this far (px) outside a box is covered by it: the second reading's close-up
                     # shows as much round the box (translate.PIECE_CROP_MARGIN), and an outlined letter's mask is that wide
G_PAPER = 0.25       # run_on: a caption goes on while a window one letter high shows this share of its paper and ink (measured on 191
                     # captions: 0.36 of paper at least where letters stand on some, 0.0 in the drawing two boxes ran on into)
G_TURN = 24          # run_on: the paper's colour in the caption's first and last row of letters lies this far apart (sum over R, G, B): a gradient,
                     # its colour goes on in a straight line past the caption
G_PLAIN = 0.6        # run_on: paper and ink hold less of the caption than this: it stands on a picture, nothing tells its end: the box stays


O_HOLDS = 0.9        # parted_outside: a find's box holds this share of a balloon's map: the balloon is wholly in it …
O_TOO_MUCH = 1.2     # … its text is this many times what the balloon's ink can hold (0.7 to 1.17 for 95 of 100 finds that lie in one balloon) …
O_LEAST = 0.7        # … and the lines left for the balloon are at least this much of it
O_HIGH = 1.2         # … the words outside have this many rows of the balloon's letters for room
S_HOLDS = 0.6        # sound_beside: a find's box holds words the reader read in one balloon, or this share of its map (of others' less than 0.2) …
S_LIKE = 0.4         # whose_words: … this share of a text's letters stands in a reading, in runs: it is that text
S_KNOWN = 0.8        # … this share of a sound's letters found again: all of it is there …
S_OFF = 0.2          # … a block with less of its box than this on any balloon stands beside it …
S_INK = 1.6          # … the reader's words fill the balloon's ink up to this factor: the ink can be measured …
S_PAPER = 0.1        # … and more than this of its box is not the balloon's own paper running on (same_paper) …
S_WHITE = 0.35       # … (a sound's: its white letters may touch the balloon's paper) …
S_SAME = 0.6         # … and words that another find in the balloon says already (this share) are not said again
R_XOV = 0.7          # joined_rows: finds under each other share this part of the narrower one's width …
R_GAP = 0.4          # … stand at most this many letters apart (balloons grown together: 0.5 and more) …
R_SIZE = 1.3         # … in letters of one size, up to this ratio …
R_ON = 0.7           # … each with this share of its box on one closed piece of paper …
R_LARGE = 4.0        # … that is at most this many times as large as their boxes together (a page, a wall: larger)


def area(b):
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def inter(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def overlaps(bx, b):
    """The merge's own replace test (QF of the smaller box)."""
    return inter(bx, b) > QF * min(area(b), area(bx))


def balloon_of_replaced(bx, blocks, bubbles):
    """Rule a -> balloon index or None. One find over the texts of two joined balloons (detect.split_joined: "pair") takes the one
    that holds more of it."""
    from . import detect
    rep = [b for b in blocks if overlaps(bx, b["bbox"])]
    bs = {b.get("bubble") for b in rep}
    if len(bs) > 1 and None not in bs and max(bs) < len(bubbles) and bs <= {min(bs), *other_halves(bubbles, min(bs))}:
        bs = {max(sorted(bs), key=lambda i: detect._inside(bx, bubbles[i]["bbox"]))}
    if not rep or len(bs) != 1 or None in bs:
        return None
    bi = bs.pop()
    if bi >= len(bubbles) or detect._inside(bx, bubbles[bi]["bbox"]) < A_MIN_SHARE:
        return None
    return bi


def other_halves(bubbles, i):
    """The balloons that balloon i was found as one with ("pair": the other one's number; "chain": the others' of three and more), [] for none."""
    def named(k):
        j = bubbles[k].get("chain")
        return [x for x in (j if isinstance(j, list) else [bubbles[k].get("pair")]) if type(x) is int and 0 <= x < len(bubbles) and x != k]
    return [j for j in named(i) if i in named(j)]


IN_IT = 0.6   # balloon_at: so much of a find's box lies in the balloon's


def balloon_at(bx, bubbles, blab=None):
    """The balloon a find lies in (over IN_IT of it in the balloon's box; the one that holds most), or None. Of two joined balloons
    ("pair") the one whose own place on the map it stands on: their boxes lie over one another. And a balloon that has no place on the map
    under the find, because others took it (the layout model drew one round three; a see-through balloon on a patch of plain ground), gives it
    to the one that has; so does one of two joined ones, when neither has a place there (the box of a balloon reaches up with its tail's tip)."""
    from . import detect
    bub, best = None, 0.0
    for bi, bb in enumerate(bubbles):
        s = 0.0 if bb.get("drawn") else detect._inside(bx, bb["bbox"])   # (a face: worker/drawn_shape.py)
        if s > IN_IT and s > best:
            best, bub = s, bi
    if bub is None or blab is None:
        return bub
    on = np.asarray(blab)[max(0, int(bx[1])):int(bx[3]) + 1, max(0, int(bx[0])):int(bx[2]) + 1]
    bub = max((bub, *other_halves(bubbles, bub)), key=lambda i: int((on == i + 1).sum()))
    own = np.bincount(on.ravel(), minlength=len(bubbles) + 1)[1:len(bubbles) + 1]
    if len(own) and own[bub] < 0.05 * on.size:
        other = int(own.argmax())
        if own[other] >= 0.5 * on.size and not bubbles[other].get("drawn"):
            return other
    return bub


BY_INK = 0.1     # behind: in a sound's box the balloon shows less ink beside its own words than this share of one letter's square …
BY_ROOM = 0.25   # … and with less than this share of its box beside the balloon the sound stays as it is drawn


def said_once(text):
    """The letters of a sound word written once or several times over, once (CLAP CLAP, clapclap: clap)."""
    return re.sub(r"^(.+?)\1+$", r"\1", letters_of(text))


def behind(lay, finds, home, im_np, blab):
    """Drawn sounds that run on behind a balloon: the finder boxes such a row in equal steps, and a box that lies over the balloon or its text
    counted as said in it (the claps stood at the end of its sentence). Where the same sound stands off the balloons too, and the balloon has
    words of its own and shows no other ink in that box, the sound is none of it. `home`: the balloon merge_page would give each find.
    -> {place in `finds`: the part of the box beside the balloon, None when next to nothing of the sound looks out}"""
    from . import detect
    from .. import langs
    out, row = {}, {said_once(f.get("text")) for f, b in zip(finds, home) if b is None and f.get("kind") == "sfx"} - {""}
    for n, (f, bi) in enumerate(zip(finds, home)):
        said = [g for g, b in zip(finds, home) if b == bi and g.get("kind") != "sfx" and letters_of(g.get("text"))]
        if f.get("kind") != "sfx" or bi is None or blab is None or not said or said_once(f.get("text")) not in row:
            continue
        on, box = np.asarray(blab) == bi + 1, f["box"]
        ys, xs = np.nonzero(on)
        if not len(xs) or on[max(0, int(box[1])):int(box[3]) + 1, max(0, int(box[0])):int(box[2]) + 1].mean() >= ON_ITS:
            continue
        x0, y0, x1, y1 = (int(v) for v in (xs.min(), ys.min(), xs.max(), ys.max()))
        ink = detect._ink_in(im_np, np.pad(on[y0:y1 + 1, x0:x1 + 1], 1).astype(np.uint8), [x0, y0, x1, y1], (x0 - 1, y0 - 1))
        if ink is None:
            continue   # (its words cannot be seen: nothing is known)
        (x, y), least = ink, float("inf")
        own = (x >= box[0]) & (x <= box[2]) & (y >= box[1]) & (y <= box[3])
        for g in said:
            b = g["box"]
            em = min(b[2] - b[0], b[3] - b[1], (area(b) / (max(1.0, langs.text_em(g["text"], lay["src"])) * 1.25)) ** 0.5)
            least = min(least, em)
            own &= ~((x >= b[0] - em / 4) & (x <= b[2] + em / 4) & (y >= b[1] - em / 4) & (y <= b[3] + em / 4))
        if own.sum() >= BY_INK * least * least:
            continue
        a, b, c, d = box
        sides = [[a, b, min(c, x0), d], [max(a, x1 + 1), b, c, d], [a, b, c, min(d, y0)], [a, max(b, y1 + 1), c, d]]
        best = max(sides, key=area)
        out[n] = best if area(best) >= BY_ROOM * area(box) else None
    return out


NEXT_SIZE = 1.6     # next_line: a line's box is as high as the balloon's own up to this ratio (E_SIZE's) …
NEXT_GAP = 0.6      # … begins at most this part of a line's height past the last one (or as much before its end) …
NEXT_OUT = 0.5      # … and reaches at most this part of it out over the ends of the balloon's lines;
NEXT_WIDE = 0.6     # a column of ink at least this part of the widest one's width is a line (less: the reading aids beside it)


def next_line(lay, finds, home, im_np, blab):
    """The finder boxes a balloon's text line by line, now and then in steps wider than the lines stand apart: the last box then lies past the
    balloon, on a face, while its words stand in the balloon. (They were a text off the balloon: the picture under them was erased, and they stood
    there a second time when the second reading gave the balloon all its words.) Such a find goes on where the balloon's own lines end, in their
    size, and the balloon shows more lines of ink than it has finds. A cry beside a balloon has its ink beside it, and the balloon none left over.
    `home`: the balloon merge_page would give each find. -> {place in `finds`: (balloon, its box moved to the balloon's last line of ink)}"""
    from . import detect
    out = {}
    if blab is None:
        return out

    def lines(ns, a):   # (finds side by side are one line) -> [[from, to, their places]] along the axis a
        got = []
        for n in sorted(ns, key=lambda n: finds[n]["box"][a] + finds[n]["box"][a + 2]):
            p, q = finds[n]["box"][a], finds[n]["box"][a + 2]
            if got and 2 * (min(q, got[-1][1]) - max(p, got[-1][0])) > min(q - p, got[-1][1] - got[-1][0]):
                got[-1] = [min(p, got[-1][0]), max(q, got[-1][1]), got[-1][2] + [n]]
            else:
                got.append([p, q, [n]])
        return got
    said = [n for n, f in enumerate(finds) if f.get("kind") != "sfx" and letters_of(f.get("text")) and "\n" not in f["text"].strip()]
    for bi in sorted({b for b in home if b is not None}):
        own = [n for n in said if home[n] == bi]
        if len(own) < 2 or any(b == bi and n not in own and letters_of(f.get("text")) for n, (f, b) in enumerate(zip(finds, home))):
            continue
        tall = sum(detect.block_vertical(finds[n]["box"], lay["src"]) for n in own) * 2 > len(own)
        a, back = (0, True) if tall else (1, False)   # (columns go from right to left)
        mine = lines(own, a)
        size = float(np.median([q - p for p, q, _n in mine]))
        ends = [min(finds[n]["box"][1 - a] for n in own) - NEXT_OUT * size, max(finds[n]["box"][3 - a] for n in own) + NEXT_OUT * size]
        off = [n for n in said if home[n] is None and size / NEXT_SIZE <= finds[n]["box"][a + 2] - finds[n]["box"][a] <= NEXT_SIZE * size
               and ends[0] <= finds[n]["box"][1 - a] and finds[n]["box"][3 - a] <= ends[1]
               and abs(mine[0][0] - finds[n]["box"][a + 2] if back else finds[n]["box"][a] - mine[-1][1]) <= NEXT_GAP * size]
        if len(mine) < 2 or not off:
            continue
        ys, xs = np.nonzero(np.asarray(blab) == bi + 1)
        if not len(xs):
            continue
        x0, y0, x1, y1 = (int(v) for v in (xs.min(), ys.min(), xs.max(), ys.max()))
        ink = detect._ink_in(im_np, np.pad(np.asarray(blab)[y0:y1 + 1, x0:x1 + 1] == bi + 1, 1).astype(np.uint8), [x0, y0, x1, y1], (x0 - 1, y0 - 1))
        rows = letter_rows(ink[::-1] if tall else ink) if ink is not None else []
        if tall and rows:
            rows = [r for r in rows if r[1] - r[0] + 1 >= NEXT_WIDE * max(q - p + 1 for p, q, _w in rows)]
        if len(rows) <= len(mine) or any(sum(finds[n]["box"][a] - 0.05 * size <= p and q <= finds[n]["box"][a + 2] + 0.05 * size for p, q, _w in rows) > 1 for n in own):
            continue   # (a box that holds two rows whole is a text of several lines, also where the finder named no line breaks: nothing is left over)
        if back:   # (its middle on the end of the last line of ink, and past the middle of the last box: it is read last)
            to = min(rows[0][0], (mine[0][0] + mine[0][1]) / 2 - size / 4)
        else:
            to = max(rows[-1][1] + 1, (mine[-1][0] + mine[-1][1]) / 2 + size / 4)
        for n in off:
            box = [float(v) for v in finds[n]["box"]]
            by = to - (box[a] + box[a + 2]) / 2
            box[a], box[a + 2] = box[a] + by, box[a + 2] + by
            if back:   # (no farther out than the balloon's own lines: a panel's frame at the balloon's edge was taken out with the letters)
                box[0] = max(box[0], min(mine[0][0], rows[0][0]))
            else:
                box[3] = min(box[3], max(mine[-1][1], rows[-1][1] + 1))
            out[n] = (bi, box)
    return out


ROWS_APART = 1.0    # part_finds: a gap this many times as high as a row of letters is wider than between two lines of one text


ROWS_WIDER = (0.5, 1.5)   # widest_apart: ... and where the outline has a neck too (LOBE_TWO), one this many times as high, this many times as wide as the next widest
ROWS_SHARE = 0.1    # ... a line of the finder's ends there: its share of the text and the rows' share of all their width lie this near


def widest_apart(ink, lines, src):
    """The lines of a find in two groups, parted at the one gap between its rows of letters that is clearly wider than its others (ROWS_WIDER; three rows
    or more), as rows_apart. Where the finder wrote fewer lines than are drawn, the line that ends there by its length (ROWS_SHARE); else []."""
    from .. import langs
    rows = letter_rows(ink)
    gaps = [b[0] - a[1] - 1 for a, b in zip(rows, rows[1:])]
    if not 2 <= len(lines) <= len(rows) or len(gaps) < 2 or max(gaps) < max(ROWS_WIDER[0] * max(b - a + 1 for a, b, _w in rows), ROWS_WIDER[1] * sorted(gaps)[-2]):
        return []
    g = k = gaps.index(max(gaps)) + 1
    if len(lines) < len(rows):
        ends = np.cumsum([langs.text_em(x, src) for x in lines])
        off = np.abs(ends[:-1] / max(ends[-1], 1e-6) - sum(r[2] for r in rows[:g]) / sum(r[2] for r in rows))
        k = int(off.argmin()) + 1
        if off[k - 1] > ROWS_SHARE:
            return []
    return [(rows[0][0], rows[g - 1][1], "\n".join(lines[:k])), (rows[g][0], rows[-1][1], "\n".join(lines[k:]))]


def rows_apart(ink, lines):
    """The lines of a find in the groups that wide gaps between its rows of letters make (ROWS_APART): [(first y, last y, their words)]; [] when the
    rows are not as many as the lines."""
    rows = letter_rows(ink)
    if len(rows) != len(lines) or len(rows) < 2:
        return []
    out, high = [], max(b - a + 1 for a, b, _w in rows)
    for (a, b, _w), line in zip(rows, lines):
        if out and a - out[-1][1] - 1 < ROWS_APART * high:
            out[-1] = (out[-1][0], b, out[-1][2] + "\n" + line)
        else:
            out.append((a, b, line))
    return out


E_OVER = 0.5        # one_each: a find lies over a text of the reader's when its box holds this share of it …
E_LIKE = 0.5        # … its words are that balloon's too when so much of what the reader read there stands in them, in a stretch of their own …
E_MOST = 4          # … among so many balloons at most
NO_START = "ンッーァィゥェォャュョヮんっぁぃぅぇぉゃゅょゎ"   # (no word begins with these; only a new sentence may)


def parted_text(text, readings, spaced, room):
    """The finder's one text for the words of two balloons or more -> its part for each of `readings` (what the app's own reader read in each,
    letters only), or None: cut between two words (`spaced`: they stand apart; else letters) where most of each reading's letters stand on its own
    side; words that it did not read go by the `room` the letters take in each balloon, and to the end of a line or a sentence near there."""
    ends = [m.end() for m in re.finditer(r"\S+\s*" if spaced else r"\w\W*", text)]
    ends = [b for a, b in zip([0, *ends], ends) if letters_of(text[a:b])]
    if not 1 < len(ends) <= 400:
        return None
    ends[-1] = len(text)
    word = [letters_of(text[a:b]) for a, b in zip([0, *ends], ends)]
    t, at, n = "".join(word), np.repeat(np.arange(len(word)), [len(w) for w in word]), len(word)
    like = np.zeros((len(readings), len(t)))
    for r, reading in enumerate(readings):
        for op, a, b, c, d in difflib.SequenceMatcher(None, t, reading, autojunk=False).get_opcodes():
            if op == "equal" and (b - a > 1 or len(reading) < 4):
                like[r, a:b] = 1.0
            elif op == "replace":   # (a slip of one of the two)
                like[r, a:b] = np.maximum(like[r, a:b], 0.4 * min(1.0, (d - c) / (b - a)))
    many = np.array([np.r_[0.0, np.cumsum(np.bincount(at, v, minlength=n))] for v in like])
    good = np.zeros(n + 1)
    for k in range(1, n):
        before = text[:ends[k - 1]]
        over = re.search(r"[.!?…。！？♪~〜」』\"”)]\s*$", before)
        good[k] = -9.0 if not (spaced or over) and word[k][0] in NO_START else 0.3 if "\n" in before[len(before.rstrip()):] else 0.2 if over else 0.0
    before, best = np.r_[0, np.cumsum([len(w) for w in word])], None
    for order in itertools.permutations(range(len(readings))):
        due = np.cumsum([room[r] for r in order]) * len(t) / sum(room)
        near = [good - 0.05 * np.abs(before - d) for d in due]
        v, back = many[order[0]] + near[0], []
        v[0] = -np.inf
        for r, so in zip(order[1:], near[1:]):   # (v[k]: the best so far when the parts before end at k)
            w = v - many[r]
            top = np.r_[-1, [int(i) for i in np.maximum.accumulate(np.where(w[:-1] == np.maximum.accumulate(w[:-1]), np.arange(n), 0))]]
            back.append(top)
            v = np.r_[-np.inf, many[r][1:] + w[top[1:]]] + so
        if best is None or v[n] > best[0] + 1e-6:
            cuts = [n]
            for top in back[::-1]:
                cuts.append(int(top[cuts[-1]]))
            best = float(v[n]), order, [0, *cuts[::-1]]
    _v, order, cuts = best
    if any(a >= b for a, b in zip(cuts, cuts[1:])):
        return None
    out = [None] * len(readings)
    for r, i, j in zip(order, cuts, cuts[1:]):
        own = like[r][(at >= i) & (at < j)] == 1.0
        if own.sum() < E_LIKE * len(readings[r]) or own.mean() < S_LIKE:
            return None
        out[r] = text[[0, *ends][i]:[0, *ends][j]].strip()
    alone = max((v == 1.0).sum() for v in like)   # (all of it is one balloon's, the other's few words stand in it by chance: nothing is won by a cut)
    won = sum((like[r][(at >= i) & (at < j)] == 1.0).sum() for r, i, j in zip(order, cuts, cuts[1:])) - alone
    return out if won >= E_LIKE * min(len(r) for r in readings) else None


def one_each(lay, finds, im_np, blab):
    """Before on_rows: one find over two balloons or more that the app's own reader has told apart (detect.split_joined, or two that only stand near),
    all their words in one text: they were lettered in one balloon, the other stayed empty. What was read in each tells whose words are which
    (parted_text): a find for each, on its balloon's letters. A balloon that another find lies in is left out. -> the finds, the given list
    when there is none."""
    from . import detect
    from .. import langs
    bubbles, src, out = lay.get("bubbles") or [], lay["src"], []
    if blab is None or len(bubbles) < 2:
        return finds
    blab = np.asarray(blab)
    home = [balloon_at(f["box"], bubbles, blab) for f in finds]
    for f in finds:
        text, read = (f.get("text") or "").strip(), {}
        for b in lay.get("blocks") or [] if text and f.get("kind") != "sfx" else ():
            k = b.get("bubble")
            if k is not None and k < len(bubbles) and not bubbles[k].get("drawn") and letters_of(b.get("src")) and detect._inside(b["bbox"], f["box"]) >= E_OVER:
                read.setdefault(k, []).append(b)
        read = {k: bs for k, bs in read.items() if not any(o is not f and h == k for o, h in zip(finds, home))}
        if not 1 < len(read) <= E_MOST:
            continue
        put = []
        for k, bs in read.items():
            box = around([b["bbox"] for b in bs])
            x0, y0, x1, y1 = [max(0, int(v)) for v in box]
            ink = detect._ink_in(im_np, np.pad(blab[y0:y1 + 1, x0:x1 + 1] == k + 1, 1).astype(np.uint8), box, (x0 - 1, y0 - 1))
            put.append([float(v) for v in box] if ink is None else [float(ink[0].min()), float(ink[1].min()), float(ink[0].max() + 1), float(ink[1].max() + 1)])
        said = parted_text(text, [letters_of("".join(b["src"] for b in detect._bubble_order(bs, src))) for bs in read.values()], langs.source(src).joiner == " ", [max(1.0, area(b)) for b in put])
        if said is None:
            continue
        out.append((f, sorted((dict(f, box=b, text=words) for b, words in zip(put, said)), key=lambda g: text.find(g["text"]))))
    return [n for f in finds for n in next((new for g, new in out if g is f), [f])] if out else finds


ROWS_PAD = 0.15     # on_rows: a find's place is that of its rows, with so much of their height round them


def on_rows(lay, finds, im_np, blab):
    """Before part_finds: the finder counts its rows evenly down the balloon. In balloons grown together, with a wider gap between their words, its boxes
    slide off the letters and one lies across the joint: no cut was made, all the words stood in one balloon and the other stayed empty. Where a
    balloon with two finds or more shows just as many rows of letters (columns, where they are vertical) as the finds have lines, each find's box goes
    onto its own rows; only when that parts the balloon further than the boxes as they were, or as often but between other words (a box one row too
    high: the cut went through a sentence, its end stood in a part of its own). -> the finds, the given list when there is none."""
    from . import detect
    bubbles, new, by = lay.get("bubbles") or [], {}, {}

    def parted(fs):
        """How many balloons the cut by these finds leaves on the page, and which of the finds stand in one."""
        cut, at = cut_joined(lay, fs, im_np, blab)
        home = [balloon_at(f["box"], cut["bubbles"], at) for f in fs]
        return len(cut["bubbles"]), [home.index(k) for k in home]
    for f in finds if blab is not None else ():
        if (f.get("text") or "").strip():
            by.setdefault(balloon_at(f["box"], bubbles, blab), []).append(f)
    for bi, mine in by.items():
        upright = {bool(detect.block_vertical(f["box"], lay["src"])) for f in mine}
        if bi is None or len(mine) < 2 or len(upright) > 1 or any(f.get("kind") == "sfx" for f in mine):
            continue
        mask, k = np.asarray(blab) == bi + 1, 0 if True in upright else 1   # (k: the way the rows follow each other, 1 down)
        if not mask.any():
            continue
        x0, y0, x1, y1 = _reach(mask)
        ink = detect._ink_in(im_np, np.pad(mask[y0:y1, x0:x1], 1).astype(np.uint8), [x0, y0, x1, y1], (x0 - 1, y0 - 1))
        if ink is None:
            continue
        rows = letter_rows(ink if k else ink[::-1])
        mine = sorted(mine, key=lambda f: f["box"][k] + f["box"][k + 2])
        ends = np.cumsum([sum(bool(p.strip()) for p in f["text"].split("\n")) for f in mine]).tolist()
        if len(rows) != ends[-1]:
            continue
        put, pad = [], ROWS_PAD * max(b - a + 1 for a, b, _w in rows)
        for f, i, j in zip(mine, [0, *ends], ends):
            on = (ink[k] >= rows[i][0]) & (ink[k] <= rows[j - 1][1])
            x, y = ink[0][on], ink[1][on]
            put.append(dict(f, box=[float(x.min() - pad), float(y.min() - pad), float(x.max() + 1 + pad), float(y.max() + 1 + pad)]))
        (many, on), (was, before) = parted(put), parted(mine)
        if many > was or many == was > len(bubbles) and on != before:
            new.update((id(f), p) for f, p in zip(mine, put))
    return [new.get(id(f), f) for f in finds] if new else finds


def part_finds(lay, finds, im_np, blab):
    """Before cut_joined: a find that lies over two balloons grown together, or more, is one find for each: where the finder wrote a blank line
    (two paragraphs: rare), its lines part at the gap there, else where its rows of letters stand wide apart (rows_apart, widest_apart); and the balloon's
    shape parts there too (detect.joined_lobes; without a blank line by its usual rules, or where one gap is the widest of the find's own by the
    rules for two paragraphs). In a chain of balloons the others, with finds of their own, are cut off first. -> the finds, the given list when there is none."""
    from . import detect
    lay, blab = cut_joined(lay, finds, im_np, blab)   # (only to look at: the caller cuts, with the finds this gives)
    bubbles, out = lay.get("bubbles") or [], []
    for f in finds if blab is not None and bubbles else ():
        said = [p for p in re.split(r"\n[^\S\n]*(?:\n[^\S\n]*)+", (f.get("text") or "").strip()) if p.strip()]
        lines = [p for p in (f.get("text") or "").split("\n") if p.strip()]
        bi = balloon_at(f["box"], bubbles, blab) if len(lines) > 1 else None
        if bi is None or len(said) < 2 and detect.block_vertical(f["box"], lay["src"]):
            continue
        mask = np.asarray(blab) == bi + 1
        x0, y0, x1, y1 = [int(v) for v in f["box"]]
        ink = detect._ink_in(im_np, np.pad(mask[max(0, y0 - 9):y1 + 9, max(0, x0 - 9):x1 + 9], 1).astype(np.uint8), f["box"], (max(0, x0 - 9) - 1, max(0, y0 - 9) - 1))
        if ink is None:
            continue
        wrote, ways = len(said) > 1, []
        if wrote:
            rows, many = np.unique(ink[1]), [len(p.split("\n")) for p in said]
            high, tops, ends = (rows[-1] - rows[0] + 1) / sum(many), [int(rows[0])], []
            for n in np.cumsum(many)[:-1]:   # (the widest gap between two rows of letters near the place where the count of the lines puts it)
                near = np.flatnonzero((np.diff(rows) > 2) & (np.abs((rows[1:] + rows[:-1]) / 2 - rows[0] - n * high) < 0.6 * high))
                if not len(near):
                    break
                g = int(near[np.diff(rows)[near].argmax()])
                tops.append(int(rows[g + 1]))
                ends.append(int(rows[g]))
            ends.append(int(rows[-1]))
            ways.append((tops, ends, said, True))
        else:
            ways += [(*([g[k] for g in groups] for k in range(3)), two) for groups, two in ((rows_apart(ink, lines), False), (widest_apart(ink, lines, lay["src"]), True))]
        got = None
        for tops, ends, said, two in ways:
            if got is not None or len(said) < 2 or len(tops) != len(said) or any(a >= b for a, b in zip(tops, ends)):
                continue
            boxes = []
            for a, b in zip(tops, ends):
                x = ink[0][(ink[1] >= a) & (ink[1] <= b)]
                boxes.append([float(x.min()), float(a), float(x.max() + 1), float(b + 1)])
            got = detect.joined_lobes(mask, boxes, [detect.block_size({"bbox": b, "src": p}, None, lay["src"]) for b, p in zip(boxes, said)], im_np, detect.LOBE_SOLID_TWO if two else detect.LOBE_SOLID)
            cut = got and (boxes, said, two)
        if got is not None:   # (paragraphs that stand in one part stay one)
            (boxes, said, two), new = cut, []
            for b, p, s in zip(boxes, said, got[1]):
                if new and new[-1][2] == s:
                    q = new[-1][0]
                    new[-1] = [min(q[0], b[0]), q[1], max(q[2], b[2]), b[3]], new[-1][1] + ("\n\n" if wrote else "\n") + p, s
                else:
                    new.append((b, p, s))
            out.append((f, [dict(f, box=b, text=p, **({"part": True} if two else {})) for b, p, _s in new]))
    return [n for f in finds for n in next((new for g, new in out if g is f), [f])] if out else finds


def letter_rows(ink):
    """The rows of letters in the points (xs, ys): [(top, end, width)], without specks and accents that stand alone."""
    xs, ys = ink
    rows = np.unique(ys)
    at = np.flatnonzero(np.diff(rows) > 1)
    tops, ends = np.r_[rows[0], rows[at + 1]], np.r_[rows[at], rows[-1]]
    high = float((ends - tops + 1).max())
    return [(int(a), int(b), int(np.ptp(xs[(ys >= a) & (ys <= b)]) + 1)) for a, b in zip(tops, ends) if b - a + 1 >= 0.45 * high]


def parted_outside(lay, finds, im_np, blab):
    """A find whose box holds a whole balloon and words outside it, above or below (a drawn sound over a balloon: one line of both, the balloon
    painted over, the letters far too large): the balloon's ink tells how much of the text stands in it, the lines before or after are a
    find of their own. A text outside a balloon never joins one inside. -> the finds, the given list when there is none."""
    from . import detect
    from .. import langs
    bubbles, out = lay.get("bubbles") or [], []
    if blab is None or not bubbles:
        return finds
    blab = np.asarray(blab)
    home = [balloon_at(f["box"], bubbles, blab) for f in finds]
    for f, at in zip(finds, home):
        said = [p for p in (f.get("text") or "").strip().split("\n") if p.strip()]
        x0, y0, x1, y1 = [max(0, int(v)) for v in f["box"]]
        if at is not None or len(said) < 2:
            continue
        in_it = np.bincount(blab[y0:y1 + 1, x0:x1 + 1].ravel(), minlength=len(bubbles) + 1)
        for bi in np.argsort(-in_it[1:len(bubbles) + 1]):
            if in_it[bi + 1] < 400:
                break
            mask = blab == bi + 1
            if bubbles[bi].get("drawn") or bi in home or in_it[bi + 1] < O_HOLDS * mask.sum():
                continue
            ys, xs = np.nonzero(mask)
            box = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
            ink = detect._ink_in(im_np, np.pad(mask[box[1]:box[3] + 1, box[0]:box[2] + 1], 1).astype(np.uint8), box, (box[0] - 1, box[1] - 1))
            if ink is None:
                continue
            rows = letter_rows(ink)
            high = float(np.median([b - a + 1 for a, b, _w in rows]))
            much = [langs.text_em(" ".join(ls), lay["src"]) * high / sum(w for _a, _b, w in rows) for ls in (said[k:] for k in range(len(said)))]
            less = [langs.text_em(" ".join(ls), lay["src"]) * high / sum(w for _a, _b, w in rows) for ls in (said[:len(said) - k] for k in range(len(said)))]
            if much[0] < O_TOO_MUCH:
                break   # (all of its words have room in the balloon: only the box is too large)
            ways = [(abs(np.log(m[k])), over, k) for m, over, room in ((much, True, box[1] - y0), (less, False, y1 - box[3])) if room >= O_HIGH * high
                    for k in range(1, len(said)) if O_LEAST <= m[k] < O_TOO_MUCH]
            if not ways:
                break
            _d, over, k = min(ways)
            inner, outer = (said[k:], said[:k]) if over else (said[:len(said) - k], said[len(said) - k:])
            far = [f["box"][0], f["box"][1], f["box"][2], box[1] - 1] if over else [f["box"][0], box[3] + 1, f["box"][2], f["box"][3]]
            p = panel_of(far, lay.get("panels") or [])
            if p is not None:   # (the box ran on over the panel's edge)
                p = lay["panels"][p]
                far = [max(far[0], p[0]), max(far[1], p[1]), min(far[2], p[2]), min(far[3], p[3])]
            sound = all(len(letters_of(s)) <= 12 and len([w for w in s.split() if letters_of(w)]) == 1 for s in outer)
            two = [dict(f, box=[float(v) for v in far], text="\n".join(outer), **({"kind": "sfx"} if sound else {})),
                   dict(f, box=[float(ink[0].min()), float(ink[1].min()), float(ink[0].max() + 1), float(ink[1].max() + 1)], text="\n".join(inner))]
            out.append((f, two if over else two[::-1]))
            break
    return [n for f in finds for n in next((new for g, new in out if g is f), [f])] if out else finds


def whose_words(text, inner, outer, spaced):
    """A find's text over a balloon and words beside it -> (the balloon's part, the words before it, the words after it), by what the app's own
    reader read in the balloon (`inner`) and beside it (`outer`): the one stretch that holds most of the balloon's letters and leaves most of the
    others'. A letter that nobody else read belongs beside the balloon, unless the balloon's reading has another one in its place (a slip).
    None when the text is like neither reading."""
    ends = [m.end() for m in re.finditer(r"\S+\s*" if spaced else r"\w\W*", text)]
    ends = [b for a, b in zip([0, *ends], ends) if letters_of(text[a:b])]
    if not ends or len(ends) > 400:
        return None
    ends = [b + next((m.start() for m in re.finditer(r"\S+", text[b:]) if letters_of(m.group())), 0) for b in ends[:-1]] + [len(text)]   # (marks stay with the word before them)
    lets, at = [], []   # (the letters, and in which word each stands)
    for k, (a, b) in enumerate(zip([0, *ends], ends)):
        for c in letters_of(text[a:b]):
            lets.append(c)
            at.append(k)
    t, at, inn, out, its = "".join(lets), np.asarray(at), np.zeros(len(lets)), np.full(len(lets), 0.25), np.zeros(len(lets), int)
    if inner:
        for op, a, b, c, d in difflib.SequenceMatcher(None, t, inner, autojunk=False).get_opcodes():
            if op == "equal" and (b - a > 1 or len(inner) < 4):
                inn[a:b] = 1.0
            elif op != "insert":   # (as many letters as the reader has there, those next to the balloon's own)
                n = min(b - a, 2 * (d - c))
                inn[a if a else b - n:a + n if a else b] = 0.5
    else:
        inn[:], out[:] = 0.25, 0.0
    if outer:
        for m in runs(t, outer * 3):   # (a sound is often written twice)
            out[m.a:m.a + m.size] = 1.0 if m.b < len(outer) else 0.9
            its[m.a:m.a + m.size] = np.arange(m.b, m.b + m.size) % len(outer)   # (which letter of the sound)
    n, theirs = len(ends), out >= 0.9
    a, b = (np.r_[0.0, np.cumsum(np.bincount(at, v, minlength=n))] for v in (inn, out))
    line = [k in (0, n) or "\n" in text[ends[k - 1] - 1:ends[k - 1]] for k in range(n + 1)]
    _s, _line, _many, i, j = max((round(a[j] - a[i] + b[i] + b[n] - b[j], 4), line[i] + line[j], j - i, i, j) for i in range(n + 1) for j in range(i, n + 1))
    mine = (at >= i) & (at < j)
    if inner and mine.any() and (inn[mine] == 1.0).mean() < (S_LIKE if 2 * mine.sum() >= len(inner) else 2 * S_LIKE) and (mine.all() or theirs[~mine].mean() < 0.8 or 2 * mine.sum() < len(inner)):
        i = j = 0   # (a few letters alike by chance: no word of the balloon's)
    if inner and mine.all() and len(t) > len(inner) + 0.6 * max(len(outer), 3):   # (as many as both have, but the others' are not known again)
        return None
    if inner and outer and i < j and not spaced:   # (no blanks: letters on the balloon's line that nobody read are its own, the reader missed them there: when the sound's are all known, or when these are too few for it)
        kana = {c: c + 96 for c in range(0x3041, 0x3097)}
        lets = lambda side: set("".join(c for c, s in zip(t, side) if s).translate(kana))
        a, b = at[(at < i) & theirs], at[(at >= j) & theirs]
        known, sound = len(a) + len(b) >= S_KNOWN * len(outer), set(outer.translate(kana))
        x, y = int(a.max()) + 1 if len(a) else 0, int(b.min()) if len(b) else n   # (… and not when they are the sound going on: twice, longer than it was read)
        last, first = (its[(at < i) & theirs][-1:] + 1) % len(outer), its[(at >= j) & theirs][:1]   # (… or read otherwise at that end: a slip)
        starts = [k == n or t[int(np.argmax(at == k))].translate(kana) not in "ンッーァィゥェォャュョヮ" for k in (x, y)]   # (… nor before a letter that no word begins with)
        if not line[i] and starts[0] and not last.any() and lets((at >= x) & (at < i)) - sound - lets(at < x) and (known or not len(a) and 2 * (at < i).sum() <= len(outer)):
            i = x
        if not line[j] and starts[1] and not first.any() and lets((at >= j) & (at < y)) - sound - lets(at >= y) and (known or not len(b) and 2 * (at >= j).sum() <= len(outer)):
            j = y
    if i == j and theirs.mean() < S_LIKE or not inner and not theirs[~mine].any():
        return None
    x, y = ([0, *ends][k] for k in (i, j))
    return text[x:y].strip(), text[:x].strip(), text[y:].strip()


def fills(ink, words, src, vertical=False):
    """How much of the letters' ink (xs, ys) in a balloon these words fill (1.0: just these)."""
    from .. import langs
    rows = letter_rows(ink[::-1] if vertical else ink)
    return langs.text_em(" ".join(words.split()), src) * float(np.median([b - a + 1 for a, b, _w in rows])) / sum(w for _a, _b, w in rows) if rows else 0.0


def one_sound(text, src):
    """One short word, once or several times over, as a drawn sound is written (Japanese: in kana)."""
    from .. import langs
    words = {letters_of(w) for w in (text or "").split()} - {""}
    return len(words) == 1 and len(min(words)) <= (12 if langs.source(src).joiner else 6) and not (src == "ja" and re.search("[\u4e00-\u9fff]", text))


def same_paper(im_np, on, box, kind=None):
    """Does the paper of a balloon (`on`: its map) run on into the box, no outline between? Then the map holds only a part of the balloon, and what
    stands in the box is said in it too. `kind`: the reader's block there; words on the balloon's own colour may always be its own (wood, a
    balloon the drawing shines through: no even paper to follow), a sound's white letters may touch the paper."""
    import cv2
    ys, xs = np.nonzero(on)
    x0, y0, x1, y1 = [max(0, int(v)) for v in around([box, [xs.min(), ys.min(), xs.max() + 1, ys.max() + 1]])]
    px, m = im_np[y0:y1, x0:x1, :3].astype(np.int32), on[y0:y1, x0:x1]
    colour, at = np.median(px[m], axis=0), (slice(max(0, int(box[1]) - y0), int(box[3]) + 1 - y0), slice(max(0, int(box[0]) - x0), int(box[2]) + 1 - x0))
    if kind not in (None, "sfx") and px[at].size and np.abs(np.median(px[at].reshape(-1, 3), axis=0) - colour).sum() <= 60:
        return True
    paper = (np.abs(px - colour).sum(axis=2) <= 60).astype(np.uint8)
    _n, lab = cv2.connectedComponents(cv2.erode(paper, np.ones((3, 3), np.uint8)), connectivity=4)
    own = np.bincount(lab[m])
    own[0] = 0
    there = lab[at]
    return bool(own.any() and there.size and (there == own.argmax()).mean() > (S_WHITE if kind == "sfx" else S_PAPER))


def sound_beside(lay, finds, im_np, blab):
    """Before parted_outside: a find over a balloon and words beside it (a drawn sound over a balloon), whatever the finder wrote for the two: both
    on one line, the balloon's words alone, the sound alone. The app's own reader has read the page before: what it read in the balloon and in a
    block of its own beside it tells the words apart (whose_words); where the letters say nothing, the balloon's ink does. In the balloon stays what
    is the balloon's, on the place of its letters; the other words are a find on the reader's block, or on the box's part off the balloon.
    -> the finds, the given list when there is none."""
    from . import detect
    from .. import langs
    bubbles, blocks, src, out = lay.get("bubbles") or [], lay.get("blocks") or [], lay["src"], []
    if blab is None or not bubbles:
        return finds
    blab = np.asarray(blab)
    size = np.bincount(blab.ravel(), minlength=len(bubbles) + 1)
    home = [balloon_at(f["box"], bubbles, blab) for f in finds]

    def cut(b):
        return np.s_[max(0, int(b[1])):max(0, int(b[3])) + 1, max(0, int(b[0])):max(0, int(b[2])) + 1]
    for f, at in zip(finds, home):
        text, box = (f.get("text") or "").strip(), f["box"]
        hit = [b for b in blocks if overlaps(box, b["bbox"])]
        near = [b for b in hit if b.get("bubble") is None and not any(o is not f and overlaps(o["box"], b["bbox"]) for o in finds)]
        off = [b for b in near if blab[cut(b["bbox"])].size and (blab[cut(b["bbox"])] > 0).mean() < S_OFF]   # (beside every balloon's shape)
        if not letters_of(text) or not off and (near or at is not None):
            continue
        part = np.bincount(blab[cut(box)].ravel(), minlength=len(size)) / np.maximum(1, size)
        read_in = {b["bubble"] for b in hit if b.get("bubble") is not None and letters_of(b.get("src"))}
        held_in = {i for i in range(len(bubbles)) if size[i + 1] >= 400 and part[i + 1] >= 0.2 and not bubbles[i].get("drawn")}
        over = held_in | read_in
        over = over if len(over) < 2 else over - {h for o, h in zip(finds, home) if o is not f}   # (another balloon that the box only grazes has its own find)
        bi = max(over, default=None)
        if len(over) != 1 or not size[bi + 1] or bi not in read_in and part[bi + 1] < S_HOLDS or at not in (None, bi):
            continue
        if off:
            off = [b for b in off if not same_paper(im_np, blab == bi + 1, b["bbox"], b.get("kind") or "text")]
            if not off:
                continue
        ys, xs = np.nonzero(blab == bi + 1)
        shape = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]
        ink = detect._ink_in(im_np, np.pad(blab[cut(shape)] == bi + 1, 1).astype(np.uint8), shape, (shape[0] - 1, shape[1] - 1))
        if ink is None:
            continue
        own = [float(ink[0].min()), float(ink[1].min()), float(ink[0].max() + 1), float(ink[1].max() + 1)]
        inner = detect._join_sep(src).join(b["src"] for b in detect._bubble_order([b for b in blocks if b.get("bubble") == bi and letters_of(b.get("src"))], src))
        outer = " ".join(b.get("src") or "" for b in off)
        told = whose_words(text, letters_of(inner), letters_of(outer), langs.source(src).joiner == " ")
        if told is None:   # (one of them misread: by the number of letters)
            n, a, b = (len(letters_of(x)) for x in (text, inner, outer))
            like = min((abs(np.log(n / m)), k) for k, m in enumerate((a, b or a / 4, a + b)))[1] if a else 2
            if like == 2 or not b and not like:
                continue
            told = ("", text, "") if like else (text, "", "")
        said, rest = told[0], "\n".join(x for x in told[1:] if letters_of(x))
        far = None
        if not off and rest:
            lines = [letters_of(g.get("text")) for g in parted_outside(lay, finds, im_np, blab) if not any(g is o for o in finds)]
            if letters_of(said) in lines:
                continue   # (its lines tell the same, and where the others stand: parted_outside)
            u = [max(0.0, float(v)) for v in box]
            room, far = max([(shape[1] - u[1], [u[0], u[1], u[2], shape[1] - 1]), (u[3] - shape[3], [u[0], shape[3] + 1, u[2], u[3]]),
                             (shape[0] - u[0], [u[0], u[1], shape[0] - 1, u[3]]), (u[2] - shape[2], [shape[2] + 1, u[1], u[2], u[3]])])
            p = panel_of(far, lay.get("panels") or [])
            if p is not None:   # (the box ran on over the panel's edge)
                p = lay["panels"][p]
                far = [max(far[0], p[0]), max(far[1], p[1]), min(far[2], p[2]), min(far[3], p[3])]
            full = [(fills(ink, inner, src, v), fills(ink, text, src, v)) for v in ((False, True) if langs.source(src).vertical_text else (False,))] if inner else []
            full = [(a, b) for a, b in full if 1 / S_INK < a < S_INK]
            if said and not full and not one_sound(rest, src):
                continue   # (the ink cannot be measured)
            if said and full and all(a < 0.8 and abs(np.log(b)) < abs(np.log(a)) for a, b in full) or room < 0.15 * (shape[3] - shape[1]) or any(o is not f and overlaps(far, o["box"]) for o in finds) or same_paper(im_np, blab == bi + 1, far):
                if lines:
                    continue
                said, rest = text, ""   # (words of the balloon's that the reader missed; no room for others)
        if not off and not rest and balloon_of_replaced(box, blocks, bubbles) == bi:
            continue   # (only the box is too large: merge_page's rule a)
        others, new = [o for o, h in zip(finds, home) if h == bi and o is not f], []
        if others and not (letters_of(said) and any(held(said, o.get("text")) >= S_SAME for o in others)):
            continue   # (the balloon has its own words from the finder)
        if letters_of(said) and not others:
            new.append(dict(f, box=own, text=said))
        if rest and len(off) > 1:   # (one text over several of the reader's blocks: one find, or on the largest when the balloon lies between them)
            all_of = around([b["bbox"] for b in off])
            off = [dict(max(off, key=lambda b: area(b["bbox"])), **({"bbox": all_of} if (blab[cut(all_of)] > 0).mean() < S_OFF else {}))]
        for b in off or [{"bbox": far}] if off or rest else []:
            words = rest or (b.get("src") or "").strip()
            sound = b.get("kind") == "sfx" or one_sound(words, src)
            if letters_of(words) and (rest or sound and not b.get("weak")):
                new.append(dict(f, box=[float(v) for v in b["bbox"]], text=words, kind="sfx" if sound else "text", **({} if rest else {"lent": True})))   # (`lent`: the reader's words, not the finder's)
        out.append((f, new))
    return [n for f in finds for n in next((new for g, new in out if g is f), [f])] if out else finds


def one_balloon(im_np, boxes, sizes, panel):
    """Do these texts, one under the other, stand on one piece of paper with an edge of its own (a balloon the layout model did not find; the
    panel's edge may cut it), and is it one balloon, not two grown together?"""
    import cv2
    from . import detect
    a = around(boxes)
    w, h = a[2] - a[0], a[3] - a[1]
    x0, y0, x1, y1 = (int(round(v)) for v in (max(panel[0], a[0] - 0.5 * w), max(panel[1], a[1] - h), min(panel[2], a[2] + 0.5 * w), min(panel[3], a[3] + h)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return False
    px = im_np[y0:y1, x0:x1, :3].astype(np.int32)
    at = [[int(max(0, b[0] - x0)), int(max(0, b[1] - y0)), int(max(0, b[2] - x0)), int(max(0, b[3] - y0))] for b in boxes]
    in_text = np.zeros(px.shape[:2], bool)
    for b in at:
        in_text[b[1]:b[3], b[0]:b[2]] = True
    if not in_text.any():
        return False
    q = px[in_text] >> 4
    keys = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(keys, return_counts=True)
    paper = np.median(px[in_text][keys == vals[cnt.argmax()]], axis=0)
    n, lab = cv2.connectedComponents((np.abs(px - paper).sum(axis=2) <= 60).astype(np.uint8), connectivity=4)
    most = np.bincount(lab[in_text], minlength=n)
    most[0] = 0
    if not most.any():
        return False
    shape = (lab == int(most.argmax())).astype(np.uint8)
    lines, _t = cv2.findContours(shape, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(shape, lines, -1, 1, -1)
    if any(shape[b[1]:b[3], b[0]:b[2]].size == 0 or shape[b[1]:b[3], b[0]:b[2]].mean() < R_ON for b in at) or shape.sum() > R_LARGE * in_text.sum():
        return False
    sides = [(shape[:, 0], x0 - panel[0]), (shape[0], y0 - panel[1]), (shape[:, -1], panel[2] - x1), (shape[-1], panel[3] - y1)]
    wide = [s.sum() > 0.3 * min(w, h) for s, _d in sides]   # (a tail may run out)
    if any(o and d > 2 for o, (_s, d) in zip(wide, sides)) or sum(wide) > 2:
        return False
    whole = np.zeros(im_np.shape[:2], bool)
    whole[y0:y1, x0:x1] = shape > 0
    return detect.joined_lobes(whole, boxes, sizes, im_np) is None


def joined_rows(lay, finds, im_np, blab):
    """Rows of one balloon that the finder gave one by one, where the layout knows no balloon (cut by the panel's edge, without an outline): one find.
    Each was a line of its own, the sentence broken, every row in another letter. In a balloon the layout knows they are one line anyway.
    -> the finds, the given list when there is none."""
    from . import detect
    bubbles, src = lay.get("bubbles") or [], lay["src"]
    free = [f for f in finds if f.get("kind") != "sfx" and (f.get("text") or "").strip() and balloon_at(f["box"], bubbles, blab) is None
            and not detect.block_vertical(f["box"], src)]
    if len(free) < 2:
        return finds
    size = {id(f): detect.block_size({"bbox": f["box"], "src": f["text"]}, None, src) for f in free}
    free.sort(key=lambda f: f["box"][1])
    used, new = set(), {}
    for f in free:
        g = [f]
        for c in free if id(f) not in used else ():
            a, b = g[-1]["box"], c["box"]
            s = min(size[id(g[-1])], size[id(c)])
            if c is not f and id(c) not in used and b[1] > a[1] and b[3] > a[3] and max(size[id(g[-1])], size[id(c)]) <= R_SIZE * s and (b[1] - a[3]) <= R_GAP * s \
                    and b[1] - a[1] >= 0.5 * s and min(a[2], b[2]) - max(a[0], b[0]) >= R_XOV * min(a[2] - a[0], b[2] - b[0]):
                g.append(c)
        while len(g) > 1:
            p = panel_of(around([x["box"] for x in g]), lay.get("panels") or [])
            p = lay["panels"][p] if p is not None else [0, 0, lay["w"], lay["h"]]
            if one_balloon(im_np, [x["box"] for x in g], [size[id(x)] for x in g], p):
                used |= {id(x) for x in g}
                new[id(f)] = dict(f, box=around([x["box"] for x in g]), text="\n".join(x["text"].strip() for x in g))
                break
            g.pop()
    return [new.get(id(f), f) for f in finds if id(f) in new or id(f) not in used] if new else finds


HALF_HAS = 0.15   # whole_again: a find lies over a paper half that has so much of its box


def whole_again(lay, finds, blab):
    """Before cut_joined: a balloon the layout model found whole, and the reader, which read its one text as two, laid two paper balloons
    in it that took its place on the map: where one find lies over both and none over one of them alone, the place is the balloon's own
    again. (The words stood in one half.) -> the balloon map, the given one when there is none."""
    from . import detect
    bubbles = lay.get("bubbles") or []

    def share(box, k):
        z = blab[max(0, int(box[1])):int(box[3]) + 1, max(0, int(box[0])):int(box[2]) + 1]
        return float((z == k + 1).mean()) if z.size else 0.0
    for i, b in enumerate(bubbles) if blab is not None else ():
        if b.get("paper") or b.get("drawn") or b.get("through") or "pair" in b or share(b["bbox"], i) >= 0.05:
            continue
        took = [k for k, c in enumerate(bubbles) if k != i and c.get("paper") and not c.get("through") and "pair" not in c
                and detect._inside(c["bbox"], b["bbox"]) >= 0.95 and share(c["bbox"], k) > 0]
        over = [[k for k in took if share(f["box"], k) >= HALF_HAS] for f in finds if (f.get("text") or "").strip()]
        both = {k for ks in over if len(ks) > 1 for k in ks} - {ks[0] for ks in over if len(ks) == 1}
        if len(both) > 1:
            blab = np.where(np.isin(blab, [k + 1 for k in both]), i + 1, blab).astype(np.asarray(blab).dtype)
    return blab


WIDE = 0.75        # row_sizes: a find's box is larger than its words when these take less than this share of it
AS_HIGH = 0.2      # … and two texts are one lettering when the heights of their rows differ by no more than this share


def row_sizes(im_np, mask, texts, src):
    """The letter sizes (px) of one balloon's texts [(box, text)] for cut_joined: from their boxes, as everywhere (detect.block_size). Where the
    finder framed clearly more than the words, that size is too large (30 px for letters of 20), and two texts a line and more apart passed
    for the lines of one: there it is what the text's rows of letters (columns, where it is vertical) are wide together, shared by its
    letters. Only when they are as many as its lines; if the rows do not tell (the finder's box misses one of them, or its lines are not
    the drawn ones), the text counts as one beside it whose rows are as high: one lettering. `mask`: the balloon on the map (HxW bool);
    ink beside it is none of the texts'."""
    from . import detect
    from .. import langs
    out, told, unsure = [], [], []
    for box, text in texts:
        size = detect.block_size({"bbox": box, "src": text}, None, src)
        out.append(size)
        many = sum(bool(x.strip()) for x in (text or "").split("\n"))
        x0, y0, x1, y1 = max(0, int(box[0]) - 9), max(0, int(box[1]) - 9), int(box[2]) + 9, int(box[3]) + 9
        ink = detect._ink_in(im_np, np.pad(mask[y0:y1, x0:x1], 1).astype(np.uint8), box, (x0 - 1, y0 - 1)) if many else None
        if ink is None:
            continue
        rows = letter_rows(ink[::-1] if detect.block_vertical(box, src) else ink)
        own, high = sum(w for _a, _b, w in rows) / langs.text_em(text, src), max(b - a + 1 for a, b, _w in rows)
        if (np.ptp(ink[0]) + 1) * (np.ptp(ink[1]) + 1) < WIDE * (box[2] - box[0]) * (box[3] - box[1]):
            if len(rows) != many or own < LOOSE_MARKS * high:   # (rows much higher than that: not all of the words were seen, or no letters)
                unsure.append((len(out) - 1, high))
                continue
            out[-1] = min(size, own)
        told.append((out[-1], high))
    for i, high in unsure:
        out[i] = min(out[i], max((s for s, h in told if abs(h - high) <= AS_HIGH * h), default=out[i]))
    return out


def _reach(m):
    ys, xs = np.nonzero(m)
    return [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]


def cut_joined(lay, finds, im_np, blab):
    """Before the merge: balloons grown together that the layout model found as one, with a text of the finder's in each part, or
    the finder's in one and the reader's in the other (detect.joined_lobes; the reader's own texts were looked at by detect.split_joined, it often reads only one of the two, on Japanese
    pages above all): each part is a balloon of its own. Without it both texts were one line, lettered in one balloon, the other stayed
    empty. -> (layout, balloon map), the given ones when there is none."""
    from . import detect
    bubbles, src = lay.get("bubbles") or [], lay["src"]
    if blab is None or not bubbles:
        return lay, blab
    by = {}
    for f in finds:
        if (f.get("text") or "").strip():
            by.setdefault(balloon_at(f["box"], bubbles, blab), []).append(f)
    for bi in sorted(k for k in by if k is not None):
        mine = by[bi]
        # (a text of the reader's that no find lies on stays: it has its say too, and may be the one in the other half)
        stay = [b for b in lay["blocks"] if b.get("bubble") == bi and not any(overlaps(f["box"], b["bbox"]) for f in mine)]
        if len(mine) + len(stay) < 2 or len(bubbles) >= 250:
            continue
        texts = [(f["box"], f["text"]) for f in mine] + [(b["bbox"], b.get("src")) for b in stay]
        mask = np.asarray(blab) == bi + 1
        boxes, solid = [t[0] for t in texts], detect.LOBE_SOLID_TWO if any(f.get("part") for f in mine) else detect.LOBE_SOLID
        sizes = [detect.block_size({"bbox": b, "src": s}, None, src) for b, s in texts]
        got = detect.joined_lobes(mask, boxes, sizes, im_np, solid)
        if got is None or len(got[0]) < len(texts):   # (two texts in one part: once more by the letters themselves, where a box is too wide)
            own = row_sizes(im_np, mask, texts, src)
            more = detect.joined_lobes(mask, boxes, own, im_np, solid) if own != sizes else None
            if more is not None and len(more[0]) > (len(got[0]) if got else 1) and all(
                    detect._inside(b, _reach(more[0][k])) > IN_IT for b, k in zip(boxes[:len(mine)], more[1])):
                got = more   # (a box that reaches far out of its part would count as standing in no balloon: balloon_at)
            if not stay and (got is None or len(got[0]) < len(texts)):   # (still: the finder gave them one by one, two notches between them will do)
                more = detect.joined_lobes(mask, boxes, own, im_np, solid, detect.LOBE_FINDS)
                if more is not None and len(more[0]) > (len(got[0]) if got else 1) and all(detect._inside(b, _reach(more[0][k])) > IN_IT for b, k in zip(boxes, more[1])):
                    got = more
        if got is None:
            continue
        if len(bubbles) + len(got[0]) > 251:
            continue
        nums, blab, kin = [bi] + list(range(len(bubbles), len(bubbles) + len(got[0]) - 1)), np.array(blab), other_halves(bubbles, bi)
        bubbles = [dict(b) for b in bubbles] + [dict(bubbles[bi]) for _ in nums[1:]]
        for k, i in enumerate(nums):
            blab[got[0][k]] = i + 1
        rest = [f["box"] for k, fs in by.items() if k != bi for f in fs if f.get("kind") != "sfx"] + [
            b["bbox"] for b in lay["blocks"] if b.get("bubble") != bi and b.get("kind") != "sfx" and not any(overlaps(f["box"], b["bbox"]) for f in finds)]
        for k, i in enumerate(nums):
            part = detect.filled_up(im_np, blab == i + 1, blab == 0, [t[0] for t, g in zip(texts, got[1]) if g == k], rest)
            blab[part] = i + 1
            ys, xs = np.nonzero(part)
            bubbles[i].update(bbox=[float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)], **detect.joined_with(nums + kin, i))
        for i in kin:   # (this one was a half already, cut by the reader's texts: a chain of three now)
            bubbles[i].update(detect.joined_with(nums + kin, i))

        def on(b, nums=nums, blab=blab):
            z = blab[max(0, int(b[1])):int(b[3]) + 1, max(0, int(b[0])):int(b[2]) + 1]
            return max(nums, key=lambda i: int((z == i + 1).sum()))
        lay = dict(lay, bubbles=bubbles, blocks=[dict(b, bubble=on(b["bbox"])) if b.get("bubble") == bi else b for b in lay["blocks"]],
                   units=[u for u in lay["units"] if u.get("bubble") != bi])   # (made anew by the merge)
    return lay, blab


LOOSE = 0.5         # a find's box is a loose frame when its letters take less than this share of it …
LOOSE_PAD = 0.2     # … their own box with so much of a letter round it, as the finder frames words that it frames well
LOOSE_MARKS = 0.7   # … and the size it gives is no smaller than so much of the marks themselves (0.9 and more where it was right)


def letters_box(im_np, inb, box, text, src):
    """The finder now and then frames the whole balloon instead of its words. The letters' size is taken from the box they share
    (typeset.source_size), so a balloon of two short lines looked like one of huge letters, and in a short project all others with it.
    -> where the letters stand inside such a box, [x0, y0, x1, y1]; None when the box is no loose frame or that cannot be told
    (a tone, a drawing, words that run on over the outline). `inb`: the balloon on the map (HxW bool). Ink joined to the balloon's outline is none of them."""
    import cv2
    from .. import langs
    H, W = inb.shape
    x0, y0, x1, y1 = max(0, int(box[0])), max(0, int(box[1])), min(W, int(np.ceil(box[2]))), min(H, int(np.ceil(box[3])))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    z = np.s_[y0:y1, x0:x1]
    on, px = inb[z], im_np[z][:, :, :3].astype(np.int32)
    if on.sum() < 200:
        return None
    q = px[on] >> 4
    keys = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    vals, cnt = np.unique(keys, return_counts=True)
    paper = np.median(px[on][keys == vals[cnt.argmax()]], axis=0)
    ink = on & (np.abs(px - paper).sum(axis=2) > 90)
    n, lab, st, _c = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    rim = on & (cv2.dilate((~on).astype(np.uint8), np.ones((7, 7), np.uint8)) > 0)
    keep = st[:, cv2.CC_STAT_AREA] >= 8
    keep[0] = False
    keep[np.unique(lab[rim])] = False
    st = st[keep]
    if len(st) < 2 or st[:, cv2.CC_STAT_AREA].sum() > 0.5 * on.sum():
        return None
    a0, b0 = float(st[:, 0].min()), float(st[:, 1].min())
    a1, b1 = float((st[:, 0] + st[:, 2]).max()), float((st[:, 1] + st[:, 3]).max())
    size = ((a1 - a0) * (b1 - b0) / (max(1.0, langs.text_em(text, src)) * 1.25)) ** 0.5
    if size < LOOSE_MARKS * np.percentile(np.minimum(st[:, 2], st[:, 3]), 90):   # (words that cross the outline: only some of them were seen)
        return None
    pad = LOOSE_PAD * size
    a0, b0, a1, b1 = max(0.0, a0 - pad), max(0.0, b0 - pad), min(float(x1 - x0), a1 + pad), min(float(y1 - y0), b1 + pad)
    if (a1 - a0) * (b1 - b0) >= LOOSE * (box[2] - box[0]) * (box[3] - box[1]):
        return None
    return [round(v, 1) for v in (a0 + x0, b0 + y0, a1 + x0, b1 + y0)]


def panel_of(box, panels):
    """The panel that holds the middle of a box (its number), or None."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return next((i for i, p in enumerate(panels) if p[0] <= x <= p[2] and p[1] <= y <= p[3]), None)


def stacked_groups(added, blocks, panels=()):
    """Rule b -> lists of added-block dicts (top to bottom), each of 2+ pieces. Pieces of one panel only: a caption that ends
    right above the next panel is not one with the words in that panel (a balloon the reader had not found)."""
    app_out = [b for b in blocks if b.get("bubble") is None]
    cand = sorted([a for a in added if a["bubble"] is None and a["vertical"] and a["kind"] != "sfx"], key=lambda a: a["bbox"][1])
    used, groups = set(), []
    for a in cand:
        if a["id"] in used:
            continue
        g = [a]
        for c in cand:
            if c["id"] in used or c in g:
                continue
            last, nb = g[-1]["bbox"], c["bbox"]
            w = min(last[2] - last[0], nb[2] - nb[0])
            xo = max(0.0, min(last[2], nb[2]) - max(last[0], nb[0]))
            gap = nb[1] - last[3]
            if w > 0 and xo >= B_XOV * w and B_GAP[0] * w <= gap <= B_GAP[1] * w \
                    and max(last[2] - last[0], nb[2] - nb[0]) <= B_WIDE * w and panel_of(last, panels) == panel_of(nb, panels):
                g.append(c)
        if len(g) > 1 and any(overlaps(x["bbox"], b["bbox"]) for x in g for b in app_out):
            used |= {x["id"] for x in g}
            groups.append(g)
    return groups


def letters_of(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text or "").lower() if c.isalnum())


def runs(a, b):
    """The runs of two or more letters the readings `a` and `b` share, in order."""
    return [m for m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if m.size >= 2]


def held(a, b):
    """The share of the shorter reading that the longer one holds (runs)."""
    a, b = sorted((letters_of(a), letters_of(b)), key=len)
    return sum(m.size for m in runs(a, b)) / len(a) if a else 0.0


def beside(a, b):
    """Columns of one caption: level over more than half of the shorter one's height, and less than the narrower one's width
    apart (or overlapping)."""
    return min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * min(a[3] - a[1], b[3] - b[1]) \
        and max(a[0] - b[2], b[0] - a[2]) < min(a[2] - a[0], b[2] - b[0])


def around(boxes):
    return [round(float(v), 1) for v in (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                                         max(b[3] for b in boxes))]


def outside(boxes, ys, xs):
    """Which of the pixels no box covers (NEAR)."""
    out = np.ones(len(xs), bool)
    for x0, y0, x1, y1 in boxes:
        out &= (xs < x0 - NEAR) | (xs >= x1 + NEAR) | (ys < y0 - NEAR) | (ys >= y1 + NEAR)
    return out


def strays(added, blocks, tlab):
    """Rule d -> [(the find, the piece it belongs to, True: at its end)], for vertical text off balloons. The find's letters (two
    or more) are exactly the end or the start of a caption's reading; the finds on that caption read it, but without them;
    its box lies off the caption (QF), nearer than its own shorter side, on a place where the app read no text."""
    off = [f for f in added if f["bubble"] is None and f["kind"] != "sfx"]
    out = []
    for f in off:
        t, x = letters_of(f["src"]), f["bbox"]
        x0, y0, x1, y1 = (int(max(0, v)) for v in x)
        if len(t) < 2 or (tlab[y0:y1, x0:x1] > 0).any() or any(overlaps(x, b["bbox"]) for b in blocks):
            continue
        for b in blocks:
            said, y = letters_of(b.get("src")), b["bbox"]
            if b.get("bubble") is not None or b.get("kind") == "sfx" or len(said) < len(t) + C_LETTERS \
                    or max(y[0] - x[2], x[0] - y[2], y[1] - x[3], x[1] - y[3]) >= min(x[2] - x[0], x[3] - x[1]):
                continue
            on = sorted((g for g in off if g is not f and overlaps(g["bbox"], y)), key=lambda g: -(g["bbox"][0] + g["bbox"][2]))
            last = said.endswith(t)
            if not on or not (last or said.startswith(t)):
                continue
            p = on[-1] if last else on[0]   # (right to left)
            has = letters_of(p["src"])
            if held("".join(g["src"] for g in on), said) >= C_HELD and not (has.endswith(t) if last else has.startswith(t)) \
                    and not any(q is p and e == last for _, q, e in out):   # (given twice: once is enough)
                out.append((f, p, last))
                break
    return out


def columns_on(added, src):
    """Rule e -> [(the caption, the finds on it, the readings in order)], for vertical text off balloons. A find that lies on
    a caption of several columns, narrower than it and with less than half its letters, of the same size, is a column of it: the
    left one comes last. The caption's own reading lacks it as a rule; where it has these letters already, at that end or (three
    or more) anywhere, they are not said twice."""
    from . import detect
    off = [a for a in added if a["bubble"] is None and a["kind"] != "sfx" and letters_of(a["src"])]
    on = {}
    for f in sorted(off, key=lambda a: -(a["bbox"][0] + a["bbox"][2])):   # right to left
        x, n = f["bbox"], len(letters_of(f["src"]))
        size = detect._letter_px(x, f["src"], src)
        best = None
        for p in off:
            y = p["bbox"]
            if p is f or not p["vertical"] or inter(x, y) < E_ON * area(x) or x[2] - x[0] > E_NARROW * (y[2] - y[0]) \
                    or 2 * n > len(letters_of(p["src"])):
                continue
            big = detect._letter_px(y, p["src"], src)
            if max(size, big) < E_SIZE * min(size, big) and (best is None or area(y) < area(best["bbox"])):
                best = p
        if best is not None:
            on.setdefault(best["id"], (best, []))[1].append(f)
    gone = {f["id"] for _, fs in on.values() for f in fs}
    out = []
    for p, fs in on.values():
        if p["id"] in gone:
            continue   # (a piece on a piece on a caption: never seen; left as they are)
        said, mid = letters_of(p["src"]), p["bbox"][0] + p["bbox"][2]
        first, last = [], []
        for f in fs:
            t, left = letters_of(f["src"]), f["bbox"][0] + f["bbox"][2] < mid
            if not (said.endswith(t) if left else said.startswith(t)) and not (len(t) > 2 and t in said):
                (last if left else first).append(f["src"])
        out.append((p, fs, first + [p["src"]] + last))
    return out


def cut(boxes, size, over=F_OVER):
    """Whether boxes, right to left, are one box cut into columns: each starts where the one before ends, or a little under it,
    all level at the top. (Two captions beside each other have a gap between them.) `size`: their letters' height;
    `over` 0: edge to edge only."""
    def follows(a, b):
        w = min(a[2] - a[0], b[2] - b[0])
        near = F_EDGE * min(w, 2 * size)
        return abs(a[1] - b[1]) <= near and -max(near, over * w) <= a[0] - b[2] <= near
    return len(boxes) > 1 and all(follows(a, b) for a, b in zip(boxes, boxes[1:]))


def run_on(im, box, b, words, src):
    """Rules f, g: where a find's `box` begins and ends that runs on past the reader's caption `b` by more than G_PAST letters and one
    for each sign it reads more (`words`: letters, a long dash, dots). The reader's block can end before the caption does, and what
    lies past the cut is neither read nor erased: the box keeps the room of those signs, and on the caption's own paper everything
    drawn there. Empty paper and what lies past the paper (the next panel) go. A caption written on a picture has no paper: its box
    stays. -> (top, end)"""
    from . import detect
    size = detect._letter_px(b["bbox"], b["src"], src)
    more = max(0, len("".join(words.split())) - len("".join(b["src"].split())))
    (x0, y0, x1, y1), (left, top, right, end) = box, b["bbox"]
    if max(top - y0, y1 - end) <= (G_PAST + more) * size:
        return y0, y1

    def part(x, y, u, v):
        return im[max(0, int(y)):max(0, int(v)), max(0, int(x)):max(0, int(u))].astype(np.int32)
    own, k = part(left, top, right, end), max(1, int(size))
    first, last = (np.median(a, axis=(0, 1)) for a in (own[:k], own[-k:]))   # (the paper's colour there: letters hold less than half)
    if np.abs(last - first).sum() < G_TURN:
        last = first

    def level(a, start):
        """Rows of the picture from `start` (0 = the caption's first) without the gradient of the caption's paper"""
        y = (start + np.arange(len(a)) - k / 2)[:, None, None] / max(1, len(own) - k)
        return (a - np.clip(first + y * (last - first), 0, 255) + (first + last) / 2).round().astype(np.int32) if last is not first else a
    own, over, under = level(own, 0), level(part(x0, y0, x1, top), -len(part(x0, y0, x1, top)))[::-1], level(part(x0, end, x1, y1), len(own))
    tint, n = np.unique((own.clip(0, 255) >> 4) @ (256, 16, 1), return_counts=True)   # (one number a pixel: rows of three took 5 times as long)
    tint = np.stack([tint >> 8, tint >> 4 & 15, tint & 15], axis=1) * 16 + 8
    two, out = [tint[n.argmax()]], []   # the caption's paper and its ink (fat letters can hold more of the block than the paper does)
    other = np.abs(tint - two[0]).sum(axis=1) > 120
    if other.any():
        two.append(tint[other][n[other].argmax()])

    def from_two(a):
        return np.stack([np.abs(a - c).sum(axis=2) for c in two])
    if (from_two(own).min(axis=0) <= 60).mean() < G_PLAIN:
        return y0, y1
    for far, strip in ((top - y0, over), (y1 - end, under)):
        if far > (G_PAST + more) * size:
            off, rows = from_two(strip), len(strip)
            on = np.concatenate([[0], np.cumsum((off.min(axis=0) <= 60).mean(axis=1))])
            gone = [y for y in range(rows) if on[min(rows, y + k)] - on[y] < G_PAPER * (min(rows, y + k) - y)]
            drawn = np.flatnonzero((off[:, :gone[0] if gone else rows] > 90).sum(axis=2).min(axis=0) >= 2)   # (a row of one colour is empty)
            far = min(far, NEAR + max(1.25 * more * size, drawn[-1] + 1 if len(drawn) else 0))
        out.append(far)
    return round(float(top - out[0]), 1), round(float(end + out[1]), 1)


def cut_groups(added, blocks, src):
    """Rule f -> [(the finds, right to left, the app's caption they are the columns of)], for vertical text off balloons:
    together they read the caption once."""
    from . import detect
    out, used = [], set()
    for b in blocks:
        if b.get("bubble") is not None or b.get("kind") == "sfx" or not letters_of(b.get("src")):
            continue
        fs = sorted((f for f in added if f["bubble"] is None and f["kind"] != "sfx" and f["id"] not in used
                     and overlaps(f["bbox"], b["bbox"])), key=lambda f: -(f["bbox"][0] + f["bbox"][2]))
        words, at, size = "".join(f["src"] for f in fs), [f["bbox"] for f in fs], detect._letter_px(b["bbox"], b["src"], src)
        if len(letters_of(words)) * C_FULL <= len(letters_of(b["src"])) and held(words, b["src"]) >= C_HELD and cut(at, size) \
                and (cut(at, size, 0) or all(held(f["src"], b["src"]) >= C_HELD for f in fs)   # (over one another: no other caption's box)
                     and not any(held(f["src"], g["src"]) for f, g in zip(fs, fs[1:]))):   # (what lies under both is read once)
            used |= {f["id"] for f in fs}
            out.append((fs, b))
    return out


def too_long(added, blocks, src, im):
    """Rule g -> [(find, top, end)]: the finds off balloons that read what ONE upright caption of the reader reads and run on
    past its top or its end, with where they begin and end then."""
    out = []
    for f in added:
        on = [b for b in blocks if overlaps(f["bbox"], b["bbox"])]
        if f["bubble"] is not None or f["kind"] == "sfx" or len(on) != 1:
            continue
        b, n = on[0], len(letters_of(on[0].get("src")))
        if b.get("bubble") is not None or b.get("kind") == "sfx" or not b.get("vertical") or n < C_LETTERS \
                or len(letters_of(f["src"])) > G_MORE * n or held(f["src"], b["src"]) < C_HELD:
            continue
        top, end = run_on(im, f["bbox"], b, f["src"], src)
        if (top, end) != (f["bbox"][1], f["bbox"][3]):
            out.append((f, top, end))
    return out


def caption_groups(added, blocks, tlab):
    """Rule c -> [(finds in reading order, the app blocks they replace, the reading)], for vertical text off balloons.
    The finder's box can be one column of a caption wide while its text is the whole caption, or it gives a caption in two
    boxes. So a find belongs to a caption it does not overlap (QF) when it lies beside it and their readings are one text,
    and the finds on the caption have not read all of it (two captions with the same words stay two); finds on one caption
    are one when together they read it once and leave columns of it uncovered."""
    def n(xs):
        return sum(len(letters_of(x.get("src"))) for x in xs)
    caps = [b for b in blocks if b.get("bubble") is None and b.get("kind") != "sfx" and letters_of(b.get("src"))]
    groups = [([f], [b for b in caps if overlaps(f["bbox"], b["bbox"])]) for f in added
              if f["bubble"] is None and f["kind"] != "sfx"]
    joined = []

    def parts_of(b):
        on = [g for g in groups if any(x is b for x in g[1])]
        own = [g for g in on if max(held(f["src"], b["src"]) for f in g[0]) >= C_HELD]
        if sum(n(g[0]) for g in on) < C_FULL * n([b]):
            for g in groups:
                if any(g is x for x in on) or (g[1] and (n(g[0]) * C_FULL < n(g[1]) or n(g[0]) < C_FULL * n(g[1] + [b]))):
                    continue   # (a find that reads only its own caption: too few letters for both, however alike their words are)
                words = " ".join(f["src"] for f in g[0])
                if min(n(g[0]), n([b])) >= C_LETTERS and held(words, b["src"]) >= C_HELD \
                        and beside(around([x["bbox"] for x in g[0] + g[1]]), b["bbox"]):
                    return own + [g]
        if len(on) > 1:
            fs = sorted((f for g in on for f in g[0]), key=lambda f: -(f["bbox"][0] + f["bbox"][2]))
            bx = [f["bbox"] for f in fs]
            level = min(v[3] for v in bx) - max(v[1] for v in bx) > 0.5 * min(v[3] - v[1] for v in bx)
            if level and n(fs) * C_FULL <= n([b]) and held("".join(f["src"] for f in fs), b["src"]) >= C_HELD:
                ys, xs = np.nonzero(tlab == b["id"])
                if len(xs) and outside(bx, ys, xs).mean() >= OPEN:
                    return on
        return None
    todo = list(caps)
    while todo:
        b = todo.pop(0)
        part = parts_of(b)
        if not part:
            continue
        new = ([f for g in part for f in g[0]], [])
        for x in [x for g in part for x in g[1]] + [b]:
            if not any(x is y for y in new[1]):
                new[1].append(x)
        groups[:] = [g for g in groups if not any(g is x for x in part)] + [new]
        joined[:] = [g for g in joined if not any(g is x for x in part)] + [new]
        todo = list(caps)   # (the group reaches further now: a caption the reader has in one block a column)
    out = []
    for fs, bs in joined:
        bs.sort(key=lambda b: -(b["bbox"][0] + b["bbox"][2]))   # right to left
        said = "".join(letters_of(b["src"]) for b in bs)

        def place(f):
            m = runs(letters_of(f["src"]), said)
            return sum((r.b + r.size / 2) * r.size for r in m) / sum(r.size for r in m)
        if all(held(f["src"], said) >= C_HELD for f in fs):
            fs.sort(key=place)   # where the caption's own reading has them
        else:
            fs.sort(key=lambda f: -(f["bbox"][0] + f["bbox"][2]))
        out.append((fs, bs, [x["src"] for x in (fs if n(fs) >= C_FULL * n(bs) else bs)]))
    return out


def with_own(own, words):
    """The reader's `words` for rule h, with the find's `own` reading in the place of the letters the two share: the finder reads the better."""
    at = [(i, c) for i, ch in enumerate(words) for c in letters_of(ch)]
    few, all_ = letters_of(own), "".join(c for _i, c in at)
    same = runs(few, all_)
    if own.strip() in words or held(own, words) < C_FULL or not same:
        return words
    a, b = same[0].b - same[0].a, same[-1].b + len(few) - same[-1].a   # (its first and last letters may be read otherwise, too)
    if not C_FULL * len(few) <= b - a <= (2 - C_FULL) * len(few):
        return words   # (its words stand apart in the reader's: what is between them stays)
    i, j = at[max(0, a)][0], at[min(len(at), b) - 1][0] + 1
    if re.search(r"\s", words.strip()):
        i, j = len(words) - word_end(words[::-1], len(words) - at[same[0].b][0], len(words) - i), word_end(words, at[same[-1].b + same[-1].size - 1][0] + 1, j)
        return " ".join(t for t in (words[:i].strip(), own.strip(), words[j:].strip()) if t)
    return words[:i] + own.strip() + words[j:]


def word_end(words, k, j):
    """Where a piece of `words` ends that is read alike up to k and by count goes up to j: not inside a word (the reader has a letter too many or too few)."""
    rest = re.match(r"\S*", words[j:]).group()
    gap = re.search(r"\s\S*$", words[k:j]) if rest and not words[j - 1].isspace() else None
    return k + gap.start() if gap else j + len(rest) if len(rest) <= 2 and not words[j - 1].isspace() else j


def read_in_part(added, blocks):
    """Rule h -> [(the find, the app block it has read only in part)], for lines of text off balloons (columns: rule c). One find on the block and
    no other text under it, its words are in the block's reading, and that has clearly more of them (C_FULL, and C_LETTERS at least)."""
    out = []
    for b in blocks:
        if b.get("bubble") is not None or b.get("kind") == "sfx" or b.get("vertical"):
            continue
        on = [f for f in added if overlaps(f["bbox"], b["bbox"])]
        if len(on) != 1 or on[0]["bubble"] is not None or on[0]["kind"] == "sfx" or sum(overlaps(on[0]["bbox"], x["bbox"]) for x in blocks) != 1:
            continue
        few, all_ = letters_of(on[0]["src"]), letters_of(b.get("src"))
        if len(few) < C_FULL * len(all_) and len(all_) - len(few) >= C_LETTERS and held(few, all_) >= C_FULL:
            out.append((on[0], b))
    return out


def grown(box, ys, xs, short, sfx, others):
    """The net -> the box of a piece over the letters it took over (pixels ys, xs), or `box` itself when it covers them:
    when OPEN of the pixels, or most of a letter, lies outside it. `others` = the other pieces' boxes (a pixel in one of them is
    that piece's to cover). A mask that is a box round the letters, and a sound effect's (its outline's glow and specks are
    in it), says nothing about where letters stand: there the box grows only when the finder's reading is `short` (it has
    not read all the app read there)."""
    import cv2
    out = outside([box], ys, xs)
    if not out.any():
        return box
    free = np.ones(len(xs), bool)
    for x0, y0, x1, y1 in others:
        free &= (xs < x0) | (xs >= x1) | (ys < y0) | (ys >= y1)
    out &= free
    oy, ox = ys.min(), xs.min()
    m = np.zeros((ys.max() - oy + 1, xs.max() - ox + 1), np.uint8)
    m[ys - oy, xs - ox] = 1
    if (sfx or m.mean() >= BOXY) and not short:
        return box
    if out.mean() >= OPEN:
        take = free
    else:
        k, lab = cv2.connectedComponents(m, connectivity=8)
        of = lab[ys - oy, xs - ox]
        size = np.bincount(of, minlength=k)
        whole = (np.bincount(of[out], minlength=k) >= 0.5 * size) & (size >= 0.25 * np.median(size[1:]))   # (no specks)
        whole[0] = False
        take = whole[of]
    if not take.any():
        return box
    return around([box, [xs[take].min(), ys[take].min(), xs[take].max() + 1, ys[take].max() + 1]])


def rebuild(lay, blocks, im_np, blab, opts, whole=(), cuts=()):
    """The units of a page from its blocks, by the reader's own rules (letter sizes from block_size). `whole` = the blocks that
    are a caption of several columns; `cuts` = lists of blocks that are the columns of one caption."""
    from . import detect
    src = lay["src"]
    W, H = lay["w"], lay["h"]
    bubbles = [{"bbox": b["bbox"]} for b in lay["bubbles"]]
    rtl = opts.get("rtl") if isinstance(opts.get("rtl"), bool) else None
    units = detect.build_units(blocks, bubbles, lay["panels"], W, H, src, rtl,
                               sure_reader=str(lay.get("ocr") or "").startswith("paddle-"), strip=opts.get("strip") is True,
                               whole=whole, cuts=cuts)
    sizes = {b["id"]: detect.block_size(b, None, src) for b in blocks}
    detect.mark_units(im_np, units, blocks, blab, sizes, sizes, lay["panels"], src)
    return units


def reader_alone(units, blocks, finds, ocr=None):
    """The units, those in a balloon that only the reader saw marked unsure (`alone` above); their blocks are to be read again. ocr: the
    page's reader; one that finds the lines before it reads them (paddle-) saw lettering there, whatever the layout model's score (it
    scores western and Korean lettering low, and a second reading lifts no short line: NO!, 응.)."""
    from . import detect
    if str(ocr or "").startswith("paddle-") or not any((f.get("text") or "").strip() for f in finds):
        return units   # (no answer for this page says nothing about its balloons)
    by, out = {b["id"]: b for b in blocks}, []
    for u in units:
        bl = [by[i] for i in u["blocks"] if i in by]
        if bl and u.get("bubble") is not None and not u.get("low") and (u.get("src") or "").strip() \
                and not any(b.get("found") for b in bl) and max(float(b.get("score", 1.0)) for b in bl) < detect.LOW_SCORE:
            u = dict(u, low=True, low_score=True)
            for b in bl:
                if (b.get("src") or "").strip():
                    b["doubt"] = True
        out.append(u)
    return out


def reader_saw(lay, split_of, mixed, sep):
    """What the app's own reader had read where the finds stand now -> [(the finds' ids, the text)]: a third reading, beside the finder's and the
    copy the translator model makes of it (translate.apply_piece_reading). `split_of`: {block the finds replace: the finds on it}. The reader often
    has a whole balloon in one block where the finder boxes every row, or the other way round: finds and blocks that lie on each other stand
    together. None where one of the blocks has no text, and none with a find of `mixed`, whose own text was put together with the reader's
    or is the reader's (sound_beside): it would be counted twice, against a right copy."""
    at, groups = {b["id"]: b for b in lay["blocks"]}, []
    for n, i in enumerate(dict.fromkeys([i for u in lay["units"] for i in u["blocks"]] + list(at))):   # (in reading order)
        if split_of.get(i):
            text = "" if at[i].get("found") else (at[i].get("src") or "").strip()   # (a find of an earlier run: not the reader's words)
            ids, texts = set(split_of[i]), [(n, text if letters_of(text) else None)]
            for g in [g for g in groups if g[0] & ids]:
                ids, texts = ids | g[0], texts + g[1]
            groups = [g for g in groups if not g[0] & ids] + [(ids, texts)]
    return [(ids, sep.join(t for _n, t in sorted(texts))) for ids, texts in groups if all(t for _n, t in texts) and not ids & mixed]


ON_ITS = 0.9   # merge_page: with this share of its box on its balloon's map, the box is all the text's (the map can lack a strip under its last row)
TALL = 0.35   # how far tall letters may reach out of their line's box (of a letter's size)


def merge_page(lay, finds, im_np, blab, tlab_in, opts, tag="finder"):
    from . import detect
    from .. import checks, langs
    src = lay["src"]
    blocks = [dict(b) for b in lay["blocks"]]
    nxt = max([b["id"] for b in blocks] or [0]) + 1
    added, split_of, pieces, lent = [], {}, [], set()
    abal = {}   # rule a: added block id -> the balloon it took (its box fill stays inside that balloon)
    over = [balloon_at(f["box"], lay["bubbles"], blab) for f in finds]
    home = [balloon_of_replaced(f["box"], blocks, lay["bubbles"]) if b is None else b for f, b in zip(finds, over)]   # (rule a)
    beside, last = behind(lay, finds, home, im_np, blab), next_line(lay, finds, home, im_np, blab)
    for n, (f, bub) in enumerate(zip(finds, home)):
        bx = f["box"]
        if not (f.get("text") or "").strip():
            continue
        if n in beside:
            bx, bub = beside[n], None
            if bx is None:
                continue
        elif n in last:
            bub, bx = last[n]
            abal[nxt] = bub
        elif over[n] is None and bub is not None:
            abal[nxt] = bub
        kind = "sfx" if (f.get("kind") == "sfx" and bub is None) else "text"
        added.append({"id": nxt, "kind": kind, "bbox": [round(v, 1) for v in bx],
                      "score": round(f.get("score", 1.0), 3), "bubble": bub,
                      "vertical": detect.block_vertical(bx, src), "src": f["text"].strip(), "found": True,
                      "extra": tag, **({"past": True} if n in last else {})})
        pieces.append((bx, nxt))
        if f.get("lent"):
            lent.add(nxt)
        nxt += 1
    nofill = set()
    joiner = detect._join_sep(src)
    H, W = lay["h"], lay["w"]
    tlab = np.zeros((H, W), np.int32)
    if tlab_in is not None:
        tlab[:] = np.asarray(tlab_in).astype(np.int64)
    tall = langs.source(src).vertical_text
    for f, p, last in (strays(added, blocks, tlab) if tall else ()):   # rule d
        p["src"] = joiner.join([p["src"], f["src"]] if last else [f["src"], p["src"]])
        added[:] = [a for a in added if a is not f]
        pieces[:] = [(bx, pid) for bx, pid in pieces if pid != f["id"]]
    for p, fs, words in (columns_on(added, src) if tall else ()):   # rule e
        gone = {f["id"] for f in fs}
        p["bbox"] = around([p["bbox"]] + [f["bbox"] for f in fs])
        p["src"], p["joined"] = joiner.join(words), 1 + len(fs)
        added[:] = [a for a in added if a["id"] not in gone]
        pieces[:] = [(bx, p["id"] if pid in gone else pid) for bx, pid in pieces]
    for g in stacked_groups(added, blocks, lay["panels"]):   # rule b
        j = g[0]
        reps = [b for b in blocks if b.get("bubble") is None and any(overlaps(x["bbox"], b["bbox"]) for x in g)]
        boxes_in = [b["bbox"] for b in reps] + [x["bbox"] for x in g if any(overlaps(x["bbox"], b["bbox"]) for b in reps)]
        j["bbox"] = [round(min(b[0] for b in boxes_in), 1), round(min(b[1] for b in boxes_in), 1),
                     round(max(b[2] for b in boxes_in), 1), round(max(b[3] for b in boxes_in), 1)]
        j["src"] = joiner.join(x["src"] for x in g)
        j["vertical"] = detect.block_vertical(j["bbox"], src)
        j["joined"] = len(g)
        gone = {x["id"] for x in g[1:]}
        added[:] = [a for a in added if a["id"] not in gone]
        pieces[:] = [(bx, j["id"] if pid in gone else pid) for bx, pid in pieces]
        nofill.add(j["id"])
    own = {a["id"]: [a["bbox"]] for a in added}   # the finder's own boxes of each piece (rule c: of all its parts)
    taken = {}   # rule c: app block id -> the caption's piece
    for fs, bs, words in (caption_groups(added, blocks, tlab) if tall else ()):
        j = fs[0]
        gone = {f["id"] for f in fs[1:]}
        own[j["id"]] = [f["bbox"] for f in fs]
        j["bbox"] = around(own[j["id"]] + [b["bbox"] for b in bs])
        j["src"] = joiner.join(words)
        j["vertical"] = detect.block_vertical(j["bbox"], src)
        if gone:
            j["joined"] = len(fs)
            if gone & nofill:
                nofill.add(j["id"])
        added[:] = [a for a in added if a["id"] not in gone]
        pieces[:] = [(bx, j["id"] if pid in gone else pid) for bx, pid in pieces]
        taken.update({b["id"]: j["id"] for b in bs})
    for f, b in read_in_part(added, blocks):   # rule h
        f["bbox"], f["src"] = around([f["bbox"], b["bbox"]]), with_own(f["src"], b["src"]).strip()
        taken[b["id"]] = f["id"]
    cuts = []
    for fs, b in (cut_groups(added, blocks, src) if tall else ()):   # rule f
        cuts.append([f["id"] for f in fs])
        top, words = b["bbox"][1], "".join(f["src"] for f in fs)
        for f in fs:   # (one of the boxes can reach far below its column, into the next panel; all can start under a bracket)
            y0, y1 = run_on(im_np, f["bbox"], b, words, src)
            f["bbox"] = [f["bbox"][0], top if 0 < y0 - top <= NEAR else y0, f["bbox"][2], y1]
            own[f["id"]] = [f["bbox"]]
        pieces[:] = [(own[pid][0] if pid in cuts[-1] else bx, pid) for bx, pid in pieces]
    for f, top, end in (too_long(added, blocks, src, im_np) if tall else ()):   # rule g
        if own[f["id"]] == [f["bbox"]] and not any(f["id"] in g for g in cuts):   # (one box, not of a caption put together above)
            f["bbox"] = [f["bbox"][0], top, f["bbox"][2], end]
            own[f["id"]] = [f["bbox"]]
            pieces[:] = [(f["bbox"] if pid == f["id"] else bx, pid) for bx, pid in pieces]
    for b in list(blocks):
        ab = area(b["bbox"])
        ov = [taken[b["id"]]] if b["id"] in taken else []
        ov = list(dict.fromkeys(ov + [pid for bx, pid in pieces if inter(bx, b["bbox"]) > QF * min(ab, area(bx))]))
        if ov:
            blocks.remove(b)
            split_of[b["id"]] = ov
    saw = reader_saw(lay, split_of, lent | set(taken.values()), joiner) if src in checks.THIRD_LOOK else []
    # a dropped block's glyph pixels go to the nearest of the pieces on it, and the piece's box covers them (the net)
    got = {}
    read = {b["id"]: len(letters_of(b.get("src"))) for b in lay["blocks"]}
    for bid, pids in split_of.items():
        ys, xs = np.nonzero(tlab == bid)
        if len(ys):
            d = []
            for pid in pids:
                d.append(np.min([np.hypot(np.maximum(0, np.maximum(x0 - xs, xs - x1)), np.maximum(0, np.maximum(y0 - ys, ys - y1)))
                                 for x0, y0, x1, y1 in own[pid]], axis=0))
            to = np.asarray(pids)[np.argmin(np.stack(d), axis=0)]
            tlab[ys, xs] = to
            for pid in pids:
                got.setdefault(pid, []).append((ys[to == pid], xs[to == pid], [read[bid] / len(pids)]))
    blocks += added
    for a in added:
        if a["bubble"] is not None or a["id"] not in got:
            continue   # (a balloon's line has the balloon for its box)
        ys, xs, n = (np.concatenate(v) for v in zip(*got[a["id"]]))
        if not len(xs):
            continue
        short = len(letters_of(a["src"])) < C_FULL * n.sum()
        box = grown(a["bbox"], ys, xs, short, a["kind"] == "sfx", [b["bbox"] for b in blocks if b is not a])
        if box is not a["bbox"]:
            a["bbox"] = box
            a["vertical"] = detect.block_vertical(box, src)
    for a in added:
        if any(a["id"] in c for c in cuts):
            a["vertical"] = True   # (a last column of one letter too)
    ren = {b["id"]: i + 1 for i, b in enumerate(blocks)} if split_of else {b["id"]: b["id"] for b in blocks}
    whole = {ren[a["id"]] for a in added if a["bbox"][2] - a["bbox"][0] > WIDER * max(bx[2] - bx[0] for bx in own[a["id"]])}
    pre_box = [(b["id"], bx) for b in added for bx in own[b["id"]]]
    sounds = {b["id"] for b in added if b["kind"] == "sfx"}
    high = {b["id"]: min(b["bbox"][2] - b["bbox"][0], b["bbox"][3] - b["bbox"][1], (area(b["bbox"]) / (max(1.0, langs.text_em(b["src"], src)) * 1.25)) ** 0.5)
            for b in added}   # (a letter's size)
    within = {b["id"]: b["bubble"] + 1 for b in added if b["bubble"] is not None}
    for b in blocks:
        b["id"] = ren[b["id"]]
        if b.get("inside") is not None:
            b["inside"] = ren.get(b["inside"])
            if b["inside"] is None:
                b.pop("inside")
    units = rebuild(lay, blocks, im_np, blab, opts, whole, [[ren[i] for i in c] for c in cuts])
    idmap = {b["id"]: ren.get(b["id"]) for b in lay["blocks"]}
    olds = {}
    for u in lay["units"]:
        ids = [idmap.get(i) for i in u["blocks"]]
        if None not in ids:
            olds[tuple(ids)] = dict(u, blocks=ids)
    new_units = [u for u in units if tuple(u["blocks"]) not in olds]   # (🖼 only these get a ground mark below)
    units = reader_alone([dict(olds[tuple(u["blocks"])], id=u["id"]) if tuple(u["blocks"]) in olds else u for u in units], blocks, finds, lay.get("ocr"))
    rough = np.zeros(tlab.shape, bool)   # (what a sound has only because its box lies there, not by its letters)
    for pid, bb in pre_box:
        if pid in nofill and (tlab == pid).any():
            continue   # rule b: the joined caption keeps the app's glyph mask of the block(s) it replaced
        x0, y0, x1, y1 = (int(max(0, bb[0])), int(max(0, bb[1])), int(min(W, bb[2])), int(min(H, bb[3])))
        reg = tlab[y0:y1, x0:x1]
        if pid in abal:   # rule a: fill only the balloon's own pixels (bubble label bi + 1; without a mask, its box)
            bi = abal[pid]
            if blab is not None:
                inb = np.asarray(blab)[y0:y1, x0:x1] == bi + 1
            else:
                bb2 = lay["bubbles"][bi]["bbox"]
                yy, xx = np.mgrid[y0:y1, x0:x1]
                inb = (xx >= bb2[0]) & (xx < bb2[2]) & (yy >= bb2[1]) & (yy < bb2[3])
            reg[(reg == 0) & inb] = pid
            continue
        if pid in sounds:
            rough[y0:y1, x0:x1] |= reg == 0
        reg[reg == 0] = pid
    # a sound's box is a rough frame round drawn letters, and a sound stays: what it covers of a smaller text's box is the text's, and
    # nobody's close round that box, where tall letters reach out of it (else half a sign under a sound was never erased, and its
    # translation stood on it)
    for pid, bb in pre_box if sounds else ():
        if pid in sounds or pid in nofill:
            continue
        larger = [sid for sid, sb in pre_box if sid in sounds and area(bb) < area(sb)]
        g = int(np.ceil(TALL * high[pid]))
        for r, to in ((g, 0), (0, pid)):
            x0, y0, x1, y1 = (int(max(0, bb[0] - r)), int(max(0, bb[1] - r)), int(min(W, bb[2] + r)), int(min(H, bb[3] + r)))
            reg = tlab[y0:y1, x0:x1]
            over = rough[y0:y1, x0:x1] & (np.isin(reg, larger) | (reg == 0))
            if pid in within and blab is not None:   # (a balloon's text: only on its balloon, the drawing beside it stays guarded)
                inb = np.asarray(blab)[y0:y1, x0:x1] == within[pid]
                if r or not inb.size or inb.mean() < ON_ITS:
                    over &= inb
            reg[over] = to
    if split_of:
        lut = np.zeros(int(max(tlab.max(), max(ren))) + 1, np.int32)
        for o, n in ren.items():
            lut[o] = n
        tlab = lut[tlab]
    # 🖼 the ground under each NEW piece off a balloon (art_text); a carried-over piece keeps the reader's mark as it was
    # (none on a layout read before the mark existed, or where there was too little ground: it is translated)
    from . import ground
    ground.mark(im_np, new_units, tlab, blab)
    for i, b in enumerate(blocks):   # (found in a balloon: the letters' own place where the box is a loose frame round them)
        if blab is not None and b.get("found") and b.get("bubble") is not None and (b.get("src") or "").strip():
            t = letters_box(im_np, np.asarray(blab) == b["bubble"] + 1, b["bbox"], b["src"], lay["src"])
            if t is not None:
                blocks[i] = dict(b, letters=t)
    out = dict(lay, blocks=blocks, units=units)
    out.pop("reader_saw", None)
    if saw:
        out["reader_saw"] = [{"blocks": sorted(ren[i] for i in ids), "src": t} for ids, t in saw]
    return out, tlab, len(added)
