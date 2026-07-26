import random

import pytest

from generate_synthetic_logs import (
    BLIND_SEARCH_INDEXER_PROFILE,
    CATEGORIES,
    PROFILES,
    schedule_episodes,
    phase_at_time,
    precursor_progress,
    interpolate_ramp,
    compute_metrics,
    schedule_restart_attempts,
    restart_count_at,
    render_normal_message,
    build_format_args,
    render_precursor_message,
    render_event_message,
    log_level_for_phase,
    _error_probability,
    _warn_probability,
    build_k8s_event_row,
    build_app_log_row,
    simulate_pod,
    build_pods,
    write_csv,
    run_generation,
    parse_args,
    main,
)
import sys
from datetime import datetime, timedelta, timezone

FIXED_TS = datetime(2026, 1, 1, tzinfo=timezone.utc)

EXAMPLE_EPISODE = {
    "category": "OOM_KILL_RISK",
    "precursor_start_s": 100.0,
    "event_time_s": 200.0,
    "recovery_end_s": 220.0,
}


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


def test_blind_profile_is_supported_but_excluded_from_development_profiles():
    assert BLIND_SEARCH_INDEXER_PROFILE["name"] not in {
        profile["name"] for profile in PROFILES
    }
    assert BLIND_SEARCH_INDEXER_PROFILE["message_variant"] == "search"
    level, message = render_normal_message(
        BLIND_SEARCH_INDEXER_PROFILE, random.Random(1)
    )
    assert level in {"INFO", "DEBUG", "WARN"}
    assert any(word in message.lower() for word in ("search", "index", "segment"))


def test_schedule_episodes_assigns_categories_cyclically():
    rng = random.Random(0)
    episodes = schedule_episodes(6, CATEGORIES, sim_duration_s=1_000_000, rng=rng)
    assert [ep["category"] for ep in episodes] == CATEGORIES + CATEGORIES[:2]


def test_schedule_episodes_respects_category_offset():
    rng = random.Random(0)
    episodes = schedule_episodes(
        4, CATEGORIES, sim_duration_s=1_000_000, rng=rng, category_offset=2
    )
    assert [ep["category"] for ep in episodes] == CATEGORIES[2:] + CATEGORIES[:2]


def test_schedule_episodes_are_non_overlapping_and_within_bounds():
    rng = random.Random(1)
    sim_duration_s = 172800.0  # 48h
    episodes = schedule_episodes(3, CATEGORIES, sim_duration_s=sim_duration_s, rng=rng)
    assert len(episodes) == 3
    for ep in episodes:
        assert 0 < ep["precursor_start_s"] < ep["event_time_s"] < ep["recovery_end_s"] < sim_duration_s
    for earlier, later in zip(episodes, episodes[1:]):
        assert earlier["recovery_end_s"] < later["precursor_start_s"]


def test_schedule_episodes_precursor_duration_within_configured_bounds():
    rng = random.Random(2)
    episodes = schedule_episodes(
        2, CATEGORIES, sim_duration_s=172800.0, rng=rng,
        precursor_min_s=300.0, precursor_max_s=900.0,
    )
    for ep in episodes:
        duration = ep["event_time_s"] - ep["precursor_start_s"]
        assert 300.0 <= duration <= 900.0


def test_schedule_episodes_empty_for_zero_episodes():
    rng = random.Random(3)
    assert schedule_episodes(0, CATEGORIES, sim_duration_s=1000.0, rng=rng) == []


def test_schedule_episodes_rejects_negative_episode_count():
    with pytest.raises(ValueError):
        schedule_episodes(-1, CATEGORIES, sim_duration_s=1000.0, rng=random.Random(0))


def test_schedule_episodes_rejects_empty_categories():
    with pytest.raises(ValueError):
        schedule_episodes(1, [], sim_duration_s=1000.0, rng=random.Random(0))


def test_schedule_episodes_rejects_non_positive_sim_duration():
    with pytest.raises(ValueError):
        schedule_episodes(1, CATEGORIES, sim_duration_s=0.0, rng=random.Random(0))
    with pytest.raises(ValueError):
        schedule_episodes(1, CATEGORIES, sim_duration_s=-10.0, rng=random.Random(0))


