from sqlalchemy import text

from agents.orchestrator_agent import handle_request
from conftest import cleanup_appointment_artifacts


def test_booking_routes_to_booking_agent(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    appt_id = None

    try:
        result = handle_request(
            db,
            intent="book_appointment",
            subject_id=patient_a,
        )

        assert result["status"] == "routed"
        assert result["intent"] == "book_appointment"
        assert result["agent_used"] == "Booking Agent"

        assert result["result"]["status"] == "proposed"
        appt_id = result["result"]["appointment"]["appointment_id"]

        context = result["execution_context"]

        assert context["intent"] == "book_appointment"
        assert context["subject_id"] == patient_a

        assert len(context["planned_agents"]) == 2
        assert context["planned_agents"][0]["agent"] == "Booking Agent"
        assert context["planned_agents"][1]["agent"] == "Resource Conflict Agent"
    finally:
        cleanup_appointment_artifacts(db, [appt_id], min_audit_id=min_audit_id)


def test_unsupported_intent_not_routed(db, two_patient_ids):
    patient_a, _ = two_patient_ids

    result = handle_request(
        db,
        intent="unknown_intent",
        subject_id=patient_a,
    )

    assert result["status"] == "error"
    assert result["error_type"] == "unsupported_intent"


def test_care_coordination_runs_multi_agent_workflow(
    db,
    two_patient_ids,
):
    patient_a, _ = two_patient_ids

    result = handle_request(
        db,
        intent="care_coordination",
        subject_id=patient_a,
    )

    assert result["status"] == "routed"
    assert result["intent"] == "care_coordination"
    assert result["agent_used"] == "Care Coordination Agent"

    context = result["execution_context"]

    assert context["request_id"]
    assert context["subject_id"] == patient_a

    assert len(context["planned_agents"]) == 3
    assert context["planned_agents"][0]["agent"] == "History Agent"
    assert context["planned_agents"][1]["agent"] == "Safety Agent"
    assert context["planned_agents"][2]["agent"] == "Care Coordination Agent"

    assert len(context["executed_agents"]) == 3
    assert context["executed_agents"][0]["agent"] == "History Agent"
    assert context["executed_agents"][1]["agent"] == "Safety Agent"
    assert context["executed_agents"][2]["agent"] == "Care Coordination Agent"

    assert "History Agent" in context["agent_outputs"]
    assert "Safety Agent" in context["agent_outputs"]
    assert "Care Coordination Agent" in context["agent_outputs"]
    assert context["final_status"] == "coordinated"


def test_booking_error_is_recorded_in_execution_context(db):
    result = handle_request(
        db,
        intent="book_appointment",
        subject_id=999999999,
    )

    assert result["status"] == "routed"
    assert result["agent_used"] == "Booking Agent"

    assert result["result"]["status"] == "error"
    assert result["result"]["error_type"] == "patient_not_found"

    context = result["execution_context"]

    assert context["final_status"] == "error"
    assert len(context["executed_agents"]) == 1
    assert context["executed_agents"][0]["agent"] == "Booking Agent"
    assert context["executed_agents"][0]["status"] == "error"
    assert len(context["findings"]) == 1
    assert context["findings"][0]["finding_type"] == "error"
    assert "Booking Agent" in context["agent_outputs"]


def test_booking_with_resource_id_runs_resource_conflict_check(
    db,
    two_patient_ids,
):
    patient_a, _ = two_patient_ids

    resource_row = db.execute(
        text(
            "SELECT resource_id FROM resources "
            "WHERE resource_name = 'Cath Lab 1'"
        )
    ).first()

    assert resource_row is not None, (
        "Expected seeded resource 'Cath Lab 1' to exist."
    )

    resource_id = resource_row[0]
    min_audit_id = db.execute(text("SELECT COALESCE(MAX(audit_id), 0) FROM audit_logs")).scalar() or 0
    appt_id = None

    try:
        result = handle_request(
            db,
            intent="book_appointment",
            subject_id=patient_a,
            department_name="Cardiology",
            resource_id=resource_id,
            reason="pytest_test resource-linked booking",
            created_by="pytest_test",
        )

        assert result["status"] == "routed"
        assert result["agent_used"] == "Booking Agent"

        context = result["execution_context"]
        booking_out = context["agent_outputs"].get("Booking Agent") or {}
        if booking_out.get("appointment"):
            appt_id = booking_out["appointment"]["appointment_id"]

        assert len(context["executed_agents"]) == 2
        assert context["executed_agents"][0]["agent"] == "Booking Agent"
        assert context["executed_agents"][1]["agent"] == "Resource Conflict Agent"
        assert "Resource Conflict Agent" in context["agent_outputs"]

        resource_check = context["agent_outputs"]["Resource Conflict Agent"]
        assert resource_check["status"] == "checked"
        assert resource_check["resource"]["resource_id"] == resource_id
        assert result["result"]["status"] == "checked"
    finally:
        cleanup_appointment_artifacts(db, [appt_id], min_audit_id=min_audit_id)
