"""SQLite projection: tasks, regression_events, decisions, events, metrics + intake, council, ufb."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from superdev_agy import ledger
from superdev_agy.council import CouncilRegistry
from superdev_agy.intake import IntakeLedger
from superdev_agy.ufb import UfbLedger

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  task_id TEXT PRIMARY KEY, project TEXT, module TEXT,
  status TEXT, engine TEXT, worker TEXT,
  red_count INTEGER DEFAULT 0, strategy_changes INTEGER DEFAULT 0,
  depends_on TEXT, mr_url TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS regression_events (
  task_id TEXT, attempt INTEGER, green INTEGER,
  commit_sha TEXT, log_tail TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS decisions (
  decision_id TEXT PRIMARY KEY, project TEXT, question TEXT,
  context_report TEXT,
  status TEXT,
  decided_by TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS events (
  event_id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT, payload TEXT, fired INTEGER DEFAULT 0, created_at TEXT
);
CREATE TABLE IF NOT EXISTS metrics (
  project TEXT, ts TEXT, done_count INTEGER,
  worker_hours REAL, cost_by_model TEXT
);
CREATE TABLE IF NOT EXISTS intake_items (
  intake_id TEXT PRIMARY KEY, text TEXT, source TEXT,
  status TEXT, kind TEXT, embedded_ref TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS ufb_items (
  ufb_id TEXT PRIMARY KEY, title TEXT, status TEXT,
  test_ref TEXT, verified_fingerprint TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS council_runs (
  run_id TEXT PRIMARY KEY, tree_fingerprint TEXT,
  recorded_at TEXT, verdicts_json TEXT
);
CREATE TABLE IF NOT EXISTS beta_rounds (
  round_id TEXT PRIMARY KEY, iteration TEXT, version TEXT,
  status TEXT, feedback_count INTEGER, reflection_count INTEGER,
  sent_at TEXT, approved_at TEXT
);
"""

