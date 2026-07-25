# Raw-window test cases

These six requests are deliberately different from the existing CPU example.
They provide three expected-normal windows and three expected-anomalous
windows. `actual_class` tells the endpoint to return `matches_actual`; it does
not reveal the answer to the model or retrain it.

The expected labels are human hypotheses based on the telemetry. These cases
have not been adjusted to force agreement with the current model, because a
disagreement is valuable evidence about its ability to generalize.

Start the API:

```bash
uv run dev
```

From another Git Bash terminal, choose any file:

```bash
curl -s -X POST \
  "http://127.0.0.1:8000/predict/raw-window" \
  -H "Content-Type: application/json" \
  --data-binary @examples/raw_windows/normal_quiet.json
```

Replace the filename with one of:

```text
normal_quiet.json
normal_busy.json
normal_brief_warning.json
anomaly_memory_pressure.json
anomaly_restart_backoff.json
anomaly_probe_latency.json
```

For readable JSON in Git Bash, append:

```bash
| python -m json.tool
```

## Results from the current saved POC model

These results were recorded on 2026-07-26 and can change after retraining:

| File | Human-expected class | Model prediction | Match |
|---|---|---|---|
| `normal_quiet.json` | `NORMAL` | `NORMAL` | Yes |
| `normal_busy.json` | `NORMAL` | `NORMAL` | Yes |
| `normal_brief_warning.json` | `NORMAL` | `NORMAL` | Yes |
| `anomaly_memory_pressure.json` | `OOM_KILL_RISK` | `OOM_KILL_RISK` | Yes |
| `anomaly_restart_backoff.json` | `CRASH_LOOP_RISK` | `CRASH_LOOP_RISK` | Yes* |
| `anomaly_probe_latency.json` | `PROBE_FAILURE_RISK` | `PROBE_FAILURE_RISK` | Yes |

`anomaly_restart_backoff.json` is marked with an asterisk because its two
highest class probabilities were tied. The endpoint correctly returns
`stage2_is_uncertain: true`; the matching label must not be described as a
confident diagnosis.

This 6-of-6 result is not an accuracy measurement because six manually written
cases are far too few and are not a statistically representative test set.
Keep these files unchanged as a small regression set while continuing to
improve the data generator, feature definitions, training procedure, and
model.

The original failure analysis is documented in
[`docs/design/08-manual-raw-window-validation-observations.md`](../../docs/design/08-manual-raw-window-validation-observations.md).
The remediation and before/after results are documented in
[`docs/design/09-generator-realism-remediation-results.md`](../../docs/design/09-generator-realism-remediation-results.md).
