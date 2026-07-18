import importlib
import io
import json
import sys
import zipfile

import pytest
from fastapi.testclient import TestClient


def login(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": "demo123"})
    assert response.status_code == 200, response.text


def test_complete_outpatient_queue_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "test.db"))
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    app_module = importlib.import_module("app")

    with TestClient(app_module.app) as patient, TestClient(app_module.app) as ops, TestClient(app_module.app) as doctor:
        assert patient.get("/api/events/stream").status_code == 401
        login(patient, "patient@demo.local")
        suggestion = patient.get("/api/appointments/suggestions").json()[0]
        created = patient.post(
            "/api/appointments",
            json={"scheduled_for": suggestion["scheduled_for"], "suggestion_rank": suggestion["rank"]},
        )
        encounter_id = created.json()["encounter_id"]
        assert patient.post(f"/api/encounters/{encounter_id}/check-in").status_code == 200
        assert patient.post(f"/api/encounters/{encounter_id}/pay").status_code == 200

        login(ops, "ops@demo.local")
        assert ops.post(f"/api/encounters/{encounter_id}/assign", json={}).status_code == 200
        assert ops.post(f"/api/encounters/{encounter_id}/assign", json={}).status_code == 409
        initial = patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]

        login(doctor, "doctor@demo.local")
        clinical_body = {
            "phase": "initial",
            "symptoms": "Đau đầu",
            "notes": "Theo dõi",
            "diagnosis": "Cần xét nghiệm",
            "test_orders": ["CBC", "GLU"],
        }
        assert doctor.post(f"/api/encounters/{encounter_id}/clinical", json=clinical_body).status_code == 409
        arrived = patient.post(f"/api/care-tasks/{initial['id']}/arrive")
        assert arrived.status_code == 200
        assert arrived.json()["queue_number"] == 1
        assert doctor.post(f"/api/care-tasks/{initial['id']}/call").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/start").status_code == 200
        clinical = doctor.post(f"/api/encounters/{encounter_id}/clinical", json=clinical_body)
        assert clinical.status_code == 200, clinical.text
        lab_ids = clinical.json()["lab_task_ids"]

        first_arrival = patient.post(f"/api/care-tasks/{lab_ids[0]}/arrive")
        assert first_arrival.status_code == 200
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        lab_tasks = [task for task in detail["tasks"] if task["id"] in lab_ids]
        assert {task["status"] for task in lab_tasks} == {"arrived"}
        assert len({task["queue_number"] for task in lab_tasks}) == 1
        assert ops.post(f"/api/care-tasks/{lab_ids[0]}/result", json={"result_text": "Normal"}).status_code == 409
        assert ops.post(f"/api/care-tasks/{lab_ids[0]}/call").status_code == 200
        assert ops.post(f"/api/care-tasks/{lab_ids[0]}/start").status_code == 200
        assert ops.post(f"/api/care-tasks/{lab_ids[0]}/perform").status_code == 200
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        assert {task["status"] for task in detail["tasks"] if task["id"] in lab_ids} == {"waiting_result"}
        assert patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]["status"] == "waiting_result"
        assert ops.post(f"/api/care-tasks/{lab_ids[0]}/result", json={"result_text": "Normal"}).status_code == 200
        followup = next(task for task in patient.get(f"/api/encounters/{encounter_id}").json()["tasks"] if task["kind"] == "followup")
        assert followup["status"] == "blocked"

        assert ops.post(f"/api/care-tasks/{lab_ids[1]}/result", json={"result_text": "Normal"}).status_code == 200
        followup = next(task for task in patient.get(f"/api/encounters/{encounter_id}").json()["tasks"] if task["kind"] == "followup")
        assert followup["status"] == "queued"
        assert patient.post(f"/api/care-tasks/{followup['id']}/arrive").status_code == 200
        assert doctor.post(f"/api/care-tasks/{followup['id']}/call").status_code == 200
        assert doctor.post(f"/api/care-tasks/{followup['id']}/start").status_code == 200
        final = doctor.post(
            f"/api/encounters/{encounter_id}/clinical",
            json={
                "phase": "final",
                "symptoms": "Đau đầu",
                "notes": "Kết quả ổn",
                "diagnosis": "Theo dõi tại nhà",
                "medication": "Paracetamol 500mg",
                "medication_instructions": "Uống sau ăn",
                "revisit_date": "2026-08-01",
            },
        )
        assert final.status_code == 200, final.text
        pharmacy_id = ops.get("/api/ops/dashboard").json()["pharmacy"][0]["id"]
        assert patient.post(f"/api/care-tasks/{pharmacy_id}/arrive").status_code == 200
        assert ops.post(f"/api/care-tasks/{pharmacy_id}/call").status_code == 200
        assert ops.post(f"/api/care-tasks/{pharmacy_id}/start").status_code == 200
        assert ops.post(f"/api/care-tasks/{pharmacy_id}/complete").status_code == 200

        events = patient.get(f"/api/encounters/{encounter_id}/events").json()
        event_types = [item["type"] for item in events]
        assert event_types.index("appointment_created") < event_types.index("checked_in") < event_types.index("doctor_room_assigned")
        assert {"queue_joined", "patient_called", "service_performed", "lab_result_ready", "prescription_issued", "checked_out"} <= set(event_types)
        assert all(item["timestamp"] for item in events)
        exported = ops.get("/api/events/export.csv")
        assert exported.status_code == 200
        assert "lab_result_ready" in exported.text
        dataset = ops.get("/api/data/export.zip")
        assert dataset.status_code == 200
        with zipfile.ZipFile(io.BytesIO(dataset.content)) as archive:
            expected = {"patients.csv", "staff.csv", "shifts.csv", "appointments.csv", "encounters.csv", "vitals.csv", "clinical.csv", "services.csv", "queues.csv", "movements.csv", "prescriptions.csv", "operations.csv", "feedback.csv", "events.csv", "hospital_catalog.csv", "dataset_manifest.json"}
            assert expected == set(archive.namelist())
            manifest = json.loads(archive.read("dataset_manifest.json"))
            assert manifest["synthetic_only"] is True
            assert manifest["datasets"]["events.csv"] > 0
        unauthenticated = TestClient(app_module.app).get("/api/data/export.zip")
        assert unauthenticated.status_code == 401


def test_production_requires_session_secret(monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_ENV", "production")
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    sys.modules.pop("app", None)
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        importlib.import_module("app")
