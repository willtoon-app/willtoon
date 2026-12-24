# SPDX-License-Identifier: AGPL-3.0-only
"""PaddleOCR (Apache-2.0) ONNX runner for the `paddle-ko` / `paddle-en` OCR engines (worker/ocr.py): onnxruntime + OpenCV +
numpy only (no paddle, pyclipper or shapely).

Per text crop (one text block of a page with a small margin, often 80-400 px a side, 1-6 short lines):
  1. line finder  PP-OCRv5_mobile_det (models/ocr/paddle-det), normalised as its inference.yml says. The crop gets a frame of
                  its own edge colour (DET_PAD) and is scaled to long side 960 (the yml's resize_long), but enlarged at most
                  DET_UPSCALES[0] x. The probability map becomes rotated line boxes (DB post-process: threshold, contours,
                  min-area rectangle, mean probability inside it >= BOX_THRESH, "unclip" by area x ratio / perimeter)
  2. order        in the block's own frame (a tilted block is turned upright by the median slant of its long kernels):
                  rows top to bottom from the line kernels (the boxes before the unclip: tightly set lines never overlap
                  there), left to right inside a row; a box inside a bigger one is dropped; a line found as an upper and a
                  lower half is joined (SPLIT_GAP); words of one row found apart are one line again (MERGE_GAP)
  3. cut          each rotated box warped upright (perspective warp)
  4. read         the engine's recogniser (models/ocr/<engine>, CTC): height 48, aspect kept, (x/255 - 0.5) / 0.5 in BGR,
                  right-padded to the batch's widest (at least 320); the lines of all crops are batched, sorted by width
  5. decode       CTC greedy (argmax, repeats collapsed, blank dropped); score = mean probability of the kept characters;
                  a line under LINE_SCORE is dropped
  6. retry        a crop with a dropped line or nothing read is found again at the next scale of DET_UPSCALES; the scale
                  with the most confidently read characters wins (no single scale reads every lettering size)
  7. whole crop   a crop where nothing was read at any scale is read as one line, kept when its score >= WHOLE_SCORE
  8. join         the lines with the source language's joiner (langs.SOURCES[src].joiner)
The settings were measured on rendered Korean / English bubbles (tests/test_ocr_paddle.py). The class list is [blank] +
the rec yml's character_dict + [" "] (PaddleOCR's use_space_char), checked against the model's output size at load.
Prints nothing (the worker's stdout is JSON lines)."""
import math
import os

import cv2
import numpy as np
from PIL import Image

DET_UPSCALES = (2.0, 1.0)   # line-finder scale caps, tried in order (see 6.)
DET_MIN_SIDE = 64           # the line finder's input sides are multiples of 32, at least this
DET_PAD = 0.15              # frame around the crop before the line finder (fraction of its long side, + 4 px)
BOX_THRESH = 0.45           # the yml says 0.6: thin handwritten Hangul lines were lost (measured)
MERGE_GAP = 1.0             # kernels of one row closer than this x the box height are one line
SPLIT_GAP = 0.2             # kernels stacked this close (x the smaller height) are one line's halves
LINE_SCORE = 0.5            # a line read with a lower mean character probability is dropped
WHOLE_SCORE = 0.75          # the whole-crop reading (step 7) needs this
MIN_CROP = 6                # a crop smaller than this (px, either side) reads ""
REC_BATCH = 8
REC_MAX_W = 3200            # widest recogniser input (the yml's dynamic shape range)
PAGE_TILE, PAGE_LAP = 800, 160   # page_lines: the tiles the whole page is searched in (px, after scaling)
PAGE_WIDTH = 1600           # page_lines: a wider page is scaled down to this width first …
PAGE_MIN_WIDTH = 1200       # … a narrower one enlarged to this width (at most PAGE_UP x), a 650-px webtoon
PAGE_UP = 2.0               # page's handwritten note was found at 2 x and not at 1 x (the line finder misses letters
                            # under about 20 px)
PAGE_DET_LONG = 2048        # page_lines: a band goes to the line finder at its own scale up to this long side (the yml's
                            # resize_long 960 shrank a 1600-px band to 0.46 x: small lettering was lost)
PAGE_PAD = 0.02             # page_lines: the frame around a band (the crops' DET_PAD of 15 % is for small crops)
PAGE_LINES = 4000           # page_lines: a page on which more lines than this are found is no comic page: no lines


def _yml(path):
    import yaml
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=loader)


def _ops(cfg):
    """{op name: its args} of PreProcess.transform_ops."""
    out = {}
    for op in (cfg.get("PreProcess") or {}).get("transform_ops") or []:
        for k, v in op.items():
            out[k] = v or {}
    return out


