# SPDX-License-Identifier: AGPL-3.0-only
"""Erased pages kept in memory: ↶ Undo, ↷ Redo, "keep original" ticked and unticked and a text box removed again bring a page
back to a state it was in a moment ago, and its erased picture was made then. Erasing it anew costs a worker start, the
eraser model's load and the graphics card; the picture from memory costs a file write.

A page's erased picture depends on its source picture, the text and balloon masks, what was read (without the wording) and
which lines keep their original: `key` is the digest of exactly these, so a kept picture is only ever used for the same
state. Only in the app's own process (Jobs with one process for the data folder); nothing is written to the disk, and a
restart starts empty."""
import collections
import hashlib
import json
import os
import threading

from . import translate

MAX_BYTES = 96 * 1024 * 1024   # all kept pictures together (a page's PNG: 1 to 8 MB), the oldest go first


def state(layout, trans, opts):
    """What a page's erase depends on besides its pictures: (its lines without their wording, the rest of the layout, the
    numbers of the lines that keep their original). Who decided that a line does (a person's `keep` on its piece) is no
    part of it."""
    lay, tr = layout or {}, (trans or {}).get("units") or {}
    units = sorted(({k: v for k, v in u.items() if k not in ("src", "src_read", "keep")} for u in lay.get("units") or []),
                   key=lambda u: str(u.get("id")))
    rest = {k: v for k, v in lay.items() if k not in ("units", "panels_user")}
    kept = sorted(str(u.get("id")) for u in lay.get("units") or []
                  if (tr.get(str(u.get("id"))) or {}).get("keep", translate.keep_default(u, opts)))
    return units, rest, kept


def key(layout, trans, opts, files):
    """The digest of a page's state: `files` = its source picture and its two masks. None when one of them cannot be read."""
    h = hashlib.sha256(json.dumps(state(layout, trans, opts), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    for f in files:
        try:
            with open(f, "rb") as fh:
                d = hashlib.sha256(fh.read()).digest()
        except OSError:
            return None
        h.update(d)
    return h.hexdigest()


def whole(layout, trans, opts, report):
    """Does the erase report name exactly the lines this state erases? Else the erased page on the disk is another state's
    (an erase that is still owed, a report from before reports were kept): it is not kept in memory, and the page is
    erased again before it is lettered (Jobs._erase_owed). A text box without letters ("none") had nothing erased: it
    fits, lettered or not."""
    done = (report or {}).get("units")
    if not isinstance(done, dict):
        return False
    units, rest, kept = state(layout, trans, opts)
    have = {b.get("id") for b in rest.get("blocks") or [] if isinstance(b, dict)}
    now = {str(u.get("id")) for u in units if str(u.get("id")) not in kept and have & set(u.get("blocks") or [])}
    none = {str(u.get("id")) for u in units if (done.get(str(u.get("id"))) or {}).get("none")}
    return now | none == set(done)


class Pages:
    """The kept pictures: digest -> (the erased page's PNG, its erase report), least recently used first."""

    def __init__(self, limit=MAX_BYTES):
        self.limit, self.size = limit, 0
        self.held, self.mu = collections.OrderedDict(), threading.Lock()

    def has(self, k):
        with self.mu:
            if k in self.held:
                self.held.move_to_end(k)
                return True
            return False

    def put(self, k, picture, report):
        n = len(picture) + len(report)
        with self.mu:
            old = self.held.pop(k, None)
            if old is not None:
                self.size -= len(old[0]) + len(old[1])
            if n > self.limit:
                return
            self.held[k] = (picture, report)
            self.size += n
            while self.size > self.limit:
                _k, (p, r) = self.held.popitem(last=False)
                self.size -= len(p) + len(r)

    def get(self, k):
        with self.mu:
            if k not in self.held:
                return None
            self.held.move_to_end(k)
            return self.held[k]


def write(path, data):
    """A kept file back on the disk, whole or not at all."""
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
