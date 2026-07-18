import importlib
import math
import sys

from fastapi.testclient import TestClient


def login(client, email):
    response = client.post("/api/auth/login", json={"email": email, "password": "demo123"})
    assert response.status_code == 200, response.text


def test_catalog_orders_are_grouped_and_route_selection_is_persisted(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "service-groups.db"))
    monkeypatch.setenv("SMART_HOSPITAL_SEED_HISTORY", "0")
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    app_module = importlib.import_module("app")

    with TestClient(app_module.app) as patient, TestClient(app_module.app) as doctor, TestClient(app_module.app) as ops:
        login(patient, "patient@demo.local")
        suggestion = patient.get("/api/appointments/suggestions").json()[0]
        encounter_id = patient.post("/api/appointments", json={"scheduled_for": suggestion["scheduled_for"]}).json()["encounter_id"]
        with app_module.db() as conn:
            patient_id = conn.execute("SELECT patient_id FROM encounters WHERE id = ?", (encounter_id,)).fetchone()[0]
            conn.execute(
                """INSERT OR REPLACE INTO patient_profiles(
                   patient_id, occupation_group, insurance_type, distance_km, residence_type, mobility_support,
                   chronic_conditions_json, allergies_json, current_medications_json, prior_visits,
                   prior_no_shows, smoking_status, pregnancy_status
                   ) VALUES (?, 'retired', 'mock_insurance', 3, 'urban', 'wheelchair', '[]', '[]', '[]', 0, 0, 'never', 'not_applicable')""",
                (patient_id,),
            )
        assert patient.post(f"/api/encounters/{encounter_id}/check-in").status_code == 200
        assert patient.post(f"/api/encounters/{encounter_id}/pay").status_code == 200
        login(ops, "ops@demo.local")
        assert ops.post(f"/api/encounters/{encounter_id}/assign", json={}).status_code == 200
        initial = patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]
        login(doctor, "doctor@demo.local")
        catalog = doctor.get("/api/service-catalog")
        assert catalog.status_code == 200
        ultrasound_name = next(item["name"] for item in catalog.json() if item["code"] == "USABD")
        assert patient.post(f"/api/care-tasks/{initial['id']}/arrive").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/call").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/start").status_code == 200
        ordered = doctor.post(
            f"/api/encounters/{encounter_id}/clinical",
            json={"phase": "initial", "test_orders": ["CBC", "GLU", "XRAY", ultrasound_name]},
        )
        assert ordered.status_code == 200, ordered.text
        task_ids = ordered.json()["lab_task_ids"]

        dashboard = patient.get("/api/patient/dashboard").json()["encounter"]
        assert len(dashboard["destination_groups"]) == 3
        assert dashboard["recommended_route_room_ids"][0] == dashboard["recommended_room_id"]
        assert set(dashboard["recommended_route_room_ids"]) == {group["room_id"] for group in dashboard["destination_groups"]}
        assert dashboard["predicted_completion_p90_min"] >= dashboard["predicted_completion_p50_min"]
        assert dashboard["recommendation_source"] in {"model", "heuristic"}
        assert all(group["predicted_wait_p90_min"] >= group["predicted_wait_p50_min"] for group in dashboard["destination_groups"])
        assert {group["mobility_support"] for group in dashboard["destination_groups"]} == {"wheelchair"}
        with app_module.db() as conn:
            current_room = app_module.encounter_current_room(conn, encounter_id)
        for group in dashboard["destination_groups"]:
            base_travel = 3 * abs(app_module.room_floor(group["room"]) - app_module.room_floor(current_room)) + (2 if group["room"]["zone"] != current_room["zone"] else 0)
            assert group["travel_min"] == math.ceil(base_travel * 1.6)
        with app_module.db() as conn:
            assert conn.execute("SELECT COUNT(*) FROM us2_route_decisions WHERE encounter_id = ?", (encounter_id,)).fetchone()[0] == 1
        patient.get("/api/patient/dashboard")
        with app_module.db() as conn:
            assert conn.execute("SELECT COUNT(*) FROM us2_route_decisions WHERE encounter_id = ?", (encounter_id,)).fetchone()[0] == 1
        by_room = {group["room"]["code"]: group for group in dashboard["destination_groups"]}
        assert {item["service_code"] for item in by_room["LAB-105"]["tasks"]} == {"CBC", "GLU"}
        assert {item["service_code"] for item in by_room["IMG-201"]["tasks"]} == {"USABD"}
        assert {item["service_code"] for item in by_room["IMG-202"]["tasks"]} == {"XRAY"}
        assert dashboard["recommended_room_id"] in {group["room_id"] for group in dashboard["destination_groups"]}
        assert patient.post(f"/api/encounters/{encounter_id}/route-selection", json={"room_id": initial["room_id"]}).status_code == 422

        lab_group = by_room["LAB-105"]
        assert patient.post(f"/api/care-tasks/{lab_group['tasks'][0]['id']}/arrive").status_code == 200
        assert patient.get("/api/patient/dashboard").json()["encounter"]["selected_room_id"] == lab_group["room_id"]
        lab_id = next(task_id for task_id in task_ids if next(task for task in lab_group["tasks"] if task["id"] == task_id)["service_code"] == "CBC")
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        lab_tasks = [task for task in detail["tasks"] if task["id"] in {item["id"] for item in lab_group["tasks"]}]
        assert {task["status"] for task in lab_tasks} == {"arrived"}
        assert len({task["queue_number"] for task in lab_tasks}) == 1
        assert ops.post(f"/api/care-tasks/{lab_id}/call").status_code == 200
        assert ops.post(f"/api/care-tasks/{lab_id}/start").status_code == 200
        assert ops.post(f"/api/care-tasks/{lab_id}/perform").status_code == 200
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        assert {task["status"] for task in detail["tasks"] if task["id"] in {item["id"] for item in lab_group["tasks"]}} == {"waiting_result"}

        for task in lab_tasks:
            assert ops.post(f"/api/care-tasks/{task['id']}/result", json={"result_text": "Normal"}).status_code == 200
        for index, code in enumerate(("IMG-201", "IMG-202")):
            group = by_room[code]
            assert patient.post(f"/api/encounters/{encounter_id}/route-selection", json={"room_id": group["room_id"]}).status_code == 200
            representative = group["tasks"][0]["id"]
            assert ops.post(f"/api/care-tasks/{representative}/call").status_code == 200
            assert ops.post(f"/api/care-tasks/{representative}/start").status_code == 200
            assert ops.post(f"/api/care-tasks/{representative}/perform").status_code == 200
            assert ops.post(f"/api/care-tasks/{representative}/result", json={"result_text": "Normal"}).status_code == 200

        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        assert next(task for task in detail["tasks"] if task["kind"] == "followup")["status"] == "queued"
        assert "route_selected" in [event["type"] for event in patient.get(f"/api/encounters/{encounter_id}/events").json()]


