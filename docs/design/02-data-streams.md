# Data Streams

Three separate streams, generated together but kept as distinct artifacts —
mirrors what a real cluster actually produces (app logs, Kubernetes Events,
and metrics are three genuinely different APIs/backends in a real cluster;
collapsing them into one file would misrepresent the real architecture in
README.md's diagram).

## Service profiles (the generalization mechanism)

The generator simulates **3+ distinct fake services**, not one app. Each
profile has its own config:

```
profile = {
  name_prefix:        e.g. "checkout-service", "image-processor", "notification-worker"
  namespace_pool:     e.g. ["prod", "staging"]
  replica_count:      how many pod instances of this profile exist
  memory_limit_bytes
  cpu_limit_millicores
  latency_baseline_ms
  restart_backoff_curve
  business_log_phrasing_variant   # distinct wording style per profile
}
```

**Train/test split:** train on 2 profiles, hold out the 3rd entirely (never
seen in training or tuning) — this is the generalization test. See
`03-training-method.md`.

K8s-level event `reason` vocabulary (`BackOff`, `Unhealthy`, `Killing`) is
**identical across all profiles** — it comes from kubelet, not app code, so
it's the one piece of the schema that's supposed to look the same everywhere.
Business-log phrasing is **deliberately different per profile** — this is
what exposes whether a feature is really generalizable or just memorized
vocabulary.

---

## Stream 1 — App logs (`app_logs.csv`)

**Schema:** `timestamp, pod_name, namespace, log_level, message, profile`
(the original 5 columns from `k8s_app_logs_1000.csv`, plus `profile` —
compatible with the existing keyword-labeling approach unchanged, which can
simply ignore the extra column).

**Cadence:** continuous, one row per pod every ~5–15s (jittered), unlike the
original CSV's sparse ~11hr median gap — dense enough for real 60s/30s-stride
sliding windows to contain multiple rows.

**Content:**
- `NORMAL` phase: reused/varied versions of the original CSV's benign
  phrasing (`"Cache hit for key=..."`, `"Health check passed..."`,
  `"Established connection..."`, `"Completed 200 ..."`), `log_level` mostly
  INFO/DEBUG, occasional benign WARN (`"Graceful shutdown initiated..."`).
- `precursor` phase: severity escalates as the underlying metric ramps
  (INFO → WARN → ERROR tied to threshold crossings, not random) — this is
  the actual fix for what `check_lead_time.py` found broken in the original
  data (log level there was uncorrelated with proximity to failure).
- `event` line: fixed keyword phrase per category (see
  `01-anomalies.md`), preserved so the existing keyword-based labeling logic
  works unmodified.

---

## Stream 2 — Kubernetes Events (`k8s_events.csv`)

**Schema:** `timestamp, namespace, involved_pod, type (Normal|Warning),
reason, message, count, profile` — mirrors real `kubectl get events -o json`
shape, plus `profile`.

**Cadence:** event-driven, not periodic — real k8s events fire at discrete
state transitions (container started, backoff triggered, probe failed), not
on a timer.

**Reason vocabulary (fixed across all profiles — see `01-anomalies.md` for
which categories map to real vs. approximated reasons):**

| Category | `type` | `reason` | Real or approximated |
|---|---|---|---|
| CRASH_LOOP_RISK | Warning | `BackOff` | Real, exact |
| PROBE_FAILURE_RISK | Warning | `Unhealthy` | Real, exact |
| OOM_KILL_RISK | Warning | `Killing` | Approximated |
| CPU_OVERLOAD_RISK | — | — | No event exists (by design) |
| NORMAL | Normal | `Started` | Real |

**Important:** `BackOff` and `Unhealthy` events fire **repeatedly during the
precursor window**, not only at the terminal instant — `BackOff` at each
crash-loop restart attempt (real exponential backoff: 10s, 20s, 40s, 80s,
160s, capped at 300s), `Unhealthy` at the profile's own probe cadence during
the late half of the probe-failure precursor. This is necessary, not
cosmetic: the terminal window is excluded from training (see
`01-anomalies.md`'s detection-vs-prediction rule), so if these events only
ever fired at the terminal instant, the `warn_event_count_by_reason` feature
below would be zero in every training example and useless for prediction.

This stream is the **primary generalization signal** — `reason` is a small,
fixed, app-independent vocabulary, so `count of Warning events by reason in
window` transfers across profiles with no adaptation needed.

---

## Stream 3 — Metrics (`metrics.csv`)

**Schema:** `timestamp, pod_name, namespace, cpu_millicores,
cpu_limit_millicores, memory_bytes, memory_limit_bytes, latency_ms, profile`

`latency_ms` lives here, not parsed out of app-log text — it's a metric a
real scraper would carry directly, and computing it in the simulator only to
discard it before writing would make the streams inconsistent with each
other.

**Cadence:** periodic sampling (e.g. every 15s), independent of log line
timing — matches how a real metrics scraper (cAdvisor/Prometheus-style)
operates, decoupled from log emission.

**Content:**
- `NORMAL`: baseline ± small noise, profile-specific (e.g.
  `memory_bytes ~ N(profile.baseline, profile.baseline * 0.1)`).
- `precursor`: ramps from baseline toward the profile's own limit over the
  episode's precursor duration (interpolation + jitter — a trend, not a
  jump).
- `event`/`recovery`: threshold breach → reset to baseline,
  `restart_count`-equivalent tracked via the events stream, not here.

Raw values are profile-specific (different apps, different limits) — **all
downstream features derived from this stream must be relative** (% of limit,
z-score vs. that pod's own rolling baseline, slope), never the raw byte/
millicore value. See `03-training-method.md` for the feature table.

---

## Ground truth (`ground_truth_episodes.csv`)

**Schema:** `pod_name, namespace, profile, category, precursor_start,
precursor_end, event_time`

Not used for training. Used to:
- validate that the labeling/windowing pipeline recovers what's actually
  true (cross-check against keyword-based labeling for the 3 categories
  that have keywords; CPU_OVERLOAD_RISK relies on this table exclusively,
  since it has no keyword),
- compute prediction lead time per category (PLAN.md §7's evaluation
  requirement),
- confirm no overlap between precursor windows and the excluded
  event-containing window (the detection-vs-prediction rule in
  `01-anomalies.md`).

---

## Files produced by the generator

```
src/scripts/generate_synthetic_logs.py
  -> app_logs.csv
  -> k8s_events.csv
  -> metrics.csv
  -> ground_truth_episodes.csv
```

These are reproducible build artifacts (deterministic given the same seed
and arguments) and are not committed to Git — see `../PLAN.md` for the exact
regeneration command.

One combined set across all profiles, with an explicit `profile` column on
every row of every stream (including `ground_truth_episodes.csv`) — needed
to filter cleanly for the train/holdout split in `03-training-method.md`;
inferring it from naming convention would be fragile.
