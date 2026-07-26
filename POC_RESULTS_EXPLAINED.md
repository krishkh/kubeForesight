# POC Results Explained

This document explains the proof-of-concept results in regular software
development terms. It describes the ML terminology, the evidence produced by
the POC, whether the outcome was successful, and what additional data would
actually improve it.

## The POC in full-stack terms

Think of the ML pipeline as a backend request-processing chain:

```text
Telemetry CSVs
    ↓
Feature transformer
    ↓
Anomaly middleware
    ↓
Fault classification service
    ↓
Prediction API response
```

## Two-stage model

This is similar to middleware followed by a controller.

Stage 1, the Isolation Forest, asks:

```text
Does this request/window look unusual?
```

- No: immediately return `NORMAL`.
- Yes: forward it to Stage 2.

Stage 2, the Random Forest, asks:

```text
What type of unusual behavior is this?
```

It returns OOM risk, crash-loop risk, probe-failure risk, CPU-overload risk,
or possibly normal.

Approximately 98.5% of the windows are normal (56,330 of 57,180). The first stage prevents the
complete category-classification path from running unnecessarily for every
normal window.

## Data split

This is similar to developing against two tenants and testing against an
entirely new tenant:

```text
Training:
- checkout-service
- notification-worker

Unseen test:
- image-processor
```

If all three services were mixed into training, the model could memorize each
service's usual CPU, memory, latency, or vocabulary. Holding one profile out
tests whether learned patterns transfer to an unseen service.

## What a model is

A model is effectively a function containing learned configuration:

```text
features → predicted class
```

Instead of manually writing:

```javascript
if (cpu > 90 && timeouts > 5) {
  return "CPU_OVERLOAD_RISK";
}
```

we provide examples and allow the model to discover useful combinations and
thresholds.

## Logistic Regression

Logistic Regression is a simpler model that behaves roughly like a weighted
scoring formula:

```text
score =
  CPU × weight
  + latency × weight
  + errors × weight
  + event count × weight
```

It is used as a baseline. If it performs as well as Random Forest, the more
complicated model may be unnecessary.

Current held-out result:

```text
Logistic Regression macro F1: 0.619
```

## Macro F1

F1 balances:

- precision: how trustworthy an alert is,
- recall: how many real faults were detected.

Macro F1 calculates F1 independently for all five classes and averages them
equally:

```text
macro F1 =
  (normal F1 + OOM F1 + crash F1 + probe F1 + CPU F1) / 5
```

This prevents the 56,330 normal windows from dominating the result.

Current held-out result:

```text
Two-stage model macro F1: 0.789
```

A value of `1.0` would be perfect. A value of `0.789` is promising for this
synthetic dataset, but it is not proof of production accuracy.

## Understanding the split/model table

The model-comparison table contains:

```text
Split          Model                  Macro F1
held_out       two_stage              0.789
held_out       logistic_regression    0.619
held_out       keyword_baseline       0.613
```

- `split`: which test dataset was used,
- `model`: which approach produced the predictions,
- `macro F1`: its balanced overall score.

The full model performed better overall than both simpler baselines.

## Detected episodes

A window is one 60-second sample. An episode is one complete simulated fault
incident.

One incident can produce many overlapping risk windows:

```text
10:00:00–10:01:00
10:00:30–10:01:30
10:01:00–10:02:00
```

“Detected episodes” asks the practical question:

> Did the system correctly warn at least once before this incident occurred?

All 12 incidents in the held-out service were detected beforehand.

## Median earliest lead time

For each incident, we find its earliest correct warning:

```text
Incident A: first warning 8 minutes early
Incident B: first warning 10 minutes early
Incident C: first warning 6 minutes early
```

The median is the middle value: 8 minutes.

“Median earliest lead time” therefore means:

> For a typical incident, how early did the system first produce a correct
> warning?

Current held-out medians:

- CPU overload: 10 minutes,
- crash loop: 8 minutes,
- OOM: 7.5 minutes,
- probe failure: 7.5 minutes.

