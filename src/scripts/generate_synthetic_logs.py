"""
Synthetic multi-profile Kubernetes fault data generator.

Simulates 3+ distinct fake services ("profiles" — different resource
limits, replica counts, namespaces, log phrasing) over time. Each pod emits
3 correlated streams (app logs, Kubernetes Events, metrics) plus a
ground-truth episode table. See docs/design/02-data-streams.md for the
full spec and docs/superpowers/plans/2026-07-25-synthetic-log-generator.md
for the build plan.

Usage:
    python src/scripts/generate_synthetic_logs.py --out-dir public/dataset/synthetic
"""
import argparse
import csv
import hashlib
import math
import os
import random
import sys
from datetime import datetime, timedelta, timezone

CATEGORIES = [
    "OOM_KILL_RISK",
    "CRASH_LOOP_RISK",
    "PROBE_FAILURE_RISK",
    "CPU_OVERLOAD_RISK",
]

PROFILES = [
    {
        "name": "checkout-service",
        "namespaces": ["prod", "staging"],
        "replica_count": 4,
        "memory_baseline_bytes": 200 * 1024 * 1024,
        "memory_limit_bytes": 512 * 1024 * 1024,
        "cpu_baseline_millicores": 100,
        "cpu_limit_millicores": 500,
        "latency_baseline_ms": 150,
        "probe_interval_s": 10,
        "message_variant": "transactional",
        "normal_cpu_peak_multiplier": 1.60,
        "normal_memory_peak_multiplier": 1.18,
        "normal_latency_peak_multiplier": 1.45,
        "normal_load_period_s": 3600,
    },
    {
        "name": "image-processor",
        "namespaces": ["prod"],
        "replica_count": 3,
        "memory_baseline_bytes": 300 * 1024 * 1024,
        "memory_limit_bytes": 1024 * 1024 * 1024,
        "cpu_baseline_millicores": 200,
        "cpu_limit_millicores": 800,
        "latency_baseline_ms": 400,
        "probe_interval_s": 20,
        "message_variant": "batch",
        "normal_cpu_peak_multiplier": 1.60,
        "normal_memory_peak_multiplier": 1.18,
        "normal_latency_peak_multiplier": 1.45,
        "normal_load_period_s": 5400,
    },
    {
        "name": "notification-worker",
        "namespaces": ["staging", "dev"],
        "replica_count": 3,
        "memory_baseline_bytes": 128 * 1024 * 1024,
        "memory_limit_bytes": 256 * 1024 * 1024,
        "cpu_baseline_millicores": 50,
        "cpu_limit_millicores": 250,
        "latency_baseline_ms": 80,
        "probe_interval_s": 15,
        "message_variant": "messaging",
        "normal_cpu_peak_multiplier": 1.60,
        "normal_memory_peak_multiplier": 1.18,
        "normal_latency_peak_multiplier": 1.45,
        "normal_load_period_s": 2700,
    },
]

# Pre-registered blind evaluation profile. It is deliberately excluded from
# PROFILES so the development dataset and trained model cannot consume it by
# default. See docs/design/11-blind-profile-preregistration.md.
BLIND_SEARCH_INDEXER_PROFILE = {
    "name": "search-indexer",
    "namespaces": ["prod", "canary"],
    "replica_count": 4,
    "memory_baseline_bytes": 900 * 1024 * 1024,
    "memory_limit_bytes": 3072 * 1024 * 1024,
    "cpu_baseline_millicores": 600,
    "cpu_limit_millicores": 2000,
    "latency_baseline_ms": 220,
    "probe_interval_s": 12,
    "message_variant": "search",
    "normal_cpu_peak_multiplier": 1.50,
    "normal_memory_peak_multiplier": 1.22,
    "normal_latency_peak_multiplier": 1.55,
    "normal_load_period_s": 4200,
}


