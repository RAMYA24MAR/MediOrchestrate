# MediOrchestrate

**An Agentic AI Layer for Autonomous Care Coordination in Hospital Management Systems**

MediOrchestrate is a multi-agent AI orchestration layer built on top of an existing Hospital Management System (HMS) data model. Instead of replacing hospital systems or letting a language model directly mutate clinical records, MediOrchestrate pairs local LLM natural-language understanding (Ollama + Llama 3.1) and semantic RAG (`nomic-embed-text`) with deterministic Python agents, shared PostgreSQL tools, server-enforced RBAC, audit logging, and an isolated human-in-the-loop approval boundary.

> **Scope & Safety Disclaimer:** MediOrchestrate is an academic/demonstration care-coordination layer using synthetic operational schedules and deidentified MIMIC-IV reference data. It does not diagnose patients, prescribe or alter medications, or replace professional clinical judgment.

---

## 1. Problem Statement & Core Principles

Hospital care coordination spans disconnected workflows—patient verification, medical history lookup, doctor scheduling, resource allocation, prescription safety checks, rescheduling, and policy lookup. Navigating these manually across separate HMS screens is slow and error-prone.

MediOrchestrate addresses this through a single conversational and operational console governed by strict architectural boundaries:

- **LLM (`llama3.1`)**: Natural-language intent extraction, dynamic workflow planning proposals, and context-bound summaries—never direct SQL or database writes.
- **Embeddings (`nomic-embed-text`) & RAG**: Semantic retrieval over local hospital policy and procedure documents.
- **Deterministic Orchestrator**: Enforces required parameters, execution order, and safety contracts.
- **Seven Specialized Agents + Shared Tools**: Execute validated, transaction-safe PostgreSQL operations.
- **Human Approval Boundary**: Appointment approvals and rejections live strictly outside `INTENT_ROUTES` and require authenticated human action.
- **Audit Trail**: Patient registrations, appointment proposals, approvals/rejections, and rebookings are persisted atomically with `audit_logs` / `approval_requests`.

---

## 2. System Architecture

```mermaid
flowchart TD
    User["Authorized Staff (Browser UI / API Client)"] --> FastAPI["FastAPI Backend (main.py + auth.py RBAC)"]
    FastAPI -->|"/requests"| Parser["Intent Parser Agent (Ollama llama3.1, temp=0, json_mode)"]
    Parser --> Orch["Deterministic Orchestrator (orchestrator_agent.py)"]
    Orch --> Planner["Planner Agent (LLM proposal + deterministic fallback)"]
    Orch --> Ctx["ExecutionContext (shared request trace & outputs)"]

    Orch --> Hist["Clinical History Agent"]
    Orch --> Book["Booking Agent"]
    Orch --> Safe["Prescription Safety Agent"]
    Orch --> Rebook["Rebooking Agent"]
    Orch --> Res["Resource Conflict Agent"]
    Orch --> Coord["Care Coordination Agent"]
    Orch --> Know["Knowledge Agent"]

    Know --> RAG["RAG Retriever (rag/retriever.py + knowledge_index.json)"]
    RAG --> Embed["Ollama nomic-embed-text"]

    Hist & Book & Safe & Rebook & Res & Coord --> Tools["Shared Tools Layer (tools/*.py)"]
    Tools --> PG[("PostgreSQL (Clinical + Operational + Auth + Audit)")]

    FastAPI -->|"/appointments/{id}/approve & /reject (outside Orchestrator)"| Approval["Approval Agent (Human-in-the-Loop)"]
    Approval --> Tools
```

### End-to-End Natural-Language Workflow

```mermaid
sequenceDiagram
    participant U as Staff User
    participant API as FastAPI (/requests)
    participant IP as Intent Parser (Llama 3.1)
    participant OR as Orchestrator
    participant AG as Specialized Agent(s)
    participant DB as PostgreSQL
    participant AP as Approval Agent (/approve or /reject)

    U->>API: Natural-language request + Bearer token
    API->>IP: Extract intent, params, evidence, temporal expr
    IP-->>API: Structured JSON (or clarification / needs_patient_identification)
    API->>OR: handle_request(intent, validated params)
    OR->>AG: Execute deterministic / validated plan
    AG->>DB: Validated query / atomic proposal + audit_logs
    DB-->>API: Proposal / summary / alternatives
    API-->>U: Structured result + ExecutionContext trace
    U->>AP: Explicit human Approve / Reject click (with confirmation)
    AP->>DB: Atomic status update + approval_requests + audit_logs
```

