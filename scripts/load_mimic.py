import os

import pandas as pd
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
# MIMIC-IV PATH
# ==========================================

# ==========================================
# MIMIC-IV PATH
# ==========================================

MIMIC_HOSP_PATH = os.getenv("MIMIC_HOSP_PATH")

if not MIMIC_HOSP_PATH:
    raise RuntimeError(
        "MIMIC_HOSP_PATH is not set in .env."
    )

base_path = MIMIC_HOSP_PATH
patients_file = base_path + r"\patients.csv.gz"
admissions_file = base_path + r"\admissions.csv.gz"
diagnoses_file = base_path + r"\diagnoses_icd.csv.gz"
procedures_file = base_path + r"\procedures_icd.csv.gz"


# ==========================================
# DATABASE CONNECTION
# ==========================================

connection = psycopg2.connect(
    host=DB_HOST,
    port=DB_PORT,
    database=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD
)

cursor = connection.cursor()

print("Connected to PostgreSQL!")


# ==========================================
# 1. PATIENTS
# ==========================================

patients = pd.read_csv(patients_file)

print("Patients loaded:", len(patients))

patients["dod"] = pd.to_datetime(
    patients["dod"],
    errors="coerce"
)

patients["dod"] = patients["dod"].apply(
    lambda x: x.date() if pd.notna(x) else None
)

for _, row in patients.iterrows():

    cursor.execute(
        """
        INSERT INTO patients
        (
            subject_id,
            gender,
            anchor_age,
            anchor_year,
            anchor_year_group,
            dod
        )
        VALUES (%s, %s, %s, %s, %s, %s)

        ON CONFLICT (subject_id)
        DO NOTHING;
        """,
        (
            int(row["subject_id"]),
            row["gender"],
            int(row["anchor_age"]),
            int(row["anchor_year"]),
            row["anchor_year_group"],
            row["dod"]
        )
    )

print("Patients processed successfully!")


# ==========================================
# 2. ADMISSIONS
# ==========================================

admissions = pd.read_csv(admissions_file)

print("Admissions loaded:", len(admissions))

timestamp_columns = [
    "admittime",
    "dischtime",
    "deathtime",
    "edregtime",
    "edouttime"
]

for column in timestamp_columns:

    admissions[column] = pd.to_datetime(
        admissions[column],
        errors="coerce"
    )

admissions = admissions.astype(object).where(
    pd.notna(admissions),
    None
)

for _, row in admissions.iterrows():

    cursor.execute(
        """
        INSERT INTO admissions
        (
            hadm_id,
            subject_id,
            admittime,
            dischtime,
            deathtime,
            admission_type,
            admit_provider_id,
            admission_location,
            discharge_location,
            insurance,
            language,
            marital_status,
            race,
            edregtime,
            edouttime,
            hospital_expire_flag
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s
        )

        ON CONFLICT (hadm_id)
        DO NOTHING;
        """,
        (
            int(row["hadm_id"]),
            int(row["subject_id"]),
            row["admittime"],
            row["dischtime"],
            row["deathtime"],
            row["admission_type"],
            row["admit_provider_id"],
            row["admission_location"],
            row["discharge_location"],
            row["insurance"],
            row["language"],
            row["marital_status"],
            row["race"],
            row["edregtime"],
            row["edouttime"],
            row["hospital_expire_flag"]
        )
    )

print("Admissions processed successfully!")


# ==========================================
# 3. DIAGNOSES
# ==========================================

diagnoses = pd.read_csv(diagnoses_file)

print("Diagnoses loaded:", len(diagnoses))

diagnoses = diagnoses.astype(object).where(
    pd.notna(diagnoses),
    None
)

for _, row in diagnoses.iterrows():

    cursor.execute(
        """
        INSERT INTO diagnoses
        (
            subject_id,
            hadm_id,
            seq_num,
            icd_code,
            icd_version
        )
        VALUES (%s, %s, %s, %s, %s)

        ON CONFLICT (subject_id, hadm_id, seq_num)
        DO NOTHING;
        """,
        (
            int(row["subject_id"]),
            int(row["hadm_id"]),
            int(row["seq_num"]),
            row["icd_code"],
            int(row["icd_version"])
        )
    )

print("Diagnoses processed successfully!")


# ==========================================
# 4. PROCEDURES
# ==========================================

procedures = pd.read_csv(procedures_file)

print("Procedures loaded:", len(procedures))

procedures["chartdate"] = pd.to_datetime(
    procedures["chartdate"],
    errors="coerce"
)

procedures["chartdate"] = procedures["chartdate"].apply(
    lambda x: x.date() if pd.notna(x) else None
)

procedures = procedures.astype(object).where(
    pd.notna(procedures),
    None
)

for _, row in procedures.iterrows():

    cursor.execute(
        """
        INSERT INTO procedures
        (
            subject_id,
            hadm_id,
            seq_num,
            chartdate,
            icd_code,
            icd_version
        )
        VALUES (%s, %s, %s, %s, %s, %s)

        ON CONFLICT (subject_id, hadm_id, seq_num)
        DO NOTHING;
        """,
        (
            int(row["subject_id"]),
            int(row["hadm_id"]),
            int(row["seq_num"]),
            row["chartdate"],
            row["icd_code"],
            int(row["icd_version"])
        )
    )

print("Procedures processed successfully!")


# ==========================================
# COMMIT
# ==========================================

connection.commit()

print("All data committed successfully!")


# ==========================================
# CLOSE CONNECTION
# ==========================================

cursor.close()
connection.close()

print("Database connection closed.")