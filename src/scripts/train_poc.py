"""Train, evaluate, and persist the same-day POC model bundle."""

import argparse
from pathlib import Path

import pandas as pd

from modules.artifacts import save_model_bundle
from modules.constants import DEFAULT_HELD_OUT_PROFILE
from modules.evaluation import evaluate_bundle
from modules.modeling import fit_model_bundle, split_by_profile_and_time


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--features", default="artifacts/window_features.csv"
    )
    parser.add_argument("--artifacts-dir", default="artifacts")
    parser.add_argument(
        "--held-out-profile", default=DEFAULT_HELD_OUT_PROFILE
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--train-fraction", type=float, default=0.7)
    return parser.parse_args(argv)


def _load_features(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path, low_memory=False)
    for column in ("window_start", "window_end", "event_time"):
        frame[column] = pd.to_datetime(
            frame[column], format="mixed", utc=True, errors="coerce"
        )
    return frame


def _write_summary(
    path: Path,
    bundle: dict,
    evaluation: dict,
) -> None:
    metrics = evaluation["metrics"]
    held_out = metrics.loc[
        (metrics["split"] == "held_out")
        & (metrics["model"] == "two_stage")
    ]
    macro = metrics.loc[metrics["class"] == "MACRO_AVG"]
    lines = [
        "# Kubernetes Fault Prediction POC Results",
        "",
        f"- Training profiles: {', '.join(bundle['training_profiles'])}",
        f"- Held-out profile: {bundle['held_out_profile']}",
        f"- Training windows: {bundle['training_window_count']:,}",
        f"- Seed: {bundle['seed']}",
        "",
        "## Model comparison",
        "",
        "| Split | Model | Macro F1 |",
        "|---|---|---:|",
    ]
    for _, row in macro.iterrows():
        lines.append(
            f"| {row['split']} | {row['model']} | {row['f1']:.3f} |"
        )
    lines.extend([
        "",
        "## Held-out profile: two-stage model",
        "",
        "| Class | Precision | Recall | F1 | Support |",
        "|---|---:|---:|---:|---:|",
    ])
    for _, row in held_out.iterrows():
        lines.append(
            f"| {row['class']} | {row['precision']:.3f} | "
            f"{row['recall']:.3f} | {row['f1']:.3f} | "
            f"{int(row['support'])} |"
        )
    lines.extend([
        "",
        "## Isolation Forest gate",
        "",
        "| Split | Normal false-positive rate | Risk recall |",
        "|---|---:|---:|",
    ])
    for split_name, values in evaluation["summary"].items():
        lines.append(
            f"| {split_name} | "
            f"{values['stage1_normal_false_positive_rate']:.3f} | "
            f"{values['stage1_risk_recall']:.3f} |"
        )
    lines.extend([
        "",
        "## Episode lead time",
        "",
        "| Split | Category | Detected episodes | Median earliest lead time (s) |",
        "|---|---|---:|---:|",
    ])
    lead_times = evaluation["lead_times"]
    if lead_times.empty:
        lines.append("| — | — | 0 | — |")
    else:
        grouped = lead_times.groupby(
            ["split", "category"]
        )["earliest_alert_lead_time_seconds"].agg(["count", "median"])
        for (split_name, category), row in grouped.iterrows():
            lines.append(
                f"| {split_name} | {category} | {int(row['count'])} | "
                f"{row['median']:.0f} |"
            )
    lines.extend([
        "",
        "These results use synthetic data. They validate pipeline plumbing and "
        "cross-profile evaluation, not production-cluster performance. The "
        "current held-out set contains three independent episodes per risk "
        "category; overlapping windows are not independent samples.",
    ])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    args = parse_args()
    features = _load_features(args.features)
    splits = split_by_profile_and_time(
        features, args.held_out_profile, args.train_fraction
    )
    bundle = fit_model_bundle(splits.train, args.held_out_profile, args.seed)

    artifacts_dir = Path(args.artifacts_dir)
    model_path = save_model_bundle(bundle, artifacts_dir / "models")
    evaluation = evaluate_bundle(
        bundle,
        {
            "in_distribution": splits.in_distribution_test,
            "held_out": splits.held_out_test,
        },
        artifacts_dir / "reports",
    )
    _write_summary(
        artifacts_dir / "reports" / "poc_summary.md", bundle, evaluation
    )
    print(f"Saved model bundle to {model_path}")
    print(f"Saved evaluation reports to {artifacts_dir / 'reports'}")


if __name__ == "__main__":
    main()