---

## 3. Specialized Agents & Shared Components

### Seven Specialized Agents

| Agent | Module | Responsibility |
|---|---|---|
| **Clinical History Agent** | `agents/history_agent.py` | Retrieves admissions, diagnoses, procedures, prescriptions, and lab events; reports `summary_stats` and `data_availability` (missing sections); optional grounded Llama 3.1 summary. |
| **Booking Agent** | `agents/booking_agent.py` | Validates patient, department (case-insensitive), future/valid dates, doctors, and real slots; returns `alternative_slots_available` when requested date is full (requires explicit selection); creates `proposed` appointments only. |
| **Prescription Safety Agent** | `agents/safety_agent.py` | Rule-based decision support checking duplicate overlapping therapies, static known-interaction pairs, and abnormal-flagged labs; explicitly reports `missing_information` (allergies, renal/weight dosing). |
| **Rebooking Agent** | `agents/rebooking_agent.py` | Validates ownership and active status; locates replacement slots (or returns alternatives); executes `rebook_appointment_atomic()` in one transaction—creating the new `proposed` appointment, marking the original `rebooked` (never deleted), and auditing both. |
| **Resource Conflict Agent** | `agents/resource_conflict_agent.py` | Checks `resources.is_available` and overlapping active appointments for a resource/time window; suggests legitimate free alternatives of the same `resource_type`. |
| **Care Coordination Agent** | `agents/coordination_agent.py` | Consumes Clinical History + Prescription Safety outputs and patient appointments to produce structured coordination observations and human-review flags. |
| **Knowledge Agent** | `agents/knowledge_agent.py` | Queries `rag/retriever.py` (`nomic-embed-text` cosine similarity, `MIN_RELEVANCE_SCORE = 0.5`) and generates strictly context-bound answers with source citations, or returns `no_relevant_context` without calling the LLM. |

### Shared Architecture Components (Not Additional Agents)

- **Intent Parser (`agents/intent_parser_agent.py`)**: Uses Llama 3.1 (`temperature=0`, `json_mode=True`) with strict evidence-substring grounding and dynamic temporal resolution (`today`, `tomorrow`, `next Monday`, `end_of_month`, `nth_weekday_of_month`, etc.) using `APP_TIMEZONE` and past-date rejection.
- **Planner (`agents/planner_agent.py`)**: Proposes an ordered agent list (`temperature=0`, `json_mode=True`); validated and constrained by the Orchestrator with deterministic fallback.
- **Deterministic Orchestrator (`agents/orchestrator_agent.py`)**: Central router (`INTENT_ROUTES`) managing parameter validation, multi-agent pipelines (`book_appointment -> Resource Conflict Agent`, `care_coordination -> History -> Safety -> Care Coordination`), and `ExecutionContext`.
- **Approval Agent (`agents/approval_agent.py`)**: Deterministic `approve_appointment()` and `reject_appointment()` workflows—strictly excluded from `INTENT_ROUTES` and reachable only via explicit human REST endpoints.

---

## 4. Database Architecture

PostgreSQL stores both clinical reference data (read-only) and operational scheduling/governance tables.

```mermaid
erDiagram
    patients ||--o{ admissions : "subject_id"
    patients ||--o{ diagnoses : "subject_id"
    patients ||--o{ procedures : "subject_id"
    patients ||--o{ prescriptions : "subject_id"
    patients ||--o{ lab_events : "subject_id"
    diagnosis_dictionary ||--o{ diagnoses : "icd_code + icd_version"

    departments ||--o{ doctors : "department_id"
    departments ||--o{ resources : "department_id"
    doctors ||--o{ doctor_availability : "doctor_id"
    appointment_status ||--o{ appointments : "status_code"
    doctors ||--o{ appointments : "doctor_id"
    departments ||--o{ appointments : "department_id"
    doctor_availability ||--o{ appointments : "availability_id"
    resources ||--o{ appointments : "resource_id"
    appointments ||--o{ approval_requests : "appointment_id"

    users ||--o{ user_sessions : "user_id"
```

