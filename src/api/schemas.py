"""Request and response contracts for the POC API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FaultClass = Literal[
    "NORMAL",
    "OOM_KILL_RISK",
    "CRASH_LOOP_RISK",
    "PROBE_FAILURE_RISK",
    "CPU_OVERLOAD_RISK",
]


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
    stage2_probability_margin: float
    stage2_is_uncertain: bool
    class_probabilities: dict[str, float]


class HealthResponse(BaseModel):
    status: str
    model_ready: bool
    detail: str | None = None


class PodBaseline(BaseModel):
    memory_bytes: float = Field(gt=0)
    cpu_millicores: float = Field(gt=0)
    latency_ms: float = Field(gt=0)


class MetricSample(BaseModel):
    timestamp: datetime
    cpu_millicores: float = Field(ge=0)
    cpu_limit_millicores: float = Field(gt=0)
    memory_bytes: float = Field(ge=0)
    memory_limit_bytes: float = Field(gt=0)
    latency_ms: float = Field(ge=0)


class LogSample(BaseModel):
    timestamp: datetime
    log_level: Literal["DEBUG", "INFO", "WARN", "ERROR"]
    message: str = Field(min_length=1)


class KubernetesEventSample(BaseModel):
    timestamp: datetime
    type: Literal["Normal", "Warning"]
    reason: str = Field(min_length=1)
    message: str = ""
    count: int = Field(default=1, ge=1)


class RawWindowPredictionRequest(BaseModel):
    window_start: datetime
    window_end: datetime
    baseline: PodBaseline
    metrics: list[MetricSample] = Field(min_length=2)
    logs: list[LogSample] = Field(default_factory=list)
    events: list[KubernetesEventSample] = Field(default_factory=list)
    actual_class: FaultClass | None = None


class RawWindowPredictionResponse(PredictionResponse):
    engineered_features: dict[str, float]
    actual_class: FaultClass | None = None
    matches_actual: bool | None = None
