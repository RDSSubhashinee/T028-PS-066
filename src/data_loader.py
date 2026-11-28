import csv
def load_csv(file_path):
    with open(file_path,"r", newline="",encoding="utf-8") as file:
     reader=csv.DictReader(file)
     data = list(reader)

    return data
def load_all_data():
    data={
     "ambulances": load_csv("data/ambulances.csv"),
     "calls": load_csv("data/calls.csv"),
     "crews": load_csv("data/crews.csv"),
     "crew_shifts": load_csv("data/crew_shifts.csv"),
     "hospitals": load_csv("data/hospitals.csv"),
     "hospital_beds": load_csv("data/hospital_beds.csv")
    }
    return data