def test_schedule_episodes_rejects_invalid_precursor_range():
    with pytest.raises(ValueError):
        schedule_episodes(
            1, CATEGORIES, sim_duration_s=100000.0, rng=random.Random(0),
            precursor_min_s=900.0, precursor_max_s=300.0,
        )


def test_schedule_episodes_rejects_negative_recovery():
    with pytest.raises(ValueError):
        schedule_episodes(
            1, CATEGORIES, sim_duration_s=100000.0, rng=random.Random(0),
            recovery_s=-1.0,
        )


def test_schedule_episodes_rejects_duration_too_short_for_requested_episodes():
    # 4 episodes need segments > precursor_max_s(900) + recovery_s(120) = 1020s each,
    # i.e. sim_duration_s > 5100s; 3600s is deliberately too short
    with pytest.raises(ValueError):
        schedule_episodes(4, CATEGORIES, sim_duration_s=3600.0, rng=random.Random(0))


def test_phase_at_time_normal_before_precursor():
    phase, ep = phase_at_time(50.0, [EXAMPLE_EPISODE])
    assert phase == "normal"
    assert ep is None


def test_phase_at_time_precursor_inside_window():
    phase, ep = phase_at_time(150.0, [EXAMPLE_EPISODE])
    assert phase == "precursor"
    assert ep is EXAMPLE_EPISODE


def test_phase_at_time_event_at_exact_instant():
    phase, ep = phase_at_time(200.0, [EXAMPLE_EPISODE])
    assert phase == "event"
    assert ep is EXAMPLE_EPISODE


def test_phase_at_time_just_before_event_is_still_precursor():
    phase, ep = phase_at_time(199.999, [EXAMPLE_EPISODE])
    assert phase == "precursor"


def test_phase_at_time_just_after_event_is_recovery_not_event():
    phase, ep = phase_at_time(200.001, [EXAMPLE_EPISODE])
    assert phase == "recovery"


def test_phase_at_time_recovery_after_event():
    phase, ep = phase_at_time(210.0, [EXAMPLE_EPISODE])
    assert phase == "recovery"
    assert ep is EXAMPLE_EPISODE


def test_phase_at_time_recovery_boundary_inclusive():
    phase, ep = phase_at_time(220.0, [EXAMPLE_EPISODE])
    assert phase == "recovery"


def test_phase_at_time_normal_after_recovery_ends():
    phase, ep = phase_at_time(230.0, [EXAMPLE_EPISODE])
    assert phase == "normal"
    assert ep is None


def test_precursor_progress_interpolates_and_clips():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    assert precursor_progress(100.0, ep) == 0.0
    assert precursor_progress(150.0, ep) == 0.5
    assert precursor_progress(200.0, ep) == 1.0
    assert precursor_progress(50.0, ep) == 0.0
    assert precursor_progress(250.0, ep) == 1.0


class ZeroRNG:
    """Deterministic stand-in for random.Random — no noise, for exact-value tests."""
    def gauss(self, mu, sigma):
        return 0.0

    def uniform(self, a, b):
        return (a + b) / 2

    def randint(self, a, b):
        return (a + b) // 2

    def choice(self, seq):
        return seq[0]


CHECKOUT_PROFILE = {
    "name": "checkout-service",
    "memory_baseline_bytes": 200 * 1024 * 1024,
    "memory_limit_bytes": 512 * 1024 * 1024,
    "cpu_baseline_millicores": 100,
    "cpu_limit_millicores": 500,
    "latency_baseline_ms": 150,
    "normal_cpu_peak_multiplier": 1.60,
    "normal_memory_peak_multiplier": 1.18,
    "normal_latency_peak_multiplier": 1.45,
    "normal_load_period_s": 3600,
}


def test_interpolate_ramp_endpoints_and_midpoint():
    assert interpolate_ramp(100.0, 200.0, 0.0, ZeroRNG()) == 100.0
    assert interpolate_ramp(100.0, 200.0, 1.0, ZeroRNG()) == 200.0
    assert interpolate_ramp(100.0, 200.0, 0.5, ZeroRNG()) == 150.0


