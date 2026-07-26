# Raw-series x-window examples

Start the API:

```bash
uv run dev
```

From another Git Bash terminal, submit an example:

```bash
curl -s -X POST \
  "http://127.0.0.1:8000/predict/raw-series" \
  -H "Content-Type: application/json" \
  --data-binary @examples/raw_series/cpu_overload_five_minutes.json \
  | python -m json.tool
```

Available examples:

- `normal_five_minutes.json`: stable healthy telemetry.
- `cpu_overload_five_minutes.json`: sustained CPU and latency growth.
- `mixed_no_consensus_five_minutes.json`: conflicting resource signals.
- `insufficient_data_five_minutes.json`: a deliberate telemetry gap.

Each five-minute request creates nine overlapping 60-second windows because
the stride is 30 seconds. With `confirmation_windows: 3`, the response contains
two warm-up windows and seven rolling decisions.

The mixed example is intended to exercise disagreement, but its exact classes
can change whenever the model is retrained. Inspect each decision's `status`
instead of treating the filename as permanent ground truth.
