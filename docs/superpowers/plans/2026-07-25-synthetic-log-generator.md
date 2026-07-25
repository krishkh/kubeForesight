# Synthetic Log Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `src/scripts/generate_synthetic_logs.py`, which simulates at
least three distinct Kubernetes service profiles and produces four correlated,
deterministic CSV artifacts:

- `app_logs.csv`
- `k8s_events.csv`
- `metrics.csv`
- `ground_truth_episodes.csv`

The generated data must contain measurable precursor behavior before incidents,
not merely incident keywords or random WARN/ERROR noise. It must also support
the cross-profile generalization experiment described in `docs/design/`.

**Architecture:** Schedule non-overlapping fault episodes per pod, then
generate application logs, Kubernetes Events, and metrics on independent
timelines. Inject terminal anchors at their exact scheduled timestamps and
merge/sort each stream afterward. Pure functions handle scheduling, phase
classification, metric ramps, restart backoff, message rendering, and row
construction.

**Tech stack:** Python 3.12 standard library only (`argparse`, `csv`,
`datetime`, `hashlib`, `os`, `random`, `sys`). Tests use the already-installed
pytest 9.x.

---

## Global Constraints

- No new pip dependencies.
- Exact output classes:
  - `NORMAL`
  - `OOM_KILL_RISK`
  - `CRASH_LOOP_RISK`
  - `PROBE_FAILURE_RISK`
  - `CPU_OVERLOAD_RISK`
- `CPU_OVERLOAD_RISK` must never fabricate a Kubernetes Warning event.
- OOM's `Killing` event is an explicit approximation, as documented in
  `docs/design/01-anomalies.md`.
- Every row in every artifact carries `profile`.
- Terminal OOM, crash-loop, and probe app-log phrases remain compatible with
  `src/scripts/check_lead_time.py`.
- Business-log wording must differ across profiles; otherwise the held-out
  profile experiment does not test vocabulary generalization.
- Raw resource values are profile-specific. Downstream training must use
  relative values and trends.
- The same seed and arguments must produce byte-equivalent CSV content.
- Generated CSVs are reproducible build artifacts. Do not commit them to Git.

## Output Schemas

Field names and order are fixed:

```text
app_logs.csv:
timestamp,pod_name,namespace,log_level,message,profile

k8s_events.csv:
timestamp,namespace,involved_pod,type,reason,message,count,profile

metrics.csv:
timestamp,pod_name,namespace,cpu_millicores,cpu_limit_millicores,
memory_bytes,memory_limit_bytes,latency_ms,profile

ground_truth_episodes.csv:
pod_name,namespace,profile,category,precursor_start,precursor_end,event_time
```

`latency_ms` is intentionally included in `metrics.csv`. Probe and
CPU-starvation latency are described as metric signals in the anomaly design;
computing latency and then discarding it would make the streams inconsistent.

---

## Task 1: Test Configuration, Constants, and Service Profiles

**Files:**

- Create: `pytest.ini`
- Create: `src/scripts/generate_synthetic_logs.py`
- Create: `tests/test_generate_synthetic_logs.py`

**Interfaces:**

- `CATEGORIES: list[str]`
- `PROFILES: list[dict]`

Each profile contains:

```text
name
namespaces
replica_count
memory_baseline_bytes
memory_limit_bytes
cpu_baseline_millicores
cpu_limit_millicores
latency_baseline_ms
probe_interval_s
message_variant
```

- [ ] Add `pytest.ini` with `pythonpath = src/scripts` and
  `testpaths = tests`.
- [ ] Write tests for the exact category order and at least three unique
  profiles.
- [ ] Test that baselines are positive and below their corresponding limits.
- [ ] Test that at least three distinct memory/CPU limit pairs exist.
- [ ] Test that profile message variants and business vocabulary are distinct,
  not merely profile names with identical templates.
