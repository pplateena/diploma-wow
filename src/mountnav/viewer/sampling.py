"""Random-sampling pool construction for the "random batch" labeling mode.

Builds (episode_path, frame_idx) pairs directly from each episode's
manifest.json `n_frames` (via `mountnav.viewer.episodes.EpisodeInfo`) -
deliberately does not load frame images or tick data up front the way
scripts/label_frames.py's original `_load_pool` did (memmapping frames.bin
and parsing every line of ticks.jsonl for every candidate episode doesn't
scale as the number of recorded episodes grows). The chosen frames' actual
images are only loaded lazily when about to be displayed.
"""
from __future__ import annotations

import random
from pathlib import Path

from mountnav.viewer.episodes import EpisodeInfo


def build_pool(episodes: list[EpisodeInfo], labels: list[dict]) -> list[tuple[Path, int]]:
    """Every (episode.path, frame_idx) pair across `episodes` that doesn't
    already have a label in `labels` - matched the same way every consumer
    does, by exact (str(episode_path), frame_idx)."""
    already_labeled = {(lbl["episode"], lbl["frame_idx"]) for lbl in labels}
    pool: list[tuple[Path, int]] = []
    for ep in episodes:
        ep_str = str(ep.path)
        for frame_idx in range(ep.n_frames):
            if (ep_str, frame_idx) not in already_labeled:
                pool.append((ep.path, frame_idx))
    return pool


def sample_pool(pool: list[tuple[Path, int]], n: int, seed: int | None = None,
                 stratified: bool = True) -> list[tuple[Path, int]]:
    """`stratified=True` (default, 2026-08-18): divides `pool` into `n`
    roughly equal contiguous chunks and picks one random element per chunk,
    instead of pure independent-uniform sampling. `pool` is already ordered
    episode-by-episode with frame_idx ascending within each (see
    `build_pool`), so this guarantees even coverage - plain random draws
    can and do clump by chance (the birthday-paradox effect), which at
    ~50fps capture means wasting labeling effort on several near-duplicate
    frames from the same fraction of a second instead of covering more of
    the episode. `stratified=False` keeps the old plain-random behavior."""
    if n <= 0 or not pool:
        return []
    if n >= len(pool):
        return list(pool)
    rng = random.Random(seed)
    if not stratified:
        shuffled = list(pool)
        rng.shuffle(shuffled)
        return shuffled[:n]

    chunk_size = len(pool) / n
    picks = []
    for i in range(n):
        lo = int(i * chunk_size)
        hi = max(lo + 1, min(len(pool), int((i + 1) * chunk_size)))
        picks.append(pool[rng.randrange(lo, hi)])
    return picks


# --- section-stratified sampling (2026-08-23) ------------------------------
#
# The label mix is a deliberate design choice, not an accident of which
# episodes happened to get labelled. `data/course_plan.json` tags every
# recorded episode with a `section`, and those sections are qualitatively
# different data (user's own characterization, docs/devlog.md 2026-08-23):
#
#   dirty    largest scene variety, unusual attitudes, bad movement.
#            Useless for decision training, the best material for detection.
#   optimal  fast, camera locked on target - narrow, and partly contaminated.
#   clean    good control patterns; what the policy trains on, so the
#            detector must not be blind to it.
#   control  holdout material, excluded.

DEFAULT_SECTION_MIX = {"dirty": 0.70, "optimal": 0.15, "clean": 0.15}


def episode_sections(course_plan: list[dict]) -> dict[str, str]:
    """`run_hint` -> `section`, straight from data/course_plan.json.

    A row missing either key is skipped rather than fatal. The plan is no
    longer only hand-written - it is appended to by `recorder/ui.py` and, as
    of 2026-08-26, by tooling that fills in derived fields - and one
    incomplete row taking down every screen that reads sections (the picker
    refreshes through here) is a bad trade for a file that is edited while
    the labeller is open."""
    return {entry["run_hint"]: entry["section"] for entry in course_plan
            if entry.get("run_hint") and entry.get("section")}


