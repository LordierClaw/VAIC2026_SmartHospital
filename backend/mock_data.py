"""Deterministic, entirely synthetic local demonstration data."""

from __future__ import annotations

import json
import os
import random
import sqlite3
from datetime import date, datetime, time, timedelta


MARKER = "mock_dataset_v2"
ANCHOR_KEY = "mock_dataset_v2_anchor"
ANCHOR = "2026-06-01"
SEED = 20260601

SCHEMA = """
CREATE TABLE IF NOT EXISTS hospital_info (id INTEGER PRIMARY KEY CHECK(id = 1), name TEXT NOT NULL, address TEXT NOT NULL, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS departments (code TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS specialties (code TEXT PRIMARY KEY, name TEXT NOT NULL, department_code TEXT NOT NULL REFERENCES departments(code));
CREATE TABLE IF NOT EXISTS service_catalog (
  code TEXT PRIMARY KEY, name TEXT NOT NULL, specialty_code TEXT REFERENCES specialties(code), department_code TEXT NOT NULL REFERENCES departments(code),
  avg_service_min INTEGER NOT NULL, result_turnaround_min INTEGER NOT NULL, preparation TEXT NOT NULL, mock_price INTEGER NOT NULL,
  result_schema_json TEXT NOT NULL, room_code TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_profiles (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id), role TEXT NOT NULL,
  department_code TEXT NOT NULL REFERENCES departments(code), title TEXT NOT NULL, is_synthetic INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staff_shifts (
  staff_profile_id INTEGER NOT NULL REFERENCES staff_profiles(id), shift_date TEXT NOT NULL, shift_code TEXT NOT NULL,
  shift_name TEXT NOT NULL DEFAULT 'Ca sáng', room_code TEXT, PRIMARY KEY(staff_profile_id, shift_date)
);
CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS patient_profiles (
  patient_id INTEGER PRIMARY KEY REFERENCES patients(id), occupation_group TEXT, insurance_type TEXT, distance_km REAL,
  residence_type TEXT, mobility_support TEXT, chronic_conditions_json TEXT NOT NULL, allergies_json TEXT NOT NULL,
  current_medications_json TEXT NOT NULL, prior_visits INTEGER NOT NULL, prior_no_shows INTEGER NOT NULL,
  smoking_status TEXT, pregnancy_status TEXT
);
CREATE TABLE IF NOT EXISTS vital_signs (
  encounter_id INTEGER PRIMARY KEY REFERENCES encounters(id), measured_at TEXT NOT NULL, measured_by INTEGER REFERENCES staff_profiles(id),
  temperature_c REAL, pulse INTEGER, systolic_bp INTEGER, diastolic_bp INTEGER, respiratory_rate INTEGER, spo2 REAL,
  height_cm REAL, weight_kg REAL, bmi REAL, pain_score INTEGER, consciousness TEXT, measurement_quality TEXT
);
CREATE TABLE IF NOT EXISTS clinical_features (
  encounter_id INTEGER PRIMARY KEY REFERENCES encounters(id), chief_complaint TEXT NOT NULL, symptom_codes_json TEXT NOT NULL,
  onset_hours INTEGER, severity TEXT, disease_group TEXT, preliminary_diagnosis TEXT, final_diagnosis TEXT,
  outcome TEXT, medical_history_json TEXT NOT NULL, family_history_json TEXT NOT NULL, comorbidity_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS operational_snapshots (
  encounter_id INTEGER PRIMARY KEY REFERENCES encounters(id), timestamp TEXT NOT NULL, department_code TEXT, room_code TEXT,
  waiting_count INTEGER, active_staff INTEGER, available_rooms INTEGER, equipment_status TEXT, load_ratio REAL,
  is_peak_hour INTEGER NOT NULL, weather_mock TEXT
);
CREATE TABLE IF NOT EXISTS patient_feedback (
  encounter_id INTEGER PRIMARY KEY REFERENCES encounters(id), satisfaction_score INTEGER, perceived_wait_min INTEGER,
  understood_instructions INTEGER, complaint_category TEXT, would_return INTEGER, returned_within_30d INTEGER
);
"""