def _session(path, threads):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.log_severity_level = 3
    so.intra_op_num_threads = threads
    from .common import quiet_threads
    quiet_threads(so)   # gpu.quiet_threads: idle threads sleep (the same numbers; less processor)
    prov = ["CPUExecutionProvider"]
    if "CUDAExecutionProvider" in ort.get_available_providers():
        prov = ["CUDAExecutionProvider"] + prov
    return ort.InferenceSession(path, so, providers=prov)


class PaddleReader:
    """reader(crops, blocks=None) -> [str per crop]. `det_dir` / `rec_dir` hold inference.onnx + inference.yml."""

    _made = None   # (det_dir, rec_dir, threads): what side_by_side makes its further readers from
    mates = ()     # readers of the same models that share a page's bands (side_by_side); none = one band after the other

    def __init__(self, det_dir, rec_dir, joiner=" ", threads=4):
        self.joiner = joiner
        self._made = (det_dir, rec_dir, threads)
        self.mates = []
        det = _yml(os.path.join(det_dir, "inference.yml"))
        dops = _ops(det)
        norm = dops.get("NormalizeImage", {})
        scale = norm.get("scale", 1 / 255)
        if isinstance(scale, str):
            a, _, b = scale.partition("/")
            scale = float(a) / float(b or 1)
        self.det_scale = float(scale)
        self.det_mean = np.array(norm.get("mean", [0.485, 0.456, 0.406]), np.float32)
        self.det_std = np.array(norm.get("std", [0.229, 0.224, 0.225]), np.float32)
        self.det_long = int((dops.get("DetResizeForTest") or {}).get("resize_long", 960))
        pp = det.get("PostProcess") or {}
        self.thresh = float(pp.get("thresh", 0.3))
        self.unclip_ratio = float(pp.get("unclip_ratio", 1.5))
        self.max_candidates = int(pp.get("max_candidates", 1000))
        rec = _yml(os.path.join(rec_dir, "inference.yml"))
        shape = (_ops(rec).get("RecResizeImg") or {}).get("image_shape", [3, 48, 320])
        self.rec_h, self.rec_min_w = int(shape[1]), int(shape[2])
        chars = [str(c) for c in (rec.get("PostProcess") or {}).get("character_dict") or []]
        self.chars = [""] + chars + [" "]   # CTC blank first; PaddleOCR's use_space_char appends " "
        self.det = _session(os.path.join(det_dir, "inference.onnx"), threads)
        self.rec = _session(os.path.join(rec_dir, "inference.onnx"), threads)
        self.det_in = self.det.get_inputs()[0].name
        self.rec_in = self.rec.get_inputs()[0].name
        n = self.rec.get_outputs()[0].shape[-1]
        if not isinstance(n, int):   # dynamic in the graph: ask the model
            n = self.rec.run(None, {self.rec_in: np.zeros((1, 3, self.rec_h, self.rec_min_w), np.float32)})[0].shape[-1]
        if n != len(self.chars):
            raise ValueError(f"{rec_dir}: the model has {n} classes, the dictionary gives {len(self.chars)} "
                             f"(blank + {len(chars)} + space)")

    # ------------------------------------------------------------ line finder
    def set_joiner(self, joiner):
        """The PROJECT source's joiner ("" for a Chinese project, " " for a spaced one). The engine is loaded once for a
        run but may serve several scripts: paddle-en reads English and both Chinese scripts, and its own language's joiner
        is not the project's. detect.detect() sets this from langs.SOURCES[src].joiner before the first read."""
        if joiner is not None:
            self.joiner = joiner
        return self

    def side_by_side(self, n):
        """page_lines with `n` readers at work (⚡ measured on real pages): `n` - 1 further readers of the same
        two models are loaded once (about 0.2 s each) and kept; a page's bands are then looked at side by side, one
        band per reader at a time (_page_pass). Every band is found and read by the same models with the same
        settings as before, each run alone in its own session, and the bands' lines are put together in the bands' own
        order: the answer is the one a single reader gives, only sooner (a 800 x 5200 strip is 20 bands: one after
        the other they were most of its lettering's time, and the last page's check ends the run). 1 = one band after
        the other, as before. Only page_lines uses them (the leftover check of a lettered page); the reading of a
        project's blocks is unchanged. A reader that cannot be loaded leaves the ones there are. -> self."""
        if not self._made:   # (a reader not made by __init__: nothing to make further ones from)
            return self
        n = max(1, min(16, int(n)))
        det_dir, rec_dir, threads = self._made
        mates = list(self.mates)[:n - 1]
        try:
            while len(mates) < n - 1:
                mates.append(PaddleReader(det_dir, rec_dir, self.joiner, threads))
        except Exception:   # noqa: BLE001 - fewer readers: slower, the same answer
            pass
        self.mates = mates
        return self

    def det_plan(self, w, h, up, long_side=None, pad=None):
        """(frame px, input w, input h) of the line finder for a w x h crop at scale cap `up`; `long_side` (default the
        yml's resize_long) caps the input's long side, `pad` (default DET_PAD) is the frame as a share of the long side."""
        pad = DET_PAD if pad is None else pad
        p = int(pad * max(w, h)) + 4 if pad else 0
        W, H = w + 2 * p, h + 2 * p
        r = min((long_side or self.det_long) / max(W, H), up)
        return p, max(DET_MIN_SIDE, int(round(W * r / 32)) * 32), max(DET_MIN_SIDE, int(round(H * r / 32)) * 32)

    def find_lines(self, bgr, up=None, long_side=None, pad=None, scores=False):
        """[(line box, kernel box)] of one BGR crop, unordered: rotated boxes, 4x2 float32 (tl, tr, br, bl) in crop pixels;
        the kernel = the thresholded region's own rectangle (before the unclip). scores=True: [(line box, kernel box, the
        finder's certainty 0…1, how much of its rectangle the region fills 0…1)]."""
        h0, w0 = bgr.shape[:2]
        p, rw, rh = self.det_plan(w0, h0, DET_UPSCALES[0] if up is None else up, long_side, pad)
        if p:   # a frame of the crop's own edge colour: lettering touching the crop's edge is found more reliably
            edge = np.concatenate([bgr[0], bgr[-1], bgr[:, 0], bgr[:, -1]])
            bgr = cv2.copyMakeBorder(bgr, p, p, p, p, cv2.BORDER_CONSTANT, value=[int(v) for v in np.median(edge, 0)])
        h, w = bgr.shape[:2]
        im = cv2.resize(bgr, (rw, rh), interpolation=cv2.INTER_LINEAR if rw > w else cv2.INTER_AREA)
        x = ((im.astype(np.float32) * self.det_scale - self.det_mean) / self.det_std).transpose(2, 0, 1)[None]
        prob = self.det.run(None, {self.det_in: np.ascontiguousarray(x, np.float32)})[0][0, 0]
        bitmap = (prob > self.thresh).astype(np.uint8) * 255
        contours, _ = cv2.findContours(bitmap, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        sx, sy = w / rw, h / rh

        def back(pts):
            pts = pts.copy()
            pts[:, 0] = np.clip(pts[:, 0] * sx - p, 0, w0)
            pts[:, 1] = np.clip(pts[:, 1] * sy - p, 0, h0)
            return _order_pts(pts)

        out = []
        for c in contours[:self.max_candidates]:
            rect = cv2.minAreaRect(c)
            if min(rect[1]) < 3:
                continue
            kern = cv2.boxPoints(rect)
            sure = _box_score(prob, kern)
            if sure < BOX_THRESH:
                continue
            (cx, cy), (bw, bh), ang = rect
            full = float(cv2.contourArea(c)) / max(1.0, bw * bh)
            d = bw * bh * self.unclip_ratio / (2 * (bw + bh))   # = area x ratio / perimeter
            bw, bh = bw + 2 * d, bh + 2 * d
            if min(bw, bh) < 5:
                continue
            line = (back(cv2.boxPoints(((cx, cy), (bw, bh), ang))), back(kern))
            out.append((*line, float(sure), full) if scores else line)
        return out

    # ------------------------------------------------------------ cut + read
    @staticmethod
    def cut(bgr, box):
        """The rotated box warped upright (None when it is under 2 px)."""
        tl, tr, br, bl = box
        cw = int(max(np.linalg.norm(tl - tr), np.linalg.norm(bl - br)))
        ch = int(max(np.linalg.norm(tl - bl), np.linalg.norm(tr - br)))
        if cw < 2 or ch < 2:
            return None
        m = cv2.getPerspectiveTransform(np.float32(box), np.float32([[0, 0], [cw, 0], [cw, ch], [0, ch]]))
        return cv2.warpPerspective(bgr, m, (cw, ch), borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC)

    def recognise(self, lines):
        """[(text, score)] per BGR line picture (batched, sorted by width)."""
        out = [("", 0.0)] * len(lines)
        ratios = [im.shape[1] / max(1, im.shape[0]) for im in lines]
        order = sorted(range(len(lines)), key=lambda i: ratios[i])
        H = self.rec_h
        for b in range(0, len(order), REC_BATCH):
            idx = order[b:b + REC_BATCH]
            W = min(REC_MAX_W, max(self.rec_min_w, max(int(math.ceil(H * ratios[i])) for i in idx)))
            x = np.zeros((len(idx), 3, H, W), np.float32)
            for k, i in enumerate(idx):
                rw = max(1, min(W, int(math.ceil(H * ratios[i]))))
                im = cv2.resize(lines[i], (rw, H), interpolation=cv2.INTER_LINEAR).astype(np.float32)
                x[k, :, :, :rw] = ((im / 255.0 - 0.5) / 0.5).transpose(2, 0, 1)
            prob = self.rec.run(None, {self.rec_in: x})[0]
            for k, i in enumerate(idx):
                out[i] = self.decode(prob[k])
        return out

    def decode(self, p):
        """CTC greedy decode of one [T, classes] probability row -> (text, mean probability of the kept characters)."""
        ids = p.argmax(1)
        keep = np.ones(len(ids), bool)
        keep[1:] = ids[1:] != ids[:-1]
        keep &= ids != 0
        if not keep.any():
            return "", 0.0
        text = "".join(self.chars[j] if j < len(self.chars) else "" for j in ids[keep])
        return text, float(p.max(1)[keep].mean())

    # ------------------------------------------------------------ whole page
    def page_lines(self, bgr, angles=False, polys=False):
        """Every text line the line finder sees on a whole page: [(x0, y0, x1, y1, text, score)] in page pixels, read
        by the recogniser (a tilted line is turned upright first). The page is looked at in bands of its full width
        (PAGE_TILE px high, overlapping by PAGE_LAP), so no line is cut sideways and small lettering keeps its size;
        a page wider than PAGE_WIDTH is scaled down first; one narrower than PAGE_MIN_WIDTH is looked at a second time,
        enlarged (at most PAGE_UP x): measured on 13 pages of three projects, each scale alone found lettering the other
        missed (small labels and some sound words only enlarged, others only at their own size). A line found in two
        bands or at both scales (or cut by a band's edge and whole in the next) is kept once: the surer reading.
        angles=True: 7-tuples, + the line's angle (`line_angle`); polys=True (with angles): 8-tuples, + the line's own
        turned box as 4 x 2 page pixels (tl, tr, br, bl), so a tilted line is not taken as its whole upright box."""
        h0, w0 = bgr.shape[:2]
        scales = [min(1.0, PAGE_WIDTH / max(1, w0))]
        if w0 < PAGE_MIN_WIDTH:
            scales.append(min(PAGE_UP, PAGE_MIN_WIDTH / max(1, w0)))
        found = []
        for k in scales:
            got = self._page_pass(bgr, k)
            if got is None:               # the pass stopped: more lines than PAGE_LINES in its bands
                return []
            found += got
            if len(found) > PAGE_LINES:   # no comic page: sorting them out would cost more than they can give
                return []
        # a line is dropped when more than 0.6 of it lies inside a surer line already kept, or the other way round
        # (one array step per line against all kept lines)
        out, kept, n = [], np.zeros((len(found), 4), np.float64), 0
        for r in sorted(found, key=lambda r: -r[5]):
            if n:
                q = kept[:n]
                both = np.maximum(0.0, np.minimum(r[2], q[:, 2]) - np.maximum(r[0], q[:, 0])) \
                    * np.maximum(0.0, np.minimum(r[3], q[:, 3]) - np.maximum(r[1], q[:, 1]))
                mine = max(1e-6, (r[2] - r[0]) * (r[3] - r[1]))
                theirs = np.maximum(1e-6, (q[:, 2] - q[:, 0]) * (q[:, 3] - q[:, 1]))
                if (both > 0.6 * mine).any() or (both > 0.6 * theirs).any():
                    continue
            kept[n] = r[:4]
            n += 1
            out.append(r)
        out = sorted(out, key=lambda r: (r[1], r[0]))
        if angles and polys:
            return out
        return [r[:7] for r in out] if angles else [r[:6] for r in out]

    def _page_pass(self, bgr, k):
        """page_lines at one scale `k`: [(x0, y0, x1, y1, text, score, angle, poly)] in page pixels; None as soon as the
        bands together hold more than PAGE_LINES found lines (no comic page: they are not sorted or read at all)."""
        h0, w0 = bgr.shape[:2]
        if k != 1.0:
            page = cv2.resize(bgr, (max(1, round(w0 * k)), max(1, round(h0 * k))),
                              interpolation=cv2.INTER_AREA if k < 1.0 else cv2.INTER_CUBIC)
        else:
            page = bgr
        ph = page.shape[0]
        ys = [y for y in range(0, max(1, ph - PAGE_LAP), PAGE_TILE - PAGE_LAP)
              if min(page[y:y + PAGE_TILE].shape[:2]) >= 16]
        readers = [self] + list(self.mates)
        if len(readers) > 1 and len(ys) > 1:
            return self._bands_beside(page, k, ys, readers)
        found, seen = [], 0
        for y in ys:
            n, rows = self._band(page, k, y, lambda n: seen + n > PAGE_LINES)
            seen += n
            if rows is None:
                return None
            found += rows
        return found

    def _band(self, page, k, y, over):
        """One band of _page_pass (it starts at row `y` of the scaled page) -> (lines found, their rows), the rows None
        when `over(lines found)` says the page holds more lines than PAGE_LINES by now: then nothing of it is read."""
        band = np.ascontiguousarray(page[y:y + PAGE_TILE])
        lines = self.find_lines(band, 1.0, PAGE_DET_LONG, PAGE_PAD)
        if over(len(lines)):
            return len(lines), None
        pics, boxes, rows = [], [], []
        for b in order_lines(lines, upright=True):
            pic = self.cut(band, b)
            if pic is not None and pic.shape[0] >= 6 and pic.shape[1] >= 6:
                pics.append(pic)
                boxes.append((_aabb(b), line_angle(b), b))
        for (a, ang, b), (t, s) in zip(boxes, self.recognise(pics) if pics else []):
            poly = (np.asarray(b, np.float32) + np.float32([0, y])) / k
            rows.append((a[0] / k, (a[1] + y) / k, a[2] / k, (a[3] + y) / k, t.strip(), float(s), ang, poly))
        return len(lines), rows

    def _bands_beside(self, page, k, ys, readers):
        """_page_pass's bands side by side, one band per reader at a time (side_by_side) -> the same list, in the bands'
        own order; None when the bands together hold more than PAGE_LINES found lines. Once the bands looked at so
        far hold more than that, the page's answer is None whatever the others hold (the count only grows), so the
        bands still waiting are left alone and the ones in work read nothing."""
        import concurrent.futures
        import queue
        import threading

        free = queue.Queue()
        for r in readers:
            free.put(r)
        lock, total = threading.Lock(), [0]

        def over(n):
            with lock:
                total[0] += n
                return total[0] > PAGE_LINES

        def one(y):
            with lock:
                if total[0] > PAGE_LINES:
                    return None
            r = free.get()
            try:
                return r._band(page, k, y, over)[1]
            finally:
                free.put(r)

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(readers), len(ys)),
                                                   thread_name_prefix="bands") as pool:
            parts = list(pool.map(one, ys))
        if total[0] > PAGE_LINES:
            return None
        return [row for rows in parts for row in rows]

    # ------------------------------------------------------------ crops
    def _pass(self, bgrs, up):
        """One line-finder scale over BGR crops -> [{"kept": [(text, score, box)], "dropped": n, "q": quality}]."""
        jobs, pics = [], []
        for ci, bgr in enumerate(bgrs):
            for box in order_lines(self.find_lines(bgr, up)):
                pic = self.cut(bgr, box)
                if pic is not None:
                    jobs.append((ci, box))
                    pics.append(pic)
        res = [{"kept": [], "dropped": 0, "q": 0.0, "up": up} for _ in bgrs]
        for (ci, box), (t, s) in zip(jobs, self.recognise(pics) if pics else []):
            t = t.strip()
            if t and s >= LINE_SCORE:
                res[ci]["kept"].append((t, s, box))
                res[ci]["q"] += s * len("".join(t.split()))
            else:
                res[ci]["dropped"] += 1
        return res

    def read(self, crops, detail=False, blocks=None):
        """[text per crop] (detail=True: [(text, {"kept": [(line, score, box)], "dropped", "q", "up", "whole"})]).

        `blocks`: the matching block dicts, as `__call__` takes them. A block marked `vertical` (a Chinese column) is turned
        a quarter turn counter-clockwise before reading and its line boxes are mapped back to the crop's own pixels, so the
        caller's `own_lines` / `doubtful` / box growth keep working on the crop it handed in. This is the call `detect.py`
        makes (`read(crops, detail=True)`), so the turn happens on the real path and not only in `__call__`.
        Measured: a vertical Chinese column reads "" as cut and exactly right turned 90 degrees counter-clockwise (the
        recogniser is trained on horizontal lines). Japanese columns have manga-ocr, which reads vertical text itself."""
        crops = list(crops)
        blocks = list(blocks) if blocks is not None else []
        work, widths = [], []
        for i, c in enumerate(crops):
            b = blocks[i] if i < len(blocks) else None
            if b and b.get("vertical") and c.size[1] > c.size[0]:   # a column: its top becomes the line's left
                work.append(c.transpose(Image.Transpose.ROTATE_90))
                widths.append(c.size[0])          # the ORIGINAL crop's width, what the way back needs
            else:
                work.append(c)
                widths.append(None)
        out = self._read(work, detail)
        if not detail:                  # a plain string per crop: nothing to turn back
            return out
        return [self._unturn(r, w) for r, w in zip(out, widths)]

    @staticmethod
    def _unturn(res, width):
        """A result read from a crop turned 90 degrees counter-clockwise (`width`: the original crop's width), with every
        line box turned back into the crop's own pixels. PIL's ROTATE_90 takes a pixel (x, y) to (y, W - 1 - x) with W the
        original width, so the way back is (W - 1 - y', x'). A box is a 4x2 float32 tl / tr / br / bl; a whole-crop reading
        has no box and keeps None."""
        if width is None:
            return res
        text, info = res
        kept = []
        for t, sc, box in info.get("kept") or []:
            if box is not None:
                b = np.asarray(box, np.float32)
                # the turn maps a corner (x, y) to (y, W - 1 - x); back: (W - 1 - y', x'). That keeps the four corners'
                # cyclic order but starts at a different one, so they are put back into tl / tr / br / bl (line_angle reads
                # tl, tr and bl, and cut() warps in that order).
                b = np.stack([width - 1 - b[:, 1], b[:, 0]], axis=1).astype(np.float32)
                box = _order_pts(b)
            kept.append((t, sc, box))
        # the size measured the way the caller needs it: a turned line's height is the box's short side, not its length
        return text, dict(info, kept=kept, turned=_unturn_turned_letters(res))

    def _read(self, crops, detail=False):
        """The reading itself, on crops already turned the right way up."""
        bgrs = []
        for c in crops:
            w, h = c.size
            bgrs.append(None if w < MIN_CROP or h < MIN_CROP else cv2.cvtColor(np.asarray(c.convert("RGB")), cv2.COLOR_RGB2BGR))
        best = [None] * len(crops)
        tried = [set() for _ in crops]
        todo = [i for i, b in enumerate(bgrs) if b is not None]
        for up in DET_UPSCALES:
            items = []
            for i in todo:
                plan = self.det_plan(bgrs[i].shape[1], bgrs[i].shape[0], up)
                if plan not in tried[i]:
                    tried[i].add(plan)
                    items.append(i)
            if not items:
                break
            for i, r in zip(items, self._pass([bgrs[i] for i in items], up)):
                if best[i] is None or r["q"] > best[i]["q"]:
                    best[i] = r
            todo = [i for i in todo if best[i]["dropped"] or not best[i]["kept"]]
        empty = [i for i, b in enumerate(best) if b is not None and not b["kept"]]
        for i, (t, s) in zip(empty, self.recognise([bgrs[i] for i in empty]) if empty else []):
            best[i]["whole"] = True
            t = t.strip()
            if t and s >= WHOLE_SCORE:
                best[i]["kept"].append((t, s, None))
        texts = [self.joiner.join(x[0] for x in b["kept"]).strip() if b else "" for b in best]
        if detail:
            return list(zip(texts, best))
        return texts

    def __call__(self, crops, blocks=None):
        """[text per crop]; the line finder / recogniser read through `read()`, which also turns a vertical block."""
        return self.read(crops, blocks=blocks)