- **Patient ID separation:** MIMIC-IV `patients` retain their original `subject_id`s, while newly registered operational patients are stored in `patient_registry` with IDs generated by PostgreSQL sequence `mediorchestrate_patient_id_seq` (starting at `100,000,000`).
- **Audit tables:** `approval_requests` records human approve/reject decisions; `audit_logs` records operational events (`register_patient`, `create_appointment`, `update_appointment_status_with_approval_record`, `update_appointment_status_with_audit_log`) verified with `RETURNING audit_id`.

---

## 5. Technology Stack

- **Backend:** Python 3.10+, FastAPI, SQLAlchemy 2.x, Pydantic v2, Uvicorn, `psycopg2-binary`, `python-dotenv`
- **Database:** PostgreSQL 17 (clinical + operational + auth/session tables)
- **Local AI:** Ollama (`llama3.1` for NLU/planning/RAG generation, `nomic-embed-text` for 768-dim embeddings)
- **RAG Storage:** Local JSON vector index (`rag/index/knowledge_index.json`) with NumPy cosine similarity and SHA-256 staleness tracking
- **Frontend:** Vanilla HTML5, CSS3 (`ui/styles.css`), ES6+ JavaScript (`ui/app.js`, `ui/modules_clinical.js`, `ui/modules_ops.js`) — zero external CDN dependencies
- **Testing:** Pytest + FastAPI `TestClient` against isolated cloned database `mediorchestrate_test`

---

## 6. Project Structure

```text
MediOrchestrate/
├── agents/
│   ├── approval_agent.py          # Human approve/reject workflow (isolated from LLM)
│   ├── booking_agent.py           # New appointment proposals & alternative slots
│   ├── coordination_agent.py      # Multi-agent care coordination summary
│   ├── diagnostic_rebook.py       # Standalone manual diagnostic script (not imported)
│   ├── execution_context.py       # Per-request execution trace & shared outputs
│   ├── history_agent.py           # Clinical history retrieval + optional grounded summary
│   ├── intent_parser_agent.py     # Llama 3.1 NLU + evidence grounding + temporal parser
│   ├── knowledge_agent.py         # Context-bound RAG Q&A
│   ├── orchestrator_agent.py      # Deterministic router & multi-agent coordinator
│   ├── planner_agent.py           # LLM plan proposer + deterministic fallback
│   ├── rebooking_agent.py         # Atomic rescheduling workflow
│   ├── resource_conflict_agent.py # Resource availability & alternative suggestions
│   └── safety_agent.py            # Rule-based medication & lab safety flags
├── tools/
│   ├── appointment_tools.py       # Doctors, slots, conflicts, atomic create/rebook/approve, audit
│   ├── laboratory_tools.py        # Lab & abnormal-lab queries
│   ├── medication_tools.py        # Prescription queries
│   └── patient_tools.py           # Unified patient lookup, registry, atomic registration
├── llm/
│   └── ollama_client.py           # Local Ollama /api/generate, /api/embeddings, health check
├── rag/
│   ├── knowledge/                 # Markdown knowledge corpus (5 documents)
│   ├── index/knowledge_index.json # Generated 768-dim embedding index
│   └── retriever.py               # Document chunking, atomic indexing, cosine retrieval
├── schema/
│   └── operational_schema.sql     # Operational, registry, audit, and auth DDL
├── scripts/
│   ├── extend_patient_registry.py # Patient registry migration helper
│   ├── seed_upcoming_availability.py # Idempotent 21-day upcoming slot seeder
│   └── ...                        # MIMIC-IV inspection & loading utilities
├── tests/                         # Pytest suite (48 tests across 9 test modules)
├── ui/
│   ├── index.html                 # Unified 15-module SPA shell + login screen
│   ├── styles.css                 # Healthcare SaaS design system & responsive breakpoints
│   ├── app.js                     # Auth client, session handling, Dashboard, router
│   ├── modules_clinical.js        # AI Assistant, Patients, History, Safety, Coordination
│   └── modules_ops.js             # Appointments, Booking, Rebooking, Approvals, Resources, KB, Audit, Status, Settings
├── auth.py                        # PBKDF2-HMAC-SHA256 hashing, Bearer sessions, RBAC
├── database.py                    # SQLAlchemy engine & SessionLocal
├── main.py                        # FastAPI app (37 unique routes) & static UI mount
├── create_operational_schema.py   # Applies operational_schema.sql
├── seed_operational_data.py       # Seeds departments, doctors, resources, baseline slots
├── .env.example                   # Environment template (placeholders only)
└── requirements.txt               # Python dependencies
```

