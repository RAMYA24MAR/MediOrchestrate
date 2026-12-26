from agents.intent_parser_agent import parse_request_to_intent


def test_valid_booking_request_parses(two_patient_ids):
    patient_a, _ = two_patient_ids
    text_input = f"Book a Cardiology appointment for patient {patient_a}"

    result = parse_request_to_intent(text_input)

    assert result["status"] == "parsed"
    assert result["intent"] == "book_appointment"
    assert result["params"].get("subject_id") == patient_a
    assert result["params"].get("department_name") == "Cardiology"


def test_missing_required_info_needs_clarification():
    result = parse_request_to_intent("Book a cardiology appointment.")

    assert result["status"] == "needs_patient_identification"
    assert "subject_id" not in result.get("params", {})


def test_unsupported_request_needs_clarification():
    result = parse_request_to_intent("Hello, I need some help.")

    assert result["status"] == "needs_clarification"


def test_resource_conflict_request_extracts_date_and_time():
    text_input = (
        "Check if resource 1 is available for patient 10003400 "
        "on 2026-09-01 from 10:00 to 10:30"
    )

    result = parse_request_to_intent(text_input)

    assert result["status"] == "parsed"
    assert result["intent"] == "check_resource_conflict"
    assert result["params"].get("subject_id") == 10003400
    assert result["params"].get("resource_id") == 1
    assert result["params"].get("appointment_date") == "2026-09-01"
    assert result["params"].get("start_time") == "10:00"
    assert result["params"].get("end_time") == "10:30"