- [ ] Implement constants and three initial profiles.
- [ ] Run `python -m pytest tests/test_generate_synthetic_logs.py -v`.
- [ ] Commit source and tests only.

---

## Task 2: Validated Episode Scheduling

**Interfaces:**

```python
schedule_episodes(
    num_episodes,
    categories,
    sim_duration_s,
    rng,
    precursor_min_s=300.0,
    precursor_max_s=900.0,
    recovery_s=120.0,
    category_offset=0,
) -> list[dict]
```

Each episode contains `category`, `precursor_start_s`, `event_time_s`, and
`recovery_end_s`.

- [ ] Test cyclic category assignment and `category_offset`.
- [ ] Test that episodes are ordered, non-overlapping, and strictly within the
  simulation.
- [ ] Test precursor duration bounds.
- [ ] Return an empty list for zero episodes.
- [ ] Reject negative episode counts, empty categories, non-positive
  simulation durations, invalid precursor ranges, negative recovery, and
  configurations too short to fit the requested episodes.
- [ ] Raise actionable `ValueError` messages instead of silently creating
  negative or overlapping windows.
- [ ] Implement scheduling without rejection loops so a fixed seed remains
  reproducible.
- [ ] Run focused and full tests.

---

## Task 3: Phase Classification and Exact Incident Timing

**Interfaces:**

```python
phase_at_time(now_s, episodes) -> tuple[str, dict | None]
precursor_progress(now_s, episode) -> float
```

Phases are `normal`, `precursor`, `event`, and `recovery`.

- [ ] Test classification before, inside, and after every boundary.
- [ ] Define `event` as the exact scheduled instant, not an arbitrary range.
- [ ] Test precursor progress interpolation and clipping to `[0.0, 1.0]`.
- [ ] Use `phase_at_time` independently for app and metric timelines.
- [ ] Do not depend on a jittered tick crossing `event_time`; Task 7 injects
  terminal rows explicitly at the exact timestamp.

---

## Task 4: Resource Ramps, Recovery, and Restart Backoff

**Interfaces:**

```python
interpolate_ramp(baseline, target, progress, rng, noise_frac=0.03) -> float
compute_metrics(phase, category, episode, now_s, profile, rng) -> dict
schedule_restart_attempts(episode, initial_backoff_s=10.0,
                          max_backoff_s=300.0) -> list[float]
restart_count_at(now_s, restart_attempts) -> int
```

`compute_metrics` returns `memory_bytes`, `cpu_millicores`, and `latency_ms`.

- [ ] Test interpolation endpoints, midpoint, clipping, and deterministic
  zero-noise behavior.
- [ ] Test normal values around profile baselines.
- [ ] Test OOM memory ramp relative to the profile's own memory limit.
- [ ] Test CPU overload CPU and latency ramps relative to profile values.
- [ ] Test probe-failure latency ramps.
- [ ] Test that crash-loop behavior does not invent a resource ramp.
- [ ] Test recovery returning toward baseline.
- [ ] Clamp noise to physically valid non-negative values.
- [ ] Implement crash restart attempts at 10, 20, 40, 80, 160 seconds and
  then 300-second capped intervals until the terminal event.
- [ ] Test restart counts at every attempt boundary.
- [ ] Do not set crash-loop restart count from precursor duration using a
  fixed divisor; derive it from actual scheduled attempts.

---

## Task 5: Profile-Aware Message Rendering

**Interfaces:**

```python
render_normal_message(profile, rng) -> tuple[str, str]
build_format_args(metrics, profile, restart_count, rng) -> dict
render_precursor_message(profile, category, progress, format_args, rng) -> str
render_event_message(category, format_args) -> str
log_level_for_phase(phase, progress, rng) -> str
```

- [ ] Store distinct normal and precursor wording variants in each profile.
- [ ] Keep fixed terminal anchors:
  - OOM: contains `OOMKilled` and `out-of-memory`.
  - Crash loop: contains `CrashLoopBackOff`.
  - Probe failure: contains `Liveness probe failed` or
    `Readiness probe failed`.
