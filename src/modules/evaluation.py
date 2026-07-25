"""Evaluation tables, lead-time summaries, and report serialization."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from sklearn.metrics import ConfusionMatrixDisplay, classification_report, confusion_matrix

from .constants import CLASSES
from .modeling import predict_keyword_baseline, predict_logistic, predict_two_stage


def classification_metrics(
    y_true: pd.Series, y_pred, split_name: str, model_name: str
) -> pd.DataFrame:
    report = classification_report(
        y_true,
        y_pred,
        labels=CLASSES,
        output_dict=True,
        zero_division=0,
    )
    rows = []
    for class_name in CLASSES:
        values = report[class_name]
        rows.append({
            "split": split_name,
            "model": model_name,
            "class": class_name,
            "precision": values["precision"],
            "recall": values["recall"],
            "f1": values["f1-score"],
            "support": int(values["support"]),
        })
    rows.append({
        "split": split_name,
        "model": model_name,
        "class": "MACRO_AVG",
        "precision": report["macro avg"]["precision"],
        "recall": report["macro avg"]["recall"],
        "f1": report["macro avg"]["f1-score"],
        "support": int(report["macro avg"]["support"]),
    })
    return pd.DataFrame(rows)


def _episode_lead_times(
    frame: pd.DataFrame, predictions, split_name: str
) -> pd.DataFrame:
    evaluated = frame[[
        "pod_name", "namespace", "profile", "label", "event_time",
        "lead_time_seconds",
    ]].copy()
    evaluated["prediction"] = predictions
    true_positives = evaluated.loc[
        (evaluated["label"] != "NORMAL")
        & (evaluated["label"] == evaluated["prediction"])
        & evaluated["event_time"].notna()
    ]
    if true_positives.empty:
        return pd.DataFrame(columns=[
            "split", "pod_name", "namespace", "profile", "category",
            "event_time", "earliest_alert_lead_time_seconds",
        ])
    grouped = (
        true_positives.groupby(
            ["pod_name", "namespace", "profile", "label", "event_time"],
            as_index=False,
        )["lead_time_seconds"]
        .max()
        .rename(columns={
            "label": "category",
            "lead_time_seconds": "earliest_alert_lead_time_seconds",
        })
    )
    grouped.insert(0, "split", split_name)
    return grouped


def _save_confusion_plot(y_true, y_pred, title: str, path: Path) -> None:
    matrix = confusion_matrix(y_true, y_pred, labels=CLASSES)
    figure, axis = plt.subplots(figsize=(9, 7))
    ConfusionMatrixDisplay(matrix, display_labels=CLASSES).plot(
        ax=axis, xticks_rotation=35, colorbar=False
    )
    axis.set_title(title)
    figure.tight_layout()
    figure.savefig(path, dpi=160)
    plt.close(figure)


def evaluate_bundle(
    bundle: dict,
    split_frames: dict[str, pd.DataFrame],
    report_dir: str | Path,
) -> dict:
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    metric_frames = []
    lead_frames = []
    prediction_frames = []
    summary = {}

    for split_name, frame in split_frames.items():
        two_stage = predict_two_stage(bundle, frame)
        logistic = predict_logistic(bundle, frame)
        keyword = predict_keyword_baseline(bundle, frame)
        predictions = {
            "two_stage": two_stage["predicted_class"].to_numpy(),
            "logistic_regression": logistic,
            "keyword_baseline": keyword,
        }
        for model_name, predicted in predictions.items():
            metric_frames.append(classification_metrics(
                frame["label"], predicted, split_name, model_name
            ))
        lead_frames.append(_episode_lead_times(
            frame, predictions["two_stage"], split_name
        ))

        output = frame[[
            "pod_name", "namespace", "profile", "window_start", "window_end",
            "label", "event_time", "lead_time_seconds",
        ]].copy()
        output["split"] = split_name
        output = pd.concat([output, two_stage], axis=1)
        prediction_frames.append(output)

        gate_false_positive = float(
            two_stage.loc[frame["label"] == "NORMAL", "stage1_is_anomaly"].mean()
        )
        gate_risk_recall = float(
            two_stage.loc[frame["label"] != "NORMAL", "stage1_is_anomaly"].mean()
        )
        disagreement = float(
            (
                two_stage["stage1_is_anomaly"]
                & (two_stage["stage2_prediction"] == "NORMAL")
            ).mean()
        )
        summary[split_name] = {
            "windows": len(frame),
            "stage1_normal_false_positive_rate": gate_false_positive,
            "stage1_risk_recall": gate_risk_recall,
            "stage1_stage2_disagreement_rate": disagreement,
        }
        _save_confusion_plot(
            frame["label"],
            predictions["two_stage"],
            f"Two-stage confusion matrix — {split_name}",
            report_dir / f"confusion_matrix_{split_name}.png",
        )
        pd.DataFrame(
            confusion_matrix(
                frame["label"], predictions["two_stage"], labels=CLASSES
            ),
            index=CLASSES,
            columns=CLASSES,
        ).to_csv(report_dir / f"confusion_matrix_{split_name}.csv")

    metrics = pd.concat(metric_frames, ignore_index=True)
    lead_times = pd.concat(lead_frames, ignore_index=True)
    predictions = pd.concat(prediction_frames, ignore_index=True)
    metrics.to_csv(report_dir / "per_class_metrics.csv", index=False)
    lead_times.to_csv(report_dir / "episode_lead_times.csv", index=False)
    predictions.to_csv(report_dir / "predictions.csv", index=False)
    (report_dir / "metrics.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return {
        "metrics": metrics,
        "lead_times": lead_times,
        "predictions": predictions,
        "summary": summary,
    }
