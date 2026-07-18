from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))


def must(response):
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.method} {response.request.url} -> {response.status_code}: {response.text}")
    return response.json()


def login(client, email: str) -> dict[str, Any]:
    return must(client.post("/api/auth/login", json={"email": email, "password": "demo123"}))["user"]


def compact_group(group: dict[str, Any]) -> dict[str, Any]:
    return {
        "room": group["room"]["name"],
        "services": [task["label"] for task in group["tasks"]],
        "status": group["status"],
        "queue_wait_min": group["queue_wait_min"],
        "travel_min": group["travel_min"],
        "score": group["score"],
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SMART_HOSPITAL_DB"] = str(Path(tmp) / "hospital.db")
        os.environ["SMART_HOSPITAL_ENV"] = "demo"
        os.environ["SESSION_SECRET"] = "show-ai-working"
        os.environ["SMART_HOSPITAL_SEED_HISTORY"] = "0"

        from fastapi.testclient import TestClient
        import app as app_module

        app_module.init_db()
        patient = TestClient(app_module.app)
        doctor = TestClient(app_module.app)
        ops = TestClient(app_module.app)

        login(patient, "patient@demo.local")
        doctor_user = login(doctor, "doctor@demo.local")
        login(ops, "ops@demo.local")

        suggestions = must(patient.get("/api/appointments/suggestions"))
        ai_slot = suggestions[0]
        assert ai_slot["rank"] == 1 and "AI" in ai_slot["label"]
        assert ai_slot["bookings"] == min(item["bookings"] for item in suggestions)

        encounter_id = must(patient.post(
            "/api/appointments",
            json={"scheduled_for": ai_slot["scheduled_for"], "suggestion_rank": ai_slot["rank"]},
        ))["encounter_id"]
        must(patient.post(f"/api/encounters/{encounter_id}/check-in"))
        must(patient.post(f"/api/encounters/{encounter_id}/pay"))
        must(ops.post(f"/api/encounters/{encounter_id}/assign", json={"doctor_id": doctor_user["id"]}))

        dashboard = must(patient.get("/api/patient/dashboard"))["encounter"]
        consultation = dashboard["next_task"]
        must(patient.post(f"/api/care-tasks/{consultation['id']}/arrive"))

        doctor_task = must(doctor.get("/api/doctor/dashboard"))[0]
        must(doctor.post(f"/api/care-tasks/{doctor_task['id']}/call"))
        must(doctor.post(f"/api/care-tasks/{doctor_task['id']}/start"))
        must(doctor.post(
            f"/api/encounters/{encounter_id}/clinical",
            json={
                "phase": "initial",
                "symptoms": "Mệt và đau đầu nhẹ",
                "notes": "Demo AI route recommendation",
                "diagnosis": "Cần xét nghiệm xác nhận",
                "test_orders": ["CBC", "GLU", "XRAY"],
            },
        ))

        dashboard = must(patient.get("/api/patient/dashboard"))["encounter"]
        groups = dashboard["destination_groups"]
        recommended = next(group for group in groups if group["room_id"] == dashboard["recommended_room_id"])
        assert len(groups) == 2
        assert sorted(len(group["tasks"]) for group in groups) == [1, 2]
        assert recommended["score"] == min(group["score"] for group in groups)

        route = must(patient.post(
            f"/api/encounters/{encounter_id}/route-selection",
            json={"room_id": recommended["room_id"]},
        ))
        route_event = next(
            item for item in reversed(must(patient.get(f"/api/encounters/{encounter_id}/events")))
            if item["type"] == "route_selected"
        )
        route_meta = json.loads(route_event["metadata_json"])
        assert route_meta["recommended"] is True

        print("AI appointment suggestion")
        print(json.dumps({
            "chosen": ai_slot,
            "all_slots": suggestions,
            "rule_checked": "rank 1 is the lowest current booking count",
        }, ensure_ascii=False, indent=2))
        print()
        print("AI route recommendation")
        print(json.dumps({
            "recommended_room": recommended["room"]["name"],
            "recommendation_reason": dashboard["recommendation_reason"],
            "candidates": [compact_group(group) for group in groups],
            "selected_room_id": route["selected_room_id"],
            "route_event_metadata": route_meta,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
