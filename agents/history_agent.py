from tools.patient_tools import get_patient, get_admissions, get_diagnoses, get_procedures
from tools.medication_tools import get_prescriptions
from tools.laboratory_tools import get_labs
from llm.ollama_client import generate


def get_patient_history(db, subject_id: int):
    """
    Retrieve structured clinical history from PostgreSQL.

    Preserves the existing dict contract (patient, admissions, diagnoses,
    procedures, prescriptions, lab_events) and adds summary_stats plus
    data_availability so missing records are clearly distinguished from
    recorded facts. Never invents clinical history or diagnoses.
    """

    patient = get_patient(db, subject_id)

    if not patient:
        return None

    admissions = get_admissions(db, subject_id)
    diagnoses = get_diagnoses(db, subject_id)
    procedures = get_procedures(db, subject_id)
    prescriptions = get_prescriptions(db, subject_id)
    labs = get_labs(db, subject_id)

    abnormal_lab_count = sum(1 for lab in labs if lab.get("flag") is not None)

    missing_sections = []
    if not admissions:
        missing_sections.append("admissions")
    if not diagnoses:
        missing_sections.append("diagnoses")
    if not procedures:
        missing_sections.append("procedures")
    if not prescriptions:
        missing_sections.append("prescriptions")
    if not labs:
        missing_sections.append("lab_events")

    source_label = (
        "MediOrchestrate operational patient registry"
        if patient.get("patient_type") == "registered"
        else "MIMIC-IV deidentified clinical dataset"
    )

    return {
        "patient": patient,
        "admissions": admissions,
        "diagnoses": diagnoses,
        "procedures": procedures,
        "prescriptions": prescriptions,
        "lab_events": labs,
        "summary_stats": {
            "admissions_count": len(admissions),
            "diagnoses_count": len(diagnoses),
            "procedures_count": len(procedures),
            "prescriptions_count": len(prescriptions),
            "lab_events_count": len(labs),
            "abnormal_lab_count": abnormal_lab_count,
        },
        "data_availability": {
            "patient_source": source_label,
            "missing_sections": missing_sections,
            "note": (
                "No clinical records found in: " + ", ".join(missing_sections) + "."
                if missing_sections
                else "All supported clinical history sections contain recorded entries."
            ),
        },
    }


def summarize_patient_history_with_llm(history: dict) -> dict:
    """
    Generate a concise, grounded pre-appointment summary using ONLY the
    retrieved database history. Clearly separated from recorded facts.
    """
    if not history or not history.get("patient"):
        return {
            "status": "unavailable",
            "summary": None,
            "message": "No patient history available to summarize.",
        }

    stats = history.get("summary_stats", {})
    top_dx = [
        f"{d.get('long_title') or d.get('icd_code')} (hadm {d.get('hadm_id')})"
        for d in (history.get("diagnoses") or [])[:10]
    ]
    top_rx = [
        f"{r.get('drug')} {r.get('dose_val_rx') or ''} {r.get('dose_unit_rx') or ''}".strip()
        for r in (history.get("prescriptions") or [])[:10]
    ]
    top_proc = [
        f"ICD {p.get('icd_code')} ({p.get('chartdate')})"
        for p in (history.get("procedures") or [])[:8]
    ]
    missing = history.get("data_availability", {}).get("missing_sections", [])

    if not top_dx and not top_rx and not top_proc and stats.get("admissions_count", 0) == 0:
        return {
            "status": "no_clinical_records",
            "summary": (
                "No recorded admissions, diagnoses, procedures, prescriptions, or "
                "lab events exist for this patient in the connected database."
            ),
            "disclaimer": "Generated deterministically from database availability check.",
        }

    facts_text = (
        f"Admissions: {stats.get('admissions_count', 0)}\n"
        f"Diagnoses (up to 10 shown of {stats.get('diagnoses_count', 0)}): {top_dx}\n"
        f"Procedures (up to 8 shown of {stats.get('procedures_count', 0)}): {top_proc}\n"
        f"Prescriptions (up to 10 shown of {stats.get('prescriptions_count', 0)}): {top_rx}\n"
        f"Lab events: {stats.get('lab_events_count', 0)} "
        f"({stats.get('abnormal_lab_count', 0)} flagged abnormal)\n"
        f"Missing sections: {missing}"
    )

    system_prompt = (
        "You summarize structured hospital records for authorized staff before an appointment. "
        "Use ONLY the facts provided. Do NOT invent diagnoses, allergies, medications, or dates. "
        "Clearly mention any missing sections. Keep it concise (3-5 bullet points or short sentences)."
    )

    gen = generate(
        prompt=f"Summarize these recorded facts for a clinician:\n{facts_text}",
        system=system_prompt,
    )

    if gen.get("status") != "ok":
        return {
            "status": "llm_unavailable",
            "summary": None,
            "message": gen.get("message", "Local LLM unavailable for summary."),
        }

    return {
        "status": "summarized",
        "summary": gen["text"],
        "disclaimer": (
            "AI-generated summary based ONLY on retrieved records. "
            "Verify against the recorded facts before clinical decisions."
        ),
    }