def test_interpolate_ramp_clips_progress_outside_zero_one():
    assert interpolate_ramp(100.0, 200.0, -0.5, ZeroRNG()) == 100.0
    assert interpolate_ramp(100.0, 200.0, 1.5, ZeroRNG()) == 200.0


def test_compute_metrics_normal_phase_returns_baseline():
    metrics = compute_metrics("normal", None, None, 0.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(200 * 1024 * 1024)
    assert metrics["cpu_millicores"] == pytest.approx(100)
    assert metrics["latency_ms"] == pytest.approx(150)


def test_compute_metrics_oom_precursor_ramps_memory_toward_limit():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "OOM_KILL_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    # progress 0.5: baseline 209715200 -> target 536870912*0.95=510027366.4
    assert metrics["memory_bytes"] == pytest.approx(359871283.2)
    assert metrics["cpu_millicores"] == pytest.approx(110)
    assert metrics["latency_ms"] == pytest.approx(262.5)


def test_compute_metrics_oom_event_hits_near_limit():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("event", "OOM_KILL_RISK", ep, 200.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(512 * 1024 * 1024 * 0.99)


def test_compute_metrics_cpu_overload_precursor_ramps_cpu_and_latency():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "CPU_OVERLOAD_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["cpu_millicores"] == pytest.approx(292.5)  # 100 -> 500*0.97=485, midpoint
    assert metrics["latency_ms"] == pytest.approx(375.0)  # 150 -> 150*4=600, midpoint


def test_compute_metrics_probe_failure_has_overlapping_secondary_metrics():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "PROBE_FAILURE_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["latency_ms"] == pytest.approx(675.0)  # 150 -> 150*8=1200, midpoint
    assert metrics["memory_bytes"] == pytest.approx(220200960)
    assert metrics["cpu_millicores"] == pytest.approx(120)


def test_compute_metrics_crash_loop_includes_restart_related_metric_disruption():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "CRASH_LOOP_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(188743680)
    assert metrics["cpu_millicores"] == pytest.approx(90)
    assert metrics["latency_ms"] == pytest.approx(262.5)


def test_compute_metrics_normal_phase_includes_healthy_busy_periods():
    metrics = compute_metrics(
        "normal", None, None, 1800.0, CHECKOUT_PROFILE, ZeroRNG()
    )
    assert metrics["memory_bytes"] == pytest.approx(
        200 * 1024 * 1024 * 1.18
    )
    assert metrics["cpu_millicores"] == pytest.approx(160)
    assert metrics["latency_ms"] == pytest.approx(150 * 1.45)


def test_compute_metrics_recovery_phase_returns_to_baseline():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("recovery", "OOM_KILL_RISK", ep, 210.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(200 * 1024 * 1024)


def test_schedule_restart_attempts_doubles_backoff_until_capped():
    ep = {"precursor_start_s": 0.0, "event_time_s": 500.0}
    attempts = schedule_restart_attempts(ep)
    assert attempts == [0.0, 10.0, 30.0, 70.0, 150.0, 310.0]


class FixedRollRNG:
    """Deterministic stand-in exposing only .random() with a fixed value."""
    def __init__(self, roll):
        self.roll = roll

    def random(self):
        return self.roll


def test_render_normal_message_has_no_unfilled_placeholders():
    profile = PROFILES[0]
    rng = random.Random(1)
    for _ in range(50):
        level, message = render_normal_message(profile, rng)
        assert level in ("INFO", "DEBUG", "WARN")
        assert "{" not in message and "}" not in message
        assert len(message) > 0


def test_render_normal_message_benign_warn_rate_is_rare():
    profile = PROFILES[0]
    rng = random.Random(7)
    levels = [render_normal_message(profile, rng)[0] for _ in range(5000)]
    warn_rate = levels.count("WARN") / len(levels)
    assert warn_rate < 0.05  # configured at 1%, allow sampling slack


def test_render_normal_message_differs_across_profiles():
    rng_a = random.Random(3)
    rng_b = random.Random(3)
    messages_a = {render_normal_message(PROFILES[0], rng_a)[1] for _ in range(20)}
    messages_b = {render_normal_message(PROFILES[1], rng_b)[1] for _ in range(20)}
    assert messages_a.isdisjoint(messages_b)


def test_build_format_args_computes_percentages_and_carries_values():
    metrics = {"memory_bytes": 256.0, "cpu_millicores": 50.0, "latency_ms": 120.0}
    profile = {"memory_limit_bytes": 512.0, "cpu_limit_millicores": 100.0}
    rng = random.Random(1)
    args = build_format_args(metrics, profile, restart_count=2, rng=rng)
    assert args["mem_pct"] == 50
    assert args["cpu_pct"] == 50
    assert args["latency"] == 120
    assert args["restart_count"] == 2
    assert 200 <= args["gc_ms"] <= 900


def test_render_precursor_message_selects_by_progress_threshold():
    profile = PROFILES[0]
    args = {"mem_pct": 90, "gc_ms": 500, "latency": 100, "restart_count": 0, "cpu_pct": 50}
    early = render_precursor_message(profile, "OOM_KILL_RISK", 0.1, args, random.Random(1))
    late = render_precursor_message(profile, "OOM_KILL_RISK", 0.9, args, random.Random(1))
    assert "GC pause" in early
    assert "heap pressure high" in late
    assert "{" not in early and "{" not in late


def test_render_precursor_message_covers_three_keyword_categories_for_every_profile():
    args = {"mem_pct": 50, "gc_ms": 300, "latency": 200, "restart_count": 1, "cpu_pct": 40}
    for profile in PROFILES:
        for category in ("OOM_KILL_RISK", "CRASH_LOOP_RISK", "PROBE_FAILURE_RISK"):
            message = render_precursor_message(profile, category, 0.5, args, random.Random(1))
            assert isinstance(message, str) and len(message) > 0
            assert "{" not in message


def test_render_precursor_message_cpu_overload_timeout_probability_rises_with_progress():
    profile = PROFILES[0]
    args = {"mem_pct": 50, "gc_ms": 300, "latency": 200, "restart_count": 0, "cpu_pct": 90}
    rng = random.Random(42)
    low_progress_timeouts = sum(
        1 for _ in range(500)
        if "cpu starved" in render_precursor_message(profile, "CPU_OVERLOAD_RISK", 0.0, args, rng)
    )
    high_progress_timeouts = sum(
        1 for _ in range(500)
        if "cpu starved" in render_precursor_message(profile, "CPU_OVERLOAD_RISK", 1.0, args, rng)
    )
    assert high_progress_timeouts > low_progress_timeouts


def test_render_precursor_message_business_vocabulary_differs_across_profiles():
    args = {"mem_pct": 90, "gc_ms": 500, "latency": 100, "restart_count": 0, "cpu_pct": 50}
    message_a = render_precursor_message(PROFILES[0], "OOM_KILL_RISK", 0.9, args, random.Random(1))
    message_b = render_precursor_message(PROFILES[1], "OOM_KILL_RISK", 0.9, args, random.Random(1))
    assert message_a != message_b


def test_render_event_message_fills_placeholders_for_all_categories():
    args = {"restart_count": 4, "latency": 500, "cpu_pct": 97, "mem_pct": 99}
    assert render_event_message("OOM_KILL_RISK", args) == "OOMKilled - process terminated due to out-of-memory"
    assert render_event_message("CRASH_LOOP_RISK", args) == "CrashLoopBackOff: container restarted 4 times"
    assert render_event_message("PROBE_FAILURE_RISK", args) == "Liveness probe failed: timeout after 500ms"
    assert render_event_message("CPU_OVERLOAD_RISK", args) == "CPU throttling: usage 97% exceeds limit, container throttled"


def test_error_and_warn_probability_increase_monotonically_with_progress():
    progresses = [0.0, 0.25, 0.5, 0.75, 1.0]
    error_probs = [_error_probability(p) for p in progresses]
    warn_probs = [_warn_probability(p) for p in progresses]
    assert error_probs == sorted(error_probs)
    assert warn_probs == sorted(warn_probs)
    for e, w in zip(error_probs, warn_probs):
        assert e <= w


def test_log_level_for_phase_event_always_error_regardless_of_roll():
    assert log_level_for_phase("event", 1.0, FixedRollRNG(0.99)) == "ERROR"


def test_log_level_for_phase_recovery_always_warn_regardless_of_roll():
    assert log_level_for_phase("recovery", 1.0, FixedRollRNG(0.01)) == "WARN"


def test_log_level_for_phase_normal_always_info():
    assert log_level_for_phase("normal", 0.0, FixedRollRNG(0.0)) == "INFO"


def test_log_level_for_phase_precursor_low_progress_mid_roll_is_info():
    # progress=0.0 -> error_p=0.0, warn_p=0.1; roll=0.5 exceeds both
    assert log_level_for_phase("precursor", 0.0, FixedRollRNG(0.5)) == "INFO"


def test_log_level_for_phase_precursor_high_progress_low_roll_is_error():
    # progress=1.0 -> error_p=0.7; roll=0.1 is below it
    assert log_level_for_phase("precursor", 1.0, FixedRollRNG(0.1)) == "ERROR"


def test_restart_count_at_matches_attempt_boundaries():
    ep = {"precursor_start_s": 0.0, "event_time_s": 500.0}
    attempts = schedule_restart_attempts(ep)
    assert restart_count_at(0.0, attempts) == 1
    assert restart_count_at(9.0, attempts) == 1
    assert restart_count_at(10.0, attempts) == 2
    assert restart_count_at(69.0, attempts) == 3
    assert restart_count_at(70.0, attempts) == 4
    assert restart_count_at(309.0, attempts) == 5
    assert restart_count_at(310.0, attempts) == 6
    assert restart_count_at(499.0, attempts) == 6


K8S_EVENT_FIELDS = {"timestamp", "namespace", "involved_pod", "type", "reason", "message", "count", "profile"}
APP_LOG_FIELDS = {"timestamp", "pod_name", "namespace", "log_level", "message", "profile"}


def test_build_k8s_event_row_started_is_normal_type():
    row = build_k8s_event_row(FIXED_TS, "prod", "checkout-service-01", None, "started", {}, "checkout-service")
    assert row.keys() == K8S_EVENT_FIELDS
    assert row["type"] == "Normal"
    assert row["reason"] == "Started"
    assert row["timestamp"].endswith("Z")
    assert row["profile"] == "checkout-service"


def test_build_k8s_event_row_restart_attempt_only_fires_for_crash_loop():
    row = build_k8s_event_row(FIXED_TS, "prod", "p-01", "CRASH_LOOP_RISK", "restart_attempt", {}, "checkout-service")
    assert row["type"] == "Warning"
    assert row["reason"] == "BackOff"
    assert row["message"] == "Back-off restarting failed container"
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "OOM_KILL_RISK", "restart_attempt", {}, "checkout-service") is None
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "PROBE_FAILURE_RISK", "restart_attempt", {}, "checkout-service") is None
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "CPU_OVERLOAD_RISK", "restart_attempt", {}, "checkout-service") is None


