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

from .baselines import BaselineBundle, fit_baselines
from .config import RunConfig, load_config
from .features import build_datasets
from .metrics import evaluate_policy, evaluate_predictions
from .models import ModelBundle, train_model_bundle
from .optimizer import allocate_next_destinations
from .report import atomic_write_json, write_placeholder_charts, write_report
from .research import ablation_metrics, calibration_bins, policy_proxy_outcomes, scenario_metrics, subgroup_metrics, write_research_charts
from .scoring import compute_us2_ovs, evaluate_hard_gates
from .simulator import simulate_split

EVALUATION_SCENARIOS = {"NORMAL", "BEHAVIOR", "INCIDENT"}


def run_all(
    config_path: Path,
    artifact_root: Path | None = None,
    reduced: bool = False,
    unlock_test: bool = False,
) -> Path:
    del unlock_test
    cfg = load_config(config_path)
    if reduced:
        cfg = _reduced_config(cfg)
    run_dir = (artifact_root or Path(cfg.artifact_root)) / _run_id()
    for child in ("data", "models", "policies", "metrics", "reports"):
        (run_dir / child).mkdir(parents=True, exist_ok=True)

    start_dt = datetime.now(timezone.utc)
    started = time.perf_counter()
    split_data = {split: _build_split(cfg, split) for split in ("train", "calibration", "validation")}
    _write_combined_data(run_dir, split_data)
    atomic_write_json(run_dir / "data/split_manifest.json", _split_manifest(cfg, False))

    train_frame = _training_frame(split_data["train"]["snapshots"], split_data["train"]["labels"])
    calibration_frame = _training_frame(split_data["calibration"]["snapshots"], split_data["calibration"]["labels"])
    validation_frame = _training_frame(split_data["validation"]["snapshots"], split_data["validation"]["labels"])
    baseline = fit_baselines(train_frame)
    bundle = train_model_bundle(
        train_frame,
        calibration_frame,
        preset="fast",
        feature_groups={"behavior", "complexity", "projected_load"},
        artifact_dir=run_dir / "models",
    )
    evaluation = _evaluate_split("validation", split_data["validation"], validation_frame, bundle, baseline, cfg, train_frame, calibration_frame)
    _write_evaluation_artifacts(run_dir, evaluation, prefix="")
    atomic_write_json(run_dir / "policies/baseline_policy.json", {"wait_quantiles": baseline.wait_quantiles, "ready_probability": baseline.ready_probability})
    atomic_write_json(run_dir / "policies/optimizer_policy.json", {"policy_name": evaluation["allocation"].policy_name, "readiness_floor": cfg.optimizer.readiness_probability_floor})
    atomic_write_json(run_dir / "frozen_experiment.json", {
        "selected_experiment_id": "E01",
        "preset": "fast",
        "feature_groups": ["behavior", "complexity", "projected_load"],
        "validation_metrics": evaluation["summary"],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    })

    manifest = _manifest(
        cfg=cfg,
        config_path=config_path,
        run_dir=run_dir,
        started_at=start_dt,
        wall_clock_sec=round(time.perf_counter() - started, 3),
        reduced=reduced,
        split_rows=_split_rows(split_data),
        evaluation=evaluation,
        locked_test_opened=False,
        final_evaluation_split="validation",
    )
    write_report(run_dir / "reports/us2_evaluation.md", manifest, evaluation["summary"])
    write_placeholder_charts(run_dir / "reports")
    write_research_charts(run_dir)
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
    if _sha256(config_path) != manifest.get("config_sha256"):
        raise ValueError("config hash differs from frozen validation run")
    if _git("rev-parse HEAD") != manifest.get("git_commit"):
        raise ValueError("git commit differs from frozen validation run")
    manifest["locked_test_opened"] = True
    atomic_write_json(manifest_path, manifest)

    cfg = load_config(config_path)
    if manifest.get("reduced"):
        cfg = _reduced_config(cfg)
    train = _build_split(cfg, "train")
    calibration = _build_split(cfg, "calibration")
    locked = _build_split(cfg, "test", allow_locked_test=True)
    locked["events"].to_parquet(run_dir / "data/locked_test_events.parquet", index=False)
    locked["snapshots"].to_parquet(run_dir / "data/locked_test_snapshots.parquet", index=False)
    locked["labels"].to_parquet(run_dir / "data/locked_test_labels.parquet", index=False)

    train_frame = _training_frame(train["snapshots"], train["labels"])
    calibration_frame = _training_frame(calibration["snapshots"], calibration["labels"])
    locked_frame = _training_frame(locked["snapshots"], locked["labels"])
    baseline = fit_baselines(train_frame)
    bundle = train_model_bundle(train_frame, calibration_frame, preset="fast", feature_groups={"behavior", "complexity", "projected_load"})
    evaluation = _evaluate_split("locked_test", locked, locked_frame, bundle, baseline, cfg, train_frame, calibration_frame)
    _write_evaluation_artifacts(run_dir, evaluation, prefix="locked_test_")
    _write_evaluation_artifacts(run_dir, evaluation, prefix="")

    manifest.update({
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "locked_test_opened": True,
        "final_evaluation_split": "locked_test",
        "champion": evaluation["champion"],
        "champion_reason": evaluation["champion_reason"],
        "final_status": evaluation["ovs"]["status"],
        "hard_gates": {"passed": evaluation["gates"].passed, "failures": evaluation["gates"].failures},
        "us2_ovs": evaluation["ovs"],
    })
    write_report(run_dir / "reports/us2_evaluation.md", manifest, evaluation["summary"])
    write_research_charts(run_dir)
    manifest["artifact_hashes"] = _artifact_hashes(run_dir)
    atomic_write_json(manifest_path, manifest)
    print(f"LOCKED_TEST_OPENED_ONCE\nFINAL_STATUS={manifest['final_status']}\nCHAMPION={manifest['champion']}")
    return run_dir


