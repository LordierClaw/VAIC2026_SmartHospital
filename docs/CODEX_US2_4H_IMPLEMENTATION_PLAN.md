# US2 Synthetic-to-Model 4-Hour Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trong tối đa 4 giờ, tạo một pipeline US2 chạy được bằng một lệnh, sinh event hành trình có hành vi người bệnh, xây point-in-time dataset, train baseline/CatBoost, tối ưu next destination cho tối đa 100 người bệnh, đánh giá bằng metric chuyên biệt và xuất report/champion artifact tái lập.

**Post-plan runtime extension:** sau khi pipeline offline hoàn tất, web MVP đã nối artifact accepted vào gợi ý phòng cận lâm sàng qua `US2_AI_RUN_DIR`. Extension này cố ý nhỏ: chỉ thay scorer của `recommended_room_id`, giữ fallback heuristic và vẫn ghi rõ `synthetic_demo_only=true`.

**Architecture:** Triển khai một package độc lập `backend/ai_us2` để không làm vỡ luồng MVP hiện tại. SimPy tạo append-only events; cùng một reducer xây availability/queue/movement episodes và point-in-time features; CatBoost dự báo queue wait, readiness delay và ready-when-called; OR-Tools min-cost flow phân bổ next destination; evaluator so sánh heuristic, model và optimizer trên temporal/scenario holdout. Nếu model không thắng gate, baseline hợp lệ vẫn là champion và pipeline vẫn được coi là hoàn thành đúng.

**Tech Stack:** Python 3.11+, pandas, NumPy, PyArrow, Pydantic 2, SimPy 4.1.1, CatBoost 1.x, scikit-learn 1.x, OR-Tools 9.x, PyYAML, pytest, matplotlib; CPU-only.

## Global Constraints

- Hard stop kỹ thuật: kết thúc ở phút `03:45`, dành 15 phút cuối cho locked test, report và reproducibility; không thêm model mới sau mốc này.
- Tối đa `100` người bệnh hoạt động đồng thời; một decision batch tối đa `800` candidate rows.
- Không sửa business flow trong `backend/app.py` ngoài việc thêm tài liệu/lệnh tùy chọn nếu thực sự cần; package AI phải chạy độc lập.
- Không triển khai Chronos-2, TabPFN, TFT, Moirai, TabDiff, REaLTabFormer, RTLS/HMM, Redis/PostgreSQL, MLflow server, UI, Docker/Kubernetes hoặc reinforcement learning trong sprint này.
- Không dùng random row split. Split theo virtual day + seed + scenario; locked test seed `999` không được dùng trước Task 8.
- Feature chỉ dùng dữ liệu có `available_time <= prediction_time`; test future-sentinel bắt buộc phải pass.
- Tách `hospital_caused_wait_min`, `active_travel_min`, `patient_self_delay_min` và `unknown_gap_min`; không gộp thành một label mơ hồ.
- Raw diagnosis, result text, patient name, phone, address và direct identifier không đi vào feature/model.
- Bác sĩ đã quyết định service bundle; simulator có latent pathway profile nhưng model chỉ thấy service/dependency/preparation feature hợp lệ.
- Hard constraint violation bằng `0`; optimizer luôn có greedy/workload-ahead fallback.
- Mọi run ghi seed, config hash, git commit, Python/package versions, hardware, wall-clock và artifact hashes.
- Không tuyên bố hiệu quả thực tế từ synthetic data. Report phải ghi rõ `synthetic_demo_only=true`.
- TDD cho contract, labels, simulator invariants, optimizer và scoring; performance model được kiểm tra bằng release command, không biến unit test thành benchmark dễ flake.

## Definition of the 4-Hour Deliverable

Lệnh duy nhất:

```bash
python -m backend.ai_us2.cli run-all \
  --config backend/ai_us2/configs/demo_4h.yaml
```

Phải tạo thư mục:

```text
artifacts/us2/${RUN_ID}/
├── manifest.json
├── data/
│   ├── events.parquet
│   ├── snapshots.parquet
│   ├── labels.parquet
│   └── split_manifest.json
├── models/
│   ├── wait_multi_quantile.cbm
│   ├── ready_delay_multi_quantile.cbm
│   ├── ready_when_called.cbm
│   └── model_bundle.json
├── policies/
│   ├── baseline_policy.json
│   └── optimizer_policy.json
├── metrics/
│   ├── summary.json
│   ├── prediction_metrics.json
│   ├── end_to_end_metrics.json
│   ├── scenario_metrics.csv
│   ├── subgroup_metrics.csv
│   └── us2_ovs.json
└── reports/
    ├── us2_evaluation.md
    ├── wait_calibration.png
    ├── outcome_comparison.png
    └── workload_balance.png
```

`manifest.json` phải ghi champion là một trong:

```text
catboost_optimizer
workload_ahead_optimizer
current_heuristic
```

Không được ép `catboost_optimizer` thắng.

## Time Budget and Stop Rules

| Cửa sổ | Task | Exit condition |
| --- | --- | --- |
| `00:00–00:15` | Task 1 | package import được, config validate, contract test pass |
| `00:15–01:00` | Task 2 | simulator sinh đủ behavior/incidents, invariant pass |
| `01:00–01:35` | Task 3 | snapshot/label/conservation/leakage pass |
| `01:35–02:10` | Task 4 | baseline + 3 model artifacts hoặc documented fallback |
| `02:10–02:40` | Task 5 | optimizer/fallback/100-patient smoke pass |
| `02:40–03:15` | Task 6 | metrics + US2-OVS + hard gates pass unit tests |
| `03:15–03:45` | Task 7 | bounded search hoàn tất, config/champion frozen |
| `03:45–04:00` | Task 8 | locked test mở một lần, report và rerun check hoàn tất |

Dừng tuning ngay khi một trong các điều kiện đúng:

1. Hai experiment liên tiếp cải thiện primary validation outcome `<1%`.
2. Đã chạy ba preset và ba group ablation.
3. Đồng hồ đạt `03:45`.
4. Pipeline không deterministic; ưu tiên sửa tái lập hơn thêm experiment.
5. CatBoost không cài/chạy được sau 5 phút xử lý: chuyển sang `HistGradientBoostingRegressor(loss="quantile")` cho ba quantile và `HistGradientBoostingClassifier`, ghi fallback vào manifest.

---

## File Map

### Create

```text
backend/requirements-ai-us2.txt
backend/ai_us2/__init__.py
backend/ai_us2/config.py
backend/ai_us2/contracts.py
backend/ai_us2/simulator.py
backend/ai_us2/features.py
backend/ai_us2/labels.py
backend/ai_us2/baselines.py
backend/ai_us2/models.py
backend/ai_us2/calibration.py
backend/ai_us2/optimizer.py
backend/ai_us2/metrics.py
backend/ai_us2/scoring.py
backend/ai_us2/report.py
backend/ai_us2/cli.py
backend/ai_us2/configs/demo_4h.yaml
backend/tests/ai_us2/test_contracts.py
backend/tests/ai_us2/test_simulator.py
backend/tests/ai_us2/test_features_labels.py
backend/tests/ai_us2/test_models.py
backend/tests/ai_us2/test_optimizer.py
backend/tests/ai_us2/test_metrics_scoring.py
backend/tests/ai_us2/test_e2e.py
```