def schedule_episodes(num_episodes, categories, sim_duration_s, rng,
                       precursor_min_s=300.0, precursor_max_s=900.0,
                       recovery_s=120.0, category_offset=0):
    if num_episodes < 0:
        raise ValueError(f"num_episodes must be >= 0, got {num_episodes}")
    if not categories:
        raise ValueError("categories must be a non-empty list")
    if sim_duration_s <= 0:
        raise ValueError(f"sim_duration_s must be > 0, got {sim_duration_s}")
    if precursor_min_s <= 0 or precursor_max_s <= 0:
        raise ValueError(
            f"precursor_min_s and precursor_max_s must be > 0, got "
            f"{precursor_min_s} and {precursor_max_s}"
        )
    if precursor_min_s > precursor_max_s:
        raise ValueError(
            f"precursor_min_s ({precursor_min_s}) must be <= precursor_max_s ({precursor_max_s})"
        )
    if recovery_s < 0:
        raise ValueError(f"recovery_s must be >= 0, got {recovery_s}")

    if num_episodes == 0:
        return []

    segment_s = sim_duration_s / (num_episodes + 1)
    min_segment_s = precursor_max_s + recovery_s
    if segment_s <= min_segment_s:
        raise ValueError(
            f"sim_duration_s={sim_duration_s} is too short to fit {num_episodes} "
            f"episode(s) without overlap: each segment is {segment_s:.1f}s but needs "
            f"more than {min_segment_s:.1f}s (precursor_max_s + recovery_s). "
            f"Increase sim_duration_s or reduce num_episodes/precursor_max_s."
        )

    episodes = []
    for i in range(num_episodes):
        category = categories[(i + category_offset) % len(categories)]
        precursor_duration = rng.uniform(precursor_min_s, precursor_max_s)
        event_time_s = segment_s * (i + 1)
        precursor_start_s = event_time_s - precursor_duration
        recovery_end_s = event_time_s + recovery_s
        metric_targets = {
            "OOM_KILL_RISK": {
                "memory_target_fraction": rng.uniform(0.88, 0.99),
                "latency_target_multiplier": rng.uniform(1.3, 4.0),
                "cpu_target_multiplier": rng.uniform(1.0, 1.6),
            },
            "CPU_OVERLOAD_RISK": {
                "cpu_target_fraction": rng.uniform(0.82, 0.99),
                "latency_target_multiplier": rng.uniform(2.5, 6.0),
                "memory_target_multiplier": rng.uniform(1.0, 1.35),
            },
            "PROBE_FAILURE_RISK": {
                "latency_target_multiplier": rng.uniform(4.0, 12.0),
                "cpu_target_multiplier": rng.uniform(1.0, 2.0),
                "memory_target_multiplier": rng.uniform(0.95, 1.25),
            },
            "CRASH_LOOP_RISK": {
                "latency_target_multiplier": rng.uniform(1.0, 5.0),
                "cpu_target_multiplier": rng.uniform(0.55, 1.35),
                "memory_target_multiplier": rng.uniform(0.60, 1.15),
            },
        }[category]
        episodes.append({
            "category": category,
            "precursor_start_s": precursor_start_s,
            "event_time_s": event_time_s,
            "recovery_end_s": recovery_end_s,
            **metric_targets,
        })
    return episodes


def phase_at_time(now_s, episodes):
    # "event" is the exact scheduled instant, not a range — Task 7 injects
    # a terminal row at precisely ep["event_time_s"] rather than relying on
    # a jittered tick to cross it, so ground truth and emitted rows agree
    # exactly on timing.
    for ep in episodes:
        if now_s == ep["event_time_s"]:
            return "event", ep
        if ep["precursor_start_s"] <= now_s < ep["event_time_s"]:
            return "precursor", ep
        if ep["event_time_s"] < now_s <= ep["recovery_end_s"]:
            return "recovery", ep
    return "normal", None


def precursor_progress(now_s, episode):
    span = episode["event_time_s"] - episode["precursor_start_s"]
    if span <= 0:
        return 1.0
    return max(0.0, min(1.0, (now_s - episode["precursor_start_s"]) / span))


def interpolate_ramp(baseline, target, progress, rng, noise_frac=0.03):
    progress = max(0.0, min(1.0, progress))
    value = baseline + (target - baseline) * progress
    noise = rng.gauss(0, abs(baseline) * noise_frac) if baseline else 0.0
    return value + noise


def _normal_workload_multiplier(now_s, peak_multiplier, period_s):
    """Return a smooth recurring healthy-load pulse."""
    if peak_multiplier <= 1.0 or period_s <= 0:
        return 1.0
    cycle = (now_s % period_s) / period_s
    pulse = math.sin(math.pi * cycle) ** 8
    return 1.0 + (peak_multiplier - 1.0) * pulse


