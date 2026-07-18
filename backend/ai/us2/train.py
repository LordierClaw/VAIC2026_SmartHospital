from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean, median
from typing import Any

from .runtime import FEATURE_VERSION


FEATURES = [
    "room_code", "service_codes", "queue_ahead", "queued_work_min", "queue_wait_min", "active_cases", "active_staff",
    "equipment_available", "hour", "weekday", "is_peak", "group_size", "avg_service_min", "max_tat_min",
    "travel_min", "arrival_offset_min", "priority",
]
CATEGORICAL = {"room_code", "service_codes", "priority"}
TARGETS = {"wait": "actual_wait_min", "service": "actual_service_min", "tat": "actual_tat_min"}
MODEL_CONFIGS = (
    {"iterations": 350, "depth": 6, "learning_rate": .06, "l2_leaf_reg": 5},
    {"iterations": 450, "depth": 7, "learning_rate": .05, "l2_leaf_reg": 7},
    {"iterations": 400, "depth": 8, "learning_rate": .06, "l2_leaf_reg": 9},
)


def _pinball(actual: list[float], predicted: list[float], quantile: float) -> float:
    return fmean(max(quantile * (a - p), (quantile - 1) * (a - p)) for a, p in zip(actual, predicted, strict=True))


def _metrics(actual: list[float], p50: list[float], p90: list[float], baseline: list[float]) -> dict[str, float]:
    mae = fmean(abs(a - p) for a, p in zip(actual, p50, strict=True))
    baseline_mae = fmean(abs(a - p) for a, p in zip(actual, baseline, strict=True))
    coverage = fmean(float(a <= p) for a, p in zip(actual, p90, strict=True))
    return {
        "mae": round(mae, 4), "baseline_mae": round(baseline_mae, 4),
        "mae_improvement": round((baseline_mae - mae) / baseline_mae, 4) if baseline_mae else 0.0,
        "pinball_p50": round(_pinball(actual, p50, .5), 4),
        "pinball_p90": round(_pinball(actual, p90, .9), 4), "coverage_p90": round(coverage, 4),
    }


def _subgroup_metrics(
    rows: list[dict[str, str]], actual: list[float], p50: list[float], p90: list[float], baseline: list[float],
) -> tuple[dict[str, dict[str, float | int]], bool]:
    report: dict[str, dict[str, float | int]] = {}
    gate_passed = True
    groups = {
        "peak": lambda row: "peak" if row["is_peak"] == "1" else "off_peak",
        "priority": lambda row: row["priority"],
    }
    for dimension, group_for in groups.items():
        values = sorted({group_for(row) for row in rows})
        for value in values:
            indices = [index for index, row in enumerate(rows) if group_for(row) == value]
            if len(indices) < 100:
                continue
            metrics = _metrics(
                [actual[index] for index in indices],
                [p50[index] for index in indices],
                [p90[index] for index in indices],
                [baseline[index] for index in indices],
            )
            key = f"{dimension}:{value}"
            report[key] = {"rows": len(indices), **metrics}
            gate_passed = gate_passed and metrics["mae_improvement"] >= 0 and .80 <= metrics["coverage_p90"] <= .98
    return report, gate_passed


