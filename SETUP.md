# Setup and Running the POC

This guide sets up the Python environment, builds the feature dataset, trains
the fault-prediction models, displays the evaluation results, and starts the
FastAPI service with Uvicorn.

Run all commands from the repository root.

## 1. Create the virtual environment

### Recommended: let `uv` manage it

From Windows Git Bash, PowerShell, Linux, or macOS:

```bash
uv sync --extra dev
```

This creates `.venv` when needed, installs the project and development
dependencies, and synchronizes them with `uv.lock`. You do not need to activate
the environment before using commands that begin with `uv run`.

### Alternative: create it manually

#### Windows Git Bash

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

#### Linux or macOS Bash

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

When the environment is active, the shell prompt normally starts with
`(.venv)`.

Verify the installation:

```bash
python -c "import fastapi, pandas, sklearn, uvicorn; print('POC environment ready')"
python -m pip check
```

For later sessions, do not recreate or reinstall the environment. Activate the
existing environment with the appropriate `source` command above.

## 2. Run the tests

```bash
python -m pytest -q
```

The current expected result is 112 passing tests.

## 3. Generate the synthetic dataset

The generated files are intentionally ignored by Git. If
`public/dataset/synthetic/` already contains the four CSV files, this step can
be skipped.

```bash
python src/scripts/generate_synthetic_logs.py \
  --out-dir public/dataset/synthetic \
  --sim-hours 48 \
  --episodes-per-pod 4 \
  --seed 42
```

Expected files:

```text
public/dataset/synthetic/app_logs.csv
public/dataset/synthetic/metrics.csv
public/dataset/synthetic/k8s_events.csv
public/dataset/synthetic/ground_truth_episodes.csv
```

## 4. Build feature windows

```bash
python src/scripts/build_features.py \
  --data-dir public/dataset/synthetic \
  --output artifacts/window_features.csv
```

This creates 60-second per-pod windows with a 30-second stride and combines
application logs, metrics, and Kubernetes Events into model features.

## 5. Train and evaluate the models

```bash
python src/scripts/train_poc.py \
  --features artifacts/window_features.csv \
  --artifacts-dir artifacts \
  --held-out-profile image-processor \
  --seed 42
```

`checkout-service` and `notification-worker` are used for training.
`image-processor` remains completely held out for cross-profile evaluation.

View the main results:

```bash
cat artifacts/reports/poc_summary.md
```

Additional outputs:

```text
artifacts/reports/per_class_metrics.csv
artifacts/reports/episode_lead_times.csv
artifacts/reports/confusion_matrix_held_out.png
artifacts/reports/confusion_matrix_in_distribution.png
artifacts/reports/metrics.json
```

## 6. Start FastAPI with Uvicorn

The shortest development command when using `uv` is:

```bash
uv run dev
```

This project defines `dev` as a console entry point in `pyproject.toml`,
similar in purpose to `npm run dev`. `uv run` ensures the project environment
is synchronized before starting the server.

The equivalent direct Uvicorn command is:

```bash
uvicorn api.main:app --app-dir src --host 127.0.0.1 --port 8000 --reload
```

Keep this terminal open. Visit:

- Swagger UI: <http://127.0.0.1:8000/docs>
- Health check: <http://127.0.0.1:8000/health>
- Model information: <http://127.0.0.1:8000/model-info>

Stop the server with `Ctrl+C`.

## 7. Send a real prediction

Keep Uvicorn running and open a second Bash terminal. Activate `.venv`, then
run:

```bash
python - <<'PY'
import json

import httpx
import pandas as pd

from modules.constants import FEATURE_COLUMNS

frame = pd.read_csv("artifacts/window_features.csv", low_memory=False)
row = frame.loc[frame["label"] == "CPU_OVERLOAD_RISK"].iloc[-1]
payload = {
    "features": {
        feature: float(row[feature])
        for feature in FEATURE_COLUMNS
    }
}

response = httpx.post(
    "http://127.0.0.1:8000/predict",
    json=payload,
    timeout=10,
)
response.raise_for_status()

print("Actual class:", row["label"])
print(json.dumps(response.json(), indent=2))
PY
```

The response contains:

- final predicted class,
- Stage 1 anomaly decision and score,
- Stage 2 confidence,
- the margin between the two most likely fault classes,
- an explicit Stage 2 uncertainty flag,
- probabilities for all five classes.

## 8. Predict directly from raw telemetry

