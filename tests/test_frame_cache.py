"""Pre-resized frame cache: correctness and the staleness guard."""
from pathlib import Path

import json
import numpy as np

from mountnav.policy.dataset import preprocess_frame
from mountnav.policy.frame_cache import build, cache_paths, load_frame_cache
from test_trim import SHAPE, write_episode

HW = (12, 16)


def test_cache_matches_the_uncached_resize(tmp_path):
    """A cached run and an uncached run must see the same pixels, or every
    comparison between them is meaningless."""
    d, frames = write_episode(tmp_path, n=4)
    build(d, HW, root=tmp_path / "cache")
    arr = load_frame_cache(d, HW, root=tmp_path / "cache")
    assert arr is not None and arr.shape == (4, *HW, 3)
    for i, raw in enumerate(frames):
        # preprocess_frame resizes then normalizes; the cache stores the
        # resize, so undo the normalization to compare the same quantity
        want = preprocess_frame(raw, HW).numpy()
        got = preprocess_frame(np.asarray(arr[i]), HW).numpy()
        # cached frames are already at HW, so preprocess is a no-op resize
        np.testing.assert_allclose(got, want, atol=1e-5)


def test_stale_cache_is_rejected_after_a_trim(tmp_path):
    """Trimming changes the frame count. A cache keyed to the old count must
    be refused, not silently used - it would shift every frame index, the same
    positional failure the detection cache already guards against."""
    d, _ = write_episode(tmp_path, n=6)
    build(d, HW, root=tmp_path / "cache")
    assert load_frame_cache(d, HW, root=tmp_path / "cache") is not None

    manifest = json.loads((d / "manifest.json").read_text())
    manifest["n_frames"] = 4                      # as a trim would leave it
    (d / "manifest.json").write_text(json.dumps(manifest))
    assert load_frame_cache(d, HW, root=tmp_path / "cache") is None


def test_missing_cache_is_not_an_error(tmp_path):
    d, _ = write_episode(tmp_path, n=3)
    assert load_frame_cache(d, HW, root=tmp_path / "nonexistent") is None
