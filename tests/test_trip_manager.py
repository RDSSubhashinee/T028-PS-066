"""Unit tests for trip_manager.py (Python standard library only).

Run from this folder with:
    python -m unittest -v test_trip_manager.py
"""
import unittest
from datetime import datetime

from trip_manager import (
    CrewPolicy,
    CrewShift,
    TripError,
    TripManager,
    TripOutcome,
    TripStatus,
)


BASE = "2026-10-07 08:00:00"


def manager_with_shift(*, break_minutes=None):
    shift = CrewShift.from_strings(
        "CRW-01", "AMB-01", "2026-10-07 00:00:00", "2026-10-07 12:00:00"
    )
    return TripManager(
        [shift], CrewPolicy(max_continuous_duty_hours=12, break_duration_minutes=break_minutes)
    )


class TestTripManager(unittest.TestCase):
    def setUp(self):
        self.manager = manager_with_shift()
        self.manager.create_trip("CALL-1001", 1, "AMB-01", BASE)

    def test_full_normal_trip_records_all_seven_statuses_and_timestamps(self):
        events = [
            (TripStatus.EN_ROUTE, "2026-10-07 08:02:00"),
            (TripStatus.ON_SCENE, "2026-10-07 08:15:00"),
            (TripStatus.TRANSPORTING, "2026-10-07 08:20:00"),
            (TripStatus.AT_HOSPITAL, "2026-10-07 08:45:00"),
            (TripStatus.HANDOVER, "2026-10-07 09:00:00"),
            (TripStatus.AVAILABLE, "2026-10-07 09:15:00"),
        ]
        for status, ts in events:
            self.manager.update_status("CALL-1001", 1, status, ts)

        history = self.manager.get_trip_history("CALL-1001")
        self.assertEqual(
            [e["status"] for e in history],
            ["DISPATCHED", "EN_ROUTE", "ON_SCENE", "TRANSPORTING",
             "AT_HOSPITAL", "HANDOVER", "AVAILABLE"],
        )
        self.assertEqual(history[0]["ts"], BASE)
        self.assertEqual(history[-1]["ts"], "2026-10-07 09:15:00")
        self.assertEqual(self.manager.ambulance_status["AMB-01"], TripStatus.AVAILABLE)

    def test_call_history_is_grouped_by_call(self):
        for status, ts in [
            (TripStatus.EN_ROUTE, "2026-10-07 08:02:00"),
            (TripStatus.ON_SCENE, "2026-10-07 08:15:00"),
            (TripStatus.TRANSPORTING, "2026-10-07 08:20:00"),
            (TripStatus.AT_HOSPITAL, "2026-10-07 08:45:00"),
            (TripStatus.HANDOVER, "2026-10-07 09:00:00"),
            (TripStatus.AVAILABLE, "2026-10-07 09:15:00"),
        ]:
            self.manager.update_status("CALL-1001", 1, status, ts)
        self.manager.create_trip("CALL-1002", 1, "AMB-01", "2026-10-07 09:20:00")
        self.assertEqual(len(self.manager.get_trip_history("CALL-1001")), 7)
        self.assertEqual(len(self.manager.get_trip_history("CALL-1002")), 1)

    def test_cancel_before_on_scene_and_return_available(self):
        trip = self.manager.cancel_trip("CALL-1001", 1, "2026-10-07 08:05:00")
        self.assertEqual(trip.outcome, TripOutcome.CANCELLED)
        self.assertEqual(trip.events[-1].event, "CANCEL")
        self.manager.update_status("CALL-1001", 1, TripStatus.AVAILABLE,
                                   "2026-10-07 08:10:00")
        self.assertEqual(trip.events[-1].event, "AVAILABLE")

    def test_cancel_after_on_scene_is_rejected(self):
        self.manager.update_status("CALL-1001", 1, TripStatus.EN_ROUTE,
                                   "2026-10-07 08:02:00")
        self.manager.update_status("CALL-1001", 1, TripStatus.ON_SCENE,
                                   "2026-10-07 08:15:00")
        with self.assertRaises(TripError):
            self.manager.cancel_trip("CALL-1001", 1, "2026-10-07 08:15:00")

    def test_no_patient_and_return_available(self):
        self.manager.update_status("CALL-1001", 1, TripStatus.EN_ROUTE,
                                   "2026-10-07 08:02:00")
        self.manager.update_status("CALL-1001", 1, TripStatus.ON_SCENE,
                                   "2026-10-07 08:15:00")
        trip = self.manager.mark_no_patient("CALL-1001", 1, "2026-10-07 08:16:00")
        self.assertEqual(trip.outcome, TripOutcome.NO_PATIENT)
        self.manager.update_status("CALL-1001", 1, TripStatus.AVAILABLE,
                                   "2026-10-07 08:25:00")
        self.assertEqual(trip.events[-2].event, "NO_PATIENT")
        self.assertEqual(trip.events[-1].event, "AVAILABLE")

    def test_invalid_status_transition_is_rejected(self):
        with self.assertRaises(TripError):
            self.manager.update_status("CALL-1001", 1, TripStatus.TRANSPORTING,
                                       "2026-10-07 08:05:00")

    def test_out_of_order_timestamp_is_rejected(self):
        self.manager.update_status("CALL-1001", 1, TripStatus.EN_ROUTE,
                                   "2026-10-07 08:02:00")
        with self.assertRaises(TripError):
            self.manager.update_status("CALL-1001", 1, TripStatus.ON_SCENE,
                                       "2026-10-07 08:01:00")

    def test_exactly_twelve_hours_is_allowed(self):
        m = manager_with_shift()
        m.create_trip("CALL-BOUNDARY", 1, "AMB-01", "2026-10-07 11:00:00",
                      expected_trip_end="2026-10-07 12:00:00")

    def test_more_than_twelve_hours_is_rejected(self):
        m = manager_with_shift()
        with self.assertRaises(TripError):
            m.create_trip("CALL-TOO-LONG", 1, "AMB-01", "2026-10-07 11:00:00",
                          expected_trip_end="2026-10-07 12:00:01")

    def test_no_active_shift_is_rejected(self):
        with self.assertRaises(TripError):
            self.manager.create_trip("CALL-OFF", 1, "AMB-99", BASE)

    def test_break_recording_requires_configured_duration(self):
        with self.assertRaises(TripError):
            self.manager.record_break("AMB-01", "2026-10-07 09:00:00")

    def test_configured_break_blocks_dispatch_until_break_ends(self):
        m = manager_with_shift(break_minutes=30)
        m.record_break("AMB-01", "2026-10-07 09:00:00")
        with self.assertRaises(TripError):
            m.create_trip("CALL-DURING-BREAK", 1, "AMB-01", "2026-10-07 09:29:59")
        m.create_trip("CALL-AFTER-BREAK", 1, "AMB-01", "2026-10-07 09:30:00")


if __name__ == "__main__":
    unittest.main(verbosity=2)
