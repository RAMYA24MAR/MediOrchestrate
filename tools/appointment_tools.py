import json

from sqlalchemy import text

from tools.patient_tools import patient_exists


# ==========================================
# ACTIVE APPOINTMENT STATUSES
# ==========================================

ACTIVE_STATUSES = (
    "proposed",
    "waiting_for_approval",
    "approved",
    "confirmed",
)


# ==========================================
# PATIENT VALIDATION
# ==========================================

def validate_patient_exists(db, subject_id: int) -> bool:
    """
    Confirm that a patient exists in either:
    - the existing MIMIC patients table, or
    - the MediOrchestrate patient registry.

    This is read-only and does not modify clinical data.
    """

    return patient_exists(db, subject_id)


# ==========================================
# FIND AVAILABLE DOCTORS
# ==========================================

def find_available_doctors(
    db,
    department_name: str = None,
    specialty: str = None,
    doctor_id: int = None,
):
    """
    Return active doctors, optionally filtered by department,
    specialty (case-insensitive), and/or doctor_id.
    """

    query = """
        SELECT
            doc.doctor_id,
            doc.full_name,
            doc.specialty,
            dep.department_id,
            dep.department_name
        FROM doctors doc
        JOIN departments dep
            ON doc.department_id = dep.department_id
        WHERE doc.is_active = TRUE
    """

    params = {}

    if department_name:
        query += " AND LOWER(dep.department_name) = LOWER(:department_name)"
        params["department_name"] = department_name.strip()

    if specialty:
        query += " AND LOWER(doc.specialty) = LOWER(:specialty)"
        params["specialty"] = specialty.strip()

    if doctor_id is not None:
        query += " AND doc.doctor_id = :doctor_id"
        params["doctor_id"] = int(doctor_id)

    query += " ORDER BY doc.full_name"

    doctors = db.execute(
        text(query),
        params
    ).mappings().all()

    return [dict(row) for row in doctors]


# ==========================================
# GET AVAILABLE SLOTS
# ==========================================

def get_available_slots(
    db,
    doctor_id: int,
    start_date=None,
    end_date=None
):
    """
    Return open doctor availability slots.

    Only slots marked is_booked = FALSE are returned.
    """

    query = """
        SELECT
            availability_id,
            doctor_id,
            slot_date,
            start_time,
            end_time
        FROM doctor_availability
        WHERE doctor_id = :doctor_id
          AND is_booked = FALSE
    """

    params = {
        "doctor_id": doctor_id
    }

    if start_date:
        query += " AND slot_date >= :start_date"
        params["start_date"] = start_date

    if end_date:
        query += " AND slot_date <= :end_date"
        params["end_date"] = end_date

    query += " ORDER BY slot_date, start_time"

    slots = db.execute(
        text(query),
        params
    ).mappings().all()

    return [dict(row) for row in slots]


# ==========================================
# CHECK APPOINTMENT SLOT CONFLICT
# ==========================================

def check_appointment_conflict(
    db,
    availability_id: int
) -> dict:
    """
    Check whether an availability slot is already booked
    or already associated with a live appointment.
    """

    slot = db.execute(
        text("""
            SELECT
                availability_id,
                is_booked
            FROM doctor_availability
            WHERE availability_id = :availability_id
        """),
        {
            "availability_id": availability_id
        }
    ).mappings().first()

    if slot is None:
        return {
            "conflict": True,
            "reason": "Availability slot does not exist."
        }

    if slot["is_booked"]:
        return {
            "conflict": True,
            "reason": "Slot is already marked as booked."
        }

    existing = db.execute(
        text("""
            SELECT appointment_id
            FROM appointments
            WHERE availability_id = :availability_id
              AND status_code = ANY(:active_statuses)
        """),
        {
            "availability_id": availability_id,
            "active_statuses": list(ACTIVE_STATUSES)
        }
    ).first()

    if existing is not None:
        return {
            "conflict": True,
            "reason": "Slot already has a live appointment."
        }

    return {
        "conflict": False,
        "reason": None
    }


# ==========================================
# CHECK RESOURCE CONFLICT
# ==========================================

def check_resource_conflict(
    db,
    resource_id: int,
    appointment_date,
    start_time,
    end_time,
    exclude_appointment_id: int = None
) -> dict:
    """
    Check whether a resource is already assigned to a live
    appointment during an overlapping time period.

    exclude_appointment_id:
        Optional appointment ID to ignore when checking for
        conflicts. This is useful when checking an appointment
        against its own resource assignment.
    """

    query = """
        SELECT appointment_id
        FROM appointments
        WHERE resource_id = :resource_id
          AND appointment_date = :appointment_date
          AND status_code = ANY(:active_statuses)
          AND start_time < :end_time
          AND end_time > :start_time
    """

    params = {
        "resource_id": resource_id,
        "appointment_date": appointment_date,
        "start_time": start_time,
        "end_time": end_time,
        "active_statuses": list(ACTIVE_STATUSES)
    }

    if exclude_appointment_id is not None:
        query += """
            AND appointment_id != :exclude_appointment_id
        """

        params["exclude_appointment_id"] = exclude_appointment_id

    overlapping = db.execute(
        text(query),
        params
    ).first()

    if overlapping is not None:
        return {
            "conflict": True,
            "reason": "Resource already booked for an overlapping time."
        }

    return {
        "conflict": False,
        "reason": None
    }


