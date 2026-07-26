import joblib
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from api.main import create_app
from modules.constants import (
    ANOMALY_FEATURE_COLUMNS,
    CLASSES,
    FEATURE_COLUMNS,
    KEYWORD_BASELINE_FEATURE_COLUMNS,
)


def _write_small_model_bundle(model_dir):
    rng = np.random.default_rng(42)
    rows_per_class = 6
    X = rng.normal(
        size=(len(CLASSES) * rows_per_class, len(FEATURE_COLUMNS))
    )
    y = np.repeat(CLASSES, rows_per_class)

    isolation_forest = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", IsolationForest(n_estimators=5, random_state=42)),
    ])
    anomaly_indexes = [
        FEATURE_COLUMNS.index(name) for name in ANOMALY_FEATURE_COLUMNS
    ]
    isolation_forest.fit(X[:rows_per_class, anomaly_indexes])

    random_forest = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", RandomForestClassifier(n_estimators=10, random_state=42)),
    ])
    random_forest.fit(X, y)

    bundle = {
        "isolation_forest": isolation_forest,
        "random_forest": random_forest,
        "feature_columns": FEATURE_COLUMNS,
        "anomaly_feature_columns": ANOMALY_FEATURE_COLUMNS,
        "keyword_baseline_feature_columns": KEYWORD_BASELINE_FEATURE_COLUMNS,
        "classes": CLASSES,
        "held_out_profile": "fixture-held-out",
        "training_profiles": ["fixture-a", "fixture-b"],
        "seed": 42,
        "training_window_count": len(X),
        "anomaly_threshold": float("-inf"),
    }
    model_dir.mkdir(parents=True)
    joblib.dump(bundle, model_dir / "model_bundle.joblib")
    return X[rows_per_class]


def test_health_is_degraded_when_model_is_missing(tmp_path):
    app = create_app(tmp_path / "missing")
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "degraded"
        assert response.json()["model_ready"] is False


def test_prediction_returns_503_when_model_is_missing(tmp_path):
    app = create_app(tmp_path / "missing")
    with TestClient(app) as client:
        response = client.post("/predict", json={"features": {}})
        assert response.status_code == 503


