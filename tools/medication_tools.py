from sqlalchemy import text


# ==========================================
# ALL PRESCRIPTIONS FOR A PATIENT
# ==========================================

def get_prescriptions(db, subject_id: int):
    """
    Retrieve all prescriptions for a patient, most recently
    started first.

    Returns a list of dicts (empty list if none found).
    """

    prescriptions = db.execute(
        text("""
            SELECT
                hadm_id,
                drug,
                prod_strength,
                dose_val_rx,
                dose_unit_rx,
                starttime,
                stoptime,
                route
            FROM prescriptions
            WHERE subject_id = :subject_id
            ORDER BY starttime DESC
        """),
        {"subject_id": subject_id}
    ).mappings().all()

    return [dict(row) for row in prescriptions]


# ==========================================
# PRESCRIPTIONS WITHIN ONE ADMISSION
# ==========================================

def get_prescriptions_by_admission(db, subject_id: int, hadm_id: int):
    """
    Retrieve all prescriptions for a patient, scoped to a single
    admission. Useful for checking medication conflicts within
    one hospital stay rather than across a patient's full history.

    Returns a list of dicts (empty list if none found).
    """

    prescriptions = db.execute(
        text("""
            SELECT
                hadm_id,
                drug,
                prod_strength,
                dose_val_rx,
                dose_unit_rx,
                starttime,
                stoptime,
                route
            FROM prescriptions
            WHERE subject_id = :subject_id
              AND hadm_id = :hadm_id
            ORDER BY starttime DESC
        """),
        {"subject_id": subject_id, "hadm_id": hadm_id}
    ).mappings().all()

    return [dict(row) for row in prescriptions]