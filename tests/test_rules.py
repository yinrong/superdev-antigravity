from superdev_agy.events import EventLog
from superdev_agy.rules import END_MARKER, START_MARKER, RulesRegistry


def test_rules_sync_preserves_custom_agents_md_content(tmp_path):
    sd = tmp_path / ".superdev"
    sd.mkdir()
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text("# Hand-written Header\n\nKeep me intact.\n", encoding="utf-8")

    reg = RulesRegistry(sd / "rules.yml")
    log = EventLog(sd / "events.jsonl")
    reg.add_rule("R-01", "Zero PII", "Never commit personal phone numbers.", severity="must", event_log=log)
    reg.sync_to_agents_md(agents_md)

    text1 = agents_md.read_text(encoding="utf-8")
    assert "Keep me intact." in text1
    assert START_MARKER in text1 and END_MARKER in text1
    assert "[R-01] (MUST) Zero PII" in text1

    # Second sync updates only fenced block without duplicating
    reg.add_rule("R-02", "Zero Backdoor", "No debug URLs in E2E.", severity="must", event_log=log)
    reg.sync_to_agents_md(agents_md)
    text2 = agents_md.read_text(encoding="utf-8")
    assert text2.count(START_MARKER) == 1
    assert "Keep me intact." in text2
    assert "[R-02] (MUST) Zero Backdoor" in text2
