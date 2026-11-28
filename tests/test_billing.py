"""Unit tests for src.billing. Run with: python -m unittest discover -s tests."""

import unittest

from src.billing import calculate_bill


class BillingTests(unittest.TestCase):
    def test_base_charges_by_ambulance_type(self):
        expected = {"BLS": 1500, "ALS": 3000, "NEONATAL": 4000}
        for ambulance_type, amount in expected.items():
            with self.subTest(ambulance_type=ambulance_type):
                bill = calculate_bill(
                    ambulance_type=ambulance_type,
                    trip_status="AVAILABLE",
                    priority="P3",
                )
                self.assertEqual(bill.base_charge, amount)
                self.assertEqual(bill.patient_due, amount)

    def test_transport_charge(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="AVAILABLE",
            priority="P2",
            transport_distance_km=12,
        )
        self.assertEqual(bill.transport_charge, 300)
        self.assertEqual(bill.patient_due, 1800)

    def test_p1_bpl_trip_is_fully_waived(self):
        bill = calculate_bill(
            ambulance_type="ALS",
            trip_status="AVAILABLE",
            priority="P1",
            transport_distance_km=10,
            is_bpl=True,
        )
        self.assertEqual(bill.patient_due, 0)
        self.assertEqual(bill.government_due, 0)
        self.assertEqual(bill.waived_amount, 3250)

    def test_non_p1_bpl_trip_is_not_automatically_waived(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="AVAILABLE",
            priority="P2",
            is_bpl=True,
        )
        self.assertEqual(bill.patient_due, 1500)

    def test_government_referred_trip_is_70_percent(self):
        bill = calculate_bill(
            ambulance_type="ALS",
            trip_status="AVAILABLE",
            priority="P2",
            transport_distance_km=10,
            government_referred=True,
        )
        self.assertEqual(bill.standard_trip_charge, 3250)
        self.assertEqual(bill.government_due, 2275)
        self.assertEqual(bill.patient_due, 0)
        self.assertEqual(bill.waived_amount, 975)

    def test_cancellation_before_on_scene_is_free(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="EN_ROUTE",
            priority="P3",
            outcome="CANCELLED",
        )
        self.assertEqual(bill.call_out_fee, 0)
        self.assertEqual(bill.patient_due, 0)

    def test_cancellation_at_on_scene_timestamp_is_chargeable(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="ON_SCENE",
            priority="P3",
            outcome="CANCELLED",
        )
        self.assertEqual(bill.call_out_fee, 500)
        self.assertEqual(bill.patient_due, 500)

    def test_cancellation_after_on_scene_is_chargeable(self):
        bill = calculate_bill(
            ambulance_type="ALS",
            trip_status="TRANSPORTING",
            priority="P2",
            outcome="CANCELLED",
        )
        self.assertEqual(bill.patient_due, 500)

    def test_no_patient_found_call_out_fee(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="ON_SCENE",
            priority="P4",
            outcome="NO_PATIENT_FOUND",
        )
        self.assertEqual(bill.patient_due, 500)

    def test_government_referred_cancellation_and_no_patient_are_not_charged(self):
        for outcome, status in (
            ("CANCELLED", "ON_SCENE"),
            ("NO_PATIENT_FOUND", "ON_SCENE"),
        ):
            with self.subTest(outcome=outcome):
                bill = calculate_bill(
                    ambulance_type="BLS",
                    trip_status=status,
                    priority="P3",
                    outcome=outcome,
                    government_referred=True,
                )
                self.assertEqual(bill.patient_due, 0)
                self.assertEqual(bill.call_out_fee, 0)

    def test_hospital_wait_exactly_30_minutes_is_free(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="AVAILABLE",
            priority="P3",
            hospital_wait_minutes=30,
        )
        self.assertEqual(bill.hospital_wait_blocks, 0)
        self.assertEqual(bill.hospital_due, 0)

    def test_hospital_wait_31_minutes_is_one_block(self):
        bill = calculate_bill(
            ambulance_type="BLS",
            trip_status="AVAILABLE",
            priority="P3",
            hospital_wait_minutes=31,
        )
        self.assertEqual(bill.hospital_wait_blocks, 1)
        self.assertEqual(bill.hospital_due, 200)
        self.assertEqual(bill.patient_due, 1500)

    def test_hospital_wait_block_boundaries(self):
        expected = {45: 200, 46: 400, 60: 400, 61: 600}
        for minutes, amount in expected.items():
            with self.subTest(minutes=minutes):
                bill = calculate_bill(
                    ambulance_type="BLS",
                    trip_status="AVAILABLE",
                    priority="P3",
                    hospital_wait_minutes=minutes,
                )
                self.assertEqual(bill.hospital_due, amount)

    def test_waiting_charge_is_separate_from_patient_and_government(self):
        bill = calculate_bill(
            ambulance_type="ALS",
            trip_status="AVAILABLE",
            priority="P2",
            government_referred=True,
            hospital_wait_minutes=31,
        )
        self.assertEqual(bill.government_due, 2100)
        self.assertEqual(bill.hospital_due, 200)
        self.assertEqual(bill.patient_due, 0)

    def test_invalid_ambulance_type_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_bill(
                ambulance_type="SUV",
                trip_status="AVAILABLE",
                priority="P3",
            )

    def test_negative_distance_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_bill(
                ambulance_type="BLS",
                trip_status="AVAILABLE",
                priority="P3",
                transport_distance_km=-1,
            )


if __name__ == "__main__":
    unittest.main()
