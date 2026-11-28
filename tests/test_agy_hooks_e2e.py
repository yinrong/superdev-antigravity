import json
import os
import subprocess
import sys

from superdev_agy.beta import BetaLedger
from superdev_agy.council import CouncilRegistry, RoleVerdict
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeLedger
from superdev_agy.rules import RulesRegistry
from superdev_agy.switch import GLOBAL_CONFIG_ENV, set_global_switch, set_project_switch
from superdev_agy.ufb import UfbLedger


def _run_hook(event: str, payload: dict, env_extra: dict | None = None, *, default_global_cfg: str = "") -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("SUPERDEV_DISABLED", "SUPERDEV_ENABLED")}
    if default_global_cfg:
        env[GLOBAL_CONFIG_ENV] = default_global_cfg
    else:
        env.setdefault(GLOBAL_CONFIG_ENV, "__nonexistent_global_switch__.json")
    env.update(env_extra or {})
    proc = subprocess.run(
        [sys.executable, "-m", "superdev_agy.agy_hooks", event],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_hooks_e2e_lifecycle_boundaries_and_antiloop(tmp_path):
    # Outside any .superdev project -> graceful pass-through
    other_dir = tmp_path / "unrelated"
    other_dir.mkdir()
    assert _run_hook("Stop", {"cwd": str(other_dir)})["decision"] == "allow"
    assert _run_hook("PreToolUse", {"cwd": str(other_dir), "toolCall": {"name": "write_file", "args": {"Path": "a.py"}}})["decision"] == "allow"

    # Real superdev project
    repo = tmp_path / "proj"
    sd = init_project(repo, mode="strict", with_plugin=False)
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("def ok(): return True\n", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_smoke.py").write_text("from src.app import ok\ndef test_ok(): assert ok()\n", encoding="utf-8")
    (sd / "gate.yml").write_text(
        f"steps:\n  - name: smoke\n    command: ['{sys.executable}', '-c', 'print(1)']\n",
        encoding="utf-8",
    )

    # 1. SessionStart injects control card
    ss = _run_hook("SessionStart", {"workspacePaths": [str(repo)]})
    assert "injectSteps" in ss
    assert "superdev-antigravity" in ss["injectSteps"][0]["systemMessage"]["systemMessage"]

    # 2. PreToolUse enforces manager & task file isolation + forbids test deletion
    deny_mgr = _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "src" / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
    )
    assert deny_mgr["decision"] == "deny"

    deny_git = _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "run_command", "args": {"CommandLine": "git commit -m hi"}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
    )
    assert deny_git["decision"] == "deny"

    deny_del = _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "run_command", "args": {"CommandLine": "rm tests/test_smoke.py"}}},
    )
    assert deny_del["decision"] == "deny"

    # 3. PostToolUse + PreInvocation surface invalid ledger warnings once
    bad_plan = sd / "plan.yml"
    orig_plan = bad_plan.read_text(encoding="utf-8")
    bad_plan.write_text("project: x\ntasks: []\n", encoding="utf-8")
    assert _run_hook("PostToolUse", {"cwd": str(repo), "toolCall": {"name": "edit_file", "args": {"Path": ".superdev/plan.yml"}}}) == {}
    pre = _run_hook("PreInvocation", {"cwd": str(repo)})
    assert "injectSteps" in pre
    assert _run_hook("PreInvocation", {"cwd": str(repo)}) == {}  # acknowledged, no spam
    bad_plan.write_text(orig_plan, encoding="utf-8")

    # 4. Stop blocks when intake unclassified, UFB open, gate unrun, or council missing
    IntakeLedger(sd / "intake.yml").capture("New requirement")
    UfbLedger(sd / "ufb.yml").add("Broken button")
    stop1 = _run_hook("Stop", {"cwd": str(repo), "conversationId": "c1", "terminationReason": "NO_TOOL_CALL"})
    assert stop1["decision"] == "continue"
    assert "unclassified intake" in stop1["reason"]
    assert "UFB" in stop1["reason"]

    # 5. Anti-loop guard: continuationActive after max_stop_retries allows stop
    _run_hook("Stop", {"cwd": str(repo), "conversationId": "c1", "continuationActive": True, "terminationReason": "NO_TOOL_CALL"})
    stop_cap = _run_hook("Stop", {"cwd": str(repo), "conversationId": "c1", "continuationActive": True, "terminationReason": "NO_TOOL_CALL"})
    assert stop_cap["decision"] == "allow"

    # Non-NO_TOOL_CALL always allows stop immediately
    assert _run_hook("Stop", {"cwd": str(repo), "conversationId": "c2", "terminationReason": "USER_CANCELED"})["decision"] == "allow"

    # 6. Resolve intake + link UFB test + run Gate + record Council PASS -> Stop allows!
    IntakeLedger(sd / "intake.yml").classify_and_embed("IN-001", "spec_change", {"doc_path": "docs/README.md"}, repo)
    UfbLedger(sd / "ufb.yml").link_test("UFB-01", "tests/test_smoke.py")
    res, receipt = GatePipeline.from_config(repo).run_and_record(repo)
    assert res.green
    fp = compute_tree_fingerprint(repo)
    reg = CouncilRegistry(sd)
    reg.record_verdicts([RoleVerdict(role_id=r.id, verdict="PASS", summary="ok") for r in reg.load_roles()], fp)

    stop_pass = _run_hook("Stop", {"cwd": str(repo), "conversationId": "c3", "terminationReason": "NO_TOOL_CALL"})
    assert stop_pass["decision"] == "allow"

    # 7. Beta awaiting_feedback -> Stop allows clean idle pause; feedback_received/evolving -> Stop blocks!
    beta = BetaLedger(sd)
    rnd, _ = beta.send_beta(repo, iteration="iter-1", version="v0.1", summary="Ready", dry_run=True)
    assert rnd.status == "awaiting_feedback"
    assert _run_hook("Stop", {"cwd": str(repo), "conversationId": "c4", "terminationReason": "NO_TOOL_CALL"})["decision"] == "allow"

    beta.receive_reply(repo, "按钮太小")
    stop_fb = _run_hook("Stop", {"cwd": str(repo), "conversationId": "c5", "terminationReason": "NO_TOOL_CALL"})
    assert stop_fb["decision"] == "continue"
    assert "Track A reflection" in stop_fb["reason"]

    RulesRegistry(sd / "rules.yml").add_rule("R-btn", "Tap Target", "Buttons >= 44px")
    beta.record_reflection(
        repo,
        rnd.id,
        human_cost="extra_action",
        why_missed="Missed mobile touch size check",
        upgrade_kind="rule_or_checklist",
        upgrade_ref="rule:R-btn",
    )
    stop_evo = _run_hook("Stop", {"cwd": str(repo), "conversationId": "c6", "terminationReason": "NO_TOOL_CALL"})
    assert stop_evo["decision"] == "continue"
    assert "still evolving" in stop_evo["reason"]

    beta.receive_reply(repo, "通过")
    UfbLedger(sd / "ufb.yml").link_test("UFB-02", "tests/test_smoke.py")
    GatePipeline.from_config(repo).run_and_record(repo)
    CouncilRegistry(sd).record_verdicts(
        [RoleVerdict(role_id=r.id, verdict="PASS", summary="ok") for r in reg.load_roles()],
        compute_tree_fingerprint(repo),
    )
    assert _run_hook("Stop", {"cwd": str(repo), "conversationId": "c7", "terminationReason": "NO_TOOL_CALL"})["decision"] == "allow"


