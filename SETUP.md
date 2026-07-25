# Setup and Running the POC

This guide sets up the Python environment, builds the feature dataset, trains
the fault-prediction models, displays the evaluation results, and starts the
FastAPI service with Uvicorn.

Run all commands from the repository root.

## 1. Create the virtual environment

### Windows Git Bash

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

### Linux or macOS Bash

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

The current expected result is 90 passing tests.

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
- probabilities for all five classes.

## 8. Quick start for an existing checkout

If `.venv`, the synthetic CSVs, and the trained artifacts already exist:

### Windows Git Bash

```bash
source .venv/Scripts/activate
uvicorn api.main:app --app-dir src --reload
```

### Linux or macOS

```bash
source .venv/bin/activate
uvicorn api.main:app --app-dir src --reload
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