### Do not modify unless import resolution requires it

```text
backend/app.py
backend/mock_data.py
frontend/**
```

### Responsibility boundaries

- `contracts.py`: enums/Pydantic event, scenario, candidate and result types; không chứa simulation/model logic.
- `simulator.py`: SimPy state/resource/behavior; chỉ xuất normalized `EventRecord` rows.
- `features.py`: point-in-time reducer và candidate snapshot; không đọc future outcome.
- `labels.py`: mature/censored label và time conservation.
- `baselines.py`: ticket count, workload-ahead, empirical readiness.
- `models.py`: train/predict/serialize model bundle; không tối ưu route.
- `optimizer.py`: eligibility, min-cost flow, greedy fallback; chỉ nhận candidate hợp lệ.
- `metrics.py`: raw metrics và subgroup/scenario aggregation.
- `scoring.py`: hard gate + US2-OVS; không train model.
- `report.py`: artifacts, charts, markdown và manifest.
- `cli.py`: orchestration, bounded search, locked-test guard.

---

### Task 1: Scaffold, deterministic config and event contracts

**Timebox:** 15 phút.

**Files:**
- Create: `backend/requirements-ai-us2.txt`
- Create: `backend/ai_us2/__init__.py`
- Create: `backend/ai_us2/config.py`
- Create: `backend/ai_us2/contracts.py`
- Create: `backend/ai_us2/configs/demo_4h.yaml`
- Test: `backend/tests/ai_us2/test_contracts.py`

**Interfaces:**
- Produces: `RunConfig`, `EventRecord`, `ReadinessState`, `EventType`, `ScenarioName`, `CandidateRow`, `AllocationResult`.
- Produces: `load_config(path: Path) -> RunConfig`.
- Later tasks import these names exactly.

- [ ] **Step 1: Add the AI-only dependency file**

Create `backend/requirements-ai-us2.txt`:

```text
numpy>=2.0,<3
pandas>=2.2,<3
pyarrow>=16
pydantic>=2.8,<3
PyYAML>=6,<7
simpy==4.1.1
catboost>=1.2,<2
scikit-learn>=1.5,<2
ortools>=9.10,<10
matplotlib>=3.9,<4
pytest>=8,<9
```

Run:

```bash
python -m pip install -r backend/requirements-ai-us2.txt
```

Expected: exit code `0`; do not spend more than 5 minutes resolving CatBoost. If CatBoost cannot install, keep the import optional and activate sklearn fallback in Task 4.

- [ ] **Step 2: Write failing contract tests**

Create `backend/tests/ai_us2/test_contracts.py`:

```python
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
```

- [ ] **Step 3: Run tests and verify failure**

Run:

```bash
pytest -q backend/tests/ai_us2/test_contracts.py
```

Expected: collection/import failure because `backend.ai_us2` does not exist.

- [ ] **Step 4: Implement config and contracts**

`contracts.py` must define string enums for at least:

```python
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
```

`EventType` must include:

```text
ENCOUNTER_CHECKED_IN
ROUTE_RECOMMENDED
ROUTE_SELECTED
ROUTE_INSTRUCTION_ACKNOWLEDGED
DEPARTED_LOCATION
ZONE_ENTERED
ZONE_EXITED
ARRIVED_LOCATION
TEMPORARY_LEAVE_STARTED
TEMPORARY_LEAVE_EXTENDED
TEMPORARY_LEAVE_ENDED
RETURN_REMINDER_SENT
RETURN_REMINDER_ACKNOWLEDGED
QUEUE_JOINED
PATIENT_CALLED
QUEUE_CALL_ACKNOWLEDGED
PATIENT_NOT_READY
PATIENT_MISSED_CALL
PATIENT_RETURNED
SERVICE_STARTED
SERVICE_COMPLETED
RESULT_READY
STAFF_UNAVAILABLE
STAFF_AVAILABLE
EQUIPMENT_DOWN
EQUIPMENT_UP
CAPACITY_CHANGED
SURGE_MODE_CHANGED
LOCATION_OBSERVATION_RECEIVED
LOCATION_BECAME_STALE
APP_WENT_OFFLINE
APP_RECONNECTED
```

`EventRecord` must validate:

```text
event_time <= observed_at <= available_time <= ingested_at
```

except synthetic fault-injection events marked with quality flag `CLOCK_SKEW_INJECTED`; those rows remain invalid for features and must be rejected by the reducer.

Create `demo_4h.yaml` with exact top-level values:

```yaml
schema_version: "2.0"
synthetic_demo_only: true
timezone: "Asia/Bangkok"
max_active_patients: 100
max_candidates_per_patient: 8
locked_test_seed: 999
artifact_root: "artifacts/us2"

simulation:
  train_days: 8
  calibration_days: 2
  validation_days: 3
  test_days: 3
  patients_per_day: 240
  start_date: "2026-06-01"
  train_seed: 101
  calibration_seed: 201
  validation_seed: 301
  normal_scenario_share: 0.55
  behavior_scenario_share: 0.30
  incident_scenario_share: 0.15

models:
  quantiles: [0.1, 0.5, 0.9]
  thread_count: 8
  random_seed: 20260718
  presets:
    fast: {iterations: 200, depth: 6, learning_rate: 0.08, l2_leaf_reg: 3.0}
    balanced: {iterations: 450, depth: 7, learning_rate: 0.05, l2_leaf_reg: 5.0}
    robust: {iterations: 650, depth: 8, learning_rate: 0.035, l2_leaf_reg: 8.0}
  early_stopping_rounds: 50

tuning:
  max_presets: 3
  max_ablations: 3
  min_relative_improvement: 0.01
  stop_after_non_improving_runs: 2
  hard_stop_minute: 225

optimizer:
  horizon_min: 60
  timeout_ms: 400
  replan_margin_min: 5.0
  projected_assignment_ttl_min: 10
  readiness_probability_floor: 0.55

release_gates:
  max_unknown_gap_ratio: 0.02
  min_wait_mae_skill: 0.05
  p90_coverage_min: 0.85
  p90_coverage_max: 0.95
  min_ready_brier_skill: 0.0
  min_completion_reduction: 0.05
  max_subgroup_p90_degradation: 0.05
  max_hard_violations: 0
  max_batch_p95_ms: 500
```

- [ ] **Step 5: Run contract tests**

Run:

```bash
pytest -q backend/tests/ai_us2/test_contracts.py
```

Expected: `4 passed`.

- [ ] **Step 6: Commit Task 1**

```bash
git add backend/requirements-ai-us2.txt backend/ai_us2 backend/tests/ai_us2/test_contracts.py
git commit -m "feat(us2): add deterministic AI contracts and config"
```

---

### Task 2: Hybrid SimPy simulator with patient behavior and incidents

**Timebox:** 45 phút.

**Files:**
- Create: `backend/ai_us2/simulator.py`
- Test: `backend/tests/ai_us2/test_simulator.py`

**Interfaces:**
- Consumes: `RunConfig`, `EventRecord`, enums from Task 1.
- Produces: `simulate_split(config: RunConfig, split: Literal["train", "calibration", "validation", "test"], allow_locked_test: bool = False) -> pd.DataFrame`.
- Produces event columns matching `EventRecord.model_fields` plus operational metadata.