TABLES = (
    "tasks",
    "regression_events",
    "decisions",
    "events",
    "metrics",
    "intake_items",
    "ufb_items",
    "council_runs",
    "beta_rounds",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Projection:
    """SQLite read-model copy of the Git-versioned ledger and registries."""

    def __init__(self, db_path: str | Path, status_path: str | Path | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.status_path = Path(status_path) if status_path is not None else None
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Projection":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def refresh_from_ledger(self, plan_path: str | Path) -> int:
        plan = ledger.load_plan(plan_path)
        ts = _now()
        for t in plan.tasks:
            self.conn.execute(
                """
                INSERT INTO tasks (task_id, project, module, status, engine, worker,
                                   red_count, strategy_changes, depends_on, mr_url,
                                   updated_at)
                VALUES (?, ?, NULL, ?, NULL, NULL, 0, ?, ?, NULL, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    project = excluded.project,
                    status = excluded.status,
                    strategy_changes = excluded.strategy_changes,
                    depends_on = excluded.depends_on,
                    updated_at = excluded.updated_at
                """,
                (
                    t.id,
                    plan.project,
                    t.status,
                    int(t.strategy_changes),
                    json.dumps(t.depends_on, ensure_ascii=False),
                    ts,
                ),
            )
        self.conn.commit()
        return len(plan.tasks)

    def refresh_intake(self, intake_path: str | Path) -> int:
        items = IntakeLedger(intake_path).load()
        self.conn.execute("DELETE FROM intake_items")
        for it in items:
            self.conn.execute(
                """
                INSERT INTO intake_items (intake_id, text, source, status, kind, embedded_ref, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (it.id, it.text, it.source, it.status, it.kind, it.embedded_ref, it.updated_at or _now()),
            )
        self.conn.commit()
        return len(items)

    def refresh_ufb(self, ufb_path: str | Path) -> int:
        items = UfbLedger(ufb_path).load()
        self.conn.execute("DELETE FROM ufb_items")
        for it in items:
            self.conn.execute(
                """
                INSERT INTO ufb_items (ufb_id, title, status, test_ref, verified_fingerprint, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (it.id, it.title, it.status, it.test_ref, it.verified_fingerprint, it.updated_at or _now()),
            )
        self.conn.commit()
        return len(items)

    def refresh_council(self, superdev_dir: str | Path) -> int:
        reg = CouncilRegistry(superdev_dir)
        latest = reg.load_latest_run()
        if not latest:
            return 0
        self.conn.execute(
            """
            INSERT INTO council_runs (run_id, tree_fingerprint, recorded_at, verdicts_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                tree_fingerprint = excluded.tree_fingerprint,
                recorded_at = excluded.recorded_at,
                verdicts_json = excluded.verdicts_json
            """,
            (
                str(latest.get("run_id") or "latest"),
                str(latest.get("tree_fingerprint") or ""),
                str(latest.get("recorded_at") or _now()),
                json.dumps(latest.get("verdicts") or {}, ensure_ascii=False),
            ),
        )
        self.conn.commit()
        return 1

    def refresh_beta(self, superdev_dir: str | Path) -> int:
        from superdev_agy.beta import BetaLedger

        rounds = BetaLedger(superdev_dir).load()
        self.conn.execute("DELETE FROM beta_rounds")
        for r in rounds:
            self.conn.execute(
                """
                INSERT INTO beta_rounds
                    (round_id, iteration, version, status, feedback_count, reflection_count, sent_at, approved_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r.id,
                    r.iteration,
                    r.version,
                    r.status,
                    len(r.feedbacks),
                    len(r.reflections),
                    r.sent_at,
                    r.approved_at,
                ),
            )
        self.conn.commit()
        return len(rounds)

    def refresh_all(self, project_dir: str | Path) -> dict[str, int]:
        _, sd_dir = ledger.resolve_project_roots(project_dir)
        counts = {
            "tasks": self.refresh_from_ledger(sd_dir / "plan.yml"),
            "intake": self.refresh_intake(sd_dir / "intake.yml"),
            "ufb": self.refresh_ufb(sd_dir / "ufb.yml"),
            "council_runs": self.refresh_council(sd_dir),
            "beta_rounds": self.refresh_beta(sd_dir),
        }
        return counts

    def get_task(self, task_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
        return dict(row) if row else None

    def record_regression(
        self,
        task_id: str,
        attempt: int,
        green: bool,
        commit_sha: str,
        log_tail: str,
    ) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO regression_events
                (task_id, attempt, green, commit_sha, log_tail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (task_id, int(attempt), int(bool(green)), commit_sha, log_tail, _now()),
        )
        if not green:
            self.conn.execute(
                "UPDATE tasks SET red_count = red_count + 1, updated_at = ? WHERE task_id = ?",
                (_now(), task_id),
            )
        self.conn.commit()
        return int(cur.lastrowid)

    def set_last_green(self, module: str, sha: str) -> dict:
        if self.status_path is None:
            raise ValueError("status.yml path not configured (Projection(status_path=...))")
        path = self.status_path
        if path.exists():
            data = ledger.load_status(path)
        else:
            data = {"project": None, "modules": [], "metrics": []}
        for m in data["modules"]:
            if m.get("repo") == module:
                m["last_green"] = sha
                break
        else:
            data["modules"].append({"repo": module, "last_green": sha})
        ledger.save_status(data, path)
        return data

    def add_decision(
        self, decision_id: str, project: str, question: str, context_report: str = ""
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO decisions (decision_id, project, question, context_report, status)
            VALUES (?, ?, ?, ?, 'waiting')
            """,
            (decision_id, project, question, context_report),
        )
        self.conn.commit()

    def pending_decisions(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM decisions WHERE status = 'waiting' ORDER BY decision_id"
        ).fetchall()
        return [dict(r) for r in rows]

    def decide(self, decision_id: str, choice: str, note: str = "") -> dict:
        row = self.conn.execute(
            "SELECT * FROM decisions WHERE decision_id = ?", (decision_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"Decision '{decision_id}' not found")
        if row["status"] != "waiting":
            raise ValueError(f"Decision '{decision_id}' is already {row['status']}; cannot decide twice")
        self.conn.execute(
            """
            UPDATE decisions
            SET status = 'decided', decided_by = ?, decided_at = ?
            WHERE decision_id = ?
            """,
            (choice, _now(), decision_id),
        )
        self.conn.commit()
        return {"decision_id": decision_id, "action": choice, "note": note}

    def fire_pending(
        self, event_log: Any, handlers: dict[str, Callable[[dict], Any]]
    ) -> list[int]:
        fired: list[int] = []
        for e in event_log.unfired():
            handler = handlers.get(e["kind"])
            if handler is None:
                continue
            handler(e)
            event_log.mark_fired(e["event_id"])
            fired.append(e["event_id"])
        return fired
