# Blind Search-Indexer Evaluation Results

This is the result of the frozen evaluation preregistered in
`11-blind-profile-preregistration.md`. The saved model, feature definitions,
uncertainty thresholds, generator profile, seed, and x-window rules were not
changed after predictions were revealed.

## Verdict

The test confirms a cross-profile generalization gap, especially for
`CPU_OVERLOAD_RISK`. It does not look like ordinary training-set
memorization: the model previously performed well on later unseen time from
known profiles, but CPU precision collapses when the service profile changes.

The x-window protocol greatly improves CPU alert precision, but it is not a
free overall improvement. It suppresses three of four probe-failure episodes
and produces a lower macro F1 than the raw per-window model on this blind
profile.

## Test material

- Profile: `search-indexer`, excluded from development `PROFILES`.
- Four replicas across `prod` and `canary`.
- 48 simulated hours.
- 16 independent fault episodes: 4 per fault category.
- 22,872 overlapping feature windows.
- Frozen seed: `20260726`.
- Frozen model: the existing `artifacts/models/model_bundle.joblib`.

The generated data and large row-level predictions remain reproducible local
artifacts and are not committed to Git.

## Raw per-window results

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| NORMAL | 0.998 | 0.984 | 0.991 | 22,585 |
| OOM_KILL_RISK | 0.971 | 0.825 | 0.892 | 80 |
| CRASH_LOOP_RISK | 0.891 | 0.740 | 0.809 | 77 |
| PROBE_FAILURE_RISK | 1.000 | 0.600 | 0.750 | 60 |
| CPU_OVERLOAD_RISK | 0.151 | 0.943 | 0.260 | 70 |
| Macro average | 0.802 | 0.818 | 0.740 | 22,872 |

CPU recall is high because the model finds most real CPU windows. CPU
precision is poor because it also labels many non-CPU windows as CPU risk.
Only about 15 in every 100 CPU predictions are correct on this profile.

The comparison that separates profile shift from ordinary memorization is:

| Evaluation data | CPU precision |
|---|---:|
| Later unseen time from known profiles | 0.911 |
| Unseen `image-processor` profile | 0.147 |
| Preregistered unseen `search-indexer` profile | 0.151 |

Performance stays strong when time changes but the known profile shapes remain
the same. It collapses on both unseen service shapes. In ML terms this is
usually called a domain-shift or out-of-distribution generalization failure,
although it is still reasonable to describe the model broadly as overfitted
to the synthetic training profiles.

The approximately 99% ordinary accuracy is not evidence of a nearly perfect
model: 98.7% of the windows are `NORMAL`, so accuracy is dominated by the
majority class. Macro F1 and episode detection are more informative here.

## X-window results

| x | Macro F1 | CPU precision | CPU recall | CPU F1 | False alert runs | Episodes detected |
|---:|---:|---:|---:|---:|---:|---:|
| 2 | 0.658 | 0.963 | 0.743 | 0.839 | 1 | 13/16 |
| 3 | 0.693 | 0.862 | 0.800 | 0.830 | 3 | 13/16 |
| 4 | 0.646 | 1.000 | 0.729 | 0.843 | 0 | 13/16 |

All three settings remove most CPU false alarms, proving that temporal
confirmation can repair alert quality after classification. However, all
three miss the same three `PROBE_FAILURE_RISK` episodes. Probe recall falls to
0.20 for x=2 and x=3 and 0.183 for x=4.

Therefore:

- x=2 is not universally proven best merely because CPU precision is 0.963.
- x=3 has the best blind macro F1 of the tested settings, but it still performs
  below the raw model's 0.740 macro F1.
- x=4 has no false alert runs, but is the most conservative and has the lowest
  macro F1.
- No x value should be selected from this dataset alone. Doing so would reuse
  the blind profile as a tuning set.

## What this proves

This POC proves that the complete data-to-feature-to-model-to-alert pipeline
works and that consecutive-window confirmation can dramatically reduce
isolated false CPU alerts.

It does **not** prove production-ready prediction accuracy. The strongest
remaining findings are:

1. The raw CPU classifier has a repeatable cross-profile generalization
   failure: precision was 0.147 on `image-processor` and 0.151 on this
   untouched `search-indexer` profile.
2. Confirmation trades false-alert reduction for fault recall; weak or short
   probe precursors can be filtered out.
3. Sixteen synthetic episodes are useful POC evidence but too few for a
   universal accuracy claim.
4. The next meaningful evaluation should use a different simulator or real
   Kubernetes telemetry with controlled faults.

## Reproducibility

The exact commands are in `SETUP.md`. Compact reports are under:

```text
artifacts/reports/blind_search_indexer/
```

`blind_evaluation_manifest.json` records the model hash, training profiles,
seed, data configuration, label counts, and evaluated x values.
