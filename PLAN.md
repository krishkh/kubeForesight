# PLAN.md — Kubernetes Fault Prediction Pipeline

This is the working technical plan. It's meant to be dived into directly —
each section below is close to an actual build task.

---

## 1. Goal, restated precisely

Given a stream of Kubernetes/application log lines, predict — **ahead of
time, not at the moment of failure** — whether a given pod is heading toward
one of:

- `OOM_KILL_RISK`
- `CRASH_LOOP_RISK`
- `PROBE_FAILURE_RISK`
- `CPU_OVERLOAD_RISK`

or is behaving normally (`NORMAL`).

The operative word is **ahead of time**. A model that only recognizes the
word "OOMKilled" after it's already been logged is a detector, not a
predictor, and is not the goal.

---

## 2. Current data

**File:** `k8s_app_logs_1000.csv`
**Columns:** `timestamp` (ISO8601), `pod_name`, `namespace`, `log_level`
(`INFO`/`WARN`/`ERROR`/`DEBUG`), `message` (free text)
**Rows:** 1000
**Source:** synthetic, Kaggle-derived — not from a real cluster.

Known characteristics so far:

- `log_level` doesn't always agree with the severity implied inside
  `message` (e.g. a row tagged `WARN` whose message body says `"ERROR:
ImagePullBackOff..."`). Don't treat `log_level` as ground truth on its own.
- Failure keywords appear directly in `message` text:
  - OOM: `"OOMKilled"`, `"out-of-memory"`, `"out of memory"`
  - Crash loop: `"CrashLoopBackOff"`, `"BackOff"`, `"restarting container"`
  - Probe failure: `"Liveness probe failed"`, `"Readiness probe failed"`
  - CPU overload: no confirmed example seen yet in this CSV — needs checking
    (see Task 1 below). May require deriving a proxy signal (e.g. rising
    rate of timeout/latency messages) if the dataset doesn't have an
    explicit label for it, since real CPU saturation often doesn't log
    itself the way OOM/crash-loop/probe failures do.

---

## 3. Task 1 (do this first): verify the dataset actually has lead-time signal

Before building anything on top of this CSV, confirm it's usable for
_prediction_ and not just detection.

Use `check_lead_time.py` (already written):

```
python check_lead_time.py k8s_app_logs_1000.csv
```

For each incident keyword match, it pulls the 10 minutes of that pod's logs
_before_ the incident and reports whether that window:

- is empty (zero lead time — bad),
- is only INFO/DEBUG (looks identical to normal — bad), or
- has WARN/ERROR build-up (usable precursor signal — good).

**Decision point:** if most incidents show no usable precursor signal, this
CSV is only good for practicing the pipeline plumbing (parsing, windowing,
code structure) — not for actually training or evaluating a predictive
model. In that case, move to Task 5 (synthetic fault-injection generator)
sooner rather than later, since it lets us control the precursor build-up
explicitly.

---

## 4. Labeling strategy

### 4.1 Incident anchors

Scan `message` for each row against the keyword patterns above. Each match
produces an anchor: `(pod_name, timestamp, category)`.

### 4.2 Precursor windows (the actual training examples)

For each anchor at `T_event`:

- Take the window(s) ending some minutes _before_ `T_event` (start with a
  5–10 minute lookback; tune once we see how much data density there is per
  pod) → label this window with the anchor's category.
- **Exclude** the window that contains `T_event` itself from training. It
  can be kept separately as a "does Stage 2 also catch it at the moment of
  failure" sanity check, but it must not be mixed into the precursor
  training set.
- Windows with no nearby anchor (any category) within some buffer → `NORMAL`.

### 4.3 Class imbalance

`NORMAL` will vastly outnumber the four risk categories. Expect to need
class weighting or resampling (`class_weight="balanced"` in
`RandomForestClassifier` is the first thing to try) before reaching for
anything more elaborate.

---

## 5. Windowing

- **Group by** `pod_name` (add `namespace` to the group key if the same
  `pod_name` pattern appears across `staging`/`prod`).
- **Window type:** sliding, fixed duration (start with 60s window, 30s
  stride — matches what's in the synopsis; adjust once real data density is
  known — 1000 rows total across multiple pods may be too sparse for 60s
  windows, in which case widen the window or switch to a fixed _log-count_
  window, e.g. "last 20 lines," instead of a fixed time window).
