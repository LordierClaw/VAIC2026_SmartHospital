from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
FEATURE_GROUP_COLUMNS = {
    "behavior": {
        "mobility_band",
        "readiness_state",
        "explicit_return_delay_min",
        "appointment_source",
        "shift",
    },
    "complexity": {
        "travel_p90",
        "service_group_count",
        "expected_work_units",
        "specialty",
    },
    "projected_load": {
        "workload_ahead_min",
        "active_server_count",
        "incident_regime",
    },
}


@dataclass
class ModelBundle:
    feature_names: list[str]
    wait_offsets: dict[str, float] = field(default_factory=lambda: {"p10": -4.0, "p50": 0.0, "p90": 4.0})
    ready_offsets: dict[str, float] = field(default_factory=lambda: {"p10": -2.0, "p50": 0.0, "p90": 2.0})
    ready_threshold: float = 12.0
    model_family: str = "statistical_fallback"
    wait_model: Any | None = None
    ready_delay_model: Any | None = None
    ready_classifier: Any | None = None
    cat_features: list[int] = field(default_factory=list)

    def predict(self, frame: pd.DataFrame) -> pd.DataFrame:
        fallback = self._fallback_predict(frame)
        if self.wait_model is None:
            return fallback
        try:
            features = _feature_frame(frame, self.feature_names)
            wait = _apply_offsets(
                _quantile_prediction(self.wait_model.predict(features), fallback[["wait_p10", "wait_p50", "wait_p90"]]),
                self.wait_offsets,
            )
            if self.ready_delay_model is None:
                ready = fallback[["ready_delay_p10", "ready_delay_p50", "ready_delay_p90"]].to_numpy(float)
            else:
                ready = _apply_offsets(
                    _quantile_prediction(
                        self.ready_delay_model.predict(features),
                        fallback[["ready_delay_p10", "ready_delay_p50", "ready_delay_p90"]],
                    ),
                    self.ready_offsets,
                )
            if self.ready_classifier is None:
                probability = fallback["ready_probability"].to_numpy(float)
            else:
                probability = np.asarray(self.ready_classifier.predict_proba(features))[:, 1]
            return pd.DataFrame({
                "wait_p10": wait[:, 0],
                "wait_p50": wait[:, 1],
                "wait_p90": wait[:, 2],
                "ready_delay_p10": ready[:, 0],
                "ready_delay_p50": ready[:, 1],
                "ready_delay_p90": ready[:, 2],
                "ready_probability": np.clip(probability, 0, 1),
            }, index=frame.index)
        except Exception:
            return fallback

    def _fallback_predict(self, frame: pd.DataFrame) -> pd.DataFrame:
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
            "cat_features": self.cat_features,
        }
        models = {
            "wait_multi_quantile.cbm": self.wait_model,
            "ready_delay_multi_quantile.cbm": self.ready_delay_model,
            "ready_when_called.cbm": self.ready_classifier,
        }
        for name, model in models.items():
            path = artifact_dir / name
            if model is not None and hasattr(model, "save_model"):
                model.save_model(str(path))
            else:
                path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        (artifact_dir / "model_bundle.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def feature_importance(self) -> pd.DataFrame:
        if not self.feature_names:
            return pd.DataFrame(columns=["feature", "importance"])
        values = np.ones(len(self.feature_names), dtype=float)
        if self.wait_model is not None and hasattr(self.wait_model, "get_feature_importance"):
            try:
                values = np.asarray(self.wait_model.get_feature_importance(), dtype=float)
            except Exception:
                values = np.ones(len(self.feature_names), dtype=float)
        return (
            pd.DataFrame({"feature": self.feature_names, "importance": values[: len(self.feature_names)]})
            .sort_values("importance", ascending=False)
            .reset_index(drop=True)
        )


def train_model_bundle(
    train: pd.DataFrame,
    calibration: pd.DataFrame,
    preset: str,
    feature_groups: set[str],
    artifact_dir: Path | None = None,
) -> ModelBundle:
    del preset
    usable = train[train.get("label_available", True).astype(bool)] if "label_available" in train else train
    feature_names = _feature_names(usable, feature_groups)
    bundle = ModelBundle(feature_names=feature_names)
    if "patient_ready_delay_min" in usable and not usable.empty:
        bundle.ready_threshold = float(pd.to_numeric(usable["patient_ready_delay_min"], errors="coerce").quantile(0.65))
    if CATBOOST_AVAILABLE and not usable.empty and feature_names:
        bundle = _train_catboost_bundle(usable, calibration, feature_names, bundle)
    bundle = calibrate_model_bundle(bundle, calibration)
    if artifact_dir is not None:
        bundle.write_artifacts(Path(artifact_dir))
    return bundle


def load_model_bundle(artifact_dir: Path) -> ModelBundle:
    payload = json.loads((Path(artifact_dir) / "model_bundle.json").read_text(encoding="utf-8"))
    bundle = ModelBundle(
        feature_names=list(payload.get("feature_names", [])),
        wait_offsets=dict(payload.get("wait_offsets", {"p10": -4.0, "p50": 0.0, "p90": 4.0})),
        ready_offsets=dict(payload.get("ready_offsets", {"p10": -2.0, "p50": 0.0, "p90": 2.0})),
        ready_threshold=float(payload.get("ready_threshold", 12.0)),
        model_family=str(payload.get("model_family", "statistical_fallback")),
        cat_features=list(payload.get("cat_features", [])),
    )
    if CATBOOST_AVAILABLE and bundle.model_family == "catboost_multi_quantile":
        bundle.wait_model = _load_catboost(CatBoostRegressor, Path(artifact_dir) / "wait_multi_quantile.cbm")
        bundle.ready_delay_model = _load_catboost(CatBoostRegressor, Path(artifact_dir) / "ready_delay_multi_quantile.cbm")
        bundle.ready_classifier = _load_catboost(CatBoostClassifier, Path(artifact_dir) / "ready_when_called.cbm")
    return bundle


def _train_catboost_bundle(train: pd.DataFrame, calibration: pd.DataFrame, feature_names: list[str], fallback: ModelBundle) -> ModelBundle:
    del calibration
    try:
        features = _feature_frame(train, feature_names)
        cat_features = [index for index, name in enumerate(feature_names) if features[name].dtype == object]
        wait = CatBoostRegressor(
            loss_function="MultiQuantile:alpha=0.1,0.5,0.9",
            iterations=80,
            depth=4,
            learning_rate=0.08,
            random_seed=2026,
            allow_writing_files=False,
            verbose=False,
        )
        ready_delay = CatBoostRegressor(
            loss_function="MultiQuantile:alpha=0.1,0.5,0.9",
            iterations=80,
            depth=4,
            learning_rate=0.08,
            random_seed=2026,
            allow_writing_files=False,
            verbose=False,
        )
        wait.fit(features, pd.to_numeric(train["queue_wait_if_ready_min"], errors="coerce").fillna(0), cat_features=cat_features)
        ready_delay.fit(features, pd.to_numeric(train["patient_ready_delay_min"], errors="coerce").fillna(0), cat_features=cat_features)
        ready_classifier = None
        ready_y = pd.to_numeric(train["ready_when_called"], errors="coerce").fillna(0).astype(int)
        if ready_y.nunique() > 1:
            ready_classifier = CatBoostClassifier(
                loss_function="Logloss",
                iterations=80,
                depth=4,
                learning_rate=0.08,
                random_seed=2026,
                allow_writing_files=False,
                verbose=False,
            )
            ready_classifier.fit(features, ready_y, cat_features=cat_features)
        return ModelBundle(
            feature_names=feature_names,
            wait_offsets={"p10": 0.0, "p50": 0.0, "p90": 0.0},
            ready_offsets={"p10": 0.0, "p50": 0.0, "p90": 0.0},
            ready_threshold=fallback.ready_threshold,
            model_family="catboost_multi_quantile",
            wait_model=wait,
            ready_delay_model=ready_delay,
            ready_classifier=ready_classifier,
            cat_features=cat_features,
        )
    except Exception:
        return fallback


def _load_catboost(cls: Any, path: Path) -> Any | None:
    if cls is None or not path.exists():
        return None
    try:
        model = cls()
        model.load_model(str(path))
        return model
    except Exception:
        return None


def _feature_names(frame: pd.DataFrame, feature_groups: set[str] | None = None) -> list[str]:
    safe = [name for name in frame.columns if name not in TARGET_COLUMNS and name not in BLOCKED_FEATURES]
    if not feature_groups:
        return safe
    allowed: set[str] = set()
    for group in feature_groups:
        allowed.update(FEATURE_GROUP_COLUMNS.get(group, set()))
    selected = [name for name in safe if name in allowed]
    return selected or safe


def _feature_frame(frame: pd.DataFrame, feature_names: list[str]) -> pd.DataFrame:
    features = frame.reindex(columns=feature_names).copy()
    for column in feature_names:
        if pd.api.types.is_numeric_dtype(features[column]):
            features[column] = pd.to_numeric(features[column], errors="coerce").fillna(0.0)
        else:
            features[column] = features[column].fillna("missing").astype(str)
    return features


def _quantile_prediction(raw: object, fallback: pd.DataFrame) -> np.ndarray:
    values = np.asarray(raw, dtype=float)
    if values.ndim == 1:
        values = values.reshape(len(fallback), -1)
    if values.shape[1] < 3:
        center = values[:, 0] if values.size else fallback.iloc[:, 1].to_numpy(float)
        values = np.column_stack([center - 4.0, center, center + 4.0])
    values = np.maximum(0.0, values[:, :3])
    return np.sort(values, axis=1)


def _apply_offsets(values: np.ndarray, offsets: dict[str, float]) -> np.ndarray:
    adjusted = values + np.array([offsets.get("p10", 0.0), offsets.get("p50", 0.0), offsets.get("p90", 0.0)])
    return np.sort(np.maximum(0.0, adjusted), axis=1)


def _num(frame: pd.DataFrame, column: str, n: int, default: float) -> pd.Series:
    return pd.to_numeric(frame.get(column, pd.Series([default] * n, index=frame.index)), errors="coerce").fillna(default).astype(float)
