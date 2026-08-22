"""FallbackDetector tests (2026-08-21)."""
from __future__ import annotations

from mountnav.perception.fallback import FallbackDetector
from mountnav.schemas import Frame, Perception


class FakeDetector:
    def __init__(self, target_uv):
        self.target_uv = target_uv
        self.calls = 0

    def detect(self, frame: Frame) -> Perception:
        self.calls += 1
        return Perception(seq=frame.seq, t_infer_end=0.0, latency_ms=1.0,
                           target_uv=self.target_uv, target_scale=0.0,
                           target_visible_p=1.0 if self.target_uv is not None else 0.0,
                           traversability=None)


def _frame() -> Frame:
    return Frame(seq=0, t_capture=0.0, image=None, telem=None)


def test_uses_primary_when_it_finds_something():
    primary = FakeDetector((0.1, 0.2))
    secondary = FakeDetector((0.9, 0.9))
    result = FallbackDetector(primary, secondary).detect(_frame())

    assert result.target_uv == (0.1, 0.2)
    assert primary.calls == 1
    assert secondary.calls == 0


def test_falls_back_to_secondary_when_primary_finds_nothing():
    primary = FakeDetector(None)
    secondary = FakeDetector((0.3, -0.4))
    result = FallbackDetector(primary, secondary).detect(_frame())

    assert result.target_uv == (0.3, -0.4)
    assert primary.calls == 1
    assert secondary.calls == 1


def test_neither_finds_anything():
    primary = FakeDetector(None)
    secondary = FakeDetector(None)
    result = FallbackDetector(primary, secondary).detect(_frame())

    assert result.target_uv is None
