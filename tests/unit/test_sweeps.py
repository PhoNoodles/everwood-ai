from checks.thresholds import sweep
from checks.windows import windows


def test_threshold_needs_every_source() -> None:
    cases = [{"evidence": ["a", "b"]}, {"evidence": []}]
    rows = [
        {"semantic": ["a", "b"], "cosine": [0.9, 0.4]},
        {"semantic": ["c"], "cosine": [0.2]},
    ]
    assert list(sweep(cases, rows))[:3] == [(0, 1, 0), (0.25, 1, 1), (0.5, 0, 1)]


def test_window_boundary() -> None:
    text = "a" * 60 + " " + "b" * 60
    assert windows(text, 100, 0, "word") == ["a" * 60, "b" * 60]
    assert windows(text, 100, 0, "fixed") == [text[:100], text[100:]]
