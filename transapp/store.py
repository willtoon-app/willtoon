# SPDX-License-Identifier: AGPL-3.0-only
"""Per-user small files (CONTRACT §2, §6): ★ favorites.json, ✋ orders.json, settings.json. Port of the Manga tab's
favorites.py / orders.py (only the project list is left) plus the user settings with validation and merge.
Every path comes from config.user_dir(cfg, user)."""
import copy
import json
import os
import threading
import time

from . import art_text, config, langs

MAX_IDS = 5000
KIND = "projects"   # the list name of the routes and the key inside favorites.json / orders.json
LEGACY_KIND = "chapters"   # legacy stored data (before 12-08): files written before the rename; read, then written back as KIND


def _stored(raw):
    """The list inside a favorites / orders file: KIND, else the legacy key (legacy stored data, before 12-08)."""
    v = raw.get(KIND)
    return v if v is not None else raw.get(LEGACY_KIND)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def check_kind(kind):
    """The routes accept an optional "kind": "projects" (any other list = refused)."""
    if kind not in (None, KIND):
        raise ValueError(f"unknown list: {kind}")


# ---------------------------------------------------------------- ★ favorites
class Favorites:
    """Starred projects are listed first, the most recently starred on top: {"projects": {"<id>": <time starred>}}."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _read(self):
        d = _stored(_read_json(self.path)) or {}
        out = {}
        for i, t in d.items():
            try:
                out[str(i)] = float(t)
            except (TypeError, ValueError):
                pass
        return {KIND: out}

    def all(self):
        with self.lock:
            return self._read()

    def set(self, item_id, on):
        """Star (on=True, time = now, so it moves to the top of the starred ones) or unstar one project."""
        item_id = str(item_id or "").strip()
        if not item_id or len(item_id) > 200:
            raise ValueError("bad item id")
        with self.lock:
            d = self._read()
            if on:
                d[KIND][item_id] = time.time()
            else:
                d[KIND].pop(item_id, None)
            _write_json(self.path, {KIND: d[KIND]})
            return d

    def reorder(self, ids):
        """The starred items' order set by dragging. `ids` = the starred ids in the wanted order (top first);
        starred ids not in it keep their order after them; unknown ids are ignored. Stored as descending times just below now,
        so a star added later still lands on top."""
        if not isinstance(ids, list) or len(ids) > MAX_IDS:
            raise ValueError(f"send ids as a list (at most {MAX_IDS})")
        with self.lock:
            d = self._read()
            cur = d[KIND]
            seen, order = set(), []
            for i in ids:
                i = str(i)
                if i in cur and i not in seen:
                    seen.add(i)
                    order.append(i)
            order += [i for i in sorted(cur, key=lambda k: -cur[k]) if i not in seen]
            now = time.time()
            d[KIND] = {i: now - n * 0.001 for n, i in enumerate(order)}
            _write_json(self.path, {KIND: d[KIND]})
            return d

    def drop(self, item_id):
        """Forget the star of a deleted project (quietly)."""
        try:
            with self.lock:
                d = self._read()
                if d[KIND].pop(str(item_id), None) is not None:
                    _write_json(self.path, {KIND: d[KIND]})
        except Exception:
            pass


# ---------------------------------------------------------------- ✋ own order
class Orders:
    """{"projects": [ids, top first]}. The page puts projects that are not in the list (new ones) on top and skips ids that
    no longer exist; a new order replaces the old one."""

    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def _read(self):
        return {KIND: [str(i) for i in (_stored(_read_json(self.path)) or []) if isinstance(i, str)]}

    def all(self):
        with self.lock:
            return self._read()

    def set(self, ids):
        """The list's whole order, top first (duplicates and bad ids dropped)."""
        if not isinstance(ids, list) or len(ids) > MAX_IDS:
            raise ValueError(f"send ids as a list (at most {MAX_IDS})")
        seen, order = set(), []
        for i in ids:
            i = str(i).strip()
            if i and len(i) <= 200 and i not in seen:
                seen.add(i)
                order.append(i)
        with self.lock:
            d = {KIND: order}
            _write_json(self.path, {KIND: order})
            return d


# ---------------------------------------------------------------- settings
def default_direction(code):
    t = langs.target(code)
    return "auto" if "auto" in t.directions else t.directions[0]


def defaults():
    """settings.json with nothing changed: the langs.py defaults (CONTRACT §6)."""
    return {
        "targets": {c: {"font": langs.default_font(c), "size": langs.TARGETS[c].size_factor,
                        "direction": default_direction(c), "caps": langs.TARGETS[c].caps, "honorifics": "drop"}
                    for c in langs.LANGS},
        "sources": {c: {"rtl": langs.SOURCES[c].page_rtl, "ocr": ""} for c in langs.SRC_LANGS},
        "form": {"src": langs.DEFAULT_SRC, "dst": langs.DEFAULT_DST, "sfx": False, "picture": True, "skip_plain": False,
                 "finder": True, "art_text": art_text.DEFAULT,   # 🖼 text on the artwork (transapp/art_text.py)
                 "model": "", "who": "app"},   # who: 🤖 / ✍ the start choice a new project takes
    }


SIZE_RANGE = (0.6, 1.6)
MODEL_KEYS = ("", "default")


def _bool(v, what):
    if not isinstance(v, bool):
        raise ValueError(f"{what}: true or false")
    return v


