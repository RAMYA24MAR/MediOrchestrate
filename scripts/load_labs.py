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
labs_file = base_path + r"\labevents.csv.gz"


# ==========================================
# READ LAB DATA
# ==========================================

print("Loading lab events...")

labs = pd.read_csv(labs_file)

print("Lab events loaded:", len(labs))


# ==========================================
# CLEAN TIMESTAMPS
# ==========================================

timestamp_columns = [
    "charttime",
    "storetime"
]

for column in timestamp_columns:
    labs[column] = pd.to_datetime(
        labs[column],
        errors="coerce"
    )


# ==========================================
# HANDLE MISSING VALUES
# ==========================================

labs = labs.astype(object).where(
    pd.notna(labs),
    None
)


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
# INSERT LAB EVENTS
# ==========================================

for _, row in labs.iterrows():

    cursor.execute(
        """
        INSERT INTO lab_events
        (
            labevent_id,
            subject_id,
            hadm_id,
            specimen_id,
            itemid,
            order_provider_id,
            charttime,
            storetime,
            value,
            valuenum,
            valueuom,
            ref_range_lower,
            ref_range_upper,
            flag,
            priority,
            comments
        )
        VALUES (
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s
        )
        ON CONFLICT (labevent_id)
        DO NOTHING;
        """,
        (
            int(row["labevent_id"]),
            int(row["subject_id"]),
            row["hadm_id"],
            row["specimen_id"],
            int(row["itemid"]),
            row["order_provider_id"],
            row["charttime"],
            row["storetime"],
            row["value"],
            row["valuenum"],
            row["valueuom"],
            row["ref_range_lower"],
            row["ref_range_upper"],
            row["flag"],
            row["priority"],
            row["comments"]
        )
    )


# ==========================================
# COMMIT
# ==========================================

connection.commit()

print("Lab events inserted successfully!")


# ==========================================
# CLOSE
# ==========================================

cursor.close()
connection.close()

print("Database connection closed.")