def _box_score(prob, pts):
    """Mean probability inside the box (PaddleOCR box_score_fast)."""
    h, w = prob.shape
    xmin = int(np.clip(np.floor(pts[:, 0].min()), 0, w - 1))
    xmax = int(np.clip(np.ceil(pts[:, 0].max()), 0, w - 1))
    ymin = int(np.clip(np.floor(pts[:, 1].min()), 0, h - 1))
    ymax = int(np.clip(np.ceil(pts[:, 1].max()), 0, h - 1))
    mask = np.zeros((ymax - ymin + 1, xmax - xmin + 1), np.uint8)
    p = pts.copy()
    p[:, 0] -= xmin
    p[:, 1] -= ymin
    cv2.fillPoly(mask, [p.round().astype(np.int32)], 1)
    return cv2.mean(prob[ymin:ymax + 1, xmin:xmax + 1], mask)[0]


def _order_pts(pts):
    """4 corner points -> (tl, tr, br, bl) float32."""
    pts = pts[np.argsort(pts[:, 0])]
    left, right = pts[:2], pts[2:]
    tl, bl = left[np.argsort(left[:, 1])]
    tr, br = right[np.argsort(right[:, 1])]
    return np.float32([tl, tr, br, bl])


def _aabb(b):
    return float(b[:, 0].min()), float(b[:, 1].min()), float(b[:, 0].max()), float(b[:, 1].max())