- [ ] **Step 1: Write simulator tests first**

Create `backend/tests/ai_us2/test_simulator.py`:

```python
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
    events = simulate_split(CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 40})}), "validation")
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


def test_service_complexity_is_not_constant() -> None:
    events = simulate_split(CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 80})}), "validation")
    per_encounter = events.groupby("encounter_id").agg(
        service_groups=("service_group_id", "nunique"),
        modalities=("modality", "nunique"),
    )
    assert per_encounter["service_groups"].max() >= 3
    assert per_encounter["service_groups"].min() <= 1
    assert per_encounter["modalities"].max() >= 2


def test_capacity_never_goes_negative() -> None:
    events = simulate_split(CFG.model_copy(update={"simulation": CFG.simulation.model_copy(update={"validation_days": 1, "patients_per_day": 100})}), "validation")
    capacity_rows = events[events["resource_capacity"].notna()]
    assert (capacity_rows["resource_capacity"] >= 0).all()
```

- [ ] **Step 2: Run tests and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_simulator.py
```

Expected: import failure for `simulator`.

- [ ] **Step 3: Implement deterministic hospital topology and resources**

Use a small graph with four floors and nodes:

```text
REG-01, CL-201, CL-202, CL-203, LAB-105, LAB-106, IMG-201, IMG-202, PHARM-01
```

Define resource pools:

```python
RESOURCE_CAPACITY = {
    "CL-201": 2,
    "CL-202": 1,
    "CL-203": 1,
    "LAB-105": 2,
    "LAB-106": 2,
    "IMG-201": 1,
    "IMG-202": 1,
}
```

Use `simpy.PreemptiveResource` only for pools where urgent preemption is allowed; use `simpy.Resource` elsewhere. Equipment-down and staff-absence processes interrupt capacity and emit events.

- [ ] **Step 4: Implement patient behavior profiles as event-producing processes**

Each encounter samples:

```text
mobility_band: FAST/NORMAL/SLOW/ASSISTED
navigation_band: FAMILIAR/NEEDS_GUIDANCE/WRONG_WAY
availability_behavior: CONTINUE/BREAKFAST/RESTROOM/PHONE/WAIT_COMPANION/LEFT_BUILDING
connectivity: ONLINE/DELAYED/OFFLINE
route_behavior: ACCEPT/ALTERNATIVE/RELUCTANT_TO_REPLAN
```

Required rules:

- `BREAKFAST`, `RESTROOM`, `PHONE`, `WAIT_COMPANION`, `LEFT_BUILDING` emit a bounded `TEMPORARY_LEAVE_STARTED → ENDED` episode.
- `WRONG_WAY` emits at least one additional `ZONE_ENTERED/ZONE_EXITED` detour and longer active travel.
- `OFFLINE` emits `APP_WENT_OFFLINE`; it does **not** automatically emit `PATIENT_MISSED_CALL`.
- Explicit `expected_return_at` is present for roughly 60% of temporary leave episodes and noisy around actual return.
- A patient can be `TEMPORARILY_UNAVAILABLE` while waiting for results without being in a queue.
- If called while unavailable, emit `PATIENT_NOT_READY`; queue handling follows a versioned grace/requeue rule.

- [ ] **Step 5: Implement pathway complexity without exposing the latent profile**

Latent profiles:

```text
SIMPLE
LAB_LIGHT
LAB_HEAVY
IMAGING_LIGHT
IMAGING_HEAVY
MULTIMODAL_PARALLEL
DEPENDENCY_DEEP
LONG_RESULT_CRITICAL_PATH
PREPARATION_CONFLICT
REPEAT_OR_RECOLLECT
```

The event rows may carry `synthetic_pathway_profile` for simulator audit, but `features.py` must never include it. Events must expose only:

```text
service_code, modality, service_group_id, dependency_ids,
preparation_profile, expected_work_units, room/resource pool
```

- [ ] **Step 6: Add scenario packs**

Implement exact names:

```text
NORMAL
PEAK_LOAD
BREAKFAST_DELAY
RESTROOM_BREAK
LEFT_BUILDING
WRONG_WAY
PHONE_OFF
PATIENT_NOT_READY
MIXED_PATHWAY_COMPLEXITY
PREPARATION_CONFLICT
EQUIPMENT_FAILURE
DOCTOR_ABSENCE
URGENT_PREEMPTION
SURGE
OBSERVATION_GAP
COMPOUND_SHOCK
```

The locked test must include `COMPOUND_SHOCK` and at least two combinations not present in train.

- [ ] **Step 7: Validate event invariants inside simulator output**

Before returning a DataFrame, assert:

```text
unique event_id
non-null encounter_id/event_type/event_time/available_time
monotonic event sequence per encounter after sorting
no service start before queue join/arrival where queue is required
no service completion before service start
no capacity below zero
no dependency completion before prerequisite completion
```

Do not repair invalid rows silently; raise `SimulationInvariantError` with encounter/scenario.

- [ ] **Step 8: Run simulator tests**

```bash
pytest -q backend/tests/ai_us2/test_simulator.py
```

Expected: `4 passed`.

- [ ] **Step 9: Commit Task 2**

```bash
git add backend/ai_us2/simulator.py backend/tests/ai_us2/test_simulator.py
git commit -m "feat(us2): simulate patient behavior and hospital incidents"
```

---

### Task 3: Point-in-time features, episode labels and leakage guards

**Timebox:** 35 phút.

**Files:**
- Create: `backend/ai_us2/features.py`
- Create: `backend/ai_us2/labels.py`
- Test: `backend/tests/ai_us2/test_features_labels.py`

**Interfaces:**
- Consumes: normalized events DataFrame.
- Produces: `build_datasets(events: pd.DataFrame, config: RunConfig) -> tuple[pd.DataFrame, pd.DataFrame]` returning `(snapshots, labels)` keyed by `decision_id/candidate_resource_id`.
- Produces: `assert_no_future_leakage(snapshots: pd.DataFrame) -> None`.
- Produces: `validate_time_conservation(labels: pd.DataFrame, tolerance_min: float = 0.1) -> pd.DataFrame`.

- [ ] **Step 1: Write failing tests for the critical label semantics**

Create `backend/tests/ai_us2/test_features_labels.py`:

```python
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from backend.ai_us2.features import assert_no_future_leakage, build_datasets
from backend.ai_us2.labels import validate_time_conservation

UTC = timezone.utc


def _event(event_type: str, minute: int, **extra: object) -> dict[str, object]:
    base = datetime(2026, 7, 18, 1, 0, tzinfo=UTC)
    ts = base + timedelta(minutes=minute)
    return {
        "event_id": f"e-{event_type}-{minute}",
        "encounter_id": "enc-1",
        "journey_step_id": "step-1",
        "service_group_id": "sg-1",
        "queue_episode_id": "q-1",
        "event_type": event_type,
        "event_time": ts,
        "observed_at": ts,
        "available_time": ts,
        "ingested_at": ts,
        "source_type": "test",
        "schema_version": "2.0",
        "is_synthetic": True,
        "resource_id": "LAB-105",
        "candidate_resource_id": "LAB-105",
        **extra,
    }


