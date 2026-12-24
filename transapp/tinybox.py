#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""T-TINYBOX: a cheap guard against a translator moving a sentence tail into a neighbouring TINY unit.

THE FAILURE (seen on bj_en 007, sources 22 / 47 / 30 / 1): the model gives a 1-character unit a piece of a neighbour's
sentence instead of translating that unit as what it is (a topic particle `は`, a stray glyph), and the neighbour's own
answer loses that tail. The sources are right; the translator shifted text between units. Nothing currently catches it:
`id_faults` sees one line per id, and `misplaced` only fires when a line carries a `start` that opens another piece, which
a shifted TAIL never does (the tail is the end of a sentence, not the start of one).

THE GUARD, two independent signals, both from the reply alone (no extra model call, no GPU):

  G1  a TINY source (<= TINY_MAX characters after stripping) whose answer is LONG (>= LONG_MIN characters) while the
      source is not itself long-winded — i.e. a unit that could only have been a particle, a number or a stray glyph got
      sentence text. This is the bj 007 case: src `は` (1) answered with a clause.
  G2  a unit whose answer ends its sentence (or trails off) while its source does NOT, AND the next unit's source ends
      with a mark or runs on - the "spilled" shape, but read from the TARGET side. `spilled()` already covers the case
      where the source closes and the answer runs on; G2 is its mirror.