def line_angle(b):
    """Direction of a line box's long side in degrees, -90 < a <= 90 (0 = level, +-90 = a column; positive = falling to
    the right in image coordinates); 0.0 when the box is not at least 1.5 x as long as high (its direction is unknown)."""
    tl, tr, _, bl = np.asarray(b, np.float64)
    a, c = tr - tl, bl - tl
    la, lc = float(np.linalg.norm(a)), float(np.linalg.norm(c))
    if max(la, lc) < 1.5 * min(la, lc):
        return 0.0
    v = a if la >= lc else c
    d = math.degrees(math.atan2(float(v[1]), float(v[0])))
    if d <= -90:
        d += 180
    elif d > 90:
        d -= 180
    return round(d, 1)


def _drop_inner(lines):
    """Without the (box, kernel) pairs whose box lies mostly (>= 60 %) inside a bigger one (a stroke of a letter found again)."""
    if not lines:
        return []
    bb = np.array([_aabb(b) for b, _ in lines], np.float64)
    area = np.maximum(1e-6, (bb[:, 2] - bb[:, 0]) * (bb[:, 3] - bb[:, 1]))
    keep = []
    for i, (x0, y0, x1, y1) in enumerate(bb):   # one array step per box against all boxes
        ov = np.maximum(0.0, np.minimum(x1, bb[:, 2]) - np.maximum(x0, bb[:, 0])) \
            * np.maximum(0.0, np.minimum(y1, bb[:, 3]) - np.maximum(y0, bb[:, 1]))
        if not ((area > area[i]) & (ov >= 0.6 * area[i])).any():
            keep.append(lines[i])
    return keep


