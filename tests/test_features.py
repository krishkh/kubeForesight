import pandas as pd
import pytest

from modules.constants import FEATURE_COLUMNS
from modules.data_loading import SyntheticStreams
from modules.features import build_feature_table, compute_window_features


def test_compute_window_features_combines_all_streams():
    timestamps = pd.to_datetime([
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:00:30Z",
    ])
    metrics = pd.DataFrame({
        "timestamp": timestamps,
        "memory_bytes": [50.0, 75.0],
        "memory_limit_bytes": [100.0, 100.0],
        "cpu_millicores": [20.0, 80.0],
        "cpu_limit_millicores": [100.0, 100.0],
        "latency_ms": [100.0, 400.0],
    })
    logs = pd.DataFrame({
        "timestamp": timestamps,
        "log_level": ["WARN", "ERROR"],
        "message": [
            "request timeout while retry backing off",
            "Liveness probe failed: deadline exceeded",
        ],
    })
    events = pd.DataFrame({
        "timestamp": [timestamps[1]],
        "type": ["Warning"],
        "reason": ["Unhealthy"],
    })

    result = compute_window_features(logs, metrics, events)

    assert set(result) == set(FEATURE_COLUMNS)
    assert result["mem_pct_mean"] == pytest.approx(0.625)
    assert result["cpu_pct_max"] == pytest.approx(0.8)
    assert result["cpu_pct_slope"] > 0
    assert result["latency_baseline_ratio_slope"] > 0
    assert result["warn_ratio"] == 0.5
    assert result["error_ratio"] == 0.5
    assert result["max_severity_run"] == 2
    assert result["timeout_density"] > 0
    assert result["unhealthy_event_count"] == 1


def test_empty_streams_produce_zero_features():
    result = compute_window_features(
        pd.DataFrame(columns=["timestamp", "log_level", "message"]),
        pd.DataFrame(columns=[
            "timestamp", "memory_bytes", "memory_limit_bytes",
            "cpu_millicores", "cpu_limit_millicores", "latency_ms",
        ]),
        pd.DataFrame(columns=["timestamp", "type", "reason"]),
    )
    assert set(result) == set(FEATURE_COLUMNS)
    assert all(value == 0.0 for value in result.values())


def test_kubernetes_event_features_sum_reported_event_counts():
    timestamp = pd.Timestamp("2026-01-01T00:00:30Z")
    events = pd.DataFrame({
        "timestamp": [timestamp, timestamp],
        "type": ["Warning", "Warning"],
        "reason": ["BackOff", "Unhealthy"],
        "count": [5, 3],
    })
    result = compute_window_features(
        pd.DataFrame(columns=["timestamp", "log_level", "message"]),
        pd.DataFrame(columns=[
            "timestamp", "memory_bytes", "memory_limit_bytes",
            "cpu_millicores", "cpu_limit_millicores", "latency_ms",
        ]),
        events,
    )
    assert result["warning_event_count"] == 8
    assert result["backoff_event_count"] == 5
    assert result["unhealthy_event_count"] == 3


def test_build_feature_table_slices_timestamped_streams():
    timestamps = pd.to_datetime([
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:00:30Z",
        "2026-01-01T00:01:00Z",
        "2026-01-01T00:01:30Z",
        "2026-01-01T00:02:00Z",
    ]).astype("datetime64[ns, UTC]")
    metrics = pd.DataFrame({
        "timestamp": timestamps,
        "pod_name": ["pod"] * 5,
        "namespace": ["prod"] * 5,
        "profile": ["service"] * 5,
        "memory_bytes": [50.0, 55.0, 60.0, 65.0, 70.0],
        "memory_limit_bytes": [100.0] * 5,
        "cpu_millicores": [20.0, 30.0, 40.0, 50.0, 60.0],
        "cpu_limit_millicores": [100.0] * 5,
        "latency_ms": [100.0, 110.0, 120.0, 130.0, 140.0],
    })
    logs = pd.DataFrame({
        "timestamp": timestamps,
        "pod_name": ["pod"] * 5,
        "namespace": ["prod"] * 5,
        "profile": ["service"] * 5,
        "log_level": ["INFO", "INFO", "WARN", "ERROR", "INFO"],
        "message": ["ok", "ok", "slow", "failed timeout", "ok"],
    })
    events = pd.DataFrame(columns=[
        "timestamp", "pod_name", "namespace", "profile", "type", "reason",
    ])
    ground_truth = pd.DataFrame(columns=[
        "pod_name", "namespace", "profile", "category", "precursor_start",
        "precursor_end", "event_time",
    ])
    table = build_feature_table(
        SyntheticStreams(logs, metrics, events, ground_truth),
        window_seconds=60,
        stride_seconds=30,
    )
    assert not table.empty
    assert table["log_count"].max() > 0
    assert table["mem_pct_mean"].max() > 0
