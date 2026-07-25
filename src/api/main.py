"""FastAPI application serving the saved cross-profile POC model."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request

from modules.artifacts import load_model_bundle
from modules.inference import predict_feature_window

from .schemas import (
    BatchPredictionRequest,
    HealthResponse,
    PredictionRequest,
    PredictionResponse,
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

    return application


app = create_app()