DEPARTMENTS = (
    ("RECEPTION", "Tiếp đón"), ("OUTPATIENT", "Khám ngoại trú"), ("LAB", "Xét nghiệm"), ("IMAGING", "Chẩn đoán hình ảnh"),
    ("PHARMACY", "Nhà thuốc"), ("EMERGENCY", "Cấp cứu"), ("ICU", "Hồi sức tích cực"), ("SURGERY", "Phẫu thuật"),
    ("CARDIOLOGY", "Tim mạch"), ("PEDIATRICS", "Nhi khoa"),
)
SPECIALTIES = (
    ("GENERAL", "Nội tổng quát", "OUTPATIENT"), ("CARDIO", "Tim mạch", "CARDIOLOGY"), ("PED", "Nhi khoa", "PEDIATRICS"),
    ("ORTHO", "Cơ xương khớp", "OUTPATIENT"), ("DERM", "Da liễu", "OUTPATIENT"), ("ENT", "Tai mũi họng", "OUTPATIENT"),
    ("OBGYN", "Sản phụ khoa", "OUTPATIENT"), ("NEURO", "Thần kinh", "OUTPATIENT"),
)
ROOMS = (
    ("REG-01", "Quầy tiếp đón", "Tiếp đón", "Tòa A", "1", "Sảnh", "Từ cửa chính đi thẳng đến quầy tiếp đón."),
    ("CL-201", "Phòng khám 201", "Khám ngoại trú", "Tòa A", "2", "C", "Tầng 2, khu C."),
    ("LAB-105", "Phòng xét nghiệm 105", "Xét nghiệm", "Tòa A", "1", "B", "Tầng 1, khu B."),
    ("PHARM-01", "Nhà thuốc bệnh viện", "Nhà thuốc", "Tòa A", "1", "Sảnh", "Cuối sảnh tầng 1."),
    ("CL-202", "Phòng khám 202", "Khám ngoại trú", "Tòa A", "2", "C", "Tầng 2, khu C."), ("CL-203", "Phòng khám tim mạch", "Tim mạch", "Tòa A", "2", "D", "Tầng 2, khu D."),
    ("CL-204", "Phòng khám nhi", "Nhi khoa", "Tòa A", "2", "E", "Tầng 2, khu E."), ("CL-205", "Phòng khám da liễu", "Khám ngoại trú", "Tòa A", "2", "C", "Tầng 2, khu C."),
    ("CL-206", "Phòng khám sản", "Khám ngoại trú", "Tòa A", "2", "F", "Tầng 2, khu F."), ("LAB-106", "Phòng xét nghiệm 106", "Xét nghiệm", "Tòa A", "1", "B", "Tầng 1, khu B."),
    ("IMG-201", "Phòng siêu âm", "Chẩn đoán hình ảnh", "Tòa A", "2", "D", "Tầng 2, khu D."), ("IMG-202", "Phòng X-quang", "Chẩn đoán hình ảnh", "Tòa A", "2", "D", "Tầng 2, khu D."),
    ("PHARM-02", "Quầy thuốc số 2", "Nhà thuốc", "Tòa A", "1", "Sảnh", "Cạnh nhà thuốc."), ("ER-101", "Buồng cấp cứu 101", "Cấp cứu", "Tòa A", "1", "E", "Lối vào cấp cứu."),
    ("ER-102", "Buồng cấp cứu 102", "Cấp cứu", "Tòa A", "1", "E", "Lối vào cấp cứu."), ("ICU-301", "Buồng hồi sức 301", "Hồi sức tích cực", "Tòa A", "3", "A", "Tầng 3, khu A."),
    ("OR-401", "Phòng mổ 401", "Phẫu thuật", "Tòa A", "4", "A", "Tầng 4, khu A."), ("WARD-301", "Buồng theo dõi", "Khám ngoại trú", "Tòa A", "3", "B", "Tầng 3, khu B."),
)
SERVICES = (
    ("CBC", "Công thức máu", "GENERAL", "LAB", 10, 45, "Không cần nhịn ăn", 95000, {"hemoglobin": "g/L", "wbc": "G/L"}, "LAB-105"),
    ("GLU", "Đường huyết", "GENERAL", "LAB", 5, 30, "Nhịn ăn 8 giờ nếu có thể", 45000, {"glucose": "mmol/L"}, "LAB-105"),
    ("LIPID", "Mỡ máu", "CARDIO", "LAB", 10, 60, "Nhịn ăn 8 giờ", 120000, {"cholesterol": "mmol/L"}, "LAB-106"),
    ("ECG", "Điện tâm đồ", "CARDIO", "CARDIOLOGY", 15, 10, "Nghỉ yên 5 phút", 80000, {"rhythm": "text"}, "CL-203"),
    ("ECHO", "Siêu âm tim", "CARDIO", "IMAGING", 25, 20, "Mặc áo rộng", 350000, {"ef": "%"}, "IMG-201"),
    ("XRAY", "X-quang ngực", "GENERAL", "IMAGING", 15, 25, "Tháo vật kim loại", 180000, {"finding": "text"}, "IMG-202"),
    ("USABD", "Siêu âm bụng", "GENERAL", "IMAGING", 20, 20, "Nhịn ăn 6 giờ", 280000, {"finding": "text"}, "IMG-201"),
    ("URINE", "Tổng phân tích nước tiểu", "GENERAL", "LAB", 10, 40, "Lấy mẫu giữa dòng", 65000, {"protein": "text"}, "LAB-106"),
    ("CRP", "CRP định lượng", "PED", "LAB", 10, 50, "Không cần chuẩn bị", 110000, {"crp": "mg/L"}, "LAB-105"),
    ("STREP", "Test liên cầu nhanh", "PED", "LAB", 5, 20, "Không cần chuẩn bị", 90000, {"result": "text"}, "LAB-105"),
    ("VITD", "Vitamin D", "PED", "LAB", 10, 90, "Không cần chuẩn bị", 250000, {"vitamin_d": "ng/mL"}, "LAB-106"),
    ("KNEE", "X-quang khớp gối", "ORTHO", "IMAGING", 15, 30, "Tháo vật kim loại", 220000, {"finding": "text"}, "IMG-202"),
    ("SPINE", "X-quang cột sống", "ORTHO", "IMAGING", 20, 35, "Tháo vật kim loại", 260000, {"finding": "text"}, "IMG-202"),
    ("URIC", "Axit uric", "ORTHO", "LAB", 5, 40, "Không cần nhịn ăn", 55000, {"uric_acid": "umol/L"}, "LAB-105"),
    ("SKIN", "Soi da", "DERM", "OUTPATIENT", 15, 5, "Không bôi mỹ phẩm", 150000, {"finding": "text"}, "CL-205"),
    ("ALLERGY", "Test dị ứng", "DERM", "LAB", 20, 70, "Ngừng kháng histamine theo chỉ định", 400000, {"allergen": "text"}, "LAB-106"),
    ("EAR", "Nội soi tai", "ENT", "OUTPATIENT", 15, 10, "Không cần chuẩn bị", 180000, {"finding": "text"}, "CL-202"),
    ("SINUS", "X-quang xoang", "ENT", "IMAGING", 15, 30, "Tháo vật kim loại", 200000, {"finding": "text"}, "IMG-202"),
    ("PAP", "Phết tế bào cổ tử cung", "OBGYN", "LAB", 20, 1440, "Tránh kỳ kinh", 350000, {"result": "text"}, "LAB-106"),
    ("PELVIC", "Siêu âm phụ khoa", "OBGYN", "IMAGING", 20, 25, "Uống nước trước khám", 300000, {"finding": "text"}, "IMG-201"),
    ("HCG", "Beta hCG", "OBGYN", "LAB", 10, 60, "Không cần nhịn ăn", 160000, {"hcg": "IU/L"}, "LAB-105"),
    ("CTHEAD", "CT sọ não", "NEURO", "IMAGING", 30, 90, "Khai báo dị ứng thuốc cản quang", 1200000, {"finding": "text"}, "IMG-202"),
    ("NEURO", "Khám thần kinh chuyên sâu", "NEURO", "OUTPATIENT", 25, 10, "Mang theo đơn thuốc", 250000, {"finding": "text"}, "CL-201"),
    ("LIVER", "Chức năng gan", "GENERAL", "LAB", 10, 60, "Nhịn ăn 8 giờ", 130000, {"alt": "U/L"}, "LAB-105"),
    ("RENAL", "Chức năng thận", "GENERAL", "LAB", 10, 60, "Không cần nhịn ăn", 120000, {"creatinine": "umol/L"}, "LAB-106"),
)
TEMPLATES = {
    "Nội tổng quát": ("Mệt và đau đầu nhẹ", "Theo dõi ngoại trú", "Paracetamol 500mg", ["CBC", "GLU", "XRAY", "LIVER"]),
    "Tim mạch": ("Hồi hộp khi gắng sức", "Rối loạn lipid máu", "Atorvastatin 10mg", ["ECG", "ECHO", "LIPID"]),
    "Nhi khoa": ("Sốt và ho ba ngày", "Viêm hô hấp trên", "Paracetamol gói", ["CRP", "STREP", "VITD"]),
    "Cơ xương khớp": ("Đau khớp gối", "Thoái hóa khớp gối", "Celecoxib 200mg", ["KNEE", "SPINE", "URIC"]),
    "Da liễu": ("Ngứa và nổi mẩn", "Viêm da tiếp xúc", "Kem hydrocortisone", ["SKIN", "ALLERGY"]),
    "Tai mũi họng": ("Nghẹt mũi và đau họng", "Viêm mũi xoang", "Nước muối sinh lý", ["EAR", "SINUS"]),
    "Sản phụ khoa": ("Đau bụng dưới", "Theo dõi phụ khoa", "Acid folic", ["PAP", "PELVIC", "HCG"]),
    "Thần kinh": ("Chóng mặt tái diễn", "Đau đầu căng cơ", "Betahistine 16mg", ["CTHEAD", "NEURO"]),
}


