import random

import pytest

from generate_synthetic_logs import (
    CATEGORIES,
    PROFILES,
    schedule_episodes,
    phase_at_time,
    precursor_progress,
    interpolate_ramp,
    compute_metrics,
    schedule_restart_attempts,
    restart_count_at,
)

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
    assert metrics["cpu_millicores"] == pytest.approx(100)  # unaffected


def test_compute_metrics_oom_event_hits_near_limit():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("event", "OOM_KILL_RISK", ep, 200.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(512 * 1024 * 1024 * 0.99)


def test_compute_metrics_cpu_overload_precursor_ramps_cpu_and_latency():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "CPU_OVERLOAD_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["cpu_millicores"] == pytest.approx(292.5)  # 100 -> 500*0.97=485, midpoint
    assert metrics["latency_ms"] == pytest.approx(375.0)  # 150 -> 150*4=600, midpoint


def test_compute_metrics_probe_failure_precursor_ramps_latency_only():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "PROBE_FAILURE_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["latency_ms"] == pytest.approx(675.0)  # 150 -> 150*8=1200, midpoint
    assert metrics["memory_bytes"] == pytest.approx(200 * 1024 * 1024)  # unaffected


def test_compute_metrics_crash_loop_precursor_does_not_ramp_resource_metrics():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("precursor", "CRASH_LOOP_RISK", ep, 150.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(200 * 1024 * 1024)
    assert metrics["cpu_millicores"] == pytest.approx(100)
    assert metrics["latency_ms"] == pytest.approx(150)


def test_compute_metrics_recovery_phase_returns_to_baseline():
    ep = {"precursor_start_s": 100.0, "event_time_s": 200.0}
    metrics = compute_metrics("recovery", "OOM_KILL_RISK", ep, 210.0, CHECKOUT_PROFILE, ZeroRNG())
    assert metrics["memory_bytes"] == pytest.approx(200 * 1024 * 1024)


def test_schedule_restart_attempts_doubles_backoff_until_capped():
    ep = {"precursor_start_s": 0.0, "event_time_s": 500.0}
    attempts = schedule_restart_attempts(ep)
    assert attempts == [0.0, 10.0, 30.0, 70.0, 150.0, 310.0]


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
