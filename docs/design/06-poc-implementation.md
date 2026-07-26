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
- **Stage 2 trains on a narrower `STAGE2_FEATURE_COLUMNS` set**, not the
  full `FEATURE_COLUMNS` Stage 1 uses — it excludes `failure_keyword_density`,
  `timeout_density`, `normal_event_count`, and `killing_event_count`.
  `killing_event_count` specifically only ever fires at the terminal OOM
  instant, which labeling already excludes from training windows, so
  letting Stage 2 use it would only be possible via a labeling leak. See
  `docs/design/09-generator-realism-remediation-results.md` for why this
  was added (manual challenge testing showed the two generic features
  acting as classification shortcuts, not real per-fault evidence).

This follows scikit-learn's guidance to split before fitting preprocessing and
use pipelines to prevent inconsistent transformations:
https://scikit-learn.org/stable/common_pitfalls.html

## Model contract

Stage 1 is an Isolation Forest fitted only on normal windows from the training
profiles, using the full `FEATURE_COLUMNS` set. Stage 2 is a class-balanced
Random Forest (plus a Logistic Regression baseline) trained on risk windows
and a deterministic normal sample, using the narrower `STAGE2_FEATURE_COLUMNS`
set. The final output is `NORMAL` when Stage 1 does not flag the window;
otherwise Stage 2 supplies one of the five classes.

Every prediction also reports `stage2_probability_margin` (top-1 minus top-2
class probability) and `stage2_is_uncertain` (true when confidence < 0.55 or
margin < 0.10), so a genuinely ambiguous call — e.g. a near-exact tie between
two fault types — is flagged rather than silently returned as a confident
answer.

The model bundle records the exact feature order. API requests must provide
that exact feature set, and the server reorders values using the saved schema.

FastAPI loads the bundle once through application lifespan, following the
official model-loading pattern:
https://fastapi.tiangolo.com/advanced/events/

In addition to `/predict` (pre-computed feature dict) and `/predict/batch`,
`/predict/raw-window` accepts one raw 60-second telemetry window (metrics,
logs, events, and a caller-supplied pod baseline) and runs the same feature
engineering used at training time (`modules.features.compute_window_features`)
before predicting — see `SETUP.md` §8 and `examples/raw_window_cpu.json`.

## Commands

```powershell
.\.venv\Scripts\Activate.ps1
python src/scripts/build_features.py
python src/scripts/train_poc.py --held-out-profile image-processor
uvicorn api.main:app --app-dir src --reload
```

Or, with `uv`: `uv run dev` (defined as a console-script entry point in
`pyproject.toml`).

Swagger is available at `http://127.0.0.1:8000/docs`.
