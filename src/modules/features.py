"""Sliding-window feature engineering across all three telemetry streams."""

from __future__ import annotations

import re
from collections.abc import Iterable

import numpy as np
import pandas as pd

from .constants import FEATURE_COLUMNS, METADATA_COLUMNS
from .data_loading import SyntheticStreams
from .labeling import label_window

_KEYWORDS = {
    "timeout_density": re.compile(r"timeout|deadline exceeded|starved", re.I),
    "failure_keyword_density": re.compile(
        r"failed|failure|exited|denied|exceeded|pressure|thrashing", re.I
    ),
    "backoff_keyword_density": re.compile(
        r"back.?off|restarting|retry backing off", re.I
    ),
    "oom_keyword_density": re.compile(
        r"oomkilled|out.of.memory|heap pressure|memory.*quota|memory.*allocation",
        re.I,
    ),
    "probe_keyword_density": re.compile(
        r"liveness probe failed|readiness probe failed|probe timeout|health check.*deadline",
        re.I,
    ),
}

_SEVERITY = {"DEBUG": 0, "INFO": 1, "WARN": 2, "ERROR": 3}


def _slope_per_minute(
    timestamps: pd.Series, values: pd.Series
) -> float:
    if len(values) < 2:
        return 0.0
    seconds = (timestamps - timestamps.iloc[0]).dt.total_seconds().to_numpy()
    if np.ptp(seconds) == 0:
        return 0.0
    return float(np.polyfit(seconds, values.to_numpy(dtype=float), 1)[0] * 60.0)


def _longest_severity_run(levels: Iterable[str]) -> int:
    longest = current = 0
    for level in levels:
        if level in {"WARN", "ERROR"}:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _has_escalation(levels: Iterable[str]) -> int:
    sequence = [_SEVERITY.get(level, 0) for level in levels]
    seen_info = False
    seen_warn = False
    for severity in sequence:
        if severity <= 1:
            seen_info = True
        elif severity == 2 and seen_info:
            seen_warn = True
        elif severity >= 3 and seen_info and seen_warn:
            return 1
    return 0


def compute_window_features(
    logs: pd.DataFrame,
    metrics: pd.DataFrame,
    events: pd.DataFrame,
    baseline: dict[str, float] | None = None,
) -> dict[str, float]:
    result = {feature: 0.0 for feature in FEATURE_COLUMNS}

    if not metrics.empty:
        metrics = metrics.sort_values("timestamp")
        memory_pct = (
            metrics["memory_bytes"].astype(float)
            / metrics["memory_limit_bytes"].replace(0, np.nan).astype(float)
        )
        cpu_pct = (
            metrics["cpu_millicores"].astype(float)
            / metrics["cpu_limit_millicores"].replace(0, np.nan).astype(float)
        )
        baseline = baseline or {}
        memory_baseline = float(
            baseline.get("memory_bytes", metrics["memory_bytes"].iloc[0])
        ) or 1.0
        cpu_baseline = float(
            baseline.get("cpu_millicores", metrics["cpu_millicores"].iloc[0])
        ) or 1.0
        latency_baseline = float(
            baseline.get("latency_ms", metrics["latency_ms"].iloc[0])
        ) or 1.0
        memory_relative = metrics["memory_bytes"].astype(float) / memory_baseline
        cpu_relative = metrics["cpu_millicores"].astype(float) / cpu_baseline
        latency_relative = metrics["latency_ms"].astype(float) / latency_baseline
        result.update({
            "mem_pct_mean": float(memory_pct.mean()),
            "mem_pct_max": float(memory_pct.max()),
            "mem_pct_slope": _slope_per_minute(metrics["timestamp"], memory_pct),
            "cpu_pct_mean": float(cpu_pct.mean()),
            "cpu_pct_max": float(cpu_pct.max()),
            "cpu_pct_slope": _slope_per_minute(metrics["timestamp"], cpu_pct),
            "mem_baseline_ratio_mean": float(memory_relative.mean()),
            "mem_baseline_ratio_max": float(memory_relative.max()),
            "cpu_baseline_ratio_mean": float(cpu_relative.mean()),
            "cpu_baseline_ratio_max": float(cpu_relative.max()),
            "latency_baseline_ratio_mean": float(latency_relative.mean()),
            "latency_baseline_ratio_max": float(latency_relative.max()),
            "latency_baseline_ratio_slope": _slope_per_minute(
                metrics["timestamp"], latency_relative
            ),
        })

    if not logs.empty:
        logs = logs.sort_values("timestamp")
        levels = logs["log_level"].astype(str).str.upper()
        messages = logs["message"].astype(str)
        log_count = len(logs)
        result["log_count"] = float(log_count)
        for level in ("DEBUG", "INFO", "WARN", "ERROR"):
            result[f"{level.lower()}_ratio"] = float((levels == level).sum() / log_count)
        result["max_severity_run"] = float(_longest_severity_run(levels))
        result["escalation_flag"] = float(_has_escalation(levels))
        for feature, pattern in _KEYWORDS.items():
            result[feature] = float(messages.str.contains(pattern).sum() / log_count)

    if not events.empty:
        types = events["type"].astype(str)
        reasons = events["reason"].astype(str)
        counts = (
            pd.to_numeric(events["count"], errors="coerce").fillna(1.0)
            if "count" in events
            else pd.Series(1.0, index=events.index)
        )
        result.update({
            "normal_event_count": float(counts[types == "Normal"].sum()),
            "warning_event_count": float(counts[types == "Warning"].sum()),
            "backoff_event_count": float(counts[reasons == "BackOff"].sum()),
            "unhealthy_event_count": float(counts[reasons == "Unhealthy"].sum()),
            "killing_event_count": float(counts[reasons == "Killing"].sum()),
        })

    return result


