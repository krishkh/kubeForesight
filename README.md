# Kubernetes Fault Prediction Using Log Anomaly Detection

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

## The data

- `k8s_app_logs_1000.csv` — synthetic Kubernetes/Istio-style logs. Columns:
  `timestamp`, `pod_name`, `namespace`, `log_level`, `message`. 1000 rows.
- Incident keywords already appear in `message` text (e.g. `"OOMKilled -
process terminated due to out-of-memory"`, `"CrashLoopBackOff"`,
  `"Liveness probe failed"`), which means labels can be extracted directly
  via keyword matching rather than requiring manual annotation.
- **Important nuance:** the window containing the failure keyword itself is
  the _detection_ case, not the _prediction_ case. Training examples for each
  risk category must come from the window **before** the incident line (its
  precursor), not the window containing it — otherwise the model just learns
  to recognize the word "OOMKilled," which is useless for early warning.
- Whether this dataset actually has a real precursor build-up (vs. jumping
  straight from routine logs to failure) is unverified — see `PLAN.md` and
  `check_lead_time.py` for how to check this before trusting it for anything
  beyond pipeline plumbing.

## Full production pipeline (target architecture, not all built yet)

```
Kubernetes Cluster ─┐
Application Logs ───┼──> OpenTelemetry Collector ──> Grafana Loki (storage)
Kubernetes Events ──┘
                                    │
                                    v
                         Drain3 (log template parsing)
                                    │
                                    v
                    Sliding-window feature engineering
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

Right now we're working with a static CSV as a stand-in for the live log
stream — collection (OpenTelemetry/Loki) hasn't been built yet. The near-term
goal is to prove the labeling → windowing → feature-engineering → Isolation
Forest → Random Forest chain works end to end on this CSV before wiring up
real cluster collection.

## Where to start

Read `PLAN.md` for the detailed technical plan, open questions, and the
concrete next build steps. It has the labeling logic, feature list, and
evaluation approach spelled out.

## Reference documents

- `Kubernetes_Fault_Prediction_Synopsis.docx` — the full academic synopsis
  (AKTU format) covering literature review, methodology, math formulation,
  hardware/software requirements, etc. Useful for the "why," less useful for
  "what to code next" — that's what `PLAN.md` is for.
- `check_lead_time.py` — script to check whether the CSV actually has
  meaningful precursor signal before each incident, or just jumps straight
  from normal to failure.
