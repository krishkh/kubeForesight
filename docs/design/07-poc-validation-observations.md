# POC Validation Observations

> **Superseded numbers, historical record.** This validates the model as it
> stood right after the same-day build (held-out macro F1 0.838). The
> generator and feature set were subsequently changed to fix the issues this
> doc and the manual challenge set found — current numbers (held-out macro
> F1 0.789, CPU precision 0.147) are in
> `docs/design/09-generator-realism-remediation-results.md`. The
> methodology and the leakage/reproducibility findings below are still
> accurate; only the specific metric values are dated.

Independent validation of the claims reported after the same-day POC build
(labeling, windowing, features, two-stage modeling, FastAPI serving — see
`06-poc-implementation.md` for the architecture those claims describe).
This is not a re-review of the plan; it's a check of what actually runs,
done by re-executing the pipeline from scratch rather than reading the
committed reports at face value.

## Methodology

- Read `data_loading.py`, `labeling.py`, `features.py`, `modeling.py`,
  `evaluation.py`, `inference.py` in full — specifically checking for
  train/held-out leakage, identity-feature leakage, and preprocessing
  fit-on-wrong-data bugs.
- Reran the entire pipeline from scratch against the on-disk synthetic
  dataset: `build_features.py` → `train_poc.py --held-out-profile
  image-processor --seed 42`, and diffed the resulting `poc_summary.md`
  against the one already committed.
- Ran the full test suite (`pytest tests/`) using the project's `.venv`
  (sklearn/fastapi aren't on system Python — the first run attempt failed
  for that reason, not a code problem).
- Started the FastAPI app in-process (`TestClient`, used as a context
  manager so the `lifespan` startup actually runs) against the real trained
  model bundle and called `/health`, `/model-info`, `/predict` with a real
  held-out feature row, plus a malformed payload.
- Inspected `confusion_matrix_held_out.csv` directly to find the source of
  the weakest per-class number rather than accepting the aggregate metric.

## Confirmed accurate

- **89 tests pass** (76 generator tests + Codex's labeling/features/
  modeling/inference/API tests), using the project's `.venv`.
- **The reported numbers are genuinely reproducible, not cherry-picked.**
  Rerunning `build_features.py` + `train_poc.py` with the same seed against
  the same dataset produced a **byte-identical `poc_summary.md`** —
  macro F1 0.838 held-out, per-class recalls (OOM 0.959, CrashLoop 0.868,
  Probe 0.927, CPU 0.964), 57,180 labeled windows, 28,007 training windows,
  all matched exactly.
- **No leakage found.** `image-processor` (the held-out profile) is
  excluded from every `.fit()` call. `SimpleImputer`/`StandardScaler` live
  inside `sklearn.Pipeline` objects, so they're fit on training data only.
  `FEATURE_COLUMNS` contains no pod name, namespace, profile, or timestamp
  — nothing the model could use as an identity shortcut instead of a real
  signal.
- **The FastAPI service genuinely works**, verified live against the real
  trained model bundle, not just read from source:
  - `GET /health` → `200 {"status": "ok", "model_ready": true}`
  - `GET /model-info` → correct classes, feature order, training profiles,
    held-out profile, seed
  - `POST /predict` on a real held-out `CPU_OVERLOAD_RISK` window → `200`
    with coherent class probabilities
  - `POST /predict` with an unknown feature key → `422` with a clear
    "missing=[...], extra=[...]" message

## Gaps and issues found

### 1. The chat summary reported recall only; precision tells a different story

Per-category precision (not mentioned in the original summary):

| Class | Precision | Recall | F1 |
|---|---:|---:|---:|
| OOM_KILL_RISK | 0.805 | 0.959 | 0.875 |
| CRASH_LOOP_RISK | 1.000 | 0.868 | 0.929 |
| PROBE_FAILURE_RISK | 1.000 | 0.927 | 0.962 |
| **CPU_OVERLOAD_RISK** | **0.276** | 0.964 | **0.429** |

CPU_OVERLOAD_RISK's F1 (0.429) is by far the weakest of the four — high
recall alone made it sound like the strongest result, when precision shows
the opposite. This single number is what drags held-out macro F1 down from
~0.94 (in-distribution) to 0.838.

**Root cause, found in the confusion matrix, not guessed:**

```
                 predicted →
true ↓          NORMAL  OOM  CRASH  PROBE  CPU
NORMAL           16650   17     0      0   208
CPU_OVERLOAD_RISK    3    0     0      0    80
```

208 of 16,875 true-`NORMAL` held-out windows (1.2%) are misclassified as
`CPU_OVERLOAD_RISK` — that's the entire precision problem; every other
category's false-positive count from `NORMAL` is ≤17. This matches what
`04-classification-method.md` flagged in advance: CPU_OVERLOAD_RISK is the
one category with no Kubernetes Event support and the "softest" signal
(metrics + timeout-density only), and `image-processor`'s own normal
variance (it's a batch/render profile with a higher latency baseline,
400ms vs. 150ms/80ms for the other two) apparently crosses the model's
learned CPU-risk threshold often enough to misfire. Not a bug — a real,
specific, explainable weakness that should be named in the synopsis, not
smoothed over by leading with recall.

### 2. The Logistic Regression baseline was not mentioned, and it's a notable result

| Split | Model | Macro F1 |
|---|---|---:|
| held_out | two_stage | 0.838 |
| held_out | logistic_regression | **0.584** |
| held_out | keyword_baseline | 0.677 |

The "smarter" linear baseline generalizes *worse* than the naive
keyword-only classifier on the held-out profile. That's a legitimate,
interesting negative result — not every model benefits equally from the
same relative/generalizable features — and it's exactly the kind of honest
finding `04-classification-method.md`'s success criteria asked to be
reported, not dropped from the summary.

### 3. Test coverage gap: no automated test for a successful `/predict`

`tests/test_api.py` has two tests, both for the *missing-model* path
(503/degraded). There is no automated test that `/predict` returns a
correct response against a real loaded model — that path was only verified
manually during this validation, not by the test suite. Recommend adding
one before relying on "89 tests passing" as evidence the API itself works
end-to-end.

## Recommendation

Before this goes into the synopsis:

1. Rewrite `poc_summary.md`'s framing (or the verbal summary given
   alongside it) to lead with **held-out macro F1 (0.838) and the
   per-class precision/recall table**, not a recall-only highlight reel.
   Name the CPU_OVERLOAD_RISK precision problem explicitly — it's the
   single most important limitation of this POC.
2. Report the Logistic Regression result honestly — it underperforming the
   keyword baseline is worth a sentence in the synopsis's limitations
   section, not silence.
3. Add a `test_api.py` case that predicts against a real (small, fixture)
   model bundle and asserts a 200 with a valid class in the response, so
   "tests passing" actually covers the successful path.

None of this invalidates the POC — the engineering (leakage controls,
reproducibility, the API itself) is genuinely solid. The issue is entirely
in what got surfaced versus what got left out of the summary.
