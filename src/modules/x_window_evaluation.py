"""Evaluate configurable rolling-majority protocols over saved predictions."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

from .alerting import (
    apply_x_window_protocol,
    is_stage2_uncertain,
    prediction_vote,
)
from .constants import CLASSES
from .evaluation import classification_metrics


def _add_uncertainty(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    probability_columns = [
        f"probability_{class_name}" for class_name in CLASSES
    ]
    missing = set(probability_columns) - set(result)
    if missing:
        raise ValueError(
            f"Predictions are missing probability columns: {sorted(missing)}"
        )
    ranked = [
        sorted(values, reverse=True)
        for values in result[probability_columns].to_numpy(dtype=float)
    ]
    result["stage2_probability_margin"] = [
        values[0] - values[1] for values in ranked
    ]
    result["stage2_is_uncertain"] = [
        is_stage2_uncertain(confidence, margin)
        for confidence, margin in zip(
            result["stage2_confidence"],
            result["stage2_probability_margin"],
            strict=True,
        )
    ]
    return result


def _evaluate_one_x(
    frame: pd.DataFrame,
    confirmation_windows: int,
    stride_seconds: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    decision_rows = []
    event_rows = []
    for (split_name, pod_name, namespace), group in frame.groupby(
        ["split", "pod_name", "namespace"], sort=False
    ):
        group = group.sort_values("window_end")
        protocol_windows = [
            {
                "index": local_index,
                "source_index": int(row.Index),
                "window_end": row.window_end.to_pydatetime(),
                "data_status": "VALID",
                "vote": prediction_vote(
                    row.predicted_class,
                    bool(row.stage2_is_uncertain),
                ),
            }
            for local_index, row in enumerate(group.itertuples())
        ]
        protocol = apply_x_window_protocol(
            protocol_windows,
            confirmation_windows,
            stride_seconds,
        )
        for decision in protocol["decisions"]:
            source = frame.loc[int(decision["source_index"])]
            operational_prediction = (
                decision["confirmed_class"]
                if decision["status"] == "CONFIRMED_FAULT"
                else "NORMAL"
            )
            decision_rows.append({
                "split": split_name,
                "x": confirmation_windows,
                "pod_name": pod_name,
                "namespace": namespace,
                "profile": source["profile"],
                "window_end": source["window_end"],
                "label": source["label"],
                "event_time": source["event_time"],
                "lead_time_seconds": source["lead_time_seconds"],
                "status": decision["status"],
                "confirmed_class": decision["confirmed_class"],
                "operational_prediction": operational_prediction,
                "active_alert_class": decision["active_alert_class"],
                "abstain_count": decision["abstain_count"],
            })
        for event in protocol["alert_events"]:
            event_rows.append({
                "split": split_name,
                "x": confirmation_windows,
                "pod_name": pod_name,
                "namespace": namespace,
                **event,
            })
    return pd.DataFrame(decision_rows), pd.DataFrame(event_rows)


def _false_alert_runs(
    decisions: pd.DataFrame, stride_seconds: int
) -> pd.DataFrame:
    rows = []
    for (split_name, x, pod_name, namespace), group in decisions.groupby(
        ["split", "x", "pod_name", "namespace"], sort=False
    ):
        group = group.sort_values("window_end")
        active = None
        start = None
        end = None
        length = 0

        def finish():
            if active is not None:
                rows.append({
                    "split": split_name,
                    "x": x,
                    "pod_name": pod_name,
                    "namespace": namespace,
                    "predicted_class": active,
                    "run_length": length,
                    "run_start": start,
                    "run_end": end,
                })

        previous_time = None
        for row in group.itertuples():
            false_class = (
                row.operational_prediction
                if row.label == "NORMAL"
                and row.operational_prediction != "NORMAL"
                else None
            )
            contiguous = (
                previous_time is not None
                and row.window_end - previous_time
                == pd.Timedelta(seconds=stride_seconds)
            )
            if false_class == active and active is not None and contiguous:
                length += 1
                end = row.window_end
            else:
                finish()
                active = false_class
                start = row.window_end if false_class is not None else None
                end = start
                length = 1 if false_class is not None else 0
            previous_time = row.window_end
        finish()
    return pd.DataFrame(rows, columns=[
        "split", "x", "pod_name", "namespace", "predicted_class",
        "run_length", "run_start", "run_end",
    ])


def _episode_results(
    source: pd.DataFrame, decisions: pd.DataFrame, x: int
) -> pd.DataFrame:
    episodes = (
        source.loc[source["label"] != "NORMAL", [
            "split", "pod_name", "namespace", "profile", "label", "event_time"
        ]]
        .drop_duplicates()
    )
    rows = []
    for episode in episodes.itertuples(index=False):
        matching = decisions.loc[
            (decisions["split"] == episode.split)
            & (decisions["pod_name"] == episode.pod_name)
            & (decisions["namespace"] == episode.namespace)
            & (decisions["event_time"] == episode.event_time)
            & (decisions["operational_prediction"] == episode.label)
        ]
        detected = not matching.empty
        rows.append({
            "split": episode.split,
            "x": x,
            "pod_name": episode.pod_name,
            "namespace": episode.namespace,
            "profile": episode.profile,
            "category": episode.label,
            "event_time": episode.event_time,
            "detected": detected,
            "earliest_alert_lead_time_seconds": (
                float(matching["lead_time_seconds"].max())
                if detected
                else None
            ),
        })
    return pd.DataFrame(rows, columns=[
        "split", "x", "pod_name", "namespace", "profile", "category",
        "event_time", "detected", "earliest_alert_lead_time_seconds",
    ])


def analyze_x_windows(
    predictions: pd.DataFrame,
    x_values: list[int],
    stride_seconds: int = 30,
) -> dict[str, pd.DataFrame]:
    if not x_values or any(x < 2 for x in x_values):
        raise ValueError("Every x value must be at least 2")
    frame = predictions.copy().reset_index(drop=True)
    frame["window_end"] = pd.to_datetime(frame["window_end"], utc=True)
    frame["event_time"] = pd.to_datetime(
        frame["event_time"], utc=True, errors="coerce"
    )
    frame = _add_uncertainty(frame)

    all_decisions = []
    all_events = []
    all_episodes = []
    for x in sorted(set(x_values)):
        decisions, events = _evaluate_one_x(frame, x, stride_seconds)
        all_decisions.append(decisions)
        all_events.append(events)
        all_episodes.append(_episode_results(frame, decisions, x))
    decisions = pd.concat(all_decisions, ignore_index=True)
    events = pd.concat(all_events, ignore_index=True)
    episodes = pd.concat(all_episodes, ignore_index=True)
    false_runs = _false_alert_runs(decisions, stride_seconds)

    metric_frames = []
    summary_rows = []
    confusion_matrices = {}
    for (split_name, x), group in decisions.groupby(["split", "x"]):
        model_name = f"x_window_majority_x{x}"
        metric_frames.append(classification_metrics(
            group["label"],
            group["operational_prediction"],
            split_name,
            model_name,
        ).assign(x=x))
        cpu = classification_metrics(
            group["label"],
            group["operational_prediction"],
            split_name,
            model_name,
        )
        cpu = cpu.loc[cpu["class"] == "CPU_OVERLOAD_RISK"].iloc[0]
        split_episodes = episodes.loc[
            (episodes["split"] == split_name) & (episodes["x"] == x)
        ]
        split_runs = false_runs.loc[
            (false_runs["split"] == split_name)
            & (false_runs["x"] == x)
        ]
        summary_rows.append({
            "split": split_name,
            "x": x,
            "decisions": len(group),
            "accuracy": accuracy_score(
                group["label"], group["operational_prediction"]
            ),
            "macro_f1": f1_score(
                group["label"],
                group["operational_prediction"],
                labels=CLASSES,
                average="macro",
                zero_division=0,
            ),
            "decision_coverage": float(
                group["status"].isin(
                    ["CONFIRMED_NORMAL", "CONFIRMED_FAULT"]
                ).mean()
            ),
            "no_consensus_rate": float(
                (group["status"] == "NO_CONSENSUS").mean()
            ),
            "insufficient_data_rate": float(
                (group["status"] == "INSUFFICIENT_DATA").mean()
            ),
            "cpu_precision": cpu["precision"],
            "cpu_recall": cpu["recall"],
            "cpu_f1": cpu["f1"],
            "normal_false_alert_windows": int(
                (
                    (group["label"] == "NORMAL")
                    & (group["operational_prediction"] != "NORMAL")
                ).sum()
            ),
            "normal_false_alert_runs": len(split_runs),
            "episodes_detected": int(split_episodes["detected"].sum()),
            "episodes_total": len(split_episodes),
            "median_earliest_lead_time_seconds": float(
                split_episodes.loc[
                    split_episodes["detected"],
                    "earliest_alert_lead_time_seconds",
                ].median()
            ),
        })
        confusion_matrices[(split_name, x)] = pd.DataFrame(
            confusion_matrix(
                group["label"],
                group["operational_prediction"],
                labels=CLASSES,
            ),
            index=CLASSES,
            columns=CLASSES,
        )

    return {
        "summary": pd.DataFrame(summary_rows),
        "per_class_metrics": pd.concat(metric_frames, ignore_index=True),
        "decisions": decisions,
        "alert_events": events,
        "false_alert_runs": false_runs,
        "episode_results": episodes,
        "confusion_matrices": confusion_matrices,
    }


def write_x_window_reports(result: dict, output_dir: str | Path) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    result["summary"].to_csv(
        output_dir / "x_window_summary.csv", index=False
    )
    result["per_class_metrics"].to_csv(
        output_dir / "x_window_per_class_metrics.csv", index=False
    )
    result["episode_results"].to_csv(
        output_dir / "x_window_episode_lead_times.csv", index=False
    )
    result["false_alert_runs"].to_csv(
        output_dir / "x_window_false_alert_runs.csv", index=False
    )
    result["decisions"].to_csv(
        output_dir / "x_window_decisions.csv", index=False
    )
    result["alert_events"].to_csv(
        output_dir / "x_window_alert_events.csv", index=False
    )
    for (split_name, x), matrix in result["confusion_matrices"].items():
        matrix.to_csv(
            output_dir / f"confusion_matrix_{split_name}_x{x}.csv"
        )

    summary = result["summary"].sort_values(["split", "x"])
    lines = [
        "# X-Window Confirmation Analysis",
        "",
        "Uncertain non-NORMAL predictions abstain. NO_CONSENSUS and "
        "INSUFFICIENT_DATA mean no alert for operational metrics.",
        "",
        "| Split | x | Accuracy | Macro F1 | CPU P | CPU R | CPU F1 | "
        "False alert runs | Episodes | Median lead (s) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary.itertuples(index=False):
        lines.append(
            f"| {row.split} | {row.x} | {row.accuracy:.4f} | "
            f"{row.macro_f1:.3f} | {row.cpu_precision:.3f} | "
            f"{row.cpu_recall:.3f} | {row.cpu_f1:.3f} | "
            f"{row.normal_false_alert_runs} | "
            f"{row.episodes_detected}/{row.episodes_total} | "
            f"{row.median_earliest_lead_time_seconds:.0f} |"
        )
    lines.extend([
        "",
        "These are retrospective synthetic-data results. The held-out profile "
        "already influenced protocol design and is exploratory, not an "
        "untouched final test.",
    ])
    (output_dir / "x_window_summary.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    (output_dir / "x_window_summary.json").write_text(
        result["summary"].to_json(orient="records", indent=2),
        encoding="utf-8",
    )
