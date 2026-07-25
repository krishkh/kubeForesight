# Possible Anomalies (Target Classes)

Five classes, per pod per window. Multi-class, not binary anomaly detection.

## NORMAL

No precursor pattern active. Baseline log/event/metric behavior for that pod's
service profile.

## OOM_KILL_RISK

- **Precursor pattern:** `memory_bytes` ramps from baseline toward
  `memory_limit_bytes` over the episode's precursor window (interpolated +
  jitter, not a straight jump). App logs may mention rising GC pressure /
  heap warnings as memory climbs past internal thresholds (e.g. >70%, >85%
  of limit).
- **Event marker (approximated):** real Kubernetes records the OOM reason on
  the container status (`lastState.terminated.reason: OOMKilled`), not as a
  dedicated Event. We approximate this with a `Warning` event,
  `reason: Killing`, message `"Stopping container <name>"`, at the same
  timestamp as the OOM app-log line. This is a simplification — documented
  as such, not claimed to be exact k8s semantics.
- **App log event line:** `"OOMKilled - process terminated due to
  out-of-memory"` (matches original CSV's existing phrasing/keyword).
- **Labeling keyword:** `OOMKilled|out-of-memory|out of memory` (unchanged
  from `check_lead_time.py`).

## CRASH_LOOP_RISK

- **Precursor pattern:** repeated failed container starts. `restart_count`
  climbs each cycle; each restart preceded by an app-log error line. Cycle
  spacing follows real k8s exponential backoff (10s, 20s, 40s... capped at
  5min) — not fixed-interval, since the shrinking-then-capped gap pattern is
  itself part of the precursor signal a model could learn.
- **Event marker (real, exact):** `Warning` event, `reason: BackOff`,
  message `"Back-off restarting failed container"`. This is genuine standard
  Kubernetes event vocabulary — no approximation needed.
- **App log event line:** `"CrashLoopBackOff: container restarted N times"`.
- **Labeling keyword:** `CrashLoopBackOff|BackOff|restarting container`.

## PROBE_FAILURE_RISK

- **Precursor pattern:** `latency_ms` (in metrics stream) and observed
  request latency (in app logs, e.g. `"Completed 200 POST ... in
  {latency_ms}ms"`) trend upward from baseline toward a threshold where the
  probe would time out.
- **Event marker (real, exact):** `Warning` event, `reason: Unhealthy`,
  message `"Liveness probe failed: ..."` or `"Readiness probe failed: ..."`.
  Genuine standard Kubernetes event vocabulary.
- **Labeling keyword:** `Liveness probe failed|Readiness probe failed`.
- **Note:** original 1000-row CSV had **zero** examples of this category
  (confirmed via `check_lead_time.py`) — synthetic generator must actually
  produce it, unlike the source data.

## CPU_OVERLOAD_RISK

- **Precursor pattern:** `cpu_millicores` (metrics) trends toward
  `cpu_limit_millicores`. App logs show a rising rate of timeout/latency
  messages (`"request timeout after {ms}ms while calling db"` — already a
  phrasing that exists in the original CSV) as a knock-on effect of CPU
  starvation.
- **Event marker: none.** Real Kubernetes does not emit a dedicated event for
  CPU throttling (CPU is a compressible resource — the container gets
  throttled, not killed, and this is usually only visible via cgroup/cAdvisor
  metrics like `container_cpu_cfs_throttled_periods_total`, not the Event
  API). This is a genuine, honest gap — **no event signal for this category
  by design**, confirmed non-fabricated. It has to be predicted almost
  entirely from metrics + app-log timeout rate.
- **Labeling keyword:** none (no keyword exists — this category cannot be
  anchored the way the other three are). Ground-truth episode boundaries
  (from the generator's own schedule) are the only source of truth for this
  category; it cannot be cross-checked by keyword scan the way the others
  can.

## Cross-cutting rule (from README): detection vs prediction

For every category, the window **containing** the event/incident line itself
is the *detection* case, not the *prediction* case. Training examples must
come from the precursor window **before** the event line. The event-window
data point is kept only as a separate sanity-check set ("does Stage 2 also
catch it at the moment of failure"), never mixed into training data.