def test_predict_success_with_loaded_fixture_model(tmp_path):
    model_dir = tmp_path / "models"
    feature_values = _write_small_model_bundle(model_dir)
    payload = {
        "features": dict(zip(FEATURE_COLUMNS, feature_values, strict=True))
    }

    app = create_app(model_dir)
    with TestClient(app) as client:
        response = client.post("/predict", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["predicted_class"] in CLASSES
    assert body["stage1_is_anomaly"] is True
    assert 0 <= body["stage2_probability_margin"] <= 1
    assert isinstance(body["stage2_is_uncertain"], bool)
    assert set(body["class_probabilities"]) == set(CLASSES)
    assert sum(body["class_probabilities"].values()) == pytest.approx(1.0)


def _raw_window_payload():
    return {
        "window_start": "2026-01-01T10:00:00Z",
        "window_end": "2026-01-01T10:01:00Z",
        "baseline": {
            "memory_bytes": 400_000_000,
            "cpu_millicores": 200,
            "latency_ms": 400,
        },
        "metrics": [
            {
                "timestamp": f"2026-01-01T10:00:{second:02d}Z",
                "cpu_millicores": cpu,
                "cpu_limit_millicores": 800,
                "memory_bytes": memory,
                "memory_limit_bytes": 1_000_000_000,
                "latency_ms": latency,
            }
            for second, cpu, memory, latency in [
                (0, 400, 410_000_000, 500),
                (15, 520, 420_000_000, 700),
                (30, 650, 430_000_000, 1_000),
                (45, 760, 440_000_000, 1_400),
            ]
        ],
        "logs": [
            {
                "timestamp": "2026-01-01T10:00:05Z",
                "log_level": "INFO",
                "message": "processing image batch",
            },
            {
                "timestamp": "2026-01-01T10:00:25Z",
                "log_level": "WARN",
                "message": "render operation slow, approaching timeout",
            },
            {
                "timestamp": "2026-01-01T10:00:48Z",
                "log_level": "ERROR",
                "message": "request timeout: render deadline exceeded",
            },
        ],
        "events": [],
        "actual_class": "CPU_OVERLOAD_RISK",
    }


def test_predict_raw_window_engineers_features_and_compares_actual_class(
    tmp_path,
):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post(
            "/predict/raw-window", json=_raw_window_payload()
        )

    assert response.status_code == 200
    body = response.json()
    assert body["actual_class"] == "CPU_OVERLOAD_RISK"
    assert body["matches_actual"] == (
        body["predicted_class"] == body["actual_class"]
    )
    assert set(body["engineered_features"]) == set(FEATURE_COLUMNS)
    assert body["engineered_features"]["cpu_pct_slope"] > 0
    assert body["engineered_features"]["timeout_density"] > 0


def test_predict_raw_window_rejects_non_60_second_window(tmp_path):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    payload = _raw_window_payload()
    payload["window_end"] = "2026-01-01T10:02:00Z"
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post("/predict/raw-window", json=payload)

    assert response.status_code == 422
    assert "exactly 60 seconds" in response.json()["detail"]


def _raw_series_payload():
    start = pd.Timestamp("2026-01-01T10:00:00Z")
    metrics = []
    for seconds in range(0, 300, 15):
        timestamp = start + pd.Timedelta(seconds=seconds)
        metrics.append({
            "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
            "cpu_millicores": 200 + seconds,
            "cpu_limit_millicores": 1000,
            "memory_bytes": 400_000_000 + seconds * 100_000,
            "memory_limit_bytes": 1_200_000_000,
            "latency_ms": 200 + seconds * 2,
        })
    return {
        "series_start": "2026-01-01T10:00:00Z",
        "series_end": "2026-01-01T10:05:00Z",
        "confirmation_windows": 3,
        "baseline": {
            "memory_bytes": 400_000_000,
            "cpu_millicores": 200,
            "latency_ms": 200,
        },
        "metrics": metrics,
        "logs": [
            {
                "timestamp": "2026-01-01T10:00:20Z",
                "log_level": "INFO",
                "message": "processing request",
            },
            {
                "timestamp": "2026-01-01T10:03:20Z",
                "log_level": "WARN",
                "message": "cpu pressure increasing",
            },
        ],
        "events": [],
        "expected_final_class": "CPU_OVERLOAD_RISK",
    }


def test_predict_raw_series_returns_windows_decisions_and_summary(tmp_path):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post(
            "/predict/raw-series", json=_raw_series_payload()
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["series"]["windows_generated"] == 9
    assert body["series"]["warmup_windows"] == 2
    assert len(body["windows"]) == 9
    assert len(body["decisions"]) == 7
    assert body["summary"]["decisions_generated"] == 7
    assert all(
        decision["window_indices"]
        == list(range(index, index + 3))
        for index, decision in enumerate(body["decisions"])
    )
    assert all(
        window["data_status"] == "VALID" for window in body["windows"]
    )
    assert body["protocol"]["majority_required"] == 2


def test_raw_series_first_window_matches_raw_window_features(tmp_path):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    series_payload = _raw_series_payload()
    raw_payload = {
        "window_start": series_payload["series_start"],
        "window_end": "2026-01-01T10:01:00Z",
        "baseline": series_payload["baseline"],
        "metrics": series_payload["metrics"][:4],
        "logs": [series_payload["logs"][0]],
        "events": [],
    }
    app = create_app(model_dir)

    with TestClient(app) as client:
        series = client.post(
            "/predict/raw-series", json=series_payload
        ).json()
        single = client.post("/predict/raw-window", json=raw_payload).json()

    assert (
        series["windows"][0]["engineered_features"]
        == single["engineered_features"]
    )


def test_raw_series_reports_insufficient_windows_without_fabrication(
    tmp_path,
):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    payload = _raw_series_payload()
    payload["metrics"] = (
        payload["metrics"][:4] + payload["metrics"][-4:]
    )
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post("/predict/raw-series", json=payload)

    assert response.status_code == 200, response.text
    body = response.json()
    insufficient = [
        window
        for window in body["windows"]
        if window["data_status"] == "INSUFFICIENT_DATA"
    ]
    assert insufficient
    assert all(window["prediction"] is None for window in insufficient)
    assert any(
        decision["status"] == "INSUFFICIENT_DATA"
        for decision in body["decisions"]
    )


def test_raw_series_rejects_x_larger_than_generated_window_count(tmp_path):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    payload = _raw_series_payload()
    payload["confirmation_windows"] = 10
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post("/predict/raw-series", json=payload)

    assert response.status_code == 422
    assert "does not contain enough windows" in response.json()["detail"]


def test_raw_series_rejects_duration_not_divisible_by_stride(tmp_path):
    model_dir = tmp_path / "models"
    _write_small_model_bundle(model_dir)
    payload = _raw_series_payload()
    payload["series_end"] = "2026-01-01T10:05:10Z"
    app = create_app(model_dir)

    with TestClient(app) as client:
        response = client.post("/predict/raw-series", json=payload)

    assert response.status_code == 422
    assert "divisible by 30 seconds" in response.json()["detail"]