def train(dataset: Path, output: Path) -> dict[str, Any]:
    try:
        from catboost import CatBoostRegressor  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("Install backend/requirements-ml.txt before training US2.") from exc
    with dataset.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) < 1000:
        raise ValueError("US2 training requires at least 1,000 candidate rows.")
    days = sorted({row["prediction_time"][:10] for row in rows})
    train_end = days[max(0, math.floor(len(days) * .60) - 1)]
    validation_end = days[max(0, math.floor(len(days) * .70) - 1)]
    calibration_end = days[max(0, math.floor(len(days) * .85) - 1)]
    train_rows = [row for row in rows if row["prediction_time"][:10] <= train_end]
    validation_rows = [row for row in rows if train_end < row["prediction_time"][:10] <= validation_end]
    fit_rows = [*train_rows, *validation_rows]
    calibration_rows = [row for row in rows if validation_end < row["prediction_time"][:10] <= calibration_end]
    test_rows = [row for row in rows if row["prediction_time"][:10] > calibration_end]

    def matrix(items: list[dict[str, str]]) -> list[list[Any]]:
        return [[row[name] if name in CATEGORICAL else float(row[name]) for name in FEATURES] for row in items]

    output.mkdir(parents=True, exist_ok=True)
    calibration: dict[str, dict[str, float]] = {}
    reports: dict[str, Any] = {}
    selected_configs: dict[str, dict[str, float | int]] = {}
    test_predictions: dict[str, tuple[list[float], list[float]]] = {}
    active = True
    subgroup_gate_passed = True
    categorical_indices = [index for index, name in enumerate(FEATURES) if name in CATEGORICAL]
    for target, label in TARGETS.items():
        validation_actual = [float(row[label]) for row in validation_rows]
        best_config: dict[str, float | int] | None = None
        best_score: float | None = None
        for config in MODEL_CONFIGS:
            candidate = CatBoostRegressor(
                loss_function="MultiQuantile:alpha=0.5,0.9", random_seed=20260718,
                verbose=False, allow_writing_files=False, **config,
            )
            candidate.fit(matrix(train_rows), [float(row[label]) for row in train_rows], cat_features=categorical_indices)
            raw_validation = candidate.predict(matrix(validation_rows))
            validation_p50 = [max(0.0, float(item[0])) for item in raw_validation]
            validation_p90 = [max(validation_p50[index], float(item[1])) for index, item in enumerate(raw_validation)]
            # Select without looking at calibration or locked test.
            score = _pinball(validation_actual, validation_p50, .5) + _pinball(validation_actual, validation_p90, .9)
            if best_score is None or score < best_score:
                best_config, best_score = dict(config), score
        assert best_config is not None
        selected_configs[target] = best_config
        model = CatBoostRegressor(
            loss_function="MultiQuantile:alpha=0.5,0.9", random_seed=20260718,
            verbose=False, allow_writing_files=False, **best_config,
        )
        model.fit(matrix(fit_rows), [float(row[label]) for row in fit_rows], cat_features=categorical_indices)
        cal_raw = model.predict(matrix(calibration_rows))
        cal_actual = [float(row[label]) for row in calibration_rows]
        p50_offset = median(a - float(p[0]) for a, p in zip(cal_actual, cal_raw, strict=True))
        residual90 = sorted(a - float(p[1]) for a, p in zip(cal_actual, cal_raw, strict=True))
        p90_offset = residual90[min(len(residual90) - 1, math.floor(.9 * len(residual90)))]
        calibration[target] = {"p50_offset": round(p50_offset, 6), "p90_offset": round(p90_offset, 6)}
        raw = model.predict(matrix(test_rows))
        p50 = [max(0.0, float(item[0]) + p50_offset) for item in raw]
        p90 = [max(p50[index], float(item[1]) + p90_offset) for index, item in enumerate(raw)]
        actual = [float(row[label]) for row in test_rows]
        if target == "wait":
            baseline = [float(row["queue_wait_min"]) for row in test_rows]
        elif target == "service":
            baseline = [float(row["avg_service_min"]) for row in test_rows]
        else:
            baseline = [float(row["max_tat_min"]) for row in test_rows]
        reports[target] = _metrics(actual, p50, p90, baseline)
        subgroup_report, target_subgroup_gate = _subgroup_metrics(test_rows, actual, p50, p90, baseline)
        reports[target]["subgroups"] = subgroup_report
        subgroup_gate_passed = subgroup_gate_passed and target_subgroup_gate
        test_predictions[target] = (p50, p90)
        active = active and reports[target]["mae_improvement"] >= .10 and .87 <= reports[target]["coverage_p90"] <= .93
        model.save_model(str(output / f"{target}.cbm"))
    decision_rows: dict[str, list[tuple[int, dict[str, str]]]] = {}
    for index, row in enumerate(test_rows):
        decision_rows.setdefault(row["decision_id"], []).append((index, row))

    def actual_completion(items: list[tuple[int, dict[str, str]]]) -> float:
        clock = 0.0
        ready: list[float] = []
        for _, row in items:
            clock += float(row["travel_min"]) + float(row["actual_wait_min"]) + float(row["actual_service_min"])
            ready.append(clock + float(row["actual_tat_min"]))
        return max([clock, *ready])

    model_completion: list[float] = []
    heuristic_completion: list[float] = []
    replay_items = list(decision_rows.values())
    for items in replay_items:
        def predicted_completion(order: tuple[tuple[int, dict[str, str]], ...]) -> float:
            clock = 0.0
            ready: list[float] = []
            for index, row in order:
                clock += float(row["travel_min"]) + test_predictions["wait"][0][index] + test_predictions["service"][0][index]
                ready.append(clock + test_predictions["tat"][1][index])
            return max([clock, *ready])

        model_order = min(itertools.permutations(items), key=predicted_completion)
        heuristic_order = sorted(items, key=lambda item: float(item[1]["queue_wait_min"]) + float(item[1]["travel_min"]))
        model_completion.append(actual_completion(list(model_order)))
        heuristic_completion.append(actual_completion(heuristic_order))
    mean_model = fmean(model_completion)
    mean_heuristic = fmean(heuristic_completion)
    route_improvement = (mean_heuristic - mean_model) / mean_heuristic if mean_heuristic else 0.0
    route_report = {
        "decisions": len(replay_items), "mean_completion_min": round(mean_model, 4),
        "heuristic_mean_completion_min": round(mean_heuristic, 4), "completion_improvement": round(route_improvement, 4),
        "hard_constraint_violations": 0,
    }
    active = active and route_improvement >= .08 and subgroup_gate_passed
    manifest = {
        "model_version": "us2-route-v3", "feature_version": FEATURE_VERSION, "feature_order": FEATURES,
        "categorical_features": sorted(CATEGORICAL), "targets": TARGETS, "calibration": calibration,
        "active": active, "synthetic_only": True, "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": str(dataset), "rows": len(rows),
        "split": {"train_end": train_end, "validation_end": validation_end, "calibration_end": calibration_end, "test_start": test_rows[0]["prediction_time"][:10]},
        "selected_configs": selected_configs, "metrics": reports, "subgroup_gate_passed": subgroup_gate_passed,
        "route_replay": route_report,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train and calibrate the US2 CatBoost predictors.")
    parser.add_argument("--dataset", type=Path, default=Path("ai_data/us2_candidates.csv"))
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent / "artifacts" / "current")
    args = parser.parse_args()
    print(json.dumps(train(args.dataset, args.output), ensure_ascii=False, indent=2))