def compute_metrics(phase, category, episode, now_s, profile, rng):
    memory_baseline = profile["memory_baseline_bytes"]
    memory_limit = profile["memory_limit_bytes"]
    cpu_baseline = profile["cpu_baseline_millicores"]
    cpu_limit = profile["cpu_limit_millicores"]
    latency_baseline = profile["latency_baseline_ms"]

    memory_bytes = interpolate_ramp(memory_baseline, memory_baseline, 0.0, rng)
    cpu_millicores = interpolate_ramp(cpu_baseline, cpu_baseline, 0.0, rng)
    latency_ms = interpolate_ramp(latency_baseline, latency_baseline, 0.0, rng)

    if phase == "normal":
        memory_bytes *= _normal_workload_multiplier(
            now_s,
            profile.get("normal_memory_peak_multiplier", 1.0),
            profile.get("normal_load_period_s", 3600),
        )
        cpu_millicores *= _normal_workload_multiplier(
            now_s,
            profile.get("normal_cpu_peak_multiplier", 1.0),
            profile.get("normal_load_period_s", 3600),
        )
        latency_ms *= _normal_workload_multiplier(
            now_s,
            profile.get("normal_latency_peak_multiplier", 1.0),
            profile.get("normal_load_period_s", 3600),
        )
    elif phase == "precursor":
        progress = precursor_progress(now_s, episode)
        if category == "OOM_KILL_RISK":
            memory_bytes = interpolate_ramp(
                memory_baseline,
                memory_limit * episode.get("memory_target_fraction", 0.95),
                progress,
                rng,
            )
            latency_ms = interpolate_ramp(
                latency_baseline,
                latency_baseline
                * episode.get("latency_target_multiplier", 2.5),
                progress,
                rng,
            )
            cpu_millicores = interpolate_ramp(
                cpu_baseline,
                cpu_baseline * episode.get("cpu_target_multiplier", 1.2),
                progress,
                rng,
            )
        elif category == "CPU_OVERLOAD_RISK":
            cpu_millicores = interpolate_ramp(
                cpu_baseline,
                cpu_limit * episode.get("cpu_target_fraction", 0.97),
                progress,
                rng,
            )
            latency_ms = interpolate_ramp(
                latency_baseline,
                latency_baseline
                * episode.get("latency_target_multiplier", 4.0),
                progress,
                rng,
            )
            memory_bytes = interpolate_ramp(
                memory_baseline,
                memory_baseline
                * episode.get("memory_target_multiplier", 1.15),
                progress,
                rng,
            )
        elif category == "PROBE_FAILURE_RISK":
            latency_ms = interpolate_ramp(
                latency_baseline,
                latency_baseline
                * episode.get("latency_target_multiplier", 8.0),
                progress,
                rng,
            )
            cpu_millicores = interpolate_ramp(
                cpu_baseline,
                cpu_baseline * episode.get("cpu_target_multiplier", 1.4),
                progress,
                rng,
            )
            memory_bytes = interpolate_ramp(
                memory_baseline,
                memory_baseline
                * episode.get("memory_target_multiplier", 1.1),
                progress,
                rng,
            )
        elif category == "CRASH_LOOP_RISK":
            latency_ms = interpolate_ramp(
                latency_baseline,
                latency_baseline
                * episode.get("latency_target_multiplier", 2.5),
                progress,
                rng,
            )
            cpu_millicores = interpolate_ramp(
                cpu_baseline,
                cpu_baseline * episode.get("cpu_target_multiplier", 0.8),
                progress,
                rng,
            )
            memory_bytes = interpolate_ramp(
                memory_baseline,
                memory_baseline
                * episode.get("memory_target_multiplier", 0.8),
                progress,
                rng,
            )
    elif phase == "event":
        if category == "OOM_KILL_RISK":
            memory_bytes = memory_limit * episode.get(
                "memory_target_fraction", 0.99
            )
            latency_ms = latency_baseline * episode.get(
                "latency_target_multiplier", 2.5
            )
        elif category == "CPU_OVERLOAD_RISK":
            cpu_millicores = cpu_limit * episode.get(
                "cpu_target_fraction", 0.99
            )
            latency_ms = latency_baseline * episode.get(
                "latency_target_multiplier", 5.0
            )
        elif category == "PROBE_FAILURE_RISK":
            latency_ms = latency_baseline * episode.get(
                "latency_target_multiplier", 10.0
            )
    # phase == "recovery" or "normal": values already set to baseline above

    return {
        "memory_bytes": max(0.0, memory_bytes),
        "cpu_millicores": max(0.0, cpu_millicores),
        "latency_ms": max(1.0, latency_ms),
    }


def schedule_restart_attempts(episode, initial_backoff_s=10.0, max_backoff_s=300.0):
    # real Kubernetes CrashLoopBackOff doubles the restart delay each
    # attempt (10s, 20s, 40s, 80s, 160s) and caps it (300s) — used only for
    # CRASH_LOOP_RISK episodes; the caller decides when to call this.
    start = episode["precursor_start_s"]
    end = episode["event_time_s"]
    attempts = []
    t = start
    backoff = initial_backoff_s
    while t < end:
        attempts.append(t)
        t += backoff
        backoff = min(backoff * 2, max_backoff_s)
    return attempts