def test_hooks_e2e_switch_bypass_and_opt_in(tmp_path):
    cfg_path = tmp_path / "global_switch.json"
    cfg = str(cfg_path)
    repo = tmp_path / "switch_proj"
    sd = init_project(repo, mode="strict", with_plugin=False)
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")

    # Seed blockers: unclassified intake, open UFB, and no gate/council pass
    IntakeLedger(sd / "intake.yml").capture("Pending blocker")
    UfbLedger(sd / "ufb.yml").add("Pending bug")

    # Sanity check: normally hooks enforce
    assert "injectSteps" in _run_hook("SessionStart", {"cwd": str(repo)}, default_global_cfg=cfg)
    assert _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
        default_global_cfg=cfg,
    )["decision"] == "deny"
    assert _run_hook(
        "Stop",
        {"cwd": str(repo), "conversationId": "sw1", "terminationReason": "NO_TOOL_CALL"},
        default_global_cfg=cfg,
    )["decision"] == "continue"

    # 1. Env SUPERDEV_DISABLED=1 cleanly passes through every hook
    assert _run_hook("SessionStart", {"cwd": str(repo)}, env_extra={"SUPERDEV_DISABLED": "1"}, default_global_cfg=cfg) == {}
    assert _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager", "SUPERDEV_DISABLED": "1"},
        default_global_cfg=cfg,
    )["decision"] == "allow"
    assert _run_hook(
        "Stop",
        {"cwd": str(repo), "conversationId": "sw2", "terminationReason": "NO_TOOL_CALL"},
        env_extra={"SUPERDEV_DISABLED": "1"},
        default_global_cfg=cfg,
    )["decision"] == "allow"

    # 2. Per-project .superdev/disabled cleanly passes through every hook
    set_project_switch(repo, "off")
    assert _run_hook("SessionStart", {"cwd": str(repo)}, default_global_cfg=cfg) == {}
    assert _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
        default_global_cfg=cfg,
    )["decision"] == "allow"
    assert _run_hook(
        "Stop",
        {"cwd": str(repo), "conversationId": "sw3", "terminationReason": "NO_TOOL_CALL"},
        default_global_cfg=cfg,
    )["decision"] == "allow"

    # 3. Global default_enabled=false passes through when project override is auto
    set_project_switch(repo, "auto")
    set_global_switch(False, path=cfg_path)
    assert _run_hook("SessionStart", {"cwd": str(repo)}, default_global_cfg=cfg) == {}
    assert _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
        default_global_cfg=cfg,
    )["decision"] == "allow"
    assert _run_hook(
        "Stop",
        {"cwd": str(repo), "conversationId": "sw4", "terminationReason": "NO_TOOL_CALL"},
        default_global_cfg=cfg,
    )["decision"] == "allow"

    # 4. Per-project .superdev/enabled re-activates hooks even while global default is false
    set_project_switch(repo, "on")
    assert "injectSteps" in _run_hook("SessionStart", {"cwd": str(repo)}, default_global_cfg=cfg)
    assert _run_hook(
        "PreToolUse",
        {"cwd": str(repo), "toolCall": {"name": "write_file", "args": {"Path": str(repo / "app.py")}}},
        env_extra={"SUPERDEV_ROLE": "manager"},
        default_global_cfg=cfg,
    )["decision"] == "deny"
    assert _run_hook(
        "Stop",
        {"cwd": str(repo), "conversationId": "sw5", "terminationReason": "NO_TOOL_CALL"},
        default_global_cfg=cfg,
    )["decision"] == "continue"
