from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

WEIGHTS = {
    "patient_flow": 30,
    "eta_calibration": 20,
    "readiness": 15,
    "resource_balance": 15,
    "stability": 10,
    "resilience_slo": 10,
}


@dataclass
class GateResult:
    passed: bool
    failures: list[str] = field(default_factory=list)


def evaluate_hard_gates(metrics: dict[str, float], config: Any | None = None) -> GateResult:
    gates = getattr(config, "release_gates", config)
    max_unknown_gap_ratio = getattr(gates, "max_unknown_gap_ratio", 0.02)
    min_wait_mae_skill = getattr(gates, "min_wait_mae_skill", 0.05)
    p90_coverage_min = getattr(gates, "p90_coverage_min", 0.85)
    p90_coverage_max = getattr(gates, "p90_coverage_max", 0.95)
    min_ready_brier_skill = getattr(gates, "min_ready_brier_skill", 0.0)
    min_completion_reduction = getattr(gates, "min_completion_reduction", 0.05)
    max_subgroup_p90_degradation = getattr(gates, "max_subgroup_p90_degradation", 0.05)
    max_hard_violations = getattr(gates, "max_hard_violations", 0)
    max_batch_p95_ms = getattr(gates, "max_batch_p95_ms", 500)
    failures: list[str] = []
    checks = [
        ("hard_violations", metrics.get("hard_violations", 0) > max_hard_violations),
        ("future_leakage_violations", metrics.get("future_leakage_violations", 0) > 0),
        ("critical_scenario_failures", metrics.get("critical_scenario_failures", 0) > 0),
        ("unknown_gap_ratio", metrics.get("unknown_gap_ratio", 0) > max_unknown_gap_ratio),
        ("completion_reduction", metrics.get("completion_reduction", float("-inf")) < min_completion_reduction),
        ("wait_mae_skill", metrics.get("wait_mae_skill", float("-inf")) < min_wait_mae_skill),
        ("p90_coverage", not (p90_coverage_min <= metrics.get("p90_coverage", float("-inf")) <= p90_coverage_max)),
        ("ready_brier_skill", metrics.get("ready_brier_skill", float("-inf")) < min_ready_brier_skill),
        ("worst_subgroup_p90_degradation", metrics.get("worst_subgroup_p90_degradation", 0) > max_subgroup_p90_degradation),
        ("batch_p95_ms", metrics.get("batch_p95_ms", 0) > max_batch_p95_ms),
        ("solver_success_rate", metrics.get("solver_success_rate", 1.0) < 0.999),
        ("locked_test_used_for_tuning", bool(metrics.get("locked_test_used_for_tuning", False))),
    ]
    for name, failed in checks:
        if failed:
            failures.append(name)
    return GateResult(passed=not failures, failures=failures)


def compute_us2_ovs(metrics: dict[str, float], gates: GateResult, targets: dict[str, float] | None = None) -> dict[str, object]:
    del targets
    components = {
        "patient_flow": _avg(_skill(metrics.get("completion_reduction", 0), 0.10), _skill(metrics.get("hospital_wait_reduction", 0), 0.10)),
        "eta_calibration": _avg(_skill(metrics.get("wait_mae_skill", 0), 0.15), _coverage_score(metrics.get("p90_coverage", 0.0))),
        "readiness": _avg(_skill(metrics.get("ready_brier_skill", 0), 0.10), _skill(metrics.get("missed_call_reduction", 0), 0.10)),
        "resource_balance": _avg(_skill(metrics.get("workload_cv_reduction", 0), 0.10), _skill(metrics.get("overtime_reduction", 0), 0.05)),
        "stability": max(0.0, 100.0 * (1 - metrics.get("recommendation_churn", 0.0))),
        "resilience_slo": _avg(max(0.0, 100.0 * (1 - metrics.get("incident_recovery_p95_ms", 1000.0) / 1000.0)), max(0.0, 100.0 * (1 - metrics.get("batch_p95_ms", 500.0) / 500.0))),
    }
    score = sum(components[name] * weight / 100 for name, weight in WEIGHTS.items())
    return {
        "status": "ACCEPTED" if gates.passed else "REJECTED",
        "score": round(max(0.0, min(100.0, score)), 4),
        "weights": WEIGHTS.copy(),
        "component_scores": {k: round(v, 4) for k, v in components.items()},
        "gate_failures": gates.failures,
    }


def _skill(value: float, target: float) -> float:
    return max(0.0, min(100.0, 100.0 * value / target))


def _coverage_score(coverage: float) -> float:
    return max(0.0, 100.0 - abs(0.90 - coverage) * 500)


def _avg(*values: float) -> float:
    return sum(values) / len(values)
