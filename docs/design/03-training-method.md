# Training Method

## Windowing

- **Group by** `pod_name` (+ `namespace` if the same name pattern recurs
  across namespaces).
- **Window type:** sliding, fixed time duration — 60s window, 30s stride
  (per the original synopsis target). This is only viable now because the
  synthetic generator produces dense continuous logs (~5-15s/row/pod);
  it was not viable on the original 1000-row CSV (11hr median gap between
  same-pod rows — confirmed via `check_lead_time.py`).
- Each window pulls from **all three streams** for that pod in that time
  range: app log lines, k8s events, metric samples.
- Each window = one row in the feature table.

## Labeling (per window)

1. **Anchor extraction:** scan `app_logs` for the 3 keyword-matchable
   categories (OOM, crash loop, probe failure) exactly as
   `check_lead_time.py` already does. For CPU_OVERLOAD_RISK (no keyword),
   use `ground_truth_episodes.csv` directly.
2. **Precursor labeling:** windows falling inside
   `[precursor_start, precursor_end)` for an anchor get that anchor's
   category label. Windows containing `event_time` itself are **excluded**
   from training (see `01-anomalies.md`'s detection-vs-prediction rule) and
   kept as a separate sanity-check set.
3. **NORMAL:** windows with no anchor category within a buffer period.
4. **Cross-check:** for the 3 keyword-backed categories, compare
   keyword-derived labels against `ground_truth_episodes.csv` — they should
   agree (by construction); mismatches indicate a bug in either the
   generator or the labeling script, not real data ambiguity.

## Class imbalance

`NORMAL` will vastly outnumber the four risk categories. Start with
`class_weight="balanced"` in `RandomForestClassifier` before reaching for
resampling (SMOTE etc.) — same as PLAN.md's original guidance, unchanged.

## Feature engineering (per window, per pod)

| Feature | Stream | Computation | Generalizes across profiles? |
|---|---|---|---|
| `warn_event_count_by_reason` | k8s_events | count of `Warning` events per `reason` in window | **Yes — fixed vocab, strongest signal** |
| `mem_pct_of_limit` | metrics | `memory_bytes / memory_limit_bytes` | Yes, relative |
| `cpu_pct_of_limit` | metrics | `cpu_millicores / cpu_limit_millicores` | Yes, relative |
| `mem_slope`, `cpu_slope` | metrics | linear-fit slope of the metric over the window | Yes — "ramping fast" is shape, not scale |
| `mem_zscore`, `cpu_zscore` | metrics | vs. that pod's own rolling baseline (pre-episode) | Yes |
| `error_ratio`, `warn_ratio` | app_logs (`log_level`) | counts / total lines in window | Yes |
| `max_severity_run` | app_logs (`log_level`) | longest consecutive WARN/ERROR run | Yes |
| `escalation_flag` | app_logs (`log_level`) | 1 if window shows INFO→WARN→ERROR order | Yes |
| `severity_keyword_density` | app_logs (`message`) | count of fixed generic error-vocabulary terms (`timeout`, `failed`, `denied`, `backoff`, `exceeded`, ...) / line count | Yes — fixed lexicon, not per-template |
| `latency_zscore` | app_logs (`message`, parsed) | extracted `{X}ms` values via regex/Drain3 param, z-scored vs. pod's own baseline | Yes, once relative |
| Drain3 template-frequency vector | app_logs (`message`) | per-window count of each Drain3 template ID | **No — app-vocab specific, same-app only** |
| Drain3 template novelty flag | app_logs (`message`) | 1 if window contains a template never seen before for this pod | Yes (concept transfers; dictionary doesn't) |

Template-frequency vectors are kept as an **auxiliary, same-app-only**
feature set — useful for in-distribution accuracy, explicitly expected
**not** to help (and to be excluded from) the out-of-distribution
evaluation, so its inclusion doesn't quietly inflate the headline
generalization number.

## Stage 1 — Isolation Forest (unsupervised)

- Trained on `NORMAL`-labeled windows from the **training profiles only**
  (never the held-out profile).
- Uses the generalizable feature subset (table above, excluding Drain3
  template-frequency vectors) so the anomaly gate itself is expected to
  transfer to the held-out profile too — worth testing explicitly, not
  assumed.
- Output: anomaly score per window, thresholded (`contamination` starting
  at 0.02–0.05, tuned against false-positive rate on labeled `NORMAL`
  windows from training profiles).

## Stage 2 — Random Forest (supervised, multi-class)

- Trained only on labeled precursor windows + sampled `NORMAL` windows,
  from the **training profiles only**.
- Logistic Regression (one-vs-rest) trained alongside as baseline, same
  data, per PLAN.md's original evaluation plan.
- **Naive baseline for the generalization claim specifically:** a
  keyword/template-only classifier (ignoring the relative-metrics and
  event-reason features) trained the same way — expected to look
  competitive in-distribution and collapse out-of-distribution, making the
  value of the relative-feature design visible as a number, not an
  assertion.

## Train / validation / test split

1. **Training profiles (2 of 3):** time-based split within these profiles
   for in-distribution validation (standard holdout, same apps, later time
   range).
2. **Held-out profile (1 of 3):** **never touched** during training or
   hyperparameter tuning. Used exactly once, at the end, for the
   out-of-distribution evaluation.

This is the one part of the design that must not be relaxed for
convenience — leaking the held-out profile into tuning at any point
invalidates the entire generalization claim.
