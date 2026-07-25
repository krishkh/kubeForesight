import pandas as pd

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
