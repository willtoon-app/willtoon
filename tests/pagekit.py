# SPDX-License-Identifier: AGPL-3.0-only
"""Made-up pages and projects for the worker tests: a white page, drawn balloons (their masks = the bubble label image), text
boxes (rectangles = the text label image), optional fake source lettering, and the layout / trans / job files a project needs.
No model, no real page. Scratch root: $TRANSAPP_TEST_TMP/worker, else <repo>/data/test_tmp/worker (git-ignored); a passing run
removes its project folders (Checker.done), a failing one keeps them."""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
from tests.fake_llm import TEST_TMP, finish_scratch, scratch_dir  # noqa: E402

SCRATCH = os.path.join(TEST_TMP, "worker")


class Checker:
    def __init__(self):
        self.passed, self.failed = 0, []

    def __call__(self, ok, msg):
        if ok:
            self.passed += 1
            print("ok:", msg)
        else:
            self.failed.append(msg)
            print("FAIL:", msg)

    def done(self):
        n = self.passed + len(self.failed)
        for f in self.failed:
            print("  failed:", f)
        finish_scratch(not self.failed)
        print(f"{self.passed}/{n} passed")
        sys.exit(1 if self.failed else 0)


def new_job(prefix, options):
    """An empty project folder with job.json; -> its path."""
    job = scratch_dir("worker", prefix + "_")
    for d in ("src", "layout", "trans", "clean", "out", "masks"):
        os.makedirs(os.path.join(job, d))
    set_options(job, options)
    return job


def set_options(job, options):
    with open(os.path.join(job, "job.json"), "w", encoding="utf-8") as f:
        json.dump({"id": os.path.basename(job), "title": "made-up", "options": options}, f, ensure_ascii=False)


