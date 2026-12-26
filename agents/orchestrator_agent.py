from agents.booking_agent import request_appointment
from agents.rebooking_agent import rebook_appointment
from agents.resource_conflict_agent import check_resource_availability
from agents.history_agent import get_patient_history
from agents.safety_agent import review_medication_safety
from agents.coordination_agent import coordinate_patient_care
from agents.knowledge_agent import answer_knowledge_question

from agents.execution_context import ExecutionContext
from agents.planner_agent import build_dynamic_plan


# ============================================================
# Intent routes
#
# IMPORTANT:
# The Intent Parser depends on the keys:
#   required
#   optional
#
# The Orchestrator additionally uses:
#   required_params
#   allowed_params
# ============================================================

INTENT_ROUTES = {
    "book_appointment": {
        "agent_label": "Booking Agent",
        "handler": "request_appointment",

        "required": [
            "subject_id",
        ],

        "optional": [
            "department_name",
            "specialty",
            "preferred_date",
            "reason",
            "resource_id",
            "created_by",
        ],

        "required_params": [
            "subject_id",
        ],

        "allowed_params": [
            "subject_id",
            "department_name",
            "specialty",
            "preferred_date",
            "reason",
            "resource_id",
            "created_by",
            "availability_id",
            "doctor_id",
        ],
    },

    "clinical_history": {
        "agent_label": "History Agent",
        "handler": "get_patient_history",

        "required": [
            "subject_id",
        ],

        "optional": [],

        "required_params": [
            "subject_id",
        ],

        "allowed_params": [
            "subject_id",
        ],
    },

    "prescription_safety": {
        "agent_label": "Safety Agent",
        "handler": "review_medication_safety",

        "required": [
            "subject_id",
        ],

        "optional": [
            "hadm_id",
        ],

        "required_params": [
            "subject_id",
        ],

        "allowed_params": [
            "subject_id",
            "hadm_id",
        ],
    },

    "rebook_appointment": {
        "agent_label": "Rebooking Agent",
        "handler": "rebook_appointment",

        "required": [
            "subject_id",
            "appointment_id",
        ],

        "optional": [
            "department_name",
            "specialty",
            "preferred_date",
            "reason",
            "created_by",
            "availability_id",


        ],

        "required_params": [
            "subject_id",
            "appointment_id",
        ],

        "allowed_params": [
            "subject_id",
            "appointment_id",
            "department_name",
            "specialty",
            "preferred_date",
            "reason",
            "created_by",
            "availability_id",
        ],
    },

    "check_resource_conflict": {
        "agent_label": "Resource Conflict Agent",
        "handler": "check_resource_availability",

        "required": [],

        "optional": [
            "subject_id",
            "appointment_id",
            "resource_id",
            "appointment_date",
            "start_time",
            "end_time",
        ],

        "required_params": [],

        "allowed_params": [
            "subject_id",
            "appointment_id",
            "resource_id",
            "appointment_date",
            "start_time",
            "end_time",
        ],
    },

    "care_coordination": {
        "agent_label": "Care Coordination Agent",
        "handler": "coordinate_patient_care",

        "required": [
            "subject_id",
        ],

        "optional": [],

        "required_params": [
            "subject_id",
        ],

        "allowed_params": [
            "subject_id",
        ],
    },

    "knowledge_query": {
        "agent_label": "Knowledge Agent",
        "handler": "answer_knowledge_question",

        "required": [
            "question",
        ],

        "optional": [
            "top_k",
        ],

        "required_params": [
            "question",
        ],

        "allowed_params": [
            "question",
            "top_k",
        ],
    },
}


# ============================================================
# Agent handlers
# ============================================================

AGENT_HANDLERS = {
    "Booking Agent": request_appointment,
    "Rebooking Agent": rebook_appointment,
    "Resource Conflict Agent": check_resource_availability,
    "History Agent": get_patient_history,
    "Safety Agent": review_medication_safety,
    "Care Coordination Agent": coordinate_patient_care,
    "Knowledge Agent": answer_knowledge_question,
}


