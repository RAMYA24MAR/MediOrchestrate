import json

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError


# ==========================================
# PATIENT DEMOGRAPHICS
# ==========================================

def get_patient(db, subject_id: int):
    """
    Retrieve a patient from either:
    1. The existing MIMIC patients table
    2. The MediOrchestrate operational patient registry

    Returns a dict, or None if the patient does not exist.
    """

    # ------------------------------------------
    # 1. Check existing MIMIC patient
    # ------------------------------------------
    patient = db.execute(
        text("""
            SELECT
                subject_id,
                gender,
                anchor_age,
                anchor_year,
                anchor_year_group,
                dod
            FROM patients
            WHERE subject_id = :subject_id
        """),
        {"subject_id": subject_id}
    ).mappings().first()

    if patient:
        return dict(patient)

    # ------------------------------------------
    # 2. Check newly registered patient
    # ------------------------------------------
    try:
        registered_patient = db.execute(
            text("""
                SELECT
                    subject_id,
                    full_name,
                    date_of_birth,
                    phone,
                    gender,
                    created_at
                FROM patient_registry
                WHERE subject_id = :subject_id
            """),
            {"subject_id": subject_id}
        ).mappings().first()

        if registered_patient:
            return {
                "subject_id": registered_patient["subject_id"],
                "full_name": registered_patient["full_name"],
                "date_of_birth": registered_patient["date_of_birth"],
                "phone": registered_patient["phone"],
                "gender": registered_patient["gender"],
                "created_at": registered_patient["created_at"],
                "patient_type": "registered"
            }

    except SQLAlchemyError:
        # Allows the application to continue working even if
        # patient_registry has not been created yet.
        pass

    return None


def patient_exists(db, subject_id: int) -> bool:
    """
    Check whether a patient exists in either the MIMIC
    patients table or the MediOrchestrate patient registry.
    """

    return get_patient(db, subject_id) is not None


# ==========================================
# REGISTERED PATIENT SEARCH
# ==========================================

def find_registered_patient(
    db,
    full_name: str,
    date_of_birth=None,
    phone: str = None
):
    """
    Find an existing operational patient.

    Matching priority:
    1. phone
    2. full_name + date_of_birth

    Returns a patient dict or None.
    """

    if phone:
        patient = db.execute(
            text("""
                SELECT
                    subject_id,
                    full_name,
                    date_of_birth,
                    phone,
                    gender,
                    created_at
                FROM patient_registry
                WHERE phone = :phone
                LIMIT 1
            """),
            {"phone": phone}
        ).mappings().first()

        if patient:
            return dict(patient)

    if full_name and date_of_birth:
        patient = db.execute(
            text("""
                SELECT
                    subject_id,
                    full_name,
                    date_of_birth,
                    phone,
                    gender,
                    created_at
                FROM patient_registry
                WHERE LOWER(full_name) = LOWER(:full_name)
                  AND date_of_birth = :date_of_birth
                LIMIT 1
            """),
            {
                "full_name": full_name,
                "date_of_birth": date_of_birth
            }
        ).mappings().first()

        if patient:
            return dict(patient)

    return None


# ==========================================
# PATIENT REGISTRATION
# ==========================================

def register_patient(
    db,
    full_name: str,
    date_of_birth=None,
    phone: str = None,
    gender: str = None,
    registered_by: str = "patient_registration_api",
):
    """
    Register a new operational patient.

    The database generates the unique subject_id.
    The application/LLM must NEVER generate the ID.

    The patient INSERT and its audit_logs record are written in the
    SAME transaction and committed together exactly once.
    """
    clean_name = (full_name or "").strip()
    if not clean_name:
        raise ValueError("full_name is required.")
    clean_phone = phone.strip() if isinstance(phone, str) and phone.strip() else None
    clean_gender = gender.strip() if isinstance(gender, str) and gender.strip() else None

    existing = find_registered_patient(
        db,
        full_name=clean_name,
        date_of_birth=date_of_birth,
        phone=clean_phone,
    )

    if existing:
        return {
            "created": False,
            "patient": existing
        }

    try:
        patient = db.execute(
            text("""
                INSERT INTO patient_registry (
                    full_name,
                    date_of_birth,
                    phone,
                    gender
                )
                VALUES (
                    :full_name,
                    :date_of_birth,
                    :phone,
                    :gender
                )
                RETURNING
                    subject_id,
                    full_name,
                    date_of_birth,
                    phone,
                    gender,
                    created_at
            """),
            {
                "full_name": clean_name,
                "date_of_birth": date_of_birth,
                "phone": clean_phone,
                "gender": clean_gender,
            }
        ).mappings().first()

        patient = dict(patient)
        patient["patient_type"] = "registered"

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
                "actor": registered_by,
                "subject_id": patient["subject_id"],
                "agent_name": registered_by,
                "tool_invoked": "register_patient",
                "action_proposed": f"Register new patient subject_id={patient['subject_id']}",
                "approval_status": "registered",
                "final_action": json.dumps({
                    "subject_id": patient["subject_id"],
                }),
                "result": "success",
                "error_message": None,
            }
        ).first()

        if audit_row is None:
            raise RuntimeError(
                "audit_logs insert did not return an audit_id for patient registration."
            )

        db.commit()

        patient["audit_logged"] = True
        patient["audit_id"] = audit_row[0]

        return {
            "created": True,
            "patient": patient
        }

    except Exception:
        db.rollback()
        raise