def _slice_window(
    frame: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp
) -> pd.DataFrame:
    timestamps = frame["timestamp"].astype("int64").to_numpy()
    left = timestamps.searchsorted(start.value, side="left")
    right = timestamps.searchsorted(end.value, side="left")
    return frame.iloc[left:right]


def _array_slope_per_minute(timestamps: np.ndarray, values: np.ndarray) -> float:
    if len(values) < 2:
        return 0.0
    seconds = (timestamps - timestamps[0]).astype(float) / 1_000_000_000
    centered = seconds - seconds.mean()
    denominator = float(np.dot(centered, centered))
    if denominator == 0:
        return 0.0
    return float(np.dot(centered, values - values.mean()) / denominator * 60.0)


def _window_indices(
    timestamps: np.ndarray, start_ns: int, end_ns: int
) -> tuple[int, int]:
    return (
        int(timestamps.searchsorted(start_ns, side="left")),
        int(timestamps.searchsorted(end_ns, side="left")),
    )


def _compute_array_window_features(
    arrays: dict[str, np.ndarray], start_ns: int, end_ns: int
) -> dict[str, float]:
    result = {feature: 0.0 for feature in FEATURE_COLUMNS}

    left, right = _window_indices(arrays["metric_time"], start_ns, end_ns)
    if right > left:
        times = arrays["metric_time"][left:right]
        memory_pct = arrays["memory_pct"][left:right]
        cpu_pct = arrays["cpu_pct"][left:right]
        memory_relative = arrays["memory_relative"][left:right]
        cpu_relative = arrays["cpu_relative"][left:right]
        latency_relative = arrays["latency_relative"][left:right]
        result.update({
            "mem_pct_mean": float(memory_pct.mean()),
            "mem_pct_max": float(memory_pct.max()),
            "mem_pct_slope": _array_slope_per_minute(times, memory_pct),
            "cpu_pct_mean": float(cpu_pct.mean()),
            "cpu_pct_max": float(cpu_pct.max()),
            "cpu_pct_slope": _array_slope_per_minute(times, cpu_pct),
            "mem_baseline_ratio_mean": float(memory_relative.mean()),
            "mem_baseline_ratio_max": float(memory_relative.max()),
            "cpu_baseline_ratio_mean": float(cpu_relative.mean()),
            "cpu_baseline_ratio_max": float(cpu_relative.max()),
            "latency_baseline_ratio_mean": float(latency_relative.mean()),
            "latency_baseline_ratio_max": float(latency_relative.max()),
            "latency_baseline_ratio_slope": _array_slope_per_minute(
                times, latency_relative
            ),
        })

    left, right = _window_indices(arrays["log_time"], start_ns, end_ns)
    if right > left:
        levels = arrays["levels"][left:right]
        messages = arrays["messages"][left:right]
        count = len(levels)
        result["log_count"] = float(count)
        for level in ("DEBUG", "INFO", "WARN", "ERROR"):
            result[f"{level.lower()}_ratio"] = float(np.sum(levels == level) / count)
        result["max_severity_run"] = float(_longest_severity_run(levels))
        result["escalation_flag"] = float(_has_escalation(levels))
        for feature, pattern in _KEYWORDS.items():
            result[feature] = float(
                sum(bool(pattern.search(message)) for message in messages) / count
            )

    left, right = _window_indices(arrays["event_time"], start_ns, end_ns)
    if right > left:
        types = arrays["event_types"][left:right]
        reasons = arrays["event_reasons"][left:right]
        counts = arrays["event_counts"][left:right]
        result.update({
            "normal_event_count": float(np.sum(counts[types == "Normal"])),
            "warning_event_count": float(np.sum(counts[types == "Warning"])),
            "backoff_event_count": float(np.sum(counts[reasons == "BackOff"])),
            "unhealthy_event_count": float(
                np.sum(counts[reasons == "Unhealthy"])
            ),
            "killing_event_count": float(np.sum(counts[reasons == "Killing"])),
        })
    return result


