# Kubernetes Fault Prediction POC Results

- Training profiles: checkout-service, notification-worker
- Held-out profile: image-processor
- Training windows: 28,010
- Seed: 42

## Model comparison

| Split | Model | Macro F1 |
|---|---|---:|
| in_distribution | two_stage | 0.913 |
| in_distribution | logistic_regression | 0.684 |
| in_distribution | keyword_baseline | 0.571 |
| held_out | two_stage | 0.789 |
| held_out | logistic_regression | 0.619 |
| held_out | keyword_baseline | 0.613 |

## Held-out profile: two-stage model

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| NORMAL | 0.998 | 0.981 | 0.990 | 16909 |
| OOM_KILL_RISK | 0.981 | 0.867 | 0.920 | 60 |
| CRASH_LOOP_RISK | 1.000 | 0.708 | 0.829 | 65 |
| PROBE_FAILURE_RISK | 1.000 | 0.915 | 0.956 | 59 |
| CPU_OVERLOAD_RISK | 0.147 | 0.902 | 0.252 | 61 |
| MACRO_AVG | 0.825 | 0.875 | 0.789 | 17154 |

## Isolation Forest gate

| Split | Normal false-positive rate | Risk recall |
|---|---:|---:|
| in_distribution | 0.096 | 0.910 |
| held_out | 0.162 | 0.890 |

## Episode lead time

| Split | Category | Detected episodes | Median earliest lead time (s) |
|---|---|---:|---:|
| held_out | CPU_OVERLOAD_RISK | 3 | 600 |
| held_out | CRASH_LOOP_RISK | 3 | 480 |
| held_out | OOM_KILL_RISK | 3 | 450 |
| held_out | PROBE_FAILURE_RISK | 3 | 450 |
| in_distribution | CPU_OVERLOAD_RISK | 2 | 615 |
| in_distribution | CRASH_LOOP_RISK | 1 | 480 |
| in_distribution | OOM_KILL_RISK | 2 | 645 |
| in_distribution | PROBE_FAILURE_RISK | 2 | 600 |

These results use synthetic data. They validate pipeline plumbing and cross-profile evaluation, not production-cluster performance. The current held-out set contains three independent episodes per risk category; overlapping windows are not independent samples.