def test_self_delay_is_not_hospital_wait_or_active_travel() -> None:
    events = pd.DataFrame([
        _event("DEPARTED_LOCATION", 0),
        _event("TEMPORARY_LEAVE_STARTED", 2, reason_code="BREAKFAST"),
        _event("TEMPORARY_LEAVE_ENDED", 12, reason_code="BREAKFAST"),
        _event("ARRIVED_LOCATION", 15),
        _event("QUEUE_JOINED", 15),
        _event("SERVICE_STARTED", 25),
        _event("SERVICE_COMPLETED", 30),
    ])
    _, labels = build_datasets(events, config=None)
    row = labels.iloc[0]
    assert row.patient_self_delay_min == 10
    assert row.active_travel_min == 5
    assert row.hospital_caused_wait_min == 10


def test_future_sentinel_is_rejected() -> None:
    snapshots = pd.DataFrame({
        "prediction_time": [pd.Timestamp("2026-07-18T01:00:00Z")],
        "max_feature_available_time": [pd.Timestamp("2026-07-18T01:01:00Z")],
    })
    with pytest.raises(AssertionError, match="future leakage"):
        assert_no_future_leakage(snapshots)


def test_pathway_complexity_features_are_derived_not_latent() -> None:
    events = pd.DataFrame([
        _event("ROUTE_RECOMMENDED", 0, service_code="CBC", modality="LAB", dependency_depth=0, expected_work_units=1.0),
        _event("ROUTE_RECOMMENDED", 0, event_id="e-2", service_group_id="sg-2", service_code="XRAY", modality="IMAGING", dependency_depth=1, expected_work_units=2.0),
        _event("QUEUE_JOINED", 2),
        _event("SERVICE_STARTED", 5),
        _event("SERVICE_COMPLETED", 10),
    ])
    snapshots, _ = build_datasets(events, config=None)
    assert snapshots["service_group_count"].max() == 2
    assert snapshots["modality_count"].max() == 2
    assert snapshots["max_dependency_depth"].max() == 1
    assert "synthetic_pathway_profile" not in snapshots.columns


def test_conservation_flags_unexplained_time() -> None:
    labels = pd.DataFrame({
        "step_elapsed_min": [30.0],
        "active_travel_min": [5.0],
        "hospital_caused_wait_min": [10.0],
        "patient_self_delay_min": [10.0],
        "service_duration_min": [4.0],
        "known_other_min": [0.0],
    })
    checked = validate_time_conservation(labels, tolerance_min=0.1)
    assert checked.loc[0, "unknown_gap_min"] == pytest.approx(1.0)
    assert checked.loc[0, "time_conservation_ok"] is False
```

- [ ] **Step 2: Run tests and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_features_labels.py
```

Expected: import failure.

- [ ] **Step 3: Implement episode reducers**

Build explicit reducers for:

```text
movement episode: DEPARTED_LOCATION → ARRIVED_LOCATION excluding nested temporary leave
availability episode: TEMPORARY_LEAVE_STARTED → TEMPORARY_LEAVE_ENDED
queue episode: QUEUE_JOINED/ready-at-destination → SERVICE_STARTED or QUEUE_LEFT
service episode: SERVICE_STARTED → SERVICE_COMPLETED
```

If an episode is open at cutoff, set:

```text
is_censored=true
label_available=false
```

Do not median-impute.

- [ ] **Step 4: Build snapshots only from available events**

For each `ROUTE_RECOMMENDED`/decision time and each eligible candidate, derive P0 features:

```text
minute_of_day, day_of_week, peak_flag, meal_window_flag,
time_since_checkin_min,
readiness_state, readiness_state_age_min, explicit_return_delay_min,
location_source, location_confidence, observation_age_sec, location_stale,
mobility_band, assistance_required,
service_count, service_group_count, modality_count, expected_work_units,
max_dependency_depth, critical_path_expected_min,
preparation_profile_count, preparation_conflict_count, long_result_tat_count,
queue_groups_ahead, workload_ahead_min, current_service_remaining_min,
active_server_count, priority_mix, projected_assignment_count,
projected_assignment_workload_min, equipment_available, staff_capacity,
incident_regime, data_quality_flags
```

Also store:

```text
prediction_time
max_feature_event_time
max_feature_available_time
feature_view_version="us2_p0_v2"
```

- [ ] **Step 5: Build labels and conservation audit**

Required labels:

```text
queue_wait_if_ready_min
active_travel_min
patient_ready_delay_min
patient_self_delay_min
unknown_gap_min
ready_when_called
call_ack_delay_min
resource_idle_due_patient_absence_min
hospital_caused_wait_min
service_duration_min
result_tat_min
service_start_clock_actual
step_elapsed_min
is_censored
label_available
```

`queue_wait_if_ready_min` begins at `max(queue_joined_at, ready_at_destination_at)`, not at route recommendation.

- [ ] **Step 6: Add future-sentinel leakage test to builder**

During tests, inject a column/event available 1 minute after prediction. The builder must either omit it or fail `assert_no_future_leakage`; it must never silently include the value.

- [ ] **Step 7: Run feature/label tests**

```bash
pytest -q backend/tests/ai_us2/test_features_labels.py
```

Expected: `4 passed`.

- [ ] **Step 8: Commit Task 3**

```bash
git add backend/ai_us2/features.py backend/ai_us2/labels.py backend/tests/ai_us2/test_features_labels.py
git commit -m "feat(us2): build point-in-time features and decomposed labels"
```

---

### Task 4: Strong baselines, CatBoost quantiles and readiness model

**Timebox:** 35 phút.

**Files:**
- Create: `backend/ai_us2/baselines.py`
- Create: `backend/ai_us2/models.py`
- Create: `backend/ai_us2/calibration.py`
- Test: `backend/tests/ai_us2/test_models.py`

**Interfaces:**
- Produces: `fit_baselines(train: pd.DataFrame) -> BaselineBundle`.
- Produces: `train_model_bundle(train, calibration, preset, feature_groups) -> ModelBundle`.
- Produces: `ModelBundle.predict(frame) -> pd.DataFrame` with exact columns `wait_p10`, `wait_p50`, `wait_p90`, `ready_delay_p10`, `ready_delay_p50`, `ready_delay_p90`, `ready_probability`.
- Produces: `calibrate_model_bundle(bundle, calibration) -> ModelBundle`.

- [ ] **Step 1: Write deterministic model smoke tests**

Create `backend/tests/ai_us2/test_models.py`:

```python
import numpy as np
import pandas as pd

from backend.ai_us2.baselines import fit_baselines
from backend.ai_us2.models import train_model_bundle


def _training_frame(n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    workload = rng.uniform(0, 60, n)
    self_delay = rng.uniform(0, 20, n)
    mobility = rng.choice(["FAST", "NORMAL", "SLOW"], n)
    mobility_penalty = pd.Series(mobility).map({"FAST": 0.0, "NORMAL": 2.0, "SLOW": 6.0}).to_numpy()
    return pd.DataFrame({
        "workload_ahead_min": workload,
        "active_server_count": rng.integers(1, 3, n),
        "mobility_band": mobility,
        "readiness_state": rng.choice(["READY_IN_QUEUE", "RETURNING", "TEMPORARILY_UNAVAILABLE"], n),
        "explicit_return_delay_min": self_delay,
        "service_group_count": rng.integers(1, 5, n),
        "expected_work_units": rng.uniform(1, 8, n),
        "incident_regime": rng.choice(["NORMAL", "PEAK_LOAD"], n),
        "queue_wait_if_ready_min": workload / 1.5 + rng.normal(0, 2, n),
        "patient_ready_delay_min": self_delay + mobility_penalty + rng.normal(0, 1, n),
        "ready_when_called": (self_delay + mobility_penalty < 12).astype(int),
        "label_available": True,
    })


def test_baseline_and_model_return_required_outputs(tmp_path) -> None:
    frame = _training_frame()
    train = frame.iloc[:300]
    calibration = frame.iloc[300:350]
    validation = frame.iloc[350:]
    baseline = fit_baselines(train)
    assert baseline.predict_wait(validation).shape[0] == 50
    bundle = train_model_bundle(train, calibration, preset="fast", feature_groups={"behavior", "complexity", "projected_load"}, artifact_dir=tmp_path)
    pred = bundle.predict(validation)
    assert {"wait_p10", "wait_p50", "wait_p90", "ready_delay_p10", "ready_delay_p50", "ready_delay_p90", "ready_probability"}.issubset(pred.columns)
    assert (pred["wait_p10"] <= pred["wait_p50"]).all()
    assert (pred["wait_p50"] <= pred["wait_p90"]).all()
    assert pred["ready_probability"].between(0, 1).all()


def test_latent_and_identifier_columns_are_never_features(tmp_path) -> None:
    frame = _training_frame()
    frame["synthetic_pathway_profile"] = "SECRET"
    frame["patient_name"] = "Do not use"
    bundle = train_model_bundle(frame.iloc[:300], frame.iloc[300:350], preset="fast", feature_groups={"behavior", "complexity"}, artifact_dir=tmp_path)
    assert "synthetic_pathway_profile" not in bundle.feature_names
    assert "patient_name" not in bundle.feature_names
```

- [ ] **Step 2: Run tests and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_models.py
```

Expected: import failure.

- [ ] **Step 3: Implement baselines**

Implement:

```text
B0 ticket_count_mean_duration
B1 workload_ahead = (remaining current + queued work) / active servers
B2 empirical quantile by resource × time bucket × modality
B3 empirical readiness probability by readiness_state × explicit_return_bucket
```

Use hierarchical fallback from exact group → resource → modality → global. Serialize group statistics to JSON.

- [ ] **Step 4: Implement CatBoost model bundle**

Train:

```text
wait_multi_quantile.cbm
  loss_function = MultiQuantile:alpha=0.1,0.5,0.9
  target = queue_wait_if_ready_min

ready_delay_multi_quantile.cbm
  loss_function = MultiQuantile:alpha=0.1,0.5,0.9
  target = patient_ready_delay_min

ready_when_called.cbm
  loss_function = Logloss
  target = ready_when_called
```

Use categorical names rather than positional indexes. Always pass `random_seed`, `thread_count`, early stopping and validation set. Clip time predictions to `>=0`. Enforce monotonic quantile order after prediction by row-wise sorting only as a final safety repair, and count repairs in metrics.

- [ ] **Step 5: Implement calibration**

For each p10/p50/p90 target, compute residual corrections on calibration slice by overall and high-support resource group. Apply overall correction when group support `<100`.

For classifier, use isotonic calibration only when both classes have at least 50 calibration examples; otherwise use Platt/logistic calibration; if either class has fewer than 20, retain empirical baseline and mark `classifier_fallback=true`.

- [ ] **Step 6: Implement sklearn fallback**

Wrap CatBoost import:

```python
try:
    from catboost import CatBoostClassifier, CatBoostRegressor
    CATBOOST_AVAILABLE = True
except ImportError:
    CATBOOST_AVAILABLE = False
```

If unavailable, train one `HistGradientBoostingRegressor(loss="quantile", quantile=q)` per quantile after one-hot/ordinal preprocessing, plus `HistGradientBoostingClassifier`. Artifact manifest must say `model_family=sklearn_fallback`.

- [ ] **Step 7: Run model tests**

```bash
pytest -q backend/tests/ai_us2/test_models.py
```

Expected: `2 passed`.

- [ ] **Step 8: Commit Task 4**

```bash
git add backend/ai_us2/baselines.py backend/ai_us2/models.py backend/ai_us2/calibration.py backend/tests/ai_us2/test_models.py
git commit -m "feat(us2): train wait and readiness prediction models"
```

---

### Task 5: Eligibility, min-cost assignment and deterministic fallback

**Timebox:** 30 phút.

**Files:**
- Create: `backend/ai_us2/optimizer.py`
- Test: `backend/tests/ai_us2/test_optimizer.py`

**Interfaces:**
- Consumes candidate rows containing eligibility, predictions, capacity and readiness.
- Produces: `allocate_next_destinations(candidates: pd.DataFrame, timeout_ms: int, policy: str = "model") -> AllocationResult`.
- Produces: `greedy_fallback(candidates: pd.DataFrame) -> AllocationResult`.

- [ ] **Step 1: Write optimizer tests**

Create `backend/tests/ai_us2/test_optimizer.py`:

```python
import pandas as pd

from backend.ai_us2.optimizer import allocate_next_destinations, greedy_fallback


def _candidates() -> pd.DataFrame:
    return pd.DataFrame([
        {"patient_id": "p1", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 5.0, "travel_p90": 2.0, "ready_probability": 0.95, "workload_after": 20.0, "priority": 1},
        {"patient_id": "p1", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 8.0, "travel_p90": 2.0, "ready_probability": 0.95, "workload_after": 10.0, "priority": 1},
        {"patient_id": "p2", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 4.0, "travel_p90": 2.0, "ready_probability": 0.90, "workload_after": 22.0, "priority": 1},
        {"patient_id": "p2", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 10.0, "travel_p90": 2.0, "ready_probability": 0.90, "workload_after": 12.0, "priority": 1},
        {"patient_id": "p3", "resource_id": "LAB-A", "eligible": True, "capacity": 1, "wait_p90": 1.0, "travel_p90": 1.0, "ready_probability": 0.20, "workload_after": 15.0, "priority": 1},
        {"patient_id": "p3", "resource_id": "LAB-B", "eligible": True, "capacity": 1, "wait_p90": 3.0, "travel_p90": 1.0, "ready_probability": 0.20, "workload_after": 8.0, "priority": 1},
    ])


def test_assignment_respects_capacity_and_one_choice_per_patient() -> None:
    result = allocate_next_destinations(_candidates(), timeout_ms=400)
    assigned = pd.DataFrame(result.assignments)
    assert assigned["patient_id"].is_unique
    assert (assigned.groupby("resource_id").size() <= 1).all()
    assert result.hard_violations == 0


def test_low_readiness_patient_is_not_forced_into_immediate_capacity() -> None:
    result = allocate_next_destinations(_candidates(), timeout_ms=400)
    by_patient = {row["patient_id"]: row for row in result.assignments}
    assert by_patient["p3"]["action"] in {"WAIT_RETURN", "REMIND_AND_REEVALUATE"}


