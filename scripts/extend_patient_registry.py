"""Create the optional operational patient registry safely.

This migration does not modify the existing MIMIC clinical tables.
It only adds the registry/ID sequence used for newly registered patients.
"""

import os
from pathlib import Path

import psycopg2
from dotenv import load_dotenv

load_dotenv()

connection = psycopg2.connect(
    host=os.getenv("DB_HOST", "localhost"),
    port=os.getenv("DB_PORT", "5432"),
    database=os.getenv("DB_NAME", "mediorchestrate"),
    user=os.getenv("DB_USER", "postgres"),
    password=os.getenv("DB_PASSWORD"),
)

schema_path = Path(__file__).parents[1] / "schema" / "operational_schema.sql"
schema = schema_path.read_text(encoding="utf-8")

# Apply only the patient-registry section so this migration does not
# re-run unrelated operational schema statements.
marker = "-- ------------------------------------------\n-- PATIENT REGISTRY (operational extension)"
patient_sql = schema[schema.index(marker):]

try:
    with connection:
        with connection.cursor() as cursor:
            cursor.execute(patient_sql)
    print("Patient registry migration completed successfully.")
except Exception:
    connection.rollback()
    raise
finally:
    connection.close()
