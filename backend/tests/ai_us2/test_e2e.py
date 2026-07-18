import json
from pathlib import Path

import pytest

from backend.ai_us2.cli import unlock_test
from backend.ai_us2.cli import run_all


def test_reduced_pipeline_writes_complete_artifact_tree(tmp_path: Path) -> None:
    artifact_dir = run_all(
        Path("backend/ai_us2/configs/demo_4h.yaml"),
        artifact_root=tmp_path,
        reduced=True,
        unlock_test=False,
    )
    assert (artifact_dir / "manifest.json").exists()
    assert (artifact_dir / "data/events.parquet").exists()
    assert (artifact_dir / "data/snapshots.parquet").exists()
    assert (artifact_dir / "data/labels.parquet").exists()
    assert (artifact_dir / "metrics/us2_ovs.json").exists()
    assert (artifact_dir / "reports/us2_evaluation.md").exists()
    manifest = json.loads((artifact_dir / "manifest.json").read_text())
    assert manifest["synthetic_demo_only"] is True
    assert manifest["locked_test_opened"] is False
    assert manifest["final_evaluation_split"] == "validation"
    assert manifest["split_rows"]["train"]["labels"] > manifest["split_rows"]["validation"]["labels"]
    assert manifest["champion"] in {"catboost_optimizer", "workload_ahead_optimizer", "current_heuristic"}


def test_unlock_test_evaluates_locked_split_and_refuses_second_open(tmp_path: Path) -> None:
    config = Path("backend/ai_us2/configs/demo_4h.yaml")
    artifact_dir = run_all(config, artifact_root=tmp_path, reduced=True, unlock_test=False)
    unlock_test(config, artifact_dir)
    manifest = json.loads((artifact_dir / "manifest.json").read_text())
    assert manifest["locked_test_opened"] is True
    assert manifest["final_evaluation_split"] == "locked_test"
    assert (artifact_dir / "data/locked_test_events.parquet").exists()
    assert (artifact_dir / "data/locked_test_snapshots.parquet").exists()
    assert (artifact_dir / "data/locked_test_labels.parquet").exists()
    assert (artifact_dir / "metrics/locked_test_summary.json").exists()
    with pytest.raises(PermissionError, match="already opened"):
        unlock_test(config, artifact_dir)