def _draw_spread(section_pool: list[tuple[Path, int]], take: int,
                 coverage: dict[str, int], seed: int | None) -> list[tuple[Path, int]]:
    """`take` frames from one section, spread across its episodes, **least-
    covered episode first**.

    Uniform sampling within a section follows episode length, so a long run
    dominates and a short one can go unlabelled entirely - and coverage
    compounds, because the next batch is drawn the same way. Round-robin in
    ascending order of existing label count instead: every episode gets its
    first frame before any gets its second, and the ones already covered go
    last.

    Within an episode the existing contiguous-chunk stratification still
    applies, so frames stay spread over the run rather than clumping.
    """
    by_episode: dict[str, list[tuple[Path, int]]] = {}
    for item in section_pool:
        by_episode.setdefault(Path(item[0]).name, []).append(item)
    if not by_episode:
        return []

    # least-covered first; name breaks ties so the order is deterministic
    order = sorted(by_episode, key=lambda name: (coverage.get(name, 0), name))
    # spread each episode's own candidates before interleaving them
    queues = {name: list(sample_pool(items, min(take, len(items)), seed=seed))
              for name, items in by_episode.items()}

    picked: list[tuple[Path, int]] = []
    while len(picked) < take:
        progressed = False
        for name in order:
            if len(picked) >= take:
                break
            if queues[name]:
                picked.append(queues[name].pop(0))
                progressed = True
        if not progressed:
            break
    return picked


def sample_by_section(pool: list[tuple[Path, int]], n: int,
                      sections: dict[str, str],
                      mix: dict[str, float] | None = None,
                      holdout: set[str] | None = None,
                      seed: int | None = None,
                      coverage: dict[str, int] | None = None) -> list[tuple[Path, int]]:
    """`n` frames drawn to the section `mix`, stratified within each section
    by `sample_pool`.

    Episodes in `holdout` are dropped entirely - they are held out of
    *detection* training, so labelling them would defeat the point. Episodes
    whose section carries no weight in `mix` are dropped too (`control`).

    A section short of its quota does not silently shrink the batch: the
    shortfall is redistributed across the sections that still have frames,
    so `n` labels are always produced and the caller learns about the
    imbalance from the returned counts rather than from a quiet miscount.

    `coverage` (episode name -> existing label count) makes the draw within
    each section favour the least-labelled episodes - see `_draw_spread`.
    Omitted, every episode counts as uncovered and the order is by name.
    """
    mix = mix or DEFAULT_SECTION_MIX
    holdout = holdout or set()
    coverage = coverage or {}
    buckets: dict[str, list[tuple[Path, int]]] = {section: [] for section in mix}
    for path, frame_idx in pool:
        name = Path(path).name
        section = sections.get(name)
        if name in holdout or section not in buckets:
            continue
        buckets[section].append((path, frame_idx))

    total_weight = sum(mix[s] for s in buckets if buckets[s])
    if total_weight <= 0:
        return []

    # Pass 1: each section's quota, capped by what it actually has.
    take = {s: min(round(n * mix[s] / total_weight), len(buckets[s])) for s in buckets}
    # Pass 2: hand the shortfall to whichever sections still have frames
    # left, largest quota first. Done as a separate pass because a short
    # section may be the *last* one visited, and a single forward pass
    # would leave its shortfall with nowhere to go.
    order = sorted(buckets, key=lambda s: -mix[s])
    remaining = n - sum(take.values())
    while remaining > 0:
        progressed = False
        for section in order:
            if remaining <= 0:
                break
            spare = len(buckets[section]) - take[section]
            if spare > 0:
                grab = min(spare, remaining)
                take[section] += grab
                remaining -= grab
                progressed = True
        if not progressed:      # the whole pool is smaller than n
            break

    picked: list[tuple[Path, int]] = []
    for section in order:
        picked.extend(_draw_spread(buckets[section], take[section], coverage, seed))
    return picked


# --- batch planning: coverage-weighted, timeline-spread (2026-08-23) --------
#
# Replaces the pool-based path for the picker. Three problems it fixes, all
# reported from real use:
#
# 1. Every pick landed in the first ~8% of every episode. `_draw_spread`
#    built a per-episode queue spread across the whole run and then popped
#    from the *front* - so re-running the labeller kept re-serving the same
#    opening region. Now frames are drawn from the temporal bins with the
#    fewest existing labels.
# 2. Round-robin gave every episode an equal share, which evens coverage out
#    only asymptotically. Allocation is now inversely proportional to
#    existing label *density*, so an under-covered run catches up in one
#    batch rather than ten.
# 3. Holdout episodes could only be excluded, never targeted - so building a
#    validation set was impossible through the UI.

DEFAULT_TIMELINE_BINS = 20


def label_density(n_labels: int, n_frames: int) -> float:
    """Labels per frame, Laplace-smoothed so a zero-label episode gets a
    large-but-finite weight instead of an infinite one."""
    return (n_labels + 0.5) / max(n_frames, 1)


