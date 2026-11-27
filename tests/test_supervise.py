from superdev_agy.events import EventLog
from superdev_agy.ledger import Task
from superdev_agy.projection import Projection
from superdev_agy.supervise import (
    auto_resume,
    escalation_report,
    maybe_escalate,
    record_metric,
    stalled,
)


def test_supervise_stall_escalation_and_auto_resume(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    with Projection(tmp_path / "p.db") as proj:
        proj.conn.execute("INSERT INTO tasks (task_id, project, status) VALUES ('T1', 'proj', 'stuck')")
        proj.conn.execute("INSERT INTO tasks (task_id, project, status) VALUES ('T2', 'proj', 'stuck')")
        proj.record_regression("T1", 1, False, "c1", "E AssertionError: boom")
        record_metric(proj, "proj", done_count=1, worker_hours=1.5, cost_by_model='{"flash": 0.5}')
        record_metric(proj, "proj", done_count=1, worker_hours=0.5, cost_by_model='{"flash": 0.2}')
        assert stalled(proj, "proj") is True
        assert auto_resume(proj, "proj") is False

        report = maybe_escalate(proj, log, "proj", threshold=2)
        assert report is not None
        assert "1. Failed case" in report
        assert "5. Options" in report

        tasks = [
            Task(id="repro:case1", title="repro", status="ready", files=["tests/repro_1.py"]),
            Task(id="T1", title="main", status="stuck", depends_on=["repro:case1"]),
        ]
        full_rep = escalation_report(proj, log, "proj", tasks=tasks)
        assert "python tests/repro_1.py" in full_rep

        record_metric(proj, "proj", done_count=2)
        assert auto_resume(proj, "proj") is True
