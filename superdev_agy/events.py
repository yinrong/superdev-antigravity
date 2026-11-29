"""Append-only event log: JSONL storage with a tamper-evident SHA-256 hash chain."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

# Core task lifecycle events (inherited from superdev)
TASK_CREATED = "TASK_CREATED"
WORKER_IDLE = "WORKER_IDLE"
ROUND_GREEN = "ROUND_GREEN"
ROUND_RED = "ROUND_RED"
TASK_STUCK = "TASK_STUCK"
REPRO_SPLIT = "REPRO_SPLIT"
EXPERT_DECIDED = "EXPERT_DECIDED"
ALL_GREEN = "ALL_GREEN"
METRICS_STALL = "METRICS_STALL"

# Information-flow, council, UFB, gate, beta, and Antigravity hook events
INTAKE_CAPTURED = "INTAKE_CAPTURED"
INTAKE_CLASSIFIED = "INTAKE_CLASSIFIED"
COUNCIL_RUN = "COUNCIL_RUN"
UFB_CREATED = "UFB_CREATED"
UFB_VERIFIED = "UFB_VERIFIED"
RULE_SYNCED = "RULE_SYNCED"
GATE_PASSED = "GATE_PASSED"
GATE_FAILED = "GATE_FAILED"
HOOK_DENIED = "HOOK_DENIED"
HOOK_STOP_BLOCKED = "HOOK_STOP_BLOCKED"
BETA_SENT = "BETA_SENT"
BETA_FEEDBACK_RECEIVED = "BETA_FEEDBACK_RECEIVED"
PROCESS_EVOLVED = "PROCESS_EVOLVED"
BETA_APPROVED = "BETA_APPROVED"
PRINCIPLE_REVISED = "PRINCIPLE_REVISED"
AI_ISSUE_CAUGHT = "AI_ISSUE_CAUGHT"

GENESIS_HASH = "0" * 64


def _canonical(record: dict) -> str:
    """Stable serialization shared by hashing and disk writes."""
    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _compute_hash(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()


class EventLog:
    """Thread-safe append-only event log with chained SHA-256 hashes and fired markers."""

    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._fired_path = Path(str(self._path) + ".fired")
        self._lock = threading.Lock()
        self._events: list[dict] = []
        self._fired: set[int] = set()
        self._last_stat: tuple[int, int] | None = None
        self._last_fired_stat: tuple[int, int] | None = None
        self._load()

    def _sync_events(self) -> None:
        if not self._path.exists():
            self._events = []
            self._last_stat = None
            return
        st = self._path.stat()
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._last_stat:
            return
        loaded: list[dict] = []
        with open(self._path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    break
                if isinstance(rec, dict) and isinstance(rec.get("event_id"), int):
                    loaded.append(rec)
        self._events = loaded
        self._last_stat = sig

    def _sync_fired(self) -> None:
        if not self._fired_path.exists():
            self._fired = set()
            self._last_fired_stat = None
            return
        st = self._fired_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._last_fired_stat:
            return
        fired: set[int] = set()
        with open(self._fired_path, encoding="utf-8") as f:
            for line in f:
                if line.strip().isdigit():
                    fired.add(int(line))
        self._fired = fired
        self._last_fired_stat = sig

    def _load(self) -> None:
        self._sync_events()
        self._sync_fired()

    @property
    def path(self) -> Path:
        return self._path

    def append(self, kind: str, payload: dict) -> dict:
        """Append one event and return the full record including its chained hash."""
        with self._lock:
            self._sync_events()
            self._path.parent.mkdir(parents=True, exist_ok=True)
            prev = self._events[-1]["hash"] if self._events else GENESIS_HASH
            record = {
                "event_id": len(self._events) + 1,
                "kind": kind,
                "payload": payload,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "prev_hash": prev,
            }
            record["hash"] = _compute_hash(record)
            with open(self._path, "a", encoding="utf-8", newline="\n") as f:
                f.write(_canonical(record) + "\n")
                f.flush()
            self._events.append(record)
            st = self._path.stat()
            self._last_stat = (st.st_mtime_ns, st.st_size)
            return dict(record)

    def events(self, limit: int | None = None) -> list[dict]:
        """Return copies of events in ascending event_id order."""
        with self._lock:
            self._sync_events()
            items = [dict(e) for e in self._events]
        return items if limit is None else items[:limit]

    def __len__(self) -> int:
        with self._lock:
            self._sync_events()
            return len(self._events)

    def verify(self) -> tuple[bool, int]:
        """Verify the whole hash chain offline by reading the file directly."""
        with self._lock:
            if not self._path.exists():
                return True, 0
            prev_hash = GENESIS_HASH
            expected_id = 1
            with open(self._path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        return False, expected_id
                    try:
                        rec = json.loads(line)
                        ok = (
                            isinstance(rec, dict)
                            and rec.get("event_id") == expected_id
                            and rec.get("prev_hash") == prev_hash
                            and _compute_hash(rec) == rec.get("hash")
                        )
                    except (ValueError, TypeError):
                        ok = False
                    if not ok:
                        return False, expected_id
                    prev_hash = rec["hash"]
                    expected_id += 1
            return True, 0

    def unfired(self, limit: int | None = None) -> list[dict]:
        """Return not-yet-fired events in ascending order."""
        with self._lock:
            self._sync_events()
            self._sync_fired()
            pending = [dict(e) for e in self._events if e["event_id"] not in self._fired]
        return pending if limit is None else pending[:limit]

    def mark_fired(self, event_id: int) -> bool:
        """Mark an event as fired. Returns True on first mark, False on repeat."""
        with self._lock:
            self._sync_events()
            self._sync_fired()
            if not any(e["event_id"] == event_id for e in self._events):
                raise KeyError(f"Unknown event id: {event_id}")
            if event_id in self._fired:
                return False
            self._fired_path.parent.mkdir(parents=True, exist_ok=True)
            self._fired.add(event_id)
            with open(self._fired_path, "a", encoding="utf-8", newline="\n") as f:
                f.write(f"{event_id}\n")
                f.flush()
            st = self._fired_path.stat()
            self._last_fired_stat = (st.st_mtime_ns, st.st_size)
            return True
