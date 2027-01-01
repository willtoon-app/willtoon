# SPDX-License-Identifier: AGPL-3.0-only
"""Shared helpers of the worker stages: progress events, JSON files, page listing, pictures, device, models folder, and the
two rules every stage uses (`keep_of`, `dilate`)."""
import io
import json
import os
import zlib

import numpy as np
from PIL import Image

from .. import art_text, pageformats

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
PAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".avif")
# characters that are not "real letters" when counting a reading's length (Japanese and Latin punctuation, brackets, space)
PUNCT = "．.・…‥、。，,!！?？ー―~〜「」『』()（） "


def models_dir():
    """The models folder: env TRANSAPP_MODELS, else <repo>/models."""
    return os.path.abspath(os.environ.get("TRANSAPP_MODELS") or os.path.join(REPO, "models"))


def emit(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())   # a whole file or none: a crash after the replace must not leave an empty one
    os.replace(tmp, path)


# Pillow picks a picture's format from the file name, and a temporary name has no useful one: the formats the worker writes,
# by the extension it writes them under. PNG is what a page, a mask and a lettered page are; the rest is here so the helper
# never has to guess from ".tmp".
_SAVE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP", ".bmp": "BMP", ".gif": "GIF", ".avif": "AVIF"}


class PictureFault(RuntimeError):
    """A picture the worker wrote does not open whole, or not at the size it must have (check_picture)."""


