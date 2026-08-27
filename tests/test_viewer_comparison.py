

# --- cache/feature-config mismatch (2026-08-24) ----------------------------

def test_a_classless_cache_is_refused_for_a_per_class_policy():
    """The failure this guard exists for: `load_cache` defaults to the
    process-wide DEFAULT_STAGE (mvp), so previewing a hybrid policy fed it a
    v2 cache whose boxes carry no class. Nothing downstream raised - the
    `next` stream simply stayed empty and the UI drew a confident arrow from
    half-dead input."""
    import pytest

    from mountnav.policy.features import FeatureConfig
    from mountnav.viewer.comparison import _assert_cache_matches

    v2_rows = [{"yolo": [[0.1, 0.2, 0.9, 0.1, 0.1]]}]      # five fields, no class
    with pytest.raises(ValueError, match="per-class detections"):
        _assert_cache_matches(FeatureConfig(per_class=True), v2_rows, "mvp")


def test_a_classless_cache_is_fine_for_a_pooled_policy():
    from mountnav.policy.features import FeatureConfig
    from mountnav.viewer.comparison import _assert_cache_matches

    v2_rows = [{"yolo": [[0.1, 0.2, 0.9, 0.1, 0.1]]}]
    _assert_cache_matches(
        FeatureConfig(per_class=False, coherence_select=""), v2_rows, "mvp")


def test_a_v3_cache_satisfies_a_per_class_policy():
    from mountnav.policy.features import FeatureConfig
    from mountnav.viewer.comparison import _assert_cache_matches

    v3_rows = [{"yolo": [[0.1, 0.2, 0.9, 0.1, 0.1, "ring_current"]]}]
    _assert_cache_matches(FeatureConfig(per_class=True), v3_rows, "hybrid")


def test_coherence_alone_also_requires_classes():
    """`coherence_select` silently no-ops on class-less boxes, which is the
    same invisible degradation."""
    import pytest

    from mountnav.policy.features import FeatureConfig
    from mountnav.viewer.comparison import _assert_cache_matches

    v2_rows = [{"yolo": [[0.1, 0.2, 0.9, 0.1, 0.1]]}]
    with pytest.raises(ValueError):
        _assert_cache_matches(
            FeatureConfig(per_class=False, coherence_select="area"), v2_rows, "mvp")
