# Same-Day Proof of Concept Execution Plan

**Target:** Produce a working, reproducible proof of concept today that:

1. generates correlated synthetic Kubernetes data,
2. creates labeled time-window features,
3. trains and evaluates fault-prediction models across service profiles, and
4. serves predictions through FastAPI using Uvicorn.

This POC is intended to support the project synopsis. It demonstrates the
complete technical idea using synthetic data; it is not yet a production
Kubernetes deployment.

---

## 1. Definition of Done for Today

By the end of the POC session, the repository should provide:

- a reproducible Python virtual environment,
- deterministic synthetic app logs, Kubernetes Events, metrics, and ground
  truth,
- 60-second per-pod feature windows with a 30-second stride,
- an Isolation Forest anomaly gate,
- a Random Forest risk classifier,
- a Logistic Regression baseline,
- evaluation on a completely held-out service profile,
- per-class precision, recall, F1, confusion matrix, and prediction lead time,
- saved models and feature metadata,
- a FastAPI application served by Uvicorn,
- interactive API documentation at `/docs`,
- synopsis-ready result tables and screenshots.

The POC is successful only if the evaluation is reported honestly. If the
held-out result is weak, the pipeline is still a working engineering POC, but
the result must be described as preliminary rather than as proof that the
model generalizes.

---

## 2. Scope for Today

### Included

- Synthetic data generation and validation
- Static CSV inputs
- Ground-truth-based window labeling
- Keyword-anchor cross-checking
- Generalizable numeric and count features
- Two-stage model pipeline
- Held-out-profile evaluation
- Model persistence
- FastAPI/Uvicorn inference API
- Swagger UI demonstration
- Reproducible commands and POC report

### Deferred

- Drain3 template mining
- Hyperparameter search
- SMOTE or advanced resampling
- Grafana dashboards
- OpenTelemetry and Loki
- Live Prometheus queries
- Real kind/minikube fault injection
- Authentication and API rate limiting
- Docker/Kubernetes deployment
- Production model monitoring
- A custom frontend

Swagger UI at `/docs` is sufficient for today's interactive demo.

---

## 3. Required Repository Layout

```text
src/
  api/
    __init__.py
    main.py
    schemas.py
  pipeline/
    __init__.py
    features.py
    labeling.py
    modeling.py
  scripts/
    generate_synthetic_logs.py
    build_features.py
    train_poc.py
    evaluate_poc.py
tests/
  test_generate_synthetic_logs.py
  test_labeling.py
  test_features.py
  test_modeling.py
  test_api.py
artifacts/
  models/
  reports/
public/
  dataset/
    synthetic/
requirements.txt
```

Generated datasets and trained binary models should be ignored by Git.
Source, tests, dependency definitions, and compact evaluation reports should
remain trackable.

---

## 4. Phase 0 — Environment Setup

Run these commands from the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install fastapi "uvicorn[standard]" numpy pandas scikit-learn joblib pytest httpx matplotlib
python -m pip freeze > requirements.txt
```

If PowerShell blocks activation:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Verify the environment:

```powershell
python --version
python -c "import fastapi, uvicorn, pandas, sklearn; print('POC environment ready')"
```

Add these entries to `.gitignore`:

```gitignore
.venv/
__pycache__/
.pytest_cache/
public/dataset/synthetic/
artifacts/models/
```

**Gate:** Do not start model work until imports succeed inside `.venv`.

---

## 5. Phase 1 — Generator Readiness

Claude's generator implementation is a prerequisite for the remaining
pipeline.

Required checks:

```powershell
python -m pytest tests/test_generate_synthetic_logs.py -v
python src/scripts/generate_synthetic_logs.py `
  --out-dir public/dataset/synthetic `
  --sim-hours 48 `
  --episodes-per-pod 8 `
  --seed 42
