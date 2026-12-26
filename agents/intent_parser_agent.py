import calendar
import json
import os
from datetime import date, datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from agents.orchestrator_agent import INTENT_ROUTES
from llm.ollama_client import generate


def _today_local() -> date:
    tz_name = os.getenv("APP_TIMEZONE", "").strip()
    if tz_name:
        try:
            return datetime.now(ZoneInfo(tz_name)).date()
        except Exception:
            pass
    return datetime.now().astimezone().date()


# ============================================================
# PARAMETER TYPES
# ============================================================

INTEGER_PARAMS = {
    "subject_id",
    "appointment_id",
    "resource_id",
    "doctor_id",
    "hadm_id",
}

STRING_PARAMS = {
    "department_name",
    "specialty",
    "appointment_date",
    "preferred_date",
    "start_time",
    "end_time",
    "reason",
    "question",
    "created_by",
}

ALLOWED_LLM_PARAMS = INTEGER_PARAMS | STRING_PARAMS


# ============================================================
# PARAMETER DESCRIPTIONS
# ============================================================

PARAMETER_DESCRIPTIONS = {
    "subject_id": (
        "Hospital patient identifier. Never invent it. "
        "Use only when explicitly supplied or trusted context provides it."
    ),
    "appointment_id": (
        "Existing appointment identifier explicitly supplied by the user."
    ),
    "resource_id": (
        "Hospital resource identifier explicitly supplied by the user."
    ),
    "doctor_id": (
        "Doctor identifier explicitly supplied by the user or trusted context."
    ),
    "hadm_id": (
        "Hospital admission identifier explicitly supplied by the user."
    ),
    "department_name": (
        "Department explicitly requested by the user."
    ),
    "specialty": (
        "Medical specialty explicitly requested by the user. "
        "Do not infer it merely from a symptom."
    ),
    "appointment_date": (
        "Requested appointment date."
    ),
    "preferred_date": (
        "Preferred appointment date."
    ),
    "start_time": (
        "Requested appointment start time."
    ),
    "end_time": (
        "Requested appointment end time."
    ),
    "reason": (
        "The user's own stated reason, symptom, purpose, or context. "
        "Preserve what the user said. Do not diagnose."
    ),
    "question": (
        "The user's actual information/knowledge question."
    ),
    "created_by": (
        "Creator identity explicitly supplied by trusted context or user."
    ),
}


# ============================================================
# SYSTEM PROMPT
# ============================================================

