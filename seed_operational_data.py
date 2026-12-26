import os
from datetime import date, time

import psycopg2
from dotenv import load_dotenv


# ==========================================
# Load environment variables from .env
# ==========================================

load_dotenv()

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "mediorchestrate")
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD")

if not DB_PASSWORD:
    raise RuntimeError(
        "DB_PASSWORD is not set. Copy .env.example to .env "
        "and fill in your PostgreSQL credentials."
    )


# ==========================================
# SYNTHETIC DEMO DATA
# ==========================================
# NOTE: All names, doctors, resources, and schedules below are
# fictional application-level demo data. None of this originates
# from or overwrites MIMIC-IV clinical data.

DEPARTMENTS = [
    ("Cardiology", "Heart and cardiovascular care"),
    ("Neurology", "Brain and nervous system care"),
    ("Orthopedics", "Bone, joint, and muscle care"),
    ("General Medicine", "General adult outpatient care"),
    ("Radiology", "Diagnostic imaging services"),
]

# (full_name, department_name, specialty)
DOCTORS = [
    ("Dr. Ananya Rao", "Cardiology", "Interventional Cardiology"),
    ("Dr. Vikram Sundaram", "Cardiology", "Cardiac Electrophysiology"),
    ("Dr. Meera Iyer", "Neurology", "General Neurology"),
    ("Dr. Suresh Pillai", "Neurology", "Stroke Care"),
    ("Dr. Karthik Subramaniam", "Orthopedics", "Joint Replacement"),
    ("Dr. Priya Natarajan", "General Medicine", "Internal Medicine"),
    ("Dr. Arjun Menon", "General Medicine", "Internal Medicine"),
    ("Dr. Divya Krishnan", "Radiology", "Diagnostic Imaging"),
]

# (resource_name, resource_type, department_name)
RESOURCES = [
    ("Cath Lab 1", "procedure_room", "Cardiology"),          # intentionally scarce
    ("MRI Scanner", "imaging_equipment", "Radiology"),         # intentionally scarce
    ("X-Ray Room", "imaging_equipment", "Radiology"),
    ("Consultation Room A", "consultation_room", "General Medicine"),
    ("Consultation Room B", "consultation_room", "General Medicine"),
    ("Ortho Procedure Room", "procedure_room", "Orthopedics"),
    ("Neuro Exam Room", "consultation_room", "Neurology"),
    ("Cardiology Exam Room", "consultation_room", "Cardiology"),
]

# Fixed demo dates (kept static on purpose, so the script is
# idempotent regardless of when it's actually run).
DEMO_DATES = [
    date(2026, 9, 1),  # Tue
    date(2026, 9, 2),  # Wed
    date(2026, 9, 3),  # Thu
    date(2026, 9, 4),  # Fri
    date(2026, 9, 7),  # Mon
]

# Standard 30-minute slots, 09:00 - 12:30
SLOT_TIMES = [
    (time(9, 0), time(9, 30)),
    (time(9, 30), time(10, 0)),
    (time(10, 0), time(10, 30)),
    (time(10, 30), time(11, 0)),
    (time(11, 0), time(11, 30)),
    (time(11, 30), time(12, 0)),
    (time(12, 0), time(12, 30)),
]

# (doctor_full_name, date, start_time) slots to seed as ALREADY BOOKED,
# so later phases have a real "taken" slot to demonstrate conflict
# detection and rebooking against.
PRE_BOOKED_SLOTS = [
    ("Dr. Ananya Rao", date(2026, 9, 1), time(9, 0)),
    ("Dr. Meera Iyer", date(2026, 9, 2), time(10, 0)),
]


# ==========================================
# CONNECT
# ==========================================

connection = psycopg2.connect(
    host=DB_HOST,
    port=DB_PORT,
    database=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD
)

print("Connected to PostgreSQL!")

cursor = connection.cursor()


