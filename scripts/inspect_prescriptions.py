import pandas as pd

file_path = r"D:\mimic-iv-clinical-database-demo-2.2\mimic-iv-clinical-database-demo-2.2\hosp\prescriptions.csv.gz"

df = pd.read_csv(file_path)

print("Rows:", len(df))
print("\nColumns:")
print(list(df.columns))

print("\nUnique pharmacy_id:", df["pharmacy_id"].nunique())
print("Unique poe_id:", df["poe_id"].nunique())

print("\nDuplicate pharmacy_id:", df["pharmacy_id"].duplicated().sum())
print("Duplicate poe_id:", df["poe_id"].duplicated().sum())

print("\nSample:")
print(
    df[
        [
            "subject_id",
            "hadm_id",
            "pharmacy_id",
            "poe_id",
            "poe_seq",
            "drug"
        ]
    ].head(10)
)
print("\n===== UNIQUENESS CHECKS =====")

combinations = [
    ["pharmacy_id"],
    ["poe_id"],
    ["poe_id", "poe_seq"],
    ["subject_id", "hadm_id", "pharmacy_id"],
    ["subject_id", "hadm_id", "poe_id", "poe_seq"]
]

for columns in combinations:

    duplicate_count = df.duplicated(
        subset=columns
    ).sum()

    print(
        columns,
        "→ duplicates:",
        duplicate_count
    )