def check_picture(path, size):
    """The PNG at `path` must open and decode whole at exactly `size` (w, h): its size; a plain still PNG (not
    interlaced, a row layout Pillow reads); every chunk's checksum up to the end chunk (Pillow's verify: a cut or
    changed file); every row there, each with a row filter, and no picture data past the last one (draw._read_rows, the
    check of a drawing layer: Pillow's own decode takes a stream that ends early and leaves the missing rows black);
    then the whole picture decoded (load). -> None, or raises PictureFault saying what is wrong in a few words (no path,
    nothing of the picture). A zero-byte file, a cut one, one of another size or one the decoder refuses for any other
    reason are all refused alike."""
    from .. import draw   # noqa: PLC0415  (its PNG row reader)
    w, h = int(size[0]), int(size[1])
    try:
        with open(path, "rb") as f:
            data = f.read()
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            if tuple(im.size) != (w, h):
                raise PictureFault(f"is {im.size[0]} x {im.size[1]} pixels, its page {w} x {h}")
            bits = draw._RAW_BITS.get(im.png.im_rawmode)
            if bits is None or im.info.get("interlace") or getattr(im.png, "im_n_frames", None) is not None:
                raise PictureFault("is not a plain PNG picture")
            im.verify()
        if draw._read_rows(data, (w * bits + 7) // 8, h)[1]:
            raise PictureFault("has picture data past its last row")
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            im.load()
    except PictureFault:
        raise
    except Exception as e:   # noqa: BLE001  (Pillow: OSError, SyntaxError, ValueError, ...; draw._Damaged: a row)
        raise PictureFault(f"does not open whole ({type(e).__name__.strip('_')})") from None


def save_picture(im, path, check_size=None, **save_kw):
    """`im` written at its final `path`, whole or not at all: saved to `<path>.tmp` in the same folder (the format given
    explicitly, since Pillow reads it from the name and the temporary name has none), flushed and fsynced, then moved onto
    `path` with one os.replace (atomic on one filesystem). On any error the temporary file is removed and the error
    re-raised, so a failed write leaves the old file as it was and no litter.

    The worker's page files go through this: a crash, a kill or a full disk in the middle of a write used to leave a
    truncated `clean/<page>.png` / `out/<page>.png` / `masks/<page>_text.png` that the next run took as done, and the
    reader and the export then showed a broken page.

    check_size = (w, h): the written file is read back first (check_picture) and only a picture that opens whole at that
    size gets its name; else PictureFault, as any other failed write. A lettered page goes through this with its source
    page's size: a picture that would not open, or not at that size, is never there under the page's name, so nothing
    can show it, send it or count it (the hosted job sends and bills lettered pictures while the run goes on), and the
    page is a lettering failure like any other (the refund policy's failed page: failed on our side, never charged)."""
    fmt = _SAVE_FORMATS.get(os.path.splitext(path)[1].lower())
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        kw = dict(save_kw)
        if fmt and "format" not in kw:
            kw["format"] = fmt
        if kw.get("format") == "PNG" and getattr(im, "mode", "") == "RGB":   # (zlib's run-length mode: a third of the time, 2 % more bytes)
            kw.setdefault("compress_type", zlib.Z_RLE)
        with open(tmp, "wb") as f:
            im.save(f, **kw)
            f.flush()
            os.fsync(f.fileno())
        if check_size is not None:
            check_picture(tmp, check_size)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def job_options(job):
    """The project's options (job.json), with src / dst filled in (default ja -> ko). A src must be one of the languages a
    project is READ in (SRC_LANGS); a dst one of the target languages (LANGS)."""
    from .. import langs
    opts = dict((read_json(os.path.join(job, "job.json"), {}) or {}).get("options") or {})
    if opts.get("src") not in langs.SRC_LANGS:
        opts["src"] = langs.DEFAULT_SRC
    if opts.get("dst") not in langs.LANGS:
        opts["dst"] = langs.DEFAULT_DST
    return opts


def pages_of(job, names):
    src = os.path.join(job, "src")
    allp = sorted(os.path.splitext(f)[0] for f in os.listdir(src) if f.lower().endswith(PAGE_EXT))
    return [p for p in allp if not names or p in names]


def src_path(job, page):
    src = os.path.join(job, "src")
    for f in os.listdir(src):
        if os.path.splitext(f)[0] == page and f.lower().endswith(PAGE_EXT):
            return os.path.join(src, f)
    raise FileNotFoundError(page)


def max_page_mp():
    """How many megapixels a page may have, as the server configured it (limits.max_page_mp, passed as
    TRANSAPP_MAX_PAGE_MP; 64 by default, the same as transapp/download.py)."""
    try:
        return float(os.environ.get("TRANSAPP_MAX_PAGE_MP") or 64)
    except ValueError:
        return 64.0


def quiet_threads(so=None):
    """gpu.quiet_threads (passed as TRANSAPP_GPU_QUIET_THREADS; ⚡ measured on real pages) -> True when on.
    With `so` (an onnxruntime SessionOptions) the switch is applied to it: the session's threads sleep while they have
    no work instead of waiting actively for the next piece (onnxruntime's default, "spinning"). The numbers a session
    gives are the same either way (the same work on the same threads; measured value by value on 7 pages); only the
    waiting changes. Measured on a whole-page read with 4 threads: half the processor seconds (48 against 97) and no
    more wall time (13.5 against 17.6 s on a busy 8-core machine); in the hosted container (18 cores shown, free)
    the Korean reading of 7 pages used 130 -> 75 processor seconds and ended about 4 s later (19 against 15 s) —
    where the processor is billed by use, or shared with other work, the active waiting is paid for nothing."""
    on = str(os.environ.get("TRANSAPP_GPU_QUIET_THREADS") or "").strip().lower() in ("1", "true", "yes", "on")
    if on and so is not None:
        so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return on


GPU_PAGE_MP = 64.0   # limits.gpu_page_mp's default (transapp/config.py)


def gpu_page_mp():
    """The most megapixels a page is given to the layout model with (limits.gpu_page_mp, passed as TRANSAPP_GPU_PAGE_MP;
    64 by default, the same as limits.max_page_mp): a bigger page is scaled down to this size for the model and its finds
    scaled back (detect.layout_items). A malformed or non-positive setting gives the default, never no bound."""
    try:
        v = float(os.environ.get("TRANSAPP_GPU_PAGE_MP") or GPU_PAGE_MP)
    except ValueError:
        return GPU_PAGE_MP
    return v if v > 0 else GPU_PAGE_MP


def load_rgb(path):
    """The page as an RGB picture. A page over the pixel limit is refused before it is decoded: the upload already refuses
    one, but a file put into a project's folder by hand would otherwise have the GPU ask for gigabytes (the same rule as
    transapp/download.py's check_picture, in a sentence a client may read)."""
    try:
        im = pageformats.open_page(path)   # the formats a page may be in: an EPS named .png never reaches Ghostscript
    except Image.UnidentifiedImageError:
        raise ValueError(f"{os.path.basename(str(path))} is not a picture file") from None
    except Image.DecompressionBombError:
        raise ValueError(_too_many_pixels(path)) from None
    w, h = im.size
    mp = max_page_mp()
    if w * h > mp * 1000000:
        im.close()
        raise ValueError(_too_many_pixels(path, mp))
    if im.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        # 16-bit grey (a page of a project made before the import decoded such pages): scaled to 8 bits; Pillow's own
        # convert clips every value over 255 to white
        import numpy as np
        a = np.clip(np.asarray(im), 0, 65535).astype(np.uint32)
        im = Image.fromarray(((a * 255 + 32767) // 65535).astype(np.uint8), "L")
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im)
    return im.convert("RGB")


def _too_many_pixels(path, mp=None):
    """The page sentence of transapp/download.py too_many_pixels, named by the file."""
    name = os.path.basename(str(path))
    if mp is None:
        mp = max_page_mp()
    return f"{name} has too many pixels: a page may have at most {mp:g} megapixels (cut a long strip into parts)"


def device():
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def dilate(mask, r):
    """`mask` grown by a disc of `r` px. Only the window round what is set is worked on, r wider: the same pixels (nothing outside a
    picture counts), and one text on a long strip no longer costs the whole strip (0.86 s a call at 800 x 15000, many calls a text)."""
    import cv2
    if r <= 0:
        return mask
    k, m = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)), mask.astype(np.uint8)
    if m.ndim != 2:
        return cv2.dilate(m, k) > 0
    x, y, w, h = cv2.boundingRect(m)
    out = np.zeros(m.shape, bool)
    if w:
        z = np.s_[max(0, y - r):y + h + r, max(0, x - r):x + w + r]
        out[z] = cv2.dilate(m[z], k) > 0
    return out


def keep_of(u, t, opts):
    """A piece keeps its original lettering (not erased, not lettered): the page's choice, else the one a person made for
    the piece (translate.chosen: a page whose lines are not there yet), else sound effects while the
    project's `sfx` option is off, unsure pieces (see detect), and with 🖼 "speech bubbles and narration only" every piece
    off a balloon that is not narration on a plain ground (transapp/art_text.py). A number, an address or a sign alone stays too, and words
    that are in the target language already."""
    t = t or {}
    if "keep" in t:
        return bool(t["keep"])
    if isinstance(u.get("keep"), bool):
        return u["keep"]
    return art_text.same(u, opts) or art_text.left(u, opts) or (u["kind"] == "sfx" and not opts.get("sfx")) or bool(u.get("low"))


def trans_text(t):
    """The translation of one `trans` unit: key `tr`, else the Manga tab's old key `ko`."""
    t = t or {}
    return t["tr"] if "tr" in t else t.get("ko")
