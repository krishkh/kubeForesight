# Blind Search-Indexer Profile Preregistration

This document freezes the next cross-profile evaluation before its dataset is
generated or its predictions are inspected.

## Purpose

Evaluate the existing saved model and x-window protocol on a service profile
that did not influence model training, generator-remediation decisions,
uncertainty thresholds, or x selection.

The model will not be retrained. The profile and evaluation settings will not
be changed after results are observed.

## Frozen profile

| Setting | Value |
|---|---|
| Name | `search-indexer` |
| Replicas | 4 |
| Namespaces | `prod`, `canary` |
| Memory baseline | 900 MiB |
| Memory limit | 3072 MiB |
| CPU baseline | 600 millicores |
| CPU limit | 2000 millicores |
| Latency baseline | 220 ms |
| Probe interval | 12 seconds |
| Healthy CPU peak multiplier | 1.50 |
| Healthy memory peak multiplier | 1.22 |
| Healthy latency peak multiplier | 1.55 |
| Healthy load period | 4200 seconds |
| Vocabulary | New search/index/shard-specific templates |

The CPU baseline is 30% of its limit, compared with approximately 20% for the
two training profiles. This intentionally tests the known healthy-busy versus
CPU-overload generalization boundary without changing the shared fault
generation algorithm.

## Frozen generation and evaluation

- Simulation: 48 hours.
- Episodes per pod: 4.
- Independent episodes: 16 total, 4 per fault category.
- Seed: `20260726`.
- Feature windows: 60 seconds with a 30-second stride.
- Model: current `artifacts/models/model_bundle.joblib`.
- No fitting or threshold changes.
- Per-window evaluation plus x=2, x=3, and x=4.
- Existing uncertainty-abstention and strict-majority rules unchanged.

## Interpretation rules

- This is more independent than reusing `image-processor`, but it still uses
  the same simulator implementation and is not equivalent to real cluster
  telemetry.
- Window counts are not independent sample counts; episode counts are the
  meaningful unit.
- Results will be recorded even if they are poor.
- No profile, model, feature, threshold, or protocol change will be made in
  response to this evaluation within the same test round.
