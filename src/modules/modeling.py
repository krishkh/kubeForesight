"""Leak-safe profile splitting, model fitting, and two-stage inference."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .constants import (
    ANOMALY_FEATURE_COLUMNS,
    CLASSES,
    FEATURE_COLUMNS,
    KEYWORD_BASELINE_FEATURE_COLUMNS,
    STAGE2_FEATURE_COLUMNS,
)


@dataclass(frozen=True)
class DataSplits:
    train: pd.DataFrame
    in_distribution_test: pd.DataFrame
    held_out_test: pd.DataFrame


def split_by_profile_and_time(
    frame: pd.DataFrame,
    held_out_profile: str,
    train_fraction: float = 0.7,
) -> DataSplits:
    """Hold out one profile entirely and time-split every training profile."""
    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be between 0 and 1")
    if held_out_profile not in set(frame["profile"]):
        raise ValueError(f"Unknown held-out profile: {held_out_profile}")

    held_out = frame.loc[frame["profile"] == held_out_profile].copy()
    development = frame.loc[frame["profile"] != held_out_profile].copy()
    train_parts = []
    test_parts = []
    for _, profile_frame in development.groupby("profile", sort=True):
        times = profile_frame["window_end"].sort_values().unique()
        cutoff_index = min(len(times) - 1, max(1, int(len(times) * train_fraction)))
        cutoff = times[cutoff_index]
        train_parts.append(profile_frame.loc[profile_frame["window_end"] < cutoff])
        test_parts.append(profile_frame.loc[profile_frame["window_end"] >= cutoff])

    return DataSplits(
        pd.concat(train_parts).sort_values("window_end").reset_index(drop=True),
        pd.concat(test_parts).sort_values("window_end").reset_index(drop=True),
        held_out.sort_values("window_end").reset_index(drop=True),
    )


def _sample_stage2_training(
    train: pd.DataFrame, seed: int, normal_to_risk_ratio: float = 3.0
) -> pd.DataFrame:
    risk = train.loc[train["label"] != "NORMAL"]
    normal = train.loc[train["label"] == "NORMAL"]
    if risk.empty:
        raise ValueError("Stage 2 training requires precursor risk windows")
    normal_count = min(len(normal), int(len(risk) * normal_to_risk_ratio))
    sampled_normal = normal.sample(n=normal_count, random_state=seed)
    return pd.concat([risk, sampled_normal]).sample(
        frac=1.0, random_state=seed
    ).reset_index(drop=True)


def fit_model_bundle(
    train: pd.DataFrame,
    held_out_profile: str,
    seed: int = 42,
) -> dict:
    """Fit Stage 1 on normal data and Stage 2/baseline on labeled data."""
    X_normal = train.loc[
        train["label"] == "NORMAL", ANOMALY_FEATURE_COLUMNS
    ]
    if X_normal.empty:
        raise ValueError("Isolation Forest training requires NORMAL windows")

    isolation_forest = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", IsolationForest(
            n_estimators=200,
            contamination=0.05,
            random_state=seed,
            n_jobs=-1,
        )),
    ])
    isolation_forest.fit(X_normal)
    normal_scores = -isolation_forest.decision_function(X_normal)
    training_risk_X = train.loc[
        train["label"] != "NORMAL", ANOMALY_FEATURE_COLUMNS
    ]
    risk_scores = -isolation_forest.decision_function(training_risk_X)
    risk_recall_threshold = float(np.quantile(risk_scores, 0.05))
    normal_fpr_cap_threshold = float(np.quantile(normal_scores, 0.90))
    anomaly_threshold = max(
        risk_recall_threshold, normal_fpr_cap_threshold
    )

    stage2_train = _sample_stage2_training(train, seed)
    X_stage2 = stage2_train[STAGE2_FEATURE_COLUMNS]
    y_stage2 = stage2_train["label"]
    missing_classes = set(CLASSES) - set(y_stage2)
    if missing_classes:
        raise ValueError(
            f"Stage 2 training is missing classes: {sorted(missing_classes)}"
        )

    random_forest = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", RandomForestClassifier(
            n_estimators=300,
            class_weight="balanced",
            random_state=seed,
            n_jobs=-1,
        )),
    ])
    random_forest.fit(X_stage2, y_stage2)

    logistic_regression = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("model", LogisticRegression(
            max_iter=2000,
            class_weight="balanced",
            random_state=seed,
        )),
    ])
    logistic_regression.fit(X_stage2, y_stage2)

    keyword_baseline = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", RandomForestClassifier(
            n_estimators=200,
            class_weight="balanced",
            random_state=seed,
            n_jobs=-1,
        )),
    ])
    keyword_baseline.fit(
        stage2_train[KEYWORD_BASELINE_FEATURE_COLUMNS], y_stage2
    )

    return {
        "isolation_forest": isolation_forest,
        "random_forest": random_forest,
        "logistic_regression": logistic_regression,
        "keyword_baseline": keyword_baseline,
        "feature_columns": FEATURE_COLUMNS,
        "stage2_feature_columns": STAGE2_FEATURE_COLUMNS,
        "anomaly_feature_columns": ANOMALY_FEATURE_COLUMNS,
        "keyword_baseline_feature_columns": KEYWORD_BASELINE_FEATURE_COLUMNS,
        "classes": CLASSES,
        "held_out_profile": held_out_profile,
        "training_profiles": sorted(set(train["profile"])),
        "seed": seed,
        "anomaly_threshold": anomaly_threshold,
        "training_window_count": len(train),
        "stage2_training_window_count": len(stage2_train),
    }


def predict_two_stage(bundle: dict, frame: pd.DataFrame) -> pd.DataFrame:
    """Apply the anomaly gate and then classify anomalous windows."""
    X = frame[bundle["feature_columns"]]
    stage2_X = frame[
        bundle.get("stage2_feature_columns", bundle["feature_columns"])
    ]
    anomaly_X = frame[bundle["anomaly_feature_columns"]]
    anomaly_scores = -bundle["isolation_forest"].decision_function(anomaly_X)
    gate_is_anomaly = anomaly_scores >= bundle["anomaly_threshold"]
    stage2_predictions = bundle["random_forest"].predict(stage2_X)
    probabilities = bundle["random_forest"].predict_proba(stage2_X)
    probability_classes = list(
        bundle["random_forest"].named_steps["model"].classes_
    )

    final_predictions = np.where(
        gate_is_anomaly, stage2_predictions, "NORMAL"
    )
    result = pd.DataFrame({
        "predicted_class": final_predictions,
        "stage1_is_anomaly": gate_is_anomaly,
        "stage1_anomaly_score": anomaly_scores,
        "stage2_prediction": stage2_predictions,
        "stage2_confidence": probabilities.max(axis=1),
    }, index=frame.index)
    for index, class_name in enumerate(probability_classes):
        result[f"probability_{class_name}"] = probabilities[:, index]
    return result


def predict_logistic(bundle: dict, frame: pd.DataFrame) -> np.ndarray:
    return bundle["logistic_regression"].predict(
        frame[bundle.get("stage2_feature_columns", bundle["feature_columns"])]
    )


def predict_keyword_baseline(bundle: dict, frame: pd.DataFrame) -> np.ndarray:
    """Apply the log/keyword-only classifier fitted on training profiles."""
    return bundle["keyword_baseline"].predict(
        frame[bundle["keyword_baseline_feature_columns"]]
    )
