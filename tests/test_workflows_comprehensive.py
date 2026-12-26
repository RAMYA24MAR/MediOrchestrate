from datetime import date, time as dtime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import text

from main import app
from database import SessionLocal
from agents.booking_agent import request_appointment
from agents.history_agent import get_patient_history
from agents.intent_parser_agent import _resolve_temporal, parse_request_to_intent
from agents.knowledge_agent import answer_knowledge_question
from agents.rebooking_agent import rebook_appointment
from agents.resource_conflict_agent import check_resource_availability
from agents.safety_agent import review_medication_safety
from tools.patient_tools import find_registered_patient, register_patient
from tools.appointment_tools import find_available_doctors
from conftest import (
    _create_test_availability_slot,
    cleanup_appointment_artifacts,
    login_token,
    revoke_token_safe,
)


client = TestClient(app)


# ============================================================
# PATIENT REGISTRATION & RETURNING-PATIENT LIFECYCLE
# ============================================================

def test_patient_registration_audit_duplicate_and_returning(db):
    seq_before = db.execute(text("SELECT last_value FROM mediorchestrate_patient_id_seq")).scalar()
    test_phone = "998877665544"
    created_id = None

    try:
        first = register_patient(
            db,
            full_name="Pytest Temp Patient",
            date_of_birth=date(1992, 4, 15),
            phone=test_phone,
            gender="Other",
            registered_by="pytest_reg_actor",
        )
        assert first["created"] is True
        created_id = first["patient"]["subject_id"]
        assert created_id >= 100000000
        assert first["patient"]["audit_logged"] is True

        # Verify persistence from a separate DB session
        db2 = SessionLocal()
        try:
            persisted = find_registered_patient(db2, full_name="Pytest Temp Patient", phone=test_phone)
            assert persisted is not None and persisted["subject_id"] == created_id

            audit_row = db2.execute(
                text("SELECT actor, tool_invoked, approval_status, result FROM audit_logs WHERE audit_id = :aid"),
                {"aid": first["patient"]["audit_id"]},
            ).mappings().first()
            assert audit_row is not None
            assert audit_row["actor"] == "pytest_reg_actor"
            assert audit_row["tool_invoked"] == "register_patient"
            assert audit_row["approval_status"] == "registered"
            assert audit_row["result"] == "success"
        finally:
            db2.close()

        # Duplicate registration must reuse existing ID
        dup = register_patient(
            db,
            full_name="Pytest Temp Patient",
            date_of_birth=date(1992, 4, 15),
            phone=test_phone,
            gender="Other",
            registered_by="pytest_reg_actor",
        )
        assert dup["created"] is False
        assert dup["patient"]["subject_id"] == created_id
    finally:
        if created_id is not None:
            db.execute(text("DELETE FROM audit_logs WHERE subject_id = :pid"), {"pid": created_id})
            db.execute(text("DELETE FROM patient_registry WHERE subject_id = :pid"), {"pid": created_id})
        db.execute(text("SELECT setval('mediorchestrate_patient_id_seq', :v, true)"), {"v": seq_before})
        db.commit()


# ============================================================
# CLINICAL HISTORY & PRESCRIPTION SAFETY
# ============================================================

