from tools.appointment_tools import (
    validate_patient_exists,
    get_appointments_for_patient,
    ACTIVE_STATUSES,
)

from agents.history_agent import get_patient_history
from agents.safety_agent import review_medication_safety


DISCLAIMER = (
    "This coordination result is decision support only. "
    "It does not provide a diagnosis or independently change "
    "clinical treatment. Human clinical staff retain final "
    "decision authority."
)


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def coordinate_patient_care(
    db,
    subject_id: int,
    clinical_history: dict = None,
    medication_safety_review: dict = None,
) -> dict:
    """
    Coordinate information relevant to a patient's care.

    If clinical_history and medication_safety_review are supplied,
    the agent consumes those previously generated agent outputs.

    If they are not supplied, the agent retrieves them itself.

    This preserves backward compatibility while allowing the
    Orchestrator to build a genuine multi-agent workflow.
    """

    # ------------------------------------------
    # 1. Validate patient
    # ------------------------------------------

    if not validate_patient_exists(
        db,
        subject_id,
    ):
        return _error(
            "patient_not_found",
            f"No patient found with subject_id {subject_id}.",
        )

    # ------------------------------------------
    # 2. Use existing agent outputs when supplied
    # ------------------------------------------

    if clinical_history is None:
        clinical_history = get_patient_history(
            db,
            subject_id,
        )

    if medication_safety_review is None:
        medication_safety_review = review_medication_safety(
            db,
            subject_id,
        )

    # ------------------------------------------
    # 3. Retrieve appointment information
    # ------------------------------------------

    appointments = get_appointments_for_patient(
        db,
        subject_id,
    )

    pending_appointments = [
        appointment
        for appointment in appointments
        if appointment.get("status_code") in (
            "proposed",
            "waiting_for_approval",
        )
    ]

    active_appointments = [
        appointment
        for appointment in appointments
        if appointment.get("status_code") in ACTIVE_STATUSES
    ]

    # ------------------------------------------
    # 4. Determine human-review requirement
    # ------------------------------------------

    safety_requires_review = False

    if isinstance(
        medication_safety_review,
        dict,
    ):
        safety_requires_review = (
            medication_safety_review.get(
                "requires_human_review",
                False,
            )
        )

    requires_human_review = (
        safety_requires_review
        or len(pending_appointments) > 0
    )

    # ------------------------------------------
    # 5. Generate coordination observations
    # ------------------------------------------

    notes = []

    if pending_appointments:
        notes.append(
            f"{len(pending_appointments)} appointment(s) "
            "are awaiting approval or confirmation."
        )

    if active_appointments:
        notes.append(
            f"{len(active_appointments)} active appointment(s) "
            "are currently associated with the patient."
        )

    if safety_requires_review:
        notes.append(
            "Medication safety review requires human review."
        )

    if not notes:
        notes.append(
            "No immediate coordination observations require "
            "additional action."
        )

    # ------------------------------------------
    # 6. Return coordinated result
    # ------------------------------------------

    return {
        "status": "coordinated",
        "subject_id": subject_id,

        "retrieved_facts": {
            "clinical_history": clinical_history,
            "medication_safety_review": medication_safety_review,
            "appointments": appointments,
        },

        "coordination_observations": {
            "pending_appointments": pending_appointments,
            "pending_appointment_count": len(
                pending_appointments
            ),
            "active_appointment_count": len(
                active_appointments
            ),
            "total_appointment_count": len(
                appointments
            ),
            "requires_human_review": (
                requires_human_review
            ),
            "notes": notes,
        },

        "disclaimer": DISCLAIMER,
    }