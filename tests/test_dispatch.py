
import src.dispatch as dispatch
from src.dispatch import (
    check_capability,
    check_fuel,
    calculate_distance,
    calculate_eta,
    get_speed
)


def test_cardiac_arrest_requires_als():
    call = {"priority": "P1", "complaint_category": "CARDIAC_ARREST"}
    als = {"ambulance_type": "ALS"}
    bls = {"ambulance_type": "BLS"}

    assert check_capability(als, call) == True
    assert check_capability(bls, call) == False


def test_obstetric_emergency():
    call = {"priority": "P2", "complaint_category": "OBSTETRIC_EMERGENCY"}
    neonatal = {"ambulance_type": "NEONATAL"}
    als = {"ambulance_type": "ALS"}
    bls = {"ambulance_type": "BLS"}

    assert check_capability(neonatal, call) == True
    assert check_capability(als, call) == True
    assert check_capability(bls, call) == False


def test_fuel_exact_limit():
    ambulance = {"fuel_range_km": "22.10"}
    assert check_fuel(ambulance, 6.05) == True


def test_fuel_below_limit():
    ambulance = {"fuel_range_km": "22.09"}
    assert check_fuel(ambulance, 6.05) == False


def test_distance_same_location():
    assert calculate_distance(12.9716, 77.5946, 12.9716, 77.5946) == 0


def test_eta_calculation():
    assert calculate_eta(10, 30) == 22


def test_peak_hour_speed():
    assert get_speed("2026-10-07 09:00:00") == 20


def test_normal_hour_speed():
    assert get_speed("2026-10-07 14:00:00") == 30


def test_transport_time():
    from src.dispatch import calculate_transport_time

    assert calculate_transport_time(10, 30) == 20
    assert calculate_transport_time(10, 20) == 30
    assert calculate_transport_time(5, 30) == 10


# Helper for testing P1 dispatch decisions
def mock_selection(monkeypatch, eta_values):
    def fake_select(ambulances, call, call_time, crew_shifts, router, allow_bls_p1=False):
        ambulance = ambulances[0]
        eta = eta_values.get(ambulance["ambulance_id"])

        if eta is None:
            return None

        return {
            **ambulance,
            "eta": eta,
            "available_since": ambulance.get("available_since", "2026-01-01")
        }

    monkeypatch.setattr(dispatch, "select_ambulance", fake_select)


def test_p1_als_within_16_minutes(monkeypatch):
    mock_selection(monkeypatch, {"ALS1": 12, "BLS1": 8})

    ambulances = [
        {"ambulance_id": "ALS1", "ambulance_type": "ALS"},
        {"ambulance_id": "BLS1", "ambulance_type": "BLS"}
    ]

    result = dispatch.select_ambulances(
        ambulances, {"priority": "P1"}, "2026-10-07 14:00:00", [], None
    )

    assert [a["ambulance_id"] for a in result] == ["ALS1"]


def test_p1_bls_and_als_when_als_is_late(monkeypatch):
    mock_selection(monkeypatch, {"ALS1": 18, "BLS1": 10})

    ambulances = [
        {"ambulance_id": "ALS1", "ambulance_type": "ALS"},
        {"ambulance_id": "BLS1", "ambulance_type": "BLS"}
    ]

    result = dispatch.select_ambulances(
        ambulances, {"priority": "P1"}, "2026-10-07 14:00:00", [], None
    )

    assert [a["ambulance_id"] for a in result] == ["BLS1", "ALS1"]


def test_p1_no_eligible_als_means_no_bls_dispatch(monkeypatch):
    mock_selection(monkeypatch, {"BLS1": 10})

    ambulances = [
        {"ambulance_id": "ALS1", "ambulance_type": "ALS"},
        {"ambulance_id": "BLS1", "ambulance_type": "BLS"}
    ]

    result = dispatch.select_ambulances(
        ambulances, {"priority": "P1"}, "2026-10-07 14:00:00", [], None
    )

    assert result == []


def test_p1_no_eligible_bls_means_no_fallback(monkeypatch):
    mock_selection(monkeypatch, {"ALS1": 18})

    ambulances = [
        {"ambulance_id": "ALS1", "ambulance_type": "ALS"},
        {"ambulance_id": "BLS1", "ambulance_type": "BLS"}
    ]

    result = dispatch.select_ambulances(
        ambulances, {"priority": "P1"}, "2026-10-07 14:00:00", [], None
    )

    assert result == []
