import csv
import heapq
import itertools
from pathlib import Path
from datetime import datetime, timedelta

from statistics import median

from src.billing import calculate_bill
from src.hospital import haversine_km

from src.data_loader import load_all_data
from src.triage import classify_call
from src.dispatch import (
    select_ambulances,
    initialise_hospital_router,
    get_hospital_transport_time,
    get_hospital_specialty,
)
from src.queue_manager import QueueManager
from src.trip_manager import TripManager, CrewShift


DATA_DIR = Path("data")
OUTPUT_DIR = Path("output")
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

LIFECYCLE_COMMANDS = {
    "EN_ROUTE",
    "ON_SCENE",
    "TRANSPORTING",
    "AT_HOSPITAL",
    "HANDOVER",
    "AVAILABLE",
}


def parse_ts(value):
    return datetime.strptime(value, TIME_FORMAT)


def format_ts(value):
    return value.strftime(TIME_FORMAT)


def read_commands(file_path=DATA_DIR / "commands.txt"):
    commands = []

    with open(file_path, "r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            line = line.strip()

            if not line or line.startswith("#"):
                continue

            parts = line.split("|")
            commands.append({
                "line": line_number,
                "command": parts[0].strip().upper(),
                "args": [part.strip() for part in parts[1:]],
            })

    return commands


def write_csv(file_path, rows, columns):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(file_path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def prepare_crew_shifts(rows):
    return [
        CrewShift.from_strings(
            row["crew_id"],
            row["ambulance_id"],
            row["shift_start_ts"],
            row["shift_end_ts"],
        )
        for row in rows
    ]



def dispatch_call(call, call_time, queue, trip_manager,
                  router, ambulances, data, decisions,
                  required_trip_minutes=None):
    available = []

    for ambulance in ambulances:
        ambulance_id = ambulance["ambulance_id"]

        status = trip_manager.get_ambulance_status(ambulance_id)

        if status not in (None, "AVAILABLE"):
            continue

        if required_trip_minutes is not None:
            from src.dispatch import get_assigned_crew, is_crew_eligible

            crew = get_assigned_crew(
                data["crew_shifts"],
                ambulance_id,
                call_time
            )

            if crew is None:
                continue

            shift_end = parse_ts(crew["shift_end_ts"])
            actual_end = parse_ts(call_time) + timedelta(
                minutes=required_trip_minutes
            )

            if actual_end >= shift_end:
                continue

            if not is_crew_eligible(
                data["crew_shifts"],
                ambulance_id,
                call_time,
                required_trip_minutes,
                call["priority"]
            ):
                continue

        available.append(ambulance)    

    selected_units = select_ambulances(
        available,
        call,
        call_time,
        data["crew_shifts"],
        router,
    )

    if not selected_units:
        return []

    from src.dispatch import get_hospital_specialty

    hospital = router.select_hospital(
        float(call["latitude"]),
        float(call["longitude"]),
        get_hospital_specialty(call),
    )

    if hospital is None:
        return []

    transport_minutes = get_hospital_transport_time(
        hospital, call_time
    )

    if transport_minutes is None:
        return []

    created_unit_numbers = []

    for unit_no, ambulance in enumerate(selected_units, start=1):
        trip_minutes = (
            ambulance["eta"] + 20 + transport_minutes + 15
        )

        expected_end = (
            parse_ts(call_time)
            + timedelta(minutes=trip_minutes)
        )

        trip_manager.create_trip(
            call["call_id"],
            unit_no,
            ambulance["ambulance_id"],
            call_time,
            expected_end,
        )

        created_unit_numbers.append(unit_no)

        decisions.append({
            "call_id": call["call_id"],
            "priority": call["priority"],
            "decision_ts": call_time,
            "ambulance_id": ambulance["ambulance_id"],
            "unit_no": unit_no,
            "eta_minutes": ambulance["eta"],
            "hospital_id": hospital.hospital_id,
            "reasons": "SELECTED_BY_DISPATCH_ENGINE",
        })

    if call["call_id"] in queue.pending:
        queue.remove_for_dispatch(call["call_id"])

    return created_unit_numbers



def get_queue_call_id(item):
    """Accept the QueueManager's queued-call object or simple container."""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return item["call_id"]
    if hasattr(item, "call_id"):
        return item.call_id
    if isinstance(item, (tuple, list)):
        return item[0]
    raise TypeError(f"Unsupported queued-call item: {item!r}")


def main():
    print("Loading project data...")

    data = load_all_data()
    commands = read_commands()

    calls = {
        row["call_id"]: row
        for row in data["calls"]
    }

    ambulances = data["ambulances"]
    crew_shifts = data["crew_shifts"]

    for ambulance in ambulances:
        ambulance["available_since"] = "0000-00-00 00:00:00"

    queue = QueueManager()
    trip_manager = TripManager(prepare_crew_shifts(crew_shifts))
    router = initialise_hospital_router("data")

    decisions = []
    charges = []
    compliance_rows = []

    # Keep each call/unit's original lifecycle as a template. These events
    # are added to the scheduler only after that unit has actually been
    # dispatched, so delayed calls can have their later events shifted too.
    lifecycle_by_trip = {}
    enroute_time_by_trip = {}
    no_patient_by_call = {}

    for item in commands:
        if item["command"] in LIFECYCLE_COMMANDS:
            call_id, unit_no, timestamp = item["args"]
            key = (call_id, int(unit_no))
            lifecycle_by_trip.setdefault(key, []).append(item)

            if item["command"] == "EN_ROUTE":
                enroute_time_by_trip[key] = parse_ts(timestamp)

        elif item["command"] == "NO_PATIENT":
            call_id, timestamp = item["args"]
            no_patient_by_call[call_id] = item

    enroute_time_by_call = {
        call_id: enroute_time_by_trip.get((call_id, 1))
        for call_id in calls
    }

    # Initial scheduler contains non-lifecycle commands plus EN_ROUTE
    # triggers. Other lifecycle events stay in the templates above.
    event_heap = []
    sequence = itertools.count()

    def push_event(item, event_time, order_line=None):
        if order_line is None:
            order_line = item["line"]
        heapq.heappush(
            event_heap,
            (event_time, order_line, next(sequence), item),
        )

    for item in commands:
        command = item["command"]
        args = item["args"]

        if command in LIFECYCLE_COMMANDS:
            if command == "EN_ROUTE":
                push_event(item, parse_ts(args[2]))
            continue

        if command == "CALL":
            event_time = parse_ts(args[1])
        elif command == "CANCEL":
            event_time = parse_ts(args[1])
        elif command == "NO_PATIENT":
            # NO_PATIENT belongs to the trip lifecycle and is scheduled
            # only after the call is actually dispatched.
            continue
        elif command == "DIVERSION":
            event_time = parse_ts(args[1])
        elif command in ("PRINT_QUEUE", "PRINT_FLEET"):
            event_time = parse_ts(args[0])
        elif command == "PRINT_COMPLIANCE":
            # Compliance requests are at the end of the source file and
            # contain a date, not a timestamp.
            event_time = datetime.max
        else:
            event_time = datetime.max

        push_event(item, event_time)

    activated_calls = set()
    eligible_for_retry = set()

    def make_call(call_id):
        call = calls[call_id].copy()
        severity, priority = classify_call(call)
        call["priority"] = priority
        call["severity"] = severity
        return call

    def activate_lifecycle(call_id, unit_numbers, dispatch_time,
                            delayed_from_enroute=False,
                            trigger_line_no=None):
        """Schedule the selected unit lifecycles at their effective times."""
        dispatch_dt = parse_ts(dispatch_time)

        for unit_no in unit_numbers:
            key = (call_id, unit_no)
            events = lifecycle_by_trip.get(key, [])

            if not events:
                decision = next(
                    (
                        entry for entry in reversed(decisions)
                        if entry["call_id"] == call_id
                        and entry["unit_no"] == unit_no
                        and entry["decision_ts"] == dispatch_time
                    ),
                    None,
                )

                if decision is None:
                    continue

                call = make_call(call_id)

                hospital = router.select_hospital(
                    float(call["latitude"]),
                    float(call["longitude"]),
                    get_hospital_specialty(call),
                )

                transport_minutes = get_hospital_transport_time(
                    hospital, dispatch_time
                )

                if transport_minutes is None:
                    continue

                start = parse_ts(dispatch_time)
                eta = int(decision["eta_minutes"])

                event_minutes = [
                    ("EN_ROUTE", 2),
                    ("ON_SCENE", eta),
                    ("TRANSPORTING", eta + 20),
                    ("AT_HOSPITAL", eta + 20 + transport_minutes),
                    ("HANDOVER", eta + 20 + transport_minutes + 15),
                    ("AVAILABLE", eta + 20 + transport_minutes + 15),
                ]

                for event_command, minutes in event_minutes:
                    event_time = start + timedelta(minutes=minutes)

                    scheduled_item = {
                        "command": event_command,
                        "args": [
                            call_id,
                            unit_no,
                            format_ts(event_time),
                        ],
                        "line": (
                            trigger_line_no
                            if trigger_line_no is not None
                            else 0
                        ),
                        "_effective_time": format_ts(event_time),
                    }

                    push_event(
                        scheduled_item,
                        event_time,
                        trigger_line_no if trigger_line_no is not None else 0,
                    )

                continue


            if delayed_from_enroute:
                original_anchor = enroute_time_by_trip.get(key)
                if original_anchor is None:
                    continue
                shift = dispatch_dt - original_anchor
            else:
                shift = timedelta(0)

            for original_item in events:
                original_args = original_item["args"]
                original_time = parse_ts(original_args[2])

                if delayed_from_enroute and original_time < original_anchor:
                    continue

                scheduled_item = dict(original_item)
                effective_time = original_time + shift
                scheduled_item["_effective_time"] = format_ts(effective_time)

                # A delayed EN_ROUTE happens immediately after the AVAILABLE
                # event that released the ambulance. Keep it after that
                # trigger even if its original source line was earlier.
                order_line = original_item["line"]
                if (
                    delayed_from_enroute
                    and effective_time == dispatch_dt
                    and trigger_line_no is not None
                ):
                    order_line = max(order_line, trigger_line_no + 0.5)

                push_event(scheduled_item, effective_time, order_line)

        # NO_PATIENT is a call-level event, but its time is tied to reaching
        # the scene. Shift it by the same delay as the trip when dispatch
        # had to wait in the queue.
        no_patient_item = no_patient_by_call.get(call_id)
        if no_patient_item is not None:
            original_time = parse_ts(no_patient_item["args"][1])
            if delayed_from_enroute:
                call_anchor = enroute_time_by_call.get(call_id)
                if call_anchor is not None:
                    original_time += dispatch_dt - call_anchor

            scheduled_item = dict(no_patient_item)
            scheduled_item["_effective_time"] = format_ts(original_time)
            no_patient_order = no_patient_item["line"]
            if (
                delayed_from_enroute
                and original_time == dispatch_dt
                and trigger_line_no is not None
            ):
                no_patient_order = max(
                    no_patient_order, trigger_line_no + 0.5
                )
            push_event(scheduled_item, original_time, no_patient_order)

        activated_calls.add(call_id)
        eligible_for_retry.discard(call_id)

    def try_dispatch(call_id, dispatch_time, delayed_from_enroute,
                     trigger_line_no=None):
        if call_id not in queue.pending or call_id in activated_calls:
            return False

        call = make_call(call_id)
        required_trip_minutes = None
        durations = []

        for key, events in lifecycle_by_trip.items():
            if key[0] != call_id:
                continue

            handover_time = None
            enroute_time = None

            for event in events:
                event_command = event["command"]
                event_call_id, event_unit_no, event_ts = event["args"]

                if event_command == "EN_ROUTE":
                    enroute_time = parse_ts(event_ts)

                elif event_command == "HANDOVER":
                    handover_time = parse_ts(event_ts)

            if handover_time is not None:
                anchor = parse_ts(dispatch_time)

                duration = (
                    handover_time - anchor
                ).total_seconds() / 60
                duration = (
                    handover_time - anchor
                ).total_seconds() / 60

                if duration > 0:
                    durations.append(duration)

        if durations:
            required_trip_minutes = max(durations)

        unit_numbers = dispatch_call(
            call, dispatch_time, queue, trip_manager,
            router, ambulances, data, decisions,
            required_trip_minutes=required_trip_minutes
        )

        if not unit_numbers:
            return False

        activate_lifecycle(
            call_id,
            unit_numbers,
            dispatch_time,
            delayed_from_enroute=delayed_from_enroute,
            trigger_line_no=trigger_line_no,
        )
        return True

    def retry_waiting_calls(now, trigger_line_no):
        # QueueManager supplies the authoritative priority order.
        for queued_item in list(queue.ordered_calls()):
            call_id = get_queue_call_id(queued_item)

            # Check whether this call has original journey events.
            has_original_template = any(
                key[0] == call_id
                for key in enroute_time_by_trip
            )

            if has_original_template:
                # Original lifecycle calls must wait for EN_ROUTE.
                if call_id not in eligible_for_retry:
                    continue

                delayed = True
            else:
                # Calls without templates get a generated lifecycle.
                delayed = False

            try_dispatch(
                call_id,
                format_ts(now),
                delayed_from_enroute=delayed,
                trigger_line_no=trigger_line_no,
            )


    print(f"Commands loaded: {len(commands)}")
    print(f"Calls loaded: {len(calls)}")
    print(f"Ambulances loaded: {len(ambulances)}")

    while event_heap:
        event_time, line_no, _, item = heapq.heappop(event_heap)
        command = item["command"]
        args = item["args"]

        queue.promote_overdue(event_time)

        try:
            # 1. NEW CALL
            if command == "CALL":
                call_id, timestamp = args

                if call_id not in calls:
                    print(f"Unknown call: {call_id}")
                    continue

                call = make_call(call_id)
                queue.add_call(
                    call_id,
                    call["priority"],
                    timestamp,
                    line_no,
                )

                try_dispatch(
                    call_id,
                    timestamp,
                    delayed_from_enroute=False,
                    trigger_line_no=line_no,
                )

            # 2. ORIGINAL EN_ROUTE TIME: first delayed-dispatch attempt
            elif command == "EN_ROUTE" and "_effective_time" not in item:
                call_id, unit_no, timestamp = args

                if call_id in activated_calls:
                    continue

                if call_id not in queue.pending:
                    continue

                # Do not retry calls that have no original EN_ROUTE
                # lifecycle template.
                if (call_id, int(unit_no)) not in enroute_time_by_trip:
                    continue

                eligible_for_retry.add(call_id)

                if not try_dispatch(
                    call_id,
                    timestamp,
                    delayed_from_enroute=True,
                    trigger_line_no=line_no,
                ):
                    print(
                        f"Dispatch unavailable for {call_id}/{unit_no} "
                        f"at {timestamp}; call remains queued"
                    )

            # 3. SCHEDULED TRIP LIFECYCLE EVENTS
            elif command in LIFECYCLE_COMMANDS and "_effective_time" in item:
                call_id, unit_no, _ = args
                unit_no = int(unit_no)
                trip_key = (call_id, unit_no)
                timestamp = item["_effective_time"]

                if trip_key not in trip_manager.trips:
                    print(
                        f"Status event skipped: no trip for "
                        f"{call_id}/{unit_no} ({command})"
                    )
                    continue

                trip = trip_manager.trips[trip_key]

                # Once cancelled or marked NO_PATIENT, ignore the
                # remaining planned journey events, but still accept
                # the later AVAILABLE event that returns the unit.
                if trip.outcome is not None and command != "AVAILABLE":
                    continue

                current_status = trip.status.value

                if current_status == command:
                    print(
                        f"Duplicate event ignored: "
                        f"{call_id}/{unit_no} ({command})"
                    )
                else:
                    trip_manager.update_status(
                        call_id,
                        unit_no,
                        command,
                        timestamp,
                    )

                if command == "AVAILABLE":
                    ambulance_id = trip_manager.trips[
                        trip_key
                    ].ambulance_id

                    for ambulance in ambulances:
                        if ambulance["ambulance_id"] == ambulance_id:
                            ambulance["available_since"] = timestamp
                            break

                    retry_waiting_calls(parse_ts(timestamp), line_no)
                    queue.record_available(timestamp, line_no)

            # 4. CANCEL
            elif command == "CANCEL":
                call_id, timestamp = args

                for key, trip in list(trip_manager.trips.items()):
                    if key[0] == call_id and trip.outcome is None:
                        trip_manager.cancel_trip(
                            call_id,
                            key[1],
                            timestamp,
                            allow_at_scene_timestamp=True,
                        )

                if call_id in queue.pending:
                    queue.cancel_call(call_id, timestamp, line_no)

                eligible_for_retry.discard(call_id)

            # 5. NO PATIENT FOUND
            elif command == "NO_PATIENT":
                call_id, timestamp = args
                timestamp = item.get("_effective_time", timestamp)

                for key, trip in list(trip_manager.trips.items()):
                    if (
                        key[0] == call_id
                        and trip.status.value == "ON_SCENE"
                        and trip.outcome is None
                    ):
                        trip_manager.mark_no_patient(
                            call_id,
                            key[1],
                            timestamp,
                        )

            # 6. HOSPITAL DIVERSION
            elif command == "DIVERSION":
                hospital_id, timestamp, state = args
                router.set_diversion(hospital_id, state)

            # 7. QUEUE REPORT
            elif command == "PRINT_QUEUE":
                timestamp = args[0]
                queue.record_snapshot(line_no, timestamp)

            # 8. FLEET REPORT
            elif command == "PRINT_FLEET":
                timestamp = args[0]
                print(f"\nFLEET STATUS — {timestamp}")

                for ambulance in ambulances:
                    ambulance_id = ambulance["ambulance_id"]
                    status = (
                        trip_manager.get_ambulance_status(ambulance_id)
                        or "AVAILABLE"
                    )
                    print(f"{ambulance_id}: {status}")

                        # 9. COMPLIANCE REPORT
            elif command == "PRINT_COMPLIANCE":
                report_date = args[0]

                targets = {
                    "P1": 8,
                    "P2": 15,
                    "P3": 30,
                    "P4": 60,
                }

                calls_by_priority = {
                    priority: []
                    for priority in targets
                }

                # Select calls belonging to the requested date.
                for call_id, original_call in calls.items():
                    if original_call["call_ts"][:10] != report_date:
                        continue

                    call = make_call(call_id)
                    calls_by_priority[call["priority"]].append(call_id)

                # Generate one report row for each priority.
                for priority, target_minutes in targets.items():
                    priority_call_ids = calls_by_priority[priority]

                    response_times = []
                    compliant_count = 0

                    for call_id in priority_call_ids:
                        call_time = parse_ts(calls[call_id]["call_ts"])
                        history = trip_manager.get_trip_history(call_id)

                        on_scene_times = [
                            parse_ts(event["ts"])
                            for event in history
                            if event["status"] == "ON_SCENE"
                        ]

                        if not on_scene_times:
                            continue

                        response_minutes = (
                            (min(on_scene_times) - call_time).total_seconds() / 60
                        )

                        response_times.append(response_minutes)

                        if response_minutes <= target_minutes:
                            compliant_count += 1

                    total_calls = len(priority_call_ids)

                    compliance_pct = (
                        round(compliant_count / total_calls * 100, 2)
                        if total_calls else 0
                    )

                    median_response = (
                        round(median(response_times), 2)
                        if response_times else ""
                    )

                    compliance_rows.append({
                        "date": report_date,
                        "priority": priority,
                        "calls": total_calls,
                        "compliant": compliant_count,
                        "compliance_pct": compliance_pct,
                        "median_response_minutes": median_response,
                    })

                    print(
                        f"Compliance report generated for {report_date}, "
                        f"priority {priority}"
                    )

        except (ValueError, KeyError, IndexError, TypeError):
            import traceback
            traceback.print_exc()
            raise

    # EXPORT DISPATCH DECISIONS
    write_csv(
        OUTPUT_DIR / "dispatch_decisions.csv",
        decisions,
        [
            "call_id", "priority", "decision_ts",
            "ambulance_id", "unit_no", "eta_minutes",
            "hospital_id", "reasons",
        ],
    )

    # EXPORT QUEUE HISTORY
    queue.export_queue_states(OUTPUT_DIR / "queue_states.csv")

    # EXPORT TRIP HISTORY
    trip_history = []
    for call_id in trip_manager.history:
        trip_history.extend(trip_manager.get_trip_history(call_id))

    write_csv(
        OUTPUT_DIR / "trip_history.csv",
        trip_history,
        ["call_id", "unit_no", "ambulance_id", "status", "ts"],
    )

    # GENERATE BILLING REPORT
    ambulance_by_id = {
        ambulance["ambulance_id"]: ambulance
        for ambulance in ambulances
    }

    for call_id, original_call in calls.items():
        call = make_call(call_id)

        # Find the first unit actually dispatched for this call.
        dispatched_decisions = [
            decision for decision in decisions
            if decision["call_id"] == call_id
            and decision["ambulance_id"]
        ]

        if not dispatched_decisions:
            charges.append({
                "call_id": call_id,
                "ambulance_type": "",
                "base_charge": 0,
                "transport_km": 0,
                "km_charge": 0,
                "callout_fee": 0,
                "waiver": 0,
                "government_share": 0,
                "hospital_wait_charge": 0,
                "patient_amount": 0,
            })
            continue

        primary_decision = dispatched_decisions[0]
        unit_no = int(primary_decision["unit_no"])

        trip = trip_manager.trips.get((call_id, unit_no))

        if trip is None:
            continue

        ambulance = ambulance_by_id[primary_decision["ambulance_id"]]
        ambulance_type = ambulance["ambulance_type"]

        trip_status = trip.status.value

        if trip.outcome is None:
            outcome = None
        elif trip.outcome.value == "CANCEL":
            outcome = "CANCELLED"
        else:
            outcome = trip.outcome.value

        # Calculate actual distance to the selected hospital.
        transport_km = 0

        hospital_id = primary_decision["hospital_id"]
        hospital = router.hospitals.get(hospital_id)

        if hospital is not None:
            transport_km = haversine_km(
                float(original_call["latitude"]),
                float(original_call["longitude"]),
                float(hospital.latitude),
                float(hospital.longitude),
            )

        # Calculate hospital waiting time.
        history = trip_manager.get_trip_history(call_id, unit_no)

        hospital_arrival = None
        handover_time = None

        for event in history:
            if event["status"] == "AT_HOSPITAL":
                hospital_arrival = parse_ts(event["ts"])

            elif event["status"] == "HANDOVER":
                handover_time = parse_ts(event["ts"])

        hospital_wait_minutes = 0

        if hospital_arrival and handover_time:
            hospital_wait_minutes = (
                handover_time - hospital_arrival
            ).total_seconds() / 60

        # Do not bill trips that are still in progress.
        if outcome is None:
            charges.append({
                "call_id": call_id,
                "ambulance_type": ambulance_type,
                "base_charge": 0,
                "transport_km": 0,
                "km_charge": 0,
                "callout_fee": 0,
                "waiver": 0,
                "government_share": 0,
                "hospital_wait_charge": 0,
                "patient_amount": 0,
            })
            continue

        bill = calculate_bill(
            ambulance_type=ambulance_type,
            trip_status=trip_status,
            priority=call["priority"],
            transport_distance_km=transport_km,
            is_bpl=original_call["bpl"].strip().lower() == "true",
            government_referred=(
                original_call["government_referred"].strip().lower()
                == "true"
            ),
            outcome=outcome,
            hospital_wait_minutes=hospital_wait_minutes,
        )

        charges.append({
            "call_id": call_id,
            "ambulance_type": ambulance_type,
            "base_charge": bill.base_charge,
            "transport_km": transport_km,
            "km_charge": bill.transport_charge,
            "callout_fee": bill.call_out_fee,
            "waiver": bill.waived_amount,
            "government_share": bill.government_due,
            "hospital_wait_charge": bill.hospital_due,
            "patient_amount": bill.patient_due,
        })

    # EXPORT CHARGES REPORT
    write_csv(
        OUTPUT_DIR / "charges.csv",
        charges,
        [
            "call_id",
            "ambulance_type",
            "base_charge",
            "transport_km",
            "km_charge",
            "callout_fee",
            "waiver",
            "government_share",
            "hospital_wait_charge",
            "patient_amount",
        ],
    )

    # EXPORT COMPLIANCE REPORT
    write_csv(
        OUTPUT_DIR / "compliance.csv",
        compliance_rows,
        [
            "date",
            "priority",
            "calls",
            "compliant",
            "compliance_pct",
            "median_response_minutes",
        ],
    )
    print("\nPROCESSING SUMMARY")
    print("------------------")
    print(f"Dispatch decisions: {len(decisions)}")
    print(f"Trip events: {len(trip_history)}")
    print(f"Calls still queued: {len(queue.pending)}")
    print("Generated dispatch_decisions.csv")
    print("Generated queue_states.csv")
    print("Generated trip_history.csv")


if __name__ == "__main__":
    main()
