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
2. **Sanity-check the generator's real output** — run `check_lead_time.py`
   against the generated `app_logs.csv` and the stronger statistical
   validation (quartile WARN/ERROR trend, matched-normal-window comparison)
   to confirm real build-up on the actual 48h dataset, not just the unit
   tests' short synthetic runs. If it doesn't hold up, fix before moving on.
3. **Labeling script** — keyword anchors (reused from `check_lead_time.py`)
   + ground-truth cross-check for the 3 keyword-backed categories;
   `ground_truth_episodes.csv` directly for `CPU_OVERLOAD_RISK`. Per
   `docs/design/03-training-method.md` §Labeling.
4. **Feature engineering script** — the full feature table in
   `docs/design/03-training-method.md`: relative metrics (% of limit,
   z-score, slope), event-reason counts, log-level ratios, severity-keyword
   density, Drain3 template novelty (same-app auxiliary only).
5. **Stage 1 — Isolation Forest**, trained on `NORMAL` windows from the 2
   training profiles only.
6. **Stage 2 — Random Forest + Logistic Regression baseline + naive
   keyword-only baseline** (the third one exists specifically to show
   whether the relative/event-based features actually generalize where
   keyword/template ones don't).
7. **Evaluation** — per-class precision/recall/F1 and lead time, run twice:
   in-distribution (held-out time-split of training profiles) and
   out-of-distribution (the profile never seen in training). Report both,
   never collapsed into one number. Check against the success criteria in
   `docs/design/04-classification-method.md`.
8. **Only after 1–7 hold up:** repeat the exercise against a real local
   cluster (kind/minikube) with real chaos-engineering-induced faults
   (memory-leak container, bad liveness probe, CPU-spin container),
   replacing one synthetic profile with a genuinely real one, same
   pipeline unchanged. Confirmed direction, not yet started.
9. **Only after 8 works:** wire up live collection (OpenTelemetry Collector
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
4. ~~Build the fault-injection generator now or later?~~ **Resolved: now —
   in progress, this file's current step 1.**
5. **New, not yet resolved:** are 3 synthetic profiles enough to make the
   out-of-distribution test meaningful, or does it need more/more-different
   profiles before the held-out result means anything? Revisit after step 7
   produces a first real number.

---

## 6. Files in the project

- `k8s_app_logs_1000.csv` — original dataset. Confirmed unusable for
  training/eval (see §2). Kept for plumbing/demo only.
- `src/scripts/check_lead_time.py` — precursor-signal diagnostic.
  Task 1, done; also reused in step 2 above to validate the synthetic
  generator's output.
- `docs/design/` — full spec (see §3).
- `src/scripts/generate_synthetic_logs.py` — built, tested (76 unit tests
  in `tests/test_generate_synthetic_logs.py`), step 1 done.
- `Kubernetes_Fault_Prediction_Synopsis.docx` — academic writeup (background,
  literature review, math formulation, hardware/software requirements).
  Context only, not a build guide.
