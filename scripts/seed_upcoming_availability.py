"""
Seed idempotent upcoming doctor_availability slots starting from today
through the next 21 days so natural-language requests like "tomorrow",
"next Monday", "next week", and "in 5 days" resolve to real database slots.

Preserves all existing historical seeded rows untouched.
"""

from datetime import date, time, timedelta
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import text
from database import SessionLocal


SLOT_TIMES = [
    (time(9, 0), time(9, 30)),
    (time(9, 30), time(10, 0)),
    (time(10, 0), time(10, 30)),
    (time(10, 30), time(11, 0)),
    (time(11, 0), time(11, 30)),
    (time(11, 30), time(12, 0)),
    (time(14, 0), time(14, 30)),
    (time(14, 30), time(15, 0)),
]


def seed_upcoming_slots(days_ahead: int = 21) -> dict:
    db = SessionLocal()
    inserted = 0
    checked = 0
    start_date = date.today()
    dates = [start_date + timedelta(days=i) for i in range(days_ahead + 1)]

    try:
        doctors = db.execute(
            text("SELECT doctor_id, full_name FROM doctors WHERE is_active = TRUE ORDER BY doctor_id")
        ).mappings().all()

        for doc in doctors:
            for slot_date in dates:
                # Skip Sundays for realism except keep Mon-Sat open
                if slot_date.weekday() == 6:
                    continue
                for start_t, end_t in SLOT_TIMES:
                    res = db.execute(
                        text(
                            """
                            INSERT INTO doctor_availability (doctor_id, slot_date, start_time, end_time, is_booked)
                            VALUES (:doctor_id, :slot_date, :start_time, :end_time, FALSE)
                            ON CONFLICT (doctor_id, slot_date, start_time) DO NOTHING
                            RETURNING availability_id
                            """
                        ),
                        {
                            "doctor_id": doc["doctor_id"],
                            "slot_date": slot_date,
                            "start_time": start_t,
                            "end_time": end_t,
                        },
                    ).first()
                    checked += 1
                    if res is not None:
                        inserted += 1

        db.commit()
        return {
            "doctors": len(doctors),
            "start_date": start_date.isoformat(),
            "end_date": dates[-1].isoformat(),
            "checked": checked,
            "inserted": inserted,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    summary = seed_upcoming_slots(21)
    print("Upcoming availability seeding complete:", summary)