# ==========================================
# WRITE APPOINTMENT-PROPOSAL AUDIT LOG
# ==========================================
# Internal helper. Called only from create_appointment(), inside the
# SAME transaction, before that function's single commit. Uses the
# audit_logs schema exactly as it exists today:
#
#   audit_id, event_time, actor, subject_id, agent_name,
#   tool_invoked, action_proposed, approval_status, final_action,
#   result, error_message
#
# There is no appointment_id column in audit_logs. The appointment
# identifier and related slot/resource identifiers are stored, in
# structured (JSON) form, inside the existing final_action TEXT
# column -- no schema change, no invented column.
#
# actor and agent_name are both set to created_by: create_appointment()
# only ever receives that one identifying string, so this does not
# fabricate a separate "responsible agent" value that was never
# actually supplied.

def _write_appointment_proposal_audit_log(
    db,
    appointment: dict,
    created_by: str,
):
    action_proposed = (
        f"Propose appointment for subject_id={appointment['subject_id']}, "
        f"doctor_id={appointment['doctor_id']}, "
        f"department_id={appointment['department_id']} on "
        f"{appointment['appointment_date']} "
        f"{appointment['start_time']}-{appointment['end_time']}"
    )

    final_action_details = json.dumps({
        "appointment_id": appointment["appointment_id"],
        "availability_id": appointment["availability_id"],
        "resource_id": appointment["resource_id"],
    })

    audit_row = db.execute(
        text("""
            INSERT INTO audit_logs
            (
                actor,
                subject_id,
                agent_name,
                tool_invoked,
                action_proposed,
                approval_status,
                final_action,
                result,
                error_message
            )
            VALUES
            (
                :actor,
                :subject_id,
                :agent_name,
                :tool_invoked,
                :action_proposed,
                :approval_status,
                :final_action,
                :result,
                :error_message
            )
            RETURNING audit_id
        """),
        {
            "actor": created_by,
            "subject_id": appointment["subject_id"],
            "agent_name": created_by,
            "tool_invoked": "create_appointment",
            "action_proposed": action_proposed,
            "approval_status": "proposed",
            "final_action": final_action_details,
            "result": "success",
            "error_message": None,
        }
    ).first()

    if audit_row is None:
        raise RuntimeError(
            "audit_logs insert did not return an audit_id for appointment proposal."
        )

    return audit_row[0]


# ==========================================
# CREATE APPOINTMENT
# ==========================================

def create_appointment(
    db,
    subject_id: int,
    doctor_id: int,
    department_id: int,
    availability_id: int,
    appointment_date,
    start_time,
    end_time,
    reason: str = None,
    resource_id: int = None,
    created_by: str = "system"
) -> dict:
    """
    Create a new appointment proposal.

    The appointment is always created with status_code = 'proposed'.

    It does not automatically approve or confirm the appointment.

    The appointment insert and its audit_logs record are written in
    the SAME transaction and committed together exactly once. If
    either write fails, both are rolled back -- a proposal is never
    considered created unless its audit record was also persisted.
    The returned dict includes "audit_logged": True only when the
    audit row genuinely exists (i.e. only on a fully successful,
    committed call -- this field is never returned as True otherwise).
    """

    if not validate_patient_exists(db, subject_id):
        raise ValueError(
            f"subject_id {subject_id} does not exist."
        )

    try:

        # ------------------------------------------
        # Lock availability row
        # ------------------------------------------

        locked_slot = db.execute(
            text("""
                SELECT
                    availability_id,
                    is_booked
                FROM doctor_availability
                WHERE availability_id = :availability_id
                FOR UPDATE
            """),
            {
                "availability_id": availability_id
            }
        ).mappings().first()

        if locked_slot is None:
            raise ValueError(
                f"availability_id {availability_id} does not exist."
            )

        # ------------------------------------------
        # Check appointment slot conflict
        # ------------------------------------------

        slot_conflict = check_appointment_conflict(
            db,
            availability_id
        )

        if slot_conflict["conflict"]:
            raise ValueError(
                f"Booking conflict: {slot_conflict['reason']}"
            )

        # ------------------------------------------
        # Check resource conflict
        # ------------------------------------------

        if resource_id is not None:

            resource_conflict = check_resource_conflict(
                db,
                resource_id,
                appointment_date,
                start_time,
                end_time
            )

            if resource_conflict["conflict"]:
                raise ValueError(
                    f"Resource conflict: {resource_conflict['reason']}"
                )

        # ------------------------------------------
        # Create appointment proposal
        # ------------------------------------------

        result = db.execute(
            text("""
                INSERT INTO appointments
                (
                    subject_id,
                    doctor_id,
                    department_id,
                    availability_id,
                    resource_id,
                    appointment_date,
                    start_time,
                    end_time,
                    reason,
                    status_code,
                    created_by
                )
                VALUES
                (
                    :subject_id,
                    :doctor_id,
                    :department_id,
                    :availability_id,
                    :resource_id,
                    :appointment_date,
                    :start_time,
                    :end_time,
                    :reason,
                    'proposed',
                    :created_by
                )
                RETURNING
                    appointment_id,
                    subject_id,
                    doctor_id,
                    department_id,
                    availability_id,
                    resource_id,
                    appointment_date,
                    start_time,
                    end_time,
                    reason,
                    status_code,
                    created_by
            """),
            {
                "subject_id": subject_id,
                "doctor_id": doctor_id,
                "department_id": department_id,
                "availability_id": availability_id,
                "resource_id": resource_id,
                "appointment_date": appointment_date,
                "start_time": start_time,
                "end_time": end_time,
                "reason": reason,
                "created_by": created_by
            }
        ).mappings().first()

        appointment = dict(result)

        # ------------------------------------------
        # Write the proposal audit record -- SAME
        # transaction, no commit yet. If this raises,
        # the except block below rolls back the
        # appointment insert above too.
        # ------------------------------------------

        _write_appointment_proposal_audit_log(
            db,
            appointment,
            created_by,
        )

        # ------------------------------------------
        # Commit ONLY after both writes succeeded
        # ------------------------------------------

        db.commit()

        appointment["audit_logged"] = True

        return appointment

    except Exception:
        db.rollback()
        raise


