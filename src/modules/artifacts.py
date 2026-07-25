"""Persist and load model bundles plus human-readable metadata."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib


def save_model_bundle(bundle: dict, model_dir: str | Path) -> Path:
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = model_dir / "model_bundle.joblib"
    joblib.dump(bundle, bundle_path)
    metadata = {
        key: bundle[key]
        for key in (
            "feature_columns", "stage2_feature_columns",
            "anomaly_feature_columns",
            "keyword_baseline_feature_columns", "classes", "held_out_profile",
            "training_profiles", "seed", "training_window_count",
            "stage2_training_window_count", "anomaly_threshold",
        )
    }
    metadata["created_at"] = datetime.now(timezone.utc).isoformat()
    (model_dir / "model_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    return bundle_path


def load_model_bundle(model_dir: str | Path) -> dict:
    path = Path(model_dir) / "model_bundle.joblib"
    if not path.exists():
        raise FileNotFoundError(f"Model bundle not found: {path}")
    return joblib.load(path)