def restart_count_at(now_s, restart_attempts):
    return sum(1 for t in restart_attempts if t <= now_s)


NORMAL_MESSAGES_BY_VARIANT = {
    "transactional": [
        ("INFO", "Completed 200 {method} {path} in {rand_latency}ms"),
        ("INFO", "Cache hit for key=session:{n}; ttl={ttl}s"),
        ("INFO", "Established connection to upstream {host}:{port}"),
        ("DEBUG", "Opening database transaction; connection_id={n}"),
        ("INFO", "Health check passed: ready=true, status=200"),
    ],
    "batch": [
        ("INFO", "Job {n} picked up from queue, frame_count={ttl}"),
        ("DEBUG", "Rendered frame batch in {rand_latency}ms"),
        ("INFO", "Uploaded output artifact to storage bucket"),
        ("INFO", "Worker idle, polling queue for next job"),
        ("INFO", "Worker health probe passed: ready=true, status=200"),
    ],
    "messaging": [
        ("INFO", "Dispatched notification to channel={n}"),
        ("DEBUG", "Delivery acknowledged in {rand_latency}ms"),
        ("INFO", "Subscribed to topic updates.{n}"),
        ("INFO", "Retry queue drained, 0 pending messages"),
        ("INFO", "Broker connectivity check passed: ready=true, status=200"),
    ],
    "search": [
        ("INFO", "Indexed document batch shard={n}"),
        ("DEBUG", "Merged search segment in {rand_latency}ms"),
        ("INFO", "Refreshed query cache generation={n}"),
        ("INFO", "Replica synchronization checkpoint completed"),
        ("INFO", "Search health endpoint returned ready=true"),
    ],
}

BENIGN_WARN_MESSAGES_BY_VARIANT = {
    "transactional": "Graceful shutdown initiated, waiting for connections to drain",
    "batch": "Job queue backlog above soft threshold, scaling may be needed",
    "messaging": "Delivery retry scheduled after transient broker timeout",
    "search": "Index refresh exceeded its soft duration target",
}

# benign WARNs should be rare in normal traffic (~1%), not a uniformly
# selected 1-in-5 template — keeps the Isolation Forest's NORMAL baseline
# actually quiet
BENIGN_WARN_PROBABILITY = 0.04

PRECURSOR_TEMPLATES_BY_VARIANT = {
    "transactional": {
        "OOM_KILL_RISK": [
            (0.0, "memory usage at {mem_pct}% of limit, GC pause {gc_ms}ms"),
            (0.85, "memory usage at {mem_pct}% of limit, heap pressure high, requests degrading"),
        ],
        "CRASH_LOOP_RISK": [
            (0.0, "container failed to start: exit code 1"),
            (0.5, "container failed to start: exit code 1, back-off restarting"),
        ],
        "PROBE_FAILURE_RISK": [
            (0.0, "slow response: {latency}ms, approaching probe timeout"),
            (0.85, "response time {latency}ms, probe timeout imminent"),
        ],
    },
    "batch": {
        "OOM_KILL_RISK": [
            (0.0, "render worker memory at {mem_pct}% of allocation, buffer growing"),
            (0.85, "render worker memory at {mem_pct}% of allocation, allocator thrashing"),
        ],
        "CRASH_LOOP_RISK": [
            (0.0, "worker process exited: signal 1"),
            (0.5, "worker process exited: signal 1, retry backing off"),
        ],
        "PROBE_FAILURE_RISK": [
            (0.0, "frame processing stalled: {latency}ms, health check may miss deadline"),
            (0.85, "frame processing stalled: {latency}ms, deadline exceeded imminent"),
        ],
    },
    "messaging": {
        "OOM_KILL_RISK": [
            (0.0, "delivery buffer memory at {mem_pct}% of quota, queue draining slowly"),
            (0.85, "delivery buffer memory at {mem_pct}% of quota, gc thrashing"),
        ],
        "CRASH_LOOP_RISK": [
            (0.0, "dispatcher exited unexpectedly: code 1"),
            (0.5, "dispatcher exited unexpectedly: code 1, backing off retries"),
        ],
        "PROBE_FAILURE_RISK": [
            (0.0, "broker ack delayed {latency}ms, approaching health-check timeout"),
            (0.85, "broker ack delayed {latency}ms, health-check timeout imminent"),
        ],
    },
    "search": {
        "OOM_KILL_RISK": [
            (0.0, "segment cache memory at {mem_pct}% of allocation"),
            (0.85, "segment cache memory at {mem_pct}% of allocation, heap pressure high"),
        ],
        "CRASH_LOOP_RISK": [
            (0.0, "indexing process exited during shard recovery"),
            (0.5, "indexing process exited, back-off restarting shard worker"),
        ],
        "PROBE_FAILURE_RISK": [
            (0.0, "search health response delayed {latency}ms"),
            (0.85, "search health check deadline exceeded at {latency}ms"),
        ],
    },
}

