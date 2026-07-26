"""Window raw telemetry consistently for single and series inference."""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

from .features import compute_window_features


def telemetry_frames(
    metric_records: Iterable[dict],
    log_records: Iterable[dict],
    event_records: Iterable[dict],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    metrics = pd.DataFrame(list(metric_records))
    logs = pd.DataFrame(
        list(log_records),
        columns=["timestamp", "log_level", "message"],
    )
    events = pd.DataFrame(
        list(event_records),
        columns=["timestamp", "type", "reason", "message", "count"],
    )
    for frame in (metrics, logs, events):
        if not frame.empty:
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
            frame.sort_values("timestamp", inplace=True)
            frame.reset_index(drop=True, inplace=True)
    return metrics, logs, events


def raw_window_count(
    series_start: pd.Timestamp,
    series_end: pd.Timestamp,
    window_seconds: int = 60,
    stride_seconds: int = 30,
) -> int:
    duration = (series_end - series_start).total_seconds()
    if duration < window_seconds:
        return 0
    return int((duration - window_seconds) // stride_seconds) + 1


def engineer_raw_series_windows(
    logs: pd.DataFrame,
    metrics: pd.DataFrame,
    events: pd.DataFrame,
    baseline: dict[str, float],
    series_start: pd.Timestamp,
    series_end: pd.Timestamp,
    window_seconds: int = 60,
    stride_seconds: int = 30,
    minimum_metric_samples: int = 2,
) -> list[dict]:
    count = raw_window_count(
        series_start, series_end, window_seconds, stride_seconds
    )
    window_delta = pd.Timedelta(seconds=window_seconds)
    stride_delta = pd.Timedelta(seconds=stride_seconds)
    windows = []

    for index in range(count):
        window_start = series_start + index * stride_delta
        window_end = window_start + window_delta
        window_metrics = metrics.loc[
            (metrics["timestamp"] >= window_start)
            & (metrics["timestamp"] < window_end)
        ]
        window_logs = logs.loc[
            (logs["timestamp"] >= window_start)
            & (logs["timestamp"] < window_end)
        ]
        window_events = events.loc[
            (events["timestamp"] >= window_start)
            & (events["timestamp"] < window_end)
        ]
        if len(window_metrics) < minimum_metric_samples:
            windows.append({
                "index": index,
                "window_start": window_start,
                "window_end": window_end,
                "data_status": "INSUFFICIENT_DATA",
                "engineered_features": None,
            })
            continue
        windows.append({
            "index": index,
            "window_start": window_start,
            "window_end": window_end,
            "data_status": "VALID",
            "engineered_features": compute_window_features(
                window_logs,
                window_metrics,
                window_events,
                baseline=baseline,
            ),
        })
    return windows
