from datetime import date, timedelta

from tools.appointment_tools import (
    validate_patient_exists,
    find_available_doctors,
    get_available_slots,
    check_appointment_conflict,
    create_appointment,
    get_resource_by_id,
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


def request_appointment(
    db,
    subject_id: int,
    department_name: str = None,
    specialty: str = None,
    preferred_date=None,
    reason: str = None,
    resource_id: int = None,
    created_by: str = "booking_agent",
    availability_id: int = None,
    doctor_id: int = None,
) -> dict:
    """
    Deterministic appointment booking workflow.

    Core rules
    ----------
    1. A patient must exist.
    2. Requested department/specialty must be valid when supplied.
    3. If availability_id IS supplied, it means the user explicitly
       selected a real slot. That exact slot is validated and used.
    4. If availability_id is NOT supplied:
         - Search only the requested date.
         - If a valid slot exists on that date, the existing automatic
           booking behavior is preserved.
         - If NO valid slot exists on that date, NEVER move the booking
           to another date automatically.
         - Instead return alternative_slots_available and wait for
           explicit user selection.
    5. create_appointment() creates only a PROPOSED appointment.
       Human approval remains a separate workflow.

    The LLM never invents patient IDs, availability IDs, doctors,
    departments, or appointment slots.
    """

    # ============================================================
    # 1. VALIDATE PATIENT
    # ============================================================

    if not validate_patient_exists(db, subject_id):
        return _error(
            "patient_not_found",
            f"No patient found with subject_id {subject_id}."
        )

    # ============================================================
    # 2. VALIDATE DEPARTMENT (case-insensitive canonical match)
    # ============================================================

    if department_name:
        all_doctors = find_available_doctors(db)
        dept_map = {
            d["department_name"].lower(): d["department_name"]
            for d in all_doctors
        }
        canonical_dept = dept_map.get(department_name.strip().lower())
        if not canonical_dept:
            return _error(
                "department_not_found",
                (
                    f"No department named "
                    f"'{department_name}' is known to the system."
                )
            )
        department_name = canonical_dept

    # ============================================================
    # 2b. VALIDATE PREFERRED DATE
    # ============================================================

    parsed_preferred_date = None
    if preferred_date is not None and preferred_date != "":
        try:
            parsed_preferred_date = _parse_date(preferred_date)
        except (TypeError, ValueError):
            return _error(
                "invalid_date",
                f"'{preferred_date}' is not a valid calendar date (expected YYYY-MM-DD)."
            )
        if availability_id is None and parsed_preferred_date < date.today():
            return _error(
                "past_date",
                (
                    f"Cannot book an appointment in the past "
                    f"({parsed_preferred_date.isoformat()}). "
                    f"Please choose today ({date.today().isoformat()}) or a future date."
                )
            )
        preferred_date = parsed_preferred_date

    # ============================================================
    # 3. VALIDATE RESOURCE IF EXPLICITLY SUPPLIED
    # ============================================================

    if resource_id is not None:

        try:
            resource_id = int(resource_id)

        except (TypeError, ValueError):

            return _error(
                "invalid_resource_id",
                "The supplied resource ID is invalid."
            )

        resource = get_resource_by_id(
            db,
            resource_id
        )

        if resource is None:
            return _error(
                "resource_not_found",
                (
                    f"No resource found with "
                    f"resource_id {resource_id}."
                )
            )

    # ============================================================
    # 4. FIND SUITABLE DOCTORS
    # ============================================================

    if doctor_id is not None:
        try:
            doctor_id = int(doctor_id)
        except (TypeError, ValueError):
            return _error("invalid_doctor_id", "The supplied doctor ID is invalid.")

    doctors = find_available_doctors(
        db,
        department_name=department_name,
        specialty=specialty,
        doctor_id=doctor_id,
    )

    if not doctors:
        return _error(
            "no_suitable_doctor",
            (
                "No active doctor matches the requested "
                "department or specialty."
            )
        )

    # ============================================================
    # 5. EXPLICIT USER SLOT SELECTION
    # ============================================================
    #
    # This branch is entered ONLY when the user has explicitly
    # selected a slot in the UI.
    #
    # The exact availability_id is validated again against the
    # database. The browser is never trusted blindly.
    #
    # No other slot is substituted.
    #

    if availability_id is not None:

        # --------------------------------------------------------
        # Safely convert availability_id
        # --------------------------------------------------------

        try:
            availability_id = int(availability_id)

        except (TypeError, ValueError):

            return _error(
                "invalid_availability_id",
                "The selected appointment slot is invalid."
            )

        # --------------------------------------------------------
        # Find the exact selected slot
        # only among suitable doctors and the selected date.
        # --------------------------------------------------------

        chosen_doctor = None
        chosen_slot = None

        for doctor in doctors:

            slots = get_available_slots(
                db,
                doctor_id=doctor["doctor_id"],
                start_date=preferred_date,
                end_date=preferred_date,
            )

            for slot in slots:

                if int(
                    slot["availability_id"]
                ) != availability_id:
                    continue

                conflict = check_appointment_conflict(
                    db,
                    availability_id
                )

                if conflict["conflict"]:

                    return _error(
                        "slot_unavailable",
                        (
                            "The selected appointment slot "
                            "is no longer available: "
                            f"{conflict['reason']}"
                        )
                    )

                chosen_doctor = doctor
                chosen_slot = slot

                break

            if chosen_slot is not None:
                break

        # --------------------------------------------------------
        # The explicitly selected slot failed validation.
        # NEVER substitute another slot.
        # --------------------------------------------------------

        if chosen_slot is None:

            return _error(
                "invalid_slot_selection",
                (
                    "The selected appointment slot is not valid "
                    "for the requested doctor, specialty, "
                    "department, or date."
                )
            )

    # ============================================================
    # 6. NORMAL REQUESTED-DATE BOOKING
    # ============================================================
    #
    # This path is used when the user has NOT selected an
    # alternative slot.
    #
    # We ONLY search the originally requested date.
    #
    # IMPORTANT:
    #
    # We NEVER automatically move to another date.
    #

    else:

        chosen_doctor = None
        chosen_slot = None

        for doctor in doctors:

            slots = get_available_slots(
                db,
                doctor_id=doctor["doctor_id"],
                start_date=preferred_date,
                end_date=preferred_date,
            )

            for slot in slots:

                conflict = check_appointment_conflict(
                    db,
                    slot["availability_id"]
                )

                if not conflict["conflict"]:

                    chosen_doctor = doctor
                    chosen_slot = slot

                    break

            if chosen_slot is not None:
                break

        # ========================================================
        # 7. REQUESTED DATE UNAVAILABLE
        # ========================================================
        #
        # THIS IS THE IMPORTANT SAFETY / UX BOUNDARY.
        #
        # If the requested date has no available slot:
        #
        #     DO NOT BOOK
        #     DO NOT CHOOSE A NEW DATE
        #     DO NOT CREATE A PROPOSAL
        #
        # Search nearby dates ONLY to PRESENT alternatives.
        #
        # The function returns immediately after finding
        # alternatives.
        #

        if chosen_slot is None:

            alternatives = []

            try:

                requested_date = (
                    preferred_date
                    if isinstance(preferred_date, date)
                    else date.fromisoformat(
                        str(preferred_date)
                    )
                )

                # Search the next 7 calendar days.
                # This is ONLY for displaying alternatives.
                # It does NOT create anything.

                for offset in range(1, 8):

                    alternative_date = (
                        requested_date
                        + timedelta(days=offset)
                    )

                    date_alternatives = []

                    for doctor in doctors:

                        slots = get_available_slots(
                            db,
                            doctor_id=doctor["doctor_id"],
                            start_date=alternative_date,
                            end_date=alternative_date,
                        )

                        conflict_free_slots = []

                        for slot in slots:

                            conflict = (
                                check_appointment_conflict(
                                    db,
                                    slot["availability_id"]
                                )
                            )

                            if not conflict["conflict"]:

                                conflict_free_slots.append(
                                    slot
                                )

                        if conflict_free_slots:

                            date_alternatives.append({
                                "date":
                                    alternative_date.isoformat(),

                                "doctor": {
                                    "doctor_id":
                                        doctor["doctor_id"],

                                    "full_name":
                                        doctor["full_name"],

                                    "specialty":
                                        doctor["specialty"],
                                },

                                "department_name":
                                    doctor["department_name"],

                                "slots":
                                    conflict_free_slots,
                            })

                    if date_alternatives:

                        alternatives.extend(
                            date_alternatives
                        )

                        # ------------------------------------------------
                        # IMPORTANT:
                        #
                        # Stop at the nearest available date.
                        # We do not search farther dates unnecessarily.
                        # ------------------------------------------------

                        break

            except (TypeError, ValueError):

                alternatives = []

            # ========================================================
            # ALTERNATIVES FOUND
            # ========================================================

            if alternatives:

                return {
                    "status":
                        "alternative_slots_available",

                    "error_type":
                        "requested_date_unavailable",

                    "message": (
                        "No conflict-free appointment is available "
                        "on the requested date. Please select one "
                        "of the available alternative slots to "
                        "continue. No appointment has been booked yet."
                    ),

                    "requested_date":
                        str(preferred_date),

                    "requires_user_selection":
                        True,

                    "alternatives":
                        alternatives,
                }

            # ========================================================
            # NO ALTERNATIVES FOUND
            # ========================================================

            return _error(
                "no_available_slot",
                (
                    "No suitable doctor has a conflict-free "
                    "open slot on the requested date, and no "
                    "nearby alternative was found."
                )
            )

    # ============================================================
    # 8. CREATE PROPOSED APPOINTMENT
    # ============================================================
    #
    # Reaching this point means:
    #
    #     - the requested date had a valid slot
    #       OR
    #
    #     - the user explicitly selected availability_id
    #
    # In either case, the exact slot has already been validated.
    #
    # create_appointment() performs the final locked conflict
    # check before insertion.
    #

    try:

        appointment = create_appointment(
            db,

            subject_id=subject_id,

            doctor_id=chosen_doctor["doctor_id"],

            department_id=chosen_doctor["department_id"],

            availability_id=chosen_slot["availability_id"],

            appointment_date=chosen_slot["slot_date"],

            start_time=chosen_slot["start_time"],

            end_time=chosen_slot["end_time"],

            reason=reason,

            resource_id=resource_id,

            created_by=created_by,
        )

    except ValueError as error:

        return _error(
            "conflict",
            str(error)
        )

    # ============================================================
    # 9. RETURN PROPOSAL
    # ============================================================

    return {
    "status": "proposed",

    "requires_human_review": True,

    "appointment":
        appointment,

    "doctor": {
        "doctor_id":
            chosen_doctor["doctor_id"],

        "full_name":
            chosen_doctor["full_name"],

        "specialty":
            chosen_doctor["specialty"],
    },

    "department_name":
        chosen_doctor["department_name"],
}