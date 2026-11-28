import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_plugin_bundle_matches_antigravity_spec():
    plugin_dir = ROOT / "plugin"
    pjson = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    assert pjson["name"] == "superdev-antigravity"
    assert (plugin_dir / pjson["logo"]).is_file()
    assert len(pjson["suggestedPrompts"]) == 3

    # Antigravity requires hooks.json directly at plugin root, NOT plugin/hooks/hooks.json
    assert (plugin_dir / "hooks.json").is_file()
    assert not (plugin_dir / "hooks" / "hooks.json").exists()
    hooks = json.loads((plugin_dir / "hooks.json").read_text(encoding="utf-8"))
    cfg = hooks["superdev-antigravity"]
    for ev in ("SessionStart", "PreToolUse", "PostToolUse", "PreInvocation", "Stop"):
        assert ev in cfg

    # rules/AGENTS.md must be plain markdown with NO YAML frontmatter
    rules_md = (plugin_dir / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    assert not rules_md.lstrip().startswith("---")

    # Every skill SKILL.md must carry YAML frontmatter with name and description
    for skill_name in ("superdev-intake", "superdev-dispatch", "superdev-council", "superdev-beta"):
        sk = (plugin_dir / "skills" / skill_name / "SKILL.md").read_text(encoding="utf-8")
        assert sk.startswith("---")
        assert f"name: {skill_name}" in sk
        assert "description:" in sk


def test_workflow_scripts_compile_with_top_level_await():
    wf_dir = ROOT / "workflows"
    for name in (
        "superdev_council_workflow.py",
        "superdev_dispatch_workflow.py",
        "superdev_beta_reflection_workflow.py",
    ):
        src = (wf_dir / name).read_text(encoding="utf-8")
        compile(src, str(wf_dir / name), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        assert "await parallel(" in src
        assert "agent(" in src
