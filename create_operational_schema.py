import os
from pathlib import Path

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
# LOCATE THE SCHEMA FILE
# ==========================================

SCHEMA_PATH = Path(__file__).parent / "schema" / "operational_schema.sql"

if not SCHEMA_PATH.exists():
    raise FileNotFoundError(
        f"Schema file not found at {SCHEMA_PATH}. "
        "Expected schema/operational_schema.sql relative to this script."
    )


# ==========================================
# READ THE SQL SCRIPT
# ==========================================

schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

print(f"Loaded schema script: {SCHEMA_PATH}")
print(f"Script length: {len(schema_sql)} characters")


# ==========================================
# CONNECT AND APPLY (single transaction)
# ==========================================

connection = psycopg2.connect(
    host=DB_HOST,
    port=DB_PORT,
    database=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD
)

print("Connected to PostgreSQL!")

try:
    cursor = connection.cursor()

    print("Applying operational schema...")
    cursor.execute(schema_sql)

    connection.commit()

    print("Operational schema applied successfully!")

except Exception as error:
    connection.rollback()

    print("Failed to apply operational schema. No changes were committed.")
    print("Error:", error)

    raise

finally:
    cursor.close()
    connection.close()

    print("Database connection closed.")


# ==========================================
# VERIFY: list the new tables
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

    verify_cursor.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name IN (
              'departments',
              'doctors',
              'resources',
              'doctor_availability',
              'appointment_status',
              'appointments',
              'approval_requests',
              'audit_logs'
          )
        ORDER BY table_name;
        """
    )

    found_tables = [row[0] for row in verify_cursor.fetchall()]

    print("\nOperational tables present in database:")
    for table_name in found_tables:
        print(" -", table_name)

    print(f"\n{len(found_tables)} / 8 operational tables found.")

finally:
    verify_cursor.close()
    verify_connection.close()