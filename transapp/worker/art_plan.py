# SPDX-License-Identifier: AGPL-3.0-only
"""art_plan (the worker's part): the PICTURES of the artwork-lettering planner.

The planner (transapp/art_plan.py, in the app's process) asks the project's translator model how a line written on the
artwork (a sign, a screen, a sound effect: a unit with no balloon) should be lettered, and keeps the answer as the line's
`look` (by "model", transapp/line_looks). Everything that touches page pixels runs here, in a worker process of its own,
so the app's process never decodes a page (as with every other page stage). The model call itself stays in the app
(Jobs.chat: the kept translator model, or the project's hosted model).

It is the lettering test's scaffold (the lettering experiments' harness: common.frame, prompts, hints, run.checks /
findings / score), turned into app code on the app's own pieces: the renderer is worker/letter_spec (through
line_looks.check_spec / draw), the source facts are line_looks.original_facts, the width guide is measured by the
renderer itself, and the read-back uses the app's own line readers (worker/paddle_ocr) on the CPU.

    python -m transapp.worker artplan <project dir>
    stdin  = one request per line (JSON); stdout = one answer per line, each with "re": the request's op
      {"op": "start", "page", "unit", "text", "dst", "short"?: true (a short review: REVIEW_ASK_SHORT)}
                                                             -> {"re": "start", "ok", "messages" | "why"}
      {"op": "check", "unit", "answer", "attempt": 1 | 2}   -> {"re": "check", "usable", ...}: see check()
      {"op": "captions", "page"}     -> {"re": "captions", "captions": [{"unit", "letters", "px"}]}: worker/caption.of_page
      {"op": "caption", "unit", "look"} -> {"re": "caption", "usable", "spec", "check", "accept"}: a started piece lettered by
                                                                rule in the project's caption look, no model (worker/caption.letter)
      {"op": "done", "unit"}                                 -> {"re": "done"}
    An empty line or the end of stdin ends it. An answer's "error" is a class name only (no path, no page text).

The picture a model gets: a roomy FRAME round the line's box (the box + a pad of 48 to 240 page px: the surface is seen
and a longer translation has room), enlarged by a whole factor to about LONG_SIDE px, with pixel rulers on the top and
left edge and four magenta corner marks just outside the box. Everything the model answers is in that picture's pixels;
check() turns it into page pixels before line_looks checks it. Nothing is clipped at the box (the model is trusted with the placement:
its judgment is not second-guessed): what counts is the lettering running off the picture or ending nearer to its edge
(or to the border of the panel holding the line) than a small margin (EDGE_MIN / EDGE_SHARE), covering a balloon or other
lettering, not reading back, a letter size far from the original's. Colours are the model's too, but where its letters stand out
clearly less than the original's did from their own paper (a label whose paper was erased with its letters): contrast.py.
"""
import base64
import io
import itertools
import json
import math
import os
import sys
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .. import langs, line_looks
from . import cjk_break, contrast, letter_h
from . import letter_spec as L
from .common import job_options, load_rgb, models_dir, read_json, src_path

LONG_SIDE = 960            # the picture's long side is brought near this by a whole factor 1..4 (the measured scaffold's)
MARK = (255, 0, 255)       # the corner marks of the box
MARGIN = 6                 # px (page) round the box / the lettering that a read-back crop takes in
OCR_OK = 0.8               # read-back match from which a drawing "reads as the translation"
SIZE_CLEAR = (0.7, 1.45)   # letter size outside this share of the original's: "a clear difference" (said in the review)
SIZE_STEP = 0.15           # ... and how far outside, in steps of about 15 % (the kept round prefers the nearer)
SIZE_ACCEPT = (0.5, 2.0)   # a plan whose letters are outside this share of the original's is not used (the app letters)
BOX_FILL = 0.025           # ... nor one under a box floor, sqrt(this x the box's area / characters): letters at that size
                           # cover under 2.5 % of the box the finder drew round the original. Two floors (under_floor):
                           # the measured original's (its characters; under it the measure is wrong) and the plan's (the
                           # longer of original and translation). From the box and the texts alone, so a wrong measure
                           # cannot pass them (12-11: dark signs on grey plates measured at 3.4 / 6.8 / 9.2 px under
                           # floors of 8.1 / 8.7 / 12.4, ko -> ja planned at 5 - 6 px under 8.1; every rightly measured
                           # line of the made-up pages measures 1.77 x its floor or more)
BOX_FLOOR_TURN = 10        # degrees: a line turned more than this (and less than 90 - this) gets no box floor
LOST_BAD = 0.01            # more than this share of the lettering beyond the picture = it runs off the picture
EDGE_MIN = 6               # px (page): the least room a plan's letters keep inside the picture and the panel holding the
EDGE_SHARE = 0.15          # line, or this share of their letter height if more; never more than the original lettering's
                           # own room on that side (one that runs to an edge may be matched, not crossed); no ink beyond
                           # the page at all (lettering ran off both page sides with 0.89 % of it lost,
                           # under LOST_BAD; another touched both sides)
SIDES = ("left", "top", "right", "bottom")
COVER_BAD = 0.02           # more than this share of the lettering on a balloon or on other lettering = it covers them
ART_BAD = 0.08             # more than this share of the seen letters on drawn art beyond the original's spot (the
                           # letterer's own "on_ink" test: typeset.picture_faults / art_near, ON_ART) = it lies on the art
SURFACE_BAD = 0.06         # more than this share of the lettering, outside the original's box, on a ground of another
                           # colour than the original's ground (a photo above a banner, the jacket round a badge) = off
                           # (the 45 stored looks of 12-08: kept ones ≤ 0.034; a title off its banner 0.103)
SURFACE_TOL = 40           # how far (per colour channel) beyond the original ground's 5 - 95 % range counts as another
SURFACE_REF_MIN = 30       # fewer erased letter pixels than this in the box: the whole box is the original's ground
INK = 32                   # alpha from which a layer pixel is ink
ANSWER_MAX = 20000         # characters of an answer kept in a retry conversation
REVIEW_ANSWER_MAX = 9000   # characters of the last answer a review repeats
MAX_ANSWER = 200_000       # an answer longer than this is not read
GUIDE_FACE = "sans_bold"   # the face the width guide is measured with
GUIDE_PX = 100.0           # ... at this letter height
READ_SHORT = 96            # a read-back crop is enlarged so its short side is about this (at most READ_UP x)
READ_UP = 4
READERS = {"lat": "paddle-en", "zhs": "paddle-en", "zht": "paddle-en", "ko": "paddle-ko", "cyr": "paddle-ru"}
TARGET_NAME = {"zh-hans": "Simplified Chinese", "zh-hant": "Traditional Chinese"}

PROMPT = """You are the letterer of a translated comic page.

The attached picture is a part of the page, {W} x {H} pixels. It shows lettering that is part of the artwork itself (a sign, a screen, clothing, a sheet of paper, a sound effect …), not a speech bubble, with the surface around it. Four magenta corner marks show which lettering is meant; the dark bands on the top and left edge are pixel rulers. Marks and rulers are our aids, not part of the artwork. Our tool has already erased that lettering from the page and filled the surface in; what is missing is the translation, drawn so that it takes the original's place and looks as if the artist had lettered it. You do not draw it yourself: you describe how it must be lettered, and a renderer draws your description.

Piece data (pixels of the attached picture, origin at the top left):
PIECE {PIECE}

- `box` = [x1, y1, x2, y2]: where the ORIGINAL lettering sits (the corner marks). It is a guide, not a limit. The translation belongs to the same place, centred where the original is, but it has another length: it may be wider or narrower than `box` or take more lines. You decide how large and how wide it must be to look right on this surface. Keep it on the surface it belongs to, off faces and other lettering, and inside the picture: what leaves the picture is cut off.
- `translation`: the text to letter, in {LANG}.

{FACTS}

Look at the original lettering and describe the translation's lettering so that it matches it. Letters about as high as the original's look right; if the text then gets too long for the surface, break it into more lines or make it a little smaller. It must stay readable: a machine reader checks that the drawing reads back as the translation.

{RULES}"""

