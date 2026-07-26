# X-Window Confirmation Protocol and Results

The x-window protocol is alert post-processing over existing 60-second model
predictions. It does not retrain or modify the underlying model.

## Protocol

- Window length: 60 seconds.
- Stride: 30 seconds.
- Configurable confirmation size, default x=3.
- Required votes: `floor(x / 2) + 1`.
- Uncertain non-NORMAL predictions abstain.
- NORMAL remains a full vote.
- A split vote returns `NO_CONSENSUS`, not NORMAL.
- Missing telemetry returns `INSUFFICIENT_DATA`.

An uncertain NORMAL result remains a NORMAL vote deliberately. The uncertainty
flag describes fault-subtype ambiguity, and this POC biases the alert protocol
against false fault alarms. The corresponding recall loss is reported.

## Current retrospective evaluation

| Split | x | Accuracy | Macro F1 | CPU precision | CPU recall | CPU F1 | False alert runs | Episodes | Median lead |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Held out | 2 | 0.9955 | 0.846 | 1.000 | 0.738 | 0.849 | 0 | 12/12 | 435s |
| Held out | 3 | 0.9959 | 0.868 | 0.902 | 0.754 | 0.821 | 5 | 12/12 | 435s |
| Held out | 4 | 0.9953 | 0.841 | 1.000 | 0.705 | 0.827 | 0 | 12/12 | 405s |
| In distribution | 2 | 0.9969 | 0.888 | 1.000 | 0.867 | 0.929 | 0 | 7/7 | 510s |
| In distribution | 3 | 0.9975 | 0.916 | 1.000 | 0.867 | 0.929 | 0 | 7/7 | 510s |
| In distribution | 4 | 0.9966 | 0.876 | 1.000 | 0.822 | 0.902 | 0 | 7/7 | 480s |

The raw held-out per-window baseline had macro F1 0.789 and CPU F1 0.252.
All tested x values improved the operational CPU result while retaining every
currently represented episode.

## Interpretation

x=3 has the strongest held-out and in-distribution macro F1 in this run. That
does not make it an unbiased winner: the held-out profile already motivated
and influenced this protocol.

A two-window false-positive run can confirm under both x=2 and x=3 because
both require two matching votes. x=4 requires three and mechanically rejects
every one- or two-window run. x=3 still performs well here because uncertain
fault predictions abstain and because it sacrifices less recall than x=4.

Probability averaging was deliberately deferred. Majority voting caps one
overconfident wrong window at one ballot, directly addressing the current CPU
false-positive pattern.

Before making an accuracy claim, repeat the evaluation on a new untouched
profile, a different simulator, or controlled real Kubernetes fault data.
