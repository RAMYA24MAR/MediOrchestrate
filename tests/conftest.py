import os
import random
from datetime import date, time
from pathlib import Path

import pytest
from dotenv import load_dotenv
from sqlalchemy import text

# ==========================================================================
# FAIL-CLOSED ISOLATED TEST DATABASE GUARD
# ==========================================================================
# Allow ONLY the exact database name "mediorchestrate_test".
# Must execute BEFORE importing database or main so SQLAlchemy binds
# exclusively to mediorchestrate_test with zero fallback to mediorchestrate.

ALLOWED_TEST_DB_NAME = "mediorchestrate_test"

requested_test_db = os.getenv("TEST_DB_NAME")
if requested_test_db is not None and requested_test_db != ALLOWED_TEST_DB_NAME:
    raise RuntimeError(
        f"ABORT: TEST_DB_NAME must be exactly '{ALLOWED_TEST_DB_NAME}', "
        f"got '{requested_test_db}'."
    )

os.environ["DB_NAME"] = ALLOWED_TEST_DB_NAME

# Load project-root .env for credentials/Ollama config WITHOUT overwriting DB_NAME.
load_dotenv(
    dotenv_path=Path(__file__).resolve().parents[1] / ".env",
    override=False,
)

if os.getenv("DB_NAME") != ALLOWED_TEST_DB_NAME:
    raise RuntimeError(
        f"ABORT: DB_NAME changed after loading .env; expected '{ALLOWED_TEST_DB_NAME}'."
    )

import database  # noqa: E402
from database import SessionLocal  # noqa: E402
from tools.appointment_tools import (  # noqa: E402
    find_available_doctors,
    check_appointment_conflict,
    create_appointment,
)


def _assert_test_database_connected() -> str:
    if database.DB_NAME != ALLOWED_TEST_DB_NAME:
        raise RuntimeError(
            f"ABORT: database.DB_NAME is '{database.DB_NAME}', "
            f"expected '{ALLOWED_TEST_DB_NAME}'."
        )
    check_session = SessionLocal()
    try:
        current_db = check_session.execute(text("SELECT current_database()")).scalar()
    finally:
        check_session.close()
    if current_db != ALLOWED_TEST_DB_NAME:
        raise RuntimeError(
            f"ABORT: Connected database is '{current_db}', "
            f"expected '{ALLOWED_TEST_DB_NAME}'."
        )
    return current_db


# Fail closed immediately at import time before any test module loads.
_assert_test_database_connected()


@pytest.fixture(scope="session", autouse=True)
def _verify_isolated_test_database():
    """Verify before any test runs that PostgreSQL is strictly mediorchestrate_test."""
    try:
        _assert_test_database_connected()
    except Exception as exc:
        pytest.exit(str(exc), returncode=1)


# Fixed date reserved exclusively for automated tests. Deliberately
# outside seed_operational_data.py's DEMO_DATES range (2026-09-01 to
# 2026-09-07), so test-created availability rows can never collide
# with, consume, or be confused with the real seeded scheduling pool.
TEST_RESERVED_DATE = date(2099, 1, 1)


def _create_test_availability_slot(db, doctor_id: int) -> int:
    """
    Create a dedicated, test-only doctor_availability row for the
    given doctor, on TEST_RESERVED_DATE, at a randomly chosen time.

    A brand-new row is created on every call rather than reusing one,
    so this never depends on -- or can be exhausted by -- the shared
    seeded slot pool, and never collides with a row left behind by a
    previous (e.g. crashed) test run. On the rare chance of a
    (doctor_id, slot_date, start_time) collision with such a leftover
    row, a fresh random time is retried.

    Uses only the existing doctor_availability schema/columns --
    no new columns, no schema change.
    """

    for _ in range(10):
        hour = random.randint(0, 22)
        minute = random.choice([0, 15, 30, 45])

        start_time = time(hour, minute)

        end_minute = minute + 30
        if end_minute >= 60:
            end_time = time(hour + 1, end_minute - 60)
        else:
            end_time = time(hour, end_minute)

        try:
            row = db.execute(
                text("""
                    INSERT INTO doctor_availability
                        (doctor_id, slot_date, start_time, end_time)
                    VALUES
                        (:doctor_id, :slot_date, :start_time, :end_time)
                    RETURNING availability_id
                """),
                {
                    "doctor_id": doctor_id,
                    "slot_date": TEST_RESERVED_DATE,
                    "start_time": start_time,
                    "end_time": end_time,
                }
            ).mappings().first()

            db.commit()

            return row["availability_id"]

        except Exception:
            db.rollback()
            continue

    raise RuntimeError(
        "Could not create a dedicated test availability slot "
        "after 10 attempts."
    )


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def two_patient_ids():
    """
    Two real, distinct subject_ids from the existing patients table.
    Used for ownership/wrong-patient tests without assuming specific
    hardcoded IDs exist.
    """
    session = SessionLocal()
    try:
        rows = session.execute(
            text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 2")
        ).all()
    finally:
        session.close()

    assert len(rows) >= 2, (
        "Need at least two patients in the database for these tests."
    )

    return rows[0][0], rows[1][0]


