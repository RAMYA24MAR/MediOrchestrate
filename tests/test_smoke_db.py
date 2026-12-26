from sqlalchemy import text

from tools.appointment_tools import (
    validate_patient_exists,
    find_available_doctors,
)


def test_database_connection(db):
    result = db.execute(text("SELECT 1")).scalar()
    assert result == 1


def test_core_tools_reachable(db, two_patient_ids):
    patient_a, _ = two_patient_ids

    assert validate_patient_exists(db, patient_a) is True
    assert validate_patient_exists(db, 999999999) is False

    doctors = find_available_doctors(
        db,
        department_name="Cardiology"
    )

    assert isinstance(doctors, list)
    assert len(doctors) > 0