# Input / Output Requirements

## Input requirements

### Proof-of-concept (this build)

Static files on disk, matching the schemas in `02-data-streams.md`:

- `app_logs.csv` — `timestamp, pod_name, namespace, log_level, message, profile`
- `k8s_events.csv` — `timestamp, namespace, involved_pod, type, reason, message, count, profile`
- `metrics.csv` — `timestamp, pod_name, namespace, cpu_millicores, cpu_limit_millicores, memory_bytes, memory_limit_bytes, latency_ms, profile`
- `ground_truth_episodes.csv` — `pod_name, namespace, profile, category, precursor_start, precursor_end, event_time`

Produced by `src/scripts/generate_synthetic_logs.py`. No live cluster, no
OpenTelemetry collector needed yet — this is the explicitly-scoped "prove
the pipeline chain works" phase from README.md before wiring up real
collection. These CSVs are deterministic (same seed + args → identical
output) and are not committed to Git — regenerate locally with the command
in `PLAN.md`, or fetch the shared copy once a location for it exists.

### Target production system (future, not this build)

Per README.md's architecture diagram:

- Live Kubernetes cluster — application logs (container stdout/stderr) and
  Kubernetes Events (Event API), collected via an OpenTelemetry Collector,
  stored in Grafana Loki.
- Metrics — cAdvisor/kubelet/Prometheus-equivalent scrape, same 15s-ish
  cadence as the synthetic `metrics.csv` stream models.
- All three arrive as a rolling stream per pod, not a static file — the
  windowing logic must work identically whether fed from CSV or a live
  query, which is why the POC's file schemas are written to match the real
  stream shapes exactly rather than being a convenient shortcut format.

## Output requirements

### Per-window prediction record

```
{
  pod_name, namespace, window_start, window_end,
  predicted_class: one of the 5 categories,
  stage1_anomaly_score,
  stage2_confidence (per-class probability),
  contributing_features: top-N feature values that drove the prediction
                          (for explainability — which event reasons,
                          which metric trend, etc. fired)
}
```

### Evaluation output (per training run)

- Per-class precision/recall/F1, in-distribution and out-of-distribution,
  as separate tables (never merged) — per `04-classification-method.md`.
- Lead-time distribution per category.
- Baseline comparison numbers (naive threshold, keyword/template-only
  classifier) alongside the full model's numbers, same split.

### Target production output (future, not this build)

Per README.md: prediction records feed a Grafana Dashboard as early-warning
alerts — same per-window record shape as above, rendered as a live panel
per namespace/pod rather than a batch evaluation table. Alert firing =
`predicted_class != NORMAL` with `stage2_confidence` above a tunable
threshold, at real lead time before the actual incident.
