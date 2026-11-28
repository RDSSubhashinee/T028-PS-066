"""
Hospital selection and diversion handling for the PS-066 Ambulance Dispatch Engine.

Expected CSV schemas (from the sample-data pack):
    hospitals.csv:
        hospital_id,hospital_name,latitude,longitude,specialties,on_diversion
    hospital_beds.csv:
        hospital_id,specialty,beds_available

The router is deliberately independent of the dispatch engine.  Import
HospitalRouter in the dispatch module and call select_hospital() when a unit
starts transport.  Call set_diversion()/handle_diversion() when a DIVERSION
command is processed.

25 km bed rule implemented here:
    Prefer a hospital with an available bed within 25 km, even if a closer
    specialty-capable hospital has no bed.  If no bed-available hospital is
    within 25 km, select the nearest bed-available suitable hospital outside
    the radius.  A hospital on diversion is never eligible.
This makes the 25 km rule a bed-aware selection preference, not permission to
send a patient to a hospital with zero beds.
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple, Union


EARTH_RADIUS_KM = 6371.0
BED_OVERRIDE_RADIUS_KM = 25.0
REROUTE_MINUTES = 5.0
DEFAULT_TRANSPORT_SPEED_KMPH = 40.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in km, rounded to 2 decimal places."""
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dlat = math.radians(float(lat2) - float(lat1))
    dlon = math.radians(float(lon2) - float(lon1))
    a = (math.sin(dlat / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dlon / 2) ** 2)
    return round(EARTH_RADIUS_KM * 2 * math.atan2(
        math.sqrt(a), math.sqrt(1 - a)
    ), 2)


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "on"}


def _normalise_specialty(value: str) -> str:
    return str(value).strip().upper()


@dataclass
class Hospital:
    hospital_id: str
    hospital_name: str
    latitude: float
    longitude: float
    specialties: set
    on_diversion: bool = False


@dataclass
class HospitalChoice:
    hospital_id: str
    hospital_name: str
    distance_km: float
    beds_available: int
    specialty: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "hospital_id": self.hospital_id,
            "hospital_name": self.hospital_name,
            "distance_km": self.distance_km,
            "beds_available": self.beds_available,
            "specialty": self.specialty,
            "reason": self.reason,
        }


