# SPDX-License-Identifier: AGPL-3.0-only
"""agent_letters: the letterer's part of the agent's lettering — a page's lines with their OWN lettering are drawn first.

A line's unit in trans/<page>.json may hold a `look` (transapp/line_looks: an agent's, later the writing model's): a spec
or an SVG made for the translation the line has. typeset() calls `letter_page` before its own loop: every fresh look is
drawn here, its letters are marked taken (`drawn`), and typeset's loop then leaves those lines alone and keeps its own
lines clear of them. A stale look (made for another text), a look that cannot be drawn here, and "this app's letterer"
(`default`) are lettered by typeset as usual; the first two are said in the line's report (`look_stale`, `look_failed`),
except for a look the translator model planned (by "model", transapp/art_plan.py): that one is quietly
replaced by the next plan, nobody is asked to letter it again; a caption on the page's paper is lettered here meanwhile in
the look it had (worker/caption.again), and its report holds that lettering (`made`).

The report of a line drawn here (out/<page>_fit.json), beside what every line has (size, lines, dir, area, faults):
mode "agent", `by`, `look` ("spec" | "svg"), `font` (a spec's font key), `size_ratio` (size drawn / the source's letter
size), and the source lettering's facts (`src_px`, `src_fill`, `src_outline`, `src_outline_px`, `src_angle`, `src_dir`,
`src_stacked`: line_looks.original_facts). `finish_page` gives those facts to typeset's own lines too, so an agent can
compare any lettered line with its original before it letters it.

Faults of a line drawn here: typeset's own checks (piece_faults: "outside" its balloon, "on_ink", "ink_left", "order";
picture_faults: "blank", "below", "on_ink" outside balloons; there also for a line made larger by hand that grew onto the
drawing, grown_on_art), plus "clipped" (letters cut at the page edge or at the SVG's
own region) and "on_letters" (over letters of another own-lettered line drawn before it).
"""
import re
import types

import numpy as np

from .. import line_looks
from . import caption, fonts
from .common import dilate, keep_of, trans_text

PARTS = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]")   # kana, Han, Hangul: a letter is several strokes

_SHIPPED = {}


def shipped_view():
    """Does this machine see only the app's bundled fonts (the cloud's GPU image has no system fonts; a local machine may
    have none either)? Then a face is drawn in its shipped neighbour of the same style (letter_spec.face_key) rather
    than in the language's default. Asked once per process."""
    if "v" not in _SHIPPED:
        try:
            _SHIPPED["v"] = not any(fonts.installed(k) for k in fonts.FONTS if not fonts.shipped(k))
        except Exception:
            _SHIPPED["v"] = False
    return _SHIPPED["v"]


def _svg_lines(svg):
    import xml.etree.ElementTree as ET
    try:
        return max(1, min(line_looks.MAX_LINES, len([p for p in line_looks.svg_text_pieces(ET.fromstring(svg)) if p.strip()])))
    except ET.ParseError:
        return 1


def _src_vertical(u, bmap):
    bl = [bmap[i] for i in u.get("blocks") or [] if i in bmap]
    return bool(bl) and sum(1 for b in bl if b.get("vertical")) * 2 > len(bl)


def page_of(src_im, clean_np, lay, opts, tlab, blab):
    """The page as worker/caption.py looks at it."""
    return types.SimpleNamespace(lay=lay, W=lay["w"], H=lay["h"], src=src_im, clean=clean_np, tlab=tlab, blab=blab, shipped=shipped_view(),
                                 bmap={b["id"]: b for b in lay.get("blocks") or []}, units={v["id"]: v for v in lay.get("units") or []},
                                 caps=bool(opts.get("caps")))