@pytest.fixture
def fresh_proposed_appointment(db, two_patient_ids):
    """
    Creates one fresh 'proposed' appointment for patient_a, tagged
    pytest_test, for use by approval/rejection tests.

    Uses a dedicated, test-only General Medicine availability slot
    (see _create_test_availability_slot) rather than drawing from the
    shared seeded scheduling pool, so this fixture is repeatable
    across unlimited pytest runs and is never exhausted by, or in
    competition with, other tests' bookings.

    The freshly created slot is still verified via the same
    check_appointment_conflict() the production booking flow uses --
    conflict checking is never bypassed, only given a slot that is
    guaranteed not to already be shared with other tests.

    Teardown deletes the created appointment, any approval_requests
    row tied to it, and the dedicated availability row, so nothing
    accumulates across runs. This runs whether the consuming test
    passes or fails (standard pytest yield-fixture teardown
    semantics), and defensively rolls back first in case the test
    left the session's transaction in an aborted state.
    """
    patient_a, _ = two_patient_ids

    doctors = find_available_doctors(
        db,
        department_name="General Medicine"
    )

    assert doctors, "No General Medicine doctors found in seed data."

    doctor = doctors[0]

    availability_id = _create_test_availability_slot(
        db,
        doctor["doctor_id"],
    )

    conflict = check_appointment_conflict(db, availability_id)

    assert not conflict["conflict"], (
        "Newly created dedicated test availability slot unexpectedly "
        f"reports a conflict: {conflict['reason']}"
    )

    slot = db.execute(
        text("""
            SELECT slot_date, start_time, end_time
            FROM doctor_availability
            WHERE availability_id = :availability_id
        """),
        {"availability_id": availability_id}
    ).mappings().first()

    appointment = create_appointment(
        db,
        subject_id=patient_a,
        doctor_id=doctor["doctor_id"],
        department_id=doctor["department_id"],
        availability_id=availability_id,
        appointment_date=slot["slot_date"],
        start_time=slot["start_time"],
        end_time=slot["end_time"],
        reason="pytest_test fixture appointment",
        created_by="pytest_test",
    )

    baseline_audit_id = db.execute(
        text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")
    ).scalar() or 0
    created_proposal_audit_id = db.execute(
        text("""
            SELECT audit_id FROM audit_logs
            WHERE tool_invoked = 'create_appointment'
              AND final_action LIKE :pattern
            ORDER BY audit_id DESC LIMIT 1
        """),
        {"pattern": f'%"appointment_id": {appointment["appointment_id"]}%'},
    ).scalar()

    try:
        yield appointment

    finally:
        appointment_id = appointment["appointment_id"]

        try:
            db.rollback()
        except Exception:
            pass

        db.execute(
            text(
                "DELETE FROM audit_logs "
                "WHERE (audit_id = :prop_aid) "
                "   OR (audit_id > :base_aid AND final_action LIKE :pattern)"
            ),
            {
                "prop_aid": created_proposal_audit_id or -1,
                "base_aid": baseline_audit_id,
                "pattern": f'%"appointment_id": {appointment_id}%',
            },
        )

        db.execute(
            text(
                "DELETE FROM approval_requests "
                "WHERE appointment_id = :appointment_id"
            ),
            {"appointment_id": appointment_id}
        )

        db.execute(
            text(
                "DELETE FROM appointments "
                "WHERE appointment_id = :appointment_id"
            ),
            {"appointment_id": appointment_id}
        )

        db.execute(
            text(
                "DELETE FROM doctor_availability "
                "WHERE availability_id = :availability_id"
            ),
            {"availability_id": availability_id}
        )

        db.commit()


def cleanup_appointment_artifacts(db, appointment_ids, slot_ids=None, min_audit_id=None):
    """Delete ONLY explicitly created test appointments, approvals, audit rows, and test slots."""
    try:
        db.rollback()
    except Exception:
        pass

    appt_ids = [int(x) for x in (appointment_ids or []) if x is not None]
    for aid in appt_ids:
        db.execute(
            text("""
                DELETE FROM audit_logs
                WHERE (:min_id IS NULL OR audit_id > :min_id)
                  AND (
                      final_action LIKE :p1
                      OR action_proposed LIKE :p2
                  )
            """),
            {
                "min_id": min_audit_id,
                "p1": f'%"appointment_id": {aid}%',
                "p2": f'%appointment_id={aid}%',
            },
        )
        db.execute(
            text("DELETE FROM approval_requests WHERE appointment_id = :aid"),
            {"aid": aid},
        )
        db.execute(
            text("DELETE FROM appointments WHERE appointment_id = :aid"),
            {"aid": aid},
        )

    for sid in [int(x) for x in (slot_ids or []) if x is not None]:
        db.execute(
            text("DELETE FROM doctor_availability WHERE availability_id = :sid"),
            {"sid": sid},
        )

    db.commit()


def login_token(client, username: str, password_env: str) -> str:
    """Authenticate a test client using an env-configured password (never hardcoded)."""
    password = os.getenv(password_env)
    if not password:
        pytest.skip(f"Environment variable {password_env} not configured.")
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed for {username}: HTTP {resp.status_code}"
    return resp.json()["access_token"]


def revoke_token_safe(client, token: str):
    if token:
        try:
            client.post("/auth/logout", headers={"Authorization": f"Bearer {token}"})
        except Exception:
            pass