from __future__ import annotations

import pandas as pd


def minutes_between(start: object, end: object) -> float:
    if pd.isna(start) or pd.isna(end):
        return 0.0
    return max(0.0, (pd.Timestamp(end) - pd.Timestamp(start)).total_seconds() / 60)


def validate_time_conservation(labels: pd.DataFrame, tolerance_min: float = 0.1) -> pd.DataFrame:
    checked = labels.copy()
    known = (
        checked.get("active_travel_min", 0)
        + checked.get("hospital_caused_wait_min", 0)
        + checked.get("patient_self_delay_min", 0)
        + checked.get("service_duration_min", 0)
        + checked.get("known_other_min", 0)
    )
    checked["unknown_gap_min"] = (checked["step_elapsed_min"] - known).clip(lower=0).round(6)
    checked["time_conservation_ok"] = (checked["unknown_gap_min"] <= tolerance_min).astype(object)
    return checked
