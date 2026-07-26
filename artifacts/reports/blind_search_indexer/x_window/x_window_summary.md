# X-Window Confirmation Analysis

Uncertain non-NORMAL predictions abstain. NO_CONSENSUS and INSUFFICIENT_DATA mean no alert for operational metrics.

| Split | x | Accuracy | Macro F1 | CPU P | CPU R | CPU F1 | False alert runs | Episodes | Median lead (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| blind_search_indexer | 2 | 0.9929 | 0.658 | 0.963 | 0.743 | 0.839 | 1 | 13/16 | 360 |
| blind_search_indexer | 3 | 0.9936 | 0.693 | 0.862 | 0.800 | 0.830 | 3 | 13/16 | 360 |
| blind_search_indexer | 4 | 0.9927 | 0.646 | 1.000 | 0.729 | 0.843 | 0 | 13/16 | 330 |

These are retrospective synthetic-data results. The held-out profile already influenced protocol design and is exploratory, not an untouched final test.
