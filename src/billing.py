"""
Billing and charge calculation for T028 – PS-066 Ambulance Dispatch Engine.

Business rules implemented
---------------------------
BR-BILL-01: Base charge is determined by ambulance capability:
             BLS = Rs 1,500; ALS = Rs 3,000; NEONATAL = Rs 4,000.
BR-BILL-02: A completed patient transport incurs Rs 25 per transport kilometre.
BR-BILL-03: A P1 trip for a patient flagged BPL is fully waived.
BR-BILL-04: A government-referred trip is billed to the government account at
             70% of the standard trip charge (base + distance charge).
BR-BILL-05: A call cancelled before ON_SCENE incurs no call-out charge.
BR-BILL-06: A cancellation at/after ON_SCENE, or a NO_PATIENT_FOUND outcome,
             incurs a Rs 500 call-out fee unless the caller is government-referred.
BR-BILL-07: Hospital waiting beyond 30 minutes is billed to the hospital, not
             the patient, at Rs 200 for each started 15-minute block.
             Thus 30 minutes = Rs 0, 31–45 minutes = Rs 200, 46–60 = Rs 400.

Notes
-----
* All amounts are integer rupees. Distance may be fractional; the distance
  charge is rounded to the nearest rupee using Python's round() behaviour.
* The government 70% rate is applied to the standard trip charge and rounded
  to the nearest rupee. Hospital waiting charges remain a separate hospital
  liability and are not included in the government/patient trip amount.
* A P1+BPL waiver applies to the standard patient trip charge. Hospital waiting
  remains payable by the hospital because the requirement assigns that charge
  to the hospital, not the patient.
* The module is deliberately independent of the project's trip/model classes.
  Call calculate_bill() with the relevant values from the trip record.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil, isfinite
from typing import Literal


BASE_CHARGES: dict[str, int] = {
    "BLS": 1_500,
    "ALS": 3_000,
    "NEONATAL": 4_000,
}
TRANSPORT_RATE_PER_KM = 25
GOVERNMENT_BILLING_RATE = 0.70
CALL_OUT_FEE = 500
HOSPITAL_WAIT_FREE_MINUTES = 30
HOSPITAL_WAIT_BLOCK_MINUTES = 15
HOSPITAL_WAIT_RATE_PER_BLOCK = 200


@dataclass(frozen=True)
class Bill:
    """A complete, itemised billing result; amounts are in whole rupees."""

    base_charge: int
    transport_charge: int
    standard_trip_charge: int
    patient_due: int
    government_due: int
    hospital_due: int
    waived_amount: int
    call_out_fee: int
    hospital_wait_blocks: int

    @property
    def total_collected(self) -> int:
        """Amount payable across all responsible accounts."""
        return self.patient_due + self.government_due + self.hospital_due

    @property
    def total_charge_before_waiver(self) -> int:
        """Trip, call-out and hospital-wait charges before any waiver/discount."""
        return (
            self.standard_trip_charge
            + self.call_out_fee
            + self.hospital_due
        )


def _normalise(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip().upper()


def _validate_non_negative_number(value: float, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{field_name} must be a number")
    value = float(value)
    if not isfinite(value) or value < 0:
        raise ValueError(f"{field_name} must be a finite, non-negative number")
    return value


def calculate_bill(
    *,
    ambulance_type: str,
    trip_status: str,
    priority: str,
    transport_distance_km: float = 0,
    is_bpl: bool = False,
    government_referred: bool = False,
    outcome: str = "COMPLETED",
    hospital_wait_minutes: float = 0,
) -> Bill:
    """
    Calculate charges for one ambulance call/trip.

    Args:
        ambulance_type: BLS, ALS or NEONATAL.
        trip_status: Latest/final trip status. Used to determine whether a
            cancellation occurred before or at/after ON_SCENE.
        priority: P1, P2, P3 or P4.
        transport_distance_km: Actual patient-transport distance in km.
            Used for completed transports only.
        is_bpl: Whether the patient is flagged BPL.
        government_referred: Whether the caller/case is government-referred.
        outcome: COMPLETED, CANCELLED, NO_PATIENT_FOUND, or NO_PATIENT.
        hospital_wait_minutes: Minutes waited at hospital.

    Returns:
        Bill: itemised charges and the account responsible for each amount.

    Raises:
        ValueError / TypeError for unsupported values or invalid inputs.

    Billing interpretation:
        * COMPLETED: base + per-km charge; apply P1+BPL waiver or government
          70% billing as applicable.
        * CANCELLED before ON_SCENE: no call-out fee.
        * CANCELLED at/after ON_SCENE: Rs 500 unless government-referred.
        * NO_PATIENT_FOUND / NO_PATIENT: Rs 500 unless government-referred.
        * Hospital waiting: hospital is billed separately for started
          15-minute blocks after the first 30 minutes.
    """
    ambulance_type = _normalise(ambulance_type, "ambulance_type")
    trip_status = _normalise(trip_status, "trip_status")
    priority = _normalise(priority, "priority")
    outcome = _normalise(outcome, "outcome")

    if ambulance_type not in BASE_CHARGES:
        raise ValueError(
            f"Unsupported ambulance_type {ambulance_type!r}; "
            f"expected one of {', '.join(BASE_CHARGES)}"
        )
    if priority not in {"P1", "P2", "P3", "P4"}:
        raise ValueError("priority must be P1, P2, P3 or P4")
    if outcome not in {"COMPLETED", "CANCELLED", "NO_PATIENT_FOUND", "NO_PATIENT"}:
        raise ValueError(
            "outcome must be COMPLETED, CANCELLED, NO_PATIENT_FOUND or NO_PATIENT"
        )
    if not isinstance(is_bpl, bool) or not isinstance(government_referred, bool):
        raise TypeError("is_bpl and government_referred must be booleans")

    distance = _validate_non_negative_number(
        transport_distance_km, "transport_distance_km"
    )
    wait_minutes = _validate_non_negative_number(
        hospital_wait_minutes, "hospital_wait_minutes"
    )

    base_charge = 0
    transport_charge = 0
    standard_trip_charge = 0
    patient_due = 0
    government_due = 0
    waived_amount = 0
    call_out_fee = 0

    if outcome == "COMPLETED":
        base_charge = BASE_CHARGES[ambulance_type]
        # Round the distance component to a whole rupee.
        transport_charge = round(distance * TRANSPORT_RATE_PER_KM)
        standard_trip_charge = base_charge + transport_charge

        if priority == "P1" and is_bpl:
            waived_amount = standard_trip_charge
        elif government_referred:
            government_due = round(
                standard_trip_charge * GOVERNMENT_BILLING_RATE
            )
            waived_amount = standard_trip_charge - government_due
        else:
            patient_due = standard_trip_charge

    elif outcome == "CANCELLED":
        # Before ON_SCENE means no call-out charge. At/after ON_SCENE means fee.
        reached_scene = trip_status in {
            "ON_SCENE", "TRANSPORTING", "AT_HOSPITAL", "HANDOVER", "AVAILABLE"
        }
        if reached_scene and not government_referred:
            call_out_fee = CALL_OUT_FEE
            patient_due = call_out_fee

    else:  # NO_PATIENT_FOUND / NO_PATIENT
        if not government_referred:
            call_out_fee = CALL_OUT_FEE
            patient_due = call_out_fee

    hospital_wait_blocks = 0
    hospital_due = 0
    if wait_minutes > HOSPITAL_WAIT_FREE_MINUTES:
        hospital_wait_blocks = ceil(
            (wait_minutes - HOSPITAL_WAIT_FREE_MINUTES)
            / HOSPITAL_WAIT_BLOCK_MINUTES
        )
        hospital_due = hospital_wait_blocks * HOSPITAL_WAIT_RATE_PER_BLOCK

    return Bill(
        base_charge=base_charge,
        transport_charge=transport_charge,
        standard_trip_charge=standard_trip_charge,
        patient_due=patient_due,
        government_due=government_due,
        hospital_due=hospital_due,
        waived_amount=waived_amount,
        call_out_fee=call_out_fee,
        hospital_wait_blocks=hospital_wait_blocks,
    )


# Convenient alias for callers that prefer a verb phrase.
compute_bill = calculate_bill
