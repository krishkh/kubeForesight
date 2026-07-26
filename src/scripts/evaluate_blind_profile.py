"""Evaluate the frozen model once on a pre-registered blind profile."""

import argparse
import hashlib
import json
from pathlib import Path

import pandas as pd

from modules.artifacts import load_model_bundle
from modules.evaluation import evaluate_bundle
from modules.x_window_evaluation import (
    analyze_x_windows,
    write_x_window_reports,
)

BLIND_PROFILE = "search-indexer"
BLIND_SEED = 20260726


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--features",
        default="artifacts/blind_profile/window_features.csv",
    )
    parser.add_argument("--model-dir", default="artifacts/models")
    parser.add_argument(
        "--output-dir",
        default="artifacts/reports/blind_search_indexer",
    )
    parser.add_argument("--x", nargs="+", type=int, default=[2, 3, 4])
    args = parser.parse_args(argv)
    if any(value < 2 for value in args.x):
        parser.error("--x values must all be at least 2")
    return args


def _load_features(path):
    frame = pd.read_csv(path, low_memory=False)
    for column in ("window_start", "window_end", "event_time"):
        frame[column] = pd.to_datetime(
            frame[column], format="mixed", utc=True, errors="coerce"
        )
    profiles = set(frame["profile"])
    if profiles != {BLIND_PROFILE}:
        raise ValueError(
            f"Expected only {BLIND_PROFILE}, found {sorted(profiles)}"
        )
    return frame


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_summary(path, evaluation, x_result):
    raw = evaluation["metrics"].loc[
        evaluation["metrics"]["model"] == "two_stage"
    ]
    x_summary = x_result["summary"]
    lines = [
        "# Frozen-Model Blind Profile Evaluation",
        "",
        "Profile: `search-indexer`  ",
        f"Feature windows: {len(evaluation['predictions']):,}  ",
        "Independent episodes: 16 (4 per fault category)",
        "",
        "## Per-window model",
        "",
        "| Class | Precision | Recall | F1 | Support |",
        "|---|---:|---:|---:|---:|",
    ]
    for _, row in raw.iterrows():
        lines.append(
            f"| {row['class']} | {row['precision']:.3f} | "
            f"{row['recall']:.3f} | {row['f1']:.3f} | "
            f"{int(row['support'])} |"
        )
    lines.extend([
        "",
        "## X-window protocol",
        "",
        "| x | Accuracy | Macro F1 | CPU P | CPU R | CPU F1 | "
        "False runs | Episodes | Median lead |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for row in x_summary.sort_values("x").itertuples(index=False):
        lines.append(
            f"| {row.x} | {row.accuracy:.4f} | {row.macro_f1:.3f} | "
            f"{row.cpu_precision:.3f} | {row.cpu_recall:.3f} | "
            f"{row.cpu_f1:.3f} | {row.normal_false_alert_runs} | "
            f"{row.episodes_detected}/{row.episodes_total} | "
            f"{row.median_earliest_lead_time_seconds:.0f}s |"
        )
    lines.extend([
        "",
        "The model, feature definitions, uncertainty thresholds, and x-window "
        "rules were frozen before this profile was generated. This remains "
        "synthetic evidence from the same simulator implementation, not a "
        "production accuracy claim.",
    ])
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    args = parse_args()
    features = _load_features(args.features)
    bundle = load_model_bundle(args.model_dir)
    if BLIND_PROFILE in set(bundle["training_profiles"]):
        raise ValueError("Blind profile appears in model training profiles")

    output_dir = Path(args.output_dir)
    evaluation = evaluate_bundle(
        bundle,
        {"blind_search_indexer": features},
        output_dir,
    )
    x_result = analyze_x_windows(
        evaluation["predictions"],
        x_values=args.x,
        stride_seconds=30,
    )
    write_x_window_reports(x_result, output_dir / "x_window")

    model_path = Path(args.model_dir) / "model_bundle.joblib"
    manifest = {
        "profile": BLIND_PROFILE,
        "seed": BLIND_SEED,
        "simulation_hours": 48,
        "episodes_per_pod": 4,
        "replicas": 4,
        "independent_episodes": 16,
        "model_sha256": _sha256(model_path),
        "model_training_profiles": bundle["training_profiles"],
        "model_held_out_profile": bundle["held_out_profile"],
        "feature_windows": len(features),
        "label_counts": {
            key: int(value)
            for key, value in features["label"].value_counts().items()
        },
        "x_values": sorted(set(args.x)),
    }
    (output_dir / "blind_evaluation_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    _write_summary(
        output_dir / "blind_summary.md", evaluation, x_result
    )
    print(f"Saved frozen blind evaluation to {output_dir}")
    print((output_dir / "blind_summary.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