def _check_target(code, key, v):
    t = langs.TARGETS[code]
    w = f"targets.{code}.{key}"
    if key == "font":
        if v not in t.fonts:
            raise ValueError(f"{w}: not a {langs.NAMES[code]} font (one of {', '.join(t.fonts)})")
        return v
    if key == "size":
        try:   # float() of a 400-digit JSON integer raises OverflowError; such a value is outside the range, not a crash
            ok = not isinstance(v, bool) and isinstance(v, (int, float)) and SIZE_RANGE[0] <= float(v) <= SIZE_RANGE[1]
        except (OverflowError, ValueError, TypeError):
            ok = False
        if not ok:
            raise ValueError(f"{w}: a number from {SIZE_RANGE[0]} to {SIZE_RANGE[1]}")
        return round(float(v), 2)
    if key == "direction":
        if v not in t.directions:
            raise ValueError(f"{w}: one of {', '.join(t.directions)}")
        return v
    if key == "caps":
        return _bool(v, w)
    if key == "honorifics":
        if v not in langs.HONORIFIC_VALUES:
            raise ValueError(f"{w}: one of {', '.join(langs.HONORIFIC_VALUES)}")
        # "drop" is a no-op where the target has no honorifics option: a target without the option has nothing to keep, so
        # the default every target carries can be saved back. Only "keep" asks for something it cannot do.
        if not t.honorifics and v != "drop":
            raise ValueError(f"{w}: {langs.NAMES[code]} has no honorific suffixes of this kind to keep")
        return v
    raise ValueError(f"unknown setting: {w}")


def _check_source(code, key, v):
    w = f"sources.{code}.{key}"
    if key == "rtl":
        return _bool(v, w)
    if key == "ocr":
        if v != "" and v not in langs.SOURCES[code].ocr:
            raise ValueError(f"{w}: \"\" or one of {', '.join(langs.SOURCES[code].ocr)}")
        return v
    raise ValueError(f"unknown setting: {w}")


def _check_form(key, v):
    w = f"form.{key}"
    if key == "src":
        if v not in langs.SRC_LANGS:
            raise ValueError(f"{w}: one of {', '.join(langs.SRC_LANGS)} (a project is read in these languages)")
        return v
    if key == "dst":
        if v not in langs.LANGS:
            raise ValueError(f"{w}: one of {', '.join(langs.LANGS)}")
        return v
    if key in ("sfx", "picture", "skip_plain", "finder"):
        return _bool(v, w)
    if key == "art_text":   # 🖼 text on the artwork (transapp/art_text.py)
        if not isinstance(v, str) or v not in art_text.MODES:
            raise ValueError(f"{w}: all (translate everything) or narration (speech bubbles and narration only)")
        return v
    if key == "model":
        if v not in MODEL_KEYS:
            raise ValueError(f"{w}: one of {MODEL_KEYS}")
        return v
    if key == "who":   # 🤖 / ✍ who translates a new project's pages (transapp/who.py MODES)
        if v not in ("app", "agent", "me", "mix"):
            raise ValueError(f"{w}: app, agent, me or mix")
        return v
    raise ValueError(f"unknown setting: {w}")


def validate(partial):
    """A partial settings object -> the same, checked and normalised. Unknown keys and bad values raise ValueError."""
    if not isinstance(partial, dict):
        raise ValueError("send the settings as a JSON object")
    out = {}
    for sec, val in partial.items():
        if sec not in ("targets", "sources", "form"):
            raise ValueError(f"unknown setting: {sec}")
        if not isinstance(val, dict):
            raise ValueError(f"{sec}: an object")
        if sec == "form":
            out["form"] = {k: _check_form(k, v) for k, v in val.items()}
            continue
        out[sec] = {}
        for code, keys in val.items():
            if code not in (langs.SRC_LANGS if sec == "sources" else langs.LANGS):
                raise ValueError(f"{sec}: unknown language {code}")
            if not isinstance(keys, dict):
                raise ValueError(f"{sec}.{code}: an object")
            chk = _check_target if sec == "targets" else _check_source
            out[sec][code] = {k: chk(code, k, v) for k, v in keys.items()}
    return out


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


class Settings:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def saved(self):
        """What the user changed (validated again; a value that is no longer valid, e.g. a font removed from langs.py, is
        dropped quietly so it falls back to the default)."""
        raw = _read_json(self.path)
        good = {}
        for sec, val in raw.items():
            if not isinstance(val, dict):
                continue
            for code, keys in val.items():
                try:
                    good = _merge(good, validate({sec: {code: keys}}))   # (form: code = the key, keys = its value)
                except ValueError:
                    if isinstance(keys, dict):   # keep the good keys of a partly bad entry
                        for k, v in keys.items():
                            try:
                                good = _merge(good, validate({sec: {code: {k: v}}}))
                            except ValueError:
                                pass
        return good

    def get(self):
        with self.lock:
            return _merge(defaults(), self.saved())

    def put(self, partial):
        """Merge a partial object into the saved settings; -> the whole settings (defaults filled in)."""
        part = validate(partial)
        with self.lock:
            saved = _merge(self.saved(), part)
            f = saved.get("form") or {}
            src, dst = f.get("src", langs.DEFAULT_SRC), f.get("dst", langs.DEFAULT_DST)
            if not langs.valid_pair(src, dst):
                raise ValueError(f"form: a source of {', '.join(langs.SRC_LANGS)} and a different target of "
                                 f"{', '.join(langs.LANGS)}")
            _write_json(self.path, saved)
            return _merge(defaults(), saved)


class Store:
    """One user's ★ / ✋ / settings."""

    def __init__(self, cfg, user="local"):
        d = config.user_dir(cfg, user)
        self.dir = d
        self.favorites = Favorites(os.path.join(d, "favorites.json"))
        self.orders = Orders(os.path.join(d, "orders.json"))
        self.settings = Settings(os.path.join(d, "settings.json"))
