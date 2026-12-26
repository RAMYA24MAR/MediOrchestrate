from tools.appointment_tools import (
    validate_patient_exists,
    get_appointment_by_id,
    get_resource_by_id,
    check_resource_conflict,
    list_resources_with_stats,
)


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def _find_alternative_resources(
    db,
    excluded_resource_id: int,
    resource_type: str,
    appointment_date,
    start_time,
    end_time,
) -> list:
    alternatives = []
    for candidate in list_resources_with_stats(db):
        if candidate["resource_id"] == excluded_resource_id:
            continue
        if not candidate["is_available"]:
            continue
        if candidate["resource_type"] != resource_type:
            continue
        c = check_resource_conflict(
            db,
            resource_id=candidate["resource_id"],
            appointment_date=appointment_date,
            start_time=start_time,
            end_time=end_time,
        )
        if not c["conflict"]:
            alternatives.append({
                "resource_id": candidate["resource_id"],
                "resource_name": candidate["resource_name"],
                "resource_type": candidate["resource_type"],
                "department_name": candidate["department_name"],
            })
    return alternatives


def check_resource_availability(
    db,
    subject_id: int = None,
    appointment_id: int = None,
    resource_id: int = None,
    appointment_date=None,
    start_time=None,
    end_time=None,
) -> dict:
    """
    Deterministic, read-only resource-conflict check.

    Mode 1:
        Pass appointment_id (and subject_id for ownership check) to check the
        resource assigned to an existing appointment.

    Mode 2:
        Pass resource_id, appointment_date, start_time, and end_time to check
        whether a hospital resource is available (subject_id optional).

    Never writes to the database.
    """

    # ==========================================
    # 1. Validate patient when supplied
    # ==========================================

    if subject_id is not None and not validate_patient_exists(db, subject_id):
        return _error(
            "patient_not_found",
            f"No patient found with subject_id {subject_id}."
        )

    # ==========================================
    # 2. Validate request mode
    # ==========================================

    if appointment_id is None and (
        resource_id is None
        or appointment_date is None
        or start_time is None
        or end_time is None
    ):
        return _error(
            "invalid_request",
            "Provide either appointment_id, or resource_id together "
            "with appointment_date, start_time, and end_time."
        )

    exclude_appointment_id = None

    # ==========================================
    # 3. Existing appointment mode
    # ==========================================

    if appointment_id is not None:

        appointment = get_appointment_by_id(
            db,
            appointment_id
        )

        if appointment is None:
            return _error(
                "appointment_not_found",
                f"No appointment found with appointment_id {appointment_id}."
            )

        if subject_id is not None and appointment["subject_id"] != subject_id:
            return _error(
                "wrong_patient",
                f"Appointment {appointment_id} does not belong "
                f"to subject_id {subject_id}."
            )

        # Appointment has no resource
        if appointment["resource_id"] is None:
            return {
                "status": "checked",
                "resource_assigned": False,
                "message": (
                    f"Appointment {appointment_id} "
                    "has no resource assigned."
                ),
                "appointment_id": appointment_id,
            }

        resource_id = appointment["resource_id"]
        appointment_date = appointment["appointment_date"]
        start_time = appointment["start_time"]
        end_time = appointment["end_time"]

        # Don't count the appointment itself as a conflict
        exclude_appointment_id = appointment_id

    # ==========================================
    # 4. Validate resource
    # ==========================================

    resource = get_resource_by_id(
        db,
        resource_id
    )

    if resource is None:
        return _error(
            "resource_not_found",
            f"No resource found with resource_id {resource_id}."
        )

    # ==========================================
    # 5. Check resource availability
    # ==========================================

    if not resource["is_available"]:
        alternatives = _find_alternative_resources(
            db,
            excluded_resource_id=resource_id,
            resource_type=resource["resource_type"],
            appointment_date=appointment_date,
            start_time=start_time,
            end_time=end_time,
        ) if (appointment_date and start_time and end_time) else []
        return {
            "status": "checked",
            "resource": resource,
            "conflict": True,
            "reason": (
                f"Resource '{resource['resource_name']}' "
                "is marked unavailable."
            ),
            "alternatives": alternatives,
            "appointment_id": appointment_id,
        }

    # ==========================================
    # 6. Check overlapping appointments
    # ==========================================

    conflict_result = check_resource_conflict(
        db,
        resource_id=resource_id,
        appointment_date=appointment_date,
        start_time=start_time,
        end_time=end_time,
        exclude_appointment_id=exclude_appointment_id,
    )

    alternatives = []
    if conflict_result["conflict"]:
        alternatives = _find_alternative_resources(
            db,
            excluded_resource_id=resource_id,
            resource_type=resource["resource_type"],
            appointment_date=appointment_date,
            start_time=start_time,
            end_time=end_time,
        )

    # ==========================================
    # 7. Return result
    # ==========================================

    return {
        "status": "checked",
        "resource": resource,
        "conflict": conflict_result["conflict"],
        "reason": conflict_result["reason"],
        "alternatives": alternatives,
        "appointment_id": appointment_id,
    }