def _join_split(lines):
    """Join (box, kernel) pairs whose kernels touch vertically (gap <= SPLIT_GAP x the smaller height) and overlap
    horizontally by >= 70 % of the narrower: one line found as an upper and a lower half (stacked Hangul jamo in a hand-drawn
    font). Kernels of real neighbouring lines never touch: the line finder's kernels are shrunk text regions.
    One work list: each pair is checked against the pairs already settled (one array step); a joined pair is checked
    again as a new one. The lines not joined come first in their order, then the joined ones in the order they were made."""
    lines = list(lines)
    n = len(lines)
    if n < 2:
        return lines
    items = lines + [None] * (n - 1)                 # at most n - 1 joins
    bb = np.zeros((2 * n - 1, 4), np.float64)
    bb[:n] = [_aabb(k) for _, k in lines]
    settled = np.zeros(2 * n - 1, bool)
    todo, made = list(range(n - 1, -1, -1)), n       # popped from the end: first line first
    while todo:
        i = todo.pop()
        x0, y0, x1, y1 = bb[i]
        gap = np.maximum(bb[:, 1] - y1, y0 - bb[:, 3])
        ov = np.minimum(x1, bb[:, 2]) - np.maximum(x0, bb[:, 0])
        hit = settled & (gap <= SPLIT_GAP * np.minimum(y1 - y0, bb[:, 3] - bb[:, 1])) \
            & (ov >= 0.7 * np.minimum(x1 - x0, bb[:, 2] - bb[:, 0]))
        if not hit.any():
            settled[i] = True
            continue
        j = int(np.argmax(hit))
        settled[j] = False
        items[made] = (_union([items[j][0], items[i][0]]), _union([items[j][1], items[i][1]]))
        bb[made] = _aabb(items[made][1])
        todo.append(made)
        made += 1
    return [items[i] for i in np.flatnonzero(settled)]