def test_ineligible_candidate_is_never_selected() -> None:
    candidates = _candidates()
    candidates.loc[(candidates.patient_id == "p1") & (candidates.resource_id == "LAB-A"), "eligible"] = False
    result = allocate_next_destinations(candidates, timeout_ms=400)
    selected = {(x["patient_id"], x.get("resource_id")) for x in result.assignments}
    assert ("p1", "LAB-A") not in selected


def test_fallback_always_returns_a_safe_result() -> None:
    result = greedy_fallback(_candidates())
    assert result.hard_violations == 0
    assert result.policy_name == "workload_ahead_fallback"
```

- [ ] **Step 2: Run tests and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_optimizer.py
```

Expected: import failure.

- [ ] **Step 3: Implement eligibility filter**

Reject a candidate when any is false:

```text
room supports service
staff/equipment/room available
capacity > 0
preparation compatible
dependency ready or ready before projected arrival
accessible path exists
snapshot not stale
feature/model versions compatible
```

Do not encode these as large soft costs.

- [ ] **Step 4: Implement min-cost flow**

For each ready-enough patient, create source → patient → resource bucket → sink. Integer edge cost:

```text
100 × (
  0.40 × wait_p90
+ 0.15 × travel_p90
+ 0.15 × completion_cvar90
+ 0.10 × workload_after
+ 0.10 × projected_congestion
+ 0.05 × replan_penalty
+ 0.05 × underestimation_risk
)
```

Patients with `ready_probability < readiness_probability_floor` receive action `WAIT_RETURN` or `REMIND_AND_REEVALUATE` unless priority policy requires direct handling. They do not consume immediate room capacity.

- [ ] **Step 5: Implement fallback and timeout behavior**

If solver status is not optimal/feasible within `timeout_ms`, run `greedy_fallback`:

1. sort patients by authorized priority then earliest ready time;
2. choose eligible candidate with smallest `workload_ahead + travel_p90 + readiness_penalty`;
3. decrement capacity;
4. produce `NO_ELIGIBLE_RESOURCE` if none;
5. never throw an unhandled exception to caller.

- [ ] **Step 6: Add 100-patient synthetic load smoke**

In the test file, generate exactly 100 patients × 8 candidates and assert:

```python
assert elapsed_ms < 500
assert result.hard_violations == 0
```

Mark it `@pytest.mark.performance`; do not run it in every tiny unit loop, but include in Task 8.

- [ ] **Step 7: Run optimizer tests**

```bash
pytest -q backend/tests/ai_us2/test_optimizer.py -m "not performance"
```

Expected: `4 passed, 1 deselected` or equivalent.

- [ ] **Step 8: Commit Task 5**

```bash
git add backend/ai_us2/optimizer.py backend/tests/ai_us2/test_optimizer.py
git commit -m "feat(us2): optimize safe next-destination assignments"
```

---

### Task 6: US2-specific metrics, hard gates and operational value score

**Timebox:** 35 phút.

**Files:**
- Create: `backend/ai_us2/metrics.py`
- Create: `backend/ai_us2/scoring.py`
- Test: `backend/tests/ai_us2/test_metrics_scoring.py`

**Interfaces:**
- Produces: `evaluate_predictions(actual, predicted) -> dict[str, float]`.
- Produces: `evaluate_policy(outcomes, baseline_outcomes) -> dict[str, float]`.
- Produces: `evaluate_subgroups(frame, group_columns) -> pd.DataFrame`.
- Produces: `evaluate_hard_gates(metrics, config) -> GateResult`.
- Produces: `compute_us2_ovs(metrics, gates, targets) -> dict[str, object]`.

- [ ] **Step 1: Write metric/scoring tests**

Create `backend/tests/ai_us2/test_metrics_scoring.py`:

```python
import numpy as np

from backend.ai_us2.metrics import interval_coverage, weighted_interval_score
from backend.ai_us2.scoring import compute_us2_ovs, evaluate_hard_gates


def test_interval_metrics_reward_calibrated_narrow_forecast() -> None:
    y = np.array([10.0, 20.0, 30.0])
    p10 = np.array([8.0, 18.0, 28.0])
    p50 = np.array([10.0, 20.0, 30.0])
    p90 = np.array([12.0, 22.0, 32.0])
    assert interval_coverage(y, p10, p90) == 1.0
    assert weighted_interval_score(y, p10, p50, p90).mean() >= 0


def test_hard_violation_rejects_run_even_with_high_score() -> None:
    metrics = {
        "hard_violations": 1,
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": 0.0,
        "batch_p95_ms": 100.0,
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
    }
    gates = evaluate_hard_gates(metrics)
    result = compute_us2_ovs(metrics={**metrics, "completion_reduction": 0.5}, gates=gates)
    assert gates.passed is False
    assert result["status"] == "REJECTED"


def test_score_has_exact_weight_total() -> None:
    metrics = {
        "hard_violations": 0,
        "future_leakage_violations": 0,
        "critical_scenario_failures": 0,
        "unknown_gap_ratio": 0.01,
        "batch_p95_ms": 200.0,
        "solver_success_rate": 1.0,
        "worst_subgroup_p90_degradation": 0.0,
        "completion_reduction": 0.10,
        "hospital_wait_reduction": 0.10,
        "wait_mae_skill": 0.15,
        "p90_coverage": 0.90,
        "ready_brier_skill": 0.10,
        "missed_call_reduction": 0.10,
        "workload_cv_reduction": 0.10,
        "overtime_reduction": 0.05,
        "recommendation_churn": 0.05,
        "incident_recovery_p95_ms": 300.0,
    }
    gates = evaluate_hard_gates(metrics)
    result = compute_us2_ovs(metrics, gates)
    assert gates.passed is True
    assert 0 <= result["score"] <= 100
    assert sum(result["weights"].values()) == 100
```

