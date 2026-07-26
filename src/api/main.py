"""FastAPI application serving the saved cross-profile POC model."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Request

from modules.alerting import (
    apply_x_window_protocol,
    prediction_vote,
)
from modules.artifacts import load_model_bundle
from modules.features import compute_window_features
from modules.inference import predict_feature_window
from modules.raw_windowing import (
    engineer_raw_series_windows,
    raw_window_count,
    telemetry_frames,
)

from .schemas import (
    BatchPredictionRequest,
    HealthResponse,
    PredictionRequest,
    PredictionResponse,
    RawSeriesPredictionRequest,
    RawSeriesPredictionResponse,
    RawWindowPredictionRequest,
    RawWindowPredictionResponse,
)


def create_app(model_dir: str | Path | None = None) -> FastAPI:
    resolved_model_dir = Path(
        model_dir or os.getenv("MODEL_DIR", "artifacts/models")
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            application.state.model_bundle = load_model_bundle(
                resolved_model_dir
            )
            application.state.model_error = None
        except (FileNotFoundError, OSError, ValueError) as exc:
            application.state.model_bundle = None
            application.state.model_error = str(exc)
        yield
        application.state.model_bundle = None

    application = FastAPI(
        title="Kubernetes Fault Prediction POC",
        version="0.1.0",
        description=(
            "Two-stage synthetic-data POC: Isolation Forest anomaly gate "
            "followed by a Random Forest fault classifier."
        ),
        lifespan=lifespan,
    )

    def require_bundle(request: Request) -> dict:
        bundle = request.app.state.model_bundle
        if bundle is None:
            raise HTTPException(
                status_code=503,
                detail=request.app.state.model_error or "Model is unavailable",
            )
        return bundle

    @application.get("/health", response_model=HealthResponse)
    def health(request: Request):
        ready = request.app.state.model_bundle is not None
        return HealthResponse(
            status="ok" if ready else "degraded",
            model_ready=ready,
            detail=None if ready else request.app.state.model_error,
        )

    @application.get("/model-info")
    def model_info(request: Request):
        bundle = require_bundle(request)
        return {
            "classes": bundle["classes"],
            "feature_columns": bundle["feature_columns"],
            "stage2_feature_columns": bundle.get(
                "stage2_feature_columns", bundle["feature_columns"]
            ),
            "training_profiles": bundle["training_profiles"],
            "held_out_profile": bundle["held_out_profile"],
            "seed": bundle["seed"],
            "training_window_count": bundle["training_window_count"],
        }

    @application.post("/predict", response_model=PredictionResponse)
    def predict(payload: PredictionRequest, request: Request):
        bundle = require_bundle(request)
        try:
            return predict_feature_window(bundle, payload.features)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.post(
        "/predict/batch", response_model=list[PredictionResponse]
    )
    def predict_batch(payload: BatchPredictionRequest, request: Request):
        bundle = require_bundle(request)
        try:
            return [
                predict_feature_window(bundle, window.features)
                for window in payload.windows
            ]
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @application.post(
        "/predict/raw-window", response_model=RawWindowPredictionResponse
    )
    def predict_raw_window(
        payload: RawWindowPredictionRequest, request: Request
    ):
        bundle = require_bundle(request)
        if payload.window_start.tzinfo is None or payload.window_end.tzinfo is None:
            raise HTTPException(
                status_code=422,
                detail="window_start and window_end must include a timezone",
            )
        duration_s = (
            payload.window_end - payload.window_start
        ).total_seconds()
        if duration_s != 60:
            raise HTTPException(
                status_code=422,
                detail=f"Window duration must be exactly 60 seconds, got {duration_s}",
            )

        samples = [*payload.metrics, *payload.logs, *payload.events]
        outside = [
            sample.timestamp.isoformat()
            for sample in samples
            if sample.timestamp.tzinfo is None
            or not (
                payload.window_start
                <= sample.timestamp
                < payload.window_end
            )
        ]
        if outside:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Every sample timestamp must be timezone-aware and inside "
                    f"[window_start, window_end); invalid={outside}"
                ),
            )

        metrics, logs, events = telemetry_frames(
            [sample.model_dump() for sample in payload.metrics],
            [sample.model_dump() for sample in payload.logs],
            [sample.model_dump() for sample in payload.events],
        )

        features = compute_window_features(
            logs,
            metrics,
            events,
            baseline=payload.baseline.model_dump(),
        )
        try:
            prediction = predict_feature_window(bundle, features)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        actual_class = payload.actual_class
        return {
            **prediction,
            "engineered_features": features,
            "actual_class": actual_class,
            "matches_actual": (
                prediction["predicted_class"] == actual_class
                if actual_class is not None
                else None
            ),
        }

    @application.post(
        "/predict/raw-series", response_model=RawSeriesPredictionResponse
    )
    def predict_raw_series(
        payload: RawSeriesPredictionRequest, request: Request
    ):
        bundle = require_bundle(request)
        if (
            payload.series_start.tzinfo is None
            or payload.series_end.tzinfo is None
        ):
            raise HTTPException(
                status_code=422,
                detail="series_start and series_end must include a timezone",
            )
        duration_s = (
            payload.series_end - payload.series_start
        ).total_seconds()
        if duration_s <= 0:
            raise HTTPException(
                status_code=422,
                detail="series_end must be later than series_start",
            )
        if duration_s > 3600:
            raise HTTPException(
                status_code=422,
                detail="Raw series duration must not exceed 3600 seconds",
            )
        if duration_s % 30 != 0:
            raise HTTPException(
                status_code=422,
                detail="Raw series duration must be divisible by 30 seconds",
            )

        series_start = pd.Timestamp(payload.series_start)
        series_end = pd.Timestamp(payload.series_end)
        generated_count = raw_window_count(series_start, series_end)
        if generated_count < payload.confirmation_windows:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Raw series does not contain enough windows: "
                    f"generated={generated_count}, "
                    f"confirmation_windows={payload.confirmation_windows}"
                ),
            )

        samples = [*payload.metrics, *payload.logs, *payload.events]
        outside = [
            sample.timestamp.isoformat()
            for sample in samples
            if sample.timestamp.tzinfo is None
            or not (
                payload.series_start
                <= sample.timestamp
                < payload.series_end
            )
        ]
        if outside:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Every sample timestamp must be timezone-aware and inside "
                    f"[series_start, series_end); invalid={outside}"
                ),
            )

        metrics, logs, events = telemetry_frames(
            [sample.model_dump() for sample in payload.metrics],
            [sample.model_dump() for sample in payload.logs],
            [sample.model_dump() for sample in payload.events],
        )
        windows = engineer_raw_series_windows(
            logs,
            metrics,
            events,
            baseline=payload.baseline.model_dump(),
            series_start=series_start,
            series_end=series_end,
        )
        protocol_windows = []
        response_windows = []
        for window in windows:
            prediction = None
            vote = None
            if window["data_status"] == "VALID":
                try:
                    prediction = predict_feature_window(
                        bundle, window["engineered_features"]
                    )
                except (TypeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=422, detail=str(exc)
                    ) from exc
                vote = prediction_vote(
                    prediction["predicted_class"],
                    prediction["stage2_is_uncertain"],
                )
            protocol_windows.append({
                "index": window["index"],
                "window_end": window["window_end"].to_pydatetime(),
                "data_status": window["data_status"],
                "vote": vote,
            })
            response_windows.append({
                **window,
                "prediction": prediction,
                "vote": vote,
            })

        protocol_result = apply_x_window_protocol(
            protocol_windows,
            payload.confirmation_windows,
            stride_seconds=30,
        )
        decisions = [
            {
                key: value
                for key, value in decision.items()
                if key != "source_index"
            }
            for decision in protocol_result["decisions"]
        ]
        active_alert = protocol_result["active_alert_class"]
        expected = payload.expected_final_class
        observed_final = active_alert or "NORMAL"
        valid_count = sum(
            window["data_status"] == "VALID" for window in windows
        )
        return {
            "protocol": {
                "window_seconds": 60,
                "stride_seconds": 30,
                "confirmation_windows": payload.confirmation_windows,
                "majority_required": protocol_result["majority_required"],
                "uncertain_fault_policy": "ABSTAIN",
            },
            "series": {
                "series_start": payload.series_start,
                "series_end": payload.series_end,
                "windows_generated": len(windows),
                "warmup_windows": payload.confirmation_windows - 1,
            },
            "windows": response_windows,
            "decisions": decisions,
            "alert_events": protocol_result["alert_events"],
            "summary": {
                "valid_windows": valid_count,
                "insufficient_windows": len(windows) - valid_count,
                "decisions_generated": len(decisions),
                "no_consensus_decisions": sum(
                    decision["status"] == "NO_CONSENSUS"
                    for decision in decisions
                ),
                "final_status": decisions[-1]["status"],
                "active_alert_class": active_alert,
                "expected_final_class": expected,
                "matches_expected_final": (
                    observed_final == expected
                    if expected is not None
                    else None
                ),
            },
        }

    return application


app = create_app()


def run_dev():
    """Start the local development API through the project's console script."""
    import uvicorn

    uvicorn.run(
        "api.main:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
    )