`POST /predict/raw-window` accepts one complete 60-second telemetry window.
It performs the same feature engineering used during training and then sends
the resulting features through the saved model.

The request contains:

- `window_start` and `window_end`, exactly 60 seconds apart,
- the pod's normal memory, CPU, and latency baseline,
- at least two metric samples,
- zero or more application log samples,
- zero or more Kubernetes Event samples,
- an optional known `actual_class`.

All timestamps must include a timezone and fall inside
`[window_start, window_end)`.

A ready-to-run CPU-overload example is stored at:

```text
examples/raw_window_cpu.json
```

With Uvicorn running, send it using:

```bash
curl -X POST \
  "http://127.0.0.1:8000/predict/raw-window" \
  -H "Content-Type: application/json" \
  --data-binary @examples/raw_window_cpu.json
```

The response includes the generated `engineered_features`, the anomaly
decision, final fault category, probabilities, and:

```json
{
  "actual_class": "CPU_OVERLOAD_RISK",
  "matches_actual": true
}
```

Remove `actual_class` when the real answer is not known. This field only
compares the answer; it does not retrain or update the model.

## 9. Analyze and test rolling x-window confirmation

Generate comparison reports for two, three, and four-window confirmation:

```bash
python src/scripts/analyze_x_windows.py \
  --predictions artifacts/reports/predictions.csv \
  --x 2 3 4 \
  --stride-seconds 30 \
  --output-dir artifacts/reports/x_window
```

Read the summary:

```bash
cat artifacts/reports/x_window/x_window_summary.md
```

To send five minutes of raw telemetry through the same protocol:

```bash
curl -s -X POST \
  "http://127.0.0.1:8000/predict/raw-series" \
  -H "Content-Type: application/json" \
  --data-binary @examples/raw_series/cpu_overload_five_minutes.json \
  | python -m json.tool
```

Five minutes creates nine overlapping 60-second windows because the stride is
30 seconds. With `confirmation_windows: 3`, the response contains two warm-up
windows and seven rolling decisions.

Other examples cover stable normal traffic, mixed/no-consensus signals, and
insufficient telemetry. See `examples/raw_series/README.md`.

## 10. Reproduce the frozen blind-profile evaluation

This evaluates the already-trained model against `search-indexer`, a profile
that was frozen before its results were inspected. It does not retrain the
model.

```bash
python src/scripts/generate_synthetic_logs.py \
  --out-dir public/dataset/blind_search_indexer \
  --sim-hours 48 \
  --episodes-per-pod 4 \
  --seed 20260726 \
  --profile-set blind-search-indexer

python src/scripts/build_features.py \
  --data-dir public/dataset/blind_search_indexer \
  --output artifacts/blind_profile/window_features.csv \
  --window-seconds 60 \
  --stride-seconds 30 \
  --normal-buffer-seconds 120

python src/scripts/evaluate_blind_profile.py \
  --features artifacts/blind_profile/window_features.csv \
  --model-dir artifacts/models \
  --output-dir artifacts/reports/blind_search_indexer \
  --x 2 3 4

cat artifacts/reports/blind_search_indexer/blind_summary.md
```

The authoritative interpretation is in
`docs/design/12-blind-search-indexer-results.md`. Re-running with the same
seed demonstrates reproducibility; changing the profile or choosing x from
these results would no longer be a blind evaluation.

## 11. Quick start for an existing checkout

If `.venv`, the synthetic CSVs, and the trained artifacts already exist:

### Windows Git Bash

```bash
source .venv/Scripts/activate
uv run dev
```

### Linux or macOS

```bash
source .venv/bin/activate
uv run dev
```

Then open <http://127.0.0.1:8000/docs>.

## Troubleshooting

### `python` is not found

On Linux/macOS, use `python3` when creating the environment. After activation,
use `python` normally.

### `No module named api` or `No module named modules`

Confirm the environment is active and reinstall the project:

```bash
python -m pip install -e ".[dev]"
```

Start Uvicorn with `--app-dir src`.

### API health reports `model_ready: false`

Train the model first:

```bash
python src/scripts/build_features.py
python src/scripts/train_poc.py --held-out-profile image-processor
```

Then restart Uvicorn.

### Port 8000 is already in use

Choose another port:

```bash
uvicorn api.main:app --app-dir src --port 8001 --reload
```

Open `http://127.0.0.1:8001/docs`.
