from superdev_agy.events import TASK_CREATED, EventLog
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeLedger
from superdev_agy.projection import Projection
from superdev_agy.ufb import UfbLedger


def test_projection_refresh_all_decisions_and_events(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    IntakeLedger(sd / "intake.yml").capture("Add export")
    UfbLedger(sd / "ufb.yml").add("Export button disabled")
    log = EventLog(sd / "events.jsonl")
    log.append(TASK_CREATED, {"task_id": "T01-bootstrap"})

    with Projection(sd / "projection.db", status_path=sd / "status.yml") as proj:
        counts = proj.refresh_all(tmp_path)
        assert counts["tasks"] == 1
        assert counts["intake"] == 1
        assert counts["ufb"] == 1

        proj.set_last_green(".", "abc123")
        proj.add_decision("D1", "demo", "Choose retry strategy", "tried x")
        assert len(proj.pending_decisions()) == 1
        res = proj.decide("D1", "Change strategy", "try y")
        assert res["action"] == "Change strategy"
        assert proj.pending_decisions() == []

        seen = []
        fired = proj.fire_pending(log, {TASK_CREATED: lambda e: seen.append(e["payload"]["task_id"])})
        assert len(fired) == 1
        assert seen == ["T01-bootstrap"]
