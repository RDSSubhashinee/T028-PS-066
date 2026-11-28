import csv
import heapq
import itertools
from pathlib import Path
from datetime import datetime, timedelta

from src.data_loader import load_all_data
from src.triage import classify_call
from src.dispatch import select_ambulances, initialise_hospital_router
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
                  router, ambulances, data, decisions):
    available = []

    for ambulance in ambulances:
        status = trip_manager.get_ambulance_status(
            ambulance["ambulance_id"]
        )

        if status in (None, "AVAILABLE"):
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

    created_unit_numbers = []

    for unit_no, ambulance in enumerate(selected_units, start=1):
        expected_end = (
            parse_ts(call_time)
            + timedelta(minutes=ambulance["eta"] + 20 + 15)
        )

        trip_manager.create_trip(
            call["call_id"],
            unit_no,
            ambulance["ambulance_id"],
            call_time,
            expected_end,
        )
        created_unit_numbers.append(unit_no)

        from src.dispatch import get_hospital_specialty

        hospital = router.select_hospital(
            float(call["latitude"]),
            float(call["longitude"]),
            get_hospital_specialty(call),
        )

        decisions.append({
            "call_id": call["call_id"],
            "priority": call["priority"],
            "decision_ts": call_time,
            "ambulance_id": ambulance["ambulance_id"],
            "unit_no": unit_no,
            "eta_minutes": ambulance["eta"],
            "hospital_id": hospital.hospital_id if hospital else "",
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
        unit_numbers = dispatch_call(
            call,
            dispatch_time,
            queue,
            trip_manager,
            router,
            ambulances,
            data,
            decisions,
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
        # QueueManager supplies the authoritative priority/requeue order.
        for queued_item in list(queue.ordered_calls()):
            call_id = get_queue_call_id(queued_item)

            # A call becomes retry-eligible only after its original
            # EN_ROUTE time has arrived and an attempt has failed.
            if call_id not in eligible_for_retry:
                continue

            try_dispatch(
                call_id,
                format_ts(now),
                delayed_from_enroute=True,
                trigger_line_no=trigger_line_no,
            )

    print(f"Commands loaded: {len(commands)}")
    print(f"Calls loaded: {len(calls)}")
    print(f"Ambulances loaded: {len(ambulances)}")

    while event_heap:
        event_time, line_no, _, item = heapq.heappop(event_heap)
        command = item["command"]
        args = item["args"]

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

                unit_numbers = dispatch_call(
                    call,
                    timestamp,
                    queue,
                    trip_manager,
                    router,
                    ambulances,
                    data,
                    decisions,
                )

                if unit_numbers:
                    activate_lifecycle(
                        call_id,
                        unit_numbers,
                        timestamp,
                        delayed_from_enroute=False,
                    )
                else:
                    print(
                        f"{call_id} added to queue ({call['priority']})"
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
                    queue.cancel_call(call_id)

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
                print(f"Compliance report requested: {args[0]}")

        except (ValueError, KeyError, IndexError, TypeError) as error:
            print(
                f"Error at command line {line_no} "
                f"({command}): {error}"
            )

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