- [ ] Ensure all placeholders are filled.
- [ ] Make benign normal WARN messages rare (approximately 1%), not one
  uniformly selected entry out of five.
- [ ] Tie precursor severity to progress:
  - early precursor: primarily INFO,
  - middle precursor: increasing WARN,
  - late precursor: increasing ERROR.
- [ ] For CPU overload, increase timeout-message probability with progress
  instead of emitting a timeout on every precursor tick.
- [ ] Test that WARN/ERROR rates increase monotonically across precursor
  progress quartiles.
- [ ] Test that normal WARN/ERROR rate remains below the configured ceiling.
- [ ] Test that profiles render visibly different business-log vocabulary.

---

## Task 6: Application and Kubernetes Event Row Builders

**Interfaces:**

```python
build_app_log_row(...) -> dict
build_k8s_event_row(...) -> dict | None
```

- [ ] Test exact field sets and ISO-8601 UTC timestamps.
- [ ] Support both Normal and Warning Kubernetes Events.
- [ ] Emit `Normal/Started` at pod start and after applicable recovery.
- [ ] Emit repeated `Warning/BackOff` events at crash-loop restart attempts.
- [ ] Emit repeated `Warning/Unhealthy` events during the late probe
  precursor according to the profile's probe cadence.
- [ ] Emit approximated `Warning/Killing` only at the OOM terminal event.
- [ ] Return `None` for CPU-overload Warning events.
- [ ] Preserve `profile` on all rows.
- [ ] Test reason, type, count, message, involved pod, and profile.

The presence of precursor `BackOff` and `Unhealthy` events is necessary:
event-containing terminal windows are excluded from training, so emitting all
Warning events only at `event_time` would make the documented event-reason
features useless for prediction.

---

## Task 7: Independent Per-Pod Simulation

**Interface:**

```python
simulate_pod(
    pod_name,
    namespace,
    profile,
    sim_duration_s,
    num_episodes,
    seed,
    category_offset=0,
    tick_min_s=5.0,
    tick_max_s=15.0,
    metric_interval_s=15.0,
    sim_start=None,
) -> tuple[list[dict], list[dict], list[dict], list[dict]]
```

The returned tuple is app logs, metrics, Kubernetes Events, and ground truth.

- [ ] Derive independent deterministic RNGs from the pod seed for episode
  scheduling, application logs, and metric noise.
- [ ] Generate application logs on jittered 5–15-second ticks.
- [ ] Generate metrics on exact timestamps `0, 15, 30, ...`; do not schedule
  them using `next_metric = current_app_tick + interval`.
- [ ] Generate Kubernetes Events directly from episode/restart/probe
  schedules.
- [ ] Inject exactly one terminal app anchor per episode at the exact
  `event_time`.
- [ ] Avoid a duplicate periodic app row at the same pod/timestamp as an
  injected terminal anchor.
- [ ] Build ground truth from the same episode schedule.
- [ ] Sort every returned stream by timestamp.
- [ ] Test exact equality between ground-truth event times and terminal app
  anchors.
- [ ] For categories with a terminal Kubernetes Event, test exact timestamp
  equality with ground truth.
- [ ] Test exact 15-second metric cadence.
- [ ] Test that every non-CPU episode has the expected event reasons while
  CPU produces no Warning reason.
- [ ] Test real precursor buildup for all categories, including CPU timeout
  rate rather than only WARN/ERROR existence.

---

## Task 8: Multi-Pod Orchestration, CSV Output, and CLI

**Interfaces:**

```python
build_pods(profiles) -> list[tuple[str, str, dict]]
write_csv(path, rows, fieldnames) -> None
run_generation(sim_hours, episodes_per_pod, seed) -> dict
parse_args(argv=None) -> argparse.Namespace
main() -> None
```

