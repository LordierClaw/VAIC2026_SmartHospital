import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

from backend.ai_us2.cli import _subgroup_policy_degradation, run_all
from backend.ai_us2.research import calibration_bins


CONFIG = Path("backend/ai_us2/configs/demo_4h.yaml")


def test_calibration_bins_have_research_columns() -> None:
    frame = pd.DataFrame({"ready_when_called": [1, 1, 0, 0, 1]})
    pred = pd.DataFrame({"ready_probability": [0.05, 0.25, 0.45, 0.75, 0.95]})

    bins = calibration_bins(frame, pred, bin_count=5)

    assert {"bin", "n", "mean_predicted_ready", "observed_ready_rate", "abs_gap"} <= set(bins.columns)
    assert int(bins["n"].sum()) == 5


def test_run_all_writes_policy_ablation_feature_and_subgroup_artifacts(tmp_path: Path) -> None:
    run_dir = run_all(CONFIG, artifact_root=tmp_path, reduced=True)

    summary = json.loads((run_dir / "metrics/summary.json").read_text())
    policy = json.loads((run_dir / "metrics/policy_metrics.json").read_text())
    ablations = pd.read_csv(run_dir / "metrics/ablation_metrics.csv")
    subgroup = pd.read_csv(run_dir / "metrics/subgroup_metrics.csv")
    importance = pd.read_csv(run_dir / "metrics/feature_importance.csv")

    assert policy["completion_reduction"] != 0.0
    assert summary["worst_subgroup_p90_degradation"] <= 0.05
    assert {"policy_name", "completion_reduction", "hospital_wait_reduction"} <= set(policy)
    assert set(ablations["experiment"]).issuperset({"full", "without_behavior", "without_projected_load"})
    assert {"group_column", "group_value", "n", "p90_completion_min", "current_heuristic_p90_completion_min", "relative_p90_degradation_vs_current"} <= set(subgroup.columns)
    assert {"feature", "importance"} <= set(importance.columns)


def test_notebook_script_show_required_evaluation_sections(tmp_path: Path) -> None:
    notebook_path = tmp_path / "us2_ai_research_evaluation.ipynb"

    subprocess.run(
        [
            sys.executable,
            "scripts/build_us2_ai_research_notebook.py",
            "--config",
            str(CONFIG),
            "--artifact-root",
            str(tmp_path / "artifacts"),
            "--reduced",
            "--output",
            str(notebook_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    source = "\n".join("".join(cell.get("source", [])) for cell in notebook["cells"])
    assert "synthetic_demo_only=true" in source
    assert "Cách đọc notebook này" in source
    assert "Điều kết quả này nói với mình" in source
    assert "Temporal Split And Locked Test Guard" in source
    assert "Calibration And Brier Skill" in source
    assert "Ablation Study" in source
    assert "Feature Importance" in source
    assert "Conclusion" in source


def test_subgroup_gate_compares_model_policy_against_current_heuristic() -> None:
    rows = 60
    current = pd.DataFrame({
        "scenario_name": ["NORMAL"] * rows,
        "mobility_band": ["slow"] * rows,
        "appointment_source": ["scheduled"] * rows,
        "completion_time_min": [100.0] * rows,
    })
    improved = current.copy()
    improved["completion_time_min"] = [90.0] * rows
    degraded = current.copy()
    degraded["completion_time_min"] = [110.0] * rows

    assert _subgroup_policy_degradation(current, improved) == 0.0
    assert _subgroup_policy_degradation(current, degraded) > 0.05
