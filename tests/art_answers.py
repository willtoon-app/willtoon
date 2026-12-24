# SPDX-License-Identifier: AGPL-3.0-only
"""A scripted model for the artwork-lettering planner (test_art_plan.py, test_signs_later.py): its answers are made from
the request itself."""
import json
import re

ART_MARK = "You are the letterer of a translated comic page"


def texts_of(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return [c]
    return [p.get("text", "") for p in c or [] if p.get("type") == "text"]


def images_of(msg):
    c = msg.get("content")
    return [p for p in c or [] if isinstance(c, list) and p.get("type") == "image_url"]


def is_art(messages):
    return any(ART_MARK in t for m in messages for t in texts_of(m))


def is_first(messages):
    """A piece's first question, not the review of its lettering nor the second asking of an answer that can't be drawn?"""
    return is_art(messages) and not any(m.get("role") == "assistant" for m in messages) \
        and not any("checking your own work" in t for m in messages for t in texts_of(m))


def scripted(messages, mode):
    """A model's answer to a planner request, made from its PIECE data: "good" (one line across the box at the size the
    width guide gives), "off" (centred on the picture's right edge, large: runs off; "off2": larger still), "other"
    (another text), "junk"."""
    text = "\n".join(t for m in messages if m.get("role") == "user" for t in texts_of(m))
    piece = json.loads(re.findall(r"^PIECE (\{.*\})$", text, re.M)[-1])
    x1, y1, x2, y2 = piece["box"]
    pw, _ph = piece["picture_size"]
    guide = re.search(r"on 1 line \(.*?\): about ([\d.]+) x letter height wide", text)
    per = float(guide.group(1)) if guide else 0.6 * len(piece["translation"])
    h = round(min(0.8 * (x2 - x1) / per, 0.6 * (y2 - y1)), 1)
    spec = {"plan": "one line across the box", "face": "sans_bold", "weight": 3, "italic": False, "case": "as_is",
            "fill": "#000000", "outline": None, "shadow": None, "writing": "horizontal", "lines": [piece["translation"]],
            "letter_height_px": h, "center": [(x1 + x2) / 2, (y1 + y2) / 2], "angle_deg": 0, "align": "center",
            "tracking": 0, "bend": 0, "quad": None}
    if mode == "junk":
        return "It should be bold, I think."
    if mode == "empty":   # the answer to a request the model refused (no outage)
        return ""
    if mode == "same":    # a short review's "nothing changes"
        return "{}"
    if mode in ("off", "off2"):
        spec.update(center=[pw - 4, (y1 + y2) / 2], letter_height_px=h * (2 if mode == "off" else 3))
    elif mode == "other":
        spec["lines"] = ["SOMETHING ELSE ENTIRELY"]
    return "```json\n" + json.dumps(spec) + "\n```" if mode == "fenced" else json.dumps(spec)
