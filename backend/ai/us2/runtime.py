from __future__ import annotations

import json
import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .optimizer import Candidate, optimize_route


ROOT = Path(__file__).resolve().parent
DEFAULT_ARTIFACT_DIR = ROOT / "artifacts" / "current"
FEATURE_VERSION = "us2-route-features-v3"


@dataclass(frozen=True)
class Quantiles:
    p50: float
    p90: float


class _CatalogPredictor:
    source = "heuristic"
    model_version = "catalog-queue-v1"

    def predict(self, feature: dict[str, Any]) -> dict[str, Quantiles]:
        wait = max(0.0, float(feature["queue_wait_min"]))
        service = max(1.0, float(feature["avg_service_min"]))
        tat = max(0.0, float(feature["max_tat_min"]))
        return {
            "wait": Quantiles(wait, max(wait + 5.0, wait * 1.5)),
            "service": Quantiles(service, max(service + 3.0, service * 1.35)),
            "tat": Quantiles(tat, max(tat + 5.0, tat * 1.20)),
        }


class _CatBoostPredictor:
    source = "model"

    def __init__(self, artifact_dir: Path, manifest: dict[str, Any]) -> None:
        from catboost import CatBoostRegressor  # type: ignore[import-not-found]

        self.manifest = manifest
        self.model_version = str(manifest["model_version"])
        self.feature_order = list(manifest["feature_order"])
        self.models: dict[str, Any] = {}
        for target in ("wait", "service", "tat"):
            model = CatBoostRegressor()
            model.load_model(str(artifact_dir / f"{target}.cbm"))
            self.models[target] = model

    def predict(self, feature: dict[str, Any]) -> dict[str, Quantiles]:
        row = [[feature.get(name, "") for name in self.feature_order]]
        output: dict[str, Quantiles] = {}
        calibration = self.manifest.get("calibration", {})
        for target, model in self.models.items():
            prediction = model.predict(row)[0]
            values = prediction.tolist() if hasattr(prediction, "tolist") else list(prediction)
            offsets = calibration.get(target, {})
            p50 = max(0.0, float(values[0]) + float(offsets.get("p50_offset", 0)))
            p90 = max(p50, float(values[1]) + float(offsets.get("p90_offset", 0)))
            output[target] = Quantiles(p50, p90)
        return output