# ==========================================
# GET APPOINTMENT BY ID
# ==========================================

def get_appointment_by_id(
    db,
    appointment_id: int
):
    """
    Retrieve one appointment by ID.

    Returns None if the appointment does not exist.
    """

    appointment = db.execute(
        text("""
            SELECT
                appointment_id,
                subject_id,
                doctor_id,
                department_id,
                availability_id,
                resource_id,
                appointment_date,
                start_time,
                end_time,
                reason,
                status_code,
                created_by,
                requested_at,
                updated_at
            FROM appointments
            WHERE appointment_id = :appointment_id
        """),
        {
            "appointment_id": appointment_id
        }
    ).mappings().first()

    if not appointment:
        return None

    return dict(appointment)


# ==========================================
# UPDATE APPOINTMENT STATUS
# ==========================================

def update_appointment_status(
    db,
    appointment_id: int,
    new_status_code: str,
    expected_current_statuses: tuple = None
) -> dict:
    """
    Safely update an appointment's status.

    The appointment row is locked before the current status
    is checked.

    Raises ValueError when the appointment does not exist
    or when the current status is not allowed.
    """

    try:

        # ------------------------------------------
        # Lock appointment row
        # ------------------------------------------

        locked = db.execute(
            text("""
                SELECT
                    appointment_id,
                    status_code
                FROM appointments
                WHERE appointment_id = :appointment_id
                FOR UPDATE
            """),
            {
                "appointment_id": appointment_id
            }
        ).mappings().first()

        if locked is None:
            raise ValueError(
                f"appointment_id {appointment_id} does not exist."
            )

        # ------------------------------------------
        # Validate current status
        # ------------------------------------------

        if expected_current_statuses is not None:

            if locked["status_code"] not in expected_current_statuses:

                raise ValueError(
                    f"appointment_id {appointment_id} has status "
                    f"'{locked['status_code']}', expected one of "
                    f"{expected_current_statuses}."
                )

        # ------------------------------------------
        # Update status
        # ------------------------------------------

        result = db.execute(
            text("""
                UPDATE appointments
                SET
                    status_code = :new_status_code,
                    updated_at = now()
                WHERE appointment_id = :appointment_id
                RETURNING
                    appointment_id,
                    subject_id,
                    doctor_id,
                    department_id,
                    availability_id,
                    resource_id,
                    appointment_date,
                    start_time,
                    end_time,
                    reason,
                    status_code,
                    created_by,
                    requested_at,
                    updated_at
            """),
            {
                "appointment_id": appointment_id,
                "new_status_code": new_status_code
            }
        ).mappings().first()

        db.commit()

        return dict(result)

    except Exception:
        db.rollback()
        raise


