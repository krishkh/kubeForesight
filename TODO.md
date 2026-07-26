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
- [x] Validate x=2, x=3, and x=4 against the preregistered untouched
  `search-indexer` profile. All detect 13/16 episodes; see
  `docs/design/12-blind-search-indexer-results.md`.
- [ ] Choose or tune x only with another validation source. Do not tune it on
  `search-indexer`, because its blind result has now been revealed.

## Model validation

- Treat CPU cross-profile generalization as an open model problem. Frozen raw
  CPU precision was 0.147 on `image-processor` and 0.151 on the untouched
  `search-indexer` profile.
- Investigate why three of four blind probe-failure episodes fail consecutive
  confirmation without changing the frozen blind evaluation result.
- Measure permutation importance on held-out data; do not rely only on Random
  Forest impurity importance.
- Tune and validate the `stage2_is_uncertain` thresholds on a dedicated
  validation split.
- Add more independently varied service profiles and healthy workload shapes.
- Validate with a different simulator or controlled Kubernetes fault
  experiments before making real-world accuracy claims.