def _build_split(cfg: RunConfig, split: str, allow_locked_test: bool = False) -> dict[str, pd.DataFrame]:
    events = simulate_split(cfg, split, allow_locked_test=allow_locked_test)
    snapshots, labels = build_datasets(events, cfg)
    return {"events": events, "snapshots": snapshots, "labels": labels}


def _write_combined_data(run_dir: Path, split_data: dict[str, dict[str, pd.DataFrame]]) -> None:
    for name in ("events", "snapshots", "labels"):
        pd.concat([split_data[split][name] for split in ("train", "calibration", "validation")], ignore_index=True).to_parquet(run_dir / f"data/{name}.parquet", index=False)


def _evaluate_split(
    split: str,
    data: dict[str, pd.DataFrame],
    frame: pd.DataFrame,
    bundle: ModelBundle,
    baseline: BaselineBundle,
    cfg: RunConfig,
    train_frame: pd.DataFrame,
    calibration_frame: pd.DataFrame,
) -> dict[str, Any]:
    pred = bundle.predict(frame)
    prediction_metrics = evaluate_predictions(frame, pred) if not frame.empty else {"mae": float("inf"), "p90_coverage": 0.0, "wis": float("inf")}
    baseline_pred = baseline.predict_wait(frame)
    baseline_metrics = evaluate_predictions(frame, baseline_pred) if not frame.empty else {"mae": float("inf")}
    baseline_mae = max(float(baseline_metrics["mae"]), 1e-9)
    prediction_metrics["wait_mae_skill"] = (baseline_mae - float(prediction_metrics["mae"])) / baseline_mae
    prediction_metrics["ready_brier_skill"] = _ready_brier_skill(frame, pred, train_frame)
    current_outcomes, model_outcomes = policy_proxy_outcomes(frame, pred, baseline_pred, cfg.optimizer.readiness_probability_floor)
    policy_metrics = evaluate_policy(model_outcomes, current_outcomes)
    candidates = _candidates_from_predictions(frame, pred)
    allocation = allocate_next_destinations(
        candidates,
        timeout_ms=cfg.optimizer.timeout_ms,
        readiness_probability_floor=cfg.optimizer.readiness_probability_floor,
    )
    policy_metrics["policy_name"] = allocation.policy_name
    summary = _summary(
        split,
        data["events"],
        data["snapshots"],
        data["labels"],
        prediction_metrics,
        policy_metrics,
        allocation,
        current_outcomes,
        model_outcomes,
    )
    gates = evaluate_hard_gates(summary, cfg)
    ovs = compute_us2_ovs(summary, gates)
    summary["us2_ovs_score"] = ovs["score"]
    champion, reason = _select_champion(summary, gates)
    return {
        "split": split,
        "prediction_metrics": prediction_metrics,
        "summary": summary,
        "policy_metrics": policy_metrics,
        "calibration_bins": calibration_bins(frame, pred),
        "scenario_metrics": scenario_metrics(frame, pred, baseline_pred),
        "subgroup_metrics": subgroup_metrics(model_outcomes, ["scenario_name", "mobility_band", "appointment_source"], current_outcomes),
        "ablation_metrics": ablation_metrics(train_frame, calibration_frame, frame, baseline),
        "feature_importance": bundle.feature_importance(),
        "allocation": allocation,
        "gates": gates,
        "ovs": ovs,
        "champion": champion,
        "champion_reason": reason,
        "model_family": bundle.model_family,
    }


