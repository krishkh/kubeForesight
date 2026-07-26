# KubeForesight: Kubernetes Fault Prediction Using Log Anomaly Detection

> **Setup and execution:** See [`SETUP.md`](SETUP.md) for complete Bash
> commands to create the virtual environment, train the models, view results,
> and start the FastAPI/Uvicorn demo.
>
> **Learning guides:** See [`WALKTHROUGH.md`](WALKTHROUGH.md) for a
> beginner-friendly training explanation and
> [`POC_RESULTS_EXPLAINED.md`](POC_RESULTS_EXPLAINED.md) for a plain-language
> interpretation of the POC results, evidence, and limitations. See
> [`REPORTS_GUIDE.md`](REPORTS_GUIDE.md) for a file-by-file explanation of
> the generated evaluation reports.

## What this project is

A system that watches Kubernetes application/cluster logs and predicts specific
kinds of failure **before** they happen, instead of just alerting after the
fact. It's a B.Tech major project (Group 132, AKTU), but the goal here is to
build a real, working pipeline — not just a paper.

## The core idea

Most Kubernetes monitoring today is reactive: a threshold gets crossed, a Pod
crashes, and _then_ someone gets paged. Failures usually don't happen
instantly though — there's a build-up (rising memory pressure, repeated
restarts, probe failures, CPU saturation) visible in the logs beforehand. This
project tries to catch that build-up early enough to act on it.

## What we're predicting

Not a generic "anomaly" — five specific outcomes, per log window per pod:

- `NORMAL`
- `OOM_KILL_RISK`
- `CRASH_LOOP_RISK`
- `PROBE_FAILURE_RISK`
- `CPU_OVERLOAD_RISK`

This is a **multi-class classification problem**, not binary anomaly
detection.

## The approach (two stages)

1. **Stage 1 — cheap unsupervised gate (Isolation Forest).** Runs continuously
   over every log window, flags "this looks unusual" vs "this looks normal."
   Needs no labels. Cheap enough to run on everything.
2. **Stage 2 — supervised classifier (Random Forest, primary; Logistic
   Regression as a baseline).** Only runs on windows Stage 1 flags. Predicts
   _which_ of the four risk categories it is. Needs labeled precursor
   examples to train on.

Isolation Forest alone cannot tell us _which_ risk category something is —
it only knows "unusual." The category label has to come from Stage 2.

Both stages train on features pulled from **three streams per pod**, not log
text alone — see "The data" below.

## The data

### What we started with, and what we found

`k8s_app_logs_1000.csv` — synthetic Kubernetes/Istio-style logs (columns:
`timestamp`, `pod_name`, `namespace`, `log_level`, `message`, 1000 rows) was
the original stand-in dataset. `check_lead_time.py` was written to check
whether it actually had a real precursor build-up before incidents, or just
jumped straight from normal logs to failure.

**Result: it doesn't have one.** `log_level` in that file is statistically
independent of proximity to the incident — a WARN/ERROR line shows up before
an OOM/crash-loop event at roughly the same rate as chance would predict, not
because of a real build-up. It's also too sparse to window meaningfully (100
pods, ~10 rows/pod, ~11hr median gap between same-pod log lines). It's still
kept in the repo — useful for pipeline plumbing/demoing, and it's the reason
this project moved to a synthetic generator rather than assuming the data was
fine. See `docs/design/01-anomalies.md` for the category-by-category detail.

### What replaces it: a synthetic, multi-profile fault-injection generator

Rather than one flat CSV, the project now generates data for **several
distinct simulated services** ("profiles" — different names, resource
limits, and log phrasing per profile), across **three separate streams per
pod**, mirroring what a real cluster actually produces:

1. **Application logs** — free-text, per-app phrasing (weakest generalizer,
   good for error-ratio/escalation signal).
2. **Kubernetes Events** — standardized `reason` vocabulary from kubelet
   itself (`BackOff`, `Unhealthy`, ...), identical across every app on every
   cluster — the strongest generalization signal of the three.
3. **Metrics** — CPU/memory usage vs. limit, sampled independently of log
   timing, same as a real cAdvisor/Prometheus scrape.

The reason for three streams and multiple profiles instead of one CSV: a
model trained on a single app's absolute thresholds and log vocabulary would
only prove it memorized that app, not that it predicts failures in general.
Training on 2 profiles and evaluating on a 3rd, never-seen profile is the
actual generalization test. Full spec: `docs/design/`.

