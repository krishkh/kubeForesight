This file explains how the Kubernetes fault-prediction training pipeline works, from feature rows through model evaluation and saved artifacts.
It is written for developers who are new to machine learning and want to understand what the project is doing and why.

# Training Walkthrough

You have completed the first ML preparation step:

```text
Raw telemetry → numerical feature windows
```

The next step is:

```text
Feature windows → trained prediction models
```

## 1. What is inside `window_features.csv`?

The feature-building step creates:

```text
artifacts/window_features.csv
```

Each row represents one pod's behavior during a 60-second window.

Conceptually, one row looks like:

```text
pod: image-processor-01
window: 10:00:00 → 10:01:00

memory usage relative to baseline: 1.82
CPU percentage of limit: 0.91
CPU trend: rising
latency relative to baseline: 2.40
WARN ratio: 0.30
ERROR ratio: 0.15
timeout density: 0.55
Unhealthy event count: 0

label: CPU_OVERLOAD_RISK
```

The numerical values are the input, normally called `X`.

The label is the expected answer, normally called `y`.

The model learns a mapping:

```text
X features → y fault category
```

## 2. Why do we create multiple features?

A single value cannot reliably distinguish every fault.

Different faults have different signatures:

| Fault | Useful signals |
|---|---|
| OOM risk | Increasing memory, heap-pressure messages, errors |
| Crash loop | Restart failures, `BackOff` events, repeated errors |
| Probe failure | Increasing latency, `Unhealthy` events, probe messages |
| CPU overload | Increasing CPU, latency, timeout frequency |
| Normal | Stable metrics and mostly INFO/DEBUG logs |

The model examines combinations of these signals.

For example, high latency alone may be normal for an image-processing
service. High latency combined with rising CPU and increasing timeouts is more
likely to indicate CPU overload.

## 3. Understanding the class counts

The current feature table contains:

```text
NORMAL                56329
OOM_KILL_RISK           226
CRASH_LOOP_RISK         211
CPU_OVERLOAD_RISK       209
PROBE_FAILURE_RISK      205
```

This is called class imbalance.

Approximately 98.5% of the windows are normal. A useless model could predict
`NORMAL` every time and still appear highly accurate.

That is why overall accuracy is not the main result. The project reports
precision, recall, and F1 separately for every class.

The training code also:

- samples fewer normal windows for Stage 2,
- uses `class_weight="balanced"`,
- reports per-class results,
- tests on an entirely unseen service profile.

## 4. Training file

The training entry point is:

```text
src/scripts/train_poc.py
```

Run it with:

```bash
python src/scripts/train_poc.py \
  --features artifacts/window_features.csv \
  --artifacts-dir artifacts \
  --held-out-profile image-processor \
  --seed 42
```

The shorter equivalent is:

```bash
python src/scripts/train_poc.py
```

All listed values are already the defaults.

## 5. Training parameters

### `--features`

```bash
--features artifacts/window_features.csv
```

This is the feature table used for training. Change it only if the table was
built at another location.

### `--artifacts-dir`

```bash
--artifacts-dir artifacts
```

This controls where trained models and evaluation reports are saved:

```text
artifacts/models/
artifacts/reports/
```

### `--held-out-profile`

```bash
--held-out-profile image-processor
```

This profile is never shown to the models during training.

Training uses:

```text
checkout-service
notification-worker
```

Final generalization testing uses:

```text
image-processor
```

This answers an important question:

> Can the model recognize fault patterns in a service it has never seen?

Without this split, the model might simply memorize a service's normal CPU,
memory, or vocabulary.

### `--seed`

```bash
--seed 42
```

ML algorithms contain random operations. The seed makes them reproducible.
Using the same dataset and seed should produce the same results.

The number `42` has no special ML meaning. It is simply a commonly used fixed
value.

### `--train-fraction`

```bash
--train-fraction 0.7
```

For the two training profiles:

- earlier 70% of windows: model training,
- later 30%: in-distribution testing.

The complete `image-processor` profile remains separately held out.

## 6. How the data is split

The 57,180 rows are divided into three groups.

### Training data

Approximately 28,010 windows from the earlier part of:

```text
checkout-service
notification-worker
```

The models learn from these rows.

### In-distribution test

Approximately 12,016 later windows from the same two services.

This checks whether the model works on future data from known services.

### Held-out test

Approximately 17,154 windows from:

```text
image-processor
```

This checks whether learned patterns transfer to an unknown service.

The held-out data is never used to fit:

- models,
- missing-value handling,
- scaling,
- thresholds.

This prevents data leakage.