def _write_evaluation_artifacts(run_dir: Path, evaluation: dict[str, Any], prefix: str) -> None:
    atomic_write_json(run_dir / f"metrics/{prefix}summary.json", evaluation["summary"])
    atomic_write_json(run_dir / f"metrics/{prefix}prediction_metrics.json", evaluation["prediction_metrics"])
    atomic_write_json(run_dir / f"metrics/{prefix}policy_metrics.json", evaluation["policy_metrics"])
    atomic_write_json(run_dir / f"metrics/{prefix}end_to_end_metrics.json", {"assignments": len(evaluation["allocation"].assignments), "policy_name": evaluation["allocation"].policy_name})
    atomic_write_json(run_dir / f"metrics/{prefix}us2_ovs.json", evaluation["ovs"])
    evaluation["calibration_bins"].to_csv(run_dir / f"metrics/{prefix}calibration_bins.csv", index=False)
    evaluation["scenario_metrics"].to_csv(run_dir / f"metrics/{prefix}scenario_metrics.csv", index=False)
    evaluation["subgroup_metrics"].to_csv(run_dir / f"metrics/{prefix}subgroup_metrics.csv", index=False)
    evaluation["ablation_metrics"].to_csv(run_dir / f"metrics/{prefix}ablation_metrics.csv", index=False)
    evaluation["feature_importance"].to_csv(run_dir / f"metrics/{prefix}feature_importance.csv", index=False)


def _training_frame(snapshots: pd.DataFrame, labels: pd.DataFrame) -> pd.DataFrame:
    if labels.empty:
        return pd.DataFrame({"queue_wait_if_ready_min": [0.0], "patient_ready_delay_min": [0.0], "ready_when_called": [1], "label_available": [True]})
    target_columns = [
        "encounter_id",
        "candidate_resource_id",
        "queue_wait_if_ready_min",
        "patient_ready_delay_min",
        "ready_when_called",
        "label_available",
        "service_duration_min",
    ]
    frame = labels[[column for column in target_columns if column in labels]].copy()
    safe_columns = [
        "encounter_id",
        "workload_ahead_min",
        "staff_capacity",
        "mobility_band",
        "readiness_state",
        "explicit_return_delay_min",
        "travel_p90",
        "service_group_count",
        "expected_work_units",
        "incident_regime",
        "appointment_source",
        "specialty",
        "shift",
    ]
    safe = snapshots[[column for column in safe_columns if column in snapshots]].drop_duplicates("encounter_id")
    frame = frame.merge(safe, on="encounter_id", how="left", suffixes=("", "_feature"))
    frame["scenario_name"] = frame.get("incident_regime", "NORMAL")
    frame["workload_ahead_min"] = pd.to_numeric(frame.get("workload_ahead_min", 0), errors="coerce").fillna(0.0)
    frame["active_server_count"] = pd.to_numeric(frame.get("staff_capacity", 1), errors="coerce").fillna(1.0).clip(lower=1)
    frame["readiness_state"] = frame.get("readiness_state", "READY_IN_QUEUE").fillna("READY_IN_QUEUE")
    frame["explicit_return_delay_min"] = pd.to_numeric(frame.get("explicit_return_delay_min", 0), errors="coerce").fillna(0.0)
    frame["travel_p90"] = pd.to_numeric(frame.get("travel_p90", 5), errors="coerce").fillna(5.0)
    frame["service_duration_min"] = pd.to_numeric(frame.get("service_duration_min", 0), errors="coerce").fillna(0.0)
    frame["service_group_count"] = pd.to_numeric(frame.get("service_group_count", 1), errors="coerce").fillna(1.0)
    frame["expected_work_units"] = pd.to_numeric(frame.get("expected_work_units", 1), errors="coerce").fillna(1.0)
    frame["incident_regime"] = frame.get("incident_regime", "NORMAL").fillna("NORMAL")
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
            "travel_p90": float(row.get("travel_p90", 5.0)),
            "ready_probability": float(pred.loc[index, "ready_probability"]),
            "workload_after": float(row.get("workload_ahead_min", 0.0)),
            "priority": 0,
        })
    return pd.DataFrame(rows)