CPU_TIMEOUT_TEMPLATES_BY_VARIANT = {
    "transactional": "request timeout after {latency}ms while calling db, cpu starved",
    "batch": "job queue lag {latency}ms, worker severely cpu starved",
    "messaging": "message dispatch delayed {latency}ms, severe cpu pressure",
    "search": "query execution delayed {latency}ms, search worker cpu starved",
}

EVENT_MESSAGES = {
    # fixed, profile-independent keyword phrases — must stay compatible
    # with src/scripts/check_lead_time.py's regex patterns
    "OOM_KILL_RISK": "OOMKilled - process terminated due to out-of-memory",
    "CRASH_LOOP_RISK": "CrashLoopBackOff: container restarted {restart_count} times",
    "PROBE_FAILURE_RISK": "Liveness probe failed: timeout after {latency}ms",
    "CPU_OVERLOAD_RISK": "CPU throttling: usage {cpu_pct}% exceeds limit, container throttled",
}


def render_normal_message(profile, rng):
    variant = profile["message_variant"]
    if rng.random() < BENIGN_WARN_PROBABILITY:
        return "WARN", BENIGN_WARN_MESSAGES_BY_VARIANT[variant]
    level, template = rng.choice(NORMAL_MESSAGES_BY_VARIANT[variant])
    message = template.format(
        n=rng.randint(1000, 9999),
        ttl=rng.randint(60, 3600),
        host="db.internal",
        port=rng.choice([5432, 9000]),
        method=rng.choice(["GET", "POST"]),
        path=rng.choice(["/checkout", "/api/v1/orders", "/login"]),
        rand_latency=rng.randint(80, 400),
    )
    return level, message


def build_format_args(metrics, profile, restart_count, rng):
    mem_pct = 0
    if profile.get("memory_limit_bytes"):
        mem_pct = round(metrics["memory_bytes"] / profile["memory_limit_bytes"] * 100)
    cpu_pct = 0
    if profile.get("cpu_limit_millicores"):
        cpu_pct = round(metrics["cpu_millicores"] / profile["cpu_limit_millicores"] * 100)
    return {
        "mem_pct": mem_pct,
        "cpu_pct": cpu_pct,
        "gc_ms": rng.randint(200, 900),
        "latency": round(metrics["latency_ms"]),
        "restart_count": restart_count,
    }


def render_precursor_message(profile, category, progress, format_args, rng):
    variant = profile["message_variant"]
    if category == "CPU_OVERLOAD_RISK":
        # CPU starvation shouldn't announce itself on every single tick —
        # the probability of a timeout-flavored line rises with progress,
        # so early precursor still looks mostly like normal traffic
        timeout_probability = min(1.0, 0.2 + 0.8 * progress)
        if rng.random() < timeout_probability:
            return CPU_TIMEOUT_TEMPLATES_BY_VARIANT[variant].format(**format_args)
        _, message = render_normal_message(profile, rng)
        return message

    options = PRECURSOR_TEMPLATES_BY_VARIANT[variant][category]
    chosen = options[0][1]
    for threshold, template in options:
        if progress >= threshold:
            chosen = template
    return chosen.format(**format_args)


def render_event_message(category, format_args):
    return EVENT_MESSAGES[category].format(**format_args)


def _error_probability(progress):
    return max(0.0, min(0.7, (progress - 0.5) * 1.4))


def _warn_probability(progress):
    return max(0.0, min(0.9, 0.1 + progress * 0.7))


def log_level_for_phase(phase, progress, rng):
    if phase == "event":
        return "ERROR"
    if phase == "recovery":
        return "WARN"
    if phase != "precursor":
        return "INFO"
    roll = rng.random()
    if roll < _error_probability(progress):
        return "ERROR"
    if roll < _warn_probability(progress):
        return "WARN"
    return "INFO"


