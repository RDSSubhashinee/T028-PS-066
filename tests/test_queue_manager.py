import csv
import tempfile
import unittest
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from queue_manager import QueueManager


class TestQueueManager(unittest.TestCase):
    def setUp(self):
        self.q = QueueManager()

    def test_priority_order_then_fifo(self):
        self.q.add_call("C3", "P3", "2026-10-07 08:00:00", 1)
        self.q.add_call("C2A", "P2", "2026-10-07 08:01:00", 2)
        self.q.add_call("C1", "P1", "2026-10-07 08:02:00", 3)
        self.q.add_call("C2B", "P2", "2026-10-07 08:03:00", 4)
        self.assertEqual(
            [x["call_id"] for x in self.q.get_queue()],
            ["C1", "C2A", "C2B", "C3"],
        )

    def test_fifo_within_same_priority(self):
        self.q.add_call("C1", "P2", "2026-10-07 08:00:00", 1)
        self.q.add_call("C2", "P2", "2026-10-07 08:01:00", 2)
        self.assertEqual([x["call_id"] for x in self.q.get_queue()], ["C1", "C2"])

    def test_cancel_removes_call(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 1)
        removed = self.q.cancel_call("C1", "2026-10-07 08:02:00", 2)
        self.assertEqual(removed.call_id, "C1")
        self.assertEqual(self.q.get_queue(), [])

    def test_dispatch_removes_call(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 1)
        self.q.remove_for_dispatch("C1")
        self.assertEqual(self.q.get_queue(), [])

    def test_requeue_goes_to_head_of_its_priority(self):
        self.q.add_call("C1", "P3", "2026-10-07 08:00:00", 1)
        self.q.add_call("C2", "P3", "2026-10-07 08:01:00", 2)
        self.q.requeue_front("C1", "P3", "2026-10-07 08:02:00")
        self.assertEqual([x["call_id"] for x in self.q.get_queue()], ["C1", "C2"])

    def test_new_higher_priority_jumps_ahead(self):
        self.q.add_call("C2", "P2", "2026-10-07 08:00:00", 1)
        self.q.add_call("C1", "P1", "2026-10-07 08:01:00", 2)
        self.assertEqual([x["call_id"] for x in self.q.get_queue()], ["C1", "C2"])

    def test_invalid_priority_rejected(self):
        with self.assertRaises(ValueError):
            self.q.add_call("C1", "P5", "2026-10-07 08:00:00", 1)

    def test_duplicate_pending_call_rejected(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 1)
        with self.assertRaises(ValueError):
            self.q.add_call("C1", "P2", "2026-10-07 08:01:00", 2)

    def test_snapshot_has_required_fields_and_waiting_time(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 1)
        self.q.record_available("2026-10-07 08:05:30", 2)
        row = self.q.snapshots[-1]
        self.assertEqual(row["event_line"], 2)
        self.assertEqual(row["waiting_minutes"], 5.5)
        self.assertEqual(row["position"], 1)

    def test_available_records_snapshot(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 1)
        before = len(self.q.snapshots)
        self.q.record_available("2026-10-07 08:03:00", 2)
        self.assertEqual(len(self.q.snapshots), before + 1)

    def test_export_csv_column_order(self):
        self.q.add_call("C1", "P1", "2026-10-07 08:00:00", 7)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "queue_states.csv"
            self.q.export_queue_states(out)
            with out.open(newline="", encoding="utf-8") as f:
                reader = csv.reader(f)
                header = next(reader)
            self.assertEqual(
                header,
                ["event_line", "ts", "position", "call_id", "priority", "waiting_minutes"],
            )

    def test_empty_queue_snapshot_adds_no_rows(self):
        self.q.record_available("2026-10-07 08:00:00", 1)
        self.assertEqual(self.q.snapshots, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
