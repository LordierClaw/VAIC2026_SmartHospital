from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

import pandas as pd

from .config import RunConfig
from .contracts import EventRecord, EventType, ReadinessState

UTC = timezone.utc

RESOURCE_CAPACITY = {
    "CL-201": 2,
    "CL-202": 1,
    "CL-203": 1,
    "LAB-105": 2,
    "LAB-106": 2,
    "IMG-201": 1,
    "IMG-202": 1,
}

PATHWAYS = {
    "SIMPLE": [("CL-201", "CONSULT", "clinical")],
    "LAB_LIGHT": [("LAB-105", "CBC", "lab")],
    "LAB_HEAVY": [("LAB-105", "CBC", "lab"), ("LAB-106", "CHEM", "lab")],
    "IMAGING_LIGHT": [("IMG-201", "USABD", "imaging")],
    "IMAGING_HEAVY": [("IMG-201", "USABD", "imaging"), ("IMG-202", "XRAY", "imaging")],
    "MULTIMODAL_PARALLEL": [("LAB-105", "CBC", "lab"), ("IMG-201", "USABD", "imaging"), ("CL-202", "FOLLOWUP", "clinical")],
    "DEPENDENCY_DEEP": [("LAB-105", "CBC", "lab"), ("LAB-106", "A1C", "lab"), ("CL-203", "FOLLOWUP", "clinical")],
    "LONG_RESULT_CRITICAL_PATH": [("LAB-106", "CULTURE", "lab"), ("CL-202", "FOLLOWUP", "clinical")],
    "PREPARATION_CONFLICT": [("LAB-105", "FASTING", "lab"), ("IMG-201", "USABD", "imaging")],
    "REPEAT_OR_RECOLLECT": [("LAB-105", "CBC", "lab"), ("LAB-105", "CBC_RECOLLECT", "lab"), ("CL-203", "FOLLOWUP", "clinical")],
}

MOBILITY = ["FAST", "NORMAL", "SLOW", "ASSISTED"]
NAVIGATION = ["FAMILIAR", "NEEDS_GUIDANCE", "WRONG_WAY"]
AVAILABILITY = ["CONTINUE", "BREAKFAST", "RESTROOM", "PHONE", "WAIT_COMPANION", "LEFT_BUILDING"]
CONNECTIVITY = ["ONLINE", "DELAYED", "OFFLINE"]
ROUTE_BEHAVIOR = ["ACCEPT", "ALTERNATIVE", "RELUCTANT_TO_REPLAN"]
SPECIALTIES = ["general", "cardiology", "endocrinology", "orthopedics"]


