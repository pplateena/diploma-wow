"""Frozen DINOv2 + nearest-centroid ring detector (PROJECT.md Phase 5,
compressed - see docs/devlog.md 2026-08-07: classical CV (`baseline_cv.py`)
hit a real ceiling, the DINOv2 domain-gap sanity check passed, this is the
first real detector built on top of that).

No training loop (yet) - a positive/negative centroid, fit once from the
manually-labeled gold crops (`scripts/fit_dino_centroids.py`), is the
simplest possible classifier over frozen features and directly reuses the
sanity check's validated approach, extended from "classify a given crop"
to "localize within a whole frame" via DINOv2's native patch grid (one
forward pass per frame, not a sliding window).

The image processor's default center-crop (resize shortest side to 256,
crop to 224x224) would silently discard most of a ~1.79-aspect gameplay
frame's width - checked this empirically before using it (a naive
center-crop badly clips a wide frame, missing off-center rings entirely).
`do_center_crop=False` with an explicit non-square `size` avoids that;
measured cost is not meaningfully higher than the (badly-cropped) default
at this scale, so there's no real tradeoff to make.

Measured CPU cost: ~0.9-1.1s/frame regardless of grid resolution tested
(256-720 patch tokens) on this machine - DINOv2-small forward inference is
the bottleneck, not preprocessing or grid size. GPU (this machine has an
RTX 3070) measured at ~10ms/frame for the same config - ~90-100x faster,
checked empirically (docs/devlog.md, 2026-08-08) before relying on it, not
assumed. `DinoRingDetector`/`fit_dino_centroids.py` auto-select CUDA when
`torch.cuda.is_available()`, falling back to CPU otherwise - callers doing
a dense full-episode sweep on CPU should still subsample (see
--detector-stride in scripts/view_episode.py / scripts/replay.py); on GPU
it's rarely necessary.
"""
from __future__ import annotations

import math
from time import perf_counter

import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, AutoModel

from mountnav.schemas import Frame, Perception

MODEL_NAME = "facebook/dinov2-small"
PATCH_SIZE_PX = 14
DEFAULT_GRID_TARGET = (252, 448)  # (height, width), both multiples of 14; ~1.78 aspect
# NOTE (2026-08-21): every sweep below was run against a "gold-only"-
# filtered label subset that turned out to be wrong - see the removed
# `GOLD_HUE_MAX`/`gold_only_labels` note further down. `DinoRingDetector`
# is superseded (TrainedHeadDetector, then YOLO - see docs/devlog.md) and
# these numbers haven't been re-swept against the full, correctly-filtered
# label set; treat them as historical, not re-validated.
# Re-swept 2026-08-16 against clean gold-only ground truth across 3
# episodes (the 2026-08-08 sweep that picked 0.2 was contaminated - it
# scored blue/next-checkpoint ring labels as if they were gold, see
# `gold_only_labels`). 0.25 minimizes size error (32.5px mean vs. 56.2px
# at the old 0.2 under clean scoring) while position error stays within
# the flat 0.0-0.25 score_threshold plateau (n_missed=0 throughout -
# scripts/sweep_dino_thresholds.py).
DEFAULT_REGION_THRESHOLD = 0.25
# Re-swept 2026-08-18 with much more real data (45 gold / 56 no-ring
# labels across 17 episodes, up from 20/8 across 3 - the earlier n=8
# no-ring set was too thin to trust) - a real, smooth precision/recall
# curve is visible now, not just noise: fp_rate 1.00/0.88/0.54/0.29/0.11
# at score_threshold 0.0/0.15/0.20/0.25/0.30, missing 0/1/6/13/21 of 45
# gold detections respectively. 0.20 is the new default: a real fp_rate
# cut (~1.00 -> 0.54) for a cheap recall cost (13% missed) - the
# structural ceiling (fp_rate never gets low without gutting recall) is
# unchanged and still argues for a trained head eventually, but this is a
# genuine, not just "free," improvement now that there's data to trust.
# Re-tried blue-ring-as-hard-negative with the much larger blue set (392,
# up from 70): a real but small win at the high-recall end (fp_rate 0.54
# -> 0.50 at ~87% recall) that inverts at the aggressive end (worse than
# plain at ~45-55% recall) - not a clean win, not adopted as the shipped
# centroid default; see scripts/fit_dino_centroids.py
# --include-blue-as-negative if revisiting this.
DEFAULT_SCORE_THRESHOLD = 0.20
# There is no "blue/next-checkpoint ring" class in this label set - every
# bbox label is the current checkpoint (confirmed with the user, 2026-08-21).
# A `GOLD_HUE_MAX`-based hue split existed here from 2026-08-16 to
# 2026-08-21, built on a false premise: `hsv_estimate`'s "most saturated
# rim-band pixel" sampling (`viewer/rim_color.py`) often picks up the
# ring's own bright interior glow effect instead of its gold rim (visually
# confirmed against real crops - the glow is frequently more saturated than
# the semi-translucent rim, especially against dim backgrounds), which
# just happens to land in a different hue band than the rim color it was
# supposed to represent. The resulting "bimodal split" this was tuned
# against was real, but reflected "did the sampler grab glow or rim,"
# not "which ring color is this." Removed the split and `gold_only_labels`
# entirely rather than fix the sampler - every non-`include_blue_as_negative`
# call site silently discarded ~87% of legitimate positive labels because
# of it. `hsv_estimate` stays in the label data (still handy to eyeball a
# frame without opening the image) but nothing filters on it anymore.


