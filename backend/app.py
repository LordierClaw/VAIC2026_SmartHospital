from __future__ import annotations

import base64
import asyncio
import csv
import hashlib
import hmac
import io
import json
import math
import os
import sqlite3
import uuid
import zipfile
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from mock_data import seed_mock_data
from ai.us2 import get_route_recommender


ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("SMART_HOSPITAL_DB", ROOT / "data" / "hospital.db"))
DEMO_PASSWORD = "demo123"
ENVIRONMENT = os.getenv("SMART_HOSPITAL_ENV", "development")
MOBILITY_TRAVEL_MULTIPLIERS = {"none": 1.0, "walking_aid": 1.35, "wheelchair": 1.6}
SESSION_SECRET = os.getenv("SESSION_SECRET")
if ENVIRONMENT == "production" and not SESSION_SECRET:
    raise RuntimeError("SESSION_SECRET is required in production")

app = FastAPI(title="Smart Hospital MVP", version="0.1.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET or "smart-hospital-hackathon-only",
    same_site="lax",
    https_only=ENVIRONMENT == "production" or os.getenv("COOKIE_SECURE") == "1",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("FRONTEND_ORIGIN", "http://localhost:5173,http://127.0.0.1:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def password_hash(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def password_matches(password: str, stored: str) -> bool:
    salt_b64, digest_b64 = stored.split("$", 1)
    salt = base64.b64decode(salt_b64)
    expected = base64.b64decode(digest_b64)
    actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return hmac.compare_digest(actual, expected)


@contextmanager
def db() -> Any:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  phone TEXT,
  birth_date TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('patient', 'doctor', 'ops')),
  display_name TEXT NOT NULL,
  specialty TEXT,
  patient_id INTEGER UNIQUE REFERENCES patients(id)
);
CREATE TABLE IF NOT EXISTS rooms (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  department TEXT NOT NULL,
  building TEXT NOT NULL,
  floor TEXT NOT NULL,
  zone TEXT NOT NULL,
  instructions TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments (
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  scheduled_for TEXT NOT NULL,
  specialty TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'booked',
  suggestion_rank INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS encounters (
  id INTEGER PRIMARY KEY,
  patient_id INTEGER NOT NULL REFERENCES patients(id),
  appointment_id INTEGER UNIQUE REFERENCES appointments(id),
  specialty TEXT NOT NULL DEFAULT 'Nội tổng quát',
  status TEXT NOT NULL DEFAULT 'booked',
  doctor_id INTEGER REFERENCES users(id),
  checkin_at TEXT,
  paid_at TEXT,
  selected_room_id INTEGER REFERENCES rooms(id),
  created_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE TABLE IF NOT EXISTS care_tasks (
  id INTEGER PRIMARY KEY,
  encounter_id INTEGER NOT NULL REFERENCES encounters(id),
  kind TEXT NOT NULL CHECK(kind IN ('consultation', 'followup', 'lab', 'pharmacy')),
  label TEXT NOT NULL,
  department TEXT NOT NULL,
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  doctor_id INTEGER REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'queued'
    CHECK(status IN ('blocked', 'queued', 'arrived', 'in_progress', 'waiting_result', 'completed')),
  estimated_wait_min INTEGER NOT NULL DEFAULT 10,
  instructions TEXT NOT NULL,
  requested_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  arrived_at TEXT,
  queue_number INTEGER,
  called_at TEXT,
  started_at TEXT,
  performed_at TEXT,
  completed_at TEXT,
  result_text TEXT,
  result_ready_at TEXT
);
CREATE TABLE IF NOT EXISTS task_dependencies (
  task_id INTEGER NOT NULL REFERENCES care_tasks(id) ON DELETE CASCADE,
  depends_on_task_id INTEGER NOT NULL REFERENCES care_tasks(id) ON DELETE CASCADE,
  PRIMARY KEY (task_id, depends_on_task_id)
);
CREATE TABLE IF NOT EXISTS clinical_records (
  id INTEGER PRIMARY KEY,
  encounter_id INTEGER NOT NULL REFERENCES encounters(id),
  doctor_id INTEGER NOT NULL REFERENCES users(id),
  phase TEXT NOT NULL CHECK(phase IN ('initial', 'final')),
  symptoms TEXT NOT NULL,
  notes TEXT NOT NULL,
  diagnosis TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prescriptions (
  id INTEGER PRIMARY KEY,
  encounter_id INTEGER NOT NULL REFERENCES encounters(id),
  doctor_id INTEGER NOT NULL REFERENCES users(id),
  medication TEXT NOT NULL,
  instructions TEXT NOT NULL,
  revisit_date TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  timestamp TEXT NOT NULL,
  type TEXT NOT NULL,
  actor_user_id INTEGER REFERENCES users(id),
  encounter_id INTEGER REFERENCES encounters(id),
  care_task_id INTEGER REFERENCES care_tasks(id),
  room_id INTEGER REFERENCES rooms(id),
  department TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_events_encounter ON events(encounter_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_tasks_encounter ON care_tasks(encounter_id, status);
CREATE TABLE IF NOT EXISTS us2_route_decisions (
  decision_id TEXT PRIMARY KEY,
  encounter_id INTEGER NOT NULL REFERENCES encounters(id),
  prediction_time TEXT NOT NULL,
  feature_hash TEXT NOT NULL,
  feature_version TEXT NOT NULL,
  model_version TEXT NOT NULL,
  recommendation_source TEXT NOT NULL,
  candidate_set_json TEXT NOT NULL,
  recommendation_json TEXT NOT NULL,
  fallback_reason TEXT,
  action_room_id INTEGER REFERENCES rooms(id),
  action_at TEXT,
  override_reason TEXT,
  outcome_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_us2_decisions_encounter ON us2_route_decisions(encounter_id, prediction_time);
"""


def event(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    actor_id: int | None = None,
    encounter_id: int | None = None,
    task_id: int | None = None,
    room_id: int | None = None,
    department: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """INSERT INTO events(timestamp, type, actor_user_id, encounter_id, care_task_id,
           room_id, department, metadata_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            now(), event_type, actor_id, encounter_id, task_id, room_id, department,
            json.dumps(metadata or {}, ensure_ascii=False),
        ),
    )


def transition(
    conn: sqlite3.Connection,
    event_type: str,
    *,
    mutate: Callable[[], Any],
    actor_id: int | None = None,
    encounter_id: int | None = None,
    task_id: int | None = None,
    room_id: int | None = None,
    department: str | None = None,
    metadata: dict[str, Any] | None = None,
    event_context: Callable[[Any], dict[str, Any]] | None = None,
) -> Any:
    """Apply one business mutation and its immutable event in the active transaction."""
    result = mutate()
    context = {
        "actor_id": actor_id,
        "encounter_id": encounter_id,
        "task_id": task_id,
        "room_id": room_id,
        "department": department,
        "metadata": metadata,
    }
    if event_context:
        context.update(event_context(result))
    event(conn, event_type, **context)
    return result


def seed(conn: sqlite3.Connection) -> None:
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        conn.execute("UPDATE users SET specialty = 'Nội tổng quát' WHERE role = 'doctor' AND specialty IS NULL")
        conn.execute("UPDATE users SET display_name = 'Nhân viên y tế Hồng' WHERE email = 'ops@demo.local' AND display_name = 'Điều phối viên Hồng'")
        return
    patient_id = conn.execute(
        "INSERT INTO patients(name, phone, birth_date, created_at) VALUES (?, ?, ?, ?)",
        ("Nguyễn Minh Anh", "0901234567", "1995-05-12", now()),
    ).lastrowid
    users = [
        ("patient@demo.local", "patient", "Nguyễn Minh Anh", None, patient_id),
        ("doctor@demo.local", "doctor", "BS. Trần Quốc Minh", "Nội tổng quát", None),
        ("ops@demo.local", "ops", "Nhân viên y tế Hồng", None, None),
    ]
    for email, role, display_name, specialty, linked_patient_id in users:
        conn.execute(
            "INSERT INTO users(email, password_hash, role, display_name, specialty, patient_id) VALUES (?, ?, ?, ?, ?, ?)",
            (email, password_hash(DEMO_PASSWORD), role, display_name, specialty, linked_patient_id),
        )
    rooms = [
        ("REG-01", "Quầy tiếp đón", "Tiếp đón", "Tòa A", "Tầng 1", "Sảnh chính", "Từ cửa chính đi thẳng 15 m, quầy ở bên phải."),
        ("CL-201", "Phòng khám 201", "Khám lâm sàng", "Tòa A", "Tầng 2", "Khu C", "Đi thang máy lên tầng 2, rẽ trái vào khu C, phòng thứ hai."),
        ("LAB-105", "Phòng xét nghiệm 105", "Xét nghiệm", "Tòa A", "Tầng 1", "Khu B", "Xuống tầng 1, đi theo biển Xét nghiệm đến khu B."),
        ("PHARM-01", "Nhà thuốc bệnh viện", "Nhà thuốc", "Tòa A", "Tầng 1", "Sảnh chính", "Từ thang máy tầng 1, đi thẳng đến cuối sảnh."),
    ]
    conn.executemany(
        """INSERT INTO rooms(code, name, department, building, floor, zone, instructions)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rooms,
    )


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        user_columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        encounter_columns = {row["name"] for row in conn.execute("PRAGMA table_info(encounters)")}
        if "specialty" not in user_columns:
            conn.execute("ALTER TABLE users ADD COLUMN specialty TEXT")
        if "specialty" not in encounter_columns:
            conn.execute("ALTER TABLE encounters ADD COLUMN specialty TEXT NOT NULL DEFAULT 'Nội tổng quát'")
        if "selected_room_id" not in encounter_columns:
            conn.execute("ALTER TABLE encounters ADD COLUMN selected_room_id INTEGER REFERENCES rooms(id)")
        task_columns = {row["name"] for row in conn.execute("PRAGMA table_info(care_tasks)")}
        for column, definition in (
            ("queue_number", "INTEGER"),
            ("called_at", "TEXT"),
            ("performed_at", "TEXT"),
            ("queue_episode_id", "TEXT"),
        ):
            if column not in task_columns:
                conn.execute(f"ALTER TABLE care_tasks ADD COLUMN {column} {definition}")
        seed(conn)
        seed_mock_data(conn)


@app.on_event("startup")
def startup() -> None:
    init_db()


class LoginBody(BaseModel):
    email: str
    password: str


class AppointmentBody(BaseModel):
    scheduled_for: str
    specialty: str = "Nội tổng quát"
    suggestion_rank: int | None = None


class WalkInBody(BaseModel):
    patient_name: str = Field(min_length=2, max_length=100)
    phone: str = Field(default="", max_length=20)
    specialty: str = "Nội tổng quát"


class AssignBody(BaseModel):
    doctor_id: int | None = None
    room_id: int | None = None


class ClinicalBody(BaseModel):
    phase: Literal["initial", "final"]
    symptoms: str = ""
    notes: str = ""
    diagnosis: str = ""
    test_orders: list[str] = []
    medication: str = ""
    medication_instructions: str = ""
    revisit_date: str | None = None


class ResultBody(BaseModel):
    result_text: str = Field(min_length=2, max_length=2000)


class RouteSelectionBody(BaseModel):
    room_id: int


def user_from_request(request: Request) -> dict[str, Any]:
    user_id = request.session.get("user_id")
    if not user_id:
        raise HTTPException(401, "Bạn cần đăng nhập.")
    with db() as conn:
        row = conn.execute(
            "SELECT id, email, role, display_name, patient_id FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if not row:
        request.session.clear()
        raise HTTPException(401, "Phiên đăng nhập không hợp lệ.")
    return dict(row)


def require(*roles: str):
    def dependency(user: dict[str, Any] = Depends(user_from_request)) -> dict[str, Any]:
        if user["role"] not in roles:
            raise HTTPException(403, "Bạn không có quyền thực hiện thao tác này.")
        return user

    return dependency


def encounter_row(conn: sqlite3.Connection, encounter_id: int) -> sqlite3.Row:
    row = conn.execute(
        """SELECT e.*, p.name AS patient_name, p.phone AS patient_phone, p.birth_date,
                  a.scheduled_for, u.display_name AS doctor_name
           FROM encounters e
           JOIN patients p ON p.id = e.patient_id
           LEFT JOIN appointments a ON a.id = e.appointment_id
           LEFT JOIN users u ON u.id = e.doctor_id
           WHERE e.id = ?""",
        (encounter_id,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Không tìm thấy ca khám.")
    return row


def can_access_encounter(conn: sqlite3.Connection, user: dict[str, Any], encounter_id: int) -> sqlite3.Row:
    row = encounter_row(conn, encounter_id)
    if user["role"] == "ops":
        return row
    if user["role"] == "patient" and row["patient_id"] == user["patient_id"]:
        return row
    if user["role"] == "doctor" and row["doctor_id"] == user["id"]:
        return row
    raise HTTPException(403, "Bạn không có quyền xem ca khám này.")


def task_payload(conn: sqlite3.Connection, task: sqlite3.Row) -> dict[str, Any]:
    payload = dict(task)
    payload["room"] = dict(
        conn.execute("SELECT * FROM rooms WHERE id = ?", (task["room_id"],)).fetchone()
    )
    payload["dependencies"] = [
        row[0]
        for row in conn.execute(
            "SELECT depends_on_task_id FROM task_dependencies WHERE task_id = ?", (task["id"],)
        )
    ]
    payload["queue_ahead"] = 0
    if task["queue_number"] is not None and task["status"] == "arrived":
        payload["queue_ahead"] = conn.execute(
            """SELECT COUNT(DISTINCT queue_number) FROM care_tasks
               WHERE room_id = ? AND status = 'arrived' AND called_at IS NULL
               AND queue_number < ? AND date(arrived_at) = date(?)""",
            (task["room_id"], task["queue_number"], task["arrived_at"]),
        ).fetchone()[0]
    return payload


def task_group(conn: sqlite3.Connection, task: sqlite3.Row, statuses: tuple[str, ...] | None = None) -> list[sqlite3.Row]:
    if task["kind"] != "lab":
        return [task]
    query = "SELECT * FROM care_tasks WHERE encounter_id = ? AND room_id = ? AND kind = 'lab'"
    params: list[Any] = [task["encounter_id"], task["room_id"]]
    if statuses:
        query += f" AND status IN ({','.join('?' for _ in statuses)})"
        params.extend(statuses)
    if task["queue_number"] is not None:
        query += " AND queue_number = ?"
        params.append(task["queue_number"])
    return conn.execute(query + " ORDER BY id", params).fetchall()


def join_queue(conn: sqlite3.Connection, task: sqlite3.Row, actor_id: int) -> dict[str, int | bool]:
    if task["status"] != "queued":
        raise HTTPException(409, "Bước này chưa sẵn sàng để vào hàng chờ.")
    timestamp = now()
    queue_number = conn.execute(
        "SELECT COALESCE(MAX(queue_number), 0) + 1 FROM care_tasks WHERE room_id = ? AND date(arrived_at) = date(?)",
        (task["room_id"], timestamp),
    ).fetchone()[0]
    grouped_ids = [item["id"] for item in task_group(conn, task, ("queued",))]
    queue_episode_id = uuid.uuid4().hex

    def join_group() -> None:
        conn.execute(
            f"UPDATE care_tasks SET status = 'arrived', arrived_at = ?, queue_number = ?, queue_episode_id = ? WHERE id IN ({','.join('?' for _ in grouped_ids)})",
            (timestamp, queue_number, queue_episode_id, *grouped_ids),
        )
        conn.execute(
            "UPDATE encounters SET selected_room_id = ? WHERE id = ? AND selected_room_id IS NULL",
            (task["room_id"], task["encounter_id"]),
        )

    transition(
        conn, "queue_joined", mutate=join_group, actor_id=actor_id,
        encounter_id=task["encounter_id"], task_id=task["id"], room_id=task["room_id"],
        department=task["department"], metadata={"queue_number": queue_number, "queue_episode_id": queue_episode_id, "grouped_task_ids": grouped_ids},
    )
    for grouped_id in grouped_ids[1:]:
        event(
            conn, "queue_joined", actor_id=actor_id, encounter_id=task["encounter_id"],
            task_id=grouped_id, room_id=task["room_id"], department=task["department"],
            metadata={"queue_number": queue_number, "queue_episode_id": queue_episode_id, "grouped_with": task["id"]},
        )
    ahead = conn.execute(
        """SELECT COUNT(DISTINCT queue_number) FROM care_tasks
           WHERE room_id = ? AND status = 'arrived' AND called_at IS NULL
           AND queue_number < ? AND date(arrived_at) = date(?)""",
        (task["room_id"], queue_number, timestamp),
    ).fetchone()[0]
    return {"ok": True, "queue_number": queue_number, "queue_ahead": ahead, "queue_episode_id": queue_episode_id}


def room_floor(room: dict[str, Any]) -> int:
    digits = "".join(char for char in str(room["floor"]) if char.isdigit())
    return int(digits or 1)


def queue_wait_minutes(conn: sqlite3.Connection, room_id: int, queue_number: int | None) -> int:
    where = "room_id = ? AND kind = 'lab' AND status = 'arrived' AND called_at IS NULL AND date(arrived_at) = date(?)"
    params: list[Any] = [room_id, now()]
    if queue_number is not None:
        where += " AND queue_number < ?"
        params.append(queue_number)
    rows = conn.execute(
        f"""SELECT encounter_id, queue_number, MAX(estimated_wait_min) AS service_min
            FROM care_tasks WHERE {where} GROUP BY encounter_id, room_id, queue_number""",
        params,
    ).fetchall()
    return sum(row["service_min"] for row in rows)


def encounter_current_room(conn: sqlite3.Connection, encounter_id: int) -> dict[str, Any] | None:
    last_room = conn.execute(
        """SELECT room_id FROM care_tasks WHERE encounter_id = ? AND arrived_at IS NOT NULL
           ORDER BY COALESCE(completed_at, performed_at, started_at, called_at, arrived_at) DESC, id DESC LIMIT 1""",
        (encounter_id,),
    ).fetchone()
    if not last_room:
        last_room = conn.execute(
            "SELECT room_id FROM care_tasks WHERE encounter_id = ? AND kind = 'consultation' ORDER BY id LIMIT 1",
            (encounter_id,),
        ).fetchone()
    if not last_room:
        return None
    room = conn.execute("SELECT * FROM rooms WHERE id = ?", (last_room["room_id"],)).fetchone()
    return dict(room) if room else None


def encounter_mobility(conn: sqlite3.Connection, encounter_id: int) -> tuple[str, float]:
    profile = conn.execute(
        """SELECT COALESCE(pp.mobility_support, 'none') mobility_support
           FROM encounters e LEFT JOIN patient_profiles pp ON pp.patient_id = e.patient_id
           WHERE e.id = ?""",
        (encounter_id,),
    ).fetchone()
    support = profile["mobility_support"] if profile else "none"
    return support, MOBILITY_TRAVEL_MULTIPLIERS.get(support, 1.0)


def destination_groups(conn: sqlite3.Connection, encounter_id: int) -> list[dict[str, Any]]:
    tasks = conn.execute(
        "SELECT * FROM care_tasks WHERE encounter_id = ? AND kind = 'lab' ORDER BY id", (encounter_id,)
    ).fetchall()
    by_room: dict[int, list[sqlite3.Row]] = {}
    for task in tasks:
        by_room.setdefault(task["room_id"], []).append(task)
    current_room = encounter_current_room(conn, encounter_id)
    mobility_support, mobility_multiplier = encounter_mobility(conn, encounter_id)
    encounter = conn.execute("SELECT priority FROM encounters WHERE id = ?", (encounter_id,)).fetchone()
    prediction_time = datetime.now()
    rank = {"queued": 0, "arrived": 1, "in_progress": 2, "waiting_result": 3, "completed": 4}
    groups: list[dict[str, Any]] = []
    for room_id, room_tasks in by_room.items():
        room = dict(conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone())
        status = min((task["status"] for task in room_tasks), key=lambda value: rank[value])
        representative = next((task for task in room_tasks if task["status"] == status), room_tasks[0])
        payloads = [task_payload(conn, task) for task in room_tasks]
        representative_payload = next(payload for payload in payloads if payload["id"] == representative["id"])
        wait = queue_wait_minutes(conn, room_id, representative["queue_number"])
        base_travel = 0 if not current_room else 3 * abs(room_floor(room) - room_floor(current_room)) + (2 if room["zone"] != current_room["zone"] else 0)
        travel = int(math.ceil(base_travel * mobility_multiplier))
        catalog = conn.execute(
            """SELECT COALESCE(MAX(sc.avg_service_min), 10) avg_service_min,
                      COALESCE(MAX(sc.result_turnaround_min), 15) max_tat_min
               FROM care_tasks ct LEFT JOIN service_catalog sc ON sc.code = ct.service_code
               WHERE ct.encounter_id = ? AND ct.room_id = ? AND ct.kind = 'lab'""",
            (encounter_id, room_id),
        ).fetchone()
        queue_snapshot = conn.execute(
            """SELECT COUNT(DISTINCT CASE WHEN status = 'arrived' AND called_at IS NULL THEN queue_number END) queue_ahead,
                      COUNT(DISTINCT CASE WHEN status IN ('arrived','in_progress') THEN encounter_id END) active_cases
               FROM care_tasks WHERE room_id = ? AND kind = 'lab' AND date(arrived_at) = date(?)""",
            (room_id, now()),
        ).fetchone()
        operations = conn.execute(
            """SELECT active_staff, equipment_status FROM operational_snapshots
               WHERE room_code = ? AND timestamp <= ? ORDER BY timestamp DESC LIMIT 1""",
            (room["code"], now()),
        ).fetchone()
        equipment_available = int(not operations or operations["equipment_status"] != "maintenance")
        groups.append({
            "room_id": room_id, "room": room, "tasks": payloads,
            "status": status, "queue_number": representative["queue_number"], "queue_ahead": representative_payload["queue_ahead"],
            "queue_wait_min": wait, "travel_min": travel, "score": wait + travel,
            "queue_ahead_snapshot": queue_snapshot["queue_ahead"] if queue_snapshot else 0,
            "queued_work_min": wait, "active_cases": queue_snapshot["active_cases"] if queue_snapshot else 0,
            "active_staff": max(1, operations["active_staff"]) if operations and operations["active_staff"] else 1,
            "equipment_available": equipment_available, "eligible": bool(equipment_available),
            "eligibility_reason": None if equipment_available else "EQUIPMENT_UNAVAILABLE",
            "avg_service_min": catalog["avg_service_min"], "max_tat_min": catalog["max_tat_min"],
            "prediction_hour": prediction_time.hour, "prediction_weekday": prediction_time.weekday(),
            "is_peak": int(prediction_time.weekday() < 5 and 8 <= prediction_time.hour <= 11),
            "priority": encounter["priority"] if encounter else "routine",
            "mobility_support": mobility_support, "mobility_multiplier": mobility_multiplier,
        })
    return sorted(groups, key=lambda group: (rank[group["status"]], group["score"], group["room_id"]))


def us2_route_recommendation(
    conn: sqlite3.Connection, encounter_id: int, groups: list[dict[str, Any]], *, persist: bool = True
) -> dict[str, Any]:
    _, mobility_multiplier = encounter_mobility(conn, encounter_id)
    current_room = encounter_current_room(conn, encounter_id)
    recommendation = get_route_recommender().recommend(
        groups, current_room, mobility_multiplier=mobility_multiplier,
    )
    for group in groups:
        group.update(recommendation["group_predictions"].get(group["room_id"], {}))
    route_room_ids = recommendation["route_room_ids"]
    decision_id: str | None = None
    if persist and route_room_ids:
        snapshot = [
            {
                "room_id": group["room_id"], "status": group["status"],
                "current_room_id": current_room["id"] if current_room else None,
                "service_codes": sorted(task.get("service_code") for task in group["tasks"] if task.get("service_code")),
                "queue_ahead": group.get("queue_ahead_snapshot", 0), "queued_work_min": group.get("queued_work_min", 0),
                "queue_wait_min": group.get("queue_wait_min", 0), "travel_min": group.get("travel_min", 0),
                "active_cases": group.get("active_cases", 0), "active_staff": group.get("active_staff", 1),
                "equipment_available": group.get("equipment_available", 1),
                "avg_service_min": group.get("avg_service_min", 10), "max_tat_min": group.get("max_tat_min", 15),
                "prediction_hour": group.get("prediction_hour", 8),
                "prediction_weekday": group.get("prediction_weekday", 0), "is_peak": group.get("is_peak", 0),
                "priority": group.get("priority", "routine"),
                "mobility_multiplier": group.get("mobility_multiplier", 1.0),
                "must_follow_room_ids": sorted(set(group.get("must_follow_room_ids", ()))),
            }
            for group in groups if group["status"] == "queued"
        ]
        snapshot_json = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        feature_hash = hashlib.sha256(snapshot_json.encode()).hexdigest()
        previous = conn.execute(
            """SELECT decision_id FROM us2_route_decisions WHERE encounter_id = ? AND feature_hash = ?
               AND action_at IS NULL AND (julianday(?) - julianday(prediction_time)) * 86400 <= 30
               ORDER BY prediction_time DESC LIMIT 1""",
            (encounter_id, feature_hash, now()),
        ).fetchone()
        decision_id = previous["decision_id"] if previous else uuid.uuid4().hex
        if not previous:
            stored = {key: value for key, value in recommendation.items() if key != "group_predictions"}
            conn.execute(
                """INSERT INTO us2_route_decisions(decision_id, encounter_id, prediction_time, feature_hash,
                   feature_version, model_version, recommendation_source, candidate_set_json,
                   recommendation_json, fallback_reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    decision_id, encounter_id, now(), feature_hash, recommendation["feature_version"],
                    recommendation["model_version"], recommendation["source"], snapshot_json,
                    json.dumps(stored, ensure_ascii=False, separators=(",", ":")), recommendation["fallback_reason"],
                ),
            )
    return {
        "recommended_room_id": route_room_ids[0] if route_room_ids else None,
        "recommended_route_room_ids": route_room_ids,
        "predicted_completion_p50_min": recommendation["completion_p50_min"],
        "predicted_completion_p90_min": recommendation["completion_p90_min"],
        "recommendation_source": recommendation["source"],
        "recommendation_reason_codes": recommendation["reason_codes"],
        "recommendation_fallback_reason": recommendation["fallback_reason"],
        "model_version": recommendation["model_version"],
        "feature_version": recommendation["feature_version"],
        "decision_id": decision_id,
    }


def finalize_us2_outcomes(conn: sqlite3.Connection, encounter_id: int) -> None:
    incomplete = conn.execute(
        "SELECT COUNT(*) FROM care_tasks WHERE encounter_id = ? AND kind = 'lab' AND status != 'completed'",
        (encounter_id,),
    ).fetchone()[0]
    if incomplete:
        return
    tasks = conn.execute(
        """SELECT id, room_id, service_code, queue_episode_id,
                  ROUND((julianday(started_at) - julianday(arrived_at)) * 1440, 3) queue_wait_min,
                  ROUND((julianday(performed_at) - julianday(started_at)) * 1440, 3) service_duration_min,
                  ROUND((julianday(result_ready_at) - julianday(performed_at)) * 1440, 3) result_tat_min
           FROM care_tasks WHERE encounter_id = ? AND kind = 'lab' ORDER BY id""",
        (encounter_id,),
    ).fetchall()
    outcome = {"label_version": "us2-route-labels-v1", "tasks": [dict(task) for task in tasks], "label_matured_at": now()}
    conn.execute(
        "UPDATE us2_route_decisions SET outcome_json = ? WHERE encounter_id = ? AND outcome_json IS NULL",
        (json.dumps(outcome, ensure_ascii=False, separators=(",", ":")), encounter_id),
    )


def refresh_ready_tasks(conn: sqlite3.Connection, encounter_id: int, actor_id: int | None = None) -> None:
    blocked = conn.execute(
        "SELECT id FROM care_tasks WHERE encounter_id = ? AND status = 'blocked'", (encounter_id,)
    ).fetchall()
    for item in blocked:
        incomplete = conn.execute(
            """SELECT COUNT(*) FROM task_dependencies d
               JOIN care_tasks prerequisite ON prerequisite.id = d.depends_on_task_id
               WHERE d.task_id = ? AND prerequisite.status != 'completed'""",
            (item["id"],),
        ).fetchone()[0]
        if incomplete == 0:
            task = conn.execute("SELECT * FROM care_tasks WHERE id = ?", (item["id"],)).fetchone()
            transition(
                conn,
                "care_task_ready",
                mutate=lambda: conn.execute("UPDATE care_tasks SET status = 'queued' WHERE id = ?", (item["id"],)),
                actor_id=actor_id,
                encounter_id=encounter_id,
                task_id=item["id"],
                room_id=task["room_id"],
                department=task["department"],
            )


def task_for_action(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    task = conn.execute("SELECT * FROM care_tasks WHERE id = ?", (task_id,)).fetchone()
    if not task:
        raise HTTPException(404, "Không tìm thấy bước hành trình.")
    return task


def ensure_task_access(conn: sqlite3.Connection, task: sqlite3.Row, user: dict[str, Any]) -> None:
    can_access_encounter(conn, user, task["encounter_id"])


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (body.email.lower().strip(),)).fetchone()
    if not row or not password_matches(body.password, row["password_hash"]):
        raise HTTPException(401, "Email hoặc mật khẩu không đúng.")
    request.session["user_id"] = row["id"]
    return {"user": {key: row[key] for key in ("id", "email", "role", "display_name", "patient_id")}}


@app.post("/api/auth/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(user_from_request)) -> dict[str, Any]:
    return {"user": user}


@app.get("/api/rooms")
def rooms(user: dict[str, Any] = Depends(user_from_request)) -> list[dict[str, Any]]:
    with db() as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM rooms ORDER BY id")]


@app.get("/api/service-catalog")
def service_catalog(user: dict[str, Any] = Depends(require("doctor"))) -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """SELECT sc.*, r.id AS room_id, r.name AS room_name, r.floor, r.zone
               FROM service_catalog sc JOIN rooms r ON r.code = sc.room_code ORDER BY sc.department_code, sc.name"""
        ).fetchall()
        return [dict(row) for row in rows]


@app.get("/api/appointments/suggestions")
def appointment_suggestions(user: dict[str, Any] = Depends(require("patient"))) -> list[dict[str, Any]]:
    tomorrow = date.today() + timedelta(days=1)
    slots = [f"{tomorrow.isoformat()}T09:00", f"{tomorrow.isoformat()}T10:30", f"{tomorrow.isoformat()}T14:00"]
    with db() as conn:
        suggestions = []
        for slot in slots:
            bookings = conn.execute(
                "SELECT COUNT(*) FROM appointments WHERE scheduled_for = ? AND status = 'booked'", (slot,)
            ).fetchone()[0]
            suggestions.append({"scheduled_for": slot, "bookings": bookings})
    suggestions.sort(key=lambda item: (item["bookings"], item["scheduled_for"]))
    for rank, suggestion in enumerate(suggestions, start=1):
        suggestion["rank"] = rank
        suggestion["label"] = "AI gợi ý (mock)" if rank == 1 else "Khung giờ thay thế"
    return suggestions


@app.post("/api/appointments")
def create_appointment(body: AppointmentBody, user: dict[str, Any] = Depends(require("patient"))) -> dict[str, Any]:
    try:
        datetime.fromisoformat(body.scheduled_for)
    except ValueError as exc:
        raise HTTPException(422, "Khung giờ không hợp lệ.") from exc
    with db() as conn:
        def book() -> tuple[int, int]:
            appointment_id = conn.execute(
                """INSERT INTO appointments(patient_id, scheduled_for, specialty, suggestion_rank, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (user["patient_id"], body.scheduled_for, body.specialty, body.suggestion_rank, now()),
            ).lastrowid
            encounter_id = conn.execute(
                "INSERT INTO encounters(patient_id, appointment_id, specialty, status, created_at) VALUES (?, ?, ?, 'booked', ?)",
                (user["patient_id"], appointment_id, body.specialty, now()),
            ).lastrowid
            return appointment_id, encounter_id

        appointment_id, encounter_id = transition(
            conn,
            "appointment_created",
            mutate=book,
            actor_id=user["id"],
            event_context=lambda ids: {
                "encounter_id": ids[1],
                "metadata": {"appointment_id": ids[0], "scheduled_for": body.scheduled_for, "suggestion_rank": body.suggestion_rank},
            },
        )
    return {"appointment_id": appointment_id, "encounter_id": encounter_id}


@app.post("/api/encounters/walk-in")
def create_walk_in(body: WalkInBody, user: dict[str, Any] = Depends(require("ops"))) -> dict[str, int]:
    with db() as conn:
        def register() -> int:
            patient_id = conn.execute(
                "INSERT INTO patients(name, phone, created_at) VALUES (?, ?, ?)",
                (body.patient_name, body.phone, now()),
            ).lastrowid
            return conn.execute(
                "INSERT INTO encounters(patient_id, specialty, status, created_at) VALUES (?, ?, 'registered', ?)",
                (patient_id, body.specialty, now()),
            ).lastrowid

        encounter_id = transition(
            conn,
            "walk_in_registered",
            mutate=register,
            actor_id=user["id"],
            department="Tiếp đón",
            event_context=lambda result: {"encounter_id": result, "metadata": {"specialty": body.specialty}},
        )
    return {"encounter_id": encounter_id}


@app.get("/api/encounters/{encounter_id}")
def encounter_detail(encounter_id: int, user: dict[str, Any] = Depends(user_from_request)) -> dict[str, Any]:
    with db() as conn:
        encounter = dict(can_access_encounter(conn, user, encounter_id))
        tasks = conn.execute("SELECT * FROM care_tasks WHERE encounter_id = ? ORDER BY id", (encounter_id,)).fetchall()
        encounter["tasks"] = [task_payload(conn, task) for task in tasks]
        groups = destination_groups(conn, encounter_id)
        route = us2_route_recommendation(conn, encounter_id, groups)
        encounter["destination_groups"] = groups
        encounter.update(route)
        encounter["selected_room_id"] = encounter.get("selected_room_id")
        encounter["recommendation_updated_at"] = now()
        encounter["recommendation_reason"] = "US2 tối ưu ETA p90" if route["recommendation_source"] == "model" else "Heuristic thời gian chờ + di chuyển"
        encounter["records"] = [
            dict(row)
            for row in conn.execute(
                """SELECT c.*, u.display_name AS doctor_name FROM clinical_records c
                   JOIN users u ON u.id = c.doctor_id WHERE encounter_id = ? ORDER BY id""",
                (encounter_id,),
            )
        ]
        encounter["prescriptions"] = [
            dict(row) for row in conn.execute("SELECT * FROM prescriptions WHERE encounter_id = ?", (encounter_id,))
        ]
        return encounter


@app.get("/api/patient/dashboard")
def patient_dashboard(user: dict[str, Any] = Depends(require("patient"))) -> dict[str, Any]:
    with db() as conn:
        row = conn.execute(
            """SELECT id FROM encounters WHERE patient_id = ? AND status != 'completed'
               ORDER BY created_at DESC LIMIT 1""",
            (user["patient_id"],),
        ).fetchone()
        if not row:
            return {"encounter": None}
        encounter = dict(can_access_encounter(conn, user, row["id"]))
        tasks = conn.execute("SELECT * FROM care_tasks WHERE encounter_id = ? ORDER BY id", (row["id"],)).fetchall()
        encounter["tasks"] = [task_payload(conn, task) for task in tasks]
        groups = destination_groups(conn, row["id"])
        route = us2_route_recommendation(conn, row["id"], groups)
        encounter["destination_groups"] = groups
        encounter.update(route)
        encounter["recommendation_updated_at"] = now()
        encounter["recommendation_reason"] = "US2 tối ưu ETA p90" if route["recommendation_source"] == "model" else "Heuristic thời gian chờ + di chuyển"
        next_task = next(
            (item for item in encounter["tasks"] if item["status"] in ("queued", "arrived", "in_progress")),
            next((item for item in encounter["tasks"] if item["status"] == "waiting_result"), None),
        )
        encounter["next_task"] = next_task
        encounter["events"] = [
            dict(item)
            for item in conn.execute(
                "SELECT * FROM events WHERE encounter_id = ? ORDER BY timestamp DESC LIMIT 12", (row["id"],)
            )
        ]
        encounter["records"] = [dict(item) for item in conn.execute("SELECT * FROM clinical_records WHERE encounter_id = ?", (row["id"],))]
        encounter["prescriptions"] = [dict(item) for item in conn.execute("SELECT * FROM prescriptions WHERE encounter_id = ?", (row["id"],))]
        return {"encounter": encounter}


@app.post("/api/encounters/{encounter_id}/check-in")
def check_in(encounter_id: int, user: dict[str, Any] = Depends(user_from_request)) -> dict[str, bool]:
    with db() as conn:
        encounter = can_access_encounter(conn, user, encounter_id)
        if encounter["status"] == "completed":
            raise HTTPException(409, "Ca khám đã hoàn tất.")
        if not encounter["checkin_at"]:
            timestamp = now()
            transition(
                conn,
                "checked_in",
                mutate=lambda: conn.execute("UPDATE encounters SET checkin_at = ?, status = 'checked_in' WHERE id = ?", (timestamp, encounter_id)),
                actor_id=user["id"],
                encounter_id=encounter_id,
                department="Tiếp đón",
            )
    return {"ok": True}


@app.post("/api/encounters/{encounter_id}/pay")
def pay(encounter_id: int, user: dict[str, Any] = Depends(user_from_request)) -> dict[str, bool]:
    with db() as conn:
        encounter = can_access_encounter(conn, user, encounter_id)
        if not encounter["checkin_at"]:
            raise HTTPException(409, "Cần check-in trước khi thanh toán.")
        if not encounter["paid_at"]:
            timestamp = now()
            transition(
                conn,
                "outpatient_fee_paid",
                mutate=lambda: conn.execute("UPDATE encounters SET paid_at = ? WHERE id = ?", (timestamp, encounter_id)),
                actor_id=user["id"],
                encounter_id=encounter_id,
                department="Tiếp đón",
                metadata={"amount": 150000, "mode": "mock"},
            )
    return {"ok": True}


@app.post("/api/encounters/{encounter_id}/assign")
def assign(encounter_id: int, body: AssignBody, user: dict[str, Any] = Depends(require("ops"))) -> dict[str, Any]:
    with db() as conn:
        encounter = encounter_row(conn, encounter_id)
        if not encounter["checkin_at"] or not encounter["paid_at"]:
            raise HTTPException(409, "Cần check-in và thanh toán trước khi phân phòng.")
        if encounter["doctor_id"] is not None:
            raise HTTPException(409, "Ca khám đã được phân công.")
        doctors = conn.execute(
            "SELECT id, display_name FROM users WHERE role = 'doctor' AND specialty = ? ORDER BY id",
            (encounter["specialty"],),
        ).fetchall()
        if not doctors:
            raise HTTPException(409, "Chưa có bác sĩ cùng chuyên khoa để điều phối.")
        doctor_id = body.doctor_id
        if doctor_id is None:
            doctor_id = min(
                doctors,
                key=lambda item: conn.execute(
                    """SELECT COUNT(*) FROM encounters WHERE doctor_id = ?
                       AND status NOT IN ('completed', 'booked', 'registered')""",
                    (item["id"],),
                ).fetchone()[0],
            )["id"]
        doctor = conn.execute(
            "SELECT * FROM users WHERE id = ? AND role = 'doctor' AND specialty = ?",
            (doctor_id, encounter["specialty"]),
        ).fetchone()
        room_id = body.room_id or conn.execute("SELECT id FROM rooms WHERE code = 'CL-201'").fetchone()["id"]
        room = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
        if not doctor or not room:
            raise HTTPException(422, "Bác sĩ hoặc phòng khám không hợp lệ.")
        transition(
            conn,
            "doctor_room_assigned",
            mutate=lambda: conn.execute("UPDATE encounters SET doctor_id = ?, status = 'assigned' WHERE id = ?", (doctor_id, encounter_id)),
            actor_id=user["id"],
            encounter_id=encounter_id,
            room_id=room_id,
            department=room["department"],
            metadata={"doctor_id": doctor_id, "specialty": encounter["specialty"]},
        )
        initial = conn.execute(
            "SELECT id FROM care_tasks WHERE encounter_id = ? AND kind = 'consultation'", (encounter_id,)
        ).fetchone()
        if not initial:
            task_id = transition(
                conn,
                "care_task_created",
                mutate=lambda: conn.execute(
                    """INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, doctor_id, status,
                       estimated_wait_min, instructions, requested_by, created_at)
                       VALUES (?, 'consultation', 'Khám lâm sàng ban đầu', ?, ?, ?, 'queued', 15, ?, ?, ?)""",
                    (encounter_id, room["department"], room_id, doctor_id, room["instructions"], user["id"], now()),
                ).lastrowid,
                actor_id=user["id"],
                encounter_id=encounter_id,
                room_id=room_id,
                department=room["department"],
                event_context=lambda result: {"task_id": result},
            )
        return {"doctor": {"id": doctor["id"], "display_name": doctor["display_name"]}, "room": dict(room)}


@app.post("/api/encounters/{encounter_id}/route-selection")
def select_route(encounter_id: int, body: RouteSelectionBody, user: dict[str, Any] = Depends(require("patient"))) -> dict[str, Any]:
    with db() as conn:
        encounter = can_access_encounter(conn, user, encounter_id)
        groups = destination_groups(conn, encounter_id)
        route = us2_route_recommendation(conn, encounter_id, groups)
        selectable = [group for group in groups if group["room_id"] == body.room_id and group["status"] == "queued" and group.get("eligible", True)]
        if not selectable:
            raise HTTPException(422, "Phòng này không có dịch vụ đang chờ thực hiện.")
        selected = selectable[0]
        recommended_room_id = route["recommended_room_id"]
        transition(
            conn,
            "route_selected",
            mutate=lambda: conn.execute("UPDATE encounters SET selected_room_id = ? WHERE id = ?", (body.room_id, encounter_id)),
            actor_id=user["id"], encounter_id=encounter_id, room_id=body.room_id,
            department=selected["room"]["department"],
            metadata={
                "decision_id": route["decision_id"], "score": selected["score"],
                "queue_wait_min": selected["queue_wait_min"], "travel_min": selected["travel_min"],
                "predicted_wait_p50_min": selected.get("predicted_wait_p50_min"),
                "predicted_wait_p90_min": selected.get("predicted_wait_p90_min"),
                "recommended": recommended_room_id == body.room_id,
                "recommendation_source": route["recommendation_source"], "model_version": route["model_version"],
            },
        )
        if route["decision_id"]:
            conn.execute(
                """UPDATE us2_route_decisions SET action_room_id = ?, action_at = ?, override_reason = ?
                   WHERE decision_id = ?""",
                (body.room_id, now(), None if recommended_room_id == body.room_id else "PATIENT_OVERRIDE", route["decision_id"]),
            )
        task = task_for_action(conn, selected["tasks"][0]["id"])
        return join_queue(conn, task, user["id"]) | {"selected_room_id": body.room_id, "decision_id": route["decision_id"]}


@app.post("/api/care-tasks/{task_id}/arrive")
def arrive(task_id: int, user: dict[str, Any] = Depends(user_from_request)) -> dict[str, Any]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        ensure_task_access(conn, task, user)
        return join_queue(conn, task, user["id"])


@app.post("/api/care-tasks/{task_id}/start")
def start_task(task_id: int, user: dict[str, Any] = Depends(require("doctor", "ops"))) -> dict[str, bool]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        allowed = (
            user["role"] == "doctor" and task["doctor_id"] == user["id"] and task["kind"] in ("consultation", "followup")
        ) or (user["role"] == "ops" and task["kind"] in ("lab", "pharmacy"))
        if not allowed:
            raise HTTPException(403, "Bạn không phụ trách hàng chờ này.")
        if task["status"] != "arrived" or not task["called_at"]:
            raise HTTPException(409, "Bước này không thể bắt đầu ở trạng thái hiện tại.")
        group_ids = [item["id"] for item in task_group(conn, task, ("arrived",))]
        transition(
            conn,
            "service_started",
            mutate=lambda: conn.execute(
                f"UPDATE care_tasks SET status = 'in_progress', started_at = ? WHERE id IN ({','.join('?' for _ in group_ids)})",
                (now(), *group_ids),
            ),
            actor_id=user["id"],
            encounter_id=task["encounter_id"],
            task_id=task_id,
            room_id=task["room_id"],
            department=task["department"],
        )
    return {"ok": True}


@app.post("/api/care-tasks/{task_id}/call")
def call_task(task_id: int, user: dict[str, Any] = Depends(require("doctor", "ops"))) -> dict[str, bool]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        allowed = (
            user["role"] == "doctor" and task["doctor_id"] == user["id"] and task["kind"] in ("consultation", "followup")
        ) or (user["role"] == "ops" and task["kind"] in ("lab", "pharmacy"))
        if not allowed:
            raise HTTPException(403, "Bạn không phụ trách hàng chờ này.")
        if task["status"] != "arrived" or task["called_at"]:
            raise HTTPException(409, "Chỉ có thể gọi bệnh nhân đang chờ.")
        first_number = conn.execute(
            """SELECT MIN(queue_number) FROM care_tasks WHERE room_id = ? AND status = 'arrived'
               AND called_at IS NULL AND date(arrived_at) = date(?)""",
            (task["room_id"], task["arrived_at"]),
        ).fetchone()[0]
        if task["queue_number"] != first_number:
            raise HTTPException(409, "Cần gọi đúng thứ tự hàng chờ.")
        group_ids = [item["id"] for item in task_group(conn, task, ("arrived",))]
        transition(
            conn,
            "patient_called",
            mutate=lambda: conn.execute(
                f"UPDATE care_tasks SET called_at = ? WHERE id IN ({','.join('?' for _ in group_ids)})",
                (now(), *group_ids),
            ),
            actor_id=user["id"], encounter_id=task["encounter_id"], task_id=task_id,
            room_id=task["room_id"], department=task["department"],
            metadata={"queue_number": task["queue_number"], "grouped_task_ids": group_ids},
        )
    return {"ok": True}


@app.post("/api/care-tasks/{task_id}/miss")
def miss_task(task_id: int, user: dict[str, Any] = Depends(require("doctor", "ops"))) -> dict[str, Any]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        allowed = (
            user["role"] == "doctor" and task["doctor_id"] == user["id"] and task["kind"] in ("consultation", "followup")
        ) or (user["role"] == "ops" and task["kind"] in ("lab", "pharmacy"))
        if not allowed:
            raise HTTPException(403, "Bạn không phụ trách hàng chờ này.")
        if task["status"] != "arrived" or not task["called_at"]:
            raise HTTPException(409, "Chỉ xác nhận vắng sau khi đã gọi bệnh nhân.")
        miss_count = conn.execute(
            "SELECT COUNT(*) + 1 FROM events WHERE type = 'patient_missed_call' AND encounter_id = ? AND care_task_id = ?",
            (task["encounter_id"], task_id),
        ).fetchone()[0]
        grouped_ids = [item["id"] for item in task_group(conn, task, ("arrived",))]
        removed = miss_count >= 2
        next_queue_episode_id = None if removed else uuid.uuid4().hex
        queue_number = None if removed else conn.execute(
            "SELECT COALESCE(MAX(queue_number), 0) + 1 FROM care_tasks WHERE room_id = ? AND date(arrived_at) = date(?)",
            (task["room_id"], now()),
        ).fetchone()[0]

        def update_queue() -> None:
            if removed:
                conn.execute(
                    f"UPDATE care_tasks SET status = 'queued', arrived_at = NULL, queue_number = NULL, called_at = NULL, queue_episode_id = NULL WHERE id IN ({','.join('?' for _ in grouped_ids)})",
                    grouped_ids,
                )
                conn.execute(
                    "UPDATE encounters SET selected_room_id = NULL WHERE id = ? AND selected_room_id = ?",
                    (task["encounter_id"], task["room_id"]),
                )
            else:
                conn.execute(
                    f"UPDATE care_tasks SET arrived_at = ?, queue_number = ?, called_at = NULL, queue_episode_id = ? WHERE id IN ({','.join('?' for _ in grouped_ids)})",
                    (now(), queue_number, next_queue_episode_id, *grouped_ids),
                )

        transition(
            conn, "patient_missed_call", mutate=update_queue, actor_id=user["id"],
            encounter_id=task["encounter_id"], task_id=task_id, room_id=task["room_id"],
            department=task["department"], metadata={"miss_count": miss_count, "old_queue_number": task["queue_number"], "new_queue_number": queue_number, "queue_episode_id": next_queue_episode_id, "removed": removed, "grouped_task_ids": grouped_ids},
        )
        return {"ok": True, "miss_count": miss_count, "queue_number": queue_number, "removed": removed}


@app.post("/api/care-tasks/{task_id}/perform")
def perform_task(task_id: int, user: dict[str, Any] = Depends(require("ops"))) -> dict[str, bool]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        if task["kind"] != "lab" or task["status"] != "in_progress" or not task["called_at"]:
            raise HTTPException(409, "Xét nghiệm phải được gọi trước khi thực hiện.")
        timestamp = now()
        group_ids = [item["id"] for item in task_group(conn, task, ("arrived", "in_progress"))]
        transition(
            conn,
            "service_performed",
            mutate=lambda: conn.execute(
                """UPDATE care_tasks SET status = 'waiting_result', started_at = COALESCE(started_at, ?),
                   performed_at = ? WHERE id IN ({})""".format(",".join("?" for _ in group_ids)),
                (timestamp, timestamp, *group_ids),
            ),
            actor_id=user["id"], encounter_id=task["encounter_id"], task_id=task_id,
            room_id=task["room_id"], department=task["department"],
            metadata={"grouped_task_ids": group_ids},
        )
        conn.execute(
            "UPDATE encounters SET selected_room_id = NULL WHERE id = ? AND selected_room_id = ?",
            (task["encounter_id"], task["room_id"]),
        )
    return {"ok": True}


@app.post("/api/care-tasks/{task_id}/result")
def record_result(task_id: int, body: ResultBody, user: dict[str, Any] = Depends(require("ops"))) -> dict[str, bool]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        if task["kind"] != "lab" or task["status"] != "waiting_result":
            raise HTTPException(409, "Chỉ có thể trả kết quả cho xét nghiệm đang chờ.")
        timestamp = now()
        transition(
            conn,
            "service_completed",
            mutate=lambda: conn.execute(
                """UPDATE care_tasks SET status = 'completed', completed_at = ?, result_text = ?,
                   result_ready_at = ? WHERE id = ?""",
                (timestamp, body.result_text, timestamp, task_id),
            ),
            actor_id=user["id"],
            encounter_id=task["encounter_id"],
            task_id=task_id,
            room_id=task["room_id"],
            department=task["department"],
        )
        event(conn, "lab_result_ready", actor_id=user["id"], encounter_id=task["encounter_id"], task_id=task_id, room_id=task["room_id"], department=task["department"])
        refresh_ready_tasks(conn, task["encounter_id"], user["id"])
        finalize_us2_outcomes(conn, task["encounter_id"])
    return {"ok": True}


@app.post("/api/care-tasks/{task_id}/complete")
def complete_task(task_id: int, user: dict[str, Any] = Depends(require("ops"))) -> dict[str, bool]:
    with db() as conn:
        task = task_for_action(conn, task_id)
        if task["kind"] != "pharmacy" or task["status"] != "in_progress" or not task["called_at"]:
            raise HTTPException(409, "Chỉ có thể hoàn tất bước nhà thuốc.")
        timestamp = now()
        def finish() -> None:
            conn.execute("UPDATE care_tasks SET status = 'completed', completed_at = ? WHERE id = ?", (timestamp, task_id))
            conn.execute("UPDATE encounters SET status = 'completed', completed_at = ? WHERE id = ?", (timestamp, task["encounter_id"]))

        transition(
            conn,
            "medicine_dispensed",
            mutate=finish,
            actor_id=user["id"],
            encounter_id=task["encounter_id"],
            task_id=task_id,
            room_id=task["room_id"],
            department=task["department"],
        )
        event(conn, "checked_out", actor_id=user["id"], encounter_id=task["encounter_id"], department="Tiếp đón")
    return {"ok": True}


@app.get("/api/doctor/dashboard")
def doctor_dashboard(user: dict[str, Any] = Depends(require("doctor"))) -> list[dict[str, Any]]:
    with db() as conn:
        tasks = conn.execute(
            """SELECT t.*, p.name AS patient_name, e.status AS encounter_status FROM care_tasks t
               JOIN encounters e ON e.id = t.encounter_id JOIN patients p ON p.id = e.patient_id
               WHERE t.doctor_id = ? AND t.kind IN ('consultation', 'followup')
               AND t.status IN ('queued', 'arrived', 'in_progress') ORDER BY t.id""",
            (user["id"],),
        ).fetchall()
        return [task_payload(conn, item) | {"patient_name": item["patient_name"], "encounter_status": item["encounter_status"]} for item in tasks]


@app.post("/api/encounters/{encounter_id}/clinical")
def save_clinical(encounter_id: int, body: ClinicalBody, user: dict[str, Any] = Depends(require("doctor"))) -> dict[str, Any]:
    with db() as conn:
        encounter = can_access_encounter(conn, user, encounter_id)
        active_task = conn.execute(
            """SELECT * FROM care_tasks WHERE encounter_id = ? AND doctor_id = ? AND kind = ?
               AND status = 'in_progress' AND called_at IS NOT NULL ORDER BY id LIMIT 1""",
            (encounter_id, user["id"], "consultation" if body.phase == "initial" else "followup"),
        ).fetchone()
        if not active_task:
            raise HTTPException(409, "Không có lượt khám phù hợp đang chờ xử lý.")

        def finish_consultation() -> None:
            conn.execute(
                """INSERT INTO clinical_records(encounter_id, doctor_id, phase, symptoms, notes, diagnosis, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (encounter_id, user["id"], body.phase, body.symptoms, body.notes, body.diagnosis, now()),
            )
            conn.execute("UPDATE care_tasks SET status = 'completed', completed_at = ? WHERE id = ?", (now(), active_task["id"]))
            conn.execute(
                "UPDATE encounters SET selected_room_id = NULL WHERE id = ? AND selected_room_id = ?",
                (encounter_id, active_task["room_id"]),
            )

        transition(
            conn,
            "clinical_consultation_completed",
            mutate=finish_consultation,
            actor_id=user["id"],
            encounter_id=encounter_id,
            task_id=active_task["id"],
            room_id=active_task["room_id"],
            department=active_task["department"],
            metadata={"phase": body.phase},
        )
        if body.test_orders:
            lab_task_ids: list[int] = []
            for requested in body.test_orders:
                catalog = conn.execute(
                    "SELECT * FROM service_catalog WHERE code = ? OR name = ?", (requested, requested)
                ).fetchone()
                if not catalog:
                    raise HTTPException(422, f"Dịch vụ không hợp lệ: {requested}")
                room = conn.execute("SELECT * FROM rooms WHERE code = ?", (catalog["room_code"],)).fetchone()
                if not room:
                    raise HTTPException(422, f"Phòng thực hiện chưa được cấu hình: {catalog['room_code']}")
                task_id = transition(
                    conn,
                    "lab_ordered",
                    mutate=lambda catalog=catalog, room=room: conn.execute(
                        """INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, status, estimated_wait_min,
                           instructions, requested_by, created_at, service_code) VALUES (?, 'lab', ?, ?, ?, 'queued', ?, ?, ?, ?, ?)""",
                        (encounter_id, catalog["name"], room["department"], room["id"], catalog["avg_service_min"], f"{catalog['preparation']} {room['instructions']}", user["id"], now(), catalog["code"]),
                    ).lastrowid,
                    actor_id=user["id"],
                    encounter_id=encounter_id,
                    room_id=room["id"],
                    department=room["department"],
                    metadata={"service": catalog["code"], "room_code": catalog["room_code"]},
                    event_context=lambda result: {"task_id": result},
                )
                lab_task_ids.append(task_id)

            def create_followup() -> int:
                followup_id = conn.execute(
                    """INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, doctor_id, status,
                       estimated_wait_min, instructions, requested_by, created_at)
                       VALUES (?, 'followup', 'Quay lại bác sĩ nhận kết quả', ?, ?, ?, 'blocked', 10, ?, ?, ?)""",
                    (encounter_id, active_task["department"], active_task["room_id"], user["id"], active_task["instructions"], user["id"], now()),
                ).lastrowid
                conn.executemany(
                    "INSERT INTO task_dependencies(task_id, depends_on_task_id) VALUES (?, ?)",
                    [(followup_id, task_id) for task_id in lab_task_ids],
                )
                conn.execute("UPDATE encounters SET status = 'in_care' WHERE id = ?", (encounter_id,))
                return followup_id

            transition(
                conn,
                "followup_created",
                mutate=create_followup,
                actor_id=user["id"],
                encounter_id=encounter_id,
                room_id=active_task["room_id"],
                department=active_task["department"],
                metadata={"depends_on": lab_task_ids},
                event_context=lambda result: {"task_id": result},
            )
            return {"next": "labs", "lab_task_ids": lab_task_ids}
        if body.phase != "final":
            raise HTTPException(422, "Khám ban đầu cần ít nhất một chỉ định hoặc chọn kết luận ở lượt tái khám.")
        if not body.medication.strip():
            raise HTTPException(422, "Cần nhập đơn thuốc trước khi kết thúc ca khám.")
        pharmacy = conn.execute("SELECT * FROM rooms WHERE code = 'PHARM-01'").fetchone()
        def prescribe() -> tuple[int, int]:
            prescription_id = conn.execute(
                """INSERT INTO prescriptions(encounter_id, doctor_id, medication, instructions, revisit_date, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (encounter_id, user["id"], body.medication, body.medication_instructions, body.revisit_date, now()),
            ).lastrowid
            pharmacy_task_id = conn.execute(
                """INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, status, estimated_wait_min,
                   instructions, requested_by, created_at) VALUES (?, 'pharmacy', 'Nhận thuốc theo đơn', ?, ?, 'queued', 10, ?, ?, ?)""",
                (encounter_id, pharmacy["department"], pharmacy["id"], pharmacy["instructions"], user["id"], now()),
            ).lastrowid
            conn.execute("UPDATE encounters SET status = 'awaiting_pharmacy' WHERE id = ?", (encounter_id,))
            return prescription_id, pharmacy_task_id

        prescription_id, pharmacy_task_id = transition(
            conn,
            "prescription_issued",
            mutate=prescribe,
            actor_id=user["id"],
            encounter_id=encounter_id,
            room_id=pharmacy["id"],
            department=pharmacy["department"],
            event_context=lambda ids: {"task_id": ids[1], "metadata": {"prescription_id": ids[0]}},
        )
        return {"next": "pharmacy", "prescription_id": prescription_id}


@app.get("/api/ops/dashboard")
def ops_dashboard(user: dict[str, Any] = Depends(require("ops"))) -> dict[str, Any]:
    with db() as conn:
        encounters = conn.execute(
            """SELECT e.*, p.name AS patient_name, u.display_name AS doctor_name
               FROM encounters e JOIN patients p ON p.id = e.patient_id
               LEFT JOIN users u ON u.id = e.doctor_id WHERE e.status != 'completed' ORDER BY e.id DESC"""
        ).fetchall()
        lab_tasks = conn.execute("SELECT * FROM care_tasks WHERE kind = 'lab' AND status != 'completed' ORDER BY id").fetchall()
        pharmacy_tasks = conn.execute("SELECT * FROM care_tasks WHERE kind = 'pharmacy' AND status != 'completed' ORDER BY id").fetchall()
        doctors = conn.execute("SELECT id, display_name FROM users WHERE role = 'doctor'").fetchall()
        rooms_data = conn.execute("SELECT * FROM rooms ORDER BY id").fetchall()
        return {
            "encounters": [dict(row) for row in encounters],
            "labs": [task_payload(conn, row) for row in lab_tasks],
            "pharmacy": [task_payload(conn, row) for row in pharmacy_tasks],
            "doctors": [dict(row) for row in doctors],
            "rooms": [dict(row) for row in rooms_data],
        }


@app.get("/api/encounters/{encounter_id}/events")
def encounter_events(encounter_id: int, user: dict[str, Any] = Depends(user_from_request)) -> list[dict[str, Any]]:
    with db() as conn:
        can_access_encounter(conn, user, encounter_id)
        return [
            dict(row)
            for row in conn.execute("SELECT * FROM events WHERE encounter_id = ? ORDER BY timestamp", (encounter_id,))
        ]


@app.get("/api/events/stream")
async def event_stream(request: Request, user: dict[str, Any] = Depends(user_from_request)) -> StreamingResponse:
    with db() as conn:
        cursor = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]

    async def generate():
        nonlocal cursor
        while not await request.is_disconnected():
            with db() as conn:
                if user["role"] == "ops":
                    rows = conn.execute("SELECT * FROM events WHERE id > ? ORDER BY id", (cursor,)).fetchall()
                elif user["role"] == "patient":
                    rows = conn.execute(
                        """SELECT ev.* FROM events ev JOIN encounters e ON e.id = ev.encounter_id
                           WHERE ev.id > ? AND e.patient_id = ? ORDER BY ev.id""",
                        (cursor, user["patient_id"]),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """SELECT ev.* FROM events ev JOIN encounters e ON e.id = ev.encounter_id
                           WHERE ev.id > ? AND e.doctor_id = ? ORDER BY ev.id""",
                        (cursor, user["id"]),
                    ).fetchall()
            for row in rows:
                cursor = row["id"]
                yield f"id: {cursor}\ndata: {json.dumps(dict(row), ensure_ascii=False)}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/events/export.csv")
def export_events(user: dict[str, Any] = Depends(require("ops"))) -> StreamingResponse:
    with db() as conn:
        rows = conn.execute(
            """SELECT e.id, e.timestamp, e.type, e.encounter_id, e.care_task_id, e.room_id,
               e.department, e.actor_user_id, e.metadata_json, p.name AS patient_name
               FROM events e LEFT JOIN encounters ec ON ec.id = e.encounter_id
               LEFT JOIN patients p ON p.id = ec.patient_id ORDER BY e.timestamp"""
        ).fetchall()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["id", "timestamp", "type", "encounter_id", "care_task_id", "room_id", "department", "actor_user_id", "metadata_json", "patient_name"])
    writer.writeheader()
    writer.writerows([dict(row) for row in rows])
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=smart-hospital-events.csv"})


@app.get("/api/data/export.zip")
def export_datasets(user: dict[str, Any] = Depends(require("ops"))) -> Response:
    queries = {
        "patients.csv": """SELECT p.*, pp.occupation_group, pp.insurance_type, pp.distance_km, pp.residence_type, pp.mobility_support,
            pp.chronic_conditions_json, pp.allergies_json, pp.current_medications_json, pp.prior_visits, pp.prior_no_shows,
            pp.smoking_status, pp.pregnancy_status FROM patients p LEFT JOIN patient_profiles pp ON pp.patient_id=p.id WHERE p.is_synthetic=1""",
        "staff.csv": """SELECT sp.*, u.display_name, u.specialty FROM staff_profiles sp JOIN users u ON u.id=sp.user_id WHERE sp.is_synthetic=1""",
        "shifts.csv": """SELECT ss.*, sp.employee_code, sp.department_code, sp.role FROM staff_shifts ss JOIN staff_profiles sp ON sp.id=ss.staff_profile_id WHERE sp.is_synthetic=1""",
        "appointments.csv": "SELECT * FROM appointments WHERE is_synthetic=1",
        "encounters.csv": """SELECT e.*, p.gender, p.age_group, p.province, u.display_name doctor_name, u.specialty doctor_specialty,
            CAST((julianday(e.completed_at)-julianday(e.created_at))*1440 AS INTEGER) total_visit_min
            FROM encounters e JOIN patients p ON p.id=e.patient_id LEFT JOIN users u ON u.id=e.doctor_id WHERE e.is_synthetic=1""",
        "vitals.csv": "SELECT * FROM vital_signs",
        "clinical.csv": """SELECT cf.*, cr.doctor_id, cr.symptoms narrative_symptoms, cr.notes, cr.created_at recorded_at
            FROM clinical_features cf LEFT JOIN clinical_records cr ON cr.encounter_id=cf.encounter_id AND cr.phase='final'""",
        "services.csv": """SELECT ct.*, sc.avg_service_min, sc.result_turnaround_min expected_turnaround_min, sc.mock_price,
            CAST((julianday(ct.completed_at)-julianday(ct.started_at))*1440 AS INTEGER) service_duration_min
            FROM care_tasks ct JOIN encounters e ON e.id=ct.encounter_id LEFT JOIN service_catalog sc ON sc.code=ct.service_code WHERE e.is_synthetic=1""",
        "queues.csv": """SELECT ct.id care_task_id, ct.encounter_id, ct.room_id, ct.queue_number, ct.status, ct.arrived_at, ct.called_at,
            ct.started_at, ct.completed_at, ct.estimated_wait_min,
            CAST((julianday(ct.called_at)-julianday(ct.arrived_at))*1440 AS INTEGER) actual_queue_wait_min
            FROM care_tasks ct JOIN encounters e ON e.id=ct.encounter_id WHERE e.is_synthetic=1""",
        "movements.csv": """SELECT ev.id event_id, ev.encounter_id, ev.timestamp, ev.type, ev.room_id, r.building, r.floor, r.zone,
            ev.metadata_json FROM events ev JOIN encounters e ON e.id=ev.encounter_id LEFT JOIN rooms r ON r.id=ev.room_id
            WHERE e.is_synthetic=1 AND ev.type IN ('doctor_room_assigned','room_reassignment','route_changed','queue_joined','checked_out')""",
        "prescriptions.csv": """SELECT pr.* FROM prescriptions pr JOIN encounters e ON e.id=pr.encounter_id WHERE e.is_synthetic=1""",
        "operations.csv": "SELECT * FROM operational_snapshots",
        "feedback.csv": "SELECT * FROM patient_feedback",
        "events.csv": """SELECT ev.* FROM events ev JOIN encounters e ON e.id=ev.encounter_id WHERE e.is_synthetic=1 ORDER BY ev.timestamp""",
        "hospital_catalog.csv": """SELECT 'service' entity_type, code, name, department_code department, room_code location FROM service_catalog
            UNION ALL SELECT 'room', code, name, department, building || ' / tầng ' || floor || ' / khu ' || zone FROM rooms
            UNION ALL SELECT 'specialty', code, name, department_code, NULL FROM specialties""",
    }
    archive_buffer = io.BytesIO()
    counts: dict[str, int] = {}
    with db() as conn, zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename, query in queries.items():
            cursor = conn.execute(query)
            rows = cursor.fetchall()
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow([column[0] for column in cursor.description])
            writer.writerows(rows)
            archive.writestr(filename, output.getvalue().encode("utf-8-sig"))
            counts[filename] = len(rows)
        archive.writestr("dataset_manifest.json", json.dumps({"version": "mock_dataset_v3", "synthetic_only": True, "generated_at": datetime.now().isoformat(timespec="seconds"), "datasets": counts}, ensure_ascii=False, indent=2))
    return Response(archive_buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": "attachment; filename=smart-hospital-ai-datasets.zip"})
