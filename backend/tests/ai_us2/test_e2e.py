import json
from pathlib import Path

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
    assert manifest["champion"] in {"catboost_optimizer", "workload_ahead_optimizer", "current_heuristic"}
