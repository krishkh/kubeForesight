"""Request and response contracts for the POC API."""

from pydantic import BaseModel, Field


class PredictionRequest(BaseModel):
    features: dict[str, float] = Field(
        description="Exact engineered feature mapping from /model-info"
    )


class BatchPredictionRequest(BaseModel):
    windows: list[PredictionRequest] = Field(min_length=1, max_length=1000)


class PredictionResponse(BaseModel):
    predicted_class: str
    stage1_is_anomaly: bool
    stage1_anomaly_score: float
    stage2_confidence: float
    class_probabilities: dict[str, float]


class HealthResponse(BaseModel):
    status: str
    model_ready: bool
    detail: str | None = None
