from agents.execution_context import ExecutionContext


def test_execution_context_tracks_plan_execution_and_final_status():
    context = ExecutionContext(
        intent="care_coordination",
        subject_id=10003400,
    )

    context.plan_agent(
        "History Agent",
        "retrieve patient history",
    )

    context.plan_agent(
        "Safety Agent",
        "review medication safety",
    )

    context.record_agent(
        "History Agent",
        status="completed",
        purpose="retrieve patient history",
        summary="History retrieved",
    )

    context.record_agent(
        "Safety Agent",
        status="completed",
        purpose="review medication safety",
        summary="Safety review completed",
    )

    context.add_finding(
        source_agent="History Agent",
        finding_type="history_retrieved",
        details={"status": "completed"},
    )

    context.add_finding(
        source_agent="Safety Agent",
        finding_type="safety_review",
        details={"status": "reviewed"},
    )

    context.set_final_status("completed")

    result = context.to_dict()

    assert result["request_id"]
    assert result["intent"] == "care_coordination"
    assert result["subject_id"] == 10003400

    assert len(result["planned_agents"]) == 2
    assert len(result["executed_agents"]) == 2
    assert len(result["findings"]) == 2

    assert result["planned_agents"][0]["agent"] == "History Agent"
    assert result["planned_agents"][1]["agent"] == "Safety Agent"

    assert result["executed_agents"][0]["agent"] == "History Agent"
    assert result["executed_agents"][1]["agent"] == "Safety Agent"

    assert result["findings"][0]["source_agent"] == "History Agent"
    assert result["findings"][1]["source_agent"] == "Safety Agent"

    assert result["requires_human_review"] is False
    assert result["final_status"] == "completed"
from agents.execution_context import ExecutionContext


def test_execution_context_preserves_agent_plan_order():
    context = ExecutionContext(
        intent="book_appointment",
        subject_id=10003400,
    )

    context.plan_agent(
        "Booking Agent",
        "Find a suitable appointment",
    )

    context.plan_agent(
        "Resource Conflict Agent",
        "Verify resource availability",
    )

    result = context.to_dict()

    assert len(result["planned_agents"]) == 2

    assert result["planned_agents"][0]["agent"] == "Booking Agent"
    assert result["planned_agents"][1]["agent"] == "Resource Conflict Agent"

    assert result["planned_agents"][0]["purpose"] == (
        "Find a suitable appointment"
    )

    assert result["planned_agents"][1]["purpose"] == (
        "Verify resource availability"
    )
def test_execution_context_supports_ordered_multi_agent_plan():
    context = ExecutionContext(
        intent="book_appointment",
        subject_id=10003400,
    )

    context.plan_agent(
        "Booking Agent",
        "Create appointment proposal",
    )

    context.plan_agent(
        "Resource Conflict Agent",
        "Verify resource availability",
    )

    result = context.to_dict()

    assert len(result["planned_agents"]) == 2

    assert result["planned_agents"][0]["agent"] == "Booking Agent"
    assert result["planned_agents"][1]["agent"] == "Resource Conflict Agent"

    assert result["planned_agents"][0]["purpose"] == (
        "Create appointment proposal"
    )

    assert result["planned_agents"][1]["purpose"] == (
        "Verify resource availability"
    )
