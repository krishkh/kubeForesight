# POC Implementation Architecture

## Runtime boundaries

```text
synthetic CSV streams
        |
        v
modules.data_loading
        |
        v
modules.labeling + modules.features
        |
        v
artifacts/window_features.csv
        |
        v
modules.modeling + modules.evaluation
        |
        +--> artifacts/models/model_bundle.joblib
        +--> artifacts/reports/*
                     |
                     v
              FastAPI + Uvicorn
```

Reusable logic lives under `src/modules`. Files under `src/scripts` only parse
arguments and orchestrate modules. `src/api` loads the saved model bundle and
does not retrain or rebuild features.

## Leakage controls

- `image-processor` is excluded from all model fitting and preprocessing.
- Training profiles use an earlier-time training split and later-time
  in-distribution test.
- Terminal event windows are excluded; precursor labels have positive lead
  time.
- Pod baselines use the first 30 minutes of metric samples, well before the
  first scheduled incident, to normalize cross-profile memory, CPU, and
  latency behavior.
- Raw pod, namespace, profile, and timestamp fields are not model features.
- Scikit-learn preprocessing is stored inside fitted `Pipeline` objects.

This follows scikit-learn's guidance to split before fitting preprocessing and
use pipelines to prevent inconsistent transformations:
https://scikit-learn.org/stable/common_pitfalls.html

## Model contract

Stage 1 is an Isolation Forest fitted only on normal windows from the training
profiles. Stage 2 is a class-balanced Random Forest trained on risk windows and
a deterministic normal sample. The final output is `NORMAL` when Stage 1 does
not flag the window; otherwise Stage 2 supplies one of the five classes.

The model bundle records the exact feature order. API requests must provide
that exact feature set, and the server reorders values using the saved schema.

FastAPI loads the bundle once through application lifespan, following the
official model-loading pattern:
https://fastapi.tiangolo.com/advanced/events/

## Commands

```powershell
.\.venv\Scripts\Activate.ps1
python src/scripts/build_features.py
python src/scripts/train_poc.py --held-out-profile image-processor
uvicorn api.main:app --app-dir src --reload
```

Swagger is available at `http://127.0.0.1:8000/docs`.