def _add_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    if column not in {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _anchor(conn: sqlite3.Connection) -> date:
    conn.execute("INSERT OR IGNORE INTO app_meta(key, value) VALUES (?, ?)", (ANCHOR_KEY, ANCHOR))
    return date.fromisoformat(conn.execute("SELECT value FROM app_meta WHERE key = ?", (ANCHOR_KEY,)).fetchone()[0])


def _seed_reference_data(conn: sqlite3.Connection, anchor: date) -> dict[str, list[int]]:
    conn.execute("INSERT OR IGNORE INTO hospital_info VALUES (1, 'Bệnh viện Thông Minh Mô Phỏng', 'Địa chỉ mô phỏng - không tiếp nhận thư', 'SYNTHETIC-CONTACT')")
    conn.executemany("INSERT OR IGNORE INTO departments VALUES (?, ?)", DEPARTMENTS)
    conn.executemany("INSERT OR IGNORE INTO specialties VALUES (?, ?, ?)", SPECIALTIES)
    conn.executemany("INSERT OR IGNORE INTO rooms(code, name, department, building, floor, zone, instructions) VALUES (?, ?, ?, ?, ?, ?, ?)", ROOMS)
    conn.executemany("UPDATE rooms SET floor = ? WHERE code = ?", [("3", "LAB-105"), ("3", "LAB-106"), ("4", "IMG-201"), ("4", "IMG-202")])
    conn.executemany(
        "UPDATE rooms SET instructions = ? WHERE code = ?",
        [("Tầng 3, khu B.", "LAB-105"), ("Tầng 3, khu B.", "LAB-106"), ("Tầng 4, khu D.", "IMG-201"), ("Tầng 4, khu D.", "IMG-202")],
    )
    conn.executemany(
        """INSERT OR IGNORE INTO service_catalog(code, name, specialty_code, department_code, avg_service_min, result_turnaround_min, preparation, mock_price, result_schema_json, room_code)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [(code, name, specialty, dept, duration, turnaround, preparation, price, json.dumps(schema, ensure_ascii=False), room) for code, name, specialty, dept, duration, turnaround, preparation, price, schema, room in SERVICES],
    )
    names = ("Nguyễn An", "Trần Bình", "Lê Chi", "Phạm Dũng", "Hoàng Giang", "Vũ Hạnh", "Đỗ Khánh", "Bùi Lan", "Ngô Minh", "Dương Nga", "Lý Oanh", "Tạ Phúc", "Mai Quân")
    doctor_specs = ["Nội tổng quát"] + [SPECIALTIES[(index - 1) % len(SPECIALTIES)][1] for index in range(2, 15)]
    doctor_rows = [("doctor@demo.local", "Bác sĩ Trần Quốc Minh", "Nội tổng quát")] + [(f"bac-si-{index}@example.test", f"Bác sĩ {name}", doctor_specs[index - 1]) for index, name in enumerate(names, 2)]
    for email, display_name, specialty in doctor_rows:
        conn.execute("INSERT OR IGNORE INTO users(email, password_hash, role, display_name, specialty) VALUES (?, 'mock', 'doctor', ?, ?)", (email, display_name, specialty))
    support_specs = [("ops@demo.local", "Điều phối viên Hồng", "reception", "RECEPTION")] + [
        *[(f"dieu-duong-{i}@example.test", f"Điều dưỡng {i}", "nurse", "OUTPATIENT") for i in range(1, 9)],
        *[(f"ky-thuat-xn-{i}@example.test", f"Kỹ thuật viên xét nghiệm {i}", "lab_technician", "LAB") for i in range(1, 7)],
        *[(f"ky-thuat-cdha-{i}@example.test", f"Kỹ thuật viên hình ảnh {i}", "imaging_technician", "IMAGING") for i in range(1, 5)],
        *[(f"duoc-si-{i}@example.test", f"Dược sĩ {i}", "pharmacist", "PHARMACY") for i in range(1, 5)],
        *[(f"le-tan-{i}@example.test", f"Lễ tân {i}", "reception", "RECEPTION") for i in range(1, 4)],
    ]
    for email, display_name, _, _ in support_specs:
        conn.execute("INSERT OR IGNORE INTO users(email, password_hash, role, display_name) VALUES (?, 'mock', 'ops', ?)", (email, display_name))
    specialty_departments = {name: department for _, name, department in SPECIALTIES}
    for email, _, specialty in doctor_rows:
        user_id = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO staff_profiles(user_id, role, department_code, title, is_synthetic) VALUES (?, 'doctor', ?, 'Bác sĩ', 1)", (user_id, specialty_departments[specialty]))
    for email, _, role, department in support_specs:
        user_id = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]
        conn.execute("INSERT OR IGNORE INTO staff_profiles(user_id, role, department_code, title, is_synthetic) VALUES (?, ?, ?, ?, 1)", (user_id, role, department, role.replace("_", " ")))
    room_for = {"OUTPATIENT": "CL-201", "LAB": "LAB-105", "IMAGING": "IMG-201", "PHARMACY": "PHARM-01", "RECEPTION": "REG-01"}
    for profile_id, department in conn.execute("SELECT id, department_code FROM staff_profiles WHERE is_synthetic = 1"):
        shifts = []
        rng = random.Random(SEED + profile_id)
        for offset in range(30):
            if rng.random() < 0.22:  # scheduled days off
                continue
            shifts.append((profile_id, (anchor + timedelta(days=offset)).isoformat(), "morning" if (profile_id + offset) % 2 else "afternoon", "Ca sáng" if (profile_id + offset) % 2 else "Ca chiều", room_for.get(department)))
        conn.executemany("INSERT OR IGNORE INTO staff_shifts(staff_profile_id, shift_date, shift_code, shift_name, room_code) VALUES (?, ?, ?, ?, ?)", shifts)
    by_specialty: dict[str, list[int]] = {}
    for user_id, specialty in conn.execute("SELECT id, specialty FROM users WHERE role = 'doctor'"):
        by_specialty.setdefault(specialty, []).append(user_id)
    return by_specialty


def _event(conn: sqlite3.Connection, stamp: datetime, event_type: str, encounter_id: int, task_id: int | None, room_id: int | None, department: str, actor_id: int | None, metadata: str) -> None:
    conn.execute("INSERT INTO events(timestamp, type, actor_user_id, encounter_id, care_task_id, room_id, department, metadata_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (stamp.isoformat(timespec="seconds"), event_type, actor_id, encounter_id, task_id, room_id, department, metadata))


def _seed_history(conn: sqlite3.Connection, doctors: dict[str, list[int]], anchor: date) -> None:
    if conn.execute("SELECT COUNT(*) FROM encounters WHERE is_synthetic = 1").fetchone()[0]:
        return
    rng = random.Random(SEED)
    service = {row[0]: row for row in SERVICES}
    room_ids = {code: row[0] for code, row in ((code, conn.execute("SELECT id FROM rooms WHERE code = ?", (code,)).fetchone()) for code in {item[-1] for item in SERVICES} | {"CL-201", "CL-202"})}
    days = sorted(rng.choices(range(30), weights=[5 if (anchor + timedelta(days=day)).weekday() < 5 else 1 for day in range(30)], k=500))
    for n, day_offset in enumerate(days):
        specialty = SPECIALTIES[n % len(SPECIALTIES)][1]
        reason, diagnosis, medication, service_codes = TEMPLATES[specialty]
        start_minutes = rng.randint(0, 240) if rng.random() < 0.72 else rng.randint(360, 510)
        created = datetime.combine(anchor + timedelta(days=day_offset), time(7)) + timedelta(minutes=start_minutes)
        urgent = n % 47 == 0
        walk_in = rng.random() < 0.35
        long_queue = n % 29 == 0
        abnormal = n % 23 == 0
        route_change = n % 37 == 0
        revisit = n % 19 == 0
        anomaly = n % 41 == 0
        scenarios = [name for name, enabled in (("urgent_priority", urgent), ("walk_in", walk_in), ("long_peak_queue", long_queue), ("abnormal_result", abnormal), ("multi_service_visit", n % 5 == 0), ("room_reassignment", route_change), ("revisit_prescription", revisit), ("operational_anomaly", anomaly)) if enabled]
        if specialty == "Nhi khoa":
            birth_year, age_group = 2016 + n % 8, "child"
        elif n % 27 == 0:
            birth_year, age_group = 1935 + n % 10, "elderly"
        else:
            birth_year, age_group = 1965 + n % 40, "adult"
        gender = "female" if specialty == "Sản phụ khoa" or n % 2 else "male"
        province = ("Hà Nội", "Bắc Ninh", "Hưng Yên", "Hải Dương", "Vĩnh Phúc", "Phú Thọ")[n % 6]
        patient_id = conn.execute("""INSERT INTO patients(name, phone, birth_date, created_at, is_synthetic, gender, province, age_group)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?)""", (f"Bệnh nhân Mô phỏng {n + 1:03d}", f"SYN-PATIENT-{n + 1:04d}", f"{birth_year}-{1 + n % 12:02d}-{1 + n % 27:02d}", created.isoformat(timespec="seconds"), gender, province, age_group)).lastrowid
        doctor_id = doctors[specialty][n % len(doctors[specialty])]
        queue_number = (1 + n % 4) if urgent else (45 if long_queue else 5 + n % 20)
        completed = created + timedelta(minutes=75 + (n % 4) * 10)
        appointment_id = None
        if not walk_in:
            booked_at = created - timedelta(days=1 + n % 21, hours=n % 5)
            appointment_id = conn.execute("""INSERT INTO appointments(patient_id, scheduled_for, specialty, status, suggestion_rank, created_at, is_synthetic, metadata_json, booking_channel, booked_at)
                VALUES (?, ?, ?, 'booked', ?, ?, 1, ?, ?, ?)""", (patient_id, created.isoformat(timespec="seconds"), specialty, 1 + n % 3, booked_at.isoformat(timespec="seconds"), json.dumps({"synthetic": True, "slot_load": 3 + n % 14}, ensure_ascii=False), ("web", "hotline", "counter")[n % 3], booked_at.isoformat(timespec="seconds"))).lastrowid
        encounter_id = conn.execute("""INSERT INTO encounters(patient_id, appointment_id, specialty, status, doctor_id, checkin_at, paid_at, created_at, completed_at, is_synthetic, priority, visit_source, reason, triage_level)
            VALUES (?, ?, ?, 'completed', ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)""", (patient_id, appointment_id, specialty, doctor_id, (created + timedelta(minutes=3)).isoformat(timespec="seconds"), (created + timedelta(minutes=6)).isoformat(timespec="seconds"), created.isoformat(timespec="seconds"), completed.isoformat(timespec="seconds"), "urgent" if urgent else "routine", "walk_in" if walk_in else "appointment", reason, 2 if urgent else 4)).lastrowid
        consultation_room = room_ids["CL-201"]
        consultation_id = conn.execute("""INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, doctor_id, status, instructions, requested_by, created_at, completed_at, result_text, queue_number)
            VALUES (?, 'consultation', ?, 'Khám ngoại trú', ?, ?, 'completed', 'Hoàn tất trong dữ liệu mô phỏng.', ?, ?, ?, ?, ?)""", (encounter_id, f"Khám {specialty}", consultation_room, doctor_id, doctor_id, (created + timedelta(minutes=10)).isoformat(timespec="seconds"), (created + timedelta(minutes=30)).isoformat(timespec="seconds"), diagnosis, queue_number)).lastrowid
        task_ids = [consultation_id]
        selected = service_codes[:1 + n % min(4, len(service_codes))]
        for pos, code in enumerate(selected):
            _, name, _, department, _, _, _, _, _, room_code = service[code]
            result_ready = created + timedelta(minutes=60 + pos)
            is_abnormal = abnormal and pos == 0
            task_ids.append(conn.execute("""INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, status, instructions, requested_by, created_at, completed_at, result_text, result_ready_at, queue_number, service_code, expected_return_at, turnaround_min, result_json, abnormal_flag)
                VALUES (?, 'lab', ?, ?, ?, 'completed', 'Dịch vụ mô phỏng đã hoàn tất.', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (encounter_id, name, dict(DEPARTMENTS)[department], room_ids[room_code], doctor_id, (created + timedelta(minutes=31 + pos)).isoformat(timespec="seconds"), (created + timedelta(minutes=55 + pos)).isoformat(timespec="seconds"), "BẤT THƯỜNG: cần theo dõi" if is_abnormal else "Bình thường", result_ready.isoformat(timespec="seconds"), queue_number, code, result_ready.isoformat(timespec="seconds"), service[code][5], json.dumps({"status": "abnormal" if is_abnormal else "normal", "synthetic": True}, ensure_ascii=False), 1 if is_abnormal else 0)).lastrowid)
        conn.execute("INSERT INTO clinical_records(encounter_id, doctor_id, phase, symptoms, notes, diagnosis, created_at) VALUES (?, ?, 'final', ?, 'Ghi chú hoàn toàn mô phỏng.', ?, ?)", (encounter_id, doctor_id, reason, diagnosis, (created + timedelta(minutes=35)).isoformat(timespec="seconds")))
        conn.execute("INSERT INTO prescriptions(encounter_id, doctor_id, medication, instructions, revisit_date, created_at) VALUES (?, ?, ?, 'Dùng theo hướng dẫn bác sĩ.', ?, ?)", (encounter_id, doctor_id, medication, (created.date() + timedelta(days=14)).isoformat() if revisit else None, (created + timedelta(minutes=65)).isoformat(timespec="seconds")))
        event_types = ["encounter_registered", "triage_completed", "queue_joined", "patient_called", "consultation_started", "consultation_completed", "service_ordered", "sample_collected", "service_started", "service_performed", "result_reviewed", "result_ready", "prescription_issued", "discharge_ready", "checked_out", "audit_completed"]
        if route_change:
            event_types[8:10] = ["room_reassignment", "route_changed"]
        if anomaly:
            event_types[-1] = "operational_anomaly"
        for index, event_type in enumerate(event_types):
            task_id = task_ids[min(len(task_ids) - 1, max(0, index - 5))]
            room_id = consultation_room if index < 6 else room_ids[service[selected[0]][-1]]
            if route_change and event_type == "room_reassignment":
                room_id = consultation_room
            if route_change and event_type == "route_changed":
                room_id = room_ids[service[selected[0]][-1]]
            event_metadata = json.dumps({"synthetic": True, "template": scenarios or ["routine_visit"], "queue": {"number": queue_number, "ahead": max(0, queue_number - 1)}, "location": {"room_id": room_id, "building": "Tòa A"}, "staffing": {"active_staff": 2 + n % 4, "shift": "morning" if created.hour < 12 else "afternoon"}, "movement": {"from_floor": 1, "to_floor": 2 + (index >= 6)}, "room_load": {"active_cases": 3 + n % 18, "peak": 7 <= created.hour <= 11}}, ensure_ascii=False, separators=(",", ":"))
            _event(conn, created + timedelta(minutes=index * 5), event_type, encounter_id, task_id, room_id, "Khám ngoại trú", doctor_id, event_metadata)
    for n, status in enumerate(("cancelled",) * 8 + ("no_show",) * 8):
        patient_id = conn.execute("INSERT INTO patients(name, phone, birth_date, created_at, is_synthetic) VALUES (?, ?, '1990-01-01', ?, 1)", (f"Lịch hẹn Mô phỏng {n + 1:02d}", f"SYN-APPOINTMENT-{n + 1:03d}", datetime.combine(anchor, time()).isoformat(timespec="seconds"))).lastrowid
        conn.execute("INSERT INTO appointments(patient_id, scheduled_for, specialty, status, created_at, is_synthetic, metadata_json) VALUES (?, ?, 'Nội tổng quát', ?, ?, 1, ?)", (patient_id, datetime.combine(anchor + timedelta(days=n), time(9)).isoformat(timespec="seconds"), status, datetime.combine(anchor - timedelta(days=2), time(9)).isoformat(timespec="seconds"), json.dumps({"synthetic": True, "template": "cancelled_appointment" if status == "cancelled" else "no_show"}, ensure_ascii=False)))


