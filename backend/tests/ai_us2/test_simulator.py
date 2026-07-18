from pathlib import Path

import pandas as pd
import pytest

from backend.ai_us2.config import load_config
from backend.ai_us2.simulator import simulate_split

CFG = load_config(Path("backend/ai_us2/configs/demo_4h.yaml"))


def test_locked_test_cannot_be_generated_early() -> None:
    with pytest.raises(PermissionError, match="locked test"):
        simulate_split(CFG, "test", allow_locked_test=False)


def test_validation_contains_real_action_sequences() -> None:
    cfg = CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 40})})
    events = simulate_split(cfg, "validation")
    assert isinstance(events, pd.DataFrame)
    required = {
        "QUEUE_JOINED",
        "SERVICE_STARTED",
        "SERVICE_COMPLETED",
        "DEPARTED_LOCATION",
        "ARRIVED_LOCATION",
        "TEMPORARY_LEAVE_STARTED",
        "TEMPORARY_LEAVE_ENDED",
    }
    assert required.issubset(set(events["event_type"]))
    assert {"NORMAL", "BEHAVIOR", "INCIDENT"}.issubset(set(events["scenario_name"].dropna()))


def test_service_complexity_is_not_constant() -> None:
    cfg = CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 80})})
    events = simulate_split(cfg, "validation")
    per_encounter = events.groupby("encounter_id").agg(
        service_groups=("service_group_id", "nunique"),
        modalities=("modality", "nunique"),
    )
    assert per_encounter["service_groups"].max() >= 3
    assert per_encounter["service_groups"].min() <= 1
    assert per_encounter["modalities"].max() >= 2


def test_capacity_never_goes_negative() -> None:
    cfg = CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 100})})
    events = simulate_split(cfg, "validation")
    capacity_rows = events[events["resource_capacity"].notna()]
    assert (capacity_rows["resource_capacity"] >= 0).all()
