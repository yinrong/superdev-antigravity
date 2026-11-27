import pytest

from superdev_agy.council import CouncilRegistry
from superdev_agy.events import EventLog
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeError, IntakeLedger
from superdev_agy.ledger import load_plan
from superdev_agy.ufb import UfbLedger


def test_intake_capture_clarify_and_embed_all_kinds(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    log = EventLog(sd / "events.jsonl")
    intake = IntakeLedger(sd / "intake.yml")

    i1 = intake.capture("Add mobile reviewer role", source="user", event_log=log)
    i2 = intake.capture("Add onboarding task", source="user", event_log=log)
    i3 = intake.capture("Never skip password masking", source="user", event_log=log)
    i4 = intake.capture("Player sees blank lobby", source="user", event_log=log)
    i5 = intake.capture("Update architecture spec", source="user", event_log=log)
    assert len(intake.unclassified()) == 5

    intake.record_clarification(i2.id, "Scope?", "web modal", merged_text="Add web modal onboarding task")

    intake.classify_and_embed(
        i1.id, "council_role",
        {"id": "mobile-ux", "title": "Mobile UX", "prompt": "Check mobile UX", "veto": True},
        tmp_path, event_log=log,
    )
    intake.classify_and_embed(
        i2.id, "task",
        {"id": "T-onboard", "files": ["src/onboard.py"], "size": "small"},
        tmp_path, event_log=log,
    )
    intake.classify_and_embed(
        i3.id, "rule",
        {"id": "R-mask", "title": "Mask Secrets", "severity": "must"},
        tmp_path, event_log=log,
    )
    intake.classify_and_embed(
        i4.id, "ufb",
        {"title": "Blank lobby on first boot", "repro_steps": "Open index"},
        tmp_path, event_log=log,
    )
    intake.classify_and_embed(
        i5.id, "spec_change",
        {"doc_path": "docs/REQUIREMENTS.md"},
        tmp_path, event_log=log,
    )

    assert intake.unclassified() == []
    assert any(r.id == "mobile-ux" and r.veto for r in CouncilRegistry(sd).load_roles())
    assert any(t.id == "T-onboard" for t in load_plan(sd / "plan.yml").tasks)
    assert "Mask Secrets" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert UfbLedger(sd / "ufb.yml").load()[0].id == "UFB-01"
    assert log.verify() == (True, 0)

    with pytest.raises(IntakeError):
        intake.classify_and_embed(i1.id, "bogus", {}, tmp_path)
