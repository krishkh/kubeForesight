import random

from generate_synthetic_logs import CATEGORIES, PROFILES


def test_categories_has_four_risk_classes():
    assert CATEGORIES == [
        "OOM_KILL_RISK",
        "CRASH_LOOP_RISK",
        "PROBE_FAILURE_RISK",
        "CPU_OVERLOAD_RISK",
    ]


def test_profiles_has_at_least_three_distinct_services():
    assert len(PROFILES) >= 3
    names = [p["name"] for p in PROFILES]
    assert len(set(names)) == len(names), "profile names must be unique"
    required_keys = {
        "name", "namespaces", "replica_count",
        "memory_baseline_bytes", "memory_limit_bytes",
        "cpu_baseline_millicores", "cpu_limit_millicores",
        "latency_baseline_ms", "probe_interval_s", "message_variant",
    }
    for profile in PROFILES:
        assert required_keys.issubset(profile.keys())
        assert profile["memory_limit_bytes"] > profile["memory_baseline_bytes"] > 0
        assert profile["cpu_limit_millicores"] > profile["cpu_baseline_millicores"] > 0
        assert profile["probe_interval_s"] > 0


def test_profiles_have_different_limits_not_just_different_names():
    # the generalization test only means something if profiles actually
    # differ in more than their name
    limits = {(p["memory_limit_bytes"], p["cpu_limit_millicores"]) for p in PROFILES}
    assert len(limits) >= 3


def test_profiles_have_distinct_message_variants():
    # actual rendered-vocabulary distinctness is tested in Task 5 once
    # render functions exist; here we confirm profiles are wired to
    # different variants at all, rather than all pointing at one default
    variants = [p["message_variant"] for p in PROFILES]
    assert len(set(variants)) == len(variants)