def test_build_k8s_event_row_probe_check_only_fires_for_probe_failure():
    row = build_k8s_event_row(
        FIXED_TS, "prod", "p-01", "PROBE_FAILURE_RISK", "probe_check", {"latency": 4000}, "checkout-service"
    )
    assert row["type"] == "Warning"
    assert row["reason"] == "Unhealthy"
    assert row["message"] == "Liveness probe failed: timeout after 4000ms"
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "OOM_KILL_RISK", "probe_check", {}, "checkout-service") is None
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "CRASH_LOOP_RISK", "probe_check", {}, "checkout-service") is None
    assert build_k8s_event_row(FIXED_TS, "prod", "p-01", "CPU_OVERLOAD_RISK", "probe_check", {}, "checkout-service") is None


def test_build_k8s_event_row_terminal_oom_uses_approximated_killing_reason():
    row = build_k8s_event_row(FIXED_TS, "prod", "p-01", "OOM_KILL_RISK", "terminal", {}, "checkout-service")
    assert row["reason"] == "Killing"
    assert row["type"] == "Warning"


def test_build_k8s_event_row_terminal_crash_loop_uses_backoff_reason():
    row = build_k8s_event_row(FIXED_TS, "prod", "p-01", "CRASH_LOOP_RISK", "terminal", {}, "checkout-service")
    assert row["reason"] == "BackOff"