def _build_system_prompt() -> str:
    """
    Build the supported intent/parameter contract dynamically
    from the Orchestrator.

    Therefore the parser is not tied to one particular agent.
    """

    intent_lines = []

    for intent_name, route in INTENT_ROUTES.items():
        required = list(route.get("required", []))
        optional = list(route.get("optional", []))

        parameters = [
            p
            for p in required + optional
            if p in ALLOWED_LLM_PARAMS
        ]

        intent_lines.append(
            f'- "{intent_name}" '
            f'(required={required}, parameters={parameters})'
        )

    parameter_lines = []

    route_parameters = set()

    for route in INTENT_ROUTES.values():
        route_parameters.update(route.get("required", []))
        route_parameters.update(route.get("optional", []))

    for parameter in sorted(route_parameters):
        description = PARAMETER_DESCRIPTIONS.get(
            parameter,
            "Value required by the corresponding hospital workflow."
        )

        parameter_lines.append(
            f"- {parameter}: {description}"
        )

    current_date = _today_local().isoformat()

    return (
        "You are the natural-language understanding component of "
        "MediOrchestrate, an agentic hospital care-coordination system.\n\n"

        "Your task is to understand the user's meaning and convert it "
        "into one supported hospital workflow plus grounded parameters.\n\n"

        "You are NOT the database.\n"
        "You are NOT the Booking Agent.\n"
        "You are NOT the approval system.\n"
        "You are NOT an autonomous diagnostic system.\n\n"

        "Never invent patient IDs, appointment IDs, resource IDs, "
        "doctors, availability slots, diagnoses, or database facts.\n\n"

        "Respond with STRICT JSON ONLY.\n"
        "No markdown.\n"
        "No code fences.\n"
        "No explanation outside JSON.\n\n"

        f"CURRENT DATE: {current_date}\n\n"

        "SUPPORTED INTENTS:\n"
        + "\n".join(intent_lines)
        + "\n\n"

        "SUPPORTED PARAMETERS:\n"
        + "\n".join(parameter_lines)
        + "\n\n"

        "UNDERSTANDING RULES:\n"
        "1. Understand meaning rather than exact wording.\n"
        "2. The user may express the same intent in many different "
        "natural-language forms.\n"
        "3. Choose exactly one supported intent when the meaning is clear.\n"
        "4. Return null intent when the request is genuinely ambiguous "
        "or unrelated to supported workflows.\n"
        "5. Extract only information supported by the user's request "
        "or trusted context.\n"
        "6. Never manufacture missing identifiers.\n"
        "7. A symptom is patient-provided context, not automatically "
        "a diagnosis.\n"
        "8. Do not convert a symptom into a user-specified specialty "
        "unless the user actually requested that specialty.\n"
        "9. Preserve the user's stated reason/context without "
        "medical reinterpretation.\n\n"

        "TEMPORAL UNDERSTANDING:\n"
        "Understand temporal meaning from natural language rather than "
        "from a fixed phrase list.\n"
        "A user may express time using absolute dates, relative dates, "
        "relative durations, weekdays, weeks, months, or compound "
        "expressions.\n"
        "Do not treat the examples below as a closed vocabulary.\n\n"

        "When the request contains a temporal expression, return it "
        "verbatim in temporal.expression.\n\n"

        "Return one of these temporal representations:\n"

        '{"kind":"absolute",'
        '"expression":"...",'
        '"absolute_date":"YYYY-MM-DD"}\n'

        '{"kind":"relative_days",'
        '"expression":"...",'
        '"relative_days":INTEGER}\n'

        '{"kind":"next_weekday",'
        '"expression":"...",'
        '"weekday":"monday|tuesday|wednesday|thursday|friday|saturday|sunday"}\n'

        '{"kind":"relative_weeks",'
        '"expression":"...",'
        '"relative_weeks":INTEGER}\n'

        '{"kind":"relative_months",'
        '"expression":"...",'
        '"relative_months":INTEGER}\n'

        '{"kind":"end_of_month",'
        '"expression":"...",'
        '"month_offset":INTEGER}\n'

        '{"kind":"nth_weekday_of_month",'
        '"expression":"...",'
        '"month_offset":INTEGER,'
        '"weekday":"monday|tuesday|wednesday|thursday|friday|saturday|sunday",'
        '"n":INTEGER}\n'

        '{"kind":"unknown",'
        '"expression":"..."}\n\n'

        "For a relative expression, calculate its semantic offset "
        "from CURRENT DATE rather than returning a guessed calendar date.\n\n"

        "Examples of semantic understanding:\n"
        "- A request one day after tomorrow represents a two-day offset "
        "from today.\n"
        "- A request several days from now represents that many days "
        "from today.\n"
        "- A request next week represents a future-week relationship.\n"
        "- A requested weekday represents the next occurrence of that "
        "weekday when the wording indicates 'next'.\n\n"

        "Do not return a calendar date for an unclear temporal expression.\n\n"

        "EVIDENCE:\n"
"For every extracted parameter, return evidence containing the "
"relevant original user wording.\n"

"IMPORTANT PARAMETER PLACEMENT:\n"
"Every value you extract MUST be placed in params.\n"
"evidence is only supporting evidence for values already present "
"in params; evidence MUST NOT be used instead of params.\n"
"For knowledge_query, the user's actual question MUST be returned "
"as params.question, and evidence.question should contain the "
"relevant original wording.\n\n"

"For temporal information, temporal.expression must be copied "
"from the user's wording.\n\n"

        "OUTPUT FORMAT:\n"
        "{\n"
        '  "intent": "supported_intent_or_null",\n'
        '  "params": {},\n'
        '  "evidence": {},\n'
        '  "temporal": null\n'
        "}\n"
    )


# ============================================================
# USER PROMPT
# ============================================================

def _build_user_prompt(
    user_text: str,
    known_context: dict,
) -> str:

    prompt = (
        "USER REQUEST:\n"
        f"{user_text}"
    )

    if known_context:
        prompt += (
            "\n\nTRUSTED APPLICATION CONTEXT:\n"
            f"{json.dumps(known_context, ensure_ascii=False)}\n\n"
            "Trusted application context may contain information "
            "already established by the application. Do not replace "
            "trusted values with guesses."
        )

    return prompt


# ============================================================
# JSON EXTRACTION
# ============================================================

def _extract_json(raw_text: str):
    text = (raw_text or "").strip()

    if not text:
        return None

    if text.startswith("```"):
        text = text.strip("`")

        lines = text.split("\n", 1)

        if lines[0].strip().lower() in ("json", ""):
            text = lines[1] if len(lines) > 1 else ""

        text = text.strip()

    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass

    start = text.find("{")
    end = text.rfind("}")

    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return None

    return None