try:
    # ==========================================
    # 1. DEPARTMENTS
    # ==========================================

    for department_name, description in DEPARTMENTS:
        cursor.execute(
            """
            INSERT INTO departments (department_name, description)
            VALUES (%s, %s)
            ON CONFLICT (department_name) DO NOTHING;
            """,
            (department_name, description)
        )

    connection.commit()
    print(f"Departments seeded: {len(DEPARTMENTS)} checked.")

    # Build a name -> id lookup for use below
    cursor.execute("SELECT department_id, department_name FROM departments;")
    department_ids = {name: dept_id for dept_id, name in cursor.fetchall()}

    # ==========================================
    # 2. DOCTORS  (check-then-insert; no unique
    #    constraint exists on doctors, so we
    #    enforce idempotency here instead of
    #    relying on ON CONFLICT).
    # ==========================================

    doctors_inserted = 0

    for full_name, department_name, specialty in DOCTORS:
        department_id = department_ids[department_name]

        cursor.execute(
            """
            SELECT doctor_id FROM doctors
            WHERE full_name = %s AND department_id = %s;
            """,
            (full_name, department_id)
        )
        existing = cursor.fetchone()

        if existing is None:
            cursor.execute(
                """
                INSERT INTO doctors (full_name, department_id, specialty, is_active)
                VALUES (%s, %s, %s, TRUE);
                """,
                (full_name, department_id, specialty)
            )
            doctors_inserted += 1

    connection.commit()
    print(f"Doctors seeded: {doctors_inserted} newly inserted "
          f"({len(DOCTORS) - doctors_inserted} already present).")

    # Build a full_name -> id lookup for use below
    cursor.execute("SELECT doctor_id, full_name FROM doctors;")
    doctor_ids = {name: doc_id for doc_id, name in cursor.fetchall()}

    # ==========================================
    # 3. RESOURCES  (check-then-insert, same
    #    reasoning as doctors above).
    # ==========================================

    resources_inserted = 0

    for resource_name, resource_type, department_name in RESOURCES:
        department_id = department_ids[department_name]

        cursor.execute(
            """
            SELECT resource_id FROM resources
            WHERE resource_name = %s;
            """,
            (resource_name,)
        )
        existing = cursor.fetchone()

        if existing is None:
            cursor.execute(
                """
                INSERT INTO resources
                    (resource_name, resource_type, department_id, is_available)
                VALUES (%s, %s, %s, TRUE);
                """,
                (resource_name, resource_type, department_id)
            )
            resources_inserted += 1

    connection.commit()
    print(f"Resources seeded: {resources_inserted} newly inserted "
          f"({len(RESOURCES) - resources_inserted} already present).")

    # ==========================================
    # 4. DOCTOR AVAILABILITY
    # ==========================================
    # Relies on the existing UNIQUE (doctor_id, slot_date, start_time)
    # constraint from the schema, so ON CONFLICT DO NOTHING is safe.

    availability_rows = 0

    pre_booked_lookup = {
        (name, slot_date, start_time)
        for name, slot_date, start_time in PRE_BOOKED_SLOTS
    }

    for full_name, doctor_id in doctor_ids.items():
        for slot_date in DEMO_DATES:
            for start_time, end_time in SLOT_TIMES:

                is_booked = (full_name, slot_date, start_time) in pre_booked_lookup

                cursor.execute(
                    """
                    INSERT INTO doctor_availability
                        (doctor_id, slot_date, start_time, end_time, is_booked)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (doctor_id, slot_date, start_time) DO NOTHING;
                    """,
                    (doctor_id, slot_date, start_time, end_time, is_booked)
                )
                availability_rows += 1

    connection.commit()
    print(f"Doctor availability seeded: {availability_rows} slots checked "
          f"({len(doctor_ids)} doctors x {len(DEMO_DATES)} dates x "
          f"{len(SLOT_TIMES)} slots).")

except Exception as error:
    connection.rollback()
    print("Seeding failed. Changes were rolled back.")
    print("Error:", error)
    raise

finally:
    cursor.close()
    connection.close()
    print("Database connection closed.")


# ==========================================
# VERIFY
# ==========================================

verify_connection = psycopg2.connect(
    host=DB_HOST,
    port=DB_PORT,
    database=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD
)

try:
    verify_cursor = verify_connection.cursor()

    verify_cursor.execute("SELECT COUNT(*) FROM departments;")
    dept_count = verify_cursor.fetchone()[0]

    verify_cursor.execute("SELECT COUNT(*) FROM doctors;")
    doctor_count = verify_cursor.fetchone()[0]

    verify_cursor.execute("SELECT COUNT(*) FROM resources;")
    resource_count = verify_cursor.fetchone()[0]

    verify_cursor.execute("SELECT COUNT(*) FROM doctor_availability;")
    availability_count = verify_cursor.fetchone()[0]

    verify_cursor.execute(
        "SELECT COUNT(*) FROM doctor_availability WHERE is_booked = TRUE;"
    )
    booked_count = verify_cursor.fetchone()[0]

    print("\nSeed data summary:")
    print(" - departments:", dept_count)
    print(" - doctors:", doctor_count)
    print(" - resources:", resource_count)
    print(" - doctor_availability rows:", availability_count)
    print(" - pre-booked slots:", booked_count)

finally:
    verify_cursor.close()
    verify_connection.close()