def test_group_queue_ignores_stale_tickets_and_keeps_next_room_selection(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "queue-regressions.db"))
    monkeypatch.setenv("SMART_HOSPITAL_SEED_HISTORY", "0")
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    app_module = importlib.import_module("app")

    with TestClient(app_module.app) as patient, TestClient(app_module.app) as doctor, TestClient(app_module.app) as ops:
        login(patient, "patient@demo.local")
        slot = patient.get("/api/appointments/suggestions").json()[0]["scheduled_for"]
        encounter_id = patient.post("/api/appointments", json={"scheduled_for": slot}).json()["encounter_id"]
        assert patient.post(f"/api/encounters/{encounter_id}/check-in").status_code == 200
        assert patient.post(f"/api/encounters/{encounter_id}/pay").status_code == 200
        login(ops, "ops@demo.local")
        assert ops.post(f"/api/encounters/{encounter_id}/assign", json={}).status_code == 200
        initial = patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]
        login(doctor, "doctor@demo.local")
        assert patient.post(f"/api/care-tasks/{initial['id']}/arrive").json()["queue_number"] == 1
        assert doctor.post(f"/api/care-tasks/{initial['id']}/call").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/start").status_code == 200
        created = doctor.post(
            f"/api/encounters/{encounter_id}/clinical",
            json={"phase": "initial", "test_orders": ["NEURO", "CBC", "GLU", "XRAY"]},
        )
        assert created.status_code == 200, created.text
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        by_code = {task["service_code"]: task for task in detail["tasks"] if task["kind"] == "lab"}

        with app_module.db() as conn:
            stale_encounter = conn.execute(
                "INSERT INTO encounters(patient_id, specialty, status, created_at) VALUES (1, 'general', 'in_care', '2000-01-01T08:00:00')"
            ).lastrowid
            conn.execute(
                """INSERT INTO care_tasks(encounter_id, kind, label, department, room_id, status, estimated_wait_min, instructions, created_at, arrived_at, queue_number)
                   VALUES (?, 'lab', 'stale', 'lab', ?, 'arrived', 999, 'stale', '2000-01-01T08:00:00', '2000-01-01T08:00:00', 1)""",
                (stale_encounter, by_code["CBC"]["room_id"]),
            )

        dashboard = patient.get("/api/patient/dashboard").json()["encounter"]
        lab_group = next(group for group in dashboard["destination_groups"] if group["room_id"] == by_code["CBC"]["room_id"])
        assert lab_group["queue_wait_min"] == 0
        assert patient.post(f"/api/encounters/{encounter_id}/route-selection", json={"room_id": by_code["XRAY"]["room_id"]}).status_code == 200
        assert doctor.post(f"/api/care-tasks/{by_code['NEURO']['id']}/arrive").json()["queue_number"] == 2
        assert doctor.post(f"/api/care-tasks/{by_code['CBC']['id']}/arrive").status_code == 200
        assert ops.post(f"/api/care-tasks/{by_code['CBC']['id']}/call").status_code == 200
        assert ops.post(f"/api/care-tasks/{by_code['CBC']['id']}/start").status_code == 200
        assert ops.post(f"/api/care-tasks/{by_code['CBC']['id']}/perform").status_code == 200
        assert patient.get("/api/patient/dashboard").json()["encounter"]["selected_room_id"] == by_code["XRAY"]["room_id"]


