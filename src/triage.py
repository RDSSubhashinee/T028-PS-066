
# Triage Module - Ambulance Dispatch System

def determine_severity(call):

    complaint = call["complaint_category"].strip().replace("_"," ").lower()
    symptoms = str(call["symptom_flags"]).strip().lower()

    if complaint in ["cardiac arrest", "unresponsive", "major trauma"] or "cyanosis" in symptoms:
        severity = "Critical"

    elif complaint in ["chest pain", "stroke symptoms", "severe bleeding", "obstetric emergency"]:
        severity = "High"

    elif complaint in ["fracture", "moderate pain","breathing difficulty"]:
        severity = "Moderate"

    else:
        severity = "Low"

    return severity


def assign_priority(severity, age):
    age_adjustment = age is not None and (age < 1 or age >= 75)

    if severity == "Critical":
        priority = "P1"

    elif severity == "High":
        priority = "P2"

    elif severity == "Moderate":
        priority = "P2" if age_adjustment else "P3"

    else:
        priority = "P3" if age_adjustment else "P4"

    return priority

def classify_call(call):
    severity = determine_severity(call)

    try:
        age = float(call["caller_reported_age"])
    except (ValueError, TypeError):
        age = None

    priority = assign_priority(severity, age)

    return severity, priority

def get_target_time(priority):
    targets = {
        "P1": 8,
        "P2": 15,
        "P3": 30,
        "P4": 60
    }
    return targets[priority]