class RouteRecommender:
    def __init__(self, artifact_dir: Path | None = None) -> None:
        configured = os.getenv("US2_MODEL_DIR")
        self.artifact_dir = artifact_dir or (Path(configured) if configured else DEFAULT_ARTIFACT_DIR)
        self.predictor: _CatalogPredictor | _CatBoostPredictor = _CatalogPredictor()
        self.fallback_reason: str | None = "MODEL_ARTIFACT_UNAVAILABLE"
        manifest_path = self.artifact_dir / "manifest.json"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest.get("active") is not True:
                    self.fallback_reason = "MODEL_OFFLINE_GATE_FAILED"
                elif manifest.get("feature_version") != FEATURE_VERSION:
                    self.fallback_reason = "FEATURE_VERSION_MISMATCH"
                else:
                    self.predictor = _CatBoostPredictor(self.artifact_dir, manifest)
                    self.fallback_reason = None
            except Exception:
                self.predictor = _CatalogPredictor()
                self.fallback_reason = "MODEL_LOAD_FAILED"

    @staticmethod
    def _feature_for(group: dict[str, Any]) -> dict[str, Any]:
        return {
            "room_code": group["room"]["code"],
            "service_codes": ",".join(sorted(task.get("service_code") or "UNKNOWN" for task in group.get("tasks", []))),
            "queue_ahead": group.get("queue_ahead_snapshot", group.get("queue_ahead", 0)),
            "queued_work_min": group.get("queued_work_min", group.get("queue_wait_min", 0)),
            "queue_wait_min": group.get("queue_wait_min", 0),
            "active_cases": group.get("active_cases", 0),
            "active_staff": group.get("active_staff", 1),
            "equipment_available": group.get("equipment_available", 1),
            "hour": group.get("prediction_hour", 8),
            "weekday": group.get("prediction_weekday", 0),
            "is_peak": group.get("is_peak", 0),
            "group_size": len(group.get("tasks", [])),
            "avg_service_min": group.get("avg_service_min", 10),
            "max_tat_min": group.get("max_tat_min", 15),
            "travel_min": group.get("travel_min", 0),
            "arrival_offset_min": 0,
            "priority": group.get("priority", "routine"),
        }

    @staticmethod
    def _features_valid(feature: dict[str, Any]) -> bool:
        numeric = (
            "queue_ahead", "queued_work_min", "queue_wait_min", "active_cases", "active_staff",
            "equipment_available", "hour", "weekday", "is_peak", "group_size", "avg_service_min",
            "max_tat_min", "travel_min", "arrival_offset_min",
        )
        try:
            values = {name: float(feature[name]) for name in numeric}
        except (KeyError, TypeError, ValueError):
            return False
        return (
            all(math.isfinite(value) and value >= 0 for value in values.values())
            and values["active_staff"] >= 1
            and 0 <= values["hour"] <= 23
            and 0 <= values["weekday"] <= 6
            and values["group_size"] >= 1
            and bool(feature.get("room_code"))
            and bool(feature.get("service_codes"))
        )

    def _recommend_with(
        self,
        groups: list[dict[str, Any]],
        current_room: dict[str, Any] | None,
        predictor: _CatalogPredictor | _CatBoostPredictor,
        fallback_reason: str | None,
        *,
        allow_invalid_features: bool = False,
        mobility_multiplier: float = 1.0,
    ) -> dict[str, Any]:
        active = [group for group in groups if group["status"] == "queued" and group.get("eligible", True)]
        predictions: dict[int, dict[str, int]] = {}
        candidates: list[Candidate] = []
        for group in active:
            feature = self._feature_for(group)
            if not self._features_valid(feature):
                if not allow_invalid_features:
                    raise ValueError("Invalid online US2 feature snapshot")
                for name, default in (("queue_ahead", 0), ("queued_work_min", 0), ("queue_wait_min", 0), ("active_cases", 0), ("active_staff", 1), ("equipment_available", 1), ("hour", 8), ("weekday", 0), ("is_peak", 0), ("group_size", 1), ("avg_service_min", 10), ("max_tat_min", 15), ("travel_min", 0), ("arrival_offset_min", 0)):
                    try:
                        value = float(feature.get(name, default))
                    except (TypeError, ValueError):
                        value = default
                    feature[name] = default if not math.isfinite(value) or value < 0 else value
                feature["active_staff"] = max(1, feature["active_staff"])
                feature["group_size"] = max(1, feature["group_size"])
                feature["hour"] = min(23, feature["hour"])
                feature["weekday"] = min(6, feature["weekday"])
                feature["service_codes"] = feature["service_codes"] or "UNKNOWN"
            values = predictor.predict(feature)
            prediction = {
                "predicted_wait_p50_min": int(round(values["wait"].p50)),
                "predicted_wait_p90_min": int(round(values["wait"].p90)),
                "predicted_service_p50_min": int(round(values["service"].p50)),
                "predicted_service_p90_min": int(round(values["service"].p90)),
                "predicted_result_tat_p50_min": int(round(values["tat"].p50)),
                "predicted_result_tat_p90_min": int(round(values["tat"].p90)),
            }
            predictions[group["room_id"]] = prediction
            candidates.append(Candidate(
                room_id=group["room_id"], room=group["room"],
                wait_p50=values["wait"].p50, wait_p90=values["wait"].p90,
                service_p50=values["service"].p50, service_p90=values["service"].p90,
                tat_p50=values["tat"].p50, tat_p90=values["tat"].p90,
                must_follow_room_ids=tuple(sorted(set(group.get("must_follow_room_ids", ())))),
            ))
        optimized = optimize_route(candidates, current_room, mobility_multiplier=mobility_multiplier)
        route = optimized["route_room_ids"]
        reason_codes: list[str] = []
        if route:
            first = predictions[route[0]]
            if first["predicted_wait_p90_min"] <= min(item["predicted_wait_p90_min"] for item in predictions.values()):
                reason_codes.append("LOWER_P90_WAIT")
            if first["predicted_result_tat_p90_min"] >= max(item["predicted_result_tat_p90_min"] for item in predictions.values()):
                reason_codes.append("PRIORITIZE_LONG_TAT")
            if not reason_codes:
                reason_codes.append("LOWER_EXPECTED_COMPLETION")
        return {
            **optimized,
            "group_predictions": predictions,
            "source": predictor.source,
            "model_version": predictor.model_version,
            "feature_version": FEATURE_VERSION,
            "fallback_reason": fallback_reason,
            "reason_codes": reason_codes,
        }

    def recommend(
        self,
        groups: list[dict[str, Any]],
        current_room: dict[str, Any] | None,
        *,
        mobility_multiplier: float = 1.0,
    ) -> dict[str, Any]:
        try:
            mobility_multiplier = float(mobility_multiplier)
            mobility_valid = math.isfinite(mobility_multiplier) and mobility_multiplier >= 1
        except (TypeError, ValueError):
            mobility_valid = False
        if not mobility_valid:
            return self._recommend_with(
                groups, current_room, _CatalogPredictor(), "MOBILITY_PROFILE_INVALID",
                mobility_multiplier=1.0,
            )
        try:
            return self._recommend_with(
                groups, current_room, self.predictor, self.fallback_reason,
                mobility_multiplier=mobility_multiplier,
            )
        except ValueError:
            return self._recommend_with(
                groups, current_room, _CatalogPredictor(), "FEATURE_SNAPSHOT_INVALID",
                allow_invalid_features=True, mobility_multiplier=mobility_multiplier,
            )
        except Exception:
            # A transient inference error must not permanently disable a loaded model.
            return self._recommend_with(
                groups, current_room, _CatalogPredictor(), "INFERENCE_FAILED",
                mobility_multiplier=mobility_multiplier,
            )


_instance: RouteRecommender | None = None
_lock = threading.Lock()


def get_route_recommender() -> RouteRecommender:
    global _instance
    with _lock:
        if _instance is None:
            _instance = RouteRecommender()
        return _instance