# ============================================================
# Deterministic workflow
# ============================================================

def _build_plan(intent: str):
    """
    Deterministic fallback workflow.

    This is the authoritative safety contract when the LLM
    planner is unavailable or proposes an invalid workflow.
    """

    if intent == "book_appointment":
        return [
            {
                "agent": "Booking Agent",
                "handler": "request_appointment",
                "purpose": "Create an appointment proposal.",
            },
            {
                "agent": "Resource Conflict Agent",
                "handler": "check_resource_availability",
                "purpose": (
                    "Check resource conflicts for the "
                    "proposed appointment."
                ),
                "condition": "appointment_created_with_resource",
            },
        ]

    if intent == "care_coordination":
        return [
            {
                "agent": "History Agent",
                "handler": "get_patient_history",
                "purpose": (
                    "Retrieve the patient's clinical history."
                ),
            },
            {
                "agent": "Safety Agent",
                "handler": "review_medication_safety",
                "purpose": (
                    "Review the patient's medication safety "
                    "information."
                ),
            },
            {
                "agent": "Care Coordination Agent",
                "handler": "coordinate_patient_care",
                "purpose": (
                    "Combine the retrieved information "
                    "for care coordination."
                ),
                "condition": "coordination_inputs_available",
            },
        ]

    route = INTENT_ROUTES.get(intent)

    if not route:
        return []

    return [
        {
            "agent": route["agent_label"],
            "handler": route["handler"],
            "purpose": (
                f"Execute the {route['agent_label']} task."
            ),
        }
    ]


# ============================================================
# Validate and normalize LLM plan
# ============================================================

def _normalize_dynamic_plan(
    intent: str,
    dynamic_plan: dict,
):
    """
    Convert an LLM proposal into a safe execution plan.

    The LLM proposes.
    The Orchestrator decides.

    The LLM is never allowed to bypass mandatory workflow
    dependencies.
    """

    if not isinstance(dynamic_plan, dict):
        return None

    if dynamic_plan.get("status") != "ok":
        return None

    proposed_agents = dynamic_plan.get("agents")

    if not isinstance(proposed_agents, list):
        return None

    proposed_names = []

    for item in proposed_agents:
        if not isinstance(item, dict):
            return None

        agent_name = item.get("agent")

        if agent_name not in AGENT_HANDLERS:
            return None

        proposed_names.append(agent_name)

    # ========================================================
    # Care Coordination
    #
    # Mandatory:
    #
    # History
    #   â†“
    # Safety
    #   â†“
    # Care Coordination
    # ========================================================

    if intent == "care_coordination":

        required_order = [
            "History Agent",
            "Safety Agent",
            "Care Coordination Agent",
        ]

        if not all(
            agent in proposed_names
            for agent in required_order
        ):
            return None

        return [
            {
                "agent": "History Agent",
                "handler": "get_patient_history",
                "purpose": (
                    "Retrieve the patient's clinical history."
                ),
            },
            {
                "agent": "Safety Agent",
                "handler": "review_medication_safety",
                "purpose": (
                    "Review the patient's medication safety "
                    "information."
                ),
            },
            {
                "agent": "Care Coordination Agent",
                "handler": "coordinate_patient_care",
                "purpose": (
                    "Combine the retrieved information "
                    "for care coordination."
                ),
                "condition": "coordination_inputs_available",
            },
        ]

    # ========================================================
    # Booking
    #
    # Booking is mandatory.
    #
    # Resource Conflict is a mandatory workflow step.
    # Its execution is conditional only when the appointment
    # actually has a resource.
    # ========================================================

    if intent == "book_appointment":

        if "Booking Agent" not in proposed_names:
            return None

        return [
            {
                "agent": "Booking Agent",
                "handler": "request_appointment",
                "purpose": "Create an appointment proposal.",
            },
            {
                "agent": "Resource Conflict Agent",
                "handler": "check_resource_availability",
                "purpose": (
                    "Check resource conflicts for the "
                    "proposed appointment."
                ),
                "condition": (
                    "appointment_created_with_resource"
                ),
            },
        ]

    # ========================================================
    # Single-agent intents
    # ========================================================

    route = INTENT_ROUTES.get(intent)

    if not route:
        return None

    expected_agent = route["agent_label"]

    if expected_agent not in proposed_names:
        return None

    return [
        {
            "agent": expected_agent,
            "handler": route["handler"],
            "purpose": (
                f"Execute the {expected_agent} task."
            ),
        }
    ]


