from __future__ import annotations

import numpy as np
import pandas as pd


def interval_coverage(y, p10, p90) -> float:
    y = np.asarray(y, dtype=float)
    return float(((y >= np.asarray(p10, dtype=float)) & (y <= np.asarray(p90, dtype=float))).mean())


def weighted_interval_score(y, p10, p50, p90) -> np.ndarray:
    y = np.asarray(y, dtype=float)
    p10 = np.asarray(p10, dtype=float)
    p50 = np.asarray(p50, dtype=float)
    p90 = np.asarray(p90, dtype=float)
    alpha = 0.2
    width = p90 - p10
    lower_penalty = (2 / alpha) * np.maximum(p10 - y, 0)
    upper_penalty = (2 / alpha) * np.maximum(y - p90, 0)
    return np.abs(y - p50) + width + lower_penalty + upper_penalty


def evaluate_predictions(actual: pd.DataFrame, predicted: pd.DataFrame) -> dict[str, float]:
    y = pd.to_numeric(actual["queue_wait_if_ready_min"], errors="coerce").to_numpy(float)
    p50 = pd.to_numeric(predicted["wait_p50"], errors="coerce").to_numpy(float)
    err = p50 - y
    return {
        "mae": float(np.nanmean(np.abs(err))),
        "medae": float(np.nanmedian(np.abs(err))),
        "signed_bias": float(np.nanmean(err)),
        "within_5_min": float(np.nanmean(np.abs(err) <= 5)),
        "within_10_min": float(np.nanmean(np.abs(err) <= 10)),
        "p90_coverage": interval_coverage(y, predicted["wait_p10"], predicted["wait_p90"]),
        "wis": float(np.nanmean(weighted_interval_score(y, predicted["wait_p10"], predicted["wait_p50"], predicted["wait_p90"]))),
        "p90_underestimation_rate": float(np.nanmean(y > pd.to_numeric(predicted["wait_p90"], errors="coerce").to_numpy(float))),
    }


def evaluate_policy(outcomes: pd.DataFrame, baseline_outcomes: pd.DataFrame) -> dict[str, float]:
    current = pd.to_numeric(outcomes["completion_time_min"], errors="coerce")
    baseline = pd.to_numeric(baseline_outcomes["completion_time_min"], errors="coerce")
    base_mean = max(float(baseline.mean()), 1e-9)
    base_p90 = max(float(baseline.quantile(0.9)), 1e-9)
    return {
        "completion_reduction": (base_p90 - float(current.quantile(0.9))) / base_p90,
        "mean_completion_reduction": (base_mean - float(current.mean())) / base_mean,
        "hospital_wait_reduction": _relative_reduction(outcomes, baseline_outcomes, "hospital_caused_wait_min"),
        "missed_call_reduction": _relative_reduction(outcomes, baseline_outcomes, "missed_call_rate"),
        "workload_cv_reduction": _relative_reduction(outcomes, baseline_outcomes, "workload_cv"),
    }


def evaluate_subgroups(frame: pd.DataFrame, group_columns: list[str]) -> pd.DataFrame:
    rows = []
    for keys, group in frame.groupby(group_columns, dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(group_columns, keys))
        row["n"] = len(group)
        row["p90_completion_min"] = float(pd.to_numeric(group["completion_time_min"], errors="coerce").quantile(0.9))
        row["insufficient_evidence"] = len(group) < 50
        rows.append(row)
    return pd.DataFrame(rows)


def _relative_reduction(current: pd.DataFrame, baseline: pd.DataFrame, column: str) -> float:
    if column not in current or column not in baseline:
        return 0.0
    base = max(float(pd.to_numeric(baseline[column], errors="coerce").mean()), 1e-9)
    return (base - float(pd.to_numeric(current[column], errors="coerce").mean())) / base