RULES = """Answer with one JSON object with these fields (all lengths and points in pixels of the picture):

- `plan`: one sentence, worked out with the numbers above before the other fields: the lines you chose, the letter height, how wide and high the text gets with them, and where its centre is.
- `face`: the kind of lettering, one of:
{FACES}
- `weight`: 1 (thin), 2 (regular), 3 (bold) or 4 (black).
- `italic`: true if the original is slanted, else false.
- `case`: "upper" to draw the translation in capitals, "as_is" to keep it as given.
- `fill`: the colour of the letters as "#rrggbb".
- `outline`: null, or {{"color": "#rrggbb", "width_px": number}} if the original's letters have an edge of another colour.
- `shadow`: null, or {{"color": "#rrggbb", "dx": number, "dy": number}} if the original has a shadow (dx to the right, dy down).
{WRITING}
- `letter_height_px`: the height of a capital letter (or of one full-size character). The text is drawn at exactly this height.
- `center`: [x, y], the middle of the whole lettering. The text is centred on this point.
- `angle_deg`: the turn of the text about `center`, in degrees: 0 = level, positive = clockwise (the line runs down to the right), negative = anticlockwise (it rises to the right).
- `align`: "left", "center" or "right": how the lines stand to each other{ALIGN_V}.
- `tracking`: extra space between letters as a share of the letter height: 0 normal, -0.2 tight, up to 1 wide.
- `bend`: 0 for a straight line; up to 1 if the line arches upward in the middle, down to -1 if it sags.
- `quad`: null. Only if the original is clearly seen in perspective (one end of the line smaller than the other): the four corners of the area the text must fill as it lies on the surface, [[x, y], [x, y], [x, y], [x, y]], in the order top-left, top-right, bottom-right, bottom-left OF THE TEXT (the corner where reading starts comes first). With a `quad`, the text is fitted into it and `center` and `angle_deg` are not used.

Answer with the JSON object only: no explanation, no code fence."""

CASE_RULE = '- `case`: "upper" to draw the translation in capitals, "as_is" to keep it as given.'
CASE_CAPS = ('- `case`: "upper": this project letters in capitals, so the translation is drawn in capitals whatever you '
             'write here (the room shown above is measured in capitals).')
assert CASE_RULE in RULES

WRITING_BOTH = """- `writing`: "horizontal", or "vertical" if the letters must be stacked top to bottom as in the original (every letter upright, one under the other).
- `lines`: the translation split into the lines to draw, as a list of strings: all of its characters, in order, nothing added. With "vertical" writing one entry is one whole COLUMN, not one letter: the renderer stacks the characters of an entry top to bottom by itself. So a word that stands in one column is ONE entry (a three-letter word "ABC" is ["ABC"]; ["A", "B", "C"] would be three columns of one letter each, side by side). Several columns are several entries in reading order: the first entry is the column that is read first and is drawn on the right, each further entry to the left of the one before."""

WRITING_FLAT = """- `writing`: "horizontal" ({LANG} is lettered horizontally only).
- `lines`: the translation split into the lines to draw, as a list of strings: all of its characters, in order, nothing added."""

REVIEW = """You are the letterer of a translated comic page, checking your own work.

The attached picture has two panels of the same part of the page, each {W} x {H} pixels with its own pixel rulers. The panel labelled ORIGINAL shows the page as the artist lettered it; four magenta corner marks show which lettering is meant. The panel labelled YOUR LETTERING shows the translation as a renderer drew it from your last description onto the erased page (the corner marks are at the same place). Marks, rulers and labels are our aids, not part of the artwork.

Piece data (pixels of one panel, origin at its top left):
PIECE {PIECE}

- `box` = [x1, y1, x2, y2]: where the ORIGINAL lettering sits. It is a guide, not a limit: you decide how large and how wide the translation must be to look right on this surface. Keep it on the surface it belongs to, off faces and other lettering, and inside the picture: what leaves the picture is cut off.
- `translation`: the text to letter, in {LANG}.

{FACTS}

Your last answer:
{ANSWER}

What our checks found in it:
{FINDINGS}

Now compare the two panels yourself. Is the whole translation there, uncut and readable? Are the letters about as large as the original's, in the same place, turned the same way, in the same colour, weight and kind of face? Does it sit on its surface without covering other artwork? Does it look as if the artist had lettered it?

If everything is right, answer with the same JSON object again. If something is off, answer with the corrected, complete JSON object.

{RULES}"""

RETRY = "Your answer could not be used: {WHY}. Answer again with the complete JSON object only, no explanation, no code fence."

# A SHORT review ([art_plan] short_review; ⚡ measured on real pages; on by default): the review is answered
# as the fields that change only ({} = nothing changes) and laid over the last answer (Piece.laid_over), so a review
# that changes one field or none is not written out as the whole object again. Only the three sentences below differ
# from the plain review; the picture, the facts, the findings and the fields' rules are the same.
REVIEW_ASK = ("If everything is right, answer with the same JSON object again. If something is off, answer with the "
              "corrected, complete JSON object.")
REVIEW_ASK_SHORT = ("If everything is right, answer with an empty JSON object: {{}}. If something is off, answer with "
                    "a JSON object that holds ONLY the fields you change, each with its complete new value; every "
                    "field you leave out stays exactly as in your last answer. If you change `lines`, "
                    "`letter_height_px`, `center` or `quad`, put `plan` first, with the new numbers.")
RULES_HEAD = "Answer with one JSON object with these fields (all lengths and points in pixels of the picture):"
RULES_HEAD_SHORT = "The fields of your last answer (all lengths and points in pixels of the picture):"
RETRY_SHORT = ("Your answer could not be used: {WHY}. Answer again with a JSON object of the fields you change only, "
               "each with its complete new value; no explanation, no code fence.")
assert REVIEW_ASK in REVIEW and RULES.startswith(RULES_HEAD)
REVIEW_SHORT = REVIEW.replace(REVIEW_ASK, REVIEW_ASK_SHORT)


# ---------------------------------------------------------------- small helpers
def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _font(size):
    try:
        return ImageFont.load_default(size)
    except TypeError:   # an old Pillow: the fixed bitmap face
        return ImageFont.load_default()


def _url(img):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _js(v):
    return json.dumps(v, ensure_ascii=False)


def norm_text(s, fold_marks=False):
    """Text as a reader compares it: letters and digits only, width and case folded (and, for Latin / Cyrillic targets,
    accents dropped: the line readers drop them often)."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    if fold_marks:
        s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return "".join(ch for ch in s if ch.isalnum())


def similarity(a, b, fold_marks=False):
    """1 - (edit distance / the longer length) after norm_text: 1.0 = the same letters."""
    a, b = norm_text(a, fold_marks), norm_text(b, fold_marks)
    if not a and not b:
        return 1.0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return round(1.0 - prev[-1] / float(max(len(a), len(b))), 4)


def extract_json(answer):
    """The last JSON object of a model's answer (code fences, prose and <think> blocks round it are ignored)
    -> (dict or None, why). The experiments' spec.extract_json."""
    import re
    if not isinstance(answer, str) or not answer.strip():
        return None, "the answer is empty"
    if len(answer) > MAX_ANSWER:
        return None, "the answer has %d characters (limit %d)" % (len(answer), MAX_ANSWER)
    t = re.sub(r"<think\b[^>]*>.*?</think\s*>", "", answer, flags=re.S | re.I)
    if re.search(r"</think\s*>", t, re.I):
        t = re.split(r"</think\s*>", t, flags=re.I)[-1]
    found, depth, start, in_str, esc = [], 0, -1, False, False
    for i, ch in enumerate(t):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"' and depth > 0:
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                found.append(t[start:i + 1])
    for cand in reversed(found):
        for text in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):      # a trailing comma is mended
            try:
                obj = json.loads(text)
            except ValueError:
                continue
            if isinstance(obj, dict):
                return obj, ""
    return None, "no JSON object in the answer" if not found else "the JSON in the answer cannot be read"


def balanced(words, n, joiner):
    """`words` in n runs of about equal length (greedy on the running length; the harness's spec._break)."""
    total = sum(len(w) for w in words) + len(joiner) * (len(words) - 1)
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        left_runs = n - len(out) - 1
        left_words = len(words) - i - 1
        if left_runs > 0 and left_words >= left_runs and (
                len(joiner.join(cur)) >= total / float(n) - 0.5 * len(w) or left_words == left_runs):
            out.append(joiner.join(cur))
            cur = []
    if cur:
        out.append(joiner.join(cur))
    return out


