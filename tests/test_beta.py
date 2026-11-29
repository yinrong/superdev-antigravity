import sys

import pytest

from superdev_agy.beta import BetaError, BetaLedger
from superdev_agy.check import check_project
from superdev_agy.council import CouncilRegistry, RoleVerdict
from superdev_agy.events import EventLog
from superdev_agy.feishu import MockFeishuTransport
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeLedger
from superdev_agy.research import KnowledgeBase
from superdev_agy.rules import RulesRegistry
from superdev_agy.ufb import UfbLedger


def _make_strict_ready(repo):
    sd = repo / ".superdev"
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "app.py").write_text("def ok(): return True\n", encoding="utf-8")
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "test_app.py").write_text("from src.app import ok\ndef test_ok(): assert ok()\n", encoding="utf-8")
    (sd / "gate.yml").write_text(
        f"steps:\n  - name: unit\n    command: ['{sys.executable}', '-c', 'print(\"ok\")']\n",
        encoding="utf-8",
    )
    res, _ = GatePipeline.from_config(repo).run_and_record(repo)
    assert res.green
    fp = compute_tree_fingerprint(repo)
    reg = CouncilRegistry(sd)
    reg.record_verdicts([RoleVerdict(role_id=r.id, verdict="PASS", summary="ok") for r in reg.load_roles()], fp)