## 7. Stage 1: Isolation Forest

The first model is an Isolation Forest.

It is trained only on `NORMAL` windows from the training profiles.

Its job is not to identify a fault category. It only answers:

```text
Does this window look normal or unusual?
```

Conceptually:

```text
Stable CPU, memory and logs → normal

Rising resource usage,
increasing errors,
unusual events             → anomalous
```

Most cluster windows are normal. Stage 1 acts as a gate:

```text
Normal window → stop and return NORMAL
Unusual window → send to Stage 2
```

This mirrors the planned production architecture, where category
classification does not need to run on every normal window.

## 8. Stage 2: Random Forest

The Random Forest determines which fault category an anomalous window
resembles.

It is trained using:

- all precursor risk windows in the training partition,
- a controlled sample of normal windows,
- balanced class weights.

The current Random Forest contains 300 decision trees.

Each tree learns rules conceptually similar to:

```text
if memory_relative > threshold
and memory_slope is positive
and failure keywords are increasing:
    predict OOM_KILL_RISK
```

Another tree may learn:

```text
if BackOff events > 0
and failure density is high:
    predict CRASH_LOOP_RISK
```

Every tree makes a prediction. The forest combines their probabilities to
produce the final category.

Random Forest is useful here because the data contains:

- nonlinear relationships,
- threshold-like behavior,
- interactions between features,
- different signals for different categories.

## 9. Complete prediction flow

At prediction time:

```text
Feature window
      ↓
Isolation Forest
      ↓
Does it look anomalous?
      │
      ├── No → NORMAL
      │
      └── Yes
            ↓
       Random Forest
            ↓
 OOM / Crash / Probe / CPU / Normal
```

Stage 2 can still return `NORMAL`. This means:

> Stage 1 thought the window looked unusual, but Stage 2 did not find
> convincing evidence of a known fault.

## 10. What are the other models?

Additional models are trained for comparison.

### Logistic Regression

This is a simpler linear classifier.

Before training it:

- missing values are filled using training medians,
- features are standardized to comparable scales.

It provides a baseline:

> Do we need a nonlinear Random Forest, or would a simpler linear model work?

Current held-out macro F1:

```text
Logistic Regression: 0.619
```

### Keyword-only baseline

This model uses only log-level and keyword features. It does not use relative
metrics or Kubernetes Event features.

It tests:

> Is the main model learning transferable behavior, or merely recognizing
> words?

Current held-out macro F1:

```text
Keyword baseline:    0.613
Full two-stage model: 0.789
```

The full pipeline performs better overall.

## 11. What gets saved?

After training:

```text
artifacts/models/model_bundle.joblib
```

This contains:

- Isolation Forest,
- Random Forest,
- Logistic Regression,
- keyword baseline,
- feature-column order,
- class names,
- anomaly threshold,
- training metadata.

The API loads this bundle to make predictions without retraining.

Reports are saved under:

```text
artifacts/reports/
```

Important files:

```text
poc_summary.md
per_class_metrics.csv
episode_lead_times.csv
confusion_matrix_held_out.png
confusion_matrix_in_distribution.png
metrics.json
```

## 12. Understanding precision, recall, and F1

### Precision

Of everything predicted as CPU overload, how many were actually CPU overload?

```text
Precision = correct CPU predictions / all CPU predictions
```

Low precision means too many false alarms.

### Recall

Of all actual CPU-overload windows, how many did the model find?

```text
Recall = detected CPU windows / all actual CPU windows
```

Low recall means faults are being missed.

### F1

F1 balances precision and recall.

A model with excellent recall but terrible precision may alert constantly. A
model with excellent precision but terrible recall may miss most failures.

Current held-out CPU result:

```text
Precision: 0.147
Recall:    0.902
F1:        0.252
```

It catches nearly every CPU-risk window but also produces too many CPU false
alarms.

## 13. Why do we calculate lead time?

Classification alone is insufficient. The project wants to predict before the
failure.

For every correct prediction:

```text
lead time = incident time - prediction window end
```

Example:

```text
Prediction: 10:05
Incident:   10:15
Lead time:  10 minutes
```

All 12 held-out fault episodes received at least one correct prediction before
the incident.

## 14. Run training and inspect results

```bash
python src/scripts/train_poc.py
cat artifacts/reports/poc_summary.md
```

Then view:

```text
artifacts/reports/confusion_matrix_held_out.png
```

The essential idea is:

```text
Telemetry
   ↓
60-second numerical feature windows
   ↓
Learn patterns from two services
   ↓
Test those patterns on an unseen third service
   ↓
Measure category quality and warning lead time
```
