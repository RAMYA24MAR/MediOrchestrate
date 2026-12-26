import json

from llm.ollama_client import generate


ALLOWED_AGENTS = {
    "History Agent",
    "Safety Agent",
    "Booking Agent",
    "Rebooking Agent",
    "Resource Conflict Agent",
    "Care Coordination Agent",
    "Knowledge Agent",
}


SYSTEM_PROMPT = """
You are the MediOrchestrate workflow planner.

Your job is ONLY to propose a valid sequence of agents.
You do not execute actions.

IMPORTANT:
You MUST follow the intent-specific workflow rules below.
Do NOT add an agent merely because it seems useful.
Choose ONLY agents explicitly allowed for the given intent.

AVAILABLE AGENTS:
- History Agent
- Safety Agent
- Booking Agent
- Rebooking Agent
- Resource Conflict Agent
- Care Coordination Agent
- Knowledge Agent


INTENT-SPECIFIC RULES:

1. care_coordination
Allowed agents:
- History Agent
- Safety Agent
- Care Coordination Agent

Required sequence:
History Agent
Safety Agent
Care Coordination Agent

Do NOT use:
- Booking Agent
- Rebooking Agent
- Resource Conflict Agent
- Knowledge Agent


2. book_appointment
Required:
- Booking Agent

Optional:
- Resource Conflict Agent

Rules:
- Booking Agent must come before Resource Conflict Agent.
- Use Resource Conflict Agent only when a resource conflict check is relevant.


3. rebook_appointment
Required:
- Rebooking Agent

Do NOT add unrelated agents.


4. clinical_history
Required:
- History Agent


5. prescription_safety
Required:
- Safety Agent


6. check_resource_conflict
Required:
- Resource Conflict Agent


7. knowledge_query
Required:
- Knowledge Agent


GENERAL RULES:
- Return ONLY valid JSON.
- Never invent agents.
- Never execute actions.
- Never approve or confirm appointments.
- Never prescribe or change medication.
- Never diagnose the patient.
- Never allocate hospital resources.
- Do not add agents that are not allowed for the current intent.
- Use the smallest valid sequence.
- Preserve the required order.

JSON FORMAT:
{
  "agents": [
    {
      "agent": "History Agent",
      "purpose": "Retrieve patient history"
    }
  ]
}
"""


def _extract_json(text: str):
    if not text or not text.strip():
        return None

    text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1 or start >= end:
        return None

    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def _validate_plan(plan: dict) -> dict:
    if not isinstance(plan, dict):
        return {
            "status": "invalid",
            "message": "Planner output is not an object.",
        }

    agents = plan.get("agents")

    if not isinstance(agents, list) or not agents:
        return {
            "status": "invalid",
            "message": "Planner returned no agents.",
        }

    validated = []

    for item in agents:
        if not isinstance(item, dict):
            return {
                "status": "invalid",
                "message": "Invalid agent entry.",
            }

        agent = item.get("agent")

        if agent not in ALLOWED_AGENTS:
            return {
                "status": "invalid",
                "message": f"Unsupported agent: {agent}",
            }

        purpose = item.get("purpose")

        if not isinstance(purpose, str) or not purpose.strip():
            purpose = "Execute the assigned task."

        validated.append(
            {
                "agent": agent,
                "purpose": purpose.strip(),
            }
        )

    return {
        "status": "ok",
        "agents": validated,
    }


def build_dynamic_plan(
    intent: str,
    params: dict = None,
    context: dict = None,
) -> dict:

    params = params or {}
    context = context or {}

    planning_input = {
        "intent": intent,
        "parameters": params,
        "context": context,
    }

    prompt = (
        "Plan this MediOrchestrate request.\n"
        "First identify the intent.\n"
        "Then follow ONLY the workflow rules defined for that intent.\n"
        "Do not add agents outside the allowed set.\n"
        "Return ONLY JSON.\n\n"
        + json.dumps(planning_input, default=str)
    )

    response = generate(
        prompt=prompt,
        system=SYSTEM_PROMPT,
        temperature=0,
        json_mode=True,
    )

    if response.get("status") != "ok":
        return {
            "status": "fallback",
            "source": "deterministic",
            "reason": response.get(
                "message",
                "LLM planner unavailable.",
            ),
            "agents": [],
        }

    parsed = _extract_json(response.get("text", ""))

    if parsed is None:
        return {
            "status": "fallback",
            "source": "deterministic",
            "reason": "Planner returned invalid JSON.",
            "agents": [],
        }

    validated = _validate_plan(parsed)

    if validated["status"] != "ok":
        return {
            "status": "fallback",
            "source": "deterministic",
            "reason": validated["message"],
            "agents": [],
        }

    return {
        "status": "ok",
        "source": "llm",
        "agents": validated["agents"],
    }