- [ ] **Step 2: Run tests and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_metrics_scoring.py
```

Expected: import failure.

- [ ] **Step 3: Implement prediction metrics**

Compute and serialize:

```text
MAE, MedAE, signed bias, within_5_min, within_10_min,
p10/p90 coverage, interval width, weighted interval score,
p90 underestimation rate/severity,
Brier score, Brier skill vs empirical baseline, AUPRC, ECE,
quantile crossing/repair rate
```

Do not report R² as primary.

- [ ] **Step 4: Implement audit/process metrics**

Compute:

```text
event_completeness_rate
journey_reconstruction_rate
time_conservation_error_p95
unknown_gap_ratio
queue_episode_integrity_rate
action_outcome_linkage_rate
location_confident_coverage
stale_observation_rate
```

- [ ] **Step 5: Implement end-to-end and resource metrics**

For each policy:

```text
mean/p50/p90/CVaR90 visit remaining time
hospital-caused wait
all-results-ready time
travel minutes/floor changes
missed-call rate
resource idle due patient absence
throughput
workload CV, max-min, Jain index, Gini
overtime, queue HHI
replan/churn/ping-pong
incident recovery and fallback gap
```

Compare each to `current_heuristic` and `workload_ahead` baselines.

- [ ] **Step 6: Implement subgroup non-inferiority**

Group by at least:

```text
mobility_band
appointment_source
pathway_complexity_band
specialty
shift
scenario_name
```

For each, compute outcome benefit relative to the same baseline. `worst_subgroup_p90_degradation` is the maximum relative worsening among groups with at least 50 rows; smaller groups are `insufficient_evidence` and listed separately.

- [ ] **Step 7: Implement hard gates and US2-OVS**

Weights must be exact:

```python
WEIGHTS = {
    "patient_flow": 30,
    "eta_calibration": 20,
    "readiness": 15,
    "resource_balance": 15,
    "stability": 10,
    "resilience_slo": 10,
}
```

Hard gate fails on:

```text
hard_violations > 0
future_leakage_violations > 0
critical_scenario_failures > 0
unknown_gap_ratio > configured threshold outside OBSERVATION_GAP
worst_subgroup_p90_degradation > configured threshold
batch_p95_ms > configured threshold
solver_success_rate < 0.999 for release run
locked_test_used_for_tuning = true
```

A rejected run still gets raw component scores, but status is `REJECTED` and cannot be champion.

- [ ] **Step 8: Run metric/scoring tests**

```bash
pytest -q backend/tests/ai_us2/test_metrics_scoring.py
```

Expected: `3 passed`.

- [ ] **Step 9: Commit Task 6**

```bash
git add backend/ai_us2/metrics.py backend/ai_us2/scoring.py backend/tests/ai_us2/test_metrics_scoring.py
git commit -m "feat(us2): add operational metrics and release gates"
```

---

### Task 7: CLI, bounded improvement loop, reports and artifact lineage

**Timebox:** 30 phút; must end by `03:45`.

**Files:**
- Create: `backend/ai_us2/report.py`
- Create: `backend/ai_us2/cli.py`
- Test: `backend/tests/ai_us2/test_e2e.py`

**Interfaces:**
- Produces: `run_all(config_path: Path, unlock_test: bool = False) -> Path`.
- CLI subcommands: `generate`, `build-dataset`, `train`, `evaluate-validation`, `run-all`, `unlock-test`.
- `run-all` without `--unlock-test` must stop before test and write `frozen_experiment.json`.

- [ ] **Step 1: Write a reduced end-to-end test**

Create `backend/tests/ai_us2/test_e2e.py`:

```python
import json
from pathlib import Path

from backend.ai_us2.cli import run_all


def test_reduced_pipeline_writes_complete_artifact_tree(tmp_path: Path) -> None:
    artifact_dir = run_all(
        Path("backend/ai_us2/configs/demo_4h.yaml"),
        artifact_root=tmp_path,
        reduced=True,
        unlock_test=False,
    )
    assert (artifact_dir / "manifest.json").exists()
    assert (artifact_dir / "data/events.parquet").exists()
    assert (artifact_dir / "data/snapshots.parquet").exists()
    assert (artifact_dir / "data/labels.parquet").exists()
    assert (artifact_dir / "metrics/us2_ovs.json").exists()
    assert (artifact_dir / "reports/us2_evaluation.md").exists()
    manifest = json.loads((artifact_dir / "manifest.json").read_text())
    assert manifest["synthetic_demo_only"] is True
    assert manifest["locked_test_opened"] is False
    assert manifest["champion"] in {"catboost_optimizer", "workload_ahead_optimizer", "current_heuristic"}
```

- [ ] **Step 2: Run test and verify failure**

```bash
pytest -q backend/tests/ai_us2/test_e2e.py
```

Expected: import failure.

- [ ] **Step 3: Implement artifact and manifest helpers**

`manifest.json` must include:

```text
run_id
started_at/finished_at/wall_clock_sec
synthetic_demo_only
config_path/config_sha256
git_commit/git_dirty
python_version/platform/cpu_count/ram_if_available
package_versions
split seeds and virtual date ranges
feature_view_version/label_version/event_schema_version
model family/preset/feature groups/calibration method
locked_test_opened/locked_test_used_for_tuning
champion/champion_reason
all hard gates and US2-OVS
artifact SHA256 hashes
```

Use atomic writes: temporary file then rename.

- [ ] **Step 4: Implement the bounded validation search**

Experiment list is fixed and ordered:

```text
E01 fast + all P0 feature groups
E02 balanced + all P0 feature groups
E03 robust + all P0 feature groups
E04 balanced without behavior
E05 balanced without complexity
E06 balanced without projected_load
```

For each:

1. train on train split;
2. calibrate on calibration split;
3. evaluate on validation split;
4. run optimizer replay/simulator policy evaluation;
5. compute gates and US2-OVS;
6. write one row to `experiments.csv` immediately.

Never use test metrics here. Stop after two non-improving experiments or hard-stop minute.

- [ ] **Step 5: Freeze the experiment before test**

Write `frozen_experiment.json` containing:

```text
selected experiment ID
preset
feature groups
model/calibrator artifact hashes
optimizer weights/replan/readiness thresholds
validation metrics
timestamp
```

After this file exists, code must refuse any further tuning unless a new run ID/config is created.

- [ ] **Step 6: Implement reports and charts**

`us2_evaluation.md` sections:

```text
Executive result
Scope and synthetic-only warning
Data/audit quality
Split and leakage controls
Prediction comparison
Readiness/missed-call comparison
End-to-end policy comparison
Resource balance
Scenario resilience
Subgroup non-inferiority
Latency/SLO
US2-OVS and hard gates
Champion decision
Failure analysis
Next highest-value step with real instrumentation
Reproduction command
```

Use matplotlib only, one chart per figure, no hard-coded color requirement. Report raw values and relative skill; do not show only score.

- [ ] **Step 7: Implement locked-test guard**

`simulate_split(..., "test")` is allowed only when all are true:

```text
--unlock-test supplied
frozen_experiment.json exists
no validation experiment is running
manifest locked_test_opened=false
```

Opening test sets `locked_test_opened=true` atomically before generation. A second open in the same run raises an error.

- [ ] **Step 8: Run reduced end-to-end test**

```bash
pytest -q backend/tests/ai_us2/test_e2e.py
```

Expected: `1 passed` and runtime appropriate for reduced mode.

- [ ] **Step 9: Run all non-performance tests**

```bash
pytest -q backend/tests/ai_us2 -m "not performance"
```

Expected: all tests pass.

- [ ] **Step 10: Commit Task 7**

```bash
git add backend/ai_us2/report.py backend/ai_us2/cli.py backend/tests/ai_us2/test_e2e.py
git commit -m "feat(us2): orchestrate bounded training and evaluation"
```

---

### Task 8: Final 15-minute locked test, verification and handoff

**Timebox:** `03:45–04:00`; no code feature work unless fixing a release-blocking bug.

**Files:**
- Modify only if a verification bug is found: files from Tasks 1–7.
- Produce: final `artifacts/us2/${RUN_ID}/`.

**Interfaces:**
- Uses the frozen champion only.
- Produces the final report and exact reproduction command.

- [ ] **Step 1: Run full tests including performance smoke**

```bash
pytest -q backend/tests/ai_us2
```

Expected:

```text
all tests passed
hard-constraint tests passed
100-patient performance test p95/elapsed below configured 500 ms on this machine
```

If the machine is unusually slow, do not falsify. Record actual hardware and latency; gate fails and champion falls back if required.

- [ ] **Step 2: Run validation pipeline and freeze**

```bash
python -m backend.ai_us2.cli run-all \
  --config backend/ai_us2/configs/demo_4h.yaml
