# SPDX-License-Identifier: AGPL-3.0-only
"""Big pages and the graphics card (transapp/worker/detect.py layout_items, layout_size, page_mask, KeptMasks;
limits.gpu_page_mp in transapp/config.py, passed to the worker as TRANSAPP_GPU_PAGE_MP).

A page over limits.gpu_page_mp reaches the layout model scaled down to that size and its finds come back in the page's
own pixels (boxes scaled, masks at the page's full size); a page within it reaches the model as it is, the same picture,
and its boxes are the model's own numbers. The post-process keeps the masks at the model's own resolution and gives the
same boxes, scores and masks as the package's own one. A stand-in model, no graphics card, made-up pictures. Run:
python tests/test_worker_bigpage.py"""
import os
import sys
import tomllib
import types

os.environ["CUDA_VISIBLE_DEVICES"] = ""   # never the graphics card in a test
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pagekit import Checker  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
import numpy as np  # noqa: E402
import torch  # noqa: E402
from PIL import Image  # noqa: E402

from transapp import config, jobs  # noqa: E402
from transapp.worker import common  # noqa: E402
from transapp.worker import detect as dt  # noqa: E402

check = Checker()
G = 64   # the stand-in model's mask grid (the real one's is its own resolution, whatever the page's size)
# made-up finds in the picture's own share (x0, y0, x1, y1), class id, score
FINDS = [((0.10, 0.10, 0.40, 0.30), 0, 0.90),    # text
         ((0.30, 0.30, 0.50, 0.50), 2, 0.20),    # under predict's own threshold (0.25): never a find
         ((0.50, 0.50, 0.90, 0.90), 2, 0.80),    # bubble
         ((0.05, 0.60, 0.45, 0.95), 3, 0.70),    # panel
         ((0.20, 0.40, 0.30, 0.45), 3, 0.30),    # a panel under its threshold (0.4): left out
         ((0.60, 0.05, 0.6005, 0.40), 1, 0.90),  # a sound effect under 3 px wide: left out
         ((0.70, 0.20, 1.20, 0.35), 0, 0.60)]    # a text reaching past the edge: cut at the page


class StandIn:
    """Stands in for the layout model: remembers each picture it is given, returns FINDS in that picture's pixels and
    each find's mask as logits on a G x G grid over the picture (+5 inside its box, -5 outside), like the post-process."""

    def __init__(self, bool_masks=False, no_masks=False, kept=False):
        self.got, self.bool_masks, self.no_masks = [], bool_masks, no_masks
        # kept=True: like RF-DETR with KeptMasks, the logits of every find stay in the post-process and predict's finds
        # (those scoring over the threshold) come without masks
        self.model = types.SimpleNamespace(postprocess=dt.KeptMasks(None, len(FINDS))) if kept else None

    def predict(self, im, threshold=0.5):
        self.got.append(im)
        w, h = im.size
        c = (np.arange(G) + 0.5) / G
        if self.model is not None:
            grid = [np.where((c[:, None] >= y0) & (c[:, None] <= y1) & (c[None, :] >= x0) & (c[None, :] <= x1), 5.0, -5.0)
                    for (x0, y0, x1, y1), _, _ in FINDS]
            post = self.model.postprocess
            post.logits = [torch.tensor(np.array(grid), dtype=torch.float32)]
            post.scores = [torch.tensor([s for _, _, s in FINDS])]
        xyxy, conf, cls, masks = [], [], [], []
        for (x0, y0, x1, y1), k, s in FINDS:
            if s <= threshold:
                continue
            xyxy.append([x0 * w, y0 * h, x1 * w, y1 * h])
            conf.append(s)
            cls.append(k)
            inside = (c[:, None] >= y0) & (c[:, None] <= y1) & (c[None, :] >= x0) & (c[None, :] <= x1)
            if self.bool_masks:   # a yes / no mask at the picture's own size (an older post-process)
                ys, xs = (np.arange(h) + 0.5) / h, (np.arange(w) + 0.5) / w
                masks.append((ys[:, None] >= y0) & (ys[:, None] <= y1) & (xs[None, :] >= x0) & (xs[None, :] <= x1))
            else:
                masks.append(np.where(inside, 5.0, -5.0).astype(np.float32))
        return Finds(np.array(xyxy, np.float32), np.array(conf, np.float32), np.array(cls),
                     None if self.no_masks or self.model is not None else np.array(masks))


