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

MIMIC_HOSP_PATH = os.getenv("MIMIC_HOSP_PATH")

if not MIMIC_HOSP_PATH:
    raise RuntimeError(
        "MIMIC_HOSP_PATH is not set in .env."
    )

base_path = MIMIC_HOSP_PATH
prescriptions_file = base_path + r"\prescriptions.csv.gz"


# ==========================================
# READ DATA
# ==========================================

print("Loading prescriptions...")

prescriptions = pd.read_csv(prescriptions_file)

print("Prescriptions loaded:", len(prescriptions))


# ==========================================
# CLEAN TIMESTAMPS
# ==========================================

timestamp_columns = [
    "starttime",
    "stoptime"
]

for column in timestamp_columns:
    prescriptions[column] = pd.to_datetime(
        prescriptions[column],
        errors="coerce"
    )


# ==========================================
# HANDLE MISSING VALUES
# ==========================================

prescriptions = prescriptions.astype(object).where(
    pd.notna(prescriptions),
    None
)


# ==========================================
# CONNECT TO POSTGRESQL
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
# INSERT PRESCRIPTIONS
# ==========================================

for _, row in prescriptions.iterrows():

    cursor.execute(
        """
        INSERT INTO prescriptions
        (
            subject_id,
            hadm_id,
            pharmacy_id,
            poe_id,
            poe_seq,
            order_provider_id,
            starttime,
            stoptime,
            drug_type,
            drug,
            formulary_drug_cd,
            gsn,
            ndc,
            prod_strength,
            form_rx,
            dose_val_rx,
            dose_unit_rx,
            form_val_disp,
            form_unit_disp,
            doses_per_24_hrs,
            route
        )
        VALUES (
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s
        );
        """,
        (
            int(row["subject_id"]),
            int(row["hadm_id"]),
            row["pharmacy_id"],
            row["poe_id"],
            row["poe_seq"],
            row["order_provider_id"],
            row["starttime"],
            row["stoptime"],
            row["drug_type"],
            row["drug"],
            row["formulary_drug_cd"],
            row["gsn"],
            row["ndc"],
            row["prod_strength"],
            row["form_rx"],
            row["dose_val_rx"],
            row["dose_unit_rx"],
            row["form_val_disp"],
            row["form_unit_disp"],
            row["doses_per_24_hrs"],
            row["route"]
        )
    )


# ==========================================
# COMMIT
# ==========================================

connection.commit()

print("Prescriptions inserted successfully!")


# ==========================================
# CLOSE
# ==========================================

cursor.close()
connection.close()

print("Database connection closed.")