def test_route_selection_joins_queue_and_two_missed_calls_remove_group(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "attendance.db"))
    monkeypatch.setenv("SMART_HOSPITAL_SEED_HISTORY", "0")
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    app_module = importlib.import_module("app")

    with TestClient(app_module.app) as patient, TestClient(app_module.app) as doctor, TestClient(app_module.app) as ops:
        login(patient, "patient@demo.local")
        slot = patient.get("/api/appointments/suggestions").json()[0]["scheduled_for"]
        encounter_id = patient.post("/api/appointments", json={"scheduled_for": slot}).json()["encounter_id"]
        patient.post(f"/api/encounters/{encounter_id}/check-in")
        patient.post(f"/api/encounters/{encounter_id}/pay")
        login(ops, "ops@demo.local")
        ops.post(f"/api/encounters/{encounter_id}/assign", json={})
        initial = patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]
        login(doctor, "doctor@demo.local")
        patient.post(f"/api/care-tasks/{initial['id']}/arrive")
        doctor.post(f"/api/care-tasks/{initial['id']}/call")
        doctor.post(f"/api/care-tasks/{initial['id']}/start")
        created = doctor.post(
            f"/api/encounters/{encounter_id}/clinical",
            json={"phase": "initial", "test_orders": ["CBC", "GLU", "XRAY"]},
        ).json()
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        by_code = {task["service_code"]: task for task in detail["tasks"] if task["id"] in created["lab_task_ids"]}

        joined = patient.post(
            f"/api/encounters/{encounter_id}/route-selection",
            json={"room_id": by_code["CBC"]["room_id"]},
        )
        assert joined.status_code == 200
        assert joined.json()["queue_number"] == 1
        assert joined.json()["queue_episode_id"]
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        lab_group = [task for task in detail["tasks"] if task["service_code"] in {"CBC", "GLU"}]
        assert {task["status"] for task in lab_group} == {"arrived"}
        assert {task["queue_number"] for task in lab_group} == {1}
        representative = lab_group[0]
        assert ops.post(f"/api/care-tasks/{representative['id']}/call").status_code == 200
        assert ops.post(f"/api/care-tasks/{representative['id']}/start").status_code == 200
        detail = patient.get(f"/api/encounters/{encounter_id}").json()
        assert {task["status"] for task in detail["tasks"] if task["service_code"] in {"CBC", "GLU"}} == {"in_progress"}

        selected = patient.post(
            f"/api/encounters/{encounter_id}/route-selection",
            json={"room_id": by_code["XRAY"]["room_id"]},
        )
        assert selected.status_code == 200
        xray_id = by_code["XRAY"]["id"]
        first_episode_id = selected.json()["queue_episode_id"]
        assert ops.post(f"/api/care-tasks/{xray_id}/call").status_code == 200
        first_miss = ops.post(f"/api/care-tasks/{xray_id}/miss")
        assert first_miss.status_code == 200
        assert first_miss.json() == {"ok": True, "miss_count": 1, "queue_number": 2, "removed": False}
        requeued_xray = next(task for task in patient.get(f"/api/encounters/{encounter_id}").json()["tasks"] if task["id"] == xray_id)
        assert requeued_xray["queue_episode_id"] != first_episode_id
        assert ops.post(f"/api/care-tasks/{xray_id}/call").status_code == 200
        second_miss = ops.post(f"/api/care-tasks/{xray_id}/miss")
        assert second_miss.status_code == 200
        assert second_miss.json() == {"ok": True, "miss_count": 2, "queue_number": None, "removed": True}
        xray = next(task for task in patient.get(f"/api/encounters/{encounter_id}").json()["tasks"] if task["id"] == xray_id)
        assert xray["status"] == "queued"
        assert xray["queue_number"] is None
        assert xray["called_at"] is None
        assert xray["queue_episode_id"] is None


