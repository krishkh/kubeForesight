import pandas as pd

from modules.constants import CLASSES
from modules.x_window_evaluation import (
    analyze_x_windows,
    write_x_window_reports,
)


def _prediction_frame():
    start = pd.Timestamp("2026-01-01T00:00:00Z")
    predictions = [
        "NORMAL",
        "CPU_OVERLOAD_RISK",
        "CPU_OVERLOAD_RISK",
        "NORMAL",
        "NORMAL",
        "NORMAL",
    ]
    rows = []
    for index, predicted in enumerate(predictions):
        probabilities = {class_name: 0.025 for class_name in CLASSES}
        probabilities[predicted] = 0.9
        rows.append({
            "pod_name": "pod-1",
            "namespace": "prod",
            "profile": "profile-a",
            "window_start": start + pd.Timedelta(seconds=index * 30),
            "window_end": start + pd.Timedelta(seconds=60 + index * 30),
            "label": "NORMAL",
            "event_time": None,
            "lead_time_seconds": None,
            "split": "held_out",
            "predicted_class": predicted,
            "stage1_is_anomaly": predicted != "NORMAL",
            "stage1_anomaly_score": 0.1,
            "stage2_prediction": predicted,
            "stage2_confidence": 0.9,
            **{
                f"probability_{class_name}": value
                for class_name, value in probabilities.items()
            },
        })
    return pd.DataFrame(rows)


def test_analyze_x_windows_creates_one_decision_per_rolling_group():
    result = analyze_x_windows(_prediction_frame(), [2, 3])
    decisions = result["decisions"]
    assert len(decisions.loc[decisions["x"] == 2]) == 5
    assert len(decisions.loc[decisions["x"] == 3]) == 4
    assert set(result["summary"]["x"]) == {2, 3}


def test_write_x_window_reports_creates_expected_artifacts(tmp_path):
    result = analyze_x_windows(_prediction_frame(), [2, 3])
    write_x_window_reports(result, tmp_path)
    expected = {
        "x_window_summary.csv",
        "x_window_summary.json",
        "x_window_summary.md",
        "x_window_per_class_metrics.csv",
        "x_window_episode_lead_times.csv",
        "x_window_false_alert_runs.csv",
        "x_window_decisions.csv",
        "x_window_alert_events.csv",
        "confusion_matrix_held_out_x2.csv",
        "confusion_matrix_held_out_x3.csv",
    }
    assert expected.issubset(path.name for path in tmp_path.iterdir())