# ============================================================
# BASIC HELPERS
# ============================================================

def _normalize_text(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _safe_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _extract_integers(text: str) -> set:
    import re

    return {
        int(value)
        for value in re.findall(r"\d+", text or "")
    }


def _known_context_integers(known_context: dict) -> set:
    values = (
        _safe_int(value)
        for value in known_context.values()
    )

    return {
        value
        for value in values
        if value is not None
    }


# ============================================================
# EVIDENCE
# ============================================================

def _evidence_present(
    evidence,
    user_text: str,
) -> bool:

    if not isinstance(evidence, str):
        return False

    evidence = _normalize_text(evidence)

    if not evidence:
        return False

    return evidence in _normalize_text(user_text)


# ============================================================
# INTEGER VALIDATION
# ============================================================

def _is_integer_grounded(
    value,
    user_text: str,
    known_context: dict,
    evidence,
) -> bool:

    int_value = _safe_int(value)

    if int_value is None:
        return False

    # Trusted context is authoritative.
    if int_value in _known_context_integers(known_context):
        return True

    # Otherwise the actual number must occur in the user's request.
    if int_value not in _extract_integers(user_text):
        return False

    return _evidence_present(
        evidence,
        user_text,
    )


# ============================================================
# STRING VALIDATION
# ============================================================

def _is_string_grounded(
    value,
    param_name: str,
    user_text: str,
    known_context: dict,
    evidence,
) -> bool:

    if not isinstance(value, str):
        return False

    if not value.strip():
        return False

    # Trusted context may legitimately not appear in the user sentence.
    if param_name in known_context:

        context_value = known_context[param_name]

        if _normalize_text(str(context_value)) == _normalize_text(value):
            return True

    return _evidence_present(
        evidence,
        user_text,
    )


# ============================================================
# DATE / TIME VALIDATION
# ============================================================

def _is_valid_date(value: str) -> bool:

    if not isinstance(value, str):
        return False

    try:
        datetime.strptime(
            value,
            "%Y-%m-%d",
        )

        return True

    except ValueError:
        return False


def _is_valid_time(value: str) -> bool:

    if not isinstance(value, str):
        return False

    try:
        datetime.strptime(
            value,
            "%H:%M",
        )

        return True

    except ValueError:
        return False


# ============================================================
# GENERAL TEMPORAL RESOLVER
# ============================================================

def _resolve_temporal(
    temporal,
    user_text: str,
):
    """
    Resolve the semantic temporal representation produced by the LLM.

    There is intentionally no dictionary mapping English phrases to dates.
    The LLM interprets the language; this function performs calendar
    arithmetic on the semantic representation.
    """

    if not isinstance(temporal, dict):
        return None

    expression = temporal.get("expression")

    if not _evidence_present(
        expression,
        user_text,
    ):
        return None

    kind = temporal.get("kind")

    today = _today_local()

    # --------------------------------------
    # Absolute calendar date
    # --------------------------------------

    if kind == "absolute":

        value = temporal.get("absolute_date")

        if _is_valid_date(value):
            return value

        return None

    # --------------------------------------
    # Relative number of days
    # --------------------------------------

    if kind == "relative_days":

        offset = _safe_int(
            temporal.get("relative_days")
        )

        if offset is None:
            return None

        return (
            today + timedelta(days=offset)
        ).isoformat()

    # --------------------------------------
    # Relative weeks
    # --------------------------------------

    if kind == "relative_weeks":

        weeks = _safe_int(
            temporal.get("relative_weeks")
        )

        if weeks is None:
            return None

        return (
            today + timedelta(weeks=weeks)
        ).isoformat()

    # --------------------------------------
    # Next weekday
    # --------------------------------------

    if kind == "next_weekday":

        weekday = temporal.get("weekday")

        if not isinstance(weekday, str):
            return None

        weekday = weekday.strip().lower()

        weekday_numbers = {
            "monday": 0,
            "tuesday": 1,
            "wednesday": 2,
            "thursday": 3,
            "friday": 4,
            "saturday": 5,
            "sunday": 6,
        }

        if weekday not in weekday_numbers:
            return None

        target = weekday_numbers[weekday]

        days_ahead = (
            target - today.weekday()
        ) % 7

        if days_ahead == 0:
            days_ahead = 7

        return (
            today + timedelta(days=days_ahead)
        ).isoformat()

    # --------------------------------------
    # Relative months
    # --------------------------------------

    if kind == "relative_months":

        months = _safe_int(
            temporal.get("relative_months")
        )

        if months is None:
            return None

        month_index = (
            today.year * 12
            + today.month
            - 1
            + months
        )

        target_year = month_index // 12
        target_month = month_index % 12 + 1

        if target_month == 12:
            next_month = date(
                target_year + 1,
                1,
                1,
            )
        else:
            next_month = date(
                target_year,
                target_month + 1,
                1,
            )

        last_day = (
            next_month - timedelta(days=1)
        ).day

        target_day = min(
            today.day,
            last_day,
        )

        return date(
            target_year,
            target_month,
            target_day,
        ).isoformat()

    # --------------------------------------
    # End of month (offset 0 = this month, 1 = next month)
    # --------------------------------------

    if kind == "end_of_month":
        offset = _safe_int(temporal.get("month_offset", 0))
        if offset is None:
            offset = 0
        month_index = today.year * 12 + today.month - 1 + offset
        target_year = month_index // 12
        target_month = month_index % 12 + 1
        last_day = calendar.monthrange(target_year, target_month)[1]
        return date(target_year, target_month, last_day).isoformat()

    # --------------------------------------
    # Nth weekday of month (e.g. first Monday of next month)
    # --------------------------------------

    if kind == "nth_weekday_of_month":
        weekday = temporal.get("weekday")
        n = _safe_int(temporal.get("n"))
        offset = _safe_int(temporal.get("month_offset", 0))
        if not isinstance(weekday, str) or n is None or n < 1 or n > 5:
            return None
        if offset is None:
            offset = 0
        weekday_numbers = {
            "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
            "friday": 4, "saturday": 5, "sunday": 6,
        }
        target_wd = weekday_numbers.get(weekday.strip().lower())
        if target_wd is None:
            return None
        month_index = today.year * 12 + today.month - 1 + offset
        target_year = month_index // 12
        target_month = month_index % 12 + 1
        matches = [
            day
            for day in range(1, calendar.monthrange(target_year, target_month)[1] + 1)
            if date(target_year, target_month, day).weekday() == target_wd
        ]
        if n > len(matches):
            return None
        return date(target_year, target_month, matches[n - 1]).isoformat()

    return None


# ============================================================
# MAIN PARSER
# ============================================================

def parse_request_to_intent(
    user_text: str,
    known_context: Optional[dict] = None,
) -> dict:

    """
    Convert natural language into a safe structured intent.

    This function does not call:
        - database
        - agents
        - booking tools
        - orchestrator execution

    It only understands and validates the request.
    """

    if (
        not isinstance(user_text, str)
        or not user_text.strip()
    ):
        return {
            "status": "needs_clarification",
            "message": "No request text was provided.",
        }

    known_context = known_context or {}

    # ========================================================
    # 1. LLM UNDERSTANDING
    # ========================================================

    llm_result = generate(
        _build_user_prompt(
            user_text,
            known_context,
        ),
        system=_build_system_prompt(),
        temperature=0,
        json_mode=True,
    )

    if llm_result.get("status") in (
        "unavailable",
        "error",
    ):
        return {
            "status": "llm_unavailable",
            "message": llm_result.get(
                "message",
                "The local LLM is unavailable.",
            ),
        }

    # ========================================================
    # 2. JSON PARSING
    # ========================================================

    parsed = _extract_json(
        llm_result.get("text", "")
    )

    if not isinstance(parsed, dict):
        return {
            "status": "needs_clarification",
            "message": "The model did not return valid JSON.",
            "raw_response": llm_result.get("text", ""),
        }

    intent = parsed.get("intent")
    llm_params = parsed.get("params")

    if not isinstance(llm_params, dict):
        llm_params = {}

    evidence = parsed.get("evidence")

    if not isinstance(evidence, dict):
        evidence = {}

    temporal = parsed.get("temporal")

    # ========================================================
    # 3. INTENT VALIDATION
    # ========================================================

    if intent not in INTENT_ROUTES:
        return {
            "status": "needs_clarification",
            "message": (
                "No supported intent could be determined."
            ),
        }

    route = INTENT_ROUTES[intent]

    allowed_keys = (
        set(route.get("required", []))
        | set(route.get("optional", []))
    )

    validated_params = {}

    # ========================================================
    # 4. TRUSTED CONTEXT
    # ========================================================

    for key, value in known_context.items():

        if key not in allowed_keys:
            continue

        if key in INTEGER_PARAMS:

            safe_value = _safe_int(value)

            if safe_value is not None:
                validated_params[key] = safe_value

        elif key in STRING_PARAMS:

            if (
                isinstance(value, str)
                and value.strip()
            ):
                validated_params[key] = value.strip()

    # ========================================================
    # 5. LLM PARAMETER VALIDATION
    # ========================================================

    for key, value in llm_params.items():

        # Trusted application context wins.
        if key in validated_params:
            continue

        # Ignore parameters not belonging to this intent.
        if key not in allowed_keys:
            continue

        # Ignore unsupported parser parameters.
        if key not in ALLOWED_LLM_PARAMS:
            continue

        parameter_evidence = evidence.get(key)

        # --------------------------------------
        # Integer parameters
        # --------------------------------------

        if key in INTEGER_PARAMS:

            if _is_integer_grounded(
                value,
                user_text,
                known_context,
                parameter_evidence,
            ):
                validated_params[key] = int(value)

        # --------------------------------------
        # Date parameters
        # --------------------------------------

        elif key in {
            "appointment_date",
            "preferred_date",
        }:

            if (
                isinstance(value, str)
                and _is_valid_date(value)
                and _evidence_present(
                    parameter_evidence,
                    user_text,
                )
            ):
                validated_params[key] = value.strip()

        # --------------------------------------
        # Time parameters
        # --------------------------------------

        elif key in {
            "start_time",
            "end_time",
        }:

            if (
                isinstance(value, str)
                and _is_valid_time(value)
                and _evidence_present(
                    parameter_evidence,
                    user_text,
                )
            ):
                validated_params[key] = value.strip()

        # --------------------------------------
        # Normal string parameters
        # --------------------------------------

        elif key in STRING_PARAMS:

            if _is_string_grounded(
                value,
                key,
                user_text,
                known_context,
                parameter_evidence,
            ):
                validated_params[key] = value.strip()

    # ========================================================
    # 5b. KNOWLEDGE QUERY QUESTION FALLBACK
    # ========================================================
    if intent == "knowledge_query" and not validated_params.get("question"):
        validated_params["question"] = user_text.strip()

    # ========================================================
    # 6. TEMPORAL RESOLUTION
    # ========================================================

    resolved_date = _resolve_temporal(
        temporal,
        user_text,
    )

    if resolved_date:

        if intent == "book_appointment":

            # Booking Agent's existing contract uses preferred_date.
            validated_params["preferred_date"] = resolved_date

        elif "appointment_date" in allowed_keys:

            validated_params["appointment_date"] = resolved_date

        elif "preferred_date" in allowed_keys:

            validated_params["preferred_date"] = resolved_date

    # ========================================================
    # 7. BOOKING DATE NORMALIZATION & PAST-DATE GUARD
    # ========================================================

    if (
        intent == "book_appointment"
        and "appointment_date" in validated_params
    ):
        validated_params["preferred_date"] = (
            validated_params.pop("appointment_date")
        )

    if intent in ("book_appointment", "rebook_appointment"):
        pref_date = validated_params.get("preferred_date")
        if pref_date and _is_valid_date(pref_date):
            if date.fromisoformat(pref_date) < _today_local():
                return {
                    "status": "needs_clarification",
                    "intent_guess": intent,
                    "params": validated_params,
                    "message": (
                        f"The requested date ({pref_date}) is in the past. "
                        f"Please specify today ({_today_local().isoformat()}) or a future date."
                    ),
                }

    # ========================================================
    # 8. REQUIRED PARAMETERS
    # ========================================================

    missing_required = [
        parameter
        for parameter in route.get("required", [])
        if parameter not in validated_params
    ]

    if missing_required:

        patient_scoped_intents = {
            "book_appointment",
            "rebook_appointment",
            "clinical_history",
            "prescription_safety",
            "care_coordination",
        }

        # Existing patient-identification workflow remains intact.
        if (
            intent in patient_scoped_intents
            and missing_required == ["subject_id"]
        ):
            return {
                "status": "needs_patient_identification",
                "message": (
                    "A patient must be identified before this "
                    "request can continue."
                ),
                "intent": intent,
                "params": validated_params,
            }

        return {
            "status": "needs_clarification",
            "message": (
                f"Missing required information for intent "
                f"'{intent}': {missing_required}."
            ),
            "intent_guess": intent,
            "params": validated_params,
        }

    # ========================================================
    # 9. SUCCESS
    # ========================================================

    return {
        "status": "parsed",
        "intent": intent,
        "params": validated_params,
    }