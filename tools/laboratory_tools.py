from sqlalchemy import text


# ==========================================
# ALL LAB EVENTS FOR A PATIENT
# ==========================================

def get_labs(db, subject_id: int):
    """
    Retrieve all lab events for a patient, most recent first.

    Returns a list of dicts (empty list if none found).
    """

    labs = db.execute(
        text("""
            SELECT
                hadm_id,
                itemid,
                charttime,
                value,
                valuenum,
                valueuom,
                ref_range_lower,
                ref_range_upper,
                flag
            FROM lab_events
            WHERE subject_id = :subject_id
            ORDER BY charttime DESC
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in labs]


# ==========================================
# LAB EVENTS WITHIN ONE ADMISSION
# ==========================================

def get_labs_by_admission(db, subject_id: int, hadm_id: int):
    """
    Retrieve all lab events for a patient, scoped to a single
    admission.

    Returns a list of dicts (empty list if none found).
    """

    labs = db.execute(
        text("""
            SELECT
                hadm_id,
                itemid,
                charttime,
                value,
                valuenum,
                valueuom,
                ref_range_lower,
                ref_range_upper,
                flag
            FROM lab_events
            WHERE subject_id = :subject_id
              AND hadm_id = :hadm_id
            ORDER BY charttime DESC
        """),
        {"subject_id": subject_id, "hadm_id": hadm_id}
    ).mappings().all()

    return [dict(row) for row in labs]


# ==========================================
# ABNORMAL LAB EVENTS ONLY
# ==========================================

def get_abnormal_labs(db, subject_id: int):
    """
    Retrieve only lab events already flagged as abnormal by the
    source data (the existing 'flag' column), most recent first.

    This does not compute or infer abnormality — it filters on
    the flag value already present in lab_events.

    Returns a list of dicts (empty list if none found).
    """

    labs = db.execute(
        text("""
            SELECT
                hadm_id,
                itemid,
                charttime,
                value,
                valuenum,
                valueuom,
                ref_range_lower,
                ref_range_upper,
                flag
            FROM lab_events
            WHERE subject_id = :subject_id
              AND flag IS NOT NULL
            ORDER BY charttime DESC
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in labs]