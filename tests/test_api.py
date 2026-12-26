from sqlalchemy import text
from fastapi.testclient import TestClient

from main import app
from database import SessionLocal
from tools.appointment_tools import find_available_doctors

from conftest import (
    _create_test_availability_slot,
    cleanup_appointment_artifacts,
    login_token,
    revoke_token_safe,
)


client = TestClient(app)


def _get_two_patient_ids():
    session = SessionLocal()
    try:
        rows = session.execute(
            text("SELECT subject_id FROM patients ORDER BY subject_id LIMIT 2")
        ).all()
    finally:
        session.close()

    assert len(rows) >= 2
    return rows[0][0], rows[1][0]


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _book_via_requests_with_isolated_slot(department_name: str, subject_id: int, headers: dict):
    db = SessionLocal()
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0

    doctors = find_available_doctors(db, department_name=department_name)
    assert doctors, f"No doctors found for department '{department_name}'."

    injected_availability_id = _create_test_availability_slot(
        db,
        doctors[0]["doctor_id"],
    )

    response = client.post(
        "/requests",
        headers=headers,
        json={
            "text": f"Book a {department_name} appointment for patient {subject_id}"
        },
    )

    return response, db, injected_availability_id, min_audit_id


def test_post_requests_booking():
    patient_a, _ = _get_two_patient_ids()
    token = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    db = SessionLocal()
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    appt_id = None
    slot_id = None

    try:
        doctors = find_available_doctors(db, department_name="Radiology")
        assert doctors
        slot_id = _create_test_availability_slot(db, doctors[0]["doctor_id"])

        response = client.post(
            "/requests",
            headers=_auth_headers(token),
            json={"text": f"Book a Radiology appointment for patient {patient_a}"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "routed"
        assert body["agent_used"] == "Booking Agent"
        assert body["result"]["status"] == "proposed"
        appt_id = body["result"]["appointment"]["appointment_id"]
    finally:
        cleanup_appointment_artifacts(db, [appt_id], [slot_id], min_audit_id=min_audit_id)
        db.close()
        revoke_token_safe(client, token)


def test_post_requests_clarification():
    token = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    try:
        response = client.post(
            "/requests",
            headers=_auth_headers(token),
            json={"text": "Book an appointment"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "needs_patient_identification"
    finally:
        revoke_token_safe(client, token)


def test_approve_endpoint():
    patient_a, _ = _get_two_patient_ids()
    token = login_token(client, "clinician", "CLINICIAN_PASSWORD")
    headers = _auth_headers(token)

    booking_response, db, injected_availability_id, min_audit_id = (
        _book_via_requests_with_isolated_slot("General Medicine", patient_a, headers)
    )
    appointment_id = None

    try:
        assert booking_response.status_code == 200
        result = booking_response.json()["result"]
        appointment_id = result["appointment"]["appointment_id"]

        response = client.post(
            f"/appointments/{appointment_id}/approve",
            headers=headers,
            json={
                "subject_id": patient_a,
                "approved_by": "spoofed_client_value",
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "approved"
        assert body["appointment"]["audit_logged"] is True

        # Verify server attributed decision to authenticated session user
        reviewer = db.execute(
            text("SELECT reviewed_by FROM approval_requests WHERE appointment_id = :aid"),
            {"aid": appointment_id},
        ).scalar()
        assert reviewer == "clinician"
    finally:
        cleanup_appointment_artifacts(db, [appointment_id], [injected_availability_id], min_audit_id=min_audit_id)
        db.close()
        revoke_token_safe(client, token)


def test_reject_endpoint():
    patient_a, _ = _get_two_patient_ids()
    token = login_token(client, "coordinator", "COORDINATOR_PASSWORD")
    headers = _auth_headers(token)

    booking_response, db, injected_availability_id, min_audit_id = (
        _book_via_requests_with_isolated_slot("Neurology", patient_a, headers)
    )
    appointment_id = None

    try:
        assert booking_response.status_code == 200
        result = booking_response.json()["result"]
        appointment_id = result["appointment"]["appointment_id"]

        response = client.post(
            f"/appointments/{appointment_id}/reject",
            headers=headers,
            json={
                "subject_id": patient_a,
                "rejected_by": "spoofed_client_value",
            },
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "rejected"
        assert body["appointment"]["audit_logged"] is True

        reviewer = db.execute(
            text("SELECT reviewed_by FROM approval_requests WHERE appointment_id = :aid"),
            {"aid": appointment_id},
        ).scalar()
        assert reviewer == "coordinator"
    finally:
        cleanup_appointment_artifacts(db, [appointment_id], [injected_availability_id], min_audit_id=min_audit_id)
        db.close()
        revoke_token_safe(client, token)