def allocate_by_coverage(quota: int, names: list[str], labels: dict[str, int],
                         frames: dict[str, int]) -> dict[str, int]:
    """Split `quota` across `names`, weighted by 1/density.

    Equalising *density* rather than count is what "% coverage" means: a
    4000-frame run needs more labels than a 1600-frame one to reach the same
    coverage. Largest-remainder apportionment, so the parts sum to exactly
    `quota` rather than drifting by rounding."""
    if quota <= 0 or not names:
        return {}
    weights = {n: 1.0 / label_density(labels.get(n, 0), frames.get(n, 1)) for n in names}
    total = sum(weights.values())
    exact = {n: quota * w / total for n, w in weights.items()}
    out = {n: int(v) for n, v in exact.items()}
    # hand out the remainder to the largest fractional parts
    for name in sorted(names, key=lambda n: exact[n] - out[n], reverse=True):
        if sum(out.values()) >= quota:
            break
        out[name] += 1
    return out


def spread_over_timeline(n_frames: int, labeled: set[int], k: int,
                         bins: int = DEFAULT_TIMELINE_BINS,
                         rng: random.Random | None = None) -> list[int]:
    """`k` unlabelled frame indices from the least-labelled regions first.

    The episode is split into `bins` equal spans; bins are served in
    ascending order of how many labels they already hold, one frame each per
    pass. So a run whose opening is already labelled gets its next frames
    from the middle and end instead of the same place again."""
    rng = rng or random.Random()
    if n_frames <= 0 or k <= 0:
        return []
    bins = max(1, min(bins, n_frames))
    edges = [round(i * n_frames / bins) for i in range(bins + 1)]
    counts = [0] * bins
    for idx in labeled:
        if 0 <= idx < n_frames:
            counts[min(bins - 1, int(idx * bins / n_frames))] += 1
    free = [[i for i in range(edges[b], edges[b + 1]) if i not in labeled]
            for b in range(bins)]
    for pool in free:
        rng.shuffle(pool)

    order = sorted(range(bins), key=lambda b: (counts[b], b))
    picked: list[int] = []
    while len(picked) < k:
        progressed = False
        for b in order:
            if len(picked) >= k:
                break
            if free[b]:
                picked.append(free[b].pop())
                progressed = True
        if not progressed:
            break            # episode exhausted
    return sorted(picked)


def plan_batch(episodes, labels: list[dict], sections: dict[str, str], n: int, *,
               mix: dict[str, float] | None = None,
               holdout: set[str] | None = None,
               holdout_only: bool = False,
               exclude: set[str] | None = None,
               bins: int = DEFAULT_TIMELINE_BINS,
               seed: int | None = None) -> list[tuple[Path, int]]:
    """`n` (episode_path, frame_idx) pairs to label next.

    `holdout_only` targets the validation episodes *instead of* avoiding
    them - the only way to build a val set, and without one no detector
    number in this project means anything. `exclude` drops episodes
    entirely. `mix` is the section split; sections absent from it are never
    drawn (that is how `control` stays out)."""
    mix = mix or DEFAULT_SECTION_MIX
    holdout = holdout or set()
    exclude = exclude or set()
    rng = random.Random(seed)

    labeled: dict[str, set[int]] = {}
    for lbl in labels:
        labeled.setdefault(Path(lbl["episode"]).name, set()).add(lbl["frame_idx"])
    frames = {ep.path.name: ep.n_frames for ep in episodes}
    paths = {ep.path.name: ep.path for ep in episodes}

    buckets: dict[str, list[str]] = {section: [] for section in mix}
    for ep in episodes:
        name = ep.path.name
        in_holdout = name in holdout
        if name in exclude or in_holdout != holdout_only:
            continue
        section = sections.get(name)
        if section in buckets:
            buckets[section].append(name)

    weight_total = sum(mix[s] for s in buckets if buckets[s])
    if weight_total <= 0:
        return []

    picked: list[tuple[Path, int]] = []
    shortfall = 0
    for section in sorted(buckets, key=lambda s: -mix[s]):
        names = buckets[section]
        if not names:
            continue
        quota = round(n * mix[section] / weight_total) + shortfall
        counts = {name: len(labeled.get(name, ())) for name in names}
        for name, k in allocate_by_coverage(quota, names, counts, frames).items():
            got = spread_over_timeline(frames[name], labeled.get(name, set()), k, bins, rng)
            picked.extend((paths[name], i) for i in got)
        shortfall = quota - sum(1 for p, _ in picked if p.name in names)
    return picked