# ==========================================
# UPDATE APPOINTMENT STATUS WITH APPROVAL RECORD (ATOMIC)
# ==========================================
# Combines update_appointment_status()'s lock/validate/update logic
# with an approval_requests insert (same fields as
# create_approval_record()), in ONE transaction, ONE commit.
#
# update_appointment_status() and create_approval_record() are left
# completely unchanged and still used as-is by existing callers
# (e.g. rebooking_agent.py). This is an additive alternative for
# callers (approval/rejection) where the status change must never be
# considered final unless its approval_requests audit row also
# persisted.

def update_appointment_status_with_approval_record(
    db,
    appointment_id: int,
    new_status_code: str,
    action_type: str,
    proposed_details: dict,
    requested_by: str,
    reviewed_by: str,
    requested_at,
    expected_current_statuses: tuple = None,
) -> dict:
    """
    Atomically update an appointment's status AND insert the
    corresponding approval_requests row, committed together exactly
    once.

    Raises ValueError under the same conditions as
    update_appointment_status(). If the approval_requests insert
    fails, the status change is rolled back too.
    """

    try:

        locked = db.execute(
            text("""
                SELECT appointment_id, status_code
                FROM appointments
                WHERE appointment_id = :appointment_id
                FOR UPDATE
            """),
            {"appointment_id": appointment_id}
        ).mappings().first()

        if locked is None:
            raise ValueError(
                f"appointment_id {appointment_id} does not exist."
            )

        if expected_current_statuses is not None:
            if locked["status_code"] not in expected_current_statuses:
                raise ValueError(
                    f"appointment_id {appointment_id} has status "
                    f"'{locked['status_code']}', expected one of "
                    f"{expected_current_statuses}."
                )

        result = db.execute(
            text("""
                UPDATE appointments
                SET status_code = :new_status_code,
                    updated_at = now()
                WHERE appointment_id = :appointment_id
                RETURNING
                    appointment_id, subject_id, doctor_id, department_id,
                    availability_id, resource_id, appointment_date,
                    start_time, end_time, reason, status_code,
                    created_by, requested_at, updated_at
            """),
            {
                "appointment_id": appointment_id,
                "new_status_code": new_status_code
            }
        ).mappings().first()

        updated = dict(result)

        db.execute(
            text("""
                INSERT INTO approval_requests
                (
                    appointment_id, action_type, proposed_details, status,
                    requested_by, reviewed_by, requested_at, reviewed_at
                )
                VALUES
                (
                    :appointment_id, :action_type,
                    CAST(:proposed_details AS JSONB), :status,
                    :requested_by, :reviewed_by, :requested_at, now()
                )
            """),
            {
                "appointment_id": appointment_id,
                "action_type": action_type,
                "proposed_details": json.dumps(proposed_details),
                "status": new_status_code,
                "requested_by": requested_by,
                "reviewed_by": reviewed_by,
                "requested_at": requested_at,
            }
        )

        audit_row = db.execute(
            text("""
                INSERT INTO audit_logs
                (
                    actor, subject_id, agent_name, tool_invoked,
                    action_proposed, approval_status, final_action,
                    result, error_message
                )
                VALUES
                (
                    :actor, :subject_id, :agent_name, :tool_invoked,
                    :action_proposed, :approval_status, :final_action,
                    :result, :error_message
                )
                RETURNING audit_id
            """),
            {
                "actor": reviewed_by,
                "subject_id": updated["subject_id"],
                "agent_name": "approval_agent",
                "tool_invoked": "update_appointment_status_with_approval_record",
                "action_proposed": (
                    f"{action_type} for appointment_id={appointment_id}"
                ),
                "approval_status": new_status_code,
                "final_action": json.dumps({
                    "appointment_id": appointment_id,
                    "previous_status": locked["status_code"],
                    "new_status": new_status_code,
                    "action_type": action_type,
                }),
                "result": "success",
                "error_message": None,
            }
        ).first()

        if audit_row is None:
            raise RuntimeError(
                "audit_logs insert did not return an audit_id for approval decision."
            )

        db.commit()

        updated["audit_logged"] = True
        updated["audit_id"] = audit_row[0]

        return updated

    except Exception:
        db.rollback()
        raise


# ==========================================
# UPDATE APPOINTMENT STATUS WITH AUDIT LOG (ATOMIC)
# ==========================================
# For automated/system-driven state transitions that are not a human
# approve/reject decision (e.g. rebooking's old-appointment ->
# 'rebooked' transition) and therefore do not belong in
# approval_requests (which is specifically for human review
# decisions, per its own reviewed_by/action_type fields).
#
# Combines update_appointment_status()'s lock/validate/update logic
# with an audit_logs write, in ONE transaction, ONE commit.
# update_appointment_status() itself remains unchanged and available
# for callers that do not need this guarantee.