def _summary(
    split: str,
    events: pd.DataFrame,
    snapshots: pd.DataFrame,
    labels: pd.DataFrame,
    prediction_metrics: dict[str, float],
    policy_metrics: dict[str, float],
    allocation,
    current_outcomes: pd.DataFrame,
    model_outcomes: pd.DataFrame,
) -> dict[str, Any]:
    unknown_gap_ratio = float((labels.get("unknown_gap_min", pd.Series(dtype=float)) > 0.1).mean()) if not labels.empty else 1.0
    scenario_counts = events["scenario_name"].dropna().value_counts().to_dict() if "scenario_name" in events else {}
    future_leakage = _future_leakage_violations(snapshots)
    solver_ok = allocation.solver_status in {"feasible", "empty"} and allocation.hard_violations == 0
    return {
        "evaluation_split": split,
        "event_rows": int(len(events)),
        "snapshot_rows": int(len(snapshots)),
        "label_rows": int(len(labels)),
        "scenario_counts": {str(k): int(v) for k, v in scenario_counts.items()},
        "hard_violations": int(allocation.hard_violations),
        "future_leakage_violations": int(future_leakage),
        "critical_scenario_failures": len(EVALUATION_SCENARIOS - set(scenario_counts)),
        "unknown_gap_ratio": unknown_gap_ratio,
        "batch_p95_ms": float(allocation.elapsed_ms),
        "solver_success_rate": 1.0 if solver_ok else 0.0,
        "worst_subgroup_p90_degradation": _subgroup_policy_degradation(current_outcomes, model_outcomes),
        "completion_reduction": float(policy_metrics.get("completion_reduction", 0.0)),
        "hospital_wait_reduction": float(policy_metrics.get("hospital_wait_reduction", 0.0)),
        "wait_mae_skill": float(prediction_metrics.get("wait_mae_skill", 0.0)),
        "p90_coverage": float(prediction_metrics.get("p90_coverage", 0.0)),
        "ready_brier_skill": float(prediction_metrics.get("ready_brier_skill", 0.0)),
        "missed_call_reduction": float(policy_metrics.get("missed_call_reduction", 0.0)),
        "workload_cv_reduction": float(policy_metrics.get("workload_cv_reduction", 0.0)),
        "overtime_reduction": 0.0,
        "recommendation_churn": 0.0,
        "incident_recovery_p95_ms": float(allocation.elapsed_ms),
        "wait_mae": float(prediction_metrics.get("mae", 0.0)),
        "wis": float(prediction_metrics.get("wis", 0.0)),
    }


def _ready_brier_skill(frame: pd.DataFrame, pred: pd.DataFrame, train_frame: pd.DataFrame) -> float:
    if frame.empty or "ready_when_called" not in frame:
        return 0.0
    y = pd.to_numeric(frame["ready_when_called"], errors="coerce").fillna(0.0)
    p = pd.to_numeric(pred["ready_probability"], errors="coerce").fillna(0.0)
    model_brier = float(((p - y) ** 2).mean())
    base_prob = float(pd.to_numeric(train_frame.get("ready_when_called", pd.Series([1.0])), errors="coerce").mean())
    baseline_brier = max(float(((base_prob - y) ** 2).mean()), 1e-9)
    return (baseline_brier - model_brier) / baseline_brier


