from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from .models import load_model_bundle

ACCEPTED_STATUSES = {"ACCEPTED", "PASSED"}


def clear_runtime_cache() -> None:
    _load_runtime.cache_clear()


def score_destination_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bundle = _load_runtime(os.getenv("US2_AI_RUN_DIR", ""), os.getenv("US2_AI_ENABLED", "1"))
    if bundle is None:
        return _heuristic(groups)
    try:
        predictions = bundle.predict(_features(groups))
        scored: list[dict[str, Any]] = []
        for index, group in enumerate(groups):
            row = dict(group)
            wait_p50 = float(predictions.iloc[index]["wait_p50"])
            wait_p90 = float(predictions.iloc[index]["wait_p90"])
            ready = max(0.0, min(1.0, float(predictions.iloc[index]["ready_probability"])))
            travel = float(group.get("travel_min") or 0)
            row["heuristic_score"] = float(group.get("score", 0))
            row["ai_wait_p50_min"] = round(wait_p50, 1)
            row["ai_wait_p90_min"] = round(wait_p90, 1)
            row["ready_probability"] = round(ready, 3)
            row["model_family"] = bundle.model_family
            row["recommendation_source"] = "model"
            row["score"] = round(0.65 * wait_p90 + 0.20 * travel + 20.0 * (1.0 - ready), 3)
            scored.append(row)
        return scored
    except Exception:
        return _heuristic(groups)


@lru_cache(maxsize=4)
def _load_runtime(run_dir: str, enabled: str):
    if enabled.lower() in {"0", "false", "no", "off"} or not run_dir:
        return None
    root = Path(run_dir)
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("final_status") not in ACCEPTED_STATUSES:
            return None
        return load_model_bundle(root / "models")
    except Exception:
        return None


def _features(groups: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for group in groups:
        tasks = group.get("tasks") or []
        rows.append({
            "workload_ahead_min": float(group.get("queue_wait_min") or 0),
            "active_server_count": 1.0,
            "travel_p90": float(group.get("travel_min") or 0),
            "service_group_count": max(1, len(tasks)),
            "expected_work_units": sum(float(task.get("estimated_wait_min") or 10) for task in tasks) / 10.0,
            "mobility_band": "NORMAL",
            "readiness_state": "READY_IN_QUEUE",
            "explicit_return_delay_min": 0.0,
            "appointment_source": "demo",
            "specialty": "unknown",
            "shift": "runtime",
            "incident_regime": "NORMAL",
        })
    return pd.DataFrame(rows)


def _heuristic(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    scored = []
    for group in groups:
        row = dict(group)
        score = float(group.get("score", 0))
        wait = float(group.get("queue_wait_min") or 0)
        row["heuristic_score"] = score
        row["ai_wait_p50_min"] = wait
        row["ai_wait_p90_min"] = wait
        row["ready_probability"] = 1.0
        row["model_family"] = "heuristic"
        row["recommendation_source"] = "heuristic_fallback"
        row["score"] = score
        scored.append(row)
    return scored