class Finds:
    """What the model's predict gives (the parts detect reads of supervision's Detections)."""

    def __init__(self, xyxy, confidence, class_id, mask):
        self.xyxy, self.confidence, self.class_id, self.mask = xyxy, confidence, class_id, mask

    def __len__(self):
        return len(self.xyxy)


def page(w, h):
    rnd = np.random.default_rng(w * 7 + h)
    return Image.fromarray(rnd.integers(0, 256, (h, w, 3), dtype=np.uint8))


def mask_box(m):
    ys, xs = np.nonzero(m)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1) if len(xs) else None


def near(a, b, tol):
    return a is not None and all(abs(p - q) <= tol for p, q in zip(a, b))


# ---------------------------------------------------------------- the limit: config, worker environment, worker
check(config.DEFAULTS["limits"]["gpu_page_mp"] == 64, "limits.gpu_page_mp is 64 by default")
check(config.gpu_page_mp() == 64 and config.gpu_page_mp({}) == 64, "config.gpu_page_mp: 64 without a config")
check(config.gpu_page_mp({"limits": {"gpu_page_mp": 9}}) == 9, "config.gpu_page_mp reads limits.gpu_page_mp")
check(all(config.gpu_page_mp({"limits": {"gpu_page_mp": v}}) == 64 for v in ("many", -4, 0, None, [3])),
      "a malformed, zero or negative value gives the default, never no bound")
with open(os.path.join(REPO, "config.example.toml"), "rb") as f:
    ex = tomllib.load(f)
check((ex.get("limits") or {}).get("gpu_page_mp") == 64, "config.example.toml names limits.gpu_page_mp = 64")
check(config.gpu_page_mp(config.load(os.path.join(REPO, "config.example.toml"), secrets=False)) == 64,
      "…and the loaded example config gives 64")

fake = types.SimpleNamespace(cfg={"paths": {}, "limits": {"gpu_page_mp": 9}}, mp=64.0)
check(jobs.Jobs._worker_env(fake)["TRANSAPP_GPU_PAGE_MP"] == "9", "the server passes the limit to the worker")
fake = types.SimpleNamespace(cfg={"paths": {}}, mp=64.0)
check(jobs.Jobs._worker_env(fake)["TRANSAPP_GPU_PAGE_MP"] == "64", "…64 when the config leaves it out")

os.environ.pop("TRANSAPP_GPU_PAGE_MP", None)
check(common.gpu_page_mp() == 64, "the worker: 64 without the variable")
os.environ["TRANSAPP_GPU_PAGE_MP"] = "2.5"
check(common.gpu_page_mp() == 2.5, "the worker reads TRANSAPP_GPU_PAGE_MP")
for bad in ("lots", "0", "-1", "nan"):
    os.environ["TRANSAPP_GPU_PAGE_MP"] = bad
    check(common.gpu_page_mp() == 64, f"the worker: {bad!r} gives 64, never no bound")
os.environ.pop("TRANSAPP_GPU_PAGE_MP", None)

# ---------------------------------------------------------------- the working size
check(dt.layout_size(4000, 4000, 16) == (4000, 4000), "a page of exactly the limit keeps its size")
check(dt.layout_size(3000, 4300, 16) == (3000, 4300), "a 13 MP page within 16 keeps its size")
for W, H, mp in ((8000, 8000, 16), (4000, 5657, 9), (800, 80000, 16), (6000, 9000, 4)):
    w, h = dt.layout_size(W, H, mp)
    check(w * h <= mp * 1e6 and w * h > 0.99 * mp * 1e6 and abs(w / h - W / H) < 0.01 * W / H,
          f"{W} x {H} at {mp} MP: given at {w} x {h} (at most the limit, sides in the page's ratio)")

