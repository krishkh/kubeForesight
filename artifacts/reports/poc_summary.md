# Kubernetes Fault Prediction POC Results

- Training profiles: checkout-service, notification-worker
- Held-out profile: image-processor
- Training windows: 28,007
- Seed: 42

## Model comparison

| Split | Model | Macro F1 |
|---|---|---:|
| in_distribution | two_stage | 0.941 |
| in_distribution | logistic_regression | 0.829 |
| in_distribution | keyword_baseline | 0.712 |
| held_out | two_stage | 0.838 |
| held_out | logistic_regression | 0.584 |
| held_out | keyword_baseline | 0.677 |

## Held-out profile: two-stage model

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| NORMAL | 0.999 | 0.987 | 0.993 | 16875 |
| OOM_KILL_RISK | 0.805 | 0.959 | 0.875 | 73 |
| CRASH_LOOP_RISK | 1.000 | 0.868 | 0.929 | 68 |
| PROBE_FAILURE_RISK | 1.000 | 0.927 | 0.962 | 55 |
| CPU_OVERLOAD_RISK | 0.276 | 0.964 | 0.429 | 83 |
| MACRO_AVG | 0.816 | 0.941 | 0.838 | 17154 |

## Isolation Forest gate

| Split | Normal false-positive rate | Risk recall |
|---|---:|---:|
| in_distribution | 0.101 | 0.936 |
| held_out | 0.103 | 0.946 |

## Episode lead time

| Split | Category | Detected episodes | Median earliest lead time (s) |
|---|---|---:|---:|
| held_out | CPU_OVERLOAD_RISK | 3 | 840 |
| held_out | CRASH_LOOP_RISK | 3 | 630 |
| held_out | OOM_KILL_RISK | 3 | 720 |
| held_out | PROBE_FAILURE_RISK | 3 | 480 |
| in_distribution | CPU_OVERLOAD_RISK | 2 | 420 |
| in_distribution | CRASH_LOOP_RISK | 1 | 840 |
| in_distribution | OOM_KILL_RISK | 2 | 645 |
| in_distribution | PROBE_FAILURE_RISK | 2 | 525 |

These results use synthetic data. They validate pipeline plumbing and cross-profile evaluation, not production-cluster performance. The current held-out set contains three independent episodes per risk category; overlapping windows are not independent samples.