# ---------------------------------------------------------------- the frame and the picture
def frame(box, page_w, page_h):
    """letter_spec.frame_for's crop (the same pads), enlarged to about LONG_SIDE px (the scaffold's picture size)."""
    f = L.frame_for(box, page_w, page_h)
    cx1, cy1 = f["crop"][0], f["crop"][1]
    w, h = f["crop_size"]
    s = max(1, min(4, int(round(LONG_SIDE / float(max(1, w, h))))))
    x1, y1, x2, y2 = [float(v) for v in box]
    return {"crop": list(f["crop"]), "scale": s, "size": [w * s, h * s], "crop_size": [w, h],
            "box": [round((x1 - cx1) * s, 1), round((y1 - cy1) * s, 1), round((x2 - cx1) * s, 1), round((y2 - cy1) * s, 1)]}


def rulers(img, step=100):
    """Pixel rulers on a copy of `img`: a dark band on the top and left edge, a tick every 50 px, a number every 100."""
    img = img.convert("RGB").copy()
    W, H = img.size
    band_t, band_l = 15, 30
    over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    d.rectangle([0, 0, W, band_t], fill=(0, 0, 0, 170))
    d.rectangle([0, 0, band_l, H], fill=(0, 0, 0, 170))
    font = _font(11)
    for x in range(50, W, 50):
        big = x % step == 0
        d.line([x, 0, x, band_t if big else 6], fill=(255, 255, 255, 255), width=1)
        if big and x + 4 < W - 20:
            d.text((x + 3, 1), str(x), font=font, fill=(255, 255, 255, 255))
    for y in range(50, H, 50):
        big = y % step == 0
        d.line([0, y, band_l if big else 6, y], fill=(255, 255, 255, 255), width=1)
        if big and y + 2 < H - 12:
            d.text((2, y + 1), str(y), font=font, fill=(255, 255, 255, 255))
    img.paste(over, (0, 0), over)
    return img


def marked(img, box):
    """The rulers and four corner marks 3 px outside `box` (picture px): they show WHICH lettering is meant."""
    img = rulers(img)
    d = ImageDraw.Draw(img)
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    x1, y1, x2, y2 = x1 - 3, y1 - 3, x2 + 3, y2 + 3
    arm = int(max(8, min(28, 0.2 * min(x2 - x1, y2 - y1))))
    for cx, cy, sx, sy in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x2, y2, -1, -1), (x1, y2, 1, -1)):
        d.line([cx, cy, cx + sx * arm, cy], fill=MARK, width=2)
        d.line([cx, cy, cx, cy + sy * arm], fill=MARK, width=2)
    return img


class Page:
    """One page's pictures and masks, read once for all its pieces."""

    def __init__(self, job, page):
        from .agent_letters import shipped_view
        self.name = page
        self.lay = read_json(_join(job, "layout", page + ".json")) or {}
        self.W, self.H = int(self.lay["w"]), int(self.lay["h"])
        self.src = np.array(load_rgb(src_path(job, page)))
        self.clean = np.array(load_rgb(_join(job, "clean", page + ".png")))
        self.tlab = np.array(Image.open(_join(job, "masks", page + "_text.png"))).astype(np.int32)
        try:
            self.blab = np.array(Image.open(_join(job, "masks", page + "_bubbles.png")))
        except OSError:
            self.blab = np.zeros((self.H, self.W), np.uint8)
        self.bmap = {b["id"]: b for b in self.lay.get("blocks") or []}
        self.units = {u["id"]: u for u in self.lay.get("units") or []}
        self.shipped = shipped_view()
        self.caps = bool(job_options(job).get("caps"))   # the project letters in capitals: a plan is too (5c)


def _join(*parts):
    return os.path.join(*parts)


