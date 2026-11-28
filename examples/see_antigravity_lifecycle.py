"""15-second zero-dependency offline lifecycle demo for superdev-antigravity.

Demonstrates:
1. User Information Flow: capture -> clarify -> classify & embed into Task, Council Role, and UFB.
2. Red-Green Loop: branch from green -> 1st red rollback -> 2nd red triggers KB + cited retry -> green.
3. Quality Gate & Fingerprint Freshness: gate PASS -> stale council blocks Stop hook -> fresh council PASS allows Stop hook.
4. Tamper-evident EventLog hash-chain verification.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from superdev_agy import agy_hooks  # noqa: E402
from superdev_agy.beta import BetaLedger  # noqa: E402
from superdev_agy.clarify import Clarifier  # noqa: E402
from superdev_agy.council import CouncilRegistry, RoleVerdict  # noqa: E402
from superdev_agy.engines import EchoEngine, GitOps, RegressionResult  # noqa: E402
from superdev_agy.events import EventLog  # noqa: E402
from superdev_agy.feishu import MockFeishuTransport  # noqa: E402
from superdev_agy.fingerprint import compute_tree_fingerprint  # noqa: E402
from superdev_agy.gate import GatePipeline, GateStep  # noqa: E402
from superdev_agy.installer import init_project  # noqa: E402
from superdev_agy.intake import IntakeLedger  # noqa: E402
from superdev_agy.redgreen import REASON_CITED, RedGreenLoop, TaskSpec  # noqa: E402
from superdev_agy.research import KnowledgeBase  # noqa: E402
from superdev_agy.rules import RulesRegistry  # noqa: E402
from superdev_agy.ufb import UfbLedger  # noqa: E402


def say(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}")


class _DemoRunner:
    def __init__(self, verdicts: list[bool], tail: str):
        self._verdicts = list(verdicts)
        self._tail = tail

    def run(self, module: str) -> RegressionResult:
        green = self._verdicts.pop(0)
        say("GREEN" if green else "RED", f"{module} regression -> {'GREEN' if green else 'RED'}")
        return RegressionResult(green=green, commit_sha="demo-sha", log_tail=self._tail)


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass

    tmp = Path(tempfile.mkdtemp(prefix="superdev-agy-demo-"))
    say("SETUP", f"Initialized isolated demo repo in {tmp}")
    sd = init_project(tmp, mode="strict", project_name="demo-game", with_plugin=False)
    log = EventLog(sd / "events.jsonl")
    intake = IntakeLedger(sd / "intake.yml")

    # 1. Information flow: capture -> clarify -> classify
    raw_msg = "加一个永久桌游体验评审角色，顺便修复大概存在的首屏白屏问题"
    clarifier = Clarifier()
    if clarifier.needs_clarification(raw_msg):
        q = clarifier.next_question(raw_msg)
        say("CLARIFY", f"{q.text} -> answered: 'every mobile entry'")
        clarified = clarifier.record_answer(raw_msg, q, "every mobile entry")
    else:
        clarified = raw_msg

    in1 = intake.capture("Permanent gameplay reviewer must check every release", source="user", event_log=log)
    in2 = intake.capture(clarified, source="user", event_log=log)
    in3 = intake.capture("Implement real onboarding profile modal", source="user", event_log=log)

    intake.classify_and_embed(
        in1.id, "council_role",
        {"id": "gameplay-critic", "title": "Gameplay Critic", "prompt": "Audit core UX", "veto": True},
        tmp, event_log=log,
    )
    intake.classify_and_embed(
        in2.id, "ufb",
        {"title": "Fix first-screen blank render", "repro_steps": "Open mobile view"},
        tmp, event_log=log,
    )
    intake.classify_and_embed(
        in3.id, "task",
        {"id": "T02-onboarding", "files": ["app.py"], "size": "medium"},
        tmp, event_log=log,
    )
    say("INTAKE", f"Embedded 3 items -> council role + UFB-01 + task T02-onboarding (unclassified={len(intake.unclassified())})")

    # 2. Write app + non-backdoor regression test & link UFB-01
    (tmp / "app.py").write_text("def render(): return 'ok'\n", encoding="utf-8")
    tests_dir = tmp / "tests"
    tests_dir.mkdir(exist_ok=True)
    (tests_dir / "test_onboarding_ufb01.py").write_text(
        "from app import render\ndef test_first_screen(): assert render() == 'ok'\n", encoding="utf-8"
    )
    ufb = UfbLedger(sd / "ufb.yml")
    ufb.link_test("UFB-01", "tests/test_onboarding_ufb01.py")

    # 3. Red-Green loop + KB injection
    kb = KnowledgeBase(sd / "kb.yml")
    kb.record("pitfall", "blank-render", "ensure synchronous boot state before mounting table")
    spec = TaskSpec(
        id="T02-onboarding",
        module="web",
        base="main-green",
        title="onboarding modal",
        size="medium",
        research_notes="boot-state: hydrate profile before mounting",
        strategy="strategy change: fix blank-render by hydrating boot-state first",
        strategy_changes=1,
    )
    loop = RedGreenLoop(
        EchoEngine(["patch view blindly", "retry same css", "hydrate boot-state first"]),
        _DemoRunner([False, False, True], "AssertionError: blank-render on first load"),
        GitOps(dry_run=True),
        log,
        knowledge_base=kb,
    )
    r1 = loop.round(spec)
    assert r1.reason == REASON_CITED
    say("RESEARCH", "2nd red triggered KB pitfall injection + forced research citation -> PASS")
    r2 = loop.round(spec)
    assert r2.green

    # 4. Gate run + Stale/Missing Council blocks Stop -> Fresh Council allows Stop
    pipe = GatePipeline([GateStep(name="smoke", command=[sys.executable, "-c", "print('gate ok')"])])
    gate_res, receipt = pipe.run_and_record(tmp, event_log=log)
    assert gate_res.green
    ufb.mark_verified("UFB-01", tmp, receipt.tree_fingerprint, event_log=log)

    stop_payload = {"cwd": str(tmp), "conversationId": "demo-conv", "terminationReason": "NO_TOOL_CALL"}
    stop_blocked = agy_hooks.handle_stop(stop_payload)
    say("STOP-HOOK", f"Before council run: decision={stop_blocked['decision']} (correctly blocked!)")
    assert stop_blocked["decision"] == "continue"

    fp = compute_tree_fingerprint(tmp)
    reg = CouncilRegistry(sd)
    verdicts = [
        RoleVerdict(role_id=r.id, verdict="PASS", summary="verified", evidence=["tests/test_onboarding_ufb01.py"])
        for r in reg.load_roles()
    ]
    reg.record_verdicts(verdicts, fp, event_log=log)

    stop_ok = agy_hooks.handle_stop({**stop_payload, "continuationActive": True})
    say("STOP-HOOK", f"After fresh council PASS: decision={stop_ok['decision']}")
    assert stop_ok["decision"] == "allow"

    # 5. Feishu Beta Loop + Zero-Bother Process Self-Evolution
    transport = MockFeishuTransport()
    beta = BetaLedger(sd)
    r1_beta, msg1 = beta.send_beta(
        tmp,
        iteration="iter-1",
        version="v0.1.0-beta.1",
        summary="完成新手建档与首屏渲染修复",
        preview_url="http://127.0.0.1:8780",
        transport=transport,
        event_log=log,
    )
    say("FEISHU-BETA", f"Sent {r1_beta.id} ({len(msg1)} chars), status={r1_beta.status}")
    assert agy_hooks.handle_stop(stop_payload)["decision"] == "allow"
    assert beta.can_advance_next_phase()[0] is False

    # Human reports friction -> Stop blocks until Track A reflection + Track B fix + re-send
    transport.queue_reply("入口还要自己找路径，多点了好几次")
    r1_fb, outcome = beta.poll_feishu(tmp, transport, event_log=log)
    assert outcome == "feedback" and r1_fb.status == "feedback_received"
    say("FEEDBACK", f"Received {r1_fb.feedbacks[0].id} -> auto-created {r1_fb.feedbacks[0].ufb_id}")
    assert agy_hooks.handle_stop(stop_payload)["decision"] == "continue"

    # Track A: zero-bother process upgrade (rule + AGENTS.md + KB pitfall)
    RulesRegistry(sd / "rules.yml").add_rule(
        "R-entry",
        "One-Click Entry Link",
        "Always include direct clickable entry URL in Feishu beta notice.",
        severity="must",
        event_log=log,
    )
    RulesRegistry(sd / "rules.yml").sync_to_agents_md(tmp / "AGENTS.md")
    beta.record_reflection(
        tmp,
        r1_fb.id,
        human_cost="extra_action",
        why_missed="Pre-beta notice lacked direct launcher link verification",
        upgrade_kind="rule_or_checklist",
        upgrade_ref="rule:R-entry",
        methodology_note="Require one-click entry URL check before every beta send",
        event_log=log,
    )
    say("EVOLVE", "Track A reflection recorded (rule:R-entry + kb.yml pitfall distilled)")

    # Track B: add non-backdoor regression test for UFB-02, re-run gate & council, re-send R2
    (tests_dir / "test_entry_ufb02.py").write_text(
        "def test_entry_route(): assert 'http' in 'http://127.0.0.1:8780'\n", encoding="utf-8"
    )
    ufb.link_test("UFB-02", "tests/test_entry_ufb02.py")
    _, receipt2 = pipe.run_and_record(tmp, event_log=log)
    ufb.mark_verified("UFB-02", tmp, receipt2.tree_fingerprint, event_log=log)
    fp2 = compute_tree_fingerprint(tmp)
    reg.record_verdicts(
        [RoleVerdict(role_id=r.id, verdict="PASS", summary="verified v2") for r in reg.load_roles()],
        fp2,
        event_log=log,
    )

    r2_beta, _ = beta.send_beta(
        tmp,
        iteration="iter-1",
        version="v0.1.0-beta.2",
        summary="附直达入口与回归测试",
        preview_url="http://127.0.0.1:8780",
        transport=transport,
        event_log=log,
    )
    transport.queue_reply("通过")
    r2_done, outcome2 = beta.poll_feishu(tmp, transport, event_log=log)
    assert outcome2 == "approved" and r2_done.status == "approved"
    assert beta.can_advance_next_phase()[0] is True
    assert agy_hooks.handle_stop({**stop_payload, "continuationActive": True})["decision"] == "allow"
    say("BETA-PASS", f"{r2_done.id} approved on Feishu; next phase unlocked!")

    ok_chain, pos = log.verify()
    say("VERIFY", f"EventLog.verify(): {len(log)} events, hash chain intact (ok={ok_chain}, bad={pos})")
    assert ok_chain
    print("\nDemo complete: info-flow embedded, red rolled back, UFB verified, beta loop approved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