#: One DINOv2 per (name, device, precision), shared by every detector that
#: asks for it. See `shared_backbone`.
_BACKBONES: dict[tuple, "torch.nn.Module"] = {}


def shared_backbone(model_name: str, device: str, half: bool):
    """The frozen DINOv2 trunk, loaded at most once per configuration.

    The two-head design was costed as "nearly free - the 5.2ms is the
    backbone forward, an extra MLP over the same patch grid costs ~0.05ms"
    (`data/models/hybrid/README.md`). That was true of the design but not of
    the code: every `TrainedHeadDetector` called `AutoModel.from_pretrained`
    itself, so a two-class live stack held two full ViT copies and paid the
    trunk forward twice per tick whenever both heads ran. Sharing one
    instance makes the costing true.

    Safe because the trunk is strictly read-only here - built `.eval()`,
    only ever called under `no_grad`, and never fine-tuned (that is the
    whole premise of the frozen-backbone perception stack). Anything that
    *does* want to train a trunk must build its own, not take this one."""
    key = (model_name, device, bool(half))
    model = _BACKBONES.get(key)
    if model is None:
        if half and device == "cpu":
            raise ValueError("half=True needs a CUDA device")
        model = AutoModel.from_pretrained(model_name).to(device)
        if half:
            model = model.half()
        _BACKBONES[key] = model = model.eval()
    return model


def default_device() -> str:
    return "cuda" if torch.cuda.is_available() else "cpu"


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


# DINOv2's own preprocessing constants (ImageNet); read off the HF
# processor rather than assumed - `AutoImageProcessor.from_pretrained(
# MODEL_NAME).image_mean / .image_std`, resample=3 (PIL BICUBIC).
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


def preprocess_on_device(image: np.ndarray, grid_target: tuple[int, int], device,
                          dtype: torch.dtype = torch.float32) -> torch.Tensor:
    """RGB uint8 (H, W, 3) -> normalized (1, 3, h, w) tensor on `device`.

    Replaces `AutoImageProcessor`'s PIL path, which was measured at
    **21.7ms of the trained head's 33.9ms** (2026-08-23) - a 2MP resize
    done in Python. Uploading the raw frame and resizing on the GPU costs
    ~1.0ms, and is even cheaper than resizing on the CPU first
    (`cv2.INTER_AREA` + a small upload measured 3.4ms: the 2MP CPU resize
    costs more than the 6.2MB PCIe transfer it saves).

    `mode="bicubic", antialias=True` is the closest match to PIL's
    resample=3 downsample; agreement against the processor is verified in
    tests/test_dino_gpu_preprocess.py rather than assumed, because the
    trained heads were fit through the PIL path and a preprocessing shift
    would silently move their operating point.
    """
    h_target, w_target = grid_target
    # Live capture buffers are writable; a recorded episode's frame is a
    # read-only memmap slice, which `torch.from_numpy` refuses to wrap
    # without warning - copy in that case only, so the live path pays nothing.
    arr = image if image.flags.writeable else np.array(image)
    x = torch.from_numpy(np.ascontiguousarray(arr)).to(device, non_blocking=True)
    x = x.permute(2, 0, 1).unsqueeze(0).to(torch.float32).div_(255.0)
    x = torch.nn.functional.interpolate(x, size=(h_target, w_target), mode="bicubic",
                                         antialias=True, align_corners=False)
    mean = torch.tensor(IMAGENET_MEAN, device=device).view(1, 3, 1, 1)
    std = torch.tensor(IMAGENET_STD, device=device).view(1, 3, 1, 1)
    return ((x - mean) / std).to(dtype)


