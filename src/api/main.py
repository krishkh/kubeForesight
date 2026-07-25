"""FastAPI application serving the saved cross-profile POC model."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Request

from modules.artifacts import load_model_bundle
from modules.features import compute_window_features
from modules.inference import predict_feature_window

from .schemas import (
    BatchPredictionRequest,
    HealthResponse,
    PredictionRequest,
    PredictionResponse,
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

        metrics = pd.DataFrame([
            sample.model_dump() for sample in payload.metrics
        ])
        logs = pd.DataFrame(
            [sample.model_dump() for sample in payload.logs],
            columns=["timestamp", "log_level", "message"],
        )
        events = pd.DataFrame(
            [sample.model_dump() for sample in payload.events],
            columns=["timestamp", "type", "reason", "message", "count"],
        )
        for frame in (metrics, logs, events):
            if not frame.empty:
                frame["timestamp"] = pd.to_datetime(
                    frame["timestamp"], utc=True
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
