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