def _future_leakage_violations(snapshots: pd.DataFrame) -> int:
    if snapshots.empty:
        return 0
    return int((pd.to_datetime(snapshots["max_feature_available_time"], utc=True) > pd.to_datetime(snapshots["prediction_time"], utc=True)).sum())


def _subgroup_policy_degradation(current_outcomes: pd.DataFrame, model_outcomes: pd.DataFrame) -> float:
    required = {"completion_time_min", "scenario_name", "mobility_band", "appointment_source"}
    if current_outcomes.empty or model_outcomes.empty or not required.issubset(current_outcomes.columns) or not required.issubset(model_outcomes.columns):
        return 1.0
    worst = 0.0
    for column in ("mobility_band", "appointment_source", "scenario_name"):
        for _, group in model_outcomes.groupby(column, dropna=False):
            if len(group) < 50:
                continue
            baseline = current_outcomes.loc[group.index]
            model_p90 = float(pd.to_numeric(group["completion_time_min"], errors="coerce").quantile(0.9))
            baseline_p90 = max(float(pd.to_numeric(baseline["completion_time_min"], errors="coerce").quantile(0.9)), 1e-9)
            worst = max(worst, (model_p90 - baseline_p90) / baseline_p90)
    return max(0.0, worst)


def _select_champion(metrics: dict[str, Any], gates) -> tuple[str, str]:
    if not gates.passed:
        return "current_heuristic", "all learned policies failed hard gates"
    if metrics.get("completion_reduction", 0.0) < 0.05:
        return "current_heuristic", "learned policy did not reach minimum useful effect"
    return "catboost_optimizer", "learned policy passed hard gates and minimum useful effect"


def _manifest(
    cfg: RunConfig,
    config_path: Path,
    run_dir: Path,
    started_at: datetime,
    wall_clock_sec: float,
    reduced: bool,
    split_rows: dict[str, dict[str, int]],
    evaluation: dict[str, Any],
    locked_test_opened: bool,
    final_evaluation_split: str,
) -> dict[str, Any]:
    finished_at = datetime.now(timezone.utc)
    return {
        "run_id": run_dir.name,
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "wall_clock_sec": wall_clock_sec,
        "synthetic_demo_only": cfg.synthetic_demo_only,
        "reduced": reduced,
        "config_path": str(config_path),
        "config_sha256": _sha256(config_path),
        "git_commit": _git("rev-parse HEAD"),
        "git_dirty": bool(_git("status --short")),
        "python_version": sys.version,
        "platform": platform.platform(),
        "package_versions": _package_versions(),
        "split_rows": split_rows,
        "event_schema_version": cfg.schema_version,
        "feature_view_version": "us2_p0_v2",
        "label_version": "us2_labels_v1",
        "model_family": evaluation.get("model_family", "statistical_fallback"),
        "locked_test_opened": locked_test_opened,
        "locked_test_used_for_tuning": False,
        "final_evaluation_split": final_evaluation_split,
        "champion": evaluation["champion"],
        "champion_reason": evaluation["champion_reason"],
        "final_status": evaluation["ovs"]["status"],
        "hard_gates": {"passed": evaluation["gates"].passed, "failures": evaluation["gates"].failures},
        "us2_ovs": evaluation["ovs"],
        "artifact_hashes": _artifact_hashes(run_dir),
    }


def _split_rows(split_data: dict[str, dict[str, pd.DataFrame]]) -> dict[str, dict[str, int]]:
    return {split: {name: int(len(frame)) for name, frame in data.items()} for split, data in split_data.items()}


def _reduced_config(cfg: RunConfig) -> RunConfig:
    return cfg.model_copy(update={"simulation": cfg.simulation.model_copy(update={"train_days": 2, "calibration_days": 1, "validation_days": 1, "test_days": 1, "patients_per_day": 40})})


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
    versions = {}
    for name in ("numpy", "pandas", "pyarrow", "pydantic", "PyYAML", "simpy", "pytest"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return versions


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m backend.ai_us2.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run-all")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--artifact-root", type=Path)
    run.add_argument("--reduced", action="store_true")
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
