from __future__ import annotations

import argparse
import csv
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path


ROOMS = {
    "LAB-105": (["CBC", "GLU", "CRP", "STREP", "URIC", "HCG", "LIVER"], 10, 50),
    "LAB-106": (["LIPID", "URINE", "VITD", "ALLERGY", "RENAL", "PAP"], 12, 70),
    "IMG-201": (["ECHO", "USABD", "PELVIC"], 23, 22),
    "IMG-202": (["XRAY", "KNEE", "SPINE", "SINUS", "CTHEAD"], 20, 35),
    "CL-202": (["EAR"], 15, 10),
    "CL-205": (["SKIN"], 15, 5),
}
FIELDS = [
    "decision_id", "prediction_time", "room_code", "service_codes", "queue_ahead", "queued_work_min", "active_cases",
    "active_staff", "equipment_available", "hour", "weekday", "is_peak", "group_size", "avg_service_min",
    "max_tat_min", "travel_min", "arrival_offset_min", "priority", "queue_wait_min", "actual_wait_min",
    "actual_service_min", "actual_tat_min",
]


def generate(output: Path, *, days: int = 84, decisions_per_day: int = 80, seed: int = 20260718) -> int:
    rng = random.Random(seed)
    anchor = date(2026, 1, 5)
    output.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for day_offset in range(days):
            day = anchor + timedelta(days=day_offset)
            for decision_index in range(decisions_per_day):
                hour = rng.randint(7, 16)
                minute = rng.randrange(0, 60, 5)
                prediction_time = datetime.combine(day, time(hour, minute)).isoformat(timespec="seconds")
                candidate_count = rng.randint(2, 4)
                for room_code in rng.sample(list(ROOMS), candidate_count):
                    codes, base_service, base_tat = ROOMS[room_code]
                    group_size = rng.randint(1, min(3, len(codes)))
                    service_codes = sorted(rng.sample(codes, group_size))
                    is_peak = int(day.weekday() < 5 and 8 <= hour <= 11)
                    queue_ahead = max(0, int(rng.gauss(6 if is_peak else 2, 3)))
                    active_staff = rng.choice([1, 1, 2, 2, 3])
                    equipment_available = int(rng.random() > 0.025)
                    queued_work = queue_ahead * base_service
                    priority = "urgent" if rng.random() < 0.04 else "routine"
                    travel = rng.choice([0, 2, 3, 5, 6, 8, 11])
                    workload = queued_work / max(1, active_staff)
                    congestion = (1.35 if is_peak else 1.0) * (1.7 if not equipment_available else 1.0)
                    priority_factor = 0.35 if priority == "urgent" else 1.0
                    wait = max(0.0, workload * congestion * priority_factor + rng.gauss(0, 3 + queue_ahead * .35))
                    service = max(1.0, base_service * (0.82 + .18 * group_size) / max(0.8, active_staff ** .18) + rng.gauss(0, 2.2))
                    tat = max(1.0, base_tat * (1.18 if is_peak else 1.0) + 2.5 * group_size + rng.gauss(0, 5.5))
                    row = {
                        "decision_id": f"SIM-{day.isoformat()}-{decision_index:04d}",
                        "prediction_time": prediction_time, "room_code": room_code,
                        "service_codes": ",".join(service_codes), "queue_ahead": queue_ahead,
                        "queued_work_min": queued_work, "active_cases": queue_ahead + rng.randint(0, 4),
                        "active_staff": active_staff, "equipment_available": equipment_available, "hour": hour,
                        "weekday": day.weekday(), "is_peak": is_peak, "group_size": group_size,
                        "avg_service_min": base_service, "max_tat_min": base_tat, "travel_min": travel,
                        "arrival_offset_min": rng.choice([0, 5, 10, 15]), "priority": priority,
                        "queue_wait_min": queued_work, "actual_wait_min": round(wait, 3),
                        "actual_service_min": round(service, 3), "actual_tat_min": round(tat, 3),
                    }
                    writer.writerow(row)
                    count += 1
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate point-in-time synthetic US2 candidate rows.")
    parser.add_argument("--output", type=Path, default=Path("ai_data/us2_candidates.csv"))
    parser.add_argument("--days", type=int, default=84)
    parser.add_argument("--decisions-per-day", type=int, default=80)
    args = parser.parse_args()
    print(f"generated_rows={generate(args.output, days=args.days, decisions_per_day=args.decisions_per_day)}")
