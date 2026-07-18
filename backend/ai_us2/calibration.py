from __future__ import annotations

import math

import numpy as np
import pandas as pd


def residual_offsets(actual: pd.Series, predicted: pd.Series) -> dict[str, float]:
    residual = pd.to_numeric(actual, errors="coerce") - pd.to_numeric(predicted, errors="coerce")
    residual = residual.dropna()
    if residual.empty:
        return {"p10": 0.0, "p50": 0.0, "p90": 0.0}
    return {
        "p10": float(residual.quantile(0.1)),
        "p50": float(residual.quantile(0.5)),
        "p90": float(residual.quantile(0.9)),
    }


def conformal_interval_offsets(
    actual: pd.Series,
    lower: pd.Series,
    center: pd.Series,
    upper: pd.Series,
    target_coverage: float = 0.9,
) -> dict[str, float]:
    frame = pd.DataFrame({
        "actual": pd.to_numeric(actual, errors="coerce"),
        "lower": pd.to_numeric(lower, errors="coerce"),
        "center": pd.to_numeric(center, errors="coerce"),
        "upper": pd.to_numeric(upper, errors="coerce"),
    }).dropna()
    if frame.empty:
        return {"p10": 0.0, "p50": 0.0, "p90": 0.0}
    score = np.maximum(frame["lower"].to_numpy(float) - frame["actual"].to_numpy(float), frame["actual"].to_numpy(float) - frame["upper"].to_numpy(float))
    level = min(1.0, math.ceil((len(score) + 1) * target_coverage) / len(score))
    delta = max(0.0, float(np.quantile(score, level, method="higher")))
    center_offset = float((frame["actual"] - frame["center"]).median())
    return {"p10": -delta, "p50": center_offset, "p90": delta}


def calibrate_model_bundle(bundle, calibration: pd.DataFrame):
    if calibration.empty:
        return bundle
    pred = bundle.predict(calibration)
    if "queue_wait_if_ready_min" in calibration:
        if getattr(bundle, "model_family", "") == "catboost_multi_quantile":
            bundle.wait_offsets = conformal_interval_offsets(calibration["queue_wait_if_ready_min"], pred["wait_p10"], pred["wait_p50"], pred["wait_p90"])
        else:
            bundle.wait_offsets = residual_offsets(calibration["queue_wait_if_ready_min"], pred["wait_p50"])
    if "patient_ready_delay_min" in calibration:
        if getattr(bundle, "model_family", "") == "catboost_multi_quantile":
            bundle.ready_offsets = conformal_interval_offsets(calibration["patient_ready_delay_min"], pred["ready_delay_p10"], pred["ready_delay_p50"], pred["ready_delay_p90"])
        else:
            bundle.ready_offsets = residual_offsets(calibration["patient_ready_delay_min"], pred["ready_delay_p50"])
    return bundle