def test_clinical_history_existing_and_unknown(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    hist = get_patient_history(db, patient_a)
    assert hist is not None
    assert hist["patient"]["subject_id"] == patient_a
    assert "summary_stats" in hist
    assert "data_availability" in hist
    assert get_patient_history(db, 999999999) is None


def test_prescription_safety_returns_evidence_and_missing_info(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    res = review_medication_safety(db, patient_a)
    assert res["status"] == "reviewed"
    assert "checks_performed" in res
    assert "missing_information" in res
    assert len(res["missing_information"]) > 0
    assert "disclaimer" in res

    unknown = review_medication_safety(db, 999999999)
    assert unknown["status"] == "error"
    assert unknown["error_type"] == "patient_not_found"


# ============================================================
# BOOKING VALIDATION & ALTERNATIVE-SLOT SELECTION
# ============================================================

def test_booking_rejects_past_invalid_date_and_unknown_department(db, two_patient_ids):
    patient_a, _ = two_patient_ids

    past = request_appointment(
        db,
        subject_id=patient_a,
        department_name="Cardiology",
        preferred_date=(date.today() - timedelta(days=2)).isoformat(),
    )
    assert past["status"] == "error" and past["error_type"] == "past_date"

    invalid = request_appointment(
        db,
        subject_id=patient_a,
        department_name="Cardiology",
        preferred_date="2026-13-45",
    )
    assert invalid["status"] == "error" and invalid["error_type"] == "invalid_date"

    unknown_dept = request_appointment(
        db,
        subject_id=patient_a,
        department_name="NonExistentDepartment",
    )
    assert unknown_dept["status"] == "error" and unknown_dept["error_type"] == "department_not_found"


def test_booking_explicit_slot_and_case_insensitive_department(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    doctors = find_available_doctors(db, department_name="cardiology")
    assert doctors
    slot_id = _create_test_availability_slot(db, doctors[0]["doctor_id"])
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    appt_id = None

    try:
        res = request_appointment(
            db,
            subject_id=patient_a,
            department_name="cardiology",
            preferred_date="2099-01-01",
            availability_id=slot_id,
            reason="pytest_explicit_slot",
            created_by="pytest_explicit",
        )
        assert res["status"] == "proposed"
        assert res["appointment"]["availability_id"] == slot_id
        assert res["appointment"]["audit_logged"] is True
        appt_id = res["appointment"]["appointment_id"]

        # Duplicate booking on the exact same slot must fail
        dup = request_appointment(
            db,
            subject_id=patient_a,
            department_name="Cardiology",
            preferred_date="2099-01-01",
            availability_id=slot_id,
            created_by="pytest_explicit",
        )
        assert dup["status"] == "error"
        assert dup["error_type"] == "slot_unavailable"
    finally:
        cleanup_appointment_artifacts(db, [appt_id], [slot_id], min_audit_id=min_audit_id)


# ============================================================
# ATOMIC REBOOKING + DUAL AUDIT LOG VERIFICATION
# ============================================================

def test_atomic_rebooking_preserves_original_and_audits_both(db, two_patient_ids):
    patient_a, patient_b = two_patient_ids
    doctors = find_available_doctors(db, department_name="Cardiology")
    assert doctors
    doc_id = doctors[0]["doctor_id"]

    # Create two isolated slots on 2099-03-01
    slot_1 = db.execute(text("""
        INSERT INTO doctor_availability (doctor_id, slot_date, start_time, end_time, is_booked)
        VALUES (:d, :dt, :st, :et, FALSE) RETURNING availability_id
    """), {"d": doc_id, "dt": date(2099, 3, 1), "st": dtime(9, 0), "et": dtime(9, 30)}).scalar()
    slot_2 = db.execute(text("""
        INSERT INTO doctor_availability (doctor_id, slot_date, start_time, end_time, is_booked)
        VALUES (:d, :dt, :st, :et, FALSE) RETURNING availability_id
    """), {"d": doc_id, "dt": date(2099, 3, 1), "st": dtime(10, 0), "et": dtime(10, 30)}).scalar()
    db.commit()

    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    old_id = None
    new_id = None

    try:
        orig = request_appointment(
            db,
            subject_id=patient_a,
            department_name="Cardiology",
            preferred_date="2099-03-01",
            availability_id=slot_1,
            created_by="pytest_rebook_init",
        )
        assert orig["status"] == "proposed"
        old_id = orig["appointment"]["appointment_id"]

        # Wrong patient cannot rebook
        wrong = rebook_appointment(
            db,
            subject_id=patient_b,
            appointment_id=old_id,
            preferred_date="2099-03-01",
            availability_id=slot_2,
            created_by="pytest_rebook_actor",
        )
        assert wrong["status"] == "error" and wrong["error_type"] == "wrong_patient"

        # Legitimate atomic rebook
        rb = rebook_appointment(
            db,
            subject_id=patient_a,
            appointment_id=old_id,
            preferred_date="2099-03-01",
            availability_id=slot_2,
            created_by="pytest_rebook_actor",
        )
        assert rb["status"] == "rebooked"
        assert rb["audit_logged"] is True
        new_id = rb["new_appointment"]["appointment_id"]
        assert rb["old_appointment"]["status_code"] == "rebooked"
        assert rb["new_appointment"]["status_code"] == "proposed"

        # Verify persistence from a brand-new session
        db2 = SessionLocal()
        try:
            old_row = db2.execute(
                text("SELECT status_code FROM appointments WHERE appointment_id = :id"),
                {"id": old_id},
            ).scalar()
            new_row = db2.execute(
                text("SELECT status_code FROM appointments WHERE appointment_id = :id"),
                {"id": new_id},
            ).scalar()
            assert old_row == "rebooked"
            assert new_row == "proposed"

            trans_audit = db2.execute(
                text("""
                    SELECT actor, tool_invoked, approval_status
                    FROM audit_logs
                    WHERE audit_id = :aid
                """),
                {"aid": rb["old_appointment"]["audit_id"]},
            ).mappings().first()
            assert trans_audit is not None
            assert trans_audit["actor"] == "pytest_rebook_actor"
            assert trans_audit["tool_invoked"] == "update_appointment_status_with_audit_log"
            assert trans_audit["approval_status"] == "rebooked"
        finally:
            db2.close()

        # Rebooking an already-rebooked appointment must fail
        again = rebook_appointment(
            db,
            subject_id=patient_a,
            appointment_id=old_id,
            preferred_date="2099-03-01",
            availability_id=slot_1,
            created_by="pytest_rebook_actor",
        )
        assert again["status"] == "error" and again["error_type"] == "not_rebookable"
    finally:
        cleanup_appointment_artifacts(db, [old_id, new_id], [slot_1, slot_2], min_audit_id=min_audit_id)


# ============================================================
# RESOURCE CONFLICT DETECTION
# ============================================================

def test_resource_conflict_check_optional_subject_id(db):
    res_id = db.execute(text("SELECT resource_id FROM resources ORDER BY resource_id LIMIT 1")).scalar()
    res = check_resource_availability(
        db,
        resource_id=res_id,
        appointment_date=date(2099, 5, 1),
        start_time=dtime(10, 0),
        end_time=dtime(10, 30),
    )
    assert res["status"] == "checked"
    assert res["conflict"] is False

    missing = check_resource_availability(
        db,
        resource_id=999999,
        appointment_date=date(2099, 5, 1),
        start_time=dtime(10, 0),
        end_time=dtime(10, 30),
    )
    assert missing["status"] == "error" and missing["error_type"] == "resource_not_found"


# ============================================================
# TEMPORAL RESOLUTION & LLM FAILURE HANDLING
# ============================================================

def test_temporal_resolver_extended_expressions():
    eom = _resolve_temporal(
        {"kind": "end_of_month", "expression": "end of this month", "month_offset": 0},
        "Book for the end of this month",
    )
    assert eom is not None and len(eom) == 10

    nth = _resolve_temporal(
        {"kind": "nth_weekday_of_month", "expression": "first Monday of next month", "month_offset": 1, "weekday": "monday", "n": 1},
        "Schedule for the first Monday of next month",
    )
    assert nth is not None and date.fromisoformat(nth).weekday() == 0

    # Hallucinated temporal expression not present in user text must be rejected
    assert _resolve_temporal(
        {"kind": "relative_days", "expression": "tomorrow", "relative_days": 1},
        "Book an appointment whenever",
    ) is None


def test_intent_parser_handles_llm_unavailable_safely():
    with patch("agents.intent_parser_agent.generate", return_value={"status": "unavailable", "message": "Ollama down"}):
        res = parse_request_to_intent("Book a Cardiology appointment")
        assert res["status"] == "llm_unavailable"


# ============================================================
# RAG KNOWLEDGE RETRIEVAL (REAL OLLAMA nomic-embed-text)
# ============================================================

def test_rag_knowledge_grounded_and_low_relevance():
    ans = answer_knowledge_question("What documents are required for an MRI scan?")
    assert ans["status"] == "answered"
    assert ans.get("sources")
    assert any("procedure_requirements" in s["source"] for s in ans["sources"])

    unrelated = answer_knowledge_question("What is the boiling point of liquid helium in Kelvin?")
    assert unrelated["status"] in ("no_relevant_context", "answered")
    if unrelated["status"] == "answered":
        assert "insufficient information" in unrelated["answer"].lower()


# ============================================================
# DASHBOARD KPI & HISTORICAL SEPARATION CONSISTENCY
# ============================================================

def test_dashboard_and_approvals_kpi_consistency():
    tok = login_token(client, "admin", "ADMIN_PASSWORD")
    headers = {"Authorization": f"Bearer {tok}"}
    try:
        dash = client.get("/dashboard/summary", headers=headers)
        assert dash.status_code == 200
        counts = dash.json()["counts"]
        by_status = dash.json()["appointments_by_status"]
        assert counts["total_appointments"] == sum(by_status.values())
        assert counts["pending_proposals"] == by_status.get("proposed", 0) + by_status.get("waiting_for_approval", 0)
        assert counts["rebooked_appointments"] == by_status.get("rebooked", 0)

        appr = client.get("/approvals?status=all&limit=500", headers=headers)
        assert appr.status_code == 200
        assert appr.json()["pending_count"] == counts["pending_proposals"]
    finally:
        revoke_token_safe(client, tok)
