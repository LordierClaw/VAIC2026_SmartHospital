import numpy as np

from backend.ai_us2.metrics import interval_coverage, weighted_interval_score
from backend.ai_us2.scoring import compute_us2_ovs, evaluate_hard_gates


def test_interval_metrics_reward_calibrated_narrow_forecast() -> None:
    y = np.array([10.0, 20.0, 30.0])
    p10 = np.array([8.0, 18.0, 28.0])
    p50 = np.array([10.0, 20.0, 30.0])
    p90 = np.array([12.0, 22.0, 32.0])
    assert interval_coverage(y, p10, p90) == 1.0
    assert weighted_interval_score(y, p10, p50, p90).mean() >= 0


def test_hard_violation_rejects_run_even_with_high_score() -> None:
    metrics = {
        "hard_violations": 1,
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": 0.0,
        "batch_p95_ms": 100.0,
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
    }
    gates = evaluate_hard_gates(metrics)
    result = compute_us2_ovs(metrics={**metrics, "completion_reduction": 0.5}, gates=gates)
    assert gates.passed is False
    assert result["status"] == "REJECTED"


def test_score_has_exact_weight_total() -> None:
    metrics = {
        "hard_violations": 0,
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": 0.01,
        "batch_p95_ms": 200.0,
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
        "completion_reduction": 0.10,
        "hospital_wait_reduction": 0.10,
        "wait_mae_skill": 0.15,
        "p90_coverage": 0.90,
        "ready_brier_skill": 0.10,
        "missed_call_reduction": 0.10,
        "workload_cv_reduction": 0.10,
        "overtime_reduction": 0.05,
        "recommendation_churn": 0.05,
        "incident_recovery_p95_ms": 300.0,
    }
    gates = evaluate_hard_gates(metrics)
    result = compute_us2_ovs(metrics, gates)
    assert gates.passed is True
    assert 0 <= result["score"] <= 100
    assert sum(result["weights"].values()) == 100


def test_configured_release_minimums_are_hard_gates() -> None:
    metrics = {
        "hard_violations": 0,
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": 0.0,
        "batch_p95_ms": 100.0,
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
        "completion_reduction": 0.0,
        "wait_mae_skill": 0.0,
        "p90_coverage": 0.50,
        "ready_brier_skill": -0.1,
    }
    gates = evaluate_hard_gates(metrics)
    assert gates.passed is False
    assert {"completion_reduction", "wait_mae_skill", "p90_coverage", "ready_brier_skill"} <= set(gates.failures)
