import json
from pathlib import Path

import pytest
import pandas as pd

from backend.ai_us2.cli import unlock_test, _training_frame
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


def test_training_frame_features_do_not_come_from_label_targets() -> None:
    snapshots = pd.DataFrame({
        "encounter_id": ["enc-1"],
        "workload_ahead_min": [12.0],
        "staff_capacity": [2.0],
        "mobility_band": ["FAST"],
        "readiness_state": ["READY_IN_QUEUE"],
        "explicit_return_delay_min": [3.0],
        "travel_p90": [7.0],
        "service_group_count": [4],
        "expected_work_units": [5.0],
        "incident_regime": ["NORMAL"],
        "appointment_source": ["appointment"],
        "specialty": ["general"],
        "shift": ["morning"],
    })
    labels = pd.DataFrame({
        "encounter_id": ["enc-1"],
        "queue_wait_if_ready_min": [99.0],
        "patient_ready_delay_min": [88.0],
        "ready_when_called": [1],
        "hospital_caused_wait_min": [777.0],
        "service_duration_min": [666.0],
        "active_travel_min": [555.0],
        "scenario_name": ["LABEL_ONLY"],
        "appointment_source": ["LABEL_ONLY"],
        "specialty": ["LABEL_ONLY"],
        "shift": ["LABEL_ONLY"],
        "label_available": [True],
    })
    frame = _training_frame(snapshots, labels)
    assert frame.loc[0, "workload_ahead_min"] == 12.0
    assert frame.loc[0, "active_server_count"] == 2.0
    assert frame.loc[0, "explicit_return_delay_min"] == 3.0
    assert frame.loc[0, "travel_p90"] == 7.0
    assert frame.loc[0, "appointment_source"] == "appointment"
    assert frame.loc[0, "specialty"] == "general"
    assert frame.loc[0, "shift"] == "morning"
    assert "active_travel_min" not in frame.columns
    assert frame.loc[0, "scenario_name"] != "LABEL_ONLY"
    assert frame.loc[0, "queue_wait_if_ready_min"] == 99.0