# ---------------------------------------------------------------- a page within the limit: as it is
im = page(400, 300)
model = StandIn()
items = dt.layout_items(model, im, mp=1)
check(len(model.got) == 1 and model.got[0] is im, "within the limit the model gets the page itself")
check(model.got[0].tobytes() == im.tobytes() and model.got[0].size == (400, 300), "…byte for byte, at its own size")
kinds = [(x["cls"], x["score"]) for x in items]
check([k for k, _ in kinds] == ["text", "bubble", "panel", "text"],
      f"a find under its class's threshold and one under 3 px are left out ({kinds})")
FINDS.append(((0.10, 0.40, 0.30, 0.55), 2, 0.34))    # a bubble the model is not sure of
faint = []
sure = dt.layout_items(StandIn(), im, mp=1, faint=faint)
check([(x["cls"], x["score"]) for x in sure] == kinds and [(x["cls"], round(x["score"], 2)) for x in faint] == [("bubble", 0.34)]
      and faint[0]["mask"].shape == (300, 400), f"a bubble under its threshold goes to `faint` only, with its mask ({faint and faint[0]['score']})")
check([(x["cls"], x["score"]) for x in dt.layout_items(StandIn(), im, mp=1)] == kinds, "...and is left out where nobody asks for it")
FINDS.pop()
raw = model.predict(im, threshold=0.25)
check(items[0]["bbox"] == [float(v) for v in raw.xyxy[0]], "…the boxes are the model's own numbers")
check(items[3]["bbox"][2] == 400.0, f"a box past the page's edge is cut at it ({items[3]['bbox']})")
check(all(x["mask"].shape == (300, 400) and x["mask"].dtype == bool for x in items), "masks at the page's size, yes / no")
check(near(mask_box(items[0]["mask"]), (40, 30, 160, 90), 400 / G + 1),
      f"the text's mask lies on its box ({mask_box(items[0]['mask'])})")

# ---------------------------------------------------------------- a page over the limit: scaled for the model, back after
im = page(2000, 1500)
model = StandIn()
items = dt.layout_items(model, im, mp=0.75)
got = model.got[0]
check(got.size == (1000, 750) and got.size[0] * got.size[1] <= 0.75e6, f"over the limit the model gets {got.size}")
check(im.size == (2000, 1500), "…the page itself keeps its size")
check([x["cls"] for x in items] == ["text", "bubble", "panel", "text"], "…the same finds are kept")
check(near(items[0]["bbox"], (200, 150, 800, 450), 0.01) and near(items[1]["bbox"], (1000, 750, 1800, 1350), 0.01),
      f"…boxes scaled back to the page's pixels ({items[0]['bbox']}, {items[1]['bbox']})")
check(items[3]["bbox"][2] == 2000.0, "…a box past the edge is cut at the page's edge, not the smaller picture's")
check(all(x["mask"].shape == (1500, 2000) for x in items), "…masks at the page's full size")
check(near(mask_box(items[1]["mask"]), (1000, 750, 1800, 1350), 2000 / G + 1),
      f"…the bubble's mask lies on its box at full size ({mask_box(items[1]['mask'])})")
check(near(mask_box(items[2]["mask"]), (100, 900, 900, 1425), 2000 / G + 1),
      f"…and the panel's ({mask_box(items[2]['mask'])})")

# the limit from the worker's environment when none is given
os.environ["TRANSAPP_GPU_PAGE_MP"] = "0.5"
model = StandIn()
dt.layout_items(model, im)
w, h = model.got[0].size
check(w * h <= 0.5e6 and (w, h) == dt.layout_size(2000, 1500, 0.5), f"the limit comes from TRANSAPP_GPU_PAGE_MP ({w} x {h})")
os.environ.pop("TRANSAPP_GPU_PAGE_MP", None)
model = StandIn()
dt.layout_items(model, page(1200, 900))
check(model.got[0].size == (1200, 900), "…and by default (64) a 1 MP page goes as it is")
check(dt.layout_size(8000, 8000) == (8000, 8000) and dt.layout_size(800, 80000) == (800, 80000),
      "by default every page the upload takes (at most 64 MP) reaches the model at its own size")
w, h = dt.layout_size(9000, 9000)
check(w * h <= 64e6 and w == h, f"…and a bigger one (a raised max_page_mp) is scaled to 64 MP ({w} x {h})")

