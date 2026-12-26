from datetime import date, timedelta

from tools.appointment_tools import (
    validate_patient_exists,
    get_appointment_by_id,
    find_available_doctors,
    get_available_slots,
    check_appointment_conflict,
    rebook_appointment_atomic,
    ACTIVE_STATUSES,
)


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def rebook_appointment(
    db,
    subject_id: int,
    appointment_id: int,
    department_name: str = None,
    specialty: str = None,
    preferred_date=None,
    reason: str = None,
    created_by: str = "rebooking_agent",
    availability_id: int = None,
) -> dict:
    """
    Deterministic, single-transaction rebooking workflow.

    Retrieves the original appointment, validates ownership and active status,
    locates either the explicitly selected slot or a conflict-free slot on the
    requested date (returning alternatives without mutating state if the
    requested date is unavailable), and then calls rebook_appointment_atomic()
    so that:
      - the replacement proposed appointment,
      - the proposal audit_logs row,
      - the original appointment's transition to 'rebooked' (never deleted), and
      - the transition audit_logs row (tool_invoked='update_appointment_status_with_audit_log')
    all commit or roll back TOGETHER in ONE transaction.
    """

    # 1. Validate patient exists
    if not validate_patient_exists(db, subject_id):
        return _error(
            "patient_not_found",
            f"No patient found with subject_id {subject_id}.",
        )

    # 2. Retrieve original appointment
    original = get_appointment_by_id(db, appointment_id)
    if original is None:
        return _error(
            "appointment_not_found",
            f"No appointment found with appointment_id {appointment_id}.",
        )

    # 3. Verify ownership
    if original["subject_id"] != subject_id:
        return _error(
            "wrong_patient",
            f"Appointment {appointment_id} does not belong to subject_id {subject_id}.",
        )

    # 4. Verify rebookable status
    if original["status_code"] not in ACTIVE_STATUSES:
        return _error(
            "not_rebookable",
            (
                f"Appointment {appointment_id} has status "
                f"'{original['status_code']}' and cannot be rebooked."
            ),
        )

    # 4b. Validate preferred_date when supplied
    parsed_preferred_date = None
    if preferred_date is not None and preferred_date != "":
        try:
            parsed_preferred_date = _parse_date(preferred_date)
        except (TypeError, ValueError):
            return _error(
                "invalid_date",
                f"'{preferred_date}' is not a valid calendar date (expected YYYY-MM-DD).",
            )
        if availability_id is None and parsed_preferred_date < date.today():
            return _error(
                "past_date",
                (
                    f"Cannot rebook an appointment into the past "
                    f"({parsed_preferred_date.isoformat()}). "
                    f"Please choose today ({date.today().isoformat()}) or a future date."
                ),
            )
        preferred_date = parsed_preferred_date

    # 5. Determine candidate doctors
    if department_name or specialty:
        candidate_doctors = find_available_doctors(
            db, department_name=department_name, specialty=specialty
        )
    else:
        candidate_doctors = find_available_doctors(
            db, doctor_id=original["doctor_id"]
        )

    if not candidate_doctors:
        return _error(
            "no_suitable_doctor",
            "No active doctor matches the rebooking request.",
        )

    # 6. Explicit user slot selection vs. automatic search on requested date
    if availability_id is not None:
        try:
            availability_id = int(availability_id)
        except (TypeError, ValueError):
            return _error(
                "invalid_availability_id",
                "The selected appointment slot is invalid.",
            )

        chosen_doctor = None
        chosen_slot = None

        for doctor in candidate_doctors:
            slots = get_available_slots(
                db,
                doctor_id=doctor["doctor_id"],
                start_date=preferred_date,
                end_date=preferred_date,
            )
            for slot in slots:
                if int(slot["availability_id"]) != availability_id:
                    continue
                conflict = check_appointment_conflict(db, availability_id)
                if conflict["conflict"]:
                    return _error(
                        "slot_unavailable",
                        (
                            "The selected appointment slot is no longer "
                            f"available: {conflict['reason']}"
                        ),
                    )
                chosen_doctor = doctor
                chosen_slot = slot
                break
            if chosen_slot is not None:
                break

        if chosen_slot is None:
            return _error(
                "invalid_slot_selection",
                (
                    "The selected appointment slot is not valid for the "
                    "requested doctor, specialty, department, or date."
                ),
            )
    else:
        chosen_doctor = None
        chosen_slot = None

        for doctor in candidate_doctors:
            slots = get_available_slots(
                db,
                doctor_id=doctor["doctor_id"],
                start_date=preferred_date,
                end_date=preferred_date,
            )
            for slot in slots:
                conflict = check_appointment_conflict(db, slot["availability_id"])
                if not conflict["conflict"]:
                    chosen_doctor = doctor
                    chosen_slot = slot
                    break
            if chosen_slot is not None:
                break

        if chosen_slot is None:
            # Suggest alternatives on nearby dates without mutating state
            alternatives = []
            search_start = preferred_date if preferred_date else date.today()
            for offset in range(1, 8):
                alt_date = search_start + timedelta(days=offset)
                date_alts = []
                for doctor in candidate_doctors:
                    slots = get_available_slots(
                        db,
                        doctor_id=doctor["doctor_id"],
                        start_date=alt_date,
                        end_date=alt_date,
                    )
                    free = [
                        s for s in slots
                        if not check_appointment_conflict(db, s["availability_id"])["conflict"]
                    ]
                    if free:
                        date_alts.append({
                            "date": alt_date.isoformat(),
                            "doctor": {
                                "doctor_id": doctor["doctor_id"],
                                "full_name": doctor["full_name"],
                                "specialty": doctor["specialty"],
                            },
                            "department_name": doctor["department_name"],
                            "slots": free,
                        })
                if date_alts:
                    alternatives.extend(date_alts)
                    break

            if alternatives:
                return {
                    "status": "alternative_slots_available",
                    "error_type": "requested_date_unavailable",
                    "message": (
                        "No conflict-free replacement slot is available on the "
                        "requested date. Please select one of the alternatives. "
                        "Your original appointment has not been changed."
                    ),
                    "requested_date": str(preferred_date) if preferred_date else None,
                    "original_appointment_id": appointment_id,
                    "requires_user_selection": True,
                    "alternatives": alternatives,
                }

            return _error(
                "no_available_slot",
                "No conflict-free slot is available for rebooking this appointment.",
            )

    # 7. Atomically create replacement proposal + transition old appointment + audit BOTH
    try:
        outcome = rebook_appointment_atomic(
            db,
            original_appointment_id=original["appointment_id"],
            subject_id=subject_id,
            new_doctor_id=chosen_doctor["doctor_id"],
            new_department_id=chosen_doctor["department_id"],
            new_availability_id=chosen_slot["availability_id"],
            new_appointment_date=chosen_slot["slot_date"],
            new_start_time=chosen_slot["start_time"],
            new_end_time=chosen_slot["end_time"],
            reason=reason or original.get("reason"),
            resource_id=original.get("resource_id"),
            actor=created_by,
        )
    except PermissionError as error:
        return _error("wrong_patient", str(error))
    except ValueError as error:
        return _error("conflict", str(error))
    except Exception as error:
        return _error(
            "rebooking_transaction_failed",
            (
                f"Rebooking appointment {original['appointment_id']} failed and "
                f"all database changes were rolled back: {error}"
            ),
        )

    old_appointment = outcome["old_appointment"]
    new_appointment = outcome["new_appointment"]

    return {
        "status": "rebooked",
        "requires_human_review": True,
        "audit_logged": bool(
            old_appointment.get("audit_logged")
            and new_appointment.get("audit_logged")
        ),
        "old_appointment": old_appointment,
        "new_appointment": new_appointment,
        "appointment": new_appointment,
        "doctor": {
            "doctor_id": chosen_doctor["doctor_id"],
            "full_name": chosen_doctor["full_name"],
            "specialty": chosen_doctor["specialty"],
        },
        "department_name": chosen_doctor["department_name"],
    }
