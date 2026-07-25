# Project TODO

## Multi-window alert confirmation

- Add a raw-series prediction endpoint that divides longer telemetry ranges
  into consecutive 60-second windows.
- Avoid raising an alert from one isolated anomalous window. Make the required
  number of consecutive anomalous windows configurable, starting with two or
  three.
- Investigate combining anomaly probabilities across recent windows with a
  rolling average or another time-aware score.
- Decide how mixed fault predictions across consecutive windows should be
  handled.
- Return `insufficient_data` for windows without enough metric samples instead
  of inventing telemetry.
- Evaluate the alert rule on held-out episodes and compare false alarms,
  missed incidents, and detection lead time against single-window alerts.

## Model validation

- Investigate the current held-out CPU-overload precision of 0.147 and identify
  which normal or other-fault windows are being classified as CPU risk.
- Measure permutation importance on held-out data; do not rely only on Random
  Forest impurity importance.
- Tune and validate the `stage2_is_uncertain` thresholds on a dedicated
  validation split.
- Add more independently varied service profiles and healthy workload shapes.
- Validate with a different simulator or controlled Kubernetes fault
  experiments before making real-world accuracy claims.
