import importlib
import json
import sqlite3
import sys
from datetime import date


def load_app(tmp_path, monkeypatch, *, history=None, environment="development"):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "mock.db"))
    monkeypatch.setenv("SMART_HOSPITAL_ENV", environment)
    if environment == "production":
        monkeypatch.setenv("SESSION_SECRET", "test-secret")
    if history is None:
        monkeypatch.delenv("SMART_HOSPITAL_SEED_HISTORY", raising=False)
    else:
        monkeypatch.setenv("SMART_HOSPITAL_SEED_HISTORY", "1" if history else "0")
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    return importlib.import_module("app")


def count(conn, table, where=""):
    return conn.execute(f"SELECT COUNT(*) FROM {table} {where}").fetchone()[0]


def test_mock_dataset_is_realistic_fixed_and_linked(tmp_path, monkeypatch):
    app = load_app(tmp_path, monkeypatch)
    app.init_db()
    with sqlite3.connect(app.DB_PATH) as conn:
        assert conn.execute("SELECT value FROM app_meta WHERE key = 'mock_dataset_v2_anchor'").fetchone()[0] == "2026-06-01"
        assert count(conn, "departments") >= 10 and count(conn, "specialties") >= 8 and count(conn, "rooms") == 18
        assert {"avg_service_min", "result_turnaround_min", "preparation", "mock_price", "result_schema_json", "room_code"} <= {row[1] for row in conn.execute("PRAGMA table_info(service_catalog)")}
        assert count(conn, "service_catalog") == 25
        assert count(conn, "users", "WHERE role = 'doctor'") == 14
        assert 0 < count(conn, "staff_shifts") < 40 * 30
        assert {"Ca sáng", "Ca chiều"} <= {row[0] for row in conn.execute("SELECT DISTINCT shift_name FROM staff_shifts")}
        assert count(conn, "staff_shifts", "WHERE room_code IS NOT NULL") >= 1
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND status = 'completed'") == 500
        assert count(conn, "events", "WHERE encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1)") in range(8000, 12001)
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND doctor_id NOT IN (SELECT id FROM users WHERE specialty = encounters.specialty)") == 0
        walk_ins = count(conn, "encounters", "WHERE is_synthetic = 1 AND visit_source = 'walk_in'")
        assert 150 <= walk_ins <= 200  # roughly 35%, as seen in a mixed scheduled/walk-in clinic
        doctor_department_mismatches = conn.execute("""SELECT COUNT(*)
            FROM staff_profiles sp JOIN users u ON u.id = sp.user_id
            JOIN specialties s ON s.name = u.specialty
            WHERE sp.role = 'doctor' AND sp.department_code != s.department_code""").fetchone()[0]
        assert doctor_department_mismatches == 0
        patient_columns = {row[1] for row in conn.execute("PRAGMA table_info(patients)")}
        assert {"gender", "province", "age_group"} <= patient_columns
        assert count(conn, "patients", "WHERE is_synthetic = 1 AND gender IS NOT NULL AND province IS NOT NULL AND age_group IS NOT NULL") >= 500
        assert count(conn, "patients", "WHERE is_synthetic = 1 AND gender = 'female'") > 100
        assert count(conn, "patients", "WHERE is_synthetic = 1 AND age_group = 'child'") > 30
        assert count(conn, "patients", "WHERE is_synthetic = 1 AND age_group = 'elderly'") > 10
        scheduled = count(conn, "encounters", "WHERE is_synthetic = 1 AND visit_source = 'appointment'")
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND visit_source = 'appointment' AND appointment_id IS NOT NULL") == scheduled
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND visit_source = 'walk_in' AND appointment_id IS NOT NULL") == 0
        assert count(conn, "appointments", "WHERE is_synthetic = 1 AND booking_channel IN ('web', 'hotline', 'counter')") >= scheduled
        task_columns = {row[1] for row in conn.execute("PRAGMA table_info(care_tasks)")}
        assert {"service_code", "expected_return_at", "turnaround_min", "result_json", "abnormal_flag"} <= task_columns
        assert count(conn, "care_tasks", "WHERE service_code IS NOT NULL AND turnaround_min IS NOT NULL AND result_json IS NOT NULL") > 500
        sample_metadata = json.loads(conn.execute("SELECT metadata_json FROM events WHERE encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1) LIMIT 1").fetchone()[0])
        assert {"synthetic", "queue", "location", "staffing", "movement", "room_load"} <= sample_metadata.keys()
        assert count(conn, "patient_profiles") >= 500
        assert count(conn, "vital_signs") == 500
        assert count(conn, "clinical_features") == 500
        assert count(conn, "operational_snapshots") >= 500
        assert count(conn, "patient_feedback") == 500
        assert count(conn, "staff_profiles", "WHERE is_synthetic = 1 AND employee_code IS NOT NULL AND experience_years IS NOT NULL") == 40
        assert count(conn, "clinical_features", "WHERE disease_group IS NOT NULL AND symptom_codes_json != '[]' AND final_diagnosis IS NOT NULL") == 500
        assert count(conn, "vital_signs", "WHERE measured_at IS NOT NULL AND pulse IS NOT NULL AND systolic_bp IS NOT NULL") == 500
        assert count(conn, "patient_profiles", "WHERE chronic_conditions_json != '[]'") > 50
        assert count(conn, "patient_profiles", "WHERE mobility_support != 'none'") > 5
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND CAST(strftime('%H', created_at) AS INTEGER) NOT BETWEEN 7 AND 15") == 0
        weekday = count(conn, "encounters", "WHERE is_synthetic = 1 AND strftime('%w', created_at) NOT IN ('0', '6')")
        weekend = count(conn, "encounters", "WHERE is_synthetic = 1 AND strftime('%w', created_at) IN ('0', '6')")
        assert weekday > weekend * 2
        for encounter_id, in conn.execute("SELECT id FROM encounters WHERE is_synthetic = 1"):
            events = [row[0] for row in conn.execute("SELECT timestamp FROM events WHERE encounter_id = ? ORDER BY timestamp", (encounter_id,))]
            assert 15 <= len(events) <= 25 and events == sorted(events)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_mock_dataset_edge_cases_change_operational_data(tmp_path, monkeypatch):
    app = load_app(tmp_path, monkeypatch)
    app.init_db()
    with sqlite3.connect(app.DB_PATH) as conn:
        assert count(conn, "appointments", "WHERE is_synthetic = 1 AND status = 'cancelled'") >= 1
        assert count(conn, "appointments", "WHERE is_synthetic = 1 AND status = 'no_show'") >= 1
        assert count(conn, "appointments", "WHERE metadata_json LIKE '%cancelled_appointment%'") >= 1
        assert count(conn, "appointments", "WHERE metadata_json LIKE '%no_show%'") >= 1
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND priority = 'urgent'") >= 1
        assert count(conn, "encounters", "WHERE is_synthetic = 1 AND visit_source = 'walk_in'") >= 1
        assert count(conn, "care_tasks", "WHERE encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1) AND queue_number >= 30") >= 1
        assert count(conn, "care_tasks", "WHERE abnormal_flag = 1") >= 1
        assert count(conn, "prescriptions", "WHERE revisit_date IS NOT NULL AND encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1)") >= 1
        changes = conn.execute("""SELECT COUNT(*) FROM events old JOIN events new ON old.encounter_id = new.encounter_id
            WHERE old.type = 'room_reassignment' AND new.type = 'route_changed' AND old.room_id != new.room_id""").fetchone()[0]
        assert changes >= 1
        normal_wait = conn.execute("SELECT AVG(queue_number) FROM care_tasks WHERE encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1 AND priority = 'routine')").fetchone()[0]
        urgent_wait = conn.execute("SELECT AVG(queue_number) FROM care_tasks WHERE encounter_id IN (SELECT id FROM encounters WHERE is_synthetic = 1 AND priority = 'urgent')").fetchone()[0]
        assert urgent_wait < normal_wait


