import math
from datetime import datetime, timedelta
from .hospital import load_hospital_router

def calculate_distance(lat1, lon1, lat2, lon2):   #lat1,lon1 for ambulance📍 and lat2,lon2 for caller 📍
    lat1 = math.radians(lat1)
    lon1 = math.radians(lon1)
    lat2 = math.radians(lat2)
    lon2 = math.radians(lon2)

    lat_diff=lat2-lat1
    lon_diff=lon2-lon1

    a = math.sin(lat_diff / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(lon_diff / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    distance = 6371 * c
    return round(distance, 2)

def calculate_eta(distance, speed):
    eta = math.ceil((distance / speed) * 60 + 2)
    return eta

def calculate_transport_time(distance, speed):
    return math.ceil((distance / speed) * 60)

def get_speed(call_time):
    hour = datetime.fromisoformat(call_time).hour

    if 8 <= hour < 11 or 17 <= hour < 21:
        return 20
    else:
        return 30

def get_assigned_crew(crew_shifts, ambulance_id, call_time):

    call_time = datetime.fromisoformat(call_time)

    for shift in crew_shifts:
        if shift["ambulance_id"] != ambulance_id:
            continue

        start = datetime.fromisoformat(shift["shift_start_ts"])
        end = datetime.fromisoformat(shift["shift_end_ts"])

        if start <= call_time < end:
            return shift

    return None

def get_crew_hours(crew_shifts, ambulance_id, call_time):
    shift = get_assigned_crew(crew_shifts, ambulance_id, call_time)

    if shift is None:
        return None

    call_time = datetime.fromisoformat(call_time)
    start = datetime.fromisoformat(shift["shift_start_ts"])

    return (call_time - start).total_seconds() / 3600

def is_crew_eligible(crew_shifts, ambulance_id, call_time, trip_minutes, priority):

    crew_hours = get_crew_hours(crew_shifts, ambulance_id, call_time)

    if crew_hours is None:
        return False

    return check_crew(crew_hours, trip_minutes, priority)

def check_capability(ambulance, call, allow_bls_p1=False):
    ambulance_type = ambulance["ambulance_type"]
    priority = call["priority"]
    complaint = call["complaint_category"].upper().replace("_", " ")

    if priority in ["P1", "P2"] and complaint in [
        "CARDIAC ARREST", "STROKE SYMPTOMS"
    ]:
        return ambulance_type == "ALS" or (
            allow_bls_p1 and priority == "P1" and ambulance_type == "BLS"
        )

    if complaint == "OBSTETRIC EMERGENCY":
        return ambulance_type in ["NEONATAL", "ALS"]

    if priority == "P1":
        return ambulance_type in ["ALS", "NEONATAL"] or (
            allow_bls_p1 and ambulance_type == "BLS"
        )

    return True

def get_ambulance_preference(ambulance, call):
    complaint = call["complaint_category"].upper()

    if complaint in ["OBSTETRIC_EMERGENCY", "NEONATAL_DISTRESS"]:
        if ambulance["ambulance_type"] == "NEONATAL":
            return 0
        if ambulance["ambulance_type"] == "ALS":
            return 1

    return 0

def get_hospital_specialty(call):
    complaint = call["complaint_category"].upper()

    specialties = {
        "CARDIAC_ARREST": "CARDIAC",
        "CHEST_PAIN": "CARDIAC",
        "STROKE_SYMPTOMS": "STROKE",
        "MAJOR_TRAUMA": "TRAUMA",
        "FRACTURE": "TRAUMA",
        "SEVERE_BLEEDING": "TRAUMA",
        "OBSTETRIC_EMERGENCY": "OBSTETRIC",
        "NEONATAL_DISTRESS": "NEONATAL"
    }

    return specialties.get(complaint, "GENERAL")

def initialise_hospital_router(data_directory="data"):
    return load_hospital_router(data_directory)

def choose_hospital(router, call):
    specialty = get_hospital_specialty(call)

    hospital = router.select_hospital(
        float(call["latitude"]),
        float(call["longitude"]),
        specialty
    )

    return hospital

def get_hospital_transport_time(hospital, call_time):
    if hospital is None:
        return None

    speed = get_speed(call_time)
    return calculate_transport_time(hospital.distance_km, speed)

def check_fuel(ambulance, distance):
    fuel = float(ambulance["fuel_range_km"])
    required_fuel = (distance * 2) + 10
    return fuel >= required_fuel

def check_crew(crew_hours, trip_minutes, priority):
    projected_hours = crew_hours + (trip_minutes / 60)

    if priority == "P1":
        return True

    if crew_hours >= 11:
        return False

    if projected_hours > 12:
        return False

    return True

def select_ambulances(available_ambulances, call, call_time, crew_shifts, router):
    # Find suitable ALS ambulances
    als_ambulances = []

    for ambulance in available_ambulances:
        if ambulance["ambulance_type"] == "ALS":
            selected = select_ambulance(
                [ambulance], call, call_time, crew_shifts, router
            )
            if selected:
                als_ambulances.append(selected)

    als_ambulances.sort(
        key=lambda ambulance: (
            ambulance["eta"],
            ambulance["available_since"],
            ambulance["ambulance_id"]
        )
    )

    selected_units = []

    if call["priority"] == "P1":
        if als_ambulances and als_ambulances[0]["eta"] <= 16:
            selected_units.append(als_ambulances[0])
        else:
            # If ALS cannot reach within 16 minutes, use BLS + ALS
            bls_ambulances = []

            for ambulance in available_ambulances:
                if ambulance["ambulance_type"] == "BLS":
                    selected = select_ambulance(
                        [ambulance], call, call_time,
                        crew_shifts, router, allow_bls_p1=True
                    )
                    if selected:
                        bls_ambulances.append(selected)

            bls_ambulances.sort(
                key=lambda ambulance: (
                    ambulance["eta"],
                    ambulance["available_since"],
                    ambulance["ambulance_id"]
                )
            )

            if bls_ambulances and als_ambulances:
                selected_units.extend([
                    bls_ambulances[0],
                    als_ambulances[0]
                ])
            else:
                return []

    else:
        selected = select_ambulance(
            available_ambulances, call, call_time, crew_shifts, router
        )
        if selected:
            selected_units.append(selected)
        else:
            return []

    # Major trauma with multiple patients may require additional units.
    patients = int(call.get("patients", 1) or 1)
    if (
        call.get("complaint_category") == "MAJOR_TRAUMA"
        and call["priority"] == "P1"
    ):
        required_units = 1 + max(0, (patients - 1) // 2)
    else:
        required_units = 1

    # Select additional eligible units without reusing an ambulance.
    while len(selected_units) < required_units:
        used_ids = {
            ambulance["ambulance_id"] for ambulance in selected_units
        }
        extra_candidates = []

        for ambulance in available_ambulances:
            if ambulance["ambulance_id"] in used_ids:
                continue

            selected = select_ambulance(
                [ambulance],
                call,
                call_time,
                crew_shifts,
                router,
                allow_bls_p1=(call["priority"] == "P1")
            )

            if selected:
                extra_candidates.append(selected)

        if not extra_candidates:
            break

        extra_candidates.sort(
            key=lambda ambulance: (
                ambulance["eta"],
                ambulance["available_since"],
                ambulance["ambulance_id"]
            )
        )
        selected_units.append(extra_candidates[0])

    return selected_units if len(selected_units) == required_units else []



def select_ambulance(
    available_ambulances, call, call_time,
    crew_shifts, router, allow_bls_p1=False
):
    suitable = []

    # Find the appropriate hospital for this call.
    hospital = choose_hospital(router, call)

    if hospital is None:
        return None

    hospital_time = get_hospital_transport_time(
        hospital, call_time
    )

    if hospital_time is None:
        return None

    for ambulance in available_ambulances:

        if not check_capability(
            ambulance, call, allow_bls_p1
        ):
            continue

        distance = calculate_distance(
            float(ambulance["base_lat"]),
            float(ambulance["base_lon"]),
            float(call["latitude"]),
            float(call["longitude"])
        )

        eta = calculate_eta(
            distance, get_speed(call_time)
        )

        if not check_fuel(ambulance, distance):
            continue

        # Estimate the complete trip duration.
        trip_minutes = eta + 20 + hospital_time + 15

        # Check whether an assigned crew is available.
        shift = get_assigned_crew(
            crew_shifts,
            ambulance["ambulance_id"],
            call_time
        )

        if shift is None:
            continue

        if not is_crew_eligible(
            crew_shifts,
            ambulance["ambulance_id"],
            call_time,
            trip_minutes,
            call["priority"]
        ):
            continue

        # Ensure the trip finishes within the crew shift.
        trip_end = (
            datetime.fromisoformat(call_time)
            + timedelta(minutes=trip_minutes)
        )

        shift_end = datetime.fromisoformat(
            shift["shift_end_ts"]
        )

        if trip_end > shift_end:
            continue

        candidate = ambulance.copy()
        candidate["distance"] = distance
        candidate["eta"] = eta
        suitable.append(candidate)

    if not suitable:
        return None

    suitable.sort(
        key=lambda ambulance: (
            ambulance["eta"],
            ambulance["available_since"],
            ambulance["ambulance_id"]
        )
    )

    return suitable[0]

def select_ambulances(
    available_ambulances, call, call_time, crew_shifts, router
):
    als_ambulances = []

    for ambulance in available_ambulances:
        if ambulance["ambulance_type"] != "ALS":
            continue

        selected = select_ambulance(
            [ambulance], call, call_time, crew_shifts, router
        )

        if selected:
            als_ambulances.append(selected)

    als_ambulances.sort(
        key=lambda ambulance: (
            ambulance["eta"],
            ambulance["available_since"],
            ambulance["ambulance_id"]
        )
    )

    selected_units = []

    if call["priority"] == "P1":
        if als_ambulances and als_ambulances[0]["eta"] <= 16:
            selected_units.append(als_ambulances[0])
        else:
            bls_ambulances = []

            for ambulance in available_ambulances:
                if ambulance["ambulance_type"] != "BLS":
                    continue

                selected = select_ambulance(
                    [ambulance], call, call_time,
                    crew_shifts, router, allow_bls_p1=True
                )

                if selected:
                    bls_ambulances.append(selected)

            bls_ambulances.sort(
                key=lambda ambulance: (
                    ambulance["eta"],
                    ambulance["available_since"],
                    ambulance["ambulance_id"]
                )
            )

            if bls_ambulances and als_ambulances:
                selected_units.extend([
                    bls_ambulances[0],
                    als_ambulances[0]
                ])
            else:
                return []

    else:
        selected = select_ambulance(
            available_ambulances, call, call_time,
            crew_shifts, router
        )

        if not selected:
            return []

        selected_units.append(selected)

    patients = int(call.get("patients", 1) or 1)

    if (
        call.get("complaint_category") == "MAJOR_TRAUMA"
        and call["priority"] == "P1"
    ):
        required_units = 1 + max(0, (patients - 1) // 2)
    else:
        required_units = 1

    # P1 fallback already requires both BLS and ALS.
    required_units = max(required_units, len(selected_units))

    while len(selected_units) < required_units:
        used_ids = {
            ambulance["ambulance_id"]
            for ambulance in selected_units
        }

        extra_candidates = []

        for ambulance in available_ambulances:
            if ambulance["ambulance_id"] in used_ids:
                continue

            selected = select_ambulance(
                [ambulance], call, call_time,
                crew_shifts, router,
                allow_bls_p1=(call["priority"] == "P1")
            )

            if selected:
                extra_candidates.append(selected)

        if not extra_candidates:
            break

        extra_candidates.sort(
            key=lambda ambulance: (
                ambulance["eta"],
                ambulance["available_since"],
                ambulance["ambulance_id"]
            )
        )

        selected_units.append(extra_candidates[0])

    if len(selected_units) != required_units:
        return []

    return selected_units
