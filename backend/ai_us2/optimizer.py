from __future__ import annotations

import time

import pandas as pd

from .contracts import AllocationResult

READINESS_PROBABILITY_FLOOR = 0.55


def allocate_next_destinations(
    candidates: pd.DataFrame,
    timeout_ms: int,
    policy: str = "model",
    readiness_probability_floor: float = READINESS_PROBABILITY_FLOOR,
) -> AllocationResult:
    started = time.perf_counter()
    try:
        result = _assign(candidates, policy_name=policy, readiness_probability_floor=readiness_probability_floor)
        result.elapsed_ms = (time.perf_counter() - started) * 1000
        if result.elapsed_ms > timeout_ms:
            return greedy_fallback(candidates, readiness_probability_floor=readiness_probability_floor)
        return result
    except Exception:
        return greedy_fallback(candidates, readiness_probability_floor=readiness_probability_floor)


def greedy_fallback(candidates: pd.DataFrame, readiness_probability_floor: float = READINESS_PROBABILITY_FLOOR) -> AllocationResult:
    started = time.perf_counter()
    result = _assign(candidates, policy_name="workload_ahead_fallback", fallback=True, readiness_probability_floor=readiness_probability_floor)
    result.elapsed_ms = (time.perf_counter() - started) * 1000
    return result


def _assign(candidates: pd.DataFrame, policy_name: str, fallback: bool = False, readiness_probability_floor: float = READINESS_PROBABILITY_FLOOR) -> AllocationResult:
    if candidates.empty:
        return AllocationResult(assignments=[], solver_status="empty", policy_name=policy_name)
    frame = candidates.copy()
    frame["eligible"] = frame.get("eligible", True).astype(bool)
    frame["capacity"] = pd.to_numeric(frame.get("capacity", 0), errors="coerce").fillna(0).astype(int)
    frame = frame[frame["eligible"] & (frame["capacity"] > 0)]
    capacities = frame.groupby("resource_id")["capacity"].max().to_dict()
    frame["score_value"] = _score(frame, fallback)
    frame = frame.sort_values(["priority", "patient_id", "score_value"], ascending=[False, True, True])
    assignments: list[dict] = []
    for patient_id, group in frame.groupby("patient_id", sort=False):
        ready_probability = pd.to_numeric(group.get("ready_probability", pd.Series([1.0])), errors="coerce").fillna(1.0).max()
        if ready_probability < readiness_probability_floor:
            assignments.append({"patient_id": patient_id, "action": "WAIT_RETURN", "reason": "low_readiness"})
            continue
        chosen = None
        for row in group.itertuples(index=False):
            resource_id = row.resource_id
            if capacities.get(resource_id, 0) > 0:
                chosen = row
                capacities[resource_id] -= 1
                break
        if chosen is None:
            assignments.append({"patient_id": patient_id, "action": "NO_ELIGIBLE_RESOURCE"})
        else:
            assignments.append({
                "patient_id": patient_id,
                "resource_id": chosen.resource_id,
                "action": "ASSIGN",
                "score": float(chosen.score_value),
            })
    return AllocationResult(assignments=assignments, hard_violations=_hard_violations(assignments, candidates), solver_status="feasible", policy_name=policy_name)


def _score(frame: pd.DataFrame, fallback: bool) -> pd.Series:
    wait = pd.to_numeric(frame.get("wait_p90", 0), errors="coerce").fillna(0)
    travel = pd.to_numeric(frame.get("travel_p90", 0), errors="coerce").fillna(0)
    workload = pd.to_numeric(frame.get("workload_after", frame.get("workload_ahead", 0)), errors="coerce").fillna(0)
    readiness_penalty = (1 - pd.to_numeric(frame.get("ready_probability", 1), errors="coerce").fillna(1)) * 100
    if fallback:
        return workload + travel + readiness_penalty
    return (
        0.40 * wait
        + 0.15 * travel
        + 0.10 * workload
        + 0.10 * _num(frame, "projected_congestion", 0)
        + 0.05 * _num(frame, "replan_penalty", 0)
        + 0.05 * _num(frame, "underestimation_risk", 0)
    )


def _num(frame: pd.DataFrame, column: str, default: float) -> pd.Series:
    return pd.to_numeric(frame.get(column, pd.Series(default, index=frame.index)), errors="coerce").fillna(default)


def _hard_violations(assignments: list[dict], original: pd.DataFrame) -> int:
    assigned = pd.DataFrame([row for row in assignments if row.get("action") == "ASSIGN"])
    if assigned.empty:
        return 0
    violations = 0
    if not assigned["patient_id"].is_unique:
        violations += int(assigned["patient_id"].duplicated().sum())
    capacity = original.groupby("resource_id")["capacity"].max()
    used = assigned.groupby("resource_id").size()
    violations += int((used > capacity.reindex(used.index).fillna(0)).sum())
    eligible = original.set_index(["patient_id", "resource_id"])["eligible"].to_dict()
    violations += sum(not bool(eligible.get((row["patient_id"], row["resource_id"]), False)) for row in assignments if row.get("action") == "ASSIGN")
    return violations