def test_us2_excludes_room_with_live_maintenance_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("SMART_HOSPITAL_DB", str(tmp_path / "maintenance.db"))
    monkeypatch.setenv("SMART_HOSPITAL_SEED_HISTORY", "0")
    sys.path.insert(0, str(__file__).rsplit("tests", 1)[0])
    sys.modules.pop("app", None)
    app_module = importlib.import_module("app")

    with TestClient(app_module.app) as patient, TestClient(app_module.app) as doctor, TestClient(app_module.app) as ops:
        login(patient, "patient@demo.local")
        login(doctor, "doctor@demo.local")
        login(ops, "ops@demo.local")
        slot = patient.get("/api/appointments/suggestions").json()[0]["scheduled_for"]
        encounter_id = patient.post("/api/appointments", json={"scheduled_for": slot}).json()["encounter_id"]
        assert patient.post(f"/api/encounters/{encounter_id}/check-in").status_code == 200
        assert patient.post(f"/api/encounters/{encounter_id}/pay").status_code == 200
        assert ops.post(f"/api/encounters/{encounter_id}/assign", json={}).status_code == 200
        initial = patient.get("/api/patient/dashboard").json()["encounter"]["next_task"]
        assert patient.post(f"/api/care-tasks/{initial['id']}/arrive").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/call").status_code == 200
        assert doctor.post(f"/api/care-tasks/{initial['id']}/start").status_code == 200
        ordered = doctor.post(
            f"/api/encounters/{encounter_id}/clinical", json={"phase": "initial", "test_orders": ["CBC", "XRAY"]},
        ).json()
        with app_module.db() as conn:
            conn.execute(
                """INSERT INTO operational_snapshots(encounter_id, timestamp, department_code, room_code,
                   waiting_count, active_staff, available_rooms, equipment_status, load_ratio, is_peak_hour, weather_mock)
                   VALUES (?, ?, 'IMAGING', 'IMG-202', 0, 1, 0, 'maintenance', 1, 0, 'clear')""",
                (encounter_id, app_module.now()),
            )
        dashboard = patient.get("/api/patient/dashboard").json()["encounter"]
        xray_group = next(group for group in dashboard["destination_groups"] if group["room"]["code"] == "IMG-202")
        assert xray_group["eligible"] is False
        assert xray_group["eligibility_reason"] == "EQUIPMENT_UNAVAILABLE"
        assert xray_group["room_id"] not in dashboard["recommended_route_room_ids"]
        assert patient.post(f"/api/encounters/{encounter_id}/route-selection", json={"room_id": xray_group["room_id"]}).status_code == 422
        lab_task_id = next(task_id for task_id in ordered["lab_task_ids"] if task_id != next(task["id"] for task in xray_group["tasks"]))
        assert patient.post(f"/api/care-tasks/{lab_task_id}/arrive").status_code == 200