def test_build_k8s_event_row_terminal_probe_uses_unhealthy_reason():
    row = build_k8s_event_row(FIXED_TS, "prod", "p-01", "PROBE_FAILURE_RISK", "terminal", {"latency": 5000}, "checkout-service")
    assert row["reason"] == "Unhealthy"
    assert row["message"] == "Liveness probe failed: timeout after 5000ms"


def test_build_k8s_event_row_terminal_cpu_overload_returns_none():
    # no standard k8s event exists for CPU throttling — must not fabricate one
    row = build_k8s_event_row(FIXED_TS, "prod", "p-01", "CPU_OVERLOAD_RISK", "terminal", {}, "checkout-service")
    assert row is None


def test_build_app_log_row_normal_phase():
    row = build_app_log_row(
        FIXED_TS, "checkout-service-01", "prod", PROFILES[0],
        "normal", None, 0.0, {}, random.Random(1),
    )
    assert row.keys() == APP_LOG_FIELDS
    assert row["pod_name"] == "checkout-service-01"
    assert row["namespace"] == "prod"
    assert row["profile"] == "checkout-service"
    assert row["log_level"] in ("INFO", "DEBUG", "WARN")
    assert FIXED_TS.isoformat().replace("+00:00", "Z") in row["message"]


def test_build_app_log_row_event_phase_uses_error_level_and_keyword():
    args = {"restart_count": 3, "latency": 100, "mem_pct": 99, "cpu_pct": 50, "gc_ms": 300}
    row = build_app_log_row(
        FIXED_TS, "checkout-service-01", "prod", PROFILES[0],
        "event", "OOM_KILL_RISK", 1.0, args, random.Random(1),
    )
    assert row["log_level"] == "ERROR"
    assert "OOMKilled" in row["message"]


