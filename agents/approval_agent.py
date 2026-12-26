from tools.appointment_tools import (
    validate_patient_exists,
    get_appointment_by_id,
    update_appointment_status_with_approval_record,
)


# Statuses an appointment must currently be in for a human approval
# decision to apply to it. Anything outside this set (already approved,
# already rejected, confirmed, cancelled, rebooked, completed) is not
# approvable/rejectable -- enforced here for a clear error message, and
# re-enforced atomically under row lock inside
# update_appointment_status_with_approval_record() itself.
APPROVABLE_STATUSES = ("proposed", "waiting_for_approval")


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def _decide_appointment(
    db,
    subject_id: int,
    appointment_id: int,
    new_status_code: str,
    action_type: str,
    reviewer: str,
) -> dict:
    """
    Shared deterministic workflow for both approve_appointment() and
    reject_appointment(). Contains all business logic (validation,
    ownership check, approvable-status check). The status transition
    and its approval_requests audit row are written atomically, in
    ONE transaction, via a single shared tool -- no raw SQL in this
    agent.

    Never callable from an LLM/intent-parser path. subject_id,
    appointment_id, and reviewer must always be supplied explicitly
    by the caller (a human decision) -- this function never infers
    or guesses any of them.
    """

    # -----------------------------
    # 1. Validate patient exists
    # -----------------------------

    if not validate_patient_exists(db, subject_id):
        return _error(
            "patient_not_found",
            f"No patient found with subject_id {subject_id}."
        )

    # -----------------------------
    # 2. Retrieve the appointment
    # -----------------------------

    appointment = get_appointment_by_id(db, appointment_id)

    if appointment is None:
        return _error(
            "appointment_not_found",
            f"No appointment found with appointment_id {appointment_id}."
        )

    # -----------------------------
    # 3. Verify it belongs to this patient
    # -----------------------------

    if appointment["subject_id"] != subject_id:
        return _error(
            "wrong_patient",
            f"Appointment {appointment_id} does not belong to "
            f"subject_id {subject_id}."
        )

    # -----------------------------
    # 4. Verify it is currently in an approvable/rejectable status
    #    (checked here for a clear error message; re-checked
    #    atomically under lock inside the tool below).
    # -----------------------------

    previous_status = appointment["status_code"]

    if previous_status not in APPROVABLE_STATUSES:
        return _error(
            "not_approvable",
            f"Appointment {appointment_id} has status "
            f"'{previous_status}' and cannot be approved or rejected."
        )

    # -----------------------------
    # 5. Atomically transition status AND write the approval_requests
    #    audit row -- single transaction, single commit. Either both
    #    persist or neither does; there is no partial-success state.
    # -----------------------------

    try:
        updated_appointment = update_appointment_status_with_approval_record(
            db,
            appointment_id=appointment_id,
            new_status_code=new_status_code,
            action_type=action_type,
            proposed_details={
                "subject_id": subject_id,
                "previous_status": previous_status,
                "new_status": new_status_code,
            },
            requested_by=appointment.get("created_by"),
            reviewed_by=reviewer,
            requested_at=appointment.get("requested_at"),
            expected_current_statuses=APPROVABLE_STATUSES,
        )
    except ValueError as error:
        # Row was locked and re-checked at write time; someone else
        # may have already decided this appointment between our read
        # in step 4 and this call. Report it the same way either way.
        return _error("not_approvable", str(error))
    except Exception as error:
        # Atomic: if we reach here, NEITHER the status change NOR the
        # audit record persisted (both rolled back together).
        return _error(
            "approval_transaction_failed",
            (
                f"Appointment {appointment_id} could not be "
                f"transitioned to '{new_status_code}': {error}"
            ),
        )

    return {
        "status": new_status_code,
        "appointment": updated_appointment,
    }


def approve_appointment(
    db,
    subject_id: int,
    appointment_id: int,
    approved_by: str,
) -> dict:
    """
    Deterministic human approval decision. Transitions an appointment
    from 'proposed'/'waiting_for_approval' to 'approved'.

    subject_id, appointment_id, and approved_by must all be supplied
    explicitly by the caller representing an actual human decision.
    This function never calls the LLM and is never reachable from
    the intent parser -- it is not registered in the Orchestrator's
    INTENT_ROUTES.
    """

    return _decide_appointment(
        db,
        subject_id=subject_id,
        appointment_id=appointment_id,
        new_status_code="approved",
        action_type="approve_appointment",
        reviewer=approved_by,
    )


def reject_appointment(
    db,
    subject_id: int,
    appointment_id: int,
    rejected_by: str,
) -> dict:
    """
    Deterministic human rejection decision. Transitions an appointment
    from 'proposed'/'waiting_for_approval' to 'rejected'.

    subject_id, appointment_id, and rejected_by must all be supplied
    explicitly by the caller representing an actual human decision.
    This function never calls the LLM and is never reachable from
    the intent parser -- it is not registered in the Orchestrator's
    INTENT_ROUTES.
    """

    return _decide_appointment(
        db,
        subject_id=subject_id,
        appointment_id=appointment_id,
        new_status_code="rejected",
        action_type="reject_appointment",
        reviewer=rejected_by,
    )