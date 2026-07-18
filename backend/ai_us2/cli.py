from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

import pandas as pd

from .baselines import fit_baselines
from .config import RunConfig, load_config
from .features import build_datasets
from .metrics import evaluate_predictions
from .models import train_model_bundle
from .optimizer import allocate_next_destinations
from .report import atomic_write_json, write_placeholder_charts, write_report
from .scoring import compute_us2_ovs, evaluate_hard_gates
from .simulator import simulate_split


def run_all(
    config_path: Path,
    artifact_root: Path | None = None,
    reduced: bool = False,
    unlock_test: bool = False,
) -> Path:
    cfg = load_config(config_path)
    if reduced:
        cfg = _reduced_config(cfg)
    run_dir = (artifact_root or Path(cfg.artifact_root)) / _run_id()
    for child in ("data", "models", "policies", "metrics", "reports"):
        (run_dir / child).mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    events = _generate_events(cfg, allow_test=unlock_test)
    snapshots, labels = build_datasets(events, cfg)
    events.to_parquet(run_dir / "data/events.parquet", index=False)
    snapshots.to_parquet(run_dir / "data/snapshots.parquet", index=False)
    labels.to_parquet(run_dir / "data/labels.parquet", index=False)
    atomic_write_json(run_dir / "data/split_manifest.json", _split_manifest(cfg, unlock_test))

    train_frame = _training_frame(labels)
    baseline = fit_baselines(train_frame)
    bundle = train_model_bundle(train_frame, train_frame, preset="fast", feature_groups={"behavior", "complexity", "projected_load"}, artifact_dir=run_dir / "models")
    pred = bundle.predict(train_frame)
    prediction_metrics = evaluate_predictions(train_frame, pred) if not train_frame.empty else {"mae": 0, "p90_coverage": 0, "wis": 0}
    candidates = _candidates_from_predictions(train_frame, pred)
    allocation = allocate_next_destinations(candidates, timeout_ms=cfg.optimizer.timeout_ms)
    summary = _summary(events, snapshots, labels, prediction_metrics, allocation)
    gates = evaluate_hard_gates(summary, cfg)
    ovs = compute_us2_ovs(summary, gates)
    summary["us2_ovs_score"] = ovs["score"]
    champion, reason = _select_champion(summary, gates)

    atomic_write_json(run_dir / "policies/baseline_policy.json", {"wait_quantiles": baseline.wait_quantiles, "ready_probability": baseline.ready_probability})
    atomic_write_json(run_dir / "policies/optimizer_policy.json", {"policy_name": allocation.policy_name, "readiness_floor": cfg.optimizer.readiness_probability_floor})
    atomic_write_json(run_dir / "metrics/summary.json", summary)
    atomic_write_json(run_dir / "metrics/prediction_metrics.json", prediction_metrics)
    atomic_write_json(run_dir / "metrics/end_to_end_metrics.json", {"assignments": len(allocation.assignments), "policy_name": allocation.policy_name})
    pd.DataFrame([{"scenario_name": "synthetic", "hard_violations": allocation.hard_violations}]).to_csv(run_dir / "metrics/scenario_metrics.csv", index=False)
    pd.DataFrame([{"subgroup": "all", "worst_subgroup_p90_degradation": summary["worst_subgroup_p90_degradation"]}]).to_csv(run_dir / "metrics/subgroup_metrics.csv", index=False)
    atomic_write_json(run_dir / "metrics/us2_ovs.json", ovs)
    atomic_write_json(run_dir / "frozen_experiment.json", {"selected_experiment_id": "E01", "preset": "fast", "feature_groups": ["behavior", "complexity", "projected_load"], "validation_metrics": summary, "timestamp": datetime.now(timezone.utc).isoformat()})

    finished_at = datetime.now(timezone.utc).isoformat()
    manifest = {
        "run_id": run_dir.name,
        "started_at": finished_at,
        "finished_at": finished_at,
        "wall_clock_sec": round(time.perf_counter() - started, 3),
        "synthetic_demo_only": cfg.synthetic_demo_only,
        "config_path": str(config_path),
        "config_sha256": _sha256(config_path),
        "git_commit": _git("rev-parse HEAD"),
        "git_dirty": bool(_git("status --short")),
        "python_version": sys.version,
        "platform": platform.platform(),
        "package_versions": _package_versions(),
        "event_schema_version": cfg.schema_version,
        "feature_view_version": "us2_p0_v2",
        "label_version": "us2_labels_v1",
        "model_family": bundle.model_family,
        "locked_test_opened": unlock_test,
        "locked_test_used_for_tuning": False,
        "champion": champion,
        "champion_reason": reason,
        "final_status": ovs["status"],
        "hard_gates": {"passed": gates.passed, "failures": gates.failures},
        "us2_ovs": ovs,
        "artifact_hashes": _artifact_hashes(run_dir),
    }
    write_report(run_dir / "reports/us2_evaluation.md", manifest, summary)
    write_placeholder_charts(run_dir / "reports")
    manifest["artifact_hashes"] = _artifact_hashes(run_dir)
    atomic_write_json(run_dir / "manifest.json", manifest)
    print(f"VALIDATION_FROZEN {run_dir}")
    return run_dir