def update_appointment_status_with_audit_log(
    db,
    appointment_id: int,
    new_status_code: str,
    actor: str,
    action_proposed: str,
    expected_current_statuses: tuple = None,
) -> dict:
    """
    Atomically update an appointment's status AND write the
    corresponding audit_logs row, committed together exactly once.

    Raises ValueError under the same conditions as
    update_appointment_status(). If the audit insert fails, the
    status change is rolled back too.
    """

    try:

        locked = db.execute(
            text("""
                SELECT appointment_id, status_code, subject_id
                FROM appointments
                WHERE appointment_id = :appointment_id
                FOR UPDATE
            """),
            {"appointment_id": appointment_id}
        ).mappings().first()

        if locked is None:
            raise ValueError(
                f"appointment_id {appointment_id} does not exist."
            )

        if expected_current_statuses is not None:
            if locked["status_code"] not in expected_current_statuses:
                raise ValueError(
                    f"appointment_id {appointment_id} has status "
                    f"'{locked['status_code']}', expected one of "
                    f"{expected_current_statuses}."
                )

        result = db.execute(
            text("""
                UPDATE appointments
                SET status_code = :new_status_code,
                    updated_at = now()
                WHERE appointment_id = :appointment_id
                RETURNING
                    appointment_id, subject_id, doctor_id, department_id,
                    availability_id, resource_id, appointment_date,
                    start_time, end_time, reason, status_code,
                    created_by, requested_at, updated_at
            """),
            {
                "appointment_id": appointment_id,
                "new_status_code": new_status_code
            }
        ).mappings().first()

        updated = dict(result)

        audit_row = db.execute(
            text("""
                INSERT INTO audit_logs
                (
                    actor, subject_id, agent_name, tool_invoked,
                    action_proposed, approval_status, final_action,
                    result, error_message
                )
                VALUES
                (
                    :actor, :subject_id, :agent_name, :tool_invoked,
                    :action_proposed, :approval_status, :final_action,
                    :result, :error_message
                )
                RETURNING audit_id
            """),
            {
                "actor": actor,
                "subject_id": updated["subject_id"],
                "agent_name": actor,
                "tool_invoked": "update_appointment_status_with_audit_log",
                "action_proposed": action_proposed,
                "approval_status": new_status_code,
                "final_action": json.dumps({
                    "appointment_id": updated["appointment_id"],
                    "previous_status": locked["status_code"],
                    "new_status": new_status_code,
                }),
                "result": "success",
                "error_message": None,
            }
        ).first()

        # Defensive integrity check: RETURNING should always yield
        # exactly one row for a plain INSERT. If it doesn't, something
        # outside this code (e.g. a rule or BEFORE INSERT trigger on
        # audit_logs) is silently suppressing the insert. Fail loudly
        # and roll back the WHOLE transaction -- including the status
        # change -- rather than returning a false "audit_logged: True".
        if audit_row is None:
            raise RuntimeError(
                "audit_logs insert did not return an audit_id -- the "
                "row was not created (a database rule or trigger may "
                "be suppressing inserts on audit_logs)."
            )

        db.commit()

        updated["audit_logged"] = True
        updated["audit_id"] = audit_row[0]

        return updated

    except Exception:
        db.rollback()
        raise


# ==========================================
# GET RESOURCE BY ID
# ==========================================

def get_resource_by_id(
    db,
    resource_id: int
):
    """
    Retrieve one resource by ID.

    Returns None if the resource does not exist.
    """

    resource = db.execute(
        text("""
            SELECT
                resource_id,
                resource_name,
                resource_type,
                department_id,
                is_available
            FROM resources
            WHERE resource_id = :resource_id
        """),
        {
            "resource_id": resource_id
        }
    ).mappings().first()

    if not resource:
        return None

    return dict(resource)


# ==========================================
# GET APPOINTMENTS FOR A PATIENT
# ==========================================

def get_appointments_for_patient(
    db,
    subject_id: int,
    statuses: tuple = None
):
    """
    List all appointments for a patient, most recent first.

    Optionally filters by appointment status.

    Returns a list of dicts.
    Returns an empty list if no appointments are found.
    """

    query = """
        SELECT
            appointment_id,
            subject_id,
            doctor_id,
            department_id,
            availability_id,
            resource_id,
            appointment_date,
            start_time,
            end_time,
            reason,
            status_code,
            created_by,
            requested_at,
            updated_at
        FROM appointments
        WHERE subject_id = :subject_id
    """

    params = {
        "subject_id": subject_id
    }

    if statuses:
        query += """
            AND status_code = ANY(:statuses)
        """

        params["statuses"] = list(statuses)

    query += """
        ORDER BY requested_at DESC
    """

    appointments = db.execute(
        text(query),
        params
    ).mappings().all()

    return [dict(row) for row in appointments]


# ==========================================
# CREATE APPROVAL RECORD (AUDIT TRAIL)
# ==========================================

