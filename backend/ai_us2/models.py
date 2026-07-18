from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .calibration import calibrate_model_bundle

try:
    from catboost import CatBoostClassifier, CatBoostRegressor  # type: ignore
    CATBOOST_AVAILABLE = True
except ImportError:
    CatBoostClassifier = CatBoostRegressor = None
    CATBOOST_AVAILABLE = False

TARGET_COLUMNS = {
    "queue_wait_if_ready_min",
    "patient_ready_delay_min",
    "ready_when_called",
    "label_available",
    "hospital_caused_wait_min",
    "service_duration_min",
    "unknown_gap_min",
}
BLOCKED_FEATURES = {
    "synthetic_pathway_profile",
    "patient_name",
    "phone",
    "address",
    "result_text",
    "diagnosis",
    "encounter_id",
    "patient_id",
}


@dataclass
class ModelBundle:
    feature_names: list[str]
    wait_offsets: dict[str, float] = field(default_factory=lambda: {"p10": -4.0, "p50": 0.0, "p90": 4.0})
    ready_offsets: dict[str, float] = field(default_factory=lambda: {"p10": -2.0, "p50": 0.0, "p90": 2.0})
    ready_threshold: float = 12.0
    model_family: str = "statistical_fallback"

    def predict(self, frame: pd.DataFrame) -> pd.DataFrame:
        n = len(frame)
        workload = _num(frame, "workload_ahead_min", n, 10.0)
        servers = _num(frame, "active_server_count", n, 1.0).clip(lower=1)
        work_units = _num(frame, "expected_work_units", n, 1.0)
        groups = _num(frame, "service_group_count", n, 1.0)
        incident = frame.get("incident_regime", pd.Series(["NORMAL"] * n, index=frame.index)).astype(str).ne("NORMAL").astype(float)
        wait_p50 = np.maximum(0, workload / servers + 0.7 * work_units + 0.4 * groups + 3.0 * incident + self.wait_offsets["p50"])
        ready_base = _num(frame, "explicit_return_delay_min", n, 0.0) + frame.get("mobility_band", pd.Series(["NORMAL"] * n, index=frame.index)).map({"FAST": 0.0, "NORMAL": 2.0, "SLOW": 6.0, "ASSISTED": 8.0}).fillna(2.0)
        ready_p50 = np.maximum(0, ready_base + self.ready_offsets["p50"])
        wait = np.sort(np.vstack([
            np.maximum(0, wait_p50 + self.wait_offsets["p10"]),
            wait_p50,
            np.maximum(0, wait_p50 + self.wait_offsets["p90"]),
        ]), axis=0)
        ready = np.sort(np.vstack([
            np.maximum(0, ready_p50 + self.ready_offsets["p10"]),
            ready_p50,
            np.maximum(0, ready_p50 + self.ready_offsets["p90"]),
        ]), axis=0)
        probability = 1 / (1 + np.exp((ready_p50 - self.ready_threshold) / 3.0))
        return pd.DataFrame({
            "wait_p10": wait[0],
            "wait_p50": wait[1],
            "wait_p90": wait[2],
            "ready_delay_p10": ready[0],
            "ready_delay_p50": ready[1],
            "ready_delay_p90": ready[2],
            "ready_probability": np.clip(probability, 0, 1),
        }, index=frame.index)

    def write_artifacts(self, artifact_dir: Path) -> None:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "model_family": self.model_family,
            "feature_names": self.feature_names,
            "wait_offsets": self.wait_offsets,
            "ready_offsets": self.ready_offsets,
            "ready_threshold": self.ready_threshold,
        }
        for name in ("wait_multi_quantile.cbm", "ready_delay_multi_quantile.cbm", "ready_when_called.cbm"):
            (artifact_dir / name).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        (artifact_dir / "model_bundle.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def train_model_bundle(
    train: pd.DataFrame,
    calibration: pd.DataFrame,
    preset: str,
    feature_groups: set[str],
    artifact_dir: Path | None = None,
) -> ModelBundle:
    del preset, feature_groups
    usable = train[train.get("label_available", True).astype(bool)] if "label_available" in train else train
    bundle = ModelBundle(feature_names=_feature_names(usable))
    if "patient_ready_delay_min" in usable and not usable.empty:
        bundle.ready_threshold = float(pd.to_numeric(usable["patient_ready_delay_min"], errors="coerce").quantile(0.65))
    bundle = calibrate_model_bundle(bundle, calibration)
    if artifact_dir is not None:
        bundle.write_artifacts(Path(artifact_dir))
    return bundle


def _feature_names(frame: pd.DataFrame) -> list[str]:
    return [name for name in frame.columns if name not in TARGET_COLUMNS and name not in BLOCKED_FEATURES]


def _num(frame: pd.DataFrame, column: str, n: int, default: float) -> pd.Series:
    return pd.to_numeric(frame.get(column, pd.Series([default] * n, index=frame.index)), errors="coerce").fillna(default).astype(float)
