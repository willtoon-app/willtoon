# SPDX-License-Identifier: AGPL-3.0-only
"""OCR engines (docs/CONTRACT.md §4.1). Each engine: `installed(models_dir) -> bool`, `load(models_dir) -> reader` where
`reader(crops, blocks) -> list of str` (one reading per PIL crop; `blocks` = the matching block dicts: kind, bbox, vertical).

  manga-ocr  kha-white/manga-ocr-base (Apache-2.0): Japanese manga lettering, vertical and horizontal
  paddle-ko  PaddleOCR (Apache-2.0) ONNX, line finder PP-OCRv5_mobile_det (models/ocr/paddle-det/) + recogniser
             korean_PP-OCRv5_mobile_rec (models/ocr/paddle-ko/): Korean, horizontal lines (worker/paddle_ocr.py)
  paddle-en  the same line finder + PP-OCRv6_small_rec (models/ocr/paddle-en/): English (and other Latin-script) lettering;
             its dictionary of 18,708 characters holds the Spanish, Portuguese and German letters and the common Han
             characters of both Chinese scripts, so it reads es / pt / de / zh-hans / zh-hant too. It lacks ¡, ẞ and „:
             those are dropped from the reading (¡Qué frío hace! reads Qué frío hace!), and the target's polish puts its own
             marks in
  paddle-ru  the same line finder + a Cyrillic (East-Slavic) recogniser (models/ocr/paddle-ru/): Russian. Its two files
             are in the manifest (tools/models.json) and the installer fetches them; a machine without them skips this
             engine (installed() false) and SOURCES["ru"].ocr falls to vlm, which reads Russian pages with the translator
             model
  paddle-latin  the same line finder + latin_PP-OCRv5_mobile_rec (models/ocr/paddle-latin/): the Latin letters of the
             European languages (772 characters, the Polish ą ę ł ń ś ź ż among them); no Vietnamese tone letters, no ¡
  paddle-cyr the same line finder + cyrillic_PP-OCRv5_mobile_rec (models/ocr/paddle-cyr/): Cyrillic (850 characters,
             the Ukrainian і ї є ґ among them)
  vlm        no local reading: every crop reads "" and the server reads the blocks with the translator model
Which engine reads which source, and in what order, is each source's `ocr` chain (langs.SOURCES): an engine whose files
are missing skips itself, so a chain falls to the next one (and at last to vlm).
The paddle engines run on onnxruntime (CUDA when onnxruntime offers it, else CPU); their lines are joined with the source
language's joiner (langs.SOURCES[src].joiner). Heavy imports (torch, onnxruntime, cv2) happen in `load` only.
"""
import os
import re

from .. import langs
from .common import device


def engine_dir(models_dir, name):
    """Folder of a further OCR engine: <models>/ocr/<engine>/."""
    return os.path.join(models_dir, "ocr", name)


class MangaOCR:
    """manga-ocr (kha-white, Apache-2.0), same pre/post-processing as its package (the full-width post-processing is this
    engine's own: manga-ocr reads Japanese)."""

    def __init__(self, path):
        import torch
        from transformers import AutoTokenizer, VisionEncoderDecoderModel, ViTImageProcessor
        self.dev = device()
        self.proc = ViTImageProcessor.from_pretrained(path)
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = VisionEncoderDecoderModel.from_pretrained(path).to(self.dev).eval()
        if self.dev == "cuda":
            self.model = self.model.half()
        self.torch = torch

    def __call__(self, crops, blocks=None, batch=16):
        import jaconv
        out = []
        for i in range(0, len(crops), batch):
            ims = [c.convert("L").convert("RGB") for c in crops[i:i + batch]]
            x = self.proc(ims, return_tensors="pt").pixel_values.to(self.dev)
            if self.dev == "cuda":
                x = x.half()
            with self.torch.no_grad():
                ids = self.model.generate(x, max_length=300)
            for seq in ids:
                t = self.tok.decode(seq, skip_special_tokens=True)
                t = "".join(t.split()).replace("…", "...")
                t = re.sub("[・.]{2,}", lambda m: (m.end() - m.start()) * ".", t)
                out.append(jaconv.h2z(t, ascii=True, digit=True))
        return out


class _MangaOcrEngine:
    name = "manga-ocr"

    @staticmethod
    def path(models_dir):
        return os.path.join(models_dir, "manga-ocr-base")

    def installed(self, models_dir):
        return os.path.isfile(os.path.join(self.path(models_dir), "config.json"))

    def load(self, models_dir):
        return MangaOCR(self.path(models_dir))


class ModelMissing(NotImplementedError):
    """`load` of an engine whose model files are not there (a NotImplementedError, as the reserved engines raised before)."""


class _PaddleEngine:
    """PaddleOCR ONNX engine: <models>/ocr/<name>/inference.{onnx,yml} (recogniser) + <models>/ocr/paddle-det/inference.onnx
    (+ .yml, the shared line finder)."""
    DET = "paddle-det"

    def __init__(self, name, lang):
        self.name, self.lang = name, lang

    def files(self, models_dir):
        rec, det = engine_dir(models_dir, self.name), engine_dir(models_dir, self.DET)
        return [os.path.join(rec, "inference.onnx"), os.path.join(rec, "inference.yml"),
                os.path.join(det, "inference.onnx"), os.path.join(det, "inference.yml")]

    def installed(self, models_dir):
        return all(os.path.isfile(f) for f in self.files(models_dir))

    def load(self, models_dir):
        missing = [f for f in self.files(models_dir) if not os.path.isfile(f)]
        if missing:
            raise ModelMissing(f"OCR engine {self.name!r} is not installed: missing {', '.join(missing)}")
        from .paddle_ocr import PaddleReader
        # The joiner is the PROJECT's source, not the engine's own language: paddle-en serves English (spaced) and both
        # Chinese scripts (unspaced) alike. `load` has no project, so the engine starts with " " and `set_joiner` puts the
        # project's own in place before it reads (detect.detect), which is what paddle_ocr's caller has always named.
        return PaddleReader(engine_dir(models_dir, self.DET), engine_dir(models_dir, self.name),
                            joiner=langs.source(self.lang).joiner)


class _VlmEngine:
    """No local reading: the server reads the blocks with the translator model (layout `ocr_pending`)."""
    name = "vlm"

    def installed(self, models_dir):
        return True

    def load(self, models_dir):
        return lambda crops, blocks=None: ["" for _ in crops]


ENGINES = {"manga-ocr": _MangaOcrEngine(), "paddle-ko": _PaddleEngine("paddle-ko", "ko"),
           "paddle-en": _PaddleEngine("paddle-en", "en"), "paddle-ru": _PaddleEngine("paddle-ru", "ru"),
           "paddle-latin": _PaddleEngine("paddle-latin", "en"), "paddle-cyr": _PaddleEngine("paddle-cyr", "ru"),
           "vlm": _VlmEngine()}


def installed(models_dir):
    """{engine: installed?} (for GET /api/info)."""
    return {k: bool(e.installed(models_dir)) for k, e in ENGINES.items()}


def pick(src, wanted, models_dir):
    """`wanted` if it is installed, else the first installed engine of SOURCES[src].ocr (vlm is always installed)."""
    if wanted in ENGINES and ENGINES[wanted].installed(models_dir):
        return wanted
    for k in langs.source(src).ocr:
        if k in ENGINES and ENGINES[k].installed(models_dir):
            return k
    return "vlm"


def load(name, models_dir):
    return ENGINES[name].load(models_dir)