- Each window is one row in the eventual feature table.

---

## 6. Feature engineering (per window)

From `log_level` (already structured, no parsing needed):

- `count_info`, `count_warn`, `count_error`, `count_debug`
- `error_ratio` = errors / total lines in window
- `max_severity_run` = longest consecutive run of WARN/ERROR

From `message` (needs Drain3 first):

- Strip the redundant `timestamp LEVEL [pod_name]` prefix before parsing
  (it duplicates the other columns).
- Run Drain3 to get a template ID per line.
- Per window: template-frequency vector (count of each template ID seen).
- `escalation_flag` = 1 if the window shows an INFO→WARN→ERROR order, else 0.
- Inter-arrival-time stats between consecutive lines in the window (mean,
  std) — sudden bursts or gaps can themselves be a signal.

This feature table is what both Isolation Forest and the Stage 2 classifier
train on — not raw log text.

---

## 7. Modeling

### Stage 1 — Isolation Forest (unsupervised)

- Train on windows from a "quiet" period (or just all `NORMAL`-labeled
  windows once labels exist) — it should never need to see the risk
  categories to work.
- Output: anomaly score per window. Threshold it (start with `contamination`
  low, e.g. 0.02–0.05, and adjust based on false-positive rate against
  labeled `NORMAL` windows).
- Purpose: cheap always-on filter. Only flagged windows go to Stage 2.

### Stage 2 — Random Forest (supervised, multi-class)

- Trained only on labeled precursor windows (Section 4.2) + a sample of
  `NORMAL` windows.
- Predicts one of the 5 classes.
- Also train Logistic Regression (one-vs-rest) on the same data as a
  baseline to compare against, per the synopsis's evaluation section.

### Evaluation

- Precision / recall / F1 **per class**, not just aggregate accuracy —
  aggregate accuracy will look artificially good because of the `NORMAL`
  majority class.
- Prediction lead time: for each true positive, how far before `T_event`
  did the model's alert fire? Report per category, since `CPU_OVERLOAD_RISK`
  is expected to behave differently (see Section 2).
- Compare against a naive threshold-alerting baseline (e.g. "alert only when
  `log_level == ERROR`") to show the two-stage pipeline actually buys
  something over current practice.

---

## 8. Open questions / things to decide before or during build

1. Does `k8s_app_logs_1000.csv` have a real `CPU_OVERLOAD_RISK` example at
   all? If not, decide: derive a proxy signal from existing fields, find a
   richer dataset, or drop this category until real metrics (not just logs)
   are available.
2. Is 1000 rows enough log density per pod for meaningful sliding windows,
   or do we need a bigger dataset / synthetic generator sooner?
3. Precursor lookback window size (5 min? 10 min? more?) — depends on answer
   to Task 1.
4. Do we build the fault-injection generator (from the original sketch) in
   parallel now, or only if Task 1 shows this CSV lacks lead-time signal?
   Leaning toward: build it regardless, since it gives us exact ground truth
   and control over `CPU_OVERLOAD_RISK` specifically.

---

## 9. Concrete next build steps, in order

1. Run `check_lead_time.py` on `k8s_app_logs_1000.csv`, read the output,
   answer Open Question 1–2 above.
2. Write the incident-anchor + precursor-window labeling script (Section 4)
   → produces a labeled window table (`window_id, pod_name, start, end,
features..., label`).
3. Write the feature-engineering script (Section 6), including Drain3
   integration.
4. Train Isolation Forest on the resulting feature table; sanity-check its
   flagged windows against the known labels.
5. Train Random Forest + Logistic Regression on labeled precursor windows;
   evaluate per-class precision/recall/F1 and lead time.
6. Only after 1–5 work end to end on the CSV: start wiring up real
   collection (OpenTelemetry Collector → Grafana Loki) so the same pipeline
   can run against a live cluster instead of a static file.

---

## 10. Files already in the project

- `k8s_app_logs_1000.csv` — the working dataset (sample seen via
  screenshots so far; confirm full file is in repo).
- `check_lead_time.py` — precursor-signal verification script (Task 1).
- `Kubernetes_Fault_Prediction_Synopsis.docx` — full academic writeup
  (background, literature review, math formulation, hardware/software
  requirements). Good for context and justification, not a build guide.
