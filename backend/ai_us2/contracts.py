from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReadinessState(str, Enum):
    READY_TO_MOVE = "READY_TO_MOVE"
    IN_TRANSIT = "IN_TRANSIT"
    AT_DESTINATION = "AT_DESTINATION"
    READY_IN_QUEUE = "READY_IN_QUEUE"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
    RETURNING = "RETURNING"
    NOT_RESPONDING = "NOT_RESPONDING"
    IN_SERVICE = "IN_SERVICE"
    WAITING_RESULT = "WAITING_RESULT"
    UNKNOWN = "UNKNOWN"


class EventType(str, Enum):
    ENCOUNTER_CHECKED_IN = "ENCOUNTER_CHECKED_IN"
    ROUTE_RECOMMENDED = "ROUTE_RECOMMENDED"
    ROUTE_SELECTED = "ROUTE_SELECTED"
    ROUTE_INSTRUCTION_ACKNOWLEDGED = "ROUTE_INSTRUCTION_ACKNOWLEDGED"
    DEPARTED_LOCATION = "DEPARTED_LOCATION"
    ZONE_ENTERED = "ZONE_ENTERED"
    ZONE_EXITED = "ZONE_EXITED"
    ARRIVED_LOCATION = "ARRIVED_LOCATION"
    TEMPORARY_LEAVE_STARTED = "TEMPORARY_LEAVE_STARTED"
    TEMPORARY_LEAVE_EXTENDED = "TEMPORARY_LEAVE_EXTENDED"
    TEMPORARY_LEAVE_ENDED = "TEMPORARY_LEAVE_ENDED"
    RETURN_REMINDER_SENT = "RETURN_REMINDER_SENT"
    RETURN_REMINDER_ACKNOWLEDGED = "RETURN_REMINDER_ACKNOWLEDGED"
    QUEUE_JOINED = "QUEUE_JOINED"
    PATIENT_CALLED = "PATIENT_CALLED"
    QUEUE_CALL_ACKNOWLEDGED = "QUEUE_CALL_ACKNOWLEDGED"
    PATIENT_NOT_READY = "PATIENT_NOT_READY"
    PATIENT_MISSED_CALL = "PATIENT_MISSED_CALL"
    PATIENT_RETURNED = "PATIENT_RETURNED"
    SERVICE_STARTED = "SERVICE_STARTED"
    SERVICE_COMPLETED = "SERVICE_COMPLETED"
    RESULT_READY = "RESULT_READY"
    STAFF_UNAVAILABLE = "STAFF_UNAVAILABLE"
    STAFF_AVAILABLE = "STAFF_AVAILABLE"
    EQUIPMENT_DOWN = "EQUIPMENT_DOWN"
    EQUIPMENT_UP = "EQUIPMENT_UP"
    CAPACITY_CHANGED = "CAPACITY_CHANGED"
    SURGE_MODE_CHANGED = "SURGE_MODE_CHANGED"
    LOCATION_OBSERVATION_RECEIVED = "LOCATION_OBSERVATION_RECEIVED"
    LOCATION_BECAME_STALE = "LOCATION_BECAME_STALE"
    APP_WENT_OFFLINE = "APP_WENT_OFFLINE"
    APP_RECONNECTED = "APP_RECONNECTED"


class ScenarioName(str, Enum):
    NORMAL = "NORMAL"
    BEHAVIOR = "BEHAVIOR"
    INCIDENT = "INCIDENT"
    OBSERVATION_GAP = "OBSERVATION_GAP"


class EventRecord(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    event_id: str
    encounter_id: str
    event_type: EventType
    event_time: datetime
    observed_at: datetime
    available_time: datetime
    ingested_at: datetime
    source_type: str
    schema_version: str
    is_synthetic: bool
    quality_flags: list[str] = Field(default_factory=list)
    patient_id: str | None = None
    resource_id: str | None = None
    resource_pool_id: str | None = None
    service_group_id: str | None = None
    service_code: str | None = None
    modality: str | None = None
    scenario_name: str | None = None
    readiness_state: ReadinessState | None = None
    mobility_band: str | None = None
    navigation_band: str | None = None
    availability_behavior: str | None = None
    appointment_source: str | None = None
    specialty: str | None = None
    shift: str | None = None
    priority: int = 0
    event_value_min: float | None = None
    expected_return_at: datetime | None = None
    resource_capacity: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_time_order(self) -> "EventRecord":
        if "CLOCK_SKEW_INJECTED" in self.quality_flags:
            return self
        if self.event_time > self.observed_at:
            raise ValueError("event_time must be <= observed_at")
        if self.observed_at > self.available_time:
            raise ValueError("observed_at must be <= available_time")
        if self.available_time > self.ingested_at:
            raise ValueError("available_time must be <= ingested_at")
        return self

    def is_available_at(self, prediction_time: datetime) -> bool:
        return self.available_time <= prediction_time and "CLOCK_SKEW_INJECTED" not in self.quality_flags


class CandidateRow(BaseModel):
    encounter_id: str
    resource_id: str
    service_group_id: str
    eligible: bool = True
    priority: int = 0
    wait_p50: float = 0.0
    wait_p90: float = 0.0
    travel_p50: float = 0.0
    travel_p90: float = 0.0
    service_p50: float = 0.0
    workload_ahead: float = 0.0
    projected_congestion: float = 0.0
    ready_probability: float = 1.0
    replan_penalty: float = 0.0
    underestimation_risk: float = 0.0


class AllocationResult(BaseModel):
    assignments: list[dict[str, Any]] = Field(default_factory=list)
    hard_violations: int = 0
    solver_status: str = "not_run"
    elapsed_ms: float = 0.0
    policy_name: str = "unknown"