class Piece:
    """One line being planned: its frame, picture, facts, and the conversation of its current round."""

    def __init__(self, pg, u, text, dst, short=False):
        from .agent_letters import _facts_of, _src_vertical
        self.pg, self.u, self.text, self.dst = pg, u, text, dst
        self.short, self.last = bool(short), None   # a short review (REVIEW_ASK_SHORT); the last usable answer's object
        self.f = frame(u["bbox"], pg.W, pg.H)
        self.s = float(self.f["scale"])
        cx1, cy1, cx2, cy2 = self.f["crop"]
        self.src_c = Image.fromarray(pg.src[cy1:cy2, cx1:cx2])
        self.clean_c = pg.clean[cy1:cy2, cx1:cx2].copy()
        size = tuple(self.f["size"])
        self.picture = marked(self.src_c.resize(size, Image.LANCZOS), self.f["box"])
        self.vertical = _src_vertical(u, pg.bmap)
        self.facts = _facts_of(u, pg.bmap, pg.src, pg.clean, pg.tlab)     # as the letterer's report measures them
        self.stacked = bool(self.facts.get("src_stacked"))
        T = langs.target(dst)
        self.can_vertical = "auto" in T.directions or "vertical" in T.directions
        self.col = L.lang_col(dst)[0]       # None: a target the app does not letter (no reader: the read-back is skipped)
        self.lang_name = TARGET_NAME.get(dst) or langs.NAMES.get(dst, dst)
        self.caps = bool(getattr(pg, "caps", False))   # forced capitals: the guide measures them, check() sets case upper
        self.msgs, self.answer = None, ""
        self.stood = None                   # (contrast.stood of the original letters,), measured when first needed
        self.others = self._others()
        self.n_src = len("".join(str(u.get("src") or "").split()))   # the original's characters (the box floors)
        self.n_tr = len("".join(str(text or "").split()))              # the translation's

    def _others(self):
        """Page px boxes of the page's other lines (their lettering, kept or new, must not be covered)."""
        out = []
        for uid, v in self.pg.units.items():
            if uid != self.u["id"] and v.get("bbox"):
                out.append([int(round(c)) for c in v["bbox"]])
        return out

    # ------------------------------------------------------------ the prompt
    def piece_json(self):
        return _js({"picture_size": self.f["size"], "box": self.f["box"], "translation": self.text,
                    "target_language": self.lang_name})

    def rules(self, short=False):
        faces = "\n".join("  - `%s`: %s" % (r[0], r[-1]) for r in L.face_table(shipped_only=self.pg.shipped))
        writing = WRITING_BOTH if self.can_vertical else WRITING_FLAT.replace("{LANG}", self.lang_name)
        align_v = " (for vertical writing: left = top, right = bottom)" if self.can_vertical else ""
        out = RULES.format(FACES=faces, WRITING=writing, ALIGN_V=align_v)
        if short:                              # (a short review: the fields are named, not asked for as a whole)
            out = RULES_HEAD_SHORT + out[len(RULES_HEAD):]
        return out.replace(CASE_RULE, CASE_CAPS) if self.caps else out

    def first_messages(self):
        t = PROMPT.format(W=self.f["size"][0], H=self.f["size"][1], PIECE=self.piece_json(), LANG=self.lang_name,
                          FACTS=self.facts_text(), RULES=self.rules())
        return [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": _url(self.picture)}},
                                             {"type": "text", "text": t}]}]

    def src_px(self):
        """The original's letter size in picture px, or None."""
        v = _num(self.facts.get("src_px"))
        return v * self.s if v else None

    def box_floor(self, n):
        """The smallest letter size (picture px) at which `n` characters still cover BOX_FILL of the piece's box: from
        the box and a character count alone, never the measured size. None without characters, and for a turned line
        (more than BOX_FLOOR_TURN degrees: its level box is larger than its text, so the floor would be too high)."""
        if not n or not self.n_src:
            return None
        a = _num(self.facts.get("src_angle"))
        if a is not None and BOX_FLOOR_TURN < abs(a) < 90 - BOX_FLOOR_TURN:
            return None
        x1, y1, x2, y2 = self.f["box"]
        area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        return round(math.sqrt(BOX_FILL * area / n), 1) if area > 0 else None

    def floors(self):
        """-> (the original's floor: its measured size under it is wrong; the plan's floor: the longer of the original
        and the translation, so a longer translation may be drawn smaller), picture px or None."""
        return self.box_floor(self.n_src), self.box_floor(max(self.n_src, self.n_tr))

    def facts_text(self):
        W, H = self.f["size"]
        x1, y1, x2, y2 = self.f["box"]
        bw, bh = x2 - x1, y2 - y1
        o, px = self.facts, self.src_px()
        rows = ["What our tool measured (approximate: trust your eyes where they disagree):"]
        bits = []
        if self.vertical:
            bits.append("it is stacked top to bottom (vertical writing)")
        if px:
            bits.append("one full-size character is about %d px wide and high" % round(px) if self.vertical
                        else "its letters are about %d px high" % round(px))
        if o.get("src_fill"):
            bits.append("their colour is about %s" % o["src_fill"])
        if o.get("src_outline"):
            w = _num(o.get("src_outline_px"))
            bits.append("they have an outline of about %s%s" % (o["src_outline"], ", about %d px wide" % max(1, round(w * self.s))
                                                                if w else ""))
        a = _num(o.get("src_angle"))
        if a is not None and not self.vertical and abs(a) <= 60:
            a = round(a)
            bits.append("the line is level" if abs(a) < 2 else
                        "the line is turned by about %d degrees (%s)" % (a, "clockwise: it runs down to the right" if a > 0
                                                                         else "anticlockwise: it rises to the right"))
        if bits:
            rows.append("- the original lettering: " + "; ".join(bits) + ".")
        rows.append("- `box` is %d px wide and %d px high, its centre is at (%d, %d); the picture is %d x %d."
                    % (round(bw), round(bh), round((x1 + x2) / 2), round((y1 + y2) / 2), W, H))
        lay = self.layouts()
        if lay:
            rows.append("How much room your text takes (measured with the `%s` face; other faces differ by up to about 20 %%):"
                        % GUIDE_FACE)
            for lines, stacked, per in lay:
                cols = len(lines)
                shown = '`"writing": "%s", "lines": %s`' % ("vertical" if stacked else "horizontal", _js(lines))
                if stacked:
                    first = "" if cols == 1 else ": the first entry is the right column"
                    row = "- stacked top to bottom in %d column%s (%s%s): about %.1f x letter height high → as high as " \
                          "`box` at letter height %d" % (cols, "" if cols == 1 else "s", shown, first, per, round(bh / per))
                    if px:
                        row += "; at the original's letter size it is about %d px high" % round(per * px)
                else:
                    row = "- on %d line%s (%s): about %.1f x letter height wide → as wide as `box` at letter height %d" % (
                        cols, "" if cols == 1 else "s", shown, per, round(bw / per))
                    if px:
                        row += "; at the original's letter size it is about %d px wide" % round(per * px)
                rows.append(row + ".")
        return "\n".join(rows)

    def _flat_size(self, lines, writing):
        probe = {"face": GUIDE_FACE, "weight": 3, "italic": False, "letter_height_px": GUIDE_PX, "lines": lines,
                 "writing": writing, "center": [4.0, 4.0], "angle_deg": 0.0, "quad": None, "bend": 0.0, "align": "center",
                 "fill": "#000000", "outline": None, "shadow": None, "tracking": 0.0}
        try:
            _layer, log = L.render_spec(probe, (8, 8), lang=self.dst, shipped_only=self.pg.shipped)
        except Exception:
            return None
        ts = log.get("text_size_px")
        return (float(ts[0]), float(ts[1])) if ts else None

    def layouts(self):
        """[(lines, stacked?, room per unit of letter height)]: the translation on 1 / 2 / 3 lines (and stacked in 1 / 2
        / 3 columns where the original is stacked and the target may be), measured by the app's own renderer."""
        text = self.text.strip().upper() if self.caps else self.text.strip()
        out = []
        if self.vertical and self.can_vertical:
            letters = cjk_break.pieces(text)
            for n in (1, 2, 3):
                if n > 1 and len(letters) < 2 * n:
                    break
                cols = [c.strip() for c in balanced(letters, n, "")]
                sz = self._flat_size(cols, "vertical")
                if sz:
                    out.append((cols, True, sz[1] / GUIDE_PX))
        words = letter_h.held(text, self.dst)             # (no row begins with a mark: the model takes these rows over)
        joiner = " "
        if len(words) == 1 and len(text) >= 8 and L.script_of(text) not in ("latin", "cyrillic", "greek"):
            words, joiner = cjk_break.pieces(text), ""    # Korean / Japanese / Chinese may break anywhere but before such a mark
        last = 0.0
        for n in (1, 2, 3):
            if n > len(words):
                break
            lines = balanced(words, n, joiner)
            if len(lines) != n:
                continue
            sz = self._flat_size(lines, "horizontal")
            if not sz:
                continue
            w = sz[0] / GUIDE_PX
            if n > 1 and w > 0.88 * last:
                break                                     # one more line would not make it narrower
            last = w
            out.append((lines, False, w))
        return out

    # ------------------------------------------------------------ an answer -> page px
    def to_page(self, obj):
        """The model's object in picture px -> the spec fields in page px (fields line_looks does not know are left out)."""
        s, ox, oy = self.s, float(self.f["crop"][0]), float(self.f["crop"][1])
        out = {k: v for k, v in obj.items() if k in line_looks.SPEC_KEYS or k in line_looks.SPEC_DROPPED}
        if isinstance(out.get("lines"), list) and all(isinstance(x, str) for x in out["lines"]):
            out["lines"] = letter_h.rows_kept(out["lines"], self.text, self.dst)

        def pt(p):
            if isinstance(p, (list, tuple)) and len(p) == 2 and _num(p[0]) is not None and _num(p[1]) is not None:
                return [round(ox + _num(p[0]) / s, 2), round(oy + _num(p[1]) / s, 2)]
            return p
        if "center" in out and out["center"] is not None:
            out["center"] = pt(out["center"])
        if isinstance(out.get("quad"), list):
            out["quad"] = [pt(p) for p in out["quad"]]
        if _num(out.get("letter_height_px")) is not None:
            out["letter_height_px"] = round(_num(out["letter_height_px"]) / s, 2)
        if isinstance(out.get("outline"), dict):
            o = dict(out["outline"])
            if _num(o.get("width_px")) is not None:
                o["width_px"] = round(_num(o["width_px"]) / s, 2)
            out["outline"] = o
        if isinstance(out.get("shadow"), dict):
            o = dict(out["shadow"])
            for k in ("dx", "dy"):
                if _num(o.get(k)) is not None:
                    o[k] = round(_num(o[k]) / s, 2)
            out["shadow"] = o
        return out

    # ------------------------------------------------------------ check one answer
    def laid_over(self, part):
        """A short review's answer (the fields that change; {} = nothing) laid over the last usable answer's object. A
        changed answer without a new `plan` loses the old sentence: it no longer describes the numbers."""
        out = dict(self.last)
        out.update(part)
        if part and "plan" not in part:
            out.pop("plan", None)
        return out

    def clearer(self, spec, layer, at):
        """A drawn answer that stands out from the erased page clearly less than the original letters did from their own paper (contrast.py;
        a pale original stays pale) -> the spec fields to change (page px); {} = it stays as it is."""
        from .typeset import CONTRAST
        now = contrast.stands(spec, layer, at, self.pg.clean)
        if now >= contrast.least(CONTRAST, CONTRAST):
            return {}
        if self.stood is None:
            self.stood = (contrast.stood(self.pg.src, np.isin(self.pg.tlab, self.u["blocks"])),)
        orig = self.stood[0]
        need = contrast.least(orig[0], CONTRAST) if orig else 0.0
        return contrast.clearer(spec, orig, need) if now < need else {}

    def check(self, answer, attempt=1):
        """-> {"usable": False, "why", "retry"?: messages (first attempt only)} or {"usable": True, "spec" (page px, as
        stored), "clamps", "check", "findings", "good", "accept", "top", "score", "review": the next round's messages}.
        In a short review (self.short, after a first usable answer) the answer is the changed fields only."""
        obj, why = extract_json(answer)
        part = self.short and self.last is not None
        if obj is not None and part:
            obj = self.laid_over(obj)
        said = obj                             # the whole answer as the model's own object (picture px)
        spec = clamps = None
        if obj is not None and self.caps:
            obj = dict(obj, case="upper")      # the project letters in capitals (line_looks.check_spec applies it)
        if obj is not None:
            try:
                spec, clamps = line_looks.check_spec(self.to_page(obj), self.pg.W, self.pg.H, self.dst, self.text)
            except line_looks.Refused as e:
                why = str(e)
        drawn = None
        if spec is not None:
            try:
                drawn = line_looks.draw({"v": 1, "by": "model", "for": "", "t": 0, "spec": spec}, self.pg.W, self.pg.H,
                                        self.dst, shipped_only=self.pg.shipped)
            except Exception as e:
                why = "the renderer could not draw it (%s)" % e.__class__.__name__
            if drawn is not None and drawn[0] is None:
                why, drawn = "nothing of it lies on the picture", None
        if drawn is None:
            out = {"usable": False, "why": why or "it could not be read"}
            if attempt == 1:
                ask = (RETRY_SHORT if part else RETRY).format(WHY=out["why"].rstrip("."))
                out["retry"] = list(self.msgs) + [{"role": "assistant", "content": (answer or "")[:ANSWER_MAX]},
                                                  {"role": "user", "content": ask}]
                self.msgs = out["retry"]
            return out
        more = {}
        try:
            more = self.clearer(spec, drawn[0], drawn[1])
            if more:
                spec2, clamps2 = line_looks.check_spec(dict(self.to_page(obj), **more), self.pg.W, self.pg.H, self.dst, self.text)
                drawn2 = line_looks.draw({"v": 1, "by": "model", "for": "", "t": 0, "spec": spec2}, self.pg.W, self.pg.H, self.dst,
                                         shipped_only=self.pg.shipped)
                edge = dict(more["outline"], width_px=round(more["outline"]["width_px"] * self.s, 2))   # (picture px, as the model says it)
                if drawn2[0] is None:
                    more = {}
                else:
                    spec, clamps, drawn, said = spec2, clamps2, drawn2, dict(said, **dict(more, outline=edge))
        except Exception:   # noqa: BLE001 - the answer as it is, as before this check
            more = {}
        layer, at, log = drawn
        comp, chk = self.measure(spec, layer, at, log)
        if more:
            chk["clearer"] = more
        finds = self.findings(spec, clamps, log, chk)
        self.answer = _js(said) if part or more else answer   # (the next review repeats the whole answer, never a part)
        self.last = said
        review = self.review_messages(comp, finds)
        self.msgs = review
        return {"usable": True, "spec": spec, "clamps": clamps, "check": chk, "findings": finds, "good": good(chk),
                "accept": accept(chk), "top": top(chk), "score": list(score(chk)), "review": review}

    def measure(self, spec, layer, at, log):
        """The drawn answer as numbers -> (the lettered frame as an H x W x 3 array at page scale, the check)."""
        cx1, cy1, cx2, cy2 = self.f["crop"]
        w, h = self.f["crop_size"]
        s = self.s
        x0, y0 = int(at[0]), int(at[1])
        la = np.asarray(layer.convert("RGBA")).astype(np.float32)
        lh, lw = la.shape[:2]
        ink = la[..., 3] > INK
        total = int(ink.sum())
        ix0, iy0, ix1, iy1 = max(x0, cx1), max(y0, cy1), min(x0 + lw, cx2), min(y0 + lh, cy2)
        comp = self.clean_c.astype(np.float32).copy()
        inside = 0
        inkf = np.zeros((h, w), bool)                        # the lettering's ink on the frame
        if ix1 > ix0 and iy1 > iy0:
            part = la[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0]
            inside = int((part[..., 3] > INK).sum())
            inkf[iy0 - cy1:iy1 - cy1, ix0 - cx1:ix1 - cx1] = part[..., 3] > INK
            a = part[..., 3:4] / 255.0
            dst = comp[iy0 - cy1:iy1 - cy1, ix0 - cx1:ix1 - cx1]
            comp[iy0 - cy1:iy1 - cy1, ix0 - cx1:ix1 - cx1] = dst * (1 - a) + part[..., :3] * a
        comp = np.clip(comp.round(), 0, 255).astype(np.uint8)
        lost = max(1.0 - inside / float(total) if total else 0.0, float(log.get("lost_share") or 0.0))
        sides, ib = [], None
        if total:
            ys, xs = np.nonzero(ink)
            ib = (x0 + int(xs.min()), y0 + int(ys.min()), x0 + int(xs.max()) + 1, y0 + int(ys.max()) + 1)   # page px
            for side, hit in (("left", x0 + xs.min() < cx1), ("top", y0 + ys.min() < cy1),
                              ("right", x0 + xs.max() >= cx2), ("bottom", y0 + ys.max() >= cy2)):
                if hit:
                    sides.append(side)
        if float(log.get("lost_share") or 0.0) > 0:   # lost beyond the page (the drawn layer ends at the page's side)
            sides += [s for s in log.get("lost_sides") or [] if s in SIDES and s not in sides]
        seen = np.abs(comp.astype(np.int32) - self.clean_c.astype(np.int32)).max(axis=2) > 40
        reach = None
        if total:
            ys, xs = np.nonzero(la[..., 3] > 96) if (la[..., 3] > 96).any() else np.nonzero(ink)
            reach = [int(round((x0 + xs.min() - cx1) * s)), int(round((y0 + ys.min() - cy1) * s)),
                     int(round((x0 + xs.max() + 1 - cx1) * s)), int(round((y0 + ys.max() + 1 - cy1) * s))]
        vertical = spec.get("writing") == "vertical"
        size = line_looks.drawn_size(layer, spec, log, vertical, self.stacked and vertical)
        chk = {"edge": (sides or ["outer"]) if lost > LOST_BAD else [], "lost_share": round(lost, 4),
               "near": self.near_edges(ib, size, log) if ib else {},
               "visible": int(seen.sum()) >= 12, "bbox": reach,
               "letter_height_px": int(round(size * s)) if size else None, "height_ratio": None, "ocr": None,
               "shrunk": log.get("shrunk"), "balloon": 0.0, "letters": 0.0, "art": 0.0,
               "surface": self.off_surface(inkf)}
        n_seen = int(seen.sum())
        if n_seen >= 20:   # on the drawn art around the original's spot (a chart, a figure next to a caption …)
            from . import typeset as ts
            own = np.zeros(seen.shape, bool)
            bx0, by0, bx1, by1 = [int(v) for v in self.u["bbox"]]
            own[max(0, by0 - cy1):max(0, by1 - cy1), max(0, bx0 - cx1):max(0, bx1 - cx1)] = True
            art = ts.art_near(self.clean_c, own, 0)
            chk["art"] = round(float((seen & art).sum()) / n_seen, 4)
        src = self.src_px()
        if src and chk["letter_height_px"]:
            chk["height_ratio"] = round(chk["letter_height_px"] / src, 2)
        # the box floors (never used under them, whatever the measure says): the measured original's, and the plan's
        chk["src_px"] = round(src, 1) if src else None
        chk["src_floor_px"], chk["box_floor_px"] = self.floors()
        if total:   # on a balloon / on another line's lettering (page masks under the layer's own rectangle)
            py0, py1 = max(0, y0), min(self.pg.H, y0 + lh)
            px0, px1 = max(0, x0), min(self.pg.W, x0 + lw)
            sub = ink[py0 - y0:py1 - y0, px0 - x0:px1 - x0]
            chk["balloon"] = round(float((sub & (self.pg.blab[py0:py1, px0:px1] > 0)).sum()) / total, 4)
            other = np.zeros(sub.shape, bool)
            for bx0, by0, bx1, by1 in self.others:
                ax0, ay0, ax1, ay1 = max(bx0, px0), max(by0, py0), min(bx1, px1), min(by1, py1)
                if ax1 > ax0 and ay1 > ay0:
                    other[ay0 - py0:ay1 - py0, ax0 - px0:ax1 - px0] = True
            chk["letters"] = round(float((sub & other).sum()) / total, 4)
        if chk["visible"] and reach:
            res = self.read_back(comp, reach, spec)
            if res is not None:
                chk["ocr"], chk["ocr_view"] = res
        return comp, chk

    def edge_room(self):
        """Where a plan's letters must end: the picture's frame on the page, narrowed on each side to the panel holding
        the line (typeset.page_panels: the person's panels, else the detector's; the smallest one that holds the box's
        centre, as this app's own letterer takes it) where the original lettering lies inside that panel (a sound
        effect drawn across a panel's border may cross it again). -> (the rectangle [x0, y0, x1, y1] in page px, right
        and bottom exclusive, {side: "picture" | "panel"}, {side: the original's own room to it, px >= 0})."""
        from .typeset import page_panels
        cx1, cy1, cx2, cy2 = self.f["crop"]
        lim, what = [float(cx1), float(cy1), float(cx2), float(cy2)], dict.fromkeys(SIDES, "picture")
        bx0, by0, bx1, by1 = [float(v) for v in self.u["bbox"]]
        mx, my = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        holds = []
        for p in page_panels(self.pg.lay or {}):
            try:
                q = [float(v) for v in p[:4]]
            except (TypeError, ValueError, KeyError):
                continue
            if len(q) == 4 and q[0] <= mx <= q[2] and q[1] <= my <= q[3]:   # (a NaN holds nothing; an infinite side
                # is never tighter than the picture's)
                holds.append(q)
        if holds:
            q = min(holds, key=lambda q: (q[2] - q[0]) * (q[3] - q[1]))
            for i, side, inside in ((0, "left", q[0] <= bx0), (1, "top", q[1] <= by0), (2, "right", bx1 <= q[2]),
                                    (3, "bottom", by1 <= q[3])):
                if inside and (q[i] > lim[i] if i < 2 else q[i] < lim[i]):
                    lim[i], what[side] = q[i], "panel"
        own = {"left": bx0 - lim[0], "top": by0 - lim[1], "right": lim[2] - bx1, "bottom": lim[3] - by1}
        return lim, what, {k: max(0.0, float(math.floor(v))) for k, v in own.items()}   # (whole px)

    def near_edges(self, ib, size, log):
        """The sides where the drawn letters (their ink box `ib`, page px, right / bottom exclusive) keep less room than
        their margin: max(EDGE_MIN, EDGE_SHARE x the letter size drawn), capped at the original lettering's own room on
        that side (edge_room). Ink the renderer lost beyond the page (its log's lost_share / lost_sides: the drawn layer
        ends at the page's side) always counts. -> {side: room in page px, < 0 = beyond}; empty = every side keeps it."""
        lim, _what, own = self.edge_room()
        m = max(float(EDGE_MIN), EDGE_SHARE * float(size or 0.0))
        room = {"left": ib[0] - lim[0], "top": ib[1] - lim[1], "right": lim[2] - ib[2], "bottom": lim[3] - ib[3]}
        out = {s: int(math.floor(r)) for s, r in room.items() if r < min(m, own[s])}
        if float(log.get("lost_share") or 0.0) > 0:
            for s in log.get("lost_sides") or []:
                if s in room:
                    out[s] = min(out.get(s, -1), -1)
        return out

    def off_surface(self, inkf):
        """The share of the lettering's ink (frame px) that lies outside the original's box (+ MARGIN) on a ground of
        another colour than the original's: the erased page under the original's letters (the page's text mask in its
        box, + a 2 px ring) gives the colour range (5 - 95 % per channel, + SURFACE_TOL); a ground outside it is another
        surface (a banner's photo, the jacket round a badge). Ink inside the box always counts as on the surface (what
        the erase left there is the original's own ground), and a many-coloured ground has a wide range, so a sound
        word over busy art is not called off its surface."""
        total = int(inkf.sum())
        if total < 20:
            return 0.0
        cx1, cy1 = self.f["crop"][0], self.f["crop"][1]
        h, w = inkf.shape
        bx0, by0, bx1, by1 = [int(round(v)) for v in self.u["bbox"]]
        own = np.zeros((h, w), bool)
        own[max(0, by0 - cy1 - MARGIN):max(0, by1 - cy1 + MARGIN), max(0, bx0 - cx1 - MARGIN):max(0, bx1 - cx1 + MARGIN)] = True
        box = np.zeros((h, w), bool)
        box[max(0, by0 - cy1):max(0, by1 - cy1), max(0, bx0 - cx1):max(0, bx1 - cx1)] = True
        ref = box & (self.pg.tlab[cy1:cy1 + h, cx1:cx1 + w] > 0)
        if int(ref.sum()) >= SURFACE_REF_MIN:
            from PIL import ImageFilter
            ring = Image.fromarray(ref.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(5))
            ref = (np.asarray(ring) > 0) & box
        else:
            ref = box
        if int(ref.sum()) < SURFACE_REF_MIN:
            return 0.0
        ground = self.clean_c.astype(np.int32)
        g = ground[ref]
        lo = np.percentile(g, 5, axis=0) - SURFACE_TOL
        hi = np.percentile(g, 95, axis=0) + SURFACE_TOL
        other = ((ground < lo) | (ground > hi)).any(axis=2)
        return round(float((inkf & ~own & other).sum()) / total, 4)

    # ------------------------------------------------------------ the read-back
    def read_back(self, comp, reach, spec):
        """-> (match 0..1, the view that read best) or None (no line reader for this language here)."""
        reader = _reader(self.col)
        if reader is None:
            return None
        s = self.s
        bx = [v / s for v in self.f["box"]]
        rx = [v / s for v in reach]
        x1, y1 = max(0, int(min(bx[0], rx[0])) - MARGIN), max(0, int(min(bx[1], rx[1])) - MARGIN)
        x2 = min(comp.shape[1], int(round(max(bx[2], rx[2]))) + MARGIN)
        y2 = min(comp.shape[0], int(round(max(bx[3], rx[3]))) + MARGIN)
        if x2 - x1 < 4 or y2 - y1 < 4:
            return 0.0, "too small"
        crop = Image.fromarray(comp[y1:y2, x1:x2])
        clean = Image.fromarray(self.clean_c[y1:y2, x1:x2])
        up = max(1, min(READ_UP, int(math.ceil(READ_SHORT / float(max(1, min(crop.size)))))))
        if up > 1:
            size = (crop.size[0] * up, crop.size[1] * up)
            crop, clean = crop.resize(size, Image.LANCZOS), clean.resize(size, Image.LANCZOS)
        angles = [a for a in (_num(spec.get("angle_deg")), _num(self.facts.get("src_angle"))) if a is not None]
        views = _views("", crop, clean, angles)
        alone = ink_alone(crop, clean)
        if alone is not None:                         # page as drawn, then the lettering alone, then the rest
            views = views[:1] + _views(", lettering alone", alone[0], alone[1], angles) + views[1:]
        fold = self.col in ("lat", "cyr")
        best = (0.0, views[0][0])
        for name, pic, blocks in views:
            try:
                text = reader.read([pic], blocks=blocks)[0]
            except Exception:                         # one unreadable picture must not stop the check
                text = ""
            m = similarity(text, self.text, fold)
            if m > best[0]:
                best = (m, name)
            if best[0] >= 0.999:
                break
        return best

    # ------------------------------------------------------------ findings and the review
    def findings(self, spec, clamps, log, chk):
        """The checks as plain sentences for the model's review of its own answer (picture px)."""
        x1, y1, x2, y2 = [int(round(v)) for v in self.f["box"]]
        out = []
        if chk.get("ocr") is not None:
            pc = int(round(100 * chk["ocr"]))
            if chk["ocr"] >= OCR_OK:
                out.append("Reading: a machine reader read your lettering back as the translation (%d %% of its characters)." % pc)
            else:
                out.append("Reading: a machine reader could read only %d %% of the translation in your lettering. Something is "
                           "missing, cut, overlapping, mirrored, turned the wrong way, too small or too ornate to read." % pc)
        if chk.get("edge"):
            share = chk.get("lost_share")
            how = ("about %d %% of it lies beyond" % max(1, int(round(100 * share)))) if share else "it reaches"
            out.append("Cut: your lettering runs off the picture: %s the %s edge and is lost there. All of it must end inside "
                       "the picture: use more lines or smaller letters, or move it." % (how, " and the ".join(chk["edge"])))
        near = {k: v for k, v in (chk.get("near") or {}).items() if k not in (chk.get("edge") or [])}
        if near:   # (a side the sentence above names already is not named twice)
            lim, what, own = self.edge_room()
            s, cx1, cy1 = self.s, self.f["crop"][0], self.f["crop"][1]
            m = max(EDGE_MIN * s, EDGE_SHARE * float(chk.get("letter_height_px") or 0))
            bits = []
            for side in SIDES:
                if side not in near:
                    continue
                at = ("x %d" % round((lim[SIDES.index(side)] - cx1) * s)) if side in ("left", "right") else \
                    ("y %d" % round((lim[SIDES.index(side)] - cy1) * s))
                where = ("the picture's %s edge" % side) if what[side] == "picture" else \
                    ("the %s border of the panel it stands in (%s)" % (side, at))
                need = int(round(min(m, own[side] * s)))
                bits.append(("it runs beyond %s" % where) if near[side] < 0 else
                            ("it ends %d px from %s, where it must keep at least %d px" % (round(near[side] * s), where, need)))
            out.append("Too near the edge: %s. Every letter must end inside, with that room left: use more lines or "
                       "smaller letters, or move it." % "; ".join(bits))
        if not chk.get("visible"):
            out.append("Not visible: hardly anything can be seen on the surface. The letters may have the surface's colour, be "
                       "far too small, or lie outside the picture.")
        if chk.get("clearer"):
            new = chk["clearer"]
            out.append("Colour: your letters stood out from the surface clearly less than the original's from theirs, so our tool lettered them "
                       "%swith an edge in the colour of the original's paper (%s). Your last answer has it already: keep it."
                       % (("in the original's colour (%s) " % new["fill"]) if new.get("fill") else "", new["outline"]["color"]))
        for key, what in (("balloon", "a speech balloon"), ("letters", "other lettering of the page")):
            if (chk.get(key) or 0) > COVER_BAD:
                out.append("Covers: about %d %% of your lettering lies on %s. Keep it on its own surface: move it, use more "
                           "lines or smaller letters." % (max(1, int(round(100 * chk[key]))), what))
        if (chk.get("art") or 0) > ART_BAD:
            out.append("On the art: about %d %% of your lettering lies on drawn art beside the surface the original "
                       "lettering stood on (lines, shapes, figures around `box`). Keep it on that surface: fewer or shorter "
                       "lines, smaller letters, or move it." % max(1, int(round(100 * chk["art"]))))
        if (chk.get("surface") or 0) > SURFACE_BAD:
            out.append("Off its surface: about %d %% of your lettering lies outside `box` on a ground of another colour than "
                       "the surface the original lettering stood on (beyond the edge of a banner, sign, badge or screen). Keep "
                       "all of it on that surface: fewer or shorter lines, smaller letters, or move it."
                       % max(1, int(round(100 * chk["surface"]))))
        bb = chk.get("bbox")
        if bb:
            out.append("Reach: your lettering covers x %d to %d and y %d to %d (%d px wide, %d px high); `box` is x %d to %d, "
                       "y %d to %d (%d px wide, %d px high)." % (bb[0], bb[2], bb[1], bb[3], bb[2] - bb[0], bb[3] - bb[1],
                                                               x1, x2, y1, y2, x2 - x1, y2 - y1))
        src = self.src_px()
        if chk.get("letter_height_px") and src:
            r = chk.get("height_ratio") or 1.0
            note = ""
            if r < SIZE_CLEAR[0] or r > SIZE_CLEAR[1]:
                note = (" That is a clear difference. Compare the two panels: which size suits this surface, and what does "
                        "the width guide above say the translation needs at that size?")
            out.append("Size: your letters are about %d px %s; the original's are about %d px (yours: %.2f x).%s" % (
                chk["letter_height_px"], "in size" if self.vertical else "high", round(src), r, note))
        if log.get("placed") == "quad" and (log.get("shrunk") or 1.0) < 0.95 and log.get("text_size_px") \
                and log.get("quad_size_px"):
            s = self.s
            out.append("Fit: at the letter height you asked for, the text is about %d x %d px, but your quad is about %d x %d "
                       "px, so the renderer drew the letters at %d %% of that height. Choose more lines, a smaller letter "
                       "height or a larger quad, or leave `quad` null."
                       % (round(log["text_size_px"][0] * s), round(log["text_size_px"][1] * s),
                          round(log["quad_size_px"][0] * s), round(log["quad_size_px"][1] * s), int(round(100 * log["shrunk"]))))
        if clamps:
            out.append("Values our tool had to correct: " + "; ".join(str(c) for c in clamps[:3]) + ".")
        out.extend(self.columns(spec))
        return out

    def columns(self, spec):
        """Vertical writing: what the renderer drew from `lines` (one entry = one column, the first on the right), and
        the two ways a model gets it wrong: one letter per entry, or the columns not in reading order."""
        lines = [ln for ln in spec.get("lines") or [] if isinstance(ln, str) and ln.strip()]
        if spec.get("writing") != "vertical" or not lines:
            return []
        n = len(lines)
        got = ["".join(ln.split()) for ln in lines]
        want = "".join(self.text.split())
        if n >= 2 and max(len(g) for g in got) == 1:
            return ["Columns: your `lines` has %d entries of one character each (%s). In vertical writing one entry is one "
                    "whole COLUMN, so the renderer drew %d columns of one letter each, side by side from right to left: on "
                    "the page the letters stand in a row and read backwards. For one column of %d letters, stacked top to "
                    "bottom, write \"lines\": [%s]." % (n, ", ".join(_js(ln) for ln in lines), n, n, _js("".join(got)))]
        if n == 1:
            return ["Columns: the renderer drew one column of %d characters, stacked top to bottom." % len(got[0])]
        out = ["Columns: the renderer drew %d columns, each stacked top to bottom, from right to left: %s (the first entry "
               "is the right column)." % (n, ", then ".join(_js(ln) for ln in lines))]
        if "".join(got).casefold() != want.casefold() and n <= 5:
            for order in itertools.permutations(range(n)):
                if "".join(got[i] for i in order).casefold() == want.casefold():
                    out.append("Order: a reader takes the right column first, so your columns read %s first, but the "
                               "translation begins with %s. Give the entries in reading order: \"lines\": [%s]."
                               % (_js(lines[0]), _js(lines[order[0]]), ", ".join(_js(lines[i]) for i in order)))
                    break
        return out

    def review_picture(self, comp):
        W, H = self.f["size"]
        mine = marked(Image.fromarray(comp).resize((W, H), Image.LANCZOS), self.f["box"])
        panels = (("ORIGINAL", self.picture), ("YOUR LETTERING", mine))
        head, gap = 22, 10
        side = H >= 0.9 * W                                # tall pictures side by side, wide ones one above the other
        size = (2 * W + gap, H + head) if side else (W, 2 * (H + head) + gap)
        out = Image.new("RGB", size, (30, 30, 30))
        d = ImageDraw.Draw(out)
        font = _font(15)
        for i, (label, img) in enumerate(panels):
            x, y = (i * (W + gap), 0) if side else (0, i * (H + head + gap))
            d.text((x + 6, y + 2), label, font=font, fill=(255, 255, 255))
            out.paste(img, (x, y + head))
        return out

    def review_messages(self, comp, finds):
        t = (self.answer or "").strip()
        shown = t if len(t) <= REVIEW_ANSWER_MAX else \
            "(not repeated here: it has %d characters. Write it again, much shorter.)" % len(t)
        lines = "\n".join("- " + s for s in (finds or ["Nothing: no check failed."]))
        form = REVIEW_SHORT if self.short else REVIEW
        text = form.format(W=self.f["size"][0], H=self.f["size"][1], PIECE=self.piece_json(), LANG=self.lang_name,
                           FACTS=self.facts_text(), ANSWER=shown, FINDINGS=lines, RULES=self.rules(self.short))
        return [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": _url(self.review_picture(comp))}},
                                             {"type": "text", "text": text}]}]


