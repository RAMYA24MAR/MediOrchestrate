import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from sqlalchemy import text

from database import SessionLocal
from agents.intent_parser_agent import parse_request_to_intent
from agents.orchestrator_agent import handle_request
from agents.approval_agent import approve_appointment


CREATED_BY_TAG = "phase14_cli_e2e"
REVIEWER_TAG = "phase14_cli_e2e_reviewer"

results = {}
created_appointment_id = None


def report(name, passed, detail=""):
    results[name] = passed
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {name}")
    if detail:
        print(f"        {detail}")


def count_rows(db, table, where_sql=None, params=None):
    query = f"SELECT COUNT(*) FROM {table}"
    if where_sql:
        query += f" WHERE {where_sql}"
    return db.execute(text(query), params or {}).scalar()


def test_1_booking(db):
    global created_appointment_id

    print("\n=== TEST 1: Natural-language booking request ===")
    text_input = "Book a Cardiology appointment for patient 10003400"

    parsed = parse_request_to_intent(text_input)
    print("Parsed:", parsed)

    if parsed.get("status") != "parsed":
        report("1a_parser_returns_parsed", False, f"Got status={parsed.get('status')}")
        return
    report("1a_parser_returns_parsed", True)

    report("1b_intent_is_book_appointment", parsed.get("intent") == "book_appointment",
           f"intent={parsed.get('intent')}")

    report("1c_subject_id_correct", parsed.get("params", {}).get("subject_id") == 10003400,
           f"subject_id={parsed.get('params', {}).get('subject_id')}")

    params = dict(parsed["params"])
    params["created_by"] = CREATED_BY_TAG

    routed = handle_request(db, intent=parsed["intent"], **params)
    print("Routed result status:", routed.get("status"), "| agent_used:", routed.get("agent_used"))

    report("1d_orchestrator_routes_to_booking_agent",
           routed.get("status") == "routed" and routed.get("agent_used") == "Booking Agent",
           f"status={routed.get('status')}, agent_used={routed.get('agent_used')}")

    inner = routed.get("result", {})
    report("1e_appointment_created", inner.get("status") == "proposed",
           f"inner status={inner.get('status')}")

    appointment = inner.get("appointment", {})
    report("1f_status_is_proposed", appointment.get("status_code") == "proposed",
           f"status_code={appointment.get('status_code')}")

    report("1g_result_contains_appointment_id", "appointment_id" in appointment,
           f"appointment_id={appointment.get('appointment_id')}")

    created_appointment_id = appointment.get("appointment_id")


def test_2_knowledge_query(db):
    print("\n=== TEST 2: Natural-language knowledge query ===")
    text_input = "What does the Cardiology department handle?"

    # NOTE: 'question' is intentionally not in the intent parser's
    # ALLOWED_LLM_PARAMS (only structured entities like subject_id,
    # department_name, etc. are grounded from free text). We supply
    # the question via known_context, which is the existing,
    # documented mechanism for a caller to provide a value the LLM
    # extraction path does not cover -- this does not modify
    # intent_parser_agent.py.
    parsed = parse_request_to_intent(text_input, known_context={"question": text_input})
    print("Parsed:", parsed)

    report("2a_parser_returns_knowledge_query",
           parsed.get("status") == "parsed" and parsed.get("intent") == "knowledge_query",
           f"status={parsed.get('status')}, intent={parsed.get('intent')}")

    if parsed.get("status") != "parsed":
        report("2b_knowledge_agent_answers", False, "Skipped: parsing did not succeed.")
        return

    routed = handle_request(db, intent=parsed["intent"], **parsed["params"])
    print("Routed result status:", routed.get("status"), "| agent_used:", routed.get("agent_used"))

    inner = routed.get("result", {})
    inner_status = inner.get("status")

    if inner_status == "answered":
        report("2b_knowledge_agent_answers", True, f"answer={inner.get('answer')[:120]!r}")
        report("2c_sources_included", bool(inner.get("sources")),
               f"sources={inner.get('sources')}")
    elif inner_status == "no_relevant_context":
        # Explicitly acceptable per the task: verify this is handled
        # correctly rather than crashing or fabricating an answer.
        report("2b_knowledge_agent_answers", True,
               "Retrieval found no relevant context; handled safely (no_relevant_context).")
        report("2c_sources_included", True, "N/A - no_relevant_context path")
    else:
        report("2b_knowledge_agent_answers", False, f"Unexpected inner status: {inner_status}")
        report("2c_sources_included", False, "N/A - unexpected status")


def test_3_human_approval(db):
    print("\n=== TEST 3: Human approval path (direct, bypassing parser/Orchestrator) ===")

    if created_appointment_id is None:
        report("3a_approval_succeeds", False, "Skipped: no appointment_id from Test 1.")
        report("3b_audit_record_created", False, "Skipped: no appointment_id from Test 1.")
        return

    before_audit_count = count_rows(
        db, "approval_requests",
        "appointment_id = :aid", {"aid": created_appointment_id}
    )

    result = approve_appointment(
        db,
        subject_id=10003400,
        appointment_id=created_appointment_id,
        approved_by=REVIEWER_TAG,
    )
    print("Approval result status:", result.get("status"))

    report("3a_approval_succeeds", result.get("status") == "approved",
           f"status={result.get('status')}, detail={result}")

    after_audit_count = count_rows(
        db, "approval_requests",
        "appointment_id = :aid", {"aid": created_appointment_id}
    )

    report("3b_audit_record_created", after_audit_count > before_audit_count,
           f"approval_requests rows for this appointment: {before_audit_count} -> {after_audit_count}")


def test_4_clarification_case(db):
    print("\n=== TEST 4: Invalid/clarification case ===")
    text_input = "Book an appointment"

    appointments_before = count_rows(db, "appointments")

    parsed = parse_request_to_intent(text_input)
    print("Parsed:", parsed)

    report("4a_parser_returns_needs_clarification", parsed.get("status") == "needs_clarification",
           f"status={parsed.get('status')}")

    appointments_after = count_rows(db, "appointments")

    report("4b_no_appointment_created", appointments_before == appointments_after,
           f"appointments count: {appointments_before} -> {appointments_after}")


def main():
    db = SessionLocal()

    try:
        test_1_booking(db)
        test_2_knowledge_query(db)
        test_3_human_approval(db)
        test_4_clarification_case(db)
    finally:
        db.close()

    print("\n" + "=" * 50)
    print("SUMMARY")
    print("=" * 50)
    for name, passed in results.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")

    total = len(results)
    passed_count = sum(1 for v in results.values() if v)
    print(f"\n{passed_count}/{total} checks passed.")

    print("\n--- Database records this run created/changed ---")
    if created_appointment_id is not None:
        print(f"appointments: created appointment_id={created_appointment_id} "
              f"(created_by='{CREATED_BY_TAG}'), then transitioned to 'approved' in Test 3.")
        print(f"approval_requests: one new audit row for appointment_id={created_appointment_id} "
              f"(reviewed_by='{REVIEWER_TAG}').")
    else:
        print("No appointment was created (Test 1 did not succeed).")

    if any(not v for v in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()