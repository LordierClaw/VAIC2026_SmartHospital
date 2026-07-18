from __future__ import annotations

import pandas as pd

from .config import RunConfig
from .labels import minutes_between, validate_time_conservation


def assert_no_future_leakage(snapshots: pd.DataFrame) -> None:
    if snapshots.empty:
        return
    prediction = pd.to_datetime(snapshots["prediction_time"], utc=True)
    available = pd.to_datetime(snapshots["max_feature_available_time"], utc=True)
    if (available > prediction).any():
        raise AssertionError("future leakage: feature availability is after prediction_time")


def build_datasets(events: pd.DataFrame, config: RunConfig | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    del config
    if events.empty:
        return pd.DataFrame(), pd.DataFrame()
    frame = events.copy()
    if "quality_flags" in frame and frame["quality_flags"].apply(_has_clock_skew).any():
        raise ValueError("CLOCK_SKEW_INJECTED rows are invalid for feature and label builders")
    for column in ("event_time", "observed_at", "available_time", "ingested_at"):
        if column in frame:
            frame[column] = pd.to_datetime(frame[column], utc=True)
    frame = frame.sort_values(["event_time", "event_id"])
    snapshots = _build_snapshots(frame)
    labels = _build_labels(frame)
    assert_no_future_leakage(snapshots)
    return snapshots, labels


def _build_snapshots(events: pd.DataFrame) -> pd.DataFrame:
    decisions = events[events["event_type"].eq("ROUTE_RECOMMENDED")]
    rows: list[dict] = []
    for (encounter_id, prediction_time), decision_rows in decisions.groupby(["encounter_id", "event_time"], dropna=False):
        available = events[(events["encounter_id"].eq(encounter_id)) & (events["available_time"].le(prediction_time))]
        if available.empty:
            available = decision_rows
        service_rows = decision_rows[decision_rows.get("service_group_id").notna()] if "service_group_id" in decision_rows else decision_rows
        if service_rows.empty:
            service_rows = decision_rows
        for index, candidate in service_rows.reset_index(drop=True).iterrows():
            candidate_resource = candidate.get("candidate_resource_id") or candidate.get("resource_id") or candidate.get("service_group_id") or "UNKNOWN"
            rows.append({
                "decision_id": f"{encounter_id}-{pd.Timestamp(prediction_time).isoformat()}-{index}",
                "encounter_id": encounter_id,
                "candidate_resource_id": candidate_resource,
                "prediction_time": prediction_time,
                "max_feature_event_time": available["event_time"].max(),
                "max_feature_available_time": available["available_time"].max(),
                "feature_view_version": "us2_p0_v2",
                "minute_of_day": pd.Timestamp(prediction_time).hour * 60 + pd.Timestamp(prediction_time).minute,
                "day_of_week": pd.Timestamp(prediction_time).dayofweek,
                "peak_flag": int(8 <= pd.Timestamp(prediction_time).hour <= 10),
                "meal_window_flag": int(pd.Timestamp(prediction_time).hour in {11, 12}),
                "service_count": int(decision_rows.get("service_code", pd.Series(dtype=object)).nunique()),
                "service_group_count": int(decision_rows.get("service_group_id", pd.Series(dtype=object)).nunique()),
                "modality_count": int(decision_rows.get("modality", pd.Series(dtype=object)).nunique()),
                "expected_work_units": float(pd.to_numeric(decision_rows.get("expected_work_units", pd.Series([1.0])), errors="coerce").fillna(1.0).sum()),
                "max_dependency_depth": int(pd.to_numeric(decision_rows.get("dependency_depth", pd.Series([0])), errors="coerce").fillna(0).max()),
                "explicit_return_delay_min": _explicit_return_delay(available, prediction_time),
                "travel_p90": _travel_proxy(candidate),
                "mobility_band": _last_value(available, "mobility_band", "UNKNOWN"),
                "readiness_state": _last_value(available, "readiness_state", "UNKNOWN"),
                "appointment_source": _last_value(available, "appointment_source", "unknown"),
                "specialty": _last_value(available, "specialty", "unknown"),
                "shift": _last_value(available, "shift", "unknown"),
                "queue_groups_ahead": int((available["event_type"] == "QUEUE_JOINED").sum()),
                "workload_ahead_min": float((available["event_type"] == "QUEUE_JOINED").sum() * 8),
                "equipment_available": 1,
                "staff_capacity": float(pd.to_numeric(available.get("resource_capacity", pd.Series([1])), errors="coerce").dropna().max() or 1),
                "incident_regime": _last_value(available, "scenario_name", "NORMAL"),
                "data_quality_flags": "",
            })
    return pd.DataFrame(rows)


def _build_labels(events: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict] = []
    group_columns = ["encounter_id", "service_group_id"]
    usable = events[events.get("service_group_id", pd.Series(dtype=object)).notna()].copy()
    if usable.empty:
        return pd.DataFrame()
    for (encounter_id, service_group_id), group in usable.groupby(group_columns, dropna=False):
        group = group.sort_values("event_time")
        departed = _first_time(group, "DEPARTED_LOCATION")
        arrived = _first_time(group, "ARRIVED_LOCATION")
        queue_joined = _first_time(group, "QUEUE_JOINED")
        called = _first_time(group, "PATIENT_CALLED")
        service_started = _first_time(group, "SERVICE_STARTED")
        service_completed = _first_time(group, "SERVICE_COMPLETED")
        result_ready = _first_time(group, "RESULT_READY")
        travel_self_delay = _episode_minutes(group, "TEMPORARY_LEAVE_STARTED", "TEMPORARY_LEAVE_ENDED")
        queue_self_delay = _not_ready_minutes(group)
        self_delay = travel_self_delay + queue_self_delay
        active_travel = max(0.0, minutes_between(departed, arrived) - travel_self_delay)
        hospital_wait = max(0.0, minutes_between(queue_joined or arrived, service_started) - queue_self_delay)
        service_duration = minutes_between(service_started, service_completed)
        step_elapsed = minutes_between(departed or queue_joined, service_completed or service_started)
        known_other = minutes_between(arrived, queue_joined)
        labels = {
            "decision_id": f"{encounter_id}-{service_group_id}",
            "encounter_id": encounter_id,
            "service_group_id": service_group_id,
            "candidate_resource_id": _last_value(group, "candidate_resource_id", _last_value(group, "resource_id", "UNKNOWN")),
            "queue_wait_if_ready_min": hospital_wait,
            "active_travel_min": active_travel,
            "patient_ready_delay_min": self_delay,
            "patient_self_delay_min": self_delay,
            "ready_when_called": not group["event_type"].eq("PATIENT_NOT_READY").any(),
            "call_ack_delay_min": minutes_between(called, service_started),
            "resource_idle_due_patient_absence_min": minutes_between(called, service_started) if group["event_type"].eq("PATIENT_NOT_READY").any() else 0.0,
            "hospital_caused_wait_min": hospital_wait,
            "service_duration_min": service_duration,
            "result_tat_min": minutes_between(service_completed, result_ready),
            "service_start_clock_actual": service_started,
            "step_elapsed_min": step_elapsed,
            "known_other_min": known_other,
            "is_censored": pd.isna(service_started) or pd.isna(service_completed),
            "label_available": not (pd.isna(service_started) or pd.isna(service_completed)),
            "scenario_name": _last_value(group, "scenario_name", "UNKNOWN"),
            "mobility_band": _last_value(group, "mobility_band", "UNKNOWN"),
            "appointment_source": _last_value(group, "appointment_source", "unknown"),
            "specialty": _last_value(group, "specialty", "unknown"),
            "shift": _last_value(group, "shift", "unknown"),
        }
        rows.append(labels)
    return validate_time_conservation(pd.DataFrame(rows))


def _first_time(group: pd.DataFrame, event_type: str) -> pd.Timestamp | None:
    rows = group[group["event_type"].eq(event_type)]
    return None if rows.empty else rows.iloc[0]["event_time"]


def _episode_minutes(group: pd.DataFrame, start_type: str, end_type: str) -> float:
    starts = list(group[group["event_type"].eq(start_type)]["event_time"])
    ends = list(group[group["event_type"].eq(end_type)]["event_time"])
    return sum(minutes_between(start, end) for start, end in zip(starts, ends))


def _not_ready_minutes(group: pd.DataFrame) -> float:
    total = 0.0
    for start in group[group["event_type"].eq("PATIENT_NOT_READY")]["event_time"]:
        later = group[group["event_time"].gt(start) & group["event_type"].isin(["PATIENT_RETURNED", "PATIENT_CALLED", "SERVICE_STARTED"])]
        if not later.empty:
            total += minutes_between(start, later.iloc[0]["event_time"])
    return total


def _explicit_return_delay(frame: pd.DataFrame, prediction_time: pd.Timestamp) -> float:
    if "expected_return_at" not in frame:
        return 0.0
    values = pd.to_datetime(frame["expected_return_at"].dropna(), utc=True)
    if values.empty:
        return 0.0
    return max(0.0, (values.iloc[-1] - pd.Timestamp(prediction_time)).total_seconds() / 60)


def _travel_proxy(row: pd.Series) -> float:
    mobility = str(row.get("mobility_band", "NORMAL"))
    return {"FAST": 3.0, "NORMAL": 5.0, "SLOW": 8.0, "ASSISTED": 10.0}.get(mobility, 5.0)


def _last_value(frame: pd.DataFrame, column: str, default: object) -> object:
    if column not in frame:
        return default
    values = frame[column].dropna()
    return default if values.empty else values.iloc[-1]


def _has_clock_skew(value: object) -> bool:
    if isinstance(value, list):
        return "CLOCK_SKEW_INJECTED" in value
    return "CLOCK_SKEW_INJECTED" in str(value)
