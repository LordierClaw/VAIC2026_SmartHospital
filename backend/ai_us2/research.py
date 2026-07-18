from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .baselines import BaselineBundle
from .config import RunConfig
from .metrics import evaluate_policy, evaluate_predictions
from .models import ModelBundle, train_model_bundle


def run_research_pack(config_path: Path, artifact_root: Path, reduced: bool = False) -> Path:
    from .cli import run_all

    run_dir = run_all(config_path, artifact_root=artifact_root, reduced=reduced)
    write_research_charts(run_dir)
    return run_dir


def calibration_bins(frame: pd.DataFrame, pred: pd.DataFrame, bin_count: int = 10) -> pd.DataFrame:
    columns = ["bin", "n", "mean_predicted_ready", "observed_ready_rate", "abs_gap"]
    if frame.empty or "ready_when_called" not in frame or "ready_probability" not in pred:
        return pd.DataFrame(columns=columns)
    data = pd.DataFrame({
        "observed": pd.to_numeric(frame["ready_when_called"], errors="coerce").fillna(0).astype(float),
        "predicted": pd.to_numeric(pred["ready_probability"], errors="coerce").clip(0, 1).fillna(0.0),
    })
    data["bin"] = np.minimum((data["predicted"] * bin_count).astype(int), bin_count - 1)
    rows = []
    for index in range(bin_count):
        group = data[data["bin"].eq(index)]
        mean_predicted = float(group["predicted"].mean()) if not group.empty else 0.0
        observed = float(group["observed"].mean()) if not group.empty else 0.0
        rows.append({
            "bin": index,
            "n": int(len(group)),
            "mean_predicted_ready": mean_predicted,
            "observed_ready_rate": observed,
            "abs_gap": abs(mean_predicted - observed),
        })
    return pd.DataFrame(rows, columns=columns)