def extract_patch_grid(model, processor, image: np.ndarray,
                        grid_target: tuple[int, int] = DEFAULT_GRID_TARGET
                        ) -> tuple[np.ndarray, int, int]:
    """One forward pass -> (patch_embeddings[N, dim], grid_h, grid_w). No
    crop: the whole frame is resized (aspect-distorted slightly) to
    grid_target, so grid cell (gy, gx) maps linearly back to the original
    image with no offset to account for. Runs on whatever device `model`
    is already on (`model.to("cuda")` beforehand to use the GPU).

    `processor=None` selects the GPU preprocessing path
    (`preprocess_on_device`) instead of the HF/PIL one."""
    device = next(model.parameters()).device
    h_target, w_target = grid_target
    if processor is None:
        pixel_values = preprocess_on_device(image, grid_target, device,
                                             dtype=next(model.parameters()).dtype)
    else:
        pil = Image.fromarray(image)
        inputs = processor(images=pil, do_resize=True, do_center_crop=False,
                            size={"height": h_target, "width": w_target}, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(device)
    with torch.no_grad():
        out = model(pixel_values=pixel_values)
    patches = out.last_hidden_state[0, 1:, :].float().cpu().numpy()  # drop the CLS token
    gh, gw = h_target // PATCH_SIZE_PX, w_target // PATCH_SIZE_PX
    assert patches.shape[0] == gh * gw, f"{patches.shape[0]} patches != {gh}x{gw} grid"
    return patches, gh, gw


def _connected_component(score_grid: np.ndarray, seed_gy: int, seed_gx: int,
                          min_score: float) -> set[tuple[int, int]]:
    """4-connected flood fill from the seed patch across every neighbor
    that also scores >= min_score. A ring's rim forms an unbroken loop in
    the patch grid, so filling along it reaches every side of the ring
    without ever having to cross the (dissimilar-looking) hollow interior -
    connectivity alone doesn't cause the "can't see across the middle"
    problem; using patch *count* as a size proxy was the actual bug (a
    thin rim has a small filled area but spans the full diameter)."""
    gh, gw = score_grid.shape
    visited = {(seed_gy, seed_gx)}
    queue = [(seed_gy, seed_gx)]
    while queue:
        gy, gx = queue.pop()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = gy + dy, gx + dx
            if 0 <= ny < gh and 0 <= nx < gw and (ny, nx) not in visited \
                    and score_grid[ny, nx] >= min_score:
                visited.add((ny, nx))
                queue.append((ny, nx))
    return visited


def localize_from_scores(score: np.ndarray, gh: int, gw: int, w: int, h: int,
                          score_threshold: float, region_threshold: float,
                          size_threshold: float | None = None
                          ) -> tuple[tuple[float, float] | None, float, float]:
    """Flood-fill/region-growth/extent localization given a precomputed
    per-patch score array (shape `(gh*gw,)`, higher = more ring-like).
    Factored out of `score_patches` (2026-08-18) so `DinoRingDetector`'s
    nearest-centroid score and a trained head's classifier score
    (`mountnav.perception.trained_head`) share the exact same downstream
    localization instead of two copies - only *how a patch gets a score*
    should differ between detectors, not what happens after. Returns
    (target_uv, target_scale, target_visible_p).

    `region_threshold` is the *separate* bar a neighboring patch must clear
    to join the flood-filled region around the best patch - kept distinct
    from `score_threshold` (which only decides "is anything here at all")
    because the two want different values in practice: `score_threshold`
    loose enough to not miss a faint ring, `region_threshold` strict enough
    that the fill doesn't bleed into similar-looking background past the
    rim's true edge (reported live, 2026-08-08 - the fill was "overflowing
    outward").

    `size_threshold` (2026-08-21) is a *third*, optional bar, stricter than
    `region_threshold`, applied only to which of the already-grown region's
    patches count toward the size extent - position still uses the full
    region's centroid. Needed for `TrainedHeadDetector`: its sigmoid score
    field is heavily saturated (measured: median score on real rim patches
    0.995, but 25% of rim patches - occluded/partial - score under 0.92),
    so one threshold can't serve both jobs well - loose enough to keep the
    position centroid stable (needs most of the true rim) inflates size via
    background bleed-through, strict enough to trim that bleed shrinks to a
    noisy few-patch core that biases the centroid. Decoupling them removed
    that tradeoff: swept 2026-08-21 against 4 held-out episodes, size error
    45.7px -> 28.7-31.5px stable across size_threshold in [0.985, 0.998],
    position/fp_rate unchanged (docs/devlog.md). Left `None` (the default)
    for `DinoRingDetector`, whose cosine-difference score field is smooth
    and was never observed to need this - a monotonic reparametrization
    (checked directly, not assumed: raw pre-sigmoid logits reproduce the
    exact same region-growth curve as post-sigmoid probabilities, since
    flood-fill only depends on rank order) can't fix a saturation problem,
    but a genuinely different threshold applied to a different question can.
    """
    best_idx = int(np.argmax(score))
    best_score = float(score[best_idx])

    if best_score < score_threshold:
        return None, 0.0, 0.0

    gy, gx = divmod(best_idx, gw)
    component = _connected_component(score.reshape(gh, gw), gy, gx, region_threshold)
    rows = [p[0] for p in component]
    cols = [p[1] for p in component]

    # Position: centroid of the whole detected region, not just the single
    # best-scoring patch - a lone patch sits wherever on the rim happened
    # to score highest, not at the ring's actual center (reported live,
    # 2026-08-08 - predictions were "firing close to rim edge").
    center_gy = sum(rows) / len(rows)
    center_gx = sum(cols) / len(cols)
    u = ((center_gx + 0.5) / gw) * 2 - 1
    v = ((center_gy + 0.5) / gh) * 2 - 1

    # Size: bounding-box extent of the region, not its patch count/area -
    # a thin rim loop has a small filled area but spans the full ring
    # diameter; extent is the property that actually matches how ground
    # truth bboxes (label_frames.py) and HsvRingDetector define "size".
    # `size_threshold`, if given, further restricts which of the region's
    # patches count toward that extent (see docstring above).
    size_rows, size_cols = rows, cols
    if size_threshold is not None:
        core = [(gy_, gx_) for gy_, gx_ in component if score[gy_ * gw + gx_] >= size_threshold]
        if core:
            size_rows = [p[0] for p in core]
            size_cols = [p[1] for p in core]
    extent_gy = max(size_rows) - min(size_rows) + 1
    extent_gx = max(size_cols) - min(size_cols) + 1
    cell_w, cell_h = w / gw, h / gh
    area_px = (extent_gx * cell_w) * (extent_gy * cell_h)
    apparent_radius_px = math.sqrt(area_px / math.pi)
    target_scale = math.log(max(apparent_radius_px, 1.0))
    # squash the raw score into (0,1], centered on the threshold
    target_visible_p = float(1.0 / (1.0 + math.exp(-10.0 * (best_score - score_threshold))))
    return (u, v), target_scale, target_visible_p


def cosine_score(patches: np.ndarray, positive_centroid: np.ndarray,
                  negative_centroid: np.ndarray) -> np.ndarray:
    """Per-patch nearest-centroid score (roughly [-2, 2]), no localization -
    factored out of `score_patches` (2026-08-23) so the raw, un-localized
    field is independently available (`DinoRingDetector.score_grid`,
    docs/deprecated/planning/DONE_label_view_detections_tasks.md's "show all head patches" ask,
    applied here too since a `dino`-kind config is one of the two eligible
    "patch-scores" display modes)."""
    norm = patches / np.linalg.norm(patches, axis=1, keepdims=True)
    return norm @ positive_centroid - norm @ negative_centroid


def score_patches(patches: np.ndarray, gh: int, gw: int, w: int, h: int,
                   positive_centroid: np.ndarray, negative_centroid: np.ndarray,
                   score_threshold: float, region_threshold: float | None = None
                   ) -> tuple[tuple[float, float] | None, float, float]:
    """Pure scoring/localization logic, no model involved - the part that's
    actually worth unit testing without paying for real DINOv2 inference.
    Returns (target_uv, target_scale, target_visible_p). `region_threshold`
    defaults to `score_threshold` - see `localize_from_scores` for why
    they're usually different in practice."""
    if region_threshold is None:
        region_threshold = score_threshold

    score = cosine_score(patches, positive_centroid, negative_centroid)
    return localize_from_scores(score, gh, gw, w, h, score_threshold, region_threshold)


def classify_patches_by_bbox(bbox_px: tuple[float, float, float, float], gh: int, gw: int,
                              w: int, h: int, margin_frac: float = 0.15
                              ) -> tuple[list[int], list[int]]:
    """Which grid-cell centers fall inside a pixel bbox (positive) vs.
    clearly outside it with a margin buffer (negative). Cells in the
    buffer zone - near the bbox edge, ambiguous whether they're rim or
    background - count as neither. Used by scripts/fit_dino_centroids.py
    to turn a manual bbox label into positive/negative patch samples."""
    x0, y0, x1, y1 = bbox_px
    bw, bh = x1 - x0, y1 - y0
    mx, my = bw * margin_frac, bh * margin_frac
    ex0, ey0, ex1, ey1 = x0 - mx, y0 - my, x1 + mx, y1 + my

    cell_w, cell_h = w / gw, h / gh
    positive, negative = [], []
    for idx in range(gh * gw):
        gy, gx = divmod(idx, gw)
        cx, cy = (gx + 0.5) * cell_w, (gy + 0.5) * cell_h
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            positive.append(idx)
        elif not (ex0 <= cx <= ex1 and ey0 <= cy <= ey1):
            negative.append(idx)
    return positive, negative


class DinoRingDetector:
    def __init__(self, positive_centroid: np.ndarray, negative_centroid: np.ndarray,
                 score_threshold: float = DEFAULT_SCORE_THRESHOLD,
                 region_threshold: float = DEFAULT_REGION_THRESHOLD,
                 model_name: str = MODEL_NAME, grid_target: tuple[int, int] = DEFAULT_GRID_TARGET,
                 device: str | None = None, fast: bool = True,
                 half: bool | None = None) -> None:
        """`fast`/`half` as in `TrainedHeadDetector` - GPU preprocessing
        and an fp16 backbone, both on by default since 2026-08-23."""
        self.positive_centroid = _unit(positive_centroid)
        self.negative_centroid = _unit(negative_centroid)
        self.score_threshold = score_threshold
        self.region_threshold = region_threshold
        self.grid_target = grid_target
        self.device = device or default_device()
        self.fast = fast
        self.half = (self.device == "cuda") if half is None else half
        self.processor = None if fast else AutoImageProcessor.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name).to(self.device)
        if self.half:
            if self.device == "cpu":
                raise ValueError("half=True needs a CUDA device")
            self.model = self.model.half()
        self.model.eval()

    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        h, w = frame.image.shape[:2]
        patches, gh, gw = extract_patch_grid(self.model, self.processor, frame.image,
                                              self.grid_target)
        target_uv, target_scale, target_visible_p = score_patches(
            patches, gh, gw, w, h, self.positive_centroid, self.negative_centroid,
            self.score_threshold, self.region_threshold)
        latency_ms = (perf_counter() - t_start) * 1000.0
        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=target_uv, target_scale=target_scale,
                           target_visible_p=target_visible_p, traversability=None)

    def score_grid(self, frame: Frame) -> tuple[np.ndarray, int, int]:
        """Every patch's raw score (`cosine_score`, roughly [-2, 2]), no
        localization step - for display/eyeballing
        (docs/deprecated/planning/DONE_label_view_detections_tasks.md), not part of the `Detector`
        protocol. Returns (score[gh*gw], gh, gw)."""
        patches, gh, gw = extract_patch_grid(self.model, self.processor, frame.image,
                                              self.grid_target)
        return cosine_score(patches, self.positive_centroid, self.negative_centroid), gh, gw


def load_centroids(path) -> tuple[np.ndarray, np.ndarray]:
    data = np.load(path)
    return data["positive_centroid"], data["negative_centroid"]