# ============================================================
# Agent execution
# ============================================================

def _execute_agent(
    db,
    step: dict,
    params: dict,
):
    handler = AGENT_HANDLERS[step["agent"]]

    if step["agent"] == "Knowledge Agent":
        return handler(**params)

    return handler(
        db,
        **params,
    )


# ============================================================
# Main Orchestrator
# ============================================================

def handle_request(
    db,
    intent: str,
    **params,
):
    """
    Main MediOrchestrate orchestration entry point.

    Architecture:

        User Request
             â†“
        Intent Parser
             â†“
        Orchestrator
             â†“
        LLM Planner
             â†“
        Plan Validation
             â†“
        Safety Contract
             â†“
        Specialized Agents
             â†“
        ExecutionContext
             â†“
        Human Approval when required
    """

    route = INTENT_ROUTES.get(intent)

    # ========================================================
    # Unsupported intent
    # ========================================================

    if not route:
        return {
            "status": "error",
            "error_type": "unsupported_intent",
            "intent": intent,
            "message": (
                f"Unsupported intent: {intent}"
            ),
        }

    # ========================================================
    # Validate required parameters
    # ========================================================

    missing = [
        param
        for param in route["required_params"]
        if params.get(param) is None
    ]

    if missing:
        return {
            "status": "needs_clarification",
            "intent": intent,
            "missing_params": missing,
        }

    # ========================================================
    # Keep only parameters allowed for this intent
    # ========================================================

    filtered_params = {
        key: value
        for key, value in params.items()
        if key in route["allowed_params"]
    }

    # ========================================================
    # Create execution context
    # ========================================================

    context = ExecutionContext(
        intent=intent,
        subject_id=filtered_params.get(
            "subject_id"
        ),
    )

    # ========================================================
    # Ask LLM planner
    # ========================================================

    dynamic_plan = build_dynamic_plan(
        intent=intent,
        params=filtered_params,
        context={
            "available_agents": list(
                AGENT_HANDLERS.keys()
            ),
        },
    )

    # ========================================================
    # Validate / normalize LLM plan
    # ========================================================

    plan = _normalize_dynamic_plan(
        intent,
        dynamic_plan,
    )

    # ========================================================
    # Deterministic fallback
    # ========================================================

    if plan is None:

        plan = _build_plan(intent)

        planning_source = (
            "deterministic_fallback"
        )

        planning_reason = dynamic_plan.get(
            "reason",
            "LLM plan did not satisfy "
            "orchestration constraints.",
        )

    else:

        planning_source = "llm_validated"
        planning_reason = None

    # ========================================================
    # Record planned agents
    # ========================================================

    for step in plan:
        context.plan_agent(
            step["agent"],
            step["purpose"],
        )

    results = []

    # ========================================================
    # Execute plan
    # ========================================================

    for step in plan:

        condition = step.get("condition")

        # ====================================================
        # Booking -> Resource Conflict
        # ====================================================

        if (
            condition
            == "appointment_created_with_resource"
        ):

            booking_result = (
                context.get_agent_output(
                    "Booking Agent"
                )
            )

            if not booking_result:
                continue

            appointment = booking_result.get(
                "appointment"
            )

            if not appointment:
                continue

            resource_id = appointment.get(
                "resource_id"
            )

            if resource_id is None:
                continue

            conflict_params = {
                "subject_id": filtered_params[
                    "subject_id"
                ],
                "appointment_id": appointment.get(
                    "appointment_id"
                ),
            }

            result = _execute_agent(
                db,
                step,
                conflict_params,
            )

        # ====================================================
        # Care Coordination
        # ====================================================

        elif (
            condition
            == "coordination_inputs_available"
        ):

            history = (
                context.get_agent_output(
                    "History Agent"
                )
            )

            safety = (
                context.get_agent_output(
                    "Safety Agent"
                )
            )

            if history is None or safety is None:
                continue

            if (
                isinstance(history, dict)
                and history.get("status") == "error"
            ):
                result = history
                results.append(result)
                context.store_agent_output(step["agent"], result)
                context.add_finding(step["agent"], "error", result)
                context.record_agent(
                    step["agent"],
                    "error",
                    step.get("purpose"),
                    False,
                    result.get("message"),
                )
                continue

            coordination_params = {
                "subject_id": filtered_params[
                    "subject_id"
                ],
                "clinical_history": history,
                "medication_safety_review": safety,
            }

            result = _execute_agent(
                db,
                step,
                coordination_params,
            )

        # ====================================================
        # Normal single-agent execution
        # ====================================================

        else:

            result = _execute_agent(
                db,
                step,
                filtered_params,
            )

            # Normalize History Agent None (patient not found) into structured error
            if step["agent"] == "History Agent" and result is None:
                result = {
                    "status": "error",
                    "error_type": "patient_not_found",
                    "message": (
                        f"No patient found with subject_id "
                        f"{filtered_params.get('subject_id')}."
                    ),
                }

        # ====================================================
        # Store result
        # ====================================================

        results.append(result)

        context.store_agent_output(
            step["agent"],
            result,
        )

        # ====================================================
        # Record finding
        # ====================================================

        if isinstance(result, dict):

            status = result.get(
                "status",
                "completed",
            )

            details = result

            context.add_finding(
                step["agent"],
                status,
                details,
            )

        # ====================================================
        # Human review
        # ====================================================

        requires_review = (
            result.get(
                "requires_human_review",
                False,
            )
            if isinstance(result, dict)
            else False
        )

        if requires_review:
            context.requires_human_review = True

        # ====================================================
        # Record execution
        # ====================================================

        summary = None

        if isinstance(result, dict):
            summary = result.get(
                "message"
            )

            if summary is None:
                summary = result.get(
                    "summary"
                )

        context.record_agent(
            step["agent"],
            (
                result.get(
                    "status",
                    "completed",
                )
                if isinstance(result, dict)
                else "completed"
            ),
            step.get("purpose"),
            requires_review,
            summary,
        )

    # ========================================================
    # Final status
    # ========================================================

    if not results:

        final_result = None
        final_status = "no_action"

    elif len(results) == 1:

        final_result = results[0]

        final_status = (
            results[0].get(
                "status",
                "completed",
            )
            if isinstance(results[0], dict)
            else "completed"
        )

    else:

        last_result = results[-1]

        # The public result contract exposes the final agent's own
        # structured dictionary (e.g. Care Coordination Agent's
        # output), not the raw list of every intermediate agent's
        # output. Every individual agent output is still fully
        # preserved -- it's available in execution_context.findings
        # and execution_context.agent_outputs, populated above via
        # context.store_agent_output()/context.add_finding() for
        # every step in the plan, regardless of this final_result
        # assignment.
        final_result = last_result

        final_status = (
            last_result.get(
                "status",
                "completed",
            )
            if isinstance(last_result, dict)
            else "completed"
        )

    context.set_final_status(
        final_status
    )

    # ========================================================
    # Final response
    # ========================================================

    return {
        "status": "routed",
        "intent": intent,
        "agent_used": route["agent_label"],
        "planning_source": planning_source,
        "planning_reason": planning_reason,
        "result": final_result,
        "execution_context": context.to_dict(),
    }