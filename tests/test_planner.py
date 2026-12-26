import json
from unittest.mock import patch

from agents.orchestrator_agent import handle_request
from agents.planner_agent import build_dynamic_plan


def test_planner_passes_temperature_zero_and_json_mode():
    valid_payload = json.dumps({
        "agents": [
            {"agent": "History Agent", "purpose": "Retrieve history"},
            {"agent": "Safety Agent", "purpose": "Review medications"},
            {"agent": "Care Coordination Agent", "purpose": "Coordinate care"},
        ]
    })

    with patch("agents.planner_agent.generate", return_value={"status": "ok", "text": valid_payload}) as mock_gen:
        result = build_dynamic_plan(intent="care_coordination", params={"subject_id": 10000032})

    assert mock_gen.called
    _, kwargs = mock_gen.call_args
    assert kwargs.get("temperature") == 0
    assert kwargs.get("json_mode") is True
    assert result["status"] == "ok"
    assert result["source"] == "llm"
    assert [a["agent"] for a in result["agents"]] == [
        "History Agent",
        "Safety Agent",
        "Care Coordination Agent",
    ]


def test_planner_invalid_json_triggers_deterministic_fallback():
    with patch("agents.planner_agent.generate", return_value={"status": "ok", "text": "not valid json {{{"}):
        result = build_dynamic_plan(intent="book_appointment", params={"subject_id": 10000032})

    assert result["status"] == "fallback"
    assert result["source"] == "deterministic"
    assert "invalid JSON" in result["reason"]
    assert result["agents"] == []


def test_planner_rejects_unknown_agent_and_falls_back():
    bad_agent = json.dumps({"agents": [{"agent": "Rogue Agent", "purpose": "Do something"}]})
    with patch("agents.planner_agent.generate", return_value={"status": "ok", "text": bad_agent}):
        result = build_dynamic_plan(intent="book_appointment", params={"subject_id": 10000032})

    assert result["status"] == "fallback"
    assert result["source"] == "deterministic"
    assert result["agents"] == []


def test_orchestrator_falls_back_when_planner_returns_invalid_json(db, two_patient_ids):
    patient_a, _ = two_patient_ids
    with patch("agents.planner_agent.generate", return_value={"status": "ok", "text": "broken-json"}):
        result = handle_request(db, intent="care_coordination", subject_id=patient_a)

    assert result["status"] == "routed"
    assert result["planning_source"] == "deterministic_fallback"
    assert result["planning_reason"] == "Planner returned invalid JSON."
    assert result["result"]["status"] == "coordinated"
    assert [a["agent"] for a in result["execution_context"]["executed_agents"]] == [
        "History Agent",
        "Safety Agent",
        "Care Coordination Agent",
    ]