def build_k8s_event_row(ts, namespace, pod_name, category, instant_kind, format_args, profile_name):
    """
    instant_kind: one of "started", "restart_attempt", "probe_check", "terminal".
    Returns None when no k8s event applies for this (category, instant_kind)
    combination — notably CPU_OVERLOAD_RISK's terminal instant, since real
    Kubernetes has no event for CPU throttling (see docs/design/01-anomalies.md).
    """
    ts_str = ts.isoformat().replace("+00:00", "Z")
    base = {
        "timestamp": ts_str,
        "namespace": namespace,
        "involved_pod": pod_name,
        "count": 1,
        "profile": profile_name,
    }

    if instant_kind == "started":
        return {**base, "type": "Normal", "reason": "Started",
                "message": f"Started container {pod_name}"}

    if instant_kind == "restart_attempt":
        if category != "CRASH_LOOP_RISK":
            return None
        return {**base, "type": "Warning", "reason": "BackOff",
                "message": "Back-off restarting failed container"}

    if instant_kind == "probe_check":
        if category != "PROBE_FAILURE_RISK":
            return None
        return {**base, "type": "Warning", "reason": "Unhealthy",
                "message": f"Liveness probe failed: timeout after {format_args['latency']}ms"}

    if instant_kind == "terminal":
        if category == "OOM_KILL_RISK":
            return {**base, "type": "Warning", "reason": "Killing",
                    "message": f"Stopping container {pod_name}"}
        if category == "CRASH_LOOP_RISK":
            return {**base, "type": "Warning", "reason": "BackOff",
                    "message": "Back-off restarting failed container"}
        if category == "PROBE_FAILURE_RISK":
            return {**base, "type": "Warning", "reason": "Unhealthy",
                    "message": f"Liveness probe failed: timeout after {format_args['latency']}ms"}
        return None  # CPU_OVERLOAD_RISK

    return None


def build_app_log_row(ts, pod_name, namespace, profile, phase, category, progress, format_args, rng):
    if phase == "normal" or category is None:
        level, message = render_normal_message(profile, rng)
    elif phase == "event":
        level = "ERROR"
        message = render_event_message(category, format_args)
    elif phase == "recovery":
        level = "WARN"
        message = f"container recovered, restart_count={format_args['restart_count']}"
    else:  # precursor
        level = log_level_for_phase(phase, progress, rng)
        message = render_precursor_message(profile, category, progress, format_args, rng)

    ts_str = ts.isoformat().replace("+00:00", "Z")
    full_message = f"{ts_str} {level} [{pod_name}] {message}"
    return {
        "timestamp": ts_str,
        "pod_name": pod_name,
        "namespace": namespace,
        "log_level": level,
        "message": full_message,
        "profile": profile["name"],
    }