def _height(b):
    return float(max(np.linalg.norm(b[0] - b[3]), np.linalg.norm(b[1] - b[2])))


def _width(b):
    return float(max(np.linalg.norm(b[0] - b[1]), np.linalg.norm(b[3] - b[2])))


def _unturn_turned_letters(res):
    """The letter size of a reading made from a crop turned a quarter turn: in the turned crop a line's height is its
    across-the-reading-direction side, so it is the box's short side. `_height` of that box as the caller holds it is the
    column's whole length (264 px for seven 34-px letters), which made every column doubtful and its letter size the length
    of the column. -> one (line height, line width) pair per kept line, in the crop's own pixels; None where the line had no
    box."""
    out = []
    for _t, _sc, box in (res[1] or {}).get("kept") or []:
        if box is None:
            out.append(None)
        else:
            b = np.asarray(box, np.float32)
            out.append((min(_height(b), _width(b)), max(_height(b), _width(b))))
    return out


DOUBT_MEAN = 0.93     # mean line score below this: a doubtful reading (clean lettering reads at 0.95 and more) …
DOUBT_MIN = 0.75      # … or a short piece (one or two lines) with a line below this
DOUBT_SHORT = 6       # a reading this short (letters / digits: a name, a shout) cannot prove itself by its LENGTH …
DOUBT_SHORT_SCORE = 0.97   # … so in the band between DOUBT_MIN and this it is read again: a confidently MISREAD short
                      # line is the worst case, because nothing looks wrong enough to repair it (a two-syllable name
                      # read as a different name). Clean short lettering scores over this and stays trusted: the suite's
                      # own cases (AMBUSH! at 0.99, 안녕하세요 at 0.97) are deliberately not doubted, and this keeps that.
                      # MissedText slice 4c: the second reading covers short lines and names too.
