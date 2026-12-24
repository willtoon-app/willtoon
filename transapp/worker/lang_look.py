# SPDX-License-Identifier: AGPL-3.0-only
"""A look at the first pages' speech balloons: which letters are in them (transapp/page_lang.py says what it means)?

Part of `detect`: the app names the pages to look at (TRANSAPP_LANG_LOOK: a JSON list, left out = none), and each of them
gives one line on stdout, {"lang": {"page": its name, "said": [[script, text], ...]}}, a balloon each. Nothing is written.

The project's own letters come first: one balloon surely in them ends the look (`own` in the line). They are looked for in
what the project's own reader wrote; for a Japanese project, whose reader writes Japanese for any picture, by the small
reader that knows kana, a balloon at a time. Only a page without such a balloon is read by the other small readers that are
installed here, each of which knows other letters; none is loaded before it is asked.

Rather no question than no reading: whatever goes wrong in here ends the look (`off` in the line, the fault's kind).
"""
import json
import os

from .. import page_lang
from . import ocr as ocr_mod

READERS = {"wide": "paddle-en", "hang": "paddle-ko", "cyr": "paddle-ru"}
TALL = 1.3   # a balloon this many times as high as wide may hold columns: the wide reader sees it turned too


def asked():
    """The page names to look at."""
    try:
        v = json.loads(os.environ.get("TRANSAPP_LANG_LOOK") or "[]")
    except ValueError:
        return frozenset()
    return frozenset(p for p in v if isinstance(p, str)) if isinstance(v, list) else frozenset()


def sure_of(text, d):
    """(text, how sure) of one reading with its details (PaddleReader.read(detail=True))."""
    kept = (d or {}).get("kept") or []
    n = sum(len(k[0]) for k in kept)
    return text or "", sum(k[1] * len(k[0]) for k in kept) / n if n else 0.0


class Look:
    def __init__(self, src, engine, mdir, load=None):
        self.src, self.mdir = src, mdir
        self.own = next((k for k, e in READERS.items() if e == engine), "") \
            or {"paddle-latin": "wide", "paddle-cyr": "cyr"}.get(engine, "")   # which of them the project's own reader is
        self.names, self.done = asked(), False
        self.load = load or ocr_mod.load
        self.readers = {}

    def _reader(self, key):
        """The small reader that knows these letters, loaded when it is first asked. None: it is not installed."""
        if key not in self.readers:
            e = READERS[key]
            self.readers[key] = self.load(e, self.mdir) if ocr_mod.ENGINES[e].installed(self.mdir) else None
        return self.readers[key]

    def page(self, name, blocks, crops, det=None, boxes=None):
        """One page's line, or None (not asked for, or the look is over). blocks: the page's text blocks as detect has them
        (cls, bubble, bbox), crops: their pictures, det: the own reader's [(text, details)] where it gives them, boxes():
        the blocks that stand in a closed box of paper, where the reading itself has not looked for such boxes (a Japanese
        project: of another language's balloons the layout model alone may find next to none). They count as balloons here."""
        if self.done or name not in self.names:
            return None
        try:
            return self._page(name, blocks, crops, det, boxes)
        except Exception as e:   # noqa: BLE001 - the page is read all the same; the project is not asked
            self.done = True
            return {"page": name, "off": type(e).__name__}

    def _page(self, name, blocks, crops, det, boxes):
        area = lambda t: (t["bbox"][2] - t["bbox"][0]) * (t["bbox"][3] - t["bbox"][1])   # noqa: E731
        paper = {id(t) for t in boxes()} if boxes else ()
        pick = sorted((i for i, t in enumerate(blocks) if t.get("cls") == "text" and (t.get("bubble") is not None or id(t) in paper)),
                      key=lambda i: -area(blocks[i]))[:page_lang.PER_PAGE]
        reads, first = [{} for _ in pick], ""
        if det is not None and self.own:
            for r, i in zip(reads, pick):
                r[self.own] = sure_of(*det[i])
        else:
            first = page_lang.READER[page_lang.own_scripts(self.src)[0]]
        if pick and not self._mine(reads):
            pics = [crops[i] for i in pick]
            for key, which, turned in self._rounds(pics, first):
                reader = self._reader(key)
                if reader is None and key == first:   # nobody here can say that a balloon is in the project's own letters
                    raise LookupError(key)
                if reader is not None:
                    self._read(reads, key, reader, pics, which, turned)
                    if key == first and self._mine(reads, page_lang.ALONE):
                        break
        return self._end(name, reads)

    @staticmethod
    def _rounds(pics, first):
        """Who reads what, the likeliest to end the look first: (reader, balloons, turned). The project's own letters
        (`first`; "" = its own reader has looked for them) a balloon at a time, as its shape says, then the high ones the
        other way too; after that the readers that know other letters."""
        tall = [k for k, c in enumerate(pics) if c.size[1] > TALL * c.size[0]]
        if first:
            for k in range(len(pics)):
                yield first, [k], first == "wide" and k in tall
            if first == "wide" and tall:
                yield first, tall, False
        for key in READERS:
            if key != first:
                yield key, range(len(pics)), False
                if key == "wide" and tall:
                    yield key, tall, True

    @staticmethod
    def _read(reads, key, reader, pics, which, turned):
        which = list(which)
        for i, (text, d) in zip(which, reader.read([pics[i] for i in which], detail=True,
                                                   blocks=[{"vertical": turned}] * len(which))):
            new = sure_of(text, d)
            old = reads[i].get(key)
            if old is None or _weight(new) > _weight(old):
                reads[i][key] = new

    def _mine(self, reads, least=0.0):
        own = page_lang.own_scripts(self.src)
        return any(page_lang.voice(r) in own and max(sure for _, sure in r.values()) >= least for r in reads)

    def _end(self, name, reads):
        said = [page_lang.voiced(r) for r in reads]
        self.done = any(k in page_lang.own_scripts(self.src) for k, _ in said)
        return {"page": name, "own": True} if self.done else {"page": name, "said": [list(s) for s in said if s[0]]}


def _weight(read):
    return read[1] * sum(page_lang.letters(read[0]).values())