def test_build_app_log_row_precursor_phase_uses_profile_wording():
    args = {"restart_count": 0, "latency": 100, "mem_pct": 40, "cpu_pct": 30, "gc_ms": 300}
    row = build_app_log_row(
        FIXED_TS, "checkout-service-01", "prod", PROFILES[0],
        "precursor", "OOM_KILL_RISK", 0.2, args, FixedRollRNG(0.99),
    )
    assert row["log_level"] == "INFO"  # progress 0.2 -> error_p=0, warn_p=0.24; roll 0.99 > both
    assert "memory usage" in row["message"]


def test_simulate_pod_produces_all_four_streams_and_full_category_coverage():
    # sim_duration_s must exceed (num_episodes+1) * (precursor_max_s+recovery_s)
    # = 5 * 1020 = 5100s; 7200s (2h) gives comfortable headroom for 4 episodes.
    app_logs, metrics, events, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=1,
    )
    assert len(app_logs) > 0
    assert len(metrics) > 0
    assert len(ground_truth) == 4
    assert {gt["category"] for gt in ground_truth} == set(CATEGORIES)
    # at least the pod-start Started event plus 3 terminal events
    # (OOM/CrashLoop/Probe) — CPU produces none
    assert len(events) >= 4


def test_simulate_pod_terminal_app_anchor_matches_ground_truth_event_time_exactly():
    app_logs, _, _, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=1,
    )
    app_log_timestamps = {row["timestamp"] for row in app_logs}
    for gt in ground_truth:
        assert gt["event_time"] in app_log_timestamps


def test_simulate_pod_terminal_k8s_event_matches_ground_truth_event_time():
    _, _, events, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=2,
    )
    event_timestamps = {row["timestamp"] for row in events}
    for gt in ground_truth:
        if gt["category"] == "CPU_OVERLOAD_RISK":
            continue
        assert gt["event_time"] in event_timestamps