DOUBT_COVER = 0.55    # … or lines that cover less than this of the crop's height (lines were missed)
DOUBT_WIDE = {"en": 0.3, "ko": 0.5}   # a letter is at least this wide x its line height; narrower = stacked lines read as one


def doubtful(detail, crop_w, crop_h, lang="en"):
    """Is this reading (the `detail` of PaddleReader.read) worth a second look by the translator model? crop_w, crop_h =
    the text block's own box (without the crop's margin). Measured on a
    670-px scan of hand lettering (readings like "THLKBENK", "H", one line of three) against clean pages: True when
    nothing was read in a real box, the lines' mean score is low, a short piece has a weak line, a line box is too narrow
    for its letters (two or three lines taken as one), or the lines leave most of the crop unread."""
    if detail is None:
        return False
    kept = detail.get("kept") or []
    if not kept:
        return crop_w >= 24 and crop_h >= 14
    scores = [k[1] for k in kept]
    if sum(scores) / len(scores) < DOUBT_MEAN or (len(kept) <= 2 and min(scores) < DOUBT_MIN):
        return True
    # a short reading that is not cleanly sure: six letters or less cannot prove themselves, and a confidently misread
    # name lands just under a clean score (one wrong character is a different name). Read again — it has the picture and
    # the first reading as its hint. Short lettering read cleanly (over DOUBT_SHORT_SCORE) stays trusted.
    letters = sum(1 for c in "".join(str(k[0]) for k in kept) if c.isalnum())
    if letters <= DOUBT_SHORT and min(scores) < DOUBT_SHORT_SCORE:
        return True
    wide = DOUBT_WIDE.get(lang, 0.3)
    heights = []
    # a crop that was turned (a vertical Chinese column) is measured ACROSS its reading direction: its height is the box's
    # short side, so the narrow-line test and the height/crop comparison read the column right and not as one long line
    turned = detail.get("turned") or []
    for i, (text, _, box) in enumerate(kept):
        if box is None:
            return True                      # the whole crop read as one line: no line was found in it
        n = len("".join(text.split()))
        h, w = turned[i] if i < len(turned) and turned[i] is not None else (_height(box), _width(box))
        heights.append(h)
        if n >= 3 and w < wide * n * h:
            return True
    # a turned crop reads along its width (the column's length is the reading direction): the coverage test uses the side
    # the lines advance along, or every column reads as "lines leave most of the crop unread"
    across = crop_w if turned else crop_h
    return across > 1.8 * (sum(heights) / len(heights)) and sum(heights) < DOUBT_COVER * across