def policy_proxy_outcomes(
    frame: pd.DataFrame,
    pred: pd.DataFrame,
    baseline_pred: pd.DataFrame,
    readiness_floor: float,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    base = _base_outcome_frame(frame)
    current = base.copy()
    model = base.copy()
    actual_delay = pd.to_numeric(frame.get("patient_ready_delay_min", 0.0), errors="coerce").fillna(0.0)
    ready_probability = pd.to_numeric(pred.get("ready_probability", 1.0), errors="coerce").clip(0, 1).fillna(1.0)
    model_ready_delay = pd.to_numeric(pred.get("ready_delay_p50", actual_delay), errors="coerce").fillna(actual_delay)
    current_wait = pd.to_numeric(frame.get("queue_wait_if_ready_min", baseline_pred.get("wait_p50", 0.0)), errors="coerce").fillna(0.0)
    predicted_wait = pd.to_numeric(pred.get("wait_p50", current_wait), errors="coerce").fillna(current_wait)
    model_wait = pd.Series(np.minimum(current_wait, predicted_wait), index=frame.index)
    current["hospital_caused_wait_min"] = current_wait
    model["hospital_caused_wait_min"] = model_wait
    current["missed_call_rate"] = 1.0 - pd.to_numeric(frame.get("ready_when_called", 1.0), errors="coerce").fillna(1.0)
    model["missed_call_rate"] = np.where(ready_probability < readiness_floor, 0.0, current["missed_call_rate"])
    current["completion_time_min"] = current["travel_min"] + current_wait + actual_delay + current["service_duration_min"]
    model["completion_time_min"] = model["travel_min"] + model_wait + np.where(ready_probability < readiness_floor, model_ready_delay, 0.25 * model_ready_delay) + model["service_duration_min"]
    current["workload_cv"] = _coefficient_of_variation(current_wait)
    model["workload_cv"] = _coefficient_of_variation(model_wait)
    return current, model


def policy_metrics_from_predictions(
    frame: pd.DataFrame,
    pred: pd.DataFrame,
    baseline_pred: pd.DataFrame,
    readiness_floor: float,
) -> dict[str, float]:
    current, model = policy_proxy_outcomes(frame, pred, baseline_pred, readiness_floor)
    return evaluate_policy(model, current)


def scenario_metrics(frame: pd.DataFrame, pred: pd.DataFrame, baseline_pred: pd.DataFrame) -> pd.DataFrame:
    rows = []
    scenario_values = frame.get("scenario_name", pd.Series(["UNKNOWN"] * len(frame), index=frame.index)).fillna("UNKNOWN")
    for scenario, group in frame.groupby(scenario_values, dropna=False):
        group_pred = pred.loc[group.index]
        group_base = baseline_pred.loc[group.index]
        metrics = evaluate_predictions(group, group_pred)
        base_metrics = evaluate_predictions(group, group_base)
        baseline_mae = max(float(base_metrics["mae"]), 1e-9)
        rows.append({
            "scenario_name": str(scenario),
            "rows": int(len(group)),
            "mae": metrics["mae"],
            "wait_mae_skill": (baseline_mae - float(metrics["mae"])) / baseline_mae,
            "p90_coverage": metrics["p90_coverage"],
            "wis": metrics["wis"],
        })
    return pd.DataFrame(rows)


def subgroup_metrics(outcomes: pd.DataFrame, group_columns: list[str], baseline_outcomes: pd.DataFrame | None = None) -> pd.DataFrame:
    rows = []
    for column in group_columns:
        if column not in outcomes:
            continue
        for value, group in outcomes.groupby(column, dropna=False):
            completion = pd.to_numeric(group["completion_time_min"], errors="coerce")
            row = {
                "group_column": column,
                "group_value": str(value),
                "n": int(len(group)),
                "p90_completion_min": float(completion.quantile(0.9)),
                "mean_completion_min": float(completion.mean()),
                "insufficient_evidence": bool(len(group) < 50),
            }
            if baseline_outcomes is not None and "completion_time_min" in baseline_outcomes:
                baseline_completion = pd.to_numeric(baseline_outcomes.loc[group.index, "completion_time_min"], errors="coerce")
                baseline_p90 = max(float(baseline_completion.quantile(0.9)), 1e-9)
                row["current_heuristic_p90_completion_min"] = baseline_p90
                row["relative_p90_degradation_vs_current"] = max(0.0, (row["p90_completion_min"] - baseline_p90) / baseline_p90)
            rows.append(row)
    return pd.DataFrame(rows)


def ablation_metrics(
    train_frame: pd.DataFrame,
    calibration_frame: pd.DataFrame,
    validation_frame: pd.DataFrame,
    baseline: BaselineBundle,
) -> pd.DataFrame:
    baseline_pred = baseline.predict_wait(validation_frame)
    baseline_mae = max(float(evaluate_predictions(validation_frame, baseline_pred)["mae"]), 1e-9)
    rows = []
    experiments = {
        "full": {"behavior", "complexity", "projected_load"},
        "without_behavior": {"complexity", "projected_load"},
        "without_projected_load": {"behavior", "complexity"},
    }
    for name, groups in experiments.items():
        bundle = train_model_bundle(train_frame, calibration_frame, preset="fast", feature_groups=groups)
        pred = bundle.predict(validation_frame)
        metrics = evaluate_predictions(validation_frame, pred)
        rows.append({
            "experiment": name,
            "model_family": bundle.model_family,
            "feature_count": len(bundle.feature_names),
            "mae": metrics["mae"],
            "wait_mae_skill": (baseline_mae - float(metrics["mae"])) / baseline_mae,
            "p90_coverage": metrics["p90_coverage"],
            "wis": metrics["wis"],
        })
    return pd.DataFrame(rows)


def write_research_charts(run_dir: Path) -> None:
    reports = run_dir / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return
    _plot_metric_bars(
        reports / "outcome_comparison.png",
        _read_json(run_dir / "metrics/policy_metrics.json"),
        ["completion_reduction", "hospital_wait_reduction", "missed_call_reduction", "workload_cv_reduction"],
        "Policy proxy reductions",
        plt,
    )
    _plot_metric_bars(
        reports / "wait_calibration.png",
        _read_json(run_dir / "metrics/prediction_metrics.json"),
        ["mae", "wis", "p90_coverage", "ready_brier_skill"],
        "Prediction and calibration metrics",
        plt,
    )
    subgroup_path = run_dir / "metrics/subgroup_metrics.csv"
    if subgroup_path.exists():
        subgroup = pd.read_csv(subgroup_path).head(12)
        if not subgroup.empty:
            plt.figure(figsize=(8, 4))
            labels = subgroup["group_column"].astype(str) + "=" + subgroup["group_value"].astype(str)
            plt.bar(labels, subgroup["p90_completion_min"])
            plt.xticks(rotation=35, ha="right")
            plt.ylabel("p90 completion min")
            plt.tight_layout()
            plt.savefig(reports / "workload_balance.png")
            plt.close()


def _base_outcome_frame(frame: pd.DataFrame) -> pd.DataFrame:
    base = pd.DataFrame(index=frame.index)
    for column in ("scenario_name", "mobility_band", "appointment_source", "specialty", "shift"):
        base[column] = frame.get(column, "unknown")
    base["travel_min"] = pd.to_numeric(frame.get("travel_p90", 0.0), errors="coerce").fillna(0.0)
    base["service_duration_min"] = pd.to_numeric(frame.get("service_duration_min", 0.0), errors="coerce").fillna(0.0)
    return base


def _coefficient_of_variation(values: pd.Series) -> float:
    mean = max(float(values.mean()), 1e-9)
    return float(values.std(ddof=0) / mean)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _plot_metric_bars(path: Path, metrics: dict[str, Any], keys: list[str], title: str, plt: Any) -> None:
    values = [float(metrics.get(key, 0.0)) for key in keys]
    plt.figure(figsize=(8, 4))
    plt.bar(keys, values)
    plt.xticks(rotation=25, ha="right")
    plt.title(title)
    plt.tight_layout()
    plt.savefig(path)
    plt.close()