# ---------------------------------------------------------------- the verdicts (also used by the app's side)
def good(chk):
    """Nothing left that a further review round is needed for."""
    return bool(chk) and not chk.get("edge") and not chk.get("near") and bool(chk.get("visible")) \
        and (chk.get("ocr") is None or chk["ocr"] >= OCR_OK) \
        and (chk.get("shrunk") is None or chk["shrunk"] >= 0.8) \
        and (chk.get("balloon") or 0) <= COVER_BAD and (chk.get("letters") or 0) <= COVER_BAD \
        and (chk.get("art") or 0) <= ART_BAD and (chk.get("surface") or 0) <= SURFACE_BAD


def under_floor(chk):
    """The box floors (BOX_FILL; they do not rest on the measured size): the original's measured size is too small for
    its own box (the measure is wrong, so the size the plan was asked for is too), or the plan's letters are."""
    c = chk or {}
    sp, sf = c.get("src_px"), c.get("src_floor_px")
    lh, fl = c.get("letter_height_px"), c.get("box_floor_px")
    return bool((sp and sf and sp < sf) or (lh and fl and lh < fl))


def accept(chk):
    """May this round's lettering be used? Its checks pass, its letters are not far from the original's size, and
    neither they nor the measured original are tiny for the piece's box (under_floor); else this app letters the line
    (never worse than before)."""
    r = (chk or {}).get("height_ratio")
    return good(chk) and (r is None or SIZE_ACCEPT[0] <= r <= SIZE_ACCEPT[1]) and not under_floor(chk)


