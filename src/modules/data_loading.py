"""Load and validate the four synthetic CSV streams."""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass(frozen=True)
class SyntheticStreams:
    app_logs: pd.DataFrame
    metrics: pd.DataFrame
    events: pd.DataFrame
    ground_truth: pd.DataFrame


EXPECTED_COLUMNS = {
    "app_logs.csv": {
        "timestamp", "pod_name", "namespace", "log_level", "message", "profile",
    },
    "metrics.csv": {
        "timestamp", "pod_name", "namespace", "cpu_millicores",
        "cpu_limit_millicores", "memory_bytes", "memory_limit_bytes",
        "latency_ms", "profile",
    },
    "k8s_events.csv": {
        "timestamp", "namespace", "involved_pod", "type", "reason", "message",
        "count", "profile",
    },
    "ground_truth_episodes.csv": {
        "pod_name", "namespace", "profile", "category", "precursor_start",
        "precursor_end", "event_time",
    },
}


def _read_csv(data_dir: Path, filename: str) -> pd.DataFrame:
    path = data_dir / filename
    if not path.exists():
        raise FileNotFoundError(f"Required synthetic stream not found: {path}")
    frame = pd.read_csv(path)
    missing = EXPECTED_COLUMNS[filename] - set(frame.columns)
    if missing:
        raise ValueError(f"{filename} is missing columns: {sorted(missing)}")
    return frame


def _parse_timestamp_column(frame: pd.DataFrame, column: str) -> None:
    try:
        parsed = pd.to_datetime(
            frame[column], format="mixed", utc=True, errors="raise"
        )
        frame[column] = parsed.astype("datetime64[ns, UTC]")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid ISO-8601 timestamp in column {column}") from exc


def load_synthetic_streams(data_dir: str | Path) -> SyntheticStreams:
    """Load CSVs, normalize pod naming, parse mixed ISO timestamps, and sort."""
    data_dir = Path(data_dir)
    app_logs = _read_csv(data_dir, "app_logs.csv")
    metrics = _read_csv(data_dir, "metrics.csv")
    events = _read_csv(data_dir, "k8s_events.csv").rename(
        columns={"involved_pod": "pod_name"}
    )
    ground_truth = _read_csv(data_dir, "ground_truth_episodes.csv")

    _parse_timestamp_column(app_logs, "timestamp")
    _parse_timestamp_column(metrics, "timestamp")
    _parse_timestamp_column(events, "timestamp")
    for column in ("precursor_start", "precursor_end", "event_time"):
        _parse_timestamp_column(ground_truth, column)

    key = ["pod_name", "namespace"]
    app_logs = app_logs.sort_values(key + ["timestamp"]).reset_index(drop=True)
    metrics = metrics.sort_values(key + ["timestamp"]).reset_index(drop=True)
    events = events.sort_values(key + ["timestamp"]).reset_index(drop=True)
    ground_truth = ground_truth.sort_values(key + ["event_time"]).reset_index(
        drop=True
    )

    return SyntheticStreams(app_logs, metrics, events, ground_truth)
