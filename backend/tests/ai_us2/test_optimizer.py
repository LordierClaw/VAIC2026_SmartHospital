import time

import pandas as pd
import pytest

from backend.ai_us2.optimizer import allocate_next_destinations, greedy_fallback


def _candidates() -> pd.DataFrame:
    return pd.DataFrame([
        {"patient_id": "p1", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 5.0, "travel_p90": 2.0, "ready_probability": 0.95, "workload_after": 20.0, "priority": 1},
        {"patient_id": "p1", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 8.0, "travel_p90": 2.0, "ready_probability": 0.95, "workload_after": 10.0, "priority": 1},
        {"patient_id": "p2", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 4.0, "travel_p90": 2.0, "ready_probability": 0.90, "workload_after": 22.0, "priority": 1},
        {"patient_id": "p2", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 10.0, "travel_p90": 2.0, "ready_probability": 0.90, "workload_after": 12.0, "priority": 1},
        {"patient_id": "p3", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 1.0, "travel_p90": 1.0, "ready_probability": 0.20, "workload_after": 15.0, "priority": 1},
        {"patient_id": "p3", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 3.0, "travel_p90": 1.0, "ready_probability": 0.20, "workload_after": 8.0, "priority": 1},
    ])


def test_assignment_respects_capacity_and_one_choice_per_patient() -> None:
    result = allocate_next_destinations(_candidates(), timeout_ms=400)
    assigned = pd.DataFrame(result.assignments)
    assert assigned["patient_id"].is_unique
    assert (assigned.groupby("resource_id").size() <= 1).all()
    assert result.hard_violations == 0


def test_model_policy_does_not_fallback_when_optional_score_columns_are_missing() -> None:
    result = allocate_next_destinations(_candidates(), timeout_ms=400)

    assert result.policy_name == "model"


def test_low_readiness_patient_is_not_forced_into_immediate_capacity() -> None:
    result = allocate_next_destinations(_candidates(), timeout_ms=400)
    by_patient = {row["patient_id"]: row for row in result.assignments}
    assert by_patient["p3"]["action"] in {"WAIT_RETURN", "REMIND_AND_REEVALUATE"}


def test_readiness_floor_is_configurable() -> None:
    candidates = _candidates()
    candidates.loc[candidates.patient_id == "p1", "ready_probability"] = 0.7
    result = allocate_next_destinations(candidates, timeout_ms=400, readiness_probability_floor=0.8)
    by_patient = {row["patient_id"]: row for row in result.assignments}
    assert by_patient["p1"]["action"] == "WAIT_RETURN"


def test_ineligible_candidate_is_never_selected() -> None:
    candidates = _candidates()
    candidates.loc[(candidates.patient_id == "p1") & (candidates.resource_id == "LAB-A"), "eligible"] = False
    result = allocate_next_destinations(candidates, timeout_ms=400)
    selected = {(x["patient_id"], x.get("resource_id")) for x in result.assignments}
    assert ("p1", "LAB-A") not in selected


def test_fallback_always_returns_a_safe_result() -> None:
    result = greedy_fallback(_candidates())
    assert result.hard_violations == 0
    assert result.policy_name == "workload_ahead_fallback"


@pytest.mark.performance
def test_100_patient_batch_smoke_under_500ms() -> None:
    rows = []
    for patient in range(100):
        for candidate in range(8):
            rows.append({
                "patient_id": f"p{patient}",
                "resource_id": f"R{candidate}",
                "eligible": True,
                "capacity": 20,
                "wait_p90": float(candidate + patient % 5),
                "travel_p90": float(candidate % 3),
                "ready_probability": 0.9,
                "workload_after": float(candidate * 2),
                "priority": patient % 3,
            })
    start = time.perf_counter()
    result = allocate_next_destinations(pd.DataFrame(rows), timeout_ms=400)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert elapsed_ms < 500
    assert result.hard_violations == 0