def create_approval_record(
    db,
    appointment_id: int,
    action_type: str,
    status: str,
    proposed_details: dict = None,
    requested_by: str = None,
    reviewed_by: str = None,
    requested_at=None,
    reviewed_at=None,
) -> dict:
    """
    Insert one audit-trail row into the existing approval_requests
    table.

    This is a generic database/audit tool. It has no knowledge of
    approval business rules (approvable statuses, ownership checks,
    etc.) -- it simply records whatever action_type/status/details it
    is given, exactly like every other tool in this module records
    whatever it is asked to.

    proposed_details is stored as JSONB. Pass a plain dict (or None).

    requested_at/reviewed_at are optional. If omitted, the database
    default (now()) is used for requested_at, and reviewed_at is set
    to now() as well.
    """

    try:

        details_json = (
            json.dumps(proposed_details)
            if proposed_details is not None
            else None
        )

        result = db.execute(
            text("""
                INSERT INTO approval_requests
                (
                    appointment_id,
                    action_type,
                    proposed_details,
                    status,
                    requested_by,
                    reviewed_by,
                    requested_at,
                    reviewed_at
                )
                VALUES
                (
                    :appointment_id,
                    :action_type,
                    CAST(:proposed_details AS JSONB),
                    :status,
                    :requested_by,
                    :reviewed_by,
                    COALESCE(:requested_at, now()),
                    COALESCE(:reviewed_at, now())
                )
                RETURNING
                    approval_id,
                    appointment_id,
                    action_type,
                    proposed_details,
                    status,
                    requested_by,
                    reviewed_by,
                    requested_at,
                    reviewed_at
            """),
            {
                "appointment_id": appointment_id,
                "action_type": action_type,
                "proposed_details": details_json,
                "status": status,
                "requested_by": requested_by,
                "reviewed_by": reviewed_by,
                "requested_at": requested_at,
                "reviewed_at": reviewed_at,
            }
        ).mappings().first()

        db.commit()

        return dict(result)

    except Exception:
        db.rollback()
        raise


# ==========================================
# ATOMIC REBOOKING (SINGLE TRANSACTION)
# ==========================================

def rebook_appointment_atomic(
    db,
    original_appointment_id: int,
    subject_id: int,
    new_doctor_id: int,
    new_department_id: int,
    new_availability_id: int,
    new_appointment_date,
    new_start_time,
    new_end_time,
    reason: str = None,
    resource_id: int = None,
    actor: str = "rebooking_agent",
) -> dict:
    """
    Execute the complete rebooking state transition in ONE atomic transaction:
      1. Lock & validate the original appointment (exists, belongs to patient, active status).
      2. Lock & validate the replacement availability slot (exists, conflict-free).
      3. Check resource conflict if resource_id is supplied.
      4. Insert the new replacement appointment with status_code='proposed'.
      5. Insert proposal audit_logs row (RETURNING audit_id).
      6. Update the original appointment status_code='rebooked' (never deleted).
      7. Insert transition audit_logs row (RETURNING audit_id).
      8. Single db.commit() — or full db.rollback() if ANY step fails.
    """
    if not validate_patient_exists(db, subject_id):
        raise ValueError(f"subject_id {subject_id} does not exist.")

    try:
        locked_old = db.execute(
            text("""
                SELECT appointment_id, subject_id, status_code
                FROM appointments
                WHERE appointment_id = :appointment_id
                FOR UPDATE
            """),
            {"appointment_id": original_appointment_id},
        ).mappings().first()

        if locked_old is None:
            raise ValueError(
                f"appointment_id {original_appointment_id} does not exist."
            )

        if locked_old["subject_id"] != subject_id:
            raise PermissionError(
                f"Appointment {original_appointment_id} does not belong to subject_id {subject_id}."
            )

        if locked_old["status_code"] not in ACTIVE_STATUSES:
            raise ValueError(
                f"appointment_id {original_appointment_id} has status "
                f"'{locked_old['status_code']}' and cannot be rebooked."
            )

        locked_slot = db.execute(
            text("""
                SELECT availability_id, is_booked
                FROM doctor_availability
                WHERE availability_id = :availability_id
                FOR UPDATE
            """),
            {"availability_id": new_availability_id},
        ).mappings().first()

        if locked_slot is None:
            raise ValueError(
                f"availability_id {new_availability_id} does not exist."
            )

        slot_conflict = check_appointment_conflict(db, new_availability_id)
        if slot_conflict["conflict"]:
            raise ValueError(f"Booking conflict: {slot_conflict['reason']}")

        if resource_id is not None:
            res_conflict = check_resource_conflict(
                db,
                resource_id,
                new_appointment_date,
                new_start_time,
                new_end_time,
                exclude_appointment_id=original_appointment_id,
            )
            if res_conflict["conflict"]:
                raise ValueError(f"Resource conflict: {res_conflict['reason']}")

        new_row = db.execute(
            text("""
                INSERT INTO appointments (
                    subject_id, doctor_id, department_id, availability_id,
                    resource_id, appointment_date, start_time, end_time,
                    reason, status_code, created_by
                )
                VALUES (
                    :subject_id, :doctor_id, :department_id, :availability_id,
                    :resource_id, :appointment_date, :start_time, :end_time,
                    :reason, 'proposed', :created_by
                )
                RETURNING
                    appointment_id, subject_id, doctor_id, department_id,
                    availability_id, resource_id, appointment_date,
                    start_time, end_time, reason, status_code, created_by
            """),
            {
                "subject_id": subject_id,
                "doctor_id": new_doctor_id,
                "department_id": new_department_id,
                "availability_id": new_availability_id,
                "resource_id": resource_id,
                "appointment_date": new_appointment_date,
                "start_time": new_start_time,
                "end_time": new_end_time,
                "reason": reason,
                "created_by": actor,
            },
        ).mappings().first()

        new_appointment = dict(new_row)

        proposal_audit_id = _write_appointment_proposal_audit_log(
            db,
            new_appointment,
            actor,
        )

        old_row = db.execute(
            text("""
                UPDATE appointments
                SET status_code = 'rebooked',
                    updated_at = now()
                WHERE appointment_id = :appointment_id
                RETURNING
                    appointment_id, subject_id, doctor_id, department_id,
                    availability_id, resource_id, appointment_date,
                    start_time, end_time, reason, status_code,
                    created_by, requested_at, updated_at
            """),
            {"appointment_id": original_appointment_id},
        ).mappings().first()

        old_appointment = dict(old_row)

        transition_audit = db.execute(
            text("""
                INSERT INTO audit_logs (
                    actor, subject_id, agent_name, tool_invoked,
                    action_proposed, approval_status, final_action,
                    result, error_message
                )
                VALUES (
                    :actor, :subject_id, :agent_name, :tool_invoked,
                    :action_proposed, :approval_status, :final_action,
                    :result, :error_message
                )
                RETURNING audit_id
            """),
            {
                "actor": actor,
                "subject_id": subject_id,
                "agent_name": actor,
                "tool_invoked": "update_appointment_status_with_audit_log",
                "action_proposed": (
                    f"Rebook appointment {original_appointment_id} "
                    f"-> new appointment {new_appointment['appointment_id']}"
                ),
                "approval_status": "rebooked",
                "final_action": json.dumps({
                    "appointment_id": original_appointment_id,
                    "previous_status": locked_old["status_code"],
                    "new_status": "rebooked",
                    "replacement_appointment_id": new_appointment["appointment_id"],
                }),
                "result": "success",
                "error_message": None,
            },
        ).first()

        if transition_audit is None:
            raise RuntimeError(
                "audit_logs insert did not return an audit_id for rebooking transition."
            )

        db.commit()

        new_appointment["audit_logged"] = True
        new_appointment["audit_id"] = proposal_audit_id
        old_appointment["audit_logged"] = True
        old_appointment["audit_id"] = transition_audit[0]

        return {
            "old_appointment": old_appointment,
            "new_appointment": new_appointment,
        }

    except Exception:
        db.rollback()
        raise


