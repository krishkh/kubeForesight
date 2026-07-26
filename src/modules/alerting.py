"""Reusable uncertainty and rolling x-window alert confirmation."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

NORMAL_CLASS = "NORMAL"
ABSTAIN_VOTE = "ABSTAIN"
VALID_DATA = "VALID"

MIN_STAGE2_CONFIDENCE = 0.55
MIN_PROBABILITY_MARGIN = 0.10


def probability_margin(probabilities: Mapping[str, float]) -> float:
    """Return the gap between the two largest class probabilities."""
    ranked = sorted((float(value) for value in probabilities.values()), reverse=True)
    if not ranked:
        return 0.0
    if len(ranked) == 1:
        return ranked[0]
    return ranked[0] - ranked[1]


def is_stage2_uncertain(confidence: float, margin: float) -> bool:
    """Apply the POC's shared fault-subtype uncertainty policy."""
    return (
        float(confidence) < MIN_STAGE2_CONFIDENCE
        or float(margin) < MIN_PROBABILITY_MARGIN
    )


def prediction_vote(
    predicted_class: str,
    stage2_is_uncertain: bool,
) -> str:
    """Convert one final model prediction into one protocol vote.

    NORMAL deliberately remains a full vote. Uncertainty refers primarily to
    Stage 2 fault-subtype selection, so only uncertain fault labels abstain.
    """
    if predicted_class != NORMAL_CLASS and stage2_is_uncertain:
        return ABSTAIN_VOTE
    return predicted_class


def required_majority(confirmation_windows: int) -> int:
    if confirmation_windows < 2:
        raise ValueError("confirmation_windows must be at least 2")
    return confirmation_windows // 2 + 1


def _is_contiguous(
    windows: list[dict[str, Any]], stride_seconds: int
) -> bool:
    expected = timedelta(seconds=stride_seconds)
    return all(
        current["window_end"] - previous["window_end"] == expected
        for previous, current in zip(windows, windows[1:])
    )


def apply_x_window_protocol(
    windows: Iterable[dict[str, Any]],
    confirmation_windows: int,
    stride_seconds: int = 30,
) -> dict[str, Any]:
    """Apply strict rolling majority and return decisions plus alert events."""
    if stride_seconds <= 0:
        raise ValueError("stride_seconds must be positive")
    majority = required_majority(confirmation_windows)
    ordered = list(windows)
    decisions: list[dict[str, Any]] = []
    alert_events: list[dict[str, Any]] = []
    active_alert: str | None = None

    for end_index in range(confirmation_windows - 1, len(ordered)):
        group = ordered[end_index - confirmation_windows + 1 : end_index + 1]
        decision_index = len(decisions)
        evaluated_at: datetime = group[-1]["window_end"]
        window_indices = [int(window["index"]) for window in group]
        status: str
        confirmed_class: str | None = None
        vote_counts: Counter[str] = Counter()
        abstain_count = 0

        valid = all(
            window.get("data_status") == VALID_DATA for window in group
        )
        contiguous = _is_contiguous(group, stride_seconds)
        if not valid or not contiguous:
            status = "INSUFFICIENT_DATA"
        else:
            votes = [str(window["vote"]) for window in group]
            abstain_count = votes.count(ABSTAIN_VOTE)
            vote_counts.update(
                vote for vote in votes if vote != ABSTAIN_VOTE
            )
            winners = [
                class_name
                for class_name, count in vote_counts.items()
                if count >= majority
            ]
            if not winners:
                status = "NO_CONSENSUS"
            else:
                confirmed_class = winners[0]
                status = (
                    "CONFIRMED_NORMAL"
                    if confirmed_class == NORMAL_CLASS
                    else "CONFIRMED_FAULT"
                )

        event: dict[str, Any] | None = None
        if status == "CONFIRMED_NORMAL" and active_alert is not None:
            event = {
                "action": "CLEARED",
                "timestamp": evaluated_at,
                "previous_class": active_alert,
                "class": None,
                "decision_index": decision_index,
            }
            active_alert = None
        elif status == "CONFIRMED_FAULT":
            if active_alert is None:
                event = {
                    "action": "TRIGGERED",
                    "timestamp": evaluated_at,
                    "previous_class": None,
                    "class": confirmed_class,
                    "decision_index": decision_index,
                }
                active_alert = confirmed_class
            elif active_alert != confirmed_class:
                event = {
                    "action": "CHANGED",
                    "timestamp": evaluated_at,
                    "previous_class": active_alert,
                    "class": confirmed_class,
                    "decision_index": decision_index,
                }
                active_alert = confirmed_class
        if event is not None:
            alert_events.append(event)

        decisions.append({
            "index": decision_index,
            "evaluated_at": evaluated_at,
            "window_indices": window_indices,
            "vote_counts": dict(vote_counts),
            "abstain_count": abstain_count,
            "status": status,
            "confirmed_class": confirmed_class,
            "active_alert_class": active_alert,
            "source_index": group[-1].get("source_index"),
        })

    return {
        "majority_required": majority,
        "decisions": decisions,
        "alert_events": alert_events,
        "active_alert_class": active_alert,
    }