def _sub_rng(seed, tag):
    # derives an independent deterministic RNG stream per concern (episode
    # scheduling, app-log jitter/wording, metric noise) so that changing one
    # concern's consumption pattern doesn't perturb the others' draws
    digest = hashlib.sha256(f"{seed}:{tag}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def simulate_pod(pod_name, namespace, profile, sim_duration_s, num_episodes, seed,
                  category_offset=0, tick_min_s=5.0, tick_max_s=15.0,
                  metric_interval_s=15.0, sim_start=None):
    if sim_start is None:
        sim_start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    episodes_rng = _sub_rng(seed, "episodes")
    app_rng = _sub_rng(seed, "app_logs")
    metrics_rng = _sub_rng(seed, "metrics")

    episodes = schedule_episodes(
        num_episodes, CATEGORIES, sim_duration_s, episodes_rng, category_offset=category_offset
    )

    ground_truth_rows = []
    for ep in episodes:
        ground_truth_rows.append({
            "pod_name": pod_name,
            "namespace": namespace,
            "profile": profile["name"],
            "category": ep["category"],
            "precursor_start": (sim_start + timedelta(seconds=ep["precursor_start_s"])).isoformat().replace("+00:00", "Z"),
            "precursor_end": (sim_start + timedelta(seconds=ep["event_time_s"])).isoformat().replace("+00:00", "Z"),
            "event_time": (sim_start + timedelta(seconds=ep["event_time_s"])).isoformat().replace("+00:00", "Z"),
        })

    restart_attempts_by_episode = {
        id(ep): schedule_restart_attempts(ep)
        for ep in episodes if ep["category"] == "CRASH_LOOP_RISK"
    }

    # --- app logs: jittered periodic ticks, skipping any tick that would
    # land exactly on a terminal instant (that's injected separately below
    # so ground truth and the emitted row agree on the exact timestamp) ---
    app_log_rows = []
    now_s = 0.0
    while now_s < sim_duration_s:
        phase, ep = phase_at_time(now_s, episodes)
        if phase != "event":
            category = ep["category"] if ep else None
            progress = precursor_progress(now_s, ep) if phase == "precursor" else 1.0
            if category == "CRASH_LOOP_RISK" and ep is not None:
                restart_count = restart_count_at(now_s, restart_attempts_by_episode[id(ep)])
            else:
                restart_count = 0
            metrics = compute_metrics(phase, category, ep, now_s, profile, metrics_rng)
            format_args = build_format_args(metrics, profile, restart_count, app_rng)
            ts = sim_start + timedelta(seconds=now_s)
            app_log_rows.append(
                build_app_log_row(ts, pod_name, namespace, profile, phase, category, progress, format_args, app_rng)
            )
        now_s += app_rng.uniform(tick_min_s, tick_max_s)

    for ep in episodes:
        category = ep["category"]
        if category == "CRASH_LOOP_RISK":
            restart_count = restart_count_at(ep["event_time_s"], restart_attempts_by_episode[id(ep)])
        else:
            restart_count = 0
        metrics = compute_metrics("event", category, ep, ep["event_time_s"], profile, metrics_rng)
        format_args = build_format_args(metrics, profile, restart_count, app_rng)
        ts = sim_start + timedelta(seconds=ep["event_time_s"])
        app_log_rows.append(
            build_app_log_row(ts, pod_name, namespace, profile, "event", category, 1.0, format_args, app_rng)
        )

    app_log_rows.sort(key=lambda r: r["timestamp"])

    # --- metrics: independent exact cadence (0, 15, 30, ...), decoupled
    # from app-log tick jitter ---
    metric_rows = []
    metric_tick_s = 0.0
    while metric_tick_s < sim_duration_s:
        phase, ep = phase_at_time(metric_tick_s, episodes)
        category = ep["category"] if ep else None
        metrics = compute_metrics(phase, category, ep, metric_tick_s, profile, metrics_rng)
        ts = sim_start + timedelta(seconds=metric_tick_s)
        metric_rows.append({
            "timestamp": ts.isoformat().replace("+00:00", "Z"),
            "pod_name": pod_name,
            "namespace": namespace,
            "cpu_millicores": round(metrics["cpu_millicores"], 2),
            "cpu_limit_millicores": profile["cpu_limit_millicores"],
            "memory_bytes": round(metrics["memory_bytes"]),
            "memory_limit_bytes": profile["memory_limit_bytes"],
            "latency_ms": round(metrics["latency_ms"], 2),
            "profile": profile["name"],
        })
        metric_tick_s += metric_interval_s

    # --- Kubernetes Events: driven directly by episode/restart/probe
    # schedules, not by the app-log tick loop ---
    event_rows = [
        build_k8s_event_row(sim_start, namespace, pod_name, None, "started", {}, profile["name"])
    ]

    for ep in episodes:
        category = ep["category"]

        if category == "CRASH_LOOP_RISK":
            for attempt_s in restart_attempts_by_episode[id(ep)]:
                ts = sim_start + timedelta(seconds=attempt_s)
                row = build_k8s_event_row(ts, namespace, pod_name, category, "restart_attempt", {}, profile["name"])
                if row is not None:
                    event_rows.append(row)

        if category == "PROBE_FAILURE_RISK":
            # repeated Unhealthy events during the LATE half of the
            # precursor, at the profile's own probe cadence — not the
            # whole precursor, matching the message-severity escalation
            # threshold used elsewhere for this category
            late_start_s = ep["precursor_start_s"] + 0.5 * (ep["event_time_s"] - ep["precursor_start_s"])
            probe_s = late_start_s
            while probe_s < ep["event_time_s"]:
                metrics = compute_metrics("precursor", category, ep, probe_s, profile, metrics_rng)
                format_args = build_format_args(metrics, profile, 0, app_rng)
                ts = sim_start + timedelta(seconds=probe_s)
                row = build_k8s_event_row(ts, namespace, pod_name, category, "probe_check", format_args, profile["name"])
                if row is not None:
                    event_rows.append(row)
                probe_s += profile["probe_interval_s"]

        if category == "CRASH_LOOP_RISK":
            restart_count = restart_count_at(ep["event_time_s"], restart_attempts_by_episode[id(ep)])
        else:
            restart_count = 0
        metrics = compute_metrics("event", category, ep, ep["event_time_s"], profile, metrics_rng)
        format_args = build_format_args(metrics, profile, restart_count, app_rng)
        terminal_ts = sim_start + timedelta(seconds=ep["event_time_s"])
        terminal_row = build_k8s_event_row(terminal_ts, namespace, pod_name, category, "terminal", format_args, profile["name"])
        if terminal_row is not None:
            event_rows.append(terminal_row)

        # a fresh "Started" event only for categories that actually restart
        # the container in this model (OOM, crash loop) — probe/CPU
        # episodes never stop the container, so there's nothing to restart
        if category in ("OOM_KILL_RISK", "CRASH_LOOP_RISK"):
            recovery_ts = sim_start + timedelta(seconds=ep["recovery_end_s"])
            event_rows.append(
                build_k8s_event_row(recovery_ts, namespace, pod_name, None, "started", {}, profile["name"])
            )

    event_rows.sort(key=lambda r: r["timestamp"])

    return app_log_rows, metric_rows, event_rows, ground_truth_rows