def top(chk):
    """The highest rating an answer can get, with every measure taken: usable as it is (accept), read back in full
    by a line reader (a target without a reader has no read-back: never top) and its letters measured inside
    SIZE_CLEAR of the original's. No review of such an answer can be rated higher, so the app's side keeps it without
    one ([art_plan] keep_top; ⚡ measured on real pages)."""
    c = chk or {}
    return accept(c) and c.get("ocr") is not None and c.get("height_ratio") is not None \
        and tuple(score(c)) == (1, 1, 0, 1.0)


def score(chk):
    """Which round is kept: on the picture, visible and covering nothing first, then reads back; of rounds that read
    back one whose letter size is not clearly off the original's (inside SIZE_CLEAR) before one that is, and of two
    that are off the nearer one (a round under the box floor last); then how well it reads. (The caller adds the round
    number: the later round wins a tie.)"""
    c = chk or {}
    o = c.get("ocr")
    reads = 1 if (o is None or o >= OCR_OK) else 0
    r = c.get("height_ratio")
    near = 0
    if reads and under_floor(c):
        near = -99                       # tiny for its box: never used (accept), so any usable round comes first
    elif reads and not (r and r > 0):
        near = -99 if r is not None else 0
    elif reads and not SIZE_CLEAR[0] <= r <= SIZE_CLEAR[1]:
        near = -max(1, int(round(abs(math.log(r)) / SIZE_STEP)))
    placed = 1 if (not c.get("edge") and not c.get("near") and c.get("visible") and (c.get("balloon") or 0) <= COVER_BAD
                   and (c.get("letters") or 0) <= COVER_BAD and (c.get("art") or 0) <= ART_BAD
                   and (c.get("surface") or 0) <= SURFACE_BAD) else 0
    return placed, reads, near, round((OCR_OK if o is None else o) * 20) / 20.0


