from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class SimulationConfig(BaseModel):
    train_days: int
    calibration_days: int
    validation_days: int
    test_days: int
    patients_per_day: int
    start_date: str
    train_seed: int
    calibration_seed: int
    validation_seed: int
    normal_scenario_share: float
    behavior_scenario_share: float
    incident_scenario_share: float


class ModelsConfig(BaseModel):
    quantiles: list[float] = Field(default_factory=lambda: [0.1, 0.5, 0.9])
    thread_count: int
    random_seed: int
    presets: dict[str, dict[str, float | int]]
    early_stopping_rounds: int


class TuningConfig(BaseModel):
    max_presets: int
    max_ablations: int
    min_relative_improvement: float
    stop_after_non_improving_runs: int
    hard_stop_minute: int


class OptimizerConfig(BaseModel):
    horizon_min: int
    timeout_ms: int
    replan_margin_min: float
    projected_assignment_ttl_min: int
    readiness_probability_floor: float


class ReleaseGatesConfig(BaseModel):
    max_unknown_gap_ratio: float = 0.02
    min_wait_mae_skill: float = 0.05
    p90_coverage_min: float = 0.85
    p90_coverage_max: float = 0.95
    min_ready_brier_skill: float = 0.0
    min_completion_reduction: float = 0.05
    max_subgroup_p90_degradation: float = 0.05
    max_hard_violations: int = 0
    max_batch_p95_ms: int = 500


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str
    synthetic_demo_only: bool
    timezone: str
    max_active_patients: int
    max_candidates_per_patient: int
    locked_test_seed: int
    artifact_root: str
    simulation: SimulationConfig
    models: ModelsConfig
    tuning: TuningConfig
    optimizer: OptimizerConfig
    release_gates: ReleaseGatesConfig


def load_config(path: Path) -> RunConfig:
    return RunConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