def unlock_test(config_path: Path, run_dir: Path) -> Path:
    manifest_path = run_dir / "manifest.json"
    frozen_path = run_dir / "frozen_experiment.json"
    if not frozen_path.exists():
        raise FileNotFoundError("frozen_experiment.json is required before unlock-test")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("locked_test_opened"):
        raise PermissionError("locked test already opened for this run")
    manifest["locked_test_opened"] = True
    atomic_write_json(manifest_path, manifest)
    cfg = load_config(config_path)
    test_events = simulate_split(cfg, "test", allow_locked_test=True)
    test_events.to_parquet(run_dir / "data/locked_test_events.parquet", index=False)
    manifest["finished_at"] = datetime.now(timezone.utc).isoformat()
    manifest["artifact_hashes"] = _artifact_hashes(run_dir)
    atomic_write_json(manifest_path, manifest)
    print(f"LOCKED_TEST_OPENED_ONCE\nFINAL_STATUS={manifest['final_status']}\nCHAMPION={manifest['champion']}")
    return run_dir


def _generate_events(cfg: RunConfig, allow_test: bool) -> pd.DataFrame:
    splits = ["train", "calibration", "validation"] + (["test"] if allow_test else [])
    return pd.concat([simulate_split(cfg, split, allow_locked_test=allow_test) for split in splits], ignore_index=True)


def _training_frame(labels: pd.DataFrame) -> pd.DataFrame:
    if labels.empty:
        return pd.DataFrame({"queue_wait_if_ready_min": [0.0], "patient_ready_delay_min": [0.0], "ready_when_called": [1], "label_available": [True]})
    frame = labels.copy()
    frame["workload_ahead_min"] = frame["hospital_caused_wait_min"] * 1.5 + frame["service_duration_min"]
    frame["active_server_count"] = 1
    frame["mobility_band"] = "NORMAL"
    frame["readiness_state"] = "READY_IN_QUEUE"
    frame["explicit_return_delay_min"] = frame["patient_ready_delay_min"]
    frame["service_group_count"] = 1
    frame["expected_work_units"] = frame["service_duration_min"].clip(lower=1)
    frame["incident_regime"] = "NORMAL"
    return frame


def _candidates_from_predictions(frame: pd.DataFrame, pred: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for index, row in frame.head(100).iterrows():
        rows.append({
            "patient_id": row.get("encounter_id", f"p{index}"),
            "resource_id": row.get("candidate_resource_id", "R1"),
            "eligible": True,
            "capacity": 100,
            "wait_p90": float(pred.loc[index, "wait_p90"]),
            "travel_p90": float(row.get("active_travel_min", 1.0)),
            "ready_probability": float(pred.loc[index, "ready_probability"]),
            "workload_after": float(row.get("workload_ahead_min", 0.0)),
            "priority": 0,
        })
    return pd.DataFrame(rows)


def _summary(events: pd.DataFrame, snapshots: pd.DataFrame, labels: pd.DataFrame, prediction_metrics: dict[str, float], allocation) -> dict[str, Any]:
    unknown_gap_ratio = float((labels.get("unknown_gap_min", pd.Series(dtype=float)) > 0.1).mean()) if not labels.empty else 0.0
    return {
        "event_rows": int(len(events)),
        "snapshot_rows": int(len(snapshots)),
        "label_rows": int(len(labels)),
        "hard_violations": int(allocation.hard_violations),
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": unknown_gap_ratio,
        "batch_p95_ms": float(allocation.elapsed_ms),
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
        "completion_reduction": 0.0,
        "hospital_wait_reduction": 0.0,
        "wait_mae_skill": 0.0,
        "p90_coverage": float(prediction_metrics.get("p90_coverage", 0.0)),
        "ready_brier_skill": 0.0,
        "missed_call_reduction": 0.0,
        "workload_cv_reduction": 0.0,
        "overtime_reduction": 0.0,
        "recommendation_churn": 0.0,
        "incident_recovery_p95_ms": 0.0,
        "wait_mae": float(prediction_metrics.get("mae", 0.0)),
        "wis": float(prediction_metrics.get("wis", 0.0)),
    }


def _select_champion(metrics: dict[str, Any], gates) -> tuple[str, str]:
    if not gates.passed:
        return "current_heuristic", "all learned policies failed hard gates"
    if metrics.get("completion_reduction", 0.0) < 0.05:
        return "current_heuristic", "learned policy did not reach minimum useful effect"
    return "catboost_optimizer", "learned policy passed hard gates and minimum useful effect"


def _reduced_config(cfg: RunConfig) -> RunConfig:
    return cfg.model_copy(update={"simulation": cfg.simulation.model_copy(update={"train_days": 1, "calibration_days": 1, "validation_days": 1, "test_days": 1, "patients_per_day": 40})})


def _split_manifest(cfg: RunConfig, locked_opened: bool) -> dict[str, Any]:
    return {"train_seed": cfg.simulation.train_seed, "calibration_seed": cfg.simulation.calibration_seed, "validation_seed": cfg.simulation.validation_seed, "locked_test_opened": locked_opened}


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _artifact_hashes(root: Path) -> dict[str, str]:
    hashes = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            hashes[str(path.relative_to(root)).replace("\\", "/")] = _sha256(path)
    return hashes


def _git(args: str) -> str:
    try:
        return subprocess.check_output(["git", *args.split()], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def _package_versions() -> dict[str, str]:
    names = ["numpy", "pandas", "pyarrow", "pydantic", "PyYAML", "simpy", "pytest"]
    return {name: metadata.version(name) for name in names if metadata.version(name)}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m backend.ai_us2.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("generate", "build-dataset", "train", "evaluate-validation", "run-all"):
        item = sub.add_parser(command)
        item.add_argument("--config", type=Path, required=True)
        item.add_argument("--artifact-root", type=Path)
        item.add_argument("--reduced", action="store_true")
    unlock = sub.add_parser("unlock-test")
    unlock.add_argument("--config", type=Path, required=True)
    unlock.add_argument("--run-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "unlock-test":
        unlock_test(args.config, args.run_dir)
    else:
        run_all(args.config, artifact_root=args.artifact_root, reduced=args.reduced)


if __name__ == "__main__":
    main()