# ---------------------------------------------------------------- the line readers (the read-back), on the CPU
_READERS = {}


def _cpu_session(path, threads):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.log_severity_level = 3
    so.intra_op_num_threads = threads
    from .common import quiet_threads
    quiet_threads(so)   # gpu.quiet_threads: idle threads sleep (the same numbers; less processor)
    return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])


def _reader(col):
    """The app's own line reader for a target's letters (paddle-en / -ko / -ru), on the CPU (the translator model holds
    the graphics card meanwhile) -> object with .read([picture], blocks=) or None (none installed for these letters)."""
    name = READERS.get(col)
    if name is None:
        return None
    if name not in _READERS:
        from . import ocr, paddle_ocr
        eng = ocr.ENGINES.get(name)
        r = None
        if eng is not None and eng.installed(models_dir()):
            paddle_ocr._session = _cpu_session     # this process only reads back; it never takes the card
            try:
                r = paddle_ocr.PaddleReader(ocr.engine_dir(models_dir(), eng.DET), ocr.engine_dir(models_dir(), name),
                                            joiner=" ", threads=2)
            except Exception:
                r = None
        _READERS[name] = _Read(r) if r is not None else None
    return _READERS[name]


class _Read:
    def __init__(self, r):
        self.r = r

    def read(self, pics, blocks=None):
        return self.r(pics, blocks=blocks)


