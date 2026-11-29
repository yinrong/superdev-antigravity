import json

import pytest

from superdev_agy.check import check_project
from superdev_agy.cli import main as cli_main
from superdev_agy.events import EventLog
from superdev_agy.installer import init_project
from superdev_agy.principles import (
    PRINCIPLES_START_MARKER,
    PrinciplesError,
    PrinciplesRegistry,
)
from superdev_agy.rules import START_MARKER as RULES_START_MARKER, RulesRegistry


def test_principles_lifecycle_revise_coexistence_and_rule13(tmp_path, capsys):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    (tmp_path / "tests").mkdir(exist_ok=True)
    test_file = tmp_path / "tests" / "test_smoke.py"
    test_file.write_text("def test_ok(): assert True\n", encoding="utf-8")
    log = EventLog(sd / "events.jsonl")

    preg = PrinciplesRegistry(sd / "principles.yml")

    # Missing or unverified check_ref MUST be rejected
    with pytest.raises(PrinciplesError):
        preg.upsert_principle(
            tmp_path,
            title="Bad ref",
            axiom="Axiom",
            auto_check="Check",
            check_ref="test:tests/does_not_exist.py",
        )

    # Add FP-01
    fp1, act1 = preg.upsert_principle(
        tmp_path,
        title="One-Click Entry",
        axiom="Users must never search for launcher URLs manually.",
        auto_check="Verify clickable entry route exists in smoke test",
        check_ref="test:tests/test_smoke.py",
        round_id="BETA-R01",
        reason="Missing launcher URL",
        event_log=log,
    )
    assert fp1.id == "FP-01"
    assert act1 == "added"
    assert fp1.revision == 1
    assert fp1.source_rounds == ["BETA-R01"]

    # Revise FP-01 -> increments revision and retains full history
    fp1_rev, act2 = preg.upsert_principle(
        tmp_path,
        principle_id="FP-01",
        title="One-Click Entry & Readiness",
        axiom="Every beta entry URL must respond 200 without manual config.",
        auto_check="Run route HTTP 200 smoke test before sending beta",
        check_ref="test:tests/test_smoke.py",
        round_id="BETA-R02",
        reason="Second round port issue",
        event_log=log,
    )
    assert fp1_rev.id == "FP-01"
    assert act2 == "revised"
    assert fp1_rev.revision == 2
    assert len(fp1_rev.history) == 2
    assert [h["action"] for h in fp1_rev.history] == ["added", "revised"]
    assert preg.revisions_for_rounds({"BETA-R02"})[0]["revision"] == 2
    assert preg.revisions_for_rounds({"BETA-R99"}) == []

    # Duplicate IDs in principles.yml MUST raise
    raw_txt = (sd / "principles.yml").read_text(encoding="utf-8")
    (sd / "principles.yml").write_text(raw_txt + raw_txt.split("principles:", 1)[1], encoding="utf-8")
    with pytest.raises(PrinciplesError, match="Duplicate principle id"):
        preg.load()
    (sd / "principles.yml").write_text(raw_txt, encoding="utf-8")

    # Coexistence in AGENTS.md with RulesRegistry
    rreg = RulesRegistry(sd / "rules.yml")
    rreg.add_rule("R-entry", "Direct Entry", "Must provide URL")
    rreg.sync_to_agents_md(tmp_path / "AGENTS.md")
    preg.sync_to_agents_md(tmp_path / "AGENTS.md")
    rreg.sync_to_agents_md(tmp_path / "AGENTS.md")
    agents_md = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert RULES_START_MARKER in agents_md
    assert PRINCIPLES_START_MARKER in agents_md
    assert "FP-01 rev.2" in agents_md
    assert "Direct Entry" in agents_md

    # Rule 13 passes when check_ref exists, fails if check_ref is deleted
    assert check_project(tmp_path) == []
    test_file.unlink()
    problems = check_project(tmp_path)
    assert any("First principle FP-01 check_ref invalid" in p for p in problems)
    test_file.write_text("def test_ok(): assert True\n", encoding="utf-8")

    # CLI principle commands work
    assert cli_main([
        "principle", "--project", str(tmp_path), "upsert",
        "--id", "FP-01",
        "--title", "One-Click Entry CLI",
        "--axiom", "Updated via CLI",
        "--auto-check", "test_smoke passes",
        "--check-ref", "test:tests/test_smoke.py",
    ]) == 0
    assert cli_main(["principle", "--project", str(tmp_path), "list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert listed[0]["revision"] == 3
    assert cli_main(["principle", "--project", str(tmp_path), "sync"]) == 0