def _history_enabled() -> bool:
    configured = os.getenv("SMART_HOSPITAL_SEED_HISTORY")
    return configured == "1" if configured is not None else os.getenv("SMART_HOSPITAL_ENV", "development") != "production"


def _seed_enrichment(conn: sqlite3.Connection) -> None:
    """Fill additive AI features for old and newly seeded synthetic visits."""
    staff_ids = [row[0] for row in conn.execute("SELECT id FROM staff_profiles WHERE is_synthetic = 1 ORDER BY id")]
    for index, profile_id in enumerate(staff_ids):
        conn.execute("""UPDATE staff_profiles SET employee_code = ?, qualification = ?, experience_years = ?,
            secondary_specialties_json = ?, skill_codes_json = ?, average_service_min = ? WHERE id = ?""",
            (f"SYN-STAFF-{index + 1:03d}", "CKII" if index % 9 == 0 else "Đại học", 2 + index % 24,
             json.dumps(["Cấp cứu cơ bản"] if index % 5 == 0 else [], ensure_ascii=False),
             json.dumps(["consultation", "clinical_review"] if index < 14 else ["operations"], ensure_ascii=False), 12 + index % 14, profile_id))
    triage_staff = staff_ids[14] if len(staff_ids) > 14 else None
    symptom_codes = {
        "Nội tổng quát": ["fatigue", "headache"], "Tim mạch": ["palpitation", "exertional_dyspnea"],
        "Nhi khoa": ["fever", "cough"], "Cơ xương khớp": ["joint_pain", "limited_mobility"],
        "Da liễu": ["pruritus", "rash"], "Tai mũi họng": ["nasal_congestion", "sore_throat"],
        "Sản phụ khoa": ["pelvic_pain"], "Thần kinh": ["dizziness", "recurrent_headache"],
    }
    disease_groups = {name: code for code, name, _ in SPECIALTIES}
    rows = conn.execute("""SELECT e.id, e.patient_id, e.specialty, e.created_at, e.priority, e.reason,
        COALESCE(cr.diagnosis, 'Theo dõi ngoại trú') diagnosis, p.age_group, p.gender
        FROM encounters e JOIN patients p ON p.id = e.patient_id
        LEFT JOIN clinical_records cr ON cr.encounter_id = e.id AND cr.phase = 'final'
        WHERE e.is_synthetic = 1 ORDER BY e.id""").fetchall()
    for index, row in enumerate(rows):
        encounter_id, patient_id, specialty, created_at, priority, reason, diagnosis, age_group, gender = row
        rng = random.Random(SEED + encounter_id * 17)
        chronic = (["Tăng huyết áp"] if age_group == "elderly" or index % 11 == 0 else []) + (["Đái tháo đường type 2"] if index % 31 == 0 else [])
        allergy = ["Penicillin"] if index % 43 == 0 else []
        mobility = "wheelchair" if age_group == "elderly" and index % 3 == 0 else ("walking_aid" if index % 71 == 0 else "none")
        pregnancy = "pregnant" if specialty == "Sản phụ khoa" and index % 3 == 0 else "not_applicable"
        conn.execute("""INSERT OR IGNORE INTO patient_profiles VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (patient_id, ("office", "manual", "student", "retired")[index % 4], ("self_pay", "mock_insurance")[index % 2], round(1.5 + index % 48 * .8, 1),
             "rural" if index % 4 == 0 else "urban", mobility, json.dumps(chronic, ensure_ascii=False), json.dumps(allergy, ensure_ascii=False),
             json.dumps(["Amlodipine"] if "Tăng huyết áp" in chronic else [], ensure_ascii=False), index % 8, 1 if index % 37 == 0 else 0,
             ("never", "former", "current")[index % 3], pregnancy))
        measured = (datetime.fromisoformat(created_at) + timedelta(minutes=7)).isoformat(timespec="seconds")
        temperature = round(38.2 + rng.random() if specialty == "Nhi khoa" and index % 3 == 0 else 36.2 + rng.random() * .8, 1)
        systolic = 145 + index % 25 if specialty == "Tim mạch" and index % 4 == 0 else 105 + index % 30
        pulse = 105 + index % 18 if priority == "urgent" else 65 + index % 30
        height = 115 + index % 35 if age_group == "child" else 150 + index % 35
        weight = 20 + index % 25 if age_group == "child" else 48 + index % 45
        conn.execute("""INSERT OR IGNORE INTO vital_signs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (encounter_id, measured, triage_staff, temperature, pulse, systolic, 65 + index % 25, 14 + index % 8,
             93.0 if priority == "urgent" and index % 2 == 0 else round(96 + rng.random() * 3, 1), height, weight,
             round(weight / ((height / 100) ** 2), 1), 7 if priority == "urgent" else index % 6, "alert", "repeated" if index % 53 == 0 else "valid"))
        severity = "urgent" if priority == "urgent" else ("moderate" if index % 4 == 0 else "mild")
        conn.execute("""INSERT OR IGNORE INTO clinical_features VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (encounter_id, reason or "Khám sức khỏe", json.dumps(symptom_codes.get(specialty, ["unspecified"]), ensure_ascii=False),
             2 + index % 336, severity, disease_groups.get(specialty, "GENERAL"), "Chẩn đoán sơ bộ: " + (reason or specialty), diagnosis,
             "revisit" if index % 19 == 0 else "home_monitoring", json.dumps(chronic, ensure_ascii=False),
             json.dumps(["Tăng huyết áp gia đình"] if index % 17 == 0 else [], ensure_ascii=False), len(chronic)))
        stamp = datetime.fromisoformat(created_at)
        waiting = 3 + index % 26
        conn.execute("""INSERT OR IGNORE INTO operational_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (encounter_id, created_at, next((department for _, name, department in SPECIALTIES if name == specialty), "OUTPATIENT"), "CL-201", waiting,
             2 + index % 5, 1 + index % 3, "maintenance" if index % 97 == 0 else "available", round(min(1, waiting / 24), 2),
             1 if 7 <= stamp.hour <= 11 else 0, ("clear", "rain", "hot")[index % 3]))
        perceived_wait = 8 + index % 55
        conn.execute("""INSERT OR IGNORE INTO patient_feedback VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (encounter_id, 2 if perceived_wait > 45 else 4 + index % 2, perceived_wait, 0 if index % 29 == 0 else 1,
             "long_wait" if perceived_wait > 45 else ("directions" if index % 61 == 0 else None), 0 if index % 83 == 0 else 1, 1 if index % 47 == 0 else 0))


def seed_mock_data(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    for table, column, definition in (("patients", "is_synthetic", "INTEGER NOT NULL DEFAULT 0"), ("patients", "gender", "TEXT"), ("patients", "province", "TEXT"), ("patients", "age_group", "TEXT"), ("appointments", "is_synthetic", "INTEGER NOT NULL DEFAULT 0"), ("appointments", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"), ("appointments", "booking_channel", "TEXT"), ("appointments", "booked_at", "TEXT"), ("encounters", "is_synthetic", "INTEGER NOT NULL DEFAULT 0"), ("encounters", "priority", "TEXT NOT NULL DEFAULT 'routine'"), ("encounters", "visit_source", "TEXT NOT NULL DEFAULT 'appointment'"), ("encounters", "reason", "TEXT"), ("encounters", "triage_level", "INTEGER"), ("care_tasks", "service_code", "TEXT"), ("care_tasks", "expected_return_at", "TEXT"), ("care_tasks", "turnaround_min", "INTEGER"), ("care_tasks", "result_json", "TEXT"), ("care_tasks", "abnormal_flag", "INTEGER NOT NULL DEFAULT 0"), ("service_catalog", "avg_service_min", "INTEGER"), ("service_catalog", "result_turnaround_min", "INTEGER"), ("service_catalog", "preparation", "TEXT"), ("service_catalog", "mock_price", "INTEGER"), ("service_catalog", "result_schema_json", "TEXT"), ("service_catalog", "room_code", "TEXT"), ("staff_profiles", "employee_code", "TEXT"), ("staff_profiles", "qualification", "TEXT"), ("staff_profiles", "experience_years", "INTEGER"), ("staff_profiles", "secondary_specialties_json", "TEXT"), ("staff_profiles", "skill_codes_json", "TEXT"), ("staff_profiles", "average_service_min", "INTEGER"), ("staff_shifts", "shift_name", "TEXT"), ("staff_shifts", "room_code", "TEXT")):
        _add_column(conn, table, column, definition)
    anchor = _anchor(conn)
    doctors = _seed_reference_data(conn, anchor)
    if _history_enabled():
        _seed_history(conn, doctors, anchor)
        _seed_enrichment(conn)
    conn.execute("INSERT OR IGNORE INTO app_meta(key, value) VALUES (?, 'seeded')", (MARKER,))
