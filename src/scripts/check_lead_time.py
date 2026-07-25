"""
Task 1 diagnostic (see PLAN.md section 2): does k8s_app_logs_1000.csv have
real precursor build-up before incidents, or does it jump straight from
normal logs to failure?

For every incident-keyword match, pulls that pod's log lines in the
[T_event - lookback, T_event) window and classifies the window as:
  - empty        : no prior rows for that pod in the lookback window
  - info_only     : prior rows exist but are all INFO/DEBUG (looks like normal)
  - has_buildup   : prior rows include WARN/ERROR (usable precursor signal)

Also reused (per PLAN.md step 2) to sanity-check the synthetic generator's
app_logs.csv once that exists — same tool, different input file.

Usage:
    python src/scripts/check_lead_time.py public/dataset/k8s_app_logs_1000.csv [--lookback-min 10]
"""
import argparse
import csv
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta

CATEGORY_PATTERNS = {
    "OOM_KILL_RISK": re.compile(r"OOMKilled|out-of-memory|out of memory", re.I),
    "CRASH_LOOP_RISK": re.compile(r"CrashLoopBackOff|BackOff|restarting container", re.I),
    "PROBE_FAILURE_RISK": re.compile(r"Liveness probe failed|Readiness probe failed", re.I),
}


def parse_timestamp(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def load_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
    for r in rows:
        r["_ts"] = parse_timestamp(r["timestamp"])
    rows.sort(key=lambda r: r["_ts"])
    return rows


def find_anchors(rows):
    anchors = []
    for r in rows:
        for category, pattern in CATEGORY_PATTERNS.items():
            if pattern.search(r["message"]):
                anchors.append((r, category))
                break
    return anchors


def classify_window(pod_rows, event_row, lookback):
    t_event = event_row["_ts"]
    window_start = t_event - lookback
    window = [
        r for r in pod_rows
        if window_start <= r["_ts"] < t_event
    ]
    if not window:
        return "empty", window
    if any(r["log_level"] in ("WARN", "ERROR") for r in window):
        return "has_buildup", window
    return "info_only", window


def report_density(rows):
    by_pod = defaultdict(list)
    for r in rows:
        by_pod[r["pod_name"]].append(r["_ts"])

    print("=== Per-pod log density ===")
    print(f"Distinct pods: {len(by_pod)}")
    gaps_all = []
    for pod, timestamps in by_pod.items():
        timestamps.sort()
        gaps = [
            (t2 - t1).total_seconds()
            for t1, t2 in zip(timestamps, timestamps[1:])
        ]
        gaps_all.extend(gaps)
    if gaps_all:
        gaps_all.sort()
        median_gap = gaps_all[len(gaps_all) // 2]
        print(f"Rows per pod: min={min(len(v) for v in by_pod.values())} "
              f"max={max(len(v) for v in by_pod.values())} "
              f"avg={sum(len(v) for v in by_pod.values()) / len(by_pod):.1f}")
        print(f"Median gap between consecutive rows (same pod): {median_gap:.0f}s "
              f"({median_gap / 60:.1f} min)")
    print()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path")
    parser.add_argument("--lookback-min", type=float, default=10.0)
    args = parser.parse_args()

    rows = load_rows(args.csv_path)
    report_density(rows)

    by_pod = defaultdict(list)
    for r in rows:
        by_pod[r["pod_name"]].append(r)

    anchors = find_anchors(rows)
    lookback = timedelta(minutes=args.lookback_min)

    print(f"=== Lead-time check (lookback={args.lookback_min} min) ===")
    print(f"Total incident anchors found: {len(anchors)}")

    counts = defaultdict(lambda: defaultdict(int))
    examples = defaultdict(list)

    for event_row, category in anchors:
        pod_rows = by_pod[event_row["pod_name"]]
        verdict, window = classify_window(pod_rows, event_row, lookback)
        counts[category][verdict] += 1
        if len(examples[(category, verdict)]) < 2:
            examples[(category, verdict)].append((event_row, window))

    for category in CATEGORY_PATTERNS:
        total = sum(counts[category].values())
        print(f"\n--- {category} ({total} anchors) ---")
        if total == 0:
            print("  no examples found in this CSV")
            continue
        for verdict in ("empty", "info_only", "has_buildup"):
            n = counts[category][verdict]
            print(f"  {verdict:12s}: {n} ({n / total * 100:.0f}%)")

        for verdict in ("empty", "info_only", "has_buildup"):
            for event_row, window in examples.get((category, verdict), []):
                print(f"\n    [{verdict}] pod={event_row['pod_name']} "
                      f"event_ts={event_row['timestamp']}")
                print(f"      event: {event_row['message'][:100]}")
                for w in window[-3:]:
                    print(f"      prior: {w['timestamp']} {w['log_level']:5s} "
                          f"{w['message'][:90]}")

    found_categories = {c for _, c in anchors}
    missing = set(CATEGORY_PATTERNS) - found_categories
    if missing:
        print(f"\n=== Categories with zero anchors in CSV: {sorted(missing)} ===")
    print("\n=== CPU_OVERLOAD_RISK: no keyword pattern defined ===")
    print("No confirmed CPU-saturation log line seen yet — needs proxy signal or richer dataset (PLAN.md Open Question 1).")


if __name__ == "__main__":
    main()
