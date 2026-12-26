"""
MediOrchestrate API — FastAPI Backend with Server-Side Authentication & RBAC

Preserves:
- Deterministic Orchestrator & all 7 specialized agents (no duplicates)
- Human-in-the-loop approval boundary (approve/reject strictly outside INTENT_ROUTES)
- Existing REST routes & response contracts where compatible
- Root "/" serving the MediOrchestrate UI
"""

from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from auth import (
    authenticate_user,
    create_session,
    get_current_user,
    require_roles,
    revoke_session,
)
from database import get_db
from llm.ollama_client import check_ollama_health
from rag.retriever import (
    delete_document,
    get_index_status,
    list_documents,
    build_index,
    save_document,
)

from agents.approval_agent import approve_appointment, reject_appointment
from agents.booking_agent import request_appointment
from agents.history_agent import get_patient_history, summarize_patient_history_with_llm
from agents.intent_parser_agent import parse_request_to_intent
from agents.knowledge_agent import answer_knowledge_question
from agents.orchestrator_agent import handle_request
from agents.rebooking_agent import rebook_appointment
from agents.resource_conflict_agent import check_resource_availability
from agents.safety_agent import review_medication_safety

from tools.appointment_tools import (
    ACTIVE_STATUSES,
    check_appointment_conflict,
    find_all_resource_conflicts,
    find_available_doctors,
    get_appointment_by_id,
    get_available_slots,
    list_appointments,
    list_audit_logs,
    list_resources_with_stats,
)
from tools.patient_tools import (
    find_registered_patient,
    get_patient,
    list_all_patients,
    register_patient,
)


# ==========================================
# PATHS & APPLICATION SETUP
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"

app = FastAPI(
    title="MediOrchestrate API",
    description="Agentic AI Layer for Autonomous Care Coordination in Hospital Management Systems",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:5500",
        "http://127.0.0.1:5500",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if UI_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(UI_DIR)), name="static")


# Role groups
ALL_AUTH_ROLES = ("admin", "clinician", "coordinator", "staff")
CLINICAL_COORD_ROLES = ("admin", "clinician", "coordinator")
APPROVAL_ROLES = ("admin", "clinician", "coordinator")
ADMIN_ONLY = ("admin",)


# Safe global fallback error handler (never leaks stack traces or DB internals)
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "status": "error",
            "error_type": "internal_server_error",
            "message": "An unexpected server error occurred.",
        },
    )


def _public_user(user: dict) -> dict:
    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "expires_at": user.get("expires_at"),
    }


def _serialize_dates(value):
    if isinstance(value, dict):
        return {k: _serialize_dates(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_serialize_dates(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def _parse_iso_date_param(raw: Optional[str], field_name: str) -> Optional[date]:
    if raw is None or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_name}: expected YYYY-MM-DD.",
        )


# ==========================================
# PYDANTIC REQUEST MODELS
# ==========================================

class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=256)


class PatientIdentifyRequest(BaseModel):
    subject_id: Optional[int] = Field(default=None, gt=0)
    full_name: Optional[str] = Field(default=None, max_length=200)
    date_of_birth: Optional[date] = None
    phone: Optional[str] = Field(default=None, max_length=30)


class PatientRegistrationRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=200)
    date_of_birth: Optional[date] = None
    phone: Optional[str] = Field(default=None, max_length=30)
    gender: Optional[str] = Field(default=None, max_length=20)


class NaturalLanguageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    known_context: Optional[dict] = None


class ApprovalRequest(BaseModel):
    subject_id: int = Field(..., gt=0)
    # Optional for backward payload compatibility only; ignored in favor of authenticated session user.
    approved_by: Optional[str] = None


class RejectionRequest(BaseModel):
    subject_id: int = Field(..., gt=0)
    # Optional for backward payload compatibility only; ignored in favor of authenticated session user.
    rejected_by: Optional[str] = None


