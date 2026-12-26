-- ==========================================
-- MediOrchestrate — Operational Schema
-- ==========================================
-- Application-level operational data (NOT MIMIC-IV clinical data).
-- Clinical tables (patients, admissions, diagnoses, diagnosis_dictionary,
-- procedures, prescriptions, lab_events) are untouched by this script.
--
-- Safe to re-run: every statement uses IF NOT EXISTS.

-- ------------------------------------------
-- DEPARTMENTS
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS departments (
    department_id   SERIAL PRIMARY KEY,
    department_name VARCHAR(100) NOT NULL UNIQUE,
    description     TEXT
);

-- ------------------------------------------
-- DOCTORS
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS doctors (
    doctor_id       SERIAL PRIMARY KEY,
    full_name       VARCHAR(150) NOT NULL,
    department_id   INTEGER REFERENCES departments(department_id),
    specialty       VARCHAR(100),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE
);

-- ------------------------------------------
-- RESOURCES (rooms, equipment, etc.)
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS resources (
    resource_id     SERIAL PRIMARY KEY,
    resource_name   VARCHAR(150) NOT NULL,
    resource_type   VARCHAR(50) NOT NULL,
    department_id   INTEGER REFERENCES departments(department_id),
    is_available    BOOLEAN NOT NULL DEFAULT TRUE
);

-- ------------------------------------------
-- DOCTOR AVAILABILITY (bookable slots)
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS doctor_availability (
    availability_id SERIAL PRIMARY KEY,
    doctor_id       INTEGER NOT NULL REFERENCES doctors(doctor_id),
    slot_date       DATE NOT NULL,
    start_time      TIME NOT NULL,
    end_time        TIME NOT NULL,
    is_booked       BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (doctor_id, slot_date, start_time)
);

-- ------------------------------------------
-- APPOINTMENT STATUS (lookup table)
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS appointment_status (
    status_code     VARCHAR(30) PRIMARY KEY,
    description     TEXT NOT NULL
);

INSERT INTO appointment_status (status_code, description) VALUES
    ('proposed',            'Proposed by an agent, not yet reviewed'),
    ('waiting_for_approval','Awaiting human approval'),
    ('approved',            'Approved by a human, ready to execute'),
    ('rejected',            'Rejected by a human reviewer'),
    ('confirmed',           'Executed and confirmed'),
    ('cancelled',           'Cancelled'),
    ('rebooked',            'Superseded by a new appointment'),
    ('completed',           'Appointment has taken place')
ON CONFLICT (status_code) DO NOTHING;

-- ------------------------------------------
-- APPOINTMENTS
-- ------------------------------------------
-- subject_id references MIMIC patients.subject_id by value only
-- (no cross-schema FK — see design note in Phase 2 write-up).
CREATE TABLE IF NOT EXISTS appointments (
    appointment_id  SERIAL PRIMARY KEY,
    subject_id      INTEGER NOT NULL,
    doctor_id       INTEGER REFERENCES doctors(doctor_id),
    department_id   INTEGER REFERENCES departments(department_id),
    availability_id INTEGER REFERENCES doctor_availability(availability_id),
    resource_id     INTEGER REFERENCES resources(resource_id),
    appointment_date DATE NOT NULL,
    start_time      TIME NOT NULL,
    end_time        TIME NOT NULL,
    reason          TEXT,
    status_code     VARCHAR(30) NOT NULL DEFAULT 'proposed'
                        REFERENCES appointment_status(status_code),
    created_by      VARCHAR(100),
    requested_at    TIMESTAMP NOT NULL DEFAULT now(),
    updated_at      TIMESTAMP NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_appointments_subject_id
    ON appointments (subject_id);

-- ------------------------------------------
-- APPROVAL REQUESTS (human-in-the-loop)
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS approval_requests (
    approval_id     SERIAL PRIMARY KEY,
    appointment_id  INTEGER REFERENCES appointments(appointment_id),
    action_type     VARCHAR(30) NOT NULL,   -- booking | cancellation | rebooking
    proposed_details JSONB,
    status          VARCHAR(30) NOT NULL DEFAULT 'waiting_for_approval',
    requested_by    VARCHAR(100),
    reviewed_by     VARCHAR(100),
    requested_at    TIMESTAMP NOT NULL DEFAULT now(),
    reviewed_at     TIMESTAMP
);

-- ------------------------------------------
-- AUDIT LOGS
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id        SERIAL PRIMARY KEY,
    event_time      TIMESTAMP NOT NULL DEFAULT now(),
    actor           VARCHAR(100),
    subject_id      INTEGER,
    agent_name      VARCHAR(100),
    tool_invoked    VARCHAR(100),
    action_proposed TEXT,
    approval_status VARCHAR(30),
    final_action    TEXT,
    result          VARCHAR(30),
    error_message   TEXT
);

CREATE INDEX IF NOT EXISTS idx_audit_logs_event_time
    ON audit_logs (event_time);
-- ------------------------------------------
-- PATIENT REGISTRY (operational extension)
-- ------------------------------------------
-- Keeps registration data separate from deidentified MIMIC-IV clinical
-- tables. Existing MIMIC subject_ids remain unchanged. New operational
-- patients receive IDs from a dedicated sequence that starts above the
-- MIMIC identifier range.
CREATE SEQUENCE IF NOT EXISTS mediorchestrate_patient_id_seq
    MINVALUE 100000000
    START WITH 100000000;

CREATE TABLE IF NOT EXISTS patient_registry (
    subject_id      INTEGER PRIMARY KEY DEFAULT nextval('mediorchestrate_patient_id_seq'),
    full_name       VARCHAR(200) NOT NULL,
    date_of_birth   DATE,
    phone           VARCHAR(30),
    gender          VARCHAR(20),
    created_at      TIMESTAMP NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_patient_registry_phone
    ON patient_registry (phone);

CREATE INDEX IF NOT EXISTS idx_patient_registry_name_dob
    ON patient_registry (full_name, date_of_birth);

-- Keep the generated range above the currently loaded MIMIC IDs.
SELECT setval(
    'mediorchestrate_patient_id_seq',
    GREATEST(
        100000000,
        COALESCE((SELECT MAX(subject_id) + 1 FROM patients), 100000000),
        COALESCE((SELECT MAX(subject_id) + 1 FROM patient_registry), 100000000),
        COALESCE((SELECT last_value + 1 FROM mediorchestrate_patient_id_seq), 100000000)
    ),
    false
);

-- ------------------------------------------
-- USERS & SESSIONS (authentication & RBAC)
-- ------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    user_id       SERIAL PRIMARY KEY,
    username      VARCHAR(80) NOT NULL UNIQUE,
    full_name     VARCHAR(150) NOT NULL,
    role          VARCHAR(30) NOT NULL
                    CHECK (role IN ('admin', 'clinician', 'coordinator', 'staff')),
    password_hash TEXT NOT NULL,
    is_active     BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash  VARCHAR(64) PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at  TIMESTAMP NOT NULL DEFAULT now(),
    expires_at  TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_expires_at
    ON user_sessions (expires_at);
