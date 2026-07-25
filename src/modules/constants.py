"""Shared schemas and model constants."""

CLASSES = [
    "NORMAL",
    "OOM_KILL_RISK",
    "CRASH_LOOP_RISK",
    "PROBE_FAILURE_RISK",
    "CPU_OVERLOAD_RISK",
]

FEATURE_COLUMNS = [
    "mem_pct_mean",
    "mem_pct_max",
    "mem_pct_slope",
    "cpu_pct_mean",
    "cpu_pct_max",
    "cpu_pct_slope",
    "mem_baseline_ratio_mean",
    "mem_baseline_ratio_max",
    "cpu_baseline_ratio_mean",
    "cpu_baseline_ratio_max",
    "latency_baseline_ratio_mean",
    "latency_baseline_ratio_max",
    "latency_baseline_ratio_slope",
    "log_count",
    "debug_ratio",
    "info_ratio",
    "warn_ratio",
    "error_ratio",
    "max_severity_run",
    "escalation_flag",
    "timeout_density",
    "failure_keyword_density",
    "backoff_keyword_density",
    "oom_keyword_density",
    "probe_keyword_density",
    "normal_event_count",
    "warning_event_count",
    "backoff_event_count",
    "unhealthy_event_count",
    "killing_event_count",
]

# Stage 2 diagnoses the fault type. Generic anomaly evidence and events that
# occur only at/after the terminal incident must not become category shortcuts.
# They remain in FEATURE_COLUMNS because Stage 1 and API diagnostics still use
# the complete engineered window.
STAGE2_FEATURE_COLUMNS = [
    feature
    for feature in FEATURE_COLUMNS
    if feature not in {
        "failure_keyword_density",
        "timeout_density",
        "normal_event_count",
        "killing_event_count",
    }
]

ANOMALY_FEATURE_COLUMNS = [
    "mem_baseline_ratio_mean",
    "mem_baseline_ratio_max",
    "mem_pct_slope",
    "cpu_baseline_ratio_mean",
    "cpu_baseline_ratio_max",
    "cpu_pct_slope",
    "latency_baseline_ratio_mean",
    "latency_baseline_ratio_max",
    "latency_baseline_ratio_slope",
    "warn_ratio",
    "error_ratio",
    "max_severity_run",
    "escalation_flag",
    "timeout_density",
    "failure_keyword_density",
    "backoff_keyword_density",
    "oom_keyword_density",
    "probe_keyword_density",
    "warning_event_count",
    "backoff_event_count",
    "unhealthy_event_count",
]

KEYWORD_BASELINE_FEATURE_COLUMNS = [
    "debug_ratio",
    "info_ratio",
    "warn_ratio",
    "error_ratio",
    "max_severity_run",
    "escalation_flag",
    "timeout_density",
    "failure_keyword_density",
    "backoff_keyword_density",
    "oom_keyword_density",
    "probe_keyword_density",
]

METADATA_COLUMNS = [
    "pod_name",
    "namespace",
    "profile",
    "window_start",
    "window_end",
    "label",
    "event_time",
    "lead_time_seconds",
]

DEFAULT_HELD_OUT_PROFILE = "image-processor"
DEFAULT_TRAINING_PROFILES = ["checkout-service", "notification-worker"]
