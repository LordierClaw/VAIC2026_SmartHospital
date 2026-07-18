from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from backend.ai_us2.features import assert_no_future_leakage, build_datasets
from backend.ai_us2.labels import validate_time_conservation

UTC = timezone.utc


def _event(event_type: str, minute: int, **extra: object) -> dict[str, object]:
    base = datetime(2026, 7, 18, 1, 0, tzinfo=UTC)
    ts = base + timedelta(minutes=minute)
    return {
        "event_id": f"e-{event_type}-{minute}",
        "encounter_id": "enc-1",
        "journey_step_id": "step-1",
        "service_group_id": "sg-1",
        "queue_episode_id": "q-1",
        "event_type": event_type,
        "event_time": ts,
        "observed_at": ts,
        "available_time": ts,
        "ingested_at": ts,
        "source_type": "test",
        "schema_version": "2.0",
        "is_synthetic": True,
        "resource_id": "LAB-105",
        "candidate_resource_id": "LAB-105",
        **extra,
    }


def test_self_delay_is_not_hospital_wait_or_active_travel() -> None:
    events = pd.DataFrame([
        _event("DEPARTED_LOCATION", 0),
        _event("TEMPORARY_LEAVE_STARTED", 2, reason_code="BREAKFAST"),
        _event("TEMPORARY_LEAVE_ENDED", 12, reason_code="BREAKFAST"),
        _event("ARRIVED_LOCATION", 15),
        _event("QUEUE_JOINED", 15),
        _event("SERVICE_STARTED", 25),
        _event("SERVICE_COMPLETED", 30),
    ])
    _, labels = build_datasets(events, config=None)
    row = labels.iloc[0]
    assert row.patient_self_delay_min == 10
    assert row.active_travel_min == 5
    assert row.hospital_caused_wait_min == 10


def test_arrival_to_queue_admin_time_is_known_other_not_unknown_gap() -> None:
    events = pd.DataFrame([
        _event("DEPARTED_LOCATION", 0),
        _event("ARRIVED_LOCATION", 5),
        _event("QUEUE_JOINED", 6),
        _event("SERVICE_STARTED", 16),
        _event("SERVICE_COMPLETED", 21),
    ])
    _, labels = build_datasets(events, config=None)
    row = labels.iloc[0]
    assert row.known_other_min == 1
    assert row.unknown_gap_min == 0
    assert row.time_conservation_ok is True


def test_patient_not_ready_delay_is_not_hospital_wait() -> None:
    events = pd.DataFrame([
        _event("DEPARTED_LOCATION", 0),
        _event("ARRIVED_LOCATION", 5),
        _event("QUEUE_JOINED", 5),
        _event("PATIENT_NOT_READY", 10),
        _event("PATIENT_RETURNED", 15),
        _event("PATIENT_CALLED", 15),
        _event("SERVICE_STARTED", 16),
        _event("SERVICE_COMPLETED", 20),
    ])
    _, labels = build_datasets(events, config=None)
    row = labels.iloc[0]
    assert row.patient_self_delay_min == 5
    assert row.hospital_caused_wait_min == 6
    assert row.unknown_gap_min == 0


def test_future_sentinel_is_rejected() -> None:
    snapshots = pd.DataFrame({
        "prediction_time": [pd.Timestamp("2026-07-18T01:00:00Z")],
        "max_feature_available_time": [pd.Timestamp("2026-07-18T01:01:00Z")],
    })
    with pytest.raises(AssertionError, match="future leakage"):
        assert_no_future_leakage(snapshots)


def test_clock_skew_rows_are_rejected_by_builder() -> None:
    events = pd.DataFrame([
        _event("ROUTE_RECOMMENDED", 0, quality_flags=["CLOCK_SKEW_INJECTED"]),
    ])
    with pytest.raises(ValueError, match="CLOCK_SKEW_INJECTED"):
        build_datasets(events, config=None)


def test_pathway_complexity_features_are_derived_not_latent() -> None:
    events = pd.DataFrame([
        _event("ROUTE_RECOMMENDED", 0, service_code="CBC", modality="LAB", dependency_depth=0, expected_work_units=1.0),
        _event("ROUTE_RECOMMENDED", 0, event_id="e-2", service_group_id="sg-2", service_code="XRAY", modality="IMAGING", dependency_depth=1, expected_work_units=2.0),
        _event("QUEUE_JOINED", 2),
        _event("SERVICE_STARTED", 5),
        _event("SERVICE_COMPLETED", 10),
    ])
    snapshots, _ = build_datasets(events, config=None)
    assert snapshots["service_group_count"].max() == 2
    assert snapshots["modality_count"].max() == 2
    assert snapshots["max_dependency_depth"].max() == 1
    assert "synthetic_pathway_profile" not in snapshots.columns


def test_conservation_flags_unexplained_time() -> None:
    labels = pd.DataFrame({
        "step_elapsed_min": [30.0],
        "active_travel_min": [5.0],
        "hospital_caused_wait_min": [10.0],
        "patient_self_delay_min": [10.0],
        "service_duration_min": [4.0],
        "known_other_min": [0.0],
    })
    checked = validate_time_conservation(labels, tolerance_min=0.1)
    assert checked.loc[0, "unknown_gap_min"] == pytest.approx(1.0)
    assert checked.loc[0, "time_conservation_ok"] is False