---

## 7. Local Setup & Startup Instructions

### Prerequisites
- Python `3.10+`
- PostgreSQL `14+` (tested with PostgreSQL 17)
- [Ollama](https://ollama.com/) installed locally

### Step 1: Virtual Environment & Dependencies
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables
Copy `.env.example` to `.env` and set strong, unique values (never commit `.env`):
```powershell
Copy-Item .env.example .env
```
Required variables in `.env`:
- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`
- `OLLAMA_BASE_URL` (default `http://localhost:11434`), `OLLAMA_MODEL=llama3.1`, `OLLAMA_EMBED_MODEL=nomic-embed-text`
- `APP_ENV=development`, `APP_TIMEZONE=Asia/Kolkata`, `SESSION_TTL_HOURS=12`
- `ADMIN_USERNAME` / `ADMIN_PASSWORD`, `CLINICIAN_USERNAME` / `CLINICIAN_PASSWORD`, `COORDINATOR_USERNAME` / `COORDINATOR_PASSWORD` (minimum 12 characters; weak or placeholder passwords are rejected by `auth.py`)

### Step 3: Pull & Run Ollama Models
```powershell
ollama pull llama3.1
ollama pull nomic-embed-text
ollama serve
```

### Step 4: Initialize PostgreSQL Schema, Seed Data & Staff Users
Ensure your PostgreSQL database (matching `DB_NAME` in `.env`) exists and MIMIC-IV reference tables are loaded if using clinical history/safety features, then run:
```powershell
.\venv\Scripts\python.exe create_operational_schema.py
.\venv\Scripts\python.exe seed_operational_data.py
.\venv\Scripts\python.exe scripts\seed_upcoming_availability.py
```
Seed the initial staff accounts from your `.env` passwords:
```powershell
.\venv\Scripts\python.exe -c "from dotenv import load_dotenv; load_dotenv('.env'); from database import SessionLocal; from auth import seed_default_users; db=SessionLocal(); print(seed_default_users(db)); db.close()"
```

### Step 5: Build the RAG Knowledge Index
```powershell
.\venv\Scripts\python.exe -c "from rag.retriever import build_index; print(build_index())"
```

### Step 6: Start the Application
```powershell
.\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```
Open **http://localhost:8000** in your browser (or **http://localhost:8000/docs** for FastAPI OpenAPI docs).

---

## 8. Authentication Roles & Permissions

Authentication uses salted `PBKDF2-HMAC-SHA256` (`210,000` iterations) and SHA-256 hashed opaque Bearer tokens stored in `user_sessions`. Actor attribution (`created_by`, `registered_by`, `approved_by`, `rejected_by`) is always derived server-side from the authenticated session.

| Capability | `admin` | `clinician` | `coordinator` | `staff` |
|---|:---:|:---:|:---:|:---:|
| Dashboard, Appointments, Availability, Resources, System Status | Yes | Yes | Yes | Yes |
| AI Assistant (`/requests` general) & Knowledge Q&A (`/knowledge/ask`) | Yes | Yes | Yes | Yes |
| Patient Registration & Book / Rebook Appointments | Yes | Yes | Yes | No |
| Clinical History, Prescription Safety & Care Coordination | Yes | Yes | Yes | No |
| Approve / Reject Appointment Proposals (Human Review) | Yes | Yes | Yes | No |
| Read Audit Logs (`GET /audit-logs`) | Yes | Yes | Yes | No |
| Upload / Delete Knowledge Docs & Rebuild RAG Index | Yes | No | No | No |

---

## 9. API Endpoints Summary (37 Registered Routes)

- **Public:** `GET /` (UI), `GET /system/health/basic`, `POST /auth/login`
- **Auth:** `POST /auth/logout`, `GET /auth/me`
- **Dashboard & Health:** `GET /dashboard/summary`, `GET /system/health`
- **Reference:** `GET /departments`, `GET /doctors`, `GET /availability`
- **Patients:** `GET /patients`, `GET /patients/{subject_id}`, `POST /patients/identify`, `POST /patients/register`
- **Clinical History & Safety:** `GET /patients/{subject_id}/medical-history`, `GET /agents/history/{subject_id}`, `GET /agents/safety/{subject_id}`, `POST /safety/check`, `POST /care-coordination/{subject_id}`
- **Appointments & Rebooking:** `GET /appointments`, `GET /appointments/{appointment_id}`, `POST /appointments/book`, `GET /appointments/{appointment_id}/rebook-options`, `POST /appointments/{appointment_id}/rebook`
- **Human Approval:** `GET /approvals`, `POST /appointments/{appointment_id}/approve`, `POST /appointments/{appointment_id}/reject`
- **Resources:** `GET /resources`, `GET /resources/conflicts`, `POST /resources/check-conflict`
- **Knowledge & RAG:** `POST /knowledge/ask`, `GET /knowledge/documents`, `POST /knowledge/documents`, `DELETE /knowledge/documents/{filename}`, `POST /knowledge/reindex`
- **Audit Logs (Read-Only):** `GET /audit-logs`
- **Natural-Language Orchestrator:** `POST /requests`

---

## 10. UI Modules (15 Integrated Modules)

1. **Dashboard**: Live PostgreSQL KPIs clearly separating **Actionable Pending** (today/upcoming) from **Historical Pending** (past-dated), live system health, recent audit activity, and quick workflow links.
2. **AI Assistant**: Conversational interface connected to `POST /requests` with Execution Pipeline trace, inline patient verification/registration, alternative-slot selection cards, and confirmed human approval controls.
3. **Patients**: Unified directory (MIMIC + `patient_registry`) with search/filters/pagination, returning-patient verification, and new-patient registration.
4. **Clinical History**: Tabbed admissions, diagnoses, procedures, prescriptions, and lab events with missing-section notices and optional grounded Llama 3.1 summary.
5. **Prescription Safety**: Decision-support flags with severity, sources, checks performed, and explicit missing-information notices.
6. **Care Coordination**: Runs the 3-agent coordination pipeline with step-by-step trace.
7. **Appointments**: **Upcoming & Today / Historical (Past-Dated) / All Records** tabs, filters, pagination, and detail modal with approval history.
8. **New Booking**: Live slot picker with explicit slot validation and nearest-date alternatives.
9. **Rebooking**: Atomic replacement slot selection preserving the original appointment record.
10. **Approvals**: Dedicated human review queue separating **Upcoming & Today**, **Historical (Past-Dated)**, **All Pending**, and **Decision History**.
11. **Resource Management**: Live resource utilization, overlap alerts, and conflict checker with alternatives.
12. **Knowledge Base**: Semantic RAG Q&A with source citations plus admin-only document upload/deletion/reindex.
13. **Audit Logs**: Read-only filterable explorer over `audit_logs`.
14. **System Status**: Live health checks for FastAPI, PostgreSQL, Ollama, `llama3.1`, `nomic-embed-text`, and RAG index.
15. **Settings**: Active session details, RBAC permission matrix, and session revocation logout.

---

## 11. Running Tests (Isolated `mediorchestrate_test` Database)

`tests/conftest.py` contains a fail-closed guard that forces `DB_NAME=mediorchestrate_test` before importing `database` or `main`, verifies `current_database() == 'mediorchestrate_test'`, and aborts if any other database is targeted. Create `mediorchestrate_test` as a clone of `mediorchestrate` before running tests:

```powershell
.\venv\Scripts\python.exe -m pytest tests -v
```

Test modules: `test_api.py`, `test_auth_and_security.py`, `test_booking_and_approval.py`, `test_execution_context.py`, `test_intent_parser.py`, `test_orchestrator.py`, `test_planner.py`, `test_smoke_db.py`, `test_workflows_comprehensive.py` (48 tests total).

---

## 12. Known Limitations & Future Enhancements

- **Local CPU LLM latency:** Running `llama3.1` (8B) locally on CPU can take 10–30+ seconds per call and may occasionally hit the 120s timeout under heavy consecutive test load.
- **Automated browser screenshot testing:** Live interactive browser automation via the browser subagent could not be executed due to external model quota exhaustion (`RESOURCE_EXHAUSTED` 429); UI behavior was verified via static analysis, JS syntax checks, live HTTP endpoint checks, and user manual desktop inspection.
- **Clinical data boundaries:** Allergy records and renal/weight-adjusted dosing tables are not present in the MIMIC-IV subset, and drug-interaction checking uses a concise static reference list rather than a full commercial formulary.
- **RAG storage:** Embeddings are stored in `rag/index/knowledge_index.json` (suitable for hospital policy corpora) rather than `pgvector`; migrating to `pgvector` is straightforward if the corpus grows to thousands of documents.
- **Legacy artifacts retained untouched:** Root-level `test_orchestrator.py`, `test_db.py`, `agents/diagnostic_rebook.py`, `ui/index.html.backup_before_slot_fix`, `ui/ui_index_slot_selection.html`, and `ui.zip` remain in the workspace from earlier phases.

---

## 13. 16-Phase Roadmap Status

| Phase | Name | Status | Evidence |
|---:|---|---|---|
| 1 | Foundation, configuration & security | **Complete** | `.env.example`, `database.py`, `auth.py`, PBKDF2 + Bearer RBAC |
| 2 | Operational database | **Complete** | `schema/operational_schema.sql`, `create_operational_schema.py`, `seed_operational_data.py`, `scripts/seed_upcoming_availability.py` |
| 3 | Shared tools | **Complete** | `tools/{patient,appointment,medication,laboratory}_tools.py` |
| 4 | Clinical History Agent | **Complete** | `agents/history_agent.py` + `test_clinical_history_existing_and_unknown` |
| 5 | Booking Agent | **Complete** | `agents/booking_agent.py` + `test_booking_and_approval.py`, `test_workflows_comprehensive.py` |
| 6 | Prescription Safety Agent | **Complete** | `agents/safety_agent.py` + `test_prescription_safety_returns_evidence_and_missing_info` |
| 7 | Rebooking Agent | **Complete** | `agents/rebooking_agent.py` (`rebook_appointment_atomic`) + `test_atomic_rebooking_preserves_original_and_audits_both` |
| 8 | Resource Conflict Agent | **Complete** | `agents/resource_conflict_agent.py` + `test_resource_conflict_check_optional_subject_id` |
| 9 | Care Coordination Agent | **Complete** | `agents/coordination_agent.py` + `test_care_coordination_runs_multi_agent_workflow` |
| 10 | Deterministic Orchestrator | **Complete** | `agents/orchestrator_agent.py`, `planner_agent.py`, `execution_context.py` + `test_orchestrator.py`, `test_planner.py` |
| 11 | Ollama & Intent Parser | **Complete** | `llm/ollama_client.py`, `agents/intent_parser_agent.py` + `test_intent_parser.py` |
| 12 | RAG & Knowledge Agent | **Complete** | `rag/retriever.py`, `agents/knowledge_agent.py` + `test_rag_knowledge_grounded_and_low_relevance` |
| 13 | Human Approval Workflow | **Complete** | `agents/approval_agent.py` + `test_booking_and_approval.py`, `test_api.py` |
| 14 | End-to-End Integration | **Complete** | `main.py` (37 routes), `ui/` (15 modules), `tests/test_api.py`, `tests/test_auth_and_security.py` |
| 15 | Testing & Evaluation | **Partial** | 48 automated tests created; full 48-test regression run pending after Milestone 5 review; live interactive browser-click E2E not yet automated |
| 16 | Documentation & Deployment Readiness | **Complete (Local)** | `README.md`, `.env.example`, `.gitignore`; cloud deployment intentionally out of scope |
