from __future__ import annotations

import hashlib
import itertools
import math
import random
from dataclasses import dataclass
from statistics import fmean
from typing import Any


@dataclass(frozen=True)
class Candidate:
    room_id: int
    room: dict[str, Any]
    wait_p50: float
    wait_p90: float
    service_p50: float
    service_p90: float
    tat_p50: float
    tat_p90: float
    must_follow_room_ids: tuple[int, ...] = ()


def _floor(room: dict[str, Any]) -> int:
    digits = "".join(character for character in str(room.get("floor", "1")) if character.isdigit())
    return int(digits or 1)


def travel_minutes(
    origin: dict[str, Any] | None, destination: dict[str, Any], mobility_multiplier: float = 1.0,
) -> int:
    if not origin:
        return 0
    base = 3 * abs(_floor(origin) - _floor(destination)) + (2 if origin.get("zone") != destination.get("zone") else 0)
    return int(math.ceil(base * mobility_multiplier))


def _sample_quantiles(seed: int, p50: float, p90: float) -> float:
    """Sample a non-negative approximation matching the supplied median and p90."""
    spread = max(0.5, (p90 - p50) / 1.281551565545)
    # Common random numbers make comparisons between two route orders fair and reproducible.
    value = random.Random(seed).gauss(max(0.0, p50), spread)
    return max(0.0, value)


def _scenario_samples(candidates: list[Candidate], seed_base: int, draws: int) -> list[dict[int, tuple[float, float, float]]]:
    scenarios: list[dict[int, tuple[float, float, float]]] = []
    for draw_index in range(draws):
        scenario: dict[int, tuple[float, float, float]] = {}
        for candidate in candidates:
            prefix = f"{seed_base}:{draw_index}:{candidate.room_id}"
            scenario[candidate.room_id] = (
                _sample_quantiles(int(hashlib.sha256(f"{prefix}:wait".encode()).hexdigest()[:12], 16), candidate.wait_p50, candidate.wait_p90),
                _sample_quantiles(int(hashlib.sha256(f"{prefix}:service".encode()).hexdigest()[:12], 16), candidate.service_p50, candidate.service_p90),
                _sample_quantiles(int(hashlib.sha256(f"{prefix}:tat".encode()).hexdigest()[:12], 16), candidate.tat_p50, candidate.tat_p90),
            )
        scenarios.append(scenario)
    return scenarios


def _route_samples(
    route: tuple[Candidate, ...],
    current_room: dict[str, Any] | None,
    scenarios: list[dict[int, tuple[float, float, float]]],
    mobility_multiplier: float,
) -> tuple[list[float], float]:
    completions: list[float] = []
    total_travel = 0.0
    previous = current_room
    for candidate in route:
        total_travel += travel_minutes(previous, candidate.room, mobility_multiplier)
        previous = candidate.room
    for scenario in scenarios:
        clock = 0.0
        results_ready: list[float] = []
        previous = current_room
        for candidate in route:
            clock += travel_minutes(previous, candidate.room, mobility_multiplier)
            wait, service, tat = scenario[candidate.room_id]
            clock += wait + service
            results_ready.append(clock + tat)
            previous = candidate.room
        completions.append(max([clock, *results_ready]))
    return completions, total_travel


def _route_is_feasible(route: tuple[Candidate, ...]) -> bool:
    position = {candidate.room_id: index for index, candidate in enumerate(route)}
    return all(
        dependency in position and position[dependency] < position[candidate.room_id]
        for candidate in route
        for dependency in candidate.must_follow_room_ids
    )


def _greedy_route(
    candidates: list[Candidate], current_room: dict[str, Any] | None, mobility_multiplier: float,
) -> tuple[Candidate, ...] | None:
    remaining = {candidate.room_id: candidate for candidate in candidates}
    resolved: set[int] = set()
    route: list[Candidate] = []
    previous = current_room
    while remaining:
        available = [
            candidate for candidate in remaining.values()
            if set(candidate.must_follow_room_ids) <= resolved
        ]
        if not available:
            return None
        selected = min(
            available,
            key=lambda item: (
                item.wait_p90 + item.service_p90 + 0.2 * travel_minutes(previous, item.room, mobility_multiplier),
                -item.tat_p90,
                item.room_id,
            ),
        )
        route.append(selected)
        resolved.add(selected.room_id)
        remaining.pop(selected.room_id)
        previous = selected.room
    return tuple(route)


def _bounded_local_routes(base: tuple[Candidate, ...], limit: int = 64) -> list[tuple[Candidate, ...]]:
    """Generate deterministic one-insertion neighbors without unbounded online search."""
    routes = [base]
    seen = {tuple(candidate.room_id for candidate in base)}
    for source_index in range(len(base)):
        for target_index in range(len(base)):
            if source_index == target_index:
                continue
            candidate_route = list(base)
            moved = candidate_route.pop(source_index)
            candidate_route.insert(target_index, moved)
            route = tuple(candidate_route)
            key = tuple(candidate.room_id for candidate in route)
            if key not in seen and _route_is_feasible(route):
                seen.add(key)
                routes.append(route)
                if len(routes) >= limit:
                    return routes
    return routes


