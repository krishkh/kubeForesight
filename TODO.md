# Project TODO

## Multi-window alert confirmation

- [x] Add a raw-series endpoint using 60-second windows and a 30-second stride.
- [x] Add configurable rolling strict-majority confirmation.
- [x] Make uncertain fault predictions abstain.
- [x] Return `NO_CONSENSUS` for split votes.
- [x] Return `INSUFFICIENT_DATA` instead of inventing missing telemetry.
- [x] Evaluate x=2, x=3, and x=4 for false alerts, episode detection, and lead
  time.
- [ ] Compare probability averaging with majority voting on a new validation
  set. Majority voting is the POC default because one overconfident mistake
  receives only one vote.
- [ ] Validate the chosen x against a new untouched profile or controlled
  Kubernetes experiment. Current held-out results are exploratory because
  they influenced the protocol design.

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
