import pandas as pd

file_path = (
    r"D:\mimic-iv-clinical-database-demo-2.2"
    r"\mimic-iv-clinical-database-demo-2.2"
    r"\hosp\labevents.csv.gz"
)

df = pd.read_csv(file_path)

print("Rows:", len(df))

print("\nColumns:")
print(list(df.columns))

print("\nUnique labevent_id:", df["labevent_id"].nunique())
print("Duplicate labevent_id:", df["labevent_id"].duplicated().sum())

print("\nUnique itemid:", df["itemid"].nunique())

print("\nSample lab events:")
print(
    df[
        [
            "labevent_id",
            "subject_id",
            "hadm_id",
            "itemid",
            "charttime",
            "value",
            "valuenum",
            "valueuom",
            "flag"
        ]
    ].head(10)
)

print("\nData types:")
print(
    df[
        [
            "value",
            "valuenum",
            "valueuom",
            "flag"
        ]
    ].dtypes
)