def test_simulate_pod_metrics_use_exact_cadence_independent_of_app_logs():
    _, metrics, _, _ = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=120.0, num_episodes=0, seed=3,
        metric_interval_s=15.0,
    )
    expected = [
        (datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
        for s in range(0, 120, 15)
    ]
    assert [row["timestamp"] for row in metrics] == expected


def test_simulate_pod_each_non_cpu_episode_has_expected_warning_reason():
    _, _, events, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=5,
    )
    expected_reason = {
        "OOM_KILL_RISK": "Killing",
        "CRASH_LOOP_RISK": "BackOff",
        "PROBE_FAILURE_RISK": "Unhealthy",
    }
    for gt in ground_truth:
        if gt["category"] == "CPU_OVERLOAD_RISK":
            continue
        reason = expected_reason[gt["category"]]
        matches = [
            row for row in events
            if row["reason"] == reason
            and gt["precursor_start"] <= row["timestamp"] <= gt["event_time"]
        ]
        assert matches, f"expected a {reason} event for {gt['category']} episode"


def test_simulate_pod_cpu_overload_episode_has_no_warning_event_in_its_window():
    _, _, events, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=5,
    )
    for gt in ground_truth:
        if gt["category"] != "CPU_OVERLOAD_RISK":
            continue
        overlapping_warnings = [
            row for row in events
            if row["type"] == "Warning" and gt["precursor_start"] <= row["timestamp"] <= gt["event_time"]
        ]
        assert overlapping_warnings == []


def test_simulate_pod_precursor_buildup_is_stronger_than_matched_normal_window():
    # stronger bar than "at least one WARN/ERROR exists" — compares each
    # precursor window's signal rate against an equal-length window of
    # normal traffic immediately preceding it
    app_logs, _, _, ground_truth = simulate_pod(
        "checkout-service-01", "prod", PROFILES[0], sim_duration_s=7200.0, num_episodes=4, seed=6,
    )
    logs_sorted = sorted(app_logs, key=lambda r: r["timestamp"])

    def warn_error_rate(rows):
        if not rows:
            return 0.0
        return sum(1 for r in rows if r["log_level"] in ("WARN", "ERROR")) / len(rows)

    def timeout_rate(rows):
        if not rows:
            return 0.0
        keywords = ("timeout", "starved", "cpu pressure")
        return sum(1 for r in rows if any(k in r["message"] for k in keywords)) / len(rows)

    checked_any = False
    for gt in ground_truth:
        precursor_window = [
            r for r in logs_sorted
            if gt["precursor_start"] <= r["timestamp"] < gt["event_time"]
        ]
        assert precursor_window, f"expected precursor rows for {gt['category']}"

        precursor_start_dt = datetime.fromisoformat(gt["precursor_start"].replace("Z", "+00:00"))
        event_dt = datetime.fromisoformat(gt["event_time"].replace("Z", "+00:00"))
        precursor_duration_s = (event_dt - precursor_start_dt).total_seconds()
        matched_normal_start = (precursor_start_dt - timedelta(seconds=precursor_duration_s)).isoformat().replace("+00:00", "Z")
        matched_normal_window = [
            r for r in logs_sorted
            if matched_normal_start <= r["timestamp"] < gt["precursor_start"]
        ]

        if gt["category"] == "CPU_OVERLOAD_RISK":
            assert timeout_rate(precursor_window) > timeout_rate(matched_normal_window)
        else:
            assert warn_error_rate(precursor_window) > warn_error_rate(matched_normal_window)
        checked_any = True
    assert checked_any


def test_build_pods_uses_profile_naming_and_namespace_rotation():
    profiles = [{
        "name": "svc", "namespaces": ["prod", "staging"], "replica_count": 3,
    }]
    pods = build_pods(profiles)
    assert [p[0] for p in pods] == ["svc-00", "svc-01", "svc-02"]
    assert [p[1] for p in pods] == ["prod", "staging", "prod"]
    assert pods[0][2] is profiles[0]


