import pandas as pd


# ==========================================
# MIMIC-IV BASE PATH
# ==========================================

base_path = r"D:\mimic-iv-clinical-database-demo-2.2\mimic-iv-clinical-database-demo-2.2\hosp"


# ==========================================
# LOAD PATIENTS
# ==========================================

patients = pd.read_csv(
    base_path + r"\patients.csv.gz"
)


# ==========================================
# LOAD ADMISSIONS
# ==========================================

admissions = pd.read_csv(
    base_path + r"\admissions.csv.gz"
)


# ==========================================
# LOAD DIAGNOSES
# ==========================================

diagnoses = pd.read_csv(
    base_path + r"\diagnoses_icd.csv.gz"
)


# ==========================================
# LOAD ICD DIAGNOSIS DICTIONARY
# ==========================================

diagnosis_dictionary = pd.read_csv(
    base_path + r"\d_icd_diagnoses.csv.gz"
)


# ==========================================
# JOIN PATIENTS + ADMISSIONS
# ==========================================

patient_admissions = patients.merge(
    admissions,
    on="subject_id",
    how="inner"
)


# ==========================================
# JOIN WITH DIAGNOSES
# ==========================================

patient_diagnoses = patient_admissions.merge(
    diagnoses,
    on=["subject_id", "hadm_id"],
    how="inner"
)


# ==========================================
# JOIN WITH DIAGNOSIS DICTIONARY
# ==========================================

final_data = patient_diagnoses.merge(
    diagnosis_dictionary,
    on=["icd_code", "icd_version"],
    how="left"
)


# ==========================================
# DISPLAY RESULTS
# ==========================================

print("========== DATA SUMMARY ==========")

print("Patients:", len(patients))
print("Admissions:", len(admissions))
print("Diagnoses:", len(diagnoses))

print("\nPatient + Admission rows:", len(patient_admissions))

print("Final joined rows:", len(final_data))

print("\n========== FINAL COLUMNS ==========")

print(final_data.columns.tolist())