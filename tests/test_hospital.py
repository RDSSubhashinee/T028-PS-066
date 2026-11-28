"""Unit tests for src/hospital.py (PS-066 HospitalRouter).

Run from the project root:
    python -m unittest discover -s tests -v

Or place this file beside hospital.py and run:
    python test_hospital.py

The tests use small, self-contained fixtures so they do not modify the
provided sample CSV files or depend on a particular working directory.
"""

import unittest

from src.hospital import HospitalRouter, haversine_km

class HospitalRouterTests(unittest.TestCase):
    def setUp(self):
        self.hospitals = [
            {
                "hospital_id": "H1",
                "hospital_name": "Nearest Trauma Centre",
                "latitude": 0.0,
                "longitude": 0.02,
                "specialties": "TRAUMA;GENERAL",
                "on_diversion": "false",
            },
            {
                "hospital_id": "H2",
                "hospital_name": "Second Trauma Centre",
                "latitude": 0.0,
                "longitude": 0.10,
                "specialties": "TRAUMA",
                "on_diversion": "false",
            },
            {
                "hospital_id": "H3",
                "hospital_name": "Diverted Trauma Centre",
                "latitude": 0.0,
                "longitude": 0.01,
                "specialties": "TRAUMA",
                "on_diversion": "true",
            },
            {
                "hospital_id": "H4",
                "hospital_name": "Cardiac Centre",
                "latitude": 0.0,
                "longitude": 0.015,
                "specialties": "CARDIAC",
                "on_diversion": "false",
            },
        ]
        self.beds = [
            {"hospital_id": "H1", "specialty": "TRAUMA", "beds_available": "0"},
            {"hospital_id": "H2", "specialty": "TRAUMA", "beds_available": "3"},
            {"hospital_id": "H3", "specialty": "TRAUMA", "beds_available": "5"},
            {"hospital_id": "H4", "specialty": "CARDIAC", "beds_available": "2"},
        ]
        self.router = HospitalRouter(self.hospitals, self.beds)

    def test_selects_nearest_suitable_hospital_with_bed(self):
        # H1 is closest but has no trauma bed. H3 is closer but on diversion.
        choice = self.router.select_hospital(0.0, 0.0, "TRAUMA")
        self.assertIsNotNone(choice)
        self.assertEqual(choice.hospital_id, "H2")
        self.assertGreater(choice.beds_available, 0)

    def test_excludes_hospital_on_diversion(self):
        choice = self.router.select_hospital(0.0, 0.0, "TRAUMA")
        self.assertNotEqual(choice.hospital_id, "H3")

    def test_returns_none_when_no_suitable_bed_exists(self):
        choice = self.router.select_hospital(0.0, 0.0, "NEONATAL")
        self.assertIsNone(choice)

    def test_25_km_override_prefers_bed_available_hospital_within_radius(self):
        hospitals = [
            {"hospital_id": "NEAR", "hospital_name": "Near Full", "latitude": 0.0,
             "longitude": 0.02, "specialties": "TRAUMA", "on_diversion": "false"},
            {"hospital_id": "AVAILABLE", "hospital_name": "Available Within 25", "latitude": 0.0,
             "longitude": 0.15, "specialties": "TRAUMA", "on_diversion": "false"},
        ]
        beds = [
            {"hospital_id": "NEAR", "specialty": "TRAUMA", "beds_available": 0},
            {"hospital_id": "AVAILABLE", "specialty": "TRAUMA", "beds_available": 2},
        ]
        router = HospitalRouter(hospitals, beds)
        choice = router.select_hospital(0.0, 0.0, "TRAUMA")
        self.assertEqual(choice.hospital_id, "AVAILABLE")
        self.assertLessEqual(choice.distance_km, 25.0)
        self.assertEqual(choice.reason, "OVERRIDE_BEDS")

    def test_uses_available_hospital_outside_25_km_if_none_inside(self):
        hospitals = [
            {"hospital_id": "NEAR", "hospital_name": "Near Full", "latitude": 0.0,
             "longitude": 0.02, "specialties": "TRAUMA", "on_diversion": "false"},
            {"hospital_id": "FAR", "hospital_name": "Far Available", "latitude": 0.0,
             "longitude": 0.40, "specialties": "TRAUMA", "on_diversion": "false"},
        ]
        beds = [
            {"hospital_id": "NEAR", "specialty": "TRAUMA", "beds_available": 0},
            {"hospital_id": "FAR", "specialty": "TRAUMA", "beds_available": 1},
        ]
        router = HospitalRouter(hospitals, beds)
        choice = router.select_hospital(0.0, 0.0, "TRAUMA")
        self.assertEqual(choice.hospital_id, "NEAR")
        self.assertEqual(choice.reason, "OVERRIDE_BEDS")
        self.assertLessEqual(choice.distance_km, 25.0)

    def test_reserves_bed_when_requested(self):
        self.assertEqual(self.router.get_beds("H2", "TRAUMA"), 3)
        choice = self.router.select_hospital(0.0, 0.0, "TRAUMA", reserve_bed=True)
        self.assertEqual(choice.hospital_id, "H2")
        self.assertEqual(self.router.get_beds("H2", "TRAUMA"), 2)

    def test_reroutes_when_destination_goes_on_diversion_more_than_five_minutes_away(self):
        # Make H2 the current destination, then divert it. H1 has no bed,
        # while the remaining non-diverted bed is H2 itself; use a new
        # alternate hospital so the reroute target is unambiguous.
        hospitals = [
            {"hospital_id": "CURRENT", "hospital_name": "Current", "latitude": 0.0,
             "longitude": 0.0, "specialties": "TRAUMA", "on_diversion": "false"},
            {"hospital_id": "ALT", "hospital_name": "Alternate", "latitude": 0.0,
             "longitude": 0.20, "specialties": "TRAUMA", "on_diversion": "false"},
        ]
        beds = [
            {"hospital_id": "CURRENT", "specialty": "TRAUMA", "beds_available": 1},
            {"hospital_id": "ALT", "specialty": "TRAUMA", "beds_available": 2},
        ]
        router = HospitalRouter(hospitals, beds)
        router.set_diversion("CURRENT", "ON")
        replacement = router.handle_diversion(
            "CURRENT", 0.0, 0.10, "TRAUMA", transport_speed_kmph=40
        )
        self.assertIsNotNone(replacement)
        self.assertEqual(replacement.hospital_id, "ALT")
        self.assertEqual(replacement.reason, "REROUTED_DIVERSION")

    def test_does_not_reroute_when_five_minutes_or_less_from_destination(self):
        current_distance = haversine_km(0.0, 0.0, 0.0, 0.10)
        speed_for_exactly_five_minutes = current_distance * 12.0
        hospitals = [
            {"hospital_id": "CURRENT", "hospital_name": "Current", "latitude": 0.0,
             "longitude": 0.0, "specialties": "TRAUMA", "on_diversion": "true"},
            {"hospital_id": "ALT", "hospital_name": "Alternate", "latitude": 0.0,
             "longitude": 0.20, "specialties": "TRAUMA", "on_diversion": "false"},
        ]
        beds = [
            {"hospital_id": "CURRENT", "specialty": "TRAUMA", "beds_available": 1},
            {"hospital_id": "ALT", "specialty": "TRAUMA", "beds_available": 2},
        ]
        router = HospitalRouter(hospitals, beds)
        result = router.handle_diversion(
            "CURRENT", 0.0, 0.10, "TRAUMA",
            transport_speed_kmph=speed_for_exactly_five_minutes,
        )
        self.assertIsNone(result)

    def test_no_reroute_if_current_hospital_is_not_on_diversion(self):
        result = self.router.handle_diversion(
            "H2", 0.0, 0.0, "TRAUMA", transport_speed_kmph=40
        )
        self.assertIsNone(result)

    def test_diversion_can_be_turned_off(self):
        self.router.set_diversion("H3", "OFF")
        self.assertFalse(self.router.hospitals["H3"].on_diversion)

    def test_invalid_transport_speed_is_rejected(self):
        self.router.set_diversion("H2", "ON")
        with self.assertRaises(ValueError):
            self.router.handle_diversion(
                "H2", 0.0, 0.0, "TRAUMA", transport_speed_kmph=0
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
