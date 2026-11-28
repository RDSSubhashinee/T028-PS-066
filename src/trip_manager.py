"""Ambulance trip lifecycle manager for PS-066 (T028).

This module tracks trip status events, timestamps, special outcomes and crew
shift eligibility. It uses only the Python standard library.

Important policy note:
- The sample pack documents crew shift start/end timestamps and demonstrates
  that a trip ending at exactly 12 hours of continuous duty is permitted.
- The sample pack alone does not define a separate mandatory-break duration or
  break schedule. Those values can be supplied through CrewPolicy when the
  complete BR rules are available; no unsupported break duration is assumed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional, Iterable

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


class TripStatus(str, Enum):
    DISPATCHED = "DISPATCHED"
    EN_ROUTE = "EN_ROUTE"
    ON_SCENE = "ON_SCENE"
    TRANSPORTING = "TRANSPORTING"
    AT_HOSPITAL = "AT_HOSPITAL"
    HANDOVER = "HANDOVER"
    AVAILABLE = "AVAILABLE"


class TripOutcome(str, Enum):
    CANCELLED = "CANCEL"
    NO_PATIENT = "NO_PATIENT"
    COMPLETED = "COMPLETED"


# The normal lifecycle. AVAILABLE is reached after HANDOVER, or after a
# cancelled/no-patient unit has actually returned to service.
_ALLOWED_TRANSITIONS = {
    TripStatus.DISPATCHED: {TripStatus.EN_ROUTE, TripStatus.AVAILABLE},
    TripStatus.EN_ROUTE: {TripStatus.ON_SCENE, TripStatus.AVAILABLE},
    TripStatus.ON_SCENE: {TripStatus.TRANSPORTING, TripStatus.AVAILABLE},
    TripStatus.TRANSPORTING: {TripStatus.AT_HOSPITAL},
    TripStatus.AT_HOSPITAL: {TripStatus.HANDOVER},
    TripStatus.HANDOVER: {TripStatus.AVAILABLE},
    TripStatus.AVAILABLE: set(),
}


@dataclass(frozen=True)
class CrewPolicy:
    """Crew constraints; configure break values from the authoritative brief.

    max_continuous_duty_hours=12 is supported by the sample pack's EC-04:
    a trip ending exactly at 12 hours is allowed, so the comparison is > 12.
    If a break is required, set break_duration_minutes and call
    record_break() when the crew actually takes it.
    """
    max_continuous_duty_hours: float = 12.0
    break_duration_minutes: Optional[int] = None


@dataclass
class CrewShift:
    crew_id: str
    ambulance_id: str
    shift_start: datetime
    shift_end: datetime
    break_until: Optional[datetime] = None

    @classmethod
    def from_strings(cls, crew_id: str, ambulance_id: str,
                     shift_start_ts: str, shift_end_ts: str) -> "CrewShift":
        return cls(crew_id, ambulance_id,
                   parse_timestamp(shift_start_ts),
                   parse_timestamp(shift_end_ts))


@dataclass
class TripEvent:
    call_id: str
    unit_no: int
    ambulance_id: str
    event: str
    timestamp: datetime
    crew_id: Optional[str] = None

    def as_dict(self) -> dict:
        return {
            "call_id": self.call_id,
            "unit_no": self.unit_no,
            "ambulance_id": self.ambulance_id,
            "status": self.event,
            "ts": format_timestamp(self.timestamp),
        }


@dataclass
class AmbulanceTrip:
    call_id: str
    unit_no: int
    ambulance_id: str
    crew_id: Optional[str]
    status: TripStatus
    created_at: datetime
    events: List[TripEvent] = field(default_factory=list)
    outcome: Optional[TripOutcome] = None
    outcome_at: Optional[datetime] = None


class TripError(ValueError):
    """Raised when a trip event violates lifecycle or crew rules."""


def parse_timestamp(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.strptime(value, TIMESTAMP_FORMAT)


def format_timestamp(value: datetime) -> str:
    return value.strftime(TIMESTAMP_FORMAT)


class TripManager:
    def __init__(self, crew_shifts: Optional[Iterable[CrewShift]] = None,
                 crew_policy: Optional[CrewPolicy] = None):
        self.crew_shifts = list(crew_shifts or [])
        self.crew_policy = crew_policy or CrewPolicy()
        self.trips: Dict[tuple[str, int], AmbulanceTrip] = {}
        self.history: Dict[str, List[TripEvent]] = {}
        self.ambulance_status: Dict[str, TripStatus] = {}

    def _shift_for(self, ambulance_id: str, at: datetime) -> Optional[CrewShift]:
        matches = [s for s in self.crew_shifts
                   if s.ambulance_id == ambulance_id
                   and s.shift_start <= at < s.shift_end]
        return max(matches, key=lambda s: s.shift_start) if matches else None

    def check_crew_duty(self, ambulance_id: str, at: str | datetime,
                        expected_trip_end: str | datetime | None = None) -> CrewShift:
        """Return the active shift or raise TripError if crew is not eligible."""
        at_dt = parse_timestamp(at)
        shift = self._shift_for(ambulance_id, at_dt)
        if shift is None:
            raise TripError(f"No crew assigned to {ambulance_id} at {format_timestamp(at_dt)}")

        if shift.break_until and at_dt < shift.break_until:
            raise TripError(f"Crew {shift.crew_id} is on break until {format_timestamp(shift.break_until)}")

        end_dt = parse_timestamp(expected_trip_end) if expected_trip_end else at_dt
        if end_dt > shift.shift_end:
            raise TripError(f"Trip would exceed crew shift end {format_timestamp(shift.shift_end)}")

        duty_hours = (end_dt - shift.shift_start).total_seconds() / 3600
        if duty_hours > self.crew_policy.max_continuous_duty_hours:
            raise TripError(
                f"Crew {shift.crew_id} would exceed "
                f"{self.crew_policy.max_continuous_duty_hours:g} hours of continuous duty"
            )
        return shift

    def record_break(self, ambulance_id: str, start: str | datetime) -> datetime:
        """Record a crew break using the configured policy duration."""
        if self.crew_policy.break_duration_minutes is None:
            raise TripError("Break duration is not configured; use the duration from the BR rules")
        start_dt = parse_timestamp(start)
        shift = self._shift_for(ambulance_id, start_dt)
        if shift is None:
            raise TripError(f"No active crew for {ambulance_id} at break start")
        shift.break_until = start_dt + timedelta(minutes=self.crew_policy.break_duration_minutes)
        return shift.break_until

    def create_trip(self, call_id: str, unit_no: int, ambulance_id: str,
                    dispatched_at: str | datetime,
                    expected_trip_end: str | datetime | None = None) -> AmbulanceTrip:
        """Create a trip in DISPATCHED state and save its first timestamp."""
        key = (call_id, unit_no)
        if key in self.trips:
            raise TripError(f"Trip {call_id}/{unit_no} already exists")
        ts = parse_timestamp(dispatched_at)
        shift = self.check_crew_duty(ambulance_id, ts, expected_trip_end)
        if self.ambulance_status.get(ambulance_id) not in (None, TripStatus.AVAILABLE):
            raise TripError(f"Ambulance {ambulance_id} is not AVAILABLE")

        trip = AmbulanceTrip(call_id, unit_no, ambulance_id, shift.crew_id,
                             TripStatus.DISPATCHED, ts)
        self.trips[key] = trip
        self._record(trip, TripStatus.DISPATCHED.value, ts)
        self.ambulance_status[ambulance_id] = TripStatus.DISPATCHED
        return trip

    def update_status(self, call_id: str, unit_no: int, new_status: str | TripStatus,
                      timestamp: str | datetime) -> AmbulanceTrip:
        """Apply a valid lifecycle transition and append its timestamp event."""
        trip = self._get_trip(call_id, unit_no)
        status = TripStatus(new_status)
        ts = parse_timestamp(timestamp)
        self._check_event_time(trip, ts)
        if status not in _ALLOWED_TRANSITIONS[trip.status]:
            raise TripError(f"Invalid transition: {trip.status.value} -> {status.value}")
        if status == TripStatus.AVAILABLE and trip.outcome is None and trip.status != TripStatus.HANDOVER:
            raise TripError("A normal trip can become AVAILABLE only after HANDOVER")
        if status != TripStatus.AVAILABLE:
            self.check_crew_duty(trip.ambulance_id, ts)
        trip.status = status
        self._record(trip, status.value, ts)
        self.ambulance_status[trip.ambulance_id] = status
        if status == TripStatus.AVAILABLE:
            trip.outcome = trip.outcome or TripOutcome.COMPLETED
        return trip

    
    def cancel_trip(
        self,
        call_id: str,
        unit_no: int,
        timestamp: str | datetime,
        allow_at_scene_timestamp: bool = False
    ) -> AmbulanceTrip:

        key = (call_id, unit_no)

        if key not in self.trips:
            raise TripError(f"Unknown trip: {call_id}/{unit_no}")

        trip = self.trips[key]
        ts = parse_timestamp(timestamp)

        self._check_event_time(trip, ts)

        if trip.outcome is not None:
            raise TripError("Trip already has a final outcome")

        # Cancellation is normally allowed only before ON_SCENE.
        # The controller may allow it at the exact ON_SCENE timestamp.
        if trip.status not in (TripStatus.DISPATCHED, TripStatus.EN_ROUTE):
            if not (
                allow_at_scene_timestamp
                and trip.status == TripStatus.ON_SCENE
                and trip.events
                and ts == trip.events[-1].timestamp
            ):
                raise TripError(
                    "CANCEL is accepted only before ON_SCENE"
                )

        trip.outcome = TripOutcome.CANCELLED
        trip.outcome_at = ts
        self._record(trip, "CANCEL", ts)

        return trip


    def mark_no_patient(self, call_id: str, unit_no: int,
                        timestamp: str | datetime) -> AmbulanceTrip:
        """Record NO_PATIENT when the crew has reached the scene."""
        trip = self._get_trip(call_id, unit_no)
        ts = parse_timestamp(timestamp)
        self._check_event_time(trip, ts)
        if trip.status != TripStatus.ON_SCENE:
            raise TripError("NO_PATIENT can be recorded only while ON_SCENE")
        if trip.outcome is not None:
            raise TripError("Trip already has a terminal outcome")
        trip.outcome = TripOutcome.NO_PATIENT
        trip.outcome_at = ts
        self._record(trip, TripOutcome.NO_PATIENT.value, ts)
        return trip

    def _get_trip(self, call_id: str, unit_no: int) -> AmbulanceTrip:
        try:
            return self.trips[(call_id, unit_no)]
        except KeyError:
            raise TripError(f"Unknown trip {call_id}/{unit_no}") from None

    @staticmethod
    def _check_event_time(trip: AmbulanceTrip, ts: datetime) -> None:
        if trip.events and ts < trip.events[-1].timestamp:
            raise TripError("Event timestamp cannot be earlier than the previous trip event")

    def _record(self, trip: AmbulanceTrip, event: str, ts: datetime) -> None:
        record = TripEvent(trip.call_id, trip.unit_no, trip.ambulance_id,
                           event, ts, trip.crew_id)
        trip.events.append(record)
        self.history.setdefault(trip.call_id, []).append(record)

    def get_trip_history(self, call_id: str, unit_no: int | None = None) -> List[dict]:
        """Return timestamped history for a whole call or one dispatched unit."""
        events = self.history.get(call_id, [])
        if unit_no is not None:
            events = [e for e in events if e.unit_no == unit_no]
        return [event.as_dict() for event in events]

    def get_ambulance_status(self, ambulance_id: str) -> Optional[str]:
        status = self.ambulance_status.get(ambulance_id)
        return status.value if status else None

    def load_shifts_from_csv(self, csv_path: str) -> None:
        """Load crew_shifts.csv rows into this manager before creating trips."""
        import csv
        with open(csv_path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                self.crew_shifts.append(CrewShift.from_strings(
                    row["crew_id"], row["ambulance_id"],
                    row["shift_start_ts"], row["shift_end_ts"]
                ))


if __name__ == "__main__":
    # Small smoke-test / usage example. Run: python trip_manager.py
    shifts = [CrewShift.from_strings(
        "CRW-01", "AMB-01", "2026-10-07 00:00:00", "2026-10-07 12:00:00"
    )]
    manager = TripManager(shifts)
    manager.create_trip("CALL-1001", 1, "AMB-01", "2026-10-07 08:00:00")
    for status, ts in [
        ("EN_ROUTE", "2026-10-07 08:02:00"),
        ("ON_SCENE", "2026-10-07 08:15:00"),
        ("TRANSPORTING", "2026-10-07 08:20:00"),
        ("AT_HOSPITAL", "2026-10-07 08:45:00"),
        ("HANDOVER", "2026-10-07 09:00:00"),
        ("AVAILABLE", "2026-10-07 09:15:00"),
    ]:
        manager.update_status("CALL-1001", 1, status, ts)
    for row in manager.get_trip_history("CALL-1001"):
        print(row)
