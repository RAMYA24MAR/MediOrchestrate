from tools.appointment_tools import validate_patient_exists
from tools.medication_tools import get_prescriptions, get_prescriptions_by_admission
from tools.laboratory_tools import get_abnormal_labs


DISCLAIMER = (
    "This is a decision-support output only. It does not diagnose any "
    "condition and does not authorize, change, or stop any medication. "
    "All flags require human clinical review."
)

# A small, explicitly non-exhaustive reference list of well-established
# drug-drug interaction pairs, used only to check against drugs already
# present in the patient's own retrieved prescription records. This is
# general pharmacological reference knowledge, not patient-specific
# information — no patient fact is invented by using it.
KNOWN_INTERACTING_PAIRS = [
    ("warfarin", "aspirin"),
    ("warfarin", "ibuprofen"),
    ("warfarin", "heparin"),
    ("ondansetron", "tramadol"),
    ("lisinopril", "spironolactone"),
    ("metformin", "contrast"),
]


def _error(error_type: str, message: str) -> dict:
    return {
        "status": "error",
        "error_type": error_type,
        "message": message,
    }


def _ranges_overlap(start_a, stop_a, start_b, stop_b) -> bool:
    """
    Interval overlap check. A missing (None) start/stop is treated as
    open-ended (still ongoing / no known start), which is the safer
    assumption for a safety check.
    """

    if start_a is None or start_b is None:
        return True

    stop_a_effective = stop_a if stop_a is not None else start_a
    stop_b_effective = stop_b if stop_b is not None else start_b

    return start_a <= stop_b_effective and start_b <= stop_a_effective


def _find_duplicate_therapy(prescriptions: list) -> list:
    """
    Group retrieved prescriptions by normalized drug name and flag
    any pair with overlapping active date ranges.
    """

    by_drug = {}
    for rx in prescriptions:
        drug_name = (rx.get("drug") or "").strip().lower()
        if not drug_name:
            continue
        by_drug.setdefault(drug_name, []).append(rx)

    flags = []

    for drug_name, entries in by_drug.items():
        if len(entries) < 2:
            continue

        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                a, b = entries[i], entries[j]
                if _ranges_overlap(
                    a.get("starttime"), a.get("stoptime"),
                    b.get("starttime"), b.get("stoptime")
                ):
                    flags.append({
                        "type": "duplicate_therapy",
                        "severity": "moderate",
                        "source": "prescriptions table (overlapping active period rule)",
                        "description": (
                            f"Drug '{drug_name}' appears in more than one "
                            f"prescription with overlapping active periods."
                        ),
                        "recommendation": "Refer to clinician/pharmacist to confirm intentional duplication vs. duplicate order.",
                        "evidence": {"drug": drug_name, "prescriptions": [a, b]},
                    })

    return flags


def _find_interaction_flags(prescriptions: list) -> list:
    """
    Check the patient's own retrieved prescriptions against the static
    KNOWN_INTERACTING_PAIRS reference list, only flagging a pair if
    both drugs are actually present with overlapping active periods.
    """

    flags = []

    for drug_a, drug_b in KNOWN_INTERACTING_PAIRS:
        matches_a = [rx for rx in prescriptions if drug_a in (rx.get("drug") or "").lower()]
        matches_b = [rx for rx in prescriptions if drug_b in (rx.get("drug") or "").lower()]

        if not matches_a or not matches_b:
            continue

        for rx_a in matches_a:
            for rx_b in matches_b:
                if _ranges_overlap(
                    rx_a.get("starttime"), rx_a.get("stoptime"),
                    rx_b.get("starttime"), rx_b.get("stoptime")
                ):
                    flags.append({
                        "type": "known_interaction",
                        "severity": "high",
                        "source": "MediOrchestrate static drug-interaction reference list + prescriptions table",
                        "description": (
                            f"Retrieved prescriptions include both a "
                            f"'{drug_a}'-type and '{drug_b}'-type medication "
                            f"with overlapping active periods, a combination "
                            f"in the known-interaction reference list."
                        ),
                        "recommendation": "Refer promptly to an authorized clinician or pharmacist for interaction review.",
                        "evidence": {
                            "pair": [drug_a, drug_b],
                            "prescriptions": [rx_a, rx_b],
                        },
                    })

    return flags


def review_medication_safety(db, subject_id: int, hadm_id: int = None) -> dict:
    """
    Deterministic, inspectable medication-safety review.

    Returns a dict with status="reviewed" containing the exact retrieved
    facts used and any resulting safety flags (each with cited evidence),
    or status="error" for an unknown patient.

    Never prescribes, changes, or stops medication. Never invents a
    medication, lab value, diagnosis, or allergy. Every flag is derived
    solely from data returned by the shared tools.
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
    # 2. Retrieve prescriptions (scoped to admission if given)
    # -----------------------------

    if hadm_id is not None:
        prescriptions = get_prescriptions_by_admission(db, subject_id, hadm_id)
    else:
        prescriptions = get_prescriptions(db, subject_id)

    # -----------------------------
    # 3. Retrieve abnormal labs (scoped to admission if given)
    # -----------------------------

    abnormal_labs = get_abnormal_labs(db, subject_id)

    if hadm_id is not None:
        abnormal_labs = [lab for lab in abnormal_labs if lab.get("hadm_id") == hadm_id]

    # -----------------------------
    # 4. Apply deterministic rule checks
    # -----------------------------

    safety_flags = []
    safety_flags.extend(_find_duplicate_therapy(prescriptions))
    safety_flags.extend(_find_interaction_flags(prescriptions))

    if abnormal_labs:
        safety_flags.append({
            "type": "abnormal_labs_present",
            "severity": "info",
            "source": "lab_events table (source 'flag' column)",
            "description": (
                f"{len(abnormal_labs)} lab result(s) are flagged abnormal "
                f"in the retrieved records for this patient during the "
                f"reviewed period. No specific drug-lab correlation is "
                f"inferred here — flagged for human review alongside the "
                f"medication list."
            ),
            "recommendation": "Clinician should review abnormal lab trends alongside current medications.",
            "evidence": {"abnormal_labs": abnormal_labs[:50], "total_abnormal_labs": len(abnormal_labs)},
        })

    missing_information = [
        "Patient allergy records are not present in the connected database schema.",
        "Automated weight/renal-adjusted dosage reference ranges are not configured.",
        "Drug-interaction checking uses a limited static reference list (not an exhaustive clinical formulary).",
    ]
    if not prescriptions:
        missing_information.append("No prescription records were found for this patient.")
    if not abnormal_labs:
        missing_information.append("No abnormal-flagged lab records were found (normal labs may still require clinical context).")

    # -----------------------------
    # 5. Return retrieved facts distinctly from flags
    # -----------------------------

    return {
        "status": "reviewed",
        "subject_id": subject_id,
        "hadm_id": hadm_id,
        "retrieved_facts": {
            "prescriptions_reviewed": prescriptions,
            "abnormal_labs_reviewed": abnormal_labs,
        },
        "checks_performed": [
            "duplicate_therapy_overlap",
            "known_interaction_reference_pairs",
            "abnormal_lab_flag_presence",
        ],
        "missing_information": missing_information,
        "safety_flags": safety_flags,
        "requires_human_review": len(safety_flags) > 0,
        "disclaimer": DISCLAIMER,
    }