```

Use eight episodes per pod so every pod receives two episodes from each risk
category. With the initial ten pods, this yields approximately 80 episodes and
gives the held-out profile more than one incident per category.

Before continuing, verify:

- all four CSVs exist and are non-empty,
- timestamps parse and are ordered,
- every profile and category appears,
- episodes do not overlap,
- terminal timestamps agree with ground truth,
- CPU overload has no fabricated Kubernetes Warning event,
- precursor signal is stronger than normal behavior.

**Gate:** If generator tests or signal validation fail, fix the generator
before training. A model trained on invalid synthetic data does not constitute
a useful POC.

---

## 6. Phase 2 — Labeling and Windowing

### Window definition

- Group by `pod_name` and `namespace`.
- Window duration: 60 seconds.
- Stride: 30 seconds.
- `window_end` represents prediction time.

### Label definition

- Label a window with a risk category when:
  `precursor_start <= window_end < event_time`.
- Exclude a window if it contains the terminal event:
  `window_start <= event_time < window_end`.
- Label it `NORMAL` only when it is outside every precursor, event, and
  recovery interval.
- Apply a 120-second safety buffer around episodes when selecting normal
  windows.
- Episodes are non-overlapping, so a window must never receive two risk
  labels.

For today's synthetic POC, use `ground_truth_episodes.csv` as the authoritative
label source for all categories. Cross-check the three keyword-backed
categories against terminal app-log anchors. Clearly disclose this in the POC
report; CPU overload already requires ground truth because it has no reliable
anchor keyword.

### Required outputs

`artifacts/window_features.csv` containing:

```text
pod_name
namespace
profile
window_start
window_end
label
event_time
lead_time_seconds
feature columns...
```

### Required tests

- Correct 60-second/30-second boundaries
- Event-containing windows excluded
- Precursor windows labeled correctly
- Buffered normal windows selected correctly
- No multi-label windows
- Positive lead time for every precursor-labeled window
- Keyword anchors agree with ground truth within exact timestamp expectations

---

## 7. Phase 3 — Minimal Generalizable Features

Do not use raw pod names, namespaces, profile names, timestamps, raw memory
bytes, or raw CPU millicores as model inputs.

### Metrics features

- `mem_pct_mean`
- `mem_pct_max`
- `mem_pct_slope`
- `cpu_pct_mean`
- `cpu_pct_max`
- `cpu_pct_slope`
- `latency_mean`
- `latency_max`
- `latency_slope`

Percent features are computed against the resource limit from each metric row.
Slope uses a simple least-squares linear fit over sample time.

### Application-log features

- `log_count`
- `debug_ratio`
- `info_ratio`
- `warn_ratio`
- `error_ratio`
- `max_severity_run`
- `escalation_flag`
- `timeout_density`
- `failure_keyword_density`
- `backoff_keyword_density`
- `oom_keyword_density`
- `probe_keyword_density`

Terminal incident windows are excluded, preventing terminal keywords from
leaking the answer into training.

### Kubernetes Event features

- `normal_event_count`
- `warning_event_count`
- `backoff_event_count`
- `unhealthy_event_count`
- `killing_event_count`

Missing streams or empty windows produce zero-valued count features. Numeric
metric features use training-profile medians if a sample is missing.

### Required tests

- Relative CPU/memory calculations
- Positive slopes on known ramps
- Zero counts for empty streams
- Severity ratios sum correctly
- No target, profile, pod, or raw timestamp leakage into `X`
- Identical feature-column order during training and inference

---

## 8. Phase 4 — Train and Evaluate the POC

### Fixed profile split

- Training and in-distribution evaluation:
  `checkout-service` and `notification-worker`
- Completely held-out out-of-distribution evaluation:
  `image-processor`

Do not use `image-processor` for fitting, feature imputation, scaling,
threshold selection, or tuning.

Within the two training profiles:

- earliest 70% of windows: training,
- latest 30%: in-distribution test.

### Stage 1 — Isolation Forest

Train only on `NORMAL` windows from the 70% training partition:

```python
IsolationForest(
    n_estimators=200,
    contamination=0.05,
    random_state=42,
    n_jobs=-1,
)
```

Store the anomaly score and gate decision for every evaluated window.

### Stage 2 — Random Forest

Train on precursor windows plus a deterministic sample of normal windows from
the training partition:

```python
RandomForestClassifier(
    n_estimators=300,
    class_weight="balanced",
    random_state=42,
    n_jobs=-1,
)
```

Stage 2 retains all five classes, including `NORMAL`, so disagreements with
Stage 1 can be reported.

### Baseline — Logistic Regression

Use median imputation and standard scaling fitted only on the training
partition:

```python
LogisticRegression(
    max_iter=2000,
    class_weight="balanced",
    random_state=42,
)
```

### Inference flow

1. Stage 1 scores every window.
2. Windows below the anomaly threshold return `NORMAL`.
3. Flagged windows are passed to the Random Forest.
4. Return the predicted class, anomaly score, and per-class probabilities.

### Required evaluation

Report in-distribution and held-out-profile results separately:

- precision, recall, and F1 per class,
- macro F1,
- confusion matrix,
- Stage 1 normal false-positive rate,
- Stage 1 precursor recall,
- Stage 1/Stage 2 disagreement rate,
- earliest positive lead time per episode,
- median lead time per category.

Never report aggregate accuracy as the primary result.

### POC success criteria

- Complete end-to-end execution without manual data editing
- Positive lead time for true-positive precursor predictions
- Held-out recall greater than zero for crash-loop and probe-failure risk
- Full pipeline performs better than the ERROR-only baseline on at least two
  risk categories
- Results are reproducible with seed 42

If these criteria are missed, record the failure honestly and identify whether
the gate, classifier, features, or synthetic profile diversity caused it.

---

## 9. Phase 5 — Save Models and Reports

Save:

```text
artifacts/models/isolation_forest.joblib
artifacts/models/random_forest.joblib
artifacts/models/logistic_regression.joblib
artifacts/models/preprocessor.joblib
artifacts/models/feature_schema.json
artifacts/models/model_metadata.json

