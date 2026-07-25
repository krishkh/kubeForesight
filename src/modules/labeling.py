"""Ground-truth-aware labeling for prediction windows."""

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class WindowLabel:
    label: str | None
    event_time: pd.Timestamp | None
    lead_time_seconds: float | None
    excluded_reason: str | None = None


def label_window(
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
    episodes: pd.DataFrame,
    normal_buffer_s: float = 120.0,
) -> WindowLabel:
    """Label at prediction time, excluding incident/recovery/buffer windows."""
    buffer = pd.Timedelta(seconds=normal_buffer_s)

    for episode in episodes.itertuples(index=False):
        precursor_start = episode.precursor_start
        event_time = episode.event_time
        precursor_end = episode.precursor_end

        if window_start <= event_time < window_end or window_end == event_time:
            return WindowLabel(None, event_time, None, "contains_event")

        if precursor_start < window_end < precursor_end:
            lead_time = (event_time - window_end).total_seconds()
            if lead_time <= 0:
                return WindowLabel(None, event_time, None, "non_positive_lead_time")
            return WindowLabel(episode.category, event_time, lead_time)

    for episode in episodes.itertuples(index=False):
        protected_start = episode.precursor_start - buffer
        protected_end = episode.event_time + buffer
        if window_end > protected_start and window_start < protected_end:
            return WindowLabel(None, episode.event_time, None, "episode_buffer")

    return WindowLabel("NORMAL", None, None)
