# Frozen-Model Blind Profile Evaluation

Profile: `search-indexer`  
Feature windows: 22,872  
Independent episodes: 16 (4 per fault category)

## Per-window model

| Class | Precision | Recall | F1 | Support |
|---|---:|---:|---:|---:|
| NORMAL | 0.998 | 0.984 | 0.991 | 22585 |
| OOM_KILL_RISK | 0.971 | 0.825 | 0.892 | 80 |
| CRASH_LOOP_RISK | 0.891 | 0.740 | 0.809 | 77 |
| PROBE_FAILURE_RISK | 1.000 | 0.600 | 0.750 | 60 |
| CPU_OVERLOAD_RISK | 0.151 | 0.943 | 0.260 | 70 |
| MACRO_AVG | 0.802 | 0.818 | 0.740 | 22872 |

## X-window protocol

| x | Accuracy | Macro F1 | CPU P | CPU R | CPU F1 | False runs | Episodes | Median lead |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 0.9929 | 0.658 | 0.963 | 0.743 | 0.839 | 1 | 13/16 | 360s |
| 3 | 0.9936 | 0.693 | 0.862 | 0.800 | 0.830 | 3 | 13/16 | 360s |
| 4 | 0.9927 | 0.646 | 1.000 | 0.729 | 0.843 | 0 | 13/16 | 330s |

The model, feature definitions, uncertainty thresholds, and x-window rules were frozen before this profile was generated. This remains synthetic evidence from the same simulator implementation, not a production accuracy claim.
