# Evaluation Reports Guide

This document explains every file under `artifacts/reports/`, what its fields
mean, what question it answers, and when it is useful.

The reports do not train or run the model. The trained model is stored
separately at:

```text
artifacts/models/model_bundle.joblib
```

Reports answer:

> How well did the trained model perform on test data?

## Quick reference

| File | Purpose |
|---|---|
| `poc_summary.md` | Human-readable result overview |
| `per_class_metrics.csv` | Detailed precision, recall, and F1 |
| `metrics.json` | Stage 1 anomaly-gate performance |
| `confusion_matrix_held_out.csv` | Exact mistakes on the unseen service |
| `confusion_matrix_held_out.png` | Visual version for synopsis/presentation |
| `confusion_matrix_in_distribution.csv` | Exact mistakes on known services |
| `confusion_matrix_in_distribution.png` | Visual version |
| `episode_lead_times.csv` | How early incidents were predicted |
| `predictions.csv` | Complete audit record for every tested window |

## 1. `poc_summary.md`

This is the main human-readable report.

It summarizes:

- training profiles,
- held-out profile,
- number of training windows,
- model comparisons,
- per-class held-out results,
- Stage 1 performance,
- lead time per category,
- important limitations.

Current model comparison:

```text
Model                    Held-out macro F1
Two-stage model          0.789
Logistic Regression      0.619
Keyword baseline         0.613
```

Use this file when:

- writing the synopsis,
- explaining the overall result,
- quickly checking whether training succeeded,
- comparing the three model approaches.

It deliberately does not contain every individual prediction.

## 2. `per_class_metrics.csv`

This is the detailed numerical result table.

Its columns are:

```text
split,model,class,precision,recall,f1,support
```

Example:

```text
held_out,two_stage,OOM_KILL_RISK,0.981,0.867,0.920,60
```

This means:

- `split`: which test set was evaluated,
- `model`: which model produced the predictions,
- `class`: fault category,
- `precision`: how trustworthy alerts for this class were,
- `recall`: how many actual examples were detected,
- `f1`: balance between precision and recall,
- `support`: number of actual test windows belonging to the class.

### `split`

Two possible values:

```text
in_distribution
held_out
```

`in_distribution` means later data from services already represented during
training.

`held_out` means data from `image-processor`, which was never used during
training.

The held-out result is more important for the generalization claim.

### `model`

Three possible values:

```text
two_stage
logistic_regression
keyword_baseline
```

This lets us check whether the complete approach performs better than simpler
alternatives.

### `support`

If a row contains:

```text
support = 73
```

then 73 test windows actually belonged to that class. These are window counts,
not independent incidents.

Use this CSV when:

- creating tables or charts,
- comparing models,
- checking individual fault classes,
- finding weak categories such as CPU overload.

## 3. `metrics.json`

This file describes Stage 1, the Isolation Forest anomaly gate.

Current held-out values:

```json
{
  "windows": 17154,
  "stage1_normal_false_positive_rate": 0.1619,
  "stage1_risk_recall": 0.8898,
  "stage1_stage2_disagreement_rate": 0.1415
}
```

### `windows`

Number of windows evaluated in this split:

```text
held_out windows = 17,154
```

### `stage1_normal_false_positive_rate`

Of all normal windows, how many Stage 1 incorrectly considered unusual?

```text
0.1619 ≈ 16.19%
```

This does not mean 16.19% became final alerts. Stage 2 can still classify an
unusual window as normal.

Think of this as middleware forwarding some unnecessary requests to the
expensive controller.

### `stage1_risk_recall`

Of all actual risk windows, how many passed through Stage 1?

```text
0.8898 ≈ 88.98%
```

Approximately 11% of risk windows were blocked by Stage 1 and returned as
normal before Stage 2 could classify them.

### `stage1_stage2_disagreement_rate`

How often Stage 1 said “unusual,” but Stage 2 said `NORMAL`.

This is useful for determining whether the anomaly gate is too sensitive.

Use this file when:

- tuning the Isolation Forest threshold,
- measuring unnecessary Stage 2 work,
- debugging missed risks,
- understanding the two-stage architecture.

## 4. `confusion_matrix_held_out.csv`

This shows exactly which classes were confused on the unseen
`image-processor` profile.

Rows are actual classes. Columns are predicted classes.

Simplified example:

```text
                       Predicted
Actual              NORMAL  OOM  CRASH  PROBE  CPU
NORMAL               16593    0      0      0  316
OOM                       6   52      0      0    2
CRASH                    18    0     46      0    1
```

The diagonal contains correct predictions:

```text
NORMAL → NORMAL = 16,593
OOM → OOM       = 52
CRASH → CRASH   = 46
```

Off-diagonal values are mistakes:

```text
NORMAL → CPU = 316
```

This means 316 normal windows were incorrectly reported as CPU overload. That
is the main reason CPU precision is low — see
[`docs/design/09-generator-realism-remediation-results.md`](docs/design/09-generator-realism-remediation-results.md)
for why this got worse, not better, after the generator was made more realistic.

Use this file when:

- finding exactly what the model confuses,
- investigating false alarms,
- calculating custom metrics,
- explaining why a class has low precision or recall.

## 5. `confusion_matrix_held_out.png`

This is the visual version of the held-out CSV.

It contains the same information as:

```text
confusion_matrix_held_out.csv
```

but formatted as a colored matrix.

Use it for:

- synopsis,
- presentation slides,
- reports,
- quickly spotting large off-diagonal mistakes.

The held-out matrix is the most important visualization because it represents
an unseen service.

## 6. `confusion_matrix_in_distribution.csv`

This confusion matrix uses later data from:

```text
checkout-service
notification-worker
```

Those service profiles were represented during training.

It answers:

> Does the model work on future data from services it already knows?

This is useful as a pipeline sanity check, but it is weaker evidence than the
held-out test.

If in-distribution performance is excellent but held-out performance
collapses, the model probably memorized service-specific behavior.

## 7. `confusion_matrix_in_distribution.png`

This is the visual version of the in-distribution confusion matrix.

Use it alongside the held-out image:

```text
Known services versus unseen service
```

The difference between the two matrices shows how much performance is lost
when moving to a new profile.

## 8. `episode_lead_times.csv`

This file measures prediction timing at the incident level.

Its columns include:

```text
split
pod_name
namespace
profile
category
event_time
earliest_alert_lead_time_seconds
```

Example:

```text
checkout-service-02
CRASH_LOOP_RISK
event_time: 14:24
earliest lead time: 840 seconds
```

This means the first correct crash-loop warning happened:

```text
840 seconds = 14 minutes
```

before the incident.

`per_class_metrics.csv` evaluates individual 60-second windows.
`episode_lead_times.csv` evaluates complete incidents.

An incident might produce ten precursor windows. Even if only six are
classified correctly, the practical question is:

> Did we alert before the incident, and how early?

Each row represents one successfully detected incident. If a ground-truth
episode is missing from this file, there was no correct advance prediction for
that episode.

The current held-out dataset has three incidents per fault category, and all
12 appear in the lead-time report.

Use this file when:

- demonstrating prediction rather than detection,
- calculating median warning time,
- showing advance warnings in the synopsis,
- checking whether any incidents were completely missed.

## 9. `predictions.csv`

This is the full audit log.

It contains one row for every evaluated window:

```text
12,016 in-distribution windows
17,154 held-out windows
```

Each row contains:

```text
pod_name
namespace
profile
window_start
window_end
label
event_time
lead_time_seconds
split
predicted_class
stage1_is_anomaly
stage1_anomaly_score
stage2_prediction
stage2_confidence
probability for every class
```

Conceptual example:

```text
Actual label:       CPU_OVERLOAD_RISK
Final prediction:   CPU_OVERLOAD_RISK
Stage 1 anomalous:  true
Stage 2 confidence: 0.94
CPU probability:    0.94
Lead time:          420 seconds
```

### `label`

The correct expected answer.

### `predicted_class`

The final two-stage result.

### `stage1_is_anomaly`

Whether Isolation Forest forwarded the window to Stage 2.

### `stage1_anomaly_score`

How unusual the window appeared. Use `stage1_is_anomaly` for the threshold
decision; the raw score can be negative.

### `stage2_prediction`

What Random Forest predicted independently.

This may differ from `predicted_class` if Stage 1 blocked the window and
returned `NORMAL`.

### `stage2_confidence`

The highest Random Forest probability.

A low-confidence incorrect CPU prediction can reveal that a confidence
threshold may be needed.

### Probability columns

Examples:

```text
probability_NORMAL
probability_OOM_KILL_RISK
probability_CRASH_LOOP_RISK
probability_PROBE_FAILURE_RISK
probability_CPU_OVERLOAD_RISK
```

These show how uncertain the classifier was.

Use this file when:

- debugging individual mistakes,
- finding false-positive windows,
- comparing Stage 1 and Stage 2,
- selecting examples for the API demo,
- testing confidence thresholds,
- auditing predictions.

It is large and intended for technical analysis, not presentation.

## Which files should you use?

For the synopsis:

1. `poc_summary.md`
2. `per_class_metrics.csv`
3. `confusion_matrix_held_out.png`
4. `episode_lead_times.csv`

For development and debugging:

1. `predictions.csv`
2. `metrics.json`
3. Both confusion-matrix CSVs

For running the application:

```text
None of the report files
```

The API uses:

```text
artifacts/models/model_bundle.joblib
```

The report folder only explains how well that model performed.

## `x_window/`

This subfolder contains post-processing results for configurable rolling
majority confirmation. It is not a separately trained model.

- `x_window_summary.md` is the easiest comparison of x=2, x=3, and x=4.
- `x_window_summary.csv` and `.json` contain headline metrics.
- `x_window_per_class_metrics.csv` contains precision, recall, and F1.
- `x_window_episode_lead_times.csv` records detection and confirmation lead.
- `x_window_false_alert_runs.csv` contains contiguous confirmed false alerts.
- `x_window_decisions.csv` contains every rolling decision.
- `x_window_alert_events.csv` contains trigger, change, and clear events.
- `confusion_matrix_<split>_x<n>.csv` contains each confusion matrix.

Generate or refresh these files with:

```bash
python src/scripts/analyze_x_windows.py --x 2 3 4
```

`NO_CONSENSUS` and `INSUFFICIENT_DATA` produce no operational alert, while
their rates remain visible in the summary.

`x_window_decisions.csv` is reproducible and intentionally ignored by Git
because it is much larger than the compact report files.

## `blind_search_indexer/`

This folder contains the preregistered evaluation of the frozen model on the
untouched `search-indexer` service profile.

- `blind_summary.md` gives the shortest raw-versus-x-window comparison.
- `blind_evaluation_manifest.json` records the model hash, seed, generator
  settings, training profiles, label counts, and evaluated x values.
- The ordinary metrics, confusion matrix, lead-time, and prediction files have
  the same meanings described earlier in this guide.
- `x_window/` has the same structure described above, but only for the blind
  profile.

The large `predictions.csv` and `x_window_decisions.csv` files are reproducible
and ignored by Git. The compact reports remain shareable.

Read `docs/design/12-blind-search-indexer-results.md` before drawing a
conclusion from these files. In particular, the roughly 99% accuracy is
dominated by `NORMAL` windows; macro F1 and 13/16 episode detection show the
real limitations.