def simulate_split(
    config: RunConfig,
    split: Literal["train", "calibration", "validation", "test"],
    allow_locked_test: bool = False,
) -> pd.DataFrame:
    if split == "test" and not allow_locked_test:
        raise PermissionError("locked test split cannot be generated before unlock-test")

    days = getattr(config.simulation, f"{split}_days")
    seed = config.locked_test_seed if split == "test" else getattr(config.simulation, f"{split}_seed")
    start = datetime.fromisoformat(config.simulation.start_date).replace(tzinfo=UTC)
    rows: list[dict] = []
    event_no = 0

    def add(event_type: EventType, encounter_id: str, when: datetime, **extra: object) -> None:
        nonlocal event_no
        event_no += 1
        delay = int(extra.pop("availability_delay_sec", 0) or 0)
        event = EventRecord(
            event_id=f"{split}-{seed}-{event_no:07d}",
            encounter_id=encounter_id,
            event_type=event_type,
            event_time=when,
            observed_at=when,
            available_time=when + timedelta(seconds=delay),
            ingested_at=when + timedelta(seconds=delay + 1),
            source_type="simulator",
            schema_version=config.schema_version,
            is_synthetic=True,
            **extra,
        )
        rows.append(event.model_dump())

    for day in range(days):
        day_start = start + timedelta(days=day, hours=8)
        day_has_incident = any(_scenario_for(config, seed, index) == "INCIDENT" for index in range(config.simulation.patients_per_day))
        for resource_id, capacity in RESOURCE_CAPACITY.items():
            scenario = "INCIDENT" if day_has_incident and resource_id in {"IMG-202", "LAB-106"} else "NORMAL"
            changed = max(0, capacity - (1 if scenario == "INCIDENT" else 0))
            add(
                EventType.CAPACITY_CHANGED,
                f"{split}-capacity-{day}-{resource_id}",
                day_start,
                resource_id=resource_id,
                resource_pool_id=resource_id,
                scenario_name=scenario,
                resource_capacity=changed,
                metadata={"base_capacity": capacity},
            )

        for patient_index in range(config.simulation.patients_per_day):
            absolute_index = day * config.simulation.patients_per_day + patient_index + seed
            encounter_id = f"{split}-d{day:02d}-p{patient_index:04d}"
            patient_id = f"pat-{split}-{day:02d}-{patient_index:04d}"
            pathway_name = list(PATHWAYS)[absolute_index % len(PATHWAYS)]
            pathway = PATHWAYS[pathway_name]
            mobility = MOBILITY[absolute_index % len(MOBILITY)]
            navigation = NAVIGATION[absolute_index % len(NAVIGATION)]
            scenario_name = _scenario_for(config, seed, patient_index)
            availability = _availability_for(scenario_name, absolute_index)
            connectivity = CONNECTIVITY[absolute_index % len(CONNECTIVITY)]
            route_behavior = ROUTE_BEHAVIOR[absolute_index % len(ROUTE_BEHAVIOR)]
            priority = 1 if absolute_index % 17 == 0 else 0
            appointment_source = "walk_in" if absolute_index % 3 == 0 else "appointment"
            specialty = SPECIALTIES[absolute_index % len(SPECIALTIES)]
            shift = "morning" if patient_index < config.simulation.patients_per_day * 0.6 else "afternoon"
            now = day_start + timedelta(minutes=patient_index * 2)
            common = {
                "patient_id": patient_id,
                "scenario_name": scenario_name,
                "mobility_band": mobility,
                "navigation_band": navigation,
                "availability_behavior": availability,
                "appointment_source": appointment_source,
                "specialty": specialty,
                "shift": shift,
                "priority": priority,
                "metadata": {
                    "synthetic_pathway_profile": pathway_name,
                    "connectivity": connectivity,
                    "route_behavior": route_behavior,
                },
            }
            add(EventType.ENCOUNTER_CHECKED_IN, encounter_id, now, readiness_state=ReadinessState.READY_TO_MOVE, **common)
            add(EventType.ROUTE_RECOMMENDED, encounter_id, now + timedelta(minutes=1), **common)
            add(EventType.ROUTE_SELECTED, encounter_id, now + timedelta(minutes=2), **common)

            for step, (resource_id, service_code, modality) in enumerate(pathway, start=1):
                service_group_id = f"{encounter_id}-sg{step}"
                travel = 3 + (2 if mobility in {"SLOW", "ASSISTED"} else 0)
                leave_delay = 0
                leg_start = now + timedelta(minutes=step * 18)
                add(
                    EventType.DEPARTED_LOCATION,
                    encounter_id,
                    leg_start,
                    readiness_state=ReadinessState.IN_TRANSIT,
                    resource_id=resource_id,
                    resource_pool_id=resource_id,
                    service_group_id=service_group_id,
                    service_code=service_code,
                    modality=modality,
                    event_value_min=float(travel),
                    **common,
                )
                if navigation == "WRONG_WAY" and step == 1:
                    add(EventType.ZONE_ENTERED, encounter_id, leg_start + timedelta(minutes=1), resource_id="DET-01", service_group_id=service_group_id, **common)
                    add(EventType.ZONE_EXITED, encounter_id, leg_start + timedelta(minutes=3), resource_id="DET-01", service_group_id=service_group_id, **common)
                    travel += 4
                if availability != "CONTINUE" and step == 1:
                    leave_delay = 4 + (absolute_index % 9)
                    expected = leg_start + timedelta(minutes=leave_delay + (0 if absolute_index % 5 else 3))
                    add(
                        EventType.TEMPORARY_LEAVE_STARTED,
                        encounter_id,
                        leg_start + timedelta(minutes=1),
                        readiness_state=ReadinessState.TEMPORARILY_UNAVAILABLE,
                        service_group_id=service_group_id,
                        expected_return_at=expected if absolute_index % 10 < 6 else None,
                        event_value_min=float(leave_delay),
                        **common,
                    )
                    add(
                        EventType.TEMPORARY_LEAVE_ENDED,
                        encounter_id,
                        leg_start + timedelta(minutes=1 + leave_delay),
                        readiness_state=ReadinessState.RETURNING,
                        service_group_id=service_group_id,
                        event_value_min=float(leave_delay),
                        **common,
                    )
                arrival = leg_start + timedelta(minutes=travel + leave_delay)
                add(
                    EventType.ARRIVED_LOCATION,
                    encounter_id,
                    arrival,
                    readiness_state=ReadinessState.AT_DESTINATION,
                    resource_id=resource_id,
                    resource_pool_id=resource_id,
                    service_group_id=service_group_id,
                    service_code=service_code,
                    modality=modality,
                    event_value_min=float(travel),
                    **common,
                )
                add(EventType.QUEUE_JOINED, encounter_id, arrival + timedelta(minutes=1), readiness_state=ReadinessState.READY_IN_QUEUE, resource_id=resource_id, resource_pool_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, **common)
                call_time = arrival + timedelta(minutes=5 + step + (absolute_index % 4))
                if availability in {"LEFT_BUILDING", "WAIT_COMPANION"} and step == 1:
                    add(EventType.PATIENT_NOT_READY, encounter_id, call_time, readiness_state=ReadinessState.TEMPORARILY_UNAVAILABLE, resource_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, **common)
                    call_time += timedelta(minutes=5)
                add(EventType.PATIENT_CALLED, encounter_id, call_time, readiness_state=ReadinessState.READY_IN_QUEUE, resource_id=resource_id, resource_pool_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, **common)
                service_start = call_time + timedelta(minutes=1)
                service_min = 6 + step * 2 + (absolute_index % 7)
                add(EventType.SERVICE_STARTED, encounter_id, service_start, readiness_state=ReadinessState.IN_SERVICE, resource_id=resource_id, resource_pool_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, **common)
                service_end = service_start + timedelta(minutes=service_min)
                add(EventType.SERVICE_COMPLETED, encounter_id, service_end, readiness_state=ReadinessState.WAITING_RESULT, resource_id=resource_id, resource_pool_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, event_value_min=float(service_min), **common)
                if modality in {"lab", "imaging"}:
                    add(EventType.RESULT_READY, encounter_id, service_end + timedelta(minutes=8 + step * 3), readiness_state=ReadinessState.WAITING_RESULT, resource_id=resource_id, resource_pool_id=resource_id, service_group_id=service_group_id, service_code=service_code, modality=modality, **common)
                now = service_end

            if connectivity == "OFFLINE":
                add(EventType.APP_WENT_OFFLINE, encounter_id, now + timedelta(minutes=1), readiness_state=ReadinessState.UNKNOWN, **common)

    return pd.DataFrame(rows).sort_values(["event_time", "event_id"]).reset_index(drop=True)


def _scenario_for(config: RunConfig, seed: int, patient_index: int) -> str:
    bucket = ((patient_index * 37 + seed) % 100) / 100
    if bucket < config.simulation.normal_scenario_share:
        return "NORMAL"
    if bucket < config.simulation.normal_scenario_share + config.simulation.behavior_scenario_share:
        return "BEHAVIOR"
    return "INCIDENT"


def _availability_for(scenario_name: str, absolute_index: int) -> str:
    if scenario_name == "NORMAL":
        return "CONTINUE"
    if scenario_name == "INCIDENT":
        return "CONTINUE" if absolute_index % 2 else "PHONE"
    return AVAILABILITY[1 + absolute_index % (len(AVAILABILITY) - 1)]