class DirectBookingRequest(BaseModel):
    subject_id: int = Field(..., gt=0)
    department_name: Optional[str] = Field(default=None, max_length=100)
    specialty: Optional[str] = Field(default=None, max_length=100)
    doctor_id: Optional[int] = Field(default=None, gt=0)
    preferred_date: Optional[str] = Field(default=None, max_length=20)
    availability_id: Optional[int] = Field(default=None, gt=0)
    resource_id: Optional[int] = Field(default=None, gt=0)
    reason: Optional[str] = Field(default=None, max_length=1000)


class RebookRequest(BaseModel):
    subject_id: int = Field(..., gt=0)
    department_name: Optional[str] = Field(default=None, max_length=100)
    specialty: Optional[str] = Field(default=None, max_length=100)
    preferred_date: Optional[str] = Field(default=None, max_length=20)
    availability_id: Optional[int] = Field(default=None, gt=0)
    reason: Optional[str] = Field(default=None, max_length=1000)


class ResourceConflictCheckRequest(BaseModel):
    subject_id: Optional[int] = Field(default=None, gt=0)
    appointment_id: Optional[int] = Field(default=None, gt=0)
    resource_id: Optional[int] = Field(default=None, gt=0)
    appointment_date: Optional[str] = Field(default=None, max_length=20)
    start_time: Optional[str] = Field(default=None, max_length=10)
    end_time: Optional[str] = Field(default=None, max_length=10)


class SafetyCheckRequest(BaseModel):
    subject_id: int = Field(..., gt=0)
    hadm_id: Optional[int] = Field(default=None, gt=0)


class KnowledgeAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=3, ge=1, le=10)


class KnowledgeDocumentUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=180)
    content: str = Field(..., min_length=1)
    reindex: bool = True


# ==========================================
# ROOT (SERVES UI)
# ==========================================

@app.get("/", include_in_schema=False)
def serve_ui():
    return FileResponse(UI_DIR / "index.html")


# ==========================================
# AUTHENTICATION ENDPOINTS
# ==========================================