```

Expected: prints artifact directory and states `VALIDATION_FROZEN`; no test metrics yet.

- [ ] **Step 3: Open locked test exactly once**

```bash
RUN_DIR="$(ls -dt artifacts/us2/* | head -1)"
python -m backend.ai_us2.cli unlock-test \
  --config backend/ai_us2/configs/demo_4h.yaml \
  --run-dir "$RUN_DIR"
```

Expected:

```text
LOCKED_TEST_OPENED_ONCE
FINAL_STATUS=ACCEPTED or REJECTED
CHAMPION=catboost_optimizer|workload_ahead_optimizer|current_heuristic
```

- [ ] **Step 4: Check release artifacts and gates**

Run:

```bash
python - <<'PY'
import json
from pathlib import Path

root = max(Path("artifacts/us2").glob("*"), key=lambda p: p.stat().st_mtime)
required = [
    "manifest.json",
    "data/events.parquet",
    "data/snapshots.parquet",
    "data/labels.parquet",
    "metrics/summary.json",
    "metrics/us2_ovs.json",
    "reports/us2_evaluation.md",
]
missing = [name for name in required if not (root / name).exists()]
assert not missing, missing
manifest = json.loads((root / "manifest.json").read_text())
assert manifest["synthetic_demo_only"] is True
assert manifest["locked_test_opened"] is True
assert manifest["champion"] in {"catboost_optimizer", "workload_ahead_optimizer", "current_heuristic"}
print(root)
print(manifest["final_status"], manifest["champion"])
PY
```

Expected: no assertion errors.

- [ ] **Step 5: Reproducibility check without reopening the locked test**

Re-run data generation for train/calibration/validation using a fresh artifact root and compare:

```text
row counts identical
split manifest identical
config hash identical
feature schema identical
validation metrics within 1e-9 for deterministic baselines and within configured tolerance for CatBoost
```

Do not reopen seed `999`. The final test artifact remains immutable.

- [ ] **Step 6: Review the final report against these acceptance rules**

The report is acceptable only if it answers all:

1. Bao nhiêu event/snapshot/label được sinh và bao nhiêu phần trăm tái dựng được?
2. Self-delay, active travel và hospital wait có được tách đúng không?
3. Best baseline là gì?
4. Model cải thiện hay không, với raw MAE/WIS/coverage/Brier?
5. Optimizer thay đổi total duration, p90, missed call và workload thế nào?
6. Scenario nào model/policy thất bại?
7. Worst subgroup có bị xấu đi không?
8. 100-patient latency thực đo bao nhiêu?
9. Hard gate nào pass/fail?
10. Champion là model hay baseline, và vì sao?
11. Kết quả chỉ là synthetic demo hay có bằng chứng real-world?
12. Instrumentation thực tế nào có giá trị cao nhất cần làm tiếp?

- [ ] **Step 7: Final commit**

Do not commit generated model/data artifacts unless repository policy explicitly tracks them. Commit code, config, tests and a small sample/report pointer:

```bash
git add backend/ai_us2 backend/tests/ai_us2 backend/requirements-ai-us2.txt
git commit -m "feat(us2): complete synthetic training and routing benchmark"
```

If artifacts are intentionally tracked, add only manifest, metrics JSON and markdown report; exclude Parquet/model binaries via `.gitignore`.

---

## Champion Selection Algorithm

Codex must implement this exact ordering:

```python
def select_champion(experiments):
    accepted = [e for e in experiments if e.hard_gates_passed]
    if not accepted:
        return best_safe_baseline(reason="all learned policies failed hard gates")

    accepted.sort(
        key=lambda e: (
            e.completion_reduction,
            e.us2_ovs,
            -e.batch_p95_ms,
            -e.model_complexity_rank,
        ),
        reverse=True,
    )
    best = accepted[0]

    if best.completion_reduction < 0.05:
        return best_safe_baseline(reason="learned policy did not reach minimum useful effect")
    return best
```

When two runs differ by less than `1%` relative on primary outcome, select the lower-latency/smaller model.

## Primary and Secondary Endpoints

**Primary synthetic endpoint:** relative reduction in `p90 remaining visit completion time` versus current heuristic on locked scenario holdout.

**Co-primary safety endpoint:** hard-constraint violations `=0`.

**Secondary:**

```text
mean completion reduction
hospital-caused wait reduction
p90 ETA coverage and WIS skill
ready Brier skill and missed-call reduction
workload CV/Jain/overtime
recommendation churn
incident recovery
worst subgroup benefit
100-patient p95 latency
```

Do not promote based solely on acceptance rate, NDCG, R² or mean MAE.

## Expected Useful Outcomes Even When the Model Loses

The 4-hour implementation is still valuable when CatBoost loses because it must leave behind:

- an auditable event/action schema;
- a simulator that covers patient behavior and hospital incidents;
- point-in-time feature/label builders with leakage tests;
- a strong workload-ahead baseline;
- a safe optimizer/fallback;
- an objective benchmark/report showing where data or model is insufficient;
- a ranked list of real instrumentation gaps.

The pipeline must never fabricate a positive result to satisfy the timebox.

## Final Self-Review Checklist for Codex

- [ ] No unresolved placeholder, stub, empty function or `pass` remains under `backend/ai_us2`.
- [ ] All public interfaces in this plan exist with compatible signatures.
- [ ] Locked test seed `999` is referenced only by config/guard until Task 8.
- [ ] `synthetic_pathway_profile` and identifiers are absent from model feature names.
- [ ] Self-delay is not counted as hospital wait or active travel.
- [ ] Feature `available_time` never exceeds prediction time.
- [ ] Every decision has candidate set, model/policy version, action and later outcome linkage.
- [ ] Optimizer never selects ineligible resource and always returns a fallback result.
- [ ] US2-OVS cannot override a failed hard gate.
- [ ] Champion may be a baseline.
- [ ] Report includes raw metrics, subgroup/scenario failures and synthetic-only warning.
- [ ] One command reproduces the validation pipeline.
- [ ] Tests and final artifact verification commands have been run, not merely described.

## Research Rationale Embedded in the Plan

- SimPy is used because resource, interruption, preemption, failure and repair are native discrete-event constructs; patient action episodes are layered as lightweight agent behavior.
- CatBoost MultiQuantile is the first learned model because it handles mixed tabular features, missing/category values and low-latency CPU inference without a large tuning budget.
- Min-cost flow is the main allocation solver because the 100-patient/800-edge next-destination problem is a small capacitated assignment; general CP-SAT is unnecessary for this sprint.
- WIS/coverage are included because point MAE alone cannot assess p10/p50/p90 quality.
- Action/location audit uses source, confidence and available time because raw location observations can be noisy and delayed; a later production RTLS layer can smooth them without changing the event/episode contracts.
- The plan intentionally delays foundation models and synthetic generative models until this baseline pipeline proves which component is actually limiting value.
