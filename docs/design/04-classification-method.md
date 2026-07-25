# Classification Method

## Output classes

Exactly 5, mutually exclusive, per pod per window:

```
NORMAL
OOM_KILL_RISK
CRASH_LOOP_RISK
PROBE_FAILURE_RISK
CPU_OVERLOAD_RISK
```

## Decision flow (inference time)

```
window features (all 3 streams, per pod)
        |
        v
Stage 1 — Isolation Forest
        |
   anomaly score > threshold?
        |
   no ──────────────────────> NORMAL  (cheap path, most windows end here)
        |
   yes
        v
Stage 2 — Random Forest (multi-class)
        |
        v
one of: OOM_KILL_RISK / CRASH_LOOP_RISK /
        PROBE_FAILURE_RISK / CPU_OVERLOAD_RISK
        (Stage 2 can itself predict NORMAL if it disagrees with Stage 1 —
         report this disagreement rate, don't hide it)
```

Stage 1 exists purely to keep the expensive Stage 2 model off the vast
majority of (normal) windows — it is never the thing that names a risk
category.

## Evaluation protocol

Two distinct reported results, never collapsed into one number:

1. **In-distribution:** trained on profiles A+B, tested on a held-out
   time-split of A+B. Expected to look good — a sanity check that the
   pipeline works at all, **not** evidence of generalization.
2. **Out-of-distribution:** trained on A+B, tested on profile C (never seen
   in training or tuning). This is the actual generalization number.

For both, report:

- **Precision / recall / F1 per class** (not aggregate accuracy — `NORMAL`
  majority class makes aggregate accuracy meaningless, per PLAN.md's
  original note).
- **Prediction lead time per category:** for each true positive, how far
  before `event_time` (from `ground_truth_episodes.csv`) did the alert
  fire. `CPU_OVERLOAD_RISK` expected to behave differently (weaker/no event
  signal, metrics-only) — report it separately, don't average it in.
- **Naive baseline comparison:** (a) "alert only when `log_level ==
  ERROR`" (PLAN.md's original threshold baseline), and (b) the
  keyword/template-only classifier from `03-training-method.md`. Both run
  through the same in-distribution/out-of-distribution split. The point of
  (b) specifically is to show — with a number, not a claim — whether
  relative/event-based features actually transfer where template-based ones
  don't.

## Success criteria for this proof of concept

Before calling the POC a validation of the approach (not just of the
plumbing), the out-of-distribution run needs to show, at minimum:

- Non-trivial recall (meaningfully > 0, and > the naive baselines) on at
  least the 2 categories with real k8s event support (`CRASH_LOOP_RISK`,
  `PROBE_FAILURE_RISK`) on the held-out profile.
- Lead time > 0 (alert fires before `event_time`, not at or after it) for
  true positives on the held-out profile.
- A visible gap between in-distribution and out-of-distribution results is
  expected and fine to report — the point is measuring the gap honestly,
  not eliminating it in a first pass.

If out-of-distribution recall is at-or-below the naive baselines across the
board, that's a real negative result for this design (most likely meaning
the "relative feature" fix wasn't enough, or the synthetic profiles aren't
different enough from each other to be a meaningful test) — not a bug to
paper over.