def _union(group):
    if len(group) == 1:
        return group[0]
    return _order_pts(cv2.boxPoints(cv2.minAreaRect(np.concatenate(group).astype(np.float32))))


def _tilt(lines):
    """The block's slant (radians): the median direction of the kernels at least 1.5 x as long as high (0 if none)."""
    angs = []
    for _, k in lines:
        tl, tr, _, bl = k
        if np.linalg.norm(tr - tl) >= 1.5 * np.linalg.norm(bl - tl):
            angs.append(math.atan2(float(tr[1] - tl[1]), float(tr[0] - tl[0])))
    return float(np.median(angs)) if angs else 0.0


def _rotate(pts, a):
    """Points rotated by `a` radians about the origin (image coordinates), corners re-ordered."""
    c, s = math.cos(a), math.sin(a)
    return _order_pts(pts.astype(np.float32) @ np.float32([[c, s], [-s, c]]))


def order_lines(lines, merge_gap=None, upright=False):
    """(box, kernel) pairs -> line boxes in reading order: rows top to bottom, left to right inside a row, in the block's own
    frame (a tilted block is turned upright for this: `_tilt`). Rows are made from the kernels (the unclipped boxes of tightly
    set lines overlap): a kernel joins a row when it overlaps the row's span vertically by at least half the smaller height.
    Boxes inside a bigger one are dropped; neighbours in a row whose kernels are closer than `merge_gap` x the box height
    (words of one line found apart) become one line box."""
    a = 0.0 if upright else _tilt(lines)
    if abs(a) > math.radians(2):
        out = order_lines([(_rotate(b, -a), _rotate(k, -a)) for b, k in lines], merge_gap, upright=True)
        return [_rotate(b, a) for b in out]
    merge_gap = MERGE_GAP if merge_gap is None else merge_gap
    items = sorted(_join_split(_drop_inner(lines)), key=lambda bk: float(bk[1][:, 1].mean()))
    rows = []
    for b, k in items:
        y0, y1 = float(k[:, 1].min()), float(k[:, 1].max())
        for r in rows:
            ov = min(y1, r["y1"]) - max(y0, r["y0"])
            if ov >= 0.5 * min(y1 - y0, r["y1"] - r["y0"]):
                r["items"].append((b, k))
                r["y0"], r["y1"] = min(r["y0"], y0), max(r["y1"], y1)
                break
        else:
            rows.append({"y0": y0, "y1": y1, "items": [(b, k)]})
    rows.sort(key=lambda r: (r["y0"] + r["y1"]) / 2)
    out = []
    for r in rows:
        its = sorted(r["items"], key=lambda bk: float(bk[1][:, 0].min()))
        cur = [its[0]]
        for b, k in its[1:]:
            gap = float(k[:, 0].min()) - max(float(x[1][:, 0].max()) for x in cur)
            if merge_gap and gap < merge_gap * min(_height(b), _height(cur[-1][0])):
                cur.append((b, k))
            else:
                out.append(_union([x[0] for x in cur]))
                cur = [(b, k)]
        out.append(_union([x[0] for x in cur]))
    return out