# a yes / no mask at the smaller picture's size (an older post-process) is scaled up to the page
model = StandIn(bool_masks=True)
items = dt.layout_items(model, im, mp=0.75)
check(all(x["mask"].shape == (1500, 2000) and x["mask"].dtype == bool for x in items), "a yes / no mask is scaled to the page")
check(near(mask_box(items[0]["mask"]), (200, 150, 800, 450), 2), f"…and lies on its box ({mask_box(items[0]['mask'])})")
model = StandIn(no_masks=True)
check(all(x["mask"] is None for x in dt.layout_items(model, im, mp=0.75)), "no masks from the model: None, as before")

# the masks kept in the post-process (KeptMasks): those of predict's finds, in their order, each on its own box
model = StandIn(kept=True)
items = dt.layout_items(model, im, mp=0.75)
check([x["cls"] for x in items] == ["text", "bubble", "panel", "text"], "kept masks: the same finds")
check(all(x["mask"].shape == (1500, 2000) for x in items), "…their masks at the page's full size")
check(near(mask_box(items[0]["mask"]), (200, 150, 800, 450), 2000 / G + 1)
      and near(mask_box(items[1]["mask"]), (1000, 750, 1800, 1350), 2000 / G + 1)
      and near(mask_box(items[2]["mask"]), (100, 900, 900, 1425), 2000 / G + 1),
      "…each on its own find's box (the find under its threshold, left out by predict, skipped in the masks too)")
check(model.model.postprocess.logits is None and model.model.postprocess.scores is None,
      "…and the post-process lets go of them once taken")
post = dt.KeptMasks(None, 3)
post.logits, post.scores = [torch.zeros(3, 4, 4)], [torch.tensor([0.9, 0.1, 0.8])]
try:
    post.take(0.25, 3)
    msg = "taken"
except RuntimeError as e:
    msg = str(e)
check(msg == "the layout model's masks do not match its finds (2 for 3)", f"masks that do not match the finds: an error ({msg})")
check(dt.KeptMasks(None, 3).take(0.25, 0) is None, "nothing stored: None")

# ---------------------------------------------------------------- the post-process: the package's own results
try:
    from rfdetr.models.postprocess import PostProcess
except ImportError:   # the worker's own environment has it; a server-only one may not
    PostProcess = None
if PostProcess is None:
    check(True, "(rfdetr is not installed here: the post-process comparison is left out)")
else:
    gen = torch.Generator().manual_seed(5)
    out = {"pred_logits": torch.randn(1, 30, 4, generator=gen), "pred_boxes": torch.rand(1, 30, 4, generator=gen) * 0.5 + 0.2,
           "pred_masks": torch.randn(1, 30, 24, 24, generator=gen)}
    sizes = torch.tensor([[150, 210]])
    own = PostProcess(num_select=8)(out, sizes)[0]
    seen = []

    class Post:
        num_select = 8

        def __call__(self, outputs, target_sizes):
            seen.append(sorted(outputs))
            return PostProcess(num_select=8)(outputs, target_sizes)

    kp = dt.KeptMasks(Post(), 8)
    kept = kp(out, target_sizes=sizes)[0]
    check(seen == [["pred_boxes", "pred_logits"]], f"the package's post-process is called without the masks ({seen})")
    check(torch.equal(own["boxes"], kept["boxes"]) and torch.equal(own["scores"], kept["scores"])
          and torch.equal(own["labels"], kept["labels"]), "…the same boxes, scores and classes as its own")
    check("masks" not in kept, "…no masks in its results (supervision gets none: they stay in the post-process)")
    keep = own["scores"] > 0.4
    lg = kp.take(0.4, int(keep.sum()))
    check(lg.shape == (int(keep.sum()), 24, 24), f"…the masks of the finds over the threshold, at the model's resolution {lg.shape}")
    want = own["masks"][keep]
    same = all(np.array_equal(dt.page_mask(lg[i], 210, 150), want[i, 0].numpy()) for i in range(len(lg)))
    check(same and len(lg) > 0, "…and each mask made at the page's size is the package's own, pixel for pixel")

check.done()