def letter_page(base, src_im, clean_np, lay, tr, opts, dst, fkey, drawn, lettered, report, tlab, blab, lsrc, captions=None, pg=None):
    """Draw the page's fresh own-lettered lines on `base` (the erased page, PIL RGB; changed in place), mark their
    letters in `drawn`, add them to `lettered` and `report` (typeset's own structures). `captions`: the project's look for its
    captions (job.json `caption_look`); `pg`: page_of, when the caller has it.
    -> (the ids drawn here, {id: [notes]} for lines typeset letters instead: "look_stale" / "look_failed")."""
    from . import typeset as ts
    W, H = lay["w"], lay["h"]
    bmap = {b["id"]: b for b in lay.get("blocks") or []}
    done, notes = set(), {}
    for u in lay.get("units") or []:
        t = tr.get(u["id"]) or {}
        st, made = line_looks.state(t), None
        if st == "app_by_agent":
            continue
        text = ts.strip_tag(trans_text(t) or "").strip()
        if not text or keep_of(u, t, opts):
            continue
        if st != "agent" and (t.get("look") or t.get("art")):   # a caption with another text than its look was made for
            pg = pg or page_of(src_im, clean_np, lay, opts, tlab, blab)
            try:
                made = caption.again(pg, u, t, text, dst, captions)
            except Exception:   # noqa: BLE001 - this app's letterer takes the line
                made = None
        if made is None and st is None:
            continue
        if made is None and st == "stale":
            # a lettering the translator model planned for an earlier text (by "model") is replaced by the next
            # plan; until then this app letters the line, quietly (nobody is asked to letter it again)
            if (t.get("look") or {}).get("by") != "model":
                notes[u["id"]] = ["look_stale"]
            continue
        look = made or t["look"]
        try:
            layer, at, log = line_looks.draw(look, W, H, dst, shipped_only=shipped_view())
        except Exception:
            layer = None
        if layer is None:
            if look.get("by") != "model":   # (a planned lettering that cannot be drawn: this app letters it, quietly)
                notes[u["id"]] = ["look_failed"]
            continue
        x0, y0 = int(at[0]), int(at[1])
        x1, y1 = x0 + layer.size[0], y0 + layer.size[1]
        was = np.asarray(base.crop((x0, y0, x1, y1))).astype(np.int32)
        under = drawn[y0:y1, x0:x1].copy()
        base.paste(layer.convert("RGB"), (x0, y0), layer)
        now = np.asarray(base.crop((x0, y0, x1, y1))).astype(np.int32)
        ink = (now != was).any(axis=2)
        seen = np.abs(now - was).sum(axis=2) > 60
        k = line_looks.kind(look)
        spec = look.get("spec") if k == "spec" else None
        src_v = _src_vertical(u, bmap)
        vertical = (spec.get("writing") == "vertical") if spec else src_v
        size = line_looks.drawn_size(layer, spec, log, vertical) or (spec or {}).get("letter_height_px") \
            or max(8, (y1 - y0) // 4)
        size = max(1, int(round(float(size))))
        if ink.any():
            drawn[y0:y1, x0:x1] |= dilate(ink, max(2, size // 4))
        inb = None
        if u.get("bubble") is not None:
            inb = blab == (u["bubble"] + 1)
            if inb.sum() < 30:
                inb = np.zeros((H, W), bool)
                bx0, by0, bx1, by1 = [int(v) for v in u["bbox"]]
                inb[by0:by1, bx0:bx1] = True
            inb = ts.fill_holes(inb)
        ublocks = [bmap[i] for i in u.get("blocks") or [] if i in bmap]
        ssz = ts.source_size(ublocks, u.get("src") or text, lsrc if u.get("src") else dst) if ublocks else None
        box = (x0, y0, x1, y1)
        faults = ts.piece_faults(u, "agent", ink, box, inb, clean_np, bmap, lsrc, ssz, size, None)
        own = None
        if inb is None:
            own = np.zeros((H, W), bool)
            bx0, by0, bx1, by1 = [int(v) for v in u["bbox"]]
            own[max(0, by0):by1, max(0, bx0):bx1] = True
        faults += [f for f in ts.picture_faults(seen, box, clean_np, size, text, dst, W, own) if f not in faults]
        if spec and inb is None and "on_ink" not in faults and grown_on_art(look, t, u, seen, box, clean_np, dst):
            faults.append("on_ink")
        if log.get("clipped"):
            faults.append("clipped")
        if ink.any() and (ink & under).sum() > ts.FAULT_SHARE * int(ink.sum()):
            faults.append("on_letters")
        tm = np.isin(tlab, u.get("blocks") or [])
        hollow = ts.outline_style(src_im, u["bbox"]) if u.get("bubble") is None else None
        facts = line_looks.original_facts(src_im, clean_np, u["bbox"], region=tm if tm.any() else None,
                                          vertical=src_v, hollow=hollow, rough_px=_rough_px(u, bmap))
        lettered.append((u, not vertical, False, ink, (x0, y0)))
        rep = {"size": size, "lines": len(spec["lines"]) if spec else _svg_lines(look["svg"]), "mode": "agent",
               "by": look.get("by"), "look": k, "dir": "v" if vertical else "h"}
        if spec and log.get("font_key") and log["font_key"] != fkey:
            rep["font"] = log["font_key"]
        rep["area"] = ts.area_rect(ink, x0, y0, size, (log["region"][0], log["region"][1], log["region"][2],
                                                        log["region"][3]), W, H)
        rep.update(facts)
        if facts.get("src_px"):
            rep["size_ratio"] = round(size / float(facts["src_px"]), 2)
        if faults:
            rep["faults"] = faults
        if made:
            rep["made"] = made
        report[u["id"]] = rep
        done.add(u["id"])
    return done, notes


def grown_on_art(look, t, u, seen, box, clean, dst):
    """A spec lettering outside balloons that the line's size control made larger (`scale` > 1; this app's own lines stop
    where their room ends, this one grows): do its letters (`seen`, in `box`) lie on something else than their ground
    outside the place they had at 100 % and the original lettering's?"""
    from . import typeset as ts
    by = float(t.get("scale") or 1.0)
    if by <= 1.0 or seen.sum() < 20:
        return False
    H, W = clean.shape[:2]
    try:
        was = dict(look, spec=line_looks.sized(look["spec"], 1.0 / by, W, H)[0])
        layer, at, _log = line_looks.draw(was, W, H, dst, shipped_only=shipped_view())
    except Exception:
        return False
    b = layer.getchannel("A").getbbox() if layer is not None else None
    if not b:
        return False
    b = [int(at[0]) + b[0], int(at[1]) + b[1], int(at[0]) + b[2], int(at[1]) + b[3]]
    ground = np.median(clean[b[1]:b[3], b[0]:b[2]].reshape(-1, 3), axis=0)
    x0, y0, x1, y1 = box
    art = np.abs(clean[y0:y1, x0:x1].astype(np.int32) - ground).sum(axis=2) > ts.ART_DIST
    for a in (b, [int(v) for v in u["bbox"]]):
        art[max(0, a[1] - y0):max(0, a[3] - y0), max(0, a[0] - x0):max(0, a[2] - x0)] = False
    return bool((seen & art).sum() > ts.FAULT_SHARE * seen.sum())


def _rough_px(u, bmap):
    """One letter's rough size of a line written in letters made of separate strokes (Hangul, kana, Han), else None."""
    from . import typeset as ts
    src = u.get("src") or ""
    if not PARTS.search(src):
        return None
    return ts.source_size([bmap[i] for i in u.get("blocks") or [] if i in bmap] or [u], src)


def _facts_of(u, bmap, src_im, clean_np, tlab):
    """line_looks.original_facts of one line's source lettering (its text-mask pixels; the outline hint outside balloons)."""
    from . import typeset as ts
    tm = np.isin(tlab, u.get("blocks") or [])
    hollow = ts.outline_style(src_im, u["bbox"]) if u.get("bubble") is None else None
    return line_looks.original_facts(src_im, clean_np, u["bbox"], region=tm if tm.any() else None,
                                     vertical=_src_vertical(u, bmap), hollow=hollow, rough_px=_rough_px(u, bmap))


def finish_page(report, notes, lay, src_im, clean_np, tlab, done):
    """After typeset's own loop: the notes on the lines it lettered instead of their look, and the source lettering's
    facts on every line it lettered (the lines drawn here have them already)."""
    bmap = {b["id"]: b for b in lay.get("blocks") or []}
    for uid, fl in notes.items():
        e = report.get(uid)
        if isinstance(e, dict):
            have = e.setdefault("faults", [])
            have.extend(f for f in fl if f not in have)
    for u in lay.get("units") or []:
        e = report.get(u["id"])
        if u["id"] in done or not isinstance(e, dict) or "src_px" in e:
            continue
        try:
            e.update(_facts_of(u, bmap, src_im, clean_np, tlab))
        except Exception:
            pass


FACT_KEYS = ("src_px", "src_fill", "src_outline", "src_outline_px", "src_angle", "src_dir", "src_stacked")


def page_facts(report, lay, src_im, clean_np, tlab, tr, opts):
    """The source lettering's facts of EVERY line of the page that is not kept as drawn — lettered or not (a 🤖 page's
    lines have no translation yet when it is first lettered, and the agent needs the facts before it letters them):
    -> out/<page>_facts.json {"v": 1, "lines": {id: {"bbox": the line's bbox then, src_*…}}}. The fit report's facts are
    reused where it has them. (A separate file: every reader of the fit report takes each of its keys for a lettered
    line.)"""
    bmap = {b["id"]: b for b in lay.get("blocks") or []}
    out = {}
    for u in lay.get("units") or []:
        if not u.get("bbox") or keep_of(u, tr.get(u["id"]) or {}, opts):
            continue
        e = report.get(u["id"])
        if isinstance(e, dict) and "src_px" in e:
            f = {k: e[k] for k in FACT_KEYS if k in e}
        else:
            try:
                f = _facts_of(u, bmap, src_im, clean_np, tlab)
            except Exception:
                continue
        out[str(u["id"])] = {"bbox": [int(round(v)) for v in u["bbox"]], **f}
    return {"v": 1, "lines": out}