## What we gained from the POC

We proved that the complete engineering chain works:

```text
Synthetic telemetry
→ time windows
→ numerical features
→ labels
→ model training
→ unseen-service evaluation
→ saved model
→ FastAPI prediction
```

Specifically, the project now has:

- a stable input schema,
- reproducible synthetic incidents,
- feature engineering across three telemetry streams,
- training without held-out-profile leakage,
- baseline comparisons,
- lead-time evaluation,
- a serialized model artifact,
- a working prediction API,
- reproducible tests and reports.

That is a real engineering POC, rather than only an architecture diagram.

## What inputs and outputs prove success?

### Inputs

```text
app_logs.csv
metrics.csv
k8s_events.csv
ground_truth_episodes.csv
```

The important input property is that `image-processor` is never used for
training.

### Intermediate proof

```text
artifacts/window_features.csv
```

This proves logs, metrics, Events, and incident schedules can be converted
into model-ready rows.

### Model output

```text
artifacts/models/model_bundle.joblib
```

This proves training produced a reusable artifact that can make predictions
without retraining.

### Evaluation output

```text
artifacts/reports/poc_summary.md
artifacts/reports/per_class_metrics.csv
artifacts/reports/confusion_matrix_held_out.png
artifacts/reports/episode_lead_times.csv
```

These show how the model behaved on data it did not train on.

### Runtime output

The API produces records shaped like:

```json
{
  "predicted_class": "PROBE_FAILURE_RISK",
  "stage1_is_anomaly": true,
  "stage1_anomaly_score": 0.18,
  "stage2_confidence": 0.91,
  "class_probabilities": {
    "NORMAL": 0.02,
    "OOM_KILL_RISK": 0.01,
    "CRASH_LOOP_RISK": 0.02,
    "PROBE_FAILURE_RISK": 0.91,
    "CPU_OVERLOAD_RISK": 0.04
  }
}
```

This proves the saved model can be served through an API.

## Was this a success or a failure?

The honest answer is:

> It is a successful engineering POC, but only a partial scientific
> validation.

It succeeded because:

- the pipeline works end to end,
- results are reproducible,
- no profile leakage was detected,
- the full model beats both overall baselines,
- it works on an unseen synthetic service,
- all held-out fault episodes received advance warning,
- the API works.

It is not production proof because:

- all data is synthetic,
- there are only 40 independent fault episodes,
- the held-out set has only three episodes per category,
- the 57,180 windows overlap, so they are not 57,180 independent
  experiments,
- CPU precision is only `0.147`.

CPU precision means:

> Out of every 100 CPU alerts, only about 15 correspond to an actual CPU-risk
> window.

That would create too many false alarms in production. The mechanism behind
this specific weakness — and why a generator realism fix made it worse, not
better — is documented in
[`docs/design/09-generator-realism-remediation-results.md`](docs/design/09-generator-realism-remediation-results.md).

The current outcome is:

```text
Pipeline feasibility: proven
Synthetic cross-profile potential: promising
Production reliability: not proven
Real Kubernetes effectiveness: not yet tested
```

## Will adding more random data improve it?

Not automatically.

Adding more rows with the same random patterns may make the dataset look
larger without providing genuinely new information. Because windows overlap,
doubling the number of windows does not mean doubling the independent
evidence.

Useful additional data should include:

- more independent fault episodes,
- more service profiles,
- different resource baselines,
- different log vocabulary,
- different fault durations and intensities,
- difficult normal behavior that resembles faults,
- CPU-heavy normal workloads,
- temporary latency spikes that are not failures,
- real kind/minikube fault-injection runs.

The most valuable additional data is “hard normal” data:

```text
High CPU but no incident
High latency but no probe failure
Warnings but no crash
Memory spike that recovers normally
```

This teaches the model when not to alert and should improve CPU precision.

More realistic diversity helps. More arbitrary random noise does not.