- [ ] Build deterministic pod names and rotate namespaces.
- [ ] Offset category order across pods while retaining complete dataset
  category coverage.
- [ ] Sort combined ground truth as well as all other streams.
- [ ] Write all four CSVs using the exact schemas above.
- [ ] Validate CLI values before generation:
  - `sim-hours > 0`
  - `episodes-per-pod >= 0`
  - valid intervals
  - sufficient duration for the requested schedule.
- [ ] Test nested output-directory creation and header-only output where a
  stream legitimately has no rows.
- [ ] Test that the same arguments and seed produce identical results.
- [ ] Test that changing the seed changes timings/noise but not schemas,
  profile coverage, or required category coverage.
- [ ] Test CLI creation of all four artifacts.
- [ ] Add a single `if __name__ == "__main__": main()` block at the bottom.

---

## Task 9: Documentation and Generated-Artifact Policy

**Files:**

- Modify: `docs/design/02-data-streams.md`
- Modify: `docs/design/05-io-requirements.md`
- Modify: `README.md`
- Modify: `.gitignore`

- [ ] Add `latency_ms` to the documented metrics schema.
- [ ] Clarify that crash-loop and probe Warning events may occur during
  precursor windows.
- [ ] Preserve the documented absence of CPU Warning events.
- [ ] Add the deterministic generation command to the README.
- [ ] Add `public/dataset/synthetic/` to `.gitignore`.
- [ ] Do not add a placeholder Drive URL. Add an external artifact link only
  after a real shared location exists.
- [ ] Keep the original 1,000-row CSV tracked as historical/plumbing input.

---

## Task 10: End-to-End Generator Validation

The existing `check_lead_time.py` remains useful as a compatibility diagnostic,
but it is not sufficient by itself: it marks an anchor as having buildup when
there is any prior WARN/ERROR, including an unrelated benign warning.

- [ ] Run the complete test suite.
- [ ] Generate locally:

```powershell
python src/scripts/generate_synthetic_logs.py `
  --out-dir public/dataset/synthetic `
  --sim-hours 48 `
  --episodes-per-pod 4 `
  --seed 42
```

- [ ] Verify all four schemas, row counts, timestamp ordering, profile
  coverage, and category coverage.
- [ ] Verify no episode overlap and no output timestamp outside the
  simulation.
- [ ] Verify terminal anchors and terminal events against ground truth with
  exact timestamp equality.
- [ ] Run `check_lead_time.py` for backward-compatible keyword diagnostics.
- [ ] Add a stronger statistical validation that compares matched normal and
  precursor windows:
  - WARN/ERROR rate by precursor-progress quartile,
  - timeout-message rate for CPU overload,
  - memory/CPU/latency slope by category,
  - normal-window false-positive buildup rate,
  - precursor-window buildup rate.
- [ ] Require precursor signal to be materially stronger than matched normal
  behavior; do not accept merely finding at least one WARN/ERROR.
- [ ] Print deterministic file hashes so team members can verify externally
  shared copies.
- [ ] Confirm `git status --short` does not list generated synthetic CSVs.
- [ ] Do not commit the generated dataset.

## Final Acceptance Criteria

- All tests pass on Python 3.12 with no added dependency.
- Every output schema exactly matches this plan and the updated design docs.
- Same-seed output is deterministic.
- All episodes are valid and non-overlapping.
- Metric timestamps use an independent exact cadence.
- Terminal app/event timestamps exactly match ground truth.
- All profiles and fault categories are represented.
- Business-log vocabulary differs across profiles.
- Precursor severity and metric trends are measurably stronger than normal
  behavior.
- Crash-loop restart timing follows exponential backoff.
- Probe and crash precursor windows contain realistic Warning event signals.
- CPU overload never produces a fabricated Kubernetes Warning event.
- Generated datasets remain outside Git and can be shared through an external
  artifact link later.
