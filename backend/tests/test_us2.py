from __future__ import annotations

import csv
import json
import math
import random
import sys
from pathlib import Path

import pytest


BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from ai.us2.optimizer import Candidate, optimize_route, travel_minutes
from ai.us2.runtime import RouteRecommender
from ai.us2.simulator import generate


def room(room_id: int, floor: str = "1", zone: str = "A") -> dict[str, object]:
    return {"id": room_id, "code": f"R-{room_id}", "floor": floor, "zone": zone}


def test_optimizer_prioritizes_long_running_result_and_is_deterministic():
    slow_result = Candidate(1, room(1), 2, 4, 5, 7, 60, 75)
    quick_result = Candidate(2, room(2), 2, 4, 5, 7, 5, 8)
    first = optimize_route([quick_result, slow_result], room(9), draws=512)
    second = optimize_route([quick_result, slow_result], room(9), draws=512)
    assert first == second
    assert first["route_room_ids"] == [1, 2]
    assert first["hard_constraint_violations"] == 0
    assert first["completion_p90_min"] >= first["completion_p50_min"]
    assert first == optimize_route([slow_result, quick_result], room(9), draws=512)


def test_optimizer_greedy_fallback_keeps_every_candidate_once():
    candidates = [Candidate(index, room(index, str(1 + index % 4), chr(65 + index % 3)), 2 + index, 4 + index, 5, 7, 10 + index, 16 + index) for index in range(1, 10)]
    result = optimize_route(candidates, room(99), draws=32)
    assert result["optimizer"] == "bounded_local_search"
    assert sorted(result["route_room_ids"]) == list(range(1, 10))
    assert result["objective"] <= result["initial_objective"]
    assert result["local_search_improvement"] >= 0


def test_optimizer_uses_bounded_solver_for_seven_rooms_to_protect_online_latency():
    candidates = [Candidate(index, room(index), 2, 4, 5, 7, 10 + index, 16 + index) for index in range(1, 8)]
    result = optimize_route(candidates, room(99), draws=256)
    assert result["optimizer"] == "bounded_local_search"
    assert result["simulation_draws"] == 32
    assert sorted(result["route_room_ids"]) == list(range(1, 8))


def test_optimizer_enforces_clinical_pathway_precedence():
    preparation = Candidate(1, room(1), 20, 25, 5, 7, 5, 8)
    dependent_scan = Candidate(2, room(2), 0, 2, 5, 7, 80, 90, must_follow_room_ids=(1,))
    result = optimize_route([dependent_scan, preparation], room(99), draws=64)
    assert result["route_room_ids"] == [1, 2]
    assert result["constraint_status"] == "feasible"
    assert result["hard_constraint_violations"] == 0


def test_optimizer_fails_closed_on_cyclic_or_unknown_precedence():
    cycle = [
        Candidate(1, room(1), 1, 2, 3, 4, 5, 6, must_follow_room_ids=(2,)),
        Candidate(2, room(2), 1, 2, 3, 4, 5, 6, must_follow_room_ids=(1,)),
    ]
    unknown = [Candidate(1, room(1), 1, 2, 3, 4, 5, 6, must_follow_room_ids=(999,))]
    for candidates in (cycle, unknown):
        result = optimize_route(candidates, room(99), draws=16)
        assert result["route_room_ids"] == []
        assert result["constraint_status"] == "infeasible"
        assert result["constraint_reason"] == "PRECEDENCE_INFEASIBLE"
        assert result["hard_constraint_violations"] == 0


def test_mobility_multiplier_increases_inter_floor_travel_but_not_same_room():
    origin = room(1, "1", "A")
    destination = room(2, "4", "B")
    assert travel_minutes(origin, destination) == 11
    assert travel_minutes(origin, destination, 1.6) == 18
    assert travel_minutes(origin, origin, 1.6) == 0


@pytest.mark.parametrize(
    ("candidates", "kwargs"),
    [
        ([Candidate(1, room(1), 1, 2, 3, 4, 5, 6), Candidate(1, room(1), 1, 2, 3, 4, 5, 6)], {}),
        ([Candidate(1, room(1), math.nan, 2, 3, 4, 5, 6)], {}),
        ([Candidate(1, room(1), 3, 2, 3, 4, 5, 6)], {}),
        ([Candidate(1, room(1), 1, 2, 3, 4, 5, 6)], {"draws": 0}),
        ([Candidate(1, room(1), 1, 2, 3, 4, 5, 6)], {"mobility_multiplier": .5}),
    ],
)
def test_optimizer_rejects_malformed_inputs(candidates, kwargs):
    with pytest.raises(ValueError):
        optimize_route(candidates, room(99), **kwargs)


