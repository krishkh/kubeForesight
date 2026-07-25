import pandas as pd

from modules.constants import STAGE2_FEATURE_COLUMNS
from modules.modeling import split_by_profile_and_time


def test_split_holds_out_profile_and_time_splits_others():
    rows = []
    for profile in ("a", "b", "held"):
        for hour in range(10):
            rows.append({
                "profile": profile,
                "window_end": pd.Timestamp("2026-01-01T00:00:00Z")
                + pd.Timedelta(hours=hour),
            })
    frame = pd.DataFrame(rows)
    splits = split_by_profile_and_time(frame, "held", train_fraction=0.7)

    assert set(splits.train["profile"]) == {"a", "b"}
    assert set(splits.in_distribution_test["profile"]) == {"a", "b"}
    assert set(splits.held_out_test["profile"]) == {"held"}
    assert len(splits.train) == 14
    assert len(splits.in_distribution_test) == 6
    assert len(splits.held_out_test) == 10


def test_stage2_excludes_generic_and_terminal_only_shortcuts():
    assert "failure_keyword_density" not in STAGE2_FEATURE_COLUMNS
    assert "timeout_density" not in STAGE2_FEATURE_COLUMNS
    assert "normal_event_count" not in STAGE2_FEATURE_COLUMNS
    assert "killing_event_count" not in STAGE2_FEATURE_COLUMNS
    assert "oom_keyword_density" in STAGE2_FEATURE_COLUMNS
    assert "backoff_event_count" in STAGE2_FEATURE_COLUMNS
    assert "unhealthy_event_count" in STAGE2_FEATURE_COLUMNS
