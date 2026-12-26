from sqlalchemy import text

from agents.booking_agent import request_appointment
from agents.approval_agent import approve_appointment, reject_appointment
from conftest import cleanup_appointment_artifacts


def test_valid_booking_creates_proposed_appointment(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    appt_id = None

    try:
        result = request_appointment(
            db,
            subject_id=patient_a,
            department_name="Orthopedics",
            reason="pytest_test valid booking",
            created_by="pytest_test",
        )

        assert result["status"] == "proposed"
        assert result["appointment"]["status_code"] == "proposed"
        assert "appointment_id" in result["appointment"]
        appt_id = result["appointment"]["appointment_id"]
    finally:
        cleanup_appointment_artifacts(db, [appt_id], min_audit_id=min_audit_id)


def test_approval_proposed_to_approved(
    db, two_patient_ids, fresh_proposed_appointment
):
    patient_a, _ = two_patient_ids
    appointment_id = fresh_proposed_appointment["appointment_id"]

    result = approve_appointment(
        db,
        subject_id=patient_a,
        appointment_id=appointment_id,
        approved_by="pytest_test_reviewer",
    )

    assert result["status"] == "approved"
    assert result["appointment"]["status_code"] == "approved"


def test_approval_wrong_patient_rejected(
    db, two_patient_ids, fresh_proposed_appointment
):
    _, patient_b = two_patient_ids
    appointment_id = fresh_proposed_appointment["appointment_id"]

    result = approve_appointment(
        db,
        subject_id=patient_b,
        appointment_id=appointment_id,
        approved_by="pytest_test_reviewer",
    )

    assert result["status"] == "error"
    assert result["error_type"] == "wrong_patient"


def test_approval_already_approved_cannot_reapprove(
    db, two_patient_ids, fresh_proposed_appointment
):
    patient_a, _ = two_patient_ids
    appointment_id = fresh_proposed_appointment["appointment_id"]

    first = approve_appointment(
        db,
        subject_id=patient_a,
        appointment_id=appointment_id,
        approved_by="pytest_test_reviewer",
    )

    assert first["status"] == "approved"

    second = approve_appointment(
        db,
        subject_id=patient_a,
        appointment_id=appointment_id,
        approved_by="pytest_test_reviewer",
    )

    assert second["status"] == "error"
    assert second["error_type"] == "not_approvable"


def test_rejection_proposed_to_rejected(
    db, two_patient_ids, fresh_proposed_appointment
):
    patient_a, _ = two_patient_ids
    appointment_id = fresh_proposed_appointment["appointment_id"]

    result = reject_appointment(
        db,
        subject_id=patient_a,
        appointment_id=appointment_id,
        rejected_by="pytest_test_reviewer",
    )

    assert result["status"] == "rejected"
    assert result["appointment"]["status_code"] == "rejected"


def test_rejection_wrong_patient_rejected(
    db, two_patient_ids, fresh_proposed_appointment
):
    _, patient_b = two_patient_ids
    appointment_id = fresh_proposed_appointment["appointment_id"]

    result = reject_appointment(
        db,
        subject_id=patient_b,
        appointment_id=appointment_id,
        rejected_by="pytest_test_reviewer",
    )

    assert result["status"] == "error"
    assert result["error_type"] == "wrong_patient"