class HospitalRouter:
    """Loads hospital data, selects destinations and reroutes on diversion."""

    def __init__(
        self,
        hospitals: Iterable[dict],
        beds: Iterable[dict],
        bed_override_radius_km: float = BED_OVERRIDE_RADIUS_KM,
        reroute_threshold_minutes: float = REROUTE_MINUTES,
    ):
        self.hospitals: Dict[str, Hospital] = {}
        self.beds: Dict[Tuple[str, str], int] = {}
        self.bed_override_radius_km = float(bed_override_radius_km)
        self.reroute_threshold_minutes = float(reroute_threshold_minutes)

        for row in hospitals:
            hid = str(row["hospital_id"]).strip()
            specialties = {
                _normalise_specialty(s)
                for s in str(row.get("specialties", "")).split(";")
                if s.strip()
            }
            self.hospitals[hid] = Hospital(
                hospital_id=hid,
                hospital_name=str(row.get("hospital_name", hid)),
                latitude=float(row["latitude"]),
                longitude=float(row["longitude"]),
                specialties=specialties,
                on_diversion=_as_bool(row.get("on_diversion", False)),
            )

        for row in beds:
            key = (
                str(row["hospital_id"]).strip(),
                _normalise_specialty(row["specialty"]),
            )
            self.beds[key] = int(row.get("beds_available", 0))

    @classmethod
    def from_csv(
        cls,
        hospitals_csv: Union[str, Path],
        beds_csv: Union[str, Path],
        **kwargs,
    ) -> "HospitalRouter":
        """Create a router directly from the two sample-data CSV files."""
        with open(hospitals_csv, newline="", encoding="utf-8-sig") as f:
            hospitals = list(csv.DictReader(f))
        with open(beds_csv, newline="", encoding="utf-8-sig") as f:
            beds = list(csv.DictReader(f))
        return cls(hospitals, beds, **kwargs)

    def set_diversion(self, hospital_id: str, state: Union[str, bool]) -> None:
        """Apply DIVERSION|hospital_id|timestamp|ON/OFF to live hospital state."""
        hid = str(hospital_id).strip()
        if hid not in self.hospitals:
            raise KeyError("Unknown hospital_id: {}".format(hid))
        self.hospitals[hid].on_diversion = (
            _as_bool(state) if isinstance(state, bool)
            else str(state).strip().upper() == "ON"
        )

    def get_beds(self, hospital_id: str, specialty: str) -> int:
        return self.beds.get(
            (str(hospital_id), _normalise_specialty(specialty)), 0
        )

    def reserve_bed(self, hospital_id: str, specialty: str) -> bool:
        """Reserve one bed for a transported patient; return False if none."""
        key = (str(hospital_id), _normalise_specialty(specialty))
        available = self.beds.get(key, 0)
        if available <= 0:
            return False
        self.beds[key] = available - 1
        return True

    def release_bed(self, hospital_id: str, specialty: str) -> None:
        """Increase the bed count when a reservation is cancelled/released."""
        key = (str(hospital_id), _normalise_specialty(specialty))
        self.beds[key] = self.beds.get(key, 0) + 1

    def _candidates(
        self, latitude: float, longitude: float, specialty: str
    ) -> List[HospitalChoice]:
        specialty = _normalise_specialty(specialty)
        candidates = []

        for hospital in self.hospitals.values():
            # A diverted hospital must never be selected.
            if hospital.on_diversion:
                continue
            if specialty not in hospital.specialties:
                continue

            beds = self.get_beds(hospital.hospital_id, specialty)
            # A patient must have a bed at the destination.
            if beds <= 0:
                continue

            distance = haversine_km(
                latitude, longitude, hospital.latitude, hospital.longitude
            )
            candidates.append(HospitalChoice(
                hospital_id=hospital.hospital_id,
                hospital_name=hospital.hospital_name,
                distance_km=distance,
                beds_available=beds,
                specialty=specialty,
                reason="NEAREST_WITH_AVAILABLE_BED",
            ))

        return sorted(candidates, key=lambda c: (c.distance_km, c.hospital_id))

    def select_hospital(
        self,
        latitude: float,
        longitude: float,
        specialty: str,
        reserve_bed: bool = False,
    ) -> Optional[HospitalChoice]:
        """
        Select the nearest non-diverted hospital with the required specialty
        and a free bed.

        The 25 km override: if the nearest specialty-capable hospital is full,
        a farther hospital with a free bed is preferred when it is within
        25 km. If none is within 25 km, the nearest bed-available hospital
        outside 25 km is selected. The patient is never sent to a full hospital.
        """
        specialty = _normalise_specialty(specialty)
        candidates = self._candidates(latitude, longitude, specialty)

        # Find all non-diverted hospitals with the required specialty.
        capable = []

        for hospital in self.hospitals.values():
            if hospital.on_diversion:
                continue
            if specialty not in hospital.specialties:
                continue

            distance = haversine_km(
                latitude, longitude,
                hospital.latitude, hospital.longitude
            )
            beds = self.get_beds(hospital.hospital_id, specialty)

            capable.append(HospitalChoice(
                hospital_id=hospital.hospital_id,
                hospital_name=hospital.hospital_name,
                distance_km=distance,
                beds_available=beds,
                specialty=specialty,
                reason="OVERRIDE_BEDS",
            ))

        # Prefer hospitals with available beds within 25 km.
        within_radius = [
            c for c in candidates
            if c.distance_km <= self.bed_override_radius_km
        ]

        if within_radius:
            selected = within_radius[0]
            capable.sort(key=lambda c: (c.distance_km, c.hospital_id))

            if capable and selected.hospital_id != capable[0].hospital_id:
                selected.reason = "OVERRIDE_BEDS"
            else:
                selected.reason = "NEAREST_AVAILABLE_BED"

        elif capable:
            capable.sort(key=lambda c: (c.distance_km, c.hospital_id))
            selected = capable[0]
            selected.reason = "OVERRIDE_BEDS"

        else:
            return None

        if reserve_bed and selected.beds_available > 0:
            self.reserve_bed(selected.hospital_id, specialty)
            selected.beds_available -= 1

        return selected

    def handle_diversion(
        self,
        current_hospital_id: str,
        ambulance_latitude: float,
        ambulance_longitude: float,
        specialty: str,
        transport_speed_kmph: float = DEFAULT_TRANSPORT_SPEED_KMPH,
        reserve_bed: bool = False,
    ) -> Optional[HospitalChoice]:
        """
        Re-evaluate a destination after a DIVERSION ON event.

        Rerouting occurs only when the current destination is on diversion
        AND the ambulance is more than 5 minutes from it. At exactly 5
        minutes (or less), the existing destination is retained, matching
        the sample pack's EC-06 boundary case.

        Returns a new HospitalChoice when rerouted; otherwise returns None.
        """
        current = self.hospitals.get(str(current_hospital_id))
        if current is None:
            raise KeyError("Unknown hospital_id: {}".format(current_hospital_id))
        if not current.on_diversion:
            return None

        speed = float(transport_speed_kmph)
        if speed <= 0:
            raise ValueError("transport_speed_kmph must be greater than zero")

        remaining_km = haversine_km(
            ambulance_latitude, ambulance_longitude,
            current.latitude, current.longitude
        )
        remaining_minutes = (remaining_km / speed) * 60.0

        if remaining_minutes <= self.reroute_threshold_minutes:
            return None

        replacement = self.select_hospital(
            ambulance_latitude,
            ambulance_longitude,
            specialty,
            reserve_bed=reserve_bed,
        )
        if replacement is not None:
            replacement.reason = "REROUTED_DIVERSION"
        return replacement


def load_hospital_router(data_directory: Union[str, Path]) -> HospitalRouter:
    """Convenience loader for a directory containing hospitals.csv and hospital_beds.csv."""
    directory = Path(data_directory)
    return HospitalRouter.from_csv(
        directory / "hospitals.csv",
        directory / "hospital_beds.csv",
    )


# Simple direct-use example:
# router = load_hospital_router("path/to/T028-PS-066-sample-data")
# choice = router.select_hospital(12.95, 77.58, "TRAUMA")
# if choice:
#     print(choice.to_dict())
# router.set_diversion("HSP-03", "ON")
# new_destination = router.handle_diversion(
#     "HSP-03", 12.95, 77.58, "STROKE"
# )