class Page:
    """One made-up page. balloon() / caption() add a piece; write() saves src, clean, masks and layout."""

    def __init__(self, W, H, src="ja"):
        self.W, self.H, self.src = W, H, src
        self.im = Image.new("RGB", (W, H), "white")
        self.dr = ImageDraw.Draw(self.im)
        self.blab = np.zeros((H, W), np.uint8)
        self.tlab = np.zeros((H, W), np.int32)
        self.blocks, self.units, self.bubbles, self.panels = [], [], [], []
        self.balloon_masks = {}   # unit id -> bool mask of the balloon

    def _ink_mask(self, bid, box, text, vertical):
        """Draw fake source lettering in `box` and use its ink (as the layout model's glyph mask) as the block's mask."""
        before = np.array(self.im.convert("L")).astype(int)
        self._glyphs(box, text, vertical)
        ink = np.abs(np.array(self.im.convert("L")).astype(int) - before) > 0
        from transapp.worker.common import dilate
        ink = dilate(ink, 1)
        self.tlab[(self.tlab == bid)] = 0
        self.tlab[ink & (self.tlab == 0)] = bid

    def _glyphs(self, box, text, vertical):
        from transapp.worker import fonts
        x0, y0, x1, y1 = box
        size = int(min(x1 - x0, y1 - y0) * (0.8 if vertical else 0.6))
        size = max(10, min(size, 40))
        f = fonts.font("ja_gothic", size, "ja")
        if vertical:
            y = y0 + 2
            for c in text:
                if y + size > y1:
                    break
                self.dr.text(((x0 + x1) / 2, y + size / 2), c, font=f, fill="black", anchor="mm")
                y += size
        else:
            self.dr.text((x0 + 2, (y0 + y1) / 2), text, font=f, fill="black", anchor="lm")

    def balloon(self, cx, cy, rx, ry, text_box=None, src="あいうえおかきく", vertical=True, glyphs=False, outline=3):
        """An elliptic balloon with one text block (default: a column in its middle). Its text mask = the box, or with
        glyphs=True the ink of fake source lettering drawn in it. -> unit id."""
        i = len(self.bubbles)
        bb = [cx - rx, cy - ry, cx + rx, cy + ry]
        self.dr.ellipse(bb, outline="black", width=outline)
        yy, xx = np.ogrid[:self.H, :self.W]
        m = ((xx - cx) / float(rx)) ** 2 + ((yy - cy) / float(ry)) ** 2 <= 1
        self.blab[m & (self.blab == 0)] = i + 1
        tb = text_box or ([cx - 0.24 * rx, cy - 0.58 * ry, cx + 0.24 * rx, cy + 0.58 * ry] if vertical
                          else [cx - 0.6 * rx, cy - 0.25 * ry, cx + 0.6 * rx, cy + 0.25 * ry])
        tb = [int(v) for v in tb]
        bid = len(self.blocks) + 1
        self.tlab[tb[1]:tb[3], tb[0]:tb[2]] = bid
        if glyphs:
            self._ink_mask(bid, tb, src, vertical)
        self.bubbles.append({"bbox": bb, "score": 0.9})
        self.blocks.append({"id": bid, "kind": "text", "bbox": tb, "score": 0.9, "bubble": i, "vertical": vertical, "src": src})
        uid = len(self.units) + 1
        self.units.append({"id": uid, "blocks": [bid], "bubble": i, "kind": "text", "bbox": bb, "src": src,
                           "vertical": vertical, "low": False})
        self.balloon_masks[uid] = m
        return uid

    def caption(self, box, src="あいうえおかきく", vertical=True, kind="text", score=0.9, glyphs=False):
        """A text block outside balloons. -> unit id."""
        box = [int(v) for v in box]
        bid = len(self.blocks) + 1
        self.tlab[box[1]:box[3], box[0]:box[2]] = bid
        if glyphs:
            self._ink_mask(bid, box, src, vertical)
        self.blocks.append({"id": bid, "kind": kind, "bbox": box, "score": score, "bubble": None, "vertical": vertical, "src": src})
        uid = len(self.units) + 1
        self.units.append({"id": uid, "blocks": [bid], "bubble": None, "kind": kind, "bbox": box, "src": src,
                           "vertical": vertical, "low": False})
        return uid

    def write(self, job, name="001", clean=True):
        self.im.save(os.path.join(job, "src", name + ".png"))
        if clean:
            self.im.save(os.path.join(job, "clean", name + ".png"))
        Image.fromarray(self.tlab, mode="I").save(os.path.join(job, "masks", name + "_text.png"))
        Image.fromarray(self.blab).save(os.path.join(job, "masks", name + "_bubbles.png"))
        with open(os.path.join(job, "layout", name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"page": name, "w": self.W, "h": self.H, "src": self.src, "ocr": "manga-ocr", "ocr_pending": False,
                       "panels": self.panels, "bubbles": self.bubbles, "blocks": self.blocks, "units": self.units},
                      f, ensure_ascii=False)


def write_trans(job, units, name="001"):
    """units: {unit id: dict} -> trans/<name>.json."""
    with open(os.path.join(job, "trans", name + ".json"), "w", encoding="utf-8") as f:
        json.dump({"units": {str(k): v for k, v in units.items()}, "names": {}}, f, ensure_ascii=False)


def read_fit(job, name="001"):
    with open(os.path.join(job, "out", name + "_fit.json"), encoding="utf-8") as f:
        return {int(k): v for k, v in json.load(f).items()}


def six_balloons(W=1000, H=1400, src="ja", src_text="あいうえおかきく", rx=170, ry=190):
    """The test page of the Manga tab's size test: six plain balloons with a vertical column each (made-up text)."""
    p = Page(W, H, src)
    for i in range(6):
        cx, cy = 250 + 500 * (i % 2), 230 + 460 * (i // 2)
        p.balloon(cx, cy, rx, ry, text_box=[cx - 40, cy - 110, cx + 40, cy + 110], src=src_text,
                  vertical=src == "ja")
    return p