def _validate_inputs(candidates: list[Candidate], draws: int, mobility_multiplier: float) -> None:
    if draws <= 0:
        raise ValueError("draws must be positive")
    if not math.isfinite(mobility_multiplier) or mobility_multiplier < 1:
        raise ValueError("mobility_multiplier must be finite and at least 1")
    room_ids = [candidate.room_id for candidate in candidates]
    if len(room_ids) != len(set(room_ids)):
        raise ValueError("candidate room IDs must be unique")
    for candidate in candidates:
        quantiles = (
            candidate.wait_p50, candidate.wait_p90, candidate.service_p50,
            candidate.service_p90, candidate.tat_p50, candidate.tat_p90,
        )
        if not all(math.isfinite(value) and value >= 0 for value in quantiles):
            raise ValueError("candidate quantiles must be finite and non-negative")
        if candidate.wait_p90 < candidate.wait_p50 or candidate.service_p90 < candidate.service_p50 or candidate.tat_p90 < candidate.tat_p50:
            raise ValueError("candidate p90 values must not be below p50")


def optimize_route(
    candidates: list[Candidate],
    current_room: dict[str, Any] | None,
    *,
    draws: int = 256,
    max_exact_candidates: int = 6,
    mobility_multiplier: float = 1.0,
) -> dict[str, Any]:
    _validate_inputs(candidates, draws, mobility_multiplier)
    if not candidates:
        return {
            "route_room_ids": [], "completion_p50_min": 0, "completion_p90_min": 0, "objective": 0.0,
            "optimizer": "none", "simulation_draws": 0, "hard_constraint_violations": 0,
            "constraint_status": "feasible",
        }
    canonical_candidates = sorted(candidates, key=lambda item: item.room_id)
    # Exact enumeration grows factorially; retain enough uncertainty samples without violating online SLO.
    draw_budget = {5: 128, 6: 64, 7: 32, 8: 16}
    effective_draws = min(draws, draw_budget.get(len(canonical_candidates), 16 if len(canonical_candidates) > 8 else draws))
    if len(canonical_candidates) <= max_exact_candidates:
        routes = (
            route for route in itertools.permutations(canonical_candidates)
            if _route_is_feasible(route)
        )
        optimizer = "exhaustive"
    else:
        # A precedence-aware seed plus bounded insertion search avoids factorial growth online.
        greedy = _greedy_route(canonical_candidates, current_room, mobility_multiplier)
        routes = [] if greedy is None else _bounded_local_routes(greedy)
        optimizer = "bounded_local_search"
    best: dict[str, Any] | None = None
    initial_objective: float | None = None
    stable_key = ",".join(str(item.room_id) for item in canonical_candidates)
    seed_base = int(hashlib.sha256(stable_key.encode()).hexdigest()[:12], 16)
    scenarios = _scenario_samples(canonical_candidates, seed_base, effective_draws)
    for route_index, route in enumerate(routes):
        samples, total_travel = _route_samples(tuple(route), current_room, scenarios, mobility_multiplier)
        ordered = sorted(samples)
        p50 = ordered[min(len(ordered) - 1, math.floor(0.50 * len(ordered)))]
        p90_index = min(len(ordered) - 1, math.floor(0.90 * len(ordered)))
        p90 = ordered[p90_index]
        tail = ordered[p90_index:]
        cvar90 = fmean(tail) if tail else p90
        objective = fmean(samples) + 0.5 * cvar90 + 0.2 * total_travel
        result = {
            "route_room_ids": [item.room_id for item in route],
            "completion_p50_min": int(round(p50)),
            "completion_p90_min": int(round(p90)),
            "objective": round(objective, 3),
            "optimizer": optimizer,
            "simulation_draws": effective_draws,
            "hard_constraint_violations": 0,
            "constraint_status": "feasible",
        }
        if optimizer == "bounded_local_search" and route_index == 0:
            initial_objective = result["objective"]
        if best is None or (result["objective"], result["route_room_ids"]) < (best["objective"], best["route_room_ids"]):
            best = result
    if best is None:
        return {
            "route_room_ids": [], "completion_p50_min": 0, "completion_p90_min": 0, "objective": 0.0,
            "optimizer": "infeasible_constraints", "simulation_draws": effective_draws,
            "hard_constraint_violations": 0, "constraint_status": "infeasible",
            "constraint_reason": "PRECEDENCE_INFEASIBLE",
        }
    if initial_objective is not None:
        best["initial_objective"] = initial_objective
        best["local_search_improvement"] = round(max(0.0, initial_objective - best["objective"]), 3)
    return best