def build_feature_table(
    streams: SyntheticStreams,
    window_seconds: int = 60,
    stride_seconds: int = 30,
    normal_buffer_s: int = 120,
) -> pd.DataFrame:
    """Create one labeled feature row per eligible pod window."""
    if window_seconds <= 0 or stride_seconds <= 0:
        raise ValueError("window_seconds and stride_seconds must be positive")

    rows: list[dict] = []
    pod_keys = (
        streams.metrics[["pod_name", "namespace", "profile"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    )
    window_delta = pd.Timedelta(seconds=window_seconds)
    stride = f"{stride_seconds}s"

    for pod_name, namespace, profile in pod_keys:
        pod_filter = (
            (streams.metrics["pod_name"] == pod_name)
            & (streams.metrics["namespace"] == namespace)
        )
        pod_metrics = streams.metrics.loc[pod_filter].reset_index(drop=True)
        pod_logs = streams.app_logs.loc[
            (streams.app_logs["pod_name"] == pod_name)
            & (streams.app_logs["namespace"] == namespace)
        ].reset_index(drop=True)
        pod_events = streams.events.loc[
            (streams.events["pod_name"] == pod_name)
            & (streams.events["namespace"] == namespace)
        ].reset_index(drop=True)
        pod_episodes = streams.ground_truth.loc[
            (streams.ground_truth["pod_name"] == pod_name)
            & (streams.ground_truth["namespace"] == namespace)
        ]
        memory_limit = pod_metrics["memory_limit_bytes"].to_numpy(dtype=float)
        cpu_limit = pod_metrics["cpu_limit_millicores"].to_numpy(dtype=float)
        memory_values = pod_metrics["memory_bytes"].to_numpy(dtype=float)
        cpu_values = pod_metrics["cpu_millicores"].to_numpy(dtype=float)
        latency_values = pod_metrics["latency_ms"].to_numpy(dtype=float)
        baseline_samples = min(120, len(pod_metrics))
        memory_baseline = float(np.median(memory_values[:baseline_samples]))
        cpu_baseline = float(np.median(cpu_values[:baseline_samples]))
        latency_baseline = float(np.median(latency_values[:baseline_samples]))
        arrays = {
            "metric_time": pod_metrics["timestamp"].astype("int64").to_numpy(),
            "memory_pct": np.divide(
                memory_values,
                memory_limit,
                out=np.zeros(len(pod_metrics), dtype=float),
                where=memory_limit != 0,
            ),
            "cpu_pct": np.divide(
                cpu_values,
                cpu_limit,
                out=np.zeros(len(pod_metrics), dtype=float),
                where=cpu_limit != 0,
            ),
            "memory_relative": memory_values / max(memory_baseline, 1e-9),
            "cpu_relative": cpu_values / max(cpu_baseline, 1e-9),
            "latency_relative": latency_values / max(latency_baseline, 1e-9),
            "log_time": pod_logs["timestamp"].astype("int64").to_numpy(),
            "levels": pod_logs["log_level"].astype(str).str.upper().to_numpy(),
            "messages": pod_logs["message"].astype(str).to_numpy(),
            "event_time": pod_events["timestamp"].astype("int64").to_numpy(),
            "event_types": pod_events["type"].astype(str).to_numpy(),
            "event_reasons": pod_events["reason"].astype(str).to_numpy(),
            "event_counts": (
                pd.to_numeric(
                    pod_events["count"], errors="coerce"
                ).fillna(1.0).to_numpy(dtype=float)
                if "count" in pod_events
                else np.ones(len(pod_events), dtype=float)
            ),
        }

        first_end = pod_metrics["timestamp"].min().ceil(stride) + window_delta
        last_end = pod_metrics["timestamp"].max().floor(stride)
        for window_end in pd.date_range(first_end, last_end, freq=stride):
            window_start = window_end - window_delta
            label = label_window(
                window_start, window_end, pod_episodes, normal_buffer_s
            )
            if label.label is None:
                continue

            features = _compute_array_window_features(
                arrays, window_start.value, window_end.value
            )
            rows.append({
                "pod_name": pod_name,
                "namespace": namespace,
                "profile": profile,
                "window_start": window_start,
                "window_end": window_end,
                "label": label.label,
                "event_time": label.event_time,
                "lead_time_seconds": label.lead_time_seconds,
                **features,
            })

    result = pd.DataFrame(rows, columns=METADATA_COLUMNS + FEATURE_COLUMNS)
    return result.sort_values(["window_end", "pod_name"]).reset_index(drop=True)
