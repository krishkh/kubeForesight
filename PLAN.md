# PLAN.md — Kubernetes Fault Prediction Pipeline

This is the working build tracker. Detailed spec now lives in `docs/design/`
— this file tracks status and the concrete next build steps, and shouldn't
duplicate the spec (see those files for exact schemas/features/eval design).

---

## 1. Goal, restated precisely

Given a stream of Kubernetes/application log lines, Kubernetes Events, and
metrics, predict — **ahead of time, not at the moment of failure** — whether
a given pod is heading toward one of:

- `OOM_KILL_RISK`
- `CRASH_LOOP_RISK`
- `PROBE_FAILURE_RISK`
- `CPU_OVERLOAD_RISK`

or is behaving normally (`NORMAL`).

The operative word is **ahead of time**. A model that only recognizes the
word "OOMKilled" after it's already been logged is a detector, not a
predictor, and is not the goal.

A second requirement, added after the original draft of this plan: the model
has to show evidence it generalizes across different apps/services, not just
memorize one app's thresholds and log vocabulary. See
`docs/design/03-training-method.md` (train/holdout split) and
`docs/design/04-classification-method.md` (evaluation protocol) for how this
is tested.

---

## 2. Task 1 — DONE: verified the original dataset lacks lead-time signal

Ran `check_lead_time.py` against `k8s_app_logs_1000.csv`. Result:

- `log_level` is statistically independent of proximity to an incident —
  no real precursor build-up, just random noise (WARN/ERROR rate before an
  incident matches the dataset's overall base rate).
- Too sparse to window anyway: 100 pods, ~10 rows/pod, ~11hr median gap
  between same-pod log lines.
- `PROBE_FAILURE_RISK`: zero examples in the file at all (contradicts an
  earlier claim in this repo that one existed — corrected).
- `CPU_OVERLOAD_RISK`: no keyword/example, as originally suspected.

**Decision (per this file's original decision rule): the dataset is
plumbing-only, not usable for training/eval.** Kept in the repo for that
purpose. Moved straight to building the synthetic fault-injection generator
rather than searching for a denser real dataset — see
`docs/design/02-data-streams.md` for why (exact ground truth, controlled
lead time, and CPU_OVERLOAD_RISK coverage aren't available any other way).

---

## 3. Design reference

Full spec, don't duplicate here:

- `docs/design/01-anomalies.md` — the 5 classes, precursor pattern and
  event-marker per category (including which ones have real Kubernetes
  Event support and which don't — `CPU_OVERLOAD_RISK` has none, by design,
  not a bug).
- `docs/design/02-data-streams.md` — 3-stream schema (app logs, k8s events,
  metrics), multi-profile design.
- `docs/design/03-training-method.md` — windowing, labeling, feature table,
  Stage 1/Stage 2 setup, train/holdout split.
- `docs/design/04-classification-method.md` — decision flow, evaluation
  protocol, POC success criteria.
- `docs/design/05-io-requirements.md` — input/output schemas.

---

## 4. Concrete next build steps, in order

1. ~~Build `src/scripts/generate_synthetic_logs.py`~~ **DONE** — 3 service
   profiles, 3 streams (`app_logs.csv`, `k8s_events.csv`, `metrics.csv`) +
   `ground_truth_episodes.csv`, 76 passing unit tests. Per
   `docs/design/02-data-streams.md`. Regenerate the dataset (deterministic,
   not committed — see `.gitignore`) with:
   ```
   python src/scripts/generate_synthetic_logs.py --out-dir public/dataset/synthetic --sim-hours 48 --episodes-per-pod 4 --seed 42
   ```
2. ~~Validate, label, and window the generated streams~~ **DONE** — 57,180
   eligible 60s/30s-stride windows, including 850 positive-lead-time
   precursor windows and no missing engineered feature values.
3. ~~Build generalizable features~~ **DONE** — limit-relative resource
   features, pod-baseline-relative memory/CPU/latency behavior, slopes,
   severity ratios, generic keyword density, and Kubernetes Event counts.
4. ~~Train Stage 1 and Stage 2~~ **DONE** — Isolation Forest trained only on
   normal windows from `checkout-service` and `notification-worker`;
   class-balanced Random Forest and Logistic Regression baseline trained
   without access to the held-out `image-processor` profile.
5. ~~Evaluate cross-profile behavior~~ **DONE (synthetic POC), then
   remediated once — see below.** Current held-out two-stage macro F1
   `0.789`; crash-loop recall `0.708`; probe-failure recall `0.915`;
   CPU-overload recall `0.902` but precision only `0.147` (the pipeline's
   known weak spot — see `docs/design/09-generator-realism-remediation-results.md`).
   All 12 held-out episodes still receive a correct alert with positive
   lead time. Full tables are in `artifacts/reports/`.
6. ~~Serve saved predictions~~ **DONE** — FastAPI/Uvicorn exposes
   `/health`, `/model-info`, `/predict`, `/predict/batch`,
   `/predict/raw-window` (full feature engineering from raw telemetry, not
   just pre-computed features), and Swagger documentation at `/docs`.
7. ~~Manual challenge-set validation~~ **DONE** — 6 hand-authored raw
   telemetry windows (never generated by the synthetic pipeline) run
   against the trained model; findings and the generator remediation that
   followed are in `docs/design/08-manual-raw-window-validation-observations.md`
   and `docs/design/09-generator-realism-remediation-results.md`. Result:
   6/6 match after remediation (one is a genuine near-tie, correctly
   flagged `stage2_is_uncertain`), but CPU-overload false alarms got worse,
   not better — an open problem, not a solved one.
8. **Synopsis preparation:** use the architecture, held-out metrics,
   confusion matrix, lead-time table, and Swagger responses while clearly
   identifying the results as synthetic, and naming the CPU-overload
   precision weakness explicitly rather than leading with recall alone.
9. **Next validation milestone:** repeat the exercise against a real local
   cluster (kind/minikube) with real chaos-engineering-induced faults
   (memory-leak container, bad liveness probe, CPU-spin container),
   replacing one synthetic profile with a genuinely real one, same
   pipeline unchanged. Confirmed direction, not yet started.
10. **Only after 9 works:** wire up live collection (OpenTelemetry Collector
    → Loki + metrics store) so the same pipeline runs against a live cluster
    instead of static files.

---

## 5. Open questions — status

1. ~~Does `k8s_app_logs_1000.csv` have a real `CPU_OVERLOAD_RISK` example?~~
   **Resolved: no, and it never will (real k8s doesn't log CPU throttling as
   an event either) — this category is metrics + app-log-timeout-rate only,
   by design. See `docs/design/01-anomalies.md`.**
2. ~~Is 1000 rows enough log density per pod?~~ **Resolved: no. Fixed by the
   synthetic generator's dense continuous logging (~5-15s/row/pod), not by
   a bigger real dataset.**
3. ~~Precursor lookback window size?~~ **Resolved: 60s window / 30s stride,
   viable now that density is fixed. See `docs/design/03-training-method.md`.**
4. ~~Build the fault-injection generator now or later?~~ **Resolved and
   completed.**
5. **Are 3 synthetic profiles enough?** **Resolved for the first POC only:**
   enough to exercise a strict held-out-profile evaluation, but not enough
   to support a broad production generalization claim. Add more synthetic
   diversity and a real cluster profile after the synopsis.

---

## 6. Files in the project

- `k8s_app_logs_1000.csv` — original dataset. Confirmed unusable for
  training/eval (see §2). Kept for plumbing/demo only.
- `src/scripts/check_lead_time.py` — precursor-signal diagnostic.
  Task 1, done; also reused in step 2 above to validate the synthetic
  generator's output.
- `docs/design/01`–`06` — full spec (see §3). `07`–`09` are dated
  validation/remediation logs (independent validation, manual challenge-set
  results, generator realism fixes), not living spec — read them as history,
  not current status.
- `src/scripts/generate_synthetic_logs.py` — built, tested (77 unit tests
  in `tests/test_generate_synthetic_logs.py`), step 1 done. Now generates
  overlapping (not perfectly disjoint) fault signals and realistic healthy
  busy-load periods — see doc `09`.
- `src/modules/` — reusable loading, labeling, feature, modeling,
  evaluation, artifact, and inference modules. `constants.py` separates
  `STAGE2_FEATURE_COLUMNS` (used for fault-type classification) from the
  fuller `FEATURE_COLUMNS` (used for the Stage 1 anomaly gate), to keep
  terminal-only/generic-shortcut features out of the classifier.
- `src/scripts/build_features.py` and `src/scripts/train_poc.py` — thin POC
  command-line entry points.
- `src/api/` — FastAPI/Uvicorn inference service: `/health`, `/model-info`,
  `/predict`, `/predict/batch`, `/predict/raw-window` (full feature
  engineering from raw telemetry).
- `examples/raw_window_cpu.json` and `examples/raw_windows/` — worked
  example plus the 6-case manual challenge set (doc `08`/`09`); the 6 files
  are meant to stay unchanged as a standing regression set.
- `artifacts/reports/` — compact POC metrics, confusion matrices, lead-time
  results, and synopsis-ready summary.
- `TODO.md` — open follow-up items (consecutive-window/combined-probability
  alerting, more profiles, etc.).
- `Kubernetes_Fault_Prediction_Synopsis.docx` — academic writeup (background,
  literature review, math formulation, hardware/software requirements).
  Context only, not a build guide.
