from datetime import datetime, timedelta, timezone

import pytest

from modules.alerting import (
    ABSTAIN_VOTE,
    apply_x_window_protocol,
    prediction_vote,
    required_majority,
)


START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _windows(votes, invalid_indexes=()):
    return [
        {
            "index": index,
            "window_end": START + timedelta(seconds=60 + index * 30),
            "data_status": (
                "INSUFFICIENT_DATA"
                if index in invalid_indexes
                else "VALID"
            ),
            "vote": vote,
        }
        for index, vote in enumerate(votes)
    ]


@pytest.mark.parametrize(
    ("x", "expected"), [(2, 2), (3, 2), (4, 3), (5, 3)]
)
def test_required_majority_is_strictly_more_than_half(x, expected):
    assert required_majority(x) == expected


def test_two_fault_votes_confirm_for_x3_but_not_x4():
    x3 = apply_x_window_protocol(
        _windows(["NORMAL", "CPU_OVERLOAD_RISK", "CPU_OVERLOAD_RISK"]),
        3,
    )
    x4 = apply_x_window_protocol(
        _windows([
            "NORMAL",
            "CPU_OVERLOAD_RISK",
            "CPU_OVERLOAD_RISK",
            "NORMAL",
        ]),
        4,
    )
    assert x3["decisions"][0]["status"] == "CONFIRMED_FAULT"
    assert x3["decisions"][0]["confirmed_class"] == "CPU_OVERLOAD_RISK"
    assert x4["decisions"][0]["status"] == "NO_CONSENSUS"


def test_uncertain_fault_abstains_but_normal_remains_a_vote():
    assert prediction_vote("CPU_OVERLOAD_RISK", True) == ABSTAIN_VOTE
    assert prediction_vote("NORMAL", True) == "NORMAL"


def test_abstention_does_not_reduce_required_majority():
    result = apply_x_window_protocol(
        _windows(["CPU_OVERLOAD_RISK", ABSTAIN_VOTE, "NORMAL"]),
        3,
    )
    decision = result["decisions"][0]
    assert decision["status"] == "NO_CONSENSUS"
    assert decision["abstain_count"] == 1


def test_invalid_window_marks_every_group_containing_it_insufficient():
    result = apply_x_window_protocol(
        _windows(["NORMAL"] * 5, invalid_indexes={2}),
        3,
    )
    assert [item["status"] for item in result["decisions"]] == [
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_DATA",
    ]


def test_timestamp_gap_prevents_confirmation():
    windows = _windows(["CPU_OVERLOAD_RISK"] * 3)
    windows[2]["window_end"] += timedelta(seconds=30)
    result = apply_x_window_protocol(windows, 3)
    assert result["decisions"][0]["status"] == "INSUFFICIENT_DATA"


def test_alert_lifecycle_triggers_deduplicates_changes_and_clears():
    votes = (
        ["CPU_OVERLOAD_RISK"] * 4
        + ["PROBE_FAILURE_RISK"] * 3
        + ["NORMAL"] * 3
    )
    result = apply_x_window_protocol(_windows(votes), 2)
    events = result["alert_events"]
    assert [event["action"] for event in events] == [
        "TRIGGERED",
        "CHANGED",
        "CLEARED",
    ]
    assert events[0]["class"] == "CPU_OVERLOAD_RISK"
    assert events[1]["class"] == "PROBE_FAILURE_RISK"
    assert events[2]["previous_class"] == "PROBE_FAILURE_RISK"
    assert result["active_alert_class"] is None