def build_pods(profiles):
    pods = []
    for profile in profiles:
        for i in range(profile["replica_count"]):
            namespace = profile["namespaces"][i % len(profile["namespaces"])]
            pod_name = f"{profile['name']}-{i:02d}"
            pods.append((pod_name, namespace, profile))
    return pods


def write_csv(path, rows, fieldnames):
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def run_generation(sim_hours, episodes_per_pod, seed, profiles=None):
    sim_duration_s = sim_hours * 3600
    selected_profiles = PROFILES if profiles is None else profiles

    all_app_logs = []
    all_metrics = []
    all_events = []
    all_ground_truth = []

    for pod_index, (pod_name, namespace, profile) in enumerate(
        build_pods(selected_profiles)
    ):
        app_log_rows, metric_rows, event_rows, ground_truth_rows = simulate_pod(
            pod_name, namespace, profile, sim_duration_s, episodes_per_pod,
            seed=seed + pod_index, category_offset=pod_index,
        )
        all_app_logs.extend(app_log_rows)
        all_metrics.extend(metric_rows)
        all_events.extend(event_rows)
        all_ground_truth.extend(ground_truth_rows)

    all_app_logs.sort(key=lambda r: r["timestamp"])
    all_metrics.sort(key=lambda r: r["timestamp"])
    all_events.sort(key=lambda r: r["timestamp"])
    all_ground_truth.sort(key=lambda r: r["event_time"])

    return {
        "app_logs": all_app_logs,
        "metrics": all_metrics,
        "k8s_events": all_events,
        "ground_truth": all_ground_truth,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="public/dataset/synthetic")
    parser.add_argument("--sim-hours", type=float, default=48.0)
    parser.add_argument("--episodes-per-pod", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--profile-set",
        choices=["development", "blind-search-indexer"],
        default="development",
    )
    args = parser.parse_args(argv)

    if args.sim_hours <= 0:
        parser.error(f"--sim-hours must be > 0, got {args.sim_hours}")
    if args.episodes_per_pod < 0:
        parser.error(f"--episodes-per-pod must be >= 0, got {args.episodes_per_pod}")

    return args


def main():
    args = parse_args(sys.argv[1:])
    profiles = (
        PROFILES
        if args.profile_set == "development"
        else [BLIND_SEARCH_INDEXER_PROFILE]
    )
    result = run_generation(
        args.sim_hours,
        args.episodes_per_pod,
        args.seed,
        profiles=profiles,
    )

    write_csv(os.path.join(args.out_dir, "app_logs.csv"), result["app_logs"],
              ["timestamp", "pod_name", "namespace", "log_level", "message", "profile"])
    write_csv(os.path.join(args.out_dir, "metrics.csv"), result["metrics"],
              ["timestamp", "pod_name", "namespace", "cpu_millicores", "cpu_limit_millicores",
               "memory_bytes", "memory_limit_bytes", "latency_ms", "profile"])
    write_csv(os.path.join(args.out_dir, "k8s_events.csv"), result["k8s_events"],
              ["timestamp", "namespace", "involved_pod", "type", "reason", "message", "count", "profile"])
    write_csv(os.path.join(args.out_dir, "ground_truth_episodes.csv"), result["ground_truth"],
              ["pod_name", "namespace", "profile", "category", "precursor_start", "precursor_end", "event_time"])

    print(
        f"Wrote {len(result['app_logs'])} app log rows, {len(result['metrics'])} metric rows, "
        f"{len(result['k8s_events'])} k8s event rows, {len(result['ground_truth'])} ground truth "
        f"episodes to {args.out_dir}"
    )


if __name__ == "__main__":
    main()
