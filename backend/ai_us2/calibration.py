from __future__ import annotations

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


def calibrate_model_bundle(bundle, calibration: pd.DataFrame):
    if calibration.empty:
        return bundle
    pred = bundle.predict(calibration)
    if "queue_wait_if_ready_min" in calibration:
        bundle.wait_offsets = residual_offsets(calibration["queue_wait_if_ready_min"], pred["wait_p50"])
    if "patient_ready_delay_min" in calibration:
        bundle.ready_offsets = residual_offsets(calibration["patient_ready_delay_min"], pred["ready_delay_p50"])
    return bundle