def test_seed_is_idempotent_preserves_existing_rows_and_anchor(tmp_path, monkeypatch):
    app = load_app(tmp_path, monkeypatch)
    app.init_db()
    tables = ("hospital_info", "departments", "specialties", "service_catalog", "patients", "users", "rooms", "appointments", "encounters", "care_tasks", "clinical_records", "prescriptions", "events", "staff_profiles", "staff_shifts", "patient_profiles", "vital_signs", "clinical_features", "operational_snapshots", "patient_feedback", "app_meta")
    with sqlite3.connect(app.DB_PATH) as conn:
        before = {table: count(conn, table) for table in tables}
        anchor = conn.execute("SELECT value FROM app_meta WHERE key = 'mock_dataset_v2_anchor'").fetchone()[0]
        conn.execute("INSERT INTO patients(name, phone, created_at) VALUES ('Nguoi dung giu lai', 'USER-KEEP-001', '2025-01-01T00:00:00')")
        conn.commit()
    mock_data = importlib.import_module("mock_data")
    class LaterDate(date):
        @classmethod
        def today(cls):
            return cls(2040, 1, 1)
    monkeypatch.setattr(mock_data, "date", LaterDate)
    app.init_db()  # A later process/rerun must use the saved anchor, not today's date.
    with sqlite3.connect(app.DB_PATH) as conn:
        assert conn.execute("SELECT name FROM patients WHERE phone = 'USER-KEEP-001'").fetchone()[0] == "Nguoi dung giu lai"
        assert conn.execute("SELECT value FROM app_meta WHERE key = 'mock_dataset_v2_anchor'").fetchone()[0] == anchor
        for table, total in before.items():
            assert count(conn, table) == total + (1 if table == "patients" else 0)


def test_seed_preserves_sentinel_rows_that_existed_before_seeding(tmp_path, monkeypatch):
    app = load_app(tmp_path, monkeypatch, history=False)
    mock_data = importlib.import_module("mock_data")
    with app.db() as conn:
        conn.executescript(app.SCHEMA)
        conn.execute("INSERT INTO patients(name, phone, created_at) VALUES ('Bệnh nhân có sẵn', 'USER-SENTINEL', '2025-01-01T00:00:00')")
        conn.execute("""INSERT INTO rooms(code, name, department, building, floor, zone, instructions)
            VALUES ('USER-ROOM', 'Phòng người dùng', 'Tự quản', 'Tòa U', '1', 'U', 'Không thuộc dữ liệu mô phỏng.')""")
        mock_data.seed_mock_data(conn)
    with sqlite3.connect(app.DB_PATH) as conn:
        assert conn.execute("SELECT name FROM patients WHERE phone = 'USER-SENTINEL'").fetchone()[0] == "Bệnh nhân có sẵn"
        assert conn.execute("SELECT name FROM rooms WHERE code = 'USER-ROOM'").fetchone()[0] == "Phòng người dùng"


def test_history_is_off_by_default_in_production_but_can_be_overridden(tmp_path, monkeypatch):
    app = load_app(tmp_path, monkeypatch, environment="production")
    app.init_db()
    with sqlite3.connect(app.DB_PATH) as conn:
        assert count(conn, "encounters", "WHERE is_synthetic = 1") == 0
    app = load_app(tmp_path, monkeypatch, history=True, environment="production")
    app.init_db()
    with sqlite3.connect(app.DB_PATH) as conn:
        assert count(conn, "encounters", "WHERE is_synthetic = 1") == 500
