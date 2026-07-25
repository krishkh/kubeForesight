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
    },
]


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
        episodes.append({
            "category": category,
            "precursor_start_s": precursor_start_s,
            "event_time_s": event_time_s,
            "recovery_end_s": recovery_end_s,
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


def compute_metrics(phase, category, episode, now_s, profile, rng):
    memory_baseline = profile["memory_baseline_bytes"]
    memory_limit = profile["memory_limit_bytes"]
    cpu_baseline = profile["cpu_baseline_millicores"]
    cpu_limit = profile["cpu_limit_millicores"]
    latency_baseline = profile["latency_baseline_ms"]

    memory_bytes = interpolate_ramp(memory_baseline, memory_baseline, 0.0, rng)
    cpu_millicores = interpolate_ramp(cpu_baseline, cpu_baseline, 0.0, rng)
    latency_ms = interpolate_ramp(latency_baseline, latency_baseline, 0.0, rng)

    if phase == "precursor":
        progress = precursor_progress(now_s, episode)
        if category == "OOM_KILL_RISK":
            memory_bytes = interpolate_ramp(memory_baseline, memory_limit * 0.95, progress, rng)
        elif category == "CPU_OVERLOAD_RISK":
            cpu_millicores = interpolate_ramp(cpu_baseline, cpu_limit * 0.97, progress, rng)
            latency_ms = interpolate_ramp(latency_baseline, latency_baseline * 4, progress, rng)
        elif category == "PROBE_FAILURE_RISK":
            latency_ms = interpolate_ramp(latency_baseline, latency_baseline * 8, progress, rng)
        # CRASH_LOOP_RISK intentionally has no resource ramp — its signal
        # lives in restarts/events/errors, not memory/cpu/latency (see
        # docs/design/01-anomalies.md)
    elif phase == "event":
        if category == "OOM_KILL_RISK":
            memory_bytes = memory_limit * 0.99
        elif category == "CPU_OVERLOAD_RISK":
            cpu_millicores = cpu_limit * 0.99
            latency_ms = latency_baseline * 5
        elif category == "PROBE_FAILURE_RISK":
            latency_ms = latency_baseline * 10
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