Generate the dataset (deterministic — same seed and args always produce the
same output, so it's not committed to Git; see `.gitignore`):

```
python src/scripts/generate_synthetic_logs.py --out-dir public/dataset/synthetic --sim-hours 48 --episodes-per-pod 4 --seed 42
```

## Full production pipeline (target architecture, not all built yet)

```
Kubernetes Cluster ─┐
Application Logs ───┼──> OpenTelemetry Collector ──> Grafana Loki (log storage)
Kubernetes Events ──┤                             └─> Metrics store (cAdvisor/Prometheus-style)
Metrics ────────────┘
                                    │
                                    v
              Drain3 (log template parsing) + event/metric aggregation
                                    │
                                    v
                    Sliding-window feature engineering
                          (per pod, across all 3 streams)
                                    │
                                    v
                  Isolation Forest (Stage 1: unusual? y/n)
                                    │
                              flagged windows
                                    │
                                    v
        Random Forest / Logistic Regression (Stage 2: which risk category?)
                                    │
                                    v
                    Grafana Dashboard (early-warning alerts)
```

Right now we're working with static synthetic CSVs as a stand-in for the live
stream — collection (OpenTelemetry/Loki/metrics) hasn't been built yet. The
near-term goal is to prove the full chain — generation → labeling →
windowing → feature-engineering → Isolation Forest → Random Forest →
cross-profile evaluation — works end to end before wiring up real cluster
collection. Once it does, the plan (confirmed) is to redo the same exercise
against a real local cluster (kind/minikube) with real chaos-engineering-
induced faults, replacing the synthetic profiles with a real one.

## Where to start

Read `PLAN.md` for the current build status and concrete next steps. Read
`docs/design/` for the detailed spec this plan is built from:

- `docs/design/01-anomalies.md` — the 5 target classes, precursor patterns,
  and which ones have real Kubernetes Event support vs. which don't.
- `docs/design/02-data-streams.md` — the 3-stream schema and multi-profile
  generalization design.
- `docs/design/03-training-method.md` — windowing, feature engineering,
  train/holdout split.
- `docs/design/04-classification-method.md` — decision flow, evaluation
  protocol, and this POC's concrete success criteria.
- `docs/design/05-io-requirements.md` — input/output schemas, POC vs.
  target production system.
- `docs/design/11-blind-profile-preregistration.md` — the frozen test design
  for a service profile that did not influence development.
- `docs/design/12-blind-search-indexer-results.md` — the honest blind result:
  confirmed CPU generalization weakness and the x-window recall trade-off.

## Reference documents

- `Kubernetes_Fault_Prediction_Synopsis.docx` — the full academic synopsis
  (AKTU format) covering literature review, methodology, math formulation,
  hardware/software requirements, etc. Useful for the "why," less useful for
  "what to code next" — that's what `PLAN.md` and `docs/design/` are for.
- `src/scripts/check_lead_time.py` — script that confirmed
  `k8s_app_logs_1000.csv` lacks usable precursor signal (see "The data"
  above) — the finding that drove the move to a synthetic generator.

## Run the proof of concept

Create and activate an isolated environment in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Generate data if `public/dataset/synthetic/` is absent:

```powershell
python src/scripts/generate_synthetic_logs.py `
  --out-dir public/dataset/synthetic `
  --sim-hours 48 `
  --episodes-per-pod 4 `
  --seed 42
```

Build windows, train, and evaluate:

```powershell
python src/scripts/build_features.py
python src/scripts/train_poc.py --held-out-profile image-processor
```

Analyze configurable rolling confirmation:

```powershell
python src/scripts/analyze_x_windows.py --x 2 3 4
```

Run the API:

```powershell
uv run dev
```

or directly:

```powershell
uvicorn api.main:app --app-dir src --reload
```

Open `http://127.0.0.1:8000/docs` for the interactive Swagger demo.
Evaluation tables, confusion matrices, predictions, and lead-time results are
written to `artifacts/reports/`. The generated dataset and binary model bundle
are reproducible local artifacts and are intentionally ignored by Git.

The API provides `/predict/raw-window` for one 60-second window and
`/predict/raw-series` for longer telemetry with configurable rolling x-window
majority confirmation. Ready-to-run five-minute payloads are in
`examples/raw_series/`.

The later preregistered `search-indexer` evaluation is intentionally separate
from model training. It confirmed that raw CPU precision does not generalize
well across profiles (0.151), while x-window confirmation improves CPU
precision but misses 3 of 16 independent episodes. See
`docs/design/12-blind-search-indexer-results.md`; do not read the roughly 99%
ordinary accuracy as a production claim because the data is overwhelmingly
`NORMAL`.