artifacts/reports/poc_summary.md
artifacts/reports/metrics.json
artifacts/reports/per_class_metrics.csv
artifacts/reports/confusion_matrix_in_distribution.csv
artifacts/reports/confusion_matrix_heldout.csv
artifacts/reports/episode_lead_times.csv
```

`model_metadata.json` includes:

- training date,
- random seed,
- training profiles,
- held-out profile,
- feature names and order,
- class order,
- model parameters,
- dataset row and episode counts.

Run training with one command:

```powershell
python src/scripts/train_poc.py `
  --data-dir public/dataset/synthetic `
  --artifacts-dir artifacts `
  --held-out-profile image-processor `
  --seed 42
```

---

## 10. Phase 6 — FastAPI and Uvicorn Demo

### Endpoints

#### `GET /health`

Returns API status and whether model artifacts loaded successfully.

#### `GET /model-info`

Returns model version, classes, feature schema, training profiles, held-out
profile, and training timestamp.

#### `POST /predict`

Accepts one engineered feature window and returns:

```json
{
  "predicted_class": "CPU_OVERLOAD_RISK",
  "stage1_is_anomaly": true,
  "stage1_anomaly_score": 0.42,
  "stage2_confidence": 0.86,
  "class_probabilities": {
    "NORMAL": 0.03,
    "OOM_KILL_RISK": 0.02,
    "CRASH_LOOP_RISK": 0.03,
    "PROBE_FAILURE_RISK": 0.06,
    "CPU_OVERLOAD_RISK": 0.86
  }
}
```

#### `POST /predict/batch`

Accepts multiple feature windows and returns predictions in the same order.
Limit the same-day POC endpoint to 1,000 windows per request.

### API requirements

- Load artifacts once during application startup.
- Reject missing, extra, non-numeric, or non-finite features with HTTP 422.
- Reorder accepted features using `feature_schema.json`; never trust JSON
  dictionary insertion order.
- Return HTTP 503 when model artifacts are unavailable.
- Do not retrain models inside the API process.

### API tests

- Health response
- Model-info response
- Successful normal and risk prediction
- Invalid/missing feature rejection
- Batch ordering
- Missing-artifact behavior

Run:

```powershell
uvicorn src.api.main:app --reload
```

Open:

```text
http://127.0.0.1:8000/docs
```

Use Swagger UI for the synopsis demonstration.

---

## 11. Phase 7 — Synopsis-Ready Evidence

Prepare these artifacts:

1. Architecture diagram:
   synthetic streams → window features → Isolation Forest → Random Forest →
   FastAPI prediction.
2. Dataset summary:
   profiles, pods, episodes, rows per stream, and category distribution.
3. Feature table:
   metrics, application-log, and Kubernetes Event features.
4. Separate in-distribution and held-out-profile metric tables.
5. Held-out confusion matrix.
6. Lead-time table or chart per category.
7. Swagger screenshots of:
   - `/health`,
   - `/model-info`,
   - one `/predict` request and response.
8. Limitations:
   synthetic data, no live cluster yet, three profiles, fixed episode design,
   and no production monitoring.
9. Next step:
   reproduce the same pipeline against kind/minikube fault injection without
   changing the feature/model interfaces.

Do not claim production readiness or real-cluster validation.

---

## 12. Same-Day Execution Order

1. Environment and dependency setup
2. Generator completion and validation
3. Generate the 48-hour/eight-episode dataset
4. Label and build feature windows
5. Train and evaluate models
6. Save models and reports
7. Implement and test FastAPI
8. Run Uvicorn and capture synopsis evidence

Parallel work is safe only when files do not overlap. While Claude is changing
the generator and its tests, downstream work should use separate pipeline,
API, and report files.

## Stop/Go Checkpoints

- **Checkpoint 1:** Generator tests and signal validation pass.
- **Checkpoint 2:** Feature table contains all five labels with positive lead
  times and no leakage columns.
- **Checkpoint 3:** Models produce both in-distribution and held-out results.
- **Checkpoint 4:** FastAPI loads saved artifacts and `/predict` works.
- **Checkpoint 5:** Report and screenshots clearly distinguish synthetic POC
  evidence from future real-cluster validation.

If time becomes limited, preserve phases 1–5 and a single `/predict` endpoint.
Batch prediction, plots, and extra API polish are secondary.