def test_write_csv_creates_file_with_header_and_rows(tmp_path):
    path = tmp_path / "sub" / "out.csv"
    write_csv(str(path), [{"a": 1, "b": 2}, {"a": 3, "b": 4}], ["a", "b"])
    content = path.read_text(encoding="utf-8").splitlines()
    assert content[0] == "a,b"
    assert content[1] == "1,2"
    assert content[2] == "3,4"


def test_write_csv_writes_header_only_for_empty_rows(tmp_path):
    path = tmp_path / "empty.csv"
    write_csv(str(path), [], ["a", "b"])
    content = path.read_text(encoding="utf-8").splitlines()
    assert content == ["a,b"]


def test_run_generation_covers_all_profiles_and_categories():
    # sim_hours=2 keeps episode segments safely above the
    # precursor_max_s+recovery_s=1020s floor for 4 episodes/pod
    result = run_generation(sim_hours=2.0, episodes_per_pod=4, seed=7)
    assert set(result.keys()) == {"app_logs", "metrics", "k8s_events", "ground_truth"}
    assert len(result["app_logs"]) > 0
    profiles_seen = {row["profile"] for row in result["ground_truth"]}
    assert profiles_seen == {p["name"] for p in PROFILES}
    categories_seen = {row["category"] for row in result["ground_truth"]}
    assert categories_seen == set(CATEGORIES)


def test_run_generation_can_isolate_blind_profile():
    result = run_generation(
        sim_hours=2.0,
        episodes_per_pod=4,
        seed=20260726,
        profiles=[BLIND_SEARCH_INDEXER_PROFILE],
    )
    assert {
        row["profile"] for row in result["ground_truth"]
    } == {"search-indexer"}
    assert {
        row["category"] for row in result["ground_truth"]
    } == set(CATEGORIES)


def test_run_generation_is_deterministic_for_same_seed():
    result_a = run_generation(sim_hours=2.0, episodes_per_pod=4, seed=11)
    result_b = run_generation(sim_hours=2.0, episodes_per_pod=4, seed=11)
    assert result_a == result_b


def test_run_generation_different_seed_changes_values_but_not_coverage():
    result_a = run_generation(sim_hours=2.0, episodes_per_pod=4, seed=11)
    result_b = run_generation(sim_hours=2.0, episodes_per_pod=4, seed=12)
    assert result_a != result_b
    # schema keys identical
    assert result_a["app_logs"][0].keys() == result_b["app_logs"][0].keys()
    # profile and category coverage identical regardless of seed
    profiles_a = {row["profile"] for row in result_a["ground_truth"]}
    profiles_b = {row["profile"] for row in result_b["ground_truth"]}
    assert profiles_a == profiles_b == {p["name"] for p in PROFILES}
    categories_a = {row["category"] for row in result_a["ground_truth"]}
    categories_b = {row["category"] for row in result_b["ground_truth"]}
    assert categories_a == categories_b == set(CATEGORIES)


def test_parse_args_rejects_non_positive_sim_hours():
    with pytest.raises(SystemExit):
        parse_args(["--sim-hours", "0"])


def test_parse_args_rejects_negative_episodes_per_pod():
    with pytest.raises(SystemExit):
        parse_args(["--episodes-per-pod", "-1"])


def test_main_writes_four_csv_files_with_latency_in_metrics(tmp_path, monkeypatch):
    out_dir = tmp_path / "synthetic"
    monkeypatch.setattr(sys, "argv", [
        "generate_synthetic_logs.py",
        "--out-dir", str(out_dir),
        "--sim-hours", "1",
        "--episodes-per-pod", "0",
        "--seed", "3",
    ])
    main()
    for name in ("app_logs.csv", "metrics.csv", "k8s_events.csv", "ground_truth_episodes.csv"):
        file_path = out_dir / name
        assert file_path.exists()
        assert file_path.stat().st_size > 0

    metrics_header = (out_dir / "metrics.csv").read_text(encoding="utf-8").splitlines()[0]
    assert metrics_header == (
        "timestamp,pod_name,namespace,cpu_millicores,cpu_limit_millicores,"
        "memory_bytes,memory_limit_bytes,latency_ms,profile"
    )
