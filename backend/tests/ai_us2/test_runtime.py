import json
from pathlib import Path

from backend.ai_us2.runtime import clear_runtime_cache, score_destination_groups


def _accepted_run(root: Path, status: str = "ACCEPTED") -> Path:
    run_dir = root / "run"
    (run_dir / "models").mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"final_status": status, "model_family": "statistical_fallback", "synthetic_demo_only": True}),
        encoding="utf-8",
    )
    (run_dir / "models/model_bundle.json").write_text(
        json.dumps({"model_family": "statistical_fallback", "feature_names": ["workload_ahead_min", "active_server_count", "travel_p90"]}),
        encoding="utf-8",
    )
    return run_dir


def _groups() -> list[dict]:
    return [
        {"room_id": 1, "queue_wait_min": 3, "travel_min": 1, "score": 4, "tasks": [{"estimated_wait_min": 5}]},
        {"room_id": 2, "queue_wait_min": 20, "travel_min": 1, "score": 21, "tasks": [{"estimated_wait_min": 8}]},
    ]


def test_runtime_uses_accepted_model_artifact(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("US2_AI_RUN_DIR", str(_accepted_run(tmp_path)))
    monkeypatch.delenv("US2_AI_ENABLED", raising=False)
    clear_runtime_cache()

    scored = score_destination_groups(_groups())

    assert {group["recommendation_source"] for group in scored} == {"model"}
    assert {group["model_family"] for group in scored} == {"statistical_fallback"}
    assert all("ai_wait_p50_min" in group and "ai_wait_p90_min" in group for group in scored)


def test_runtime_falls_back_when_disabled_or_not_accepted(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("US2_AI_RUN_DIR", str(_accepted_run(tmp_path, status="REJECTED")))
    monkeypatch.setenv("US2_AI_ENABLED", "1")
    clear_runtime_cache()
    assert {group["recommendation_source"] for group in score_destination_groups(_groups())} == {"heuristic_fallback"}

    monkeypatch.setenv("US2_AI_ENABLED", "0")
    clear_runtime_cache()
    assert {group["recommendation_source"] for group in score_destination_groups(_groups())} == {"heuristic_fallback"}
