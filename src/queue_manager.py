"""
Priority queue manager for PS-066 – Ambulance Dispatch and Priority Queueing Engine.

Scope:
- Maintains pending calls in priority order (P1 before P2 before P3 before P4).
- Within a priority, preserves arrival order (FIFO).
- Supports re-queuing a pre-empted call at the HEAD of its priority.
- Records queue snapshots after CALL, AVAILABLE and CANCEL events.
- Exports queue_states.csv in the sample-pack's required column order.

Important:
This module receives an already-assigned priority (P1..P4). Triage rules,
ambulance selection, pre-emption eligibility, and dispatch decisions belong
to the dispatch/triage layer and are not guessed here.
"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Iterable
import csv


PRIORITY_ORDER = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
QUEUE_STATE_COLUMNS = [
    "event_line", "ts", "position", "call_id", "priority", "waiting_minutes"
]


def parse_timestamp(value):
    """Accept a datetime or a YYYY-MM-DD HH:MM:SS timestamp string."""
    if isinstance(value, datetime):
        return value
    return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")


@dataclass
class QueuedCall:
    call_id: str
    priority: str
    call_ts: datetime
    sequence: int
    requeue_sequence: int = 0
    _promoted_priority: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        self.priority = self.priority.upper()
        if self.priority not in PRIORITY_ORDER:
            raise ValueError(f"Invalid priority {self.priority!r}; expected P1, P2, P3 or P4")
        self.call_ts = parse_timestamp(self.call_ts)


@dataclass
class QueueManager:
    """Manage pending emergency calls and capture evaluation queue snapshots."""

    pending: Dict[str, QueuedCall] = field(default_factory=dict)
    snapshots: List[dict] = field(default_factory=list)
    _sequence: int = 0
    _requeue_sequence: int = 0
    _promoted_priority: Dict[str, str] = field(default_factory=dict)

    def _sort_key(self, call: QueuedCall):
        # Re-queued calls at the head of their priority precede normal FIFO calls.
        return (
            PRIORITY_ORDER[call.priority],
            0 if call.requeue_sequence else 1,
            call.requeue_sequence if call.requeue_sequence else call.sequence,
            call.sequence,
        )

    def promote_overdue(self, now):
        """Promote a waiting call by one priority level, only once."""
        now = parse_timestamp(now)

        targets = {
            "P1": 8,
            "P2": 15,
            "P3": 30,
            "P4": 60,
        }

        next_priority = {
            "P4": "P3",
            "P3": "P2",
            "P2": "P1",
        }

        for call in self.pending.values():
            if call.call_id in self._promoted_priority:
                continue

            if call.priority == "P1":
                continue

            waiting_minutes = (
                now - call.call_ts
            ).total_seconds() / 60

            if waiting_minutes > 2 * targets[call.priority]:
                promoted_to = next_priority[call.priority]
                call.priority = promoted_to
                self._promoted_priority[call.call_id] = promoted_to

    def ordered_calls(self) -> List[QueuedCall]:
        return sorted(self.pending.values(), key=self._sort_key)

    def add_call(self, call_id: str, priority: str, call_ts, event_line: int):
        """Add a newly-arrived call and record the queue after the CALL event."""
        if call_id in self.pending:
            raise ValueError(f"{call_id} is already in the pending queue")
        self._sequence += 1
        call = QueuedCall(call_id, priority, parse_timestamp(call_ts), self._sequence)
        self.pending[call_id] = call
        self.record_snapshot(event_line, call_ts)
        return call

    def remove_for_dispatch(self, call_id: str):
        """Remove a call once dispatch has been confirmed."""
        try:
            return self.pending.pop(call_id)
        except KeyError:
            raise KeyError(f"{call_id} is not in the pending queue")

    def requeue_front(self, call_id: str, priority: str, call_ts, event_line: Optional[int] = None):
        """
        Put a pre-empted call at the head of its priority.
        If event_line is supplied, record the resulting queue snapshot.
        """
        if call_id in self.pending:
            self.pending.pop(call_id)
        priority = self._promoted_priority.get(call_id, priority)
        self._sequence += 1
        self._requeue_sequence += 1
        call = QueuedCall(
            call_id=call_id,
            priority=priority,
            call_ts=parse_timestamp(call_ts),
            sequence=self._sequence,
            requeue_sequence=self._requeue_sequence,
        )
        self.pending[call_id] = call
        if event_line is not None:
            self.record_snapshot(event_line, call_ts)
        return call

    def cancel_call(self, call_id: str, ts, event_line: int):
        """Remove a pending call on CANCEL; record the queue after cancellation."""
        removed = self.pending.pop(call_id, None)
        self.record_snapshot(event_line, ts)
        return removed

    def record_available(self, ts, event_line: int):
        """
        Record the queue after an AVAILABLE event.
        Dispatch logic should be run by the controller before/around this call;
        this method only captures the queue state.
        """
        self.record_snapshot(event_line, ts)

    def record_snapshot(self, event_line: int, ts):
        """Append one row per call currently waiting, in displayed queue order."""
        event_ts = parse_timestamp(ts)
        for position, call in enumerate(self.ordered_calls(), start=1):
            waiting = max(0.0, (event_ts - call.call_ts).total_seconds() / 60.0)
            self.snapshots.append({
                "event_line": int(event_line),
                "ts": event_ts.strftime("%Y-%m-%d %H:%M:%S"),
                "position": position,
                "call_id": call.call_id,
                "priority": call.priority,
                "waiting_minutes": round(waiting, 2),
            })

    def get_queue(self) -> List[dict]:
        """Return a simple view of the current pending queue."""
        return [
            {
                "position": position,
                "call_id": call.call_id,
                "priority": call.priority,
                "call_ts": call.call_ts.strftime("%Y-%m-%d %H:%M:%S"),
            }
            for position, call in enumerate(self.ordered_calls(), start=1)
        ]

    def export_queue_states(self, output_path):
        """Write accumulated snapshots using the exact sample-pack column order."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=QUEUE_STATE_COLUMNS)
            writer.writeheader()
            writer.writerows(self.snapshots)
        return path

    def clear_snapshots(self):
        self.snapshots.clear()


# Small standalone demonstration:
if __name__ == "__main__":
    queue = QueueManager()
    queue.add_call("CALL-1001", "P3", "2026-10-07 08:00:00", 10)
    queue.add_call("CALL-1002", "P1", "2026-10-07 08:01:00", 12)
    queue.add_call("CALL-1003", "P2", "2026-10-07 08:02:00", 14)
    print("Current queue:")
    for item in queue.get_queue():
        print(item)
    queue.cancel_call("CALL-1003", "2026-10-07 08:05:00", 20)
    queue.export_queue_states("queue_states.csv")
    print("Wrote queue_states.csv")
