# Manual Raw-Window Validation Observations

This note records what the saved POC model did with six manually authored
60-second telemetry windows on 2026-07-26. The examples deliberately use
different baselines, values, workloads, and log wording from the existing CPU
example.

> Historical result: this file describes the model before generator-realism
> remediation. See
> [`09-generator-realism-remediation-results.md`](09-generator-realism-remediation-results.md)
> for the changes and current results.

## Important interpretation limit

The value in `actual_class` is our human expectation based on the scenario we
wrote. It is not ground truth observed from a real Kubernetes incident.
Therefore, these six cases are a challenge/smoke test, not a valid accuracy
benchmark. They can expose suspicious behaviour, but they cannot establish a
reliable accuracy percentage.

The API does not give `actual_class` to either model stage. It is used only
after inference to calculate `matches_actual`.

## Results

| Case | Human expectation | Model prediction | Stage 1 | Winning probability | Match |
|---|---|---|---|---:|---|
| Quiet healthy service | `NORMAL` | `NORMAL` | Normal | 0.757 | Yes |
| Busy healthy service | `NORMAL` | `CPU_OVERLOAD_RISK` | Anomaly | 0.833 | No |
| Healthy service with one warning | `NORMAL` | `PROBE_FAILURE_RISK` | Anomaly | 0.313 | No |
| Rising memory pressure | `OOM_KILL_RISK` | `CPU_OVERLOAD_RISK` | Anomaly | 0.727 | No |
| Restart and backoff behaviour | `CRASH_LOOP_RISK` | `PROBE_FAILURE_RISK` | Anomaly | 0.617 | No |
| Probe failures and rising latency | `PROBE_FAILURE_RISK` | `CPU_OVERLOAD_RISK` | Anomaly | 0.467 | No |

Only one of six final class predictions matched the human expectation.

## What worked

1. **The full API path works.** Each valid raw request was accepted, converted
   into 30 engineered features, and passed through both trained model stages.

2. **The anomaly stage noticed all three intended fault cases.** This suggests
   the model can recognize that these windows differ from healthy behaviour,
   even when it cannot reliably name the fault.

3. **Feature extraction recognized the intended evidence.**

   - The memory case produced `oom_keyword_density = 0.5` and one killing
     event.
   - The restart case produced `backoff_keyword_density = 0.5` and two backoff
     event rows.
   - The probe case produced `probe_keyword_density = 0.75` and two unhealthy
     event rows.

4. **The quiet normal case was correctly rejected as an anomaly.** Its
   resource usage remained close to its baseline and it had no warning/error
   evidence.

## What did not work

1. **Fault-type classification did not generalize to these examples.** All
   three intended anomalies were detected by stage 1 but assigned the wrong
   class by stage 2.

2. **The anomaly stage produced two false alarms among the three normal
   examples.** A moderately busy but stable service was strongly classified as
   CPU risk. A single harmless warning also crossed the anomaly threshold.

3. **Some predictions were visibly uncertain.** The brief-warning example
   produced probabilities spread across probe failure (0.313), normal (0.270),
   and CPU overload (0.267). The probe example was also close between CPU
   overload (0.467) and probe failure (0.407). Returning only the winning label
   would hide this uncertainty.

4. **Strong fault-specific signals did not dominate the final class.** The
   memory, backoff, and probe keywords/events were extracted correctly, but
   other learned correlations still outweighed them. This points to a training
   data or stage-2 decision-boundary problem rather than an API parsing
   problem.

5. **The Kubernetes Event `count` value is currently ignored by feature
   engineering.** Two BackOff event rows with counts of three and five become
   `backoff_event_count = 2`, not eight. This may discard useful recurrence
   information.

## Likely explanation

The current model learned from synthetic windows generated for
`checkout-service` and `notification-worker`, while `image-processor` was the
held-out profile. These six examples introduce another shift: manually chosen
baselines, resource shapes, log wording, and combinations of signals.

The existing held-out evaluation proves that the model transfers reasonably
to the generator's held-out service profile. This challenge set suggests that
it has also learned generator-specific correlations and does not yet transfer
reliably to telemetry authored outside those patterns.

This is normal for an early synthetic-data POC, but it means the current
evaluation result must not be presented as proof of production reliability.

## Practical conclusion

The POC successfully demonstrates the complete technical pipeline:

```text
raw telemetry -> window features -> anomaly decision -> fault classification
```

It does not yet demonstrate reliable generalization to new telemetry patterns.
At this stage, the strongest defensible claim is:

> The system can process Kubernetes telemetry and detect known synthetic fault
> patterns, while manual challenge testing has identified generalization and
> false-alarm issues that require more diverse data and model validation.

## Recommended next validation work

1. Keep these six files unchanged as a small regression/challenge set.
2. Generate a larger, more varied labeled dataset with wider baseline ranges,
   log wording, workload shapes, and combinations of benign warnings.
3. Add multiple unseen service profiles and keep them entirely out of
   training.
4. Inspect stage-2 feature importance and per-class confusion to determine why
   CPU and probe predictions dominate.
5. Use the Kubernetes Event `count` field or explicitly remove it from the API
   if row counts are the intended meaning.
6. Add an uncertainty policy, such as returning `UNCERTAIN` or withholding the
   fault subtype when class probabilities are close.
7. Retrain, then rerun these same unchanged examples and a much larger labeled
   test set.
8. Evaluate consecutive-window or combined-probability alerting as described
   in [`TODO.md`](../../TODO.md).
