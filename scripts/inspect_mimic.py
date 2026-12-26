import pandas as pd


# ==========================================
# MIMIC-IV BASE PATH
# ==========================================

base_path = r"D:\mimic-iv-clinical-database-demo-2.2\mimic-iv-clinical-database-demo-2.2\hosp"


# ==========================================
# FUNCTION TO INSPECT A TABLE
# ==========================================

def inspect_table(file_name, table_name):

    file_path = base_path + "\\" + file_name

    df = pd.read_csv(file_path)

    print("\n" + "=" * 50)
    print(table_name)
    print("=" * 50)

    print("Rows:", len(df))
    print("Columns:", len(df.columns))

    print("Column names:")
    print(df.columns.tolist())

    return df


# ==========================================
# PATIENTS
# ==========================================

patients = inspect_table(
    "patients.csv.gz",
    "PATIENTS"
)


# ==========================================
# ADMISSIONS
# ==========================================

admissions = inspect_table(
    "admissions.csv.gz",
    "ADMISSIONS"
)


# ==========================================
# DIAGNOSES
# ==========================================

diagnoses = inspect_table(
    "diagnoses_icd.csv.gz",
    "DIAGNOSES"
)


# ==========================================
# DIAGNOSIS DICTIONARY
# ==========================================

diagnosis_dictionary = inspect_table(
    "d_icd_diagnoses.csv.gz",
    "DIAGNOSIS DICTIONARY"
)
# ==========================================
# PROCEDURES
# ==========================================

procedures = inspect_table(
    "procedures_icd.csv.gz",
    "PROCEDURES"
)


# ==========================================
# PRESCRIPTIONS
# ==========================================

prescriptions = inspect_table(
    "prescriptions.csv.gz",
    "PRESCRIPTIONS"
)


# ==========================================
# LAB EVENTS
# ==========================================

labevents = inspect_table(
    "labevents.csv.gz",
    "LAB EVENTS"
)
# ==========================================
# PROCEDURE DICTIONARY
# ==========================================

procedure_dictionary = inspect_table(
    "d_icd_procedures.csv.gz",
    "PROCEDURE DICTIONARY"
)


# ==========================================
# LAB ITEM DICTIONARY
# ==========================================

lab_dictionary = inspect_table(
    "d_labitems.csv.gz",
    "LAB ITEM DICTIONARY"
)


# ==========================================
# PROVIDERS
# ==========================================

providers = inspect_table(
    "provider.csv.gz",
    "PROVIDERS"
)