def test_optimizer_randomized_invariants_across_special_cases():
    rng = random.Random(20260718)
    for _ in range(50):
        count = rng.randint(1, 5)
        candidates = []
        for room_id in range(1, count + 1):
            wait_p50 = rng.uniform(0, 120)
            service_p50 = rng.uniform(1, 45)
            tat_p50 = rng.uniform(0, 180)
            candidates.append(Candidate(
                room_id, room(room_id, str(rng.randint(1, 5)), rng.choice(("A", "B", "C"))),
                wait_p50, wait_p50 + rng.uniform(0, 30),
                service_p50, service_p50 + rng.uniform(0, 15),
                tat_p50, tat_p50 + rng.uniform(0, 60),
            ))
        shuffled = list(candidates)
        rng.shuffle(shuffled)
        first = optimize_route(candidates, room(99), draws=16)
        second = optimize_route(shuffled, room(99), draws=16)
        assert first == second
        assert sorted(first["route_room_ids"]) == list(range(1, count + 1))
        assert first["completion_p90_min"] >= first["completion_p50_min"] >= 0
        assert first["hard_constraint_violations"] == 0


def test_runtime_skips_ineligible_group_and_returns_empty_route_when_none_is_eligible(tmp_path):
    recommender = RouteRecommender(tmp_path / "missing")
    eligible = {"room_id": 1, "room": room(1), "status": "queued", "eligible": True, "queue_wait_min": 8, "travel_min": 2, "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "CBC"}]}
    unavailable = {"room_id": 2, "room": room(2), "status": "queued", "eligible": False, "queue_wait_min": 1, "travel_min": 0, "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "XRAY"}]}
    assert recommender.recommend([eligible, unavailable], room(9))["route_room_ids"] == [1]
    assert recommender.recommend([unavailable], room(9))["route_room_ids"] == []


def test_runtime_uses_safe_heuristic_for_invalid_snapshot_without_disabling_loaded_predictor(tmp_path):
    recommender = RouteRecommender(tmp_path / "missing")
    group = {"room_id": 1, "room": room(1), "status": "queued", "queue_wait_min": float("nan"), "travel_min": 2, "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "CBC"}]}
    result = recommender.recommend([group], room(9))
    assert result["source"] == "heuristic"
    assert result["fallback_reason"] == "FEATURE_SNAPSHOT_INVALID"
    assert result["group_predictions"][1]["predicted_wait_p50_min"] == 0


def test_runtime_fails_safe_for_invalid_mobility_profile(tmp_path):
    recommender = RouteRecommender(tmp_path / "missing")
    group = {"room_id": 1, "room": room(1), "status": "queued", "queue_wait_min": 5, "travel_min": 2, "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "CBC"}]}
    result = recommender.recommend([group], room(9), mobility_multiplier=float("nan"))
    assert result["source"] == "heuristic"
    assert result["fallback_reason"] == "MOBILITY_PROFILE_INVALID"
    assert result["route_room_ids"] == [1]


def test_runtime_rejects_inactive_and_incompatible_manifests(tmp_path):
    for name, manifest in (("inactive", {"active": False, "feature_version": "us2-route-features-v3"}), ("mismatch", {"active": True, "feature_version": "wrong"})):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        recommender = RouteRecommender(directory)
        assert recommender.predictor.source == "heuristic"
        assert recommender.fallback_reason in {"MODEL_OFFLINE_GATE_FAILED", "FEATURE_VERSION_MISMATCH"}


def test_transient_predictor_failure_uses_one_request_fallback_without_mutating_predictor(tmp_path):
    class FailingPredictor:
        source = "model"
        model_version = "test-failure"

        def predict(self, _feature):
            raise RuntimeError("temporary inference failure")

    recommender = RouteRecommender(tmp_path / "missing")
    failing = FailingPredictor()
    recommender.predictor = failing  # type: ignore[assignment]
    group = {"room_id": 1, "room": room(1), "status": "queued", "queue_wait_min": 10, "travel_min": 2, "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "CBC"}]}
    result = recommender.recommend([group], room(9))
    assert result["source"] == "heuristic"
    assert result["fallback_reason"] == "INFERENCE_FAILED"
    assert recommender.predictor is failing


def test_runtime_falls_back_without_artifact(tmp_path):
    recommender = RouteRecommender(tmp_path / "missing")
    group = {
        "room_id": 1, "room": room(1), "status": "queued", "queue_wait_min": 10, "travel_min": 2,
        "avg_service_min": 7, "max_tat_min": 20, "tasks": [{"service_code": "CBC"}],
    }
    result = recommender.recommend([group], room(9))
    assert result["source"] == "heuristic"
    assert result["fallback_reason"] == "MODEL_ARTIFACT_UNAVAILABLE"
    assert result["route_room_ids"] == [1]
    assert result["group_predictions"][1]["predicted_wait_p50_min"] == 10


def test_simulator_emits_point_in_time_training_rows(tmp_path):
    output = tmp_path / "candidates.csv"
    assert generate(output, days=12, decisions_per_day=10, seed=7) >= 240
    with output.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len({row["prediction_time"][:10] for row in rows}) == 12
    assert all(row["decision_id"] for row in rows)
    assert all(float(row["actual_wait_min"]) >= 0 for row in rows)
    assert all(row["service_codes"] and row["room_code"] for row in rows)
    by_decision: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        by_decision.setdefault(row["decision_id"], []).append(row)
    assert all(2 <= len(items) <= 4 for items in by_decision.values())
    assert all(len({item["room_code"] for item in items}) == len(items) for items in by_decision.values())