@app.post("/auth/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = authenticate_user(db, body.username, body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    session = create_session(db, user["user_id"])
    return {
        "access_token": session["token"],
        "token_type": "bearer",
        "expires_at": session["expires_at"],
        "user": user,
    }


@app.post("/auth/logout")
def logout(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    revoke_session(db, current_user.get("_token"))
    return {"status": "logged_out", "message": "Session revoked successfully."}


@app.get("/auth/me")
def get_me(current_user: dict = Depends(get_current_user)):
    return {"user": _public_user(current_user)}


# ==========================================
# SYSTEM HEALTH
# ==========================================

@app.get("/system/health/basic")
def basic_health():
    """Minimal public liveness probe (exposes no DB, model, or patient info)."""
    return {"status": "ok", "service": "MediOrchestrate API"}


@app.get("/system/health")
def system_health(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    db_ok = False
    db_error = None
    try:
        db_ok = db.execute(text("SELECT 1")).scalar() == 1
    except Exception:
        db_error = "Database connection failed."

    ollama = check_ollama_health(timeout_seconds=3)
    rag_status = get_index_status()

    overall_ok = (
        db_ok
        and ollama.get("ollama_online", False)
        and ollama.get("llm_available", False)
        and ollama.get("embed_available", False)
        and rag_status.get("status") == "ready"
    )

    return {
        "status": "healthy" if overall_ok else "degraded",
        "components": {
            "fastapi": {"status": "online"},
            "postgresql": {
                "status": "online" if db_ok else "offline",
                "error": db_error,
            },
            "ollama": {
                "status": "online" if ollama.get("ollama_online") else "offline",
                "error": ollama.get("error"),
            },
            "llm_model": {
                "model": ollama.get("llm_model"),
                "status": "available" if ollama.get("llm_available") else "unavailable",
            },
            "embedding_model": {
                "model": ollama.get("embed_model"),
                "status": "available" if ollama.get("embed_available") else "unavailable",
            },
            "rag_index": rag_status,
        },
    }


# ==========================================
# DASHBOARD SUMMARY (LIVE DB COUNTS ONLY)
# ==========================================

@app.get("/dashboard/summary")
def dashboard_summary(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    mimic_patients = db.execute(text("SELECT COUNT(*) FROM patients")).scalar() or 0
    registered_patients = 0
    try:
        registered_patients = db.execute(text("SELECT COUNT(*) FROM patient_registry")).scalar() or 0
    except Exception:
        db.rollback()

    today_str = date.today().isoformat()
    appointments_today = db.execute(
        text("SELECT COUNT(*) FROM appointments WHERE appointment_date = :today"),
        {"today": today_str},
    ).scalar() or 0

    status_rows = db.execute(
        text("SELECT status_code, COUNT(*) AS cnt FROM appointments GROUP BY status_code")
    ).mappings().all()
    by_status = {row["status_code"]: row["cnt"] for row in status_rows}

    pending_proposals = (
        by_status.get("proposed", 0) + by_status.get("waiting_for_approval", 0)
    )
    approved_count = by_status.get("approved", 0)
    rejected_count = by_status.get("rejected", 0)
    rebooked_count = by_status.get("rebooked", 0)
    total_appointments = sum(by_status.values())

    conflicts = find_all_resource_conflicts(db)
    recent_audit = list_audit_logs(db, limit=8)["audit_logs"]
    recent_pending = list_appointments(db, status_code="proposed", limit=5)["appointments"]

    alerts = []
    if pending_proposals > 0:
        alerts.append({
            "severity": "warning",
            "type": "pending_approvals",
            "message": f"{pending_proposals} appointment proposal(s) awaiting human review.",
        })
    if conflicts:
        alerts.append({
            "severity": "danger",
            "type": "resource_conflicts",
            "message": f"{len(conflicts)} overlapping hospital resource conflict(s) detected.",
        })

    return _serialize_dates({
        "counts": {
            "total_patients": mimic_patients + registered_patients,
            "mimic_patients": mimic_patients,
            "registered_patients": registered_patients,
            "total_appointments": total_appointments,
            "appointments_today": appointments_today,
            "pending_proposals": pending_proposals,
            "approved_appointments": approved_count,
            "rejected_appointments": rejected_count,
            "rebooked_appointments": rebooked_count,
            "resource_conflicts": len(conflicts),
        },
        "appointments_by_status": by_status,
        "alerts": alerts,
        "pending_approvals_preview": recent_pending,
        "recent_activity": recent_audit,
        "date": today_str,
    })


# ==========================================
# REFERENCE / DISCOVERY ENDPOINTS
# ==========================================

@app.get("/departments")
def get_departments(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        text(
            """
            SELECT department_id, department_name, description
            FROM departments
            ORDER BY department_name
            """
        )
    ).mappings().all()
    return {"departments": [dict(r) for r in rows]}


@app.get("/doctors")
def get_doctors(
    department_name: Optional[str] = Query(default=None),
    specialty: Optional[str] = Query(default=None),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    doctors = find_available_doctors(
        db,
        department_name=department_name,
        specialty=specialty,
    )
    return {"count": len(doctors), "doctors": doctors}


@app.get("/availability")
def get_availability(
    department_name: Optional[str] = Query(default=None),
    doctor_id: Optional[int] = Query(default=None, gt=0),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    include_conflicts: bool = Query(default=False),
    limit: int = Query(default=120, ge=1, le=500),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    start_d = _parse_iso_date_param(date_from, "date_from")
    end_d = _parse_iso_date_param(date_to, "date_to")

    doctors = find_available_doctors(
        db,
        department_name=department_name,
        doctor_id=doctor_id,
    )

    slots_out = []
    for doc in doctors:
        slots = get_available_slots(
            db,
            doctor_id=doc["doctor_id"],
            start_date=start_d,
            end_date=end_d,
        )
        for slot in slots:
            conflict = check_appointment_conflict(db, slot["availability_id"])
            if conflict["conflict"] and not include_conflicts:
                continue
            slots_out.append({
                "availability_id": slot["availability_id"],
                "doctor_id": doc["doctor_id"],
                "doctor_name": doc["full_name"],
                "specialty": doc["specialty"],
                "department_id": doc["department_id"],
                "department_name": doc["department_name"],
                "slot_date": slot["slot_date"],
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
                "has_conflict": conflict["conflict"],
                "conflict_reason": conflict["reason"],
            })
            if len(slots_out) >= limit:
                break
        if len(slots_out) >= limit:
            break

    slots_out.sort(key=lambda s: (str(s["slot_date"]), str(s["start_time"]), s["doctor_name"]))
    return _serialize_dates({"count": len(slots_out), "slots": slots_out})


# ==========================================
# PATIENTS
# ==========================================

@app.get("/patients")
def get_patients(
    search: Optional[str] = Query(default=None),
    patient_type: Optional[str] = Query(default="all"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    return list_all_patients(
        db,
        search=search,
        patient_type=patient_type,
        limit=limit,
        offset=offset,
    )


@app.get("/patients/{subject_id}")
def get_single_patient(
    subject_id: int,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    if subject_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subject_id.")
    patient = get_patient(db, subject_id)
    if patient is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")
    return _serialize_dates({"patient": patient})


@app.post("/patients/identify")
def identify_patient(
    body: PatientIdentifyRequest,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    if body.subject_id is not None:
        patient = get_patient(db, body.subject_id)
        if patient is None:
            return {
                "status": "not_found",
                "message": "Patient not found.",
                "patient": None,
            }
        return _serialize_dates({
            "status": "identified",
            "message": "Patient identified successfully.",
            "patient": patient,
        })

    # Never treat a name alone as sufficient identity verification.
    if body.phone or (body.full_name and body.date_of_birth):
        patient = find_registered_patient(
            db,
            full_name=body.full_name or "",
            date_of_birth=body.date_of_birth,
            phone=body.phone,
        )
        if patient:
            return _serialize_dates({
                "status": "identified",
                "message": "Existing registered patient identified.",
                "patient": patient,
            })

    return {
        "status": "needs_registration",
        "message": (
            "No existing patient could be verified from the supplied details. "
            "Provide a patient ID, phone number, or full name together with date of birth."
        ),
        "patient": None,
    }


@app.post("/patients/register")
def register_new_patient(
    body: PatientRegistrationRequest,
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    try:
        result = register_patient(
            db,
            full_name=body.full_name,
            date_of_birth=body.date_of_birth,
            phone=body.phone,
            gender=body.gender,
            registered_by=current_user["username"],
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))

    patient = result["patient"]
    if result["created"]:
        return _serialize_dates({
            "status": "registered",
            "message": "New patient registered successfully.",
            "patient": patient,
        })

    return _serialize_dates({
        "status": "already_exists",
        "message": "An existing patient matched the supplied details.",
        "patient": patient,
    })


# ==========================================
# CLINICAL HISTORY
# ==========================================

@app.get("/patients/{subject_id}/medical-history")
def get_medical_history(
    subject_id: int,
    include_ai_summary: bool = Query(default=False),
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    if subject_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subject_id.")

    history = get_patient_history(db, subject_id)
    if history is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")

    if include_ai_summary:
        history["ai_summary"] = summarize_patient_history_with_llm(history)

    return _serialize_dates(history)


@app.get("/agents/history/{subject_id}")
def history_agent(
    subject_id: int,
    include_ai_summary: bool = Query(default=False),
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    if subject_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subject_id.")

    history = get_patient_history(db, subject_id)
    if history is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found.")

    if include_ai_summary:
        history["ai_summary"] = summarize_patient_history_with_llm(history)

    return _serialize_dates({
        "agent": "Clinical History Agent",
        "subject_id": subject_id,
        "history": history,
    })


# ==========================================
# APPOINTMENTS & REBOOKING
# ==========================================

@app.get("/appointments")
def get_appointments(
    subject_id: Optional[int] = Query(default=None, gt=0),
    status_code: Optional[str] = Query(default=None),
    department_id: Optional[int] = Query(default=None, gt=0),
    doctor_id: Optional[int] = Query(default=None, gt=0),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    active_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    start_d = _parse_iso_date_param(date_from, "date_from")
    end_d = _parse_iso_date_param(date_to, "date_to")

    data = list_appointments(
        db,
        subject_id=subject_id,
        status_code=status_code if not active_only else None,
        department_id=department_id,
        doctor_id=doctor_id,
        date_from=start_d,
        date_to=end_d,
        search=search,
        limit=limit,
        offset=offset,
    )
    if active_only:
        filtered = [a for a in data["appointments"] if a["status_code"] in ACTIVE_STATUSES]
        data = {"total": len(filtered), "appointments": filtered}

    return _serialize_dates(data)


@app.get("/appointments/{appointment_id}")
def get_appointment_detail(
    appointment_id: int,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    if appointment_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid appointment_id.")

    row = db.execute(
        text(
            """
            SELECT
                a.*,
                doc.full_name AS doctor_name,
                doc.specialty,
                dep.department_name,
                r.resource_name,
                pr.full_name AS patient_name
            FROM appointments a
            LEFT JOIN doctors doc ON a.doctor_id = doc.doctor_id
            LEFT JOIN departments dep ON a.department_id = dep.department_id
            LEFT JOIN resources r ON a.resource_id = r.resource_id
            LEFT JOIN patient_registry pr ON a.subject_id = pr.subject_id
            WHERE a.appointment_id = :appointment_id
            """
        ),
        {"appointment_id": appointment_id},
    ).mappings().first()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    approvals = db.execute(
        text(
            """
            SELECT approval_id, appointment_id, action_type, proposed_details,
                   status, requested_by, reviewed_by, requested_at, reviewed_at
            FROM approval_requests
            WHERE appointment_id = :appointment_id
            ORDER BY requested_at DESC, approval_id DESC
            """
        ),
        {"appointment_id": appointment_id},
    ).mappings().all()

    return _serialize_dates({
        "appointment": dict(row),
        "approval_history": [dict(r) for r in approvals],
    })


@app.post("/appointments/book")
def book_appointment_direct(
    body: DirectBookingRequest,
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    result = request_appointment(
        db,
        subject_id=body.subject_id,
        department_name=body.department_name,
        specialty=body.specialty,
        preferred_date=body.preferred_date,
        reason=body.reason,
        resource_id=body.resource_id,
        created_by=current_user["username"],
        availability_id=body.availability_id,
        doctor_id=body.doctor_id,
    )
    return _serialize_dates(result)


@app.get("/appointments/{appointment_id}/rebook-options")
def get_rebook_options(
    appointment_id: int,
    department_name: Optional[str] = Query(default=None),
    specialty: Optional[str] = Query(default=None),
    preferred_date: Optional[str] = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    original = get_appointment_by_id(db, appointment_id)
    if original is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found.")

    if original["status_code"] not in ACTIVE_STATUSES:
        return _serialize_dates({
            "status": "not_rebookable",
            "message": f"Appointment {appointment_id} has status '{original['status_code']}' and cannot be rebooked.",
            "options": [],
        })

    start_d = _parse_iso_date_param(preferred_date, "preferred_date") or date.today()
    if department_name or specialty:
        doctors = find_available_doctors(db, department_name=department_name, specialty=specialty)
    else:
        doctors = find_available_doctors(db, doctor_id=original["doctor_id"])

    options = []
    for doc in doctors:
        slots = get_available_slots(db, doctor_id=doc["doctor_id"], start_date=start_d)
        for slot in slots:
            if slot["availability_id"] == original.get("availability_id"):
                continue
            conflict = check_appointment_conflict(db, slot["availability_id"])
            if conflict["conflict"]:
                continue
            options.append({
                "availability_id": slot["availability_id"],
                "doctor_id": doc["doctor_id"],
                "doctor_name": doc["full_name"],
                "specialty": doc["specialty"],
                "department_id": doc["department_id"],
                "department_name": doc["department_name"],
                "slot_date": slot["slot_date"],
                "start_time": slot["start_time"],
                "end_time": slot["end_time"],
            })
            if len(options) >= limit:
                break
        if len(options) >= limit:
            break

    options.sort(key=lambda o: (str(o["slot_date"]), str(o["start_time"]), o["doctor_name"]))
    return _serialize_dates({
        "status": "ok",
        "original_appointment": original,
        "count": len(options),
        "options": options,
    })


@app.post("/appointments/{appointment_id}/rebook")
def rebook_appointment_endpoint(
    appointment_id: int,
    body: RebookRequest,
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    if appointment_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid appointment_id.")

    result = rebook_appointment(
        db,
        subject_id=body.subject_id,
        appointment_id=appointment_id,
        department_name=body.department_name,
        specialty=body.specialty,
        preferred_date=body.preferred_date,
        reason=body.reason,
        created_by=current_user["username"],
        availability_id=body.availability_id,
    )
    return _serialize_dates(result)


# ==========================================
# HUMAN APPROVAL WORKFLOW (ISOLATED FROM LLM)
# ==========================================
# Actor identity is ALWAYS derived from the authenticated session user.
# Never trusted from client request body or LLM output.
# Never registered in INTENT_ROUTES.

@app.get("/approvals")
def list_approvals(
    status_filter: Optional[str] = Query(default="all", alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    pending = []
    history = []

    if status_filter in ("all", "pending", "proposed", "waiting_for_approval"):
        rows = db.execute(
            text(
                """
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
                    pr.full_name AS patient_name
                FROM appointments a
                LEFT JOIN doctors doc ON a.doctor_id = doc.doctor_id
                LEFT JOIN departments dep ON a.department_id = dep.department_id
                LEFT JOIN resources r ON a.resource_id = r.resource_id
                LEFT JOIN patient_registry pr ON a.subject_id = pr.subject_id
                WHERE a.status_code IN ('proposed', 'waiting_for_approval')
                ORDER BY a.requested_at DESC, a.appointment_id DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        ).mappings().all()
        pending = [dict(r) for r in rows]

    if status_filter in ("all", "history", "approved", "rejected"):
        q = """
            SELECT
                ar.approval_id,
                ar.appointment_id,
                ar.action_type,
                ar.proposed_details,
                ar.status,
                ar.requested_by,
                ar.reviewed_by,
                ar.requested_at,
                ar.reviewed_at,
                a.subject_id,
                a.appointment_date,
                a.start_time,
                a.end_time,
                doc.full_name AS doctor_name,
                dep.department_name
            FROM approval_requests ar
            LEFT JOIN appointments a ON ar.appointment_id = a.appointment_id
            LEFT JOIN doctors doc ON a.doctor_id = doc.doctor_id
            LEFT JOIN departments dep ON a.department_id = dep.department_id
        """
        params = {"limit": limit}
        if status_filter in ("approved", "rejected"):
            q += " WHERE ar.status = :status_filter"
            params["status_filter"] = status_filter
        q += " ORDER BY ar.reviewed_at DESC NULLS LAST, ar.approval_id DESC LIMIT :limit"
        history = [dict(r) for r in db.execute(text(q), params).mappings().all()]

    return _serialize_dates({
        "pending_count": len(pending),
        "pending": pending,
        "history_count": len(history),
        "history": history,
    })


@app.post("/appointments/{appointment_id}/approve")
def approve_appointment_endpoint(
    appointment_id: int,
    body: ApprovalRequest,
    current_user: dict = Depends(require_roles(APPROVAL_ROLES)),
    db: Session = Depends(get_db),
):
    if appointment_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid appointment_id.")

    result = approve_appointment(
        db,
        subject_id=body.subject_id,
        appointment_id=appointment_id,
        approved_by=current_user["username"],
    )
    return _serialize_dates(result)


@app.post("/appointments/{appointment_id}/reject")
def reject_appointment_endpoint(
    appointment_id: int,
    body: RejectionRequest,
    current_user: dict = Depends(require_roles(APPROVAL_ROLES)),
    db: Session = Depends(get_db),
):
    if appointment_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid appointment_id.")

    result = reject_appointment(
        db,
        subject_id=body.subject_id,
        appointment_id=appointment_id,
        rejected_by=current_user["username"],
    )
    return _serialize_dates(result)


# ==========================================
# RESOURCE MANAGEMENT & CONFLICTS
# ==========================================

@app.get("/resources")
def get_resources(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    resources = list_resources_with_stats(db)
    return {"count": len(resources), "resources": resources}


@app.get("/resources/conflicts")
def get_resource_conflicts(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    conflicts = find_all_resource_conflicts(db)
    return _serialize_dates({"count": len(conflicts), "conflicts": conflicts})


@app.post("/resources/check-conflict")
def check_resource_conflict_endpoint(
    body: ResourceConflictCheckRequest,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    appt_date = _parse_iso_date_param(body.appointment_date, "appointment_date")
    result = check_resource_availability(
        db,
        subject_id=body.subject_id,
        appointment_id=body.appointment_id,
        resource_id=body.resource_id,
        appointment_date=appt_date,
        start_time=body.start_time,
        end_time=body.end_time,
    )
    return _serialize_dates(result)


# ==========================================
# PRESCRIPTION SAFETY & CARE COORDINATION
# ==========================================

@app.get("/agents/safety/{subject_id}")
def safety_agent_get(
    subject_id: int,
    hadm_id: Optional[int] = Query(default=None, gt=0),
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    if subject_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subject_id.")
    return _serialize_dates(review_medication_safety(db, subject_id, hadm_id=hadm_id))


@app.post("/safety/check")
def safety_check_post(
    body: SafetyCheckRequest,
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    return _serialize_dates(review_medication_safety(db, body.subject_id, hadm_id=body.hadm_id))


@app.post("/care-coordination/{subject_id}")
def care_coordination_endpoint(
    subject_id: int,
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    if subject_id <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid subject_id.")
    result = handle_request(
        db,
        intent="care_coordination",
        subject_id=subject_id,
    )
    return _serialize_dates(result)


# ==========================================
# KNOWLEDGE BASE & RAG
# ==========================================

@app.post("/knowledge/ask")
def knowledge_ask(
    body: KnowledgeAskRequest,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
):
    return answer_knowledge_question(body.question, top_k=body.top_k)


@app.get("/knowledge/documents")
def knowledge_documents(
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
):
    return {
        "index_status": get_index_status(),
        "documents": list_documents(),
    }


@app.post("/knowledge/documents")
def upload_knowledge_document(
    body: KnowledgeDocumentUploadRequest,
    current_user: dict = Depends(require_roles(ADMIN_ONLY)),
):
    try:
        outcome = save_document(
            filename=body.filename,
            content=body.content.encode("utf-8"),
            reindex=body.reindex,
        )
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    return {"status": "uploaded", **outcome}


@app.delete("/knowledge/documents/{filename}")
def remove_knowledge_document(
    filename: str,
    current_user: dict = Depends(require_roles(ADMIN_ONLY)),
):
    try:
        outcome = delete_document(filename=filename, reindex=True)
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except FileNotFoundError as err:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(err))
    return {"status": "deleted", **outcome}


@app.post("/knowledge/reindex")
def reindex_knowledge(
    current_user: dict = Depends(require_roles(ADMIN_ONLY)),
):
    return build_index()


# ==========================================
# AUDIT LOGS (STRICTLY READ-ONLY)
# ==========================================

@app.get("/audit-logs")
def get_audit_logs_endpoint(
    actor: Optional[str] = Query(default=None),
    agent_name: Optional[str] = Query(default=None),
    approval_status: Optional[str] = Query(default=None),
    subject_id: Optional[int] = Query(default=None, gt=0),
    result: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(require_roles(CLINICAL_COORD_ROLES)),
    db: Session = Depends(get_db),
):
    start_d = _parse_iso_date_param(date_from, "date_from")
    end_d = _parse_iso_date_param(date_to, "date_to")

    data = list_audit_logs(
        db,
        actor=actor,
        agent_name=agent_name,
        approval_status=approval_status,
        subject_id=subject_id,
        result_filter=result,
        date_from=start_d,
        date_to=end_d,
        limit=limit,
        offset=offset,
    )
    return _serialize_dates(data)


# ==========================================
# NATURAL-LANGUAGE ORCHESTRATOR ENDPOINT
# ==========================================

@app.post("/requests")
def submit_request(
    body: NaturalLanguageRequest,
    current_user: dict = Depends(require_roles(ALL_AUTH_ROLES)),
    db: Session = Depends(get_db),
):
    parsed = parse_request_to_intent(body.text)

    params = dict(parsed.get("params", {}))
    known_context = body.known_context or {}

    # Never allow client/LLM to spoof actor identity
    params.pop("created_by", None)

    known_subject_id = known_context.get("subject_id")
    if known_subject_id is not None:
        try:
            known_subject_id = int(known_subject_id)
            if known_subject_id <= 0:
                raise ValueError("non-positive")
        except (TypeError, ValueError):
            return {
                "status": "invalid_patient_id",
                "message": "The supplied patient ID is invalid.",
            }
        params.setdefault("subject_id", known_subject_id)

    selected_availability_id = known_context.get("selected_availability_id")
    if selected_availability_id is not None:
        try:
            selected_availability_id = int(selected_availability_id)
            if selected_availability_id <= 0:
                raise ValueError("non-positive")
        except (TypeError, ValueError):
            return {
                "status": "invalid_availability_id",
                "message": "The selected appointment slot is invalid.",
            }
        params.setdefault("availability_id", selected_availability_id)

    selected_date = known_context.get("selected_date")
    if selected_date is not None:
        if not isinstance(selected_date, str) or not selected_date.strip():
            return {
                "status": "invalid_appointment_date",
                "message": "The selected appointment date is invalid.",
            }
        try:
            date.fromisoformat(selected_date.strip())
        except ValueError:
            return {
                "status": "invalid_appointment_date",
                "message": "The selected appointment date must use YYYY-MM-DD format.",
            }
        params["preferred_date"] = selected_date.strip()

    if parsed["status"] != "parsed":
        if (
            parsed.get("status") == "needs_patient_identification"
            and params.get("subject_id") is not None
        ):
            parsed = {
                "status": "parsed",
                "intent": parsed.get("intent"),
                "params": params,
            }
        else:
            if parsed.get("status") == "needs_patient_identification":
                return {
                    **parsed,
                    "patient_identification_required": True,
                }
            return parsed

    patient_scoped_intents = {
        "book_appointment",
        "rebook_appointment",
        "clinical_history",
        "prescription_safety",
        "care_coordination",
    }

    if parsed["intent"] in patient_scoped_intents:
        if params.get("subject_id") is None:
            return {
                "status": "needs_patient_identification",
                "intent": parsed["intent"],
                "params": params,
                "patient_identification_required": True,
                "message": (
                    "Please identify an existing patient or register a new patient "
                    "before continuing."
                ),
            }

        try:
            patient = get_patient(db, int(params["subject_id"]))
        except Exception:
            return {
                "status": "patient_lookup_error",
                "message": "Unable to verify patient record right now.",
            }

        if patient is None:
            return {
                "status": "patient_not_found",
                "intent": parsed["intent"],
                "params": params,
                "patient_identification_required": True,
                "message": f"Patient {params['subject_id']} could not be found.",
            }

    # Always stamp authenticated username server-side on mutating workflows
    if parsed["intent"] in ("book_appointment", "rebook_appointment"):
        params["created_by"] = current_user["username"]

    # Enforce RBAC on clinical/mutating natural-language intents
    if parsed["intent"] in (
        "book_appointment",
        "rebook_appointment",
        "clinical_history",
        "prescription_safety",
        "care_coordination",
    ) and current_user["role"] not in CLINICAL_COORD_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions for this workflow.",
        )

    return _serialize_dates(
        handle_request(
            db,
            intent=parsed["intent"],
            **params,
        )
    )
