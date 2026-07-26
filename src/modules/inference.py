"""Validated single-window inference shared by API and future consumers."""

from __future__ import annotations

import math

import pandas as pd

from .alerting import is_stage2_uncertain, probability_margin
from .modeling import predict_two_stage


def validate_feature_payload(
    bundle: dict, features: dict[str, float]
) -> dict[str, float]:
    required = set(bundle["feature_columns"])
    supplied = set(features)
    missing = required - supplied
    extra = supplied - required
    if missing or extra:
        problems = []
        if missing:
            problems.append(f"missing={sorted(missing)}")
        if extra:
            problems.append(f"extra={sorted(extra)}")
        raise ValueError("Feature schema mismatch: " + ", ".join(problems))

    ordered = {}
    for feature in bundle["feature_columns"]:
        value = float(features[feature])
        if not math.isfinite(value):
            raise ValueError(f"Feature {feature} must be finite")
        ordered[feature] = value
    return ordered


def predict_feature_window(
    bundle: dict, features: dict[str, float]
) -> dict:
    ordered = validate_feature_payload(bundle, features)
    frame = pd.DataFrame([ordered], columns=bundle["feature_columns"])
    prediction = predict_two_stage(bundle, frame).iloc[0]
    probabilities = {
        class_name: float(prediction.get(f"probability_{class_name}", 0.0))
        for class_name in bundle["classes"]
    }
    margin = probability_margin(probabilities)
    stage2_confidence = float(prediction["stage2_confidence"])
    return {
        "predicted_class": str(prediction["predicted_class"]),
        "stage1_is_anomaly": bool(prediction["stage1_is_anomaly"]),
        "stage1_anomaly_score": float(prediction["stage1_anomaly_score"]),
        "stage2_confidence": stage2_confidence,
        "stage2_probability_margin": margin,
        "stage2_is_uncertain": is_stage2_uncertain(
            stage2_confidence, margin
        ),
        "class_probabilities": probabilities,
    }
