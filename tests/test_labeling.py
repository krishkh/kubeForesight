import pandas as pd

from modules.labeling import label_window


def _episodes():
    return pd.DataFrame([{
        "category": "OOM_KILL_RISK",
        "precursor_start": pd.Timestamp("2026-01-01T00:10:00Z"),
        "precursor_end": pd.Timestamp("2026-01-01T00:20:00Z"),
        "event_time": pd.Timestamp("2026-01-01T00:20:00Z"),
    }])


def test_precursor_window_has_positive_lead_time():
    result = label_window(
        pd.Timestamp("2026-01-01T00:17:00Z"),
        pd.Timestamp("2026-01-01T00:18:00Z"),
        _episodes(),
    )
    assert result.label == "OOM_KILL_RISK"
    assert result.lead_time_seconds == 120.0


def test_window_ending_at_event_is_excluded():
    result = label_window(
        pd.Timestamp("2026-01-01T00:19:00Z"),
        pd.Timestamp("2026-01-01T00:20:00Z"),
        _episodes(),
    )
    assert result.label is None
    assert result.excluded_reason == "contains_event"


def test_normal_buffer_is_excluded():
    result = label_window(
        pd.Timestamp("2026-01-01T00:08:30Z"),
        pd.Timestamp("2026-01-01T00:09:30Z"),
        _episodes(),
        normal_buffer_s=120,
    )
    assert result.label is None
    assert result.excluded_reason == "episode_buffer"


def test_distant_window_is_normal():
    result = label_window(
        pd.Timestamp("2026-01-01T00:01:00Z"),
        pd.Timestamp("2026-01-01T00:02:00Z"),
        _episodes(),
    )
    assert result.label == "NORMAL"
