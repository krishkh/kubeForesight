# X-Window Confirmation Analysis

Uncertain non-NORMAL predictions abstain. NO_CONSENSUS and INSUFFICIENT_DATA mean no alert for operational metrics.

| Split | x | Accuracy | Macro F1 | CPU P | CPU R | CPU F1 | False alert runs | Episodes | Median lead (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| held_out | 2 | 0.9955 | 0.846 | 1.000 | 0.738 | 0.849 | 0 | 12/12 | 435 |
| held_out | 3 | 0.9959 | 0.868 | 0.902 | 0.754 | 0.821 | 5 | 12/12 | 435 |
| held_out | 4 | 0.9953 | 0.841 | 1.000 | 0.705 | 0.827 | 0 | 12/12 | 405 |
| in_distribution | 2 | 0.9969 | 0.888 | 1.000 | 0.867 | 0.929 | 0 | 7/7 | 510 |
| in_distribution | 3 | 0.9975 | 0.916 | 1.000 | 0.867 | 0.929 | 0 | 7/7 | 510 |
| in_distribution | 4 | 0.9966 | 0.876 | 1.000 | 0.822 | 0.902 | 0 | 7/7 | 480 |

These are retrospective synthetic-data results. The held-out profile already influenced protocol design and is exploratory, not an untouched final test.
