import csv
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

files = [
    "ambulances.csv",
    "calls.csv",
    "crews.csv",
    "crew_shifts.csv",
    "hospitals.csv",
    "hospital_beds.csv"
]

for filename in files:
    file_path = DATA_DIR / filename

    with open(file_path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        rows = list(reader)

    print(f"\n--- {filename} ---")
    print("Rows:", len(rows))
    print("Columns:", reader.fieldnames)

print("\nAll sample CSV files loaded successfully!")