def _runs(profile, gap):
    out, start, last = [], None, None
    for i, v in enumerate(profile):
        if v:
            if start is None:
                start = i
            elif i - last - 1 >= gap:
                out.append((start, last + 1))
                start = i
            last = i
    if start is not None:
        out.append((start, last + 1))
    return out


def restack(crop, clean):
    """Stacked upright letters -> one horizontal row (columns right to left, letters top to bottom). None if no ink."""
    from PIL import ImageFilter
    a, c = np.asarray(crop).astype(int), np.asarray(clean).astype(int)
    mask = np.abs(a - c).max(axis=2) > 40
    if mask.sum() < 30:
        return None
    cells = []
    for cx1, cx2 in reversed(_runs(mask.any(axis=0), max(3, int(0.06 * mask.shape[1])))):
        for ry1, ry2 in _runs(mask[:, cx1:cx2].any(axis=1), max(2, int(0.10 * (cx2 - cx1)))):
            if ry2 - ry1 >= 3:
                cells.append((cx1, ry1, cx2, ry2))
    if len(cells) < 2:
        return None
    pad = 6
    h = max(y2 - y1 for _, y1, _, y2 in cells) + 2 * pad
    w = sum(x2 - x1 for x1, _, x2, _ in cells) + pad * (len(cells) + 1)
    bg = tuple(int(v) for v in np.median(np.asarray(clean).reshape(-1, 3), axis=0))
    row = Image.new("RGB", (w, h), bg)
    x = pad
    for x1, y1, x2, y2 in cells:
        cell = crop.crop((x1, y1, x2, y2))
        m = Image.fromarray((mask[y1:y2, x1:x2] * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(5))
        row.paste(cell, (x, (h - (y2 - y1)) // 2), m)
        x += (x2 - x1) + pad
    return row


def ink_alone(crop, clean):
    """The lettering alone (what differs from the erased frame) on a flat ground -> (picture, flat ground) or None."""
    a, c = np.asarray(crop).astype(float), np.asarray(clean).astype(float)
    alpha = np.clip((np.abs(a - c).max(axis=2) - 16.0) / 48.0, 0.0, 1.0)
    solid = alpha > 0.5
    if solid.sum() < 30:
        return None
    ground = 255.0 if a[solid].mean() < 140.0 else 0.0
    pic = ground * (1.0 - alpha[..., None]) + a * alpha[..., None]
    return Image.fromarray(pic.round().astype(np.uint8)), Image.new("RGB", crop.size, (int(ground),) * 3)


def _views(tag, pic, clean, angles):
    """As drawn; a tall picture also turned (how the app reads a column) and re-set as a row; slanted lettering also
    levelled. -> [(name, picture, blocks)]"""
    views = [("as drawn" + tag, pic, None)]
    if pic.size[1] > 1.3 * pic.size[0]:
        views.append(("turned" + tag, pic, [{"vertical": True}]))
        row = restack(pic, clean)
        if row is not None:
            views.append(("stacked letters set in a row" + tag, row, None))
    ground = tuple(int(v) for v in np.median(np.asarray(clean).reshape(-1, 3), axis=0))
    for a in angles[:2]:
        if 3 <= abs(a) <= 60:
            views.append(("levelled by %d degrees%s" % (round(a), tag),
                          pic.rotate(float(a), resample=Image.BICUBIC, expand=True, fillcolor=ground), None))
    return views


# ---------------------------------------------------------------- the process
def serve(job, inp=None, out=None):
    """The request loop (see the module text)."""
    inp = inp or sys.stdin
    out = out or sys.stdout
    page, pieces = None, {}
    for line in inp:
        line = line.strip()
        if not line:
            break
        op = None
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "start":
                if page is None or page.name != req["page"]:
                    page, pieces = Page(job, req["page"]), {}
                u = page.units.get(int(req["unit"]))
                if u is None or not u.get("bbox"):
                    ans = {"ok": False, "why": "no_line"}
                else:
                    pc = Piece(page, u, str(req["text"]), str(req["dst"]), short=bool(req.get("short")))
                    pc.msgs = pc.first_messages()
                    pieces[u["id"]] = pc
                    ans = {"ok": True, "messages": pc.msgs}
            elif op == "captions":
                from . import caption
                if page is None or page.name != req["page"]:
                    page, pieces = Page(job, req["page"]), {}
                ans = {"captions": caption.of_page(page)}
            elif op == "caption":
                from . import caption
                pc = pieces.get(int(req["unit"]))
                ans = {"usable": False, "why": "no_piece"} if pc is None else caption.letter(pc, req.get("look") or {})
            elif op == "check":
                pc = pieces.get(int(req["unit"]))
                ans = {"usable": False, "why": "no_piece"} if pc is None else \
                    pc.check(req.get("answer") or "", int(req.get("attempt") or 1))
            elif op == "done":
                pieces.pop(int(req.get("unit", -1)), None)
                ans = {}
            else:
                ans = {"error": "unknown_op"}
        except Exception as e:   # noqa: BLE001 - the app falls back for this line; the class name only
            ans = {"error": e.__class__.__name__}
        ans["re"] = op
        out.write(json.dumps(ans, ensure_ascii=False) + "\n")
        out.flush()
    return 0
