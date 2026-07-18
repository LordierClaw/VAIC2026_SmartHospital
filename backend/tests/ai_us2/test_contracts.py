from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.ai_us2.config import load_config
from backend.ai_us2.contracts import EventRecord, EventType, ReadinessState

UTC = timezone.utc


def test_demo_config_is_locked_and_within_scope() -> None:
    cfg = load_config(Path("backend/ai_us2/configs/demo_4h.yaml"))
    assert cfg.max_active_patients == 100
    assert cfg.max_candidates_per_patient == 8
    assert cfg.locked_test_seed == 999
    assert cfg.synthetic_demo_only is True
    assert cfg.tuning.max_presets == 3
    assert cfg.tuning.max_ablations == 3


def test_event_rejects_feature_available_after_prediction() -> None:
    now = datetime(2026, 7, 18, 1, 0, tzinfo=UTC)
    event = EventRecord(
        event_id="evt-1",
        encounter_id="enc-1",
        event_type=EventType.QUEUE_JOINED,
        event_time=now,
        observed_at=now,
        available_time=now + timedelta(seconds=5),
        ingested_at=now + timedelta(seconds=6),
        source_type="simulator",
        schema_version="2.0",
        is_synthetic=True,
    )
    assert event.is_available_at(now) is False
    assert event.is_available_at(now + timedelta(seconds=5)) is True


def test_readiness_state_is_explicit_not_boolean() -> None:
    assert ReadinessState.TEMPORARILY_UNAVAILABLE.value == "TEMPORARILY_UNAVAILABLE"
    assert ReadinessState.UNKNOWN.value == "UNKNOWN"


def test_event_time_order_is_validated() -> None:
    now = datetime(2026, 7, 18, 1, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="observed_at"):
        EventRecord(
            event_id="evt-invalid",
            encounter_id="enc-1",
            event_type=EventType.QUEUE_JOINED,
            event_time=now,
            observed_at=now - timedelta(seconds=1),
            available_time=now,
            ingested_at=now,
            source_type="simulator",
            schema_version="2.0",
            is_synthetic=True,
        )