# ==========================================
# QUERY HELPERS FOR DASHBOARD & APIs
# ==========================================

def list_appointments(
    db,
    subject_id: int = None,
    status_code: str = None,
    department_id: int = None,
    doctor_id: int = None,
    date_from=None,
    date_to=None,
    search: str = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    where = []
    params = {}

    if subject_id is not None:
        where.append("a.subject_id = :subject_id")
        params["subject_id"] = int(subject_id)
    if status_code:
        where.append("a.status_code = :status_code")
        params["status_code"] = status_code
    if department_id is not None:
        where.append("a.department_id = :department_id")
        params["department_id"] = int(department_id)
    if doctor_id is not None:
        where.append("a.doctor_id = :doctor_id")
        params["doctor_id"] = int(doctor_id)
    if date_from:
        where.append("a.appointment_date >= :date_from")
        params["date_from"] = date_from
    if date_to:
        where.append("a.appointment_date <= :date_to")
        params["date_to"] = date_to
    if search:
        where.append("""(
            CAST(a.appointment_id AS TEXT) ILIKE :search
            OR CAST(a.subject_id AS TEXT) ILIKE :search
            OR COALESCE(doc.full_name, '') ILIKE :search
            OR COALESCE(dep.department_name, '') ILIKE :search
            OR COALESCE(a.reason, '') ILIKE :search
        )""")
        params["search"] = f"%{search.strip()}%"

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    total = db.execute(
        text(f"""
            SELECT COUNT(*)
            FROM appointments a
            LEFT JOIN doctors doc ON a.doctor_id = doc.doctor_id
            LEFT JOIN departments dep ON a.department_id = dep.department_id
            {where_sql}
        """),
        params,
    ).scalar() or 0

    params["limit"] = max(1, min(int(limit), 500))
    params["offset"] = max(0, int(offset))

    rows = db.execute(
        text(f"""
            SELECT
                a.appointment_id,
                a.subject_id,
                a.doctor_id,
                doc.full_name AS doctor_name,
                doc.specialty,
                a.department_id,
                dep.department_name,
                a.availability_id,
                a.resource_id,
                r.resource_name,
                a.appointment_date,
                a.start_time,
                a.end_time,
                a.reason,
                a.status_code,
                a.created_by,
                a.requested_at,
                a.updated_at,
                pr.full_name AS patient_name
            FROM appointments a
            LEFT JOIN doctors doc ON a.doctor_id = doc.doctor_id
            LEFT JOIN departments dep ON a.department_id = dep.department_id
            LEFT JOIN resources r ON a.resource_id = r.resource_id
            LEFT JOIN patient_registry pr ON a.subject_id = pr.subject_id
            {where_sql}
            ORDER BY a.requested_at DESC, a.appointment_id DESC
            LIMIT :limit OFFSET :offset
        """),
        params,
    ).mappings().all()

    return {"total": total, "appointments": [dict(r) for r in rows]}


def list_resources_with_stats(db) -> list:
    rows = db.execute(
        text("""
            SELECT
                r.resource_id,
                r.resource_name,
                r.resource_type,
                r.department_id,
                dep.department_name,
                r.is_available,
                COUNT(a.appointment_id) FILTER (
                    WHERE a.status_code = ANY(:active_statuses)
                ) AS active_assignments
            FROM resources r
            LEFT JOIN departments dep ON r.department_id = dep.department_id
            LEFT JOIN appointments a ON a.resource_id = r.resource_id
            GROUP BY r.resource_id, dep.department_name
            ORDER BY r.resource_id
        """),
        {"active_statuses": list(ACTIVE_STATUSES)},
    ).mappings().all()
    return [dict(r) for r in rows]


def find_all_resource_conflicts(db) -> list:
    rows = db.execute(
        text("""
            SELECT
                a1.resource_id,
                r.resource_name,
                a1.appointment_date,
                a1.appointment_id AS appointment_a_id,
                a1.subject_id AS subject_a_id,
                a1.start_time AS start_a,
                a1.end_time AS end_a,
                a1.status_code AS status_a,
                a2.appointment_id AS appointment_b_id,
                a2.subject_id AS subject_b_id,
                a2.start_time AS start_b,
                a2.end_time AS end_b,
                a2.status_code AS status_b
            FROM appointments a1
            JOIN appointments a2
                ON a1.resource_id = a2.resource_id
                AND a1.appointment_date = a2.appointment_date
                AND a1.appointment_id < a2.appointment_id
                AND a1.start_time < a2.end_time
                AND a1.end_time > a2.start_time
            JOIN resources r ON r.resource_id = a1.resource_id
            WHERE a1.resource_id IS NOT NULL
              AND a1.status_code = ANY(:active_statuses)
              AND a2.status_code = ANY(:active_statuses)
            ORDER BY a1.appointment_date DESC, a1.start_time
        """),
        {"active_statuses": list(ACTIVE_STATUSES)},
    ).mappings().all()
    return [dict(r) for r in rows]


def list_audit_logs(
    db,
    actor: str = None,
    agent_name: str = None,
    approval_status: str = None,
    subject_id: int = None,
    result_filter: str = None,
    date_from=None,
    date_to=None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    where = []
    params = {}

    if actor:
        where.append("COALESCE(actor, '') ILIKE :actor")
        params["actor"] = f"%{actor.strip()}%"
    if agent_name:
        where.append("COALESCE(agent_name, '') ILIKE :agent_name")
        params["agent_name"] = f"%{agent_name.strip()}%"
    if approval_status:
        where.append("approval_status = :approval_status")
        params["approval_status"] = approval_status.strip()
    if subject_id is not None:
        where.append("subject_id = :subject_id")
        params["subject_id"] = int(subject_id)
    if result_filter:
        where.append("result = :result_filter")
        params["result_filter"] = result_filter.strip()
    if date_from:
        where.append("event_time >= :date_from")
        params["date_from"] = date_from
    if date_to:
        where.append("event_time < (CAST(:date_to AS DATE) + INTERVAL '1 day')")
        params["date_to"] = date_to

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    total = db.execute(
        text(f"SELECT COUNT(*) FROM audit_logs {where_sql}"),
        params,
    ).scalar() or 0

    params["limit"] = max(1, min(int(limit), 500))
    params["offset"] = max(0, int(offset))

    rows = db.execute(
        text(f"""
            SELECT
                audit_id, event_time, actor, subject_id, agent_name,
                tool_invoked, action_proposed, approval_status,
                final_action, result, error_message
            FROM audit_logs
            {where_sql}
            ORDER BY event_time DESC, audit_id DESC
            LIMIT :limit OFFSET :offset
        """),
        params,
    ).mappings().all()

    return {"total": total, "audit_logs": [dict(r) for r in rows]}