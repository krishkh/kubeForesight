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


class RawSeriesPredictionRequest(BaseModel):
    series_start: datetime
    series_end: datetime
    confirmation_windows: int = Field(default=3, ge=2)
    baseline: PodBaseline
    metrics: list[MetricSample] = Field(min_length=2)
    logs: list[LogSample] = Field(default_factory=list)
    events: list[KubernetesEventSample] = Field(default_factory=list)
    expected_final_class: FaultClass | None = None


class XWindowProtocolConfig(BaseModel):
    window_seconds: int
    stride_seconds: int
    confirmation_windows: int
    majority_required: int
    uncertain_fault_policy: Literal["ABSTAIN"]


class RawSeriesInfo(BaseModel):
    series_start: datetime
    series_end: datetime
    windows_generated: int
    warmup_windows: int


class RawSeriesWindowResult(BaseModel):
    index: int
    window_start: datetime
    window_end: datetime
    data_status: Literal["VALID", "INSUFFICIENT_DATA"]
    engineered_features: dict[str, float] | None
    prediction: PredictionResponse | None
    vote: str | None


class XWindowDecisionResponse(BaseModel):
    index: int
    evaluated_at: datetime
    window_indices: list[int]
    vote_counts: dict[str, int]
    abstain_count: int
    status: Literal[
        "INSUFFICIENT_DATA",
        "NO_CONSENSUS",
        "CONFIRMED_NORMAL",
        "CONFIRMED_FAULT",
    ]
    confirmed_class: FaultClass | None
    active_alert_class: FaultClass | None


class AlertLifecycleEvent(BaseModel):
    action: Literal["TRIGGERED", "CHANGED", "CLEARED"]
    timestamp: datetime
    previous_class: FaultClass | None
    fault_class: FaultClass | None = Field(alias="class")
    decision_index: int


class RawSeriesSummary(BaseModel):
    valid_windows: int
    insufficient_windows: int
    decisions_generated: int
    no_consensus_decisions: int
    final_status: str
    active_alert_class: FaultClass | None
    expected_final_class: FaultClass | None
    matches_expected_final: bool | None


class RawSeriesPredictionResponse(BaseModel):
    protocol: XWindowProtocolConfig
    series: RawSeriesInfo
    windows: list[RawSeriesWindowResult]
    decisions: list[XWindowDecisionResponse]
    alert_events: list[AlertLifecycleEvent]
    summary: RawSeriesSummary