Both are computed per page and reported as ids, so the FIX can act on exactly those ids: re-ask only that unit (with the
neighbour as context) rather than the page, which is what keeps every other page byte-identical — a page no signal fires on
goes through untouched, and its request is never even built.
"""
import json
import os
import re
import sys

TINY_MAX = 1         # a source of at most this many characters is "tiny": a lone particle or a stray glyph (は, 아, 2).
#                      NOT two characters: a 2-character source is a WORD in Japanese, Korean and Chinese alike (雨だ,
#                      네, 是的), and its natural answer may be a whole short sentence. Measured: 444 two-character sources
#                      in the corpus, not one of them answered past 9 characters, so a 2-character arm catches nothing
#                      and fires on correct work (the glossary re-ask regression).
# An answer this many characters long, from a source of TINY_MAX characters or fewer, cannot be that unit's own rendering:
# a particle, a stray glyph or a number does not become a whole clause. 12 is measured, not chosen: on the 636 recorded
# pages the only tiny-unit answers at or above it are the shifted ones (the replay of the recorded answers);
# every correct short answer in the corpus (S, A, 하, 37, ZAP, PING!, Huh?) is at or below 8.
LONG_MIN = 12
CLOSED = re.compile(r"[!?！？.。♡♥」』\"'”’)）~〜～]\s*$")
TRAILS = re.compile(r"(?:\.\.\.|…|‥)\s*$")


def _len(text):
    """Characters that carry content: whitespace and the marks that never need translating are not counted."""
    return len(re.sub(r"[\s\u3000]", "", text or ""))


# ONE character only. A two-character source is not safe to call tiny in any of the three scripts the app reads:
# Japanese 雨だ / 待て, Korean 네 / 왜 (a complete answer to a question), Chinese 是的 — each is a word or a whole short
# utterance whose natural translation is a sentence, so a guard that treats it as a fragment fires on correct work (the
# glossary re-ask regression in tests/test_jobs_reading_rules.py). A script-specific test cannot fix that: a kanji rule
# does not see Korean at all, and Korean is the script with the most two-syllable words. The corpus says the wider arm
# buys nothing either: of 444 two-character sources, none was answered past 9 characters, while both real flags in the
# whole corpus are one-character sources (a lone kana particle given a 22-character clause). So the arm is dropped.
def tiny_source(src):
    """A unit whose whole source is a particle, a stray glyph or a number: nothing that becomes a sentence."""
    s = re.sub(r"[\s\u3000]", "", src or "")
    return 0 < len(s) <= TINY_MAX


def sentence_like(text):
    """Whether the answer reads as running text rather than a glyph: has a space-separated word count above 1 in Latin, or
    enough characters in any script. Deliberately cheap: this is a screen, not a verdict."""
    t = (text or "").strip()
    if not t:
        return False
    return _len(t) >= LONG_MIN


# The third signal, and the one that catches a sample seen in testing: a unit is MISSING from the reply while a
# later unit's answer is far longer than its own source can account for. In the ab sample ids 1..9 are answered for 10
# units, and id7 (22 characters of source) carries 162 characters of answer - id8's and id10's text went into it.
MISSING_RATIO = 1.6     # an answer this many times its source, on a page where a unit has no line, is carrying someone else


def flags_missing(units, tr_by_id):
    """(missing ids, [(id, reason)]) for the shape `id_faults` cannot see: the reply simply has fewer lines than pieces.

    `id_faults` reports a missing id, but nothing today acts on it except the empty-retry, and an answer is never checked
    for having ABSORBED the missing unit's text. This does that check cheaply: with a unit unanswered, any unit whose
    answer is much longer than its source is a suspect, and is re-asked with its neighbour."""
    order, src = [], {}
    for u in units or []:
        try:
            i = int(u["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if i not in src:
            order.append(i)
            src[i] = u.get("src") or ""
    missing = [i for i in order if not ((tr_by_id.get(i) or tr_by_id.get(str(i)) or "").strip())]
    out = []
    if not missing:
        return [], []
    for i in order:
        t = (tr_by_id.get(i) or tr_by_id.get(str(i)) or "").strip()
        s = src[i]
        if not t or _len(s) < 8:
            continue
        # the answer's length against what this source could plausibly need; wide on purpose, this is a screen
        if _len(t) >= MISSING_RATIO * _len(s) and _len(t) - _len(s) > 40:
            out.append((i, "absorbed: %d units unanswered and this answer is %d characters for a %d-character source"
                        % (len(missing), _len(t), _len(s))))
    return missing, out


def flags(units, tr_by_id):
    """The ids to re-ask, with the reason. `units`: the layout's pieces (id, src, ...); `tr_by_id`: {id: answer text}.
    Returns [(id, reason)] in piece order. No model call, no I/O."""
    order = []
    src = {}
    for u in units or []:
        try:
            i = int(u["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if i not in src:
            order.append(i)
            src[i] = u.get("src") or ""
    out = []
    _missing, absorbed = flags_missing(units, tr_by_id)
    out.extend(absorbed)
    for pos, i in enumerate(order):
        t = (tr_by_id.get(i) or tr_by_id.get(str(i)) or "").strip()
        s = src[i]
        if not t:
            continue
        if tiny_source(s) and sentence_like(t):
            out.append((i, "tiny-box: a %d-character source answered with %d characters of text" % (_len(s), _len(t))))
            continue
        # G2 (the "tail-moved" shape) was tried and REMOVED: it fires on every complete sentence whose source lacks a
        # full stop (매우 어려워졌다 -> "It has become much harder."), 29 times on 636 recorded pages and every one of them
        # correct. A source ending without punctuation is normal in manga (a line broken over a panel), so the signal
        # cannot tell a moved tail from an ordinary one. Keeping it would have made the guard cry wolf on one page in 22.
        # The two signals above/below are the ones that survive measurement.
    return out


# ------------------------------------------------------------------ the fix
def join_text(head, tail, dst):
    """What the app already does when it joins two halves (`translate._join_text`), repeated here so the guard has no
    import side effects: no space in ja / zh, one space otherwise."""
    head, tail = (head or "").rstrip(), (tail or "").lstrip()
    if not head:
        return tail
    if not tail:
        return head
    return head + ("" if dst in ("ja", "zh-hans", "zh-hant") else " ") + tail


def fix_join_tiny(units, tr_by_id, flagged, dst="ko"):
    """The cheap fix for a TINY flagged unit: give the tiny unit's text back to the neighbour whose sentence it came from.

    A 1-character source the model answered with a whole clause is not a unit that should be lettered: it is a particle
    (`は`, `で`) or a stray glyph the finder split off, and the model put a neighbour's sentence tail in it. The tail is
    put back where it belongs — on the PREVIOUS piece in reading order, which is the piece whose sentence it completes
    (in the bj_en 007 case `で` continues unit 8's clause) — and the tiny unit is left to be answered with the originals
    (keep), which the app already letters as "kept".

    Nothing else on the page changes: every other id keeps its exact text, so a page the guard does not flag is byte
    identical, and a flagged page differs only in the two ids involved.

    Returns (new_tr, changed) where changed is [(tiny id, target id)]. The input dict is not modified."""
    out = dict(tr_by_id)
    order = []
    for u in units or []:
        try:
            i = int(u["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if i not in order:
            order.append(i)
    changed = []
    for i, reason in flagged:
        if not reason.startswith("tiny-box"):
            continue
        try:
            pos = order.index(i)
        except ValueError:
            continue
        tgt = order[pos - 1] if pos > 0 else (order[pos + 1] if pos + 1 < len(order) else None)
        if tgt is None:
            continue
        tiny_text = out.get(i) or out.get(str(i)) or ""
        head = out.get(tgt) or out.get(str(tgt)) or ""
        out[tgt] = join_text(head, tiny_text, dst)
        out[i] = ""
        changed.append((i, tgt))
    return out, changed