def test_beta_loop_readiness_dual_track_and_approval(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    log = EventLog(sd / "events.jsonl")
    beta = BetaLedger(sd)
    transport = MockFeishuTransport()

    # Strict mode blocks send before gate & council pass
    with pytest.raises(BetaError):
        beta.send_beta(tmp_path, iteration="iter-1", version="v0.1.0-b1", summary="Init", transport=transport)

    _make_strict_ready(tmp_path)
    r1, msg1 = beta.send_beta(
        tmp_path,
        iteration="iter-1",
        version="v0.1.0-b1",
        summary="完成主流程",
        preview_url="http://127.0.0.1:8780",
        transport=transport,
        event_log=log,
    )
    assert r1.id == "BETA-R01"
    assert r1.status == "awaiting_feedback"
    assert len(msg1) <= 150
    assert beta.can_advance_next_phase()[0] is False

    # Anti-spam: cannot send a second round while awaiting_feedback
    with pytest.raises(BetaError):
        beta.send_beta(tmp_path, iteration="iter-1", version="v0.1.0-b2", summary="Again", transport=transport)

    # Human replies with feedback -> auto-creates embedded Intake + UFB-01
    transport.queue_reply("没有一键复制分享链接，还得手动找URL")
    r1_fb, outcome = beta.poll_feishu(tmp_path, transport, event_log=log)
    assert outcome == "feedback"
    assert r1_fb.status == "feedback_received"
    assert r1_fb.feedbacks[0].ufb_id == "UFB-01"
    assert IntakeLedger(sd / "intake.yml").unclassified() == []
    assert len(UfbLedger(sd / "ufb.yml").load()) == 1

    # Mouth-only reflection (missing upgrade_ref) MUST be rejected
    with pytest.raises(BetaError):
        beta.record_reflection(
            tmp_path,
            "BETA-R01",
            human_cost="extra_action",
            why_missed="Forgot UX check",
            upgrade_kind="rule_or_checklist",
            upgrade_ref="rule:NONEXISTENT",
        )

    # new_role without justification MUST be rejected
    with pytest.raises(BetaError):
        beta.record_reflection(
            tmp_path,
            "BETA-R01",
            human_cost="extra_action",
            why_missed="Need critic",
            upgrade_kind="new_role",
            upgrade_ref="council:architecture-and-security-critic",
            justification="",
        )

    # Cannot re-send beta before reflection + UFB test + fresh gate & council
    with pytest.raises(BetaError):
        beta.send_beta(tmp_path, iteration="iter-1", version="v0.1.0-b2", summary="Fix", transport=transport)

    # Track A: add permanent rule + sync AGENTS.md, then record verified reflection
    RulesRegistry(sd / "rules.yml").add_rule(
        "R-share", "Share Copy Button", "Always verify 1-click share link copy before beta.", event_log=log
    )
    RulesRegistry(sd / "rules.yml").sync_to_agents_md(tmp_path / "AGENTS.md")
    refl = beta.record_reflection(
        tmp_path,
        "BETA-R01",
        human_cost="extra_action",
        why_missed="Pre-beta checks lacked share-link copy ergonomics",
        upgrade_kind="rule_or_checklist",
        upgrade_ref="rule:R-share",
        methodology_note="Checklist share ergonomics before every beta",
        event_log=log,
    )
    assert refl.feedback_id == "FB-01"
    assert beta.latest_round().status == "evolving"
    assert KnowledgeBase(sd / "kb.yml").entries("pitfall")

    # Track B: add regression test for UFB-01, refresh gate & council
    (tmp_path / "tests" / "test_ufb01_share.py").write_text("def test_share(): assert True\n", encoding="utf-8")
    UfbLedger(sd / "ufb.yml").link_test("UFB-01", "tests/test_ufb01_share.py")
    assert check_project(tmp_path) == []
    res2, receipt2 = GatePipeline.from_config(tmp_path).run_and_record(tmp_path, event_log=log)
    assert res2.green
    UfbLedger(sd / "ufb.yml").mark_verified("UFB-01", tmp_path, receipt2.tree_fingerprint, event_log=log)
    fp2 = compute_tree_fingerprint(tmp_path)
    reg = CouncilRegistry(sd)
    reg.record_verdicts([RoleVerdict(role_id=r.id, verdict="PASS", summary="ok2") for r in reg.load_roles()], fp2, event_log=log)

    # Re-send BETA-R02 -> BETA-R01 marked superseded
    r2, _ = beta.send_beta(
        tmp_path,
        iteration="iter-1",
        version="v0.1.0-b2",
        summary="补齐一键复制分享链接",
        transport=transport,
        event_log=log,
    )
    assert r2.id == "BETA-R02"
    assert beta.get_round("BETA-R01").status == "superseded"

    # Human approves BETA-R02 -> unlocks next phase!
    transport.queue_reply("通过")
    r2_done, out2 = beta.poll_feishu(tmp_path, transport, event_log=log)
    assert out2 == "approved"
    assert r2_done.status == "approved"
    assert beta.can_advance_next_phase()[0] is True
    assert log.verify() == (True, 0)


def test_first_principles_ai_caught_and_three_part_brief(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    _make_strict_ready(tmp_path)
    log = EventLog(sd / "events.jsonl")
    beta = BetaLedger(sd)
    transport = MockFeishuTransport()

    # Initial round with 0 AI-caught issues must honestly report 0 + executed auto-checks (never fabricate)
    r1, msg1 = beta.send_beta(
        tmp_path,
        iteration="iter-1",
        version="v0.3.0-b1",
        summary="初始化核心流程",
        transport=transport,
        event_log=log,
    )
    assert len(msg1) <= 150
    assert r1.brief_path == ".superdev/beta_briefs/BETA-R01.md"
    brief1_md = (tmp_path / r1.brief_path).read_text(encoding="utf-8")
    assert "## 1. 本次修订的项目迭代第一性原理" in brief1_md
    assert "## 2. 本次具体改动" in brief1_md
    assert "## 3. AI 自动发现并解决的新问题" in brief1_md
    assert "本次自动检查未发现新问题" in brief1_md
    assert "gate:unit" in brief1_md
    assert r1.delivery_brief is not None and r1.delivery_brief.ai_caught_issues == []

    # Human feedback -> Track A distills FP-01 into principles.yml + AGENTS.md
    transport.queue_reply("默认端口被占用时没有自动换端口，还要我手动改配置")
    r1_fb, outcome = beta.poll_feishu(tmp_path, transport, event_log=log)
    assert outcome == "feedback"

    RulesRegistry(sd / "rules.yml").add_rule(
        "R-port", "Auto Port Fallback", "Auto-fallback to free ephemeral port on collision.", event_log=log
    )
    RulesRegistry(sd / "rules.yml").sync_to_agents_md(tmp_path / "AGENTS.md")
    refl = beta.record_reflection(
        tmp_path,
        r1_fb.id,
        human_cost="extra_action",
        why_missed="No runtime port-conflict test existed before beta",
        upgrade_kind="rule_or_checklist",
        upgrade_ref="rule:R-port",
        principle_title="Zero Manual Port Recovery",
        principle_axiom="Local servers must bind an available port automatically without asking humans to edit config.",
        auto_check="Port conflict fallback integration test must pass in pre-beta gate",
        event_log=log,
    )
    assert refl.first_principle_id == "FP-01"
    assert refl.first_principle_action == "added"
    assert "FP-01 rev.1" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")

    # Record AI-caught issue: invalid fix_ref MUST fail
    with pytest.raises(BetaError):
        beta.record_ai_caught(
            tmp_path,
            title="Fake issue",
            caught_by="pytest",
            fix_summary="fixed",
            fix_ref="test:tests/nonexistent.py",
        )

    fix_test = tmp_path / "tests" / "test_ufb01_port.py"
    fix_test.write_text("def test_port(): assert True\n", encoding="utf-8")
    UfbLedger(sd / "ufb.yml").link_test("UFB-01", "tests/test_ufb01_port.py")

    ai1 = beta.record_ai_caught(
        tmp_path,
        title="Startup health probe raced with socket bind",
        caught_by="pytest + pre-beta review",
        fix_summary="Polled bound ephemeral port before returning URL",
        fix_ref="test:tests/test_ufb01_port.py",
        principle_id="FP-01",
        event_log=log,
    )
    assert ai1.id == "AI-01"

    # Preserve fingerprint after re-gating + council + sending BETA-R02
    res2, receipt2 = GatePipeline.from_config(tmp_path).run_and_record(tmp_path, event_log=log)
    UfbLedger(sd / "ufb.yml").mark_verified("UFB-01", tmp_path, receipt2.tree_fingerprint, event_log=log)
    fp2 = compute_tree_fingerprint(tmp_path)
    reg = CouncilRegistry(sd)
    reg.record_verdicts([RoleVerdict(role_id=r.id, verdict="PASS", summary="ok") for r in reg.load_roles()], fp2, event_log=log)

    r2, msg2 = beta.send_beta(
        tmp_path,
        iteration="iter-1",
        version="v0.3.0-b2",
        summary="支持端口冲突自动退避",
        preview_url="http://127.0.0.1:8780",
        changes=["Auto-fallback ephemeral port on conflict", "Added socket health wait before URL output"],
        transport=transport,
        event_log=log,
    )
    # beta_briefs/ and beta.yml MUST NOT invalidate repo source fingerprint!
    assert compute_tree_fingerprint(tmp_path) == fp2
    assert len(msg2) <= 150
    assert len(msg2.splitlines()) <= 5
    assert "摘要：原理1/改动2/AI自查修1" in msg2
    assert beta.load_pending_ai_caught() == []
    brief2_md = beta.render_delivery_brief("BETA-R02")
    assert "FP-01" in brief2_md
    assert "Auto-fallback ephemeral port on conflict" in brief2_md
    assert "AI-01" in brief2_md
    assert "Startup health probe raced with socket bind" in brief2_md
    assert log.verify() == (True, 0)