def list_all_patients(
    db,
    search: str = None,
    patient_type: str = None,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """
    Unified, paginated patient listing spanning BOTH the operational
    patient_registry (newly registered patients) and the MIMIC patients table.
    """
    search_term = f"%{search.strip()}%" if search and search.strip() else None
    type_filter = (patient_type or "all").strip().lower()

    reg_rows = []
    mimic_rows = []

    if type_filter in ("all", "registered"):
        try:
            q = """
                SELECT
                    subject_id,
                    full_name,
                    date_of_birth,
                    phone,
                    gender,
                    created_at
                FROM patient_registry
            """
            p = {}
            if search_term:
                q += """
                    WHERE CAST(subject_id AS TEXT) ILIKE :s
                       OR COALESCE(full_name, '') ILIKE :s
                       OR COALESCE(phone, '') ILIKE :s
                """
                p["s"] = search_term
            q += " ORDER BY created_at DESC, subject_id DESC"
            for r in db.execute(text(q), p).mappings().all():
                reg_rows.append({
                    "subject_id": r["subject_id"],
                    "full_name": r["full_name"],
                    "date_of_birth": str(r["date_of_birth"]) if r["date_of_birth"] else None,
                    "phone": r["phone"],
                    "gender": r["gender"],
                    "anchor_age": None,
                    "anchor_year": None,
                    "anchor_year_group": None,
                    "dod": None,
                    "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                    "patient_type": "registered",
                })
        except SQLAlchemyError:
            db.rollback()

    if type_filter in ("all", "mimic"):
        q = """
            SELECT
                subject_id,
                gender,
                anchor_age,
                anchor_year,
                anchor_year_group,
                dod
            FROM patients
        """
        p = {}
        if search_term:
            q += " WHERE CAST(subject_id AS TEXT) ILIKE :s OR COALESCE(gender, '') ILIKE :s"
            p["s"] = search_term
        q += " ORDER BY subject_id"
        for r in db.execute(text(q), p).mappings().all():
            mimic_rows.append({
                "subject_id": r["subject_id"],
                "full_name": None,
                "date_of_birth": None,
                "phone": None,
                "gender": r["gender"],
                "anchor_age": r["anchor_age"],
                "anchor_year": r["anchor_year"],
                "anchor_year_group": r["anchor_year_group"],
                "dod": str(r["dod"]) if r["dod"] else None,
                "created_at": None,
                "patient_type": "mimic",
            })

    combined = reg_rows + mimic_rows
    total = len(combined)
    lim = max(1, min(int(limit), 500))
    off = max(0, int(offset))
    page = combined[off: off + lim]

    return {
        "total": total,
        "count": len(page),
        "registered_count": len(reg_rows),
        "mimic_count": len(mimic_rows),
        "patients": page,
    }


# ==========================================
# ADMISSIONS
# ==========================================

def get_admissions(db, subject_id: int):
    """
    Retrieve all admissions for a patient, most recent first.

    Returns a list of dicts (empty list if none found).
    """

    admissions = db.execute(
        text("""
            SELECT
                hadm_id,
                admittime,
                dischtime,
                admission_type,
                admission_location,
                discharge_location,
                hospital_expire_flag
            FROM admissions
            WHERE subject_id = :subject_id
            ORDER BY admittime DESC
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in admissions]


# ==========================================
# DIAGNOSES
# ==========================================

def get_diagnoses(db, subject_id: int):
    """
    Retrieve all diagnoses for a patient, joined against the
    diagnosis dictionary for a human-readable description.

    Returns a list of dicts (empty list if none found).
    """

    diagnoses = db.execute(
        text("""
            SELECT
                d.hadm_id,
                d.seq_num,
                d.icd_code,
                d.icd_version,
                dd.long_title
            FROM diagnoses d
            LEFT JOIN diagnosis_dictionary dd
                ON d.icd_code = dd.icd_code
                AND d.icd_version = dd.icd_version
            WHERE d.subject_id = :subject_id
            ORDER BY d.hadm_id, d.seq_num
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in diagnoses]


# ==========================================
# PROCEDURES
# ==========================================

def get_procedures(db, subject_id: int):
    """
    Retrieve all procedures for a patient, most recent first.

    Returns a list of dicts (empty list if none found).
    """

    procedures = db.execute(
        text("""
            SELECT
                hadm_id,
                seq_num,
                chartdate,
                icd_code,
                icd_version
            FROM procedures
            WHERE subject_id = :subject_id
            ORDER BY chartdate DESC
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in procedures]