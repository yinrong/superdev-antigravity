import json
import subprocess
import sys
from pathlib import Path

from superdev_agy.cli import main as cli_main
from superdev_agy.installer import init_project


def test_cli_init_intake_ufb_rule_gate_doctor_and_demo(tmp_path):
    repo = tmp_path / "workspace"
    assert cli_main(["init", str(repo), "--mode", "strict", "--portable-python"]) == 0
    assert (repo / ".superdev" / "plan.yml").is_file()
    assert (repo / ".agents" / "plugins" / "superdev-antigravity" / "hooks.json").is_file()

    assert cli_main(["mode", "explore", "--project", str(repo)]) == 0
    assert cli_main(["mode", "strict", "--project", str(repo)]) == 0
    assert cli_main(["check", str(repo / ".superdev" / "plan.yml")]) == 0
    assert cli_main(["round", str(repo)]) == 0
    assert cli_main(["status", str(repo)]) == 0
    assert cli_main(["status", str(repo), "--json"]) == 0
    assert cli_main(["council", "--project", str(repo), "export"]) == 0
    assert cli_main(["council", "--project", str(repo), "list", "--json"]) == 0
    assert cli_main(["rule", "--project", str(repo), "add", "--id", "R-1", "--title", "Rule1", "--description", "Always test"]) == 0
    assert "Rule1" in (repo / "AGENTS.md").read_text(encoding="utf-8")
    assert cli_main(["beta", "--project", str(repo), "status", "--json"]) == 0
    assert cli_main(["beta", "--project", str(repo), "can-advance"]) == 0
    assert cli_main(["principle", "--project", str(repo), "list"]) == 0
    assert cli_main(["mode", "explore", "--project", str(repo)]) == 0
    assert cli_main(["beta", "--project", str(repo), "send", "--iteration", "i1", "--version", "v0.1", "--summary", "Ready", "--change", "Initial scaffold", "--dry-run"]) == 0
    assert cli_main(["beta", "--project", str(repo), "brief"]) == 0
    assert cli_main(["beta", "--project", str(repo), "receive", "字体太小"]) == 0
    assert cli_main([
        "beta", "--project", str(repo), "reflect",
        "--human-cost", "extra_read",
        "--why-missed", "No font size rule",
        "--upgrade-kind", "rule_or_checklist",
        "--upgrade-ref", "rule:R-1",
        "--principle-title", "Minimum Font Floor",
        "--principle-axiom", "Primary UI text must remain legible across viewports",
        "--auto-check", "Enforce rule:R-1 font size floor check",
    ]) == 0
    assert cli_main(["beta", "--project", str(repo), "ai-caught", "--title", "Missing principle sync", "--caught-by", "rule check", "--fix-summary", "Auto-synced AGENTS.md", "--principle-id", "FP-01"]) == 0
    assert cli_main(["beta", "--project", str(repo), "approve", "--text", "通过"]) == 0
    assert cli_main(["beta", "--project", str(repo), "can-advance"]) == 0
    assert cli_main(["mode", "strict", "--project", str(repo)]) == 0
    assert cli_main(["doctor", str(repo)]) == 0

    hooks_json = json.loads((repo / ".agents" / "plugins" / "superdev-antigravity" / "hooks.json").read_text(encoding="utf-8"))
    assert "superdev-antigravity" in hooks_json


def test_offline_demo_script_exits_zero():
    demo = Path(__file__).resolve().parent.parent / "examples" / "see_antigravity_lifecycle.py"
    proc = subprocess.run([sys.executable, str(demo)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "hash chain intact" in proc.stdout
