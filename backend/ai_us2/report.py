from __future__ import annotations

import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000a49444154789c6360000002000100ffff0300000600"
    "05bf73a60000000049454e44ae426082"
)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", delete=False, dir=path.parent, encoding="utf-8") as tmp:
        json.dump(payload, tmp, ensure_ascii=False, indent=2, default=str)
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)


def write_report(path: Path, manifest: dict[str, Any], summary: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = f"""# US2 Evaluation

## Executive result
Champion: `{manifest["champion"]}`. Final status: `{manifest["final_status"]}`.
Model family: `{manifest.get("model_family", "unknown")}`.

## Scope and synthetic-only warning
`synthetic_demo_only=true`; this is not evidence of real-world clinical or operational effectiveness.

## Data/audit quality
Events: `{summary["event_rows"]}`. Snapshots: `{summary["snapshot_rows"]}`. Labels: `{summary["label_rows"]}`.

## Split and leakage controls
Feature snapshots require `max_feature_available_time <= prediction_time`; future leakage violations: `{summary["future_leakage_violations"]}`.

## Prediction comparison
Wait MAE: `{summary["wait_mae"]}`. P90 coverage: `{summary["p90_coverage"]}`. WIS: `{summary["wis"]}`.

## Readiness/missed-call comparison
Ready probability is produced by the fallback bundle; missed-call reduction is `{summary["missed_call_reduction"]}`.

## End-to-end policy comparison
Completion reduction: `{summary["completion_reduction"]}`. Champion may remain a baseline.

## Resource balance
Hard violations: `{summary["hard_violations"]}`. Solver latency ms: `{summary["batch_p95_ms"]}`.

## Scenario resilience
Critical scenario failures: `{summary["critical_scenario_failures"]}`.

## Subgroup non-inferiority
Worst subgroup p90 degradation: `{summary["worst_subgroup_p90_degradation"]}`.

## Latency/SLO
100-patient batch smoke is covered by `pytest -q backend/tests/ai_us2`.

## US2-OVS and hard gates
Status: `{manifest["final_status"]}`. Score: `{summary["us2_ovs_score"]}`.

## Champion decision
`{manifest["champion_reason"]}`

## Failure analysis
Fallback model path is used when CatBoost/OR-Tools are unavailable or when the learned policy fails release gates.

## Next highest-value step with real instrumentation
Collect real queue episodes, patient readiness actions, and result-ready timestamps before production claims.

## Reproduction command
`python -m backend.ai_us2.cli run-all --config backend/ai_us2/configs/demo_4h.yaml`
"""
    path.write_text(text, encoding="utf-8")


def write_placeholder_charts(report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    for name in ("wait_calibration.png", "outcome_comparison.png", "workload_balance.png"):
        (report_dir / name).write_bytes(PNG_1X1)
